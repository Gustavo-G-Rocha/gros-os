"""gros-mcp de administração (ADR 0050): serviço do usuário, teste e mudança de rede, rotinas, repositórios, bancos, versão por projeto e
contêiner. Os programas são de mentira, com estado; o que dá para ser de verdade é: o servidor de teste da internet, o apt, o gpg e o
systemd-analyze. O systemd de usuário de verdade está em tests/admin-systemd-usuario.sh; o NetworkManager e os bancos, em tests/admin-chroot.sh."""
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from mcp_cliente import Cliente
from test_changes import com_tty
from test_mcp import RAIZ, _escrever, amb, log, mudancas, ok, registros  # noqa: F401

pytestmark = pytest.mark.skipif(os.name != "posix", reason="o gros-mcp é para Linux")

SYSTEMCTL = r'''echo "systemctl $*" >> "$TESTE/systemctl.log"
for a in "$@"; do last=$a; done
case " $* " in *" --user "*) d="$XDG_CONFIG_HOME/systemd/user" ;; *) d="$GROS_SYSTEMD_ETC" ;; esac
case " $* " in
  *" list-timers "*) echo '[]' ;;
  *" stop "*) rm -f "$TESTE/rodando-$last"; [ ! -e "$TESTE/ao-parar" ] || . "$TESTE/ao-parar" ;;
  *" show "*) if [ -e "$TESTE/rodando-$last" ]; then echo ActiveState=active; elif [ -e "$TESTE/masc-$last" ]; then echo LoadState=masked; echo ActiveState=inactive
              elif [ -e "$d/$last" ] || [ "$last" = syncthing.service ] || [ "${last#gros-agent-}" != "$last" ]; then echo LoadState=loaded; echo ActiveState=active; echo SubState=running
              else echo LoadState=not-found; echo ActiveState=inactive; fi ;;
  *" enable "*) [ -n "$RECUSA" ] && [ "$(grep -c ' enable ' "$TESTE/systemctl.log")" -le "$RECUSA" ] && { echo "Failed to connect to user scope bus via local transport: Connection refused" >&2; exit 1; }
     [ -n "$NAO_LIGA" ] && grep -q "$NAO_LIGA" "$d/$last" && { echo "Job failed" >&2; exit 1; }; exit 0 ;;
  *" mask "*) touch "$TESTE/masc-$last" ;;
  *" unmask "*) rm -f "$TESTE/masc-$last" ;;
esac; exit 0'''
ANALYZE = r'''case "$*" in *verify*) for a in "$@"; do case "$a" in /*) grep -q recuse-me "$a" && { echo "$a:5: Unknown key, ignoring" >&2; exit 1; } ;; esac; done ;;
  *calendar*xpto*) echo "Failed to parse calendar specification 'xpto'" >&2; exit 1 ;; esac; exit 0'''
NMCLI = r'''echo "nmcli $*" >> "$TESTE/nmcli.log"
case "$*" in
  *"connection show") printf 'u-1:802-3-ethernet:enp0s3:casa\nu-2:802-11-wireless::Caf\\:e\nu-3:802-11-wireless::igual\nu-4:802-11-wireless::igual\nu-5:bridge:docker0:docker0\n' ;;
  *"connection show "*) printf 'ipv4.method:%s\nipv4.addresses:\nipv4.dns:--\n' "${METODO:-auto}" ;;
  *"connection up"*) [ -n "$SEM_SEGREDO" ] && { echo "Error: Connection activation failed: Secrets were required, but not provided." >&2; exit 4; }
                     [ -n "$REDE_CAI" ] && cp "$TESTE/alvos-mortos.json" "$TESTE/alvos.json" ;;
  *"connection down"*) cp "$TESTE/alvos-mortos.json" "$TESTE/alvos.json" ;;
esac; exit 0'''
BUSCTL = r'''echo "busctl $*" >> "$TESTE/nmcli.log"
case "$*" in
  *CheckpointCreate*) [ -n "$SEM_PONTO" ] && { echo "Call failed" >&2; exit 1; }
     cp "$TESTE/alvos.json" "$TESTE/ponto.json"; echo '{"type":"o","data":["/org/freedesktop/NetworkManager/Checkpoint/7"]}' ;;
  *CheckpointRollback*) cp "$TESTE/ponto.json" "$TESTE/alvos.json"; echo 'a{su} 0' ;;
esac; exit 0'''
UFW = r'''echo "ufw $*" >> "$TESTE/ufw.log"
case "$*" in
  status) echo "Status: ${UFW_ESTADO:-active}" ;;
  "show added") printf "Added user rules (see 'ufw status' for running firewall):\nufw allow 22/tcp\nufw allow from 10.0.2.0/24 to any port 8080 proto tcp comment 'gros-mcp'\nufw allow from 10.0.2.0/24 to any port 9090 proto tcp comment 'do dono'\n" ;;
esac; exit 0'''
BANCO = {
    "gros": r'''echo "gros $*" >> "$TESTE/gros.log"; case "$*" in "svc start "*) touch "$TESTE/no-ar" ;; "svc stop "*) rm -f "$TESTE/no-ar" ;; esac''',
    "runuser": r'''while [ "$1" != -- ]; do shift; done; shift; exec "$@"''',
    "psql": r'''[ "$1" = --version ] && exit 0
[ -e "$TESTE/no-ar" ] || { echo "connection refused" >&2; exit 2; }
for a in "$@"; do last=$a; done
case "$last" in *pg_database*) echo postgres; cat "$TESTE/bancos" 2>/dev/null ;; *pg_roles*) cat "$TESTE/papel" 2>/dev/null ;; esac; exit 0''',
    "createuser": 'echo "createuser $*" >> "$TESTE/pg.log"; echo 1 > "$TESTE/papel"',
    "createdb": 'echo "createdb $*" >> "$TESTE/pg.log"; for a in "$@"; do last=$a; done; echo "$last" >> "$TESTE/bancos"',
    "dropdb": 'echo "dropdb $*" >> "$TESTE/pg.log"; sed -i "/^$1\\$/d" "$TESTE/bancos"',
    "mysql": r'''[ "$1" = --version ] && exit 0
[ -e "$TESTE/no-ar" ] || exit 1
for a in "$@"; do last=$a; done; echo "$last" >> "$TESTE/mysql.log"; [ "$last" = "SHOW DATABASES" ] && echo mysql; exit 0''',
}
PODMAN = r'''echo "podman $*" >> "$TESTE/podman.log"
[ "$1" = ps ] && cat "$TESTE/conteineres.json"; [ "$1" = rm ] && echo '[]' > "$TESTE/conteineres.json"; exit 0'''
SYSTEMD_RUN = r'''echo "$*" >> "$TESTE/systemd-run.log"; while [ "$1" != -- ]; do shift; done; shift; "$@"'''


class _Responde(BaseHTTPRequestHandler):
    def do_GET(self):
        s = self.server
        self.send_response_only(s.codigo)
        self.send_header("Date", self.date_time_string(time.time() + s.desvio))
        for k, v in s.extras.items():
            self.send_header(k, v)
        self.end_headers()

    def log_message(self, *a):
        pass


