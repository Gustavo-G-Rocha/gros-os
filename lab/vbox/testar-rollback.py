#!/usr/bin/env python3
"""Quebra de propósito um GROS instalado em VM e volta pelo menu do GRUB (plano 11 "Rollback" e critério 4 do
Portão de Instalação Real: pacote ruim, /etc corrompido, boot quebrado).

    python lab/vbox/instalar-iso.py ISO --nome inst --manter     # primeiro: a VM instalada
    python lab/vbox/testar-rollback.py inst [--casos pacote,etc,boot] [--manter]

Cada caso: tira um snapshot, quebra, reinicia e confirma que o sistema não sobe; escolhe o snapshot no menu
"Snapshots do GROS" como uma pessoa faria (seta e Enter), entra, roda "gros snapshot undo" e confere que o boot
normal voltou, com a pasta pessoal intacta.
"""
from __future__ import annotations

import argparse
import importlib.util
import re
import sys
import time
from pathlib import Path

from roteiro import Parou, Roteiro, vm

_spec = importlib.util.spec_from_file_location("instalar_iso", Path(__file__).with_name("instalar-iso.py"))
instalar_iso = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(instalar_iso)
USUARIO, SENHA = instalar_iso.USUARIO, instalar_iso.SENHA

# caso -> (descrição do snapshot, como quebrar, como saber que voltou)
CASOS = {
    # um pacote cujo pós-instalação apaga a biblioteca do systemd: o próximo boot não passa do init
    "pacote": ("antes do pacote ruim",
               "set -e; d=$(mktemp -d); mkdir -p $d/DEBIAN; printf 'Package: gros-teste-ruim\\nVersion: 1\\nArchitecture: all\\n"
               "Maintainer: laboratorio\\nDescription: quebra o sistema de proposito\\n' > $d/DEBIAN/control; "
               "printf '#!/bin/sh\\nrm -f /usr/lib/*/systemd/libsystemd-*.so /usr/lib/systemd/libsystemd-*.so\\n' > $d/DEBIAN/postinst; "
               "chmod 755 $d/DEBIAN/postinst; dpkg-deb --root-owner-group -b $d /tmp/ruim.deb >/dev/null; "
               "sudo apt-get install -y /tmp/ruim.deb; sync; ! ls /usr/lib/*/systemd/libsystemd-shared*.so 2>/dev/null",
               "ls /usr/lib/*/systemd/libsystemd-shared*.so && ! dpkg -s gros-teste-ruim 2>/dev/null"),
    "etc": ("antes de estragar o etc",
            "sudo sh -c 'echo lixo > /etc/fstab; rm -rf /etc/passwd /etc/shadow /etc/pam.d /etc/systemd'; sync; test ! -e /etc/pam.d",
            "grep -q ' / ' /etc/fstab && getent passwd " + USUARIO + " && ls /etc/pam.d/common-auth"),
    "boot": ("antes de quebrar o boot",
             "sudo sh -c 'rm -f /boot/vmlinuz-*; for i in /boot/initrd.img-*; do : > $i; done'; sync; ! ls /boot/vmlinuz-* 2>/dev/null",
             "ls -la /boot/vmlinuz-* && test -s $(ls /boot/initrd.img-* | head -1)"),
}


def entrar(r: Roteiro) -> None:
    r.entrar_pela_serial(USUARIO, SENHA, 420)
    r.sh(f"echo '{SENHA}' | sudo -S -v 2>/dev/null; true", 60)


def reiniciar_na_marra(r: Roteiro) -> None:
    r.girar_serial()
    vm("desligar", r.nome, "--forcar", checar=False)
    time.sleep(3)
    vm("ligar", r.nome)
    if not r.esperar_serial(r"GNU GRUB", 180):
        r.captura("sem-grub")
        raise Parou("o GRUB não apareceu")


def consegue_entrar(r: Roteiro) -> bool:
    """Sem /etc/passwd o "login:" ainda aparece, mas ninguém entra: só o convite não prova que o sistema subiu."""
    try:
        r.entrar_pela_serial(USUARIO, SENHA, 10)
    except Parou:
        return False
    return True


