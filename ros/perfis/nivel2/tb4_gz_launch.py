"""GROS · níveis 2 e 3 do `gros sim` com o TurtleBot 4. ADR 0049.

O tb4_simulation_launch.py do Nav2 só põe o robô no mundo quando é ele quem abre o Gazebo (use_simulator:=True). No
`gros sim` quem abre é o gros, sem janela e com o motor de render escolhido: falta só este nó, que põe o robô.
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    launch_do_nav2 = os.path.join(get_package_share_directory("nav2_bringup"), "launch", "tb4_simulation_launch.py")
    return LaunchDescription([
        DeclareLaunchArgument("x_pose", default_value="-8.0"),      # quadro do mundo; o padrão é o do depot
        DeclareLaunchArgument("y_pose", default_value="0.0"),
        IncludeLaunchDescription(PythonLaunchDescriptionSource(launch_do_nav2)),
        Node(package="ros_gz_sim", executable="create", name="gros_poe_tb4", output="screen",
             arguments=["-name", "turtlebot4", "-topic", "robot_description",
                        "-x", LaunchConfiguration("x_pose"), "-y", LaunchConfiguration("y_pose"), "-z", "0.01"]),
    ])
