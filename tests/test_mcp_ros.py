"""As ferramentas de ROS do gros-mcp (ADR 0034): editor de YAML, perfil do Nav2 no robô do usuário, julgamento do diagnóstico e
da árvore de TF, e as que rodam por minutos, com `gros`, `ros2` e systemd de mentira. Com o ROS de verdade: tests/prova-mcp-ros.py.
A primeira metade é de funções puras e roda também no Windows."""
import copy
import importlib.util
import json
import os
import random
import shutil
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
AJUDANTES = RAIZ / "agent" / "mcp" / "gros_mcp" / "ros_ajudantes"
PERFIS = RAIZ / "ros" / "perfis"
sys.path[:0] = [str(RAIZ / "agent" / "mcp"), str(RAIZ / "agent"), str(RAIZ / "tests"), str(AJUDANTES)]

from mcp_cliente import Cliente  # noqa: E402,F401
from test_mcp import _escrever, amb, log, mudancas, ok  # noqa: E402,F401
from test_mcp_base import base  # noqa: E402,F401

yaml = pytest.importorskip("yaml")
import nav2_perfil as np_  # noqa: E402
import yaml_params as yp  # noqa: E402

so_linux = pytest.mark.skipif(os.name != "posix", reason="o gros-mcp é para Linux")
P = "ros__parameters"


# ====================================================================== editor de YAML

MEU = """# robô da Ana
/robo1/amcl:   # localização
  ros__parameters:
    max_particles: 2000   # caro
    vazio:
    fontes: [scan, points]  # duas
    FollowPath:
      plugin: "x::Y"
      # não mexer
      v: 0.5

    # último
    pesos:
      - 1.0
      - 2.0
# fim
"""


def escrito(texto, mudar, renomear=None):
    d = yp.carregar(texto)
    mudar(d)
    return yp.reescrever(texto, d, renomear)


def test_yaml_muda_so_o_valor():
    def mudar(d):
        p = d["/robo1/amcl"][P]
        p["max_particles"], p["FollowPath"]["v"], p["vazio"] = 500, 0.4, "a"
    assert escrito(MEU, mudar) == MEU.replace("2000   #", "500   #").replace("v: 0.5", "v: 0.4").replace("vazio:", "vazio: a")


def test_yaml_renomeia_apaga_e_acrescenta_sem_perder_comentario():
    def mudar(d):
        p = d["/robo1/amcl"][P]
        p["RPP"] = p.pop("FollowPath")
        del p["fontes"]
        p["RPP"]["novo"] = {"a": [1, 2]}
        d["outro"] = {P: {"x": 1.0}}
    t = escrito(MEU, mudar, {("/robo1/amcl", P, "FollowPath"): "RPP"})
    for fica in ("# robô da Ana", "# localização", "# caro", "      # não mexer", "    # último", "# fim", "    RPP:\n"):
        assert fica in t
    assert "duas" not in t and "FollowPath" not in t


def test_yaml_ao_acaso_o_texto_novo_da_sempre_os_dados_pedidos():
    texto = (PERFIS / "lite" / "nav2_params.yaml").read_text(encoding="utf-8")
    original, sorte = yp.carregar(texto), random.Random(19)

    def mapas(x):
        yield x
        for v in x.values():
            if isinstance(v, dict):
                yield from mapas(v)
    for _ in range(80):
        d = copy.deepcopy(original)
        for _ in range(sorte.randint(1, 10)):
            m = sorte.choice([x for x in mapas(d) if x])
            k = sorte.choice(list(m))
            acao = sorte.choice("mmabx")
            if acao == "x" and len(m) > 1:
                del m[k]
            elif acao == "a":
                m[f"n{sorte.randint(0, 99)}"] = sorte.choice([1, {"a": 1, "b": {"c": [1, 2]}}, [1.0], "y"])
            elif k != P:
                m[k] = sorte.choice([1, 2.5, "on", "a: b", True, None, "#x", "", [1, 2], {"x": {"y": 1}}])
        yp.reescrever(texto, d)                      # confere sozinho; se não desse os dados pedidos, levantaria Recusa


def test_yaml_com_ancora_e_recusado():
    def mudar(d):
        d["a"] = {P: {"v": 9}}                       # mudar um no texto mudaria também o outro
    with pytest.raises(yp.Recusa, match="nada foi gravado"):
        escrito("a: &x\n  ros__parameters:\n    v: 1\nb: *x\n", mudar)


@pytest.fixture
def arq(tmp_path):
    p = tmp_path / "nav2.yaml"
    p.write_bytes(MEU.replace("\n", "\r\n").encode())
    return p


def pedir(arq, **k):
    return {"arquivo": str(arq), "no": "amcl", **k}


def test_param_no_arquivo_devolve_o_de_antes_e_mantem_crlf(arq):
    r = yp.escrever(pedir(arq, nome="FollowPath.v", valor="1"))
    assert (r["antes"], r["depois"], r["mudou"], r["no"]) == (0.5, 1.0, True, "/robo1/amcl")      # 1 vira 1.0: o nó cairia com inteiro
    assert arq.read_bytes() == MEU.replace("v: 0.5", "v: 1.0").replace("\n", "\r\n").encode()
    assert not list(arq.parent.glob(".gros-*"))
    assert yp.ler(pedir(arq, nomes=["FollowPath", "nada"])) == {"no": "/robo1/amcl", "nao_estao_no_arquivo": ["nada"],
                                                              "parametros": {"FollowPath.plugin": "x::Y", "FollowPath.v": 1.0}}


@pytest.mark.parametrize("nome,valor,diz", [
    ("max_particles", "muitas", "é inteiro"), ("max_particles", "5.5", "é inteiro"), ("FollowPath", "1", "é um bloco"),
    ("fontes", "{a: 1}", "lista simples"), ("max_particles", "[1", "não entendi")])
def test_param_no_arquivo_recusa_sem_gravar(arq, nome, valor, diz):
    antes = arq.read_bytes()
    with pytest.raises(yp.Recusa, match=diz):
        yp.escrever(pedir(arq, nome=nome, valor=valor))
    assert arq.read_bytes() == antes


