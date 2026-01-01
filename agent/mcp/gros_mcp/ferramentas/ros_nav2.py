"""ROS 2: parâmetros (no nó que está rodando ou no YAML do workspace) e o perfil leve no Nav2 do robô do usuário. ADR 0034."""
from __future__ import annotations

import os
import time

from .. import auditoria
from ..registro import ErroFerramenta, ferramenta, lista, texto
from . import _comum as c
from . import _ros as r

ARQUIVO = texto("Arquivo YAML de parâmetros, dentro da pasta pessoal (~/ros_ws/robo/src/…/nav2.yaml).", r.CAMINHO_YAML, maximo=500)


@ferramenta("ros_param_ler", "Ler parâmetros do ROS",
            "Parâmetros de um nó que está rodando ou, com 'arquivo', de um YAML do workspace. Sem 'parametros' traz todos; o nome "
            "de um bloco (FollowPath) traz o que está dentro dele. Com 'arquivo' e sem 'no', lista os nós do arquivo.", "leitura",
            {"no": texto("Nó (ex.: /controller_server).", c.TOPICO_ROS, maximo=200),
             "parametros": lista("Quais (ex.: controller_frequency, FollowPath).", texto("Parâmetro.", r.PARAMETRO), 1, 40),
             "arquivo": ARQUIVO}, timeout=40)
def ros_param_ler(a, ctx):
    pedido = {"acao": "ler", "no": a.get("no"), "nomes": a.get("parametros")}
    if a.get("arquivo"):
        return {"arquivo": a["arquivo"], **r.ajudante(ctx, "yaml_params", {**pedido, "arquivo": r.yaml_do_usuario(a["arquivo"])})}
    if not a.get("no"):
        raise ErroFerramenta("diga o nó (ros_grafo lista os que estão rodando) ou o arquivo")
    r.exigir_ros()
    return r.ajudante(ctx, "param_vivo", pedido)


@ferramenta("ros_param_escrever", "Mudar parâmetro do ROS",
            "Muda um parâmetro e devolve o valor de antes. Sem 'arquivo': no nó que está rodando nesta máquina, e vale até ele "
            "reiniciar. Com 'arquivo': no YAML do workspace, mantendo comentários e formato; vale quando o nó for reiniciado.", "outro",
            {"no": texto("Nó (ex.: /controller_server).", c.TOPICO_ROS, maximo=200),
             "parametro": texto("Nome (ex.: FollowPath.max_linear_vel).", r.PARAMETRO),
             "valor": texto("Valor, escrito como no YAML: 0.4, true, scan, [0.5, 0.0, 2.0].", maximo=2000),
             "arquivo": ARQUIVO}, ["no", "parametro", "valor"], timeout=40)
def ros_param_escrever(a, ctx):
    pedido = {"acao": "escrever", "no": a["no"], "nome": a["parametro"], "valor": a["valor"]}
    if a.get("arquivo"):
        real = r.yaml_do_usuario(a["arquivo"], escrever=True)
        ctx.antes_de_mudar(f"muda {a['parametro']} de {a['no']} em {c.curto(real)}")
        d = r.ajudante(ctx, "yaml_params", {**pedido, "arquivo": real})
        d["arquivo"], onde = c.curto(real), "no arquivo"
    else:
        env = r.so_nesta_maquina(r.exigir_ros())
        ctx.antes_de_mudar(f"ros2 param set {a['no']} {a['parametro']} {a['valor']}")
        d, onde = r.ajudante(ctx, "param_vivo", pedido, env=env), "no nó"
    ctx.guardar_anterior({"no": d["no"], "parametro": d["parametro"], "valor": d["antes"], **({"arquivo": d["arquivo"]} if "arquivo" in d else {})})
    return {**d, "resumo": f"{d['no']} {d['parametro']}: {d['antes']} -> {d['depois']} ({onde})" if d["mudou"] else
            f"{d['no']} {d['parametro']} já valia {d['antes']}"}


def cpu_roda_mppi() -> bool:
    """O MPPI do Nav2 é compilado com AVX e FMA, e sem eles o controller_server morre (ADR 0009). O mesmo teste do gros sim."""
    linha = next((l for l in (c.ler("/proc/cpuinfo") or "").splitlines() if l.startswith("flags")), "")
    return {"avx", "fma"} <= set(linha.split())


@ferramenta("ros_nav2_perfil", "Deixar o Nav2 mais leve",
            "Aplica o perfil do GROS ao nav2_params.yaml do robô do usuário e devolve antes e depois de cada parâmetro. lite: "
            "controlador a 10 Hz com Regulated Pure Pursuit, costmaps e AMCL mais baratos. padrao: só troca o MPPI pelo DWB se esta "
            "CPU não roda o MPPI. Medidas, quadros, tópicos e limites de velocidade do robô não mudam. Use acao=ver antes de aplicar; "
            "aplicar guarda uma cópia do arquivo. Só vale quando o Nav2 for reiniciado.", "outro",
            {"acao": texto("ver só mostra; aplicar grava.", enum=["ver", "aplicar"]), "arquivo": ARQUIVO,
             "perfil": texto("Perfil.", enum=["lite", "padrao"], default="lite")}, ["acao", "arquivo"], timeout=60)
def ros_nav2_perfil(a, ctx):
    r.exigir_ros()
    aplicar = a["acao"] == "aplicar"
    real = r.yaml_do_usuario(a["arquivo"], escrever=aplicar)
    fma = cpu_roda_mppi()
    pedido = {"acao": a["acao"], "arquivo": real, "perfil": a["perfil"], "gerador": r.gerador_de_perfis(), "fma": fma}
    if aplicar:
        copia = os.path.join(auditoria.registro.estado_usuario(), "copias", f"{time.strftime('%Y%m%d-%H%M%S')}-{os.path.basename(real)}")
        pedido["copia"] = copia
        ctx.guardar_anterior({"arquivo": c.curto(real), "copia": c.curto(copia)})
        ctx.antes_de_mudar(f"aplica o perfil {a['perfil']} do Nav2 em {c.curto(real)}")
    d = r.ajudante(ctx, "nav2_perfil", pedido, timeout=45)
    n = len(d["mudancas"])
    res = {"arquivo": c.curto(real), "perfil": a["perfil"], "cpu_roda_mppi": fma, **d}
    if not n:
        return {**res, "resumo": f"{c.curto(real)} já está no perfil {a['perfil']}"}
    if not aplicar:
        return {**res, "resumo": f"{n} mudança(s) a aplicar; nada foi gravado"}
    return {**res, "copia": c.curto(d["copia"]), "desfazer": f"cp {c.curto(d['copia'])} {c.curto(real)}",
            "falta": "reiniciar o Nav2 e medir (ros_diagnostico e sistema_processos antes e depois)",
            "resumo": f"perfil {a['perfil']} do Nav2 em {c.curto(real)}: {n} mudança(s)"}
