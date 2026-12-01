"""Oracle detector core (D-150 to D-154): a perfect camera over the ground-truth object list.

Pure Python (standard library plus the scene graph loader); no ROS imports. The ROS node in
ros/lang_grounding_ros only reads TF, calls `OracleDetector.tick()` and publishes the results.

An object is detected when its centre is in the camera's field of view and range (`in_view`),
no wall is between camera and object (`VisibilityChecker`), and it has been so for
`confirm_ticks` consecutive ticks. The camera frame is body-style: x forward, y left, z up.
"""

from __future__ import annotations

import json
import logging
import math
import random
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lang_grounding.scene_graph import SceneGraph

logger = logging.getLogger(__name__)

SOURCE = "oracle"
DEFAULT_HFOV = 1.02974  # rad, the simulated camera (D-097)
DEFAULT_ASPECT = 16 / 9
DEFAULT_MAX_RANGE = 3.0  # m; agreed with Kristika for E2/E3 (D-155)
DEFAULT_MIN_RANGE = 0.3  # m
DEFAULT_CONFIRM_TICKS = 3
DEFAULT_REPUBLISH_HZ = 2.0
ROOM_BOUNDARY_TOL = 0.1  # m; a camera this close to a room boundary (doorway) is in both rooms


class ObjectsFileError(ValueError):
    """The ground-truth objects file is unusable."""


class MapError(ValueError):
    """The occupancy map files are unusable."""


# --------------------------------------------------------------------------- camera geometry

@dataclass(frozen=True)
class CameraPose:
    """Pose of the camera frame in the map frame (TF map to camera_rgb_frame).

    Position plus unit quaternion (x, y, z, w). The camera frame is body-style, not an optical
    frame: x forward, y left, z up (D-097).
    """

    x: float
    y: float
    z: float
    qx: float = 0.0
    qy: float = 0.0
    qz: float = 0.0
    qw: float = 1.0

    @classmethod
    def planar(cls, x: float, y: float, z: float, yaw: float) -> CameraPose:
        """A camera that only turns about the vertical axis (yaw in rad, 0 = facing +x)."""
        return cls(x, y, z, 0.0, 0.0, math.sin(yaw / 2), math.cos(yaw / 2))

    def _rotation(self) -> tuple[float, ...]:
        """Rotation matrix of the camera in the map frame, row by row (r00, r01, r02, r10, ...)."""
        norm = math.sqrt(self.qx**2 + self.qy**2 + self.qz**2 + self.qw**2)
        if norm == 0:
            raise ValueError("camera quaternion has zero length")
        qx, qy, qz, qw = (v / norm for v in (self.qx, self.qy, self.qz, self.qw))
        return (
            1 - 2 * (qy * qy + qz * qz), 2 * (qx * qy - qz * qw), 2 * (qx * qz + qy * qw),
            2 * (qx * qy + qz * qw), 1 - 2 * (qx * qx + qz * qz), 2 * (qy * qz - qx * qw),
            2 * (qx * qz - qy * qw), 2 * (qy * qz + qx * qw), 1 - 2 * (qx * qx + qy * qy),
        )

    def to_camera(self, point: Sequence[float]) -> tuple[float, float, float]:
        """A map-frame point expressed in the camera frame."""
        r = self._rotation()
        d0, d1, d2 = point[0] - self.x, point[1] - self.y, point[2] - self.z
        # The point is rotated by the transpose of the camera's rotation matrix.
        return (
            r[0] * d0 + r[3] * d1 + r[6] * d2,
            r[1] * d0 + r[4] * d1 + r[7] * d2,
            r[2] * d0 + r[5] * d1 + r[8] * d2,
        )

    def to_map(self, point: Sequence[float]) -> tuple[float, float, float]:
        """A camera-frame point expressed in the map frame (the inverse of `to_camera`)."""
        r = self._rotation()
        p0, p1, p2 = point[0], point[1], point[2]
        return (
            r[0] * p0 + r[1] * p1 + r[2] * p2 + self.x,
            r[3] * p0 + r[4] * p1 + r[5] * p2 + self.y,
            r[6] * p0 + r[7] * p1 + r[8] * p2 + self.z,
        )


def vertical_fov(hfov: float = DEFAULT_HFOV, aspect: float = DEFAULT_ASPECT) -> float:
    """Vertical field of view of a pinhole camera with the given horizontal one."""
    return 2 * math.atan(math.tan(hfov / 2) / aspect)


