"""Pontos de restauração do agente: quem cria, de qual subvolume, o par antes/depois, a limpeza e a janela da senha.

O snapper é falso (guarda o info.xml, como o de verdade); o resto é o código do repositório, do portão ao `gros changes`.
Num btrfs de verdade, com o polkit e o sudo do 26.04: tests/btrfs-home.sh.
"""
import importlib.machinery
import importlib.util
import json
import os
import pty
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
AGENTE = RAIZ / "agent"
HOOKS = AGENTE / "hooks"

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="hooks e snapper são do Linux")

SNAPPER = '''#!/usr/bin/python3
import json, os, sys, time
R = os.path.dirname(os.path.abspath(__file__)) + "/raiz"
a = [x for x in sys.argv[1:] if x not in ("--no-dbus", "--jsonout")]
conf, verbo, resto = a[1], a[2], a[3:]
open(R + "/../snapper.log", "a").write(" ".join(a) + "\\n")
pasta = R + ("/home" if conf == "home" else "") + "/.snapshots"
os.makedirs(pasta, exist_ok=True)
def op(nome):
    return resto[resto.index(nome) + 1] if nome in resto else None
if verbo == "create":
    if os.path.exists(R + "/../quebrado"):
        sys.exit("snapper: sem espaço")
    n = max([int(d) for d in os.listdir(pasta)] or [0]) + 1
    os.mkdir(f"{pasta}/{n}")
    ud = "".join("<userdata><key>%s</key><value>%s</value></userdata>" % tuple(p.split("=")) for p in (op("--userdata") or "").split(",") if p)
    open(f"{pasta}/{n}/info.xml", "w").write(
        f"<snapshot><type>{op('--type')}</type><num>{n}</num><date>{time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime())}</date>"
        f"<pre_num>{op('--pre-number') or ''}</pre_num><description>{op('--description')}</description><cleanup>{op('--cleanup-algorithm')}</cleanup>{ud}</snapshot>")
    print(n)
elif verbo == "list":
    import xml.etree.ElementTree as ET
    itens = [{"number": 0, "type": "single"}]
    for d in sorted(os.listdir(pasta), key=int):
        r = ET.parse(f"{pasta}/{d}/info.xml").getroot()
        itens.append({"number": int(d), "type": r.findtext("type"), "date": r.findtext("date"), "description": r.findtext("description"),
                      "pre-number": int(r.findtext("pre_num") or 0) or None,
                      "userdata": {u.findtext("key"): u.findtext("value") for u in r.findall("userdata")}})
    print(json.dumps({conf: itens}))
elif verbo == "status":
    mudou = json.load(open(R + "/../status.json"))
    print("\\n".join("c..... " + m for m in mudou.get(conf + " " + resto[-1], [])))
elif verbo == "undochange" and "--input" in resto:
    open(R + "/../snapper.log", "a").write("ENTRADA " + repr(sys.stdin.read()) + "\\n")
'''


def programa(caminho, corpo):
    caminho.write_text(corpo if corpo.startswith("#!") else "#!/bin/sh\n" + corpo + "\n", encoding="utf-8")
    caminho.chmod(0o755)
    return str(caminho)


