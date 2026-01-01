"""As ferramentas de atualizar, desfazer, configurar, mostrar mudança, deixar pendência, trocar modo e energia do gros-mcp
(ADR 0033). Os comandos são falsos, menos a rotina atualizacao-semanal e o `gros`, que são os de verdade."""
import json
import os
import subprocess
import sys
import time

import pytest

from mcp_cliente import Cliente
from test_changes import com_tty
from test_mcp import FALSOS, RAIZ, _escrever, amb, journal, log, mudancas, ok, registros  # noqa: F401

pytestmark = pytest.mark.skipif(os.name != "posix", reason="o gros-mcp é para Linux")

# um snapper com memória: $TESTE/faixas/A..B guarda o status, e o undochange tira os arquivos de A..0
SNAPPER = r'''echo "snapper $*" >> "$TESTE/snapper.log"
[ "$1" = --no-dbus ] && shift; [ "$1" = --jsonout ] && { cat "$TESTE/lista.json" 2>/dev/null || echo '{"root":[]}'; exit 0; }
shift 2; acao=$1; shift
case "$acao" in
  status) cat "$TESTE/faixas/$1" 2>/dev/null; exit 0 ;;
  diff) printf -- '--- a\n+++ b\n-velho\n+password=segredo123\n' ;;
  create) n=$(( $(cat "$TESTE/n" 2>/dev/null || echo 50) + 1 )); echo $n > "$TESTE/n"; echo $n ;;
  undochange) f=$1; shift; base=${f%%..*}; [ -n "$SNAPPER_FALHA" ] && { echo "falhou no meio" >&2; exit 1; }
              printf '%s\n' "$@" > "$TESTE/voltados"
              for a in "$@"; do grep -vF -- " $a" "$TESTE/faixas/$base..0" > "$TESTE/x"; mv "$TESTE/x" "$TESTE/faixas/$base..0"; done ;;
esac
exit 0'''
SYSTEMCTL = r'''for a in "$@"; do last=$a; done
case " $* " in
  *" show "*atualizacao*) if [ -e "$TESTE/$last.pid" ]; then echo ActiveState=active; echo "ExecMainStartTimestamp=hoje"; else echo ActiveState=inactive; fi; exit 0 ;;
  *" show "*FragmentPath*robo.service*) echo "FragmentPath=$TESTE/robo.service"; exit 0 ;;
esac
''' + FALSOS["systemctl"]
SYSTEMD_RUN = r'''echo "$*" >> "$TESTE/systemd-run.log"
for a in "$@"; do case "$a" in --) break ;; --unit=*) u="${a#--unit=}" ;; esac; done
while [ "$1" != -- ]; do shift; done; shift
touch "$TESTE/$u.pid"
( env -u GROS_MCP_PROGRAMA setsid "$@" > "$TESTE/rotina.txt" 2>&1; rm -f "$TESTE/$u.pid" ) > /dev/null 2>&1 &'''
APT = r'''case " $* " in
  *" -s "*) printf 'Inst linux-image-7.0.0-20-generic (7.0.0-20 Ubuntu [amd64])\nInst ros-lyrical-nav2-core [1] (2 x [amd64])\nInst plasma-desktop [6.6.0] (6.6.1 x [amd64])\nInst claude-code [2.1] (2.2 x [amd64])\nInst htop [1] (2 x [amd64])\nThe following packages have been kept back:\n  preso\n' ;;
  *" upgrade "*) sleep "${APT_DEMORA:-0}"; echo "$*" >> "$TESTE/apt.log"; [ -n "$APT_FALHA" ] && exit 100; touch "$TESTE/atualizado" ;;
esac
exit 0'''
POWER = r'''case "$1" in get) cat "$TESTE/perfil" ;; list) printf '  performance:\n    CpuDriver:\tx\n\n* balanced:\n    Degraded: no\n' ;; set) echo "$2" > "$TESTE/perfil" ;; esac'''


