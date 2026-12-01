"""The YOLO detector node (D-180 to D-184). Thin: the logic is in lang_grounding.yolo_detector.

    ros2 launch lang_grounding_ros yolo_detector.launch.py

Publishes semantic_msgs/Detection on /semantic/detections with source "yolo", like the oracle
node (same topic, message, room_id logic and 3-frame confirmation). Needs the exported ONNX
model (docs/YOLO.md), the camera topics of house_world, TF map -> camera_rgb_frame (AMCL
running) and use_sim_time. See docs/YOLO.md, section "Nothing is processed".
"""

from __future__ import annotations

import time
import traceback
from collections import Counter, deque
from pathlib import Path

import cv2
import numpy as np
import rclpy
from cv_bridge import CvBridge
from geometry_msgs.msg import Point
from rclpy.logging import get_logger
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.qos import (
    DurabilityPolicy,
    HistoryPolicy,
    QoSProfile,
    ReliabilityPolicy,
    qos_profile_sensor_data,
)
from rclpy.time import Time
from semantic_msgs.msg import Detection
from sensor_msgs.msg import CameraInfo, Image
from tf2_ros import Buffer, TransformException, TransformListener

try:
    from lang_grounding.oracle_detector import CameraPose
    from lang_grounding.yolo_detector import (
        DEBUG_SCORE_FLOOR,
        SOURCE,
        FrameResult,
        Intrinsics,
        YoloDetection,
        YoloError,
        letterbox_object_px,
    )

    from .yolo import build_yolo
except ImportError as exc:  # the library is not on the Python path
    raise ImportError(
        "cannot import the lang_grounding library "
        f"({exc}); put <repo>/src on PYTHONPATH, see docs/ROS.md"
    ) from exc

TOPIC = "/semantic/detections"
DEBUG_TOPIC = "/semantic/yolo_debug"
RGB_TOPIC = "/camera/image_raw"
DEPTH_TOPIC = "/camera/depth/image_raw"
INFO_TOPIC = "/camera/depth/camera_info"
MAP_FRAME = "map"
DEBUG_SCALE = 0.5  # the annotated image is half the size of the 1920x1080 camera image
RGB_BUFFER = 6  # recent RGB frames kept for the timer: about 0.2 s at 30 Hz
WAITING_AFTER_S = 5.0  # wall seconds without any RGB frame before "waiting for images"
DEBUG_SAVE_PERIOD_S = 5.0  # sim seconds between the JPEGs saved to debug_dir
DEBUG_MAX_FILES = 60  # the oldest JPEG is deleted beyond this many
DEBUG_JPEG_WIDTH = 960  # px
PARAMETERS = {
    "model_path": "",           # empty: <repo>/models/yolov8n.onnx
    "scene_graph_file": "",     # empty: <repo>/data/scene_graph.json
    "vocabulary_file": "",      # empty: <repo>/configs/vocabulary.json
    "backend": "auto",          # auto (onnxruntime, else OpenCV dnn), onnxruntime or opencv
    "score_threshold": 0.25,
    "nms_threshold": 0.45,
    "infer_hz": 3.0,            # inferences per second; newer frames replace waiting ones
    "max_range": 3.0,           # m, z-depth; agreed for E2/E3 (D-155)
    "match_distance": 0.5,      # m, tracker association (D-183)
    "confirm_frames": 3,        # consecutive inferences before a detection is published
    "republish_hz": 2.0,        # at most this often per confirmed object
    "publish_debug": False,     # annotated image on /semantic/yolo_debug
    "debug_dir": "",            # empty: off; else a JPEG with all boxes >= 0.05 every 5 s here
    "camera_frame": "camera_rgb_frame",
    "hfov": 1.02974,            # rad; only used if no camera_info arrives (D-097)
    "image_qos_reliability": "reliable",  # RGB and depth subscriptions: reliable or best_effort
    "max_pair_dt_s": 0.2,       # s: the depth frame must be this close to the RGB frame
    "stats_period_s": 10.0,     # s between the statistics lines
}