class Maquina:
    """/ e /home em btrfs separados, um pendrive em /media/pen e um ext4 em /dados, tudo dentro de `t`."""

    def __init__(self, t):
        self.t, self.raiz = t, t / "raiz"
        for d in ("raiz/.snapshots", "raiz/home/.snapshots", "configs", "etc", "conta/projeto", "run"):
            (t / d).mkdir(parents=True)
        for c in ("root", "home"):
            (t / "configs" / c).touch()
        (t / "etc/agent.level").write_text("3\n")
        (t / "status.json").write_text("{}")
        self.conta = "/home/ana"
        (t / "mountinfo").write_text("".join(f"{i} 1 0:{i} / {p} rw - {fs} x rw\n" for i, (p, fs) in enumerate((
            ("/", "btrfs"), ("/home", "btrfs"), ("/var/log", "btrfs"), ("/media/pen", "vfat"), ("/dados", "ext4"), ("/run", "tmpfs")), 30)))
        programa(t / "snapper", SNAPPER)
        comum = {"GROS_PONTOS_RUN": str(t / "run"), "GROS_SNAPPER_CONFIGS": str(t / "configs"), "GROS_SNAPPER_CMD": str(t / "snapper"),
                 "GROS_PONTOS_RAIZ": str(self.raiz), "GROS_REGISTRO_SOCK": str(t / "nao.sock"), "GROS_JOURNAL": "-"}
        # o caminho do `gros snapshot create --auto` até o ajudante do root, sem o gros no meio
        exportar = "\n".join(f"export {k}='{v}'" for k, v in comum.items())
        programa(t / "criar", f'''{exportar}
while [ "$1" != -- ]; do case "$1" in --tipo) tipo=$2 ;; --onde) onde=$2 ;; --antes) antes=$2 ;; esac; shift 2; done; shift
exec "{sys.executable}" "{AGENTE}/snapshot-criar" "$tipo" "$onde" ${{antes:+"$antes"}} "$1"''')
        self.env = {**comum, "PATH": "/usr/bin:/bin", "HOME": self.conta, "LANG": "C.UTF-8", "GROS_ETC": str(t / "etc"),
                    "GROS_ESTADO": str(t / "estado"), "GROS_ESTADO_AGENTE": str(t / "agente"), "GROS_REGISTRO_DIR": str(t / "registro"),
                    "GROS_ETC_GIT": str(t / "sem-git"), "GROS_FICHAS": str(t / "fichas"), "GROS_MOUNTINFO": str(t / "mountinfo"),
                    "GROS_SNAPSHOT_CMD": str(t / "criar"), "GROS_NOTIFY_CMD": programa(t / "avisa", f'printf "%s\\n" "$@" >> "{t}/avisos"'),
                    "CLAUDE_PROJECT_DIR": "/var/lib/gros/agent/trabalho"}

    def ajudante(self, *args, **env):
        return subprocess.run([sys.executable, str(AGENTE / "snapshot-criar"), *args], capture_output=True, text=True, env={**self.env, **env})

    def hook(self, nome, dados, **env):
        r = subprocess.run([sys.executable, str(HOOKS / nome)], input=json.dumps({"session_id": "s1", "cwd": self.conta, **dados}),
                           capture_output=True, text=True, env={**self.env, **env}, timeout=60)
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout) if r.stdout.strip() else {}

    def portao(self, comando, uso="t1", nome="Bash", **env):
        entrada = {"command": comando} if nome == "Bash" else comando
        s = self.hook("portao-de-risco", {"hook_event_name": "PreToolUse", "tool_name": nome, "tool_input": entrada, "tool_use_id": uso}, **env)
        s = s.get("hookSpecificOutput", {})
        return s.get("permissionDecision"), s.get("permissionDecisionReason", "")

    def fim(self, comando, uso="t1", nome="Bash", **mais):
        entrada = {"command": comando} if nome == "Bash" else comando
        self.hook("auditoria", {"hook_event_name": "PostToolUse", "tool_name": nome, "tool_input": entrada, "tool_use_id": uso,
                                "tool_response": {"stdout": "", "stderr": ""}, **mais})

    def envelhecer(self, segundos=30):
        """Passa o tempo para a marca do root e para as anotações da sessão, sem esperar."""
        for arq in [*(self.t / "run").glob("pontos-*.json"), *(self.t / "estado").glob("pontos/*.json")]:
            arq.write_text(re.sub(r'"ts": ([\d.]+)', lambda m: f'"ts": {float(m[1]) - segundos}', arq.read_text()))

    def pontos(self, onde="raiz"):
        achados = {}
        for d in (self.raiz / ("home/.snapshots" if onde == "home" else ".snapshots")).iterdir():
            r = ET.parse(d / "info.xml").getroot()
            achados[int(d.name)] = (r.findtext("type"), r.findtext("pre_num") or None, r.findtext("cleanup"),
                                    {u.findtext("key"): u.findtext("value") for u in r.findall("userdata")}, r.findtext("description"))
        return dict(sorted(achados.items()))

    def tipos(self, onde="raiz"):
        return {n: p[0] + (f":{p[1]}" if p[1] else "") for n, p in self.pontos(onde).items()}

    def registros(self, tipo="mudanca"):
        arq = self.t / "agente" / "mudancas.jsonl"
        return [r for r in map(json.loads, arq.read_text().splitlines()) if r["tipo"] == tipo] if arq.exists() else []


@pytest.fixture
def m(tmp_path):
    return Maquina(tmp_path)


# ---------------------------------------------------------------- 2. o ajudante que só cria

@pytest.mark.parametrize("args", [
    [], ["delete", "raiz", "1"], ["list"], ["pre", "raiz"], ["pre", "raiz", "x", "--userdata", "important=yes"], ["pre", "/", "x"],
    ["pre", "root", "x"], ["--type", "raiz", "x"], ["post", "raiz", "x"], ["post", "raiz", "1..2", "x"], ["post", "raiz", "-1", "x"],
    ["undochange", "raiz", "1..0"]])
def test_o_ajudante_so_cria(m, args):
    r = m.ajudante(*args)
    assert r.returncode == 2 and not r.stdout and not (m.t / "snapper.log").exists(), r.stderr


def test_o_ajudante_marca_limpa_a_descricao_e_anota_do_lado_do_root(m):
    r = m.ajudante("pre", "raiz", "antes:\n--cleanup-algorithm x token=abcdef123456 " + "a" * 300, PKEXEC_UID="1234", SUDO_UID="99")
    assert r.stdout == "1\n", r.stderr
    tipo, _, limpeza, dados, descricao = m.pontos()[1]
    assert (tipo, limpeza, dados) == ("pre", "gros-agent", {"origem": "gros-agent", "uid": "1234", "tipo": "pre"})
    assert "\n" not in descricao and "abcdef" not in descricao and len(descricao) <= 120
    marca = m.t / "run" / "pontos-1234.json"
    assert json.loads(marca.read_text())["raiz"]["ultimo"]["numero"] == 1 and marca.stat().st_mode & 0o777 == 0o644
    assert m.ajudante("unico", "home", "x").returncode == 0
    assert m.pontos("home")[1][2] == "number"                       # no /home não há par do apt para expulsar


