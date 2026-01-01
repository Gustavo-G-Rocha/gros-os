#!/usr/bin/env python3
"""Gera os perfis do GROS a partir dos arquivos REAIS do ROS 2 instalado (plano 7.5).

    python3 ros/perfis/gerar.py                  # reescreve ros/perfis/{lite,padrao}/ a partir de /opt/ros/lyrical
    python3 ros/perfis/gerar.py --conferir       # só confere se o que está no git bate com a geração (teste)
    python3 ros/perfis/gerar.py --largura-local 2 --saida /tmp/x   # variante para medir (achado 8 do STATUS)

Roda na forja (precisa do ROS instalado e do PyYAML). O resultado vai para o git; o pacote gros-ros-lite
instala em /usr/share/gros/ros/perfis. Cada mudança abaixo cita a linha da tabela 7.5 do plano mestre.
Se o upstream mudar de um jeito que este script não reconhece, ele PARA com erro (não gera às cegas).
"""
import argparse
import copy
import math
import os
import re
import sys
import tempfile
from pathlib import Path

import yaml

AQUI = Path(__file__).resolve().parent
PADRAO = Path("/opt/ros/lyrical/share")
SHARE = Path(os.environ.get("GROS_ROS_SHARE", PADRAO))      # outra árvore: .deb novos só extraídos (dpkg -x)

# Decisão do achado 8 do STATUS (largura do costmap local é inteira): medida em 23/11/2026, ver docs/adr/0009.
LARGURA_LOCAL_LITE = 3


def versao(pacote):
    xml = (SHARE / pacote / "package.xml").read_text(encoding="utf-8")
    return re.search(r"<version>([^<]+)</version>", xml).group(1)


def cabecalho(origem, pacote, extra=""):
    origem = PADRAO / origem.relative_to(SHARE)      # o cabeçalho não depende de onde o ROS foi lido
    return (f"# GERADO por ros/perfis/gerar.py — NÃO edite à mão (mude o gerador e rode de novo).\n"
            f"# Origem: {origem.as_posix()} ({pacote} {versao(pacote)}).\n{extra}")


ORIGEM = re.compile(rb"(Origem: \S+ \(\w+ )([^)\s]+)\)")


def sem_versao(dados):
    """O arquivo sem o número da versão do cabeçalho: o ROS atualiza os pacotes todo mês, quase sempre sem tocar
    no que o perfil usa. O --conferir acusa mudança de conteúdo, não de número."""
    return ORIGEM.sub(rb"\1-)", dados)


class Yaml(yaml.SafeDumper):
    """Despeja listas curtas em uma linha, como no arquivo original."""


def _lista(dumper, dados):
    simples = all(isinstance(x, (str, int, float, bool)) for x in dados)
    return dumper.represent_sequence("tag:yaml.org,2002:seq", dados, flow_style=simples)


Yaml.add_representer(list, _lista)


def despejar(dados):
    return yaml.dump(dados, Dumper=Yaml, sort_keys=False, allow_unicode=True, width=120)


def exigir(cond, msg):
    if not cond:
        sys.exit(f"gerar.py: o upstream mudou e eu não reconheço mais: {msg}")


# ------------------------------------------------------------------ Nav2

def rpp(desired):
    """Regulated Pure Pursuit (tabela 7.5: 'Controlador: MPPI ou DWB → Regulated Pure Pursuit').
    Nomes conferidos contra a libnav2_regulated_pure_pursuit_controller.so do Lyrical; valores do guia do Nav2."""
    return {
        "plugin": "nav2_regulated_pure_pursuit_controller::RegulatedPurePursuitController",
        "max_linear_vel": desired,       # no Lyrical, 'desired_linear_vel' virou 'max_linear_vel' (aviso no log)
        "lookahead_dist": 0.4,           # o guia usa 0,6: corta a curva por dentro e come a folga (ADR 0009, achado 8)
        "min_lookahead_dist": 0.3,
        "max_lookahead_dist": 0.9,
        "lookahead_time": 1.5,
        "rotate_to_heading_angular_vel": 1.8,
        "use_velocity_scaled_lookahead_dist": False,
        "min_approach_linear_velocity": 0.05,
        "approach_velocity_scaling_dist": 0.6,
        "use_collision_detection": True,
        "max_allowed_time_to_collision_up_to_carrot": 1.0,
        "use_regulated_linear_velocity_scaling": True,
        "use_fixed_curvature_lookahead": False,
        "curvature_lookahead_dist": 0.25,
        "use_cost_regulated_linear_velocity_scaling": False,
        "regulated_linear_scaling_min_radius": 0.9,
        "regulated_linear_scaling_min_speed": 0.25,
        "use_rotate_to_heading": True,
        "allow_reversing": False,
        "rotate_to_heading_min_angle": 0.785,
        "max_angular_accel": 3.2,
    }


