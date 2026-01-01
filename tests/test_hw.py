"""gros hw gpu (detecção de placa, driver e renderizador; escolha do motor do Gazebo), gros-gpu-escolher
e as entradas extras do GRUB (ADR 0014). Saídas de exemplo em tests/dados/gpu/ (ver o LEIA-ME de lá)."""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

RAIZ = Path(__file__).resolve().parent.parent
DADOS = RAIZ / "tests" / "dados" / "gpu"
ESCOLHER = RAIZ / "packages/gros-hw-nvidia/raiz/usr/lib/gros/hw/gpu-escolher"
GRUB_EXTRAS = RAIZ / "packages/gros-hw/raiz/usr/lib/gros/hw/grub-extras"
TODOS = {"ogre", "ogre2"}


def _carregar_hw():
    spec = importlib.util.spec_from_file_location("gros_cli_hw", RAIZ / "tools" / "gros" / "cli" / "hw.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


hw = _carregar_hw()


def ler(caso, arquivo):
    return (DADOS / caso / arquivo).read_text(encoding="utf-8")


def so_video(caso):
    return hw.ler_lspci(ler(caso, "lspci.txt"))


# ------------------------------------------------------------------ lspci

@pytest.mark.parametrize("caso,esperado", [
    ("gtx1650-nvidia", [("NVIDIA", "10de", "1f82", "nvidia", "0300", "TU117 [GeForce GTX 1650]")]),
    ("gtx1650-nouveau", [("NVIDIA", "10de", "1f82", "nouveau", "0300", "TU117 [GeForce GTX 1650]")]),
    ("uhd630", [("Intel", "8086", "9bc8", "i915", "0300", "CometLake-S GT2 [UHD Graphics 630]")]),
    ("hd4000", [("Intel", "8086", "0166", "i915", "0300", "3rd Gen Core processor Graphics Controller")]),
    ("virtualbox-svga", [("VMware/VirtualBox", "15ad", "0405", "vmwgfx", "0300", "SVGA II Adapter")]),
    # PC A com o vídeo da placa-mãe ligado no BIOS: a Intel aparece como "Display controller" (0380)
    ("pc-a-hibrido", [("Intel", "8086", "9bc8", "i915", "0380", "CometLake-S GT2 [UHD Graphics 630]"),
                      ("NVIDIA", "10de", "1f82", "nvidia", "0300", "TU117 [GeForce GTX 1650]")]),
])
def test_lspci_acha_so_as_placas_de_video(caso, esperado):
    achadas = [(p["fabricante"], p["fabricante_id"], p["dispositivo_id"], p["driver"], p["classe"], p["nome"]) for p in so_video(caso)]
    assert achadas == esperado


def test_lspci_modulos_e_audio_da_nvidia_fora():
    placas = so_video("gtx1650-nvidia")
    assert placas[0]["modulos"] == ["nvidiafb", "nouveau", "nvidia_drm", "nvidia"]
    assert all(p["classe"] != "0403" for p in placas)            # a função de áudio HDMI não é placa de vídeo


def test_lspci_vazio_ou_lixo():
    assert hw.ler_lspci("") == []
    assert hw.ler_lspci("isto não é lspci\n\tKernel driver in use: x\n") == []


# ------------------------------------------------------------------ glxinfo / eglinfo

@pytest.mark.parametrize("caso,arquivo,renderizador,gl,software", [
    ("gtx1650-nvidia", "glxinfo.txt", "NVIDIA GeForce GTX 1650/PCIe/SSE2", 4.6, False),
    ("gtx1650-nouveau", "glxinfo.txt", "zink Vulkan 1.4(NVIDIA GeForce GTX 1650 (NVK TU117) (MESA_NVK))", 4.6, False),
    ("uhd630", "glxinfo.txt", "Mesa Intel(R) UHD Graphics 630 (CML GT2)", 4.6, False),
    ("hd4000", "glxinfo.txt", "Mesa Intel(R) HD Graphics 4000 (IVB GT2)", 4.2, False),   # perfil core, não o "3.0" de compatibilidade
    ("llvmpipe", "glxinfo.txt", "llvmpipe (LLVM 21.1.8, 128 bits)", 4.5, True),
    ("virtualbox-svga", "glxinfo-3d.txt", "SVGA3D; build: RELEASE;  LLVM;", 4.1, False),
])
def test_glxinfo(caso, arquivo, renderizador, gl, software):
    r = hw.ler_glxinfo(ler(caso, arquivo))
    assert (r["renderizador"], r["gl"], r["software"], r["api"]) == (renderizador, gl, software, "GLX")


def test_glxinfo_marca_maquina_virtual_e_acelerado():
    assert hw.ler_glxinfo(ler("virtualbox-svga", "glxinfo-3d.txt"))["virtual"] is True
    assert hw.ler_glxinfo(ler("llvmpipe", "glxinfo.txt"))["acelerado"] is False
    assert hw.ler_glxinfo(ler("gtx1650-nvidia", "glxinfo.txt"))["acelerado"] is None   # o da NVIDIA não tem esse bloco
    assert hw.ler_glxinfo("") is None


@pytest.mark.parametrize("caso,api,renderizador,gl,software", [
    # a placa NVIDIA (GBM) ganha do llvmpipe do Surfaceless e do Device #1
    ("gtx1650-nvidia", "EGL (GBM)", "NVIDIA GeForce GTX 1650/PCIe/SSE2", 4.6, False),
    ("uhd630", "EGL (GBM)", "Mesa Intel(R) UHD Graphics 630 (CML GT2)", 4.6, False),
    # capturas reais da forja: VirtualBox sem 3D cai no llvmpipe em todas as plataformas
    ("virtualbox-svga", "EGL (GBM)", "llvmpipe (LLVM 21.1.8, 128 bits)", 4.5, True),
    ("llvmpipe", "EGL (GBM)", "llvmpipe (LLVM 21.1.8, 128 bits)", 4.5, True),
])
def test_eglinfo(caso, api, renderizador, gl, software):
    r = hw.ler_eglinfo(ler(caso, "eglinfo.txt"))
    assert (r["api"], r["renderizador"], r["gl"], r["software"]) == (api, renderizador, gl, software)


def test_eglinfo_device_sem_gbm():
    """Só a plataforma Device (ex.: render sem janela num servidor): pega o primeiro Device com aceleração."""
    texto = ler("gtx1650-nvidia", "eglinfo.txt")
    so_device = texto[texto.index("\nDevice platform:") + 1:]
    r = hw.ler_eglinfo(so_device)
    assert r["api"] == "EGL (Device #0)" and not r["software"]
    invertido = so_device.replace("Device #0:", "Device #9:").replace("Device #1:", "Device #0:")
    assert hw.ler_eglinfo(invertido)["renderizador"].startswith("NVIDIA")    # llvmpipe primeiro não ganha
    assert hw.ler_eglinfo("Wayland platform:\neglinfo: eglInitialize failed\n") is None


def test_versao_gl():
    assert hw.versao_gl("4.6.0 NVIDIA 595.99.02") == 4.6
    assert hw.versao_gl("4.5 (Core Profile) Mesa 26.0.8") == 4.5
    assert hw.versao_gl("OpenGL ES 3.2 Mesa") == 3.2
    assert hw.versao_gl("") is None


# ------------------------------------------------------------------ escolha do motor do Gazebo (ogre2 -> ogre -> software)

@pytest.mark.parametrize("caso,arquivo,motor,software", [
    ("gtx1650-nvidia", "glxinfo.txt", "ogre2", False),
    ("gtx1650-nouveau", "glxinfo.txt", "ogre2", False),
    ("uhd630", "glxinfo.txt", "ogre2", False),
    ("hd4000", "glxinfo.txt", "ogre2", False),            # OpenGL 4.2 core passa do mínimo 3.3 do ogre2
    ("virtualbox-svga", "glxinfo-3d.txt", "ogre2", False),
    ("llvmpipe", "glxinfo.txt", "ogre2", True),
    ("virtualbox-svga", "eglinfo.txt", "ogre2", True),
])
def test_motor_por_caso(caso, arquivo, motor, software):
    r = (hw.ler_glxinfo if arquivo.startswith("glx") else hw.ler_eglinfo)(ler(caso, arquivo))
    e = hw.escolher_motor(r, TODOS)
    assert (e["motor"], e["software"]) == (motor, software), e["motivo"]


def test_motor_gl_antigo_cai_para_ogre():
    r = {"renderizador": "Mesa Intel(R) HD Graphics (ILK)", "gl": 2.1, "software": False}
    assert hw.escolher_motor(r, TODOS)["motor"] == "ogre"
    sem_ogre1 = hw.escolher_motor(r, {"ogre2"})
    assert (sem_ogre1["motor"], sem_ogre1["software"]) == ("ogre2", True)


def test_motor_sem_gazebo_instalado_nao_restringe():
    r = hw.ler_glxinfo(ler("uhd630", "glxinfo.txt"))
    assert hw.escolher_motor(r, None)["motor"] == "ogre2"


def test_motor_sem_medir_renderizador():
    placas = so_video("gtx1650-nvidia")
    e = hw.escolher_motor(None, TODOS, placas)
    assert (e["motor"], e["software"]) == ("ogre2", False) and "nvidia" in e["motivo"]
    e = hw.escolher_motor(None, TODOS, [])
    assert e["software"] is True


# ------------------------------------------------------------------ diagnóstico NVIDIA

def _diag(caso, nv=None, pac=None, sb=None, boot=None, driver=None):
    placas = so_video(caso)
    if driver is not None:
        for p in placas:
            if p["fabricante_id"] == "10de":
                p["driver"] = driver
    return hw.diagnostico_nvidia(placas, nv, pac or {}, sb, boot or {})


PAC = {"nvidia-driver-595-open": "595.99.02-0ubuntu0.26.04.1", "linux-modules-nvidia-595-open-generic": "7.0.0-44.44"}


def test_diag_nvidia_ok():
    d = _diag("gtx1650-nvidia", nv={"versao": "595.99.02", "aberto": True, "modeset": "Y", "fbdev": "Y"}, pac=PAC)
    assert d == [("ok", "driver nvidia 595.99.02 (módulo aberto) · modeset ligado · fbdev ligado")]


def test_diag_modeset_desligado_avisa():
    d = _diag("gtx1650-nvidia", nv={"versao": "595.99.02", "aberto": True, "modeset": "N", "fbdev": "N"}, pac=PAC)
    assert d[0][0] == "aviso" and "modeset" in d[0][1]


def test_diag_nouveau_e_sem_driver():
    assert _diag("gtx1650-nouveau", pac=PAC)[0][0] == "info"
    sem = _diag("gtx1650-nvidia", pac=PAC, driver="")
    assert sem[0][0] == "aviso" and "SEM driver" in sem[0][1]
    nada = _diag("gtx1650-nvidia", driver="")
    assert "gros install hw-nvidia" in nada[0][1]


def test_diag_simula_pc_b_nao_e_problema():
    d = _diag("pc-a-hibrido", pac=PAC, driver="", boot={"perfil": "pc-b", "escolha": "nenhum"})
    assert d == [("info", "placa NVIDIA desligada neste boot (simula PC B (8 GB, 4 CPUs, sem NVIDIA))")]


def test_diag_dkms_com_secure_boot():
    pac = dict(PAC, **{"nvidia-dkms-595-open": "595.99.02"})
    d = _diag("gtx1650-nvidia", nv={"versao": "595.99.02", "aberto": True, "modeset": "Y"}, pac=pac, sb=True)
    assert any(e == "aviso" and "MOK" in t for e, t in d)
    assert not any("MOK" in t for _, t in _diag("gtx1650-nvidia", pac=pac, sb=False))


def test_diag_sem_placa_nvidia():
    assert _diag("hd4000") == []
    assert _diag("hd4000", pac=PAC) == [("info", "driver NVIDIA instalado, mas sem placa NVIDIA (pode remover: gros remove hw-nvidia)")]


def test_diag_placa_antiga_liberou_nouveau():
    d = _diag("gtx1650-nouveau", pac=PAC, boot={"escolha": "livre", "origem": "automatico"})
    assert any("liberou o driver livre" in t for _, t in d)


# ------------------------------------------------------------------ /sys, /proc, efivars, linha do kernel, arquivo salvo

def _placa_falsa(raiz, slot, ven, dev, classe, driver=None, boot_vga=None):
    d = raiz / "bus" / "pci" / "devices" / slot
    d.mkdir(parents=True)
    (d / "vendor").write_text(f"0x{ven}\n")
    (d / "device").write_text(f"0x{dev}\n")
    (d / "class").write_text(f"0x{classe}\n")
    if boot_vga is not None:
        (d / "boot_vga").write_text(f"{boot_vga}\n")
    if driver:
        alvo = raiz / "bus" / "pci" / "drivers" / driver
        alvo.mkdir(parents=True, exist_ok=True)
        os.symlink(alvo, d / "driver")
    return d


@pytest.mark.skipif(sys.platform == "win32", reason="links simbólicos do /sys falso")
def test_pci_sysfs(tmp_path):
    _placa_falsa(tmp_path, "0000:00:02.0", "8086", "9bc8", "038000", "i915", 0)
    _placa_falsa(tmp_path, "0000:01:00.0", "10de", "1f82", "030000", "nvidia", 1)
    _placa_falsa(tmp_path, "0000:01:00.1", "10de", "10fa", "040300", "snd_hda_intel")
    placas = hw.ler_pci_sysfs(str(tmp_path))
    assert [(p["slot"], p["driver"], p["principal"]) for p in placas] == [("0000:00:02.0", "i915", False), ("0000:01:00.0", "nvidia", True)]


def test_estado_nvidia(tmp_path):
    (tmp_path / "proc/driver/nvidia").mkdir(parents=True)
    (tmp_path / "proc/driver/nvidia/version").write_text(
        "NVRM version: NVIDIA UNIX Open Kernel Module for x86_64  595.99.02  Release Build  (dvs-builder@U22-T1)\n"
        "GCC version:  gcc version 15.2.0 (Ubuntu 15.2.0-4ubuntu4)\n")
    for p, v in (("modeset", "Y"), ("fbdev", "Y")):
        (tmp_path / "sys/module/nvidia_drm/parameters").mkdir(parents=True, exist_ok=True)
        (tmp_path / "sys/module/nvidia_drm/parameters" / p).write_text(v + "\n")
    e = hw.estado_nvidia(str(tmp_path / "proc"), str(tmp_path / "sys"))
    assert e == {"versao": "595.99.02", "aberto": True, "modeset": "Y", "fbdev": "Y"}
    assert hw.estado_nvidia(str(tmp_path / "nada"), str(tmp_path / "nada")) is None


def test_secure_boot(tmp_path):
    ef = tmp_path / "firmware/efi/efivars"
    assert hw.secure_boot(str(tmp_path)) is None                      # BIOS
    ef.mkdir(parents=True)
    var = ef / "SecureBoot-8be4df61-93ca-11d2-aa0d-e98c3bb4a8cd"
    var.write_bytes(b"\x06\x00\x00\x00\x01")
    assert hw.secure_boot(str(tmp_path)) is True
    var.write_bytes(b"\x06\x00\x00\x00\x00")
    assert hw.secure_boot(str(tmp_path)) is False


def test_perfil_de_boot():
    linha = "BOOT_IMAGE=/@/boot/vmlinuz-7.0.0-44-generic root=UUID=x ro mem=8G maxcpus=4 gros.perfil=pc-b gros.video=nenhum"
    assert hw.perfil_de_boot(linha) == {"perfil": "pc-b", "video": "nenhum"}
    assert hw.perfil_de_boot("ro quiet splash") == {}


def test_escolha_gravada_e_lida(tmp_path):
    caminho = tmp_path / "gros" / "gpu.env"
    r = hw.ler_glxinfo(ler("llvmpipe", "glxinfo.txt"))
    hw.gravar_escolha(hw.escolher_motor(r, TODOS), r, str(caminho))
    v = hw.ler_escolha(str(caminho))
    assert v["GROS_GZ_MOTOR"] == "ogre2" and v["GROS_GZ_SOFTWARE"] == "1"
    assert v["GROS_GZ_ARGS"] == "--render-engine ogre2" and v["GROS_GPU_GL"] == "4.5"
    if shutil.which("bash"):                                           # shell válido: quem roda `gz sim` à mão faz "source" (o gros sim lê com _simlib.ler_gpu_env)
        out = subprocess.run(["bash", "-c", f'. "{caminho.as_posix()}" && echo "$GROS_GZ_ARGS|$GROS_GPU_RENDERIZADOR"'],
                             capture_output=True, text=True)
        assert out.stdout.strip() == "--render-engine ogre2|llvmpipe (LLVM 21.1.8, 128 bits)"


# ------------------------------------------------------------------ motor escolhido sozinho no doctor (ADR 0035)

@pytest.fixture
def maquina(monkeypatch, tmp_path):
    """Uma máquina com sessão gráfica, UHD 630 e nada medido ainda; `medidas` conta quantas vezes o OpenGL foi aberto."""
    m = {"placas": so_video("uhd630"), "render": hw.ler_glxinfo(ler("uhd630", "glxinfo.txt")), "nv": None, "medidas": 0,
         "arquivo": tmp_path / "conf" / "gros" / "gpu.env"}

    def medir():
        m["medidas"] += 1
        return m["render"]
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "conf"))
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    monkeypatch.setattr(hw, "gros", SimpleNamespace(DOCTOR_BREVE=False))
    monkeypatch.setattr(hw, "PROC", str(tmp_path / "proc"))
    monkeypatch.setattr(hw, "RUN", str(tmp_path / "run"))
    monkeypatch.setattr(hw, "placas_de_video", lambda: m["placas"])
    monkeypatch.setattr(hw, "estado_nvidia", lambda *a: m["nv"])
    monkeypatch.setattr(hw, "pacotes_nvidia", lambda *a: {})
    monkeypatch.setattr(hw, "secure_boot", lambda *a: None)
    monkeypatch.setattr(hw, "plugins_gazebo", lambda *a: TODOS)
    monkeypatch.setattr(hw, "medir_renderizador", medir)

    def doctor():
        return next(d for _, t, d in hw.checagens_gpu() if t == "Gazebo (render)")
    m["doctor"] = doctor
    return m


