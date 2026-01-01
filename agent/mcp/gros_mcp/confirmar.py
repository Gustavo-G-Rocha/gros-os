"""A pergunta na tela do ctx.confirmar(): um kdialog, no molde do hook aprovacao-na-tela (ADR 0012).

Só o clique do dono em "Confirmar" vale como sim. Sem tela, em rotina, com a tela desligada (em agent.conf, ou porque a
sessão é pelo celular: ADR 0029), sem um kdialog que seja do root, com o tempo esgotado ou com a janela derrubada, ninguém
respondeu: quem chama deixa pendência.
O programa e o ambiente da janela saem do ganchos.py, que não deixa a sessão trocar nenhum dos dois.
"""
from __future__ import annotations

import html
import os
import shlex
import subprocess

from . import config, executar, portao  # noqa: F401 — o portao põe a pasta do agente no sys.path

MAX_TEXTO = 1500


def perguntar(titulo: str, texto: str, no_maximo_s: float | None = None) -> tuple[bool | None, str]:
    """(True, "") confirmou · (False, "") disse não · (None, por quê) ninguém respondeu."""
    import ganchos                       # só aqui: ele precisa do Linux, e o --doc roda em qualquer lugar
    if ganchos.em_rotina():
        return None, f"a rotina {ganchos.em_rotina()[:80]} roda sem ninguém na frente da tela"
    if ganchos.conf_valor("aprovacao", "na_tela", "sim").lower() in ("nao", "não", "no", "0", "false"):
        return None, "a aprovação na tela está desligada em agent.conf"
    if os.environ.get("GROS_APROVACAO_NA_TELA", "").strip() == "0":      # vale instalado: só tira a janela
        return None, "a sessão é pelo celular (Remote Control), e a confirmação na tela do PC está desligada nela"
    if not ganchos.sessao_grafica():
        return None, "não há sessão gráfica aberta"
    kdialog = config.var("GROS_KDIALOG") or ("/usr/bin/kdialog" if ganchos.programa_do_sistema("/usr/bin/kdialog") else "")
    if not kdialog:
        return None, "o kdialog não está instalado"
    if len(texto) > MAX_TEXTO:           # o dono não pode dizer sim ao que não leu
        texto = texto[:MAX_TEXTO] + f"\n[… faltam {len(texto) - MAX_TEXTO} caracteres: na dúvida, diga não]"
    corpo = (f"<html><p><b>{html.escape(titulo)}</b></p><pre>{html.escape(texto)}</pre>"
             "<p>Quem pede é o Claude, pelo gros-mcp. “Confirmar” vale só para esta vez.</p></html>")
    args = [*shlex.split(kdialog), "--title", "GROS — o Claude pede a sua confirmação", "--warningyesno", corpo,
            "--yes-label", "Confirmar", "--no-label", "Não"]
    prazo = float(config.var("GROS_APROVACAO_TEMPO_S", "120"))
    prazo = min(prazo, no_maximo_s or prazo)
    try:
        codigo = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=prazo,
                                env={**ganchos.ambiente_da_tela(), **executar.marca()}).returncode
    except subprocess.TimeoutExpired:
        return None, f"ninguém respondeu em {prazo:g} s"
    except OSError as e:
        return None, f"a janela não abriu ({e.strerror or e})"
    if codigo in (0, 1):
        return codigo == 0, ""
    return None, "a janela foi fechada sem resposta"