def test_o_depois_so_fecha_um_ponto_do_proprio_agente(m):
    pasta = m.raiz / ".snapshots"
    for n, dados in ((1, {"origem": "apt"}), (2, {"origem": "gros-agent", "uid": "7"}), (3, {})):
        (pasta / str(n)).mkdir()
        (pasta / str(n) / "info.xml").write_text("<snapshot><type>pre</type>" + "".join(
            f"<userdata><key>{k}</key><value>{v}</value></userdata>" for k, v in dados.items()) + "</snapshot>")
        assert m.ajudante("post", "raiz", str(n), "x").returncode == 2, n
    assert m.ajudante("pre", "raiz", "x").stdout == "4\n"
    assert m.ajudante("post", "raiz", "4", "x").stdout == "5\n"
    r = m.ajudante("post", "raiz", "4", "x")
    assert r.returncode == 1 and "já tem o depois" in r.stderr
    assert m.tipos() == {1: "pre", 2: "pre", 3: "pre", 4: "pre", 5: "post:4"}


def test_o_ajudante_tem_limite_de_ritmo(m):
    codigos = [m.ajudante("unico", "raiz", "laço").returncode for _ in range(121)]
    assert codigos == [0] * 120 + [3]


def test_a_acao_do_polkit_so_vale_para_a_sessao_ativa():
    acoes = {a.get("id"): a for a in ET.parse(RAIZ / "packages/gros-agent/raiz/usr/share/polkit-1/actions/org.gros.agente.policy").iter("action")}
    a = acoes["org.gros.agente.ponto"]
    assert {e.tag: e.text for e in a.find("defaults")} == {"allow_any": "no", "allow_inactive": "no", "allow_active": "yes"}
    assert a.findtext("annotate") == "/usr/lib/gros/agent/snapshot-criar"


def carregar_gros(m, monkeypatch, **env):
    for k, v in {**m.env, **env}.items():
        monkeypatch.setenv(k, v)
    caminho = str(RAIZ / "tools/gros/gros")
    spec = importlib.util.spec_from_loader("gros_pontos", importlib.machinery.SourceFileLoader("gros_pontos", caminho))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("polkit,esperado", [
    ("shift; echo 12; exit 0", "pkexec"),                                          # sessão ativa
    ("echo 'Not authorized' >&2; exit 127", "pkexec sudo"),                        # ssh, serviço
    ("echo 'pontos demais' >&2; exit 3", "pkexec")])                               # quem recusou foi o ajudante: não insiste
def test_create_auto_vai_pelo_polkit_e_cai_no_sudo(m, monkeypatch, capfd, polkit, esperado):
    if os.geteuid() == 0:
        pytest.skip("como root o ajudante roda direto")
    b = m.t / "bin"
    b.mkdir()
    for nome, corpo in (("pkexec", polkit), ("sudo", "echo 13")):
        programa(b / nome, f'echo "{nome} $*" >> "{m.t}/chamadas"\n{corpo}')
    (m.t / "lib/agent").mkdir(parents=True)
    programa(m.t / "lib/agent/snapshot-criar", "exit 9")
    gros = carregar_gros(m, monkeypatch, PATH=f"{b}:/usr/bin:/bin", GROS_LIB=str(m.t / "lib"))
    monkeypatch.setattr(sys, "stdin", open(os.devnull))
    gros.exigir_snapper = lambda: None
    ap = __import__("argparse").ArgumentParser()
    gros.MODULOS_DA_CASA["snapshot"].registrar(ap.add_subparsers(), gros.PRINCIPAL)
    a = ap.parse_args(["snapshot", "create", "--auto", "--tipo", "post", "--onde", "home", "--antes", "4", "--", "-- depois: rm"])
    with pytest.raises(SystemExit) as fim:
        a.f(a)
    chamadas = (m.t / "chamadas").read_text().splitlines()
    assert " ".join(c.split()[0] for c in chamadas) == esperado
    assert chamadas[0] == f"pkexec --disable-internal-agent {m.t}/lib/agent/snapshot-criar post home 4 -- depois: rm"
    assert fim.value.code == (3 if "demais" in polkit else 0) and ("sudo" not in esperado or chamadas[1].startswith("sudo -n "))


# ---------------------------------------------------------------- 3. o par

def test_acao_demorada_ganha_o_depois_na_hora_e_o_registro_sabe(m):
    d, motivo = m.portao("sudo apt install -y htop")
    assert d == "allow" and "snapshot criado (1 da raiz)" in motivo
    m.envelhecer()
    m.fim("sudo apt install -y htop")
    assert m.tipos() == {1: "pre", 2: "post:1"} and m.tipos("home") == {}
    r, = m.registros()
    assert (r["snapshot_antes"], r["snapshot_depois"]) == (1, 2) and "home_antes" not in r


def test_rajada_de_20_s_e_um_par_so(m):
    for i in range(5):
        assert m.portao(f"sudo touch /etc/x{i}", f"t{i}")[0] == "allow"
        m.fim(f"sudo touch /etc/x{i}", f"t{i}")
    assert m.tipos() == {1: "pre"}
    fim = m.hook("resumo", {"hook_event_name": "Stop"})
    assert m.tipos() == {1: "pre", 2: "post:1"} and "5 mudança(s)" in fim["systemMessage"]
    assert [r["par"] for r in m.registros("aviso")] == [{"onde": "raiz", "antes": 1, "depois": 2, "acoes": 5}]
    # fechado, ele não serve mais de "antes"
    m.portao("sudo touch /etc/y", "t9")
    assert m.tipos() == {1: "pre", 2: "post:1", 3: "pre"}


