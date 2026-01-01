"""Bytecode do Python fora dos pacotes (achado da junção): root importando os módulos do GROS deixa
__pycache__ em /usr/lib/gros/{cli,agent,rotinas}, e aí o dpkg não consegue apagar essas pastas.

Defesa em três camadas, cada uma testada aqui: o gros não grava bytecode (quem grava é o postinst); os prerm do gros-core e do
gros-agent limpam o que outros processos de root deixaram; o build-deb.sh nunca empacota bytecode.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
GROS = RAIZ / "tools" / "gros" / "gros"

so_linux = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("sh"), reason="precisa de sh (Linux)")


def _plantar(raiz: Path, pasta: str) -> list[Path]:
    """Módulo .py com o bytecode que o Python 3 grava ao lado (inclusive numa subpasta, como hooks/)."""
    base = raiz / pasta
    modulos = []
    for sub in ("", "hooks"):
        d = base / sub
        (d / "__pycache__").mkdir(parents=True)
        (d / "modulo.py").write_text("X = 1\n")
        (d / "__pycache__" / "modulo.cpython-314.pyc").write_bytes(b"\x00" * 16)
        modulos.append(d / "modulo.py")
    return modulos


@so_linux
@pytest.mark.parametrize("pacote,acao,pastas", [
    ("gros-core", "remove", ["usr/lib/gros/cli"]),
    ("gros-core", "upgrade", ["usr/lib/gros/cli"]),
    ("gros-agent", "remove", ["usr/lib/gros/agent", "usr/lib/gros/rotinas"]),
    ("gros-agent", "upgrade", ["usr/lib/gros/agent", "usr/lib/gros/rotinas"]),
    ("gros-agent", "failed-upgrade", ["usr/lib/gros/agent", "usr/lib/gros/rotinas"]),
])
def test_prerm_limpa_o_bytecode_de_root(tmp_path, pacote, acao, pastas):
    raiz = tmp_path / "raiz"
    modulos = [m for p in pastas for m in _plantar(raiz, p)]
    vizinho = raiz / "usr/lib/gros/boas-vindas/__pycache__"         # de outro pacote: não é dele
    vizinho.mkdir(parents=True)
    r = subprocess.run(["sh", str(RAIZ / "packages" / pacote / "prerm"), acao],
                       env=dict(os.environ, DPKG_ROOT=str(raiz)), capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    sobrou = [str(p.relative_to(raiz)) for p in raiz.rglob("__pycache__") if p != vizinho]
    assert not sobrou, sobrou
    assert all(m.exists() for m in modulos)                          # só o bytecode sai
    assert vizinho.exists()


@so_linux
def test_prerm_sem_as_pastas_nao_falha(tmp_path):
    for pacote in ("gros-core", "gros-agent"):
        r = subprocess.run(["sh", str(RAIZ / "packages" / pacote / "prerm"), "upgrade"],
                           env=dict(os.environ, DPKG_ROOT=str(tmp_path / "vazia")), capture_output=True, text=True)
        assert r.returncode == 0, (pacote, r.stderr)


def test_prerm_no_git_executavel():
    r = subprocess.run(["git", "ls-files", "-s", "packages/gros-core/prerm", "packages/gros-agent/prerm"], cwd=RAIZ,
                       capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        pytest.skip("sem git")
    for linha in r.stdout.splitlines():
        assert linha.split()[0] == "100755", linha


@so_linux
def test_gros_nao_grava_bytecode_ao_lado_dos_modulos(tmp_path):
    """Como root, o gros carrega /usr/lib/gros/cli/*.py a cada execução: nada de __pycache__ lá."""
    cli = tmp_path / "cli"
    cli.mkdir()
    for p in (RAIZ / "tools/gros/cli").glob("*.py"):
        shutil.copy(p, cli / p.name)
    env = dict(os.environ, GROS_CLI_DIR=str(cli), GROS_LIB=str(tmp_path / "lib"), GROS_ETC=str(tmp_path / "etc"),
               LANG="C.UTF-8")
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    r = subprocess.run([sys.executable, str(GROS), "version"], capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "ignorado" not in r.stderr, r.stderr                      # os módulos carregaram mesmo
    assert not list(cli.rglob("__pycache__")), "o gros gravou bytecode ao lado dos módulos"


def test_build_deb_nao_empacota_bytecode():
    t = (RAIZ / "tools/build-deb.sh").read_text(encoding="utf-8")
    montar = t.index('bash "$src/montar"')
    limpa = t.index("-name __pycache__ -exec rm -rf")
    md5 = t.index("md5sums")
    assert montar < limpa < md5, "a limpeza tem de vir depois do montar e antes da lista de arquivos"
    assert "-name '*.py[co]' -delete" in t


@so_linux
def test_build_deb_pre_compila_na_instalacao(tmp_path):
    """Os hooks rodam como o usuário e a pasta é do root: sem o .pyc feito no postinst, cada ordem do Claude
    recompilava o classificador inteiro. A linha entra logo depois do "set -e", porque os scripts acabam em exit 0."""
    t = (RAIZ / "tools/build-deb.sh").read_text(encoding="utf-8")
    funcao = t[t.index("por_no_script() {"):t.index("\n}\n", t.index("por_no_script() {")) + 3]
    meu = tmp_path / "postinst"
    meu.write_text("#!/bin/sh\nset -e\necho corpo\nexit 0\n")
    r = subprocess.run(["bash", "-c", funcao + 'por_no_script "$1" "echo \\"$2\\""; por_no_script "$3" "echo novo"; sh "$1"; sh "$3"',
                        "_", str(meu), "antes $HOME", str(tmp_path / "prerm")], capture_output=True, text=True, timeout=30)
    assert (r.returncode, r.stdout) == (0, f"antes $HOME\ncorpo\nnovo\n".replace("$HOME", os.environ.get("HOME", ""))), r.stderr
    assert os.access(tmp_path / "prerm", os.X_OK)
    assert "py3compile -p $p $pastas" in t and "py3clean -p $p" in t
    assert t.index('install -m 0755 "$src/$s"') < t.index("py3compile -p") < t.index("md5sums")
