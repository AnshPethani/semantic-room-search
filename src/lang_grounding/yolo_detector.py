"""YOLO detector core (D-180 to D-184): a camera-based stand-in for the oracle detector.

Pure Python plus numpy; no ROS imports. The ROS node in ros/lang_grounding_ros only converts
messages, looks up TF and publishes what `YoloPipeline.process()` returns.

One frame goes through: letterbox to 640x640, the ONNX model (YOLOv8n, output [1, 84, 8400]),
decoding and NMS over the vocabulary classes only, a depth value per box, projection into the
camera frame and the map frame, rejection of impossible points, and a tracker that confirms an
object after 3 consecutive frames like the oracle does. The camera frame is body-style, not an
optical frame: x forward, y left, z up (D-097).
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from importlib.util import find_spec
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from lang_grounding.oracle_detector import (
    DEFAULT_CONFIRM_TICKS,
    DEFAULT_HFOV,
    DEFAULT_MAX_RANGE,
    DEFAULT_REPUBLISH_HZ,
    CameraPose,
)
from lang_grounding.scene_graph import SceneGraph

logger = logging.getLogger(__name__)

SOURCE = "yolo"
DEFAULT_INPUT_SIZE = 640
DEFAULT_SCORE_THRESHOLD = 0.25
DEFAULT_NMS_THRESHOLD = 0.45
DEFAULT_MATCH_DISTANCE = 0.5  # m, tracker association (D-183); the spike evaluator uses it too
DEFAULT_CENTER_FRACTION = 0.5  # the central part of a box that is sampled for depth (D-182)
DEFAULT_MIN_Z = -0.1  # m, map frame: a point below this is not an object on the floor
DEFAULT_MAX_Z = 2.0  # m, map frame
PAD_VALUE = 114  # grey of the letterbox border, as in the YOLOv8 training pipeline
DEBUG_SCORE_FLOOR = 0.05  # diagnostics list boxes and raw top scores from this score up (D-186)

# The 80 COCO class names in the order of the YOLOv8 output channels (index = class id).
COCO_NAMES: tuple[str, ...] = (
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat",
    "traffic light", "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat", "dog",
    "horse", "sheep", "cow", "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella",
    "handbag", "tie", "suitcase", "frisbee", "skis", "snowboard", "sports ball", "kite",
    "baseball bat", "baseball glove", "skateboard", "surfboard", "tennis racket", "bottle",
    "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple", "sandwich",
    "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
    "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote",
    "keyboard", "cell phone", "microwave", "oven", "toaster", "sink", "refrigerator", "book",
    "clock", "vase", "scissors", "teddy bear", "hair drier", "toothbrush",
)


class YoloError(ValueError):
    """A bad parameter or vocabulary."""


class ModelError(YoloError):
    """The ONNX model is missing, cannot be loaded or has an unexpected output."""


def class_columns(vocabulary: Collection[str]) -> dict[str, int]:
    """Vocabulary label -> COCO class id. Every label must be an exact COCO class name."""
    index = {name: i for i, name in enumerate(COCO_NAMES)}
    unknown = sorted(v for v in vocabulary if v not in index)
    if unknown:
        raise YoloError(f"not COCO class names: {', '.join(unknown)}")
    if not vocabulary:
        raise YoloError("the vocabulary is empty")
    return {v: index[v] for v in vocabulary}


# --------------------------------------------------------------------------- camera model

@dataclass(frozen=True)
class Intrinsics:
    """Pinhole intrinsics of the depth image (pixels); width and height are that image's."""

    fx: float
    fy: float
    cx: float
    cy: float
    width: int
    height: int

    @classmethod
    def from_hfov(cls, width: int, height: int, hfov: float = DEFAULT_HFOV) -> Intrinsics:
        """Square pixels and the principal point at the image centre (the fallback when no
        camera_info has arrived)."""
        f = (width / 2) / math.tan(hfov / 2)
        return cls(f, f, width / 2, height / 2, width, height)

    @classmethod
    def from_camera_info(cls, k: Sequence[float], width: int, height: int) -> Intrinsics:
        """From the 3x3 matrix K of a CameraInfo message (row major, 9 values)."""
        if len(k) != 9 or k[0] <= 0 or k[4] <= 0:
            raise YoloError(f"unusable camera matrix K: {list(k)!r}")
        return cls(float(k[0]), float(k[4]), float(k[2]), float(k[5]), width, height)


