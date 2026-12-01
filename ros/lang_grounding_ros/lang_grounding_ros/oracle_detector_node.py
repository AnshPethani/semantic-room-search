"""The oracle detector node (D-150 to D-154). Thin: the logic is in lang_grounding.oracle_detector.

    ros2 launch lang_grounding_ros oracle_detector.launch.py scenario:=demo

Publishes semantic_msgs/Detection on /semantic/detections as if a perfect camera had seen the
objects of data/objects_<scenario>.json (source "oracle"). Needs TF map -> camera_rgb_frame
(AMCL running) and use_sim_time. See docs/ROS.md.
"""

from __future__ import annotations

import rclpy
from geometry_msgs.msg import Point
from rclpy.logging import get_logger
from rclpy.node import Node
from rclpy.time import Time
from semantic_msgs.msg import Detection
from tf2_ros import Buffer, TransformException, TransformListener

try:
    from lang_grounding.oracle_detector import SOURCE, CameraPose, OracleDetection

    from .oracle import build_oracle
except ImportError as exc:  # the library is not on the Python path
    raise ImportError(
        "cannot import the lang_grounding library "
        f"({exc}); put <repo>/src on PYTHONPATH, see docs/ROS.md"
    ) from exc

TOPIC = "/semantic/detections"
MAP_FRAME = "map"
PARAMETERS = {
    "objects_file": "",         # required: data/objects_<scenario>.json
    "scene_graph_file": "",     # empty: <repo>/data/scene_graph.json
    "vocabulary_file": "",      # empty: <repo>/configs/vocabulary.json
    "map_file": "",             # empty: <repo>/ros/house_sim/maps/house_map.yaml
    "max_range": 3.0,           # m, agreed for E2/E3 (D-155)
    "min_range": 0.3,           # m
    "hz": 5.0,                  # detector ticks per second
    "noise_std": 0.0,           # m, gaussian noise on the published position
    "seed": 0,                  # seed of that noise
    "hfov": 1.02974,            # rad, horizontal field of view of camera_rgb_frame (D-097)
    "camera_frame": "camera_rgb_frame",
    "tf_max_age_s": 0.5,        # s: an older TF is treated as missing
}


class OracleDetectorNode(Node):
    def __init__(self) -> None:
        super().__init__("oracle_detector")
        p = {name: self.declare_parameter(name, default).value
             for name, default in PARAMETERS.items()}
        if p["hz"] <= 0:
            raise ValueError("hz must be positive")
        self._setup = build_oracle(
            objects_file=p["objects_file"], scene_graph_file=p["scene_graph_file"],
            vocabulary_file=p["vocabulary_file"], map_file=p["map_file"],
            max_range=float(p["max_range"]), min_range=float(p["min_range"]),
            hfov=float(p["hfov"]), noise_std=float(p["noise_std"]), seed=int(p["seed"]))
        for warning in self._setup.warnings:
            self.get_logger().warning(warning)
        self.get_logger().info(self._setup.summary)

        self._camera_frame = str(p["camera_frame"])
        self._tf_max_age_s = float(p["tf_max_age_s"])
        self._tf_buffer = Buffer()
        self._tf_listener = TransformListener(self._tf_buffer, self)
        self._publisher = self.create_publisher(Detection, TOPIC, 10)
        self._timer = self.create_timer(1.0 / float(p["hz"]), self._on_timer)

    def _camera_pose(self, now: Time) -> CameraPose | None:
        """The camera frame in the map frame from TF, or None if TF is missing or too old.
        The camera offset is never hardcoded: TF has it."""
        try:
            t = self._tf_buffer.lookup_transform(MAP_FRAME, self._camera_frame, Time())
        except TransformException as exc:
            self.get_logger().warning(
                f"no TF {MAP_FRAME} -> {self._camera_frame}: {exc}", throttle_duration_sec=5.0)
            return None
        age = (now - Time.from_msg(t.header.stamp)).nanoseconds * 1e-9
        if age > self._tf_max_age_s:
            self.get_logger().warning(
                f"TF {MAP_FRAME} -> {self._camera_frame} is {age:.2f} s old",
                throttle_duration_sec=5.0)
            return None
        v, q = t.transform.translation, t.transform.rotation
        return CameraPose(v.x, v.y, v.z, q.x, q.y, q.z, q.w)

    def _to_msg(self, det: OracleDetection, now: Time) -> Detection:
        msg = Detection()
        msg.header.frame_id = MAP_FRAME
        msg.header.stamp = now.to_msg()
        msg.label = det.label
        msg.confidence = float(det.confidence)
        msg.position = Point(x=det.position[0], y=det.position[1], z=det.position[2])
        msg.room_id = det.room_id
        msg.source = SOURCE
        return msg

    def _on_timer(self) -> None:
        now = self.get_clock().now()
        try:
            result = self._setup.detector.tick(self._camera_pose(now), now.nanoseconds * 1e-9)
            for name in result.first_confirmed:
                self.get_logger().info(f"first confirmed: {name}")
            for det in result.detections:
                self._publisher.publish(self._to_msg(det, now))
        except Exception as exc:  # an exception in a callback would stop the executor
            self.get_logger().error(f"detector tick failed: {type(exc).__name__}: {exc}",
                                    throttle_duration_sec=5.0)


def main(args=None) -> int:
    rclpy.init(args=args)
    node = None
    try:
        node = OracleDetectorNode()
        rclpy.spin(node)
    except ValueError as exc:  # bad parameters or files
        get_logger("oracle_detector").error(f"startup failed: {exc}")
        return 1
    except KeyboardInterrupt:
        pass
    finally:
        if node is not None:
            node.destroy_node()
        rclpy.try_shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
