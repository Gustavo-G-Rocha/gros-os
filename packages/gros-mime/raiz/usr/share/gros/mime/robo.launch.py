"""GROS — "Visualizar robô" (Dolphin): mostra um URDF ou Xacro no RViz.

O arquivo chega pela variável de ambiente GROS_ARQUIVO (nunca pela linha de comando) e é lido aqui dentro
com a biblioteca do xacro: nenhum shell vê o caminho. Argumentos: rviz:=false e gui:=false (para testes
sem tela).
"""
import os
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from ament_index_python.packages import PackageNotFoundError, get_package_share_directory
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


def _tem_pacote(nome):
    try:
        get_package_share_directory(nome)
        return True
    except PackageNotFoundError:
        return False


def _raiz(urdf_xml):
    """O link que nunca é filho de uma junta: vira o Fixed Frame do RViz."""
    robo = ET.fromstring(urdf_xml)
    links = [l.get("name") for l in robo.findall("link")]
    filhos = {j.find("child").get("link") for j in robo.findall("joint") if j.find("child") is not None}
    raizes = [l for l in links if l not in filhos]
    return raizes[0] if raizes else (links[0] if links else "base_link")


def _nos(context):
    import xacro

    caminho = os.environ.get("GROS_ARQUIVO", "")
    if not os.path.isfile(caminho):
        raise RuntimeError("GROS_ARQUIVO não aponta para um arquivo URDF/Xacro")
    descricao = xacro.process_file(caminho).toxml()
    raiz = _raiz(descricao)
    nos = [
        LogInfo(msg=f"GROS: robô de {os.path.basename(caminho)} (link raiz: {raiz})"),
        Node(package="robot_state_publisher", executable="robot_state_publisher",
             parameters=[{"robot_description": descricao}], output="screen"),
    ]
    if LaunchConfiguration("gui").perform(context) == "true" and _tem_pacote("joint_state_publisher_gui"):
        nos.append(Node(package="joint_state_publisher_gui", executable="joint_state_publisher_gui"))
    else:
        nos.append(Node(package="joint_state_publisher", executable="joint_state_publisher"))
    if LaunchConfiguration("rviz").perform(context) == "true":
        with open(os.path.join(AQUI, "robo.rviz"), encoding="utf-8") as f:
            config = f.read().replace("Fixed Frame: base_link", f"Fixed Frame: {raiz}")
        fd, temp = tempfile.mkstemp(prefix="gros-robo-", suffix=".rviz", dir=os.environ.get("XDG_RUNTIME_DIR"))
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(config)
        nos.append(Node(package="rviz2", executable="rviz2", arguments=["-d", _no_tema(temp)]))
    return nos


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("rviz", default_value="true", description="abrir o RViz"),
        DeclareLaunchArgument("gui", default_value="true", description="controles das juntas (joint_state_publisher_gui)"),
        OpaqueFunction(function=_nos),
    ])
