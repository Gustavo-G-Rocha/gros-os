#!/usr/bin/env python3
"""Lado de dentro do testar-servicos.py e da parte 4 da tests/fumaca-servicos.sh: "instalado não é rodando" e a
atualização automática ociosa (ADR 0025), num GROS que deu boot com o systemd de verdade. Root, só biblioteca padrão.

    servicos_dentro.py medir  USUARIO                  tempo de boot e memória parada (regra 3)
    servicos_dentro.py boot   USUARIO                  o que está parado, o que espera no soquete, as portas abertas
    servicos_dentro.py provar USUARIO [--minutos 60]   o boot, os soquetes acordando, gros svc e a atualização automática

provar LIGA serviço, liga e desliga o Modo ROS e INSTALA correção de segurança: só em máquina de teste. A última linha é
"FIM: tudo certo" ou "FIM: N falha(s)".
"""
import argparse
import json
import os
import pwd
import re
import socket
import subprocess
import sys
import time

TABELA = "/usr/share/gros/servicos.tsv"
PORTAS = {4369: "epmd", 6566: "saned", 5201: "iperf3", 538: "gdomap", 1883: "mosquitto", 5432: "postgres", 3306: "mysql"}
PERIODICO = "/var/lib/apt/periodic"
SEMANAL = "gros-agent-atualizacao-semanal.service"      # rodando, ela barra a automática de propósito
falhas = 0


def sh(*args, tempo=300):
    r = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=tempo, stdin=subprocess.DEVNULL,
                       env=dict(os.environ, LC_ALL="C.UTF-8", SYSTEMD_COLORS="0"))
    return r.returncode, r.stdout + r.stderr


def anota(nome, passou, saida=""):
    global falhas
    print(f"  {'ok   ' if passou else 'FALHA'} {nome}", flush=True)
    if not passou:
        falhas += 1
        print("\n".join("        " + x for x in str(saida).splitlines()[-25:]), flush=True)
    return passou


def info(texto):
    print(f"  --    {texto}", flush=True)


def ate(condicao, segundos, passo=1.0):
    fim = time.time() + segundos
    while time.time() < fim:
        if condicao():
            return True
        time.sleep(passo)
    return bool(condicao())


def como(usuario, *args):
    """O comando que roda como o usuário, falando com o systemd da sessão dele."""
    uid = pwd.getpwnam(usuario).pw_uid
    return ["runuser", "-u", usuario, "--", "env", f"XDG_RUNTIME_DIR=/run/user/{uid}", f"HOME={pwd.getpwnam(usuario).pw_dir}",
            f"DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/{uid}/bus", *args]


def mostra(unidade, *props, antes=()):
    _, s = sh(*antes, "systemctl", *(["--user"] if antes else []), "show", "--timestamp=unix", "-p", ",".join(props), unidade)
    return dict(x.split("=", 1) for x in s.splitlines() if "=" in x)


def tabela():
    with open(TABELA, encoding="utf-8") as f:
        return [dict(zip(("unidade", "escopo", "estado", "nome", "motivo"), x.rstrip("\n").split("\t")))
                for x in f if x.strip() and not x.startswith("#")]


def rodando(unidade, antes=()):
    return mostra(unidade, "ActiveState", antes=antes).get("ActiveState") in ("active", "activating", "reloading")


def soquete(unidade):
    return unidade[:-len(".service")] + ".socket"


# ---------------------------------------------------------------- medir

def medir(_usuario):
    sh("systemctl", "is-system-running", "--wait", tempo=600)
    time.sleep(60)                                      # o que sobe com atraso já subiu e o cache assentou
    with open("/sys/fs/cgroup/memory.stat") as f:
        m = dict(x.split() for x in f)
    mb = sum(int(m.get(k, 0)) for k in ("anon", "shmem", "slab_unreclaimable", "kernel_stack", "pagetables")) / 2**20
    _, unidades = sh("systemctl", "list-units", "--type=service", "--state=running", "--no-legend", "--plain")
    boot = re.search(r"= ([\d.min ]+s)|in ([\d.min ]+s) \(userspace\)", sh("systemd-analyze", "time")[1])
    print("MEDIDA " + json.dumps({
        "memoria_mb": round(mb), "boot": next((x for x in boot.groups() if x), "?") if boot else "?",
        "processos": len([p for p in os.listdir("/proc") if p.isdigit()]),
        "servicos": sorted(x.split()[0] for x in unidades.splitlines() if x.strip())}, ensure_ascii=False), flush=True)


# ---------------------------------------------------------------- o que o boot deixou no ar

