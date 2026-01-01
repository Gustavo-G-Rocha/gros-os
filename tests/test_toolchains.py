"""O roteiro das toolchains (ADR 0027) tem de acusar o que está errado. Rodar de verdade: sudo make fumaca-toolchains."""
import configparser
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
ROTEIRO = RAIZ / "tests/toolchains-roteiro.sh"
linux = pytest.mark.skipif(sys.platform == "win32" or getattr(os, "geteuid", lambda: 1)() == 0, reason="Linux, sem ser root")


def metapacotes():
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "packages/metapacotes.ini", encoding="utf-8")
    return cp


def test_confere_todos_os_servicos_que_a_full_deixa_desligados():
    cp = metapacotes()
    desligar = {u for s in cp.sections() for u in cp[s].get("desligar", "").split()}
    assert desligar <= set(re.search(r'^SERVICOS="([^"]+)"', ROTEIRO.read_text(encoding="utf-8"), re.M).group(1).split())


def test_grupos_e_metapacotes_batem():
    fumaca = (RAIZ / "tests/fumaca-toolchains.sh").read_text(encoding="utf-8")
    metas = dict(re.findall(r"\[(\w+)\]=(gros-[\w-]+)", fumaca))
    grupos = re.search(r'^GRUPOS="([^"]+)"', ROTEIRO.read_text(encoding="utf-8"), re.M).group(1).split()
    assert [*metas, "servicos"] == grupos
    full = metapacotes()["gros-full"]["metas"].split()
    assert set(metas.values()) <= set(full), "o roteiro tem de valer inteiro na Full"


@linux
@pytest.mark.parametrize("soma,saiu", [("10", 0), ("11", 1)])
def test_resultado_errado_vira_falha(tmp_path, soma, saiu):
    """Um item cuja saída não bate (e que segue em frente depois) não pode passar por certo."""
    bins = tmp_path / "bin"
    bins.mkdir()
    corpo = {"node": f'case "$1" in --version) echo v1 ;; ola.js) echo "ola Node {soma} e3b0c442" ;; esac',
             "npm": 'case "$1" in --version) echo 1 ;; *) echo 42 ;; esac',
             "tsc": 'case "$*" in *ruim.ts) exit 2 ;; --version) echo Version 5 ;; esac', "elixir": "exit 1", "mix": "exit 1"}
    for nome, c in corpo.items():
        (bins / nome).write_text(f"#!/bin/sh\n{c}\n")
        (bins / nome).chmod(0o755)
    rel = tmp_path / "r.tsv"
    r = subprocess.run(["bash", str(ROTEIRO), "web"], capture_output=True, text=True, timeout=120,
                       env={"PATH": f"{bins}:/usr/bin:/bin", "HOME": str(tmp_path), "GROS_RELATORIO": str(rel)})
    itens = {x.split("\t")[1]: x.split("\t")[2] for x in rel.read_text().splitlines()}
    assert itens == {"Node.js": "FALHA" if saiu else "ok", "npm": "ok", "TypeScript": "FALHA", "Elixir com mix": "FALHA"}, r.stdout
    assert r.returncode == 1 and "falha(s)" in r.stdout and not list(Path("/tmp").glob("toolchains.*/node_ola"))


@linux
def test_relatorio_junta_os_grupos(tmp_path):
    (tmp_path / "web.tsv").write_text("web\tNode.js\tok\tv1|2\t3\nweb\tinstalado no chroot\tinfo\t2G\t0\n")
    saida = tmp_path / "r.md"
    subprocess.run([sys.executable, str(RAIZ / "tests/toolchains-relatorio.py"), str(tmp_path), str(saida), "abc123"], check=True)
    t = saida.read_text(encoding="utf-8")
    assert "| Node.js | ok | v1/2 | 3 s |" in t and "instalado no chroot: 2G." in t and "## banco\n\nAinda não rodou." in t
    assert "AVX2" in t and "abc123" in t
