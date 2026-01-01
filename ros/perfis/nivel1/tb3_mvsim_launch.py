"""GROS · nível 1 do `gros sim`: Nav2 + MVSim (simulador 2D leve) com o TurtleBot 3. ADR 0009.

    ros2 launch /usr/share/gros/ros/perfis/nivel1/tb3_mvsim_launch.py params_file:=<nav2_params.yaml>

O MVSim (ros-lyrical-mvsim) assina cmd_vel como Twist; o Nav2 do Lyrical publica TwistStamped por padrão.
Este launch copia o params_file para um temporário com enable_stamped_cmd_vel=false nos nós que publicam
velocidade, e sobe: MVSim sem janela + Nav2 (bringup_launch.py, com AMCL no mapa tb3_sandbox) + RViz opcional.
"""
import os
import tempfile

import yaml
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, OpaqueFunction
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

AQUI = os.path.dirname(os.path.realpath(__file__))
PUBLICAM_VELOCIDADE = ("controller_server", "velocity_smoother", "collision_monitor", "behavior_server",
                       "docking_server", "following_server")


def _montar(context):
    bringup = get_package_share_directory("nav2_bringup")
    with open(LaunchConfiguration("params_file").perform(context), encoding="utf-8") as f:
        params = yaml.safe_load(f)
    for no in PUBLICAM_VELOCIDADE:
        params.setdefault(no, {}).setdefault("ros__parameters", {})["enable_stamped_cmd_vel"] = False
    pasta = os.environ.get("ROS_LOG_DIR") or None          # o gros aponta para a pasta da execução
    if pasta:
        os.makedirs(pasta, exist_ok=True)
    fd, temporario = tempfile.mkstemp(prefix="gros_nivel1_", suffix=".yaml", dir=pasta)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        yaml.safe_dump(params, f, sort_keys=False)
    cfg = {k: LaunchConfiguration(k).perform(context) for k in ("use_composition", "use_intra_process_comms", "autostart")}
    return [
        Node(package="mvsim", executable="mvsim_node", name="mvsim", output="screen",
             parameters=[{
                 "world_file": LaunchConfiguration("world"),
                 "headless": True,
                 "do_fake_localization": False,          # o AMCL localiza (mesmo mapa do nível 2)
                 "publish_tf_odom2baselink": True,
                 "force_publish_vehicle_namespace": False,
             }]),
        # o Nav2 do TB3 usa base_footprint; o MVSim publica odom -> base_link
        Node(package="tf2_ros", executable="static_transform_publisher", name="gros_base_footprint",
             arguments=["--frame-id", "base_link", "--child-frame-id", "base_footprint"],
             parameters=[{"use_sim_time": True}]),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(bringup, "launch", "bringup_launch.py")),
            launch_arguments={
                "map": LaunchConfiguration("map").perform(context),
                "use_sim_time": "True", "params_file": temporario, "use_localization": "True",
                "use_keepout_zones": "False", "use_speed_zones": "False", **cfg,
            }.items()),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(bringup, "launch", "rviz_launch.py")),
            condition=IfCondition(LaunchConfiguration("use_rviz")),
            launch_arguments={"use_sim_time": "True", "rviz_config": LaunchConfiguration("rviz_config_file")}.items()),
    ]


def generate_launch_description():
    bringup = get_package_share_directory("nav2_bringup")
    return LaunchDescription([
        DeclareLaunchArgument("params_file", default_value=os.path.join(bringup, "params", "nav2_params.yaml")),
        DeclareLaunchArgument("world", default_value=os.path.join(AQUI, "tb3_sandbox.world.xml")),
        DeclareLaunchArgument("map", default_value=os.path.join(bringup, "maps", "tb3_sandbox.yaml")),
        DeclareLaunchArgument("use_rviz", default_value="False"),
        DeclareLaunchArgument("rviz_config_file", default_value=os.path.join(bringup, "rviz", "nav2_default_view.rviz")),
        DeclareLaunchArgument("use_composition", default_value="True"),
        DeclareLaunchArgument("use_intra_process_comms", default_value="False"),
        DeclareLaunchArgument("autostart", default_value="True"),
        OpaqueFunction(function=_montar),
    ])
