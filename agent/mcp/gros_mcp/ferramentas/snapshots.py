"""Snapshots e histórico de mudanças (plano 5.5, "Snapshots e mudanças"; 5.11 pista local)."""
from __future__ import annotations

import datetime as dt
import json
import shlex

from .. import auditoria
from ..registro import ErroFerramenta, ferramenta, inteiro, texto
from . import _comum as c


@ferramenta("snapshot_listar", "Listar snapshots",
            "Pontos de restauração do sistema (snapper, config root), do mais novo para o mais velho.", "leitura",
            {"limite": inteiro("Quantos mostrar.", 1, 200, 20)})
def snapshot_listar(a, ctx):
    args = ["snapper", "--jsonout", "-c", "root", "list"]
    r = ctx.rodar(args, timeout=30)
    if r.ausente:
        return {"disponivel": False, "motivo": "snapper não está instalado"}
    if not r.ok and ("ermission" in r.out + r.err or "No permissions" in r.out + r.err):
        r = ctx.rodar(args, timeout=30, root=True)
    if not r.ok:
        msg = r.resumo_erro()
        if "does not exist" in msg or "not configured" in msg:
            return {"disponivel": False, "motivo": "snapper sem configuração para / (a raiz precisa ser btrfs)"}
        if r.sem_senha:
            return {"disponivel": False,
                    "motivo": "listar snapshots precisa de root, e o sudo do agente pede a senha do dono; no terminal: gros snapshot list"}
        raise ErroFerramenta(f"snapper falhou: {msg}")
    try:
        dados = json.loads(r.out)
    except ValueError:
        raise ErroFerramenta("snapper devolveu algo que não é JSON")
    itens = []
    for s in dados.get("root", []):
        if s.get("number") == 0:
            continue                                      # "current" não é um ponto de restauração
        ud = s.get("userdata") or {}
        itens.append({"numero": s.get("number"), "tipo": s.get("type"), "pre": s.get("pre-number"),
                      "quando": s.get("date"), "descricao": c.cortar(s.get("description") or "", 200),
                      "limpeza": s.get("cleanup") or None,
                      "do_agente": isinstance(ud, dict) and ud.get("origem") == "gros-agent"})
    itens.sort(key=lambda s: s["numero"] or 0, reverse=True)
    return {"disponivel": True, "snapshots": itens[: a["limite"]], "total": len(itens),
            "desfazer": "pelo dono, no terminal: gros snapshot undo <número> (os arquivos voltam ao que eram nesse ponto, "
                        "sem reiniciar) ou gros snapshot boot <número> (o sistema inteiro, no próximo boot)"}


@ferramenta("snapshot_criar", "Criar ponto de restauração",
            "Cria um snapshot do sistema (snapper) com uma descrição — o mesmo que 'gros snapshot create --auto'.",
            "sistema", {"descricao": texto("Para que serve este ponto (aparece na lista).", minimo=3, maximo=120)},
            ["descricao"], timeout=120, idempotente=False)
def snapshot_criar(a, ctx):
    ok, por_que = auditoria.snapshot_disponivel()
    if not ok:
        raise ErroFerramenta(f"sem snapshot nesta máquina: {por_que}")
    snap = auditoria.criar_snapshot("gros-mcp: " + a["descricao"], reaproveitar=False, timeout=120)
    ctx.snapshot = snap                                   # tentou de verdade: entra no histórico
    if snap["estado"] != "criado":
        raise ErroFerramenta(f"não consegui criar o snapshot: {snap['detalhe']}. O dono pode criar no terminal: "
                             f"gros snapshot create {shlex.quote(a['descricao'])}")
    return {"numero": snap["numero"], "descricao": a["descricao"], "resumo": f"snapshot {snap['numero']}: {a['descricao']}"}


FONTES = {"agente": ["agente"], "apt": ["apt"], "etc": ["etc"], "snapper": ["snapper"], "todas": []}


@ferramenta("mudancas_listar", "Histórico de mudanças",
            "Histórico unificado do que mudou nesta máquina: ações do agente (por ferramenta, Bash ou edição), apt, /etc "
            "(etckeeper) e pares do snapper. O mesmo que 'gros changes list'; o id serve em 'gros changes show|undo'.",
            "leitura",
            {"fonte": texto("De onde.", enum=["todas", "agente", "apt", "etc", "snapper"], default="todas"),
             "desde": texto("Só a partir desta data (AAAA-MM-DD).", c.DATA, maximo=10),
             "limite": inteiro("Quantas mostrar.", 1, 200, 30)})
def mudancas_listar(a, ctx):
    args = ["gros", "changes", "list", "--json", "-n", "2000"]
    for origem in FONTES[a["fonte"]]:
        args += ["--origem", origem]
    r = ctx.rodar(args, timeout=60, limite=8_000_000)
    try:
        lidos = json.loads(r.out)
    except ValueError:
        raise ErroFerramenta(f"gros changes não respondeu: {r.resumo_erro()}")
    itens, avisos = [], []
    for i in lidos:
        if i.get("_aviso"):                               # fonte que não deu para ler (ex.: /etc sem root)
            avisos.append(i.get("resumo"))
            continue
        d = i.get("detalhe") or {}
        quando = dt.datetime.fromtimestamp(i["quando"]).astimezone().isoformat(timespec="seconds") if i.get("quando") else None
        item = {"id": i.get("id"), "quando": quando, "origem": i.get("origem"), "resumo": c.cortar(i.get("resumo") or "", 200)}
        if i.get("origem") == "apt":
            item["pacotes"] = {acao: [p[0].split(":")[0] for p in ps][:15] for acao, ps in (d.get("acoes") or {}).items()}
        elif i.get("id", "").startswith("ag-"):
            item.update({k: d.get(k) for k in ("motivo", "resultado", "snapshot_antes") if d.get(k) is not None})
        itens.append(item)
    if a.get("desde"):
        itens = [i for i in itens if (i["quando"] or "")[:10] >= a["desde"]]
    return {"mudancas": itens[: a["limite"]], "total": len(itens), **({"avisos": avisos} if avisos else {}),
            "desfazer": "pelo dono, no terminal: gros changes undo <id>"}
