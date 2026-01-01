#!/usr/bin/env python3
"""Instala a ISO do GROS numa VM pelo Calamares, sem ninguém na tela, e confere o sistema instalado
(plano 11 "Instalação em VM" e critério 2 do Portão de Instalação Real).

    python lab/vbox/instalar-iso.py ISO [--firmware uefi|bios] [--secureboot] [--perfil a-normal] [--ram MB]
                                        [--nome NOME] [--manter]
    python lab/vbox/instalar-iso.py ISO --nome NOME --so-conferir   # VM já instalada (rodada com --manter)

Roteiro: boot ao vivo -> abre o instalador como o ícone abre -> formata o disco VIRTUAL da VM -> espera o
Calamares terminar -> põe o console na serial do sistema instalado (só no laboratório) -> tira a ISO e reinicia
no disco -> confere particionamento, primeiro boot, snapshots e programas -> entra pela tela de login e
captura a área de trabalho com o assistente de boas-vindas.

O disco formatado é sempre o .vdi criado para a VM em GROS_LAB/vms; nada do PC é tocado. O usuário de teste e a
senha abaixo só existem dentro dessas VMs.
"""
from __future__ import annotations

import argparse
import importlib.util
import sys
import time
from pathlib import Path

from roteiro import SESSAO, Parou, Roteiro, criar_vm, opcoes, vm

_spec = importlib.util.spec_from_file_location("testar_iso", Path(__file__).with_name("testar-iso.py"))
testar_iso = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(testar_iso)

USUARIO, SENHA, MAQUINA = "teste", "gros-teste-1", "gros-vm"
LOG_CALAMARES = "/root/.cache/calamares/session.log"
# posições na tela de 1280x800, com a janela do Calamares no tamanho padrão
FORMATAR_O_DISCO = (334, 105)
AVANCAR = (994, 732)

BANCOS = "/var/lib/postgresql /var/lib/mysql /var/lib/docker /var/lib/containerd"          # fora dos snapshots (ADR 0022)
INSTALADO = [
    ("raiz em btrfs no subvolume @", "findmnt -no FSTYPE,OPTIONS / | grep btrfs | grep 'subvol=/@'", True),
    ("os onze subvolumes montados", "for m in / /home /var/log /var/cache /.snapshots /srv/ros-bags /var/lib/libvirt/images "
     + BANCOS + "; do findmnt -no TARGET,SOURCE $m || { echo \"não montado: $m\"; exit 1; }; done", True),
    ("bags, VMs, bancos e Docker sem copy-on-write", f"sudo lsattr -d /srv/ros-bags /var/lib/libvirt/images {BANCOS} | tee /dev/stderr "
     "| grep -c '^[^ ]*C' | grep -x 6", True),
    ("sem casper nem instalador", testar_iso.AUSENTE % "casper calamares" + " && ! ls /usr/share/applications/gros-instalar.desktop "
     "~/Desktop/gros-instalar.desktop ~/'Área de trabalho'/gros-instalar.desktop 2>/dev/null", True),
    ("nome da máquina", f"hostname | grep -x {MAQUINA}", True),
    ("grupos do usuário", "id -nG | tr ' ' '\\n' | sort | grep -cxE 'sudo|dialout|plugdev|video|render|kvm' | grep -x 6", True),
    ("primeiro boot concluído", "systemctl --no-pager -l status gros-primeiro-boot | head -20; test -e /var/lib/gros/primeiro-boot.feito", True),
    ("snapper com o primeiro snapshot", "sudo snapper --no-dbus list; gros snapshot list | grep -i 'recém-instalado'", True),
    ("menu de snapshots no GRUB", "sudo grep -c 'menuentry' /boot/grub/grub-btrfs.cfg && sudo grep 'grub-btrfs' /boot/grub/grub.cfg | head -3", True),
    ("etckeeper com histórico", "sudo git -C /etc log --oneline | tail -2", True),
    ("agente nasce no nível 3, com as travas no lugar", "gros agent status; cat /var/lib/gros/agent/nivel-aviso 2>/dev/null; "
     "sudo /usr/lib/gros/agent/nivel-de-fabrica --conferir && grep -x 3 /etc/gros/agent.level && ! test -e /var/lib/gros/agent/nivel-pela-imagem", True),
    ("Remote Control ligado, esperando o login do Claude", "gros agent remote status; systemctl --user is-active gros-remote.path && "
     "test \"$(systemctl --user is-enabled gros-remote.service)\" = enabled && ! systemctl --user -q is-active gros-remote.service", True),
    ("pasta pessoal", "ls -la ~", False),
    ("disco", "lsblk -f; sudo btrfs subvolume list / | head -20; df -h /", False),
]


