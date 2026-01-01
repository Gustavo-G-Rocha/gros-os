#!/usr/bin/env python3
"""Procura segredo e identificador de uma máquina só na raiz de um sistema que vai virar ISO (plano 5.12, ADR 0023).

  tools/sem-segredos.py RAIZ        sai com 1 e lista os caminhos (nunca o conteúdo) se achar algum

Chave privada e token são procurados em /etc, nas pastas pessoais, no que nenhum pacote trouxe e nos nossos gros-*.
O arquivo que veio de um pacote público (chave de teste do OVMF, por exemplo), o .pyc que a instalação compilou de um .py
desses e o que os gerenciadores de pacotes de linguagem baixam (PUBLICO) não são segredo nosso: qualquer um os baixa iguais.
"""
from __future__ import annotations

import importlib.util
import mmap
import os
import re
import stat
import struct
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FORA = ("proc", "sys", "dev", "run", "var/lib/flatpak")
PUBLICO = re.compile(r"/(site-packages|node_modules|arduino15?/(packages|staging))/")
PESSOAL = re.compile(r"^/(etc|root|home|var/lib/gros)/")
COMPILADO = re.compile(r"^(.+)/__pycache__/([^/]+)\.cpython-\d+(?:\.opt-[12])?\.pyc$")
REPO_LOCAL = "file:/usr/share/gros/apt-local"                 # ADR 0024: os .deb que vieram na própria ISO

PRIVADA = re.compile(rb"^-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----", re.M)
PELO_NOME = [
    (re.compile(r"/\.credentials\.json$|/\.claude\.json$"), "login do Claude"),
    (re.compile(r"/gh/hosts\.yml$|/\.git-credentials$"), "login do GitHub"),
    (re.compile(r"/\.netrc$|^/etc/apt/auth\.conf$|^/etc/apt/auth\.conf\.d/."), "senha guardada"),
    (re.compile(r"^/etc/ssh/ssh_host_\w+_key$"), "chave de host do SSH"),
    (re.compile(r"^/(root|home/[^/]+|etc/skel)/\.ssh/."), "arquivo de SSH pessoal"),
    (re.compile(r"/\.gnupg/private-keys-v1\.d/."), "chave privada do GnuPG"),
    (re.compile(r"^/etc/NetworkManager/system-connections/.|^/etc/netplan/90-NM-"), "conexão de rede salva"),
    (re.compile(r"^/etc/\.git/HEAD$"), "histórico do etckeeper (guarda cópia de tudo que já passou por /etc)"),
    (re.compile(r"^/var/lib/mysql/auto\.cnf$"), "identificador do MySQL"),
    (re.compile(r"^/var/lib/systemd/(random-seed|credential\.secret)$"), "segredo do systemd desta máquina"),
]


def formatos_de_token() -> tuple[list[re.Pattern], list[re.Pattern]]:
    """Dos formatos do agent/registro.py: os inconfundíveis (sk-ant-, ghp_...) e os que dependem do contexto
    (usuário:senha numa URL, VARIAVEL=valor). O "senha: qualquer coisa" de lá não serve: acusaria metade do /etc."""
    spec = importlib.util.spec_from_file_location("registro", REPO / "agent/registro.py")
    registro = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(registro)
    padroes = [rx.pattern for rx, _ in registro._RE_SEGREDO]
    certos = [p for p in padroes if "sk-ant-" in p]
    contexto = [p for p in padroes if "OAUTH_TOKEN" in p or "https?" in p]
    if len(certos) != 1 or len(contexto) != 2:
        sys.exit("sem-segredos: os formatos do agent/registro.py mudaram; reveja formatos_de_token()")
    return [re.compile(p.encode()) for p in certos], [re.compile(p.encode()) for p in contexto]


def de_pacote_publico(raiz: Path) -> set[str]:
    donos: set[str] = set()
    for lista in (raiz / "var/lib/dpkg/info").glob("*.list"):
        if not lista.name.startswith("gros-"):
            donos.update(lista.read_text(encoding="utf-8", errors="surrogateescape").splitlines())
    return donos