def pixel_to_camera(u: float, v: float, depth: float, k: Intrinsics) -> tuple[float, float, float]:
    """Depth pixel (u, v) at z-depth `depth` (distance along the optical axis) as a point in the
    body-style camera frame: x forward, y left, z up. Image u grows to the right and v downwards,
    so a pixel right of the centre is negative y and one below the centre is negative z."""
    return depth, -(u - k.cx) / k.fx * depth, -(v - k.cy) / k.fy * depth


# --------------------------------------------------------------------------- preprocessing

@dataclass(frozen=True)
class Letterbox:
    """How an image was fitted into the square model input."""

    scale: float
    left: int
    top: int
    width: int  # original image
    height: int

    def to_image(self, x: float, y: float) -> tuple[float, float]:
        """A letterbox pixel as a pixel of the original image."""
        return (x - self.left) / self.scale, (y - self.top) / self.scale


def _resize(image: np.ndarray, width: int, height: int) -> np.ndarray:
    try:
        import cv2
    except ImportError:  # nearest neighbour, only so that the code runs without OpenCV
        rows = np.minimum((np.arange(height) * image.shape[0] / height).astype(int),
                          image.shape[0] - 1)
        cols = np.minimum((np.arange(width) * image.shape[1] / width).astype(int),
                          image.shape[1] - 1)
        return image[rows][:, cols]
    return cv2.resize(image, (width, height), interpolation=cv2.INTER_LINEAR)


def letterbox(
    image: np.ndarray, size: int = DEFAULT_INPUT_SIZE
) -> tuple[np.ndarray, Letterbox]:
    """Fit an RGB uint8 image (height, width, 3) into size x size, keeping the aspect ratio and
    padding with grey. Returns the float32 tensor [1, 3, size, size] in 0..1 (RGB order) and
    the mapping back to the image."""
    if image.ndim != 3 or image.shape[2] != 3:
        raise YoloError(f"expected an RGB image (height, width, 3), got shape {image.shape}")
    h, w = image.shape[:2]
    scale = min(size / w, size / h)
    new_w, new_h = max(1, round(w * scale)), max(1, round(h * scale))
    canvas = np.full((size, size, 3), PAD_VALUE, dtype=np.uint8)
    left, top = (size - new_w) // 2, (size - new_h) // 2
    canvas[top:top + new_h, left:left + new_w] = _resize(image, new_w, new_h)
    tensor = np.ascontiguousarray(canvas.transpose(2, 0, 1)[None], dtype=np.float32) / 255.0
    return tensor, Letterbox(scale, left, top, w, h)


# --------------------------------------------------------------------------- decoding

@dataclass(frozen=True)
class Box:
    label: str
    score: float
    x1: float  # pixels of the original image
    y1: float
    x2: float
    y2: float

    @property
    def center(self) -> tuple[float, float]:
        return (self.x1 + self.x2) / 2, (self.y1 + self.y2) / 2


def nms(boxes: np.ndarray, scores: np.ndarray, threshold: float) -> list[int]:
    """Greedy non-maximum suppression. `boxes` is (n, 4) as x1, y1, x2, y2; returns the indices
    to keep, best score first."""
    areas = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    order = np.argsort(-scores, kind="stable")
    keep: list[int] = []
    while order.size:
        i = int(order[0])
        keep.append(i)
        rest = order[1:]
        if rest.size == 0:
            break
        w = np.clip(np.minimum(boxes[i, 2], boxes[rest, 2])
                    - np.maximum(boxes[i, 0], boxes[rest, 0]), 0, None)
        h = np.clip(np.minimum(boxes[i, 3], boxes[rest, 3])
                    - np.maximum(boxes[i, 1], boxes[rest, 1]), 0, None)
        inter = w * h
        iou = inter / (areas[i] + areas[rest] - inter + 1e-9)
        order = rest[iou <= threshold]
    return keep


def _predictions(output: Any) -> np.ndarray:
    """The model output as (anchors, 84): cx, cy, w, h and the 80 class scores per anchor."""
    out = np.asarray(output, dtype=np.float32)
    if out.ndim == 3 and out.shape[0] == 1:
        out = out[0]
    channels = 4 + len(COCO_NAMES)
    if out.ndim != 2:
        raise ModelError(f"unexpected model output shape {tuple(np.shape(output))}")
    if out.shape[0] == channels:
        return out.T
    if out.shape[1] == channels:
        return out
    raise ModelError(
        f"unexpected model output shape {tuple(np.shape(output))}: expected {channels} "
        f"channels (4 box values and {len(COCO_NAMES)} COCO class scores)")


