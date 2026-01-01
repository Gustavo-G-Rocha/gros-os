"""Mede o computador parado: RAM, processos, swap e tempo de boot (plano mestre 7.6 e 7.7; ADR 0026).

É o `gros bench --ocioso`, e roda sozinho num Linux sem GROS, para a linha de base do Kubuntu:

    python3 _ocioso.py [--espera 60] [--saida ARQ] [--nota TEXTO] [--sem-desktop]

Espera até a área de trabalho ter --espera segundos de vida e lê /proc e o systemd. Só biblioteca padrão, e nada do resto
do GROS é importado. Como root, enxerga a memória dos processos de todos os usuários.

Saída: 0 mediu · 1 não há área de trabalho · 6 há simulação ou compilação rodando (nada é gravado).
"""
import argparse
import json
import os
import platform
import re
import subprocess
import sys
import time

FORMATO = 1                      # o do gros bench: os dois JSON se comparam com o mesmo programa
OCUPADA = 6
ESPERA = 60.0                    # s de área de trabalho antes de medir
PROC, SYS = "/proc", "/sys"
QUANTOS = 25                     # processos listados

# quem estraga a medida, pelo nome do programa
OCUPA = re.compile(r"^(gz|gz-sim.*|ros2|rviz2|mvsim.*|component_container.*|colcon|cmake|ninja|make|cc1|cc1plus|rustc|cargo|"
                   r"dpkg|apt|apt-get)$")
# o agente parado não pode ter processo nenhum (plano 7.7)
AGENTE = re.compile(r"^(claude|gros-mcp|gros-agent.*)$")


def ler(caminho):
    try:
        with open(caminho, "rb") as f:
            return f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


# ------------------------------------------------------------------ memória e swap

def memoria():
    """/proc/meminfo em KiB."""
    m = {}
    for linha in ler(f"{PROC}/meminfo").splitlines():
        k, _, v = linha.partition(":")
        if v.split():
            m[k] = int(v.split()[0])
    return m


def ram_em_uso_mb():
    m = memoria()
    return (m.get("MemTotal", 0) - m.get("MemAvailable", 0)) / 1024


def folga_do_kernel():
    """MB das marcas "low" e "high" somadas: o que o kernel mantém livre antes de recuperar memória. O MemAvailable desconta
    essa folga, então vm.watermark_scale_factor alto faz a RAM "em uso" subir sem programa nenhum ter crescido."""
    marcas = re.findall(r"^\s+(low|high)\s+(\d+)\b", ler(f"{PROC}/zoneinfo"), re.M)
    pagina = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096
    return {f"{m}_mb": round(sum(int(n) for k, n in marcas if k == m) * pagina / 2**20, 1) for m in ("low", "high")}


def swap_em_uso():
    """(MB em zram, MB em disco). Zram é RAM comprimida: só o do disco quer dizer que faltou memória."""
    zram = disco = 0
    for linha in ler(f"{PROC}/swaps").splitlines()[1:]:
        c = linha.split()
        if len(c) >= 4 and c[3].isdigit():
            if os.path.basename(c[0]).startswith("zram"):
                zram += int(c[3])
            else:
                disco += int(c[3])
    return zram / 1024, disco / 1024


def zram():
    disps = []
    for d in sorted(os.listdir(f"{SYS}/block")) if os.path.isdir(f"{SYS}/block") else []:
        if d.startswith("zram"):
            try:
                c = [int(x) for x in ler(f"{SYS}/block/{d}/mm_stat").split()]
                tam = int(ler(f"{SYS}/block/{d}/disksize"))
                disps.append({"dispositivo": d, "tamanho_mb": round(tam / 2**20), "dados_mb": round(c[0] / 2**20, 1),
                              "comprimido_mb": round(c[1] / 2**20, 1), "memoria_usada_mb": round(c[2] / 2**20, 1)})
            except (ValueError, IndexError):
                pass
    return {"ativo": any(d["tamanho_mb"] > 0 for d in disps), "dispositivos": disps}


