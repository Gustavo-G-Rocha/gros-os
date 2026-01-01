"""Modo ROS (gros mode), gros ros, wrappers de RViz/Gazebo/rqt e sessão GROS Sim (plano 3.3, 7.2–7.4; ADR 0010).

Os comandos do sistema (systemctl, busctl, powerprofilesctl, kwriteconfig6, ss…) são falsos: moram em
tests/falsos_modo.sh e guardam o "sistema" numa pasta. Assim dá para conferir cada ação E o desfazer.
"""
import configparser
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import traceback
import types
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
GROS = RAIZ / "tools" / "gros" / "gros"
DESKTOP = RAIZ / "packages" / "gros-desktop" / "raiz"
CORE = RAIZ / "packages" / "gros-core" / "raiz"
WRAPPERS = DESKTOP / "usr" / "lib" / "gros" / "ros" / "bin"
ROTINAS = RAIZ / "packages" / "gros-agent" / "raiz" / "usr" / "lib" / "systemd"
FALSOS = ["systemctl", "busctl", "powerprofilesctl", "kwriteconfig6", "ss", "pgrep", "pkill", "docker",
          "balooctl6", "notify-send", "konsole"]

so_linux = pytest.mark.skipif(os.name != "posix" or not shutil.which("bash"), reason="precisa de Linux (shims em sh)")


def sistema_inicial():
    return {
        "user_units": {"kde-baloo.service": "active", "syncthing.service": "active",
                       "app-org.kde.kdeconnect.daemon@autostart.service": "active",
                       # rotina é Type=oneshot: enquanto roda, o systemd a mostra como "activating"
                       "gros-agent-higiene-ros.service": "activating", "gros-agent-mensageiro.service": "activating",
                       "plasma-plasmashell.service": "active"},
        "sys_units": {"postgresql.service": "active", "postgresql@18-main.service": "active",
                      "docker.service": "active", "docker.socket": "active", "mysql.service": "inactive",
                      "ssh.service": "active"},
        "efeitos": ["blur", "slide", "screenshot", "zoom", "fade"],
        "perfil": "balanced", "perfis": ["performance", "balanced", "power-saver"],
        "user_env": {"LANG": "pt_BR.UTF-8", "PATH": "/usr/bin:/bin"},
        "processos": [], "tcp": [], "unix": [],
    }


MAPAS = ("user_units", "sys_units", "user_env")      # nome -> valor
CONJUNTOS = ("efeitos", "processos")                 # uma pasta por conjunto, um arquivo por item


@pytest.fixture(scope="session")
def pycache(tmp_path_factory):
    """Os módulos do gros já compilados, fora do repositório (o gros não grava bytecode, de propósito)."""
    pasta = tmp_path_factory.mktemp("pycache")
    subprocess.run([sys.executable, "-m", "compileall", "-q", str(RAIZ / "tools" / "gros" / "cli")], check=True,
                   env=dict(os.environ, PYTHONPYCACHEPREFIX=str(pasta)))
    return str(pasta)


_codigo_do_gros = []


def rodar_gros(args, env, pycache, saida):
    """Roda o `gros` num fork deste processo, que já tem o Python e a biblioteca padrão carregados: o programa inteiro
    executa como __main__, com o ambiente e os descritores dele. São umas cem chamadas aqui, e subir um interpretador
    em cada era quase todo o tempo do arquivo. O `gros` de verdade, por fora, é o de abrir_gros() e de _eval()."""
    if not _codigo_do_gros:
        _codigo_do_gros.append(compile(GROS.read_text(encoding="utf-8"), str(GROS), "exec"))
    arquivos = saida / "gros.out", saida / "gros.err"
    pid = os.fork()
    if pid == 0:
        codigo = 1
        try:
            signal.alarm(60)
            os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
            for n, arq in enumerate(arquivos, 1):
                os.dup2(os.open(arq, os.O_WRONLY | os.O_CREAT | os.O_TRUNC), n)
            sys.stdin, sys.stdout, sys.stderr = open(0), open(1, "w", encoding="utf-8"), open(2, "w", encoding="utf-8", buffering=1)
            os.environ.clear()
            os.environ.update(env)
            sys.argv, sys.pycache_prefix = [str(GROS), *args], pycache
            principal = types.ModuleType("__main__")
            principal.__file__ = str(GROS)
            sys.modules["__main__"] = principal
            exec(_codigo_do_gros[0], principal.__dict__)
            codigo = 0
        except SystemExit as e:
            codigo = e.code if isinstance(e.code, int) else 0 if e.code is None else 1
        except BaseException:  # noqa: BLE001 — nada pode voltar para o pytest dentro do fork
            traceback.print_exc()
        finally:
            try:
                sys.stdout.flush()
                sys.stderr.flush()
            finally:
                os._exit(codigo)
    codigo = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
    return subprocess.CompletedProcess(["gros", *args], codigo, *(a.read_text(encoding="utf-8") for a in arquivos))