@pytest.fixture
def s(amb):
    """Ambiente com um /etc de mentira, o snapper com memória e a rotina de verdade. s["abrir"](**env) sobe o servidor."""
    t = amb["t"]
    for nome, corpo in (("snapper", SNAPPER), ("systemctl", SYSTEMCTL), ("systemd-run", SYSTEMD_RUN), ("powerprofilesctl", POWER), ("apt-get", APT),
                        ("ldconfig", 'echo ldconfig >> "$TESTE/snapper.log"')):
        _escrever(t / "bin" / nome, corpo)
    _escrever(t / "bin" / "dpkg-query", r'''case "$*" in
  *-S*) for a in "$@"; do case "$a" in /usr/bin/htop) echo "htop: $a" ;; /etc/pacote.conf|/etc/robo.json) echo "robo: $a" ;; esac; done; exit 0 ;;
  *Conffiles*) printf ' /etc/pacote.conf 00000000000000000000000000000000\n' ;;
esac''')
    (t / "perfil").write_text("balanced\n")
    (t / "faixas").mkdir()
    raiz = t / "raiz"
    (raiz / "etc" / "sysctl.d").mkdir(parents=True)
    (raiz / "etc" / "systemd" / "system").mkdir(parents=True)
    (raiz / "etc" / "robo.json").write_text('{"velocidade": 1}\n')
    (raiz / "etc" / "robo.json").chmod(0o640)
    fumaca = t / "fumaca.d"
    fumaca.mkdir()
    _escrever(fumaca / "10-robo", '[ -n "$ROBO_QUEBRA" ] && [ -e "$TESTE/atualizado" ] && exit 1; exit 0')
    (t / "energia").mkdir()
    amb["env"].update(
        GROS_RAIZ_TESTE=str(raiz), GROS_ROTINAS_DIR=str(t / "rotinas"), GROS_EXECUCOES=str(t / "rotinas" / "execucoes"),
        GROS_ROTINA_ATUALIZACAO=str(RAIZ / "agent/rotinas/atualizacao-semanal"), GROS_APT_CMD=str(t / "bin" / "apt-get"),
        GROS_SNAPPER_CMD=str(t / "bin" / "snapper"), GROS_FUMACA_DIR=str(fumaca), GROS_LIVRE_GB="40", GROS_POWER_SUPPLY=str(t / "energia"),
        GROS_GROS_CMD="true", GROS_REINICIO_DIR=str(t / "run"), GROS_REGISTRO_ANTIGO=str(t / "antigo.jsonl"), GROS_KDIALOG=str(t / "kdialog"))
    abertos = []

    def abrir(**env):
        cl = Cliente(env=dict(amb["env"], **env))
        cl.iniciar()
        abertos.append(cl)
        return cl
    yield {**amb, "abrir": abrir, "raiz": raiz, "t": t}
    for cl in abertos:
        cl.fechar()


def erro(r):
    assert r["isError"] is True, r["content"][0]["text"][:500]
    return r["content"][0]["text"]


def faixa(s, nome, *arquivos):
    (s["t"] / "faixas" / nome).write_text("".join(f"{a}\n" for a in arquivos))


# ====================================================================== atualizar

def esperar_parar(cl, prazo=40):
    fim = time.time() + prazo
    while time.time() < fim:
        e = ok(cl.chamar("pacote_atualizar", {"acao": "estado"}))
        if not e["rodando"]:
            return e
        time.sleep(0.3)
    raise AssertionError("a atualização não terminou")


def test_atualizar_simula_e_separa_o_que_importa(s):
    d = ok(s["abrir"]().chamar("pacote_atualizar", {"acao": "simular"}))
    p = d["pacotes"]
    assert p["total"] == 5 and p["kernel"] == ["linux-image-7.0.0-20-generic"] and p["ros"] == ["ros-lyrical-nav2-core"]
    assert p["plasma"] == ["plasma-desktop"] and p["claude_code"] == ["claude-code"] and p["outros"] == ["htop"]
    assert d["retidos"] == ["preso"] and d["pode_iniciar"] is True and not mudancas(s) and not log(s, "systemd-run.log")


def test_atualizar_responde_na_hora_e_sobrevive_ao_servidor(s):
    cl = s["abrir"](APT_DEMORA="6")
    ini = time.time()
    d = ok(cl.chamar("pacote_atualizar", {"acao": "iniciar", "motivo": "dono pediu"}))
    assert time.time() - ini < 5 and d["rodando"] is True and d["em_andamento"] is True
    assert "já está sendo atualizado" in erro(cl.chamar("pacote_atualizar", {"acao": "iniciar"}))
    assert "sendo atualizado" in erro(cl.chamar("sistema_energia", {"acao": "reiniciar"}))
    cl.fechar()                                                  # a sessão morre; a unidade não
    e = esperar_parar(s["abrir"]())
    u = e["ultima"]
    assert u["nivel"] == "ok" and u["instalou"] and u["pacotes"]["total"] == 5 and u["voltou_atras"] is False
    assert u["testes"] == {"antes": {"10-robo": "ok"}, "depois": {"10-robo": "ok"}, "pararam_de_passar": []}
    assert e["reiniciar"] == {"precisa": True, "por": ["linux-image-7.0.0-20-generic"]}
    cmd = log(s, "systemd-run.log")
    assert "--unit=gros-atualizacao-agora.service" in cmd and cmd.rstrip().endswith("atualizacao-semanal --agora")
    assert "--with-new-pkgs upgrade" in log(s, "apt.log")
    assert "reboot" not in log(s, "systemctl.log") and mudancas(s)[0]["resultado"] == "andamento"