def fonte_do_pyc(raiz: Path, dentro: str) -> str | None:
    """O .py de onde o .pyc foi compilado, se a data e o tamanho gravados no cabeçalho dele (PEP 552) são os do .py que está lá.
    O .pyc nasce na instalação e nenhum pacote o lista, mas repete os textos do .py: o do yt-dlp traz a chave pública de um site."""
    m = COMPILADO.match(dentro)
    if not m:
        return None
    fonte = f"{m[1]}/{m[2]}.py"
    try:
        info = (raiz / fonte[1:]).lstat()
        with open(raiz / dentro[1:], "rb") as f:
            cabecalho = f.read(16)
    except OSError:
        return None
    esperado = struct.pack("<III", 0, int(info.st_mtime) & 0xFFFFFFFF, info.st_size & 0xFFFFFFFF)
    return fonte if stat.S_ISREG(info.st_mode) and cabecalho[4:] == esperado else None


def fontes_sem_assinatura(arq: Path) -> bool:
    linhas = [l for l in arq.read_text(encoding="utf-8", errors="replace").splitlines() if not l.lstrip().startswith("#")]
    if arq.suffix == ".sources":
        for bloco in re.split(r"\n\s*\n", "\n".join(linhas)):
            campos = {k.lower(): v.strip() for k, v in re.findall(r"^([\w-]+):[ \t]*(.*)$", bloco, re.M)}
            if campos.get("trusted", "").lower() in ("yes", "true", "1", "on", "force") and campos.get("uris") != REPO_LOCAL:
                return True
        return False
    return any(re.search(r"\[[^\]]*\btrusted\s*=\s*(?!no\b)", l, re.I) for l in linhas)


def procurar(raiz: Path) -> list[str]:
    achados = []
    certos, contexto = formatos_de_token()
    donos = de_pacote_publico(raiz)
    fora = {str(raiz / f) for f in FORA}
    for pasta, subs, nomes in os.walk(raiz):
        subs[:] = [s for s in subs if os.path.join(pasta, s) not in fora]
        for nome in nomes:
            arq = Path(pasta, nome)
            dentro = "/" + arq.relative_to(raiz).as_posix()
            info = arq.lstat()
            pessoal = PESSOAL.match(dentro)
            if not stat.S_ISREG(info.st_mode) or PUBLICO.search(dentro):
                continue
            if not pessoal and (dentro in donos or fonte_do_pyc(raiz, dentro) in donos):
                continue
            tipo = next((t for rx, t in PELO_NOME if rx.search(dentro)), None)
            if not tipo and info.st_size:
                nosso = pessoal or dentro.startswith("/usr/share/gros/") or dentro.startswith("/usr/lib/gros/")
                with arq.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
                    if PRIVADA.search(m):
                        tipo = "chave privada"
                    elif any(rx.search(m) for rx in certos) or (nosso and any(rx.search(m) for rx in contexto)):
                        tipo = "token ou senha"
            if tipo:
                achados.append(f"{dentro}: {tipo}")

    apt = raiz / "etc/apt"
    for arq in [apt / "sources.list", *sorted((apt / "sources.list.d").glob("*"))]:
        if arq.is_file() and fontes_sem_assinatura(arq):
            achados.append(f"/{arq.relative_to(raiz).as_posix()}: repositório aceito sem assinatura (trusted)")
    sombra = raiz / "etc/shadow"
    if sombra.exists():
        for linha in sombra.read_text(encoding="utf-8").splitlines():
            usuario, senha = (linha.split(":") + [""])[:2]
            if not re.match(r"[*!]", senha):
                achados.append(f"/etc/shadow: o usuário {usuario} tem senha (ou entra sem senha)")
    ident = raiz / "etc/machine-id"
    if ident.exists() and ident.read_text().strip() not in ("", "uninitialized"):
        achados.append("/etc/machine-id: identificador da máquina que montou a ISO")
    return sorted(achados)


if __name__ == "__main__":
    if len(sys.argv) != 2 or not Path(sys.argv[1], "etc").is_dir():
        sys.exit("uso: tools/sem-segredos.py RAIZ")
    lista = procurar(Path(sys.argv[1]).resolve())
    print("\n".join(lista) if lista else "nenhum segredo")
    sys.exit(1 if lista else 0)
