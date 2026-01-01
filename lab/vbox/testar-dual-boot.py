#!/usr/bin/env python3
"""Instala o GROS ao lado de um Windows de ensaio, numa VM com Secure Boot, e prova que o Windows não mudou
(plano 9.7; ADR 0022; o caminho do checklist 05, degrau 3).

    python lab/vbox/testar-dual-boot.py ISO [--disco windows.vdi] [--sem-secureboot] [--perfil a-normal] [--ram MB]
                                        [--cpus N] [--nome dual] [--manter]

    1. "Formatar o disco" com o Windows lá: o gros_freio para a instalação, e o disco fica idêntico, byte a byte;
    2. "Substituir uma partição" no espaço livre: instala, e as partições do Windows não mudam;
    3. o sistema instalado inicia, o Windows está no menu do GRUB e só EFI/ubuntu e EFI/BOOT são nossas;
    4. reinstala o GRUB e o shim, como uma atualização faz, e reinicia: entra de novo, e o Windows continua igual.

O disco sai do disco-windows.py (não há Windows dentro, só as partições dele com arquivos conhecidos). Sem --disco ele é
criado na hora, o que só funciona no Linux; nas máquinas do GitHub o que faltar é instalado.
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path

import roteiro
from roteiro import Parou, Roteiro, opcoes, vm
from tela_calamares import barra_atual, extremos
from tela_calamares import opcoes as opcoes_na_tela


def _modulo(nome: str):
    spec = importlib.util.spec_from_file_location(nome.replace("-", "_"), Path(__file__).with_name(nome + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


instalar_iso, disco_windows, desktop_comum = map(_modulo, ("instalar-iso", "disco-windows", "desktop_comum"))
DISCO = Path(__file__).with_name("disco-windows.py")
JANELA = (128, 40, 190)                                 # onde o Calamares abre em 1280x800, e a coluna da esquerda dele
AO_LADO, SUBSTITUIR, FORMATAR, MANUAL = range(4)        # a ordem na tela quando há um Windows no disco
WINDOWS_GB, LIVRE_GB = 30, 120

# o mesmo grub-install que uma atualização do GRUB ou do shim roda; sem o arquivo de antes, só passa se ele gravou de novo
REINSTALAR = ("sudo apt-get update -qq; sudo rm /boot/efi/EFI/ubuntu/grubx64.efi; sudo env DEBIAN_FRONTEND=noninteractive apt-get install --reinstall -y -q grub-efi-amd64-signed shim-signed "
              "2>&1 | tail -15; sudo cmp /usr/lib/grub/x86_64-efi-signed/grubx64.efi.signed /boot/efi/EFI/ubuntu/grubx64.efi")
NA_EFI = ("pastas na EFI: só as do Windows, EFI/ubuntu e EFI/BOOT",
          "sudo ls /boot/efi/EFI | tee /dev/stderr | tr A-Z a-z | sort | tr '\\n' ' ' | grep -qx 'boot microsoft ubuntu '", True)


def secure_boot(ligado: bool) -> tuple[str, str, bool]:
    return "Secure Boot " + ("ligado" if ligado else "desligado"), \
        "mokutil --sb-state | tee /dev/stderr | grep -q 'SecureBoot " + ("enabled'" if ligado else "disabled'"), True


def criar_disco(pasta: Path) -> Path:
    if not all(map(disco_windows.shutil.which, ("mkntfs", "ntfscp", "mcopy", "mkfs.vfat"))) and os.environ.get("GITHUB_ACTIONS") == "true":
        subprocess.run(["sudo", "env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y", "-q", "--no-install-recommends",
                        "ntfs-3g", "dosfstools", "mtools"], check=True, stdout=subprocess.DEVNULL)
    disco = pasta / "windows.vdi"
    subprocess.run([sys.executable, str(DISCO), "criar", str(disco), "--windows-gb", str(WINDOWS_GB), "--livre-gb", str(LIVRE_GB)],
                   check=True)
    return disco


def conferir(r: Roteiro, quando: str, intacto: bool = False) -> None:
    """Desliga a VM e compara o disco com a ficha de quando ele foi criado."""
    vm("desligar", r.nome, "--forcar", checar=False)
    time.sleep(3)
    pasta = roteiro.LAB / "vms" / f"gros-lab-{r.nome}"
    p = subprocess.run([sys.executable, str(DISCO), "conferir", str(disco_windows.disco_da_vm(pasta)), "--ficha", str(pasta / "windows.json"),
                        *(["--intacto"] if intacto else [])], capture_output=True, text=True, encoding="utf-8")
    r.anotar(f"{quando}: " + ("disco idêntico, byte a byte" if intacto else "Windows intacto"), p.returncode == 0, p.stdout + p.stderr)


def escolher(r: Roteiro, opcao: int):
    """O que fazer na tela de partições, para o andar_no_calamares."""
    def achar(funcao):
        arq = r.captura("procurando")
        try:
            return funcao(desktop_comum.Imagem(arq), *JANELA)
        except (OSError, ValueError) as e:
            raise Parou(f"não li a tela: {e}") from e

    def particionar(passo) -> None:
        # o os-prober leva um tempo procurando outros sistemas, e as opções só aparecem quando ele acaba
        fim, achadas = time.time() + 120, []
        while len(achadas) != 4 and time.time() < fim:
            achadas = achar(opcoes_na_tela)
            time.sleep(2)
        if len(achadas) != 4:
            raise Parou(f"o instalador mostrou {len(achadas)} opções em vez de 4: não reconheceu o Windows")
        passo("particoes-escolha", lambda: r.clicar(JANELA[0] + JANELA[2] + 16, achadas[opcao]))
        if opcao == SUBSTITUIR:
            y, (x0, x1) = achar(barra_atual), extremos(JANELA[0], JANELA[2])
            if not y:
                raise Parou("não achei a barra do disco na tela de partições")
            meio_do_livre = (WINDOWS_GB + LIVRE_GB / 2) / (WINDOWS_GB + LIVRE_GB + 1)       # 1 GB é a Recuperação
            passo("particoes-espaco-livre", lambda: r.clicar(round(x0 + (x1 - x0) * meio_do_livre), y))
    return particionar


def ao_vivo(r: Roteiro) -> None:
    vm("ligar", r.nome)
    r.boot_ao_vivo()
    if not r.esperar_plasma("gros"):
        raise Parou("a área de trabalho ao vivo não subiu")
    r.tela_parada()
    instalar_iso.abrir_instalador(r)


def formatar_com_windows(r: Roteiro) -> None:
    r.marco('caso 1: "Formatar o disco" com um Windows nele')
    ao_vivo(r)
    instalar_iso.andar_no_calamares(r, escolher(r, FORMATAR))
    log = instalar_iso.LOG_CALAMARES
    parou = r.esperar_ate(f"sudo grep -qE 'completion: *(succeeded|failed)|Installation failed' {log}", 180, 5)
    r.captura("freio")
    _, saida = r.sh(f"sudo grep -E -A2 'gros_freio|Installation failed' {log} | cut -c1-600 | tail -30", 60)
    r.anotar("o freio para a instalação e diz por quê", parou and "A instalação parou para não apagar o Windows" in saida, saida)
    conferir(r, "formatar barrado", intacto=True)


def instalar_ao_lado(r: Roteiro) -> None:
    r.marco('caso 2: "Substituir" o espaço livre')
    r.girar_serial()
    ao_vivo(r)
    instalar_iso.andar_no_calamares(r, escolher(r, SUBSTITUIR))
    instalar_iso.esperar_instalacao(r)
    instalar_iso.console_na_serial(r)
    conferir(r, "instalado ao lado")


def reinstalar_o_grub(r: Roteiro, sb: bool) -> None:
    r.marco("reinstalando o GRUB e o shim")
    r.sh(f"echo '{instalar_iso.SENHA}' | sudo -S -v 2>/dev/null; true", 60)
    r.checar([secure_boot(sb), NA_EFI,
              ("o Windows está no menu do GRUB", "sudo grep -i \"^menuentry 'Windows\" /boot/grub/grub.cfg", True),
              ("reinstalar o GRUB e o shim grava em EFI/ubuntu", REINSTALAR, True), NA_EFI], 600)
    r.sh("sync", 60)
    r.girar_serial()
    vm("desligar", r.nome, "--forcar", checar=False)
    time.sleep(3)
    vm("ligar", r.nome)
    r.entrar_pela_serial(instalar_iso.USUARIO, instalar_iso.SENHA, 420)
    r.captura("depois-de-reinstalar-o-grub")
    r.anotar("reinicia com o GRUB reinstalado", True)
    r.checar([secure_boot(sb)])
    conferir(r, "no fim")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    opcoes(ap)
    ap.add_argument("--disco", help="o VDI feito pelo disco-windows.py, com o .json ao lado (padrão: cria um agora)")
    ap.add_argument("--sem-secureboot", action="store_true")
    a = ap.parse_args()
    if a.firmware != "uefi":
        ap.error("o Windows de ensaio só inicia por UEFI")
    iso, sb = Path(a.iso).resolve(), not a.sem_secureboot
    r = Roteiro(f"Dual-boot com um Windows de ensaio — {iso.name}", a.nome or "dual")
    try:
        disco = Path(a.disco).resolve() if a.disco else criar_disco(r.pasta)
        vm("destruir", r.nome, checar=False)
        r.marco(vm("criar", r.nome, "--perfil", a.perfil, "--iso", str(iso), "--firmware", "uefi", *(["--secureboot"] if sb else []),
                   *(["--ram", str(a.ram)] if a.ram else []), *(["--cpus", str(a.cpus)] if a.cpus else [])).stdout)
        subprocess.run([sys.executable, str(DISCO), "anexar", r.nome, str(disco)], check=True)
        if not a.disco:
            disco.unlink()
        formatar_com_windows(r)
        instalar_ao_lado(r)
        instalar_iso.conferir_instalado(r, iso)
        reinstalar_o_grub(r, sb)
    except (Parou, subprocess.CalledProcessError) as e:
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
