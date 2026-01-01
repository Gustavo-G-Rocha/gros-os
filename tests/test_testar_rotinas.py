"""O roteiro da semana em VM (lab/vbox/testar-rotinas.py) com a VM de mentira: a serial vira um bash local, e o systemctl
falso faz o papel das rotinas. Prova o roteiro (repositório, relógio, leitura dos fatos, veredito), não as rotinas."""
import copy
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
LAB = RAIZ / "lab" / "vbox"


@pytest.fixture
def roteiro(monkeypatch, tmp_path):
    monkeypatch.setenv("GROS_LAB", str(tmp_path / "lab"))
    monkeypatch.syspath_prepend(str(LAB))
    sys.modules.pop("roteiro", None)
    spec = importlib.util.spec_from_file_location("testar_rotinas", LAB / "testar-rotinas.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    yield m
    sys.modules.pop("roteiro", None)


def fato(nome, atual=None, saude=1, ia=(), **versoes):
    v = {"teste-rotinas-bom": "1", "teste-rotinas-postinst": "1", "teste-rotinas-fumaca": "1", **versoes}
    regs = [{"rotina": "saude-diaria", "nivel": "ok", "resumo": "tudo certo"}] * saude
    regs += [{"rotina": "atualizacao-semanal", "nivel": atual[0], "resumo": atual[1]}] if atual else []
    regs += [{"rotina": "ia:atualizacao-semanal", "nivel": "info", "resumo": x} for x in ia]
    return {"nome": nome, "terminou": {"saude-diaria": True, "atualizacao-semanal": True}, "registros": regs,
            "versoes": {k: f"{x} installed" for k, x in v.items()}, "dpkg_audit": "", "fumaca": 0, "falhas": [], "data": "x"}


VOLTOU = "; voltei o sistema ao snapshot 7 (rollback automático ok). Reinicie"
BONS = [
    fato("noite-1", ("ok", "1 pacote(s) atualizado(s); testes de fumaça ok"), **{"teste-rotinas-bom": "2"}),
    fato("noite-4"),
    fato("postinst-ruim", ("falhou", "o apt upgrade falhou" + VOLTOU), ia=["IA pulada: sem login no Claude"]),
    fato("fumaca-ruim", ("falhou", "testes que passavam e falharam: 90-teste-rotinas" + VOLTOU), ia=["IA pulada: sem login"]),
    fato("sem-rede", ("aviso", "apt update falhou (sem rede…); nada foi instalado"), **{"teste-rotinas-bom": "2"}),
    fato("rede-voltou", ("ok", "1 pacote(s) atualizado(s)"), **{"teste-rotinas-bom": "3"}),
    fato("noites-desligado", ("ok", "1 pacote(s) atualizado(s)"), **{"teste-rotinas-bom": "4"}),
]


@pytest.mark.parametrize("f", BONS, ids=lambda f: f["nome"])
def test_veredito_aprova_a_rodada_certa(roteiro, f):
    itens = roteiro.avaliar(f)
    assert len(itens) >= 4 and all(passou for _, passou, _ in itens), [d for d, p, _ in itens if not p]


@pytest.mark.parametrize("i,estrago", [
    (0, lambda f: f["versoes"].update({"teste-rotinas-bom": "1 installed"})),            # disse que atualizou e não atualizou
    (0, lambda f: f["registros"].pop()),                                                 # a atualização nem rodou
    (1, lambda f: f["registros"].append({"rotina": "atualizacao-semanal", "nivel": "ok", "resumo": "x"})),   # rodou duas na semana
    (1, lambda f: f["registros"].clear()),                                               # a saúde faltou
    (1, lambda f: f["falhas"].append("gros-agent-saude-diaria.service")),
    (2, lambda f: f["versoes"].update({"teste-rotinas-postinst": "2 half-configured"})),   # não voltou
    (2, lambda f: f["registros"].pop()),                                                 # pedido de IA sumiu
    (3, lambda f: f.update(fumaca=1)),                                                   # voltou, mas continua quebrado
    (3, lambda f: f["registros"][1].update(resumo="testes que falharam: 45-sim-nivel0" + VOLTOU)),   # voltou por outro motivo
    (4, lambda f: f["versoes"].update({"teste-rotinas-bom": "3 installed"})),            # instalou sem rede?
    (5, lambda f: f["terminou"].update({"atualizacao-semanal": False})),
    (6, lambda f: f.update(quebrou="RuntimeError: x")),
])
def test_veredito_reprova_a_rodada_errada(roteiro, i, estrago):
    f = copy.deepcopy(BONS[i])
    estrago(f)
    assert not all(passou for _, passou, _ in roteiro.avaliar(f))


def test_toda_rodada_tem_veredito_proprio(roteiro):
    comum = len(roteiro.avaliar(fato("outra")))
    for p in roteiro.RODADAS:
        assert len(roteiro.avaliar(fato(p["nome"], ia=["IA pulada"]))) > comum, p["nome"]


pytestmark_linux = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("dpkg-deb") or not shutil.which("apt-get"),
                                      reason="precisa do dpkg e do apt")


