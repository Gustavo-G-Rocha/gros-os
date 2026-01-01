"""Compilar ROS sem derrubar a máquina: wrapper do colcon, workspaces, terminal ROS, rosdep, logs e doctor (ADR 0031)."""
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
GROS = RAIZ / "tools/gros/gros"
DESKTOP = RAIZ / "packages/gros-desktop/raiz"
BIN = DESKTOP / "usr/lib/gros/ros/bin"
GB = 2**30
so_linux = pytest.mark.skipif(sys.platform == "win32", reason="Linux")

# colcon de mentira: guarda como foi chamado e, no build, deixa um log como o do colcon 0.20
FALSO_COLCON = r'''#!/usr/bin/python3 -I
import json, os, sys
v = ("MAKEFLAGS CMAKE_BUILD_PARALLEL_LEVEL CMAKE_GENERATOR CMAKE_C_COMPILER_LAUNCHER CMAKE_CXX_COMPILER_LAUNCHER LDFLAGS "
     "COLCON_MIXIN_PATH ROS_DISTRO").split()
with open(os.environ["FALSO"] + "/colcon.jsonl", "a") as f:
    f.write(json.dumps({"args": sys.argv[1:], "cwd": os.getcwd(), **{k: os.environ.get(k) for k in v}}) + "\n")
fim = json.loads(os.environ.get("FALSO_FIM", "{}"))
if "build" in sys.argv and fim:
    n = len([d for d in (os.listdir("log") if os.path.isdir("log") else []) if d != "latest_build"])
    os.makedirs(f"log/build_{n}")
    if os.path.lexists("log/latest_build"):
        os.unlink("log/latest_build")
    os.symlink(f"build_{n}", "log/latest_build")
    with open("log/latest_build/events.log", "w") as f:
        for p, rc in fim.items():
            os.makedirs(f"log/latest_build/{p}")
            f.write("[0.001] (%s) JobQueued: {'identifier': '%s', 'dependencies': OrderedDict()}\n" % (p, p))
            if rc is not None:
                f.write("[9.001] (%s) JobEnded: {'identifier': '%s', 'rc': %r}\n" % (p, p, rc))
            with open(f"log/latest_build/{p}/stdout_stderr.log", "w") as g:
                g.write("[1/2] Building CXX object x.o\n/src/a.cpp:1:20: \x1b[01;31merror: \x1b[m'xis' was not declared\n"
                        "    1 | int main(){ return xis; }\nninja: build stopped: subcommand failed.\n")
sys.exit(int(any(isinstance(rc, int) and rc for rc in fim.values())))
'''
FALSO_SYSTEMD = '''#!/bin/sh
echo "$*" >> "$FALSO/systemd-run.log"
[ -e "$FALSO/sem-systemd" ] && exit 1
while [ "$1" != -- ]; do shift; done
shift; exec "$@"
'''


def executavel(p, texto):
    p.write_text(texto, encoding="utf-8")
    p.chmod(0o755)


class Amb:
    def __init__(self, tmp):
        self.tmp, self.bin, self.casa = tmp, tmp / "bin", tmp / "casa"
        for d in (self.bin, self.casa, tmp / "proc", tmp / "etc", tmp / "run", tmp / "ws/src", tmp / "opt/lyrical/lib"):
            d.mkdir(parents=True)
        executavel(self.bin / "colcon", FALSO_COLCON)
        executavel(self.bin / "systemd-run", FALSO_SYSTEMD)
        executavel(self.bin / "gros", f'#!/bin/sh\nexec "{sys.executable}" -I "{GROS}" "$@"\n')
        for n in ("ninja", "ccache", "mold"):
            executavel(self.bin / n, "#!/bin/sh\n")
        shutil.copy(RAIZ / "distro.conf", tmp / "etc")
        (tmp / "opt/lyrical/setup.bash").write_text("export ROS_DISTRO=lyrical\n")
        self.ws = tmp / "ws"
        self.env = {"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": str(self.casa), "LANG": "C.UTF-8", "FALSO": str(tmp), "TERM": "xterm",
                    "GROS_PROC": str(tmp / "proc"), "GROS_ETC": str(tmp / "etc"), "GROS_MIXINS": str(RAIZ / "ros/colcon"),
                    "GROS_ROS_RAIZ": str(tmp / "opt"), "GROS_ROS_BIN": str(BIN), "GROS_SHARE": str(DESKTOP / "usr/share/gros"),
                    "GROS_LIB": str(tmp / "sem-lib"), "GROS_RUN": str(tmp / "run")}
        self.ram(8, 4)

    def ram(self, livre, cpus, total=16):
        (self.tmp / "proc/meminfo").write_text(f"MemTotal: {total * 2**20} kB\nMemAvailable: {int(livre * 2**20)} kB\n")
        self.env["GROS_TESTE_CPUS"] = str(cpus)

    def rodar(self, *args, cwd=None, **extra):
        env = {k: v for k, v in {**self.env, **extra}.items() if v is not None}
        return subprocess.run([str(a) for a in args], cwd=cwd or self.ws, env=env, capture_output=True, text=True, timeout=400,
                              stdin=subprocess.DEVNULL)

    def colcon(self, *args, **extra):
        """Chama o wrapper e devolve (resultado, como o colcon de verdade foi chamado)."""
        r = self.rodar(BIN / "colcon", *args, **extra)
        return r, self.chamadas()[-1]

    def gros(self, *args, **extra):
        return self.rodar(self.bin / "gros", *args, **extra)

    def chamadas(self):
        return [json.loads(l) for l in (self.tmp / "colcon.jsonl").read_text().splitlines()]