def dwb(vmax):
    """DWB: o outro controlador 'típico' da tabela 7.5. Só para o perfil padrão em CPU sem AVX/FMA
    (o MPPI do Lyrical é compilado com AVX+FMA e morre com SIGILL — ADR 0009). Valores do nav2_params.yaml
    clássico do TB3 (nomes conferidos contra libdwb_core/libdwb_critics do Lyrical)."""
    return {
        "plugin": "dwb_core::DWBLocalPlanner",
        "debug_trajectory_details": False,
        "min_vel_x": 0.0, "min_vel_y": 0.0, "max_vel_x": vmax, "max_vel_y": 0.0, "max_vel_theta": 1.0,
        "min_speed_xy": 0.0, "max_speed_xy": vmax, "min_speed_theta": 0.0,
        "acc_lim_x": 2.5, "acc_lim_y": 0.0, "acc_lim_theta": 3.2,
        "decel_lim_x": -2.5, "decel_lim_y": 0.0, "decel_lim_theta": -3.2,
        "vx_samples": 20, "vy_samples": 5, "vtheta_samples": 20,
        "sim_time": 1.7, "linear_granularity": 0.05, "angular_granularity": 0.025,
        "xy_goal_tolerance": 0.25, "trans_stopped_velocity": 0.25,
        "short_circuit_trajectory_evaluation": True,
        "critics": ["RotateToGoal", "Oscillation", "BaseObstacle", "GoalAlign", "PathAlign", "PathDist", "GoalDist"],
        "BaseObstacle.scale": 0.02,
        "PathAlign.scale": 32.0, "PathAlign.forward_point_distance": 0.1,
        "GoalAlign.scale": 24.0, "GoalAlign.forward_point_distance": 0.1,
        "PathDist.scale": 32.0, "GoalDist.scale": 24.0,
        "RotateToGoal.scale": 32.0, "RotateToGoal.slowing_factor": 5.0, "RotateToGoal.lookahead_time": -1.0,
    }


def prazo_do_servidor(p):
    """20 ms é o quanto a árvore de comportamento espera o "recebi" de cada servidor de ação. Com a CPU disputada ele
    não vem a tempo e a meta é abortada (erros 107 e 207), medido na forja (ADR 0009, achado 6). Esperar mais não
    trava a árvore: o nó responde RUNNING enquanto isso."""
    bt = p["bt_navigator"]["ros__parameters"]
    exigir(bt["default_server_timeout"] == 20, "default_server_timeout != 20")
    bt["default_server_timeout"] = 1000


# Limpar um mapa de custo (é o que a árvore de comportamento faz para se recuperar) deixa ele sem valer até a próxima
# atualização, até um ciclo inteiro depois; quem espera por ele tem de esperar mais que um ciclo. 1,5 é a folga que o
# upstream dá ao mapa local (0,30 s para um ciclo de 0,20 s). ADR 0009, achado 7.
FOLGA_CICLOS = 1.5


def prazos_dos_mapas(p):
    """Acerta os prazos que dependem da frequência dos mapas de custo. Chamar depois de mudar as frequências."""
    ctl, pla = p["controller_server"]["ros__parameters"], p["planner_server"]["ros__parameters"]
    exigir((ctl["costmap_update_timeout"], pla["costmap_update_timeout"], ctl["failure_tolerance"]) == (0.3, 1.0, 0.3),
           "prazos dos mapas de custo")
    local, glob = (FOLGA_CICLOS / p[m][m]["ros__parameters"]["update_frequency"] for m in ("local_costmap", "global_costmap"))
    ctl["costmap_update_timeout"] = round(local, 2)
    pla["costmap_update_timeout"] = round(glob, 2)
    # o controlador vê "colisão" no mapa local: só desiste depois de ver um mapa mais novo que o da primeira queixa
    ctl["failure_tolerance"] = round(local, 2)
    # enquanto o controlador espera, o suavizador repete a última velocidade: a espera tem de acabar antes do prazo dele
    exigir(local < p["velocity_smoother"]["ros__parameters"]["velocity_timeout"], "prazo do suavizador de velocidade")