def test_atualizar_conta_que_voltou_atras(s):
    cl = s["abrir"](ROBO_QUEBRA="1")
    ok(cl.chamar("pacote_atualizar", {"acao": "iniciar"}))
    u = esperar_parar(cl)["ultima"]
    assert u["voltou_atras"] is True and u["testes"]["pararam_de_passar"] == ["10-robo"] and u["nivel"] == "falhou"
    assert u["snapshots"] == {"antes": 51, "depois": 52}


def test_atualizar_recusa_quando_nao_pode(s):
    bateria = s["t"] / "energia" / "BAT0"
    bateria.mkdir()
    (bateria / "type").write_text("Battery\n")
    assert "bateria" in erro(s["abrir"]().chamar("pacote_atualizar", {"acao": "iniciar"}))
    (bateria / "type").write_text("Mains\n")
    assert "Modo ROS" in erro(s["abrir"](GROS_GROS_CMD="sh -c 'exit 1'").chamar("pacote_atualizar", {"acao": "iniciar"}))
    assert "3.0 GB" in erro(s["abrir"](GROS_LIVRE_GB="3").chamar("pacote_atualizar", {"acao": "iniciar"}))
    assert not log(s, "systemd-run.log") and not mudancas(s)


def test_atualizar_no_nivel_1_devolve_o_comando(s):
    r = s["abrir"](SUDO_SENHA="sudo: a password is required").chamar("pacote_atualizar", {"acao": "iniciar"})
    assert "gros agent run atualizacao-semanal" in erro(r) and not log(s, "systemd-run.log")


# ====================================================================== snapshots

def test_diff_resume_por_pasta_e_pacote(s):
    faixa(s, "10..11", "+..... /usr/bin/htop", "c..... /etc/robo.json", *(f"+..... /usr/share/x/{i}" for i in range(300)))
    cl = s["abrir"]()
    d = ok(cl.chamar("snapshot_diff", {"antes": 10, "depois": 11}))
    assert d["total"] == 302 and len(d["arquivos"]) == 200 and d["nao_mostrados"] == 102
    assert d["por_pacote"] == {"robo": 1, "htop": 1} and d["por_pasta"][0] == {"pasta": "/usr/share/x", "arquivos": 300}
    assert "criado: /usr/bin/htop (htop)" in d["arquivos"]
    assert ok(cl.chamar("snapshot_diff", {"antes": 10, "depois": 11, "pasta": "/etc"}))["total"] == 1
    d = ok(cl.chamar("snapshot_diff", {"antes": 10, "depois": 11, "arquivo": "/etc/hosts"}))
    assert "segredo123" not in json.dumps(d) and "-velho" in d["diff"]
    assert cl.chamar("snapshot_diff", {"antes": 10, "arquivo": "/etc/shadow"})["isError"]
    assert cl.chamar("snapshot_diff", {"antes": 11, "depois": 10})["isError"] and not mudancas(s)


@pytest.mark.parametrize("preso", ["/etc/gros/agent.level", "/etc/claude-code/managed-settings.json", "/etc/sudoers.d/gros-agent",
                                   "/etc/polkit-1/rules.d/x.rules", "/etc/snapper/configs/root", "/etc/etckeeper/etckeeper.conf",
                                   "/usr/lib/gros/agent/classificar.py", "/etc/shadow", "/boot/vmlinuz-7", "/usr/lib/modules/7.0.0/modules.dep"])
def test_desfazer_recusa_a_faixa_que_mexe_nas_travas(s, preso):
    faixa(s, "10..11", "c..... /etc/robo.json", f"cp.... {preso}")
    faixa(s, "10..0", "c..... /etc/robo.json", f"cp.... {preso}")
    cl = s["abrir"]()
    e = erro(cl.chamar("snapshot_desfazer", {"antes": 10, "depois": 11}))
    assert "recusado" in e and preso in e and "gros snapshot undo 10..11" in e
    assert "recusado" in erro(cl.chamar("snapshot_desfazer", {"antes": 10, "depois": 11, "arquivos": [preso]}))
    assert "undochange" not in log(s, "snapper.log") and not mudancas(s)
    d = ok(cl.chamar("snapshot_desfazer", {"antes": 10, "depois": 11, "arquivos": ["/etc/robo.json"]}))    # o resto volta com a lista
    assert d["voltaram"] == 1 and (s["t"] / "voltados").read_text() == "/etc/robo.json\n"


