#!/usr/bin/env python3
"""Roda os roteiros de VM em máquinas do GitHub e traz os relatórios (ADR 0051).

    python lab/qemu/nuvem.py --montar uefi sb bios instalar agente            # monta a ISO do commit lá e roda tudo nela
    python lab/qemu/nuvem.py --montar 'mcp=instalar-iso.py ISO --nome inst --manter; caso-mcp.py --vm inst --saida SAIDA/mcp'
    python lab/qemu/nuvem.py --iso ponte-iso-lite uefi sb bios instalar       # ISO de um release: só em repositório privado

--montar monta a ISO Full do commit na própria máquina e roda os casos nela, em ordem. A ISO não sai de lá: leva programa
fechado. Um caso que falha não para os outros, e cada um parte da VM como a instalação a deixou (lab/qemu/lote.py). A máquina
vale 6 horas; o que não couber sai como "pulado". Para testar mais ao mesmo tempo, dispare o comando duas vezes, com casos e
--id diferentes. --rapida comprime pouco a ISO, só para teste.

--iso usa a ISO (inteira ou em .parteNN) e o .sha256 de um release deste repositório, que não é apagado. Cada caso vai para uma
máquina, todos ao mesmo tempo, e para no primeiro roteiro que falhar.

Casos prontos: uefi, sb (Secure Boot) e bios dão boot na ISO; instalar instala, reinicia no disco, quebra e desfaz (rollback).
Só com --montar: agente, tela e sistema usam essa instalação (sem ela no pedido, instalam); fraca instala com Secure Boot na VM
de 4 GB e a deixa sem memória; antiga instala em BIOS num processador sem AVX2.
Caso próprio é NOME=ROTEIRO; ROTEIRO…: ISO vira o caminho da ISO e SAIDA a pasta dos relatórios.

Roda o que está commitado (--commit, padrão HEAD). Tudo chega em GROS_LAB/relatorios/<data>-nuvem/, com a saída em saida.txt.
Sai com 0 só se todos passarem.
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

TAMANHO = "--ram 4096 --cpus 2"          # o que cabe na máquina do repositório privado (2 processadores e 8 GB)
INSTALAR = f"instalar-iso.py ISO --nome inst --manter {TAMANHO}"
PRONTOS = {
    "uefi": [f"testar-iso.py ISO --firmware uefi {TAMANHO}"],
    "sb": [f"testar-iso.py ISO --firmware uefi --secureboot {TAMANHO}"],
    "bios": [f"testar-iso.py ISO --firmware bios {TAMANHO}"],
    "instalar": [INSTALAR, "testar-rollback.py inst --manter"],
}
# usam a VM do caso instalar; --manter porque sem ele o roteiro apaga a VM no fim
NA_INSTALADA = {
    "agente": ["caso-agente.py --vm inst --saida SAIDA/agente", "caso-mcp.py --vm inst --saida SAIDA/mcp",
               "testar-perfis.py inst --manter", "testar-mcp-sistema.py inst --manter"],
    "tela": ["caso-sessao.py --vm inst --saida SAIDA/sessao", "caso-tema-na-entrada.py --vm inst --saida SAIDA/tema-na-entrada",
             "testar-desktop.py --vm inst --saida SAIDA/agente-desktop", "caso-desktop.py --vm inst --saida SAIDA/desktop",
             "caso-janelas.py --vm inst --saida SAIDA/janelas"],
    "sistema": ["caso-discos.py --vm inst --saida SAIDA/discos", "testar-backup.py inst --manter",
                "testar-rotinas.py --vm inst --saida SAIDA/rotinas",
                "caso-corpus.py --vm inst --saida SAIDA/corpus"],
}
SO_MONTANDO = NA_INSTALADA | {
    "fraca": ["instalar-iso.py ISO --nome fraca --manter --perfil a-fraco --firmware uefi --secureboot",
              "caso-memoria.py --vm fraca --saida SAIDA/memoria --so guloso"],
    "antiga": ["instalar-iso.py ISO --nome antiga --manter --perfil b-simulado --firmware bios --ram 4096"],
}
SEIS_HORAS = 355         # o GitHub derruba a máquina nas 6 h, e aí nada volta
FORA_DO_LOTE = 15        # minutos do preparo dela e do envio dos relatórios


def ler_caso(texto: str, prontos: dict = PRONTOS) -> tuple[str, list[str]]:
    nome, igual, linhas = texto.partition("=")
    if not re.fullmatch(r"[a-z0-9-]{1,30}", nome):
        raise SystemExit(f"nome de caso só com minúsculas, números e hífen: {nome}")
    roteiros = [x.strip() for x in linhas.split(";") if x.strip()] if igual else prontos.get(nome)
    if not roteiros:
        raise SystemExit(f"caso desconhecido: {nome} (prontos: {', '.join(prontos)}; ou NOME=ROTEIRO; ROTEIRO)")
    return nome, roteiros


def comando(roteiros: list[str], modo: str = "rodar") -> str:
    return f"bash lab/qemu/na-nuvem.sh {modo} " + " ".join(shlex.quote(r) for r in roteiros)


def lote_montando(pedidos: list[str]) -> list[str]:
    """Os roteiros de todos os casos, numa ordem só. A VM é a do perfil a-normal inteira: esta máquina tem 16 GB."""
    prontos = PRONTOS | SO_MONTANDO
    nomes = [ler_caso(c, prontos)[0] for c in pedidos]
    roteiros = [r.replace(f" {TAMANHO}", "") for c in pedidos for r in ler_caso(c, prontos)[1]]
    if set(nomes) & set(NA_INSTALADA) and "instalar" not in nomes:
        primeiro = next(i for i, r in enumerate(roteiros) if any(r in x for x in NA_INSTALADA.values()))
        roteiros.insert(primeiro, INSTALAR.replace(f" {TAMANHO}", ""))
    return roteiros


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


def rodar_caso(nome: str, linha: str, ident: str, commit: str, a, pasta: Path, fim: dict) -> None:
    def diz(s):
        print(f"{time.strftime('%H:%M:%S')} {nome}: {s}", flush=True)
    rc = 98
    try:
        diz("enviado")
        rc, texto, url, durou, total = ponte.rodar(ident, commit, linha, a.limite, ["vm.tar.gz"], diz, a.iso, pasta)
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
    onde = ap.add_mutually_exclusive_group(required=True)
    onde.add_argument("--montar", action="store_true", help="monta a ISO Full do commit na máquina")
    onde.add_argument("--iso", default="", metavar="RELEASE")
    ap.add_argument("--rapida", action="store_true", help="com --montar: pouca compressão, só para teste")
    ap.add_argument("--commit", default="HEAD")
    ap.add_argument("--limite", type=int, help=f"minutos por máquina (padrão: 60; com --montar, {SEIS_HORAS})")
    ap.add_argument("--id", default="vm", help="começo do nome das máquinas no GitHub (padrão: vm)")
    a = ap.parse_args()
    a.limite = a.limite or (SEIS_HORAS if a.montar else 60)
    if a.montar:
        modo = f"montar-e-rodar {'--rapida ' if a.rapida else ''}{a.limite - FORA_DO_LOTE} --seguir"
        # a palavra chroot faz a ponte deixar pronto o Ubuntu limpo de onde sai a compilação
        casos = {"montada": comando(lote_montando(a.casos), modo) + "  # chroot"}
    else:
        casos = {nome: comando(roteiros) for nome, roteiros in map(ler_caso, a.casos)}
    commit = ponte.git("rev-parse", a.commit + "^{commit}")
    selo = f"{int(time.time()) % 1000000}"          # dois pedidos com o mesmo caso não se atropelam
    base, fim = LAB / "relatorios" / f"{time.strftime('%Y%m%d-%H%M%S')}-nuvem", {}
    fios = []
    for nome, linha in casos.items():
        pasta = base / nome
        pasta.mkdir(parents=True)
        fios.append(threading.Thread(target=rodar_caso, args=(nome, linha, f"{a.id}-{nome}-{selo}", commit, a, pasta, fim)))
        fios[-1].start()
    for f in fios:
        f.join()
    print("\n".join(f"{'passou' if rc == 0 else 'FALHOU'}  {nome}" for nome, rc in fim.items()))
    print(f"relatórios: {base}")
    return 0 if all(rc == 0 for rc in fim.values()) else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
