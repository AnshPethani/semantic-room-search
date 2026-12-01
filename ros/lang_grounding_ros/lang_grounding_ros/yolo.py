"""Builds the YOLO pipeline from the library and the repository's files (D-180, D-184).

Plain Python (no rclpy): imports `lang_grounding` (and numpy), so it runs in the repository's
.venv too. Relative paths are relative to the repository root, as in oracle.py (D-105).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from lang_grounding.config import REPO_ROOT
from lang_grounding.grounding_output import load_vocabulary
from lang_grounding.oracle_detector import (
    DEFAULT_CONFIRM_TICKS,
    DEFAULT_MAX_RANGE,
    DEFAULT_REPUBLISH_HZ,
)
from lang_grounding.scene_graph import load_scene_graph
from lang_grounding.yolo_detector import (
    DEFAULT_CENTER_FRACTION,
    DEFAULT_MATCH_DISTANCE,
    DEFAULT_NMS_THRESHOLD,
    DEFAULT_SCORE_THRESHOLD,
    Model,
    YoloPipeline,
    load_model,
)

DEFAULT_MODEL = REPO_ROOT / "models" / "yolov8n.onnx"
DEFAULT_SCENE_GRAPH = REPO_ROOT / "data" / "scene_graph.json"
DEFAULT_VOCABULARY = REPO_ROOT / "configs" / "vocabulary.json"


@dataclass(frozen=True)
class YoloSetup:
    pipeline: YoloPipeline
    vocabulary: tuple[str, ...]
    summary: str


def _path(value: str | Path, default: Path) -> Path:
    if value is None or str(value) == "":
        return default
    path = Path(value).expanduser()
    return path if path.is_absolute() else REPO_ROOT / path


def build_yolo(
    *,
    model_path: str = "",
    scene_graph_file: str = "",
    vocabulary_file: str = "",
    backend: str = "auto",
    score_threshold: float = DEFAULT_SCORE_THRESHOLD,
    nms_threshold: float = DEFAULT_NMS_THRESHOLD,
    max_range: float = DEFAULT_MAX_RANGE,
    match_distance: float = DEFAULT_MATCH_DISTANCE,
    confirm_frames: int = DEFAULT_CONFIRM_TICKS,
    republish_hz: float = DEFAULT_REPUBLISH_HZ,
    center_fraction: float = DEFAULT_CENTER_FRACTION,
    model: Model | None = None,
) -> YoloSetup:
    """Load the files once and return the pipeline. An empty path parameter selects the
    repository default (the model: models/yolov8n.onnx). `model` replaces loading the file (for
    tests). Setup problems (missing model, bad vocabulary, bad parameters) raise ValueError."""
    graph = load_scene_graph(_path(scene_graph_file, DEFAULT_SCENE_GRAPH))
    vocabulary = tuple(load_vocabulary(_path(vocabulary_file, DEFAULT_VOCABULARY)))
    path = _path(model_path, DEFAULT_MODEL)
    loaded = model if model is not None else load_model(path, backend)
    pipeline = YoloPipeline(
        loaded, graph, vocabulary, score_threshold=score_threshold, nms_threshold=nms_threshold,
        max_range=max_range, match_distance=match_distance, confirm_frames=confirm_frames,
        republish_hz=republish_hz, center_fraction=center_fraction)
    summary = (f"yolo detector ready: model={path.name if model is None else 'injected'} "
               f"classes={len(vocabulary)} score>={score_threshold:g} nms={nms_threshold:g} "
               f"range<={max_range:g} m confirm={confirm_frames} frames")
    return YoloSetup(pipeline, vocabulary, summary)
