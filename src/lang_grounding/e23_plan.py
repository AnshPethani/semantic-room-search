"""The E2/E3 experiment plan (D-190): which target goes where, in which trial. No ROS imports.

`build_plan()` turns configs/e2_e3.json into a plan: placements (one target class moved into a
chosen room of the base scenario, every other object where it is), and the trials (E2: every
placement under every strategy; E3: some placements under clutter). The same seed gives the same
plan on every machine, so Ansh and Kristika can split the trials (`shard_trials`) without
agreeing anything else. Plausible rooms are the rooms the keyword table (D-112) gives a high
prior for the target's class; implausible ones have a low prior. Room E is never used.

The placement rules are the ones of the simulation (ros/house_sim/scripts/house_objects.py):
every candidate position is checked with `place_objects`, so a target is never on a wall, a
door gap or another object.
"""

from __future__ import annotations

import copy
import hashlib
import json
import random
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from lang_grounding.config import REPO_ROOT

CONFIG_PATH = REPO_ROOT / "configs" / "e2_e3.json"
PLAN_PATH = REPO_ROOT / "results" / "plans" / "e2_e3_plan.json"
SCENARIO_DIR = "results/plans/scenarios"  # relative to the repository root
PLAN_VERSION = 1
STRATEGIES = ("ours", "nearest", "sweep", "oracle")
POSITION_TRIES = 400
# A command goes to the task manager as `-p command:=<text>`: keep it plain YAML (D-190).
_SAFE_COMMAND = re.compile(r"[A-Za-z][A-Za-z0-9 '?.,!-]*")

RUN_DEFAULTS: dict[str, Any] = {
    "retries": 1, "oracle_max_range": 3.0, "ros_domain_id": 77, "sim_ready_timeout_s": 300.0,
    "models_timeout_s": 120.0, "service_timeout_s": 90.0, "poll_interval_s": 4.0,
    "settle_s": 5.0, "startup_timeout_s": 120.0, "trial_wall_timeout_s": 2400.0,
    "log_keep_lines": 20000, "leftover_patterns": [],
    "demo_pre_roll_s": 15.0,  # GUI runs: s between "start recording" and the start of the trial
    "demo_hold_s": 8.0,  # GUI runs: s the simulation stays up after the trial ends
}


class PlanError(ValueError):
    """The settings or the plan are unusable."""


# --------------------------------------------------------------------------- settings

def _require(cond: bool, message: str) -> None:
    if not cond:
        raise PlanError(message)


def check_plan_config(pc: Mapping[str, Any]) -> dict[str, Any]:
    """Validate the 'plan' section of configs/e2_e3.json and return it as a plain dict."""
    pc = dict(pc)
    for key in ("seed", "base_scenario", "e2", "e3", "plausible_min_prior",
                "implausible_max_prior", "no_target_rooms", "timeout_s", "command_templates"):
        _require(key in pc, f"plan settings: missing '{key}'")
    e2, e3 = pc["e2"], pc["e3"]
    n, n_imp = e2.get("placements"), e2.get("implausible")
    _require(isinstance(n, int) and n >= 1, "e2.placements must be a positive integer")
    _require(isinstance(n_imp, int) and 0 <= n_imp <= n, "e2.implausible must be 0..placements")
    strategies = e2.get("strategies")
    _require(bool(strategies) and all(s in STRATEGIES for s in strategies)
             and len(set(strategies)) == len(strategies),
             f"e2.strategies must be distinct values of {STRATEGIES}")
    _require(isinstance(e3.get("placements"), int) and 1 <= e3["placements"] <= n,
             "e3.placements must be between 1 and e2.placements")
    _require(e3.get("strategy") in strategies,
             "e3.strategy must be one of the e2 strategies (level 0 reuses those E2 trials)")
    levels, seeds = e3.get("clutter_levels"), e3.get("clutter_seeds")
    _require(bool(levels) and all(isinstance(v, int) and 0 <= v <= 10 for v in levels)
             and len(set(levels)) == len(levels), "e3.clutter_levels: distinct integers 0..10")
    _require(not any(v > 0 for v in levels)
             or (bool(seeds) and all(isinstance(s, int) for s in seeds)),
             "e3.clutter_seeds: a list of integers (needed for levels above 0)")
    _require(0 < pc["implausible_max_prior"] < pc["plausible_min_prior"] < 1,
             "need 0 < implausible_max_prior < plausible_min_prior < 1")
    _require(bool(pc["no_target_rooms"]), "no_target_rooms must name at least room E")
    templates = pc["command_templates"]
    _require(bool(templates), "command_templates must not be empty")
    for t in templates:
        sample = t.replace("{n}", "cell phone")
        _require("{n}" in t and _SAFE_COMMAND.fullmatch(sample) is not None,
                 f"command template {t!r}: needs {{n}} and only letters, digits and ' ? . , ! -")
    return pc


