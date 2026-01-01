#!/usr/bin/env python3
"""Faz theme/papeis/ a partir das imagens originais do Gustavo (5504x3072), que não ficam no repositório.

  python theme/preparar-papeis.py PASTA_DAS_ORIGINAIS [imagem ...]      precisa de Pillow e NumPy; roda em qualquer sistema

Só é preciso rodar de novo para trocar uma imagem: ponha o nome dela em ORIGINAIS. O corte é sempre encostado na direita,
onde está a onça. Na 21:9 a imagem original é estreita demais, e cada grupo tem a sua saída:
  meio-rosto  o rosto toma a altura inteira, então o fundo liso da esquerda é esticado e a onça fica como está
  de-frente   corta igual em cima e embaixo (a cabeça mais alta entra justa)
  andando     corta só em cima, para as patas ficarem
O JPEG sai sem metadado nenhum.
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parede  # noqa: E402

QUALIDADE = 90            # sem subamostrar cor; nesta qualidade o degradê escuro não faz faixa (ADR 0053)
LIVRE = .60               # fração da esquerda que pode esticar no meio-rosto: não chega à onça em nenhuma das sete
CORTE_NO_ALTO = {"de-frente": .5, "andando": 1.0}      # na 21:9: quanto do que sobra na altura sai de cima

ORIGINAIS = {
    "escuro-meio-rosto-1": "gros-escuro-A-v4", "claro-meio-rosto-1": "gros-claro-A-v1",
    "escuro-meio-rosto-2": "gros-escuro-A-v1", "claro-meio-rosto-2": "gros-claro-A-v3",
    "escuro-meio-rosto-3": "gros-escuro-A-v2",
    "escuro-meio-rosto-4": "gros-escuro-A-v3", "claro-meio-rosto-4": "gros-claro-A-v4",
    "escuro-de-frente-1": "gros-escuro-B-v1", "claro-de-frente-1": "gros-claro-B-v1",
    "escuro-de-frente-2": "gros-escuro-B-v2", "claro-de-frente-2": "gros-claro-B-v2",
    "escuro-de-frente-3": "studio-1797971095547", "claro-de-frente-3": "gros-claro-B-v3",
    "escuro-de-frente-4": "studio-1797971106980", "claro-de-frente-4": "gros-claro-B-v4",
    "escuro-andando-1": "gros-escuro-C-v2", "claro-andando-1": "gros-claro-C-v2",
    "escuro-andando-2": "gros-escuro-C-v3", "claro-andando-2": "gros-claro-C-v4",
    "escuro-andando-3": "gros-escuro-C-v4",
    "escuro-andando-4": "gros-escuro-C-v1", "claro-andando-4": "gros-claro-C-v1",
}


def esticar(im: Image.Image, largura: int) -> Image.Image:
    """Alarga a imagem até 'largura' puxando só o lado esquerdo. O passo cresce aos poucos a partir da junção, sem emenda."""
    w, livre = im.width, LIVRE * im.width
    alvo = livre + largura - w                                   # a parte esquerda passa a ocupar isto
    k = 1 - livre / alvo
    x = np.arange(largura) + .5
    t = np.clip((alvo - x) / alvo, 0, 1)                         # 0 na junção, 1 na borda esquerda
    origem = np.clip(np.where(x >= alvo, x - (largura - w), livre - alvo * (t - k * t * t)) - .5, 0, w - 1)
    i = np.floor(origem).astype(int)
    f = (origem - i)[None, :, None].astype(np.float32)
    a = np.asarray(im, dtype=np.float32)
    return Image.fromarray((a[:, i] * (1 - f) + a[:, np.minimum(i + 1, w - 1)] * f + .5).astype(np.uint8))


def enquadrar(im: Image.Image, grupo: str, tamanho: tuple[int, int]) -> Image.Image:
    larg, alt = tamanho
    w = round(im.height * larg / alt)
    if w <= im.width:
        im = im.crop((im.width - w, 0, im.width, im.height))
    elif grupo == "meio-rosto":
        im = im.resize((round(im.width * alt / im.height), alt), Image.Resampling.LANCZOS)
        return esticar(im, larg)
    else:
        h = round(im.width * alt / larg)
        y = round((im.height - h) * CORTE_NO_ALTO.get(grupo, .5))
        im = im.crop((0, y, im.width, y + h))
    return im.resize(tamanho, Image.Resampling.LANCZOS)


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    total = 0
    for nome in sys.argv[2:] or ORIGINAIS:
        with Image.open(Path(sys.argv[1]) / f"{ORIGINAIS[nome]}.png") as im:
            im = im.convert("RGB")
        im.info.clear()
        pasta = parede.IMAGENS / nome
        pasta.mkdir(parents=True, exist_ok=True)
        for t in parede.TAMANHOS:
            sai = pasta / f"{t[0]}x{t[1]}.jpg"
            enquadrar(im, nome.split("-", 1)[1].rsplit("-", 1)[0], t).save(sai, quality=QUALIDADE, subsampling=0, optimize=True)
            total += sai.stat().st_size
        print(nome, sum(p.stat().st_size for p in pasta.iterdir()) // 1024, "KB", flush=True)
    print(f"total: {total / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
