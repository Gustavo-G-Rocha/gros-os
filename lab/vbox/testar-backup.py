#!/usr/bin/env python3
"""gros backup num GROS instalado em VM, com um segundo disco VIRTUAL no papel do HD externo (ADR 0044).

    python lab/vbox/instalar-iso.py ISO --nome inst --manter     # primeiro: a VM instalada
    python lab/vbox/testar-backup.py inst [--manter]

Copia, tira o disco com a VM ligada, confere o aviso, devolve o disco e restaura uma pasta com o sha256 igual. Depois
o timer: liga, roda pelo systemd do usuário e confere que o Modo ROS o segura. O disco é um arquivo na pasta da
VM (vm.py externo); dentro dela, só é formatado o disco com exatamente o tamanho desse arquivo e sem nenhuma partição.
"""
from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

from roteiro import Parou, Roteiro, vm

AQUI = Path(__file__).resolve().parent


def _modulo(arquivo: str):
    spec = importlib.util.spec_from_file_location(arquivo.replace("-", "_").removesuffix(".py"), AQUI / arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


entrar = _modulo("testar-rollback.py").entrar
TAMANHO_MB = 6 * 1024
MONTAGEM = "/media/teste/BACKUP"
MONTAR = f"sudo mkdir -p {MONTAGEM} && sudo mount LABEL=BACKUP {MONTAGEM} && sudo chown $(id -u):$(id -g) {MONTAGEM}"


def preparar_disco(r: Roteiro) -> None:
    """Com a VM desligada: cria o disco virtual que faz o papel do HD externo e liga."""
    if vm("estado", r.nome).stdout.strip() == "running":
        vm("desligar", r.nome)
    vm("externo", r.nome, "criar", "--mb", str(TAMANHO_MB))
    r.girar_serial()
    vm("ligar", r.nome)


def passo(r: Roteiro, desc: str, comando: str, tempo: float = 300) -> str:
    cod, saida = r.sh(comando, tempo)
    r.anotar(desc, cod == 0 and "Traceback" not in saida, saida)
    return saida


def roteiro(r: Roteiro) -> None:
    passo(r, "segundo disco formatado e montado",
          f"d=$(lsblk -dnbo NAME,SIZE,TYPE | awk '$2=={TAMANHO_MB * 1024 * 1024} && $3==\"disk\" {{print $1}}'); "
          "[ $(echo $d | wc -w) = 1 ] && [ $(lsblk -no NAME /dev/$d | wc -l) = 1 ] && "
          f"sudo mkfs.ext4 -q -F -L BACKUP /dev/$d && sudo udevadm settle && {MONTAR}")
    passo(r, "sem backup configurado, o doctor diz que os arquivos não têm cópia",
          "gros doctor | grep 'backup .*seus arquivos não têm cópia'")
    passo(r, "arquivos de teste",
          "mkdir -p ~/Projeto/src ~/Projeto/node_modules && head -c 30M /dev/urandom > ~/Projeto/src/dados.bin && "
          "echo 'versao 1' > ~/Projeto/leia.txt && echo lixo > ~/Projeto/node_modules/x && "
          "(cd ~/Projeto && sha256sum src/dados.bin leia.txt) > ~/somas.txt")
    passo(r, "pasta no disco do sistema é recusada", "! gros backup configurar disco ~/Projeto")
    passo(r, "disco externo configurado", f"gros backup configurar disco {MONTAGEM}")
    passo(r, "primeira cópia", "gros backup agora", 1800)
    passo(r, "node_modules ficou de fora", f"[ -z \"$(find {MONTAGEM} -name node_modules)\" ] && find {MONTAGEM} -name dados.bin | grep atual")
    passo(r, "segunda versão", "echo 'versao 2' > ~/Projeto/leia.txt && gros backup agora", 600)
    passo(r, "cópia inteira", "gros backup status --conferir | tee /dev/stderr | grep 'inteira: sim'", 1800)

    passo(r, "disco desmontado", f"sudo umount {MONTAGEM}")
    vm("externo", r.nome, "tirar")
    r.marco("disco tirado com a VM ligada")
    passo(r, "sem o disco, avisa sem erro feio", "s=$(gros backup agora 2>&1); echo \"$s\"; echo \"$s\" | grep 'não está ligado'")
    passo(r, "status sem o disco ainda diz quando foi a última", "gros backup status | tee /dev/stderr | grep 'última cópia: .*menos de um dia'")
    passo(r, "acidente: a pasta foi apagada", "rm -rf ~/Projeto && [ ! -e ~/Projeto ]")
    vm("externo", r.nome, "por")
    r.marco("disco de volta")
    r.anotar("o sistema viu o disco voltar", r.esperar_ate("ls /dev/disk/by-label/BACKUP", 60, 3))
    passo(r, "montado de novo", MONTAR)
    passo(r, "pasta restaurada", "gros backup restaurar ~/Projeto", 600)
    passo(r, "versão mais nova de volta, sha256 igual",
          "grep 'versao 2' ~/Projeto/leia.txt && cd ~/Projeto && grep dados ~/somas.txt | sha256sum -c")
    passo(r, "versão antiga numa pasta ao lado, sha256 igual",
          "v=$(gros backup restaurar | head -1 | cut -d' ' -f1) && gros backup restaurar ~/Projeto $v --ao-lado && "
          "cd ~/Projeto\\ \\(* && sha256sum -c ~/somas.txt", 600)

    passo(r, "timer ligado", "gros backup ligar && systemctl --user is-active gros-backup.timer")
    marca = "$XDG_RUNTIME_DIR/gros/modo"
    passo(r, "no Modo ROS o serviço não copia",
          f"mkdir -p $(dirname {marca}) && echo ros > {marca} && systemctl --user start gros-backup.service; "
          f"echo normal > {marca}; systemctl --user show -p Result --value gros-backup.service | grep exec-condition")
    passo(r, "fora dele, copia pelo systemd",
          "sed -i 's/\"ultima_ok\": [0-9.]*/\"ultima_ok\": 1/' ~/.local/state/gros/backup/estado.json && echo mais > ~/Projeto/novo.txt && "
          f"systemctl --user start gros-backup.service && find {MONTAGEM} -path '*atual/Projeto/novo.txt' | grep novo", 1800)
    passo(r, "timer desligado", "gros backup desligar && ! systemctl --user is-active gros-backup.timer")
    passo(r, "doctor verde", "gros doctor | tee /dev/stderr | grep '\\[ok   \\] backup'")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("nome", help="VM já instalada pelo instalar-iso.py --manter")
    ap.add_argument("--manter", action="store_true", help="não destrói a VM no fim")
    a = ap.parse_args()
    r = Roteiro(f"Teste do gros backup — {a.nome}", a.nome)
    try:
        preparar_disco(r)
        entrar(r)
        roteiro(r)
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