def test_o_depois_de_a_sai_antes_de_b_comecar(m):
    """Se saísse só no fim de B, desfazer A levaria junto o que B fez."""
    m.portao("sudo touch /etc/a", "a")
    m.fim("sudo touch /etc/a", "a")
    m.envelhecer()
    m.portao("sudo touch /etc/b", "b")
    assert m.tipos() == {1: "pre", 2: "post:1", 3: "pre"}


def test_acao_que_ainda_roda_segura_o_par(m):
    m.portao("sudo apt install -y a", "a")
    m.portao("sudo touch /etc/b", "b")
    m.envelhecer()
    m.fim("sudo touch /etc/b", "b")
    assert m.tipos() == {1: "pre"}
    m.fim("sudo apt install -y a", "a")
    assert m.tipos() == {1: "pre", 2: "post:1"}


def test_resposta_interrompida_fecha_no_fim_da_sessao(m):
    m.portao("sudo touch /etc/a")
    m.fim("sudo touch /etc/a")
    m.hook("fechamento", {"hook_event_name": "SessionEnd"})
    assert m.tipos() == {1: "pre", 2: "post:1"}


def test_comando_em_segundo_plano_nao_ganha_depois_mentiroso(m):
    m.portao("sudo apt install -y a")
    m.envelhecer()
    m.fim("sudo apt install -y a", tool_response={"stdout": "", "stderr": "", "backgroundTaskId": "b1"})
    assert m.tipos() == {1: "pre"} and "snapshot_depois" not in m.registros()[0]


def test_leitura_nao_tira_ponto(m):
    m.portao("ls /etc")
    m.fim("ls /etc")
    assert m.tipos() == {}


# ---------------------------------------------------------------- 3. a limpeza não mexe nos pares do apt

def carregar_limpeza():
    spec = importlib.util.spec_from_loader("limpeza", importlib.machinery.SourceFileLoader("limpeza", str(AGENTE / "snapshot-limpeza")))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _p(ts, tipo=None, pre=0, origem="gros-agent"):
    return {"pre": pre, "ts": ts, "dados": {"origem": origem, **({"tipo": tipo} if tipo else {})}}


def test_vinte_acoes_nao_expulsam_os_pares_do_apt():
    limpeza, agora = carregar_limpeza(), 10 ** 9
    todos = {}
    for i in range(20):                                                  # 10 pares do apt, os mais velhos de todos
        todos[i + 1] = _p(agora - 9 * 86400, pre=i if i % 2 else 0, origem="apt")
    for i in range(20):
        todos |= {100 + 2 * i: _p(agora - 7200 + i, "pre"), 101 + 2 * i: _p(agora - 7200 + i, "post", 100 + 2 * i)}
    todos |= {200 + i: _p(agora - 7200, t) for i, t in enumerate(["sessao"] * 5 + ["unico"] * 5 + ["pre"] * 5)}
    todos |= {300: _p(agora - 7200), 301: _p(agora - 7200, "x", origem="dono")}
    assert limpeza.a_apagar(todos, agora, False) == [*range(100, 120), 200, 201, 205, 206, 210, 211]
    apertado = limpeza.a_apagar(todos, agora, True)
    assert not set(apertado) & {*range(1, 21), 300, 301, 136, 137, 138, 139} and len(apertado) == 36 + 12


def test_ponto_novo_nao_sai_e_o_de_14_dias_sai():
    limpeza, agora = carregar_limpeza(), 10 ** 9
    novos = {i: _p(agora - 60, "sessao") for i in range(1, 9)}
    assert limpeza.a_apagar(novos, agora, True) == []
    assert limpeza.a_apagar({1: _p(agora - 15 * 86400, "pre"), 2: _p(agora - 15 * 86400, "post", 1), 3: _p(agora - 60, "pre")}, agora, False) == [1, 2]


def test_a_limpeza_roda_no_snapper_e_so_apaga_os_do_agente(m):
    for i in range(6):
        assert m.ajudante("sessao", "raiz", "x").returncode == 0
    for d in (m.raiz / ".snapshots").iterdir():
        t = d / "info.xml"
        t.write_text(re.sub(r"<date>.*</date>", time.strftime("<date>%Y-%m-%d %H:%M:%S</date>", time.gmtime(time.time() - 7200)), t.read_text()))
    r = subprocess.run([sys.executable, str(AGENTE / "snapshot-limpeza")], capture_output=True, text=True, env=m.env)
    assert r.returncode == 0, r.stderr
    ultima = (m.t / "snapper.log").read_text().splitlines()[-1]
    assert re.fullmatch(r"-c root delete 1 2 3( 4 5)?", ultima), ultima           # com o disco do teste cheio, saem mais
    dropin = (RAIZ / "packages/gros-agent/raiz/usr/lib/systemd/system/snapper-cleanup.service.d/10-gros-agent.conf").read_text()
    assert "ExecStartPost=-+/usr/lib/gros/agent/snapshot-limpeza" in dropin


# ---------------------------------------------------------------- 4. o subvolume certo

