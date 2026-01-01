#!/usr/bin/env python3
"""Forja do GROS no VirtualBox (PC A, Windows) — a VM Linux onde a ISO é montada.

    python lab/vbox/forja.py criar      # baixa a imagem de nuvem do Ubuntu 26.04 e cria a VM "gros-forja"
    python lab/vbox/forja.py ligar      # liga sem janela e espera o SSH
    python lab/vbox/forja.py preparar   # ferramentas, ROS, memória de troca e pastas (forja/preparar-vm.sh)
    python lab/vbox/forja.py desligar   # desliga com ACPI (espera até 2 min)
    python lab/vbox/forja.py pausar [MOTIVO]   # janela para testar uma VM: congela a forja e devolve a RAM dela
    python lab/vbox/forja.py retomar    # fim da janela: descongela, acerta o relógio e libera quem esperava
    python lab/vbox/forja.py estado
    python lab/vbox/forja.py ssh [comando...]

Tudo fica em GROS_LAB (padrão D:/gros-lab): disco da VM, chave SSH do laboratório, semente do cloud-init.
A VM só enxerga a rede (NAT) e o próprio disco virtual: nada do Windows é montado dentro dela.
Precisa de: VirtualBox 7.x, Python 3 e `pip install pycdlib` (para gravar a semente do cloud-init).
"""
from __future__ import annotations

import configparser
import hashlib
import io
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

LAB = Path(os.environ.get("GROS_LAB", "D:/gros-lab"))
VM = os.environ.get("GROS_FORJA_VM", "gros-forja")
_cp = configparser.ConfigParser(inline_comment_prefixes=("#",))
_cp.read(Path(__file__).resolve().parents[1] / "lab.conf", encoding="utf-8")
TAMANHO = _cp["forja"]                                      # RAM e CPUs valem a cada ligada; o disco, só ao criar
RAM_MB = int(os.environ.get("GROS_FORJA_RAM") or TAMANHO.getint("ram_gb") * 1024)
CPUS = int(os.environ.get("GROS_FORJA_CPUS") or TAMANHO["vcpus"])
DISCO_GB = int(os.environ.get("GROS_FORJA_DISCO") or TAMANHO["disco_gb"])
PORTA_SSH = int(os.environ.get("GROS_FORJA_SSH", "2222"))
IMAGEM_URL = "https://cloud-images.ubuntu.com/releases/resolute/release/"
IMAGEM = "ubuntu-26.04-server-cloudimg-amd64.vmdk"
CHAVE = LAB / "chaves" / "forja_ed25519"
JANELA = LAB / "janela-vm"      # enquanto existir, o forja.sh de todo mundo espera (ver esperar_janela lá)

PACOTES = """git make python3 python3-pytest python3-pil lintian fakeroot dpkg-dev debhelper devscripts
debootstrap ubuntu-keyring squashfs-tools xorriso mtools dosfstools qemu-utils jq curl ca-certificates
tmux rsync zstd gnupg shellcheck librsvg2-bin imagemagick fonts-inter fonts-jetbrains-mono""".split()


def vbox() -> str:
    for c in (os.environ.get("VBOXMANAGE", ""), r"C:\Program Files\Oracle\VirtualBox\VBoxManage.exe",
              shutil.which("VBoxManage") or ""):
        if c and Path(c).exists():
            return c
    sys.exit("não achei o VBoxManage (instale o VirtualBox 7.x)")


