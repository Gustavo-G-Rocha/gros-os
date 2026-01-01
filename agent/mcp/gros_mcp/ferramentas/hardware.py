"""Hardware: inventário, portas seriais, saúde dos discos (plano 5.5, "Hardware"). Tudo leitura.

Nada aqui escreve em disco: SMART é só leitura (smartctl -H -A), e o dispositivo tem de ser um disco inteiro
listado pelo lsblk.
"""
from __future__ import annotations

import glob
import json
import os
import re

from ..registro import ErroFerramenta, ferramenta, lista, texto
from . import _comum as c
from . import _hardware as h

# ---------------------------------------------------------------- inventário

def _cpu() -> dict:
    info = c.ler("/proc/cpuinfo") or ""
    modelo = next((l.split(":", 1)[1].strip() for l in info.splitlines() if l.startswith("model name")), None)
    flags = next((l.split(":", 1)[1].split() for l in info.splitlines() if l.startswith("flags")), [])
    mhz = c.ler_int("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq")
    return {"modelo": modelo, "threads": os.cpu_count(), "max_mhz": round(mhz / 1000) if mhz else None,
            "avx": "avx" in flags, "avx2": "avx2" in flags, "avx512": "avx512f" in flags,
            "virtualizacao": ("vmx" in flags) or ("svm" in flags)}


def _gpus(ctx) -> list[dict]:
    nomes = {}
    r = ctx.rodar(["lspci", "-mm", "-nn"], timeout=10)
    for linha in r.out.splitlines():
        m = re.match(r'^(\S+) "([^"]*)" "([^"]*)" "([^"]*)"', linha)
        if m and re.search(r"\[03[0-9a-f]{2}\]", m.group(2)):
            nomes[m.group(1)] = f"{m.group(3)} {m.group(4)}"
    gpus = []
    for d in sorted(glob.glob("/sys/bus/pci/devices/*")):
        classe = (c.ler(os.path.join(d, "class"), 20) or "").strip()
        if not classe.startswith("0x03"):
            continue
        end = os.path.basename(d)
        drv = os.path.basename(os.path.realpath(os.path.join(d, "driver"))) if os.path.exists(os.path.join(d, "driver")) else None
        gpus.append({"pci": end, "nome": nomes.get(end[5:] if end.count(":") == 2 else end) or nomes.get(end),
                     "fabricante_id": (c.ler(os.path.join(d, "vendor"), 20) or "").strip(),
                     "dispositivo_id": (c.ler(os.path.join(d, "device"), 20) or "").strip(), "driver": drv})
    return gpus


def _opengl(ctx) -> dict | None:
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return None
    r = ctx.rodar(["glxinfo", "-B"], timeout=15)
    if not r.ok:
        return None
    d = c.chave_valor(r.out, ":")
    return {"renderizador": d.get("OpenGL renderer string"), "versao_core": d.get("OpenGL core profile version string"),
            "versao": d.get("OpenGL version string"), "aceleracao": d.get("Accelerated")}


def _discos(ctx) -> list[dict]:
    r = ctx.rodar(["lsblk", "-J", "-b", "-o", "NAME,PATH,SIZE,TYPE,MODEL,ROTA,TRAN,FSTYPE,MOUNTPOINTS"], timeout=15)
    try:
        devs = json.loads(r.out).get("blockdevices", []) if r.ok else []
    except ValueError:
        devs = []
    saida = []
    for d in devs:
        if d.get("type") != "disk" or str(d.get("name", "")).startswith(("loop", "zram", "sr", "ram")):
            continue
        partes = [{"nome": p.get("name"), "tamanho_gb": round((p.get("size") or 0) / 2**30, 1), "fs": p.get("fstype"),
                   "montado_em": [m for m in (p.get("mountpoints") or []) if m]} for p in d.get("children", []) or []]
        saida.append({"dispositivo": d.get("path"), "modelo": (d.get("model") or "").strip() or None,
                      "tamanho_gb": round((d.get("size") or 0) / 2**30, 1),
                      "tipo": "HD" if d.get("rota") else ("NVMe" if str(d.get("name", "")).startswith("nvme") else "SSD"),
                      "conexao": d.get("tran"), "particoes": partes})
    return saida


