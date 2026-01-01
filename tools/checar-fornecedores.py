#!/usr/bin/env python3
"""Confere o que vem de FORNECEDOR no catálogo do GROS (ADR 0007). Irmão do tools/checar-pacotes.py.

  1. chaves     cada repositório do gros-repos: a chave do pacote tem a impressão digital documentada
                (X-Gros-Impressao), e a chave que o fornecedor publica HOJE (X-Gros-Chave-Url) é a mesma
                — se mudou (renovação, subchave nova), avisa; se a impressão digital mudou, FALHA.
  2. flatpak    cada ID do catálogo existe no Flathub (API v2) e não está em fim de vida.
  3. candidatos (root) num chroot Ubuntu 26.04 com o gros-repos instalado: cada pacote "fornecedor" do
                catálogo (ros-dev-tools inclusive) tem candidato, e o candidato vem do repositório que o
                X-Gros-Pacotes indica (ex.: o firefox tem de vir da Mozilla, não o de transição do Ubuntu).
  4. retenção   o candidato do claude-code é a versao_aprovada do distro.conf, e não há versão mais nova esperando
                aprovação há mais de PRAZO_DIAS (ADR 0021).

Uso:  sudo tools/checar-fornecedores.py [--base DIR] [--deb dist/gros-repos_*.deb]
      tools/checar-fornecedores.py --chroot DIR      (chroot que JÁ tem o gros-repos e o apt update feitos)
      --sem-chaves --sem-flatpak --sem-candidatos    pula uma parte
      GROS_FUMACA_TRAB=/srv/gros-lab/...             onde fica a cópia descartável do chroot
Sai com 1 se algo faltar ou estiver errado.
"""
from __future__ import annotations

import argparse
import configparser
import fnmatch
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import types
import urllib.error
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PACOTE = RAIZ / "packages" / "gros-repos" / "raiz"
FLATHUB = "https://flathub.org/api/v2/appstream/{id}"
UBUNTU = """deb http://archive.ubuntu.com/ubuntu resolute main universe restricted multiverse
deb http://archive.ubuntu.com/ubuntu resolute-updates main universe restricted multiverse
deb http://security.ubuntu.com/ubuntu resolute-security main universe restricted multiverse
"""
AGENTE = {"User-Agent": "gros-checar-fornecedores/1"}


def carregar_fontes():
    """O leitor de deb822/OpenPGP do gros-repos, carregado sem gravar __pycache__ na árvore do pacote."""
    arq = PACOTE / "usr" / "lib" / "gros" / "repos" / "fontes"
    mod = types.ModuleType("gros_fontes")
    mod.__file__ = str(arq)
    exec(compile(arq.read_text(encoding="utf-8"), str(arq), "exec"), mod.__dict__)
    return mod


F = carregar_fontes()


def repos() -> list[dict]:
    lista = []
    for arq in sorted((PACOTE / "usr" / "share" / "gros" / "repos").glob("*.sources")):
        e = F.ler_deb822(arq.read_text(encoding="utf-8"))[0]
        lista.append({"nome": arq.stem, "e": e, "padroes": e.get("x-gros-pacotes", "").split(),
                      "uris": [F.normalizar(u) for u in e.get("uris", "").split()]})
    return lista


def catalogo() -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "packages" / "metapacotes.ini", encoding="utf-8")
    fornecedor: dict[str, set[str]] = {}
    flatpak: dict[str, set[str]] = {}
    for nome in cp.sections():
        for p in cp[nome].get("fornecedor", "").split():
            fornecedor.setdefault(p, set()).add(nome)
        for p in cp[nome].get("flatpak", "").split():
            flatpak.setdefault(p, set()).add(nome)
    return fornecedor, flatpak


def dono(pacote: str, rs: list[dict]) -> dict | None:
    for r in rs:
        if any(fnmatch.fnmatchcase(pacote, pad) for pad in r["padroes"]):
            return r
    return None


def baixar(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=AGENTE), timeout=60) as f:
        return f.read()


# ------------------------------------------------------------------ 1. chaves