def vb(*args: str, checar: bool = True) -> str:
    r = subprocess.run([vbox(), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if checar and r.returncode != 0:
        sys.exit(f"VBoxManage {' '.join(args)}\n{r.stderr.strip()}")
    return r.stdout


def existe() -> bool:
    return f'"{VM}"' in vb("list", "vms")


def estado() -> str:
    if not existe():
        return "inexistente"
    for linha in vb("showvminfo", VM, "--machinereadable").splitlines():
        if linha.startswith("VMState="):
            return linha.split("=", 1)[1].strip('"')
    return "?"


def baixar_imagem() -> Path:
    destino = LAB / "downloads" / IMAGEM
    destino.parent.mkdir(parents=True, exist_ok=True)
    somas = urllib.request.urlopen(IMAGEM_URL + "SHA256SUMS", timeout=60).read().decode()
    esperado = next(l.split()[0] for l in somas.splitlines() if l.endswith(IMAGEM))
    if not destino.exists() or sha256(destino) != esperado:
        print(f">> baixando {IMAGEM}")
        urllib.request.urlretrieve(IMAGEM_URL + IMAGEM, destino)
        if sha256(destino) != esperado:
            sys.exit("a imagem baixada não bate com o SHA256SUMS")
    print(f"   imagem conferida: {esperado[:16]}…")
    return destino


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def semente(pasta: Path) -> Path:
    """ISO 'cidata' do cloud-init (NoCloud): usuário gros só com a chave do laboratório."""
    import pycdlib  # noqa: PLC0415

    if not CHAVE.exists():
        CHAVE.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "gros-lab-forja", "-f", str(CHAVE)], check=True)
    pub = CHAVE.with_suffix(".pub").read_text().strip()
    user_data = f"""#cloud-config
hostname: forja
timezone: America/Sao_Paulo
users:
  - name: gros
    gecos: Forja do GROS
    groups: [sudo, adm, kvm]
    shell: /bin/bash
    sudo: "ALL=(ALL) NOPASSWD:ALL"
    lock_passwd: true
    ssh_authorized_keys: ["{pub}"]
ssh_pwauth: false
growpart: {{mode: auto, devices: ["/"]}}
package_update: true
packages: [{", ".join(PACOTES)}]
runcmd:
  - [mkdir, -p, /srv/gros-lab/iso, /srv/gros-lab/chroots]
  - [chown, -R, "gros:gros", /srv/gros-lab]
  - [sh, -c, "git config --system init.defaultBranch main"]
  - [touch, /var/lib/gros-forja-pronta]
"""
    meta = f"instance-id: {VM}-1\nlocal-hostname: forja\n"
    iso = pycdlib.PyCdlib()
    iso.new(interchange_level=3, joliet=3, rock_ridge="1.09", vol_ident="cidata")
    for nome, dados in (("user-data", user_data), ("meta-data", meta)):
        b = dados.encode()
        iso.add_fp(io.BytesIO(b), len(b), f"/{nome.upper().replace('-', '')}.;1",
                   rr_name=nome, joliet_path=f"/{nome}")
    saida = pasta / "semente.iso"
    iso.write(str(saida))
    iso.close()
    return saida


def criar() -> None:
    if existe():
        sys.exit(f"a VM {VM} já existe (estado: {estado()})")
    pasta = LAB / "vms" / VM
    pasta.mkdir(parents=True, exist_ok=True)
    img = baixar_imagem()
    vdi = pasta / f"{VM}.vdi"
    if not vdi.exists():
        print(">> convertendo para VDI e aumentando o disco")
        vb("clonemedium", "disk", str(img), str(vdi), "--format", "VDI")
        vb("modifymedium", "disk", str(vdi), "--resize", str(DISCO_GB * 1024))
    iso = semente(pasta)
    print(f">> criando a VM {VM}: {CPUS} vCPU, {RAM_MB} MB, {DISCO_GB} GB")
    vb("createvm", "--name", VM, "--ostype", "Ubuntu_64", "--basefolder", str(LAB / "vms"), "--register")
    vb("modifyvm", VM, "--memory", str(RAM_MB), "--cpus", str(CPUS), "--ioapic", "on", "--pae", "on",
       "--paravirtprovider", "kvm", "--graphicscontroller", "vmsvga", "--vram", "16", "--audio-enabled", "off",
       "--usb-ohci", "off", "--nic1", "nat", "--natpf1", f"ssh,tcp,127.0.0.1,{PORTA_SSH},,22",
       "--uart1", "0x3F8", "4", "--uart-mode1", "file", str(pasta / "serial.log"), "--rtc-use-utc", "on")
    vb("storagectl", VM, "--name", "SATA", "--add", "sata", "--controller", "IntelAhci", "--portcount", "2",
       "--hostiocache", "on")
    vb("storageattach", VM, "--storagectl", "SATA", "--port", "0", "--type", "hdd", "--medium", str(vdi),
       "--nonrotational", "on", "--discard", "on")
    vb("storageattach", VM, "--storagectl", "SATA", "--port", "1", "--type", "dvddrive", "--medium", str(iso))
    print("   criada. Agora: python lab/vbox/forja.py ligar  e depois  python lab/vbox/forja.py preparar")


def ssh_args() -> list[str]:
    return ["ssh", "-i", str(CHAVE), "-p", str(PORTA_SSH), "-o", "StrictHostKeyChecking=no",
            "-o", f"UserKnownHostsFile={LAB / 'chaves' / 'known_hosts'}", "-o", "ConnectTimeout=5",
            "-o", "ServerAliveInterval=30", "-o", "LogLevel=ERROR", "gros@127.0.0.1"]