def top_scores(output: Any, columns: Mapping[str, int]) -> dict[str, float]:
    """The highest score each vocabulary class got on any anchor, before any threshold (0.0 if
    the model gave it nothing). The diagnostic behind "raw top scores" in the node's log."""
    preds = _predictions(output)
    best = preds[:, [columns[label] + 4 for label in columns]].max(axis=0)
    return {label: float(score) for label, score in zip(columns, best, strict=True)}


def letterbox_object_px(
    size_m: float, distance_m: float, fy: float, info_height: int, rgb_width: int,
    rgb_height: int, input_size: int = DEFAULT_INPUT_SIZE,
) -> float:
    """How many pixels tall an object of `size_m` is at `distance_m` in the model's square
    input: the focal length `fy` is in pixels of the camera_info image (`info_height` tall), and
    the RGB image of `rgb_width` x `rgb_height` (same field of view) is letterboxed to
    `input_size`."""
    px_rgb = fy * size_m / distance_m * rgb_height / info_height
    return px_rgb * min(input_size / rgb_width, input_size / rgb_height)


def decode_output(
    output: Any,
    columns: Mapping[str, int],
    lb: Letterbox,
    score_threshold: float = DEFAULT_SCORE_THRESHOLD,
    nms_threshold: float = DEFAULT_NMS_THRESHOLD,
) -> list[Box]:
    """Decode a YOLOv8 output into boxes of the vocabulary classes in original image pixels.

    The output is [1, 84, 8400] (or [1, 8400, 84]): per anchor cx, cy, w, h in letterbox pixels
    followed by 80 class scores. Only the vocabulary classes are looked at: an anchor takes the
    best of them, so a COCO class outside the vocabulary never hides a vocabulary class. Anchors
    below `score_threshold` are dropped, then NMS runs per label. Best score first.
    """
    preds = _predictions(output)
    labels = list(columns)
    scores = preds[:, [columns[label] + 4 for label in labels]]
    best = scores.argmax(axis=1)
    best_score = scores[np.arange(len(scores)), best]
    keep = best_score >= score_threshold
    if not keep.any():
        return []
    p, best, best_score = preds[keep], best[keep], best_score[keep]
    cx, cy, w, h = p[:, 0], p[:, 1], p[:, 2], p[:, 3]
    x1 = np.clip((cx - w / 2 - lb.left) / lb.scale, 0, lb.width)
    y1 = np.clip((cy - h / 2 - lb.top) / lb.scale, 0, lb.height)
    x2 = np.clip((cx + w / 2 - lb.left) / lb.scale, 0, lb.width)
    y2 = np.clip((cy + h / 2 - lb.top) / lb.scale, 0, lb.height)
    valid = (x2 - x1 > 1) & (y2 - y1 > 1)  # a box clipped to nothing is not a box
    boxes = np.stack([x1, y1, x2, y2], axis=1)
    result: list[Box] = []
    for li, label in enumerate(labels):
        idx = np.flatnonzero((best == li) & valid)
        if idx.size == 0:
            continue
        for k in nms(boxes[idx], best_score[idx], nms_threshold):
            j = idx[k]
            result.append(Box(label, float(best_score[j]), *(float(c) for c in boxes[j])))
    result.sort(key=lambda b: -b.score)
    return result


# --------------------------------------------------------------------------- depth

def depth_pixel(
    box: Box, rgb_size: tuple[int, int], depth_shape: Sequence[int]
) -> tuple[float, float]:
    """The centre of an RGB box as a pixel of the depth image (RGB 1920x1080, depth 640x360:
    the pixel is divided by 3, D-097)."""
    dh, dw = depth_shape[0], depth_shape[1]
    cx, cy = box.center
    return cx * dw / rgb_size[0], cy * dh / rgb_size[1]


