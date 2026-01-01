"""De quem é um arquivo desta máquina e onde ele nasce no gros-os (ADR 0037). Usado pelo distro_fonte e pelo distro_propor.

A origem vem de /usr/share/gros/origens/<pacote>.tsv, que o build põe em cada .deb (tools/origens.py).
"""
from __future__ import annotations

import hashlib
import os
import re

from .. import config
from ..registro import ErroFerramenta
from . import _comum as c

LEGADO = re.compile(r"^/(bin|sbin|lib|lib64)/")          # links para /usr: o dpkg guarda o caminho de /usr


def pasta_dos_mapas() -> str:
    return config.var("GROS_ORIGENS", "/usr/share/gros/origens")


def _dono(ctx, caminho: str) -> str | None:
    """Pacote dono pelo dpkg (arquivo, conffile ou link), ou None."""
    r = ctx.rodar(["dpkg-query", "-S", "--", re.sub(r"([*?\[\\])", r"\\\1", caminho)], timeout=30)
    for linha in r.out.splitlines():
        # "diversion by X from: /usr/bin/y" não é dono; "a, b: /usr/share/x" é pasta de vários
        pacotes, sep, arq = linha.partition(": ")
        if sep and arq == caminho and not linha.startswith("diversion by "):
            return pacotes.split(", ")[0].split(":")[0]
    return None


def dono(ctx, caminho: str) -> tuple[str, str | None]:
    """(caminho como o dpkg conhece, pacote). Se o próprio caminho não é de ninguém, segue os links."""
    caminho = os.path.normpath(caminho)
    candidatos = [caminho] + (["/usr" + caminho] if LEGADO.match(caminho) else [])
    pasta, nome = os.path.split(caminho)
    candidatos += [os.path.join(os.path.realpath(pasta), nome), os.path.realpath(caminho)]
    for p in dict.fromkeys(candidatos):
        pacote = _dono(ctx, p)
        if pacote:
            return p, pacote
    return caminho, None


def origem(pacote: str, caminho: str) -> tuple[str, str] | None:
    """(origem no gros-os, tipo) pelo mapa do pacote instalado."""
    for linha in (c.ler(os.path.join(pasta_dos_mapas(), pacote + ".tsv"), 8_000_000) or "").splitlines():
        campos = linha.split("\t")
        if len(campos) == 3 and campos[0] == caminho:
            return campos[1], campos[2]
    return None


def soma_original(ctx, pacote: str, caminho: str) -> str | None:
    """md5 do arquivo como veio no pacote (o dpkg guarda; conffile fica numa lista à parte)."""
    r = ctx.rodar(["dpkg-query", "-W", "-f=${Conffiles}\n", "--", pacote], timeout=30)
    for linha in r.out.splitlines():
        campos = linha.split()
        if len(campos) >= 2 and campos[0] == caminho:
            return campos[1]
    r = ctx.rodar(["dpkg-query", "--control-show", pacote, "md5sums"], timeout=30, limite=8_000_000)
    return next((l.split(None, 1)[0] for l in r.out.splitlines() if l.split(None, 1)[1:] == [caminho.lstrip("/")]), None)


def md5(dados: bytes) -> str:
    return hashlib.md5(dados, usedforsecurity=False).hexdigest()


def situacao(ctx, pacote: str, caminho: str) -> str:
    """original, alterado, sumiu ou não sei (arquivo que só o root lê)."""
    if os.path.islink(caminho):
        return "original"                                # o dpkg não guarda para onde o link apontava
    if not os.path.lexists(caminho):
        return "sumiu"
    # uma linha só para o que mudou: "??5?????? c /etc/x"; sem linha, confere
    r = ctx.rodar(["dpkg", "--verify", pacote], timeout=60)
    linha = next((l for l in r.out.splitlines() if l.split(" ", 1)[-1].strip().removeprefix("c ").strip() == caminho), None)
    if linha is None:
        return "original"
    return "alterado" if linha[2:3] == "5" and os.access(caminho, os.R_OK) else "sumiu" if linha.startswith("missing") else "não sei"


ONDE_MEXER = {
    "copia": "mude este arquivo do repositório",
    "token": "gerado: mude o token no distro.conf (cores, fontes, forma) e rode make tema; se não for questão de token, o "
             "gerador é theme/gerar.py ou theme/identidade.py. Nunca o arquivo pronto",
    "meta": "vem desta seção do metapacotes.ini",
    "gerado": "quem escreve o arquivo é este script: mude nele",
}


def exigir_legivel(caminho: str) -> bytes:
    try:
        with open(caminho, "rb") as f:
            dados = f.read(1_000_001)
    except OSError as e:
        raise ErroFerramenta(f"não consegui ler {caminho}: {e.strerror}")
    if len(dados) > 1_000_000:
        raise ErroFerramenta(f"{caminho} tem mais de 1 MB: leve à mão")
    return dados
