"""Complementos do ROS (ADR 0049): contêineres do Humble e do Jazzy, micro-ROS para placas e o que o pacote instala.
Tudo com comandos falsos; o ROS de verdade é o tests/complementos-ros.sh."""
import configparser
import os
import re
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
COMP = RAIZ / "ros" / "complementos"
precisa_linux = pytest.mark.skipif(os.name == "nt", reason="precisa de bash de Linux")


@precisa_linux
def test_o_pacote_instala_os_complementos(tmp_path):
    subprocess.run(["bash", str(RAIZ / "packages/gros-ros-lite/montar.d/70-complementos.sh"), str(tmp_path), str(RAIZ)], check=True)
    for arq, executavel in (("usr/share/gros/ros/perfis/nivel2/tb4_gz_launch.py", False),
                            ("usr/share/gros/ros/distrobox.ini", False), ("usr/lib/gros/ros/antigo", True),
                            ("usr/share/gros/ros/micro-ros/LEIA-ME.md", False),
                            ("usr/share/gros/ros/micro-ros/gros_placa/gros_placa.ino", False),
                            ("usr/share/gros/ros/micro-ros/gros_placa/platformio.ini", False)):
        assert (tmp_path / arq).is_file() and os.access(tmp_path / arq, os.X_OK) == executavel, arq


# ------------------------------------------------------------------ Humble e Jazzy

def test_imagens_fixadas_por_digest():
    cp = configparser.ConfigParser()
    cp.read(COMP / "distrobox.ini", encoding="utf-8")
    assert cp.sections() == ["gros-humble", "gros-jazzy"]
    for secao in cp.sections():
        distro = secao.removeprefix("gros-")
        assert re.fullmatch(rf"docker\.io/osrf/ros:{distro}-desktop@sha256:[0-9a-f]{{64}}", cp[secao]["image"])
        assert not {"root", "additional_flags", "volume"} & set(cp[secao])      # sem root e sem montar nada a mais


@pytest.fixture
def antigo(tmp_path):
    """Roda o script com podman e distrobox falsos; devolve as chamadas do distrobox (argumentos) e o ambiente delas."""
    b = tmp_path / "bin"
    b.mkdir()
    existe, log = tmp_path / "existe", tmp_path / "log"
    falsos = {"podman": f'#!/bin/sh\n[ "$*" = "container exists gros-humble" ] || [ "$*" = "container exists gros-jazzy" ] || exit 9\n[ -e {existe} ]\n',
              "distrobox": f'#!/bin/sh\n{{ printf "ARGS"; for a; do printf "\\037%s" "$a"; done; echo; env; }} >> {log}\n',
              "gros": '#!/bin/sh\n[ "$*" = "ros domain" ] && echo 42\n[ "$*" = "ros net" ] && echo local\nexit 0\n'}
    for nome, texto in falsos.items():
        (b / nome).write_text(texto)
        (b / nome).chmod(0o755)
    texto = (COMP / "antigo").read_text(encoding="utf-8")
    assert texto.count("PATH=/usr/local/sbin:/usr/local/bin:") == 1
    script = tmp_path / "antigo"            # o PATH limpo do script esconderia os falsos
    script.write_text(texto.replace("PATH=/usr/local/sbin:/usr/local/bin:", f"PATH={b}:"), encoding="utf-8")

    def rodar(*args, ja_existe=True, **env):
        existe.touch() if ja_existe else existe.unlink(missing_ok=True)
        log.write_text("")
        r = subprocess.run(["bash", str(script), *args], capture_output=True, text=True,
                           env={"PATH": f"{b}:/usr/bin:/bin", "HOME": str(tmp_path), "USER": "ana", **env})
        chamadas = []
        for linha in log.read_text().splitlines():
            if linha.startswith("ARGS"):
                chamadas.append((linha.split("\x1f")[1:], {}))
            elif "=" in linha:
                k, v = linha.split("=", 1)
                chamadas[-1][1][k] = v
        return r, chamadas
    return rodar


