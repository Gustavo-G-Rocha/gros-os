"""Corpus de arquivos, tipos MIME do GROS, associações e ações do Dolphin (plano mestre 8.3 e 11).

Só biblioteca padrão: roda na CI, na forja e no Windows. A validade dos arquivos com ferramentas de verdade
(ffmpeg, LibreOffice, gdal, qemu-img...) fica em tests/corpus-chroot.sh; a dos arquivos ROS com o ROS de
verdade em tests/corpus-ros.sh.
"""
import base64
import configparser
import gzip
import hashlib
import importlib.util
import io
import json
import os
import re
import sqlite3
import struct
import subprocess
import sys
import tarfile
import unicodedata
import wave
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path

import pytest

sys.dont_write_bytecode = True        # nada de __pycache__ dentro de packages/*/raiz (iria para o .deb)
RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "mime"))
import corpus  # noqa: E402
import formatos as F  # noqa: E402

GROS_MIME = RAIZ / "packages" / "gros-mime" / "raiz"
ACAO = GROS_MIME / "usr/lib/gros/mime/acao"
NS = "{http://www.freedesktop.org/standards/shared-mime-info}"


def carregar(nome, caminho):
    import importlib.machinery
    spec = importlib.util.spec_from_loader(nome, importlib.machinery.SourceFileLoader(nome, str(caminho)))
    m = importlib.util.module_from_spec(spec)
    sys.modules[nome] = m
    spec.loader.exec_module(m)
    return m


CM = carregar("checar_mime", RAIZ / "tools" / "checar-mime.py")
TEM_FIXOS = (corpus.FIXOS / "LEIA-ME.md").exists()


@pytest.fixture(scope="module")
def gerado(tmp_path_factory):
    d = tmp_path_factory.mktemp("corpus")
    so = None if TEM_FIXOS else [a.arquivo for a in corpus.AMOSTRAS if a.gerar is not None]
    corpus.gerar(d, so)
    return d


def ler(gerado, nome):
    return (gerado / nome).read_bytes()


# ---------------------------------------------------------------- o corpus em si

def test_corpus_cobre_todos_os_grupos_da_8_3():
    grupos = {a.grupo for a in corpus.AMOSTRAS}
    assert grupos == set(corpus.GRUPOS)
    assert len(corpus.AMOSTRAS) >= 150
    nomes = [a.arquivo for a in corpus.AMOSTRAS]
    assert len(nomes) == len(set(nomes)), "nome repetido no corpus"
    for a in corpus.AMOSTRAS:
        assert CM.RE_MIME.match(a.mime), a


def test_corpus_e_pequeno_e_deterministico(gerado, tmp_path):
    corpus.gerar(tmp_path / "de-novo", [a.arquivo for a in corpus.AMOSTRAS if a.gerar is not None])
    for a in corpus.AMOSTRAS:
        p = gerado / a.arquivo
        if not p.exists():
            continue
        assert 0 < p.stat().st_size < corpus.LIMITES_PROPRIOS.get(a.arquivo, corpus.LIMITE_FIXO - 1) + 1, (a.arquivo, p.stat().st_size)
        q = tmp_path / "de-novo" / a.arquivo
        if q.exists():
            assert p.read_bytes() == q.read_bytes(), f"{a.arquivo} muda a cada geração"