def test_doctor_mede_e_grava_uma_vez(maquina):
    assert "medido e gravado agora (primeira vez)" in maquina["doctor"]()
    e = hw.ler_escolha()
    assert e["GROS_GZ_MOTOR"] == "ogre2" and e["GROS_GPU_PLACA"] == "8086:9bc8" and e["GROS_GPU_DRIVER"] == "i915"
    assert "gravado agora" not in maquina["doctor"]() and maquina["medidas"] == 1


def test_doctor_mede_de_novo_com_placa_ou_driver_novo(maquina):
    maquina["doctor"]()
    maquina["placas"] = so_video("gtx1650-nvidia")
    maquina["nv"] = {"versao": "595.99.02", "aberto": True, "modeset": "Y", "fbdev": "Y"}
    assert "a placa mudou" in maquina["doctor"]() and hw.ler_escolha()["GROS_GPU_DRIVER"] == "nvidia 595.99.02"
    maquina["nv"] = {**maquina["nv"], "versao": "600.10"}
    assert "o driver mudou" in maquina["doctor"]() and maquina["medidas"] == 3
    maquina["doctor"]()
    assert maquina["medidas"] == 3


@pytest.mark.parametrize("caso", ["brief", "sem_tela", "ssh", "root", "cli_antiga"])
def test_doctor_nao_mede_fora_da_sessao_grafica_nem_no_brief(maquina, monkeypatch, caso):
    if caso == "brief":
        monkeypatch.setattr(hw, "gros", SimpleNamespace(DOCTOR_BREVE=True))
    elif caso == "cli_antiga":
        monkeypatch.setattr(hw, "gros", SimpleNamespace())
    elif caso == "sem_tela":
        monkeypatch.delenv("WAYLAND_DISPLAY")
        monkeypatch.delenv("DISPLAY", raising=False)
    elif caso == "ssh":
        monkeypatch.setenv("SSH_CONNECTION", "10.0.0.2 1 10.0.0.3 22")
    else:
        monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    assert "ainda não escolhido" in maquina["doctor"]() and maquina["medidas"] == 0 and not maquina["arquivo"].exists()


