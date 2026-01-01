"""lab/vbox/caso-fase1.py contra uma VM de mentira: a ordem dos passos, o que reprova e o resultado.json."""
import importlib.util
import json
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

    def rodar():
        monkeypatch.setattr(sys, "argv", ["caso-fase1.py", "--vm", "gros-lab-kubuntu", "--saida", str(tmp_path / "saida")])
        cod = mod.main()
        return cod, json.loads((tmp_path / "saida" / "resultado.json").read_text(encoding="utf-8"))
    mod.rodar = rodar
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
    assert quando("instalar.sh lite") < quando("sudo reboot") < quando("gros sim tb3 --level 0 --meta 0.5 1.8") \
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
