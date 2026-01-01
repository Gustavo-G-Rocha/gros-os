"""O próprio agente: estado, registro do que fez, notificação na tela (plano 5.5, "Agente" e "notificar").

O estado sai do operar.py do gros-agent (o mesmo do `gros agent status` e do widget) e o registro, do registro.py (o
mesmo do `gros changes`): aqui não há segunda fonte.
`notificar` está como leitura no portão (não muda o sistema: só mostra um aviso); vai para o journal como tudo.
"""
from __future__ import annotations

import datetime as dt
import glob
import json
import os
import time

from .. import NOME, auditoria, config, portao, versao
from ..registro import REGISTRO, ErroFerramenta, ferramenta, inteiro, texto
from . import _comum as c


def _iso(us) -> str | None:
    """Microssegundos desde 1970 (systemd, journal) -> ISO local; 0 e vazio = nunca."""
    try:
        return dt.datetime.fromtimestamp(int(us) / 1e6).astimezone().isoformat(timespec="seconds") if int(us) > 0 else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _timers(ctx, escopo: str) -> list[dict]:
    base = ["systemctl", "--user"] if escopo == "usuario" else ["systemctl"]
    r = ctx.rodar([*base, "list-timers", "--all", "--output=json", "--no-pager", "gros-*"], timeout=10)
    try:
        lidos = json.loads(r.out or "[]")
    except ValueError:
        return []
    return [{"unidade": t.get("unit"), "escopo": escopo, "proxima": _iso(t.get("next")), "ultima": _iso(t.get("last"))}
            for t in lidos if isinstance(t, dict)]


@ferramenta("agente_estado", "Estado do agente",
            "Nível de autonomia, parada de emergência, perfil de plano (pro/max), versão do Claude Code e do gros-mcp, "
            "pendências esperando o dono, últimas ações, rotinas (última execução e próximos horários, do sistema e do "
            "usuário), gasto estimado quando medido e liberações únicas ativas. O mesmo que 'gros agent status'.", "leitura")
def agente_estado(a, ctx):
    import nivel                         # do gros-agent, como o operar; só aqui, porque importam os hooks
    import operar
    e = operar.estado(versao_claude=False)
    claude = ctx.rodar(["claude", "--version"], timeout=15)      # só o do sistema: o de ~/.local/bin não é executado daqui
    versao_claude = claude.out.strip().splitlines()[0] if claude.ok and claude.out.strip() else e.get("claude")
    fichas_dir = config.var("GROS_FICHAS", "/run/gros/fichas")
    fichas = 0
    for f in glob.glob(os.path.join(fichas_dir, str(os.getuid()), "*")):
        try:
            if 0 <= time.time() - os.path.getmtime(f) < 600:
                fichas += 1
        except OSError:
            pass
    return {"nivel": portao.nivel(), "nome_nivel": e.get("nome_nivel"), "emergencia": portao.emergencia(),
            "sudo": " ".join(nivel.linhas()) or None,        # por que ele pede senha mesmo nos níveis 2 e 3
            "plano": e.get("plano"), "claude_code": versao_claude,
            "gros_mcp": {"versao": versao(), "nome": NOME, "ferramentas": len(REGISTRO)},
            "pendencias": e.get("pendencias", []), "ultimas_acoes": e.get("ultimas_acoes", []),
            "rotinas": {"ultima_execucao": e.get("rotinas", {}), "horarios": _timers(ctx, "sistema") + _timers(ctx, "usuario")},
            "liberacoes_ativas": fichas, "avisos": e.get("avisos", []),
            # o que o agent/ acrescentar ao status (gasto, acesso remoto) aparece aqui sem mexer nesta ferramenta
            **{k: v for k, v in e.items() if k not in ("parado", "nivel", "nome_nivel", "plano", "claude", "pendencias", "ultimas_acoes",
                                                       "rotinas", "avisos")}}


CAMPOS_REGISTRO = ("id", "ts", "tipo", "nivel", "origem", "rotina", "agente", "ferramenta", "resumo", "alvo", "motivo", "regra", "classe", "resultado",
                   "erro", "escopo", "anterior", "snapshot_antes", "etckeeper", "arquivos", "comandos", "duracao_s", "sessao")
TIPOS_REGISTRO = {"acoes": ("mudanca", "rotina"), "pendencias": ("pendencia",), "recusas": ("aviso",),
                  "tudo": ("mudanca", "pendencia", "rotina", "config", "aviso")}


def _do_historico(a) -> list[dict]:
    itens = []
    for r in auditoria.registros():
        if r.get("tipo") not in TIPOS_REGISTRO[a["tipo"]] or (a["tipo"] == "recusas" and r.get("resultado") != "recusado"):
            continue
        if a["tipo"] == "acoes" and a.get("ferramenta") not in auditoria.registro.EDICAO and not auditoria.registro.no_historico(r):
            continue                                      # o mesmo corte do `gros changes list`
        item = {k: r[k] for k in CAMPOS_REGISTRO if r.get(k) is not None}
        item["id"] = "ag-" + str(r["id"])
        item["quando"] = item.pop("ts", None)
        itens.append(item)
    return itens


