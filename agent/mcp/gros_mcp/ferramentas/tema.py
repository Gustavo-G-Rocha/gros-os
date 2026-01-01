"""Desktop e tema (plano 5.5, "Desktop e tema"; 5.9 — primeiro caminho: comandos do KDE, nada de clicar).

tema_aplicar usa `gros theme dark|light|auto`: o agente faz exatamente o que o dono faria à mão (dark/light fixam o
tema global e desligam a troca dia/noite do Plasma; auto religa — ADR 0008/0015).
O tema em si nunca é editado: as cores saem do distro.conf (regra 2 do CLAUDE.md).
"""
from __future__ import annotations

import glob
import os

from ..registro import ErroFerramenta, ferramenta, texto

ESQUEMAS = {"escuro": "GrosDark", "claro": "GrosLight"}
CLI = {"escuro": "dark", "claro": "light", "auto": "auto"}


def _ler_kde(ctx, arquivo: str, grupo: str, chave: str) -> str | None:
    r = ctx.rodar(["kreadconfig6", "--file", arquivo, "--group", grupo, "--key", chave], timeout=10)
    return r.out.strip() or None if r.ok else None


@ferramenta("tema_estado", "Tema atual",
            "Esquema de cor, tema global e ícones em uso no Plasma, e se é o tema do GROS (claro/escuro).", "leitura")
def tema_estado(a, ctx):
    instalados = sorted(os.path.basename(p)[:-7] for p in glob.glob("/usr/share/color-schemes/Gros*.colors"))
    if ctx.rodar(["kreadconfig6", "--help"], timeout=10).ausente:
        return {"plasma": False, "motivo": "kreadconfig6 não encontrado (sem Plasma nesta máquina)",
                "esquemas_gros_instalados": instalados}
    esquema = _ler_kde(ctx, "kdeglobals", "General", "ColorScheme")
    modo = next((m for m, e in ESQUEMAS.items() if e == esquema), None)
    return {"plasma": True, "esquema": esquema, "modo_gros": modo, "e_tema_gros": modo is not None,
            "tema_global": _ler_kde(ctx, "kdeglobals", "KDE", "LookAndFeelPackage"),
            "icones": _ler_kde(ctx, "kdeglobals", "Icons", "Theme"),
            "sessao_grafica": bool(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")),
            "esquemas_gros_instalados": instalados}


def _modo_escolhido(ctx) -> str | None:
    """O escolhido hoje, como o `gros theme status`: 'auto' com a troca dia/noite ligada; senão o esquema do GROS
    em uso ('escuro'/'claro'); None se for tema de fora do GROS ou não der para ler."""
    if (_ler_kde(ctx, "kdeglobals", "KDE", "AutomaticLookAndFeel") or "").lower() in ("true", "1", "yes", "on"):
        return "auto"
    esquema = _ler_kde(ctx, "kdeglobals", "General", "ColorScheme")
    return next((m for m, e in ESQUEMAS.items() if e == esquema), None)


@ferramenta("tema_aplicar", "Aplicar tema escuro/claro/automático",
            "Fixa o tema escuro ou claro do GROS (aplica o tema global e desliga a troca automática dia/noite do Plasma) "
            "ou volta ao automático (claro de dia, escuro à noite). O mesmo que 'gros theme dark|light|auto'. "
            "O desfazer devolvido diz o modo de antes. Só funciona dentro de uma sessão Plasma.", "sistema",
            {"modo": texto("Qual tema.", enum=["escuro", "claro", "auto"])}, ["modo"], timeout=60, idempotente=True, so_usuario=True)
def tema_aplicar(a, ctx):
    if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        raise ErroFerramenta("sem sessão gráfica neste processo (WAYLAND_DISPLAY/DISPLAY vazios): abra o Claude "
                             "dentro do Plasma, ou o dono roda: gros theme " + CLI[a["modo"]])
    anterior = _modo_escolhido(ctx)
    ctx.guardar_anterior({"modo": anterior})
    r = ctx.mudar(["gros", "theme", CLI[a["modo"]]], timeout=60)
    if not r.ok:
        raise ErroFerramenta(f"gros theme falhou: {r.resumo_erro()}")
    if anterior == a["modo"]:
        desfazer = "nada a desfazer: já era esse o tema"
    elif anterior:
        desfazer = f"tema_aplicar com modo={anterior} (gros theme {CLI[anterior]})"
    else:
        desfazer = "o tema de antes não era do GROS: o dono escolhe de novo nas Configurações do sistema"
    return {"modo": a["modo"], "anterior": anterior, "esquema": ESQUEMAS.get(a["modo"]),
            "resumo": f"tema {a['modo']} aplicado", "desfazer": desfazer}
