#!/usr/bin/env python3
"""Papéis de parede do GROS (ADR 0053): as imagens do Gustavo, em pares claro/escuro.

Cada pacote de papel do Plasma tem uma imagem de dia (contents/images) e uma de noite (contents/images_dark), nas proporções de
TAMANHOS. As imagens prontas ficam em theme/papeis/<imagem>/<LxA>.jpg e quem as faz, a partir das originais, é o
theme/preparar-papeis.py. O primeiro de PAPEIS é o padrão e vai no gros-theme (theme/identidade.py); os outros, no
gros-wallpapers, que chama este arquivo:

  python3 theme/parede.py DESTINO        escreve DESTINO/usr/share/wallpapers/GROS-*/ (todos menos o padrão)
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import NamedTuple

IMAGENS = Path(__file__).resolve().parent / "papeis"

# O Plasma (e a tela de login, com a mesma conta) usa a imagem de proporção mais perto da tela e corta a sobra dos dois lados.
# Com uma 16:9 só, a tela 16:10 e a 4:3 perderiam o focinho e a 21:9, a orelha e o queixo. A 1920x1080 é pela entrada na sessão:
# enquanto ninguém escolhe outro papel, o Plasma abre a imagem inteira antes de desenhar, e a 4K leva quatro vezes mais.
# E a 2560x1440 porque, sem ela, a tela desse tamanho empata entre as duas e o Plasma amplia a 1920x1080.
TAMANHOS = ((3840, 2160), (2560, 1440), (1920, 1080), (2560, 1600), (3440, 1440), (1600, 1200))


class Papel(NamedTuple):
    id: str          # pasta em /usr/share/wallpapers
    nome: str        # o que aparece na tela de escolha do Plasma
    escuro: str      # imagem de noite, em theme/papeis/
    claro: str       # imagem de dia


# Pares: o olho (ou o corpo) cai quase no mesmo lugar nas duas, para a troca do tema não dar um pulo. São 12 escuras e 10
# claras, então duas claras servem a dois pares.
PAPEIS = (
    Papel("GROS", "GROS Onça meio rosto 1 (padrão)", "escuro-meio-rosto-1", "claro-meio-rosto-1"),
    Papel("GROS-meio-rosto-2", "GROS Onça meio rosto 2", "escuro-meio-rosto-2", "claro-meio-rosto-2"),
    Papel("GROS-meio-rosto-3", "GROS Onça meio rosto 3", "escuro-meio-rosto-3", "claro-meio-rosto-2"),
    Papel("GROS-meio-rosto-4", "GROS Onça meio rosto 4", "escuro-meio-rosto-4", "claro-meio-rosto-4"),
    Papel("GROS-de-frente-1", "GROS Onça de frente 1", "escuro-de-frente-1", "claro-de-frente-1"),
    Papel("GROS-de-frente-2", "GROS Onça de frente 2", "escuro-de-frente-2", "claro-de-frente-2"),
    Papel("GROS-de-frente-3", "GROS Onça de frente 3", "escuro-de-frente-3", "claro-de-frente-3"),
    Papel("GROS-de-frente-4", "GROS Onça de frente 4", "escuro-de-frente-4", "claro-de-frente-4"),
    Papel("GROS-andando-1", "GROS Onça andando 1", "escuro-andando-1", "claro-andando-1"),
    Papel("GROS-andando-2", "GROS Onça andando 2", "escuro-andando-2", "claro-andando-2"),
    Papel("GROS-andando-3", "GROS Onça andando 3", "escuro-andando-3", "claro-andando-1"),
    Papel("GROS-andando-4", "GROS Onça andando 4 (vai e volta)", "escuro-andando-4", "claro-andando-4"),
)
PADRAO = PAPEIS[0]
# O olho do papel padrão, em alturas de tela: distância do centro à borda direita e ao alto. Nada pode cobri-lo (o cartão do
# login, por exemplo): os testes medem por aqui. OLHO_MEIO é o que ele ocupa para cada lado, com folga.
OLHO = {"escuro": (.191, .400), "claro": (.188, .453)}
OLHO_MEIO = .08
PASTAS = {"claro": "images", "escuro": "images_dark"}


def arquivo(papel: Papel, modo: str, tamanho: tuple[int, int]) -> Path:
    return IMAGENS / getattr(papel, modo) / f"{tamanho[0]}x{tamanho[1]}.jpg"


def metadados(papel: Papel, autor: str) -> str:
    return json.dumps({"KPlugin": {
        "Authors": [{"Name": autor}],
        "Id": papel.id,
        "License": "CC-BY-SA-4.0",
        "Name": papel.nome,
    }}, ensure_ascii=False, indent=4) + "\n"


def escrever(papel: Papel, autor: str, pasta: Path) -> None:
    """O pacote de papel inteiro em pasta/<id>/."""
    raiz = pasta / papel.id
    for modo, sub in PASTAS.items():
        (raiz / "contents" / sub).mkdir(parents=True, exist_ok=True)
        for t in TAMANHOS:
            origem = arquivo(papel, modo, t)
            shutil.copyfile(origem, raiz / "contents" / sub / origem.name)
    (raiz / "metadata.json").write_text(metadados(papel, autor), encoding="utf-8", newline="\n")


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    import gerar  # noqa: PLC0415 — mesmo diretório
    autor = gerar.ler_tokens(IMAGENS.parent.parent / "distro.conf")["distro"]["mantenedor"].split("<")[0].strip()
    for papel in PAPEIS[1:]:
        escrever(papel, autor, Path(sys.argv[1]) / "usr/share/wallpapers")
    return 0


if __name__ == "__main__":
    sys.exit(main())
