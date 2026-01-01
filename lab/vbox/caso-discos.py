#!/usr/bin/env python3
"""Discos e rede do plano 8.3 numa VM instalada, pelo mesmo caminho do Dolphin (udisks e KIO).

    python lab/vbox/caso-discos.py --vm NOME --saida PASTA [--so arquivos,apfs,cifrados,rede]

arquivos   NTFS, exFAT, FAT, HFS+, ext4, btrfs, XFS, F2FS e UDF: monta, grava, desmonta, monta e relê
apfs       só leitura
cifrados   um LUKS e o BitLocker de exemplo do cryptsetup, abertos com senha pelo udisks
rede       SMB, NFS, SFTP, FTP e WebDAV lidos com o kioclient de servidores em 127.0.0.1 da própria VM

Todo disco é um ARQUIVO dentro da VM. O que a edição não traz (o gros-files só vai na Full) sai "não se aplica"; na Full, a
mesma falta reprova. Os servidores de rede e a imagem do BitLocker vêm do Ubuntu, pela rede da VM. Contrato: desktop_comum.py.
"""
from __future__ import annotations

import sys

from desktop_comum import USUARIO_TELA, Caso, argumentos, executar

BLOCOS = ("arquivos", "apfs", "cifrados", "rede")
TIPOS = ("ntfs", "exfat", "fat", "hfs+", "ext4", "btrfs", "xfs", "f2fs", "udf")
PROTOCOLOS = ("smb", "nfs", "sftp", "ftp", "webdav")


def anotar(c: Caso, nome: str, r: dict, dono: str, full: bool) -> None:
    if r["situacao"] == "falta":
        teste = "servidor de teste" in r["falta"] or "imagem de exemplo" in r["falta"]
        if teste or not full:
            c.nao_se_aplica(nome, r["detalhe"] + ("" if teste else ": vem no gros-files, só da edição Full"))
            return
    c.item(nome, r["situacao"] == "passou", r["detalhe"], dono)


def corpo(c: Caso) -> None:
    full = c.sh("dpkg-query -W -f='${Status}' gros-files 2>/dev/null | grep -q 'install ok installed'", 60)[0] == 0
    c.numeros["edicao"] = "full" if full else "lite"
    c.usuario_novo()
    c.entrar_na_tela()
    pedidos = {
        "arquivos": [(f"{t}: grava e relê", ("fs", t), "gros-files e gros-desktop (metapacotes.ini)") for t in TIPOS],
        "apfs": [("APFS: só leitura", ("apfs",), "gros-files (apfsprogs, libfsapfs-utils)")],
        "cifrados": [("LUKS: abre com senha, grava e relê", ("luks",), "gros-desktop (udisks2, cryptsetup)"),
                     ("BitLocker: abre com senha e lê", ("bitlocker",), "gros-desktop (udisks2, cryptsetup)")],
        "rede": [(f"{p.upper()}: lido pelo KIO", ("rede", p), "gros-desktop (kio-extras)") for p in PROTOCOLOS],
    }
    for bloco in BLOCOS:
        if c.quer(bloco):
            for nome, args, dono in pedidos[bloco]:
                with c.bloco(nome, dono):
                    anotar(c, nome, c.na_vm("discos.py", *args, USUARIO_TELA, tempo=2400), dono, full)
    with c.bloco("limpeza"):
        r = c.na_vm("discos.py", "limpar")
        c.item("nenhum disco de teste ficou ligado", r["situacao"] == "passou", r["detalhe"], "roteiro k38")


if __name__ == "__main__":
    sys.exit(executar("discos", "Caso de VM: discos e rede", argumentos(__doc__, BLOCOS).parse_args(), corpo))
