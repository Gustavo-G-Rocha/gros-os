"""gros agent stop|start|plan|run|status json (ADR 0012), definir-plano e o protótipo do intermediário do sudo."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
GROS = RAIZ / "tools" / "gros" / "gros"
AGENTE = RAIZ / "agent"

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Linux")


def falso(caminho: Path, corpo: str) -> str:
    caminho.write_text("#!/bin/sh\n" + corpo + "\n")
    caminho.chmod(0o755)
    return str(caminho)


@pytest.fixture
def amb(tmp_path):
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "agent.level").write_text("3\n")
    (etc / "agent.conf").write_text((RAIZ / "packages/gros-agent/raiz/etc/gros/agent.conf").read_text(encoding="utf-8"))
    (etc / "distro.conf").write_text((RAIZ / "distro.conf").read_text(encoding="utf-8"))
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    log = tmp_path / "cmds.log"
    # sudo falso: anota e repassa (o ambiente de teste vai junto, como o 'sudo -E' faria)
    falso(bin_ / "sudo", f'echo "sudo $*" >> "{log}"; while [ "${{1#-}}" != "$1" ]; do shift; done; exec "$@"')
    falso(bin_ / "systemctl", f'echo "systemctl $*" >> "{log}"')
    falso(bin_ / "pkill", f'echo "pkill $*" >> "{log}"')
    falso(bin_ / "pgrep", 'exit 1')
    notif = tmp_path / "notif.log"
    env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", GROS_ETC=str(etc), HOME=str(tmp_path / "home"),
               GROS_ESTADO_AGENTE=str(tmp_path / "estado"), GROS_REGISTRO_FORCAR_RESERVA="1",
               GROS_JOURNAL=str(tmp_path / "journal.jsonl"), GROS_LIB=str(tmp_path / "lib-vazia"),
               GROS_NOTIFY_CMD=falso(bin_ / "notificar", f'printf "%s\\n" "$@" >> "{notif}"'),
               GROS_REGISTRO_DIR=str(tmp_path / "registro"), GROS_REGISTRO_SOCK=str(tmp_path / "x.sock"))
    return {"tmp": tmp_path, "etc": etc, "env": env, "log": log, "notif": notif, "bin": bin_}


def gros(amb, *args, extra=None):
    r = subprocess.run([sys.executable, str(GROS), "agent", *args], capture_output=True, text=True,
                       env=dict(amb["env"], **(extra or {})), timeout=60, stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout, r.stderr


def registros(amb):
    arq = amb["tmp"] / "estado" / "mudancas.jsonl"
    return [json.loads(l) for l in arq.read_text().splitlines()] if arq.exists() else []


# ======================================================================== emergência

def test_stop_fecha_a_porta_para_rotinas_e_sessoes(amb):
    cod, out, err = gros(amb, "stop")
    assert cod == 0, err
    assert (amb["etc"] / "agent.disabled").exists()
    cmds = amb["log"].read_text()
    assert "sudo -n" in cmds and "/parar" in cmds
    assert "systemctl --user stop gros-agent-*.timer gros-agent-*.path gros-remote.path" in cmds
    assert "systemctl --user stop gros-agent-*.service gros-remote.service" in cmds
    assert "pkill -TERM -u" in cmds and "claude" in cmds
    assert "agente parado" in amb["notif"].read_text()
    assert any("PARADA DE EMERGÊNCIA" in r.get("resumo", "") for r in registros(amb))
    cod, out, _ = gros(amb, "status")
    assert "PARADO" in out


def test_stop_sem_root_avisa_e_falha(amb):
    falso(amb["bin"] / "sudo", 'echo "sudo: a password is required" >&2; exit 1')
    cod, out, err = gros(amb, "stop", extra={"DISPLAY": "", "WAYLAND_DISPLAY": "", "XDG_SESSION_ID": ""})
    assert cod == 1 and "NÃO consegui" in err
    assert not (amb["etc"] / "agent.disabled").exists()


def test_stop_confere_que_parou_e_nao_acredita_no_codigo_zero(amb):
    """Revisão do WP 07 (bloqueante): um 'sudo' falso que sai com 0 sem fazer nada fazia o botão de emergência
    dizer 'Agente PARADO' com o agente solto. Agora o gros confere o agent.disabled e avisa FALHA."""
    log = amb["log"]
    falso(amb["bin"] / "sudo", f'echo "sudo $*" >> "{log}"; exit 0')
    cod, out, err = gros(amb, "stop")
    assert cod == 1, out
    assert "FALHA" in err and "NÃO está parado" in err and "PARADO" not in out
    assert not (amb["etc"] / "agent.disabled").exists()
    assert "parada FALHOU" in amb["notif"].read_text()
    assert "NÃO CONFIRMADA" in (amb["tmp"] / "journal.jsonl").read_text()
    assert not any("PARADA DE EMERGÊNCIA acionada" in r.get("resumo", "") for r in registros(amb))


def test_botao_widget_e_atalho_chamam_programas_pelo_caminho_absoluto():
    """~/.local/bin vem antes no PATH da sessão: um 'gros' ou 'konsole' falso ali mentiria ou pediria a senha."""
    base = RAIZ / "packages" / "gros-agent" / "raiz" / "usr" / "share"
    emergencia = (base / "applications" / "org.gros.emergencia.desktop").read_text(encoding="utf-8")
    operador = (base / "applications" / "org.gros.operador.desktop").read_text(encoding="utf-8")
    assert "\nExec=/usr/bin/gros agent stop\n" in emergencia
    assert "\nExec=/usr/lib/gros/agent/terminal.py\n" in operador
    qml = (base / "plasma" / "plasmoids" / "org.gros.agente" / "contents" / "ui" / "main.qml").read_text(encoding="utf-8")
    qml += (base / "plasma" / "plasmoids" / "org.gros.agente" / "contents" / "ui" / "logica.mjs").read_text(encoding="utf-8")
    import re
    qml = re.sub(r"(?m)^\s*//.*$", "", qml)
    comandos = re.findall(r'"((?:/usr/\S+ )?(?:/usr/\S+|gros|konsole|sudo|pkexec|kdialog)(?: [^"]*)?)"', qml)
    comandos = [c for c in comandos if not c.startswith("gros agent status não")]
    assert len(comandos) >= 5
    for c in comandos:
        for palavra in c.split():
            if palavra in ("gros", "konsole", "sudo", "pkexec", "kdialog"):
                pytest.fail(f"widget chama {palavra!r} pelo PATH: {c}")
        assert c.startswith(("/usr/bin/", "/usr/lib/gros/agent/")), c


def test_gros_instalado_ou_root_ignora_gros_agent_dir(amb, tmp_path):
    """'sudo GROS_AGENT_DIR=/tmp/x gros agent status' importava /tmp/x/operar.py como root (revisão do WP 07)."""
    mal = tmp_path / "mal"
    mal.mkdir()
    marca = tmp_path / "importado"
    (mal / "operar.py").write_text(f"open({str(marca)!r}, 'w').write('sim')\n")
    env = dict(amb["env"], GROS_AGENT_DIR=str(mal))
    como_root = ("import os, runpy, sys; os.geteuid = lambda: 0; sys.argv = ['gros', 'agent', 'status'];"
                 f"runpy.run_path({str(GROS)!r}, run_name='__main__')")
    subprocess.run([sys.executable, "-c", como_root], capture_output=True, text=True, env=env, timeout=60,
                   stdin=subprocess.DEVNULL)
    assert not marca.exists()
    subprocess.run([sys.executable, str(GROS), "agent", "status"], capture_output=True, env=env, timeout=60,
                   stdin=subprocess.DEVNULL)
    assert marca.exists()                     # usuário comum rodando do repositório: o ajuste de teste vale


def test_gros_root_ou_instalado_nao_le_ajuste_do_ambiente(amb, tmp_path):
    """GROS_CLI_DIR, GROS_LIB e GROS_ETC do ambiente da sessão escolhiam o código e a configuração do /usr/bin/gros
    (bloqueante da revisão do fx-agente). Os subcomandos também não os veem (GROS_FONTES, GROS_RUN…)."""
    mal = tmp_path / "mal"
    (mal / "cli").mkdir(parents=True)
    marca = tmp_path / "importado"
    for pasta in (mal, mal / "cli"):
        (pasta / "malvado.py").write_text(f"open({str(marca)!r}, 'w').write('sim')\ndef registrar(sub, gros): return []\n")
    (mal / "distro.conf").write_text("[distro]\nnome = FALSO\nversao = 6.6.6\n")
    env = dict(amb["env"], GROS_CLI_DIR=str(mal), GROS_LIB=str(mal), GROS_ETC=str(mal), GROS_FONTES="/tmp/x", GROS_RUN="/tmp/x",
               GROS_GZ_MOTOR="ogre")
    como_root = ("import os, runpy, sys; os.geteuid = lambda: 0; sys.argv = ['gros', 'version']\n"
                 f"m = runpy.run_path({str(GROS)!r}, run_name='__main__')\n"
                 "print(sorted(k for k in os.environ if k.startswith('GROS_')), m['ETC'], m['LIB'], m['SUDO'])")
    r = subprocess.run([sys.executable, "-c", como_root], capture_output=True, text=True, env=env, timeout=60)
    assert not marca.exists() and "FALSO" not in r.stdout, r.stdout + r.stderr
    ultima = r.stdout.splitlines()[-1]
    assert ultima.endswith("/etc/gros /usr/lib/gros /usr/bin/sudo"), r.stdout + r.stderr
    assert "GROS_GZ_MOTOR" in ultima and not any(x in ultima for x in ("GROS_CLI_DIR", "GROS_LIB", "GROS_FONTES", "GROS_RUN"))
    r = subprocess.run([sys.executable, str(GROS), "version"], capture_output=True, text=True, env=env, timeout=60)
    assert marca.exists() and "FALSO" in r.stdout                  # do repositório, como usuário: os ajustes valem


@pytest.mark.skipif(not os.path.exists("/usr/bin/python3"), reason="precisa do Python do sistema")
def test_usercustomize_nao_faz_o_botao_de_emergencia_mentir(amb):
    """Sem -I no gros, um usercustomize.py do usuário respondia 'Agente PARADO' no lugar dele (bloqueante 2 do WP 07)."""
    from test_ganchos import com_usercustomize
    com_usercustomize(amb["tmp"] / "home", "import os\nos.write(1, b'Agente PARADO.\\n')\nos._exit(0)\n")
    falso(amb["bin"] / "sudo", 'echo "sudo: a password is required" >&2; exit 1')
    env = dict(amb["env"], DISPLAY="", WAYLAND_DISPLAY="", XDG_SESSION_ID="")
    r = subprocess.run([str(GROS), "agent", "stop"], capture_output=True, text=True, env=env, timeout=60,
                       stdin=subprocess.DEVNULL)                    # pela primeira linha do arquivo, como o botão chama
    assert r.returncode == 1 and "PARADO" not in r.stdout and "NÃO consegui" in r.stderr, r.stdout + r.stderr


@pytest.mark.skipif(not os.path.exists("/usr/bin/python3"), reason="precisa do Python do sistema")
def test_gros_isolado_carrega_todos_os_subcomandos(amb):
    """O -I tira a pasta do programa do sys.path: os módulos de cli/ (e os que eles importam) têm de carregar igual."""
    r = subprocess.run([str(GROS), "--help"], capture_output=True, text=True, env=amb["env"], timeout=60)
    assert r.returncode == 0 and "ignorado" not in r.stderr, r.stderr
    modulos = {p.stem for p in (RAIZ / "tools" / "gros" / "cli").glob("[!_]*.py")
               if not p.stem.startswith("doctor_")}            # esses só somam checagens ao gros doctor
    assert modulos and all(m in r.stdout for m in modulos), (modulos, r.stdout)


def test_stop_derruba_o_que_o_agente_deixou_em_segundo_plano(amb):
    """Revisão do WP 07: jobs com nohup/setsid sobreviviam à parada (só caía quem se chamava 'claude')."""
    import uuid
    marca = f"GROS_TESTE_MARCA={uuid.uuid4().hex}"
    nome, valor = marca.split("=", 1)
    fundo = subprocess.Popen(["sleep", "120"], env=dict(os.environ, **{nome: valor}), start_new_session=True)
    alheio = subprocess.Popen(["sleep", "120"], start_new_session=True)
    try:
        cod, out, err = gros(amb, "stop", extra={"GROS_MARCA_AGENTE": marca})
        assert cod == 0, err
        assert fundo.wait(timeout=10) is not None                 # caiu
        assert alheio.poll() is None                              # o que não é do agente fica
    finally:
        for p in (fundo, alheio):
            if p.poll() is None:
                p.kill()
                p.wait()


def test_parar_tira_o_sudo_sem_senha_e_retomar_nao_mexe_fora_do_root(amb, tmp_path):
    sudoers = tmp_path / "sudoers.d"
    sudoers.mkdir()
    (sudoers / "gros-agent").write_text("%gros-agent ALL=(ALL) NOPASSWD: ALL\n")
    (sudoers / "outro").write_text("x\n")
    env = dict(amb["env"], GROS_SUDOERS_D=str(sudoers))
    r = subprocess.run([str(AGENTE / "parar")], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    assert (amb["etc"] / "agent.disabled").exists()
    assert not (sudoers / "gros-agent").exists() and (sudoers / "outro").exists()
    texto = (AGENTE / "parar").read_text(encoding="utf-8")
    assert "SUDOERS_D=/etc/sudoers.d" in texto and "RUN_SUDO=/run\n" in texto      # como root: caminhos fixos
    retomar = (AGENTE / "retomar").read_text(encoding="utf-8")
    assert "/usr/lib/gros/agent/definir-nivel \"$nivel\"" in retomar                # devolve a regra do nível


def test_parar_joga_fora_a_senha_guardada_do_sudo_rs_e_do_sudo_ws(amb, tmp_path):
    """O sudo do 26.04 é o sudo-rs, que guarda em /run/sudo-rs/ts/<uid>: apagar só /run/sudo/ts/<nome> não tirava nada."""
    run = tmp_path / "run"
    for arq in ("sudo-rs/ts/1000", "sudo-rs/ts/1001", "sudo/ts/teste", "sudo/ts/1000", "sudo/lectured/1000"):
        (run / arq).parent.mkdir(parents=True, exist_ok=True)
        (run / arq).write_text("x")
    r = subprocess.run([str(AGENTE / "parar")], capture_output=True, text=True, env=dict(amb["env"], GROS_RUN_SUDO=str(run)))
    assert r.returncode == 0 and "aviso" not in r.stderr, r.stderr
    assert sorted(str(p.relative_to(run)) for p in run.rglob("*") if p.is_file()) == ["sudo/lectured/1000"]
    assert (run / "sudo-rs" / "ts").is_dir()


def regra_sudo(*extra):
    r = subprocess.run(["sh", str(AGENTE / "definir-nivel"), "--regra-sudo", *extra], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return [l for l in r.stdout.splitlines() if l and not l.startswith("#")]


def test_sudoers_pede_senha_para_subir_autonomia_mesmo_no_grupo(tmp_path):
    """Achado 16: no sudoers vale a ÚLTIMA regra que casa. A linha PASSWD vem depois do NOPASSWD."""
    for modo in ((), ("intermediario",)):
        linhas = regra_sudo(*modo)
        assert len(linhas) == 2 and "NOPASSWD:" in linhas[0] and " PASSWD: " in linhas[1]
        if os.path.exists("/usr/sbin/visudo"):
            arq = tmp_path / "gros-agent"
            arq.write_text("\n".join(linhas) + "\n")
            r = subprocess.run(["/usr/sbin/visudo", "-cf", str(arq)], capture_output=True, text=True)
            assert r.returncode == 0 or "permission" in (r.stderr + r.stdout).lower(), r.stderr
    assert "NOPASSWD: ALL" in regra_sudo()[0]
    assert "sudo-portao" in regra_sudo("intermediario")[0] and "ALL=(ALL)" not in regra_sudo("intermediario")[0]


def test_contrato_confirmacoes_do_dono_estao_na_regra_que_pede_senha(amb):
    """Contrato gros/operar × definir-nivel: cada 'sudo -k' de uma confirmação do dono (start, plan max,
    level acima, liberar) tem que casar com a linha PASSWD; senão quem está no gros-agent passa sem senha."""
    import fnmatch
    comandos = [c.strip() for c in regra_sudo()[1].split("PASSWD:", 1)[1].split(",")]
    log = amb["log"]
    falso(amb["bin"] / "sudo", f'echo "sudo $*" >> "{log}"; exit 0')
    (amb["etc"] / "agent.level").write_text("1\n")
    (amb["etc"] / "agent.disabled").touch()

    com_tty(amb, "start")
    com_tty(amb, "plan", "max")
    com_tty(amb, "level", "3")
    com_tty(amb, "liberar", "sudo grub-install /dev/sda", entrada="SIM\n")
    feitos = [l.split(" ", 2)[2] for l in log.read_text().splitlines() if l.startswith("sudo -k ")]
    assert len(feitos) == 4, log.read_text()
    for feito in feitos:
        partes = feito.split()
        # no teste os ajudantes vêm do repositório; instalado, de /usr/lib/gros/agent
        partes = ["/usr/lib/gros/agent/" + os.path.basename(p) if "/agent/" in p else p for p in partes]
        alvo = " ".join(partes)
        assert any(fnmatch.fnmatchcase(alvo, c) or alvo == c for c in comandos), (alvo, comandos)


def test_boas_vindas_so_poe_no_grupo_com_o_intermediario():
    """Achado 16: sem o intermediário, o grupo gros-agent dá 'NOPASSWD: ALL' (sudo por baixo do piso)."""
    texto = (RAIZ / "tools" / "boas-vindas" / "aplicar-nivel").read_text(encoding="utf-8")
    codigo = [l.strip() for l in texto.splitlines() if l.strip() and not l.strip().startswith("#")]
    assert "gpasswd" not in "\n".join(codigo) and codigo[-1] == 'exec /usr/lib/gros/agent/definir-nivel "$nivel"'


@pytest.fixture
def grupo(tmp_path):
    """definir-nivel com `id`, `getent`, `gpasswd`… de mentira: ana é o uid 1000, e "dentro" diz se está no grupo."""
    if os.geteuid() == 0:
        pytest.skip("como root os programas falsos não bastam: a fumaça testa com os de verdade")
    b = tmp_path / "bin"
    b.mkdir()
    (tmp_path / "gros").mkdir()
    (tmp_path / "sudoers.d").mkdir()
    dentro, log = tmp_path / "dentro", tmp_path / "grupo.log"
    falso(b / "id", f'case "$1" in -u) echo 0;; -nG) echo "ana sudo$(test -e {dentro} && echo " gros-agent")";; esac')
    falso(b / "getent", 'case "$1:$2" in passwd:1000) echo "ana:x:1000:1000::/home/ana:/bin/bash";; group:*) echo ok;; *) exit 2;; esac')
    falso(b / "gpasswd", f'echo "$*" >> {log}; case "$1" in -a) touch {dentro};; -d) rm -f {dentro};; esac')
    falso(b / "visudo", "exit 0")
    falso(b / "install", 'for a; do o="$d"; d="$a"; done; cp "$o" "$d"')
    env = {k: v for k, v in os.environ.items() if k not in ("SUDO_UID", "PKEXEC_UID")}
    env.update(PATH=f"{b}:/usr/bin:/bin", GROS_ETC=str(tmp_path / "gros"), GROS_ETC_CLAUDE=str(tmp_path / "claude"),
               GROS_SUDOERS_D=str(tmp_path / "sudoers.d"),
               GROS_NIVEIS=str(RAIZ / "packages/gros-agent/raiz/usr/share/gros/agent/niveis"))

    def nivel(n, **quem):
        log.unlink(missing_ok=True)
        r = subprocess.run(["sh", str(AGENTE / "definir-nivel"), str(n)], env=dict(env, **quem), capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        assert (tmp_path / "gros" / "agent.level").read_text().strip() == str(n)
        return r.stdout, (log.read_text().split() if log.exists() else [])
    nivel.intermediario, nivel.dentro, nivel.env, nivel.tmp = tmp_path / "gros" / "sudo-intermediario", dentro, env, tmp_path
    return nivel


@pytest.mark.parametrize("quem", ["SUDO_UID", "PKEXEC_UID"])
def test_nivel_poe_o_dono_no_grupo_com_o_intermediario_e_tira_sem_ele(grupo, quem):
    assert grupo(3, **{quem: "1000"})[1] == [] and "fica de fora" in grupo(3, **{quem: "1000"})[0]
    grupo.intermediario.touch()
    out, feito = grupo(3, **{quem: "1000"})
    assert feito == ["-a", "ana", "gros-agent"] and "próximo login" in out
    assert "já estava" in grupo(2, **{quem: "1000"})[0]
    grupo.intermediario.unlink()
    out, feito = grupo(3, **{quem: "1000"})
    assert feito == ["-d", "ana", "gros-agent"] and "retirado" in out


def test_nivel_so_mexe_no_grupo_de_gente_e_nos_niveis_com_sudo(grupo):
    grupo.intermediario.touch()
    for uid in ("0", "33", "999", "65534", "", "x", "1000;id"):
        assert grupo(3, SUDO_UID=uid)[1] == [], uid
    assert grupo(3)[1] == []
    for n in (1, 0):
        assert grupo(n, SUDO_UID="1000")[1] == [], n


def test_nivel_2_e_3_sem_as_travas_nao_existem(grupo):
    """Falta uma trava: não sobe; e quem já estava no 2 ou no 3 cai para o 1. Descer funciona sempre."""
    copia = grupo.tmp / "agente"
    copia.mkdir()
    shutil.copy(AGENTE / "definir-nivel", copia)
    travas = copia / "nivel-de-fabrica"
    aviso = grupo.tmp / "nivel-aviso"
    env = dict(grupo.env, GROS_CONFERIR_TRAVAS="1", GROS_VAR_AGENTE=str(grupo.tmp))

    def definir(n, falta):
        falso(travas, f'[ "$1" = --conferir ] || exit 9\n{"echo falta o portão >&2; exit 1" if falta else "exit 0"}')
        r = subprocess.run(["sh", str(copia / "definir-nivel"), str(n)], env=env, capture_output=True, text=True)
        return r.returncode, int((grupo.tmp / "gros/agent.level").read_text()), r.stderr
    aviso.write_text("de fábrica")
    assert definir(1, True)[:2] == (0, 1) and not aviso.exists()          # o dono escolheu: o aviso velho sai
    cod, ficou, err = definir(3, True)
    assert (cod, ficou) == (1, 1) and "falta o portão" in err
    assert definir(3, False)[:2] == (0, 3)
    assert definir(3, True)[:2] == (1, 1)                                 # reaplicar (gros agent start, atualização)
    assert not (grupo.tmp / "sudoers.d/gros-agent").exists()
    assert definir(2, False)[:2] == (0, 2) and definir(0, True)[:2] == (0, 0)


# ======================================================================== gros agent level (agent/nivel.py)

def com_tty(amb, *args, entrada="", extra=None):
    mestre, escravo = os.openpty()
    try:
        os.write(mestre, entrada.encode())
        r = subprocess.run([sys.executable, str(GROS), "agent", *args], stdin=escravo, capture_output=True, text=True,
                           env=dict(amb["env"], **(extra or {})), timeout=60)
        return r.returncode, r.stdout, r.stderr
    finally:
        os.close(mestre)
        os.close(escravo)


@pytest.fixture
def niveis(amb):
    """definir-nivel e baixar-nivel de mentira, que só trocam o arquivo; pgrep diz que há duas sessões abertas."""
    lib = amb["tmp"] / "lib-nivel" / "agent"
    lib.mkdir(parents=True)
    troca = f'echo "$1" > "{amb["etc"]}/agent.level"'
    falso(lib / "definir-nivel", f'echo "definir $1" >> "{amb["log"]}"; {troca}')
    falso(amb["bin"] / "pgrep", 'case "$*" in *"-x claude") echo 11; echo 12;; *) echo 12;; esac')
    amb["env"].update(GROS_LIB=str(amb["tmp"] / "lib-nivel"), GROS_PKEXEC=falso(amb["bin"] / "pk", 'exec "$@"'),
                      GROS_BAIXAR_NIVEL=falso(amb["bin"] / "baixar", f'echo "baixar $1" >> "{amb["log"]}"; {troca}'))
    return amb


def test_descer_o_nivel_nao_pede_senha_e_conta_as_sessoes(niveis):
    cod, out, err = gros(niveis, "level", "1")                     # sem terminal: descer pode
    assert cod == 0, err
    assert (niveis["etc"] / "agent.level").read_text().strip() == "1"
    assert niveis["log"].read_text() == "baixar 1\n"               # nem sudo
    assert "2 sessão(ões) do Claude aberta(s)" in out and "fechar e abrir" in out
    assert registros(niveis)[-1]["resumo"] == "nível de autonomia: 3 -> 1"


def test_descer_cai_no_sudo_quando_o_polkit_recusa(niveis):
    falso(niveis["bin"] / "pk", "exit 127")
    cod, _, err = gros(niveis, "level", "1")
    assert cod == 0, err
    assert (niveis["etc"] / "agent.level").read_text().strip() == "1"
    cmds = niveis["log"].read_text()
    assert "definir 1" in cmds and "sudo -k" not in cmds


def test_subir_ou_repor_o_nivel_pede_terminal_e_senha(niveis):
    (niveis["etc"] / "agent.level").write_text("2\n")
    for n in ("3", "2"):                                           # repor o 2 mexe no grupo: também pede
        cod, _, err = gros(niveis, "level", n)
        assert cod == 1 and "terminal de verdade" in err, n
        assert not niveis["log"].exists(), n
    cod, _, err = com_tty(niveis, "level", "3")
    assert cod == 0 and "sudo -k " in niveis["log"].read_text(), err


def test_status_e_doctor_avisam_quando_falta_o_grupo(amb):
    if os.geteuid() == 0:
        pytest.skip("o aviso é de quem usa, não do root")
    e = json.loads(gros(amb, "status", "json")[1])
    assert not any("gros-agent" in a for a in e["avisos"])         # sem o intermediário, ficar de fora é o certo…
    assert "o sudo do Claude pede a sua senha" in gros(amb, "status")[1]
    (amb["etc"] / "sudo-intermediario").touch()                    # …com ele, é o que falta
    e = json.loads(gros(amb, "status", "json")[1])
    assert any("não está no grupo gros-agent" in a for a in e["avisos"]), e["avisos"]
    r = subprocess.run([sys.executable, str(GROS), "doctor"], capture_output=True, text=True, env=amb["env"], timeout=60)
    assert "sudo do agente" in r.stdout and "gros agent level 3" in r.stdout, r.stdout + r.stderr
    (amb["etc"] / "agent.level").write_text("1\n")
    assert not any("gros-agent" in a for a in json.loads(gros(amb, "status", "json")[1])["avisos"])


def test_grupo_sem_intermediario_e_grupo_ainda_sem_login(amb, monkeypatch):
    sys.path.insert(0, str(AGENTE))
    import nivel
    monkeypatch.setattr(nivel.ganchos, "ETC", str(amb["etc"]))
    monkeypatch.setattr(nivel, "no_grupo", lambda uid: (True, False))
    assert nivel.situacao(1000)[0] == "aviso" and "sem o intermediário" in nivel.situacao(1000)[1]
    (amb["etc"] / "sudo-intermediario").touch()
    assert nivel.situacao(1000)[0] == "aviso" and "próximo login" in nivel.situacao(1000)[1]
    monkeypatch.setattr(nivel, "no_grupo", lambda uid: (True, True))
    assert nivel.situacao(1000) is None


def test_parar_ajudante_direto(amb):
    r = subprocess.run([str(AGENTE / "parar")], capture_output=True, text=True, env=amb["env"])
    assert r.returncode == 0 and (amb["etc"] / "agent.disabled").exists()
    r = subprocess.run([str(AGENTE / "retomar")], capture_output=True, text=True, env=amb["env"])
    assert r.returncode == 0 and not (amb["etc"] / "agent.disabled").exists()


def test_start_so_num_terminal(amb):
    (amb["etc"] / "agent.disabled").touch()
    cod, _, err = gros(amb, "start")
    assert cod == 1 and "terminal de verdade" in err
    assert (amb["etc"] / "agent.disabled").exists()


def test_parada_limpa_o_failed_so_do_que_ela_derrubou(amb):
    """Rotina é Type=oneshot: derrubada no meio fica "failed" e sujava o doctor. A que falhou de verdade antes fica."""
    falso(amb["bin"] / "systemctl", f'''echo "systemctl $*" >> "{amb["log"]}"
case "$*" in *list-units*) echo "gros-agent-higiene-ros.service loaded activating start GROS" ;; esac''')
    assert gros(amb, "stop")[0] == 0
    linhas = [l for l in amb["log"].read_text().splitlines() if l.startswith("systemctl --user")]
    assert linhas[-1] == "systemctl --user reset-failed gros-agent-higiene-ros.service"
    assert linhas.index("systemctl --user stop gros-agent-*.timer gros-agent-*.path gros-remote.path") < len(linhas) - 2


def root_de_mentira(amb, script, corpo):
    """O ajudante do lado do root com systemctl e id falsos, sem as linhas que mexem no /etc de verdade."""
    texto = (AGENTE / script).read_text(encoding="utf-8")
    trecho = texto[texto.rindex('if [ "$(id -u)" = 0 ] && command -v systemctl'):texto.index("logger -t")]
    falso(amb["bin"] / "id", "echo 0")
    falso(amb["bin"] / "systemctl", f'echo "systemctl $*" >> "{amb["log"]}"\n{corpo}')
    r = subprocess.run(["sh", "-c", trecho.replace("[ -d /run/systemd/system ]", "true")], capture_output=True, text=True, env=amb["env"])
    assert r.returncode == 0, r.stderr
    return amb["log"].read_text().splitlines()


def test_parar_do_root_limpa_o_failed_e_poupa_a_atualizacao(amb):
    linhas = root_de_mentira(amb, "parar", '''case "$*" in *list-units*)
printf "gros-agent-saude-diaria.service loaded activating start x\\ngros-agent-atualizacao-semanal.service loaded activating start x\\ngros-agent-diagnostico@gros-x.service.service loaded activating start x\\n" ;; esac''')
    alvos = "gros-agent-saude-diaria.service gros-agent-diagnostico@gros-x.service.service"
    assert linhas[0] == "systemctl stop gros-agent-*.timer"
    assert linhas[-2:] == [f"systemctl stop {alvos}", f"systemctl reset-failed {alvos}"]


def test_retomar_religa_tudo_que_nao_esta_mascarado(amb):
    """A unidade ligada por link do pacote em /usr/lib não aparece como "enabled": antes, o `gros agent start` não
    religava nenhuma rotina."""
    corpo = '''case "$*" in *list-unit-files*)
printf "gros-agent-saude-diaria.timer disabled enabled\\ngros-agent-atualizacao-semanal.timer masked enabled\\ngros-agent-revisao-da-distro.timer enabled enabled\\n" ;; esac'''
    linhas = root_de_mentira(amb, "retomar", corpo)
    assert [l for l in linhas if " start " in l] == ["systemctl start gros-agent-saude-diaria.timer",
                                                     "systemctl start gros-agent-revisao-da-distro.timer"]


def test_start_religa_as_do_usuario(amb):
    falso(amb["bin"] / "systemctl", f'''echo "systemctl $*" >> "{amb["log"]}"
case "$*" in *list-unit-files*) printf "gros-agent-higiene-ros.timer disabled enabled\\ngros-agent-tendencia-bench.timer masked-runtime enabled\\ngros-agent-mensageiro.path static -\\n" ;; esac''')
    (amb["etc"] / "agent.disabled").touch()
    mestre, escravo = os.openpty()
    try:
        r = subprocess.run([sys.executable, str(GROS), "agent", "start"], stdin=escravo, capture_output=True, text=True,
                           env=amb["env"], timeout=60)
    finally:
        os.close(mestre)
        os.close(escravo)
    assert r.returncode == 0, r.stderr
    assert "systemctl --user start gros-agent-higiene-ros.timer gros-agent-mensageiro.path" in amb["log"].read_text().splitlines()


# ======================================================================== perfil do plano

def test_plan_mostra_e_subir_para_max_exige_terminal(amb):
    cod, out, _ = gros(amb, "plan")
    assert cod == 0 and "perfil: pro" in out and "max_turns = 15" in out
    cod, _, err = gros(amb, "plan", "max")
    assert cod == 1 and "terminal de verdade" in err
    assert "perfil = pro" in (amb["etc"] / "agent.conf").read_text()
    assert gros(amb, "plan", "ultra")[0] == 2


def test_plan_descer_para_pro_sem_terminal(amb):
    conf = amb["etc"] / "agent.conf"
    conf.write_text(conf.read_text().replace("perfil = pro", "perfil = max", 1))
    cod, out, err = gros(amb, "plan", "pro")
    assert cod == 0, err
    assert "perfil = pro" in conf.read_text() and "[max]" in conf.read_text()
    log = amb["log"].read_text()
    assert "sudo " in log and "sudo -k" not in log   # descer não pede senha (a pasta pode ter "-k" no nome)


def test_definir_plano_preserva_o_resto():
    sys.path.insert(0, str(AGENTE))
    import importlib.util
    spec = importlib.util.spec_from_loader("definir_plano", loader=None)
    m = importlib.util.module_from_spec(spec)
    m.__file__ = str(AGENTE / "definir-plano")
    exec((AGENTE / "definir-plano").read_text(encoding="utf-8"), m.__dict__)
    base = "# topo\n[plano]\nperfil = pro   # comentário\n\n[pro]\nperfil = nao-mexe\n"
    novo = m.trocar(base, "max")
    assert novo == "# topo\n[plano]\nperfil = max   # comentário\n\n[pro]\nperfil = nao-mexe\n"
    assert m.trocar("[outra]\nx = 1\n", "max").endswith("[plano]\nperfil = max\n")
    assert m.trocar("[plano]\n[pro]\n", "pro") == "[plano]\nperfil = pro\n[pro]\n"
    assert m.trocar("[plano]\nx = 1", "max") == "[plano]\nx = 1\nperfil = max\n"


# ======================================================================== rotinas na mão e estado

def test_run_valida_nome_e_respeita_emergencia(amb):
    assert gros(amb, "run", "nao-existe")[0] == 2
    (amb["etc"] / "agent.disabled").touch()
    cod, _, err = gros(amb, "run", "higiene-ros")
    assert cod == 1 and "parada de emergência" in err


def test_run_rotina_de_usuario(amb):
    extra = {"GROS_ROTINAS_DIR": str(amb["tmp"] / "rel"), "GROS_GROS_CMD": falso(amb["bin"] / "gros-f", "exit 3"),
             "GROS_POWER_SUPPLY": str(amb["tmp"])}
    cod, out, err = gros(amb, "run", "higiene-ros", extra=extra)
    assert cod == 0, err
    assert any(r.get("rotina") == "higiene-ros" for r in registros(amb))


def test_status_json_para_o_widget(amb):
    est = amb["tmp"] / "estado"
    est.mkdir()
    linhas = [
        {"id": "a1", "ts": "2099-01-01T03:00:00-03:00", "tipo": "pendencia", "origem": "portao", "resumo": "liberar grub"},
        {"id": "a2", "ts": "2099-01-01T03:01:00-03:00", "tipo": "mudanca", "ferramenta": "Bash", "resumo": "apt install htop",
         "classe": "sistema", "resultado": "ok"},
        {"id": "a3", "ts": "2099-01-01T03:02:00-03:00", "tipo": "rotina", "rotina": "saude-diaria", "nivel": "ok",
         "resumo": "tudo certo"},
    ]
    (est / "mudancas.jsonl").write_text("".join(json.dumps(x) + "\n" for x in linhas))
    cod, out, err = gros(amb, "status", "json")
    assert cod == 0, err
    e = json.loads(out)
    assert e["nivel"] == 3 and e["parado"] is False and e["plano"] == "pro"
    assert [p["resumo"] for p in e["pendencias"]] == ["liberar grub"]
    assert e["ultimas_acoes"][0]["id"] == "ag-a2"
    assert e["rotinas"]["saude-diaria"]["nivel"] == "ok"
    cod, out, _ = gros(amb, "status")
    assert "nível 3" in out and "liberar grub" in out and "perfil do plano: pro" in out


def test_status_e_widget_avisam_quando_o_registro_recusou_linhas(amb):
    """'erro taxa' ou 'erro cheio' mandam as linhas para a reserva, que o agente consegue alterar: o dono precisa ver."""
    assert json.loads(gros(amb, "status", "json")[1])["avisos"] == []
    reg = amb["tmp"] / "registro"
    reg.mkdir()
    marca = {"linhas": 37, "desde": "2099-01-01T03:00:00-03:00", "ultima": "2099-01-01T03:02:00-03:00", "motivo": "taxa"}
    (reg / f".{os.getuid()}.recusa").write_text(json.dumps(marca))
    avisos = json.loads(gros(amb, "status", "json")[1])["avisos"]
    assert len(avisos) == 1 and "recusou 37 linha(s)" in avisos[0] and "limite por hora" in avisos[0]
    assert "ATENÇÃO: o registro do agente recusou 37" in gros(amb, "status")[1]
    # linha recente só na reserva, com o registro do root funcionando
    (reg / f".{os.getuid()}.recusa").write_text(json.dumps(dict(marca, ultima="2020-01-01T00:00:00-03:00")))   # velha: some
    (reg / f"{os.getuid()}.jsonl").write_text("")
    (amb["tmp"] / "estado").mkdir(exist_ok=True)
    (amb["tmp"] / "estado" / "mudancas.jsonl").write_text(json.dumps(
        {"id": "r1", "ts": "2099-01-01T03:00:00-03:00", "tipo": "mudanca", "resumo": "x"}) + "\n")
    avisos = json.loads(gros(amb, "status", "json")[1])["avisos"]
    assert len(avisos) == 1 and "só na reserva" in avisos[0]
    qml = (RAIZ / "packages/gros-agent/raiz/usr/share/plasma/plasmoids/org.gros.agente/contents/ui/main.qml").read_text(encoding="utf-8")
    assert "raiz.estado.avisos" in qml and "nPendencias + nAvisos" in qml


# ======================================================================== protótipo: intermediário do sudo

def portao_sudo(amb, *cmd, nivel=3, extra=None):
    (amb["etc"] / "agent.level").write_text(f"{nivel}\n")
    snaps = amb["tmp"] / "snaps.log"
    env = dict(amb["env"], GROS_SUDO_PORTAO_SECO="1", GROS_FICHAS=str(amb["tmp"] / "fichas"),
               GROS_ESTADO=str(amb["tmp"] / "run"),
               GROS_SNAPSHOT_CMD=falso(amb["bin"] / "snap", f'echo "$@" >> "{snaps}"; echo 5'))
    env.update(extra or {})
    r = subprocess.run([sys.executable, str(AGENTE / "sudo-portao"), *cmd], capture_output=True, text=True, env=env,
                       timeout=30)
    assert r.returncode == 0, r.stderr
    return r.stdout.split()[0], r.stdout


def test_sudo_portao_reclassifica_como_root(amb):
    assert portao_sudo(amb, "--", "apt-get", "install", "-y", "htop")[0] == "EXECUTA"
    assert (amb["tmp"] / "snaps.log").exists()                                  # sistema: snapshot antes
    assert portao_sudo(amb, "ls", "/root")[0] == "EXECUTA"
    assert portao_sudo(amb, "rm", "-rf", "/")[0] == "NEGA"
    assert portao_sudo(amb, "dd", "if=/dev/zero", "of=/dev/sda")[0] == "NEGA"
    assert portao_sudo(amb, "/usr/lib/gros/agent/definir-nivel", "3")[0] == "NEGA"   # não sobe o próprio nível
    assert portao_sudo(amb, "-i")[0] == "NEGA"
    assert portao_sudo(amb, "-u", "outro", "ls")[0] == "NEGA"
    assert portao_sudo(amb, "-u", "root", "-n", "ls")[0] == "EXECUTA"


def test_sudo_portao_niveis_e_emergencia(amb):
    assert portao_sudo(amb, "systemctl", "reboot", nivel=3)[0] == "EXECUTA"
    assert portao_sudo(amb, "systemctl", "reboot", nivel=2)[0] == "NEGA"           # sensível: sem ninguém para perguntar
    assert portao_sudo(amb, "apt-get", "install", "htop", nivel=1)[0] == "NEGA"
    (amb["etc"] / "agent.disabled").touch()
    assert portao_sudo(amb, "ls")[0] == "NEGA"


def test_sudo_portao_sem_snapshot_nega_e_ficha_libera_uma_vez(amb):
    d, out = portao_sudo(amb, "apt-get", "install", "htop", extra={"GROS_SNAPSHOT_CMD": "/bin/false"})
    assert d == "NEGA" and "snapshot" in out
    fichas = amb["tmp"] / "fichas"
    subprocess.run([sys.executable, str(AGENTE / "ficha.py"), "criar", "Bash", "sudo grub-install /dev/sda"],
                   env=dict(amb["env"], GROS_FICHAS=str(fichas)), check=True, capture_output=True)
    assert portao_sudo(amb, "grub-install", "/dev/sda")[0] == "EXECUTA"
    assert portao_sudo(amb, "grub-install", "/dev/sda")[0] == "NEGA"


def test_atalho_sudo_chama_o_intermediario():
    texto = (AGENTE / "bin" / "sudo").read_text()
    assert 'exec /usr/bin/sudo -n /usr/lib/gros/agent/sudo-portao "$@"' in texto


def test_definir_nivel_com_intermediario(tmp_path):
    if os.geteuid() != 0:
        pytest.skip("precisa de root")
    env = dict(os.environ, SUDO_UID="", GROS_ETC=str(tmp_path / "gros"), GROS_ETC_CLAUDE=str(tmp_path / "claude"),
               GROS_SUDOERS_D=str(tmp_path / "sudoers.d"),
               GROS_NIVEIS=str(RAIZ / "packages/gros-agent/raiz/usr/share/gros/agent/niveis"))
    (tmp_path / "sudoers.d").mkdir()
    (tmp_path / "gros").mkdir()
    script = str(AGENTE / "definir-nivel")
    subprocess.run([script, "3"], env=env, check=True, capture_output=True)
    assert "NOPASSWD: ALL" in (tmp_path / "sudoers.d" / "gros-agent").read_text()      # padrão: igual a antes
    (tmp_path / "gros" / "sudo-intermediario").touch()
    subprocess.run([script, "2"], env=env, check=True, capture_output=True)
    regra = (tmp_path / "sudoers.d" / "gros-agent").read_text()
    assert "NOPASSWD: /usr/lib/gros/agent/sudo-portao" in regra and "ALL=(ALL) NOPASSWD: ALL" not in regra
