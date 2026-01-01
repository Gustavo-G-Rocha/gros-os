#!/usr/bin/env python3
"""Gera os arquivos de tema do GROS a partir do distro.conf (fonte única).

Saída (em theme/saida/, nunca editada à mão):
  color-schemes/GrosDark.colors, GrosLight.colors   -> /usr/share/color-schemes/
  konsole/GrosDark.colorscheme, GrosLight.colorscheme -> /usr/share/konsole/
  aplicativos/                                       -> VS Code, Kate, Firefox e o tema.json (theme/aplicativos.py)
  contraste.md                                       -> relatório WCAG
  raiz/, calamares/, galeria/                        -> identidade visual (theme/identidade.py)

Uso: gerar.py [--conf distro.conf] [--saida theme/saida] [--checar] [--sem-raster] [-v]
  --checar: não escreve nada; sai com erro se algum par obrigatório ficar abaixo do mínimo.
"""
from __future__ import annotations

import argparse
import configparser
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "theme"))

import aplicativos  # noqa: E402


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

CORES_TERMINAL = ("preto", "vermelho", "verde", "amarelo", "azul", "magenta", "ciano", "branco")


def paleta_terminal(secao: dict, t: dict) -> list[tuple[str, str]]:
    """[(normal, intenso)] na ordem ANSI. Valor sem # é o nome de um token do mesmo tema."""
    def cor(chave: str) -> str:
        v = secao[chave].strip()
        if not v.startswith("#"):
            if v not in t:
                raise ValueError(f"[terminal] {chave} = {v}: não é cor (#RRGGBB) nem token do tema")
            v = t[v]
        rgb(v)
        return v
    return [(cor(c), cor(f"{c}_intenso")) for c in CORES_TERMINAL]


def ler_tokens(conf: Path) -> dict:
    cp = configparser.ConfigParser()
    cp.read(conf, encoding="utf-8")
    temas = {}
    for modo in ("escuro", "claro"):
        t = dict(cp[f"cores.{modo}"])
        t.update(cp[f"derivadas.{modo}"])
        t["_terminal"] = paleta_terminal(cp[f"terminal.{modo}"], t)
        t["_modo"] = modo
        temas[modo] = t
    return {"distro": dict(cp["distro"]), "temas": temas, "fontes": dict(cp["fontes"]), "forma": dict(cp["forma"])}


# Pares que PRECISAM passar (regra 6.2 do plano). (frente, fundo, mínimo, descrição)
def pares_do_plasma(t: dict) -> list[tuple[str, str, float, str]]:
    """O que o esquema de cor do KDE mostra. É só isto que a ferramenta tema_token troca numa conta (ADR 0036)."""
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
        *pares_kde(t),
    ]


def pares_obrigatorios(t: dict) -> list[tuple[str, str, float, str]]:
    return [*pares_do_plasma(t), *pares_terminal(t), *aplicativos.pares(t)]


def pares_kde(t: dict) -> list[tuple[str, str, float, str]]:
    """Todo texto (4,5:1) e todo contorno (3:1) de cada grupo do esquema, sobre os dois fundos do grupo."""
    pares = []
    for grupo, c in grupos_kde(t).items():
        for papel, cor in c.items():
            if papel.startswith("Background"):
                continue
            minimo = 4.5 if papel.startswith("Foreground") else 3.0
            pares += [(cor, c[f], minimo, f"KDE {grupo}: {papel} sobre {f}")
                      for f in ("BackgroundNormal", "BackgroundAlternate")]
    return pares


def pares_terminal(t: dict) -> list[tuple[str, str, float, str]]:
    # os dois "pretos" do escuro são quase o fundo de propósito: programa de terminal os usa como fundo
    return [(cor, t["fundo"], 4.5, f"terminal: {nome}{sufixo}")
            for nome, par in zip(CORES_TERMINAL, t["_terminal"]) for cor, sufixo in zip(par, ("", " intenso"))
            if not (nome == "preto" and t["_modo"] == "escuro")]


def checar(tokens: dict, pares=pares_obrigatorios) -> list[str]:
    falhas = []
    for modo, t in tokens["temas"].items():
        for frente, fundo, minimo, desc in pares(t):
            r = contraste(frente, fundo)
            if r < minimo:
                falhas.append(f"[{modo}] {desc}: {r:.2f}:1 < {minimo}:1 ({frente} sobre {fundo})")
    return falhas


