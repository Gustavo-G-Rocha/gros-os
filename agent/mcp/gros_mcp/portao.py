"""Portão interno do gros-mcp — a segunda porta (spike B do plano 5.15: se o hook não cobrir MCP, esta cobre).

O hook `portao-de-risco` (PreToolUse, matcher mcp__gros__.*) decide antes. Aqui dentro, de novo e sem IA:
  1. parada de emergência (/etc/gros/agent.disabled) -> recusa tudo
  2. nível 0 (ou sem arquivo de nível)                -> recusa tudo
  3. a classe da ferramenta no registro precisa ser a MESMA da tabela MCP_GROS do classificador
  4. fora do Operador (perfil Dev) e em rotina com IA, só leitura (agent/perfil.py, ADR 0020)
  5. o classificador olha os argumentos (ex.: remover gros-agent, parar o journald): piso/negado -> recusa

O piso não tem "pergunta" por esta porta: o dono faz pelo terminal, onde o hook pergunta ou nega,
e pode liberar uma vez com `gros agent liberar`.
"""
from __future__ import annotations

import os
import sys

from . import config

_AQUI = os.path.dirname(os.path.realpath(__file__))
for _p in (os.path.normpath(os.path.join(_AQUI, "..", "..")), "/usr/lib/gros/agent"):
    if os.path.isfile(os.path.join(_p, "classificar.py")) and _p not in sys.path:
        sys.path.append(_p)

try:
    NASCEU_EM = os.getcwd()          # a pasta em que o Claude Code abriu a sessão: é ela que diz o perfil
except OSError:
    NASCEU_EM = ""


def etc() -> str:
    return config.var("GROS_ETC", "/etc/gros")


def nivel() -> int:
    try:
        with open(os.path.join(etc(), "agent.level"), encoding="utf-8") as f:
            n = int(f.read().strip())
        return n if 0 <= n <= 3 else 0
    except (OSError, ValueError):
        return 0


def emergencia() -> bool:
    return os.path.exists(os.path.join(etc(), "agent.disabled"))


def classificador():
    """(classificar, MCP_GROS, Ctx, PACOTES_TRAVA) ou levanta ImportError."""
    import classificar as c
    return c.classificar, c.MCP_GROS, c.Ctx, c.PACOTES_TRAVA


def classificar_ferramenta(nome: str, argumentos: dict) -> tuple[str, str]:
    """(classe, motivo) que o classificador dá a esta chamada."""
    classificar, _, Ctx, _ = classificador()
    return classificar("mcp__gros__" + nome, argumentos, Ctx(home=os.path.expanduser("~"), cwd=os.getcwd()))


def so_leitura() -> str:
    """Porque esta sessão só enxerga e só chama leitura ("" = Operador). Na dúvida, só leitura."""
    try:
        import perfil
        return perfil.so_leitura(NASCEU_EM)
    except Exception as e:  # noqa: BLE001
        return f"perfil da sessão indisponível ({type(e).__name__}): na dúvida, só leitura"


def visiveis(ferramentas: list) -> list:
    """O que o tools/list mostra: escrita que seria recusada nem aparece para o modelo."""
    return [f for f in ferramentas if f.classe == "leitura"] if so_leitura() else list(ferramentas)


def avaliar(nome: str, classe_registro: str, argumentos: dict) -> tuple[bool, str, str]:
    """(pode, classe, motivo). Na dúvida, não pode."""
    if emergencia():
        return False, "negado", "agente em parada de emergência (o dono volta com: gros agent start)"
    n = nivel()
    if n == 0:
        return False, "negado", "agente desligado (nível 0; o dono liga com: gros agent level 1)"
    try:
        tabela = classificador()[1]
    except Exception as e:  # noqa: BLE001 — sem classificador não há portão: nega
        return False, "piso", f"classificador do portão indisponível ({type(e).__name__}): na dúvida, nega"
    if tabela.get(nome) != classe_registro:
        return False, "piso", (f"classificação divergente entre o servidor ({classe_registro}) e o portão "
                               f"({tabela.get(nome)}): na dúvida, nega")
    if classe_registro != "leitura":
        porque = so_leitura()
        if porque:
            return False, "negado", porque
    classe, motivo = classificar_ferramenta(nome, argumentos)
    if classe in ("piso", "negado"):
        dica = "" if classe == "negado" else (" Se for isso mesmo, peça ao dono para fazer pelo terminal: a "
                                              "liberação única (gros agent liberar) não vale para o gros-mcp.")
        return False, classe, f"{'bloqueado sempre' if classe == 'negado' else 'piso fixo'}: {motivo}.{dica}"
    return True, classe, motivo


def pacotes_trava() -> set:
    try:
        return set(classificador()[3])
    except Exception:  # noqa: BLE001
        return {"gros-agent", "gros-core", "gros-mcp", "snapper", "etckeeper", "sudo", "sudo-rs", "claude-code",
                "btrfs-progs", "grub-btrfs", "auditd", "apparmor", "systemd"}
