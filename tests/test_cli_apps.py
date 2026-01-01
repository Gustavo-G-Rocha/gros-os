"""gros install, remove e apps (ADR 0024) com apt, dpkg, flatpak, pipx e sudo de mentira.

O apt falso resolve Depends e Recommends de um catálogo pequeno (cena.json) e anota o que mudaria; o de verdade é
exercitado na tests/fumaca-instalar.sh.
"""
import configparser
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Linux")
RAIZ = Path(__file__).resolve().parent.parent
GROS = RAIZ / "tools" / "gros" / "gros"

FALSO = r'''#!/usr/bin/python3 -I
import json, os, re, sys
cena_arq = CENA
cena = json.load(open(cena_arq))
prog, args = os.path.basename(sys.argv[0]), sys.argv[1:]
P = cena["pacotes"]

def anota(texto):
    open(cena_arq + ".log", "a").write(texto + "\n")

def grava():
    json.dump(cena, open(cena_arq, "w"))

def deps(n, *campos):
    return [re.split(r"[ (|]", d.strip())[0] for c in campos for d in P[n].get(c, "").split(",") if d.strip()]

def tem(n):
    return P.get(n, {}).get("instalado")

if prog == "sudo":
    anota("sudo " + " ".join(args))
    os.execvp(args[0], args)
if prog == "apt-cache":
    acao, nomes = args[0], [a for a in args[1:] if not a.startswith("--")]
    if acao == "madison":
        print("\n".join(f" {n} | 0.1.0 | file:/x ./ Packages" for n in nomes if P.get(n, {}).get("candidato", True) and n in P))
    elif acao == "pkgnames":
        print("\n".join(n for n in P if n.startswith(nomes[0])))
    elif acao == "policy":
        for n in nomes:
            if n in P:
                print(f"{n}:\n  Installed: {'0.1.0' if tem(n) else '(none)'}\n  Candidate: {'0.1.0' if P[n].get('candidato', True) else '(none)'}")
    elif acao == "show":
        for n in nomes:
            if n in P:
                print(f"Package: {n}")
                print("\n".join(f"{k}: {v}" for k, v in P[n].items() if k[0].isupper()))
                print("Description: x\n longa: com dois-pontos\n")
elif prog == "dpkg-query":
    if "source:Package" in args[1]:                    # a pergunta do hw.py: todos os instalados, com o pacote-fonte
        print("\n".join(f"{n}:amd64 ii  {P[n].get('fonte', n)}" for n in P if tem(n)))
    for n in args[2:]:
        if "Depends" in args[1]:
            print(P[n].get("Depends", "") + ", " + P[n].get("Recommends", ""))
        elif tem(n):
            print(f"{n}\tinstalled\t{P[n].get('versao', '0.1.0')}")
elif prog == "apt-mark":
    anota("apt-mark " + " ".join(args))
elif prog == "apt-get":
    while args and args[0] in ("-o", "-s", "-q"):
        args = args[2:] if args[0] == "-o" else args[1:]
    simula = "-s" in sys.argv
    verbo, nomes = args[0], [a for a in args[1:] if not a.startswith("-")]
    if verbo == "update":
        anota("apt-get update")
        P.update(cena.pop("no_update", {}))
        grava()
        sys.exit(cena.get("update_falha", 0))
    entram, saem, recomendados = [], [], set()
    if verbo == "install":
        fila = list(nomes)
        while fila:
            n = fila.pop(0)
            if n in entram or tem(n):
                continue
            if n not in P or not P[n].get("candidato", True):
                if n in recomendados:
                    continue
                print("The following packages have unmet dependencies:\n gros-x : Depends: " + n + " but it is not installable")
                sys.exit(100)
            entram.append(n)
            recomendados |= set(deps(n, "Recommends"))
            fila += deps(n, "Depends", "Recommends")
            saem += [c for c in deps(n, "Conflicts") if tem(c)]
    else:
        fila = [n for n in nomes if tem(n)]
        while fila:
            n = fila.pop(0)
            if n not in saem:
                saem.append(n)
                fila += [m for m in P if tem(m) and n in deps(m, "Depends")]
    for n in saem:
        print(f"Remv {n} [0.1.0]")
    for n in entram:
        print(f"Inst {n} (0.1.0 GROS-local [all])")
    if not simula:
        anota(f"apt-get {verbo} " + " ".join(nomes))
        for n in entram:
            P[n]["instalado"] = True
        for n in saem:
            P[n]["instalado"] = False
        grava()
elif prog == "flatpak":
    if args[0] == "list":
        print("\n".join(cena["flatpaks"]) if "--app" in args else "org.kde.Platform/x86_64/6.9")
    elif args[0] == "remote-ls":
        if cena.get("flathub_mudo"):
            sys.exit(1)
        for l in cena["flathub"]:
            print("\t".join(l))
    else:
        anota("flatpak " + " ".join(args))
        if args[0] == "install":
            sys.exit(1 if args[-1] in cena.get("flatpak_falha", []) else 0)
elif prog == "pipx":
    anota("pipx " + " ".join(args))
'''