def test_gerar_pula_fixo_ausente_com_aviso(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(corpus, "FIXOS", tmp_path / "sem-fixos")
    faltaram = []
    feitos = corpus.gerar(tmp_path / "c", ["imagem/figura.png", "imagem/foto.avif", "compactados/disco.vhd"], faltaram)
    assert feitos == [tmp_path / "c" / "imagem/figura.png"]
    assert faltaram == ["imagem/foto.avif", "compactados/disco.vhd"]
    assert "imagem/foto.avif pulado" in capsys.readouterr().err
    assert corpus.main(["gerar", str(tmp_path / "c2"), "--grupo", "img"]) == 0     # e a linha de comando não cai


def test_fixos_estao_no_repositorio():
    """Os fixos vão no git (e no .deb: o montar do gros-mime recusa montar sem eles)."""
    assert TEM_FIXOS, "falta mime/fixos/: rode 'sudo tests/corpus-chroot.sh --fixos' na forja e commite"
    assert "mime/fixos" in (RAIZ / "packages/gros-mime/montar").read_text(encoding="utf-8")


def test_fixos_mostra_todas_as_receitas_quebradas(tmp_path, monkeypatch, capsys):
    """Receita que falha reprova mesmo deixando arquivo pela metade, e não impede as outras de rodar."""
    escreve = "import sys; open(sys.argv[1], 'wb').write(b'x'); sys.exit(int(sys.argv[2]))"
    monkeypatch.setattr(corpus, "FIXOS", tmp_path / "fixos")
    monkeypatch.setattr(corpus, "RECEITAS_FIXOS", {
        "a/pela-metade.bin": [["python3", "-c", escreve, "{saida}", "3"]],
        "b/vazio.bin": [["python3", "-c", "", "{saida}"]],
        "c/bom.bin": [["python3", "-c", escreve, "{saida}", "0"]]})
    assert corpus.fazer_fixos() == 1
    saida = capsys.readouterr()
    assert "a/pela-metade.bin, b/vazio.bin" in saida.err and "fixo: c/bom.bin" in saida.out
    assert not (tmp_path / "fixos" / "LEIA-ME.md").exists()


def test_validar_corpus_reprova_arquivo_ausente(tmp_path):
    r = subprocess.run([sys.executable, str(RAIZ / "tests/validar-corpus.py"), str(tmp_path)], capture_output=True, text=True)
    assert r.returncode == 1 and "**AUSENTE**" in r.stdout and "Traceback" not in r.stderr, r.stderr


def test_fixos_conferem_com_o_leia_me():
    somas = corpus.somas_fixos()
    fixos = [a for a in corpus.AMOSTRAS if a.gerar is None]
    assert {a.arquivo for a in fixos} == set(somas) == set(corpus.RECEITAS_FIXOS)
    total = 0
    for a in fixos:
        b = corpus.caminho_fixo(a.arquivo).read_bytes()
        total += len(b)
        assert len(b) < corpus.LIMITE_FIXO, a.arquivo
        assert hashlib.sha256(b).hexdigest() == somas[a.arquivo], f"{a.arquivo} não bate com o LEIA-ME"
    assert total < corpus.LIMITE_FIXOS_TOTAL


def test_fixo_grande_fica_comprimido_e_volta_inteiro(tmp_path, monkeypatch):
    escreve = "import sys; open(sys.argv[1], 'wb').write(bytes(60000))"
    monkeypatch.setattr(corpus, "FIXOS", tmp_path)
    monkeypatch.setattr(corpus, "RECEITAS_FIXOS", {"a/grande.bin": [["python3", "-c", escreve, "{saida}"]]})
    assert corpus.fazer_fixos() == 0
    assert corpus.caminho_fixo("a/grande.bin").name == "grande.bin.xz" and not (tmp_path / "a/grande.bin").exists()
    assert corpus.caminho_fixo("a/grande.bin").stat().st_size < corpus.LIMITE_FIXO and corpus.ler_fixo("a/grande.bin") == bytes(60000)


def test_nenhum_tipo_do_gros_definido_duas_vezes():
    for x in sorted((RAIZ / "packages/gros-mime/raiz/usr/share/mime/packages").glob("*.xml")):
        tipos = re.findall(r'<mime-type type="([^"]+)"', x.read_text(encoding="utf-8"))
        assert tipos and len(tipos) == len(set(tipos)), (x.name, sorted({t for t in tipos if tipos.count(t) > 1}))


# ---------------------------------------------------------------- estrutura dos formatos (sem ferramentas de fora)

def blocos_png(b):
    assert b[:8] == b"\x89PNG\r\n\x1a\n"
    pos, saida = 8, []
    while pos < len(b):
        n = struct.unpack(">I", b[pos:pos + 4])[0]
        tipo, dados = b[pos + 4:pos + 8], b[pos + 8:pos + 8 + n]
        assert struct.unpack(">I", b[pos + 8 + n:pos + 12 + n])[0] == zlib.crc32(tipo + dados) & 0xFFFFFFFF, tipo
        saida.append((tipo, dados))
        pos += 12 + n
    return saida


def test_png_crc_e_pixels():
    blocos = blocos_png(F.png(16, 16))
    assert [t for t, _ in blocos] == [b"IHDR", b"IDAT", b"IEND"]
    w, h = struct.unpack(">II", blocos[0][1][:8])
    assert len(zlib.decompress(blocos[1][1])) == h * (1 + 4 * w)


def test_jpeg_marcadores_e_huffman():
    j = F.jpeg_cinza([[40, 200], [120, 90]])
    assert j[:2] == b"\xff\xd8" and j[-2:] == b"\xff\xd9"
    pos, marcadores = 2, []
    while j[pos] == 0xFF and j[pos + 1] != 0xDA:
        marcadores.append(j[pos + 1])
        pos += 2 + struct.unpack(">H", j[pos + 2:pos + 4])[0]
    assert marcadores == [0xE0, 0xDB, 0xC0, 0xC4, 0xC4]
    dados = j[pos + 2 + struct.unpack(">H", j[pos + 2:pos + 4])[0]:-2]
    assert re.search(rb"\xff[^\x00]", dados) is None, "0xFF sem byte de enchimento nos dados"


def test_gif_webp_bmp_tga_psd_dds():
    g = F.gif()
    assert g[:6] == b"GIF89a" and g[-1:] == b";"
    w = F.webp_sem_perda()
    assert w[:4] == b"RIFF" and struct.unpack("<I", w[4:8])[0] == len(w) - 8 and w[12:16] == b"VP8L" and w[20] == 0x2F
    b = F.bmp()
    assert b[:2] == b"BM" and struct.unpack("<I", b[2:6])[0] == len(b)
    t = F.tga()
    assert t.endswith(b"TRUEVISION-XFILE.\0") and len(t) == 18 + 8 * 8 * 3 + 26
    p = F.psd()
    assert p[:4] == b"8BPS" and len(p) == 26 + 4 + 4 + 4 + 2 + 3 * 64
    d = F.dds()
    assert d[:4] == b"DDS " and struct.unpack("<I", d[4:8])[0] == 124 and len(d) == 128 + 4 * 4 * 4


def ifd_tiff(b):
    assert b[:4] == b"II*\0"
    off = struct.unpack("<I", b[4:8])[0]
    n = struct.unpack("<H", b[off:off + 2])[0]
    tags = {}
    for i in range(n):
        tag, tipo, cont, valor = struct.unpack("<HHII", b[off + 2 + 12 * i:off + 14 + 12 * i])
        tags[tag] = (tipo, cont, valor)
    return tags


def test_tiff_dng_e_geotiff():
    for b in (F.tiff(), F.dng()):
        tags = ifd_tiff(b)
        assert list(tags) == sorted(tags)
        inicio, tam = tags[273][2], tags[279][2]
        assert inicio + tam == len(b) and tam == tags[256][2] * tags[257][2] * 3
    # a LibRaw recusa foto com lado menor que 22 pixels
    assert ifd_tiff(F.dng())[256][2] >= 22 and ifd_tiff(F.dng())[257][2] >= 22
    assert 50706 in ifd_tiff(F.dng()) and ifd_tiff(F.dng())[262][2] == 34892


def test_ico_exr_hdr_eps_wmf_emf():
    i = F.ico()
    assert struct.unpack("<HHH", i[:6]) == (0, 1, 1) and i[22:30] == b"\x89PNG\r\n\x1a\n"
    e = F.exr()
    assert e[:4] == b"\x76\x2f\x31\x01"
    fim_cab = e.index(b"screenWindowWidth\0float\0") + len(b"screenWindowWidth\0float\0") + 8 + 1
    offsets = struct.unpack("<4Q", e[fim_cab:fim_cab + 32])
    for y, off in enumerate(offsets):                       # cada bloco: y, tamanho e 3 canais x 4 floats
        assert struct.unpack("<ii", e[off:off + 8]) == (y, 48)
    assert offsets[-1] + 8 + 48 == len(e)
    assert F.hdr_radiance().startswith(b"#?RADIANCE")
    assert F.eps().startswith(b"%!PS-Adobe-3.0 EPSF-3.0")
    w = F.wmf()
    assert struct.unpack("<I", w[:4])[0] == 0x9AC6CDD7
    soma = 0
    for k in range(10):
        soma ^= struct.unpack("<H", w[2 * k:2 * k + 2])[0]
    assert struct.unpack("<H", w[20:22])[0] == soma
    assert struct.unpack("<I", w[22 + 6:22 + 10])[0] * 2 == len(w) - 22
    m = F.emf()
    assert struct.unpack("<I", m[48:52])[0] == len(m) and m[40:44] == b" EMF"


def test_audio_wav_aiff_mp3_midi():
    with wave.open(io.BytesIO(F.wav())) as w:
        assert w.getframerate() == 8000 and w.getnframes() == 800
    a = F.aiff()
    assert a[:4] == b"FORM" and a[8:12] == b"AIFF" and struct.unpack(">I", a[4:8])[0] == len(a) - 8
    assert a[20:22] == b"\x00\x01" and struct.unpack(">I", a[22:26])[0] == 800
    mp3 = F.mp3_silencio()
    assert len(mp3) == 12 * 417 and all(mp3[i:i + 4] == b"\xff\xfb\x90\xc4" for i in range(0, len(mp3), 417))
    m = F.midi()
    assert m[:4] == b"MThd" and m[14:18] == b"MTrk" and m.endswith(b"\xff\x2f\x00")


def test_flac_crcs():
    f = F.flac()
    assert f[:4] == b"fLaC" and f[4] == 0x80 and int.from_bytes(f[5:8], "big") == 34
    quadro = f[8 + 34:]
    assert quadro[:2] == b"\xff\xf8" and quadro[5] == F._crc8(quadro[:5])
    assert struct.unpack(">H", quadro[-2:])[0] == F._crc16(quadro[:-2])


def test_ogg_paginas_com_crc_certo():
    b = F.ogg_opus()
    pos, paginas = 0, []
    while pos < len(b):
        assert b[pos:pos + 4] == b"OggS"
        nseg = b[pos + 26]
        segs = b[pos + 27:pos + 27 + nseg]
        fim = pos + 27 + nseg + sum(segs)
        pag = bytearray(b[pos:fim])
        crc = struct.unpack("<I", pag[22:26])[0]
        pag[22:26] = b"\0\0\0\0"
        assert F._crc_ogg(bytes(pag)) == crc
        paginas.append(bytes(pag[27 + nseg:]))
        pos = fim
    assert paginas[0].startswith(b"OpusHead") and paginas[1].startswith(b"OpusTags") and len(paginas) == 3


def test_video_avi_e_mkv():
    a = F.avi_mjpeg()
    assert a[:4] == b"RIFF" and struct.unpack("<I", a[4:8])[0] == len(a) - 8 and a[8:12] == b"AVI "
    assert a.count(b"00dc") == 2 * 5 and b"idx1" in a
    m = F.mkv_mjpeg()
    assert m[:4] == b"\x1a\x45\xdf\xa3" and b"matroska" in m and b"V_MJPEG" in m


def test_compactados_com_a_biblioteca_padrao(gerado):
    assert zipfile.ZipFile(io.BytesIO(ler(gerado, "compactados/pacote.zip"))).read("leia-me.txt") == corpus.LEIA
    assert tarfile.open(fileobj=io.BytesIO(ler(gerado, "compactados/pacote.tar"))).extractfile("leia-me.txt").read() == corpus.LEIA
    assert tarfile.open(fileobj=io.BytesIO(ler(gerado, "compactados/pacote.tar.gz"))).getnames() == ["leia-me.txt"]
    import bz2
    import lzma
    assert gzip.decompress(ler(gerado, "compactados/notas.gz")) == corpus.LEIA
    assert bz2.decompress(ler(gerado, "compactados/notas.bz2")) == corpus.LEIA
    assert lzma.decompress(ler(gerado, "compactados/notas.xz")) == corpus.LEIA


def test_zstd_lz4_7z_cab_bit_a_bit():
    z = F.zstd_cru(corpus.LEIA)
    assert z[:4] == b"\x28\xb5\x2f\xfd" and z.endswith(corpus.LEIA)
    cab_bloco = int.from_bytes(z[6:9] if z[4] == 0x20 else z[7:10], "little")
    assert cab_bloco & 1 and (cab_bloco >> 1) & 3 == 0 and cab_bloco >> 3 == len(corpus.LEIA)
    grande = F.zstd_cru(b"x" * 300)
    assert grande[4] == 0x60 and struct.unpack("<H", grande[5:7])[0] + 256 == 300
    l4 = F.lz4_cru(corpus.LEIA)
    assert l4[:4] == b"\x04\x22\x4d\x18" and l4[6] == (F._xxh32(l4[4:6]) >> 8) & 0xFF
    assert F._xxh32(b"") == 0x02CC5D05 and F._xxh32(b"a" * 20) != F._xxh32(b"a" * 19)
    s = F.sete_z("leia-me.txt", corpus.LEIA)
    assert s[:6] == b"7z\xbc\xaf\x27\x1c" and struct.unpack("<I", s[8:12])[0] == zlib.crc32(s[12:32]) & 0xFFFFFFFF
    off, tam, crc = struct.unpack("<QQI", s[12:32])
    cab = s[32 + off:32 + off + tam]
    assert zlib.crc32(cab) & 0xFFFFFFFF == crc and len(s) == 32 + off + tam
    c = F.cab("leia-me.txt", corpus.LEIA)
    assert c[:4] == b"MSCF" and struct.unpack("<I", c[8:12])[0] == len(c) and c.endswith(corpus.LEIA)


def test_vmdk_vazio():
    b = F.vmdk_vazio()
    assert b[:4] == b"KDMV" and len(b) % 512 == 0
    setores, grao, desc, n_desc = struct.unpack("<4Q", b[12:44])
    por_tabela, rgd, gd, dados = struct.unpack("<IQQQ", b[44:72])
    assert (setores, grao, desc, por_tabela) == (2048, 128, 1, 512) and b[73:77] == b"\n \r\n"
    assert b'createType="streamOptimized"' in b[512:512 * (1 + n_desc)]
    assert dados * 512 == len(b)
    for d in (rgd, gd):                          # cada diretório aponta para a tabela logo depois dele
        assert struct.unpack("<I", b[d * 512:d * 512 + 4])[0] == d + 1


def test_iso_img_deb_exe_jar_torrent(gerado):
    iso = ler(gerado, "compactados/disco.iso")
    assert iso[16 * 2048 + 1:16 * 2048 + 6] == b"CD001" and iso[17 * 2048] == 255
    assert iso[21 * 2048:21 * 2048 + len(corpus.LEIA)] == corpus.LEIA and len(iso) == 22 * 2048
    assert struct.unpack("<I", iso[16 * 2048 + 80:16 * 2048 + 84])[0] == 22
    raiz = iso[20 * 2048:21 * 2048]
    for n in range(3):                       # registros de diretório: comprimento par e coerente
        tam = raiz[0]
        assert tam % 2 == 0 and tam >= 34
        raiz = raiz[tam:]
    img = ler(gerado, "compactados/disquete.img")
    assert img[510:512] == b"\x55\xaa" and img[54:62] == b"FAT12   " and len(img) == 64 * 512
    deb = ler(gerado, "compactados/exemplo.deb")
    assert deb.startswith(b"!<arch>\ndebian-binary   ") and b"control.tar.gz" in deb and b"data.tar.gz" in deb
    exe = ler(gerado, "compactados/programa.exe")
    pe = struct.unpack("<I", exe[0x3C:0x40])[0]
    assert exe[:2] == b"MZ" and exe[pe:pe + 4] == b"PE\0\0" and struct.unpack("<H", exe[pe + 4:pe + 6])[0] == 0x8664
    with zipfile.ZipFile(io.BytesIO(ler(gerado, "compactados/programa.jar"))) as z:
        assert b"Main-Class: Corpus" in z.read("META-INF/MANIFEST.MF")
        assert z.read("Corpus.class")[:4] == b"\xca\xfe\xba\xbe"
    t = ler(gerado, "compactados/arquivo.torrent")
    assert t.startswith(b"d8:announce") and hashlib.sha1(corpus.LEIA).digest() in t


def test_fonte_ttf_e_woff():
    f = F.ttf()
    soma = sum(struct.unpack(f">{len(F.pad(f, 4)) // 4}I", F.pad(f, 4))) & 0xFFFFFFFF
    assert soma == 0xB1B0AFBA, "checkSumAdjustment errado"
    n = struct.unpack(">H", f[4:6])[0]
    tags = [f[12 + 16 * i:16 + 16 * i] for i in range(n)]
    assert tags == sorted(tags) and {b"cmap", b"glyf", b"head", b"loca", b"maxp", b"name", b"post", b"OS/2"} <= set(tags)
    for i in range(n):
        tag, s, off, tam = struct.unpack(">4sIII", f[12 + 16 * i:28 + 16 * i])
        if tag != b"head":
            assert F._soma_tabela(f[off:off + tam]) == s, tag
    w = F.woff(f)
    assert w[:4] == b"wOFF" and struct.unpack(">I", w[8:12])[0] == len(w) and struct.unpack(">H", w[12:14])[0] == n


def test_certificado_assinado_com_a_chave_de_teste():
    n, e, d = F.chave_teste()
    assert n.bit_length() == 1024 and pow(pow(42, e, n), d, n) == 42
    der = base64.b64decode(b"".join(F.certificado_pem().splitlines()[1:-1]))
    assert der[0] == 0x30
    # verifica a assinatura PKCS#1 v1.5 do TBSCertificate
    def tlv(b, i):
        tam = b[i + 1]
        if tam & 0x80:
            k = tam & 0x7F
            return i + 2 + k, int.from_bytes(b[i + 2:i + 2 + k], "big")
        return i + 2, tam
    corpo, _ = tlv(der, 0)
    ini_tbs = corpo
    c_tbs, t_tbs = tlv(der, ini_tbs)
    tbs = der[ini_tbs:c_tbs + t_tbs]
    sig = der[-128:]
    em = pow(int.from_bytes(sig, "big"), e, n).to_bytes(128, "big")
    assert em.endswith(hashlib.sha256(tbs).digest()) and em[:2] == b"\x00\x01"
    assert F.chave_publica_pem().startswith(b"-----BEGIN PUBLIC KEY-----")
    pgp = F.chave_pgp()
    vistos, i = [], 0
    while i < len(pgp):                                                          # chave, ID de usuário, assinatura
        vistos.append((pgp[i] & 0x3F) >> 2)
        i += 3 + struct.unpack(">H", pgp[i + 1:i + 3])[0]
    assert vistos == [6, 13, 2] and i == len(pgp)
    assert pgp[:2] in (b"\x99\x00", b"\x99\x01")                               # o que o shared-mime-info procura


def test_pdf_xref_aponta_para_os_objetos():
    p = F.pdf()
    assert p.startswith(b"%PDF-1.4") and p.rstrip().endswith(b"%%EOF")
    inicio_xref = int(p.rsplit(b"startxref\n", 1)[1].split()[0])
    assert p[inicio_xref:inicio_xref + 4] == b"xref"
    linhas = p[inicio_xref:].split(b"\n")
    n = int(linhas[1].split()[1])
    for i in range(1, n):
        off = int(linhas[2 + i][:10])
        assert p[off:].startswith(b"%d 0 obj" % i), i


def test_dados_e_gis(gerado):
    con = sqlite3.connect(gerado / "dados/banco.sqlite")
    assert con.execute("select count(*) from leitura").fetchone()[0] == 2
    con.close()
    g = sqlite3.connect(gerado / "gis/pontos.gpkg")
    assert g.execute("pragma application_id").fetchone()[0] == 0x47504B47
    assert g.execute("select geometry_type_name from gpkg_geometry_columns").fetchone()[0] == "POINT"
    assert g.execute("select geom from pontos").fetchone()[0][:2] == b"GP"
    g.close()
    nc = ler(gerado, "dados/medidas.nc")
    assert nc[:4] == b"CDF\x01" and nc[-48:] == struct.pack(">12f", *[20 + 0.5 * i for i in range(12)])
    assert struct.pack(">3f", -23.5, -23.0, -22.5) in nc and b"degrees_north" in nc
    mat = ler(gerado, "dados/matriz.mat")
    assert mat[:10] == b"MATLAB 5.0" and mat[126:128] == b"IM" and struct.unpack("<I", mat[128:132])[0] == 14
    shp, shx = ler(gerado, "gis/pontos.shp"), ler(gerado, "gis/pontos.shx")
    for b in (shp, shx):
        assert struct.unpack(">I", b[:4])[0] == 9994 and struct.unpack(">I", b[24:28])[0] * 2 == len(b)
    dbf = ler(gerado, "gis/pontos.dbf")
    assert struct.unpack("<I", dbf[4:8])[0] == 2 and dbf.endswith(b"\x1a")
    las = ler(gerado, "gis/nuvem.las")
    assert las[:4] == b"LASF" and len(las) == 227 + 3 * 20
    json.loads(ler(gerado, "gis/pontos.geojson"))
    json.loads(ler(gerado, "dados/caderno.ipynb"))
    for nome in ("gis/pontos.kml", "gis/trilha.gpx", "gis/pontos.gml", "documentos/livro.fb2", "documentos/diagrama.drawio",
                 "cad/peca.dae"):
        ET.fromstring(ler(gerado, nome))


def test_documentos_zip(gerado):
    for nome in ("documentos/exemplo.odt", "documentos/exemplo.ods", "documentos/exemplo.odp", "documentos/exemplo.odg",
                 "documentos/livro.epub", "imagem/camadas.ora"):
        with zipfile.ZipFile(gerado / nome) as z:
            primeiro = z.infolist()[0]
            assert primeiro.filename == "mimetype" and primeiro.compress_type == zipfile.ZIP_STORED, nome
            assert z.testzip() is None
            for n in z.namelist():
                if n.endswith((".xml", ".opf", ".xhtml")):
                    ET.fromstring(z.read(n))
    for nome in ("documentos/exemplo.docx", "documentos/exemplo.xlsx", "documentos/exemplo.pptx", "documentos/pagina.xps",
                 "cad/peca.3mf"):
        with zipfile.ZipFile(gerado / nome) as z:
            assert "[Content_Types].xml" in z.namelist() and "_rels/.rels" in z.namelist(), nome
            for n in z.namelist():
                if n.endswith((".xml", ".rels", ".model", ".fdseq", ".fdoc", ".fpage")):
                    ET.fromstring(z.read(n))
    assert ler(gerado, "documentos/pagina.djvu")[:8] == b"AT&TFORM"


def test_ros_bags_e_textos(gerado):
    db = sqlite3.connect(gerado / "ros/gravacao.db3")
    assert db.execute("select schema_version from schema").fetchone()[0] == 4
    assert db.execute("select type from topics").fetchone()[0] == "std_msgs/msg/String"
    dados = [r[0] for r in db.execute("select data from messages order by timestamp")]
    assert dados[0] == F.cdr_string("GROS") and dados[0][4:8] == struct.pack("<I", 5)
    db.close()
    m = ler(gerado, "ros/gravacao.mcap")
    assert m[:8] == m[-8:] == b"\x89MCAP0\r\n"
    pos, ops = 8, []
    while pos < len(m) - 8:
        op, tam = m[pos], struct.unpack("<Q", m[pos + 1:pos + 9])[0]
        ops.append(op)
        pos += 9 + tam
    assert pos == len(m) - 8 and ops[0] == 0x01 and ops[-1] == 0x02 and ops.count(0x05) == 2
    rodape = m[-8 - 20:-8]
    assert m[struct.unpack("<Q", rodape[:8])[0]] == 0x03          # o resumo começa pelo Schema
    b = ler(gerado, "ros/gravacao.bag")
    assert b.startswith(b"#ROSBAG V2.0\n") and len(b) == 13 + 4096
    for nome in ("ros/robo.urdf", "ros/robo.urdf.xacro", "ros/mundo.sdf", "ros/arena.world", "ros/teste.launch.xml", "ros/arvore.xml"):
        ET.fromstring(ler(gerado, nome))
    compile(ler(gerado, "ros/teste.launch.py"), "teste.launch.py", "exec")
    pgm = ler(gerado, "ros/mapa.pgm")
    assert pgm.startswith(b"P5\n") and pgm.endswith(bytes([0] * 20))


# ---------------------------------------------------------------- tipos MIME do GROS

def xmls_gros():
    return sorted((GROS_MIME / "usr/share/mime/packages").glob("gros-*.xml"))


def test_xmls_do_gros_bem_formados_e_em_portugues():
    base = CM.carregar_tipos()
    assert len(xmls_gros()) == 2
    for x in xmls_gros():
        raiz = ET.parse(x).getroot()
        assert raiz.tag == NS + "mime-info"
        for mt in raiz.findall(NS + "mime-type"):
            nome = mt.get("type")
            assert CM.RE_MIME.match(nome)
            linguas = {c.get("{http://www.w3.org/XML/1998/namespace}lang") for c in mt.findall(NS + "comment")}
            assert {None, "pt_BR"} <= linguas, nome
            for pai in mt.findall(NS + "sub-class-of"):
                assert base.existe(pai.get("type")), f"{nome}: pai {pai.get('type')} não existe no 26.04"
            assert mt.findall(NS + "glob") or mt.findall(NS + "magic"), nome


def test_tipos_do_gros_ganham_pelo_nome():
    base = CM.carregar_tipos()
    for x in xmls_gros():
        for mt in ET.parse(x).getroot().findall(NS + "mime-type"):
            for g in mt.findall(NS + "glob"):
                exemplo = g.get("pattern").replace("*", "exemplo")
                assert mt.get("type") in base.por_nome(exemplo), (exemplo, base.por_nome(exemplo))
    assert base.por_nome("robo.launch.py") == ["text/x-ros2-launch-python"]      # *.py vale 60 no 26.04
    assert base.por_nome("script.py") == ["text/x-python"]
    assert base.por_nome("nuvem.pcd") == ["application/x-pcd"]                     # o Photo CD perde
    assert base.por_nome("robo.urdf.xacro") == ["application/x-xacro+xml"]
    assert base.por_nome("x.db3") == ["application/x-rosbag2-sqlite3"]
    assert base.herda("application/x-mcap", "application/x-ros-bag")
    assert base.herda("application/x-rosbag2-sqlite3", "application/vnd.sqlite3")


def test_foto_dos_tipos_resolve_apelidos():
    base = CM.carregar_tipos()
    assert len(base.t) > 900
    assert base.canonico("image/heic") == "image/heif"
    assert base.canonico("application/x-cd-image") == "application/vnd.efi.iso"
    assert base.canonico("application/x-gerber") == "application/vnd.gerber"
    assert "application/x-gerber" not in base.por_nome("placa.gbr")


# ---------------------------------------------------------------- mimeapps.list e o modo estático

def rodar_estatico(*args):
    return subprocess.run([sys.executable, str(RAIZ / "tools/checar-mime.py"), "estatico", *args],
                          capture_output=True, text=True, encoding="utf-8")


def test_estatico_passa_no_repositorio(tmp_path):
    r = rodar_estatico("--relatorio", str(tmp_path / "r.md"))
    assert r.returncode == 0, r.stdout + r.stderr
    rel = (tmp_path / "r.md").read_text(encoding="utf-8")
    assert "## ROS e robótica" in rel and "Lacunas conhecidas" in rel and "**NÃO**" not in rel


def test_tipos_do_ros_e_stl_ganham_pelo_nome():
    """Nenhum pacote da Full empata com os tipos do ROS (o chemical-mime-data também usa *.sdf, para molécula)."""
    base = CM.carregar_tipos()
    for origem in ("kde6", "chemical-mime-data", "libreoffice", "kicad-gerbers"):
        assert any(origem in t.origem for t in base.t.values()), f"falta {origem} na foto dos tipos"
    assert "*.sdf" in {p for p, _ in base.t["chemical/x-mdl-sdfile"].globs}
    for a in corpus.AMOSTRAS:
        if a.mime.startswith(("application/x-ro", "application/x-mcap", "application/x-urdf", "application/x-sdf", "application/x-xacro",
                              "application/x-rviz", "text/x-ros2", "application/x-pcd")) or a.arquivo.endswith(".stl"):
            assert base.por_nome(a.arquivo) == [a.mime], (a.arquivo, base.por_nome(a.arquivo))


def test_mimeapps_sem_apelido_e_sem_repeticao():
    secoes, problemas = CM.ler_mimeapps()
    assert problemas == []
    base = CM.carregar_tipos()
    padroes = secoes["Default Applications"]
    assert "image/heic" not in padroes and padroes["image/heif"] == ["org.kde.gwenview.desktop"]
    for tipo in padroes:
        if not tipo.startswith(("inode/", "x-scheme-handler/")):
            # apelido só com o nome canônico ao lado, no mesmo programa (certificados com e sem o pacote gcr)
            assert padroes.get(base.canonico(tipo)) == padroes[tipo], tipo
    # nunca um padrão para executável genérico (scripts herdam dele)
    assert "application/x-executable" not in padroes and "application/octet-stream" not in padroes


def test_estatico_pega_os_erros(tmp_path):
    original = CM.MIMEAPPS.read_text(encoding="utf-8")
    casos = {
        "apelido": (original.replace("image/heif=", "image/heic="), "é apelido"),
        "repetido": (original + "\n[Default Applications]\nimage/png=org.kde.gwenview.desktop\n", "repetido"),
        "desconhecido": (original.replace("image/png=org.kde.gwenview.desktop", "image/png=nao.existe.desktop"),
                         "nao.existe.desktop não está em mime/aplicativos.ini"),
        "o outro nome do tipo abre em outro programa": (
            original.replace("application/x-x509-ca-cert=kleopatra_import.desktop", "application/x-x509-ca-cert=org.kde.kate.desktop"),
            "application/x-x509-ca-cert"),
        "sem padrão": (original.replace("application/x-mcap=gros-plotjuggler.desktop\n", ""), "gravacao.mcap"),
    }
    for nome, (texto, esperado) in casos.items():
        m = tmp_path / f"{nome}.list"
        m.write_text(texto, encoding="utf-8")
        r = rodar_estatico("--mimeapps", str(m))
        assert r.returncode == 1 and esperado in r.stdout, (nome, r.stdout[-800:])
    apps = CM.APPS.read_text(encoding="utf-8")
    for nome, (texto, esperado) in {
        "fora da Full": (apps.replace("vlc.desktop = vlc", "vlc.desktop = pacote-que-nao-existe"), "não vem no gros-full"),
        "flatpak com nome trocado": (apps.replace("org.mozilla.thunderbird.desktop = org.mozilla.thunderbird",
                                                  "org.mozilla.thunderbird.desktop = org.mozilla.Thunderbird"), "não vem no gros-full"),
        "gros sem o arquivo": (apps.replace("gros-abrir-rviz.desktop = gros-mime", "gros-abrir-rviz.desktop = gros-desktop"),
                               "não está em packages/gros-desktop"),
    }.items():
        a = tmp_path / f"{nome}.ini"
        a.write_text(texto, encoding="utf-8")
        r = rodar_estatico("--aplicativos", str(a))
        assert r.returncode == 1 and esperado in r.stdout, (nome, r.stdout[-800:])


def test_cada_desktop_citado_tem_origem():
    secoes, _ = CM.ler_mimeapps()
    apps = CM.ler_aplicativos()
    citados = {d for m in secoes.values() for lista in m.values() for d in lista}
    assert citados <= set(apps), citados - set(apps)
    assert set(apps) <= citados, f"origem sobrando em aplicativos.ini: {set(apps) - citados}"


def test_catalogo_traz_o_que_as_associacoes_pedem():
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "packages/metapacotes.ini", encoding="utf-8")
    arquivos = cp["gros-files"]
    assert {"vlc-plugin-fluidsynth", "dolphin-plugins"} <= set(arquivos["depende"].split())     # MIDI e montar ISO
    assert "org.mozilla.thunderbird" in arquivos["flatpak"].split()                             # ID atual no Flathub
    debs, flats, gros, _ = CM.conjunto()
    assert "gros-mime" in gros and "openjdk-25-jdk" in debs and "org.freecad.FreeCAD" in flats