# ------------------------------------------------------------------ processos

def unidade(cgroup):
    """A unidade do systemd mais de dentro, do /proc/PID/cgroup."""
    partes = [p for p in cgroup.strip().split("/") if p.endswith((".service", ".scope", ".socket"))]
    return partes[-1].replace("\\x2d", "-") if partes else None


def nomes(cmdline, comm):
    """Por quais nomes o programa atende: o executável e, se ele é um interpretador, também o script."""
    if not cmdline:
        return [comm]
    n = [os.path.basename(cmdline[0])]
    if re.match(r"(python|ruby|node|perl|bash$|sh$)", n[0]) and "-c" not in cmdline[1:3]:
        script = next((c for c in cmdline[1:] if not c.startswith("-")), None)
        if script:
            n.append(os.path.basename(script))
    return n


def processos():
    """Um dict por processo de usuário (thread do kernel não conta), sem este aqui."""
    lista = []
    for d in os.listdir(PROC):
        if not d.isdigit() or int(d) == os.getpid():
            continue
        stat = ler(f"{PROC}/{d}/stat")
        cmdline = [c for c in ler(f"{PROC}/{d}/cmdline").split("\0") if c]
        if not cmdline or ")" not in stat:           # já morreu, ou é do kernel
            continue
        campos = stat.rsplit(")", 1)[1].split()
        m = re.search(r"^Pss:\s+(\d+)", ler(f"{PROC}/{d}/smaps_rollup"), re.M)
        rss = int(campos[21]) * 4096
        lista.append({"pid": int(d), "nomes": nomes(cmdline, stat[stat.index("(") + 1:stat.rindex(")")]),
                      "unidade": unidade(ler(f"{PROC}/{d}/cgroup")), "inicio_s": int(campos[19]) / 100,
                      "mb": (int(m.group(1)) / 1024 if m else rss / 2**20), "pss": bool(m)})
    return lista


def maiores(lista, quantos=QUANTOS):
    """Os que mais ocupam, somando os de mesmo nome e unidade. "pss": false = de outro usuário: aí o número é o RSS."""
    soma = {}
    for p in lista:
        g = soma.setdefault((p["nomes"][-1], p["unidade"]), {"nome": p["nomes"][-1], "unidade": p["unidade"], "pids": 0,
                                                              "mb": 0.0, "pss": True})
        g["pids"] += 1
        g["mb"] += p["mb"]
        g["pss"] = g["pss"] and p["pss"]
    return [dict(g, mb=round(g["mb"], 1)) for g in sorted(soma.values(), key=lambda g: -g["mb"])[:quantos]]


def ocupando(lista):
    return sorted({n for p in lista for n in p["nomes"] if OCUPA.match(n)})


def do_agente(lista):
    return sorted({p["nomes"][-1] for p in lista
                   if any(AGENTE.match(n) for n in p["nomes"]) or (p["unidade"] or "").startswith("gros-agent")})


# ------------------------------------------------------------------ boot

UNIDADES = {"y": 31557600, "month": 2629800, "w": 604800, "d": 86400, "h": 3600, "min": 60, "s": 1, "ms": 1e-3, "us": 1e-6}
DURACAO = r"(?:\d+(?:\.\d+)?(?:month|min|ms|us|y|w|d|h|s)\s*)+"


def segundos(texto):
    """'1min 5.123s' → 65.123 (o formato de tempo do systemd). None se não for um tempo."""
    texto = texto.strip()
    if not re.fullmatch(DURACAO, texto):
        return None
    return round(sum(float(n) * UNIDADES[u] for n, u in re.findall(r"(\d+(?:\.\d+)?)(month|min|ms|us|y|w|d|h|s)", texto)), 3)