def test_doctor_sem_medida_nao_grava_e_respeita_o_que_o_dono_forcou(maquina):
    uhd, maquina["render"] = maquina["render"], None
    maquina["doctor"]()
    assert maquina["medidas"] == 1 and not maquina["arquivo"].exists()       # tenta de novo no próximo
    hw.gravar_escolha({"motor": "ogre", "software": False, "motivo": "x", "forcado": True}, uhd, placas=maquina["placas"])
    maquina["placas"] = so_video("hd4000")
    maquina["doctor"]()
    assert maquina["medidas"] == 1 and hw.ler_escolha()["GROS_GZ_MOTOR"] == "ogre"


def test_doctor_brief_avisa_os_modulos(tmp_path):
    """O `--brief` roda num gancho com prazo curto: quem diz às checagens que é ele é o cmd_doctor."""
    codigo = f"""import importlib.machinery, importlib.util, sys, types
l = importlib.machinery.SourceFileLoader("gros_cli", {str(RAIZ / 'tools/gros/gros')!r})
g = importlib.util.module_from_spec(importlib.util.spec_from_loader("gros_cli", l)); l.exec_module(g)
g.checagens = lambda: [("info", "visto", str(g.DOCTOR_BREVE))]
for breve in (False, True):
    try: g.cmd_doctor(types.SimpleNamespace(brief=breve))
    except SystemExit: pass
    print("BREVE", g.DOCTOR_BREVE)"""
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", codigo], capture_output=True, text=True, encoding="utf-8", cwd=tmp_path)
    assert re.findall(r"BREVE (\w+)", r.stdout) == ["False", "True"], r.stdout + r.stderr


