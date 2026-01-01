#!/usr/bin/env python3
"""Roda os roteiros de VM em máquinas do GitHub, uma por caso, todas ao mesmo tempo, e traz os relatórios (ADR 0051).

    python lab/qemu/nuvem.py --iso ponte-iso-lite uefi sb bios instalar
    python lab/qemu/nuvem.py --iso ponte-iso-lite 'mcp=instalar-iso.py ISO --nome inst --manter; caso-mcp.py --vm inst --saida SAIDA/mcp'

Casos prontos: uefi, sb (Secure Boot) e bios dão boot na ISO; instalar instala e depois quebra e desfaz (rollback).
Caso próprio é NOME=ROTEIRO; ROTEIRO…, na mesma VM e nessa ordem, parando no primeiro que falhar: ISO vira o caminho da ISO
e SAIDA a pasta dos relatórios. As máquinas têm 2 processadores e 8 GB: peça --ram 4096 --cpus 2.

--iso é o release deste repositório com a ISO (inteira ou em .parteNN) e o .sha256 dela; ele não é apagado. Roda o que está
commitado (--commit, padrão HEAD). Cada caso fica em GROS_LAB/relatorios/<data>-nuvem/<caso>/, com a saída em saida.txt.
Sai com 0 só se todos passarem. A cota do GitHub é cobrada por máquina: --limite corta a que travar.
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import re
import shlex
import sys
import tarfile
import threading
import time
from pathlib import Path

LAB = Path(os.environ.get("GROS_LAB", "D:/gros-lab"))
_spec = importlib.util.spec_from_file_location("ponte", Path(__file__).resolve().parents[2] / "forja" / "ponte.py")
ponte = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ponte)

TAMANHO = "--ram 4096 --cpus 2"
PRONTOS = {
    "uefi": [f"testar-iso.py ISO --firmware uefi {TAMANHO}"],
    "sb": [f"testar-iso.py ISO --firmware uefi --secureboot {TAMANHO}"],
    "bios": [f"testar-iso.py ISO --firmware bios {TAMANHO}"],
    "instalar": [f"instalar-iso.py ISO --nome inst --manter {TAMANHO}", "testar-rollback.py inst"],
}


def ler_caso(texto: str) -> tuple[str, list[str]]:
    nome, igual, linhas = texto.partition("=")
    if not re.fullmatch(r"[a-z0-9-]{1,30}", nome):
        raise SystemExit(f"nome de caso só com minúsculas, números e hífen: {nome}")
    roteiros = [x.strip() for x in linhas.split(";") if x.strip()] if igual else PRONTOS.get(nome)
    if not roteiros:
        raise SystemExit(f"caso desconhecido: {nome} (prontos: {', '.join(PRONTOS)}; ou NOME=ROTEIRO; ROTEIRO)")
    return nome, roteiros


def comando(roteiros: list[str]) -> str:
    return "bash lab/qemu/na-nuvem.sh rodar " + " ".join(shlex.quote(r) for r in roteiros)


def abrir(pasta: Path) -> None:
    """O vm.tar.gz que veio vira a pasta do caso, sem a camada "relatorios" do meio."""
    pacote = pasta / "vm.tar.gz"
    if not pacote.exists():
        return
    with tarfile.open(pacote) as t:
        t.extractall(pasta, filter="data")
    dentro = pasta / "relatorios"
    for x in list(dentro.iterdir()) if dentro.is_dir() else []:
        x.rename(pasta / x.name)
    if dentro.is_dir():
        dentro.rmdir()
    pacote.unlink()


def rodar_caso(nome: str, roteiros: list[str], ident: str, commit: str, a, pasta: Path, fim: dict) -> None:
    def diz(s):
        print(f"{time.strftime('%H:%M:%S')} {nome}: {s}", flush=True)
    rc = 98
    try:
        diz("enviado")
        rc, texto, url, durou, total = ponte.rodar(ident, commit, comando(roteiros), a.limite, ["vm.tar.gz"], diz, a.iso, pasta)
        (pasta / "saida.txt").write_text(f"{texto}\n{url}\n", encoding="utf-8")
        abrir(pasta)
        ultimas = [x for x in texto.splitlines() if re.match(r"PASSOU|FALHOU|\s+FALHA|===", x)] or texto.splitlines()[-15:]
        diz(f"saiu {rc}; {durou:.0f} min cobrados ({total:.0f} no mês); {url}\n    " + "\n    ".join(ultimas))
    except Exception as e:      # noqa: BLE001 - uma máquina que falha não pode calar as outras
        diz(f"erro: {str(e)[:400]}")
    finally:
        fim[nome] = rc


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("casos", nargs="+", metavar="CASO")
    ap.add_argument("--iso", required=True, metavar="RELEASE")
    ap.add_argument("--commit", default="HEAD")
    ap.add_argument("--limite", type=int, default=60, help="minutos por máquina (padrão: 60)")
    ap.add_argument("--id", default="vm", help="começo do nome das máquinas no GitHub (padrão: vm)")
    a = ap.parse_args()
    casos = dict(ler_caso(c) for c in a.casos)
    commit = ponte.git("rev-parse", a.commit + "^{commit}")
    selo = f"{int(time.time()) % 1000000}"          # dois pedidos com o mesmo caso não se atropelam
    base, fim = LAB / "relatorios" / f"{time.strftime('%Y%m%d-%H%M%S')}-nuvem", {}
    fios = []
    for nome, roteiros in casos.items():
        pasta = base / nome
        pasta.mkdir(parents=True)
        fios.append(threading.Thread(target=rodar_caso, args=(nome, roteiros, f"{a.id}-{nome}-{selo}", commit, a, pasta, fim)))
        fios[-1].start()
    for f in fios:
        f.join()
    print("\n".join(f"{'passou' if rc == 0 else 'FALHOU'}  {nome}" for nome, rc in fim.items()))
    print(f"relatórios: {base}")
    return 0 if all(rc == 0 for rc in fim.values()) else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
