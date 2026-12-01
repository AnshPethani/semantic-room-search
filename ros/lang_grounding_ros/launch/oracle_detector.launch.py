"""Start the oracle detector with repo-relative defaults (D-150).

    ros2 launch lang_grounding_ros oracle_detector.launch.py                     # demo scenario
    ros2 launch lang_grounding_ros oracle_detector.launch.py scenario:=my_scene
    ros2 launch lang_grounding_ros oracle_detector.launch.py noise_std:=0.05 seed:=3

Start house_nav.launch.py (or trial.launch.py) first: the detector needs TF map ->
camera_rgb_frame (AMCL) and simulated time. The repository is found like in
ground_command.launch.py: from this file (symlink install), from SEMANTIC_ROOM_SEARCH_ROOT, or
from the `repo_root` argument; the node gets <repo>/src on its PYTHONPATH.
"""

import os
from pathlib import Path

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import (
    EnvironmentVariable,
    LaunchConfiguration,
    PathJoinSubstitution,
    PythonExpression,
    TextSubstitution,
)
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    default_root = (os.environ.get("SEMANTIC_ROOM_SEARCH_ROOT")
                    or str(Path(__file__).resolve().parents[3]))
    root = LaunchConfiguration("repo_root")
    scenario = LaunchConfiguration("scenario")

    node = Node(
        package="lang_grounding_ros",
        executable="oracle_detector_node",
        name="oracle_detector",
        output="screen",
        parameters=[{
            "objects_file": PythonExpression(
                ["'", root, "/data/objects_", scenario, ".json'"]),
            "scene_graph_file": PathJoinSubstitution([root, "data", "scene_graph.json"]),
            "vocabulary_file": PathJoinSubstitution([root, "configs", "vocabulary.json"]),
            "map_file": PathJoinSubstitution(
                [root, "ros", "house_sim", "maps", "house_map.yaml"]),
            "max_range": ParameterValue(LaunchConfiguration("max_range"), value_type=float),
            "min_range": ParameterValue(LaunchConfiguration("min_range"), value_type=float),
            "hz": ParameterValue(LaunchConfiguration("hz"), value_type=float),
            "noise_std": ParameterValue(LaunchConfiguration("noise_std"), value_type=float),
            "seed": ParameterValue(LaunchConfiguration("seed"), value_type=int),
            "use_sim_time": ParameterValue(LaunchConfiguration("use_sim_time"), value_type=bool),
        }],
        additional_env={
            "PYTHONPATH": [
                PathJoinSubstitution([root, "src"]),
                TextSubstitution(text=":"),
                EnvironmentVariable("PYTHONPATH", default_value=""),
            ],
        },
    )
    return LaunchDescription([
        DeclareLaunchArgument("repo_root", default_value=default_root,
                              description="root of the semantic-room-search repository"),
        DeclareLaunchArgument("scenario", default_value="demo",
                              description="reads data/objects_<scenario>.json"),
        DeclareLaunchArgument("max_range", default_value="3.0",
                              description="m; 3.0 is the agreed E2/E3 range (D-155)"),
        DeclareLaunchArgument("min_range", default_value="0.3", description="m"),
        DeclareLaunchArgument("hz", default_value="5.0", description="detector ticks per second"),
        DeclareLaunchArgument("noise_std", default_value="0.0",
                              description="m, gaussian noise on the published position"),
        DeclareLaunchArgument("seed", default_value="0", description="seed of the noise"),
        DeclareLaunchArgument("use_sim_time", default_value="true"),
        node,
    ])
