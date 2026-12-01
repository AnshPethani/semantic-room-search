"""E2/E3 result lines: classification, resume, merge and the coverage table (D-192, D-194).

No ROS imports. One line of `trials.jsonl` per trial, written by the runner after the trial:
`status` is `finished` (a task outcome: the trial ran and ended in one of the task manager's end
states or a failed grounding call) or `infra_failure` (the setup failed, twice; no task outcome).
Infrastructure failures are never counted as task failures anywhere in this module.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

FINISHED = "finished"
INFRA = "infra_failure"
TASK_RESULTS = ("found_touched", "found_touch_failed", "not_found", "timeout")
GROUNDING_FAILED = "grounding_failed"


def classify(
    exit_code: int | None, record: Mapping[str, Any] | None, stderr_tail: str = ""
) -> tuple[str, str | None, str]:
    """(status, outcome, infra reason) of one attempt from the task manager's exit code and the
    trial record it wrote.

    A record with a task end state is `finished`. An `error` record is a task outcome only if
    the grounding call failed (a failed grounding call is a failed trial, D-008); any other error
    (an exception, no robot pose) and a missing record (exit code 2: TF, Nav2 or the grounding
    service were not there; or a crash) are infrastructure failures.
    """
    if record is None:
        tail = f": {stderr_tail.strip()[-300:]}" if stderr_tail.strip() else ""
        return INFRA, None, f"no trial record (task manager exit code {exit_code}){tail}"
    result = record.get("result")
    if result in TASK_RESULTS:
        return FINISHED, str(result), ""
    if result == "error":
        reason = str(record.get("failure_reason", ""))
        if reason.startswith("grounding_failed"):
            return FINISHED, GROUNDING_FAILED, ""
        return INFRA, None, f"trial error: {reason}"
    return INFRA, None, f"unknown trial result {result!r}"


# --------------------------------------------------------------------------- jsonl

def read_lines(path: str | Path) -> list[dict[str, Any]]:
    """The lines of a trials.jsonl. A missing file is empty; a half-written last line (a crash
    in the middle of a write) is skipped."""
    p = Path(path)
    if not p.is_file():
        return []
    lines: list[dict[str, Any]] = []
    for raw in p.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        try:
            item = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict) and "trial_id" in item:
            lines.append(item)
    return lines


def append_line(path: str | Path, entry: Mapping[str, Any]) -> None:
    """Append one line and flush it to disk, so a crash never loses a finished trial. If the
    file ends in a half-written line (a crash in the middle of a write), the new line starts on
    a fresh line instead of being glued to it."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    prefix = ""
    if p.is_file() and p.stat().st_size:
        with open(p, "rb") as f:
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                prefix = "\n"
    with open(p, "a", encoding="utf-8", newline="\n") as f:
        f.write(prefix + json.dumps(entry, ensure_ascii=False, allow_nan=False) + "\n")
        f.flush()
        os.fsync(f.fileno())


def finished_ids(lines: Sequence[Mapping[str, Any]]) -> set[str]:
    return {str(item["trial_id"]) for item in lines if item.get("status") == FINISHED}


def pending(
    trials: Sequence[Mapping[str, Any]], lines: Sequence[Mapping[str, Any]]
) -> list[Mapping[str, Any]]:
    """The trials still to run: all but those with a finished line. A trial that only has an
    infrastructure failure on record is tried again."""
    done = finished_ids(lines)
    return [t for t in trials if t["trial_id"] not in done]


# --------------------------------------------------------------------------- merge

@dataclass
class MergeResult:
    lines: list[dict[str, Any]] = field(default_factory=list)  # one per trial, in plan order
    duplicates: dict[str, int] = field(default_factory=dict)  # trial id -> finished lines found
    unknown: list[str] = field(default_factory=list)  # in the inputs, not in the plan
    missing: list[str] = field(default_factory=list)  # in the plan, no line at all
    infra_only: list[str] = field(default_factory=list)  # in the plan, only infrastructure failures