# Com 3,0 (upstream) a célula encostada no obstáculo custa quase o mesmo que a do meio da passagem, e a 0,10 m só há uma ou
# duas células entre uma e outra: o planejador corta por ela. Com 10 ela custa quase o dobro. ADR 0009, achado 8.
QUEDA_DO_CUSTO_GLOBAL = 10.0


def folga_do_mapa_grosso(glo):
    """A 0,10 m a distância é medida entre centros de célula, e o canto do obstáculo está meia diagonal mais perto. Sem somar
    isso ao raio, o plano passa onde o robô não cabe, e o controlador, que olha o mapa local de 0,05 m, para no meio."""
    exigir(glo["robot_radius"] == 0.22, "raio do robô no costmap global")
    exigir(glo["inflation_layer"]["cost_scaling_factor"] == 3.0, "inflação do costmap global")
    glo["robot_radius"] = round(glo["robot_radius"] + glo["resolution"] * math.sqrt(2) / 2, 2)
    glo["inflation_layer"]["cost_scaling_factor"] = QUEDA_DO_CUSTO_GLOBAL


def nav2_lite(base, largura):
    p = copy.deepcopy(base)
    prazo_do_servidor(p)
    ctl = p["controller_server"]["ros__parameters"]
    exigir(ctl.get("controller_frequency") == 20.0, "controller_frequency != 20")
    exigir(ctl["FollowPath"]["plugin"] == "nav2_mppi_controller::MPPIController", "FollowPath não é MPPI")
    vmax = ctl["FollowPath"]["vx_max"]
    ctl["controller_frequency"] = 10.0                                  # 7.5: 20 Hz → 10 Hz
    ctl["FollowPath"] = rpp(vmax)                                       # 7.5: MPPI → RPP

    loc = p["local_costmap"]["local_costmap"]["ros__parameters"]
    exigir((loc["update_frequency"], loc["publish_frequency"]) == (5.0, 2.0), "frequências do costmap local")
    exigir((loc["width"], loc["height"]) == (3, 3), "tamanho do costmap local")
    exigir(loc["plugins"] == ["voxel_layer", "inflation_layer"], "camadas do costmap local")
    loc["update_frequency"], loc["publish_frequency"] = 3.0, 1.0       # 7.5: 5/2 Hz → 3/1 Hz
    loc["width"] = loc["height"] = largura                              # 7.5: 3×3 → 2,5×2,5 não existe (inteiro)
    voxel = loc.pop("voxel_layer")
    loc["obstacle_layer"] = {                                           # 7.5: voxel → obstáculo 2D (LiDAR 2D)
        "plugin": "nav2_costmap_2d::ObstacleLayer",
        "enabled": True,
        "observation_sources": voxel["observation_sources"],
        "scan": voxel["scan"],
    }
    loc["plugins"] = ["obstacle_layer", "inflation_layer"]

    glo = p["global_costmap"]["global_costmap"]["ros__parameters"]
    exigir((glo["update_frequency"], glo["resolution"]) == (1.0, 0.05), "costmap global")
    glo["update_frequency"] = 0.5                                       # 7.5: 1 Hz → 0,5 Hz
    glo["resolution"] = 0.10                                            # 7.5: 0,05 → 0,10 m (ver ADR 0009)

    folga_do_mapa_grosso(glo)
    prazos_dos_mapas(p)

    amcl = p["amcl"]["ros__parameters"]
    exigir((amcl["max_particles"], amcl["min_particles"]) == (2000, 500), "partículas do AMCL")
    amcl["max_particles"], amcl["min_particles"] = 500, 200             # 7.5: 2000 → 500

    vs = p["velocity_smoother"]["ros__parameters"]
    exigir(vs["smoothing_frequency"] == 20.0, "suavizador de velocidade")
    vs["smoothing_frequency"] = 10.0                                    # 7.5: 20 Hz → 10 Hz

    # PC fraco/ocupado: o gerente de ciclo de vida desiste da subida se um servidor não responder em 4 s
    # ("unable to be reached after 4.00s by bond … Aborting bringup", visto na forja). 10 s no lite.
    exigir("lifecycle_manager_nav2" not in p, "lifecycle_manager_nav2 já tem parâmetros no upstream")
    p["lifecycle_manager_nav2"] = {"ros__parameters": {"bond_timeout": 10.0}}

    lb = p["loopback_simulator"]["ros__parameters"]                     # nível 0 coerente com o LiDAR lite
    exigir(abs(lb["scan_angle_increment"] - 0.02617) < 1e-6, "loopback: incremento do scan")
    lb["scan_angle_increment"] = 0.0349                                 # 240 → 180 feixes
    lb["scan_publish_dur"] = 0.2                                        # scan a 5 Hz (o LiDAR do TB3)
    # o loopback mede no próprio mapa de 0,10 m: com o ruído dele (1 cm) o ponto da borda cai na célula vizinha e o obstáculo
    # engorda 10 cm no mapa global (ADR 0009, achado 8)
    exigir("scan_noise_std" not in lb, "loopback: ruído do scan já vem definido")
    lb["scan_noise_std"] = 0.0
    return p