def portas_abertas():
    """Portas TCP que escutam fora do próprio PC."""
    achadas = set()
    for arq in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(arq) as f:
                linhas = f.read().splitlines()[1:]
        except OSError:
            continue
        for linha in linhas:
            _, local, _, estado = linha.split()[:4]
            ip, porta = local.split(":")
            if estado == "0A" and not ip.endswith("7F") and ip != "0" * 24 + "01000000":
                achadas.add(int(porta, 16))
    return achadas


def boot(usuario):
    codigo, saida = sh("gros", "svc", "conferir")
    anota("gros svc conferir sai 0", codigo == 0, saida)
    sessao = como(usuario)
    no_ar, surdos, acordados = [], [], []
    for l in tabela():
        antes = sessao if l["escopo"] == "usuario" else ()
        if mostra(l["unidade"], "LoadState", antes=antes).get("LoadState") != "loaded":
            continue
        if l["estado"] == "desligada" and rodando(l["unidade"], antes):
            no_ar.append(f"{l['unidade']} ({l['escopo']})")
        if l["estado"] == "soquete":
            if not rodando(soquete(l["unidade"])):
                surdos.append(soquete(l["unidade"]))
            if rodando(l["unidade"]):
                acordados.append(l["unidade"])
    anota("nada do que a tabela manda ficar parado está rodando", not no_ar, "\n".join(no_ar))
    anota("os soquetes estão escutando", not surdos, "\n".join(surdos))
    if acordados:
        info(f"já acordados por alguém: {' '.join(acordados)}")
    abertas = portas_abertas()
    ruins = [f"{p} ({PORTAS[p]})" for p in sorted(abertas) if p in PORTAS]
    anota("nenhum serviço da tabela escuta a rede", not ruins, " ".join(ruins))
    info(f"portas TCP abertas para a rede: {sorted(abertas) or 'nenhuma'}")


# ---------------------------------------------------------------- soquete e gros svc

def acorda(unidade):
    """Conecta no soquete como um programa faria; o serviço tem de subir. Depois ele sai, e o soquete continua."""
    s = soquete(unidade)
    caminho = re.search(r"(/\S+) \(Stream\)", mostra(s, "Listen").get("Listen", "") + sh("systemctl", "show", "-p", "Listen", s)[1])
    if not caminho:
        return anota(f"{unidade} acorda pelo soquete", False, f"{s} sem caminho de escuta")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
        c.settimeout(20)
        try:
            c.connect(caminho.group(1))
            c.sendall(b"\n")
        except OSError as e:
            return anota(f"{unidade} acorda pelo soquete", False, f"{caminho.group(1)}: {e}")
        subiu = ate(lambda: rodando(unidade), 30)
    anota(f"{unidade} acorda pelo soquete", subiu, sh("systemctl", "--no-pager", "status", unidade, s)[1])
    if unidade == "cups.service":                       # o stop dele leva o soquete junto (PartOf=); o certo é sair sozinho
        anota("cups.service sai sozinho depois de 1 min parado", ate(lambda: not rodando(unidade), 100),
              sh("systemctl", "--no-pager", "status", unidade)[1])
    else:
        sh("systemctl", "stop", unidade)
    return anota(f"{s} continua escutando depois", rodando(s), sh("systemctl", "--no-pager", "status", s)[1])


def svc(nome):
    def estado():
        return next((x for x in json.loads(sh("gros", "svc", "status", "--json")[1])["servicos"] if x["nome"] == nome), None)
    if estado() is None:
        return info(f"{nome} não está instalado")
    codigo, saida = sh("gros", "svc", "start", nome)
    ligado = estado()
    anota(f"gros svc start {nome} liga agora e não no boot", codigo == 0 and ligado["ativo"] and not ligado["habilitado"],
          f"{ligado}\n{saida}")
    codigo, saida = sh("gros", "svc", "stop", nome)
    return anota(f"gros svc stop {nome}", codigo == 0 and not estado()["ativo"], f"{estado()}\n{saida}")


# ---------------------------------------------------------------- atualização automática

def dispara(unidade, minutos=5):
    """(Result, o que ela disse no journal) de uma partida pedida agora."""
    t0 = int(time.time())
    time.sleep(1.1)
    sh("systemctl", "start", "--no-block", unidade)
    time.sleep(2)
    ate(lambda: not rodando(unidade), minutos * 60, 2)
    return mostra(unidade, "Result").get("Result"), sh("journalctl", "-u", unidade, "-o", "cat", "--no-pager", f"--since=@{t0}")[1]


