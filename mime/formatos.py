"""Formatos binários do corpus, escritos à mão com a biblioteca padrão (plano mestre 8.3 e 11).

Cada função devolve os bytes de um arquivo mínimo e VÁLIDO (o que cada formato exige para abrir).
Nada aqui depende de data/hora, usuário ou máquina: a mesma versão do Python gera os mesmos bytes.
"""
from __future__ import annotations

import base64
import hashlib
import io
import math
import random
import struct
import tarfile
import zipfile
import zlib

DATA_FIXA = (2026, 11, 23, 0, 0, 0)          # carimbo de tempo de tudo que tem data dentro
EPOCA_FIXA = 1795392000                       # 2026-11-23 00:00:00 UTC


# ---------------------------------------------------------------- utilidades

def le16(v): return struct.pack("<H", v)
def le32(v): return struct.pack("<I", v)
def le64(v): return struct.pack("<Q", v)
def be16(v): return struct.pack(">H", v)
def be32(v): return struct.pack(">I", v)


def pad(b: bytes, n: int, com: bytes = b"\0") -> bytes:
    return b + com * ((-len(b)) % n)


class Bits:
    """Escritor de bits. lsb=True: bit menos significativo primeiro (WebP, GIF); senão MSB (JPEG, FLAC)."""

    def __init__(self, lsb: bool):
        self.lsb, self.acc, self.n, self.saida = lsb, 0, 0, bytearray()

    def escrever(self, valor: int, nbits: int):
        for i in range(nbits):
            bit = (valor >> (i if self.lsb else nbits - 1 - i)) & 1
            if self.lsb:
                self.acc |= bit << self.n
            else:
                self.acc = (self.acc << 1) | bit
            self.n += 1
            if self.n == 8:
                self.saida.append(self.acc)
                self.acc, self.n = 0, 0

    def fechar(self, enchimento: int = 0) -> bytes:
        while self.n:
            self.escrever(enchimento, 1)
        return bytes(self.saida)


def zip_det(arquivos: list[tuple[str, bytes]], primeiro_sem_compressao: bool = False) -> bytes:
    """ZIP determinístico. primeiro_sem_compressao: o 1º membro vai STORED (exigência de ODF/EPUB/ORA)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for i, (nome, dados) in enumerate(arquivos):
            info = zipfile.ZipInfo(nome, DATA_FIXA)
            info.external_attr = 0o644 << 16
            info.create_system = 3
            guardar = primeiro_sem_compressao and i == 0
            info.compress_type = zipfile.ZIP_STORED if guardar else zipfile.ZIP_DEFLATED
            z.writestr(info, dados)
    return buf.getvalue()


def usdz(nome: str, conteudo: bytes) -> bytes:
    """Pacote USD: zip sem compressão com os dados alinhados em 64 bytes (o campo extra faz o enchimento)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        info = zipfile.ZipInfo(nome, DATA_FIXA)
        enche = -(30 + len(nome) + 4) % 64
        info.extra = b"\x86\x19" + enche.to_bytes(2, "little") + bytes(enche)
        z.writestr(info, conteudo)
    return buf.getvalue()


