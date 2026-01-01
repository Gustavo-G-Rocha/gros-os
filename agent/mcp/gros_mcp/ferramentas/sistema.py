"""Sistema: estado, processos, logs, tempo de boot (plano 5.5, "Sistema"). Tudo leitura."""
from __future__ import annotations

import datetime as dt
import glob
import json
import os
import time

from .. import config, portao
from ..registro import ErroFerramenta, booleano, ferramenta, inteiro, texto
from . import _comum as c


def _meminfo() -> dict:
    m = {}
    for linha in (c.ler("/proc/meminfo") or "").splitlines():
        partes = linha.split()
        if len(partes) >= 2 and partes[0].endswith(":"):
            try:
                m[partes[0][:-1]] = int(partes[1])
            except ValueError:
                pass
    return m


def _cpu_tempos() -> tuple[int, int]:
    linha = (c.ler("/proc/stat") or "cpu 0 0 0 0").splitlines()[0].split()[1:]
    nums = [int(x) for x in linha]
    ocioso = nums[3] + (nums[4] if len(nums) > 4 else 0)
    return sum(nums), ocioso


def _montagens() -> dict:
    d = {}
    for linha in (c.ler("/proc/self/mounts") or "").splitlines():
        p = linha.split()
        if len(p) >= 3:
            d[p[1].replace("\\040", " ")] = (p[0], p[2])
    return d


def _espaco(ponto: str, monts: dict) -> dict | None:
    try:
        st = os.statvfs(ponto)
    except OSError:
        return None
    total = st.f_blocks * st.f_frsize
    livre = st.f_bavail * st.f_frsize
    return {"ponto": ponto, "fs": monts.get(ponto, ("?", "?"))[1], "total_gb": round(total / 2**30, 1),
            "livre_gb": round(livre / 2**30, 1), "uso_pct": round(100 * (1 - livre / total), 1) if total else None}


def _temperaturas() -> list[dict]:
    itens = []
    for z in sorted(glob.glob("/sys/class/thermal/thermal_zone*")):
        t = c.ler_int(os.path.join(z, "temp"))
        if t is not None and t > 0:
            itens.append({"sensor": (c.ler(os.path.join(z, "type")) or "?").strip(), "c": round(t / 1000, 1)})
    for h in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        nome = (c.ler(os.path.join(h, "name")) or "?").strip()
        for entrada in sorted(glob.glob(os.path.join(h, "temp*_input")))[:4]:
            t = c.ler_int(entrada)
            if t is not None and t > 0:
                rot = (c.ler(entrada.replace("_input", "_label")) or "").strip()
                itens.append({"sensor": f"{nome} {rot}".strip(), "c": round(t / 1000, 1)})
    return sorted(itens, key=lambda d: -d["c"])[:8]


def _bateria() -> dict | None:
    base = config.var("GROS_POWER_SUPPLY", "/sys/class/power_supply")
    for b in sorted(glob.glob(os.path.join(base, "*"))):
        if (c.ler(os.path.join(b, "type")) or "").strip() != "Battery" or (c.ler(os.path.join(b, "scope")) or "").strip() == "Device":
            continue                                  # "Device" é a pilha do mouse ou do controle
        return {"pct": c.ler_int(os.path.join(b, "capacity")), "estado": (c.ler(os.path.join(b, "status")) or "?").strip(),
                "na_tomada": not c.rotinas().na_bateria()}        # a mesma conta que decide se a rotina roda
    return None


def _modo(ctx) -> str | None:
    """Modo ROS / dev / normal (plano 7.4). None = não deu para saber."""
    r = ctx.rodar(["gros", "mode", "status", "--json"], timeout=10)
    try:
        return json.loads(r.out).get("modo")
    except (ValueError, AttributeError):
        return None


@ferramenta("sistema_estado", "Estado do sistema",
            "Resumo da máquina: CPU, RAM, disco, temperatura, bateria, uptime, kernel, versão do GROS, modo atual (ros, dev "
            "ou normal) e nível do agente.",
            "leitura")
