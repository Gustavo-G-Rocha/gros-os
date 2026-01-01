"""Gasto da IA das rotinas (plano 5.14; ADR 0012): quanto cada `claude -p` do mensageiro custou, o teto do dia e o
modelo de cada rotina. Instalado em /usr/lib/gros/rotinas/gasto.py; o operar.py o soma ao `gros agent status`.

O custo é o total_cost_usd que o Claude Code devolve: estimativa a preço de API, não o que sai do plano. Por isso o
limite de verdade é o do plano: quando ele bate, quem manda é limite_do_plano(). As sessões abertas pelo dono não
passam por aqui. Somente biblioteca padrão.
"""
from __future__ import annotations

import json
import os
import re
import time

import ganchos

DIAS_GUARDADOS = 40
# valem quando a chave falta no /etc/gros/agent.conf (é conffile: quem mexeu nele fica com o antigo)
PADRAO = {
    "pro": {"teto_diario_usd": "0.25", "modelo_rotinas": "haiku", "modelo_forte": ""},
    "max": {"teto_diario_usd": "1.50", "modelo_rotinas": "haiku", "modelo_forte": "opus"},
}
ROTINAS_DO_FORTE = ("atualizacao-semanal", "diagnostico-de-falha")
# apelido (haiku, opus) ou nome de modelo; nada que o Claude Code possa ler como opção
RE_MODELO = re.compile(r"^[A-Za-z0-9][\w.\[\]-]*$")
# textos do limite do PLANO em https://code.claude.com/docs/en/errors ("You've hit your session limit · resets …").
# O 429 passageiro ("Server is temporarily limiting requests (not your usage limit)") não é limite do plano.
RE_LIMITE = re.compile(r"hit your .{0,40}limit|usage limit reached|reached your .{0,40}limit|monthly spend limit", re.I)


def _perfil() -> str:
    p = ganchos.conf_valor("plano", "perfil", "pro").lower()
    return p if p in PADRAO else "pro"


def _conf(chave: str) -> str:
    return ganchos.conf_valor(_perfil(), chave, PADRAO[_perfil()][chave])


def arquivo() -> str:
    base = ganchos.ajuste("GROS_ROTINAS_DIR", "") or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "gros", "rotinas")
    return os.path.join(base, "gasto.jsonl")


def teto() -> float:
    try:
        return max(0.0, float(_conf("teto_diario_usd").replace(",", ".")))
    except ValueError:
        return float(PADRAO[_perfil()]["teto_diario_usd"])


def modelo(rotina: str) -> str:
    """Apelido oficial para o --model ('' = o padrão do Claude Code)."""
    m = (_conf("modelo_forte") if rotina in ROTINAS_DO_FORTE else "") or _conf("modelo_rotinas")
    return m if RE_MODELO.match(m) else ""


def limite_do_plano(texto: str) -> bool:
    return bool(RE_LIMITE.search(texto or "")) and "not your usage limit" not in (texto or "")


def ler() -> list[dict]:
    corte, out = time.time() - DIAS_GUARDADOS * 86400, []
    try:
        with open(arquivo(), encoding="utf-8") as f:
            for linha in f:
                try:
                    g = json.loads(linha)
                    if isinstance(g, dict) and float(g["t"]) >= corte:
                        out.append(dict(g, usd=float(g.get("usd") or 0)))
                except (ValueError, KeyError, TypeError):
                    continue
    except OSError:
        pass
    return out


def anotar(rotina: str, saida: dict) -> dict:
    """Uma linha por chamada, deu certo ou não: a que falhou no meio também gastou."""
    usados = saida.get("modelUsage")
    return somar_chamada(rotina, {"usd": saida.get("total_cost_usd"), "turnos": saida.get("num_turns"),
                                  "modelo": ", ".join(sorted(usados)) if isinstance(usados, dict) and usados else None})


def somar_chamada(rotina: str, d: dict) -> dict:
    """d: {usd, turnos, modelo}. Também é por aqui que entra o gasto da atualização semanal, que o script do root registra."""
    custo, turnos = d.get("usd"), d.get("turnos")
    g = {"t": round(time.time()), "rotina": rotina,
         "usd": round(max(0.0, custo), 6) if isinstance(custo, (int, float)) else 0.0,
         "turnos": turnos if isinstance(turnos, int) else 0, "modelo": str(d.get("modelo") or modelo(rotina) or "padrão")[:120]}
    linhas = ler() + [g]
    os.makedirs(os.path.dirname(arquivo()), exist_ok=True)
    tmp = f"{arquivo()}.{os.getpid()}.novo"
    with open(tmp, "w", encoding="utf-8") as f:
        f.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in linhas)
    os.replace(tmp, arquivo())
    return g


def somar() -> dict:
    dia, agora, todos = time.localtime()[:3], time.time(), ler()
    hoje = [g for g in todos if time.localtime(g["t"])[:3] == dia]
    semana = [g for g in todos if agora - g["t"] < 7 * 86400]
    return {"hoje_usd": round(sum(g["usd"] for g in hoje), 4), "chamadas_hoje": len(hoje),
            "semana_usd": round(sum(g["usd"] for g in semana), 4), "chamadas_semana": len(semana),
            "teto_diario_usd": teto()}


def sobra_hoje() -> float:
    return max(0.0, teto() - somar()["hoje_usd"])


# ---------------------------------------------------------------- gros agent status (contrato dos vizinhos do operar.py)

def estado() -> dict:
    return {"gasto": somar()}


def linhas() -> list[str]:
    def usd(v):
        return f"US$ {v:.2f}".replace(".", ",")
    s = somar()
    texto = (f"gasto das rotinas com IA (estimativa): hoje {usd(s['hoje_usd'])} de {usd(s['teto_diario_usd'])} · "
             f"7 dias {usd(s['semana_usd'])} em {s['chamadas_semana']} chamada(s)")
    return [texto + (" · teto do dia atingido" if s["hoje_usd"] >= s["teto_diario_usd"] > 0 else "")]