PACOTES = {
    "gros-core": {"instalado": True},
    "gros-desktop": {"instalado": True, "Depends": "gros-core (= 0.1.0), plasma-desktop"},
    "plasma-desktop": {"instalado": True},
    "gros-agent": {"instalado": True, "Depends": "gros-core (= 0.1.0)"},
    "gros-mcp": {"instalado": True, "Depends": "gros-agent (= 0.1.0)"},
    "gros-lite": {"instalado": True, "Depends": "gros-core (= 0.1.0), gros-desktop (= 0.1.0)",
                  "Recommends": "gros-agent (= 0.1.0), gros-mcp (= 0.1.0)"},
    "gros-externos": {"Depends": "gros-core (= 0.1.0)"},
    "gros-eng-cad": {"Depends": "gros-core (= 0.1.0), librecad", "Gros-Flatpak": "org.freecad.FreeCAD", "Size": "1000", "Installed-Size": "1"},
    "librecad": {"Size": "50000000", "Installed-Size": "200000"},
    "gros-embedded": {"Depends": "gros-core (= 0.1.0), gros-externos (= 0.1.0), avrdude", "Recommends": "arduino-ide",
                      "Gros-Pipx": "platformio==6.2.0", "Gros-Externo": "arduino-ide=204872629"},
    "avrdude": {},
    "gros-extra-jogos": {"Depends": "gros-core (= 0.1.0)", "Gros-Aviso": "cliente não oficial da loja"},
    "gros-tudo": {"Depends": "gros-eng-cad (= 0.1.0), gros-extra-jogos (= 0.1.0)"},
    "gros-maker": {"instalado": True, "Depends": "gros-core (= 0.1.0)"},
    "gros-quebrado": {"Depends": "ros-lyrical-nada"},
    "gros-conflito": {"Conflicts": "snapd"},
    "gros-conflito-grave": {"Conflicts": "plasma-desktop"},
    "snapd": {"instalado": True},
    "htop": {},
}
FLATHUB = [["app/org.freecad.FreeCAD/x86_64/stable", "org.kde.Platform/x86_64/6.10", "700.5 MB", "2.1 GB"],
           ["runtime/org.kde.Platform/x86_64/6.10", "", "300.0 MB", "900.0 MB"],
           ["runtime/org.kde.Platform/x86_64/6.9", "", "300.0 MB", "900.0 MB"]]


