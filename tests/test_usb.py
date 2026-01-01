"""A tabela única de aparelhos USB (/usr/share/gros/hw/usb.tsv, ADR 0035), a regra udev da RealSense e a skill gros-hardware."""
import configparser
import importlib.util
import re
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
CORE = RAIZ / "packages/gros-core/raiz/usr"
TABELA = CORE / "share/gros/hw/usb.tsv"
REALSENSE = CORE / "lib/udev/rules.d/62-gros-realsense.rules"
SKILL = (RAIZ / "agent/skills/gros-hardware/SKILL.md").read_text(encoding="utf-8")

spec = importlib.util.spec_from_file_location("gros_usb", RAIZ / "tools/gros/cli/_usb.py")
usb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usb)

LINHAS = [l.split("\t") for l in TABELA.read_text(encoding="utf-8").splitlines() if l and not l.startswith("#")]


def catalogo():
    cp = configparser.ConfigParser(interpolation=None, strict=True)
    cp.read(RAIZ / "packages/metapacotes.ini", encoding="utf-8")
    return cp


def test_tabela_bem_formada():
    cp = catalogo()
    vistos = set()
    for campos in LINHAS:
        assert len(campos) == 4, campos
        vid, pid, nome, pacotes = campos
        assert re.fullmatch(r"[0-9a-f]{4}", vid) and re.fullmatch(r"[0-9a-f]{4}|[0-9a-f]{0,3}\*", pid) and nome.strip() == nome != "", campos
        assert (vid, pid) not in vistos, f"repetido: {campos}"
        vistos.add((vid, pid))
        for p in () if pacotes == "-" else pacotes.split():
            assert cp.has_section(p), f"{p} não existe no metapacotes.ini"


@pytest.mark.parametrize("vid,pid,nome,pacote", [
    ("1532", "0084", "Razer", "gros-extra-perifericos"), ("046d", "c52b", "receptor Logitech", "gros-extra-perifericos"),
    ("1b1c", "1b2d", "Corsair", "gros-extra-perifericos"), ("056a", "0374", "Wacom", None),
    ("0fd9", "0080", "Stream Deck", "gros-extra-perifericos"), ("054c", "0ce6", "Sony DualSense", "gros-robot-drivers"),
    ("057e", "2009", "Nintendo", "gros-robot-drivers"), ("0bda", "2838", "RTL-SDR", "gros-extra-radio"),
    ("04b5", "6022", "Hantek", "gros-embedded"), ("10C4", "EA60", "CP210x", "gros-robot-drivers"), ("8086", "0b3a", "D435i", "gros-robot-drivers"),
])
def test_marcas_pedidas(vid, pid, nome, pacote):
    item = usb.procurar(vid, pid)
    assert nome in item.nome and (pacote in item.pacotes if pacote else item.pacotes == ())


def test_o_mais_especifico_ganha_e_o_desconhecido_nao_inventa():
    assert "RTL-SDR" in usb.procurar("0bda", "2838").nome and "rede" in usb.procurar("0bda", "8153").nome
    assert usb.procurar("046d", "c077") is None                          # mouse Logitech comum: não precisa de nada
    assert usb.procurar("8086", "0aaa") is None and usb.procurar(None, None) is None and usb.procurar("beef", "0001") is None


def test_sugestoes_sem_repetir_nem_o_que_ja_tem():
    ids = {("2341", "0043"), ("2341", "0042"), ("1532", "0084")}
    assert usb.sugestoes(ids, lambda p: False) == [("gros-embedded", ["Arduino (oficial)"]), ("gros-extra-perifericos", ["Razer"])]
    assert usb.sugestoes(ids, lambda p: p == "gros-embedded") == [("gros-extra-perifericos", ["Razer"])]


def test_ninguem_mais_tem_lista_propria_de_usb():
    """As três listas que divergiam (gros-mcp, assistente e doctor) saíram: aparelho novo é uma linha na tabela."""
    for arq in ("agent/mcp/gros_mcp/ferramentas/hardware.py", "tools/boas-vindas/boasvindas/ambiente.py", "tools/gros/cli/hw.py"):
        codigo = (RAIZ / arq).read_text(encoding="utf-8")
        assert not re.search(r"""["'](10c4|1a86|0403|2341|303a)""", codigo), arq


# ------------------------------------------------------------------ RealSense

def test_regra_da_realsense_e_a_tabela_tem_os_mesmos_numeros():
    regra = REALSENSE.read_text(encoding="utf-8")
    da_regra = {(v, p) for v, ps in re.findall(r'ATTRS\{idVendor\}=="(\w+)", ATTRS\{idProduct\}=="([\w|]+)"', regra) for p in ps.split("|")}
    da_tabela = {(v, p) for v, p, nome, _ in LINHAS if "RealSense" in nome}
    assert len(da_regra) > 40 and da_regra | {("38e5", "*")} == da_tabela and 'ATTRS{idVendor}=="38e5"' in regra


def test_regra_da_realsense_nao_abre_para_todos():
    linhas = [l for l in REALSENSE.read_text(encoding="utf-8").splitlines() if not l.startswith("#")]
    texto = "\n".join(linhas)
    assert "0666" not in texto and "0777" not in texto and "a+" not in texto and "o+" not in texto
    assert re.search(r'^SUBSYSTEM=="usb\|.*GROUP="plugdev", MODE="0660", TAG\+="uaccess"$', texto, re.M)
    assert int(REALSENSE.name[:2]) < 73                                  # o uaccess só vale antes do 73-seat-late.rules
    if shutil.which("udevadm"):
        r = subprocess.run(["udevadm", "verify", str(REALSENSE)], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr


# ------------------------------------------------------------------ a skill e as notas dizem o que existe

def test_skill_cita_pacote_que_existe():
    cp = catalogo()
    conhecidos = set(re.findall(r"ros-lyrical-[a-z0-9-]+", "\n".join(v for s in cp.sections() for v in cp[s].values())))
    fontes = (RAIZ / "tools/ros-deb/fontes.ini").read_text(encoding="utf-8")
    conhecidos |= {"ros-lyrical-" + s.replace("_", "-") for s in re.findall(r"^\[([\w-]+)\]", fontes, re.M)}
    citados = set(re.findall(r"ros-lyrical-[a-z0-9-]+", SKILL))
    assert len(citados) >= 5 and citados <= conhecidos, citados - conhecidos


def test_skill_diz_a_porta_dos_lidar_que_nao_sobem_sozinhos():
    """O RPLIDAR tenta para sempre uma porta que não existe, e o LDS-01 aborta sem ela: os comandos levam a porta."""
    for lancador, argumento in (("rplidar_with_args.launch.py", "serial_port:="), ("hlds_laser.launch.py", "port:=")):
        assert re.search(rf"{re.escape(lancador)} {re.escape(argumento)}\S+", SKILL), lancador
    assert "serial_baudrate:=" in SKILL
    for ferramenta in ("hw_serial_monitor", "hw_udev_regra", "hw_firmware_gravar"):
        assert f"mcp__gros__{ferramenta}" in SKILL
