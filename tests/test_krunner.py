"""KRunner `claude:` e terminal do Meta+C (ADR 0043), com gros, konsole, busctl e notify-send falsos.
O KRunner, o KWin e o Konsole de verdade ficam no tests/widgets-chroot.sh."""
import configparser
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
AGENTE = RAIZ / "agent"
PACOTE = RAIZ / "packages/gros-agent/raiz/usr/share"
PEDIDO = """diga "oi" e $(touch /tmp/x) `id` $HOME; 'fim' \\ -- ação"""

pytestmark = pytest.mark.skipif(os.name == "nt", reason="precisa de Linux")


@pytest.fixture
def amb(tmp_path, monkeypatch):
    b, etc = tmp_path / "bin", tmp_path / "etc"
    b.mkdir(), etc.mkdir()
    (etc / "agent.level").write_text("2")

    def falso(nome, corpo):
        p = b / nome
        p.write_text(f"#!{sys.executable}\nimport json, os, sys, time\n"
                     f"with open({str(tmp_path / nome)!r} + '.log', 'a') as f: f.write(json.dumps(sys.argv[1:]) + '\\n')\n{corpo}\n")
        p.chmod(0o755)
        return str(p)

    env = {"GROS_ETC": str(etc), "GROS_ESTADO": str(tmp_path / "sessao/gros"), "XDG_STATE_HOME": str(tmp_path / "state"),
           "GROS_KONSOLE": falso("konsole", "time.sleep(60)"),
           "GROS_BUSCTL": falso("busctl", "print(json.dumps({'data': [0]}))"),
           "GROS_NOTIFY_CMD": falso("notify", ""),
           "GROS_GROS": falso("gros", "print('usage: gros claude [--continuar] [pedido]' if '--help' in sys.argv else os.environ.get('RESPOSTA', 'ok'))\n"
                                      "sys.exit(int(os.environ.get('CODIGO', '0')))"),
           "PATH": f"{b}:/usr/bin:/bin"}
    falso("claude", "")
    for k, v in env.items():
        monkeypatch.setenv(k, v)

    class A:
        pass
    a = A()
    a.tmp, a.bin, a.etc, a.falso = tmp_path, b, etc, falso
    a.log = lambda nome: [json.loads(x) for x in (tmp_path / f"{nome}.log").read_text().splitlines()] if (tmp_path / f"{nome}.log").exists() else []
    yield a
    for linha in subprocess.run(["pgrep", "-f", str(b / "konsole")], capture_output=True, text=True).stdout.split():
        os.kill(int(linha), signal.SIGKILL)


def carregar(nome, arquivo):
    for m in ("ganchos", "terminal"):
        sys.modules.pop(m, None)
    sys.path.insert(0, str(AGENTE))
    try:
        lo = importlib.machinery.SourceFileLoader(nome, str(AGENTE / arquivo))
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(nome, lo))
        lo.exec_module(mod)
        return mod
    finally:
        sys.path.remove(str(AGENTE))


def terminal(*args, **kw):
    return subprocess.run([sys.executable, str(AGENTE / "terminal.py"), *args], capture_output=True, text=True, timeout=60, **kw)


# ---------------------------------------------------------------- KRunner

def test_duas_opcoes_e_o_pedido_intacto(amb):
    k = carregar("krunner_claude", "krunner-claude")
    assert [o[0] for o in k.opcoes("claude: oi")] == ["perguntar:oi", "operador:oi"]
    assert k.opcoes("Claude:   " + PEDIDO)[0][0] == "perguntar:" + PEDIDO
    for texto in ("firefox", "claude", "claude:", "claude:   ", "abrir claude: oi"):
        assert k.opcoes(texto) == [], texto


@pytest.mark.parametrize("caso, palavra", [("nivel", "nível 0"), ("parada", "emergência"), ("ausente", "não está instalado")])
def test_explica_quando_o_claude_nao_pode_abrir(amb, caso, palavra):
    if caso == "nivel":
        (amb.etc / "agent.level").write_text("0")
    elif caso == "parada":
        (amb.etc / "agent.disabled").touch()
    else:
        (amb.bin / "claude").unlink()
        if shutil.which("claude"):
            pytest.skip("claude de verdade no PATH do sistema")
    k = carregar("krunner_claude", "krunner-claude")
    linhas = k.opcoes("claude: oi")
    assert len(linhas) == 1 and linhas[0][0] == "explicar:"
    assert palavra in linhas[0][1] and "gros " in linhas[0][5]["subtext"]
    k.escolher("perguntar:oi")
    assert amb.log("gros") == [] and palavra in amb.log("notify")[0][1]
    r = terminal("--sessao", stdin=subprocess.DEVNULL)              # o Meta+C também explica, em vez de piscar
    assert r.returncode == 1 and palavra in r.stdout and amb.log("gros") == []