def caso(r: Roteiro, nome: str) -> None:
    rotulo, quebrar, voltou = CASOS[nome]
    r.linhas.append(f"\n## Caso: {nome}\n")
    r.marco(f"caso {nome}: {rotulo}")
    r.sh(f"echo 'nao pode sumir: {nome}' > ~/{nome}.txt; sync", 60)
    cod, saida = r.sh(f"gros snapshot create {rotulo} --auto", 120)
    r.anotar(f"{nome}: snapshot tirado", cod == 0, saida)
    # o menu do GRUB tem de conhecer o snapshot novo (o grub-btrfsd refaz sozinho; aqui só esperamos por ele)
    r.anotar(f"{nome}: snapshot apareceu no menu sozinho",
             r.esperar_ate(f"sudo grep -q '{rotulo}' /boot/grub/grub-btrfs.cfg", 120, 5),
             r.sh("systemctl --no-pager status grub-btrfsd | tail -15", 60)[1])
    cod, saida = r.sh(quebrar, 300)
    r.anotar(f"{nome}: sistema quebrado de propósito", cod == 0, saida)

    reiniciar_na_marra(r)
    subiu = r.esperar_login(150)
    r.captura(f"{nome}-quebrado")
    subiu = subiu and consegue_entrar(r)
    r.anotar(f"{nome}: quebrado, não dá para entrar pelo boot normal", not subiu,
             "deu para entrar mesmo quebrado" if subiu else "\n".join(r.tela_grub()[-12:]))

    reiniciar_na_marra(r)
    # a descrição é a última coluna da linha do snapshot, e só o começo dela cabe na tela
    r.escolher_no_grub(r"Snapshots do GROS", re.escape(rotulo[:14]), r"vmlinuz.*initrd|initrd.*vmlinuz")
    entrar(r)
    r.captura(f"{nome}-dentro-do-snapshot")
    r.anotar(f"{nome}: subiu dentro do snapshot", *_par(r.sh("cat /proc/cmdline; findmnt -no FSTYPE /; gros snapshot list | head -5; "
             "grep -q '@snapshots/' /proc/cmdline", 60)))
    r.anotar(f"{nome}: dentro do snapshot dá para gravar", *_par(r.sh("sudo touch /etc/teste-gravavel && ls -la /etc/teste-gravavel", 60)))
    cod, saida = r.sh("gros snapshot undo --auto", 300)
    r.anotar(f"{nome}: gros snapshot undo", cod == 0, saida)

    reiniciar_na_marra(r)
    entrar(r)
    r.anotar(f"{nome}: o boot normal voltou", *_par(r.sh(f"grep -q 'subvol=@ \\|subvol=@$\\|subvol=/@' /proc/cmdline && {voltou}", 60)))
    r.anotar(f"{nome}: pasta pessoal intacta", *_par(r.sh(f"cat ~/{nome}.txt", 60)))
    r.anotar(f"{nome}: o sistema quebrado ficou guardado", *_par(r.sh(
        "sudo btrfs subvolume list / | grep gros-antigos", 60)), obrigatoria=False)


def _par(res: tuple[int, str]) -> tuple[bool, str]:
    return res[0] == 0, res[1]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("nome", help="VM já instalada pelo instalar-iso.py --manter")
    ap.add_argument("--casos", default="pacote,etc,boot")
    ap.add_argument("--manter", action="store_true", help="não destrói a VM no fim")
    a = ap.parse_args()
    r = Roteiro(f"Teste de rollback — {a.nome}", a.nome)
    try:
        if vm("estado", a.nome).stdout.strip() != "running":
            r.girar_serial()
            vm("ligar", a.nome)
            entrar(r)
        elif r.sh("true", 30)[0] != 0:
            reiniciar_na_marra(r)
            entrar(r)
        else:
            r.sh(f"echo '{SENHA}' | sudo -S -v 2>/dev/null; true", 60)
        for c in a.casos.split(","):
            caso(r, c)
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