def ler_boot(texto):
    """A saída do `systemd-analyze time` em segundos por etapa. O que ela não diz (firmware, em BIOS) fica null."""
    texto = " ".join(texto.split())
    etapas = {nome: segundos(t) for t, nome in re.findall(rf"({DURACAO})\((\w+)\)", texto)}
    total = re.search(rf"= ({DURACAO})", texto)
    alvo = re.search(rf"graphical\.target reached after ({DURACAO})", texto)
    return {"systemd_analyze": texto or None, "firmware_s": etapas.get("firmware"), "carregador_s": etapas.get("loader"),
            "kernel_s": etapas.get("kernel"), "initrd_s": etapas.get("initrd"), "usuario_s": etapas.get("userspace"),
            "total_s": segundos(total.group(1)) if total else None,
            "ate_o_alvo_s": segundos(alvo.group(1)) if alvo else None}


def boot(plasma=None):
    """plasma: o segundo em que o plasmashell nasceu, contado do início do kernel."""
    try:
        r = subprocess.run(["systemd-analyze", "time"], capture_output=True, text=True, timeout=10,
                           env={**os.environ, "LC_ALL": "C"})
        texto = r.stdout or r.stderr[:300]           # "Bootup is not yet finished": o motivo fica no JSON
    except (OSError, subprocess.TimeoutExpired):
        texto = ""
    b = ler_boot(texto)
    # vale como "ligar até a área de trabalho" só com login automático: senão conta o tempo de alguém digitar a senha
    b["ate_o_plasma_s"] = None if plasma is None else round((b["firmware_s"] or 0) + (b["carregador_s"] or 0) + plasma, 1)
    return b


# ------------------------------------------------------------------ onde se mediu

def sessao(lista):
    """'plasma wayland', do ambiente do plasmashell (só dá para ler o do próprio usuário, ou como root)."""
    p = next((p for p in lista if p["nomes"][0] == "plasmashell"), None)
    if p is None:
        return "sem área de trabalho"
    m = re.search(r"(?:^|\0)XDG_SESSION_TYPE=(\w+)", ler(f"{PROC}/{p['pid']}/environ"))
    return f"plasma {m.group(1)}" if m else "plasma"


def edicao(raiz="/"):
    info = os.path.join(raiz, "var/lib/dpkg/info")
    return next((e for e in ("full", "lite") if os.path.exists(os.path.join(info, f"gros-{e}.list"))), None)


def maquina():
    cpu = ler(f"{PROC}/cpuinfo")
    modelo = re.search(r"^model name\s*:\s*(.+)$", cpu, re.M)
    flags = re.search(r"^flags\s*:\s*(.+)$", cpu, re.M)
    flags = set(flags.group(1).split()) if flags else set()
    try:
        virt = subprocess.run(["systemd-detect-virt"], capture_output=True, text=True, timeout=5).stdout.strip() or None
    except (OSError, subprocess.TimeoutExpired):
        virt = None
    dri = f"{os.sep}dev/dri"
    return {"cpu": modelo.group(1).strip() if modelo else "?", "threads": os.cpu_count(),
            "ram_total_mb": round(memoria().get("MemTotal", 0) / 1024),
            "avx": "avx" in flags, "avx2": "avx2" in flags, "fma": "fma" in flags, "virtualizacao": virt,
            "render_dri": sorted(f"{dri}/{d}" for d in os.listdir(dri) if d.startswith("renderD")) if os.path.isdir(dri) else [],
            "kernel": platform.release()}


def sistema():
    m = re.search(r'^PRETTY_NAME="?([^"\n]+)', ler("/etc/os-release"), re.M)
    return m.group(1) if m else "?"


# ------------------------------------------------------------------ medir

class NaoDa(Exception):
    def __init__(self, msg, codigo):
        super().__init__(msg)
        self.codigo = codigo


