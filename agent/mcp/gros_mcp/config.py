"""Caminhos do gros-mcp e as variáveis de teste.

Instalado (/usr/lib/gros/mcp): caminhos FIXOS — as variáveis GROS_* e o PATH do ambiente são ignorados.
Motivo (ADR 0011): o agente pode abrir outra sessão do Claude com o ambiente que quiser; se o servidor
obedecesse GROS_ETC, GROS_SNAPSHOT_CMD ou um PATH com /tmp na frente, uma ferramenta "de leitura" ou o
`sudo apt-get` de pacote_instalar poderiam rodar outro programa. No repositório (testes), as variáveis valem.
As GROS_* também saem do ambiente do processo (menos as de GROS_QUE_FICAM): o registro.py do gros-agent e os
programas que o servidor abre (`gros changes`, `gros snapshot`…) as leriam por conta própria.
"""
from __future__ import annotations

import os

AQUI = os.path.dirname(os.path.realpath(__file__))
INSTALADO = AQUI.startswith("/usr/lib/")
PATH_PADRAO = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
PREFIXOS_CONFIAVEIS = ("/usr/", "/bin", "/sbin", "/opt/ros/")
# só informam, não trocam caminho: a rotina que abriu a sessão e a sessão pelo celular ("0" tira a janela do PC, ADR 0029)
GROS_QUE_FICAM = ("GROS_ROTINA", "GROS_APROVACAO_NA_TELA")


def limpar_ambiente(env) -> list[str]:
    """Tira de `env` toda GROS_* que não seja informativa. Devolve o que saiu."""
    fora = [k for k in env if k.startswith("GROS_") and k not in GROS_QUE_FICAM]
    for k in fora:
        del env[k]
    return fora


if INSTALADO:                           # antes de qualquer outro módulo ler o ambiente
    limpar_ambiente(os.environ)


def var(nome: str, padrao: str | None = None) -> str | None:
    """Variável de teste: só vale fora da instalação."""
    if INSTALADO:
        return padrao
    return os.environ.get(nome, padrao)


def tem_var(nome: str) -> bool:
    return not INSTALADO and bool(os.environ.get(nome))


def path_confiavel(path: str | None = None) -> str:
    """PATH para achar e rodar programas. Instalado: só pastas do sistema (donas do root)."""
    if INSTALADO:
        if path is None:
            return PATH_PADRAO
        partes = [p for p in path.split(os.pathsep) if p.startswith(PREFIXOS_CONFIAVEIS)]
        return os.pathsep.join(partes) or PATH_PADRAO
    bruto = path if path is not None else os.environ.get("PATH", PATH_PADRAO)
    partes = [p for p in bruto.split(os.pathsep) if p and os.path.isabs(p)]
    return os.pathsep.join(partes) or PATH_PADRAO
