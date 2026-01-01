"""Laboratório de VMs (lab/vbox): cotas, vigia, limpeza, USB, noite, histórico e relatório, com VBoxManage e RAM falsos."""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.machinery
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "lab" / "vbox"))

import forja  # noqa: E402
import guarda  # noqa: E402
import limpar  # noqa: E402
import noturno  # noqa: E402
import relatorio  # noqa: E402
import roteiro  # noqa: E402
import usb  # noqa: E402
import vm  # noqa: E402

GB = 2**30
PAUSAR = forja.pausar           # o de verdade: a fixture lab troca por um de mentira


class VBox:
    """O pouco do VBoxManage que o laboratório usa."""

    def __init__(self):
        self.vms: dict[str, dict] = {}
        self.usbhost = ""
        self.chamadas: list[tuple[str, ...]] = []

    def por(self, nome, ram, estado="running", cpus=2):
        self.vms[nome] = {"memory": ram, "cpus": cpus, "VMState": estado, "snaps": {}, "disco": "zero", "extra": {}}
        (vm.LAB / "vms" / nome).mkdir(exist_ok=True)

    def __call__(self, *a, checar=True):
        self.chamadas.append(a)
        if a[:2] == ("list", "vms"):
            return "".join(f'"{n}" {{uuid}}\n' for n in self.vms)
        if a[:2] == ("list", "usbhost"):
            return self.usbhost
        cmd, nome = a[0], a[1]
        v = self.vms.get(nome)
        if cmd == "showvminfo":
            if not v:
                return ""
            campos = {k: v[k] for k in ("memory", "cpus", "VMState")} | v["extra"]
            return "".join(f"{k}={x}\n" if isinstance(x, int) else f'{k}="{x}"\n' for k, x in campos.items())
        if cmd == "createvm":
            self.por(a[a.index("--name") + 1], 0, "poweroff")
        elif cmd == "modifyvm":
            for opcao, campo in (("--memory", "memory"), ("--cpus", "cpus")):
                if opcao in a:
                    v[campo] = int(a[a.index(opcao) + 1])
        elif cmd == "startvm":
            v["VMState"] = "running"
        elif cmd == "controlvm" and a[2] == "savestate":
            v["VMState"] = "saved"
        elif cmd == "controlvm" and a[2] in ("poweroff", "acpipowerbutton"):
            v["VMState"] = "poweroff"
        elif cmd == "discardstate":
            v["VMState"] = "poweroff"
        elif cmd == "unregistervm":
            del self.vms[nome]
        elif cmd == "clonevm":
            novo = a[a.index("--name") + 1]
            self.vms[novo] = {**v, "snaps": {}}
            (vm.LAB / "vms" / novo).mkdir(parents=True)
        elif cmd == "snapshot":
            if a[2] == "list":
                return "".join(f'SnapshotName{"-1" * i}="{s}"\n' for i, s in enumerate(v["snaps"]))
            if a[2] == "take":
                v["snaps"][a[3]] = v["disco"]
            elif a[2] == "delete":
                del v["snaps"][a[3]]
            else:
                assert v["VMState"] == "poweroff", "o VirtualBox não volta snapshot de VM ligada"
                v["disco"] = v["snaps"][a[3]]
        return ""


@pytest.fixture
def lab(tmp_path, monkeypatch):
    """GROS_LAB de mentira, com a forja congelável e 16 GB livres."""
    for d in ("vms", "iso", "relatorios", "chaves"):
        (tmp_path / d).mkdir()
    fv = VBox()
    monkeypatch.setattr(vm, "LAB", tmp_path)
    monkeypatch.setattr(vm, "vb", fv)
    monkeypatch.setattr(vm, "ram_livre_mb", lambda: 16384)
    monkeypatch.setattr(vm.os, "cpu_count", lambda: 12)
    monkeypatch.setattr(vm.time, "sleep", lambda s: None)
    monkeypatch.setattr(vm.shutil, "disk_usage", lambda p: NS(free=200 * GB))
    monkeypatch.setattr(vm.subprocess, "Popen", lambda *a, **k: None)       # a escuta da serial
    monkeypatch.setattr(usb, "LIBERADO", tmp_path / "usb-liberado.json")
    monkeypatch.setattr(noturno, "HISTORICO", tmp_path / "historico.jsonl")
    monkeypatch.setattr(forja, "JANELA", tmp_path / "janela-vm")
    monkeypatch.setattr(forja, "estado", lambda: fv.vms.get(vm.FORJA, {}).get("VMState", "inexistente"))

    def pausar(motivo, espera_min=15):
        forja.JANELA.write_text(motivo, encoding="utf-8")
        if forja.estado() == "running":
            fv.vms[vm.FORJA]["VMState"] = "saved"

    def retomar():
        fv.vms[vm.FORJA]["VMState"] = "running"
        forja.JANELA.unlink(missing_ok=True)
    monkeypatch.setattr(forja, "pausar", pausar)
    monkeypatch.setattr(forja, "retomar", retomar)
    monkeypatch.delenv("GROS_LAB_NOITE", raising=False)
    monkeypatch.delenv("CLAUDECODE", raising=False)
    return NS(pasta=tmp_path, vb=fv)


def criar(nome, perfil="a-fraco", **k):
    vm.criar(NS(**{"nome": nome, "perfil": perfil, "iso": None, "firmware": None, "secureboot": False, "ram": None,
                   "cpus": None, "disco": None, "noite": False, **k}))


# ------------------------------------------------------------------ vm.py: cota

def test_vm_acima_do_teto_de_ram_e_recusada_com_a_conta(lab):
    lab.vb.por(vm.FORJA, 4096, cpus=2)
    with pytest.raises(SystemExit, match=r"gros-forja 4096 \+ gros-lab-x 6144 = 10240 MB.*teto é 8192.*--noite"):
        criar("x", "a-normal")
    assert "gros-lab-x" not in lab.vb.vms
    criar("x", "a-normal", noite=True)                  # 10 GB, o teto da madrugada
    with pytest.raises(SystemExit, match="acima da cota de RAM"):
        vm.ligar(NS(nome="x"))                          # criada de noite não quer dizer que liga de dia
    vm.ligar(NS(nome="x", noite=True))
    assert vm.estado("x") == "running"
    assert ("controlvm", "gros-lab-x", "vm-process-priority", "low") in lab.vb.chamadas


def test_b_simulado_inteira_so_com_a_forja_congelada(lab):
    lab.vb.por(vm.FORJA, 4096, cpus=4)
    with pytest.raises(SystemExit, match="congele a forja"):
        criar("b", "b-simulado", noite=True)
    lab.vb.vms[vm.FORJA]["VMState"] = "saved"
    criar("b", "b-simulado", noite=True)
    assert lab.vb.vms["gros-lab-b"]["memory"] == 8192


def test_vm_do_gustavo_nao_entra_na_conta_e_a_soma_de_vcpus_tem_teto(lab):
    lab.vb.por("Ubuntu", 8192, cpus=8)
    lab.vb.por(vm.FORJA, 2048, cpus=4)
    criar("x")                                          # 4 + 2 = 6 de 12 threads
    with pytest.raises(SystemExit, match="8 vCPUs.*6 threads"):
        criar("y", cpus=4)


