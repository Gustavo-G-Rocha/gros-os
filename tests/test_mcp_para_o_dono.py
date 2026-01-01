"""O comando que o gros-mcp entrega ao dono quando ele mesmo não pode fazer (ADR 0011, item 5): inteiro, e antes de pedir clique ou
mexer em algo. Enquanto o sudo do agente pede senha, isto é tudo o que uma ferramenta de root faz."""
import os

import pytest

from test_mcp import MENSAGENS_DO_SUDO, _escrever, amb, cli, log, mudancas, registros  # noqa: F401
from test_mcp_admin import FIXO, adm, http_local  # noqa: F401
from test_mcp_base import base  # noqa: F401
from test_mcp_hardware import bancada, criar  # noqa: F401
from test_mcp_sistema import faixa, s  # noqa: F401

pytestmark = pytest.mark.skipif(os.name != "posix", reason="o gros-mcp é para Linux")
SENHA = {"SUDO_SENHA": MENSAGENS_DO_SUDO[0]}
com_sudo = pytest.mark.skipif(getattr(os, "geteuid", lambda: 0)() == 0, reason="como root o sudo não entra")
EU = pytest.importorskip("pwd").getpwuid(os.getuid()).pw_name
MODIFICA = "sudo nmcli connection modify u-1 "
SOBE = "sudo nmcli -w 30 connection up u-1"
COMO_POSTGRES = "sudo runuser -u postgres -- "


def comando(r):
    assert r["isError"] is True, r
    texto = r["content"][0]["text"]
    assert r["structuredContent"]["comando_para_o_dono"] in texto and texto.endswith("[nada mudou]"), texto
    return r["structuredContent"]["comando_para_o_dono"]


@com_sudo
@pytest.mark.parametrize("ferramenta, args, esperado", [
    ("rede_configurar", FIXO, MODIFICA + "ipv4.addresses 192.168.0.50/24 ipv4.gateway 192.168.0.1 ipv4.method manual ipv4.dns 192.168.0.1 && " + SOBE),
    ("rede_configurar", {"acao": "dhcp", "conexao": "casa"},
     MODIFICA + "ipv4.method auto ipv4.gateway '' ipv4.addresses '' ipv4.dns '' ipv4.ignore-auto-dns no && " + SOBE),
    ("rede_configurar", {"acao": "porta_abrir", "porta": 8080},
     "sudo ufw allow proto tcp from 10.0.2.0/24 to any port 8080 comment gros-mcp"),
    ("agente_rotina", {"acao": "pausar", "rotina": "saude-diaria"},
     "sudo systemctl stop gros-agent-saude-diaria.timer && sudo systemctl mask gros-agent-saude-diaria.timer"),
    ("dev_banco", {"acao": "criar", "nome": "loja"},
     f"gros svc start postgres; {COMO_POSTGRES}createuser --no-superuser --no-createdb --no-createrole {EU}; {COMO_POSTGRES}createdb -O {EU} loja"),
    ("dev_banco", {"acao": "desligar"}, "gros svc stop postgres"),
    ("dev_banco", {"acao": "listar"}, "gros svc status postgres")])
def test_o_comando_do_dono_faz_o_trabalho_inteiro(adm, ferramenta, args, esperado):
    """Antes ia só o primeiro passo: `busctl … CheckpointCreate`, que não muda rede nenhuma, ou `systemctl stop` sem o mask."""
    c = adm["abrir"](**SENHA, **adm["dono"]("sim"))
    assert comando(c.chamar(ferramenta, args)) == esperado
    assert not log(adm, "kdialog.log"), "pediu o clique para algo que não ia acontecer"
    assert not log(adm, "nmcli.log").count("busctl") and not log(adm, "snaps.log") and not registros(adm)


@com_sudo
def test_voltar_a_hora_da_rotina_entrega_tudo(adm):
    arq = adm["t"] / "etc-systemd/gros-agent-saude-diaria.timer.d/50-gros-horario.conf"
    arq.parent.mkdir()
    arq.write_text("# hora: 03:45\n")
    r = adm["abrir"](**SENHA).chamar("agente_rotina", {"acao": "horario", "rotina": "saude-diaria", "hora": "padrao"})
    assert comando(r) == f"sudo rm -f -- {arq} && sudo systemctl daemon-reload && sudo systemctl restart gros-agent-saude-diaria.timer"
    assert arq.exists()


