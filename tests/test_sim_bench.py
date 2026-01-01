"""gros sim / gros bench (plano 7.5 e 7.6): argumentos, plano de execução, perfis e comparação de JSON.

Nada aqui precisa do ROS: o plano é uma função pura e a comparação mexe só com dicionários.
O único teste que olha o ROS de verdade (perfis em dia com o upstream) pula se ele não estiver instalado.
"""
import argparse
import copy
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
CLI = RAIZ / "tools" / "gros" / "cli"
PERFIS = RAIZ / "ros" / "perfis"


def carregar(nome, caminho):
    if caminho.suffix == ".py":
        spec = importlib.util.spec_from_file_location(nome, caminho)
    else:
        spec = importlib.util.spec_from_loader(nome, SourceFileLoader(nome, str(caminho)))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[nome] = mod
    spec.loader.exec_module(mod)
    return mod


gros = carregar("gros_principal", RAIZ / "tools" / "gros" / "gros")
sim = carregar("gros_cli_sim", CLI / "sim.py")
bench = carregar("gros_cli_bench", CLI / "bench.py")
hw = carregar("gros_cli_hw_do_sim", CLI / "hw.py")
L = sim.lib()


@pytest.fixture(autouse=True)
def config_isolada(tmp_path, monkeypatch):
    """Nenhum teste daqui lê o ~/.config de quem roda a suíte (gpu.env, preferencias.conf, ros.conf)."""
    cfg = tmp_path / "cfg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(cfg))
    return cfg


@pytest.fixture
def parser():
    ap = argparse.ArgumentParser(prog="gros")
    sub = ap.add_subparsers(dest="cmd")
    assert sim.registrar(sub, gros) == ["sim"]
    assert bench.registrar(sub, gros) == ["bench"]
    return ap


# ------------------------------------------------------------------ argumentos

def test_sim_padroes(parser):
    a = parser.parse_args(["sim", "tb3"])
    # perfil None = o da máquina (Boas-vindas) ou lite: ver test_perfil_* mais abaixo
    assert (a.robo, a.level, a.perfil, a.gui, a.meta, a.tempo, a.render) == ("tb3", 0, None, False, None, None, "auto")


def test_sim_tudo(parser):
    a = parser.parse_args(["sim", "tb4", "--level", "3", "--gui", "--perfil", "padrao", "--meta", "1", "-2.5",
                           "--tempo", "60", "--render", "software", "--intra-processo", "nao"])
    assert (a.robo, a.level, a.perfil, a.gui, a.meta, a.tempo, a.render, a.intra_processo) == \
        ("tb4", 3, "padrao", True, [1.0, -2.5], 60.0, "software", "nao")
    assert parser.parse_args(["sim", "tb3", "--nivel", "2"]).level == 2


@pytest.mark.parametrize("args", [
    ["sim", "tb5"], ["sim", "tb3", "--level", "4"], ["sim", "tb3", "--level", "x"], ["sim", "tb3", "--meta", "1"],
    ["sim", "tb3", "--meta", "a", "b"], ["sim", "tb3", "--tempo", "0"], ["sim", "tb3", "--perfil", "turbo"],
    ["sim"], ["bench", "--level", "1"], ["bench", "--perfil", "x"], ["bench", "--duracao", "abc"],
])
def test_argumentos_invalidos(parser, args, capsys):
    with pytest.raises(SystemExit) as e:
        parser.parse_args(args)
    assert e.value.code == 2


def test_bench_padroes(parser):
    a = parser.parse_args(["bench"])
    # lite fixo: o bench não segue o perfil da máquina (cenário fixo, ADR 0009)
    assert (a.perfil, a.level, a.duracao, a.saida, a.comparar, a.atual) == ("lite", 2, 120.0, None, None, None)
    a = parser.parse_args(["bench", "--perfil", "padrao", "--level", "0", "--duracao", "90", "--saida", "x.json",
                           "--comparar", "antes.json"])
    assert (a.perfil, a.level, a.duracao, a.saida, a.comparar) == ("padrao", 0, 90.0, "x.json", "antes.json")


def test_ler_metas():
    assert L.ler_metas("0.5,1.8; 1,2,3.14;") == [(0.5, 1.8, 0.0), (1.0, 2.0, 3.14)]
    with pytest.raises(ValueError):
        L.ler_metas("1")


# ------------------------------------------------------------------ plano

def criar_share(s):
    for pkg in ("nav2_bringup/params", "nav2_bringup/rviz", "nav2_minimal_tb3_sim/worlds", "nav2_minimal_tb3_sim/urdf",
                "nav2_minimal_tb4_sim/worlds", "nav2_loopback_sim", "ros_gz_sim", "nav2_regulated_pure_pursuit_controller"):
        (s / pkg).mkdir(parents=True, exist_ok=True)
    (s / "nav2_bringup/params/nav2_params.yaml").write_text("controller_server:\n  ros__parameters:\n    controller_frequency: 20.0\n")
    return s


@pytest.fixture
def share(tmp_path):
    return criar_share(tmp_path / "share")


def planejar(share, robo="tb3", nivel=0, perfil="lite", gui=False, flags=("avx", "fma"), **kw):
    return L.planejar(robo, nivel, perfil, gui, share=str(share), perfis=str(PERFIS), flags=set(flags),
                      tem_pkg=L.tem_pacote_ros(str(share)), **kw)


def args_launch(plano):
    return dict(x.split(":=", 1) for x in plano["lancar"][4:])


def test_nivel0_lite(share):
    p = planejar(share)
    assert p["lancar"][:4] == ["ros2", "launch", "nav2_bringup", "tb3_loopback_simulation_launch.py"]
    la = args_launch(p)
    assert la["params_file"] == str(PERFIS / "lite" / "nav2_params.yaml")
    assert la["use_composition"] == "True" and la["use_intra_process_comms"] == "True"
    assert la["use_rviz"] == "False" and "rviz_config_file" not in la
    assert p["gz"] is None and p["localizador"] == "loopback" and p["controlador"] == "RPP"
    assert p["pose0"] == (-2.0, -0.5, 0.0)


def test_lite_usa_mapa_de_0_10_m(share):
    # o StaticLayer do Nav2 usa a resolução do MAPA: sem o mapa engrossado o 0,10 m do costmap não vale (ADR 0009)
    for nivel in (0, 1, 2):
        (share / "mvsim").mkdir(exist_ok=True)
        assert args_launch_qualquer(planejar(share, nivel=nivel))["map"] == str(PERFIS / "lite" / "mapas" / "tb3_sandbox_010.yaml")
    assert "map" not in args_launch(planejar(share, perfil="padrao"))
    assert args_launch(planejar(share, robo="tb4"))["map"].endswith("lite/mapas/tb3_sandbox_010.yaml")
    pgm = (PERFIS / "lite" / "mapas" / "tb3_sandbox_010.pgm").read_bytes()
    assert pgm.startswith(b"P5\n") and b"\n192 192\n255\n" in pgm[:120]
    mapa = (PERFIS / "lite" / "mapas" / "tb3_sandbox_010.yaml").read_text(encoding="utf-8")
    assert "resolution: 0.100000" in mapa and "image: tb3_sandbox_010.pgm" in mapa


def test_mapa_grosso_nao_perde_obstaculo():
    gerar = carregar("gros_gerar_perfis", PERFIS / "gerar.py") if importlib.util.find_spec("yaml") else None
    if gerar is None:
        pytest.skip("sem PyYAML aqui")
    pgm = b"P5\n# c\n4 2\n255\n" + bytes([254, 254, 254, 0, 254, 254, 254, 254])
    w, h, px = gerar.ler_pgm(pgm)
    assert (w, h, px) == (4, 2, bytes([254, 254, 254, 0, 254, 254, 254, 254]))
    assert gerar.mapa_grosso(pgm).endswith(b"\n2 1\n255\n" + bytes([254, 0]))


def args_launch_qualquer(plano):
    inicio = 4 if plano["lancar"][2] == "nav2_bringup" else 3
    return dict(x.split(":=", 1) for x in plano["lancar"][inicio:])


def test_gui_usa_rviz_leve_no_lite(share):
    la = args_launch(planejar(share, gui=True))
    assert la["use_rviz"] == "True" and la["rviz_config_file"].endswith("lite/rviz/nav2_leve.rviz")
    la = args_launch(planejar(share, gui=True, perfil="padrao"))
    assert la["rviz_config_file"].endswith("nav2_bringup/rviz/nav2_default_view.rviz")


def test_nivel1_sem_mvsim_cai_para_0_com_aviso(share):
    p = planejar(share, nivel=1)
    assert p["nivel"] == 0 and p["nivel_pedido"] == 1 and p["localizador"] == "loopback"
    assert p["lancar"][3] == "tb3_loopback_simulation_launch.py"
    assert any("nível 1" in a and "ros-lyrical-mvsim" in a for a in p["avisos"])


def test_nivel1_com_mvsim(share):
    (share / "mvsim").mkdir()
    p = planejar(share, nivel=1)
    assert p["nivel"] == 1 and not p["avisos"] and p["localizador"] == "amcl" and p["gz"] is None
    assert p["lancar"][:3] == ["ros2", "launch", str(PERFIS / "nivel1" / "tb3_mvsim_launch.py")]
    assert args_launch({"lancar": ["x"] + p["lancar"]})["params_file"].endswith("lite/nav2_params.yaml")
    for perfil in L.PERFIS:              # o mundo do nível 1 é o mesmo nos dois perfis: a pose também
        p = planejar(share, robo="tb4", nivel=1, perfil=perfil)
        assert p["nivel"] == 1 and not p["avisos"] and p["pose0"] == (-2.0, -0.5, 0.0)
        assert p["lancar"][2] == str(PERFIS / "nivel1" / "tb4_mvsim_launch.py")