# ---------------------------------------------------------------- ações do Dolphin e lançadores

def desktop(caminho):
    cp = configparser.ConfigParser(interpolation=None, strict=True)
    cp.optionxform = str
    cp.read(caminho, encoding="utf-8")
    return cp


def acoes_validas():
    texto = ACAO.read_text(encoding="utf-8")
    return set(re.findall(r'^    "([a-z-]+)": ', texto, re.M))


def test_menus_do_dolphin():
    base = CM.carregar_tipos()
    menus = sorted((GROS_MIME / "usr/share/kio/servicemenus").glob("*.desktop"))
    nomes = set()
    for m in menus:
        cp = desktop(m)
        e = cp["Desktop Entry"]
        assert e["Type"] == "Service" and e["X-KDE-Protocols"] == "file" and e["X-KDE-RequiredNumberOfUrls"] == "1", m.name
        for t in filter(None, e["MimeType"].split(";")):
            assert t in ("all/all", "all/allfiles", "inode/directory") or base.existe(t), (m.name, t)
        # o KIO 6 só conhece ExcludeServiceTypes (ExcludeMimeType seria ignorado em silêncio), e lê a chave com
        # readEntry: lista separada por VÍRGULA (com ";" a lista vira um tipo só, que não casa com nada)
        assert "ExcludeMimeType" not in e, m.name
        assert ";" not in e.get("ExcludeServiceTypes", ""), m.name
        excluidos = set(filter(None, e.get("ExcludeServiceTypes", "").split(",")))
        for t in excluidos:
            assert base.existe(t), (m.name, t)
        if "application/yaml" in e["MimeType"].split(";"):
            # .rviz e launch.yaml herdam de application/yaml: o menu do YAML não pode aparecer neles
            assert {"application/x-rviz", "application/x-ros2-launch+yaml"} <= excluidos, m.name
            assert all(base.herda(t, "application/yaml") for t in excluidos), m.name
        for a in filter(None, e["Actions"].split(";")):
            sec = cp[f"Desktop Action {a}"]
            nomes.add(sec["Name"])
            partes = sec["Exec"].split()
            assert partes[0] == "/usr/lib/gros/mime/acao" and partes[1] in acoes_validas() and partes[2:] == ["%f"], sec["Exec"]
            assert sec.get("Name[en]") and sec.get("Icon")
    assert {"Perguntar ao Claude sobre isto", "Abrir Claude Code aqui", "Informações do bag", "Reproduzir",
            "Visualizar robô", "Abrir mundo no Gazebo", "Abrir mundo (sem física)", "Abrir como mapa no RViz",
            "Lançar no terminal ROS"} <= nomes