class Maquina:
    def __init__(self, tmp):
        self.tmp, self.cena_arq = tmp, tmp / "cena.json"
        self.share, self.lib, self.sis = tmp / "share", tmp / "lib", tmp / "sis"
        self.bin = tmp / "bin"
        for d in (self.bin, self.share / "flatpak", self.share / "pipx", self.share / "externos", self.lib / "externos",
                  self.sis / "var/lib/apt/lists/partial"):
            d.mkdir(parents=True)
        for nome in ("sudo", "apt-get", "apt-cache", "apt-mark", "dpkg-query", "flatpak", "pipx"):
            (self.bin / nome).write_text(FALSO.replace("CENA", repr(str(self.cena_arq)), 1))
            (self.bin / nome).chmod(0o755)
        self.lista = self.sis / "var/lib/apt/lists/x_Packages"
        self.lista.write_text("")
        self.cena = {"pacotes": json.loads(json.dumps(PACOTES)), "flatpaks": [], "flathub": FLATHUB}

    def rodar(self, *args, resposta=None):
        self.cena_arq.write_text(json.dumps(self.cena))
        env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", GROS_SHARE=str(self.share), GROS_LIB=str(self.lib),
                   GROS_SISTEMA=str(self.sis), GROS_ETC=str(self.tmp / "etc"), LANG="pt_BR.UTF-8")
        if resposta is None:
            r = subprocess.run([sys.executable, str(GROS), *args], capture_output=True, text=True, env=env,
                               stdin=subprocess.DEVNULL, timeout=60)
        else:                                          # num terminal de verdade: o gros pergunta
            dono, ponta = os.openpty()
            os.write(dono, resposta.encode())
            r = subprocess.run([sys.executable, str(GROS), *args], capture_output=True, text=True, env=env, stdin=ponta, timeout=60)
            os.close(ponta)
            os.close(dono)
        self.cena = json.loads(self.cena_arq.read_text())
        return r

    def feito(self):
        """O que mudaria o sistema, na ordem, sem a linha do sudo."""
        log = Path(str(self.cena_arq) + ".log")
        linhas = log.read_text().splitlines() if log.exists() else []
        return [l for l in linhas if not l.startswith("sudo ")]

    def externos(self, estado, codigo=0):
        """gros-externos de mentira: responde o estado e anota o pedido de instalar."""
        (self.lib / "externos/externos.py").write_text(
            "import sys\n"
            f"if sys.argv[1] == 'estado':\n    print('\\n'.join('\\t'.join((p, '1', '', {estado!r})) for p in sys.argv[2:]))\n"
            f"else:\n    open({str(self.cena_arq) + '.log'!r}, 'a').write('externos ' + ' '.join(sys.argv[1:]) + '\\n'); sys.exit({codigo})\n")


@pytest.fixture
def maq(tmp_path):
    return Maquina(tmp_path)


# ------------------------------------------------------------------ install

def test_apt_primeiro_depois_flatpak_com_o_tamanho_antes(maq):
    r = maq.rodar("install", "eng-cad")
    assert r.returncode == 0, r.stderr
    assert maq.feito() == ["apt-get install gros-eng-cad",
                           "flatpak remote-add --system --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo",
                           "flatpak install --system --noninteractive -y flathub org.freecad.FreeCAD"]
    plano = r.stdout.split("Instalar")[0]
    assert "2 pacotes: 50 MB para baixar, 205 MB no disco" in plano
    # a base (KDE 6.10) não está no sistema e entra na conta
    assert "org.freecad.FreeCAD: até 1,0 GB para baixar, 3,0 GB no disco" in plano
    assert "pronto: gros-eng-cad" in r.stdout


def test_pipx_e_externo_do_pacote_pedido(maq):
    maq.externos("falta")
    r = maq.rodar("install", "embedded")
    assert r.returncode == 0, r.stderr
    # o fake não anuncia estado novo depois de instalar; o código 0 do externos.py já diz que deu certo
    assert maq.feito() == ["apt-get install gros-embedded", "pipx install --global --force platformio==6.2.0", "externos instalar arduino-ide"]
    assert "arduino-ide: 205 MB para baixar" in r.stdout


def test_externo_que_o_apt_traz_nao_e_baixado_de_novo(maq):
    maq.cena["pacotes"]["arduino-ide"] = {}
    maq.externos("falta")
    maq.rodar("install", "embedded")
    assert not [l for l in maq.feito() if l.startswith("externos")]


def test_so_os_extras_do_pedido_e_dos_que_ele_puxa(maq):
    maq.cena["pacotes"]["gros-maker"]["Gros-Flatpak"] = "com.orcaslicer.OrcaSlicer"      # instalado, sem o Flatpak dele
    maq.rodar("install", "tudo")
    flat = [l.split()[-1] for l in maq.feito() if l.startswith("flatpak install")]
    assert flat == ["org.freecad.FreeCAD"]


def test_pacote_ja_instalado_completa_o_flatpak_que_faltou(maq):
    maq.cena["pacotes"]["gros-eng-cad"]["instalado"] = True
    maq.rodar("install", "gros-eng-cad")
    assert not [l for l in maq.feito() if l.startswith("apt-get")]
    assert [l for l in maq.feito() if l.startswith("flatpak install")]
    maq.cena["flatpaks"] = ["org.freecad.FreeCAD"]
    antes = maq.feito()
    r = maq.rodar("install", "gros-eng-cad")
    assert r.returncode == 0 and "já instalado" in r.stdout and maq.feito() == antes


