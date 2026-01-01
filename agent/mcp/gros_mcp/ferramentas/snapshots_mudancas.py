"""Uma mudança por dentro (plano 5.5, 5.11). Quem sabe ler as quatro fontes é o `gros changes show --json`."""
from __future__ import annotations

import json

from ..registro import ErroFerramenta, ferramenta, texto
from . import _comum as c

MAX_ARQUIVOS = 100


@ferramenta("mudancas_mostrar", "Detalhes de uma mudança",
            "O que foi, quando, quem fez, por quê, que arquivos ou pacotes mexeu, e se dá para desfazer e como. O id vem de "
            "mudancas_listar ou agente_registro.", "leitura",
            {"id": texto("Id da mudança (ag-…, apt-…, etc-…, snap-…).", r"^(ag|apt|etc|snap)-[A-Za-z0-9-]+$", maximo=80)}, ["id"])
def mudancas_mostrar(a, ctx):
    r = ctx.rodar(["gros", "changes", "show", a["id"], "--json"], timeout=60, limite=8_000_000)
    try:
        d = json.loads(r.out)
    except ValueError:
        raise ErroFerramenta(f"gros changes não respondeu: {c.sem_credencial(r.resumo_erro())}")
    arquivos = d.get("arquivos") or []
    d["total_de_arquivos"] = len(arquivos)
    d["arquivos"] = arquivos[:MAX_ARQUIVOS]
    volta = d.get("desfazer") or {}
    faixa = volta.pop("faixa", None)
    if volta.get("pode") and faixa and not volta.get("toca_trava"):
        antes, _, depois = faixa.partition("..")
        volta["ferramenta"] = {"nome": "snapshot_desfazer", "argumentos": {"antes": int(antes), "depois": int(depois), "simular": True}}
    return d
