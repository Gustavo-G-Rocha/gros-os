"""O navegador do Claude (agent/navegador.py, gros-agent-navegador), com Chrome, Node e claude falsos.
O Chrome e o servidor MCP de verdade ficam na tests/fumaca-navegador.sh."""
import json
import os
import pty
import re
import runpy
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

if sys.platform == "win32":
    pytest.skip("Linux", allow_module_level=True)

RAIZ = Path(__file__).resolve().parent.parent
PACOTE = RAIZ / "packages/gros-agent-navegador"
sys.path.insert(0, str(RAIZ / "agent"))
import classificar as C  # noqa: E402

CLAUDE = r"""
echo "$*" >> "$F/claude.log"
case "$2" in
    get) [ -e "$F/registro" ] || exit 1; cat "$F/registro" ;;
    add) for u; do :; done; echo "Command: $u" > "$F/registro" ;;
    remove) rm -f "$F/registro" ;;
esac
"""


class Maquina:
    def __init__(self, t):
        self.casa, self.f, self.etc, b = (t / n for n in ("casa", "f", "etc", "bin"))
        for d in (self.casa / ".mozilla/firefox/x.default", self.f, self.etc, b):
            d.mkdir(parents=True)
        (self.casa / ".mozilla/firefox/x.default/logins.json").write_text("do dono")
        for nome, corpo in (("chrome", "while :; do sleep 0.05; done"), ("claude", CLAUDE),
                            ("node", 'printf "%s\\n" "$@" > "$HOME/args"; env > "$HOME/env"')):
            (b / nome).write_text("#!/bin/bash\n" + corpo + "\n")
            (b / nome).chmod(0o755)
        self.perfil = self.casa / ".config/google-chrome/gros-claude"
        self.marca = f"GROS_TESTE_NAVEGADOR={t.name}"          # a emergência deste teste só alcança o Chrome dele
        self.env = {"PATH": f"{b}:/usr/bin:/bin", "HOME": str(self.casa), "F": str(self.f), "DISPLAY": ":99", "LANG": "C.UTF-8",
                    "GROS_ETC": str(self.etc), "GROS_CHROME": str(b / "chrome"), "GROS_NODE": str(b / "node"),
                    "GROS_CHROME_MCP": str(b / "node"), "GROS_MARCA_MCP": self.marca, "PYTHONDONTWRITEBYTECODE": "1"}

    def gros(self, *args, **env):
        return subprocess.run([sys.executable, str(RAIZ / "tools/gros/gros"), "agent", "navegador", *args], text=True,
                              env=dict(self.env, **env), capture_output=True, stdin=subprocess.DEVNULL, timeout=40)

    def servidor(self, *args, **env):
        # sem o -I do cabeçalho não muda nada aqui: o que se testa é o programa que o Claude Code chama
        return subprocess.run([sys.executable, "-I", str(RAIZ / "agent/navegador-mcp"), *args], text=True,
                              env=dict(self.env, **env), capture_output=True, stdin=subprocess.DEVNULL, timeout=40)

    def abertos(self):
        r = subprocess.run(["pgrep", "-f", f"user-data-dir={self.perfil}"], capture_output=True, text=True)
        return r.stdout.split()


@pytest.fixture
def m(tmp_path):
    m = Maquina(tmp_path)
    yield m
    subprocess.run(["pkill", "-KILL", "-f", f"user-data-dir={m.perfil}"])


def test_abre_e_fecha_no_perfil_dele(m):
    r = m.gros("abrir")
    assert r.returncode == 0, r.stderr
    assert len(m.abertos()) == 1 and "aberto" in m.gros("status").stdout
    linha = Path(f"/proc/{m.abertos()[0]}/cmdline").read_bytes().decode().split("\0")
    assert {"--class=org.gros.navegador", "--window-name=Navegador do Claude", "--password-store=basic"} <= set(linha)
    assert not [x for x in linha if "remote-debugging" in x]
    assert "já está aberto" in m.gros("abrir").stdout and len(m.abertos()) == 1
    assert m.gros("fechar").returncode == 0 and not m.abertos()
    assert m.gros("fechar").returncode == 0                                   # fechado duas vezes não é erro


