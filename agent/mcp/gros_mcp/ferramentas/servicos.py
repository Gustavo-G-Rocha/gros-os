"""Serviços systemd: listar, ver o estado, controlar (plano 5.5, "Serviços").

servico_controlar tem duas portas. A primeira é o portão: a mesma tabela do `systemctl` do Bash (`_systemctl` do
classificador). A segunda é esta lista, mais apertada: por aqui não se derruba a sessão, a rede, a auditoria nem o
próprio GROS, e não se desliga a máquina. As duas olham todos os nomes da unidade, porque o systemd aceita apelido
(dbus-org.freedesktop.login1.service é o systemd-logind; ctrl-alt-del.target é o reboot.target).
"""
from __future__ import annotations

import fnmatch
import re

from .. import portao
from ..registro import ErroFerramenta, booleano, ferramenta, inteiro, texto
from . import _comum as c

ESCOPO = texto("Serviço do sistema ou do usuário (systemctl --user).", enum=["sistema", "usuario"], default="sistema")
# nem parar, nem desligar, nem reiniciar, nem recarregar
INTOCAVEIS = ("dbus.service", "dbus.socket", "dbus-broker.service", "systemd-logind.service", "systemd-journal*",
              "systemd-udevd*", "systemd-tmpfiles-setup*", "systemd-user-sessions.service", "sddm.service",
              "display-manager.service", "polkit.service", "auditd*", "apparmor.service", "ufw.service",
              "snapper*", "snapperd.service", "grub-btrfsd.service", "etckeeper*", "rsyslog.service", "syslog.*", "gros-*",
              "user@*.service", "user-runtime-dir@*.service", "plasma-kwin_*.service", "graphical-session*.target")
# reiniciar conserta; parar ou desligar deixa sem rede (e sem Remote Control) ou sem barra de tarefas
SO_REINICIAR = {**dict.fromkeys(("NetworkManager.service", "systemd-networkd.service", "systemd-resolved.service",
                                 "wpa_supplicant.service", "ssh.service", "ssh.socket", "sshd.service"),
                                "corta a rede (e o Remote Control junto)"),
                "plasma-plasmashell.service": "deixa a sessão sem painel e sem área de trabalho"}
NUNCA = ("gros-remote*",)                              # acesso de fora: ligar também é decisão do dono (gros agent remote)
TIPOS = ("service", "socket", "timer", "path", "target")     # o resto derruba montagem, swap ou a sessão inteira


def nome_completo(u: str) -> str:
    return u if re.search(r"\.(service|socket|timer|target|path|mount|automount|swap|slice|scope|device)$", u) else u + ".service"


def motivo_da_recusa(nomes: list[str], acao: str, agora: bool, escopo: str) -> str | None:
    """Por que `acao` não passa por aqui, olhando cada nome da unidade; None = pode."""
    para = acao in ("stop", "disable", "restart", "reload")
    for n in nomes:
        tipo = n.rsplit(".", 1)[-1]
        if tipo not in TIPOS:
            return f"unidade .{tipo} não é controlada por aqui: mexe em montagem, swap ou na sessão inteira"
        if any(fnmatch.fnmatchcase(n, p) for p in NUNCA):
            return "o acesso remoto é ligado e desligado pelo dono (gros agent remote)"
        if n in SO_REINICIAR:
            if acao in ("stop", "disable"):
                return f"{acao} em {n} {SO_REINICIAR[n]}. Reiniciar pode: acao=restart"
        elif para and any(fnmatch.fnmatchcase(n, p) for p in INTOCAVEIS):
            return f"{acao} em {n} derruba a sessão, a auditoria ou o próprio GROS"
        # a unidade pode ter chegado aqui com um apelido que o portão não conhecia
        classe, motivo = portao.classificar_ferramenta("servico_controlar", {"unidade": n, "acao": acao, "agora": agora,
                                                                             "escopo": escopo})
        if classe in ("sensivel", "piso", "negado"):
            return motivo
        if tipo == "target" and para:
            return f"{acao} num .target para tudo o que depende dele"
    return None


