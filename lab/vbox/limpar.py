#!/usr/bin/env python3
"""Apaga o que sobra em GROS_LAB até caber na cota de disco (plano 9.5.2).

    python lab/gros-lab limpar                   # mostra a lista e pede confirmação
    python lab/gros-lab limpar --sem-perguntar   # para a rodada agendada

Só apaga, nesta ordem e só até caber: pasta de VM de teste que não está mais no VirtualBox; ISO velha (ficam as duas
mais novas de cada edição, a citada no último relatório do Portão ou num relatório aprovado, e a que está numa VM);
captura de tela solta de VM. Forja, chaves, relatórios e VMs registradas nunca entram na lista.
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

import vm

ISO = re.compile(r"gros-([a-z]+)-.*\.iso$")
MANTER_ISOS = 2


def isos_citadas() -> str:
    relatorios = sorted((vm.LAB / "relatorios").glob("portao-*.md"))
    textos = [(r.read_text(encoding="utf-8"), r == relatorios[-1]) for r in relatorios]
    return "\n".join(t for t, ultimo in textos if ultimo or re.search(r"\[[xX]\]", t))


def isos_que_sobram() -> list[Path]:
    por_edicao: dict[str, list[Path]] = {}
    for i in (vm.LAB / "iso").glob("*.iso"):
        if m := ISO.match(i.name):
            por_edicao.setdefault(m.group(1), []).append(i)
    citadas = isos_citadas()
    em_vm = {Path(v).name for n in vm.vms_do_lab() for v in vm.info_exata(n).values() if v.endswith(".iso")}
    sobra = [i for lista in por_edicao.values()
             for i in sorted(lista, key=lambda p: p.stat().st_mtime, reverse=True)[MANTER_ISOS:]]
    return sorted((i for i in sobra if i.name not in citadas and i.name not in em_vm), key=lambda p: p.stat().st_mtime)


def candidatos() -> list[Path]:
    registradas = set(vm.vms_do_lab())
    pastas = [d for d in (vm.LAB / "vms").glob(vm.PREFIXO + "*") if d.is_dir()]
    capturas = sorted((f for d in pastas if d.name in registradas for f in (d / "telas").glob("*.png")),
                      key=lambda p: p.stat().st_mtime)
    return [d for d in pastas if d.name not in registradas] + isos_que_sobram() + capturas


def permitido(p: Path) -> bool:
    """Última barreira antes de apagar: o caminho real tem de cair em iso/ ou numa VM de teste, dentro de GROS_LAB."""
    try:
        partes = p.resolve(strict=True).relative_to(vm.LAB.resolve()).parts
    except (OSError, ValueError):
        return False
    return (len(partes) == 2 and partes[0] == "iso" and partes[1].endswith(".iso")) or \
           (len(partes) >= 2 and partes[0] == "vms" and partes[1].startswith(vm.PREFIXO))


def apagar(p: Path) -> None:
    if not permitido(p):
        raise SystemExit(f"recusado: {p} não é coisa que o limpar possa apagar")
    if p.is_dir():
        shutil.rmtree(p)
    else:
        p.unlink()
        Path(f"{p}.json").unlink(missing_ok=True)


def limpar(sem_perguntar: bool, perguntar=input) -> int:
    lim = vm.limites()
    alvo = int((lim["disco_max_gb"] - lim["disco_folga_gb"]) * 2**30)      # sobra lugar para criar uma VM
    uso = vm.uso_do_lab()
    total = sum(uso.values())
    print(f"{vm.LAB} usa {vm.conta_do_disco(uso)}; a cota é {lim['disco_max_gb']:.0f} GB, com {lim['disco_folga_gb']:.0f} livres para uma VM")
    lista, sobra = [], total
    for p in candidatos():
        if sobra <= alvo:
            break
        if permitido(p):
            n = vm.tamanho(p) if p.is_dir() else p.stat().st_size
            lista.append((p, n))
            sobra -= n
    if not lista:
        print("cabe na cota: nada a apagar" if total <= alvo else "não cabe na cota, e não há nada que o limpar possa apagar")
        return 0 if total <= alvo else 1
    print("\n".join(f"  {n / 2**20:9.0f} MB  {p}" for p, n in lista))
    if not sem_perguntar and perguntar('digite "apagar" para apagar esta lista: ').strip() != "apagar":
        print("nada foi apagado")
        return 1
    for p, _ in lista:
        apagar(p)
    print(f"apagados {len(lista)} itens; ficou em {sobra / 2**30:.0f} GB" + ("" if sobra <= alvo else ", ainda acima da cota"))
    return 0 if sobra <= alvo else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sem-perguntar", action="store_true")
    return limpar(ap.parse_args().sem_perguntar)


if __name__ == "__main__":
    sys.exit(main())