def tar_det(arquivos: list[tuple[str, bytes]], compressao: str = "") -> bytes:
    """TAR determinístico; um nome terminado em "/" vira diretório."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as t:
        for nome, dados in arquivos:
            info = tarfile.TarInfo(nome.rstrip("/") or ".")
            info.mtime, info.uname, info.gname = EPOCA_FIXA, "root", "root"
            if nome.endswith("/"):
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                t.addfile(info)
            else:
                info.size, info.mode = len(dados), 0o644
                t.addfile(info, io.BytesIO(dados))
    cru = buf.getvalue()
    if compressao == "gz":
        import gzip
        return gzip.compress(cru, compresslevel=9, mtime=0)
    return cru


# ---------------------------------------------------------------- imagens

def pixels_teste(w: int, h: int) -> list[list[tuple[int, int, int, int]]]:
    """Faixas de cor simples (o conteúdo não importa; só precisa ser uma imagem de verdade)."""
    cores = [(220, 60, 40, 255), (40, 120, 220, 255), (250, 250, 250, 255), (20, 20, 20, 255)]
    return [[cores[(x * 4 // max(w, 1) + (y * 2 // max(h, 1))) % 4] for x in range(w)] for y in range(h)]


def png(w: int = 8, h: int = 8, px=None) -> bytes:
    px = px or pixels_teste(w, h)
    cru = b"".join(b"\0" + bytes(c for p in linha for c in p) for linha in px)

    def bloco(tipo: bytes, dados: bytes) -> bytes:
        return be32(len(dados)) + tipo + dados + be32(zlib.crc32(tipo + dados) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + bloco(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + bloco(b"IDAT", zlib.compress(cru, 9)) + bloco(b"IEND", b""))


def jpeg_cinza(blocos: list[list[int]]) -> bytes:
    """JPEG baseline em tons de cinza; cada bloco 8x8 é de uma cor só (só coeficiente DC).

    Tabelas de Huffman próprias (o padrão permite): DC com as categorias 0..11 em 4 bits; AC só com o EOB.
    """
    alt, larg = len(blocos) * 8, len(blocos[0]) * 8

    def seg(marcador: int, dados: bytes) -> bytes:
        return be16(marcador) + be16(len(dados) + 2) + dados

    dqt = b"\x00" + bytes([1] * 64)
    sof = bytes([8]) + be16(alt) + be16(larg) + bytes([1, 1, 0x11, 0])
    dht_dc = b"\x00" + bytes([0, 0, 0, 12] + [0] * 12) + bytes(range(12))
    dht_ac = b"\x10" + bytes([1] + [0] * 15) + b"\x00"
    sos = bytes([1, 1, 0x00, 0, 63, 0])

    bits = Bits(lsb=False)
    anterior = 0
    for linha in blocos:
        for v in linha:
            dc = 8 * (v - 128)
            dif, anterior = dc - anterior, dc
            cat = abs(dif).bit_length()
            bits.escrever(cat, 4)                       # código DC de 4 bits = a própria categoria
            if cat:
                bits.escrever(dif if dif > 0 else dif + (1 << cat) - 1, cat)
            bits.escrever(0, 1)                         # EOB (código "0")
    dados = bits.fechar(enchimento=1).replace(b"\xff", b"\xff\x00")
    app0 = b"JFIF\0" + bytes([1, 1, 0]) + be16(1) + be16(1) + bytes([0, 0])
    return (b"\xff\xd8" + seg(0xFFE0, app0) + seg(0xFFDB, dqt) + seg(0xFFC0, sof)
            + seg(0xFFC4, dht_dc) + seg(0xFFC4, dht_ac) + seg(0xFFDA, sos) + dados + b"\xff\xd9")


def gif(w: int = 8, h: int = 8) -> bytes:
    """GIF89a com paleta de 4 cores; LZW sem crescer o dicionário (código CLEAR antes de cada pixel)."""
    paleta = [(220, 60, 40), (40, 120, 220), (250, 250, 250), (20, 20, 20)]
    idx = [[(x * 4 // w + y * 2 // h) % 4 for x in range(w)] for y in range(h)]
    bits = Bits(lsb=True)
    for linha in idx:
        for p in linha:
            bits.escrever(4, 3)        # CLEAR
            bits.escrever(p, 3)
    bits.escrever(5, 3)                # EOI
    lzw = bits.fechar()
    sub = b"".join(bytes([len(lzw[i:i + 255])]) + lzw[i:i + 255] for i in range(0, len(lzw), 255))
    return (b"GIF89a" + le16(w) + le16(h) + bytes([0xF1, 0, 0]) + b"".join(bytes(c) for c in paleta)
            + b"\x2c" + le16(0) + le16(0) + le16(w) + le16(h) + b"\x00" + b"\x02" + sub + b"\x00" + b"\x3b")


def bmp(w: int = 8, h: int = 8) -> bytes:
    px = pixels_teste(w, h)
    linha_bytes = (w * 3 + 3) // 4 * 4
    corpo = b"".join(pad(b"".join(bytes((b, g, r)) for r, g, b, _ in px[y]), 4) for y in range(h - 1, -1, -1))
    cab = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, linha_bytes * h, 2835, 2835, 0, 0)
    return b"BM" + le32(14 + 40 + len(corpo)) + le32(0) + le32(54) + cab + corpo


def tiff(w: int = 8, h: int = 8, extras: list[tuple[int, int, int, bytes]] | None = None,
         fotometrica: int = 2) -> bytes:
    """TIFF baseline RGB sem compressão (little-endian). extras: (tag, tipo, contagem, valor_bruto)."""
    px = pixels_teste(w, h)
    img = b"".join(bytes((r, g, b)) for linha in px for r, g, b, _ in linha)
    tam_tipo = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 10: 8, 11: 4, 12: 8}
    tags = [
        (256, 3, 1, le16(w)), (257, 3, 1, le16(h)), (258, 3, 3, le16(8) * 3), (259, 3, 1, le16(1)),
        (262, 3, 1, le16(fotometrica)), (273, 4, 1, None), (277, 3, 1, le16(3)), (278, 3, 1, le16(h)),
        (279, 4, 1, le32(len(img))), (282, 5, 1, le32(72) + le32(1)), (283, 5, 1, le32(72) + le32(1)),
        (296, 3, 1, le16(2)),
    ] + (extras or [])
    tags.sort(key=lambda t: t[0])
    n = len(tags)
    inicio_extra = 8 + 2 + n * 12 + 4
    extra = bytearray()
    entradas = []
    pos_imagem = None
    for tag, tipo, cont, valor in tags:
        if valor is None:
            entradas.append((tag, tipo, cont, "IMG"))
            continue
        if len(valor) <= 4:
            entradas.append((tag, tipo, cont, pad(valor, 4)))
        else:
            off = inicio_extra + len(extra)
            extra += pad(valor, 2)
            entradas.append((tag, tipo, cont, le32(off)))
        assert len(valor) == tam_tipo[tipo] * cont, tag
    pos_imagem = inicio_extra + len(extra)
    ifd = le16(n) + b"".join(le16(t) + le16(ty) + le32(c) + (le32(pos_imagem) if v == "IMG" else v)
                             for t, ty, c, v in entradas) + le32(0)
    return b"II*\0" + le32(8) + ifd + bytes(extra) + img


def ico() -> bytes:
    dados = png(16, 16)
    return le16(0) + le16(1) + le16(1) + bytes([16, 16, 0, 0]) + le16(1) + le16(32) + le32(len(dados)) + le32(22) + dados


def tga(w: int = 8, h: int = 8) -> bytes:
    px = pixels_teste(w, h)
    cab = bytes([0, 0, 2]) + bytes(5) + le16(0) + le16(0) + le16(w) + le16(h) + bytes([24, 0x20])
    corpo = b"".join(bytes((b, g, r)) for linha in px for r, g, b, _ in linha)
    return cab + corpo + le32(0) + le32(0) + b"TRUEVISION-XFILE.\0"


def pgm_mapa(w: int = 20, h: int = 20) -> bytes:
    """Mapa de ocupação do Nav2 (map_server): 254 = livre, 0 = ocupado (borda e um obstáculo)."""
    linhas = []
    for y in range(h):
        linha = bytearray()
        for x in range(w):
            parede = x in (0, w - 1) or y in (0, h - 1) or (8 <= x <= 11 and 8 <= y <= 11)
            linha.append(0 if parede else 254)
        linhas.append(bytes(linha))
    return f"P5\n# GROS corpus: mapa de teste\n{w} {h}\n255\n".encode() + b"".join(linhas)


def webp_sem_perda(w: int = 4, h: int = 4, cor=(40, 120, 220, 255)) -> bytes:
    """WebP lossless (VP8L) de uma cor só: os 5 códigos de prefixo são 'simples' com 1 símbolo."""
    r, g, b, a = cor
    bits = Bits(lsb=True)
    bits.escrever(w - 1, 14)
    bits.escrever(h - 1, 14)
    bits.escrever(0, 1)            # alpha_is_used (dica)
    bits.escrever(0, 3)            # versão
    bits.escrever(0, 1)            # sem transformações
    bits.escrever(0, 1)            # sem cache de cor
    bits.escrever(0, 1)            # sem meta códigos de prefixo
    for simbolo in (g, r, b, a):
        bits.escrever(1, 1)        # código simples
        bits.escrever(0, 1)        # 1 símbolo
        bits.escrever(1, 1)        # símbolo de 8 bits
        bits.escrever(simbolo, 8)
    bits.escrever(1, 1)            # distância: código simples
    bits.escrever(0, 1)
    bits.escrever(0, 1)            # símbolo de 1 bit
    bits.escrever(0, 1)            # = 0
    vp8l = b"\x2f" + bits.fechar()
    bloco = b"VP8L" + le32(len(vp8l)) + pad(vp8l, 2)
    return b"RIFF" + le32(4 + len(bloco)) + b"WEBP" + bloco


def psd(w: int = 8, h: int = 8) -> bytes:
    px = pixels_teste(w, h)
    planos = b"".join(bytes(p[c] for linha in px for p in linha) for c in range(3))
    return (b"8BPS" + be16(1) + bytes(6) + be16(3) + be32(h) + be32(w) + be16(8) + be16(3)
            + be32(0) + be32(0) + be32(0) + be16(0) + planos)


def ora() -> bytes:
    camada = png(8, 8)
    stack = ('<?xml version="1.0" encoding="UTF-8"?>\n<image version="0.0.3" w="8" h="8">'
             '<stack><layer name="fundo" src="data/fundo.png" x="0" y="0"/></stack></image>\n').encode()
    return zip_det([("mimetype", b"image/openraster"), ("stack.xml", stack), ("data/fundo.png", camada),
                    ("mergedimage.png", camada), ("Thumbnails/thumbnail.png", camada)], primeiro_sem_compressao=True)


def dds(w: int = 4, h: int = 4) -> bytes:
    px = pixels_teste(w, h)
    pf = struct.pack("<II4sIIIII", 32, 0x41, b"\0\0\0\0", 32, 0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000)
    cab = struct.pack("<IIIIIII", 124, 0x100F, h, w, w * 4, 0, 0) + bytes(44) + pf + struct.pack("<IIIII", 0x1000, 0, 0, 0, 0)
    return b"DDS " + cab + b"".join(bytes((b, g, r, a)) for linha in px for r, g, b, a in linha)


def hdr_radiance(w: int = 4, h: int = 4) -> bytes:
    cab = f"#?RADIANCE\n# GROS corpus\nFORMAT=32-bit_rle_rgbe\nEXPOSURE=1.0\n\n-Y {h} +X {w}\n".encode()
    corpo = bytearray()
    for y in range(h):
        for x in range(w):
            corpo += bytes((128 + 8 * x, 128, 128 + 8 * y, 128))
    return cab + bytes(corpo)


def exr(w: int = 4, h: int = 4) -> bytes:
    """OpenEXR scanline, sem compressão, canais B G R em float."""
    def attr(nome: str, tipo: str, valor: bytes) -> bytes:
        return nome.encode() + b"\0" + tipo.encode() + b"\0" + le32(len(valor)) + valor

    canais = b"".join(c.encode() + b"\0" + le32(2) + bytes(4) + le32(1) + le32(1) for c in "BGR") + b"\0"
    janela = struct.pack("<iiii", 0, 0, w - 1, h - 1)
    cab = (b"\x76\x2f\x31\x01" + le32(2) + attr("channels", "chlist", canais) + attr("compression", "compression", b"\0")
           + attr("dataWindow", "box2i", janela) + attr("displayWindow", "box2i", janela)
           + attr("lineOrder", "lineOrder", b"\0") + attr("pixelAspectRatio", "float", struct.pack("<f", 1.0))
           + attr("screenWindowCenter", "v2f", struct.pack("<ff", 0, 0))
           + attr("screenWindowWidth", "float", struct.pack("<f", 1.0)) + b"\0")
    blocos = []
    for y in range(h):
        dados = b"".join(struct.pack(f"<{w}f", *[(0.1 * c + 0.05 * x) for x in range(w)]) for c in range(3))
        blocos.append(struct.pack("<ii", y, len(dados)) + dados)
    inicio = len(cab) + 8 * h
    tabela, pos = b"", inicio
    for b in blocos:
        tabela += le64(pos)
        pos += len(b)
    return cab + tabela + b"".join(blocos)


def eps() -> bytes:
    return (b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 72 72\n%%Title: GROS corpus\n%%Creator: GROS\n"
            b"%%EndComments\n0.86 0.24 0.16 setrgbcolor\n0 0 72 72 rectfill\n0.16 0.47 0.86 setrgbcolor\n"
            b"18 18 36 36 rectfill\nshowpage\n%%EOF\n")


def wmf() -> bytes:
    """WMF 'placeable': cabeçalho Aldus + META_HEADER + janela + retângulo + EOF."""
    registros = [
        le32(5) + le16(0x020B) + struct.pack("<hh", 0, 0),          # SETWINDOWORG (y, x)
        le32(5) + le16(0x020C) + struct.pack("<hh", 1000, 1000),    # SETWINDOWEXT
        le32(7) + le16(0x041B) + struct.pack("<hhhh", 900, 900, 100, 100),   # RECTANGLE (bottom, right, top, left)
        le32(3) + le16(0x0000),                                     # EOF
    ]
    corpo = b"".join(registros)
    total_palavras = 9 + len(corpo) // 2
    cab_meta = le16(1) + le16(9) + le16(0x0300) + le32(total_palavras) + le16(0) + le32(7) + le16(0)
    aldus = le32(0x9AC6CDD7) + le16(0) + struct.pack("<hhhh", 0, 0, 1000, 1000) + le16(1440) + le32(0)
    soma = 0
    for i in range(0, len(aldus), 2):
        soma ^= struct.unpack("<H", aldus[i:i + 2])[0]
    return aldus + le16(soma) + cab_meta + corpo


def emf() -> bytes:
    retangulo = le32(0x2B) + le32(24) + struct.pack("<iiii", 10, 10, 90, 90)
    fim = le32(0x0E) + le32(20) + le32(0) + le32(16) + le32(20)
    tam_cab = 108
    total = tam_cab + len(retangulo) + len(fim)
    cab = (le32(1) + le32(tam_cab) + struct.pack("<iiii", 0, 0, 100, 100) + struct.pack("<iiii", 0, 0, 2646, 2646)
           + le32(0x464D4520) + le32(0x10000) + le32(total) + le32(3) + le16(1) + le16(0) + le32(0) + le32(0)
           + le32(0) + struct.pack("<ii", 1920, 1080) + struct.pack("<ii", 508, 286)
           + le32(0) + le32(0) + le32(0) + struct.pack("<ii", 508000, 286000))
    assert len(cab) == tam_cab
    return cab + retangulo + fim


def dng() -> bytes:
    """DNG mínimo: TIFF com DNGVersion, LinearRaw de 3 amostras, matriz de cor identidade. 32x32 porque a
    LibRaw (Krita, digiKam, Gwenview) não aceita foto com menos de 22 pixels de lado."""
    def srac(*vals):
        return b"".join(struct.pack("<ii", v, 1) for v in vals)
    modelo = b"GROS corpus\0"
    extras = [
        (254, 4, 1, le32(0)),
        (50706, 1, 4, bytes([1, 4, 0, 0])),
        (50707, 1, 4, bytes([1, 1, 0, 0])),
        (50708, 2, len(modelo), modelo),
        (50721, 10, 9, srac(1, 0, 0, 0, 1, 0, 0, 0, 1)),
        (50728, 5, 3, b"".join(le32(1) + le32(1) for _ in range(3))),
    ]
    return tiff(32, 32, extras, fotometrica=34892)


# ---------------------------------------------------------------- áudio

def pcm_seno(taxa: int = 8000, segundos: float = 0.1, freq: float = 440.0) -> list[int]:
    n = int(taxa * segundos)
    return [int(8000 * math.sin(2 * math.pi * freq * i / taxa)) for i in range(n)]


def wav() -> bytes:
    import wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"".join(struct.pack("<h", s) for s in pcm_seno()))
    return buf.getvalue()


def _ext80(v: float) -> bytes:
    """Número em ponto flutuante estendido de 80 bits (taxa de amostragem do AIFF)."""
    e = int(math.floor(math.log2(v)))
    mant = int(v * (1 << (63 - e)))
    return be16(16383 + e) + struct.pack(">Q", mant)


def aiff() -> bytes:
    amostras = pcm_seno()
    comm = be16(1) + be32(len(amostras)) + be16(16) + _ext80(8000)
    ssnd = be32(0) + be32(0) + b"".join(struct.pack(">h", s) for s in amostras)
    corpo = b"AIFF" + b"COMM" + be32(len(comm)) + comm + b"SSND" + be32(len(ssnd)) + ssnd
    return b"FORM" + be32(len(corpo)) + corpo


def midi() -> bytes:
    trilha = (b"\x00\xff\x51\x03\x07\xa1\x20"            # andamento: 120 bpm
              b"\x00\xc0\x00"                            # programa: piano
              + b"".join(bytes([0x00, 0x90, n, 0x60, 0x60, 0x80, n, 0x40]) for n in (60, 64, 67, 72))
              + b"\x00\xff\x2f\x00")
    return b"MThd" + be32(6) + be16(0) + be16(1) + be16(96) + b"MTrk" + be32(len(trilha)) + trilha


def mp3_silencio(quadros: int = 12) -> bytes:
    """MPEG-1 Layer III, 128 kbit/s, 44,1 kHz, mono; quadros de silêncio (side info zerada)."""
    tam = 144 * 128000 // 44100
    return (b"\xff\xfb\x90\xc4" + bytes(tam - 4)) * quadros


def _crc8(dados: bytes) -> int:
    c = 0
    for b in dados:
        c ^= b
        for _ in range(8):
            c = ((c << 1) ^ 0x07) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def _crc16(dados: bytes) -> int:
    c = 0
    for b in dados:
        c ^= b << 8
        for _ in range(8):
            c = ((c << 1) ^ 0x8005) & 0xFFFF if c & 0x8000 else (c << 1) & 0xFFFF
    return c


def flac() -> bytes:
    """FLAC: STREAMINFO + um quadro de 1024 amostras (subquadro CONSTANT = silêncio), 8 kHz, 16 bits, mono."""
    n = 1024
    md5 = hashlib.md5(bytes(2 * n)).digest()
    bits = Bits(lsb=False)
    bits.escrever(n, 16); bits.escrever(n, 16)
    bits.escrever(0, 24); bits.escrever(0, 24)
    bits.escrever(8000, 20); bits.escrever(0, 3); bits.escrever(15, 5); bits.escrever(n, 36)
    info = bits.fechar() + md5
    meta = bytes([0x80]) + struct.pack(">I", len(info))[1:] + info
    cab = bytes([0xFF, 0xF8, 0xA4, 0x08, 0x00])
    cab += bytes([_crc8(cab)])
    quadro = cab + b"\x00" + b"\x00\x00"
    quadro += be16(_crc16(quadro))
    return b"fLaC" + meta + quadro


def _crc_ogg(dados: bytes) -> int:
    c = 0
    for b in dados:
        c ^= b << 24
        for _ in range(8):
            c = ((c << 1) ^ 0x04C11DB7) & 0xFFFFFFFF if c & 0x80000000 else (c << 1) & 0xFFFFFFFF
    return c


def _pagina_ogg(pacotes: list[bytes], tipo: int, granulo: int, serie: int, seq: int) -> bytes:
    segs = []
    for p in pacotes:
        segs += [255] * (len(p) // 255) + [len(p) % 255]
    cab = b"OggS" + bytes([0, tipo]) + le64(granulo) + le32(serie) + le32(seq) + le32(0) + bytes([len(segs)]) + bytes(segs)
    pag = cab + b"".join(pacotes)
    crc = _crc_ogg(pag)
    return pag[:22] + le32(crc) + pag[26:]


def ogg_opus(quadros: int = 10) -> bytes:
    serie = 0x47524F53
    head = b"OpusHead" + bytes([1, 1]) + le16(312) + le32(48000) + le16(0) + b"\0"
    tags = b"OpusTags" + le32(11) + b"GROS corpus" + le32(0)
    audio = [b"\xf8\xff\xfe"] * quadros                  # 20 ms de silêncio CELT por pacote
    return (_pagina_ogg([head], 0x02, 0, serie, 0) + _pagina_ogg([tags], 0x00, 0, serie, 1)
            + _pagina_ogg(audio, 0x04, 312 + 960 * quadros, serie, 2))


# ---------------------------------------------------------------- vídeo (MJPEG em AVI e Matroska)

def quadros_mjpeg(n: int = 5) -> list[bytes]:
    return [jpeg_cinza([[40 + 40 * i, 200], [120, 60 + 30 * i]]) for i in range(n)]


def avi_mjpeg(n: int = 5) -> bytes:
    quadros = quadros_mjpeg(n)
    w = h = 16

    def bloco(fourcc: bytes, dados: bytes) -> bytes:
        return fourcc + le32(len(dados)) + pad(dados, 2)

    def lista(tipo: bytes, dados: bytes) -> bytes:
        return b"LIST" + le32(4 + len(dados)) + tipo + dados

    maior = max(len(q) for q in quadros)
    avih = struct.pack("<IIIIIIIIII", 100000, maior * 10, 0, 0x10, n, 0, 1, maior, w, h) + bytes(16)
    strh = (b"vids" + b"MJPG" + struct.pack("<IHHIIIIIIiI", 0, 0, 0, 0, 1, 10, 0, n, maior, -1, 0)
            + struct.pack("<hhhh", 0, 0, w, h))
    strf = struct.pack("<IiiHH4sIiiII", 40, w, h, 1, 24, b"MJPG", w * h * 3, 0, 0, 0, 0)
    hdrl = lista(b"hdrl", bloco(b"avih", avih) + lista(b"strl", bloco(b"strh", strh) + bloco(b"strf", strf)))
    movi_corpo, idx, pos = b"", b"", 4
    for q in quadros:
        c = bloco(b"00dc", q)
        idx += b"00dc" + le32(0x10) + le32(pos) + le32(len(q))
        movi_corpo += c
        pos += len(c)
    corpo = b"AVI " + hdrl + lista(b"movi", movi_corpo) + bloco(b"idx1", idx)
    return b"RIFF" + le32(len(corpo)) + corpo


def _ebml_tam(n: int) -> bytes:
    for largura in range(1, 9):
        if n < (1 << (7 * largura)) - 1:
            return (n | (1 << (7 * largura))).to_bytes(largura, "big")
    raise ValueError(n)


def _ebml(id_: int, dados: bytes) -> bytes:
    return id_.to_bytes((id_.bit_length() + 7) // 8, "big") + _ebml_tam(len(dados)) + dados


def _uint(v: int) -> bytes:
    return v.to_bytes(max(1, (v.bit_length() + 7) // 8), "big")


def mkv_mjpeg(n: int = 5) -> bytes:
    quadros = quadros_mjpeg(n)
    cab = _ebml(0x1A45DFA3, _ebml(0x4286, _uint(1)) + _ebml(0x42F7, _uint(1)) + _ebml(0x42F2, _uint(4))
                + _ebml(0x42F3, _uint(8)) + _ebml(0x4282, b"matroska") + _ebml(0x4287, _uint(4))
                + _ebml(0x4285, _uint(2)))
    info = _ebml(0x1549A966, _ebml(0x2AD7B1, _uint(1000000)) + _ebml(0x4D80, b"GROS corpus")
                 + _ebml(0x5741, b"GROS corpus") + _ebml(0x4489, struct.pack(">d", 100.0 * n)))
    video = _ebml(0xE0, _ebml(0xB0, _uint(16)) + _ebml(0xBA, _uint(16)))
    trilha = _ebml(0xAE, _ebml(0xD7, _uint(1)) + _ebml(0x73C5, _uint(1)) + _ebml(0x83, _uint(1))
                   + _ebml(0x9C, _uint(0)) + _ebml(0x86, b"V_MJPEG") + _ebml(0x23E383, _uint(100000000)) + video)
    trilhas = _ebml(0x1654AE6B, trilha)
    blocos = b"".join(_ebml(0xA3, b"\x81" + struct.pack(">h", 100 * i) + b"\x80" + q) for i, q in enumerate(quadros))
    cluster = _ebml(0x1F43B675, _ebml(0xE7, _uint(0)) + blocos)
    return cab + _ebml(0x18538067, info + trilhas + cluster)


# ---------------------------------------------------------------- compactados e contêineres

def _crc32(b: bytes) -> int:
    return zlib.crc32(b) & 0xFFFFFFFF


def zstd_cru(dados: bytes) -> bytes:
    """Quadro Zstandard com um bloco 'raw' (sem compressão) e checksum desligado."""
    assert len(dados) < 1 << 16
    if len(dados) < 256:            # quadro único (Single_Segment=1); tamanho do conteúdo em 1 byte
        descritor, fcs = 0b00100000, bytes([len(dados)])
    else:                           # FCS_flag=1: 2 bytes, guardado como tamanho - 256
        descritor, fcs = 0b01100000, le16(len(dados) - 256)
    bloco = (len(dados) << 3) | (0 << 1) | 1          # Block_Size | raw | último bloco
    return b"\x28\xb5\x2f\xfd" + bytes([descritor]) + fcs + bloco.to_bytes(3, "little") + dados


def _xxh32(dados: bytes, semente: int = 0) -> int:
    p1, p2, p3, p4, p5 = 2654435761, 2246822519, 3266489917, 668265263, 374761393
    m = 0xFFFFFFFF
    rotl = lambda x, r: ((x << r) | (x >> (32 - r))) & m  # noqa: E731
    i, n = 0, len(dados)
    if n >= 16:
        v = [(semente + p1 + p2) & m, (semente + p2) & m, semente & m, (semente - p1) & m]
        while i + 16 <= n:
            for k in range(4):
                v[k] = (rotl((v[k] + struct.unpack_from("<I", dados, i)[0] * p2) & m, 13) * p1) & m
                i += 4
        h = (rotl(v[0], 1) + rotl(v[1], 7) + rotl(v[2], 12) + rotl(v[3], 18)) & m
    else:
        h = (semente + p5) & m
    h = (h + n) & m
    while i + 4 <= n:
        h = (rotl((h + struct.unpack_from("<I", dados, i)[0] * p3) & m, 17) * p4) & m
        i += 4
    while i < n:
        h = (rotl((h + dados[i] * p5) & m, 11) * p1) & m
        i += 1
    h ^= h >> 15
    h = (h * p2) & m
    h ^= h >> 13
    h = (h * p3) & m
    h ^= h >> 16
    return h


def lz4_cru(dados: bytes) -> bytes:
    """Quadro LZ4 com um bloco não comprimido (bit alto do tamanho ligado)."""
    flg, bd = 0b01100000, 0b01110000                 # versão 01, blocos independentes; máx. 4 MB
    hc = (_xxh32(bytes([flg, bd])) >> 8) & 0xFF
    return b"\x04\x22\x4d\x18" + bytes([flg, bd, hc]) + le32(len(dados) | 0x80000000) + dados + le32(0)


def _num7z(v: int) -> bytes:
    assert v < 0x80
    return bytes([v])


def sete_z(nome: str, dados: bytes) -> bytes:
    """7z com um arquivo e o codificador 'Copy' (sem compressão)."""
    nome16 = nome.encode("utf-16-le") + b"\0\0"
    assert len(dados) < 0x80 and len(nome16) + 1 < 0x80
    cab = (b"\x01"                                              # kHeader
           b"\x04"                                              # kMainStreamsInfo
           b"\x06" + _num7z(0) + _num7z(1) + b"\x09" + _num7z(len(dados)) + b"\x00"     # PackInfo
           + b"\x07\x0b" + _num7z(1) + b"\x00" + b"\x01" + b"\x01\x00"               # 1 pasta, 1 codificador: Copy
           + b"\x0c" + _num7z(len(dados)) + b"\x00"                                    # tamanho desempacotado
           + b"\x08\x0a\x01" + le32(_crc32(dados)) + b"\x00"                           # SubStreamsInfo com CRC
           + b"\x00"
           + b"\x05" + _num7z(1) + b"\x11" + _num7z(len(nome16) + 1) + b"\x00" + nome16 + b"\x00"
           + b"\x00")
    prox = le64(len(dados)) + le64(len(cab)) + le32(_crc32(cab))
    return b"7z\xbc\xaf\x27\x1c\x00\x04" + le32(_crc32(prox)) + prox + dados + cab


def cab(nome: str, dados: bytes) -> bytes:
    """Gabinete Microsoft (MSCF) com uma pasta sem compressão."""
    nome_b = nome.encode() + b"\0"
    tam_cab, tam_pasta = 36, 8
    pos_arquivo = tam_cab + tam_pasta
    tam_arquivo = 16 + len(nome_b)
    pos_dados = pos_arquivo + tam_arquivo
    bloco = le32(0) + le16(len(dados)) + le16(len(dados)) + dados
    total = pos_dados + len(bloco)
    data_dos = ((2026 - 1980) << 9) | (11 << 5) | 23
    return (b"MSCF" + le32(0) + le32(total) + le32(0) + le32(pos_arquivo) + le32(0) + bytes([3, 1])
            + le16(1) + le16(1) + le16(0) + le16(0) + le16(0)
            + le32(pos_dados) + le16(1) + le16(0)
            + le32(len(dados)) + le32(0) + le16(0) + le16(data_dos) + le16(0) + le16(0x20) + nome_b
            + bloco)


def _ambos16(v): return le16(v) + be16(v)
def _ambos32(v): return le32(v) + be32(v)


def iso9660(nome: str, dados: bytes, volume: str = "GROS_CORPUS") -> bytes:
    """ISO 9660 nível 1 com um arquivo na raiz (22 setores de 2 KiB)."""
    S = 2048
    data7 = bytes([126, 11, 23, 0, 0, 0, 0])            # 2026-11-23, fuso 0

    def registro(extensao: int, tam: int, flags: int, ident: bytes) -> bytes:
        corpo = (bytes([0]) + _ambos32(extensao) + _ambos32(tam) + data7 + bytes([flags, 0, 0])
                 + _ambos16(1) + bytes([len(ident)]) + ident)
        enche = (1 + len(corpo)) % 2            # o comprimento do registro conta o byte de enchimento
        return bytes([1 + len(corpo) + enche]) + corpo + b"\0" * enche

    raiz_setor, arquivo_setor, total = 20, 21, 22
    ident = nome.upper().encode() + b";1"
    raiz = (registro(raiz_setor, S, 2, b"\0") + registro(raiz_setor, S, 2, b"\1")
            + registro(arquivo_setor, len(dados), 0, ident))

    def txt(s: str, n: int) -> bytes:
        return s.encode().ljust(n, b" ")

    datahora = b"2026112300000000\0"
    pvd = (b"\x01CD001\x01\0" + txt("LINUX", 32) + txt(volume, 32) + bytes(8) + _ambos32(total) + bytes(32)
           + _ambos16(1) + _ambos16(1) + _ambos16(S) + _ambos32(10) + le32(18) + le32(0) + be32(19) + be32(0)
           + registro(raiz_setor, S, 2, b"\0") + txt("", 128) + txt("GROS", 128) + txt("GROS", 128)
           + txt("GROS CORPUS", 128) + txt("", 37) + txt("", 37) + txt("", 37)
           + datahora + datahora + b"0000000000000000\0" + datahora + b"\x01\0")
    pvd = pad(pvd, S)
    fim = pad(b"\xffCD001\x01", S)
    tabela_l = bytes([1, 0]) + le32(raiz_setor) + le16(1) + b"\0\0"
    tabela_m = bytes([1, 0]) + be32(raiz_setor) + be16(1) + b"\0\0"
    return (bytes(16 * S) + pvd + fim + pad(tabela_l, S) + pad(tabela_m, S) + pad(raiz, S) + pad(dados, S))


def img_fat12(rotulo: str = "GROS CORPUS") -> bytes:
    """Imagem de disquete FAT12 de 32 KiB, vazia, com rótulo de volume."""
    setores = 64
    boot = (b"\xeb\x3c\x90" + b"GROS    " + le16(512) + bytes([1]) + le16(1) + bytes([2]) + le16(16)
            + le16(setores) + bytes([0xF8]) + le16(1) + le16(32) + le16(2) + le32(0) + le32(0)
            + bytes([0x80, 0, 0x29]) + le32(0x47524F53) + rotulo.encode().ljust(11)[:11] + b"FAT12   ")
    boot = boot.ljust(510, b"\0") + b"\x55\xaa"
    fat = (b"\xf8\xff\xff").ljust(512, b"\0")
    rot = rotulo.encode().ljust(11)[:11] + bytes([0x08]) + bytes(10) + le16(0) + le16(((2026 - 1980) << 9) | (11 << 5) | 23) + le16(0) + le32(0)
    raiz = rot.ljust(512, b"\0")
    return (boot + fat + fat + raiz).ljust(setores * 512, b"\0")


def vmdk_vazio(setores: int = 2048) -> bytes:
    """Disco VMDK (streamOptimized, como o de um OVA) vazio de 1 MiB. À mão porque o qemu-img arredonda o
    começo dos dados para 64 KiB, o que passaria do limite de 50 KB por arquivo do corpus."""
    grao, por_tabela = 128, 512
    assert setores <= grao * por_tabela, "uma tabela de grãos só"
    desc = ("# Disk DescriptorFile\nversion=1\nCID=67726f73\nparentCID=ffffffff\n"
            'createType="streamOptimized"\n\n# Extent description\n'
            f'RW {setores} SPARSE "disco.vmdk"\n\n# The Disk Data Base\n#DDB\n\n'
            'ddb.virtualHWVersion = "4"\nddb.geometry.cylinders = "2"\nddb.geometry.heads = "16"\n'
            'ddb.geometry.sectors = "63"\nddb.adapterType = "ide"\n').encode()
    n_desc = -(-len(desc) // 512)
    n_tab = por_tabela * 4 // 512
    rgd = 1 + n_desc                             # diretório e tabela reservas, depois os principais (em setores)
    gd = rgd + 1 + n_tab
    dados = gd + 1 + n_tab
    # 0x30003: detecta fim de linha estragado, tem diretório reserva, grãos comprimidos (deflate) e com marcador
    cab = (b"KDMV" + le32(3) + le32(0x30003) + le64(setores) + le64(grao) + le64(1) + le64(n_desc)
           + le32(por_tabela) + le64(rgd) + le64(gd) + le64(dados) + b"\0" + b"\n \r\n" + le16(1))
    tabela = b"\0" * (n_tab * 512)               # zero = grão ainda não gravado
    return (pad(cab, 512) + pad(desc, 512) + pad(le32(rgd + 1), 512) + tabela + pad(le32(gd + 1), 512) + tabela)


def ar(membros: list[tuple[str, bytes]]) -> bytes:
    saida = b"!<arch>\n"
    for nome, dados in membros:
        cab = (nome.ljust(16) + str(EPOCA_FIXA).ljust(12) + "0".ljust(6) + "0".ljust(6) + "100644".ljust(8)
               + str(len(dados)).ljust(10) + "`\n").encode()
        saida += cab + pad(dados, 2, b"\n")
    return saida


def deb_exemplo() -> bytes:
    control = ("Package: gros-corpus-exemplo\nVersion: 0.0.1\nArchitecture: all\n"
               "Maintainer: GROS <gros@localhost>\nInstalled-Size: 1\nSection: misc\nPriority: optional\n"
               "Description: pacote de exemplo do corpus do GROS (não instale)\n"
               " Só existe para testar a associação de arquivos .deb.\n").encode()
    leia = b"Arquivo de exemplo do corpus de teste do GROS.\n"
    return ar([("debian-binary", b"2.0\n"),
               ("control.tar.gz", tar_det([("./control", control)], "gz")),
               ("data.tar.gz", tar_det([("./", b""), ("./usr/", b""), ("./usr/share/", b""),
                                        ("./usr/share/doc/", b""), ("./usr/share/doc/gros-corpus-exemplo/", b""),
                                        ("./usr/share/doc/gros-corpus-exemplo/LEIA-ME", leia)], "gz"))])


def exe_pe64() -> bytes:
    """PE32+ de console que só devolve 0 (xor eax,eax; ret), sem importações."""
    dos = b"MZ" + bytes(58) + le32(0x40)
    coff = le16(0x8664) + le16(1) + le32(EPOCA_FIXA) + le32(0) + le32(0) + le16(240) + le16(0x0023)
    opt = (le16(0x20B) + bytes([14, 0]) + le32(0x200) + le32(0) + le32(0) + le32(0x1000) + le32(0x1000)
           + le64(0x140000000) + le32(0x1000) + le32(0x200) + le16(6) + le16(0) + le16(0) + le16(0)
           + le16(6) + le16(0) + le32(0) + le32(0x2000) + le32(0x200) + le32(0) + le16(3) + le16(0x8100)
           + le64(0x100000) + le64(0x1000) + le64(0x100000) + le64(0x1000) + le32(0) + le32(16) + bytes(16 * 8))
    secao = b".text\0\0\0" + le32(3) + le32(0x1000) + le32(0x200) + le32(0x200) + le32(0) + le32(0) + le16(0) + le16(0) + le32(0x60000020)
    cab = (dos + b"PE\0\0" + coff + opt + secao).ljust(0x200, b"\0")
    return cab + b"\x31\xc0\xc3".ljust(0x200, b"\0")


def classe_java(nome: str = "Corpus") -> bytes:
    """Classe Java (versão 52) só com 'public static void main(String[])' que retorna."""
    def utf8(s: str) -> bytes:
        b = s.encode()
        return b"\x01" + be16(len(b)) + b
    pool = [b"\x07" + be16(2), utf8(nome), b"\x07" + be16(4), utf8("java/lang/Object"),
            utf8("main"), utf8("([Ljava/lang/String;)V"), utf8("Code")]
    codigo = be16(0) + be16(1) + be32(1) + b"\xb1" + be16(0) + be16(0)
    metodo = be16(0x0009) + be16(5) + be16(6) + be16(1) + be16(7) + be32(len(codigo)) + codigo
    return (b"\xca\xfe\xba\xbe" + be16(0) + be16(52) + be16(len(pool) + 1) + b"".join(pool)
            + be16(0x0021) + be16(1) + be16(3) + be16(0) + be16(0) + be16(1) + metodo + be16(0))


def jar() -> bytes:
    manifesto = b"Manifest-Version: 1.0\r\nMain-Class: Corpus\r\nCreated-By: GROS corpus\r\n\r\n"
    return zip_det([("META-INF/MANIFEST.MF", manifesto), ("Corpus.class", classe_java())])


def _bencode(v) -> bytes:
    if isinstance(v, int):
        return b"i%de" % v
    if isinstance(v, str):
        v = v.encode()
    if isinstance(v, bytes):
        return b"%d:" % len(v) + v
    if isinstance(v, list):
        return b"l" + b"".join(_bencode(x) for x in v) + b"e"
    if isinstance(v, dict):
        return b"d" + b"".join(_bencode(k) + _bencode(v[k]) for k in sorted(v)) + b"e"
    raise TypeError(type(v))


def torrent(nome: str, dados: bytes) -> bytes:
    info = {"name": nome, "length": len(dados), "piece length": 16384, "pieces": hashlib.sha1(dados).digest()}
    return _bencode({"announce": "udp://127.0.0.1:6969/announce", "created by": "GROS corpus",
                     "creation date": EPOCA_FIXA, "info": info})


# ---------------------------------------------------------------- fontes

def _soma_tabela(dados: bytes) -> int:
    d = pad(dados, 4)
    return sum(struct.unpack(f">{len(d) // 4}I", d)) & 0xFFFFFFFF


def ttf(familia: str = "GROS Corpus") -> bytes:
    """Fonte TrueType de 2 glifos (.notdef em forma de caixa e o espaço). Tabelas exigidas pelo OpenType."""
    caixa = (struct.pack(">hhhhh", 1, 100, 0, 500, 700) + be16(3) + be16(0) + bytes([1, 1, 1, 1])
             + struct.pack(">hhhh", 100, 0, 400, 0) + struct.pack(">hhhh", 0, 700, 0, -700))
    caixa = pad(caixa, 2)
    glyf = caixa
    loca = be16(0) + be16(len(caixa) // 2) + be16(len(caixa) // 2)
    head = (be32(0x00010000) + be32(0x00010000) + be32(0) + be32(0x5F0F3CF5) + be16(0x000B) + be16(1000)
            + le64(0) + le64(0) + struct.pack(">hhhh", 0, 0, 500, 700) + be16(0) + be16(8)
            + struct.pack(">hhh", 2, 0, 0))
    hhea = (be32(0x00010000) + struct.pack(">hhh", 800, -200, 0) + be16(600) + struct.pack(">hhh", 0, 100, 500)
            + struct.pack(">hhh", 1, 0, 0) + bytes(8) + struct.pack(">h", 0) + be16(2))
    hmtx = be16(600) + struct.pack(">h", 100) + be16(250) + struct.pack(">h", 0)
    maxp = be32(0x00010000) + be16(2) + be16(4) + be16(1) + be16(0) + be16(0) + be16(2) + bytes(16)
    seg = 2
    cmap4 = (be16(4) + be16(16 + 8 * seg) + be16(0) + be16(seg * 2) + be16(4) + be16(1) + be16(0)
             + be16(0x20) + be16(0xFFFF) + be16(0) + be16(0x20) + be16(0xFFFF)
             + be16((1 - 0x20) & 0xFFFF) + be16(1) + be16(0) + be16(0))
    cmap = be16(0) + be16(1) + be16(3) + be16(1) + be32(12) + cmap4
    nomes = {1: familia, 2: "Regular", 3: f"{familia} Regular 1.000", 4: f"{familia} Regular",
             5: "Version 1.000", 6: familia.replace(" ", "") + "-Regular"}
    armaz, regs = b"", b""
    for nid, texto in nomes.items():
        t = texto.encode("utf-16-be")
        regs += be16(3) + be16(1) + be16(0x0409) + be16(nid) + be16(len(t)) + be16(len(armaz))
        armaz += t
    name = be16(0) + be16(len(nomes)) + be16(6 + 12 * len(nomes)) + regs + armaz
    post = be32(0x00030000) + be32(0) + struct.pack(">hh", -100, 50) + bytes(20)
    os2 = (be16(4) + struct.pack(">h", 425) + be16(400) + be16(5) + be16(0)
           + struct.pack(">hhhhhhhh", 650, 600, 0, 75, 650, 600, 0, 350) + struct.pack(">hh", 50, 250)
           + struct.pack(">h", 0) + bytes(10) + be32(1) + be32(0) + be32(0) + be32(0) + b"GROS"
           + be16(0x0040) + be16(0x20) + be16(0x20) + struct.pack(">hhh", 800, -200, 0) + be16(800) + be16(200)
           + be32(1) + be32(0) + struct.pack(">hh", 500, 700) + be16(0) + be16(0x20) + be16(0))
    tabelas = {b"OS/2": os2, b"cmap": cmap, b"glyf": glyf, b"head": head, b"hhea": hhea, b"hmtx": hmtx,
               b"loca": loca, b"maxp": maxp, b"name": name, b"post": post}
    n = len(tabelas)
    busca = 2 ** int(math.log2(n)) * 16
    cab = be32(0x00010000) + be16(n) + be16(busca) + be16(int(math.log2(n))) + be16(n * 16 - busca)
    pos = 12 + 16 * n
    dir_, corpo = b"", b""
    for tag in sorted(tabelas):
        d = tabelas[tag]
        dir_ += tag + be32(_soma_tabela(d)) + be32(pos + len(corpo)) + be32(len(d))
        corpo += pad(d, 4)
    fonte = bytearray(cab + dir_ + corpo)
    pos_head = 12 + 16 * n + sum(len(pad(tabelas[t], 4)) for t in sorted(tabelas) if t < b"head")
    ajuste = (0xB1B0AFBA - _soma_tabela(bytes(fonte))) & 0xFFFFFFFF
    fonte[pos_head + 8:pos_head + 12] = be32(ajuste)
    return bytes(fonte)


def woff(sfnt: bytes) -> bytes:
    """WOFF 1.0 a partir de uma fonte sfnt (tabelas comprimidas com zlib quando ficam menores)."""
    n = struct.unpack(">H", sfnt[4:6])[0]
    entradas = []
    for i in range(n):
        tag, soma, off, tam = struct.unpack(">4sIII", sfnt[12 + 16 * i:28 + 16 * i])
        orig = sfnt[off:off + tam]
        comp = zlib.compress(orig, 9)
        entradas.append((tag, soma, orig, comp if len(comp) < len(orig) else orig))
    pos = 44 + 20 * n
    dir_, corpo = b"", b""
    for tag, soma, orig, dados in entradas:
        dir_ += tag + be32(pos + len(corpo)) + be32(len(dados)) + be32(len(orig)) + be32(soma)
        corpo += pad(dados, 4)
    total_sfnt = 12 + 16 * n + sum(len(pad(o, 4)) for _, _, o, _ in entradas)
    total = 44 + len(dir_) + len(corpo)
    return (b"wOFF" + be32(0x00010000) + be32(total) + be16(n) + be16(0) + be32(total_sfnt) + be16(1) + be16(0)
            + be32(0) * 3 + be32(0) * 2 + dir_ + corpo)


# ---------------------------------------------------------------- certificados (chave de TESTE, sem valor)

def _primo(rng: random.Random, bits: int) -> int:
    def provavel(n: int) -> bool:
        if n % 2 == 0:
            return False
        d, s = n - 1, 0
        while d % 2 == 0:
            d, s = d // 2, s + 1
        for _ in range(24):
            a = rng.randrange(2, n - 2)
            x = pow(a, d, n)
            if x in (1, n - 1):
                continue
            for _ in range(s - 1):
                x = pow(x, 2, n)
                if x == n - 1:
                    break
            else:
                return False
        return True
    while True:
        c = rng.getrandbits(bits) | (1 << (bits - 1)) | (1 << (bits - 2)) | 1
        if all(c % p for p in (3, 5, 7, 11, 13, 17, 19, 23, 29, 31)) and provavel(c):
            return c


def chave_teste() -> tuple[int, int, int]:
    """RSA-1024 DETERMINÍSTICA, só para o corpus: qualquer um recalcula a chave privada. Não protege nada."""
    rng = random.Random("GROS corpus de teste — chave sem valor")
    e = 65537
    while True:
        p, q = _primo(rng, 512), _primo(rng, 512)
        lam = (p - 1) * (q - 1) // math.gcd(p - 1, q - 1)
        if p != q and math.gcd(e, lam) == 1:
            return p * q, e, pow(e, -1, lam)


def _der(tag: int, corpo: bytes) -> bytes:
    n = len(corpo)
    tam = bytes([n]) if n < 0x80 else bytes([0x80 | ((n.bit_length() + 7) // 8)]) + n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([tag]) + tam + corpo


def _int(v: int) -> bytes:
    b = v.to_bytes(max(1, (v.bit_length() + 8) // 8), "big")
    return _der(0x02, b)


def _oid(texto: str) -> bytes:
    p = [int(x) for x in texto.split(".")]
    corpo = bytes([40 * p[0] + p[1]])
    for v in p[2:]:
        partes = [v & 0x7F]
        v >>= 7
        while v:
            partes.append(0x80 | (v & 0x7F))
            v >>= 7
        corpo += bytes(reversed(partes))
    return _der(0x06, corpo)


def _seq(*itens: bytes) -> bytes:
    return _der(0x30, b"".join(itens))


def _pem(rotulo: str, der: bytes) -> bytes:
    b64 = base64.b64encode(der).decode()
    linhas = "\n".join(b64[i:i + 64] for i in range(0, len(b64), 64))
    return f"-----BEGIN {rotulo}-----\n{linhas}\n-----END {rotulo}-----\n".encode()


def _spki(n: int, e: int) -> bytes:
    return _seq(_seq(_oid("1.2.840.113549.1.1.1"), b"\x05\x00"), _der(0x03, b"\0" + _seq(_int(n), _int(e))))


def _assinar_rsa(n: int, d: int, mensagem: bytes) -> bytes:
    k = (n.bit_length() + 7) // 8
    info = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(mensagem).digest()
    em = b"\x00\x01" + b"\xff" * (k - len(info) - 3) + b"\x00" + info
    return pow(int.from_bytes(em, "big"), d, n).to_bytes(k, "big")


def chave_publica_pem() -> bytes:
    n, e, _ = chave_teste()
    return _pem("PUBLIC KEY", _spki(n, e))


def certificado_pem() -> bytes:
    n, e, d = chave_teste()
    alg = _seq(_oid("1.2.840.113549.1.1.11"), b"\x05\x00")
    nome = _seq(_der(0x31, _seq(_oid("2.5.4.10"), _der(0x0C, b"GROS"))),
                _der(0x31, _seq(_oid("2.5.4.3"), _der(0x0C, "GROS corpus de teste (sem valor)".encode()))))
    validade = _seq(_der(0x17, b"261123000000Z"), _der(0x17, b"361123000000Z"))
    restricoes = _seq(_oid("2.5.29.19"), b"\x01\x01\xff", _der(0x04, _seq(b"\x01\x01\xff")))
    tbs = _seq(_der(0xA0, _int(2)), _int(0x4752_4F53), alg, nome, validade, nome, _spki(n, e),
               _der(0xA3, _seq(restricoes)))
    cert = _seq(tbs, alg, _der(0x03, b"\0" + _assinar_rsa(n, d, tbs)))
    return _pem("CERTIFICATE", cert)


def _pgp_mpi(v: int) -> bytes:
    return be16(v.bit_length()) + v.to_bytes((v.bit_length() + 7) // 8, "big")


def _pgp_pacote(tag: int, corpo: bytes) -> bytes:
    """Cabeçalho antigo com tamanho de 2 bytes, como o `gpg --export` faz com chave de 2048 bits ou mais: a
    chave começa com 0x99 0x00/0x01, que é a assinatura que o shared-mime-info procura em application/pgp-keys."""
    return bytes([0x80 | tag << 2 | 1]) + be16(len(corpo)) + corpo


def chave_pgp() -> bytes:
    """Chave pública OpenPGP v4 (RSA) com ID de usuário e autoassinatura — a mesma chave de teste."""
    n, e, d = chave_teste()
    pub = bytes([4]) + be32(EPOCA_FIXA) + bytes([1]) + _pgp_mpi(n) + _pgp_mpi(e)
    uid = "GROS corpus de teste (sem valor) <corpus@gros.invalid>".encode()
    impressao = hashlib.sha1(b"\x99" + be16(len(pub)) + pub).digest()
    sub_hash = bytes([5, 2]) + be32(EPOCA_FIXA) + bytes([2, 27, 0x03]) + bytes([22, 33, 4]) + impressao
    corpo_sig = bytes([4, 0x13, 1, 8]) + be16(len(sub_hash)) + sub_hash
    sub_livre = bytes([9, 16]) + impressao[-8:]
    dados = (b"\x99" + be16(len(pub)) + pub + b"\xb4" + be32(len(uid)) + uid + corpo_sig
             + b"\x04\xff" + be32(len(corpo_sig)))
    resumo = hashlib.sha256(dados).digest()
    k = (n.bit_length() + 7) // 8
    info = bytes.fromhex("3031300d060960864801650304020105000420") + resumo
    em = b"\x00\x01" + b"\xff" * (k - len(info) - 3) + b"\x00" + info
    s = pow(int.from_bytes(em, "big"), d, n)
    assinatura = corpo_sig + be16(len(sub_livre)) + sub_livre + resumo[:2] + _pgp_mpi(s)
    return _pgp_pacote(6, pub) + _pgp_pacote(13, uid) + _pgp_pacote(2, assinatura)


# ---------------------------------------------------------------- dados

def netcdf() -> bytes:
    """netCDF clássico (CDF-1), convenção CF: 'temperatura' numa grade 3x4 de latitude e longitude."""
    def nome(t: str) -> bytes:
        b = t.encode()
        return be32(len(b)) + pad(b, 4)

    def atributos(d: dict[str, str]) -> bytes:                     # 0x0C = lista de atributos; tipo 2 = texto
        return be32(0x0C) + be32(len(d)) + b"".join(nome(k) + be32(2) + nome(v) for k, v in d.items())
    dims = be32(0x0A) + be32(2) + nome("lat") + be32(3) + nome("lon") + be32(4)
    gatts = atributos({"Conventions": "CF-1.8", "title": "GROS corpus"})
    variaveis = [                                                  # nome, dimensões, atributos, valores (float)
        ("lat", [0], {"units": "degrees_north", "standard_name": "latitude"}, [-23.5, -23.0, -22.5]),
        ("lon", [1], {"units": "degrees_east", "standard_name": "longitude"}, [-47.0, -46.5, -46.0, -45.5]),
        ("temperatura", [0, 1], {"units": "degC"}, [20.0 + 0.5 * i for i in range(12)]),
    ]

    def cabecalho(inicios: list[int]) -> bytes:
        return (b"CDF\x01" + be32(0) + dims + gatts + be32(0x0B) + be32(len(variaveis)) + b"".join(
            nome(n) + be32(len(d)) + b"".join(map(be32, d)) + atributos(at) + be32(5) + be32(4 * len(v)) + be32(i)
            for (n, d, at, v), i in zip(variaveis, inicios)))
    inicios, pos = [], len(cabecalho([0] * len(variaveis)))
    for *_, valores in variaveis:
        inicios.append(pos)
        pos += 4 * len(valores)
    return cabecalho(inicios) + b"".join(struct.pack(f">{len(v)}f", *v) for *_, v in variaveis)


def mat_v5() -> bytes:
    """MAT-file versão 5 (MATLAB/Octave) com a matriz double x = [1 2 3]."""
    texto = b"MATLAB 5.0 MAT-file, Platform: GLNXA64, Created on: GROS corpus"
    cab = texto.ljust(116, b" ") + bytes(8) + le16(0x0100) + b"IM"

    def elem(tipo: int, dados: bytes) -> bytes:
        return le32(tipo) + le32(len(dados)) + pad(dados, 8)

    flags = elem(6, le32(6) + le32(0))                          # mxDOUBLE_CLASS
    dims = elem(5, struct.pack("<ii", 1, 3))
    nome = le32((1 << 16) | 1) + b"x\0\0\0"                     # elemento pequeno: miINT8 "x"
    reais = elem(9, struct.pack("<3d", 1.0, 2.0, 3.0))
    corpo = flags + dims + nome + reais
    return cab + le32(14) + le32(len(corpo)) + corpo


def sqlite_bytes(sql: str, params: list[tuple[str, tuple]] | None = None, pragmas: list[str] | None = None) -> bytes:
    """Banco SQLite criado num arquivo temporário (a biblioteca não escreve direto em memória para bytes)."""
    import os
    import sqlite3
    import tempfile
    fd, caminho = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd)
    os.unlink(caminho)
    try:
        con = sqlite3.connect(caminho)
        for p in pragmas or []:
            con.execute(p)
        con.executescript(sql)
        for comando, valores in params or []:
            con.execute(comando, valores)
        con.commit()
        con.execute("VACUUM")
        con.close()
        with open(caminho, "rb") as f:
            return f.read()
    finally:
        for sufixo in ("", "-journal", "-wal", "-shm"):
            try:
                os.unlink(caminho + sufixo)
            except FileNotFoundError:
                pass


# ---------------------------------------------------------------- ROS

def cdr_string(texto: str) -> bytes:
    """std_msgs/msg/String serializada em CDR little-endian (o formato do rosbag2)."""
    b = texto.encode() + b"\0"
    return pad(b"\x00\x01\x00\x00" + le32(len(b)) + b, 4)


def mcap_ros2(topico: str = "/gros/corpus", textos: tuple[str, ...] = ("GROS", "corpus")) -> bytes:
    """MCAP (perfil ros2) com uma mensagem std_msgs/msg/String por texto, seção de resumo e estatísticas."""
    def s(t: str) -> bytes:
        b = t.encode()
        return le32(len(b)) + b

    def reg(op: int, corpo: bytes) -> bytes:
        return bytes([op]) + le64(len(corpo)) + corpo

    t0 = EPOCA_FIXA * 10**9
    schema = reg(0x03, struct.pack("<H", 1) + s("std_msgs/msg/String") + s("ros2msg") + le32(11) + b"string data")
    canal = reg(0x04, struct.pack("<HH", 1, 1) + s(topico) + s("cdr") + le32(0))
    msgs = b"".join(reg(0x05, struct.pack("<HI", 1, i) + le64(t0 + i * 10**8) + le64(t0 + i * 10**8) + cdr_string(t))
                    for i, t in enumerate(textos))
    magia = b"\x89MCAP0\r\n"
    cab = reg(0x01, s("ros2") + s("gros-corpus"))
    dados = magia + cab + schema + canal + msgs + reg(0x0F, le32(0))
    inicio_resumo = len(dados)
    fim_t = t0 + (len(textos) - 1) * 10**8
    estat = reg(0x0B, le64(len(textos)) + struct.pack("<H", 1) + le32(1) + le32(0) + le32(0) + le32(0)
                + le64(t0) + le64(fim_t) + le32(10) + struct.pack("<HQ", 1, len(textos)))
    resumo = schema + canal + estat
    rodape = reg(0x02, le64(inicio_resumo) + le64(0) + le32(0))
    return dados + resumo + rodape + magia


def rosbag1_vazio() -> bytes:
    """Bag do ROS 1 (formato 2.0) sem conexões: só o registro de cabeçalho, com 4096 bytes."""
    def campo(nome: str, valor: bytes) -> bytes:
        c = nome.encode() + b"=" + valor
        return le32(len(c)) + c
    inicio = len(b"#ROSBAG V2.0\n")
    cab = campo("op", b"\x03") + campo("index_pos", le64(inicio + 4096)) + campo("conn_count", le32(0)) + campo("chunk_count", le32(0))
    resto = 4096 - (4 + len(cab) + 4)
    return b"#ROSBAG V2.0\n" + le32(len(cab)) + cab + le32(resto) + b" " * resto


def rosbag2_db3() -> bytes:
    """Bag do rosbag2 no formato sqlite3 (esquema 4, usado do Jazzy em diante) com 2 mensagens."""
    sql = """
    CREATE TABLE schema(schema_version INTEGER PRIMARY KEY,ros_distro TEXT NOT NULL);
    CREATE TABLE metadata(id INTEGER PRIMARY KEY,metadata_version INTEGER NOT NULL,metadata TEXT NOT NULL);
    CREATE TABLE topics(id INTEGER PRIMARY KEY,name TEXT NOT NULL,type TEXT NOT NULL,serialization_format TEXT NOT NULL,offered_qos_profiles TEXT NOT NULL,type_description_hash TEXT NOT NULL);
    CREATE TABLE messages(id INTEGER PRIMARY KEY,topic_id INTEGER NOT NULL,timestamp INTEGER NOT NULL, data BLOB NOT NULL);
    CREATE INDEX timestamp_idx ON messages (timestamp ASC);
    INSERT INTO schema VALUES (4, 'lyrical');
    INSERT INTO topics VALUES (1, '/gros/corpus', 'std_msgs/msg/String', 'cdr', '', '');
    """
    t0 = EPOCA_FIXA * 10**9
    params = [("INSERT INTO messages(topic_id, timestamp, data) VALUES (1, ?, ?)", (t0 + i * 10**8, cdr_string(t)))
              for i, t in enumerate(("GROS", "corpus"))]
    return sqlite_bytes(sql, params)


# ---------------------------------------------------------------- documentos binários

def pdf(texto: str = "GROS - corpus de teste", largura: int = 300, altura: int = 100) -> bytes:
    """PDF 1.4 de uma página com texto em Helvetica; tabela xref com os deslocamentos certos."""
    conteudo = f"BT /F1 18 Tf 20 {altura // 2 - 6} Td ({texto}) Tj ET\n".encode("latin-1")
    objetos = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {largura} {altura}] /Contents 4 0 R "
        f"/Resources << /Font << /F1 5 0 R >> >> >>".encode(),
        b"<< /Length %d >>\nstream\n" % len(conteudo) + conteudo + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Title (GROS corpus) /Producer (GROS corpus) >>",
    ]
    saida = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    posicoes = []
    for i, corpo in enumerate(objetos, 1):
        posicoes.append(len(saida))
        saida += b"%d 0 obj\n" % i + corpo + b"\nendobj\n"
    xref = len(saida)
    saida += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objetos) + 1)
    for p in posicoes:
        saida += b"%010d 00000 n \n" % p
    saida += b"trailer\n<< /Size %d /Root 1 0 R /Info 6 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objetos) + 1, xref)
    return bytes(saida)


def djvu(w: int = 200, h: int = 100) -> bytes:
    """DjVu de uma página em branco (só o bloco INFO, que é o único obrigatório)."""
    info = be16(w) + be16(h) + bytes([24, 0]) + le16(100) + bytes([22, 1])
    corpo = b"DJVU" + b"INFO" + be32(len(info)) + info
    return b"AT&TFORM" + be32(len(corpo)) + corpo


# ---------------------------------------------------------------- 3D, GIS e nuvem de pontos

TETRAEDRO_V = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 0.0), (0.0, 0.0, 10.0)]
TETRAEDRO_F = [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]


def _normal(a, b, c):
    u = [b[i] - a[i] for i in range(3)]
    v = [c[i] - a[i] for i in range(3)]
    n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
    m = math.sqrt(sum(x * x for x in n)) or 1.0
    return [x / m for x in n]


def stl_binario() -> bytes:
    cab = b"GROS corpus: tetraedro".ljust(80, b" ")
    corpo = b""
    for f in TETRAEDRO_F:
        a, b, c = (TETRAEDRO_V[i] for i in f)
        corpo += struct.pack("<3f", *_normal(a, b, c)) + b"".join(struct.pack("<3f", *p) for p in (a, b, c)) + le16(0)
    return cab + le32(len(TETRAEDRO_F)) + corpo


def glb() -> bytes:
    """glTF binário: um triângulo; JSON + bloco BIN alinhados a 4 bytes."""
    import json
    pos = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
    doc = {"asset": {"version": "2.0", "generator": "GROS corpus"}, "scene": 0, "scenes": [{"nodes": [0]}],
           "nodes": [{"mesh": 0}], "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
           "buffers": [{"byteLength": len(pos)}],
           "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(pos)}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3",
                          "min": [0, 0, 0], "max": [1, 1, 0]}]}
    js = pad(json.dumps(doc, separators=(",", ":")).encode(), 4, b" ")
    binario = pad(pos, 4)
    total = 12 + 8 + len(js) + 8 + len(binario)
    return b"glTF" + le32(2) + le32(total) + le32(len(js)) + b"JSON" + js + le32(len(binario)) + b"BIN\0" + binario


def shapefile(pontos: list[tuple[float, float]]) -> tuple[bytes, bytes]:
    """Shapefile de pontos: (.shp, .shx)."""
    xs, ys = [p[0] for p in pontos], [p[1] for p in pontos]
    caixa = struct.pack("<4d", min(xs), min(ys), max(xs), max(ys)) + struct.pack("<4d", 0, 0, 0, 0)

    def cabecalho(tam_bytes: int) -> bytes:
        return be32(9994) + bytes(20) + be32(tam_bytes // 2) + le32(1000) + le32(1) + caixa

    registros, indice, pos = b"", b"", 100
    for i, (x, y) in enumerate(pontos, 1):
        conteudo = le32(1) + struct.pack("<2d", x, y)
        registros += be32(i) + be32(len(conteudo) // 2) + conteudo
        indice += be32(pos // 2) + be32(len(conteudo) // 2)
        pos += 8 + len(conteudo)
    shp = cabecalho(100 + len(registros)) + registros
    shx = cabecalho(100 + len(indice)) + indice
    return shp, shx


def dbf(campo: str, valores: list[str], largura: int = 20) -> bytes:
    """dBase III com um campo de texto (a tabela de atributos do shapefile)."""
    cab_tam = 32 + 32 + 1
    reg_tam = 1 + largura
    cab = (bytes([0x03, 126, 11, 23]) + le32(len(valores)) + le16(cab_tam) + le16(reg_tam) + bytes(20)
           + campo.encode().ljust(11, b"\0")[:11] + b"C" + bytes(4) + bytes([largura, 0]) + bytes(14) + b"\x0d")
    regs = b"".join(b" " + v.encode("latin-1").ljust(largura)[:largura] for v in valores)
    return cab + regs + b"\x1a"


def las(pontos: list[tuple[float, float, float]]) -> bytes:
    """LAS 1.2, formato de ponto 0 (nuvem de pontos do LiDAR)."""
    escala = 0.01
    xs, ys, zs = ([p[i] for p in pontos] for i in range(3))
    cab = (b"LASF" + le16(0) + le16(0) + bytes(16) + bytes([1, 2]) + b"GROS".ljust(32, b"\0")
           + b"GROS corpus".ljust(32, b"\0") + le16(327) + le16(2026) + le16(227) + le32(227) + le32(0)
           + bytes([0]) + le16(20) + le32(len(pontos)) + le32(len(pontos)) + le32(0) * 4
           + struct.pack("<3d", escala, escala, escala) + struct.pack("<3d", 0, 0, 0)
           + struct.pack("<6d", max(xs), min(xs), max(ys), min(ys), max(zs), min(zs)))
    assert len(cab) == 227, len(cab)
    corpo = b"".join(struct.pack("<iiiHBBbBH", round(x / escala), round(y / escala), round(z / escala),
                                 100, 0x09, 2, 0, 0, 1) for x, y, z in pontos)
    return cab + corpo


# ================================================================ tipos que faltavam da 8.3 (pacote k27)

def _crc16_arc(b: bytes) -> int:
    crc = 0
    for c in b:
        crc ^= c
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def _crc32c(b: bytes) -> int:
    """CRC-32C (Castagnoli): VHDX e E57."""
    crc = 0xFFFFFFFF
    for c in b:
        crc = (crc >> 8) ^ _TABELA_C[(crc ^ c) & 0xFF]
    return crc ^ 0xFFFFFFFF


def _tabela_c() -> list[int]:
    t = []
    for i in range(256):
        for _ in range(8):
            i = (i >> 1) ^ 0x82F63B78 if i & 1 else i >> 1
        t.append(i)
    return t


_TABELA_C = _tabela_c()
_DOS = le16(0) + le16(((2026 - 1980) << 9) | (11 << 5) | 23)          # hora e data no formato do DOS


def lzh(nome: str, dados: bytes) -> bytes:
    """LHA nível 0, método -lh0- (sem compressão)."""
    n = nome.encode()
    corpo = (b"-lh0-" + le32(len(dados)) + le32(len(dados)) + _DOS + b"\x20\x00" + bytes([len(n)]) + n
             + le16(_crc16_arc(dados)))
    return bytes([len(corpo), sum(corpo) & 0xFF]) + corpo + dados + b"\0"


def arj(nome: str, dados: bytes) -> bytes:
    """ARJ com um arquivo guardado sem compressão."""
    def cabecalho(fixo: bytes, texto: str) -> bytes:
        corpo = bytes([len(fixo) + 1]) + fixo + texto.encode() + b"\0\0"
        return b"\x60\xea" + le16(len(corpo)) + corpo + le32(zlib.crc32(corpo)) + le16(0)
    principal = bytes([11, 1, 2, 0, 0, 2, 0]) + _DOS + _DOS + le32(0) + le32(0) + le16(0) * 3
    arquivo = bytes([11, 1, 2, 0, 0, 0, 0]) + _DOS + le32(len(dados)) * 2 + le32(zlib.crc32(dados)) + le16(0) + le16(0o100644) + le16(0)
    return cabecalho(principal, "pacote.arj") + cabecalho(arquivo, nome) + dados + b"\x60\xea\0\0"


def _vint(v: int) -> bytes:
    s = bytearray()
    while True:
        s.append((v & 0x7F) | (0x80 if v > 0x7F else 0))
        v >>= 7
        if not v:
            return bytes(s)


def rar5(arquivos: list[tuple[str, bytes]]) -> bytes:
    """RAR 5 com os arquivos guardados sem compressão."""
    def bloco(corpo: bytes, dados: bytes = b"") -> bytes:
        c = _vint(len(corpo)) + corpo
        return le32(zlib.crc32(c)) + c + dados
    s = b"Rar!\x1a\x07\x01\x00" + bloco(_vint(1) + _vint(0) + _vint(0))
    for nome, d in arquivos:
        n = nome.encode()
        s += bloco(_vint(2) + _vint(2) + _vint(len(d)) + _vint(4) + _vint(len(d)) + _vint(0o100644) + le32(zlib.crc32(d))
                   + _vint(0) + _vint(1) + _vint(len(n)) + n, d)
    return s + bloco(_vint(5) + _vint(0) + _vint(0))


def dmg(conteudo: bytes) -> bytes:
    """Imagem do macOS (UDIF) com um bloco sem compressão: dados, lista XML e o rodapé "koly"."""
    assert len(conteudo) % 512 == 0
    setores, crc = len(conteudo) // 512, zlib.crc32(conteudo)
    soma = lambda c: be32(2) + be32(32) + be32(c) + bytes(124)  # noqa: E731
    be64 = lambda v: struct.pack(">Q", v)  # noqa: E731
    mish = (b"mish" + be32(1) + be64(0) + be64(setores) + be64(0) + be32(0) + be32(0) + bytes(24) + soma(crc) + be32(2)
            + be32(1) + be32(0) + be64(0) + be64(setores) + be64(0) + be64(len(conteudo))
            + be32(0xFFFFFFFF) + be32(0) + be64(setores) + be64(0) + be64(len(conteudo)) + be64(0))
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple Computer//DTD PLIST 1.0//EN" '
           '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0">\n<dict>\n<key>resource-fork</key>\n<dict>\n'
           '<key>blkx</key>\n<array>\n<dict>\n<key>Attributes</key>\n<string>0x0050</string>\n<key>CFName</key>\n'
           '<string>GROS corpus</string>\n<key>Data</key>\n<data>\n' + base64.b64encode(mish).decode()
           + '\n</data>\n<key>ID</key>\n<string>0</string>\n<key>Name</key>\n<string>GROS corpus</string>\n</dict>\n'
           '</array>\n</dict>\n</dict>\n</plist>\n').encode()
    koly = (b"koly" + be32(4) + be32(512) + be32(1) + be64(0) + be64(0) + be64(len(conteudo)) + be64(0) + be64(0)
            + be32(1) + be32(1) + b"GROS-corpus-dmg1" + soma(crc) + be64(len(conteudo)) + be64(len(xml)) + bytes(120)
            + soma(zlib.crc32(be32(crc))) + be32(1) + be64(setores))
    return conteudo + xml + koly.ljust(512, b"\0")


def xcf(w: int = 16, h: int = 16) -> bytes:
    """Imagem do GIMP (versão 0) com uma camada RGBA em RLE, a compressão de sempre do GIMP (sem ela o ImageMagick recusa)."""
    fim = be32(0) + be32(0)
    pix = b"".join(bytes(p) for linha in pixels_teste(w, h) for p in linha)
    canais = [pix[c::4] for c in range(4)]
    # cada canal em trechos literais: 256 - n e os n bytes
    rle = b"".join(bytes([256 - len(t)]) + t for canal in canais for t in (canal[i:i + 127] for i in range(0, len(canal), 127)))
    nome = b"GROS\0"
    cab = b"gimp xcf file\0" + be32(w) + be32(h) + be32(0) + be32(17) + be32(1) + b"\1" + fim
    p_camada = len(cab) + 12                                  # ponteiros: 1 camada + zero + zero (canais)
    camada = be32(w) + be32(h) + be32(1) + be32(len(nome)) + nome + fim
    p_hier = p_camada + len(camada) + 8
    p_nivel = p_hier + 12 + 8
    p_bloco = p_nivel + 8 + 8
    return (cab + be32(p_camada) + be32(0) + be32(0) + camada + be32(p_hier) + be32(0)
            + be32(w) + be32(h) + be32(4) + be32(p_nivel) + be32(0) + be32(w) + be32(h) + be32(p_bloco) + be32(0) + rle)


def ole2(arvore: dict) -> bytes:
    """Arquivo composto da Microsoft (OLE2): {nome: bytes | dict}. Tudo cabe no fluxo pequeno (< 4096 bytes cada)."""
    entradas: list[dict] = [{"nome": "Root Entry", "tipo": 5, "filho": -1, "esq": -1, "dir": -1}]
    mini, minifat = b"", []

    def ordem(nome: str):
        return len(nome), nome.upper()

    def pasta(d: dict) -> int:
        nonlocal mini
        ids = {}
        for nome in sorted(d, key=ordem):
            v = d[nome]
            i = ids[nome] = len(entradas)
            e = {"nome": nome, "tipo": 1 if isinstance(v, dict) else 2, "filho": -1, "esq": -1, "dir": -1, "ini": 0, "tam": 0}
            entradas.append(e)
            if isinstance(v, dict):
                e["filho"] = pasta(v)
            else:
                assert len(v) < 4096
                n = -(-len(v) // 64)
                e["ini"], e["tam"] = (len(minifat) if n else 0xFFFFFFFE), len(v)
                minifat.extend([len(minifat) + k + 1 for k in range(n - 1)] + ([0xFFFFFFFE] if n else []))
                mini += pad(v, 64)

        def equilibrar(nomes: list[str]) -> int:
            if not nomes:
                return -1
            m = len(nomes) // 2
            i = ids[nomes[m]]
            entradas[i]["esq"], entradas[i]["dir"] = equilibrar(nomes[:m]), equilibrar(nomes[m + 1:])
            return i
        return equilibrar(sorted(d, key=ordem))
    entradas[0]["filho"] = pasta(arvore)
    mini = pad(mini, 512)
    n_mini, n_dir = len(mini) // 512, -(-len(entradas) // 4)
    n_mfat = max(1, -(-len(minifat) // 128))
    assert 1 + n_dir + n_mfat + n_mini <= 128
    cadeia = lambda ini, n: [ini + k + 1 for k in range(n - 1)] + ([0xFFFFFFFE] if n else [])  # noqa: E731
    i_dir, i_mfat, i_mini = 1, 1 + n_dir, 1 + n_dir + n_mfat
    fat = [0xFFFFFFFD] + cadeia(i_dir, n_dir) + cadeia(i_mfat, n_mfat) + cadeia(i_mini, n_mini)
    fat += [0xFFFFFFFF] * (128 - len(fat))
    entradas[0].update(ini=i_mini, tam=len(mini))
    diretorio = b""
    for e in entradas:
        nome = (e["nome"] + "\0").encode("utf-16-le")
        s = lambda v: le32(v & 0xFFFFFFFF)  # noqa: E731
        diretorio += (nome.ljust(64, b"\0") + le16(len(nome)) + bytes([e["tipo"], 1]) + s(e["esq"]) + s(e["dir"]) + s(e["filho"])
                      + bytes(16) + le32(0) + bytes(16) + le32(e.get("ini", 0)) + le64(e.get("tam", 0)))
    vazia = bytes(64) + le16(0) + bytes([0, 1]) + b"\xff" * 12 + bytes(48)
    diretorio += vazia * (n_dir * 4 - len(entradas))
    minifat += [0xFFFFFFFF] * (n_mfat * 128 - len(minifat))
    cab = (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(16) + le16(0x3E) + le16(3) + le16(0xFFFE) + le16(9) + le16(6) + bytes(6)
           + le32(0) + le32(1) + le32(i_dir) + le32(0) + le32(4096) + le32(i_mfat) + le32(n_mfat) + le32(0xFFFFFFFE) + le32(0)
           + le32(0) + b"\xff" * 4 * 108)
    return (cab + b"".join(le32(x) for x in fat) + diretorio + b"".join(le32(x) for x in minifat) + mini)


def msg_outlook() -> bytes:
    """Mensagem do Outlook (MS-OXMSG) só de texto."""
    textos = {0x001A: "IPM.Note", 0x0037: "GROS - corpus de teste", 0x0C1A: "GROS", 0x0C1F: "corpus@gros.invalid",
              0x0E04: "teste@gros.invalid", 0x1000: "Mensagem de teste do corpus.\r\n"}
    arvore: dict = {f"__substg1.0_{k:04X}001F": v.encode("utf-16-le") for k, v in textos.items()}
    props = bytes(32)
    for k, v in sorted(textos.items()):
        props += le32(k << 16 | 0x1F) + le32(6) + le32(len(v) * 2 + 2) + le32(0)
    props += le32(0x340D0003) + le32(6) + le32(0x40000) + le32(0)           # textos em Unicode
    arvore["__properties_version1.0"] = props
    arvore["__nameid_version1.0"] = {f"__substg1.0_{i:04X}0102": b"" for i in (2, 3, 4)}
    return ole2(arvore)


def _guid(texto: str) -> bytes:
    import uuid
    return uuid.UUID(texto).bytes_le


def vhdx_vazio(tamanho: int = 1 << 20) -> bytes:
    """Disco VHDX (Hyper-V) vazio de 1 MiB. O formato alinha tudo em 1 MiB: o arquivo tem 4 MiB, quase só zeros."""
    MB, K64 = 1 << 20, 1 << 16
    b = bytearray(4 * MB)
    b[0:8] = b"vhdxfile"
    b[8:8 + 22] = "GROS corpus".encode("utf-16-le")

    def com_crc(bloco: bytes) -> bytes:
        return bloco[:4] + le32(_crc32c(bloco[:4] + bytes(4) + bloco[8:])) + bloco[8:]
    for i, pos in enumerate((K64, 2 * K64)):
        cab = (b"head" + bytes(4) + le64(i + 1) + b"GROS-corpus-esc1" + b"GROS-corpus-dad1" + bytes(16) + le16(0) + le16(1)
               + le32(MB) + le64(MB))
        b[pos:pos + 4096] = com_crc(cab.ljust(4096, b"\0"))
    regi = b"regi" + bytes(4) + le32(2) + le32(0)
    regi += _guid("2DC27766-F623-4200-9D64-115E9BFD4A08") + le64(3 * MB) + le32(MB) + le32(1)       # tabela de blocos
    regi += _guid("8B7CA206-4790-4B9A-B8FE-575F050F886E") + le64(2 * MB) + le32(MB) + le32(1)       # metadados
    for pos in (3 * K64, 4 * K64):
        b[pos:pos + K64] = com_crc(regi.ljust(K64, b"\0"))
    itens = [("CAA16737-FA36-4D43-B3B6-33F0AA44E76B", le32(MB) + le32(0), 4),
             ("2FA54224-CD1B-4876-B211-5DBED83BF4B8", le64(tamanho), 6),
             ("BECA12AB-B2E6-4523-93EF-C309E000C746", b"GROS-corpus-p83!", 6),
             ("8141BF1D-A96F-4709-BA47-F233A8FAAB5F", le32(512), 6),
             ("CDA348C7-445D-4471-9CC9-E9885251C556", le32(4096), 6)]
    tab, dados = b"metadata" + le16(0) + le16(len(itens)) + bytes(20), b""
    for g, v, marcas in itens:
        tab += _guid(g) + le32(K64 + len(dados)) + le32(len(v)) + le32(marcas) + le32(0)
        dados += v
    b[2 * MB:2 * MB + len(tab)] = tab
    b[2 * MB + K64:2 * MB + K64 + len(dados)] = dados
    return bytes(b)


def elf64(marca: bytes = b"") -> bytes:
    """Executável ELF x86-64 que só sai com 0. marca: bytes 8 a 10 do cabeçalho (AppImage usa "AI\\x02")."""
    codigo = b"\x31\xff\xb8\x3c\x00\x00\x00\x0f\x05"                  # xor edi,edi; mov eax,60; syscall
    base, ini = 0x400000, 64 + 56
    ident = (b"\x7fELF\x02\x01\x01\x00" + marca).ljust(16, b"\0")
    cab = ident + struct.pack("<HHIQQQIHHHHHH", 2, 62, 1, base + ini, 64, 0, 0, 64, 56, 1, 0, 0, 0)
    seg = struct.pack("<IIQQQQQQ", 1, 5, 0, base, base, ini + len(codigo), ini + len(codigo), 0x1000)
    return cab + seg + codigo


def uf2(dados: bytes = b"GROS corpus") -> bytes:
    """Um bloco UF2 (RP2040)."""
    return (le32(0x0A324655) + le32(0x9E5D5157) + le32(0x2000) + le32(0x10000000) + le32(256) + le32(0) + le32(1)
            + le32(0xE48BFF56) + dados.ljust(476, b"\0") + le32(0x0AB16F30))


def hgt(lado: int = 1201) -> bytes:
    """Quadro SRTM de 3 segundos: 1201 x 1201 altitudes de 16 bits (o formato não tem cabeçalho nem outro tamanho)."""
    return b"".join(struct.pack(f">{lado}h", *[700 + (x + y) // 20 for x in range(lado)]) for y in range(lado))


def dem(lado: int = 13) -> bytes:
    """USGS DEM (nível 3, altitude em metros a cada 3 segundos de arco): registros de 1024 letras, um por coluna."""
    def real(x: float) -> str:
        return f"{x:24.15E}".replace("E", "D")
    oeste, sul, passo = -47 * 3600, -24 * 3600, 3
    leste, norte = oeste + passo * (lado - 1), sul + passo * (lado - 1)
    a = "GROS corpus".ljust(144) + f"{3:6d}{1:6d}{0:6d}{0:6d}" + real(0) * 15 + f"{3:6d}{2:6d}{4:6d}"
    a += "".join(real(v) for canto in ((oeste, sul), (oeste, norte), (leste, norte), (leste, sul)) for v in canto)
    a += real(700) + real(700 + 2 * (lado - 1)) + real(0) + f"{0:6d}" + f"{passo:12.6E}" * 2 + f"{1:12.6E}" + f"{1:6d}{lado:6d}"
    assert len(a) == 864
    saida = a.ljust(1024)
    for c in range(lado):
        alturas = [700 + c + linha for linha in range(lado)]          # de sul para norte
        b = f"{1:6d}{c + 1:6d}{lado:6d}{1:6d}" + real(oeste + passo * c) + real(sul) + real(0) + real(alturas[0]) + real(alturas[-1])
        saida += (b + "".join(f"{v:6d}" for v in alturas)).ljust(1024)
    return saida.encode("ascii")


def mbtiles() -> bytes:
    meta = {"name": "GROS corpus", "format": "png", "bounds": "-180,-85.0511,180,85.0511", "minzoom": "0", "maxzoom": "0",
            "type": "baselayer", "version": "1.3", "description": "corpus de teste"}
    params = [("INSERT INTO metadata VALUES (?, ?)", kv) for kv in meta.items()]
    params.append(("INSERT INTO tiles VALUES (0, 0, 0, ?)", (png(256, 256),)))
    return sqlite_bytes("CREATE TABLE metadata (name TEXT, value TEXT);"
                        "CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB);"
                        "CREATE UNIQUE INDEX tile_index ON tiles (zoom_level, tile_column, tile_row);",
                        params, ["PRAGMA application_id = 1297105496"])


def e57(pontos: list[tuple[float, float, float]]) -> bytes:
    """Nuvem de pontos ASTM E57: páginas de 1024 bytes (1020 úteis + CRC-32C), uma varredura em ponto flutuante."""
    fisico = lambda logico: logico // 1020 * 1024 + logico % 1020  # noqa: E731
    colunas = [struct.pack(f"<{len(pontos)}d", *[p[i] for p in pontos]) for i in range(3)]
    corpo = b"".join(le16(len(c)) for c in colunas) + b"".join(colunas)
    pacote = pad(bytes([1, 0]) + le16(0) + le16(3) + corpo, 4)
    pacote = pacote[:2] + le16(len(pacote) - 1) + pacote[4:]
    ini = 48
    secao = (bytes([1]) + bytes(7) + le64(32 + len(pacote)) + le64(fisico(ini + 32)) + le64(0)) + pacote
    coords = "".join(f'<{c} type="Float"/>' for c in ("cartesianX", "cartesianY", "cartesianZ"))
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<e57Root type="Structure" xmlns="http://www.astm.org/COMMIT/E57/2010-e57-v1.0">'
           '<formatName type="String"><![CDATA[ASTM E57 3D Imaging Data File]]></formatName>'
           '<guid type="String"><![CDATA[{4752D0E5-0000-4000-8000-000000000057}]]></guid>'
           '<versionMajor type="Integer">1</versionMajor><versionMinor type="Integer">0</versionMinor>'
           '<e57LibraryVersion type="String"><![CDATA[GROS corpus]]></e57LibraryVersion><coordinateMetadata type="String"/>'
           '<data3D type="Vector" allowHeterogeneousChildren="1"><vectorChild type="Structure">'
           '<guid type="String"><![CDATA[{4752D0E5-0000-4000-8000-000000000058}]]></guid>'
           '<name type="String"><![CDATA[GROS corpus]]></name>'
           f'<points type="CompressedVector" fileOffset="{fisico(ini)}" recordCount="{len(pontos)}">'
           f'<prototype type="Structure">{coords}</prototype>'
           '<codecs type="Vector" allowHeterogeneousChildren="1"/></points></vectorChild></data3D>'
           '<images2D type="Vector" allowHeterogeneousChildren="1"/></e57Root>\n').encode()
    p_xml = ini + len(secao)
    paginas = -(-(p_xml + len(xml)) // 1020)
    cab = b"ASTM-E57" + le32(1) + le32(0) + le64(paginas * 1024) + le64(fisico(p_xml)) + le64(len(xml)) + le64(1024)
    logico = (cab + secao + xml).ljust(paginas * 1020, b"\0")
    saida = b""
    for i in range(paginas):
        pag = logico[i * 1020:(i + 1) * 1020]
        saida += pag + be32(_crc32c(pag))
    return saida


def pgp_ascii(rotulo: str, dados: bytes) -> bytes:
    """Armadura ASCII do OpenPGP (.asc), com o CRC-24."""
    crc = 0xB704CE
    for c in dados:
        crc ^= c << 16
        for _ in range(8):
            crc = (crc << 1) ^ (0x1864CFB if crc & 0x800000 else 0)
    b64 = base64.b64encode(dados).decode()
    linhas = [b64[i:i + 64] for i in range(0, len(b64), 64)]
    soma = base64.b64encode((crc & 0xFFFFFF).to_bytes(3, "big")).decode()
    return "\n".join([f"-----BEGIN PGP {rotulo}-----", "", *linhas, "=" + soma, f"-----END PGP {rotulo}-----", ""]).encode()
