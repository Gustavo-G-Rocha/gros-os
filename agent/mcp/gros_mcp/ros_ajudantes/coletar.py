#!/usr/bin/python3 -I
"""Escuta o ROS por alguns segundos e conta o que viu, sem julgar: quem julga é o ferramentas/ros_diagnostico.py.

    python3 coletar.py '{"segundos": 6}'            tudo: nós, QoS, relógio, frequências, costmaps, ciclo de vida e TF
    python3 coletar.py '{"segundos": 6, "so_tf": true}'

Só lê: assina tópicos e pergunta estado e parâmetro. Roda com o Python do ROS e devolve um JSON numa linha.
"""
from __future__ import annotations

import json
import os
import statistics
import sys
import time

# o -I ignora o PYTHONPATH: o do ROS entra aqui, no fim. O da sessão já ficou de fora (ferramentas/_ros.py)
sys.path += [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if os.path.isabs(p)]

INICIO = time.monotonic()
PRAZO_S = 26.0                       # do começo ao fim: com a CPU disputada, só carregar o rclpy leva uns 8 s
# espera os nós aparecerem: no mínimo, e no máximo se a lista não para de crescer ou se ainda não veio ninguém. O Fast DDS repete
# o anúncio de cada processo a cada 3 s, e quem perdeu o primeiro só aparece no seguinte (medido: até 3,8 s)
DESCOBERTA_S = (4.5, 7.5)
SERVICOS_S = 5.0                     # a mais, para quem demora a responder
SCAN, ODOM, MAPA = "sensor_msgs/msg/LaserScan", "nav_msgs/msg/Odometry", "nav_msgs/msg/OccupancyGrid"
VELOCIDADE = ("geometry_msgs/msg/Twist", "geometry_msgs/msg/TwistStamped")
VIDA = "lifecycle_msgs/srv/GetState"


def segundos(t) -> float:
    return t.sec + t.nanosec * 1e-9


def ritmo(tempos: list[float]) -> dict:
    d = {"n": len(tempos)}
    if len(tempos) > 1 and tempos[-1] > tempos[0]:
        d["hz"] = round((len(tempos) - 1) / (tempos[-1] - tempos[0]), 2)
        d["maior_buraco_s"] = round(max(b - a for a, b in zip(tempos, tempos[1:])), 2)
    return d


