#!/usr/bin/env python3
"""Gera os arquivos de tema do GROS a partir do distro.conf (fonte única).

Saída (em theme/saida/, nunca editada à mão):
  color-schemes/GrosDark.colors, GrosLight.colors   -> /usr/share/color-schemes/
  konsole/GrosDark.colorscheme, GrosLight.colorscheme -> /usr/share/konsole/
  contraste.md                                       -> relatório WCAG

Uso: gerar.py [--conf distro.conf] [--saida theme/saida] [--checar]
  --checar: não escreve nada; sai com erro se algum par obrigatório ficar abaixo do mínimo.
"""
from __future__ import annotations

import argparse
import configparser
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


# ---------- cor ----------

def rgb(hexa: str) -> tuple[int, int, int]:
    h = hexa.strip().lstrip("#")
    if len(h) != 6:
        raise ValueError(f"cor inválida: {hexa!r}")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def kde(hexa: str) -> str:
    return ",".join(str(c) for c in rgb(hexa))


def _lin(c: int) -> float:
    s = c / 255
    return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4


def luminancia(hexa: str) -> float:
    r, g, b = rgb(hexa)
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def contraste(a: str, b: str) -> float:
    la, lb = sorted((luminancia(a), luminancia(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def misturar(a: str, b: str, t: float) -> str:
    """Cor entre a e b (t=0 -> a, t=1 -> b)."""
    ra, rb = rgb(a), rgb(b)
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(ra, rb))


# ---------- tokens ----------

def ler_tokens(conf: Path) -> dict:
    cp = configparser.ConfigParser()
    cp.read(conf, encoding="utf-8")
    temas = {}
    for modo in ("escuro", "claro"):
        t = dict(cp[f"cores.{modo}"])
        t.update(cp[f"derivadas.{modo}"])
        temas[modo] = t
    return {"distro": dict(cp["distro"]), "temas": temas, "fontes": dict(cp["fontes"]), "forma": dict(cp["forma"])}


# Pares que PRECISAM passar (regra 6.2 do plano). (frente, fundo, mínimo, descrição)
def pares_obrigatorios(t: dict) -> list[tuple[str, str, float, str]]:
    return [
        (t["texto"], t["fundo"], 7.0, "texto sobre fundo"),
        (t["texto"], t["secundaria"], 7.0, "texto sobre secundária"),
        (t["texto"], t["cartao"], 7.0, "texto sobre cartão"),
        (t["texto_sobre_primaria"], t["primaria"], 7.0, "texto sobre primária (botão/seleção)"),
        (t["texto_sobre_destaque"], t["destaque"], 4.5, "texto sobre destaque (avisos, agente)"),
        (t["link"], t["fundo"], 4.5, "link sobre fundo"),
        (t["link"], t["secundaria"], 4.5, "link sobre secundária"),
        (t["texto_secundario"], t["fundo"], 4.5, "texto secundário sobre fundo"),
        (t["positivo"], t["fundo"], 4.5, "positivo sobre fundo"),
        (t["negativo"], t["fundo"], 4.5, "negativo sobre fundo"),
        (t["destaque"], t["fundo"], 3.0, "destaque sobre fundo (ícone/texto grande)"),
    ]


def checar(tokens: dict) -> list[str]:
    falhas = []
    for modo, t in tokens["temas"].items():
        for frente, fundo, minimo, desc in pares_obrigatorios(t):
            r = contraste(frente, fundo)
            if r < minimo:
                falhas.append(f"[{modo}] {desc}: {r:.2f}:1 < {minimo}:1 ({frente} sobre {fundo})")
    return falhas


# ---------- esquema de cor do KDE ----------

def _grupo(fundo, alt, texto, t, *, foco=None, hover=None, link=None) -> dict:
    return {
        "BackgroundAlternate": kde(alt),
        "BackgroundNormal": kde(fundo),
        "DecorationFocus": kde(foco or t["link"]),
        "DecorationHover": kde(hover or t["primaria"]),
        "ForegroundActive": kde(t["primaria"] if t["_modo"] == "escuro" else t["link"]),
        "ForegroundInactive": kde(t["texto_secundario"]),
        "ForegroundLink": kde(link or t["link"]),
        "ForegroundNegative": kde(t["negativo"]),
        "ForegroundNeutral": kde(t["destaque"]),
        "ForegroundNormal": kde(texto),
        "ForegroundPositive": kde(t["positivo"]),
        "ForegroundVisited": kde(t["destaque"]),
    }


def esquema_kde(nome: str, t: dict) -> str:
    sel_texto = t["texto_sobre_primaria"]
    grupos = {
        "Colors:Button": _grupo(t["secundaria"], t["cartao"], t["texto"], t),
        "Colors:Complementary": _grupo(t["cartao"], t["secundaria"], t["texto"], t),
        "Colors:Header": _grupo(t["secundaria"], t["cartao"], t["texto"], t),
        "Colors:Header][Inactive": _grupo(t["cartao"], t["secundaria"], t["texto"], t),
        # Sobre a seleção (âmbar) tudo é texto escuro — inclusive link e estados (regra 6.2.3).
        "Colors:Selection": {
            "BackgroundAlternate": kde(t["primaria_hover"]),
            "BackgroundNormal": kde(t["primaria"]),
            "DecorationFocus": kde(sel_texto),
            "DecorationHover": kde(t["primaria_hover"]),
            "ForegroundActive": kde(sel_texto),
            "ForegroundInactive": kde(misturar(sel_texto, t["primaria"], 0.35)),
            "ForegroundLink": kde(sel_texto),
            "ForegroundNegative": kde(sel_texto),
            "ForegroundNeutral": kde(sel_texto),
            "ForegroundNormal": kde(sel_texto),
            "ForegroundPositive": kde(sel_texto),
            "ForegroundVisited": kde(sel_texto),
        },
        "Colors:Tooltip": _grupo(t["cartao"], t["secundaria"], t["texto"], t),
        "Colors:View": _grupo(t["fundo"], t["cartao"], t["texto"], t),
        "Colors:Window": _grupo(t["fundo"], t["cartao"], t["texto"], t),
    }
    linhas = [
        "# GERADO por theme/gerar.py a partir do distro.conf — NÃO EDITE À MÃO.",
        "[ColorEffects:Disabled]",
        "Color=" + kde(t["fundo"]),
        "ColorAmount=0.55",
        "ColorEffect=3",
        "ContrastAmount=0.65",
        "ContrastEffect=0",
        "IntensityAmount=0.1",
        "IntensityEffect=0",
        "",
        "[ColorEffects:Inactive]",
        "ChangeSelectionColor=false",
        "Color=" + kde(t["borda"]),
        "ColorAmount=0",
        "ColorEffect=0",
        "ContrastAmount=0",
        "ContrastEffect=0",
        "Enable=false",
        "IntensityAmount=0",
        "IntensityEffect=0",
        "",
    ]
    for g, chaves in grupos.items():
        linhas.append(f"[{g}]")
        linhas += [f"{k}={v}" for k, v in chaves.items()]
        linhas.append("")
    linhas += [
        "[General]",
        f"ColorScheme={nome}",
        f"Name={'GROS Escuro' if t['_modo'] == 'escuro' else 'GROS Claro'}",
        "accentActiveTitlebar=false",
        "shadeSortColumn=true",
        "",
        "[KDE]",
        "contrast=4",
        "",
        "[WM]",
        "activeBackground=" + kde(t["fundo"]),
        "activeBlend=" + kde(t["fundo"]),
        "activeForeground=" + kde(t["texto"]),
        "inactiveBackground=" + kde(t["fundo"]),
        "inactiveBlend=" + kde(t["fundo"]),
        "inactiveForeground=" + kde(t["texto_secundario"]),
        "",
    ]
    return "\n".join(linhas)


# ---------- padrões do Plasma (/etc/xdg/kdeglobals) ----------

def _fonte(nome: str, pt: str) -> str:
    return f"{nome},{pt},-1,5,400,0,0,0,0,0,0,0,0,0,0,1"


def kdeglobals(nome: str, t: dict, fontes: dict, forma: dict) -> str:
    """Padrão de sistema: esquema de cor, fontes, ícones e animação. O usuário pode trocar tudo."""
    esquema = esquema_kde(nome, t)
    corpo = esquema.split("[General]")[0].rstrip()          # efeitos + grupos de cor
    ui = _fonte(fontes["interface"], fontes["interface_pt"])
    pequena = _fonte(fontes["interface"], "8")
    mono = _fonte(fontes["codigo"], fontes["codigo_pt"])
    fator = max(0.0, min(1.0, int(forma.get("animacao_ms", "150")) / 300))
    linhas = [
        corpo, "",
        "[General]",
        f"ColorScheme={nome}",
        f"font={ui}", f"menuFont={ui}", f"toolBarFont={ui}", f"smallestReadableFont={pequena}", f"fixed={mono}",
        "", "[KDE]",
        f"AnimationDurationFactor={fator:g}",
        "widgetStyle=Breeze",
        "SingleClick=false",
        "", "[Icons]",
        f"Theme={'breeze-dark' if t['_modo'] == 'escuro' else 'breeze'}",
        "", "[WM]",
        f"activeFont={ui}",
        "activeBackground=" + kde(t["fundo"]), "activeBlend=" + kde(t["fundo"]), "activeForeground=" + kde(t["texto"]),
        "inactiveBackground=" + kde(t["fundo"]), "inactiveBlend=" + kde(t["fundo"]),
        "inactiveForeground=" + kde(t["texto_secundario"]), "",
    ]
    return "\n".join(linhas)


def perfil_konsole(nome: str, esquema: str, fontes: dict, *, comando: str = "", aba: str = "") -> str:
    linhas = ["# GERADO por theme/gerar.py — NÃO EDITE À MÃO.", "[Appearance]", f"ColorScheme={esquema}",
              f"Font={_fonte(fontes['codigo'], fontes['codigo_pt'])}", "",
              "[General]", f"Name={nome}", "Parent=FALLBACK/", "TerminalColumns=120", "TerminalRows=32"]
    if comando:
        linhas.append(f"Command={comando}")
    if aba:
        linhas.append(f"TabColor={aba}")
    linhas += ["", "[Scrolling]", "HistorySize=10000", "", "[Terminal Features]", "BlinkingCursorEnabled=false", ""]
    return "\n".join(linhas)


# ---------- Konsole ----------

# ANSI: (normal, intenso) por tema. Escolhidas para >= 4.5:1 sobre o fundo; conferidas em tests/test_tema.py.
ANSI = {
    "escuro": [
        ("#1F2023", "#55565A"),  # 0 preto
        ("#F0716A", "#FF9C96"),  # 1 vermelho
        ("#7CC47A", "#A5DDA3"),  # 2 verde
        ("#FDB913", "#F9C648"),  # 3 amarelo = primária
        ("#6FA8DC", "#9CC4EA"),  # 4 azul
        ("#C48FD0", "#DDB4E6"),  # 5 magenta
        ("#5FBFB5", "#8FD9D1"),  # 6 ciano
        ("#EDEBE6", "#FFFFFF"),  # 7 branco
    ],
    "claro": [
        ("#161617", "#4A4A4C"),
        ("#B3261E", "#8F1D17"),
        ("#2C6E2F", "#1F5222"),
        ("#8A5A00", "#6E4800"),  # âmbar não é legível em fundo claro: usa-se um ocre escuro
        ("#1F5F99", "#174A78"),
        ("#7A3E8C", "#5F2F6E"),
        ("#1B6B63", "#14524C"),
        ("#6A6A68", "#161617"),
    ],
}


def esquema_konsole(t: dict) -> str:
    modo = t["_modo"]
    nome = "GROS Escuro" if modo == "escuro" else "GROS Claro"
    linhas = ["# GERADO por theme/gerar.py a partir do distro.conf — NÃO EDITE À MÃO."]

    def bloco(sec: str, cor: str):
        linhas.extend([f"[{sec}]", "Color=" + kde(cor), ""])

    bloco("Background", t["fundo"])
    bloco("BackgroundFaint", t["fundo"])
    bloco("BackgroundIntense", t["cartao"])
    for i, (normal, intenso) in enumerate(ANSI[modo]):
        bloco(f"Color{i}", normal)
        bloco(f"Color{i}Faint", misturar(normal, t["fundo"], 0.35))
        bloco(f"Color{i}Intense", intenso)
    bloco("Foreground", t["texto"])
    bloco("ForegroundFaint", t["texto_secundario"])
    bloco("ForegroundIntense", t["texto"])
    linhas += ["[General]", "Blur=false", f"Description={nome}", "Opacity=1", "Wallpaper=", ""]
    return "\n".join(linhas)


# ---------- relatório ----------

def relatorio(tokens: dict) -> str:
    out = ["# Contraste do tema GROS (WCAG 2.x)", "",
           "Gerado por `theme/gerar.py`. AA texto normal = 4,5:1 · AA texto grande/ícone = 3:1 · AAA = 7:1.", ""]
    for modo, t in tokens["temas"].items():
        out += [f"## Tema {modo}", "", "| Par | Razão | Mínimo | OK |", "|---|---|---|---|"]
        for frente, fundo, minimo, desc in pares_obrigatorios(t):
            r = contraste(frente, fundo)
            out.append(f"| {desc} (`{frente}` / `{fundo}`) | {r:.2f}:1 | {minimo}:1 | {'sim' if r >= minimo else '**NÃO**'} |")
        out += ["", "Informativo (não bloqueia):", "",
                f"- primária como texto sobre o fundo: {contraste(t['primaria'], t['fundo']):.2f}:1"
                + (" — **proibido como texto/link no tema claro (regra 6.2.1)**" if modo == "claro" else ""),
                f"- destaque sobre o fundo: {contraste(t['destaque'], t['fundo']):.2f}:1",
                f"- texto normal do tema sobre destaque: {contraste(t['texto'], t['destaque']):.2f}:1", ""]
        out += ["Terminal (cores ANSI sobre o fundo):", ""]
        nomes = ["preto", "vermelho", "verde", "amarelo", "azul", "magenta", "ciano", "branco"]
        for i, (normal, intenso) in enumerate(ANSI[modo]):
            out.append(f"- {nomes[i]}: {contraste(normal, t['fundo']):.2f}:1 · intenso {contraste(intenso, t['fundo']):.2f}:1")
        out.append("")
    return "\n".join(out)


def gerar(conf: Path, saida: Path) -> list[Path]:
    tokens = ler_tokens(conf)
    for modo, t in tokens["temas"].items():
        t["_modo"] = modo
    escritos = []

    def escrever(rel: str, texto: str):
        p = saida / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(texto, encoding="utf-8")
        escritos.append(p)

    for modo, nome in (("escuro", "GrosDark"), ("claro", "GrosLight")):
        t = tokens["temas"][modo]
        escrever(f"color-schemes/{nome}.colors", esquema_kde(nome, t))
        escrever(f"konsole/{nome}.colorscheme", esquema_konsole(t))
    escuro = tokens["temas"]["escuro"]
    escrever("xdg/kdeglobals", "# GERADO por theme/gerar.py a partir do distro.conf — NÃO EDITE À MÃO.\n"
             + kdeglobals("GrosDark", escuro, tokens["fontes"], tokens["forma"]).split("\n", 1)[1])
    f = tokens["fontes"]
    escrever("konsole/GROS.profile", perfil_konsole("GROS", "GrosDark", f))
    escrever("konsole/GROS-ROS.profile", perfil_konsole("GROS ROS", "GrosDark", f,
             comando="/bin/bash --rcfile /usr/share/gros/ros/bashrc-ros", aba=escuro["primaria"]))
    escrever("konsole/GROS-Claude.profile", perfil_konsole("GROS Claude", "GrosDark", f,
             comando="/usr/bin/gros claude", aba=escuro["destaque"]))
    escrever("konsole/GROS-Embarcados.profile", perfil_konsole("GROS Embarcados", "GrosDark", f, aba=escuro["texto_secundario"]))
    escrever("contraste.md", relatorio(tokens))
    return escritos


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--conf", type=Path, default=RAIZ / "distro.conf")
    ap.add_argument("--saida", type=Path, default=RAIZ / "theme" / "saida")
    ap.add_argument("--checar", action="store_true")
    a = ap.parse_args()

    tokens = ler_tokens(a.conf)
    for modo, t in tokens["temas"].items():
        t["_modo"] = modo
    falhas = checar(tokens)
    if a.checar:
        for f in falhas:
            print("CONTRASTE:", f, file=sys.stderr)
        return 1 if falhas else 0
    for p in gerar(a.conf, a.saida):
        print("gerado:", p.relative_to(RAIZ) if p.is_relative_to(RAIZ) else p)
    for f in falhas:
        print("CONTRASTE:", f, file=sys.stderr)
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
