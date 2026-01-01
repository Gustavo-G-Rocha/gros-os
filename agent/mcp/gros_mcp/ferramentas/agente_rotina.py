"""As rotinas agendadas do GROS: ver, pausar, retomar e mudar a hora (plano 5.5, `agente_rotina`; ADR 0050).

O mapa é o ROTINAS do operar.py. Desligar uma rotina é decisão de uma pessoa (ADR 0015): por isso pausar pede o clique do dono em
qualquer nível. Os timers tentam de hora em hora e quem decide se roda é o _comum.condicoes(); a hora escolhida só tira as tentativas da
janela que vêm antes dela. As de fora da janela ficam: são elas que recuperam a noite em que o PC estava desligado.
"""
from __future__ import annotations

import os
import re

from .. import config, portao  # noqa: F401 — o portao põe a pasta do agente no sys.path
from ..registro import ErroFerramenta, ferramenta, texto
from . import _admin as adm
from . import _comum as c
from .agente import _timers
from .servicos_usuario import pasta_das_unidades

ROTINAS = ["atualizacao-semanal", "higiene-ros", "revisao-da-distro", "saude-diaria", "tendencia-bench"]      # as de operar.ROTINAS; o teste compara
DROPIN = "50-gros-horario.conf"


def _onde(rotina: str) -> tuple[str, str, list[str]]:
    """(escopo, unidade do timer, systemctl do escopo)"""
    import operar
    escopo, unidade = operar.ROTINAS[rotina]
    return escopo, unidade + ".timer", ["systemctl"] + (["--user"] if escopo == "usuario" else [])


def _dropin(escopo: str, timer: str) -> str:
    base = pasta_das_unidades() if escopo == "usuario" else config.var("GROS_SYSTEMD_ETC", "/etc/systemd/system")
    return os.path.join(base, timer + ".d", DROPIN)


def _ver(ctx, rotina: str) -> dict:
    escopo, timer, sc = _onde(rotina)
    p = c.chave_valor(ctx.rodar([*sc, "show", "-p", "LoadState,ActiveState", "--", timer], timeout=15).out)
    hora = re.search(r"^# hora: (\S+)", c.ler(_dropin(escopo, timer)) or "", re.M)
    return {"rotina": rotina, "escopo": escopo, "unidade": timer, "instalada": p.get("LoadState", "not-found") != "not-found",
            "pausada": p.get("LoadState") == "masked", "ligada": p.get("ActiveState") == "active", "hora": hora.group(1) if hora else "padrao"}


def _janela() -> tuple[int, int, str]:
    r = c.rotinas()
    dita = r.do_perfil("janela_rotinas", "02:00-05:00")
    try:
        ini, fim = (r._minutos(x) for x in dita.split("-", 1))
    except ValueError:
        ini, fim, dita = 120, 300, "02:00-05:00"
    return ini, fim, dita


def montar_dropin(hora: str, ini: int, fim: int, unidade: str) -> str:
    """O timer com a primeira tentativa da janela em `hora`. `unidade` é o texto do timer do pacote: um OnCalendar= vazio apaga também
    o OnBootSec/OnStartupSec dele, que por isso vão de volta."""
    h, m = (int(x) for x in hora.split(":"))
    alvo = (h * 60 + m - ini) % 1440                                         # minutos depois do começo da janela
    horas = [x for x in range(24) if not (x * 60 + m - ini) % 1440 < alvo]
    resto = re.findall(r"^(?:OnBootSec|OnStartupSec)=.+$", unidade, re.M)
    return "\n".join(["# Criado pelo gros-mcp (agente_rotina)", f"# hora: {hora}", "[Timer]", "OnCalendar=",
                      f"OnCalendar=*-*-* {','.join(f'{x:02d}' for x in horas)}:{m:02d}", *resto, "RandomizedDelaySec=0", ""])


def _pausar(ctx, r: dict, escopo: str, timer: str, sc: list[str]) -> None:
    # stop ANTES do mask: mascarar um timer ativo o deixa em "failed" (ver tools/boas-vindas/aplicar-rotinas)
    comandos = [[*sc, "stop", timer], [*sc, "mask", timer]]
    _exigir_root(ctx, escopo, comandos)               # antes do clique: não se pede um sim para algo que não vai acontecer
    if not ctx.confirmar(f"Pausar a rotina {r['rotina']}?", f"Ela deixa de rodar até alguém retomar.\nMotivo: {ctx.argumentos.get('motivo') or 'não disse'}\n"
                         f"Para voltar: peça ao Claude, ou {'sudo ' if escopo == 'sistema' else ''}{' '.join(sc)} unmask {timer}, e o mesmo com start",
                         "pausar " + r["rotina"]):
        raise ErroFerramenta(f"não pausei: {ctx.resposta}")
    _rodar(ctx, escopo, *comandos)