class YoloDetectorNode(Node):
    def __init__(self) -> None:
        super().__init__("yolo_detector")
        p = {name: self.declare_parameter(name, default).value
             for name, default in PARAMETERS.items()}
        if p["infer_hz"] <= 0 or p["stats_period_s"] <= 0:
            raise ValueError("infer_hz and stats_period_s must be positive")
        reliability = str(p["image_qos_reliability"]).strip().lower()
        if reliability not in ("reliable", "best_effort"):
            raise ValueError(
                f"image_qos_reliability must be reliable or best_effort, got {reliability!r}")
        # The large images get RELIABLE, VOLATILE, KEEP_LAST 10 by default: with best-effort
        # (sensor-data) QoS the 6 MB RGB image never arrived and depth arrived once (D-184).
        # touch_target.py subscribes to depth with the default profile, which is reliable.
        image_qos = QoSProfile(
            reliability=(ReliabilityPolicy.RELIABLE if reliability == "reliable"
                         else ReliabilityPolicy.BEST_EFFORT),
            durability=DurabilityPolicy.VOLATILE,
            history=HistoryPolicy.KEEP_LAST, depth=10)
        self._setup = build_yolo(
            model_path=p["model_path"], scene_graph_file=p["scene_graph_file"],
            vocabulary_file=p["vocabulary_file"], backend=p["backend"],
            score_threshold=float(p["score_threshold"]), nms_threshold=float(p["nms_threshold"]),
            max_range=float(p["max_range"]), match_distance=float(p["match_distance"]),
            confirm_frames=int(p["confirm_frames"]), republish_hz=float(p["republish_hz"]))
        self.get_logger().info(self._setup.summary)

        self._camera_frame = str(p["camera_frame"])
        self._hfov = float(p["hfov"])
        self._max_pair_dt = float(p["max_pair_dt_s"])
        self._bridge = CvBridge()
        # TF gets its own node and thread, as in touch_target.py: handing this node to a
        # listener with spin_thread=True would put it in a second executor next to
        # rclpy.spin(), which rclpy does not support (D-184). All lookups below are non-blocking.
        use_sim_time = bool(self.get_parameter("use_sim_time").value)
        # use_global_arguments=False: the launch file's "-r __node:=yolo_detector" must not
        # rename this second node too.
        self._tf_node = rclpy.create_node(
            "yolo_detector_tf", use_global_arguments=False,
            parameter_overrides=[Parameter("use_sim_time", Parameter.Type.BOOL, use_sim_time)])
        self._tf_buffer = Buffer()
        self._tf_listener = TransformListener(self._tf_buffer, self._tf_node, spin_thread=True)

        self._rgb_frames: deque[Image] = deque(maxlen=RGB_BUFFER)
        self._depths: deque[tuple[float, np.ndarray]] = deque(maxlen=8)
        self._info: CameraInfo | None = None
        self._warned_intrinsics = False
        self._rgb_size: tuple[int, int] | None = None  # (width, height) of the first RGB image
        self._scale_logged = False
        self._score_threshold = float(p["score_threshold"])
        debug_dir = str(p["debug_dir"]).strip()
        self._debug_dir = Path(debug_dir).expanduser() if debug_dir else None
        self._last_debug_save = float("-inf")
        self._debug_save_failed = False
        self._started = time.monotonic()
        self._first_seen: set[str] = set()
        self._errors_logged: set[str] = set()
        self._events_total: Counter[str] = Counter()  # since start, never reset
        self._reset_stats()

        self.create_subscription(
            Image, RGB_TOPIC, self._guarded("rgb", self._on_rgb), image_qos)
        self.create_subscription(
            Image, DEPTH_TOPIC, self._guarded("depth", self._on_depth), image_qos)
        self.create_subscription(
            CameraInfo, INFO_TOPIC, self._guarded("info", self._on_info), qos_profile_sensor_data)
        self._publisher = self.create_publisher(Detection, TOPIC, 10)
        self._debug_publisher = (self.create_publisher(Image, DEBUG_TOPIC, 1)
                                 if p["publish_debug"] else None)
        self._timer = self.create_timer(
            1.0 / float(p["infer_hz"]), self._guarded("timer", self._on_timer))
        self._stats_timer = self.create_timer(
            float(p["stats_period_s"]), self._guarded("stats", self._log_stats))
        self.get_logger().info(
            f"subscribed to {RGB_TOPIC} and {DEPTH_TOPIC} (image_qos_reliability={reliability}, "
            f"volatile, keep last 10) and {INFO_TOPIC} (sensor-data QoS); "
            f"inference at {float(p['infer_hz']):g} Hz; score threshold "
            f"{self._score_threshold:g}; sim time {use_sim_time}")
        if self._debug_dir is not None:
            self.get_logger().info(
                f"saving a JPEG with all boxes scoring at least {DEBUG_SCORE_FLOOR:g} every "
                f"{DEBUG_SAVE_PERIOD_S:g} s of simulated time to {self._debug_dir} "
                f"(at most {DEBUG_MAX_FILES} files)")

    def destroy_node(self) -> None:
        self._tf_node.destroy_node()
        super().destroy_node()

    # ------------------------------------------------------------------ instrumentation

    def _guarded(self, name: str, callback):
        """Wrap a callback so that an exception is logged once, with its text and traceback,
        instead of ending the executor or vanishing."""

        def wrapper(*args):
            try:
                callback(*args)
            except Exception as exc:
                self._event(f"errors_{name}")
                key = f"{name}:{type(exc).__name__}:{exc}"
                if key not in self._errors_logged:
                    self._errors_logged.add(key)
                    self.get_logger().error(
                        f"{name} callback failed: {type(exc).__name__}: {exc}\n"
                        f"{traceback.format_exc()}(logged once per distinct error)")

        return wrapper

    def _event(self, key: str) -> None:
        self._events[key] += 1
        self._events_total[key] += 1

    def _first(self, key: str, text: str) -> None:
        if key not in self._first_seen:
            self._first_seen.add(key)
            self.get_logger().info(f"first {text}")

    def _publishers_summary(self, topic: str) -> str:
        try:
            infos = self.get_publishers_info_by_topic(topic)
        except Exception as exc:  # the graph query is diagnostics only
            return f"{topic}: cannot query ({type(exc).__name__})"
        if not infos:
            return f"{topic}: no publisher seen"
        return f"{topic}: " + ", ".join(
            f"{i.node_name} {i.qos_profile.reliability.name}" for i in infos)

    def _warn_waiting(self) -> None:
        """INFO, every 5 s, while no RGB frame has ever arrived after the first 5 s."""
        if self._events_total["rgb"] or time.monotonic() - self._started < WAITING_AFTER_S:
            return
        got = ", ".join(f"{name} {self._events_total[name]}" for name in ("rgb", "depth", "info"))
        self.get_logger().info(
            f"waiting for images: none on {RGB_TOPIC} after {WAITING_AFTER_S:g} s (messages "
            f"received so far: {got}); publishers: "
            + "; ".join(self._publishers_summary(t) for t in (RGB_TOPIC, DEPTH_TOPIC)),
            throttle_duration_sec=WAITING_AFTER_S)

    # ------------------------------------------------------------------ subscriptions

    def _on_rgb(self, msg: Image) -> None:
        self._event("rgb")
        self._first("rgb", f"RGB image on {RGB_TOPIC}: {msg.width}x{msg.height}, "
                           f"encoding {msg.encoding}, frame {msg.header.frame_id}")
        self._rgb_size = (msg.width, msg.height)
        self._log_scale_once()
        self._rgb_frames.append(msg)  # converted only when the timer takes it

    def _on_depth(self, msg: Image) -> None:
        self._event("depth")
        self._first("depth", f"depth image on {DEPTH_TOPIC}: {msg.width}x{msg.height}, "
                             f"encoding {msg.encoding}, frame {msg.header.frame_id}")
        if msg.encoding != "32FC1":
            self.get_logger().warning(
                f"depth image encoding is {msg.encoding}, expected 32FC1 (metres)",
                throttle_duration_sec=10.0)
            return
        depth = np.asarray(self._bridge.imgmsg_to_cv2(msg, desired_encoding="passthrough"),
                           dtype=np.float32)
        self._depths.append((Time.from_msg(msg.header.stamp).nanoseconds * 1e-9, depth))

    def _on_info(self, msg: CameraInfo) -> None:
        self._event("info")
        self._first("info", f"camera info on {INFO_TOPIC}: {msg.width}x{msg.height}, "
                            f"fx {msg.k[0]:.1f}, fy {msg.k[4]:.1f}, cx {msg.k[2]:.1f}, "
                            f"cy {msg.k[5]:.1f}")
        self._info = msg
        self._log_scale_once()

    def _log_scale_once(self) -> None:
        """How big a small object is in the model input, once camera_info and an RGB image
        are known: the scale at which YOLOv8 has to find the targets."""
        info, size = self._info, self._rgb_size
        if self._scale_logged or info is None or size is None or info.height <= 0:
            return
        self._scale_logged = True
        near, far = (letterbox_object_px(0.05, d, info.k[4], info.height, size[0], size[1])
                     for d in (1.0, 2.0))
        self.get_logger().info(
            f"scale: a 5 cm object is {near:.1f} px tall at 1 m and {far:.1f} px at 2 m in the "
            f"640x640 letterbox (fy {info.k[4]:.1f} px of the {info.width}x{info.height} "
            f"camera_info image, RGB {size[0]}x{size[1]}). Rule of thumb, not measured here: "
            f"YOLOv8 rarely finds objects below about 10 to 15 px")

    # ------------------------------------------------------------------ one inference

    def _camera_pose(self, stamp: Time) -> tuple[CameraPose | None, str]:
        """The camera frame in the map frame at the image time, or (None, reason) if TF does not
        have it (yet). Never waits. The camera offset is never hardcoded: TF has it."""
        try:
            t = self._tf_buffer.lookup_transform(MAP_FRAME, self._camera_frame, stamp)
        except TransformException as exc:
            return None, f"{type(exc).__name__}: {exc}"
        v, q = t.transform.translation, t.transform.rotation
        return CameraPose(v.x, v.y, v.z, q.x, q.y, q.z, q.w), ""

    def _intrinsics(self, depth: np.ndarray) -> Intrinsics:
        height, width = depth.shape[:2]
        info = self._info
        if info is not None and info.width == width and info.height == height:
            try:
                return Intrinsics.from_camera_info(list(info.k), width, height)
            except YoloError as exc:
                self.get_logger().warning(f"{exc}", throttle_duration_sec=10.0)
        if not self._warned_intrinsics:
            self._warned_intrinsics = True
            self.get_logger().warning(
                f"no usable camera_info on {INFO_TOPIC}; using the field of view "
                f"({self._hfov:g} rad) with the principal point at the image centre")
        return Intrinsics.from_hfov(width, height, self._hfov)

    def _closest_depth(self, stamp_s: float) -> np.ndarray | None:
        best = min(tuple(self._depths), key=lambda item: abs(item[0] - stamp_s), default=None)
        if best is None or abs(best[0] - stamp_s) > self._max_pair_dt:
            return None
        return best[1]

    def _on_timer(self) -> None:
        self._event("timer_ticks")
        frames = list(self._rgb_frames)
        self._rgb_frames.clear()
        if not frames:
            self._event("timer_no_rgb")
            self._warn_waiting()
            return
        # The newest frame that TF already covers: TF for the very latest image is often a few
        # milliseconds away, and waiting for it would block this node.
        msg, pose, reason = frames[-1], None, ""
        for candidate in reversed(frames):
            pose, reason = self._camera_pose(Time.from_msg(candidate.header.stamp))
            if pose is not None:
                msg = candidate
                break
        stamp_s = Time.from_msg(msg.header.stamp).nanoseconds * 1e-9
        if pose is None:
            self._skipped["no_tf"] += 1
            self.get_logger().warning(
                f"no TF {MAP_FRAME} -> {self._camera_frame} at the image time ({reason}); "
                f"confirmations reset", throttle_duration_sec=5.0)
            self._publish(self._setup.pipeline.skip_frame(stamp_s), msg)
            return
        depth = self._closest_depth(stamp_s)
        if depth is None:
            self._skipped["no_depth_frame"] += 1
            self.get_logger().warning(
                f"no depth frame within {self._max_pair_dt:g} s of the RGB frame "
                f"({len(self._depths)} depth frames held)", throttle_duration_sec=5.0)
            return
        rgb = self._bridge.imgmsg_to_cv2(msg, desired_encoding="rgb8")
        started = time.perf_counter()
        result = self._setup.pipeline.process(
            rgb, depth, self._intrinsics(depth), pose, stamp_s)
        self._infer_s.append(time.perf_counter() - started)
        self._frames += 1
        self._publish(result, msg)
        if self._debug_publisher is not None:
            self._publish_debug(rgb, result, msg)
        self._save_debug_jpeg(rgb, result, stamp_s)

    def _save_debug_jpeg(self, rgb: np.ndarray, result: FrameResult, stamp_s: float) -> None:
        """Every 5 s of simulated time: the RGB frame at 960 px wide with every box scoring at
        least 0.05 (green: above the score threshold, orange: below it), named by sim time. At
        most 60 files are kept. A failure is logged once and never reaches the detector."""
        if self._debug_dir is None:
            return
        elapsed = stamp_s - self._last_debug_save
        if 0 <= elapsed < DEBUG_SAVE_PERIOD_S:
            return
        self._last_debug_save = stamp_s
        try:
            self._debug_dir.mkdir(parents=True, exist_ok=True)
            scale = DEBUG_JPEG_WIDTH / rgb.shape[1]
            canvas = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            for box in result.candidates:
                color = (60, 255, 60) if box.score >= self._score_threshold else (255, 190, 0)
                x1, y1, x2, y2 = (int(v * scale) for v in (box.x1, box.y1, box.x2, box.y2))
                cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 2)
                cv2.putText(canvas, f"{box.label} {box.score:.2f}", (x1, max(y1 - 6, 14)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)
            cv2.putText(canvas, f"t={stamp_s:.1f}s  green >= {self._score_threshold:g}, "
                                f"orange >= {DEBUG_SCORE_FLOOR:g}", (8, 20),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
            path = self._debug_dir / f"yolo_{stamp_s:011.2f}.jpg"
            if not cv2.imwrite(str(path), cv2.cvtColor(canvas, cv2.COLOR_RGB2BGR),
                               [cv2.IMWRITE_JPEG_QUALITY, 85]):
                raise OSError(f"cv2.imwrite could not write {path}")
            files = sorted(self._debug_dir.glob("yolo_*.jpg"), key=lambda f: f.stat().st_mtime)
            for old in files[:-DEBUG_MAX_FILES]:
                old.unlink()
        except Exception as exc:  # diagnostics must never break the detector
            if not self._debug_save_failed:
                self._debug_save_failed = True
                self.get_logger().error(
                    f"cannot save debug JPEGs to {self._debug_dir}: {type(exc).__name__}: {exc} "
                    f"(logged once; saving is retried every {DEBUG_SAVE_PERIOD_S:g} s)")

    def _to_msg(self, det: YoloDetection, image: Image) -> Detection:
        msg = Detection()
        msg.header.frame_id = MAP_FRAME
        msg.header.stamp = image.header.stamp
        msg.label = det.label
        msg.confidence = float(det.confidence)
        msg.position = Point(x=det.position[0], y=det.position[1], z=det.position[2])
        msg.room_id = det.room_id
        msg.source = SOURCE
        return msg

    def _publish(self, result: FrameResult, image: Image) -> None:
        for label, score in result.top_scores.items():
            if score > self._top.get(label, 0.0):
                self._top[label] = score
        for item in result.located:
            self._raw[item.box.label] += 1
            if item.rejected:
                self._rejected[item.rejected] += 1
            else:
                self._located[item.box.label] += 1
        for det in result.first_confirmed:
            self.get_logger().info(
                f"first confirmed: {det.label} #{det.track_id} at "
                f"({det.position[0]:.2f}, {det.position[1]:.2f}, {det.position[2]:.2f}) "
                f"room {det.room_id or '-'} score {det.confidence:.2f}")
        for det in result.detections:
            self._published[det.label] += 1
            self._publisher.publish(self._to_msg(det, image))

    def _publish_debug(self, rgb: np.ndarray, result: FrameResult, image: Image) -> None:
        canvas = rgb.copy()
        for item in result.located:
            color = (255, 60, 60) if item.rejected else (60, 255, 60)  # RGB
            box = item.box
            p1, p2 = (int(box.x1), int(box.y1)), (int(box.x2), int(box.y2))
            cv2.rectangle(canvas, p1, p2, color, 3)
            text = f"{box.label} {box.score:.2f}" + (f" [{item.rejected}]" if item.rejected else "")
            cv2.putText(canvas, text, (p1[0], max(p1[1] - 8, 24)), cv2.FONT_HERSHEY_SIMPLEX,
                        1.0, color, 2)
        small = cv2.resize(canvas, None, fx=DEBUG_SCALE, fy=DEBUG_SCALE,
                           interpolation=cv2.INTER_AREA)
        out = self._bridge.cv2_to_imgmsg(small, encoding="rgb8")
        out.header = image.header
        self._debug_publisher.publish(out)

    # ------------------------------------------------------------------ statistics

    def _reset_stats(self) -> None:
        self._events: Counter[str] = Counter()  # this period: messages, timer ticks, errors
        self._raw: Counter[str] = Counter()  # boxes above the score threshold, per label
        self._located: Counter[str] = Counter()  # of those, with a valid depth and place
        self._published: Counter[str] = Counter()  # detection messages sent
        self._rejected: Counter[str] = Counter()  # boxes dropped, per reason
        self._skipped: Counter[str] = Counter()  # frames not used, per reason
        self._infer_s: list[float] = []
        self._frames = 0
        self._top: dict[str, float] = {}  # best raw score per class, before the threshold

    def _log_stats(self) -> None:
        """Always printed, zeros included, so that silence can be told from absence."""
        ev, total = self._events, self._events_total
        received = ", ".join(
            f"{name} {ev[name]}/{total[name]}" for name in ("rgb", "depth", "info"))
        labels = sorted(set(self._raw) | set(self._published))
        per_label = "; ".join(
            f"{label}: boxes {self._raw[label]}, located {self._located[label]}, "
            f"published {self._published[label]}" for label in labels) or "no boxes"
        mean_ms = 1000 * sum(self._infer_s) / len(self._infer_s) if self._infer_s else 0.0
        errors = {k: v for k, v in ev.items() if k.startswith("errors_")}
        raw = ", ".join(f"{label} {score:.2f}" for label, score in
                        sorted(self._top.items(), key=lambda item: -item[1])
                        if score > DEBUG_SCORE_FLOOR) or "none"
        self.get_logger().info(
            f"yolo: {self._frames} frames, {mean_ms:.0f} ms each | received (period/total) "
            f"{received} | timer ticks {ev['timer_ticks']}, without RGB {ev['timer_no_rgb']} | "
            f"skipped frames {dict(self._skipped)} | rejected boxes {dict(self._rejected)} | "
            f"callback errors {errors} | raw top scores: {raw} | {per_label}")
        self._reset_stats()


def main(args=None) -> int:
    rclpy.init(args=args)
    node = None
    try:
        node = YoloDetectorNode()
        rclpy.spin(node)
    except ValueError as exc:  # bad parameters, files or model
        get_logger("yolo_detector").error(f"startup failed: {exc}")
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