def test_yaml_que_nao_e_de_parametros_nao_vaza_conteudo(tmp_path):
    p = tmp_path / "x.yaml"
    p.write_text("senha: abacaxi\n")
    with pytest.raises(yp.Recusa) as e:
        yp.ler({"arquivo": str(p)})
    assert "abacaxi" not in str(e.value)


# ====================================================================== perfil do Nav2

@pytest.fixture
def upstream(tmp_path, monkeypatch):
    """O nav2_params.yaml do Nav2: o do ROS instalado ou, sem ele, refeito a partir do perfil padrao (que só troca duas coisas)."""
    real = Path("/opt/ros/lyrical/share/nav2_bringup/params/nav2_params.yaml")
    alvo = tmp_path / "share" / "nav2_bringup" / "params" / "nav2_params.yaml"
    alvo.parent.mkdir(parents=True)
    if real.is_file():
        shutil.copy(real, alvo)
    else:
        d = yaml.safe_load((PERFIS / "padrao" / "nav2_params_sem_fma.yaml").read_text(encoding="utf-8"))
        d["bt_navigator"][P]["default_server_timeout"] = 20
        d["controller_server"][P]["FollowPath"] = {"plugin": "nav2_mppi_controller::MPPIController", "motion_model": "DiffDrive",
                                                   "vx_max": 0.5, "vy_max": 0.5, "wz_max": 1.9, "ax_max": 3.0, "ax_min": -3.0, "az_max": 3.5}
        alvo.write_text(yaml.safe_dump(d, sort_keys=False), encoding="utf-8")
    monkeypatch.setenv("GROS_ROS_SHARE", str(tmp_path / "share"))
    return alvo


def aplicar(arquivo, tmp_path, perfil="lite", fma=True, acao="aplicar"):
    copia = tmp_path / "copias" / f"{time.monotonic_ns()}.yaml"
    r = np_.rodar({"acao": acao, "arquivo": str(arquivo), "perfil": perfil, "gerador": str(PERFIS / "gerar.py"), "fma": fma, "copia": str(copia)})
    return r, yaml.safe_load(Path(arquivo).read_text(encoding="utf-8"))


def sem_medidas(d):
    """Os dados sem o que é medida do robô, que o perfil do TurtleBot pode mudar e o do usuário não."""
    return {f"{n}.{k}": v for _, n, p in yp.achar_nos(d) for k, v in yp.achatar(p) if not np_.DO_ROBO.search(k)}


def test_do_arquivo_do_nav2_sai_o_perfil_lite_do_git(upstream, tmp_path):
    meu = tmp_path / "nav2.yaml"
    shutil.copy(upstream, meu)
    original = meu.read_bytes()
    r, d = aplicar(meu, tmp_path)
    lite = yaml.safe_load((PERFIS / "lite" / "nav2_params.yaml").read_text(encoding="utf-8"))
    assert sem_medidas(d) == sem_medidas(lite)
    assert Path(r["copia"]).read_bytes() == original
    assert aplicar(meu, tmp_path)[0]["mudancas"] == []             # a segunda vez não acha o que mudar


ROBO = """# meu robô
controller_server:
  ros__parameters:
    controller_frequency: 5.0      # já é lento
    controller_plugins: ["Seguir"]
    Seguir:
      plugin: "dwb_core::DWBLocalPlanner"
      max_vel_x: 0.2
      max_vel_theta: 0.8
      acc_lim_theta: 1.5
local_costmap:
  local_costmap:
    ros__parameters:
      footprint: "[[0.3, 0.2], [0.3, -0.2], [-0.3, -0.2], [-0.3, 0.2]]"
      robot_base_frame: chassi     # não é base_link
      update_frequency: 5.0
      plugins: ["voxel_layer", "inflation_layer"]
      voxel_layer:
        plugin: "nav2_costmap_2d::VoxelLayer"
        z_voxels: 16
        observation_sources: frente
        frente:
          topic: /lidar/frente     # o da frente
          data_type: "LaserScan"
global_costmap:
  global_costmap:
    ros__parameters:
      robot_radius: 0.35
      update_frequency: 1.0
      resolution: 0.05
amcl:
  ros__parameters:
    max_particles: 300
    base_frame_id: chassi
    scan_topic: /lidar/frente
"""


def test_noutro_robo_o_que_e_dele_fica(upstream, tmp_path):
    meu = tmp_path / "robo.yaml"
    meu.write_text(ROBO, encoding="utf-8")
    r, d = aplicar(meu, tmp_path)
    ctl, loc = d["controller_server"][P], d["local_costmap"]["local_costmap"][P]
    assert loc["footprint"].startswith("[[0.3, 0.2]") and loc["robot_base_frame"] == "chassi"
    assert d["global_costmap"]["global_costmap"][P]["robot_radius"] == 0.35
    assert (d["amcl"][P]["base_frame_id"], d["amcl"][P]["scan_topic"]) == ("chassi", "/lidar/frente")
    assert ctl["controller_frequency"] == 5.0 and d["amcl"][P]["max_particles"] == 300       # o que já era mais leve não sobe
    rpp = ctl["Seguir"]
    assert rpp["plugin"].endswith("RegulatedPurePursuitController")
    assert (rpp["max_linear_vel"], rpp["rotate_to_heading_angular_vel"], rpp["max_angular_accel"]) == (0.2, 0.8, 1.5)
    assert rpp["regulated_linear_scaling_min_speed"] < 0.2                                 # senão andaria acima do máximo
    assert loc["plugins"] == ["obstacle_layer", "inflation_layer"] and "voxel_layer" not in loc
    assert loc["obstacle_layer"]["frente"] == {"topic": "/lidar/frente", "data_type": "LaserScan"}
    assert "loopback_simulator" not in d
    texto = meu.read_text(encoding="utf-8")
    assert all(x in texto for x in ("# meu robô", "# já é lento", "# não é base_link", "# o da frente"))
    por_nome = {m["parametro"]: m for m in r["mudancas"]}
    assert por_nome["controller_server.Seguir"]["antes"]["max_vel_x"] == 0.2
    assert (por_nome["local_costmap/local_costmap.update_frequency"]["antes"], por_nome["local_costmap/local_costmap.update_frequency"]["depois"]) == (5.0, 3.0)


