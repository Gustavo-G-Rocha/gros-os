#!/usr/bin/env python3
"""Pergunta ao próprio Plasma o que ele faz com a identidade do GROS instalada (chamado pelo tests/identidade-chroot.sh).

  identidade-plasma.py MODO DISTRO.CONF FOTO.png       MODO = escuro | claro; roda num sistema com o gros-theme, sem tela

1. Papel de parede: o componente do org.kde.image (MediaProxy) escolhe a imagem de cada pacote de papel para cada tela. Tem de
   vir a da proporção certa e a do tema em uso. Sem papel escolhido (sessão nova e tela de bloqueio), o padrão é o GROS.
2. Escolha: o modelo que a tela de Configurações usa (ImageBackend) lista os 12 papéis, com o nome e com claro e escuro.
3. Ícone: o Kirigami.Icon, que é o do painel, desenha o "gros" (16, 22 e 24 px têm de ser o desenho próprio, pixel a pixel) e
   o "gros-symbolic" (tem de sair na cor de texto do tema). A foto vai para a galeria.
"""
import configparser
import json
import os
import sys
import tempfile
from pathlib import Path

MODO, CONF, FOTO = sys.argv[1:]
conf = configparser.ConfigParser(interpolation=None)
conf.read(CONF, encoding="utf-8")
COR = {**conf[f"cores.{MODO}"], **conf[f"derivadas.{MODO}"]}

# um usuário com o esquema de cor do GROS escolhido, como o tema global deixa
casa = Path(tempfile.mkdtemp())
esquema = Path(f"/usr/share/color-schemes/{'GrosDark' if MODO == 'escuro' else 'GrosLight'}.colors")
(casa / "kdeglobals").write_text(esquema.read_text(encoding="utf-8") + f"\n[General]\nColorScheme={esquema.stem}\n"
                                 f"[Icons]\nTheme={'breeze-dark' if MODO == 'escuro' else 'breeze'}\n", encoding="utf-8")
os.environ.update(XDG_CONFIG_HOME=str(casa), XDG_CACHE_HOME=str(casa / "cache"), QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software",
                  QT_QPA_PLATFORMTHEME="kde", XDG_CURRENT_DESKTOP="KDE", KDE_SESSION_VERSION="6", QT_QUICK_CONTROLS_STYLE="org.kde.desktop")

from PyQt6.QtCore import QEventLoop, QTimer, QUrl  # noqa: E402
from PyQt6.QtGui import QColor, QImage, QPainter, QPalette  # noqa: E402
from PyQt6.QtQml import QQmlComponent, QQmlEngine  # noqa: E402
from PyQt6.QtQuick import QQuickView  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])
app.setDesktopFileName("identidade-plasma")
pal = app.palette()                                   # o Plasma decide claro/escuro pela cor de janela da paleta
pal.setColor(QPalette.ColorRole.Window, QColor(COR["fundo"]))
app.setPalette(pal)
falhas = 0


def confere(certo, texto):
    global falhas
    print(f"  {'ok   ' if certo else 'FALHA'} {MODO}: {texto}")
    falhas += not certo


def espera(ms):
    laco = QEventLoop()
    QTimer.singleShot(ms, laco.quit)
    laco.exec()


def perto(a, b, tol=40):
    return max(abs(x - y) for x, y in zip(a.getRgb()[:3], b.getRgb()[:3])) <= tol


# ---------------------------------------------------------------- papel de parede
TELAS = {(1366, 768): "1920x1080", (1920, 1080): "1920x1080", (3840, 2160): "3840x2160", (1280, 800): "2560x1600",
         (1920, 1200): "2560x1600", (2560, 1600): "2560x1600", (3440, 1440): "3440x1440", (2560, 1080): "3440x1440",
         (1024, 768): "1600x1200", (1600, 1200): "1600x1200", (2560, 1440): "2560x1440"}
PASTA = "images_dark" if MODO == "escuro" else "images"
PAREDES = Path("/usr/share/wallpapers")
OS_DO_GROS = sorted(p.name for p in PAREDES.glob("GROS*"))
confere(len(OS_DO_GROS) == 12, f"12 papéis instalados: {' '.join(OS_DO_GROS)}")
motor = QQmlEngine()


def escolhida(fonte, w, h):
    c = QQmlComponent(motor)
    c.setData(f"""
import QtQuick
import org.kde.plasma.wallpapers.image as Papel
Item {{
    property url escolhida: proxy.modelImage
    Papel.MediaProxy {{ id: proxy; source: "{fonte}"; targetSize: Qt.size({w}, {h}) }}
}}""".encode(), QUrl("file:///papel.qml"))
    item = c.create()
    if item is None:
        raise SystemExit("MediaProxy não abriu: " + "; ".join(e.toString() for e in c.errors()))
    return Path(item.property("escolhida").path())            # .../GROS/contents/images_dark/1920x1080.jpg


