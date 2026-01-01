"""Checagem do `gros doctor`: o Claude Code instalado é a versão que passou no teste de contrato? (ADR 0021)

O gros-repos segura o apt na versão aprovada; outra versão só entra pela mão do dono (urgência) ou, numa máquina nova,
quando a aprovada sumiu do repositório. Nos dois casos as travas não foram provadas nela, e o doctor avisa.
"""
import os
import re

PREFERENCIA = "etc/apt/preferences.d/gros-claude-code"


def registrar(sub, gros):
    preferencia = os.path.join(gros.ajuste("GROS_RAIZ", "/"), PREFERENCIA)

    def checagem_claude_code():
        try:
            with open(preferencia, encoding="utf-8") as f:
                aprovada = re.search(r"^Pin: version (\S+)$", f.read(), re.M).group(1)
        except (OSError, AttributeError):
            return
        instalada = gros.saida(["dpkg-query", "-W", "-f", "${db:Status-Status} ${Version}", "claude-code"]) or ""
        if not instalada.startswith("installed "):
            return
        instalada = instalada.split()[1]
        if instalada == aprovada:
            yield ("ok", "claude-code", f"{instalada}, a versão aprovada pelo GROS")
        else:
            yield ("aviso", "claude-code", f"instalada {instalada}, aprovada {aprovada}: as travas não foram provadas "
                                           f"nesta versão (voltar: sudo apt install --allow-downgrades claude-code={aprovada})")

    gros.__dict__.setdefault("CHECAGENS_EXTRAS", []).append(checagem_claude_code)
    return []