def test_namespace_e_sensor_3d(upstream, tmp_path):
    meu = tmp_path / "robo.yaml"
    d = yaml.safe_load(ROBO.replace('"LaserScan"', '"PointCloud2"'))
    meu.write_text(yaml.safe_dump({"robo1": d}), encoding="utf-8")
    r, novo = aplicar(meu, tmp_path)
    assert novo["robo1"]["controller_server"][P]["Seguir"]["plugin"].endswith("RegulatedPurePursuitController")
    assert "voxel_layer" in novo["robo1"]["local_costmap"]["local_costmap"][P] and any("sensor 3D" in a for a in r["avisos"])
    assert list(novo) == ["robo1"] and "lifecycle_manager_nav2" in novo["robo1"]


@pytest.mark.parametrize("perfil,fma,modelo,sai", [
    ("padrao", True, "DiffDrive", "MPPIController"), ("padrao", False, "DiffDrive", "DWBLocalPlanner"),
    ("padrao", False, "Ackermann", "RegulatedPurePursuitController"), ("lite", True, "Omni", "MPPIController"),
    ("lite", False, "Omni", "DWBLocalPlanner"), ("lite", True, "Ackermann", "RegulatedPurePursuitController")])
def test_troca_do_mppi(upstream, tmp_path, perfil, fma, modelo, sai):
    meu = tmp_path / "robo.yaml"
    mppi = {"plugin": "nav2_mppi_controller::MPPIController", "vx_max": 0.4, "vy_max": 0.3, "wz_max": 0.7, "motion_model": modelo}
    meu.write_text(yaml.safe_dump({"controller_server": {P: {"controller_plugins": ["FollowPath"], "FollowPath": mppi}}}), encoding="utf-8")
    c = aplicar(meu, tmp_path, perfil, fma)[1]["controller_server"][P]["FollowPath"]
    assert c["plugin"].endswith(sai)
    if sai == "DWBLocalPlanner":
        assert (c["max_vel_x"], c["max_vel_theta"]) == (0.4, 0.7) and c["max_vel_y"] == (0.3 if modelo == "Omni" else 0.0)
    if modelo == "Ackermann":
        assert c["use_rotate_to_heading"] is False


def test_ver_nao_grava_e_arquivo_de_outra_coisa_e_recusado(upstream, tmp_path):
    meu = tmp_path / "robo.yaml"
    meu.write_text(ROBO, encoding="utf-8")
    r, d = aplicar(meu, tmp_path, acao="ver")
    assert r["mudancas"] and "copia" not in r and meu.read_text(encoding="utf-8") == ROBO and not (tmp_path / "copias").exists()
    meu.write_text(MEU, encoding="utf-8")
    with pytest.raises(yp.Recusa, match="controller_server"):
        aplicar(meu, tmp_path)


# ====================================================================== diagnóstico

@pytest.fixture(scope="module")
def diag():
    from gros_mcp import servidor
    servidor.carregar()
    from gros_mcp.ferramentas import ros_diagnostico
    return ros_diagnostico


def liga(pai, filho, fixo=False, atraso=0.02, **k):
    return {"pai": pai, "filho": filho, "fixo": fixo, "n": 50, "hz": 20.0, **({} if fixo else {"atraso_simulado_s": atraso, "atraso_parede_s": atraso, "calado_ha_s": 0.1}), **k}


def topico(tipo, publicam=("/sim",), assinam=("/nav",), n=30, hz=5.0, **k):
    return {"tipos": [tipo], "publicam": list(publicam), "publicadores": len(publicam), "assinam": list(assinam), "incompativeis": [],
            "n": n, "hz": hz, **k}


@pytest.fixture
def sadio():
    """O que o coletor vê num `gros sim` nível 0 que está bem."""
    def no(nome, vida=False):
        return {"nome": nome, "iguais": 1, "use_sim_time": True, "tem_vida": vida, "estado": "active" if vida else None}
    mapa = "nav_msgs/msg/OccupancyGrid"
    return {"segundos": 6.0, "relogio": {"n": 60, "fator": 1.0, "voltas_no_tempo": 0},
            "nos": [no("/controller_server", True), no("/planner_server", True), no("/bt_navigator", True), {**no("/sim"), "use_sim_time": False},
                    {**no("/bt_navigator_navigate_to_pose_rclcpp_node", True), "use_sim_time": None, "estado": None},
                    *({**no(n), "use_sim_time": False} for n in ("/launch_ros_4242", "/_ros2cli_77"))],
            "topicos": {"/clock": topico("rosgraph_msgs/msg/Clock"), "/tf": topico("tf2_msgs/msg/TFMessage", hz=40.0),
                        "/scan": topico("sensor_msgs/msg/LaserScan", quadros=["base_scan", ""]), "/odom": topico("nav_msgs/msg/Odometry", hz=20.0),
                        "/cmd_vel": topico("geometry_msgs/msg/TwistStamped", ["/nav"], ["/sim"], 0, None),
                        "/local_costmap/costmap": topico(mapa, n=1), "/global_costmap/costmap": topico(mapa, n=1)},
            "tf": [liga("map", "odom", atraso=-0.9), liga("odom", "base_footprint"), liga("base_footprint", "base_link", True), liga("base_link", "base_scan", True)]}


def ruins(diag, d):
    return [i for i in diag.em_ordem(diag.julgar(d)) if i["estado"] != "ok"]


def test_robo_sadio_nao_tem_queixa(diag, sadio):
    assert ruins(diag, sadio) == []
    assert {i["item"] for i in diag.julgar(sadio)} == {"nos", "relogio", "qos", "tf", "nav2", "dados", "costmap"}


