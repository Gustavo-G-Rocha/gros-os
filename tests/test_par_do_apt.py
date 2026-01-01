"""Contrato snapper-apt (gros-core, ADR 0013) × gros changes (ADR 0012), achado da junção.

O snapper-apt cria o par pre/post de cada apt com a descrição do comando que chamou o apt. A atualização
automática vira "unattended-upgrade (atualização automática)" e o Discover vira "PackageKit (Discover)",
nenhuma com "apt" no texto, e o `gros changes undo apt-…` não achava o par. Agora o snapper-apt marca os
dois snapshots com origem=apt e o gros changes casa por essa marca.

Aqui roda o snapper-apt DE VERDADE (cópia com os caminhos de /etc apontando para uma pasta temporária),
chamado do mesmo jeito que o apt chama (processo "avô" -> sh -c -> snapper-apt), contra um snapper falso
que guarda os snapshots num JSON e os devolve no `--jsonout list`. Depois o gros changes lê esse estado.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
GROS = RAIZ / "tools" / "gros" / "gros"
SNAPPER_APT = RAIZ / "packages/gros-core/raiz/usr/lib/gros/snapper-apt"

pytestmark = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("sh") or not Path("/proc/self/stat").exists(),
                                reason="Linux com /proc")

SNAPPER_FALSO = r'''
import json, os, sys
from datetime import datetime
estado = os.environ["SNAPPER_FALSO_ESTADO"]
lista = json.load(open(estado)) if os.path.exists(estado) else []
a = sys.argv[1:]
if "--jsonout" in a and "list" in a:
    print(json.dumps({"root": lista}))
    sys.exit(0)
if "create" in a:
    def val(*nomes):
        for n in nomes:
            if n in a:
                return a[a.index(n) + 1]
        return None
    ud = val("-u", "--userdata")
    s = {"subvolume": "/", "number": max([x["number"] for x in lista] + [0]) + 1, "type": val("-t", "--type"),
         "pre-number": int(val("--pre-number")) if val("--pre-number") else None,
         "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "user": "root", "cleanup": val("-c"),
         "description": val("-d", "--description") or "",
         "userdata": dict(kv.split("=", 1) for kv in ud.split(",")) if ud else None}
    lista.append(s)
    json.dump(lista, open(estado, "w"))
    if "-p" in a or "--print-number" in a:
        print(s["number"])
    sys.exit(0)
if "cleanup" in a or "status" in a:
    sys.exit(0)
sys.exit(1)
'''


@pytest.fixture
def amb(tmp_path):
    etc = tmp_path / "etc"
    (etc / "gros").mkdir(parents=True)
    (etc / "gros" / "snapshots-do-apt").write_text("")
    (etc / "snapper" / "configs").mkdir(parents=True)
    (etc / "snapper" / "configs" / "root").write_text('SUBVOLUME="/"\n')
    (etc / "default").mkdir()
    (etc / "default" / "snapper").write_text('DISABLE_APT_SNAPSHOT="yes"\n')   # como o gros-primeiro-boot deixa
    # o snapper-apt com os caminhos do sistema trocados pelos da pasta temporária
    s = SNAPPER_APT.read_text(encoding="utf-8")
    for velho in ("/etc/gros/snapshots-do-apt", "/etc/snapper/configs/root", "/etc/default/snapper",
                  "ESTADO=/var/tmp/gros-snapper-apt", "RODADA=/run/gros/", "ULTIMA=/var/lib/gros/"):
        assert velho in s, f"snapper-apt mudou: não acho '{velho}' (ajuste este teste)"
        novo = velho.replace("=/", f"={tmp_path}/") if "=" in velho else str(tmp_path) + velho
        s = s.replace(velho, novo)
    codigo = "\n".join(l for l in s.splitlines() if not l.lstrip().startswith("#"))   # comentário não conta
    assert "/etc/" not in codigo.replace(str(tmp_path) + "/etc/", ""), "o snapper-apt lê outro caminho do /etc"
    (tmp_path / "var/tmp").mkdir(parents=True)
    copia = tmp_path / "snapper-apt"
    copia.write_text(s)
    copia.chmod(0o755)

    bin_ = tmp_path / "bin"
    bin_.mkdir()
    snapper = bin_ / "snapper"
    snapper.write_text(f"#!{sys.executable}\n" + SNAPPER_FALSO)
    snapper.chmod(0o755)
    sudo = bin_ / "sudo"                                   # só repassa (o gros tenta 'sudo -n snapper status')
    sudo.write_text('#!/bin/sh\nwhile [ "${1#-}" != "$1" ]; do shift; done; exec "$@"\n')
    sudo.chmod(0o755)
    # mesmo fuso do teste (sem TZ próprio): a hora do snapper falso e a do history.log têm de bater
    env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", SNAPPER_FALSO_ESTADO=str(tmp_path / "snapper.json"),
               LANG="C.UTF-8")
    return {"tmp": tmp_path, "bin": bin_, "copia": copia, "env": env}


def _linhas_do_apt(amb) -> dict:
    """Os comandos de verdade do 80gros-snapper (DPkg::Pre-Invoke/Post-Invoke), apontando para a cópia."""
    conf = (RAIZ / "packages/gros-core/raiz/etc/apt/apt.conf.d/80gros-snapper").read_text(encoding="utf-8")
    linhas = {}
    for fase, chave in (("pre", "DPkg::Pre-Invoke"), ("post", "DPkg::Post-Invoke")):
        m = re.search(re.escape(chave) + r'\s*\{\s*"([^"]*)"', conf)
        assert m, f"80gros-snapper sem {chave}"
        assert f"/usr/lib/gros/snapper-apt {fase}" in m.group(1)
        linhas[fase] = m.group(1).replace("/usr/lib/gros/snapper-apt", str(amb["copia"]))
    return linhas


def _como_o_apt_chama(amb, quem: str):
    """Processo "avô" com o nome de quem rodou o apt (unattended-upgrade, packagekitd) -> sh -c <linha do
    80gros-snapper> -> snapper-apt: o apt roda cada DPkg::Pre-Invoke/Post-Invoke com /bin/sh -c."""
    linhas = _linhas_do_apt(amb)
    avo = amb["bin"] / quem
    avo.write_text("#!/bin/sh\n"
                   f"sh -c {shlex.quote(linhas['pre'])}\nsleep 1\nsh -c {shlex.quote(linhas['post'])}\n")
    avo.chmod(0o755)
    r = subprocess.run([str(avo)], env=amb["env"], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads((amb["tmp"] / "snapper.json").read_text())


def _history_sem_commandline(amb, inicio: datetime) -> str:
    """Entrada do history.log como a da atualização automática (sem Commandline nem Requested-By)."""
    fim = inicio + timedelta(seconds=3)
    h = amb["tmp"] / "history.log"
    h.write_text(f"\nStart-Date: {inicio:%Y-%m-%d  %H:%M:%S}\n"
                 "Upgrade: libssl3t64:amd64 (3.4.1-1ubuntu1, 3.4.1-1ubuntu1.1)\n"
                 f"End-Date: {fim:%Y-%m-%d  %H:%M:%S}\n")
    return f"apt-{inicio:%Y%m%d%H%M%S}"


def _gros_changes(amb, *args):
    t = amb["tmp"]
    env = dict(amb["env"], GROS_APT_HISTORY=str(t / "history.log"), GROS_ETC_REPO=str(t / "sem-etc"),
               GROS_SNAPPER_CMD=str(amb["bin"] / "snapper"), GROS_ESTADO_AGENTE=str(t / "estado-agente"),
               GROS_REGISTRO_DIR=str(t / "sem-registro"), GROS_REGISTRO_SOCK=str(t / "sem.sock"),
               GROS_AGENT_DIR=str(RAIZ / "agent"), GROS_JOURNAL="-", GROS_ETC=str(t / "etc-gros"))
    return subprocess.run([sys.executable, str(GROS), "changes", *args], capture_output=True, text=True, env=env,
                          timeout=60, stdin=subprocess.DEVNULL)


@pytest.mark.parametrize("quem,descricao", [
    ("unattended-upgrade", "unattended-upgrade (atualização automática)"),
    ("packagekitd", "PackageKit (Discover)"),
])
def test_undo_do_apt_acha_o_par_da_atualizacao_automatica_e_do_discover(amb, quem, descricao):
    inicio = datetime.now().replace(microsecond=0)
    snaps = _como_o_apt_chama(amb, quem)
    pre, pos = snaps
    assert pre["type"] == "pre" and pos["type"] == "post" and pos["pre-number"] == pre["number"]
    assert pre["description"] == pos["description"] == descricao      # nada de "apt" no texto...
    assert pre["userdata"] == pos["userdata"] == {"origem": "apt"}   # ...mas marcado como do apt
    ident = _history_sem_commandline(amb, inicio)
    r = _gros_changes(amb, "show", ident)
    assert r.returncode == 0, r.stderr
    assert f"snapshot de antes deste apt (par {pre['number']}..{pos['number']})" in r.stdout, r.stdout


@pytest.mark.parametrize("descricao,userdata", [
    ("adaptação do launch", {"origem": "gros-agent"}),       # agente: "adaptação" tem "apt" no meio
    ("apt-get dist-upgrade", {"origem": "gros-rotina"}),     # rotina: marcada com outra origem, diga o que disser
    ("adaptação do launch", None),                           # sem marca: só a palavra "apt" inteira conta
])
def test_par_de_outra_origem_nao_vira_par_do_apt(amb, descricao, userdata):
    """Um par do agente ou de rotina, na mesma hora, não é confundido com o do apt."""
    inicio = datetime.now().replace(microsecond=0)
    estado = amb["tmp"] / "snapper.json"
    agora = inicio.strftime("%Y-%m-%d %H:%M:%S")
    estado.write_text(json.dumps([
        {"number": 7, "type": "pre", "pre-number": None, "date": agora, "description": descricao,
         "userdata": userdata},
        {"number": 8, "type": "post", "pre-number": 7, "date": agora, "description": descricao,
         "userdata": userdata},
    ]))
    ident = _history_sem_commandline(amb, inicio)
    r = _gros_changes(amb, "show", ident)
    assert r.returncode == 0, r.stderr
    assert "não achei par do snapper" in r.stdout and "par 7..8" not in r.stdout


def test_par_sem_marca_do_gancho_do_pacote_ainda_vale(amb):
    """Até o primeiro boot quem faz o par é o gancho do pacote snapper (descrição "apt", sem userdata)."""
    inicio = datetime.now().replace(microsecond=0)
    agora = inicio.strftime("%Y-%m-%d %H:%M:%S")
    (amb["tmp"] / "snapper.json").write_text(json.dumps([
        {"number": 3, "type": "pre", "pre-number": None, "date": agora, "description": "apt", "userdata": None},
        {"number": 4, "type": "post", "pre-number": 3, "date": agora, "description": "", "userdata": None},
    ]))
    r = _gros_changes(amb, "show", _history_sem_commandline(amb, inicio))
    assert r.returncode == 0, r.stderr
    assert "snapshot de antes deste apt (par 3..4)" in r.stdout, r.stdout


def _apt_de(amb, quem: str, vezes: int = 1):
    """O programa `quem` chamando o dpkg `vezes` vezes seguidas, com os ganchos de verdade em volta de cada uma."""
    linhas = _linhas_do_apt(amb)
    avo = amb["bin"] / quem
    avo.write_text("#!/bin/sh\n" + f"sh -c {shlex.quote(linhas['pre'])}\nsh -c {shlex.quote(linhas['post'])}\n" * vezes)
    avo.chmod(0o755)
    subprocess.run([str(avo)], env=amb["env"], check=True, capture_output=True, timeout=60)


def _snaps(amb):
    arq = amb["tmp"] / "snapper.json"
    return json.loads(arq.read_text()) if arq.exists() else []


def _rodada(amb, qual):
    subprocess.run([str(amb["copia"]), f"rodada-{qual}"], env=amb["env"], check=True, timeout=30)


def test_rodada_da_atualizacao_automatica_faz_um_par_so(amb):
    """ADR 0025: tirar kernel velho, atualizar e tirar sobra são três chamadas do dpkg; guardar 10 pares não daria
    para quatro noites. Quem usa o apt no meio da rodada continua com o par dele."""
    ultima = amb["tmp"] / "var/lib/gros/ultima-atualizacao"
    _rodada(amb, "inicio")
    _apt_de(amb, "unattended-upgrade", 2)
    assert ultima.exists(), "a atualizacao-ociosa lê esta data para não fazer outra rodada no mesmo dia"
    _apt_de(amb, "packagekitd")
    _apt_de(amb, "unattended-upgrade")
    _rodada(amb, "fim")
    s = _snaps(amb)
    assert [(x["number"], x["type"], x["pre-number"]) for x in s] == \
        [(1, "pre", None), (2, "pre", None), (3, "post", 2), (4, "post", 1)]
    assert s[0]["description"] == s[3]["description"] == "unattended-upgrade (atualização automática)"
    assert s[3]["userdata"] == {"origem": "apt"} and s[1]["description"] == "PackageKit (Discover)"


def test_rodada_sem_nada_para_instalar_nao_faz_par(amb):
    _rodada(amb, "inicio")
    _rodada(amb, "fim")
    assert _snaps(amb) == [] and not (amb["tmp"] / "var/lib/gros/ultima-atualizacao").exists()
    _apt_de(amb, "unattended-upgrade")        # chamado à mão, fora da rodada: o par é o de sempre
    assert [x["type"] for x in _snaps(amb)] == ["pre", "post"]


def test_rodada_nova_nao_herda_a_que_morreu_no_meio(amb):
    _rodada(amb, "inicio")
    _apt_de(amb, "unattended-upgrade")
    _rodada(amb, "inicio")                    # sem o fim: a anterior foi derrubada
    _apt_de(amb, "unattended-upgrade")
    _rodada(amb, "fim")
    assert [(x["type"], x["pre-number"]) for x in _snaps(amb)] == [("pre", None), ("pre", None), ("post", 2)]