@pytest.fixture
def amb(tmp_path):
    if sys.platform == "win32":
        pytest.skip("Linux")
    if os.geteuid() == 0:
        pytest.skip("como root não há systemd de usuário")
    return Amb(tmp_path)


def modulo(caminho, nome):
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader(nome, importlib.machinery.SourceFileLoader(nome, str(caminho))))
    sys.modules[nome] = m                                         # o dataclass do construir.py procura o módulo aqui
    sys.dont_write_bytecode, antes = True, sys.dont_write_bytecode
    m.__spec__.loader.exec_module(m)
    sys.dont_write_bytecode = antes
    return m


# ------------------------------------------------------------------ wrapper: a conta

@pytest.mark.parametrize("livre, cpus, pacotes, tarefas", [(1.5, 4, 1, 1), (4, 4, 1, 2), (8, 4, 2, 2), (16, 12, 2, 4), (16, 4, 2, 2)])
def test_tarefas_pela_ram_livre(amb, livre, cpus, pacotes, tarefas):
    amb.ram(livre, cpus)
    r, c = amb.colcon("build")
    assert r.returncode == 0, r.stderr
    assert c["args"] == ["build", "--symlink-install", "--parallel-workers", str(pacotes)]
    assert c["MAKEFLAGS"] == f"-j{tarefas}" and c["CMAKE_BUILD_PARALLEL_LEVEL"] == str(tarefas)
    assert c["CMAKE_GENERATOR"] == "Ninja" and c["LDFLAGS"] == "-fuse-ld=mold"
    assert c["CMAKE_C_COMPILER_LAUNCHER"] == c["CMAKE_CXX_COMPILER_LAUNCHER"] == "ccache"


def test_fila_unica_com_o_ninja_novo(amb):
    """Do Ninja 1.13 em diante a soma é que tem limite: quem compila sozinho usa todas as tarefas. O usuário ainda vence."""
    executavel(amb.bin / "ninja", "#!/bin/sh\necho 1.13.2\n")
    # o colcon de mentira conta as fichas da fila
    executavel(amb.bin / "colcon", FALSO_COLCON.replace("fim = json", """m = os.environ.get("MAKEFLAGS", "").split("fifo:")
if len(m) == 2:
    fd = os.open(m[1], os.O_RDWR | os.O_NONBLOCK)
    open(os.environ["FALSO"] + "/fichas", "w").write(m[1] + " " + os.read(fd, 999).decode())
fim = json""", 1))
    for livre, cpus, args, juntos, fichas in ((14, 12, [], 2, 5), (4, 4, [], 1, 1), (1, 4, [], 1, 0), (8, 4, ["--parallel-workers", "3"], 3, 1)):
        amb.ram(livre, cpus)
        (amb.tmp / "fichas").unlink(missing_ok=True)
        if fichas == 0:
            assert "tarefas ao todo: 1 " in amb.colcon("build", *args)[0].stderr
            continue
        r, c = amb.colcon("build", *args)
        assert r.returncode == 0 and f"pacotes juntos: {juntos}, tarefas ao todo: {juntos + fichas} " in r.stderr, r.stderr
        fifo, achadas = (amb.tmp / "fichas").read_text().split()
        assert achadas == "+" * fichas and c["MAKEFLAGS"] == f"-j{fichas + 1} --jobserver-auth=fifo:{fifo}"
        assert c["CMAKE_BUILD_PARALLEL_LEVEL"] is None and not Path(fifo).parent.exists()
    assert "jobserver" not in amb.colcon("build", MAKEFLAGS="-j3")[1]["MAKEFLAGS"]
    c = amb.colcon("build", CMAKE_BUILD_PARALLEL_LEVEL="2")[1]
    assert "jobserver" not in c["MAKEFLAGS"] and c["CMAKE_BUILD_PARALLEL_LEVEL"] == "2"
    executavel(amb.bin / "ninja", "#!/bin/sh\necho 1.12.1\n")
    assert "jobserver" not in amb.colcon("build")[1]["MAKEFLAGS"]