@pytest.mark.parametrize("robo", ["tb3", "tb4"])
def test_mundo_do_nivel1_so_tem_lidar_2d(robo):
    mundo = (PERFIS / "nivel1" / f"{robo}_sandbox.world.xml").read_text(encoding="utf-8")
    assert f'<vehicle name="{robo}" class="gros_{robo}_lite">' in mundo
    assert "<raytrace_3d>false</raytrace_3d>" in mundo and "<nrays>180</nrays>" in mundo
    assert 'class="camera"' not in mundo and "http" not in mundo     # nada de câmera nem download
    launch = (PERFIS / "nivel1" / "tb3_mvsim_launch.py").read_text(encoding="utf-8")
    assert "enable_stamped_cmd_vel" in launch


def test_nivel2_lite_gazebo_sem_janela(share):
    p = planejar(share, nivel=2, render="ogre2")
    assert p["lancar"][3] == "tb3_simulation_launch.py"
    la = args_launch(p)
    assert la["use_simulator"] == "False"                      # o gros sobe o servidor do Gazebo ele mesmo
    assert la["world"].endswith("lite/gz/tb3_sandbox_lite.sdf.xacro")
    assert la["robot_sdf"].endswith("lite/gz/gz_waffle_lite.sdf.xacro")
    gz = p["gz"]
    assert gz["servidor"][:3] == ["gz", "sim", "-r"] and "-s" in gz["servidor"] and "--headless-rendering" in gz["servidor"]
    assert "headless:=true" in gz["xacro_args"] and "render_engine:=ogre2" in gz["xacro_args"]
    assert p["env"]["GZ_SIM_RESOURCE_PATH"].split(":")[0].endswith("nav2_minimal_tb3_sim/models")
    assert p["localizador"] == "amcl" and "LIBGL_ALWAYS_SOFTWARE" not in p["env"]


def test_nivel3_com_janela(share):
    p = planejar(share, nivel=3, render="ogre")
    assert "-s" not in p["gz"]["servidor"] and "--headless-rendering" not in p["gz"]["servidor"]
    assert "headless:=false" in p["gz"]["xacro_args"] and "render_engine:=ogre" in p["gz"]["xacro_args"]


def test_render_software(share):
    p = planejar(share, nivel=2, render="software")
    assert p["env"]["LIBGL_ALWAYS_SOFTWARE"] == "1" and "render_engine:=ogre2" in p["gz"]["xacro_args"]


def test_padrao_usa_upstream_quando_a_cpu_tem_fma(share):
    p = planejar(share, perfil="padrao", nivel=2, render="ogre2")
    la = args_launch(p)
    assert la["params_file"] == str(share / "nav2_bringup/params/nav2_params.yaml")
    assert la["use_intra_process_comms"] == "False" and la["use_composition"] == "True"
    assert la["world"] == str(share / "nav2_minimal_tb3_sim/worlds/tb3_sandbox.sdf.xacro")
    assert not any(a.startswith("render_engine") for a in p["gz"]["xacro_args"])
    assert p["controlador"] == "MPPI" and not p["avisos"]


@pytest.mark.parametrize("flags", [(), ("avx",), ("fma",), ("sse4_2", "avx2")])
def test_padrao_sem_avx_fma_troca_mppi_por_dwb(share, flags):
    p = planejar(share, perfil="padrao", flags=flags)
    assert args_launch(p)["params_file"] == str(PERFIS / "padrao" / "nav2_params_sem_fma.yaml")
    assert "DWB" in p["controlador"] and any("AVX/FMA" in a for a in p["avisos"])


def test_intra_processo_forcado(share):
    assert args_launch(planejar(share, intra=False))["use_intra_process_comms"] == "False"
    assert args_launch(planejar(share, perfil="padrao", intra=True))["use_intra_process_comms"] == "True"


def test_params_proprio(share, tmp_path):
    meu = tmp_path / "meu.yaml"
    meu.write_text("x: 1\n")
    p = planejar(share, nivel=2, params=str(meu), render="ogre2")
    assert args_launch(p)["params_file"] == str(meu) and p["controlador"] == "do arquivo --params"
    assert args_launch(p)["world"].endswith("lite/gz/tb3_sandbox_lite.sdf.xacro")      # só o Nav2 muda
    p = planejar(share, nivel=2, params=str(meu), render="ogre2", perfil="padrao")
    assert args_launch(p)["world"].endswith("nav2_minimal_tb3_sim/worlds/tb3_sandbox.sdf.xacro")


def test_tb4(share):
    p = planejar(share, robo="tb4", nivel=2, render="ogre2")
    # o launch do Nav2 só põe o TB4 no mundo com use_simulator:=True, e aqui quem abre o Gazebo é o gros
    nosso = PERFIS / "nivel2" / "tb4_gz_launch.py"
    assert p["lancar"][:3] == ["ros2", "launch", str(nosso)] and '"create"' in nosso.read_text(encoding="utf-8")
    la = args_launch_qualquer(p)
    assert la["use_simulator"] == "False" and (la["x_pose"], la["y_pose"]) == ("-2.0", "-0.5") and p["pose0"][:2] == (-2.0, -0.5)
    assert la["world"].endswith("lite/gz/tb3_sandbox_lite.sdf.xacro") and la["robot_sdf"].endswith("lite/gz/tb4_lite.urdf.xacro")
    assert la["use_keepout_zones"] == "False"
    assert len(p["avisos"]) == 1 and "não foi visto chegando" in p["avisos"][0]        # sai quando houver prova nos níveis 2 e 3
    assert planejar(share)["avisos"] == [] and planejar(share, robo="tb4")["avisos"] == []
    recursos = p["env"]["GZ_SIM_RESOURCE_PATH"].split(":")
    assert recursos[0].endswith("nav2_minimal_tb3_sim/models") and recursos[-1] == str(share)     # share: malhas do TB4
    assert planejar(share, robo="tb4")["lancar"][3] == "tb4_loopback_simulation_launch.py"
    # padrão: o depot do Nav2, com a pose dele, e o aviso de que o modelo vem da internet
    p = planejar(share, robo="tb4", nivel=2, render="ogre2", perfil="padrao")
    la = args_launch_qualquer(p)
    assert p["lancar"][2] == str(nosso) and p["pose0"] == (7.17, 7.88, 0.0) and "x_pose" not in la
    assert la["world"].endswith("nav2_minimal_tb4_sim/worlds/depot.sdf") and "robot_sdf" not in la and "map" not in la
    assert any("internet" in a for a in p["avisos"])


def test_sem_nav2_e_erro_4(share):
    import shutil
    shutil.rmtree(share / "nav2_bringup")
    with pytest.raises(L.ErroPlano) as e:
        planejar(share)
    assert e.value.codigo == L.SEM_ROS == 4


def test_sem_perfis_instalados(share, tmp_path):
    with pytest.raises(L.ErroPlano) as e:
        L.planejar("tb3", 0, "lite", share=str(share), perfis=str(tmp_path / "nada"), flags=set(),
                   tem_pkg=L.tem_pacote_ros(str(share)))
    assert e.value.codigo == 4 and "ros-lite" in str(e.value)


def test_mppi_roda():
    assert L.mppi_roda({"avx", "fma", "sse2"}) and not L.mppi_roda({"avx"}) and not L.mppi_roda(set())


# ------------------------------------------------------------------ perfis (texto gerado; sem ROS)

def test_perfil_lite_segue_a_tabela_7_5():
    t = (PERFIS / "lite" / "nav2_params.yaml").read_text(encoding="utf-8")
    assert t.startswith("# GERADO por ros/perfis/gerar.py")
    assert L.frequencia_controlador(str(PERFIS / "lite" / "nav2_params.yaml")) == 10.0
    for trecho in ("RegulatedPurePursuitController", "nav2_costmap_2d::ObstacleLayer", "max_particles: 500",
                   "smoothing_frequency: 10.0", "update_frequency: 3.0", "publish_frequency: 1.0",
                   "update_frequency: 0.5", "resolution: 0.1\n", "scan_angle_increment: 0.0349"):
        assert trecho in t, trecho
    assert "MPPIController" not in t and "VoxelLayer" not in t
    import re
    larguras = re.findall(r"^      width: (\S+)$", t, flags=re.M)
    assert larguras and all(float(w).is_integer() for w in larguras)       # achado 8: inteiro


def test_perfil_padrao_sem_fma():
    f = PERFIS / "padrao" / "nav2_params_sem_fma.yaml"
    t = f.read_text(encoding="utf-8")
    assert "dwb_core::DWBLocalPlanner" in t and "MPPIController" not in t
    assert L.frequencia_controlador(str(f)) == 20.0 and "VoxelLayer" in t     # o resto é o upstream


def test_gazebo_lite_tb3():
    robo = (PERFIS / "lite" / "gz" / "gz_waffle_lite.sdf.xacro").read_text(encoding="utf-8")
    assert "<samples>180</samples>" in robo and 'type="depth"' not in robo and "<visualize>false</visualize>" in robo
    mundo = (PERFIS / "lite" / "gz" / "tb3_sandbox_lite.sdf.xacro").read_text(encoding="utf-8")
    assert "<max_step_size>0.004</max_step_size>" in mundo and "$(arg render_engine)" in mundo
    rviz = (PERFIS / "lite" / "rviz" / "nav2_leve.rviz").read_text(encoding="utf-8")
    assert "Frame Rate: 10" in rviz


def test_gazebo_lite_tb4():
    robo = (PERFIS / "lite" / "gz" / "tb4_lite.urdf.xacro").read_text(encoding="utf-8")
    assert 'h_samples="180"' in robo and 'update_rate="5.0" visualize="false"' in robo and 'update_rate="50"' in robo
    assert 'type="rgbd_camera"' not in robo and "fuel.gazebosim.org" not in robo
    # os três arquivos trocados entraram aqui; incluir o original de novo devolveria a câmera e o LiDAR cheio
    for nome in ("create3", "rplidar", "oakd"):
        assert not re.search(rf"<xacro:include[^>]*/{nome}\.urdf", robo), nome
    # o launch do Nav2 passa o robô como YAML: um ": " ou " #" que sobre num comentário derruba a subida
    assert not [c for c in re.findall(r"<!--.*?-->", robo, flags=re.S) if ": " in c or " #" in c]


