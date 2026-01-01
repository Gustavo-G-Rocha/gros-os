"""Instalado não é rodando (ADR 0025): a tabela de serviços, quem a aplica (preset, postinst, gancho da ISO, gros svc)
e a atualização automática só de segurança e só ociosa. O systemctl dos testes é falso; onde dá, o de verdade confere."""
import configparser
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
NUCLEO = RAIZ / "packages/gros-core/raiz"
TABELA = NUCLEO / "usr/share/gros/servicos.tsv"
SISTEMA = NUCLEO / "usr/lib/systemd/system"

linux = pytest.mark.skipif(sys.platform == "win32", reason="Linux")


def linhas():
    return [dict(zip(("unidade", "escopo", "estado", "nome", "motivo"), l.split("\t")))
            for l in TABELA.read_text(encoding="utf-8").splitlines() if l and not l.startswith("#")]


def gerador():
    spec = importlib.util.spec_from_file_location("gerar_metapacotes", RAIZ / "tools/gerar-metapacotes.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ------------------------------------------------------------------ a tabela

def test_tabela_bem_formada():
    vistas = set()
    for bruta in TABELA.read_text(encoding="utf-8").splitlines():
        if bruta and not bruta.startswith("#"):
            assert len(bruta.split("\t")) == 5 and all(c.strip() for c in bruta.split("\t")), bruta
    for l in linhas():
        assert l["escopo"] in ("sistema", "usuario") and l["estado"] in ("desligada", "soquete", "ligada"), l
        assert re.search(r"\.(service|socket|timer|path)$", l["unidade"]), l
        assert l["estado"] != "soquete" or l["unidade"].endswith(".service"), l
        assert (l["unidade"], l["escopo"]) not in vistas, f"repetida: {l}"
        vistas.add((l["unidade"], l["escopo"]))


def test_tabela_e_metapacotes_dizem_o_mesmo():
    """O que o `desligar`, o `por_soquete` e o postinst do gros-desktop desligam é o que a tabela manda, e vice-versa."""
    cp = gerador().ler()
    postinst = (RAIZ / "packages/gros-desktop/postinst").read_text(encoding="utf-8")
    desligar = set(re.search(r'^DESLIGAR="([^"]*)"', postinst, re.M).group(1).split())
    soquete, ligadas = set(), set()
    for s in cp.sections():
        desligar |= set(cp[s].get("desligar", "").split())
        for u in cp[s].get("por_soquete", "").split():
            (soquete if u.endswith(".service") else ligadas).add(u)
    da_tabela = {e: {("usuario:" if l["escopo"] == "usuario" else "") + l["unidade"] for l in linhas() if l["estado"] == e}
                 for e in ("desligada", "soquete", "ligada")}
    # node-red.service é nosso: quem o traz é um pacote do GROS, que o preset já deixa desligado
    assert da_tabela["desligada"] - {"usuario:node-red.service"} == desligar
    assert da_tabela["soquete"] == soquete
    assert ligadas <= da_tabela["ligada"]


# ------------------------------------------------------------------ systemctl falso

# o que os pacotes de verdade trazem: unidade -> Also= (lido dos .deb do 26.04 em 22/12/2026)
UNIDADES = {"cups.service": ["cups.socket", "cups.path"], "cups.socket": [], "cups.path": [], "cups-browsed.service": [],
            "pcscd.service": ["pcscd.socket"], "pcscd.socket": [], "postgresql.service": [], "docker.service": [],
            "docker.socket": [], "containerd.service": [], "bluetooth.service": [], "apport.service": [],
            "--global node-red.service": [], "--global mosquitto.service": [], "mosquitto.service": [], "seatd.service": [], "--global filter-chain.service": ["pipewire.socket"],
            "--global pipewire.socket": []}

SYSTEMCTL = r'''
import json, os, sys
arq = os.environ["FALSO"]; est = json.load(open(arq))
a = sys.argv[1:]
est["chamadas"].append(" ".join(a))
escopo = ""
if a[0] in ("--user", "--global"):
    escopo = "--global "; a = a[1:]
a = [x for x in a if x != "--no-pager"]
acao, us, rc = a[0], a[1:], 0
if acao == "show":
    us = us[2:]
    print("\n\n".join("LoadState=%s\nActiveState=%s\nUnitFileState=%s" % (
        ("loaded", "active" if escopo + u in est["ativas"] else "inactive",
         "enabled" if escopo + u in est["ligadas"] else "disabled") if escopo + u in est["also"]
        else ("not-found", "inactive", "")) for u in us))
for u in (us if acao != "show" else []):
    c = escopo + u
    if c not in est["also"]:
        if acao == "is-enabled":
            if not (est.get("calado") and len(us) > 1):
                print("not-found")
            rc = 4
        else:
            print("Unit %s does not exist" % u, file=sys.stderr); rc = 1
        continue
    junto = {c, *(escopo + x for x in est["also"][c])}
    if acao == "is-enabled":
        print("enabled" if c in est["ligadas"] else "disabled"); rc = 0 if c in est["ligadas"] else 1
    elif acao == "enable":
        est["ligadas"] = sorted(set(est["ligadas"]) | junto)
    elif acao == "disable":
        est["ligadas"] = sorted(set(est["ligadas"]) - junto)
json.dump(est, open(arq, "w")); sys.exit(rc)
'''


@pytest.fixture
def maquina(tmp_path):
    """Tudo instalado e ligado, como o Ubuntu deixa."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "systemctl").write_text(f"#!{sys.executable}\n" + SYSTEMCTL)
    (bin_ / "sudo").write_text('#!/bin/sh\nexec "$@"\n')
    for f in bin_.iterdir():
        f.chmod(0o755)
    arq = tmp_path / "estado.json"
    arq.write_text(json.dumps({"also": UNIDADES, "ligadas": sorted(UNIDADES), "ativas": [], "chamadas": []}))
    share = tmp_path / "share"
    share.mkdir()
    shutil.copy(TABELA, share)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GROS_")}
    env.update(PATH=f"{bin_}:{os.environ['PATH']}", FALSO=str(arq), GROS_SHARE=str(share), LANG="C.UTF-8")

    class M:
        def svc(self, *args):
            r = subprocess.run([sys.executable, "-I", str(RAIZ / "tools/gros/gros"), "svc", *args], env=env, text=True,
                               capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
            assert "Traceback" not in r.stderr, r.stderr
            return r

        def sh(self, *cmd):
            return subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)

        def muda(self, **k):
            e = json.loads(arq.read_text())
            e.update(k)
            arq.write_text(json.dumps(e))

        def __getattr__(self, nome):
            return json.loads(arq.read_text())[nome]
    m = M()
    m.env, m.tmp = env, tmp_path
    return m


CERTO = {"cups.socket", "cups.path", "pcscd.socket", "bluetooth.service", "--global pipewire.socket"}


# ------------------------------------------------------------------ gros svc

@linux
def test_conferir_acusa_e_aplicar_conserta(maquina):
    r = maquina.svc("conferir")
    assert r.returncode == 1
    assert "postgresql.service: sobe sozinha e devia estar desligada" in r.stdout
    assert "mosquitto.service (usuário): sobe sozinha" in r.stdout
    assert maquina.svc("aplicar").returncode == 0
    assert set(maquina.ligadas) == CERTO, "o CUPS e o pcscd esperam no soquete; o resto parado"
    antes = len(maquina.chamadas)
    r = maquina.svc("conferir")
    assert r.returncode == 0, r.stdout
    assert len(maquina.chamadas) - antes == 2, "uma pergunta ao systemd por escopo, não uma por unidade"
    # resposta sem uma linha por unidade: pergunta de uma em uma, e o resultado é o mesmo
    maquina.muda(calado=True)
    calado = maquina.svc("conferir")
    assert (calado.returncode, calado.stdout) == (0, r.stdout)


@linux
@pytest.mark.parametrize("some,queixa", [("cups.socket", "cups.socket: devia esperar por cups.service"),
                                         ("cups.path", "cups.path: devia subir sozinha")])
def test_conferir_acusa_soquete_que_morreu(maquina, some, queixa):
    maquina.muda(ligadas=sorted(CERTO - {some}))
    r = maquina.svc("conferir")
    assert r.returncode == 1 and queixa in r.stdout


@linux
def test_aplicar_uma_so_nao_mexe_nas_outras(maquina):
    assert maquina.svc("aplicar", "cups.service").returncode == 0
    assert set(maquina.ligadas) == set(UNIDADES) - {"cups.service"}, "cups.socket e cups.path continuam"
    assert maquina.svc("aplicar", "sshd.service").returncode == 1


@linux
def test_status_json_no_formato_do_widget(maquina):
    maquina.muda(ligadas=sorted(CERTO), ativas=["postgresql.service", "cups.socket", "--global node-red.service"])
    s = json.loads(maquina.svc("status", "--json").stdout)
    assert list(s) == ["servicos"]
    por_nome = {x["nome"]: x for x in s["servicos"]}
    assert por_nome["postgres"] == {"nome": "postgres", "ativo": True, "habilitado": False, "escopo": "sistema"}
    assert por_nome["cups"] == {"nome": "cups", "ativo": False, "habilitado": True, "escopo": "sistema"}, \
        "só o soquete escutando não é serviço rodando"
    assert por_nome["node-red"] == {"nome": "node-red", "ativo": True, "habilitado": False, "escopo": "usuario"}
    assert "mysql" not in por_nome, "não instalado não aparece"


@linux
def test_start_stop_e_restart(maquina):
    maquina.muda(ligadas=sorted(CERTO))
    for args, esperado in ((("start", "node-red"), "--user start node-red.service"),
                           (("start", "postgres"), "start postgresql.service"),
                           (("start", "pcscd"), "start pcscd.socket pcscd.service"),
                           (("stop", "docker"), "stop docker.socket docker.service containerd.service"),
                           (("restart", "docker"), "restart docker.service containerd.service")):
        assert maquina.svc(*args).returncode == 0
        assert maquina.chamadas[-1] == esperado
    assert set(maquina.ligadas) == CERTO, "start não liga no boot"
    r = maquina.svc("start", "mysql")
    assert r.returncode == 1 and "não está instalado" in r.stderr
    r = maquina.svc("stop", "nada")
    assert r.returncode == 1 and "desconhecido" in r.stderr
    assert maquina.svc("start").returncode == 2


# ------------------------------------------------------------------ quem aplica: postinst, preset e gancho da ISO

@linux
def test_postinst_do_metapacote(maquina, tmp_path):
    g = gerador()
    g.SAIDA = tmp_path / "meta"
    g.gerar(sem_fornecedor=True)
    for nome in ("gros-files", "gros-embedded"):
        roteiro = str(g.SAIDA / nome / "postinst")
        antes = set(maquina.ligadas)
        assert maquina.sh("sh", roteiro, "configure", "0.1.0").returncode == 0
        assert set(maquina.ligadas) == antes, "atualização não desfaz a escolha do dono"
        r = maquina.sh("sh", roteiro, "configure", "")
        assert r.returncode == 0 and r.stderr == ""
    # o do gros-desktop é escrito à mão; com DPKG_ROOT ele não mexe no SDDM nem no Flatpak de quem testa
    roteiro = f"DPKG_ROOT={tmp_path / 'raiz'} sh {RAIZ / 'packages/gros-desktop/postinst'} configure"
    antes = set(maquina.ligadas)
    assert maquina.sh("sh", "-c", f"{roteiro} 0.1.0").returncode == 0 and set(maquina.ligadas) == antes
    r = maquina.sh("sh", "-c", f"{roteiro} ''")
    assert r.returncode == 0, r.stderr
    ligadas = set(maquina.ligadas)
    assert not ligadas & {"seatd.service", "apport.service", "--global filter-chain.service"}
    assert "--global pipewire.socket" in ligadas, "desligar o filter-chain não pode calar o som"
    assert {"cups.socket", "cups.path", "pcscd.socket"} <= ligadas
    assert not ligadas & {"cups.service", "cups-browsed.service", "pcscd.service", "mosquitto.service",
                          "--global mosquitto.service"}
    assert "postgresql.service" in ligadas, "cada metapacote só mexe no que é dele"
    assert not (g.SAIDA / "gros-media" / "postinst").exists()


@linux
def test_preset_com_o_systemctl_de_verdade(tmp_path):
    """O deb-systemd-helper chama exatamente isto na primeira instalação de cada unidade."""
    if not shutil.which("systemctl"):
        pytest.skip("sem systemctl")
    shutil.copytree(NUCLEO / "usr/share/gros", tmp_path / "usr/share/gros")
    (tmp_path / "DEBIAN").mkdir()                       # o tools/build-deb.sh o cria antes de chamar o montar.d
    r = subprocess.run(["bash", str(RAIZ / "packages/gros-core/montar.d/20-servicos.sh"), str(tmp_path), str(RAIZ)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "cupsd.conf.default" in (tmp_path / "DEBIAN/triggers").read_text()
    for chave, also in UNIDADES.items():
        pasta = tmp_path / "usr/lib/systemd" / ("user" if chave.startswith("--") else "system")
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / chave.split()[-1]).write_text(
            "[Service]\nExecStart=/bin/true\n[Install]\nWantedBy=multi-user.target\n" + "".join(f"Also={x}\n" for x in also))
    for chave in [*UNIDADES, "outra.service"]:
        if chave == "outra.service":
            (tmp_path / "usr/lib/systemd/system/outra.service").write_text(
                "[Service]\nExecStart=/bin/true\n[Install]\nWantedBy=multi-user.target\n")
        subprocess.run(["systemctl", f"--root={tmp_path}", "--global" if chave.startswith("--") else "--system",
                        "--preset-mode=enable-only", "preset", chave.split()[-1]], check=True, capture_output=True)
    ligadas = {p.name for p in (tmp_path / "etc/systemd").rglob("*") if p.is_symlink()}
    assert ligadas == {c.split()[-1] for c in CERTO} | {"outra.service"}, "o que não está na tabela continua como o Ubuntu quer"


@linux
def test_cups_perde_a_pagina_web_uma_vez_so(tmp_path):
    """Com ela ligada o cupsd não sai mais depois do primeiro uso (medido: ADR 0025). Quem religar fica com ela."""
    def postinst(acao):
        subprocess.run(["sh", str(RAIZ / "packages/gros-core/postinst"), acao], check=True, env=dict(os.environ, DPKG_ROOT=str(tmp_path)))
    conf = tmp_path / "etc/cups/cupsd.conf"
    postinst("configure")
    assert not (tmp_path / "var").exists(), "sem CUPS nada fica marcado"
    conf.parent.mkdir(parents=True)
    original = tmp_path / "usr/share/cups/cupsd.conf.default"
    original.parent.mkdir(parents=True)
    original.write_text("Browsing No\nWebInterface Yes\nIdleExitTimeout 60\n")      # o CUPS ainda não foi configurado
    postinst("triggered")
    assert conf.read_text() == "Browsing No\nWebInterface No\nIdleExitTimeout 60\n"
    conf.write_text("WebInterface Yes\n")
    postinst("triggered")
    postinst("configure")
    assert conf.read_text() == "WebInterface Yes\n"


@linux
@pytest.mark.parametrize("conferir,passa", [(0, True), (1, False)])
def test_gancho_da_iso_para_a_montagem(tmp_path, conferir, passa):
    roteiro = f"""set -euo pipefail
TRAB={tmp_path}
log() {{ :; }}
dentro() {{ echo "$*" >> "$TRAB/pedidos"; case "$*" in "gros svc conferir") return {conferir} ;; esac; }}
. {RAIZ}/iso/ganchos/vivo-20-servicos.sh
echo passou
"""
    r = subprocess.run(["bash", "-c", roteiro], capture_output=True, text=True)
    assert (r.returncode == 0 and "passou" in r.stdout) is passa, r.stderr
    assert (tmp_path / "pedidos").read_text().splitlines()[:2] == ["gros svc aplicar", "gros svc conferir"]


# ------------------------------------------------------------------ atualização automática

@linux
def test_so_origens_de_seguranca(tmp_path):
    """Com o apt de verdade: o que outro pacote somou à lista some, e só sobra segurança (e o arquivo do lançamento)."""
    if not shutil.which("apt-config"):
        pytest.skip("sem apt-config")
    partes = tmp_path / "apt.conf.d"
    partes.mkdir()
    (partes / "50unattended-upgrades").write_text(
        'Unattended-Upgrade::Allowed-Origins {\n "${distro_id}:${distro_codename}";\n'
        ' "${distro_id}:${distro_codename}-security";\n "${distro_id}:${distro_codename}-updates";\n};\n')
    (partes / "51fornecedor").write_text('Unattended-Upgrade::Origins-Pattern { "origin=Fornecedor"; };\n')
    shutil.copy(NUCLEO / "etc/apt/apt.conf.d/52gros-seguranca", partes)
    (tmp_path / "apt.conf").write_text(f'Dir::Etc::parts "{partes}";\nDir::Etc::main "/dev/null";\n')
    d = subprocess.run(["apt-config", "dump"], env=dict(os.environ, APT_CONFIG=str(tmp_path / "apt.conf")),
                       capture_output=True, text=True, check=True).stdout
    origens = re.findall(r'^Unattended-Upgrade::(?:Allowed-Origins|Origins-Pattern):: "(.*)";', d, re.M)
    assert origens == ["${distro_id}:${distro_codename}", "${distro_id}:${distro_codename}-security",
                       "${distro_id}ESMApps:${distro_codename}-apps-security",
                       "${distro_id}ESM:${distro_codename}-infra-security"]
    for chave, valor in (("Automatic-Reboot", "false"), ("OnlyOnACPower", "true"), ("MinimalSteps", "false")):
        assert f'Unattended-Upgrade::{chave} "{valor}";' in d


def test_o_nucleo_traz_o_unattended_upgrades():
    control = (RAIZ / "packages/gros-core/control").read_text(encoding="utf-8")
    assert "unattended-upgrades" in re.search(r"^Depends: (.*(?:\n .*)*)", control, re.M).group(1)


@pytest.fixture
def ociosa(tmp_path):
    """A atualizacao-ociosa de verdade com /proc e /var/lib trocados; máquina parada, ligada há uma hora, 4 threads."""
    s = (NUCLEO / "usr/lib/gros/atualizacao-ociosa").read_text(encoding="utf-8")
    for velho in ("PROC=/proc\n", "VAR=/var/lib\n"):
        assert velho in s
        s = s.replace(velho, velho.split("=")[0] + f"={tmp_path}/{velho.strip().split('/')[-1]}\n")
    roteiro = tmp_path / "atualizacao-ociosa"
    roteiro.write_text(s)
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "cmdline").write_text("BOOT_IMAGE=/vmlinuz root=UUID=1 quiet\n")
    (proc / "uptime").write_text("3600.10 9000.00\n")
    (proc / "loadavg").write_text("3.90 0.20 0.10 1/200 999\n")      # o 1º número (1 min) não conta
    for p in ("lib/apt/periodic", "lib/gros"):
        (tmp_path / p).mkdir(parents=True)
    bin_ = tmp_path / "bin"
    bin_.mkdir()

    def falso(nome, corpo):
        (bin_ / nome).write_text("#!/bin/sh\n" + corpo + "\n")
        (bin_ / nome).chmod(0o755)
    falso("gros", "exit 0")
    falso("systemctl", "echo inactive")
    falso("nproc", "echo 4")

    def roda(qual="instalar"):
        r = subprocess.run(["sh", str(roteiro), qual], capture_output=True, text=True,
                           env=dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}"))
        assert r.stderr == "" or qual == "x", r.stderr
        return r.returncode, r.stdout
    roda.falso, roda.proc, roda.var = falso, proc, tmp_path / "lib"
    return roda


@linux
def test_ociosa_deixa_passar_e_explica_quando_nao(ociosa):
    assert ociosa("listas") == (0, "") and ociosa("instalar") == (0, "")
    assert ociosa("x")[0] == 255, "uso errado é falha de verdade, não 'pulada'"

    def nega(motivo):
        for qual in ("listas", "instalar"):
            codigo, texto = ociosa(qual)
            assert codigo == 1 and motivo in texto, (qual, texto)
    ociosa.falso("gros", '[ "$*" = "mode is-not ros" ] && exit 1; exit 0')
    nega("Modo ROS")
    ociosa.falso("gros", "exit 3")
    assert ociosa()[0] == 0, "gros quebrado não segura correção de segurança"
    ociosa.falso("systemctl", 'case "$*" in *gros-agent-atualizacao-semanal.service*) echo activating ;; esac')
    nega("semanal")                       # Type=oneshot trabalhando aparece como activating
    ociosa.falso("systemctl", "echo inactive")
    (ociosa.proc / "loadavg").write_text("0.10 1.30 0.10 1/200 999\n")
    nega("ocupada: carga 1.30")
    ociosa.falso("nproc", "echo 12")
    assert ociosa()[0] == 0, "1,3 de carga em 12 threads é folga"
    (ociosa.proc / "uptime").write_text("120.00 100.00\n")
    nega("acabou de ligar")
    (ociosa.proc / "cmdline").write_text("BOOT_IMAGE=/casper/vmlinuz boot=casper quiet\n")
    nega("sessão ao vivo")


@linux
def test_ociosa_uma_vez_por_dia(ociosa):
    ontem = time.time() - 86400
    periodico = ociosa.var / "apt/periodic"
    for arquivo, qual in ((periodico / "upgrade-stamp", "instalar"), (ociosa.var / "gros/ultima-atualizacao", "instalar")):
        arquivo.write_text("")
        assert ociosa(qual)[0] == 1
        os.utime(arquivo, (ontem, ontem))
        assert ociosa(qual)[0] == 0
    (periodico / "update-stamp").write_text("")
    assert ociosa("listas")[0] == 0, "as listas vieram, mas falta baixar os pacotes"
    (periodico / "download-upgradeable-stamp").write_text("")
    assert ociosa("listas")[0] == 1


def _ini(caminho):
    cp = configparser.RawConfigParser(strict=False)
    cp.optionxform = str
    cp.read(caminho, encoding="utf-8")
    return cp


def test_dropins_do_apt():
    for unidade, qual in (("apt-daily", "listas"), ("apt-daily-upgrade", "instalar")):
        s = _ini(SISTEMA / f"{unidade}.service.d/10-gros.conf")
        assert s["Service"]["ExecCondition"] == f"/usr/lib/gros/atualizacao-ociosa {qual}"
        assert s["Service"]["CPUSchedulingPolicy"] == s["Service"]["IOSchedulingClass"] == "idle"
        # disparada no meio de uma atualização, a rotina de domingo espera (o contrário é a atualizacao-ociosa que recusa)
        assert s["Unit"]["Before"] == "gros-agent-atualizacao-semanal.service"
        t = (SISTEMA / f"{unidade}.timer.d/10-gros.conf").read_text(encoding="utf-8")
        assert re.search(r"^OnCalendar=\nOnCalendar=\*:\d\d/30$", t, re.M), "apaga o horário do pacote e tenta a cada meia hora"
        assert "\nPersistent=false\n" in t
    s = _ini(SISTEMA / "apt-daily-upgrade.service.d/10-gros.conf")["Service"]
    assert s["ExecStartPre"] == "-/usr/lib/gros/snapper-apt rodada-inicio"
    assert s["ExecStopPost"] == "-/usr/lib/gros/snapper-apt rodada-fim"
    assert (RAIZ / "packages/gros-agent/raiz/usr/lib/systemd/system/gros-agent-atualizacao-semanal.service").exists()
