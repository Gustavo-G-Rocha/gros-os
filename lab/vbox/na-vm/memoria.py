#!/usr/bin/env python3
"""Falta de memória DENTRO da VM de teste, para o caso-memoria.py (que traz e chama).

    memoria.py estado                       # quem protege, e se o wrapper do colcon (k20) está instalado
    memoria.py comer GB                     # o programa guloso: roda no Konsole, como o usuário
    memoria.py vigiar USUARIO ligar NOME | desligar NOME
    memoria.py preparar USUARIO             # baixa o navigation2 na versão instalada

O vigia anota a cada 2 s, de dentro: com a máquina sem RAM, quem pergunta pela serial pode ficar sem resposta.
"""
import json
import os
import pwd
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from desktop import AQUI, pid_de, rodar  # noqa: E402

VIGIADOS = ("plasmashell", "kwin_wayland", "Xwayland", "sddm")
# a mesma lista do k20: o maior pico de RAM do Nav2 (MPPI) e o que ele precisa
PACOTES = ("nav2_costmap_2d", "nav2_controller", "nav2_planner", "nav2_mppi_controller")
WRAPPER_COLCON = "/usr/lib/gros/ros/bin/colcon"
DOUTOR_MEMORIA = "/usr/lib/gros/cli/doctor_memoria.py"


def meminfo():
    with open("/proc/meminfo") as f:
        d = {k: int(v) // 1024 for k, v in re.findall(r"^(\w+):\s+(\d+)", f.read(), re.M)}
    return {"livre_mb": d["MemAvailable"], "swap_mb": d["SwapTotal"] - d["SwapFree"]}


def estado():
    ativos = [s for s in ("systemd-oomd", "earlyoom") if rodar(["systemctl", "is-active", s])[0] == 0]
    return {"protetor": ativos, "k23": os.path.exists(DOUTOR_MEMORIA), "k20": os.path.exists(WRAPPER_COLCON)}


def comer(gb):
    """Pede e usa a memória aos poucos, com dados que o zram não consegue comprimir."""
    guardado, total = [], int(float(gb) * 1024)
    for mb in range(0, total, 64):
        guardado.append(os.urandom(64 << 20))
        print(f"{mb + 64} MB", flush=True)
    print("CHEGOU AO FIM", flush=True)
    time.sleep(600)


def vigia(usuario, arq):
    uid = pwd.getpwnam(usuario).pw_uid
    with open(arq, "w", buffering=1) as f:
        while True:
            pids = {n: pid_de(n, None if n == "sddm" else uid) for n in VIGIADOS}
            f.write(json.dumps({"t": round(time.monotonic(), 1), "pids": pids, **meminfo()}) + "\n")
            time.sleep(2)


def resumir(linhas):
    """Do diário do vigia: quais programas da sessão trocaram de PID (ou sumiram), menor RAM livre, maior swap."""
    if not linhas:
        return {"amostras": 0, "trocaram": ["sem amostras"], "livre_min_mb": 0, "swap_max_mb": 0, "maior_buraco_s": 0}
    primeiro = linhas[0]["pids"]
    trocaram = sorted({n for x in linhas for n, p in x["pids"].items() if primeiro[n] and p != primeiro[n]}
                      | {n for n in ("plasmashell", "kwin_wayland") if not primeiro[n]})
    tempos = [x["t"] for x in linhas]
    return {"amostras": len(linhas), "trocaram": trocaram, "pids": primeiro,
            "livre_min_mb": min(x["livre_mb"] for x in linhas), "swap_max_mb": max(x["swap_mb"] for x in linhas),
            "maior_buraco_s": round(max([b - a for a, b in zip(tempos, tempos[1:])] or [0]), 1)}


def vigiar(usuario, fazer, nome):
    unidade, arq = "k38-vigia", f"{AQUI}/vigia-{nome}.jsonl"
    if fazer == "ligar":
        rodar(["systemctl", "stop", unidade])
        # o vigia não pode ser a vítima nem ficar sem CPU
        cod, _, err = rodar(["systemd-run", "--quiet", "--collect", f"--unit={unidade}", "-p", "OOMScoreAdjust=-1000",
                             "-p", "Nice=-10", "-p", "MemorySwapMax=0", "python3", os.path.abspath(__file__), "_vigia", usuario, arq])
        time.sleep(3)
        return {"ok": cod == 0 and os.path.exists(arq), "erro": err.strip()}
    rodar(["systemctl", "stop", unidade])
    with open(arq) as f:
        linhas = [json.loads(x) for x in f if x.endswith("}\n")]
    r = resumir(linhas)
    diario = rodar(["journalctl", "-b", "--no-pager", "-q", "-o", "cat", "--since", f"-{int(linhas[-1]['t'] - linhas[0]['t']) + 60}s"
                    if linhas else "-600s", "-g", r"[Kk]illed|oom-kill|low memory|SIGTERM to process"])[1]
    r["mortes"] = diario.strip().splitlines()[-12:]
    return r


def preparar(usuario):
    """~/k38-ws/src/navigation2 na etiqueta da versão instalada: assim as dependências do sistema servem."""
    versao = rodar(["dpkg-query", "-W", "-f=${Version}", "ros-lyrical-navigation2"])[1]
    etiqueta = re.split(r"[-+~]", versao.split(":")[-1])[0]
    if not etiqueta:
        return {"ok": False, "erro": "ros-lyrical-navigation2 não está instalado"}
    ws = f"{pwd.getpwnam(usuario).pw_dir}/k38-ws"
    cod, out, err = rodar(["runuser", "-u", usuario, "--", "bash", "-c", 'mkdir -p "$1/src" && cd "$1/src" && '
                           'git clone -q --depth 1 -b "$2" https://github.com/ros-navigation/navigation2', "-", ws, etiqueta], 900)
    return {"ok": cod == 0, "erro": (out + err).strip()[-400:], "ws": ws, "versao": etiqueta}


ACOES = {"estado": estado, "vigiar": vigiar, "preparar": preparar}


def main(argv):
    if argv and argv[0] == "comer":
        comer(argv[1])
        return 0
    if argv and argv[0] == "_vigia":
        vigia(argv[1], argv[2])
    if not argv or argv[0] not in ACOES:
        print("uso: memoria.py <comer GB|" + "|".join(ACOES) + "> [argumentos]", file=sys.stderr)
        return 2
    print("@@" + json.dumps(ACOES[argv[0]](*argv[1:]), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
