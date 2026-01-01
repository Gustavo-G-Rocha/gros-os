#!/usr/bin/env python3
"""Ajudante do `gros sim --meta` e do `gros bench` (começa com _ : não é subcomando do gros).

Roda com o Python do ROS (precisa de rclpy e nav2_simple_commander, que vêm com o Nav2):
põe a pose inicial, espera o Nav2 ficar ativo, manda as metas em sequência e mede o fator de tempo
real pelo /clock. Escreve um JSON com tudo em --saida. Mensagens para o usuário no stdout, em pt-BR;
o log do ROS vai para o stderr (o gros guarda em arquivo).

Código de saída: 0 = todas as metas chegaram · 1 = alguma não chegou · 4 = o Nav2 não ficou ativo a tempo.
"""
import argparse
import json
import math
import signal
import sys
import time

NAV2_NAO_ATIVO = 4


def argumentos(argv=None):
    ap = argparse.ArgumentParser(prog="_nav_metas.py")
    ap.add_argument("--pose0", nargs=3, type=float, metavar=("X", "Y", "YAW"), default=(0.0, 0.0, 0.0))
    ap.add_argument("--metas", default="", help="x,y[,yaw];x,y[,yaw]…  (frame map); vazio = só pose inicial")
    ap.add_argument("--repetir", action="store_true", help="repete a sequência até acabar o --tempo-total")
    ap.add_argument("--tempo-total", type=float, default=300.0, help="prazo total, em segundos de relógio")
    ap.add_argument("--prazo-nav2", type=float, default=240.0)
    ap.add_argument("--prazo-meta", type=float, default=180.0)
    ap.add_argument("--localizador", choices=("amcl", "loopback"), default="amcl")
    ap.add_argument("--t0", type=float, default=None, help="início da simulação (epoch), para os tempos")
    ap.add_argument("--saida", default=None)
    ap.add_argument("--marca", default=None, help="arquivo criado quando o Nav2 fica ativo")
    ap.add_argument("--contar-apos-nav2", action="store_true", help="o --tempo-total começa quando o Nav2 fica ativo")
    return ap.parse_args(argv)


def dizer(msg):
    print(f"gros: {msg}", flush=True)


def exigir_ativo(ativo, no, prazo):
    """Espera o nó ficar ativo; a mensagem traz o prazo que valeu (o --tempo pode encurtar o --prazo-nav2)."""
    if not ativo(no, prazo):
        raise TimeoutError(f"{no} não ficou ativo em {max(prazo, 0):.0f} s")