def test_diferenca_do_gravado():
    e = {"motor": "ogre2", "software": False}
    assert "ainda não há" in hw.diferenca({}, e)
    assert hw.diferenca({"GROS_GZ_MOTOR": "ogre2", "GROS_GZ_SOFTWARE": "0"}, e) is None
    d = hw.diferenca({"GROS_GZ_MOTOR": "ogre2", "GROS_GZ_SOFTWARE": "1", "GROS_GPU_FORCADO": "1"}, e)
    assert d == "gravado ogre2 por software, medido ogre2 (o gravado foi forçado pelo dono com --motor)"


# ------------------------------------------------------------------ aparelhos USB no doctor

def _usb_falso(raiz, *ids):
    for i, par in enumerate(ids):
        d = raiz / "bus" / "usb" / "devices" / f"1-{i + 1}"
        d.mkdir(parents=True)
        for nome, valor in zip(("idVendor", "idProduct"), par.split(":")):
            (d / nome).write_text(valor + "\n")


def test_doctor_sugere_so_o_que_nao_esta_instalado(monkeypatch, tmp_path):
    _usb_falso(tmp_path, "1532:0084", "2341:0043", "0bda:2838", "1d6b:0002", "056a:0374", "beef:0001")
    monkeypatch.setattr(hw, "SYS", str(tmp_path))
    monkeypatch.setattr(hw, "gros", SimpleNamespace(DOCTOR_BREVE=False))
    monkeypatch.setattr(hw, "pacotes_gros", lambda: set())
    assert [d for _, _, d in hw.checagens_usb()] == [
        "Arduino (oficial) — ajuda: gros install embedded", "Razer — ajuda: gros install extra-perifericos",
        "receptor RTL-SDR — ajuda: gros install extra-radio"]
    monkeypatch.setattr(hw, "pacotes_gros", lambda: {"gros-embedded", "gros-extra-radio"})
    assert ["Razer" in d for _, _, d in hw.checagens_usb()] == [True]
    monkeypatch.setattr(hw, "gros", SimpleNamespace(DOCTOR_BREVE=True))
    assert list(hw.checagens_usb()) == []