@pytest.fixture
def http_local():
    abertos = []

    def abrir(codigo=200, desvio=0, tratador=_Responde, tls=None, **extras):
        s = ThreadingHTTPServer(("127.0.0.1", 0), tratador)
        s.codigo, s.desvio, s.extras = codigo, desvio, extras
        if tls:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(*tls)
            s.socket = ctx.wrap_socket(s.socket, server_side=True)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        abertos.append(s)
        return s.server_address[1]
    yield abrir
    for s in abertos:
        s.shutdown()
        s.server_close()


def porta_morta():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def adm(amb, http_local):
    """amb com os programas daqui, a internet de mentira e a janela do dono: adm["dono"]("sim" | "não")."""
    t, etc_sd, usr_sd = amb["t"], amb["t"] / "etc-systemd", amb["t"] / "usr-systemd"
    for nome, corpo in {"systemctl": SYSTEMCTL, "systemd-analyze": ANALYZE, "nmcli": NMCLI, "busctl": BUSCTL, "ufw": UFW, "podman": PODMAN,
                        "systemd-run": SYSTEMD_RUN, "mise": 'echo "mise $*" >> "$TESTE/mise.log"', "ping": "echo 'rtt min/avg/max/mdev = 0.1/0.5/0.9/0.1 ms'",
                        "dpkg": "exit 1", "curl": "exit 9", **BANCO}.items():
        _escrever(t / "bin" / nome, corpo)
    etc_sd.mkdir()
    shutil.copytree(RAIZ / "packages/gros-agent/raiz/usr/lib/systemd", usr_sd)
    (t / "conteineres.json").write_text("[]")
    viva, morta = http_local(204), porta_morta()
    for nome, porta in (("alvos.json", viva), ("alvos-mortos.json", morta)):
        (t / nome).write_text(json.dumps({"alvos": [["um", "127.0.0.1", porta, False]], "portal": ["127.0.0.1", porta]}))
    raiz = t / "raiz"
    (raiz / "etc/apt/sources.list.d").mkdir(parents=True)
    shutil.copytree(RAIZ / "packages/gros-repos/raiz/usr/share", raiz / "usr/share")
    amb["env"].update(GROS_SYSTEMD_ETC=str(etc_sd), GROS_SYSTEMD_USR=str(usr_sd), GROS_REDE_ALVOS=str(t / "alvos.json"), GROS_REDE_ESPERA_S="1",
                      GROS_RAIZ=str(raiz))
    abertos = []

    def abrir(**env):
        c = Cliente(env=dict(amb["env"], **env))
        c.iniciar()
        abertos.append(c)
        return c

    def dono(resposta):
        _escrever(t / "kdialog", f'printf "%s\\n" "$@" > "{t}/kdialog.log"\nexit {0 if resposta == "sim" else 1}')
        return {"GROS_KDIALOG": str(t / "kdialog"), "WAYLAND_DISPLAY": "wayland-0"}
    yield {**amb, "abrir": abrir, "dono": dono, "unidades": t / "home/.config/systemd/user", "raiz": raiz}
    for c in abertos:
        c.fechar()


def recusa(r, *trechos):
    assert r["isError"], r
    t = r["content"][0]["text"]
    for x in trechos:
        assert x in t, t
    return t


def test_senha_no_endereco_nao_sai():
    from gros_mcp.ferramentas.pacotes_repositorios import _sem_senha
    assert _sem_senha("https://ana:s3nha@x.y/z") == "https://***@x.y/z" and _sem_senha("ana:s3n@ha@x.y/z") == "***@x.y/z"
    assert _sem_senha("http://a.b/c tor+https://t0ken@x.y") == "http://a.b/c tor+https://***@x.y"
    assert _sem_senha("https://x.y/pasta@1/z") == "https://x.y/pasta@1/z"


def pendencias(a):
    import registro
    return registro.pendencias(registros(a))


# ====================================================================== servico_criar

def test_servico_nasce_liga_e_sai_sem_deixar_nada(adm):
    c = adm["abrir"]()
    args = {"nome": "copia-do-robo", "comando": ["sleep", "5", "a b", 'x"y', "$HOME", "100%", "5"], "quando": "no_login", "reiniciar": True}
    r = ok(c.chamar("servico_criar", args))
    u = (adm["unidades"] / "copia-do-robo.service").read_text(encoding="utf-8")
    exe = shutil.which("sleep", path="/usr/bin:/bin")
    assert f'ExecStart="{exe}" "5" "a b" "x\\"y" "$$HOME" "100%%" "5"\n' in u, u
    assert "Restart=on-failure" in u and "WantedBy=default.target" in u
    assert "ConditionPathExists=!/etc/gros/agent.disabled" in u and "Environment=GROS_MCP_PROGRAMA=1" in u      # a parada de emergência alcança
    assert "systemctl --user enable --now -- copia-do-robo.service" in log(adm, "systemctl.log") and r["estado"]["ativo"] == "active"
    m = mudancas(adm)[-1]
    assert m["anterior"] == {"acao": "remover", "nome": "copia-do-robo"} and m["escopo"] == "usuario" and not log(adm, "snaps.log")
    ok(c.chamar("servico_criar", {**args, "comando": ["sleep", "9"]}))                           # refazer troca, e guarda o de antes
    assert mudancas(adm)[-1]["anterior"] == {"acao": None, "nome": "copia-do-robo", "arquivos": {"copia-do-robo.service": u}}
    ok(c.chamar("servico_criar", {"acao": "remover", "nome": "copia-do-robo"}))
    assert list(adm["unidades"].iterdir()) == [] and "disable --now -- copia-do-robo.service" in log(adm, "systemctl.log")
    recusa(c.chamar("servico_criar", {"acao": "remover", "nome": "copia-do-robo"}), "não há serviço")


def desfazer(a):
    """O dono, no terminal, desfaz a última mudança do histórico."""
    return com_tty({"env": a["env"]}, ["undo", "ag-" + mudancas(a)[-1]["id"]], "SIM\n")


def test_undo_do_dono_tira_o_servico_novo_e_nao_inventa_volta_para_o_trocado(adm):
    c = adm["abrir"]()
    args = {"nome": "copia-do-robo", "comando": ["sleep", "5"], "quando": "no_login"}
    ok(c.chamar("servico_criar", args))
    cod, out = desfazer(adm)
    assert cod == 0 and list(adm["unidades"].iterdir()) == [], out
    ok(c.chamar("servico_criar", args))
    ok(c.chamar("servico_criar", {**args, "comando": ["sleep", "9"]}))
    cod, out = desfazer(adm)
    assert cod != 0 and "não dá para desfazer" in out and (adm["unidades"] / "copia-do-robo.service").exists(), out