def checar_chaves(rs: list[dict]) -> int:
    falhas = 0
    print("chaves dos repositórios de fornecedor:")
    for r in rs:
        e = r["e"]
        esperado = e["x-gros-impressao"]
        anel = PACOTE / e["signed-by"].lstrip("/")
        local = anel.read_bytes()
        ks = F.chaves(local)
        linha = f"  {r['nome']:16s}"
        if [k["impressao"] for k in ks] != [esperado]:
            print(f"{linha} FALHA  chave do pacote {[k['impressao'] for k in ks]} ≠ {esperado}")
            falhas += 1
            continue
        try:
            publicada = baixar(e["x-gros-chave-url"])
            kp = F.chaves(publicada)
        except (urllib.error.URLError, OSError, ValueError) as ex:
            print(f"{linha} ERRO   não consegui baixar ou ler {e['x-gros-chave-url']} ({ex})")
            falhas += 1
            continue
        if [k["impressao"] for k in kp] != [esperado]:
            print(f"{linha} FALHA  o fornecedor publica hoje {[k['impressao'] for k in kp]} ≠ {esperado} — chave TROCADA")
            falhas += 1
            continue
        nota = ""
        if F.desarmorar(publicada) != F.desarmorar(local):
            nota = "  AVISO: mesma chave, conteúdo diferente (validade/subchave renovada?) — atualize o arquivo"
        exp = ks[0]["expira"]
        if exp and exp - time.time() < F.AVISO_DIAS * 86400:
            nota += f"  AVISO: vence em {time.strftime('%d/%m/%Y', time.gmtime(exp))}"
        validade = time.strftime("vence %d/%m/%Y", time.gmtime(exp)) if exp else "sem validade"
        print(f"{linha} ok     {esperado} ({validade}){nota}")
    return falhas


# ------------------------------------------------------------------ 2. flatpak

def checar_flatpak(ids: dict[str, set[str]]) -> int:
    falhas = 0
    print(f"Flathub ({len(ids)} IDs do catálogo):")
    for i in sorted(ids):
        try:
            d = json.loads(baixar(FLATHUB.format(id=i)))
        except urllib.error.HTTPError as ex:
            print(f"  FALTA   {i}  (HTTP {ex.code}; pedido por {', '.join(sorted(ids[i]))})")
            falhas += 1
            continue
        except (urllib.error.URLError, OSError, ValueError) as ex:
            print(f"  ERRO    {i}  ({ex})")
            falhas += 1
            continue
        if d.get("id") != i:
            print(f"  FALTA   {i}  (a API devolveu {d.get('id')!r})")
            falhas += 1
        elif d.get("is_eol"):
            print(f"  FIM     {i}  está em fim de vida no Flathub (pedido por {', '.join(sorted(ids[i]))})")
            falhas += 1
        else:
            print(f"  ok      {i:38s} {d.get('name', '')}")
    return falhas


# ------------------------------------------------------------------ 3. candidatos

def ler_policy(texto: str) -> dict[str, dict]:
    """apt-cache policy -> {pacote: {candidato, fontes: {versão: [url...]}, prioridade: {versão: n}}}"""
    out: dict[str, dict] = {}
    atual = ver = None
    for linha in texto.splitlines():
        if linha and not linha.startswith(" "):
            atual = linha.rstrip(":")
            out[atual] = {"candidato": "(none)", "fontes": {}, "prioridade": {}}
            ver = None
            continue
        if atual is None:
            continue
        m = re.match(r"^\s+Candidate: (\S+)", linha)
        if m:
            out[atual]["candidato"] = m.group(1)
            continue
        m = re.match(r"^ {5}(?:\*\*\* )?(\S+) (-?\d+)$", linha) or re.match(r"^ \*\*\* (\S+) (-?\d+)$", linha)
        if m:
            ver = m.group(1)
            out[atual]["fontes"][ver] = []
            out[atual]["prioridade"][ver] = int(m.group(2))
            continue
        m = re.match(r"^\s+(-?\d+) (\S+)", linha)
        if m and ver:
            out[atual]["fontes"][ver].append(m.group(2))
    return out