def test_teto_de_memoria_num_escopo_do_usuario(amb):
    amb.ram(8, 4, total=16)
    r, _ = amb.colcon("build")
    linha = (amb.tmp / "systemd-run.log").read_text().splitlines()[-1]
    reserva = 16 * GB // 12
    assert linha.startswith("--user --scope ")
    assert f"MemoryMax={8 * GB - reserva}" in linha and f"MemorySwapMax={reserva}" in linha
    assert "OOMPolicy=continue" in linha and "--unit=gros-colcon-" in linha
    assert "teto de 6,7 GB" in r.stderr


def test_sem_systemd_de_usuario_compila_e_avisa(amb):
    (amb.tmp / "sem-systemd").touch()
    r, c = amb.colcon("build")
    assert r.returncode == 0 and c["args"][0] == "build" and "SEM teto de memória" in r.stderr


# ------------------------------------------------------------------ wrapper: o usuário vence

def test_linha_de_comando_vence(amb):
    amb.ram(16, 12)
    _, c = amb.colcon("--log-base", "l", "build", "--parallel-workers", "4", "--cmake-args", "-GUnix Makefiles", "-DX=1")
    assert c["args"] == ["--log-base", "l", "build", "--symlink-install", "--parallel-workers", "4", "--cmake-args",
                         "-GUnix Makefiles", "-DX=1"]
    assert c["MAKEFLAGS"] == "-j2"                                # 8 tarefas ÷ 4 pacotes
    assert amb.colcon("build", "--executor=sequential")[1]["MAKEFLAGS"] == "-j8"
    c = amb.colcon("build", "--packages-select", "so_um", "--symlink-install")[1]
    assert c["MAKEFLAGS"] == "-j8" and c["args"].count("--symlink-install") == 1


def test_ambiente_do_usuario_vence(amb):
    amb.ram(16, 12)
    _, c = amb.colcon("build", MAKEFLAGS="-j3", CMAKE_GENERATOR="Unix Makefiles", LDFLAGS="-fuse-ld=lld", CMAKE_CXX_COMPILER_LAUNCHER="")
    assert c["MAKEFLAGS"] == "-j3" and c["CMAKE_BUILD_PARALLEL_LEVEL"] == "3" and c["args"][-1] == "2"      # 2 × 3 ≤ 8
    assert c["CMAKE_GENERATOR"] == "Unix Makefiles" and c["LDFLAGS"] == "-fuse-ld=lld" and c["CMAKE_CXX_COMPILER_LAUNCHER"] == ""
    # o -j que o `gros ros on` pôs não é do usuário: a conta é refeita
    assert amb.colcon("build", MAKEFLAGS="-j7", GROS_MAKEFLAGS="-j7")[1]["MAKEFLAGS"] == "-j4"


def test_colcon_defaults_vence(amb):
    (amb.ws / "colcon_defaults.yaml").write_text("build:\n  symlink-install: false\n  parallel-workers: 1\n")
    _, c = amb.colcon("build")
    assert c["args"] == ["build"] and c["MAKEFLAGS"] == "-j4"


def test_desligar(amb):
    for extra in ({"GROS_COLCON": "0"}, {}):
        _, c = amb.colcon("build", "x", MAKEFLAGS=None, **extra)
        assert c["args"] == ["build", "x"] and c["MAKEFLAGS"] is c["CMAKE_GENERATOR"] is None
        (amb.casa / ".config/gros").mkdir(parents=True, exist_ok=True)
        (amb.casa / ".config/gros/ros.conf").write_text("[colcon]\nligado = nao\n")
    assert not (amb.tmp / "systemd-run.log").exists()


