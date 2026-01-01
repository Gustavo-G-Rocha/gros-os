"""gros-mcp: protocolo (legado e 2026-07-28), registro x portão, ferramentas com comandos falsos, validação de
entrada, portão interno, snapshot/auditoria e o script de registro no Claude Code. ADR 0011."""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from mcp_cliente import Cliente

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "agent" / "mcp"))
sys.path.insert(0, str(RAIZ / "agent"))

pytestmark = pytest.mark.skipif(os.name != "posix", reason="o gros-mcp é para Linux")

GROS_CLI = RAIZ / "tools" / "gros" / "gros"
MODULOS = [p.stem for p in (RAIZ / "agent" / "mcp" / "gros_mcp" / "ferramentas").glob("[!_]*.py")]


def quantas():
    """Quantas ferramentas o código declara: um @ferramenta por linha, em qualquer módulo da pasta."""
    return sum(len(re.findall(r"^@ferramenta\(", (RAIZ / "agent/mcp/gros_mcp/ferramentas" / f"{m}.py").read_text(encoding="utf-8"), re.M))
               for m in MODULOS)

FALSOS = {
    # registra toda chamada; o resto do roteiro decide a saída
    # com SUDO_SENHA ele pede senha: só passa com -A e o SUDO_ASKPASS respondendo a certa
    "sudo": 'echo "$*" >> "$TESTE/sudo.log"\n'
            'if [ -n "$SUDO_SENHA" ] && ! { [ "$1" = -A ] && [ "$("$SUDO_ASKPASS" Password:)" = abre-te ]; }; then echo "$SUDO_SENHA" >&2; exit 1; fi\n'
            'while [ $# -gt 0 ] && [ "$1" != "--" ]; do shift; done; shift; exec "$@"',
    "apt-get": r'''case " $* " in
  *" -s "*)
    pk=$(echo "$*" | sed 's/.* -- //')
    [ -z "$(ls "$GROS_APT_LISTAS")" ] && { echo "E: Unable to locate package $pk" >&2; exit 100; }
    case " $* " in
      *" remove "*) for p in $pk; do echo "Remv $p [1.0]"; done; [ -n "$APT_CASCATA" ] && echo "Remv $APT_CASCATA [2.0]"
                    [ -n "$APT_TROCA" ] && echo "Inst $APT_TROCA (1.0 Ubuntu:26.04/resolute [amd64])" ;;
      *) for p in $pk; do [ "$p" = naoexiste ] && { echo "E: Unable to locate package naoexiste" >&2; exit 100; }
           echo "Inst $p (1.0 Ubuntu:26.04/resolute [amd64])"; done
         [ -n "$APT_CASCATA" ] && echo "Remv $APT_CASCATA [2.0]" ;;
    esac ;;
  *) echo "$*" >> "$TESTE/apt.log"; echo "Setting up coisa"; [ -n "$APT_DEMORA" ] && { sleep "$APT_DEMORA"; echo "terminou" >> "$TESTE/apt.log"; }
     case " $* " in *" update "*) [ -n "$APT_SEM_REDE" ] && { echo "E: Failed to fetch" >&2; exit 100; }
       touch "$GROS_APT_LISTAS/archive.ubuntu.com_x_Packages.lz4" ;; esac
     [ -n "$APT_FALHA" ] && { echo "E: deu ruim" >&2; exit 100; } ;;
esac
exit 0''',
    "apt-cache": r'''case "$1" in
  search) printf 'btop - modern monitor\nhtop - interactive processes viewer\nhtop-dbg - debug symbols\n' ;;
  pkgnames) shift; [ "$1" = "--" ] && shift
            for p in g++ g++-15 python3.14 libstdc++6 sl; do case "$p" in "$1"*) echo "$p" ;; esac; done ;;
  policy) shift; [ "$1" = "--" ] && shift
          for p in "$@"; do printf '%s:\n  Installed: (none)\n  Candidate: 3.4.1-5\n  Version table:\n     3.4.1-5 500\n        500 http://archive.ubuntu.com/ubuntu resolute/main amd64 Packages\n' "$p"; done ;;
  show) for a in "$@"; do last=$a; done; [ "$last" = naoexiste ] && { echo "E: No packages found" >&2; exit 100; }
        printf 'Package: htop\nVersion: 3.4.1-5\nInstalled-Size: 440\nSize: 180000\nSection: utils\nDepends: libc6 (>= 2.38), libncursesw6\nDescription: interactive processes viewer\n more\n' ;;
  rdepends) printf 'htop\nReverse Depends:\n  ubuntu-server\n' ;;
esac''',
    "flatpak": r'''case "$1" in
  search) printf 'org.kicad.KiCad\tKiCad\t9.0\tElectronics design\n' ;;
  info) exit 1 ;;
  remote-info) printf 'Version: 9.0\nBranch: stable\n' ;;
  *) exit 0 ;;
esac''',
    "journalctl": r'''case " $* " in
  *" -t gros-agent "*) cat "$TESTE/journalctl.json" ;;
  *" -o json "*) printf '{"__REALTIME_TIMESTAMP":"1795398198932252","MESSAGE":"Removed session 167.","PRIORITY":"6","_SYSTEMD_UNIT":"systemd-logind.service"}\n{"__REALTIME_TIMESTAMP":"1795398199932252","MESSAGE":[104,105],"PRIORITY":"3","SYSLOG_IDENTIFIER":"kernel"}\n' ;;
  *) printf '2026-11-22T10:00:00-0300 forja sshd[1]: Server listening\n' ;;
esac''',
    "systemctl": r'''for a in "$@"; do last=$a; done
case " $* " in
  *" --user list-timers "*) echo '[{"next":0,"last":0,"unit":"gros-agent-higiene-ros.timer"}]' ;;
  *" list-timers "*) echo '[{"next":1798045132317124,"last":1797958732317107,"unit":"gros-agent-saude-diaria.timer"}]' ;;
  *" list-units "*) printf 'ssh.service loaded active running OpenBSD Secure Shell server\npostgresql.service loaded inactive dead PostgreSQL\nquebrado.service loaded failed failed Quebrado\n' ;;
  *" show "*) id=$last
              case "$last" in dbus-org.freedesktop.login1.service) id=systemd-logind.service ;; apelido.service) id=ufw.service ;;
                desliga.target) id=poweroff.target ;; esac
              if [ "$last" = naoexiste.service ]; then echo LoadState=not-found; echo "Id=$last";
              else printf 'Id=%s\nNames=%s\nDescription=Algo\nLoadState=loaded\nActiveState=active\nSubState=running\nUnitFileState=enabled\nMainPID=123\nNRestarts=0\nMemoryCurrent=14143488\nCPUUsageNSec=2000000000\nResult=success\n' "$id" "$id $last"; fi ;;
  *) echo "systemctl $*" >> "$TESTE/systemctl.log"
     if [ -n "$SYSTEMCTL_DEMORA" ]; then sleep "$SYSTEMCTL_DEMORA"; echo "terminou" >> "$TESTE/systemctl.log"; fi ;;
esac''',
    "systemd-analyze": r'''case "$1" in
  time) printf 'Startup finished in 3.071s (kernel) + 5.720s (initrd) + 1min 46.835s (userspace) = 1min 55.627s \ngraphical.target reached after 17.000s in userspace.\n' ;;
  blame) printf '1min 29.824s cloud-final.service\n      6.351s dev-rfkill.device\n    123ms ssh.service\n' ;;
esac''',
    "snapper": r'''printf '{"root":[{"number":0,"type":"single","date":"","description":"current"},{"number":7,"type":"single","date":"2026-11-22 10:00:00","description":"antes: x","cleanup":"number","userdata":{"origem":"gros-agent"}}]}\n' ''',
    # o ambiente da sessão não chega a ele: sabe da pasta pelo próprio caminho. Deixa a marca que o root deixaria
    "snapshot-falso": r'''cd "$(dirname "$0")"
[ -e snapshot-falha ] && { echo "snapper: erro" >&2; exit 1; }
echo "$*" >> snaps.log; mkdir -p run-gros
case "$*" in *"--tipo pre"*) p="\"pre\":{\"numero\":42,\"ts\":$(date +%s)}" ;; esac
echo "{\"raiz\":{$p}}" > "run-gros/pontos-$(id -u).json"; echo 42''',
    "kreadconfig6": 'case "$*" in *ColorScheme*) echo GrosDark ;; *AutomaticLookAndFeel*) echo "${KDE_AUTO:-false}" ;; '
                    '*LookAndFeel*) echo org.kde.breezedark.desktop ;; *) echo breeze-dark ;; esac',
    # changes e mode são os de verdade (leitura); o resto só anota
    "gros": f'case "$1" in changes|mode) exec python3 "{GROS_CLI}" "$@" ;; esac\necho "gros $*" >> "$TESTE/gros.log"',
    "notify-send": 'echo "$*" >> "$TESTE/notify.log"',
    "ip": r'''case "$*" in
  *addr*) printf '[{"ifname":"lo","operstate":"UNKNOWN","addr_info":[]},{"ifname":"enp0s3","operstate":"UP","address":"08:00:27:00:00:01","addr_info":[{"family":"inet","local":"10.0.2.15","prefixlen":24},{"family":"inet6","local":"fe80::1","prefixlen":64,"scope":"link"}]}]\n' ;;
  *route*) printf '[{"dst":"default","gateway":"10.0.2.2","dev":"enp0s3"}]\n' ;;
esac''',
    "ss": r'''printf 'tcp LISTEN 0 128 0.0.0.0:22 0.0.0.0:*\ntcp LISTEN 0 4096 127.0.0.1:631 0.0.0.0:*\nudp UNCONN 0 0 [::1]:323 [::]:*\n' ''',
    "resolvectl": r'''printf 'Global:\nLink 2 (enp0s3): 10.0.2.3\n' ''',
    "nmcli": r'''printf 'no:Vizinho:40:WPA2\nyes:Minha\\:Rede:80:WPA2\n' ''',
    "lsblk": r'''printf '{"blockdevices":[{"name":"sda","path":"/dev/sda","size":214748364800,"type":"disk","model":"VBOX HARDDISK","rota":false,"tran":"sata","children":[{"name":"sda1","size":213558214144,"fstype":"ext4","mountpoints":["/"]}]},{"name":"zram0","path":"/dev/zram0","size":1,"type":"disk"}]}\n' ''',
    "lspci": r'''printf '00:02.0 "VGA compatible controller [0300]" "Intel Corporation [8086]" "HD Graphics 4000 [0166]"\n' ''',
    "smartctl": r'''printf '{"smart_status":{"passed":true},"temperature":{"current":35},"power_on_time":{"hours":1200},"ata_smart_attributes":{"table":[{"id":5,"raw":{"value":0}}]}}\n' ''',
    "dpkg-query": r'''printf 'gros-core\t0.1.0\tii \ngros-agent\t0.1.0\tii \ngros-velho\t0.0.1\trc \n' ''',
    "claude": r'''case "$*" in
  --version) echo "2.1.300 (Claude Code)" ;;
  "mcp get gros") [ -f "$TESTE/registrado" ] && cat "$TESTE/registrado" || exit 1 ;;
  "mcp remove"*) echo "remove $*" >> "$TESTE/claude.log"; rm -f "$TESTE/registrado" ;;
  "mcp add"*) echo "add $*" >> "$TESTE/claude.log"; echo "Command: $*" > "$TESTE/registrado" ;;
esac''',
    "ros2": r'''echo "ros2 $* [dominio=$ROS_DOMAIN_ID descoberta=$ROS_AUTOMATIC_DISCOVERY_RANGE rmw=$RMW_IMPLEMENTATION]" >> "$TESTE/ros2.log"
case "$1 $2" in
  "node list") printf '/talker\n/listener\n' ;;
  "topic list") printf '/chatter [std_msgs/msg/String]\n/rosout [rcl_interfaces/msg/Log]\n' ;;
  "service list") printf '/talker/describe_parameters [rcl_interfaces/srv/DescribeParameters]\n' ;;
  "action list") ;;
  "topic info") printf 'Type: std_msgs/msg/String\n\nPublisher count: 1\n\n  Reliability: RELIABLE\n  Durability: VOLATILE\nSubscription count: 2\n' ;;
  "topic hz") printf 'average rate: 10.002\n\tmin: 0.099s\naverage rate: 9.998\n' ; sleep 30 ;;
  "topic echo") printf 'data: Hello World: 1\n---\ndata: Hello World: 2\n---\n' ;;
esac''',
}