def test_ligar_exige_a_ram_da_vm_e_a_sobra_do_windows(lab, monkeypatch):
    criar("x")
    monkeypatch.setattr(vm, "ram_livre_mb", lambda: 5000)
    with pytest.raises(SystemExit, match="5000 MB livres.*4096.*1024"):
        vm.ligar(NS(nome="x"))
    monkeypatch.setattr(vm, "ram_livre_mb", lambda: 5120)
    vm.ligar(NS(nome="x"))


def test_disco_do_laboratorio_acima_da_cota_recusa_vm_nova(lab, monkeypatch):
    monkeypatch.setattr(vm, "uso_do_lab", lambda: {"vms/gros-forja": 130 * GB, "iso": 11 * GB})
    with pytest.raises(SystemExit, match=r"141 GB \(vms/gros-forja 130, iso 11\).*150 GB.*limpar"):
        criar("x")
    monkeypatch.setattr(vm, "uso_do_lab", lambda: {"vms/gros-forja": 130 * GB})
    criar("x")


def test_perfis_cabem_no_instalador_e_a_forja_le_o_tamanho_dela():
    gancho = (RAIZ / "iso/ganchos/vivo-40-instalador.sh").read_text(encoding="utf-8")       # é ele que põe o mínimo na ISO
    exige = max(int(n) for n in re.findall(r"\b_min=(\d+)", gancho))
    assert exige >= 40 and all(int(vm.perfil(p)["disco_gb"]) > exige for p in ("a-normal", "a-fraco", "b-simulado"))
    if not {"GROS_FORJA_RAM", "GROS_FORJA_CPUS"} & set(os.environ):
        assert (forja.RAM_MB, forja.CPUS) == (int(vm.conf()["forja"]["ram_gb"]) * 1024, int(vm.conf()["forja"]["vcpus"]))


def test_ao_lado_da_forja_do_lab_conf_so_cabe_a_a_fraco(lab):
    tamanho = vm.conf()["forja"]
    lab.vb.por(vm.FORJA, int(tamanho["ram_gb"]) * 1024, cpus=int(tamanho["vcpus"]))
    criar("x")
    with pytest.raises(SystemExit, match="acima da cota.*forja"):
        criar("y", "a-normal")
    lab.vb.vms[vm.FORJA]["VMState"] = "saved"
    criar("y", "a-normal")


def test_ram_livre_de_verdade():
    livre = vm.ram_livre_mb()
    assert livre is not None and 0 < livre < 4 * 1024 * 1024


@pytest.mark.parametrize("nome", ["gros-lab-x/../gros-forja", r"gros-lab-x\..\gros-forja", "../gros-forja", "x:y"])
def test_nome_de_vm_nao_sai_da_pasta_dela(lab, nome):
    lab.vb.por(vm.FORJA, 3072, "poweroff")
    vm.pasta("x").mkdir()
    for f in (lambda: vm.destruir(NS(nome=nome)), lambda: criar(nome), lambda: vm.snapshot(NS(nome=nome, acao="listar", rotulo=None))):
        with pytest.raises(SystemExit, match="nome de VM inválido"):
            f()
    assert vm.LAB.joinpath("vms", vm.FORJA).exists()


# ------------------------------------------------------------------ vm.py: pausar, clonar, snapshot

def test_pausar_e_retomar(lab):
    criar("x")
    with pytest.raises(SystemExit, match="não está ligada"):
        vm.pausar(NS(nome="x"))
    vm.ligar(NS(nome="x"))
    vm.pausar(NS(nome="x"))
    assert vm.estado("x") == "saved" and not vm.ligadas()
    vm.retomar(NS(nome="x"))
    assert vm.estado("x") == "running"


def test_snapshot_volta_o_que_mudou_e_zera_a_serial(lab):
    criar("x")
    vm.snapshot(NS(nome="x", acao="tirar", rotulo="limpo"))
    with pytest.raises(SystemExit, match="já tem"):
        vm.snapshot(NS(nome="x", acao="tirar", rotulo="limpo"))
    vm.ligar(NS(nome="x"))
    lab.vb.vms["gros-lab-x"]["disco"] = "mexido"
    log = vm.pasta("x") / "serial.log"
    log.write_text("gros login: ")
    vm.snapshot(NS(nome="x", acao="voltar", rotulo="limpo"))
    assert lab.vb.vms["gros-lab-x"]["disco"] == "zero" and vm.estado("x") == "poweroff"
    assert log.read_bytes() == b"" and log.with_name("serial-anterior.log").read_text() == "gros login: "
    with pytest.raises(SystemExit, match="não tem o snapshot 'outro'"):
        vm.snapshot(NS(nome="x", acao="voltar", rotulo="outro"))


def test_clone_ganha_porta_serial_propria_e_exige_origem_desligada(lab):
    criar("x")
    vm.clonar(NS(nome="x", novo="y"))
    assert vm.porta_serial("y") not in (0, vm.porta_serial("x"))
    assert ("modifyvm", "gros-lab-y", "--uart-mode1", "tcpserver", str(vm.porta_serial("y"))) in lab.vb.chamadas
    vm.ligar(NS(nome="x"))
    with pytest.raises(SystemExit, match="desligada para clonar"):
        vm.clonar(NS(nome="x", novo="z"))


def test_destruir_vm_pausada(lab):
    criar("x")
    vm.ligar(NS(nome="x"))
    vm.pausar(NS(nome="x"))
    vm.destruir(NS(nome="x"))
    assert "gros-lab-x" not in lab.vb.vms and not vm.pasta("x").exists()


# ------------------------------------------------------------------ guarda

@pytest.fixture
def vigia(lab):
    leitura = NS(livre=8000, temp=None)
    g = guarda.Guarda(lambda: leitura.livre, lambda: leitura.temp)

    def ler(livre, vezes=1, temp=None):
        leitura.livre, leitura.temp, g.temp_em = livre, temp, 0
        for _ in range(vezes):
            g.passo()
        return {n: v["VMState"] for n, v in lab.vb.vms.items()}
    return NS(ler=ler, g=g)


def test_com_2_5_gb_pausa_as_vms_de_teste_e_por_ultimo_a_forja(lab, vigia):
    lab.vb.por("Ubuntu", 4096)
    lab.vb.por(vm.FORJA, 4096)
    lab.vb.por("gros-lab-p", 1024)
    lab.vb.por("gros-lab-g", 2048)
    assert vigia.ler(2560)["gros-lab-g"] == "running"           # uma leitura ruim só não pausa
    assert vigia.ler(2560) == {"Ubuntu": "running", vm.FORJA: "running", "gros-lab-p": "running", "gros-lab-g": "saved"}
    assert vigia.ler(2560, 2)["gros-lab-p"] == "saved"
    assert vigia.ler(2560, 2)[vm.FORJA] == "saved"
    assert forja.JANELA.read_text(encoding="utf-8").startswith("guarda: ")
    assert vigia.ler(2560, 4)["Ubuntu"] == "running"            # a do Gustavo nunca
    assert "pausou gros-forja: 2560 MB livres" in (lab.pasta / "guarda.log").read_text(encoding="utf-8")


def test_com_5_gb_retoma_a_que_cabe_e_nao_a_que_voltaria_a_apertar(lab, vigia):
    lab.vb.por("gros-lab-g", 4096)
    lab.vb.por("gros-lab-p", 2048)
    vigia.ler(2560, 4)
    assert vigia.ler(4000) == {"gros-lab-g": "saved", "gros-lab-p": "saved"}        # acima do limite, mas sem folga
    assert vigia.ler(5120) == {"gros-lab-g": "saved", "gros-lab-p": "running"}
    assert vigia.ler(7168)["gros-lab-g"] == "running"
    assert vigia.g.pausadas == []


