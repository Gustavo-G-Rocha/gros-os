"""GROS · nível 1 do `gros sim` com o TurtleBot 4: o mesmo launch do TB3, com o mundo que tem o TB4. ADR 0049."""
import os

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource

AQUI = os.path.dirname(os.path.realpath(__file__))


def generate_launch_description():
    return LaunchDescription([
        # declarado aqui primeiro: o launch do TB3 respeita o valor que já existe
        DeclareLaunchArgument("world", default_value=os.path.join(AQUI, "tb4_sandbox.world.xml")),
        IncludeLaunchDescription(PythonLaunchDescriptionSource(os.path.join(AQUI, "tb3_mvsim_launch.py"))),
    ])
