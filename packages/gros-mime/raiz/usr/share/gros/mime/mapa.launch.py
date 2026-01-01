"""GROS — "Abrir como mapa no RViz" (Dolphin): map_server do Nav2 + RViz no tópico /map.

O YAML do mapa chega por GROS_ARQUIVO (nunca pela linha de comando); o launch_ros grava o parâmetro num
arquivo próprio, com as aspas certas. Argumento: rviz:=false (para testes sem tela).
"""
import os
import subprocess
import tempfile

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, LogInfo, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

AQUI = os.path.dirname(os.path.realpath(__file__))


def _no_tema(origem):
    """Cópia do .rviz com o fundo e a grade do tema em uso (ADR 0028); sem o ajudante do gros-core, o próprio arquivo."""
    fd, copia = tempfile.mkstemp(prefix="gros-", suffix=".rviz", dir=os.environ.get("XDG_RUNTIME_DIR"))
    os.close(fd)
    subprocess.run(["python3", os.environ.get("GROS_TEMA_APPS", "/usr/lib/gros/cli/_tema_apps.py"), "rviz", origem, copia],
                   check=False, timeout=30)
    return copia if os.path.getsize(copia) else origem


def _nos(context):
    yaml = os.environ.get("GROS_ARQUIVO", "")
    if not os.path.isfile(yaml):
        raise RuntimeError("GROS_ARQUIVO não aponta para o YAML do mapa")
    nos = [
        LogInfo(msg=f"GROS: mapa {os.path.basename(yaml)}"),
        Node(package="nav2_map_server", executable="map_server", name="map_server",
             parameters=[{"yaml_filename": yaml}], output="screen"),
        Node(package="nav2_lifecycle_manager", executable="lifecycle_manager", name="gros_mapa_lifecycle",
             parameters=[{"autostart": True, "node_names": ["map_server"]}], output="screen"),
    ]
    if LaunchConfiguration("rviz").perform(context) == "true":
        nos.append(Node(package="rviz2", executable="rviz2", arguments=["-d", _no_tema(os.path.join(AQUI, "mapa.rviz"))]))
    return nos


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("rviz", default_value="true", description="abrir o RViz"),
        OpaqueFunction(function=_nos),
    ])
