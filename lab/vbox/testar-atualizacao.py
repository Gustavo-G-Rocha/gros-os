#!/usr/bin/env python3
"""Portão 4f: uma mudança no código da distro chega por "apt upgrade" a outra máquina, sem nada hospedado (ADR 0018).

    python lab/vbox/instalar-iso.py ISO --nome ata --manter      # primeiro: duas VMs instaladas pela mesma ISO
    python lab/vbox/instalar-iso.py ISO --nome atb --manter
    python lab/vbox/testar-atualizacao.py ata atb [--manter]

Na primeira: baixa o código, faz um ajuste de teste, publica com "gros distro publicar", atualiza e exporta o repositório
para um disco VIRTUAL no papel do pendrive. Na segunda, sem rede: recusa a chave errada, publica o que veio no disco,
atualiza, confere o ajuste e volta atrás. Uma VM ligada por vez.

Com o PR de verdade já juntado (o ajuste pedido por conversa, com o ok do Gustavo), troque o ajuste de teste por ele:
    ... ata atb --ramo main --prova /caminho/do/arquivo/que/o/PR/instala

O disco é o arquivo pendrive.vdi na pasta da primeira VM; dentro dela, só é formatado o disco com exatamente o tamanho
desse arquivo e sem nenhuma partição.
"""
from __future__ import annotations

import argparse
import configparser
import importlib.util
import re
import sys
from pathlib import Path

from roteiro import LAB, Parou, Roteiro, vm

AQUI = Path(__file__).resolve().parent