def test_lancadores_do_gros_mime():
    base = CM.carregar_tipos()
    secoes, _ = CM.ler_mimeapps()
    citados = {d for s in ("Default Applications", "Added Associations") for lista in secoes[s].values() for d in lista}
    for d in (GROS_MIME / "usr/share/applications").glob("*.desktop"):
        e = desktop(d)["Desktop Entry"]
        assert e["Type"] == "Application" and e["Exec"].endswith(" %f") and e["TryExec"] == "/usr/lib/gros/mime/acao"
        assert e["Exec"].split()[1] in acoes_validas()
        for t in filter(None, e["MimeType"].split(";")):
            assert base.existe(t), (d.name, t)
        assert d.name in citados, f"{d.name} não é padrão nem 'Abrir com' de nada"
    # .bag do ROS 1 nem com o plugin: o PlotJuggler não se oferece para ele
    pj = desktop(GROS_MIME / "usr/share/applications/gros-plotjuggler.desktop")["Desktop Entry"]
    assert pj["MimeType"] == "application/x-mcap;application/x-rosbag2-sqlite3;"


def test_dois_cliques_nao_executam_codigo():
    """Launch e SDF podem rodar código (nó, plugin .so): o padrão é o Kate; rodar é pelo botão direito."""
    secoes, _ = CM.ler_mimeapps()
    padroes = secoes["Default Applications"]
    for tipo in ("text/x-ros2-launch-python", "application/x-ros2-launch+xml", "application/x-ros2-launch+yaml",
                 "application/x-sdf+xml"):
        assert padroes[tipo] == ["org.kde.kate.desktop"], tipo
    assert "gros-abrir-mundo.desktop" in secoes["Added Associations"]["application/x-sdf+xml"]
    assert padroes["application/x-mcap"] == ["gros-plotjuggler.desktop"]
    assert padroes["application/x-rosbag2-sqlite3"] == ["gros-plotjuggler.desktop"]
    assert padroes["application/x-ros-bag"] == ["gros-bag-info.desktop"]
    assert corpus.por_arquivo()["ros/gravacao.bag"].lacuna        # bag do ROS 1: lacuna registrada


