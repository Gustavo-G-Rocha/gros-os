#!/usr/bin/env python3
"""Monta docs/evidencias/fumaca-toolchains.md com o último resultado de cada grupo (tests/fumaca-toolchains.sh).

    toolchains-relatorio.py PASTA_DOS_TSV SAIDA.md COMMIT
"""
import re
import sys
import time
from pathlib import Path

ORDEM = "nativo web banco embarcado eletrica controle ciencia estatistica texto ros".split()


def cpu():
    t = Path("/proc/cpuinfo").read_text()
    flags = set(re.search(r"^flags\s*:(.*)$", t, re.M).group(1).split())
    nivel = "com AVX2: esta rodada não prova que serve no note B" if "avx2" in flags else \
        "sem AVX2" + (" e sem AVX" if "avx" not in flags else "")
    return re.search(r"^model name\s*:\s*(.*)$", t, re.M).group(1), nivel


def main(pasta, saida, commit):
    modelo, nivel = cpu()
    linhas = ["# Fumaça das toolchains", "",
              "Gerado por `sudo make fumaca-toolchains`: cada grupo instala o metapacote dele num Ubuntu 26.04 limpo e um "
              "usuário novo compila e roda um programa por item, com a saída conferida (`tests/toolchains-roteiro.sh`). "
              "Fora o grupo `nativo`, tudo roda sem rede. Falta a mesma rodada numa VM com a Full.", "",
              f"CPU da rodada: {modelo}, {nivel}.", ""]
    for g in ORDEM:
        arq = Path(pasta) / f"{g}.tsv"
        if not arq.exists():
            linhas += [f"## {g}", "", "Ainda não rodou.", ""]
            continue
        itens = [x.split("\t") for x in arq.read_text(encoding="utf-8").splitlines()]
        info = "; ".join(f"{i[1]}: {i[3]}" for i in itens if i[2] == "info")
        quando = time.strftime("%d/%m/%Y", time.localtime(arq.stat().st_mtime))
        linhas += [f"## {g}", "", f"{quando}. {info}." if info else f"{quando}.", "",
                   "| Item | Resultado | Versão | Tempo |", "|---|---|---|---|"]
        linhas += [f"| {i[1]} | {i[2]} | {i[3].replace('|', '/')} | {i[4]} s |" for i in itens if i[2] != "info"] + [""]
    linhas.append(f"Commit da última rodada: {commit}.")
    Path(saida).write_text("\n".join(linhas) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:4])