@pytest.mark.parametrize("comando,onde,fora", [
    ("sudo apt install -y htop", {"raiz"}, 0), ("sudo cp /home/ana/x /etc/hosts", {"raiz"}, 0),
    ("rm -rf ~/Documentos", {"home"}, 0), ("rm -rf /home/ana/a /etc/b", {"raiz", "home"}, 0),
    ("mv ~/a /media/pen/", {"home"}, 1), ("rm -rf /media/pen/fotos", set(), 1), ("rm -rf /dados/x", set(), 1),
    ("sudo truncate -s0 /var/log/x.log", set(), 1), ('rm -rf "$D"', {"raiz", "home"}, 0), ("cd ~/x && rm -rf *", {"home"}, 0),
    ("find ~/x -name '*.o' -delete", {"home"}, 0), ("rm -rf '/home/ana/com espaço'", {"home"}, 0),
    ("sudo sed -i s/a/b/ /etc/x && sudo touch /etc/y", {"raiz"}, 0), ("echo x | sudo tee /etc/x", {"raiz"}, 0),
    ("sudo python3 /home/ana/mexe.py", {"raiz", "home"}, 0), ("rm -f /tmp/x", {"raiz"}, 0)])
def test_o_ponto_e_do_subvolume_que_a_acao_mexe(m, comando, onde, fora):
    codigo = ("import json, pontos, sys\na = pontos.alcance('Bash', {'command': sys.argv[1]}, '/home/ana')\n"
              "print(json.dumps([sorted(a.onde), a.fora, a.caminhos]))")
    r = subprocess.run([sys.executable, "-c", codigo, comando], capture_output=True, text=True, env={**m.env, "PYTHONPATH": str(AGENTE)})
    lugares, de_fora, caminhos = json.loads(r.stdout or "null") or pytest.fail(r.stderr)
    assert set(lugares) == onde and len(de_fora) == fora, (lugares, de_fora)
    if "espaço" in comando:
        assert caminhos == ["/home/ana/com espaço"]
    if "sed" in comando or "$D" in comando or "apt" in comando or "python3" in comando:
        assert caminhos is None                                       # não dá para saber: a lista não pode mentir


def test_apagar_pasta_do_home_no_nivel_3_tira_o_ponto_do_home(m):
    d, motivo = m.portao("rm -rf ~/Documentos")
    assert d == "allow" and "(1 do /home)" in motivo, motivo
    assert m.tipos() == {} and m.tipos("home") == {1: "pre"}
    m.fim("rm -rf ~/Documentos")
    r, = m.registros()
    assert r["home_antes"] == 1 and r["caminhos"] == ["/home/ana/Documentos"] and "snapshot_antes" not in r


@pytest.mark.parametrize("comando,lugar", [("rm -rf /media/pen/fotos", "/media/pen/fotos"), ("rm -rf /etc/b /dados/x", "/dados/x")])
def test_sem_cobertura_pergunta_e_diz_onde(m, comando, lugar):
    d, motivo = m.portao(comando)
    assert d == "ask" and f"nenhum snapshot cobre {lugar}" in motivo and "Seguir sem como desfazer?" in motivo


def test_home_sem_configuracao_do_snapper_conta_como_sem_snapshot(m):
    (m.t / "configs/home").unlink()
    assert m.portao("rm -rf ~/Documentos")[0] == "ask"
    assert m.portao("sudo apt install -y htop")[0] == "allow"


def test_snapper_quebrado_pergunta_e_diz_por_que(m):
    (m.t / "quebrado").touch()
    d, motivo = m.portao("rm -rf ~/Documentos")
    assert d == "ask" and "não consegui criar snapshot (home: " in motivo and "sem espaço" in motivo


# ---------------------------------------------------------------- 3 e 4. gros changes undo

def desfazer(m, ident, status, digitar="SIM\n"):
    (m.t / "status.json").write_text(json.dumps(status))
    b = m.t / "bin"
    b.mkdir(exist_ok=True)
    programa(b / "sudo", 'while [ "${1#-}" != "$1" ]; do shift; done; [ $# = 0 ] || exec "$@"')
    mestre, escravo = pty.openpty()
    p = subprocess.Popen([sys.executable, str(RAIZ / "tools/gros/gros"), "changes", "undo", ident], stdin=escravo, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, env={**m.env, "PATH": f"{b}:/usr/bin:/bin", "GROS_AGENT_DIR": str(AGENTE),
                                                        "GROS_APT_HISTORY": "/nada", "GROS_ETC_REPO": "/nada", "GROS_REGISTRO_ANTIGO": "/nada"})
    os.close(escravo)
    os.write(mestre, digitar.encode())
    saida = p.communicate(timeout=60)[0].decode()
    os.close(mestre)
    linhas = (m.t / "snapper.log").read_text().splitlines()
    return p.returncode, saida, [x for x in linhas if "undochange" in x or x.startswith("ENTRADA")]


def acao(m, comando, uso):
    m.portao(comando, uso)
    m.envelhecer()
    m.fim(comando, uso)
    return "ag-" + m.registros()[-1]["id"]


def test_desfazer_volta_so_os_arquivos_da_acao(m):
    ident = acao(m, "rm -rf ~/Docs '~/com espaço'", "a")
    status = {"home 1..2": ["/home/ana/Docs", "/home/ana/Docs/a b.txt", "/home/ana/Docsx/outro", "/home/ana/nota.md"],
              "home 2..0": ["/home/ana/Docs/a b.txt"]}
    cod, saida, feito = desfazer(m, ident, status)
    assert cod == 0 and feito == ["-c home undochange 1..2 /home/ana/Docs /home/ana/Docs/a b.txt"], saida
    assert "par 1..2 do /home" in saida and "1 destes arquivos mudaram de novo" in saida and "nota.md" not in saida


