"""Cores, fontes e forma do assistente — lidas dos arquivos que theme/gerar.py gera. Nada de cor à mão.

  cores   /usr/share/color-schemes/GrosDark.colors e GrosLight.colors (pacote gros-theme)
  fontes  /etc/xdg/kdeglobals, chave font/fixed de [General] (pacote gros-theme)
  forma   /etc/gros/distro.conf, seção [forma] (pacote gros-core; é a fonte única)
  marca   /usr/share/gros/marca/nome-escuro.svg e nome-claro.svg (pacote gros-theme)

Rodando do repositório, cai para theme/saida/ e distro.conf (rode `make tema` antes).
Sem nenhum desses arquivos o assistente usa o estilo padrão do Qt, sem inventar cor.

Não importa Qt: devolve dicionários e o texto da folha de estilo.
"""
from __future__ import annotations

import configparser
import os
from pathlib import Path

AQUI = Path(__file__).resolve().parent
_repo = AQUI.parent.parent.parent          # tools/boas-vindas/boasvindas -> raiz do repositório
REPO = _repo if (_repo / "theme" / "gerar.py").is_file() else None

ESQUEMAS = {"escuro": "GrosDark", "claro": "GrosLight"}
MODO_DO_ESQUEMA = {v: k for k, v in ESQUEMAS.items()}


def _ini(caminho: Path) -> configparser.ConfigParser | None:
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    cp.optionxform = str
    try:
        lidos = cp.read(caminho, encoding="utf-8")
    except (configparser.Error, UnicodeDecodeError):
        return None
    return cp if lidos else None


def pastas_esquemas() -> list[Path]:
    p = [Path(d) for d in os.environ.get("GROS_COLOR_SCHEMES", "").split(":") if d]
    p.append(Path("/usr/share/color-schemes"))
    if REPO:
        p.append(REPO / "theme" / "saida" / "color-schemes")
    return p


def arquivo_esquema(modo: str) -> Path | None:
    nome = ESQUEMAS[modo] + ".colors"
    for d in pastas_esquemas():
        if (d / nome).is_file():
            return d / nome
    return None


def arquivo_marca(modo: str) -> Path | None:
    """O nome com a onça para fundo escuro ou claro."""
    pastas = [Path(os.environ["GROS_MARCA"])] if os.environ.get("GROS_MARCA") else [Path("/usr/share/gros/marca")]
    if REPO:
        pastas.append(REPO / "theme" / "saida" / "raiz" / "usr" / "share" / "gros" / "marca")
    return next((p for d in pastas if (p := d / f"nome-{modo}.svg").is_file()), None)


def kdeglobals_sistema() -> list[Path]:
    p = [Path(os.environ["GROS_KDEGLOBALS"])] if os.environ.get("GROS_KDEGLOBALS") else []
    p.append(Path("/etc/xdg/kdeglobals"))
    if REPO:
        p.append(REPO / "theme" / "saida" / "xdg" / "kdeglobals")
    return p


def kdeglobals_usuario() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return Path(base) / "kdeglobals"


def kdeglobals_padroes_usuario() -> Path:
    """Onde o Plasma grava o que um tema global aplicou (~/.config/kdedefaults): vale entre o do usuário e o do sistema."""
    return kdeglobals_usuario().parent / "kdedefaults" / "kdeglobals"


def kdeglobals_cascata() -> list[Path]:
    """Ordem do KConfig numa sessão Plasma: usuário, kdedefaults do usuário, sistema."""
    return [kdeglobals_usuario(), kdeglobals_padroes_usuario(), *kdeglobals_sistema()]


def distro_conf() -> Path | None:
    for c in (Path(os.environ.get("GROS_ETC", "/etc/gros")) / "distro.conf", (REPO / "distro.conf") if REPO else None):
        if c and c.is_file():
            return c
    return None


# ------------------------------------------------------------------ cores

def _hex(valor: str) -> str:
    r, g, b = (int(x) for x in valor.split(",")[:3])
    return f"#{r:02X}{g:02X}{b:02X}"


def _misturar(a: str, b: str, t: float) -> str:
    ra = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    rb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(ra, rb))


