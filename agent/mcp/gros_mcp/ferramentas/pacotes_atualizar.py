"""Atualizar o sistema (plano 5.5, 5.10; ADR 0033).

Quem atualiza é a rotina atualizacao-semanal (snapshot, apt, testes antes e depois, volta sozinha se quebrar). Aqui ela só
é chamada na hora, numa unidade do systemd como root: não morre com a sessão do Claude nem com a do dono.
O nome da unidade não começa com "gros-agent-": o `parar` da emergência derruba essas, e o dpkg não pode parar no meio. A
rotina confere a parada de emergência entre as etapas.
"""
from __future__ import annotations

import datetime as dt
import functools
import glob
import json
import os
import re
import sys
import time
import types

from .. import auditoria, config
from ..registro import ErroFerramenta, ferramenta, texto
from . import _comum as c
from .pacotes import ENV_APT, INDICE_VAZIO, indice_vazio

ROTINA = "atualizacao-semanal"
UNIDADE = "gros-atualizacao-agora.service"
SEMANAL = "gros-agent-atualizacao-semanal.service"
PARA_O_DONO = "gros agent run " + ROTINA
RE_KERNEL = re.compile(r"^linux-(image|modules|headers|generic|lowlatency|firmware|tools)")
RE_PLASMA = re.compile(r"^(plasma|kwin|kf6-|libkf6|libkwin|libplasma|powerdevil|kscreen|libkscreen|layer-shell-qt|sddm|breeze|systemsettings)")
MOSTRAR = 60


@functools.cache
def rotina():
    """O código da rotina, para as duas partes usarem a mesma conta de espaço, de pacote retido e de snapshot."""
    caminho = os.path.join("/usr/lib/gros/rotinas" if config.INSTALADO else os.path.join(config.AQUI, "..", "..", "rotinas"), ROTINA)
    m = types.ModuleType("gros_atualizacao_semanal")
    m.__file__ = caminho
    antes = list(sys.path)
    with open(caminho, encoding="utf-8") as f:
        exec(compile(f.read(), caminho, "exec"), m.__dict__)
    sys.path[:] = antes
    return m


def rodando(ctx) -> dict | None:
    """{unidade, desde} se o sistema está sendo atualizado agora, por aqui ou pelo timer."""
    for unidade in (UNIDADE, SEMANAL):
        r = ctx.rodar(["systemctl", "show", "--no-pager", "-p", "ActiveState,ExecMainStartTimestamp", "--", unidade], timeout=15)
        p = c.chave_valor(r.out)
        if p.get("ActiveState") in ("active", "activating", "deactivating", "reloading"):
            return {"unidade": unidade, "desde": p.get("ExecMainStartTimestamp") or None}
    return None


def separar(nomes: list[str]) -> dict:
    """Kernel, ROS, Plasma e Claude Code à parte: são os que pedem conversa com o dono."""
    d: dict = {"total": len(nomes), "kernel": [], "ros": [], "plasma": [], "claude_code": [], "outros": []}
    for n in sorted(set(nomes)):
        base = n.split(":")[0]
        grupo = ("kernel" if RE_KERNEL.match(base) else "ros" if base.startswith(("ros-", "python3-ros", "python3-colcon"))
                 else "claude_code" if base == "claude-code" else "plasma" if RE_PLASMA.match(base) else "outros")
        d[grupo].append(n)
    for grupo in ("ros", "plasma", "outros"):
        if len(d[grupo]) > MOSTRAR:
            d[grupo] = d[grupo][:MOSTRAR] + [f"… e mais {len(d[grupo]) - MOSTRAR}"]
    return d


def impedimento() -> str | None:
    """O que não deixa começar agora. As três primeiras são as da própria rotina (_comum.condicoes)."""
    m = rotina()
    pode, motivo = c.rotinas().condicoes(ROTINA, agora=True)
    if not pode:
        return motivo + (" (gros mode normal desliga)" if "Modo ROS" in motivo else "; ligue na tomada" if "bateria" in motivo else "")
    livre = m.livre_gb()
    if livre < m.LIVRE_MIN_GB:
        return f"só há {livre:.1f} GB livres e são precisos {m.LIVRE_MIN_GB}; para liberar, o dono roda: sudo apt clean"
    if not m.tem_snapper() and c.rotinas().conf_rotinas("atualizar_sem_snapshot", "nao").lower() not in ("sim", "yes", "1"):
        return "esta máquina não tem snapshot (a raiz não é btrfs), então não há como voltar atrás; o dono atualiza com: sudo apt upgrade"
    return None


def _pasta() -> str:
    return os.path.join(config.var("GROS_ROTINAS_DIR", "/var/lib/gros/rotinas"), ROTINA)


