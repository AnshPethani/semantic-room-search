"""E2/E3 analysis (D-195): classify every trial, compute the tables, figures and the summary.

    python -m lang_grounding.e23_analyze                       # the defaults below
    python -m lang_grounding.e23_analyze --input results/e2_e3/wsl/trials.jsonl \
        --out results/analysis

No ROS imports; only the standard library (the figures need matplotlib, the optional `analysis`
extra of pyproject.toml; without it the tables are still written). Everything is computed from
the trials.jsonl lines; nothing is typed in by hand.

**Success is defined before anything is computed** (docs/EXPERIMENTS.md, D-190):
  touch success = the Gazebo truth check passes AND the touched model is the planted target
  (model name `obj_<target with spaces as underscores>_<k>`).
Every trial gets exactly one class:
  found_touched_correct  the target was touched and the truth check passed (= touch success)
  touched_wrong_object   the robot went for a model that is not the planted target
  found_touch_failed     a target was detected, but the touch or the truth check failed (also a
                         touch without a Gazebo verdict: it cannot be confirmed)
  not_found              all rooms searched, nothing detected
  timeout                the trial ran out of time
  grounding_failed       the grounding call failed (a failed trial, D-008; expected: none)
  infra_failure          the setup failed (not a task outcome; left out of every rate)
"found" is reported separately: the first detection is of the planted target class.

SPL (the proposal's metric): SPL_i = S_i * l_i / max(p_i, l_i) with S_i = 1 for a
found_touched_correct trial and 0 otherwise, p_i = the trial's path_length_m and l_i = the
shortest path for the placement. The true shortest (geodesic) path is not recorded, so l_i is
the BEST OBSERVED one: the minimum path_length_m among the successful E2 trials of any strategy
on the same placement (all successful trials of the placement if it has no successful E2 trial).
"""

from __future__ import annotations

import argparse
import csv
import math
import re
import statistics
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lang_grounding.config import REPO_ROOT
from lang_grounding.e23_results import FINISHED, read_lines

DEFAULT_INPUT = REPO_ROOT / "results" / "e2_e3" / "wsl" / "trials.jsonl"
DEFAULT_MAC = REPO_ROOT / "results" / "e2_e3" / "Anshs-MacBook-Air" / "trials.jsonl"
DEFAULT_OUT = REPO_ROOT / "results" / "analysis"
DEFAULT_E1 = REPO_ROOT / "results" / "analysis" / "e1_table.csv"
CROSS_CHECK_IDS = ("e2_p01_ours", "e2_p06_sweep")
EXCLUDED_PLACEMENT = "p03"  # grounds to several targets in every trial (cup, bottle, bowl)
SMALL_N = 5  # a group with fewer trials is flagged "small n"

CORRECT = "found_touched_correct"
WRONG = "touched_wrong_object"
TOUCH_FAILED = "found_touch_failed"
NOT_FOUND = "not_found"
TIMEOUT = "timeout"
GROUNDING_FAILED = "grounding_failed"
INFRA = "infra_failure"
CLASSES = (CORRECT, WRONG, TOUCH_FAILED, NOT_FOUND, TIMEOUT, GROUNDING_FAILED, INFRA)
STRATEGY_ORDER = ("ours", "nearest", "sweep", "oracle")

# Okabe-Ito colours (colour-blind safe); the markers differ too, so the figures read in grayscale.
COLORS = {"ours": "#0072B2", "nearest": "#E69F00", "sweep": "#009E73", "oracle": "#CC79A7"}
MARKERS = {"ours": "o", "nearest": "s", "sweep": "^", "oracle": "D"}


# --------------------------------------------------------------------------- statistics

def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float] | None:
    """The Wilson score interval (95% by default) of a rate of k successes in n trials."""
    if n <= 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def _median(values: Sequence[float]) -> float | None:
    return statistics.median(values) if values else None


def _mean(values: Sequence[float]) -> float | None:
    return statistics.fmean(values) if values else None


# --------------------------------------------------------------------------- classification

def planted_model(model: str | None, target: str) -> bool:
    """Is `model` (a Gazebo model name) an instance of the planted target class?"""
    if not model:
        return False
    pattern = rf"obj_{re.escape(target.replace(' ', '_'))}_\d+"
    return re.fullmatch(pattern, model) is not None


def classify_line(line: Mapping[str, Any]) -> dict[str, Any]:
    """One analysis row from a trials.jsonl line: its class and the numbers the tables use."""
    plan = line.get("plan") or {}
    rec = line.get("record") or {}
    target = str(plan.get("target", ""))
    detection = rec.get("detection") or {}
    touch = rec.get("touch") or {}
    truth = touch.get("truth") or {}
    model = touch.get("model")
    outcome = line.get("outcome")
    found = bool(detection) and detection.get("label") == target
    wrong = bool(model) and not planted_model(model, target)
    truth_ok = truth.get("pass") is True

    if line.get("status") != FINISHED:
        cls = INFRA
    elif outcome == GROUNDING_FAILED:
        cls = GROUNDING_FAILED
    elif outcome == "timeout":
        cls = TIMEOUT
    elif outcome == "not_found":
        cls = NOT_FOUND
    elif wrong:
        cls = WRONG
    elif outcome == "found_touched" and truth_ok and planted_model(model, target):
        cls = CORRECT
    else:
        cls = TOUCH_FAILED
    live = cls != INFRA and bool(rec)
    targets = rec.get("targets") or []
    arrivals = rec.get("arrivals") or {}
    return {
        "trial_id": line.get("trial_id"),
        "experiment": plan.get("experiment", line.get("experiment")),
        "placement": plan.get("placement"), "strategy": plan.get("strategy"),
        "clutter": plan.get("clutter_count", 0), "seed": plan.get("clutter_seed"),
        "target": target, "room": plan.get("room"), "plausible": bool(plan.get("plausible")),
        "cls": cls, "outcome": outcome, "found": found and cls != INFRA,
        "touch_success": cls == CORRECT,
        "t_detect": rec.get("sim_time_first_detection_s") if live else None,
        "t_finish": rec.get("sim_time_finish_s") if live else None,
        "path": rec.get("path_length_m") if live else None,
        "rooms": len(arrivals) if live else None,
        "collisions": rec.get("collisions") if live else None,
        "n_targets": len(targets) if live else None, "targets": list(targets),
        "touched_model": model, "touched_nontarget": wrong and cls != INFRA,
        "touch_outcome": touch.get("outcome"), "gap_m": truth.get("gap_m"),
        "bearing_deg": truth.get("bearing_deg"), "truth_pass": truth.get("pass"),
        "truth_missing": bool(touch) and not truth,
        "failure_reason": line.get("failure_reason") or line.get("infra_reason") or "",
        "room_order": list(rec.get("room_order") or []), "arrived": list(arrivals),
        "attempts": len(line.get("attempts") or []), "wall_s": line.get("wall_s"),
        "grounding_source": line.get("grounding_source"),
        "grounding_mode": line.get("grounding_mode"), "detector": line.get("detector"),
        "record_has_detector": "detector" in rec,
        "detections_ignored": rec.get("detections_ignored"), "machine": line.get("machine"),
        "spl": None, "shortest": None,  # filled in by add_spl (needs all the rows)
    }


