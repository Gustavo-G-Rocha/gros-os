"""gros agent remote (agent/remoto.py, gros-remote.service; ADR 0029), com systemctl, journalctl e claude falsos.
O systemd de verdade (religar, parada de emergência) fica em tests/remoto-systemd-usuario.sh."""
import configparser
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
GROS = RAIZ / "tools/gros/gros"
PACOTE = RAIZ / "packages/gros-agent"
UNIDADE = PACOTE / "raiz/usr/lib/systemd/user/gros-remote.service"

linux = pytest.mark.skipif(sys.platform == "win32", reason="Linux")

SYSTEMCTL = r"""
echo "$*" >> "$F/systemctl.log"
[ -e "$F/mudo" ] && exit 1
shift
case "$1" in
    show) a=inactive; s=dead; p=0
          [ -e "$F/caindo" ] && { a=activating; s=auto-restart; }
          [ -e "$F/ativa" ] && { a=active; s=running; p=77; }
          h=disabled; [ -e "$F/habilitada" ] && h=enabled
          printf 'LoadState=loaded\nActiveState=%s\nSubState=%s\nUnitFileState=%s\nExecMainStatus=1\nMainPID=%s\n' $a $s $h $p ;;
    start) [ "$2" = gros-remote.service ] || exit 0
           if [ -e "$F/nao-sobe" ]; then : > "$F/caindo"; else : > "$F/ativa"; fi ;;
    stop) [ -e "$F/teimosa" ] || rm -f "$F/ativa" "$F/caindo" ;;
    enable) : > "$F/habilitada" ;;
    disable) rm -f "$F/habilitada" ;;
    list-unit-files) echo "gros-agent-mensageiro.path enabled enabled" ;;
esac
exit 0
"""
CLAUDE = r"""
{ echo "args: $*"; pwd; env | grep -E '^(ANTHROPIC_|CLAUDE_CODE_|GROS_APROVACAO)' | sort; } > "$F/claude.log"
[ -e "$F/espera" ] || exit 0
trap 'echo servidor-recebeu-int; exit 130' INT
echo servidor-no-ar
while :; do sleep 0.1; done
"""


@pytest.fixture
def m(tmp_path):
    """A máquina de mentira: nível 3, com login; os arquivos em m.f comandam os programas falsos."""
    f, bin_, etc, casa, agente = (tmp_path / n for n in ("f", "bin", "etc", "casa", "agente"))
    for d in (f, bin_, etc, casa / ".claude", agente):
        d.mkdir(parents=True)
    for nome, corpo in (("systemctl", SYSTEMCTL), ("claude", CLAUDE), ("pgrep", "exit 1"), ("pkill", "exit 1"),
                        ("journalctl", "printf 'linha velha\\n\\033[31mError: Workspace not trusted.\\033[0m\\n\\n'"),
                        ("sudo", 'while [ "${1#-}" != "$1" ]; do shift; done; exec "$@"')):
        (bin_ / nome).write_text(f"#!/bin/sh\nF='{f}'\n{corpo}\n")
        (bin_ / nome).chmod(0o755)
    shutil.copy(RAIZ / "distro.conf", etc / "distro.conf")
    (etc / "agent.level").write_text("3\n")
    (casa / ".claude/.credentials.json").write_text("")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GROS_", "CLAUDE", "ANTHROPIC_", "SUDO_"))}
    env.update(PATH=f"{bin_}:{os.environ['PATH']}", HOME=str(casa), LANG="C.UTF-8", PYTHONUTF8="1", GROS_ETC=str(etc),
               GROS_LIB=str(tmp_path / "lib-vazia"), GROS_CLAUDE=str(bin_ / "claude"), GROS_REMOTO_DE_PE_S="0.2",
               GROS_PASTA_OPERADOR=str(agente), GROS_ESTADO_AGENTE=str(tmp_path / "estado"), GROS_REGISTRO_FORCAR_RESERVA="1",
               GROS_REGISTRO_DIR=str(tmp_path / "registro"), GROS_REGISTRO_SOCK=str(tmp_path / "x.sock"),
               GROS_JOURNAL=str(tmp_path / "journal"), GROS_NOTIFY_CMD="true",
               **{k: os.environ[k] for k in ("GROS_MARCA_AGENTE", "GROS_MARCA_MCP")})          # as da suíte (tests/conftest.py)

    class M:
        pass
    m = M()
    m.f, m.etc, m.casa, m.agente, m.env, m.claude = f, etc, casa, agente, env, bin_ / "claude"
    m.feitos = lambda: [x.split()[1] for x in (f / "systemctl.log").read_text().splitlines()] if (f / "systemctl.log").exists() else []
    return m