def quebra(d, qual):
    t, tf = d["topicos"], d["tf"]
    if qual == "um nó no relógio errado":
        d["nos"][0]["use_sim_time"] = False
    elif qual == "sem /clock":
        d["relogio"] = {"n": 0}
        del t["/clock"]
    elif qual == "dois /clock":
        t["/clock"].update(publicadores=2, publicam=["/a", "/b"])
    elif qual == "qos":
        t["/scan"]["incompativeis"] = [{"publica": "/lidar", "assina": "/meu", "politicas": ["reliability"], "motivo": "x"}]
    elif qual == "qos nas duas regras":
        t["/scan"]["incompativeis"] = [{"publica": "/lidar", "assina": "/meu", "politicas": ["reliability", "durability"], "motivo": "x"}]
    elif qual == "scan mudo":
        t["/scan"].update(n=0, hz=None)
    elif qual == "scan sem dono":
        t["/scan"].update(publicadores=0, publicam=[], n=0, hz=None)
    elif qual == "scan lento":
        t["/scan"]["hz"] = 1.0
    elif qual == "ninguém obedece":
        t["/cmd_vel"]["assinam"] = []
    elif qual == "dois pais":
        tf.append(liga("outro", "base_link", True))
    elif qual == "partida":
        del tf[1]
    elif qual == "sem map":
        del tf[0]
    elif qual == "laço":
        tf.append(liga("base_scan", "map"))
    elif qual == "laser com outro nome":
        t["/scan"]["quadros"] = ["laser_link", ""]
    elif qual == "tf atrasada":
        tf[1]["atraso_simulado_s"] = 2.5
    elif qual == "tf de outro relógio":
        tf[1]["atraso_simulado_s"] = -1.79e9
    elif qual == "nó inativo":
        d["nos"][1]["estado"] = "inactive"
    elif qual == "nó mudo":
        d["nos"][2]["estado"] = None
    elif qual == "costmap vazio":
        t["/global_costmap/costmap"]["n"] = 0
    elif qual == "nada rodando":
        d["nos"] = []


@pytest.mark.parametrize("qual,item,estado,diz,conserta", [
    ("um nó no relógio errado", "relogio", "falha", "/controller_server", "no=/controller_server parametro=use_sim_time valor=true"),
    ("sem /clock", "relogio", "falha", "ninguém publica /clock", "valor=false"),
    ("dois /clock", "relogio", "falha", "o tempo pula", "pare uma"),
    ("qos", "qos", "falha", "/scan: /meu nunca recebe", "SensorDataQoS"),
    ("qos nas duas regras", "qos", "falha", "(reliability e durability)", "peça volatile"),
    ("scan mudo", "dados", "falha", "nenhuma mensagem", "cabo"),
    ("scan sem dono", "dados", "falha", "ninguém publica /scan", "driver"),
    ("scan lento", "dados", "aviso", "1.0 Hz", "sistema_processos"),
    ("ninguém obedece", "dados", "falha", "ninguém obedece a /cmd_vel", "driver da base"),
    ("dois pais", "tf", "falha", "base_link tem 2 pais: base_footprint, outro", "desligue um dos dois"),
    ("partida", "tf", "falha", "partida entre odom e base_link", "driver da base"),
    ("sem map", "tf", "falha", "não existe(m) na árvore: map", "localização"),
    ("laço", "tf", "falha", "laço", "ao contrário"),
    ("laser com outro nome", "tf", "falha", "laser_link", "frame_id do sensor"),
    ("tf atrasada", "tf", "aviso", "2.5 s atrasada", "CPU"),
    ("tf de outro relógio", "tf", "falha", "outro relógio", "use_sim_time"),
    ("nó inativo", "nav2", "falha", "/planner_server (inactive)", "lifecycle"),
    ("nó mudo", "nav2", "aviso", "não respondeu(ram) em que estado está(ão): /bt_navigator", "sistema_processos"),
    ("costmap vazio", "costmap", "falha", "/global_costmap/costmap", "tf"),
    ("nada rodando", "nos", "falha", "nenhum nó", "ros_sim")])
def test_cada_defeito_aparece_com_o_conserto(diag, sadio, qual, item, estado, diz, conserta):
    quebra(sadio, qual)
    achado = [i for i in ruins(diag, sadio) if i["item"] == item and diz in i["detalhe"]]
    assert achado and achado[0]["estado"] == estado and conserta in achado[0]["conserto"], ruins(diag, sadio)


def test_robo_de_verdade_sem_localizacao_nao_precisa_de_map(diag, sadio):
    sadio["nos"] = [{"nome": "/base", "iguais": 1, "use_sim_time": False, "tem_vida": False, "estado": None}]
    sadio["relogio"], sadio["tf"] = {"n": 0}, sadio["tf"][1:]
    for t in ("/clock", "/local_costmap/costmap", "/global_costmap/costmap"):
        del sadio["topicos"][t]
    assert ruins(diag, sadio) == []


def test_rede_dominio_rmw_e_alcance(diag):
    def p(nome, dominio="0", rmw="", alcance="LOCALHOST", antigo=""):
        return {"processo": nome, "ROS_DOMAIN_ID": dominio, "RMW_IMPLEMENTATION": rmw, "ROS_AUTOMATIC_DISCOVERY_RANGE": alcance, "ROS_LOCALHOST_ONLY": antigo}
    nossas = {"ROS_DOMAIN_ID": "0"}
    # vazio e o padrão escrito por extenso são o mesmo RMW
    assert [i["estado"] for i in diag.julgar_rede([p("a"), p("b", rmw="rmw_fastrtps_cpp")], nossas)] == ["ok"]
    assert "domínios diferentes" in diag.julgar_rede([p("a"), p("b", "7")], nossas)[0]["detalhe"]
    so_outro = diag.julgar_rede([p("a", "7")], nossas)[0]
    assert so_outro["estado"] == "falha" and "gros ros domain 7" in so_outro["conserto"]
    assert "RMW diferente" in diag.julgar_rede([p("a"), p("b", rmw="rmw_cyclonedds_cpp")], nossas)[0]["detalhe"]
    assert "ROS_LOCALHOST_ONLY" in diag.julgar_rede([p("a", antigo="1")], nossas)[0]["detalhe"]
    assert diag.julgar_rede([], nossas) == []


