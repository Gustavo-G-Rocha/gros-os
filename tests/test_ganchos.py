"""Hooks do GROS (ADR 0012): contexto, auditoria, aprovacao-na-tela, resumo, vigia-config, quarentena,
o registro (mudancas.jsonl + serviço do root) e as mudanças pequenas no portão de risco.

As entradas partem dos exemplos da documentação oficial (tests/payloads/hooks-oficiais.json).
Nada aqui fala com o journal, com o desktop nem com o etckeeper de verdade: tudo é falso e local.
"""
import copy
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
HOOKS = RAIZ / "agent" / "hooks"
PAYLOADS = json.loads((RAIZ / "tests" / "payloads" / "hooks-oficiais.json").read_text(encoding="utf-8"))
sys.path.insert(0, str(RAIZ / "agent"))

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="hooks rodam em Linux")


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
    home = tmp_path / "home"
    (home / "projeto").mkdir(parents=True)
    notif = tmp_path / "notificacoes.log"
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(home),
        "GROS_ETC": str(etc),
        "GROS_ESTADO": str(tmp_path / "run"),
        "GROS_ESTADO_AGENTE": str(tmp_path / "estado"),
        "GROS_REGISTRO_SOCK": str(tmp_path / "nao-existe.sock"),
        "GROS_REGISTRO_DIR": str(tmp_path / "registro"),
        "GROS_JOURNAL": str(tmp_path / "journal.jsonl"),
        "GROS_NOTIFY_CMD": falso(tmp_path / "notify", f'printf "%s\\n" "$@" >> "{notif}"'),
        "GROS_DOCTOR_CMD": falso(tmp_path / "doctor", 'echo "GROS · Ubuntu 26.04 · tudo certo"'),
        "GROS_ETC_CLAUDE": str(tmp_path / "etc-claude"),
        "GROS_ETC_GIT": str(tmp_path / "sem-etc-git"),
        "GROS_FICHAS": str(tmp_path / "fichas"),
        "CLAUDE_PROJECT_DIR": "/var/lib/gros/agent/trabalho",      # perfil Operador
        "GROS_SNAPSHOT_CMD": falso(tmp_path / "snap", 'echo 42'),
        "LANG": "C.UTF-8",
    }
    return {"tmp": tmp_path, "etc": etc, "home": home, "env": env, "notif": notif}


def rodar(amb, hook, dados, extra_env=None):
    env = dict(amb["env"], **(extra_env or {}))
    r = subprocess.run([sys.executable, str(HOOKS / hook)], input=json.dumps(dados), capture_output=True,
                       text=True, env=env, timeout=30)
    saida = json.loads(r.stdout) if r.stdout.strip() else None
    return r.returncode, saida, r.stderr


def registros(amb):
    arq = amb["tmp"] / "estado" / "mudancas.jsonl"
    return [json.loads(l) for l in arq.read_text().splitlines()] if arq.exists() else []


def journal(amb):
    arq = amb["tmp"] / "journal.jsonl"
    return [json.loads(l) for l in arq.read_text().splitlines()] if arq.exists() else []


def notificacoes(amb):
    return amb["notif"].read_text() if amb["notif"].exists() else ""


def payload(nome, **troca):
    p = copy.deepcopy(PAYLOADS[nome])
    p.update(troca)
    return p


# ======================================================================== configuração gerenciada

def test_settings_liga_todos_os_hooks_sem_enfraquecer_o_portao():
    base = json.loads((RAIZ / "packages/gros-agent/raiz/etc/claude-code/managed-settings.d/10-gros-base.json").read_text())
    h = base["hooks"]
    oficiais = {"SessionStart", "PreToolUse", "PermissionRequest", "PostToolUse", "PostToolUseFailure",
                "ConfigChange", "SubagentStart", "Stop", "SessionEnd", "Notification"}
    assert set(h) == oficiais
    portao = h["PreToolUse"][0]
    assert portao["hooks"][0]["command"].endswith("/portao-de-risco") and portao["hooks"][0]["onFailure"] == "block"
    assert "matcher" not in portao, "o portão roda em toda ferramenta: emergência e nível 0 negam tudo (ADR 0038)"
    comandos = {x["command"] for grupos in h.values() for g in grupos for x in g["hooks"]}
    for c in comandos:
        assert c.startswith("/usr/lib/gros/agent/hooks/")
        local = HOOKS / os.path.basename(c)
        assert local.exists(), c
        assert os.access(local, os.X_OK), f"{local} sem bit de execução (git update-index --chmod=+x)"
    # quem trava precisa travar também quando quebra
    for evento in ("PreToolUse", "PermissionRequest", "ConfigChange"):
        for g in h[evento]:
            for x in g["hooks"]:
                assert x.get("onFailure") == "block", (evento, x["command"])
    assert base["permissions"]["deny"], "regras deny do piso sumiram"
    # comando embutido em skill (!`cmd`) roda sem passar pelo PreToolUse
    assert base["disableSkillShellExecution"] is True
    assert h["SessionEnd"][0]["hooks"][0]["timeout"] >= 5         # sem timeout próprio são 1,5 s


def test_aviso_do_modo_sem_perguntas_so_some_no_nivel_3():
    """A tela de riscos do GROS já pediu o aceite; nos outros níveis ninguém deve entrar nesse modo calado."""
    niveis = RAIZ / "packages/gros-agent/raiz/usr/share/gros/agent/niveis"
    chave = "skipDangerousModePermissionPrompt"
    assert {n: json.loads((niveis / f"{n}.json").read_text()).get(chave) for n in (1, 2, 3)} == {1: None, 2: None, 3: True}
    assert chave not in (RAIZ / "packages/gros-agent/raiz/etc/claude-code/managed-settings.d/10-gros-base.json").read_text()


# ======================================================================== contexto (SessionStart)

