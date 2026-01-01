#!/usr/bin/env python3
"""Gera os diretórios dos metapacotes (build/meta/<nome>/) a partir de packages/metapacotes.ini.

Cada metapacote vira: control + raiz/usr/share/gros/{flatpak,pipx,externos}/<nome>.list + pendentes/<nome>.txt + postinst
(quando há serviço para deixar desligado). tools/build-deb.sh monta o .deb.

O que não é do apt (Flatpak, pipx, externo) e o `aviso` vão também em campos Gros-* do control: o `gros install` os lê
com `apt-cache show`, antes de baixar o pacote, para dizer o tamanho e avisar (ADR 0024).

GROS_SEM_FORNECEDOR=1  -> pacotes de repositório de fornecedor (ROS, Anthropic...) viram Suggests,
                          e também os "nosso" e "nosso_recomenda" (compilados pelo GROS em dist/ros/, dependem do ROS).
Metapacote com campo `fornecedor` depende também do gros-repos (os repositórios e as chaves; ADR 0007).
Programas de terceiros montados por tools/externos.py (campo `externo`, ADR 0016) são Recommends: onde há o .deb (a
montagem da ISO Full) o apt instala; onde não há, o metapacote instala sem ele e o `gros install` busca no fornecedor.
GROS_SEM_EXTERNOS=1    -> viram Suggests. GROS_SEM_FORNECEDOR=1 também os rebaixa.
"""
from __future__ import annotations

import configparser
import os
import shutil
import subprocess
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


def dobrar(campo: str, itens: list[str], sep: str = ", ") -> str:
    if not itens:
        return ""
    return textwrap.fill(f"{campo}: {sep.join(itens)}", width=88, subsequent_indent=" ", break_long_words=False,
                         break_on_hyphens=False) + "\n"


def com_tamanho(externo: str) -> str:
    """nome=bytes do download, da receita; só o nome quando ela não diz."""
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "externos" / externo / "receita.ini", encoding="utf-8")
    soma = sum(int(cp[s].get("tamanho", "0")) for s in cp.sections() if s.split(".")[0] == "fonte")
    return f"{externo}={soma}" if soma else externo


POSTINST = """#!/bin/sh
set -e
# Gerado por tools/gerar-metapacotes.py — "instalado != rodando" (plano 7.1; ADR 0025).
# Na primeira instalação, deixa estes serviços parados; ligar: gros svc start <nome>.
sc() { systemctl "$@" >/dev/null 2>&1 || true; }
case "$1" in
    configure)
        if [ -z "$2" ]; then
            for u in %(parados)s; do
                case "$u" in usuario:*) sc --global disable "${u#usuario:}"; continue ;; esac
                sc disable "$u"
                if [ -d /run/systemd/system ]; then sc stop "$u"; fi
            done
            # depois de todos: desligar o .service leva junto o que está no Also= dele (cups.socket, cups.path)
            for u in %(ligados)s; do
                sc enable "$u"
                if [ -d /run/systemd/system ]; then sc start "$u"; fi
            done
        fi
        ;;
esac
exit 0
"""


def postinst(desligar: list[str], por_soquete: list[str]) -> str:
    """por_soquete: x.service é desligado e dá lugar ao x.socket; outro nome (cups.path) só fica ligado."""
    servicos = [u for u in por_soquete if u.endswith(".service")]
    ligados = [u[:-len(".service")] + ".socket" if u in servicos else u for u in por_soquete]
    return POSTINST % {"parados": " ".join(desligar + servicos), "ligados": " ".join(ligados)}