def test_desfazer_deixa_o_historico_e_refaz_o_indice(s):
    arquivos = ["+..... /usr/bin/htop", "c..... /etc/.git/index", "c..... /etc/ld.so.cache", "+..... /var/lib/gros/rotinas/saude/1.txt",
                "c..... /var/lib/dpkg/status", "+..... /etc/systemd/system/robo.service"]
    faixa(s, "10..11", *arquivos)
    faixa(s, "10..0", *arquivos)
    faixa(s, "11..0", "c..... /var/lib/dpkg/status")
    cl = s["abrir"]()
    sim = ok(cl.chamar("snapshot_desfazer", {"antes": 10, "depois": 11, "simular": True}))
    assert sim["simulado"] and sim["total"] == 3 and "/etc/.git/index" in sim["nao_voltam"] and "mudaram de novo" in sim["avisos"][0]
    assert "undochange" not in log(s, "snapper.log") and not mudancas(s)
    assert ok(cl.chamar("snapshot_desfazer", {"antes": 10, "depois": 11, "motivo": "não gostou"}))["voltaram"] == 3
    assert (s["t"] / "voltados").read_text().split() == ["/etc/systemd/system/robo.service", "/usr/bin/htop", "/var/lib/dpkg/status"]
    assert "ldconfig" in log(s, "snapper.log") and "daemon-reload" in log(s, "systemctl.log")
    m = mudancas(s)[0]
    assert m["resultado"] == "ok" and m["snapshot_antes"] == 42 and m["resumo"] == "voltou 3 arquivo(s) ao snapshot 10"


def test_desfazer_que_falha_nao_diz_que_deu_certo(s):
    faixa(s, "10..11", "+..... /usr/bin/htop")
    faixa(s, "10..0", "+..... /usr/bin/htop")
    assert "não voltou tudo" in erro(s["abrir"](SNAPPER_FALHA="1").chamar("snapshot_desfazer", {"antes": 10, "depois": 11}))
    assert mudancas(s)[0]["resultado"] == "falhou"


def test_desfazer_para_no_nome_que_nao_entende(s):
    faixa(s, "10..11", "+..... /tmp/a", "/etc/gros/agent.level")
    assert "não entendi" in erro(s["abrir"]().chamar("snapshot_desfazer", {"antes": 10, "depois": 11}))


# ====================================================================== configuração

def test_ler_config(s):
    (s["raiz"] / "etc" / "pacote.conf").write_text("a=1\npassword=segredo123\nb=2\n")
    (s["raiz"] / "etc" / "atalho").symlink_to("shadow")
    (s["raiz"] / "etc" / "shadow").write_text("root:x\n")
    (s["raiz"] / "etc" / "fora").symlink_to("/proc/version")
    cl = s["abrir"]()
    d = ok(cl.chamar("config_ler", {"caminho": "/etc/pacote.conf"}))
    assert d["conteudo"] == "a=1\npassword=***\nb=2" and d["mascarado"] is True and d["pacote"] == "robo" and d["mudado_do_original"] is True
    d = ok(cl.chamar("config_ler", {"caminho": "/etc/pacote.conf", "linha": 3}))
    assert d["conteudo"] == "b=2" and d["total_de_linhas"] == 3
    assert "system/" in ok(cl.chamar("config_ler", {"caminho": "/etc/systemd"}))["pasta"]
    assert "piso fixo" in erro(cl.chamar("config_ler", {"caminho": "/etc/shadow"}))              # o portão, pelo nome
    assert "credencial" in erro(cl.chamar("config_ler", {"caminho": "/etc/atalho"}))             # a ferramenta, pelo link
    assert "sai do /etc" in erro(cl.chamar("config_ler", {"caminho": "/etc/fora"}))
    for torto in ("/etc/../root/x", "/usr/bin/sudo", "/etc//robo.json"):
        assert cl.chamar("config_ler", {"caminho": torto})["isError"], torto


