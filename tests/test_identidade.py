"""Identidade visual (plano 6): assets gerados existem, só usam cores dos tokens, têm contraste,
o QML passa no qmllint e o layout do painel faz o que o plano 6.6 pede."""
import base64
import configparser
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "theme"))
sys.path.insert(0, str(RAIZ / "tests"))

import _pf2  # noqa: E402
import _png  # noqa: E402
import gerar  # noqa: E402
import identidade  # noqa: E402
import onca  # noqa: E402
import parede  # noqa: E402

HEX = re.compile(r"(?:#|0x)([0-9A-Fa-f]{6})\b")
TEXTO = {".svg", ".qml", ".js", ".conf", ".plymouth", ".txt", ".desc", ".json", ".desktop", ".cfg", ""}


def tokens():
    t = gerar.ler_tokens(RAIZ / "distro.conf")
    for modo, d in t["temas"].items():
        d["_modo"] = modo
    return t


@pytest.fixture(scope="module")
def saida(tmp_path_factory):
    """Geração completa sem PNG (rápida, roda em qualquer lugar)."""
    d = tmp_path_factory.mktemp("identidade")
    gerar.gerar(RAIZ / "distro.conf", d, raster=False)
    return d


@pytest.fixture(scope="module")
def saida_raster():
    """A saída do 'make tema' (com PNG). Só existe onde há rsvg-convert — na forja e na CI."""
    s = RAIZ / "theme" / "saida"
    lista = s / "identidade-esperados.txt"
    if not lista.exists():
        pytest.skip("rode 'make tema' antes (theme/saida não existe)")
    faltam = [l for l in lista.read_text().split() if not (s / l).exists()]
    if faltam:
        if shutil.which("rsvg-convert") and os.environ.get("GROS_SEM_RASTER") != "1":
            pytest.fail(f"rsvg-convert existe mas faltam {len(faltam)} arquivos gerados, ex.: {faltam[0]}")
        pytest.skip("sem rsvg-convert: PNGs não gerados aqui")
    return s


R = "raiz/usr/share"


# ---------------------------------------------------------------- existe e está bem formado

def test_assets_principais_existem(saida):
    for rel in [
        *[f"{R}/gros/marca/{p}.svg" for p in ("logo", "simbolo", "mono", "nome-escuro", "nome-claro")],
        f"{R}/icons/hicolor/scalable/apps/gros.svg", f"{R}/icons/hicolor/symbolic/apps/gros-symbolic.svg",
        *[f"{R}/icons/hicolor/{n}x{n}/apps/gros-symbolic.svg" for n in (16, 22, 24)],
        f"{R}/wallpapers/GROS/metadata.json",
        f"{R}/plymouth/themes/gros/gros.plymouth",
        f"{R}/sddm/themes/gros/Main.qml", f"{R}/sddm/themes/gros/metadata.desktop", f"{R}/sddm/themes/gros/theme.conf",
        f"{R}/grub/themes/gros/theme.txt",
        *[f"{R}/plasma/look-and-feel/org.gros.{m}/{a}" for m in ("escuro", "claro")
          for a in ("metadata.json", "contents/defaults", "contents/layouts/org.kde.plasma.desktop-layout.js",
                    "contents/splash/Splash.qml", "contents/splash/images/marca.svg")],
        "raiz/etc/sddm.conf.d/20-gros-tema.conf", "raiz/etc/default/grub.d/60-gros-tema.cfg",
        "raiz/etc/xdg/kicker-extra-favoritesrc", "raiz/etc/xdg/kcm-about-distrorc",
        "calamares/branding/gros/branding.desc", "calamares/branding/gros/show.qml",
    ]:
        assert (saida / rel).is_file(), rel


def test_esperados_cobrem_pngs_de_cada_peca(saida):
    esperados = set((saida / "identidade-esperados.txt").read_text().split())
    precisa = {
        f"{R}/plymouth/themes/gros/watermark.png", f"{R}/plymouth/themes/gros/entry.png", f"{R}/plymouth/themes/gros/lock.png",
        f"{R}/plymouth/themes/gros/bullet.png", f"{R}/plymouth/themes/gros/capslock.png",
        f"{R}/grub/themes/gros/fundo.png",
        f"{R}/grub/themes/gros/item.pf2", f"{R}/grub/themes/gros/terminal.pf2",
        f"{R}/icons/hicolor/16x16/apps/gros.png", f"{R}/icons/hicolor/256x256/apps/gros.png",
        "calamares/branding/gros/logo.png", "calamares/branding/gros/icon.png", "calamares/branding/gros/welcome.png",
    } | {f"{R}/grub/themes/gros/escolha_{p}.png" for p in ("nw", "n", "ne", "w", "c", "e", "sw", "s", "se")}
    assert precisa <= esperados, precisa - esperados


def test_lista_do_pacote(saida):
    """identidade-pacote.txt = o que o 'montar' põe no .deb: tudo de raiz/ que a geração produz, sem as fontes SVG."""
    pacote = set((saida / "identidade-pacote.txt").read_text().split())
    esperados = {e for e in (saida / "identidade-esperados.txt").read_text().split() if e.startswith("raiz/")}
    assert esperados <= pacote, esperados - pacote                      # PNG e .pf2 entram
    assert all(p.startswith("raiz/") and "/fonte/" not in p for p in pacote)
    for rel in (f"{R}/grub/themes/gros/theme.txt", "raiz/usr/share/initramfs-tools/hooks/gros-theme",
                "raiz/etc/default/grub.d/60-gros-tema.cfg", f"{R}/sddm/themes/gros/Main.qml"):
        assert rel in pacote, rel
    # todo arquivo gerado em raiz/ (fora de fonte/) está na lista
    em_raiz = {str(p.relative_to(saida)).replace(os.sep, "/") for p in (saida / "raiz").rglob("*") if p.is_file()}
    assert {p for p in em_raiz if "/fonte/" not in p} <= pacote


def test_geracao_apaga_sobras(tmp_path):
    """Asset renomeado não fica para trás em theme/saida (o montar copiava raiz/ inteira para o .deb)."""
    gerar.gerar(RAIZ / "distro.conf", tmp_path, raster=False)
    sobras = [tmp_path / f"{R}/plymouth/themes/gros/velho.png", tmp_path / f"{R}/grub/themes/gros/fundo.jpg",
              tmp_path / f"{R}/grub/themes/gros/fonte/fundo.png", tmp_path / "raiz/etc/velho.conf",
              tmp_path / "calamares/branding/gros/velho.png", tmp_path / "galeria/velho.svg",
              tmp_path / "raiz/usr/share/pasta-velha/sub/arquivo"]
    fora = tmp_path / "outra-coisa/arquivo.txt"          # fora de raiz/, calamares/ e galeria/: não é da identidade
    for p in [*sobras, fora]:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x")
    gerar.gerar(RAIZ / "distro.conf", tmp_path, raster=False)
    assert not [p for p in sobras if p.exists()]
    assert not (tmp_path / "raiz/usr/share/pasta-velha").exists()       # pasta que ficou vazia sai junto
    assert fora.exists() and (tmp_path / "xdg/kdeglobals").exists()
    assert (tmp_path / f"{R}/grub/themes/gros/theme.txt").exists()
    assert "velho" not in (tmp_path / "identidade-pacote.txt").read_text()


def test_carimbo_das_ferramentas_refaz_os_pngs(tmp_path, monkeypatch):
    """Trocar o rsvg-convert, o grub-mkfont ou a fonte refaz tudo, mesmo com os SVGs sem mudar
    (antes só o horário do SVG decidia)."""
    feitos, refazer_fontes = [], []

    def rasterizar(svg, png, w, h=None):
        feitos.append(png)
        png.parent.mkdir(parents=True, exist_ok=True)
        png.write_bytes(b"png")

    def grub_fontes(tokens, destino, nomes, *, refazer=False):
        refazer_fontes.append(refazer)
        return []

    assinatura = ["rsvg 1\nInter Regular: a 1 1\n"]
    monkeypatch.setattr(identidade, "rasterizador", lambda: "rsvg-convert")
    monkeypatch.setattr(identidade, "rasterizar", rasterizar)
    monkeypatch.setattr(identidade, "grub_fontes", grub_fontes)
    monkeypatch.setattr(identidade, "fonte_arquivo", lambda f, e: "/x")
    monkeypatch.setattr(identidade, "assinatura_ferramentas", lambda tokens: assinatura[0])
    gerar.gerar(RAIZ / "distro.conf", tmp_path)
    n = len(feitos)
    assert n > 40 and refazer_fontes == [True]
    feitos.clear()
    gerar.gerar(RAIZ / "distro.conf", tmp_path)                       # nada mudou: nada refeito
    assert feitos == [] and refazer_fontes[-1] is False
    assinatura[0] = "rsvg 2\nInter Regular: a 1 1\n"                  # rsvg-convert novo: tudo de novo
    gerar.gerar(RAIZ / "distro.conf", tmp_path)
    assert len(feitos) == n and refazer_fontes[-1] is True


def test_svgs_sao_xml_valido(saida):
    import xml.etree.ElementTree as ET
    svgs = list(saida.rglob("*.svg"))
    assert len(svgs) > 30
    for s in svgs:
        raiz = ET.parse(s).getroot()
        assert raiz.tag.endswith("svg"), s


def test_plymouth(saida):
    e = tokens()["temas"]["escuro"]
    cp = configparser.ConfigParser(interpolation=None)
    cp.optionxform = str
    cp.read(saida / f"{R}/plymouth/themes/gros/gros.plymouth", encoding="utf-8")
    assert cp["Plymouth Theme"]["ModuleName"] == "two-step"          # plugin do plymouth-theme-spinner
    ts = cp["two-step"]
    assert ts["ImageDir"] == "/usr/share/plymouth/themes/gros"
    assert ts["BackgroundStartColor"] == ts["BackgroundEndColor"] == "0x" + e["fundo"][1:]  # fundo #0F0F10
    assert ts["ProgressBarForegroundColor"] == "0x" + e["primaria"][1:]                     # progresso em âmbar
    assert ts["UseFirmwareBackground"] == "false"           # sem o logo do fabricante/Ubuntu por trás
    assert cp["boot-up"]["UseProgressBar"] == "true"
    assert "Instalando" in cp["updates"]["Title"]           # mensagens em português