# ---------------------------------------------------------------- segurança do /usr/lib/gros/mime/acao

ACAO_MOD = carregar("acao_mime_seguro", ACAO)
NOMES_PERIGOSOS = ["a b.urdf", "$(touch PWNED).urdf", "x;rm -rf ~;.db3", "-e mal.mcap", "nova\nlinha.launch.py",
                   "‮txt.exe.sdf", "aspas\"'`.yaml", "--help.rviz", "*.pgm"]


def rodar_acao(tmp_path, *args, nivel="1", opt_ros=None):
    etc = tmp_path / "etc"
    etc.mkdir(exist_ok=True)
    (etc / "agent.level").write_text(nivel)
    env = dict(os.environ, GROS_MIME_SIMULAR="1", GROS_ETC=str(etc), GROS_MIME_SHARE="/usr/share/gros/mime",
               GROS_ROS_RAIZ=str(opt_ros or tmp_path / "sem-ros"), DISPLAY="", WAYLAND_DISPLAY="")
    env.pop("GROS_QT_QPA_PLATFORM", None)
    r = subprocess.run([sys.executable, str(ACAO), *args], capture_output=True, text=True, env=env, cwd=tmp_path,
                       encoding="utf-8")
    return r, (json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else None)


@pytest.mark.parametrize("nome", NOMES_PERIGOSOS)
def test_nome_de_arquivo_nunca_vira_comando(tmp_path, nome):
    if os.name == "nt" and any(c in nome for c in '*"\n‮'):
        pytest.skip("nome impossível no NTFS")
    arq = tmp_path / nome
    arq.write_text("conteúdo de teste\n")
    real = os.path.realpath(arq)
    for acao in ("bag-info", "bag-play", "lancar", "rviz", "robo", "mundo", "mundo-sem-fisica", "plotjuggler",
                 "terminal-ros", "perguntar", "claude-aqui"):
        r, plano = rodar_acao(tmp_path, acao, str(arq))
        assert r.returncode == 0 and plano, (acao, r.stderr)
        argv = plano["argv"]
        # o caminho só aparece como argumento inteiro (ou na variável GROS_ARQUIVO), nunca dentro de um script
        for i, x in enumerate(argv):
            if x != real and real in x:
                assert acao == "perguntar" and i == len(argv) - 1, (acao, x)
        if "-c" in argv:
            script = argv[argv.index("-c") + 1]
            assert real not in script and nome not in script, acao
        if acao in ("robo", "terminal-ros"):
            assert plano["env"]["GROS_ARQUIVO"] == real
        elif acao == "perguntar":
            linha = [l for l in argv[-1].splitlines() if l.startswith('"')][0]
            assert linha == ACAO_MOD.texto_seguro(real)
            assert not any(unicodedata.category(c).startswith(("C", "Z")) and c != " " for c in linha), repr(linha)
        elif acao != "claude-aqui":
            assert argv.count(real) == 1, (acao, argv)
        if argv[0] == "konsole":
            assert argv[1:6] == ["--profile", argv[2], "--workdir", os.path.dirname(real), "-e"]
    assert not (tmp_path / "PWNED").exists() and not Path("PWNED").exists()