def forjar(a, ferramenta, anterior):
    """Uma linha escrita à mão no histórico de reserva, onde o agente consegue escrever; devolve o id."""
    reserva = a["t"] / "agente" / "mudancas.jsonl"
    reserva.parent.mkdir(exist_ok=True)
    with open(reserva, "a", encoding="utf-8") as f:
        f.write(json.dumps({"id": "6b03a1c2ffff", "ts": "2026-12-22T10:00:00-03:00", "tipo": "mudanca", "origem": "agente", "alvo": "{}",
                            "ferramenta": "mcp__gros__" + ferramenta, "classe": "sistema", "resultado": "ok", "escopo": "usuario",
                            "anterior": anterior, "resumo": "troca de tema"}) + "\n")
    return "ag-6b03a1c2ffff"


def voltar(a, ferramenta, anterior):
    """O voltar chamado direto, num terminal, sem o `gros changes undo` na frente."""
    mestre, escravo = os.openpty()
    try:
        return subprocess.run([sys.executable, "-I", str(RAIZ / "agent/mcp/voltar"), ferramenta, json.dumps(anterior)], stdin=escravo, capture_output=True,
                              text=True, env=a["env"], timeout=60)
    finally:
        os.close(mestre)
        os.close(escravo)


CRIAR = {"nome": "ruim", "comando": ["sleep", "5"], "quando": "no_login"}


@pytest.mark.parametrize("ferramenta, anterior", [
    ("servico_criar", {"acao": "criar", **CRIAR}), ("servico_criar", CRIAR),                     # sem acao, o padrão é criar
    ("servico_criar", {"acao": "remover", **CRIAR}), ("servico_criar", {"acao": ["remover"], "nome": "ruim"}),
    ("dev_container", {"acao": "criar", "nome": "velho", "caminho": "~/loja"}), ("dev_container", {"acao": "criar", "nome": "velho"}),
    ("dev_container", {"acao": "apagar", "nome": "velho", "rede_do_pc": True}), ("dev_versao_instalar", {"acao": "parar", "caminho": "~/loja"})])
def test_undo_recusa_historico_forjado_que_cria(adm, ferramenta, anterior):
    (adm["t"] / "home/loja").mkdir()
    cod, out = com_tty({"env": adm["env"]}, ["undo", forjar(adm, ferramenta, anterior)], "SIM\n")
    assert cod != 0 and "não se desfaz por aqui" in out and "Digite SIM" not in out, out
    r = voltar(adm, ferramenta, anterior)
    assert r.returncode == 1 and "não se desfaz por aqui" in r.stderr, r.stdout + r.stderr
    assert not adm["unidades"].exists() and not log(adm, "podman.log") and not log(adm, "systemctl.log") and not log(adm, "systemd-run.log")


def test_ferramenta_da_conta_com_acao_diz_a_forma_da_volta():
    """Ferramenta nova que também cria não pode entrar no undo sem dizer o que nela é volta."""
    import registro
    from gros_mcp import servidor
    from gros_mcp.registro import REGISTRO
    servidor.carregar()
    com_acao = {n for n, f in REGISTRO.items() if f.so_usuario and "acao" in f.esquema["properties"]}
    assert com_acao == set(registro.FORMAS_DE_VOLTA)
    for n, (campos, acoes) in registro.FORMAS_DE_VOLTA.items():
        assert campos <= set(REGISTRO[n].esquema["properties"]) and set(acoes or ()) <= set(REGISTRO[n].esquema["properties"]["acao"]["enum"])


def test_servico_com_horario_vira_timer(adm):
    c = adm["abrir"]()
    ok(c.chamar("servico_criar", {"nome": "limpa", "comando": ["true"], "quando": "horario", "horario": "Mon..Fri 08:30"}))
    timer, servico = ((adm["unidades"] / f"limpa.{x}").read_text(encoding="utf-8") for x in ("timer", "service"))
    assert "OnCalendar=Mon..Fri 08:30\n" in timer and "Type=oneshot" in servico and "[Install]" not in servico
    assert "enable --now -- limpa.timer" in log(adm, "systemctl.log")
    ok(c.chamar("servico_criar", {"nome": "limpa", "comando": ["true"], "quando": "manual"}))        # virou à mão: o timer não sobra
    assert [p.name for p in adm["unidades"].iterdir()] == ["limpa.service"]
    recusa(c.chamar("servico_criar", {"nome": "x1", "comando": ["true"], "quando": "horario", "horario": "xpto"}), "não entende este horário")
    recusa(c.chamar("servico_criar", {"nome": "x1", "comando": ["true"], "quando": "horario"}), "acompanha")


@pytest.mark.parametrize("nome", ["gros-agent-saude-diaria", "gros", "plasma-kwin", "syncthing", "do-dono", "elo"])
def test_servico_nao_toma_o_lugar_de_unidade_alheia(adm, nome):
    adm["unidades"].mkdir(parents=True)
    (adm["unidades"] / "do-dono.service").write_text("[Service]\nExecStart=/bin/true\n")
    (adm["unidades"] / "elo.service").symlink_to("/dev/null")
    antes = {p.name: p.lstat().st_mtime_ns for p in adm["unidades"].iterdir()}
    recusa(adm["abrir"]().chamar("servico_criar", {"nome": nome, "comando": ["true"], "quando": "manual"}), "recusado", "[nada mudou]")
    assert {p.name: p.lstat().st_mtime_ns for p in adm["unidades"].iterdir()} == antes


@pytest.mark.parametrize("comando", [["dd", "if=/dev/zero", "of=/dev/sda"], ["sudo", "apt-get", "install", "htop"], ["sh", "-c", "claude -p oi"],
                                     ["bash", "-c", "cat ~/.ssh/id_rsa"], ["systemctl", "--user", "mask", "gros-agent-higiene-ros.timer"], ["naoexiste"]])
def test_servico_recusa_comando_que_o_portao_nao_deixaria_sozinho(adm, comando):
    if comando[0] in ("claude", "dd"):
        _escrever(adm["t"] / "bin" / comando[0], "exit 0")
    recusa(adm["abrir"]().chamar("servico_criar", {"nome": "ruim", "comando": comando, "quando": "manual"}), "[nada mudou]")
    assert not adm["unidades"].exists() and not log(adm, "systemctl.log").count("daemon-reload")


def test_unidade_invalida_ou_que_nao_liga_nao_fica(adm):
    c = adm["abrir"](NAO_LIGA="quebre-me")
    recusa(c.chamar("servico_criar", {"nome": "ruim", "comando": ["echo", "recuse-me"], "quando": "no_login"}), "nada foi gravado", "[nada mudou]")
    assert not adm["unidades"].exists()
    ok(c.chamar("servico_criar", {"nome": "ruim", "comando": ["echo", "bom"], "quando": "no_login"}))
    bom = (adm["unidades"] / "ruim.service").read_text(encoding="utf-8")
    recusa(c.chamar("servico_criar", {"nome": "ruim", "comando": ["echo", "quebre-me"], "quando": "no_login"}), "deixei como era antes")
    assert (adm["unidades"] / "ruim.service").read_text(encoding="utf-8") == bom
    assert log(adm, "systemctl.log").rstrip().endswith("enable --now -- ruim.service")               # e o de antes volta a rodar