def ler_esquema(caminho: Path) -> dict | None:
    """Tokens do GROS a partir de um .colors gerado. Os papéis seguem theme/gerar.py (esquema_kde)."""
    cp = _ini(caminho)
    if not cp:
        return None
    try:
        w, b, s = cp["Colors:Window"], cp["Colors:Button"], cp["Colors:Selection"]
        t = {
            "fundo": _hex(w["BackgroundNormal"]),
            "cartao": _hex(w["BackgroundAlternate"]),
            "texto": _hex(w["ForegroundNormal"]),
            "texto_secundario": _hex(w["ForegroundInactive"]),
            "link": _hex(w["ForegroundLink"]),
            "foco": _hex(w["DecorationFocus"]),
            "destaque": _hex(w["ForegroundNeutral"]),
            "positivo": _hex(w["ForegroundPositive"]),
            "negativo": _hex(w["ForegroundNegative"]),
            "secundaria": _hex(b["BackgroundNormal"]),
            "primaria": _hex(s["BackgroundNormal"]),
            "primaria_hover": _hex(s["BackgroundAlternate"]),
            "texto_sobre_primaria": _hex(s["ForegroundNormal"]),
        }
    except (KeyError, ValueError):
        return None
    # gerar.py põe a cor da borda em [ColorEffects:Inactive] Color
    try:
        t["borda"] = _hex(cp["ColorEffects:Inactive"]["Color"])
    except (KeyError, ValueError):
        t["borda"] = _misturar(t["fundo"], t["texto"], 0.2)
    t["primaria_pressionada"] = _misturar(t["primaria"], t["texto_sobre_primaria"], 0.15)
    t["nome"] = cp["General"].get("Name", caminho.stem) if cp.has_section("General") else caminho.stem
    return t


def cores(modo: str) -> dict | None:
    a = arquivo_esquema(modo)
    if not a:
        return None
    t = ler_esquema(a)
    if t:
        t["_modo"] = modo
        t["_arquivo"] = str(a)
    return t


def _primeiro(grupo: str, chave: str) -> str | None:
    for k in kdeglobals_cascata():
        cp = _ini(k)
        if cp and cp.has_option(grupo, chave):
            return cp[grupo][chave].strip()
    return None


def modo_atual() -> str:
    """Esquema de cor que vale agora: 'escuro' ou 'claro' (é o que a janela do assistente usa). Padrão: escuro."""
    return MODO_DO_ESQUEMA.get(_primeiro("General", "ColorScheme") or "", "escuro")


def troca_automatica() -> bool:
    """[KDE] AutomaticLookAndFeel: o Plasma troca sozinho o tema global de dia e de noite. O gros-theme liga
    no /etc/xdg/kdeglobals; `gros theme dark|light` desliga no kdeglobals do usuário e `gros theme auto` religa."""
    return (_primeiro("KDE", "AutomaticLookAndFeel") or "").lower() in ("true", "1", "yes", "on")


def modo_escolhido() -> str:
    """O que está escolhido hoje, no vocabulário do assistente: 'auto', 'escuro' ou 'claro'."""
    return "auto" if troca_automatica() else modo_atual()


# ------------------------------------------------------------------ fontes e forma

def _fonte(valor: str) -> tuple[str, float] | None:
    partes = valor.split(",")
    try:
        return partes[0].strip(), float(partes[1])
    except (IndexError, ValueError):
        return None


def fontes() -> dict:
    """{'interface': (família, pt), 'codigo': (família, pt)} do kdeglobals do sistema; vazio se não houver."""
    for k in kdeglobals_sistema():
        cp = _ini(k)
        if cp and cp.has_section("General"):
            g = cp["General"]
            f = {}
            if g.get("font") and _fonte(g["font"]):
                f["interface"] = _fonte(g["font"])
            if g.get("fixed") and _fonte(g["fixed"]):
                f["codigo"] = _fonte(g["fixed"])
            if f:
                return f
    return {}


def forma() -> dict:
    c = distro_conf()
    cp = _ini(c) if c else None
    if not cp or not cp.has_section("forma"):
        return {}
    out = {}
    for k, v in cp["forma"].items():
        try:
            out[k] = int(v)
        except ValueError:
            pass
    return out


# ------------------------------------------------------------------ folha de estilo