def box_depth(
    depth: np.ndarray,
    box: Box,
    rgb_size: tuple[int, int],
    center_fraction: float = DEFAULT_CENTER_FRACTION,
) -> float | None:
    """Median z-depth in metres of the valid values in the central part of a box, or None.

    `rgb_size` is (width, height) of the RGB image the box is in; `depth` is the float32 depth
    image in metres. NaN, infinite and non-positive values are ignored; the sampled region is
    `center_fraction` of the box's width and height around its centre (at least one pixel).
    """
    dh, dw = depth.shape[:2]
    sx, sy = dw / rgb_size[0], dh / rgb_size[1]
    cx, cy = depth_pixel(box, rgb_size, depth.shape)
    cx, cy = min(max(cx, 0.0), dw - 1.0), min(max(cy, 0.0), dh - 1.0)
    half_w = max((box.x2 - box.x1) * sx * center_fraction / 2, 1.0)
    half_h = max((box.y2 - box.y1) * sy * center_fraction / 2, 1.0)
    c0, c1 = max(0, math.floor(cx - half_w)), min(dw, math.ceil(cx + half_w) + 1)
    r0, r1 = max(0, math.floor(cy - half_h)), min(dh, math.ceil(cy + half_h) + 1)
    if c1 <= c0 or r1 <= r0:
        return None
    patch = np.asarray(depth[r0:r1, c0:c1], dtype=np.float32)
    valid = patch[np.isfinite(patch) & (patch > 0)]
    return float(np.median(valid)) if valid.size else None


# --------------------------------------------------------------------------- tracker

@dataclass(frozen=True)
class Observation:
    """One located box of one frame (map frame)."""

    label: str
    score: float
    position: tuple[float, float, float]
    room_id: str


@dataclass(frozen=True)
class YoloDetection:
    track_id: int
    label: str
    confidence: float  # mean score over the consecutive frames
    position: tuple[float, float, float]  # map frame, running mean over those frames
    room_id: str  # "" if outside all rooms (D-007)
    source: str = SOURCE


@dataclass(frozen=True)
class TrackerResult:
    detections: list[YoloDetection] = field(default_factory=list)  # to publish now
    first_confirmed: list[YoloDetection] = field(default_factory=list)  # first time ever


class _Track:
    def __init__(self, track_id: int, obs: Observation) -> None:
        self.id = track_id
        self.label = obs.label
        self.n = 1
        self.score_sum = obs.score
        self.sum = list(obs.position)
        self.room_id = obs.room_id
        self.announced = False
        self.last_published: float | None = None

    def add(self, obs: Observation) -> None:
        self.n += 1
        self.score_sum += obs.score
        for i in range(3):
            self.sum[i] += obs.position[i]
        self.room_id = obs.room_id

    @property
    def mean(self) -> tuple[float, float, float]:
        return self.sum[0] / self.n, self.sum[1] / self.n, self.sum[2] / self.n


class YoloTracker:
    """Data association and confirmation over frames (D-183).

    An observation continues a track of the same label whose running-mean position is within
    `match_distance` (map frame, x and y; nearest pairs first); otherwise it starts a track. A
    track that gets no observation in a frame is dropped, so an object counts as confirmed only
    after `confirm_frames` consecutive frames, like the oracle's confirmation. A confirmed
    track is published at once and then at most `republish_hz` times a second; `confidence` is
    the mean score and `position` the mean position of the consecutive run.
    """

    def __init__(
        self,
        *,
        confirm_frames: int = DEFAULT_CONFIRM_TICKS,
        match_distance: float = DEFAULT_MATCH_DISTANCE,
        republish_hz: float = DEFAULT_REPUBLISH_HZ,
        room_at: Callable[[float, float], str] | None = None,
    ) -> None:
        if confirm_frames < 1 or match_distance <= 0 or republish_hz <= 0:
            raise YoloError("confirm_frames must be at least 1; match_distance and "
                            "republish_hz must be positive")
        self.confirm_frames = confirm_frames
        self.match_distance = match_distance
        self._min_interval = 1.0 / republish_hz
        self._room_at = room_at
        self._tracks: list[_Track] = []
        self._ever: list[tuple[str, tuple[float, float]]] = []
        self._next_id = 0

    def _seen_before(self, label: str, xy: tuple[float, float]) -> bool:
        return any(lab == label and math.dist(pos, xy) <= self.match_distance
                   for lab, pos in self._ever)

    def update(self, observations: Sequence[Observation], now: float) -> TrackerResult:
        """One frame. `now` is the (simulated) time in seconds of the image."""
        candidates: list[tuple[float, int, int]] = []
        for ti, track in enumerate(self._tracks):
            for oi, obs in enumerate(observations):
                if track.label == obs.label:
                    d = math.dist(track.mean[:2], obs.position[:2])
                    if d <= self.match_distance:
                        candidates.append((d, ti, oi))
        candidates.sort()
        used_tracks: set[int] = set()
        used_obs: set[int] = set()
        survivors: list[_Track] = []
        for _, ti, oi in candidates:
            if ti in used_tracks or oi in used_obs:
                continue
            used_tracks.add(ti)
            used_obs.add(oi)
            self._tracks[ti].add(observations[oi])
            survivors.append(self._tracks[ti])
        for oi, obs in enumerate(observations):
            if oi not in used_obs:
                self._next_id += 1
                survivors.append(_Track(self._next_id, obs))
        self._tracks = survivors  # tracks without an observation this frame are gone

        detections: list[YoloDetection] = []
        first: list[YoloDetection] = []
        for track in self._tracks:
            if track.n < self.confirm_frames:
                continue
            x, y, z = track.mean
            room = self._room_at(x, y) if self._room_at else track.room_id
            det = YoloDetection(track.id, track.label, track.score_sum / track.n, (x, y, z), room)
            if not track.announced:
                track.announced = True
                if not self._seen_before(track.label, (x, y)):
                    self._ever.append((track.label, (x, y)))
                    first.append(det)
            last = track.last_published
            if last is None or now - last >= self._min_interval - 1e-9:
                track.last_published = now
                detections.append(det)
        return TrackerResult(detections, first)


