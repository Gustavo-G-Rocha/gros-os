#!/usr/bin/env python3
"""Monta a galeria da identidade visual para o Gustavo aprovar (plano 6.8): docs/evidencias/galeria/.

Junta três tipos de imagem, e o LEIA-ME diz qual é qual:
  captura   tela desenhada pelo programa de verdade (Plymouth, SDDM, GRUB) — tests/identidade-chroot.sh
  render    o arquivo do pacote desenhado pelo Qt (splash, slides do instalador) — aqui, com PyQt6
  arquivo   o próprio asset gerado (logo, papel de parede) ou um ESQUEMA (layout do painel)

Uso: python3 theme/galeria.py --capturas build/capturas [--saida docs/evidencias/galeria]
Precisa de: rsvg-convert, ImageMagick (convert); PyQt6 (python3-pyqt6.qtquick) para splash e instalador.
"""
from __future__ import annotations

import argparse
import base64
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "theme"))
import gerar  # noqa: E402
import identidade  # noqa: E402
import parede  # noqa: E402

LIMITE = 300 * 1024
R = "raiz/usr/share"


def rodar(*cmd):
    subprocess.run([str(c) for c in cmd], check=True)


def caber(png: Path, largura: int = 960) -> None:
    """Reduz até ficar abaixo de 300 KB (largura máx. e, se precisar, menos cores)."""
    rodar("convert", png, "-resize", f"{largura}x>", "-strip", "-define", "png:compression-level=9", png)
    for cores in (256, 128, 64):
        if png.stat().st_size < LIMITE:
            return
        rodar("convert", png, "-colors", cores, "-strip", "-define", "png:compression-level=9", png)
    if png.stat().st_size >= LIMITE:
        raise SystemExit(f"{png.name} continua acima de 300 KB")


def svg_png(svg: Path, png: Path, w: int, h: int | None = None) -> None:
    identidade.rasterizar(svg, png, w, h)


def data_uri(img: Path) -> str:
    return f"data:image/{'jpeg' if img.suffix == '.jpg' else 'png'};base64," + base64.b64encode(img.read_bytes()).decode()


def render_qml(qml: Path, png: Path, w: int, h: int, props: dict | None = None, importar: Path | None = None) -> bool:
    """Desenha um QML com o Qt (sem tela: plataforma offscreen). Devolve False se não houver PyQt6."""
    codigo = f"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QUICK_BACKEND"] = "software"
from PyQt6.QtCore import QUrl, QTimer, QEventLoop
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQuick import QQuickView
app = QGuiApplication(sys.argv[:1])
v = QQuickView()
v.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
v.resize({w}, {h})
if {str(importar)!r} != "None":
    v.engine().addImportPath({str(importar)!r})
v.setSource(QUrl.fromLocalFile({str(qml)!r}))
if v.status() != QQuickView.Status.Ready:
    print([e.toString() for e in v.errors()], file=sys.stderr); sys.exit(1)
for k, val in {props or {}!r}.items():
    v.rootObject().setProperty(k, val)
v.show()
laco = QEventLoop(); QTimer.singleShot(1500, laco.quit); laco.exec()
v.grabWindow().save({str(png)!r})
"""
    try:
        subprocess.run([sys.executable, "-c", codigo], check=True, capture_output=True, text=True, timeout=60)
        return png.exists()
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        print(f"aviso: não consegui desenhar {qml.name}: {getattr(e, 'stderr', '')}", file=sys.stderr)
        return False


def mock_calamares(d: Path) -> Path:
    """O módulo calamares.slideshow reduzido ao que muda o desenho. A geometria do Slide e a escolha do primeiro
    slide são as do Calamares 3.3.14 (src/qml/calamares-qt6/slideshow): um Slide NÃO ocupa a tela toda."""
    m = d / "mock" / "calamares" / "slideshow"
    m.mkdir(parents=True)
    (m / "qmldir").write_text("module calamares.slideshow\nPresentation 1.0 Presentation.qml\nSlide 1.0 Slide.qml\n")
    (m / "Presentation.qml").write_text("""import QtQuick