def folha_de_estilo(t: dict, f: dict | None = None, fm: dict | None = None, indicadores: dict | None = None) -> str:
    """QSS do assistente a partir dos tokens. Âmbar nunca é texto no tema claro (regra 6.2.1):
    texto sobre âmbar é sempre texto_sobre_primaria; texto de destaque no claro usa o link.
    `indicadores`: {"cb-off": caminho, "cb-on", "rb-off", "rb-on", "cb-off-des", "cb-on-des", "rb-off-des",
    "rb-on-des"} — imagens das caixas e rádios desenhadas com as cores do tema (janela.desenhar_indicadores)."""
    f = f or {}
    fm = fm or {}
    rj = fm.get("raio_janela_px", 0)
    rb = fm.get("raio_botao_px", 0)
    bp = fm.get("borda_px", 1)
    familia, pt = f.get("interface", ("", 0))
    mono = f.get("codigo", ("monospace", 0))[0]
    fonte = f"font-family: '{familia}'; font-size: {pt:g}pt;" if familia else ""
    acento = t["primaria"] if t.get("_modo") == "escuro" else t["link"]   # texto de acento legível
    ind = []
    if indicadores:
        ind.append("QCheckBox::indicator, QRadioButton::indicator { width: 18px; height: 18px; }")
        for seletor, chave in (("QCheckBox::indicator:unchecked", "cb-off"), ("QCheckBox::indicator:checked", "cb-on"),
                               ("QRadioButton::indicator:unchecked", "rb-off"),
                               ("QRadioButton::indicator:checked", "rb-on")):
            ind.append(seletor + " { image: url(" + indicadores[chave] + "); }")
            ind.append(seletor + ":disabled { image: url(" + indicadores[chave + "-des"] + "); }")
    return "\n".join(ind) + f"""
QWidget {{ color: {t['texto']}; {fonte} }}
QLabel {{ background: transparent; }}
QFrame#lateral {{ background: {t['secundaria']}; border: none; }}
QLabel#marca {{ background: {t['primaria']}; color: {t['texto_sobre_primaria']}; font-weight: 800;
    font-size: {pt * 1.5 if pt else 15:g}pt; padding: 4px 10px; border-radius: {rb}px; }}
QLabel#marcaTexto {{ background: transparent; color: {t['texto_secundario']}; }}
QLabel#passo {{ background: transparent; color: {t['texto_secundario']}; padding: 7px 10px; border-radius: {rb}px; }}
QLabel#passo[estado="atual"] {{ background: {t['primaria']}; color: {t['texto_sobre_primaria']}; font-weight: 600; }}
QLabel#passo[estado="feito"] {{ color: {t['texto']}; }}
QLabel#titulo {{ font-size: {pt * 1.8 if pt else 18:g}pt; font-weight: 700; }}
QLabel#subtitulo, QLabel#nota, QLabel#explica {{ color: {t['texto_secundario']}; }}
QLabel#rotulo {{ font-weight: 600; }}
QLabel#acento {{ color: {acento}; font-weight: 600; }}
QLabel#positivo {{ color: {t['positivo']}; }}
QLabel#negativo {{ color: {t['negativo']}; }}
QLabel#mono, QPlainTextEdit#mono {{ font-family: '{mono}'; }}
QFrame#cartao {{ background: {t['cartao']}; border: {bp}px solid {t['borda']}; border-radius: {rj}px; }}
QFrame#cartao QLabel, QFrame#cartao QRadioButton, QFrame#cartao QCheckBox {{ background: transparent; }}
QFrame#risco {{ background: {t['cartao']}; border: {bp}px solid {t['borda']};
    border-left: 4px solid {t['destaque']}; border-radius: {rj}px; }}
QFrame#risco QLabel, QFrame#risco QCheckBox {{ background: transparent; }}
QFrame#opcao {{ background: {t['cartao']}; border: {bp}px solid {t['borda']}; border-radius: {rb}px; }}
QFrame#opcao[marcada="sim"] {{ border: 2px solid {t['foco']}; }}
QFrame#opcao QLabel, QFrame#opcao QRadioButton {{ background: transparent; }}
QFrame#rodape {{ border-top: {bp}px solid {t['borda']}; }}
QPushButton {{ background: {t['secundaria']}; color: {t['texto']}; border: {bp}px solid {t['borda']};
    border-radius: {rb}px; padding: {9 - bp}px {18 - bp}px; }}
QPushButton:hover {{ border-color: {t['foco']}; }}
QPushButton:focus {{ border: 2px solid {t['foco']}; padding: 7px 16px; }}
QPushButton:disabled {{ color: {t['texto_secundario']}; background: {t['cartao']}; }}
QPushButton#primario {{ background: {t['primaria']}; color: {t['texto_sobre_primaria']};
    border: 2px solid {t['primaria']}; padding: 7px 16px; font-weight: 600; }}
QPushButton#primario:hover {{ background: {t['primaria_hover']}; border-color: {t['primaria_hover']}; }}
QPushButton#primario:pressed {{ background: {t['primaria_pressionada']}; border-color: {t['primaria_pressionada']}; }}
QPushButton#primario:focus {{ border-color: {t['texto']}; }}
QPushButton#primario:disabled {{ background: {t['cartao']}; color: {t['texto_secundario']}; border-color: {t['borda']}; }}
QPushButton#plano {{ background: transparent; border: none; color: {acento}; padding: 7px 8px; }}
QLineEdit, QSpinBox, QPlainTextEdit {{ background: {t['cartao']}; color: {t['texto']};
    border: {bp}px solid {t['borda']}; border-radius: {rb}px; padding: 5px 8px;
    selection-background-color: {t['primaria']}; selection-color: {t['texto_sobre_primaria']}; }}
QLineEdit:focus, QSpinBox:focus {{ border: 2px solid {t['foco']}; }}
QRadioButton, QCheckBox {{ spacing: 8px; background: transparent; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QToolTip {{ background: {t['cartao']}; color: {t['texto']}; border: {bp}px solid {t['borda']}; }}
"""