def test_systemd_ocupado_e_tentado_de_novo(adm):
    """Visto na forja: enquanto outro programa pede um daemon-reload, o systemd do usuário recusa conexão por alguns segundos."""
    ok(adm["abrir"](RECUSA="2").chamar("servico_criar", {"nome": "bom", "comando": ["true"], "quando": "no_login"}))
    assert log(adm, "systemctl.log").count("enable --now -- bom.service") == 3


@pytest.mark.skipif(not shutil.which("systemd-analyze"), reason="sem systemd-analyze")
def test_o_systemd_de_verdade_aceita_o_que_eu_escrevo(tmp_path):
    from gros_mcp.ferramentas import agente_rotina, servicos_usuario
    arquivos = servicos_usuario.montar("teste-gros", "/bin/sh", ["-c", "echo \"$1\" 100% \\ ;", ";", ""], "Um % só", str(tmp_path), "horario", "Mon..Fri 08:30", False)
    for nome, t in arquivos.items():
        (tmp_path / nome).write_text(t, encoding="utf-8")
    r = subprocess.run(["systemd-analyze", "--user", "verify", *(str(tmp_path / n) for n in arquivos)], capture_output=True, text=True)
    assert r.returncode == 0 and not r.stderr.strip(), r.stderr
    dropin = agente_rotina.montar_dropin("03:30", 120, 300, "")
    cal = re.findall(r"^OnCalendar=(.+)$", dropin, re.M)[0]
    r = subprocess.run(["systemd-analyze", "calendar", "--iterations=24", "--base-time=2026-12-22 12:00", cal], capture_output=True, text=True)
    horas = re.findall(r"\d\d:30:00", r.stdout)
    assert r.returncode == 0 and "03:30:00" in horas and "04:30:00" in horas and "01:30:00" in horas and "02:30:00" not in horas, r.stdout + r.stderr


# ====================================================================== rede_teste

def test_rede_boa(adm):
    r = ok(adm["abrir"]().chamar("rede_teste"))
    assert r["enderecos"][0]["ok"] and r["enderecos"][0]["tcp_ms"] >= 0 and r["pede_login"] is False and r["roteador"][0]["ms"] == 0.5
    assert r["problemas"] == [f"DNS sem resposta: 10.0.2.3. Nenhum resolve nomes"] or r["problemas"] == [], r


def test_rede_teste_nao_aceita_endereco(adm):
    recusa(adm["abrir"]().chamar("rede_teste", {"host": "exemplo.com"}), "campo(s) desconhecido(s)")


def _alvos(adm, alvo, portal, **mais):
    (adm["t"] / "alvos.json").write_text(json.dumps({"alvos": [["um", "localhost", *alvo]], "portal": ["127.0.0.1", portal], **mais}))


def test_portal_de_login_e_relogio_errado(adm, http_local):
    _alvos(adm, [http_local(200), False], http_local(302, Location="http://hotel.exemplo/entrar"))
    r = ok(adm["abrir"]().chamar("rede_teste"))
    assert r["pede_login"] and r["pagina_de_login"] == "http://hotel.exemplo/entrar" and "pede login" in r["problemas"][0]
    _alvos(adm, [http_local(200, desvio=-7200), False], http_local(204, desvio=-7200))
    r = ok(adm["abrir"]().chamar("rede_teste"))
    assert "adiantado 120 min" in r["problemas"][0] and 7100 < r["relogio_adiantado_s"] < 7300


@pytest.fixture
def certificado(tmp_path):
    """(fazer) -> (cert, chave) de localhost, autoassinado."""
    def fazer(nome, *extra):
        cert, chave = tmp_path / f"{nome}.crt", tmp_path / f"{nome}.key"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-subj", "/CN=localhost",
                        "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1", "-keyout", str(chave), "-out", str(cert), *extra], check=True, capture_output=True)
        return str(cert), str(chave)
    return fazer


def test_tls_que_nao_confere_diz_em_que_etapa(adm, http_local, certificado):
    bom = certificado("bom")
    _alvos(adm, [http_local(tls=bom), True], http_local(204), ca=bom[0])
    assert ok(adm["abrir"]().chamar("rede_teste"))["enderecos"][0]["tls_ms"] > 0
    _alvos(adm, [http_local(tls=bom), True], http_local(204))                          # sem a CA: ninguém confia
    r = ok(adm["abrir"]().chamar("rede_teste"))
    assert r["enderecos"][0]["falhou_em"] == "tls" and any("falhou em tls" in p for p in r["problemas"])


def test_servidor_dns_perguntado_direto():
    from gros_mcp.ferramentas.rede_teste import perguntar_dns
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    respostas = [b"\x81\x80\0\1\0\1\0\0\0\0", b"\x81\x83\0\1\0\0\0\0\0\0"]           # achou; não existe

    def servir():
        for resp in respostas:
            pedido, quem = s.recvfrom(512)
            assert b"\x07archive\x06ubuntu\x03com\0" in pedido
            s.sendto(pedido[:2] + resp + pedido[12:], quem)
    threading.Thread(target=servir, daemon=True).start()
    onde = f"127.0.0.1:{s.getsockname()[1]}#dns.exemplo"
    assert perguntar_dns(onde)["ok"] is True
    assert "não resolveu" in perguntar_dns(onde)["erro"]
    s.close()
    assert perguntar_dns(f"127.0.0.1:{porta_morta()}")["ok"] is False


# ====================================================================== rede_configurar

def chamadas(adm):
    return [l for l in log(adm, "nmcli.log").splitlines() if "show" not in l]


FIXO = {"acao": "ip_fixo", "conexao": "casa", "endereco": "192.168.0.50/24", "roteador": "192.168.0.1"}


def test_ip_fixo_so_e_confirmado_com_a_internet_de_pe(adm):
    r = ok(adm["abrir"]().chamar("rede_configurar", FIXO))
    cs = chamadas(adm)
    assert "CheckpointCreate aouu 0 100 0" in cs[0] and "ipv4.addresses 192.168.0.50/24 ipv4.gateway 192.168.0.1 ipv4.method manual" in cs[1]
    assert cs[2] == "nmcli -w 30 connection up u-1" and "CheckpointDestroy o /org/freedesktop/NetworkManager/Checkpoint/7" in cs[3] and len(cs) == 4
    assert r["conferida"] and r["snapshot"]["estado"] == "criado"


def test_rede_que_cai_volta_sozinha(adm):
    antes = (adm["t"] / "alvos.json").read_text()
    c = adm["abrir"](REDE_CAI="1")
    r = c.chamar("rede_configurar", FIXO)
    recusa(r, "a internet caiu com a mudança", "voltei a rede como estava")
    assert r["structuredContent"]["voltou"] and (adm["t"] / "alvos.json").read_text() == antes and "CheckpointRollback" in chamadas(adm)[-1]
    recusa(c.chamar("rede_configurar", {"acao": "desativar", "conexao": "casa"}), "caiu")            # é a que traz a internet
    assert (adm["t"] / "alvos.json").read_text() == antes and mudancas(adm)[-1]["resultado"] == "falhou"


def test_sem_ponto_de_volta_nao_muda_nada(adm):
    recusa(adm["abrir"](SEM_PONTO="1").chamar("rede_configurar", FIXO), "não mudei nada")
    assert len(chamadas(adm)) == 1


