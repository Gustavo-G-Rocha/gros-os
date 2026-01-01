#!/usr/bin/env python3
"""Limpa os mapas de custo do Nav2 no meio da navegação, no pior momento, para provar que a meta sobrevive (ADR 0009).

    python3 tests/sim_sonda.py --limpar local,global [--prazo S]        (quem chama é o tests/sim-chroot.sh)

Roda ao lado de um `gros sim --meta`, com o mesmo usuário, e usa o ambiente do ROS dele. A limpeza sai no instante em que o
mapa acabou de ser atualizado (o Nav2 publica o contorno do robô a cada atualização): é quando falta um ciclo inteiro para
ele voltar a valer, então o teste não depende de sorte. Quem diz se chegou é o `gros sim`; aqui, saída 0 = houve limpeza com
o robô andando em todos os mapas pedidos, 1 = não houve.
"""
import argparse
import math
import os
import sys
import time

AJUDANTE = "_nav_metas.py"                  # processo do `gros sim --meta` que manda a meta
ANDOU = 0.3                                 # m longe da partida: já está navegando
A_CADA = {"local": 3, "global": 2}          # uma limpeza a cada N atualizações: sobra mapa bom entre uma e outra
MARCA = "GROS_SONDA_PID"


def ajudante():
    """PID do processo que manda a meta, se for deste usuário."""
    for p in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{p}/cmdline", "rb") as f:
                args = f.read().split(b"\0")
            if len(args) > 1 and args[1].endswith(AJUDANTE.encode()) and os.stat(f"/proc/{p}").st_uid == os.getuid():
                return int(p)
        except OSError:
            continue
    return None


def entrar_no_ambiente(prazo):
    """Espera o ajudante aparecer e recomeça este programa com o ambiente dele (domínio, RMW e alcance iguais)."""
    fim = time.time() + prazo
    while time.time() < fim:
        pid = ajudante()
        if pid:
            with open(f"/proc/{pid}/environ", "rb") as f:
                env = dict(i.split(b"=", 1) for i in f.read().split(b"\0") if b"=" in i)
            env[MARCA.encode()] = str(pid).encode()
            os.execve(sys.executable, [sys.executable, *sys.argv], env)
        time.sleep(0.3)
    sys.exit("sonda: o gros sim não mandou meta nenhuma")


def hora_de_limpar(estado, centro, a_cada):
    """Chamada a cada atualização do mapa, com o centro do robô: True na 1ª depois que ele andou e, daí, a cada `a_cada`."""
    partida = estado.setdefault("partida", centro)
    if "n" not in estado and math.dist(centro, partida) < ANDOU:
        return False
    estado["n"] = estado.get("n", -1) + 1
    return estado["n"] % a_cada == 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--limpar", required=True, help="local, global ou local,global")
    ap.add_argument("--prazo", type=float, default=300.0)
    a = ap.parse_args()
    mapas = a.limpar.split(",")
    if not set(mapas) <= set(A_CADA):
        ap.error("--limpar aceita local e global")
    if MARCA not in os.environ:
        entrar_no_ambiente(a.prazo)
    pid = os.environ[MARCA]

    import rclpy
    from geometry_msgs.msg import PolygonStamped
    from nav2_msgs.srv import ClearEntireCostmap
    rclpy.init()
    no = rclpy.create_node("gros_sonda")
    feitas = dict.fromkeys(mapas, 0)
    clientes = {m: no.create_client(ClearEntireCostmap, f"/{m}_costmap/clear_entirely_{m}_costmap") for m in mapas}

    def ao_atualizar(m):
        estado = {}

        def atualizou(msg):
            pts = msg.polygon.points
            centro = sum(p.x for p in pts) / len(pts), sum(p.y for p in pts) / len(pts)
            if hora_de_limpar(estado, centro, A_CADA[m]) and clientes[m].service_is_ready():
                clientes[m].call_async(ClearEntireCostmap.Request()).add_done_callback(
                    lambda f: feitas.__setitem__(m, feitas[m] + (f.exception() is None)))
        return atualizou

    for m in mapas:
        no.create_subscription(PolygonStamped, f"/{m}_costmap/published_footprint", ao_atualizar(m), 1)
    fim = time.time() + a.prazo
    while time.time() < fim and os.path.exists(f"/proc/{pid}"):
        rclpy.spin_once(no, timeout_sec=0.2)
    print("sonda: limpezas com o robô andando: " + ", ".join(f"{m} {n}" for m, n in feitas.items()), flush=True)
    os._exit(0 if all(feitas.values()) else 1)          # sem esperar o ROS desmontar: a simulação já está saindo


if __name__ == "__main__":
    main()
