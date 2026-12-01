"""The search-trial loop of the task manager, without ROS (D-160 to D-166).

One trial: command -> grounding -> room order -> drive to a viewpoint -> 360 degree turn ->
detections -> approach and touch. This module holds the decisions and the bookkeeping; the ROS
node supplies a `Robot` (Nav2, TF, the /ground_command client, the touch_target.py process) and
feeds the detection inbox, the collision counter and the path length meter.

The room-order planner is Kristika's `room_order.py` (D-140 to D-144); it is passed in as
`planner` (the module) instead of being imported, so this file has no import path to arrange.
"""

from __future__ import annotations

import json
import math
import re
import threading
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

# End states (D-160) and the process exit code of each.
FOUND_TOUCHED = "found_touched"
FOUND_TOUCH_FAILED = "found_touch_failed"
NOT_FOUND = "not_found"
TIMEOUT = "timeout"
ERROR = "error"
EXIT_CODES = {FOUND_TOUCHED: 0, FOUND_TOUCH_FAILED: 0, NOT_FOUND: 0, TIMEOUT: 0, ERROR: 1}

# Results of go_to() and spin().
REACHED, FAILED, INTERRUPTED, TIMED_OUT = "reached", "failed", "interrupted", "timeout"

DEFAULT_NO_TARGET_ROOMS = ("E",)
DETECTORS = ("oracle", "yolo")  # the values of `source` in a Detection (D-005, D-150, D-180)
COLLISION_HOLD_S = 0.3  # a model that keeps touching the robot is one collision, not many


class TrialConfigError(ValueError):
    """The trial's inputs are not usable."""


# --------------------------------------------------------------------------- data

@dataclass(frozen=True)
class TrialConfig:
    command: str
    strategy: str = "ours"
    scenario: str = "demo"
    trial_id: str = ""
    seed: int = 0  # recorded only: the planner is deterministic (D-142)
    timeout_s: float = 600.0  # simulated seconds for the whole trial
    wall_timeout_s: float = 1800.0  # real seconds, so a stalled clock cannot hang the trial
    no_target_rooms: tuple[str, ...] = DEFAULT_NO_TARGET_ROOMS
    confidence_threshold: float = 0.5
    ground_timeout_s: float = 25.0
    goto_timeout_s: float = 180.0
    spin_timeout_s: float = 60.0
    search_cost_per_viewpoint: float | None = None  # None: the planner's default (D-141)
    match_max_dist: float = 0.5  # m, detection to object when identifying the touched model
    detector: str = ""  # "oracle" or "yolo": recorded in the trial record; "" = not stated
    detection_source: str = ""  # only detections with this source count; "" = any (D-187)


@dataclass(frozen=True)
class GroundResult:
    """What /ground_command returned (the fields the trial uses)."""

    success: bool
    targets: tuple[str, ...] = ()
    room_prior: Mapping[str, float] | None = None
    room_constraint: tuple[str, ...] = ()
    source: str = ""
    latency_s: float = 0.0
    model: str = ""
    error: str = ""


@dataclass(frozen=True)
class Seen:
    """A detection as the task manager receives it (semantic_msgs/Detection)."""

    label: str
    confidence: float
    position: tuple[float, float, float]
    room_id: str
    source: str
    arrival_s: float  # simulated time of arrival


@dataclass(frozen=True)
class TouchResult:
    success: bool  # the end state is found_touched only if this is true
    outcome: str  # contact, depth, gap, unseen, blocked:<model>, truth_fail, no_result, ...
    gap_m: float | None = None
    bearing_deg: float | None = None
    truth: dict[str, Any] | None = None  # Gazebo check (D-094): pass, gap_m, bearing_deg
    detail: str = ""


class Robot(Protocol):
    """What the trial needs from the robot side (implemented by the ROS node)."""

    spin_method: str

    def now(self) -> float: ...
    def pose(self) -> tuple[float, float, float] | None: ...
    def ground(self, command: str, timeout_s: float) -> GroundResult: ...
    def travel_costs(
        self, xy: tuple[float, float], rooms: Sequence[Mapping]) -> dict[str, float] | None: ...
    def go_to(self, x: float, y: float, yaw: float, *, timeout_s: float,
              interrupt: Callable[[], bool]) -> str: ...
    def spin(self, *, timeout_s: float, interrupt: Callable[[], bool]) -> str: ...
    def stop(self) -> None: ...
    def touch(self, seen: Seen, model_name: str, yaw: float) -> TouchResult: ...


