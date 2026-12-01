"""Start the YOLO detector with repo-relative defaults (D-184).

    ros2 launch lang_grounding_ros yolo_detector.launch.py
    ros2 launch lang_grounding_ros yolo_detector.launch.py publish_debug:=true infer_hz:=2.0
    ros2 launch lang_grounding_ros yolo_detector.launch.py model_path:=/path/to/model.onnx

Start house_nav.launch.py (or trial.launch.py) first: the detector needs the camera topics and
TF map -> camera_rgb_frame (AMCL) and simulated time. Export the model once first, see
docs/YOLO.md. The repository is found like in oracle_detector.launch.py; the node gets
<repo>/src on its PYTHONPATH.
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

FLOATS = {
    "score_threshold": ("0.25", "minimum class score of a box"),
    "nms_threshold": ("0.45", "IoU above which a weaker box of the same class is dropped"),
    "infer_hz": ("3.0", "inferences per second"),
    "max_range": ("3.0", "m, z-depth; 3.0 is the agreed E2/E3 range (D-155)"),
    "match_distance": ("0.5", "m, tracker association"),
    "republish_hz": ("2.0", "at most this often per confirmed object"),
}


def generate_launch_description():
    default_root = (os.environ.get("SEMANTIC_ROOM_SEARCH_ROOT")
                    or str(Path(__file__).resolve().parents[3]))
    root = LaunchConfiguration("repo_root")

    parameters = {
        # empty: the library's default, <repo>/models/yolov8n.onnx (the repo is on PYTHONPATH)
        "model_path": ParameterValue(LaunchConfiguration("model_path"), value_type=str),
        "scene_graph_file": PathJoinSubstitution([root, "data", "scene_graph.json"]),
        "vocabulary_file": PathJoinSubstitution([root, "configs", "vocabulary.json"]),
        "backend": LaunchConfiguration("backend"),
        "image_qos_reliability": ParameterValue(
            LaunchConfiguration("image_qos_reliability"), value_type=str),
        "confirm_frames": ParameterValue(LaunchConfiguration("confirm_frames"), value_type=int),
        "publish_debug": ParameterValue(LaunchConfiguration("publish_debug"), value_type=bool),
        "debug_dir": ParameterValue(LaunchConfiguration("debug_dir"), value_type=str),
        "use_sim_time": ParameterValue(LaunchConfiguration("use_sim_time"), value_type=bool),
    }
    parameters.update({name: ParameterValue(LaunchConfiguration(name), value_type=float)
                       for name in FLOATS})
    node = Node(
        package="lang_grounding_ros",
        executable="yolo_detector_node",
        name="yolo_detector",
        output="screen",
        parameters=[parameters],
        additional_env={
            "PYTHONPATH": [
                PathJoinSubstitution([root, "src"]),
                TextSubstitution(text=":"),
                EnvironmentVariable("PYTHONPATH", default_value=""),
            ],
        },
    )
    arguments = [
        DeclareLaunchArgument("repo_root", default_value=default_root,
                              description="root of the semantic-room-search repository"),
        DeclareLaunchArgument("model_path", default_value="",
                              description="ONNX model; empty: <repo>/models/yolov8n.onnx"),
        DeclareLaunchArgument("backend", default_value="auto",
                              description="auto (onnxruntime, else OpenCV dnn), onnxruntime "
                                          "or opencv"),
        DeclareLaunchArgument("image_qos_reliability", default_value="reliable",
                              description="QoS of the RGB and depth subscriptions: reliable "
                                          "or best_effort"),
        DeclareLaunchArgument("confirm_frames", default_value="3",
                              description="consecutive inferences before publishing"),
        DeclareLaunchArgument("publish_debug", default_value="false",
                              description="annotated image on /semantic/yolo_debug"),
        DeclareLaunchArgument("debug_dir", default_value="",
                              description="empty: off; else save a JPEG with all boxes >= 0.05 "
                                          "every 5 s (sim time) here, at most 60 files"),
        DeclareLaunchArgument("use_sim_time", default_value="true"),
    ]
    arguments += [DeclareLaunchArgument(name, default_value=default, description=text)
                  for name, (default, text) in FLOATS.items()]
    return LaunchDescription([*arguments, node])
