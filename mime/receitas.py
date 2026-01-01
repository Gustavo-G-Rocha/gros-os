#!/usr/bin/env python3
"""Receitas dos fixos do corpus que não cabem num comando só (chamadas por mime/corpus.py fixos, na forja).

    python3 mime/receitas.py <receita> [argumentos] SAIDA
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

COLUNAS = {"tempo": [0.0, 0.5, 1.0], "valor": [1.5, 2.5, 3.5]}


def rodar(*argv, **kw):
    subprocess.run([str(a) for a in argv], check=True, stdin=subprocess.DEVNULL, timeout=180, **kw)


def office(tmp: Path, entrada: str, saida: Path):
    ext = saida.suffix[1:]
    rodar("soffice", "--headless", "--norestore", f"-env:UserInstallation=file://{tmp}/perfil", "--convert-to", ext, "--outdir", tmp / "s",
          entrada, stdout=subprocess.DEVNULL)
    shutil.copyfile(tmp / "s" / (Path(entrada).stem + "." + ext), saida)


def otf(tmp: Path, saida: Path):
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.t2CharStringPen import T2CharStringPen

    def caixa(largura: int):
        c = T2CharStringPen(largura, None)
        c.moveTo((100, 0)), c.lineTo((largura - 100, 0)), c.lineTo((largura - 100, 700)), c.lineTo((100, 700)), c.closePath()
        return c.getCharString()
    f = FontBuilder(1000, isTTF=False)
    f.setupGlyphOrder([".notdef", "space", "G"])
    f.setupCharacterMap({32: "space", 71: "G"})
    f.setupCFF("GROSCorpus", {"FullName": "GROS Corpus"}, {n: caixa(600) for n in (".notdef", "space", "G")}, {})
    f.setupHorizontalMetrics({n: (600, 100) for n in (".notdef", "space", "G")})
    f.setupHorizontalHeader(ascent=800, descent=-200)
    f.setupNameTable({"familyName": "GROS Corpus", "styleName": "Regular"})
    f.setupOS2(sTypoAscender=800, usWinAscent=800, usWinDescent=200)
    f.setupPost()
    f.font["head"].created = f.font["head"].modified = 3878236800
    f.font.recalcTimestamp = False
    f.save(str(saida))


def rpm(tmp: Path, saida: Path):
    (tmp / "p.spec").write_text("Name: gros-corpus-exemplo\nVersion: 0.0.1\nRelease: 1\nSummary: exemplo do corpus do GROS\nLicense: MIT\n"
                                "BuildArch: noarch\n%description\nSó existe para testar a associação de arquivos .rpm.\n"
                                "%install\nmkdir -p %{buildroot}/usr/share/gros-corpus\necho corpus > %{buildroot}/usr/share/gros-corpus/leia-me\n"
                                "%files\n/usr/share/gros-corpus/leia-me\n", encoding="utf-8")
    rodar("rpmbuild", "-bb", "--quiet", "--define", f"_topdir {tmp}/rpm", "--define", "_buildhost gros", tmp / "p.spec")
    shutil.copyfile(next((tmp / "rpm").rglob("*.rpm")), saida)


def msi(tmp: Path, saida: Path):
    (tmp / "leia-me.txt").write_text("corpus\n")
    (tmp / "p.wxs").write_text("""<?xml version="1.0" encoding="utf-8"?>
<Wix xmlns="http://schemas.microsoft.com/wix/2006/wi">
<Product Id="4752D0E5-0000-4000-8000-00000000A001" UpgradeCode="4752D0E5-0000-4000-8000-00000000A002" Name="GROS corpus"
 Version="0.0.1" Manufacturer="GROS" Language="1033"><Package InstallerVersion="200" Compressed="yes"/><Media Id="1" Cabinet="a.cab" EmbedCab="yes"/>
<Directory Id="TARGETDIR" Name="SourceDir"><Directory Id="ProgramFilesFolder"><Directory Id="INSTALLDIR" Name="GROS corpus">
<Component Id="C1" Guid="4752D0E5-0000-4000-8000-00000000A003"><File Id="F1" Name="leia-me.txt" Source="leia-me.txt" KeyPath="yes"/></Component>
</Directory></Directory></Directory><Feature Id="Tudo" Level="1"><ComponentRef Id="C1"/></Feature></Product></Wix>
""")
    rodar("wixl", "-o", saida, "p.wxs", cwd=tmp)


def ghw(tmp: Path, saida: Path):
    (tmp / "t.vhdl").write_text("library ieee;\nuse ieee.std_logic_1164.all;\nentity t is end entity;\narchitecture a of t is\n"
                                "  signal clk : std_logic := '0';\nbegin\n  clk <= not clk after 5 ns;\nend architecture;\n")
    rodar("ghdl", "-a", "t.vhdl", cwd=tmp)
    rodar("ghdl", "-e", "t", cwd=tmp)
    rodar("ghdl", "-r", "t", "--stop-time=20ns", "--wave=t.ghw", cwd=tmp)
    shutil.copyfile(tmp / "t.ghw", saida)


def _arrow(formato: str):
    def f(tmp: Path, saida: Path):
        import pyarrow as pa
        t = pa.table(COLUNAS)
        if formato == "parquet":
            import pyarrow.parquet
            pa.parquet.write_table(t, saida)
        else:
            import pyarrow.feather
            pa.feather.write_feather(t, str(saida))
    return f


def r(tmp: Path, codigo: str, saida: Path):
    dados = ", ".join(f"{k}=c({', '.join(map(str, v))})" for k, v in COLUNAS.items())
    rodar("Rscript", "-e", f"saida <- commandArgs(TRUE)[1]; tabela <- data.frame({dados}); {codigo}", saida)


def por(tmp: Path, saida: Path):
    linhas = "\n".join(f"{a} {b}" for a, b in zip(*COLUNAS.values()))
    (tmp / "p.sps").write_text(f"DATA LIST FREE / tempo valor.\nBEGIN DATA\n{linhas}\nEND DATA.\nEXPORT OUTFILE='p.por'.\n")
    rodar("pspp", "-o", tmp / "saida.txt", "p.sps", cwd=tmp)
    shutil.copyfile(tmp / "p.por", saida)


RECEITAS = {"office": office, "otf": otf, "rpm": rpm, "msi": msi, "ghw": ghw, "r": r, "por": por,
            "parquet": _arrow("parquet"), "feather": _arrow("feather")}


if __name__ == "__main__":
    nome, *args = sys.argv[1:]
    with tempfile.TemporaryDirectory() as d:
        RECEITAS[nome](Path(d), *args[:-1], Path(args[-1]).resolve())