def recusada(unidade, motivo, texto):
    r, disse = dispara(unidade)
    anota(texto, r == "exec-condition" and motivo in disse, f"Result={r}\n{disse}")
    # pulada não é falha: nada em `systemctl --failed`, e o diagnóstico automático do agente não é chamado
    anota(f"{unidade} pulada não conta como falha", mostra(unidade, "ActiveState").get("ActiveState") == "inactive",
          sh("systemctl", "--failed", "--no-legend")[1])


def ligada_ha():
    with open("/proc/uptime") as f:
        return float(f.read().split()[0])


def folga():
    with open("/proc/loadavg") as f:
        return float(f.read().split()[1]) <= max(1.0, len(os.sched_getaffinity(0)) / 4)


def de_hoje(arq):
    return os.path.exists(arq) and time.localtime(os.path.getmtime(arq))[:3] == time.localtime()[:3]


def atualizacao(usuario, minutos):
    for t in ("apt-daily.timer", "apt-daily-upgrade.timer"):
        proximo = mostra(t, "NextElapseUSecRealtime").get("NextElapseUSecRealtime", "")
        falta = (float(proximo.lstrip("@")) - time.time()) / 60 if re.fullmatch(r"@[\d.]+", proximo) else -1
        anota(f"{t} tenta de novo em até 35 min", rodando(t) and 0 <= falta <= 36, f"próximo: {proximo} ({falta:.0f} min)")

    if ligada_ha() < 560:
        recusada("apt-daily-upgrade.service", "acabou de ligar", "logo depois do boot a atualização é pulada")
    ate(lambda: ligada_ha() > 605, 620, 5)

    _, saida = sh(*como(usuario, "gros", "mode", "ros"))
    if anota("gros mode ros vale para o sistema", sh("gros", "mode", "is-not", "ros")[0] == 1, saida):
        recusada("apt-daily.service", "Modo ROS ligado", "com gros mode ros, o apt-daily.service é pulado")
        recusada("apt-daily-upgrade.service", "Modo ROS ligado", "com gros mode ros, o apt-daily-upgrade.service é pulado")
    sh(*como(usuario, "gros", "mode", "normal"))
    anota("gros mode normal desfaz", sh("gros", "mode", "is-not", "ros")[0] == 0)

    if not folga():
        r, disse = dispara("apt-daily-upgrade.service")
        info(f"máquina ocupada agora: Result={r}, {disse.strip().splitlines()[0] if disse.strip() else ''}")
    if not anota("a máquina ficou ociosa", ate(folga, 1500, 10), open("/proc/loadavg").read()):
        return
    for unidade, carimbos, de_novo in (
            ("apt-daily.service", ("update-stamp", "download-upgradeable-stamp"), "listas já baixadas hoje"),
            ("apt-daily-upgrade.service", ("upgrade-stamp",), "já rodou hoje")):
        # o timer pode ter passado na frente enquanto a máquina ficava ociosa
        ate(lambda u=unidade: not rodando(u) and not rodando(SEMANAL), minutos * 60, 5)
        if all(de_hoje(f"{PERIODICO}/{c}") for c in carimbos):
            info(f"{unidade}: o timer dela já disparou sozinho")
        else:
            r, disse = dispara(unidade, minutos)
            anota(f"{unidade} roda com a máquina ociosa",
                  r == "success" and all(de_hoje(f"{PERIODICO}/{c}") for c in carimbos), f"Result={r}\n{disse}")
        recusada(unidade, de_novo, f"{unidade} não se repete no mesmo dia")
    anota("dpkg inteiro depois da atualização", sh("dpkg", "--audit") == (0, ""), sh("dpkg", "--audit")[1])
    codigo, saida = sh("gros", "svc", "conferir")
    anota("a atualização não religou serviço nenhum", codigo == 0, saida)


def provar(usuario, minutos):
    boot(usuario)
    for l in tabela():
        if l["estado"] == "soquete" and mostra(l["unidade"], "LoadState").get("LoadState") == "loaded":
            acorda(l["unidade"])
    svc("postgres")
    svc("mosquitto")
    atualizacao(usuario, minutos)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("acao", choices=("medir", "boot", "provar"))
    ap.add_argument("usuario")
    ap.add_argument("--minutos", type=int, default=60, help="quanto esperar pela instalação das correções")
    a = ap.parse_args()
    if os.geteuid() != 0:
        sys.exit("precisa de root")
    try:
        if a.acao == "medir":
            medir(a.usuario)
        elif a.acao == "boot":
            boot(a.usuario)
        else:
            provar(a.usuario, a.minutos)
    except Exception as e:                              # noqa: BLE001 — quem espera de fora precisa da linha FIM
        anota(f"a prova parou no meio: {type(e).__name__}: {e}", False)
    print("FIM: tudo certo" if not falhas else f"FIM: {falhas} falha(s)", flush=True)
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