def test_wifi_com_senha_e_com_o_dono(adm):
    t = recusa(adm["abrir"](SEM_SEGREDO="1").chamar("rede_configurar", {"acao": "ativar", "conexao": "Caf:e"}), "o dono conecta pelo ícone")
    assert "u-2" in log(adm, "nmcli.log") and "CheckpointRollback" in chamadas(adm)[-1] and "ecrets" not in t


@pytest.mark.parametrize("args, trecho", [
    ({**FIXO, "endereco": "192.168.0.50/33"}, "inválido"), ({**FIXO, "roteador": "10.0.0.1"}, "não formam uma rede"),
    ({**FIXO, "endereco": "192.168.0.255/24"}, "não formam uma rede"), ({**FIXO, "roteador": "192.168.0.50"}, "não formam uma rede"),
    ({**FIXO, "conexao": "vizinho"}, "não há conexão"), ({**FIXO, "conexao": "igual"}, "mais de uma"), ({**FIXO, "conexao": "docker0"}, "não há conexão"),
    ({"acao": "dns", "conexao": "casa", "dns": ["999.1.1.1"]}, "DNS inválido"), ({"acao": "dhcp"}, "diga qual conexão"),
    ({"acao": "ativar", "conexao": "casa", "senha": "x"}, "desconhecido")])
def test_rede_configurar_recusa_antes_de_mexer(adm, args, trecho):
    recusa(adm["abrir"]().chamar("rede_configurar", args), trecho, "[nada mudou]")
    assert not chamadas(adm)


def test_conexao_desligada_so_guarda(adm):
    r = ok(adm["abrir"]().chamar("rede_configurar", {"acao": "dns", "conexao": "Caf:e", "dns": ["1.1.1.1", "9.9.9.9"]}))
    assert chamadas(adm) == ["nmcli connection modify u-2 ipv4.dns 1.1.1.1 9.9.9.9 ipv4.ignore-auto-dns yes"] and not r["conferida"]


def test_porta_so_abre_com_o_clique_e_so_para_a_rede_local(adm):
    porta = {"acao": "porta_abrir", "porta": 8080, "motivo": "ver o robô no celular"}
    recusa(adm["abrir"]().chamar("rede_configurar", porta), "pendência")                             # nível 3, sem ninguém na tela
    recusa(adm["abrir"](**adm["dono"]("não")).chamar("rede_configurar", porta), "o dono disse não")
    assert "allow" not in log(adm, "ufw.log")
    ok(adm["abrir"](**adm["dono"]("sim")).chamar("rede_configurar", porta))
    assert "ufw allow proto tcp from 10.0.2.0/24 to any port 8080 comment gros-mcp\n" in log(adm, "ufw.log")
    assert "10.0.2.0/24" in log(adm, "kdialog.log") and "ver o robô no celular" in log(adm, "kdialog.log")
    c = adm["abrir"]()
    ok(c.chamar("rede_configurar", {"acao": "porta_fechar", "porta": 8080}))
    assert log(adm, "ufw.log").endswith("ufw delete allow from 10.0.2.0/24 to any port 8080 proto tcp\n")
    for alheia in ({"porta": 9090}, {"porta": 22}, {"porta": 8080, "protocolo": "udp"}):
        recusa(c.chamar("rede_configurar", {"acao": "porta_fechar", **alheia}), "não fui eu")
    assert "já está aberta" in ok(adm["abrir"](UFW_ESTADO="inactive").chamar("rede_configurar", porta))["resumo"]


def test_porta_nao_abre_com_endereco_publico(adm):
    p = adm["t"] / "bin" / "ip"
    p.write_text(p.read_text().replace("10.0.2.15", "200.10.10.10"))
    recusa(adm["abrir"](**adm["dono"]("sim")).chamar("rede_configurar", {"acao": "porta_abrir", "porta": 80}), "não achei uma rede local")
    assert "allow" not in log(adm, "ufw.log")


# ====================================================================== agente_rotina

def test_as_rotinas_sao_as_do_operar(adm):
    import operar
    from gros_mcp.ferramentas import agente_rotina
    assert agente_rotina.ROTINAS == sorted(operar.ROTINAS)
    r = ok(adm["abrir"]().chamar("agente_rotina", {"acao": "listar"}))
    assert {x["rotina"]: x["escopo"] for x in r["rotinas"]} == {k: v[0] for k, v in operar.ROTINAS.items()} and r["janela"] == "02:00-05:00"
    assert not mudancas(adm)


def test_pausar_pede_o_clique_e_mascara_o_timer_certo(adm):
    pausar = {"acao": "pausar", "rotina": "saude-diaria"}
    recusa(adm["abrir"]().chamar("agente_rotina", pausar), "pendência")
    recusa(adm["abrir"](**adm["dono"]("não")).chamar("agente_rotina", pausar), "disse não")
    assert not list(adm["t"].glob("masc-*"))
    c = adm["abrir"](**adm["dono"]("sim"))
    r = ok(c.chamar("agente_rotina", pausar))
    acoes = [l for l in log(adm, "systemctl.log").splitlines() if " show " not in l]
    assert acoes == ["systemctl stop gros-agent-saude-diaria.timer", "systemctl mask gros-agent-saude-diaria.timer"]      # nesta ordem
    assert r["pausada"] and r["snapshot"]["estado"] == "criado" and "anterior" not in mudancas(adm)[-1]
    assert ok(c.chamar("agente_rotina", pausar))["mudou"] is False
    ok(c.chamar("agente_rotina", {**pausar, "rotina": "higiene-ros"}))
    assert "systemctl --user mask gros-agent-higiene-ros.timer" in log(adm, "systemctl.log")
    assert mudancas(adm)[-1]["anterior"] == {"rotina": "higiene-ros", "pausada": False, "hora": "padrao"}
    (adm["t"] / "kdialog.log").unlink()
    assert not ok(c.chamar("agente_rotina", {"acao": "retomar", "rotina": "saude-diaria"}))["pausada"] and not log(adm, "kdialog.log")
    assert log(adm, "systemctl.log").count("systemctl start gros-agent-saude-diaria.timer") == 1


@pytest.mark.parametrize("rotina, pasta, linha", [("saude-diaria", "etc-systemd", "OnBootSec=10min"), ("higiene-ros", "home/.config/systemd/user", "OnStartupSec=15min")])
def test_hora_da_rotina_dentro_da_janela(adm, rotina, pasta, linha):
    c = adm["abrir"]()
    arq = adm["t"] / pasta / f"gros-agent-{rotina}.timer.d/50-gros-horario.conf"
    r = ok(c.chamar("agente_rotina", {"acao": "horario", "rotina": rotina, "hora": "03:45"}))
    t = arq.read_text(encoding="utf-8")
    horas = re.search(r"OnCalendar=\nOnCalendar=\*-\*-\* ([\d,]+):45\n", t).group(1).split(",")
    assert sorted(set(f"{h:02d}" for h in range(24)) - set(horas)) == ["02"] and linha in t and r["hora"] == "03:45"      # a recuperação de dia fica
    assert arq.stat().st_mode & 0o777 == 0o644 and "daemon-reload" in log(adm, "systemctl.log")
    recusa(c.chamar("agente_rotina", {"acao": "horario", "rotina": rotina, "hora": "12:00"}), "fora da janela")
    assert ok(c.chamar("agente_rotina", {"acao": "horario", "rotina": rotina, "hora": "padrao"}))["hora"] == "padrao" and not arq.exists()