@com_sudo
def test_apagar_banco_so_entrega_o_comando_do_que_saiu_daqui(adm):
    c = adm["abrir"]()
    assert not c.chamar("dev_banco", {"acao": "criar", "nome": "loja"})["isError"]
    c = adm["abrir"](**SENHA)
    r = c.chamar("dev_banco", {"acao": "apagar", "nome": "dodono"})
    assert "não foi criado por aqui" in r["content"][0]["text"] and "dropdb" not in r["content"][0]["text"]
    assert comando(c.chamar("dev_banco", {"acao": "apagar", "nome": "loja"})) == f"gros svc start postgres && {COMO_POSTGRES}dropdb loja"


@com_sudo
def test_tirar_regra_de_porta_serial_entrega_tudo(bancada):
    bancada["ligar"]()
    assert not criar(bancada["abrir"](), bancada)["isError"]
    arq = bancada["t"] / "udev/99-gros-lidar.rules"
    r = bancada["abrir"](**SENHA).chamar("hw_udev_regra", {"acao": "remover", "nome": "lidar"})
    assert comando(r) == f"sudo rm -f -- {arq} && sudo udevadm control --reload && sudo udevadm trigger" and arq.exists()


@com_sudo
def test_desfazer_alguns_arquivos_entrega_a_lista(s):
    for f in ("10..11", "10..0"):
        faixa(s, f, "c..... /etc/robo.json", "c..... /etc/meu arquivo.conf")
    r = s["abrir"](**SENHA).chamar("snapshot_desfazer", {"antes": 10, "depois": 11, "arquivos": ["/etc/robo.json", "/etc/meu arquivo.conf"]})
    assert comando(r) == "sudo snapper -c root undochange 10..11 '/etc/meu arquivo.conf' /etc/robo.json"


@pytest.mark.parametrize("pedido, sai, esperado", [
    ("blender", "blender gros-eng-cad gros-full", "sudo apt-mark manual freecad gros-core gros-desktop && sudo apt remove blender"),
    ("gros-eng-cad", "gros-eng-cad gros-full", "gros remove eng-cad")])
def test_tirar_programa_da_edicao_diz_como(cli, amb, pedido, sai, esperado):
    """Na Full, tirar qualquer programa dela leva o gros-full junto, e a recusa não dizia mais nada. Sem o `apt-mark`, o próximo
    `apt autoremove` levaria o resto da edição."""
    remocoes = "; ".join(f"echo 'Remv {p} [1.0]'" for p in sai.split())
    _escrever(amb["t"] / "bin" / "apt-get", f'echo "$*" >> "$TESTE/apt.log"; {remocoes}')
    _escrever(amb["t"] / "bin" / "dpkg-query", r'''case "$*" in
  *Depends*) printf 'gros-core (= 0.1.0), freecad, blender | blender-lts, python3:any, flatpak, \ngros-core (= 0.1.0), gros-desktop (= 0.1.0), gros-eng-cad (= 0.1.0), gros-agent (= 0.1.0)\n' ;;
  *) shift 2; for p in "$@"; do case "$p" in freecad|gros-core|gros-desktop) printf '%s\tinstalled\n' "$p" ;; gros-agent) printf '%s\tconfig-files\n' "$p" ;; esac; done; exit 1 ;;
esac''')
    r = cli.chamar("pacote_remover", {"pacotes": [pedido], "aceitar_remocoes": ["gros-full", "gros-eng-cad"]})
    assert comando(r) == esperado and "gros-full" in r["content"][0]["text"]
    assert all(" -s " in f" {l} " for l in log(amb, "apt.log").splitlines()) and not mudancas(amb)


def test_token_novo_do_github_nao_fica_no_registro(cli, amb):
    segredo = "github_pat_" + "11ABCDEFG0" * 8
    assert not cli.chamar("pacote_instalar", {"pacotes": ["htop"], "motivo": f"baixar com {segredo}"})["isError"]
    assert mudancas(amb)[0]["motivo"] == "baixar com ***"
    assert not [p for p in amb["t"].rglob("*") if p.is_file() and segredo in p.read_text(errors="replace")]
