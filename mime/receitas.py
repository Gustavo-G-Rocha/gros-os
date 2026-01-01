#!/usr/bin/env python3
"""Receitas dos fixos do corpus que não cabem num comando só (chamadas por mime/corpus.py fixos, numa máquina com as ferramentas).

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


def chm(tmp: Path, saida: Path):
    (tmp / "indice.html").write_text("<html><head><title>GROS corpus</title></head><body><h1>GROS corpus</h1><p>Ajuda de teste.</p></body></html>\n")
    (tmp / "indice.hhc").write_text('<html><body><ul><li><object type="text/sitemap"><param name="Name" value="GROS corpus">'
                                    '<param name="Local" value="indice.html"></object></li></ul></body></html>\n')
    (tmp / "p.hhp").write_text("[OPTIONS]\nCompatibility=1.1 or later\nCompiled file=p.chm\nContents file=indice.hhc\n"
                               "Default topic=indice.html\nTitle=GROS corpus\n\n[FILES]\nindice.html\n")
    rodar(next(iter(sorted(Path("/usr/bin").glob("chmcmd*")))), "p.hhp", cwd=tmp)
    shutil.copyfile(tmp / "p.chm", saida)


def apk(tmp: Path, saida: Path):
    (tmp / "AndroidManifest.xml").write_text('''<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="org.gros.corpus" android:versionCode="1" android:versionName="1.0">
<uses-sdk android:minSdkVersion="21" android:targetSdkVersion="23"/><application android:label="GROS corpus" android:hasCode="false"/></manifest>
''')
    rodar("aapt", "package", "-f", "-M", "AndroidManifest.xml", "-I", next(iter(sorted(Path("/usr").rglob("framework-res.apk")))),
          "-F", "p.apk", cwd=tmp)
    shutil.copyfile(tmp / "p.apk", saida)


def blend(tmp: Path, saida: Path):
    (tmp / "p.py").write_text("import bpy, sys\nm = bpy.data.meshes.new('Peca')\n"
                              "m.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)], [], [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)])\n"
                              "o = bpy.data.objects.new('Peca', m)\nc = bpy.data.scenes.new('GROS corpus')\nc.collection.objects.link(o)\n"
                              "bpy.data.libraries.write(sys.argv[-1], {c}, compress=False)\n")
    rodar("blender", "-b", "--factory-startup", "--python-exit-code", "1", "-P", tmp / "p.py", "--", saida)


def com_pypi(tmp: Path, codigo: str, *args, pacote: str, soma: str):
    """Roda código com uma biblioteca do PyPI presa por versão e sha256, num ambiente que some no fim."""
    rodar(sys.executable, "-m", "venv", "--system-site-packages", tmp / "v")
    (tmp / "r.txt").write_text(f"{pacote} --hash=sha256:{soma}\n")
    rodar(tmp / "v/bin/pip", "install", "-q", "--no-deps", "--ignore-installed", "--only-binary", ":all:", "--require-hashes", "-r", tmp / "r.txt")
    rodar(tmp / "v/bin/python", "-c", codigo, *args)


def usdc(tmp: Path, entrada: str, saida: Path):
    com_pypi(tmp, "import sys; from pxr import Usd; assert Usd.Stage.Open(sys.argv[1]).Export(sys.argv[2])", entrada, saida,
             pacote="usd-core==26.11", soma="c3684b90075c56f986e96860142ee586092ba202a12a2b70512c5a05b0ea1af1")


def laz(tmp: Path, entrada: str, saida: Path):
    com_pypi(tmp, "import sys, laspy; laspy.read(sys.argv[1]).write(sys.argv[2])", entrada, saida,
             pacote="lazrs==0.9.0", soma="c49e85067aed01dbc1ab055692ba8e8afc9cdcecb60864546c552ad9e15b4f9a")


def orc(tmp: Path, saida: Path):
    # a mesma versão e o mesmo sha256 do packages/gros-pydata, que é quem lê ORC no GROS
    com_pypi(tmp, f"import sys, pyarrow as pa, pyarrow.orc as o; o.write_table(pa.table({COLUNAS!r}), sys.argv[1])", saida,
             pacote="pyarrow==27.0.0", soma="074845e705ba9f56a4ddbdd602a4e94ec55bce4c2c1055ac59112dfd43e76927")


def baixar(tmp: Path, url: str, soma: str, saida: Path):
    from corpus import buscar
    saida.write_bytes(buscar(url, soma))


RECEITAS = {"office": office, "otf": otf, "rpm": rpm, "msi": msi, "ghw": ghw, "r": r, "por": por,
            "parquet": _arrow("parquet"), "feather": _arrow("feather"),
            "chm": chm, "apk": apk, "blend": blend, "usdc": usdc, "laz": laz, "orc": orc, "baixar": baixar}


if __name__ == "__main__":
    nome, *args = sys.argv[1:]
    with tempfile.TemporaryDirectory() as d:
        RECEITAS[nome](Path(d), *args[:-1], Path(args[-1]).resolve())