def abrir_instalador(r: Roteiro) -> None:
    # a tela curta de boas-vindas da sessão ao vivo abre por cima; aqui o teste é do instalador
    r.sh(f"pkill -f '[g]ros-boas-vindas'; sudo pkill -x calamares; sleep 1; sudo rm -f {LOG_CALAMARES}; true", 30)
    r.sh(f"{SESSAO}; (setsid kstart --application gros-instalar >/tmp/kstart.log 2>&1 &); true", 60)
    if not r.esperar_ate("pgrep -x calamares >/dev/null", 60, 3):
        raise Parou("o instalador não abriu")
    if not r.esperar_ate(f"sudo grep -q 'finished@finished\" loading complete' {LOG_CALAMARES}", 300, 3):
        raise Parou("o instalador não terminou de carregar em 5 min")
    r.tela_parada()
    r.captura("boas-vindas")


def andar_no_calamares(r: Roteiro, particionar=None) -> None:
    """Das boas-vindas até a instalação começar. `particionar(passo)` escolhe na tela de partições; sem ele, formata o disco."""
    # com o PC cheio a VM engasga entre apertar e soltar a tecla, e o Plasma repete a letra (senha dobrada)
    r.sh(f"{SESSAO}; kwriteconfig6 --file kcminputrc --group Keyboard --key KeyRepeat nothing; "
         "qdbus6 org.kde.KWin /KWin reconfigure || qdbus org.kde.KWin /KWin reconfigure", 60)

    def passo(rotulo: str, acao) -> None:
        antes = r.tela_parada()
        acao()
        r.tela_parada(antes)
        r.captura(rotulo)

    def avancar() -> None:
        r.tecla("alt+p")

    def usuario() -> None:
        r.digitar("Teste GROS")
        for texto in (USUARIO, MAQUINA):
            r.tecla("tab", "ctrl+a")
            r.digitar(texto)
        for _ in range(2):
            r.tecla("tab")
            r.digitar(SENHA)

    for rotulo in ("localizacao", "teclado", "particoes"):
        passo(rotulo, avancar)
    if particionar:
        particionar(passo)
    else:
        passo("particoes-formatar", lambda: r.clicar(*FORMATAR_O_DISCO))
    passo("usuarios-vazio", avancar)
    passo("usuarios", usuario)
    passo("resumo", avancar)
    passo("confirmacao", lambda: r.clicar(*AVANCAR))              # "Instalar"
    r.tecla("enter")                # "Instalar Agora" é o botão padrão da confirmação
    if not r.esperar_ate(f"sudo grep -q 'Starting job' {LOG_CALAMARES}", 90, 5):
        r.captura("nao-comecou")
        raise Parou("a instalação não começou (a tela não chegou no 'Instalar Agora')")
    r.marco("instalação começou")


def esperar_instalacao(r: Roteiro, tempo: float = 3600) -> None:
    fim, captura = time.time() + tempo, time.time() + 90
    while time.time() < fim:
        cod, saida = r.sh(f"sudo grep -E -m1 'completion: *(succeeded|failed)|Installation failed' {LOG_CALAMARES}", 60)
        if cod == 0:
            break
        if captura and time.time() > captura:
            r.captura("instalando")
            captura = 0
        time.sleep(20)
    else:
        raise Parou(f"o instalador não terminou em {tempo / 60:.0f} min")
    time.sleep(5)
    r.captura("fim-da-instalacao")
    _, avisos = r.sh(f"sudo grep -iE 'error|fail|Command .* (exit|return)' {LOG_CALAMARES} | tail -30", 60)
    r.anotar("Calamares terminou bem", "succeeded" in saida, saida + "\n" + avisos)
    if "succeeded" not in saida:
        raise Parou("a instalação falhou")


