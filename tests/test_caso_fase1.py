"""lab/vbox/caso-fase1.py contra uma VM de mentira: a ordem dos passos, o que reprova e o resultado.json."""
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

VBOX = Path(__file__).resolve().parent.parent / "lab" / "vbox"
SNAPSHOTS = """ number | type   | pre-number | description
--------+--------+------------+------------------------------
      0 | single |            | current
      1 | single |            | antes de virar GROS
      4 | pre    |            | apt-get install -y sl
      5 | post   | 4          | apt-get install -y sl"""


@pytest.fixture
def caso(tmp_path, monkeypatch):
    monkeypatch.setenv("GROS_LAB", str(tmp_path / "lab"))
    monkeypatch.syspath_prepend(str(VBOX))
    sys.modules.pop("roteiro", None)
    spec = importlib.util.spec_from_file_location("caso_fase1", VBOX / "caso-fase1.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    roteiro = sys.modules["roteiro"]
    mod.feito, mod.respostas = [], {}

    def vm(*args, checar=True, tempo=None):
        mod.feito.append(" ".join(args))
        # o "esperar" do vm.py imprime o que casou; o roteiro só entra se for o "login:"
        saida = {"estado": "poweroff\n", "esperar": "login:\n"}.get(args[0], "")
        return subprocess.CompletedProcess(args, 0, saida, "")

    def sh(self, comando, tempo=120):
        mod.feito.append(comando)
        for trecho, resposta in mod.respostas.items():
            if trecho in comando:
                return resposta
        if "cat ~/fase1.log" in comando:
            return 0, "Pronto. Falta reiniciar. Quando puder: sudo reboot"
        if "gros sim" in comando:
            return 0, "gros sim: CHEGOU à meta (0.5, 1.8) em 23.4 s"
        if "for p in htop" in comando:
            return 0, "sl"
        if "--columns number,type" in comando:
            return 0, SNAPSHOTS
        return 0, ""

    monkeypatch.setattr(roteiro, "vm", vm)
    monkeypatch.setattr(mod, "vm", vm)
    monkeypatch.setattr(roteiro.Roteiro, "sh", sh)
    monkeypatch.setattr(roteiro.time, "sleep", lambda s: None)
    midia = tmp_path / "lab" / "iso" / "gros-fase1-midia.iso"
    midia.parent.mkdir(parents=True)
    midia.touch()

    def rodar(*mais):
        monkeypatch.setattr(sys, "argv", ["caso-fase1.py", "--vm", "gros-lab-kubuntu", "--saida", str(tmp_path / "saida"), *mais])
        cod = mod.main()
        return cod, json.loads((tmp_path / "saida" / "resultado.json").read_text(encoding="utf-8"))
    mod.rodar, mod.saida = rodar, tmp_path / "saida"
    yield mod
    sys.modules.pop("roteiro", None)


def test_passa_e_segue_o_contrato(caso):
    cod, res = caso.rodar()
    assert cod == 0 and res["passou"] is True and res["falha"] == ""
    assert set(res) == {"caso", "passou", "inicio", "fim", "vm", "iso", "numeros", "evidencias", "falha"}
    assert res["vm"] == "gros-lab-kubuntu" and res["iso"] == "gros-fase1-midia.iso"
    assert res["numeros"]["meta_s"] == 23.4 and "conversao_s" in res["numeros"]
    assert {"conversao.log", "relatorio.md"} <= set(res["evidencias"])

    def quando(trecho):
        return next(i for i, c in enumerate(caso.feito) if trecho in c)
    assert quando("instalar.sh --repo") < quando("sudo reboot") < quando("gros sim tb3 --level 0 --meta 0.5 1.8") \
        < quando("apt-get install -y sl") < quando("gros snapshot undo 4..5")


@pytest.mark.parametrize("trecho, resposta, falha", [
    ("findmnt", (1, "ext4"), "ponto de partida"),
    ("grep -qx 0 ~/fase1.cod", (1, ""), "a conversão falhou"),
    ("gros sim", (1, "não chegou"), "chegou à meta"),
    ("gros snapshot undo", (1, ""), "undo 4..5"),
    ("--columns number,type", (0, "0 | single | | current"), "par de snapshots"),
])
def test_reprova_e_diz_por_que(caso, trecho, resposta, falha):
    caso.respostas[trecho] = resposta
    cod, res = caso.rodar()
    assert cod == 1 and res["passou"] is False and falha in res["falha"]


def test_vm_errada_nao_e_convertida(caso):
    caso.respostas["findmnt"] = (1, "ext4")
    caso.rodar()
    assert not [c for c in caso.feito if "instalar.sh" in c or c.startswith("iso ")]


def test_criar_monta_um_kubuntu_em_btrfs_antes_de_converter(caso, monkeypatch):
    """Sem isto o portão não teria VM: a do linha-de-base.py é ext4, e o caso a recusa."""
    base = caso.linha_de_base()
    monkeypatch.setattr(caso, "linha_de_base", lambda: base)
    monkeypatch.setattr(base, "vm", caso.vm)
    monkeypatch.setattr(caso.medir, "vm", caso.vm)
    monkeypatch.setattr(base, "por_disco", lambda nome, gb: caso.feito.append(f"disco de nuvem {nome} {gb}"))
    # a linha de comando é a que roda na máquina do GitHub, mais o tamanho que o PC A pede
    opcoes = re.search(r"caso-fase1\.py --vm kubuntu (--criar .*?) --saida", (VBOX.parent / "qemu" / "fase1.sh").read_text(encoding="utf-8"))
    cod, res = caso.rodar(*opcoes[1].split(), "--ram", "4096", "--cpus", "2")
    assert cod == 0, res["falha"]
    semente = (Path(caso.saida) / "semente.iso").read_text(encoding="utf-8", errors="ignore")
    assert "growpart: {mode: 'off'}" in semente and "resize_rootfs: false" in semente

    def quando(trecho):
        return next(i for i, c in enumerate(caso.feito) if trecho in c)
    assert quando("destruir kubuntu") < quando("criar kubuntu --perfil a-normal") < quando("disco de nuvem kubuntu 64") \
        < quando("raiz-btrfs.sh >") < quando("install linux-generic kubuntu-desktop") < quando("instalar.sh --repo")
    assert "--ram 4096 --cpus 2" in caso.feito[quando("criar kubuntu")]
    copiou, instalou = quando("raiz-btrfs.sh >"), quando("install linux-generic kubuntu-desktop")
    assert any(c.startswith("ligar") for c in caso.feito[copiou:instalou]), "a raiz nova só vale depois de reiniciar"
    assert not [c for c in caso.feito if "ros2-apt-source" in c], "o Kubuntu de partida não tem ROS"


def test_sem_criar_nada_e_destruido(caso):
    assert caso.rodar()[0] == 0
    assert not [c for c in caso.feito if c.startswith(("destruir", "criar"))]


def test_a_raiz_em_btrfs_so_mexe_em_disco_de_vm():
    texto = (VBOX / "na-vm" / "raiz-btrfs.sh").read_text(encoding="utf-8")
    assert texto.index("systemd-detect-virt --quiet --vm ||") < texto.index("sgdisk ") < texto.index("mkfs.btrfs ")
