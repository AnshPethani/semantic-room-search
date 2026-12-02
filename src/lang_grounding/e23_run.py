"""The E2/E3 runner (D-190 to D-194): runs the trials of the plan one after the other, unattended.

    python -m lang_grounding.e23_run plan                      # write results/plans/e2_e3_plan.json
    python -m lang_grounding.e23_run warm-cache                # once, with the Gemini key
    python -m lang_grounding.e23_run run --dry-run             # what would run, nothing started
    python -m lang_grounding.e23_run run --only e2_p01_ours    # one trial
    python -m lang_grounding.e23_run run --shard 1/2           # half of the plan
    python -m lang_grounding.e23_run merge                     # combine the output folders
    python -m lang_grounding.e23_run demo                      # "find me food", ours, windows on
    python -m lang_grounding.e23_run demo --command "find the remote" --strategy ours
    python -m lang_grounding.e23_run run --only e2_p08_ours --gui      # with the windows

`demo` and `run --gui` start the Gazebo window and RViz for one trial, for a screen recording
(docs/DEMO.md, D-197); they write to results/demo/<machine>/, never to results/e2_e3/.

No ROS imports: ROS is only started as processes (`ros2 launch`, `ros2 run`) through a launcher
that is either the pixi workspace of the Mac, a sourced ROS 2 (WSL) or a setup.bash. For every
trial a fresh simulation is started (headless), the grounding service and the detector are
started, the task manager runs the trial, and everything is shut down before the next one.
Step by step commands: docs/EXPERIMENTS.md.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from lang_grounding.backends import create_backend
from lang_grounding.cache import GroundingCache, make_cache_key
from lang_grounding.config import REPO_ROOT
from lang_grounding.config import load_config as load_grounding_config
from lang_grounding.e23_plan import (
    PLAN_PATH,
    PlanError,
    build_plan,
    check_demo_commands,
    check_plan,
    load_config,
    load_plan,
    parse_shard,
    shard_trials,
    write_plan,
)
from lang_grounding.e23_results import (
    FINISHED,
    INFRA,
    append_line,
    classify,
    coverage,
    format_coverage,
    merge_lines,
    pending,
    read_lines,
)
from lang_grounding.ground import ground
from lang_grounding.grounding_output import check_vocabulary, load_vocabulary
from lang_grounding.keyword_fallback import load_keyword_table
from lang_grounding.prompts import PromptBuilder
from lang_grounding.scene_graph import load_scene_graph

RESULTS_DIR = REPO_ROOT / "results" / "e2_e3"
DEMO_DIR = REPO_ROOT / "results" / "demo"  # GUI runs and demos; never results/e2_e3
DEFAULT_DEMO_COMMAND = "find me food"  # `demo` with no --command; one of demo_commands (cached)
DEFAULT_DEMO_STRATEGY = "ours"
GROUNDING_CACHE_DIR = REPO_ROOT / "data" / "grounding_cache"
MANIFEST_NAME = "MANIFEST.json"
PLACEHOLDER_KEY = "cache-only-no-key"  # lets the Gemini backend start when every answer is cached
REQUIRED_TOPICS = ("/clock", "/camera/image_raw", "/camera/depth/image_raw",
                   "/camera/depth/camera_info", "/scan", "/odom", "/bumper")


class LauncherError(RuntimeError):
    """No way to run ROS 2 commands was found."""


# --------------------------------------------------------------------------- the launcher

@dataclass(frozen=True)
class Launcher:
    """How a ROS 2 command is started on this machine (docs/ROS.md): `pixi` is the Mac setup
    (commands run through `pixi run bash -c "source install/setup.bash && ..."` from the pixi
    workspace), `ros` is a shell where ROS 2 is already sourced (WSL), `source` sources the given
    setup.bash first."""

    kind: str
    cwd: Path | None = None  # pixi: the workspace (ros_sim)
    setup: str | None = None  # source: the setup.bash

    def wrap(self, argv: Sequence[str]) -> list[str]:
        if self.kind == "ros":
            return list(argv)
        inner = "exec " + shlex.join(argv)  # exec: signals reach the command, not a shell
        if self.kind == "pixi":
            return ["pixi", "run", "bash", "-c", f"source install/setup.bash && {inner}"]
        if self.kind == "source":
            return ["bash", "-c", f"source {shlex.quote(str(self.setup))} && {inner}"]
        raise LauncherError(f"unknown launcher kind {self.kind!r}")

    def describe(self) -> str:
        return {"ros": "sourced ROS 2 in this shell",
                "pixi": f"pixi workspace {self.cwd}",
                "source": f"source {self.setup}"}.get(self.kind, self.kind)


def find_ros_sim(env: Mapping[str, str], repo_root: Path, home: Path) -> Path | None:
    """The pixi workspace (a folder with pixi.toml): $ROS_SIM_DIR, ros_sim next to the project
    folder of the repository (the Mac layout, docs/ROS.md), or ~/ros_sim."""
    candidates = [env.get("ROS_SIM_DIR", ""), repo_root.parents[1] / "ros_sim",
                  home / "Desktop" / "sem3" / "Robotics" / "ros_sim", home / "ros_sim"]
    for c in candidates:
        if c and (Path(c) / "pixi.toml").is_file():
            return Path(c)
    return None


def detect_launcher(
    override: str | None = None, *, env: Mapping[str, str] | None = None,
    repo_root: Path = REPO_ROOT, home: Path | None = None,
    which: Callable[[str], str | None] = shutil.which,
) -> Launcher:
    """`--launcher` wins: `ros`, `pixi`, `pixi:<workspace>` or `source:<setup.bash>`. Otherwise a
    sourced ROS 2 (ROS_DISTRO set and `ros2` on the PATH, WSL) is used, else the pixi workspace
    (Mac: ros_sim has pixi.toml and `pixi` is installed)."""
    env = os.environ if env is None else env
    home = Path.home() if home is None else home
    if override:
        if override == "ros":
            return Launcher("ros")
        if override == "pixi" or override.startswith("pixi:"):
            workspace = (Path(override[5:]) if override.startswith("pixi:")
                         else find_ros_sim(env, repo_root, home))
            if workspace is None or not (workspace / "pixi.toml").is_file():
                raise LauncherError("no pixi workspace (a folder with pixi.toml) found; "
                                    "use --launcher pixi:<path to ros_sim>")
            return Launcher("pixi", cwd=workspace)
        if override.startswith("source:") and len(override) > 7:
            return Launcher("source", setup=override[7:])
        raise LauncherError(f"--launcher {override!r}: use ros, pixi, pixi:<dir> or source:<file>")
    if env.get("ROS_DISTRO") and which("ros2"):
        return Launcher("ros")
    workspace = find_ros_sim(env, repo_root, home)
    if workspace is not None and which("pixi"):
        return Launcher("pixi", cwd=workspace)
    raise LauncherError(
        "no ROS 2 found: source ROS 2 first (WSL), or install pixi and set ROS_SIM_DIR to the "
        "workspace with pixi.toml (Mac), or pass --launcher (see docs/EXPERIMENTS.md)")


def trial_env(
    repo_root: Path, run_cfg: Mapping[str, Any], machine: str,
    base: Mapping[str, str] | None = None, extra: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """The environment of every process of a trial: the library and the planner on PYTHONPATH,
    the repository root, a private DDS domain on this machine only and a private Gazebo
    partition (two machines on one network must not see each other's simulation)."""
    env = dict(os.environ if base is None else base)
    venv = env.pop("VIRTUAL_ENV", None)  # the runner's .venv must not leak into ROS's Python
    env.pop("PYTHONHOME", None)
    if venv:
        env["PATH"] = os.pathsep.join(
            p for p in env.get("PATH", "").split(os.pathsep) if p != str(Path(venv) / "bin"))
    parts = [str(repo_root / "src"), str(repo_root / "ros" / "house_sim" / "scripts")]
    if env.get("PYTHONPATH"):
        parts.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(parts)
    env["SEMANTIC_ROOM_SEARCH_ROOT"] = str(repo_root)
    env["ROS_DOMAIN_ID"] = str(run_cfg["ros_domain_id"])
    env["ROS_AUTOMATIC_DISCOVERY_RANGE"] = "LOCALHOST"
    env["ROS_LOCALHOST_ONLY"] = "1"
    env["GZ_PARTITION"] = f"e23-{machine}"
    env.update(extra or {})
    return env


# --------------------------------------------------------------------------- grounding

@dataclass(frozen=True)
class GroundingSetup:
    mode: str  # "cache": the committed warm cache (D-193); "fake": the scripted backend (tests)
    backend: str
    model: str
    cache_dir: Path
    env: dict[str, str] = field(default_factory=dict)  # never printed: may hold the key


def plan_commands(plan: Mapping[str, Any]) -> list[str]:
    """The distinct command texts of the plan, in order."""
    seen: dict[str, None] = {}
    for t in plan["trials"]:
        seen.setdefault(t["command"], None)
    return list(seen)


def _grounding_parts(config_path: Path | None, env_file: str | None = None):
    config = load_grounding_config(config_path, env_file=env_file)
    graph = load_scene_graph(config.resolve(config.paths.scene_graph))
    vocabulary = check_vocabulary(load_vocabulary(config.resolve(config.paths.vocabulary)))
    return config, graph, vocabulary, PromptBuilder.from_config(config)


def grounding_status(
    commands: Sequence[str], cache_dir: Path, model: str, config_path: Path | None = None,
) -> dict[str, bool]:
    """For each command: is its grounding answer in the cache for this model, prompt, scene
    graph and vocabulary? (The same key `ground()` computes; no backend is needed.)"""
    config, graph, vocabulary, prompts = _grounding_parts(config_path)
    cache = GroundingCache(cache_dir)
    status = {}
    for command in commands:
        key = make_cache_key(
            command=command, graph=graph, vocabulary=vocabulary, model=model,
            system_prompt=prompts.build(command, graph, vocabulary).system, floor=config.floor)
        status[command] = cache.get(key) is not None
    return status


def resolve_grounding(
    mode: str, commands: Sequence[str], out_dir: Path, env: Mapping[str, str],
    cache_dir: Path = GROUNDING_CACHE_DIR, config_path: Path | None = None,
) -> tuple[GroundingSetup | None, list[str]]:
    """The grounding setup of the run and the problems with it. `cache` needs the manifest and
    a cached answer for every command, written by `warm-cache` on a machine with the key
    (D-193); then no key and no network are needed here."""
    if mode == "fake":
        return GroundingSetup("fake", "fake", "fake", out_dir / "grounding_cache_fake"), []
    manifest_path = cache_dir / MANIFEST_NAME
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        backend, model = str(manifest["backend"]), str(manifest["model"])
    except (OSError, ValueError, KeyError):
        return None, [f"no grounding manifest {manifest_path}: run 'warm-cache' once on a "
                      f"machine with GEMINI_API_KEY and GEMINI_MODEL set, then commit {cache_dir}"]
    extra: dict[str, str] = {}
    if backend == "gemini":
        extra["GEMINI_MODEL"] = model
        if not env.get("GEMINI_API_KEY"):
            extra["GEMINI_API_KEY"] = PLACEHOLDER_KEY  # every answer is cached: never used
    setup = GroundingSetup("cache", backend, model, cache_dir, extra)
    try:
        status = grounding_status(commands, cache_dir, model, config_path)
    except ValueError as exc:  # config, scene graph or prompt files unusable
        return setup, [f"cannot check the grounding cache: {exc}"]
    missing = [c for c, ok in status.items() if not ok]
    problems = ([f"not in the grounding cache (model {model}): " + "; ".join(missing)
                 + " (run 'warm-cache' again; the prompt, scene graph or model changed)"]
                if missing else [])
    return setup, problems


# --------------------------------------------------------------------------- commands

def build_commands(
    entry: Mapping[str, Any], *, repo_root: Path, detector: str, trial_dir: Path,
    grounding: GroundingSetup, run_cfg: Mapping[str, Any], gui: bool = False,
) -> dict[str, list[str]]:
    """The four commands of a trial as argument lists (before the launcher wraps them). `gui`
    starts the Gazebo window and RViz (demo runs, D-197); the default is headless."""
    scenario_file = str(repo_root / entry["scenario_file"])
    objects_file = str(repo_root / entry["objects_file"])
    clutter_seed = entry["clutter_seed"] if entry["clutter_seed"] is not None else 0
    window = "true" if gui else "false"
    sim = ["ros2", "launch", "house_sim", "trial.launch.py", f"scenario:={scenario_file}",
           f"clutter_count:={entry['clutter_count']}", f"clutter_seed:={clutter_seed}",
           f"gui:={window}", f"rviz:={window}"]
    ground_node = ["ros2", "run", "lang_grounding_ros", "ground_command_node", "--ros-args",
                   "-p", f"backend:={grounding.backend}", "-p", f"cache_dir:={grounding.cache_dir}"]
    if detector == "yolo":
        det = ["ros2", "run", "lang_grounding_ros", "yolo_detector_node", "--ros-args",
               "-p", "use_sim_time:=true", "-p", "image_qos_reliability:=reliable"]
    else:
        det = ["ros2", "run", "lang_grounding_ros", "oracle_detector_node", "--ros-args",
               "-p", "use_sim_time:=true", "-p", f"objects_file:={objects_file}",
               "-p", f"max_range:={run_cfg['oracle_max_range']}"]
    task = ["ros2", "run", "lang_grounding_ros", "task_manager_node", "--ros-args",
            "-p", f"command:={entry['command']}", "-p", f"strategy:={entry['strategy']}",
            "-p", f"scenario:={entry['scenario']}", "-p", f"objects_file:={objects_file}",
            "-p", f"trial_id:={entry['trial_id']}", "-p", f"seed:={entry['seed']}",
            "-p", f"detector:={detector}", "-p", f"detection_source:={detector}",
            "-p", f"timeout_s:={entry['timeout_s']}", "-p", f"output_dir:={trial_dir}",
            "-p", f"no_target_rooms:={','.join(entry['no_target_rooms'])}",
            "-p", f"startup_timeout_s:={run_cfg['startup_timeout_s']}"]
    return {"sim": sim, "ground": ground_node, "detector": det, "task_manager": task}


# --------------------------------------------------------------------------- processes

def _signal_group(proc: subprocess.Popen, sig: int) -> None:
    try:
        os.killpg(proc.pid, sig)  # the process leads its own session, so pgid == pid
    except OSError:
        pass


def stop_group(proc: subprocess.Popen, grace: float = 10.0) -> None:
    """Stop a process and everything it started: Ctrl-C (a clean shutdown of `ros2 launch`),
    then SIGTERM, then SIGKILL for whatever is left in its group."""
    if proc.poll() is None:
        _signal_group(proc, signal.SIGINT)
        try:
            proc.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            _signal_group(proc, signal.SIGTERM)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
    _signal_group(proc, signal.SIGKILL)
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


class Procs:
    """The processes of one attempt, each in its own session, each with its own log file."""

    def __init__(self, launcher: Launcher, env: Mapping[str, str], log_dir: Path) -> None:
        self.launcher, self.env, self.log_dir = launcher, dict(env), log_dir
        self.procs: dict[str, subprocess.Popen] = {}
        self._logs: list[Any] = []

    def start(self, name: str, argv: Sequence[str]) -> subprocess.Popen:
        log = open(self.log_dir / f"{name}.log", "wb")  # closed in stop_all
        self._logs.append(log)
        proc = subprocess.Popen(
            self.launcher.wrap(argv), cwd=self.launcher.cwd, env=self.env, stdout=log,
            stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        self.procs[name] = proc
        return proc

    def first_dead(self, ignore: Sequence[str] = ()) -> str | None:
        for name, proc in self.procs.items():
            if name not in ignore and proc.poll() is not None:
                return f"{name} exited early (code {proc.returncode})"
        return None

    def stop_all(self) -> None:
        for proc in reversed(list(self.procs.values())):
            stop_group(proc)
        for log in self._logs:
            log.close()


def cleanup_leftovers(patterns: Sequence[str]) -> list[str]:
    """Kill whatever of an earlier run is still alive (gz, ruby, ros2 ...), this user's
    processes only. Returns the patterns that matched something."""
    killed = []
    for pattern in patterns:
        try:
            done = subprocess.run(["pkill", "-KILL", "-U", str(os.getuid()), "-f", pattern],
                                  capture_output=True, check=False)
        except OSError:
            return killed  # no pkill on this machine
        if done.returncode == 0:
            killed.append(pattern)
    return killed


def finalize_logs(directory: Path, keep_lines: int) -> None:
    """Compress each *.log to *.log.gz, keeping only its last `keep_lines` lines."""
    for log in sorted(directory.glob("*.log")):
        try:
            with open(log, "rb") as f:
                tail = deque(f, maxlen=keep_lines)
            with gzip.open(f"{log}.gz", "wb") as g:
                g.writelines(tail)
            log.unlink()
        except OSError:
            pass


def _gz_tail(path: Path, lines: int = 8) -> str:
    try:
        with gzip.open(path, "rb") as f:
            return b"".join(deque(f, maxlen=lines)).decode("utf-8", "replace")
    except OSError:
        return ""


# --------------------------------------------------------------------------- readiness

Run = Callable[[Sequence[str]], tuple[int, str]]


def check_sim_ready(run: Run) -> str | None:
    """None when the simulation is up (camera, lidar, odometry and bumper topics exist and the
    Nav2 `bt_navigator` is active), else what is missing."""
    rc, out = run(["ros2", "topic", "list", "--no-daemon"])
    if rc != 0:
        return f"ros2 topic list failed (exit {rc})"
    missing = [t for t in REQUIRED_TOPICS if t not in set(out.split())]
    if missing:
        return "topics missing: " + ", ".join(missing)
    rc, out = run(["ros2", "lifecycle", "get", "/bt_navigator"])
    if not re.search(r"\bactive\b", out):
        return "Nav2 bt_navigator is not active yet"
    return None


def check_models(run: Run, expected: set[str], clutter: int) -> str | None:
    """None when every target object and `clutter` clutter objects exist in Gazebo; the string
    'no gz' if the gz command cannot be used (the caller then waits a fixed time)."""
    rc, out = run(["gz", "model", "--list"])
    if rc != 0:
        return "no gz"
    names = set(re.findall(r"^\s*-\s*(\S+)", out, flags=re.MULTILINE))
    missing = sorted(expected - names)
    n_clutter = sum(1 for n in names if n.startswith("clutter_"))
    if missing:
        return "objects not spawned yet: " + ", ".join(missing)
    if n_clutter < clutter:
        return f"clutter not spawned yet ({n_clutter} of {clutter})"
    return None


def check_listed(run: Run, argv: Sequence[str], name: str) -> str | None:
    """None if `name` is among the words printed by a `ros2 ... list` command."""
    rc, out = run(argv)
    return None if rc == 0 and name in out.split() else f"{name} is not listed yet"


def wait_until(
    check: Callable[[], str | None], timeout_s: float, interval_s: float, procs: Procs,
    what: str, ignore: Sequence[str] = (),
) -> str | None:
    """Poll `check` until it returns None; the failure reason on a timeout or when one of the
    processes died meanwhile."""
    deadline = time.monotonic() + timeout_s
    last = "not checked yet"
    while time.monotonic() < deadline:
        dead = procs.first_dead(ignore)
        if dead:
            return f"{what}: {dead}"
        last = check()
        if last is None:
            return None
        time.sleep(interval_s)
    return f"{what}: timed out after {timeout_s:g} s ({last})"


# --------------------------------------------------------------------------- one trial

@dataclass
class Context:
    repo_root: Path
    launcher: Launcher
    out_dir: Path
    detector: str
    grounding: GroundingSetup
    run_cfg: Mapping[str, Any]
    machine: str
    cleanup: bool = True
    gui: bool = False  # demo runs: the Gazebo window and RViz, a pre-roll and a hold (D-197)


@dataclass
class Attempt:
    status: str
    outcome: str | None
    reason: str
    record: dict[str, Any] | None
    exit_code: int | None
    wall_s: float


def run_attempt(entry: Mapping[str, Any], ctx: Context, number: int) -> Attempt:
    """One try of one trial with a fresh simulation. Never raises (except KeyboardInterrupt)."""
    cfg = ctx.run_cfg
    adir = ctx.out_dir / "trials" / entry["trial_id"] / f"a{number}"
    adir.mkdir(parents=True, exist_ok=True)
    cmds = build_commands(entry, repo_root=ctx.repo_root, detector=ctx.detector, trial_dir=adir,
                          grounding=ctx.grounding, run_cfg=cfg, gui=ctx.gui)
    env = trial_env(ctx.repo_root, cfg, ctx.machine, extra=ctx.grounding.env)
    procs = Procs(ctx.launcher, env, adir)

    def run(argv: Sequence[str], timeout: float = 40.0) -> tuple[int, str]:
        try:
            done = subprocess.run(ctx.launcher.wrap(argv), capture_output=True, text=True,
                                  timeout=timeout, cwd=ctx.launcher.cwd, env=env, check=False)
        except (subprocess.TimeoutExpired, OSError) as exc:
            return 124, str(exc)
        return done.returncode, done.stdout

    t0 = time.monotonic()
    reason: str | None = None
    record: dict[str, Any] | None = None
    exit_code: int | None = None
    interval = float(cfg["poll_interval_s"])
    detector_node = "/yolo_detector" if ctx.detector == "yolo" else "/oracle_detector"
    try:
        if ctx.cleanup:
            cleanup_leftovers(cfg["leftover_patterns"])
        procs.start("sim", cmds["sim"])
        reason = wait_until(lambda: check_sim_ready(run), float(cfg["sim_ready_timeout_s"]),
                            interval, procs, "simulation not ready")
        if reason is None:
            truth = json.loads((ctx.repo_root / entry["objects_file"]).read_text("utf-8"))
            expected = {o["name"] for o in truth["objects"]}
            clutter = int(entry["clutter_count"])
            if check_models(run, expected, clutter) == "no gz":
                time.sleep(45.0)  # no gz command: wait a fixed time for the spawn instead
            else:
                reason = wait_until(lambda: check_models(run, expected, clutter),
                                    float(cfg["models_timeout_s"]), interval, procs,
                                    "objects not spawned")
        if reason is None and ctx.gui:
            pre_roll = float(cfg["demo_pre_roll_s"])
            print(f"\n*** The simulation window is ready: START YOUR SCREEN RECORDING NOW. "
                  f"The trial {entry['trial_id']} starts in {pre_roll:g} s. ***\n", flush=True)
            time.sleep(pre_roll)
        if reason is None:
            procs.start("ground", cmds["ground"])
            reason = wait_until(
                lambda: check_listed(run, ["ros2", "service", "list", "--no-daemon"],
                                     "/ground_command"),
                float(cfg["service_timeout_s"]), interval, procs, "grounding service not ready")
        if reason is None:
            procs.start("detector", cmds["detector"])
            reason = wait_until(
                lambda: check_listed(run, ["ros2", "node", "list", "--no-daemon"], detector_node),
                float(cfg["service_timeout_s"]), interval, procs, "detector not ready")
        if reason is None:
            time.sleep(float(cfg["settle_s"]))
            task = procs.start("task_manager", cmds["task_manager"])
            limit = time.monotonic() + float(cfg["trial_wall_timeout_s"])
            while task.poll() is None:
                dead = procs.first_dead(ignore=("task_manager",))
                if dead:
                    reason = f"during the trial: {dead}"
                    break
                if time.monotonic() > limit:
                    seconds = float(cfg["trial_wall_timeout_s"])
                    reason = f"task manager still running after {seconds:g} s"
                    break
                time.sleep(2.0)
            exit_code = task.poll()
            if reason is None:
                found = [r for r in read_lines(adir / "trials.jsonl")
                         if r.get("trial_id") == entry["trial_id"]]
                record = found[-1] if found else None
            if ctx.gui:  # keep the last frames in the recording, then shut down as usual
                hold = float(cfg["demo_hold_s"])
                print(f"\n*** The trial has ended. The simulation stays up for {hold:g} s so the "
                      "last frames are recorded; stop your recording after that. ***\n",
                      flush=True)
                time.sleep(hold)
    finally:
        procs.stop_all()
        if ctx.cleanup:
            cleanup_leftovers(cfg["leftover_patterns"])
        run(["ros2", "daemon", "stop"], timeout=30.0)  # a stale graph would fool the next trial
        finalize_logs(adir, int(cfg["log_keep_lines"]))
    wall = time.monotonic() - t0
    if reason is not None:
        return Attempt(INFRA, None, reason, record, exit_code, wall)
    status, outcome, why = classify(exit_code, record, _gz_tail(adir / "task_manager.log.gz"))
    return Attempt(status, outcome, why, record, exit_code, wall)


def make_entry(
    plan_entry: Mapping[str, Any], attempts: Sequence[Attempt], ctx: Context
) -> dict[str, Any]:
    """The line written to trials.jsonl: the outcome, the failure class and everything needed to
    audit it (the task manager's own record is inside)."""
    last = attempts[-1]
    record = last.record if last.status == FINISHED else None
    return {
        "trial_id": plan_entry["trial_id"], "experiment": plan_entry["experiment"],
        "status": last.status, "outcome": last.outcome,
        "failure_reason": (record or {}).get("failure_reason", ""),
        "infra_reason": last.reason if last.status == INFRA else "",
        "attempts": [{"n": i, "status": a.status, "reason": a.reason, "exit_code": a.exit_code,
                      "wall_s": round(a.wall_s, 1)} for i, a in enumerate(attempts, start=1)],
        "machine": ctx.machine, "detector": ctx.detector, "grounding_mode": ctx.grounding.mode,
        "grounding_model": ctx.grounding.model,
        "grounding_source": ((record or {}).get("grounding") or {}).get("source"),
        "wall_s": round(sum(a.wall_s for a in attempts), 1),
        "sim_s": (record or {}).get("sim_time_finish_s"),
        "finished_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "plan": dict(plan_entry), "record": record}


def run_trial(plan_entry: Mapping[str, Any], ctx: Context) -> dict[str, Any]:
    """Run a trial, trying again after an infrastructure failure (D-192)."""
    attempts: list[Attempt] = []
    for number in range(1, 2 + int(ctx.run_cfg["retries"])):
        attempts.append(run_attempt(plan_entry, ctx, number))
        if attempts[-1].status == FINISHED:
            break
    return make_entry(plan_entry, attempts, ctx)


# --------------------------------------------------------------------------- subcommands

def fmt_duration(seconds: float | None) -> str:
    if seconds is None:
        return "?"
    h, rest = divmod(int(round(seconds)), 3600)
    m, s = divmod(rest, 60)
    return f"{h}h{m:02d}m" if h else f"{m}m{s:02d}s"


def _machine_name(given: str | None) -> str:
    name = given or socket.gethostname().split(".")[0]
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", name) or "machine"


def cmd_plan(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    plan, files = build_plan(config)
    path = Path(args.out) if args.out else PLAN_PATH
    if args.check:
        problems = check_plan(plan, files, plan_path=path)
        print("\n".join(problems) if problems else f"{path} is identical to the plan built here")
        return 1 if problems else 0
    written = write_plan(plan, files, plan_path=path)
    print(f"wrote {written} and {len(files)} scenario files under results/plans/scenarios/")
    for p in plan["placements"]:
        kind = "plausible  " if p["plausible"] else "implausible"
        print(f"  {p['id']}  {p['target']:<11} in {p['room']:<3} {kind} {p['command']!r}")
    e2 = sum(1 for t in plan["trials"] if t["experiment"] == "e2")
    e3 = len(plan["trials"]) - e2
    print(f"trials: {e2} for E2 and {e3} for E3 = {len(plan['trials'])} "
          f"(E3 level 0 reuses the E2 '{plan['e3']['strategy']}' trials of "
          f"{', '.join(plan['e3']['placements'])})")
    return 0


def grounding_commands(plan: Mapping[str, Any], demo_commands: Sequence[str]) -> list[str]:
    """Every command that must be in the grounding cache: the plan's and the demo commands."""
    seen = dict.fromkeys(plan_commands(plan))
    for command in demo_commands:
        seen.setdefault(command, None)
    return list(seen)


def describe_result(result: Any) -> dict[str, Any]:
    """What a grounded command means, for a human to check: the targets, the room constraint
    and the three rooms with the highest prior."""
    data = result.model_dump(mode="json")
    top = sorted(data["room_prior"].items(), key=lambda item: -item[1])[:3]
    return {"targets": list(data["targets"]), "room_constraint": data.get("room_constraint"),
            "top_rooms": [[room, round(prob, 3)] for room, prob in top]}


def cmd_warm_cache(args: argparse.Namespace) -> int:
    """Ground every command of the plan and the demo commands once and keep the answers in the
    committed cache. For each demo command the grounded targets, the room constraint and the top
    three rooms are printed (and kept in the manifest) so that a person can check them."""
    plan = load_plan(args.plan)
    demo = load_config(args.config)["demo_commands"]
    commands = grounding_commands(plan, demo)
    plan_only = set(plan_commands(plan))
    config, graph, vocabulary, prompts = _grounding_parts(None, args.env_file)
    backend = create_backend(args.backend, config)
    table = load_keyword_table(config.resolve(config.paths.keyword_table))
    cache_dir = Path(args.cache_dir)
    cache = GroundingCache(cache_dir)
    results: dict[str, Any] = {}
    bad = []
    for command in commands:
        outcome = ground(command, graph, vocabulary, backend, cache, None, prompts=prompts,
                         keyword_table=table, floor=config.floor)
        print(f"  {command!r}: {outcome.source} ({outcome.model}, {outcome.latency_s:.1f} s)")
        results[command] = {"source": outcome.source, "latency_s": round(outcome.latency_s, 2),
                            "kind": ("plan+demo" if command in plan_only else "demo")
                            if command in demo else "plan"}
        if command in demo:
            meaning = describe_result(outcome.result)
            results[command].update(meaning)
            constraint = meaning["room_constraint"]
            print(f"      targets: {', '.join(meaning['targets'])}; room_constraint: "
                  f"{', '.join(constraint) if constraint else 'none'}; top rooms: "
                  + ", ".join(f"{room} {prob:.2f}" for room, prob in meaning["top_rooms"]))
        if outcome.source == "fallback":
            bad.append(f"{command!r}: {'; '.join(outcome.errors) or 'fallback'}")
        elif outcome.source == "llm":
            time.sleep(args.pause)  # the free tier allows 15 requests a minute (D-011)
    if bad:
        print("NOT cached (the backend failed, the keyword fallback answered):\n  "
              + "\n  ".join(bad), file=sys.stderr)
        return 1
    manifest = {"created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
                "backend": args.backend, "model": backend.model,
                "demo_commands": list(demo), "commands": results}
    cache_dir.mkdir(parents=True, exist_ok=True)
    (cache_dir / MANIFEST_NAME).write_bytes((json.dumps(manifest, indent=2) + "\n").encode())
    print(f"cached {len(commands)} commands in {cache_dir} (model {backend.model}); commit that "
          f"folder so the other machine can replay it")
    if args.backend == "fake":
        print("WARNING: backend fake: these answers are scripted, not from a model",
              file=sys.stderr)
    return 0


def _quick(ctx: Context, argv: Sequence[str]) -> int:
    env = trial_env(ctx.repo_root, ctx.run_cfg, ctx.machine)
    try:
        done = subprocess.run(ctx.launcher.wrap(argv), capture_output=True, text=True,
                              timeout=90, cwd=ctx.launcher.cwd, env=env, check=False)
    except (subprocess.TimeoutExpired, OSError):
        return 124
    return done.returncode


def preflight(
    args: argparse.Namespace, ctx: Context | None, launcher_error: str | None,
    todo: Sequence[Mapping[str, Any]], grounding_problems: Sequence[str],
) -> list[str]:
    """Problems that would make the run fail. In a dry run nothing is started, so the ROS
    packages are not looked up."""
    problems = list(grounding_problems)
    if launcher_error:
        problems.append(launcher_error)
    for t in todo:
        for key in ("scenario_file", "objects_file"):
            if not (REPO_ROOT / t[key]).is_file():
                problems.append(f"{t['trial_id']}: {t[key]} is missing (run 'plan')")
                break
    if args.detector == "yolo" and not (REPO_ROOT / "models" / "yolov8n.onnx").is_file():
        problems.append("models/yolov8n.onnx is missing (docs/YOLO.md, section 1)")
    if ctx is not None and not args.dry_run:
        for package in ("lang_grounding_ros", "house_sim"):
            if _quick(ctx, ["ros2", "pkg", "prefix", package]) != 0:
                problems.append(f"ROS cannot find {package}: build and source the workspace "
                                f"first (docs/EXPERIMENTS.md, pre-flight checklist)")
    return problems


def select_trials(plan: Mapping[str, Any], args: argparse.Namespace) -> list[Mapping[str, Any]]:
    trials = plan["trials"]
    if args.only:
        wanted = [x.strip() for x in args.only.split(",") if x.strip()]
        known = {t["trial_id"] for t in trials}
        unknown = [w for w in wanted if w not in known]
        if unknown:
            raise PlanError(f"not in the plan: {', '.join(unknown)}")
        return [t for t in trials if t["trial_id"] in wanted]  # --only ignores --shard
    if args.shard:
        index, count = parse_shard(args.shard)
        return shard_trials(trials, index, count)
    return list(trials)


def _print_dry_run(
    todo: Sequence[Mapping[str, Any]], launcher: Launcher | None,
    grounding: GroundingSetup | None, out_dir: Path, args: argparse.Namespace,
    run_cfg: Mapping[str, Any], problems: Sequence[str],
) -> None:
    for t in todo:
        kind = ("ad hoc" if t["experiment"] == "demo"
                else "plausible" if t["plausible"] else "implausible")
        print(f"  {t['trial_id']:<18} {t['strategy']:<8} {t['target']:<11} in {t['room']:<3} "
              f"{kind:<11} clutter {t['clutter_count']}/{t['clutter_seed']}  {t['command']!r}")
    if todo and launcher is not None and grounding is not None:
        first = todo[0]
        cmds = build_commands(first, repo_root=REPO_ROOT, detector=args.detector,
                              trial_dir=out_dir / "trials" / first["trial_id"] / "a1",
                              grounding=grounding, run_cfg=run_cfg, gui=args.gui)
        where = f"cd {launcher.cwd} && " if launcher.cwd else ""
        print(f"commands of the first trial ({first['trial_id']}), as started:")
        for name, argv in cmds.items():
            print(f"  [{name}] {where}{shlex.join(launcher.wrap(argv))}")
    if problems:
        print("dry run: nothing was started; PROBLEMS:")
        print("  " + "\n  ".join(problems))
    else:
        print("dry run: nothing was started; no problems found")


def cmd_run(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    run_cfg = config["run"]
    plan = load_plan(args.plan)
    machine = _machine_name(args.machine)
    selected = select_trials(plan, args)
    if args.gui and len(selected) != 1:
        print(f"--gui shows one trial on the screen: select it with --only <trial_id> (this "
              f"command selects {len(selected)} trials)", file=sys.stderr)
        return 2
    if args.out:
        out_dir = Path(args.out)
    elif args.gui:  # a demonstration never writes into the experiment results
        out_dir = DEMO_DIR / machine
    else:
        out_dir = RESULTS_DIR / (machine + ("-yolo" if args.detector == "yolo" else ""))
    if not out_dir.is_absolute():
        out_dir = REPO_ROOT / out_dir
    if args.gui:  # shown again even if the trial has finished before; no retry on screen
        todo = list(selected)
        run_cfg = {**run_cfg, "retries": 0}
    else:
        todo = pending(selected, read_lines(out_dir / "trials.jsonl"))
    finished = len(selected) - len(todo)
    if args.limit:
        todo = todo[:args.limit]

    launcher, launcher_error = None, None
    try:
        launcher = detect_launcher(args.launcher)
    except LauncherError as exc:
        launcher_error = str(exc)
    grounding, grounding_problems = resolve_grounding(
        args.grounding, grounding_commands(plan, config["demo_commands"]), out_dir, os.environ)
    ctx = None
    if launcher is not None and grounding is not None:
        ctx = Context(REPO_ROOT, launcher, out_dir, args.detector, grounding, run_cfg, machine,
                      cleanup=not args.no_cleanup, gui=args.gui)
    problems = preflight(args, ctx, launcher_error, todo, grounding_problems)

    print(f"plan: {len(plan['trials'])} trials; selected {len(selected)}; already finished "
          f"{finished}; to run {len(todo)}")
    print(f"machine {machine}, detector {args.detector}, grounding {args.grounding}, "
          f"launcher {launcher.describe() if launcher else 'NOT FOUND'}, output {out_dir}")
    if args.dry_run:
        _print_dry_run(todo, launcher, grounding, out_dir, args, run_cfg, problems)
        return 1 if problems else 0
    if problems or ctx is None:
        print("cannot start:\n  " + "\n  ".join(problems), file=sys.stderr)
        return 2
    out_dir.mkdir(parents=True, exist_ok=True)

    done_wall: list[float] = []
    try:
        for i, entry in enumerate(todo, start=1):
            result = run_trial(entry, ctx)
            append_line(out_dir / "trials.jsonl", result)
            done_wall.append(float(result["wall_s"]))
            left = (sum(done_wall) / len(done_wall)) * (len(todo) - i)
            label = result["outcome"] if result["status"] == FINISHED else "INFRA FAILURE"
            source = result["grounding_source"]
            note = f" [{source}]" if source not in (None, "cache", "llm") else ""
            print(f"[{i}/{len(todo)}] {entry['trial_id']}  {label}{note}  "
                  f"{fmt_duration(result['wall_s'])}  ~{fmt_duration(left)} left", flush=True)
            if result["status"] != FINISHED:
                print(f"    {result['infra_reason'][:300]}", flush=True)
    except KeyboardInterrupt:
        print("\ninterrupted; run the same command again to resume", file=sys.stderr)
        return 130
    return 0


def resolve_scenario(name: str, repo_root: Path = REPO_ROOT) -> tuple[str, str]:
    """(scenario file, truth file), relative to the repository root, of a scenario name: a
    generated plan scenario (`e2_e3_p08`, in results/plans/scenarios) or one of house_sim's
    (`demo`, in objects/scenarios with data/objects_<name>.json)."""
    if re.fullmatch(r"[A-Za-z0-9_.-]+", name) is None:
        raise PlanError(f"scenario {name!r}: use a plain name such as demo or e2_e3_p08")
    candidates = [
        (f"results/plans/scenarios/{name}.yaml", f"results/plans/scenarios/objects_{name}.json"),
        (f"ros/house_sim/objects/scenarios/{name}.yaml", f"data/objects_{name}.json")]
    for scenario, truth in candidates:
        if (repo_root / scenario).is_file() and (repo_root / truth).is_file():
            return scenario, truth
    raise PlanError(f"no scenario {name!r}: expected {candidates[0][0]} or {candidates[1][0]} "
                    "together with its truth file")


def demo_entry(args: argparse.Namespace) -> dict[str, Any]:
    """The ad hoc trial of a demo: a plan-style entry without a plan (experiment `demo`)."""
    check_demo_commands([args.command])  # a plain text: it goes to the node as -p command:=...
    if not 0 <= args.clutter_count <= 10:
        raise PlanError("--clutter-count must be between 0 and 10")
    scenario_file, objects_file = resolve_scenario(args.scenario)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    slug = re.sub(r"[^a-z0-9]+", "_", args.command.lower()).strip("_")[:24]
    return {
        "trial_id": f"demo_{stamp}_{args.strategy}_{slug}", "experiment": "demo",
        "placement": "", "strategy": args.strategy, "clutter_count": args.clutter_count,
        "clutter_seed": args.clutter_seed if args.clutter_count else None, "seed": 0,
        "target": "", "plausible": False, "room": "", "command": args.command,
        "scenario": args.scenario, "scenario_file": scenario_file, "objects_file": objects_file,
        "timeout_s": float(args.timeout_s), "no_target_rooms": ["E"]}


def cmd_demo(args: argparse.Namespace) -> int:
    """One ad hoc trial with the Gazebo window and RViz, for a screen recording (D-197). It uses
    the same start-up, readiness, shutdown and cleanup as the plan trials and the cached
    grounding (the same pre-flight check); it writes to results/demo/<machine>/ and never to
    results/e2_e3/."""
    config = load_config(args.config)
    run_cfg = {**config["run"], "retries": 0}  # no second attempt on the screen
    machine = _machine_name(args.machine)
    if args.command is None:  # `demo` with no arguments: a sensible default, said out loud
        args.command = DEFAULT_DEMO_COMMAND
        print(f"no --command given: using the default demo command {args.command!r} "
              f"(strategy {args.strategy}, scenario {args.scenario}, windows on)")
    entry = demo_entry(args)
    out_dir = Path(args.out) if args.out else DEMO_DIR / machine
    if not out_dir.is_absolute():
        out_dir = REPO_ROOT / out_dir
    args.gui = True  # a demo always shows the windows

    launcher, launcher_error = None, None
    try:
        launcher = detect_launcher(args.launcher)
    except LauncherError as exc:
        launcher_error = str(exc)
    grounding, grounding_problems = resolve_grounding(
        args.grounding, [args.command], out_dir, os.environ)
    ctx = None
    if launcher is not None and grounding is not None:
        ctx = Context(REPO_ROOT, launcher, out_dir, args.detector, grounding, run_cfg, machine,
                      cleanup=not args.no_cleanup, gui=True)
    problems = preflight(args, ctx, launcher_error, [entry], grounding_problems)

    print(f"demo {entry['trial_id']}: {args.command!r}, strategy {args.strategy}, scenario "
          f"{args.scenario}, clutter {entry['clutter_count']}/{entry['clutter_seed']}")
    print(f"machine {machine}, detector {args.detector}, grounding {args.grounding}, launcher "
          f"{launcher.describe() if launcher else 'NOT FOUND'}, output {out_dir}")
    if args.command not in config["demo_commands"]:
        print("note: this command is not in demo_commands of configs/e2_e3.json; it runs only if "
              "its answer is in the grounding cache")
    if args.dry_run:
        _print_dry_run([entry], launcher, grounding, out_dir, args, run_cfg, problems)
        return 1 if problems else 0
    if problems or ctx is None:
        print("cannot start:\n  " + "\n  ".join(problems), file=sys.stderr)
        return 2
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        result = run_trial(entry, ctx)
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130
    append_line(out_dir / "trials.jsonl", result)
    label = result["outcome"] if result["status"] == FINISHED else "INFRA FAILURE"
    print(f"{entry['trial_id']}  {label}  {fmt_duration(result['wall_s'])}  record in "
          f"{out_dir / 'trials.jsonl'}", flush=True)
    if result["status"] != FINISHED:
        print(f"    {result['infra_reason'][:300]}", flush=True)
    return 0 if result["status"] == FINISHED else 1


def cmd_merge(args: argparse.Namespace) -> int:
    plan = load_plan(args.plan)
    out_dir = Path(args.out) if args.out else RESULTS_DIR / "merged"
    inputs = [Path(p) for p in args.inputs] if args.inputs else sorted(
        d for d in RESULTS_DIR.glob("*") if d.is_dir() and d.name != "merged")
    sources = []
    for folder in inputs:
        path = folder / "trials.jsonl" if folder.is_dir() else folder
        sources.append((folder.name, read_lines(path)))
    result = merge_lines(plan["trials"], sources)
    merged_path = out_dir / "trials.jsonl"
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(merged_path, "w", encoding="utf-8", newline="\n") as f:
        for item in result.lines:
            f.write(json.dumps(item, ensure_ascii=False, allow_nan=False) + "\n")
    print(f"merged {len(result.lines)} trials from {len(sources)} folders into {merged_path}\n")
    print(format_coverage(coverage(plan, result.lines)))
    print()
    detectors = sorted({str(x.get("detector") or "?") for x in result.lines})
    if len(detectors) > 1:
        print(f"WARNING: the merged lines come from different detectors ({', '.join(detectors)}); "
              f"merge the oracle and the yolo folders separately (--inputs)\n")
    problems = 0
    for title, items in (
            ("duplicated (finished more than once; the earliest was kept)",
             [f"{k} x{v}" for k, v in result.duplicates.items()]),
            ("only infrastructure failures (run them again)", result.infra_only),
            ("missing (no line at all)", result.missing),
            ("not in the plan (left out)", result.unknown)):
        if items:
            problems += len(items)
            print(f"{title}: {', '.join(items)}")
    return 1 if (args.strict and problems) else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m lang_grounding.e23_run",
        description="E2/E3 trial plan, runner and merge (docs/EXPERIMENTS.md).")
    # dest="subcommand": `demo` has an option --command, which would overwrite args.command
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p = sub.add_parser("plan", help="write the deterministic plan and its scenario files")
    p.add_argument("--config", help="settings file (default: configs/e2_e3.json)")
    p.add_argument("--out", help="plan file (default: results/plans/e2_e3_plan.json)")
    p.add_argument("--check", action="store_true",
                   help="only compare the files on disk with the plan built from the settings")

    p = sub.add_parser("warm-cache", help="ground the plan's commands once and cache the answers")
    p.add_argument("--plan")
    p.add_argument("--backend", choices=["gemini", "ollama", "fake"], default="gemini")
    p.add_argument("--env-file", help="env file with GEMINI_API_KEY (default: .env)")
    p.add_argument("--cache-dir", default=str(GROUNDING_CACHE_DIR))
    p.add_argument("--pause", type=float, default=5.0, help="s between model calls")
    p.add_argument("--config",
                   help="settings file with demo_commands (default: configs/e2_e3.json)")

    p = sub.add_parser("demo", help="one ad hoc trial with the Gazebo window and RViz, for a "
                                    "screen recording (results/demo/<machine>/)")
    p.add_argument("--command", default=None,
                   help=f"the command, in quotes (default: {DEFAULT_DEMO_COMMAND!r}, a demo "
                        "command answered from the committed cache)")
    p.add_argument("--strategy", default=DEFAULT_DEMO_STRATEGY,
                   choices=["ours", "nearest", "sweep", "oracle"])
    p.add_argument("--scenario", default="demo",
                   help="demo (the demo scene) or a plan scenario such as e2_e3_p08")
    p.add_argument("--clutter-count", type=int, default=0, help="0 to 10")
    p.add_argument("--clutter-seed", type=int, default=0)
    p.add_argument("--timeout-s", type=float, default=600.0, help="simulated seconds")
    p.add_argument("--detector", choices=["oracle", "yolo"], default="oracle")
    p.add_argument("--out", help="output folder (default: results/demo/<machine>/)")
    p.add_argument("--machine", help="name in the output folder (default: the host name)")
    p.add_argument("--launcher", help="ros, pixi, pixi:<dir> or source:<setup.bash>")
    p.add_argument("--config", help="settings file (default: configs/e2_e3.json)")
    p.add_argument("--grounding", choices=["cache", "fake"], default="cache")
    p.add_argument("--no-cleanup", action="store_true")
    p.add_argument("--dry-run", action="store_true", help="print what would run, start nothing")

    p = sub.add_parser("run", help="run trials of the plan, one after the other")
    p.add_argument("--plan")
    p.add_argument("--config")
    p.add_argument("--shard", help="i/n: part i of n (1-based), e.g. 1/2 and 2/2")
    p.add_argument("--only", help="comma-separated trial ids (ignores --shard)")
    p.add_argument("--limit", type=int, help="run at most this many of the remaining trials")
    p.add_argument("--dry-run", action="store_true", help="print what would run, start nothing")
    p.add_argument("--detector", choices=["oracle", "yolo"], default="oracle")
    p.add_argument("--out", help="output folder (default: results/e2_e3/<machine>/)")
    p.add_argument("--machine", help="name in the output folder (default: the host name)")
    p.add_argument("--launcher", help="ros, pixi, pixi:<dir> or source:<setup.bash>")
    p.add_argument("--grounding", choices=["cache", "fake"], default="cache",
                   help="cache: the committed warm cache; fake: scripted answers, tests only")
    p.add_argument("--no-cleanup", action="store_true",
                   help="do not kill leftover gz/ros2 processes before and after each trial")
    p.add_argument("--gui", action="store_true",
                   help="show the Gazebo window and RViz for ONE trial (needs --only "
                        "<trial_id>); writes to results/demo/<machine>/ and runs it even if it "
                        "has finished")

    p = sub.add_parser("merge", help="combine output folders and print the coverage table")
    p.add_argument("--plan")
    p.add_argument("--inputs", nargs="*", help="output folders or trials.jsonl files")
    p.add_argument("--out", help="output folder (default: results/e2_e3/merged/)")
    p.add_argument("--strict", action="store_true",
                   help="exit 1 if anything is missing, duplicated or unknown")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handlers = {"plan": cmd_plan, "warm-cache": cmd_warm_cache, "run": cmd_run,
                "demo": cmd_demo, "merge": cmd_merge}
    try:
        return handlers[args.subcommand](args)
    except (PlanError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