def ultima() -> dict | None:
    """A última execução que deixou relatório, com o que interessa dele."""
    relatorios = sorted(glob.glob(os.path.join(_pasta(), "[0-9]" * 8 + "-" + "[0-9]" * 6 + ".txt")))
    if not relatorios:
        return None
    arq = relatorios[-1]
    try:
        with open(arq[:-4] + ".json", encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    m = re.search(r"^RESULTADO: (.*)$", c.ler(arq) or "", re.M)
    nivel = next((r.get("nivel") for r in auditoria.registros() if r.get("tipo") == "rotina" and r.get("rotina") == ROTINA
                  and os.path.basename(str(r.get("relatorio"))) == os.path.basename(arq)), None)
    instalou = d.get("upgrade_codigo") is not None
    return {"quando": dt.datetime.fromtimestamp(os.path.getmtime(arq)).astimezone().isoformat(timespec="seconds"),
            "nivel": nivel, "resultado": c.sem_credencial(m.group(1)) if m else None, "instalou": instalou,
            "pacotes": separar([str(p) for p in d.get("pacotes") or []]), "retidos": d.get("retidos") or [],
            "testes": {"antes": d.get("fumaca_antes") or {}, "depois": d.get("fumaca_depois") or {},
                       "pararam_de_passar": d.get("regressoes") or []},
            "voltou_atras": d.get("rollback_codigo") == 0, "volta_falhou": d.get("rollback_codigo") not in (None, 0),
            "snapshots": {"antes": d.get("pre"), "depois": d.get("pos")}, "relatorio": arq}


def reiniciar(u: dict | None) -> dict:
    """Precisa reiniciar? Só diz: quem reinicia é o dono (ou sistema_energia, com o clique dele)."""
    pasta = config.var("GROS_REINICIO_DIR", "/run")
    if os.path.exists(os.path.join(pasta, "reboot-required")):
        por = sorted(set((c.ler(os.path.join(pasta, "reboot-required.pkgs")) or "").split()))
        return {"precisa": True, "por": por[:15] or ["o sistema pediu"]}
    if u and u["instalou"]:
        ligado_em = time.time() - float((c.ler("/proc/uptime") or "0").split()[0])
        if dt.datetime.fromisoformat(u["quando"]).timestamp() > ligado_em:
            if u["voltou_atras"]:
                return {"precisa": True, "por": ["a atualização foi desfeita e a versão nova pode estar carregada"]}
            if u["pacotes"]["kernel"]:
                return {"precisa": True, "por": u["pacotes"]["kernel"]}
    return {"precisa": False, "por": []}


def _estado(ctx) -> dict:
    agora, u = rodando(ctx), ultima()
    pulou = c.rotinas().ler_json(os.path.join(config.var("GROS_EXECUCOES", "/var/log/gros/agent/execucoes"), ROTINA + ".json"))
    return {"rodando": bool(agora), **(agora or {}), **({"em_andamento": True} if agora else {}), "ultima": u,
            "motivo_de_nao_ter_rodado": pulou.get("motivo") or None, "reiniciar": reiniciar(u),
            "proximo": ("espere alguns minutos e chame de novo com acao=estado; não reinicie nem desligue o PC" if agora else
                        "desfazer: snapshot_desfazer com antes e depois de ultima.snapshots" if u and u["instalou"] and not u["voltou_atras"] else None)}


def _simular(ctx) -> dict:
    m = rotina()
    r = ctx.rodar(["apt-get", "-s", "-o", "Debug::NoLocking=1", "--with-new-pkgs", "upgrade"], timeout=120, env_extra=ENV_APT)
    if not r.ok:
        raise ErroFerramenta(f"o apt não conseguiu calcular a atualização: {c.sem_credencial(r.resumo_erro())}")
    linhas = [l.split() for l in r.out.splitlines() if l.startswith("Inst ")]
    porque = impedimento()
    return {"pacotes": separar([l[1] for l in linhas if len(l) > 1]), "retidos": m.retidos(r.out), "pode_iniciar": porque is None,
            "impedimento": porque, **({"aviso": INDICE_VAZIO} if indice_vazio() else {}),
            "nota": "calculado com a lista de pacotes que já está no PC; iniciar baixa a lista nova antes"}


@ferramenta("pacote_atualizar", "Atualizar o sistema",
            "Atualiza todos os pacotes pela rotina do GROS: snapshot, apt, testes antes e depois, e volta sozinha se algo que "
            "funcionava quebrar. iniciar responde na hora e o trabalho segue como serviço do sistema (minutos); acompanhe com "
            "estado: o que mudou, testes, se voltou atrás e se precisa reiniciar. Nunca reinicia. Não começa em Modo ROS, na "
            "bateria nem com menos de 5 GB livres.", "sistema",
            {"acao": texto("simular mostra o que viria; iniciar atualiza; estado acompanha.", enum=["simular", "iniciar", "estado"])},
            ["acao"], timeout=120, rede=True)
def pacote_atualizar(a, ctx):
    if a["acao"] == "simular":
        return _simular(ctx)
    if a["acao"] == "estado":
        return _estado(ctx)
    agora = rodando(ctx)
    if agora:
        raise ErroFerramenta("o sistema já está sendo atualizado: acompanhe com acao=estado", agora)
    porque = impedimento()
    if porque:
        raise ErroFerramenta(f"não comecei: {porque}", {"impedimento": porque})
    script = config.var("GROS_ROTINA_ATUALIZACAO", "/usr/lib/gros/rotinas/" + ROTINA)
    r = ctx.mudar(["systemd-run", "--unit=" + UNIDADE, "--description=GROS: atualização pedida pelo dono", "--collect",
                   "--service-type=exec", "--property=Nice=10", "--property=IOSchedulingClass=idle", "--", script, "--agora"],
                  root=True, timeout=30, para_o_dono=PARA_O_DONO)
    if not r.ok:
        raise ErroFerramenta(f"não consegui começar a atualização: {r.resumo_erro()}")
    time.sleep(1)                                    # o que ela não puder fazer, diz logo
    e = _estado(ctx)
    return {**e, "resumo": "atualização do sistema: " + ("começou" if e["rodando"] else "terminou na hora (veja ultima e motivo_de_nao_ter_rodado)")}