def _base(escopo: str) -> list[str]:
    return ["systemctl", "--user"] if escopo == "usuario" else ["systemctl"]


def mostrar(ctx, unidade: str, escopo: str) -> dict:
    props = ("Id,Names,Description,LoadState,ActiveState,SubState,UnitFileState,UnitFilePreset,MainPID,"
             "ExecMainStartTimestamp,ExecMainStatus,Result,NRestarts,MemoryCurrent,CPUUsageNSec,FragmentPath,"
             "ActiveEnterTimestamp,InactiveEnterTimestamp,TriggeredBy")
    r = ctx.rodar(_base(escopo) + ["show", "--no-pager", "-p", props, "--", unidade], timeout=15)
    if not r.ok:
        raise ErroFerramenta(f"systemctl show falhou: {r.resumo_erro()}")
    return c.chave_valor(r.out)


@ferramenta("servico_listar", "Listar serviços",
            "Lista unidades systemd com estado (ativo/falho/inativo). Por padrão, serviços do sistema; "
            "sempre informa as unidades em falha.", "leitura",
            {"estado": texto("Quais mostrar.", enum=["todos", "ativos", "falhos", "inativos"], default="todos"),
             "tipo": texto("Tipo de unidade.", enum=["service", "timer", "socket", "target", "mount", "path", "todos"],
                           default="service"),
             "padrao": texto("Filtro por nome, com curinga (ex.: 'ros*', '*postgres*').", c.UNIDADE_GLOB, maximo=100),
             "escopo": ESCOPO,
             "limite": inteiro("Máximo de unidades.", 1, 300, 100)})
def servico_listar(a, ctx):
    args = _base(a["escopo"]) + ["list-units", "--all", "--no-legend", "--plain", "--no-pager"]
    if a["tipo"] != "todos":
        args.append("--type=" + a["tipo"])
    estado = {"ativos": "active", "falhos": "failed", "inativos": "inactive"}.get(a["estado"])
    if estado:
        args.append("--state=" + estado)
    if a.get("padrao"):
        args += ["--", a["padrao"]]
    r = ctx.rodar(args, timeout=20)
    if not r.ok and not r.out:
        raise ErroFerramenta(f"systemctl falhou: {r.resumo_erro()}")
    unidades = []
    for linha in r.out.splitlines():
        p = linha.split(None, 4)
        if len(p) >= 4:
            unidades.append({"unidade": p[0], "carga": p[1], "ativo": p[2], "sub": p[3],
                             "descricao": c.cortar(p[4], 100) if len(p) > 4 else ""})
    falhos = [u["unidade"] for u in unidades if u["ativo"] == "failed"]
    if a["estado"] not in ("todos", "falhos"):
        f = ctx.rodar(_base(a["escopo"]) + ["list-units", "--failed", "--no-legend", "--plain", "--no-pager"], timeout=20)
        falhos = [l.split()[0] for l in f.out.splitlines() if l.split()]
    return {"escopo": a["escopo"], "unidades": unidades[: a["limite"]], "total": len(unidades), "falhos": falhos}


@ferramenta("servico_status", "Estado de um serviço",
            "Estado detalhado de uma unidade (ativo, habilitado, PID, memória, reinícios, resultado) e as últimas "
            "linhas do log dela.", "leitura",
            {"unidade": texto("Unidade (ex.: ssh, postgresql.service).", c.UNIDADE, maximo=200),
             "escopo": ESCOPO, "linhas_log": inteiro("Linhas de log.", 0, 100, 15)}, ["unidade"])
