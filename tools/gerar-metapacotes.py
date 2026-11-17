#!/usr/bin/env python3
"""Gera os diretórios dos metapacotes (build/meta/<nome>/) a partir de packages/metapacotes.ini.

Cada metapacote vira: control + raiz/usr/share/gros/{flatpak,pipx,pendentes}/<nome>.list + postinst
(quando há serviço para deixar desligado). tools/build-deb.sh monta o .deb.

GROS_SEM_FORNECEDOR=1  -> pacotes de repositório de fornecedor (ROS, Anthropic...) viram Suggests.
"""
from __future__ import annotations

import configparser
import os
import shutil
import sys
import textwrap
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SAIDA = RAIZ / "build" / "meta"


def ler() -> configparser.ConfigParser:
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "packages" / "metapacotes.ini", encoding="utf-8")
    return cp


def lista(sec, chave: str) -> list[str]:
    return sec.get(chave, "").split()


def dobrar(campo: str, itens: list[str]) -> str:
    if not itens:
        return ""
    corpo = textwrap.fill(", ".join(itens), width=88, subsequent_indent=" ", break_long_words=False, break_on_hyphens=False)
    return f"{campo}: {corpo}\n"


POSTINST = """#!/bin/sh
set -e
# Gerado por tools/gerar-metapacotes.py — "instalado != rodando" (plano 7.1).
# Na primeira instalação, deixa estes serviços parados; ligar: gros svc start <nome>.
case "$1" in
    configure)
        if [ -z "$2" ]; then
            for u in %s; do
                systemctl disable "$u" >/dev/null 2>&1 || true
                if [ -d /run/systemd/system ]; then systemctl stop "$u" >/dev/null 2>&1 || true; fi
            done
        fi
        ;;
esac
exit 0
"""


def gerar(sem_fornecedor: bool) -> list[str]:
    cp = ler()
    if SAIDA.exists():
        shutil.rmtree(SAIDA)
    nomes = []
    for nome in cp.sections():
        s = cp[nome]
        d = SAIDA / nome
        (d / "raiz").mkdir(parents=True)
        depende = lista(s, "depende")
        fornecedor = lista(s, "fornecedor")
        metas = [f"{m} (= ${{versao}})" for m in lista(s, "metas")]
        sugere = []
        if sem_fornecedor:
            sugere += fornecedor
        else:
            depende = depende + fornecedor
        if nome not in ("gros-lite", "gros-full") and "gros-core" not in " ".join(metas):
            metas.insert(0, "gros-core (= ${versao})")
        descricao = s["descricao"]
        curta = descricao if len(descricao) <= 66 else descricao[:66].rsplit(" ", 1)[0].rstrip(" ,;—-:e") + "…"
        longa = [f"Metapacote do GROS (GR OS): {descricao}."]
        if lista(s, "flatpak"):
            longa.append("Parte dos programas vem por Flatpak: rode 'gros apps sync' depois de instalar.")
        if s.get("nota"):
            longa.append("Observação: " + " ".join(s["nota"].split()))
        corpo = "\n .\n".join(textwrap.fill(p, width=78, initial_indent=" ", subsequent_indent=" ") for p in longa)
        control = (
            f"Package: {nome}\n"
            "Architecture: all\n"
            f"Section: {s.get('secao', 'metapackages')}\n"
            "Priority: optional\n"
            + dobrar("Depends", metas + depende)
            + dobrar("Suggests", sugere)
            + f"Description: GROS — {curta}\n{corpo}\n"
        )
        (d / "control").write_text(control, encoding="utf-8")

        for campo, pasta in (("flatpak", "flatpak"), ("pipx", "pipx")):
            itens = lista(s, campo)
            if itens:
                alvo = d / "raiz" / "usr" / "share" / "gros" / pasta
                alvo.mkdir(parents=True)
                (alvo / f"{nome}.list").write_text("\n".join(itens) + "\n", encoding="utf-8")
        pend = []
        if s.get("compilar"):
            pend.append("compilar: " + " ".join(s["compilar"].split()))
        if s.get("nota"):
            pend.append("nota: " + " ".join(s["nota"].split()))
        if sem_fornecedor and fornecedor:
            pend.append("fornecedor (não instalado nesta montagem): " + " ".join(fornecedor))
        if pend:
            alvo = d / "raiz" / "usr" / "share" / "gros" / "pendentes"
            alvo.mkdir(parents=True)
            (alvo / f"{nome}.txt").write_text("\n".join(pend) + "\n", encoding="utf-8")
        if lista(s, "desligar"):
            (d / "postinst").write_text(POSTINST % " ".join(lista(s, "desligar")), encoding="utf-8")
            (d / "postinst").chmod(0o755)
        nomes.append(nome)
    return nomes


if __name__ == "__main__":
    sem = os.environ.get("GROS_SEM_FORNECEDOR", "0") == "1"
    for n in gerar(sem):
        print("meta:", n)
    if sem:
        print("AVISO: montagem SEM repositórios de fornecedor (ROS, Anthropic, Mozilla).", file=sys.stderr)
