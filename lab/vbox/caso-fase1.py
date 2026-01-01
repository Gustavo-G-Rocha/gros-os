#!/usr/bin/env python3
"""Portão da Fase 1 (plano 10): numa VM com Kubuntu 26.04, um comando, reinicia, o robô simulado chega à meta e uma
instalação é desfeita.

    python lab/vbox/caso-fase1.py --vm NOME --saida PASTA --criar [--perfil P] [--ram MB] [--cpus N]     # monta o Kubuntu antes
    python lab/vbox/caso-fase1.py --vm NOME --saida PASTA [--midia ARQ.iso] [--usuario U --senha S]

--criar DESTRÓI a VM desse nome, se houver, e monta outra: a imagem de nuvem oficial com o kubuntu-desktop, como no
linha-de-base.py, mas em btrfs. Sem ele, a VM é um Kubuntu padrão já instalado em btrfs, desligado ou no ar, com o login também
na serial (ttyS0); o caso MUDA o sistema dela: use um clone. A mídia é a do lab/fase1-midia.sh.

Sai 0 só se tudo passou. Grava PASTA/resultado.json (caso, passou, inicio, fim, vm, iso, numeros, evidencias, falha),
relatorio.md, as capturas e o log da conversão.
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import re
import sys
import time
from pathlib import Path

import medir
from roteiro import LAB, Parou, Roteiro, vm

AQUI = Path(__file__).resolve().parent
USUARIO, SENHA = medir.USUARIO, medir.SENHA
CONVERSAO = 4 * 3600

ANTES = [
    ("é um Kubuntu 26.04, ainda sem GROS", "grep -q VERSION_CODENAME=resolute /etc/os-release && dpkg -s kubuntu-desktop >/dev/null "
     "&& ! command -v gros", True),
    ("raiz em btrfs (o portão desfaz uma instalação)", "findmnt -no FSTYPE / | grep -x btrfs", True),
    ("como ele é antes", "free -m; df -h /; snap list; dpkg-query -W | wc -l", False),
]
DEPOIS = [
    ("gros doctor", "gros doctor", True),
    ("snapd, ModemManager e brltty fora", "! dpkg-query -W -f='${db:Status-Abbrev} ${Package}\\n' snapd modemmanager brltty 2>/dev/null | grep ^ii", True),
    ("apt sem pendência", "sudo apt-get check && test -z \"$(sudo dpkg --audit)\"", True),
    ("grupos do usuário", "id -nG | tr ' ' '\\n' | grep -cxE 'dialout|plugdev|video|render|kvm' | grep -x 5", True),
    ("snapshot de antes da conversão", "sudo snapper --no-dbus -c root list | grep 'antes de virar GROS'", True),
    ("tela de login no ar", "systemctl is-active sddm", True),
    ("unidades com falha", "systemctl --failed --no-legend --plain", False),
    ("memória e disco", "free -m; df -h /; dpkg-query -W | wc -l", False),
]


def linha_de_base():
    """O linha-de-base.py, que já sabe montar um Kubuntu de fábrica (o hífen no nome impede o import comum)."""
    spec = importlib.util.spec_from_file_location("linha_de_base", AQUI / "linha-de-base.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def criar(r: Roteiro, a, base) -> None:
    """Um Kubuntu 26.04 de fábrica com a raiz em btrfs (@ e @home), ligado e com alguém na área de trabalho."""
    # a raiz ext4 da imagem fica do tamanho que veio: o resto do disco é da partição btrfs
    base.SEMENTE += "growpart: {{mode: 'off'}}\nresize_rootfs: false\n"
    base.criar(r, a)
    medir.exigir(r, "cloud-init terminou", medir.raiz("cloud-init status --wait; test -e /var/lib/cloud/instance/boot-finished"), 600)
    medir.mandar(r, {"raiz-btrfs.sh": (AQUI / "na-vm" / "raiz-btrfs.sh").read_bytes().replace(b"\r\n", b"\n")})
    medir.exigir(r, "raiz em btrfs", medir.raiz(f"bash {medir.NA_VM}/raiz-btrfs.sh > /var/log/raiz-btrfs.log 2>&1 "
                                               "|| { tail -40 /var/log/raiz-btrfs.log; exit 1; }"), 1800)
    r.marco("sistema copiado para btrfs, em @ e @home")
    medir.boot(r, 600)
    medir.exigir(r, "a VM voltou pela raiz em btrfs", "findmnt -no FSTYPE / | grep -x btrfs")
    base.instalar(r, sem_ros=True)
    medir.boot(r, 600)
    if not r.esperar_plasma(USUARIO, 300):
        raise Parou("a área de trabalho do Kubuntu não subiu")
    r.sh(medir.raiz("snap wait system seed.loaded"), 300)


def ligar(r: Roteiro, a) -> None:
    if vm("estado", r.nome).stdout.strip() != "running":
        r.girar_serial()
        vm("ligar", r.nome)
        r.entrar_pela_serial(a.usuario, a.senha)
    elif r.sh("true", 30)[0] != 0:
        raise Parou("a VM está ligada, mas a serial não tem um shell aberto: desligue-a e rode de novo")


def sudo(r: Roteiro, a) -> None:
    """A senha do sudo vence em minutos; renova antes de cada parte que precisa dela."""
    r.sh(f"echo '{a.senha}' | sudo -S -v 2>/dev/null; true", 60)


def converter(r: Roteiro, a, numeros: dict) -> None:
    vm("iso", r.nome, str(a.midia))
    sudo(r, a)
    cod, saida = r.sh("sudo mkdir -p /mnt/fase1 && for i in 1 2 3 4 5 6; do sudo mount -o ro /dev/sr0 /mnt/fase1 && break; sleep 5; done; "
                      "cat /mnt/fase1/commit && cp -r /mnt/fase1/gros-os ~/", 120)
    r.anotar("mídia da Fase 1 na VM", cod == 0, saida)
    if cod:
        raise Parou("a VM não leu a mídia")
    inicio = time.time()
    r.marco("um comando: sudo ./instalar.sh")
    # em segundo plano com o código num arquivo: horas de saída pela serial travariam o roteiro se ela caísse
    r.sh("rm -f ~/fase1.cod; (sudo ~/gros-os/instalar.sh --repo /mnt/fase1/apt --sim > ~/fase1.log 2>&1; echo $? > ~/fase1.cod) &", 60)
    if not r.esperar_ate("test -s ~/fase1.cod", CONVERSAO, 30):
        r.captura("conversao-parada")
        raise Parou(f"a conversão não terminou em {CONVERSAO / 3600:.0f} h\n" + r.sh("tail -20 ~/fase1.log", 60)[1])
    numeros["conversao_s"] = round(time.time() - inicio)
    _, log = r.sh("cat ~/fase1.log", 120)
    (r.pasta / "conversao.log").write_text(log, encoding="utf-8")
    cod = r.sh("grep -qx 0 ~/fase1.cod", 60)[0]
    r.anotar("instalar.sh saiu com 0", cod == 0, log)
    if cod:
        raise Parou("a conversão falhou")
    r.anotar("não reiniciou sozinho e pediu para reiniciar", "sudo reboot" in log, log[-300:])


def reiniciar(r: Roteiro, a, numeros: dict) -> None:
    sudo(r, a)
    r.sh("sudo umount /mnt/fase1; sync", 60)
    vm("iso", r.nome, "nenhuma", checar=False)
    r.girar_serial()
    inicio = time.time()
    vm("serial", r.nome, "sudo reboot\\n")
    r.entrar_pela_serial(a.usuario, a.senha)
    numeros["boot_s"] = round(time.time() - inicio)
    sudo(r, a)
    r.anotar("primeiro boot do GROS concluído", r.esperar_ate("test -e /var/lib/gros/primeiro-boot.feito", 600))
    time.sleep(20)
    r.captura("tela-de-login")


def navegar(r: Roteiro, numeros: dict) -> None:
    cod, saida = r.sh("gros sim tb3 --level 0 --meta 0.5 1.8", 900)
    r.anotar("gros sim tb3 chegou à meta", cod == 0 and "CHEGOU" in saida, saida)
    if m := re.search(r"CHEGOU .* em ([\d.]+) s", saida):
        numeros["meta_s"] = float(m.group(1))


def desfazer(r: Roteiro, a) -> None:
    sudo(r, a)
    # o Kubuntu já traz o htop: aí vai o primeiro que ele não tem
    _, pacote = r.sh("for p in htop sl hello; do dpkg -s $p >/dev/null 2>&1 || { echo $p; break; }; done", 60)
    pacote = pacote.strip()
    cod, saida = r.sh(f"sudo apt-get install -y {pacote} && dpkg -s {pacote} | grep 'ok installed'", 600)
    r.anotar(f"instala {pacote}", bool(pacote) and cod == 0, saida)
    _, lista = r.sh("sudo snapper --no-dbus -c root list --columns number,type,pre-number,description", 60)
    par = [c for c in ([x.strip() for x in linha.split("|")] for linha in lista.splitlines())
           if len(c) == 4 and c[1] == "post" and pacote and pacote in c[3]]
    r.anotar("o apt deixou o par de snapshots", bool(par), lista)
    if not par:
        return
    antes, depois = par[-1][2], par[-1][0]
    cod, saida = r.sh(f"gros snapshot undo {antes}..{depois}", 300)
    r.anotar(f"gros snapshot undo {antes}..{depois}", cod == 0, saida)
    cod, saida = r.sh(f"! dpkg -s {pacote} 2>/dev/null | grep 'ok installed' && sudo apt-get check", 60)
    r.anotar(f"{pacote} sumiu e o apt continua inteiro", cod == 0, saida)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vm", required=True)
    ap.add_argument("--saida", required=True, type=Path)
    ap.add_argument("--criar", action="store_true", help="monta o Kubuntu antes (destrói a VM desse nome)")
    ap.add_argument("--perfil", default="a-fraco", help="com --criar: o perfil do lab/lab.conf")
    ap.add_argument("--ram", type=int, help="com --criar, em MB")
    ap.add_argument("--cpus", type=int, help="com --criar")
    ap.add_argument("--midia", type=Path, default=LAB / "iso" / "gros-fase1-midia.iso")
    ap.add_argument("--usuario", default=USUARIO)
    ap.add_argument("--senha", default=SENHA)
    a = ap.parse_args()
    if a.criar and (a.usuario, a.senha) != (USUARIO, SENHA):
        ap.error("com --criar o usuário é sempre o do laboratório")
    if not a.midia.is_file():
        ap.error(f"falta a mídia {a.midia}: veja lab/fase1-midia.sh")
    a.saida.mkdir(parents=True, exist_ok=True)
    r = Roteiro("Portão da Fase 1", a.vm.removeprefix("gros-lab-"))
    r.pasta.rmdir()                 # a pasta deste caso é a de --saida, não a que o roteiro cria
    r.pasta = a.saida
    inicio, numeros, falha = dt.datetime.now(), {}, ""
    try:
        if a.criar:
            base = linha_de_base()
            a.espelho = base.ESPELHO
            criar(r, a, base)
        ligar(r, a)
        sudo(r, a)
        r.checar(ANTES)
        if not r.ok:
            raise Parou("a VM não é o ponto de partida do portão")
        converter(r, a, numeros)
        reiniciar(r, a, numeros)
        r.checar(DEPOIS)
        navegar(r, numeros)
        desfazer(r, a)
    except (Parou, RuntimeError, OSError) as e:
        falha, r.ok = str(e), False
        r.marco(f"interrompido: {e}")
    finally:
        r.captura("final")
        r.relatorio()
    if not falha:
        falha = "; ".join(d for d, obrigatoria, passou, _ in r.checagens if obrigatoria and not passou)
    resultado = {"caso": "fase1", "passou": r.ok, "inicio": inicio.isoformat(timespec="seconds"),
                 "fim": dt.datetime.now().isoformat(timespec="seconds"), "vm": f"gros-lab-{r.nome}", "iso": a.midia.name,
                 "numeros": numeros, "evidencias": sorted(p.name for p in a.saida.iterdir() if p.name != "resultado.json"),
                 "falha": falha}
    (a.saida / "resultado.json").write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if r.ok else 1


if __name__ == "__main__":
    sys.exit(main())