def test_flatpak_que_falha_vira_aviso_com_o_comando(maq):
    maq.cena["flatpak_falha"] = ["org.freecad.FreeCAD"]
    r = maq.rodar("install", "eng-cad")
    assert r.returncode == 0
    assert "ficou faltando: org.freecad.FreeCAD" in r.stdout and "gros apps sync" in r.stdout


def test_flathub_mudo_nao_impede(maq):
    maq.cena["flathub_mudo"] = True
    r = maq.rodar("install", "eng-cad")
    assert r.returncode == 0 and "tamanho desconhecido" in r.stdout


def test_externo_que_falha_vira_aviso(maq):
    maq.externos("falta", codigo=1)
    r = maq.rodar("install", "embedded")
    assert r.returncode == 0 and "ficou faltando: arduino-ide" in r.stdout


def test_nao_existe_explica_e_sai_diferente_de_zero(maq):
    r = maq.rodar("install", "nao-existe")
    assert r.returncode == 1 and "não existe o pacote gros-nao-existe" in r.stderr and "apt list" in r.stderr
    r = maq.rodar("install", "eng-card")
    assert r.returncode == 1 and "parecidos: eng-cad" in r.stderr
    r = maq.rodar("install", "htop")
    assert r.returncode == 1 and "sudo apt install htop" in r.stderr
    assert not [l for l in maq.feito() if "install" in l]


def test_sem_fonte_do_gros_explica_o_que_fazer(maq):
    for p in maq.cena["pacotes"].values():
        p["candidato"] = False
    r = maq.rodar("install", "eng-cad")
    assert r.returncode == 1 and "nenhuma fonte com os pacotes do GROS" in r.stderr and "gros distro exportar" in r.stderr
    (maq.sis / "usr/share/gros/apt-local").mkdir(parents=True)
    assert "sudo gros repos sincronizar" in maq.rodar("install", "eng-cad").stderr
    (maq.sis / "run/casper").mkdir(parents=True)
    assert "sessão ao vivo" in maq.rodar("install", "eng-cad").stderr


def test_dependencia_impossivel_mostra_a_mensagem_do_apt(maq):
    r = maq.rodar("install", "quebrado")
    assert r.returncode == 1 and "ros-lyrical-nada" in r.stderr and "gros repos estado" in r.stderr


def test_atualiza_as_listas_vazias_velhas_ou_sem_o_pacote(maq):
    maq.cena["flatpaks"] = ["org.freecad.FreeCAD"]
    maq.rodar("install", "maker")
    assert "apt-get update" not in maq.feito()                    # listas de agora
    velho = time.time() - 2 * 24 * 3600
    for p in ("lists/partial", "lists"):
        os.utime(maq.sis / "var/lib/apt" / p, (velho, velho))
    maq.rodar("install", "maker")
    assert maq.feito().count("apt-get update") == 1
    maq.lista.unlink()                                            # vazias, como a ISO sai (e a pasta acabou de mudar)
    maq.rodar("install", "maker")
    assert maq.feito().count("apt-get update") == 2
    maq.lista.write_text("")
    maq.cena["no_update"] = {"gros-novo": {}}                     # só existe depois do update
    r = maq.rodar("install", "novo")
    assert r.returncode == 0 and maq.feito()[-2:] == ["apt-get update", "apt-get install gros-novo"]


def test_aviso_aparece_antes_de_instalar(maq):
    r = maq.rodar("install", "extra-jogos", resposta="n\n")
    assert "AVISO (gros-extra-jogos): cliente não oficial da loja" in r.stdout and "nada foi mudado" in r.stderr
    assert r.returncode == 1 and not maq.feito()
    assert maq.rodar("install", "extra-jogos", resposta="\n").returncode == 0
    assert maq.feito() == ["apt-get install gros-extra-jogos"]


def test_install_que_tira_pacote(maq):
    r = maq.rodar("install", "conflito")
    assert r.returncode == 1 and "SAEM        snapd" in r.stdout and "--sim" in r.stderr and not maq.feito()
    assert maq.rodar("install", "conflito", "--sim").returncode == 0
    r = maq.rodar("install", "conflito-grave", "--sim")
    assert r.returncode == 1 and "recusado" in r.stderr and "plasma-desktop" in r.stderr