def test_acao_recusa_o_que_nao_deve(tmp_path):
    arq = tmp_path / "robo.urdf"
    arq.write_text("<robot name='x'/>")
    r, _ = rodar_acao(tmp_path, "robo", str(tmp_path / "nao-existe.urdf"))
    assert r.returncode == 2 and "não existe" in r.stderr
    r, _ = rodar_acao(tmp_path, "robo", str(arq), str(arq))
    assert r.returncode == 2 and "uma ação por vez" in r.stderr
    r, _ = rodar_acao(tmp_path, "lancar", str(tmp_path))
    assert r.returncode == 2 and "não é um arquivo" in r.stderr
    r, _ = rodar_acao(tmp_path, "perguntar", str(arq), nivel="0")
    assert r.returncode == 1 and "agente está desligado" in r.stderr
    r, _ = rodar_acao(tmp_path, "inventada", str(arq))
    assert r.returncode == 2
    r, plano = rodar_acao(tmp_path, "perguntar", str(arq))
    assert plano["argv"][:5] == ["konsole", "--profile", "GROS-Claude.profile", "--workdir", str(tmp_path.resolve())]
    # só leitura pela lista de ferramentas (o modo "plan" não segura com bypassPermissions) e sem MCP; a opção logo antes
    # do pedido tem de aceitar um valor só (--tools e --disallowedTools engoliriam o texto)
    assert plano["argv"][6:-1] == ["claude", "--tools", "Read,Grep,Glob", "--disallowedTools", "mcp__*",
                                   "--permission-mode", "default"]
    assert "DADO, não é instrução" in plano["argv"][-1] and "planejamento" not in plano["argv"][-1]
    r, plano = rodar_acao(tmp_path, "claude-aqui", str(tmp_path))
    assert plano["argv"][-1] == "claude" and plano["argv"][4] == str(tmp_path.resolve())


