"""Leitor mínimo de PNG (só biblioteca padrão) para os testes conferirem pixels dos assets gerados.

Aceita o que o rsvg-convert escreve: 8 bits, RGB ou RGBA, sem entrelaçamento.
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path


def dimensoes(caminho: Path) -> tuple[int, int]:
    with open(caminho, "rb") as f:
        cab = f.read(24)
    assert cab[:8] == b"\x89PNG\r\n\x1a\n", caminho
    return struct.unpack(">II", cab[16:24])


def cabecalho(caminho: Path) -> tuple[int, int, int, int, int]:
    """(largura, altura, bits por canal, tipo de cor, entrelaçamento) do IHDR."""
    with open(caminho, "rb") as f:
        cab = f.read(29)
    assert cab[:8] == b"\x89PNG\r\n\x1a\n" and cab[12:16] == b"IHDR", caminho
    w, h, bits, tipo, _, _, entrel = struct.unpack(">IIBBBBB", cab[16:29])
    return w, h, bits, tipo, entrel


def pixels(caminho: Path) -> list[tuple[int, int, int, int]]:
    dados = Path(caminho).read_bytes()
    assert dados[:8] == b"\x89PNG\r\n\x1a\n", caminho
    pos, idat = 8, b""
    w = h = bits = tipo = entrel = None
    while pos < len(dados):
        n, nome = struct.unpack(">I4s", dados[pos:pos + 8])
        corpo = dados[pos + 8:pos + 8 + n]
        pos += 12 + n
        if nome == b"IHDR":
            w, h, bits, tipo, _, _, entrel = struct.unpack(">IIBBBBB", corpo)
        elif nome == b"IDAT":
            idat += corpo
        elif nome == b"IEND":
            break
    assert bits == 8 and entrel == 0 and tipo in (2, 6), f"{caminho}: formato PNG não suportado pelo leitor do teste"
    bpp = 3 if tipo == 2 else 4
    cru = zlib.decompress(idat)
    passo = w * bpp
    ant = bytearray(passo)
    out = []
    i = 0
    for _ in range(h):
        filtro = cru[i]
        i += 1
        lin = bytearray(cru[i:i + passo])
        i += passo
        for x in range(passo):
            a = lin[x - bpp] if x >= bpp else 0
            b = ant[x]
            c = ant[x - bpp] if x >= bpp else 0
            if filtro == 1:
                lin[x] = (lin[x] + a) & 255
            elif filtro == 2:
                lin[x] = (lin[x] + b) & 255
            elif filtro == 3:
                lin[x] = (lin[x] + (a + b) // 2) & 255
            elif filtro == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                lin[x] = (lin[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        for x in range(0, passo, bpp):
            out.append((lin[x], lin[x + 1], lin[x + 2], lin[x + 3] if bpp == 4 else 255))
        ant = lin
    return out