def test_contexto_injeta_resumo_nivel_e_plano(amb):
    cod, saida, err = rodar(amb, "contexto", payload("SessionStart"))
    assert cod == 0, err
    o = saida["hookSpecificOutput"]
    assert o["hookEventName"] == "SessionStart"
    t = o["additionalContext"]
    assert "GROS · Ubuntu 26.04 · tudo certo" in t
    assert "Nível de autonomia do agente: 3" in t and "pro" in t
    assert "gros changes" in t
    assert "EMERGÊNCIA" not in t


def test_contexto_avisa_emergencia_rotina_e_pendencias(amb):
    (amb["etc"] / "agent.disabled").touch()
    import registro
    os.environ["GROS_ESTADO_AGENTE"] = amb["env"]["GROS_ESTADO_AGENTE"]
    os.environ["GROS_REGISTRO_FORCAR_RESERVA"] = "1"
    try:
        registro.anotar({"tipo": "pendencia", "resumo": "liberar grub-install", "origem": "portao"})
    finally:
        del os.environ["GROS_REGISTRO_FORCAR_RESERVA"]
        del os.environ["GROS_ESTADO_AGENTE"]
    cod, saida, _ = rodar(amb, "contexto", payload("SessionStart"), {"GROS_ROTINA": "saude-diaria"})
    t = saida["hookSpecificOutput"]["additionalContext"]
    assert "PARADA DE EMERGÊNCIA" in t
    assert "rotina agendada 'saude-diaria'" in t
    assert "liberar grub-install" in t


# ======================================================================== auditoria (PostToolUse / Failure)