# ---------- esquema de cor do KDE ----------

def _grupo(fundo: str, alt: str, t: dict) -> dict:
    return {
        "BackgroundAlternate": alt,
        "BackgroundNormal": fundo,
        "DecorationFocus": t["link"],
        "DecorationHover": t["contorno"],
        "ForegroundActive": t["primaria"] if t["_modo"] == "escuro" else t["link"],
        "ForegroundInactive": t["texto_secundario"],
        "ForegroundLink": t["link"],
        "ForegroundNegative": t["negativo"],
        "ForegroundNeutral": t["aviso"],
        "ForegroundNormal": t["texto"],
        "ForegroundPositive": t["positivo"],
        "ForegroundVisited": t["link_visitado"],
    }


def grupos_kde(t: dict) -> dict[str, dict[str, str]]:
    sel_texto = t["texto_sobre_primaria"]
    return {
        "Colors:Button": _grupo(t["secundaria"], t["cartao"], t),
        "Colors:Complementary": _grupo(t["cartao"], t["secundaria"], t),
        "Colors:Header": _grupo(t["secundaria"], t["cartao"], t),
        "Colors:Header][Inactive": _grupo(t["cartao"], t["secundaria"], t),
        # Sobre a seleção (âmbar) tudo é escuro, inclusive link, estados e contornos (regra 6.2.3).
        "Colors:Selection": {
            "BackgroundAlternate": t["primaria_hover"],
            "BackgroundNormal": t["primaria"],
            **{k: sel_texto for k in ("DecorationFocus", "DecorationHover", "ForegroundActive")},
            "ForegroundInactive": misturar(sel_texto, t["primaria"], 0.25),
            **{k: sel_texto for k in ("ForegroundLink", "ForegroundNegative", "ForegroundNeutral", "ForegroundNormal",
                                      "ForegroundPositive", "ForegroundVisited")},
        },
        "Colors:Tooltip": _grupo(t["cartao"], t["secundaria"], t),
        "Colors:View": _grupo(t["fundo"], t["cartao"], t),
        "Colors:Window": _grupo(t["fundo"], t["cartao"], t),
    }


def esquema_kde(nome: str, t: dict) -> str:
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
    for g, chaves in grupos_kde(t).items():
        linhas.append(f"[{g}]")
        linhas += [f"{k}={kde(v)}" for k, v in chaves.items()]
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
        # tema global do GROS + troca automática dia/noite (Plasma 6.5+, lookandfeelsettings.kcfg)
        f"LookAndFeelPackage=org.gros.{t['_modo']}",
        "AutomaticLookAndFeel=true",
        "DefaultDarkLookAndFeel=org.gros.escuro",
        "DefaultLightLookAndFeel=org.gros.claro",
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
              f"Font={_fonte(fontes['codigo'], fontes['codigo_pt'])}"]
    if aba:
        linhas.append(f"TabColor={aba}")             # o Konsole só lê a cor da aba em [Appearance] (Profile.cpp)
    linhas += ["", "[General]", f"Name={nome}", "Parent=FALLBACK/", "TerminalColumns=120", "TerminalRows=32"]
    if comando:
        linhas.append(f"Command={comando}")
    linhas += ["", "[Scrolling]", "HistorySize=10000", "", "[Terminal Features]", "BlinkingCursorEnabled=false", ""]
    return "\n".join(linhas)


# ---------- Konsole ----------

def esquema_konsole(t: dict, nome: str = "") -> str:
    nome = nome or ("GROS Escuro" if t["_modo"] == "escuro" else "GROS Claro")
    linhas = ["# GERADO por theme/gerar.py a partir do distro.conf — NÃO EDITE À MÃO."]

    def bloco(sec: str, cor: str):
        linhas.extend([f"[{sec}]", "Color=" + kde(cor), ""])

    bloco("Background", t["fundo"])
    bloco("BackgroundFaint", t["fundo"])
    bloco("BackgroundIntense", t["cartao"])
    for i, (normal, intenso) in enumerate(t["_terminal"]):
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
    return "\n".join(out)