def nav2_padrao_sem_fma(base):
    p = copy.deepcopy(base)
    prazo_do_servidor(p)
    ctl = p["controller_server"]["ros__parameters"]
    exigir(ctl["FollowPath"]["plugin"] == "nav2_mppi_controller::MPPIController", "FollowPath não é MPPI")
    ctl["FollowPath"] = dwb(ctl["FollowPath"]["vx_max"])
    return p


# ------------------------------------------------------------------ RViz leve

RVIZ_DESLIGAR = {"Amcl Particle Swarm", "VoxelGrid", "Downsampled Costmap", "Bumper Hit", "MarkerArray",
                 "Trajectories", "Realsense", "RealsenseCamera", "RealsenseDepthImage", "RobotModel"}


def rviz_leve(base):
    r = copy.deepcopy(base)
    vistos = set()

    def andar(displays):
        for d in displays:
            if d.get("Name") in RVIZ_DESLIGAR:
                d["Enabled"] = False
                vistos.add(d["Name"])
            if "Displays" in d:
                andar(d["Displays"])

    vis = r["Visualization Manager"]
    andar(vis["Displays"])
    exigir({"Amcl Particle Swarm", "VoxelGrid", "MarkerArray"} <= vistos, "displays do RViz")
    exigir(vis["Global Options"]["Frame Rate"] == 30, "taxa de quadros do RViz")
    vis["Global Options"]["Frame Rate"] = 10
    return r


# ------------------------------------------------------------------ Gazebo (TB3)

def trocar(texto, antes, depois, vezes=1):
    n = texto.count(antes)
    exigir(n == vezes, f"esperava {vezes}× {antes!r}, achei {n}")
    return texto.replace(antes, depois)


def mundo_tb3_lite(texto):
    t = trocar(texto, '<xacro:arg name="headless" default="true"/>',
               '<xacro:arg name="headless" default="true"/>\n  <xacro:arg name="render_engine" default="ogre2"/>')
    t = trocar(t, "<render_engine>ogre2</render_engine>", "<render_engine>$(arg render_engine)</render_engine>")
    t = trocar(t, "<physics name='3ms' type='ode'>", "<physics name='4ms' type='ode'>")   # 7.5: passo 4 ms
    t = trocar(t, "<max_step_size>0.003</max_step_size>", "<max_step_size>0.004</max_step_size>")
    return t


def robo_tb3_lite(texto):
    t = trocar(texto, "<samples>360</samples>", "<samples>180</samples>")                # 7.5: 360 → 180
    exigir(t.count("<update_rate>5</update_rate>\n          <topic>$(arg namespace)/scan</topic>") == 1,
           "taxa do LiDAR do TB3")                                                         # 7.5: 5 Hz (já é)
    t = trocar(t, "<visualize>true</visualize>", "<visualize>false</visualize>")
    t = trocar(t, "<update_rate>200</update_rate>", "<update_rate>50</update_rate>")        # IMU (o Nav2 do TB3 não usa)
    # 7.5: câmera desligada — o sensor de profundidade é renderizado mesmo sem ponte para o ROS
    m = re.search(r'\n[ \t]*<sensor name="intel_realsense_r200_depth" type="depth">.*?</sensor>', t, flags=re.S)
    exigir(m is not None, "sensor de profundidade do TB3")
    t = t[:m.start()] + "\n        <!-- GROS lite: câmera de profundidade removida (plano 7.5) -->" + t[m.end():]
    return t