def test_vigia_so_retoma_o_que_ele_pausou_mesmo_depois_de_reiniciado(lab, vigia):
    lab.vb.por("gros-lab-x", 1024)
    lab.vb.por("gros-lab-minha", 1024, "saved")
    vigia.ler(2560, 2)
    outro = guarda.Guarda(lambda: 16000, lambda: None)
    outro.passo()
    outro.passo()
    assert (vm.estado("x"), vm.estado("minha")) == ("running", "saved")


def test_vigia_nao_mexe_na_janela_de_outra_pessoa(lab, vigia):
    lab.vb.por(vm.FORJA, 4096)
    vigia.ler(2560, 2)
    forja.JANELA.write_text("teste da sessão principal", encoding="utf-8")
    assert vigia.ler(16000)[vm.FORJA] == "saved" and forja.JANELA.exists()
    lab.vb.vms[vm.FORJA]["VMState"] = "running"                 # janela aberta, ainda esperando os testes acabarem
    assert vigia.ler(2560, 2)[vm.FORJA] == "running"


@pytest.mark.parametrize("erro", [SystemExit("VBoxManage controlvm gros-forja savestate"), KeyboardInterrupt()])
def test_forja_que_nao_congela_nao_deixa_a_janela_aberta(lab, monkeypatch, erro):
    lab.vb.por(vm.FORJA, 3072)
    monkeypatch.setattr(forja.subprocess, "run", lambda *a, **k: None)          # o ssh que espera as vagas

    def falhar(*a, **k):
        assert forja.JANELA.exists()                            # aberta enquanto tenta
        raise erro
    monkeypatch.setattr(forja, "vb", falhar)
    with pytest.raises(type(erro)):
        PAUSAR("teste")
    assert not forja.JANELA.exists()
    forja.JANELA.write_text("instalação da sessão principal", encoding="utf-8")
    with pytest.raises(type(erro)):
        PAUSAR("teste")
    assert forja.JANELA.read_text(encoding="utf-8") == "instalação da sessão principal"


@pytest.mark.parametrize("estado", ["saving", "saved"])
def test_congelamento_interrompido_mantem_a_janela_e_o_ligar_espera(lab, monkeypatch, estado):
    lab.vb.por(vm.FORJA, 3072)
    monkeypatch.setattr(forja.subprocess, "run", lambda *a, **k: NS(stdout="PRONTA"))

    def ctrl_c(*a, **k):
        lab.vb.vms[vm.FORJA]["VMState"] = estado
        raise KeyboardInterrupt
    monkeypatch.setattr(forja, "vb", ctrl_c)
    with pytest.raises(KeyboardInterrupt):
        PAUSAR("teste")
    assert forja.JANELA.read_text(encoding="utf-8") == "teste"      # está congelada: quem chega tem de esperar

    def ligar_vm(*a, **k):
        assert forja.estado() == "saved", "o VirtualBox não liga VM que ainda está guardando"
        return lab.vb(*a, **k)
    monkeypatch.setattr(forja, "vb", ligar_vm)
    monkeypatch.setattr(forja.time, "sleep", lambda s: lab.vb.vms[vm.FORJA].update(VMState="saved"))
    forja.ligar()
    assert forja.estado() == "running"


def test_vigia_tenta_de_novo_quando_a_forja_nao_congela(lab, vigia, monkeypatch):
    lab.vb.por(vm.FORJA, 3072)
    monkeypatch.setattr(forja, "pausar", PAUSAR)
    monkeypatch.setattr(forja.subprocess, "run", lambda *a, **k: None)
    respostas = [SystemExit("VBoxManage: ocupada"), None]

    def vb(*a, **k):
        if (r := respostas.pop(0)):
            raise r
        return lab.vb(*a)
    monkeypatch.setattr(forja, "vb", vb)
    assert vigia.ler(2560, 2)[vm.FORJA] == "running" and not forja.JANELA.exists() and vigia.g.pausadas == []
    assert vigia.ler(2560, 2)[vm.FORJA] == "saved" and forja.JANELA.exists() and vigia.g.pausadas == [vm.FORJA]


def test_vigia_nao_pausa_vm_de_outro_laboratorio(lab, vigia):
    lab.vb.por("gros-lab-alheia", 3072)
    (lab.pasta / "vms/gros-lab-alheia").rmdir()                 # registrada no VirtualBox, com a pasta em outro GROS_LAB
    lab.vb.por("gros-lab-x", 64)
    assert vigia.ler(2560, 4) == {"gros-lab-alheia": "running", "gros-lab-x": "saved"}
    assert "não há VM do laboratório para pausar" in (lab.pasta / "guarda.log").read_text(encoding="utf-8")


def test_calor_pausa_e_so_volta_quando_esfria(lab, vigia):
    lab.vb.por("gros-lab-x", 1024)
    assert vigia.ler(9000, 2, temp=92)["gros-lab-x"] == "saved"
    assert vigia.ler(9000, 1, temp=85)["gros-lab-x"] == "saved"
    assert vigia.ler(9000, 1, temp=70)["gros-lab-x"] == "running"


# ------------------------------------------------------------------ limpar

def iso(lab, nome, idade, conteudo=b"x"):
    p = lab.pasta / "iso" / nome
    p.write_bytes(conteudo)
    os.utime(p, (time.time() - idade * 86400,) * 2)
    return p


@pytest.fixture
def cheio(lab, monkeypatch):
    """Cota apertada e arquivos pequenos: cada byte vale 1 GB na conta."""
    real = vm.uso_do_lab
    monkeypatch.setattr(vm, "limites", lambda: {"disco_max_gb": 10 / GB, "disco_folga_gb": 0})
    lab.uso = lambda: sum(real().values())
    return lab


def test_limpar_guarda_duas_isos_por_edicao_a_citada_e_a_que_esta_numa_vm(cheio):
    velhas = [iso(cheio, f"gros-lite-{i}.iso", i, b"x" * 100) for i in range(1, 7)]
    full = iso(cheio, "gros-full-1.iso", 30, b"x" * 100)
    alheia = iso(cheio, "ubuntu.iso", 99, b"x" * 100)
    (cheio.pasta / "relatorios" / "portao-1.md").write_text("gros-lite-3.iso\n- [x] Li e aprovo", encoding="utf-8")
    (cheio.pasta / "relatorios" / "portao-2.md").write_text("gros-lite-5.iso\n- [ ] Li", encoding="utf-8")
    cheio.vb.por("gros-lab-x", 1, "poweroff")
    cheio.vb.vms["gros-lab-x"]["extra"] = {"SATA-1-0": str(velhas[5])}
    Path(f"{velhas[3]}.json").write_text("{}")
    assert limpar.limpar(True) == 1                             # não coube, e diz
    assert [p.name for p in [*velhas, full, alheia] if not p.exists()] == ["gros-lite-4.iso"]
    assert not Path(f"{velhas[3]}.json").exists()