def test_outros_subcomandos_passam_intactos(amb):
    for args in (["list", "-n"], ["--log-level", "build", "info"], ["build", "--help"], []):
        r, c = amb.colcon(*args)
        assert c["args"] == args and c["CMAKE_GENERATOR"] is None and r.stderr == ""


def test_colcon_test_avisa_dos_pacotes_sem_testes(amb):
    for p, v in (("com", "ON"), ("sem", "OFF")):
        (amb.ws / "build" / p).mkdir(parents=True)
        (amb.ws / "build" / p / "CMakeCache.txt").write_text(f"X:BOOL=OFF\nBUILD_TESTING:BOOL={v}\n")
    r, c = amb.colcon("test")
    assert c["args"] == ["test"] and "BUILD_TESTING=OFF): sem." in r.stderr
    assert amb.colcon("test", "--packages-select", "com")[0].stderr == ""


# ------------------------------------------------------------------ wrapper: mixins, erros e falta de memória

def test_mixins_do_gros_sem_atropelar_os_do_usuario(amb):
    nomes = lambda c: [Path(p).name for p in c["COLCON_MIXIN_PATH"].split(":")]  # noqa: E731
    assert nomes(amb.colcon("mixin", "show")[1]) == ["ccache", "mold", "ninja", "release", "sem-testes"]
    d = amb.casa / ".colcon/mixin/default"
    d.mkdir(parents=True)
    (d / "meu.mixin").write_text("build:\n  release:\n    cmake-args: ['-DMEU=1']\n")
    assert nomes(amb.colcon("build", COLCON_MIXIN_PATH="/meus")[1]) == ["meus", "ccache", "mold", "ninja", "sem-testes"]
    assert (d / "meu.mixin").exists()


def test_mixins_sao_o_que_o_nome_diz():
    yaml = pytest.importorskip("yaml")
    lidos = {p.parent.name: yaml.safe_load(p.read_text())["build"] for p in (RAIZ / "ros/colcon").glob("*/*.mixin")}
    assert all(list(v) == [k] for k, v in lidos.items()) and set(lidos) == {"release", "ccache", "mold", "ninja", "sem-testes"}
    assert lidos["sem-testes"]["sem-testes"]["cmake-args"] == ["-DBUILD_TESTING=OFF"]


def test_erro_do_compilador_aparece_na_tela(amb):
    """O Ninja escreve o erro na saída comum e o colcon só mostra a de erro: sem o wrapper sairia só "Failed"."""
    r, _ = amb.colcon("build", FALSO_FIM='{"bom": 0, "ruim": 1, "parado": "SIGINT"}')
    assert r.returncode == 1
    assert "ruim não compilou" in r.stderr and "/src/a.cpp:1:20: error: 'xis' was not declared" in r.stderr
    assert "build stopped" not in r.stderr and "parado não" not in r.stderr


@so_linux
def test_falta_de_memoria_mata_so_o_compilador(tmp_path):
    """Num escopo de verdade: quem passa do teto morre, o colcon termina e o wrapper explica."""
    if os.geteuid() == 0 or subprocess.run(["systemd-run", "--user", "--scope", "-q", "true"], capture_output=True).returncode:
        pytest.skip("sem systemd de usuário")
    executavel(tmp_path / "colcon", f"#!/bin/sh\n{sys.executable} -c 'x = b\"x\" * 300000000'\necho \"compilador saiu com $?\"; exit 1\n")
    limites = {"livre": GB, "pacotes": 2, "tarefas": 1, "teto": 80 * 2**20, "teto_swap": 0}
    for _ in range(3):         # com a forja lotada, o systemd do usuário às vezes nem responde ao pedido do escopo
        r = subprocess.run(["systemd-run", "--user", "--scope", "-q", "--collect", f"--unit=gros-colcon-teste-{os.getpid()}", "-p", "MemoryMax=80M",
                            "-p", "MemorySwapMax=0", "-p", "OOMPolicy=continue", "--", sys.executable, "-I", str(BIN / "colcon"), "--gros-rodar",
                            str(tmp_path / "colcon"), "build"], capture_output=True, text=True, cwd=tmp_path, timeout=120,
                           env=dict(os.environ, GROS_COLCON_DENTRO=json.dumps(limites), GROS_COLCON_RELATORIO=str(tmp_path / "rel")))
        if "Connection timed out" not in r.stderr:
            break
    assert r.returncode == 1 and "compilador saiu com 137" in r.stdout, r.stdout + r.stderr
    assert "faltou memória: 1 processo(s)" in r.stderr
    assert json.loads((tmp_path / "rel").read_text())["mortos"] == 1