class Amb:
    def __init__(self, tmp, pycache):
        self.tmp = tmp
        self.pycache = pycache
        self.bin = tmp / "bin"
        self.bin.mkdir()
        for n in FALSOS:
            self.falso(self.bin / n)
        self.sistema = tmp / "sistema"
        self.sistema.mkdir()
        self.log = tmp / "chamadas.log"
        self.log.write_text("")
        self.mudar(**sistema_inicial())
        etc = tmp / "etc"
        etc.mkdir()
        shutil.copy(RAIZ / "distro.conf", etc / "distro.conf")
        shutil.copy(CORE / "etc" / "gros" / "ros.conf", etc / "ros.conf")
        self.etc = etc
        (tmp / "run-gros").mkdir()
        (tmp / "run-user").mkdir()
        self.boot = tmp / "boot_id"
        self.boot.write_text("boot-1\n")
        self.cfg = tmp / "home" / ".config"
        self.cfg.mkdir(parents=True)
        self.rosbin = tmp / "rosbin"
        self.env = {
            "PATH": str(self.bin), "HOME": str(tmp / "home"), "LANG": "C.UTF-8",
            "XDG_CONFIG_HOME": str(self.cfg), "XDG_STATE_HOME": str(tmp / "home" / ".local" / "state"),
            "XDG_RUNTIME_DIR": str(tmp / "run-user"), "GROS_RUN": str(tmp / "run-gros"),
            "GROS_ETC": str(etc), "GROS_LIB": str(tmp / "lib-inexistente"), "GROS_BOOT_ID": str(self.boot),
            "GROS_ROS_RAIZ": str(tmp / "opt-ros"), "GROS_ROS_BIN": str(self.rosbin),
            "WAYLAND_DISPLAY": "wayland-0", "FALSO_ESTADO": str(self.sistema), "FALSO_LOG": str(self.log),
        }

    def falso(self, caminho):
        """Põe no lugar um dos comandos de tests/falsos_modo.sh."""
        caminho.write_text(f'#!/bin/sh\nNOME={caminho.name}\n. "{RAIZ / "tests" / "falsos_modo.sh"}"\n')
        caminho.chmod(0o755)

    def ler(self):
        """O sistema de agora, no formato de sistema_inicial()."""
        def valor(p):
            return p.read_text().rstrip("\n") if p.exists() else ""

        def pasta(nome):
            d = self.sistema / nome
            return {p.name: valor(p) for p in sorted(d.iterdir()) if valor(p)} if d.exists() else {}
        e = {m: pasta(m) for m in MAPAS} | {c: list(pasta(c)) for c in CONJUNTOS}
        return e | {"perfil": valor(self.sistema / "perfil")}

    def mudar(self, **kw):
        """Troca partes do sistema: mapas e conjuntos por inteiro; o resto é texto, lista de linhas ou chave."""
        for k, v in kw.items():
            alvo = self.sistema / k
            if k in MAPAS + CONJUNTOS:
                shutil.rmtree(alvo, ignore_errors=True)
                alvo.mkdir()
                for nome in v:
                    (alvo / nome).write_text((v[nome] if k in MAPAS else "1") + "\n")
            else:
                linhas = v if isinstance(v, list) else ["1" if v is True else v or ""]
                alvo.write_text("".join(l + "\n" for l in linhas if l))

    def chamadas(self, cmd=None):
        cs = [l.split("␟") for l in self.log.read_text(encoding="utf-8").splitlines()]
        return [{"cmd": c[0], "args": c[1:]} for c in cs if cmd is None or c[0] == cmd]

    def so(self, *acoes):
        """Modo ROS só com estas ações: o teste de uma ação não paga os processos das outras oito (o primeiro teste
        do arquivo, os de degradação e os de trava passam por todas)."""
        (self.cfg / "gros").mkdir(exist_ok=True)
        (self.cfg / "gros" / "ros.conf").write_text(f"[modo ros]\nacoes = {' '.join(acoes)}\n")

    def nota(self):
        return json.loads(self.arquivo_estado().read_text())

    def abrir_gros(self, *args):
        """gros em segundo plano (para testar duas trocas de modo ao mesmo tempo)."""
        return subprocess.Popen([sys.executable, str(GROS), *args], text=True, env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def gros(self, *args, sem=(), **extra):
        env = dict(self.env, **extra)
        for k in sem:
            env.pop(k, None)
        return rodar_gros(args, env, self.pycache, self.tmp)

    def kdeglobals(self):
        cp = configparser.ConfigParser(interpolation=None)
        cp.optionxform = str
        cp.read(self.cfg / "kdeglobals", encoding="utf-8")
        return cp.get("KDE", "AnimationDurationFactor", fallback=None)

    def marcas(self):
        def ler(p):
            return p.read_text().split()[0] if p.exists() else None
        return ler(self.tmp / "run-user" / "gros" / "modo"), ler(self.tmp / "run-gros" / "modo")

    def arquivo_estado(self):
        return self.tmp / "home" / ".local" / "state" / "gros" / "modo.json"


@pytest.fixture
def amb(tmp_path, pycache):
    if os.name != "posix":
        pytest.skip("precisa de Linux (shims em sh)")
    if os.geteuid() == 0:
        pytest.skip("como root o gros mode só mexe na parte do sistema (testes supõem usuário comum)")
    return Amb(tmp_path, pycache)


def esperar(condicao, limite=20):
    fim = time.time() + limite
    while not condicao():
        assert time.time() < fim, "não aconteceu no prazo"
        time.sleep(0.02)


# ------------------------------------------------------------------ Modo ROS: aplica e desfaz tudo

def test_modo_ros_aplica_e_normal_desfaz_exatamente(amb):
    r = amb.gros("mode", "ros")
    assert r.returncode == 0, r.stdout + r.stderr
    e = amb.ler()
    u, s = e["user_units"], e["sys_units"]
    assert u["kde-baloo.service"] == u["syncthing.service"] == "inactive"
    assert u["app-org.kde.kdeconnect.daemon@autostart.service"] == "inactive"
    assert u["gros-agent-higiene-ros.service"] == "inactive"            # rotina em andamento interrompida
    assert ["--user", "reset-failed", "gros-agent-higiene-ros.service"] in [c["args"] for c in amb.chamadas("systemctl")]
    assert u["gros-agent-mensageiro.service"] == "activating"     # só entrega avisos: não é rotina
    assert u["plasma-plasmashell.service"] == "active"            # o que não está na lista fica
    assert s["postgresql.service"] == s["postgresql@18-main.service"] == "inactive"
    assert s["docker.service"] == s["docker.socket"] == "inactive"  # o soquete vai junto
    assert s["ssh.service"] == "active" and s["mysql.service"] == "inactive"
    assert sorted(e["efeitos"]) == ["screenshot", "zoom"]         # só os pesados saem
    assert amb.kdeglobals() == "0"
    assert e["perfil"] == "performance"
    assert e["user_env"]["ROS_DOMAIN_ID"] == "0" and e["user_env"]["ROS_AUTOMATIC_DISCOVERY_RANGE"] == "LOCALHOST"
    assert e["user_env"]["GROS_MODO"] == "ros"
    assert any(c["args"][-1:] == ["reconfigure"] for c in amb.chamadas("busctl"))
    assert amb.marcas() == ("ros", "ros")
    assert amb.gros("mode", "is-not", "ros").returncode == 1
    assert amb.gros("mode", "is-not", "dev").returncode == 0
    st = json.loads(amb.gros("mode", "status", "--json").stdout)
    assert st["modo"] == "ros" and {i["acao"] for i in st["estado"]["feito"]} >= {"servicos", "efeitos", "energia"}

    r = amb.gros("mode", "normal")
    assert r.returncode == 0, r.stdout + r.stderr
    e = amb.ler()
    ini = sistema_inicial()
    esperado = dict(ini["user_units"], **{"gros-agent-higiene-ros.service": "inactive"})   # rotina não é religada
    assert e["user_units"] == esperado
    assert e["sys_units"] == ini["sys_units"]
    assert sorted(e["efeitos"]) == sorted(ini["efeitos"])
    assert amb.kdeglobals() is None                               # não havia a chave antes: foi apagada
    assert e["perfil"] == "balanced"
    assert e["user_env"] == ini["user_env"]
    assert amb.marcas() == ("normal", "normal")
    assert not amb.arquivo_estado().exists()
    assert amb.gros("mode", "is-not", "ros").returncode == 0


def test_bancos_e_docker_ocupados_ficam(amb):
    amb.so("servicos")
    amb.mudar(sys_units={"postgresql.service": "active", "mysql.service": "active", "docker.service": "active",
                         "mosquitto.service": "active"},
              tcp=["0 0 127.0.0.1:5432 127.0.0.1:41000"], unix=["u_str ESTAB 0 0 * 123 * 456"], conteineres="a1b2c3")
    r = amb.gros("mode", "ros")
    assert r.returncode == 0
    s = amb.ler()["sys_units"]
    assert s["postgresql.service"] == "active" and s["docker.service"] == "active"
    assert s["mysql.service"] == "inactive" and s["mosquitto.service"] == "inactive"
    assert "mantido: postgresql.service (tem conexão aberta)" in r.stderr
    assert "mantido: docker.service (tem contêiner rodando)" in r.stderr
    amb.gros("mode", "normal")
    assert amb.ler()["sys_units"]["mysql.service"] == "active"


def test_mysql_por_soquete_unix_conta_como_ocupado(amb):
    amb.so("servicos")
    amb.mudar(sys_units={"mysql.service": "active"},
              unix=["u_str ESTAB 0 0 /run/mysqld/mysqld.sock 111 * 222"])
    amb.gros("mode", "ros")
    assert amb.ler()["sys_units"]["mysql.service"] == "active"


def test_node_red_e_do_usuario_e_volta(amb):
    """O node-red.service é unidade de usuário (ADR 0047): procurado entre as do sistema, nunca era pausado."""
    amb.so("servicos")
    amb.mudar(user_units={"node-red.service": "active"}, sys_units={})             # sem banco nenhum do sistema
    assert "serviços parados: node-red.service" in amb.gros("mode", "ros").stdout
    assert amb.ler()["user_units"]["node-red.service"] == "inactive"
    assert "node-red.service" in amb.gros("mode", "status").stdout
    r = amb.gros("mode", "normal")
    assert r.returncode == 0 and "religados node-red.service" in r.stdout, r.stdout + r.stderr
    assert amb.ler()["user_units"]["node-red.service"] == "active" and amb.ler()["sys_units"] == {}


def test_node_red_com_pagina_aberta_fica_e_senha_negada_nao_o_segura(amb):
    amb.so("servicos")
    unidades = {"user_units": {"node-red.service": "active"}, "sys_units": {"postgresql.service": "active"}}
    amb.mudar(**unidades, tcp=["0 0 127.0.0.1:1880 127.0.0.1:50000"])
    assert "mantido: node-red.service (tem conexão aberta)" in amb.gros("mode", "ros").stderr
    assert amb.ler()["user_units"]["node-red.service"] == "active"
    amb.gros("mode", "normal")
    amb.mudar(**unidades, tcp=[], negar_sistema=True)
    r = amb.gros("mode", "ros")
    assert "o polkit pede a senha" in r.stderr and amb.ler()["sys_units"]["postgresql.service"] == "active"
    assert amb.ler()["user_units"]["node-red.service"] == "inactive"
    assert amb.nota()["feito"] == [{"acao": "servicos", "reg": {"paradas": [], "paradas_usuario": ["node-red.service"]}}]
    assert amb.gros("mode", "normal").returncode == 0              # nada do sistema a religar: nem pede a senha
    assert amb.ler()["user_units"]["node-red.service"] == "active"


def test_sem_sessao_grafica_degrada(amb):
    r = amb.gros("mode", "ros", sem=("WAYLAND_DISPLAY", "DISPLAY"))
    assert r.returncode == 0
    assert "sem sessão gráfica" in r.stdout
    e = amb.ler()
    assert len(e["efeitos"]) == 5 and amb.kdeglobals() is None   # desktop intocado
    assert e["user_units"]["app-org.kde.kdeconnect.daemon@autostart.service"] == "active"
    assert e["user_units"]["kde-baloo.service"] == "inactive"     # indexação não depende de tela
    assert e["sys_units"]["postgresql.service"] == "inactive"
    assert amb.gros("mode", "normal", sem=("WAYLAND_DISPLAY", "DISPLAY")).returncode == 0
    assert amb.ler()["sys_units"]["postgresql.service"] == "active"


def test_sem_systemd_de_usuario_degrada(amb):
    """Como num SSH ou chroot: só a parte do sistema roda; nada quebra."""
    amb.mudar(sem_usuario=True)
    r = amb.gros("mode", "ros", sem=("WAYLAND_DISPLAY", "DISPLAY"))
    assert r.returncode == 0, r.stderr
    assert "sem systemd de usuário" in r.stdout
    e = amb.ler()
    assert e["user_units"]["kde-baloo.service"] == "active"
    assert e["sys_units"]["docker.service"] == "inactive" and e["perfil"] == "performance"
    assert amb.marcas()[0] == "ros"
    assert amb.gros("mode", "normal").returncode == 0
    e = amb.ler()
    assert e["sys_units"]["docker.service"] == "active" and e["perfil"] == "balanced"


def test_kwin_fora_do_ar_vira_aviso(amb):
    amb.so("efeitos", "animacoes")
    amb.mudar(sem_kwin=True)
    r = amb.gros("mode", "ros")
    assert r.returncode == 0
    assert "o KWin não respondeu" in r.stderr
    assert amb.kdeglobals() == "0"                                # o arquivo vale para a próxima vez
    assert amb.gros("mode", "normal").returncode == 0
    assert amb.kdeglobals() is None


def test_mudanca_do_usuario_no_meio_e_respeitada(amb):
    amb.so("animacoes", "energia")
    amb.gros("mode", "ros")
    amb.mudar(perfil="power-saver")
    subprocess.run([str(amb.bin / "kwriteconfig6"), "--file", "kdeglobals", "--group", "KDE", "--key",
                    "AnimationDurationFactor", "0.5"], env=amb.env, check=True)
    r = amb.gros("mode", "normal")
    assert r.returncode == 0
    assert amb.ler()["perfil"] == "power-saver"
    assert amb.kdeglobals() == "0.5"
    assert "ficou o seu" in r.stdout and "ficou a sua" in r.stdout


def test_valor_anterior_das_animacoes_volta(amb):
    amb.so("animacoes")
    subprocess.run([str(amb.bin / "kwriteconfig6"), "--file", "kdeglobals", "--group", "KDE", "--key",
                    "AnimationDurationFactor", "0.5"], env=amb.env, check=True)
    amb.gros("mode", "ros")
    assert amb.kdeglobals() == "0"
    amb.gros("mode", "normal")
    assert amb.kdeglobals() == "0.5"


def test_sem_valor_anterior_tira_so_a_linha(amb):
    """Sem a chave antes: some a linha (sem '[$d]', que esconderia o padrão do gros-theme em /etc/xdg)."""
    amb.so("animacoes")
    kg = amb.cfg / "kdeglobals"
    kg.write_text("[General]\nColorScheme=GrosDark\n\n[KDE]\nSingleClick=false\nwidgetStyle=Breeze\n")
    amb.gros("mode", "ros")
    assert amb.kdeglobals() == "0"
    amb.gros("mode", "normal")
    texto = kg.read_text()
    assert "AnimationDurationFactor" not in texto
    assert "ColorScheme=GrosDark" in texto and "SingleClick=false" in texto and "widgetStyle=Breeze" in texto
    aviso = [c["args"] for c in amb.chamadas("busctl") if "emit" in c["args"]]
    assert aviso and aviso[0][2:8] == ["/kdeglobals", "org.kde.kconfig.notify", "ConfigChanged", "a{saay}", "1", "KDE"]
    nome = aviso[0][9:]
    assert nome[0] == str(len("AnimationDurationFactor")) and bytes(int(b) for b in nome[1:]) == b"AnimationDurationFactor"


def test_depois_do_reinicio_so_desfaz_o_que_persiste(amb):
    amb.gros("mode", "ros")
    amb.log.write_text("")
    amb.boot.write_text("boot-2\n")                               # reiniciou: /run e serviços já voltaram sozinhos
    r = amb.gros("mode", "normal", "--quieto")                    # o que o login (autostart) roda
    assert r.returncode == 0
    assert "antes do reinício" in r.stdout
    assert not [c for c in amb.chamadas("systemctl") if "start" in c["args"]]   # nada de religar serviço
    assert not [c for c in amb.chamadas("busctl") if "loadEffect" in c["args"]]
    assert amb.kdeglobals() is None and amb.ler()["perfil"] == "balanced"
    assert not amb.arquivo_estado().exists()


def test_normal_quieto_sem_nada_a_fazer_nao_fala(amb):
    r = amb.gros("mode", "normal", "--quieto")
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""


def test_alternar_depois_do_reinicio_liga_de_novo(amb):
    """Sobra de antes do reinício não conta como 'ligado': o Meta+R limpa a sobra e liga."""
    amb.so("animacoes")
    amb.gros("mode", "ros")
    amb.boot.write_text("boot-2\n")
    r = amb.gros("mode", "alternar")
    assert r.returncode == 0 and "Saindo do Modo ROS antes" in r.stdout
    nota = amb.nota()
    assert nota["modo"] == "ros" and nota["boot"] == "boot-2"


def test_alternar_com_notificacao(amb):
    amb.so("energia")
    amb.mudar(sem_kwin=False)
    assert amb.gros("mode", "alternar", "--notificar").returncode == 0
    assert amb.marcas()[0] == "ros"
    assert amb.gros("mode", "toggle", "--notificar").returncode == 0
    assert amb.marcas()[0] == "normal"
    notas = [c["args"] for c in amb.chamadas("notify-send")]
    assert len(notas) == 2 and "Modo ROS ligado" in notas[0] and "Modo ROS desligado" in notas[1]


def test_modo_dev_e_troca_para_ros(amb):
    r = amb.gros("mode", "dev")
    assert r.returncode == 0
    e = amb.ler()
    assert e["user_units"]["kde-baloo.service"] == "inactive" and e["perfil"] == "performance"
    assert e["user_units"]["gros-agent-higiene-ros.service"] == "activating"      # rotinas seguem no modo dev
    assert e["sys_units"]["postgresql.service"] == "active" and len(e["efeitos"]) == 5   # dev não mexe nisso
    assert e["user_units"]["app-org.kde.kdeconnect.daemon@autostart.service"] == "active"
    assert amb.marcas()[0] == "dev"
    assert amb.gros("mode", "is-not", "ros").returncode == 0      # rotinas rodam no modo dev
    r = amb.gros("mode", "ros")                                   # dev -> ros: desfaz o dev antes
    assert r.returncode == 0 and "Saindo do Modo dev" in r.stdout
    assert amb.nota()["modo"] == "ros"
    assert amb.gros("mode", "normal").returncode == 0
    e = amb.ler()
    assert e["perfil"] == "balanced" and e["sys_units"]["postgresql.service"] == "active"


def test_desfazer_que_falha_fica_anotado_e_repete(amb):
    amb.so("servicos", "energia")
    amb.gros("mode", "ros")
    amb.mudar(negar_sistema=True)                                 # polkit negou religar o banco
    r = amb.gros("mode", "normal")
    assert r.returncode == 1 and "rode `gros mode normal` de novo" in r.stderr
    nota = amb.nota()
    assert nota["pendente"] and [i["acao"] for i in nota["feito"]] == ["servicos"]
    assert amb.marcas()[0] == "normal"
    assert amb.ler()["perfil"] == "balanced"                      # o resto voltou
    amb.mudar(negar_sistema=False)
    assert amb.gros("mode", "normal").returncode == 0
    assert amb.ler()["sys_units"]["postgresql.service"] == "active"
    assert not amb.arquivo_estado().exists()


def test_meta_r_depois_de_um_desfazer_pela_metade_liga(amb):
    """O modo já está normal (só faltou religar o banco): Meta+R quer dizer ligar, e a sobra não se perde."""
    amb.gros("mode", "ros")
    amb.mudar(negar_sistema=True)
    amb.gros("mode", "normal")
    r = amb.gros("mode", "status")
    assert r.stdout.startswith("modo: normal — falta desfazer do Modo ROS") and "postgresql.service" in r.stdout
    r = amb.gros("mode", "alternar", "--notificar")               # a senha continua negada: nem assim deixa de ligar
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Modo ROS ligado" in amb.chamadas("notify-send")[-1]["args"]
    assert amb.marcas()[0] == "ros" and amb.ler()["perfil"] == "performance" and not amb.nota().get("pendente")
    amb.mudar(negar_sistema=False)
    r = amb.gros("mode", "alternar")
    assert r.returncode == 0, r.stdout + r.stderr
    e, ini = amb.ler(), sistema_inicial()
    assert e["sys_units"] == ini["sys_units"] and e["user_env"] == ini["user_env"] and e["perfil"] == "balanced"
    assert amb.kdeglobals() is None and not amb.arquivo_estado().exists()


def test_troca_que_nao_consegue_sair_do_modo_anterior_avisa_na_tela(amb):
    amb.so("energia")
    amb.mudar(perfis=["performance", "balanced"])
    amb.gros("mode", "dev")
    amb.mudar(negar_energia=True)
    r = amb.gros("mode", "ros", "--notificar")
    assert r.returncode == 1 and "nada novo foi aplicado" in r.stderr
    assert "Modo ROS não ligou" in amb.chamadas("notify-send")[-1]["args"]


def test_rotina_do_sistema_em_andamento_so_avisa(amb):
    """Interromper um apt no meio seria pior que deixar terminar."""
    amb.so("rotinas", "servicos")
    unidade = "gros-agent-atualizacao-semanal.service"
    amb.mudar(sys_units={unidade: "activating", "postgresql.service": "active"})
    r = amb.gros("mode", "ros")
    assert r.returncode == 0 and f"rotina do sistema em andamento: {unidade}" in r.stderr
    assert amb.ler()["sys_units"] == {unidade: "activating", "postgresql.service": "inactive"}


def test_listas_de_rotinas_cobrem_as_units_do_gros_agent():
    """Rotina = unit que passa por /usr/lib/gros/rotinas/condicoes. Rotina nova tem de entrar no ros.conf."""
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(CORE / "etc/gros/ros.conf", encoding="utf-8")
    for pasta, chave in (("user", "rotinas"), ("system", "rotinas_sistema")):
        units = {p.name for p in (ROTINAS / pasta).glob("gros-agent-*.service") if "rotinas/condicoes" in p.read_text(encoding="utf-8")}
        assert units and set(cp["modo"][chave].split()) == units, chave


def test_parar_servico_negado_vira_aviso_e_nao_e_anotado(amb):
    amb.so("servicos", "energia")
    amb.mudar(negar_sistema=True)
    r = amb.gros("mode", "ros")
    assert r.returncode == 0 and "o polkit pede a senha" in r.stderr
    assert "servicos" not in [i["acao"] for i in amb.nota()["feito"]]


def test_hardware_sem_perfil_desempenho(amb):
    amb.so("energia")
    amb.mudar(perfis=["balanced", "power-saver"])
    r = amb.gros("mode", "ros")
    assert r.returncode == 0 and "não oferece 'performance'" in r.stderr
    assert amb.ler()["perfil"] == "balanced"


def test_energia_pelo_dbus_quando_falta_powerprofilesctl(amb):
    amb.so("energia")
    (amb.bin / "powerprofilesctl").unlink()                       # tuned-ppd: mesmo serviço, sem a CLI
    amb.mudar(ppd_dbus=True)
    amb.gros("mode", "ros")
    assert amb.ler()["perfil"] == "performance"
    amb.gros("mode", "normal")
    assert amb.ler()["perfil"] == "balanced"


def test_ja_esta_no_modo(amb):
    amb.so("energia")
    amb.gros("mode", "ros")
    r = amb.gros("mode", "ros")
    assert r.returncode == 0 and "já está no Modo ROS" in r.stdout


def test_configuracao_do_usuario_escolhe_as_acoes(amb):
    amb.so("indexador")
    amb.gros("mode", "ros")
    e = amb.ler()
    assert e["user_units"]["kde-baloo.service"] == "inactive"
    assert e["sys_units"]["docker.service"] == "active" and e["perfil"] == "balanced"


def test_baloo_e_kdeconnect_fora_de_unidade(amb):
    """Sessão X11 / ativação por D-Bus: sem unidade systemd, o processo é tratado direto."""
    amb.so("indexador", "kdeconnect")
    amb.mudar(user_units={}, processos=["baloo_file", "kdeconnectd"])
    amb.gros("mode", "ros")
    assert "kdeconnectd" not in amb.ler()["processos"]
    assert ["suspend"] in [c["args"] for c in amb.chamadas("balooctl6")]
    amb.gros("mode", "normal")
    assert "kdeconnectd" in amb.ler()["processos"]                # religado pela ativação do D-Bus
    assert ["resume"] in [c["args"] for c in amb.chamadas("balooctl6")]


def test_abrir_layout(amb):
    amb.so("energia")
    amb.rosbin.mkdir()
    amb.falso(amb.rosbin / "rviz2")
    amb.mudar(konsole_painel="7")
    leve = amb.tmp / "perfis" / "lite" / "rviz" / "nav2_leve.rviz"
    leve.parent.mkdir(parents=True)
    leve.write_text("Visualization Manager:\n  Global Options:\n    Background Color: 1; 2; 3\n    Frame Rate: 10\n")
    (amb.tmp / "tema.json").write_text(json.dumps({"escuro": {"fundo": "#0A0B0C", "texto_secundario": "#999999"}}))
    r = amb.gros("mode", "ros", "--abrir", GROS_PERFIS=str(amb.tmp / "perfis"), GROS_TEMA=str(amb.tmp), GROS_XDG_SISTEMA=str(amb.tmp))
    assert r.returncode == 0 and "konsole (2 painéis), rviz2" in r.stdout
    esperar(lambda: amb.chamadas("konsole") and amb.chamadas("rviz2"))
    assert amb.chamadas("konsole")[0]["args"] == ["--profile", "GROS-ROS.profile"]
    copia = amb.tmp / "run-user/gros/layout.rviz"                  # nas cores do tema em uso (ADR 0028)
    assert amb.chamadas("rviz2")[0]["args"] == ["-d", str(copia)]
    assert copia.read_text() == leve.read_text().replace("1; 2; 3", "10; 11; 12")
    dividir = [c["args"] for c in amb.chamadas("busctl") if "createSplit" in c["args"]]
    assert len(dividir) == 1 and dividir[0][-3:] == ["ib", "7", "true"]


def test_abrir_layout_sem_o_tema_abre_o_rviz_mesmo_assim(amb):
    amb.so("energia")
    amb.rosbin.mkdir()
    amb.falso(amb.rosbin / "rviz2")
    leve = amb.tmp / "perfis" / "lite" / "rviz" / "nav2_leve.rviz"
    leve.parent.mkdir(parents=True)
    leve.write_text("Panels: []\n")
    amb.gros("mode", "ros", "--abrir", GROS_PERFIS=str(amb.tmp / "perfis"), GROS_TEMA=str(amb.tmp / "nada"))
    esperar(lambda: amb.chamadas("rviz2"))
    assert amb.chamadas("rviz2")[0]["args"] == ["-d", str(leve)]


def test_abrir_layout_sem_o_dbus_do_konsole(amb):
    """Konsole que não responde (ou entregou a janela a outro processo): um painel só, sem travar nem falhar."""
    amb.so("energia")
    r = amb.gros("mode", "ros", "--abrir", GROS_PERFIS=str(amb.tmp / "nada"))
    assert r.returncode == 0 and "konsole (1 painel)" in r.stdout
    assert not [c for c in amb.chamadas("busctl") if "createSplit" in c["args"]]


def test_marca_do_sistema_nao_e_apagada_por_outro_usuario(amb):
    (amb.tmp / "run-gros" / "modo").write_text("ros uid=4242\n")
    amb.gros("mode", "normal")
    assert (amb.tmp / "run-gros" / "modo").read_text().startswith("ros uid=4242")
    assert amb.gros("mode", "is-not", "ros").returncode == 1      # outra sessão está em Modo ROS


def test_is_not_rejeita_modo_desconhecido(amb):
    assert amb.gros("mode", "is-not", "turbo").returncode == 2


# ------------------------------------------------------------------ duas trocas ao mesmo tempo

def _presa_na_senha(amb, *args):
    """Uma troca de modo parada no meio, como na janela de senha do polkit para parar um banco."""
    amb.mudar(segurar_stop=True)
    p = amb.abrir_gros("mode", *args)
    esperar(lambda: any("stop" in c["args"] and "--user" not in c["args"] for c in amb.chamadas("systemctl")))
    return p


def _soltar(amb, p):
    amb.mudar(liberar=True)
    out, err = p.communicate(timeout=30)
    assert p.returncode == 0, out + err
    return out, err


def test_segundo_meta_r_durante_a_troca_e_ignorado(amb):
    """Antes da trava, o 2º desfazia tudo por baixo do 1º: serviços parados e as marcas dizendo 'normal'."""
    p = _presa_na_senha(amb, "alternar", "--notificar")
    r = amb.gros("mode", "alternar", "--notificar")
    assert r.returncode == 1 and "ainda não terminou" in r.stderr and "desfazendo" not in r.stdout
    assert any("ainda não terminou" in c["args"][-1] for c in amb.chamadas("notify-send"))
    _soltar(amb, p)
    assert amb.marcas() == ("ros", "ros") and amb.nota()["modo"] == "ros"
    e = amb.ler()
    assert e["sys_units"]["postgresql.service"] == "inactive" and e["perfil"] == "performance"
    assert amb.gros("mode", "is-not", "ros").returncode == 1      # as rotinas continuam barradas
    assert amb.gros("mode", "normal").returncode == 0
    assert amb.ler()["sys_units"] == sistema_inicial()["sys_units"]


def test_normal_espera_a_outra_troca_terminar(amb):
    p = _presa_na_senha(amb, "ros")
    q = amb.abrir_gros("mode", "normal")
    assert "esperando ela terminar" in q.stderr.readline()
    assert q.poll() is None and amb.marcas()[0] == "ros"
    _soltar(amb, p)
    out, err = q.communicate(timeout=30)
    assert q.returncode == 0, out + err
    e, ini = amb.ler(), sistema_inicial()
    assert e["sys_units"] == ini["sys_units"] and e["perfil"] == "balanced" and e["user_env"] == ini["user_env"]
    assert amb.marcas() == ("normal", "normal") and not amb.arquivo_estado().exists()


def test_espera_pela_outra_troca_tem_limite(amb):
    amb.so("servicos")
    p = _presa_na_senha(amb, "ros")
    r = amb.gros("mode", "normal", GROS_MODO_ESPERA_S="0.2")
    assert r.returncode == 1 and "não mexi em nada" in r.stderr
    _soltar(amb, p)
    assert amb.marcas() == ("ros", "ros")


# ------------------------------------------------------------------ gros ros

def _ros_instalado(amb, rmw=()):
    pref = amb.tmp / "opt-ros" / "lyrical"
    (pref / "lib").mkdir(parents=True)
    (pref / "setup.bash").write_text("export ROS_DISTRO=lyrical\nexport PATH=/opt/ros/lyrical/bin:$PATH\n")
    for r in rmw:
        (pref / "lib" / f"lib{r}.so").write_text("")
    amb.rosbin.mkdir(exist_ok=True)
    return pref


def _eval(amb, script, **extra):
    env = dict(amb.env, PATH=f"{amb.bin}:/usr/bin:/bin", **extra)
    env["GROS_TESTE_PY"] = sys.executable
    gros = f'gros() {{ "{sys.executable}" "{GROS}" "$@"; }}; '
    return subprocess.run(["bash", "-c", gros + script], capture_output=True, text=True, env=env, timeout=60)


@so_linux
def test_ros_on_carrega_ambiente_e_poe_wrappers_na_frente(amb):
    _ros_instalado(amb)
    r = _eval(amb, 'eval "$(gros ros on)"; eval "$(gros ros on)"; '
                   'echo "dom=$ROS_DOMAIN_ID faixa=$ROS_AUTOMATIC_DISCOVERY_RANGE qt=$QT_QPA_PLATFORM '
                   'make=$MAKEFLAGS cor=$RCUTILS_COLORIZED_OUTPUT distro=$ROS_DISTRO"; echo "$PATH"',
              DISPLAY=":1")
    assert r.returncode == 0, r.stderr
    linha, path = r.stdout.splitlines()
    assert "dom=0 faixa=LOCALHOST qt=xcb" in linha and "make=-j" in linha and "cor=1 distro=lyrical" in linha
    partes = path.split(":")
    assert partes[0] == str(amb.rosbin) and partes.count(str(amb.rosbin)) == 1   # na frente, uma vez só


@so_linux
def test_ros_on_respeita_o_que_ja_existe(amb):
    _ros_instalado(amb)
    r = _eval(amb, 'eval "$(gros ros on)"; echo "$MAKEFLAGS|$QT_QPA_PLATFORM|$CCACHE_DIR"',
              MAKEFLAGS="-j1", QT_QPA_PLATFORM="wayland", CCACHE_DIR="/tmp/cc", DISPLAY=":1")
    assert r.stdout.strip() == "-j1|wayland|/tmp/cc"


@so_linux
def test_ros_on_sem_wayland_nao_mexe_no_qt(amb):
    _ros_instalado(amb)
    r = _eval(amb, 'eval "$(gros ros on)"; echo "qt=${QT_QPA_PLATFORM:-}"', WAYLAND_DISPLAY="")
    assert r.stdout.strip() == "qt="


@so_linux
def test_ros_on_alcance_so_wrappers(amb):
    _ros_instalado(amb)
    (amb.cfg / "gros").mkdir()
    (amb.cfg / "gros" / "ros.conf").write_text("[qt]\nalcance = wrappers\n")
    r = amb.gros("ros", "on")
    assert "QT_QPA_PLATFORM" not in r.stdout


@so_linux
def test_ros_env_nao_injeta_comando(amb):
    _ros_instalado(amb)
    (amb.cfg / "gros").mkdir()
    alvo = amb.tmp / "invadiu"
    (amb.cfg / "gros" / "ros.env").write_text(f"ROS_DOMAIN_ID=3; touch {alvo}\nmal-formada=1\n")
    r = _eval(amb, 'eval "$(gros ros on)"; echo "[$ROS_DOMAIN_ID]"')
    assert not alvo.exists()
    assert f"[3; touch {alvo}]" in r.stdout


def test_ros_domain_e_net(amb):
    assert amb.gros("ros", "net").stdout.strip() == "local"
    assert amb.gros("ros", "domain").stdout.strip() == "0"
    r = amb.gros("ros", "domain", "150")
    assert r.returncode == 0 and "portas efêmeras" in r.stderr
    assert amb.gros("ros", "domain", "233").returncode == 1
    for errado in ("abc", "²"):
        r = amb.gros("ros", "domain", errado)
        assert r.returncode == 1 and "Traceback" not in r.stderr
    assert amb.gros("ros", "net", "lan").returncode == 0
    assert amb.gros("ros", "net").stdout.strip() == "lan"
    assert amb.gros("ros", "net", "wifi").returncode == 1
    env = (amb.cfg / "gros" / "ros.env").read_text()
    assert "ROS_DOMAIN_ID=150" in env and "ROS_AUTOMATIC_DISCOVERY_RANGE=SUBNET" in env


def test_ros_conf_define_os_padroes(amb):
    (amb.etc / "ros.conf").write_text("[ambiente]\ndescoberta = lan\ndominio = 7\n")
    r = amb.gros("ros", "status")
    assert "ROS_DOMAIN_ID=7" in r.stdout and "rede local" in r.stdout and "sua escolha" not in r.stdout
    amb.gros("ros", "domain", "3")
    r = amb.gros("ros", "status")
    assert "ROS_DOMAIN_ID=3" in r.stdout and "domínio: 3 (sua escolha)" in r.stdout
    env = (amb.cfg / "gros" / "ros.env").read_text()
    assert "DISCOVERY" not in env                                 # só grava o que o usuário escolheu


@so_linux
def test_ros_rmw_so_se_instalado(amb):
    (amb.etc / "ros.conf").write_text("[ambiente]\nrmw = rmw_cyclonedds_cpp\n")
    _ros_instalado(amb)
    r = amb.gros("ros", "on")
    assert "RMW_IMPLEMENTATION" not in r.stdout and "não está instalado" in r.stderr
    (amb.tmp / "opt-ros" / "lyrical" / "lib" / "librmw_cyclonedds_cpp.so").write_text("")
    assert "export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp" in amb.gros("ros", "on").stdout


def test_ros_on_sem_ros(amb):
    r = amb.gros("ros", "on")
    assert r.returncode == 1 and "não está instalado" in r.stderr


# ------------------------------------------------------------------ wrappers de RViz / Gazebo / rqt

@pytest.fixture
def wr(tmp_path):
    if os.name != "posix" or not shutil.which("bash"):
        pytest.skip("precisa de Linux")
    real = tmp_path / "opt" / "bin"
    real.mkdir(parents=True)
    for n in ("rviz2", "gz", "rqt"):
        p = real / n
        p.write_text('#!/bin/sh\necho "real=$0 qt=${QT_QPA_PLATFORM:-} args=$*"\n')
        p.chmod(0o755)
    etc = tmp_path / "etc"
    etc.mkdir()
    shutil.copy(CORE / "etc" / "gros" / "ros.conf", etc / "ros.conf")
    env = {"PATH": f"{WRAPPERS}:{real}:/usr/bin:/bin", "HOME": str(tmp_path / "home"),
           "XDG_CONFIG_HOME": str(tmp_path / "cfg"), "GROS_ETC": str(etc),
           "WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":1"}
    return {"tmp": tmp_path, "real": real, "etc": etc, "env": env}


def abrir(wr, nome, *args, **extra):
    env = dict(wr["env"], **extra)
    for k in [k for k, v in extra.items() if v is None]:
        env.pop(k)
    return subprocess.run([str(WRAPPERS / nome), *args], capture_output=True, text=True, env=env, timeout=30)


def test_wrapper_xcb_numa_sessao_wayland(wr):
    for nome in ("rviz2", "gz", "rqt"):
        r = abrir(wr, nome, "sim", "-v 4")
        assert r.returncode == 0, r.stderr
        assert r.stdout.strip() == f"real={wr['real'] / nome} qt=xcb args=sim -v 4"


def test_wrapper_fora_do_wayland_nao_mexe(wr):
    assert "qt= " in abrir(wr, "rviz2", WAYLAND_DISPLAY=None).stdout


def test_wrapper_configuravel(wr):
    (wr["etc"] / "ros.conf").write_text("[qt]\nplataforma = wayland\n")
    assert "qt=wayland" in abrir(wr, "rviz2").stdout
    (wr["tmp"] / "cfg" / "gros").mkdir(parents=True)
    (wr["tmp"] / "cfg" / "gros" / "ros.conf").write_text("[qt]\n# vazio = não mexe\nplataforma =\n")
    assert "qt= " in abrir(wr, "rviz2").stdout                    # o do usuário vence, mesmo vazio
    assert "qt=xcb" in abrir(wr, "rviz2", GROS_QT_QPA_PLATFORM="xcb").stdout
    assert "qt= " in abrir(wr, "rviz2", GROS_QT_QPA_PLATFORM="").stdout


def test_wrapper_sem_xwayland_avisa_e_abre_nativo(wr):
    r = abrir(wr, "rviz2", DISPLAY=None)
    assert "qt= " in r.stdout and "sem XWayland" in r.stderr


def test_wrapper_ignora_outra_copia_de_wrapper_no_path(wr):
    copia = wr["tmp"] / "copia"
    copia.mkdir()
    shutil.copy(WRAPPERS / "rviz2", copia / "rviz2")
    (copia / "rviz2").chmod(0o755)
    r = abrir(wr, "rviz2", PATH=f"{copia}:{WRAPPERS}:{wr['real']}:/usr/bin:/bin")
    assert f"real={wr['real'] / 'rviz2'}" in r.stdout


def test_wrapper_pelo_menu_carrega_o_ambiente_ros(wr):
    """Aberto pelo menu: o ROS não está no PATH; o wrapper usa `gros ros on`."""
    falso = wr["tmp"] / "gros-bin"
    falso.mkdir()
    (falso / "gros").write_text(f'#!/bin/sh\necho \'export PATH="{wr["real"]}:$PATH"; export GROS_ROS=1\'\n')
    (falso / "gros").chmod(0o755)
    r = abrir(wr, "rviz2", PATH=f"{WRAPPERS}:{falso}:/usr/bin:/bin")
    assert f"real={wr['real'] / 'rviz2'} qt=xcb" in r.stdout


def test_wrapper_sem_ros_explica(wr):
    falso = wr["tmp"] / "gros-bin"
    falso.mkdir()
    (falso / "gros").write_text("#!/bin/sh\necho 'gros: ROS 2 lyrical não está instalado' >&2; exit 1\n")
    (falso / "gros").chmod(0o755)
    r = abrir(wr, "rviz2", PATH=f"{WRAPPERS}:{falso}:/usr/bin:/bin")
    assert r.returncode == 127 and "gros install ros" in r.stderr


# ------------------------------------------------------------------ sessão GROS Sim

@so_linux
def test_sessao_sim_liga_modo_abre_konsole_e_desfaz_no_fim(tmp_path):
    log = tmp_path / "log"
    b = tmp_path / "bin"
    b.mkdir()
    (b / "gros").write_text(f'#!/bin/sh\necho "gros $*" >> {log}\n')
    (b / "konsole").write_text(f'#!/bin/sh\necho "konsole $*" >> {log}\n'
                               f'until grep -q rviz2 {log}; do sleep 0.02; done\n')   # dá tempo do RViz subir
    rosbin = tmp_path / "rosbin"
    rosbin.mkdir()
    (rosbin / "rviz2").write_text(f'#!/bin/sh\necho "rviz2" >> {log}\nexec sleep 30\n')
    (b / "agente").write_text("#!/bin/sh\nexec sleep 30\n")       # nunca o agente de senha de verdade da máquina
    (b / "busctl").write_text("#!/bin/sh\nexit 0\n")
    for p in (b / "gros", b / "konsole", b / "agente", b / "busctl", rosbin / "rviz2"):
        p.chmod(0o755)
    env = {"PATH": f"{b}:/usr/bin:/bin", "HOME": str(tmp_path), "GROS_ROS_BIN": str(rosbin),
           "GROS_POLKIT_AGENTE": str(b / "agente")}
    t0 = time.time()
    r = subprocess.run(["bash", str(DESKTOP / "usr/lib/gros/sessao-sim/conteudo")], env=env,
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert time.time() - t0 < 25                                  # o RViz (30 s) não segura a sessão
    linhas = log.read_text().splitlines()
    assert linhas[0] == "gros mode normal --quieto" and linhas[1] == "gros mode ros"
    assert "konsole --profile GROS-ROS.profile" in linhas
    assert linhas[-1] == "gros mode normal --quieto"              # sair da sessão desfaz o Modo ROS
    assert "rviz2" in linhas


@so_linux
def test_sessao_sim_espera_o_agente_de_senha_antes_do_modo_ros(tmp_path):
    """Sem esperar, o stop de um banco chega antes de o agente se registrar no polkit e o serviço fica rodando."""
    log, b = tmp_path / "log", tmp_path / "bin"
    b.mkdir()
    (b / "gros").write_text(f'#!/bin/sh\necho "gros $*" >> {log}\n')
    (b / "konsole").write_text("#!/bin/sh\n")
    (b / "agente").write_text(f'#!/bin/sh\nsleep 0.5\necho registrado >> {log}\nexec sleep 30\n')
    (b / "busctl").write_text(f'#!/bin/sh\ngrep -q registrado {log} 2>/dev/null\n')
    for p in b.iterdir():
        p.chmod(0o755)
    env = {"PATH": f"{b}:/usr/bin:/bin", "HOME": str(tmp_path), "GROS_ROS_BIN": str(tmp_path),
           "GROS_POLKIT_AGENTE": str(b / "agente")}
    conteudo = ["bash", str(DESKTOP / "usr/lib/gros/sessao-sim/conteudo")]
    r = subprocess.run(conteudo, env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert log.read_text().splitlines()[:3] == ["registrado", "gros mode normal --quieto", "gros mode ros"]
    log.unlink()                                                  # agente que cai não segura a sessão
    (b / "agente").write_text("#!/bin/sh\nexit 1\n")
    t0 = time.time()
    r = subprocess.run(conteudo, env=env, capture_output=True, text=True, timeout=30)
    assert "não ficou de pé" in r.stderr and "gros mode ros" in log.read_text() and time.time() - t0 < 5


# ------------------------------------------------------------------ arquivos dos pacotes

def _desktop(caminho):
    cp = configparser.ConfigParser(interpolation=None, strict=True)
    cp.optionxform = str
    cp.read(caminho, encoding="utf-8")
    return cp["Desktop Entry"]


def _no_repo(caminho_instalado):
    for base in (DESKTOP, CORE):
        p = base / caminho_instalado.lstrip("/")
        if p.exists():
            return p
    return None


def test_desktops_apontam_para_o_que_existe():
    ros = configparser.ConfigParser()
    ros.read(RAIZ / "distro.conf", encoding="utf-8")
    distro = ros["distro"]["ros"]
    arquivos = list((DESKTOP / "usr/share/applications").glob("gros-*.desktop"))
    assert {a.name for a in arquivos} >= {"gros-rviz2.desktop", "gros-gazebo.desktop", "gros-rqt.desktop",
                                          "gros-modo-ros.desktop"}
    for a in arquivos:
        d = _desktop(a)
        assert d["Type"] == "Application" and d["Name"] and d["Exec"]
        exe = d["Exec"].split()[0]
        if exe.startswith("/usr/lib/gros/"):
            assert _no_repo(exe), exe
        if d.get("TryExec", "").startswith("/opt/ros/"):
            assert d["TryExec"].startswith(f"/opt/ros/{distro}/"), a.name      # segue o distro.conf
    assert _desktop(DESKTOP / "usr/share/applications/gros-modo-ros.desktop")["X-KDE-Shortcuts"] == "Meta+R"


def test_meta_r_sai_do_spectacle():
    cp = configparser.ConfigParser(interpolation=None, strict=True)
    cp.optionxform = str
    cp.read(DESKTOP / "etc/skel/.config/kglobalshortcutsrc", encoding="utf-8")   # só o do usuário vale (ADR 0010 §5)
    assert cp["services][gros-modo-ros.desktop"]["_launch"] == "Meta+R"
    assert "Meta+R" not in cp["services][org.kde.spectacle.desktop"]["RecordRegion"].replace("Meta+Shift+R", "")


def test_sessao_e_autostart():
    s = _desktop(DESKTOP / "usr/share/wayland-sessions/gros-sim.desktop")
    assert _no_repo(s["Exec"]) and s["Type"] == "Application"
    assert "XDG_CURRENT_DESKTOP=KDE" in _no_repo(s["Exec"]).read_text()   # o iniciar define (não o SDDM)
    a = _desktop(DESKTOP / "etc/xdg/autostart/gros-modo.desktop")
    assert a["Exec"] == "/usr/bin/gros mode normal --quieto"


def test_scripts_sao_executaveis_no_git():
    r = subprocess.run(["git", "ls-files", "-s", "packages/gros-desktop", "packages/gros-core"], cwd=RAIZ,
                       capture_output=True, text=True)
    if r.returncode != 0:
        pytest.skip("sem git")
    modos = {l.split("\t")[1]: l.split()[0] for l in r.stdout.splitlines()}
    for s in ("packages/gros-desktop/raiz/usr/lib/gros/ros/abrir-gui", "packages/gros-desktop/raiz/usr/lib/gros/ros/bin/rviz2",
              "packages/gros-desktop/raiz/usr/lib/gros/ros/bin/gz", "packages/gros-desktop/raiz/usr/lib/gros/ros/bin/rqt",
              "packages/gros-desktop/raiz/usr/lib/gros/ros/bin/colcon", "packages/gros-desktop/raiz/usr/lib/gros/ros/bin/rosdep",
              "packages/gros-desktop/raiz/usr/lib/gros/sessao-sim/iniciar",
              "packages/gros-desktop/raiz/usr/lib/gros/sessao-sim/conteudo", "packages/gros-desktop/montar"):
        assert modos.get(s) == "100755", s


@so_linux
def test_scripts_bash_sem_erro_de_sintaxe():
    for s in [*(w for w in WRAPPERS.iterdir() if w.name != "colcon"), WRAPPERS.parent / "abrir-gui", *(DESKTOP / "usr/lib/gros/sessao-sim").iterdir(),
              DESKTOP / "usr/share/gros/ros/bashrc-ros", RAIZ / "tests/falsos_modo.sh", RAIZ / "tests/kde-chroot.sh", RAIZ / "tests/kde-kwin-teste.sh",
              RAIZ / "tests/ros-gui-xvfb.sh", RAIZ / "tests/modo-systemd-usuario.sh"]:
        r = subprocess.run(["bash", "-n", str(s)], capture_output=True, text=True)
        assert r.returncode == 0, (s, r.stderr)


def test_ros_conf_e_padroes_do_codigo_batem():
    """O ros.conf instalado e os padrões embutidos (usados sem o arquivo) não podem divergir."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("gros_cli_mode", RAIZ / "tools/gros/cli/mode.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    cp = configparser.ConfigParser(interpolation=None, strict=True)
    cp.read(CORE / "etc/gros/ros.conf", encoding="utf-8")
    for secao, chaves in m.PADRAO.items():
        for k, v in chaves.items():
            assert cp[secao][k].split() == v.split(), (secao, k)
    assert set(cp["modo"]) == set(m.PADRAO["modo"])
    for modo in ("modo ros", "modo dev"):
        assert set(cp[modo]["acoes"].split()) <= set(m.ORDEM)
    assert cp["ambiente"]["descoberta"] == "local" and cp["qt"]["plataforma"] == "xcb"


def test_tmpfiles_da_marca():
    linhas = [l.split() for l in (CORE / "usr/lib/tmpfiles.d/gros-modo.conf").read_text().splitlines()
              if l.strip() and not l.startswith("#")]
    assert ["d", "/run/gros", "0755", "root", "root", "-"] in linhas          # diretório: só root (fichas do agente)
    assert ["f", "/run/gros/modo", "0664", "root", "sudo", "-", "normal"] in linhas