def merge_lines(
    plan_trials: Sequence[Mapping[str, Any]],
    sources: Sequence[tuple[str, Sequence[Mapping[str, Any]]]],
) -> MergeResult:
    """Combine the lines of several output folders. `sources` is (label, lines) per folder.

    Per trial id: the earliest finished line wins (other finished lines are reported as
    duplicates); with no finished line, the latest infrastructure failure stands in. Ids that
    are not in the plan are reported and left out; plan ids without any line are `missing`.
    """
    plan_ids = [t["trial_id"] for t in plan_trials]
    known = set(plan_ids)
    groups: dict[str, list[tuple[str, Mapping[str, Any]]]] = {}
    unknown: set[str] = set()
    for label, lines in sources:
        for item in lines:
            tid = str(item["trial_id"])
            if tid not in known:
                unknown.add(tid)
                continue
            groups.setdefault(tid, []).append((label, item))
    result = MergeResult(unknown=sorted(unknown))
    for tid in plan_ids:
        group = groups.get(tid)
        if not group:
            result.missing.append(tid)
            continue
        done = [g for g in group if g[1].get("status") == FINISHED]
        if done:
            label, chosen = min(done, key=lambda g: str(g[1].get("finished_utc", "")))
            if len(done) > 1:
                result.duplicates[tid] = len(done)
        else:
            label, chosen = max(group, key=lambda g: str(g[1].get("finished_utc", "")))
            result.infra_only.append(tid)
        result.lines.append({**chosen, "source_folder": label})
    return result


# --------------------------------------------------------------------------- coverage

def _best_status(lines: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    """One line per trial id: a finished line if there is one, else the last other line."""
    best: dict[str, Mapping[str, Any]] = {}
    for item in lines:
        tid = str(item["trial_id"])
        old = best.get(tid)
        if old is None or old.get("status") != FINISHED:  # a finished line is never replaced
            best[tid] = item
    return best


def _row(group: str, ids: Sequence[str], best: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    done = [best[i] for i in ids if i in best and best[i].get("status") == FINISHED]
    infra = [i for i in ids if i in best and best[i].get("status") != FINISHED]
    found = sum(1 for d in done if d.get("outcome") == "found_touched")
    detectors = sorted({str(best[i].get("detector") or "?") for i in ids if i in best})
    return {
        "detector": "+".join(detectors) or "-",  # more than one: lines of different detectors
        "group": group, "planned": len(ids), "finished": len(done), "infra_failure": len(infra),
        "missing": len(ids) - len(done) - len(infra), "found_touched": found,
        "task_failures": len(done) - found,  # infrastructure failures are not in here
        "success_rate": (found / len(done)) if done else None}


def coverage(plan: Mapping[str, Any], lines: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Planned against done, per E2 strategy and per E3 clutter level. Level 0 of E3 is the E2
    trials of the same strategy on the E3 placements. Success rates are over finished trials
    only: infrastructure failures are counted on their own."""
    best = _best_status(lines)
    trials = plan["trials"]
    rows = []
    for strategy in plan["config"]["e2"]["strategies"]:
        ids = [t["trial_id"] for t in trials
               if t["experiment"] == "e2" and t["strategy"] == strategy]
        rows.append(_row(f"E2 {strategy}", ids, best))
    e3 = plan["e3"]
    for level in e3["clutter_levels"]:
        if level == 0:
            ids = list(e3["level0_trial_ids"])
        else:
            ids = [t["trial_id"] for t in trials
                   if t["experiment"] == "e3" and t["clutter_count"] == level]
        rows.append(_row(f"E3 clutter {level}", ids, best))
    return rows


def format_coverage(rows: Sequence[Mapping[str, Any]]) -> str:
    head = (f"{'group':<18}{'planned':>8}{'finished':>9}{'infra':>6}{'missing':>8}"
            f"{'found':>6}{'task_fail':>10}{'success':>9}{'detector':>12}")
    out = [head]
    for r in rows:
        rate = "-" if r["success_rate"] is None else f"{r['success_rate']:.2f}"
        out.append(f"{r['group']:<18}{r['planned']:>8}{r['finished']:>9}{r['infra_failure']:>6}"
                   f"{r['missing']:>8}{r['found_touched']:>6}{r['task_failures']:>10}{rate:>9}"
                   f"{r['detector']:>12}")
    out.append("success = found_touched / finished; infrastructure failures are not task failures")
    if any("+" in str(r.get("detector", "")) for r in rows):
        out.append("WARNING: a group mixes lines of different detectors; merge one detector only")
    return "\n".join(out)
