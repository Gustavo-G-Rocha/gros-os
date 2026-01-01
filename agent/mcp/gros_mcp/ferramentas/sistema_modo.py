"""Modo da máquina e energia (plano 5.5, 7.4; ADR 0033). Nenhuma das duas mexe na raiz: guardam o valor de antes."""
from __future__ import annotations

import re

from ..registro import ErroFerramenta, ferramenta, texto
from . import _comum as c
from .pacotes_atualizar import rodando
from .sistema import _modo

PERFIS = {"economia": "power-saver", "equilibrado": "balanced", "desempenho": "performance"}
NOMES = {v: k for k, v in PERFIS.items()}
VERBO = {"suspender": "suspend", "reiniciar": "reboot", "desligar": "poweroff"}


@ferramenta("sistema_modo", "Trocar o modo da máquina",
            "Modo ROS (para as rotinas, a indexação e os efeitos, energia no máximo), dev ou normal, pelo 'gros mode'. Diz o que "
            "mudou, o que foi pulado e por quê. 'normal' desfaz o anterior.", "sistema",
            {"modo": texto("Para qual modo.", enum=["ros", "dev", "normal"])}, ["modo"], timeout=180, so_usuario=True, idempotente=True)
def sistema_modo(a, ctx):
    antes = _modo(ctx)
    ctx.guardar_anterior({"modo": antes or "?"})
    r = ctx.mudar(["gros", "mode", a["modo"]], timeout=180)
    if r.ausente:
        raise ErroFerramenta("o comando gros não está instalado")
    listas: dict[str, list[str]] = {"ok": [], "--": [], "AVISO": []}
    for linha in c.sem_credencial(r.out + "\n" + r.err).splitlines():
        m = re.match(r"^  (ok|--|AVISO)\s+(.*)$", linha)
        if m:
            listas[m.group(1)].append(m.group(2))
    dados = {"de": antes, "para": _modo(ctx), "mudou": listas["ok"], "pulado": listas["--"], "avisos": listas["AVISO"]}
    if not r.ok:
        raise ErroFerramenta(f"o modo não trocou por inteiro: {c.sem_credencial(r.resumo_erro(3))}", dados)
    return {**dados, "resumo": f"modo {a['modo']} (era {antes or '?'})"}


@ferramenta("sistema_energia", "Energia e desligamento",
            "Troca o perfil de energia, ou suspende, reinicia ou desliga o PC. Suspender, reiniciar e desligar sempre abrem uma "
            "janela para o dono confirmar, em qualquer nível: sem o clique dele, nada acontece.", "sensivel",
            {"acao": texto("O que fazer.", enum=["perfil", *VERBO]),
             "perfil": texto("Com acao=perfil: qual.", enum=list(PERFIS))}, ["acao"], timeout=180, destrutiva=True)
def sistema_energia(a, ctx):
    if a["acao"] == "perfil":
        return _perfil(a.get("perfil"), ctx)
    if a.get("perfil"):
        raise ErroFerramenta("'perfil' só vale com acao=perfil")
    acao = a["acao"]
    if rodando(ctx):
        raise ErroFerramenta(f"não dá para {acao} agora: o sistema está sendo atualizado (pacote_atualizar acao=estado)")
    texto_ = {"suspender": "O PC dorme e volta como estava quando você mexer nele.",
              "reiniciar": "O PC reinicia agora. Salve o que estiver aberto: programas e simulações são fechados.",
              "desligar": "O PC desliga agora. Salve o que estiver aberto: programas e simulações são fechados."}[acao]
    if a.get("motivo"):
        texto_ += "\n\nMotivo do Claude: " + a["motivo"]
    if not ctx.confirmar(f"{acao.capitalize()} o PC?", texto_, "energia-" + acao):
        raise ErroFerramenta(f"não vou {acao}: {ctx.resposta}")
    ctx.guardar_anterior({"pc": "ligado"})
    r = ctx.mudar(["systemctl", VERBO[acao]], snapshot=False, timeout=60)
    if not r.ok:
        raise ErroFerramenta(f"o sistema não aceitou {acao}: {r.resumo_erro()}")
    return {"feito": acao, "resumo": f"{acao} o PC, confirmado pelo dono na tela"}


def _perfil(perfil: str | None, ctx) -> dict:
    if not perfil:
        raise ErroFerramenta("falta dizer o perfil: " + ", ".join(PERFIS))
    atual = ctx.rodar(["powerprofilesctl", "get"], timeout=15)
    if atual.ausente or not atual.ok:
        raise ErroFerramenta("esta máquina não tem perfis de energia (power-profiles-daemon)" if atual.ausente
                             else f"não consegui ler o perfil de energia: {atual.resumo_erro()}")
    era, alvo = atual.out.strip(), PERFIS[perfil]
    ha = re.findall(r"^[* ] ([a-z-]+):\s*$", ctx.rodar(["powerprofilesctl", "list"], timeout=15).out, re.M)
    if alvo not in ha:
        raise ErroFerramenta(f"este PC não oferece o perfil {perfil}; tem: " + ", ".join(NOMES.get(p, p) for p in ha))
    if era == alvo:
        return {"perfil": perfil, "nota": "já estava nesse perfil"}
    ctx.guardar_anterior({"perfil_de_energia": era})
    r = ctx.mudar(["powerprofilesctl", "set", alvo], snapshot=False, timeout=15)
    if not r.ok:
        raise ErroFerramenta(f"não consegui trocar o perfil: {r.resumo_erro()}")
    return {"perfil": perfil, "era": NOMES.get(era, era), "resumo": f"energia: {NOMES.get(era, era)} → {perfil}"}