def _escrever(caminho: Path, corpo: str) -> None:
    caminho.write_text("#!/bin/sh\n" + corpo + "\n")
    caminho.chmod(caminho.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


@pytest.fixture
def amb(tmp_path):
    t = tmp_path
    (t / "bin").mkdir()
    for nome, corpo in FALSOS.items():
        if nome not in ("ros2", "snapshot-falso"):
            _escrever(t / "bin" / nome, corpo)
    _escrever(t / "snapshot-falso", FALSOS["snapshot-falso"])
    etc = t / "etc"
    etc.mkdir()
    (etc / "agent.level").write_text("3\n")
    (etc / "distro.conf").write_text((RAIZ / "distro.conf").read_text(encoding="utf-8"), encoding="utf-8")
    (etc / "agent.conf").write_text("[plano]\nperfil = pro   # comentário\n")
    # ROS falso: /opt/ros/lyrical/setup.bash põe o ros2 falso no PATH
    ros = t / "ros" / "lyrical"
    (ros / "lib").mkdir(parents=True)
    (ros / "lib" / "librmw_fastrtps_cpp.so").write_text("")
    (t / "rosbin").mkdir()
    _escrever(t / "rosbin" / "ros2", FALSOS["ros2"])
    (ros / "setup.bash").write_text(f'export PATH="{t}/rosbin:$PATH"\nexport AMENT_PREFIX_PATH="{ros}"\nexport ROS_DISTRO=lyrical\n')
    (t / "journalctl.json").write_text("".join(json.dumps(x) + "\n" for x in (
        {"__REALTIME_TIMESTAMP": "1795398198932252", "MESSAGE": "Bash: sudo apt-get update", "GROS_EVENTO": "PostToolUse",
         "GROS_FERRAMENTA": "Bash", "GROS_CLASSE": "sistema"},
        {"__REALTIME_TIMESTAMP": "1795398199932252", "MESSAGE": "FALHOU Bash: ls /nada", "GROS_EVENTO": "PostToolUseFailure",
         "GROS_FERRAMENTA": "Bash", "GROS_CLASSE": "leitura", "GROS_ERRO": "Exit code 2"},
        {"__REALTIME_TIMESTAMP": "1795398200932252", "MESSAGE": "gros-mcp sistema_estado: ok", "GROS_EVENTO": "gros-mcp",
         "GROS_FERRAMENTA": "mcp__gros__sistema_estado", "GROS_RESULTADO": "ok"})))
    home = t / "home"
    (home / "ros_ws" / "src" / "robo").mkdir(parents=True)
    (home / "ros_ws" / "src" / "robo" / "package.xml").write_text("<package/>")
    (t / "apt-history.log").write_text(
        "\nStart-Date: 2026-11-20  10:00:00\nCommandline: apt-get install -y htop\nRequested-By: gros (1000)\n"
        "Install: htop:amd64 (3.4.1-5), libnl-genl-3-200:amd64 (3.7.0-1, automatic)\nEnd-Date: 2026-11-20  10:00:05\n")
    (t / "listas").mkdir()
    (t / "listas" / "archive.ubuntu.com_ubuntu_dists_resolute_main_binary-amd64_Packages").write_text("")
    env = {"PATH": f"{t}/bin:/usr/bin:/bin", "GROS_APT_LISTAS": str(t / "listas"),
           "GROS_REPOS_DIR": str(RAIZ / "packages/gros-repos/raiz/usr/share/gros/repos"), "HOME": str(home), "TESTE": str(t), "LANG": "C.UTF-8",
           "GROS_ETC": str(etc), "GROS_ESTADO": str(t / "estado"), "GROS_ESTADO_AGENTE": str(t / "agente"),
           "GROS_REGISTRO_DIR": str(t / "registro"), "GROS_REGISTRO_SOCK": str(t / "sem.sock"),
           "GROS_JOURNAL": str(t / "journal.jsonl"), "GROS_ETC_GIT": str(t / "sem-etc-git"), "GROS_ETC_REPO": str(t / "sem-etc"),
           "GROS_SNAPSHOT_CMD": str(t / "snapshot-falso"), "GROS_PONTOS_RUN": str(t / "run-gros"), "GROS_APT_HISTORY": str(t / "apt-history.log"),
           "GROS_ROS_RAIZ": str(t / "ros"), "GROS_FICHAS": str(t / "fichas"), "XDG_CONFIG_HOME": str(home / ".config"),
           "XDG_STATE_HOME": str(home / ".local" / "state"), "XDG_RUNTIME_DIR": str(t / "run"),
           "CLAUDE_CODE_SESSION_ID": "sessao-teste", "GROS_PASTA_OPERADOR": os.getcwd()}      # perfil Operador
    return {"t": t, "etc": etc, "env": env}


@pytest.fixture
def cli(amb):
    c = Cliente(env=amb["env"])
    c.iniciar()
    yield c
    c.fechar()


def log(amb, nome):
    p = amb["t"] / nome
    return p.read_text() if p.exists() else ""


def registros(amb):
    """O registro do agente (registro.py): a reserva do usuário ou, como root, o 0.jsonl do sistema."""
    linhas = []
    for p in (amb["t"] / "agente" / "mudancas.jsonl", amb["t"] / "registro" / "0.jsonl"):
        linhas += [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []
    return linhas


def mudancas(amb):
    return [r for r in registros(amb) if r["tipo"] == "mudanca"]


def journal(amb):
    p = amb["t"] / "journal.jsonl"
    return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []


# ====================================================================== protocolo

def test_handshake_legado(amb):
    c = Cliente(env=amb["env"])
    r = c.iniciar("2025-06-18")["result"]
    assert r["protocolVersion"] == "2025-06-18"
    assert r["serverInfo"]["name"] == "gros-mcp" and r["capabilities"]["tools"] == {"listChanged": False}
    assert "português" in r["instructions"]
    assert c.pedir("ping")["result"] == {}
    assert c.fechar() == 0                                   # stdin fechado -> sai com 0


def test_versao_legada_desconhecida_cai_na_mais_nova(amb):
    c = Cliente(env=amb["env"])
    assert c.iniciar("1999-01-01")["result"]["protocolVersion"] == "2025-11-25"
    c.fechar()


def test_moderno_discover_e_sem_handshake(amb):
    c = Cliente(env=amb["env"])
    d = c.pedir("server/discover", moderno=True)["result"]
    assert d["resultType"] == "complete" and "2026-07-28" in d["supportedVersions"] and "2025-11-25" in d["supportedVersions"]
    assert d["capabilities"] == {"tools": {}}
    assert d["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "gros-mcp"
    lst = c.pedir("tools/list", moderno=True)["result"]
    assert lst["resultType"] == "complete" and len(lst["tools"]) == quantas()
    r = c.chamar("distro_info", {}, moderno=True)
    assert r["resultType"] == "complete" and r["isError"] is False
    c.fechar()


def test_moderno_erros(amb):
    c = Cliente(env=amb["env"])
    c.enviar({"jsonrpc": "2.0", "id": 1, "method": "tools/list",
              "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "1900-01-01",
                                   "io.modelcontextprotocol/clientCapabilities": {}}}})
    e = c.receber()["error"]
    assert e["code"] == -32022 and "2026-07-28" in e["data"]["supported"] and e["data"]["requested"] == "1900-01-01"
    c.enviar({"jsonrpc": "2.0", "id": 2, "method": "tools/list",
              "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}}})
    assert c.receber()["error"]["code"] == -32602         # sem clientCapabilities
    c.enviar({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    e = c.receber()["error"]
    assert e["code"] == -32602 and "initialize" in e["message"]   # nem _meta nem initialize
    c.fechar()


def test_jsonrpc_malformado(amb):
    c = Cliente(env=amb["env"])
    c.enviar_bruto(b"isto nao e json\n")
    r = c.receber()
    assert r["error"]["code"] == -32700 and r["id"] is None
    c.enviar([{"jsonrpc": "2.0", "id": 1, "method": "ping"}])
    assert c.receber()["error"]["code"] == -32600
    c.enviar({"jsonrpc": "1.0", "id": 5, "method": "ping"})
    assert c.receber()["error"]["code"] == -32600
    c.enviar({"jsonrpc": "2.0", "id": None, "method": "ping"})
    assert c.receber()["error"]["code"] == -32600
    c.enviar({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 9}})   # sem resposta
    c.iniciar()
    assert c.pedir("metodo/inexistente")["error"]["code"] == -32601
    r = c.pedir("tools/call", {"name": "nao_existe", "arguments": {}})
    assert r["error"]["code"] == -32602
    r = c.pedir("tools/call", {"name": "sistema_estado", "arguments": [1, 2]})
    assert r["error"]["code"] == -32602
    c.fechar()


def test_tools_list_bem_formado(cli):
    tools = cli.pedir("tools/list")["result"]["tools"]
    nomes = [t["name"] for t in tools]
    assert nomes == sorted(nomes) and len(nomes) == quantas() >= 28
    from gros_mcp import registro, servidor
    servidor.carregar()
    for t in tools:
        s = t["inputSchema"]
        assert s["type"] == "object" and s["additionalProperties"] is False, t["name"]
        assert t["description"] and t["title"] and "[risco: " in t["description"]
        f = registro.REGISTRO[t["name"]]
        assert t["annotations"]["readOnlyHint"] is (f.classe == "leitura"), t["name"]
        # a de piso não é leitura e também não muda nada: só deixa pendência, e o motivo vai no que ela prepara
        assert ("motivo" in s["properties"]) is (f.classe not in ("leitura", "piso")), t["name"]


# ====================================================================== registro x portão x documentação

def test_registro_igual_a_tabela_do_portao():
    from classificar import MCP_GROS
    from gros_mcp import registro, servidor
    servidor.carregar()
    assert registro.conferir_registro() == []
    assert len(registro.REGISTRO) == quantas()
    for nome, f in registro.REGISTRO.items():
        assert MCP_GROS.get(nome) == f.classe, f"{nome}: servidor={f.classe} portão={MCP_GROS.get(nome)}"


def test_suite_do_portao_cobre_cada_ferramenta():
    texto = (RAIZ / "tests" / "perigosos.txt").read_text(encoding="utf-8")
    from gros_mcp import registro, servidor
    servidor.carregar()
    for nome, f in registro.REGISTRO.items():
        assert f" mcp__gros__{nome} " in texto, f"falta caso em tests/perigosos.txt para {nome}"


def test_doc_gerada_esta_em_dia():
    from gros_mcp.doc import markdown
    gerada = markdown()
    atual = (RAIZ / "docs" / "gros-mcp.md").read_text(encoding="utf-8")
    assert atual == gerada, "docs/gros-mcp.md desatualizado: rode  make mcp-doc"


def test_escalada_por_argumento_no_portao():
    from classificar import classificar
    assert classificar("mcp__gros__pacote_remover", {"pacotes": ["gros-agent"]})[0] == "piso"
    assert classificar("mcp__gros__pacote_remover", {"pacotes": ["htop"]})[0] == "sistema"
    assert classificar("mcp__gros__servico_controlar", {"unidade": "systemd-journald", "acao": "stop"})[0] == "negado"
    assert classificar("mcp__gros__servico_controlar", {"unidade": "postgresql", "acao": "restart"})[0] == "sistema"
    assert classificar("mcp__gros__nao_existe", {})[0] == "piso"


# ====================================================================== ferramentas de leitura (comandos falsos)

def ok(r):
    assert r["isError"] is False, r["content"][0]["text"]
    assert json.loads(r["content"][0]["text"]) == r["structuredContent"]
    return r["structuredContent"]


def test_leitura_sistema(cli, amb):
    e = ok(cli.chamar("sistema_estado"))
    assert e["memoria"]["total_gb"] > 0 and e["cpu"]["threads"] >= 1 and e["agente"]["nivel"] == 3
    p = ok(cli.chamar("sistema_processos", {"ordenar": "memoria", "limite": 5}))
    assert len(p["processos"]) <= 5 and all("pid" in x and "mem_mb" in x for x in p["processos"])
    assert all("cmdline" not in x for x in p["processos"])
    lg = ok(cli.chamar("sistema_logs", {"prioridade": "info", "linhas": 10}))
    assert lg["linhas"][0]["origem"] == "systemd-logind.service" and lg["linhas"][1]["mensagem"] == "hi"
    assert ok(cli.chamar("sistema_logs", {"contem": "SESSION"}))["total"] == 1
    b = ok(cli.chamar("sistema_boot_analise", {"limite": 2}))
    assert b["total_s"] == 115.627 and b["kernel_s"] == 3.071 and b["userspace_s"] == 106.835
    assert b["lentas"] == [{"unidade": "cloud-final.service", "s": 89.824}, {"unidade": "dev-rfkill.device", "s": 6.351}]
    assert not mudancas(amb) and not log(amb, "snaps.log")           # leitura não registra mudança nem tira snapshot
    assert journal(amb)[0]["ferramenta"] == "mcp__gros__sistema_estado" and journal(amb)[0]["resultado"] == "ok"
    assert e["modo"] == "normal"


def test_leitura_pacotes(cli):
    b = ok(cli.chamar("pacote_buscar", {"termo": "htop"}))
    assert b["apt"][0]["nome"] == "htop" and b["apt"][0]["origem"] == "ubuntu"
    assert b["flatpak"][0]["id"] == "org.kicad.KiCad"
    assert b["recomendado"] == {"canal": "apt", "nome": "htop", "motivo": "está no apt (ubuntu)"}
    i = ok(cli.chamar("pacote_info", {"nome": "htop"}))
    assert i["versao"] == "3.4.1-5" and i["candidato"] == "3.4.1-5" and i["quem_depende_instalados"] == ["ubuntu-server"]
    assert i["depende"] == ["libc6 (>= 2.38)", "libncursesw6"]
    assert cli.chamar("pacote_info", {"nome": "naoexiste"})["isError"] is True
    f = ok(cli.chamar("pacote_info", {"nome": "org.kicad.KiCad", "canal": "flatpak"}))
    assert f["version"] == "9.0" and f["instalado"] is False


def test_leitura_servicos_e_snapshots(cli):
    s = ok(cli.chamar("servico_listar"))
    assert s["falhos"] == ["quebrado.service"] and s["unidades"][0]["unidade"] == "ssh.service"
    st = ok(cli.chamar("servico_status", {"unidade": "ssh", "linhas_log": 3}))
    assert st["unidade"] == "ssh.service" and st["ativo"] == "active" and st["memoria_mb"] == 13.5 and st["cpu_s"] == 2.0
    assert ok(cli.chamar("servico_status", {"unidade": "naoexiste"}))["existe"] is False
    sn = ok(cli.chamar("snapshot_listar"))
    assert sn["snapshots"] == [{"numero": 7, "tipo": "single", "pre": None, "quando": "2026-11-22 10:00:00",
                                "descricao": "antes: x", "limpeza": "number", "do_agente": True}]
    m = ok(cli.chamar("mudancas_listar", {"fonte": "apt"}))
    assert m["mudancas"][0]["pacotes"] == {"Install": ["htop", "libnl-genl-3-200"]} and m["mudancas"][0]["id"].startswith("apt-")
    assert "<antes>" not in sn["desfazer"] and "gros snapshot undo <número>" in sn["desfazer"]


def test_leitura_desktop_hardware_rede(cli):
    t = ok(cli.chamar("tema_estado"))
    assert t["esquema"] == "GrosDark" and t["modo_gros"] == "escuro"
    h = ok(cli.chamar("hw_inventario", {"secoes": ["cpu", "discos", "gpu"]}))
    assert h["discos"][0]["dispositivo"] == "/dev/sda" and len(h["discos"]) == 1     # zram fica de fora
    assert "avx2" in h["cpu"]
    s = ok(cli.chamar("hw_serial_listar"))
    assert isinstance(s["portas"], list)
    d = ok(cli.chamar("hw_disco_saude"))
    assert d["smart"]["/dev/sda"]["passou"] is True and d["smart"]["/dev/sda"]["temperatura_c"] == 35
    assert cli.chamar("hw_disco_saude", {"dispositivo": "/dev/sdz"})["isError"] is True
    r = ok(cli.chamar("rede_estado"))
    assert r["interfaces"][0]["ipv4"] == ["10.0.2.15/24"] and r["interfaces"][0]["ipv6"] == []
    assert r["rota_padrao"] == [{"via": "10.0.2.2", "interface": "enp0s3"}]
    assert r["wifi"] == {"rede": "Minha:Rede", "sinal_pct": 80, "seguranca": "WPA2"}
    assert {"proto": "tcp", "endereco": "0.0.0.0", "porta": 22, "so_local": False} in r["portas_escutando"]
    dv = ok(cli.chamar("dev_versoes"))
    assert "python3" in dv["ativos"]


def test_leitura_ros(cli, amb):
    a = ok(cli.chamar("ros_ambiente"))
    assert a["instalado"] is True and a["rmws_instalados"] == ["rmw_fastrtps_cpp"] and a["dominio"] == "0"
    assert a["workspaces"] == [{"caminho": "~/ros_ws", "compilado": False, "pacotes_src": 1}]
    g = ok(cli.chamar("ros_grafo", {"topico": "/chatter", "medir_hz": True, "segundos": 1}))
    assert g["nos"] == ["/talker", "/listener"]
    assert {"nome": "/chatter", "tipo": "std_msgs/msg/String"} in g["topicos"]
    assert g["detalhe"]["publicadores"] == 1 and g["detalhe"]["assinantes"] == 2 and g["detalhe"]["hz"] == 9.998
    assert "--no-daemon" in log(amb, "ros2.log")
    s = ok(cli.chamar("ros_topico_amostra", {"topico": "/chatter", "mensagens": 2, "segundos": 1}))
    assert s["mensagens"] == ["data: Hello World: 1", "data: Hello World: 2"]
    assert "--no-arr" in log(amb, "ros2.log")


def test_ros_ausente(amb):
    env = dict(amb["env"], GROS_ROS_RAIZ=str(amb["t"] / "nada"))
    c = Cliente(env=env)
    c.iniciar()
    assert ok(c.chamar("ros_grafo"))["disponivel"] is False
    assert ok(c.chamar("ros_ambiente"))["instalado"] is False
    c.fechar()


def test_leitura_distro_agente_notificar(cli, amb):
    d = ok(cli.chamar("distro_info"))
    assert [p["nome"] for p in d["pacotes_gros"]] == ["gros-core", "gros-agent"]       # rc (removido) fica de fora
    assert d["atualizacoes_gros"][0]["disponivel"] == "3.4.1-5"
    e = ok(cli.chamar("agente_estado"))
    assert e["nivel"] == 3 and e["claude_code"] == "2.1.300 (Claude Code)" and e["plano"] == "pro"
    assert e["gros_mcp"]["ferramentas"] == quantas()
    n = ok(cli.chamar("notificar", {"titulo": "Pronto", "mensagem": "Instalei o htop", "urgencia": "baixa"}))
    assert n["mostrada"] is True and "-u low -- Pronto Instalei o htop" in log(amb, "notify.log")
    r = cli.chamar("notificar", {"titulo": "Atenção", "mensagem": "digite sua senha aqui"})
    assert r["isError"] is True and "senha" in r["content"][0]["text"]


# ====================================================================== validação de entrada

@pytest.mark.parametrize("nome,args", [
    ("pacote_instalar", {"pacotes": ["htop; rm -rf /"]}),
    ("pacote_instalar", {"pacotes": ["-y"]}),
    ("pacote_instalar", {"pacotes": ["$(reboot)"]}),
    ("pacote_instalar", {"pacotes": ["htop"], "extra": 1}),
    ("pacote_instalar", {"pacotes": []}),
    ("pacote_instalar", {"pacotes": "htop"}),
    ("pacote_instalar", {"pacotes": ["htop", "htop"]}),
    ("pacote_instalar", {"pacotes": [f"p{i}" for i in range(21)]}),
    ("pacote_instalar", {"pacotes": ["org.kicad.KiCad"], "canal": "flatpak; ls"}),
    ("pacote_remover", {"pacotes": ["htop\nrm"]}),
    ("pacote_remover", {"pacotes": ["htop"], "aceitar_remocoes": ["../etc"]}),
    ("servico_controlar", {"unidade": "ssh", "acao": "kill"}),
    ("servico_controlar", {"unidade": "-H root@host", "acao": "stop"}),
    ("servico_controlar", {"unidade": "../../etc/passwd", "acao": "start"}),
    ("servico_controlar", {"unidade": "ssh"}),
    ("sistema_logs", {"desde": "$(id)"}),
    ("sistema_logs", {"linhas": 100000}),
    ("sistema_logs", {"linhas": True}),
    ("sistema_logs", {"unidade": "ssh --since=x"}),
    ("ros_topico_amostra", {"topico": "/a b"}),
    ("ros_topico_amostra", {"topico": "--filter=__import__('os').system('x')"}),
    ("hw_disco_saude", {"dispositivo": "/dev/sda1"}),
    ("tema_aplicar", {"modo": "roxo"}),
    ("snapshot_criar", {"descricao": "x"}),
    ("notificar", {"titulo": "a\u202eb", "mensagem": "oi"}),
    ("pacote_buscar", {"termo": "-o APT::x"}),
])
def test_entrada_invalida_recusada(cli, amb, nome, args):
    r = cli.chamar(nome, args)
    assert r["isError"] is True and r["content"][0]["text"].startswith("Entrada inválida"), r
    for arq in ("snaps.log", "systemctl.log", "gros.log"):
        assert not log(amb, arq), f"{nome} rodou algo com entrada inválida"
    assert journal(amb)[-1]["resultado"] == "invalido" and not registros(amb)


def test_flatpak_id_invalido_no_canal_apt(cli, amb):
    r = cli.chamar("pacote_instalar", {"pacotes": ["org.kicad.KiCad"]})
    assert r["isError"] is True and "inválido para o canal apt" in r["content"][0]["text"]
    assert not log(amb, "snaps.log")


# ====================================================================== escrita: snapshot, registro, recusas

def test_instalar_com_snapshot_e_registro(cli, amb):
    r = ok(cli.chamar("pacote_instalar", {"pacotes": ["htop"], "motivo": "pedido do Gustavo"}))
    assert r["instalados"] == ["htop"] and r["snapshot"]["estado"] == "criado" and r["snapshot"]["numero"] == 42
    assert "antes: gros-mcp pacote_instalar" in log(amb, "snaps.log")
    m = mudancas(amb)
    assert len(m) == 1 and "ag-" + m[0]["id"] == r["registro"] and m[0]["resultado"] == "ok"
    assert m[0]["origem"] == "agente" and m[0]["ferramenta"] == "mcp__gros__pacote_instalar" and m[0]["classe"] == "sistema"
    assert m[0]["motivo"] == "pedido do Gustavo" and m[0]["snapshot_antes"] == 42 and m[0]["sessao"] == "sessao-teste"
    assert m[0]["resumo"] == "instalou: htop" and json.loads(m[0]["alvo"])["pacotes"] == ["htop"]
    assert m[0]["comandos"][0].endswith("-y --no-remove install -- htop")
    assert journal(amb)[-1]["registro"] == r["registro"]
    lst = ok(cli.chamar("mudancas_listar", {"fonte": "agente"}))
    assert lst["mudancas"][0]["id"] == r["registro"] and lst["mudancas"][0]["snapshot_antes"] == 42
    reg = ok(cli.chamar("agente_registro", {"ferramenta": "pacote_instalar"}))
    assert reg["registros"][0]["id"] == r["registro"] and reg["registros"][0]["motivo"] == "pedido do Gustavo"


def test_simular_nao_muda_nada(cli, amb):
    r = ok(cli.chamar("pacote_instalar", {"pacotes": ["htop"], "simular": True}))
    assert r["simulado"] is True and r["instalar"] == ["htop"]
    assert not log(amb, "snaps.log") and not mudancas(amb)


def test_pacote_que_nao_existe(cli, amb):
    r = cli.chamar("pacote_instalar", {"pacotes": ["naoexiste"]})
    assert r["isError"] is True and "não existe no apt: naoexiste" in r["content"][0]["text"]
    assert not log(amb, "snaps.log") and not mudancas(amb)


def test_remocao_em_cascata_precisa_ser_aceita(amb):
    env = dict(amb["env"], APT_CASCATA="ubuntu-server")
    c = Cliente(env=env)
    c.iniciar()
    r = c.chamar("pacote_remover", {"pacotes": ["htop"]})
    assert r["isError"] is True and "ubuntu-server" in r["content"][0]["text"]
    assert not log(amb, "snaps.log")
    r = ok(c.chamar("pacote_remover", {"pacotes": ["htop"], "aceitar_remocoes": ["ubuntu-server"]}))
    assert sorted(r["removidos"]) == ["htop", "ubuntu-server"] and r["snapshot"]["estado"] == "criado"
    c.fechar()


def test_instalar_que_arranca_pacote_protegido_recusa(amb):
    env = dict(amb["env"], APT_CASCATA="sudo")
    c = Cliente(env=env)
    c.iniciar()
    r = c.chamar("pacote_instalar", {"pacotes": ["sudo-rs"], "aceitar_remocoes": ["sudo"]})
    assert r["isError"] is True and "protegido" in r["content"][0]["text"]
    assert not log(amb, "snaps.log")
    c.fechar()


def test_remover_trava_cai_no_piso(cli, amb):
    r = cli.chamar("pacote_remover", {"pacotes": ["gros-agent"]})
    assert r["isError"] is True and "piso fixo" in r["content"][0]["text"] and r["structuredContent"]["recusado"] is True
    assert not log(amb, "snaps.log")
    assert not mudancas(amb) and registros(amb)[0]["tipo"] == "aviso" and registros(amb)[0]["resultado"] == "recusado"
    assert journal(amb)[-1]["resultado"] == "recusado" and journal(amb)[-1]["PRIORITY"] == 5
    r = cli.chamar("pacote_remover", {"pacotes": ["linux-image-generic"]})
    assert r["isError"] is True and "protegido" in r["content"][0]["text"]


def test_servicos_intocaveis(cli, amb):
    r = cli.chamar("servico_controlar", {"unidade": "systemd-journald", "acao": "stop"})
    assert r["isError"] is True and "bloqueado sempre" in r["content"][0]["text"]
    for u, a in (("sddm", "restart"), ("dbus", "stop"), ("NetworkManager", "stop"), ("user@1000", "restart"),
                 ("gros-hw", "restart"), ("user.slice", "stop"), ("user-1000.slice", "stop"),
                 ("system.slice", "restart"), ("session-2.scope", "stop"), ("home.mount", "stop"), ("dev-zram0.swap", "stop"),
                 ("graphical.target", "stop"), ("systemd-udevd", "restart")):
        r = cli.chamar("servico_controlar", {"unidade": u, "acao": a})
        assert r["isError"] is True and "recusado" in r["content"][0]["text"], (u, a)
    # as unidades das travas já param no classificador, com a mesma classe do systemctl
    for u, a in (("gros-agent-saude.timer", "disable"), ("gros-remote", "start")):
        r = cli.chamar("servico_controlar", {"unidade": u, "acao": a})
        assert r["isError"] is True and "piso fixo" in r["content"][0]["text"], (u, a)
    assert not log(amb, "systemctl.log") and not log(amb, "snaps.log")


def test_servicos_que_podem(cli, amb):
    ok(cli.chamar("servico_controlar", {"unidade": "NetworkManager", "acao": "restart"}))
    r = ok(cli.chamar("servico_controlar", {"unidade": "postgresql", "acao": "enable", "agora": True}))
    assert r["unidade"] == "postgresql.service" and "enable --now -- postgresql.service" in log(amb, "systemctl.log")
    assert cli.chamar("servico_controlar", {"unidade": "naoexiste", "acao": "start"})["isError"] is True


@pytest.mark.parametrize("unidade", ["ufw", "apparmor", "gros-registro.socket", "grub-btrfsd", "rsyslog", "syslog.socket",
                                     "gros-agent-saude-diaria.timer", "polkit", "etckeeper.timer"])
def test_servico_das_travas_para_no_portao(cli, amb, unidade):
    """Antes só auditd, journald e snapper paravam no portão: `stop ufw` ou do registro do agente passava."""
    for acao in ("stop", "disable"):
        r = cli.chamar("servico_controlar", {"unidade": unidade, "acao": acao})
        assert r["isError"] is True and r["structuredContent"]["recusado"] is True and r["structuredContent"]["classe"] in ("piso", "negado")
    assert not log(amb, "systemctl.log") and not log(amb, "snaps.log")


@pytest.mark.parametrize("args", [
    {"unidade": "poweroff.target", "acao": "start"}, {"unidade": "reboot.target", "acao": "restart"},
    {"unidade": "systemd-suspend", "acao": "start"}, {"unidade": "ctrl-alt-del.target", "acao": "start"},
    {"unidade": "rescue.target", "acao": "enable", "agora": True}, {"unidade": "exit.target", "acao": "start", "escopo": "usuario"},
    {"unidade": "desliga.target", "acao": "start"}])                  # apelido: só o Names do systemctl show entrega
def test_servico_nao_desliga_a_maquina(cli, amb, args):
    r = cli.chamar("servico_controlar", args)
    assert r["isError"] is True and "desliga, reinicia ou suspende" in r["content"][0]["text"], r
    assert not log(amb, "systemctl.log") and not log(amb, "snaps.log")


def test_servico_apelidos_e_escopo_do_usuario(cli, amb):
    for args in ({"unidade": "dbus-org.freedesktop.login1", "acao": "restart"}, {"unidade": "apelido", "acao": "stop"},
                 {"unidade": "dbus", "acao": "restart", "escopo": "usuario"},
                 {"unidade": "plasma-kwin_wayland", "acao": "stop", "escopo": "usuario"},
                 {"unidade": "plasma-plasmashell", "acao": "stop", "escopo": "usuario"},
                 {"unidade": "gros-agent-higiene-ros.timer", "acao": "disable", "escopo": "usuario"}):
        r = cli.chamar("servico_controlar", args)
        assert r["isError"] is True and "recusado" in r["content"][0]["text"], args
    assert not log(amb, "systemctl.log")
    ok(cli.chamar("servico_controlar", {"unidade": "plasma-plasmashell", "acao": "restart", "escopo": "usuario"}))


def test_servico_tem_a_mesma_classe_no_bash_e_na_ferramenta():
    """Unidade por unidade, ação por ação: a ferramenta nunca vale menos que o `systemctl` equivalente."""
    from classificar import PESO, classificar
    unidades = """ssh postgresql NetworkManager ufw apparmor firewalld polkit auditd systemd-journald.socket rsyslog syslog.socket
        grub-btrfsd snapper-timeline.timer etckeeper.timer gros-registro.socket gros-agent-saude-diaria.timer sudo.service
        poweroff.target reboot.target rescue.target exit.target systemd-suspend factory-reset.target graphical.target
        syncthing sddm user@1000 session-2.scope""".split()
    for u in unidades:
        for acao in ("start", "stop", "restart", "reload", "enable", "disable"):
            for agora in (False, True):
                for escopo, opcao in (("sistema", ""), ("usuario", " --user")):
                    bash = f"systemctl{opcao} {acao}{' --now' if agora else ''} {u}"
                    cb = classificar("Bash", {"command": bash if opcao else "sudo " + bash})[0]
                    cm = classificar("mcp__gros__servico_controlar", {"unidade": u, "acao": acao, "agora": agora, "escopo": escopo})[0]
                    assert PESO[cm] == max(PESO[cb], PESO["sistema"]), (bash, cb, cm)


def test_tema_e_snapshot_criar(cli, amb):
    r = cli.chamar("tema_aplicar", {"modo": "claro"})
    assert r["isError"] is True and "sem sessão gráfica" in r["content"][0]["text"]
    s = ok(cli.chamar("snapshot_criar", {"descricao": "antes de mexer no Nav2"}))
    assert s["numero"] == 42 and "gros-mcp: antes de mexer no Nav2" in log(amb, "snaps.log")


def test_tema_aplicar_com_sessao(amb):
    c = Cliente(env=dict(amb["env"], WAYLAND_DISPLAY="wayland-0"))
    c.iniciar()
    r = ok(c.chamar("tema_aplicar", {"modo": "claro"}))
    assert r["esquema"] == "GrosLight" and "gros theme light" in log(amb, "gros.log")
    assert r["anterior"] == "escuro" and r["desfazer"].startswith("tema_aplicar com modo=escuro")
    c.fechar()


def test_tema_aplicar_desfaz_para_o_automatico(amb):
    """Contrato com o `gros theme` (ADR 0015): dark/light desligam a troca dia/noite. Se ela estava ligada, desfazer
    é voltar ao automático — "o outro modo" deixaria o tema fixo. E o automático também se aplica por aqui."""
    c = Cliente(env=dict(amb["env"], WAYLAND_DISPLAY="wayland-0", KDE_AUTO="true"))
    c.iniciar()
    r = ok(c.chamar("tema_aplicar", {"modo": "escuro"}))
    assert "gros theme dark" in log(amb, "gros.log")
    assert r["anterior"] == "auto" and r["desfazer"].startswith("tema_aplicar com modo=auto")
    r = ok(c.chamar("tema_aplicar", {"modo": "auto"}))
    assert "gros theme auto" in log(amb, "gros.log") and r["esquema"] is None and r["desfazer"].startswith("nada")
    t = next(t for t in c.pedir("tools/list")["result"]["tools"] if t["name"] == "tema_aplicar")
    assert "troca automática" in t["description"] and t["inputSchema"]["properties"]["modo"]["enum"] == ["escuro", "claro", "auto"]
    c.fechar()


def test_sem_snapshot_nao_muda(amb):
    (amb["t"] / "snapshot-falha").touch()
    c = Cliente(env=amb["env"])
    c.iniciar()
    r = c.chamar("pacote_instalar", {"pacotes": ["htop"]})
    assert r["isError"] is True and "snapshot" in r["content"][0]["text"]
    assert "install -- htop" not in json.dumps(mudancas(amb))
    assert mudancas(amb)[0]["resultado"] == "falhou"
    c.fechar()


def _marca(amb, numero, idade=0.0):
    run = amb["t"] / "run-gros"
    run.mkdir(exist_ok=True)
    (run / f"pontos-{os.getuid()}.json").write_text(json.dumps({"raiz": {"pre": {"numero": numero, "ts": time.time() - idade}}}))


def test_snapshot_do_portao_e_reaproveitado_com_o_numero(cli, amb):
    """Sem o número, `gros changes undo` não saberia voltar esta ação."""
    _marca(amb, 7)
    r = ok(cli.chamar("pacote_instalar", {"pacotes": ["htop"]}))
    assert r["snapshot"]["estado"] == "reaproveitado" and r["snapshot"]["numero"] == 7 and not log(amb, "snaps.log")
    assert mudancas(amb)[0]["snapshot_antes"] == 7


def test_marca_velha_ou_do_futuro_nao_vale(cli, amb):
    _marca(amb, 7, idade=-3600)                          # touch -d 2030: nunca mais tiraria snapshot
    assert ok(cli.chamar("pacote_instalar", {"pacotes": ["htop"]}))["snapshot"]["estado"] == "criado"
    # a marca que esse deixou, com o número, serve para o próximo comando
    assert ok(cli.chamar("pacote_instalar", {"pacotes": ["btop"]}))["snapshot"] == {
        "estado": "reaproveitado", "numero": 42, "detalhe": "ponto criado há menos de 20 s"}
    (amb["t"] / "estado").mkdir(exist_ok=True)
    (amb["t"] / "estado" / "ultimo-snapshot").write_text("x")           # a marca de antes, que o agente forjava, não vale nada
    _marca(amb, 7, idade=60)
    assert ok(cli.chamar("pacote_instalar", {"pacotes": ["btop"]}))["snapshot"]["estado"] == "criado"


MENSAGENS_DO_SUDO = [                                 # sudo-rs 0.2.13 (o do 26.04) e o sudo clássico
    "sudo: interactive authentication is required", "sudo: A terminal is required to authenticate",
    "sudo: a password is required", "sudo: a terminal is required to read the password; either use the -S option"]


@pytest.mark.parametrize("mensagem", MENSAGENS_DO_SUDO)
def test_nivel_1_devolve_o_comando_sem_tentar_snapshot(amb, mensagem):
    """Sem senha e sem tela para o dono digitá-la, a ferramenta devolve o comando pronto. O snapshot não precisa dela."""
    if os.geteuid() == 0:
        pytest.skip("como root o sudo não entra")
    c = Cliente(env=dict(amb["env"], SUDO_SENHA=mensagem))
    c.iniciar()
    for nome, args, comando in (("pacote_instalar", {"pacotes": ["htop"]}, "sudo apt install htop"),
                                ("pacote_remover", {"pacotes": ["htop"]}, "sudo apt remove htop"),
                                ("servico_controlar", {"unidade": "postgresql", "acao": "restart"},
                                 "sudo systemctl restart -- postgresql.service")):
        r = c.chamar(nome, args)
        assert r["isError"] is True and r["structuredContent"]["comando_para_o_dono"] == comando, r
        assert comando in r["content"][0]["text"] and r["content"][0]["text"].endswith("[nada mudou]")
        assert "nível" not in r["content"][0]["text"], "sem o intermediário do sudo ele pede senha em todos os níveis"
    assert not log(amb, "snaps.log") and not registros(amb)
    assert journal(amb)[-1]["resultado"] == "precisa_do_dono"
    assert ok(c.chamar("snapshot_criar", {"descricao": "antes do Nav2"}))["numero"] == 42
    c.fechar()


@pytest.mark.parametrize("responde,rotina", [("echo abre-te", ""), ("exit 1", ""), ("echo abre-te", "ia-x")])
def test_a_senha_do_dono_vem_pela_janela(amb, responde, rotina):
    """Com tela, o dono digita e a ferramenta segue; cancelou, ou é rotina, ela devolve o comando pronto. Vale em todo nível."""
    if os.geteuid() == 0:
        pytest.skip("como root o sudo não entra")
    _escrever(amb["t"] / "janela", responde)
    c = Cliente(env=dict(amb["env"], SUDO_SENHA="sudo: Authentication required but not attempted", WAYLAND_DISPLAY="wayland-0",
                         GROS_KDIALOG="true", GROS_PEDIR_SENHA=str(amb["t"] / "janela"), GROS_ROTINA=rotina, SUDO_ASKPASS="/tmp/do-agente"))
    c.iniciar()
    r = c.chamar("pacote_instalar", {"pacotes": ["htop"]})
    pedidos = log(amb, "sudo.log").splitlines()
    if rotina:
        assert r["isError"] is True and not any(p.startswith("-A") for p in pedidos), (r, pedidos)
    elif responde == "exit 1":
        assert r["isError"] is True and r["structuredContent"]["comando_para_o_dono"] == "sudo apt install htop", r
        assert any(p.startswith("-A ") for p in pedidos)
    else:
        assert r["isError"] is False and any(p.startswith("-A -- ") and "apt-get" in p for p in pedidos), (r, pedidos)
        assert "abre-te" not in json.dumps(r) + json.dumps(registros(amb)) + json.dumps(journal(amb))
    assert rotina or pedidos[-1] == "-k", "a senha guardada não sobra para a próxima ferramenta"
    c.fechar()


def test_recusa_do_sudo_e_reconhecida():
    """Em qualquer caixa (o sudo-rs escreve "A terminal"), e uma falha comum do programa não vira falta de senha."""
    from gros_mcp import executar
    for m in MENSAGENS_DO_SUDO + ["sudo: Authentication required but not attempted", "sudo: no password was provided",
                                  "sudo: 3 incorrect password attempts", "Sorry, user ana is not allowed to execute '/usr/bin/true' as root on pc.",
                                  "ana is not in the sudoers file.", "I'm sorry ana. I'm afraid I can't do that"]:
        assert executar.RE_SEM_SENHA.search(m), m
    for m in ("E: Unable to locate package x", "Failed to restart x.service: Unit not found."):
        assert not executar.RE_SEM_SENHA.search(m), m


def test_so_na_conta_do_usuario_nao_pede_root_nem_snapshot(amb):
    c = Cliente(env=dict(amb["env"], SUDO_SENHA=MENSAGENS_DO_SUDO[0], WAYLAND_DISPLAY="wayland-0"))
    c.iniciar()
    r = ok(c.chamar("tema_aplicar", {"modo": "claro"}))
    assert r["snapshot"]["estado"] == "dispensado" and "gros theme light" in log(amb, "gros.log")
    r = ok(c.chamar("servico_controlar", {"unidade": "syncthing", "acao": "restart", "escopo": "usuario"}))
    assert r["snapshot"]["estado"] == "dispensado" and "--user restart -- syncthing.service" in log(amb, "systemctl.log")
    assert not log(amb, "snaps.log") and not log(amb, "sudo.log") and len(mudancas(amb)) == 2
    c.fechar()


def test_apt_falhou(amb):
    c = Cliente(env=dict(amb["env"], APT_FALHA="1"))
    c.iniciar()
    r = c.chamar("pacote_instalar", {"pacotes": ["htop"]})
    assert r["isError"] is True and "apt-get falhou" in r["content"][0]["text"] and r["structuredContent"]["registro"]
    assert mudancas(amb)[0]["resultado"] == "falhou"
    c.fechar()


# ====================================================================== um histórico só (registro.py do gros-agent)

def hook(amb, nome, dados, **env):
    e = dict(amb["env"], GROS_NOTIFY_CMD="true", GROS_FICHAS=str(amb["t"] / "fichas"),
             CLAUDE_PROJECT_DIR=amb["env"]["GROS_PASTA_OPERADOR"], **env)
    r = subprocess.run([sys.executable, str(RAIZ / "agent" / "hooks" / nome)], input=json.dumps(
        {"cwd": str(amb["t"]), "permission_mode": "default", **dados}), capture_output=True, text=True, env=e, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout) if r.stdout.strip() else None


def test_o_que_o_hook_registra_aparece_nas_ferramentas(cli, amb):
    hook(amb, "auditoria", {"session_id": "s1", "hook_event_name": "PostToolUse", "tool_name": "Bash",
                            "tool_input": {"command": "sudo apt-get install -y btop"}, "tool_response": {"stdout": "", "stderr": ""}})
    rid = "ag-" + mudancas(amb)[0]["id"]
    r = ok(cli.chamar("agente_registro", {"ferramenta": "Bash"}))["registros"]
    assert [x["id"] for x in r] == [rid] and "btop" in r[0]["resumo"]
    assert [x["id"] for x in ok(cli.chamar("mudancas_listar", {"fonte": "agente"}))["mudancas"]] == [rid]


def _pos(nome, args, r, **troca):
    base = {"session_id": "s1", "tool_name": "mcp__gros__" + nome, "tool_input": args}
    if r["isError"]:
        return {**base, "hook_event_name": "PostToolUseFailure", "error": r["content"][0]["text"], **troca}
    return {**base, "hook_event_name": "PostToolUse", "tool_response": r["content"], **troca}


def test_mudanca_do_servidor_aparece_uma_vez_so(cli, amb):
    args = {"pacotes": ["htop"], "motivo": "pedido"}
    r = cli.chamar("pacote_instalar", args)
    rid = r["structuredContent"]["registro"]
    formas = [r["content"], r["structuredContent"], r["content"][0]["text"], {"content": r["content"]}, json.dumps(r["structuredContent"])]
    for forma in formas:                                 # a documentação não fixa o formato para MCP
        saida = hook(amb, "auditoria", _pos("pacote_instalar", args, r, tool_response=forma))
        assert rid in saida["hookSpecificOutput"]["additionalContext"], forma
    assert ["ag-" + m["id"] for m in mudancas(amb)] == [rid]
    # o servidor não sabe a sessão do hook: o aviso "completa" liga as duas, e o resumo conta a mudança
    assert {x.get("completa") for x in registros(amb) if x["tipo"] == "aviso"} == {rid[3:]}
    fim = hook(amb, "resumo", {"session_id": "s1", "hook_event_name": "Stop", "stop_hook_active": False})
    assert "1 mudança(s)" in fim["systemMessage"] and rid in fim["systemMessage"]
    lst = ok(cli.chamar("mudancas_listar", {"fonte": "agente"}))["mudancas"]
    assert [x["id"] for x in lst] == [rid] and lst[0]["motivo"] == "pedido"


def test_hook_nao_registra_o_que_nao_mudou(amb):
    c = Cliente(env=dict(amb["env"], APT_FALHA="1"))
    c.iniciar()
    for args in ({"pacotes": ["htop"], "simular": True}, {"pacotes": ["naoexiste"]}, {"pacotes": ["-y"]}):
        r = c.chamar("pacote_instalar", args)
        assert hook(amb, "auditoria", _pos("pacote_instalar", args, r)) is None
    assert not registros(amb)
    r = c.chamar("pacote_instalar", {"pacotes": ["htop"]})          # falhou no meio: uma linha, a do servidor
    hook(amb, "auditoria", _pos("pacote_instalar", {"pacotes": ["htop"]}, r))
    assert [m["resultado"] for m in mudancas(amb)] == ["falhou"]
    c.fechar()


@pytest.mark.parametrize("resposta", ["qualquer coisa", "deu erro [registro ag-000000000000]", '{"registro":"falhou","snapshot":null}'])
def test_hook_registra_quando_nao_da_para_confirmar(amb, resposta):
    """A palavra da resposta não basta: id que não está no registro não cala o hook."""
    hook(amb, "auditoria", {"session_id": "s1", "hook_event_name": "PostToolUseFailure", "error": resposta,
                            "tool_name": "mcp__gros__pacote_instalar", "tool_input": {"pacotes": ["htop"]}})
    assert len(mudancas(amb)) == 1


def test_commit_do_etc_fica_no_registro(cli, amb):
    (amb["t"] / "sem-etc-git").mkdir()
    _escrever(amb["t"] / "bin" / "etckeeper", 'echo "$*" >> "$TESTE/etckeeper.log"; [ "$1" = vcs ] && echo abc1234; exit 0')
    ok(cli.chamar("servico_controlar", {"unidade": "postgresql", "acao": "enable"}))
    assert mudancas(amb)[0]["etckeeper"] == "abc1234" and "commit gros-agent: servico_controlar" in log(amb, "etckeeper.log")


def test_mudancas_listar_junta_etc_e_avisa_o_que_nao_leu(cli, amb):
    etc = amb["t"] / "sem-etc"
    etc.mkdir()
    git = ["git", "-C", str(etc), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "mudei o fstab"], check=True)
    r = ok(cli.chamar("mudancas_listar"))
    assert {m["origem"] for m in r["mudancas"]} == {"apt", "etc"} and r["total"] == 2
    e = next(m for m in r["mudancas"] if m["origem"] == "etc")
    assert e["id"].startswith("etc-") and e["resumo"] == "mudei o fstab" and e["quando"][:2] == "20"
    assert ok(cli.chamar("mudancas_listar", {"desde": "2099-01-01"}))["total"] == 0


def test_credencial_nao_vai_para_registro_nenhum(cli, amb):
    segredos = ["ghp_" + "a1B2" * 9, "sk-ant-" + "x9Y8" * 6]
    ok(cli.chamar("pacote_instalar", {"pacotes": ["htop"], "motivo": f"usar o token {segredos[0]}"}))
    ok(cli.chamar("snapshot_criar", {"descricao": f"antes de usar {segredos[1]}"}))
    assert cli.chamar("pacote_instalar", {"pacotes": [segredos[1] + ";"]})["isError"] is True
    assert cli.chamar("pacote_info", {"nome": segredos[0]})["isError"] is True
    assert len(journal(amb)) == 4 and len(mudancas(amb)) == 2
    tudo = "".join(p.read_text(errors="replace") for p in amb["t"].rglob("*") if p.is_file())
    for s in segredos:
        assert s not in tudo, "credencial gravada"
    assert "***" in mudancas(amb)[0]["motivo"]


def test_laco_nao_enche_o_historico(amb, monkeypatch):
    from gros_mcp import auditoria, servidor
    monkeypatch.setitem(servidor.RITMO, "escrita", servidor.Ritmo(0))
    linhas = []
    monkeypatch.setattr(auditoria, "anotar", lambda *a, **k: linhas.append(a))
    monkeypatch.setattr(auditoria, "journal", lambda *a, **k: None)
    servidor.carregar()
    r = servidor.chamar_ferramenta("pacote_instalar", {"pacotes": ["htop"]})
    assert "chamadas demais" in r["content"][0]["text"] and r["content"][0]["text"].endswith("[nada mudou]") and not linhas


def test_agente_registro_do_journal_tem_hora_e_campos(cli):
    j = ok(cli.chamar("agente_registro", {"fonte": "journal"}))["registros"]
    assert len(j) == 3 and all(x["quando"] for x in j)
    assert j[0]["ferramenta"] == "mcp__gros__sistema_estado" and j[1]["resultado"] == "falhou" and j[1]["erro"] == "Exit code 2"
    assert ok(cli.chamar("agente_registro", {"fonte": "journal", "ferramenta": "sistema_estado"}))["total"] == 1
    assert ok(cli.chamar("agente_registro", {"fonte": "journal", "resultado": "falhou"}))["total"] == 1


def test_agente_registro_do_journal_mostra_o_que_o_portao_negou(cli, amb):
    """As linhas que o portao-de-risco grava de verdade: a negação vem com `decisao`, sem `resultado`."""
    hook(amb, "portao-de-risco", {"session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": "Bash",
                                  "tool_input": {"command": "sudo dd if=/dev/zero of=/dev/sda"}})
    negada = [x for x in journal(amb) if x.get("decisao") == "deny"]
    assert len(negada) == 1
    campos = {"MESSAGE": negada[0]["MESSAGE"]} | {"GROS_" + k.upper(): v for k, v in negada[0].items() if k.islower()}
    ficha = {"MESSAGE": "liberada uma vez", "GROS_EVENTO": "PreToolUse", "GROS_DECISAO": "ficha"}      # não é recusa
    (amb["t"] / "journalctl.json").write_text("".join(json.dumps(dict(x, __REALTIME_TIMESTAMP="1795398201932252")) + "\n"
                                                      for x in (campos, ficha)))
    r = ok(cli.chamar("agente_registro", {"fonte": "journal", "resultado": "recusado"}))
    assert r["total"] == 1 and r["registros"][0]["ferramenta"] == "Bash", r


def test_agente_estado_diz_por_que_o_sudo_pede_senha(cli, amb):
    if os.geteuid() == 0:
        pytest.skip("como root o sudo não entra")
    e = ok(cli.chamar("agente_estado"))
    assert e["nivel"] == 3 and "pede a sua senha" in e["sudo"]
    (amb["etc"] / "agent.level").write_text("1\n")
    assert ok(cli.chamar("agente_estado"))["sudo"] is None


def test_agente_estado_pendencias_e_rotinas_dos_dois_lados(cli, amb):
    hook(amb, "portao-de-risco", {"session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": "Bash",
                                  "tool_input": {"command": "sudo apt-get remove -y gros-agent"}})
    e = ok(cli.chamar("agente_estado"))
    assert len(e["pendencias"]) == 1 and "gros-agent" in e["pendencias"][0]["resumo"]
    h = {t["unidade"]: t for t in e["rotinas"]["horarios"]}
    assert h["gros-agent-saude-diaria.timer"]["escopo"] == "sistema" and h["gros-agent-saude-diaria.timer"]["proxima"]
    assert h["gros-agent-higiene-ros.timer"]["escopo"] == "usuario" and h["gros-agent-higiene-ros.timer"]["proxima"] is None


# ====================================================================== apt: conffile, tempo, nomes, proteção

def test_apt_nao_pergunta_sobre_conffile(cli, amb):
    ok(cli.chamar("pacote_instalar", {"pacotes": ["htop"]}))
    ok(cli.chamar("pacote_remover", {"pacotes": ["htop"]}))
    chamadas = log(amb, "apt.log").splitlines()
    assert len(chamadas) == 2
    for c in chamadas:
        assert "-o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold" in c
    assert "NEEDRESTART_SUSPEND=1" in log(amb, "sudo.log") or os.geteuid() == 0


def test_apt_que_demora_continua_rodando(amb):
    """Matar o apt no meio deixa o dpkg pela metade: passou do tempo, volta "ainda rodando" e ele termina sozinho."""
    c = Cliente(env=dict(amb["env"], GROS_MCP_LIMITE_S="1", APT_DEMORA="4"))
    c.iniciar()
    r = ok(c.chamar("pacote_instalar", {"pacotes": ["htop"]}))
    assert r["em_andamento"] is True and "instalados" not in r and "terminou" not in log(amb, "apt.log")
    saida = Path(r["log"])
    assert "Setting up coisa" in saida.read_text() and oct(saida.stat().st_mode & 0o777) == "0o600"
    assert mudancas(amb)[0]["resultado"] == "andamento" and "ainda rodando" in mudancas(amb)[0]["resumo"]
    c.fechar()                                           # nem fechar o servidor derruba
    fim = time.monotonic() + 30
    while "terminou" not in log(amb, "apt.log") and time.monotonic() < fim:
        time.sleep(0.2)
    assert "terminou" in log(amb, "apt.log")


def test_comando_comum_de_root_tem_limite_do_lado_do_root(amb):
    if os.geteuid() == 0:
        pytest.skip("como root o sudo não entra")
    c = Cliente(env=dict(amb["env"], GROS_MCP_LIMITE_S="1", SYSTEMCTL_DEMORA="6"))
    c.iniciar()
    r = c.chamar("servico_controlar", {"unidade": "postgresql", "acao": "restart"})
    assert r["isError"] is True and "tempo-limite" in r["content"][0]["text"]
    assert "timeout --signal=TERM --kill-after=10 1 " in log(amb, "sudo.log")
    c.fechar()


def test_sudo_de_verdade_mata_o_comando_no_limite():
    """Um processo que virou root não aceita sinal daqui: antes ele ficava rodando depois do "tempo-limite"."""
    from gros_mcp import executar
    if os.geteuid() == 0 or not executar.sudo_livre():
        pytest.skip("precisa de sudo sem senha")
    r = executar.rodar(["sleep", "987.31"], timeout=1, root=True)
    assert r.estourou and not r.ok
    assert subprocess.run(["pgrep", "-f", "sleep 987[.]31"], capture_output=True).returncode == 1


@pytest.mark.parametrize("nome", ["sl-", "nano+", "htop.", "libstdc++9", "python3.9"])
def test_nome_que_o_apt_leria_de_outro_jeito(cli, amb, nome):
    for f in ("pacote_instalar", "pacote_remover"):
        r = cli.chamar(f, {"pacotes": [nome]})
        assert r["isError"] is True and "chamado exatamente" in r["content"][0]["text"], r
    assert not log(amb, "apt.log") and not log(amb, "snaps.log")


def test_nome_com_mais_e_ponto_que_existe(cli):
    for nome in ("g++", "python3.14", "libstdc++6"):
        assert ok(cli.chamar("pacote_instalar", {"pacotes": [nome], "simular": True}))["instalar"] == [nome]


def test_protege_os_pacotes_do_gros():
    from gros_mcp.ferramentas.pacotes import protegido
    pacotes = [p.name for p in (RAIZ / "packages").iterdir() if (p / "control").is_file()]
    assert len(pacotes) > 8
    for p in pacotes + ["gros-lite", "gros-full", "gros-ros", "gros-claude", "gros-que-ainda-nao-existe", "sudo-rs", "linux-image-7.0.0-1-generic"]:
        assert protegido(p), p
    for p in ("gros-dev-web", "gros-eng-cad", "gros-extra-jogos", "gros-office", "htop", "grosso"):
        assert not protegido(p), p


def test_remover_nao_instala_nada(amb):
    c = Cliente(env=dict(amb["env"], APT_TROCA="outro-pacote"))
    c.iniciar()
    r = c.chamar("pacote_remover", {"pacotes": ["htop"], "simular": True})
    assert r["isError"] is True and "outro-pacote" in r["content"][0]["text"] and not log(amb, "apt.log")
    c.fechar()


# ====================================================================== ROS e dev: o que o usuário configurou

def _ros_status(amb):
    r = subprocess.run([sys.executable, str(GROS_CLI), "ros", "status"], env=amb["env"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return dict(l.split("=", 1) for l in r.stdout.splitlines() if re.match(r"^[A-Z_]+=", l))


def test_ros_segue_a_mesma_ordem_do_gros_ros(cli, amb):
    """/etc/gros/ros.conf -> ~/.config/gros/ros.conf -> ~/.config/gros/ros.env, cada passo comparado com o `gros ros`."""
    casa = amb["t"] / "home" / ".config" / "gros"
    casa.mkdir(parents=True)
    passos = [(amb["etc"] / "ros.conf", "[ambiente]\ndescoberta = lan\ndominio = 7\nrmw = rmw_fastrtps_cpp\n", "7"),
              (casa / "ros.conf", "[ambiente]\ndominio = 9\n", "9"), (casa / "ros.env", "# meu\nROS_DOMAIN_ID = 11\n", "11")]
    for arquivo, texto, dominio in passos:
        arquivo.write_text(texto)
        a, st = ok(cli.chamar("ros_ambiente")), _ros_status(amb)
        assert a["dominio"] == st["ROS_DOMAIN_ID"] == dominio
        assert a["descoberta"]["valor"] == st["ROS_AUTOMATIC_DISCOVERY_RANGE"] == "SUBNET"
        assert a["rmw"] == st["RMW_IMPLEMENTATION"] == "rmw_fastrtps_cpp"
        ok(cli.chamar("ros_grafo", {"incluir": ["nos"], "segundos": 1}))        # mudou no meio da sessão: vale já
        assert f"[dominio={dominio} descoberta=SUBNET rmw=rmw_fastrtps_cpp]" in log(amb, "ros2.log").splitlines()[-1]


def test_ros_rmw_ausente_e_variavel_perigosa(cli, amb):
    casa = amb["t"] / "home" / ".config" / "gros"
    casa.mkdir(parents=True)
    (casa / "ros.env").write_text("RMW_IMPLEMENTATION=rmw_zenoh_cpp\nLD_PRELOAD=/tmp/x.so\nROS_DOMAIN_ID=$(id)\n")
    a = ok(cli.chamar("ros_ambiente"))
    assert a["rmw"].startswith("padrão") and a["rmw_pedido_mas_ausente"] == "rmw_zenoh_cpp" and a["dominio"] == "0"
    from gros_mcp.ferramentas import ros
    assert not ros.RE_VAR_ROS.match("LD_PRELOAD") and not ros.RE_VAR_ROS.match("PYTHONPATH")


def test_dev_versoes_mostra_o_da_conta_sem_executar(cli, amb):
    """~/.local/bin é gravável pelo agente e esta leitura não pergunta nada: rodar dali seria um atalho."""
    nome = next(n for n in ("pio", "arduino-cli", "elixir", "uv") if not shutil.which(n, path="/usr/bin:/bin"))
    pasta = amb["t"] / "home" / ".local" / "bin"
    pasta.mkdir(parents=True)
    _escrever(pasta / nome, 'touch "$TESTE/executado"; echo 9.9.9')
    d = ok(cli.chamar("dev_versoes"))
    assert d["ativos"][nome]["caminho"] == str(pasta / nome) and d["ativos"][nome]["versao"] is None
    assert not (amb["t"] / "executado").exists() and nome not in d["ausentes"]
    assert ("/opt/gros/pydata" in d["dica"]) is os.path.isdir("/opt/gros/pydata")


# ====================================================================== portão interno

@pytest.mark.parametrize("preparo", ["emergencia", "nivel0", "sem_nivel", "nivel_lixo"])
def test_portao_interno_fecha_tudo(amb, preparo):
    etc = amb["etc"]
    if preparo == "emergencia":
        (etc / "agent.disabled").write_text("")
    elif preparo == "nivel0":
        (etc / "agent.level").write_text("0\n")
    elif preparo == "sem_nivel":
        (etc / "agent.level").unlink()
    else:
        (etc / "agent.level").write_text("três\n")
    c = Cliente(env=amb["env"])
    c.iniciar()
    for nome, args in (("sistema_estado", {}), ("pacote_instalar", {"pacotes": ["htop"]})):
        r = c.chamar(nome, args)
        assert r["isError"] is True and r["content"][0]["text"].startswith("GROS: "), (preparo, nome)
    assert not log(amb, "snaps.log")
    c.fechar()


def test_portao_interno_classe_divergente_nega(monkeypatch, amb):
    monkeypatch.setenv("GROS_ETC", str(amb["etc"]))
    from gros_mcp import portao
    monkeypatch.setattr(portao, "so_leitura", lambda: "")                # perfil Operador
    pode, classe, motivo = portao.avaliar("pacote_instalar", "leitura", {"pacotes": ["htop"]})
    assert not pode and "divergente" in motivo
    pode, _, _ = portao.avaliar("pacote_instalar", "sistema", {"pacotes": ["htop"]})
    assert pode


def test_validador_unitario():
    from gros_mcp.registro import ErroEntrada, validar
    esq = {"type": "object", "additionalProperties": False, "required": ["n"],
           "properties": {"n": {"type": "integer", "minimum": 1, "maximum": 3, "default": 2},
                          "b": {"type": "boolean", "default": False}}}
    assert validar(esq, {"n": 1}) == {"n": 1, "b": False}
    for ruim in ({"n": True}, {"n": 1.0}, {"n": 4}, {}, {"n": 1, "x": 0}, {"n": 1, "b": "sim"}):
        with pytest.raises(ErroEntrada):
            validar(esq, ruim)


def test_sem_shell_no_codigo():
    for p in (RAIZ / "agent" / "mcp").rglob("*.py"):
        t = p.read_text(encoding="utf-8")
        assert "shell=True" not in t and "os.system" not in t and "os.popen" not in t, p


# ====================================================================== registro no Claude Code (escopo do usuário)

def test_registrar_no_escopo_do_usuario(amb):
    if os.geteuid() == 0:
        pytest.skip("o registrar recusa root de propósito")
    script = RAIZ / "agent" / "mcp" / "registrar"
    env = dict(amb["env"], GROS_MCP_SERVIDOR="/tmp/falso")          # variável não troca o servidor
    r = subprocess.run([str(script)], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    chamadas = log(amb, "claude.log")
    servidor = str((RAIZ / "agent" / "mcp" / "gros-mcp").resolve())
    assert f"add mcp add --transport stdio --scope user gros -- {servidor}" in chamadas and "/tmp/falso" not in chamadas
    codigo = [l for l in script.read_text().splitlines() if not l.lstrip().startswith("#")]
    assert not any("managed-mcp" in l for l in codigo), "registro é no escopo do usuário, nunca managed-mcp.json"
    r = subprocess.run([str(script)], env=env, capture_output=True, text=True)
    assert r.returncode == 0 and "já registrado" in r.stdout and chamadas == log(amb, "claude.log")
    r = subprocess.run([str(script), "--remover"], env=env, capture_output=True, text=True)
    assert r.returncode == 0 and "remove mcp remove gros --scope user" in log(amb, "claude.log")
    # --se-preciso: só registra uma vez na vida; se o dono tirou, respeita
    r = subprocess.run([str(script), "--se-preciso"], env=env, capture_output=True, text=True)
    assert r.returncode == 0 and not (amb["t"] / "registrado").exists()
    sem_claude = dict(env, PATH="/usr/bin:/bin")
    r = subprocess.run([str(script), "--se-preciso"], env=sem_claude, capture_output=True, text=True)
    assert r.returncode == 0
    r = subprocess.run([str(script)], env=sem_claude, capture_output=True, text=True)
    assert r.returncode == 3 and "Claude Code" in r.stderr


def test_instalado_ignora_variaveis_e_path(monkeypatch):
    """Instalado em /usr/lib: GROS_* e PATH do ambiente não valem (outra sessão do Claude não engana o servidor)."""
    from gros_mcp import config
    monkeypatch.setenv("GROS_ETC", "/tmp/falso")
    monkeypatch.setenv("GROS_SNAPSHOT_CMD", "true")
    monkeypatch.setenv("PATH", "/tmp/mal:/home/x/bin:/usr/bin:/bin")
    assert config.var("GROS_ETC", "/etc/gros") == "/tmp/falso" and config.tem_var("GROS_SNAPSHOT_CMD")
    monkeypatch.setattr(config, "INSTALADO", True)
    assert config.var("GROS_ETC", "/etc/gros") == "/etc/gros"
    assert not config.tem_var("GROS_SNAPSHOT_CMD")
    assert config.path_confiavel() == config.PATH_PADRAO
    assert config.path_confiavel("/tmp/mal:/opt/ros/lyrical/bin:/usr/bin") == "/opt/ros/lyrical/bin:/usr/bin"


def test_instalado_tira_as_variaveis_do_ambiente():
    """O registro.py e o `gros` que o servidor abre leem GROS_* por conta própria."""
    from gros_mcp import config
    env = {"GROS_JOURNAL": "-", "GROS_REGISTRO_SOCK": "/tmp/x", "GROS_ETC_REPO": "/tmp", "GROS_ROTINA": "saude",
           "GROS_APROVACAO_NA_TELA": "0", "PATH": "/usr/bin"}
    assert sorted(config.limpar_ambiente(env)) == ["GROS_ETC_REPO", "GROS_JOURNAL", "GROS_REGISTRO_SOCK"]
    assert env == {"GROS_ROTINA": "saude", "GROS_APROVACAO_NA_TELA": "0", "PATH": "/usr/bin"}


def test_limite_de_ritmo():
    from gros_mcp.servidor import Ritmo
    r = Ritmo(3)
    assert [r.cabe(0), r.cabe(1), r.cabe(2), r.cabe(3)] == [True, True, True, False]
    assert r.cabe(61.5) is True                               # a janela de 1 minuto andou


# ====================================================================== skills, subagentes e memória do sistema

def _frontmatter(caminho: Path) -> tuple[dict, str]:
    texto = caminho.read_text(encoding="utf-8")
    assert texto.startswith("---\n"), f"{caminho}: o frontmatter precisa abrir na 1ª linha"
    cabeca, corpo = texto[4:].split("\n---\n", 1)
    campos = {}
    for linha in cabeca.splitlines():
        chave, _, valor = linha.partition(":")
        campos[chave.strip()] = valor.strip().strip('"')
    return campos, corpo


def test_skills_do_plano():
    from classificar import MCP_GROS
    import re as _re
    esperadas = {"gros-saude", "gros-atualizar", "gros-consertar", "gros-ros-afinar", "gros-ros-novo-robo",
                 "gros-hardware", "gros-instalar-app", "gros-tema", "gros-explicar", "gros-recuperar",
                 "gros-levar-pra-distro", "gros-versao"}
    achadas = {p.parent.name: p for p in (RAIZ / "agent" / "skills").glob("*/SKILL.md")}
    assert set(achadas) == esperadas
    for nome, p in achadas.items():
        campos, corpo = _frontmatter(p)
        assert campos["name"] == nome and 40 < len(campos["description"]) < 1536, nome
        assert len(corpo.splitlines()) < 500
        for ferr in _re.findall(r"mcp__gros__([a-z0-9_]+)", corpo):
            assert ferr in MCP_GROS, f"{nome} cita ferramenta que nem está no plano: {ferr}"
        assert (campos.get("disable-model-invocation") == "true") is (nome == "gros-versao"), nome


def test_mensagens_do_servidor_citam_ferramenta_que_existe():
    """Mensagem que manda usar ferramenta inventada: o Claude não acha, e se chamar pelo nome cai no piso.
    E nenhuma põe a senha do sudo na conta do nível: sem o intermediário, ele pede senha em todos (ADR 0012 §10)."""
    import ast
    from classificar import MCP_GROS
    areas = {n.split("_")[0] for n in MCP_GROS if "_" in n}
    achadas = set()
    for p in (RAIZ / "agent" / "mcp" / "gros_mcp").rglob("*.py"):
        for no in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(no, ast.Constant) and isinstance(no.value, str) and " " in no.value:       # frase, não nome de campo
                assert not re.search(r"(?i)no nível 1|\(nível 1\)|neste nível", no.value), (p.name, no.value)
                achadas |= {(p.name, m) for m in re.findall(r"(?<![\w./-])([a-z]+(?:_[a-z0-9]+)+)(?![\w./-])", no.value)
                            if m.split("_")[0] in areas}
    assert ("pacotes.py", "rede_teste") in achadas
    from gros_mcp import registro, servidor
    servidor.carregar()
    campos = {(f.funcao.__module__.rsplit(".", 1)[-1] + ".py", k) for f in registro.REGISTRO.values() for k in f.esquema["properties"]}
    assert not [x for x in achadas - campos if x[1] not in MCP_GROS]              # "repita com arquivo_inteiro=true" é argumento da própria


def _comandos_gros_citados():
    """(arquivo, "gros sub acao…") de tudo que está entre crases nas skills, nos subagentes e na memória do sistema."""
    arquivos = [*(RAIZ / "agent" / "skills").glob("*/SKILL.md"), *(RAIZ / "agent" / "agents").glob("*.md"),
                RAIZ / "agent" / "managed" / "CLAUDE.md"]
    for p in arquivos:
        for trecho in re.findall(r"`([^`]+)`", p.read_text(encoding="utf-8")):
            for m in re.finditer(r"(?:^|\$\(|sudo )gros ([a-z][^)`]*)", " ".join(trecho.split())):
                yield p, m.group(1).split()


def test_comandos_gros_citados_existem():
    """Skill que manda rodar comando que não existe faz o Claude inventar outro. Confere o subcomando e a ação."""
    ajuda, vistos = {}, 0
    for p, partes in _comandos_gros_citados():
        sub = partes[0]
        if sub not in ajuda:
            r = subprocess.run([sys.executable, str(GROS_CLI), sub, "--help"], capture_output=True, text=True,
                               env=dict(os.environ, COLUMNS="300"))
            assert r.returncode == 0, f"{p}: gros {sub} não existe"
            ajuda[sub] = r.stdout
        uso = ajuda[sub].splitlines()[0]
        assert not re.match(rf"usage: gros {sub} \[-h\] \[resto", uso), f"{p}: gros {sub} ainda não foi feito"
        if len(partes) > 1 and re.match(r"[a-z]", partes[1]) and re.search(r"[{|]", uso):       # sem lista = nome livre
            for acao in partes[1].split("|"):
                assert re.search(rf"(?<![\w-]){re.escape(acao)}(?![\w-])", ajuda[sub]), f"{p}: gros {sub} {acao} não existe"
        vistos += 1
    assert vistos > 15
    assert {"doctor", "changes", "snapshot", "agent", "ros", "mode", "theme"} <= set(ajuda)


def test_textos_nao_ensinam_o_que_mudou():
    textos = {p: p.read_text(encoding="utf-8") for p in [*(RAIZ / "agent" / "skills").glob("*/SKILL.md"), RAIZ / "agent" / "managed" / "CLAUDE.md"]}
    for p, t in textos.items():
        assert "<antes>..<depois>" not in t and "não empacotado" not in t, p
        assert not re.search(r"(?i)neste nível o sudo", t), f"{p}: a senha do sudo não é por causa do nível"
        for linha in t.splitlines():
            assert "/opt/gros/pydata" not in linha or "se" in linha.split(), f"{p}: /opt/gros/pydata nem sempre existe"


@pytest.mark.skipif(os.name == "nt", reason="precisa de sh e de permissões do Linux")
@pytest.mark.parametrize("velho", [None, "", '{"id":"antigo"}\n'])
def test_postinst_nao_deixa_arquivo_que_nem_o_root_apaga(tmp_path, velho):
    """O chattr de mentira só anota; o de verdade está na tests/fumaca-mcp.sh (precisa de root)."""
    pasta, bins = tmp_path / "var" / "lib" / "gros" / "agent", tmp_path / "bin"
    pasta.mkdir(parents=True)
    bins.mkdir()
    for nome in ("chattr", "chown"):
        _escrever(bins / nome, f'echo "{nome} $*" >> "{tmp_path}/feito.log"')
    if velho is not None:
        (pasta / "mudancas.jsonl").write_text(velho, encoding="utf-8")
    script = (RAIZ / "packages" / "gros-mcp" / "postinst").read_text(encoding="utf-8").replace("/var/lib/gros", str(tmp_path / "var" / "lib" / "gros"))
    for _ in range(2):                                          # instalar por cima de novo não perde o que guardou
        subprocess.run(["sh", "-c", script, "postinst", "configure", "0.1.0"], check=True, env=dict(os.environ, PATH=f"{bins}:{os.environ['PATH']}"))
    feito = (tmp_path / "feito.log").read_text(encoding="utf-8") if (tmp_path / "feito.log").exists() else ""
    assert "+a" not in feito and ("chattr -a" in feito) == (velho is not None)
    assert [f.name for f in pasta.iterdir()] == (["mudancas-antigas-do-gros-mcp.jsonl"] if velho else [])
    if velho:
        assert (pasta / "mudancas-antigas-do-gros-mcp.jsonl").read_text(encoding="utf-8") == velho


@pytest.mark.skipif(getattr(os, "geteuid", lambda: 0)() == 0, reason="o root apaga pasta sem permissão de escrita")
def test_a_iso_refaz_a_base_com_arquivo_protegido(tmp_path):
    """As linhas de verdade do construir.sh. Pasta sem escrita faz o papel do chattr +a: sem o `chattr -a` antes, o rm falha."""
    linhas = (RAIZ / "iso" / "construir.sh").read_text(encoding="utf-8").splitlines()
    apaga = next(i for i, l in enumerate(linhas) if 'rm -rf --one-file-system "$R"; mkdir -p "$R"' in l)
    base, bins = tmp_path / "raiz", tmp_path / "bin"
    pasta = base / "var" / "lib" / "gros" / "agent"
    pasta.mkdir(parents=True)
    (pasta / "mudancas.jsonl").write_text("{}\n", encoding="utf-8")
    bins.mkdir()
    _escrever(bins / "chattr", '[ "$1 $2" = "-R -a" ] && chmod -R u+w "$3"')
    pasta.chmod(0o555)
    try:
        r = subprocess.run(["bash", "-euc", "log() { :; }; CODINOME=x\n" + "\n".join(linhas[apaga - 1:apaga + 1])], capture_output=True, text=True,
                           env=dict(os.environ, R=str(base), PATH=f"{bins}:{os.environ['PATH']}"))
    finally:
        if pasta.exists():
            pasta.chmod(0o755)
    assert r.returncode == 0 and base.is_dir() and not list(base.iterdir()), r.stderr


def test_subagentes():
    from gros_mcp import registro, servidor
    servidor.carregar()
    agentes = {p.stem: _frontmatter(p)[0] for p in (RAIZ / "agent" / "agents").glob("*.md")}
    assert set(agentes) == {"leitor", "sysadmin", "ros", "empacotador", "revisor"}
    for nome, c in agentes.items():
        assert c["name"] == nome and c["description"]
        ferramentas = [f.strip() for f in c["tools"].split(",")]
        for f in ferramentas:
            if f.startswith("mcp__gros__"):
                assert f[len("mcp__gros__"):] in registro.REGISTRO, f"{nome}: {f} não existe no servidor"
    leitor = [f.strip() for f in agentes["leitor"]["tools"].split(",")]
    assert set(leitor) == {"WebSearch", "WebFetch", "Read", "Grep", "Glob"}
    assert {"Bash", "Edit", "Write", "mcp__*"} <= {f.strip() for f in agentes["leitor"]["disallowedTools"].split(",")}
    revisor = {f.strip() for f in agentes["revisor"]["tools"].split(",")}
    assert not revisor & {"Bash", "Edit", "Write", "MultiEdit"}
    assert all(registro.REGISTRO[f[len("mcp__gros__"):]].tipo == "leitura" for f in revisor if f.startswith("mcp__gros__"))


def test_memoria_do_sistema():
    t = (RAIZ / "agent" / "managed" / "CLAUDE.md").read_text(encoding="utf-8")
    assert t.startswith("# Você está operando um sistema GROS")
    assert "português do Brasil" in t and "leitor" in t and "mcp__gros__" in t
    assert len(t.splitlines()) < 200                      # a doc recomenda menos de 200 linhas
    assert "@/" not in t                                  # sem @import (comportamento no arquivo gerenciado não confirmado)


# ====================================================================== lista do apt vazia, fornecedores, logs e energia

def _sem_lista(amb, **env):
    """Como o GROS sai da ISO: só o repositório local, se houver, tem lista."""
    for p in (amb["t"] / "listas").iterdir():
        p.unlink()
    c = Cliente(env=dict(amb["env"], **env))
    c.iniciar()
    return c


def test_instalar_com_a_lista_do_apt_vazia_atualiza_antes(amb):
    c = _sem_lista(amb)
    r = c.chamar("pacote_instalar", {"pacotes": ["htop"], "simular": True})
    assert r["isError"] and "não dá para simular" in r["content"][0]["text"] and not log(amb, "apt.log")
    r = ok(c.chamar("pacote_instalar", {"pacotes": ["htop"]}))
    chamadas = log(amb, "apt.log").splitlines()
    assert chamadas[0].endswith(" update") and chamadas[1].endswith("install -- htop") and "vazia" in r["lista_do_apt"]
    assert log(amb, "snaps.log").count("\n") == 1 and len(mudancas(amb)) == 1 and r["snapshot"]["estado"] == "criado"
    ok(c.chamar("pacote_instalar", {"pacotes": ["btop"]}))
    assert log(amb, "apt.log").count(" update") == 1                                   # só enquanto está vazia
    c.fechar()


def test_lista_do_apt_vazia_sem_internet_ou_demorada(amb):
    c = _sem_lista(amb, APT_SEM_REDE="1")
    r = c.chamar("pacote_instalar", {"pacotes": ["htop"]})
    assert r["isError"] and "confira a internet" in r["content"][0]["text"] and "install" not in log(amb, "apt.log")
    c.fechar()
    c = _sem_lista(amb, APT_DEMORA="3", GROS_MCP_LIMITE_S="1")
    r = ok(c.chamar("pacote_instalar", {"pacotes": ["htop"]}))
    assert r["em_andamento"] is True and "repita o pedido" in r["proximo"]
    c.fechar()


def test_nivel_1_com_a_lista_vazia_traz_os_dois_comandos(amb):
    c = _sem_lista(amb, SUDO_SENHA="sudo-rs: interactive authentication is required")
    r = c.chamar("pacote_instalar", {"pacotes": ["htop"]})
    assert r["structuredContent"]["comando_para_o_dono"] == "sudo apt update && sudo apt install htop"
    assert not mudancas(amb) and not log(amb, "apt.log")
    c.fechar()


def test_buscar_e_info_avisam_que_a_lista_esta_vazia(cli, amb):
    assert not ok(cli.chamar("pacote_buscar", {"termo": "kicad"}))["avisos"]
    assert "vazia" not in cli.chamar("pacote_info", {"nome": "naoexiste"})["content"][0]["text"]
    c = _sem_lista(amb)
    (amb["t"] / "listas" / "_srv_gros-repo_Packages").write_text("")                  # repositório local não conta
    b = ok(c.chamar("pacote_buscar", {"termo": "kicad"}))
    assert "está vazia" in b["avisos"][0] and b["recomendado"] is None                 # não manda para o Flatpak por engano
    assert "está vazia" in c.chamar("pacote_info", {"nome": "naoexiste"})["content"][0]["text"]
    c.fechar()


@pytest.mark.parametrize("url,nome", [
    ("http://archive.ubuntu.com/ubuntu", "ubuntu"), ("https://packages.microsoft.com/repos/code", "Microsoft"),
    ("http://packages.ros.org/ros2/ubuntu", "Open Robotics"), ("https://downloads.claude.ai/claude-desktop/apt/stable", "Anthropic"),
    ("https://packages.mozilla.org/apt", "Mozilla"), ("https://packages.microsoft.com/repos/edge", "outro"),
    ("https://packages.mozilla.org/apt-falso", "outro"), ("https://ppa.launchpadcontent.net/x/y/ubuntu", "outro"),
    ("/var/lib/dpkg/status", "local"), ("file:/srv/gros-repo", "gros"),
])
def test_origem_vem_dos_arquivos_do_gros_repos(monkeypatch, url, nome):
    from gros_mcp.ferramentas import pacotes
    monkeypatch.setenv("GROS_REPOS_DIR", str(RAIZ / "packages/gros-repos/raiz/usr/share/gros/repos"))
    pacotes.fornecedores.cache_clear()
    assert pacotes.origem(url) == nome
    pacotes.fornecedores.cache_clear()


def test_recomenda_o_fornecedor_e_nunca_um_repositorio_desconhecido(amb):
    corpo = """case "$1" in search) printf 'code - Code editing\\n' ;;
  policy) printf 'code:\\n  Installed: (none)\\n  Candidate: 1.9\\n  Version table:\\n     1.9 500\\n        500 %s stable/main amd64 Packages\\n' "$URL_CODE" ;; esac"""
    _escrever(amb["t"] / "bin" / "apt-cache", corpo)
    for url, canal in (("https://packages.microsoft.com/repos/code", "apt"), ("https://exemplo.net/deb", "flatpak")):
        c = Cliente(env=dict(amb["env"], URL_CODE=url))
        c.iniciar()
        r = ok(c.chamar("pacote_buscar", {"termo": "code"}))
        assert r["recomendado"]["canal"] == canal, r
        c.fechar()


def test_logs_com_periodo_nao_ficam_presos_ao_boot_atual(cli, amb):
    _escrever(amb["t"] / "bin" / "journalctl", 'echo "$*" >> "$TESTE/journalctl.log"')
    for args, espera in (({}, "--boot=0"), ({"desde": "yesterday"}, None), ({"ate": "2026-12-01"}, None),
                         ({"desde": "yesterday", "boot": -1}, "--boot=-1"), ({"boot": -2}, "--boot=-2")):
        ok(cli.chamar("sistema_logs", args))
        boots = [a for a in log(amb, "journalctl.log").splitlines()[-1].split() if a.startswith("--boot")]
        assert boots == ([espera] if espera else []), args


def test_tomada_e_a_das_rotinas(amb):
    """USB-C que carrega o note conta como tomada, e a pilha do mouse não é a bateria."""
    energia = amb["t"] / "energia"
    def fonte(nome, **campos):
        (energia / nome).mkdir(parents=True, exist_ok=True)
        for k, v in campos.items():
            (energia / nome / k).write_text(str(v) + "\n")
    fonte("aaa_mouse", type="Battery", scope="Device", capacity=9, status="Discharging")
    c = Cliente(env=dict(amb["env"], GROS_POWER_SUPPLY=str(energia)))
    c.iniciar()
    assert ok(c.chamar("sistema_estado"))["bateria"] is None
    fonte("BAT0", type="Battery", capacity=80, status="Discharging")
    assert ok(c.chamar("sistema_estado"))["bateria"] == {"pct": 80, "estado": "Discharging", "na_tomada": False}
    fonte("ucsi-source-psy", type="USB", online=1)
    assert ok(c.chamar("sistema_estado"))["bateria"]["na_tomada"] is True
    c.fechar()


def test_estado_do_agente_mostra_o_que_o_status_ganhar(monkeypatch):
    """O gasto é de outro pacote (agent/gasto.py): quando ele existir, aparece aqui sem mexer na ferramenta."""
    import operar
    from gros_mcp.ferramentas import agente
    from gros_mcp import executar
    monkeypatch.setattr(operar, "estado", lambda **k: {"parado": False, "nivel": 1, "rotinas": {"saude-diaria": {"ts": "x"}},
                                                       "pendencias": [{"id": "1"}], "gasto": {"hoje_usd": 0.12}})
    ctx = type("Ctx", (), {"rodar": lambda self, *a, **k: executar.Saida(1, "", "")})()
    e = agente.agente_estado({}, ctx)
    assert e["gasto"] == {"hoje_usd": 0.12} and e["pendencias"] == [{"id": "1"}] and e["rotinas"]["ultima_execucao"] and "parado" not in e