def test_limpar_apaga_orfa_poupa_o_resto_e_para_quando_cabe(cheio):
    cheio.vb.por("gros-lab-viva", 1, "poweroff")
    for nome in (vm.FORJA, "gros-lab-orfa", "gros-lab-viva"):
        (cheio.pasta / "vms" / nome / "telas").mkdir(parents=True)
    (cheio.pasta / "vms/gros-lab-orfa/d.vdi").write_bytes(b"x" * 50)
    (cheio.pasta / "vms/gros-forja/d.vdi").write_bytes(b"x")
    (cheio.pasta / "vms/gros-lab-viva/d.vdi").write_bytes(b"x")
    foto = cheio.pasta / "vms/gros-lab-viva/telas/t.png"
    foto.write_bytes(b"x")
    (cheio.pasta / "chaves/k").write_bytes(b"x")
    (cheio.pasta / "relatorios/r.png").write_bytes(b"x")
    assert limpar.limpar(True) == 0
    assert not (cheio.pasta / "vms/gros-lab-orfa").exists()
    assert foto.exists() and cheio.uso() == 5                   # coube depois da órfã: a captura fica
    assert limpar.limpar(False, lambda _: pytest.fail("não havia o que perguntar")) == 0


def test_limpar_pede_confirmacao(cheio):
    (cheio.pasta / "vms/gros-lab-orfa").mkdir()
    (cheio.pasta / "vms/gros-lab-orfa/d.vdi").write_bytes(b"x" * 50)
    assert limpar.limpar(False, lambda _: "sim") == 1
    assert (cheio.pasta / "vms/gros-lab-orfa").exists()
    assert limpar.limpar(False, lambda _: "apagar") == 0
    assert not (cheio.pasta / "vms/gros-lab-orfa").exists()


def test_limpar_recusa_caminho_fora_do_laboratorio(lab, tmp_path_factory):
    fora = tmp_path_factory.mktemp("fora") / "gros-lite-1.iso"
    fora.write_bytes(b"x")
    alvos = [fora, lab.pasta / "iso" / ".." / "chaves", lab.pasta / "relatorios", lab.pasta / "vms", lab.pasta]
    (lab.pasta / "vms" / vm.FORJA).mkdir()
    alvos.append(lab.pasta / "vms" / vm.FORJA)
    if os.name != "nt":                                         # no Windows criar link pede privilégio
        link = lab.pasta / "vms" / "gros-lab-link"
        link.symlink_to(fora.parent, target_is_directory=True)
        alvos.append(link)
    for p in alvos:
        with pytest.raises(SystemExit, match="recusado"):
            limpar.apagar(p)
        assert p.exists()


# ------------------------------------------------------------------ usb

USBHOST = """Host USB Devices:

UUID:               aaaa-1
VendorId:           0x10c4 (10C4)
ProductId:          0xea60 (EA60)
Manufacturer:       Silicon Labs
Product:            CP2102 USB to UART Bridge Controller
Current State:      Available

UUID:               bbbb-2
VendorId:           0x0781 (0781)
ProductId:          0x5567 (5567)
Manufacturer:       SanDisk
Product:            Cruzer Blade
Current State:      Busy
"""
PNP = {
    "10c4:ea60": [{"PNPClass": "Ports", "Service": "silabser", "Compat": r"USB\Class_FF&SubClass_00&Prot_00 USB\Class_FF"}],
    "0781:5567": [{"PNPClass": "USB", "Service": "USBSTOR", "Compat": r"USB\Class_08&SubClass_06&Prot_50 USB\Class_08"}],
}


@pytest.fixture
def porta_usb(lab, monkeypatch):
    lab.vb.usbhost = USBHOST
    monkeypatch.setattr(usb, "pnp", lambda p: PNP.get(p, []))
    monkeypatch.setattr(usb.sys, "stdin", NS(isatty=lambda: True))
    lab.vb.por("gros-lab-x", 1024)
    return lab


def liberar(p, digitado=None, minutos=60):
    usb.liberar(NS(par=p, minutos=minutos), lambda _: digitado or p)


def test_usb_sem_liberacao_nao_entra(porta_usb):
    with pytest.raises(SystemExit, match="não está liberado"):
        usb.anexar(NS(vm="x", par="10c4:ea60"))
    liberar("10c4:ea60")
    usb.anexar(NS(vm="x", par="10C4:EA60"))
    assert ("controlvm", "gros-lab-x", "usbattach", "aaaa-1") in porta_usb.vb.chamadas
    usb.recolher(None)
    assert ("controlvm", "gros-lab-x", "usbdetach", "aaaa-1") in porta_usb.vb.chamadas
    with pytest.raises(SystemExit, match="não está liberado"):
        usb.anexar(NS(vm="x", par="10c4:ea60"))


def test_liberacao_vence_e_o_dispositivo_volta(porta_usb, monkeypatch):
    liberar("10c4:ea60", minutos=30)
    usb.anexar(NS(vm="x", par="10c4:ea60"))
    agora = time.time()
    monkeypatch.setattr(usb.time, "time", lambda: agora + 31 * 60)
    assert usb.liberacao() == {}
    usb._vencer(None)
    assert ("controlvm", "gros-lab-x", "usbdetach", "aaaa-1") in porta_usb.vb.chamadas and not usb.LIBERADO.exists()


def test_pendrive_e_recusado_mesmo_com_liberacao_forjada(porta_usb):
    with pytest.raises(SystemExit, match="armazenamento"):
        liberar("0781:5567")
    usb.LIBERADO.write_text(json.dumps({"par": "0781:5567", "ate": time.time() + 999}))
    with pytest.raises(SystemExit, match="armazenamento"):
        usb.anexar(NS(vm="x", par="0781:5567"))
    assert not [c for c in porta_usb.vb.chamadas if "usbattach" in c]


@pytest.mark.parametrize("compat, motivo", [
    (r"USB\DevClass_00&SubClass_00 USB\Class_03&SubClass_01&Prot_01", "teclado, mouse"),
    (r"USB\Class_02&SubClass_02 USB\Class_0A USB\COMPAT_VID_2341&Class_03&SubClass_01&Prot_02 USB\Class_03", "teclado, mouse"),
    (r"USB\Class_08&SubClass_06&Prot_62", "armazenamento"),
    (r"USB\Class_06&SubClass_01&Prot_01", "celular"),
    (r"USB\DevClass_EF&SubClass_02&Prot_01", "não consegui identificar"),
    ("", "não consegui identificar"),
])
def test_classes_recusadas(compat, motivo):
    assert motivo in usb.recusa("1111:2222", [{"PNPClass": "USB", "Service": "usbccgp", "Compat": compat}])


def test_quem_libera_e_uma_pessoa_no_terminal(porta_usb, monkeypatch):
    with pytest.raises(SystemExit, match="nada foi liberado"):
        liberar("10c4:ea60", digitado="sim")
    monkeypatch.setenv("CLAUDECODE", "1")
    with pytest.raises(SystemExit, match="quem libera é o Gustavo"):
        liberar("10c4:ea60")
    monkeypatch.delenv("CLAUDECODE")
    monkeypatch.setattr(usb.sys, "stdin", NS(isatty=lambda: False))
    with pytest.raises(SystemExit, match="quem libera é o Gustavo"):
        liberar("10c4:ea60")
    assert not usb.LIBERADO.exists()


# ------------------------------------------------------------------ histórico

def noite_verde(dia, sha="a", **troca):
    return [{"noite": f"2026-12-{dia:02d}", "rodada": f"202612{dia:02d}-0200", "sha256": sha, "caso": c, "portao": True,
             "estado": troca.get(c, "verde")} for c in ("instalacao", "navegacao")]


