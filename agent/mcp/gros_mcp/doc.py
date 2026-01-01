"""Gera docs/gros-mcp.md a partir do registro (regra 6: a tabela nunca é escrita à mão)."""
from __future__ import annotations

from .registro import REGISTRO

SIGNIFICADO = {
    "leitura": "não muda nada — o portão permite sempre",
    "outro": "trabalho comum — segue o modo de permissão",
    "sistema": "muda o sistema — snapshot antes + registro",
    "sensivel": "níveis 1-2 perguntam; nível 3: snapshot + registro",
    "piso": "nunca é feito por aqui: a ferramenta prepara e deixa pendência com o comando para o dono",
}
AREAS = [("sistema", "Sistema"), ("pacotes", "Pacotes"), ("servicos", "Serviços"), ("snapshots", "Snapshots e mudanças"),
         ("tema", "Tema"), ("desktop", "Desktop"), ("hardware", "Hardware"), ("ros", "ROS"), ("rede", "Rede"),
         ("dev", "Desenvolvimento"), ("distro", "A própria distro"), ("agente", "Agente")]


def _param(nome: str, p: dict, obrig: bool) -> str:
    tipo = p.get("type", "?")
    if "enum" in p:
        tipo = " / ".join(map(str, p["enum"]))          # "|" quebraria a tabela do Markdown
    elif tipo == "array":
        it = p.get("items", {})
        tipo = "lista de " + (" / ".join(it["enum"]) if "enum" in it else it.get("type", "?"))
    elif tipo == "string":
        tipo = "texto de várias linhas" if "contentMediaType" in p else "texto"
    elif tipo == "integer":
        tipo = f"inteiro {p.get('minimum')}–{p.get('maximum')}"
    extra = f" = {p['default']}" if "default" in p and p["default"] not in (None, False, "") else ""
    return f"`{nome}`{'*' if obrig else ''} ({tipo}{extra})"


def markdown() -> str:
    from .servidor import LEGADAS, MODERNAS, carregar
    carregar()
    try:
        from classificar import MCP_GROS
    except ImportError:
        MCP_GROS = {}
    linhas = [
        "# gros-mcp — ferramentas do Claude no GROS",
        "",
        "> **Gerado** por `agent/mcp/gros-mcp --doc` (alvo `make mcp-doc`). Não edite à mão: um teste compara este",
        "> arquivo com o registro do servidor. Plano mestre 5.5; decisão em `docs/adr/0011-gros-mcp.md`.",
        "",
        f"Servidor MCP local por stdio, só biblioteca padrão do Python. Protocolo: {', '.join(MODERNAS)} (moderno, sem",
        f"handshake) e {', '.join(LEGADAS)} (legado, com `initialize`). No Claude Code as ferramentas aparecem como",
        "`mcp__gros__<nome>`; o portão de risco (hook `PreToolUse`) e o portão interno do servidor usam a **mesma** classe.",
        "",
        "| Classe de risco | O que significa |",
        "|---|---|",
    ]
    linhas += [f"| `{k}` | {v} |" for k, v in SIGNIFICADO.items() if k != "outro" or any(f.classe == k for f in REGISTRO.values())]
    linhas += ["", "Toda ferramenta: entrada validada pelo esquema (campo desconhecido, texto com caractere de controle ou",
               "fora do formato = recusa), sem shell, com tempo-limite, e uma linha no journal (`journalctl -t gros-agent`).",
               "Toda escrita deixa uma linha no registro do agente (o mesmo do `gros changes`, gravado pelo root; o id `ag-…`",
               "volta na resposta) e aceita `motivo`. Snapshot antes, quando há snapper, só nas classes `sistema` e `sensivel`;",
               "a que só mexe na conta do usuário guarda o valor anterior no lugar dele. Se o sudo do agente pedir senha,",
               "nada é feito e a resposta traz o comando para o dono rodar. `*` = obrigatório. Para criar uma:",
               "`agent/mcp/LEIA-ME.md`.", ""]
    for area, titulo in AREAS:
        fs = sorted((f for f in REGISTRO.values() if f.area == area), key=lambda f: f.nome)
        if not fs:
            continue
        linhas += [f"## {titulo}", "", "| Ferramenta | Tipo | Faz | Risco | Parâmetros |", "|---|---|---|---|---|"]
        for f in fs:
            req = set(f.esquema.get("required", []))
            params = ", ".join(_param(n, p, n in req) for n, p in f.esquema.get("properties", {}).items() if n != "motivo")
            linhas.append(f"| `{f.nome}` | {f.tipo} | {f.descricao.replace('|', '/')} | `{f.classe}` | {params or '—'} |")
        linhas.append("")
    faltam = sorted(set(MCP_GROS) - set(REGISTRO))
    if faltam:
        linhas += ["## Ainda não implementadas",
                   "",
                   "Estão no plano e já têm classe no portão (`agent/classificar.py`), mas o servidor ainda não as oferece:",
                   "", ", ".join(f"`{n}` ({MCP_GROS[n]})" for n in faltam), ""]
    linhas += ["## Como usar e conferir", "",
               "| Quero… | Comando |", "|---|---|",
               "| registrar no Claude Code deste usuário (o login do Plasma faz uma vez) | `/usr/lib/gros/mcp/registrar` |",
               "| ver se está registrado | `/usr/lib/gros/mcp/registrar --status` ou `claude mcp list` |",
               "| tirar o registro | `/usr/lib/gros/mcp/registrar --remover` |",
               "| listar as ferramentas | `/usr/lib/gros/mcp/gros-mcp --listar` |",
               "| chamar uma ferramenta à mão (no repositório) | `python3 tests/mcp_cliente.py sistema_estado '{}'` |",
               "| ver o que o agente fez | `journalctl -t gros-agent` · `gros changes` |", ""]
    return "\n".join(linhas)