@pytest.mark.parametrize("caminho,ruim,bom", [
    ("/etc/robo.json", '{"velocidade": }', '{"velocidade": 2}'),
    ("/etc/robo.yaml", "a: [1\nb: 2", "a: [1]\nb: 2"),
    ("/etc/robo.toml", "a = = 1", "a = 1"),
    ("/etc/robo.ini", "[a]\nisto nao e ini", "[a]\nx=1"),
    ("/etc/sysctl.d/90-robo.conf", "net.core.rmem_max 1000", "net.core.rmem_max = 1000"),
    ("/etc/robo.sh", "#!/bin/sh\nif true; then", "#!/bin/sh\ntrue")])
def test_arquivo_invalido_nao_troca_o_original(s, caminho, ruim, bom):
    alvo = s["raiz"] / caminho[1:]
    antes = "original\n"
    alvo.write_text(antes)
    cl = s["abrir"]()
    assert "não passou na conferência" in erro(cl.chamar("config_escrever", {"caminho": caminho, "conteudo": ruim}))
    assert alvo.read_text() == antes and not mudancas(s) and not log(s, "snaps.log")
    d = ok(cl.chamar("config_escrever", {"caminho": caminho, "conteudo": bom, "simular": True}))
    assert d["simulado"] and "-original" in d["diff"] and alvo.read_text() == antes and not mudancas(s)
    ok(cl.chamar("config_escrever", {"caminho": caminho, "conteudo": bom, "motivo": "teste"}))
    assert alvo.read_text() == bom + "\n" and [p for p in alvo.parent.iterdir() if "gros-novo" in p.name] == []
    m = mudancas(s)[0]
    assert m["snapshot_antes"] == 42 and m["motivo"] == "teste" and bom not in json.dumps(m) and m["resumo"] == f"mudou {caminho}"


def test_escrever_mantem_a_permissao_e_guarda_o_motivo_no_etckeeper(s):
    (s["t"] / "etc-git").mkdir()
    _escrever(s["t"] / "bin" / "etckeeper", 'echo "$*" >> "$TESTE/etckeeper.log"; [ "$1" = vcs ] && echo abc1234; exit 0')
    cl = s["abrir"](GROS_ETC_GIT=str(s["t"] / "etc-git"))
    ok(cl.chamar("config_escrever", {"caminho": "/etc/robo.json", "conteudo": "{}", "motivo": "zerar o robô"}))
    assert (s["raiz"] / "etc/robo.json").stat().st_mode & 0o777 == 0o640
    assert "zerar o robô" in log(s, "etckeeper.log") and mudancas(s)[0]["etckeeper"] == "abc1234"
    assert ok(cl.chamar("config_escrever", {"caminho": "/etc/novo.json", "conteudo": "{}"}))["novo"] is True
    assert (s["raiz"] / "etc/novo.json").stat().st_mode & 0o777 == 0o644


def test_escrever_recusa_travas_links_e_credencial(s):
    etc = s["raiz"] / "etc"
    (etc / "gros").mkdir()
    (etc / "gros" / "agent.level").write_text("1\n")
    (etc / "inocente.conf").symlink_to("gros/agent.level")
    cl = s["abrir"]()

    def tenta(caminho, conteudo):
        return erro(cl.chamar("config_escrever", {"caminho": caminho, "conteudo": conteudo}))
    for piso in ("/etc/gros/agent.level", "/etc/ssh/sshd_config", "/etc/sudoers.d/x", "/etc/fstab", "/etc/pam.d/sudo", "/etc/apt/sources.list.d/x.list"):
        assert "piso fixo" in tenta(piso, "3"), piso
    assert "piso fixo" in tenta("/etc/inocente.conf", "3") and (etc / "gros" / "agent.level").read_text() == "1\n"
    assert "piso fixo" in tenta("/etc/cron.d/x", "* * * * * root echo 3 > /etc/gros/agent.level")          # o que o texto manda rodar
    assert "piso fixo" in tenta("/etc/systemd/system/x.service", "[Service]\nExecStart=/usr/bin/tee /etc/gros/agent.level")
    assert "senha" in tenta("/etc/x.conf", "password = segredo123")
    assert "***" in tenta("/etc/x.conf", "algo = ***")
    assert "netplan" in tenta("/etc/netplan/01.yaml", "a: 1")
    assert "não existe" in tenta("/etc/nada/x.conf", "a=1")
    assert not mudancas(s)


def test_prefere_o_complemento(s):
    (s["raiz"] / "etc/pacote.conf").write_text("a=1\n")
    (s["raiz"] / "etc/pacote.conf.d").mkdir()
    cl = s["abrir"]()
    r = cl.chamar("config_escrever", {"caminho": "/etc/pacote.conf", "conteudo": "a=2"})
    assert "/etc/pacote.conf.d/90-local.conf" in erro(r) and r["structuredContent"]["sugestao"] == "/etc/pacote.conf.d/90-local.conf"
    ok(cl.chamar("config_escrever", {"caminho": "/etc/pacote.conf.d/90-local.conf", "conteudo": "a=2"}))
    ok(cl.chamar("config_escrever", {"caminho": "/etc/pacote.conf", "conteudo": "a=2", "arquivo_inteiro": True}))