MANHA_23 = dt.datetime(2026, 12, 23, 13, 0)


@pytest.mark.parametrize("historico, noites", [
    (noite_verde(20) + noite_verde(21) + noite_verde(22), 3),
    (noite_verde(20) + noite_verde(21, navegacao="vermelho") + noite_verde(22), 1),
    (noite_verde(20) + noite_verde(21) + noite_verde(22, instalacao="vermelho"), 0),
    (noite_verde(19) + noite_verde(20) + noite_verde(22), 1),                       # a 21 não rodou
    (noite_verde(20) + noite_verde(21) + noite_verde(22, sha="b"), 0),              # outra ISO
    (noite_verde(19) + noite_verde(20) + noite_verde(21), 0),                       # a 22 foi pulada
    (noite_verde(20) + noite_verde(21) + noite_verde(22, navegacao="não existe"), 0),
    (noite_verde(20) + noite_verde(21) + noite_verde(22)[:1], 0),                   # parou no meio
    (noite_verde(20) + noite_verde(21) + noite_verde(22) + noite_verde(22, navegacao="vermelho"), 0),
])
def test_noites_verdes_seguidas(historico, noites):
    assert noturno.noites_verdes(historico, "a", MANHA_23) == noites


@pytest.mark.parametrize("de_hoje, noites", [
    ([], 3),                                                                        # ainda não rodou
    ([{"sha256": "a"}], 0),
    ([{}], 0),                                                                      # pulada antes de saber a ISO
    ([{"sha256": "b"}], 0),                                                         # a noite foi de outra ISO
])
def test_noite_pulada_zera_ja_na_manha_seguinte(de_hoje, noites):
    pulada = [{"noite": "2026-12-22", "rodada": "20261222-0200", "caso": "noite", "portao": False, "estado": "pulado", **x} for x in de_hoje]
    historico = noite_verde(19) + noite_verde(20) + noite_verde(21) + pulada
    assert noturno.noites_verdes(historico, "a", dt.datetime(2026, 12, 23, 9)) == noites


def test_rodada_que_passa_depois_da_pulada_vale_a_noite():
    pulada = {"noite": "2026-12-22", "rodada": "20261222-0200", "sha256": "a", "caso": "noite", "portao": False, "estado": "pulado"}
    historico = noite_verde(20) + noite_verde(21) + [pulada]
    assert noturno.noites_verdes(historico + noite_verde(22), "a", dt.datetime(2026, 12, 23, 9)) == 3
    assert noturno.noites_verdes(historico + noite_verde(22, navegacao="vermelho"), "a", dt.datetime(2026, 12, 23, 9)) == 0


def test_antes_e_depois_da_meia_noite_e_a_mesma_noite():
    assert noturno.noite_de(dt.datetime(2026, 12, 21, 23, 30)) == noturno.noite_de(dt.datetime(2026, 12, 22, 5)) == dt.date(2026, 12, 21)


# ------------------------------------------------------------------ noite

BOM = """import json, sys; from pathlib import Path
s = Path(sys.argv[sys.argv.index("--saida") + 1]); (s / "tela.png").write_bytes(b"png")
(s / "resultado.json").write_text(json.dumps({"caso": "c", "passou": True, "numeros": {"ram_mb": 900}, "evidencias": ["tela.png"]}))
"""
ROTEIRO = """import sys; from pathlib import Path
d = Path(__file__).parent / "rel"; d.mkdir(exist_ok=True); (d / "01-fim.png").write_bytes(b"png")
ruim = "ruim" in sys.argv
(d / "relatorio.md").write_text("| disco | sim | " + ("FALHA" if ruim else "ok") + " |\\n\\n**Resultado: " + ("FALHOU" if ruim else "PASSOU") + "** em 12 s", encoding="utf-8")
print("PASSOU · relatório:", d / "relatorio.md"); sys.exit(ruim)
"""


@pytest.fixture
def pronta(lab, tmp_path_factory, monkeypatch):
    """Uma noite com ISO, forja ligada e scripts de caso de mentira."""
    aqui = tmp_path_factory.mktemp("vbox")
    monkeypatch.setattr(noturno, "AQUI", aqui)
    monkeypatch.setattr(vm.subprocess, "Popen", _Popen)
    monkeypatch.setattr(noturno, "manter_acordado", lambda x: None)
    monkeypatch.setattr(noturno, "desligar_limpo", lambda n: lab.vb.vms[vm.nome_vm(n)].update(VMState="poweroff"))
    lab.vb.por(vm.FORJA, 4096)
    lab.vb.por("gros-lab-noite", 4096)
    iso(lab, "gros-lite-velha.iso", 2)
    nova = iso(lab, "gros-lite-nova.iso", 1, b"nova")
    lab.script = lambda nome, texto: (aqui / nome).write_text(texto, encoding="utf-8")
    lab.script("guarda.py", "")
    lab.script("instalar-iso.py", ROTEIRO)
    lab.ini = aqui / "noite.ini"

    def rodar(ini):
        lab.ini.write_text("[noite]\nedicao=lite\nram_gb=4\n" + ini, encoding="utf-8")
        codigo = noturno.noite(NS(ini=str(lab.ini), limpar=False, iso=None))
        return codigo, [x for x in noturno.ler_historico() if x["estado"] != "começou"]
    lab.rodar, lab.nova = rodar, nova
    return lab


_Popen = subprocess.Popen
INSTALA = "[caso.instalacao]\ncomando=instalar-iso.py {iso} --nome {vm}\nformato=roteiro\nbase=sim\n"
NAVEGA = "[caso.navegacao]\ncomando=nav.py --vm {vm} --saida {saida}\n"


def test_noite_verde_de_ponta_a_ponta(pronta):
    pronta.script("nav.py", BOM)
    codigo, h = pronta.rodar(INSTALA + NAVEGA)
    assert codigo == 0, h
    assert [(x["caso"], x["estado"], x["portao"], x["iso"]) for x in h] == [
        ("instalacao", "verde", True, "gros-lite-nova.iso"), ("navegacao", "verde", True, "gros-lite-nova.iso")]
    assert h[0]["sha256"] == __import__("hashlib").sha256(b"nova").hexdigest() and h[0]["instalou_em"] == "uefi"
    assert json.loads((Path(h[0]["saida"]) / "resultado.json").read_text(encoding="utf-8"))["numeros"] == {"duracao_s": 12}
    assert ("snapshot", "gros-lab-noite", "restore", "noite-base") in pronta.vb.chamadas
    assert pronta.vb.vms.keys() == {vm.FORJA}                                       # verde não deixa VM ocupando disco
    assert forja.estado() == "running" and not forja.JANELA.exists()
    assert noturno.noites_verdes(h, h[0]["sha256"], dt.datetime.now()) == 1


def test_caso_que_nao_existe_ou_falha_nunca_e_verde_e_a_noite_segue(pronta):
    pronta.script("sem.py", "print('nada')")
    pronta.script("mentira.py", BOM + "sys.exit(3)")
    pronta.script("lento.py", "import time; time.sleep(60)")
    pronta.script("nav.py", BOM)
    casos = "".join(f"[caso.{n}]\ncomando={n}.py --saida {{saida}}\ntempo_min={t}\n" for n, t in
                    (("faltando", 5), ("sem", 5), ("mentira", 5), ("lento", 0.01)))
    codigo, h = pronta.rodar(INSTALA + casos + NAVEGA)
    falhas = {x["caso"]: (x["estado"], x["falha"]) for x in h}
    assert codigo == 1
    assert falhas["faltando"] == ("não existe", "lab/vbox/faltando.py ainda não foi escrito")
    assert falhas["sem"][0] == "vermelho" and "resultado.json" in falhas["sem"][1]
    assert falhas["mentira"] == ("vermelho", "saiu com código 3")
    assert falhas["lento"][0] == "vermelho" and "encerrado" in falhas["lento"][1]
    assert falhas["navegacao"][0] == "verde"
    assert vm.estado("noite") == "poweroff"                                         # a que falhou fica, desligada


