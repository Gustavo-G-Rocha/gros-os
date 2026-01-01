"""Checagens do `gros doctor` sobre o Claude Code instalado.

A versão passou no teste de contrato? (ADR 0021) O gros-repos segura o apt na versão aprovada; outra versão só entra pela mão
do dono (urgência) ou, numa máquina nova, quando a aprovada sumiu do repositório. Nos dois casos as travas não foram provadas
nela, e o doctor avisa.

A liberação da cerca ainda vale para todo programa? (ADR 0020) Era assim até 23/12/2026; o postinst do gros-agent apaga o
arquivo daquela época, menos se o dono o editou.
"""
import os
import re

PREFERENCIA = "etc/apt/preferences.d/gros-claude-code"
LIBERACAO_ANTIGA = "etc/apparmor.d/local/bwrap-userns-restrict"


def registrar(sub, gros):
    raiz = gros.ajuste("GROS_RAIZ", "/")
    preferencia, antiga = os.path.join(raiz, PREFERENCIA), os.path.join(raiz, LIBERACAO_ANTIGA)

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

    def checagem_liberacao_antiga():
        try:
            with open(antiga, encoding="utf-8", errors="replace") as f:
                aberta = re.search(r"^[^#\n]*\bp?ix\s+/\*\*", f.read(), re.M)
        except OSError:
            return
        if aberta:
            yield ("aviso", "bwrap", f"/{LIBERACAO_ANTIGA} é de uma versão antiga do GROS e foi editado: com ele, qualquer programa "
                                     "seu tem a liberação que hoje é só do Claude. Para tirar: sudo rm /" + LIBERACAO_ANTIGA +
                                     " && sudo apparmor_parser -r -T -W /etc/apparmor.d/bwrap-userns-restrict")

    gros.__dict__.setdefault("CHECAGENS_EXTRAS", []).extend([checagem_claude_code, checagem_liberacao_antiga])
    return []