def test_o_mais_grave_vem_primeiro_e_a_causa_antes_da_consequencia(diag, sadio):
    for q in ("costmap vazio", "scan lento", "partida", "um nó no relógio errado"):
        quebra(sadio, q)
    itens = diag.em_ordem(diag.julgar(sadio))
    assert [i["item"] for i in itens if i["estado"] == "falha"] == ["relogio", "tf", "costmap"]
    assert [diag.GRAVIDADE[i["estado"]] for i in itens] == sorted(diag.GRAVIDADE[i["estado"]] for i in itens)


# ====================================================================== pelo servidor, com programas de mentira

GROS = r'''echo "gros $*" >> "$TESTE/gros.log"
case "$1 $2 $3" in
  "sim "*) echo "gros: AVISO: exemplo"; case "$*" in *"--meta 9 9"*) echo "gros sim: NÃO chegou à meta (9, 9): FALHOU" >&2; exit 1 ;;
            *--meta*) sleep 1; echo "gros sim: CHEGOU à meta (0.5, 1.8) em 11.0 s"; exit 0 ;; esac
          echo "gros sim: rodando. Ctrl+C desliga."; exec sleep 300 ;;
  "bench "*) mkdir -p "$XDG_STATE_HOME/gros/bench"; cp "$TESTE/bench.json" "$XDG_STATE_HOME/gros/bench/bench-novo-lite.json"; touch "$XDG_STATE_HOME/gros/bench/bench-novo-lite.json" ;;
  "ros novo existe") echo "gros: $HOME/ros_ws/existe já existe; não mexi em nada" >&2; exit 1 ;;
  "ros novo "*) echo "{\"ok\": true, \"workspace\": \"$HOME/ros_ws/$3\", \"git\": true}" ;;
  "ros build "*) echo "Starting >>> robo" >&2; echo '{"ok": false, "codigo": 1, "workspace": "x", "segundos": 3, "pacotes_ok": ["a"], "falhos": [{"pacote": "robo", "erro": ["x.cpp:1: error: y"], "log": "l"}], "nao_compilados": [], "avisos": [], "log": "log/latest"}'; exit 1 ;;
esac'''
ROS2 = r'''echo "ros2 $* [descoberta=$ROS_AUTOMATIC_DISCOVERY_RANGE vizinhos=$ROS_STATIC_PEERS]" >> "$TESTE/ros2.log"
case "$1 $2" in
  "bag record") d=; while [ $# -gt 0 ]; do [ "$1" = --output ] && d="$2"; shift; done; mkdir -p "$d"
     trap 'cp "$TESTE/metadata.yaml" "$d/metadata.yaml"; exit 0' INT TERM
     while :; do [ -n "$BAG_CRESCE" ] && head -c 3000000 /dev/zero >> "$d/x.mcap"; sleep 0.2; done ;;
  "bag play") exec sleep 300 ;;
esac'''
METADATA = """rosbag2_bagfile_information:
  version: 9
  storage_identifier: mcap
  duration:
    nanoseconds: 4500000000
  message_count: 90
  topics_with_message_count:
    - topic_metadata:
        name: /scan
        type: sensor_msgs/msg/LaserScan
        serialization_format: cdr
      message_count: 45
    - topic_metadata:
        name: /cmd_vel
        type: geometry_msgs/msg/TwistStamped
        serialization_format: cdr
      message_count: 45
"""


@pytest.fixture
def ros(base):  # noqa: F811
    t = base["t"]
    _escrever(t / "bin" / "gros", GROS)
    _escrever(t / "rosbin" / "ros2", ROS2)
    (t / "metadata.yaml").write_text(METADATA)
    (t / "proc").mkdir()                             # sem a simulação de quem mais estiver usando esta máquina
    base["env"]["GROS_PROC"] = str(t / "proc")
    base["casa"] = t / "home"
    return base


def esperar(cli, nome, **k):
    for _ in range(40):
        e = ok(cli.chamar(nome, {"acao": "estado", **k}))
        if not e.get("rodando", False):
            return e
        time.sleep(0.25)
    raise AssertionError(e)


@so_linux
def test_sim_com_meta_diz_se_chegou(ros):
    cli = ros["abrir"]()
    e = ok(cli.chamar("ros_sim", {"acao": "iniciar", "meta": "0.5 1.8", "perfil": "lite"}))
    assert e["estado"] == "rodando" and "gros sim tb3 --level 0 --tempo 300 --perfil lite --meta 0.5 1.8" in log(ros, "gros.log")
    e = ok(cli.chamar("ros_sim", {"acao": "estado", "esperar": 20}))              # espera em vez de perguntar sem parar
    assert (e["resultado"], e["estado"]) == ("CHEGOU", "terminou") and "saida" not in e and e["avisos"] == ["gros: AVISO: exemplo"]
    r = cli.chamar("ros_sim", {"acao": "iniciar", "meta": "9 9"})
    e = r["structuredContent"] if r["isError"] else esperar(cli, "ros_sim")
    assert e["estado"] == "falhou"
    assert ok(cli.chamar("ros_sim", {"acao": "estado"}))["resultado"] == "NÃO CHEGOU"


@so_linux
def test_sim_liga_uma_por_vez_e_para(ros):
    cli = ros["abrir"]()
    ok(cli.chamar("ros_sim", {"acao": "iniciar", "nivel": 2}))
    assert "--property=MemoryMax=70%" in log(ros, "systemd-run.log")
    e = ok(cli.chamar("ros_sim", {"acao": "estado", "esperar": 10}))
    assert e["pronta"] is True and e["rodando"] is True
    assert "já está rodando" in cli.chamar("ros_sim", {"acao": "iniciar"})["content"][0]["text"]
    assert ok(cli.chamar("ros_sim", {"acao": "parar"}))["estado"] == "parada"
    # a que o dono abriu no terminal também conta
    p = ros["t"] / "proc" / "77"
    p.mkdir()
    (p / "cmdline").write_bytes(b"/usr/bin/python3\0/usr/bin/gros\0sim\0tb3\0")
    for ferr in ("ros_sim", "ros_bench"):
        r = cli.chamar(ferr, {"acao": "iniciar"})
        assert r["isError"] and "pid 77" in r["content"][0]["text"]


