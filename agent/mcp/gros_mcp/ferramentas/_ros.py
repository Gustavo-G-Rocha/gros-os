"""O que as ferramentas de ROS dividem: os ajudantes que rodam com o Python do ROS, o caminho dos YAML do usuário, o ambiente
das tarefas e a pergunta "já há uma simulação rodando?"."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
import time

from .. import config
from ..registro import ErroFerramenta
from . import _comum as c
from . import ros

AJUDANTES = os.path.normpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "ros_ajudantes"))
CAMINHO_YAML = r"^(~/|/).+\.ya?ml$"
PARAMETRO = r"^[A-Za-z_][A-Za-z0-9_.-]{0,199}$"
NOME = r"^[A-Za-z][A-Za-z0-9_-]{0,63}$"
# vazio, e não ausente: a tarefa roda no systemd do usuário, que tem o ambiente dele (o Plasma põe lá o da sessão), e o que só
# faltasse aqui viria de lá. Para o ROS e para o Fast DDS, vazio é o mesmo que não definido
SO_AQUI = {"ROS_AUTOMATIC_DISCOVERY_RANGE": "LOCALHOST", "ROS_STATIC_PEERS": "", "ROS_DISCOVERY_SERVER": "", "ROS_LOCALHOST_ONLY": ""}
ESPERA_MAX_S = 50


def exigir_ros() -> dict:
    env = ros.ambiente_ros()
    if env is None:
        raise ErroFerramenta(f"ROS 2 {ros.distro_ros()} não está instalado nesta máquina (gros install gros-ros).")
    return dict(env)


def so_nesta_maquina(env: dict) -> dict:
    """O ambiente que não alcança a rede. É o de tudo que escreve no grafo ou publica: com `gros ros net lan`, um robô de
    verdade no mesmo domínio obedeceria."""
    return {**env, **SO_AQUI}


def ajudante(ctx, nome: str, pedido: dict, timeout: float = 30, env: dict | None = None) -> dict:
    """Roda ros_ajudantes/<nome>.py com o Python do ROS e devolve a resposta dele. Sem ROS, com o ambiente comum.
    Isolado (-I) como os outros ajudantes: nem o PYTHONPATH da sessão nem o site-packages do usuário entram."""
    env = env or ros.ambiente_ros() or {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    r = ctx.rodar(["python3", "-I", os.path.join(AJUDANTES, nome + ".py"), json.dumps(pedido, ensure_ascii=False)],
                  timeout=timeout, env_base=env)
    if r.estourou:
        raise ErroFerramenta(f"o ROS não respondeu em {timeout:.0f} s: a máquina está sobrecarregada (carga {os.getloadavg()[0]:.0f} em "
                             f"{os.cpu_count()} núcleos; veja sistema_processos) ou o ROS travou")
    try:
        d = json.loads(r.out.strip().splitlines()[-1], parse_constant=str)      # NaN e Infinity não existem no JSON do MCP
    except (IndexError, ValueError):
        d = None
    if not isinstance(d, dict):
        raise ErroFerramenta(f"{nome}: {r.resumo_erro()}")
    if d.get("erro"):
        raise ErroFerramenta(d["erro"])
    return d


def yaml_do_usuario(caminho: str, escrever: bool = False) -> str:
    """O caminho de verdade de um YAML do usuário, ou erro. Só dentro da pasta pessoal e fora de pasta escondida: o portão já
    olhou o caminho, e aqui o atalho é seguido de novo."""
    real, casa = os.path.realpath(os.path.expanduser(caminho)), os.path.realpath(os.path.expanduser("~"))
    if not real.startswith(casa + os.sep):
        raise ErroFerramenta(f"{caminho} fica fora da sua pasta pessoal: copie para o workspace e aponte a cópia")
    partes = real[len(casa) + 1:].split(os.sep)
    if any(p.startswith(".") for p in partes):
        raise ErroFerramenta(f"{caminho} está numa pasta de configuração escondida: não é arquivo de workspace")
    if not os.path.isfile(real):
        raise ErroFerramenta(f"não achei o arquivo {caminho}")
    if os.path.getsize(real) > 2_000_000:
        raise ErroFerramenta(f"{caminho} é grande demais para um arquivo de parâmetros")
    if escrever and {"install", "build"} & set(partes[:-1]):
        raise ErroFerramenta(f"{caminho} é uma cópia que o colcon refaz a cada compilação: mude o arquivo de src/")
    return real


def env_da_tarefa(com_ros: bool = False) -> dict:
    """Variáveis para o ctx.tarefa: a sessão gráfica, as pastas do usuário e as escolhas do ROS. com_ros: também o
    setup.bash já carregado, para quem chama o ros2 direto (o gros carrega sozinho)."""
    env = {k: os.environ[k] for k in ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME", "XDG_STATE_HOME")
           if os.environ.get(k)}
    if com_ros:
        env.update({k: v for k, v in exigir_ros().items()
                    if k.startswith(("AMENT_", "ROS_", "RMW_")) or k in ("PATH", "PYTHONPATH", "PYTHONNOUSERSITE", "LD_LIBRARY_PATH", "CMAKE_PREFIX_PATH")})
    return {**env, **ros.escolhas_ros()}


def processos_do_usuario() -> list[str]:
    """As pastas de /proc dos processos deste usuário."""
    raiz, minhas = config.var("GROS_PROC", "/proc"), []
    for pid in filter(str.isdigit, os.listdir(raiz)):
        try:
            if os.stat(os.path.join(raiz, pid)).st_uid == os.getuid():
                minhas.append(os.path.join(raiz, pid))
        except OSError:
            continue
    return minhas


def simulacao_rodando() -> dict | None:
    """O `gros sim` ou `gros bench` deste usuário que está de pé, venha do terminal ou daqui."""
    for pasta in processos_do_usuario():
        try:
            with open(pasta + "/cmdline", "rb") as f:
                args = f.read().decode("utf-8", "replace").split("\0")
        except OSError:
            continue
        for programa, verbo in zip(args[:3], args[1:4]):
            if os.path.basename(programa) == "gros" and verbo in ("sim", "bench"):
                return {"pid": int(os.path.basename(pasta)), "comando": f"gros {verbo}"}
    return None


def exigir_simulacao_parada(para: str) -> None:
    s = simulacao_rodando()
    if s:
        raise ErroFerramenta(f"já há uma simulação rodando ({s['comando']}, pid {s['pid']}) e {para}. Pare antes, com "
                             f"{'ros_bench' if s['comando'].endswith('bench') else 'ros_sim'} acao=parar, ou no terminal em que ela foi aberta")


def estado_da_tarefa(ctx, nome: str, linhas: int = 15) -> dict:
    """O estado da tarefa. Com a máquina sobrecarregada o systemctl às vezes não responde a tempo, e a tarefa viva aparece como
    "interrompida": pergunta de novo antes de acreditar."""
    for _ in range(3):
        e = ctx.tarefa("estado", nome, linhas=linhas)
        if e["estado"] != "interrompida":
            break
        time.sleep(0.5)
    return e


def esperar(ctx, nome: str, segundos: int, pronto=lambda e: False, linhas: int = 15) -> dict:
    """O estado da tarefa, esperando até `segundos` ela acabar ou `pronto(estado)` valer: poupa o modelo de perguntar sem parar."""
    fim = time.monotonic() + min(segundos, ESPERA_MAX_S)
    while True:
        e = estado_da_tarefa(ctx, nome, linhas)
        if not e["rodando"] or pronto(e) or time.monotonic() >= fim:
            return e
        time.sleep(1)


def texto_do_log(e: dict) -> str:
    return re.sub(r"\x1b\[[0-9;]*[mK]", "", c.ler(e["log"], 5_000_000) or "") if e.get("log") else ""


def modulo_do_gros(nome: str):
    """Um módulo de tools/gros/cli (o bench, para comparar do mesmo jeito que ele)."""
    chave = f"gros_mcp_cli_{nome}"
    if chave not in sys.modules:
        pasta = "/usr/lib/gros/cli" if config.INSTALADO else os.path.join(config.AQUI, "..", "..", "..", "tools", "gros", "cli")
        spec = importlib.util.spec_from_file_location(chave, os.path.join(pasta, nome + ".py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        sys.modules[chave] = m
    return sys.modules[chave]


def gerador_de_perfis() -> str:
    """O ros/perfis/gerar.py, que o gros-ros-lite instala junto dos perfis."""
    pasta = "/usr/share/gros/ros/perfis" if config.INSTALADO else os.path.join(config.AQUI, "..", "..", "..", "ros", "perfis")
    arq = os.path.normpath(os.path.join(pasta, "gerar.py"))
    if not os.path.isfile(arq):
        raise ErroFerramenta("faltam os perfis do GROS nesta máquina (gros install gros-ros-lite)")
    return arq