@pytest.mark.parametrize("nome", ["agent-", "agent+", "gros-*", "agent=0.1", "~nagent"])
def test_nome_que_o_apt_leria_de_outro_jeito_e_recusado(maq, nome):
    for verbo in ("install", "remove"):
        assert maq.rodar(verbo, nome).returncode == 2
    assert not maq.feito()


# ------------------------------------------------------------------ remove

def test_remove_mostra_e_pergunta_no_terminal(maq):
    r = maq.rodar("remove", "maker", resposta="\n")               # Enter = não
    assert r.returncode == 1 and "Sai: gros-maker" in r.stdout and not maq.feito()
    assert maq.rodar("remove", "maker", resposta="s\n").returncode == 0
    assert maq.feito() == ["apt-get remove gros-maker"]


@pytest.mark.parametrize("nome", ["core", "desktop"])
def test_cascata_que_leva_a_base_e_recusada_mesmo_com_sim(maq, nome):
    r = maq.rodar("remove", nome, "--sim")
    assert r.returncode == 1 and "recusado" in r.stderr and f"gros-{nome}" in r.stderr and not maq.feito()


def test_cascata_que_leva_kernel_ou_agente_e_recusada(maq):
    maq.cena["pacotes"]["linux-image-7.0.0-1-generic"] = {"instalado": True, "Depends": "gros-maker"}
    r = maq.rodar("remove", "maker", "--sim")
    assert r.returncode == 1 and "linux-image-7.0.0-1-generic" in r.stderr
    del maq.cena["pacotes"]["linux-image-7.0.0-1-generic"]
    maq.cena["pacotes"]["gros-agent"]["Depends"] = "gros-maker"
    r = maq.rodar("remove", "maker", "--sim")
    assert r.returncode == 1 and "gros-agent" in r.stderr and not maq.feito()


def test_agente_e_removivel_e_a_edicao_fica(maq):
    r = maq.rodar("remove", "agent")                              # sem terminal, a cascata pede --sim
    assert r.returncode == 1 and "gros-mcp" in r.stdout and not maq.feito()
    r = maq.rodar("remove", "agent", "--sim")
    assert r.returncode == 0, r.stderr
    assert maq.feito() == ["apt-get remove gros-agent"]
    assert maq.cena["pacotes"]["gros-lite"]["instalado"] and maq.cena["pacotes"]["gros-desktop"]["instalado"]


def test_tirar_parte_da_edicao_segura_o_resto(maq):
    maq.cena["pacotes"]["gros-full"] = {"instalado": True, "Depends": "gros-core (= 0.1.0), gros-desktop (= 0.1.0), gros-maker (= 0.1.0)",
                                        "Recommends": "gros-agent (= 0.1.0)"}
    r = maq.rodar("remove", "maker", "--sim")
    assert r.returncode == 0 and "Sai junto, porque depende: gros-full" in r.stdout
    assert maq.feito() == ["apt-mark manual gros-agent gros-core gros-desktop", "apt-get remove gros-maker"]


def test_oferece_so_o_flatpak_que_ninguem_mais_pede(maq):
    (maq.share / "flatpak/gros-maker.list").write_text("com.orcaslicer.OrcaSlicer\norg.dois.Pedem\n")
    (maq.share / "flatpak/gros-outro.list").write_text("org.dois.Pedem\n")
    maq.cena["flatpaks"] = ["com.orcaslicer.OrcaSlicer", "org.dois.Pedem"]
    r = maq.rodar("remove", "maker", "--sim")
    assert "Ninguém mais pede: com.orcaslicer.OrcaSlicer (flatpak)" in r.stdout
    assert not [l for l in maq.feito() if l.startswith("flatpak")]          # --sim não responde por esta pergunta
    maq.cena["pacotes"]["gros-maker"]["instalado"] = True
    maq.rodar("remove", "maker", resposta="s\ns\n")
    assert maq.feito()[-1] == "flatpak uninstall --system --noninteractive -y com.orcaslicer.OrcaSlicer"


