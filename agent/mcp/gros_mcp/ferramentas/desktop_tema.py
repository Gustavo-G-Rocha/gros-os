"""Uma cor do tema GROS trocada só nesta conta (plano 5.5, `tema_token`; ADR 0036).

O distro.conf não muda: a troca fica em ~/.config/gros/tokens.ini, com as mesmas seções dele. As cores do Plasma saem do
próprio theme/gerar.py, que o gros-theme instala em /usr/lib/gros/theme, para ~/.local/share/color-schemes, que ganha do
esquema de mesmo nome do pacote: a troca dia/noite e o `gros theme` continuam funcionando.
"""
from __future__ import annotations

import configparser
import functools
import importlib.util
import os
import re
from pathlib import Path

from .. import config
from ..registro import ErroFerramenta, booleano, ferramenta, texto
from ._comum import etc
from ._desktop import escrita_permitida, exigir_sessao, gravar, guardar, pasta_config, pasta_dados

ESQUEMAS = {"escuro": "GrosDark", "claro": "GrosLight"}
RE_COR = re.compile(r"#[0-9A-Fa-f]{6}")
CABECALHO = "# Cores do tema trocadas só nesta conta (ferramenta tema_token do gros-mcp). Apagar uma linha volta à cor do GROS.\n"


@functools.cache
def _gerar():
    pasta = "/usr/lib/gros/theme" if config.INSTALADO else os.path.join(config.AQUI, "..", "..", "..", "theme")
    try:
        spec = importlib.util.spec_from_file_location("gros_gerar_tema", os.path.join(pasta, "gerar.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m
    except (OSError, ImportError) as e:
        raise ErroFerramenta(f"falta o gerador de cores do pacote gros-theme ({e})") from None


def _distro_conf() -> str:
    return os.path.join(etc(), "distro.conf")


def _nomes(modo: str) -> dict[str, str]:
    """nome da cor -> seção do distro.conf em que ela está."""
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(_distro_conf(), encoding="utf-8")
    return {k: s for s in (f"cores.{modo}", f"derivadas.{modo}") if cp.has_section(s) for k, v in cp[s].items() if RE_COR.fullmatch(v)}


def _tokens_ini() -> str:
    return os.path.join(pasta_config(), "gros", "tokens.ini")


def _minhas() -> configparser.ConfigParser:
    cp = configparser.ConfigParser(interpolation=None)
    try:
        cp.read(_tokens_ini(), encoding="utf-8")
    except (configparser.Error, UnicodeDecodeError) as e:
        raise ErroFerramenta(f"o {_tokens_ini()} está quebrado ({str(e).splitlines()[0]}): conserte ou apague") from None
    return cp


def _tema(modo: str, minhas: configparser.ConfigParser) -> tuple[dict, dict]:
    """(tokens do modo já com as trocas desta conta, só as trocas). Troca que não é cor, ou de nome que saiu do GROS, não vale."""
    t = _gerar().ler_tokens(Path(_distro_conf()))["temas"][modo]
    trocas = {n: minhas[s][n].upper() for n, s in _nomes(modo).items()
              if minhas.has_option(s, n) and RE_COR.fullmatch(minhas[s][n])}
    return {**t, **trocas, "_modo": modo}, trocas


def _contrastes(t: dict, nome: str) -> list[str]:
    g = _gerar()
    return [f"{desc}: {g.contraste(frente, fundo):.2f}:1 (mínimo {minimo:g}:1)"
            for frente, fundo, minimo, desc in g.pares_do_plasma(t) if t[nome] in (frente, fundo)][:8]


def _em_uso(ctx) -> str:
    r = ctx.rodar(["kreadconfig6", "--file", "kdeglobals", "--group", "General", "--key", "ColorScheme"], timeout=10)
    return r.out.strip() if r.ok else ""


def _reaplicar(ctx, esquema: str) -> None:
    """O plasma-apply-colorscheme não faz nada quando o esquema pedido já é o anotado: tira a anotação antes, sem avisar
    ninguém, e quem põe de volta é ele."""
    nota = ["kwriteconfig6", "--file", "kdeglobals", "--group", "General", "--key", "ColorScheme"]
    r = ctx.mudar([*nota, "GrosTrocando"], timeout=10)
    if r.ok:
        r = ctx.mudar(["plasma-apply-colorscheme", esquema], timeout=30)
    if not r.ok or _em_uso(ctx) != esquema:
        ctx.mudar([*nota, esquema], timeout=10)
        raise ErroFerramenta(f"o Plasma não aplicou as cores: {r.resumo_erro(2)}")


@ferramenta("tema_token", "Trocar uma cor do tema",
            "Troca uma cor do tema GROS só nesta conta, na hora, no Plasma e nos programas do KDE (boot, login e o distro.conf não "
            "mudam). Sem nome, lista as cores. Recusa a que deixar texto ilegível (contraste WCAG) e devolve o antes e o depois. "
            "padrao=true volta à cor do GROS. Volta com gros changes undo.", "sistema",
            {"modo": texto("De qual tema.", enum=list(ESQUEMAS)),
             "nome": texto("Nome da cor, como no distro.conf: primaria, fundo, link.", r"^[a-z][a-z_]{1,39}$", maximo=40),
             "valor": texto("A cor nova, #RRGGBB.", r"^#[0-9A-Fa-f]{6}$", maximo=7),
             "padrao": booleano("Voltar à cor do GROS."),
             "simular": booleano("Só confere o contraste e mostra o antes e o depois.")},
            ["modo"], timeout=60, idempotente=True, so_usuario=True)
def tema_token(a, ctx):
    modo, esquema, nomes, minhas = a["modo"], ESQUEMAS[a["modo"]], _nomes(a["modo"]), _minhas()
    antes, trocas = _tema(modo, minhas)
    if "nome" not in a:
        return {"cores": {n: antes[n] for n in nomes}, "trocadas_nesta_conta": trocas, "resumo": f"cores do tema {modo}"}
    nome = a["nome"]
    if nome not in nomes:
        raise ErroFerramenta(f"o tema {modo} não tem a cor {nome}. Tem: {', '.join(nomes)}")
    if ("valor" in a) == a["padrao"]:
        raise ErroFerramenta("diga o valor ou padrao=true, um dos dois")
    secao = nomes[nome]
    if a["padrao"]:
        if minhas.has_section(secao):
            minhas.remove_option(secao, nome)
    else:
        if not minhas.has_section(secao):
            minhas.add_section(secao)
        minhas[secao][nome] = a["valor"].upper()
    depois, sobram = _tema(modo, minhas)
    r = {"modo": modo, "nome": nome, "antes": antes[nome], "depois": depois[nome], "contraste": _contrastes(depois, nome)}
    falhas = _gerar().checar({"temas": {modo: depois}}, _gerar().pares_do_plasma)      # Konsole e VS Code não mudam por aqui
    if falhas and not a["padrao"]:                        # voltar ao que o GROS traz nunca é recusado
        raise ErroFerramenta("essa cor deixa texto difícil de ler. Nada foi alterado: " + "; ".join(falhas[:6]), r)
    if a["simular"] or trocas == sobram:
        return {**r, "resumo": f"{nome}: " + ("já está assim" if trocas == sobram else f"iria de {antes[nome]} para {depois[nome]}")}
    exigir_sessao("não dá para trocar a cor do tema")
    destino = os.path.join(pasta_dados(), "color-schemes", f"{esquema}.colors")
    for p in (destino, _tokens_ini()):
        escrita_permitida(p)
    era = None
    if os.path.exists(destino):
        with open(destino, encoding="utf-8", errors="replace") as f:
            era = f.read()
        if not era.startswith("# GERADO por theme/gerar.py"):
            raise ErroFerramenta(f"o dono tem um esquema próprio em {destino}: não passo por cima")
    guardar(ctx, {"modo": modo, "nome": nome, **({"valor": trocas[nome]} if nome in trocas else {"padrao": True})})
    ctx.antes_de_mudar(f"grava {nome}={depois[nome]} em {_tokens_ini()} e o esquema {destino}")

    def por(texto_ini: str | None, cores: str | None) -> None:
        for caminho, corpo in ((_tokens_ini(), texto_ini), (destino, cores)):
            if corpo is not None:
                gravar(caminho, corpo)
            elif os.path.lexists(caminho):
                os.unlink(caminho)
    try:
        with open(_tokens_ini(), encoding="utf-8") as f:
            ini_era = f.read()
    except FileNotFoundError:
        ini_era = None
    secoes = "".join(f"\n[{s}]\n" + "".join(f"{k} = {v}\n" for k, v in minhas[s].items()) for s in minhas.sections() if minhas[s])
    por(CABECALHO + secoes if secoes else None, _gerar().esquema_kde(esquema, depois) if sobram else None)
    na_tela = _em_uso(ctx) == esquema
    if na_tela:
        try:
            _reaplicar(ctx, esquema)
        except ErroFerramenta:
            por(ini_era, era)
            raise
    return {**r, "na_tela": na_tela, "resumo": f"{nome} do tema {modo}: {antes[nome]} -> {depois[nome]}"
            + ("" if na_tela else f" (aparece quando o tema {modo} entrar)")}