def test_desfazer_sem_saber_os_caminhos_tira_o_historico_e_o_ruido(m):
    ident = acao(m, "sudo apt install -y htop", "a")
    muitos = [f"/usr/share/htop/{i}" for i in range(30)]
    cod, saida, feito = desfazer(m, ident, {"root 1..2": ["/etc/.git/index", "/var/lib/systemd/random-seed", "/usr/bin/htop", *muitos]})
    assert cod == 0 and feito[0] == "-c root undochange --input /dev/stdin 1..2", saida
    assert feito[1] == "ENTRADA " + repr("\n".join(["/usr/bin/htop", *muitos]) + "\n") and "31 arquivo(s)" in saida


def test_desfazer_ponto_ja_apagado_diz_isso(m):
    ident = acao(m, "rm -rf ~/Docs", "a")
    shutil.rmtree(m.raiz / "home/.snapshots/2")
    cod, saida, feito = desfazer(m, ident, {})
    assert cod == 1 and "já foram apagados" in saida and not feito


def test_desfazer_na_rajada_avisa_das_vizinhas(m):
    for uso in ("a", "b"):
        m.portao("sudo dpkg-reconfigure x", uso)
        m.fim("sudo dpkg-reconfigure x", uso)
    m.hook("resumo", {"hook_event_name": "Stop"})
    cod, saida, feito = desfazer(m, "ag-" + m.registros()[0]["id"], {"root 1..2": ["/etc/x"]}, "não\n")
    assert cod == 1 and "mais 1 ação(ões)" in saida and "par 1..2 da raiz" in saida and not feito


def test_par_do_agente_so_aparece_na_lista_do_snapper_com_tudo(m, monkeypatch):
    acao(m, "sudo apt install -y htop", "a")
    amb = {**m.env, "GROS_AGENT_DIR": str(AGENTE), "GROS_APT_HISTORY": "/nada", "GROS_ETC_REPO": "/nada"}
    b = m.t / "bin"
    b.mkdir()
    programa(b / "sudo", 'shift; exec "$@"')
    amb["PATH"] = f"{b}:/usr/bin:/bin"

    def ids(*mais):
        r = subprocess.run([sys.executable, str(RAIZ / "tools/gros/gros"), "changes", "list", "--json", "--origem", "snapper", *mais],
                           capture_output=True, text=True, env=amb)
        return [i["id"] for i in json.loads(r.stdout)]
    assert ids() == [] and ids("--tudo") == ["snap-1-2"]


# ---------------------------------------------------------------- 5. o ponto da sessão

def abrir(m, origem="startup", **env):
    m.hook("ponto-da-sessao", {"hook_event_name": "SessionStart", "source": origem}, **env)
    arq = m.t / "estado/ponto-da-sessao/s1.json"
    for _ in range(100):
        if arq.exists() and arq.read_text():
            return json.loads(arq.read_text())
        time.sleep(0.05)
    return None


def test_sessao_abre_com_um_ponto_e_o_resumo_diz_como_voltar(m):
    assert abrir(m) == {"raiz": 1, "home": 1}
    assert m.pontos()[1][3]["tipo"] == "sessao"
    m.portao("sudo touch /etc/a")
    m.fim("sudo touch /etc/a")
    fim = m.hook("resumo", {"hook_event_name": "Stop"})["systemMessage"]
    assert "começo da sessão: gros snapshot undo 1" in fim and "/home" not in fim
    assert "começo da sessão" in (m.t / "avisos").read_text()


def test_sessao_reaproveita_ponto_novo_mas_nao_um_antes(m):
    assert abrir(m) == {"raiz": 1, "home": 1}
    (m.t / "estado/ponto-da-sessao/s1.json").unlink()
    m.envelhecer(300)
    assert abrir(m, "resume") == {"raiz": 1, "home": 1}
    m.portao("sudo touch /etc/a")                                      # depois deste, a raiz já mudou
    (m.t / "estado/ponto-da-sessao/s1.json").unlink()
    assert abrir(m) == {"raiz": 3, "home": 1}
    m.envelhecer(700)
    (m.t / "estado/ponto-da-sessao/s1.json").unlink()
    assert abrir(m) == {"raiz": 4, "home": 2}


def test_sessao_dev_so_tira_do_home(m):
    assert abrir(m, CLAUDE_PROJECT_DIR="/home/ana/projeto") == {"home": 1} and m.tipos() == {}


@pytest.mark.parametrize("origem,muda", [("compact", {}), ("clear", {}), ("startup", {"GROS_ROTINA": "x"}), ("startup", "0"), ("startup", "parado")])
def test_sessao_que_nao_abre_de_verdade_nao_tira(m, origem, muda):
    if muda == "0":
        (m.t / "etc/agent.level").write_text("0\n")
    elif muda:
        (m.t / "etc/agent.disabled").touch()
    m.hook("ponto-da-sessao", {"hook_event_name": "SessionStart", "source": origem}, **(muda if isinstance(muda, dict) else {}))
    time.sleep(0.5)
    assert m.tipos() == {} and not (m.t / "estado/ponto-da-sessao").exists()


def test_a_abertura_nao_espera_o_snapshot(m):
    programa(m.t / "lento", "sleep 5; echo 1")
    t = time.monotonic()
    m.hook("ponto-da-sessao", {"hook_event_name": "SessionStart", "source": "startup"}, GROS_SNAPSHOT_CMD=str(m.t / "lento"))
    assert time.monotonic() - t < 3