# ------------------------------------------------------------------ gros ros novo e build

def test_novo_workspace(amb):
    r = amb.gros("ros", "novo", "meu-robo", "--json")
    assert r.returncode == 0, r.stderr
    ws = amb.casa / "ros_ws/meu-robo"
    assert json.loads(r.stdout) == {"ok": True, "workspace": str(ws), "git": True}
    assert (ws / "src").is_dir() and (ws / ".git").is_dir() and "build/" in (ws / ".gitignore").read_text()
    claude = (ws / "CLAUDE.md").read_text()
    assert "# meu-robo" in claude and "@NOME@" not in claude and "pip install" in claude and "lite" in claude
    assert 'gros ros on "$PWD"' in (ws / ".envrc").read_text()
    assert "symlink-install: true" in (ws / "colcon_defaults.yaml").read_text()


def test_novo_nunca_sobrescreve_nem_sai_de_ros_ws(amb):
    d = amb.casa / "ros_ws/tem"
    d.mkdir(parents=True)
    r = amb.gros("ros", "novo", "tem")
    assert r.returncode == 1 and "já existe" in r.stderr and list(d.iterdir()) == []
    for ruim in ("../fora", "a/b", ".oculto", "-x", "", "a b"):
        assert amb.gros("ros", "novo", "--", ruim).returncode == 2, ruim
    assert amb.gros("ros", "novo").returncode == 2
    assert sorted(p.name for p in (amb.casa / "ros_ws").iterdir()) == ["tem"]


def test_build_json(amb):
    r = amb.gros("ros", "build", str(amb.ws), "ruim", "--json", FALSO_FIM='{"bom": 0, "ruim": 1, "depois": null}')
    j = json.loads(r.stdout)
    assert r.returncode == j["codigo"] == 1 and j["ok"] is False and j["workspace"] == str(amb.ws)
    assert j["pacotes_ok"] == ["bom"] and j["nao_compilados"] == ["depois"]
    assert j["falhos"][0]["pacote"] == "ruim" and "error: 'xis'" in j["falhos"][0]["erro"][0] and Path(j["falhos"][0]["log"]).is_file()
    assert j["limites"]["pacotes_juntos"] == 2 and j["limites"]["tarefas_por_pacote"] == 2
    c = amb.chamadas()[-1]
    assert c["cwd"] == str(amb.ws) and c["args"][-2:] == ["--packages-up-to", "ruim"]
    assert c["ROS_DISTRO"] == "lyrical" and c["MAKEFLAGS"] == "-j2"       # carregou o ambiente e refez a conta


def test_build_resumo_e_workspace(amb):
    (amb.casa / "ros_ws/robo/src").mkdir(parents=True)
    (amb.ws / "src/fundo").mkdir()
    r = amb.gros("ros", "build", "robo", FALSO_FIM='{"a": 0, "b": 0}')
    assert r.returncode == 0 and "Compilou: 2 ok" in r.stdout and amb.chamadas()[-1]["cwd"].endswith("ros_ws/robo")
    r = amb.gros("ros", "build", "a", cwd=amb.ws / "src/fundo", FALSO_FIM='{"a": 0}', GROS_COLCON="0")     # sobe até o workspace
    assert r.returncode == 0 and "Compilou: 1 ok" in r.stdout and amb.chamadas()[-1]["cwd"] == str(amb.ws)
    r = amb.gros("ros", "build", "nao_ha", FALSO_FIM='{"a": 0}')
    assert r.returncode == 1 and "não existe neste workspace: nao_ha" in r.stderr
    assert amb.gros("ros", "build", cwd=amb.casa).returncode == 2 and amb.gros("ros", "build", "/tmp").returncode == 2


def test_build_avisa_em_modo_ros(amb):
    (amb.tmp / "run/modo").write_text("ros uid=1000\n")
    r = amb.gros("ros", "build", "--json", FALSO_FIM='{"a": 0}')
    assert "Modo ROS ligado" in r.stderr and "Modo ROS ligado" in json.loads(r.stdout)["avisos"][0]