def gerar(sem_fornecedor: bool, sem_externos: bool = False) -> list[str]:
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
        nosso = lista(s, "nosso")           # compilados pelo GROS (tools/ros-deb -> dist/ros/)
        nosso_recomenda = lista(s, "nosso_recomenda")       # idem, mas a falta dele não impede o metapacote
        externo = lista(s, "externo")
        metas = [f"{m} (= ${{versao}})" for m in lista(s, "metas")]
        recomenda = [f"{m} (= ${{versao}})" for m in lista(s, "metas_opcionais")]
        sugere = []
        if fornecedor:
            # quem traz programa de fornecedor traz junto os repositórios dele, com as chaves conferidas (ADR 0007)
            (sugere if sem_fornecedor else metas).append("gros-repos (= ${versao})")
        if sem_fornecedor:
            sugere += fornecedor + nosso + nosso_recomenda
        else:
            depende = depende + fornecedor + nosso
            recomenda += nosso_recomenda
        rebaixar_externos = sem_fornecedor or sem_externos
        if rebaixar_externos:
            sugere += externo
        else:
            recomenda += externo
        if externo:
            metas.append("gros-externos (= ${versao})")
        # sem a ferramenta, a lista do metapacote não teria como ser instalada
        depende += [c for c in ("flatpak", "pipx") if lista(s, c) and c not in depende]
        if nome not in ("gros-lite", "gros-full") and "gros-core" not in " ".join(metas):
            metas.insert(0, "gros-core (= ${versao})")
        descricao = s["descricao"]
        curta = descricao if len(descricao) <= 66 else descricao[:66].rsplit(" ", 1)[0].rstrip(" ,;—-:e") + "…"
        longa = [f"Metapacote do GROS (GR OS): {descricao}."]
        if lista(s, "flatpak"):
            longa.append("Parte dos programas vem por Flatpak. O 'gros install' já os traz; quem instala direto pelo "
                         "apt roda 'gros apps sync' depois.")
        if s.get("aviso"):
            longa.append("Aviso: " + " ".join(s["aviso"].split()))
        if s.get("nota"):
            longa.append("Observação: " + " ".join(s["nota"].split()))
        corpo = "\n .\n".join(textwrap.fill(p, width=78, initial_indent=" ", subsequent_indent=" ") for p in longa)
        control = (
            f"Package: {nome}\n"
            "Architecture: all\n"
            f"Section: {s.get('secao', 'metapackages')}\n"
            "Priority: optional\n"
            + dobrar("Depends", metas + depende)
            + dobrar("Recommends", recomenda)
            + dobrar("Suggests", sugere)
            + dobrar("Gros-Flatpak", lista(s, "flatpak"), " ")
            + dobrar("Gros-Pipx", lista(s, "pipx"), " ")
            + dobrar("Gros-Externo", [com_tamanho(e) for e in externo], " ")
            + dobrar("Gros-Aviso", s.get("aviso", "").split(), " ")
            + f"Description: GROS — {curta}\n{corpo}\n"
        )
        (d / "control").write_text(control, encoding="utf-8")

        for campo, pasta in (("flatpak", "flatpak"), ("pipx", "pipx"), ("externo", "externos")):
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
        compilados = nosso + nosso_recomenda
        if sem_fornecedor and compilados:
            pend.append("compilado pelo GROS (não instalado nesta montagem): " + " ".join(compilados))
        if rebaixar_externos and externo:
            pend.append("externo (não vem do apt nesta montagem; gros apps sync busca no fornecedor): " + " ".join(externo))
        if pend:
            alvo = d / "raiz" / "usr" / "share" / "gros" / "pendentes"
            alvo.mkdir(parents=True)
            (alvo / f"{nome}.txt").write_text("\n".join(pend) + "\n", encoding="utf-8")
        if lista(s, "desligar") or lista(s, "por_soquete"):
            (d / "postinst").write_text(postinst(lista(s, "desligar"), lista(s, "por_soquete")), encoding="utf-8")
            (d / "postinst").chmod(0o755)
        nomes.append(nome)
    return nomes


if __name__ == "__main__":
    sem = os.environ.get("GROS_SEM_FORNECEDOR", "0") == "1"
    sem_ext = os.environ.get("GROS_SEM_EXTERNOS", "0") == "1"
    for n in gerar(sem, sem_ext):
        print("meta:", n)
    # gancho "preparar" de pacote que só existe com um arquivo do Gustavo (gros-archive-keyring, ADR 0018):
    # roda depois de recriar build/meta e antes de o tools/build-deb.sh procurar os control
    for p in sorted((RAIZ / "packages").glob("*/preparar")):
        if subprocess.run(["bash", str(p), str(SAIDA), str(RAIZ)]).returncode != 0:
            sys.exit(f"ERRO: o gancho {p.relative_to(RAIZ)} falhou (mensagem acima)")
    if sem:
        print("AVISO: montagem SEM repositórios de fornecedor (ROS, Anthropic, Mozilla).", file=sys.stderr)
    if sem or sem_ext:
        print("AVISO: programas externos (RStudio, Arduino IDE...) só sugeridos nesta montagem.", file=sys.stderr)
