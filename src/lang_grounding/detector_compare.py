"""Score the YOLO detector against the oracle (D-185). Pure Python, no ROS.

The oracle knows which objects a perfect camera would see; the YOLO detector sees the same
scene through the real camera images. Both publish confirmed detections. The evaluator collects
them into objects (`ObjectCollector`), matches YOLO objects to oracle objects of the same label
within a distance (`match_objects`), and reports per label how many oracle objects YOLO also
confirmed (recall), how many YOLO objects had no oracle object near them (false positives) and
the mean position error (`build_report`). `verdict` turns that into the go/no-go line for the
E2/E3 runs. Distances are horizontal (x and y): the oracle's z is the object's centre, YOLO's z
comes from a depth sample on its surface.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Sequence
from dataclasses import dataclass

DEFAULT_MATCH_DISTANCE = 0.5  # m, as in the task
DEFAULT_ORACLE_MERGE_DISTANCE = 0.25  # m: oracle detections of one object are the same point
DEFAULT_MIN_RECALL = 0.8
DEFAULT_MIN_PRECISION = 0.8
MIN_ORACLE_OBJECTS = 5  # fewer than this and the verdict says it rests on little


@dataclass
class TrackedObject:
    """One object as the detections of a run describe it: the running mean of their positions."""

    label: str
    x: float
    y: float
    z: float
    n: int = 1  # detections merged into it


class ObjectCollector:
    """Turns a stream of detections into distinct objects: a detection joins the object of the
    same label nearest to it within `merge_distance`, otherwise it starts a new one."""

    def __init__(self, merge_distance: float) -> None:
        if merge_distance <= 0:
            raise ValueError("merge_distance must be positive")
        self.merge_distance = merge_distance
        self._objects: list[TrackedObject] = []

    def add(self, label: str, position: Sequence[float]) -> None:
        best: TrackedObject | None = None
        best_d = self.merge_distance
        for obj in self._objects:
            if obj.label != label:
                continue
            d = math.hypot(obj.x - position[0], obj.y - position[1])
            if d <= best_d:
                best, best_d = obj, d
        if best is None:
            self._objects.append(TrackedObject(label, position[0], position[1], position[2]))
            return
        best.n += 1
        best.x += (position[0] - best.x) / best.n
        best.y += (position[1] - best.y) / best.n
        best.z += (position[2] - best.z) / best.n

    def objects(self) -> list[TrackedObject]:
        return sorted(self._objects, key=lambda o: (o.label, o.x, o.y))


@dataclass(frozen=True)
class Match:
    oracle: TrackedObject
    yolo: TrackedObject
    distance: float  # m, horizontal


def match_objects(
    oracle: Sequence[TrackedObject],
    yolo: Sequence[TrackedObject],
    max_distance: float = DEFAULT_MATCH_DISTANCE,
) -> tuple[list[Match], list[TrackedObject], list[TrackedObject]]:
    """One-to-one matching of YOLO objects to oracle objects of the same label within
    `max_distance`, nearest pairs first. Returns (matches, unmatched oracle objects, unmatched
    YOLO objects)."""
    pairs = sorted(
        (math.hypot(o.x - y.x, o.y - y.y), i, j)
        for i, o in enumerate(oracle) for j, y in enumerate(yolo) if o.label == y.label)
    used_o: set[int] = set()
    used_y: set[int] = set()
    matches: list[Match] = []
    for d, i, j in pairs:
        if d > max_distance:
            break
        if i in used_o or j in used_y:
            continue
        used_o.add(i)
        used_y.add(j)
        matches.append(Match(oracle[i], yolo[j], d))
    return (matches,
            [o for i, o in enumerate(oracle) if i not in used_o],
            [y for j, y in enumerate(yolo) if j not in used_y])


@dataclass(frozen=True)
class LabelRow:
    label: str
    oracle: int  # objects the oracle confirmed
    matched: int  # of those, objects YOLO also confirmed with the same label within the distance
    yolo: int  # objects YOLO confirmed
    false_positives: int  # of those, with no oracle object of that label within the distance
    error_sum: float = 0.0  # m, summed horizontal error of the matches

    @property
    def recall(self) -> float | None:
        return self.matched / self.oracle if self.oracle else None

    @property
    def precision(self) -> float | None:
        return self.matched / self.yolo if self.yolo else None

    @property
    def mean_error_m(self) -> float | None:
        return self.error_sum / self.matched if self.matched else None


def _total(label: str, rows: Sequence[LabelRow]) -> LabelRow:
    return LabelRow(label, sum(r.oracle for r in rows), sum(r.matched for r in rows),
                    sum(r.yolo for r in rows), sum(r.false_positives for r in rows),
                    sum(r.error_sum for r in rows))


@dataclass(frozen=True)
class Report:
    rows: tuple[LabelRow, ...]
    total: LabelRow  # every label
    covered: LabelRow  # every label except `excluded`: what the verdict is about
    excluded: tuple[str, ...]
    match_distance: float


def build_report(
    oracle: Sequence[TrackedObject],
    yolo: Sequence[TrackedObject],
    labels: Collection[str],
    *,
    match_distance: float = DEFAULT_MATCH_DISTANCE,
    exclude: Collection[str] = (),
) -> Report:
    """Per-label scores. `labels` are the classes to list (labels seen but not listed are
    ignored); `exclude` are classes that stay in the table but not in the `covered` total (the
    two classes that are still plain shapes and that YOLO cannot be expected to find, D-167)."""
    matches, _, unmatched_yolo = match_objects(oracle, yolo, match_distance)
    rows: list[LabelRow] = []
    for label in labels:
        mine = [m for m in matches if m.oracle.label == label]
        rows.append(LabelRow(
            label,
            oracle=sum(1 for o in oracle if o.label == label),
            matched=len(mine),
            yolo=sum(1 for y in yolo if y.label == label),
            false_positives=sum(1 for y in unmatched_yolo if y.label == label),
            error_sum=sum(m.distance for m in mine)))
    kept = [r for r in rows if r.label not in set(exclude)]
    return Report(tuple(rows), _total("ALL", rows), _total("COVERED", kept),
                  tuple(sorted(exclude)), match_distance)


def verdict(
    report: Report,
    *,
    min_recall: float = DEFAULT_MIN_RECALL,
    min_precision: float = DEFAULT_MIN_PRECISION,
) -> tuple[bool, str]:
    """(go, one line). GO needs recall and precision on the covered classes both at least the
    given values. It is advice for a person, not a gate (D-185)."""
    row = report.covered
    if row.oracle == 0:
        return False, "NO-GO: the oracle confirmed no objects of the covered classes"
    recall = row.recall or 0.0
    precision = row.precision
    ok = recall >= min_recall and (precision is None or precision >= min_precision)
    shown = "n/a" if precision is None else f"{precision:.2f}"
    text = (f"{'GO' if ok else 'NO-GO'}: covered-class recall {recall:.2f} "
            f"(need {min_recall:.2f}), precision {shown} (need {min_precision:.2f})")
    if row.oracle < MIN_ORACLE_OBJECTS:
        text += f"; only {row.oracle} oracle objects, so this rests on little data"
    return ok, text


def _fmt(value: float | None, digits: int = 2) -> str:
    return "-" if value is None else f"{value:.{digits}f}"


def format_report(report: Report, go_line: str | None = None) -> str:
    """A fixed-width table for the log or the report."""
    header = (f"{'label':<12}{'oracle':>7}{'matched':>8}{'recall':>8}"
              f"{'yolo':>6}{'false_pos':>10}{'err_m':>7}")
    lines = [f"YOLO vs oracle (match distance {report.match_distance:g} m, horizontal)", header]
    for row in (*report.rows, report.total, report.covered):
        lines.append(
            f"{row.label:<12}{row.oracle:>7}{row.matched:>8}{_fmt(row.recall):>8}"
            f"{row.yolo:>6}{row.false_positives:>10}{_fmt(row.mean_error_m, 3):>7}")
    if report.excluded:
        lines.append(f"COVERED leaves out: {', '.join(report.excluded)}")
    if go_line:
        lines.append(go_line)
    return "\n".join(lines)


def report_to_dict(report: Report) -> dict:
    """The report as plain data for a JSON file."""

    def row(r: LabelRow) -> dict:
        return {"label": r.label, "oracle": r.oracle, "matched": r.matched, "recall": r.recall,
                "yolo": r.yolo, "false_positives": r.false_positives,
                "precision": r.precision, "mean_error_m": r.mean_error_m}

    return {"match_distance_m": report.match_distance, "excluded": list(report.excluded),
            "labels": [row(r) for r in report.rows], "total": row(report.total),
            "covered": row(report.covered)}