def _usb() -> list[dict]:
    return [{"id": f"{u['vid']}:{u['pid']}", "fabricante": u["fabricante"], "produto": u["produto"], "provavel": h.provavel(u)}
            for u in h.usb().ligados(h.SYS) if not (u["produto"] or "").lower().endswith("host controller")]


def _cameras() -> list[dict]:
    cams = []
    for v in sorted(glob.glob("/sys/class/video4linux/video*")):
        cams.append({"dispositivo": "/dev/" + os.path.basename(v), "nome": (c.ler(os.path.join(v, "name"), 200) or "").strip(),
                     "indice": c.ler_int(os.path.join(v, "index"))})
    return cams


def _memoria() -> dict:
    m = {}
    for linha in (c.ler("/proc/meminfo") or "").splitlines():
        p = linha.split()
        if len(p) >= 2:
            m[p[0].rstrip(":")] = int(p[1]) if p[1].isdigit() else 0
    return {"total_gb": c.gb(m.get("MemTotal", 0)), "swap_gb": c.gb(m.get("SwapTotal", 0)),
            "zram": sorted(os.path.basename(z) for z in glob.glob("/sys/block/zram*"))}


SECOES = ["cpu", "gpu", "memoria", "discos", "usb", "cameras"]


@ferramenta("hw_inventario", "Inventário de hardware",
            "CPU (com AVX2 ou não), GPU e driver, OpenGL (se houver sessão gráfica), RAM, discos, USB e câmeras.",
            "leitura", {"secoes": lista("Partes do inventário (padrão: todas).", texto("Seção.", enum=SECOES), 1, 6)})
def hw_inventario(a, ctx):
    secoes = a.get("secoes") or SECOES
    res = {}
    if "cpu" in secoes:
        res["cpu"] = _cpu()
    if "gpu" in secoes:
        res["gpu"] = _gpus(ctx)
        res["opengl"] = _opengl(ctx)
    if "memoria" in secoes:
        res["memoria"] = _memoria()
    if "discos" in secoes:
        res["discos"] = _discos(ctx)
    if "usb" in secoes:
        res["usb"] = _usb()
    if "cameras" in secoes:
        res["cameras"] = _cameras()
    return res


# ---------------------------------------------------------------- seriais

@ferramenta("hw_serial_listar", "Portas seriais",
            "Portas seriais USB (ttyUSB/ttyACM) com fabricante, modelo provável (Arduino, ESP32, LiDAR…), link fixo "
            "em /dev/serial/by-id, permissão e quem está usando.", "leitura")
def hw_serial_listar(a, ctx):
    lista_ = []
    for p in h.portas():
        u = p.pop("usb")
        lista_.append({**{k: p.pop(k) for k in ("dispositivo", "por_id", "driver")},
                       "usb_id": f"{u['vid']}:{u['pid']}" if u else None, "fabricante": u.get("fabricante"),
                       "produto": u.get("produto"), "serie": u.get("serie"), **p})
    dicas = []
    if any(not p["posso_usar"] for p in lista_):
        dicas.append("sem permissão em alguma porta: o usuário precisa do grupo dialout (gros doctor mostra os grupos)")
    return {"portas": lista_, "total": len(lista_), "dicas": dicas}


# ---------------------------------------------------------------- discos

def _json(texto: str):
    try:
        d = json.loads(texto)
        return d if isinstance(d, dict) else None
    except ValueError:
        return None


def _sem_permissao(dados) -> bool:
    msgs = " ".join(m.get("string", "") for m in ((dados or {}).get("smartctl", {}).get("messages") or []))
    return dados is None or "ermission denied" in msgs or "Operation not permitted" in msgs


