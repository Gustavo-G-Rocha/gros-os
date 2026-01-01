"""Pontos de extensão (ADR 0002, adendo): módulos do gros, `gros dev`, vizinhos do operar.py, montar.d, mk/ e
fumaca-agente.d. Cada parte do GROS entra por um arquivo dela; aqui se prova com partes de mentira, numa cópia."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Linux")

DA_CASA = "version,versao,doctor,theme,svc,install,remove,apps,snapshot,ros,agent,claude,ask"


@pytest.fixture
def copia(tmp_path):
    """tools/gros e agent/ numa pasta à parte, sem as extensões que o repositório já tiver."""
    raiz = tmp_path / "repo"
    fora = shutil.ignore_patterns("__pycache__", "_dev_*.py", "pendencias.py", "gasto.py", "remoto.py")
    for pasta in ("tools/gros", "agent"):
        shutil.copytree(RAIZ / pasta, raiz / pasta, ignore=fora)
    etc = tmp_path / "etc"
    etc.mkdir()
    shutil.copy(RAIZ / "distro.conf", etc / "distro.conf")
    (etc / "agent.level").write_text("1\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GROS_")}
    env.update(GROS_ETC=str(etc), GROS_LIB=str(tmp_path / "lib-vazia"), HOME=str(tmp_path / "home"), LANG="C.UTF-8", COLUMNS="200",
               GROS_ESTADO_AGENTE=str(tmp_path / "estado"), GROS_REGISTRO_DIR=str(tmp_path / "registro"),
               GROS_REGISTRO_SOCK=str(tmp_path / "x.sock"), GROS_JOURNAL=str(tmp_path / "journal"))

    def gros(*args):
        return subprocess.run([sys.executable, "-I", str(raiz / "tools/gros/gros"), *args], capture_output=True, text=True,
                              env=env, stdin=subprocess.DEVNULL, timeout=60)
    gros.cli, gros.agente, gros.env = raiz / "tools/gros/cli", raiz / "agent", env
    return gros


# ------------------------------------------------------------------ comandos da casa

def test_comandos_na_ordem_de_sempre_e_nomes_no_principal(copia):
    r = copia("--help")
    assert r.returncode == 0 and r.stderr == ""
    assert "{" + DA_CASA + "," in r.stdout
    codigo = ("import runpy, sys; m = runpy.run_path(sys.argv[1], run_name='gros_teste')\n"
              "print([n for n in sys.argv[2].split() if n not in m])")
    nomes = ("conf erro root saida rodar tem ajuste ETC LIB SUDO ROS_RAIZ ROS_BIN ler_ros_env ros_qt ros_variaveis ros_distro "
             "snapshot_iniciado faixa_undo gancho_do_apt promover_snapshot SNAP_DIR tabela_de_servicos TEMA_GLOBAL cmd_theme cmd_svc "
             "cmd_install cmd_remove cmd_apps cmd_snapshot cmd_ros cmd_agent cmd_claude cmd_doctor cmd_version")
    r = subprocess.run([sys.executable, "-c", codigo, str(copia.cli.parent / "gros"), nomes], capture_output=True, text=True)
    assert r.stdout.strip() == "[]", r.stdout + r.stderr


def test_modulo_da_casa_quebrado_ou_ausente_so_leva_o_comando_dele(copia):
    (copia.cli / "snapshot.py").write_text("isto não é python\n")
    (copia.cli / "tema.py").unlink()
    r = copia("version")
    assert r.returncode == 0 and r.stdout.startswith("GROS ")
    assert "módulo snapshot.py ignorado" in r.stderr and "módulo tema.py ignorado" in r.stderr
    r = copia("doctor", "--brief")
    assert r.stdout.startswith("GROS · ") and "Traceback" not in r.stderr
    assert copia("svc", "status", "nada").returncode == 1
    assert copia("snapshot", "list").returncode == 2


def test_modulo_que_chama_exit_nao_leva_o_gros_junto(copia):
    (copia.cli / "ros.py").write_text("import sys\nsys.exit(5)\n")
    (copia.cli / "novo.py").write_text("def registrar(sub, gros):\n    raise SystemExit(6)\n")
    (copia.cli / "_dev_falso.py").write_text(DEV)
    (copia.cli / "_dev_ruim.py").write_text("def registrar(sub, gros):\n    raise SystemExit(4)\n")
    (copia.agente / "operar.py").write_text("raise SystemExit(8)\n")
    (copia.agente / "pendencias.py").write_text("raise SystemExit(9)\n")
    r = copia("version")
    assert r.returncode == 0 and r.stdout.startswith("GROS ")
    for arq in ("ros.py", "novo.py", "_dev_ruim.py"):
        assert f"{arq} ignorado" in r.stderr
    assert copia("dev", "falso", "status").returncode == 0
    # o botão de emergência vale mesmo assim; com programas falsos, para não derrubar o Claude de quem roda a suíte
    bin_ = copia.cli.parents[3] / "bin"
    bin_.mkdir()
    for p in ("pkill", "systemctl", "sudo"):
        (bin_ / p).write_text(f'#!/bin/sh\necho "{p} $*" >> "{bin_}/chamados"\n')
        (bin_ / p).chmod(0o755)
    copia.env["PATH"] = f"{bin_}:{os.environ['PATH']}"
    copia.env["USER"] = "ana"
    r = copia("agent", "stop")
    assert "operação do agente indisponível (8)" in r.stderr and r.returncode != 8
    assert "pkill -TERM -u ana -x claude" in (bin_ / "chamados").read_text()
    r = copia("agent", "liberar", "x")
    assert r.returncode == 1 and "pendencias.py do agente ignorado (9)" in r.stderr and "só roda num terminal" in r.stderr


# ------------------------------------------------------------------ gros dev

DEV = """
def registrar(sub, gros):
    p = sub.add_parser("falso")
    p.add_argument("acao", choices=["preparar", "status"])
    p.set_defaults(f=lambda a: print(gros.conf()["distro"]["nome"], a.assunto, a.acao))
    return ["falso"]