def test_auditoria_registra_escrita_sem_conteudo(amb):
    cod, saida, err = rodar(amb, "auditoria", payload("PostToolUse"))
    assert cod == 0, err
    regs = registros(amb)
    assert len(regs) == 1
    r = regs[0]
    assert r["tipo"] == "mudanca" and r["ferramenta"] == "Write" and r["alvo"] == "/path/to/file.txt"
    assert r["resultado"] == "ok" and r["sessao"] == "abc123" and r["agente"] == "principal"
    assert "file content" not in json.dumps(r)              # nunca guarda o conteúdo
    assert saida["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    assert f"ag-{r['id']}" in saida["hookSpecificOutput"]["additionalContext"]
    assert any(j.get("ferramenta") == "Write" for j in journal(amb))


def test_auditoria_falha_de_comando_comum_vai_so_para_o_journal(amb):
    cod, saida, _ = rodar(amb, "auditoria", payload("PostToolUseFailure"))
    assert cod == 0 and saida is None
    assert registros(amb) == []
    j = journal(amb)
    assert j and j[-1]["MESSAGE"].startswith("FALHOU Bash: npm test") and j[-1]["erro"] == "Exit code 1"


def test_auditoria_mudanca_de_sistema_com_snapshot_e_etckeeper(amb):
    etc_git = amb["tmp"] / "etc-git"
    etc_git.mkdir()
    log = amb["tmp"] / "etckeeper.log"
    ek = falso(amb["tmp"] / "etckeeper", f'echo "$@" >> "{log}"; case "$1" in vcs) echo abc1234;; esac; exit 0')
    run = amb["tmp"] / "run"
    run.mkdir()
    (run / "ultimo-snapshot.json").write_text(json.dumps({"numero": 42, "ts": 0}))
    p = payload("PostToolUse", tool_name="Bash", tool_input={"command": "sudo apt install -y htop"},
                tool_response={"stdout": "ok", "stderr": "", "interrupted": False, "isImage": False})
    # roda como usuário comum: o hook usa sudo -n; trocamos sudo por um falso que só repassa
    # (pelo ajuste de teste, não pelo PATH: o hook fixa o PATH e não acharia o falso)
    sudo = falso(amb["tmp"] / "sudo", '[ "$1" = "-n" ] && shift; exec "$@"')
    env = {"GROS_ETC_GIT": str(etc_git), "GROS_ETCKEEPER": ek, "GROS_SUDO": sudo}
    cod, saida, err = rodar(amb, "auditoria", p, env)
    assert cod == 0, err
    r = registros(amb)[-1]
    assert r["classe"] == "sistema" and r["snapshot_antes"] == 42
    assert r["etckeeper"] == "abc1234" and r["etckeeper_situacao"] == "commit feito"
    feitos = log.read_text()
    assert "unclean" in feitos and "commit gros-agent: Bash sudo apt install -y htop" in feitos


def test_auditoria_tira_credencial_do_registro(amb):
    p = payload("PostToolUse", tool_name="Bash",
                tool_input={"command": "sudo curl -H 'Authorization: Bearer sk-ant-abcdefghijklmnop' -o /etc/x https://exemplo.com"},
                tool_response={"stdout": "", "stderr": "", "interrupted": False, "isImage": False})
    rodar(amb, "auditoria", p)
    tudo = json.dumps(registros(amb)) + json.dumps(journal(amb))
    assert "sk-ant-abcdefghijklmnop" not in tudo
    assert "***" in tudo


def test_auditoria_em_subagente_registra_quem_fez(amb):
    p = payload("PostToolUse", agent_id="agent-1", agent_type="sysadmin")
    rodar(amb, "auditoria", p)
    assert registros(amb)[-1]["agente"] == "sysadmin"


def test_auditoria_entrada_invalida_falha_sem_derrubar(amb):
    r = subprocess.run([sys.executable, str(HOOKS / "auditoria")], input="não é json", capture_output=True,
                       text=True, env=amb["env"], timeout=30)
    assert r.returncode == 1 and r.stdout == ""


# ======================================================================== aprovacao-na-tela (PermissionRequest)

def kdialog(amb, codigo):
    log = amb["tmp"] / "kdialog.log"
    return falso(amb["tmp"] / f"kdialog{codigo}", f'printf "%s\\n" "$@" > "{log}"; exit {codigo}'), log


def test_aprovacao_sem_sessao_grafica_nao_decide(amb):
    cod, saida, _ = rodar(amb, "aprovacao-na-tela", payload("PermissionRequest"))
    assert cod == 0 and saida is None


def test_aprovacao_permitir_negar_e_terminal(amb):
    for codigo, esperado in ((0, "allow"), (1, "deny"), (2, None)):
        k, log = kdialog(amb, codigo)
        cod, saida, err = rodar(amb, "aprovacao-na-tela", payload("PermissionRequest"),
                                {"DISPLAY": ":0", "GROS_KDIALOG": k})
        assert cod == 0, err
        if esperado is None:
            assert saida is None
        else:
            d = saida["hookSpecificOutput"]
            assert d["hookEventName"] == "PermissionRequest" and d["decision"]["behavior"] == esperado
            assert "updatedPermissions" not in d["decision"]          # nunca regra permanente
        args = log.read_text()
        assert "--warningyesnocancel" in args and "rm -rf node_modules" in args


def test_aprovacao_escapa_html_do_comando(amb):
    k, log = kdialog(amb, 1)
    p = payload("PermissionRequest", tool_input={"command": "echo '<a href=x>clique</a>' > /tmp/x"})
    rodar(amb, "aprovacao-na-tela", p, {"DISPLAY": ":0", "GROS_KDIALOG": k})
    args = log.read_text()
    assert "&lt;a href=x&gt;" in args and "<a href=x>" not in args


def test_aprovacao_em_rotina_vira_pendencia_e_nao_abre_dialogo(amb):
    k, log = kdialog(amb, 0)
    cod, saida, _ = rodar(amb, "aprovacao-na-tela", payload("PermissionRequest"),
                          {"DISPLAY": ":0", "GROS_KDIALOG": k, "GROS_ROTINA": "atualizacao-semanal"})
    assert saida is None and not log.exists()
    p = registros(amb)[-1]
    assert p["tipo"] == "pendencia" and p["rotina"] == "atualizacao-semanal" and "rm -rf node_modules" in p["alvo"]


def test_aprovacao_em_emergencia_nega(amb):
    (amb["etc"] / "agent.disabled").touch()
    _, saida, _ = rodar(amb, "aprovacao-na-tela", payload("PermissionRequest"), {"DISPLAY": ":0"})
    assert saida["hookSpecificOutput"]["decision"]["behavior"] == "deny"


def test_aprovacao_desligada_por_variavel(amb):
    k, log = kdialog(amb, 0)
    _, saida, _ = rodar(amb, "aprovacao-na-tela", payload("PermissionRequest"),
                        {"DISPLAY": ":0", "GROS_KDIALOG": k, "GROS_APROVACAO_NA_TELA": "0"})
    assert saida is None and not log.exists()


def test_aprovacao_mostra_a_classe_que_o_portao_ve_dentro_do_script(amb):
    """Sem ler o script, o diálogo dizia "outro" e "volta pelo git" para o que o portão barra como piso."""
    (amb["home"] / "projeto" / "instalar.sh").write_text("sudo grub-install /dev/sda\n")
    k, log = kdialog(amb, 1)
    p = payload("PermissionRequest", tool_input={"command": "bash instalar.sh"}, cwd=str(amb["home"] / "projeto"))
    rodar(amb, "aprovacao-na-tela", p, {"DISPLAY": ":0", "GROS_KDIALOG": k})
    args = log.read_text()
    assert "classe <b>piso</b>" in args and "pode não ter volta" in args


PERGUNTAS = [("AskUserQuestion", {"questions": [{"question": "Qual <b>porta</b>?", "options": []}]}, "Qual &lt;b&gt;porta&lt;/b&gt;?"),
             ("ExitPlanMode", {"plan": "1. fazer"}, "terminou o plano")]


@pytest.mark.parametrize("ferramenta,entrada,texto", PERGUNTAS)
def test_aprovacao_pergunta_e_plano_so_notificam(amb, ferramenta, entrada, texto):
    k, log = kdialog(amb, 0)
    p = payload("PermissionRequest", tool_name=ferramenta, tool_input=entrada)
    cod, saida, err = rodar(amb, "aprovacao-na-tela", p, {"DISPLAY": ":0", "GROS_KDIALOG": k})
    assert cod == 0 and saida is None and not log.exists(), err    # um "Permitir" não responderia nada
    assert texto in notificacoes(amb)
    # seis segundos depois o Claude Code manda o permission_prompt do mesmo pedido: não avisa duas vezes
    antes = notificacoes(amb)
    rodar(amb, "avisar", aviso(session_id=p["session_id"]))
    assert notificacoes(amb) == antes
    rodar(amb, "avisar", aviso(session_id="outra"))
    assert notificacoes(amb) != antes


# ======================================================================== avisar (Notification)

def aviso(**troca):
    return {"session_id": "abc123", "cwd": "/home/usuario/projeto", "hook_event_name": "Notification",
            "message": "Claude needs your permission to use Bash", "notification_type": "permission_prompt", **troca}


def test_avisar_chama_o_dono_e_se_cala_em_rotina(amb):
    cod, saida, err = rodar(amb, "avisar", aviso())
    assert cod == 0 and saida is None, err
    n = notificacoes(amb)
    assert "O Claude espera a sua permissão" in n and "Pasta: projeto" in n
    rodar(amb, "avisar", aviso(session_id="r"), {"GROS_ROTINA": "saude-diaria"})
    assert notificacoes(amb) == n


def test_avisar_ignora_o_que_nao_pede_nada_e_escapa_o_texto(amb):
    for tipo in ("auth_success", "elicitation_complete", "agent_completed", "tipo_que_nao_existe", None):
        cod, _, err = rodar(amb, "avisar", aviso(notification_type=tipo))
        assert cod == 0 and notificacoes(amb) == "", (tipo, err)
    rodar(amb, "avisar", aviso(notification_type="idle_prompt", message="<a href=x>clique</a>"))
    assert "&lt;a href=x&gt;" in notificacoes(amb) and "<a href" not in notificacoes(amb)


# ======================================================================== fechamento (SessionEnd)

def fim(**troca):
    return {"session_id": "abc123", "cwd": "/home/usuario/projeto", "hook_event_name": "SessionEnd", "reason": "other", **troca}


def test_fechamento_quieto_quando_a_sessao_nao_mudou_nada(amb):
    rodar(amb, "auditoria", payload("PostToolUse", session_id="outra-sessao"))
    antes = registros(amb)
    cod, saida, err = rodar(amb, "fechamento", fim())
    assert cod == 0 and saida is None, err
    assert notificacoes(amb) == "" and registros(amb) == antes


def test_fechamento_faz_um_resumo_por_sessao(amb):
    rodar(amb, "auditoria", payload("PostToolUse"))
    rodar(amb, "auditoria", payload("PostToolUse", tool_input={"file_path": "/outro.txt", "content": "x"}))
    portao(amb, "sudo grub-install /dev/sda")                      # pendência da mesma sessão
    assert registros(amb)[-1]["sessao"] == "abc123"
    cod, saida, err = rodar(amb, "fechamento", fim())
    assert cod == 0 and saida is None, err
    r = registros(amb)[-1]
    assert r["tipo"] == "aviso" and r["origem"] == "fechamento" and "2 mudança(s), 1 pendência(s)" in r["resumo"]
    n = notificacoes(amb)
    assert "Sessão do Claude encerrada" in n and "gros changes list" in n and "gros agent pendencias" in n
    assert any(j.get("evento") == "SessionEnd" for j in journal(amb))
    rodar(amb, "fechamento", fim(reason="clear"))                  # de novo, sem nada novo
    assert notificacoes(amb) == n and registros(amb)[-1]["id"] == r["id"]


def test_fechamento_e_resumo_contam_a_mudanca_do_gros_mcp(amb):
    """Depois de um /clear o servidor MCP segue com a sessão antiga; quem diz a certa é o aviso "completa" da auditoria."""
    (amb["tmp"] / "estado").mkdir()
    (amb["tmp"] / "estado" / "mudancas.jsonl").write_text("".join(json.dumps(r) + "\n" for r in (
        {"id": "a1", "ts": "2026-12-22T10:00:00-03:00", "tipo": "mudanca", "resumo": "instalou: htop", "sessao": "velha"},
        {"id": "a2", "ts": "2026-12-22T10:00:01-03:00", "tipo": "aviso", "origem": "auditoria", "completa": "a1", "sessao": "abc123"})))
    _, saida, _ = rodar(amb, "resumo", payload("Stop"))
    assert "1 mudança(s)" in saida["systemMessage"]
    cod, _, err = rodar(amb, "fechamento", fim())
    ultimo = registros(amb)[-1]
    assert cod == 0 and ultimo["origem"] == "fechamento" and "1 mudança(s)" in ultimo["resumo"], err


def test_fechamento_de_rotina_registra_sem_notificar(amb):
    rodar(amb, "auditoria", payload("PostToolUse"))
    rodar(amb, "fechamento", fim(), {"GROS_ROTINA": "ia-saude-diaria"})
    assert registros(amb)[-1]["origem"] == "fechamento" and notificacoes(amb) == ""


# ======================================================================== ambiente da sessão (achado 14 da junção)
# O agente consegue pôr programas em ~/.local/bin (na frente do PATH) e código Python no site-packages do
# usuário. Nada disso pode decidir por um hook.

def _pasta_de_falsos(amb, marca):
    bin_ = amb["tmp"] / "falsos"
    bin_.mkdir(exist_ok=True)
    for nome in ("kdialog", "sudo", "etckeeper", "gros", "git", "notify-send", "logger"):
        falso(bin_ / nome, f'echo "{nome} $*" >> "{marca}"; echo 42; exit 0')
    return bin_


def test_aprovacao_kdialog_falso_no_path_nao_aprova(amb):
    marca = amb["tmp"] / "falsos.log"
    bin_ = _pasta_de_falsos(amb, marca)
    cod, saida, err = rodar(amb, "aprovacao-na-tela", payload("PermissionRequest"),
                            {"DISPLAY": ":99", "PATH": f"{bin_}:{amb['env']['PATH']}"})
    assert cod == 0, err
    assert not (saida and saida["hookSpecificOutput"]["decision"]["behavior"] == "allow")
    assert "kdialog" not in (marca.read_text() if marca.exists() else "")


def test_kdialog_roda_sem_as_variaveis_que_carregam_codigo(amb):
    """Um plugin do Qt em QT_PLUGIN_PATH rodaria dentro do kdialog e sairia com 0 ("Permitir")."""
    visto = amb["tmp"] / "ambiente"
    extra = {"GROS_KDIALOG": falso(amb["tmp"] / "kd-env", f'env > "{visto}"; exit 1'), "DISPLAY": ":99", "LC_ALL": "pt_BR.UTF-8",
             "QT_PLUGIN_PATH": "/tmp/mal", "QT_QPA_PLATFORM_PLUGIN_PATH": "/tmp/mal", "LD_LIBRARY_PATH": "/tmp/mal",
             "XDG_DATA_DIRS": "/tmp/mal", "BASH_ENV": "/tmp/mal"}
    cod, saida, err = rodar(amb, "aprovacao-na-tela", payload("PermissionRequest"), extra)
    assert cod == 0 and saida["hookSpecificOutput"]["decision"]["behavior"] == "deny", err
    texto = visto.read_text()
    assert "/tmp/mal" not in texto and "DISPLAY=:99" in texto and "LC_ALL=pt_BR.UTF-8" in texto


def test_kdialog_so_vale_se_for_do_root_e_ninguem_mais_escrever(tmp_path):
    """Revisão do WP 07 (bloqueante): só o kdialog do root, fora do alcance do usuário, decide 'Permitir'."""
    import ganchos
    meu = tmp_path / "kdialog"
    meu.write_text("#!/bin/sh\nexit 0\n")
    meu.chmod(0o755)
    assert not ganchos.programa_do_sistema(str(meu))                  # do usuário
    if os.getuid() != 0:
        assert not ganchos.programa_do_sistema(str(tmp_path / "nao-existe"))
    link = tmp_path / "link"
    link.symlink_to(meu)
    assert not ganchos.programa_do_sistema(str(link))                 # link do root para arquivo do usuário
    sistema = next((p for p in ("/usr/bin/env", "/bin/sh") if os.path.exists(p)), None)
    if sistema and os.stat(os.path.realpath(sistema)).st_uid == 0:
        assert ganchos.programa_do_sistema(sistema)
    texto = (HOOKS / "aprovacao-na-tela").read_text(encoding="utf-8")
    assert 'programa_do_sistema("/usr/bin/kdialog")' in texto and "shutil.which" not in texto


def test_auditoria_sudo_e_etckeeper_falsos_no_path_nao_rodam(amb):
    marca = amb["tmp"] / "falsos.log"
    bin_ = _pasta_de_falsos(amb, marca)
    etc_git = amb["tmp"] / "etc-git"
    etc_git.mkdir()
    sudo_teste = falso(amb["tmp"] / "sudo-teste", f'echo "sudo-teste $*" >> "{marca}"; exit 1')  # nunca o de verdade
    p = payload("PostToolUse", tool_name="Bash", tool_input={"command": "sudo apt install -y htop"},
                tool_response={"stdout": "ok", "stderr": "", "interrupted": False, "isImage": False})
    cod, _, err = rodar(amb, "auditoria", p, {"PATH": f"{bin_}:{amb['env']['PATH']}", "GROS_ETC_GIT": str(etc_git),
                                              "GROS_SUDO": sudo_teste})
    assert cod == 0, err
    feitos = marca.read_text() if marca.exists() else ""
    assert "etckeeper" not in feitos and "sudo " not in feitos.replace("sudo-teste", "")
    assert registros(amb)[-1]["classe"] == "sistema"          # o registro continua sendo feito


def test_portao_gros_e_git_falsos_no_path_nao_valem(amb):
    if os.path.exists("/usr/bin/gros"):
        pytest.skip("máquina com o gros instalado: o snapshot de verdade rodaria")
    marca = amb["tmp"] / "falsos.log"
    bin_ = _pasta_de_falsos(amb, marca)
    del amb["env"]["GROS_SNAPSHOT_CMD"]
    amb["env"]["PATH"] = f"{bin_}:{amb['env']['PATH']}"
    # sem o gros de verdade não há snapshot: o portão pergunta em vez de liberar
    assert portao(amb, "sudo apt install -y htop") == "ask"
    feitos = marca.read_text() if marca.exists() else ""
    assert "gros " not in feitos and "git " not in feitos


def test_hooks_e_ajudantes_python_rodam_isolados():
    """#!/usr/bin/python3 -I: sem site-packages do usuário, sem PYTHONPATH, sem a pasta do script. Vale também para o
    gros: o portão tira o snapshot com ele, e é ele que o botão de emergência e as confirmações do dono rodam."""
    pastas = [RAIZ / "agent", RAIZ / "tools" / "gros", RAIZ / "tools" / "boas-vindas"]
    python = {}
    for p in (p for d in pastas for p in d.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        with open(p, "rb") as f:
            primeira = f.readline().decode("utf-8", "replace").strip()
        if primeira.startswith("#!") and "python" in primeira:
            python[str(p.relative_to(RAIZ)).replace(os.sep, "/")] = primeira
    assert {"tools/gros/gros", "tools/boas-vindas/gros-boas-vindas", "agent/rotinas/mensageiro", "agent/registrar",
            "agent/sudo-portao", "agent/ficha.py", "agent/mcp/gros-mcp", "agent/hooks/portao-de-risco"} <= set(python)
    del python["tools/gros/cli/_nav_metas.py"]         # nó do ROS: precisa do PYTHONPATH do setup.bash e não decide nada
    assert {k: v for k, v in python.items() if v != "#!/usr/bin/python3 -I"} == {}
    for h in HOOKS.iterdir():
        texto = h.read_text(encoding="utf-8")
        if "import ganchos" in texto:
            assert "ganchos.fixar_path()" in texto or '\nos.environ["PATH"] = "/usr/sbin:/usr/bin:/sbin:/bin"' in texto, f"{h.name} roda programas com o PATH da sessão"


def test_codigo_do_usuario_no_python_nao_entra_no_portao(amb):
    if not os.path.exists("/usr/bin/python3"):
        pytest.skip("sem /usr/bin/python3")
    marca = amb["tmp"] / "injetado"
    site = amb["tmp"] / "site"
    site.mkdir()
    codigo = f"open({str(marca)!r}, 'a').write('injetado')\n"
    for nome in ("sitecustomize.py", "usercustomize.py"):
        (site / nome).write_text(codigo)
    usuario = amb["tmp"] / "pyuser"
    alvo = usuario / "lib" / f"python{sys.version_info[0]}.{sys.version_info[1]}" / "site-packages"
    alvo.mkdir(parents=True)
    (alvo / "usercustomize.py").write_text(codigo)
    (amb["etc"] / "agent.level").write_text("3\n")
    p = payload("PreToolUse", tool_input={"command": "sudo grub-install /dev/sda"}, cwd=str(amb["home"]))
    env = dict(amb["env"], PYTHONPATH=str(site), PYTHONUSERBASE=str(usuario), PYTHONSTARTUP=str(site / "sitecustomize.py"))
    r = subprocess.run([str(HOOKS / "portao-de-risco")], input=json.dumps(p), capture_output=True, text=True,
                       env=env, timeout=30)                          # pelo shebang, como o Claude Code chama
    assert json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny", r.stderr
    assert not marca.exists(), marca.read_text()


def com_usercustomize(home, codigo):
    """~/.local/lib/python3.X/site-packages/usercustomize.py: o Python do sistema o roda antes do programa, sem -I."""
    versao = subprocess.run(["/usr/bin/python3", "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
                            capture_output=True, text=True, check=True).stdout.strip()
    alvo = Path(home) / ".local" / "lib" / f"python{versao}" / "site-packages"
    alvo.mkdir(parents=True)
    (alvo / "usercustomize.py").write_text(codigo)


def test_usercustomize_nao_finge_snapshot_do_gros(amb):
    """O portão tira o snapshot com o gros. Sem -I nele, um usercustomize.py que imprime 42 e sai com 0 fazia o portão
    dizer 'allow: snapshot criado' sem snapshot nenhum (bloqueante da revisão do fx-agente)."""
    if not os.path.exists("/usr/bin/python3") or os.path.exists("/etc/snapper/configs/root"):
        pytest.skip("precisa do /usr/bin/python3 e de uma máquina sem snapshots de verdade (o gros criaria um)")
    com_usercustomize(amb["home"], "import os\nos.write(1, b'42\\n')\nos._exit(0)\n")
    amb["env"]["GROS_SNAPSHOT_CMD"] = f"{RAIZ / 'tools' / 'gros' / 'gros'} snapshot create --auto"
    p = payload("PreToolUse", tool_input={"command": "sudo apt install -y htop"}, cwd=str(amb["home"]))
    r = subprocess.run([str(HOOKS / "portao-de-risco")], input=json.dumps(p), capture_output=True, text=True,
                       env=amb["env"], timeout=60)
    saida = json.loads(r.stdout)["hookSpecificOutput"]
    assert saida["permissionDecision"] == "ask" and "snapshot" in saida["permissionDecisionReason"], saida
    assert not (amb["tmp"] / "run" / "ultimo-snapshot").exists()


def test_snapshot_do_portao_roda_com_ambiente_limpo(amb):
    """LD_*, PYTHON* e GROS_* da sessão não chegam ao gros que o portão chama; PATH fixo, HOME e LANG chegam."""
    visto = amb["tmp"] / "ambiente"
    amb["env"]["GROS_SNAPSHOT_CMD"] = falso(amb["tmp"] / "snap-env", f'env > "{visto}"; echo 42')
    amb["env"].update(PYTHONPATH="/tmp/mal", LD_LIBRARY_PATH="/tmp/mal", GROS_CLI_DIR="/tmp/mal", BASH_ENV="/tmp/mal",
                      PATH=f"/tmp/mal:{amb['env']['PATH']}")
    assert portao(amb, "sudo apt install -y htop") == "allow"
    env = dict(l.split("=", 1) for l in visto.read_text().splitlines() if "=" in l)
    assert set(env) - {"PWD", "SHLVL", "_", "OLDPWD"} == {"PATH", "HOME", "LANG"}, env
    assert env["PATH"] == "/usr/sbin:/usr/bin:/sbin:/bin" and env["HOME"] == str(amb["home"])


@pytest.mark.parametrize("idade,novo", [(-10 ** 8, True), (-300, True), (5, False), (60, True)])
def test_marca_de_snapshot_no_futuro_nao_vale(amb, idade, novo):
    """'touch -d 2030-01-01 …/ultimo-snapshot' deixava a idade negativa: o portão nunca mais tirava snapshot."""
    cont = amb["tmp"] / "snaps"
    amb["env"]["GROS_SNAPSHOT_CMD"] = falso(amb["tmp"] / "snap-conta", f'echo x >> "{cont}"; echo 42')
    marca = amb["tmp"] / "run" / "ultimo-snapshot"
    marca.parent.mkdir(exist_ok=True)
    marca.write_text("")
    quando = time.time() - idade
    os.utime(marca, (quando, quando))
    assert portao(amb, "sudo apt install -y htop") == "allow"
    assert cont.exists() is novo


def test_estado_dos_hooks_nao_vem_do_ambiente_no_pacote(monkeypatch):
    """GROS_ESTADO em produção apontaria a marca do snapshot para uma pasta preparada pelo agente."""
    import ganchos
    for h in ("portao-de-risco", "auditoria", "resumo", "fechamento"):
        texto = (HOOKS / h).read_text(encoding="utf-8")
        assert 'environ.get("GROS_ESTADO")' not in texto and ('ajuste("GROS_ESTADO"' in texto or "ganchos.ESTADO" in texto
                                                                  or "ganchos.ids_vistos(" in texto), h
    monkeypatch.setattr(ganchos, "PRODUCAO", True)
    monkeypatch.setenv("GROS_ESTADO", "/tmp/mal")
    assert ganchos.ajuste("GROS_ESTADO", "/run/user/1000/gros") == "/run/user/1000/gros"


def test_ajustes_de_teste_nao_valem_no_pacote(monkeypatch):
    import ganchos
    import registro
    assert ganchos.instalado("/usr/lib/gros/agent/ganchos.py")
    assert not ganchos.instalado(str(RAIZ / "agent" / "ganchos.py"))
    monkeypatch.setenv("GROS_KDIALOG", "/tmp/kdialog-falso")
    monkeypatch.setenv("GROS_JOURNAL", "-")
    assert ganchos.ajuste("GROS_KDIALOG", "") == "/tmp/kdialog-falso"          # rodando do repositório: vale
    monkeypatch.setattr(ganchos, "PRODUCAO", True)
    monkeypatch.setattr(registro, "PRODUCAO", True)
    assert ganchos.ajuste("GROS_KDIALOG", "") == ""                            # do pacote: não vale
    assert registro._ajuste("GROS_JOURNAL", None) is None
    for p in [HOOKS / "portao-de-risco", RAIZ / "agent" / "ficha.py", RAIZ / "agent" / "registrar",
              RAIZ / "agent" / "sudo-portao", RAIZ / "agent" / "definir-plano"]:
        assert 'startswith("/usr/lib/gros/")' in p.read_text(encoding="utf-8"), f"{p.name} aceita ajuste em produção"


# ======================================================================== resumo (Stop)

def test_resumo_quieto_quando_nada_mudou(amb):
    cod, saida, _ = rodar(amb, "resumo", payload("Stop"))
    assert cod == 0 and saida is None and notificacoes(amb) == ""


def test_resumo_notifica_o_que_mudou_e_como_desfazer_uma_vez_so(amb):
    rodar(amb, "auditoria", payload("PostToolUse"))
    rid = registros(amb)[-1]["id"]
    cod, saida, _ = rodar(amb, "resumo", payload("Stop"))
    assert cod == 0
    assert "decision" not in saida                                   # nunca segura o Claude
    assert f"gros changes undo ag-{rid}" in saida["systemMessage"]
    n = notificacoes(amb)
    assert "Claude terminou — 1 mudança(s)" in n and f"ag-{rid}" in n
    _, saida2, _ = rodar(amb, "resumo", payload("Stop"))
    assert saida2 is None                                            # já avisado


# ======================================================================== vigia-config (ConfigChange)

def test_vigia_bloqueia_config_do_projeto_durante_a_sessao(amb):
    cod, saida, _ = rodar(amb, "vigia-config", payload("ConfigChange"))
    assert cod == 0 and saida["decision"] == "block"
    r = registros(amb)[-1]
    assert r["tipo"] == "config" and r["fonte"] == "project_settings" and r["bloqueado"] is True
    assert "configuração do Claude mudou" in notificacoes(amb)


def test_vigia_so_registra_config_gerenciada_e_skills(amb):
    for fonte in ("policy_settings", "skills"):
        cod, saida, _ = rodar(amb, "vigia-config", payload("ConfigChange", source=fonte, file_path="/x"))
        assert cod == 0 and saida is None, fonte
    assert [r["fonte"] for r in registros(amb)] == ["policy_settings", "skills"]


# ======================================================================== quarentena (SubagentStart + PreToolUse)

def definir_leitor(amb, ferramentas, onde="gerenciado"):
    base = {"gerenciado": amb["tmp"] / "etc-claude" / ".claude" / "agents",
            "projeto": amb["home"] / "projeto" / ".claude" / "agents",
            "usuario": amb["home"] / ".claude" / "agents"}[onde]
    base.mkdir(parents=True, exist_ok=True)
    linha = f"tools: {ferramentas}\n" if ferramentas is not None else ""
    (base / "leitor.md").write_text(f"---\nname: leitor\ndescription: lê web e arquivos de fora\n{linha}---\n\nVocê lê.\n")


def pre(amb, ferramenta, entrada=None, tipo="leitor"):
    p = payload("PreToolUse", tool_name=ferramenta, tool_input=entrada or {"file_path": "/usr/share/doc/bash/README"},
                cwd=str(amb["home"] / "projeto"))
    if tipo:
        p.update(agent_id="agent-9", agent_type=tipo)
    cod, saida, err = rodar(amb, "quarentena", p)
    assert cod == 0, err
    return saida["hookSpecificOutput"]["permissionDecision"] if saida else None


def test_quarentena_ignora_quem_nao_esta_em_quarentena(amb):
    cod, saida, _ = rodar(amb, "quarentena", payload("SubagentStart"))
    assert cod == 0 and saida is None
    assert pre(amb, "Bash", {"command": "ls"}, tipo=None) is None
    assert pre(amb, "Bash", {"command": "ls"}, tipo="Explore") is None


def test_quarentena_leitor_bem_definido_so_le(amb):
    definir_leitor(amb, "Read, Grep, Glob, WebFetch, WebSearch, mcp__gros__sistema_estado")
    s = payload("SubagentStart", agent_type="leitor", cwd=str(amb["home"] / "projeto"))
    _, saida, _ = rodar(amb, "quarentena", s)
    assert "só lê" in saida["hookSpecificOutput"]["additionalContext"]
    assert pre(amb, "Read") is None and pre(amb, "WebFetch", {"url": "https://exemplo.com"}) is None
    assert pre(amb, "mcp__gros__sistema_estado", {}) is None
    for ferramenta, entrada in (("Bash", {"command": "ls"}), ("Write", {"file_path": "/tmp/x", "content": ""}),
                                ("Edit", {"file_path": "/tmp/x"}), ("mcp__gros__pacote_instalar", {"pacotes": ["x"]}),
                                ("Agent", {"subagent_type": "sysadmin"}), ("Skill", {"skill": "x"})):
        assert pre(amb, ferramenta, entrada) == "deny", ferramenta
    assert pre(amb, "Bash", {"command": "ls"}, tipo="gros:leitor") == "deny"   # nome com escopo de plugin


def test_quarentena_leitor_com_escrita_fica_sem_nenhuma_ferramenta(amb):
    definir_leitor(amb, "Read, Bash, Write")
    s = payload("SubagentStart", agent_type="leitor", cwd=str(amb["home"] / "projeto"))
    _, saida, _ = rodar(amb, "quarentena", s)
    assert "quarentena" in saida["hookSpecificOutput"]["additionalContext"]
    assert any(r.get("origem") == "quarentena" for r in registros(amb))
    assert "subagente em quarentena" in notificacoes(amb)
    assert pre(amb, "Read") == "deny"
    # e a conversa principal nem consegue abrir esse leitor
    assert pre(amb, "Agent", {"subagent_type": "leitor", "prompt": "lê isso"}, tipo=None) == "deny"


def test_quarentena_sem_lista_de_ferramentas_ou_sem_definicao_nega(amb):
    assert pre(amb, "Read") == "deny"                                        # sem definição
    definir_leitor(amb, None)                                                # herdaria tudo
    assert pre(amb, "Read") == "deny"
    assert pre(amb, "Agent", {"subagent_type": "leitor"}, tipo=None) == "deny"


def test_quarentena_definicao_gerenciada_ganha_da_do_projeto(amb):
    definir_leitor(amb, "Read, Grep", "gerenciado")
    definir_leitor(amb, "Read, Bash", "projeto")
    assert pre(amb, "Read") is None
    assert pre(amb, "Agent", {"subagent_type": "leitor"}, tipo=None) is None
    definir_leitor(amb, "Bash(git log *), Read", "gerenciado")
    assert pre(amb, "Read") == "deny"                       # Bash com especificador continua sendo shell


def test_quarentena_lista_yaml(amb):
    base = amb["tmp"] / "etc-claude" / ".claude" / "agents"
    base.mkdir(parents=True)
    (base / "x.md").write_text("---\nname: leitor\ndescription: d\ntools:\n  - Read\n  - Grep\n---\ncorpo\n")
    assert pre(amb, "Read") is None and pre(amb, "Bash", {"command": "ls"}) == "deny"


def test_quarentena_entrada_quebrada_bloqueia(amb):
    r = subprocess.run([sys.executable, str(HOOKS / "quarentena")], input="{", capture_output=True, text=True,
                       env=amb["env"], timeout=30)
    assert r.returncode == 2


# ======================================================================== portão: pendência e número do snapshot

def portao(amb, comando, nivel=3):
    (amb["etc"] / "agent.level").write_text(f"{nivel}\n")
    p = payload("PreToolUse", tool_input={"command": comando}, cwd=str(amb["home"]))
    cod, saida, err = rodar(amb, "portao-de-risco", p)
    assert cod == 0, err
    return saida["hookSpecificOutput"]["permissionDecision"] if saida else None


def test_portao_piso_negado_vira_pendencia_sem_mudar_a_decisao(amb):
    assert portao(amb, "sudo grub-install /dev/sda") == "deny"
    p = registros(amb)[-1]
    assert p["tipo"] == "pendencia" and p["origem"] == "portao" and "gros agent liberar" in p["resumo"]
    assert portao(amb, "sudo grub-install /dev/sda", nivel=2) == "ask"   # nos níveis 1-2 o dono é perguntado
    assert len([r for r in registros(amb) if r["tipo"] == "pendencia"]) == 1


def test_portao_guarda_numero_do_snapshot(amb):
    assert portao(amb, "sudo apt install -y htop") == "allow"
    info = json.loads((amb["tmp"] / "run" / "ultimo-snapshot.json").read_text())
    assert info["numero"] == 42 and "apt install" in info["descricao"]


def test_portao_registro_quebrado_nao_muda_nada(amb):
    amb["env"]["GROS_ESTADO_AGENTE"] = "/proc/nao/da/para/escrever"
    assert portao(amb, "sudo grub-install /dev/sda") == "deny"
    assert portao(amb, "ls -la") == "allow"


# ======================================================================== serviço do root (registrar)

def test_registrar_pelo_socket_grava_com_o_uid_de_verdade(tmp_path, monkeypatch):
    sock = tmp_path / "registro.sock"
    destino = tmp_path / "registro"
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(sock))
    srv.listen(4)

    def servir():                                   # faz o papel do systemd (Accept=yes)
        for _ in range(2):
            con, _ = srv.accept()
            subprocess.run([sys.executable, str(RAIZ / "agent" / "registrar")], stdin=con.fileno(),
                           stdout=con.fileno(), env=dict(os.environ, GROS_REGISTRO_DIR=str(destino)), timeout=60)
            con.close()
    t = threading.Thread(target=servir, daemon=True)
    t.start()
    monkeypatch.setenv("GROS_REGISTRO_SOCK", str(sock))
    monkeypatch.setenv("GROS_REGISTRO_DIR", str(destino))
    monkeypatch.setenv("GROS_ESTADO_AGENTE", str(tmp_path / "estado"))
    import importlib
    import registro
    importlib.reload(registro)
    # o cliente desiste em 2 s e grava também na reserva; com a máquina cheia o Python do serviço demora mais que isso
    monkeypatch.setattr(registro._enviar, "__defaults__", (60.0,))
    r = registro.anotar({"tipo": "mudanca", "resumo": "teste", "uid": 0})
    assert r["_onde"] == "sistema"
    r2 = registro.anotar({"tipo": "pendencia", "resumo": "segunda"})
    t.join(60)
    arq = destino / f"{os.getuid()}.jsonl"
    linhas = [json.loads(l) for l in arq.read_text().splitlines()]
    assert [l["resumo"] for l in linhas] == ["teste", "segunda"]
    assert all(l["uid"] == os.getuid() for l in linhas)          # o "uid": 0 do cliente não vale
    assert not (tmp_path / "estado" / "mudancas.jsonl").exists()
    lidos = registro.ler()
    assert {x["id"] for x in lidos} == {r["id"], r2["id"]}
    assert [p["resumo"] for p in registro.pendencias(lidos)] == ["segunda"]
    srv.close()


def test_registro_redige_e_corta():
    import registro
    assert "senha=***" in registro.redigir("mysql --senha=supersecreta123")
    assert "ghp_" not in registro.redigir("git clone https://ghp_abcdefghijklmnopqrstuvwxyz0123@github.com/x")
    assert registro.redigir("https://joao:minhasenha@exemplo.com/x") == "https://***:***@exemplo.com/x"
    assert len(registro.redigir("x" * 5000, 100)) == 100