def view_angles(
    cam_pose: CameraPose, obj_xyz: Sequence[float]
) -> tuple[float, float, float] | None:
    """(azimuth, elevation, distance) of a map-frame point seen from the camera, or None if it
    is not in front of the camera (camera x <= 0). Azimuth = atan2(y, x), positive to the left
    of the image centre; elevation = atan2(z, x), positive above it."""
    x, y, z = cam_pose.to_camera(obj_xyz)
    if x <= 0:
        return None
    return math.atan2(y, x), math.atan2(z, x), math.sqrt(x * x + y * y + z * z)


def in_view(
    cam_pose: CameraPose,
    obj_xyz: Sequence[float],
    hfov: float = DEFAULT_HFOV,
    vfov: float | None = None,
    max_range: float = DEFAULT_MAX_RANGE,
    min_range: float = DEFAULT_MIN_RANGE,
) -> bool:
    """True if the object's centre is inside the camera's field of view and range."""
    vfov = vertical_fov(hfov) if vfov is None else vfov
    angles = view_angles(cam_pose, obj_xyz)
    if angles is None:
        return False
    azimuth, elevation, distance = angles
    return (abs(azimuth) <= hfov / 2 and abs(elevation) <= vfov / 2
            and min_range <= distance <= max_range)


# --------------------------------------------------------------------------- occupancy map

class OccupancyGrid:
    """A static 2D occupancy map. Cells are stored bottom-up: row 0 is the lowest y."""

    def __init__(
        self,
        width: int,
        height: int,
        resolution: float,
        origin: tuple[float, float],
        occupied: bytes | bytearray,
    ) -> None:
        if width < 1 or height < 1 or resolution <= 0 or len(occupied) != width * height:
            raise MapError("inconsistent occupancy grid dimensions")
        self.width, self.height, self.resolution = width, height, resolution
        self.origin = origin
        self._occupied = bytes(occupied)

    @classmethod
    def from_rows(
        cls, rows: Sequence[str], resolution: float, origin: tuple[float, float]
    ) -> OccupancyGrid:
        """Build a grid from text rows, top row first: '#' occupied, anything else free."""
        height, width = len(rows), len(rows[0])
        bottom_up = b"".join(
            bytes(1 if ch == "#" else 0 for ch in rows[height - 1 - r]) for r in range(height))
        return cls(width, height, resolution, origin, bottom_up)

    def cell(self, x: float, y: float) -> tuple[int, int]:
        return (math.floor((x - self.origin[0]) / self.resolution),
                math.floor((y - self.origin[1]) / self.resolution))

    def occupied_cell(self, col: int, row: int) -> bool:
        """Cells outside the map count as occupied."""
        if not (0 <= col < self.width and 0 <= row < self.height):
            return True
        return bool(self._occupied[row * self.width + col])

    def is_occupied(self, x: float, y: float) -> bool:
        return self.occupied_cell(*self.cell(x, y))

    def line_clear(self, a: Sequence[float], b: Sequence[float]) -> bool:
        """True if no occupied cell lies between points a and b (the cells containing a and b
        themselves are not tested; a point outside the map is never clear)."""
        c0, r0 = self.cell(a[0], a[1])
        c1, r1 = self.cell(b[0], b[1])
        for col, row in ((c0, r0), (c1, r1)):
            if not (0 <= col < self.width and 0 <= row < self.height):
                return False
        dx, dy = b[0] - a[0], b[1] - a[1]
        res, (ox, oy) = self.resolution, self.origin
        step_c = 1 if dx > 0 else -1
        step_r = 1 if dy > 0 else -1
        inf = math.inf
        t_max_x = (ox + (c0 + (1 if dx > 0 else 0)) * res - a[0]) / dx if dx else inf
        t_max_y = (oy + (r0 + (1 if dy > 0 else 0)) * res - a[1]) / dy if dy else inf
        t_delta_x = res / abs(dx) if dx else inf
        t_delta_y = res / abs(dy) if dy else inf
        col, row = c0, r0
        for _ in range(abs(c1 - c0) + abs(r1 - r0) + 2):
            if (col, row) == (c1, r1):
                return True
            if t_max_x < t_max_y:
                col += step_c
                t_max_x += t_delta_x
            else:
                row += step_r
                t_max_y += t_delta_y
            if (col, row) != (c1, r1) and self.occupied_cell(col, row):
                return False
        return True