def check_demo_commands(items: Any) -> list[str]:
    """The `demo_commands` of the settings: distinct plain command texts (D-197), grounded and
    cached by `warm-cache` next to the plan's commands so the demo runs need no API key."""
    _require(isinstance(items, list) and all(isinstance(c, str) for c in items),
             "demo_commands must be a list of strings")
    _require(len(set(items)) == len(items), "demo_commands has a command twice")
    for command in items:
        _require(_SAFE_COMMAND.fullmatch(command) is not None,
                 f"demo command {command!r}: only letters, digits and ' ? . , ! - are allowed")
    return list(items)


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    """configs/e2_e3.json as {"plan": ..., "run": ..., "demo_commands": [...]} (run settings
    get defaults; the demo commands may be missing)."""
    p = Path(path) if path else CONFIG_PATH
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PlanError(f"cannot read settings {p}: {exc}") from exc
    return {"plan": check_plan_config(data.get("plan") or {}),
            "run": {**RUN_DEFAULTS, **(data.get("run") or {})},
            "demo_commands": check_demo_commands(data.get("demo_commands") or [])}


def config_hash(plan_config: Mapping[str, Any]) -> str:
    text = json.dumps(plan_config, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# --------------------------------------------------------------------------- plausibility

def class_room_priors(keyword_table: Path, classes: Sequence[str]) -> dict[str, dict[str, float]]:
    """Room prior of each class, from the keyword table's entry for that class alone (D-112)."""
    entries = json.loads(keyword_table.read_text(encoding="utf-8"))["entries"]
    priors = {e["targets"][0]: e["room_prior"] for e in entries if len(e["targets"]) == 1}
    missing = [c for c in classes if c not in priors]
    _require(not missing, f"no keyword-table prior for: {', '.join(missing)}")
    return {c: dict(priors[c]) for c in classes}


def plausibility_rooms(
    prior: Mapping[str, float], pc: Mapping[str, Any]
) -> tuple[list[str], list[str]]:
    """(plausible rooms, implausible rooms) of a class: prior at least `plausible_min_prior`,
    and at most `implausible_max_prior`; rooms in no_target_rooms are never offered."""
    allowed = {r: p for r, p in prior.items() if r not in pc["no_target_rooms"]}
    plausible = sorted(r for r, p in allowed.items() if p >= pc["plausible_min_prior"])
    implausible = sorted(r for r, p in allowed.items() if p <= pc["implausible_max_prior"])
    return plausible, implausible


# --------------------------------------------------------------------------- building

def _house_objects(repo_root: Path) -> Any:
    """The simulation's placement code (ROS-free; needs PyYAML)."""
    scripts = str(repo_root / "ros" / "house_sim" / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import house_objects  # noqa: PLC0415 (the path is set up just above)

    return house_objects


def _scenario_yaml(name: str, target: str, room: str, objects: Sequence[Mapping]) -> str:
    lines = [f"# {name}: the base scenario with the {target} moved to room {room}.",
             "# Generated by lang_grounding.e23_plan (D-190); regenerate, do not edit.",
             "objects:"]
    for o in objects:
        x, y = o["xy"]
        lines.append(f"  - {{label: {o['label']}, room: {o['room']}, xy: [{x}, {y}], "
                     f"yaw: {o.get('yaw', 0.0)}}}")
    return "\n".join(lines) + "\n"


def _place_target(ho, layout, catalog, base, index, room, rng):
    """A free position for the target in `room`: random points, each checked against the
    simulation's placement rules with all the other objects in place."""
    polygon = next(r["polygon"] for r in layout["rooms"] if r["id"] == room)
    xs, ys = [p[0] for p in polygon], [p[1] for p in polygon]
    original = base["objects"][index]
    for _ in range(POSITION_TRIES):
        x, y = round(rng.uniform(min(xs), max(xs)), 2), round(rng.uniform(min(ys), max(ys)), 2)
        scenario = copy.deepcopy(base)
        scenario["objects"][index] = {"label": original["label"], "room": room, "xy": [x, y],
                                      "yaw": original.get("yaw", 0.0)}
        try:
            placed = ho.place_objects(layout, catalog, scenario)
        except ho.ObjectError:
            continue
        return scenario, placed
    raise PlanError(f"no free position for the {original['label']} in room {room} "
                    f"after {POSITION_TRIES} tries")


def trial_seed(plan_seed: int, trial_id: str) -> int:
    digest = hashlib.sha256(f"{plan_seed}:{trial_id}".encode()).hexdigest()
    return int(digest[:8], 16) % 2**31


def build_plan(
    config: Mapping[str, Any], repo_root: Path = REPO_ROOT
) -> tuple[dict[str, Any], dict[str, str]]:
    """The plan and the files it refers to ({repo-relative path: text}: one scenario file and
    one truth file per placement). Deterministic: the same settings give the same result."""
    pc = check_plan_config(config["plan"])
    ho = _house_objects(repo_root)
    house = repo_root / "ros" / "house_sim"
    layout = ho.load_yaml(house / "layout" / "house_layout.yaml")
    catalog = ho.load_yaml(house / "objects" / "catalog.yaml")
    base = ho.load_yaml(house / "objects" / "scenarios" / f"{pc['base_scenario']}.yaml")
    classes = [o["label"] for o in base["objects"]]
    _require(len(set(classes)) == len(classes), "the base scenario has a class twice")
    priors = class_room_priors(repo_root / "configs" / "keyword_rooms.json", classes)
    rooms = {c: plausibility_rooms(priors[c], pc) for c in classes}

    n, n_imp = pc["e2"]["placements"], pc["e2"]["implausible"]
    rng = random.Random(pc["seed"])
    impl_pool = [c for c in classes if rooms[c][1]]
    _require(len(impl_pool) >= n_imp, "not enough classes with an implausible room")
    impl = rng.sample(impl_pool, n_imp)
    plaus_pool = [c for c in classes if c not in impl and rooms[c][0]]
    _require(len(plaus_pool) >= n - n_imp, "not enough classes with a plausible room")
    plaus = rng.sample(plaus_pool, n - n_imp)
    order = [(c, False) for c in impl] + [(c, True) for c in plaus]
    rng.shuffle(order)

    placements: list[dict[str, Any]] = []
    files: dict[str, str] = {}
    templates = pc["command_templates"]
    for i, (target, plausible) in enumerate(order, start=1):
        pid = f"p{i:02d}"
        room = rng.choice(rooms[target][0] if plausible else rooms[target][1])
        scenario, placed = _place_target(
            ho, layout, catalog, base, classes.index(target), room, rng)
        name = f"e2_e3_{pid}"
        scenario_rel = f"{SCENARIO_DIR}/{name}.yaml"
        objects_rel = f"{SCENARIO_DIR}/objects_{name}.json"
        files[scenario_rel] = _scenario_yaml(name, target, room, scenario["objects"])
        files[objects_rel] = ho.dump_truth(ho.truth(name, placed, catalog))
        target_entry = scenario["objects"][classes.index(target)]
        placements.append({
            "id": pid, "scenario": name, "scenario_file": scenario_rel,
            "objects_file": objects_rel, "target": target, "plausible": plausible, "room": room,
            "xy": target_entry["xy"], "yaw": target_entry["yaw"],
            "command": templates[(i - 1) % len(templates)].format(n=target),
            "template": (i - 1) % len(templates)})

    by_id = {p["id"]: p for p in placements}
    trials: list[dict[str, Any]] = []

    def add(trial_id, experiment, placement, strategy, clutter_count=0, clutter_seed=None):
        p = by_id[placement]
        trials.append({
            "trial_id": trial_id, "experiment": experiment, "placement": placement,
            "strategy": strategy, "clutter_count": clutter_count, "clutter_seed": clutter_seed,
            "seed": trial_seed(pc["seed"], trial_id), "target": p["target"],
            "plausible": p["plausible"], "room": p["room"], "command": p["command"],
            "scenario": p["scenario"], "scenario_file": p["scenario_file"],
            "objects_file": p["objects_file"], "timeout_s": pc["timeout_s"],
            "no_target_rooms": list(pc["no_target_rooms"])})

    for p in placements:
        for strategy in pc["e2"]["strategies"]:
            add(f"e2_{p['id']}_{strategy}", "e2", p["id"], strategy)

    e3 = pc["e3"]
    n_imp3 = round(e3["placements"] * n_imp / n)
    chosen = ([p for p in placements if not p["plausible"]][:n_imp3]
              + [p for p in placements if p["plausible"]][:e3["placements"] - n_imp3])
    _require(len(chosen) == e3["placements"],
             "e3.placements: not enough placements to choose from")
    chosen_ids = sorted(p["id"] for p in chosen)
    for level in e3["clutter_levels"]:
        if level == 0:
            continue  # level 0 is the E2 trials of the same strategy and placement
        for seed in e3["clutter_seeds"]:
            for pid in chosen_ids:
                add(f"e3_c{level}_s{seed}_{pid}", "e3", pid, e3["strategy"], level, seed)

    plan = {
        "version": PLAN_VERSION, "seed": pc["seed"], "config_hash": config_hash(pc),
        "config": pc, "placements": placements,
        "e3": {"placements": chosen_ids, "strategy": e3["strategy"],
               "clutter_levels": list(e3["clutter_levels"]),
               "clutter_seeds": list(e3["clutter_seeds"]),
               "level0_trial_ids": [f"e2_{pid}_{e3['strategy']}" for pid in chosen_ids]},
        "trials": trials}
    return plan, files


# --------------------------------------------------------------------------- files

def write_plan(
    plan: Mapping[str, Any], files: Mapping[str, str],
    repo_root: Path = REPO_ROOT, plan_path: Path | None = None,
) -> Path:
    """Write the plan and its scenario files (LF line endings on every machine)."""
    path = plan_path or (repo_root / "results" / "plans" / "e2_e3_plan.json")
    for rel, text in files.items():
        target = repo_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(plan, indent=2) + "\n").encode("utf-8"))
    return path