def _smart(ctx, dev: str) -> dict:
    args = ["smartctl", "-H", "-A", "-j", dev]
    r = ctx.rodar(args, timeout=30)
    if r.ausente:
        return {"disponivel": False, "motivo": "smartmontools não está instalado"}
    dados = _json(r.out)
    if _sem_permissao(dados):
        r2 = ctx.rodar(args, timeout=30, root=True)          # só leitura
        if r2.sem_senha or r2.ausente:
            return {"disponivel": False,
                    "motivo": "SMART precisa de root, e o sudo do agente pede a senha do dono; no terminal: sudo smartctl -H " + dev}
        dados = _json(r2.out) or dados
    if not dados:
        return {"disponivel": False, "motivo": "smartctl não devolveu dados"}
    ss = dados.get("smart_status") or {}
    attrs = {a.get("id"): a for a in (dados.get("ata_smart_attributes") or {}).get("table", [])}
    nvme = dados.get("nvme_smart_health_information_log") or {}
    def bruto(i):
        a = attrs.get(i)
        return (a.get("raw") or {}).get("value") if a else None
    res = {"disponivel": "passed" in ss, "passou": ss.get("passed"),
           "temperatura_c": (dados.get("temperature") or {}).get("current"),
           "horas_ligado": (dados.get("power_on_time") or {}).get("hours"),
           "setores_realocados": bruto(5), "setores_pendentes": bruto(197), "incorrigiveis": bruto(198)}
    if nvme:
        res.update({"desgaste_pct": nvme.get("percentage_used"), "erros_midia": nvme.get("media_errors"),
                    "desligamentos_inseguros": nvme.get("unsafe_shutdowns")})
    if not res["disponivel"]:
        msgs = [m.get("string") for m in (dados.get("smartctl", {}).get("messages") or [])]
        res["motivo"] = c.cortar(" ".join(m for m in msgs if m) or "disco sem SMART (comum em VM)", 200)
    return res


@ferramenta("hw_disco_saude", "Saúde dos discos",
            "Espaço livre por ponto de montagem, uso do btrfs e SMART (passou?, temperatura, setores ruins, desgaste do NVMe).",
            "leitura", {"dispositivo": texto("Só este disco (ex.: /dev/sda, /dev/nvme0n1).", c.DISCO, maximo=20)})
def hw_disco_saude(a, ctx):
    discos = [d["dispositivo"] for d in _discos(ctx)]
    if a.get("dispositivo"):
        if a["dispositivo"] not in discos:
            raise ErroFerramenta(f"{a['dispositivo']} não é um disco desta máquina (vistos: {', '.join(discos) or 'nenhum'})")
        discos = [a["dispositivo"]]
    espaco, vistos = [], set()
    for linha in (c.ler("/proc/self/mounts") or "").splitlines():
        p = linha.split()
        if len(p) < 3 or p[2] not in ("ext4", "btrfs", "xfs", "vfat", "f2fs", "exfat", "ntfs3") or p[0] in vistos:
            continue
        vistos.add(p[0])
        try:
            st = os.statvfs(p[1])
        except OSError:
            continue
        total = st.f_blocks * st.f_frsize
        livre = st.f_bavail * st.f_frsize
        espaco.append({"ponto": p[1], "fs": p[2], "total_gb": round(total / 2**30, 1), "livre_gb": round(livre / 2**30, 1),
                       "uso_pct": round(100 * (1 - livre / total), 1) if total else None})
    btrfs = None
    if any(e["fs"] == "btrfs" and e["ponto"] == "/" for e in espaco):
        r = ctx.rodar(["btrfs", "filesystem", "df", "-b", "/"], timeout=15)
        if r.ok:
            btrfs = {}
            for l in r.out.splitlines():
                m = re.match(r"^(\w+), \w+: total=(\d+), used=(\d+)", l.strip())
                if m:
                    btrfs[m.group(1).lower()] = {"total_gb": round(int(m.group(2)) / 2**30, 2),
                                                 "usado_gb": round(int(m.group(3)) / 2**30, 2)}
    alertas = [f"{e['ponto']} com {e['livre_gb']} GB livres" for e in espaco if e["ponto"] == "/" and e["livre_gb"] < 5]
    smart = {d: _smart(ctx, d) for d in discos}
    alertas += [f"{d}: SMART reprovou" for d, s in smart.items() if s.get("passou") is False]
    alertas += [f"{d}: {s['setores_realocados']} setores realocados" for d, s in smart.items() if (s.get("setores_realocados") or 0) > 0]
    return {"espaco": espaco, "btrfs": btrfs, "smart": smart, "alertas": alertas}