@pytest.mark.skipif(not os.access("/usr/bin/systemd-analyze", os.X_OK), reason="sem systemd-analyze")
def test_unidade_do_systemd_e_conferida_de_verdade(s):
    (s["t"] / "bin" / "systemd-analyze").unlink()
    (s["t"] / "robo.service").write_text("[Unit]\nDescription=Robo\n[Service]\nExecStart=/usr/bin/true\n")
    cl = s["abrir"]()
    ruim = {"caminho": "/etc/systemd/system/x.service", "conteudo": "[Service]\nExecStart=/usr/bin/nao-existe-mesmo\n"}
    assert "systemd-analyze" in erro(cl.chamar("config_escrever", ruim))
    ok(cl.chamar("config_escrever", {**ruim, "conteudo": "[Unit]\nDescription=X\n[Service]\nExecStart=/usr/bin/true\n"}))
    assert "daemon-reload" in log(s, "systemctl.log")
    compl = {"caminho": "/etc/systemd/system/robo.service.d/90-local.conf", "conteudo": "[Service]\nExecStart=\nExecStart=/usr/bin/nao-existe-mesmo\n"}
    assert "não passou" in erro(cl.chamar("config_escrever", compl))
    d = ok(cl.chamar("config_escrever", {**compl, "conteudo": "[Service]\nNice=5\n"}))
    assert d["conferencia"] == "systemd-analyze verify" and (s["raiz"] / compl["caminho"][1:]).read_text() == "[Service]\nNice=5\n"


# ====================================================================== mudanças, pendência

def test_mostrar_mudanca_do_agente_e_do_apt(s):
    cl = s["abrir"]()
    ok(cl.chamar("config_escrever", {"caminho": "/etc/robo.json", "conteudo": "{}", "motivo": "zerar"}))
    ident = "ag-" + mudancas(s)[0]["id"]
    d = ok(cl.chamar("mudancas_mostrar", {"id": ident}))
    assert d["id"] == ident and d["motivo"] == "zerar" and d["resultado"] == "ok" and d["quando"]
    assert d["desfazer"]["pode"] is True and d["desfazer"]["comando_do_dono"] == f"gros changes undo {ident}"
    assert d["desfazer"]["ferramenta"]["argumentos"] == {"antes": 42, "depois": 0, "simular": True}
    a = ok(cl.chamar("mudancas_mostrar", {"id": "apt-20261120100000"}))
    assert a["pacotes"] == {"Install": ["htop", "libnl-genl-3-200"]} and a["quem"] == "gros (1000)"
    assert a["desfazer"]["pode"] is False and "apt remove htop" in a["desfazer"]["porque_nao"]
    assert "não achei" in erro(cl.chamar("mudancas_mostrar", {"id": "ag-naotem"}))


PERGUNTA = {"pergunta": "Qual driver de vídeo usar no PC?", "opcoes": ["o livre: mais simples", "o da NVIDIA: mais rápido"],
            "sugestao": 2, "porque": "a simulação pede placa"}


def test_pendencia_nao_repete_e_atualiza(s):
    cl = s["abrir"]()
    um = ok(cl.chamar("agente_pendencia", PERGUNTA))
    dois = ok(cl.chamar("agente_pendencia", {**PERGUNTA, "pergunta": "qual driver de video usar no PC??", "opcoes": PERGUNTA["opcoes"]}))
    tres = ok(cl.chamar("agente_pendencia", PERGUNTA))
    pend = [r for r in registros(s) if r["tipo"] == "pendencia"]
    assert um["ja_existia"] is False and tres["pendencia"] in (um["pendencia"], dois["pendencia"], pend[-1]["id"])
    assert "B) o da NVIDIA" in pend[0]["resumo"] and "Sugiro B: a simulação pede placa" in pend[0]["resumo"]
    abertas = ok(cl.chamar("agente_estado"))["pendencias"]
    assert len(abertas) == 1, abertas
    igual = ok(cl.chamar("agente_pendencia", PERGUNTA))
    assert igual["ja_existia"] is True and len([r for r in registros(s) if r["tipo"] == "pendencia"]) == len(pend)
    assert not mudancas(s)