# --------------------------------------------------------------------------- bookkeeping

class DetectionInbox:
    """Detections received during the trial. Thread-safe: a ROS callback adds, the trial reads.

    With `source` set, only detections of that source count; the others are only counted in
    `ignored` (a stray second detector must never leak into a trial, D-187). The default, an
    empty string, accepts every source."""

    def __init__(self, source: str = "") -> None:
        self._lock = threading.Lock()
        self._items: list[Seen] = []
        self._start = -math.inf
        self.source = source
        self.received = 0
        self.ignored = 0  # detections of another source than `source`

    def start(self, sim_time: float) -> None:
        """Begin a trial: drop everything received so far (older detections are stale)."""
        with self._lock:
            self._items.clear()
            self._start = sim_time
            self.received = 0
            self.ignored = 0

    def add(self, seen: Seen) -> None:
        with self._lock:
            if self.source and seen.source != self.source:
                self.ignored += 1
                return
            if seen.arrival_s >= self._start:
                self._items.append(seen)
                self.received += 1

    def first_qualifying(self, targets: Collection[str], threshold: float) -> Seen | None:
        """The earliest detection whose label is one of `targets` with confidence >= threshold.
        With several targets any of them counts (D-162)."""
        wanted = set(targets)
        with self._lock:
            for item in self._items:
                if item.label in wanted and item.confidence >= threshold:
                    return item
        return None


class CollisionCounter:
    """Counts collisions from /bumper contacts (D-165).

    A collision is a new contact episode with a model: it appears in the contact set after not
    having touched the robot for `hold_s`. Models in `ignored` never count: during the touch step
    the target is ignored, so the final contact with it is not a collision. A contact with the
    target before the touch step (for example while driving past it) does count.
    """

    def __init__(self, hold_s: float = COLLISION_HOLD_S) -> None:
        self._hold_s = hold_s
        self._lock = threading.Lock()
        self._last: dict[str, float] = {}
        self._ignored: set[str] = set()
        self.events: list[tuple[float, str]] = []

    def ignore(self, names: Collection[str]) -> None:
        with self._lock:
            self._ignored = set(names)

    def update(self, models: Collection[str], now: float) -> None:
        with self._lock:
            for model in models:
                last = self._last.get(model)
                new_episode = last is None or now - last > self._hold_s
                self._last[model] = now
                if new_episode and model not in self._ignored:
                    self.events.append((now, model))

    @property
    def count(self) -> int:
        with self._lock:
            return len(self.events)


# Glitch threshold of the path length meter (D-165). The node samples odometry every 0.1 s
# (simulated) and the robot's top speed is 0.26 m/s (nav2_params, D-061), so one sample step is at
# most 0.026 m. 0.5 m is about 19 such steps: it still counts a stretch of missed samples
# (about 2 s at full speed) but rejects a pose reset or jump, which has no driving behind it.
MAX_STEP_M = 0.5


class PathLengthMeter:
    """Distance travelled, summed over successive poses (wheel odometry, so it is continuous)."""

    def __init__(self, max_step: float = MAX_STEP_M) -> None:
        self._max_step = max_step  # a bigger step is a pose glitch, not driving
        self._last: tuple[float, float] | None = None
        self.length = 0.0

    def update(self, x: float, y: float) -> None:
        if self._last is not None:
            step = math.hypot(x - self._last[0], y - self._last[1])
            if step <= self._max_step:
                self.length += step
        self._last = (x, y)


# --------------------------------------------------------------------------- helpers

def room_dicts(graph: Any) -> list[dict]:
    """The scene graph's rooms as the planner wants them: id and viewpoints."""
    return [{"id": r.id, "viewpoints": [list(v) for v in (r.viewpoints or [])]}
            for r in graph.rooms]