def test_caso_por_escrever_nao_deixa_vm_ocupando_disco(pronta):
    assert pronta.rodar(INSTALA + NAVEGA)[0] == 1
    assert "gros-lab-noite" not in pronta.vb.vms


def test_instalacao_vermelha_pula_o_resto(pronta):
    pronta.script("nav.py", BOM)
    codigo, h = pronta.rodar(INSTALA.replace("{vm}", "{vm} ruim") + NAVEGA)
    assert codigo == 1 and [(x["estado"], x["falha"]) for x in h] == [
        ("vermelho", "disco"), ("pulado", "a instalação não deixou uma VM para testar")]
    assert noturno.noites_verdes(h, h[0]["sha256"], dt.datetime.now()) == 0


def test_o_vigia_aparece_no_motivo_da_falha(pronta):
    pronta.script("nav.py", "")
    linha = f"{dt.datetime.now() + dt.timedelta(minutes=1):%Y-%m-%d %H:%M:%S} pausou gros-lab-noite: 2000 MB livres"
    (pronta.pasta / "guarda.log").write_text(linha, encoding="utf-8")
    assert "pausou gros-lab-noite" in pronta.rodar(INSTALA + NAVEGA)[1][1]["falha"]


def test_noite_pulada_registra_o_motivo_e_devolve_a_forja(pronta, monkeypatch):
    monkeypatch.setattr(vm, "ram_livre_mb", lambda: 2000)
    codigo, h = pronta.rodar(INSTALA)
    assert codigo == 2 and h[0]["estado"] == "pulado" and "faltou RAM" in h[0]["falha"]
    assert forja.estado() == "running" and not forja.JANELA.exists()
    forja.JANELA.write_text("teste da sessão principal", encoding="utf-8")
    monkeypatch.setattr(vm, "ram_livre_mb", lambda: 16384)
    assert pronta.rodar(INSTALA)[0] == 2
    assert forja.JANELA.read_text(encoding="utf-8") == "teste da sessão principal"


def test_janela_que_sobrou_de_noite_morta_e_fechada_na_seguinte(pronta):
    forja.pausar("noite: rodada noturna")
    pronta.script("nav.py", BOM)
    assert pronta.rodar(INSTALA + NAVEGA)[0] == 0
    assert forja.estado() == "running" and not forja.JANELA.exists()


def test_congelamento_que_falha_no_meio_devolve_a_forja(pronta, monkeypatch):
    def pausar(motivo, espera_min=15):
        forja.JANELA.write_text(motivo, encoding="utf-8")
        pronta.vb.vms[vm.FORJA]["VMState"] = "saved"
        raise SystemExit("VBoxManage controlvm gros-forja savestate")
    monkeypatch.setattr(forja, "pausar", pausar)
    codigo, h = pronta.rodar(INSTALA)
    assert codigo == 2 and h[0]["estado"] == "pulado" and "savestate" in h[0]["falha"]
    assert forja.estado() == "running" and not forja.JANELA.exists()


def test_noite_cortada_no_meio_zera_a_conta(pronta, monkeypatch, capsys):
    def cortar(*a):
        raise KeyboardInterrupt
    monkeypatch.setattr(noturno, "rodar_casos", cortar)
    with pytest.raises(KeyboardInterrupt):
        pronta.rodar(INSTALA)
    h, agora = noturno.ler_historico(), dt.datetime.now()
    assert [(x["caso"], x["estado"]) for x in h] == [("noite", "começou")]
    sha = noturno.dados_da_iso(pronta.nova)["sha256"]
    ontem = (noturno.noite_de(agora) - dt.timedelta(days=1)).isoformat()
    verdes = [{"noite": ontem, "rodada": "1", "sha256": sha, "caso": c, "portao": True, "estado": "verde"} for c in noturno.MINIMO]
    assert noturno.noites_verdes(verdes, sha, agora) == 1 and noturno.noites_verdes(verdes + h, sha, agora) == 0
    assert noturno.estado(NS(iso=None, ini=str(pronta.ini))) == 0 and "começou" in capsys.readouterr().out


def test_linha_cortada_do_historico_nao_leva_a_seguinte(lab):
    noturno.HISTORICO.write_text('{"noite": "2026-12-20", "rod', encoding="utf-8")
    noturno.registrar({"rodada": "2"})
    noturno.registrar({"rodada": "3"})
    assert [x["rodada"] for x in noturno.ler_historico()] == ["2", "3"]
    assert "\n\n" not in noturno.HISTORICO.read_text(encoding="utf-8")


def test_iso_que_nao_existe_e_dita_pelo_nome(pronta):
    pronta.rodar(INSTALA)
    assert noturno.noite(NS(ini=str(pronta.ini), limpar=False, iso="sumiu.iso")) == 2
    assert re.search(r"não achei .*sumiu\.iso", noturno.ler_historico()[-1]["falha"])
    for chamada in (lambda: noturno.testar_iso(NS(iso="sumiu.iso", nome=None, so_boot=True), []),
                    lambda: noturno.estado(NS(iso="sumiu.iso", ini=str(pronta.ini)))):
        with pytest.raises(SystemExit, match="não achei .*sumiu"):
            chamada()


def test_duas_noites_nao_rodam_juntas(pronta):
    trava = vm.travar(pronta.pasta / "noite.lock")
    codigo, h = pronta.rodar(INSTALA)
    trava.close()
    assert codigo == 2 and h == [] and forja.estado() == "running"


def test_iso_que_mudou_depois_de_baixada_nao_e_testada(pronta):
    Path(f"{pronta.nova}.json").write_text(json.dumps({"sha256": "0" * 64, "commit": "abc", "edicao": "lite"}))
    codigo, h = pronta.rodar(INSTALA)
    assert codigo == 2 and "não bate" in h[0]["falha"]


@pytest.mark.parametrize("lado", ['{"sha256": "00', '{"commit": "abc"}', "[]", ""])
def test_json_da_iso_cortado_pula_a_noite_com_o_motivo(pronta, lado):
    Path(f"{pronta.nova}.json").write_text(lado)
    codigo, h = pronta.rodar(INSTALA)
    assert codigo == 2 and h[0]["estado"] == "pulado" and "gros-lite-nova.iso.json está cortado" in h[0]["falha"]


def test_erro_inesperado_num_caso_nao_derruba_a_noite(pronta, monkeypatch):
    pronta.script("nav.py", BOM)
    real = noturno.rodar_caso

    def rodar_caso(caso, *a):
        if caso.nome == "bench":
            raise UnicodeError("defeito do laboratório")
        return real(caso, *a)
    monkeypatch.setattr(noturno, "rodar_caso", rodar_caso)
    codigo, h = pronta.rodar(INSTALA + "[caso.bench]\ncomando=nav.py --saida {saida}\n" + NAVEGA)
    assert codigo == 1 and [x["estado"] for x in h] == ["verde", "vermelho", "verde"] and "defeito" in h[1]["falha"]
    assert forja.estado() == "running" and vm.estado("noite") == "poweroff"


