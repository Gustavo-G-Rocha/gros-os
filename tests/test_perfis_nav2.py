"""Nav2 leve: prazos que dependem da frequência dos mapas de custo (ADR 0009, achado 7), folga do plano no mapa de 0,10 m
(achado 8) e o roteiro da simulação em chroot. Sem ROS: a prova com o robô andando é o tests/sim-chroot.sh."""
import importlib.util
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")
RAIZ = Path(__file__).resolve().parents[1]
LITE = RAIZ / "ros" / "perfis" / "lite" / "nav2_params.yaml"


def carregar(nome, caminho):
    spec = importlib.util.spec_from_file_location(nome, caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gerar = carregar("gros_gerar_perfis_nav2", RAIZ / "ros" / "perfis" / "gerar.py")
sonda = carregar("gros_sim_sonda", RAIZ / "tests" / "sim_sonda.py")


@pytest.fixture
def lite():
    return yaml.safe_load(LITE.read_text(encoding="utf-8"))


def no(p, nome):
    p = p[nome]
    return (p.get(nome) or p)["ros__parameters"]


@pytest.mark.parametrize("quem, prazo, mapa", [
    ("controller_server", "costmap_update_timeout", "local_costmap"),
    ("controller_server", "failure_tolerance", "local_costmap"),
    ("planner_server", "costmap_update_timeout", "global_costmap"),
])
def test_prazo_acompanha_o_ciclo_do_mapa(lite, quem, prazo, mapa):
    """Mapa limpo só volta a valer na próxima atualização. Mexeu na frequência, o prazo muda junto (gerar.py faz a conta)."""
    ciclos = no(lite, quem)[prazo] * no(lite, mapa)["update_frequency"]
    assert 1.4 <= ciclos <= 2, f"{quem}.{prazo} dá {ciclos:.2f} ciclo(s) do {mapa}: tem de ser um e meio"


def test_prazos_do_controlador_fecham_com_o_resto(lite):
    ctl = no(lite, "controller_server")
    ciclo_mapa, ciclo_ctl = 1 / no(lite, "local_costmap")["update_frequency"], 1 / ctl["controller_frequency"]
    assert ctl["failure_tolerance"] > ciclo_mapa + ciclo_ctl          # vê um mapa mais novo antes de desistir
    assert ctl["costmap_update_timeout"] < no(lite, "velocity_smoother")["velocity_timeout"]    # espera com o robô andando


def base(local, glob, **ctl):
    return {"controller_server": {"ros__parameters": {"costmap_update_timeout": 0.3, "failure_tolerance": 0.3, **ctl}},
            "planner_server": {"ros__parameters": {"costmap_update_timeout": 1.0}},
            "velocity_smoother": {"ros__parameters": {"velocity_timeout": 1.0}},
            "local_costmap": {"local_costmap": {"ros__parameters": {"update_frequency": local}}},
            "global_costmap": {"global_costmap": {"ros__parameters": {"update_frequency": glob}}}}


def test_gerador_calcula_os_prazos_pela_frequencia():
    p = base(2.0, 0.25)
    gerar.prazos_dos_mapas(p)
    assert no(p, "controller_server") == {"costmap_update_timeout": 0.75, "failure_tolerance": 0.75}
    assert no(p, "planner_server")["costmap_update_timeout"] == 6.0


@pytest.mark.parametrize("p", [base(1.0, 0.5), base(3.0, 0.5, costmap_update_timeout=0.4)],
                         ids=["espera maior que a do suavizador", "upstream mudou"])
def test_gerador_para_em_vez_de_gerar_prazo_errado(p):
    with pytest.raises(SystemExit):
        gerar.prazos_dos_mapas(p)


# ------------------------------------------------------------------ o plano só passa onde o robô cabe

def test_plano_no_mapa_grosso_deixa_o_robo_passar(lite):
    """Toda célula que o mapa global aceita deixa o robô (com o 1 cm de folga do Nav2) fora do quadrado do obstáculo. Com o
    raio do upstream, a célula na diagonal passava a 21 cm da quina com um robô de 23."""
    glo, robo = no(lite, "global_costmap"), no(lite, "local_costmap")["robot_radius"] + 0.01
    res, dentro = glo["resolution"], glo["robot_radius"] * math.cos(math.pi / 16)      # o contorno do Nav2 tem 16 lados
    aceitas = [(i, j) for i in range(12) for j in range(12) if math.hypot(i, j) * res > dentro]
    folga = min(math.hypot(max(i - 0.5, 0), max(j - 0.5, 0)) * res for i, j in aceitas)
    assert folga >= robo, f"o plano pode passar a {folga:.3f} m do obstáculo, e o robô precisa de {robo:.2f}"


def test_celula_encostada_custa_mais_que_a_do_meio(lite):
    glo = no(lite, "global_costmap")
    custo = [50 + 0.8 * 252 * math.exp(-glo["inflation_layer"]["cost_scaling_factor"] * (d - glo["robot_radius"]))
             for d in (0.30, 0.40)]                                    # NavFn: 50 + 0,8 × custo; 1ª célula livre e a seguinte
    assert custo[0] > 1.8 * custo[1]


def test_loopback_nao_engorda_o_mapa_e_o_rpp_nao_corta_a_curva(lite):
    assert no(lite, "loopback_simulator")["scan_noise_std"] == 0
    seguir = no(lite, "controller_server")["FollowPath"]
    assert seguir["min_lookahead_dist"] < seguir["lookahead_dist"] <= 0.5 and not seguir["use_velocity_scaled_lookahead_dist"]


def test_gerador_soma_a_meia_diagonal_da_celula():
    g = {"robot_radius": 0.22, "resolution": 0.2, "inflation_layer": {"cost_scaling_factor": 3.0}}
    gerar.folga_do_mapa_grosso(g)
    assert g["robot_radius"] == 0.36
    with pytest.raises(SystemExit):
        gerar.folga_do_mapa_grosso(g)                                  # aplicar duas vezes, ou upstream diferente


# ------------------------------------------------------------------ tests/sim-chroot.sh e tests/sim_sonda.py

def test_sonda_so_limpa_com_o_robo_andando_e_deixa_folga():
    estado = {}
    xs = [0, 0, 0.1, 0.29, 0.31, 0.5, 0.7, 0.9, 0.1]                   # voltar para perto da partida não a desarma
    assert [sonda.hora_de_limpar(estado, (x, 0.0), 3) for x in xs] == [False] * 4 + [True, False, False, True, False]


@pytest.mark.parametrize("args, env, trecho", [
    (["7"], {}, "nível 0 a 3"),
    (["0", "0"], {}, "nível 0 a 3"),
    (["0"], {"GROS_SIM_LIMPAR": "tudo"}, "GROS_SIM_LIMPAR"),
    (["0"], {"GROS_SIM_ROBO": "outro"}, "GROS_SIM_ROBO"),
    (["0"], {"GROS_SIM_GUARDAR": "/srv/gros-lab/sim-chroot/reg"}, "apagada no fim"),
])
def test_roteiro_recusa_pedido_errado_antes_de_mexer_em_algo(args, env, trecho):
    bash = shutil.which("bash")
    if os.name == "nt" or not bash:
        pytest.skip("o roteiro é do Linux")
    r = subprocess.run([bash, str(RAIZ / "tests" / "sim-chroot.sh"), *args], capture_output=True, text=True,
                       env={"PATH": os.environ["PATH"], "GROS_CHROOT_BASE": "/nao/existe", **env})
    assert r.returncode == 2 and trecho in r.stderr, r.stdout + r.stderr


def test_sonda_recusa_mapa_que_nao_conhece():
    r = subprocess.run([sys.executable, str(RAIZ / "tests" / "sim_sonda.py"), "--limpar", "outro"], capture_output=True, text=True)
    assert r.returncode == 2 and "local e global" in r.stderr