@so_linux
@pytest.mark.skipif(not (Path("/opt/ros/lyrical").is_dir() and shutil.which("colcon") and shutil.which("mold")), reason="precisa do ROS")
def test_de_verdade_novo_e_build_com_ccache_e_mold(amb):
    for n in ("colcon", "systemd-run", "ninja", "ccache", "mold"):
        (amb.bin / n).unlink()
    env = {"GROS_ROS_RAIZ": "/opt/ros", "CCACHE_DIR": str(amb.tmp / "cc"), "XDG_RUNTIME_DIR": os.environ.get("XDG_RUNTIME_DIR")}
    assert amb.gros("ros", "novo", "teste").returncode == 0
    ws = amb.casa / "ros_ws/teste"
    (ws / "src/ola").mkdir()
    (ws / "src/ola/CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.20)\nproject(ola CXX)\nadd_executable(ola ola.cpp)\n"
                                               "install(TARGETS ola DESTINATION bin)\n")
    (ws / "src/ola/ola.cpp").write_text("int main() { return 0; }\n")
    r = amb.gros("ros", "build", "teste", "--json", **env)
    assert r.returncode == 0 and json.loads(r.stdout)["pacotes_ok"] == ["ola"], r.stdout + r.stderr
    cache = (ws / "build/ola/CMakeCache.txt").read_text()
    assert "CMAKE_GENERATOR:INTERNAL=Ninja" in cache
    assert b"mold" in (ws / "build/ola/ola").read_bytes()
    st = subprocess.run(["ccache", "--print-stats"], env=dict(os.environ, CCACHE_DIR=env["CCACHE_DIR"]), capture_output=True, text=True).stdout
    assert re.search(r"^cache_miss\s+[1-9]", st, re.M), st   # o teste do compilador, do CMake, também passa pelo ccache


# ------------------------------------------------------------------ gros ros on: terminal, eval e prompt

def no_terminal(amb, comandos, *args):
    """Digita num pseudoterminal: `gros ros on …` e depois os comandos. Devolve tudo que apareceu."""
    import pty
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(amb.ws)
        os.execvpe("gros", ["gros", "ros", "on", *args], amb.env)
    os.write(fd, (comandos + "\nexit\n").encode())
    texto = b""
    while True:
        try:
            pedaco = os.read(fd, 65536)
        except OSError:
            break
        if not pedaco:
            break
        texto += pedaco
    os.waitpid(pid, 0)
    return texto.decode(errors="replace")


def test_ros_on_digitado_abre_terminal_com_o_ambiente(amb):
    (amb.ws / "install").mkdir()
    (amb.ws / "install/setup.bash").write_text(f"export COLCON_PREFIX_PATH={amb.ws}/install\n")
    (amb.casa / ".bashrc").write_text("PS1='$ '\n")
    t = no_terminal(amb, 'echo "distro=[$ROS_DISTRO] ws=[$COLCON_PREFIX_PATH]"', str(amb.ws))
    assert "distro=[lyrical]" in t and f"ws=[{amb.ws}/install]" in t
    assert "[ws dom:0]" in t and "export ROS_DOMAIN_ID" not in t


def test_ros_on_para_eval_nao_mudou(amb):
    r = amb.gros("ros", "on")
    assert r.returncode == 0 and r.stderr == ""
    linhas = r.stdout.splitlines()
    assert linhas[0] == f"source {amb.tmp}/opt/lyrical/setup.bash" and linhas[-1] == "export GROS_ROS=1"
    nomes = re.findall(r"^export (\w+)=", r.stdout, re.M)
    assert nomes == ["RCUTILS_COLORIZED_OUTPUT", "ROS_AUTOMATIC_DISCOVERY_RANGE", "ROS_DOMAIN_ID", "CCACHE_DIR", "MAKEFLAGS", "ROS_LOG_DIR", "GROS_ROS"]
    s = 'eval "$(gros ros on)"; eval "$(gros ros on)"; echo "$MAKEFLAGS|$GROS_MAKEFLAGS"'
    a, b = amb.rodar("bash", "-c", s).stdout.strip().split("|")
    assert a == b != ""
    assert amb.rodar("bash", "-c", s, MAKEFLAGS="-j9").stdout.strip() == "-j9|"
    assert amb.gros("ros", "on", "a", "b").returncode == 2