def conferir_candidatos(texto_policy: str, pacotes: dict[str, set[str]], rs: list[dict]) -> int:
    pol = ler_policy(texto_policy)
    falhas = 0
    ok = 0
    print(f"candidatos dos pacotes de fornecedor ({len(pacotes)} no catálogo):")
    for p in sorted(pacotes):
        r = dono(p, rs)
        pedido = ", ".join(sorted(pacotes[p]))
        if r is None:
            print(f"  SEM-REPO {p}  nenhum .sources do gros-repos declara este pacote (pedido por {pedido})")
            falhas += 1
            continue
        info = pol.get(p)
        if not info or info["candidato"] == "(none)":
            print(f"  FALTA   {p}  sem candidato (pedido por {pedido}; esperado de {r['nome']})")
            falhas += 1
            continue
        urls = [F.normalizar(u) for u in info["fontes"].get(info["candidato"], [])]
        if not any(u in r["uris"] for u in urls):
            print(f"  ORIGEM  {p} {info['candidato']} vem de {urls or '?'}, esperado {r['uris']} (pedido por {pedido})")
            falhas += 1
            continue
        ok += 1
        if p in ("firefox", "claude-code", "claude-desktop", "code", "ros-dev-tools"):
            print(f"  ok      {p:22s} {info['candidato']:28s} {r['nome']} (prioridade {info['prioridade'].get(info['candidato'])})")
    print(f"  => {ok}/{len(pacotes)} com candidato do fornecedor certo")
    return falhas


PRAZO_DIAS = 14