def test_perguntar_leva_um_argumento_so_e_corta_a_resposta(amb, monkeypatch):
    monkeypatch.setenv("RESPOSTA", "- <img src='http://x/y'> " + "palavra " * 300)
    k = carregar("krunner_claude", "krunner-claude")
    k.escolher("perguntar:" + PEDIDO)
    assert amb.log("gros") == [["ask", "--", PEDIDO]]
    titulo, corpo = amb.log("notify")[-1]
    assert titulo == "Claude" and corpo.startswith("• &lt;img") and corpo.endswith("… (cortada)") and len(corpo) < 700


def test_pergunta_que_falha_avisa(amb, monkeypatch):
    monkeypatch.setenv("CODIGO", "1")
    monkeypatch.setenv("RESPOSTA", "sem login")
    carregar("krunner_claude", "krunner-claude").escolher("perguntar:oi")
    assert amb.log("notify")[-1] == ["O Claude não respondeu", "sem login"]


def test_abrir_no_operador_chega_intacto_ate_o_gros_claude(amb):
    k = carregar("krunner_claude", "krunner-claude")
    k.escolher("operador:" + PEDIDO)
    for _ in range(100):
        if amb.log("konsole"):
            break
        time.sleep(0.05)
    args = amb.log("konsole")[0]
    depois = args[args.index("-e") + 1:]
    assert depois[1] == "--sessao" and len(depois) == 3
    assert "$" not in depois[2]                                     # o Konsole trocaria $HOME dentro do argumento
    assert terminal(*depois[1:], stdin=subprocess.DEVNULL).returncode == 0
    assert amb.log("gros")[-1] == ["claude", "--", PEDIDO]


def test_so_o_krunner_escolhe(amb):
    k = carregar("krunner_claude", "krunner-claude")
    assert not k.pode_escolher(os.getpid())
    k.QUEM_PODE = (os.path.realpath(sys.executable),)
    assert k.pode_escolher(os.getpid())


def test_runner_pelo_dbus_nasce_sob_demanda_e_sai_sozinho(amb):
    pytest.importorskip("dbus")
    pytest.importorskip("gi")
    if not shutil.which("dbus-run-session"):
        pytest.skip("dbus-run-session ausente")
    servicos = amb.tmp / "share/dbus-1/services"
    servicos.mkdir(parents=True)
    texto = (PACOTE / "dbus-1/services/org.gros.krunner.claude.service").read_text()
    (servicos / "a.service").write_text(texto.replace("/usr/lib/gros/agent/krunner-claude", str(AGENTE / "krunner-claude")))
    cliente = amb.tmp / "cliente.py"
    cliente.write_text(f"""
import dbus, json, time
bus = dbus.SessionBus()
tem = lambda: bool(bus.name_has_owner("org.gros.krunner.claude"))
r = {{"antes": tem()}}
o = dbus.Interface(bus.get_object("org.gros.krunner.claude", "/claude"), "org.kde.krunner1")
r["duas"] = [str(x[0]) for x in o.Match({('claude: ' + PEDIDO)!r})]
r["assinatura"] = o.Match("claude: oi").signature
r["nenhuma"] = len(o.Match("firefox"))
r["acoes"] = len(o.Actions())
try:
    o.Run("operador:oi", "")
    r["run"] = "aceitou"
except dbus.DBusException as e:
    r["run"] = e.get_dbus_name()
fim = time.time() + 15
while tem() and time.time() < fim:
    time.sleep(0.2)
r["depois"] = tem()
print(json.dumps(r))
""")
    env = dict(os.environ, XDG_DATA_DIRS=f"{amb.tmp}/share:/usr/share", XDG_DATA_HOME=str(amb.tmp / "nada"), GROS_KRUNNER_OCIOSO="2")
    p = subprocess.run(["dbus-run-session", "--", "/usr/bin/python3", str(cliente)], capture_output=True, text=True, timeout=90, env=env)
    assert p.returncode == 0, p.stderr
    r = json.loads(p.stdout.splitlines()[-1])
    assert r["antes"] is False and r["depois"] is False             # nada residente
    assert r["duas"] == ["perguntar:" + PEDIDO, "operador:" + PEDIDO]
    assert r["assinatura"] == "(sssida{sv})" and r["nenhuma"] == 0 and r["acoes"] == 0
    assert r["run"] == "org.freedesktop.DBus.Error.AccessDenied"
    assert amb.log("konsole") == []


