#!/usr/bin/python3 -I
"""Aplica a tabela 7.5 do plano ao nav2_params.yaml do robô do USUÁRIO (ADR 0034).

    python3 nav2_perfil.py '{"acao": "ver", "arquivo": "/…/nav2.yaml", "perfil": "lite", "gerador": "/…/gerar.py", "fma": false}'

O que o perfil muda não está escrito aqui: sai da comparação entre o arquivo do Nav2 instalado e o que o ros/perfis/gerar.py
faz com ele, os mesmos números do `gros sim`. Cada mudança é levada ao robô com três regras: o que descreve o robô não muda
(medidas, quadros, tópicos), o que ele já tem mais leve fica, e o controlador novo respeita os limites de velocidade dele.
"""
from __future__ import annotations

import copy
import importlib.util
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))      # o -I tira a pasta do script

import yaml_params as yp  # noqa: E402

RPP = "RegulatedPurePursuitController"
MPPI = "MPPIController"
DWB = "DWBLocalPlanner"
# o que é do robô, e não do perfil
DO_ROBO = re.compile(r"(^|[._])(footprint|robot_radius|footprint_padding|\w*frame|\w*frame_id|\w*topic)$")


def carregar_gerador(caminho: str):
    spec = importlib.util.spec_from_file_location("gros_gerar_perfis", caminho)
    g = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(g)
    return g


def referencia(gerador, perfil: str) -> tuple[dict, dict]:
    """(o arquivo do Nav2 instalado, o mesmo no perfil pedido)."""
    origem = os.path.join(gerador.SHARE, "nav2_bringup", "params", "nav2_params.yaml")
    base = yp.carregar(yp.ler_arquivo(origem)[0])
    try:
        alvo = gerador.nav2_lite(base, gerador.LARGURA_LOCAL_LITE) if perfil == "lite" else gerador.nav2_padrao_sem_fma(base)
    except SystemExit as e:                                  # gerar.exigir()
        raise yp.Recusa(f"o Nav2 instalado mudou e o perfil do GROS ainda não acompanhou ({e}): atualize o gros-ros-lite") from None
    return base, alvo


def blocos(dados: dict, nome: str) -> list:
    """Os blocos do nó com esse nome, em qualquer namespace: [(caminho, parâmetros)]."""
    return [(cam, p) for cam, completo, p in yp.achar_nos(dados) if completo.rsplit("/", 1)[-1] == nome]