def test_grub(saida):
    tema = (saida / f"{R}/grub/themes/gros/theme.txt").read_text(encoding="utf-8")
    e = tokens()["temas"]["escuro"]
    assert f'desktop-color: "{e["fundo"]}"' in tema
    assert f'selected_item_color = "{e["texto_sobre_primaria"]}"' in tema      # texto escuro sobre o âmbar
    # toda imagem citada é gerada, e é PNG (peças com canto transparente; o GRUB assinado tem png — ver abaixo)
    esperados = set((saida / "identidade-esperados.txt").read_text().split())
    imagens = re.findall(r'"([a-z_]+\*?\.[a-z]+)"', tema)
    assert len(imagens) == 5 and all(a.endswith(".png") for a in imagens), imagens
    for arq in imagens:
        if "*" in arq:
            assert any(x.startswith(f"{R}/grub/themes/gros/{arq.split('*')[0]}") for x in esperados), arq
        else:
            assert f"{R}/grub/themes/gros/{arq}" in esperados, arq
    # o nome de cada fonte do theme.txt é o que o grub-mkfont grava (conferido de novo nos .pf2 abaixo)
    f = tokens()["fontes"]
    for nome in (f"{f['interface']} Regular 20", f"{f['interface']} Bold 20", f"{f['codigo']} Regular 16"):
        assert f'"{nome}"' in tema, nome
    # a geometria do menu é a das constantes que o teste de 800x600 usa
    p, px = identidade.MENU_LARGURA
    for linha in (f"width = {p}%+{px}", f"height = {identidade.MENU_ALTURA}%", f"item_height = {identidade.MENU_ITEM_ALTURA}",
                  f"item_padding = {identidade.MENU_ITEM_RESPIRO}", f"item_spacing = {identidade.MENU_ITEM_ESPACO}",
                  f"scrollbar_width = {identidade.MENU_BARRA}", "icon_width = 0", "item_icon_space = 0"):
        assert f"    {linha}\n" in tema, linha


def _cfg_do_tema(saida, tmp_path, com_copia: bool) -> str:
    """Roda o 60-gros-tema.cfg como o grub-mkconfig roda (sh), com o /boot e o /usr/share trocados por pastas daqui."""
    boot, usr = tmp_path / "boot-tema", tmp_path / "usr-tema"
    for d in (boot, usr):
        d.mkdir(exist_ok=True)
    (usr / "theme.txt").write_text("x")
    if com_copia:
        (boot / "theme.txt").write_text("x")
    cfg = (saida / "raiz/etc/default/grub.d/60-gros-tema.cfg").read_text()
    assert cfg.count(identidade.GRUB_TEMA_BOOT) >= 1 and cfg.count(identidade.GRUB_TEMA) >= 1
    teste = tmp_path / "60.cfg"
    teste.write_text(cfg.replace(identidade.GRUB_TEMA_BOOT, str(boot)).replace(identidade.GRUB_TEMA, str(usr)))
    r = subprocess.run(["sh", "-c", f'. "{teste}"; echo "$GRUB_THEME"; echo "$GRUB_GFXMODE"'],
                       capture_output=True, text=True, check=True)
    tema, modo = r.stdout.split()
    assert modo == "auto"
    return tema.replace(str(boot), "BOOT").replace(str(usr), "USR")


def test_grub_le_o_tema_do_boot(saida, tmp_path):
    """Raiz criptografada + /boot separado: o 00_header só usa tema que o GRUB enxerga, então o GRUB_THEME
    aponta para a cópia em /boot/grub/themes/gros (feita pelo postinst); sem a cópia, o original."""
    if not shutil.which("sh") or os.name == "nt":
        pytest.skip("sem sh")
    assert _cfg_do_tema(saida, tmp_path, com_copia=True) == "BOOT/theme.txt"
    (tmp_path / "sem").mkdir()
    assert _cfg_do_tema(saida, tmp_path / "sem", com_copia=False) == "USR/theme.txt"


def test_postinst_copia_o_tema_do_grub_para_o_boot(tmp_path):
    """O postinst põe o tema em /boot/grub/themes/gros (onde o 60-gros-tema.cfg procura), atualiza na
    reinstalação, roda o update-grub só onde já há menu; o postrm tira a cópia."""
    if os.name == "nt" or not shutil.which("sh"):
        pytest.skip("precisa de sh (Linux)")
    pi = (RAIZ / "packages/gros-theme/postinst").read_text()
    pr = (RAIZ / "packages/gros-theme/postrm").read_text()
    # contrato: as pastas do postinst/postrm são as do 60-gros-tema.cfg gerado
    assert f"TEMA_GRUB={identidade.GRUB_TEMA}\n" in pi
    assert identidade.GRUB_TEMA_BOOT == "/boot/grub/themes/gros"
    assert "BOOT_GRUB=/boot/grub\n" in pi and "BOOT_GRUB=/boot/grub\n" in pr
    # tudo o que o script toca vai para tmp_path; os comandos do sistema viram registros
    tema, boot = tmp_path / "usr/share/grub/themes/gros", tmp_path / "boot/grub"
    tema.mkdir(parents=True)
    boot.parent.mkdir()                                                 # o /boot existe; o /boot/grub, ainda não
    (tema / "theme.txt").write_text("v1")
    (tema / "fundo.png").write_bytes(b"png")
    bin_, log = tmp_path / "bin", tmp_path / "log"
    bin_.mkdir()
    for c in ("update-alternatives", "dpkg-trigger", "update-initramfs", "update-grub"):
        (bin_ / c).write_text(f'#!/bin/sh\necho "{c} $*" >> "{log}"\n')
        (bin_ / c).chmod(0o755)

    def rodar(script: str, nome: str, arg: str):
        s = tmp_path / nome
        s.write_text(script.replace("TEMA_GRUB=/usr/share/grub/themes/gros", f"TEMA_GRUB={tema}")
                     .replace("BOOT_GRUB=/boot/grub", f"BOOT_GRUB={boot}")
                     .replace("/usr/share/plymouth/themes/", f"{tmp_path}/plymouth/"))
        r = subprocess.run(["sh", "-e", str(s), arg], capture_output=True, text=True,
                           env={"PATH": f"{bin_}:/usr/bin:/bin"})
        assert r.returncode == 0, r.stderr
        return r

    rodar(pi, "postinst", "configure")
    assert (boot / "themes/gros/theme.txt").read_text() == "v1" and (boot / "themes/gros/fundo.png").exists()
    assert "update-grub" not in log.read_text()                        # sem /boot/grub/grub.cfg: chroot/ISO
    (tema / "theme.txt").write_text("v2")
    (boot / "grub.cfg").write_text("menu")
    rodar(pi, "postinst", "configure")                                  # reinstalação/atualização
    assert (boot / "themes/gros/theme.txt").read_text() == "v2"
    assert not (boot / "themes/gros.novo").exists()
    assert "update-grub" in log.read_text()
    rodar(pr, "postrm", "remove")
    assert not (boot / "themes/gros").exists() and not (boot / "themes").exists()
    assert (boot / "grub.cfg").exists()


def test_sddm(saida):
    sd = saida / f"{R}/sddm/themes/gros"
    md = configparser.ConfigParser(interpolation=None)
    md.optionxform = str
    md.read(sd / "metadata.desktop", encoding="utf-8")
    g = md["SddmGreeterTheme"]
    assert g["QtVersion"] == "6" and g["Theme-Id"] == "gros" and (sd / g["MainScript"]).exists()
    qml = (sd / "Main.qml").read_text(encoding="utf-8")
    assert "@" not in qml.replace("\\u26A0", ""), "sobrou marcador @...@ no QML"
    for c in ("sddm.login(", "userModel", "sessionModel", "onLoginFailed", "sddm.powerOff()"):
        assert c in qml, c
    conf = (saida / "raiz/etc/sddm.conf.d/20-gros-tema.conf").read_text()
    assert "Current=gros" in conf
    # o 10-gros.conf do gros-desktop é lido antes (ordem alfabética) — o nosso vence
    assert sorted(["10-gros.conf", "20-gros-tema.conf"])[-1] == "20-gros-tema.conf"
    tc = configparser.ConfigParser(interpolation=None)
    tc.optionxform = str
    tc.read(sd / "theme.conf", encoding="utf-8")
    assert tc["General"]["variante"] in ("escuro", "claro", "auto")
    assert tc["General"]["fundoEscuro"] == "/usr/share/wallpapers/GROS/contents/images_dark/"
    assert tc["General"]["fundoClaro"] == "/usr/share/wallpapers/GROS/contents/images/"
    # a lista do QML é a das imagens que o pacote traz
    papeis = json.loads(re.search(r"property var papeis: (\[.*\])", qml).group(1))
    assert {f"{w}x{h}.jpg" for w, h in papeis} == {Path(p).name for p in (saida / "identidade-pacote.txt").read_text().split()
                                                   if "/GROS/contents/images_dark/" in p}


# telas de verdade e a imagem que cada uma tem de receber (o SDDM pelo QML; o Plasma confere no tests/identidade-chroot.sh)
TELAS = {(1366, 768): "1920x1080", (1920, 1080): "1920x1080", (3840, 2160): "3840x2160", (1280, 800): "2560x1600",
         (1920, 1200): "2560x1600", (2560, 1600): "2560x1600", (3440, 1440): "3440x1440", (2560, 1080): "3440x1440",
         (1024, 768): "1600x1200", (1600, 1200): "1600x1200", (2560, 1440): "2560x1440"}


def test_login_usa_o_papel_da_proporcao_da_tela(saida):
    """Roda a função fundo() do Main.qml no motor JS do Qt, tela por tela."""
    qml = (saida / f"{R}/sddm/themes/gros/Main.qml").read_text(encoding="utf-8")
    funcao = re.search(r"^    function fundo\(valor\) \{.*?^    \}$", qml, re.M | re.S).group(0)
    papeis = re.search(r"property var papeis: (\[.*\])", qml).group(1)
    codigo = """
import json, sys
from PyQt6.QtCore import QCoreApplication
from PyQt6.QtQml import QJSEngine
app = QCoreApplication([]); js = QJSEngine()
funcao, papeis, telas = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
for w, h in telas:
    r = js.evaluate(f"var width={w}, height={h}, papeis={papeis};\\n{funcao}\\nfundo('/p/') + ' ' + fundo('/minha/foto.jpg')")
    assert not r.isError(), r.toString()
    print(r.toString())
"""
    linhas = _python_qt(codigo, funcao, papeis, json.dumps(list(TELAS))).splitlines()
    assert linhas == [f"/p/{t}.jpg /minha/foto.jpg" for t in TELAS.values()]


@pytest.mark.parametrize("modo", ["escuro", "claro"])
@pytest.mark.parametrize("tela", [(1366, 768), (1280, 800), (1024, 768), (1920, 1080)])
def test_cartao_do_login_nao_cobre_o_olho(saida, tela, modo):
    qml = (saida / f"{R}/sddm/themes/gros/Main.qml").read_text(encoding="utf-8")
    cartao = re.search(r"id: cartao\n\s+width: (\d+)\n\s+anchors.centerIn: parent\n", qml)
    w, h = tela
    pw, ph = map(int, TELAS[tela].split("x"))
    escala = max(w / pw, h / ph)                                              # PreserveAspectCrop, centrado
    olho = w + (pw * escala - w) / 2 - (parede.OLHO[modo][0] + parede.OLHO_MEIO) * ph * escala
    assert w / 2 + int(cartao.group(1)) / 2 + 16 <= olho, (olho, w)