for papel in OS_DO_GROS:
    erradas = []
    for (w, h), quer in TELAS.items():
        veio = escolhida(f"file://{PAREDES / papel}/", w, h)
        if not (veio.is_file() and veio.parts[4:7] == (papel, "contents", PASTA) and quer == veio.stem):
            erradas.append(f"{w}x{h} -> {veio}")
        elif papel == "GROS":
            print(f"        tela {w}x{h} -> {veio.parent.name}/{veio.name}")
    confere(not erradas, f"{papel}: a imagem da proporção e do tema em {len(TELAS)} telas {erradas or ''}")
veio = escolhida("", 1920, 1080)
confere(veio == PAREDES / "GROS/contents" / PASTA / "1920x1080.jpg", f"sem papel escolhido, o Plasma usa o padrão ({veio})")

# a lista da tela de escolha
c = QQmlComponent(motor)
c.setData(b"""
import QtQuick
import org.kde.plasma.wallpapers.image as Papel
Item {
    property var modelo: fundo.wallpaperModel
    Papel.ImageBackend { id: fundo; usedInConfig: true; renderingMode: Papel.ImageBackend.SingleImage; targetSize: Qt.size(1920, 1080) }
}""", QUrl("file:///escolha.qml"))
item = c.create()
if item is None:
    confere(False, "ImageBackend não abriu: " + "; ".join(e.toString() for e in c.errors()))
else:
    modelo = item.property("modelo")
    for _ in range(40):                                       # a lista chega depois, de outra thread
        espera(250)
        if modelo.rowCount() >= len(OS_DO_GROS):
            break
    papeis = {bytes(v).decode(): k for k, v in modelo.roleNames().items()}
    linhas = [modelo.index(i, 0) for i in range(modelo.rowCount())]
    vistos = {modelo.data(i, papeis["display"]): modelo.data(i, papeis["selectors"]) for i in linhas
              if "/wallpapers/GROS" in str(modelo.data(i, papeis["source"]))}
    print("        " + "; ".join(sorted(vistos)))
    nomes = {json.loads((PAREDES / p / "metadata.json").read_text(encoding="utf-8"))["KPlugin"]["Name"] for p in OS_DO_GROS}
    confere(set(vistos) == nomes and len(nomes) == 12, f"a tela de escolha lista os 12 pelo nome ({len(vistos)})")
    confere(all("dark-light" in (s or []) for s in vistos.values()), "e cada um tem claro e escuro")

# ---------------------------------------------------------------- ícone no painel
TAMANHOS = (16, 22, 24, 32, 48, 64)
LARG, ALT = 560, 240
view = QQuickView()
view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
view.resize(LARG, ALT)
qml = casa / "icones.qml"
qml.write_text(f"""
import QtQuick
import org.kde.kirigami as Kirigami
Rectangle {{
    color: "{COR['cartao']}"
    Repeater {{
        model: ["gros", "gros-symbolic"]
        Repeater {{
            id: linha
            required property string modelData
            required property int index
            model: {list(TAMANHOS)}
            Kirigami.Icon {{
                required property int modelData
                required property int index
                x: 24 + index * 88; y: 24 + linha.index * 104
                width: modelData; height: modelData
                source: linha.modelData
            }}
        }}
    }}
}}
""", encoding="utf-8")
view.setSource(QUrl.fromLocalFile(str(qml)))
confere(view.status() == QQuickView.Status.Ready, "Kirigami.Icon abre " + "; ".join(e.toString() for e in view.errors()))
view.show()
espera(2500)
tela = view.grabWindow().convertToFormat(QImage.Format.Format_RGB32)
tela.save(FOTO)
fundo = QColor(COR["cartao"])
for i, px in enumerate(TAMANHOS):
    x, y = 24 + i * 88, 24
    if px <= 24:
        certo = QImage(px, px, QImage.Format.Format_RGB32)
        certo.fill(fundo)
        p = QPainter(certo)
        # em 24 px o Kirigami põe o de 22 no meio, sem esticar; o arquivo de 24 é o mesmo desenho com 1 px de margem
        real = 22 if px == 24 else px
        p.drawImage((px - real) // 2, (px - real) // 2, QImage(f"/usr/share/icons/hicolor/{real}x{real}/apps/gros.png"))
        p.end()
        iguais = sum(perto(tela.pixelColor(x + a, y + b), certo.pixelColor(a, b), 12) for a in range(px) for b in range(px))
        confere(iguais >= .97 * px * px, f"gros em {px} px é o desenho próprio ({iguais} de {px * px} pixels)")
    pintados = [tela.pixelColor(x + a, y + 104 + b) for a in range(px) for b in range(px)]
    n = sum(perto(c, QColor(COR["texto"])) for c in pintados)
    confere(n >= .25 * px * px, f"gros-symbolic em {px} px na cor de texto do tema ({n} pixels)")
sys.stdout.flush()
os._exit(1 if falhas else 0)                          # o Qt às vezes cai ao desmontar os plugins do KDE
