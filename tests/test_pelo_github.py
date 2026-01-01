"""forja/pelo-github e o atalho do forja/flock: fumaça simples roda no GitHub; o resto continua na fila da forja."""
import base64
import os
import shutil
import sys
from pathlib import Path

import pytest

from test_make_forja import Projeto, com_ponte

FORJA = Path(__file__).resolve().parent.parent / "forja"
pytestmark = pytest.mark.skipif(sys.platform != "linux" or not shutil.which("git") or not Path("/usr/bin/flock").exists(),
                                reason="precisa de Linux, git e flock")


@pytest.fixture
def p(tmp_path):
    proj = Projeto(tmp_path)
    trava = tmp_path / "pesado.lock"
    trava.touch()
    proj.env["GROS_PESADO_TRAVA"] = str(trava)
    (proj.dir / "tests").mkdir()
    fumaca = proj.dir / "tests/fumaca-x.sh"
    fumaca.write_text("#!/bin/bash\necho x >> ../vezes; echo fumaça de verdade \"$*\"\n")
    fumaca.chmod(0o755)
    proj.commit()
    proj.flock = lambda *cmd, **mais: proj.rodar(str(FORJA / "flock"), str(trava), *cmd, **mais)
    return proj


def linha(pedido):
    assert pedido[0].startswith("cmd:")
    texto = base64.b64decode(pedido[0][4:]).decode()
    return texto if os.geteuid() else texto.removeprefix("sudo bash -c ").replace("\\", "")


def rodou_aqui(p):
    return (p.tmp / "vezes").exists()


@pytest.mark.parametrize("cmd", [("make", "deb", "fumaca-x"), ("tests/fumaca-x.sh",), ("tests/fumaca-x.sh", "embarcado"),
                                 ("sh", "-c", "make deb && tests/fumaca-x.sh; echo FIM $?"), ("nice", "-n", "5", "tests/fumaca-x.sh")])
def test_fumaca_simples_vai_para_o_github(p, cmd):
    ponte = com_ponte(p, 0)
    r = p.flock(*cmd)
    ponte.parar.set()
    assert r.returncode == 0 and "veio do GitHub com 0" in r.stdout and not rodou_aqui(p)
    assert linha(ponte.pedidos[0]) == (cmd[2] if cmd[0] == "sh" else " ".join(cmd))


@pytest.mark.parametrize("cmd", [("bash", "tests/fumaca-x.sh"), ("tests/fumaca-x.sh", "/srv/x"), ("tests/fumaca-x.sh", "a/b"),
                                 ("sh", "-c", "tests/fumaca-x.sh > ../log"), ("sh", "-c", "cd . && tests/fumaca-x.sh"),
                                 ("sh", "-c", "tests/fumaca-x.sh; echo $(id)"), ("sh", "-c", "X=1 tests/fumaca-x.sh")])
def test_o_que_mexe_com_a_forja_roda_na_forja(p, cmd):
    ponte = com_ponte(p)
    r = p.flock(*cmd)
    ponte.parar.set()
    assert r.returncode == 0 and rodou_aqui(p) and not ponte.pedidos


@pytest.mark.parametrize("nome", ["fumaca-pydata", "fumaca-externos", "fumaca-ros-deb"])
def test_fumaca_que_usa_deb_compilado_roda_na_forja(p, nome):
    """dist/ fica fora do git: lá faltariam os .deb que a forja tem, e a fumaça voltaria como falha."""
    (p.dir / "tests/fumaca-x.sh").rename(p.dir / f"tests/{nome}.sh")
    p.commit()
    ponte = com_ponte(p)
    r = p.flock(f"tests/{nome}.sh")
    ponte.parar.set()
    assert r.returncode == 0 and rodou_aqui(p) and not ponte.pedidos


def test_falha_de_la_e_falha_aqui(p):
    ponte = com_ponte(p, 3)
    r = p.flock("tests/fumaca-x.sh")
    ponte.parar.set()
    assert r.returncode == 3 and not rodou_aqui(p)


def test_sem_ponte_com_pasta_mexida_ou_a_pedido_roda_aqui(p):
    assert "fumaça de verdade" in p.flock("tests/fumaca-x.sh").stdout                     # sem ponte
    ponte = com_ponte(p, 98)
    assert "fumaça de verdade" in p.flock("tests/fumaca-x.sh").stdout and len(ponte.pedidos) == 1      # ela não conseguiu
    for v in ("1", "vm"):
        assert "fumaça de verdade" in p.flock("tests/fumaca-x.sh", GROS_AQUI=v).stdout
    p.escrever("solto.txt", "x")
    assert "fumaça de verdade" in p.flock("tests/fumaca-x.sh").stdout and len(ponte.pedidos) == 1
    ponte.parar.set()


def test_mesmo_comando_na_mesma_arvore_ja_tem_resposta(p):
    ponte = com_ponte(p, 0, 0)
    for _ in range(2):
        assert p.flock("tests/fumaca-x.sh").returncode == 0
    nomes = {f.name for f in (p.tmp / "ponte/respostas").iterdir()}
    assert len(nomes) == 2                                                                # um .log e um .rc
    ponte.parar.set()