def _scalar(text: str) -> Any:
    text = text.strip().strip("'\"")
    for convert in (int, float):
        try:
            return convert(text)
        except ValueError:
            continue
    return text


def _parse_map_yaml(text: str) -> dict[str, Any]:
    """The few keys of a ROS map yaml (block or flow lists); no YAML library needed."""
    values: dict[str, Any] = {}
    key: str | None = None
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("-"):
            if key is None or not isinstance(values.get(key), list):
                raise MapError("unexpected list item in the map yaml")
            values[key].append(_scalar(stripped[1:]))
            continue
        if ":" not in line:
            raise MapError(f"cannot read the map yaml line {stripped!r}")
        name, _, rest = line.partition(":")
        key, rest = name.strip(), rest.strip()
        if not rest:
            values[key] = []
        elif rest.startswith("["):
            values[key] = [_scalar(p) for p in rest.strip("[]").split(",") if p.strip()]
        else:
            values[key] = _scalar(rest)
    return values


def _read_pgm(path: Path) -> tuple[int, int, int, bytes]:
    """(width, height, maxval, pixels top row first) of a binary (P5) or ASCII (P2) PGM."""
    data = path.read_bytes()
    pos = 0

    def token() -> bytes:
        nonlocal pos
        while True:
            while pos < len(data) and data[pos:pos + 1].isspace():
                pos += 1
            if pos < len(data) and data[pos:pos + 1] == b"#":
                while pos < len(data) and data[pos:pos + 1] != b"\n":
                    pos += 1
            else:
                break
        start = pos
        while pos < len(data) and not data[pos:pos + 1].isspace():
            pos += 1
        if start == pos:
            raise MapError(f"{path}: truncated PGM header")
        return data[start:pos]

    magic = token()
    try:
        width, height, maxval = int(token()), int(token()), int(token())
    except ValueError as exc:
        raise MapError(f"{path}: bad PGM header") from exc
    if magic not in (b"P5", b"P2") or not (0 < maxval < 256) or width < 1 or height < 1:
        raise MapError(f"{path}: only 8-bit P5 and P2 PGM files are supported")
    if magic == b"P5":
        pixels = data[pos + 1:pos + 1 + width * height]
    else:
        try:
            pixels = bytes(int(token()) for _ in range(width * height))
        except ValueError as exc:
            raise MapError(f"{path}: bad PGM pixel data") from exc
    if len(pixels) != width * height:
        raise MapError(f"{path}: PGM has {len(pixels)} pixels, expected {width * height}")
    return width, height, maxval, pixels


