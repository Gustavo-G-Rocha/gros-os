#!/usr/bin/env python3
"""Teste de boot de uma ISO do GROS em VM VirtualBox, sem janela (plano 9.5.3 e 11 "Boot em VM").

    python lab/vbox/testar-iso.py ISO [--firmware uefi|bios] [--secureboot] [--perfil a-normal] [--ram MB]
                                      [--nome NOME] [--manter] [--tempo-desktop S]

O que faz: cria a VM gros-lab-<nome>, dá boot na ISO, escolhe no GRUB (pela serial) a entrada de
diagnóstico (tecla D: console na serial), entra como "gros" pela serial, roda as checagens, espera o
Plasma subir e tira capturas. Relatório em GROS_LAB/relatorios/<data>-<nome>/relatorio.md.
Sai com código 0 só se todas as checagens obrigatórias passarem.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from roteiro import Parou, Roteiro, criar_vm, opcoes, vm

# estado do dpkg: "dpkg -s" dá 0 também para pacote removido com config ("rc")
AUSENTE = "! dpkg-query -W -f='${Status}\\n' %s 2>/dev/null | grep -q 'ok installed'"
PRESENTE = "dpkg-query -W -f='${Package} ${Version} ${Status}\\n' %s"

# (descrição, comando, obrigatória?)
COMUNS = [
    ("kernel e cmdline", "uname -r; cat /proc/cmdline", True),
    ("idioma pt-BR", "locale | grep 'LANG=pt_BR.UTF-8'", True),
    ("teclado ABNT2", "grep 'XKBLAYOUT=\"br\"' /etc/default/keyboard", True),
    ("fuso São Paulo", "readlink /etc/localtime | grep Sao_Paulo", True),
    ("sem snapd, ModemManager e brltty", AUSENTE % "snapd modemmanager brltty", True),
    ("zram ativo", "swapon --show | grep zram", True),
    ("gros doctor", "gros doctor", True),
    ("firmware e Secure Boot", "test -d /sys/firmware/efi && echo UEFI || echo BIOS; "
     "mokutil --sb-state 2>/dev/null || journalctl -k -b --no-pager -q | grep -i -m1 'secure boot'; true", False),
    ("CPU (AVX2?)", "grep -m1 'model name' /proc/cpuinfo; "
     "grep -qw avx2 /proc/cpuinfo && echo 'COM avx2' || echo 'SEM avx2'", False),
    ("um kernel só, com módulos e initramfs", "ls /boot /lib/modules; for i in /boot/initrd.img-*; do k=${i#/boot/initrd.img-}; "
     "test -e /boot/vmlinuz-$k && test -d /lib/modules/$k || { echo \"initramfs órfão: $k\"; exit 1; }; done", True),
]
FORNECEDOR = [
    ("ROS 2 Lyrical", "test -x /opt/ros/lyrical/bin/ros2 && " + PRESENTE % "ros-lyrical-desktop", True),
    ("Claude Code", "claude --version", True),
    ("Firefox da Mozilla", "firefox --version", True),
    ("repositórios de fornecedor ligados", "gros repos estado", True),
]
AO_VIVO = [
    ("sessão ao vivo (casper)", "grep -o boot=casper /proc/cmdline", True),
    ("sessão ao vivo: agente no nível 1 e sem Remote Control", "grep -x 1 /etc/gros/agent.level && ! sudo test -e /etc/sudoers.d/gros-agent && "
     "! systemctl --user -q is-active gros-remote.service && ! systemctl --user -q is-active gros-remote.path", True),
    ("grupos do usuário ao vivo", "id -nG | tr ' ' '\\n' | sort | grep -cxE 'dialout|plugdev|video|render|kvm' | grep -x 5", True),
]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    opcoes(ap)
    ap.add_argument("--tempo-desktop", type=float, default=900)
    a = ap.parse_args()
    iso = Path(a.iso).resolve()
    r = Roteiro(f"Teste de boot — {iso.name}", a.nome or f"iso-{a.firmware}{'-sb' if a.secureboot else ''}-{a.perfil}")
    try:
        criar_vm(r, iso, a)
        r.boot_ao_vivo()
        r.checar(AO_VIVO + COMUNS + ([] if "sem-fornecedor" in iso.name else FORNECEDOR))
        if r.esperar_plasma("gros", a.tempo_desktop):
            time.sleep(45)          # deixa o painel, o papel de parede e a tela de boas-vindas desenharem
            r.captura("area-de-trabalho")
        else:
            r.anotar("área de trabalho", False, r.sh("journalctl -b --no-pager -u sddm -q | tail -60; "
                     "journalctl -b --no-pager --user -q | tail -60")[1])
        r.checar([
            ("unidades com falha", "test -z \"$(systemctl --failed --no-legend --plain | tee /dev/stderr)\"", True),
            ("erros do boot", "journalctl -b --no-pager -p err -q | tail -40", False),
            ("memória e maiores processos", "free -m; ps -eo rss,comm --sort=-rss | head -15", False),
            ("tempo de boot", "systemd-analyze; systemd-analyze blame --no-pager | head -12", False),
        ])
    except Parou as e:
        r.marco(f"interrompido: {e}")
        r.ok = False
    finally:
        r.captura("final")
        r.relatorio()
        if not a.manter:
            vm("destruir", r.nome, checar=False)
    return 0 if r.ok else 1


if __name__ == "__main__":
    sys.exit(main())