def test_janela_que_atravessa_a_meia_noite():
    from gros_mcp.ferramentas.agente_rotina import montar_dropin
    horas = re.search(r"\* ([\d,]+):10", montar_dropin("01:10", 23 * 60, 4 * 60, "")).group(1).split(",")
    assert sorted(set(range(24)) - {int(h) for h in horas}) == [0, 23]


# ====================================================================== repositórios

def test_listar_diz_de_quem_e_por_que_esta_fora(adm):
    d = adm["raiz"] / "etc/apt/sources.list.d"
    (d / "gros-ros.sources").symlink_to("../../../usr/share/gros/repos/ros.sources")
    (d / "gros-vscode.sources").symlink_to("/dev/null")
    (d / "ubuntu.sources").write_text("Types: deb\nURIs: http://archive.ubuntu.com/ubuntu\nSuites: resolute\nComponents: main\nSigned-By: /usr/share/keyrings/u.gpg\n\n"
                                      "Types: deb-src\nURIs: http://archive.ubuntu.com/ubuntu\nSuites: resolute\nEnabled: no\n")
    (d / "loja.list").write_text("deb [trusted=yes] https://fulano:s3nh4boa@apt.exemplo.com/x stable main\n")
    (d / "velho.sources.save").write_text("Types: deb\n")
    _escrever(adm["t"] / "bin" / "flatpak", r"printf 'flathub\thttps://dl.flathub.org/repo/\tsystem\nbeta\thttps://x.exemplo/\tuser,disabled,no-gpg-verify\n'")
    r = c = ok(adm["abrir"]().chamar("repositorio_listar"))
    f = {x["nome"]: x for x in r["fornecedores"]}
    assert f["ros"]["ligado"] and f["ros"]["chave_ok"] and "porque" not in f["ros"] and f["ros"]["de_quem"] == "Open Robotics"
    assert "administra" in f["vscode"]["porque"] and "sincronizar" in f["mozilla"]["porque"]
    o = {(x["arquivo"].rsplit("/", 1)[1], x.get("tipos")): x for x in r["outras_do_apt"]}
    assert o["ubuntu.sources", "deb"]["de_quem"] == "Ubuntu" and "Enabled" in o["ubuntu.sources", "deb-src"]["porque"]
    assert "sem conferir" in o["loja.list", "deb"]["atencao"] and o["loja.list", "deb"]["de_quem"] == "terceiro"
    assert "não lê" in o["velho.sources.save", None]["porque"] and "s3nh4boa" not in json.dumps(c)
    assert [(x["nome"], x["ligado"], x["de"]) for x in r["flatpak"]] == [("flathub", True, "sistema"), ("beta", False, "conta do dono")]


@pytest.fixture
def loja(adm, http_local, certificado, tmp_path):
    """Um repositório apt de verdade, assinado, em 127.0.0.1; a chave sai por https."""
    if not all(shutil.which(x) for x in ("gpg", "dpkg-deb", "apt-ftparchive", "apt-get")):
        pytest.skip("sem gpg ou apt")
    import tempfile
    from test_repo_apt import gerar_chave
    casa = tempfile.mkdtemp(prefix="gpg", dir="/tmp")
    os.chmod(casa, 0o700)
    repo, pac = tmp_path / "repo", tmp_path / "pac"
    (repo / "dists/stable/main/binary-amd64").mkdir(parents=True)
    (pac / "DEBIAN").mkdir(parents=True)
    (pac / "DEBIAN/control").write_text("Package: robozinho\nVersion: 1.0\nArchitecture: all\nMaintainer: T <t@localhost>\nDescription: teste\n")
    subprocess.run(["dpkg-deb", "-b", str(pac), str(repo / "robozinho.deb")], check=True, capture_output=True)
    try:
        fpr, pub = gerar_chave(casa, "loja@localhost")
        ftp = lambda *a: subprocess.run(["apt-ftparchive", *a], cwd=repo, check=True, capture_output=True, text=True).stdout  # noqa: E731
        (repo / "dists/stable/main/binary-amd64/Packages").write_text(ftp("packages", "."))
        (repo / "dists/stable/Release").write_text(ftp("-o", "APT::FTPArchive::Release::Codename=stable", "-o", "APT::FTPArchive::Release::Components=main",
                                                       "-o", "APT::FTPArchive::Release::Architectures=amd64", "release", "dists/stable"))
        subprocess.run(["gpg", "--batch", "--yes", "--pinentry-mode", "loopback", "--passphrase", "", "-u", fpr, "--clearsign", "-o", "dists/stable/InRelease",
                        "dists/stable/Release"], cwd=repo, env=dict(os.environ, GNUPGHOME=casa), check=True, capture_output=True)
    finally:
        subprocess.run(["gpgconf", "--homedir", casa, "--kill", "all"], capture_output=True)
        shutil.rmtree(casa, ignore_errors=True)
    (repo / "chave.asc").write_text(pub)

    class Pasta(SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(repo), **k)

        def log_message(self, *a):
            pass
    cert = certificado("loja")
    for falso in ("apt-get", "apt-cache"):
        (adm["t"] / "bin" / falso).unlink()                                           # aqui é o apt de verdade
    adm["env"]["GROS_REPOS_CA"] = cert[0]
    return {"repo": repo, "args": {"nome": "loja", "url": f"http://127.0.0.1:{http_local(tratador=Pasta)}", "suite": "stable", "impressao": fpr,
                                   "chave_url": f"https://localhost:{http_local(tratador=Pasta, tls=cert)}/chave.asc", "pacotes": ["robozinho"]}}


def _nada_no_apt(adm):
    return not list((adm["raiz"] / "etc/apt/sources.list.d").iterdir())


