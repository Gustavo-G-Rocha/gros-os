"""Checagens do agente no `gros doctor` (plano 5.13; ADR 0012, §5): o login do Claude e a idade da última atualização.

Só lê o que o gros-agent já anotou; não chama o Claude nem abre a credencial dele:
  ~/.local/state/gros/rotinas/login.json                    {logado, fim, conferido}, do mensageiro, uma vez por dia
  /var/log/gros/agent/execucoes/atualizacao-semanal.json    {desde, em_dia, motivo…}, das rotinas (_comum.anotar_execucao)
"""
import json
import os
import time
from datetime import datetime

gros = None

LOGIN_AVISO_DIAS = 7
ATUALIZACAO_VELHA_DIAS = 14
LOGIN_COMANDO = "para entrar: claude auth login"


def _ler(caminho):
    try:
        with open(caminho, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _dias(quando):
    return (time.time() - quando) / 86400 if isinstance(quando, (int, float)) else None


def _login():
    if os.geteuid() == 0 or not gros.tem("claude"):          # o login é do usuário; o root não tem o que olhar
        return
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    d = _ler(os.path.join(base, "gros", "rotinas", "login.json"))
    if "logado" not in d:
        yield ("info", "login do Claude", "ainda não conferido (o mensageiro confere uma vez por dia)")
        return
    if d["logado"] is not True:
        yield ("aviso", "login do Claude", f"sem login: as rotinas rodam sem a IA; {LOGIN_COMANDO}")
        return
    ha = _dias(d.get("conferido"))
    sufixo = f" (conferido há {ha:.0f} dias)" if ha is not None and ha >= 3 else ""
    try:
        fim = datetime.fromisoformat(d.get("fim") or "").astimezone()
    except ValueError:
        yield ("ok", "login do Claude", "em dia" + sufixo)
        return
    faltam = (fim - datetime.now().astimezone()).total_seconds() / 86400
    if faltam <= 0:
        yield ("aviso", "login do Claude", f"venceu em {fim:%d/%m/%Y}; {LOGIN_COMANDO}")
    elif faltam <= LOGIN_AVISO_DIAS:
        yield ("aviso", "login do Claude", f"vale só até {fim:%d/%m/%Y}; {LOGIN_COMANDO}" + sufixo)
    else:
        yield ("ok", "login do Claude", f"vale até {fim:%d/%m/%Y}" + sufixo)


def _atualizacao():
    if not os.path.exists(gros.ajuste("GROS_ROTINA_ATUALIZACAO", "/usr/lib/gros/rotinas/atualizacao-semanal")):
        return
    unidade = "/etc/systemd/system/gros-agent-atualizacao-semanal.timer"
    if os.path.islink(unidade) and os.path.realpath(unidade) == "/dev/null":
        yield ("info", "atualização", "a rotina semanal está desligada por você; para atualizar: sudo apt upgrade")
        return
    d = _ler(os.path.join(gros.ajuste("GROS_EXECUCOES", "/var/log/gros/agent/execucoes"), "atualizacao-semanal.json"))
    ha, nunca = _dias(d.get("em_dia")), "em_dia" not in d
    if nunca:
        ha = _dias(d.get("desde"))
    if ha is None:
        yield ("info", "atualização", "a rotina semanal ainda não rodou")
    elif ha > ATUALIZACAO_VELHA_DIAS:
        motivo = f"; última tentativa: {d['motivo']}" if d.get("motivo") else ""
        yield ("aviso", "atualização", (f"nenhuma em {ha:.0f} dias" if nunca else f"a última foi há {ha:.0f} dias") + motivo
               + "; para rodar agora: gros agent run atualizacao-semanal")
    else:
        yield ("info", "atualização", "a rotina semanal ainda não rodou") if nunca else \
            ("ok", "atualização", f"em dia há {ha:.0f} dia(s)")


def checagens_agente():
    yield from _login()
    yield from _atualizacao()


def registrar(sub, modulo):
    """Sem comando: só põe as checagens no `gros doctor` (como o hw.py)."""
    global gros
    gros = modulo
    extras = gros.__dict__.setdefault("CHECAGENS_EXTRAS", [])
    if checagens_agente not in extras:
        extras.append(checagens_agente)
    return []