def test_remocao_completa_registrada_por_outro_modulo(maq, tmp_path):
    """Qualquer módulo de cli/ registra o seu pacote no registrar(): ele sai com purge do que a função disser."""
    cli = tmp_path / "cli"
    cli.mkdir()
    (cli / "zz.py").write_text("def registrar(sub, gros):\n"
                               "    gros.REMOCAO_COMPLETA['gros-maker'] = lambda: ['gros-maker', 'linux-modules-extra-9']\n"
                               "    sub.add_parser('zz')\n    return ['zz']\n")
    maq.cena["pacotes"]["linux-modules-extra-9"] = {"instalado": True}
    os.environ["GROS_CLI_DIR"] = str(cli)
    try:
        r = maq.rodar("remove", "maker", "--sim")
    finally:
        del os.environ["GROS_CLI_DIR"]
    assert r.returncode == 0, r.stderr
    assert maq.feito() == ["apt-get purge gros-maker linux-modules-extra-9"]


def test_remover_hw_nvidia_leva_o_driver_inteiro(maq):
    """Contrato com o hw.py de verdade: purge do driver e dos módulos do kernel; o "nvidia" de terceiros fica."""
    fonte = "nvidia-graphics-drivers-595"
    maq.cena["pacotes"].update({
        "gros-hw-nvidia": {"instalado": True}, "linux-modules-nvidia-595": {"instalado": True, "fonte": "linux-restricted-modules"},
        "nvidia-kernel-common-595": {"instalado": True, "fonte": fonte}, "nvidia-driver-580": {"fonte": fonte},
        "nvidia-container-toolkit": {"instalado": True}})
    r = maq.rodar("remove", "hw-nvidia", "--sim")
    assert r.returncode == 0, r.stderr
    assert maq.feito() == ["apt-get purge gros-hw-nvidia linux-modules-nvidia-595 nvidia-kernel-common-595"]


def test_protegidos_contem_a_lista_do_gros_mcp():
    fonte = (RAIZ / "agent/mcp/gros_mcp/ferramentas/pacotes.py").read_text(encoding="utf-8")
    do_mcp = set(re.findall(r'"([^"]+)"', re.search(r"PROTEGIDOS_EXATOS = \{(.*?)\}", fonte, re.S).group(1)))
    meus = (RAIZ / "tools/gros/cli/apps.py").read_text(encoding="utf-8")
    daqui = set(re.findall(r'"([^"]+)"', re.search(r"_PROTEGIDOS = \{(.*?)\}", meus, re.S).group(1)))
    assert do_mcp and do_mcp <= daqui, do_mcp - daqui


# ------------------------------------------------------------------ apps

def _venv_pipx(maq, nome, versao):
    d = maq.sis / "opt/pipx/venvs" / nome
    d.mkdir(parents=True, exist_ok=True)
    (d / "pipx_metadata.json").write_text(json.dumps({"main_package": {"package": nome, "package_version": versao}}))


def test_apps_list_ve_o_pipx_global_e_os_externos(maq):
    maq.externos("antigo")
    (maq.share / "pipx/gros-a.list").write_text("uv==0.14.0\nplatformio==6.2.0\n")
    (maq.share / "externos/gros-b.list").write_text("rstudio\n")
    (maq.share / "flatpak/gros-c.list").write_text("org.x.Y\n")
    _venv_pipx(maq, "uv", "0.14.0")
    saida = maq.rodar("apps", "list").stdout
    assert re.search(r"pipx +instalado +uv==0.14.0 +\(gros-a\)", saida)
    assert re.search(r"pipx +FALTA +platformio==6.2.0", saida)
    assert re.search(r"externo +ANTIGO +rstudio +\(gros-b\)", saida) and re.search(r"flatpak +FALTA +org.x.Y", saida)
    assert not maq.feito()


def test_apps_sync_instala_so_o_que_falta_e_nao_rebaixa(maq):
    maq.externos("ok")
    (maq.share / "pipx/gros-a.list").write_text("uv==0.14.0\nplatformio==6.2.0\n")
    (maq.share / "externos/gros-b.list").write_text("rstudio\n")
    _venv_pipx(maq, "uv", "0.15.1")                               # atualizado à mão: fica
    _venv_pipx(maq, "platformio", "6.1.19")
    r = maq.rodar("apps", "sync")
    assert r.returncode == 0 and "apps em dia" in r.stdout
    assert maq.feito() == ["pipx install --global --force platformio==6.2.0"]