def test_repositorio_novo_vira_pendencia_e_nunca_fonte_ativa(adm, loja, tmp_path):
    c = adm["abrir"]()
    r = ok(c.chamar("repositorio_propor", loja["args"]))
    assert r["pacotes_achados"] == ["robozinho"] and "Signed-By: /etc/apt/keyrings/loja.asc" in r["fonte"] and _nada_no_apt(adm)
    assert "Package: *\nPin: origin 127.0.0.1\nPin-Priority: -1" in r["preferencia"] and "Package: robozinho\n" in r["preferencia"]
    p, = pendencias(adm)
    assert p["id"] == r["pendencia"] and p["comandos"] == [r["comando_para_o_dono"]] and "***" not in p["comandos"][0]
    assert ok(c.chamar("repositorio_propor", loja["args"]))["pendencia"] == p["id"]                 # insistir não empilha
    assert log(adm, "sudo.log") == ""
    # o comando que o dono roda: instala os três, e nada se alguém mexer neles depois
    import shlex
    argv = shlex.split(r["comando_para_o_dono"])
    apt = tmp_path / "apt"
    for d in ("preferences.d", "sources.list.d"):
        (apt / d).mkdir(parents=True)
    _escrever(tmp_path / "apt-get", f'echo "$*" > "{tmp_path}/rodou"')
    rodar = lambda: subprocess.run([x.replace("/etc/apt", str(apt)) for x in argv[1:]], capture_output=True, text=True,  # noqa: E731
                                   env={"PATH": f"{tmp_path}:/usr/bin:/bin"})
    fonte = Path(argv[5]) / "fonte"
    certo = fonte.read_text(encoding="utf-8")
    fonte.write_text(certo.replace("127.0.0.1", "mal.exemplo"), encoding="utf-8")
    x = rodar()
    assert x.returncode == 1 and "nada foi instalado" in x.stdout and not [a for a in apt.rglob("*") if a.is_file()]
    fonte.write_text(certo, encoding="utf-8")
    x = rodar()
    assert x.returncode == 0, x.stderr
    assert {str(a.relative_to(apt)) for a in apt.rglob("*") if a.is_file()} == {"keyrings/loja.asc", "preferences.d/loja", "sources.list.d/loja.sources"}
    assert (tmp_path / "rodou").read_text() == "update\n"


def test_adicionar_e_piso_e_so_prepara(adm, loja):
    r = adm["abrir"]().chamar("repositorio_adicionar", loja["args"])
    recusa(r, "piso fixo", "pendência")
    assert r["structuredContent"]["pendencias"] == [pendencias(adm)[0]["id"]] and not mudancas(adm) and _nada_no_apt(adm)


@pytest.mark.parametrize("caso", ["impressao", "sem_assinatura", "outra_chave", "pacote", "http", "trava", "tudo", "nao_e_chave", "repetido"])
def test_repositorio_suspeito_nao_vira_nem_pendencia(adm, loja, caso):
    a, repo = dict(loja["args"]), loja["repo"]
    trecho = {"impressao": "não confere", "sem_assinatura": "o apt não aceita", "outra_chave": "o apt não aceita", "pacote": "não tem naotem", "http": "formato inválido",
              "trava": "travas", "tudo": "formato inválido", "nao_e_chave": "não é uma chave", "repetido": "já está configurado"}[caso]
    if caso == "impressao":
        a["impressao"] = "A" * 40
    elif caso == "sem_assinatura":
        (repo / "dists/stable/InRelease").unlink()
    elif caso == "outra_chave":
        shutil.copy(RAIZ / "packages/gros-repos/raiz/usr/share/keyrings/gros-mozilla.asc", repo / "chave.asc")
        a["impressao"] = re.search(r"X-Gros-Impressao: (\S+)", (RAIZ / "packages/gros-repos/raiz/usr/share/gros/repos/mozilla.sources").read_text(encoding="utf-8")).group(1)
    elif caso == "pacote":
        a["pacotes"] = ["naotem"]
    elif caso == "http":
        a["chave_url"] = a["chave_url"].replace("https", "http")
    elif caso == "trava":
        a["pacotes"] = ["robozinho", "sud*"]
    elif caso == "tudo":
        a["pacotes"] = ["*"]
    elif caso == "nao_e_chave":
        (repo / "chave.asc").write_text("<html>404</html>")
    else:
        a.update(url="http://packages.ros.org/ros2/ubuntu", suite="resolute")
    recusa(adm["abrir"]().chamar("repositorio_propor", a), trecho)
    assert not pendencias(adm) and _nada_no_apt(adm)


# ====================================================================== bancos

def test_banco_criado_sem_senha_e_apagado_so_com_clique(adm):
    import pwd
    eu = pwd.getpwuid(os.getuid()).pw_name
    c = adm["abrir"]()
    r = ok(c.chamar("dev_banco", {"acao": "criar", "nome": "loja"}))
    assert r["url"] == f"postgresql://{eu}@/loja?host=/var/run/postgresql" and log(adm, "gros.log") == "gros svc start postgres\n"
    assert log(adm, "pg.log") == f"createuser --no-superuser --no-createdb --no-createrole {eu}\ncreatedb -O {eu} loja\n"
    recusa(c.chamar("dev_banco", {"acao": "criar", "nome": "loja"}), "já existe")
    ok(c.chamar("dev_banco", {"acao": "criar", "nome": "outra"}))
    assert log(adm, "pg.log").count("createuser") == 1
    assert [(b["nome"], b["existe"]) for b in ok(c.chamar("dev_banco", {"acao": "listar"}))["bancos"]] == [("loja", True), ("outra", True)]
    with open(adm["t"] / "bancos", "a") as f:
        f.write("dodono\n")
    com_sim = adm["abrir"](**adm["dono"]("sim"))
    recusa(com_sim.chamar("dev_banco", {"acao": "apagar", "nome": "dodono"}), "não foi criado por aqui")
    recusa(com_sim.chamar("dev_banco", {"acao": "apagar", "nome": "postgres"}), "é do próprio")
    recusa(c.chamar("dev_banco", {"acao": "apagar", "nome": "loja"}), "pendência")
    assert "dropdb" not in log(adm, "pg.log")
    ok(com_sim.chamar("dev_banco", {"acao": "apagar", "nome": "loja"}))
    assert log(adm, "pg.log").endswith("dropdb loja\n") and "não tem volta" in log(adm, "kdialog.log")
    assert [b["nome"] for b in ok(c.chamar("dev_banco", {"acao": "listar"}))["bancos"]] == ["outra"]
    ok(c.chamar("dev_banco", {"acao": "desligar"}))
    assert ok(c.chamar("dev_banco", {"acao": "listar"}))["ligado"] is False and log(adm, "gros.log").endswith("svc stop postgres\n")


def test_banco_no_mysql_nao_alcanca_o_vizinho(adm):
    r = ok(adm["abrir"]().chamar("dev_banco", {"acao": "criar", "motor": "mysql", "nome": "loja_nova"}))
    sql = log(adm, "mysql.log")
    assert "IDENTIFIED WITH auth_socket" in sql and "GRANT ALL ON `loja\\_nova`.*" in sql and "CREATE DATABASE `loja_nova`" in sql
    assert r["url"].endswith("@localhost/loja_nova?unix_socket=/var/run/mysqld/mysqld.sock")


# ====================================================================== versão por projeto e contêiner