def test_prompt(amb):
    rc = DESKTOP / "usr/share/gros/ros/bashrc-ros"
    subprocess.run(["git", "init", "-q", "-b", "ramo-x", str(amb.ws)], check=True)
    ver = f'. {rc} >/dev/null; printf "%s\\n" "$PS1"; COLCON_PREFIX_PATH=/h/ros_ws/robo/install:/outro; _gros_prompt'
    (amb.casa / ".bashrc").write_text("PS1='meu> '\n")
    ps1, texto = amb.rodar("bash", "-c", ver).stdout.splitlines()
    assert ps1.endswith("meu> ") and r"\e[33m" in ps1 and "38;2" not in ps1
    assert texto == "[robo ramo-x dom:0] "
    (amb.casa / ".bashrc").write_text("PS1='$(__git_ps1) > '\n")          # o dele já mostra o ramo
    assert amb.rodar("bash", "-c", ver).stdout.splitlines()[1] == "[robo dom:0] "


# ------------------------------------------------------------------ rosdep, logs e pacote

def test_rosdep_atualiza_so_no_primeiro_uso(amb):
    executavel(amb.bin / "rosdep", '#!/bin/sh\necho "$1" >> "$FALSO/rosdep.log"\n'
               '[ "$1" = update ] && mkdir -p ~/.ros/rosdep/sources.cache && echo x > ~/.ros/rosdep/sources.cache/index\nexit 0\n')
    for args in (["--version"], ["install", "-y"], ["install", "-y"]):
        assert amb.rodar(BIN / "rosdep", *args).returncode == 0
    assert (amb.tmp / "rosdep.log").read_text().split() == ["--version", "update", "install", "install"]


@so_linux
def test_podar_logs_tira_o_mais_velho_ate_o_teto(tmp_path):
    d = tmp_path / ".local/state/ros/log"
    for i, horas in enumerate((50, 30, 10, 0)):
        (d / f"l{i}").mkdir(parents=True)
        (d / f"l{i}/x.log").write_bytes(os.urandom(600_000))
        os.utime(d / f"l{i}", (time.time() - horas * 3600,) * 2)
    podar = lambda mb: subprocess.run(["bash", str(RAIZ / "ros/logs/podar-logs"), mb], env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}, check=True)  # noqa: E731
    podar("10")
    assert len(list(d.iterdir())) == 4
    podar("1")
    assert [p.name for p in d.iterdir()] == ["l3"]
    podar("0")                                                             # o da última hora pode ser de um nó rodando
    assert [p.name for p in d.iterdir()] == ["l3"]