# ------------------------------------------------------------------ TurtleBot 4 (ADR 0049)

def corpo(xacro):
    """O miolo de um arquivo xacro: sem a declaração XML e sem o <robot> de fora."""
    m = re.search(r"<robot\b[^>]*>\n?(.*)</robot>\s*$", xacro, flags=re.S)
    exigir(m is not None, "arquivo xacro sem <robot>")
    return m.group(1).strip("\n")


def robo_tb4_lite(desc):
    """O TB4 do nav2_minimal_tb4_description com os sensores da tabela 7.5, num arquivo só: os três arquivos que mudam
    (base, LiDAR e câmera) entram no lugar dos <xacro:include> deles; o resto continua vindo do pacote."""
    def ler(nome):
        return (desc / "urdf" / nome).read_text(encoding="utf-8")
    base = trocar(ler("icreate/create3.urdf.xacro"), '<xacro:imu_sensor gazebo="$(arg gazebo)"',
                  '<xacro:imu_sensor update_rate="50" gazebo="$(arg gazebo)"')               # 200 → 50 Hz, como o TB3
    lidar = trocar(ler("sensors/rplidar.urdf.xacro"), 'update_rate="10.0" visualize="true"',
                   'update_rate="5.0" visualize="false"')                                     # 7.5: 10 → 5 Hz
    lidar = trocar(lidar, 'h_samples="360"', 'h_samples="180"')                              # 7.5: 360 → 180
    cam = ler("sensors/oakd.urdf.xacro")
    m = re.search(r'\n[ \t]*<sensor name="rgbd_camera" type="rgbd_camera">.*?</sensor>', cam, flags=re.S)
    exigir(m is not None, "câmera do TB4")
    cam = cam[:m.start()] + "\n    <!-- GROS lite, câmera RGB-D removida (plano 7.5) -->" + cam[m.end():]
    cam = trocar(cam, '<mesh filename="package://nav2_minimal_tb4_description/meshes/${name}_${model}.dae" scale="1 1 1" />',
                 '<box size="${collision_length_x} ${collision_length_y} ${collision_length_z}"/>')   # malha de 12 MB
    t = ler("standard/turtlebot4.urdf.xacro")
    for nome, texto in (("icreate/create3", base), ("sensors/rplidar", lidar), ("sensors/oakd", cam)):
        t = trocar(t, f'  <xacro:include filename="$(find nav2_minimal_tb4_description)/urdf/{nome}.urdf.xacro" />',
                   f"  <!-- {nome}.urdf.xacro, com os sensores do perfil lite -->\n{corpo(texto)}\n")
    return t


def mundo_tb4_nivel1(tb3):
    """O mundo do nível 1 é o do TB3; só o robô muda (medidas do create3.urdf.xacro e do turtlebot4.urdf.xacro)."""
    raio = 0.17                                                      # corpo de 16,4 cm + para-choque
    pontos = " ".join(f"<pt>{round(raio * math.cos(a), 3) + 0.0:.3f} {round(raio * math.sin(a), 3) + 0.0:.3f}</pt>"
                      for a in (2 * math.pi * i / 12 for i in range(12)))
    t = trocar(tb3, "TurtleBot 3 Waffle (medidas do gz_waffle.sdf do nav2_minimal_tb3_sim)",
               "TurtleBot 4 (medidas do nav2_minimal_tb4_description)")
    t = trocar(t, "gros_tb3_lite", "gros_tb4_lite", 2)
    t = trocar(t, 'name="tb3"', 'name="tb4"')
    for lado in ("l", "r"):
        sinal = " " if lado == "l" else "-"
        t = trocar(t, f'<{lado}_wheel pos="0.0 {sinal}0.144" mass="0.1" width="0.018" diameter="0.066" />',
                   f'<{lado}_wheel pos="0.0 {sinal}0.1165" mass="0.1" width="0.018" diameter="0.0715" />')
    t = trocar(t, '<chassis mass="1.0"', '<chassis mass="2.3"')
    t = trocar(t, "<pt>-0.197 -0.133</pt> <pt>0.068 -0.133</pt> <pt>0.068 0.133</pt> <pt>-0.197 0.133</pt>", pontos)
    return trocar(t, "<pose_3d>-0.064 0.0 0.15 0.0 0.0 0.0</pose_3d>", "<pose_3d>-0.04 0.0 0.19 0.0 0.0 0.0</pose_3d>")


