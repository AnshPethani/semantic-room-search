"""Start the spike evaluator that scores the YOLO detector against the oracle (D-185).

    ros2 launch lang_grounding_ros yolo_vs_oracle.launch.py
    ros2 launch lang_grounding_ros yolo_vs_oracle.launch.py output_file:=results/yolo_spike.json

Run it next to oracle_detector.launch.py and yolo_detector.launch.py (both publish on
/semantic/detections; the node splits them by `source`), drive the robot through the house, and
stop it with Ctrl-C to get the result. See docs/YOLO.md.
"""

import os
from pathlib import Path

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import (
    EnvironmentVariable,
    LaunchConfiguration,
    PathJoinSubstitution,
    TextSubstitution,
)
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    default_root = (os.environ.get("SEMANTIC_ROOM_SEARCH_ROOT")
                    or str(Path(__file__).resolve().parents[3]))
    root = LaunchConfiguration("repo_root")
    node = Node(
        package="lang_grounding_ros",
        executable="yolo_vs_oracle_node",
        name="yolo_vs_oracle",
        output="screen",
        parameters=[{
            "vocabulary_file": PathJoinSubstitution([root, "configs", "vocabulary.json"]),
            "match_distance": ParameterValue(LaunchConfiguration("match_distance"),
                                             value_type=float),
            "report_period_s": ParameterValue(LaunchConfiguration("report_period_s"),
                                              value_type=float),
            "output_file": ParameterValue(LaunchConfiguration("output_file"), value_type=str),
            "exclude_labels": ParameterValue(LaunchConfiguration("exclude_labels"),
                                             value_type=str),
            "min_recall": ParameterValue(LaunchConfiguration("min_recall"), value_type=float),
            "min_precision": ParameterValue(LaunchConfiguration("min_precision"),
                                            value_type=float),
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
        DeclareLaunchArgument("match_distance", default_value="0.5", description="m"),
        DeclareLaunchArgument("report_period_s", default_value="30.0",
                              description="s between reports; Ctrl-C prints the last one"),
        DeclareLaunchArgument("output_file", default_value="",
                              description="write the report here as JSON (empty: no file)"),
        DeclareLaunchArgument("exclude_labels", default_value="apple,remote",
                              description="classes left out of the covered total (plain shapes)"),
        DeclareLaunchArgument("min_recall", default_value="0.8", description="for the verdict"),
        DeclareLaunchArgument("min_precision", default_value="0.8",
                              description="for the verdict"),
        DeclareLaunchArgument("use_sim_time", default_value="true"),
        node,
    ])
