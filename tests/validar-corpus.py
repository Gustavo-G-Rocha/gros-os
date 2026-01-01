#!/usr/bin/env python3
"""Confere que cada arquivo do corpus é VÁLIDO, abrindo-o com uma ferramenta de verdade do Ubuntu 26.04.

    tests/validar-corpus.py DIR-DO-CORPUS [--relatorio X.md] [--exigir]

Roda onde as ferramentas estiverem (tests/corpus-chroot.sh instala todas num chroot limpo). Ferramenta
ausente = "não conferido" (não é falha); com --exigir, falta de ferramenta também reprova.
Os arquivos do ROS são conferidos à parte, com o ROS de verdade, por tests/corpus-ros.sh.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "mime"))
import corpus  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gros-validar-"))


def cmd(*args, saida_contem: str | None = None, timeout: int = 120, env: dict | None = None):
    """Validador por comando externo: (ok, detalhe) ou None se a ferramenta não existe."""
    def v(f: Path):
        if not shutil.which(args[0]):
            return None
        argv = [str(f) if a == "{f}" else a.replace("{tmp}", str(TMP)) for a in args]
        try:
            r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, errors="replace",
                               env=dict(os.environ, **(env or {})))
        except subprocess.TimeoutExpired:
            return False, f"{args[0]}: passou de {timeout}s"
        texto = (r.stdout + r.stderr).strip()
        ok = r.returncode == 0 and (saida_contem is None or saida_contem in texto)
        return ok, f"{args[0]}: " + (texto.splitlines()[0][:110] if texto else f"código {r.returncode}")
    v.ferramenta = args[0]
    return v


def py(func, nome: str):
    def v(f: Path):
        try:
            detalhe = func(f)
            return True, f"{nome}: {detalhe or 'ok'}"
        except Exception as e:  # noqa: BLE001
            return False, f"{nome}: {type(e).__name__}: {e}"[:140]
    v.ferramenta = nome
    return v


def mod(nome: str):
    """Validador que precisa de um módulo Python de fora (PyYAML, fontTools...): None se não existir."""
    def dec(func):
        def v(f: Path):
            try:
                __import__(nome)
            except ImportError:
                return None
            return py(func, nome)(f)
        v.ferramenta = nome
        return v
    return dec


def lo_pdf():
    """LibreOffice sem tela converte para PDF: se converte, abre."""
    def v(f: Path):
        if not shutil.which("soffice"):
            return None
        saida = TMP / "lo"
        saida.mkdir(exist_ok=True)
        r = subprocess.run(["soffice", "--headless", "--norestore", f"-env:UserInstallation=file://{TMP}/lo-perfil",
                            "--convert-to", "pdf", "--outdir", str(saida), str(f)], capture_output=True, text=True,
                           timeout=240, errors="replace")
        pdf = saida / (f.stem + ".pdf")
        ok = pdf.exists() and pdf.stat().st_size > 0
        detalhe = f"soffice → PDF de {pdf.stat().st_size} bytes" if ok else "soffice: " + (r.stderr.strip()[:110] or "não converteu")
        if pdf.exists():
            pdf.unlink()
        return ok, detalhe
    v.ferramenta = "soffice"
    return v


# ---------------------------------------------------------------- validadores em Python

def _utf8(f: Path):
    f.read_bytes().decode("utf-8")
    return "UTF-8 válido"


def _json(f: Path):
    json.loads(f.read_text(encoding="utf-8"))
    return "JSON válido"


def _ndjson(f: Path):
    n = sum(1 for l in f.read_text(encoding="utf-8").splitlines() if l.strip() and json.loads(l) is not None)
    return f"{n} linhas JSON"


def _toml(f: Path):
    import tomllib
    tomllib.loads(f.read_text(encoding="utf-8"))
    return "TOML válido"


def _xml(f: Path):
    import xml.etree.ElementTree as ET
    return f"XML válido, raiz <{ET.parse(f).getroot().tag.split('}')[-1]}>"


@mod("yaml")
def _yaml(f: Path):
    import yaml
    yaml.safe_load(f.read_text(encoding="utf-8"))
    return "YAML válido"


def _email(f: Path):
    import email
    m = email.message_from_bytes(f.read_bytes())
    assert m["From"] and m["Subject"], "sem From/Subject"
    return f"assunto: {m['Subject']}"


def _mbox(f: Path):
    import mailbox
    n = len(mailbox.mbox(str(f)))
    assert n >= 1
    return f"{n} mensagens"


def _ics(f: Path):
    t = f.read_text(encoding="utf-8")
    assert t.startswith("BEGIN:VCALENDAR") and "END:VCALENDAR" in t and "BEGIN:VEVENT" in t and "UID:" in t
    return "VCALENDAR com VEVENT"


def _vcf(f: Path):
    t = f.read_text(encoding="utf-8")
    assert t.startswith("BEGIN:VCARD") and "END:VCARD" in t and "FN:" in t and "VERSION:" in t
    return "VCARD"


def _zip(f: Path):
    with zipfile.ZipFile(f) as z:
        ruim = z.testzip()
        assert ruim is None, f"membro corrompido: {ruim}"
        return f"{len(z.namelist())} membros íntegros"


def _midi(f: Path):
    b = f.read_bytes()
    assert b[:4] == b"MThd" and struct.unpack(">I", b[4:8])[0] == 6
    formato, trilhas, divisao = struct.unpack(">HHH", b[8:14])
    pos, vistas = 14, 0
    while pos < len(b):
        assert b[pos:pos + 4] == b"MTrk", "bloco sem MTrk"
        tam = struct.unpack(">I", b[pos + 4:pos + 8])[0]
        assert b[pos + 8 + tam - 3:pos + 8 + tam] == b"\xff\x2f\x00", "trilha sem fim"
        pos += 8 + tam
        vistas += 1
    assert vistas == trilhas
    return f"SMF formato {formato}, {trilhas} trilha(s), {divisao} tiques"


def _torrent(f: Path):
    import hashlib
    b = f.read_bytes()

    def dec(i):
        c = b[i:i + 1]
        if c == b"i":
            j = b.index(b"e", i)
            return int(b[i + 1:j]), j + 1
        if c == b"l":
            i, lst = i + 1, []
            while b[i:i + 1] != b"e":
                v, i = dec(i)
                lst.append(v)
            return lst, i + 1
        if c == b"d":
            i, d = i + 1, {}
            while b[i:i + 1] != b"e":
                k, i = dec(i)
                v, i = dec(i)
                d[k] = v
            return d, i + 1
        j = b.index(b":", i)
        n = int(b[i:j])
        return b[j + 1:j + 1 + n], j + 1 + n
    d, fim = dec(0)
    assert fim == len(b)
    info = d[b"info"]
    assert hashlib.sha1(corpus.LEIA).digest() == info[b"pieces"], "hash da peça não confere"
    return f"bencode ok, peça confere ({info[b'length']} bytes)"


def _las(f: Path):
    b = f.read_bytes()
    assert b[:4] == b"LASF"
    versao = (b[24], b[25])
    tam_cab, inicio, n_vlr, formato, tam_ponto, n = struct.unpack("<HIIBHI", b[94:94 + 17])
    assert tam_cab == 227 and inicio + n * tam_ponto == len(b), "tamanho não bate"
    return f"LAS {versao[0]}.{versao[1]}, formato {formato}, {n} pontos"


def _rosbag1(f: Path):
    b = f.read_bytes()
    assert b.startswith(b"#ROSBAG V2.0\n")
    pos = 13
    tam_cab = struct.unpack("<I", b[pos:pos + 4])[0]
    cab = b[pos + 4:pos + 4 + tam_cab]
    campos, i = {}, 0
    while i < len(cab):
        n = struct.unpack("<I", cab[i:i + 4])[0]
        k, _, v = cab[i + 4:i + 4 + n].partition(b"=")
        campos[k] = v
        i += 4 + n
    tam_dados = struct.unpack("<I", b[pos + 4 + tam_cab:pos + 8 + tam_cab])[0]
    assert campos[b"op"] == b"\x03" and 4 + tam_cab + 4 + tam_dados == 4096
    assert struct.unpack("<Q", campos[b"index_pos"])[0] == len(b)
    return "registro de cabeçalho do bag 2.0 com 4096 bytes"


def _pcd(f: Path):
    linhas = f.read_text(encoding="ascii").splitlines()
    cab = {l.split()[0]: l.split()[1:] for l in linhas if l and not l.startswith("#") and l.split()[0].isupper()}
    n = int(cab["POINTS"][0])
    dados = linhas[[i for i, l in enumerate(linhas) if l.startswith("DATA")][0] + 1:]
    assert cab["DATA"] == ["ascii"] and len(dados) == n == int(cab["WIDTH"][0]) * int(cab["HEIGHT"][0])
    assert all(len(l.split()) == len(cab["FIELDS"]) for l in dados)
    return f"PCD {cab['VERSION'][0]}, {n} pontos"


def _pgm(f: Path):
    b = f.read_bytes()
    partes = [p for p in b.split(b"\n", 4) if not p.startswith(b"#")]
    assert partes[0] == b"P5"
    w, h = map(int, partes[1].split())
    assert int(partes[2]) == 255 and len(b.rsplit(b"\n255\n", 1)[1]) == w * h
    return f"P5 {w}x{h}"


def _ipynb(f: Path):
    d = json.loads(f.read_text(encoding="utf-8"))
    try:
        import nbformat
        nbformat.validate(nbformat.reads(f.read_text(encoding="utf-8"), as_version=4))
        return f"nbformat {d['nbformat']}.{d['nbformat_minor']} validado"
    except ImportError:
        assert d["nbformat"] == 4 and d["cells"]
        return f"JSON nbformat {d['nbformat']}.{d['nbformat_minor']}"


@mod("fontTools")
def _fonte(f: Path):
    from fontTools.ttLib import TTFont
    t = TTFont(str(f))
    for tabela in t.keys():
        t[tabela]           # força a leitura de todas as tabelas
    return f"{t['name'].getDebugName(4)}: {len(t.keys())} tabelas, {t['maxp'].numGlyphs} glifos"


@mod("scipy")
def _mat(f: Path):
    from scipy.io import loadmat
    x = loadmat(str(f))["x"]
    assert x.shape == (1, 3) and float(x.sum()) == 6.0
    return f"x = {x.tolist()}"


@mod("h5py")
def _h5(f: Path):
    import h5py
    with h5py.File(f, "r") as h:
        return f"conjuntos: {list(h.keys())}"


def _gpg(f: Path):
    if not shutil.which("gpg"):
        raise RuntimeError("gpg ausente")
    casa = TMP / "gnupg"
    casa.mkdir(mode=0o700, exist_ok=True)
    base = ["gpg", "--homedir", str(casa), "--batch", "--no-tty"]
    r = subprocess.run(base + ["--import", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr.strip()[:100]
    r = subprocess.run(base + ["--check-sigs", "--with-colons"], capture_output=True, text=True)
    boas = [l for l in r.stdout.splitlines() if l.startswith("sig:!")]
    assert boas, "autoassinatura não confere: " + r.stdout.strip()[:100]
    return "importada; autoassinatura confere (sig:!)"


def _ova(f: Path):
    import tarfile
    with tarfile.open(f) as t:
        nomes = t.getnames()
        assert nomes[0].endswith(".ovf"), "o .ovf tem de vir primeiro"
        disco = TMP / "ova.vmdk"
        disco.write_bytes(t.extractfile([n for n in nomes if n.endswith(".vmdk")][0]).read())
    if shutil.which("qemu-img"):
        r = subprocess.run(["qemu-img", "check", str(disco)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr.strip()[:100]
    return f"tar com {nomes}; disco confere no qemu-img"


def _deb(f: Path):
    r1 = subprocess.run(["dpkg-deb", "--info", str(f)], capture_output=True, text=True)
    r2 = subprocess.run(["dpkg-deb", "--contents", str(f)], capture_output=True, text=True)
    assert r1.returncode == 0 and r2.returncode == 0, (r1.stderr + r2.stderr)[:100]
    assert "Package: gros-corpus-exemplo" in r1.stdout
    return f"dpkg-deb lê o controle e {len(r2.stdout.splitlines())} entradas"


@mod("pyarrow")
def _arrow(f: Path):
    import pyarrow.feather
    import pyarrow.parquet
    t = {".parquet": pyarrow.parquet.read_table, ".feather": pyarrow.feather.read_table}[f.suffix](str(f))
    assert t.to_pydict() == {"tempo": [0.0, 0.5, 1.0], "valor": [1.5, 2.5, 3.5]}
    return f"{t.num_rows} linhas, colunas {t.column_names}"


def _laz(f: Path):
    b = f.read_bytes()
    assert b[:4] == b"LASF" and b[104] & 0x80 and b"laszip encoded" in b, "não é LAZ"
    return "cabeçalho LAS com os pontos comprimidos"


def _blend(f: Path):
    b = f.read_bytes()
    if b[:4] == b"\x28\xb5\x2f\xfd":
        b = subprocess.run(["zstd", "-dcq", str(f)], capture_output=True, check=True).stdout
    assert b[:7] == b"BLENDER" and b"ENDB" in b[-64:], "sem começo ou fim de arquivo do Blender"
    return b[:17].decode("ascii", "replace")


def _usdz(f: Path):
    with zipfile.ZipFile(f) as z:
        info = z.infolist()[0]
        dados = info.header_offset + 30 + int.from_bytes(f.read_bytes()[info.header_offset + 26:info.header_offset + 28], "little") \
            + int.from_bytes(f.read_bytes()[info.header_offset + 28:info.header_offset + 30], "little")
        assert info.compress_type == 0 and dados % 64 == 0, "os dados têm de estar crus e alinhados em 64"
        return info.filename


def magica(inicio: bytes, detalhe: str):
    """Só a assinatura: nenhuma ferramenta sem tela do 26.04 lê o formato. Quem prova a leitura é o --abrir."""
    def f(p: Path):
        assert p.read_bytes().startswith(inicio), "assinatura errada"
        return detalhe + " (assinatura)"
    return py(f, "assinatura")


OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
CRUA = cmd("raw-identify", "{f}", saida_contem="is a")


def _e57(f: Path):
    """Só a estrutura (páginas com CRC-32C e o XML): o 26.04 não tem leitor de E57 fora do CloudCompare do Flathub."""
    import xml.etree.ElementTree as ET
    b = f.read_bytes()
    assert b[:8] == b"ASTM-E57" and struct.unpack("<Q", b[16:24])[0] == len(b)
    assert all(struct.unpack(">I", b[i + 1020:i + 1024])[0] == corpus.F._crc32c(b[i:i + 1020]) for i in range(0, len(b), 1024))
    inicio, tam = struct.unpack("<QQ", b[24:40])
    logico = b"".join(b[i:i + 1020] for i in range(0, len(b), 1024))
    p = inicio // 1024 * 1020 + inicio % 1024
    raiz = ET.fromstring(logico[p:p + tam])
    return f"páginas e XML conferem, raiz <{raiz.tag.split('}')[-1]}>"


def _lml(f: Path):
    import gzip
    import xml.etree.ElementTree as ET
    assert ET.fromstring(gzip.decompress(f.read_bytes())).tag == "project"
    return "projeto XML comprimido"


def r_le(expressao: str):
    return cmd("Rscript", "-e", f"f <- commandArgs(TRUE)[1]; d <- {expressao}; stopifnot(nrow(d) == 3, sum(d[[2]]) == 7.5); cat('3 linhas')",
               "{f}", saida_contem="3 linhas")


# ---------------------------------------------------------------- mapa extensão -> validadores

IDENT = cmd("magick", "identify", "{f}")
FF = cmd("ffmpeg", "-v", "error", "-nostdin", "-i", "{f}", "-f", "null", "-", timeout=60)
LEGENDA = cmd("ffmpeg", "-v", "error", "-nostdin", "-i", "{f}", "-f", "srt", "-", saida_contem="GROS")      # vira SRT, com o texto
OGR = cmd("ogrinfo", "-ro", "-so", "-al", "{f}")
ASSIMP = cmd("assimp", "info", "{f}", saida_contem="Meshes")
VALIDADORES: dict[str, list] = {
    ".pdf": [cmd("qpdf", "--check", "{f}"), cmd("pdfinfo", "{f}", saida_contem="Pages:")],
    ".ai": [cmd("qpdf", "--check", "{f}"), cmd("pdfinfo", "{f}", saida_contem="Pages:")],
    ".odt": [py(_zip, "zipfile"), lo_pdf()], ".ods": [py(_zip, "zipfile"), lo_pdf()],
    ".odp": [py(_zip, "zipfile"), lo_pdf()], ".odg": [py(_zip, "zipfile"), lo_pdf()],
    ".docx": [py(_zip, "zipfile"), lo_pdf()], ".xlsx": [py(_zip, "zipfile"), lo_pdf()],
    ".pptx": [py(_zip, "zipfile"), lo_pdf()], ".rtf": [lo_pdf()], ".csv": [py(_utf8, "utf-8"), lo_pdf()],
    ".tsv": [py(_utf8, "utf-8")], ".epub": [py(_zip, "zipfile"), cmd("ebook-meta", "{f}")],
    ".fb2": [py(_xml, "xml")], ".djvu": [cmd("djvused", "-e", "n", "{f}"), cmd("ddjvu", "-format=pgm", "{f}", "{tmp}/djvu.pgm")],
    ".xps": [py(_zip, "zipfile"), cmd("xpstopdf", "{f}", "{tmp}/xps.pdf")], ".cbz": [py(_zip, "zipfile")],
    ".drawio": [py(_xml, "xml")],
    ".md": [py(_utf8, "utf-8")], ".tex": [py(_utf8, "utf-8")], ".bib": [py(_utf8, "utf-8")],
    ".txt": [py(_utf8, "utf-8")], ".log": [py(_utf8, "utf-8")], ".ini": [py(_utf8, "utf-8")],
    ".json": [py(_json, "json")], ".xml": [py(_xml, "xml")], ".yaml": [_yaml], ".toml": [py(_toml, "tomllib")],
    ".eml": [py(_email, "email")], ".mbox": [py(_mbox, "mailbox")], ".ics": [py(_ics, "ics")], ".vcf": [py(_vcf, "vcard")],
    ".ttf": [_fonte, cmd("fc-scan", "--format", "%{family}", "{f}", saida_contem="GROS")],
    ".woff": [_fonte, cmd("fc-scan", "--format", "%{family}", "{f}", saida_contem="GROS")],
    ".crt": [cmd("openssl", "x509", "-in", "{f}", "-noout", "-subject"),
             cmd("openssl", "verify", "-check_ss_sig", "-CAfile", "{f}", "{f}", saida_contem="OK")],
    ".pem": [cmd("openssl", "pkey", "-pubin", "-in", "{f}", "-noout")],
    ".gpg": [py(_gpg, "gpg")],
    ".jpg": [IDENT], ".png": [IDENT], ".gif": [IDENT], ".bmp": [IDENT], ".tiff": [IDENT], ".tif": [IDENT, cmd("gdalinfo", "{f}")],
    ".webp": [IDENT, cmd("dwebp", "{f}", "-o", "{tmp}/webp.png")], ".avif": [IDENT], ".heic": [IDENT],
    ".jxl": [cmd("djxl", "{f}", "{tmp}/jxl.png")],
    ".ico": [IDENT], ".tga": [IDENT], ".svg": [cmd("rsvg-convert", "-o", "{tmp}/svg.png", "{f}"), py(_xml, "xml")], ".psd": [IDENT], ".ora": [py(_zip, "zipfile")],
    ".eps": [IDENT], ".wmf": [lo_pdf()], ".emf": [lo_pdf()], ".dng": [cmd("raw-identify", "{f}", saida_contem="is a")], ".exr": [IDENT], ".hdr": [IDENT], ".dds": [IDENT],
    ".pgm": [py(_pgm, "pgm"), IDENT],
    ".wav": [FF], ".aiff": [FF], ".mp3": [FF], ".flac": [FF, cmd("flac", "-t", "{f}")], ".opus": [FF, cmd("opusinfo", "{f}")],
    ".ogg": [FF], ".m4a": [FF], ".wma": [FF], ".mid": [py(_midi, "smf")],
    ".avi": [FF], ".mkv": [FF, cmd("mkvinfo", "{f}")], ".mp4": [FF], ".webm": [FF], ".mov": [FF], ".ogv": [FF], ".mpg": [FF],
    ".wmv": [FF], ".srt": [LEGENDA], ".vtt": [LEGENDA], ".ass": [LEGENDA], ".m3u": [py(_utf8, "utf-8")],
    ".zip": [cmd("unzip", "-tq", "{f}")], ".tar": [cmd("tar", "-tf", "{f}")], ".gz": [cmd("gzip", "-t", "{f}")],
    ".bz2": [cmd("bzip2", "-t", "{f}")], ".xz": [cmd("xz", "-t", "{f}")], ".zst": [cmd("zstd", "-tq", "{f}")],
    ".lz4": [cmd("lz4", "-t", "{f}")], ".7z": [cmd("7z", "t", "{f}", saida_contem="Everything is Ok")],
    ".cab": [cmd("cabextract", "-t", "{f}", saida_contem="All done, no errors")],
    ".iso": [cmd("xorriso", "-indev", "{f}", "-find", "/", "-type", "f", saida_contem="LEIAME.TXT"),
             cmd("7z", "t", "{f}", saida_contem="Everything is Ok")],
    ".img": [cmd("fsck.fat", "-n", "{f}"), cmd("mdir", "-i", "{f}", "::", env={"MTOOLS_SKIP_CHECK": "1"})],
    ".deb": [py(_deb, "dpkg-deb")],
    ".exe": [cmd("objdump", "-f", "{f}", saida_contem="pei-x86-64"), cmd("file", "{f}", saida_contem="PE32+")],
    ".jar": [cmd("java", "-jar", "{f}")],
    ".qcow2": [cmd("qemu-img", "check", "{f}")], ".vdi": [cmd("qemu-img", "check", "{f}")],
    ".vmdk": [cmd("qemu-img", "check", "{f}")], ".vhd": [cmd("qemu-img", "info", "-f", "vpc", "{f}")],
    ".ova": [py(_ova, "tar+qemu-img")], ".torrent": [py(_torrent, "bencode")],
    ".dxf": [lo_pdf()], ".step": [py(_utf8, "utf-8")], ".igs": [py(_utf8, "utf-8")], ".ifc": [py(_utf8, "utf-8")],
    ".stl": [ASSIMP], ".obj": [ASSIMP], ".3mf": [ASSIMP], ".ply": [ASSIMP], ".off": [ASSIMP], ".gltf": [ASSIMP, py(_json, "json")],
    ".glb": [ASSIMP], ".dae": [ASSIMP], ".scad": [py(_utf8, "utf-8")], ".gcode": [py(_utf8, "utf-8")],
    ".FCStd": [py(_zip, "zipfile")],
    ".kicad_sch": [cmd("kicad-cli", "sch", "export", "netlist", "-o", "{tmp}/kicad.net", "{f}")],
    ".kicad_pcb": [cmd("kicad-cli", "pcb", "export", "svg", "--layers", "Edge.Cuts", "-o", "{tmp}/kicad.svg", "{f}")],
    ".kicad_pro": [py(_json, "json")],
    ".gbr": [cmd("gerbv", "-x", "png", "-o", "{tmp}/gerber.png", "{f}")],
    ".drl": [cmd("gerbv", "-x", "png", "-o", "{tmp}/furos.png", "{f}")],
    ".cir": [cmd("ngspice", "-b", "{f}")], ".vcd": [cmd("vcd2fst", "{f}", "{tmp}/ondas.fst")],
    ".v": [cmd("iverilog", "-o", "{tmp}/contador.vvp", "{f}")], ".vhdl": [cmd("ghdl", "-s", "{f}")],
    ".sr": [cmd("sigrok-cli", "-i", "{f}", "--show")],
    ".hex": [cmd("objcopy", "-I", "ihex", "-O", "binary", "{f}", "{tmp}/firmware.bin")],
    ".ino": [py(_utf8, "utf-8")], ".fzz": [py(_zip, "zipfile")], ".dig": [py(_xml, "xml")],
    ".geojson": [OGR], ".kml": [OGR], ".kmz": [OGR], ".gpx": [OGR], ".gml": [OGR], ".shp": [OGR],
    ".shx": [OGR], ".dbf": [OGR], ".prj": [cmd("gdalsrsinfo", "{f}")], ".gpkg": [OGR], ".las": [py(_las, "las")],
    ".sqlite": [cmd("sqlite3", "{f}", "pragma integrity_check;", saida_contem="ok")],
    ".nc": [cmd("ncdump", "-h", "{f}"), cmd("gdalinfo", "{f}")], ".mat": [_mat], ".h5": [_h5, cmd("h5dump", "-H", "{f}")],
    ".ipynb": [py(_ipynb, "nbformat")], ".R": [py(_utf8, "utf-8")], ".ndjson": [py(_ndjson, "ndjson")],
    ".bag": [py(_rosbag1, "rosbag 2.0")], ".pcd": [py(_pcd, "pcd")],
    ".doc": [lo_pdf()], ".xls": [lo_pdf()], ".ppt": [lo_pdf()], ".vsdx": [py(_zip, "zipfile"), lo_pdf()], ".otf": [_fonte],
    ".p12": [cmd("openssl", "pkcs12", "-in", "{f}", "-passin", "pass:gros", "-nokeys", saida_contem="BEGIN CERTIFICATE")],
    ".asc": [py(_gpg, "gpg")], ".msg": [cmd("msgconvert", "--outfile", "{tmp}/m.eml", "{f}"), cmd("grep", "-q", "Subject: GROS", "{tmp}/m.eml")],
    ".cbr": [cmd("lsar", "-t", "{f}")], ".rar": [cmd("lsar", "-t", "{f}")], ".lzh": [cmd("lsar", "-t", "{f}")],
    ".arj": [cmd("7z", "t", "{f}", saida_contem="Everything is Ok")], ".dmg": [cmd("7z", "t", "{f}", saida_contem="Everything is Ok")],
    ".xcf": [IDENT], ".kra": [py(_zip, "zipfile")], ".aac": [FF], ".flv": [FF], ".ts": [FF], ".3gp": [FF], ".m4v": [FF],
    ".AppImage": [cmd("sh", "-c", 'cp "$1" "$2" && chmod +x "$2" && "$2"', "sh", "{f}", "{tmp}/appimage")],
    ".elf": [cmd("objdump", "-f", "{f}", saida_contem="elf64-x86-64")], ".vhdx": [cmd("qemu-img", "check", "-f", "vhdx", "{f}")],
    ".rpm": [cmd("rpm", "-qpl", "{f}", saida_contem="gros-corpus/leia-me")], ".msi": [cmd("msiinfo", "suminfo", "{f}")],
    ".amf": [ASSIMP], ".fbx": [ASSIMP], ".sldprt": [cmd("file", "{f}", saida_contem="Composite Document")],
    ".sch": [py(_xml, "xml")], ".brd": [py(_xml, "xml")], ".sim1": [py(_xml, "xml")], ".circ": [py(_xml, "xml")],
    ".gtl": [cmd("gerbv", "-x", "png", "-o", "{tmp}/gtl.png", "{f}")], ".xln": [cmd("gerbv", "-x", "png", "-o", "{tmp}/xln.png", "{f}")],
    ".sp": [cmd("ngspice", "-b", "{f}")], ".sv": [cmd("iverilog", "-g2012", "-o", "{tmp}/sv.vvp", "{f}")],
    ".fst": [cmd("fst2vcd", "{f}", saida_contem="enddefinitions")], ".ghw": [cmd("ghwdump", "-l", "{f}")],
    ".uf2": [cmd("file", "{f}", saida_contem="UF2")], ".eep": [cmd("objcopy", "-I", "ihex", "-O", "binary", "{f}", "{tmp}/eep.bin")],
    ".e57": [py(_e57, "e57")], ".mbtiles": [cmd("gdalinfo", "{f}")], ".hgt": [cmd("gdalinfo", "{f}")], ".dem": [cmd("gdalinfo", "{f}")],
    ".db": [cmd("sqlite3", "{f}", "pragma integrity_check;", saida_contem="ok")],
    ".parquet": [_arrow], ".feather": [_arrow], ".lml": [py(_lml, "gzip+xml")],
    ".vsd": [lo_pdf()], ".pub": [lo_pdf()], ".cdr": [lo_pdf()], ".mpp": [magica(OLE, "OLE2")], ".SchDoc": [magica(OLE, "OLE2")],
    ".PcbDoc": [magica(OLE, "OLE2")], ".opj": [magica(b"CPYA", "Origin")],
    ".pst": [cmd("readpst", "-q", "-e", "-o", "{tmp}", "{f}")], ".mobi": [cmd("file", "{f}", saida_contem="Mobipocket")],
    ".azw3": [cmd("file", "{f}", saida_contem="Mobipocket")], ".chm": [cmd("extract_chmLib", "{f}", "{tmp}/chm"), cmd("test", "-s", "{tmp}/chm/indice.html")],
    ".apk": [cmd("aapt", "dump", "badging", "{f}", saida_contem="org.gros.corpus")], ".blend": [py(_blend, "blender")],
    ".dwg": [cmd("file", "{f}", saida_contem="AutoCAD")], ".laz": [py(_laz, "laz")], ".usdz": [py(_usdz, "usdz")],
    ".usdc": [magica(b"PXR-USDC", "USD binário")], ".orc": [magica(b"ORC", "ORC")], ".sas7bdat": [r_le("haven::read_sas(f)")],
    ".cr2": [CRUA], ".cr3": [CRUA], ".nef": [CRUA], ".arw": [CRUA], ".raf": [CRUA], ".ape": [FF],
    ".RData": [r_le("get(load(f))")], ".rds": [r_le("readRDS(f)")], ".sav": [r_le("haven::read_sav(f)")], ".por": [cmd("pspp-convert", "{f}", "{tmp}/por.csv"), cmd("grep", "-q", "3.5", "{tmp}/por.csv")],
    ".dta": [r_le("haven::read_dta(f)")], ".xpt": [r_le("haven::read_xpt(f)")],
}
VALIDADORES.update({e: [py(_utf8, "utf-8")] for e in (".typ", ".m3u8", ".brep", ".usda", ".Rmd", ".qmd", ".c", ".h", ".cpp", ".html", ".css",
                                                      ".js", ".py", ".sh", ".java", ".rs", ".m")})
# a mesma extensão, dois formatos
POR_NOME = {"eletronica/filtro.asc": [py(_utf8, "utf-8")], "eletronica/porta.vhd": VALIDADORES[".vhdl"]}
# arquivos que só o ROS confere de verdade (tests/corpus-ros.sh); aqui, o que dá sem ROS
SO_ROS = {".db3", ".mcap", ".urdf", ".xacro", ".sdf", ".world", ".rviz", ".launch.py", ".launch.xml", ".launch.yaml"}


def extensao(nome: str) -> str:
    for composta in (".launch.py", ".launch.xml", ".launch.yaml", ".urdf.xacro", ".tar.gz"):
        if nome.endswith(composta):
            return {".urdf.xacro": ".xacro", ".tar.gz": ".gz"}.get(composta, composta)
    return os.path.splitext(nome)[1]


def _mcap(f: Path):
    b = f.read_bytes()
    assert b[:8] == b"\x89MCAP0\r\n" and b[-8:] == b"\x89MCAP0\r\n", "sem a mágica no começo e no fim"
    return "mágica no começo e no fim"


def _py(f: Path):
    compile(f.read_text(encoding="utf-8"), str(f), "exec")
    return "Python compila"


def validadores_de(arquivo: str) -> list:
    if arquivo in POR_NOME:
        return POR_NOME[arquivo]
    ext = extensao(arquivo)
    if ext in SO_ROS:
        return {".urdf": [py(_xml, "xml")], ".xacro": [py(_xml, "xml")], ".sdf": [py(_xml, "xml")],
                ".world": [py(_xml, "xml")], ".rviz": [_yaml], ".launch.xml": [py(_xml, "xml")],
                ".launch.yaml": [_yaml], ".launch.py": [py(_py, "python")],
                ".db3": [cmd("sqlite3", "{f}", "select count(*) from messages;", saida_contem="2")],
                ".mcap": [py(_mcap, "mcap")]}[ext]
    return VALIDADORES.get(ext, [])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("corpus", type=Path)
    ap.add_argument("--relatorio")
    ap.add_argument("--exigir", action="store_true", help="ferramenta ausente também reprova")
    a = ap.parse_args()
    linhas, falhas, sem = [], 0, 0
    for am in corpus.AMOSTRAS:
        f = a.corpus / am.arquivo
        if not f.is_file() and am.arquivo in corpus.DE_FORA:
            linhas.append(f"| `{am.arquivo}` | 0 | não baixado | fica fora do pacote: corpus.py baixar |")
            continue
        if not f.is_file():
            linhas.append(f"| `{am.arquivo}` | 0 | **AUSENTE** | não foi gerado (falta em mime/fixos?) |")
            falhas += 1
            continue
        if am.arquivo.endswith(".sql"):
            vs = [cmd("sqlite3", ":memory:", f".read {f}")]
        else:
            vs = validadores_de(am.arquivo)
        resultados = []
        for v in vs:
            r = v(f)
            resultados.append((getattr(v, "ferramenta", "?"), r))
        conferidos = [r for _, r in resultados if r is not None]
        if not vs or not conferidos:
            estado = "não conferido"
            sem += 1
        elif all(ok for ok, _ in conferidos):
            estado = "válido"
        else:
            estado = "**INVÁLIDO**"
            falhas += 1
        detalhes = "; ".join(d for _, r in resultados if r for _, d in [r]) or ", ".join(
            f"sem {ferr}" for ferr, r in resultados if r is None) or "sem validador"
        linhas.append(f"| `{am.arquivo}` | {f.stat().st_size} | {estado} | {detalhes.replace('|', '/')} |")
    texto = "\n".join([
        "# Corpus de arquivos — validade de cada arquivo", "",
        f"Gerado por `tests/validar-corpus.py` em `{platform.node()}`. Cada arquivo é aberto por uma ferramenta "
        "de verdade do Ubuntu 26.04 (decodificar áudio/vídeo, converter documento, conferir assinatura...).", "",
        f"**{len(linhas) - falhas - sem} válidos, {falhas} inválidos ou ausentes, {sem} não conferidos** de {len(linhas)}.", "",
        "| Arquivo | Bytes | Estado | Como foi conferido |", "|---|---|---|---|", *linhas, ""])
    if a.relatorio:
        Path(a.relatorio).write_text(texto, encoding="utf-8")
    print(texto)
    shutil.rmtree(TMP, ignore_errors=True)
    return 1 if falhas or (a.exigir and sem) else 0


if __name__ == "__main__":
    sys.exit(main())