@pytest.mark.parametrize("pasta,poe", [("/var/lib/gros/agent/trabalho", True), ("/home/ana/projeto", False)])
def test_so_o_operador_ganha_o_atalho_do_sudo(m, pasta, poe):
    arq = m.t / "env.sh"
    m.hook("ponto-da-sessao", {"hook_event_name": "SessionStart", "source": "compact"}, CLAUDE_ENV_FILE=str(arq), CLAUDE_PROJECT_DIR=pasta)
    assert (arq.read_text() if arq.exists() else "") == (f'export PATH="{AGENTE}/bin:$PATH"\n' if poe else "")


# ---------------------------------------------------------------- 1. a senha

def senha(m, status="Name:\tsudo\nUid:\t1000\t0\t0\t0\n", args=("sudo", "-A", "apt", "install", "ht<op"), kdialog=None, **env):
    """Roda o pedir-senha com um /proc em que o pai (este processo) é o que se quiser."""
    pai = m.t / "proc" / str(os.getpid())
    pai.mkdir(parents=True, exist_ok=True)
    (pai / "status").write_text(status)
    (pai / "cmdline").write_bytes(b"".join(a.encode() + b"\0" for a in args))
    kd = programa(m.t / "kdialog", kdialog or f'printf "%s\\n" "$@" > "{m.t}/janela"; env > "{m.t}/janela.env"; echo segredo123')
    return subprocess.run([sys.executable, str(AGENTE / "pedir-senha"), "Password: "], capture_output=True, text=True,
                          env={**m.env, "GROS_PROC": str(m.t / "proc"), "GROS_KDIALOG": kd, "WAYLAND_DISPLAY": "w0", "LD_PRELOAD": "", **env})


@pytest.fixture
def sem_root():
    if os.geteuid() == 0:
        pytest.skip("o pedir-senha nunca roda como root")


def test_a_janela_mostra_o_comando_do_sudo_e_a_senha_so_sai_no_cano(m, sem_root):
    r = senha(m)
    assert r.returncode == 0 and r.stdout == "segredo123\n" and "segredo" not in r.stderr
    janela = (m.t / "janela").read_text()
    assert "apt install &#x27;ht&lt;op&#x27;" in janela and "--password" in janela and "-A" not in janela
    guardado = [a for a in m.t.rglob("*") if a.is_file() and a.name != "kdialog" and b"segredo" in a.read_bytes()]
    assert not guardado
    codigo = (AGENTE / "pedir-senha").read_text(encoding="utf-8")
    assert "stdout=" not in codigo and "capture_output" not in codigo, "a senha não pode passar pela memória daqui"


def test_quem_cancelou_nao_ve_a_janela_de_novo_e_quem_errou_sabe(m, sem_root):
    """O sudo chama o askpass três vezes; com o cancelar não valendo, a janela voltaria duas vezes."""
    assert senha(m).returncode == 0 and "não conferiu" not in (m.t / "janela").read_text()
    assert senha(m).returncode == 0 and "não conferiu" in (m.t / "janela").read_text()
    assert "cancelou" in senha(m, kdialog="exit 1").stderr
    (m.t / "janela").unlink()
    r = senha(m)
    assert r.returncode == 1 and "já fechou" in r.stderr and not (m.t / "janela").exists()


def test_a_janela_tira_so_o_envelope_do_gros_mcp(m, sem_root):
    env = ["sudo", "-A", "--", "/usr/bin/env", "LC_ALL=C.UTF-8", "GROS_MCP_PROGRAMA=1"]
    senha(m, args=[*env, "/usr/bin/timeout", "--signal=TERM", "--kill-after=10", "300", "/usr/bin/apt-get", "update"])
    assert ">/usr/bin/apt-get update<" in (m.t / "janela").read_text()
    senha(m, args=[*env, "LD_PRELOAD=/tmp/x", "/usr/bin/apt-get", "update"])
    assert "LD_PRELOAD=/tmp/x" in (m.t / "janela").read_text()


@pytest.mark.parametrize("status,env,porque", [
    ("Name:\tbash\nUid:\t1000\t1000\t1000\t1000\n", {}, "não foi o sudo"),
    ("Name:\tsudo\nUid:\t1000\t1000\t1000\t1000\n", {}, "não foi o sudo"),                       # um programa que se chama sudo
    (None, {"GROS_ROTINA": "ia-x"}, "rotina"), (None, {"GROS_APROVACAO_NA_TELA": "0"}, "celular"),
    (None, {"WAYLAND_DISPLAY": ""}, "sessão gráfica"), (None, {"nivel": "0"}, "desligado")])
def test_a_janela_nao_abre_sem_o_sudo_ou_sem_tela(m, sem_root, status, env, porque):
    if env.pop("nivel", None):
        (m.t / "etc/agent.level").write_text("0\n")
    r = senha(m, **({"status": status} if status else {}), **env)
    assert r.returncode == 1 and porque in r.stderr and not r.stdout and not (m.t / "janela").exists()


def test_cancelar_a_janela_nao_entrega_nada(m, sem_root):
    r = senha(m, kdialog="exit 1")
    assert r.returncode == 1 and r.stdout == "" and "cancelou" in r.stderr


def test_o_que_e_barrado_sempre_nem_abre_a_janela(m, sem_root):
    r = senha(m, args=("sudo", "-A", "rm", "-rf", "/.snapshots/3"))
    assert r.returncode == 1 and "bloqueado sempre" in r.stderr and not (m.t / "janela").exists()