def arquivos_tb4():
    desc = SHARE / "nav2_minimal_tb4_description"
    origem = desc / "urdf" / "standard" / "turtlebot4.urdf.xacro"
    # numa propriedade, que o xacro tira da saída, e não num comentário: o launch do Nav2 lê o robô inteiro como YAML, e
    # um ": " no meio do texto derruba a subida
    aviso = " ".join(cabecalho(origem, "nav2_minimal_tb4_description").replace("# ", "").split())
    texto = trocar(robo_tb4_lite(desc), '<robot name="turtlebot4" xmlns:xacro="http://ros.org/wiki/xacro">\n',
                   '<robot name="turtlebot4" xmlns:xacro="http://ros.org/wiki/xacro">\n'
                   f'  <xacro:property name="gros_aviso" value="{aviso} Perfil lite (plano mestre 7.5)."/>\n')
    mundo = mundo_tb4_nivel1((AQUI / "nivel1" / "tb3_sandbox.world.xml").read_text(encoding="utf-8"))
    return {"lite/gz/tb4_lite.urdf.xacro": texto,
            "nivel1/tb4_sandbox.world.xml": "<!-- GERADO por ros/perfis/gerar.py a partir do tb3_sandbox.world.xml: "
                                            "mude lá e rode o gerador. -->\n" + mundo}


# ------------------------------------------------------------------ mapa 0,10 m

def ler_pgm(dados):
    """PGM binário (P5) → (largura, altura, bytes dos pixels)."""
    campos, i = [], 0
    while len(campos) < 4:
        while dados[i:i + 1].isspace():
            i += 1
        if dados[i:i + 1] == b"#":
            i = dados.index(b"\n", i)
            continue
        j = i
        while not dados[j:j + 1].isspace():
            j += 1
        campos.append(dados[i:j])
        i = j
    exigir(campos[0] == b"P5" and int(campos[3]) == 255, "mapa PGM P5 de 8 bits")
    w, h = int(campos[1]), int(campos[2])
    pixels = dados[i + 1:i + 1 + w * h]
    exigir(len(pixels) == w * h, "tamanho do PGM")
    return w, h, pixels


def mapa_grosso(dados, fator=2):
    """Junta fator×fator pixels e fica com o MAIS ESCURO (obstáculo nunca some ao engrossar)."""
    w, h, px = ler_pgm(dados)
    nw, nh = w // fator, h // fator
    saida = bytearray(nw * nh)
    for y in range(nh):
        for x in range(nw):
            saida[y * nw + x] = min(px[(y * fator + dy) * w + x * fator + dx] for dy in range(fator) for dx in range(fator))
    return f"P5\n# GROS lite: {w}x{h} agrupado {fator}x{fator} pelo mais escuro\n{nw} {nh}\n255\n".encode() + bytes(saida)


# Plano 7.5 "Resolução do costmap 0,05 → 0,10 m": o StaticLayer do Nav2 redimensiona o costmap para a resolução
# do MAPA (medido na forja: parâmetro resolution 0,1, /global_costmap/costmap saiu a 0,05). Então o lite traz o
# mapa a 0,10 m e os costmaps, o AMCL e o loopback passam a trabalhar a 0,10 m de verdade.

def mapa_lite(origem_yaml):
    texto = origem_yaml.read_text(encoding="utf-8")
    exigir(re.search(r"^resolution: 0\.05", texto, flags=re.M) is not None, f"resolução de {origem_yaml.name}")
    imagem = re.search(r"^image: (\S+)$", texto, flags=re.M)
    exigir(imagem is not None, f"imagem de {origem_yaml.name}")
    pgm = mapa_grosso((origem_yaml.parent / imagem.group(1)).read_bytes())
    nome = origem_yaml.stem + "_010"
    yaml_novo = re.sub(r"^image: \S+$", f"image: {nome}.pgm", texto, flags=re.M)
    yaml_novo = re.sub(r"^resolution: \S+$", "resolution: 0.100000", yaml_novo, flags=re.M)
    return nome, yaml_novo, pgm


# ------------------------------------------------------------------ main

