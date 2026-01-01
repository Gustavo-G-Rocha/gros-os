#!/usr/bin/env python3
"""Acha na foto da tela de partições do Calamares onde clicar: as opções (as bolinhas) e a barra "Atual".

A altura de cada opção muda com o tema, a fonte e quantas opções o Calamares oferece (com um Windows no disco são quatro),
então posição fixa não serve. Quem usa: testar-dual-boot.py, na VM, e tests/instalador-freio.sh:

    python3 lab/vbox/tela_calamares.py FOTO.png X Y LARGURA         # janela em X,Y; LARGURA é a da coluna da esquerda
    -> "63 112 163 213" (o centro de cada opção) e, na linha de baixo, o centro da barra (ou nada)

A janela tem 1024x720 por dentro, que é o tamanho com que o Calamares abre.
"""
from __future__ import annotations

import collections
import sys
from pathlib import Path

LARGURA = 1024
FOLGA = 12                      # quanto uma cor tem de se afastar do fundo para contar


def _fundo_e_linhas(img, x0: int, x1: int, y0: int, y1: int):
    """A cor mais comum do retângulo e, para cada linha dele, que fração dos pontos não é essa cor."""
    linhas = [list(img.pontos((x0, y, x1 - x0, 1), 1)) for y in range(y0, y1)]
    fundo = collections.Counter(p for lin in linhas for p in lin).most_common(1)[0][0]
    return fundo, [_fora(lin, fundo) for lin in linhas]


def _fora(linha, fundo) -> float:
    return sum(max(abs(a - b) for a, b in zip(p, fundo)) > FOLGA for p in linha) / len(linha)


def opcoes(img, x: int, y: int, coluna: int) -> list[int]:
    """O centro (y) de cada bolinha, de cima para baixo. Ficam a uns 16 px da coluna da esquerda."""
    y0 = y + 45                                                 # abaixo da escolha do disco
    _, linhas = _fundo_e_linhas(img, x + coluna + 8, x + coluna + 25, y0, y + 485)
    achadas, inicio = [], None
    for i, fora in enumerate([*linhas, 0.0]):
        if fora and inicio is None:
            inicio = i
        elif not fora and inicio is not None:
            if 10 <= i - inicio <= 24:                          # o tamanho de uma bolinha
                achadas.append(y0 + (inicio + i - 1) // 2)
            inicio = None
    return achadas


def barra_atual(img, x: int, y: int, coluna: int) -> int | None:
    """O centro (y) da barra que mostra o disco como ele está hoje."""
    fundo, _ = _fundo_e_linhas(img, x + coluna + 8, x + coluna + 25, y + 45, y + 485)
    x0, x1 = extremos(x, coluna)
    seguidas = 0
    for yy in range(y + 490, y + 700):
        cheia = _fora(list(img.pontos((x0, yy, x1 - x0, 1), 2)), fundo) > 0.95
        seguidas = seguidas + 1 if cheia else 0
        if seguidas == 14:                                      # a linha que separa as opções tem 1 px; a barra, uns 30
            return yy
    return None


def extremos(x: int, coluna: int) -> tuple[int, int]:
    """Onde a barra começa e acaba."""
    return x + coluna + 62, x + LARGURA - 10


def main() -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from desktop_comum import Imagem
    img, (x, y, coluna) = Imagem(Path(sys.argv[1])), map(int, sys.argv[2:5])
    print(*opcoes(img, x, y, coluna))
    print(barra_atual(img, x, y, coluna) or "")


if __name__ == "__main__":
    main()