@pytest.mark.parametrize("troca", [{"pergunta": "Me passa a senha do Wi-Fi?"}, {"porque": "preciso do seu token"}, {"opcoes": ["colar a chave de API", "não"]},
                                   {"pergunta": "Qual é o código de verificação do e-mail?"}, {"porque": "é sk-ant-abcdefghijkl"}])
def test_pendencia_nao_pede_credencial(s, troca):
    assert "recusado" in erro(s["abrir"]().chamar("agente_pendencia", {**PERGUNTA, **troca})) and not registros(s)


def test_pendencia_de_gpio_passa_e_sugestao_fora_nao(s):
    cl = s["abrir"]()
    ok(cl.chamar("agente_pendencia", {**PERGUNTA, "pergunta": "Em qual pin do GPIO ligo o LiDAR?"}))
    assert "só há 2" in erro(cl.chamar("agente_pendencia", {**PERGUNTA, "sugestao": 4}))


# ====================================================================== modo e energia

def test_modo_conta_o_que_mudou_e_o_que_pulou(s):
    _escrever(s["t"] / "bin" / "gros", r'''case "$*" in "mode status --json") printf '{"modo":"%s"}' "$(cat "$TESTE/modo" 2>/dev/null || echo normal)" ;;
  "mode ros") echo ros > "$TESTE/modo"; echo "Modo ROS:"; echo "  ok     rotinas paradas"; echo "  --     layout: pulado"; echo "  AVISO  energia: sem serviço" >&2; [ -z "$MODO_FALHA" ] ;; esac''')
    d = ok(s["abrir"]().chamar("sistema_modo", {"modo": "ros"}))
    assert (d["de"], d["para"]) == ("normal", "ros") and d["mudou"] == ["rotinas paradas"]
    assert d["pulado"] == ["layout: pulado"] and d["avisos"] == ["energia: sem serviço"]
    assert mudancas(s)[0]["anterior"] == {"modo": "normal"} and not log(s, "snaps.log")
    assert "não trocou por inteiro" in erro(s["abrir"](MODO_FALHA="1").chamar("sistema_modo", {"modo": "ros"}))


def test_o_dono_desfaz_o_modo_no_terminal(s):
    """De ponta a ponta: a ferramenta, o histórico, o `gros changes undo` num terminal, o voltar e o `gros mode` de verdade."""
    t, conf = s["t"], s["t"] / "home" / ".config" / "gros"
    conf.mkdir(parents=True)
    (conf / "ros.conf").write_text("[modo ros]\nacoes = energia\n")        # só o que tem comando falso aqui
    (t / "run-gros").mkdir()
    env = {**s["env"], "GROS_RUN": str(t / "run-gros")}

    def agora():
        r = subprocess.run([t / "bin" / "gros", "mode", "status", "--json"], env=env, capture_output=True, text=True, timeout=60)
        return json.loads(r.stdout)["modo"], (t / "perfil").read_text().strip()
    cl = s["abrir"](GROS_RUN=env["GROS_RUN"])
    assert agora() == ("normal", "balanced")
    d = ok(cl.chamar("sistema_modo", {"modo": "ros", "motivo": "vou simular"}))
    assert (d["de"], d["para"]) == ("normal", "ros") and agora() == ("ros", "performance")
    ident = "ag-" + mudancas(s)[-1]["id"]
    mostra = ok(cl.chamar("mudancas_mostrar", {"id": ident}))["desfazer"]
    assert mostra["pode"] is True and mostra["comando_do_dono"] == f"gros changes undo {ident}" and "ferramenta" not in mostra
    cod, out = com_tty({"env": env}, ["undo", ident], "nao\n")
    assert cod != 0 and agora() == ("ros", "performance"), out              # sem o SIM, fica como está
    (s["etc"] / "agent.disabled").write_text("")                            # com o agente parado o dono também desfaz
    cod, out = com_tty({"env": env}, ["undo", ident], "SIM\n")
    assert cod == 0 and "desfeito" in out and agora() == ("normal", "balanced"), out
    assert mudancas(s)[-1]["resumo"].startswith(f"desfez {ident}")