def vida_do_plasma(lista):
    """Há quantos segundos o plasmashell nasceu, e em que segundo do boot. (None, None) se não há."""
    nasceu = [p["inicio_s"] for p in lista if p["nomes"][0] == "plasmashell"]
    ligado = ler(f"{PROC}/uptime").split()
    return (float(ligado[0]) - min(nasceu), min(nasceu)) if nasceu and ligado else (None, None)


def recusar_se_ocupada(lista):
    quem = ocupando(lista)
    if quem:
        raise NaoDa(f"a máquina não está parada ({', '.join(quem)} rodando): feche e tente de novo", OCUPADA)


def medir(espera=ESPERA, sem_desktop=False, contexto=None, nota="", dorme=time.sleep):
    """O JSON da medida. contexto: o que só o gros sabe (modo, perfil de boot…) e entra no cenário."""
    vivo, nasceu = vida_do_plasma(processos())
    if vivo is None and not sem_desktop:
        raise NaoDa("não há área de trabalho aberta (plasmashell): entre na sessão e tente de novo", 1)
    recusar_se_ocupada(processos())
    if vivo is not None and vivo < espera:
        dorme(espera - vivo)
    amostras = []
    for _ in range(5):
        amostras.append(ram_em_uso_mb())
        dorme(1)
    lista = processos()
    recusar_se_ocupada(lista)                       # começou enquanto se esperava
    na_zram, no_disco = swap_em_uso()
    m = memoria()
    agente = do_agente(lista)
    return {
        "formato": FORMATO, "tipo": "ocioso", "data": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "maquina": maquina(),
        "cenario": {"tipo": "ocioso", "sistema": sistema(), "edicao": edicao(), "sessao": sessao(lista),
                    "espera_s": espera, **(contexto or {})},
        "resultados": {
            "ram_ociosa_mb": round(sorted(amostras)[2]),
            "ram_disponivel_mb": round(m.get("MemAvailable", 0) / 1024),
            "folga_do_kernel": folga_do_kernel(),
            "plasma_ha_s": round(vida_do_plasma(lista)[0] or 0) if vivo is not None else None,
            "carga": float((ler(f"{PROC}/loadavg").split() or ["0"])[0]),
            "swap_disco_mb": round(no_disco, 1), "zram_mb": round(na_zram, 1), "zram": zram(),
            "agente_processos": len(agente), "agente": agente,
            "processos_total": len(lista), "maiores": maiores(lista),
            "boot": boot(nasceu),
        },
        "nota": nota,
    }


def gravar(dados, arq):
    os.makedirs(os.path.dirname(os.path.abspath(arq)), exist_ok=True)
    with open(arq, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)
        f.write("\n")


def resumo(dados):
    r = dados["resultados"]
    b = r["boot"]
    seg = lambda v: "—" if v is None else f"{v:.0f} s"  # noqa: E731
    linhas = [f"RAM parada: {r['ram_ociosa_mb']} MB · swap em disco {r['swap_disco_mb']:.0f} MB · zram {r['zram_mb']:.0f} MB · "
              f"processos do agente {r['agente_processos']} · do boot à área de trabalho {seg(b['ate_o_plasma_s'])}"]
    linhas += [f"  {p['mb']:7.1f} MB{'' if p['pss'] else ' (RSS)'}  {p['nome']}  {p['unidade'] or ''}" for p in r["maiores"][:10]]
    return "\n".join(linhas)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--espera", type=float, default=ESPERA, metavar="S")
    ap.add_argument("--saida", metavar="ARQ")
    ap.add_argument("--nota", default="")
    ap.add_argument("--sem-desktop", action="store_true", help="mede mesmo sem área de trabalho (servidor, contêiner)")
    a = ap.parse_args()
    try:
        dados = medir(a.espera, a.sem_desktop, nota=a.nota)
    except NaoDa as e:
        print(f"ocioso: {e}", file=sys.stderr)
        return e.codigo
    print(resumo(dados))
    if a.saida:
        gravar(dados, a.saida)
        print(f"JSON em {a.saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