def check_plan(
    plan: Mapping[str, Any], files: Mapping[str, str],
    repo_root: Path = REPO_ROOT, plan_path: Path | None = None,
) -> list[str]:
    """Differences between a freshly built plan and the files on disk (empty: identical)."""
    path = plan_path or (repo_root / "results" / "plans" / "e2_e3_plan.json")
    problems: list[str] = []
    try:
        on_disk = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"cannot read {path}: {exc}"]
    if on_disk != json.loads(json.dumps(plan)):
        problems.append(f"{path} differs from the plan built from the settings")
    for rel, text in files.items():
        target = repo_root / rel
        try:
            same = target.read_bytes().replace(b"\r\n", b"\n") == text.encode("utf-8")
        except OSError:
            same = False
        if not same:
            problems.append(f"{rel} is missing or differs")
    return problems


def load_plan(path: str | Path | None = None) -> dict[str, Any]:
    p = Path(path) if path else PLAN_PATH
    try:
        plan = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PlanError(f"cannot read the plan {p}: {exc}; create it with the 'plan' "
                        f"subcommand") from exc
    if plan.get("version") != PLAN_VERSION or not plan.get("trials"):
        raise PlanError(f"{p} is not a version {PLAN_VERSION} plan")
    ids = [t["trial_id"] for t in plan["trials"]]
    _require(len(set(ids)) == len(ids), f"{p}: duplicate trial ids")
    return plan


# --------------------------------------------------------------------------- sharding

def parse_shard(text: str) -> tuple[int, int]:
    """'i/n' (1-based) as (i, n)."""
    m = re.fullmatch(r"(\d+)/(\d+)", text.strip())
    if not m or not 1 <= int(m.group(1)) <= int(m.group(2)):
        raise PlanError(f"--shard must look like 2/3 (part 1..n of n), got {text!r}")
    return int(m.group(1)), int(m.group(2))


def shard_trials(trials: Sequence[Mapping], index: int, count: int) -> list[Mapping]:
    """Part `index` of `count`: every count-th trial of the plan, starting at the index-th.
    The parts together are the plan, with no overlap and no gap."""
    if not 1 <= index <= count:
        raise PlanError("shard index must be between 1 and the number of shards")
    return [t for k, t in enumerate(trials) if k % count == index - 1]