def test_versao_por_projeto(adm):
    p = adm["t"] / "home/loja"
    p.mkdir()
    (p / ".nvmrc").write_text("20")
    (p / "mise.toml").write_text("[tools]\nnode = '20'\n")
    c = adm["abrir"]()
    r = ok(c.chamar("dev_versao_instalar", {"caminho": "~/loja", "linguagem": "node", "versao": "24"}))
    assert f"mise use --path {p}/mise.toml node@24" in log(adm, "mise.log") and f"--working-directory={p}" in log(adm, "systemd-run.log")
    assert mudancas(adm)[-1]["anterior"] == {"caminho": str(p), "linguagem": "node", "versao": "20"} and ".nvmrc" in r["atencao"] and not log(adm, "snaps.log")
    assert ok(c.chamar("dev_versao_instalar", {"acao": "estado", "caminho": "~/loja"}))["tarefa"] == "versao-loja"
    cod, out = desfazer(adm)
    assert cod == 0 and log(adm, "mise.log").splitlines()[-1] == f"mise use --path {p}/mise.toml node@20", out
    ok(c.chamar("dev_versao_instalar", {"caminho": "~/loja", "linguagem": "go", "versao": "1.25"}))      # não estava fixada: não há volta
    era = mudancas(adm)[-1]["anterior"]
    assert era["versao"] is None and era["conteudo"] == "[tools]\nnode = '20'\n" and "não dá para desfazer" in desfazer(adm)[1]
    (adm["t"] / "home/.config/x").mkdir(parents=True)
    (adm["t"] / "home/elo").symlink_to(adm["t"] / "home/.config")
    for fora in ("~", "/tmp", "~/.config/x", "~/elo", "~/naotem"):
        recusa(c.chamar("dev_versao_instalar", {"caminho": fora, "linguagem": "node", "versao": "24"}), "[nada mudou]")
    recusa(c.chamar("dev_versao_instalar", {"caminho": "~/loja", "linguagem": "npm:tudo", "versao": "1"}), "não permitido")


def test_conteiner_com_imagem_presa_e_uma_pasta_so(adm):
    c = adm["abrir"]()
    r = ok(c.chamar("dev_container", {"acao": "criar", "nome": "velho", "ros": "humble"}))
    linha = next(l for l in log(adm, "podman.log").splitlines() if l.startswith("podman create"))
    assert re.search(r"docker\.io/library/ros@sha256:[0-9a-f]{64} sleep infinity$", linha) and "--userns=keep-id" in linha
    assert re.findall(r"--volume (\S+)", linha) == [f"{adm['t']}/home/conteineres/velho:/trabalho"] and "--privileged" not in linha and "--network" not in linha
    assert (adm["t"] / "home/conteineres/velho").is_dir() and r["pasta"].endswith("/conteineres/velho")
    for pasta in ("~", "~/.ssh", "/etc"):
        recusa(c.chamar("dev_container", {"acao": "criar", "nome": "x", "caminho": pasta}))
    assert log(adm, "podman.log").count("podman create") == 1
    (adm["t"] / "conteineres.json").write_text(json.dumps([{"Names": ["gros-velho"], "State": "running", "Labels": {"org.gros.ros": "humble", "org.gros.pasta": "/p"}}]))
    assert "label=org.gros.criado-por=gros-mcp" in log(adm, "podman.log")
    recusa(c.chamar("dev_container", {"acao": "criar", "nome": "velho"}), "já existe")
    recusa(c.chamar("dev_container", {"acao": "parar", "nome": "alheio"}), "não há contêiner")
    assert mudancas(adm)[-1]["anterior"] == {"acao": "apagar", "nome": "velho"}
    ok(c.chamar("dev_container", {"acao": "parar", "nome": "velho"}))
    cod, out = desfazer(adm)
    assert cod == 0 and log(adm, "podman.log").splitlines()[-1] == "podman start gros-velho", out
    recusa(c.chamar("dev_container", {"acao": "apagar", "nome": "velho"}), "pendência")
    assert "podman rm" not in log(adm, "podman.log")
    ok(adm["abrir"](**adm["dono"]("sim")).chamar("dev_container", {"acao": "apagar", "nome": "velho"}))
    assert mudancas(adm)[-1]["anterior"]["acao"] is None and "não dá para desfazer" in desfazer(adm)[1]
    assert ok(c.chamar("dev_container", {"acao": "listar"}))["conteineres"] == []


def _conteiner(nome):
    return json.dumps([{"Names": ["gros-" + nome], "State": "created", "Labels": {"org.gros.ros": "humble", "org.gros.pasta": "/p"}}])


def test_undo_de_conteiner_criado_basta_o_sim(adm):
    """Sem janela nenhuma: o dono já digitou SIM num terminal, que pode nem ter tela."""
    ok(adm["abrir"]().chamar("dev_container", {"acao": "criar", "nome": "velho"}))
    (adm["t"] / "conteineres.json").write_text(_conteiner("velho"))
    ident = "ag-" + mudancas(adm)[-1]["id"]
    cod, out = com_tty({"env": adm["env"]}, ["undo", ident], "não\n")
    assert cod != 0 and "podman rm" not in log(adm, "podman.log")
    cod, out = com_tty({"env": dict(adm["env"], **adm["dono"]("não"))}, ["undo", ident], "SIM\n")
    assert cod == 0 and "ATENÇÃO: some o contêiner velho" in out and "a pasta do projeto fica" in out, out
    assert "podman rm --force -t 5 gros-velho" in log(adm, "podman.log") and not log(adm, "kdialog.log") and not pendencias(adm)


@pytest.mark.parametrize("ficou_pronto", [False, True])
def test_undo_com_o_download_andando_para_a_tarefa_antes(adm, ficou_pronto):
    """Sem isso o undo dizia que não há contêiner, e ele nascia minutos depois."""
    t, unidade = adm["t"], "gros-tarefa-conteiner-velho.service"
    ok(adm["abrir"]().chamar("dev_container", {"acao": "criar", "nome": "velho"}))
    (t / f"rodando-{unidade}").touch()
    if ficou_pronto:                                         # o podman terminou bem na hora de parar
        (t / "pronto.json").write_text(_conteiner("velho"))
        (t / "ao-parar").write_text('cp "$TESTE/pronto.json" "$TESTE/conteineres.json"\n')
    cod, out = desfazer(adm)
    assert cod == 0 and f"systemctl --user stop -- {unidade}" in log(adm, "systemctl.log") and not (t / f"rodando-{unidade}").exists(), out
    assert ("podman rm --force -t 5 gros-velho" in log(adm, "podman.log")) is ficou_pronto and ("parou o download" in out) is not ficou_pronto, out


def test_agente_desiste_do_download_sem_janela(adm):
    c = adm["abrir"]()
    ok(c.chamar("dev_container", {"acao": "criar", "nome": "velho"}))
    (adm["t"] / "rodando-gros-tarefa-conteiner-velho.service").touch()
    assert "parou o download" in ok(c.chamar("dev_container", {"acao": "parar", "nome": "velho"}))["resumo"]
    assert "não dá para desfazer" in desfazer(adm)[1] and "podman stop" not in log(adm, "podman.log")


def test_fora_do_operador_so_as_leituras(adm):
    c = adm["abrir"](GROS_PASTA_OPERADOR="/nao/e/aqui")
    nomes = {t["name"] for t in c.pedir("tools/list")["result"]["tools"]}
    assert {"rede_teste", "repositorio_listar"} <= nomes
    assert not nomes & {"servico_criar", "rede_configurar", "agente_rotina", "repositorio_propor", "dev_banco", "dev_container", "dev_versao_instalar"}
    recusa(c.chamar("dev_banco", {"acao": "ligar"}), "perfil Dev")