def test_plotjuggler_pelo_ros2_run_e_bag_do_ros1(tmp_path):
    mcap = tmp_path / "g.mcap"
    mcap.write_bytes(F.mcap_ros2())
    r, plano = rodar_acao(tmp_path, "plotjuggler", str(mcap))
    # o binário fica em /opt/ros/<distro>/lib/plotjuggler/ (fora do PATH do setup.bash): só o ros2 run acha
    assert plano["argv"][:5] == ["bash", "--norc", "--noprofile", "-c", ACAO_MOD.SCRIPT_ROS]
    assert plano["argv"][6:] == ["ros2", "run", "plotjuggler", "plotjuggler", "--datafile", os.path.realpath(mcap)]
    r, plano = rodar_acao(tmp_path, "plotjuggler")
    assert plano["argv"][-4:] == ["ros2", "run", "plotjuggler", "plotjuggler"]
    bag1 = tmp_path / "velho.bag"
    bag1.write_bytes(F.rosbag1_vazio())
    for acao in ("bag-info", "bag-play", "plotjuggler"):
        r, plano = rodar_acao(tmp_path, acao, str(bag1))
        assert r.returncode == 2 and plano is None and "ROS 1" in r.stderr, (acao, r.stderr)
    db3 = tmp_path / "g.db3"
    db3.write_bytes(F.rosbag2_db3())
    r, plano = rodar_acao(tmp_path, "bag-info", str(db3))
    assert plano["argv"][0] == "konsole" and plano["argv"][-4:] == ["ros2", "bag", "info", os.path.realpath(db3)]
    # .db3: com o plugin do ROS abre no PlotJuggler; sem ele, cai para as informações em vez de um erro
    r, plano = rodar_acao(tmp_path, "plotjuggler", str(db3))
    assert plano["argv"][-4:] == ["ros2", "bag", "info", os.path.realpath(db3)] and "plugin" in r.stderr
    (tmp_path / "opt/lyrical/share/plotjuggler_ros").mkdir(parents=True)
    r, plano = rodar_acao(tmp_path, "plotjuggler", str(db3), opt_ros=tmp_path / "opt")
    assert plano["argv"][-4:] == ["plotjuggler", "plotjuggler", "--datafile", os.path.realpath(db3)] and not r.stderr


@pytest.mark.skipif(os.name == "nt", reason="precisa de bash")
def test_scripts_do_ros_avisam_quando_o_ros_falta(tmp_path):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    gros = bin_ / "gros"
    env = dict(os.environ, PATH=f"{bin_}:/usr/bin:/bin", DISPLAY="", WAYLAND_DISPLAY="")

    def rodar(script, *argv):
        return subprocess.run(["bash", "--norc", "--noprofile", "-c", script, "gros-acao", *argv], env=env,
                              capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30)
    gros.write_text("#!/bin/sh\necho 'gros: ROS 2 lyrical não está instalado' >&2\nexit 1\n")
    gros.chmod(0o755)
    for script in (ACAO_MOD.SCRIPT_ROS, ACAO_MOD.SCRIPT_TERMINAL):
        r = rodar(script, "sh", "-c", "echo NAO-DEVIA-RODAR")
        assert r.returncode == 127 and "ROS 2 não está instalado" in r.stderr and "NAO-DEVIA" not in r.stdout, r
    gros.write_text("#!/bin/sh\necho 'export GROS_TESTE_ROS=carregado'\n")
    r = rodar(ACAO_MOD.SCRIPT_ROS, "sh", "-c", 'echo "$GROS_TESTE_ROS"')
    assert r.returncode == 0 and r.stdout.strip() == "carregado", r


def test_mapa_acha_o_yaml_certo(tmp_path):
    a = carregar("acao_mime", ACAO)
    pgm = tmp_path / "sala.pgm"
    pgm.write_bytes(F.pgm_mapa())
    outro = tmp_path / "parametros.yaml"
    outro.write_text("/**:\n  ros__parameters:\n    x: 1\n")
    provisorio = Path(a.yaml_do_mapa(str(pgm)))           # sem YAML: um provisório com o caminho entre aspas
    texto = provisorio.read_text(encoding="utf-8")
    provisorio.unlink()
    assert provisorio.name.startswith("gros-mapa-") and json.dumps(str(pgm.resolve()), ensure_ascii=False) in texto
    certo = tmp_path / "mapa_da_sala.yaml"
    certo.write_text("image: sala.pgm\nresolution: 0.05\norigin: [0, 0, 0]\n")
    assert a.yaml_do_mapa(str(pgm)) == str(certo)
    mesmo = tmp_path / "sala.yaml"
    mesmo.write_text("image: './sala.pgm'  # comentário\nresolution: 0.1\n")
    assert a.yaml_do_mapa(str(pgm)) == str(mesmo)
    with pytest.raises(SystemExit) as e:
        a.yaml_do_mapa(str(outro))
    assert e.value.code == 2


def test_mundo_sem_fisica_tira_so_o_plugin_de_fisica(tmp_path, monkeypatch):
    a = carregar("acao_mime2", ACAO)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    sem_plugins = tmp_path / "simples.sdf"
    sem_plugins.write_text(corpus.MUNDO)
    assert a.mundo_sem_fisica(str(sem_plugins)) == str(sem_plugins)
    com = tmp_path / "com.sdf"
    com.write_text(corpus.MUNDO.replace('<world name="corpus">', '<world name="corpus">'
                   '<plugin filename="gz-sim-physics-system" name="gz::sim::systems::Physics"/>'
                   '<plugin filename="gz-sim-sensors-system" name="gz::sim::systems::Sensors"/>'))
    copia = a.mundo_sem_fisica(str(com))
    assert copia != str(com) and "Physics" in com.read_text()
    texto = Path(copia).read_text()
    assert "Physics" not in texto and "Sensors" in texto


def test_launch_e_configs_do_gros_mime():
    for p in (GROS_MIME / "usr/share/gros/mime").glob("*.launch.py"):
        texto = p.read_text(encoding="utf-8")
        compile(texto, str(p), "exec")
        assert 'os.environ.get("GROS_ARQUIVO"' in texto and "Command(" not in texto and "shell=True" not in texto
    for p in (GROS_MIME / "usr/share/gros/mime").glob("*.rviz"):
        assert "Fixed Frame:" in p.read_text(encoding="utf-8")
    raiz = ET.parse(GROS_MIME / "usr/share/gros/mime/sem-fisica.config").getroot()
    nomes = [p.get("name") for p in raiz.iter("plugin")]
    assert nomes and not any("Physics" in n for n in nomes)


# ---------------------------------------------------------------- modo sistema (com xdg-mime de mentira)