def candidate_rooms(rooms: Sequence[Mapping], no_target_rooms: Collection[str]) -> list[Mapping]:
    """Rooms that can be searched: all except `no_target_rooms` (E holds decor only, D-161)."""
    ids = {r["id"] for r in rooms}
    unknown = set(no_target_rooms) - ids
    if unknown:
        raise TrialConfigError(f"no_target_rooms has unknown rooms {sorted(unknown)}")
    kept = [r for r in rooms if r["id"] not in set(no_target_rooms)]
    if not kept:
        raise TrialConfigError("no_target_rooms excludes every room")
    for room in kept:
        if not room["viewpoints"]:
            raise TrialConfigError(f"room {room['id']} has no viewpoints")
    return kept


def restrict_prior(prior: Mapping[str, float], room_ids: Sequence[str]) -> dict[str, float]:
    """The prior over `room_ids` only, renormalized (uniform if it has no mass there)."""
    kept = {r: float(prior[r]) for r in room_ids}
    total = sum(kept.values())
    if total <= 0:
        return {r: 1.0 / len(room_ids) for r in room_ids}
    return {r: p / total for r, p in kept.items()}


def resolve_target_name(
    label: str, position: Sequence[float], objects: Sequence[Any], max_dist: float
) -> Any | None:
    """The ground-truth object (oracle_detector.OracleObject) that a detection is of: same
    label, nearest to the detected position, within `max_dist` metres; None if there is none.
    Its Gazebo model name identifies the target in the bumper contacts of the touch step."""
    best, best_d = None, math.inf
    for obj in objects:
        if obj.label != label:
            continue
        d = math.dist(position[:2], obj.position[:2])
        if d < best_d:
            best, best_d = obj, d
    return best if best is not None and best_d <= max_dist else None


def true_room(targets: Sequence[str], objects: Sequence[Any], candidates: Collection[str]
              ) -> str | None:
    """For the oracle strategy: the candidate room that holds the first-listed target (targets
    are most likely first); with several objects of it, the first in the objects file."""
    for label in targets:
        for obj in objects:
            if obj.label == label and obj.room in candidates:
                return obj.room
    return None


_RESULT_RE = re.compile(r"RESULT\s+\S+:\s+(SUCCEEDED|FAILED)\s+\(([^)]*)\)(.*)")
_GAP_RE = re.compile(r"front-to-target gap\s+(-?\d+(?:\.\d+)?)\s*m")
_BEARING_RE = re.compile(r"bearing error\s+(-?\d+(?:\.\d+)?)\s*deg")
_TRUTH_RE = re.compile(
    r"TRUTH\s+\S+:\s+gap\s+(-?\d+(?:\.\d+)?)\s*m,\s*bearing\s+(-?\d+(?:\.\d+)?)\s*deg,"
    r"\s*(PASS|FAIL)")


def parse_touch_output(text: str, exit_code: int | None = None, truth: bool = True
                       ) -> TouchResult:
    """The result of a touch_target.py run from what it printed (its RESULT and TRUTH lines).

    Success needs the controller's SUCCEEDED and, if the Gazebo check ran and printed a verdict,
    PASS (D-094: acceptance must not rest on the controller's own estimate). Without a RESULT
    line (crash, killed) the touch failed with outcome "no_result".
    """
    result = next((m for line in text.splitlines() if (m := _RESULT_RE.search(line))), None)
    if result is None:
        return TouchResult(False, "no_result", detail=f"exit code {exit_code}")
    controller_ok = result.group(1) == "SUCCEEDED"
    outcome = result.group(2).strip()
    gap = _GAP_RE.search(result.group(3))
    bearing = _BEARING_RE.search(result.group(3))
    truth_info = None
    if truth:
        for line in text.splitlines():
            m = _TRUTH_RE.search(line)
            if m:
                truth_info = {"pass": m.group(3) == "PASS", "gap_m": float(m.group(1)),
                              "bearing_deg": float(m.group(2))}
                break
    success = controller_ok and (truth_info is None or truth_info["pass"])
    if controller_ok and truth_info is not None and not truth_info["pass"]:
        outcome = "truth_fail"
    return TouchResult(
        success, outcome, float(gap.group(1)) if gap else None,
        float(bearing.group(1)) if bearing else None, truth_info, result.group(0).strip())