def test_temas_globais(saida):
    for modo, esquema, cursor in (("escuro", "GrosDark", "Breeze_Light"), ("claro", "GrosLight", "breeze_cursors")):
        base = saida / f"{R}/plasma/look-and-feel/org.gros.{modo}"
        md = json.loads((base / "metadata.json").read_text(encoding="utf-8"))
        assert md["KPackageStructure"] == "Plasma/LookAndFeel" and md["KPlugin"]["Id"] == f"org.gros.{modo}"
        d = (base / "contents/defaults").read_text()
        assert f"ColorScheme={esquema}" in d and "Image=GROS" in d and f"cursorTheme={cursor}" in d
        assert f"Theme=org.gros.{modo}" in d                                   # splash próprio
        js = (base / "contents/layouts/org.kde.plasma.desktop-layout.js").read_text()
        assert "@" not in js
    kg = (saida / "xdg/kdeglobals").read_text()
    for linha in ("LookAndFeelPackage=org.gros.escuro", "AutomaticLookAndFeel=true",
                  "DefaultDarkLookAndFeel=org.gros.escuro", "DefaultLightLookAndFeel=org.gros.claro"):
        assert linha in kg, linha


def test_favoritos_do_plano(saida):
    fav = (saida / "raiz/etc/xdg/kicker-extra-favoritesrc").read_text(encoding="utf-8")
    linha = next(l for l in fav.splitlines() if l.startswith("Prepend="))
    # o Kicker 6.6 lê com KConfigGroup::readXdgListEntry (kastatsfavoritesmodel.cpp): ponto e vírgula, com um no fim
    assert linha.endswith(";") and "," not in linha
    ids = linha.split("=", 1)[1].split(";")[:-1]
    # plano 6.6: Konsole, Dolphin, Firefox, VS Code, RViz, Gazebo, Claude — nesta ordem
    assert ids == ["org.kde.konsole.desktop", "org.kde.dolphin.desktop", "preferred://browser", "code.desktop",
                   "gros-rviz2.desktop", "gros-gazebo.desktop", "org.gros.operador.desktop"]


def test_favoritos_do_gros_existem_nos_pacotes():
    """Contrato tema × pacotes: o Plasma descarta calado favorito que não existe. Todo favorito do GROS
    (gros-*, org.gros.*) tem de ser um .desktop que algum pacote instala; os de fora (Konsole, Dolphin,
    VS Code, navegador preferido) vêm do Ubuntu ou do fornecedor."""
    instalados = {p.name for p in RAIZ.glob("packages/*/raiz/usr/share/applications/*.desktop")}
    do_gros = [f for f in identidade.FAVORITOS if f.startswith(("gros-", "org.gros."))]
    assert len(do_gros) == 3, do_gros                   # RViz, Gazebo e Claude (plano 6.6)
    faltam = [f for f in do_gros if f not in instalados]
    assert not faltam, f"favoritos sem .desktop em packages/*/raiz/usr/share/applications: {faltam}"
    # o do Claude é o que tem o Meta+C (o mesmo atalho do plano 6.6)
    cp = configparser.ConfigParser(interpolation=None)
    cp.optionxform = str
    cp.read(RAIZ / "packages/gros-agent/raiz/usr/share/applications/org.gros.operador.desktop", encoding="utf-8")
    assert cp["Desktop Entry"]["X-KDE-Shortcuts"] == "Meta+C"


def _jpeg(arq: Path) -> tuple[tuple[int, int], set[int]]:
    """(largura, altura) e os marcadores do cabeçalho: E1 a EF e FE são onde EXIF, XMP, IPTC, perfil e comentário moram."""
    b, i, marcas, tam = arq.read_bytes(), 2, set(), None
    assert b[:2] == b"\xff\xd8" and b[-2:] == b"\xff\xd9", arq
    while b[i + 1] != 0xDA:
        assert b[i] == 0xFF, arq
        marcas.add(b[i + 1])
        if b[i + 1] in (0xC0, 0xC2):
            tam = (int.from_bytes(b[i + 7:i + 9], "big"), int.from_bytes(b[i + 5:i + 7], "big"))
        i += 2 + int.from_bytes(b[i + 2:i + 4], "big")
    return tam, marcas


def test_papel_padrao_no_gros_theme(saida):
    raiz = saida / f"{R}/wallpapers/GROS"
    assert json.loads((raiz / "metadata.json").read_text(encoding="utf-8"))["KPlugin"]["Id"] == "GROS" == parede.PADRAO.id
    pacote = (saida / "identidade-pacote.txt").read_text(encoding="utf-8").split()
    for modo, pasta in (("claro", "images"), ("escuro", "images_dark")):              # images_dark = troca automática no tema escuro
        for w, h in ((3840, 2160), (2560, 1440), (1920, 1080), (2560, 1600), (3440, 1440), (1600, 1200)):
            rel = f"{R}/wallpapers/GROS/contents/{pasta}/{w}x{h}.jpg"
            assert rel in pacote and (saida / rel).read_bytes() == parede.arquivo(parede.PADRAO, modo, (w, h)).read_bytes()
    assert not [p for p in pacote if "/wallpapers/" in p and "/GROS/" not in p]        # os outros são do gros-wallpapers


def test_as_22_imagens_estao_nos_pares():
    """Toda imagem do repositório aparece para escolher, no lado certo, e nenhum par fica sem uma das duas."""
    imagens = {p.name for p in parede.IMAGENS.iterdir()}
    assert len(imagens) == 22 and imagens == {i for p in parede.PAPEIS for i in (p.escuro, p.claro)}
    assert all(p.escuro.startswith("escuro-") and p.claro.startswith("claro-") for p in parede.PAPEIS)
    assert all(p.escuro.split("-")[1:-1] == p.claro.split("-")[1:-1] for p in parede.PAPEIS)      # mesma pose
    assert len({p.id for p in parede.PAPEIS}) == len({p.nome for p in parede.PAPEIS}) == len({p.escuro for p in parede.PAPEIS}) == 12


def test_imagens_no_tamanho_certo_e_sem_metadado():
    """O repositório é público: nem EXIF, nem XMP, nem nome de gerador. E o total cabe no combinado (60 MB)."""
    total = 0
    for pasta in parede.IMAGENS.iterdir():
        assert {p.name for p in pasta.iterdir()} == {f"{w}x{h}.jpg" for w, h in parede.TAMANHOS}
        for arq in pasta.iterdir():
            tam, marcas = _jpeg(arq)
            assert f"{tam[0]}x{tam[1]}" == arq.stem, arq
            assert not marcas & {*range(0xE1, 0xF0), 0xFE}, (arq, marcas)
            total += arq.stat().st_size
    assert total < 60e6, total


def test_pacote_dos_outros_papeis(tmp_path):
    subprocess.run([sys.executable, str(RAIZ / "theme/parede.py"), str(tmp_path)], check=True)
    pastas = sorted((tmp_path / "usr/share/wallpapers").iterdir())
    assert [p.name for p in pastas] == sorted(p.id for p in parede.PAPEIS[1:]) and len(pastas) == 11
    for papel in parede.PAPEIS[1:]:
        raiz = tmp_path / "usr/share/wallpapers" / papel.id
        md = json.loads((raiz / "metadata.json").read_text(encoding="utf-8"))["KPlugin"]
        assert (md["Id"], md["Name"]) == (papel.id, papel.nome) and md["Name"].startswith("GROS Onça ")
        for modo, pasta in parede.PASTAS.items():
            for t in parede.TAMANHOS:
                assert (raiz / f"contents/{pasta}/{t[0]}x{t[1]}.jpg").read_bytes() == parede.arquivo(papel, modo, t).read_bytes()


def test_calamares(saida):
    desc = (saida / "calamares/branding/gros/branding.desc").read_text(encoding="utf-8")
    e = tokens()["temas"]["escuro"]
    assert "componentName: gros" in desc
    assert f'SidebarBackground:    "{e["secundaria"]}"' in desc and f'SidebarTextCurrent:   "{e["primaria"]}"' in desc
    for img in re.findall(r'"([a-z]+\.png)"', desc):
        assert f"calamares/branding/gros/{img}" in (saida / "identidade-esperados.txt").read_text()
    assert (RAIZ / "iso/ganchos/vivo-50-identidade.sh").exists()
    # nada de branding com cor à mão sobrando no iso/
    assert not (RAIZ / "iso/calamares/branding/gros/branding.desc").exists()
    # o gancho da ISO leva tudo o que a geração produz para a marca (menos as fontes SVG)
    pasta = saida / "calamares/branding/gros"
    gerados = {p.name for p in pasta.iterdir() if p.is_file()} | {
        Path(l).name for l in (saida / "identidade-esperados.txt").read_text().split() if l.startswith("calamares/")}
    lista = re.search(r'^_arqs="([^"]+)"$', (RAIZ / "iso/ganchos/vivo-50-identidade.sh").read_text(encoding="utf-8"), re.M)
    assert set(lista.group(1).split()) == gerados