# --------------------------------------------------------------------------- model loading

class Model(Protocol):
    def run(self, tensor: np.ndarray) -> np.ndarray:
        """The raw output for an input tensor [1, 3, 640, 640]."""


BACKENDS = ("onnxruntime", "opencv")


def available_backends() -> list[str]:
    """The inference backends that can be imported here, in order of preference."""
    found = {"onnxruntime": find_spec("onnxruntime"), "opencv": find_spec("cv2")}
    return [name for name in BACKENDS if found[name] is not None]


def choose_backend(requested: str, available: Collection[str]) -> str:
    """`auto` takes onnxruntime if importable, otherwise OpenCV's dnn module (D-181); a named
    backend must be available."""
    if requested not in ("auto", *BACKENDS):
        raise YoloError(f"backend must be auto, onnxruntime or opencv, got {requested!r}")
    if requested == "auto":
        for name in BACKENDS:
            if name in available:
                return name
        raise ModelError("neither onnxruntime nor OpenCV (cv2) can be imported")
    if requested not in available:
        raise ModelError(f"backend {requested!r} cannot be imported here")
    return requested


class _OnnxRuntimeModel:
    def __init__(self, path: Path) -> None:
        import onnxruntime as ort

        self._session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        self._input = self._session.get_inputs()[0].name

    def run(self, tensor: np.ndarray) -> np.ndarray:
        return self._session.run(None, {self._input: tensor})[0]


class _OpenCvModel:
    def __init__(self, path: Path) -> None:
        import cv2

        self._net = cv2.dnn.readNetFromONNX(str(path))

    def run(self, tensor: np.ndarray) -> np.ndarray:
        self._net.setInput(tensor)
        return self._net.forward()


def load_model(path: str | Path, backend: str = "auto") -> Model:
    """Load the exported YOLOv8 ONNX model with onnxruntime or, if that is not importable,
    cv2.dnn. Raises ModelError with the export command if the file is missing."""
    p = Path(path).expanduser()
    if not p.is_file():
        raise ModelError(
            f"model file {p} not found; export it once, outside ROS, with "
            f"'yolo export model=yolov8n.pt format=onnx imgsz=640 opset=12' (see docs/YOLO.md)")
    name = choose_backend(backend, available_backends())
    try:
        model: Model = _OnnxRuntimeModel(p) if name == "onnxruntime" else _OpenCvModel(p)
    except Exception as exc:  # onnxruntime and cv2 raise their own error types
        raise ModelError(f"cannot load {p} with {name}: {type(exc).__name__}: {exc}") from exc
    logger.info("loaded %s with %s", p, name)
    return model


# --------------------------------------------------------------------------- pipeline

@dataclass(frozen=True)
class Located:
    """A box of one frame and what became of it: `rejected` is "" if it was located, else
    `no_depth`, `beyond_range`, `z_range` or `outside_rooms`."""

    box: Box
    position: tuple[float, float, float] | None
    rejected: str = ""


