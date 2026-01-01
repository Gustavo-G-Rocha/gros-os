"""Biblioteca comum do `gros sim` e do `gros bench` (começa com _ : não é subcomando).

Só biblioteca padrão. O que precisa do ROS (rclpy) roda num subprocesso: _nav_metas.py.
Plano mestre 7.5 (níveis de simulação) e 7.6 (bench). Decisões: docs/adr/0009-perfis-lite-sim-bench.md.
"""
import contextlib
import glob
import importlib.util
import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import threading
import time

AQUI = os.path.dirname(os.path.realpath(__file__))
SEM_ROS = 4                      # código de saída: ROS/Nav2 ausente
NIVEIS = {
    0: "Nav2 + simulador loopback (sem física)",
    1: "Nav2 + simulador 2D",
    2: "Gazebo só servidor, sem janela",
    3: "Gazebo com interface",
}
PERFIS = ("lite", "padrao")
RENDER = ("auto", "ogre2", "ogre", "software")

ROBOS = {
    "tb3": {
        "sim_pkg": "nav2_minimal_tb3_sim",
        "loopback": "tb3_loopback_simulation_launch.py",
        "gazebo": "tb3_simulation_launch.py",
        "mundo": "worlds/tb3_sandbox.sdf.xacro",
        "robo": "urdf/gz_waffle.sdf.xacro",
        "recursos": ["models"],
        "pose0": (-2.0, -0.5, 0.0),       # no quadro `map`; no tb3_sandbox ele coincide com o mundo do Gazebo
        "mapa": "tb3_sandbox.yaml",
        "lite_gz": ("gz/tb3_sandbox_lite.sdf.xacro", "gz/gz_waffle_lite.sdf.xacro"),
        "lite_mapa": "mapas/tb3_sandbox_010.yaml",
    },
    "tb4": {
        "sim_pkg": "nav2_minimal_tb4_sim",
        "loopback": "tb4_loopback_simulation_launch.py",
        "gazebo": "tb4_simulation_launch.py",
        "mundo": "worlds/depot.sdf",
        "robo": None,                     # o tb4_simulation_launch.py já aponta o modelo dele
        "recursos": ["worlds"],
        # quadro `map`: o launch do Nav2 nasce o robô em (-8, 0) do MUNDO, que tem a origem no meio do depot; o mapa
        # tem a origem no canto. Deslocamento (15,17; 7,88), achado sobrepondo o modelo do depot ao mapa (ADR 0009)
        "pose0": (7.17, 7.88, 0.0),
        "mapa": "depot.yaml",
        # o launch do Nav2 só põe o TB4 no mundo quando é ele quem abre o Gazebo: nos níveis 2 e 3 vai o nosso (ADR 0049)
        "nosso_gazebo": "nivel2/tb4_gz_launch.py",
        # lite: o mundo pequeno do TB3, que já vem instalado; o depot baixa o modelo da internet a cada máquina nova
        "lite_gz": ("gz/tb3_sandbox_lite.sdf.xacro", "gz/tb4_lite.urdf.xacro"),
        "lite_mapa": "mapas/tb3_sandbox_010.yaml",
        "lite_pose0": (-2.0, -0.5, 0.0),
        "lite_recursos": ("nav2_minimal_tb3_sim", "models"),
        "lite_args": {"use_keepout_zones": "False", "use_speed_zones": "False"},      # as máscaras são do depot
        "aviso_gazebo": "com física (níveis 2 e 3) o TB4 ainda não foi visto chegando a uma meta nos nossos testes (ADR 0009). "
                        "Para trabalhar, use o tb3 ou o nível 1.",
    },
}
# Cenário fixo do bench (plano 7.6): TB3 no tb3_sandbox, metas com folga ≥ 0,5 m dos obstáculos do mapa.
METAS_BENCH = [(0.5, 1.8), (1.8, 0.5), (0.6, -1.7), (-2.0, -0.5)]


class ErroPlano(Exception):
    """Não dá para montar a simulação pedida (mensagem já em pt-BR para o usuário)."""

    def __init__(self, msg, codigo=1):
        super().__init__(msg)
        self.codigo = codigo


# ------------------------------------------------------------------ sinais: ninguém sai deixando a simulação ligada

class Interrompido(KeyboardInterrupt):
    """Pediram para parar: Ctrl+C (SIGINT), kill ou timeout (SIGTERM), terminal fechado (SIGHUP).
    É um KeyboardInterrupt para os três seguirem o caminho do Ctrl+C: sair pelo finally, com Sessao.parar()."""

    def __init__(self, sinal=signal.SIGINT):
        super().__init__(sinal)
        self.sinal = sinal


_sinais = {"segurando": 0, "pendente": None, "ultimo": None}
SINAL_REPETIDO_S = 3.0          # sinal que chega logo depois de outro só conta como pressa: não atropela a saída


def codigo_do_sinal(e):
    """Código de saída (128 + n) de quem foi encerrado por SIGTERM ou SIGHUP; None se foi Ctrl+C."""
    n = getattr(e, "sinal", signal.SIGINT)
    return None if n == signal.SIGINT else 128 + int(n)


def _calar():
    """O terminal foi fechado: escrever nele daria erro no meio do desligamento. Arquivo e pipe continuam valendo."""
    try:
        nada = os.open(os.devnull, os.O_WRONLY)
        for fd in (1, 2):
            if stat.S_ISCHR(os.fstat(fd).st_mode):
                os.dup2(nada, fd)
        os.close(nada)
    except OSError:
        pass


