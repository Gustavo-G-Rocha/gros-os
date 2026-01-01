"""instalar.sh (ADR 0039) contra um Kubuntu de mentira: tests/dados/kubuntu_falso.py responde por apt, snap, snapper...

A conversão de verdade, com os pacotes do Kubuntu, é o tests/instalar-chroot.sh (root, horas).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
FALSO = RAIZ / "tests" / "dados" / "kubuntu_falso.py"
PROGRAMAS = "apt-get apt-cache apt-mark dpkg-reconfigure snap snapper runuser flatpak gros modinfo reboot shutdown systemctl".split()
APTLOCAL = "usr/lib/gros/repos/aptlocal.py"
LISTAS = ("grupos", "grupos_do_sistema")
FIREFOX_SNAP, FIREFOX_MOZILLA = "1:1snap1-0ubuntu9.1", "160.0~build1"
SPECTACLE, MODO_ROS = "[services][org.kde.spectacle.desktop]", "[services][gros-modo-ros.desktop]"
KONSOLE = "[services][org.kde.konsole.desktop]"
PERFIL = "[Install0123456789ABCDEF]\nDefault=abc.default\nLocked=1\n\n[Profile0]\nName=default\nPath=abc.default\n"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="precisa de bash")


def escrever(arq: Path, texto: str = "") -> None:
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_text(texto, encoding="utf-8", newline="\n")


def do_grupo(texto: str, grupo: str) -> list[str]:
    """As linhas de um grupo de um arquivo do KConfig."""
    assert texto.splitlines().count(grupo) <= 1, f"{grupo} repetido"
    return [l for l in texto.partition(f"{grupo}\n")[2].partition("\n[")[0].splitlines() if l.strip() and l[0] != "["]


class Kubuntu:
    def __init__(self, tmp: Path):
        self.raiz, self.pasta, self.bin = tmp / "raiz", tmp / "falso", tmp / "bin"
        for p in (self.raiz / "proc", self.raiz / "sys", self.pasta, self.bin):
            p.mkdir(parents=True)
        for prog in PROGRAMAS:
            self.programa(prog, f'exec "{Path(sys.executable).as_posix()}" -ISX utf8 "{FALSO.as_posix()}" {prog} "$@"')
        self.programa("python3", f'exec "{Path(sys.executable).as_posix()}" "$@"')
        escrever(self.raiz / "etc/os-release", 'PRETTY_NAME="Ubuntu 26.04 LTS"\nVERSION_CODENAME=resolute\n')
        escrever(self.raiz / "usr/lib/gros/repos/fontes", "#!/bin/sh\nexit 0\n")
        (self.raiz / "usr/lib/gros/repos/fontes").chmod(0o755)
        escrever(self.raiz / APTLOCAL, f"import sys\nopen({(self.pasta / 'aptlocal').as_posix()!r}, 'w').write(' '.join(sys.argv[1:]))\n"
                 "print('Repositório\\npublicado: 3 pacote(s). Chegam na atualização\\n\\nfim')\n")
        (self.raiz / "lib/modules/7.0.0-1-generic").mkdir(parents=True)
        self.casa = self.raiz / "home/ana"
        escrever(self.casa / "snap/firefox/common/.mozilla/firefox/profiles.ini", PERFIL)
        escrever(self.casa / "snap/firefox/common/.mozilla/firefox/abc.default/logins.json", "senhas")
        escrever(self.casa / "snap/thunderbird/common/cartas", "cartas")
        chega = self.pasta / "chega-com-o-gros"
        shutil.copytree(RAIZ / "packages/gros-desktop/raiz/etc/skel", chega / "etc/skel")
        escrever(chega / "etc/gros/agent.level", "1\n")
        self.repo = tmp / "repo do gros"
        escrever(self.repo / "dists/resolute/Release")
        (self.repo / "pool").mkdir()
        self.estado = {
            "pacotes": {"kubuntu-desktop": "1.496", "snapd": "2.78", "plasma-discover-backend-snap": "6.6.7", "modemmanager": "1.25",
                        "brltty": "6.7", "firefox": FIREFOX_SNAP, "thunderbird": "2:1snap1-0ubuntu5", "sddm": "0.21", "kate": "25"},
            "candidatos": {"gros-repos": "0.1.0", "gros-lite": "0.1.0", "gros-hw": "0.1.0", "gros-hw-nvidia": "0.1.0",
                           "firefox": FIREFOX_MOZILLA, "snapper": "0.13", "btrfs-progs": "6"},
            "junto": {"gros-lite": ["Inst gros-core (0.1.0 GROS [all])", "Purg kubuntu-desktop [1.496]"]},
            "snaps": {"core24": "base", "snapd": "snapd", "firefox": "-", "thunderbird": "-"}, "snap_preso": [],
            "orfaos": ["lib-velha"], "orfaos_novos": ["kate", "linux-image-6.9"], "update": 0, "baixar": 0, "baixa": "1,800 MB",
            "audit": "", "arq": "amd64", "fs": "btrfs", "livre": 60000, "virt": "oracle", "snapper": 0, "snapshots": [],
            "grupos": ["ana", "sudo", "plugdev"], "grupos_do_sistema": ["dialout", "plugdev", "video", "render"], "apps": [],
        }

    def programa(self, nome: str, corpo: str) -> None:
        escrever(self.bin / nome, f"#!/bin/bash\n{corpo}\n")
        (self.bin / nome).chmod(0o755)

    def rodar(self, *args, repo=True, sudo_user="ana", entrada=None, script=RAIZ / "instalar.sh"):
        e = self.estado
        escrever(self.pasta / "estado.json", json.dumps(e))
        escrever(self.pasta / "chamadas")
        escrever(self.pasta / "pacotes", "".join(f"{n} {v}\n" for n, v in e["pacotes"].items()))
        for lista in LISTAS:
            escrever(self.pasta / lista, "\n".join(e[lista]) + "\n")
        amb = {**os.environ, "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}", "GROS_RAIZ": self.raiz.as_posix(),
               "FALSO": self.pasta.as_posix(), "SUDO_USER": sudo_user, "PYTHONUTF8": "1",
               "BASH_ENV": FALSO.with_suffix(".sh").as_posix(), **{f"FALSO_{k.upper()}": str(e[k]) for k in ("fs", "livre", "virt", "audit", "arq")}}
        cmd = ["bash", script.as_posix(), *args, *(["--repo", self.repo.as_posix()] if repo else [])]
        if entrada is None:
            r = subprocess.run(cmd, env=amb, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", timeout=120)
        else:                                      # um terminal de verdade na entrada
            pty = pytest.importorskip("pty")
            mestre, escravo = pty.openpty()
            os.write(mestre, entrada.encode())
            r = subprocess.run(cmd, env=amb, stdin=escravo, capture_output=True, text=True, encoding="utf-8", timeout=120)
            os.close(mestre)
            os.close(escravo)
        self.estado = json.loads((self.pasta / "estado.json").read_text(encoding="utf-8"))
        self.estado["pacotes"] = dict(x.split() for x in (self.pasta / "pacotes").read_text(encoding="utf-8").splitlines())
        for lista in LISTAS:
            self.estado[lista] = (self.pasta / lista).read_text(encoding="utf-8").split()
        self.chamadas = (self.pasta / "chamadas").read_text(encoding="utf-8").splitlines()
        self.saida = r.stdout + r.stderr
        return r.returncode

    def quando(self, *trechos) -> int:
        """Posição da primeira chamada que tem todos os trechos."""
        for i, c in enumerate(self.chamadas):
            if all(t in c for t in trechos):
                return i
        raise AssertionError(f"ninguém chamou {trechos}:\n" + "\n".join(self.chamadas))

    def arvore(self) -> dict:
        return {p.relative_to(self.raiz).as_posix(): p.read_bytes() for p in sorted(self.raiz.rglob("*"))
                if p.is_file() and "var/log" not in p.as_posix()}

    def atalhos(self) -> str:
        return (self.casa / ".config/kglobalshortcutsrc").read_text(encoding="utf-8")


@pytest.fixture
def pc(tmp_path):
    return Kubuntu(tmp_path)


VELHO = f"[kwin]\nOverview=Meta+W,Meta+W,Visão geral\n\n{SPECTACLE}\nActiveWindowScreenShot=Meta+Print\n"


@pytest.fixture(scope="module")
def convertido(tmp_path_factory):
    """Uma conversão completa, olhada por vários testes. Quem muda alguma coisa usa o `pc`."""
    pc = Kubuntu(tmp_path_factory.mktemp("convertido"))
    escrever(pc.casa / ".config/kglobalshortcutsrc", VELHO)
    assert pc.rodar("lite", "--sim") == 0, pc.saida
    return pc


def test_conversao_inteira(convertido):
    pc = convertido
    p = pc.estado["pacotes"]
    assert {"gros-lite", "gros-hw", "gros-repos", "gros-core"} <= set(p)
    assert not {"snapd", "modemmanager", "brltty", "plasma-discover-backend-snap", "thunderbird"} & set(p)
    assert "gros-hw-nvidia" not in p, "máquina sem placa NVIDIA"
    assert p["firefox"] == FIREFOX_MOZILLA
    assert pc.estado["snaps"] == {}
    assert set("dialout plugdev video render kvm".split()) <= set(pc.estado["grupos"])
    assert "thunderbird" in pc.saida.split("Saem estes programas:")[1].splitlines()[0]
    assert "core24" not in pc.saida
    assert "1800 MB para baixar, 7300 MB no disco" in pc.saida
    assert "nível 1" in pc.saida
    # o apt não pode deixar os programas do Kubuntu na fila do autoremove; kernel velho pode
    assert "apt-mark manual kate" in pc.chamadas
    # reiniciar é da pessoa
    assert "sudo reboot" in pc.saida
    assert not [c for c in pc.chamadas if c.startswith(("reboot", "shutdown", "systemctl"))]
    # a fonte sem assinatura não fica no sistema
    assert not (pc.raiz / "etc/apt/sources.list.d/instalador-gros.sources").exists()
    assert not (pc.raiz / "var/cache/gros-instalar").exists()


def test_nada_sai_antes_de_tudo_estar_baixado_e_do_snapshot(convertido):
    pc = convertido
    baixou, foto = pc.quando("--download-only"), pc.quando("snapper", "create --print-number")
    tirou = pc.quando("snap remove")
    instalou = next(i for i, c in enumerate(pc.chamadas) if "install -y -q --purge" in c and "--download-only" not in c)
    assert baixou < foto < tirou < instalou
    assert "undochange 1..0" in pc.saida


def test_download_que_falha_deixa_o_kubuntu_inteiro(pc):
    pc.estado["baixar"] = 100
    antes = dict(pc.estado["pacotes"])
    assert pc.rodar("lite", "--sim") != 0
    assert "Nada saiu do lugar" in pc.saida
    assert pc.estado["pacotes"] == {**antes, "gros-repos": "0.1.0"}
    assert len(pc.estado["snaps"]) == 4 and (pc.casa / "snap/firefox").is_dir()


def test_segunda_rodada_nao_muda_nada(pc):
    assert pc.rodar("lite", "--sim") == 0, pc.saida
    escrever(pc.casa / ".config/kglobalshortcutsrc", pc.atalhos().replace("Meta+R\n", "Meta+F9\n"))       # escolha da pessoa
    antes, estado = pc.arvore(), json.dumps(pc.estado, sort_keys=True)
    assert pc.rodar("lite") == 0, pc.saida            # sem --sim: não há o que perguntar
    assert "nada mudou" in pc.saida
    assert pc.arvore() == antes
    assert json.dumps(pc.estado, sort_keys=True) == estado


def test_dados_dos_snaps_ficam_e_o_firefox_novo_acha_o_perfil(convertido):
    pc = convertido
    assert (pc.casa / "snap-antes-do-gros/thunderbird/common/cartas").read_text() == "cartas"
    assert (pc.casa / ".mozilla/firefox/abc.default/logins.json").read_text() == "senhas"
    ini = (pc.casa / ".mozilla/firefox/profiles.ini").read_text()
    assert "[Install4F96D1932A9F858E]\nDefault=abc.default" in ini and "0123456789ABCDEF" not in ini


def test_perfil_do_firefox_que_ja_existe_nao_e_tocado(pc):
    escrever(pc.casa / ".mozilla/firefox/profiles.ini", "meu")
    assert pc.rodar("lite", "--sim") == 0, pc.saida
    assert (pc.casa / ".mozilla/firefox/profiles.ini").read_text() == "meu"


def test_snap_que_nao_sai_devolve_os_dados(pc):
    pc.estado["snap_preso"] = ["thunderbird"]
    assert pc.rodar("lite", "--sim") != 0
    assert "não consegui tirar" in pc.saida and "thunderbird" in pc.saida
    assert (pc.casa / "snap/thunderbird/common/cartas").exists()
    assert "gros-lite" not in pc.estado["pacotes"]


@pytest.mark.parametrize("mudanca, args, mensagem", [
    ({"arq": "arm64"}, [], "64 bits"),
    ({"livre": 9000}, [], "faltam espaço|falta espaço"),
    ({"livre": 30000, "candidatos+": {"gros-full": "0.1.0"}}, ["full"], "45 GB"),
    ({"baixa": "52.5 GB"}, [], "não cabe"),
    ({"audit": "meio instalado"}, [], "dpkg --configure -a"),
    ({"virt": "none"}, [], "Portão de Instalação Real"),
    ({"update": 100}, [], "Confira a internet"),
    ({"junto": {"gros-lite": ["Remv sddm [0.21]"]}}, [], "pacote essencial"),
    ({"junto": {"gros-lite": ["Inst kate [25] (24 GROS [amd64])"]}}, [], "versão mais velha"),
    ({"junto": {"gros-lite": ["Inst dkms (3 Ubuntu [all])"]}}, [], "Secure Boot"),
    ({"candidatos": {"gros-repos": "0.1.0"}}, [], "--incluir ros,extras"),
])
def test_recusas(pc, mudanca, args, mensagem):
    for chave, valor in mudanca.items():
        if chave.endswith("+"):
            pc.estado[chave[:-1]].update(valor)
        else:
            pc.estado[chave] = valor
    antes = dict(pc.estado["pacotes"])
    assert pc.rodar(*(args or ["lite"]), "--sim") == 1
    assert any(m in pc.saida for m in mensagem.split("|")), pc.saida
    pc.estado["pacotes"].pop("gros-repos", None)
    assert pc.estado["pacotes"] == antes and len(pc.estado["snaps"]) == 4
    assert not (pc.raiz / "etc/apt/sources.list.d/instalador-gros.sources").exists()


@pytest.mark.parametrize("arquivo, texto, mensagem", [
    ("etc/os-release", 'PRETTY_NAME="Ubuntu 24.04"\nVERSION_CODENAME=noble\n', "Ubuntu 24.04"),
    ("run/casper/x", "", "sessão ao vivo"),
    ("proc/cmdline", "quiet boot=casper splash", "sessão ao vivo"),
])
def test_recusa_sistema_errado(pc, arquivo, texto, mensagem):
    escrever(pc.raiz / arquivo, texto)
    assert pc.rodar("lite", "--sim") == 1
    assert mensagem in pc.saida
    assert "apt-get" not in "\n".join(pc.chamadas)


@pytest.mark.parametrize("quem", ["", "root"])
def test_sem_usuario_recusa(pc, quem):
    assert pc.rodar("lite", "--sim", sudo_user=quem) == 1
    assert "rode com sudo" in pc.saida


def test_de_onde_vem_o_repositorio(pc):
    assert pc.rodar("lite", "--sim", repo=False) == 1
    assert "gros distro exportar" in pc.saida and "apt-get update" not in "\n".join(pc.chamadas)
    assert pc.rodar("lite", "--sim", "--repo", str(pc.casa), repo=False) == 1
    assert "não é um repositório" in pc.saida
    # endereço de rede sem --sem-assinatura: ninguém garante o pacote
    assert pc.rodar("lite", "--sim", "--repo", "http://10.0.2.2/apt", repo=False) == 1
    assert "--sem-assinatura" in pc.saida and "apt-get update" not in "\n".join(pc.chamadas)
    assert pc.rodar("lite", "--sim", "--repo", "http://10.0.2.2/apt", "--sem-assinatura", repo=False) == 0, pc.saida
    assert "ficou vazio" in pc.saida and not (pc.pasta / "aptlocal").exists()


def test_os_pacotes_ficam_no_repositorio_deste_pc(convertido, pc):
    """Sem isto o PC convertido não teria de onde receber atualização nem o gros install."""
    chamada = (convertido.pasta / "aptlocal").read_text(encoding="utf-8").split()
    assert chamada[:4] == ["publicar", "--sim", "--de", "instalar.sh"] and chamada[4].endswith("var/cache/gros-instalar/pool")
    assert "publicado: 3 pacote" in convertido.saida
    escrever(pc.raiz / APTLOCAL, "import sys\nsys.exit('deu ruim')\n")
    assert pc.rodar("lite", "--sim") == 0, "a conversão já terminou: isto só avisa"
    assert "deu ruim" in pc.saida and "gros distro publicar" in pc.saida


APTLOCAL_DAQUI = RAIZ / "packages/gros-repos/raiz" / APTLOCAL


@pytest.fixture
def exportado(pc, tmp_path):
    """O --repo vira a pasta de um "gros distro exportar" de verdade, com chave de teste. Devolve a impressão digital."""
    if os.name == "nt" or any(shutil.which(p) is None for p in ("dpkg-deb", "gpg", "gpgv")):
        pytest.skip("precisa de dpkg-deb, gpg e gpgv")
    from test_repo_local import deb
    with tempfile.TemporaryDirectory(prefix="gi", dir="/tmp") as outro_pc:      # curto: o soquete do gpg mora aqui
        def apt(*args):
            return subprocess.run([sys.executable, "-I", APTLOCAL_DAQUI, "--raiz", outro_pc, *args], check=True, capture_output=True, text=True).stdout
        apt("semear", deb(tmp_path, "gros-core"))
        apt("iniciar")
        shutil.rmtree(pc.repo)
        chave = re.search(r"[0-9A-F]{40}", apt("exportar", tmp_path)).group()
    pc.repo = tmp_path / "gros-apt"
    return chave


def test_pasta_exportada_so_entra_com_a_chave_conferida(pc, exportado):
    fonte, antes = espiar_fonte(pc), dict(pc.estado["pacotes"])
    assert pc.rodar("lite", "--sim") == 1 and f"--chave {exportado}" in pc.saida, "ninguém conferiu a chave"
    assert pc.rodar("lite", "--sim", "--chave", "A1" * 20) == 1 and "não é a chave" in pc.saida
    assert pc.rodar("lite", entrada="nao\n") == 0 and "Nada foi mudado" in pc.saida and exportado in pc.saida
    assert pc.estado["pacotes"] == antes and not fonte.exists()
    assert pc.rodar("lite", "--sim", "--chave", exportado.lower()) == 0, pc.saida
    texto = fonte.read_text()                              # os pacotes quem confere é o apt, com essa chave
    assert "Signed-By: /var/cache/gros-instalar/chave-publica.gpg\n" in texto and "Trusted" not in texto
    chamada = (pc.pasta / "aptlocal").read_text(encoding="utf-8").split()
    assert chamada[-2].lower() == f"--chave={exportado}".lower() and chamada[-1].endswith("var/cache/gros-instalar")


@pytest.mark.parametrize("estrago", ["indice", "assinatura", "sem chave", "sem nada"])
def test_pasta_exportada_e_mexida_nao_entra(pc, exportado, estrago):
    dists = pc.repo / "dists/resolute"
    alvo = dists / ("InRelease" if estrago == "assinatura" else "main/binary-amd64/Packages")
    alvo.write_text(alvo.read_text().replace("gros", "gr0s", 1).replace("GROS", "GR0S", 1))
    if estrago.startswith("sem"):
        (pc.repo / "chave-publica.gpg").unlink()
    if estrago == "sem nada":
        (dists / "InRelease").unlink()                     # tirar a assinatura não vira "pasta sem assinatura" para quem disse a chave
    assert pc.rodar("lite", "--sim", "--chave", exportado) == 1
    assert "gros-repos" not in pc.estado["pacotes"] and "apt-get install" not in "\n".join(pc.chamadas), pc.saida


def test_pasta_sem_assinatura_avisa(convertido):
    assert "não tem assinatura" in convertido.saida


def espiar_fonte(pc):
    """O apt-get update de mentira passa a guardar a fonte temporária, que some no fim."""
    corpo = (pc.bin / "apt-get").read_text(encoding="utf-8").split("\n", 1)[1]
    fonte = (pc.raiz / "etc/apt/sources.list.d/instalador-gros.sources").as_posix()
    pc.programa("apt-get", f'cp "{fonte}" "{pc.pasta.as_posix()}/fonte" 2>/dev/null\n{corpo}')
    return pc.pasta / "fonte"


def test_pasta_local_vai_para_onde_o_apt_le(pc):
    fonte = espiar_fonte(pc)
    assert pc.rodar("lite", "--simular") == 0, pc.saida
    texto = fonte.read_text()
    assert "URIs: file:/var/cache/gros-instalar\n" in texto and "Suites: resolute" in texto and "Trusted: yes" in texto


def placa(pc, dispositivo):
    d = pc.raiz / "sys/bus/pci/devices/0000:01:00.0" if os.name != "nt" else pc.raiz / "sys/bus/pci/devices/01"
    for nome, valor in (("vendor", "0x10de"), ("device", dispositivo), ("class", "0x030000")):
        escrever(d / nome, valor + "\n")


def test_nvidia_so_com_placa_que_o_driver_aceita(pc):
    placa(pc, "0x1f82")                       # GTX 1650
    assert pc.rodar("lite", "--sim") == 0, pc.saida
    assert "gros-hw-nvidia" in pc.estado["pacotes"]


def test_nvidia_antiga_fica_com_o_driver_livre(pc):
    placa(pc, "0x1c81")                       # GTX 1050
    assert pc.rodar("lite", "--sim") == 0, pc.saida
    assert "gros-hw-nvidia" not in pc.estado["pacotes"]


def test_nvidia_que_pediria_dkms_fica_de_fora(pc):
    placa(pc, "0x1f82")
    pc.estado["junto"]["gros-hw-nvidia"] = ["Inst nvidia-dkms-595-open (595 Ubuntu [amd64])"]
    assert pc.rodar("lite", "--sim") == 0, pc.saida
    assert "gros-lite" in pc.estado["pacotes"] and "gros-hw-nvidia" not in pc.estado["pacotes"]
    assert "driver livre" in pc.saida


def test_dkms_que_ja_estava_nao_impede(pc):
    pc.estado["pacotes"]["dkms"] = "2"
    pc.estado["junto"]["gros-lite"].append("Inst dkms [2] (3 Ubuntu [all])")
    assert pc.rodar("lite", "--sim") == 0, pc.saida


def test_ext4_pergunta_e_nao_tira_snapshot(pc):
    pc.estado["fs"] = "ext4"
    assert pc.rodar("lite") == 1
    assert "NÃO HÁ VOLTA ATRÁS" in pc.saida and "precisa de um terminal" in pc.saida
    assert "gros-repos" not in pc.estado["pacotes"]
    assert pc.rodar("lite", "--sim") == 0, pc.saida
    assert pc.estado["snapshots"] == []


def test_quem_nao_digita_sim_fica_com_o_kubuntu(pc):
    antes = dict(pc.estado["pacotes"])
    assert pc.rodar("lite", entrada="nao\n") == 0, pc.saida
    assert "Nada foi mudado" in pc.saida
    assert pc.estado["pacotes"] == antes, "o gros-repos tem de sair também"
    assert pc.rodar("lite", entrada="sim\n") == 0, pc.saida
    assert "gros-lite" in pc.estado["pacotes"]


def test_simular_mostra_e_nao_muda(pc):
    antes, arvore = dict(pc.estado["pacotes"]), pc.arvore()
    assert pc.rodar("lite", "--simular") == 0, pc.saida
    assert "saem: brltty kubuntu-desktop modemmanager" in pc.saida
    assert pc.estado["pacotes"] == antes and pc.arvore() == arvore and len(pc.estado["snaps"]) == 4


def test_sem_snapshot_no_btrfs_pergunta(pc):
    pc.estado["snapper"] = 1
    assert pc.rodar("lite", "--sim") == 0, pc.saida
    assert "não terá volta atrás" in pc.saida


def test_atalhos_entram_com_copia_e_sem_apagar(convertido):
    pc, velho = convertido, VELHO
    novo = pc.atalhos()
    for linha in velho.split("\n"):
        assert linha in novo
    assert f"{SPECTACLE}\nRecordRegion=Meta+Shift+R\nActiveWindowScreenShot=Meta+Print" in novo
    assert f"{MODO_ROS}\n_launch=Meta+R\n" in novo
    copias = list((pc.casa / ".config").glob("kglobalshortcutsrc.antes-do-gros-*"))
    assert [c.read_text(encoding="utf-8") for c in copias] == [velho]


@pytest.mark.parametrize("velho", [f"{MODO_ROS}\n_launch=Meta+F9\n", "[kwin]\nMinha acao=Meta+R,none,Minha ação\n"])
def test_atalho_que_a_pessoa_escolheu_vence(pc, velho):
    escrever(pc.casa / ".config/kglobalshortcutsrc", velho)
    assert pc.rodar("lite", "--sim") == 0, pc.saida
    grupo, linha = velho.splitlines()
    assert linha in do_grupo(pc.atalhos(), grupo) and "_launch=Meta+R" not in pc.atalhos().splitlines()


def test_meta_t_passa_do_editor_de_ladrilhos_para_o_konsole(pc):
    # o KWin grava no arquivo também os atalhos de fábrica: não é escolha da pessoa
    escrever(pc.casa / ".config/kglobalshortcutsrc", "[kwin]\nEdit Tiles=Meta+T,Meta+T,Editor de ladrilhos\nCube=none,none,Cubo\n")
    assert pc.rodar("lite", "--sim") == 0, pc.saida
    assert do_grupo(pc.atalhos(), "[kwin]") == ["Edit Tiles=none,Meta+T,Toggle Tiles Editor", "Cube=none,none,Cubo"]
    assert do_grupo(pc.atalhos(), KONSOLE) == [r"_launch=Ctrl+Alt+T\tMeta+T"]


def test_meta_t_que_a_pessoa_escolheu_fica_com_ela(pc):
    escrever(pc.casa / ".config/kglobalshortcutsrc", "[kwin]\nMinha acao=Meta+T,none,Minha ação\n")
    assert pc.rodar("lite", "--sim") == 0, pc.saida
    assert "Minha acao=Meta+T,none,Minha ação" in do_grupo(pc.atalhos(), "[kwin]") and not do_grupo(pc.atalhos(), KONSOLE)


def test_atalho_que_o_plasma_gravou_durante_a_instalacao_nao_conta_como_escolha(pc):
    # o kglobalacceld ligado vê o .desktop novo e grava "none", porque o Meta+R ainda é do Spectacle
    escrever(pc.pasta / "chega-com-o-gros/home/ana/.config/kglobalshortcutsrc", f"{MODO_ROS}\n_launch=none\n")
    assert pc.rodar("lite", "--sim") == 0, pc.saida
    assert do_grupo(pc.atalhos(), MODO_ROS) == ["_launch=Meta+R"] and "_launch=none" not in pc.atalhos()


def test_flatpaks_so_com_aceite(pc):
    pc.estado["apps"] = ["org.exemplo.Um"]
    assert pc.rodar("lite", "--sim") == 0, pc.saida
    assert "100 MB para baixar e 1500 MB no disco" in pc.saida
    assert pc.estado["apps"] == ["org.exemplo.Um"] and "gros apps sync" in pc.saida
    assert pc.rodar("lite", "--sim", "--com-apps") == 0, pc.saida
    assert pc.estado["apps"] == []


def test_argumentos():
    r = subprocess.run(["bash", (RAIZ / "instalar.sh").as_posix(), "--help"], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0 and "--repo" in r.stdout and "set -euo" not in r.stdout
    for args in ([], ["grande"], ["lite", "--nada"]):
        assert subprocess.run(["bash", (RAIZ / "instalar.sh").as_posix(), *args], capture_output=True).returncode == 2