@dataclass(frozen=True)
class FrameResult:
    detections: list[YoloDetection] = field(default_factory=list)  # to publish now
    first_confirmed: list[YoloDetection] = field(default_factory=list)
    located: list[Located] = field(default_factory=list)  # every box above the score threshold
    no_tf: bool = False  # no camera pose: nothing was run and all confirmations reset
    # diagnostics (D-186): what the model said below the threshold
    top_scores: dict[str, float] = field(default_factory=dict)  # best raw score per class
    candidates: list[Box] = field(default_factory=list)  # every box scoring at least 0.05


class YoloPipeline:
    def __init__(
        self,
        model: Model,
        graph: SceneGraph,
        vocabulary: Collection[str],
        *,
        score_threshold: float = DEFAULT_SCORE_THRESHOLD,
        nms_threshold: float = DEFAULT_NMS_THRESHOLD,
        max_range: float = DEFAULT_MAX_RANGE,
        min_z: float = DEFAULT_MIN_Z,
        max_z: float = DEFAULT_MAX_Z,
        center_fraction: float = DEFAULT_CENTER_FRACTION,
        input_size: int = DEFAULT_INPUT_SIZE,
        confirm_frames: int = DEFAULT_CONFIRM_TICKS,
        match_distance: float = DEFAULT_MATCH_DISTANCE,
        republish_hz: float = DEFAULT_REPUBLISH_HZ,
    ) -> None:
        if not 0 < score_threshold < 1 or not 0 < nms_threshold < 1:
            raise YoloError("score_threshold and nms_threshold must be between 0 and 1")
        if max_range <= 0 or not 0 < center_fraction <= 1 or min_z >= max_z:
            raise YoloError("need max_range > 0, 0 < center_fraction <= 1 and min_z < max_z")
        self._model = model
        self._graph = graph
        self._columns = class_columns(list(vocabulary))
        self.score_threshold, self.nms_threshold = score_threshold, nms_threshold
        self.max_range, self.min_z, self.max_z = max_range, min_z, max_z
        self._center_fraction = center_fraction
        self._input_size = input_size
        self.tracker = YoloTracker(
            confirm_frames=confirm_frames, match_distance=match_distance,
            republish_hz=republish_hz, room_at=graph.room_at)

    def skip_frame(self, now: float) -> FrameResult:
        """A frame that cannot be used because there is no camera pose: nothing is run and
        every confirmation resets."""
        result = self.tracker.update([], now)
        return FrameResult(result.detections, result.first_confirmed, [], no_tf=True)

    def process(
        self,
        rgb: np.ndarray | None,
        depth: np.ndarray,
        intrinsics: Intrinsics,
        cam_pose: CameraPose | None,
        now: float,
    ) -> FrameResult:
        """One frame: RGB uint8 (height, width, 3), the paired depth image in metres, the depth
        intrinsics, the camera pose in the map frame at the image time (None if TF is missing)
        and the image time in seconds. With no camera pose nothing is run: no point can be
        placed, so every confirmation resets, as in the oracle."""
        if cam_pose is None or rgb is None:
            return self.skip_frame(now)
        tensor, lb = letterbox(rgb, self._input_size)
        output = self._model.run(tensor)
        # Decode down to the diagnostic floor, then keep the boxes above the real threshold:
        # NMS only lets a higher score suppress a lower one, so this equals decoding at the
        # threshold itself.
        candidates = decode_output(output, self._columns, lb,
                                   min(self.score_threshold, DEBUG_SCORE_FLOOR),
                                   self.nms_threshold)
        boxes = [b for b in candidates if b.score >= self.score_threshold]
        rgb_size = (rgb.shape[1], rgb.shape[0])
        located: list[Located] = []
        observations: list[Observation] = []
        for box in boxes:
            d = box_depth(depth, box, rgb_size, self._center_fraction)
            if d is None:
                located.append(Located(box, None, "no_depth"))
                continue
            if d > self.max_range:
                located.append(Located(box, None, "beyond_range"))
                continue
            u, v = depth_pixel(box, rgb_size, depth.shape)
            point = cam_pose.to_map(pixel_to_camera(u, v, d, intrinsics))
            if not self.min_z <= point[2] <= self.max_z:
                located.append(Located(box, point, "z_range"))
                continue
            room = self._graph.room_at(point[0], point[1])
            if not room:
                located.append(Located(box, point, "outside_rooms"))
                continue
            located.append(Located(box, point, ""))
            observations.append(Observation(box.label, box.score, point, room))
        result = self.tracker.update(observations, now)
        return FrameResult(result.detections, result.first_confirmed, located,
                           top_scores=top_scores(output, self._columns), candidates=candidates)