class Coleta:
    def __init__(self, a: dict):
        import rclpy
        from rclpy.executors import SingleThreadedExecutor
        self.a, self.rclpy = a, rclpy
        rclpy.init(args=["--ros-args", "--log-level", "error"])
        self.no = rclpy.create_node(f"gros_diagnostico_{os.getpid()}", start_parameter_services=False, enable_rosout=False)
        self.eu = self.no.get_fully_qualified_name()
        self.executor = SingleThreadedExecutor()
        self.executor.add_node(self.no)
        self.tempos: dict[str, list[float]] = {}         # tópico -> quando chegou cada mensagem
        self.quadros: dict[str, list] = {}               # tópico -> frame_id (e child_frame_id) da primeira
        self.relogio: list[tuple[float, float]] = []     # (parede, simulado)
        self.tf: dict[tuple[str, str, bool], dict] = {}

    def girar(self, ate: float) -> None:
        self.executor.spin_once(timeout_sec=max(0.0, min(0.1, ate - time.monotonic())))

    def descobrir(self) -> None:
        inicio = mudou = time.monotonic()
        antes = 0
        while (agora := time.monotonic()) < inicio + DESCOBERTA_S[1]:
            self.girar(agora + 0.1)
            nos = len(self.no.get_node_names())
            n = nos + len(self.no.get_topic_names_and_types())
            if n != antes:
                antes, mudou = n, agora
            elif nos > 1 and agora > inicio + DESCOBERTA_S[0] and agora > mudou + 1:      # o primeiro somos nós
                return

    # -------------------------------------------------- assinaturas

    def assinar(self, tipo, topico: str, ao_chegar, guardado: bool = False, fundo: int = 50, cru: bool = False) -> None:
        """BEST_EFFORT e VOLATILE casam com qualquer publicador; `guardado` é para o que foi publicado antes de chegarmos."""
        from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
        qos = QoSProfile(depth=fundo, reliability=ReliabilityPolicy.RELIABLE if guardado else ReliabilityPolicy.BEST_EFFORT,
                         durability=DurabilityPolicy.TRANSIENT_LOCAL if guardado else DurabilityPolicy.VOLATILE)
        self.no.create_subscription(tipo, topico, ao_chegar, qos, raw=cru)

    def contar(self, topico: str, tipo, com_quadro: bool = False, guardado: bool = False) -> None:
        tempos = self.tempos.setdefault(topico, [])

        def chegou(m):
            tempos.append(time.monotonic())
            if com_quadro and topico not in self.quadros:
                self.quadros[topico] = [m.header.frame_id, getattr(m, "child_frame_id", "")]
        self.assinar(tipo, topico, chegou, guardado, 1 if guardado else 50, cru=not com_quadro)

    def assinar_tf(self) -> None:
        from rosgraph_msgs.msg import Clock
        from tf2_msgs.msg import TFMessage

        mensagens = self.tempos.setdefault("/tf", [])

        def tf(fixo):
            def chegou(m):
                if not fixo:
                    mensagens.append(time.monotonic())
                parede, simulado = time.time(), self.relogio[-1][1] if self.relogio else None
                for t in m.transforms:
                    v = self.tf.setdefault((t.header.frame_id.lstrip("/"), t.child_frame_id.lstrip("/"), fixo),
                                           {"tempos": [], "parede": [], "simulado": []})
                    v["tempos"].append(time.monotonic())
                    v["parede"].append(parede - segundos(t.header.stamp))
                    if simulado is not None:
                        v["simulado"].append(simulado - segundos(t.header.stamp))
            return chegou
        self.assinar(TFMessage, "/tf", tf(False), fundo=200)
        self.assinar(TFMessage, "/tf_static", tf(True), guardado=True, fundo=200)
        self.assinar(Clock, "/clock", lambda m: self.relogio.append((time.monotonic(), segundos(m.clock))), fundo=5)

    # -------------------------------------------------- o que o grafo diz

    def topicos(self) -> dict:
        """Quem publica e assina cada tópico que interessa, e todo par publicador x assinante que não se fala."""
        from rclpy.qos import QoSCompatibility, qos_check_compatible
        res = {}
        for topico, tipos in self.no.get_topic_names_and_types():
            pubs = [p for p in self.no.get_publishers_info_by_topic(topico) if self.de_quem(p) != self.eu]
            subs = [s for s in self.no.get_subscriptions_info_by_topic(topico) if self.de_quem(s) != self.eu]
            incompativeis = []
            for p in pubs:
                for s in subs:
                    ok, motivo = qos_check_compatible(p.qos_profile, s.qos_profile)
                    if ok == QoSCompatibility.ERROR and p.topic_type == s.topic_type:
                        incompativeis.append({"publica": self.de_quem(p), "assina": self.de_quem(s), "motivo": str(motivo).strip(),
                                              "politicas": self.politicas(p.qos_profile, s.qos_profile)})
            res[topico] = {"tipos": tipos, "publicam": sorted({self.de_quem(p) for p in pubs}), "publicadores": len(pubs),
                           "assinam": sorted({self.de_quem(s) for s in subs}), "incompativeis": incompativeis}
        return res

    @staticmethod
    def politicas(oferece, pede) -> list[str]:
        """As regras que impedem os dois de se falarem: o que o assinante exige e o publicador não oferece."""
        fracas = {"reliability": ("BEST_EFFORT", "RELIABLE"), "durability": ("VOLATILE", "TRANSIENT_LOCAL")}
        return [k for k, par in fracas.items() if (getattr(oferece, k).name, getattr(pede, k).name) == par]

    @staticmethod
    def de_quem(ponta) -> str:
        return ponta.node_namespace.rstrip("/") + "/" + ponta.node_name

    def perguntar(self, nomes: list[str]) -> dict:
        """{serviço: futuro} de use_sim_time e do ciclo de vida de cada nó que responde a isso."""
        from lifecycle_msgs.srv import GetState
        from rcl_interfaces.srv import GetParameters
        servicos = dict(self.no.get_service_names_and_types())
        pedidos = {}
        for n in nomes:
            for nome, tipo, pedido in ((f"{n}/get_parameters", GetParameters, GetParameters.Request(names=["use_sim_time"])),
                                       (f"{n}/get_state", GetState, GetState.Request())):
                if nome in servicos and (tipo is GetParameters or VIDA in servicos[nome]):
                    pedidos[nome] = [self.no.create_client(tipo, nome), pedido, None]
        return pedidos

    def colher(self) -> dict:
        self.assinar_tf()
        self.descobrir()
        so_tf = self.a.get("so_tf")
        todos = [ns.rstrip("/") + "/" + n for n, ns in self.no.get_node_names_and_namespaces()]
        nomes = sorted(set(todos) - {self.eu})
        topicos = self.topicos()
        pedidos = {} if so_tf else self.perguntar(nomes)
        self.ouvir_o_que_interessa(topicos, so_tf)
        # o que o /tf entregou antes de tudo estar assinado não conta para a frequência
        comeco = time.monotonic()
        fim = max(comeco + 2, min(comeco + self.a["segundos"], INICIO + PRAZO_S - 1))
        while (agora := time.monotonic()) < max(fim, min(fim + SERVICOS_S, INICIO + PRAZO_S)):
            for p in pedidos.values():
                if p[2] is None and p[0].service_is_ready():
                    p[2] = p[0].call_async(p[1])
            if agora >= fim and all(p[2] is not None and p[2].done() for p in pedidos.values()):
                break
            self.girar(agora + 0.1)
        return {"segundos": round(time.monotonic() - comeco, 1), "nos": self.nos(todos, nomes, pedidos),
                "topicos": {t: {**v, **(ritmo([x for x in self.tempos[t] if x >= comeco] if v["tipos"][0] != MAPA else self.tempos[t])
                                        if t in self.tempos else {}), **({"quadros": self.quadros[t]} if t in self.quadros else {})}
                            for t, v in topicos.items() if t in self.tempos or v["incompativeis"] or t in ("/clock", "/tf", "/tf_static")},
                "relogio": self.o_relogio(), "tf": self.a_tf(comeco)}

    def ouvir_o_que_interessa(self, topicos: dict, so_tf) -> None:
        from geometry_msgs.msg import Twist, TwistStamped
        from nav_msgs.msg import OccupancyGrid, Odometry
        from sensor_msgs.msg import LaserScan
        for t, v in topicos.items():
            tipo = v["tipos"][0]
            if tipo == SCAN:
                self.contar(t, LaserScan, com_quadro=True)
            elif so_tf:
                continue
            elif tipo == ODOM:
                self.contar(t, Odometry, com_quadro=True)
            elif tipo in VELOCIDADE and t.endswith("cmd_vel"):
                self.contar(t, Twist if tipo == VELOCIDADE[0] else TwistStamped)
            elif tipo == MAPA and t.endswith("costmap/costmap"):
                self.contar(t, OccupancyGrid, guardado=True)

    def nos(self, todos: list[str], nomes: list[str], pedidos: dict) -> list[dict]:
        def resposta(nome):
            futuro = (pedidos.get(nome) or [None] * 3)[2]
            return futuro.result() if futuro is not None and futuro.done() and not futuro.exception() else None
        lista = []
        for n in nomes:
            param, vida = resposta(f"{n}/get_parameters"), resposta(f"{n}/get_state")
            valores = param.values if param else []
            lista.append({"nome": n, "iguais": todos.count(n), "use_sim_time": valores[0].bool_value if valores and valores[0].type == 1 else None,
                          "tem_vida": f"{n}/get_state" in pedidos, "estado": vida.current_state.label if vida else None})
        return lista

    def o_relogio(self) -> dict:
        r = self.relogio
        d = {"n": len(r)}
        if len(r) > 1 and r[-1][0] - r[0][0] > 1:
            d["fator"] = round((r[-1][1] - r[0][1]) / (r[-1][0] - r[0][0]), 2)
            d["voltas_no_tempo"] = sum(b[1] < a[1] - 0.001 for a, b in zip(r, r[1:]))
        return d

    def a_tf(self, comeco: float) -> list[dict]:
        lista = []
        for (pai, filho, fixo), v in sorted(self.tf.items()):
            d = {"pai": pai, "filho": filho, "fixo": fixo, **ritmo([t for t in v["tempos"] if t >= comeco] or v["tempos"])}
            if not fixo:
                for relogio in ("parede", "simulado"):
                    if v[relogio]:
                        d[f"atraso_{relogio}_s"] = round(statistics.median(v[relogio]), 3)
                d["calado_ha_s"] = round(time.monotonic() - v["tempos"][-1], 2)
            lista.append(d)
        return lista


if __name__ == "__main__":
    try:
        saida = Coleta(json.loads(sys.argv[1])).colher()
    except ImportError as e:
        saida = {"erro": f"o Python do ROS não carregou: {e}"}
    print(json.dumps(saida, ensure_ascii=False), flush=True)
    os._exit(0)                      # o encerramento do rclpy às vezes demora, e a resposta já saiu