def build_rows(lines: Sequence[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """One row per trial id (a finished line is preferred over any other; the number of extra
    lines dropped is returned) in plan order of first appearance."""
    best: dict[str, Mapping[str, Any]] = {}
    extra = 0
    for item in lines:
        tid = str(item["trial_id"])
        if tid in best:
            extra += 1
            if best[tid].get("status") != FINISHED and item.get("status") == FINISHED:
                best[tid] = item
        else:
            best[tid] = item
    rows = [classify_line(item) for item in best.values()]
    add_spl(rows)
    return rows, extra


def add_spl(rows: Sequence[dict[str, Any]]) -> None:
    """Add `shortest` (l_i, the best observed shortest path of the placement) and `spl` to every
    row. A trial that is not found_touched_correct scores 0; a success scores l / max(p, l).
    Infrastructure failures have no SPL. l is the minimum path_length_m among the successful E2
    trials of the placement (any strategy), or among all its successful trials if none of the E2
    trials succeeded. The true geodesic is not recorded: this is a best-observed reference."""
    best_e2: dict[str, float] = {}
    best_all: dict[str, float] = {}
    for r in rows:
        if r["touch_success"] and r["path"] is not None:
            place = r["placement"]
            best_all[place] = min(best_all.get(place, math.inf), r["path"])
            if r["experiment"] == "e2":
                best_e2[place] = min(best_e2.get(place, math.inf), r["path"])
    for r in rows:
        if r["cls"] == INFRA or r["path"] is None:
            continue
        shortest = best_e2.get(r["placement"], best_all.get(r["placement"]))
        r["shortest"] = shortest
        if not r["touch_success"]:
            r["spl"] = 0.0
        elif shortest is not None:
            denominator = max(r["path"], shortest)
            r["spl"] = shortest / denominator if denominator > 0 else 1.0


# --------------------------------------------------------------------------- summaries

def summarize(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Counts, rates with Wilson intervals, and medians and means of the measured quantities
    over a group of rows. Infrastructure failures are left out of n (and counted in `infra`)."""
    live = [r for r in rows if r["cls"] != INFRA]
    n = len(live)
    out: dict[str, Any] = {"n": n, "infra": len(rows) - n}
    for name, key in (("found", "found"), ("touch", "touch_success")):
        k = sum(1 for r in live if r[key])
        ci = wilson(k, n)
        rate = k / n if n else None
        out.update({
            f"{name}_k": k, f"{name}_rate": rate,
            f"{name}_lo": ci[0] if ci else None, f"{name}_hi": ci[1] if ci else None,
            name: f"{k}/{n}",
            f"{name}_ci": (f"{rate * 100:.0f}% ({ci[0] * 100:.0f}–{ci[1] * 100:.0f}%)"
                           if ci and rate is not None else "–")})
    for name in ("t_detect", "t_finish", "path", "rooms", "collisions"):
        vals = [r[name] for r in live if r[name] is not None]
        out[f"{name}_n"] = len(vals)
        out[f"{name}_median"] = _median(vals)
        out[f"{name}_mean"] = _mean(vals)
    out["collisions_total"] = sum(r["collisions"] or 0 for r in live)
    out["spl_mean"] = _mean([r["spl"] for r in live if r["spl"] is not None])
    return out


@dataclass
class Table:
    name: str  # file name without extension
    title: str
    columns: list[str]  # the CSV columns
    rows: list[dict[str, Any]]
    md_columns: list[str] = field(default_factory=list)  # the columns of the markdown table
    headers: dict[str, str] = field(default_factory=dict)
    note: str = ""

    def md(self) -> list[str]:
        cols = self.md_columns or self.columns
        lines = [f"### {self.title}", ""]
        if self.note:
            lines += [self.note, ""]
        if not self.rows:
            return [*lines, "(no rows)", ""]
        lines.append("| " + " | ".join(self.headers.get(c, c) for c in cols) + " |")
        lines.append("|" + "|".join("---" for _ in cols) + "|")
        for row in self.rows:
            lines.append("| " + " | ".join(_cell(row.get(c)) for c in cols) + " |")
        return [*lines, ""]


def _cell(value: Any) -> str:
    if value is None or value == "":
        return "–"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.1f}" if abs(value) >= 10 else f"{value:.2f}"
    return str(value).replace("|", "/")


def write_csv(path: Path, table: Table) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(table.columns)
        for row in table.rows:
            writer.writerow(["" if row.get(c) is None else row.get(c) for c in table.columns])


STAT_COLUMNS = [
    "n", "infra", "found_k", "found_rate", "found_lo", "found_hi", "touch_k", "touch_rate",
    "touch_lo", "touch_hi", "t_detect_n", "t_detect_median", "t_detect_mean", "t_finish_median",
    "t_finish_mean", "path_median", "path_mean", "rooms_median", "rooms_mean",
    "collisions_median", "collisions_mean", "collisions_total"]
STAT_MD = ["n", "found", "found_ci", "touch", "touch_ci", "t_detect_median", "t_detect_mean",
           "t_finish_median", "t_finish_mean", "path_median", "path_mean", "rooms_median",
           "collisions_mean"]
HEADERS = {
    "found": "found", "found_ci": "found, 95% CI", "touch": "touch success",
    "touch_ci": "touch success, 95% CI", "t_detect_median": "t detect, median (s)",
    "t_detect_mean": "t detect, mean (s)", "t_finish_median": "t finish, median (s)",
    "t_finish_mean": "t finish, mean (s)", "path_median": "path, median (m)",
    "path_mean": "path, mean (m)", "rooms_median": "rooms visited, median",
    "collisions_mean": "collisions, mean", "set": "trials", "plausible": "plausible"}


def _strategies(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    seen = {r["strategy"] for r in rows}
    return [s for s in STRATEGY_ORDER if s in seen] + sorted(seen - set(STRATEGY_ORDER))


def _sets(rows: Sequence[dict[str, Any]], exclude: str) -> list[tuple[str, list[dict[str, Any]]]]:
    kept = [r for r in rows if r["placement"] != exclude]
    return [("all", list(rows)), (f"excl {exclude}", kept)]


# --------------------------------------------------------------------------- the tables

def table_e2_by_strategy(rows, exclude: str) -> Table:
    e2 = [r for r in rows if r["experiment"] == "e2"]
    out = []
    for set_name, subset in _sets(e2, exclude):
        for s in _strategies(e2):
            out.append({"set": set_name, "strategy": s,
                        **summarize([r for r in subset if r["strategy"] == s])})
    return Table(
        "e2_by_strategy", "Table 1: E2 by strategy (all placements, and without " + exclude + ")",
        ["set", "strategy", *STAT_COLUMNS], out, ["set", "strategy", *STAT_MD], HEADERS,
        "Touch success = Gazebo truth check passes and the planted target was touched. Times are "
        "simulated seconds. t detect is over the trials that detected the target.")


def table_e2_plausibility(rows) -> Table:
    e2 = [r for r in rows if r["experiment"] == "e2"]
    out = []
    for s in _strategies(e2):
        for plausible in (True, False):
            group = [r for r in e2 if r["strategy"] == s and r["plausible"] == plausible]
            stats = summarize(group)
            out.append({"strategy": s, "placements": "plausible" if plausible else "implausible",
                        **stats, "flag": "small n" if stats["n"] < SMALL_N else ""})
    cols = ["strategy", "placements", "n", "found_k", "touch_k", "t_finish_median",
            "path_median", "collisions_total", "flag"]
    return Table(
        "e2_plausibility", "Table 2: E2 plausible against implausible placements, per strategy",
        cols, out, ["strategy", "placements", "n", "found", "touch", "t_finish_median",
                    "path_median", "flag"], HEADERS,
        f"Groups with fewer than {SMALL_N} trials are flagged: read these as single cases.")


def table_paired(rows, key: str, name: str, title: str, exclude: str) -> Table:
    e2 = [r for r in rows if r["experiment"] == "e2"]
    strategies = _strategies(e2)
    out = []
    for set_name, subset in _sets(e2, exclude):
        placements = sorted({r["placement"] for r in subset})
        for p in placements:
            mine = [r for r in subset if r["placement"] == p]
            first = mine[0]
            row = {"set": set_name, "placement": p, "target": first["target"],
                   "room": first["room"], "plausible": first["plausible"]}
            for s in strategies:
                match = next((r for r in mine if r["strategy"] == s), None)
                row[s] = match[key] if match else None
            out.append(row)
        for label, fn in (("median", _median), ("mean", _mean)):
            row = {"set": set_name, "placement": label, "target": "", "room": "",
                   "plausible": None}
            for s in strategies:
                vals = [r[s] for r in out if r["set"] == set_name and r["placement"] in placements
                        and r.get(s) is not None]
                row[s] = fn(vals)
            out.append(row)
    cols = ["set", "placement", "target", "room", "plausible", *strategies]
    return Table(name, title, cols, out, cols, HEADERS,
                 "One row per placement: the same world under every strategy. The median and mean "
                 "rows are over the placements of that set.")


def e3_groups(rows) -> dict[str, Any] | None:
    """The E3 trials by clutter level; level 0 is the E2 trials of the E3 strategy on the E3
    placements (reused, not run again)."""
    e3 = [r for r in rows if r["experiment"] == "e3"]
    if not e3:
        return None
    strategy = Counter(r["strategy"] for r in e3).most_common(1)[0][0]
    placements = {r["placement"] for r in e3}
    levels = {0: [r for r in rows if r["experiment"] == "e2" and r["strategy"] == strategy
                  and r["placement"] in placements]}
    for level in sorted({r["clutter"] for r in e3}):
        levels[level] = [r for r in e3 if r["clutter"] == level]
    return {"strategy": strategy, "placements": sorted(placements), "levels": levels}


def tables_e3(rows, exclude: str) -> list[Table]:
    groups = e3_groups(rows)
    if groups is None:
        return []
    by_level, by_seed, by_place = [], [], []
    for set_name in ("all", f"excl {exclude}"):
        keep = (lambda r: True) if set_name == "all" else (lambda r: r["placement"] != exclude)
        for level, members in groups["levels"].items():
            members = [r for r in members if keep(r)]
            by_level.append({"set": set_name, "clutter": level, **summarize(members)})
            for seed in sorted({r["seed"] for r in members}, key=lambda x: (x is None, x)):
                sub = [r for r in members if r["seed"] == seed]
                by_seed.append({"set": set_name, "clutter": level,
                                "seed": "-" if seed is None else seed, **summarize(sub)})
            for p in sorted({r["placement"] for r in members}):
                sub = [r for r in members if r["placement"] == p]
                by_place.append({"set": set_name, "clutter": level, "placement": p,
                                 "target": sub[0]["target"], **summarize(sub)})
    note = (f"Strategy {groups['strategy']} on placements {', '.join(groups['placements'])}. "
            "Clutter 0 is the E2 trials of the same strategy and placements, not run again.")
    md = ["set", "clutter", *STAT_MD]
    return [
        Table("e3_by_level", "Table 4: E3 by clutter level", ["set", "clutter", *STAT_COLUMNS],
              by_level, md, HEADERS, note),
        Table("e3_by_seed", "Table 4b: E3 by clutter level and clutter seed",
              ["set", "clutter", "seed", *STAT_COLUMNS], by_seed,
              ["set", "clutter", "seed", *STAT_MD[:5], "t_finish_median", "path_median",
               "collisions_mean"], HEADERS, "Clutter 0 has no seed."),
        Table("e3_by_placement", "Table 4c: E3 by clutter level and placement",
              ["set", "clutter", "placement", "target", *STAT_COLUMNS], by_place,
              ["set", "clutter", "placement", "target", "n", "found", "touch",
               "t_finish_median", "path_median", "collisions_mean"], HEADERS),
    ]


def table_failures(rows) -> Table:
    out = []
    for r in rows:
        if r["cls"] == CORRECT:
            continue
        out.append({
            "trial_id": r["trial_id"], "class": r["cls"], "strategy": r["strategy"],
            "target": r["target"], "room": r["room"], "plausible": r["plausible"],
            "reason": r["failure_reason"], "touch_outcome": r["touch_outcome"],
            "gap_m": r["gap_m"], "bearing_deg": r["bearing_deg"], "collisions": r["collisions"],
            "rooms_searched": ">".join(r["room_order"]), "rooms_reached": ",".join(r["arrived"])})
    cols = ["trial_id", "class", "strategy", "target", "room", "plausible", "reason",
            "touch_outcome", "gap_m", "bearing_deg", "collisions", "rooms_searched",
            "rooms_reached"]
    return Table("failures", "Table 5: every trial that is not found_touched_correct", cols, out,
                 cols, {"gap_m": "truth gap (m)", "bearing_deg": "truth bearing (deg)"},
                 "" if out else "Every trial was found_touched_correct.")


def table_run_quality(rows, extra_lines: int) -> Table:
    live = [r for r in rows if r["cls"] != INFRA]
    walls = [r["wall_s"] for r in rows if r["wall_s"] is not None]
    longest = max(rows, key=lambda r: r["wall_s"] or 0, default=None)
    items: list[tuple[str, Any]] = [
        ("trials (one row per trial id)", len(rows)),
        ("extra lines for the same trial id (dropped)", extra_lines),
        ("finished (a task outcome)", len(live)),
        ("infrastructure failures", len(rows) - len(live)),
        ("trials with more than one attempt", sum(1 for r in rows if r["attempts"] > 1)),
        ("trials with detections_ignored > 0", sum(1 for r in rows if r["detections_ignored"])),
        ("trials whose record has no detector field (older code)",
         sum(1 for r in live if not r["record_has_detector"])),
        ("touches without a Gazebo verdict", sum(1 for r in rows if r["truth_missing"])),
        ("wall time per trial, median (s)", _median(walls)),
        ("wall time per trial, max (s)", max(walls) if walls else None),
        ("wall time per trial, longest trial", longest["trial_id"] if longest else None),
        ("wall time of all trials (hours)", sum(walls) / 3600 if walls else None),
    ]
    for label, key in (("grounding source", "grounding_source"),
                       ("grounding mode", "grounding_mode"),
                       ("detector", "detector"), ("machine", "machine")):
        counts = Counter(str(r[key]) for r in rows)
        items.append((label, ", ".join(f"{k}: {v}" for k, v in sorted(counts.items()))))
    classes = Counter(r["cls"] for r in rows)
    items.append(("classes", ", ".join(f"{c}: {classes[c]}" for c in CLASSES if classes[c])))
    out = [{"item": k, "value": v} for k, v in items]
    return Table("run_quality", "Table 6: run quality", ["item", "value"], out)


def table_classes(rows) -> Table:
    cols = ["trial_id", "experiment", "placement", "strategy", "clutter", "seed", "target", "room",
            "plausible", "cls", "found", "touch_success", "t_detect", "t_finish", "path", "rooms",
            "collisions", "n_targets", "touched_model", "touch_outcome", "gap_m", "bearing_deg"]
    return Table("trial_classes", "Every trial, classified", cols, list(rows), cols,
                 {"cls": "class", "touch_success": "touch success"})


def table_cross_machine(rows, mac_lines, ids: Sequence[str] = CROSS_CHECK_IDS) -> Table:
    """The two trials that ran on both machines, side by side (a reproducibility check, not
    a second sample: different machines, one trial each)."""
    mac_rows, _ = build_rows(mac_lines)
    out = []
    for tid in ids:
        a = next((r for r in rows if r["trial_id"] == tid), None)
        b = next((r for r in mac_rows if r["trial_id"] == tid), None)
        for label, r in (("wsl", a), ("mac", b)):
            if r is None:
                out.append({"trial_id": tid, "machine": label, "class": "missing"})
                continue
            out.append({"trial_id": tid, "machine": label, "class": r["cls"], "found": r["found"],
                        "t_detect": r["t_detect"], "t_finish": r["t_finish"], "path": r["path"],
                        "collisions": r["collisions"], "wall_s": r["wall_s"],
                        "path_diff_m": (b["path"] - a["path"]) if (
                            label == "mac" and a and b and a["path"] is not None
                            and b["path"] is not None) else None})
    cols = ["trial_id", "machine", "class", "found", "t_detect", "t_finish", "path",
            "collisions", "wall_s", "path_diff_m"]
    return Table("cross_machine", "Cross-machine check (Mac against WSL, one trial each)", cols,
                 out, cols, {"t_detect": "t detect (s)", "t_finish": "t finish (s)",
                             "path": "path (m)", "wall_s": "wall (s)",
                             "path_diff_m": "path, mac minus wsl (m)"})


# --------------------------------------------------------------------------- SPL and the goals

SPL_NOTE = (
    "SPL_i = S_i · l_i / max(p_i, l_i): S_i = 1 for a found_touched_correct trial and 0 "
    "otherwise, p_i = the trial's path length, l_i = the shortest path of the placement. The true "
    "shortest (geodesic) path is not recorded, so l_i is the best observed one: the minimum path "
    "length among the successful E2 trials of any strategy on the same placement. A failed trial "
    "scores 0, so the mean is over all trials of the group (infrastructure failures excluded).")


def table_spl(rows, exclude: str) -> Table:
    """Mean SPL per E2 strategy (all placements, plausible only, implausible only, and without
    the excluded placement) and per E3 clutter level."""
    e2 = [r for r in rows if r["experiment"] == "e2" and r["cls"] != INFRA]
    out: list[dict[str, Any]] = []

    def add(experiment: str, set_name: str, group: str, members: Sequence[dict[str, Any]]) -> None:
        vals = [r["spl"] for r in members if r["spl"] is not None]
        out.append({"experiment": experiment, "set": set_name, "group": group,
                    "n": len(members), "successes": sum(1 for r in members if r["touch_success"]),
                    "spl_mean": _mean(vals)})

    e2_sets = (("all placements", e2), ("plausible only", [r for r in e2 if r["plausible"]]),
               ("implausible only", [r for r in e2 if not r["plausible"]]),
               (f"excl {exclude}", [r for r in e2 if r["placement"] != exclude]))
    for set_name, subset in e2_sets:
        for s in _strategies(e2):
            add("E2", set_name, s, [r for r in subset if r["strategy"] == s])
    groups = e3_groups(rows)
    if groups:
        for set_name in ("all", f"excl {exclude}"):
            for level, members in groups["levels"].items():
                kept = [r for r in members if r["cls"] != INFRA
                        and (set_name == "all" or r["placement"] != exclude)]
                add("E3", set_name, f"clutter {level}", kept)
    cols = ["experiment", "set", "group", "n", "successes", "spl_mean"]
    return Table("spl", "Table 7: mean SPL (success weighted by path length)", cols, out, cols,
                 {"spl_mean": "mean SPL", "set": "trials", "group": "strategy / clutter"},
                 SPL_NOTE)


def table_spl_shortest(rows) -> Table:
    """The reference path l_i of every placement and the trial it comes from."""
    out = []
    for p in sorted({r["placement"] for r in rows if r["experiment"] == "e2"}):
        mine = [r for r in rows if r["placement"] == p and r["touch_success"]
                and r["path"] is not None]
        e2_wins = [r for r in mine if r["experiment"] == "e2"]
        pool = e2_wins or mine
        best = min(pool, key=lambda r: r["path"], default=None)
        first = next(r for r in rows if r["placement"] == p)
        out.append({"placement": p, "target": first["target"], "room": first["room"],
                    "plausible": first["plausible"],
                    "shortest_m": best["path"] if best else None,
                    "best_trial": best["trial_id"] if best else None,
                    "successful_e2_trials": len(e2_wins)})
    cols = ["placement", "target", "room", "plausible", "shortest_m", "best_trial",
            "successful_e2_trials"]
    return Table("spl_shortest", "Table 7b: the best observed shortest path per placement",
                 cols, out, cols, {"shortest_m": "shortest observed (m)"},
                 "No successful trial on a placement: no reference path, and every SPL there is 0.")


def load_e1(path: Path) -> dict[str, dict[str, float | None]]:
    """The overall rows of results/analysis/e1_table.csv by method (numbers as floats, percent
    values as written there); empty if the file is missing."""
    if not Path(path).is_file():
        return {}
    out: dict[str, dict[str, float | None]] = {}
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row.get("scope") != "overall":
                continue
            numbers: dict[str, float | None] = {}
            for key, value in row.items():
                if key in ("scope", "method", "run", "model"):
                    continue
                try:
                    numbers[key] = float(value)
                except (TypeError, ValueError):
                    numbers[key] = None
            out[row["method"]] = numbers
    return out


def _pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def table_proposal_goals(rows, e1: Mapping[str, Mapping[str, float | None]], exclude: str) -> Table:
    """One row per goal of the proposal's Table 1, computed from the trials and from the E1
    table. The status is `met`, `not met` or `partly met (reason)`; `not assessed` only when the
    input needed for the goal is missing."""
    live = [r for r in rows if r["cls"] != INFRA]
    e2 = [r for r in live if r["experiment"] == "e2"]
    goals: list[dict[str, str]] = []

    def add(goal: str, measured: str, status: str) -> None:
        goals.append({"goal": goal, "measured": measured, "status": status})

    def verdict(passed: Sequence[str], failed: Sequence[str], why: str) -> str:
        if not failed:
            return "met"
        if not passed:
            return "not met"
        return f"partly met ({why})"

    # 1. grounding accuracy (E1)
    goal = "Grounding: top-1 >= 80% and top-2 >= 90% (E1, n = 39)"
    if "gemini_full" in e1:
        parts = []
        for m in ("gemini_full", "gemini_names_only", "keyword", "uniform", "ollama_full",
                  "ollama_names_only"):
            if m in e1 and e1[m]["top1_pct"] is not None and e1[m]["top2_pct"] is not None:
                ok = e1[m]["top1_pct"] >= 80 and e1[m]["top2_pct"] >= 90
                parts.append(f"{m} {e1[m]['top1_pct']:.1f}% / {e1[m]['top2_pct']:.1f}% "
                             f"({'met' if ok else 'not met'})")
        main = e1["gemini_full"]
        main_ok = (main.get("top1_pct") or 0) >= 80 and (main.get("top2_pct") or 0) >= 90
        add(goal, "top-1 / top-2, gemini_full is the method of the system: " + "; ".join(parts),
            "met" if main_ok else "not met")
    else:
        add(goal, "results/analysis/e1_table.csv not found", "not assessed (no E1 data)")

    # 2. success >= 85% over >= 30 trials per method
    per = {s: (len([r for r in live if r["strategy"] == s]),
               sum(1 for r in live if r["strategy"] == s and r["touch_success"]))
           for s in _strategies(live)}
    few = [s for s, (n, _) in per.items() if n < 30]
    low = [s for s, (n, k) in per.items() if n and k / n < 0.85]
    good = [s for s in per if s not in few and s not in low]
    parts = [f"{s}: {k}/{n} = {_pct(k / n) if n else '–'}" for s, (n, k) in per.items()]
    measured = "touch success over all trials of the method: " + "; ".join(parts)
    measured += ("; fewer than 30 trials: " + ", ".join(f"{s} ({per[s][0]})" for s in few)
                 if few else "; every method has at least 30 trials")
    reasons = []
    for s in per:
        if s in good:
            continue
        why = []
        if s in few:
            why.append(f"{per[s][0]} trials, fewer than 30")
        if s in low:
            why.append(f"success {_pct(per[s][1] / per[s][0])}, below 85%")
        reasons.append(f"{s}: " + ", ".join(why))
    add("Success >= 85% over >= 30 trials per method", measured,
        verdict(good, [s for s in per if s not in good],
                f"{', '.join(good)} meet it; " + "; ".join(reasons)))

    # 3. SPL: ours greater than nearest and sweep
    def spl_of(subset, s):
        return _mean([r["spl"] for r in subset if r["strategy"] == s and r["spl"] is not None])

    sets = (("all placements", e2), ("plausible only", [r for r in e2 if r["plausible"]]),
            (f"excl {exclude}", [r for r in e2 if r["placement"] != exclude]))
    parts = []
    for name, subset in sets:
        shown = [f"{s} {spl_of(subset, s):.3f}" for s in _strategies(e2)
                 if spl_of(subset, s) is not None]
        parts.append(f"{name}: " + ", ".join(shown))
    a, b, c = (spl_of(e2, s) for s in ("ours", "nearest", "sweep"))
    goal = "SPL: ours greater than nearest and sweep (E2, mean SPL, best-observed shortest path)"
    if None in (a, b, c):
        add(goal, "; ".join(parts), "not assessed (a strategy has no trials)")
    else:
        beats = [name for name, value in (("nearest", b), ("sweep", c)) if a > value]
        loses = [name for name in ("nearest", "sweep") if name not in beats]
        add(goal, "mean SPL, " + "; ".join(parts),
            verdict(beats, loses, f"ours is higher than {', '.join(beats)} only"))

    # 4. path length and time to find at least 30% lower than sweep on plausible placements
    plaus_rows = [r for r in e2 if r["plausible"]]

    def values(s: str, key: str) -> list[float]:
        return [r[key] for r in plaus_rows if r["strategy"] == s and r[key] is not None]

    checks = []
    for label, key, fn in (("path median", "path", _median), ("path mean", "path", _mean),
                           ("time to find median", "t_detect", _median),
                           ("time to find mean", "t_detect", _mean)):
        ours_v, sweep_v = fn(values("ours", key)), fn(values("sweep", key))
        if ours_v is not None and sweep_v:
            checks.append((label, ours_v, sweep_v, (sweep_v - ours_v) / sweep_v))
    goal = ("Path length and time to find at least 30% lower than sweep, plausible placements "
            "(time to find = sim time to the first detection)")
    if checks:
        measured = (f"{len({r['placement'] for r in plaus_rows})} plausible placements; "
                    + "; ".join(f"{label}: ours {o:.1f}, sweep {s:.1f}, {red * 100:.0f}% lower"
                                for label, o, s, red in checks))
        passed = [x[0] for x in checks if x[3] >= 0.30]
        failed = [x[0] for x in checks if x[3] < 0.30]
        add(goal, measured, verdict(passed, failed,
                                    f"30% reached for {', '.join(passed)}; not for "
                                    f"{', '.join(failed)}"))
    else:
        add(goal, "no plausible E2 trials of ours and sweep", "not assessed (no trials)")

    # 5. collisions in E3 clutter 5
    clutter5 = [r for r in live if r["experiment"] == "e3" and r["clutter"] == 5]
    goal = "Collisions: share of E3 clutter-5 trials with any collision <= 5%"
    if clutter5:
        hit = sum(1 for r in clutter5 if (r["collisions"] or 0) > 0)
        add(goal, f"{hit} of {len(clutter5)} trials ({_pct(hit / len(clutter5))})",
            "met" if hit / len(clutter5) <= 0.05 else "not met")
    else:
        add(goal, "no E3 clutter-5 trials", "not assessed (no trials)")

    # 6. touch success >= 90% of found targets
    parts, passed, failed = [], [], []
    for name, group in (("overall (unique trials)", live), ("E2 alone", e2),
                        ("E3 alone", [r for r in live if r["experiment"] == "e3"])):
        found = sum(1 for r in group if r["found"])
        won = sum(1 for r in group if r["touch_success"])
        rate = won / found if found else None
        parts.append(f"{name}: {won}/{found} found targets touched = "
                     f"{_pct(rate) if rate is not None else '–'}")
        if rate is not None:
            (passed if rate >= 0.90 else failed).append(name)
    add("Touch success >= 90% of found targets", "; ".join(parts),
        verdict(passed, failed, f"met for {', '.join(passed)}; not for {', '.join(failed)}")
        if passed or failed else "not assessed (no found targets)")

    # 7. LLM latency, hosted against local (E1)
    goal = ("LLM latency, hosted vs local (E1; the task gave no numeric threshold: counted as "
            "met when both are measured and compared)")
    hosted, local = e1.get("gemini_full"), e1.get("ollama_full")
    if hosted and local and hosted.get("latency_mean_s") and local.get("latency_mean_s"):
        add(goal, f"hosted (gemini_full) mean {hosted['latency_mean_s']:.2f} s, median "
                  f"{hosted['latency_median_s']:.2f}, p95 {hosted['latency_p95_s']:.2f}; local "
                  f"(ollama_full, llama3.1:8b) mean {local['latency_mean_s']:.2f} s, median "
                  f"{local['latency_median_s']:.2f}, p95 {local['latency_p95_s']:.2f}; the "
                  f"hosted mean is {local['latency_mean_s'] / hosted['latency_mean_s']:.1f} "
                  "times lower", "met")
    else:
        add(goal, "latency not found in results/analysis/e1_table.csv",
            "not assessed (no E1 data)")
    cols = ["goal", "measured", "status"]
    return Table("proposal_goals", "Proposal goals (the goals of Table 1 of the proposal)",
                 cols, goals, cols, {})


# --------------------------------------------------------------------------- facts and caveats

def multi_target_facts(rows) -> dict[str, Any]:
    live = [r for r in rows if r["cls"] != INFRA]
    multi = [r for r in live if (r["n_targets"] or 0) > 1]
    return {
        "multi": len(multi), "of": len(live),
        "multi_placements": sorted({r["placement"] for r in multi}),
        "multi_targets": sorted({tuple(r["targets"]) for r in multi}),
        "touched_nontarget": sum(1 for r in live if r["touched_nontarget"]),
        "wrong_class": sum(1 for r in live if r["cls"] == WRONG)}


def compare_sets(rows, exclude: str) -> tuple[list[str], list[str]]:
    """Which headline numbers change when the excluded placement is left out. Returns
    (changed, unchanged), each a list of readable strings."""
    keys = ("n", "found_k", "touch_k", "t_detect_median", "t_finish_median", "path_median",
            "path_mean", "collisions_mean")
    groups: list[tuple[str, list[dict[str, Any]]]] = []
    e2 = [r for r in rows if r["experiment"] == "e2"]
    for s in _strategies(e2):
        groups.append((f"E2 {s}", [r for r in e2 if r["strategy"] == s]))
    e3 = e3_groups(rows)
    if e3:
        groups += [(f"E3 clutter {lv}", members) for lv, members in e3["levels"].items()]
    changed: dict[str, list[str]] = {k: [] for k in keys}
    for label, members in groups:
        a = summarize(members)
        b = summarize([r for r in members if r["placement"] != exclude])
        for k in keys:
            va, vb = a[k], b[k]
            if va is None and vb is None:
                continue
            if va is None or vb is None or abs(va - vb) > 1e-9:
                changed[k].append(f"{label}: {_cell(va)} → {_cell(vb)}")
    changed_text = [f"{k}: " + "; ".join(v) for k, v in changed.items() if v]
    unchanged_text = [k for k, v in changed.items() if not v]
    return changed_text, unchanged_text


def build_caveats(rows, exclude: str, extra_lines: int, cross: Table) -> list[str]:
    e2 = [r for r in rows if r["experiment"] == "e2"]
    if not e2:
        return ["No E2 trials in the input."]
    live_e2 = [r for r in e2 if r["cls"] != INFRA]
    placements = sorted({r["placement"] for r in e2})
    by_room = Counter(next(r["room"] for r in e2 if r["placement"] == p) for p in placements)
    plaus = {p: next(r["plausible"] for r in e2 if r["placement"] == p) for p in placements}
    out = []
    per_cell = Counter((r["strategy"], r["placement"]) for r in e2)
    repeated = sum(1 for v in per_cell.values() if v > 1)
    out.append(
        f"**Sample size.** E2 has n = {len(placements)} placements ({sum(plaus.values())} "
        f"plausible, {len(placements) - sum(plaus.values())} implausible) and "
        f"{len(live_e2)} finished trials; each placement/strategy cell was run once "
        f"({repeated} cells repeated, {extra_lines} duplicate lines dropped), so there is no "
        "estimate of run-to-run variation.")
    out.append(
        "**No significance claims.** The Wilson intervals treat the trials of one strategy as "
        "independent, but the same placements are reused under every strategy (a paired design), "
        "and with n this small the intervals are wide; no test of a difference between "
        "strategies was done.")
    rooms_text = ", ".join(f"{room}: {count}" for room, count in sorted(by_room.items()))
    biggest, count = by_room.most_common(1)[0]
    out.append(f"**Placement mix.** Rooms of the {len(placements)} placements: {rooms_text} "
               f"({count} of {len(placements)} in {biggest}).")
    detectors = sorted({str(r["detector"]) for r in rows})
    out.append(f"**Detector and grounding.** Detector: {', '.join(detectors)} (a perfect camera "
               "over the ground truth, not a learned detector); grounding source(s): "
               f"{', '.join(sorted({str(r['grounding_source']) for r in rows}))} (answers "
               "recorded once with the model, replayed from the cache).")
    failing = [p for p in placements
               if all(r["cls"] != CORRECT for r in live_e2 if r["placement"] == p)
               and any(r["placement"] == p for r in live_e2)]
    if failing:
        out.append("**Placements where every strategy failed:** " + ", ".join(
            f"{p} ({next(r['target'] for r in e2 if r['placement'] == p)} in "
            f"{next(r['room'] for r in e2 if r['placement'] == p)})" for p in failing) + ".")
    else:
        out.append("**Placements where every strategy failed:** none.")
    mixed = [p for p in placements
             if len({r["cls"] for r in live_e2 if r["placement"] == p}) > 1]
    out.append("**Placements where the strategies ended differently:** "
               + (", ".join(mixed) if mixed else "none") + ".")

    plaus_rows = [r for r in live_e2 if r["plausible"]]
    ours_p = [r for r in plaus_rows if r["strategy"] == "ours"]
    oracle_p = [r for r in plaus_rows if r["strategy"] == "oracle"]
    if ours_p and oracle_p:
        def med(group, key):
            return _median([r[key] for r in group if r[key] is not None])

        out.append(
            f"**Ours against the oracle strategy.** On the {len(ours_p)} plausible placements the "
            f"median time to finish is {_cell(med(ours_p, 't_finish'))} s for ours and "
            f"{_cell(med(oracle_p, 't_finish'))} s for the oracle strategy, and the median path "
            f"length {_cell(med(ours_p, 'path'))} m against {_cell(med(oracle_p, 'path'))} m; the "
            "oracle strategy is told the room of the target, so this is the distance to the best "
            "possible room order, not to a baseline.")
    unreferenced = [p for p in placements
                    if not any(r["touch_success"] for r in live_e2 if r["placement"] == p)]
    out.append(
        "**SPL uses the best observed path.** l_i is the shortest path among the successful E2 "
        "trials of any strategy on the placement; the geodesic is not recorded. A trial that "
        "matches the best run scores 1, so SPL measures the distance to the best run seen, not "
        "to the optimum. Placements without any successful E2 trial ("
        + (", ".join(unreferenced) if unreferenced else "none")
        + ") have no reference and every strategy scores 0 there.")

    facts = multi_target_facts(rows)
    targets = "; ".join("[" + ", ".join(t) + "]" for t in facts["multi_targets"]) or "none"
    multi_places = ", ".join(facts["multi_placements"]) or "none"
    out.append(
        f"**Multi-target grounding.** {facts['multi']} of {facts['of']} finished trials "
        f"grounded to more than one target (placements: {multi_places}; "
        f"target lists: {targets}); {facts['touched_nontarget']} trials touched a non-planted "
        f"object ({facts['wrong_class']} classed as {WRONG}). Any grounded target counts as a "
        "detection (D-162), so such a trial is not a clean single-target search.")
    changed, unchanged = compare_sets(rows, exclude)
    out.append(
        f"**Sensitivity: tables 1, 3 and 4 without {exclude}.** Quantities that change when "
        f"{exclude} is left out: " + (" | ".join(changed) if changed else "none")
        + ". Quantities that do not change for any strategy or clutter level: "
        + (", ".join(unchanged) if unchanged else "none") + ".")

    same_order = [p for p in placements
                  if len({tuple(r["room_order"]) for r in live_e2 if r["placement"] == p}) == 1]
    out.append(
        f"**Strategies that cannot differ.** On {len(same_order)} of {len(placements)} "
        f"placements all strategies visited the same rooms in the same order "
        f"({', '.join(same_order) or 'none'}): there the strategies differ only by noise.")
    driving = sum(1 for r in live_e2 if r["rooms"] == 0)
    out.append(
        f"**Rooms visited** counts the rooms whose viewpoint was reached (keys of `arrivals`); "
        f"it is 0 in {driving} of {len(live_e2)} E2 trials, where the target was detected "
        "while the robot was still driving to the first viewpoint.")
    collisions = sum(r["collisions"] or 0 for r in rows if r["cls"] != INFRA)
    out.append(f"**Collisions.** {collisions} collisions in all finished trials; a metric that is "
               "zero everywhere does not separate the strategies or the clutter levels.")
    groups = e3_groups(rows)
    if groups:
        medians = [(lv, _median([r["t_finish"] for r in m if r["t_finish"] is not None]))
                   for lv, m in groups["levels"].items()]
        seq = [m for _, m in medians if m is not None]
        monotone = all(a <= b for a, b in zip(seq, seq[1:], strict=False))
        seeds = sorted({r["seed"] for m in groups["levels"].values() for r in m
                        if r["seed"] is not None})
        out.append(
            f"**E3.** {len(groups['placements'])} placements, strategy {groups['strategy']}, "
            f"clutter seeds {seeds}; level 0 reuses the E2 trials. The median time to "
            f"finish by level is "
            + ", ".join(f"{lv}: {_cell(m)} s" for lv, m in medians)
            + f" ({'non-decreasing' if monotone else 'not monotonic'} in the clutter level).")
    out.append("**Single machine.** All trials ran on one machine and one simulator; wall time "
               "depends on the machine and is not the measured quantity (simulated time is).")
    differing = [r for r in cross.rows if r.get("path_diff_m") is not None]
    if differing:
        out.append("**Cross-machine check (2 trials):** " + "; ".join(
            f"{r['trial_id']}: class {r['class']}, path difference {r['path_diff_m']:+.2f} m "
            "(mac minus wsl)" for r in differing) + ". Two trials are a sanity check, not a "
            "reproducibility estimate.")
    return out


# --------------------------------------------------------------------------- figures

def error_bars(rate: float, lo: float, hi: float) -> tuple[float, float]:
    """The two sides of a rate's error bar (below, above), never negative: for a rate of 0 or 1
    the Wilson bound equals the rate only up to rounding, and matplotlib rejects a negative
    `yerr`."""
    return max(0.0, rate - lo), max(0.0, hi - rate)


def make_figures(rows, out_dir: Path) -> list[Path]:
    """Figures a, b and c as PNG and SVG. Returns the files written. Each figure is made on its
    own: one that fails prints one line and the others are still made. Without matplotlib there
    are no figures (and one line saying so)."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.lines import Line2D
    except ImportError:
        print('matplotlib is not installed: no figures (pip install -e ".[analysis]")',
              file=sys.stderr)
        return []
    written: list[Path] = []

    def save(fig, name: str) -> None:
        for ext in ("png", "svg"):
            path = out_dir / f"{name}.{ext}"
            fig.savefig(path, dpi=200)
            written.append(path)
        plt.close(fig)

    e2 = [r for r in rows if r["experiment"] == "e2" and r["cls"] != INFRA]
    strategies = _strategies(e2)
    placements = sorted({r["placement"] for r in e2})
    width = 0.38
    series = (("found", "target found", "#56B4E9", ""),
              ("touch", "touch success", "#D55E00", "//"))

    def jitter(p: str) -> float:
        return (placements.index(p) - (len(placements) - 1) / 2) * 0.05

    def rate_bars(ax, groups, names):
        """Found and touch success as bars with Wilson intervals, one pair per group."""
        for j, (key, label, color, hatch) in enumerate(series):
            for i, members in enumerate(groups):
                st = summarize(members)
                rate, lo, hi = st[f"{key}_rate"], st[f"{key}_lo"], st[f"{key}_hi"]
                if rate is None:
                    continue
                x = i + (j - 0.5) * width
                ax.bar(x, rate, width, color=color, edgecolor="black", hatch=hatch,
                       label=label if i == 0 else None, zorder=2)
                below, above = error_bars(rate, lo, hi)
                ax.errorbar(x, rate, yerr=[[below], [above]], color="black", capsize=3, zorder=3)
                ax.text(x, min(hi + 0.02, 1.02), f"{st[f'{key}_k']}/{st['n']}", ha="center",
                        fontsize=8)
        ax.set_xticks(range(len(names)), names)
        ax.set_ylim(0, 1.12)
        ax.set_ylabel("Rate (95% Wilson interval)")
        ax.grid(axis="y", color="0.9", zorder=0)
        ax.legend(frameon=False, loc="lower left", fontsize=8)

    def fig_a() -> None:
        """Path length and time to first detection per strategy, one dot per placement."""
        fig, axes = plt.subplots(1, 2, figsize=(10, 4.2), constrained_layout=True)
        for ax, key, label in ((axes[0], "path", "Path length (m)"),
                               (axes[1], "t_detect", "Sim time to first detection (s)")):
            for p in placements:
                pts = []
                for i, s in enumerate(strategies):
                    r = next((x for x in e2 if x["placement"] == p and x["strategy"] == s), None)
                    if r is not None and r[key] is not None:
                        pts.append((i + jitter(p), r[key]))
                if len(pts) > 1:
                    ax.plot(*zip(*pts, strict=True), color="0.8", lw=0.8, zorder=1)
            for i, s in enumerate(strategies):
                mine = [r for r in e2 if r["strategy"] == s and r[key] is not None]
                for r in mine:
                    filled = r["plausible"]
                    ax.scatter(i + jitter(r["placement"]), r[key], s=48,
                               marker=MARKERS.get(s, "o"),
                               facecolors=COLORS.get(s, "0.4") if filled else "white",
                               edgecolors="black" if filled else COLORS.get(s, "0.4"),
                               linewidths=1.2, zorder=3)
                med = _median([r[key] for r in mine])
                if med is not None:
                    ax.hlines(med, i - 0.3, i + 0.3, colors="black", linewidth=2, zorder=4)
            ax.set_xticks(range(len(strategies)), strategies)
            ax.set_ylabel(label)
            ax.set_xlabel("Strategy")
            ax.grid(axis="y", color="0.9", zorder=0)
        dot = {"marker": "o", "ls": "", "markersize": 7}
        handles = [Line2D([], [], mfc="0.4", mec="black", label="plausible placement", **dot),
                   Line2D([], [], mfc="white", mec="0.4", label="implausible placement", **dot),
                   Line2D([], [], color="black", lw=2, label="median"),
                   Line2D([], [], color="0.8", lw=1, label="same placement")]
        axes[1].legend(handles=handles, loc="upper left", fontsize=8, frameon=False)
        fig.suptitle(f"E2: one dot per placement (n = {len(placements)})")
        save(fig, "fig_a_strategy_path_time")

    def fig_b() -> None:
        """Found and touch success per strategy, with Wilson intervals."""
        fig, ax = plt.subplots(figsize=(7, 4.2), constrained_layout=True)
        rate_bars(ax, [[r for r in e2 if r["strategy"] == s] for s in strategies], strategies)
        ax.set_xlabel("Strategy")
        ax.set_title("E2: found and touch success per strategy")
        save(fig, "fig_b_found_touch_rates")

    def fig_c() -> None:
        """E3: success and time by clutter level."""
        groups = e3_groups(rows)
        if not groups:
            return
        levels = list(groups["levels"])
        names = [str(lv) for lv in levels]
        fig, axes = plt.subplots(1, 2, figsize=(10, 4.2), constrained_layout=True)
        rate_bars(axes[0], [groups["levels"][lv] for lv in levels], names)
        axes[0].set_title(f"E3 ({groups['strategy']}): success")
        place_ids = groups["placements"]
        for i, lv in enumerate(levels):
            members = [r for r in groups["levels"][lv] if r["t_finish"] is not None]
            for r in members:
                dx = (place_ids.index(r["placement"]) - (len(place_ids) - 1) / 2) * 0.06
                filled = r["plausible"]
                axes[1].scatter(i + dx, r["t_finish"], s=40, marker="o",
                                facecolors="#0072B2" if filled else "white",
                                edgecolors="black" if filled else "#0072B2", linewidths=1.2,
                                zorder=3)
            med = _median([r["t_finish"] for r in members])
            if med is not None:
                axes[1].hlines(med, i - 0.3, i + 0.3, colors="black", linewidth=2, zorder=4)
        axes[1].set_xticks(range(len(levels)), names)
        axes[1].set_ylabel("Sim time to finish (s)")
        axes[1].set_title(f"E3 ({groups['strategy']}): time, one dot per trial")
        axes[1].grid(axis="y", color="0.9", zorder=0)
        for ax in axes:
            ax.set_xlabel("Clutter objects")
        save(fig, "fig_c_e3_clutter")

    for name, make in (("fig_a_strategy_path_time", fig_a), ("fig_b_found_touch_rates", fig_b),
                       ("fig_c_e3_clutter", fig_c)):
        try:
            make()
        except Exception as exc:  # one figure must not stop the others (or the tables)
            plt.close("all")
            print(f"figure {name} failed: {type(exc).__name__}: {exc}", file=sys.stderr)
    return written


# --------------------------------------------------------------------------- the report

SUCCESS_DEFINITION = (
    "Touch success = the Gazebo truth check passes AND the touched model is the planted target "
    "(model name `obj_<target with spaces as underscores>_<k>`). Every trial has one class: "
    "`found_touched_correct`, `touched_wrong_object`, `found_touch_failed` (a target was "
    "detected, the touch or its truth check failed, or there is no Gazebo verdict), "
    "`not_found`, `timeout`, `grounding_failed` (a failed trial, D-008) or `infra_failure` "
    "(not a task outcome; left out of every rate). \"Found\" is reported separately: the first "
    "detection is of the planted target class.")


def headline_facts(rows) -> list[str]:
    classes = Counter(r["cls"] for r in rows)
    live = [r for r in rows if r["cls"] != INFRA]
    e2 = [r for r in live if r["experiment"] == "e2"]
    s_all = summarize(e2)
    out = [
        f"Trials: {len(rows)} ({len([r for r in rows if r['experiment'] == 'e2'])} E2, "
        f"{len([r for r in rows if r['experiment'] == 'e3'])} E3); finished {len(live)}; "
        f"infrastructure failures {len(rows) - len(live)}.",
        "Classes: " + ", ".join(f"{c} {classes[c]}" for c in CLASSES if classes[c]) + ".",
        f"E2 overall: found {s_all['found']}, touch success {s_all['touch']}.",
    ]
    touches = Counter(str(r["touch_outcome"]) for r in live if r["touch_outcome"])
    if touches:
        out.append("Touch outcomes (controller): " + ", ".join(
            f"{k} {v}" for k, v in sorted(touches.items())) + ".")
    facts = multi_target_facts(rows)
    out.append(f"Trials with more than one grounded target: {facts['multi']} of {facts['of']}; "
               f"trials that touched a non-planted object: {facts['touched_nontarget']}.")
    return out


def write_report(rows, tables: Sequence[Table], cross: Table, caveats: Sequence[str],
                 out_dir: Path, source: Path, exclude: str, figures: Sequence[Path]) -> None:
    by_name = {t.name: t for t in tables}
    summary = ["# E2/E3 analysis: summary", "",
               f"Generated by `python -m lang_grounding.e23_analyze` from `{source}` "
               f"({len(rows)} trials). Numbers only; nothing here was typed in by hand.", "",
               "## Success definition (fixed before the numbers were computed)", "",
               SUCCESS_DEFINITION, "", "## Measured numbers", ""]
    summary += [f"- {line}" for line in headline_facts(rows)] + [""]
    summary += ["## Tables 1, 3 and 4, with and without " + exclude + " (sensitivity)", ""]
    for name in ("e2_by_strategy", "e2_paired_time", "e2_paired_path", "e3_by_level",
                 "e3_by_seed", "e3_by_placement"):
        if name in by_name:
            summary += by_name[name].md()
    summary += ["## SPL (success weighted by path length)", ""]
    for name in ("spl", "spl_shortest"):
        if name in by_name:
            summary += by_name[name].md()
    if "proposal_goals" in by_name:
        summary += ["## Proposal goals", "", "Each goal is checked against the data; the status "
                    "is `met`, `not met` or `partly met (reason)`.", ""]
        summary += by_name["proposal_goals"].md()
    summary += cross.md()
    summary += by_name["run_quality"].md()
    summary += ["## Caveats", ""] + [f"- {c}" for c in caveats] + [""]
    if figures:
        summary += ["## Figures", ""] + [f"- `{p.name}`" for p in figures if p.suffix == ".png"]
        summary += [""]
    (out_dir / "SUMMARY.md").write_text("\n".join(summary), encoding="utf-8", newline="\n")

    pasteable = ["# E2/E3 tables", "", SUCCESS_DEFINITION, ""]
    for t in [*tables, cross]:
        if t.name != "trial_classes":
            pasteable += t.md()
    (out_dir / "tables.md").write_text("\n".join(pasteable), encoding="utf-8", newline="\n")


def analyze(
    input_path: Path, out_dir: Path, mac_path: Path | None = None,
    exclude: str = EXCLUDED_PLACEMENT, figures: bool = True, e1_path: Path | None = None,
) -> dict[str, Any]:
    """Run the whole analysis; returns the rows, tables and the files written. The E1 table
    (default results/analysis/e1_table.csv) feeds the grounding and latency goals."""
    lines = read_lines(input_path)
    if not lines:
        raise ValueError(f"no trials in {input_path}")
    rows, extra = build_rows(lines)
    mac_lines = read_lines(mac_path) if mac_path and Path(mac_path).is_file() else []
    cross = table_cross_machine(rows, mac_lines)
    tables = [
        table_e2_by_strategy(rows, exclude), table_e2_plausibility(rows),
        table_paired(rows, "t_finish", "e2_paired_time",
                     "Table 3a: E2 per placement, sim time to finish (s)", exclude),
        table_paired(rows, "path", "e2_paired_path",
                     "Table 3b: E2 per placement, path length (m)", exclude),
        *tables_e3(rows, exclude), table_spl(rows, exclude), table_spl_shortest(rows),
        table_proposal_goals(rows, load_e1(e1_path or DEFAULT_E1), exclude),
        table_failures(rows), table_run_quality(rows, extra), table_classes(rows)]
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for t in [*tables, cross]:
        write_csv(out_dir / f"{t.name}.csv", t)
        written.append(out_dir / f"{t.name}.csv")
    caveats = build_caveats(rows, exclude, extra, cross)
    write_report(rows, tables, cross, caveats, out_dir, input_path, exclude, [])
    written += [out_dir / "SUMMARY.md", out_dir / "tables.md"]
    # The tables and the summary are on disk before any figure is attempted.
    figure_files = make_figures(rows, out_dir) if figures else []
    if figure_files:
        with open(out_dir / "SUMMARY.md", "a", encoding="utf-8", newline="\n") as f:
            f.write("\n## Figures\n\n"
                    + "\n".join(f"- `{p.name}`" for p in figure_files if p.suffix == ".png")
                    + "\n")
        written += figure_files
    return {"rows": rows, "tables": tables, "cross": cross, "caveats": caveats, "files": written,
            "figures": bool(figure_files)}


def _path(value: str | None, default: Path) -> Path:
    if not value:
        return default
    p = Path(value).expanduser()
    return p if p.is_absolute() else REPO_ROOT / p


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m lang_grounding.e23_analyze",
        description="Classify the E2/E3 trials; write tables, figures and a summary.")
    parser.add_argument("--input", help="trials.jsonl (default: results/e2_e3/wsl/trials.jsonl)")
    parser.add_argument("--mac", help="the Mac's trials.jsonl for the cross-machine check "
                        "(default: results/e2_e3/Anshs-MacBook-Air/trials.jsonl)")
    parser.add_argument("--out", help="output folder (default: results/analysis)")
    parser.add_argument("--exclude-placement", default=EXCLUDED_PLACEMENT,
                        help="placement left out of the sensitivity version (default p03)")
    parser.add_argument("--e1", help="E1 table for the grounding and latency goals "
                        "(default: results/analysis/e1_table.csv)")
    parser.add_argument("--no-figures", action="store_true", help="tables only")
    args = parser.parse_args(argv)
    source = _path(args.input, DEFAULT_INPUT)
    try:
        result = analyze(source, _path(args.out, DEFAULT_OUT), _path(args.mac, DEFAULT_MAC),
                         args.exclude_placement, figures=not args.no_figures,
                         e1_path=_path(args.e1, DEFAULT_E1))
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(f"{len(result['rows'])} trials analysed from {source}")
    print("\n".join(f"  {p}" for p in result["files"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