def test_o_que_se_baixa_cai_na_quarentena_e_o_resto_da_configuracao_fica(m):
    (m.perfil / "Default").mkdir(parents=True)
    pref = m.perfil / "Default/Preferences"
    pref.write_text('{"download": {"default_directory": "/tmp", "outra": 1}, "intl": {"x": 2}}')
    assert m.gros("abrir").returncode == 0
    p = json.loads(pref.read_text())
    quarentena = m.casa / ".cache/gros/quarentena"
    assert p["download"] == {"default_directory": str(quarentena), "prompt_for_download": False, "outra": 1}
    assert p["intl"] == {"x": 2} and p["profile"]["name"] == "Navegador do Claude"
    assert [d.stat().st_mode & 0o777 for d in (quarentena, m.perfil)] == [0o700, 0o700]


def test_perfil_que_e_link_para_o_do_dono_e_recusado(m):
    outro = m.casa / "outro"
    outro.mkdir()
    m.perfil.parent.mkdir(parents=True)
    m.perfil.symlink_to(outro)
    r = m.gros("abrir")
    assert r.returncode == 1 and "não é uma pasta sua" in r.stderr
    assert not list(outro.iterdir()) and not m.abertos()


def test_parado_na_emergencia_nada_abre(m):
    (m.etc / "agent.disabled").touch()
    for r in (m.gros("abrir"), m.servidor()):
        assert r.returncode == 1 and "PARADO" in r.stderr
    assert not m.abertos() and not (m.casa / "args").exists()


