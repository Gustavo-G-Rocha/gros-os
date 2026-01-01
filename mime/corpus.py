#!/usr/bin/env python3
"""Corpus de arquivos de teste do GROS (plano mestre 8.3 e seção 11).

Um arquivo pequeno e VÁLIDO por tipo de arquivo comum. Quase todos são gerados aqui, só com a biblioteca
padrão e sem data/hora (a mesma versão do Python gera os mesmos bytes). Os poucos que precisam de um
codificador de verdade (vídeo H.264, AVIF, HEIC...) são feitos UMA vez na forja com ferramentas do
Ubuntu 26.04 e ficam guardados em mime/fixos/ (ver mime/fixos/LEIA-ME.md).

    python3 mime/corpus.py gerar DIR       # escreve o corpus em DIR
    python3 mime/corpus.py listar          # arquivo · tipo MIME esperado · grupo da 8.3
    python3 mime/corpus.py fixos           # (Linux, com as ferramentas) refaz mime/fixos/
    python3 mime/corpus.py baixar          # traz os exemplos grandes demais para o pacote (foto crua, APE); precisa de internet

"Tipo esperado" = nome canônico no shared-mime-info 2.4 do Ubuntu 26.04, somado aos XMLs de tipo que os
aplicativos da edição Full instalam e ao /usr/share/mime/packages/gros-ros.xml do GROS.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import lzma
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import formatos as F  # noqa: E402

NO_REPO = (AQUI.parent / "packages").is_dir()            # rodando do repositório ou de /usr/lib/gros/mime
FIXOS = AQUI / "fixos" if NO_REPO else Path("/usr/share/gros/mime/fixos")
LIMITE_FIXO = 50 * 1024          # cada arquivo guardado no git: < 50 KB
LIMITE_FIXOS_TOTAL = 2 * 1024 * 1024
# no corpus gerado passam do limite: os dois primeiros porque o formato obriga; o .ppt porque o LibreOffice grava 600 KB
# quase vazios (no git ele fica em .xz)
LIMITES_PROPRIOS = {"compactados/disco.vhdx": 4 << 20, "documentos/projeto.mpp": 180 * 1024, "documentos/caixa.pst": 280 * 1024, "eletronica/altium.PcbDoc": 180 * 1024,
                   "cad/peca.blend": 600 * 1024,
                    "gis/S24W047.hgt": 1201 * 1201 * 2, "documentos/exemplo.ppt": 700 * 1024}

GRUPOS = {
    "doc": "Documentos e escritório",
    "img": "Imagem",
    "av": "Áudio e vídeo",
    "comp": "Compactados, instaladores e imagens de disco",
    "cad": "CAD, 3D e fabricação",
    "ele": "Eletrônica e firmware",
    "gis": "GIS e levantamento",
    "dados": "Dados e ciência",
    "ros": "ROS e robótica",
}


@dataclass(frozen=True)
class Amostra:
    arquivo: str                       # nome dentro do corpus (pode ter subpasta)
    mime: str                          # tipo esperado
    grupo: str                         # chave de GRUPOS
    gerar: Callable[[], bytes] | None  # None = arquivo guardado em mime/fixos/
    nota: str = ""                     # o que vale saber (aparece no relatório)
    lacuna: str = ""                   # tipo que a Full ainda não abre com dois cliques (e por quê)
    tambem: tuple[str, ...] = ()       # outro nome certo, conforme os pacotes instalados (mesmo aplicativo padrão)


AMOSTRAS: list[Amostra] = []


def amostra(arquivo: str, mime: str, grupo: str, nota: str = "", lacuna: str = "", tambem: tuple[str, ...] = ()):
    def registrar(f):
        AMOSTRAS.append(Amostra(arquivo, mime, grupo, f, nota, lacuna, tambem))
        return f
    return registrar


def fixo(arquivo: str, mime: str, grupo: str, nota: str = "", lacuna: str = "", tambem: tuple[str, ...] = ()):
    AMOSTRAS.append(Amostra(arquivo, mime, grupo, None, nota, lacuna, tambem))


# Formatos que só um programa fechado grava: o exemplo é de um projeto livre, preso ao commit e ao sha256.
BAIXADOS: dict[str, tuple[str, str, str]] = {}          # arquivo -> (endereço, sha256, licença): cabem em mime/fixos/
DE_FORA: dict[str, tuple[str, str, str]] = {}           # os grandes: não vão no pacote; "corpus.py baixar" traz


def baixado(arquivo: str, mime: str, grupo: str, nota: str, url: str, sha256: str, licenca: str):
    fixo(arquivo, mime, grupo, nota)
    BAIXADOS[arquivo] = (url, sha256, licenca)


def de_fora(arquivo: str, mime: str, grupo: str, nota: str, url: str, sha256: str, licenca: str):
    AMOSTRAS.append(Amostra(arquivo, mime, grupo, lambda: ler_de_fora(arquivo), nota))
    DE_FORA[arquivo] = (url, sha256, licenca)


def texto(arquivo: str, mime: str, grupo: str, conteudo: str, nota: str = "", tambem: tuple[str, ...] = ()):
    AMOSTRAS.append(Amostra(arquivo, mime, grupo, lambda c=conteudo: c.encode("utf-8"), nota, tambem=tambem))


NS_ODF = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
          'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
          'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
          'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
          'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
          'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
          'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" '
          'xmlns:presentation="urn:oasis:names:tc:opendocument:xmlns:presentation:1.0" office:version="1.3"')
XML = '<?xml version="1.0" encoding="UTF-8"?>\n'


def odf(tipo: str, corpo: str, com_pagina: bool = False) -> bytes:
    estilos = ""
    if com_pagina:   # Impress e Draw querem uma página-mestra
        estilos = (XML + f'<office:document-styles {NS_ODF}><office:automatic-styles>'
                   '<style:page-layout style:name="PM1"><style:page-layout-properties fo:page-width="28cm" '
                   'fo:page-height="21cm"/></style:page-layout></office:automatic-styles><office:master-styles>'
                   '<style:master-page style:name="Padrao" style:page-layout-name="PM1"/></office:master-styles>'
                   '</office:document-styles>\n')
    conteudo = XML + f'<office:document-content {NS_ODF}><office:body>{corpo}</office:body></office:document-content>\n'
    entradas = [f'<manifest:file-entry manifest:full-path="/" manifest:version="1.3" manifest:media-type="{tipo}"/>',
                '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>']
    if estilos:
        entradas.append('<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>')
    manifesto = (XML + '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" '
                 'manifest:version="1.3">' + "".join(entradas) + '</manifest:manifest>\n')
    arquivos = [("mimetype", tipo.encode()), ("META-INF/manifest.xml", manifesto.encode()), ("content.xml", conteudo.encode())]
    if estilos:
        arquivos.append(("styles.xml", estilos.encode()))
    return F.zip_det(arquivos, primeiro_sem_compressao=True)


def ooxml(tipos: dict[str, str], partes: dict[str, str]) -> bytes:
    """Pacote OPC (docx/xlsx/pptx): [Content_Types].xml + partes."""
    ct = (XML + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          + "".join(f'<Override PartName="{p}" ContentType="{t}"/>' for p, t in tipos.items()) + '</Types>')
    return F.zip_det([("[Content_Types].xml", ct.encode())] + [(n, c.encode()) for n, c in partes.items()])


def rels(*alvos: tuple[str, str]) -> str:
    return (XML + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(f'<Relationship Id="rId{i}" Type="{t}" Target="{a}"/>' for i, (t, a) in enumerate(alvos, 1))
            + '</Relationships>')


R_DOC = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
OOX = "application/vnd.openxmlformats-officedocument"


# ================================================================ Documentos e escritório

amostra("documentos/exemplo.pdf", "application/pdf", "doc")(lambda: F.pdf())
amostra("documentos/exemplo.ai", "application/illustrator", "img",
        "Illustrator moderno é um PDF por dentro; o Inkscape importa")(lambda: F.pdf("GROS - Illustrator"))


@amostra("documentos/exemplo.odt", "application/vnd.oasis.opendocument.text", "doc")
def _odt():
    return odf("application/vnd.oasis.opendocument.text",
               "<office:text><text:p>GROS — corpus de teste (Writer).</text:p></office:text>")


@amostra("documentos/exemplo.ods", "application/vnd.oasis.opendocument.spreadsheet", "doc")
def _ods():
    return odf("application/vnd.oasis.opendocument.spreadsheet",
               '<office:spreadsheet><table:table table:name="Planilha1"><table:table-row>'
               '<table:table-cell office:value-type="string"><text:p>velocidade</text:p></table:table-cell>'
               '<table:table-cell office:value-type="float" office:value="0.5"><text:p>0,5</text:p></table:table-cell>'
               '</table:table-row></table:table></office:spreadsheet>')


@amostra("documentos/exemplo.odp", "application/vnd.oasis.opendocument.presentation", "doc")
def _odp():
    return odf("application/vnd.oasis.opendocument.presentation",
               '<office:presentation><draw:page draw:name="p1" draw:master-page-name="Padrao">'
               '<draw:frame svg:x="2cm" svg:y="2cm" svg:width="20cm" svg:height="3cm"><draw:text-box>'
               '<text:p>GROS — corpus de teste (Impress)</text:p></draw:text-box></draw:frame>'
               '</draw:page></office:presentation>', com_pagina=True)


@amostra("documentos/exemplo.odg", "application/vnd.oasis.opendocument.graphics", "doc")
def _odg():
    return odf("application/vnd.oasis.opendocument.graphics",
               '<office:drawing><draw:page draw:name="p1" draw:master-page-name="Padrao">'
               '<draw:rect svg:x="2cm" svg:y="2cm" svg:width="6cm" svg:height="4cm"/></draw:page></office:drawing>',
               com_pagina=True)


@amostra("documentos/exemplo.docx", f"{OOX}.wordprocessingml.document", "doc")
def _docx():
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    return ooxml({"/word/document.xml": f"{OOX}.wordprocessingml.document.main+xml"}, {
        "_rels/.rels": rels((f"{R_DOC}/officeDocument", "word/document.xml")),
        "word/document.xml": XML + f'<w:document xmlns:w="{w}"><w:body><w:p><w:r><w:t>GROS — corpus de teste (DOCX)'
                             '</w:t></w:r></w:p></w:body></w:document>'})


@amostra("documentos/exemplo.xlsx", f"{OOX}.spreadsheetml.sheet", "doc")
def _xlsx():
    s = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    return ooxml({"/xl/workbook.xml": f"{OOX}.spreadsheetml.sheet.main+xml",
                  "/xl/worksheets/sheet1.xml": f"{OOX}.spreadsheetml.worksheet+xml"}, {
        "_rels/.rels": rels((f"{R_DOC}/officeDocument", "xl/workbook.xml")),
        "xl/workbook.xml": XML + f'<workbook xmlns="{s}" xmlns:r="{R_DOC}"><sheets>'
                           '<sheet name="Planilha1" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": rels((f"{R_DOC}/worksheet", "worksheets/sheet1.xml")),
        "xl/worksheets/sheet1.xml": XML + f'<worksheet xmlns="{s}"><sheetData><row r="1"><c r="A1"><v>42</v></c>'
                                    '</row></sheetData></worksheet>'})


@amostra("documentos/exemplo.pptx", f"{OOX}.presentationml.presentation", "doc")
def _pptx():
    p = "http://schemas.openxmlformats.org/presentationml/2006/main"
    a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    ns = f'xmlns:a="{a}" xmlns:r="{R_DOC}" xmlns:p="{p}"'
    arvore = ('<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
              '<p:grpSpPr/>{}</p:spTree></p:cSld>')
    caixa = ('<p:sp><p:nvSpPr><p:cNvPr id="2" name="Texto"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr><p:spPr>'
             '<a:xfrm><a:off x="914400" y="914400"/><a:ext cx="6000000" cy="900000"/></a:xfrm>'
             '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr><p:txBody><a:bodyPr/><a:lstStyle/>'
             '<a:p><a:r><a:rPr lang="pt-BR"/><a:t>GROS — corpus de teste (PPTX)</a:t></a:r></a:p></p:txBody></p:sp>')
    cor = lambda n, v: f'<a:{n}><a:srgbClr val="{v}"/></a:{n}>'  # noqa: E731
    tema = (XML + f'<a:theme xmlns:a="{a}" name="GROS"><a:themeElements><a:clrScheme name="GROS">'
            + cor("dk1", "000000") + cor("lt1", "FFFFFF") + cor("dk2", "1F2023") + cor("lt2", "EEEEEE")
            + "".join(cor(f"accent{i}", "2878DC") for i in range(1, 7)) + cor("hlink", "0000FF") + cor("folHlink", "800080")
            + '</a:clrScheme><a:fontScheme name="GROS"><a:majorFont><a:latin typeface="Arial"/><a:ea typeface=""/>'
            '<a:cs typeface=""/></a:majorFont><a:minorFont><a:latin typeface="Arial"/><a:ea typeface=""/>'
            '<a:cs typeface=""/></a:minorFont></a:fontScheme><a:fmtScheme name="GROS"><a:fillStyleLst>'
            + '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>' * 3 + '</a:fillStyleLst><a:lnStyleLst>'
            + '<a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>' * 3
            + '</a:lnStyleLst><a:effectStyleLst>' + '<a:effectStyle><a:effectLst/></a:effectStyle>' * 3
            + '</a:effectStyleLst><a:bgFillStyleLst>' + '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>' * 3
            + '</a:bgFillStyleLst></a:fmtScheme></a:themeElements></a:theme>')
    pml = "application/vnd.openxmlformats-officedocument.presentationml"
    return ooxml({"/ppt/presentation.xml": f"{pml}.presentation.main+xml",
                  "/ppt/slides/slide1.xml": f"{pml}.slide+xml",
                  "/ppt/slideLayouts/slideLayout1.xml": f"{pml}.slideLayout+xml",
                  "/ppt/slideMasters/slideMaster1.xml": f"{pml}.slideMaster+xml",
                  "/ppt/theme/theme1.xml": f"{OOX}.theme+xml"}, {
        "_rels/.rels": rels((f"{R_DOC}/officeDocument", "ppt/presentation.xml")),
        "ppt/presentation.xml": XML + f'<p:presentation {ns}><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/>'
                                '</p:sldMasterIdLst><p:sldIdLst><p:sldId id="256" r:id="rId2"/></p:sldIdLst>'
                                '<p:sldSz cx="9144000" cy="6858000"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>',
        "ppt/_rels/presentation.xml.rels": rels((f"{R_DOC}/slideMaster", "slideMasters/slideMaster1.xml"),
                                                (f"{R_DOC}/slide", "slides/slide1.xml"),
                                                (f"{R_DOC}/theme", "theme/theme1.xml")),
        "ppt/slideMasters/slideMaster1.xml": XML + f'<p:sldMaster {ns}>' + arvore.format("")
        + '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" '
          'accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
          '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst></p:sldMaster>',
        "ppt/slideMasters/_rels/slideMaster1.xml.rels": rels((f"{R_DOC}/slideLayout", "../slideLayouts/slideLayout1.xml"),
                                                             (f"{R_DOC}/theme", "../theme/theme1.xml")),
        "ppt/slideLayouts/slideLayout1.xml": XML + f'<p:sldLayout {ns} type="blank">' + arvore.format("")
        + '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>',
        "ppt/slideLayouts/_rels/slideLayout1.xml.rels": rels((f"{R_DOC}/slideMaster", "../slideMasters/slideMaster1.xml")),
        "ppt/slides/slide1.xml": XML + f'<p:sld {ns}>' + arvore.format(caixa) + '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>',
        "ppt/slides/_rels/slide1.xml.rels": rels((f"{R_DOC}/slideLayout", "../slideLayouts/slideLayout1.xml")),
        "ppt/theme/theme1.xml": tema})


texto("documentos/exemplo.rtf", "application/rtf", "doc",
      r"{\rtf1\ansi\ansicpg1252\deff0{\fonttbl{\f0 Helvetica;}}\f0\fs24 GROS \u8212? corpus de teste (RTF).\par}" + "\n")
texto("documentos/tabela.csv", "text/csv", "doc", "tempo_s,velocidade_m_s\n0.0,0.00\n0.5,0.25\n1.0,0.50\n")
texto("documentos/tabela.tsv", "text/tab-separated-values", "doc", "tempo_s\tvelocidade_m_s\n0.0\t0.00\n1.0\t0.50\n")


@amostra("documentos/livro.epub", "application/epub+zip", "doc")
def _epub():
    opf = (XML + '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id" xml:lang="pt-BR">'
           '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">urn:uuid:4752d0e5-0000-4000-8000-000000000001'
           '</dc:identifier><dc:title>GROS — corpus de teste</dc:title><dc:language>pt-BR</dc:language>'
           '<meta property="dcterms:modified">2026-11-23T00:00:00Z</meta></metadata><manifest>'
           '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
           '<item id="c1" href="cap1.xhtml" media-type="application/xhtml+xml"/></manifest>'
           '<spine><itemref idref="c1"/></spine></package>')
    xhtml = lambda corpo: (XML + '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml" '  # noqa: E731
                           'xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="pt-BR"><head><title>GROS</title></head>'
                           f'<body>{corpo}</body></html>')
    container = (XML + '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
                 '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
    return F.zip_det([("mimetype", b"application/epub+zip"), ("META-INF/container.xml", container.encode()),
                      ("OEBPS/content.opf", opf.encode()),
                      ("OEBPS/nav.xhtml", xhtml('<nav epub:type="toc"><ol><li><a href="cap1.xhtml">Capítulo 1</a></li></ol></nav>').encode()),
                      ("OEBPS/cap1.xhtml", xhtml("<h1>Capítulo 1</h1><p>GROS — corpus de teste (EPUB).</p>").encode())],
                     primeiro_sem_compressao=True)


texto("documentos/diagrama.drawio", "application/vnd.jgraph.mxfile", "doc",
      '<mxfile host="GROS corpus"><diagram id="d1" name="Página-1"><mxGraphModel><root><mxCell id="0"/>'
      '<mxCell id="1" parent="0"/><mxCell id="2" value="GROS" style="rounded=1;" vertex="1" parent="1">'
      '<mxGeometry x="40" y="40" width="120" height="60" as="geometry"/></mxCell></root></mxGraphModel>'
      '</diagram></mxfile>\n', "tipo do gros-arquivos.xml (o mesmo nome que o draw.io declara)")
texto("documentos/livro.fb2", "application/x-fictionbook+xml", "doc",
      XML + '<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0"><description><title-info>'
      '<genre>computers</genre><author><first-name>GROS</first-name><last-name>Corpus</last-name></author>'
      '<book-title>GROS — corpus de teste</book-title><lang>pt</lang></title-info><document-info><author>'
      '<nickname>gros</nickname></author><date>2026-11-23</date><id>gros-corpus-fb2</id><version>1.0</version>'
      '</document-info></description><body><section><p>GROS — corpus de teste (FB2).</p></section></body></FictionBook>\n')
amostra("documentos/pagina.djvu", "image/vnd.djvu", "doc", "página em branco (só o bloco INFO)")(lambda: F.djvu())


@amostra("documentos/pagina.xps", "application/vnd.ms-xpsdocument", "doc")
def _xps():
    ns = "http://schemas.microsoft.com/xps/2005/06"
    ct = (XML + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="fdseq" ContentType="application/vnd.ms-package.xps-fixeddocumentsequence+xml"/>'
          '<Default Extension="fdoc" ContentType="application/vnd.ms-package.xps-fixeddocument+xml"/>'
          '<Default Extension="fpage" ContentType="application/vnd.ms-package.xps-fixedpage+xml"/></Types>')
    return F.zip_det([
        ("[Content_Types].xml", ct.encode()),
        ("_rels/.rels", rels(("http://schemas.microsoft.com/xps/2005/06/fixedrepresentation", "/FixedDocSeq.fdseq")).encode()),
        ("FixedDocSeq.fdseq", f'<FixedDocumentSequence xmlns="{ns}"><DocumentReference Source="/Documents/1/FixedDoc.fdoc"/>'
                              '</FixedDocumentSequence>'.encode()),
        ("Documents/1/FixedDoc.fdoc", f'<FixedDocument xmlns="{ns}"><PageContent Source="Pages/1.fpage"/></FixedDocument>'.encode()),
        ("Documents/1/Pages/1.fpage", f'<FixedPage xmlns="{ns}" Width="816" Height="1056" xml:lang="pt-BR">'
                                      '<Path Data="M 96,96 L 400,96 400,200 96,200 Z" Fill="#FF2878DC"/></FixedPage>'.encode())])


amostra("documentos/quadrinho.cbz", "application/vnd.comicbook+zip", "doc")(
    lambda: F.zip_det([("001.png", F.png(16, 16)), ("002.png", F.png(16, 16))]))
texto("documentos/leia-me.md", "text/markdown", "doc",
      "# GROS — corpus de teste\n\nArquivo **Markdown** para conferir a pré-visualização no Kate.\n\n- item 1\n- item 2\n")
texto("documentos/artigo.tex", "text/x-tex", "doc",
      "\\documentclass{article}\n\\usepackage[brazil]{babel}\n\\begin{document}\nGROS --- corpus de teste.\n\\end{document}\n")
texto("documentos/referencias.bib", "text/x-bibtex", "doc",
      "@misc{gros2026,\n  title = {GROS --- corpus de teste},\n  author = {Projeto GROS},\n  year = {2026}\n}\n")
texto("documentos/notas.txt", "text/plain", "doc", "GROS — corpus de teste. Texto puro em UTF-8: ação, ç, ã.\n")
texto("documentos/registro.log", "text/x-log", "doc",
      "2026-11-23 00:00:00 INFO gros: corpus de teste\n2026-11-23 00:00:01 WARN gros: só um exemplo\n")
texto("documentos/dados.json", "application/json", "doc", json.dumps({"gros": "corpus", "itens": [1, 2, 3]}, indent=2) + "\n")
texto("documentos/dados.xml", "application/xml", "doc", XML + "<gros><corpus>teste</corpus></gros>\n")
texto("documentos/config.yaml", "application/yaml", "doc", "gros:\n  corpus: teste\n  itens: [1, 2, 3]\n")
texto("documentos/config.toml", "application/toml", "doc", '[gros]\ncorpus = "teste"\nitens = [1, 2, 3]\n')
texto("documentos/config.ini", "text/plain", "doc", "[gros]\ncorpus = teste\n",
      "não há tipo próprio de INI no shared-mime-info 2.4: é texto puro (abre no Kate do mesmo jeito)")
texto("documentos/mensagem.eml", "message/rfc822", "doc",
      "From: GROS <corpus@gros.invalid>\nTo: Gustavo <gustavo@gros.invalid>\nSubject: GROS - corpus de teste\n"
      "Date: Mon, 23 Nov 2026 00:00:00 -0300\nMessage-ID: <corpus-1@gros.invalid>\nMIME-Version: 1.0\n"
      "Content-Type: text/plain; charset=utf-8\n\nMensagem de teste do corpus.\n")
texto("documentos/caixa.mbox", "application/mbox", "doc",
      "From corpus@gros.invalid Mon Nov 23 00:00:00 2026\nFrom: GROS <corpus@gros.invalid>\nSubject: teste 1\n\n"
      "Primeira mensagem.\n\nFrom corpus@gros.invalid Mon Nov 23 00:01:00 2026\nFrom: GROS <corpus@gros.invalid>\n"
      "Subject: teste 2\n\nSegunda mensagem.\n\n")
texto("documentos/evento.ics", "text/calendar", "doc",
      "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//GROS//corpus//PT\r\nBEGIN:VEVENT\r\nUID:corpus-1@gros.invalid\r\n"
      "DTSTAMP:20261123T000000Z\r\nDTSTART:20261124T120000Z\r\nDTEND:20261124T130000Z\r\nSUMMARY:GROS - teste\r\n"
      "END:VEVENT\r\nEND:VCALENDAR\r\n")
texto("documentos/contato.vcf", "text/vcard", "doc",
      "BEGIN:VCARD\r\nVERSION:4.0\r\nFN:GROS Corpus\r\nEMAIL:corpus@gros.invalid\r\nEND:VCARD\r\n")
amostra("documentos/fonte.ttf", "font/ttf", "doc")(lambda: F.ttf())
amostra("documentos/fonte.woff", "font/woff", "doc")(lambda: F.woff(F.ttf()))
amostra("documentos/certificado.crt", "application/x-x509-ca-cert", "doc",
        "autoassinado com chave de TESTE determinística (sem valor nenhum)")(F.certificado_pem)
amostra("documentos/chave-publica.pem", "application/x-pem-file", "doc",
        "chave pública de teste; sem o pacote gcr o 26.04 chama todo *.pem de certificado",
        tambem=("application/x-x509-ca-cert",))(F.chave_publica_pem)
amostra("documentos/chave-publica.gpg", "application/pgp-keys", "doc", "chave pública OpenPGP de TESTE")(F.chave_pgp)

fixo("documentos/exemplo.doc", "application/msword", "doc", "Word 97, gravado pelo LibreOffice")
fixo("documentos/exemplo.xls", "application/vnd.ms-excel", "doc", "Excel 97, gravado pelo LibreOffice")
fixo("documentos/exemplo.ppt", "application/vnd.ms-powerpoint", "doc", "PowerPoint 97, gravado pelo LibreOffice")
LO = "https://raw.githubusercontent.com/LibreOffice/core/64bfa76308a00ae825e443f6ff257e3adb1065b6/writerperfect/qa/unit/data/draw/"
baixado("documentos/desenho.vsd", "application/vnd.visio", "doc", "Visio 2003, dos testes do LibreOffice",
        LO + "libvisio/pass/fdo57117-1.vsd", "0be3bdd8b576ff28c280ac744a9538cee96cbc4b984cc796e8e12a155c9c6b77", "MPL-2.0")
baixado("imagem/cartaz.cdr", "application/vnd.corel-draw", "img", "CorelDRAW, dos testes do LibreOffice",
        LO + "libcdr/pass/fdo65220-2.cdr", "88e62beb7a7ebe812f6ce06238017d07d215de9dbf76323dde93200f2d5dd348", "MPL-2.0")
baixado("documentos/folheto.pub", "application/vnd.ms-publisher", "doc", "Publisher, dos testes do LibreOffice",
        LO + "libmspub/pass/fdo59355-1.pub", "79f9a8d99ed18faa174fa7200dbe91627015e2b77439a20421119abc128d62f7", "MPL-2.0")
baixado("documentos/projeto.mpp", "application/vnd.ms-project", "doc", "MS Project 2010, dos testes do MPXJ",
        "https://raw.githubusercontent.com/joniles/mpxj/f94c3de33bcbb7cb69bc3c18b7e93d418cc85c53/junit/data/calendar/multi-day-exceptions/"
        "multi-day-exceptions-project2010-mpp14.mpp", "60e15a64679eeb0839236f94859b9e1394eb5ec658f3df6d712fc9c9808072bf", "LGPL-2.1+")
baixado("documentos/caixa.pst", "application/x-outlook-pst", "doc", "Outlook, dos testes do java-libpst",
        "https://raw.githubusercontent.com/rjohnsondev/java-libpst/f158a64acf2a0e46ac3bd699bc7a5a8da6c40d26/src/test/resources/dist-list.pst",
        "c86841da106036b5abe5a2141dc7644cbb2bf8b504873515eb35a2efeb8c28ac", "Apache-2.0")
fixo("documentos/livro.mobi", "application/x-mobipocket-ebook", "doc", "do livro.fb2, pelo Calibre")
fixo("documentos/livro.azw3", "application/vnd.amazon.mobi8-ebook", "doc", "do livro.fb2, pelo Calibre")
fixo("documentos/ajuda.chm", "application/vnd.ms-htmlhelp", "doc", "gravado pelo compilador de CHM do Free Pascal")
fixo("documentos/fonte.otf", "font/otf", "doc", "contornos CFF; *.otf também é modelo de fórmula do LibreOffice: decide o conteúdo")
fixo("documentos/certificado.p12", "application/x-pkcs12", "doc", "só o certificado de TESTE, sem chave; senha: gros",
     tambem=("application/pkcs12",))          # o nome trocou de lado com o apelido numa atualização do 26.04
amostra("documentos/chave-publica.asc", "application/pgp-keys", "doc", "a mesma chave de TESTE, em texto; *.asc de texto comum abre no Kate")(
    lambda: F.pgp_ascii("PUBLIC KEY BLOCK", F.chave_pgp()))
amostra("documentos/mensagem.msg", "application/vnd.ms-outlook", "doc", "mensagem do Outlook (OLE2)")(F.msg_outlook)
amostra("documentos/quadrinho.cbr", "application/vnd.comicbook-rar", "doc", "RAR 5 sem compressão")(
    lambda: F.rar5([("001.png", F.png(16, 16)), ("002.png", F.png(16, 16))]))
texto("documentos/artigo.typ", "text/x-typst", "doc", '#set text(lang: "pt")\n= GROS\nCorpus de teste.\n')


@amostra("documentos/diagrama.vsdx", "application/vnd.ms-visio.drawing.main+xml", "doc")
def _vsdx():
    ns = f'xmlns="http://schemas.microsoft.com/office/visio/2012/main" xmlns:r="{R_DOC}"'
    vis, ct = "http://schemas.microsoft.com/visio/2010/relationships", "application/vnd.ms-visio"
    cel = lambda n, v: f'<Cell N="{n}" V="{v}"/>'  # noqa: E731
    linha = lambda i, t, x, y: f'<Row T="{t}" IX="{i}">{cel("X", x)}{cel("Y", y)}</Row>'  # noqa: E731
    return ooxml({"/visio/document.xml": f"{ct}.drawing.main+xml", "/visio/pages/pages.xml": f"{ct}.pages+xml",
                  "/visio/pages/page1.xml": f"{ct}.page+xml"}, {
        "_rels/.rels": rels((f"{vis}/document", "visio/document.xml")),
        "visio/document.xml": XML + f'<VisioDocument {ns}/>',
        "visio/_rels/document.xml.rels": rels((f"{vis}/pages", "pages/pages.xml")),
        "visio/pages/pages.xml": XML + f'<Pages {ns}><Page ID="0" Name="P1"><PageSheet>{cel("PageWidth", 8)}{cel("PageHeight", 6)}'
                                 '</PageSheet><Rel r:id="rId1"/></Page></Pages>',
        "visio/pages/_rels/pages.xml.rels": rels((f"{vis}/page", "page1.xml")),
        "visio/pages/page1.xml": XML + f'<PageContents {ns}><Shapes><Shape ID="1" Type="Shape">{cel("PinX", 4)}{cel("PinY", 3)}'
                                 f'{cel("Width", 2)}{cel("Height", 1)}{cel("LocPinX", 1)}{cel("LocPinY", 0.5)}<Section N="Geometry" IX="0">'
                                 + linha(1, "MoveTo", 0, 0) + linha(2, "LineTo", 2, 0) + linha(3, "LineTo", 2, 1) + linha(4, "LineTo", 0, 0)
                                 + '</Section><Text>GROS</Text></Shape></Shapes></PageContents>'})


CODIGO = {      # código-fonte: tudo no Kate, porque o RStudio e o Octave se oferecem para vários destes tipos
    "programa.c": ("text/x-csrc", "int main(void) { return 0; }\n"),
    "programa.h": ("text/x-chdr", "#pragma once\nint soma(int a, int b);\n"),
    "programa.cpp": ("text/x-c++src", "#include <iostream>\nint main() { std::cout << \"GROS\"; }\n"),
    "pagina.html": ("text/html", "<!DOCTYPE html>\n<html lang=\"pt-BR\"><title>GROS</title><p>corpus</p></html>\n"),
    "estilo.css": ("text/css", "body { color: #2878dc; }\n"),
    "programa.js": ("text/javascript", "console.log('GROS');\n"),
    "programa.py": ("text/x-python", "print('GROS')\n"),
    "programa.sh": ("application/x-shellscript", "#!/bin/sh\necho GROS\n"),
    "Programa.java": ("text/x-java", "class Programa { }\n"),
    "programa.rs": ("text/rust", "fn main() { println!(\"GROS\"); }\n"),
    "programa.m": ("text/x-matlab", "% GROS corpus\nx = [1 2 3];\ndisp(sum(x))\n"),
}
for _nome, (_tipo, _texto) in CODIGO.items():
    texto(f"codigo/{_nome}", _tipo, "doc", _texto)

# ================================================================ Imagem

amostra("imagem/foto.jpg", "image/jpeg", "img")(lambda: F.jpeg_cinza([[40, 200], [120, 90]]))
amostra("imagem/figura.png", "image/png", "img")(lambda: F.png(16, 16))
amostra("imagem/animacao.gif", "image/gif", "img")(lambda: F.gif())
amostra("imagem/bitmap.bmp", "image/bmp", "img")(lambda: F.bmp())
amostra("imagem/digitalizacao.tiff", "image/tiff", "img")(lambda: F.tiff())
amostra("imagem/figura.webp", "image/webp", "img", "WebP sem perda (VP8L)")(lambda: F.webp_sem_perda())
fixo("imagem/foto.avif", "image/avif", "img")
fixo("imagem/foto.heic", "image/heif", "img", "o 26.04 chama HEIC de image/heif (image/heic é só apelido)")
fixo("imagem/foto.jxl", "image/jxl", "img")
amostra("imagem/icone.ico", "image/vnd.microsoft.icon", "img")(lambda: F.ico())
amostra("imagem/textura.tga", "image/x-tga", "img")(lambda: F.tga())
texto("imagem/desenho.svg", "image/svg+xml", "img",
      '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">'
      '<rect width="64" height="64" fill="#2878dc"/><circle cx="32" cy="32" r="16" fill="#dc3c28"/></svg>\n')
amostra("imagem/camadas.psd", "image/vnd.adobe.photoshop", "img")(lambda: F.psd())
amostra("imagem/camadas.ora", "image/openraster", "img")(lambda: F.ora())
amostra("imagem/vetor.eps", "image/x-eps", "img")(lambda: F.eps())
amostra("imagem/vetor.wmf", "image/wmf", "img")(lambda: F.wmf())
amostra("imagem/vetor.emf", "image/emf", "img")(lambda: F.emf())
amostra("imagem/camera.dng", "image/x-adobe-dng", "img", "DNG mínimo (LinearRaw 8 bits)")(lambda: F.dng())
amostra("imagem/hdr.exr", "image/x-exr", "img")(lambda: F.exr())
amostra("imagem/hdr.hdr", "image/x-hdr", "img", "tipo do KDE Frameworks (kde6.xml): todo sistema com Plasma tem")(lambda: F.hdr_radiance())
amostra("imagem/textura.dds", "image/x-dds", "img")(lambda: F.dds())

amostra("imagem/camadas.xcf", "image/x-xcf", "img", "GIMP, uma camada")(lambda: F.xcf())


@amostra("imagem/pintura.kra", "application/x-krita", "img", "documento do Krita sem camadas")
def _kra():
    doc = (XML + "<!DOCTYPE DOC PUBLIC '-//KDE//DTD krita 2.0//EN' 'http://www.calligra.org/DTD/krita-2.0.dtd'>\n"
           '<DOC xmlns="http://www.calligra.org/DTD/krita" syntaxVersion="2.0" editor="Krita" kritaVersion="5.2.9">\n'
           '<IMAGE width="16" height="16" mime="application/x-kra" name="GROS" x-res="72" y-res="72" colorspacename="RGBA" '
           'profile="sRGB-elle-V2-srgbtrc.icc" description=""><layers/></IMAGE>\n</DOC>\n')
    return F.zip_det([("mimetype", b"application/x-krita"), ("maindoc.xml", doc.encode())], primeiro_sem_compressao=True)

# ================================================================ Áudio e vídeo

amostra("audio/tom.wav", "audio/vnd.wave", "av", "o 26.04 chama WAV de audio/vnd.wave")(lambda: F.wav())
amostra("audio/tom.aiff", "audio/x-aiff", "av")(lambda: F.aiff())
amostra("audio/silencio.mp3", "audio/mpeg", "av")(lambda: F.mp3_silencio())
amostra("audio/silencio.flac", "audio/flac", "av")(lambda: F.flac())
amostra("audio/silencio.opus", "audio/x-opus+ogg", "av")(lambda: F.ogg_opus())
CC0 = "CC0-1.0 (raw.pixls.us)"
for _arq, _mime, _url, _soma in (
        ("camera.cr2", "image/x-canon-cr2", "2102/nice/Canon - EOS 40D - sRAW2 (sRAW) (3:2).CR2", "ba644e7dd2abe74eca260e67f0206ff113bf0f62e710f8130611e964d6be5bf1"),
        ("camera.cr3", "image/x-canon-cr3", "4659/nice/Canon - EOS R6 - 3:2.CR3", "74abb0a113d075ad9887a058082f40dd2a938c4813a08474d82356f11a027778"),
        ("camera.nef", "image/x-nikon-nef", "5227/nice/Nikon - D2H - 12bit 12bit compressed (Lossy (type 1)) (3:2).NEF",
         "155edb938f884ea7372ce98d4ff5f965c3e413b43b95bc9923da6e92082cf914"),
        ("camera.arw", "image/x-sony-arw", "1582/nice/Sony - ILCE-7S - 14bit 14bit compressed (3:2).ARW", "a35ebb2fbec929daa5beb20d1ce5c15a8aac7b1a7a231455387f3df8a7442e07"),
        ("camera.raf", "image/x-fuji-raf", "2726/nice/Fujifilm - FinePix S5000 - 4:3.RAF", "dabd5e74521a6980156be9fd4b88d0c37b0fe4d0e0e6f5c12db8cffff1b76297")):
    de_fora("imagem/" + _arq, _mime, "img", "foto crua de câmera", "https://raw.pixls.us/getfile.php/" + _url, _soma, CC0)
de_fora("audio/musica.ape", "audio/x-ape", "av", "Monkey's Audio, dos testes do TagLib",
        "https://raw.githubusercontent.com/taglib/taglib/005023c594fa6084e4ce6b96c989e7bf0d0137f9/tests/data/mac-399.ape",
        "8c851b4f52bbbd822262040ae8961b8c27f8f702d1be3fa50cca283d009aadea", "LGPL-2.1 ou MPL-1.1")
fixo("audio/silencio.ogg", "audio/x-vorbis+ogg", "av", "Ogg Vorbis")
fixo("audio/silencio.m4a", "audio/mp4", "av", "AAC em MP4")
fixo("audio/silencio.wma", "audio/x-ms-wma", "av")
amostra("audio/melodia.mid", "audio/midi", "av", "toca pelo FluidSynth")(lambda: F.midi())
amostra("video/quadros.avi", "video/vnd.avi", "av", "MJPEG; o 26.04 chama AVI de video/vnd.avi")(lambda: F.avi_mjpeg())
amostra("video/quadros.mkv", "video/x-matroska", "av", "MJPEG em Matroska")(lambda: F.mkv_mjpeg())
fixo("video/cor.mp4", "video/mp4", "av", "H.264")
fixo("video/cor.webm", "video/webm", "av", "VP9")
fixo("video/cor.mov", "video/quicktime", "av")
fixo("video/cor.ogv", "video/ogg", "av", "Theora")
fixo("video/cor.mpg", "video/mpeg", "av")
fixo("video/cor.wmv", "video/x-ms-wmv", "av")
texto("video/legenda.srt", "application/x-subrip", "av", "1\n00:00:00,000 --> 00:00:01,000\nGROS — corpus de teste\n\n")
texto("video/legenda.vtt", "text/vtt", "av", "WEBVTT\n\n00:00.000 --> 00:01.000\nGROS — corpus de teste\n")
texto("video/legenda.ass", "text/x-ssa", "av",
      "[Script Info]\nScriptType: v4.00+\nPlayResX: 384\nPlayResY: 288\n\n[V4+ Styles]\n"
      "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
      "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
      "MarginR, MarginV, Encoding\n"
      "Style: Default,Inter,20,&Hffffff,&Hffffff,&H0,&H0,0,0,0,0,100,100,0,0,1,1,0,2,10,10,10,1\n\n[Events]\n"
      "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
      "Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,GROS\n",
      "com todos os campos: o ffmpeg (mpv, Haruna) perde o texto se o Format vier encurtado")
texto("video/lista.m3u", "audio/x-mpegurl", "av", "#EXTM3U\n#EXTINF:1,Tom de teste\n../audio/tom.wav\n")

texto("video/lista.m3u8", "application/vnd.apple.mpegurl", "av",
      "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:1\n#EXTINF:0.5,\ncor.ts\n#EXT-X-ENDLIST\n", "lista HLS; *.m3u8 tem dois nomes: decide o conteúdo")
fixo("audio/silencio.aac", "audio/aac", "av", "AAC em ADTS")
fixo("video/cor.flv", "video/x-flv", "av")
fixo("video/cor.ts", "video/mp2t", "av", "*.ts também é tradução do Qt: decide o conteúdo")
fixo("video/cor.3gp", "video/3gpp", "av")
fixo("video/cor.m4v", "video/mp4", "av")

# ================================================================ Compactados, instaladores e imagens de disco

LEIA = "Arquivo de dentro do compactado — corpus de teste do GROS.\n".encode()
amostra("compactados/pacote.zip", "application/zip", "comp")(lambda: F.zip_det([("leia-me.txt", LEIA)]))
amostra("compactados/pacote.tar", "application/x-tar", "comp")(lambda: F.tar_det([("leia-me.txt", LEIA)]))
amostra("compactados/pacote.tar.gz", "application/x-compressed-tar", "comp")(lambda: F.tar_det([("leia-me.txt", LEIA)], "gz"))


@amostra("compactados/notas.gz", "application/gzip", "comp")
def _gz():
    import gzip
    return gzip.compress(LEIA, mtime=0)


@amostra("compactados/notas.bz2", "application/x-bzip2", "comp")
def _bz2():
    import bz2
    return bz2.compress(LEIA)


@amostra("compactados/notas.xz", "application/x-xz", "comp")
def _xz():
    import lzma
    return lzma.compress(LEIA, format=lzma.FORMAT_XZ)


amostra("compactados/notas.zst", "application/zstd", "comp", "bloco sem compressão")(lambda: F.zstd_cru(LEIA))
amostra("compactados/notas.lz4", "application/x-lz4", "comp", "bloco sem compressão")(lambda: F.lz4_cru(LEIA))
amostra("compactados/pacote.7z", "application/x-7z-compressed", "comp", "método Copy")(lambda: F.sete_z("leia-me.txt", LEIA))
amostra("compactados/pacote.cab", "application/vnd.ms-cab-compressed", "comp")(lambda: F.cab("leia-me.txt", LEIA))
amostra("compactados/disco.iso", "application/vnd.efi.iso", "comp",
        "o 26.04 chama ISO de application/vnd.efi.iso (x-cd-image é apelido)")(lambda: F.iso9660("leiame.txt", LEIA))
amostra("compactados/disquete.img", "application/vnd.efi.img", "comp", "FAT12 vazio de 32 KiB")(lambda: F.img_fat12())
amostra("compactados/exemplo.deb", "application/vnd.debian.binary-package", "comp", "pacote de exemplo; não instale")(F.deb_exemplo)
amostra("compactados/programa.exe", "application/x-msdownload", "comp",
        "PE32+ de console que só sai com 0; o 26.04 chama .exe de application/x-msdownload")(F.exe_pe64)
amostra("compactados/programa.jar", "application/java-archive", "comp", "java -jar roda e sai")(F.jar)
fixo("compactados/disco.qcow2", "application/x-qemu-disk", "comp")
fixo("compactados/disco.vdi", "application/x-vdi-disk", "comp")
amostra("compactados/disco.vmdk", "application/x-vmdk-disk", "comp", "streamOptimized de 1 MiB, vazio")(lambda: F.vmdk_vazio())
fixo("compactados/disco.vhd", "application/x-vhd-disk", "comp", "*.vhd também é VHDL: decide o conteúdo")


@amostra("compactados/maquina.ova", "application/ovf", "comp")
def _ova():
    ovf = (XML + '<Envelope xmlns="http://schemas.dmtf.org/ovf/envelope/1" '
           'xmlns:ovf="http://schemas.dmtf.org/ovf/envelope/1"><References>'
           '<File ovf:id="f1" ovf:href="disco.vmdk"/></References><DiskSection><Info>Discos</Info>'
           '<Disk ovf:diskId="d1" ovf:fileRef="f1" ovf:capacity="1048576" '
           'ovf:format="http://www.vmware.com/interfaces/specifications/vmdk.html#streamOptimized"/></DiskSection>'
           '<VirtualSystem ovf:id="gros-corpus"><Info>GROS corpus</Info></VirtualSystem></Envelope>\n').encode()
    return F.tar_det([("maquina.ovf", ovf), ("disco.vmdk", F.vmdk_vazio())])


amostra("compactados/arquivo.torrent", "application/x-bittorrent", "comp")(lambda: F.torrent("leia-me.txt", LEIA))

amostra("compactados/pacote.rar", "application/vnd.rar", "comp", "RAR 5 sem compressão")(lambda: F.rar5([("leia-me.txt", LEIA)]))
amostra("compactados/pacote.lzh", "application/x-lha", "comp", "método -lh0-")(lambda: F.lzh("leia-me.txt", LEIA))
amostra("compactados/pacote.arj", "application/x-arj", "comp", "guardado sem compressão")(lambda: F.arj("leia-me.txt", LEIA))
amostra("compactados/macos.dmg", "application/x-apple-diskimage", "comp", "UDIF com um volume FAT")(lambda: F.dmg(F.img_fat12()))
amostra("compactados/programa.AppImage", "application/vnd.appimage", "comp", "só o cabeçalho: ELF que sai com 0, sem o squashfs")(
    lambda: F.elf64(b"AI\x02"))
amostra("compactados/disco.vhdx", "application/x-vhdx-disk", "comp", "vazio; o formato alinha em 1 MiB e o arquivo tem 4 MiB de zeros")(
    lambda: F.vhdx_vazio())
fixo("compactados/exemplo.rpm", "application/x-rpm", "comp", "pacote de exemplo; não instale")
fixo("compactados/programa.apk", "application/vnd.android.package-archive", "comp", "só o manifesto, sem código e sem assinatura")
fixo("compactados/instalador.msi", "application/x-msi", "comp", "instala um texto; não instale")

# ================================================================ CAD, 3D e fabricação

texto("cad/desenho.dxf", "image/vnd.dxf", "cad",
      "0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1009\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n0\nLINE\n8\n0\n"
      "10\n0.0\n20\n0.0\n30\n0.0\n11\n100.0\n21\n50.0\n31\n0.0\n0\nENDSEC\n0\nEOF\n")
texto("cad/peca.step", "model/step", "cad",
      "ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('GROS corpus'),'2;1');\n"
      "FILE_NAME('peca.step','2026-11-23T00:00:00',('GROS'),('GROS'),'GROS corpus','GROS','');\n"
      "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n"
      "#1=APPLICATION_CONTEXT('core data for automotive mechanical design processes');\n"
      "#2=APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,#1);\n"
      "#3=PRODUCT_CONTEXT('',#1,'mechanical');\n#4=PRODUCT('peca','peca','',(#3));\n"
      "#5=PRODUCT_DEFINITION_FORMATION('','',#4);\n#6=PRODUCT_DEFINITION_CONTEXT('part definition',#1,'design');\n"
      "#7=PRODUCT_DEFINITION('design','',#5,#6);\n#8=PRODUCT_DEFINITION_SHAPE('','',#7);\n"
      "#9=(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.));\n#10=(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.));\n"
      "#11=(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT());\n"
      "#12=UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-07),#9,'distance_accuracy_value','');\n"
      "#13=(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#12))"
      "GLOBAL_UNIT_ASSIGNED_CONTEXT((#9,#10,#11))REPRESENTATION_CONTEXT('',''));\n"
      "#14=CARTESIAN_POINT('',(0.,0.,0.));\n#15=CARTESIAN_POINT('',(10.,0.,0.));\n#16=CARTESIAN_POINT('',(10.,10.,0.));\n"
      "#17=POLYLINE('',(#14,#15,#16,#14));\n#18=GEOMETRIC_CURVE_SET('',(#17));\n"
      "#19=GEOMETRICALLY_BOUNDED_WIREFRAME_SHAPE_REPRESENTATION('',(#18),#13);\n"
      "#20=SHAPE_DEFINITION_REPRESENTATION(#8,#19);\nENDSEC;\nEND-ISO-10303-21;\n",
      "o 26.04 não define STEP: o tipo vem do gros-arquivos.xml (o mesmo nome que o FreeCAD declara)")


def _iges() -> bytes:
    def linha(conteudo: str, secao: str, n: int) -> str:
        return f"{conteudo:<72}{secao}{n:>7}\n"
    g = ("1H,,1H;,4HGROS,9Hponto.igs,4HGROS,3H1.0,32,38,6,308,15,4HGROS,1.0,2,2HMM,1,1.0,"
         "15H20261123.000000,0.001,1000.0,4HGROS,4HGROS,11,0,15H20261123.000000;")
    gl = [g[i:i + 72] for i in range(0, len(g), 72)]
    d1 = f"{116:>8}{1:>8}{0:>8}{0:>8}{0:>8}{0:>8}{0:>8}{0:>8}{'00000000':>8}"
    d2 = f"{116:>8}{0:>8}{0:>8}{1:>8}{0:>8}{'':>8}{'':>8}{'PONTO':>8}{0:>8}"
    p = f"{'116,0.,0.,0.;':<64}{1:>8}"
    s = (linha("GROS corpus: um ponto", "S", 1) + "".join(linha(x, "G", i) for i, x in enumerate(gl, 1))
         + linha(d1, "D", 1) + linha(d2, "D", 2) + p + "P" + f"{1:>7}\n")
    s += linha(f"S{1:>7}G{len(gl):>7}D{2:>7}P{1:>7}", "T", 1)
    return s.encode()


amostra("cad/ponto.igs", "model/iges", "cad")(_iges)
amostra("cad/peca.stl", "model/stl", "cad", "STL binário: tetraedro")(lambda: F.stl_binario())
texto("cad/peca.obj", "model/obj", "cad",
      "# GROS corpus: tetraedro\n" + "".join(f"v {x} {y} {z}\n" for x, y, z in F.TETRAEDRO_V)
      + "".join(f"f {a + 1} {b + 1} {c + 1}\n" for a, b, c in F.TETRAEDRO_F),
      "*.obj também é TGIF no shared-mime-info: decide o conteúdo")


@amostra("cad/peca.3mf", "model/3mf", "cad")
def _3mf():
    vs = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in F.TETRAEDRO_V)
    ts = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in F.TETRAEDRO_F)
    modelo = (XML + '<model unit="millimeter" xml:lang="pt-BR" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
              f'<resources><object id="1" type="model"><mesh><vertices>{vs}</vertices><triangles>{ts}</triangles>'
              '</mesh></object></resources><build><item objectid="1"/></build></model>')
    ct = (XML + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
    return F.zip_det([("[Content_Types].xml", ct.encode()),
                      ("_rels/.rels", rels(("http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel", "/3D/3dmodel.model")).encode()),
                      ("3D/3dmodel.model", modelo.encode())])


texto("cad/peca.ply", "model/x-ply", "cad",
      "ply\nformat ascii 1.0\ncomment GROS corpus\nelement vertex 4\nproperty float x\nproperty float y\nproperty float z\n"
      "element face 4\nproperty list uchar int vertex_indices\nend_header\n"
      + "".join(f"{x} {y} {z}\n" for x, y, z in F.TETRAEDRO_V) + "".join(f"3 {a} {b} {c}\n" for a, b, c in F.TETRAEDRO_F),
      "tipo definido pelo MeshLab (o F3D do 26.04 não traz XML de tipos)")
texto("cad/peca.off", "model/x-geomview-off", "cad",
      "OFF\n4 4 6\n" + "".join(f"{x} {y} {z}\n" for x, y, z in F.TETRAEDRO_V)
      + "".join(f"3 {a} {b} {c}\n" for a, b, c in F.TETRAEDRO_F), "tipo definido pelo MeshLab")
texto("cad/peca.gltf", "model/gltf+json", "cad", json.dumps({
    "asset": {"version": "2.0", "generator": "GROS corpus"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
    "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
    "buffers": [{"byteLength": 36, "uri": "data:application/octet-stream;base64,"
                 + __import__("base64").b64encode(__import__("struct").pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)).decode()}],
    "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 36}],
    "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3", "min": [0, 0, 0], "max": [1, 1, 0]}]},
    indent=1) + "\n")
amostra("cad/peca.glb", "model/gltf-binary", "cad")(lambda: F.glb())
texto("cad/peca.dae", "model/vnd.collada+xml", "cad",
      XML + '<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1"><asset><unit name="meter" meter="1"/>'
      '<up_axis>Z_UP</up_axis></asset><library_geometries><geometry id="tri"><mesh><source id="p">'
      '<float_array id="pa" count="12">' + " ".join(f"{x} {y} {z}" for x, y, z in F.TETRAEDRO_V)
      + '</float_array><technique_common><accessor source="#pa" count="4" stride="3">'
      '<param name="X" type="float"/><param name="Y" type="float"/><param name="Z" type="float"/></accessor>'
      '</technique_common></source><vertices id="v"><input semantic="POSITION" source="#p"/></vertices>'
      '<triangles count="4"><input semantic="VERTEX" source="#v" offset="0"/><p>'
      + " ".join(f"{a} {b} {c}" for a, b, c in F.TETRAEDRO_F) + '</p></triangles></mesh>'
      '</geometry></library_geometries><library_visual_scenes><visual_scene id="cena"><node id="n">'
      '<instance_geometry url="#tri"/></node></visual_scene></library_visual_scenes><scene>'
      '<instance_visual_scene url="#cena"/></scene></COLLADA>\n', "tipo definido pelo MeshLab")
texto("cad/peca.scad", "application/x-openscad", "cad", "// GROS corpus\ndifference() {\n  cube([20, 20, 10]);\n  translate([10, 10, -1]) cylinder(h = 12, r = 4);\n}\n",
      "tipo definido pelo OpenSCAD")
texto("cad/peca.gcode", "text/x.gcode", "cad",
      "; GROS corpus\nG21 ; milímetros\nG90\nG28\nG1 Z0.2 F3000\nG1 X10 Y10 E1 F1500\nG1 X20 Y10 E2\nM84\n")
texto("cad/predio.ifc", "application/x-ifc", "cad",
      "ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('ViewDefinition [ReferenceView]'),'2;1');\n"
      "FILE_NAME('predio.ifc','2026-11-23T00:00:00',('GROS'),('GROS'),'GROS corpus','GROS','');\nFILE_SCHEMA(('IFC4'));\nENDSEC;\nDATA;\n"
      "#1=IFCPROJECT('2O2Fr$t4X7Zf8NOew3FLOH',$,'GROS corpus',$,$,$,$,(#4),#2);\n#2=IFCUNITASSIGNMENT((#3));\n"
      "#3=IFCSIUNIT(*,.LENGTHUNIT.,.MILLI.,.METRE.);\n#4=IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,1.E-05,#5,$);\n"
      "#5=IFCAXIS2PLACEMENT3D(#6,$,$);\n#6=IFCCARTESIANPOINT((0.,0.,0.));\nENDSEC;\nEND-ISO-10303-21;\n",
      "tipo do gros-arquivos.xml")


@amostra("cad/projeto.FCStd", "application/x-extension-fcstd", "cad",
         "documento vazio do FreeCAD; tipo do gros-arquivos.xml e do FreeCAD")
def _fcstd():
    doc = (XML + '<Document SchemaVersion="4" ProgramVersion="1.0" FileVersion="1">\n'
           '    <Properties Count="0" TransientCount="0">\n    </Properties>\n'
           '    <Objects Count="0" Dependencies="1">\n    </Objects>\n    <ObjectData Count="0">\n    </ObjectData>\n</Document>\n')
    return F.zip_det([("Document.xml", doc.encode())])


texto("cad/ponto.brep", "application/vnd.brep", "cad",
      "DBRep_DrawableShape\n\nCASCADE Topology V1, (c) Matra-Datavision\nLocations 0\nCurve2ds 0\nCurves 0\nPolygon3D 0\n"
      "PolygonOnTriangulations 0\nSurfaces 0\nTriangulations 0\n\nTShapes 1\nVe\n1e-07\n0 0 0\n0 0\n\n0101101\n*\n\n+1 0 \n",
      "um vértice só")
texto("cad/peca.amf", "application/x-amf", "cad",
      XML + '<amf unit="millimeter"><object id="0"><mesh><vertices>'
      + "".join(f"<vertex><coordinates><x>{x}</x><y>{y}</y><z>{z}</z></coordinates></vertex>" for x, y, z in F.TETRAEDRO_V)
      + "</vertices><volume>" + "".join(f"<triangle><v1>{a}</v1><v2>{b}</v2><v3>{c}</v3></triangle>" for a, b, c in F.TETRAEDRO_F)
      + "</volume></mesh></object></amf>\n", "o F3D não lê AMF; o PrusaSlicer lê")
fixo("cad/peca.fbx", "application/vnd.fbx", "cad", "FBX binário, gravado pelo assimp")
CENA_USD = (
    b'#usda 1.0\n(\n    defaultPrim = "Peca"\n    upAxis = "Z"\n)\n\ndef Mesh "Peca"\n{\n    int[] faceVertexCounts = [3]\n'
    b"    int[] faceVertexIndices = [0, 1, 2]\n    point3f[] points = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]\n}\n")
amostra("cad/cena.usda", "model/vnd.usda", "cad", "o F3D do Flathub lê USD; o do archive, não")(lambda: CENA_USD)
amostra("cad/cena.usdz", "model/vnd.usdz+zip", "cad")(lambda: F.usdz("cena.usda", CENA_USD))
fixo("cad/cena.usdc", "application/x-usd", "cad", "USD binário, gravado pela biblioteca OpenUSD")
fixo("cad/peca.blend", "application/x-blender", "cad", "só a malha, sem a interface salva")
baixado("cad/desenho.dwg", "image/vnd.dwg", "cad", "AutoCAD 2000, dos testes do LibreDWG",
        "https://raw.githubusercontent.com/LibreDWG/libredwg/95d9174b0854c1724a8a9511534467756985533a/test/test-data/sample_2000.dwg",
        "4b8d9b1396a6d0decaa328dfc7cf17a09f2afa716ff8f40e9ca62ad1f1504ffa", "GPL-3.0+")
amostra("cad/peca.sldprt", "application/x-gros-cad-fechado", "cad",
        "OLE2 de mentira: só confere que dois cliques abrem a explicação (pedir STEP)")(
    lambda: F.ole2({"GROS": b"Corpus de teste do GROS: isto nao e uma peca do SolidWorks."}))

# ================================================================ Eletrônica e firmware

texto("eletronica/placa.kicad_sch", "application/x-kicad-schematic", "ele",
      '(kicad_sch (version 20231120) (generator "eeschema") (generator_version "8.0")\n'
      '  (uuid "4752d0e5-0000-4000-8000-000000000002")\n  (paper "A4")\n  (lib_symbols)\n'
      '  (sheet_instances (path "/" (page "1")))\n)\n', "tipo definido pelo KiCad")
texto("eletronica/placa.kicad_pcb", "application/x-kicad-pcb", "ele",
      '(kicad_pcb (version 20240108) (generator "pcbnew") (generator_version "8.0")\n'
      '  (general (thickness 1.6) (legacy_teardrops no))\n  (paper "A4")\n'
      '  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))\n'
      '  (setup (pad_to_mask_clearance 0))\n  (net 0 "")\n'
      '  (gr_rect (start 0 0) (end 30 20) (stroke (width 0.1) (type default)) (fill none) (layer "Edge.Cuts")'
      ' (uuid "4752d0e5-0000-4000-8000-000000000003"))\n)\n', "tipo definido pelo KiCad")
texto("eletronica/placa.kicad_pro", "application/x-kicad-project", "ele",
      json.dumps({"meta": {"filename": "placa.kicad_pro", "version": 1}, "boards": [], "sheets": []}, indent=2) + "\n",
      "tipo definido pelo KiCad")
texto("eletronica/cobre.gbr", "application/vnd.gerber", "ele",
      "%TF.GenerationSoftware,GROS,corpus,1.0*%\n%TF.FileFunction,Copper,L1,Top*%\n%FSLAX46Y46*%\n%MOMM*%\n"
      "%ADD10C,0.250000*%\nD10*\nX0Y0D02*\nX10000000Y0D01*\nX10000000Y5000000D01*\nM02*\n",
      "*.gbr também é pincel do GIMP: decide o conteúdo")
texto("eletronica/furos.drl", "application/x-excellon", "ele", "M48\n; GROS corpus\nMETRIC,TZ\nT1C0.800\n%\nG90\nG05\nT1\nX0.0Y0.0\nX10.0Y5.0\nM30\n")
texto("eletronica/circuito.cir", "text/x-spice", "ele",
      "* GROS corpus: divisor de tensão\nV1 1 0 DC 5\nR1 1 2 1k\nR2 2 0 1k\n.op\n.end\n",
      "abre no Kate: simular com dois cliques deixaria o netlist mandar o ngspice rodar comando")
texto("eletronica/ondas.vcd", "application/vnd.gtkwave-vcd", "ele",
      "$date 2026-11-23 $end\n$version GROS corpus $end\n$timescale 1ns $end\n$scope module topo $end\n"
      "$var wire 1 ! clk $end\n$upscope $end\n$enddefinitions $end\n#0\n0!\n#5\n1!\n#10\n0!\n",
      "tipo definido pelo GTKWave")
texto("eletronica/contador.v", "text/x-verilog", "ele",
      "module contador(input clk, output reg [3:0] q);\n  always @(posedge clk) q <= q + 1;\nendmodule\n")
texto("eletronica/contador.vhdl", "text/x-vhdl", "ele",
      "library ieee;\nuse ieee.std_logic_1164.all;\nentity porta is\n  port (a, b : in std_logic; y : out std_logic);\n"
      "end entity;\narchitecture rtl of porta is\nbegin\n  y <= a and b;\nend architecture;\n")


@amostra("eletronica/captura.sr", "application/vnd.sigrok.session", "ele",
         "o PulseView declara o tipo mas ninguém o define: vem do gros-arquivos.xml")
def _sr():
    meta = ("[global]\nsigrok version=0.5.2\n\n[device 1]\ncapturefile=logic-1\ntotal probes=2\nsamplerate=1 MHz\n"
            "total analog=0\nprobe1=D0\nprobe2=D1\nunitsize=1\n").encode()
    return F.zip_det([("version", b"2"), ("metadata", meta), ("logic-1-1", bytes([0, 1, 2, 3, 2, 1, 0, 1]))])


texto("eletronica/firmware.hex", "text/x-ihex", "ele",
      ":10010000214601360121470136007EFE09D2190140\n:00000001FF\n", "tipo definido pelo Okteta")
texto("eletronica/blink.ino", "text/x-arduino", "ele",
      "void setup() { pinMode(LED_BUILTIN, OUTPUT); }\nvoid loop() { digitalWrite(LED_BUILTIN, !digitalRead(LED_BUILTIN)); delay(500); }\n",
      "o tipo vem do pacote arduino, que a Full puxa como dependência, e do arduino-ide (externo, ADR 0016)")


def _elemento_digital(nome: str, x: int, y: int, rotulo: str = "", extra: str = "") -> str:
    attrs = f"<entry><string>Label</string><string>{rotulo}</string></entry>" if rotulo else extra
    return (f"    <visualElement><elementName>{nome}</elementName><elementAttributes>{attrs}</elementAttributes>"
            f'<pos x="{x}" y="{y}"/></visualElement>\n')


# porta AND com a tabela-verdade embutida: o próprio Digital confere ("digital-cli test -circ porta.dig": passed)
texto("eletronica/porta.dig", "text/x-digital", "ele",
      '<?xml version="1.0" encoding="utf-8"?>\n<circuit>\n  <version>2</version>\n  <attributes/>\n  <visualElements>\n'
      + _elemento_digital("In", 200, 200, "A") + _elemento_digital("In", 200, 240, "B")
      + _elemento_digital("And", 260, 200) + _elemento_digital("Out", 360, 220, "Y")
      + _elemento_digital("Testcase", 200, 320, extra="<entry><string>Testdata</string><testData><dataString>"
                          "A B Y\n0 0 0\n0 1 0\n1 0 0\n1 1 1\n</dataString></testData></entry>")
      + "  </visualElements>\n  <wires>\n"
      + "".join(f'    <wire><p1 x="{a}" y="{b}"/><p2 x="{c}" y="{d}"/></wire>\n'
                for a, b, c, d in ((200, 200, 260, 200), (200, 240, 260, 240), (320, 220, 360, 220)))
      + "  </wires>\n  <measurementOrdering/>\n</circuit>\n",
      "circuito do Digital; tipo definido pelo hneemann-digital (programa externo do GROS, ADR 0016)")


@amostra("eletronica/projeto.fzz", "application/x-fritzing-fzz", "ele", "tipo definido pelo Fritzing")
def _fzz():
    fz = (XML + '<module fritzingVersion="1.0.0"><views><view name="breadboardView"/></views>'
          '<instances/></module>\n').encode()
    return F.zip_det([("projeto.fz", fz)])


_EAGLE = (XML + '<!DOCTYPE eagle SYSTEM "eagle.dtd">\n<eagle version="6.5.0"><drawing><settings/><grid distance="0.1" unitdist="inch" '
          'unit="inch" style="lines" multiple="1" display="no" altdistance="0.01" altunitdist="inch" altunit="inch"/><layers>'
          '<layer number="20" name="Dimension" color="15" fill="1" visible="yes" active="yes"/>'
          '<layer number="91" name="Nets" color="2" fill="1" visible="yes" active="yes"/></layers>{}</drawing></eagle>\n')
texto("eletronica/eagle.sch", "application/x-eagle-schematic", "ele",
      _EAGLE.format("<schematic><libraries/><attributes/><variantdefs/><classes/><parts/><sheets><sheet><plain/><instances/><busses/>"
                    "<nets/></sheet></sheets></schematic>"), "*.sch também é do KiCad antigo: decide o conteúdo")
texto("eletronica/eagle.brd", "application/x-eagle-board", "ele",
      _EAGLE.format('<board><plain><wire x1="0" y1="0" x2="20" y2="0" width="0.1" layer="20"/><wire x1="20" y1="0" x2="20" y2="10" '
                    'width="0.1" layer="20"/><wire x1="20" y1="10" x2="0" y2="0" width="0.1" layer="20"/></plain><libraries/><attributes/>'
                    "<variantdefs/><classes/><designrules name=\"default\"/><autorouter/><elements/><signals/></board>"))
texto("eletronica/filtro.asc", "application/x-ltspice-schematic", "ele",
      "Version 4\nSHEET 1 880 680\nWIRE 96 96 0 96\nFLAG 0 176 0\nSYMBOL res 80 80 R0\nSYMATTR InstName R1\nSYMATTR Value 1k\n",
      "*.asc também é texto e chave PGP: decide o conteúdo")
texto("eletronica/cobre.gtl", "application/vnd.gerber", "ele",
      "%FSLAX46Y46*%\n%MOMM*%\n%ADD10C,0.250000*%\nD10*\nX0Y0D02*\nX10000000Y0D01*\nM02*\n", "extensão do Protel/Altium: cobre de cima")
texto("eletronica/furos.xln", "application/x-excellon", "ele", "M48\n; GROS corpus\nMETRIC,TZ\nT1C0.800\n%\nG90\nG05\nT1\nX0.0Y0.0\nX10.0Y5.0\nM30\n")
texto("eletronica/circuito.sp", "text/x-spice", "ele", "* GROS corpus: divisor de tensão\nV1 1 0 DC 5\nR1 1 2 1k\nR2 2 0 1k\n.op\n.end\n")
texto("eletronica/circuito.sim1", "application/x-simulide", "ele",
      '<circuit version="1.1.0-SR1" rev="1912" stepSize="1000000" stepsPS="1000000" NLsteps="100000" reaStep="1000000" animate="0" >\n\n</circuit>\n',
      "circuito vazio")
texto("eletronica/circuito.circ", "application/x-logisim-circuit", "ele",
      '<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n<project source="2.7.1" version="1.0">\n  <lib desc="#Wiring" name="0"/>\n'
      '  <main name="main"/>\n  <options/>\n  <mappings/>\n  <toolbar/>\n  <circuit name="main"/>\n</project>\n')
texto("eletronica/contador.sv", "text/x-svsrc", "ele",
      "module contador(input logic clk, output logic [3:0] q);\n  always_ff @(posedge clk) q <= q + 1;\nendmodule\n")
texto("eletronica/porta.vhd", "text/x-vhdl", "ele",
      "library ieee;\nuse ieee.std_logic_1164.all;\nentity porta is\n  port (a, b : in std_logic; y : out std_logic);\n"
      "end entity;\narchitecture rtl of porta is\nbegin\n  y <= a and b;\nend architecture;\n", "*.vhd de texto é código; o de disco vai para o QEMU")
KICAD = "https://raw.githubusercontent.com/KiCad/kicad-source-mirror/22c42482ada0ae835fcdb2b299123b315ffe26ff/qa/data/"
baixado("eletronica/altium.SchDoc", "application/x-altium-schematic", "ele", "Altium, dos testes do KiCad",
        KICAD + "eeschema/plugins/altium/issue26009/EXAMPLE.SchDoc", "c0c64f8ceb50e3086c72d6e6bcbb98081876bd84857ae85f40021a403d1e7e21", "GPL-3.0+")
baixado("eletronica/altium.PcbDoc", "application/x-altium-pcb", "ele", "Altium, dos testes do KiCad",
        KICAD + "pcbnew/plugins/altium/issue24847/PCB1.PcbDoc", "7d4f3706d1191e4b087bb4e86b8f9989a28bad1c94bc6a38d110408a86e9e5bd", "GPL-3.0+")
fixo("eletronica/ondas.fst", "application/vnd.gtkwave-fst", "ele", "do ondas.vcd, pelo vcd2fst")
fixo("eletronica/ondas.ghw", "application/vnd.gtkwave-ghw", "ele", "simulação do GHDL")
amostra("eletronica/firmware.bin", "application/x-gros-firmware", "ele")(lambda: bytes(range(256)))
amostra("eletronica/firmware.elf", "application/x-gros-firmware", "ele",
        "só pela extensão: o tipo genérico de executável não tem padrão, porque é pai de script")(lambda: F.elf64())
amostra("eletronica/firmware.uf2", "application/x-gros-firmware", "ele")(lambda: F.uf2())
texto("eletronica/dados.eep", "text/x-ihex", "ele", ":0400000047524F53C1\n:00000001FF\n", "EEPROM do AVR: Intel HEX")
texto("eletronica/platformio.ini", "text/x-platformio-ini", "ele", "[env:uno]\nplatform = atmelavr\nboard = uno\nframework = arduino\n")

# ================================================================ GIS e levantamento

PONTOS_SP = [(-46.6333, -23.5505), (-46.6250, -23.5600)]
texto("gis/pontos.geojson", "application/geo+json", "gis", json.dumps({
    "type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"nome": "GROS"}, "geometry": {"type": "Point", "coordinates": list(PONTOS_SP[0])}}]},
    indent=1) + "\n")
KML = (XML + '<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>GROS corpus</name><Placemark><name>GROS</name>'
       f'<Point><coordinates>{PONTOS_SP[0][0]},{PONTOS_SP[0][1]},0</coordinates></Point></Placemark></Document></kml>\n')
texto("gis/pontos.kml", "application/vnd.google-earth.kml+xml", "gis", KML)
amostra("gis/pontos.kmz", "application/vnd.google-earth.kmz", "gis")(lambda: F.zip_det([("doc.kml", KML.encode())]))
texto("gis/trilha.gpx", "application/gpx+xml", "gis",
      XML + '<gpx version="1.1" creator="GROS corpus" xmlns="http://www.topografix.com/GPX/1/1">'
      + "".join(f'<wpt lat="{y}" lon="{x}"><name>P{i}</name></wpt>' for i, (x, y) in enumerate(PONTOS_SP, 1)) + '</gpx>\n')
texto("gis/pontos.gml", "application/gml+xml", "gis",
      XML + '<ogr:FeatureCollection xmlns:ogr="http://ogr.maptools.org/" xmlns:gml="http://www.opengis.net/gml">'
      '<gml:featureMember><ogr:pontos fid="pontos.0"><ogr:geometryProperty><gml:Point srsName="EPSG:4326">'
      f'<gml:coordinates>{PONTOS_SP[0][0]},{PONTOS_SP[0][1]}</gml:coordinates></gml:Point></ogr:geometryProperty>'
      '<ogr:nome>GROS</ogr:nome></ogr:pontos></gml:featureMember></ogr:FeatureCollection>\n')
amostra("gis/pontos.shp", "application/x-esri-shape", "gis", "acompanha .shx, .dbf e .prj; tipo definido pelo QGIS")(
    lambda: F.shapefile(PONTOS_SP)[0])
amostra("gis/pontos.shx", "application/x-esri-shape", "gis", "o QGIS usa o mesmo tipo para .shp e .shx")(
    lambda: F.shapefile(PONTOS_SP)[1])
amostra("gis/pontos.dbf", "application/vnd.dbf", "gis")(lambda: F.dbf("NOME", ["GROS", "corpus"]))
texto("gis/pontos.prj", "application/x-esri-crs", "gis",
      'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]],PRIMEM["Greenwich",0],'
      'UNIT["degree",0.0174532925199433]]\n', "projeção do shapefile (texto WKT); tipo definido pelo QGIS")


@amostra("gis/pontos.gpkg", "application/geopackage+sqlite3", "gis", "tipo definido pelo QGIS/GDAL; sem ele é SQLite")
def _gpkg():
    import struct
    sql = """
    CREATE TABLE gpkg_spatial_ref_sys (srs_name TEXT NOT NULL, srs_id INTEGER NOT NULL PRIMARY KEY, organization TEXT NOT NULL,
      organization_coordsys_id INTEGER NOT NULL, definition TEXT NOT NULL, description TEXT);
    CREATE TABLE gpkg_contents (table_name TEXT NOT NULL PRIMARY KEY, data_type TEXT NOT NULL, identifier TEXT UNIQUE,
      description TEXT DEFAULT '', last_change DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
      min_x DOUBLE, min_y DOUBLE, max_x DOUBLE, max_y DOUBLE, srs_id INTEGER);
    CREATE TABLE gpkg_geometry_columns (table_name TEXT NOT NULL, column_name TEXT NOT NULL, geometry_type_name TEXT NOT NULL,
      srs_id INTEGER NOT NULL, z TINYINT NOT NULL, m TINYINT NOT NULL, CONSTRAINT pk_geom_cols PRIMARY KEY (table_name, column_name));
    CREATE TABLE pontos (fid INTEGER PRIMARY KEY AUTOINCREMENT, geom POINT, nome TEXT);
    INSERT INTO gpkg_spatial_ref_sys VALUES ('Undefined cartesian SRS', -1, 'NONE', -1, 'undefined', NULL);
    INSERT INTO gpkg_spatial_ref_sys VALUES ('Undefined geographic SRS', 0, 'NONE', 0, 'undefined', NULL);
    INSERT INTO gpkg_spatial_ref_sys VALUES ('WGS 84 geodetic', 4326, 'EPSG', 4326, 'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]],PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]]', NULL);
    INSERT INTO gpkg_geometry_columns VALUES ('pontos', 'geom', 'POINT', 4326, 0, 0);
    """
    x, y = PONTOS_SP[0]
    geom = b"GP" + bytes([0, 0b00000001]) + struct.pack("<i", 4326) + struct.pack("<BIdd", 1, 1, x, y)
    params = [("INSERT INTO gpkg_contents VALUES ('pontos', 'features', 'pontos', '', '2026-11-23T00:00:00.000Z', ?, ?, ?, ?, 4326)",
               (x, y, x, y)),
              ("INSERT INTO pontos (geom, nome) VALUES (?, 'GROS')", (geom,))]
    return F.sqlite_bytes(sql, params, ["PRAGMA application_id = 1196444487", "PRAGMA user_version = 10400"])


amostra("gis/geotiff.tif", "image/tiff", "gis",
        "GeoTIFF tem o mesmo tipo do TIFF comum: abre no Gwenview; QGIS fica no 'Abrir com'")(
    lambda: F.tiff(8, 8, [(33550, 12, 3, __import__("struct").pack("<3d", 0.001, 0.001, 0)),
                          (33922, 12, 6, __import__("struct").pack("<6d", 0, 0, 0, PONTOS_SP[0][0], PONTOS_SP[0][1], 0)),
                          (34735, 3, 16, __import__("struct").pack("<16H", 1, 1, 0, 3, 1024, 0, 1, 2, 1025, 0, 1, 1, 2048, 0, 1, 4326))]))
amostra("gis/nuvem.las", "application/vnd.las", "gis", "o 26.04 não define LAS: vem do gros-arquivos.xml (nome da IANA)")(
    lambda: F.las([(0.0, 0.0, 0.0), (1.0, 0.0, 0.5), (0.0, 1.0, 1.0)]))

fixo("gis/nuvem.laz", "application/vnd.laszip", "gis", "do nuvem.las, comprimido pelo lazrs")
amostra("gis/nuvem.e57", "application/x-e57", "gis", "escrito à mão pela norma ASTM E2807; falta a prova no CloudCompare")(
    lambda: F.e57([(0.0, 0.0, 0.0), (1.0, 0.0, 0.5), (0.0, 1.0, 1.0)]))
amostra("gis/mapa.mbtiles", "application/x-mbtiles", "gis", "um ladrilho")(F.mbtiles)
amostra("gis/S24W047.hgt", "application/x-srtm-hgt", "gis", "SRTM de 3 segundos: o formato só existe com 2,8 MB")(lambda: F.hgt())
amostra("gis/relevo.dem", "application/x-usgs-dem", "gis", "USGS DEM de 1 grau")(lambda: F.dem())

# ================================================================ Dados e ciência


@amostra("dados/banco.sqlite", "application/vnd.sqlite3", "dados")
def _sqlite():
    return F.sqlite_bytes("CREATE TABLE leitura (t REAL, valor REAL); INSERT INTO leitura VALUES (0, 1.5), (1, 2.5);")


texto("dados/despejo.sql", "application/sql", "dados",
      "-- GROS corpus\nCREATE TABLE leitura (t REAL, valor REAL);\nINSERT INTO leitura VALUES (0, 1.5), (1, 2.5);\n")
amostra("dados/medidas.nc", "application/x-netcdf", "dados", "netCDF clássico; o QGIS lê pelo GDAL")(lambda: F.netcdf())
amostra("dados/matriz.mat", "application/x-matlab-data", "dados", "MAT v5; a ação do GROS carrega com load(), sem executar")(lambda: F.mat_v5())
fixo("dados/medidas.h5", "application/x-hdf", "dados", "HDF5; o ViTables abre só para leitura")
texto("dados/caderno.ipynb", "application/x-ipynb+json", "dados", json.dumps({
    "cells": [{"cell_type": "markdown", "id": "gros-1", "metadata": {}, "source": ["# GROS — corpus de teste"]},
              {"cell_type": "code", "id": "gros-2", "metadata": {}, "execution_count": None, "outputs": [], "source": ["print(1 + 1)"]}],
    "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
    "nbformat": 4, "nbformat_minor": 5}, indent=1) + "\n")
texto("dados/analise.R", "text/x-r-source", "dados", "x <- c(1, 2, 3)\nprint(mean(x))\n", "o mesmo nome que o .deb do RStudio usa")
texto("dados/relatorio.Rmd", "text/x-r-markdown", "dados", "---\ntitle: GROS\noutput: html_document\n---\n\n```{r}\nmean(c(1, 2, 3))\n```\n")
texto("dados/relatorio.qmd", "text/x-quarto-markdown", "dados", "---\ntitle: GROS\nformat: html\n---\n\n```{r}\nmean(c(1, 2, 3))\n```\n")
amostra("dados/banco.db", "application/vnd.sqlite3", "dados", "*.db não tem extensão registrada: decide o conteúdo")(lambda: _sqlite())
fixo("dados/tabela.parquet", "application/vnd.apache.parquet", "dados")
fixo("dados/tabela.feather", "application/vnd.apache.arrow.file", "dados")
fixo("dados/tabela.orc", "application/vnd.apache.orc", "dados", "gravado pelo PyArrow do PyPI (o do archive não tem ORC)")
fixo("dados/tabela.sas7bdat", "application/x-sas-data", "dados", "SAS, gravado pelo haven")
baixado("dados/projeto.opj", "application/x-origin-project", "dados", "Origin 8, dos testes do LabPlot",
        "https://raw.githubusercontent.com/KDE/labplot/ec07d501f8d968cdc9213300d2d694e5a6ab927b/tests/import_export/Project/data/origin8_test_workbook.opj",
        "f612b87d53d5cfe92274998de57b245a7e0a69036d9ead1cdf94c39a04286e33", "GPL-2.0+")
fixo("dados/tabela.RData", "application/x-r-data", "dados")
fixo("dados/tabela.rds", "application/x-r-data", "dados")
fixo("dados/tabela.sav", "application/x-spss-sav", "dados", "SPSS, gravado pelo haven")
fixo("dados/tabela.por", "application/x-spss-por", "dados", "SPSS portátil, gravado pelo PSPP")
fixo("dados/tabela.dta", "application/x-stata-dta", "dados", "Stata, gravado pelo haven")
fixo("dados/tabela.xpt", "application/x-sas-xport", "dados", "SAS transporte, gravado pelo haven")


@amostra("dados/projeto.lml", "application/x-labplot", "dados", "projeto vazio do LabPlot")
def _lml():
    import gzip
    return gzip.compress((XML + '<!DOCTYPE LabPlotXML>\n<project version="2.12.1" xmlVersion="16" fileName="" '
                          'modificationTime="2026-11-23 00:00:00:000" author="GROS" name="GROS corpus"/>\n').encode(), mtime=0)


texto("dados/linhas.ndjson", "text/plain", "dados", '{"t": 0, "v": 1.5}\n{"t": 1, "v": 2.5}\n',
      "sem tipo próprio de NDJSON no 26.04: texto puro")

# ================================================================ ROS e robótica

amostra("ros/gravacao.db3", "application/x-rosbag2-sqlite3", "ros", "rosbag2 (sqlite3, esquema 4) com 2 mensagens")(F.rosbag2_db3)
amostra("ros/gravacao.mcap", "application/x-mcap", "ros", "MCAP perfil ros2 com 2 mensagens e resumo")(lambda: F.mcap_ros2())
amostra("ros/gravacao.bag", "application/x-ros-bag", "ros", "bag do ROS 1 (formato 2.0), vazio",
        lacuna="bag do ROS 1: o ROS 2 Lyrical não lê, nem o PlotJuggler; "
               "dois cliques mostram um aviso pedindo para converter para MCAP/rosbag2")(F.rosbag1_vazio)

URDF = (XML + '<robot name="gros_corpus">\n'
        '  <material name="azul"><color rgba="0.16 0.47 0.86 1"/></material>\n'
        '  <link name="base_link">\n    <visual><geometry><box size="0.4 0.3 0.1"/></geometry><material name="azul"/></visual>\n'
        '    <collision><geometry><box size="0.4 0.3 0.1"/></geometry></collision>\n'
        '    <inertial><mass value="2.0"/><inertia ixx="0.02" ixy="0" ixz="0" iyy="0.03" iyz="0" izz="0.04"/></inertial>\n'
        '  </link>\n  <link name="roda">\n    <visual><geometry><cylinder radius="0.05" length="0.03"/></geometry></visual>\n'
        '    <inertial><mass value="0.2"/><inertia ixx="0.0001" ixy="0" ixz="0" iyy="0.0001" iyz="0" izz="0.0002"/></inertial>\n'
        '  </link>\n  <joint name="eixo" type="continuous">\n    <parent link="base_link"/><child link="roda"/>\n'
        '    <origin xyz="0.15 0.17 0" rpy="1.5708 0 0"/><axis xyz="0 0 1"/>\n  </joint>\n</robot>\n')
texto("ros/robo.urdf", "application/x-urdf+xml", "ros", URDF)
texto("ros/robo.urdf.xacro", "application/x-xacro+xml", "ros",
      XML + '<robot name="gros_xacro" xmlns:xacro="http://www.ros.org/wiki/xacro">\n'
      '  <xacro:property name="lado" value="0.3"/>\n'
      '  <xacro:macro name="caixa" params="nome">\n    <link name="${nome}">\n'
      '      <visual><geometry><box size="${lado} ${lado} ${lado/3}"/></geometry></visual>\n    </link>\n  </xacro:macro>\n'
      '  <xacro:caixa nome="base_link"/>\n  <xacro:caixa nome="tampa"/>\n'
      '  <joint name="fixa" type="fixed"><parent link="base_link"/><child link="tampa"/>'
      '<origin xyz="0 0 ${lado/3}"/></joint>\n</robot>\n')
MUNDO = (XML + '<sdf version="1.9">\n  <world name="corpus">\n'
         '    <light name="sol" type="directional"><direction>-0.5 0.1 -0.9</direction></light>\n'
         '    <model name="chao"><static>true</static><link name="l">\n'
         '      <collision name="c"><geometry><plane><normal>0 0 1</normal><size>10 10</size></plane></geometry></collision>\n'
         '      <visual name="v"><geometry><plane><normal>0 0 1</normal><size>10 10</size></plane></geometry></visual>\n'
         '    </link></model>\n    <model name="caixa"><pose>0 0 0.5 0 0 0</pose><link name="l">\n'
         '      <collision name="c"><geometry><box><size>1 1 1</size></box></geometry></collision>\n'
         '      <visual name="v"><geometry><box><size>1 1 1</size></box></geometry></visual>\n'
         '    </link></model>\n  </world>\n</sdf>\n')
texto("ros/mundo.sdf", "application/x-sdf+xml", "ros", MUNDO,
      "abre no Kate: um SDF pode carregar plugin .so; o Gazebo fica no botão direito e no 'Abrir com'")
texto("ros/arena.world", "application/x-sdf+xml", "ros", MUNDO.replace('name="corpus"', 'name="arena"'),
      ".world é SDF por dentro (o mesmo tipo)")
texto("ros/visao.rviz", "application/x-rviz", "ros",
      "Panels:\n  - Class: rviz_common/Displays\n    Name: Displays\nVisualization Manager:\n  Class: \"\"\n  Displays:\n"
      "    - Class: rviz_default_plugins/Grid\n      Name: Grid\n      Enabled: true\n"
      "    - Class: rviz_default_plugins/TF\n      Name: TF\n      Enabled: true\n"
      "  Global Options:\n    Fixed Frame: map\n  Tools:\n    - Class: rviz_default_plugins/MoveCamera\n"
      "  Views:\n    Current:\n      Class: rviz_default_plugins/Orbit\n      Distance: 5\n")
texto("ros/teste.launch.py", "text/x-ros2-launch-python", "ros",
      '"""GROS corpus: launch de teste (só escreve uma mensagem e termina)."""\n'
      "from launch import LaunchDescription\nfrom launch.actions import LogInfo\n\n\n"
      "def generate_launch_description():\n    return LaunchDescription([LogInfo(msg='GROS corpus: launch.py ok')])\n")
texto("ros/teste.launch.xml", "application/x-ros2-launch+xml", "ros",
      '<launch>\n  <log message="GROS corpus: launch.xml ok"/>\n</launch>\n')
texto("ros/teste.launch.yaml", "application/x-ros2-launch+yaml", "ros", "launch:\n  - log:\n      message: \"GROS corpus: launch.yaml ok\"\n")
texto("ros/parametros.yaml", "application/yaml", "ros",
      "/**:\n  ros__parameters:\n    velocidade_max: 0.5\n    frequencia_hz: 20\n", "parâmetros de nó: é YAML comum")
amostra("ros/mapa.pgm", "image/x-portable-graymap", "ros", "mapa do Nav2 (20 x 20)")(lambda: F.pgm_mapa())
texto("ros/mapa.yaml", "application/yaml", "ros",
      "image: mapa.pgm\nmode: trinary\nresolution: 0.05\norigin: [-0.5, -0.5, 0.0]\nnegate: 0\n"
      "occupied_thresh: 0.65\nfree_thresh: 0.25\n", "metadados do mapa: YAML comum")
texto("ros/nuvem.pcd", "application/x-pcd", "ros",
      "# .PCD v0.7 - Point Cloud Data file format\nVERSION 0.7\nFIELDS x y z\nSIZE 4 4 4\nTYPE F F F\nCOUNT 1 1 1\n"
      "WIDTH 4\nHEIGHT 1\nVIEWPOINT 0 0 0 1 0 0 0\nPOINTS 4\nDATA ascii\n0 0 0\n1 0 0\n0 1 0\n0 0 1\n",
      "*.pcd também é Kodak Photo CD no shared-mime-info: o gros-ros.xml ganha pelo peso do glob")
texto("ros/arvore.xml", "application/xml", "ros",
      '<root BTCPP_format="4">\n  <BehaviorTree ID="Principal">\n    <Sequence>\n      <AlwaysSuccess/>\n'
      '    </Sequence>\n  </BehaviorTree>\n</root>\n', "árvore de comportamento (BehaviorTree.CPP): XML comum")


# ================================================================ geração

def caminho_fixo(arquivo: str) -> Path:
    """O arquivo guardado: ele mesmo ou, se passou de LIMITE_FIXO, comprimido em arquivo.xz."""
    comprimido = FIXOS / (arquivo + ".xz")
    return comprimido if comprimido.exists() else FIXOS / arquivo


def ler_fixo(arquivo: str) -> bytes:
    caminho = caminho_fixo(arquivo)
    if not caminho.exists():
        raise FileNotFoundError(f"{caminho} não existe: rode 'python3 mime/corpus.py fixos' na forja")
    b = caminho.read_bytes()
    return b if caminho.name == Path(arquivo).name else lzma.decompress(b)


def pastas_de_fora() -> list[Path]:
    """Onde o "corpus.py baixar" guarda: root para todos, usuário para ele."""
    casa = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return [Path("/var/cache/gros/corpus-de-fora"), casa / "gros/corpus-de-fora"]


def ler_de_fora(arquivo: str) -> bytes:
    soma = DE_FORA[arquivo][1]
    for pasta in pastas_de_fora():
        p = pasta / soma
        if p.is_file() and hashlib.sha256(b := p.read_bytes()).hexdigest() == soma:
            return b
    raise FileNotFoundError("grande demais para o pacote; com internet: python3 /usr/lib/gros/mime/corpus.py baixar")


def buscar(url: str, soma: str) -> bytes:
    """Baixa e confere. O sha256 diferente é erro: o arquivo não é o que foi revisado."""
    from urllib.parse import quote
    from urllib.request import Request, urlopen
    with urlopen(Request(quote(url, safe=":/"), headers={"User-Agent": "corpus"}), timeout=60) as r:
        b = r.read(64 << 20)
    if hashlib.sha256(b).hexdigest() != soma:
        raise ValueError(f"o sha256 de {url} não confere")
    return b


def baixar() -> int:
    pasta = pastas_de_fora()[0 if hasattr(os, "geteuid") and os.geteuid() == 0 else 1]
    pasta.mkdir(parents=True, exist_ok=True)
    falhas = 0
    for arquivo, (url, soma, licenca) in DE_FORA.items():
        try:
            ler_de_fora(arquivo)
        except FileNotFoundError:
            try:
                (pasta / soma).write_bytes(buscar(url, soma))
            except (OSError, ValueError) as e:
                print(f"corpus: {arquivo}: {e}", file=sys.stderr)
                falhas += 1
                continue
        print(f"corpus: {arquivo} pronto ({licenca})")
    return 1 if falhas else 0


def conteudo(a: Amostra) -> bytes:
    return ler_fixo(a.arquivo) if a.gerar is None else a.gerar()


def gerar(destino: Path, so: list[str] | None = None, faltaram: list[str] | None = None) -> list[Path]:
    """Escreve o corpus em destino. Um fixo que não existe é
    pulado com aviso, em vez de derrubar tudo; o nome vai para `faltaram`, se a lista for passada."""
    destino = Path(destino)
    feitos = []
    for a in AMOSTRAS:
        if so and a.arquivo not in so:
            continue
        try:
            dados = conteudo(a)
        except FileNotFoundError as e:
            print(f"corpus: aviso: {a.arquivo} pulado ({e})", file=sys.stderr)
            if faltaram is not None:
                faltaram.append(a.arquivo)
            continue
        p = destino / a.arquivo
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(dados)
        feitos.append(p)
    return feitos


def por_arquivo() -> dict[str, Amostra]:
    return {a.arquivo: a for a in AMOSTRAS}


# ---------------------------------------------------------------- fixos (feitos com ferramentas, na forja)

RECEITAS_FIXOS = {
    # arquivo: (comando, ...) — {saida} é o caminho final; {png} uma imagem 64x64 de entrada; {corpus} a pasta com as
    # amostras feitas por código; {receitas} o mime/receitas.py (o que não cabe num comando só)
    "imagem/foto.avif": [["magick", "{png}", "-quality", "50", "{saida}"]],
    "imagem/foto.heic": [["heif-enc", "-q", "50", "-o", "{saida}", "{png}"]],
    "imagem/foto.jxl": [["cjxl", "-q", "80", "{png}", "{saida}"]],
    "audio/silencio.ogg": [["ffmpeg", "-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono", "-t", "0.2", "-c:a", "libvorbis",
                            "-q:a", "0", "{saida}"]],
    "audio/silencio.m4a": [["ffmpeg", "-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono", "-t", "0.2", "-c:a", "aac", "-b:a", "16k", "{saida}"]],
    "audio/silencio.wma": [["ffmpeg", "-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono", "-t", "0.2", "-c:a", "wmav2", "-b:a", "32k", "{saida}"]],
    "video/cor.mp4": [["ffmpeg", "-f", "lavfi", "-i", "testsrc=size=64x48:rate=10", "-t", "0.5", "-c:v", "libx264",
                       "-pix_fmt", "yuv420p", "-preset", "veryslow", "-crf", "35", "{saida}"]],
    "video/cor.webm": [["ffmpeg", "-f", "lavfi", "-i", "testsrc=size=64x48:rate=10", "-t", "0.5", "-c:v", "libvpx-vp9",
                        "-crf", "50", "-b:v", "0", "{saida}"]],
    "video/cor.mov": [["ffmpeg", "-f", "lavfi", "-i", "testsrc=size=64x48:rate=10", "-t", "0.5", "-c:v", "libx264",
                       "-pix_fmt", "yuv420p", "-crf", "35", "{saida}"]],
    "video/cor.ogv": [["ffmpeg", "-f", "lavfi", "-i", "testsrc=size=64x48:rate=10", "-t", "0.5", "-c:v", "libtheora",
                       "-q:v", "1", "{saida}"]],
    "video/cor.mpg": [["ffmpeg", "-f", "lavfi", "-i", "testsrc=size=64x48:rate=25", "-t", "0.2", "-c:v", "mpeg1video",
                       "-q:v", "20", "-f", "mpeg", "{saida}"]],
    "video/cor.wmv": [["ffmpeg", "-f", "lavfi", "-i", "testsrc=size=64x48:rate=10", "-t", "0.5", "-c:v", "wmv2",
                       "-q:v", "20", "{saida}"]],
    "compactados/disco.qcow2": [["qemu-img", "create", "-q", "-f", "qcow2", "-o", "cluster_size=512", "{saida}", "1M"]],
    "compactados/disco.vdi": [["qemu-img", "create", "-q", "-f", "vdi", "{saida}", "1M"]],
    "compactados/disco.vhd": [["qemu-img", "create", "-q", "-f", "vpc", "{saida}", "1M"]],
    "audio/silencio.aac": [["ffmpeg", "-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono", "-t", "0.2", "-c:a", "aac", "-b:a", "16k", "{saida}"]],
    "video/cor.flv": [["ffmpeg", "-f", "lavfi", "-i", "testsrc=size=64x48:rate=10", "-t", "0.5", "-c:v", "flv1", "-q:v", "20", "{saida}"]],
    "video/cor.ts": [["ffmpeg", "-f", "lavfi", "-i", "testsrc=size=64x48:rate=10", "-t", "0.5", "-c:v", "libx264",
                      "-pix_fmt", "yuv420p", "-crf", "35", "{saida}"]],
    "video/cor.3gp": [["ffmpeg", "-f", "lavfi", "-i", "testsrc=size=176x144:rate=10", "-t", "0.5", "-c:v", "h263", "-q:v", "20", "{saida}"]],
    "video/cor.m4v": [["ffmpeg", "-f", "lavfi", "-i", "testsrc=size=64x48:rate=10", "-t", "0.5", "-c:v", "libx264",
                       "-pix_fmt", "yuv420p", "-crf", "35", "{saida}"]],
    "documentos/exemplo.doc": [["{receitas}", "office", "{corpus}/documentos/exemplo.docx", "{saida}"]],
    "documentos/exemplo.xls": [["{receitas}", "office", "{corpus}/documentos/exemplo.xlsx", "{saida}"]],
    "documentos/exemplo.ppt": [["{receitas}", "office", "{corpus}/documentos/exemplo.pptx", "{saida}"]],
    "documentos/fonte.otf": [["{receitas}", "otf", "{saida}"]],
    "documentos/livro.mobi": [["ebook-convert", "{corpus}/documentos/livro.fb2", "{saida}"]],
    "documentos/livro.azw3": [["ebook-convert", "{corpus}/documentos/livro.fb2", "{saida}"]],
    "documentos/ajuda.chm": [["{receitas}", "chm", "{saida}"]],
    "compactados/programa.apk": [["{receitas}", "apk", "{saida}"]],
    "cad/cena.usdc": [["{receitas}", "usdc", "{corpus}/cad/cena.usda", "{saida}"]],
    "cad/peca.blend": [["{receitas}", "blend", "{saida}"]],
    "gis/nuvem.laz": [["{receitas}", "laz", "{corpus}/gis/nuvem.las", "{saida}"]],
    "dados/tabela.orc": [["{receitas}", "orc", "{saida}"]],
    "dados/tabela.sas7bdat": [["{receitas}", "r", "haven::write_sas(tabela, saida)", "{saida}"]],
    "documentos/certificado.p12": [["openssl", "pkcs12", "-export", "-nokeys", "-in", "{corpus}/documentos/certificado.crt",
                                    "-passout", "pass:gros", "-out", "{saida}"]],
    "compactados/exemplo.rpm": [["{receitas}", "rpm", "{saida}"]],
    "compactados/instalador.msi": [["{receitas}", "msi", "{saida}"]],
    "cad/peca.fbx": [["assimp", "export", "{corpus}/cad/peca.stl", "{saida}"]],
    "eletronica/ondas.fst": [["vcd2fst", "{corpus}/eletronica/ondas.vcd", "{saida}"]],
    "eletronica/ondas.ghw": [["{receitas}", "ghw", "{saida}"]],
    "dados/tabela.parquet": [["{receitas}", "parquet", "{saida}"]],
    "dados/tabela.feather": [["{receitas}", "feather", "{saida}"]],
    "dados/tabela.RData": [["{receitas}", "r", "save(tabela, file=saida)", "{saida}"]],
    "dados/tabela.rds": [["{receitas}", "r", "saveRDS(tabela, saida)", "{saida}"]],
    "dados/tabela.sav": [["{receitas}", "r", "haven::write_sav(tabela, saida)", "{saida}"]],
    "dados/tabela.dta": [["{receitas}", "r", "haven::write_dta(tabela, saida)", "{saida}"]],
    "dados/tabela.xpt": [["{receitas}", "r", "haven::write_xpt(tabela, saida)", "{saida}"]],
    "dados/tabela.por": [["{receitas}", "por", "{saida}"]],
    "dados/medidas.h5": [["python3", "-c",
                          "import h5py,sys; f=h5py.File(sys.argv[1],'w',libver='earliest',track_order=False);"
                          "f.create_dataset('temperatura', data=[21.5, 22.0, 22.5]); f.close()", "{saida}"]],
}

RECEITAS_FIXOS.update({a: [["{receitas}", "baixar", url, soma, "{saida}"]] for a, (url, soma, _) in BAIXADOS.items()})


def fazer_fixos(so_faltando: bool = False) -> int:
    """Refaz mime/fixos/ com as ferramentas do sistema (forja). Grava versões e sha256 em LEIA-ME.md.
    so_faltando: mantém os que já existem (os bytes deles mudam a cada rodada: UUID e data)."""
    if not NO_REPO:
        print("fixos: rode de dentro do repositório gros-os (mime/corpus.py)", file=sys.stderr)
        return 2
    import shutil
    import subprocess
    import tempfile
    pedidos = {a: c for a, c in RECEITAS_FIXOS.items() if not (so_faltando and caminho_fixo(a).exists())}
    faltam = sorted({c[0][0] for c in pedidos.values() if c[0][0] != "{receitas}" and not shutil.which(c[0][0])})
    if faltam:
        print("faltam ferramentas:", ", ".join(faltam), file=sys.stderr)
        return 1
    falhas = []
    with tempfile.TemporaryDirectory() as tmp:
        entrada = Path(tmp) / "entrada.png"
        entrada.write_bytes(F.png(64, 64))
        gerar(Path(tmp) / "corpus", [a.arquivo for a in AMOSTRAS if a.gerar is not None])
        for arquivo, comandos in pedidos.items():
            saida = FIXOS / arquivo
            saida.parent.mkdir(parents=True, exist_ok=True)
            saida.unlink(missing_ok=True)
            (FIXOS / (arquivo + ".xz")).unlink(missing_ok=True)
            ok = True
            for c in comandos:
                cmd = [x.format(saida=str(saida), png=str(entrada), corpus=f"{tmp}/corpus", receitas=str(AQUI / "receitas.py")) for x in c]
                if c[0] == "{receitas}":
                    cmd.insert(0, sys.executable)
                if cmd[0] == "ffmpeg":           # globais no começo; as de saída logo antes do arquivo de saída
                    cmd[1:1] = ["-hide_banner", "-loglevel", "error", "-nostdin", "-y"]
                    cmd[-1:-1] = ["-map_metadata", "-1", "-fflags", "+bitexact", "-flags", "+bitexact"]
                ok = ok and subprocess.run(cmd).returncode == 0
            if ok and saida.is_file() and saida.stat().st_size:
                print(f"fixo: {arquivo} ({saida.stat().st_size} bytes)")
                if saida.stat().st_size >= LIMITE_FIXO:
                    (FIXOS / (arquivo + ".xz")).write_bytes(lzma.compress(saida.read_bytes(), preset=9 | lzma.PRESET_EXTREME))
                    saida.unlink()
            else:                                # segue até o fim: uma rodada mostra todas as receitas quebradas
                falhas.append(arquivo)
    if falhas:
        print("fixos: receita falhou em:", ", ".join(falhas), file=sys.stderr)
        return 1
    versoes = []
    for prog, arg in (("ffmpeg", ["-version"]), ("magick", ["-version"]), ("heif-enc", ["--version"]),
                      ("cjxl", ["--version"]), ("qemu-img", ["--version"]), ("soffice", ["--version"]), ("assimp", ["version"]),
                      ("gdal_translate", ["--version"]), ("Rscript", ["--version"]), ("pspp", ["--version"]), ("ghdl", ["--version"]),
                      ("ebook-convert", ["--version"]), ("blender", ["--version"])):
        if not shutil.which(prog):
            continue
        r = subprocess.run([prog, *arg], capture_output=True, text=True)
        versoes.append(f"- `{prog}`: {(r.stdout or r.stderr).strip().splitlines()[0]}")
    r = subprocess.run(["python3", "-c", "import h5py; print(h5py.version.info.splitlines()[0], h5py.version.hdf5_version)"],
                       capture_output=True, text=True)
    versoes.append(f"- `h5py`: {r.stdout.strip()}")
    linhas = ["# mime/fixos — arquivos do corpus feitos com codificadores de verdade", "",
              "Gerados por `python3 mime/corpus.py fixos` num Ubuntu 26.04 (forja ou máquina da CI). Não edite à mão: refaça com o comando.",
              "O teste confere o sha256 de cada um e os limites (< 50 KB cada, < 2 MB no total).",
              "O que passa de 50 KB fica comprimido (nome.xz) e volta ao normal ao gerar o corpus; o sha256 é o do arquivo guardado.", "",
              "Ferramentas usadas:", "", *versoes, "", "| Arquivo | Bytes | sha256 |", "|---|---|---|"]
    for arquivo in sorted(RECEITAS_FIXOS):
        b = caminho_fixo(arquivo).read_bytes()
        linhas.append(f"| `{arquivo}` | {len(b)} | `{hashlib.sha256(b).hexdigest()}` |")
    linhas += ["", "Estes vêm de outros projetos livres, porque nenhum programa livre grava o formato:", "",
               "| Arquivo | Licença | De onde (o sha256 do original está em `mime/corpus.py`) |", "|---|---|---|",
               *(f"| `{a}` | {licenca} | {url} |" for a, (url, _, licenca) in sorted(BAIXADOS.items()))]
    (FIXOS / "LEIA-ME.md").write_text("\n".join(linhas) + "\n", encoding="utf-8")
    return 0


def somas_fixos() -> dict[str, str]:
    """sha256 registrados no LEIA-ME.md dos fixos."""
    somas = {}
    leia = FIXOS / "LEIA-ME.md"
    if leia.exists():
        for linha in leia.read_text(encoding="utf-8").splitlines():
            partes = [p.strip().strip("`") for p in linha.split("|")]
            if len(partes) == 5 and len(partes[3]) == 64:
                somas[partes[1]] = partes[3]
    return somas


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="corpus de arquivos de teste do GROS")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gerar", help="escreve o corpus num diretório")
    g.add_argument("destino", type=Path)
    g.add_argument("--grupo", choices=sorted(GRUPOS), help="só um grupo da 8.3 (ex.: ros)")
    sub.add_parser("baixar", help="traz os exemplos grandes demais para o pacote")
    sub.add_parser("listar", help="lista arquivo, tipo esperado e grupo")
    f = sub.add_parser("fixos", help="refaz mime/fixos/ (as ferramentas estão no tests/corpus-chroot.sh)")
    f.add_argument("--faltando", action="store_true", help="só os que ainda não existem")
    a = ap.parse_args(argv)
    if a.cmd == "gerar":
        faltaram: list[str] = []
        feitos = gerar(a.destino, [am.arquivo for am in AMOSTRAS if am.grupo == a.grupo] if a.grupo else None, faltaram)
        total = sum(p.stat().st_size for p in feitos)
        print(f"corpus: {len(feitos)} arquivos, {total / 1024:.0f} KiB em {a.destino}"
              + (f" ({len(faltaram)} pulado(s))" if faltaram else ""))
        return 0
    if a.cmd == "baixar":
        return baixar()
    if a.cmd == "listar":
        for am in AMOSTRAS:
            print(f"{am.arquivo:38s} {am.mime:62s} {GRUPOS[am.grupo]}")
        return 0
    if a.cmd == "fixos":
        return fazer_fixos(a.faltando)
    return 2


if __name__ == "__main__":
    sys.exit(main())