def _ao_sinal(num, _quadro):
    if num == getattr(signal, "SIGHUP", None):
        _calar()
    agora, antes = time.monotonic(), _sinais["ultimo"]
    _sinais["ultimo"] = agora
    if _sinais["segurando"]:
        _sinais["pendente"] = num
    elif antes is None or agora - antes > SINAL_REPETIDO_S:
        raise Interrompido(num)


@contextlib.contextmanager
def tratar_sinais():
    """Enquanto durar, SIGINT, SIGTERM e SIGHUP viram Interrompido. Sinal que já veio ignorado (nohup) segue ignorado."""
    velhos = {}
    _sinais.update(segurando=0, pendente=None, ultimo=None)
    if threading.current_thread() is threading.main_thread():
        for nome in ("SIGINT", "SIGTERM", "SIGHUP"):
            num = getattr(signal, nome, None)
            if num is not None and signal.getsignal(num) != signal.SIG_IGN:
                velhos[num] = signal.signal(num, _ao_sinal)
    try:
        yield
    finally:
        # se já pediram para parar, tudo foi desligado e o gros está saindo: outro Ctrl+C não tem o que interromper
        atendido = _sinais["ultimo"] is not None
        for num, velho in velhos.items():
            signal.signal(num, signal.SIG_IGN if atendido else velho if velho is not None else signal.SIG_DFL)


@contextlib.contextmanager
def segurar_sinais(reerguer=True):
    """Trecho que não pode ser cortado no meio (abrir processo, desligar). O sinal que chegar é entregue no fim,
    ou, com reerguer=False, só fica anotado."""
    _sinais["segurando"] += 1
    try:
        yield
    finally:
        _sinais["segurando"] -= 1
    if reerguer and not _sinais["segurando"] and _sinais["pendente"] is not None:
        num, _sinais["pendente"] = _sinais["pendente"], None
        raise Interrompido(num)


def _com_pressa(desde):
    """Chegou outro sinal depois de o desligamento começar? (o timeout e o terminal mandam o mesmo sinal duas
    vezes seguidas: meio segundo de folga)"""
    return _sinais["ultimo"] is not None and _sinais["ultimo"] > desde + 0.5


def abrir_filho(args, **kw):
    """Popen em sessão própria que não sobrevive ao gros: se ele morrer sem desligar nada (kill -9, falta de
    memória), o kernel manda SIGTERM ao filho (setpriv --pdeathsig, do util-linux)."""
    antes = ["setpriv", "--pdeathsig", "TERM", "--"] if shutil.which("setpriv") else []
    p = subprocess.Popen(antes + args, stdin=subprocess.DEVNULL, start_new_session=True, **kw)
    p.nome = " ".join(args[:3])
    return p


# ------------------------------------------------------------------ onde estão as coisas

def pasta_perfis():
    for d in (os.environ.get("GROS_PERFIS", ""), "/usr/share/gros/ros/perfis",
              os.path.normpath(os.path.join(AQUI, "..", "..", "..", "ros", "perfis"))):
        if d and os.path.isdir(d):
            return d
    return "/usr/share/gros/ros/perfis"


def ajudante():
    return os.path.join(AQUI, "_nav_metas.py")


def flags_cpu():
    try:
        with open("/proc/cpuinfo") as f:
            linha = next((l for l in f if l.startswith("flags")), "")
        return set(linha.split(":", 1)[1].split()) if ":" in linha else set()
    except OSError:
        return set()


def mppi_roda(flags):
    """O MPPI do Nav2 Lyrical (binário do packages.ros.org) usa AVX e FMA: sem eles, SIGILL (ADR 0009)."""
    return {"avx", "fma"} <= set(flags)


def render_auto():
    """ogre2 se houver nó de render da GPU que ESTE usuário consiga abrir; senão, render por software.
    (Sem o grupo 'render'/'video', o Mesa cai para software do mesmo jeito, mas avisa no log.)"""
    acessivel = [d for d in glob.glob("/dev/dri/renderD*") if os.access(d, os.R_OK | os.W_OK)]
    return "ogre2" if acessivel else "software"


# ------------------------------------------------------------------ escolhas do usuário gravadas por outras partes

def config_usuario():
    return os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")


def ler_gpu_env(caminho=None):
    """Escolha do `gros hw gpu` (~/.config/gros/gpu.env, ADR 0014): {} se não houver.
    Mesmo formato do hw.ler_escolha (CHAVE=valor, aspas tiradas); só GROS_GZ_MOTOR e GROS_GZ_SOFTWARE importam aqui."""
    v = {}
    try:
        with open(caminho or os.path.join(config_usuario(), "gros", "gpu.env"), encoding="utf-8") as f:
            for linha in f:
                if "=" in linha and not linha.startswith("#"):
                    k, _, val = linha.partition("=")
                    v[k.strip()] = val.strip().strip('"')
    except (OSError, UnicodeDecodeError):
        return {}
    return v


# perfil da máquina das Boas-vindas ([maquina] perfil, ADR 0015) → perfil do gros sim (o bench é cenário fixo: lite)
PERFIL_DA_MAQUINA = {"normal": "padrao", "fraca": "lite"}