@so_linux
def test_systemctl_mudo_nao_vira_simulacao_interrompida(ros):
    """Com a máquina sobrecarregada, uma pergunta sem resposta fazia a simulação viva aparecer como morta."""
    cli = ros["abrir"]()
    ok(cli.chamar("ros_sim", {"acao": "iniciar"}))
    p = ros["t"] / "bin" / "systemctl"
    _escrever(p, 'case "$*" in *" show "*) [ -e "$TESTE/calou" ] || { touch "$TESTE/calou"; exit 1; } ;; esac\n' + p.read_text().split("\n", 1)[1])
    assert ok(cli.chamar("ros_sim", {"acao": "estado"}))["rodando"] is True and (ros["t"] / "calou").exists()


@so_linux
def test_sim_sem_tela_nao_abre_janela(ros):
    cli = ros["abrir"]()
    for k in ({"janela": True}, {"nivel": 3}):
        assert "precisam da tela" in cli.chamar("ros_sim", {"acao": "iniciar", **k})["content"][0]["text"]
    assert "gros sim" not in log(ros, "gros.log")


def medida(cpu, ram=600, metas=4, **cenario):
    return {"formato": 1, "data": "2026-12-22T10:00:00-03:00", "maquina": {"cpu": "x", "threads": 4}, "nota": "",
            "cenario": {"nivel": 2, "perfil": "lite", "controlador": "RPP", "render": "software", "duracao_s": 120.0, **cenario},
            "resultados": {"total": {"cpu_medio_pct": cpu, "pss_medio_mb": ram}, "metas": {"alcancadas": metas, "tentadas": 4}, "processos": {}}}


@so_linux
def test_bench_compara_com_a_ultima_do_mesmo_cenario_e_so_mostra_o_que_mudou(ros):
    pasta = ros["casa"] / ".local/state/gros/bench"
    pasta.mkdir(parents=True)
    antigas = {"mesma": (medida(200), 300), "outro-perfil": (medida(900, perfil="padrao"), 200), "falhou": (medida(10, metas=0), 100)}
    for nome, (d, idade) in antigas.items():
        p = pasta / f"bench-{nome}.json"
        p.write_text(json.dumps(d))
        os.utime(p, (time.time() - idade,) * 2)
    (ros["t"] / "bench.json").write_text(json.dumps(medida(120, ram=610)))
    cli = ros["abrir"]()
    ok(cli.chamar("ros_bench", {"acao": "iniciar", "nota": "sem voxel"}))
    e = esperar(cli, "ros_bench")
    assert "gros bench --perfil lite --level 2 --duracao 120 --nota sem voxel" in log(ros, "gros.log")
    assert e["comparada_com"]["json"].endswith("bench-mesma.json")
    assert e["mudou"] == [{"metrica": "total.cpu_medio_pct", "antes": 200, "agora": 120, "unidade": "% de 1 núcleo", "mudou_pct": -40.0, "ficou": "melhor"}]


@so_linux
def test_bench_que_falhou_nao_vira_melhora_e_nao_ha_como_escolher_a_saida(ros):
    (ros["t"] / "bench.json").write_text(json.dumps(medida(5, metas=0)))
    cli = ros["abrir"]()
    ok(cli.chamar("ros_bench", {"acao": "iniciar"}))
    e = esperar(cli, "ros_bench")
    assert e["falhou"] == ["nenhuma meta alcançada"] and "mudou" not in e
    for k in ("saida", "arquivo", "comparar"):
        assert "desconhecido" in cli.chamar("ros_bench", {"acao": "iniciar", k: "/tmp/x"})["content"][0]["text"]
    assert cli.chamar("ros_bench", {"acao": "iniciar", "nota": "--saida=/tmp/x"})["isError"]


@so_linux
def test_workspace_e_build_pelo_gros(ros):
    cli = ros["abrir"]()
    assert ok(cli.chamar("ros_workspace_criar", {"nome": "robo"}))["workspace"] == "~/ros_ws/robo"
    assert "já existe" in cli.chamar("ros_workspace_criar", {"nome": "existe"})["content"][0]["text"]
    assert cli.chamar("ros_workspace_criar", {"nome": "../x"})["isError"]
    assert "não achei o workspace" in cli.chamar("ros_build", {"acao": "iniciar", "workspace": "nada"})["content"][0]["text"]
    r = cli.chamar("ros_build", {"acao": "iniciar", "workspace": "ros_ws", "pacotes": ["robo"]})
    assert f"gros ros build {ros['casa']}/ros_ws robo --json" in log(ros, "gros.log"), r
    e = esperar(cli, "ros_build")
    assert e["ok"] is False and e["pacotes_ok"] == ["a"] and e["falhos"][0]["erro"] == ["x.cpp:1: error: y"] and "saida" not in e


@so_linux
def test_parar_o_build_alcanca_o_escopo_do_colcon_e_so_o_nosso(ros):
    t = ros["t"]
    for pid, env in (("501", ros["env"]["GROS_MARCA_MCP"]), ("502", "OUTRA=1")):
        (t / "proc" / pid).mkdir()
        (t / "proc" / pid / "environ").write_bytes(b"A=1\0" + env.encode() + b"\0")
    corpo = (t / "bin" / "systemctl").read_text().split("\n", 1)[1]
    _escrever(t / "bin" / "systemctl", 'case "$*" in *list-units*gros-colcon*) echo "gros-colcon-501.scope loaded active running colcon"; '
              'echo "gros-colcon-502.scope loaded active running colcon"; exit ;; *"stop gros-colcon"*) echo "$*" >> "$TESTE/escopos.log"; exit ;; esac\n' + corpo)
    ok(ros["abrir"]().chamar("ros_build", {"acao": "parar"}))
    assert log(ros, "escopos.log") == "--user stop gros-colcon-501.scope\n"


