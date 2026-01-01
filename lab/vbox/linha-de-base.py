#!/usr/bin/env python3
"""Monta uma VM com o Kubuntu 26.04 de fábrica, nos tamanhos das nossas, e mede o que o GROS tem de bater (plano 7.7 e
Fase 0; ADR 0026).

    python lab/vbox/linha-de-base.py --saida PASTA [--perfil a-fraco] [--ram MB] [--cpus N] [--vm NOME] [--manter]
                                     [--espelho URL] [--sem-ros]

Parte da imagem de nuvem oficial (sha256 conferido), instala nela o kubuntu-desktop com tudo o que ele recomenda (snapd e o
Firefox em snap inclusive), troca o kernel de servidor pelo comum, tira o que só servidor tem e põe o ROS 2 pela
documentação oficial. Depois mede como o medir.py mede o GROS: mesmo programa, mesma espera, login automático, --boots boots.

Grava PASTA/kubuntu-<perfil>-<data>.json, o boot do meio. Para virar referência, copie-o para docs/bench/ e aponte em
docs/bench/aceitos.json. Nada do GROS entra nesta VM. O contrato do resultado.json é o do lab/noite.ini.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import shutil
import statistics
import struct
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import medir
import vm as virtualbox
from roteiro import LAB, VM, Parou, Roteiro, vm

FONTE = "https://cloud-images.ubuntu.com/releases/26.04/release"
IMAGEM = "ubuntu-26.04-server-cloudimg-amd64"
ESPELHO = "http://archive.ubuntu.com/ubuntu/"
QEMU = Path(VM[1]).parent.name == "qemu"
# `openssl passwd -6` da senha de teste do laboratório (medir.SENHA)
HASH = "$6$grosLab$p52NS7ZL5KI6ztkdOk7cTsgy3BPHScXvGdb/6wILfpA/XtRQzxcujWOhn1UoiR0E473TSOV8QXgFmmVG7cMnB1"

SEMENTE = """#cloud-config
hostname: kubuntu-vm
locale: pt_BR.UTF-8
timezone: America/Sao_Paulo
keyboard: {{layout: br}}
users:
  - {{name: {usuario}, gecos: Teste, groups: [adm, sudo, video, render, plugdev], shell: /bin/bash, lock_passwd: false, passwd: "{hash}"}}