def test_saida_redirecionada_do_windows_escreve_qualquer_simbolo(lab, monkeypatch):
    monkeypatch.setattr(vm.subprocess, "Popen", _Popen)
    nova = iso(lab, "gros-lite-1.iso", 1)
    noturno.registrar({"noite": "2026-12-21", "rodada": "1", "caso": "x", "estado": "vermelho", "falha": "● gros.service falhou"})
    vm.pasta("x").mkdir()
    (vm.pasta("x") / "serial.log").write_text("● gros.service falhou", encoding="utf-8")
    for args in (["noturno.py", "estado", "--iso", str(nova)], ["vm.py", "esperar", "x", "● .*"]):
        r = subprocess.run([sys.executable, str(RAIZ / "lab/vbox" / args[0]), *args[1:]], capture_output=True,
                           env={**os.environ, "GROS_LAB": str(lab.pasta), "PYTHONUTF8": "0", "PYTHONIOENCODING": "cp1252"})
        assert r.returncode == 0 and "● gros.service falhou" in r.stdout.decode("utf-8"), r.stderr


def test_iso_testar_guarda_no_historico_sem_contar_como_noite(pronta):
    a = NS(iso=str(pronta.nova), nome=None, so_boot=False)
    assert noturno.testar_iso(a, ["--firmware", "bios"]) == 0
    h = noturno.ler_historico()
    assert (h[0]["noite"], h[0]["instalou_em"], h[0]["estado"]) == (None, "bios", "verde")
    assert noturno.noites_verdes(h, h[0]["sha256"], dt.datetime.now()) == 0


@pytest.mark.parametrize("escrito, nome", [("--nome guardada", "guardada"), ("", "iso-teste")])
def test_iso_testar_passa_o_nome_da_vm_ao_roteiro_e_o_historico_fala_da_mesma(pronta, monkeypatch, escrito, nome):
    anota = "import json, sys; from pathlib import Path\nPath(__file__).with_suffix('.args').write_text(json.dumps(sys.argv[1:]))\n"
    for opcoes, script in (("", "instalar-iso.py"), ("--so-boot", "testar-iso.py")):
        pronta.script(script, anota + ROTEIRO)
        monkeypatch.setattr(sys, "argv", ["noturno.py", "iso", str(pronta.nova), *opcoes.split(), *escrito.split(), "--perfil=a-normal"])
        assert noturno.main() == 0
        args = json.loads((noturno.AQUI / script).with_suffix(".args").read_text())
        ap = argparse.ArgumentParser()
        roteiro.opcoes(ap)
        a = ap.parse_args(args)                         # como o roteiro lê
        assert (a.iso, a.nome, a.perfil) == (str(pronta.nova), nome, "a-normal")
        assert noturno.ler_historico()[-1]["vm"] == f"gros-lab-{nome}"


@pytest.mark.parametrize("opcoes, modo", [
    ("", "uefi"), ("--firmware bios", "bios"), ("--firmware=bios", "bios"), ("--firm bios", "bios"), ("--secureboot", "uefi+sb"),
    ("--secure", "uefi+sb"), ("--firmware=uefi --sec", "uefi+sb"), ("--firmware uefi --firmware bios", "bios"),
    ("--firmware bios --secureboot", "bios"),           # o vm.py só liga o Secure Boot em UEFI
    ("--so-conferir", ""),                              # não instalou nada
])
def test_modo_da_instalacao_e_o_que_o_roteiro_entende(pronta, opcoes, modo):
    assert noturno.testar_iso(NS(iso=str(pronta.nova), nome=None, so_boot=False), opcoes.split()) == 0
    assert noturno.ler_historico()[0]["instalou_em"] == modo


def test_noite_ini_do_repositorio():
    cfg, casos = noturno.ler_ini(noturno.INI)
    nomes = [c.nome for c in casos]
    assert nomes[:4] == ["instalacao", "navegacao", "bench", "rollback"] and {"rotinas", "corpus", "agente", "mcp"} <= set(nomes)
    assert casos[0].base and [c.nome for c in casos if c.portao] == ["instalacao", "navegacao", "instalacao-sb", "instalacao-bios"]
    vbox = RAIZ / "lab" / "vbox"
    for c in casos:
        script, *resto = c.comando.split()
        if (vbox / script).exists():                # opção escrita errada só apareceria às 2 da manhã
            fonte, faltam, lidos = "", [script], set()       # o script e os módulos de lab/vbox que ele importa
            while faltam:
                lidos.add(arq := faltam.pop())
                fonte += (texto := (vbox / arq).read_text(encoding="utf-8"))
                faltam += [f"{m}.py" for m in re.findall(r"^(?:from|import) (\w+)", texto, re.M)
                           if (vbox / f"{m}.py").exists() and f"{m}.py" not in lidos]
            assert all(f'"{o}"' in fonte for o in resto if o.startswith("--")), c.comando


def test_agendar_so_mostra_o_comando(capsys):
    noturno.agendar(NS(ini=str(noturno.INI), hora="02:00"))
    saida = capsys.readouterr().out
    assert "Register-ScheduledTask" in saida and "noite --limpar" in saida and "7 GB" in saida


@pytest.mark.skipif(os.name == "nt", reason="usa o bash do Linux")
def test_forja_sh_grava_o_commit_ao_lado_da_iso(tmp_path):
    linha = next(x for x in (RAIZ / "lab/vbox/forja.sh").read_text(encoding="utf-8").splitlines() if "printf '{\"edicao\"" in x)
    iso = tmp_path / "gros-lite-x.iso"
    iso.write_bytes(b"iso")
    subprocess.run(["bash", "-euc", linha], check=True, env={**os.environ, "ed": "lite", "commit": "abc123", "destino": str(iso)})
    d = noturno.dados_da_iso(iso)                   # confere o sha256 contra o arquivo
    assert (d["commit"], d["edicao"]) == ("abc123", "lite")


# ------------------------------------------------------------------ relatório

@pytest.fixture
def quadro(pronta, tmp_path, monkeypatch):
    docs = tmp_path / "repo" / "docs"
    (docs / "bench").mkdir(parents=True)
    (docs / "prova.md").write_text("x")
    for nome, arq in (("PORTOES", "portoes.md"), ("METAS", "bench/metas.json"), ("PROBLEMAS", "problemas-conhecidos.md")):
        monkeypatch.setattr(relatorio, nome, docs / arq)

    def escrever(**troca):
        t = ["# Quadro", "", "| id | critério | estado | prova | quem destrava |", "|---|---|---|---|---|"]
        for i in relatorio.FASES + [f"PIR-{n}" for n in range(1, 11)]:
            estado, prova = troca.get(i.replace("-", "_"), ("verde", "[prova](prova.md)"))
            t.append(f"| {i} | texto | {estado} | {prova} | k99 |")
        (docs / "portoes.md").write_text("\n".join(t), encoding="utf-8")

    def linhas(agora=None):
        texto, codigo = relatorio.montar(pronta.pasta / "relatorios" / "portao-t.md", agora or dt.datetime.now())
        tabela = {int(m[1]): x for x in texto.split("### Portões")[0].splitlines() if (m := re.match(r"\| (\d+) \|", x))}
        return tabela, codigo, texto
    return NS(escrever=escrever, linhas=linhas, docs=docs, lab=pronta)