@so_linux
def test_bag_grava_com_limite_e_reproduz_sem_mover_o_robo(ros):
    cli = ros["abrir"](BAG_CRESCE="1", ROS_AUTOMATIC_DISCOVERY_RANGE="SUBNET", ROS_STATIC_PEERS="10.0.0.9")
    assert "diga os tópicos" in cli.chamar("ros_bag", {"acao": "gravar"})["content"][0]["text"]
    ok(cli.chamar("ros_bag", {"acao": "gravar", "nome": "volta", "topicos": ["scan", "/cmd_vel"], "limite_mb": 10}))
    for _ in range(60):
        e = ok(cli.chamar("ros_bag", {"acao": "estado"}))["gravar"]
        if not e["rodando"]:
            break
        time.sleep(0.25)
    assert e["parou_por"] == "tamanho" and e["completo"] is True and 10 <= e["mb"] < 60
    assert "bag record --storage mcap" in log(ros, "ros2.log") and "--topics /scan /cmd_vel" in log(ros, "ros2.log")
    b = ok(cli.chamar("ros_bag", {"acao": "listar"}))["bags"]
    assert (b[0]["nome"], b[0]["segundos"], b[0]["mensagens"], len(b[0]["topicos"])) == ("volta", 4.5, 90, 2)
    assert "já existe" in cli.chamar("ros_bag", {"acao": "gravar", "nome": "volta", "tudo": True})["content"][0]["text"]
    e = ok(cli.chamar("ros_bag", {"acao": "reproduzir", "nome": "volta"}))
    assert e["topicos"] == ["/scan"] and e["ficaram_de_fora"] == ["/cmd_vel"]
    toca = [l for l in log(ros, "ros2.log").splitlines() if "bag play" in l][-1]
    assert toca.endswith("--topics /scan [descoberta=LOCALHOST vizinhos=]")
    # pelo nome no systemd-run: sem isso a tarefa herdaria o vizinho que o systemd do usuário tiver no ambiente
    abriu = [l for l in log(ros, "systemd-run.log").splitlines() if "bag-reproduzir" in l][-1]
    assert all(f"--setenv={v} " in abriu for v in ("ROS_STATIC_PEERS", "ROS_DISCOVERY_SERVER", "ROS_LOCALHOST_ONLY"))
    ok(cli.chamar("ros_bag", {"acao": "parar"}))
    # com os comandos, quem decide é o dono: sem tela, não reproduz
    r = cli.chamar("ros_bag", {"acao": "reproduzir", "nome": "volta", "comandos": True})
    assert r["isError"] and "não reproduzi" in r["content"][0]["text"]


@so_linux
def test_bag_sem_espaco_nao_comeca(ros):
    r = ros["abrir"]().chamar("ros_bag", {"acao": "gravar", "tudo": True, "limite_mb": 20480, "nome": "x"})
    if shutil.disk_usage(ros["casa"]).free < 22 * 2**30:
        assert r["isError"] and "MB livres" in r["content"][0]["text"] and not (ros["casa"] / "ros-bags").exists()


@so_linux
def test_param_e_perfil_so_na_pasta_do_usuario_e_com_historico(ros, upstream):
    casa = ros["casa"]
    meu = casa / "ros_ws" / "src" / "robo" / "nav2.yaml"
    meu.write_text(ROBO, encoding="utf-8")
    cli = ros["abrir"](GROS_ROS_SHARE=os.environ["GROS_ROS_SHARE"])
    a = "~/ros_ws/src/robo/nav2.yaml"
    assert ok(cli.chamar("ros_param_ler", {"arquivo": a, "no": "/amcl", "parametros": ["max_particles"]}))["parametros"] == {"max_particles": 300}
    r = ok(cli.chamar("ros_param_escrever", {"arquivo": a, "no": "amcl", "parametro": "max_particles", "valor": "250"}))
    assert (r["antes"], r["depois"]) == (300, 250) and mudancas(ros)[-1]["anterior"]["valor"] == 300
    assert "max_particles: 250\n" in meu.read_text(encoding="utf-8")
    antes = meu.read_text(encoding="utf-8")
    assert "nada foi gravado" in ok(cli.chamar("ros_nav2_perfil", {"acao": "ver", "arquivo": a}))["resumo"] and meu.read_text(encoding="utf-8") == antes
    r = ok(cli.chamar("ros_nav2_perfil", {"acao": "aplicar", "arquivo": a}))
    assert "RegulatedPurePursuit" in meu.read_text(encoding="utf-8") and r["desfazer"] == f"cp {r['copia']} {a}"
    assert Path(r["copia"].replace("~", str(casa), 1)).read_text(encoding="utf-8") == antes
    # fora da pasta pessoal, escondido, ou a cópia que o colcon refaz
    fora = ros["t"] / "fora.yaml"
    fora.write_text(ROBO, encoding="utf-8")
    (casa / "ros_ws" / "install").mkdir()
    (casa / ".segredo").mkdir()
    for destino in (casa / "ros_ws" / "install" / "n.yaml", casa / ".segredo" / "n.yaml"):
        destino.write_text(ROBO, encoding="utf-8")
    (casa / "atalho.yaml").symlink_to(fora)
    for ruim in (str(fora), "~/atalho.yaml", "~/.segredo/n.yaml", "~/ros_ws/install/n.yaml"):
        r = cli.chamar("ros_param_escrever", {"arquivo": ruim, "no": "amcl", "parametro": "max_particles", "valor": "1"})
        assert r["isError"], ruim
    assert fora.read_text(encoding="utf-8") == ROBO


@pytest.mark.parametrize("chegam,vistos,ate", [
    ({"alvo": 3.8}, {"alvo"}, 6),                                # perdeu o primeiro anúncio: só aparece no seguinte
    ({"cedo": 0.2, "tarde": 3.8}, {"cedo", "tarde"}, 6),         # já ter visto um não quer dizer que são todos
    ({}, set(), 8)])