def build_touch_command(
    base: Sequence[str], model_name: str, label: str, position: Sequence[float], yaw: float,
    nav_timeout_s: float, servo_timeout_s: float, truth: bool,
) -> list[str]:
    """The touch_target.py command line for a detection. --no-back-off: the trial ends at the
    touch, so the extra reversing would only add time and bumper contacts."""
    cmd = [*base, "--name", model_name, "--label", label,
           "--position", *(f"{v:.4f}" for v in position[:3]), "--yaw", f"{yaw:.4f}",
           "--nav-timeout", f"{nav_timeout_s:g}", "--touch-timeout", f"{servo_timeout_s:g}",
           "--no-back-off"]
    if truth:
        cmd.append("--truth")
    return cmd


def write_record(path: str | Path, record: Mapping[str, Any]) -> None:
    """Append one trial as a line of JSON to trials.jsonl (the directory is created)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def summary_line(record: Mapping[str, Any]) -> str:
    reason = f", reason: {record['failure_reason']}" if record.get("failure_reason") else ""
    return (f"TRIAL {record['trial_id'] or '-'} {record['strategy']}: {record['result']} in "
            f"{record['sim_time_finish_s']:.1f} s sim, rooms "
            f"{','.join(record['room_order']) or '-'}, path {record['path_length_m']:.1f} m, "
            f"collisions {record['collisions']}{reason}")


def _finite(value: float) -> float | None:
    return round(value, 3) if math.isfinite(value) else None


# --------------------------------------------------------------------------- the trial

class TrialRunner:
    def __init__(
        self,
        cfg: TrialConfig,
        rooms: Sequence[Mapping],
        robot: Robot,
        planner: Any,
        *,
        inbox: DetectionInbox,
        collisions: CollisionCounter,
        meter: PathLengthMeter,
        objects: Sequence[Any] = (),
        wall_clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if cfg.strategy not in planner.STRATEGIES:
            raise TrialConfigError(
                f"unknown strategy {cfg.strategy!r}; expected one of {tuple(planner.STRATEGIES)}")
        if not cfg.command.strip():
            raise TrialConfigError("command must not be empty")
        if cfg.timeout_s <= 0 or cfg.wall_timeout_s <= 0:
            raise TrialConfigError("timeouts must be positive")
        for name, value in (("detector", cfg.detector), ("detection_source", cfg.detection_source)):
            if value and value not in DETECTORS:
                raise TrialConfigError(
                    f"{name} must be empty or one of {DETECTORS}, got {value!r}")
        self.cfg = cfg
        self.all_rooms = list(rooms)
        self.rooms = candidate_rooms(self.all_rooms, cfg.no_target_rooms)
        self.robot, self.planner = robot, planner
        self.inbox, self.collisions, self.meter = inbox, collisions, meter
        self.objects = list(objects)
        self._wall = wall_clock
        self._visited: list[str] = []
        self._targets: tuple[str, ...] = ()
        self._t0 = 0.0
        self._wall0 = 0.0
        self._last_pose: tuple[float, float, float] = (0.0, 0.0, 0.0)
        self._have_pose = False
        self._sources: set[str] = set()

    # ---- time and detections

    def _elapsed(self) -> float:
        return self.robot.now() - self._t0

    def _timed_out(self) -> bool:
        return (self._elapsed() >= self.cfg.timeout_s
                or self._wall() - self._wall0 >= self.cfg.wall_timeout_s)

    def _hit(self) -> Seen | None:
        return self.inbox.first_qualifying(self._targets, self.cfg.confidence_threshold)

    def _interrupt(self) -> bool:
        return self._timed_out() or self._hit() is not None

    def _remaining(self) -> float:
        return max(0.0, self.cfg.timeout_s - self._elapsed())

    # ---- run

    def run(self) -> dict[str, Any]:
        """Run the trial and return its record. Never raises: a failure is the end state
        "error"."""
        cfg = self.cfg
        self._t0, self._wall0 = self.robot.now(), self._wall()
        rec: dict[str, Any] = {
            "trial_id": cfg.trial_id, "strategy": cfg.strategy, "command": cfg.command,
            "scenario": cfg.scenario, "seed": cfg.seed, "timeout_s": cfg.timeout_s,
            "no_target_rooms": list(cfg.no_target_rooms),
            "confidence_threshold": cfg.confidence_threshold,
            "detector": cfg.detector or None, "detection_source": cfg.detection_source or None,
            "started_utc": datetime.now(UTC).isoformat(timespec="seconds"),
            "sim_start_s": round(self._t0, 3), "targets": [], "targets_source": "ground_command",
            "grounding": None, "prior": None, "room_order": [], "rooms_skipped": [],
            "arrivals": {}, "decisions": [], "sim_time_first_detection_s": None,
            "detection": None, "touch": None, "spin_method": self.robot.spin_method,
            "travel_cost_source": None, "notes": [],
        }
        result, reason = ERROR, "not started"
        try:
            result, reason = self._run(rec)
        except Exception as exc:  # the loop must always end with a record
            result, reason = ERROR, f"exception: {type(exc).__name__}: {exc}"
        try:
            self.robot.stop()
        except Exception as exc:
            rec["notes"].append(f"stop failed: {type(exc).__name__}: {exc}")
        rec["result"], rec["failure_reason"] = result, reason
        rec["sim_time_finish_s"] = round(self._elapsed(), 3)
        rec["path_length_m"] = round(self.meter.length, 3)
        rec["collisions"] = self.collisions.count
        rec["collision_models"] = [m for _, m in self.collisions.events]
        rec["detections_received"] = self.inbox.received
        rec["detections_ignored"] = self.inbox.ignored  # of another source than detection_source
        rec["spin_method"] = self.robot.spin_method  # may have changed if the Nav2 spin failed
        sources = sorted(self._sources)
        rec["travel_cost_source"] = sources[0] if len(sources) == 1 else (
            "mixed" if sources else None)
        return rec

    def _run(self, rec: dict[str, Any]) -> tuple[str, str]:
        cfg, planner = self.cfg, self.planner
        self.inbox.start(self._t0)

        # 1. Grounding: every strategy asks once, so all use the same target list (D-162).
        g = self.robot.ground(cfg.command, cfg.ground_timeout_s)
        rec["grounding"] = {
            "success": g.success, "source": g.source or None, "latency_s": round(g.latency_s, 4),
            "model": g.model, "error": g.error, "room_constraint": list(g.room_constraint)}
        if not g.success or not g.targets:
            return ERROR, f"grounding_failed: {g.error or 'no targets'}"
        self._targets = tuple(g.targets)
        rec["targets"] = list(self._targets)

        # 2. Prior over the rooms that can be searched (E left out, renormalized). A failed call
        # would give the uniform prior (D-008); here it ends the trial because it has no targets.
        all_ids = [r["id"] for r in self.all_rooms]
        full = planner.planner_prior(g.success, g.room_prior, all_ids)
        ids = [r["id"] for r in self.rooms]
        prior = restrict_prior(full, ids)
        rec["prior"] = {r: round(p, 5) for r, p in prior.items()}
        params = planner.PlannerParams(
            search_cost_per_viewpoint=(cfg.search_cost_per_viewpoint
                                       or planner.DEFAULT_PARAMS.search_cost_per_viewpoint),
            sweep_order=tuple(r for r in planner.DEFAULT_PARAMS.sweep_order if r in ids))
        strategy, target_room = cfg.strategy, None
        if strategy == "oracle":
            target_room = true_room(self._targets, self.objects, ids)
            if target_room is None:
                strategy = "nearest"
                rec["notes"].append("oracle: no object of the targets in a candidate room; "
                                    "used nearest")

        # 3. Search loop: one room at a time.
        while True:
            hit = self._hit()
            if hit is not None:
                return self._touch(rec, hit)
            if self._timed_out():
                return TIMEOUT, "timeout"
            pose = self.robot.pose()
            if pose is None:
                if not self._have_pose:
                    return ERROR, "no_robot_pose"
                pose = self._last_pose
            self._have_pose, self._last_pose = True, pose
            todo = [r for r in self.rooms if r["id"] not in self._visited]
            costs, source = self._costs(pose, todo)
            room = planner.next_room(
                strategy, self.rooms, self._visited, costs, prior if strategy == "ours" else None,
                target_room, params)
            if room is None:
                return NOT_FOUND, "all_rooms_searched"
            rec["decisions"].append({
                "t_s": round(self._elapsed(), 3), "room": room, "cost_source": source,
                "travel_m": {r: _finite(c) for r, c in costs.items()}})
            rec["room_order"].append(room)
            outcome = self._search_room(rec, room, planner)
            if outcome == "timeout":
                return TIMEOUT, "timeout"
            if outcome == "detected":
                return self._touch(rec, self._hit())
            self._visited.append(room)

    def _costs(self, pose: tuple[float, float, float], todo: Sequence[Mapping]
               ) -> tuple[dict[str, float], str]:
        """c_travel per unvisited room: Nav2 path length if the robot side has it, else the
        straight line (D-141); rooms Nav2 did not answer for fall back to the straight line.
        With no room left there is nothing to cost and no source is recorded."""
        if not todo:
            return {}, "none"
        straight = self.planner.straight_line_travel(pose[:2], todo)
        try:
            nav = self.robot.travel_costs(pose[:2], todo)
        except Exception:
            nav = None
        if not nav or not any(math.isfinite(nav.get(r["id"], math.inf)) for r in todo):
            self._sources.add("straight_line")
            return straight, "straight_line"
        self._sources.add("nav2")
        return {r["id"]: nav.get(r["id"], straight[r["id"]]) for r in todo}, "nav2"

    def _search_room(self, rec: dict[str, Any], room: str, planner: Any) -> str:
        """Visit the room's viewpoints (the shortest order, D-144) and turn 360 degrees at each.
        A viewpoint that cannot be reached is skipped; if none can, the room is skipped
        (proposal, Step 3). Returns "done", "detected" or "timeout"."""
        cfg = self.cfg
        spec = next(r for r in self.rooms if r["id"] == room)
        pose = self.robot.pose() or self._last_pose
        order = planner.viewpoint_order(pose[:2], [tuple(v) for v in spec["viewpoints"]])
        reached_any = False
        for x, y in order:
            if self._timed_out():
                return "timeout"
            if self._hit() is not None:
                return "detected"
            move = self.robot.go_to(
                x, y, 0.0, timeout_s=min(cfg.goto_timeout_s, self._remaining()),
                interrupt=self._interrupt)
            if self._hit() is not None:
                return "detected"
            if self._timed_out():
                return "timeout"
            if move != REACHED:
                rec["notes"].append(f"{room}: viewpoint ({x:.2f}, {y:.2f}) {move}")
                continue
            reached_any = True
            rec["arrivals"].setdefault(room, round(self._elapsed(), 3))
            turned = self.robot.spin(
                timeout_s=min(cfg.spin_timeout_s, self._remaining()), interrupt=self._interrupt)
            if self._hit() is not None:
                return "detected"
            if self._timed_out():
                return "timeout"
            if turned != REACHED:
                rec["notes"].append(f"{room}: turn at ({x:.2f}, {y:.2f}) {turned}")
        if not reached_any:
            rec["rooms_skipped"].append(room)
        return "done"

    def _touch(self, rec: dict[str, Any], hit: Seen | None) -> tuple[str, str]:
        """A target was detected: stop and touch it with touch_target.py's logic."""
        assert hit is not None
        self.robot.stop()  # cancels the motion that was in progress
        rec["sim_time_first_detection_s"] = round(hit.arrival_s - self._t0, 3)
        rec["detection"] = {"label": hit.label, "confidence": hit.confidence,
                            "room_id": hit.room_id, "position": list(hit.position),
                            "source": hit.source}
        obj = resolve_target_name(hit.label, hit.position, self.objects, self.cfg.match_max_dist)
        if obj is None:
            rec["touch"] = {"success": False, "outcome": "no_object_match", "gap_m": None,
                            "bearing_deg": None, "truth": None,
                            "detail": "no object of that label near the detection"}
            return FOUND_TOUCH_FAILED, "touch:no_object_match"
        self.collisions.ignore({obj.name})  # the touch contact is not a collision (D-165)
        touch = self.robot.touch(hit, obj.name, obj.yaw)
        rec["touch"] = {"model": obj.name, "success": touch.success, "outcome": touch.outcome,
                        "gap_m": touch.gap_m, "bearing_deg": touch.bearing_deg,
                        "truth": touch.truth, "detail": touch.detail}
        if touch.success:
            return FOUND_TOUCHED, ""
        return FOUND_TOUCH_FAILED, f"touch:{touch.outcome}"