def main(argv=None):
    a = argumentos(argv)
    inicio = time.time()
    t0 = a.t0 or inicio
    metas = []
    for parte in filter(None, (p.strip() for p in a.metas.split(";"))):
        n = [float(v) for v in parte.split(",")]
        metas.append((n[0], n[1], n[2] if len(n) > 2 else 0.0))
    res = {"metas": [], "nav2_ativo_s": None, "primeira_meta_aceita_s": None, "relogio": {},
           "fator_tempo_real": None, "erro": None}

    def gravar():
        if a.saida:
            with open(a.saida, "w", encoding="utf-8") as f:
                json.dump(res, f, ensure_ascii=False, indent=2)

    parar = {"agora": False}

    def ao_sinal(*_):
        parar["agora"] = True
    signal.signal(signal.SIGTERM, ao_sinal)
    signal.signal(signal.SIGINT, ao_sinal)

    import rclpy
    from geometry_msgs.msg import PoseStamped, PoseWithCovarianceStamped
    from lifecycle_msgs.srv import GetState
    from nav2_simple_commander.robot_navigator import BasicNavigator, TaskResult
    from nav_msgs.msg import Odometry
    from rclpy.qos import QoSProfile, ReliabilityPolicy
    from rosgraph_msgs.msg import Clock

    from rclpy.signals import SignalHandlerOptions
    # sem os tratadores de sinal do rclpy: o SIGINT/SIGTERM do gros encerra com o JSON gravado
    rclpy.init(args=["--ros-args", "--log-level", "warn"], signal_handler_options=SignalHandlerOptions.NO)
    nav = BasicNavigator(node_name="gros_metas")
    relogio = []                                         # (parede, sim) amostrados do /clock
    ultimo = {"parede": 0.0}

    def no_clock(msg):
        agora = time.time()
        if agora - ultimo["parede"] >= 0.5:
            ultimo["parede"] = agora
            relogio.append((agora, msg.clock.sec + msg.clock.nanosec * 1e-9))
    nav.create_subscription(Clock, "/clock", no_clock, QoSProfile(depth=10, reliability=ReliabilityPolicy.BEST_EFFORT))
    odom = {"n": 0}
    nav.create_subscription(Odometry, "odom", lambda _m: odom.__setitem__("n", odom["n"] + 1),
                            QoSProfile(depth=5, reliability=ReliabilityPolicy.BEST_EFFORT))
    pub_ini = nav.create_publisher(PoseWithCovarianceStamped, "initialpose", 10)

    relogio_metas = {"inicio": inicio}

    def restante():
        return a.tempo_total - (time.time() - relogio_metas["inicio"])

    def girar(seg):
        fim = time.time() + seg
        while time.time() < fim and not parar["agora"]:
            rclpy.spin_once(nav, timeout_sec=min(0.1, max(0.0, fim - time.time())))

    def ativo(no, prazo):
        cli = nav.create_client(GetState, f"/{no}/get_state")
        fim = time.time() + prazo
        while time.time() < fim and not parar["agora"]:
            if cli.wait_for_service(timeout_sec=1.0):
                fut = cli.call_async(GetState.Request())
                rclpy.spin_until_future_complete(nav, fut, timeout_sec=2.0)
                r = fut.result()
                if r is not None and r.current_state.label == "active":
                    return True
            girar(0.5)
        return False

    def pose(x, y, yaw):
        p = PoseStamped()
        p.header.frame_id = "map"                       # carimbo zero = "o mais recente" no TF
        p.pose.position.x, p.pose.position.y = x, y
        p.pose.orientation.z, p.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
        return p

    def publicar_pose_inicial():
        m = PoseWithCovarianceStamped()
        m.header.frame_id = "map"
        m.pose.pose = pose(*a.pose0).pose
        m.pose.covariance[0] = m.pose.covariance[7] = 0.25
        m.pose.covariance[35] = 0.068
        pub_ini.publish(m)

    def cancelar():
        """cancelTask() do BasicNavigator espera para sempre; aqui com prazo."""
        if nav.goal_handle is None:
            return
        try:
            fut = nav.goal_handle.cancel_goal_async()
            rclpy.spin_until_future_complete(nav, fut, timeout_sec=5.0)
            if nav.result_future is not None:
                rclpy.spin_until_future_complete(nav, nav.result_future, timeout_sec=5.0)
        except Exception:  # noqa: BLE001
            pass

    codigo = 0
    try:
        # 1. localizador ativo e pose inicial aceita
        no_loc = "amcl" if a.localizador == "amcl" else "loopback_simulator"
        prazo_espera = a.prazo_nav2 if a.contar_apos_nav2 else min(a.prazo_nav2, restante())
        exigir_ativo(ativo, no_loc, prazo_espera)
        fim = time.time() + 30
        while time.time() < fim and not parar["agora"]:
            publicar_pose_inicial()
            girar(1.0)
            if a.localizador == "amcl" and nav.initial_pose_received:
                break
            if a.localizador == "loopback" and odom["n"] > 0:
                break
        # 2. navegador ativo
        prazo_espera = a.prazo_nav2 if a.contar_apos_nav2 else max(1.0, min(a.prazo_nav2, restante()))
        exigir_ativo(ativo, "bt_navigator", prazo_espera)
        res["nav2_ativo_s"] = round(time.time() - t0, 2)
        if a.contar_apos_nav2:
            relogio_metas["inicio"] = time.time()
        if a.marca:
            open(a.marca, "w").close()
        dizer(f"Nav2 ativo ({res['nav2_ativo_s']:.0f} s desde o início)")
        if not nav.nav_to_pose_client.wait_for_server(timeout_sec=30):
            raise TimeoutError("servidor da ação navigate_to_pose não apareceu")

        # 3. metas
        janela = None                                    # início da medição do fator de tempo real
        i = 0
        while metas and not parar["agora"] and restante() > 5:
            if i >= len(metas):
                if not a.repetir:
                    break
                i = 0
            x, y, yaw = metas[i]
            n = len(res["metas"]) + 1
            item = {"n": n, "x": x, "y": y, "resultado": None, "aceita_s": None, "duracao_s": None}
            res["metas"].append(item)
            t_envio = time.time()
            tarefa = nav.goToPose(pose(x, y, yaw))
            if tarefa is None:
                item["resultado"] = "REJEITADA"
                dizer(f"meta {n} ({x:.2f}, {y:.2f}): REJEITADA pelo Nav2")
                codigo = 1
                i += 1
                girar(1.0)
                continue
            item["aceita_s"] = round(time.time() - t0, 2)
            if res["primeira_meta_aceita_s"] is None:
                res["primeira_meta_aceita_s"] = item["aceita_s"]
                janela = (time.time(), len(relogio))
            dizer(f"meta {n} ({x:.2f}, {y:.2f}): aceita, indo…")
            # prazo da meta contado do envio; se o que acabou foi o tempo total (bench), é INTERROMPIDA, não falha
            fim_total = relogio_metas["inicio"] + a.tempo_total
            limite = min(t_envio + a.prazo_meta, fim_total)
            while not nav.isTaskComplete(task=tarefa):
                if parar["agora"] or time.time() > limite:
                    cancelar()
                    item["resultado"] = "INTERROMPIDA" if parar["agora"] or (a.repetir and limite >= fim_total) else "PRAZO"
                    break
            item["duracao_s"] = round(time.time() - t_envio, 2)
            if item["resultado"] is None:
                r = nav.getResult()
                item["resultado"] = {TaskResult.SUCCEEDED: "CHEGOU", TaskResult.FAILED: "FALHOU",
                                     TaskResult.CANCELED: "CANCELADA"}.get(r, "DESCONHECIDO")
                if r != TaskResult.SUCCEEDED:
                    item["erro"] = list(nav.getTaskError())
            if item["resultado"] == "INTERROMPIDA" and a.repetir:
                dizer(f"meta {n}: interrompida no fim do tempo ({item['duracao_s']:.0f} s)")
                break
            if item["resultado"] != "CHEGOU":
                codigo = 1
            dizer(f"meta {n} ({x:.2f}, {y:.2f}): {item['resultado']} em {item['duracao_s']:.1f} s")
            gravar()                                     # parcial: se o gros precisar matar, o JSON já está lá
            i += 1
        if janela:
            pontos = relogio[janela[1]:]
            if len(pontos) >= 2 and pontos[-1][0] - pontos[0][0] > 2:
                res["fator_tempo_real"] = round((pontos[-1][1] - pontos[0][1]) / (pontos[-1][0] - pontos[0][0]), 3)
                res["relogio"] = {"parede_s": round(pontos[-1][0] - pontos[0][0], 1),
                                  "sim_s": round(pontos[-1][1] - pontos[0][1], 1), "amostras": len(pontos)}
        if metas and not res["metas"]:
            codigo = 1
    except TimeoutError as e:
        if parar["agora"]:
            res["erro"] = "interrompido"
            codigo = 1
        else:
            res["erro"] = str(e)
            dizer(f"ERRO: {e}")
            codigo = NAV2_NAO_ATIVO
    finally:
        gravar()
        try:
            nav.destroy_node()
            rclpy.try_shutdown()
        except Exception:  # noqa: BLE001
            pass
    return codigo


if __name__ == "__main__":
    sys.exit(main())