def _exigir_root(ctx, escopo: str, comandos: list[list[str]]) -> None:
    if escopo == "sistema":
        ctx.exigir_root(c.para_o_dono(comandos))


def _rodar(ctx, escopo: str, *comandos: list[str]) -> None:
    _exigir_root(ctx, escopo, comandos)
    for cmd in comandos:
        r = ctx.mudar(cmd, root=escopo == "sistema", snapshot=escopo == "sistema", timeout=60)
        if not r.ok:
            raise ErroFerramenta(f"{' '.join(cmd)} falhou: {r.resumo_erro()}")


def _mudar_hora(ctx, a: dict, r: dict, escopo: str, timer: str, sc: list[str]) -> None:
    if "hora" not in a:
        raise ErroFerramenta("diga a hora (HH:MM) ou 'padrao'")
    arq = _dropin(escopo, timer)
    comandos = [[*sc, "daemon-reload"], *([[*sc, "restart", timer]] if not r["pausada"] else [])]
    if a["hora"] == "padrao":
        if r["hora"] == "padrao":
            return
        if escopo == "sistema":
            comandos.insert(0, ["rm", "-f", "--", arq])
        else:
            ctx.antes_de_mudar("apaga " + arq, snapshot=False)
            os.unlink(arq)
    else:
        ini, fim, dita = _janela()
        h, m = (int(x) for x in a["hora"].split(":"))
        if (h * 60 + m - ini) % 1440 >= (fim - ini) % 1440:
            raise ErroFerramenta(f"{a['hora']} está fora da janela das rotinas ({dita}), e fora dela a rotina não rodaria. Quem muda a janela é o "
                                 "dono, em /etc/gros/agent.conf")
        # o arquivo do pacote, e não o FragmentPath: com a rotina pausada, este aponta para o /dev/null
        do_pacote = os.path.join(config.var("GROS_SYSTEMD_USR", "/usr/lib/systemd"), "user" if escopo == "usuario" else "system", timer)
        t = montar_dropin(a["hora"], ini, fim, c.ler(do_pacote) or "")
        if escopo == "sistema":
            adm.gravar_como_root(ctx, arq, t, f"sudo systemctl edit {timer}")
        else:
            ctx.antes_de_mudar("grava " + arq, snapshot=False)
            adm.gravar(arq, t)
    _rodar(ctx, escopo, *comandos)


@ferramenta("agente_rotina", "Rotinas agendadas",
            "As rotinas do GROS (saúde diária, atualização semanal, higiene do ROS, tendência do bench, revisão da distro): listar, pausar (com o "
            "clique do dono), retomar e escolher a hora dentro da janela da madrugada. Não cria rotina: comando agendado do dono é com "
            "servico_criar.", "sensivel",
            {"acao": texto("O que fazer.", enum=["listar", "pausar", "retomar", "horario"]),
             "rotina": texto("Qual (menos em listar).", enum=ROTINAS),
             "hora": texto("Com horario: HH:MM, ou 'padrao' para voltar ao de fábrica.", r"^(padrao|([01]\d|2[0-3]):[0-5]\d)$", maximo=6)},
            ["acao"], timeout=90)
def agente_rotina(a, ctx):
    if a["acao"] == "listar":
        proximas = {t["unidade"]: t["proxima"] for e in ("sistema", "usuario") for t in _timers(ctx, e)}
        return {"rotinas": [{**r, "proxima_tentativa": proximas.get(r["unidade"])} for r in (_ver(ctx, x) for x in ROTINAS)], "janela": _janela()[2]}
    if "rotina" not in a:
        raise ErroFerramenta("diga qual rotina")
    r = _ver(ctx, a["rotina"])
    if not r["instalada"]:
        raise ErroFerramenta(f"a rotina {a['rotina']} não está instalada")
    escopo, timer, sc = _onde(a["rotina"])
    if a["acao"] == "pausar" and r["pausada"] or a["acao"] == "retomar" and not r["pausada"] and r["ligada"]:
        return {**r, "mudou": False, "resumo": f"{a['rotina']} já estava assim"}
    if escopo == "usuario":                       # as do sistema têm o snapshot
        ctx.guardar_anterior({k: r[k] for k in ("rotina", "pausada", "hora")})
    if a["acao"] == "pausar":
        _pausar(ctx, r, escopo, timer, sc)
    elif a["acao"] == "retomar":
        _rodar(ctx, escopo, [*sc, "unmask", timer], [*sc, "start", timer])
    else:
        _mudar_hora(ctx, a, r, escopo, timer, sc)
    como = {"pausar": "pausou", "retomar": "retomou", "horario": f"mudou para {a.get('hora')} a hora de"}[a["acao"]]
    return {**_ver(ctx, a["rotina"]), "resumo": f"{como} {a['rotina']}"}