def perfil_da_maquina(caminho=None):
    """'lite' ou 'padrao' pela escolha das Boas-vindas (~/.config/gros/preferencias.conf [maquina] perfil:
    normal → padrao; fraca, a "Modesta" da tela → lite). None se não houver escolha válida."""
    import configparser
    cp = configparser.ConfigParser(interpolation=None)
    try:
        cp.read(caminho or os.path.join(config_usuario(), "gros", "preferencias.conf"), encoding="utf-8")
        valor = cp.get("maquina", "perfil", fallback="")
    except (configparser.Error, UnicodeDecodeError):
        return None
    return PERFIL_DA_MAQUINA.get(valor.strip().lower())


def hw():
    """O módulo do `gros hw` (é dele a leitura da linha do kernel e o formato do gpu.env)."""
    nome = "gros_cli_hw_do_simlib"
    if nome not in sys.modules:
        spec = importlib.util.spec_from_file_location(nome, os.path.join(AQUI, "hw.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.modules[nome] = mod
    return sys.modules[nome]


def escolher_render(render, gpu, nivel, mundo_lite, avisos):
    """(motor, software, origem) do Gazebo. Um --render explícito vence. Com 'auto', vale a escolha do
    `gros hw gpu` (gpu.env: GROS_GZ_MOTOR e GROS_GZ_SOFTWARE, ADR 0014); sem ela, ou se ela foi feita num boot com
    outro modo de vídeo (simula PC B, modo gráfico seguro), render_auto()."""
    if render != "auto":
        return ("ogre2", True, "--render") if render == "software" else (render, False, "--render")
    motor = (gpu or {}).get("GROS_GZ_MOTOR")
    if motor not in ("ogre2", "ogre"):
        return "ogre2", render_auto() == "software", "auto"
    outro = hw().escolha_de_outro_boot(gpu)
    if outro:
        avisos.append(f"a escolha do `gros hw gpu` foi feita noutro modo de vídeo ({outro}; este boot: "
                      f"{hw().video_do_boot()}): indo no automático. Para escolher de novo: gros hw gpu")
        return "ogre2", render_auto() == "software", "auto"
    software = gpu.get("GROS_GZ_SOFTWARE") == "1"
    if motor == "ogre" and (nivel == 2 or not mundo_lite):
        # o ogre (OGRE 1) pede X (ADR 0009, achado 2) e só o mundo lite deixa trocar o motor
        porque = "o nível 2 (sem janela) só roda com ogre2" if nivel == 2 else "este mundo fixa ogre2"
        avisos.append(f"o `gros hw gpu` escolheu ogre (a placa não tem OpenGL 3.3), mas {porque}: "
                      "indo de ogre2 por software (llvmpipe). Para outro motor: --render.")
        return "ogre2", True, "gpu.env"
    if not software and render_auto() == "software":
        avisos.append("o `gros hw gpu` escolheu a GPU, mas nenhum /dev/dri/renderD* abre para este usuário "
                      "(grupo render?): indo por software (llvmpipe).")
        return motor, True, "gpu.env"
    return motor, software, "gpu.env"


def rotulo_render(motor, software):
    if software:
        return "software" if motor == "ogre2" else "ogre por software"
    return motor


def plataforma_qt(env, plat_conf):
    """QT_QPA_PLATFORM das janelas do sim (RViz e Gazebo) numa sessão Wayland: o mesmo contorno dos wrappers
    /usr/lib/gros/ros/bin → abrir-gui (plano 3.3, ADR 0010). O `ros2 launch` abre o rviz2 por
    lib/rviz2/rviz2, sem passar por wrapper: por isso vai como variável de ambiente.
    Precedência (a do abrir-gui): GROS_QT_QPA_PLATFORM (definida, mesmo vazia = não mexe) > ros.conf [qt]
    plataforma (`plat_conf`, de gros.ros_qt(): o do usuário vence o /etc) > xcb.
    Devolve (valor ou None, aviso ou None)."""
    plat = env["GROS_QT_QPA_PLATFORM"].strip() if "GROS_QT_QPA_PLATFORM" in env else plat_conf
    if not plat or not env.get("WAYLAND_DISPLAY"):
        return None, None
    if plat == "xcb" and not env.get("DISPLAY"):
        return None, "sessão Wayland sem XWayland (DISPLAY vazio): RViz e Gazebo vão abrir nativos"
    return plat, None


def tem_pacote_ros(share):
    return lambda pkg: os.path.isdir(os.path.join(share, pkg))


# ------------------------------------------------------------------ plano (função pura: testável sem ROS)

def planejar(robo, nivel, perfil, gui=False, *, share, perfis, flags, tem_pkg, params=None, render="auto", intra=None,
             gpu=None):
    """Devolve um dict com tudo que vai rodar. Não executa nada.
    gpu: o gpu.env do `gros hw gpu` já lido (ler_gpu_env); vale só com render='auto'."""
    if robo not in ROBOS:
        raise ErroPlano(f"robô desconhecido: {robo} (conheço: {', '.join(ROBOS)})", 2)
    if nivel not in NIVEIS:
        raise ErroPlano(f"nível inválido: {nivel} (0 a 3)", 2)
    if perfil not in PERFIS:
        raise ErroPlano(f"perfil desconhecido: {perfil} (lite ou padrao)", 2)
    r = ROBOS[robo]
    avisos = [r["aviso_gazebo"]] if nivel >= 2 and r.get("aviso_gazebo") else []
    pedido = nivel
    for pkg in ("nav2_bringup", r["sim_pkg"]) + (("nav2_loopback_sim",) if nivel <= 1 else ("ros_gz_sim",)):
        # (nível 1 sem MVSim cai para o 0, que usa o loopback: por isso ele está na lista)
        if not tem_pkg(pkg):
            raise ErroPlano(f"falta o pacote ROS {pkg} (gros install ros)", SEM_ROS)
    nivel1 = os.path.join(perfis, "nivel1", f"{robo}_mvsim_launch.py")
    if nivel == 1:
        # Lyrical não tem Stage nem Flatland; o simulador 2D do GROS é o MVSim (ros-lyrical-mvsim). ADR 0009.
        if not os.path.exists(nivel1):
            avisos.append(f"nível 1 (simulador 2D, MVSim) ainda não tem mundo para o {robo}. Caindo para o nível 0.")
            nivel = 0
        elif not tem_pkg("mvsim"):
            avisos.append("nível 1 precisa do MVSim (sudo apt install ros-lyrical-mvsim). Caindo para o nível 0.")
            nivel = 0
    bringup = os.path.join(share, "nav2_bringup")
    lite = perfil == "lite"
    controlador = "RPP" if lite else "MPPI"
    if params:
        params_file, controlador = os.path.abspath(params), "do arquivo --params"
    elif lite:
        params_file = os.path.join(perfis, "lite", "nav2_params.yaml")
    elif mppi_roda(flags):
        params_file = os.path.join(bringup, "params", "nav2_params.yaml")
    else:
        params_file = os.path.join(perfis, "padrao", "nav2_params_sem_fma.yaml")
        controlador = "DWB (substituto do MPPI)"
        avisos.append("esta CPU não tem AVX/FMA: o MPPI do Nav2 Lyrical cairia com 'instrução ilegal'. "
                      "Perfil padrão rodando com DWB no lugar do MPPI (ADR 0009).")
    if not os.path.exists(params_file):
        raise ErroPlano(f"não achei {params_file} — instale os perfis: gros install ros-lite", SEM_ROS)
    if lite and not params and not tem_pkg("nav2_regulated_pure_pursuit_controller"):
        raise ErroPlano("o perfil lite usa o Regulated Pure Pursuit: falta nav2_regulated_pure_pursuit_controller", SEM_ROS)
    rviz = (os.path.join(perfis, "lite", "rviz", "nav2_leve.rviz") if lite
            else os.path.join(bringup, "rviz", "nav2_default_view.rviz"))

    args = {
        "params_file": params_file,
        "use_rviz": "True" if gui else "False",
        "use_composition": "True",                              # 7.3/7.5: Nav2 num processo só
        "use_intra_process_comms": "True" if (lite if intra is None else intra) else "False",  # 7.3: intra-processo
        "autostart": "True",
    }
    if gui:
        args["rviz_config_file"] = rviz
    if lite and r.get("lite_mapa"):                           # 7.5: costmap a 0,10 m (ADR 0009, achado 5); é do mundo, não do --params
        mapa = os.path.join(perfis, "lite", r["lite_mapa"])
        if not os.path.exists(mapa):
            raise ErroPlano(f"não achei {mapa} — instale os perfis: gros install ros-lite", SEM_ROS)
        args["map"] = mapa
    # o mundo do nível 1 é sempre o tb3_sandbox: a pose do depot cairia fora dele
    pose0 = r.get("lite_pose0", r["pose0"]) if lite or nivel == 1 else r["pose0"]
    plano = {
        "robo": robo, "nivel": nivel, "nivel_pedido": pedido, "perfil": perfil, "gui": bool(gui),
        "controlador": controlador, "params": params_file, "avisos": avisos, "gz": None,
        "pose0": pose0, "env": {}, "localizador": "amcl" if nivel >= 1 else "loopback",
        "rede": False,                                        # True (gros sim --rede): aparece na rede local
    }
    if nivel >= 2:
        sim_dir = os.path.join(share, r["sim_pkg"])
        if lite and r["lite_gz"]:                        # --params troca só o Nav2; mundo e robô seguem o perfil
            mundo, robo_sdf = (os.path.join(perfis, "lite", p) for p in r["lite_gz"])
            for p in (mundo, robo_sdf):
                if not os.path.exists(p):
                    raise ErroPlano(f"não achei {p} — instale os perfis: gros install ros-lite", SEM_ROS)
        else:
            mundo = os.path.join(sim_dir, r["mundo"])
            robo_sdf = os.path.join(sim_dir, r["robo"]) if r["robo"] else None
            if robo == "tb4":
                avisos.append("o mundo padrão do TB4 (depot) baixa o modelo do Gazebo Fuel na primeira vez: precisa de "
                              "internet. Sem rede: --perfil lite.")
        if render not in RENDER:
            raise ErroPlano(f"motor de render desconhecido: {render}", 2)
        mundo_lite = bool(lite and r["lite_gz"])
        motor, software, origem = escolher_render(render, gpu, nivel, mundo_lite, avisos)
        xacro_args = ["headless:=" + ("false" if nivel == 3 else "true")]
        if mundo_lite:
            xacro_args.append("render_engine:=" + ("ogre" if motor == "ogre" else "ogre2"))
        elif motor == "ogre":
            avisos.append("o mundo padrão fixa ogre2; '--render ogre' só vale no perfil lite.")
        servidor = ["gz", "sim", "-r", "-v", "2"]
        if nivel == 2:
            servidor += ["-s", "--headless-rendering"]          # 7.5: só servidor, render sem janela (EGL)
        args.update({"use_simulator": "False", "headless": "True", "world": mundo})
        if robo_sdf:
            args["robot_sdf"] = robo_sdf
        recursos = [os.path.join(sim_dir, d) for d in r["recursos"]] + [share]
        if mundo_lite and r.get("lite_recursos"):
            if not tem_pkg(r["lite_recursos"][0]):
                raise ErroPlano(f"falta o pacote ROS {r['lite_recursos'][0]} (gros install ros)", SEM_ROS)
            recursos.insert(0, os.path.join(share, *r["lite_recursos"]))
        if mundo_lite:
            args.update(r.get("lite_args", {}))
        plano["gz"] = {"mundo_xacro": mundo, "xacro_args": xacro_args, "servidor": servidor,
                       "render": rotulo_render(motor, software), "render_origem": origem}
        plano["env"]["GZ_SIM_RESOURCE_PATH"] = ":".join(recursos)
        if software:
            plano["env"].update({"LIBGL_ALWAYS_SOFTWARE": "1", "GALLIUM_DRIVER": "llvmpipe"})
    if nivel == 1:
        plano["lancar"] = ["ros2", "launch", nivel1] + [f"{k}:={v}" for k, v in args.items()]
    elif nivel >= 2 and r.get("nosso_gazebo"):
        nosso = os.path.join(perfis, r["nosso_gazebo"])
        if not os.path.exists(nosso):
            raise ErroPlano(f"não achei {nosso} — instale os perfis: gros install ros-lite", SEM_ROS)
        if mundo_lite:                                    # no tb3_sandbox o quadro do mapa e o do mundo coincidem
            args.update({"x_pose": str(pose0[0]), "y_pose": str(pose0[1])})
        plano["lancar"] = ["ros2", "launch", nosso] + [f"{k}:={v}" for k, v in args.items()]
    else:
        arquivo = r["gazebo"] if nivel >= 2 else r["loopback"]
        plano["lancar"] = ["ros2", "launch", "nav2_bringup", arquivo] + [f"{k}:={v}" for k, v in args.items()]
    plano["launch_args"] = args
    return plano


def ler_metas(texto):
    """'x,y[,yaw];x,y' → [(x, y, yaw)]"""
    metas = []
    for parte in filter(None, (p.strip() for p in texto.split(";"))):
        nums = [float(v) for v in parte.split(",")]
        if len(nums) not in (2, 3):
            raise ValueError(parte)
        metas.append((nums[0], nums[1], nums[2] if len(nums) == 3 else 0.0))
    return metas


def frequencia_controlador(params_file):
    """Lê controller_frequency do bloco controller_server sem PyYAML (stdlib)."""
    try:
        with open(params_file, encoding="utf-8") as f:
            texto = f.read()
    except OSError:
        return None
    m = re.search(r"^controller_server:\s*\n(?:[ \t].*\n)*?[ \t]+controller_frequency:\s*([0-9.]+)", texto, flags=re.M)
    return float(m.group(1)) if m else None


# ------------------------------------------------------------------ execução

PRAZO_AMBIENTE = 180             # s; numa máquina livre leva 1 a 2
PRAZO_XACRO = 300


def isolar_da_rede(env, rede=False):
    """A simulação publica /cmd_vel, /tf e /clock com os mesmos nomes de um robô de verdade: sem --rede ela não sai
    desta máquina, mesmo com `gros ros net lan`. Tira também os vizinhos fixos e o servidor de descoberta, que
    valem por cima do alcance. Com --rede, o alcance é a rede local."""
    if rede:
        env["ROS_AUTOMATIC_DISCOVERY_RANGE"] = "SUBNET"
        env.pop("ROS_LOCALHOST_ONLY", None)
        return env
    env["ROS_AUTOMATIC_DISCOVERY_RANGE"] = "LOCALHOST"
    for k in ("ROS_STATIC_PEERS", "ROS_DISCOVERY_SERVER"):
        env.pop(k, None)
    return env


RMW_ZENOH = "rmw_zenoh_cpp"
PORTA_ZENOH = 7447               # a de fábrica: com ela, o `ros2 topic` de outro terminal acha a simulação sem configurar nada


def porta_atende(porta):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", porta)) == 0


def porta_livre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def roteador_zenoh(env, rede=False):
    """O Zenoh não olha o ROS_AUTOMATIC_DISCOVERY_RANGE: os nós se acham por um roteador, e o de fábrica escuta a rede toda.
    Sem --rede, prende a simulação a um roteador nosso, que só atende esta máquina, e tira a configuração do usuário (pode
    apontar para um robô). Devolve {"cmd", "porta"} do roteador a ligar, ou None (--rede com o do usuário já ligado)."""
    prefixos = [p for p in env.get("AMENT_PREFIX_PATH", "").split(":") if p]
    achados = [a for a in (os.path.join(p, "lib", RMW_ZENOH, "rmw_zenohd") for p in prefixos) if os.path.exists(a)]
    # direto, e não por `ros2 run`: se o gros levar SIGKILL, o sinal do setpriv chega ao próprio roteador
    programa = achados[:1] or ["ros2", "run", RMW_ZENOH, "rmw_zenohd"]
    ocupada = porta_atende(PORTA_ZENOH)
    if rede:
        return None if ocupada else {"cmd": programa, "porta": PORTA_ZENOH}
    for k in ("ZENOH_SESSION_CONFIG_URI", "ZENOH_ROUTER_CONFIG_URI"):
        env.pop(k, None)
    porta = porta_livre() if ocupada else PORTA_ZENOH
    env["ZENOH_CONFIG_OVERRIDE"] = f'connect/endpoints=["tcp/127.0.0.1:{porta}"]'
    return {"cmd": ["env", f'ZENOH_CONFIG_OVERRIDE=listen/endpoints=["tcp/127.0.0.1:{porta}"]', *programa], "porta": porta}


def esperar_porta(porta, prazo=20):
    fim = time.monotonic() + prazo
    while time.monotonic() < fim:
        if porta_atende(porta):
            return
        time.sleep(0.3)
    raise ErroPlano(f"o roteador do Zenoh não abriu a porta {porta} em {prazo} s")


def ambiente_ros(distro, base=None):
    setup = f"/opt/ros/{distro}/setup.bash"
    if not os.path.exists(setup):
        raise ErroPlano(f"ROS 2 {distro} não está instalado (gros install ros)", SEM_ROS)
    try:
        r = subprocess.run(["bash", "-c", f"source {setup} >/dev/null 2>&1 && env -0"],
                           capture_output=True, env=base or os.environ.copy(), timeout=PRAZO_AMBIENTE)
    except subprocess.TimeoutExpired:
        raise ErroPlano(f"carregar {setup} passou de {PRAZO_AMBIENTE} s: a máquina está ocupada demais. "
                        "Feche o que estiver pesado e tente de novo.") from None
    if r.returncode != 0:
        raise ErroPlano(f"não consegui carregar {setup}", SEM_ROS)
    env = dict(i.split("=", 1) for i in r.stdout.decode(errors="replace").split("\0") if "=" in i)
    return env


def pasta_execucao(tipo):
    base = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "gros", tipo)
    os.makedirs(base, exist_ok=True)
    velhas = sorted(d for d in os.listdir(base) if d[:1].isdigit())
    for d in velhas[:-9]:                            # guarda as 10 últimas
        shutil.rmtree(os.path.join(base, d), ignore_errors=True)
    pasta = os.path.join(base, time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(pasta, exist_ok=True)
    return pasta


def tem_rmw(env, nome):
    """A biblioteca do RMW está em alguma pasta que o setup.bash (ou o workspace do usuário) pôs no ambiente?
    Sem LD_LIBRARY_PATH não há ROS carregado, e não dá para dizer que falta."""
    pastas = [d for d in env.get("LD_LIBRARY_PATH", "").split(":") if d]
    return not pastas or any(os.path.exists(os.path.join(d, f"lib{nome}.so")) for d in pastas)


def preparar_env(gros, plano, pasta):
    """Ambiente do ROS + variáveis do gros ros + isolamento (domínio e partição do Gazebo) + Qt via XWayland
    quando houver janela (plataforma_qt)."""
    distro = gros.conf()["distro"].get("ros", "lyrical") if gros.conf().has_section("distro") else "lyrical"
    env = ambiente_ros(distro)
    # quem vence: o que o usuário exportou, depois a escolha do `gros ros`, depois o setup.bash (que já traz as dele)
    for k, v in gros.ler_ros_env().items():
        env[k] = os.environ.get(k, v)
    rmw = env.get("RMW_IMPLEMENTATION")
    if rmw and not tem_rmw(env, rmw):                # como o `gros ros on`: com ele nenhum nó subiria
        print(f"gros: AVISO: {rmw} não está instalado; vai com o RMW padrão do ROS", file=sys.stderr)
        del env["RMW_IMPLEMENTATION"]
    isolar_da_rede(env, plano.get("rede", False))
    if env.get("RMW_IMPLEMENTATION") == RMW_ZENOH:
        plano["roteador"] = roteador_zenoh(env, plano.get("rede", False))
        if plano["roteador"] and plano["roteador"]["porta"] != PORTA_ZENOH:
            print("gros: já há um roteador do Zenoh ligado nesta máquina, que pode atender a rede: a simulação usa outro, só dela. "
                  f"Para vê-la de outro terminal: export ZENOH_CONFIG_OVERRIDE='{env['ZENOH_CONFIG_OVERRIDE']}'")
    env.update(plano["env"])
    env.update({
        "ROS_LOG_DIR": os.path.join(pasta, "ros-log"),
        "RCUTILS_COLORIZED_OUTPUT": "0",
        "RCUTILS_LOGGING_BUFFERED_STREAM": "1",
        "PYTHONUNBUFFERED": "1",
        "GZ_PARTITION": env.get("GZ_PARTITION") or f"gros-{os.getpid()}",
    })
    if plano["gui"] or plano["nivel"] == 3:              # só com janela: o bench e o nível 2 sem --gui não mudam
        plat, aviso = plataforma_qt(env, gros.ros_qt()[0])   # alcance não importa: o sim é lançador do GROS, como os wrappers
        if plat:
            env["QT_QPA_PLATFORM"] = plat
        if aviso:
            print(f"gros: AVISO: {aviso}", file=sys.stderr)
    return env


def por_no_tema(plano, pasta):
    """Fundo e grade do RViz e a janela do Gazebo nas cores do tema em uso, em cópias na pasta da execução (ADR 0028)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("gros_cli__tema_apps", os.path.join(AQUI, "_tema_apps.py"))
    tema = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tema)
    chave = "rviz_config_file:="
    plano["lancar"] = [chave + tema.rviz(a[len(chave):], os.path.join(pasta, "tema.rviz")) if a.startswith(chave) else a
                       for a in plano["lancar"]]
    if plano["nivel"] == 3:
        config = tema.gz(os.path.join(pasta, "gui.config"))
        if config:
            plano["gz"]["servidor"] += ["--gui-config", config]


class Sessao:
    """Liga e desliga a simulação. Cada processo-raiz vai numa sessão própria (setsid): o Ctrl+C do
    terminal chega só no gros, que derruba tudo em ordem (SIGINT → SIGTERM → SIGKILL)."""

    def __init__(self, plano, env, pasta, eco=False):
        self.plano, self.env, self.pasta, self.eco = plano, env, pasta, eco
        self.procs = []
        self.t0 = None
        self.log_launch = os.path.join(pasta, "launch.log")
        self.log_gz = os.path.join(pasta, "gz.log")
        self.ate_parar = None                            # tamanho do launch.log quando o desligamento começou
        self.ate_parar_gz = None
        self.ecos, self.fim_do_eco = [], threading.Event()

    def _abrir(self, args, log):
        """A saída vai sempre para o log (é nele que se acha o nó que caiu); com eco, uma thread a repete no terminal."""
        with segurar_sinais():                           # sinal entre abrir e anotar deixaria o processo órfão
            with open(log, "ab") as saida:
                p = abrir_filho(args, env=self.env, stdout=saida, stderr=subprocess.STDOUT, cwd=self.pasta)
            self.procs.append(p)
        if self.eco:
            t = threading.Thread(target=self._ecoar, args=(log,), daemon=True)
            t.start()
            self.ecos.append(t)
        return p

    def _ecoar(self, log):
        try:
            with open(log, "rb") as f:
                while True:
                    acabou = self.fim_do_eco.is_set()    # lido antes: o que foi escrito até aqui ainda sai
                    pedaco = f.read()
                    if pedaco:
                        sys.stdout.write(pedaco.decode("utf-8", errors="replace"))
                        sys.stdout.flush()
                    elif acabou:
                        return
                    else:
                        self.fim_do_eco.wait(0.2)
        except (OSError, ValueError):                    # terminal fechado
            pass

    def iniciar(self):
        roteador = self.plano.get("roteador")
        if roteador:                                     # na sessão: é desligado junto, e o custo dele entra no bench
            self._abrir(roteador["cmd"], os.path.join(self.pasta, "roteador.log"))
            esperar_porta(roteador["porta"])
        self.t0 = time.time()
        por_no_tema(self.plano, self.pasta)
        gz = self.plano["gz"]
        if gz:
            sdf = os.path.join(self.pasta, "mundo.sdf")
            try:
                r = subprocess.run(["xacro", "-o", sdf, *gz["xacro_args"], gz["mundo_xacro"]], env=self.env,
                                   capture_output=True, text=True, timeout=PRAZO_XACRO)
            except subprocess.TimeoutExpired:
                raise ErroPlano(f"o xacro passou de {PRAZO_XACRO} s no mundo {gz['mundo_xacro']}: a máquina está "
                                "ocupada demais. Feche o que estiver pesado e tente de novo.") from None
            except OSError as e:
                raise ErroPlano(f"não consegui rodar o xacro ({e}): gros install ros", SEM_ROS) from None
            if r.returncode != 0:
                raise ErroPlano(f"xacro falhou no mundo {gz['mundo_xacro']}:\n{r.stderr.strip()}")
            self._abrir(gz["servidor"] + [sdf], self.log_gz)
        self._abrir(self.plano["lancar"], self.log_launch)
        return self.t0

    def sessoes(self):
        return {p.pid for p in self.procs}

    def pids(self):
        """Todos os processos vivos das nossas sessões (inclui netos que o launch abriu). Zumbi não conta: já
        morreu, só falta alguém recolher."""
        sids, achados = self.sessoes(), []
        for d in os.listdir("/proc"):
            if d.isdigit():
                try:
                    with open(f"/proc/{d}/stat") as f:
                        campos = f.read().rsplit(")", 1)[1].split()
                    if int(campos[3]) in sids and campos[0] not in "ZX":
                        achados.append(int(d))
                except (OSError, IndexError, ValueError):
                    pass
        return achados

    def morreu(self):
        """Primeiro processo-raiz que saiu, ou None."""
        return next((p for p in self.procs if p.poll() is not None), None)

    def parar(self, prazo=20):
        """Derruba tudo. Sinal que chegar aqui dentro não interrompe: quer dizer pressa e pula para o SIGKILL."""
        with segurar_sinais(reerguer=False):
            self._parar(prazo)

    def _parar(self, prazo):
        # o que morrer daqui em diante é o desligamento pedido, não falha da simulação
        if self.ate_parar is None:
            tam = lambda c: os.path.getsize(c) if os.path.exists(c) else 0  # noqa: E731
            self.ate_parar, self.ate_parar_gz = tam(self.log_launch), tam(self.log_gz)
        comeco = time.monotonic()
        for sinal, espera in ((signal.SIGINT, prazo), (signal.SIGTERM, 8), (signal.SIGKILL, 3)):
            matar = sinal == signal.SIGKILL
            if not self.pids():
                break
            if not matar and _com_pressa(comeco):
                continue
            for sid in self.sessoes():
                try:
                    os.killpg(sid, sinal)
                except (ProcessLookupError, PermissionError):
                    pass
            if matar:                                    # o que trocou de grupo também vai
                for pid in self.pids():
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except (ProcessLookupError, PermissionError):
                        pass
            fim = time.monotonic() + espera
            while time.monotonic() < fim and self.pids() and (matar or not _com_pressa(comeco)):
                time.sleep(0.2)
        for p in self.procs:
            try:
                p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
        self.fim_do_eco.set()
        for t in self.ecos:
            t.join(timeout=2)


def problemas_no_log(caminho, ate=None):
    """Linhas de processo que morreu (antes do byte `ate`, o começo do desligamento), com a explicação do
    SIGILL quando for o caso."""
    try:
        with open(caminho, "rb") as f:
            texto = f.read(ate if ate is not None else -1).decode("utf-8", errors="replace")
    except OSError:
        return []
    linhas = [l.strip() for l in texto.splitlines() if "process has died" in l]
    saida = []
    for l in linhas[:5]:
        curto = re.sub(r", cmd '.*", "", l)
        if "exit code -4" in l:
            curto += " → instrução ilegal (SIGILL): binário pede uma extensão de CPU que esta máquina não tem"
        saida.append(curto)
    return saida


def problemas_gz(caminho, ate=None):
    """Queda do servidor do Gazebo antes do desligamento (o gz não escreve 'process has died': ele é a raiz)."""
    try:
        with open(caminho, "rb") as f:
            texto = f.read(ate if ate is not None else -1).decode("utf-8", errors="replace")
    except OSError:
        return []
    linhas = [l.strip() for l in texto.splitlines() if re.search(r"Segmentation fault|core dumped|Aborted|terminate called", l)]
    return [f"Gazebo caiu: {l} (detalhes em {caminho})" for l in linhas[:2]]


def contar(caminho, padrao, desde=None, ate=None):
    """Linhas com `padrao`. desde: só as com carimbo do ROS ([1795…]) a partir desse epoch; ate: byte final."""
    try:
        with open(caminho, "rb") as f:
            texto = f.read(ate if ate is not None else -1).decode("utf-8", errors="replace")
    except OSError:
        return 0
    n = 0
    for l in texto.splitlines():
        if padrao not in l:
            continue
        if desde is not None:
            m = re.search(r"\[(\d{9,11}\.\d+)\]", l)
            if m and float(m.group(1)) < desde:
                continue
        n += 1
    return n


def encerrar_ajudante(p):
    """SIGINT (o ajudante grava o JSON e sai) e, se ele não sair, SIGKILL. Sem efeito se já terminou."""
    if p.poll() is not None:
        return
    with segurar_sinais():
        comeco = time.monotonic()
        p.send_signal(signal.SIGINT)
        while p.poll() is None and time.monotonic() < comeco + 15 and not _com_pressa(comeco):
            time.sleep(0.1)
        if p.poll() is None:
            p.kill()
            p.wait()


def rodar_metas(env, pasta, pose0, metas, *, tempo_total, repetir=False, t0=None, prazo_nav2=240, prazo_meta=180,
                localizador="amcl", eco=True, contar_apos_nav2=False, sessao=None):
    """Roda o ajudante (_nav_metas.py, com o Python do ROS). Devolve (código, dict do resultado).
    contar_apos_nav2: o tempo_total começa a contar quando o Nav2 fica ativo (bench), não no início.
    sessao: se um processo-raiz da simulação morrer (ex.: o Gazebo caiu), o ajudante é interrompido na hora."""
    saida = os.path.join(pasta, "metas.json")
    args = ["python3", ajudante(),
            "--pose0", *map(str, pose0), "--metas", ";".join(f"{x},{y},{yaw}" for x, y, yaw in metas),
            "--tempo-total", str(tempo_total), "--prazo-nav2", str(prazo_nav2), "--prazo-meta", str(prazo_meta),
            "--localizador", localizador, "--saida", saida, "--marca", os.path.join(pasta, "nav2_ativo")]
    if contar_apos_nav2:
        args.append("--contar-apos-nav2")
    if repetir:
        args.append("--repetir")
    if t0:
        args += ["--t0", repr(t0)]
    p, caiu = None, None
    with open(os.path.join(pasta, "metas.log"), "ab") as erros:
        try:
            with segurar_sinais():
                p = abrir_filho(args, env=env, stdout=None if eco else erros, stderr=erros)
            prazo = time.time() + tempo_total + 60 + (prazo_nav2 + 30 if contar_apos_nav2 else 0)
            while time.time() < prazo:
                try:
                    p.wait(timeout=1)
                    break
                except subprocess.TimeoutExpired:
                    morto = sessao.morreu() if sessao else None
                    if morto is not None:
                        caiu = f"{morto.nome} saiu com código {morto.returncode}"
                        break
        finally:
            if p is not None:
                encerrar_ajudante(p)
    codigo = p.returncode
    try:
        with open(saida, encoding="utf-8") as f:
            res = json.load(f)
    except (OSError, ValueError):
        res = {}
    if caiu:
        res["erro"] = f"a simulação caiu: {caiu}"
        return 1, res
    return codigo, res