def _python_qt(codigo: str, *args) -> str:
    """Roda um trecho com PyQt6 sem tela, num processo próprio (o Qt só aceita uma aplicação por processo)."""
    if subprocess.run([sys.executable, "-c", "import PyQt6.QtWidgets, PyQt6.QtQuick"], capture_output=True).returncode:
        pytest.skip("PyQt6 ausente (python3-pyqt6, python3-pyqt6.qtquick)")
    r = subprocess.run([sys.executable, "-c", codigo, *map(str, args)], capture_output=True, text=True, timeout=120,
                       env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software"})
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_calamares_legenda_das_particoes_legivel(saida):
    """Na VM (23/11/2026) o nome das partições saiu preto no fundo quase preto. O Calamares pinta o nome em Qt::black
    fixo e o fundo com palette().window(): o stylesheet.qss tem de chegar nesse fundo e na cor do "EFI"/"GPT"."""
    qss = saida / "calamares/branding/gros/stylesheet.qss"
    t = tokens()["temas"]
    escuro, claro = t["escuro"], t["claro"]
    assert gerar.contraste(identidade.CALAMARES_LEGENDA_NOME, escuro["fundo"]) < 1.2       # o defeito
    assert gerar.contraste(identidade.CALAMARES_LEGENDA_NOME, claro["fundo"]) >= 7
    assert gerar.contraste("#4D4D4D", escuro["fundo"]) < 4.5 <= gerar.contraste(escuro["texto_secundario"], escuro["fundo"])
    # as mesmas chamadas do PartitionLabelsView.cpp e do BootInfoWidget.cpp (3.3.14), com o Qt de verdade
    codigo = """
import sys
from PyQt6.QtCore import QModelIndex, QRect
from PyQt6.QtGui import QColor, QPainter, QPalette
from PyQt6.QtWidgets import QAbstractItemView, QApplication, QLabel, QVBoxLayout, QWidget
qss, fundo, texto = sys.argv[1:]
app = QApplication(sys.argv[:1])
p = QPalette(); p.setColor(QPalette.ColorRole.Window, QColor(fundo)); p.setColor(QPalette.ColorRole.WindowText, QColor(texto))
app.setPalette(p)
class PartitionLabelsView(QAbstractItemView):
    def __init__(self, pai):
        super().__init__(pai); self.setObjectName("partitionLabel"); self.setFrameStyle(0)
    def paintEvent(self, ev):
        q = QPainter(self.viewport()); q.fillRect(self.rect(), self.palette().window()); q.end()
    def visualRect(self, i): return QRect()
    def scrollTo(self, i, d=None): pass
    def indexAt(self, pt): return QModelIndex()
    def horizontalOffset(self): return 0
    def verticalOffset(self): return 0
    def moveCursor(self, a, m): return QModelIndex()
    def setSelection(self, r, f): pass
    def visualRegionForSelection(self, s):
        from PyQt6.QtGui import QRegion
        return QRegion()
janela = QWidget(); c = QVBoxLayout(janela)
vista = PartitionLabelsView(janela); c.addWidget(vista)
rotulos = []
for nome in ("bootInfoLabel", "deviceInfoLabel"):
    r = QLabel("EFI", janela); r.setObjectName(nome); r.setAutoFillBackground(True)
    pr = QPalette(); pr.setBrush(QPalette.ColorRole.WindowText, QColor("#4D4D4D")); r.setPalette(pr)
    c.addWidget(r); rotulos.append(r)
janela.setStyleSheet(open(qss, encoding="utf-8").read())
janela.resize(400, 300); janela.show(); app.processEvents()
foto = janela.grab().toImage()
o = vista.geometry()
print(foto.pixelColor(o.center()).name(), foto.pixelColor(2, 2).name(),
      *[r.palette().color(QPalette.ColorRole.WindowText).name() for r in rotulos])
"""
    vazio = saida / "vazio.qss"
    vazio.write_text("")
    try:
        antes = _python_qt(codigo, vazio, escuro["fundo"], escuro["texto"]).upper().split()
    finally:
        vazio.unlink()
    assert antes == [escuro["fundo"].upper()] * 2 + ["#4D4D4D"] * 2
    depois = _python_qt(codigo, qss, escuro["fundo"], escuro["texto"]).upper().split()
    assert depois == [claro["fundo"].upper(), escuro["fundo"].upper()] + [escuro["texto_secundario"].upper()] * 2


def test_calamares_slides_ocupam_a_tela_toda(saida, tmp_path):
    """Na VM o slide tinha uma borda branca larga: o Slide do Calamares só cobre 90% x 70% e o QQuickWidget é branco.
    Desenha os três slides com a geometria do Slide de verdade e confere as bordas."""
    import galeria  # noqa: PLC0415 — theme/ já está no sys.path
    pasta = tmp_path / "marca"
    shutil.copytree(saida / "calamares/branding/gros", pasta)
    codigo = """
import sys
from PyQt6.QtCore import QEventLoop, QMetaObject, QTimer, QUrl
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQuick import QQuickView
qml, mod, larg, alt = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
app = QGuiApplication(sys.argv[:1])
v = QQuickView(); v.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView); v.resize(larg, alt)
v.engine().addImportPath(mod); v.setSource(QUrl.fromLocalFile(qml))
assert v.status() == QQuickView.Status.Ready, [e.toString() for e in v.errors()]
v.show()
def espera(ms):
    l = QEventLoop(); QTimer.singleShot(ms, l.quit); l.exec()
espera(500)
for n in range(3):
    f = v.grabWindow()
    pontos = [(x, y) for x in (1, larg // 2, larg - 2) for y in (1, alt // 10, alt - 2)]
    cores = {f.pixelColor(x * f.width() // larg, y * f.height() // alt).name() for x, y in pontos}
    tons = {f.pixelColor(x, y).name() for x in range(0, f.width(), 3) for y in range(0, f.height(), 3)}
    print(",".join(sorted(cores)), len(tons))
    QMetaObject.invokeMethod(v.rootObject(), "goToNextSlide"); espera(200)
"""
    linhas = _python_qt(codigo, pasta / "show.qml", galeria.mock_calamares(tmp_path), *galeria.SLIDE_PX).splitlines()
    fundo = tokens()["temas"]["escuro"]["fundo"].lower()
    assert len(linhas) == 3
    for i, l in enumerate(linhas):
        cores, tons = l.split()
        assert cores == fundo, f"slide {i + 1}: bordas {cores}, esperado {fundo}"
        assert int(tons) > 3, f"slide {i + 1} sem texto"


def test_traducao_do_calamares(tmp_path):
    """O Resumo do instalador em pt_BR mostra "para 1" no lugar do fuso e do modelo do teclado: a tradução do pacote
    perdeu o %. Aqui, um .qm de mentira embutido como o rcc do Qt 6 embute (tamanho + zstd); a leitura pelo
    Calamares de verdade é do tests/identidade-chroot.sh."""
    try:
        from compression import zstd  # noqa: PLC0415
    except ImportError:
        pytest.skip("precisa de Python 3.14 (compression.zstd)")
    assinatura = bytes.fromhex("3cb86418caef9c95cd211cbf60a1bddd")

    def qm(*frases):         # cada texto com o comprimento na frente, como no .qm
        return assinatura + b"".join(len(t := f.encode("utf-16-be")).to_bytes(4, "big") + t for f in frases)
    com_defeito = qm("Configure timezone para 1", "Próximo", "modelo teclado foi configurado para 1")
    certo = qm("Fuso horário definido: %1", "Próximo", "Modelo do teclado configurado para %1")
    outra = qm("Definir fuso para %1", "Siguiente")
    binario, saida = tmp_path / "calamares", tmp_path / "lang" / "calamares_pt_BR.qm"
    prog = [sys.executable, str(RAIZ / "iso/traducao-calamares.py"), str(binario), str(saida)]

    def embutir(*qms, comprimir=True):
        partes = [zstd.compress(q) if comprimir else q for q in qms]
        lixo = b"\x7fELF" + bytes.fromhex("28b52ffd") + b"nada" * 10      # os 4 bytes do zstd por acaso
        binario.write_bytes(lixo + b"".join(len(x).to_bytes(4, "big") + x for x in partes) + b"\0" * 50)

    for comprimir in (True, False):
        embutir(outra, com_defeito, comprimir=comprimir)
        subprocess.run(prog, check=True)
        assert saida.read_bytes() == certo
        saida.unlink()
    # pacote sem o defeito (corrigido no Ubuntu): não escreve nada e avisa; a ISO segue com a tradução do pacote
    embutir(outra, certo)
    r = subprocess.run(prog, capture_output=True, text=True)
    assert r.returncode == 3 and "nada a consertar" in r.stderr and not saida.exists()


# ---------------------------------------------------------------- só cores dos tokens

def _hexes(arquivo: Path) -> set[str]:
    return {"#" + h.upper() for h in HEX.findall(arquivo.read_text(encoding="utf-8"))}


def test_so_cores_dos_tokens(saida):
    permitidas = identidade.cores_dos_tokens(tokens())
    permitidas |= {c.upper() for t in tokens()["temas"].values() for par in t["_terminal"] for c in par}
    vistos = 0
    for arq in saida.rglob("*"):
        if arq.is_file() and arq.suffix in TEXTO and arq.name != "contraste.md":
            fora = _hexes(arq) - permitidas
            assert not fora, f"{arq.relative_to(saida)} usa cor fora dos tokens: {sorted(fora)}"
            vistos += 1
    assert vistos > 80


def test_modelos_nao_tem_cor():
    """Regra 2: tema nunca à mão. Os modelos só têm marcadores @papel@."""
    for arq in (RAIZ / "theme" / "modelos").rglob("*"):
        if arq.is_file():
            assert not HEX.findall(arq.read_text(encoding="utf-8")), arq


def test_contraste_das_combinacoes_usadas():
    ruins = [f"[{m}] {onde}: {r:.2f} < {mi}" for m, _, _, r, mi, onde in identidade.combinacoes(tokens()) if r < mi]
    assert not ruins, ruins


def test_ambar_so_preenche_no_tema_claro(saida):
    """Regra 6.2.1: no claro, âmbar nunca é texto nem traço fino."""
    c = tokens()["temas"]["claro"]
    ambar = c["primaria"].upper()
    claros = [*saida.rglob("*claro*.svg"), *saida.glob(f"{R}/plasma/look-and-feel/org.gros.claro/**/*.svg")]
    assert len(claros) >= 4
    for svg in claros:
        t = svg.read_text(encoding="utf-8").upper()
        for m in re.finditer(r"<TEXT[^>]*>", t):
            assert ambar not in m.group(0), svg                  # nunca texto em âmbar
        assert f'STROKE="{ambar}"' not in t, svg                 # nem traço
    # a onça âmbar só vai em fundo claro com a placa escura atrás
    placa = f'fill="{tokens()["temas"]["escuro"]["fundo"]}"'
    for rel in (f"{R}/gros/marca/nome-claro.svg", f"{R}/sddm/themes/gros/marca-claro.svg", f"{R}/icons/hicolor/scalable/apps/gros.svg",
                f"{R}/plasma/look-and-feel/org.gros.claro/contents/splash/images/marca.svg", "calamares/branding/gros/fonte/icon.svg"):
        assert re.search(r"<rect [^>]*" + placa, (saida / rel).read_text(encoding="utf-8")), rel
    qml = (saida / f"{R}/sddm/themes/gros/Main.qml").read_text(encoding="utf-8")
    claro = qml.split('"claro": {', 1)[1].split("}", 1)[0]
    assert f'"foco": "{c["link"]}"' in claro                     # foco no claro = link (6.2.2), não âmbar


# ---------------------------------------------------------------- a onça (ADR 0053)

def _marca():
    return identidade.arte_marca(tokens())


def _coberto(d, caixa, lado):
    """Pinta um caminho SVG (M, L, C e Z, regra par-ímpar) sem ferramenta de fora: os quadradinhos cobertos de uma grade lado x lado
    posta sobre a caixa (x, y, largura)."""
    x0, y0, largura = caixa
    linhas = [[] for _ in range(lado)]
    pontos, ini = [], None

    def reta(p, q):
        (xa, ya), (xb, yb) = (((x - x0) * lado / largura, (y - y0) * lado / largura) for x, y in sorted((p, q), key=lambda v: v[1]))
        for y in range(max(0, math.ceil(ya - .5)), min(lado, math.ceil(yb - .5))):
            linhas[y].append(xa + (y + .5 - ya) * (xb - xa) / (yb - ya))
    for c, n in re.findall(r"([A-Z])([^A-Z]*)", d):
        v = [float(x) for x in n.split()]
        v = list(zip(v[::2], v[1::2]))
        assert c in "MLCZ", c
        if c == "M":
            assert ini is None or ini == pontos[-1], "laço aberto"
            ini, pontos = v[0], v
            continue
        fim = [ini] if c == "Z" else v if c == "L" else [
            tuple((1 - t) ** 3 * a + 3 * t * (1 - t) ** 2 * b + 3 * t * t * (1 - t) * e + t ** 3 * f for a, b, e, f in zip(pontos[-1], *v))
            for t in (k / 12 for k in range(1, 13))]
        for q in fim:
            reta(pontos[-1], q)
            pontos.append(q)
    cheios = set()
    for y, xs in enumerate(linhas):
        xs.sort()
        assert len(xs) % 2 == 0
        for a, b in zip(xs[::2], xs[1::2]):
            cheios |= {(x, y) for x in range(max(0, math.ceil(a - .5)), min(lado, math.ceil(b - .5)))}
    return cheios


def _rosto(svg):
    return re.findall(r' d="([^"]*)"', svg)[0]


@pytest.mark.parametrize("peca,lado", [("logo", onca.NA_PLACA), ("simbolo", onca.SEM_PLACA), ("mono", onca.SEM_PLACA), ("nome-escuro", onca.SEM_PLACA),
                                       ("nome-claro", onca.NA_PLACA)])
def test_rosto_e_o_da_imagem_do_gustavo(peca, lado):
    """Decisão 14: a logo é a imagem dele. A máscara é a imagem reduzida (theme/tracar.py --mascara); tem de coincidir em 99%."""
    arq = RAIZ / "tests/dados/logo-mascara.png"
    n, _ = _png.dimensoes(arq)
    imagem = {(i % n, i // n) for i, q in enumerate(_png.pixels(arq)) if q[0] > 127}
    desenho = _coberto(_rosto(_marca()[peca]), (24 - lado / 2, 24 - lado / 2, lado), n)
    assert len(imagem) > .4 * n * n
    assert len(imagem & desenho) / len(imagem | desenho) >= .99


def test_logo_do_leia_me():
    """docs/logo.svg é a do gerador. Mudou a cor ou o desenho? Copie de novo theme/saida/raiz/usr/share/gros/marca/logo.svg."""
    assert (RAIZ / "docs/logo.svg").read_text(encoding="utf-8") == _marca()["logo"]
    assert 'src="docs/logo.svg"' in (RAIZ / "README.md").read_text(encoding="utf-8")


def test_onde_a_logo_entra(saida):
    """Lançador do painel, 'Sobre este sistema' e o Boas-vindas (janela, menu e início da sessão) pedem o ícone gros."""
    for modo in ("escuro", "claro"):
        layout = (saida / f"{R}/plasma/look-and-feel/org.gros.{modo}/contents/layouts/org.kde.plasma.desktop-layout.js").read_text(encoding="utf-8")
        assert 'lancador.writeConfig("icon", "gros")' in layout
    assert "LogoPath=/usr/share/icons/hicolor/scalable/apps/gros.svg\n" in (saida / "raiz/etc/xdg/kcm-about-distrorc").read_text(encoding="utf-8")
    bv = RAIZ / "packages/gros-boas-vindas/raiz"
    for d in ("etc/xdg/autostart", "usr/share/applications"):
        assert re.search(r"^Icon=gros$", (bv / d / "gros-boas-vindas.desktop").read_text(encoding="utf-8"), re.M), d
    janela = (RAIZ / "tools/boas-vindas/boasvindas/janela.py").read_text(encoding="utf-8")
    assert set(re.findall(r'setWindowIcon\(QIcon\.fromTheme\("([^"]+)"', janela)) == {"gros"}


def test_arte_sai_igual_em_duas_geracoes(saida, tmp_path):
    """Num processo novo, sem o que ficou guardado na memória deste."""
    subprocess.run([sys.executable, str(RAIZ / "theme/gerar.py"), "--saida", str(tmp_path)], check=True, capture_output=True,
                   env={**os.environ, "GROS_SEM_RASTER": "1", "PYTHONHASHSEED": "7", "PYTHONUTF8": "1"})
    svgs = {p.relative_to(saida): p.read_bytes() for p in saida.rglob("*.svg")}
    assert len(svgs) > 40 and svgs == {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob("*.svg")}


def test_arte_sem_cor_escrita():
    """Nem no código do gerador: cor entra por parâmetro (opacidade pode)."""
    assert not re.search(r"#[0-9A-Fa-f]{3,8}\b", (RAIZ / "theme/onca.py").read_text(encoding="utf-8"))
    t = tokens()
    t["temas"]["escuro"]["primaria"] = "#00AA00"                              # token trocado chega em toda parte
    assert all("#00AA00" in s or n.startswith("mono") for n, s in identidade.arte_marca(t).items())


@pytest.mark.parametrize("px", [16, 22, 24])
def test_tamanho_de_barra_tem_desenho_proprio(saida, px):
    """16, 22 e 24 px: o desenho feito na grade do pixel, com placa e cabeça, no gros e no gros-symbolic."""
    m = _marca()
    assert f'viewBox="0 0 {px} {px}"' in m[f"logo-{px}"] and "<rect" in m[f"logo-{px}"]
    ic = saida / f"{R}/icons/hicolor"
    assert (ic / f"fonte/gros-{px}.svg").read_text(encoding="utf-8") == m[f"logo-{px}"]
    assert (ic / f"{px}x{px}/apps/gros-symbolic.svg").read_text(encoding="utf-8") == m[f"mono-{px}"]
    miudo = _rosto(m[f"logo-{px}"])
    assert miudo == _rosto(m[f"mono-{px}"]) and miudo.count("M") < _rosto(m["logo"]).count("M")          # as manchas saem
    # e é o MESMO rosto: a caixa é a da grade, e a silhueta (tudo o que está entre a primeira e a última peça da linha) bate com a do grande
    n, lado = 88, 20 if px > 16 else 14
    canto = (px - lado) / 2

    def silhueta(d, caixa):
        ys = {}
        for x, y in _coberto(d, caixa, n):
            a, b = ys.get(y, (x, x))
            ys[y] = min(a, x), max(b, x)
        return {(x, y) for y, (a, b) in ys.items() for x in range(a, b + 1)}
    pequeno, grande = silhueta(miudo, (canto, canto, lado)), silhueta(_rosto(m["logo"]), (24 - onca.NA_PLACA / 2,) * 2 + (onca.NA_PLACA,))
    assert len(pequeno & grande) / len(pequeno | grande) >= .93


def test_icone_de_uma_cor_segue_o_tema(saida):
    """O Plasma troca o estilo current-color-scheme pela cor do tema; o GTK pinta o -symbolic. Cor fixa no desenho impediria."""
    for arq in (saida / f"{R}/icons/hicolor").rglob("gros-symbolic.svg"):
        s = arq.read_text(encoding="utf-8")
        assert 'id="current-color-scheme"' in s and re.findall(r'fill="([^"]+)"', s) == ["currentColor"] and 'class="ColorScheme-Text"' in s


def test_logo_do_instalador_tem_margem(saida):
    """O Calamares encosta a logo da barra lateral no alto da janela: sem margem no desenho, as orelhas tocam a borda."""
    logo = (saida / "calamares/branding/gros/fonte/logo.svg").read_text(encoding="utf-8")
    assert '<svg x="4" y="4" width="40" height="40" viewBox="0 0 48 48">' in logo and _rosto(logo) == _rosto(_marca()["simbolo"])


def test_trocar_de_arte_e_trocar_duas_funcoes(tmp_path, monkeypatch):
    """O Gustavo pode mandar outra imagem (ADR 0053): com arte_marca e arte_papel devolvendo outra coisa, inclusive um PNG
    embrulhado em SVG, não sobra onça em lugar nenhum."""
    foto = '<image href="data:image/png;base64,iVBORw0KGgo=" width="100%" height="100%" preserveAspectRatio="xMaxYMid slice"/>'

    def outra(caixa):
        return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {caixa}">{foto}</svg>\n'
    nomes = list(_marca())
    monkeypatch.setattr(identidade, "arte_marca", lambda t: {n: outra("144 48" if n.startswith("nome") else "48 48") for n in nomes})
    outro = tmp_path.parent / "outro-papel.jpg"
    outro.write_bytes(b"outro papel")
    monkeypatch.setattr(identidade, "arte_papel", lambda modo, tamanho: outro)
    for modulo, funcao in ((onca, "desenhos"), (parede, "arquivo")):
        monkeypatch.setattr(modulo, funcao, lambda *a, **k: pytest.fail("alguém usa a onça por fora"))
    gerar.gerar(RAIZ / "distro.conf", tmp_path, raster=False)
    com_foto = {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*.svg") if foto in p.read_text(encoding="utf-8")}
    for rel in (f"{R}/icons/hicolor/scalable/apps/gros.svg", f"{R}/icons/hicolor/fonte/gros-16.svg", f"{R}/sddm/themes/gros/marca-claro.svg",
                f"{R}/plymouth/themes/gros/fonte/watermark.svg", f"{R}/grub/themes/gros/fonte/fundo.svg", "calamares/branding/gros/fonte/icon.svg",
                "galeria/logo.svg"):
        assert rel in com_foto, rel
    imagens = list(tmp_path.rglob("*.jpg"))
    assert len(imagens) == 2 * len(identidade.PAPEIS) and all(p.read_bytes() == b"outro papel" for p in imagens)
    b64 = base64.b64encode(b"outro papel").decode()                                   # e as prévias do login e dos temas globais
    assert sum(b64 in p.read_text(encoding="utf-8") for p in tmp_path.rglob("previa.svg")) == 3


def test_nome_novo_pede_letras_novas():
    t = tokens()
    t["distro"]["nome"] = "OUTRO"
    with pytest.raises(ValueError, match="letras"):
        identidade.arte_marca(t)


def test_nada_das_opcoes_antigas(saida):
    assert not [p for p in saida.rglob("*opcao*")] and not [p for p in saida.rglob("*wallpaper-*")]
    assert "opcao-" not in (saida / "identidade-pacote.txt").read_text()


def _reduzido(arq: Path, w: int, h: int) -> list[tuple[int, int, int]]:
    """Os pixels da imagem encolhida para w x h (ImageMagick; só na forja e na CI)."""
    if not shutil.which("identify"):                 # o "convert" do Windows é outro programa
        pytest.skip("sem ImageMagick")
    b = subprocess.run(["convert", str(arq), "-resize", f"{w}x{h}!", "-depth", "8", "rgb:-"], check=True, capture_output=True).stdout
    return list(zip(b[::3], b[1::3], b[2::3]))


@pytest.mark.parametrize("nome", sorted(p.name for p in parede.IMAGENS.iterdir()))
def test_papel_inteiro_e_legivel_em_cada_proporcao(nome):
    """Em cada recorte: o âmbar (olho ou contorno) aparece e não encosta em borda nenhuma, então nada dele foi cortado; a imagem é
    clara ou escura de verdade; e a primeira coluna de ícones, à esquerda, cai em fundo liso."""
    for w, h in parede.TAMANHOS:
        lw, lh = round(300 * w / h), 300
        px = _reduzido(parede.IMAGENS / nome / f"{w}x{h}.jpg", lw, lh)
        luz = sorted((2 * r + 7 * g + b) // 10 for r, g, b in px)
        assert luz[len(luz) // 2] > 200 if nome.startswith("claro") else luz[len(luz) // 2] < 50, (nome, w, h)
        ambar = [(i % lw, i // lw) for i, (r, g, b) in enumerate(px) if r - b > 90]
        assert len(ambar) >= 8, (nome, w, h, len(ambar))
        assert all(.05 * lh < y < .95 * lh and .04 * lw < x < .98 * lw for x, y in ambar), (nome, w, h)
        canto = sorted(sum(px[y * lw + x]) / 3 for y in range(lh) for x in range(round(.08 * lw)))
        assert canto[len(canto) * 98 // 100] - canto[len(canto) * 2 // 100] < 40, (nome, w, h)


@pytest.mark.parametrize("modo", ["escuro", "claro"])
def test_olho_do_padrao_esta_onde_o_codigo_diz(modo):
    """parede.OLHO, que o teste do cartão do login e o tests/identidade-chroot.sh usam, bate com as imagens."""
    for w, h in parede.TAMANHOS:
        lw, lh = round(400 * w / h), 400
        px = _reduzido(parede.arquivo(parede.PADRAO, modo, (w, h)), lw, lh)
        xs, ys = zip(*((i % lw, i // lw) for i, (r, g, b) in enumerate(px) if r - b > 90))
        dx, y = parede.OLHO[modo]
        assert abs(lw - (min(xs) + max(xs)) / 2 - dx * lh) < 4 and abs((min(ys) + max(ys)) / 2 - y * lh) < 4, (w, h)
        assert (max(xs) - min(xs)) / 2 <= parede.OLHO_MEIO * lh


# ---------------------------------------------------------------- PNG de verdade (forja/CI)

def test_pngs_gerados(saida_raster):
    s = saida_raster
    for rel in (s / "identidade-esperados.txt").read_text().split():
        assert (s / rel).stat().st_size > 0, rel
    assert _png.dimensoes(s / f"{R}/icons/hicolor/16x16/apps/gros.png") == (16, 16)


def _fracao_em_tokens(png: Path, permitidas: set[tuple[int, int, int]]) -> float:
    px = [p for p in _png.pixels(png) if p[3] == 255]
    return sum(1 for p in px if p[:3] in permitidas) / max(1, len(px))


def test_pngs_usam_cores_dos_tokens(saida_raster):
    """Fora a suavização das bordas, o pixel é cor de token."""
    perm = {gerar.rgb(c) for c in identidade.cores_dos_tokens(tokens())}
    s = saida_raster
    for rel, minimo in ((f"{R}/icons/hicolor/256x256/apps/gros.png", 0.90),
                        (f"{R}/grub/themes/gros/escolha_c.png", 1.0),
                        (f"{R}/grub/themes/gros/menu_c.png", 1.0),
                        (f"{R}/plymouth/themes/gros/entry.png", 0.90)):
        f = _fracao_em_tokens(s / rel, perm)
        assert f >= minimo, f"{rel}: só {f:.0%} dos pixels são cor de token"


@pytest.mark.parametrize("px", [16, 22, 24])
def test_icone_de_barra_tem_placa_e_cabeca(saida_raster, px):
    """No tamanho de barra o ícone ainda tem a placa escura nos cantos, a cabeça âmbar, e olhos e nariz abertos nela."""
    t = tokens()["temas"]["escuro"]
    ambar, placa = gerar.rgb(t["primaria"]), gerar.rgb(t["fundo"])
    p = _png.pixels(saida_raster / f"{R}/icons/hicolor/{px}x{px}/apps/gros.png")
    perto = lambda q, c: q[3] > 200 and sum(abs(a - b) for a, b in zip(q[:3], c)) < 90  # noqa: E731
    cabeca, escuro = [i for i, q in enumerate(p) if perto(q, ambar)], [i for i, q in enumerate(p) if perto(q, placa)]
    assert len(cabeca) >= .3 * px * px and len(escuro) >= .2 * px * px, (len(cabeca), len(escuro))
    miolo = [i for i in escuro if .25 * px <= i % px < .75 * px and .3 * px <= i // px < .75 * px]
    assert len(miolo) >= 4, miolo                                             # olhos e nariz não viraram borrão
    assert all(abs(a - b) <= 8 for y in range(px) for a, b in zip(p[y * px + px // 2 - 1], p[y * px + px // 2]))      # simétrico


def test_fundo_do_grub_e_liso(saida_raster, tmp_path):
    """Só a cor de fundo e o nome no alto: o papel de parede atrás do menu cortaria o olho em 800x600."""
    from collections import Counter
    e = tokens()["temas"]["escuro"]
    if not identidade.rasterizador():
        pytest.skip("sem rsvg-convert")
    identidade.rasterizar(saida_raster / f"{R}/grub/themes/gros/fonte/fundo.svg", tmp_path / "f.png", 960, 540)
    fundo = Counter(_png.pixels(tmp_path / "f.png"))
    cor, n = fundo.most_common(1)[0]
    assert cor[:3] == gerar.rgb(e["fundo"]) and n > .98 * 960 * 540
    assert fundo[(*gerar.rgb(e["primaria"]), 255)] > 60 and fundo[(*gerar.rgb(e["texto"]), 255)] > 60


def test_grub_imagens_em_png_com_canto_transparente(saida_raster):
    """O tema do GRUB é todo PNG que o leitor do GRUB lê (8 bits, RGB/RGBA, sem entrelaçamento). As peças de
    9 partes têm o canto de fora transparente: o canto arredondado mostra o papel de parede atrás do menu
    (em JPEG ele saía pintado de uma cor fixa, e as cores passavam por compressão com perda)."""
    gb = saida_raster / f"{R}/grub/themes/gros"
    assert not list(gb.glob("*.jp*g")), "sobrou JPEG da versão antiga do tema"
    pngs = sorted(gb.glob("*.png"))
    assert len(pngs) == 1 + 4 * 9, [p.name for p in pngs]
    for p in pngs:
        _, _, bits, tipo, entrel = _png.cabecalho(p)
        assert bits == 8 and tipo in (2, 6) and entrel == 0, p.name
    assert _png.dimensoes(gb / "fundo.png") == (1920, 1080)
    assert identidade.leitores_do_tema(gb) == {"png"}           # o que o 00_header vai pedir com insmod
    for prefixo in ("menu", "escolha", "barra", "terminal_box"):
        canto = _png.pixels(gb / f"{prefixo}_nw.png")
        assert canto[0][3] == 0, f"{prefixo}_nw: canto de fora não é transparente"
        assert canto[-1][3] == 255, f"{prefixo}_nw: lado de dentro não é opaco"
        assert all(p[3] == 255 for p in _png.pixels(gb / f"{prefixo}_c.png")), prefixo


def test_modulo_embutido():
    """A procura do módulo dentro do binário é a do 'strings -n 3 | grep -x': nome isolado, de qualquer tamanho."""
    binario = b"\x7fELF\x00\x01png\x00\x00jpeg\x00gfxmenu\x02xpngx\x00video/readers/png.c\x00"
    assert identidade.modulo_embutido(binario, "png") and identidade.modulo_embutido(binario, "jpeg")
    assert identidade.modulo_embutido(binario, "gfxmenu")
    assert not identidade.modulo_embutido(b"\x00xpngx\x00video/readers/png.c\x00pngs\x00", "png")
    assert not identidade.modulo_embutido(b"\x00jpeg\x00", "tga")


GRUB_ASSINADO = Path("/usr/lib/grub/x86_64-efi-signed")


@pytest.mark.parametrize("imagem", ["grubx64.efi.signed", "gcdx64.efi.signed"])
def test_grub_assinado_tem_o_que_o_tema_usa(saida, imagem):
    """Contrato tema x GRUB assinado da Canonical (grub-efi-amd64-signed): com Secure Boot ele não carrega módulo
    do disco, então todo leitor de imagem do tema e todo insmod do menu da ISO têm de estar embutidos.
    O gcdx64 é o que a ISO usa (iso/construir.sh); o grubx64 é o do sistema instalado.
    Roda onde o pacote está instalado (a forja); a primeira versão do ADR 0008 errou exatamente aqui."""
    binario = GRUB_ASSINADO / imagem
    if not binario.exists():
        pytest.skip(f"{binario} ausente (pacote grub-efi-amd64-signed)")
    dados = binario.read_bytes()
    tema = (saida / f"{R}/grub/themes/gros/theme.txt").read_text(encoding="utf-8")
    precisa = {"gfxmenu", "gfxterm", "font"}
    precisa |= {identidade.LEITOR_GRUB[Path(a).suffix] for a in re.findall(r'"([a-z_]+\*?\.[a-z]+)"', tema)}
    if imagem.startswith("gcd"):                            # o bloco do tema no menu da ISO
        iso = (RAIZ / "iso/grub.cfg").read_text(encoding="utf-8")
        bloco = re.search(r"^if \[ -e /boot/grub/themes/gros/theme\.txt \]; then\n(.*?)^fi$", iso, re.M | re.S).group(1)
        precisa |= set(re.findall(r"^\s*insmod (\w+)", bloco, re.M))
    assert "png" in precisa
    faltam = sorted(m for m in precisa if not identidade.modulo_embutido(dados, m))
    assert not faltam, f"{imagem} não tem embutido: {faltam}"
    assert b"video/readers/png.c" in dados                  # o código do leitor png, não só o nome


def test_fontes_do_grub(saida_raster):
    gb = saida_raster / f"{R}/grub/themes/gros"
    f = tokens()["fontes"]
    for arq, nome in (("item.pf2", f"{f['interface']} Regular 20"), ("item_escolhido.pf2", f"{f['interface']} Bold 20"),
                      ("rodape.pf2", f"{f['interface']} Regular 16"), ("terminal.pf2", f"{f['codigo']} Regular 16")):
        assert nome.encode() in (gb / arq).read_bytes()[:200], arq
        assert _pf2.Pf2(gb / arq).nome == nome, arq


def _menu_do_grub(gb: Path, tela_w: int, tela_h: int) -> tuple[int, int]:
    """(largura útil para o título de um item, itens que cabem sem rolar) numa tela tela_w x tela_h, com as
    contas do gfxmenu (gui_list.c do GRUB 2.14): caixa do menu menos as bordas das peças de 9 partes, a barra
    de rolagem (descontada sempre, por garantia), o item_padding dos dois lados e as bordas da faixa do item
    escolhido."""
    def borda(prefixo: str, lados: tuple[str, ...], eixo: int) -> int:
        return max(_png.dimensoes(gb / f"{prefixo}_{l}.png")[eixo] for l in lados)
    m_esq, m_dir = borda("menu", ("w", "nw", "sw"), 0), borda("menu", ("e", "ne", "se"), 0)
    m_cima, m_baixo = borda("menu", ("n", "nw", "ne"), 1), borda("menu", ("s", "sw", "se"), 1)
    e_esq, e_dir = borda("escolha", ("w", "nw", "sw"), 0), borda("escolha", ("e", "ne", "se"), 0)
    e_cima, e_baixo = borda("escolha", ("n", "nw", "ne"), 1), borda("escolha", ("s", "sw", "se"), 1)
    respiro, espaco = identidade.MENU_ITEM_RESPIRO, identidade.MENU_ITEM_ESPACO
    texto = (identidade.menu_largura(tela_w) - m_esq - m_dir - identidade.MENU_BARRA - 2 * respiro - e_esq - e_dir)
    itens = ((identidade.menu_altura(tela_h) + espaco - 2 * respiro - max(m_cima, e_cima) - max(m_baixo, e_baixo)
              - m_cima - m_baixo) // (identidade.MENU_ITEM_ALTURA + espaco))
    return texto, itens


def test_faixa_do_item_escolhido_nao_cobre_o_de_baixo(saida_raster):
    """Nas capturas de 22/12/2026 a faixa âmbar (52 px) passava do passo do menu (40 px) e cortava o topo do texto
    do item de baixo. O GRUB soma à altura do item as bordas de cima e de baixo das peças 'escolha'."""
    gb = saida_raster / f"{R}/grub/themes/gros"
    cima = max(_png.dimensoes(gb / f"escolha_{l}.png")[1] for l in ("nw", "n", "ne"))
    baixo = max(_png.dimensoes(gb / f"escolha_{l}.png")[1] for l in ("sw", "s", "se"))
    tema = (gb / "theme.txt").read_text(encoding="utf-8")
    altura, espaco = (int(re.search(rf"item_{k} = (\d+)", tema).group(1)) for k in ("height", "spacing"))
    assert cima + altura + baixo < altura + espaco, "a faixa invade o item de baixo"
    # o vão até o texto de cima e até o de baixo não pode ficar torto (o texto não escolhido não desce)
    assert espaco - (cima + baixo) >= 4


def test_menu_da_iso_cabe_em_800x600(saida_raster):
    """800x600 é o que o OVMF (e muito firmware antigo) escolhe com gfxmode=auto: todo título do menu da ISO
    cabe inteiro, nas duas fontes (normal e negrito do item escolhido), e todas as entradas aparecem sem rolar.
    Antes cortava 'GROS 0.1.0 Lite — experimentar ou ins' e a entrada do firmware só aparecia rolando."""
    gb = saida_raster / f"{R}/grub/themes/gros"
    fontes = [_pf2.Pf2(gb / "item.pf2"), _pf2.Pf2(gb / "item_escolhido.pf2")]
    d = tokens()["distro"]
    cfg = (RAIZ / "iso/grub.cfg").read_text(encoding="utf-8")
    titulos = re.findall(r'^\s*menuentry "([^"]*)"', cfg, re.M)
    assert len(titulos) >= 6
    largura, itens = _menu_do_grub(gb, 800, 600)
    assert len(titulos) <= itens, f"{len(titulos)} entradas, cabem {itens} sem rolar"
    longos = []
    for edicao in ("lite", "full"):
        for t in titulos:
            t = t.replace("@NOME@", d["nome"]).replace("@VERSAO@", d["versao"]).replace("@EDICAO@", edicao)
            for f in fontes:
                assert not f.faltando(t), (t, f.faltando(t))
                if f.largura(t) > largura:
                    longos.append(f"{t!r}: {f.largura(t)} px em {f.nome} (cabem {largura})")
    assert not longos, longos
    rodape = _pf2.Pf2(gb / "rodape.pf2")
    teclas = re.search(r'text = "(↑[^"]*)"', (gb / "theme.txt").read_text(encoding="utf-8")).group(1)
    assert rodape.largura(teclas) <= 800 - 40 and not rodape.faltando(teclas)


def test_menu_do_sistema_cabe_em_1024x768(saida_raster):
    """No sistema instalado os títulos vêm do 10_linux (GRUB_DISTRIBUTOR=GROS -> 'GROS GNU/Linux'). A entrada
    de recuperação é a mais longa; cabe a partir de 1024x768 (em 800x600 ela é cortada — anotado na galeria)."""
    gb = saida_raster / f"{R}/grub/themes/gros"
    nome = identidade.nome_no_menu_do_grub(_distribuidor())
    titulo = f"{nome}, com o Linux 7.0.0-120-generic (modo de recuperação)"
    largura, _ = _menu_do_grub(gb, 1024, 768)
    assert max(_pf2.Pf2(gb / f).largura(titulo) for f in ("item.pf2", "item_escolhido.pf2")) <= largura


# ---------------------------------------------------------------- QML e JS (forja)

def _qmllint():
    # o /usr/bin/qmllint do Ubuntu é o qtchooser (aponta para o Qt 5): o do Qt 6 vem primeiro
    for c in ("/usr/lib/qt6/bin/qmllint", "qmllint6", "qmllint"):
        if shutil.which(c):
            return shutil.which(c)
    return None


@pytest.mark.parametrize("rel", [f"{R}/sddm/themes/gros/Main.qml",
                                 f"{R}/plasma/look-and-feel/org.gros.escuro/contents/splash/Splash.qml",
                                 f"{R}/plasma/look-and-feel/org.gros.claro/contents/splash/Splash.qml"])
def test_qmllint(saida, rel):
    q = _qmllint()
    if not q:
        pytest.skip("qmllint ausente (pacote qt6-declarative-dev-tools)")
    # sddm, userModel, sessionModel, config e keyboard são propriedades de contexto que o SDDM injeta:
    # o qmllint não as conhece, então o aviso de acesso "não qualificado" fica desligado — o resto vale.
    r = subprocess.run([q, "--unqualified", "disable", str(saida / rel)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_layout_do_painel():
    """Roda o layout.js num motor JS de verdade (o do Qt) com um Plasma de mentira e confere o painel."""
    try:
        from PyQt6.QtCore import QCoreApplication
        from PyQt6.QtQml import QJSEngine
    except ImportError:
        pytest.skip("PyQt6 ausente (python3-pyqt6.qtqml)")
    global _APP  # o motor JS do Qt precisa de uma aplicação viva
    _APP = QCoreApplication.instance() or QCoreApplication([])
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        gerar.gerar(RAIZ / "distro.conf", Path(d), raster=False)
        js = (Path(d) / f"{R}/plasma/look-and-feel/org.gros.escuro/contents/layouts/org.kde.plasma.desktop-layout.js").read_text()
    falso = """
    var registro = {paineis: [], mesas: []};
    function Widget(tipo) { this.tipo = tipo; this.cfg = {}; this.grupo = "";
        Object.defineProperty(this, "currentConfigGroup", {set: function(g) { this.grupo = g.join("/"); }, get: function() { return this.grupo.split("/"); }}); }
    Widget.prototype.writeConfig = function(k, v) { this.cfg[this.grupo + "/" + k] = v; };
    function Panel() { this.widgets = []; registro.paineis.push(this); }
    Panel.prototype.addWidget = function(t) { var w = new Widget(t); this.widgets.push(w); return w; };
    function Mesa() { this.wallpaperPlugin = ""; registro.mesas.push(this); }
    function currentActivity() { return "a1"; }
    function desktopsForActivity(a) { return [new Mesa(), new Mesa()]; }
    """
    def rodar(conhecidos):
        # knownWidgetTypes: global da API de scripts do Plasma 6.6 (o plasmashell define um getter com esse nome)
        extra = "" if conhecidos is None else f"var knownWidgetTypes = {json.dumps(conhecidos)};\n"
        eng = QJSEngine()                  # vivo até ler o resultado (o QJSValue é do motor)
        r = eng.evaluate(falso + extra + js + "\nJSON.stringify(registro)")
        assert not r.isError(), r.toString()
        return json.loads(r.toString())

    reg = rodar(["org.kde.plasma.kickoff", "org.gros.agente", "org.gros.sistema"])
    assert len(reg["paineis"]) == 1
    p = reg["paineis"][0]
    assert p["location"] == "bottom" and p["height"] == int(tokens()["forma"]["painel_px"]) == 40 and p["floating"] is True
    assert p["opacity"] == "opaque"                  # plano 6.5: painel sem transparência
    # plano 6.6: o widget GROS e o do agente ficam junto da bandeja
    assert [w["tipo"] for w in p["widgets"]] == ["org.kde.plasma.kickoff", "org.kde.plasma.icontasks",
                                                 "org.kde.plasma.marginsseparator", "org.gros.sistema", "org.gros.agente",
                                                 "org.kde.plasma.systemtray", "org.kde.plasma.digitalclock"]
    assert p["widgets"][0]["cfg"]["General/icon"] == "gros"
    assert all(m["wallpaperPlugin"] == "org.kde.image" for m in reg["mesas"])
    # sem o gros-agent instalado (o gros-theme não depende dele), o painel sai sem o widget e sem erro
    for conhecidos in ([], None):
        tipos = [w["tipo"] for w in rodar(conhecidos)["paineis"][0]["widgets"]]
        assert not [x for x in tipos if x.startswith("org.gros.")] and tipos[-2:] == ["org.kde.plasma.systemtray", "org.kde.plasma.digitalclock"]


# ---------------------------------------------------------------- empacotamento

def test_gancho_montar(saida_raster, tmp_path):
    if os.name == "nt" or not shutil.which("bash"):
        pytest.skip("precisa de bash (Linux)")
    d = tmp_path / "pacote"
    d.mkdir()
    subprocess.run(["bash", str(RAIZ / "packages/gros-theme/montar"), str(d), str(RAIZ)], check=True)
    assert (d / "usr/share/plymouth/themes/gros/watermark.png").exists()
    assert (d / "etc/sddm.conf.d/20-gros-tema.conf").exists()
    assert not list(d.rglob("fonte")), "as fontes SVG não vão no pacote"
    gancho = d / "usr/share/initramfs-tools/hooks/gros-theme"
    assert gancho.exists() and os.access(gancho, os.X_OK), "o initramfs-tools só roda gancho executável"
    # o pacote tem exatamente a lista da geração
    lista = {l.removeprefix("raiz/") for l in (saida_raster / "identidade-pacote.txt").read_text().split()}
    assert {str(p.relative_to(d)) for p in d.rglob("*") if p.is_file()} == lista
    # arquivo largado em theme/saida/raiz (sobra de geração antiga) não entra no pacote
    sujo = tmp_path / "sujo"
    (sujo / "theme").mkdir(parents=True)
    shutil.copytree(saida_raster, sujo / "theme" / "saida", symlinks=True)
    velho = sujo / f"theme/saida/{R}/plymouth/themes/gros/velho.png"
    velho.write_bytes(b"png velho")
    d2 = tmp_path / "pacote2"
    d2.mkdir()
    subprocess.run(["bash", str(RAIZ / "packages/gros-theme/montar"), str(d2), str(sujo)], check=True)
    assert (d2 / "usr/share/plymouth/themes/gros/watermark.png").exists()
    assert not (d2 / "usr/share/plymouth/themes/gros/velho.png").exists()
    # e falha alto se faltar PNG
    falso = tmp_path / "repo"
    (falso / "theme").mkdir(parents=True)
    shutil.copytree(saida_raster, falso / "theme" / "saida", ignore=shutil.ignore_patterns("*.png"))
    r = subprocess.run(["bash", str(RAIZ / "packages/gros-theme/montar"), str(tmp_path / "p2"), str(falso)],
                       capture_output=True, text=True)
    assert r.returncode == 1 and "faltam" in r.stderr


def test_scripts_do_pacote_tem_sintaxe_valida(saida):
    if os.name == "nt" or not shutil.which("sh"):
        pytest.skip("precisa de sh (Linux)")
    gancho = saida / "raiz/usr/share/initramfs-tools/hooks/gros-theme"
    for s in ("postinst", "prerm", "postrm"):
        subprocess.run(["sh", "-n", str(RAIZ / "packages/gros-theme" / s)], check=True)
    subprocess.run(["sh", "-n", str(gancho)], check=True)
    subprocess.run(["bash", "-n", str(RAIZ / "packages/gros-theme/montar")], check=True)
    for g in ("vivo-50-identidade.sh", "vivo-55-traducao-calamares.sh"):
        subprocess.run(["bash", "-n", str(RAIZ / "iso/ganchos" / g)], check=True)
    subprocess.run(["bash", "-n", str(RAIZ / "tests/identidade-chroot.sh")], check=True)
    if shutil.which("shellcheck"):
        subprocess.run(["shellcheck", "-S", "warning", *[str(RAIZ / "packages/gros-theme" / s) for s in ("postinst", "prerm", "postrm")],
                        str(RAIZ / "packages/gros-theme/montar"), str(RAIZ / "tests/identidade-chroot.sh")], check=True)
        # o gancho lê o hook-functions do initramfs-tools, que o shellcheck não enxerga daqui
        subprocess.run(["shellcheck", "-S", "warning", "-e", "SC1091", str(gancho)], check=True)


def _gancho_initramfs(saida, tmp_path, *, ativo: str, familia_achada: dict[str, str], com_fontconfig: bool = True):
    """Roda o gancho gerado como o mkinitramfs roda, num DESTDIR daqui: hook-functions, update-alternatives,
    fc-match e fc-cache trocados por versões de teste (o copy_file de teste faz o mesmo que o de verdade)."""
    dest, bin_, fontes = tmp_path / "ird", tmp_path / "bin", tmp_path / "fontes"
    for d in (dest, bin_, fontes):
        d.mkdir(parents=True)
    if com_fontconfig:                                    # o que o gancho do Plymouth deixa para tema gráfico
        (dest / "etc/fonts/conf.d").mkdir(parents=True)
        (dest / "etc/fonts/fonts.conf").write_text("<fontconfig/>")
    funcoes = tmp_path / "hook-functions"
    funcoes.write_text('copy_file() { mkdir -p "${DESTDIR}/$(dirname "$2")"; cp "$2" "${DESTDIR}/$2"; }\n')
    arquivos = {}
    for familia, achada in familia_achada.items():
        arq = fontes / (achada.replace(" ", "") + "-Regular.otf")
        arq.write_text(achada)
        arquivos[familia] = (achada, arq)
    casos = "\n".join(f'    "{f}:style=Regular") fam="{a}"; arq="{p}" ;;' for f, (a, p) in arquivos.items())
    scripts = {
        "update-alternatives": f'#!/bin/sh\necho "Name: default.plymouth"\necho "Value: {ativo}"\n',
        "fc-match": '#!/bin/sh\nfam=DejaVu; arq=/x\ncase "$3" in\n' + casos + '\nesac\n'
                    'case "$2" in *family*) printf %s "$fam" ;; *) printf %s "$arq" ;; esac\n',
        "fc-cache": f'#!/bin/sh\necho "$@" > "{tmp_path}/fc-cache.args"\n',
    }
    for nome, texto in scripts.items():
        (bin_ / nome).write_text(texto)
        (bin_ / nome).chmod(0o755)
    gancho = tmp_path / "gros-theme"
    gancho.write_text((saida / "raiz/usr/share/initramfs-tools/hooks/gros-theme").read_text()
                      .replace("/usr/share/initramfs-tools/hook-functions", str(funcoes)))
    r = subprocess.run(["sh", str(gancho)], capture_output=True, text=True,
                       env={"PATH": f"{bin_}:/usr/bin:/bin", "DESTDIR": str(dest), "verbose": "n"})
    return r, dest, arquivos


def test_gancho_do_initramfs_leva_as_fontes_do_tema(saida, tmp_path):
    """No boot de verdade o Plymouth roda do initramfs, onde o gancho do Ubuntu só põe a fonte Ubuntu: o pedido de
    senha do disco sairia em Ubuntu. O gancho do gros-theme leva as fontes do distro.conf e as põe na frente."""
    if os.name == "nt" or not shutil.which("sh"):
        pytest.skip("precisa de sh (Linux)")
    f = tokens()["fontes"]
    gros = "/usr/share/plymouth/themes/gros/gros.plymouth"
    r = subprocess.run(["sh", str(saida / "raiz/usr/share/initramfs-tools/hooks/gros-theme"), "prereqs"],
                       capture_output=True, text=True, check=True)
    assert r.stdout.split() == ["plymouth"]                    # roda depois do gancho do Plymouth
    # tema ativo = gros: as duas fontes vão, com o alias, e o cache é refeito
    r, dest, arquivos = _gancho_initramfs(saida, tmp_path / "a", ativo=gros,
                                          familia_achada={f["interface"]: f["interface"], f["codigo"]: f["codigo"]})
    assert r.returncode == 0, r.stderr
    for familia, (_, arq) in arquivos.items():
        assert (dest / str(arq).lstrip("/")).exists(), familia
    alias = (dest / "etc/fonts/conf.d/59-gros-tema.conf").read_text()
    assert f"<family>{f['interface']}</family>" in alias and f"<family>{f['codigo']}</family>" in alias
    assert (tmp_path / "a/fc-cache.args").read_text().split() == ["-s", "-y", str(dest)]
    # fonte do tema ausente (o fontconfig devolve outra família): avisa e não falha o update-initramfs
    r, dest, arquivos = _gancho_initramfs(saida, tmp_path / "b", ativo=gros, familia_achada={f["interface"]: "DejaVu Sans"})
    assert r.returncode == 0 and "não encontrada" in r.stderr
    assert not list((dest).rglob("*.otf"))
    # outro tema de boot ativo, ou sem o fontconfig do Plymouth: não mexe em nada
    for sub, kw in (("c", {"ativo": "/usr/share/plymouth/themes/bgrt/bgrt.plymouth"}),
                    ("d", {"ativo": gros, "com_fontconfig": False})):
        r, dest, _ = _gancho_initramfs(saida, tmp_path / sub, familia_achada={f["interface"]: f["interface"]}, **kw)
        assert r.returncode == 0, r.stderr
        assert not (dest / "etc/fonts/conf.d/59-gros-tema.conf").exists() and not list(dest.rglob("*.otf"))


# ---------------------------------------------------------------- nome no menu do GRUB e captura da galeria

def _distribuidor() -> str:
    return identidade.distribuidor_do_grub()


def test_nome_no_menu_igual_ao_do_10_linux():
    """A regra do nome é a do 10_linux de verdade (grub2-common 2.14): roda o trecho dele com cada distribuidor."""
    script = Path("/etc/grub.d/10_linux")
    if os.name == "nt" or not script.exists():
        pytest.skip("sem /etc/grub.d/10_linux (pacote grub2-common)")
    trecho = re.search(r'^if \[ "x\$\{GRUB_DISTRIBUTOR\}" = "x" \] ; then\n.*?^fi$', script.read_text(), re.M | re.S)
    assert trecho, "o 10_linux mudou: confira a regra do nome em identidade.nome_no_menu_do_grub"
    for dist in (_distribuidor(), "GROS", "Ubuntu", "Kubuntu", "Debian GNU/Linux", ""):
        r = subprocess.run(["sh", "-c", f'CLASS=x; GRUB_DISTRIBUTOR="$1"\n{trecho.group(0)}\nprintf %s "$OS"', "sh", dist],
                           capture_output=True, text=True, check=True)
        assert r.stdout == identidade.nome_no_menu_do_grub(dist), dist
    assert identidade.nome_no_menu_do_grub(_distribuidor()) == "GROS GNU/Linux"


def test_captura_do_grub_usa_o_tema_de_verdade():
    """O roteiro das capturas (tests/identidade-chroot.sh) carrega o mesmo leitor de imagem do tema e escreve
    o menu de exemplo com os títulos que o 10_linux gera para o GRUB_DISTRIBUTOR do gros-desktop."""
    sh = (RAIZ / "tests/identidade-chroot.sh").read_text(encoding="utf-8")
    assert "insmod png" in sh and "insmod jpeg" not in sh
    modulos = re.search(r'--modules="([^"]*)"', sh).group(1).split()
    assert "png" in modulos and "jpeg" not in modulos
    assert "nome_no_menu_do_grub" in sh                  # o nome vem do identidade.py, não escrito à mão
    assert 'menuentry "GROS"' not in sh


def test_galeria_leia_me_igual_ao_gerador():
    """O LEIA-ME da galeria é o que o theme/galeria.py escreve: as notas de cada imagem (o que é exemplo, o que
    não representa o boot de verdade) ficam no gerador e não se perdem na próxima 'make galeria'."""
    g = RAIZ / "docs" / "evidencias" / "galeria"
    if not g.exists():
        pytest.skip("galeria ainda não montada (make galeria)")
    import galeria  # noqa: PLC0415 — theme/ já está no sys.path
    leia = (g / "LEIA-ME.md").read_text(encoding="utf-8")
    for arq, titulo, tipo, olhar in galeria.ITENS:
        if (g / arq).exists():
            assert f"| [`{arq}`]({arq}) | {titulo} | {tipo} | {olhar} |" in leia, arq
    for linha in galeria.NAO_ESTA:
        assert linha in leia, linha


# ---------------------------------------------------------------- galeria para o Gustavo

def test_galeria():
    g = RAIZ / "docs" / "evidencias" / "galeria"
    if not g.exists():
        pytest.skip("galeria ainda não montada (make galeria)")
    leia = (g / "LEIA-ME.md").read_text(encoding="utf-8")
    pngs = sorted(g.glob("*.png"))
    assert pngs
    for p in pngs:
        assert p.stat().st_size < 300 * 1024, f"{p.name} tem {p.stat().st_size // 1024} KB (máximo 300)"
        assert p.name in leia, f"{p.name} não está no LEIA-ME da galeria"
