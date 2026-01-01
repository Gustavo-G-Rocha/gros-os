#!/usr/bin/env python3
"""Compara duas galerias tela a tela e desenha a diferença (plano 11 "Visual"; ADR 0042).

    python theme/comparar.py APROVADA NOVA [--saida PASTA] [--tolerancia N] [--area PIXELS]

Cada PNG de APROVADA é comparado com o de mesmo nome em NOVA. Pixel conta como diferente quando algum canal muda
mais que a tolerância; a tela é reprovada quando a conta passa de --area. Ficam de fora os retângulos em "mascaras"
no telas.json das duas pastas (relógio, contagem, cursor), que o lab/vbox/galeria.py escreve.
Para cada tela que mudou, sai em --saida (padrão: NOVA/diferencas) a tela nova escurecida, com o que mudou em
magenta, a caixa em volta e as máscaras em cinza.

Sai 0 se nada mudou, 1 se alguma tela mudou, sumiu ou é nova, e 2 se não dá para comparar (não há base).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import imagem  # noqa: E402

TOLERANCIA = 2      # por canal, em 255; o arredondamento da captura encolhida (Imagem.erro) soma por cima
AREA = 60           # pixels: menos que um ícone de 16 px mudar de cor, mais que um resto de cursor
MARCA, CINZA = b"\xff\x00\xff", b"\x60\x60\x60"


class Diferenca(NamedTuple):
    pixels: int
    caixa: tuple[int, int, int, int] | None      # x0, y0, x1, y1 (x1 e y1 de fora)
    linhas: dict[int, list[int]]                 # y -> os x que mudaram


def retangulo(m, w: int, h: int) -> tuple[int, int, int, int]:
    """[x, y, largura, altura] -> (x0, y0, x1, y1) dentro da imagem. x ou y negativo conta da borda direita ou de baixo."""
    x, y, lw, lh = m
    x, y = x + w if x < 0 else x, y + h if y < 0 else y
    return max(0, x), max(0, y), min(w, x + lw), min(h, y + lh)


def _pintar(rgb: bytearray, w: int, ret, cor: bytes) -> None:
    x0, y0, x1, y1 = ret
    if x1 > x0:
        for y in range(y0, y1):
            rgb[(y * w + x0) * 3:(y * w + x1) * 3] = cor * (x1 - x0)


def comparar_imagens(a: imagem.Imagem, b: imagem.Imagem, mascaras=(), tolerancia: int = TOLERANCIA) -> Diferenca:
    if (a.w, a.h) != (b.w, b.h):
        raise ValueError(f"tamanhos diferentes: {a.w}x{a.h} e {b.w}x{b.h}")
    ra, rb = bytearray(a.rgb), bytearray(b.rgb)
    for m in mascaras:
        for rgb in (ra, rb):
            _pintar(rgb, a.w, retangulo(m, a.w, a.h), b"\0\0\0")
    limite, passo, linhas = tolerancia + a.erro + b.erro, a.w * 3, {}
    for y in range(a.h):
        la, lb = ra[y * passo:(y + 1) * passo], rb[y * passo:(y + 1) * passo]
        if la != lb:
            xs = sorted({i // 3 for i, (p, q) in enumerate(zip(la, lb)) if p != q and abs(p - q) > limite})
            if xs:
                linhas[y] = xs
    if not linhas:
        return Diferenca(0, None, {})
    return Diferenca(sum(map(len, linhas.values())),
                     (min(xs[0] for xs in linhas.values()), min(linhas), max(xs[-1] for xs in linhas.values()) + 1,
                      max(linhas) + 1), linhas)


def desenhar(nova: imagem.Imagem, dif: Diferenca, mascaras=()) -> imagem.Imagem:
    rgb = bytearray(nova.rgb.translate(bytes(v * 2 // 5 for v in range(256))))
    for m in mascaras:
        _pintar(rgb, nova.w, retangulo(m, nova.w, nova.h), CINZA)
    for y, xs in dif.linhas.items():
        for x in xs:
            i = (y * nova.w + x) * 3
            rgb[i:i + 3] = MARCA
    if dif.caixa:
        x0, y0, x1, y1 = dif.caixa
        x0, y0, x1, y1 = max(0, x0 - 4), max(0, y0 - 4), min(nova.w, x1 + 4), min(nova.h, y1 + 4)
        for r in ((x0, y0, x1, y0 + 1), (x0, y1 - 1, x1, y1), (x0, y0, x0 + 1, y1), (x1 - 1, y0, x1, y1)):
            _pintar(rgb, nova.w, r, MARCA)
    return imagem.Imagem(nova.w, nova.h, bytes(rgb))


def ler_telas(pasta: Path) -> dict[str, dict]:
    """O telas.json da galeria, por arquivo. Pasta sem ele (a do make galeria) vale: só não tem máscara."""
    f = Path(pasta) / "telas.json"
    if not f.exists():
        return {}
    return {t["arquivo"]: t for t in json.loads(f.read_text(encoding="utf-8"))["telas"]}


def comparar_pastas(base: Path, nova: Path, saida: Path, tolerancia: int = TOLERANCIA, area: int = AREA) -> list[dict]:
    """Uma linha por tela: {arquivo, estado, pixels, caixa, diferenca, motivo}. Só "igual" e "nao_se_aplica" passam."""
    base, nova, saida = Path(base), Path(nova), Path(saida)
    ta, tb = ler_telas(base), ler_telas(nova)
    nomes_a, nomes_b = ({p.name for p in d.glob("*.png")} for d in (base, nova))
    linhas = []
    for nome in sorted(nomes_a | nomes_b):
        r = {"arquivo": nome, "estado": "igual", "pixels": 0, "caixa": None, "diferenca": None, "motivo": ""}
        linhas.append(r)
        velho = saida / nome
        if velho.exists():
            velho.unlink()
        if nome not in nomes_b:
            fora = tb.get(nome, {}).get("estado") == "nao_se_aplica"
            r.update(estado="nao_se_aplica" if fora else "falta", motivo=tb.get(nome, {}).get("motivo", "não saiu desta vez"))
            continue
        if nome not in nomes_a:
            r.update(estado="nova", motivo="não está na galeria aprovada")
            continue
        a, b = imagem.ler(base / nome), imagem.ler(nova / nome)
        if (a.w, a.h) != (b.w, b.h):
            r.update(estado="mudou", motivo=f"tamanho: era {a.w}x{a.h}, agora é {b.w}x{b.h}")
            continue
        mascaras = [*ta.get(nome, {}).get("mascaras", []), *tb.get(nome, {}).get("mascaras", [])]
        dif = comparar_imagens(a, b, mascaras, tolerancia)
        r.update(pixels=dif.pixels, caixa=dif.caixa)
        if dif.pixels > area:
            saida.mkdir(parents=True, exist_ok=True)
            imagem.escrever(saida / nome, desenhar(b, dif, mascaras))
            r.update(estado="mudou", diferenca=str(saida / nome),
                     motivo=f"{dif.pixels} pixels ({100 * dif.pixels / (a.w * a.h):.2f}%) entre "
                            f"({dif.caixa[0]}, {dif.caixa[1]}) e ({dif.caixa[2]}, {dif.caixa[3]})")
    return linhas


def reprovadas(linhas: list[dict]) -> list[dict]:
    return [r for r in linhas if r["estado"] not in ("igual", "nao_se_aplica")]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("aprovada", type=Path)
    ap.add_argument("nova", type=Path)
    ap.add_argument("--saida", type=Path, help="onde pôr as imagens da diferença (padrão: NOVA/diferencas)")
    ap.add_argument("--tolerancia", type=int, default=TOLERANCIA, help=f"por canal, de 0 a 255 (padrão {TOLERANCIA})")
    ap.add_argument("--area", type=int, default=AREA, help=f"pixels diferentes que ainda passam (padrão {AREA})")
    a = ap.parse_args()
    for pasta, oque in ((a.aprovada, "galeria aprovada"), (a.nova, "galeria nova")):
        if not any(pasta.glob("*.png")):
            print(f"não há {oque} em {pasta}. A base só existe depois do ok do Gustavo (ADR 0042).", file=sys.stderr)
            return 2
    linhas = comparar_pastas(a.aprovada, a.nova, a.saida or a.nova / "diferencas", a.tolerancia, a.area)
    for r in linhas:
        print(f"{r['estado']:14s} {r['arquivo']:36s} {r['motivo']}")
        if r["diferenca"]:
            print(f"{'':14s} {r['diferenca']}")
    ruins = reprovadas(linhas)
    print(f"{len(linhas)} telas, {len(ruins)} para olhar")
    return 1 if ruins else 0


if __name__ == "__main__":
    sys.exit(main())
