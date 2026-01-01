"""PNG de 8 bits só com a biblioteca padrão: lê, escreve e encolhe as capturas da galeria (ADR 0042).

Existe porque a galeria em VM é montada no Windows do laboratório, onde não há ImageMagick nem numpy.
Uma imagem é (largura, altura, bytes RGB, erro), com `erro` = quanto cada canal pode ter mudado no arredondamento.
"""
from __future__ import annotations

import struct
import zlib
from itertools import accumulate
from pathlib import Path
from typing import NamedTuple

LIMITE = 300 * 1024          # o mesmo teto da galeria da identidade (theme/galeria.py)
ASSINATURA = b"\x89PNG\r\n\x1a\n"


class Imagem(NamedTuple):
    w: int
    h: int
    rgb: bytes
    erro: int = 0


def ler(caminho: Path) -> Imagem:
    dados = Path(caminho).read_bytes()
    if dados[:8] != ASSINATURA:
        raise ValueError(f"{caminho}: não é PNG")
    pos, idat, erro = 8, [], 0
    w = h = bits = tipo = entrel = 0
    while pos + 8 <= len(dados):
        n, nome = struct.unpack(">I4s", dados[pos:pos + 8])
        corpo = dados[pos + 8:pos + 8 + n]
        pos += 12 + n
        if nome == b"IHDR":
            w, h, bits, tipo, _, _, entrel = struct.unpack(">IIBBBBB", corpo)
        elif nome == b"sBIT" and tipo == 2 and min(corpo) < 8:
            erro = 1 << (7 - min(corpo))
        elif nome == b"IDAT":
            idat.append(corpo)
    if bits != 8 or entrel or tipo not in (2, 6):
        raise ValueError(f"{caminho}: só leio PNG de 8 bits, RGB ou RGBA, sem entrelaçamento")
    bpp = 3 if tipo == 2 else 4
    try:
        cru = zlib.decompress(b"".join(idat))
    except zlib.error as e:
        raise ValueError(f"{caminho}: PNG cortado ou corrompido ({e})") from e
    if len(cru) < h * (w * bpp + 1):
        raise ValueError(f"{caminho}: PNG cortado")
    out = _desfiltrar(cru, w * bpp, h, bpp)
    if tipo == 6:                            # a transparência não conta: captura de tela é opaca
        rgb = bytearray(w * h * 3)
        for c in range(3):
            rgb[c::3] = out[c::4]
        out = bytes(rgb)
    return Imagem(w, h, bytes(out), erro)


def _desfiltrar(cru: bytes, passo: int, h: int, bpp: int) -> bytes:
    out = bytearray()
    ant = bytes(passo)
    m7f, m80 = int.from_bytes(b"\x7f" * passo, "big"), int.from_bytes(b"\x80" * passo, "big")
    for y in range(h):
        i = y * (passo + 1)
        filtro, lin = cru[i], bytearray(cru[i + 1:i + 1 + passo])
        if filtro == 1:
            for c in range(bpp):
                lin[c::bpp] = bytes([v & 255 for v in accumulate(lin[c::bpp])])
        elif filtro == 2:                    # soma byte a byte da linha inteira num inteiro só
            a, b = int.from_bytes(lin, "big"), int.from_bytes(ant, "big")
            lin = bytearray((((a & m7f) + (b & m7f)) ^ ((a ^ b) & m80)).to_bytes(passo, "big"))
        elif filtro == 3:
            for x in range(passo):
                lin[x] = (lin[x] + ((lin[x - bpp] if x >= bpp else 0) + ant[x]) // 2) & 255
        elif filtro == 4:
            for x in range(min(bpp, passo)):
                lin[x] = (lin[x] + ant[x]) & 255
            for x in range(bpp, passo):
                a, b, c = lin[x - bpp], ant[x], ant[x - bpp]
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - c - c)
                lin[x] = (lin[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        elif filtro:
            raise ValueError(f"filtro de PNG desconhecido: {filtro}")
        out += lin
        ant = lin
    return bytes(out)


def _bloco(nome: bytes, corpo: bytes) -> bytes:
    return struct.pack(">I", len(corpo)) + nome + corpo + struct.pack(">I", zlib.crc32(nome + corpo))


def codificar(img: Imagem, bits: int = 8) -> bytes:
    """PNG da imagem; com menos de 8 `bits`, cada canal é arredondado para esse tanto de níveis (gravado no sBIT)."""
    rgb, extra = img.rgb, b""
    if bits < 8:
        degrau = 1 << (8 - bits)
        rgb = rgb.translate(bytes(min(255, (v + degrau // 2) // degrau * degrau) for v in range(256)))
        extra = _bloco(b"sBIT", bytes([bits] * 3))
    passo = img.w * 3
    linhas = b"".join(b"\0" + rgb[y * passo:(y + 1) * passo] for y in range(img.h))
    return (ASSINATURA + _bloco(b"IHDR", struct.pack(">IIBBBBB", img.w, img.h, 8, 2, 0, 0, 0)) + extra
            + _bloco(b"IDAT", zlib.compress(linhas, 9)) + _bloco(b"IEND", b""))


def escrever(caminho: Path, img: Imagem) -> None:
    Path(caminho).write_bytes(codificar(img))


def caber(origem: Path, destino: Path, limite: int = LIMITE) -> int:
    """Copia a captura para a galeria abaixo do limite: sem perda se couber; se não, com menos níveis por canal.

    Não é paleta de propósito: a paleta depende da tela inteira, e um botão que muda trocaria a cor de todo o resto.
    Arredondar é igual em toda rodada e o erro tem teto conhecido (Imagem.erro), que o comparador desconta."""
    dados = Path(origem).read_bytes()
    if len(dados) >= limite:
        img = ler(origem)
        for bits in (6, 5, 4):
            dados = codificar(img, bits)
            if len(dados) < limite:
                break
        else:
            raise ValueError(f"{Path(origem).name} continua com {len(dados) // 1024} KB (máximo {limite // 1024})")
    Path(destino).write_bytes(dados)
    return len(dados)