@precisa_linux
def test_nao_herda_o_ros_do_sistema_e_mantem_o_dominio(antigo):
    lyrical = {"ROS_DISTRO": "lyrical", "ROS_VERSION": "2", "AMENT_PREFIX_PATH": "/opt/ros/lyrical", "PYTHONPATH": "/opt/ros/lyrical/lib/python",
               "LD_LIBRARY_PATH": "/opt/ros/lyrical/lib", "RMW_IMPLEMENTATION": "rmw_zenoh_cpp", "CMAKE_PREFIX_PATH": "/home/ana/ws/install",
               "GROS_ROS": "1", "ROS_DOMAIN_ID": "7", "ROS_AUTOMATIC_DISCOVERY_RANGE": "LOCALHOST", "DISPLAY": ":0", "WAYLAND_DISPLAY": "wayland-0"}
    r, chamadas = antigo("humble", "rviz2", "-d", "minha tela.rviz", **lyrical)
    assert r.returncode == 0 and len(chamadas) == 1, r.stderr
    args, env = chamadas[0]
    assert args[:6] == ["enter", "--name", "gros-humble", "--", "bash", "-c"]
    assert args[7:] == ["humble", "rviz2", "-d", "minha tela.rviz"]
    assert not {k for k in env if k.startswith(("AMENT", "PYTHON", "LD_", "RMW", "CMAKE", "GROS"))} and "ROS_DISTRO" not in env
    assert "lyrical" not in env["PATH"]
    assert env["ROS_DOMAIN_ID"] == "7" and env["ROS_LOCALHOST_ONLY"] == "1"       # nome da variável no Humble
    assert env["DISPLAY"] == ":0" and env["QT_QPA_PLATFORM"] == "xcb" and env["DBX_CONTAINER_MANAGER"] == "podman"


@precisa_linux
def test_cria_na_primeira_vez_e_pergunta_o_dominio_ao_gros(antigo):
    r, chamadas = antigo("jazzy", ja_existe=False)
    assert r.returncode == 0, r.stderr
    assert chamadas[0][0] == ["assemble", "create", "--file", "/usr/share/gros/ros/distrobox.ini", "--name", "gros-jazzy"]
    args, env = chamadas[1]
    assert args[-3:] == ["jazzy", "bash", "-i"]
    assert env["ROS_DOMAIN_ID"] == "42" and env["ROS_AUTOMATIC_DISCOVERY_RANGE"] == "LOCALHOST" and "ROS_LOCALHOST_ONLY" not in env
    r, chamadas = antigo("humble", ROS_AUTOMATIC_DISCOVERY_RANGE="SUBNET")
    assert "ROS_LOCALHOST_ONLY" not in chamadas[0][1]                              # rede local: o Humble também


@precisa_linux
def test_recusa_distro_desconhecida(antigo):
    r, chamadas = antigo("foxy")
    assert r.returncode == 2 and not chamadas


# ------------------------------------------------------------------ micro-ROS para placas

def test_biblioteca_e_modelo_da_mesma_versao_do_ros():
    """A biblioteca pronta e o PlatformIO têm de ser da mesma distro, a que o testar-placa.sh põe para conversar com o agente."""
    receita = configparser.ConfigParser(interpolation=None)
    receita.read(RAIZ / "externos/micro-ros-arduino/receita.ini", encoding="utf-8")
    pio = configparser.ConfigParser(interpolation=None)
    pio.read(COMP / "micro-ros/gros_placa/platformio.ini", encoding="utf-8")
    placa = pio["env:esp32dev"]
    assert receita["fonte"]["url"].endswith("-" + placa["board_microros_distro"])
    assert re.fullmatch(r"https://github\.com/micro-ROS/micro_ros_platformio#[0-9a-f]{40}", placa["lib_deps"])
    assert re.fullmatch(r"espressif32@6\.\d+\.\d+", placa["platform"])          # solta, ela pega a 9.0.0, que não compila


def test_leia_me_da_placa_cita_o_que_existe():
    texto = (COMP / "micro-ros/LEIA-ME.md").read_text(encoding="utf-8")
    programa = (COMP / "micro-ros/gros_placa/gros_placa.ino").read_text(encoding="utf-8")
    assert "/gros/placa" in texto and '"gros/placa"' in programa and "#define DOMINIO" in programa
    assert "/opt/gros-extras/micro-ros-arduino" in texto and "115200" in programa and "-b 115200" in texto