def _numero(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def valor_para(usuario, antes, depois):
    """O valor do perfil para um parâmetro que o usuário já tem. Se ele mudou o número por conta própria, só anda na mesma
    direção do perfil: 5 Hz não sobem para 10."""
    if usuario == antes or not (_numero(usuario) and _numero(antes) and _numero(depois)):
        return depois
    if usuario < 0 <= min(antes, depois):                    # -1 costuma querer dizer "sem limite"
        return usuario
    return min(usuario, depois) if depois < antes else max(usuario, depois)


class Perfil:
    def __init__(self, dados: dict, base: dict, alvo: dict, gerador, perfil: str, fma: bool):
        self.dados, self.novo = dados, copy.deepcopy(dados)
        self.base, self.alvo, self.g, self.perfil, self.fma = base, alvo, gerador, perfil, fma
        self.renomear: dict = {}
        self.trocados: list[tuple[str, str]] = []            # blocos inteiros (nome de antes, nome novo)
        self.avisos: list[str] = []

    def aplicar(self) -> dict:
        if not blocos(self.novo, "controller_server"):
            raise yp.Recusa("não achei o controller_server: este não é o arquivo de parâmetros do Nav2")
        if self.perfil == "lite" or not self.fma:
            for cam, params in blocos(self.novo, "controller_server"):
                self.controladores("/".join(cam).lstrip("/"), params)
            if self.perfil == "lite":
                for cam, params in blocos(self.novo, "local_costmap"):
                    self.camada_voxel(cam, params)
            self.numeros()
        return self.novo

    # -------------------------------------------------- controlador

    def controladores(self, onde: str, params: dict) -> None:
        nomes = params.get("controller_plugins") or ["FollowPath"]
        for nome in nomes if isinstance(nomes, list) else []:
            bloco = params.get(nome)
            if not isinstance(bloco, dict):
                self.avisos.append(f"{onde}: não achei o bloco do controlador {nome}; não mexi nele")
                continue
            novo = self.trocar_controlador(nome, dict(yp.achatar(bloco)))
            if novo is not None:
                params[nome] = novo
                self.trocados.append((f"{onde}.{nome}", f"{onde}.{nome}"))

    def trocar_controlador(self, nome: str, c: dict):
        """O bloco novo, ou None para deixar como está."""
        plugin = str(c.get("plugin", ""))
        if MPPI in str(c.get("primary_controller", "")):
            self.avisos.append(f"{nome} usa o MPPI por dentro do {plugin.rsplit(':', 1)[-1]}: troque o primary_controller à mão"
                               + ("" if self.fma else " (esta CPU não tem AVX/FMA e o controller_server vai cair)"))
            return None
        mppi, dwb = plugin.endswith(MPPI), plugin.endswith(DWB)
        if not mppi and not dwb or dwb and self.perfil != "lite":
            return None
        # os limites do robô, com os padrões do Nav2 para o que ele não escreveu
        v = c.get("vx_max", 0.5) if mppi else c.get("max_vel_x", 0.0)
        giro = c.get("wz_max", 1.9) if mppi else c.get("max_vel_theta", 0.0)
        acel = c.get("az_max", 3.5) if mppi else c.get("acc_lim_theta", 0.0)
        modelo = c.get("motion_model", "DiffDrive") if mppi else "Omni" if c.get("max_vel_y") else "DiffDrive"
        lado = (c.get("vy_max", 0.5) if mppi else c.get("max_vel_y")) if modelo == "Omni" else 0.0
        if not all(_numero(x) and x > 0 for x in (v, giro, acel)):
            self.avisos.append(f"{nome}: velocidade ou aceleração máxima do robô não está clara no arquivo; não troquei o controlador")
            return None
        if modelo == "Omni" and (dwb or self.fma):
            self.avisos.append(f"{nome}: o robô anda de lado e o Regulated Pure Pursuit não: deixei o controlador como estava")
            return None
        if modelo == "Omni" or self.perfil != "lite" and modelo != "Ackermann":
            novo = self.g.dwb(v)
            novo["max_vel_theta"] = min(novo["max_vel_theta"], giro)
            novo["acc_lim_theta"] = min(novo["acc_lim_theta"], acel)
            novo["decel_lim_theta"] = -novo["acc_lim_theta"]
            novo["acc_lim_x"] = min(novo["acc_lim_x"], c.get("ax_max", novo["acc_lim_x"]))
            novo["decel_lim_x"] = max(novo["decel_lim_x"], c.get("ax_min", novo["decel_lim_x"]))
            if lado:
                novo.update(max_vel_y=lado, min_vel_y=-lado, max_speed_xy=round((v * v + lado * lado) ** 0.5, 3),
                            acc_lim_y=novo["acc_lim_x"], decel_lim_y=novo["decel_lim_x"])
            return novo
        novo = self.g.rpp(v)
        novo["rotate_to_heading_angular_vel"] = min(novo["rotate_to_heading_angular_vel"], giro)
        novo["max_angular_accel"] = min(novo["max_angular_accel"], acel)
        # o RPP nunca anda abaixo deste mínimo, nem se passar do máximo: robô lento precisa de um menor
        novo["regulated_linear_scaling_min_speed"] = min(novo["regulated_linear_scaling_min_speed"], v / 2)
        novo["min_approach_linear_velocity"] = min(novo["min_approach_linear_velocity"], v / 4)
        if modelo == "Ackermann":                            # não gira no lugar
            novo["use_rotate_to_heading"] = False
            self.avisos.append(f"{nome}: robô com direção de carro: confira se a curva mínima (regulated_linear_scaling_min_radius) serve")
        return novo

    # -------------------------------------------------- costmap local

    def camada_voxel(self, cam: tuple, params: dict) -> None:
        nomes = params.get("plugins")
        for nome in list(nomes) if isinstance(nomes, list) else []:
            c = params.get(nome)
            if not isinstance(c, dict) or not str(c.get("plugin", "")).endswith("VoxelLayer"):
                continue
            fontes = str(c.get("observation_sources", "")).split()
            if not fontes or any(not isinstance(c.get(f), dict) or c[f].get("data_type", "LaserScan") != "LaserScan" for f in fontes):
                self.avisos.append(f"{'/'.join(cam)}: a camada {nome} recebe sensor 3D: deixei em 3D")
                continue
            novo_nome = "obstacle_layer" if nome == "voxel_layer" and "obstacle_layer" not in params else nome
            camada = {"plugin": "nav2_costmap_2d::ObstacleLayer", "enabled": c.get("enabled", True),
                      "observation_sources": c["observation_sources"], **{f: c[f] for f in fontes}}
            params[novo_nome] = camada
            if novo_nome != nome:
                del params[nome]
                self.renomear[(*cam, yp.PARAMS, nome)] = novo_nome
            params["plugins"] = [novo_nome if x == nome else x for x in params["plugins"]]
            onde = "/".join(cam).lstrip("/")
            self.trocados.append((f"{onde}.{nome}", f"{onde}.{novo_nome}"))

    # -------------------------------------------------- o resto da tabela

    def numeros(self) -> None:
        base = {cam: p for cam, _, p in yp.achar_nos(self.base)}
        for cam, _, params in yp.achar_nos(self.alvo):
            velho, novo = dict(yp.achatar(base.get(cam, {}))), dict(yp.achatar(params))
            mudou = {k: (velho.get(k), v) for k, v in novo.items() if k not in velho or not yp.iguais(velho[k], v)}
            # o controlador e a camada voxel já foram trocados acima
            mudou = {k: v for k, v in mudou.items() if k != "plugins" and k.split(".")[0] not in ("FollowPath", "obstacle_layer")}
            if not mudou:
                continue
            nome = cam[-1]
            achados = blocos(self.novo, nome)
            if not achados and cam not in base:              # nó que só o perfil configura: entra ao lado do controlador
                for irmao, _ in blocos(self.novo, "controller_server"):
                    d = self.novo
                    for parte in irmao[:-1]:
                        d = d[parte]
                    prefixo = irmao[-1].rpartition("/")[0]
                    d[f"{prefixo}/{nome}" if prefixo else nome] = {yp.PARAMS: {k: v for k, (_, v) in mudou.items()}}
            for onde, deste in achados:
                for k, (antes, depois) in mudou.items():
                    self.um_numero("/".join(onde), deste, k, antes, depois)

    def um_numero(self, onde: str, params: dict, k: str, antes, depois) -> None:
        partes = tuple(k.split("."))
        if DO_ROBO.search(k):
            extra = f" (o perfil do TurtleBot soma {depois - antes:.2f} m)" if _numero(antes) and _numero(depois) else ""
            self.avisos.append(f"{onde}.{k} é medida do robô e não mudou{extra}. Se o mapa for de 0,10 m por célula, confira se "
                               "o robô passa nas portas")
            return
        achado = yp.achar(params, partes)
        if achado is None:
            if len(partes) == 1 or yp.achar(params, partes[:-1]):
                yp.por(params, partes, depois)
            return
        atual = achado[0][achado[1]]
        if antes is not None:                                # antes None: o perfil acrescenta, e o usuário já escolheu
            achado[0][achado[1]] = valor_para(atual, antes, depois)


def mudancas(antes: dict, depois: dict, trocados=()) -> list[dict]:
    """[{parametro, antes, depois}], um por parâmetro, com o nome do nó na frente. Bloco trocado inteiro (controlador,
    camada) vira um item só, com o que ele perdeu em `antes` e o que ganhou em `depois`."""
    def tudo(d):
        return {f"{nome.lstrip('/')}.{k}": v for _, nome, p in yp.achar_nos(d) for k, v in yp.achatar(p)}

    def tirar(d, prefixo):
        return {k[len(prefixo) + 1:]: d.pop(k) for k in [k for k in d if k.startswith(prefixo + ".")]}
    a, b = tudo(antes), tudo(depois)
    itens = []
    for nome_antes, nome_novo in trocados:
        x, y = tirar(a, nome_antes), tirar(b, nome_novo)
        itens.append({"parametro": nome_antes, **({"nome_novo": nome_novo} if nome_novo != nome_antes else {}),
                      "antes": {k: v for k, v in x.items() if k not in y or not yp.iguais(v, y[k])},
                      "depois": {k: v for k, v in y.items() if k not in x or not yp.iguais(v, x[k])}})
    return itens + [{"parametro": k, "antes": a.get(k), "depois": b.get(k)}
                    for k in sorted({*a, *b}) if (k in a) != (k in b) or not yp.iguais(a[k], b[k])]


def rodar(a: dict) -> dict:
    texto, crlf = yp.ler_arquivo(a["arquivo"])
    dados = yp.carregar(texto)
    g = carregar_gerador(a["gerador"])
    base, alvo = referencia(g, a["perfil"])
    p = Perfil(dados, base, alvo, g, a["perfil"], a["fma"])
    novo = p.aplicar()
    if any(k.strip("/") == "**" for k in dados):
        p.avisos.append("há parâmetros em /**, que valem para todos os nós: confira se eles não desfazem o perfil")
    res = {"mudancas": mudancas(dados, novo, p.trocados), "avisos": p.avisos}
    if a["acao"] == "aplicar" and res["mudancas"]:
        saida = yp.reescrever(texto, novo, p.renomear)
        copia = a["copia"]
        try:
            os.makedirs(os.path.dirname(copia), mode=0o700, exist_ok=True)
            with open(a["arquivo"], "rb") as de, open(copia, "xb") as para:
                para.write(de.read())
        except OSError as e:
            raise yp.Recusa(f"não consegui guardar a cópia em {copia} ({e.strerror}); nada foi mudado") from None
        yp.gravar(a["arquivo"], saida, crlf)
        res["copia"] = copia
    return res


if __name__ == "__main__":
    sys.exit(yp.principal({"ver": rodar, "aplicar": rodar}))