def test_apps_sync_com_falha_sai_um(maq):
    (maq.share / "flatpak/gros-c.list").write_text("org.x.Y\norg.x.Z\n")
    maq.cena["flatpak_falha"] = ["org.x.Y"]
    r = maq.rodar("apps", "sync")
    assert r.returncode == 1 and "não instalaram: org.x.Y" in r.stdout
    assert maq.feito()[-1].endswith("org.x.Z")                    # a falha de um não impede o outro


# ------------------------------------------------------------------ catálogo e .deb

@pytest.fixture(scope="module")
def metas(tmp_path_factory):
    import importlib.util
    spec = importlib.util.spec_from_file_location("gerar_meta_apps", RAIZ / "tools" / "gerar-metapacotes.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.SAIDA = tmp_path_factory.mktemp("meta") / "meta"

    def gerar(**kw):
        m.gerar(kw.get("sem_fornecedor", False), kw.get("sem_externos", False))
        return m.SAIDA
    return gerar


def campo(d, pacote, nome):
    texto = (d / pacote / "control").read_text(encoding="utf-8")
    m = re.search(rf"^{nome}:((?:.*\n)(?:[ \t].*\n)*)", texto, re.M)
    return " ".join(m.group(1).split()) if m else ""


def test_o_agente_e_recomendado_nas_duas_edicoes(metas):
    d = metas()
    for edicao, opcionais in (("gros-lite", {"gros-agent", "gros-mcp", "gros-claude"}),
                              ("gros-full", {"gros-agent", "gros-mcp", "gros-claude", "gros-claude-desktop", "gros-wallpapers"})):
        nomes = lambda c: {x.strip().split()[0] for x in campo(d, edicao, c).split(",")}  # noqa: E731
        assert nomes("Recommends") == opcionais and not nomes("Depends") & opcionais
        assert {"gros-core", "gros-desktop"} <= nomes("Depends")


def test_externo_e_recomendado_listado_e_tem_tamanho(metas):
    d = metas()
    externos = ["arduino-ide", "micro-ros-arduino"]
    assert campo(d, "gros-embedded", "Recommends") == ", ".join(externos)
    assert not any(e in campo(d, "gros-embedded", "Depends") for e in externos)
    assert "gros-externos (" in campo(d, "gros-embedded", "Depends")
    assert (d / "gros-embedded/raiz/usr/share/gros/externos/gros-embedded.list").read_text().split() == externos
    for item in (campo(d, "gros-estatistica", "Gros-Externo") + " " + campo(d, "gros-embedded", "Gros-Externo")).split():
        assert re.fullmatch(r"[a-z0-9-]+=\d{6,9}", item), item              # o menor, o metRology, tem 229 KB
    # sem o .deb do fornecedor na montagem, a lista continua: é ela que o gros install segue
    d = metas(sem_externos=True)
    assert campo(d, "gros-embedded", "Suggests") == ", ".join(externos) and campo(d, "gros-embedded", "Recommends") == ""
    assert (d / "gros-embedded/raiz/usr/share/gros/externos/gros-embedded.list").exists()


def test_quem_pede_flatpak_ou_pipx_depende_da_ferramenta_e_fixa_a_versao(metas):
    d = metas()
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "packages/metapacotes.ini", encoding="utf-8")
    vistos = set()
    for nome in cp.sections():
        for canal, ferramenta in (("flatpak", "Gros-Flatpak"), ("pipx", "Gros-Pipx")):
            itens = cp[nome].get(canal, "").split()
            assert campo(d, nome, ferramenta).split() == itens, nome
            if itens:
                vistos.add(canal)
                assert canal in campo(d, nome, "Depends").split(", "), (nome, canal)
        for p in cp[nome].get("pipx", "").split():
            assert re.fullmatch(r"[a-z0-9-]+==\d+(\.\d+)+", p), (nome, p)
    assert vistos == {"flatpak", "pipx"}


def test_aviso_do_catalogo_chega_ao_control(metas):
    assert "não oficiais" in campo(metas(), "gros-extra-jogos", "Gros-Aviso")


def test_metas_opcionais_existem():
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "packages/metapacotes.ini", encoding="utf-8")
    reais = {p.parent.name for p in (RAIZ / "packages").glob("*/control")} | set(cp.sections())
    for s in cp.sections():
        assert set(cp[s].get("metas_opcionais", "").split()) <= reais