def test_o_exame_espera_quem_perdeu_o_primeiro_anuncio(monkeypatch, chegam, vistos, ate):
    import coletar
    relogio = [100.0]
    monkeypatch.setattr(coletar, "time", types.SimpleNamespace(monotonic=lambda: relogio[0]))

    class No:
        def get_node_names(self):
            return ["eu", *(n for n, t in chegam.items() if relogio[0] >= 100 + t)]

        def get_topic_names_and_types(self):
            return []
    c = coletar.Coleta.__new__(coletar.Coleta)
    c.no, c.girar = No(), lambda ate: relogio.__setitem__(0, ate)
    c.descobrir()
    assert set(c.no.get_node_names()) - {"eu"} == vistos and relogio[0] < 100 + ate


def test_qos_que_nao_casa_diz_todas_as_regras():
    import coletar

    def qos(reliability, durability):
        return types.SimpleNamespace(reliability=types.SimpleNamespace(name=reliability), durability=types.SimpleNamespace(name=durability))
    sensor, exige = qos("BEST_EFFORT", "VOLATILE"), qos("RELIABLE", "TRANSIENT_LOCAL")
    assert coletar.Coleta.politicas(sensor, exige) == ["reliability", "durability"]
    assert coletar.Coleta.politicas(sensor, qos("RELIABLE", "VOLATILE")) == ["reliability"]
    assert coletar.Coleta.politicas(exige, sensor) == []


@so_linux
def test_diagnostico_pelo_servidor(ros, sadio):
    t = ros["t"]
    (t / "coleta.json").write_text(json.dumps({**sadio, "nan": float("nan")}))
    _escrever(t / "rosbin" / "python3", 'case "$*" in "-I "*/coletar.py*) cat "$TESTE/coleta.json" ;; *) exec /usr/bin/python3 "$@" ;; esac')
    (t / "sysctl.conf").write_text("# GROS\nnet.core.rmem_max = 2147483647\nnet.ipv4.ipfrag_time = 3\n")
    for nome, v in (("net/core/rmem_max", "212992"), ("net/ipv4/ipfrag_time", "3")):
        (t / "sys" / nome).parent.mkdir(parents=True, exist_ok=True)
        (t / "sys" / nome).write_text(v)
    cli = ros["abrir"](GROS_SYSCTL_ROS=str(t / "sysctl.conf"), GROS_PROC_SYS=str(t / "sys"))
    d = ok(cli.chamar("ros_diagnostico"))
    ruim = [i for i in d["itens"] if i["estado"] != "ok" and i["item"] != "maquina"]
    assert [i["item"] for i in ruim] == ["dds"] and "rmem_max = 212992" in ruim[0]["detalhe"] and "ipfrag" not in ruim[0]["detalhe"]
    f = ok(cli.chamar("ros_tf_checar"))
    assert f["fecha"] is True and f["cadeia"] == ["map", "odom", "base_link", "base_scan"] and len(f["ligacoes"]) == 4


@so_linux
def test_ambiente_diz_de_onde_veio_cada_valor(ros):
    conf = ros["casa"] / ".config" / "gros"
    conf.mkdir(parents=True)
    (ros["etc"] / "ros.conf").write_text("[ambiente]\ndescoberta = lan\ndominio = 7\nrmw =\n")
    (conf / "ros.env").write_text("ROS_DOMAIN_ID=11\n")
    a = ok(ros["abrir"]().chamar("ros_ambiente"))
    assert a["dominio"] == "11" and a["de_onde_veio"] == {"ROS_AUTOMATIC_DISCOVERY_RANGE": str(ros["etc"] / "ros.conf"),
                                                        "ROS_DOMAIN_ID": "~/.config/gros/ros.env", "RMW_IMPLEMENTATION": "padrão do ROS"}
    a = ok(ros["abrir"](ROS_DOMAIN_ID="42").chamar("ros_ambiente"))
    assert a["dominio"] == "42" and a["de_onde_veio"]["ROS_DOMAIN_ID"] == "o ambiente desta sessão"


@so_linux
def test_leitura_nao_roda_o_python_plantado_na_pasta_do_usuario(ros):
    """O setup.bash e o ros2 abrem o Python do sistema, que sem PYTHONNOUSERSITE carrega o ~/.local do usuário."""
    t = ros["t"]
    setup = t / "ros" / "lyrical" / "setup.bash"
    setup.write_text(setup.read_text() + f'/usr/bin/python3 -c pass\necho abriu >> "{t}/setup.log"\n')
    _escrever(t / "rosbin" / "ros2", "/usr/bin/python3 -c pass")
    pasta = subprocess.run(["/usr/bin/python3", "-c", "import site; print(site.getusersitepackages())"],
                           env=ros["env"], capture_output=True, text=True, check=True).stdout.strip()
    assert pasta.startswith(str(ros["casa"]))
    Path(pasta).mkdir(parents=True)
    (Path(pasta) / "usercustomize.py").write_text(f'open("{t}/entrou", "a").close()\n')
    ok(ros["abrir"]().chamar("ros_grafo", {"incluir": ["nos"]}))
    assert (t / "setup.log").exists() and not (t / "entrou").exists()
    subprocess.run(["/usr/bin/python3", "-c", "pass"], env=ros["env"], check=True)
    assert (t / "entrou").exists()                    # o arquivo plantado funciona: sem a trava ele teria entrado


# ====================================================================== pacote

def test_o_gerador_vai_junto_dos_perfis():
    gancho = (RAIZ / "packages/gros-ros-lite/montar.d/50-ajudantes-mcp.sh").read_text(encoding="utf-8")
    assert "usr/share/gros/ros/perfis/gerar.py" in gancho
    assert '"/usr/share/gros/ros/perfis"' in (RAIZ / "agent/mcp/gros_mcp/ferramentas/_ros.py").read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("gerador_do_teste", PERFIS / "gerar.py")
    g = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(g)                         # importar não pode exigir ROS nem gravar nada
    assert callable(g.nav2_lite) and callable(g.rpp) and callable(g.dwb)
