"""Run one search trial with repo-relative defaults (D-160).

    ros2 launch lang_grounding_ros task_manager.launch.py command:="find the banana"
    ros2 launch lang_grounding_ros task_manager.launch.py command:="I'm thirsty" \
        strategy:=nearest trial_id:=t002 seed:=2 timeout_s:=300

Start these first: trial.launch.py (world, Nav2, objects, clutter), ground_command.launch.py
and oracle_detector.launch.py. The launch ends when the trial ends. For the process exit code
(0 completed, 1 error end state, 2 bad inputs or missing nodes) use `ros2 run
lang_grounding_ros task_manager_node --ros-args -p command:=...` instead; the harness should.
The repository is found as in ground_command.launch.py; the node gets <repo>/src and
<repo>/ros/house_sim/scripts (room_order.py) on its PYTHONPATH.
"""

import os
from pathlib import Path

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, Shutdown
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

    def number(name, kind):
        return ParameterValue(LaunchConfiguration(name), value_type=kind)

    node = Node(
        package="lang_grounding_ros",
        executable="task_manager_node",
        name="task_manager",
        output="screen",
        parameters=[{
            "command": ParameterValue(LaunchConfiguration("command"), value_type=str),
            "strategy": LaunchConfiguration("strategy"),
            "scenario": scenario,
            "trial_id": ParameterValue(LaunchConfiguration("trial_id"), value_type=str),
            "seed": number("seed", int),
            "timeout_s": number("timeout_s", float),
            "output_dir": ParameterValue(LaunchConfiguration("output_dir"), value_type=str),
            "no_target_rooms": ParameterValue(
                LaunchConfiguration("no_target_rooms"), value_type=str),
            "confidence_threshold": number("confidence_threshold", float),
            "detector": ParameterValue(LaunchConfiguration("detector"), value_type=str),
            "detection_source": ParameterValue(
                LaunchConfiguration("detection_source"), value_type=str),
            "spin_method": LaunchConfiguration("spin_method"),
            "objects_file": PythonExpression(
                ["'", root, "/data/objects_", scenario, ".json'"]),
            "scene_graph_file": PathJoinSubstitution([root, "data", "scene_graph.json"]),
            "vocabulary_file": PathJoinSubstitution([root, "configs", "vocabulary.json"]),
        }],
        additional_env={
            "PYTHONPATH": [
                PathJoinSubstitution([root, "src"]),
                TextSubstitution(text=":"),
                PathJoinSubstitution([root, "ros", "house_sim", "scripts"]),
                TextSubstitution(text=":"),
                EnvironmentVariable("PYTHONPATH", default_value=""),
            ],
        },
        on_exit=Shutdown(),
    )
    return LaunchDescription([
        DeclareLaunchArgument("repo_root", default_value=default_root,
                              description="root of the semantic-room-search repository"),
        DeclareLaunchArgument("command", description="the command to ground and search for"),
        DeclareLaunchArgument("strategy", default_value="ours",
                              description="ours, nearest, sweep or oracle"),
        DeclareLaunchArgument("scenario", default_value="demo",
                              description="reads data/objects_<scenario>.json"),
        DeclareLaunchArgument("trial_id", default_value=""),
        DeclareLaunchArgument("seed", default_value="0", description="recorded in the trial"),
        DeclareLaunchArgument("timeout_s", default_value="600.0",
                              description="simulated seconds for the whole trial"),
        DeclareLaunchArgument("output_dir", default_value="",
                              description="folder of trials.jsonl (empty: results/trials)"),
        DeclareLaunchArgument("no_target_rooms", default_value="E",
                              description="comma-separated rooms that are never searched"),
        DeclareLaunchArgument("confidence_threshold", default_value="0.5"),
        DeclareLaunchArgument("detector", default_value="",
                              description="oracle or yolo: recorded in the trial record"),
        DeclareLaunchArgument("detection_source", default_value="",
                              description="count only detections of this source (empty: any)"),
        DeclareLaunchArgument("spin_method", default_value="nav2", description="nav2 or cmd_vel"),
        node,
    ])