ssh_pwauth: false
apt: {{primary: [{{arches: [default], uri: "{espelho}"}}]}}
output: {{all: ">> /var/log/cloud-init-output.log"}}
no_ssh_fingerprints: true
ssh: {{emit_keys_to_console: false}}
"""

# o console é o mesmo que o instalar-iso.py põe no GROS instalado: o que muda entre os dois é só a distro
GRUB = r"""GRUB_CMDLINE_LINUX_DEFAULT="quiet splash"
GRUB_CMDLINE_LINUX="console=tty0 console=ttyS0,115200"
GRUB_TERMINAL_INPUT="console serial"
GRUB_TERMINAL_OUTPUT="gfxterm serial"
GRUB_SERIAL_COMMAND="serial --unit=0 --speed=115200"
GRUB_TIMEOUT_STYLE=menu
GRUB_TIMEOUT=8
"""
DE_SERVIDOR = ("ubuntu-server ubuntu-server-minimal cloud-init cloud-init-base cloud-guest-utils cloud-initramfs-copymods "
               "cloud-initramfs-dyn-netconf landscape-common lxd-agent-loader lxd-installer multipath-tools open-iscsi "
               "openssh-server networkd-dispatcher needrestart linux-virtual linux-image-virtual linux-headers-virtual")


# ------------------------------------------------------------------ a semente do cloud-init

def iso_semente(arquivos: dict[str, bytes]) -> bytes:
    """Uma ISO 9660 mínima, de rótulo "cidata", com os arquivos na raiz: o Windows não tem programa que faça uma."""
    S = 2048
    ambos = lambda n, f: struct.pack("<" + f, n) + struct.pack(">" + f, n)      # noqa: E731 - o formato repete nos dois sentidos
    enche = lambda b: b + bytes(-len(b) % S)                                     # noqa: E731

    def registro(nome: bytes, setor: int, tamanho: int, pasta: bool) -> bytes:
        corpo = b"\0" + ambos(setor, "I") + ambos(tamanho, "I") + bytes([126, 12, 22, 0, 0, 0, 0]) + bytes([2 if pasta else 0]) + \
            b"\0\0" + ambos(1, "H") + bytes([len(nome)]) + nome
        corpo += bytes((len(corpo) + 1) % 2)
        return bytes([len(corpo) + 1]) + corpo

    RAIZ = 20                                       # 16 descritor, 17 fim dos descritores, 18 e 19 tabelas de caminho
    setor, itens, dados = RAIZ + 1, b"", b""
    for nome, conteudo in sorted(arquivos.items()):
        itens += registro(nome.upper().encode() + b".;1", setor, len(conteudo), False)     # o Linux lê como "user-data"
        dados += enche(conteudo)
        setor += len(enche(conteudo)) // S
    raiz = registro(b"\0", RAIZ, S, True) + registro(b"\1", RAIZ, S, True) + itens
    agora = b"2026122200000000\0"
    descritor = (b"\1CD001\1\0" + b" " * 32 + b"CIDATA".ljust(32) + bytes(8) + ambos(setor, "I") + bytes(32) + ambos(1, "H") * 2 +
                 ambos(S, "H") + ambos(10, "I") + struct.pack("<II", 18, 0) + struct.pack(">II", 19, 0) +
                 registro(b"\0", RAIZ, S, True) + b" " * (128 * 4 + 37 * 3) + agora * 2 + b"0" * 16 + b"\0" + b"0" * 16 + b"\0" + b"\1\0")
    return (bytes(16 * S) + enche(descritor) + enche(b"\xffCD001\1") + enche(b"\1\0" + struct.pack("<IH", RAIZ, 1) + b"\0\0") +
            enche(b"\1\0" + struct.pack(">IH", RAIZ, 1) + b"\0\0") + enche(raiz) + dados)


# ------------------------------------------------------------------ a VM

def baixar(arq: str) -> Path:
    """O arquivo da Canonical em GROS_LAB/imagens, com o sha256 da lista oficial conferido a cada uso."""
    lista = urllib.request.urlopen(f"{FONTE}/SHA256SUMS", timeout=60).read().decode()
    soma = next((x.split()[0] for x in lista.splitlines() if x.split()[1:] == [f"*{arq}"]), None)
    if not soma:
        raise Parou(f"{arq} não está na lista de {FONTE}")
    destino = LAB / "imagens" / arq
    destino.parent.mkdir(parents=True, exist_ok=True)

    def certo() -> bool:
        if not destino.exists():
            return False
        with open(destino, "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest() == soma
    if not certo():
        with urllib.request.urlopen(f"{FONTE}/{arq}", timeout=60) as de, open(destino, "wb") as para:
            shutil.copyfileobj(de, para, 1 << 20)
        if not certo():
            raise Parou(f"{arq} chegou diferente do sha256 oficial")
    return destino


def rodar(*args: str) -> None:
    x = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if x.returncode:
        raise Parou(f"{Path(args[0]).name} {args[1]}: {(x.stderr or x.stdout).strip()[-600:]}")


def por_disco(nome: str, disco_gb: int) -> None:
    """Troca o disco vazio que o vm.py criou pela imagem de nuvem, no tamanho do perfil."""
    d = LAB / "vms" / f"gros-lab-{nome}"
    if QEMU:
        shutil.copyfile(baixar(f"{IMAGEM}.img"), d / "disco.qcow2")
        return rodar("qemu-img", "resize", "-q", str(d / "disco.qcow2"), f"{disco_gb}G")
    vb = virtualbox.vb
    n = f"gros-lab-{nome}"
    velho, novo = d / f"{n}.vdi", d / f"{n}-nuvem.vdi"
    ligar = ("storageattach", n, "--storagectl", "SATA", "--port", "0")
    vb("clonemedium", "disk", str(baixar(f"{IMAGEM}.vmdk")), str(novo), "--format", "VDI")
    vb("modifymedium", "disk", str(novo), "--resize", str(disco_gb * 1024))
    vb(*ligar, "--medium", "none")
    vb("closemedium", "disk", str(velho), "--delete")
    vb(*ligar, "--type", "hdd", "--medium", str(novo), "--nonrotational", "on", "--discard", "on")


def criar(r: Roteiro, a) -> None:
    p = virtualbox.perfil(a.perfil)
    vm("destruir", r.nome, checar=False)
    semente = r.pasta / "semente.iso"
    texto = SEMENTE.format(usuario=medir.USUARIO, hash=HASH, espelho=a.espelho)
    semente.write_bytes(iso_semente({"user-data": texto.encode(), "meta-data": b"instance-id: gros-kubuntu-1\n"}))
    args = ["criar", r.nome, "--perfil", a.perfil, "--iso", str(semente)]
    for opcao in ("ram", "cpus"):
        if getattr(a, opcao):
            args += [f"--{opcao}", str(getattr(a, opcao))]
    r.marco(vm(*args).stdout)
    por_disco(r.nome, int(p["disco_gb"]))
    vm("ligar", r.nome)
    r.entrar_pela_serial(medir.USUARIO, medir.SENHA, 600)


def instalar(r: Roteiro, sem_ros: bool) -> None:
    apt = "DEBIAN_FRONTEND=noninteractive apt-get -y -q -o Dpkg::Options::=--force-confold"

    def passo(oque: str, comando: str, tempo: float) -> None:
        medir.exigir(r, oque, medir.raiz(f"( {comando} ) > /var/log/laboratorio.log 2>&1 || {{ tail -40 /var/log/laboratorio.log; exit 1; }}"),
                     tempo)
        r.marco(oque)
    passo("cloud-init terminou", "cloud-init status --wait; test -e /var/lib/cloud/instance/boot-finished", 600)
    # como no PC: o apt automático do Ubuntu não pode disputar a trava com este
    passo("lista de pacotes", f"systemctl stop unattended-upgrades apt-daily.timer apt-daily-upgrade.timer; {apt} update", 600)
    passo("kernel comum e kubuntu-desktop", f"{apt} install linux-generic kubuntu-desktop", 3600)
    passo("coisas de servidor tiradas", f"{apt} purge $(dpkg-query -W -f='${{Package}}\\n' {DE_SERVIDOR} 2>/dev/null)", 900)
    if not sem_ros:         # docs.ros.org/en/lyrical/Installation/Ubuntu-Install-Debs.html
        passo("ROS 2 Lyrical pela documentação oficial", "set -e; . /etc/os-release; "
              "v=$(curl -fsSLI -o /dev/null -w '%{url_effective}' https://github.com/ros-infrastructure/ros-apt-source/releases/latest); "
              "v=${v##*/}; curl -fsSL -o /tmp/ros2-apt-source.deb https://github.com/ros-infrastructure/ros-apt-source/releases/"
              "download/$v/ros2-apt-source_$v.${VERSION_CODENAME}_all.deb; dpkg -i /tmp/ros2-apt-source.deb; "
              f"{apt} update; {apt} install ros-lyrical-desktop", 3600)
    rede = "network: {version: 2, renderer: NetworkManager}"
    passo("rede e GRUB como no Kubuntu instalado", "set -e; rm -f /etc/netplan/*.yaml /etc/default/grub.d/*; "
          f"echo '{rede}' > /etc/netplan/01-network-manager-all.yaml; chmod 600 /etc/netplan/01-network-manager-all.yaml; "
          # a rede da imagem de nuvem, sem placa para cuidar, segura o fim do boot (e o systemd-analyze não responde)
          "systemctl disable systemd-networkd.service systemd-networkd.socket systemd-networkd-wait-online.service; "
          f"printf '%s' '{GRUB}' > /etc/default/grub.d/95-laboratorio.cfg; update-grub; systemctl set-default graphical.target", 300)
    medir.entrar_sozinho(r)
    r.linhas += ["", "```", r.sh("cat /etc/os-release | head -4; uname -r; snap list; dpkg -l | grep -c ^ii; df -h /", 60)[1], "```"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vm", default="kubuntu")
    ap.add_argument("--saida", required=True)
    ap.add_argument("--perfil", choices=tuple(medir.NIVEIS), default="a-fraco")
    ap.add_argument("--ram", type=int)
    ap.add_argument("--cpus", type=int)
    ap.add_argument("--boots", type=int, default=3)
    ap.add_argument("--espera", type=float, default=60, help="a mesma do medir.py")
    ap.add_argument("--espelho", default=ESPELHO, help="servidor de pacotes do Ubuntu")
    ap.add_argument("--sem-ros", action="store_true", help="não instala o ROS: ele não deixa nada rodando e não muda a RAM parada")
    ap.add_argument("--manter", action="store_true", help="não destrói a VM no fim")
    a = ap.parse_args()
    inicio, numeros, falha = dt.datetime.now(), {"perfil": a.perfil, "sistema": "kubuntu"}, ""
    r = medir.abrir(f"Linha de base: Kubuntu 26.04 no tamanho da {a.perfil}", a.vm, a.saida)
    try:
        criar(r, a)
        instalar(r, a.sem_ros)
        # o primeiro login monta índices, o snapd termina de se instalar: não é o dia a dia de ninguém
        medir.boot(r, 600)
        if not r.esperar_plasma(medir.USUARIO, 300):
            raise Parou("a área de trabalho do Kubuntu não subiu")
        r.sh(medir.raiz("snap wait system seed.loaded"), 300)
        time.sleep(a.espera)
        r.captura("primeiro-login")
        numeros.update(medir.boots_parados(r, a.boots, a.espera, {"modo": "normal", "perfil_boot": "normal"}, modo_ros=False))
        ram = [d["resultados"]["ram_ociosa_mb"] for d in (json.loads(x.read_text(encoding="utf-8")) for x in r.pasta.glob("ocioso-*.json"))]
        meio = next(x for x in sorted(r.pasta.glob("ocioso-*.json"))
                    if json.loads(x.read_text(encoding="utf-8"))["resultados"]["ram_ociosa_mb"] == statistics.median_low(ram))
        shutil.copyfile(meio, r.pasta / f"kubuntu-{a.perfil}-{inicio:%Y-%m-%d}.json")
    except (Parou, RuntimeError, ValueError, KeyError, OSError) as e:
        r.marco(f"interrompido: {e}")
        r.captura("interrompido")
        falha = str(e)[:600]
    finally:
        r.captura("final")
        cod = medir.entregar(r, "linha-de-base", inicio, IMAGEM, numeros, falha)
        if not a.manter:
            vm("destruir", r.nome, checar=False)
    return cod


if __name__ == "__main__":
    sys.exit(main())
