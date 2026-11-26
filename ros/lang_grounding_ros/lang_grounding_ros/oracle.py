"""Builds the oracle detector from the library and the repository's data files (D-150).

Plain Python (no rclpy): imports `lang_grounding`, so it runs in the repository's .venv too.
Relative paths are relative to the repository root (as in D-105).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from lang_grounding.config import REPO_ROOT
from lang_grounding.grounding_output import load_vocabulary
from lang_grounding.oracle_detector import (
    DEFAULT_HFOV,
    DEFAULT_MAX_RANGE,
    DEFAULT_MIN_RANGE,
    LoadedObjects,
    OracleDetector,
    load_objects,
    load_visibility,
)
from lang_grounding.scene_graph import load_scene_graph

DEFAULT_SCENE_GRAPH = REPO_ROOT / "data" / "scene_graph.json"
DEFAULT_VOCABULARY = REPO_ROOT / "configs" / "vocabulary.json"
DEFAULT_MAP = REPO_ROOT / "ros" / "house_sim" / "maps" / "house_map.yaml"


@dataclass(frozen=True)
class OracleSetup:
    detector: OracleDetector
    objects: LoadedObjects
    warnings: tuple[str, ...]  # to show at start-up
    summary: str


def _path(value: str | Path, default: Path | None = None) -> Path | None:
    if value is None or str(value) == "":
        return default
    path = Path(value).expanduser()
    return path if path.is_absolute() else REPO_ROOT / path


def build_oracle(
    *,
    objects_file: str,
    scene_graph_file: str = "",
    vocabulary_file: str = "",
    map_file: str = "",
    max_range: float = DEFAULT_MAX_RANGE,
    min_range: float = DEFAULT_MIN_RANGE,
    hfov: float = DEFAULT_HFOV,
    noise_std: float = 0.0,
    seed: int = 0,
) -> OracleSetup:
    """Load the files once and return the detector. An empty file parameter selects the
    repository default (the map: ros/house_sim/maps/house_map.yaml). A map that cannot be read
    is not fatal: visibility falls back to "same room only" and a warning is returned.
    Setup problems (objects file, scene graph, vocabulary, bad parameters) raise ValueError."""
    objects_path = _path(objects_file)
    if objects_path is None:
        raise ValueError("objects_file is required (for example data/objects_demo.json)")
    graph = load_scene_graph(_path(scene_graph_file, DEFAULT_SCENE_GRAPH))
    vocabulary = load_vocabulary(_path(vocabulary_file, DEFAULT_VOCABULARY))
    loaded = load_objects(objects_path, vocabulary)
    visibility = load_visibility(_path(map_file, DEFAULT_MAP), graph)
    detector = OracleDetector(
        loaded.objects, graph, visibility, hfov=hfov, max_range=max_range, min_range=min_range,
        noise_std=noise_std, seed=seed)
    ignored = f", ignored labels: {', '.join(loaded.ignored)}" if loaded.ignored else ""
    return OracleSetup(
        detector=detector,
        objects=loaded,
        warnings=(visibility.warning,) if visibility.warning else (),
        summary=(f"oracle detector ready: scenario={loaded.scenario or '?'} "
                 f"objects={len(loaded.objects)}{ignored} "
                 f"visibility={'map ray cast' if visibility.uses_map else 'same room only'} "
                 f"range={min_range:g}-{max_range:g} m"))