# ------------------------------------------------------------------ gros-gpu-escolher (sh)

MODALIASES = ("nvidia(pci:v000010DEd00001E02sv*sd*bc03sc*i*, pci:v000010DEd00001F82sv*sd*bc03sc*i*, "
              "pci:v000010DEd00002188sv*sd*bc03sc*i*, pci:v000010DEd00001F99sv000017AAsd00003A43bc03sc*i*)\n")
precisa_sh = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("sh"), reason="precisa de sh (Linux)")


def escolher(tmp_path, placas, cmdline="ro quiet splash", modaliases=MODALIASES):
    sysfs = tmp_path / "sys"
    for i, (ven, dev, classe) in enumerate(placas):
        _placa_falsa(sysfs, f"0000:0{i}:00.0", ven, dev, classe)
    (tmp_path / "cmdline").write_text(cmdline + "\n")
    (tmp_path / "modaliases").write_text(modaliases)
    run = tmp_path / "run"
    env = dict(os.environ, GROS_SYS=str(sysfs), GROS_CMDLINE=str(tmp_path / "cmdline"), GROS_RUN=str(run),
               GROS_MODALIASES=str(tmp_path / "modaliases"))
    r = subprocess.run(["sh", str(ESCOLHER)], env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    dec = dict(l.split("=", 1) for l in (run / "gros" / "gpu-escolha").read_text().splitlines())
    conf = run / "modprobe.d" / "nvidia-graphics-drivers.conf"
    return dec, (conf.read_text() if conf.exists() else None)


@precisa_sh
def test_escolher_gtx1650_fica_com_nvidia(tmp_path):
    dec, conf = escolher(tmp_path, [("8086", "9bc8", "038000"), ("10de", "1f82", "030000"), ("10de", "10fa", "040300")])
    assert (dec["escolha"], dec["origem"], dec["placas"]) == ("nvidia", "automatico", "1f82")
    assert conf is None                                               # vale o arquivo do pacote: nouveau proibido


@precisa_sh
def test_escolher_placa_antiga_libera_nouveau(tmp_path):
    dec, conf = escolher(tmp_path, [("10de", "1c03", "030000")])     # GTX 1060 (Pascal): o driver aberto não aceita
    assert dec["escolha"] == "livre"
    assert "blacklist nvidia\n" in conf and "alias nvidia off" in conf and "blacklist nova_core" in conf
    assert "nouveau" not in conf.split("Escolha:")[1].split("\n", 1)[1]   # nenhuma linha barra o nouveau


@precisa_sh
def test_escolher_pedido_no_boot(tmp_path):
    dec, conf = escolher(tmp_path, [("10de", "1f82", "030000")], cmdline="ro gros.perfil=pc-b gros.video=nenhum")
    assert (dec["escolha"], dec["origem"]) == ("nenhum", "linha-de-comando")
    assert "blacklist nouveau" in conf and "blacklist nvidia_drm" in conf


@precisa_sh
def test_escolher_livre_a_pedido(tmp_path):
    dec, conf = escolher(tmp_path, [("10de", "1f82", "030000")], cmdline="ro gros.video=livre")
    assert dec["escolha"] == "livre" and "blacklist nouveau" not in conf


@precisa_sh
def test_escolher_sem_nvidia_e_sem_lista(tmp_path):
    dec, conf = escolher(tmp_path, [("8086", "0166", "030000")])
    assert dec["escolha"] == "sem-nvidia" and conf is None
    dec, conf = escolher(tmp_path / "b", [("10de", "1f82", "030000")], modaliases="")
    assert dec["escolha"] == "nvidia" and "padrão do pacote" in dec["motivo"] and conf is None


@precisa_sh
def test_escolher_apaga_sobra_de_execucao_anterior(tmp_path):
    escolher(tmp_path, [("10de", "1c03", "030000")])
    assert (tmp_path / "run/modprobe.d/nvidia-graphics-drivers.conf").exists()
    (tmp_path / "cmdline").write_text("ro gros.video=nvidia\n")
    env = dict(os.environ, GROS_SYS=str(tmp_path / "sys"), GROS_CMDLINE=str(tmp_path / "cmdline"),
               GROS_RUN=str(tmp_path / "run"), GROS_MODALIASES=str(tmp_path / "modaliases"))
    subprocess.run(["sh", str(ESCOLHER)], env=env, check=True, capture_output=True)
    assert not (tmp_path / "run/modprobe.d/nvidia-graphics-drivers.conf").exists()


# ------------------------------------------------------------------ entradas extras do GRUB (grub-extras / 12_gros)

FALSO_10_LINUX = r"""#! /bin/sh
# imita a saída do 10_linux da Ubuntu (preâmbulo, entrada simples, submenu)
echo "Found linux image: /boot/vmlinuz-7.0.0-44-generic" >&2
cat <<EOF
if [ "\${recordfail}" != 1 ]; then
  set linux_gfx_mode=keep
fi
export linux_gfx_mode
menuentry 'GROS GNU/Linux' --class gros --class gnu-linux --class gnu --class os \$menuentry_id_option 'gnulinux-simple-4c1e-uuid' {
	recordfail
	load_video
	gfxmode \$linux_gfx_mode
	insmod gzio
	insmod btrfs
	search --no-floppy --fs-uuid --set=root 4c1e-uuid
	linux	/@/boot/vmlinuz-7.0.0-44-generic root=UUID=4c1e-uuid ro rootflags=subvol=@ ${GRUB_CMDLINE_LINUX_DEFAULT}
	initrd	/@/boot/initrd.img-7.0.0-44-generic
}
submenu 'Advanced options for GROS GNU/Linux' \$menuentry_id_option 'gnulinux-advanced-4c1e-uuid' {
	menuentry 'GROS GNU/Linux, with Linux 7.0.0-44-generic' --class gros \$menuentry_id_option 'gnulinux-7.0.0-44-generic-advanced-4c1e-uuid' {
		linux	/@/boot/vmlinuz-7.0.0-44-generic root=UUID=4c1e-uuid ro rootflags=subvol=@ ${GRUB_CMDLINE_LINUX_DEFAULT}
	}
}
EOF
"""


@precisa_sh
def test_grub_extras_driver_livre_so_com_o_driver_da_nvidia(tmp_path):
    """Quem só teve imagem na ISO pela entrada do nouveau precisa da mesma saída no sistema instalado."""
    (tmp_path / "10_linux").write_text(FALSO_10_LINUX)
    (tmp_path / "10_linux").chmod(0o755)
    env = dict(os.environ, GRUB_D=str(tmp_path), GRUB_DISTRIBUTOR="GROS", GRUB_CMDLINE_LINUX_DEFAULT="quiet splash",
               GROS_GPU_ESCOLHER=str(ESCOLHER))
    if not os.access(ESCOLHER, os.X_OK):
        pytest.skip("gpu-escolher sem bit de execução neste sistema de arquivos")
    r = subprocess.run(["sh", str(GRUB_EXTRAS)], env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    ids = re.findall(r"^menuentry '[^']*'.*\$menuentry_id_option '([^']*)' \{$", r.stdout, re.M)
    assert ids == ["gros-simula-pc-b", "gros-baixa-latencia", "gros-driver-livre"]
    livre = re.findall(r"^\tlinux\t(.*)$", r.stdout, re.M)[2]
    assert livre.endswith("quiet splash gros.video=livre "
                          "module_blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm,nvidia_peermem")
    iso = (RAIZ / "iso" / "grub.cfg").read_text(encoding="utf-8")
    assert livre.split("quiet splash ")[1] in iso                    # a mesma saída que o menu da ISO tem


@precisa_sh
def test_grub_extras_clona_a_entrada_padrao(tmp_path):
    (tmp_path / "10_linux").write_text(FALSO_10_LINUX)
    (tmp_path / "10_linux").chmod(0o755)
    env = dict(os.environ, GRUB_D=str(tmp_path), GRUB_DISTRIBUTOR="GROS", GRUB_CMDLINE_LINUX_DEFAULT="quiet splash",
               GROS_GPU_ESCOLHER=str(tmp_path / "nao-instalado"))
    r = subprocess.run(["sh", str(GRUB_EXTRAS)], env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0 and r.stderr == "", r.stderr            # o "Found linux image" não se repete
    entradas = re.findall(r"^menuentry '([^']*)'.*\$menuentry_id_option '([^']*)' \{$", r.stdout, re.M)
    assert entradas == [("GROS — simula PC B (8 GB, 4 CPUs, vídeo da placa-mãe)", "gros-simula-pc-b"),
                        ("GROS — baixa latência (preempt=full)", "gros-baixa-latencia")]
    linux = re.findall(r"^\tlinux\t(.*)$", r.stdout, re.M)
    assert len(linux) == 2
    assert linux[0].startswith("/@/boot/vmlinuz-7.0.0-44-generic root=UUID=4c1e-uuid ro rootflags=subvol=@ quiet splash ")
    assert "mem=8G maxcpus=4 gros.perfil=pc-b gros.video=nenhum" in linux[0]
    assert "module_blacklist=nouveau,nova,nova_core,nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm,nvidia_peermem" in linux[0]
    assert linux[1].endswith("quiet splash preempt=full gros.perfil=baixa-latencia")
    assert "submenu" not in r.stdout and "linux_gfx_mode=keep" not in r.stdout and "gnulinux-simple" not in r.stdout
    assert r.stdout.count("{") == r.stdout.count("}") == 2
    if shutil.which("grub-script-check"):
        chk = subprocess.run(["grub-script-check"], input=r.stdout, capture_output=True, text=True)
        assert chk.returncode == 0, chk.stdout + chk.stderr


@precisa_sh
def test_grub_extras_sem_10_linux_nao_gera_nada(tmp_path):
    r = subprocess.run(["sh", str(GRUB_EXTRAS)], env=dict(os.environ, GRUB_D=str(tmp_path)), capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout == ""


# ------------------------------------------------------------------ pacotes e CLI

def test_control_do_driver_coerente():
    """Os dois nomes do driver são do mesmo ramo, e o módulo assinado vem ANTES do driver no Depends:
    sozinho, o nvidia-driver-*-open deixa o apt escolher qualquer pacote que "forneça" o módulo
    (na simulação de 22/11/2026 ele puxou o kernel da AWS)."""
    c = (RAIZ / "packages/gros-hw-nvidia/control").read_text(encoding="utf-8")
    dep = re.search(r"^Depends:(.*?)(?=^\S)", c, re.S | re.M).group(1)
    mods = re.search(r"linux-modules-nvidia-(\d+)-open-generic", dep)
    drv = re.search(r"nvidia-driver-(\d+)-open", dep)
    assert mods and drv and mods.group(1) == drv.group(1)
    assert mods.start() < drv.start()
    assert "dkms" not in dep


@pytest.mark.skipif(sys.platform == "win32", reason="o gros usa o módulo grp")
def test_cli_hw_gpu_e_doctor(tmp_path):
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "distro.conf").write_text((RAIZ / "distro.conf").read_text(encoding="utf-8"), encoding="utf-8")
    sysfs = tmp_path / "sys"
    sysfs.mkdir()
    env = dict(os.environ, GROS_ETC=str(etc), XDG_CONFIG_HOME=str(tmp_path / "cfg"), GROS_SYS=str(sysfs),
               GROS_RUN=str(tmp_path / "run"), PATH="/usr/bin:/bin")
    env.pop("DISPLAY", None)
    gros = [sys.executable, str(RAIZ / "tools/gros/gros")]
    r = subprocess.run(gros + ["hw", "gpu", "--json", "--nao-gravar"], capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 0, r.stderr
    d = json.loads(r.stdout)
    assert {"placas", "renderizador", "escolha", "secure_boot", "diagnostico"} <= set(d)
    assert d["escolha"]["motor"] in ("ogre2", "ogre") and d["gravado_em"] is None
    r = subprocess.run(gros + ["hw", "gpu", "--motor", "ogre"], capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 0 and "motor ogre" in r.stdout
    assert "GROS_GZ_MOTOR=ogre\n" in (tmp_path / "cfg/gros/gpu.env").read_text()
    r = subprocess.run(gros + ["doctor"], capture_output=True, text=True, env=env, timeout=60)
    assert "Gazebo (render)" in r.stdout and "ogre" in r.stdout.split("Gazebo (render)")[1]
    assert "checagem" not in r.stdout                                  # nenhuma checagem extra quebrou


def test_pacotes_nvidia_com_padrao_que_nao_acha(monkeypatch):
    """dpkg-query sai com 1 se um padrão não acha nada (ex.: nvidia-dkms-*), mas lista o resto."""
    class R:
        returncode = 1
        stdout = ("nvidia-driver-595-open 595.99.02-0ubuntu0.26.04.1 ii \n"
                  "linux-modules-nvidia-595-open-generic 7.0.0-44.44 ii \n"
                  "nvidia-driver-580-open 580.178.04 un \n")
    monkeypatch.setattr(hw.subprocess, "run", lambda *a, **k: R())
    assert hw.pacotes_nvidia() == {"nvidia-driver-595-open": "595.99.02-0ubuntu0.26.04.1",
                                   "linux-modules-nvidia-595-open-generic": "7.0.0-44.44"}


def test_menu_da_iso_tem_saidas_para_a_nvidia():
    """ISO (ADR 0014): entrada do driver livre e o modo seguro barrando também o nvidia."""
    cfg = (RAIZ / "iso" / "grub.cfg").read_text(encoding="utf-8")
    entradas = re.findall(r'^menuentry "([^"]*)" \{\n\s+linux\s+(.*)$', cfg, re.M)
    livre = [l for t, l in entradas if "nouveau" in t]
    seguro = [l for t, l in entradas if "seguro" in t]
    assert len(livre) == 1 and "gros.video=livre" in livre[0] and "module_blacklist=nvidia," in livre[0]
    assert len(seguro) == 1 and "nomodeset" in seguro[0] and "gros.video=nenhum" in seguro[0]
    assert "nvidia_drm" in seguro[0].split("module_blacklist=")[1]
    assert all(l.rstrip().endswith("---") for _, l in entradas)       # o casper corta os parâmetros do instalador ali
    if shutil.which("grub-script-check"):
        chk = subprocess.run(["grub-script-check", str(RAIZ / "iso" / "grub.cfg")], capture_output=True, text=True)
        assert chk.returncode == 0, chk.stdout + chk.stderr


# ------------------------------------------------------------------ remoção completa do driver

DPKG_TUDO = """gros-hw:all ii  gros-hw
gros-hw-nvidia:all ii  gros-hw-nvidia
libnvidia-compute-620:amd64 ii  nvidia-graphics-drivers-620
libnvidia-gl-620:i386 ii  nvidia-graphics-drivers-620
libnvidia-egl-wayland1:amd64 ii  egl-wayland
libnvidia-gl:amd64 un \nlibxnvctrl0:amd64 ii  nvidia-settings
linux-firmware-nvidia-graphics:amd64 ii  linux-firmware-nvidia-graphics
linux-image-7.0.0-56-generic:amd64 ii  linux-signed
linux-modules-nvidia-620-open-7.0.0-56-generic:amd64 ii  linux-restricted-signatures
nvidia-container-toolkit:amd64 ii  nvidia-container-toolkit
nvidia-driver-595-open:amd64 rc  nvidia-graphics-drivers-595
nvidia-kernel-common-620:amd64 iF  nvidia-graphics-drivers-620
nvidia-prime:all ii  nvidia-prime
"""


def test_pacotes_do_driver(monkeypatch):
    """O nvidia-kernel-common (que proíbe o nouveau) tem de ir junto; firmware do nouveau, programa de terceiro
    e a biblioteca que outros programas usam (libxnvctrl0), não."""
    monkeypatch.setattr(hw, "_texto", lambda args, **k: DPKG_TUDO)
    assert hw.pacotes_do_driver() == ["gros-hw-nvidia", "libnvidia-compute-620", "libnvidia-gl-620:i386",
                                      "linux-modules-nvidia-620-open-7.0.0-56-generic", "nvidia-kernel-common-620", "nvidia-prime"]


@pytest.mark.skipif(sys.platform == "win32", reason="o gros usa o módulo grp")
@pytest.mark.parametrize("instalados,esperado", [
    (["gros-hw-nvidia", "nvidia-kernel-common-620"],
     [["purge", "-y", "--", "gros-hw-nvidia", "nvidia-kernel-common-620"], ["remove", "-y", "--", "gros-ros"]]),
    ([], [["remove", "-y", "--", "gros-ros"]]),
])
def test_gros_remove_hw_nvidia_leva_o_driver(monkeypatch, instalados, esperado):
    import argparse
    from importlib.machinery import SourceFileLoader
    spec = importlib.util.spec_from_loader("gros_para_remover", SourceFileLoader("gros_para_remover", str(RAIZ / "tools/gros/gros")))
    gros = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gros)
    hw.registrar(argparse.ArgumentParser().add_subparsers(), gros)
    assert gros.REMOCAO_COMPLETA["gros-hw-nvidia"] is hw.pacotes_do_driver
    feitos = []
    monkeypatch.setitem(gros.REMOCAO_COMPLETA, "gros-hw-nvidia", lambda: instalados)
    monkeypatch.setattr(gros, "root", lambda args: args)
    monkeypatch.setattr(gros, "rodar", lambda args, **k: feitos.append(args) or subprocess.CompletedProcess(args, 0))
    # as perguntas ao apt e ao dpkg desta máquina (cli/apps.py): só o gros-ros está instalado, e nada sai junto
    monkeypatch.setitem(gros.cmd_remove.__globals__, "_instalados", lambda nomes: {n: "0.1.0" for n in nomes if n == "gros-ros"})
    monkeypatch.setitem(gros.cmd_remove.__globals__, "_simular", lambda verbo, nomes: ([], list(nomes), ""))
    gros.cmd_remove(argparse.Namespace(pacotes=["hw-nvidia", "ros"], sim=True))
    assert all("apt-get" in f for f in feitos)
    assert [f[f.index(verbo):] for f, (verbo, *_) in zip(feitos, esperado, strict=True)] == esperado


# ------------------------------------------------------------------ a escolha do motor vale para o modo de vídeo em que foi feita

def test_video_do_boot():
    assert hw.video_do_boot("ro quiet splash gros.perfil=baixa-latencia preempt=full") == "normal"
    assert hw.video_do_boot("ro gros.perfil=pc-b gros.video=nenhum") == "nenhum"
    assert hw.video_do_boot("boot=casper nomodeset gros.video=nenhum") == "nenhum+nomodeset"


def _boot(monkeypatch, tmp_path, linha):
    (tmp_path / "cmdline").write_text(linha + "\n")
    monkeypatch.setattr(hw, "PROC", str(tmp_path))


def test_escolha_de_outro_boot(monkeypatch, tmp_path):
    arq = str(tmp_path / "gpu.env")
    _boot(monkeypatch, tmp_path, "ro gros.perfil=pc-b gros.video=nenhum")
    hw.gravar_escolha({"motor": "ogre2", "software": True}, None, arq)
    assert hw.escolha_de_outro_boot(hw.ler_escolha(arq)) is None         # mesmo boot: vale
    hw.gravar_escolha({"motor": "ogre2", "software": True, "forcado": True}, None, str(tmp_path / "forcado.env"))
    _boot(monkeypatch, tmp_path, "ro quiet splash")
    assert hw.escolha_de_outro_boot(hw.ler_escolha(arq)) == "nenhum"
    assert hw.escolha_de_outro_boot(hw.ler_escolha(str(tmp_path / "forcado.env"))) is None    # --motor continua valendo
    assert hw.escolha_de_outro_boot({"GROS_GZ_MOTOR": "ogre2"}) is None  # arquivo sem o registro do boot: como antes
    monkeypatch.setattr(hw, "arquivo_escolha", lambda: arq)
    monkeypatch.setattr(hw, "placas_de_video", lambda: [])
    linhas = [l for l in hw.checagens_gpu() if l[1] == "Gazebo (render)"]
    assert linhas[0][0] == "aviso" and "gros hw gpu" in linhas[0][2]


# ------------------------------------------------------------------ gancho da ISO: um kernel só, o mais novo do archive

GANCHO_FALSO = r"""
set -euo pipefail
R="$1"; REPO="$2"; EDICAO=full
log() { echo ">> $*"; }
kernel() { mkdir -p "$R/lib/modules/$1" "$R/boot"; : > "$R/lib/modules/$1/modules.dep"; : > "$R/boot/vmlinuz-$1"; : > "$R/boot/initrd.img-$1"; }
apt_instalar() {
    echo "instalar $*" >> "$R/feito"
    case "$*" in linux-generic) kernel 7.0.0-56-generic ;; esac      # o archive de hoje só tem o 56
}
dentro() {
    case "$1 $2" in
        "dpkg-query -W")
            case "$*" in *dkms*) return 1 ;; esac
            printf '%s
' 'ii  linux-generic' 'ii  linux-headers-7.0.0-44' 'ii  linux-image-7.0.0-44-generic'                 'ii  linux-image-7.0.0-56-generic' 'rc  linux-modules-7.0.0-44-generic' 'un  linux-image-unsigned-7.0.0-44-generic'                 'ii  linux-tools-7.0.0-4' 'ii  linux-tools-common' ;;
        "apt-get purge") echo "$*" >> "$R/feito"; rm -f "$R/boot/vmlinuz-7.0.0-44-generic" ;;
        "modinfo -k") if [ "$3" = 7.0.0-56-generic ]; then echo "Canonical Ltd. Kernel Module Signing"; else return 1; fi ;;
    esac
}
mkdir -p "$R/tmp"; kernel 7.0.0-44-generic                          # etapa "sistema" carimbada em novembro
. "$REPO/iso/ganchos/gros-50-nvidia.sh"
"""


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="precisa de bash (Linux)")
def test_gancho_da_iso_retomada_com_archive_mais_novo(tmp_path):
    """Achado de 22/12/2026: a Full parada na etapa "sistema" com o kernel 44 não recebia módulo para ele, e a ISO caía."""
    repo, raiz = tmp_path / "repo", tmp_path / "root"
    (repo / "iso/ganchos").mkdir(parents=True)
    (repo / "dist").mkdir()
    raiz.mkdir()
    for f in ("iso/pacotes-live.txt", "iso/ganchos/gros-50-nvidia.sh"):
        shutil.copy(RAIZ / f, repo / f)
    for p in ("gros-hw", "gros-hw-nvidia"):
        (repo / "dist" / f"{p}_0.1.0_all.deb").write_text("")
    r = subprocess.run(["bash", "-c", GANCHO_FALSO, "gancho", str(raiz), str(repo)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (raiz / "feito").read_text().splitlines() == [
        "instalar linux-generic",
        "apt-get purge -y -q linux-headers-7.0.0-44 linux-image-7.0.0-44-generic linux-modules-7.0.0-44-generic",
        "instalar /tmp/gros-hw_0.1.0_all.deb /tmp/gros-hw-nvidia_0.1.0_all.deb"]
    assert [p.name for p in (raiz / "lib/modules").iterdir()] == ["7.0.0-56-generic"]
    assert sorted(p.name for p in (raiz / "boot").iterdir()) == ["initrd.img-7.0.0-56-generic", "vmlinuz-7.0.0-56-generic"]