@so_linux
@pytest.mark.skipif(not shutil.which("systemd-tmpfiles"), reason="precisa do systemd-tmpfiles")
def test_limpeza_por_idade(tmp_path):
    """A regra de verdade com 1 s no lugar de 14 dias (o ctime não se falsifica): limpa dentro, a pasta fica."""
    (tmp_path / ".ros/log/velho").mkdir(parents=True)
    (tmp_path / ".ros/log/velho/launch.log").write_text("x")
    (tmp_path / ".ros/rosdep").write_text("não é log")
    conf = tmp_path / "gros-ros.conf"
    conf.write_text((RAIZ / "ros/logs/tmpfiles.conf").read_text().replace("14d", "1s"))
    time.sleep(2.1)
    r = subprocess.run(["systemd-tmpfiles", "--user", "--clean", str(conf)], env={**os.environ, "HOME": str(tmp_path)}, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert list((tmp_path / ".ros/log").iterdir()) == [] and (tmp_path / ".ros/rosdep").exists()
    assert not (tmp_path / ".local").exists()                              # tipo "e" não cria nada


@so_linux
def test_montar_poe_tudo_no_gros_ros_lite(tmp_path):
    subprocess.run(["bash", str(RAIZ / "packages/gros-ros-lite/montar.d/60-colcon.sh"), str(tmp_path), str(RAIZ)], check=True)
    fontes = (tmp_path / "etc/ros/rosdep/sources.list.d/20-default.list").read_text()
    assert modulo(RAIZ / "tools/ros-deb/construir.py", "construir_rosdep").ROSDEP_PADRAO in fontes
    assert len(list((tmp_path / "usr/share/gros/ros/colcon").glob("*/*.mixin"))) == 5
    assert (tmp_path / "usr/share/gros/ros/modelos/workspace/CLAUDE.md").is_file()
    assert os.access(tmp_path / "usr/lib/gros/ros/podar-logs", os.X_OK)
    u = tmp_path / "usr/lib/systemd/user"
    assert os.readlink(u / "timers.target.wants/systemd-tmpfiles-clean.timer") == "../systemd-tmpfiles-clean.timer"
    assert "podar-logs" in (u / "systemd-tmpfiles-clean.service.d/10-gros-ros.conf").read_text()
    assert (tmp_path / "usr/share/user-tmpfiles.d/gros-ros.conf").read_text().count(" 14d\n") == 2


# ------------------------------------------------------------------ doctor

@pytest.fixture
def doc(tmp_path, monkeypatch):
    m = modulo(RAIZ / "tools/gros/cli/doctor_ros.py", "doctor_ros_teste")
    (tmp_path / "60.conf").write_text("# c\nnet.core.rmem_max = 100\nnet.ipv4.ipfrag_time = 3\n")
    m.SYSCTL = str(tmp_path / "60.conf")
    for nome, v in (("net/core/rmem_max", "100"), ("net/ipv4/ipfrag_time", "3")):
        p = tmp_path / "proc/sys" / nome
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(v + "\n")
    lib = tmp_path / "opt/lyrical/lib"
    lib.mkdir(parents=True)
    (lib / "librmw_fastrtps_cpp.so").touch()
    for k in [k for k in os.environ if k.startswith(("ROS_", "RMW_"))]:
        monkeypatch.delenv(k)
    ajustes = {"GROS_PROC": str(tmp_path / "proc"), "GROS_SYS": str(tmp_path / "sys")}
    conf = {"ROS_AUTOMATIC_DISCOVERY_RANGE": "LOCALHOST", "ROS_DOMAIN_ID": "0"}
    principal = types.SimpleNamespace(ajuste=lambda n, p: ajustes.get(n, p), ROS_RAIZ=str(tmp_path / "opt"), ros_distro=lambda: "lyrical",
                                      ler_ros_env=lambda: dict(conf), DOMINIO_SEGURO=101)
    m.registrar(None, principal)
    m.registrar(None, principal)
    assert principal.CHECAGENS_EXTRAS == [m.checagens_ros]
    m.conf, m.tmp = conf, tmp_path
    m.avisos = lambda: {t: d for e, t, d in m.checagens_ros() if e != "ok"}
    return m


def test_doctor_calado_quando_esta_tudo_certo(doc):
    assert doc.avisos() == {} and len(list(doc.checagens_ros())) == 4


def test_doctor_sysctl(doc):
    (doc.tmp / "proc/sys/net/core/rmem_max").write_text("7\n")
    assert "net.core.rmem_max = 7, devia ser 100" in doc.avisos()["DDS (kernel)"] and "ipfrag" not in doc.avisos()["DDS (kernel)"]
    doc.SYSCTL = "/nao/existe"
    assert "falta" in doc.avisos()["DDS (kernel)"]


def test_doctor_rmw_dominio_e_variavel_antiga(doc, monkeypatch):
    doc.conf.update(RMW_IMPLEMENTATION="rmw_zenoh_cpp", ROS_DOMAIN_ID="150")
    a = doc.avisos()
    assert "ros-lyrical-rmw-zenoh-cpp" in a["DDS (RMW)"] and "150" in a["DDS (domínio)"]
    monkeypatch.setenv("ROS_DOMAIN_ID", "5")                               # o do terminal vence
    monkeypatch.setenv("ROS_LOCALHOST_ONLY", "1")
    a = doc.avisos()
    assert "DDS (domínio)" not in a and "ROS_LOCALHOST_ONLY=1" in a["DDS (alcance)"]


def test_doctor_rede_local_precisa_de_multicast(doc):
    doc.conf["ROS_AUTOMATIC_DISCOVERY_RANGE"] = "SUBNET"
    def rede(nome, flags, estado):
        d = doc.tmp / "sys/class/net" / nome
        d.mkdir(parents=True, exist_ok=True)
        (d / "flags").write_text(flags + "\n")
        (d / "operstate").write_text(estado + "\n")
    rede("lo", "0x9", "unknown")
    rede("eth0", "0x1003", "down")
    assert "multicast" in doc.avisos()["DDS (alcance)"]
    rede("eth0", "0x1003", "up")
    assert doc.avisos() == {}