def conferir_retencao(texto_policy: str, hoje: float | None = None) -> int:
    """A versão retida ainda existe no repositório, é a candidata e não ficou velha demais."""
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "distro.conf", encoding="utf-8")
    aprovada, desde = cp["claude"]["versao_aprovada"], cp["claude"]["aprovada_em"]
    info = ler_policy(texto_policy).get("claude-code") or {"candidato": "(none)", "fontes": {}}
    dias = int(((time.time() if hoje is None else hoje) - time.mktime(time.strptime(desde, "%Y-%m-%d"))) // 86400)
    versoes = list(info["fontes"])                       # o apt lista da mais nova para a mais velha
    if aprovada not in versoes:
        print(f"  FALHA   claude-code: a aprovada {aprovada} sumiu do repositório; aprove outra (sudo make contrato CLAUDE=<versão>)")
        return 1
    if info["candidato"] != aprovada:
        print(f"  FALHA   claude-code: candidato {info['candidato']}, mas a aprovada é {aprovada} (a retenção não pegou)")
        return 1
    novas = versoes[:versoes.index(aprovada)]
    if novas and dias > PRAZO_DIAS:
        print(f"  FALHA   claude-code: {aprovada} foi aprovada há {dias} dias (limite {PRAZO_DIAS}) e já existe {novas[0]}: rode o contrato nela")
        return 1
    print(f"  ok      claude-code retido em {aprovada}, aprovada há {dias} dia(s)" + (f"; {novas[0]} espera aprovação" if novas else ""))
    return 0


def dentro(raiz: str, *cmd: str, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(["chroot", raiz, "/usr/bin/env", "-i", "PATH=/usr/sbin:/usr/bin:/sbin:/bin",
                           "DEBIAN_FRONTEND=noninteractive", "LC_ALL=C.UTF-8", *cmd], text=True, capture_output=True, **kw)


def checar_candidatos(chroot: str | None, base: str, deb: str | None, pacotes: dict[str, set[str]], rs: list[dict]) -> int:
    temp = None
    montados: list[str] = []
    try:
        if chroot is None:
            if os.geteuid() != 0:
                print("candidatos: PULADO (precisa de root para o chroot)")
                return 1
            deb = deb or (sorted(glob.glob(str(RAIZ / "dist" / "gros-repos_*_all.deb"))) or [None])[-1]
            if not deb:
                print("candidatos: falta dist/gros-repos_*_all.deb (rode 'make deb')")
                return 1
            pai = os.environ.get("GROS_FUMACA_TRAB") or ("/srv/gros-lab" if os.path.isdir("/srv/gros-lab") else None)
            if pai:
                os.makedirs(pai, exist_ok=True)
            temp = tempfile.mkdtemp(prefix="checar-fornecedores.", dir=pai)
            print(f"candidatos: copiando {base} para {temp}")
            subprocess.run(["cp", "-a", "--reflink=auto", f"{base}/.", temp], check=True)
            for m, args in (("proc", ["-t", "proc", "proc"]), ("sys", ["-t", "sysfs", "sys"]), ("dev", ["--bind", "/dev"])):
                subprocess.run(["mount", *args, f"{temp}/{m}"], check=True)
                montados.append(f"{temp}/{m}")
            # sem isto, o que for desmontado em dev/ aqui some também do /dev de verdade
            subprocess.run(["mount", "--make-rprivate", f"{temp}/dev"], check=True)
            # as mesmas fontes do Ubuntu que a ISO usa (iso/construir.sh, etapa base)
            Path(f"{temp}/etc/apt/sources.list").write_text(UBUNTU, encoding="utf-8")
            shutil.copy(deb, f"{temp}/tmp/gros-repos.deb")
            dentro(temp, "apt-get", "update", "-q")
            r = dentro(temp, "apt-get", "install", "-y", "-q", "--no-install-recommends", "/tmp/gros-repos.deb")
            if r.returncode:
                print("candidatos: a instalação do gros-repos FALHOU\n" + r.stdout + r.stderr)
                return 1
            r = dentro(temp, "apt-get", "update")
            avisos = [l for l in (r.stdout + r.stderr).splitlines() if re.match(r"^[WE]:", l)]
            if r.returncode or avisos:
                print("candidatos: apt-get update com erro/aviso:\n  " + "\n  ".join(avisos or [r.stderr.strip()]))
                return 1
            chroot = temp
        r = dentro(chroot, "apt-cache", "policy", *sorted(pacotes))
        falhas = conferir_candidatos(r.stdout, pacotes, rs) + conferir_retencao(r.stdout)
        # todos juntos, como numa Full: as dependências também se resolvem (pegaria, por exemplo, uma dependência
        # nova no repositório do fornecedor barrada pela lista fechada do preferences.d)
        pol = ler_policy(r.stdout)
        com = [p for p in sorted(pacotes) if pol.get(p, {}).get("candidato", "(none)") != "(none)"]
        s = dentro(chroot, "apt-get", "install", "-s", "-q", "-o", "Debug::NoLocking=1", *com)
        if s.returncode:
            print("  ERRO    os pacotes de fornecedor não se resolvem juntos:\n    "
                  + "\n    ".join((s.stdout + s.stderr).strip().splitlines()[-12:]))
            falhas += 1
        else:
            n = sum(1 for l in s.stdout.splitlines() if l.startswith("Inst "))
            print(f"  => os {len(com)} juntos se resolvem (apt-get -s): {n} pacotes a instalar sobre a base")
        return falhas
    finally:
        for m in reversed(montados):
            subprocess.run(["umount", "-l", m])
        if temp:
            subprocess.run(["rm", "-rf", "--one-file-system", temp])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="/srv/gros-lab/chroots/resolute", help="chroot Ubuntu 26.04 limpo (é copiado)")
    ap.add_argument("--chroot", help="chroot que já tem o gros-repos e o apt update (não é alterado)")
    ap.add_argument("--deb", help="gros-repos .deb (padrão: o mais novo em dist/)")
    ap.add_argument("--sem-chaves", action="store_true")
    ap.add_argument("--sem-flatpak", action="store_true")
    ap.add_argument("--sem-candidatos", action="store_true")
    a = ap.parse_args()
    # morto no meio (kill, Ctrl+C): o "finally" ainda desmonta e apaga a cópia do chroot
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))

    rs = repos()
    fornecedor, flatpak = catalogo()
    falhas = 0
    if not a.sem_chaves:
        falhas += checar_chaves(rs)
    if not a.sem_flatpak:
        falhas += checar_flatpak(flatpak)
    if not a.sem_candidatos:
        falhas += checar_candidatos(a.chroot, a.base, a.deb, fornecedor, rs)
    print("FORNECEDORES: tudo certo" if falhas == 0 else f"FORNECEDORES: {falhas} problema(s)")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