def servico_status(a, ctx):
    u = nome_completo(a["unidade"])
    p = mostrar(ctx, u, a["escopo"])
    if p.get("LoadState") == "not-found":
        return {"unidade": u, "existe": False}
    mem = p.get("MemoryCurrent", "")
    cpu = p.get("CPUUsageNSec", "")
    res = {"unidade": p.get("Id", u), "existe": True, "descricao": p.get("Description"), "carga": p.get("LoadState"),
           "ativo": p.get("ActiveState"), "sub": p.get("SubState"), "habilitado": p.get("UnitFileState"),
           "padrao_do_pacote": p.get("UnitFilePreset"), "pid": int(p["MainPID"]) if p.get("MainPID", "").isdigit() else None,
           "resultado": p.get("Result"), "reinicios": int(p["NRestarts"]) if p.get("NRestarts", "").isdigit() else None,
           "memoria_mb": round(int(mem) / 2**20, 1) if mem.isdigit() else None,
           "cpu_s": round(int(cpu) / 1e9, 1) if cpu.isdigit() else None,
           "ativo_desde": p.get("ActiveEnterTimestamp") or None, "arquivo": p.get("FragmentPath") or None,
           "disparado_por": p.get("TriggeredBy") or None, "log": []}
    if a["linhas_log"]:
        args = ["journalctl", "--no-pager", "-q", "-o", "short-iso", "-n", str(a["linhas_log"])]
        args += ["--user-unit=" + u] if a["escopo"] == "usuario" else ["--unit=" + u]
        r = ctx.rodar(args, timeout=20)
        res["log"] = [c.cortar(l, 300) for l in c.sem_credencial(r.out).splitlines() if l.strip()]
    return res


@ferramenta("servico_controlar", "Controlar serviço",
            "start/stop/restart/reload/enable/disable de uma unidade (do sistema: com snapshot antes). Recusa parar "
            "ou reiniciar o que derruba a sessão, a auditoria ou o próprio GROS, parar a rede (reiniciar pode) e "
            "ligar unidade que desliga ou reinicia a máquina.", "sistema",
            {"unidade": texto("Unidade (ex.: postgresql, docker.socket).", c.UNIDADE, maximo=200),
             "acao": texto("O que fazer.", enum=["start", "stop", "restart", "reload", "enable", "disable"]),
             "agora": booleano("Com enable/disable: também liga/desliga agora (--now)."),
             "escopo": ESCOPO}, ["unidade", "acao"], timeout=120)
def servico_controlar(a, ctx):
    u, acao, escopo = nome_completo(a["unidade"]), a["acao"], a["escopo"]

    def conferir(nomes):
        motivo = motivo_da_recusa(nomes, acao, a["agora"], escopo)
        if motivo:
            raise ErroFerramenta(f"recusado: {motivo}. Se precisar mesmo, o dono faz pelo terminal.")
    conferir([u])
    antes = mostrar(ctx, u, escopo)
    if antes.get("LoadState") == "not-found":
        raise ErroFerramenta(f"unidade não existe: {u}")
    conferir(sorted({antes.get("Id") or u, *antes.get("Names", "").split()}))
    args = _base(escopo) + [acao] + (["--now"] if acao in ("enable", "disable") and a["agora"] else []) + ["--", u]
    era = {"ativo": antes.get("ActiveState"), "habilitado": antes.get("UnitFileState")}
    if escopo == "usuario":
        ctx.guardar_anterior({"unidade": u, **era})
    r = ctx.mudar(args, root=(escopo == "sistema"), snapshot=(escopo == "sistema"), timeout=120)
    depois = mostrar(ctx, u, escopo)
    estado = {"ativo": depois.get("ActiveState"), "sub": depois.get("SubState"), "habilitado": depois.get("UnitFileState")}
    if not r.ok:
        raise ErroFerramenta(f"systemctl {acao} {u} falhou: {r.resumo_erro()}", {"estado": estado})
    return {"unidade": u, "acao": acao, "antes": era,
            "depois": estado, "resumo": f"{acao} {u}" + (" (do usuário)" if escopo == "usuario" else "")}