def _modulo(arquivo: str):
    spec = importlib.util.spec_from_file_location(arquivo.replace("-", "_").removesuffix(".py"), AQUI / arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


vb = _modulo("vm.py").vb
_rollback = _modulo("testar-rollback.py")
entrar, SENHA = _rollback.entrar, _rollback.SENHA
TAMANHO_MB = 12 * 1024
MONTAGEM = "/media/teste/PENDRIVE"
AJUSTE = "/usr/share/gros/ajuste-4f.txt"
SUDO = f"echo '{SENHA}' | sudo -S -p ''"
MONTAR = f"{SUDO} mkdir -p {MONTAGEM} && {SUDO} mount LABEL=PENDRIVE {MONTAGEM} && {SUDO} chown $(id -u):$(id -g) {MONTAGEM}"


def digitando(comando: str) -> str:
    """O comando num terminal, com a senha digitada quando o sudo aparecer: o gros distro publicar sempre a pede."""
    return f"(until pgrep -x sudo >/dev/null; do sleep 1; done; sleep 2; echo '{SENHA}'; sleep 5) | script -qec \"{comando}\" /dev/null"


def prender(nome: str, disco: str) -> None:
    vb("storageattach", f"gros-lab-{nome}", "--storagectl", "SATA", "--port", "2", "--type", "hdd", "--medium", disco)


def parar(nome: str) -> None:
    if vm("estado", nome).stdout.strip() == "running":
        vm("desligar", nome)


def ligar(r: Roteiro, disco: Path) -> None:
    vb("storagectl", f"gros-lab-{r.nome}", "--name", "SATA", "--portcount", "3")
    prender(r.nome, str(disco))
    r.girar_serial()
    vm("ligar", r.nome)
    entrar(r)


def disco_novo(nome: str) -> Path:
    vdi = LAB / "vms" / f"gros-lab-{nome}" / "pendrive.vdi"
    if vdi.exists():
        prender(nome, "none")
        vb("closemedium", "disk", str(vdi), "--delete")
    vb("createmedium", "disk", "--filename", str(vdi), "--size", str(TAMANHO_MB), "--format", "VDI")
    return vdi


def passo(r: Roteiro, desc: str, comando: str, tempo: float = 300) -> str:
    cod, saida = r.sh(comando, tempo)
    r.anotar(desc, cod == 0 and "Traceback" not in saida, saida)
    return saida


def recusa(r: Roteiro, desc: str, trecho: str, comando: str, tempo: float = 300) -> None:
    cod, saida = r.sh(comando, tempo)
    r.anotar(desc, cod != 0 and trecho in saida, saida)


def primeira(r: Roteiro, url: str, ramo: str, prova: str) -> str:
    """Publica, atualiza e exporta. Devolve a impressão digital da chave desta máquina."""
    chave = re.search(r"chave desta máquina: ([0-9A-F]{40})", passo(r, "o repositório nasceu ligado e com chave própria", "gros repos estado"))
    if not chave:
        raise Parou("a primeira VM não tem o repositório local ligado")
    passo(r, "ferramentas da distro", f"{SUDO} gros install extra-distro --sim", 3600)
    passo(r, "código baixado", f"[ -d ~/gros-os/.git ] || git clone -q --depth 20 -b {ramo} {url} ~/gros-os", 900)
    passo(r, "a mudança ainda não está no sistema", f"[ ! -e {prova} ]")
    git = "git -c user.name=laboratorio -c user.email=lab@localhost"
    if prova == AJUSTE:
        passo(r, "ajuste de teste, num ramo, com a versão nova",
              f"cd ~/gros-os && git checkout -q -b ajuste-4f && echo 'ajuste do portao 4f' > packages/gros-core/raiz{AJUSTE} && "
              f"sed -i -E 's/^(versao *= *.*)$/\\1.1/' distro.conf && git add -A && {git} commit -q -m 'ajuste de teste'")
    passo(r, "gros distro publicar", digitando("gros distro publicar --sim"), 1800)
    if prova == AJUSTE:
        recusa(r, "a mesma versão com outro conteúdo é recusada", "outro conteúdo",
               f"cd ~/gros-os && echo outro > packages/gros-core/raiz{AJUSTE} && {git} commit -qam 'sem subir a versao' && "
               + digitando("gros distro publicar --sim"), 1800)
    passo(r, "o apt mostra a versão nova", "apt list --upgradable 2>/dev/null | grep ^gros-core/")
    passo(r, "apt upgrade", f"{SUDO} env DEBIAN_FRONTEND=noninteractive apt-get upgrade -y -q", 3600)
    passo(r, "a mudança chegou nesta máquina", f"cat {prova} && ! grep -x outro {prova}")
    passo(r, "pendrive formatado e montado",
          f"d=$(lsblk -dnbo NAME,SIZE,TYPE | awk '$2=={TAMANHO_MB * 1024 * 1024} && $3==\"disk\" {{print $1}}'); "
          "[ $(echo $d | wc -w) = 1 ] && [ $(lsblk -no NAME /dev/$d | wc -l) = 1 ] && "
          f"{SUDO} mkfs.ext4 -q -F -L PENDRIVE /dev/$d && {SUDO} udevadm settle && {MONTAR}")
    passo(r, "gros distro exportar, sem ser administrador", f"gros distro exportar {MONTAGEM} && du -sh {MONTAGEM}/gros-apt", 1800)
    passo(r, "pendrive desmontado", f"cd / && {SUDO} umount {MONTAGEM}")
    return chave.group(1)


def segunda(r: Roteiro, chave: str, prova: str) -> None:
    passo(r, "sem rede", f"{SUDO} nmcli networking off; sleep 2; ! getent hosts archive.ubuntu.com")
    passo(r, "a mudança não está aqui", f"[ ! -e {prova} ]")
    antes = passo(r, "versão de antes", "dpkg-query -W -f='${Version}' gros-core").strip()
    passo(r, "pendrive montado", MONTAR)
    recusa(r, "com a chave errada é recusado", "não a chave que você disse",
           digitando(f"gros distro publicar {MONTAGEM}/gros-apt --sim --chave {'A1' * 20}"), 900)
    passo(r, "com a chave da primeira máquina entra", digitando(f"gros distro publicar {MONTAGEM}/gros-apt --sim --chave {chave}"), 1800)
    passo(r, "o apt lê o repositório local", f"{SUDO} apt-get update -q; apt list --upgradable 2>/dev/null | grep ^gros-core/")
    passo(r, "apt upgrade, sem internet", f"{SUDO} env DEBIAN_FRONTEND=noninteractive apt-get upgrade -y -q", 1800)
    passo(r, "A MUDANÇA CHEGOU PELO APT UPGRADE", f"cat {prova}")
    passo(r, "o doctor não acusa o repositório", "! gros doctor | grep -E '(falha|aviso) .*repositório do GROS'")
    r.captura("atualizada")
    passo(r, "desfazer", digitando("gros distro publicar --desfazer --sim"), 1800)
    passo(r, "voltou para a versão de antes", f"[ \"$(dpkg-query -W -f='${{Version}}' gros-core)\" = '{antes}' ] && [ ! -e {prova} ]")


def rodar(a) -> bool:
    parar(a.primeira)
    parar(a.segunda)
    vdi, chave, ok = disco_novo(a.primeira), "", True
    for nome, fazer in ((a.primeira, lambda r: primeira(r, a.codigo, a.ramo, a.prova)), (a.segunda, lambda r: segunda(r, chave, a.prova))):
        r = Roteiro(f"Atualização entre máquinas (portão 4f) — {nome}", nome)
        try:
            ligar(r, vdi)
            chave = fazer(r) or chave
        except Parou as e:
            r.marco(f"interrompido: {e}")
            r.ok = False
        finally:
            r.captura("final")
            r.relatorio()
            parar(nome)
            prender(nome, "none")
        ok = ok and r.ok
        if not ok:
            break
    return ok


def main() -> int:
    conf = configparser.ConfigParser(interpolation=None)
    conf.read(AQUI.parent.parent / "distro.conf", encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("primeira", help="VM instalada onde a mudança é montada e publicada")
    ap.add_argument("segunda", help="VM instalada que recebe a mudança pelo disco")
    ap.add_argument("--codigo", default=conf["repositorio"]["endereco"], help="de onde a primeira VM baixa o gros-os (precisa ser público)")
    ap.add_argument("--ramo", default="main")
    ap.add_argument("--prova", default=AJUSTE, help="arquivo que só existe depois da mudança (padrão: o do ajuste de teste)")
    ap.add_argument("--manter", action="store_true", help="não destrói as VMs no fim")
    a = ap.parse_args()
    try:
        return 0 if rodar(a) else 1
    finally:
        if not a.manter:
            for nome in (a.primeira, a.segunda):
                vm("destruir", nome, checar=False)


if __name__ == "__main__":
    sys.exit(main())