@pytest.mark.parametrize("nivel", ["1", "2", "3"])
@pytest.mark.parametrize("acao,verbo", [("suspender", "suspend"), ("reiniciar", "reboot"), ("desligar", "poweroff")])
def test_sem_o_clique_o_pc_nao_desliga(s, nivel, acao, verbo):
    (s["etc"] / "agent.level").write_text(nivel + "\n")
    def janela(codigo):                                          # o ambiente da janela é filtrado: nada passa por variável
        _escrever(s["t"] / "kdialog", f'echo "$*" >> "{s["t"]}/kdialog.log"; exit {codigo}')
    janela(1)
    assert "disse não" in erro(s["abrir"](DISPLAY=":0").chamar("sistema_energia", {"acao": acao}))
    sem_tela = erro(s["abrir"]().chamar("sistema_energia", {"acao": acao}))
    assert "pendência" in sem_tela and verbo not in log(s, "systemctl.log") and not mudancas(s)
    janela(0)
    d = ok(s["abrir"](DISPLAY=":0").chamar("sistema_energia", {"acao": acao, "motivo": "kernel novo"}))
    assert d["feito"] == acao and f"systemctl {verbo}" in log(s, "systemctl.log") and "kernel novo" in log(s, "kdialog.log")


def test_perfil_de_energia(s):
    cl = s["abrir"]()
    assert ok(cl.chamar("sistema_energia", {"acao": "perfil", "perfil": "desempenho"}))["era"] == "equilibrado"
    assert (s["t"] / "perfil").read_text() == "performance\n" and mudancas(s)[0]["anterior"] == {"perfil_de_energia": "balanced"}
    assert "não oferece" in erro(cl.chamar("sistema_energia", {"acao": "perfil", "perfil": "economia"}))
    assert "falta dizer" in erro(cl.chamar("sistema_energia", {"acao": "perfil"}))


# ====================================================================== o roteiro da VM, com os comandos falsos

def test_o_que_roda_dentro_da_vm_vai_ate_o_fim(s):
    """lab/vbox/mcp_sistema_dentro.py contra o servidor deste repositório: prova o roteiro, não o sistema."""
    t, raiz = s["t"], s["raiz"]
    (raiz / "usr" / "games").mkdir(parents=True)
    (raiz / "etc" / "gros").mkdir()
    _escrever(t / "bin" / "apt-get", APT.replace("exit 0", r'''case " $* " in *" install "*) touch "$GROS_RAIZ_TESTE/usr/games/sl"; for f in 7..8 7..0; do echo "+..... /usr/games/sl" > "$TESTE/faixas/$f"; done
  echo '{"root":[{"number":7,"type":"pre"},{"number":8,"type":"post","pre-number":7}]}' > "$TESTE/lista.json" ;; esac
exit 0'''))
    _escrever(t / "bin" / "snapper", SNAPPER.replace("done ;;", 'done; rm -f "$GROS_RAIZ_TESTE/usr/games/sl" ;;'))
    _escrever(t / "bin" / "dpkg-query", 'case "$*" in *-S*) echo "sl: /usr/games/sl" ;; *) exit 1 ;; esac')
    _escrever(t / "bin" / "systemd-analyze", 'grep -qr /nao/existe "$(dirname "$3")" && { echo "$3: ruim" >&2; exit 1; }; exit 0')
    (t / "robo.service").write_text("[Service]\nExecStart=/usr/bin/true\n")
    _escrever(t / "bin" / "systemctl", SYSTEMCTL.replace("robo.service*", "cron.service*"))
    faixa(s, "42..0", "+..... /etc/gros/prova-k26")
    _escrever(t / "bin" / "gros", r'''case "$*" in "mode status --json") printf '{"modo":"%s"}' "$(cat "$TESTE/modo" 2>/dev/null || echo normal)" ;;
  "mode is-not ros") [ "$(cat "$TESTE/modo" 2>/dev/null)" != ros ] ;; mode*) echo "$2" > "$TESTE/modo" ;;
  changes*) exec python3 "''' + str(RAIZ / "tools/gros/gros") + '''" "$@" ;; esac''')
    env = dict(s["env"], PROVA_RAIZ=str(raiz), PROVA_PASTA=os.getcwd(), PROVA_PASSO="0.3", GROS_GROS_CMD=str(t / "bin" / "gros"),
               PYTHONPATH=str(RAIZ / "tests"))
    r = subprocess.run([sys.executable, str(RAIZ / "lab/vbox/mcp_sistema_dentro.py"), "--maquina-descartavel", "--minutos", "1"],
                       env=env, capture_output=True, text=True, timeout=180)
    assert r.returncode == 0 and "FIM: tudo certo" in r.stdout, r.stdout + r.stderr
    assert r.stdout.count("  ok ") >= 20
    r = subprocess.run([sys.executable, str(RAIZ / "lab/vbox/mcp_sistema_dentro.py")], env=env, capture_output=True, text=True)
    assert r.returncode == 2                                              # sem a palavra mágica, não faz nada