def test_as_sessoes_do_claude_sabem_onde_pedir_a_senha():
    base = json.loads((RAIZ / "packages/gros-agent/raiz/etc/claude-code/managed-settings.d/10-gros-base.json").read_text())
    assert base["env"] == {"SUDO_ASKPASS": "/usr/lib/gros/agent/pedir-senha"}
    assert "snapshot-criar snapshot-limpeza pedir-senha" in (RAIZ / "packages/gros-agent/montar.d/30-pontos.sh").read_text()


@pytest.mark.parametrize("nivel,intermediario,args,sai", [
    ("1", False, ["apt", "install", "x y"], "-A apt install x y"), ("3", False, ["-u", "ana", "id"], "-A -u ana id"),
    ("3", True, ["apt", "update"], "-n /usr/lib/gros/agent/sudo-portao apt update"), ("1", True, ["apt", "update"], "-A apt update"),
    ("1", False, ["-k"], "-k"), ("1", False, [], "")])
def test_o_atalho_escolhe_por_onde_a_senha_vem(m, nivel, intermediario, args, sai):
    """O sudo-rs do 26.04 só usa o SUDO_ASKPASS com -A."""
    falso = programa(m.t / "sudo-de-verdade", 'echo "$SUDO_ASKPASS|$*"')
    (m.t / "etc/agent.level").write_text(nivel + "\n")
    if intermediario:
        (m.t / "etc/sudo-intermediario").touch()
    texto = (AGENTE / "bin/sudo").read_text().replace("/usr/bin/sudo", falso).replace("/etc/gros", str(m.t / "etc"))
    r = subprocess.run([programa(m.t / "atalho", texto), *args], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"},
                       stdin=subprocess.DEVNULL, start_new_session=True)
    assert r.stdout == ("/usr/lib/gros/agent/pedir-senha|" if sai.startswith("-A") else "|") + sai + "\n", r.stderr


# ---------------------------------------------------------------- 6. doctor, limpar-antigos e a frase

def doctor(m, monkeypatch, root, **troca):
    gros = carregar_gros(m, monkeypatch)
    spec = importlib.util.spec_from_file_location("doctor_snapshots_teste", RAIZ / "tools/gros/cli/doctor_snapshots.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    modulo.registrar(None, gros)
    extra = next(e for e in gros.CHECAGENS_EXTRAS if e.__name__ == "checagens_snapshots")
    g = extra.__globals__
    g["CONFIGS"] = str(m.t / "configs")
    g["SUBVOLUMES"] = (("snapshots da raiz", str(m.raiz), "root"), ("snapshots do /home", str(m.raiz / "home"), "home"))
    monkeypatch.setattr(os, "geteuid", lambda: 0 if root else 1000)
    uso = troca.get("livre", 50)
    monkeypatch.setattr(g["shutil"], "disk_usage", lambda p: __import__("collections").namedtuple("U", "total used free")(100, 100 - uso, uso))
    gros.saida = lambda args: ("ID 300 gen 9 top level 5 path @gros-antigos/@-20261120-102231\n"
                               "ID 301 gen 9 top level 5 path @gros-antigos/@-20261120-102231/var/lib/portables\nID 256 gen 1 top level 5 path @"
                               if "subvolume" in args else None)
    return {t: (e, d) for e, t, d in extra()}


def test_doctor_conta_os_snapshots_e_as_raizes_guardadas(m, monkeypatch):
    m.ajudante("pre", "raiz", "antes: apt")
    m.ajudante("unico", "raiz", "x")
    d = doctor(m, monkeypatch, root=True)
    assert d["snapshots da raiz"][1].startswith("2; o mais antigo é o 1, de 20") and "antes: apt" in d["snapshots da raiz"][1]
    assert d["snapshots do /home"][1] == "nenhum ainda" and d["espaço para snapshots"][0] == "ok"
    assert "1 guardada(s)" in d["raízes antigas"][1] and "20/11/2026 10:22" in d["raízes antigas"][1] and "limpar-antigos" in d["raízes antigas"][1]


def test_doctor_avisa_pouco_espaco_e_sem_root_diz_como_ver(m, monkeypatch):
    (m.t / "configs/root").write_text('FREE_LIMIT="0.3"\n')
    d = doctor(m, monkeypatch, root=False, livre=25)
    assert d["espaço para snapshots"][0] == "aviso" and "abaixo de 30%" in d["espaço para snapshots"][1]
    assert "sudo gros doctor" in d["snapshots"][1] and "raízes antigas" not in d


@pytest.mark.parametrize("env", [{}, {"CLAUDECODE": "1"}])
def test_limpar_antigos_e_so_do_dono_num_terminal(m, env):
    r = subprocess.run([sys.executable, str(RAIZ / "tools/gros/gros"), "snapshot", "limpar-antigos"], capture_output=True, text=True,
                       env={**m.env, **env}, stdin=subprocess.DEVNULL)
    assert r.returncode == 1 and "só você" in r.stderr


def test_a_volta_diz_que_bancos_e_docker_nao_mudam(m, monkeypatch):
    gros = carregar_gros(m, monkeypatch)
    assert all(x in gros.NAO_VOLTA for x in ("/home", "/var/log", "bags", "bancos", "Docker"))