def gros(m, *args):
    r = subprocess.run([sys.executable, str(GROS), "agent", *args], capture_output=True, text=True, env=m.env,
                       stdin=subprocess.DEVNULL, timeout=60)
    return r.returncode, r.stdout, r.stderr


def no_terminal(m, *args, respostas=()):
    """Roda num pseudoterminal que é o terminal de controle (Ctrl+C vira SIGINT). respostas = [(espera ver, digita)]."""
    import pty
    pid, fd = pty.fork()
    if pid == 0:
        os.execve(sys.executable, [sys.executable, str(GROS), "agent", *args], m.env)
    saida, fila, fim = "", list(respostas), time.monotonic() + 60
    try:
        while time.monotonic() < fim:
            if not select.select([fd], [], [], 0.2)[0]:
                continue
            try:
                pedaco = os.read(fd, 65536)
            except OSError:
                break
            if not pedaco:
                break
            saida += pedaco.decode("utf-8", "replace")
            while fila and fila[0][0] in saida:
                os.write(fd, fila.pop(0)[1].encode())
        else:
            os.kill(pid, signal.SIGKILL)
    finally:
        _, st = os.waitpid(pid, 0)
        os.close(fd)
    return os.waitstatus_to_exitcode(st), saida.replace("\r\n", "\n")


SIM = [("Digite SIM", "SIM\n")]


# ------------------------------------------------------------------ on

@linux
def test_on_sem_terminal_recusa(m):
    cod, _, err = gros(m, "remote", "on")
    assert cod == 1 and "terminal de verdade" in err
    assert not (m.f / "claude.log").exists() and "start" not in m.feitos() and "enable" not in m.feitos()


IMPEDIMENTOS = {
    "sem login": (lambda m: (m.casa / ".claude/.credentials.json").unlink(), "setup-token não serve"),
    "nivel 0": (lambda m: (m.etc / "agent.level").write_text("0\n"), "nível 0"),
    "sem claude": (lambda m: m.claude.unlink(), "gros install claude"),
    "emergencia": (lambda m: (m.etc / "agent.disabled").touch(), "parada de emergência"),
}


@linux
@pytest.mark.parametrize("caso", IMPEDIMENTOS)
def test_impedimento_barra_o_on_e_o_servico(m, caso):
    prepara, texto = IMPEDIMENTOS[caso]
    pode = [sys.executable, "-I", str(RAIZ / "agent/remoto.py"), "pode-subir"]
    assert subprocess.run(pode, env=m.env, capture_output=True).returncode == 0
    prepara(m)
    cod, saida = no_terminal(m, "remote", "on", respostas=SIM)
    assert cod == 1 and texto in saida and "Digite SIM" not in saida
    assert not (m.f / "claude.log").exists() and "start" not in m.feitos() and "enable" not in m.feitos()
    r = subprocess.run(pode, env=m.env, capture_output=True, text=True)
    assert r.returncode == 1 and texto in r.stderr
    # ligado e parado por isso: o status explica
    (m.f / "habilitada").touch()
    _, saida, _ = gros(m, "remote", "status")
    assert "CAÍDO" in saida and texto in saida


@linux
def test_on_mostra_o_risco_faz_as_perguntas_e_so_entao_liga(m):
    m.env.update(ANTHROPIC_API_KEY="x", CLAUDE_CODE_OAUTH_TOKEN="x")
    cod, saida = no_terminal(m, "remote", "on", respostas=SIM)
    assert cod == 0, saida
    antes = saida[:saida.index("Digite SIM")]
    assert "sudo" in antes and "dispositivos confiáveis" in antes and "nível de autonomia agora: 3" in antes
    assert "Remote Control ligado." in saida
    args, onde, *ambiente = (m.f / "claude.log").read_text().splitlines()
    assert re.fullmatch(r"args: remote-control --name \S+ --spawn=same-dir", args) and onde == str(m.agente.resolve())
    assert ambiente == ["GROS_APROVACAO_NA_TELA=0"]                      # sem as credenciais que o servidor recusa
    feitos = [x for x in m.feitos() if x != "show"]
    assert feitos == ["stop", "start", "enable"] and (m.f / "ativa").exists() and (m.f / "habilitada").exists()
    # de novo: já está ligado, não pergunta nem derruba a sessão de quem está no celular
    cod, saida = no_terminal(m, "remote", "on")
    assert cod == 0 and "já está ligado" in saida and [x for x in m.feitos() if x != "show"] == feitos


