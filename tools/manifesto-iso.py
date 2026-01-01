#!/usr/bin/env python3
"""Manifesto da ISO: cada programa com versão e canal, e a comparação de duas ISOs (ADR 0023).

  manifesto-iso.py origens  --raiz R --pacotes LISTA --saida origens.tsv [--dist dist]
  manifesto-iso.py gerar    --raiz R --pacotes LISTA --origens origens.tsv --edicao full --saida gros-full.manifest
  manifesto-iso.py comparar A.manifest B.manifest [--canal ubuntu]

LISTA é a saída de `dpkg-query -W` ("pacote versão" por linha), a mesma que vai em casper/filesystem.manifest.
`origens` roda com as listas do apt no lugar (a etapa vivo as apaga) e soma ao que já estava no arquivo; pacote sem
canal conhecido é erro: ele não pode entrar na ISO. `comparar` sai com 0 se forem iguais e 1 se não.

O manifesto é texto: cabeçalho "# chave: valor" e uma linha por item, canal<TAB>nome<TAB>versão<TAB>origem.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
COLUNAS = "canal\tnome\tversao\torigem"
FORNECEDOR = {"Open Robotics": "ros"}            # os outros usam o próprio nome do X-Gros-Fornecedor
VELHO = "saiu do índice"                         # a etapa foi montada antes de o repositório trocar a versão


class Falha(Exception):
    pass


# ------------------------------------------------------------------ canal de cada pacote do apt

def _arquivo_do_apt(uri: str) -> str:
    """Começo do nome que o apt dá às listas de uma URI (sem o esquema, com / virando _)."""
    return re.sub(r"^\w+://", "", uri).strip("/").replace("_", "%5f").replace("/", "_") + "_dists_"


def fornecedores(pasta: Path) -> dict[str, str]:
    """{começo do nome da lista: canal}, das fontes do gros-repos: fornecedor novo entra sozinho."""
    canais = {}
    for arq in sorted(pasta.glob("*.sources")):
        campos = dict(re.findall(r"^([\w-]+): *(.+)$", arq.read_text(encoding="utf-8"), re.M))
        nome = campos["X-Gros-Fornecedor"].strip()
        for uri in campos["URIs"].split():
            canais[_arquivo_do_apt(uri)] = FORNECEDOR.get(nome, nome.lower())
    return canais


def _ordem(nome: str) -> tuple[int, str]:
    """O mesmo pacote sai em -security e em -updates: vale sempre o mesmo, para duas ISOs iguais darem linhas iguais."""
    return (2 if "-security_" in nome else 1 if "-updates_" in nome else 0, nome)


def indices(raiz: Path, canais: dict[str, str]):
    """(canal, origem, arquivo) de cada lista do apt."""
    pasta = raiz / "var/lib/apt/lists"
    achou = False
    for arq in sorted(pasta.glob("*_Packages"), key=lambda p: _ordem(p.name)):
        base, _, resto = arq.name.partition("_dists_")
        if not resto:
            continue                                                # repositório de pasta única: o local da montagem
        canal = next((c for comeco, c in canais.items() if arq.name.startswith(comeco)), None)
        m = re.match(r"(.+?)_([^_]+)_binary-[^_]+_Packages$", resto)
        suite, comp = m.groups() if m else (resto, "?")
        if canal is None:
            for r in (f"{base}_dists_{suite}_InRelease", f"{base}_dists_{suite}_Release"):
                if (pasta / r).exists() and re.search(r"^Origin: Ubuntu$", (pasta / r).read_text(encoding="utf-8", errors="replace"), re.M):
                    canal = "ubuntu"
                    break
        achou = True
        yield canal or f"desconhecido ({base})", f"{suite}/{comp}", arq
    if not achou:
        raise Falha(f"sem listas do apt em {pasta}: rode antes da etapa vivo, que as apaga")


def _pacotes_do_indice(arq: Path):
    nome = ""
    with arq.open(encoding="utf-8", errors="replace") as f:
        for linha in f:
            if linha.startswith("Package: "):
                nome = linha[9:].strip()
            elif linha.startswith("Version: "):
                yield nome, linha[9:].strip()


def pacotes_do_dist(dist: Path) -> dict[tuple[str, str], tuple[str, str]]:
    """Os .deb que nós montamos: dist/ e dist/ros são do GROS; dist/extras são programas de terceiros (ADR 0016)."""
    saida = {}
    for deb in sorted(dist.rglob("*.deb")):
        nome, versao = subprocess.run(["dpkg-deb", "-W", "--showformat=${Package}\\t${Version}", str(deb)], check=True,
                                      capture_output=True, text=True).stdout.split("\t")
        parte = deb.relative_to(dist).parts[0] if deb.parent != dist else ""
        saida[nome, versao.strip()] = ("externo", f"externos/{nome}") if parte == "extras" else ("gros", f"dist/{parte}".rstrip("/"))
    return saida


def ler_lista(arq: Path) -> list[tuple[str, str]]:
    pares = set()
    for linha in arq.read_text(encoding="utf-8").splitlines():
        if linha.strip():
            nome, versao = linha.split()
            pares.add((nome, versao))
    return sorted(pares)


def ler_origens(arq: Path) -> dict[tuple[str, str], tuple[str, str]]:
    if not arq.exists():
        return {}
    return {(n, v): (c, o) for c, n, v, o in (l.split("\t") for l in arq.read_text(encoding="utf-8").splitlines() if l)}


def descobrir(pedidos, raiz: Path, dist: Path | None, canais: dict[str, str]) -> dict[tuple[str, str], tuple[str, str]]:
    nossos = pacotes_do_dist(dist) if dist and dist.is_dir() else {}
    achados = {p: nossos[p] for p in pedidos if p in nossos}
    faltam, nomes, outra = set(pedidos) - set(achados), {n for n, _ in pedidos}, {}
    for canal, origem, arq in indices(raiz, canais):
        for par in _pacotes_do_indice(arq):
            if par in faltam:
                achados[par] = (canal, origem)
                faltam.discard(par)
            elif par[0] in nomes:
                outra.setdefault(par[0], canal)
    for nome, versao in faltam:
        if nome in outra:
            achados[nome, versao] = (outra[nome], VELHO)
    return achados


def origens(a) -> int:
    pedidos = ler_lista(a.pacotes)
    tudo = ler_origens(a.saida)
    tudo.update(descobrir([p for p in pedidos if p not in tudo or tudo[p][1] == VELHO], a.raiz, a.dist, fornecedores(a.fontes)))
    a.saida.write_text("".join(f"{c}\t{n}\t{v}\t{o}\n" for (n, v), (c, o) in sorted(tudo.items())), encoding="utf-8")
    sem = [f"{n} {v}" for n, v in pedidos if tudo.get((n, v), ("desconhecido", ""))[0].startswith("desconhecido")]
    if sem:
        raise Falha("sem canal conhecido (nenhum repositório configurado nem dist/ tem): " + ", ".join(sem))
    conta: dict[str, int] = {}
    for p in pedidos:
        conta[tudo[p][0]] = conta.get(tudo[p][0], 0) + 1
    print(" · ".join(f"{c} {n}" for c, n in sorted(conta.items())))
    return 0


# ------------------------------------------------------------------ Flatpak e pipx

def flatpaks(raiz: Path) -> list[tuple[str, str, str, str]]:
    """Lê a árvore do Flatpak: `active` aponta para a pasta com o nome do commit. A versão vem do metainfo do programa."""
    linhas = []
    for tipo in ("app", "runtime"):
        for ativo in sorted((raiz / "var/lib/flatpak" / tipo).glob("*/*/*/active")):
            commit = os.readlink(ativo)
            nome, _, ramo = ativo.parent.relative_to(raiz / "var/lib/flatpak" / tipo).parts
            pasta = ativo.parent / commit
            versao = ""
            for info in [*pasta.glob(f"files/share/metainfo/{nome}*.xml"), *pasta.glob(f"files/share/appdata/{nome}*.xml")]:
                m = re.search(r"<release\b[^>]*\bversion=[\"']([^\"']+)", info.read_text(encoding="utf-8", errors="replace"))
                if m:
                    versao = m.group(1)
                    break
            refs = raiz / "var/lib/flatpak/repo/refs/remotes"
            loja = next((p.name for p in sorted(refs.glob("*")) if (p / tipo / ativo.parent.relative_to(raiz / "var/lib/flatpak" / tipo)).exists()), "?")
            linhas.append(("flatpak", f"{nome}//{ramo}", versao or ramo, f"{loja}@{commit}"))
    return linhas


def pipx(raiz: Path) -> list[tuple[str, str, str, str]]:
    linhas = []
    for arq in sorted((raiz / "opt/pipx/venvs").glob("*/pipx_metadata.json")):
        p = json.loads(arq.read_text(encoding="utf-8"))["main_package"]
        linhas.append(("pipx", p["package"], p["package_version"], "PyPI"))
    return linhas


# ------------------------------------------------------------------ gerar e comparar

def gerar(a) -> int:
    onde = ler_origens(a.origens)
    por_nome = {n: c for (n, _), (c, _) in onde.items()}
    linhas, sem = [], []
    for nome, versao in ler_lista(a.pacotes):
        if (nome, versao) in onde:
            canal, origem = onde[nome, versao]
        elif nome in por_nome:
            canal, origem = por_nome[nome], VELHO
        else:
            sem.append(nome)
            continue
        linhas.append((canal, nome, versao, origem))
    if sem:
        raise Falha("pacote que entrou depois das etapas gros e apps, sem canal anotado: " + ", ".join(sem))
    linhas = sorted(linhas + flatpaks(a.raiz) + pipx(a.raiz))
    cabeca = {"gros-os": a.commit, "edicao": a.edicao, "versao": a.versao, "montada": a.data, "ubuntu": a.ubuntu}
    a.saida.write_text("".join(f"# {k}: {v}\n" for k, v in cabeca.items()) + f"# {COLUNAS}\n"
                       + "".join("\t".join(l) + "\n" for l in linhas), encoding="utf-8")
    return 0


def ler_manifesto(arq: Path) -> dict[tuple[str, str], tuple[str, str]]:
    linhas = arq.read_text(encoding="utf-8").splitlines()
    if f"# {COLUNAS}" not in linhas:
        raise Falha(f"{arq} não é um manifesto do GROS")
    return {(c, n): (v, o) for c, n, v, o in (l.split("\t") for l in linhas if l and not l.startswith("#"))}


def comparar(a) -> int:
    x, y = ler_manifesto(a.a), ler_manifesto(a.b)
    conta = {"+": 0, "-": 0, "~": 0}
    for chave in sorted(x.keys() | y.keys()):
        canal, nome = chave
        if a.canal and canal != a.canal:
            continue
        # a origem de um .deb pode mudar sem ele mudar (de -updates para -security); a do Flatpak é o commit
        antes, depois = ((m.get(chave) or ("", ""))[: 2 if canal == "flatpak" else 1] for m in (x, y))
        if antes == depois:
            continue
        sinal = "+" if chave not in x else "-" if chave not in y else "~"
        conta[sinal] += 1
        print(f"{sinal} {canal}\t{nome}\t" + (" -> ".join(" ".join(p) for p in (antes, depois) if any(p))))
    print(f"{conta['+']} a mais, {conta['-']} a menos, {conta['~']} com outra versão" if any(conta.values()) else "iguais")
    return 1 if any(conta.values()) else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = ap.add_subparsers(dest="acao", required=True)
    o = s.add_parser("origens")
    g = s.add_parser("gerar")
    for p in (o, g):
        p.add_argument("--raiz", type=Path, required=True)
        p.add_argument("--pacotes", type=Path, required=True)
        p.add_argument("--saida", type=Path, required=True)
    o.add_argument("--dist", type=Path)
    o.add_argument("--fontes", type=Path, default=REPO / "packages/gros-repos/raiz/usr/share/gros/repos")
    o.set_defaults(f=origens)
    g.add_argument("--origens", type=Path, required=True)
    g.add_argument("--edicao", required=True)
    g.add_argument("--versao", default="?")
    g.add_argument("--commit", default="?")
    g.add_argument("--data", default=datetime.now().astimezone().isoformat(timespec="seconds"))
    g.add_argument("--ubuntu", default="do dia da montagem")
    g.set_defaults(f=gerar)
    c = s.add_parser("comparar")
    c.add_argument("a", type=Path)
    c.add_argument("b", type=Path)
    c.add_argument("--canal")
    c.set_defaults(f=comparar)
    a = ap.parse_args(argv)
    try:
        return a.f(a)
    except (Falha, OSError, ValueError, subprocess.CalledProcessError) as e:
        print(f"manifesto-iso: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