def _do_journal(a, ctx) -> list[dict]:
    """Cada linha com a hora do journal e os campos GROS_* que os hooks e o servidor gravam."""
    args = ["journalctl", "--no-pager", "-q", "-o", "json", "-t", "gros-agent", "-n", "2000"]
    if a.get("desde"):
        args.append("--since=" + a["desde"])
    r = ctx.rodar(args, timeout=30, limite=8_000_000)
    itens = []
    for linha in r.out.splitlines():
        try:
            e = json.loads(linha)
        except ValueError:
            continue
        msg = c.mensagem_journal(e.get("MESSAGE"))
        item = {"quando": _iso(e.get("__REALTIME_TIMESTAMP")), "mensagem": c.cortar(msg, 300)}
        for k in ("evento", "ferramenta", "classe", "resultado", "agente", "rotina", "motivo", "erro", "registro", "sessao"):
            v = c.mensagem_journal(e.get("GROS_" + k.upper()))
            if v:
                item[k] = c.cortar(v, 300)
        if c.mensagem_journal(e.get("GROS_DECISAO")) == "deny":      # o portão nega antes de a ferramenta rodar
            item["resultado"] = "recusado"
        if "resultado" not in item and item.get("evento", "").startswith("PostToolUse"):
            item["resultado"] = "falhou" if msg.startswith("FALHOU ") else "ok"
        itens.append(item)
    itens.reverse()
    return itens


@ferramenta("agente_registro", "Registro do agente",
            "O que o agente fez, por ferramenta, Bash ou edição: quando, motivo, resultado, snapshot e sessão; o id serve em "
            "'gros changes show|undo'. Edição de arquivo de projeto só aparece com tipo=tudo ou ferramenta=Edit/Write. "
            "Com fonte=journal, inclui também as leituras e as recusas.", "leitura",
            {"fonte": texto("Histórico de mudanças ou journal (journalctl -t gros-agent).", enum=["mudancas", "journal"],
                            default="mudancas"),
             "tipo": texto("Com fonte=mudancas: o que mostrar.", enum=list(TIPOS_REGISTRO), default="acoes"),
             "ferramenta": texto("Só desta ferramenta (ex.: pacote_instalar, Bash, Edit).", r"^[A-Za-z][A-Za-z0-9_-]{1,99}$", maximo=100),
             "resultado": texto("Filtrar por resultado.", enum=["todos", "ok", "falhou", "andamento", "recusado"], default="todos"),
             "desde": texto("Só a partir desta data (AAAA-MM-DD).", c.DATA, maximo=10),
             "limite": inteiro("Quantas linhas.", 1, 200, 20)})
def agente_registro(a, ctx):
    itens = _do_historico(a) if a["fonte"] == "mudancas" else _do_journal(a, ctx)
    if a.get("ferramenta"):
        nomes = (a["ferramenta"], "mcp__gros__" + a["ferramenta"])
        itens = [i for i in itens if i.get("ferramenta") in nomes]
    if a["resultado"] != "todos":
        itens = [i for i in itens if i.get("resultado") == a["resultado"]]
    if a.get("desde"):
        itens = [i for i in itens if str(i.get("quando") or "")[:10] >= a["desde"]]
    return {"fonte": a["fonte"], "registros": itens[: a["limite"]], "total": len(itens)}


@ferramenta("notificar", "Notificação na tela",
            "Mostra uma notificação no desktop (Plasma) em nome do Claude. Não use para pedir senha ou token.", "leitura",
            {"titulo": texto("Título curto.", maximo=80),
             "mensagem": texto("Texto da notificação.", maximo=300),
             "urgencia": texto("Urgência.", enum=["baixa", "normal", "critica"], default="normal")},
            ["titulo", "mensagem"])
def notificar(a, ctx):
    t = (a["titulo"] + " " + a["mensagem"]).lower()
    if any(p in t for p in ("senha", "password", "token", "chave privada", "credencial")):
        raise ErroFerramenta("recusado: notificação não pede senha, token nem credencial (plano 5.12).")
    urg = {"baixa": "low", "normal": "normal", "critica": "critical"}[a["urgencia"]]
    r = ctx.rodar(["notify-send", "-a", "Claude (GROS)", "-u", urg, "--", a["titulo"], a["mensagem"]], timeout=10)
    if r.ausente:
        raise ErroFerramenta("notify-send não encontrado (pacote libnotify-bin)")
    if not r.ok:
        raise ErroFerramenta(f"não consegui notificar (há sessão gráfica?): {r.resumo_erro(2)}")
    return {"mostrada": True, "titulo": a["titulo"]}