@linux
def test_ctrl_c_fecha_o_servidor_e_nao_o_gros(m):
    (m.f / "espera").touch()
    cod, saida = no_terminal(m, "remote", "on", respostas=[*SIM, ("servidor-no-ar", "\x03")])
    assert cod == 0 and "servidor-recebeu-int" in saida and "Remote Control ligado." in saida
    assert (m.f / "habilitada").exists()


@linux
def test_on_sem_o_sim_nao_faz_nada(m):
    cod, saida = no_terminal(m, "remote", "on", respostas=[("Digite SIM", "s\n")])
    assert cod == 1 and "cancelado" in saida
    assert not (m.f / "claude.log").exists() and set(m.feitos()) == {"show"}


@linux
def test_servico_que_nao_fica_de_pe_nao_vale_como_ligado(m):
    (m.f / "nao-sobe").touch()
    cod, saida = no_terminal(m, "remote", "on", respostas=SIM)
    assert cod == 1 and "não ficou de pé" in saida and "Remote Control ligado." not in saida
    assert "o servidor disse: Error: Workspace not trusted.\n" in saida    # a última linha, sem cor
    assert not (m.f / "habilitada").exists() and not (m.f / "caindo").exists()


@linux
def test_usa_a_pasta_de_trabalho_do_operador_quando_existe(m):
    (m.agente / "trabalho").mkdir()
    assert no_terminal(m, "remote", "on", respostas=SIM)[0] == 0
    assert (m.f / "claude.log").read_text().splitlines()[1] == str((m.agente / "trabalho").resolve())


# ------------------------------------------------------------------ off e status

@linux
def test_off_desliga_sempre_sem_perguntar(m):
    for prepara in (lambda m: None, *(p for p, _ in IMPEDIMENTOS.values())):
        prepara(m)
        for n in ("ativa", "habilitada"):
            (m.f / n).touch()
        cod, saida, err = gros(m, "remote", "off")
        assert (cod, saida) == (0, "Remote Control desligado.\n"), err
        assert not (m.f / "ativa").exists() and not (m.f / "habilitada").exists()
    assert gros(m, "remote", "off")[0] == 0                              # já desligado


@linux
@pytest.mark.parametrize("defeito", ["teimosa", "mudo"])
def test_off_nao_diz_que_desligou_sem_conferir(m, defeito):
    for n in ("ativa", "habilitada", defeito):
        (m.f / n).touch()
    cod, saida, err = gros(m, "remote", "off")
    assert cod == 1 and saida == "" and "gros agent stop" in err


@linux
def test_status_diz_ligado_desligado_ou_caido_e_por_que(m):
    def ver():
        texto = gros(m, "status")[1]
        curto = gros(m, "remote")[1]
        assert curto and curto in texto                                  # as mesmas linhas nos dois comandos
        return json.loads(gros(m, "status", "json")[1])["remote"], curto
    assert ver() == ({"estado": "desligado", "motivo": ""}, "Remote Control: desligado\n")
    (m.f / "ativa").touch()
    e, texto = ver()
    assert e["estado"] == "ligado" and "até você sair da sessão" in texto
    (m.f / "habilitada").touch()
    assert ver() == ({"estado": "ligado", "motivo": ""}, "Remote Control: ligado\n")
    (m.f / "ativa").unlink()
    e, texto = ver()
    assert e["estado"] == "caido" and "gros agent remote on" in texto
    (m.f / "caindo").touch()
    e, texto = ver()
    assert e["estado"] == "caido" and "código 1" in e["motivo"] and "o servidor disse: Error: Workspace not trusted." in texto
    (m.f / "mudo").touch()
    assert ver()[0]["estado"] == "desconhecido"
    assert gros(m, "remote", "religar")[0] == 2


@linux
def test_emergencia_derruba_e_a_volta_nao_religa(m):
    (m.f / "ativa").touch()
    assert gros(m, "stop")[0] == 0
    paradas = [x for x in (m.f / "systemctl.log").read_text().splitlines() if x.startswith("--user stop ")]
    assert sum("gros-remote.service" in x.split() for x in paradas) == 1 and not (m.f / "ativa").exists()
    (m.f / "systemctl.log").unlink()
    cod, saida = no_terminal(m, "start")
    assert cod == 0 and "agente de volta" in saida and not (m.etc / "agent.disabled").exists()
    partidas = [x for x in (m.f / "systemctl.log").read_text().splitlines() if x.startswith("--user start ")]
    assert partidas == ["--user start gros-agent-mensageiro.path"]       # só o que estava habilitado
    assert json.loads(gros(m, "status", "json")[1])["remote"]["estado"] == "desligado"