def test_perfis_em_dia_com_o_ros_instalado():
    if not Path("/opt/ros/lyrical/share/nav2_bringup").is_dir():
        pytest.skip("ROS Lyrical não instalado aqui")
    pytest.importorskip("yaml")
    r = subprocess.run([sys.executable, str(PERFIS / "gerar.py"), "--conferir"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_conferir_ignora_o_numero_da_versao_mas_nao_o_conteudo(tmp_path):
    """O ROS sobe a versão dos pacotes todo mês (nav2_bringup 1.5.2 -> 1.5.4 em 12/2026, sem mudar os parâmetros):
    isso não pode reprovar os perfis; mudança de conteúdo pode. Vale também para uma árvore fora do /opt."""
    real = Path("/opt/ros/lyrical/share")
    if not (real / "nav2_bringup").is_dir():
        pytest.skip("ROS Lyrical não instalado aqui")
    pytest.importorskip("yaml")
    for pacote in ("nav2_bringup", "nav2_minimal_tb3_sim", "nav2_minimal_tb4_description"):
        shutil.copytree(real / pacote, tmp_path / pacote)
        xml = tmp_path / pacote / "package.xml"
        xml.write_text(re.sub(r"<version>[^<]+<", "<version>99.0.1<", xml.read_text(encoding="utf-8")), encoding="utf-8")

    def conferir():
        return subprocess.run([sys.executable, str(PERFIS / "gerar.py"), "--conferir"], capture_output=True, text=True,
                              env={**os.environ, "GROS_ROS_SHARE": str(tmp_path)})
    r = conferir()
    assert r.returncode == 0 and "só mudou o número" in r.stdout, r.stdout + r.stderr
    nav2 = tmp_path / "nav2_bringup" / "params" / "nav2_params.yaml"
    texto = nav2.read_text(encoding="utf-8")
    assert "robot_radius" in texto
    nav2.write_text(re.sub(r"robot_radius: \S+", "robot_radius: 0.99", texto), encoding="utf-8")
    r = conferir()
    assert r.returncode != 0 and "nav2_params.yaml" in r.stderr, r.stdout + r.stderr


# ------------------------------------------------------------------ bench: nomes de processo e comparação

def test_nome_processo():
    n = bench.nome_processo
    assert n(["/opt/ros/lyrical/lib/rclcpp_components/component_container", "--ros-args", "-r", "__node:=nav2_container"],
             "component_conta") == "component_container [nav2_container]"
    assert n(["/usr/bin/python3", "/opt/ros/lyrical/bin/ros2", "launch", "nav2_bringup", "x.py"], "ros2") == "ros2 launch"
    assert n(["gz", "sim", "-r", "-s", "--headless-rendering", "m.sdf"], "gz") == "gz sim (servidor)"
    assert n(["ruby", "/usr/bin/gz", "sim", "-g"], "ruby") == "gz sim (janela)"
    assert n(["/opt/ros/lyrical/opt/gz_sim_vendor/libexec/gz/sim10/gz-sim-main", "-r", "-v", "2", "-s", "m.sdf"],
             "gz-sim-main") == "gz sim (servidor)"
    assert n([], "kworker") == "kworker"


def resultado(**kw):
    base = {"formato": 1, "resultados": {
        "ram_ociosa_mb": 1000, "ram_sistema_pico_mb": 3000, "swap_pico_mb": 0,
        "total": {"pss_medio_mb": 800, "rss_pico_mb": 1200, "cpu_medio_pct": 150.0},
        "fator_tempo_real": 0.95, "ciclos_perdidos": {"por_minuto": 0.0},
        "tempo_ate_nav2_ativo_s": 20.0, "tempo_ate_primeira_meta_aceita_s": 21.0,
        "metas": {"taxa_sucesso": 1.0, "tempo_medio_s": 20.0},
        "processos": {"component_container [nav2_container]": {"cpu_medio_pct": 60.0, "pss_medio_mb": 300.0}},
    }}
    for caminho, v in kw.items():
        d = base["resultados"]
        partes = caminho.split("__")
        for p in partes[:-1]:
            d = d[p]
        d[partes[-1]] = v
    return base


def linha(linhas, metrica):
    return next(l for l in linhas if l["metrica"] == metrica)


def test_comparar_igual_sem_regressao():
    r = bench.comparar(resultado(), resultado())
    assert not any(l["regressao"] for l in r) and all(l["delta"] == 0 for l in r)


def test_comparar_ram_pior_que_10_porcento_e_regressao():
    r = bench.comparar(resultado(), resultado(ram_ociosa_mb=1150))
    l = linha(r, "ram_ociosa_mb")
    assert l["regressao"] and l["delta"] == 150 and l["delta_pct"] == 15.0


def test_comparar_melhora_nao_e_regressao():
    r = bench.comparar(resultado(), resultado(ram_ociosa_mb=700, fator_tempo_real=1.0, total__cpu_medio_pct=90.0))
    assert not any(l["regressao"] for l in r)


def test_comparar_ate_10_porcento_nao_e_regressao():
    r = bench.comparar(resultado(), resultado(ram_ociosa_mb=1100, total__pss_medio_mb=880))
    assert not linha(r, "ram_ociosa_mb")["regressao"] and not linha(r, "total.pss_medio_mb")["regressao"]


def test_cpu_por_segundo_simulado_e_derivada():
    # mesma CPU de relógio, mas o "atual" simulou a metade: custo real dobrou
    r = bench.comparar(resultado(), resultado(fator_tempo_real=0.475))
    l = linha(r, "total.cpu_por_segundo_simulado_pct")
    assert l["base"] == round(150 / 0.95, 1) and l["atual"] == round(150 / 0.475, 1) and l["regressao"]
    sem = resultado(fator_tempo_real=None)
    assert bench.valor(sem, "resultados.total.cpu_por_segundo_simulado_pct") is None


def test_comparar_maior_e_melhor():
    r = bench.comparar(resultado(), resultado(fator_tempo_real=0.80, metas__taxa_sucesso=0.5))
    assert linha(r, "fator_tempo_real")["regressao"] and linha(r, "metas.taxa_sucesso")["regressao"]


def test_comparar_ruido_absoluto_nao_marca():
    # 20 s → 23 s no tempo até o Nav2 é +15%, mas 3 s está acima do ruído (2 s): marca
    assert linha(bench.comparar(resultado(), resultado(tempo_ate_nav2_ativo_s=23.0)), "tempo_ate_nav2_ativo_s")["regressao"]
    # swap 0 → 10 MB: relativo infinito, mas abaixo do ruído de 20 MB: não marca
    assert not linha(bench.comparar(resultado(), resultado(swap_pico_mb=10)), "swap_pico_mb")["regressao"]
    # swap 0 → 200 MB: marca (base zero não esconde regressão)
    assert linha(bench.comparar(resultado(), resultado(swap_pico_mb=200)), "swap_pico_mb")["regressao"]


def test_comparar_metrica_ausente_ou_nula():
    atual = resultado(fator_tempo_real=None)
    del atual["resultados"]["metas"]
    r = bench.comparar(resultado(), atual)
    # a base mediu e o atual não: é o retrato de um bench que falhou, não uma melhora
    for m in ("fator_tempo_real", "metas.tempo_medio_s", "metas.taxa_sucesso"):
        assert linha(r, m)["atual"] is None and linha(r, m)["regressao"] and linha(r, m)["sumiu"], m
    assert "SUMIU" in bench.formatar(r)
    # o contrário (a base é que não tinha) não é piora
    assert not any(l["regressao"] for l in bench.comparar(atual, resultado()))


def test_comparar_nivel_2_com_nivel_0_nao_cobra_o_relogio_do_gazebo():
    base, atual = resultado(), resultado(fator_tempo_real=None)
    base["cenario"], atual["cenario"] = {"nivel": 2}, {"nivel": 0}
    assert not linha(bench.comparar(base, atual), "fator_tempo_real")["regressao"]


def test_comparar_por_processo():
    atual = resultado()
    atual["resultados"]["processos"]["component_container [nav2_container]"]["cpu_medio_pct"] = 90.0
    atual["resultados"]["processos"]["gz sim (servidor)"] = {"cpu_medio_pct": 100.0, "pss_medio_mb": 500.0}
    r = bench.comparar(resultado(), atual)
    assert linha(r, "processos.component_container [nav2_container].cpu_medio_pct")["regressao"]
    novo = linha(r, "processos.gz sim (servidor).pss_medio_mb")
    assert novo["base"] is None and not novo["regressao"]
    texto = bench.formatar(r)
    assert "REGRESSÃO" in texto and "regressão(ões)" in texto


def test_bench_comparar_dois_arquivos_pela_cli(tmp_path):
    a, b, c = tmp_path / "a.json", tmp_path / "b.json", tmp_path / "c.json"
    a.write_text(json.dumps(resultado()))
    b.write_text(json.dumps(resultado(ram_ociosa_mb=1500)))
    c.write_text(json.dumps(resultado(ram_ociosa_mb=950)))
    etc = tmp_path / "etc"
    etc.mkdir()
    env = dict(os.environ, GROS_ETC=str(etc), XDG_STATE_HOME=str(tmp_path / "estado"))
    g = [sys.executable, str(RAIZ / "tools" / "gros" / "gros"), "bench"]
    r = subprocess.run(g + ["--comparar", str(a), "--atual", str(b)], capture_output=True, text=True, env=env)
    assert r.returncode == 5 and "REGRESSÃO" in r.stdout, r.stdout + r.stderr
    r = subprocess.run(g + ["--comparar", str(a), "--atual", str(c)], capture_output=True, text=True, env=env)
    assert r.returncode == 0 and "nenhuma regressão" in r.stdout
    (tmp_path / "ruim.json").write_text('{"x": 1}')
    r = subprocess.run(g + ["--comparar", str(a), "--atual", str(tmp_path / "ruim.json")], capture_output=True, text=True, env=env)
    assert r.returncode == 2 and "não é um JSON do gros bench" in r.stderr
    r = subprocess.run(g + ["--atual", str(a)], capture_output=True, text=True, env=env)
    assert r.returncode == 2


def test_json_versionado_do_bench_e_comparavel():
    """Os JSON em docs/bench/ têm o formato que o --comparar entende."""
    arquivos = sorted(p for p in (RAIZ / "docs" / "bench").glob("*.json")            # os outros são do --ocioso, metas e aceitos
                      if "robo" in json.loads(p.read_text(encoding="utf-8")).get("cenario", {}))
    assert arquivos
    for f in arquivos:
        d = bench.carregar(str(f))
        assert d["cenario"]["robo"] == "tb3" and "processos" in d["resultados"]
    if len(arquivos) >= 2:
        assert bench.comparar(bench.carregar(str(arquivos[0])), bench.carregar(str(arquivos[1])))


AVISO = "[component_container-3] [WARN] [{t}] [controller_server]: Control loop missed its desired rate"


def test_contar_ciclos_perdidos_so_depois_do_nav2(tmp_path):
    log = tmp_path / "launch.log"
    linhas = [AVISO.format(t="1795400000.10"), AVISO.format(t="1795400100.50"),
              "[component_container-3] [INFO] [1795400101.00] [x]: outra coisa", AVISO.format(t="1795400200.00")]
    log.write_text("\n".join(linhas) + "\n")
    assert L.contar(str(log), "missed its desired rate") == 3
    assert L.contar(str(log), "missed its desired rate", desde=1795400050.0) == 2
    corte = len("\n".join(linhas[:3]) + "\n")                     # o desligamento começou antes da última
    assert L.contar(str(log), "missed its desired rate", desde=1795400050.0, ate=corte) == 1


def test_problemas_no_log_explica_sigill(tmp_path):
    log = tmp_path / "launch.log"
    log.write_text("[ERROR] [component_container-3]: process has died [pid 1, exit code -4, cmd 'x'].\n")
    (m,) = L.problemas_no_log(str(log))
    assert "SIGILL" in m and "cmd" not in m
    assert L.problemas_no_log(str(log), ate=0) == []                 # morreu no desligamento: não conta
    gz = tmp_path / "gz.log"
    gz.write_text("bla\nSegmentation fault (Address not mapped to object [0x220])\n")
    assert L.problemas_gz(str(gz)) and not L.problemas_gz(str(gz), ate=4)


# ------------------------------------------------------------------ contratos com outras partes do GROS
# gpu.env do `gros hw gpu` (ADR 0014) · preferencias.conf das Boas-vindas (ADR 0015) · Qt dos wrappers (ADR 0010)

@pytest.fixture
def ros_falso(tmp_path, monkeypatch):
    """/opt/ros/<distro>/share falso para o sim.montar_plano (o caminho do gros sim E do gros bench)."""
    raiz = tmp_path / "opt-ros"
    criar_share(raiz / sim.distro(gros) / "share")
    monkeypatch.setattr(gros, "ROS_RAIZ", str(raiz))
    monkeypatch.setenv("GROS_PERFIS", str(PERFIS))
    return raiz


def montar(parser, *args):
    return sim.montar_plano(parser.parse_args(list(args)), gros, flags={"avx", "fma"})


@pytest.fixture
def com_gpu(monkeypatch):
    """render_auto() = GPU acessível: o que muda o motor nestes testes é só o gpu.env."""
    monkeypatch.setattr(L, "render_auto", lambda: "ogre2")


GPU_SOFTWARE = {"GROS_GZ_MOTOR": "ogre2", "GROS_GZ_SOFTWARE": "1"}
GPU_OGRE = {"GROS_GZ_MOTOR": "ogre", "GROS_GZ_SOFTWARE": "0"}


def test_gpu_env_software_liga_llvmpipe(share, com_gpu):
    p = planejar(share, nivel=2, gpu=GPU_SOFTWARE)
    assert p["env"]["LIBGL_ALWAYS_SOFTWARE"] == "1" and p["env"]["GALLIUM_DRIVER"] == "llvmpipe"
    assert p["gz"]["render"] == "software" and p["gz"]["render_origem"] == "gpu.env"
    assert "render_engine:=ogre2" in p["gz"]["xacro_args"]
    assert "render software (gros hw gpu)" in sim.resumo(p)


def test_gpu_env_ogre_vale_no_mundo_lite_com_janela(share, com_gpu):
    p = planejar(share, nivel=3, gpu=GPU_OGRE)
    assert "render_engine:=ogre" in p["gz"]["xacro_args"] and "LIBGL_ALWAYS_SOFTWARE" not in p["env"]
    assert p["gz"]["render"] == "ogre" and not p["avisos"]
    p = planejar(share, nivel=3, gpu={"GROS_GZ_MOTOR": "ogre", "GROS_GZ_SOFTWARE": "1"})
    assert "render_engine:=ogre" in p["gz"]["xacro_args"] and p["env"]["LIBGL_ALWAYS_SOFTWARE"] == "1"
    assert p["gz"]["render"] == "ogre por software"


@pytest.mark.parametrize("robo,nivel,perfil", [("tb3", 2, "lite"), ("tb3", 3, "padrao"), ("tb4", 3, "padrao"), ("tb4", 2, "lite")])
def test_gpu_env_ogre_onde_so_ogre2_roda_vai_por_software(share, com_gpu, robo, nivel, perfil):
    # o ogre pede X (o nível 2 não tem) e só o mundo lite troca o motor; ogre2 na GPU cairia (OpenGL < 3.3)
    p = planejar(share, robo=robo, nivel=nivel, perfil=perfil, gpu=GPU_OGRE)
    assert p["env"]["LIBGL_ALWAYS_SOFTWARE"] == "1" and p["gz"]["render"] == "software"
    assert "render_engine:=ogre" not in p["gz"]["xacro_args"]
    assert any("gros hw gpu" in a and "ogre2 por software" in a for a in p["avisos"])


def test_gpu_env_pede_gpu_sem_no_de_render(share, monkeypatch):
    monkeypatch.setattr(L, "render_auto", lambda: "software")       # nenhum /dev/dri/renderD* abre (SSH, sem grupo)
    p = planejar(share, nivel=2, gpu={"GROS_GZ_MOTOR": "ogre2", "GROS_GZ_SOFTWARE": "0"})
    assert p["env"]["LIBGL_ALWAYS_SOFTWARE"] == "1" and any("renderD" in a for a in p["avisos"])


def test_escolha_feita_em_outro_boot_e_ignorada(share, com_gpu, monkeypatch):
    """`gros hw gpu` rodado no "simula PC B" gravava software=1, e o boot normal seguia por software sem avisar."""
    monkeypatch.setattr(L.hw(), "video_do_boot", lambda: "normal")
    do_pc_b = dict(GPU_SOFTWARE, GROS_GPU_BOOT="nenhum", GROS_GPU_FORCADO="0")
    p = planejar(share, nivel=2, gpu=do_pc_b)
    assert "LIBGL_ALWAYS_SOFTWARE" not in p["env"] and p["gz"]["render_origem"] == "auto"
    assert any("gros hw gpu" in a and "nenhum" in a for a in p["avisos"])
    for vale in (dict(do_pc_b, GROS_GPU_FORCADO="1"), dict(do_pc_b, GROS_GPU_BOOT="normal")):
        p = planejar(share, nivel=2, gpu=vale)
        assert p["env"]["LIBGL_ALWAYS_SOFTWARE"] == "1" and p["gz"]["render_origem"] == "gpu.env" and not p["avisos"]


def test_bench_guarda_e_informa_o_boot(tmp_path, capsys):
    baixa = bench.boot_do_kernel("ro quiet splash preempt=full gros.perfil=baixa-latencia")
    assert baixa == {"perfil": "baixa-latencia", "video": None, "preempt": "full"}
    normal = bench.boot_do_kernel("ro quiet splash")
    assert normal == {"perfil": None, "video": None, "preempt": None}
    assert set(bench.maquina()["boot"]) == {"perfil", "video", "preempt"}
    arqs = {}
    for nome, boot in (("normal", normal), ("baixa", baixa), ("antigo", None)):
        arqs[nome] = tmp_path / f"{nome}.json"
        arqs[nome].write_text(json.dumps({"formato": bench.FORMATO, "maquina": {"boot": boot} if boot else {},
                                          "resultados": {"ram_ociosa_mb": 1000}}), encoding="utf-8")
    comparar = lambda a, b: bench.so_comparar(argparse.Namespace(comparar=str(arqs[a]), atual=str(arqs[b])))  # noqa: E731
    assert comparar("normal", "baixa") == 0                          # informação, não erro
    saida = capsys.readouterr()
    assert "boots diferentes: perfil padrão → baixa-latencia, preempt padrão → full" in saida.out and "AVISO" not in saida.err
    for a, b in (("normal", "normal"), ("antigo", "baixa")):         # JSON de antes deste campo: não inventa diferença
        assert comparar(a, b) == 0 and "boots diferentes" not in capsys.readouterr().out


def test_baixa_latencia_contra_normal_informa_e_nao_avisa(tmp_path, capsys):
    """O JSON de verdade guarda o boot duas vezes (cenario.perfil_boot e maquina.boot): o antes/depois da entrada
    "baixa latência" saía com o aviso de que não era um antes/depois."""
    def grava(nome, perfil, com_maquina=True, **cenario):
        boot = {"perfil": None if perfil == "normal" else perfil, "video": None, "preempt": None}
        arq = tmp_path / nome
        arq.write_text(json.dumps({"formato": bench.FORMATO, "maquina": {"cpu": "i5", **({"boot": boot} if com_maquina else {})},
                                   "cenario": {"nivel": 2, **({"perfil_boot": perfil} if perfil else {}), **cenario},
                                   "resultados": {"ram_ociosa_mb": 1000}}), encoding="utf-8")
        return str(arq)
    comparar = lambda a, b: bench.so_comparar(argparse.Namespace(comparar=a, atual=b))  # noqa: E731
    for com_maquina in (True, False):                                 # False: o do --ocioso, que só tem o cenário
        assert comparar(grava("a", "normal", com_maquina), grava("b", "baixa-latencia", com_maquina)) == 0
        saida = capsys.readouterr()
        assert "boots diferentes: perfil padrão → baixa-latencia" in saida.out and "AVISO" not in saida.err
    comparar(grava("a", "normal"), grava("b", "baixa-latencia", nivel=0))
    err = capsys.readouterr().err
    assert "nivel 2 → 0" in err and "perfil_boot" not in err          # o que muda o cenário continua avisando
    comparar(grava("a", None, False), grava("b", "normal", False))
    assert "perfil_boot não registrado → normal" in capsys.readouterr().err


def test_render_explicito_vence_o_gpu_env(share, com_gpu):
    p = planejar(share, nivel=2, render="ogre2", gpu=GPU_SOFTWARE)
    assert "LIBGL_ALWAYS_SOFTWARE" not in p["env"] and p["gz"]["render_origem"] == "--render"
    p = planejar(share, nivel=3, render="ogre2", gpu=GPU_OGRE)
    assert "render_engine:=ogre2" in p["gz"]["xacro_args"] and not p["avisos"]


@pytest.mark.parametrize("gpu", [None, {}, {"GROS_GZ_MOTOR": "vulkan", "GROS_GZ_SOFTWARE": "1"}])
def test_sem_gpu_env_valido_fica_o_render_auto(share, monkeypatch, gpu):
    for auto, software in (("ogre2", False), ("software", True)):
        monkeypatch.setattr(L, "render_auto", lambda auto=auto: auto)
        p = planejar(share, nivel=2, gpu=gpu)
        assert ("LIBGL_ALWAYS_SOFTWARE" in p["env"]) == software and p["gz"]["render_origem"] == "auto"


def test_ler_gpu_env(config_isolada):
    assert L.ler_gpu_env() == {}                                       # sem arquivo
    (config_isolada / "gros").mkdir(parents=True)
    arq = config_isolada / "gros" / "gpu.env"
    arq.write_text('# comentário\nGROS_GZ_MOTOR=ogre\nGROS_GZ_ARGS="--render-engine ogre"\n', encoding="utf-8")
    assert L.ler_gpu_env() == {"GROS_GZ_MOTOR": "ogre", "GROS_GZ_ARGS": "--render-engine ogre"}
    arq.write_bytes(b"\xff\xfe\x00lixo")
    assert L.ler_gpu_env() == {}


def test_contrato_gros_hw_gpu_com_sim_e_bench(parser, ros_falso, config_isolada, com_gpu):
    """O que o `gros hw gpu` grava (hw.gravar_escolha, caminho padrão) é o que o gros sim e o gros bench usam."""
    llvmpipe = {"renderizador": "llvmpipe (LLVM 21.1.8, 128 bits)", "gl": 4.5, "software": True}
    hw.gravar_escolha(hw.escolher_motor(llvmpipe, {"ogre", "ogre2"}), llvmpipe)
    assert (config_isolada / "gros" / "gpu.env").is_file()
    p = montar(parser, "sim", "tb3", "--level", "2")
    assert p["env"]["LIBGL_ALWAYS_SOFTWARE"] == "1" and p["gz"]["render_origem"] == "gpu.env"
    velha = {"renderizador": "Mesa Intel(R) HD Graphics 3000 (SNB GT2)", "gl": 3.1, "software": False}
    hw.gravar_escolha(hw.escolher_motor(velha, {"ogre", "ogre2"}), velha)        # OpenGL < 3.3: ogre
    p = montar(parser, "sim", "tb3", "--level", "3")
    assert "render_engine:=ogre" in p["gz"]["xacro_args"] and "LIBGL_ALWAYS_SOFTWARE" not in p["env"]
    p = montar(parser, "sim", "tb3", "--level", "3", "--render", "ogre2")      # a linha de comando vence
    assert "render_engine:=ogre2" in p["gz"]["xacro_args"] and p["gz"]["render_origem"] == "--render"
    # o bench passa pelo mesmo caminho: nível 2 com ogre escolhido vira ogre2 por software
    p = sim.montar_plano(bench.args_do_sim(parser.parse_args(["bench"])), gros, flags={"avx", "fma"})
    assert (p["gz"]["render"], p["gz"]["render_origem"]) == ("software", "gpu.env")
    # o `gros hw gpu --motor software` que o ADR 0014 ensina chega ao sim
    hw.gravar_escolha({"motor": "ogre2", "software": True, "motivo": "forçado"}, None)
    assert montar(parser, "sim", "tb3", "--level", "2")["env"]["LIBGL_ALWAYS_SOFTWARE"] == "1"


@pytest.mark.parametrize("conteudo,esperado", [
    ("[maquina]\nperfil = normal\n", "padrao"),
    ("[maquina]\nperfil = fraca\n", "lite"),
    ("[maquina]\nperfil = turbo\n", None),
    ("[tema]\nmodo = escuro\n", None),
    ("lixo sem seção\n", None),
    (None, None),
])
def test_perfil_da_maquina(config_isolada, conteudo, esperado):
    if conteudo is not None:
        (config_isolada / "gros").mkdir(parents=True)
        (config_isolada / "gros" / "preferencias.conf").write_text(conteudo, encoding="utf-8")
    assert L.perfil_da_maquina() == esperado


def test_contrato_boas_vindas_com_sim_e_bench(parser, ros_falso, monkeypatch):
    """O perfil que o assistente grava (passo 1, ação 'preferencia') é o que o gros sim usa, e o --perfil da linha
    de comando vence (ADR 0015). O gros bench não segue o perfil da máquina: cenário fixo (ADR 0009)."""
    monkeypatch.syspath_prepend(str(RAIZ / "tools" / "boas-vindas"))
    from boasvindas import logica, textos

    # toda opção da tela "Esta máquina é…" tem um perfil do sim, e a nota da tela não promete o que não há
    assert {chave for chave, *_ in textos.PERFIS} == set(L.PERFIL_DA_MAQUINA)
    assert "quando chegarem" not in textos.PERFIL_NOTA and "bench" in textos.PERFIL_NOTA

    def escolher_no_assistente(perfil):
        (acao,) = [x for x in logica.acoes("tema", logica.Escolhas(perfil=perfil), logica.Situacao())
                   if x.tipo == "preferencia"]
        assert logica.executar(acao).estado == "ok"

    p = montar(parser, "sim", "tb3")
    assert (p["perfil"], p["perfil_origem"]) == ("lite", "fixo")                   # sem escolha: lite
    escolher_no_assistente("normal")
    p = montar(parser, "sim", "tb3")
    assert (p["perfil"], p["perfil_origem"], p["controlador"]) == ("padrao", "maquina", "MPPI")
    assert "perfil padrao da máquina" in sim.resumo(p)
    p = sim.montar_plano(bench.args_do_sim(parser.parse_args(["bench", "--level", "0"])), gros, flags={"avx", "fma"})
    assert (p["perfil"], p["controlador"]) == ("lite", "RPP")                       # o bench fica no cenário fixo
    assert montar(parser, "sim", "tb3", "--perfil", "lite")["perfil"] == "lite"
    escolher_no_assistente("fraca")                                                 # "Modesta" na tela
    p = montar(parser, "sim", "tb3")
    assert (p["perfil"], p["perfil_origem"], p["controlador"]) == ("lite", "maquina", "RPP")
    p = sim.montar_plano(bench.args_do_sim(parser.parse_args(["bench", "--perfil", "padrao", "--level", "0"])), gros,
                         flags={"avx", "fma"})
    assert (p["perfil"], p["perfil_origem"]) == ("padrao", "--perfil")


def test_comparar_avisa_cenario_diferente(tmp_path):
    a = resultado()
    a["cenario"] = {"robo": "tb3", "nivel": 2, "perfil": "lite", "controlador": "RPP", "render": "software"}
    b = copy.deepcopy(a)
    b["cenario"].update(perfil="padrao", controlador="MPPI")
    assert bench.cenario_diferente(a, b) == [("perfil", "lite", "padrao"), ("controlador", "RPP", "MPPI")]
    assert bench.cenario_diferente(a, copy.deepcopy(a)) == [] and bench.cenario_diferente(resultado(), resultado()) == []
    (tmp_path / "a.json").write_text(json.dumps(a))
    (tmp_path / "b.json").write_text(json.dumps(b))
    g = [sys.executable, str(RAIZ / "tools" / "gros" / "gros"), "bench", "--comparar"]
    env = dict(os.environ, GROS_ETC=str(tmp_path), XDG_STATE_HOME=str(tmp_path / "estado"), GROS_CLI_DIR=str(CLI))
    r = subprocess.run(g + [str(tmp_path / "a.json"), "--atual", str(tmp_path / "b.json")], capture_output=True, text=True, env=env)
    assert r.returncode == 0 and "não são do mesmo cenário (perfil lite → padrao" in r.stderr, r.stdout + r.stderr
    r = subprocess.run(g + [str(tmp_path / "a.json"), "--atual", str(tmp_path / "a.json")], capture_output=True, text=True, env=env)
    assert r.returncode == 0 and "mesmo cenário" not in r.stderr


def test_cenario_olha_mapa_intra_duracao_e_maquina():
    a = resultado()
    a["cenario"] = {"nivel": 2, "mapa": "/usr/share/gros/ros/perfis/lite/mapas/tb3_sandbox_010.yaml",
                    "intra_processo": True, "duracao_s": 90.0}
    a["maquina"] = {"cpu": "i5-10400F", "threads": 6}
    b = copy.deepcopy(a)
    b["cenario"]["mapa"] = "/home/x/gros-os/ros/perfis/lite/mapas/tb3_sandbox_010.yaml"    # o mesmo mapa, noutra pasta
    assert bench.cenario_diferente(a, b) == []
    b["cenario"].update(mapa=None, intra_processo=False, duracao_s=120.0)
    b["maquina"] = {"cpu": "i7-3632QM", "threads": 8}
    assert [k for k, *_ in bench.cenario_diferente(a, b)] == ["mapa", "intra_processo", "duracao_s", "cpu", "threads"]
    assert ("mapa", "tb3_sandbox_010.yaml", "padrão do Nav2") in bench.cenario_diferente(a, b)
    del b["cenario"]["mapa"]                                          # JSON de antes de o campo existir
    assert ("mapa", "tb3_sandbox_010.yaml", "não registrado") in bench.cenario_diferente(a, b)


# Qt numa sessão Wayland: o contorno dos wrappers do WP05 (abrir-gui), também no ros2 launch do gros sim

@pytest.mark.parametrize("env,conf,esperado", [
    ({"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":1"}, "xcb", ("xcb", None)),
    ({"WAYLAND_DISPLAY": "wayland-0"}, "wayland", ("wayland", None)),
    ({"DISPLAY": ":1"}, "xcb", (None, None)),                                        # X11 ou SSH: não mexe
    ({"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":1"}, "", (None, None)),            # ros.conf vazio = não mexe
    ({"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":1", "GROS_QT_QPA_PLATFORM": ""}, "xcb", (None, None)),
    ({"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":1", "GROS_QT_QPA_PLATFORM": "wayland"}, "xcb", ("wayland", None)),
])
def test_plataforma_qt(env, conf, esperado):
    assert L.plataforma_qt(env, conf) == esperado


def test_plataforma_qt_sem_xwayland_avisa():
    plat, aviso = L.plataforma_qt({"WAYLAND_DISPLAY": "wayland-0"}, "xcb")
    assert plat is None and "XWayland" in aviso


@pytest.fixture
def ambiente_falso(tmp_path, monkeypatch):
    """preparar_env sem ROS: o 'source setup.bash' devolve este dict; /etc/gros = o ros.conf do gros-core."""
    etc = tmp_path / "etc"
    etc.mkdir()
    shutil.copy(RAIZ / "packages" / "gros-core" / "raiz" / "etc" / "gros" / "ros.conf", etc / "ros.conf")
    monkeypatch.setattr(gros, "ETC", str(etc))
    base = {"PATH": "/usr/bin:/bin"}
    monkeypatch.setattr(L, "ambiente_ros", lambda distro, *a, **k: dict(base))
    return base


def env_do_sim(tmp_path, gui, nivel):
    return L.preparar_env(gros, {"gui": gui, "nivel": nivel, "env": {}}, str(tmp_path))


def test_sim_com_janela_usa_xwayland(ambiente_falso, tmp_path, config_isolada):
    ambiente_falso.update(WAYLAND_DISPLAY="wayland-0", DISPLAY=":1")
    assert env_do_sim(tmp_path, True, 2)["QT_QPA_PLATFORM"] == "xcb"          # --gui: RViz pelo ros2 launch
    assert env_do_sim(tmp_path, False, 3)["QT_QPA_PLATFORM"] == "xcb"         # nível 3: gz sim com janela
    assert "QT_QPA_PLATFORM" not in env_do_sim(tmp_path, False, 2)             # sem janela (e o bench): não mexe
    ambiente_falso["QT_QPA_PLATFORM"] = "wayland"                              # herdado da sessão: o contorno vence,
    assert env_do_sim(tmp_path, True, 2)["QT_QPA_PLATFORM"] == "xcb"          # como no abrir-gui
    assert env_do_sim(tmp_path, False, 2)["QT_QPA_PLATFORM"] == "wayland"
    del ambiente_falso["QT_QPA_PLATFORM"]
    (config_isolada / "gros").mkdir(parents=True)
    (config_isolada / "gros" / "ros.conf").write_text("[qt]\nplataforma = wayland\n", encoding="utf-8")
    assert env_do_sim(tmp_path, True, 2)["QT_QPA_PLATFORM"] == "wayland"      # o ros.conf do usuário vence o /etc
    (config_isolada / "gros" / "ros.conf").write_text("[qt]\nplataforma =\n", encoding="utf-8")
    assert "QT_QPA_PLATFORM" not in env_do_sim(tmp_path, True, 2)             # vazio = não mexe


@pytest.mark.skipif(os.name != "posix" or not shutil.which("bash"), reason="precisa de Linux (o abrir-gui é bash)")
def test_contrato_qt_igual_ao_abrir_gui(ambiente_falso, tmp_path, config_isolada):
    """Nas mesmas condições, o gros sim põe o mesmo QT_QPA_PLATFORM que o wrapper do RViz (WP05) poria."""
    real = tmp_path / "bin"
    real.mkdir()
    (real / "rviz2").write_text('#!/bin/sh\necho "qt=${QT_QPA_PLATFORM-<sem>}"\n')
    (real / "rviz2").chmod(0o755)
    wrapper = RAIZ / "packages" / "gros-desktop" / "raiz" / "usr" / "lib" / "gros" / "ros" / "bin" / "rviz2"
    usuario = config_isolada / "gros" / "ros.conf"
    usuario.parent.mkdir(parents=True)
    casos = 0
    for conf in (None, "[qt]\nplataforma = wayland\n", "[qt]\nplataforma =\n"):
        if conf is None:
            usuario.unlink(missing_ok=True)
        else:
            usuario.write_text(conf, encoding="utf-8")
        for extra in ({}, {"GROS_QT_QPA_PLATFORM": ""}, {"GROS_QT_QPA_PLATFORM": "wayland"}, {"QT_QPA_PLATFORM": "wayland"}):
            for tela in ({"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":1"}, {"WAYLAND_DISPLAY": "wayland-0"}, {"DISPLAY": ":1"}):
                env = {"PATH": f"{real}:/usr/bin:/bin", "HOME": str(tmp_path), "XDG_CONFIG_HOME": str(config_isolada),
                       "GROS_ETC": gros.ETC, "GROS_ROS": "1", **extra, **tela}
                r = subprocess.run([str(wrapper)], capture_output=True, text=True, env=env, timeout=30)
                assert r.returncode == 0, r.stderr
                ambiente_falso.clear()
                ambiente_falso.update(env)
                do_sim = env_do_sim(tmp_path, True, 2).get("QT_QPA_PLATFORM", "<sem>")
                assert r.stdout.strip() == f"qt={do_sim}", (conf, extra, tela)
                casos += 1
    assert casos == 36



# ------------------------------------------------------------------ bench que falhou não passa por melhora

class SessaoSemProcessos:
    def pids(self):
        return []


def json_de_bench_que_nao_subiu():
    """O que o gros bench grava quando o Nav2 não sobe: nenhuma amostra, nenhuma meta."""
    procs, total = bench.Amostrador(SessaoSemProcessos()).resumo()
    r = resultado(ram_sistema_pico_mb=None, swap_pico_mb=None, fator_tempo_real=None, ciclos_perdidos__por_minuto=None,
                  tempo_ate_nav2_ativo_s=None, tempo_ate_primeira_meta_aceita_s=None, metas__taxa_sucesso=None,
                  metas__tempo_medio_s=None, metas__alcancadas=0, erro="bt_navigator não ficou ativo em 240 s",
                  processos_que_morreram=[])
    r["resultados"].update(total=total, processos=procs)
    return r


def test_sem_amostra_grava_null_e_nao_zero():
    procs, total = bench.Amostrador(SessaoSemProcessos()).resumo()
    assert procs == {} and total["amostras"] == 0
    assert total["cpu_medio_pct"] is None and total["pss_medio_mb"] is None and total["rss_pico_mb"] is None


def test_bench_que_falhou_e_regressao_na_comparacao(tmp_path, capsys):
    a, ruim = tmp_path / "a.json", tmp_path / "ruim.json"
    a.write_text(json.dumps(resultado()))
    ruim.write_text(json.dumps(json_de_bench_que_nao_subiu()))
    so = lambda base, atual: bench.so_comparar(argparse.Namespace(comparar=str(base), atual=str(atual)))  # noqa: E731
    assert so(a, ruim) == bench.REGRESSAO
    saida = capsys.readouterr()
    assert "FALHOU" in saida.err and "bt_navigator" in saida.err and "nenhuma regressão" not in saida.out
    # números bons, mas um processo morreu ou nenhuma meta chegou: também não passa
    for estrago in ({"processos_que_morreram": ["x"]}, {"metas__alcancadas": 0}):
        ruim.write_text(json.dumps(resultado(**estrago)))
        assert so(a, ruim) == bench.REGRESSAO
    assert so(ruim, a) == 1 and "não serve de referência" in capsys.readouterr().err
    assert so(a, a) == 0


# ------------------------------------------------------------------ TB4: a pose inicial é no quadro do mapa

@pytest.mark.parametrize("robo", sorted(L.ROBOS))
def test_pose_inicial_cai_em_area_livre_do_mapa(robo):
    mapas = Path("/opt/ros/lyrical/share/nav2_bringup/maps")
    r = L.ROBOS[robo]
    # tamanho conhecido dos mapas do Lyrical (origem x, y, largura, altura em m): vale também onde não há ROS
    x0, y0, larg, alt = {"tb3_sandbox.yaml": (-10.0, -10.0, 19.2, 19.2), "depot.yaml": (0.0, 0.0, 30.2, 15.35)}[r["mapa"]]
    lite = r.get("lite_pose0", r["pose0"])
    assert -3 < lite[0] < 3.5 and -2.75 < lite[1] < 2.75, "a pose do perfil lite está fora do tb3_sandbox"
    x, y, _ = r["pose0"]
    assert x0 < x < x0 + larg and y0 < y < y0 + alt, "a pose inicial está fora do mapa"
    if not (mapas / r["mapa"]).is_file():
        pytest.skip("sem o Nav2 aqui: o pixel do mapa não foi conferido")
    pytest.importorskip("yaml")
    import yaml
    gerar = carregar("gros_gerar_perfis", PERFIS / "gerar.py")
    m = yaml.safe_load((mapas / r["mapa"]).read_text(encoding="utf-8"))
    w, h, px = gerar.ler_pgm((mapas / m["image"]).read_bytes())
    assert [m["origin"][0], m["origin"][1]] == [x0, y0]
    assert (w * m["resolution"], h * m["resolution"]) == pytest.approx((larg, alt))
    raio = round(0.25 / m["resolution"])                                  # o robô inteiro, não só o centro
    cx, cy = int((x - x0) / m["resolution"]), h - 1 - int((y - y0) / m["resolution"])
    assert min(px[j * w + i] for j in range(cy - raio, cy + raio + 1) for i in range(cx - raio, cx + raio + 1)) >= 250


# ------------------------------------------------------------------ prazo do servidor de ação (erros 107 e 207)

@pytest.mark.parametrize("arq", ["lite/nav2_params.yaml", "padrao/nav2_params_sem_fma.yaml"])
def test_prazo_do_servidor_de_acao_aguenta_cpu_ocupada(arq):
    assert "default_server_timeout: 1000\n" in (PERFIS / arq).read_text(encoding="utf-8")


# ------------------------------------------------------------------ a simulação não sai na rede local

def test_simulacao_fica_nesta_maquina_mesmo_com_net_lan(ambiente_falso, tmp_path, config_isolada):
    (config_isolada / "gros").mkdir(parents=True)
    (config_isolada / "gros" / "ros.env").write_text(
        "ROS_AUTOMATIC_DISCOVERY_RANGE=SUBNET\nROS_STATIC_PEERS=192.168.0.7\nROS_DOMAIN_ID=42\n", encoding="utf-8")
    env = env_do_sim(tmp_path, False, 2)
    assert env["ROS_AUTOMATIC_DISCOVERY_RANGE"] == "LOCALHOST" and "ROS_STATIC_PEERS" not in env
    assert env["ROS_DOMAIN_ID"] == "42"                                    # o domínio continua o do usuário
    ambiente_falso["ROS_AUTOMATIC_DISCOVERY_RANGE"] = "SUBNET"             # o setup.bash do Lyrical põe SUBNET
    assert env_do_sim(tmp_path, False, 0)["ROS_AUTOMATIC_DISCOVERY_RANGE"] == "LOCALHOST"
    env = L.preparar_env(gros, {"gui": False, "nivel": 2, "env": {}, "rede": True}, str(tmp_path))
    assert env["ROS_AUTOMATIC_DISCOVERY_RANGE"] == "SUBNET" and env["ROS_STATIC_PEERS"] == "192.168.0.7"


def test_quem_vence_no_ambiente_usuario_depois_gros_ros_depois_setup(ambiente_falso, tmp_path, config_isolada, monkeypatch):
    """O setup.bash já traz valores (ROS_AUTOMATIC_DISCOVERY_RANGE=SUBNET no Lyrical): não podem passar por cima da
    escolha do `gros ros`, nem ela por cima do que o usuário exportou."""
    ambiente_falso.update(ROS_DOMAIN_ID="0", RMW_IMPLEMENTATION="rmw_do_setup")
    (config_isolada / "gros").mkdir(parents=True)
    (config_isolada / "gros" / "ros.env").write_text("ROS_DOMAIN_ID=42\nRMW_IMPLEMENTATION=rmw_zenoh_cpp\n", encoding="utf-8")
    for k in ("ROS_DOMAIN_ID", "RMW_IMPLEMENTATION"):
        monkeypatch.delenv(k, raising=False)
    env = env_do_sim(tmp_path, False, 0)
    assert (env["ROS_DOMAIN_ID"], env["RMW_IMPLEMENTATION"]) == ("42", "rmw_zenoh_cpp")
    monkeypatch.setenv("ROS_DOMAIN_ID", "7")
    assert env_do_sim(tmp_path, False, 0)["ROS_DOMAIN_ID"] == "7"


def test_rmw_que_nao_esta_instalado_e_descartado(ambiente_falso, tmp_path, config_isolada, capsys):
    libs = tmp_path / "lib"
    libs.mkdir()
    (libs / "librmw_cyclonedds_cpp.so").touch()
    ambiente_falso["LD_LIBRARY_PATH"] = f"/nada:{libs}"
    (config_isolada / "gros").mkdir(parents=True)
    escolha = config_isolada / "gros" / "ros.env"
    escolha.write_text("RMW_IMPLEMENTATION=rmw_zenoh_cpp\n", encoding="utf-8")
    assert "RMW_IMPLEMENTATION" not in env_do_sim(tmp_path, False, 0) and "rmw_zenoh_cpp não está instalado" in capsys.readouterr().err
    escolha.write_text("RMW_IMPLEMENTATION=rmw_cyclonedds_cpp\n", encoding="utf-8")
    assert env_do_sim(tmp_path, False, 0)["RMW_IMPLEMENTATION"] == "rmw_cyclonedds_cpp"


def test_zenoh_vai_por_um_roteador_so_desta_maquina(ambiente_falso, tmp_path, config_isolada, monkeypatch, capsys):
    """O Zenoh não olha o ROS_AUTOMATIC_DISCOVERY_RANGE: com `rmw = rmw_zenoh_cpp` no ros.conf e o roteador do dono ligado,
    um robô na rede recebia o /cmd_vel da simulação."""
    libs, ros = tmp_path / "lib", tmp_path / "ros"
    libs.mkdir()
    (libs / "librmw_zenoh_cpp.so").touch()
    zenohd = ros / "lib" / "rmw_zenoh_cpp" / "rmw_zenohd"
    zenohd.parent.mkdir(parents=True)
    zenohd.touch()
    ambiente_falso.update(LD_LIBRARY_PATH=str(libs), AMENT_PREFIX_PATH=f"/nada:{ros}")
    (config_isolada / "gros").mkdir(parents=True)
    (config_isolada / "gros" / "ros.env").write_text(
        'RMW_IMPLEMENTATION=rmw_zenoh_cpp\nZENOH_CONFIG_OVERRIDE=connect/endpoints=["tcp/192.168.0.7:7447"]\n'
        "ZENOH_SESSION_CONFIG_URI=/x.json5\nZENOH_ROUTER_CONFIG_URI=/y.json5\n", encoding="utf-8")

    def preparar(ocupada, rede=False):
        monkeypatch.setattr(L, "porta_atende", lambda _p: ocupada)
        plano = {"gui": False, "nivel": 2, "env": {}, "rede": rede}
        return L.preparar_env(gros, plano, str(tmp_path)), plano["roteador"]

    for ocupada in (False, True):                                      # True: o dono já ligou o roteador dele, na 7447
        env, r = preparar(ocupada)
        assert (r["porta"] == 7447) is not ocupada
        assert env["ZENOH_CONFIG_OVERRIDE"] == f'connect/endpoints=["tcp/127.0.0.1:{r["porta"]}"]'
        assert r["cmd"] == ["env", f'ZENOH_CONFIG_OVERRIDE=listen/endpoints=["tcp/127.0.0.1:{r["porta"]}"]', str(zenohd)]
        assert "ZENOH_SESSION_CONFIG_URI" not in env and "ZENOH_ROUTER_CONFIG_URI" not in env
        assert ("de outro terminal" in capsys.readouterr().out) is ocupada
    env, r = preparar(True, rede=True)                                 # --rede: a configuração e o roteador são os do dono
    assert r is None and "192.168.0.7" in env["ZENOH_CONFIG_OVERRIDE"]
    assert preparar(False, rede=True)[1] == {"cmd": [str(zenohd)], "porta": 7447}


def test_so_o_sim_tem_a_opcao_rede(parser, ros_falso, capsys):
    assert montar(parser, "sim", "tb3")["rede"] is False and montar(parser, "sim", "tb3", "--rede")["rede"] is True
    assert sim.montar_plano(bench.args_do_sim(parser.parse_args(["bench"])), gros, flags=set())["rede"] is False
    with pytest.raises(SystemExit):
        parser.parse_args(["bench", "--rede"])


# ------------------------------------------------------------------ máquina ocupada: mensagem, não traceback

def test_ambiente_lento_vira_mensagem(monkeypatch):
    def demora(*_, **k):
        raise subprocess.TimeoutExpired("bash", k.get("timeout"))
    monkeypatch.setattr(L.os.path, "exists", lambda _c: True)
    monkeypatch.setattr(L.subprocess, "run", demora)
    with pytest.raises(L.ErroPlano, match="ocupada"):
        L.ambiente_ros("lyrical")


@pytest.mark.parametrize("falha,trecho,codigo", [
    (subprocess.TimeoutExpired("xacro", 1), "ocupada", 1), (FileNotFoundError("xacro"), "gros install ros", 4)])
def test_xacro_que_nao_termina_vira_mensagem(monkeypatch, tmp_path, falha, trecho, codigo):
    def quebra(*_, **__):
        raise falha
    monkeypatch.setattr(L.subprocess, "run", quebra)
    s = L.Sessao({"nivel": 2, "lancar": ["ros2", "launch", "x"],
                  "gz": {"xacro_args": [], "mundo_xacro": "m.xacro", "servidor": ["gz"]}}, {}, str(tmp_path))
    with pytest.raises(L.ErroPlano, match=trecho) as e:
        s.iniciar()
    assert e.value.codigo == codigo and not s.procs


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="o bench não roda como root")
@pytest.mark.parametrize("onde", ["preparar_env", "iniciar"])
def test_bench_mostra_erro_do_plano_sem_traceback(parser, ros_falso, monkeypatch, tmp_path, capsys, onde):
    def quebra(*_, **__):
        raise L.ErroPlano("deu ruim", 4)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "estado"))
    monkeypatch.setattr(bench.lib(), "preparar_env", quebra if onde == "preparar_env" else lambda *_: dict(os.environ))
    monkeypatch.setattr(bench.lib().Sessao, "iniciar", quebra)
    monkeypatch.setattr(bench.time, "sleep", lambda _s: None)
    assert bench.executar(parser.parse_args(["bench", "--level", "0"]), gros) == 4
    assert "deu ruim" in capsys.readouterr().err


def test_mensagem_do_nav2_traz_o_prazo_que_valeu():
    metas = carregar("gros_cli_nav_metas", CLI / "_nav_metas.py")
    with pytest.raises(TimeoutError, match="amcl não ficou ativo em 15 s"):
        metas.exigir_ativo(lambda _no, _prazo: False, "amcl", 15.2)
    metas.exigir_ativo(lambda _no, _prazo: True, "amcl", 15.2)


# ------------------------------------------------------------------ desligamento: nada fica para trás
# O gros de verdade (sim.executar e bench.executar) num processo à parte, com uma simulação e um ajudante falsos.

MOTORISTA = """
import argparse, os, signal, sys, time
from pathlib import Path
raiz, comando, lancar, ajudante, pasta, extra = sys.argv[1:7]
signal.signal(signal.SIGINT, signal.default_int_handler)      # quem roda a suíte com & deixa o SIGINT ignorado
sys.path.insert(0, raiz + "/tests")
import test_sim_bench as T
L, modulo = T.L, getattr(T, comando)
plano = {"robo": "tb3", "nivel": 0, "nivel_pedido": 0, "perfil": "lite", "gui": False, "controlador": "x", "avisos": [],
         "params": "", "gz": None, "pose0": (0, 0, 0), "env": {}, "localizador": "loopback", "rede": False,
         "launch_args": {"use_composition": "True", "use_intra_process_comms": "True"}, "lancar": ["bash", "-c", lancar]}
for s in (T.sim, T.bench._sim()):
    s.montar_plano = lambda *a, **k: dict(plano)
L.preparar_env = lambda *a: dict(os.environ)
Path(pasta, "ajudante.py").write_text(ajudante)
L.ajudante = lambda: pasta + "/ajudante.py"
ap = argparse.ArgumentParser()
sub = ap.add_subparsers()
T.sim.registrar(sub, T.gros); T.bench.registrar(sub, T.gros)
sys.exit(modulo.executar(ap.parse_args([comando] + extra.split()), T.gros))
"""
AJUDANTE_OK = """
import json, sys
json.dump({"metas": []}, open(sys.argv[sys.argv.index("--saida") + 1], "w"))
"""
AJUDANTE_PRESO = """
import signal, time
signal.signal(signal.SIGINT, signal.SIG_IGN if TEIMOSO else signal.default_int_handler)
while True: time.sleep(1)
"""
AJUDANTE_SEM_NAV2 = AJUDANTE_OK.replace('"metas": []', '"metas": [], "erro": "amcl não ficou ativo em 2 s"') + "sys.exit(4)\n"
so_linux = pytest.mark.skipif(os.name != "posix" or not shutil.which("setpriv"), reason="precisa de Linux")


# sai no primeiro SIGINT, como o ros2 launch (o "&" do bash deixa o SIGINT ignorado nos filhos: quem os derruba é o trap)
OBEDIENTE = "trap 'kill $(jobs -p); exit 0' INT TERM; sleep 600 & sleep 600 & wait"


class Motorista:
    def __init__(self, tmp_path, comando="sim", lancar=OBEDIENTE, ajudante=AJUDANTE_OK, extra="tb3", **kw):
        self.marca = f"GROS_TESTE_{tmp_path.name}"
        (tmp_path / "motorista.py").write_text(MOTORISTA, encoding="utf-8")
        env = dict(os.environ, XDG_STATE_HOME=str(tmp_path / "estado"), XDG_CONFIG_HOME=str(tmp_path / "cfg"))
        env[self.marca] = "1"
        kw = {"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT, "text": True, **kw}
        self.p = subprocess.Popen([sys.executable, str(tmp_path / "motorista.py"), str(RAIZ), comando, lancar, ajudante,
                                   str(tmp_path), extra], env=env, stdin=subprocess.DEVNULL, start_new_session=True, **kw)

    def vivos(self):
        """Todo processo que herdou a marca, menos o próprio gros (e os zumbis)."""
        achados = []
        for d in Path("/proc").iterdir():
            if d.name.isdigit() and int(d.name) != self.p.pid:
                try:
                    if self.marca.encode() in (d / "environ").read_bytes() and \
                            (d / "stat").read_text().rsplit(")", 1)[1].split()[0] != "Z":
                        achados.append((d / "cmdline").read_bytes().replace(b"\0", b" ").decode())
                except OSError:
                    pass
        return achados

    def esperar(self, condicao, prazo=120):
        fim = time.time() + prazo
        while time.time() < fim:
            if condicao(self.vivos()):
                return
            time.sleep(0.1)
        raise AssertionError(f"não aconteceu em {prazo} s: {self.vivos()}")

    def simulando(self, ajudante=False):
        self.esperar(lambda v: sum("sleep 600" in c for c in v) >= 2 and (not ajudante or any("ajudante.py" in c for c in v)))

    def fim(self, prazo=90):
        try:
            return self.p.communicate(timeout=prazo)[0]
        finally:
            if self.p.poll() is None:
                self.p.kill()


TEIMOSA = "trap '' INT TERM; sleep 600 & sleep 600 & while :; do wait; sleep 1; done"


@so_linux
@pytest.mark.parametrize("sinal,codigo", [("SIGTERM", 143), ("SIGHUP", 129), ("SIGINT", 0)])
def test_sim_encerrado_por_sinal_nao_deixa_orfao(tmp_path, sinal, codigo):
    m = Motorista(tmp_path)
    m.simulando()
    time.sleep(1)
    antes = time.time()
    m.p.send_signal(getattr(signal, sinal))
    saida = m.fim()
    assert m.vivos() == [] and m.p.returncode == codigo, saida
    assert time.time() - antes < 28, "o desligamento esperou por processo que já tinha morrido"


@so_linux
@pytest.mark.parametrize("comando,extra", [("sim", "tb3 --meta 1 1"), ("bench", "--level 0")])
def test_sinal_com_o_ajudante_no_meio(tmp_path, comando, extra):
    m = Motorista(tmp_path, comando, ajudante=AJUDANTE_PRESO.replace("TEIMOSO", "False"), extra=extra)
    m.simulando(ajudante=True)
    m.p.send_signal(signal.SIGTERM)
    saida = m.fim()
    assert m.vivos() == [] and m.p.returncode == 143, saida


@so_linux
def test_segundo_ctrl_c_vai_direto_ao_sigkill(tmp_path):
    """Com o ajudante e a simulação ignorando o SIGINT, o segundo Ctrl+C não abandona o desligamento: apressa."""
    m = Motorista(tmp_path, lancar=TEIMOSA, ajudante=AJUDANTE_PRESO.replace("TEIMOSO", "True"), extra="tb3 --meta 1 1")
    m.simulando(ajudante=True)
    antes = time.time()
    for _ in range(4):
        m.p.send_signal(signal.SIGINT)
        time.sleep(1)
    saida = m.fim()
    assert m.vivos() == [] and m.p.returncode == 1, saida
    assert time.time() - antes < 35, saida             # sem a pressa: 15 do ajudante + 20 + 8


@so_linux
def test_terminal_fechado_nao_deixa_orfao(tmp_path):
    """O HUP de verdade: o gros num pty, e o lado do terminal some."""
    import pty
    mestre, escravo = pty.openpty()
    m = Motorista(tmp_path, stdout=escravo, stderr=escravo, text=False)
    os.close(escravo)
    m.simulando()
    time.sleep(1)
    os.close(mestre)
    m.p.send_signal(signal.SIGHUP)                 # o kernel só manda sozinho ao dono do terminal
    m.fim()
    assert m.vivos() == [] and m.p.returncode == 129


@so_linux
def test_gros_morto_com_sigkill_leva_a_simulacao_junto(tmp_path):
    m = Motorista(tmp_path, lancar="exec sleep 600", ajudante=AJUDANTE_PRESO.replace("TEIMOSO", "False"), extra="tb3 --meta 1 1")
    m.esperar(lambda v: any("sleep 600" in c for c in v) and any("ajudante.py" in c for c in v))
    m.p.kill()
    m.fim()
    m.esperar(lambda v: v == [], prazo=20)


@so_linux
def test_parar_nao_espera_por_zumbi(tmp_path):
    s = L.Sessao({"nivel": 0, "gz": None, "lancar": ["sleep", "600"]}, dict(os.environ), str(tmp_path))
    s.iniciar()
    antes = time.monotonic()
    s.parar()
    assert time.monotonic() - antes < 3 and s.pids() == [] and s.procs[0].returncode is not None


@so_linux
def test_roteador_sobe_antes_da_simulacao_e_e_desligado_com_ela(tmp_path):
    porta = L.porta_livre()
    ouvir = f"import socket, time; time.sleep(1); s = socket.create_server(('127.0.0.1', {porta})); time.sleep(600)"
    s = L.Sessao({"nivel": 0, "gz": None, "lancar": ["sleep", "600"],
                  "roteador": {"cmd": [sys.executable, "-c", ouvir], "porta": porta}}, dict(os.environ), str(tmp_path))
    try:
        s.iniciar()
        assert L.porta_atende(porta) and [p.nome for p in s.procs][1] == "sleep 600"
    finally:
        s.parar()
    assert s.pids() == [] and not L.porta_atende(porta)


# ------------------------------------------------------------------ gros sim sem --meta: o código de saída diz a verdade

@so_linux
def test_sim_sem_nav2_sai_1_e_nao_diz_que_esta_rodando(tmp_path):
    m = Motorista(tmp_path, ajudante=AJUDANTE_SEM_NAV2, extra="tb3 --tempo 4")
    saida = m.fim()
    assert m.p.returncode == 1 and "o Nav2 não ficou pronto: amcl não ficou ativo em 2 s" in saida, saida
    assert "gros sim: rodando" not in saida and m.vivos() == []


@so_linux
def test_sim_que_termina_sozinha_sai_1(tmp_path):
    m = Motorista(tmp_path, lancar="sleep 4; exit 3")
    saida = m.fim()
    assert m.p.returncode == 1 and "terminou sozinha" in saida and "código 3" in saida, saida


@so_linux
def test_verboso_mostra_e_guarda_no_log(tmp_path):
    queda = "[ERROR] [component_container-3]: process has died [pid 1, exit code -11, cmd x]."
    m = Motorista(tmp_path, lancar=f"echo '{queda}'; sleep 600", extra="tb3 --verboso --tempo 3")
    saida = m.fim()
    (log,) = (tmp_path / "estado").rglob("launch.log")
    assert queda in log.read_text() and saida.count("process has died") == 2, saida      # a saída do ROS e o resumo do gros
    assert m.p.returncode == 1