def tudo_verde(q):
    """Histórico com as 6 instalações e 3 noites verdes das ISOs atuais."""
    full = iso(q.lab, "gros-full-1.iso", 1, b"full")
    hoje = noturno.noite_de(dt.datetime.now())
    for arq in (q.lab.nova, full):
        d = noturno.dados_da_iso(arq)
        for modo in ("uefi", "uefi+sb", "bios"):
            noturno.registrar({**d, "noite": None, "rodada": "1", "caso": "instalacao", "estado": "verde", "instalou_em": modo,
                               "inicio": "2026-12-22T02:00:00", "saida": str(q.lab.pasta), "falha": ""})
    for i in range(3):
        for caso in ("instalacao", "navegacao"):
            noturno.registrar({**noturno.dados_da_iso(q.lab.nova), "noite": (hoje - dt.timedelta(days=i)).isoformat(), "rodada": f"{9 - i}",
                               "caso": caso, "portao": True, "estado": "verde", "inicio": "x", "saida": str(q.lab.pasta), "falha": ""})


def test_relatorio_de_hoje_sai_pendente(lab, monkeypatch, tmp_path):
    monkeypatch.setattr(relatorio, "PORTOES", tmp_path / "nao-existe.md")
    texto, codigo = relatorio.montar(lab.pasta / "relatorios/portao-t.md", dt.datetime.now())
    assert codigo == 1 and "**0 de 10 critérios verdes.**" in texto and "VERDE |" not in texto
    assert len(re.findall(r"^\| \d+ \|.*\| PENDENTE \|", texto, re.M)) == 10


def test_quadro_verde_sem_noites_nem_instalacoes_continua_pendente(quadro):
    quadro.escrever()
    tabela, codigo, _ = quadro.linhas()
    assert codigo == 1
    assert [n for n, x in tabela.items() if "| PENDENTE |" in x] == [2, 3, 10]
    assert "0 de 3 noites" in tabela[3] and "lite uefi" in tabela[2]


def test_verde_sem_prova_ou_com_prova_que_nao_existe_e_pendente(quadro):
    quadro.escrever(PIR_4=("verde", ""), PIR_5=("verde", "`docs/sumiu.md`"), PIR_6=("parcial", "`docs/prova.md`"),
                    PIR_7=("verde", "https://exemplo.invalid/x"), F3=("vermelho", ""))
    tabela, _, _ = quadro.linhas()
    assert "sem prova" in tabela[4] and "docs/sumiu.md" in tabela[5] and "parcial; destrava: k99" in tabela[6]
    assert all("| PENDENTE |" in tabela[n] for n in (1, 4, 5, 6, 7)) and "sem verde: F3" in tabela[1]


def test_prova_que_e_a_raiz_ou_fica_fora_do_laboratorio_nao_vale(quadro, tmp_path_factory):
    fora = tmp_path_factory.mktemp("fora") / "prova.md"
    fora.write_text("x")
    ruins = {4: "/", 5: "./", 6: "../", 7: fora.as_posix(), 9: "docs/../../"}
    quadro.escrever(**{f"PIR_{n}": ("verde", f"[p]({c})") for n, c in ruins.items()}, PIR_8=("verde", "`tests/test_lab.py`"))
    tabela, _, _ = quadro.linhas()
    assert all("| PENDENTE |" in tabela[n] and "não existe" in tabela[n] for n in ruins), tabela
    assert "| VERDE |" in tabela[8]


def test_quadro_sem_f4_vale_quando_tem_4a_a_4g(quadro):
    quadro.escrever()
    arq = quadro.docs / "portoes.md"
    sem_f4 = [x for x in arq.read_text(encoding="utf-8").splitlines() if not x.startswith("| F4 ")]
    arq.write_text("\n".join(sem_f4), encoding="utf-8")
    tabela, _, texto = quadro.linhas()
    assert "| VERDE |" in tabela[1] and "\n| F4 |" not in texto
    arq.write_text("\n".join(x for x in sem_f4 if not x.startswith("| 4c ")), encoding="utf-8")
    assert "sem verde: F4, 4c" in quadro.linhas()[0][1]


def test_tudo_verde_ainda_espera_o_gustavo(quadro):
    quadro.escrever()
    tudo_verde(quadro)
    tabela, codigo, texto = quadro.linhas()
    assert codigo == 3, texto
    assert [n for n, x in tabela.items() if "| PENDENTE |" in x] == [10]
    assert "- [ ] Li este relatório" in texto and "[x]" not in texto.lower().split("## aprovação")[1]


def test_metas_capturas_e_problemas_entram_no_relatorio(quadro):
    quadro.escrever()
    quadro.lab.script("nav.py", BOM)
    quadro.lab.script("ruim.py", "")
    quadro.lab.rodar(INSTALA + NAVEGA + "[caso.ruim]\ncomando=ruim.py\n")
    metas = {"metas": [{"id": "ram_mb", "descricao": "RAM ociosa", "meta": 800, "unidade": "MB", "sentido": "max"},
                       {"id": "rtf", "descricao": "Tempo real", "meta": 0.9, "sentido": "min"}]}
    (quadro.docs / "bench/metas.json").write_text(json.dumps(metas), encoding="utf-8")
    (quadro.docs / "problemas-conhecidos.md").write_text("# P\n\n- legenda ilegível\n", encoding="utf-8")
    tabela, _, texto = quadro.linhas()
    assert "| RAM ociosa | até 800 MB | 900 MB | NÃO BATEU |" in texto and "| Tempo real | pelo menos 0.9 | sem número | PENDENTE |" in texto
    assert "| PENDENTE |" in tabela[8] and "não bateu" in tabela[8]
    assert re.search(r"!\[navegacao: tela\]\(noite-.*/navegacao/tela\.png\)", texto)
    assert "- lite · ruim: vermelho" in texto and "- legenda ilegível" in texto


# ------------------------------------------------------------------ gros-lab

def test_comando_unico_leva_aos_scripts():
    carregador = importlib.machinery.SourceFileLoader("gros_lab", str(RAIZ / "lab" / "gros-lab"))
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader("gros_lab", carregador))
    carregador.exec_module(m)
    for escrito, esperado in {
        "vm criar a-fraco": "vm.py criar a-fraco --perfil a-fraco",
        "vm criar a-fraco t1 --iso x.iso": "vm.py criar t1 --perfil a-fraco --iso x.iso",
        "vm destruir t1": "vm.py destruir t1",
        "iso testar x.iso --firmware bios": "noturno.py iso x.iso --firmware bios",
        "bench t1": "noturno.py caso bench --vm t1",
        "noite --limpar": "noturno.py noite --limpar",
        "noite estado": "noturno.py estado",
        "usb liberar 10c4:ea60": "usb.py liberar 10c4:ea60",
        "guarda": "guarda.py", "relatorio": "relatorio.py", "limpar --sem-perguntar": "limpar.py --sem-perguntar",
    }.items():
        alvo = m.traduzir(escrito.split())
        assert " ".join(alvo) == esperado
        r = subprocess.run([sys.executable, str(RAIZ / "lab/vbox" / alvo[0]), "--help"], capture_output=True)
        assert r.returncode == 0, r.stderr
    assert m.traduzir(["formatar"]) == [] and m.traduzir(["iso", "gravar"]) == []