def console_na_serial(r: Roteiro) -> None:
    """Só no laboratório: o GRUB e o kernel do sistema instalado falam também na serial."""
    cod, saida = r.sh(
        "set -e; raiz=$(lsblk -rpno NAME,FSTYPE | awk '$2==\"btrfs\"{print $1; exit}'); a=/mnt/alvo; sudo mkdir -p $a; "
        "sudo mount -o subvol=@ $raiz $a; for m in dev proc sys; do sudo mount --rbind /$m $a/$m; done; "
        "sudo chroot $a mount -a 2>/dev/null || true; "
        "printf '%s\\n' 'GRUB_CMDLINE_LINUX=\"$GRUB_CMDLINE_LINUX console=tty0 console=ttyS0,115200\"' "
        "'GRUB_TERMINAL_INPUT=\"console serial\"' 'GRUB_TERMINAL_OUTPUT=\"gfxterm serial\"' "
        "'GRUB_SERIAL_COMMAND=\"serial --unit=0 --speed=115200\"' 'GRUB_TIMEOUT_STYLE=menu' 'GRUB_TIMEOUT=8' "
        "'GRUB_RECORDFAIL_TIMEOUT=8' "      # sem isto o GRUB em btrfs com UEFI espera 30 s a cada boot
        "| sudo tee $a/etc/default/grub.d/95-laboratorio.cfg >/dev/null; "
        "sudo chroot $a update-grub 2>&1 | tail -5; sync", 300)
    r.anotar("console do laboratório no sistema instalado", cod == 0, saida, obrigatoria=False)
    if cod != 0:
        raise Parou("não consegui pôr o console na serial do sistema instalado")


def conferir_instalado(r: Roteiro, iso: Path) -> None:
    r.girar_serial()
    vm("iso", r.nome, "nenhuma", checar=False)
    vm("ligar", r.nome)
    if r.esperar_serial(r"GNU GRUB", 180):
        r.marco("GRUB do disco apareceu")
        time.sleep(2)
        r.captura("grub-instalado")
    # com "quiet" o kernel não fala na serial: o primeiro sinal de vida é o systemd
    if r.esperar_serial(r"Linux version|type=boot|  OK  |login: *$", 240):
        r.marco("kernel do sistema instalado iniciou")
        time.sleep(4)
        r.captura("plymouth")
    r.entrar_pela_serial(USUARIO, SENHA)
    r.sh(f"echo '{SENHA}' | sudo -S -v 2>/dev/null; sudo -n true && echo sudo-ok", 60)
    # o carimbo sai antes do primeiro snapshot: espera o serviço acabar
    r.esperar_ate("test -e /var/lib/gros/primeiro-boot.feito && ! systemctl is-active gros-primeiro-boot | grep -x activating", 300)
    r.checar(INSTALADO + testar_iso.COMUNS + ([] if "sem-fornecedor" in iso.name else testar_iso.FORNECEDOR))
    r.esperar_ate("pgrep -x sddm-greeter-qt6 >/dev/null || pgrep -f sddm-greeter >/dev/null", 180)
    time.sleep(10)
    r.captura("tela-de-login")
    r.digitar(SENHA)
    r.tecla("enter")
    if r.esperar_plasma(USUARIO, 300):
        time.sleep(60)
        r.captura("area-de-trabalho")
        r.checar([
            ("sessão é o Plasma (Wayland), não a GROS Sim", "pgrep -u $(id -un) -x plasmashell && loginctl list-sessions --no-legend", True),
            ("assistente de boas-vindas abriu sozinho", "pgrep -af '[g]ros-boas-vindas'", True),
            ("memória com a área de trabalho aberta", "free -m; ps -eo rss,comm --sort=-rss | head -15", False),
        ])
    else:
        r.anotar("login pela tela", False, r.sh("journalctl -b --no-pager -u sddm -q | tail -60")[1])
    r.checar([
        ("unidades com falha", "test -z \"$(systemctl --failed --no-legend --plain | tee /dev/stderr)\"", True),
        ("erros do boot", "journalctl -b --no-pager -p err -q | tail -40", False),
        ("tempo de boot", "systemd-analyze; systemd-analyze blame --no-pager | head -12", False),
    ])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    opcoes(ap)
    ap.add_argument("--do-instalador", action="store_true", help="a VM já está na área de trabalho ao vivo: recomeça abrindo o instalador")
    ap.add_argument("--so-conferir", action="store_true", help="pula a instalação: a VM já foi instalada")
    a = ap.parse_args()
    iso = Path(a.iso).resolve()
    r = Roteiro(f"Teste de instalação — {iso.name}",
                a.nome or f"inst-{a.firmware}{'-sb' if a.secureboot else ''}")
    try:
        if not a.so_conferir:
            if not a.do_instalador:
                criar_vm(r, iso, a)
                r.boot_ao_vivo()
            if not r.esperar_plasma("gros"):
                raise Parou("a área de trabalho ao vivo não subiu")
            r.tela_parada()
            abrir_instalador(r)
            andar_no_calamares(r)
            esperar_instalacao(r)
            console_na_serial(r)
            vm("desligar", r.nome, "--forcar")
            time.sleep(3)
        conferir_instalado(r, iso)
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