def sistema_estado(a, ctx):
    t1 = _cpu_tempos()
    time.sleep(0.25)
    t2 = _cpu_tempos()
    dt_total, dt_ocioso = t2[0] - t1[0], t2[1] - t1[1]
    cpuinfo = c.ler("/proc/cpuinfo") or ""
    modelo = next((l.split(":", 1)[1].strip() for l in cpuinfo.splitlines() if l.startswith("model name")), "?")
    flags = next((l for l in cpuinfo.splitlines() if l.startswith("flags")), "")
    m = _meminfo()
    monts = _montagens()
    discos = [d for d in (_espaco("/", monts),) if d]
    if "/home" in monts and monts["/home"][0] != monts.get("/", ("",))[0]:
        h = _espaco("/home", monts)
        if h:
            discos.append(h)
    try:
        carga = [round(x, 2) for x in os.getloadavg()]
    except OSError:
        carga = None
    uptime = float((c.ler("/proc/uptime") or "0").split()[0])
    d = c.distro()
    return {
        "gros": f"{d.get('nome', 'GROS')} {d.get('versao', '?')}",
        "base": c.os_release().get("PRETTY_NAME", "?"),
        "kernel": os.uname().release,
        "uptime_h": round(uptime / 3600, 1),
        "cpu": {"modelo": modelo, "threads": os.cpu_count(), "carga_1_5_15": carga,
                "uso_pct": round(100 * (1 - dt_ocioso / dt_total), 1) if dt_total > 0 else None,
                "avx2": " avx2" in flags},
        "memoria": {"total_gb": c.gb(m.get("MemTotal", 0)), "disponivel_gb": c.gb(m.get("MemAvailable", 0)),
                    "uso_pct": round(100 * (1 - m.get("MemAvailable", 0) / m["MemTotal"]), 1) if m.get("MemTotal") else None,
                    "swap_total_gb": c.gb(m.get("SwapTotal", 0)),
                    "swap_usado_gb": c.gb(m.get("SwapTotal", 0) - m.get("SwapFree", 0)),
                    "zram": os.path.exists("/sys/block/zram0") and (c.ler("/sys/block/zram0/disksize") or "0").strip() != "0"},
        "discos": discos,
        "temperaturas": _temperaturas(),
        "bateria": _bateria(),
        "modo": _modo(ctx),
        "agente": {"nivel": portao.nivel(), "emergencia": portao.emergencia()},
    }


# ---------------------------------------------------------------- processos

def _unidade(pid: str) -> str | None:
    for linha in (c.ler(f"/proc/{pid}/cgroup", 4000) or "").splitlines():
        caminho = linha.split(":", 2)[-1]
        for parte in reversed(caminho.split("/")):
            if parte.endswith((".service", ".scope")):
                return parte
    return None


def _amostra() -> dict:
    d = {}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        st = c.ler(f"/proc/{pid}/stat", 2000)
        if not st or ")" not in st:
            continue
        nome = st[st.find("(") + 1: st.rfind(")")]
        campos = st[st.rfind(")") + 2:].split()
        try:
            d[pid] = (nome, int(campos[11]) + int(campos[12]))
        except (IndexError, ValueError):
            continue
    return d


@ferramenta("sistema_processos", "Processos que mais consomem",
            "Os maiores consumidores de CPU ou RAM, com a unidade systemd de origem. Mostra só o nome do programa "
            "(nunca a linha de comando, que pode ter senha).", "leitura",
            {"ordenar": texto("Critério de ordenação.", enum=["cpu", "memoria"], default="cpu"),
             "limite": inteiro("Quantos processos devolver.", 1, 50, 10)})
def sistema_processos(a, ctx):
    hz = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
    t0, a0 = time.monotonic(), _amostra()
    time.sleep(0.5)
    t1, a1 = time.monotonic(), _amostra()
    janela = max(t1 - t0, 0.01)
    lista = []
    for pid, (nome, tempo) in a1.items():
        status = c.chave_valor(c.ler(f"/proc/{pid}/status", 4000) or "", ":")
        rss_kb = int((status.get("VmRSS") or "0 kB").split()[0])
        if rss_kb == 0:
            continue                                  # thread do kernel
        uid = int((status.get("Uid") or "0").split()[0])
        try:
            import pwd
            usuario = pwd.getpwuid(uid).pw_name
        except (KeyError, ImportError):
            usuario = str(uid)
        cpu = 100 * (tempo - a0.get(pid, (nome, tempo))[1]) / hz / janela
        lista.append({"pid": int(pid), "nome": nome, "usuario": usuario, "unidade": _unidade(pid),
                      "cpu_pct": round(cpu, 1), "mem_mb": round(rss_kb / 1024, 1)})
    chave = "cpu_pct" if a["ordenar"] == "cpu" else "mem_mb"
    lista.sort(key=lambda p: (-p[chave], p["pid"]))
    m = _meminfo()
    return {"ordenado_por": a["ordenar"], "processos": lista[: a["limite"]], "total_processos": len(lista),
            "ram_disponivel_gb": c.gb(m.get("MemAvailable", 0))}


# ---------------------------------------------------------------- logs

PRIORIDADES = ["emerg", "alert", "crit", "err", "warning", "notice", "info", "debug"]