def gerar(conf: Path, saida: Path, *, identidade_visual: bool = True, raster: bool = True,
          avisos: list[str] | None = None) -> list[Path]:
    tokens = ler_tokens(conf)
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
    # Os quatro perfis usam o esquema "GROS", que segue o tema: o do pacote é o escuro e, no tema claro, o
    # `_tema_apps.py seguir` põe o GROS-claro no ~/.local/share/konsole/GROS.colorscheme (ADR 0028).
    f = tokens["fontes"]
    segue = "GROS (segue o tema)"
    escrever("konsole/GROS.colorscheme", esquema_konsole(escuro, segue))
    escrever("aplicativos/konsole/GROS-claro.colorscheme", esquema_konsole(tokens["temas"]["claro"], segue))
    escrever("konsole/GROS.profile", perfil_konsole("GROS", "GROS", f))
    escrever("konsole/GROS-ROS.profile", perfil_konsole("GROS ROS", "GROS", f,
             comando="/bin/bash --rcfile /usr/share/gros/ros/bashrc-ros", aba=escuro["primaria"]))
    escrever("konsole/GROS-Claude.profile", perfil_konsole("GROS Claude", "GROS", f,
             comando="/usr/bin/gros claude", aba=escuro["destaque"]))
    escrever("konsole/GROS-Embarcados.profile", perfil_konsole("GROS Embarcados", "GROS", f, aba=escuro["texto_secundario"]))
    # fixos: para quem quer um terminal que não muda com o tema
    escrever("konsole/GROS-Escuro.profile", perfil_konsole("GROS Escuro", "GrosDark", f))
    escrever("konsole/GROS-Claro.profile", perfil_konsole("GROS Claro", "GrosLight", f))
    for rel, texto in aplicativos.arquivos(tokens).items():
        escrever(f"aplicativos/{rel}", texto)
    escrever("contraste.md", relatorio(tokens))
    if identidade_visual:
        import identidade  # noqa: PLC0415 — mesmo diretório
        feitos, av = identidade.gerar(tokens, saida, raster=raster)
        escritos += feitos
        if avisos is not None:
            avisos += av
        escrever("contraste.md", relatorio(tokens) + relatorio_identidade(tokens))
    return escritos


def relatorio_identidade(tokens: dict) -> str:
    import identidade  # noqa: PLC0415
    out = ["## Identidade visual (logo, papel de parede, boot, login, instalador)", "",
           "Toda combinação de cor que algum asset usa (theme/identidade.py, COMBINACOES).", "",
           "| Tema | Onde | Razão | Mínimo | OK |", "|---|---|---|---|---|"]
    for modo, frente, fundo, r, minimo, onde in identidade.combinacoes(tokens):
        out.append(f"| {modo} | {onde} (`{frente}` / `{fundo}`) | {r:.2f}:1 | {minimo}:1 | {'sim' if r >= minimo else '**NÃO**'} |")
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--conf", type=Path, default=RAIZ / "distro.conf")
    ap.add_argument("--saida", type=Path, default=RAIZ / "theme" / "saida")
    ap.add_argument("--checar", action="store_true")
    ap.add_argument("--sem-raster", action="store_true", help="não gera PNG (só SVG/texto); rápido")
    ap.add_argument("-v", "--verboso", action="store_true", help="lista cada arquivo gerado")
    a = ap.parse_args()

    tokens = ler_tokens(a.conf)
    falhas = checar(tokens)
    import identidade  # noqa: PLC0415
    falhas += [f"[{m}] {onde}: {r:.2f}:1 < {mi}:1" for m, _, _, r, mi, onde in identidade.combinacoes(tokens) if r < mi]
    if a.checar:
        for f in falhas:
            print("CONTRASTE:", f, file=sys.stderr)
        return 1 if falhas else 0
    avisos: list[str] = []
    escritos = gerar(a.conf, a.saida, raster=not a.sem_raster, avisos=avisos)
    if a.verboso:
        for p in escritos:
            print("gerado:", p.relative_to(RAIZ) if p.is_relative_to(RAIZ) else p)
    else:
        print(f"gerados {len(escritos)} arquivos em {a.saida.relative_to(RAIZ) if a.saida.is_relative_to(RAIZ) else a.saida}")
    for av in avisos:
        print("AVISO:", av, file=sys.stderr)
    for f in falhas:
        print("CONTRASTE:", f, file=sys.stderr)
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