"""


def test_gros_dev_carrega_os_assuntos(copia):
    r = copia("dev")
    assert r.returncode == 2 and "invalid choice: 'dev'" in r.stderr         # sem assunto, o comando não existe
    (copia.cli / "_dev_falso.py").write_text(DEV)
    (copia.cli / "_dev_ruim.py").write_text("raise RuntimeError('estragado')\n")
    r = copia("dev", "falso", "preparar")
    assert (r.returncode, r.stdout) == (0, "GROS falso preparar\n"), r.stderr
    assert "_dev_ruim.py ignorado (estragado)" in r.stderr
    assert copia("dev", "falso", "outra").returncode == 2
    assert copia("dev").returncode == 2


# ------------------------------------------------------------------ gros agent × agent/{pendencias,remoto,gasto}.py

CLI = "def cli(acao, valor):\n    print('NOME', acao, valor)\n    return 7\n"


def test_gros_agent_desvia_para_os_vizinhos(copia):
    assert copia("agent", "remote", "on").returncode == 3                    # ainda não construído
    assert "invalid choice: 'pendencias'" in copia("agent", "pendencias").stderr
    assert "só roda num terminal" in copia("agent", "liberar", "x").stderr   # o de hoje
    for nome in ("remoto", "pendencias"):
        (copia.agente / f"{nome}.py").write_text(CLI.replace("NOME", nome))
    for args, saida in ((("remote", "on"), "remoto remote on"), (("pendencias",), "pendencias pendencias None"),
                        (("liberar", "ab12"), "pendencias liberar ab12"), (("resolver", "ab12"), "pendencias resolver ab12")):
        r = copia("agent", *args)
        assert (r.returncode, r.stdout.strip()) == (7, saida), r.stderr


def test_vizinho_quebrado_deixa_o_comportamento_de_antes(copia):
    for nome in ("remoto", "pendencias"):
        (copia.agente / f"{nome}.py").write_text("raise RuntimeError('estragado')\n")
    r = copia("agent", "remote")
    assert r.returncode == 3 and "remoto.py do agente ignorado (estragado)" in r.stderr
    r = copia("agent", "liberar", "x")
    assert r.returncode == 1 and "só roda num terminal" in r.stderr


def test_status_soma_os_vizinhos_e_aguenta_os_quebrados(copia):
    antes = json.loads(copia("agent", "status", "json").stdout)
    assert "gasto" not in antes and antes["parado"] is False
    texto_antes = copia("agent", "status").stdout
    (copia.agente / "gasto.py").write_text(
        "def estado():\n    return {'gasto': {'hoje': 0.1}, 'parado': True, 'nivel': 3}\n"
        "def linhas():\n    return ['gasto hoje: 0.10']\n")
    (copia.agente / "pendencias.py").write_text("import sys\nsys.exit(9)\n")
    (copia.agente / "remoto.py").write_text("def estado():\n    return 5\ndef linhas():\n    raise ValueError('x')\n")
    r = copia("agent", "status", "json")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == {**antes, "gasto": {"hoje": 0.1}}         # só acrescenta: parado e nivel são os dele
    assert "pendencias.py do agente ignorado" in r.stderr and "remoto.py do agente ignorado" in r.stderr
    r = copia("agent", "status")
    assert (r.returncode, r.stdout) == (0, texto_antes + "gasto hoje: 0.10\n"), r.stderr


# ------------------------------------------------------------------ montar.d, mk/ e fumaca-agente.d

@pytest.mark.skipif(not shutil.which("dpkg-deb"), reason="precisa do dpkg-deb")
def test_montar_d_roda_depois_do_montar_em_ordem(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(RAIZ, repo, symlinks=True,
                    ignore=shutil.ignore_patterns(".git", "build", "dist", "docs", "__pycache__", "saida", "fixos"))
    pacote = repo / "packages/gros-falso"
    (pacote / "montar.d").mkdir(parents=True)
    (pacote / "control").write_text("Package: gros-falso\nSection: misc\nPriority: optional\nArchitecture: all\n"
                                    "Description: pacote de mentira\n Só para o teste.\n")
    anota = 'mkdir -p "$1/usr/share/gros"\ntest -f "$2/distro.conf"\necho {} >> "$1/usr/share/gros/ordem"\n'
    (pacote / "montar").write_text(anota.format("montar"))
    (pacote / "montar.d/20-b.sh").write_text(anota.format("vinte"))
    (pacote / "montar.d/10-a.sh").write_text(anota.format("dez"))
    (pacote / "montar.d/LEIA-ME.md").write_text("não é gancho\n")

    def montar():
        return subprocess.run(["bash", "tools/build-deb.sh", "gros-falso"], cwd=repo, capture_output=True, text=True, timeout=300)
    r = montar()
    assert r.returncode == 0, r.stdout + r.stderr
    deb = next((repo / "dist").glob("gros-falso_*.deb"))
    subprocess.run(["dpkg-deb", "-x", str(deb), str(tmp_path / "x")], check=True)
    assert (tmp_path / "x/usr/share/gros/ordem").read_text().split() == ["montar", "dez", "vinte"]
    deb.unlink()
    (pacote / "montar.d/30-c.sh").write_text("exit 4\n")
    assert montar().returncode != 0 and not deb.exists(), "parte que falha tem de parar a montagem"


@pytest.mark.skipif(not shutil.which("make"), reason="precisa do make")
def test_makefile_carrega_mk(tmp_path):
    shutil.copy(RAIZ / "Makefile", tmp_path / "Makefile")
    assert (RAIZ / "Makefile").read_text(encoding="utf-8").splitlines()[-1] == "-include mk/*.mk"
    make = ["make", "-s", "-C", str(tmp_path), "--no-print-directory"]
    assert subprocess.run([*make, "-n", "limpar"], capture_output=True).returncode == 0      # sem mk/ continua valendo
    (tmp_path / "mk").mkdir()
    (tmp_path / "mk/falso.mk").write_text(".PHONY: falso\nfalso:\n\t@echo alvo falso\n")
    r = subprocess.run([*make, "falso"], capture_output=True, text=True)
    assert (r.returncode, r.stdout) == (0, "alvo falso\n"), r.stderr


def test_fumaca_agente_carrega_as_partes_antes_da_remocao(tmp_path):
    t = (RAIZ / "tests/fumaca-agente.sh").read_text(encoding="utf-8")
    laco = t[t.index('for parte in "$RAIZ"/tests/fumaca-agente.d/*.sh'):t.index('echo ">> remoção"')]
    script = 'set -euo pipefail\nRAIZ="$1"\nconfere() { echo "confere $1"; }\n' + laco + "echo fim\n"

    def rodar():
        return subprocess.run(["bash", "-c", script, "x", str(tmp_path)], capture_output=True, text=True)
    assert rodar().stdout == "fim\n"
    (tmp_path / "tests/fumaca-agente.d").mkdir(parents=True)
    (tmp_path / "tests/fumaca-agente.d/falsa.sh").write_text('confere "parte de mentira"\n')
    assert rodar().stdout == ">> falsa\nconfere parte de mentira\nfim\n"