# ------------------------------------------------------------------ unidade e pacote

def ler_unidade():
    cp = configparser.ConfigParser(interpolation=None, delimiters=("=",), comment_prefixes=("#",))
    cp.optionxform = str
    cp.read(UNIDADE, encoding="utf-8")
    return cp


def test_unidade():
    u = ler_unidade()
    s = u["Service"]
    assert u["Unit"]["ConditionPathExists"] == "!/etc/gros/agent.disabled"
    assert s["ExecCondition"].endswith("/usr/lib/gros/agent/remoto.py pode-subir")
    assert (s["Restart"], s["RestartSec"]) == ("always", "60")           # a saída por falta de rede pode ser código 0
    assert s["Environment"] == "GROS_APROVACAO_NA_TELA=0" and int(s["TimeoutStopSec"]) < 2
    codigo = (RAIZ / "agent/remoto.py").read_text(encoding="utf-8")
    assert s["UnsetEnvironment"].split() == re.findall(r'"(\w+)"', re.search(r"CREDENCIAIS_DO_AMBIENTE = (.*)", codigo)[1])
    assert '/usr/bin/claude remote-control --name "$$1" --spawn=same-dir' in s["ExecStart"] and s["ExecStart"].endswith(" %H")
    assert 'OPCOES = ["remote-control", "--name", socket.gethostname(), "--spawn=same-dir"]' in codigo


@linux
def test_pacote_leva_o_modulo_e_nunca_liga_a_unidade(tmp_path):
    subprocess.run(["bash", str(PACOTE / "montar.d/remoto.sh"), str(tmp_path), str(RAIZ)], check=True)
    assert (tmp_path / "usr/lib/gros/agent/remoto.py").read_bytes() == (RAIZ / "agent/remoto.py").read_bytes()
    # o prerm o para (test_pendencias.py); os outros não mexem nele
    assert not any("gros-remote" in (PACOTE / n).read_text(encoding="utf-8") for n in ("montar", "preinst", "postinst", "postrm"))
    if not shutil.which("systemctl"):
        pytest.skip("sem systemctl")
    # `preset-all` (o systemd pode rodá-lo no primeiro boot) habilita o que não tem regra
    shutil.copytree(PACOTE / "raiz/usr/lib/systemd", tmp_path / "usr/lib/systemd")
    subprocess.run(["systemctl", f"--root={tmp_path}", "--global", "preset-all"], check=True, capture_output=True)
    links = {p.name for p in (tmp_path / "etc/systemd/user").rglob("*") if p.is_symlink()}
    assert "gros-agent-mensageiro.path" in links and "gros-remote.service" not in links


@linux
def test_remover_o_pacote_para_o_servidor_antes_de_tirar_as_travas(tmp_path):
    """O prerm, com a pasta de teste no lugar da raiz e um deb-systemd-invoke que anota se as travas ainda estavam lá."""
    texto = (PACOTE / "prerm").read_text(encoding="utf-8")
    condicao = '[ -z "$R" ] && [ -d /run/systemd/system ]'
    assert texto.count('R="${DPKG_ROOT:-}"') == 1 and texto.count(condicao) == 1
    script = tmp_path / "prerm"
    script.write_text(texto.replace('R="${DPKG_ROOT:-}"', f'R="{tmp_path}"').replace(condicao, "true"))
    base = tmp_path / "etc/claude-code/managed-settings.d/10-gros-base.json"
    base.parent.mkdir(parents=True)
    invoke, log = tmp_path / "bin/deb-systemd-invoke", tmp_path / "log"
    invoke.parent.mkdir()
    invoke.write_text(f'#!/bin/sh\ntest -e "{base}" && echo "$*" >> "{log}"\nexit 1\n')          # erro não segura a remoção
    invoke.chmod(0o755)

    def rodar(acao):
        base.write_text("{}")
        log.write_text("")
        r = subprocess.run(["sh", str(script), acao], env={"PATH": f"{tmp_path}/bin:/usr/bin:/bin"}, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return any(l.startswith("--user stop gros-remote.service") for l in log.read_text().splitlines())
    assert rodar("remove") and not base.exists()
    assert not rodar("upgrade") and base.exists()                    # atualizar não derruba quem está usando


@linux
def test_systemd_analyze_verify():
    if not shutil.which("systemd-analyze"):
        pytest.skip("sem systemd-analyze")
    r = subprocess.run(["systemd-analyze", "--user", "verify", str(UNIDADE)], capture_output=True, text=True)
    assert (r.returncode, r.stdout + r.stderr) == (0, "")