def test_arquivos_do_krunner_combinam():
    def ini(p):
        cp = configparser.ConfigParser(interpolation=None, strict=True)
        cp.optionxform = str
        cp.read(p, encoding="utf-8")
        return cp
    plugin = ini(PACOTE / "krunner/dbusplugins/gros-claude.desktop")["Desktop Entry"]
    servico = ini(PACOTE / "dbus-1/services/org.gros.krunner.claude.service")["D-BUS Service"]
    codigo = (AGENTE / "krunner-claude").read_text(encoding="utf-8")
    assert plugin["X-Plasma-DBusRunner-Service"] == servico["Name"]
    assert f'NOME, CAMINHO, IFACE = "{servico["Name"]}", "{plugin["X-Plasma-DBusRunner-Path"]}", "org.kde.krunner1"' in codigo
    # sem o filtro, o KRunner acordaria o programa a cada letra de qualquer busca
    filtro = re.compile(plugin["X-Plasma-Runner-Match-Regex"].replace("\\\\", "\\"))
    assert filtro.search("Claude: oi") and not filtro.search("firefox") and not filtro.search("abrir claude: oi")
    # o krunnerrc enxuto (k23) não pode desligar este runner
    ident = plugin["X-KDE-PluginInfo-Name"]
    for rc in RAIZ.glob("packages/*/raiz/etc/**/krunnerrc"):
        cp = ini(rc)
        assert cp.get("Plugins", ident + "Enabled", fallback="true").lower() == "true", rc


# ---------------------------------------------------------------- Meta+C

def test_atalho_e_pacote():
    d = (PACOTE / "applications/org.gros.operador.desktop").read_text(encoding="utf-8")
    assert "\nExec=/usr/lib/gros/agent/terminal.py\n" in d and "\nX-KDE-Shortcuts=Meta+C\n" in d
    gancho = (RAIZ / "packages/gros-agent/montar.d/krunner.sh").read_text(encoding="utf-8")
    assert "terminal.py" in gancho and "krunner-claude" in gancho


def test_um_terminal_so(amb):
    def espera(n):
        for _ in range(100):
            if len(amb.log("konsole")) >= n:
                return
            time.sleep(0.05)
    assert terminal().returncode == 0
    espera(1)
    args = amb.log("konsole")[0]
    assert "--separate" in args and args[args.index("--desktopfile") + 1] == "org.gros.operador"
    pid = json.loads((amb.tmp / "sessao/gros/operador.json").read_text())["pid"]
    js = (amb.tmp / "sessao/gros/operador.js").read_text()
    assert f"pid = {pid}, nova = true" in js
    assert terminal().returncode == 0                               # esconde ou mostra o mesmo
    assert f"pid = {pid}, nova = false" in (amb.tmp / "sessao/gros/operador.js").read_text()
    assert len(amb.log("konsole")) == 1
    assert [c[6] for c in amb.log("busctl")[-3:]] == ["unloadScript", "loadScript", "run"]
    os.kill(pid, signal.SIGKILL)                                    # a conversa terminou: o próximo toque abre outra
    time.sleep(0.3)
    assert terminal().returncode == 0
    espera(2)
    assert len(amb.log("konsole")) == 2


def test_dois_toques_juntos_criam_um_terminal(amb):
    ps = [subprocess.Popen([sys.executable, str(AGENTE / "terminal.py")]) for _ in range(3)]
    assert [p.wait(30) for p in ps] == [0, 0, 0]
    time.sleep(0.5)
    assert len(amb.log("konsole")) == 1


def test_sem_kwin_a_janela_aberta_fica_e_o_erro_aparece(amb):
    assert terminal().returncode == 0
    amb.falso("busctl", "sys.exit(1)")
    r = terminal()
    assert r.returncode == 1 and "KWin" in r.stderr


@pytest.mark.parametrize("resposta, esperado", [("\n", ["claude", "--continuar"]), ("n\n", ["claude"]), ("", None)])
def test_conversa_terminada_oferece_continuar(amb, resposta, esperado):
    r = terminal("--sessao", input="")
    assert "Continuar" not in r.stdout                              # a primeira não tem o que continuar
    assert amb.log("gros")[-1] == ["claude"]
    antes = len(amb.log("gros"))
    r = terminal("--sessao", input=resposta)
    assert "Continuar de onde parou?" in r.stdout
    novos = [x for x in amb.log("gros")[antes:] if "--help" not in x]
    assert novos == ([esperado] if esperado else [])


def test_gros_antigo_sem_pedido_nem_continuar(amb):
    amb.falso("gros", "print('usage: gros claude [-h]' if '--help' in sys.argv else 'ok')")
    terminal("--sessao", input="")
    r = terminal("--sessao", input="")
    assert "Continuar" not in r.stdout and amb.log("gros")[-1] == ["claude"]
    from urllib.parse import quote
    terminal("--sessao", quote(PEDIDO), input="")
    assert amb.log("claude") == [["--", PEDIDO]]
