#!/usr/bin/python3 -I
"""Parâmetro de um nó que está rodando: ler, e escrever devolvendo o valor de antes. Roda com o Python do ROS (rclpy).

    python3 param_vivo.py '{"acao": "ler", "no": "/amcl", "nomes": ["max_particles"]}'
    python3 param_vivo.py '{"acao": "escrever", "no": "/amcl", "nome": "max_particles", "valor": "500"}'
"""
from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))      # o -I tira a pasta do script
# o -I ignora o PYTHONPATH: o do ROS entra aqui, no fim. O da sessão já ficou de fora (ferramentas/_ros.py)
sys.path += [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if os.path.isabs(p)]

from yaml_params import Recusa, acertar_tipo, iguais, ler_valor, principal  # noqa: E402

PRAZO_S = 12
MAX_PARAMETROS = 300


class No:
    """Fala com os serviços de parâmetro do nó pedido."""

    def __init__(self, nome: str):
        import rclpy
        from rcl_interfaces import srv
        self.rclpy, self.srv = rclpy, srv
        self.alvo = "/" + nome.strip("/")
        self.fim = time.monotonic() + PRAZO_S
        rclpy.init(args=["--ros-args", "--log-level", "error"])
        self.no = rclpy.create_node(f"gros_parametros_{os.getpid()}", start_parameter_services=False, enable_rosout=False)

    def pedir(self, servico: str, pedido):
        cli = self.no.create_client(getattr(self.srv, servico), f"{self.alvo}/{_nome(servico)}")
        if not cli.wait_for_service(timeout_sec=max(0.1, self.fim - time.monotonic())):
            nomes = sorted({(ns.rstrip("/") + "/" + n) for n, ns in self.no.get_node_names_and_namespaces()} - {self.no.get_fully_qualified_name()})
            if self.alvo in nomes:
                raise Recusa(f"o nó {self.alvo} está rodando, mas não responde sobre parâmetros")
            raise Recusa(f"o nó {self.alvo} não está rodando nesta máquina; vi: {', '.join(nomes[:40]) or 'nenhum nó'}")
        futuro = cli.call_async(pedido)
        self.rclpy.spin_until_future_complete(self.no, futuro, timeout_sec=max(0.5, self.fim - time.monotonic()))
        if futuro.result() is None:
            raise Recusa(f"o nó {self.alvo} não respondeu a tempo")
        return futuro.result()

    def ler(self, nomes: list[str]) -> dict:
        from rclpy.parameter import parameter_value_to_python
        valores = self.pedir("GetParameters", self.srv.GetParameters.Request(names=nomes)).values
        return {n: _simples(parameter_value_to_python(v)) for n, v in zip(nomes, valores)}


def _nome(servico: str) -> str:
    return "".join("_" + c.lower() if c.isupper() else c for c in servico).lstrip("_")


def _simples(v):
    return v if isinstance(v, (bool, int, float, str)) or v is None else list(v) if not isinstance(v, bytes) else v.hex()


def ler(a: dict) -> dict:
    no = No(a["no"])
    todos = sorted(no.pedir("ListParameters", no.srv.ListParameters.Request(depth=0)).result.names)
    pedidos = a.get("nomes")
    nomes = [k for k in todos if not pedidos or any(k == n or k.startswith(n + ".") for n in pedidos)]
    faltam = [n for n in pedidos or [] if not any(k == n or k.startswith(n + ".") for k in todos)]
    return {"no": no.alvo, "parametros": no.ler(nomes[:MAX_PARAMETROS]) if nomes else {},
            **({"cortado": f"{len(nomes)} parâmetros; mostrei {MAX_PARAMETROS}"} if len(nomes) > MAX_PARAMETROS else {}),
            **({"o_no_nao_tem": faltam} if faltam else {})}


def escrever(a: dict) -> dict:
    from rclpy.parameter import Parameter
    no, nome = No(a["no"]), a["nome"]
    descricao = no.pedir("DescribeParameters", no.srv.DescribeParameters.Request(names=[nome])).descriptors
    if not descricao or descricao[0].type == 0 and not descricao[0].dynamic_typing:
        raise Recusa(f"o nó {no.alvo} não tem o parâmetro {nome}")
    antes = no.ler([nome]).get(nome)
    if descricao[0].read_only:
        raise Recusa(f"{nome} só pode mudar quando o nó começa: mude no arquivo YAML e reinicie o nó (hoje vale {antes!r})")
    valor = acertar_tipo(ler_valor(a["valor"]), antes)
    res = {"no": no.alvo, "parametro": nome, "antes": antes, "depois": valor, "mudou": not iguais(antes, valor)}
    if res["mudou"]:
        pedido = no.srv.SetParametersAtomically.Request(parameters=[Parameter(nome, value=valor).to_parameter_msg()])
        r = no.pedir("SetParametersAtomically", pedido).result
        if not r.successful:
            raise Recusa(f"o nó {no.alvo} recusou {nome} = {valor!r}: {r.reason or 'sem dizer por quê'}")
        res["depois"] = no.ler([nome])[nome]
    return res


if __name__ == "__main__":
    try:
        codigo = principal({"ler": ler, "escrever": escrever})
        sys.stdout.flush()
    except ImportError as e:
        print('{"erro": "o Python do ROS não carregou (%s)"}' % str(e).replace('"', "'"))
        codigo = 0
        sys.stdout.flush()
    os._exit(codigo)                 # o encerramento do rclpy às vezes demora, e a resposta já saiu