def gerar(destino, largura):
    nav2 = SHARE / "nav2_bringup" / "params" / "nav2_params.yaml"
    base = yaml.safe_load(nav2.read_text(encoding="utf-8"))
    rviz = SHARE / "nav2_bringup" / "rviz" / "nav2_default_view.rviz"
    sim = SHARE / "nav2_minimal_tb3_sim"
    nota_lite = "# Perfil lite (plano mestre 7.5). Decisões e medidas: docs/adr/0009-perfis-lite-sim-bench.md.\n"
    nota_fma = ("# Perfil PADRÃO para CPU sem AVX/FMA: igual ao upstream, só que com DWB no lugar do MPPI\n"
                "# (o MPPI do Lyrical é compilado com AVX+FMA e morre com SIGILL nessas CPUs) e com prazo de 1 s para o\n"
                "# servidor de ação responder (20 ms não bastam em CPU ocupada) — ADR 0009.\n")
    arquivos = {
        "lite/nav2_params.yaml": cabecalho(nav2, "nav2_bringup", nota_lite) + despejar(nav2_lite(base, largura)),
        "padrao/nav2_params_sem_fma.yaml": cabecalho(nav2, "nav2_bringup", nota_fma) + despejar(nav2_padrao_sem_fma(base)),
        "lite/rviz/nav2_leve.rviz": cabecalho(rviz, "nav2_bringup") + despejar(rviz_leve(yaml.safe_load(rviz.read_text(encoding="utf-8")))),
    }
    for nome, origem, func in (("lite/gz/tb3_sandbox_lite.sdf.xacro", sim / "worlds" / "tb3_sandbox.sdf.xacro", mundo_tb3_lite),
                               ("lite/gz/gz_waffle_lite.sdf.xacro", sim / "urdf" / "gz_waffle.sdf.xacro", robo_tb3_lite)):
        t = func(origem.read_text(encoding="utf-8"))
        decl, resto = t.split("\n", 1)
        exigir(decl.startswith("<?xml"), f"{origem} sem declaração XML")
        aviso = cabecalho(origem, "nav2_minimal_tb3_sim").replace("# ", "  ").rstrip("\n")
        arquivos[nome] = f"{decl}\n<!--\n{aviso}\n  Perfil lite (plano mestre 7.5).\n-->\n{resto}"
    arquivos.update(arquivos_tb4())
    nome, yaml_mapa, pgm = mapa_lite(SHARE / "nav2_bringup" / "maps" / "tb3_sandbox.yaml")
    arquivos[f"lite/mapas/{nome}.yaml"] = cabecalho(SHARE / "nav2_bringup" / "maps" / "tb3_sandbox.yaml",
                                                    "nav2_bringup") + yaml_mapa
    for nome_arq, conteudo in arquivos.items():
        alvo = destino / nome_arq
        alvo.parent.mkdir(parents=True, exist_ok=True)
        alvo.write_text(conteudo, encoding="utf-8", newline="\n")
    (destino / "lite" / "mapas" / f"{nome}.pgm").write_bytes(pgm)
    return sorted(arquivos) + [f"lite/mapas/{nome}.pgm"]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--conferir", action="store_true", help="só confere o git contra a geração")
    ap.add_argument("--largura-local", type=int, default=LARGURA_LOCAL_LITE, choices=(2, 3))
    ap.add_argument("--saida", type=Path, default=AQUI)
    a = ap.parse_args()
    if not (SHARE / "nav2_bringup").is_dir():
        sys.exit(f"gerar.py: não achei o Nav2 em {SHARE} (rode na forja, com o ROS instalado)")
    if a.conferir:
        with tempfile.TemporaryDirectory() as tmp:
            nomes = gerar(Path(tmp), a.largura_local)
            novos = {n: (Path(tmp) / n).read_bytes() for n in nomes}
        atuais = {n: (AQUI / n).read_bytes() if (AQUI / n).exists() else None for n in nomes}
        difs = [n for n in nomes if atuais[n] is None or sem_versao(atuais[n]) != sem_versao(novos[n])]
        if difs:
            sys.exit("desatualizado (rode python3 ros/perfis/gerar.py): " + ", ".join(difs))
        print(f"perfis em dia com o upstream ({len(nomes)} arquivos)")
        if any(atuais[n] != novos[n] for n in nomes):
            print("(só mudou o número da versão do pacote de origem; o conteúdo gerado é o mesmo)")
        return
    for n in gerar(a.saida, a.largura_local):
        print(f"gerado: {a.saida / n}")


if __name__ == "__main__":
    main()