def load_occupancy(map_yaml: str | Path) -> OccupancyGrid:
    """Load a ROS map (yaml plus the PGM it names) as an occupancy grid, as map_server reads it:
    a cell is occupied if its occupancy probability exceeds `occupied_thresh`."""
    yaml_path = Path(map_yaml)
    try:
        info = _parse_map_yaml(yaml_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise MapError(f"cannot read map yaml {yaml_path}: {exc.strerror or exc}") from exc
    try:
        image = yaml_path.parent / str(info["image"])
        resolution = float(info["resolution"])
        origin = (float(info["origin"][0]), float(info["origin"][1]))
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise MapError(f"{yaml_path}: needs image, resolution and origin") from exc
    negate = bool(info.get("negate", 0))
    occupied_thresh = float(info.get("occupied_thresh", 0.65))
    try:
        width, height, maxval, pixels = _read_pgm(image)
    except OSError as exc:
        raise MapError(f"cannot read map image {image}: {exc.strerror or exc}") from exc

    def occupied(v: int) -> int:
        probability = v / maxval if negate else (maxval - v) / maxval
        return 1 if probability > occupied_thresh else 0

    bottom_up = bytearray()
    for r in range(height):  # the image is top row first; the grid is bottom-up
        row = pixels[(height - 1 - r) * width:(height - r) * width]
        bottom_up.extend(occupied(v) for v in row)
    return OccupancyGrid(width, height, resolution, origin, bottom_up)


# --------------------------------------------------------------------------- visibility

class VisibilityChecker:
    """Do walls block the view between the camera and an object?

    With an occupancy grid the straight line between the two is tested against occupied cells.
    Without one, the fallback is "same room only" (point-in-polygon on the scene graph), and one
    clear warning is logged (and kept in `warning`). Objects and clutter are not in the static
    map, so they do not block the view.
    """

    def __init__(
        self,
        grid: OccupancyGrid | None,
        graph: SceneGraph | None = None,
        reason: str = "no map was given",
    ) -> None:
        self.grid = grid
        self.graph = graph
        self.warning: str | None = None
        if grid is None:
            if graph is None:
                raise ValueError("the same-room fallback needs the scene graph")
            self.warning = (f"no occupancy map ({reason}); visibility falls back to "
                            f"'same room only': objects in another room are never detected, "
                            f"even through an open doorway")
            logger.warning(self.warning)

    @property
    def uses_map(self) -> bool:
        return self.grid is not None

    def visible(self, cam_xy: Sequence[float], obj_xy: Sequence[float]) -> bool:
        if self.grid is not None:
            return self.grid.line_clear(cam_xy, obj_xy)
        assert self.graph is not None
        cam_rooms = self.graph.rooms_at(cam_xy[0], cam_xy[1], tol=ROOM_BOUNDARY_TOL)
        obj_rooms = self.graph.rooms_at(obj_xy[0], obj_xy[1])
        return bool(set(cam_rooms) & set(obj_rooms))


def load_visibility(map_file: str | Path | None, graph: SceneGraph) -> VisibilityChecker:
    """Ray casting on the map in `map_file`, or the same-room fallback (with a warning) if the
    map is not given, missing or unreadable."""
    if not map_file or str(map_file) == "":
        return VisibilityChecker(None, graph, "no map_file given")
    try:
        return VisibilityChecker(load_occupancy(map_file), graph)
    except MapError as exc:
        return VisibilityChecker(None, graph, str(exc))


# --------------------------------------------------------------------------- objects file

@dataclass(frozen=True)
class OracleObject:
    name: str
    label: str
    room: str
    position: tuple[float, float, float]  # map frame, centre of the object
    yaw: float = 0.0
    height: float = 0.0
    radius: float = 0.0


@dataclass(frozen=True)
class LoadedObjects:
    scenario: str
    objects: tuple[OracleObject, ...]  # only labels in the detector vocabulary
    ignored: tuple[str, ...]  # sorted labels left out, for example decor


def _number(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ObjectsFileError(f"{what} must be a finite number, got {value!r}")
    return float(value)


def load_objects(path: str | Path, vocabulary: Collection[str]) -> LoadedObjects:
    """Read data/objects_<scenario>.json (D-074) and keep the objects whose label is in the
    detector vocabulary; everything else (decor) is left out.

    Fields used: name, label, room, position ([x, y, z] of the object's centre, map frame), yaw,
    height, radius. A position with only [x, y] gets z = height / 2.
    """
    p = Path(path)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ObjectsFileError(f"cannot read {p}: {exc.strerror or exc}") from exc
    except json.JSONDecodeError as exc:
        raise ObjectsFileError(f"{p} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("objects"), list):
        raise ObjectsFileError(f'{p} must be a JSON object with an "objects" list')
    if data.get("frame", "map") != "map" or data.get("units", "m") != "m":
        raise ObjectsFileError(f'{p}: expected frame "map" and units "m"')

    kept: list[OracleObject] = []
    ignored: set[str] = set()
    names: set[str] = set()
    for i, item in enumerate(data["objects"]):
        if not isinstance(item, dict):
            raise ObjectsFileError(f"{p}: object {i} is not an object")
        name, label = item.get("name"), item.get("label")
        if not isinstance(name, str) or not name or not isinstance(label, str) or not label:
            raise ObjectsFileError(f'{p}: object {i} needs string "name" and "label"')
        if name in names:
            raise ObjectsFileError(f"{p}: duplicate object name {name!r}")
        names.add(name)
        if label not in vocabulary:  # decor and anything else the detector does not know
            ignored.add(label)
            continue
        position = item.get("position")
        if not isinstance(position, list) or len(position) not in (2, 3):
            raise ObjectsFileError(f"{p}: {name}: position must be [x, y, z] or [x, y]")
        height = _number(item.get("height", 0.0), f"{name} height")
        coords = [_number(v, f"{name} position") for v in position]
        if len(coords) == 2:
            coords.append(height / 2)
        kept.append(OracleObject(
            name=name, label=label, room=str(item.get("room", "")),
            position=(coords[0], coords[1], coords[2]),
            yaw=_number(item.get("yaw", 0.0), f"{name} yaw"), height=height,
            radius=_number(item.get("radius", 0.0), f"{name} radius")))
    return LoadedObjects(str(data.get("scenario", "")), tuple(kept), tuple(sorted(ignored)))


# --------------------------------------------------------------------------- detector

class ConfirmationFilter:
    """An object counts as confirmed after `required` consecutive ticks in sight; one tick out
    of sight resets its counter."""

    def __init__(self, required: int = DEFAULT_CONFIRM_TICKS) -> None:
        if required < 1:
            raise ValueError("required must be at least 1")
        self.required = required
        self._counts: dict[str, int] = {}

    def update(self, seen: Collection[str]) -> set[str]:
        self._counts = {name: self._counts.get(name, 0) + 1 for name in seen}
        return {name for name, count in self._counts.items() if count >= self.required}


@dataclass(frozen=True)
class OracleDetection:
    name: str
    label: str
    position: tuple[float, float, float]  # map frame (with noise, if any)
    room_id: str  # "" if outside all rooms (D-007)
    confidence: float = 1.0
    source: str = SOURCE


@dataclass(frozen=True)
class TickResult:
    detections: list[OracleDetection] = field(default_factory=list)  # to publish now
    first_confirmed: list[str] = field(default_factory=list)  # object names, first time ever
    seen: list[str] = field(default_factory=list)  # object names in view and visible this tick


class OracleDetector:
    def __init__(
        self,
        objects: Sequence[OracleObject],
        graph: SceneGraph,
        visibility: VisibilityChecker,
        *,
        hfov: float = DEFAULT_HFOV,
        aspect: float = DEFAULT_ASPECT,
        max_range: float = DEFAULT_MAX_RANGE,
        min_range: float = DEFAULT_MIN_RANGE,
        confirm_ticks: int = DEFAULT_CONFIRM_TICKS,
        republish_hz: float = DEFAULT_REPUBLISH_HZ,
        noise_std: float = 0.0,
        seed: int = 0,
    ) -> None:
        if not 0 < hfov < math.pi:
            raise ValueError("hfov must be between 0 and pi")
        if min_range < 0 or max_range <= min_range:
            raise ValueError("need 0 <= min_range < max_range")
        if republish_hz <= 0 or noise_std < 0:
            raise ValueError("republish_hz must be positive and noise_std not negative")
        self._objects = tuple(objects)
        self._graph = graph
        self._visibility = visibility
        self.hfov, self.vfov = hfov, vertical_fov(hfov, aspect)
        self.max_range, self.min_range = max_range, min_range
        self._filter = ConfirmationFilter(confirm_ticks)
        self._min_interval = 1.0 / republish_hz
        self._noise_std = noise_std
        self._rng = random.Random(seed)
        self._last_published: dict[str, float] = {}
        self._ever_confirmed: set[str] = set()

    def tick(self, cam_pose: CameraPose | None, now: float) -> TickResult:
        """One detector step. `cam_pose` is the camera pose in the map frame, or None if TF is
        not available (then nothing is in view and all confirmations reset). `now` is the
        (simulated) time in seconds, used to rate-limit re-publishing."""
        seen: list[str] = []
        if cam_pose is not None:
            cam_xy = (cam_pose.x, cam_pose.y)
            for obj in self._objects:
                if (in_view(cam_pose, obj.position, self.hfov, self.vfov,
                            self.max_range, self.min_range)
                        and self._visibility.visible(cam_xy, obj.position[:2])):
                    seen.append(obj.name)
        confirmed = self._filter.update(seen)
        for name in [n for n in self._last_published if n not in confirmed]:
            del self._last_published[name]  # leaving view: the next confirmation publishes at once

        detections: list[OracleDetection] = []
        first: list[str] = []
        for obj in self._objects:
            if obj.name not in confirmed:
                continue
            if obj.name not in self._ever_confirmed:
                self._ever_confirmed.add(obj.name)
                first.append(obj.name)
            last = self._last_published.get(obj.name)
            if last is not None and now - last < self._min_interval - 1e-9:
                continue
            self._last_published[obj.name] = now
            detections.append(self._detection(obj))
        return TickResult(detections, first, seen)

    def _detection(self, obj: OracleObject) -> OracleDetection:
        x, y, z = obj.position
        if self._noise_std > 0:
            x, y, z = (c + self._rng.gauss(0.0, self._noise_std) for c in (x, y, z))
        return OracleDetection(
            name=obj.name, label=obj.label, position=(x, y, z), room_id=self._graph.room_at(x, y))