def carregar_dentro(monkeypatch, base):
    monkeypatch.setenv("TESTE_ROTINAS_BASE", str(base))
    spec = importlib.util.spec_from_file_location("rotinas_dentro", LAB / "rotinas_dentro.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytestmark_linux
def test_o_apt_de_verdade_le_o_repositorio_da_rodada(monkeypatch, tmp_path):
    d = carregar_dentro(monkeypatch, tmp_path)
    estado = tmp_path / "apt"
    for pasta in ("lists/partial", "cache/archives/partial"):
        (estado / pasta).mkdir(parents=True)
    (estado / "status").write_text("Package: teste-rotinas-bom\nStatus: install ok installed\nVersion: 1\nArchitecture: all\n"
                                   "Maintainer: x <x@localhost>\nDescription: x\n\n")
    opcoes = ["-o", f"Dir::State={estado}", "-o", f"Dir::State::status={estado}/status", "-o", f"Dir::Cache={estado}/cache",
              "-o", "Dir::Etc::sourcelist=/dev/null", "-o", f"Dir::Etc::sourceparts={d.REPO}/partes", "-o", "Debug::NoLocking=1",
              "-o", "APT::Sandbox::User="]

    def apt(*args):
        return subprocess.run(["apt-get", *opcoes, *args], capture_output=True, text=True, env=dict(os.environ, LC_ALL="C"))
    d.oferecer({"teste-rotinas-bom": "2", "teste-rotinas-fumaca": "2"})
    r = apt("update")
    assert r.returncode == 0, r.stderr
    r = apt("-s", "--with-new-pkgs", "upgrade")
    assert "Inst teste-rotinas-bom [1] (2 " in r.stdout and "teste-rotinas-fumaca" not in r.stdout, r.stdout + r.stderr
    (estado / "cache").mkdir(exist_ok=True)
    r = apt("-y", "--download-only", "upgrade")                              # tamanho e sha256 conferem
    assert r.returncode == 0, r.stderr
    d.oferecer({"teste-rotinas-bom": "3"}, sem_rede=True)
    assert apt("-o", "Acquire::Retries=0", "-o", "APT::Update::Error-Mode=any", "update").returncode != 0


def test_hora_de_cada_salto(monkeypatch, tmp_path):
    from datetime import datetime
    d = carregar_dentro(monkeypatch, tmp_path)
    assert d.alvo(datetime(2026, 12, 31, 23, 50), 1, 2, 15) == datetime(2027, 1, 1, 2, 14, 57)
    assert d.alvo(datetime(2026, 12, 31, 2, 20), 0, 2, 30) == datetime(2026, 12, 31, 2, 29, 57)
    for rotina, minuto in d.MINUTOS.items():                                 # os minutos são os dos timers do pacote
        timer = RAIZ / f"packages/gros-agent/raiz/usr/lib/systemd/system/gros-agent-{rotina}.timer"
        assert f"OnCalendar=*-*-* *:{minuto:02d}\n" in timer.read_text(encoding="utf-8")


ROTINA_FALSA = r'''
import json, os, sys, uuid
base = os.environ["TESTE_ROTINAS_BASE"]
rotina = sys.argv[1]
est, reg = base + "/dpkg.json", base + "/var/log/gros/agent/registro/0.jsonl"
os.makedirs(os.path.dirname(reg), exist_ok=True)
v = json.load(open(est))
nivel, resumo = "ok", "tudo certo"
if rotina == "atualizacao-semanal":
    fonte = open(base + "/srv/teste-rotinas/partes/teste.list").read()
    oferta = [b.split("\n") for b in open(base + "/srv/teste-rotinas/Packages").read().split("\n\n")]
    oferta = {b[0].split()[1]: b[1].split()[1] for b in oferta if len(b) > 1}
    novos = {n: x for n, x in oferta.items() if v[n] != x + " installed"}
    if "127.0.0.1" in fonte:
        nivel, resumo = "aviso", "apt update falhou; nada foi instalado"
    elif not novos:
        sys.exit()
    elif "teste-rotinas-postinst" in novos and not os.environ.get("ROLLBACK_QUEBRADO"):
        nivel, resumo = "falhou", "o apt upgrade falhou; voltei o sistema ao snapshot 7 (rollback automático ok)"
    else:
        v.update({n: x + " installed" for n, x in novos.items()})
        resumo = "1 pacote(s) atualizado(s)"
json.dump(v, open(est, "w"))
open(reg, "a").write(json.dumps({"id": uuid.uuid4().hex, "tipo": "rotina", "rotina": rotina, "nivel": nivel, "resumo": resumo}) + "\n")
'''


@pytestmark_linux
@pytest.mark.parametrize("defeito", ["", "ROLLBACK_QUEBRADO"])
def test_roteiro_inteiro_com_a_vm_de_mentira(roteiro, monkeypatch, tmp_path, defeito):
    base, bin_ = tmp_path / "vm", tmp_path / "bin"
    base.mkdir()
    bin_.mkdir()
    (base / "dpkg.json").write_text(json.dumps({n: "1 installed" for n in (roteiro.BOM, roteiro.POSTINST, roteiro.FUMACA)}))
    (tmp_path / "rotina.py").write_text(ROTINA_FALSA)

    def falso(nome, corpo):
        (bin_ / nome).write_text("#!/bin/bash\n" + corpo + "\n")
        (bin_ / nome).chmod(0o755)
    falso("sudo", 'read -r _; shift 3; exec "$@"')                           # sudo -S -p '' sh -c …
    falso("id", "echo 0")
    falso("date", f'[ "$1" = -s ] && echo "$2" >> "{tmp_path}/relogio.log"; exit 0')
    falso("systemctl", f'''echo "$*" >> "{tmp_path}/systemctl.log"
case "$1" in is-active) r="${{2#gros-agent-}}"; {sys.executable} "{tmp_path}/rotina.py" "${{r%.service}}"; echo inactive ;; esac''')
    falso("runuser", f'''{sys.executable} -c 'import json; print(json.dumps({{"id": "ia1", "tipo": "rotina", "rotina": "ia:atualizacao-semanal", "nivel": "info", "resumo": "IA pulada: sem login no Claude"}}))' \
        >> "{base}/var/log/gros/agent/registro/0.jsonl"''')
    falso("dpkg", "exit 0")
    falso("dpkg-query", f'''{sys.executable} -c 'import json,sys; print(json.load(open("{base}/dpkg.json"))[sys.argv[1]])' "${{@: -1}}"''')
    for nome in ("timedatectl", "nmcli", "snapper", "dmesg", "claude"):
        falso(nome, f'echo "{nome} $*" >> "{tmp_path}/outros.log"')
    monkeypatch.setattr(roteiro, "DENTRO", str(tmp_path / "dentro"))
    monkeypatch.setattr(roteiro, "vm", lambda *a, **k: subprocess.CompletedProcess(a, 0, "running", ""))
    monkeypatch.setattr(roteiro.time, "sleep", lambda s: __import__("threading").Event().wait(min(s, 0.2)))
    env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", TESTE_ROTINAS_BASE=str(base), **({defeito: "1"} if defeito else {}))

    def sh(self, comando, tempo=120):
        r = subprocess.run(["bash", "-c", comando], capture_output=True, text=True, env=env, timeout=tempo)
        return r.returncode, r.stdout.strip()
    monkeypatch.setattr(roteiro.Semana, "sh", sh)
    monkeypatch.setattr(roteiro.Semana, "captura", lambda self, rotulo: None)
    (base / "usr/share/teste-rotinas-fumaca").mkdir(parents=True)
    monkeypatch.setattr(sys, "argv", ["testar-rotinas.py", "--vm", "gros-lab-x", "--saida", str(tmp_path / "saida"),
                                      "--rodadas", "noite-1,noite-2,postinst-ruim,sem-rede,rede-voltou,noites-desligado"])
    # o teste de fumaça de mentira olha /usr/share de verdade: aqui sempre passa
    dentro = (LAB / "rotinas_dentro.py").read_text(encoding="utf-8")
    assert "sh(FUMACA)" in dentro
    copia = tmp_path / "lab-copia"
    copia.mkdir()
    (copia / "rotinas_dentro.py").write_text(dentro.replace("sh(FUMACA)", 'sh("true")'), encoding="utf-8")
    monkeypatch.setattr(roteiro, "AQUI", copia)
    cod = roteiro.main()
    res = json.loads((tmp_path / "saida/resultado.json").read_text(encoding="utf-8"))
    assert set(res) == {"caso", "passou", "inicio", "fim", "vm", "iso", "numeros", "evidencias", "falha"}
    fatos = (tmp_path / "saida/fatos.json").read_text(encoding="utf-8")
    if defeito:
        assert cod == 1 and res["passou"] is False and "postinst-ruim: a atualização ruim voltou sozinha" in res["falha"], fatos
        return
    assert cod == 0 and res["passou"] is True and res["falha"] == "", res["falha"] + fatos
    assert res["numeros"] == {"rodadas": 6, "saude": 6, "atualizacoes": 3, "voltas_automaticas": 1}
    relogio = (tmp_path / "relogio.log").read_text().split("\n")
    assert relogio[0].endswith("02:14:57") and relogio[1].endswith("02:29:57") and relogio[-2].endswith("15:29:57")
    outros = (tmp_path / "outros.log").read_text()
    assert outros.count("nmcli networking off") == 1 == outros.count("nmcli networking on")
    assert "timedatectl set-ntp false" in outros and outros.rindex("set-ntp true") > outros.rindex("nmcli")
    assert not (base / "etc/apt/apt.conf.d/99teste-rotinas").exists() and not (base / "srv/teste-rotinas").exists()