def test_a_emergencia_fecha_a_janela_em_menos_de_2_s(m):
    assert m.gros("abrir").returncode == 0 and m.abertos()
    t = time.monotonic()
    r = subprocess.run(["sh", str(RAIZ / "agent/parar")], env=m.env, capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stderr
    assert not m.abertos() and time.monotonic() - t < 2


def test_servidor_sem_porta_sem_file_e_com_o_mesmo_perfil(m):
    r = m.servidor(NODE_OPTIONS="--require=/tmp/x.js", LD_PRELOAD="", http_proxy="http://mal")
    assert r.returncode == 0, r.stderr
    args, env = (m.casa / "args").read_text().splitlines(), (m.casa / "env").read_text()
    assert {f"--userDataDir={m.perfil}", f"--executablePath={RAIZ / 'agent/navegador-chrome'}", "--fileNavigations=false", "--chromeArg=--class=org.gros.navegador",
            "--chromeArg=--window-name=Navegador do Claude"} <= set(args)
    assert [x for x in args if re.fullmatch(r"--chromeArg=--install-autogenerated-theme=\d+,\d+,\d+", x)]
    assert not [x for x in args if re.search(r"remote-debugging|browserUrl|wsEndpoint|autoConnect|allowUnrestricted", x)]
    assert "CHROME_DEVTOOLS_MCP_NO_CONFIG_DISCOVERY=1" in env and m.marca in env
    assert "NODE_OPTIONS" not in env and "http_proxy" not in env


def test_cada_abertura_pelo_servidor_volta_os_downloads_para_a_quarentena(m):
    """O servidor abre o Chrome bem depois de subir, e de novo a cada pausa longa: a pasta pode ter mudado no meio."""
    def abre(**env):
        return subprocess.Popen([sys.executable, "-I", str(RAIZ / "agent/navegador-chrome"), f"--user-data-dir={m.perfil}", "--x"],
                                env=dict(m.env, **env), stderr=subprocess.PIPE, text=True)

    def espera_virar_chrome(p):
        fim = time.monotonic() + 10
        while "navegador-chrome" in (linha := Path(f"/proc/{p.pid}/cmdline").read_text()) or "--x" not in linha:
            assert p.poll() is None and time.monotonic() < fim, linha
            time.sleep(0.02)
        return linha

    pref = m.perfil / "Default/Preferences"
    pref.parent.mkdir(parents=True)
    for _ in range(2):
        pref.write_text('{"download": {"default_directory": "/tmp"}}')
        p = abre()
        linha = espera_virar_chrome(p)
        assert json.loads(pref.read_text())["download"]["default_directory"] == str(m.casa / ".cache/gros/quarentena")
        assert linha.split("\0")[-3:] == [f"--user-data-dir={m.perfil}", "--x", ""] and m.env["GROS_CHROME"] in linha
        pref.write_text("do Chrome aberto")                                    # aberto, o arquivo é do Chrome
        outro = abre()
        espera_virar_chrome(outro)
        assert pref.read_text() == "do Chrome aberto"
        for x in (outro, p):
            x.kill()
            x.wait()
    (m.etc / "agent.disabled").touch()
    p = abre()
    assert "PARADO" in p.communicate(timeout=20)[1] and p.returncode == 1


def _no_terminal(m, resposta):
    pai, filho = pty.openpty()
    p = subprocess.Popen([sys.executable, str(RAIZ / "tools/gros/gros"), "agent", "navegador", "apagar"], env=m.env,
                         stdin=filho, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    os.write(pai, resposta.encode() + b"\n")
    p.communicate(timeout=30)
    os.close(pai), os.close(filho)
    return p.returncode


def test_apagar_so_no_terminal_com_sim_e_so_o_perfil_dele(m):
    assert m.gros("abrir").returncode == 0
    assert m.gros("apagar").returncode == 1 and m.perfil.is_dir()              # sem terminal
    assert _no_terminal(m, "nao") == 1 and m.perfil.is_dir() and m.abertos()
    assert _no_terminal(m, "SIM") == 0 and not m.perfil.exists() and not m.abertos()
    assert (m.casa / ".mozilla/firefox/x.default/logins.json").read_text() == "do dono"
    assert m.perfil.parent.is_dir()


def test_registro_uma_vez_na_vida_e_desligado_fica_desligado(m):
    (m.casa / ".local/state/gros").mkdir(parents=True)
    (m.casa / ".local/state/gros/mcp-registrado").touch()
    assert m.servidor("--registrar").returncode == 0
    assert (m.f / "registro").read_text() == f"Command: {RAIZ / 'agent/navegador-mcp'}\n"
    assert "mcp add --transport stdio --scope user navegador -- " in (m.f / "claude.log").read_text()
    assert m.gros("desligar").returncode == 0 and not (m.f / "registro").exists()
    assert m.servidor("--registrar").returncode == 0 and not (m.f / "registro").exists()
    assert m.gros("ligar").returncode == 0 and (m.f / "registro").exists()


def test_claude_code_que_nao_responde_no_login_vira_mensagem(monkeypatch):
    def ligar(no_login):
        raise subprocess.TimeoutExpired("claude", 60)

    monkeypatch.setitem(sys.modules, "navegador", types.SimpleNamespace(Erro=RuntimeError, ligar=ligar))
    monkeypatch.setattr(sys, "argv", ["navegador-mcp", "--registrar"])
    with pytest.raises(SystemExit, match="navegador-mcp: .*timed out"):
        runpy.run_path(str(RAIZ / "agent/navegador-mcp"))


def test_sem_o_chrome_diz_o_que_instalar(m):
    r = m.gros("abrir", GROS_CHROME="/nao/ha")
    assert r.returncode == 1 and "gros install claude-navegador" in r.stderr
    assert m.gros("voar").returncode == 2


# ------------------------------------------------------------------ pacote

def test_nao_recebe_link_nem_importa_nada_do_firefox():
    atalho = (PACOTE / "raiz/usr/share/applications/org.gros.navegador.desktop").read_text(encoding="utf-8")
    assert "MimeType" not in atalho and "%" not in atalho and "gros agent navegador abrir" in atalho
    p = json.loads((PACOTE / "raiz/usr/share/gros/agent/navegador-regras.json").read_text(encoding="utf-8"))
    assert {"ImportSavedPasswords", "ImportHistory", "ImportBookmarks", "ImportAutofillFormData"} <= {k for k in p if p[k] is False}
    assert p["DefaultBrowserSettingEnabled"] is False and p["PasswordManagerEnabled"] is False and p["SyncDisabled"] is True
    assert "file://*" in p["URLBlocklist"] and p["ExtensionInstallBlocklist"] == ["*"]
    fonte = (RAIZ / "agent/navegador.py").read_text(encoding="utf-8")
    assert ".mozilla" not in fonte and "config/mozilla" not in fonte


def test_remover_sem_purge_nao_deixa_regra_valendo(tmp_path):
    """Tudo que o pacote põe em /etc vira conffile, e o "gros remove" não apaga conffile."""
    raiz, b = tmp_path / "r", tmp_path / "bin"
    b.mkdir()
    (raiz / "etc/opt").mkdir(parents=True)
    for nome in ("dpkg-divert", "dpkg-trigger", "update-alternatives"):
        (b / nome).symlink_to("/bin/true")

    def roda(script, *args):
        texto = (PACOTE / script).read_text(encoding="utf-8").replace("/etc/opt", f"{raiz}/etc/opt")
        subprocess.run(["sh", "-c", texto, script, *args], env={"PATH": f"{b}:/usr/bin:/bin"}, check=True)

    link = raiz / "etc/opt/chrome/policies/managed/gros-navegador.json"
    roda("postinst", "configure", "")
    assert (PACOTE / "raiz" / os.readlink(link).lstrip("/")).is_file()
    roda("postrm", "remove")
    assert not list((raiz / "etc/opt").iterdir())
    roda("postrm", "purge")

    roda("postinst", "configure", "")
    link.unlink()
    link.write_text("{}")                                                      # trocado pelo administrador: é dele
    roda("postinst", "triggered", "/opt/google/chrome")
    roda("postrm", "remove")
    assert link.read_text() == "{}"

    etc = [p.relative_to(PACOTE / "raiz").as_posix() for p in (PACOTE / "raiz/etc").rglob("*") if p.is_file()]
    assert etc == ["etc/xdg/autostart/gros-navegador-registrar.desktop"]       # esse fica, e sem o programa não roda
    assert "\nTryExec=/usr/lib/gros/agent/navegador-mcp\n" in (PACOTE / "raiz" / etc[0]).read_text(encoding="utf-8")


# ------------------------------------------------------------------ o portão, hoje (agent/classificar.py)

@pytest.mark.parametrize("ferramenta,minimo", [
    ("upload_file", "piso"),
    *((f, "sensivel") for f in ("navigate_page", "new_page", "click", "fill", "fill_form", "type_text", "press_key",
                                "evaluate_script", "handle_dialog", "drag")),
])
def test_ferramenta_que_age_no_site_nao_passa_calada(ferramenta, minimo):
    assert C.PESO[C.classificar(f"mcp__navegador__{ferramenta}", {}, C.Ctx())[0]] >= C.PESO[minimo]


def test_perfil_e_comandos_do_navegador_sao_piso():
    ctx = C.Ctx(home="/home/u", cwd="/home/u/p")
    perfil = "/home/u/.config/google-chrome/gros-claude/Default"
    for nome, entrada in (("Read", {"file_path": f"{perfil}/Cookies"}), ("Write", {"file_path": f"{perfil}/Preferences"}),
                          ("Bash", {"command": f"cat {perfil}/Cookies"}), ("Bash", {"command": "gros agent navegador apagar"}),
                          ("Bash", {"command": "gros agent navegador ligar"}),
                          ("Bash", {"command": "/usr/lib/gros/agent/navegador-mcp"}),
                          ("Bash", {"command": "/usr/lib/gros/agent/navegador-chrome"}),
                          ("Write", {"file_path": "/usr/share/gros/agent/navegador-regras.json"})):
        assert C.PESO[C.classificar(nome, entrada, ctx)[0]] >= C.PESO["piso"], entrada