def ligar() -> None:
    for _ in range(150):                            # congelamento interrompido: o VirtualBox ainda termina de guardar
        if estado() != "saving":
            break
        time.sleep(2)
    if estado() in ("poweroff", "aborted"):         # guardada em disco ("saved") ela não aceita mudança
        # prioridade baixa: o Gustavo usa o PC ao mesmo tempo
        vb("modifyvm", VM, "--cpus", str(CPUS), "--memory", str(RAM_MB), "--vm-process-priority", "low")
    if estado() != "running":
        vb("startvm", VM, "--type", "headless")
    print(">> esperando o SSH e o cloud-init", end="", flush=True)
    for _ in range(180):
        r = subprocess.run(ssh_args() + ["test -e /var/lib/gros-forja-pronta && echo PRONTA"],
                           capture_output=True, text=True)
        if "PRONTA" in r.stdout:
            print("\n   forja pronta:", subprocess.run(ssh_args() + ["uname -r; nproc; free -g | awk '/Mem/{print $2\" GB\"}'"],
                                                       capture_output=True, text=True).stdout.replace("\n", " · "))
            return
        print(".", end="", flush=True)
        time.sleep(10)
    sys.exit("\na forja não ficou pronta em 30 min — veja o serial.log da VM")


def desligar() -> None:
    if estado() != "running":
        print("já está desligada")
        return
    vb("controlvm", VM, "acpipowerbutton")
    for _ in range(60):
        time.sleep(2)
        if estado() != "running":
            print("desligada")
            return
    vb("controlvm", VM, "poweroff")
    print("desligada à força (ACPI não respondeu em 2 min)")


def pausar(motivo: str, espera_min: int = 15) -> None:
    """Guarda a forja em disco para a RAM dela servir a uma VM de teste. O que roda dentro dela congela e continua
    depois; quem está testando agora ganha alguns minutos para terminar, e quem chega espera no forja.sh."""
    antes = JANELA.read_text(encoding="utf-8") if JANELA.exists() else None
    JANELA.write_text(motivo, encoding="utf-8")
    try:
        congelar(motivo, espera_min)
    except BaseException:                           # Ctrl+C inclusive: sem congelar, ninguém pode ficar esperando
        JANELA.unlink(missing_ok=True)
        if antes is not None or guardada():         # já era a janela de outra pessoa, ou a forja congelou mesmo assim
            JANELA.write_text(antes or motivo, encoding="utf-8")
        raise
    print(f"forja congelada ({estado()}); para voltar: python lab/vbox/forja.py retomar")


def guardada() -> bool:
    try:
        return estado() in ("saving", "saved")
    except SystemExit:                              # o VirtualBox não responde
        return False


def congelar(motivo: str, espera_min: int) -> None:
    if estado() == "running":
        print(f">> janela aberta ({motivo}); espero até {espera_min} min quem está testando terminar", flush=True)
        travas = "/tmp/gros-vaga.* /srv/gros-lab/pesado.lock* /srv/gros-lab/sim.lock"
        subprocess.run(ssh_args() + [f"fim=$(($(date +%s) + {espera_min * 60})); for t in {travas}; do [ -e $t ] || continue; "
                                     "falta=$((fim - $(date +%s))); [ $falta -gt 0 ] || falta=1; "
                                     "sudo /usr/bin/flock -w $falta $t true || echo \"   sigo mesmo com $t ocupada: congela e continua depois\"; done; sync"])
        vb("controlvm", VM, "savestate")


def retomar() -> None:
    ligar()
    # o relógio da VM ficou parado na hora do congelamento
    subprocess.run(ssh_args() + ["sudo chronyc makestep >/dev/null 2>&1 || sudo systemctl restart systemd-timesyncd; date"])
    JANELA.unlink(missing_ok=True)
    print("janela fechada")


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "estado"
    if cmd == "criar":
        criar()
    elif cmd == "ligar":
        ligar()
    elif cmd == "preparar":
        receita = Path(__file__).resolve().parents[2] / "forja" / "preparar-vm.sh"
        sys.exit(subprocess.run(ssh_args() + ["bash", "-s"], input=receita.read_bytes()).returncode)
    elif cmd == "desligar":
        desligar()
    elif cmd == "pausar":
        pausar(" ".join(sys.argv[2:]) or "teste em VM")
    elif cmd == "retomar":
        retomar()
    elif cmd == "estado":
        print(estado() + (f" (janela de VM aberta: {JANELA.read_text(encoding='utf-8')})" if JANELA.exists() else ""))
    elif cmd == "ssh":
        sys.exit(subprocess.call(ssh_args() + sys.argv[2:]))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