Item {
    id: root
    property var slides: []
    property int currentSlide: 0
    property bool activatedInCalamares: false
    function goToNextSlide() { slides[currentSlide].visible = false; currentSlide = (currentSlide + 1) % slides.length; slides[currentSlide].visible = true }
    Component.onCompleted: {
        var l = [];
        for (var i = 0; i < root.children.length; ++i)
            if (root.children[i].isSlide) l.push(root.children[i]);
        root.slides = l;
        l[root.currentSlide].visible = true;
    }
}
""")
    (m / "Slide.qml").write_text("""import QtQuick
Item {
    property bool isSlide: true
    x: parent.width * 0.05
    y: parent.height * 0.2
    width: parent.width * 0.9
    height: parent.height * 0.7
    visible: false
}
""")
    return d / "mock"


# a área do slide na janela de 1024x720 do instalador (medida na instalação em VM de 23/11/2026)
SLIDE_PX = (822, 600)


def folha_miudos(tokens: dict, saida_tema: Path, destino: Path, trab: Path) -> None:
    """O ícone de 16, 22, 24 e 32 px sobre o painel escuro e o claro: em tamanho real e ampliado sem suavizar, que é como os
    pixels ficam de verdade. Em cima o "gros", embaixo o "gros-symbolic" com a cor de texto do tema."""
    fonte, ic = tokens["fontes"]["interface"], saida_tema / f"{R}/icons/hicolor"
    W, H, lado = 1500, 2 * 460, 176
    el = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}">']
    for j, modo in enumerate(("escuro", "claro")):
        t, y0 = tokens["temas"][modo], j * H // 2
        el.append(f'<rect y="{y0}" width="{W}" height="{H // 2}" fill="{t["cartao"]}"/>')
        for i, px in enumerate((16, 22, 24, 32)):
            simbolico = ic / f"{px}x{px}/apps/gros-symbolic.svg"
            if not simbolico.exists():
                simbolico = ic / "symbolic/apps/gros-symbolic.svg"
            pintado = trab / f"s-{modo}-{px}.svg"
            pintado.write_text(simbolico.read_text(encoding="utf-8").replace("currentColor", t["texto"]), encoding="utf-8")
            svg_png(pintado, trab / f"s-{modo}-{px}.png", px, px)
            for k, png in enumerate((ic / f"{px}x{px}/apps/gros.png", trab / f"s-{modo}-{px}.png")):
                x, y = 30 + i * 370, y0 + 50 + k * 205
                z = lado // px * px
                amp = trab / f"a-{modo}-{px}-{k}.png"
                rodar("convert", png, "-filter", "point", "-resize", f"{lado // px * 100}%", amp)
                el.append(f'<image x="{x}" y="{y}" width="{px}" height="{px}" href="{data_uri(png)}"/>')
                el.append(f'<image x="{x + 50}" y="{y}" width="{z}" height="{z}" href="{data_uri(amp)}"/>')
            el.append(f'<text x="{30 + i * 370}" y="{y0 + 34}" font-family="{fonte}" font-size="16" fill="{t["texto_secundario"]}">{px} px</text>')
    el.append("</svg>")
    s = trab / "miudos.svg"
    s.write_text("\n".join(el), encoding="utf-8")
    svg_png(s, destino, W)


# nome das entradas no menu do sistema instalado (o 10_linux acrescenta "GNU/Linux" ao GRUB_DISTRIBUTOR)
NOME_GRUB = identidade.nome_no_menu_do_grub(identidade.distribuidor_do_grub())

ITENS = [
    # (arquivo, título, tipo, o que olhar)
    ("logo.png", "Logo — a imagem que o Gustavo escolheu, em curvas", "arquivo",
     "O nome, o logo com placa e a versão de uma cor, no fundo escuro e no claro, de 128 a 16 px. O símbolo sem placa só vai em fundo escuro."),
    ("logo-miudos.png", "Ícone de 16 a 32 px, em tamanho real e ampliado", "arquivo",
     "Os pixels de verdade do ícone pequeno sobre o painel escuro e o claro. 16, 22 e 24 px têm desenho próprio: o mesmo rosto, sem as manchas."),
    ("icone-painel.png", "Ícone desenhado pelo KDE, nos dois temas", "captura",
     "O componente de ícone do Plasma (Kirigami) com os esquemas GROS Escuro e GROS Claro: em cima o ícone do lançador, embaixo o de uma "
     "cor, que muda com o tema."),
    ("wallpaper-escuro.png", "Papel de parede — escuro", "arquivo",
     "O padrão, a sua `gros-escuro-A-v4`. O lado esquerdo é liso para os ícones."),
    ("wallpaper-claro.png", "Papel de parede — claro", "arquivo",
     "O par de dia, a `gros-claro-A-v1`; o Plasma troca sozinho entre os dois junto com o tema."),
    ("wallpaper-proporcoes.png", "Papel de parede nas outras telas", "arquivo",
     "16:10, 21:9 e 4:3, cada uma com o seu recorte, para não cortar o focinho. Na 21:9 o fundo da esquerda foi esticado; a onça, não."),
    ("wallpaper-todos.jpg", "Todos os papéis de parede, para escolher", "arquivo",
     "Em cima, o padrão. Embaixo, os 12 pares com o nome que aparece em Configurações > Papel de parede: o de noite e o de dia. São 12 "
     "escuros e 10 claros, então dois claros aparecem duas vezes."),
    ("layout-escuro.png", "Layout do painel, escuro — ESQUEMA", "arquivo",
     "Desenho do layout do plano 6.6 (painel inferior flutuante de 40 px). **Não é captura do Plasma**: a captura real sai da VM do laboratório."),
    ("layout-claro.png", "Layout do painel, claro — ESQUEMA", "arquivo", "O mesmo no tema claro."),
    ("plymouth-boot.png", "Tela de boot (Plymouth)", "captura",
     "O plymouthd de verdade com o tema do GROS: fundo #0F0F10, a onça e o nome, barra de progresso. O tema não "
     "desenha nada do Ubuntu (o modo texto, sem placa de vídeo, ainda é o do Ubuntu — pendência do ADR 0008)."),
    ("plymouth-senha.png", "Tela de boot pedindo a senha do disco", "captura",
     "Aparece só se o disco for criptografado. Captura no Xvfb, com o sistema inteiro à mão; no boot de verdade "
     "o texto sai da fonte que vai no initramfs (Inter, pelo gancho do gros-theme) — confirmar na VM."),
    ("grub-menu.png", "Menu do GRUB", "captura",
     f"O GRUB EFI do Ubuntu desenhando o tema, num QEMU sem disco. As entradas são de exemplo, com os nomes que o "
     f"grub-mkconfig gera no sistema instalado (\"{NOME_GRUB}\", \"Opções avançadas para {NOME_GRUB}\"). "
     f"Pela medida do teste, em 800x600 a entrada de recuperação do submenu fica cortada; a partir de 1024x768 cabe."),
    ("grub-snapshots.png", "Menu do GRUB — submenu de snapshots", "captura",
     "Submenu com o mesmo visual (as entradas são de exemplo; no sistema instalado quem monta o submenu é o gros-grub-btrfs, ADR 0013)."),
    ("grub-iso.png", "Menu do GRUB do pendrive (ISO)", "captura",
     "O iso/grub.cfg com o tema, em 800x600 (o que o OVMF escolhe com gfxmode=auto). Todos os títulos e todas as "
     "entradas têm de aparecer inteiros, sem rolar (o teste mede cada título com as fontes do tema)."),
    ("sddm-escuro.png", "Tela de login (SDDM) — escuro", "captura",
     "O sddm-greeter-qt6 de verdade, em modo de teste. Usuário e sessão de exemplo. O cartão não pode cobrir o olho."),
    ("sddm-claro.png", "Tela de login (SDDM) — claro", "captura",
     "Mesma tela na variante clara (theme.conf: variante=claro ou auto)."),
    ("sddm-1366x768.png", "Tela de login em 1366x768 (note B)", "captura", "O cartão, o nome e o olho na tela pequena."),
    ("sddm-1280x800.png", "Tela de login em 1280x800 (16:10)", "captura", "Usa o recorte 16:10 do papel de parede."),
    ("splash-escuro.png", "Splash do Plasma — escuro", "render",
     "Splash simples do tema global: a logo e a barra, entre o login e a área de trabalho."),
    ("splash-claro.png", "Splash do Plasma — claro", "render", "A mesma no tema claro."),
    ("instalador.png", "Instalador (Calamares) — primeiro slide", "render",
     "Slide do instalador com a marca, do tamanho que aparece na janela; o fundo escuro vai até a borda. A barra lateral usa as cores do tema escuro."),
]


NAO_ESTA = [
    "- **Área de trabalho, programas, tela de bloqueio e diálogos de verdade**, nos dois temas: precisam da sessão "
    "gráfica rodando. Saem da VM do laboratório, em outra galeria: `lab/vbox/galeria.py` (ADR 0042). Aqui vai só o "
    "esquema do layout.",
]

# formato do índice, o mesmo na galeria tirada em VM (lab/vbox/galeria.py)
RESPONDA = "Responda por item: **aprovado** ou **muda X**."
CABECALHO = ["| Imagem | O quê | Tipo | O que olhar |", "|---|---|---|---|"]


def linha(arq: str, titulo: str, tipo: str, olhar: str) -> str:
    return f"| [`{arq}`]({arq}) | {titulo} | {tipo} | {olhar} |"


def folha_papeis(tokens: dict, destino: Path, trab: Path) -> None:
    """O papel padrão nos dois temas e, embaixo, todos os pares com o nome que o Plasma mostra."""
    t, fonte = tokens["temas"]["escuro"], tokens["fontes"]["interface"]
    W, M, L = 1500, 20, 230                                                    # largura, margem e largura da miniatura
    grande, a = (W - 3 * M) // 2, L * 9 // 16
    topo = grande * 9 // 16 + 2 * M + 30
    H = topo + 4 * (a + 50)
    el = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}"><rect width="{W}" height="{H}" fill="{t["fundo"]}"/>']

    def imagem(papel, modo, x, y, w):
        mini = trab / f"mini-{papel.id}-{modo}-{w}.jpg"
        rodar("convert", parede.arquivo(papel, modo, (1920, 1080)), "-resize", f"{2 * w if w == L else w}x", "-quality", "92", mini)
        el.append(f'<image x="{x}" y="{y}" width="{w}" height="{w * 9 // 16}" href="{data_uri(mini)}"/>')

    def rotulo(x, y, texto):
        el.append(f'<text x="{x}" y="{y}" font-family="{fonte}" font-size="17" fill="{t["texto"]}">{texto}</text>')
    for j, modo in enumerate(("escuro", "claro")):
        x = M + j * (grande + M)
        imagem(parede.PADRAO, modo, x, M, grande)
        rotulo(x, topo - M, f"Padrão, tema {modo}")
    for i, papel in enumerate(parede.PAPEIS):                                  # uma coluna por pose
        x, y = M + (i // 4) * (2 * L + 40), topo + 10 + (i % 4) * (a + 50)
        imagem(papel, "escuro", x, y, L)
        imagem(papel, "claro", x + L + 4, y, L)
        rotulo(x, y + a + 22, papel.nome)
    el.append("</svg>")
    (trab / "papeis.svg").write_text("\n".join(el), encoding="utf-8")
    svg_png(trab / "papeis.svg", trab / "papeis.png", W)
    rodar("convert", trab / "papeis.png", "-quality", "88", "-strip", destino)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--capturas", type=Path, required=True)
    ap.add_argument("--saida", type=Path, default=RAIZ / "docs" / "evidencias" / "galeria")
    a = ap.parse_args()
    for c in ("rsvg-convert", "convert"):
        if not shutil.which(c):
            raise SystemExit(f"falta {c}")

    tokens = gerar.ler_tokens(RAIZ / "distro.conf")
    for modo, t in tokens["temas"].items():
        t["_modo"] = modo
    tema = RAIZ / "theme" / "saida"
    avisos: list[str] = []
    gerar.gerar(RAIZ / "distro.conf", tema, avisos=avisos)
    if avisos:
        raise SystemExit("geração com avisos: " + "; ".join(avisos))

    out = a.saida
    out.mkdir(parents=True, exist_ok=True)
    for velho in (*out.glob("*.png"), *out.glob("*.jpg")):
        velho.unlink()
    feitos: dict[str, str] = {}
    with tempfile.TemporaryDirectory() as td:
        trab = Path(td)
        svg_png(tema / "galeria/logo.svg", out / "logo.png", 1500)
        folha_miudos(tokens, tema, out / "logo-miudos.png", trab)
        papeis = tema / f"{R}/wallpapers/GROS/contents"
        for modo, pasta in (("escuro", "images_dark"), ("claro", "images")):
            rodar("convert", papeis / pasta / "1920x1080.jpg", "-resize", "960x540", out / f"wallpaper-{modo}.png")
            # as outras proporções, lado a lado e na mesma altura
            rodar("convert", *(papeis / pasta / f"{t}.jpg" for t in ("2560x1600", "3440x1440", "1600x1200")), "-resize", "x270",
                  "-bordercolor", tokens["temas"][modo]["borda"], "-border", "2", "+append", trab / f"prop-{modo}.png")
            svg_png(tema / f"{R}/plasma/look-and-feel/org.gros.{modo}/contents/fonte/previa.svg", out / f"layout-{modo}.png", 960, 540)
        rodar("convert", trab / "prop-escuro.png", trab / "prop-claro.png", "-append", out / "wallpaper-proporcoes.png")
        folha_papeis(tokens, out / "wallpaper-todos.jpg", trab)
        for modo in ("escuro", "claro"):
            render_qml(tema / f"{R}/plasma/look-and-feel/org.gros.{modo}/contents/splash/Splash.qml",
                       out / f"splash-{modo}.png", 960, 540, {"stage": 4})
        cb = trab / "calamares"
        shutil.copytree(tema / "calamares/branding/gros", cb)
        render_qml(cb / "show.qml", out / "instalador.png", *SLIDE_PX, importar=mock_calamares(trab))
        for nome in (arq for arq, _, tipo, _ in ITENS if tipo == "captura"):
            if (a.capturas / nome).exists():
                shutil.copy(a.capturas / nome, out / nome)

    linhas = ["# Galeria da identidade visual — para aprovar", "",
              f"Gerada por `make galeria` na forja (Ubuntu 26.04), a partir do `distro.conf`. Versão {tokens['distro']['versao']}.",
              "", "Tipos: **captura** = tela desenhada pelo programa de verdade (Plymouth, SDDM, GRUB) num chroot "
              "do Ubuntu 26.04 · **render** = o arquivo do pacote desenhado pelo Qt · **arquivo** = o próprio asset "
              "gerado, ou um esquema.", "",
              RESPONDA, "", *CABECALHO]
    faltando = []
    for arq, titulo, tipo, olhar in ITENS:
        p = out / arq
        if not p.exists():
            faltando.append(arq)
            continue
        if p.suffix == ".png":
            caber(p, 1500 if arq.startswith(("logo", "wallpaper-proporcoes")) else 960)
        feitos[arq] = titulo
        linhas.append(linha(arq, titulo, tipo, olhar))
    if faltando:
        linhas += ["", "**Não saíram nesta rodada** (ver o log do `make galeria`): " + ", ".join(f"`{f}`" for f in faltando)]
    linhas += ["", "## O que NÃO está aqui (e por quê)", "", *NAO_ESTA, ""]
    (out / "LEIA-ME.md").write_text("\n".join(linhas), encoding="utf-8")
    for arq in sorted(feitos):
        print(f"{(out / arq).stat().st_size // 1024:4d} KB  {arq}")
    if faltando:
        print("faltaram:", ", ".join(faltando), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