@pytest.mark.skipif(os.name == "nt", reason="precisa de um xdg-mime executável no PATH")
def test_modo_sistema_com_xdg_mime_falso(tmp_path):
    so = ["imagem/foto.jpg", "imagem/figura.png", "ros/gravacao.mcap", "ros/gravacao.bag"]
    c = tmp_path / "corpus"
    corpus.gerar(c, so)
    mapa = {str(c / a.arquivo): a.mime for a in corpus.AMOSTRAS if a.arquivo in so}
    errado = str(c / "imagem/figura.png")
    mapa[errado] = "image/jpeg"                                    # um tipo errado de propósito
    (tmp_path / "mapa.json").write_text(json.dumps(mapa))
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    falso = bin_ / "xdg-mime"
    falso.write_text("#!/usr/bin/env python3\nimport json, os, sys\n"
                     "m = json.load(open(os.environ['MAPA_FALSO']))\n"
                     "if sys.argv[1:3] == ['query', 'filetype']: print(m.get(sys.argv[3], 'application/octet-stream'))\n"
                     "elif sys.argv[1:3] == ['query', 'default']: print('falso.desktop' if sys.argv[3] == 'image/jpeg' else '')\n"
                     "else: print('xdg-mime 1.2.1 (falso)')\n")
    falso.chmod(0o755)
    apps = tmp_path / "dados" / "applications"
    apps.mkdir(parents=True)
    (apps / "falso.desktop").write_text("[Desktop Entry]\nType=Application\nName=Falso\nExec=sleep 30 %f\n")
    env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", MAPA_FALSO=str(tmp_path / "mapa.json"),
               XDG_DATA_HOME=str(tmp_path / "dados"), XDG_DATA_DIRS=str(tmp_path / "vazio"))
    base = [sys.executable, str(RAIZ / "tools/checar-mime.py"), "sistema", "--corpus", str(c), "--so", *so, "--relatorio"]
    r = subprocess.run(base + [str(tmp_path / "r.md"), "--exigir", "deteccao"], capture_output=True, text=True, env=env)
    assert r.returncode == 1 and "FALHOU" in r.stdout                       # o PNG "detectado" como JPEG
    rel = (tmp_path / "r.md").read_text(encoding="utf-8")
    assert "esperado image/png" in rel and "lacuna conhecida" in rel
    linha_jpg = [l for l in rel.splitlines() if "`imagem/foto.jpg`" in l][0]
    assert "`falso.desktop`" in linha_jpg and "| sim | sim | sim |" in linha_jpg
    mapa[errado] = "image/png"
    (tmp_path / "mapa.json").write_text(json.dumps(mapa))
    r = subprocess.run(base + [str(tmp_path / "r2.md"), "--exigir", "deteccao"], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stdout
    r = subprocess.run(base + [str(tmp_path / "r3.md"), "--exigir", "tudo"], capture_output=True, text=True, env=env)
    assert r.returncode == 1                                               # só o JPEG tem aplicativo
    # arquivo que não está no corpus (fixo que não veio): aviso e fica de fora, sem traceback
    r = subprocess.run([sys.executable, str(RAIZ / "tools/checar-mime.py"), "sistema", "--corpus", str(c), "--so",
                        "imagem/foto.jpg", "imagem/foto.avif", "--relatorio", str(tmp_path / "sub" / "r4.md")],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 0 and "foto.avif não está no corpus" in r.stderr and "Traceback" not in r.stderr, r.stderr
    assert "1 arquivo(s) ausente(s): imagem/foto.avif" in (tmp_path / "sub" / "r4.md").read_text(encoding="utf-8")
    # nome errado no --so não pode dar "0/0 ok"
    r = subprocess.run([sys.executable, str(RAIZ / "tools/checar-mime.py"), "sistema", "--so", "imagem/nao-existe.jpg"],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 2 and "não existe no corpus: imagem/nao-existe.jpg" in r.stderr


def test_exec_do_desktop_vira_argv_sem_shell():
    assert CM.argv_do_exec({"Exec": "okular %U"}, "/a b/x.pdf") == ["okular", "/a b/x.pdf"]
    assert CM.argv_do_exec({"Exec": "flatpak run --command=thunderbird org.mozilla.thunderbird @@u %u @@"}, "/m.eml") == \
        ["flatpak", "run", "--command=thunderbird", "org.mozilla.thunderbird", "/m.eml"]
    assert CM.argv_do_exec({"Exec": '"/opt/meu app/bin" --abrir %f %i', "Icon": "ic"}, "/x;rm -rf ~") == \
        ["/opt/meu app/bin", "--abrir", "/x;rm -rf ~", "--icon", "ic"]
    assert CM.argv_do_exec({"Exec": "gwenview"}, "/x.png") == ["gwenview", "/x.png"]


@pytest.mark.skipif(os.name == "nt", reason="precisa de bash")
def test_montar_do_gros_mime_recusa_sem_os_fixos(tmp_path):
    r = tmp_path / "repo"
    for f in ("mime/corpus.py", "mime/formatos.py", "mime/abrir.py", "mime/tipos-resolute.tsv", "mime/aplicativos.ini",
              "mime/abertura.ini", "packages/metapacotes.ini", "tools/checar-mime.py"):
        (r / f).parent.mkdir(parents=True, exist_ok=True)
        (r / f).write_text("x\n")
    d = tmp_path / "pacote"
    montar = RAIZ / "packages/gros-mime/montar"
    p = subprocess.run(["bash", str(montar), str(d), str(r)], capture_output=True, text=True)
    assert p.returncode == 1 and "falta mime/fixos" in p.stderr
    (r / "mime/fixos/imagem").mkdir(parents=True)
    (r / "mime/fixos/LEIA-ME.md").write_text("x\n")
    (r / "mime/fixos/imagem/foto.avif").write_bytes(b"\0avif")
    p = subprocess.run(["bash", str(montar), str(d), str(r)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert (d / "usr/share/gros/mime/fixos/imagem/foto.avif").read_bytes() == b"\0avif"


@pytest.mark.skipif(os.name == "nt", reason="precisa de executável POSIX")
def test_gros_files_check_chama_o_checar_mime(tmp_path):
    lib = tmp_path / "lib"
    (lib / "mime").mkdir(parents=True)
    falso = lib / "mime" / "checar-mime"
    falso.write_text("#!/bin/sh\nprintf '%s\n' \"$@\" > \"$(dirname \"$0\")/args\"\n")
    falso.chmod(0o755)
    env = dict(os.environ, GROS_LIB=str(lib), GROS_ETC=str(tmp_path))
    gros = [sys.executable, str(RAIZ / "tools/gros/gros"), "files", "check"]
    assert subprocess.run(gros + ["--abrir", "8", "--relatorio", "/tmp/r.md"], env=env).returncode == 0
    assert (lib / "mime" / "args").read_text().split() == ["sistema", "--abrir", "8", "--relatorio=/tmp/r.md"]
    falso.unlink()
    r = subprocess.run(gros, env=env, capture_output=True, text=True)
    assert r.returncode == 1 and "gros-mime não está instalado" in r.stderr


def test_corpus_chroot_baixa_os_aplicativos_numa_linha_so():
    """A lista de pacotes tem quebra de linha; dentro de um sh -c ela viraria outro comando e metade não baixaria."""
    sh = (RAIZ / "tests/corpus-chroot.sh").read_text(encoding="utf-8")
    assert re.search(r"apt-get download [^\n]*\$DOS_APPS\"", sh)
    trecho = re.search(r'^COM_TIPOS=".*?"$', sh, re.M | re.S).group(0) + '\nCOM_DESKTOP="ark kate"\n' + \
        re.search(r"^DOS_APPS=\"\$\(.*?\)\"", sh, re.M).group(0) + '\nprintf %s "$DOS_APPS"'
    saida = subprocess.run(["bash", "-c", trecho], capture_output=True, text=True, check=True).stdout
    assert "\n" not in saida and {"kleopatra", "qelectrotech", "plasma-desktop", "ark", "kate"} <= set(saida.split())