@ferramenta("sistema_logs", "Logs do sistema (journal)",
            "Lê o journalctl filtrado por unidade, prioridade, período e texto. Devolve as linhas mais recentes. Com período, "
            "procura em todos os boots; sem período, só no atual.",
            "leitura",
            {"unidade": texto("Unidade systemd (ex.: NetworkManager.service).", c.UNIDADE, maximo=200),
             "prioridade": texto("Prioridade mínima.", enum=PRIORIDADES, default="warning"),
             "desde": texto("Início: 'today', '-1h', '30min ago', 'AAAA-MM-DD HH:MM'.", c.QUANDO_JOURNAL, maximo=40),
             "ate": texto("Fim, mesmo formato de 'desde'.", c.QUANDO_JOURNAL, maximo=40),
             "boot": inteiro("0 = boot atual, -1 = anterior... Sem ele: o atual, ou todos se houver 'desde' ou 'ate'.", -50, 0),
             "kernel": booleano("Só mensagens do kernel."),
             "contem": texto("Só linhas que contêm este texto (sem diferenciar maiúsculas).", minimo=2, maximo=80),
             "escopo": texto("Journal do sistema ou do usuário.", enum=["sistema", "usuario"], default="sistema"),
             "linhas": inteiro("Máximo de linhas.", 1, 500, 100)})
def sistema_logs(a, ctx):
    n = a["linhas"]
    args = ["journalctl", "--no-pager", "-q", "-o", "json", "-n", str(n * 5 if a.get("contem") else n),
            "-p", a["prioridade"],
            "--output-fields=MESSAGE,PRIORITY,_SYSTEMD_UNIT,_SYSTEMD_USER_UNIT,SYSLOG_IDENTIFIER,_PID"]
    boot = a.get("boot", None if a.get("desde") or a.get("ate") else 0)
    if boot is not None:
        args.append(f"--boot={boot}")
    if a["escopo"] == "usuario":
        args.append("--user")
    if a.get("unidade"):
        args.append(("--user-unit=" if a["escopo"] == "usuario" else "--unit=") + a["unidade"])
    if a.get("kernel"):
        args.append("--dmesg")
    if a.get("desde"):
        args.append("--since=" + a["desde"])
    if a.get("ate"):
        args.append("--until=" + a["ate"])
    r = ctx.rodar(args, timeout=30, limite=5_000_000)
    if not r.ok and not r.out:
        raise ErroFerramenta(f"journalctl falhou: {r.resumo_erro()}")
    itens = []
    filtro = (a.get("contem") or "").lower()
    for linha in r.out.splitlines():
        try:
            e = json.loads(linha)
        except ValueError:
            continue
        msg = c.sem_credencial(c.mensagem_journal(e.get("MESSAGE")))
        if filtro and filtro not in msg.lower():
            continue
        try:
            quando = dt.datetime.fromtimestamp(int(e["__REALTIME_TIMESTAMP"]) / 1e6).astimezone().isoformat(timespec="seconds")
        except (KeyError, ValueError):
            quando = None
        pri = e.get("PRIORITY")
        itens.append({"quando": quando,
                      "origem": e.get("_SYSTEMD_UNIT") or e.get("_SYSTEMD_USER_UNIT") or e.get("SYSLOG_IDENTIFIER"),
                      "prioridade": PRIORIDADES[int(pri)] if str(pri).isdigit() and int(pri) < 8 else pri,
                      "mensagem": c.cortar(msg, 400)})
    itens = itens[-n:]
    aviso = None
    if not itens and "No journal files were found" in r.err + r.out:
        aviso = "sem acesso ao journal do sistema (o usuário precisa estar no grupo adm ou systemd-journal)"
    return {"linhas": itens, "total": len(itens), "aviso": aviso}


# ---------------------------------------------------------------- boot

@ferramenta("sistema_boot_analise", "Tempo de boot",
            "Tempo de boot (firmware, kernel, espaço do usuário) e as unidades que mais demoraram (systemd-analyze).",
            "leitura", {"limite": inteiro("Quantas unidades lentas listar.", 1, 50, 15)})
def sistema_boot_analise(a, ctx):
    r = ctx.rodar(["systemd-analyze", "time"], timeout=20)
    if not r.ok:
        return {"disponivel": False, "motivo": r.resumo_erro()}
    tempos = {}
    linha = r.out.strip().splitlines()[0] if r.out.strip() else ""
    if "=" in linha:
        partes, total = linha.split("=", 1)
        tempos["total_s"] = c.segundos_systemd(total)
        for trecho in partes.split(" in ", 1)[-1].split("+"):
            if "(" in trecho:
                valor, nome = trecho.split("(", 1)
                tempos[nome.strip(") ").replace(" ", "_") + "_s"] = c.segundos_systemd(valor)
    for l in r.out.splitlines()[1:]:
        if "reached after" in l:
            tempos["alvo"] = l.split(" reached")[0].strip()
            tempos["alvo_s"] = c.segundos_systemd(l.split("after", 1)[1].split(" in ")[0])
    b = ctx.rodar(["systemd-analyze", "blame", "--no-pager"], timeout=20)
    lentas = []
    for l in b.out.splitlines():
        l = l.strip()
        if not l:
            continue
        partes = l.rsplit(None, 1)
        if len(partes) == 2:
            s = c.segundos_systemd(partes[0])
            if s is not None:
                lentas.append({"unidade": partes[1], "s": s})
        if len(lentas) >= a["limite"]:
            break
    return {"disponivel": True, **tempos, "lentas": lentas}
