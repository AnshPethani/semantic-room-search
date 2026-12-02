"""Tests of the E2/E3 runner's logic (D-191 to D-194): classification, resume, merge, coverage,
launcher, commands, readiness checks and the offline grounding cache. No ROS, no simulation."""

import json
import os
from pathlib import Path

import pytest

from lang_grounding import e23_plan as ep
from lang_grounding import e23_run as er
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


def line(trial_id, status=FINISHED, outcome="found_touched", when="2026-12-01T10:00:00+00:00"):
    return {"trial_id": trial_id, "status": status, "detector": "oracle",
            "outcome": outcome if status == FINISHED else None, "finished_utc": when}


# ----------------------------------------------------------------- outcomes and resume

def test_classification_separates_task_outcomes_from_infrastructure_failures():
    for result in ("found_touched", "found_touch_failed", "not_found", "timeout"):
        assert classify(0, {"result": result}) == (FINISHED, result, "")
    failed_grounding = {"result": "error", "failure_reason": "grounding_failed: timed out"}
    assert classify(1, failed_grounding) == (FINISHED, "grounding_failed", "")  # a failed trial
    status, outcome, why = classify(1, {"result": "error", "failure_reason": "exception: boom"})
    assert (status, outcome) == (INFRA, None) and "boom" in why
    status, outcome, why = classify(2, None, "ERROR: no TF map -> base_link")
    assert (status, outcome) == (INFRA, None) and "exit code 2" in why and "no TF" in why


def test_resume_skips_finished_trials_and_survives_a_torn_line(tmp_path):
    path = tmp_path / "trials.jsonl"
    assert read_lines(path) == []
    append_line(path, line("a"))
    append_line(path, line("b", INFRA))
    with open(path, "a", encoding="utf-8") as f:
        f.write('{"trial_id": "c", "sta')  # the machine crashed in the middle of a write
    assert [x["trial_id"] for x in read_lines(path)] == ["a", "b"]
    trials = [{"trial_id": t} for t in "abcd"]
    assert [t["trial_id"] for t in pending(trials, read_lines(path))] == ["b", "c", "d"]
    append_line(path, line("b"))  # b finished on a second try, on a fresh line after the torn one
    assert [t["trial_id"] for t in pending(trials, read_lines(path))] == ["c", "d"]
    assert pending(trials, read_lines(path) + [line("c"), line("d")]) == []  # nothing duplicated


# ----------------------------------------------------------------- merge and coverage

PLAN = {
    "config": {"e2": {"strategies": ["ours", "nearest"]}},
    "e3": {"clutter_levels": [0, 5], "level0_trial_ids": ["e2_p01_ours"]},
    "trials": [
        {"trial_id": "e2_p01_ours", "experiment": "e2", "strategy": "ours", "clutter_count": 0},
        {"trial_id": "e2_p01_nearest", "experiment": "e2", "strategy": "nearest",
         "clutter_count": 0},
        {"trial_id": "e2_p02_ours", "experiment": "e2", "strategy": "ours", "clutter_count": 0},
        {"trial_id": "e2_p02_nearest", "experiment": "e2", "strategy": "nearest",
         "clutter_count": 0},
        {"trial_id": "e3_c5_s1_p01", "experiment": "e3", "strategy": "ours", "clutter_count": 5},
    ],
}


def test_coverage_never_counts_infrastructure_failures_as_task_failures():
    lines = [line("e2_p01_ours"), line("e2_p01_nearest", outcome="timeout"),
             line("e2_p02_ours", INFRA), line("e3_c5_s1_p01")]
    rows = {r["group"]: r for r in coverage(PLAN, lines)}
    ours = rows["E2 ours"]
    assert (ours["planned"], ours["finished"]) == (2, 1)
    assert (ours["infra_failure"], ours["missing"]) == (1, 0)  # the infrastructure failure
    assert (ours["found_touched"], ours["task_failures"], ours["success_rate"]) == (1, 0, 1.0)
    nearest = rows["E2 nearest"]  # one timeout is a task failure; the other trial is missing
    assert (nearest["finished"], nearest["task_failures"], nearest["missing"]) == (1, 1, 1)
    assert rows["E3 clutter 0"]["found_touched"] == 1  # level 0 is the E2 ours trial of p01
    assert rows["E3 clutter 5"]["finished"] == 1
    assert "infrastructure failures are not task failures" in format_coverage(list(rows.values()))
    assert ours["detector"] == "oracle" and "detector" in format_coverage(list(rows.values()))
    mixed = coverage(PLAN, [*lines, {**line("e2_p02_nearest"), "detector": "yolo"}])
    assert {r["group"]: r for r in mixed}["E2 nearest"]["detector"] == "oracle+yolo"
    assert "mixes lines of different detectors" in format_coverage(mixed)


def test_merge_combines_folders_and_reports_duplicates_unknown_and_missing_ids():
    a = [line("e2_p01_ours", when="2026-12-01T10:00:00+00:00"), line("e2_p02_ours", INFRA),
         line("e2_p02_nearest", INFRA)]
    b = [line("e2_p01_ours", when="2026-12-01T11:00:00+00:00"), line("e2_p02_ours"),
         line("not_in_the_plan")]
    result = merge_lines(PLAN["trials"], [("mac", a), ("wsl", b)])
    by_id = {x["trial_id"]: x for x in result.lines}
    assert by_id["e2_p01_ours"]["source_folder"] == "mac"  # the earliest finished line wins
    assert result.duplicates == {"e2_p01_ours": 2}
    assert by_id["e2_p02_ours"]["status"] == FINISHED  # finished beats an infrastructure failure
    assert by_id["e2_p02_ours"]["source_folder"] == "wsl"
    assert result.infra_only == ["e2_p02_nearest"]  # only an infrastructure failure: run again
    assert result.unknown == ["not_in_the_plan"]
    assert result.missing == ["e2_p01_nearest", "e3_c5_s1_p01"]
    assert [x["trial_id"] for x in result.lines] == [  # plan order, one line per trial
        "e2_p01_ours", "e2_p02_ours", "e2_p02_nearest"]


# ----------------------------------------------------------------- launcher, commands, readiness

ENTRY = {
    "trial_id": "e3_c5_s1_p01", "scenario": "e2_e3_p01", "strategy": "ours", "seed": 42,
    "scenario_file": "results/plans/scenarios/e2_e3_p01.yaml",
    "objects_file": "results/plans/scenarios/objects_e2_e3_p01.json", "clutter_count": 5,
    "clutter_seed": 1, "command": "find the cup", "timeout_s": 600.0, "no_target_rooms": ["E"]}


def test_launcher_detection_commands_and_environment(tmp_path):
    deep = tmp_path / "a" / "b" / "repo"  # no ros_sim next to it
    workspace = tmp_path / "ros_sim"
    workspace.mkdir()
    (workspace / "pixi.toml").write_text("")
    def anywhere(name):
        return f"/usr/bin/{name}"

    def nothing(name):
        return None

    sourced = er.detect_launcher(env={"ROS_DISTRO": "jazzy"}, repo_root=deep, home=tmp_path,
                                 which=anywhere)
    assert sourced.kind == "ros" and sourced.wrap(["ros2", "topic", "list"]) == [
        "ros2", "topic", "list"]  # WSL: a sourced shell runs the command as it is
    pixi = er.detect_launcher(env={"ROS_SIM_DIR": str(workspace)}, repo_root=deep, home=tmp_path,
                              which=anywhere)
    assert pixi.kind == "pixi" and pixi.cwd == workspace  # Mac
    assert pixi.wrap(["ros2", "run", "a b"]) == [
        "pixi", "run", "bash", "-c", "source install/setup.bash && exec ros2 run 'a b'"]
    assert er.detect_launcher("source:/opt/x/setup.bash", env={}, which=nothing).wrap(["ls"]) == [
        "bash", "-c", "source /opt/x/setup.bash && exec ls"]
    with pytest.raises(er.LauncherError, match="no ROS 2"):
        er.detect_launcher(env={}, repo_root=deep, home=tmp_path, which=nothing)
    with pytest.raises(er.LauncherError, match="--launcher"):
        er.detect_launcher("docker", env={}, which=anywhere)

    grounding = er.GroundingSetup("cache", "gemini", "model-x", tmp_path / "cache")
    cmds = er.build_commands(ENTRY, repo_root=tmp_path, detector="oracle",
                             trial_dir=tmp_path / "a1", grounding=grounding,
                             run_cfg=ep.RUN_DEFAULTS)
    sim = cmds["sim"]
    assert sim[:4] == ["ros2", "launch", "house_sim", "trial.launch.py"]
    assert {"gui:=false", "rviz:=false", "clutter_count:=5", "clutter_seed:=1"} <= set(sim)
    assert f"scenario:={tmp_path / ENTRY['scenario_file']}" in sim  # an absolute file
    assert "max_range:=3.0" in cmds["detector"] and "oracle_detector_node" in cmds["detector"]
    task = cmds["task_manager"]
    assert {"command:=find the cup", "strategy:=ours", "trial_id:=e3_c5_s1_p01",
            "no_target_rooms:=E", "timeout_s:=600.0", f"output_dir:={tmp_path / 'a1'}"} <= set(task)
    assert {"detector:=oracle", "detection_source:=oracle"} <= set(task)  # no stray detector
    assert {"backend:=gemini", f"cache_dir:={tmp_path / 'cache'}"} <= set(cmds["ground"])
    yolo_cmds = er.build_commands(ENTRY, repo_root=tmp_path, detector="yolo",
                                  trial_dir=tmp_path / "a1", grounding=grounding,
                                  run_cfg=ep.RUN_DEFAULTS)
    assert {"detector:=yolo", "detection_source:=yolo"} <= set(yolo_cmds["task_manager"])
    yolo = yolo_cmds["detector"]
    assert "yolo_detector_node" in yolo and "image_qos_reliability:=reliable" in yolo
    assert not any("oracle" in word for word in yolo)

    # PATH built with this OS's separator and path style, so the test also passes on Windows
    venv_bin = str(Path("/x/.venv") / "bin")
    env = er.trial_env(tmp_path, ep.RUN_DEFAULTS, "mac", extra={"K": "v"}, base={
        "PATH": os.pathsep.join([venv_bin, "/usr/bin"]), "VIRTUAL_ENV": "/x/.venv",
        "PYTHONPATH": "/old"})
    assert "VIRTUAL_ENV" not in env and env["PATH"] == "/usr/bin" and env["K"] == "v"
    assert env["PYTHONPATH"].split(os.pathsep) == [
        str(tmp_path / "src"), str(tmp_path / "ros" / "house_sim" / "scripts"), "/old"]
    assert env["GZ_PARTITION"] == "e23-mac" and env["ROS_AUTOMATIC_DISCOVERY_RANGE"] == "LOCALHOST"


def test_readiness_checks_with_a_fake_ros_cli():
    topics = " ".join(er.REQUIRED_TOPICS)

    def ros(topic_out, lifecycle_out):
        def run(argv):
            return (0, topic_out) if argv[:3] == ["ros2", "topic", "list"] else (0, lifecycle_out)
        return run

    assert er.check_sim_ready(ros(topics, "active [3]")) is None
    assert "topics missing" in er.check_sim_ready(ros("/clock /scan", "active [3]"))
    assert "not active" in er.check_sim_ready(ros(topics, "inactive [2]"))  # not "active"

    listing = "Available models:\n    - waffle\n    - obj_cup_0\n    - clutter_box_0\n"

    def gz(argv):
        return 0, listing

    def listed(argv):
        return 0, "/a /ground_command"

    assert er.check_models(gz, {"obj_cup_0"}, 1) is None
    assert "not spawned" in er.check_models(gz, {"obj_cup_0", "obj_bowl_0"}, 0)
    assert "clutter" in er.check_models(gz, {"obj_cup_0"}, 3)
    assert er.check_models(lambda argv: (1, ""), {"x"}, 0) == "no gz"  # no gz command here
    assert er.check_listed(listed, ["ros2", "service", "list"], "/ground_command") is None
    assert "not listed" in er.check_listed(listed, ["ros2", "service", "list"], "/other")


# ----------------------------------------------------------------- grounding without a key

def test_the_grounding_cache_is_warmed_checked_and_replayed_without_a_key(tmp_path):
    plan = {"version": 1, "trials": [
        {"trial_id": "t1", "command": "find the cup"},
        {"trial_id": "t2", "command": "find the cup"},
        {"trial_id": "t3", "command": "where is the book?"}]}
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan))
    cache = tmp_path / "cache"
    code = er.main(["warm-cache", "--plan", str(plan_path), "--backend", "fake",
                    "--cache-dir", str(cache), "--pause", "0"])
    assert code == 0 and (cache / "MANIFEST.json").is_file()
    commands = er.plan_commands(plan)
    assert commands == ["find the cup", "where is the book?"]  # each text once

    setup, problems = er.resolve_grounding("cache", commands, tmp_path, {}, cache_dir=cache)
    assert problems == [] and (setup.mode, setup.backend) == ("cache", "fake")
    _, problems = er.resolve_grounding("cache", [*commands, "find the apple"], tmp_path, {},
                                       cache_dir=cache)
    assert len(problems) == 1 and "find the apple" in problems[0]  # not warmed: reported
    setup, problems = er.resolve_grounding("cache", commands, tmp_path, {},
                                           cache_dir=tmp_path / "empty")
    assert setup is None and "warm-cache" in problems[0]

    gemini = tmp_path / "gemini"  # a Gemini manifest: no key on this machine, a placeholder
    gemini.mkdir()
    (gemini / "MANIFEST.json").write_text(json.dumps({"backend": "gemini", "model": "m-1"}))
    setup, _ = er.resolve_grounding("cache", commands, tmp_path, {}, cache_dir=gemini)
    assert setup.env == {"GEMINI_MODEL": "m-1", "GEMINI_API_KEY": er.PLACEHOLDER_KEY}
    setup, _ = er.resolve_grounding("cache", commands, tmp_path, {"GEMINI_API_KEY": "real"},
                                    cache_dir=gemini)
    assert setup.env == {"GEMINI_MODEL": "m-1"}  # a real key is left alone
    assert Path(er.GROUNDING_CACHE_DIR).name == "grounding_cache"


# ----------------------------------------------------------------- demo mode (D-197)

def test_demo_and_gui_arguments_and_the_demo_commands_in_the_preflight(tmp_path, capsys):
    parser = er.build_parser()
    demo = parser.parse_args(["demo", "--command", "find the remote", "--strategy", "ours"])
    assert (demo.scenario, demo.clutter_count, demo.clutter_seed) == ("demo", 0, 0)
    assert (demo.detector, demo.dry_run, demo.grounding) == ("oracle", False, "cache")
    with pytest.raises(SystemExit):  # a strategy that does not exist
        parser.parse_args(["demo", "--command", "x", "--strategy", "random"])
    bare = parser.parse_args(["demo"])  # no arguments: the default is filled in by cmd_demo
    assert (bare.command, bare.strategy) == (None, er.DEFAULT_DEMO_STRATEGY)
    entry = er.demo_entry(parser.parse_args(
        ["demo", "--command", "find the remote", "--strategy", "sweep", "--clutter-count", "5",
         "--clutter-seed", "2"]))
    assert (entry["experiment"], entry["strategy"], entry["clutter_seed"]) == ("demo", "sweep", 2)
    assert entry["scenario_file"].endswith("scenarios/demo.yaml")
    assert entry["objects_file"] == "data/objects_demo.json"
    for args, match in ((["--command", "find: the cup"], "demo command"),
                        (["--command", "find the cup", "--scenario", "no_such"], "no scenario")):
        with pytest.raises(ep.PlanError, match=match):
            er.demo_entry(parser.parse_args(["demo", "--strategy", "ours", *args]))

    # the default is headless and unchanged; the windows only with gui=True
    assert parser.parse_args(["run"]).gui is False
    grounding = er.GroundingSetup("cache", "gemini", "model-x", tmp_path / "cache")
    headless = er.build_commands(ENTRY, repo_root=tmp_path, detector="oracle",
                                 trial_dir=tmp_path / "a1", grounding=grounding,
                                 run_cfg=ep.RUN_DEFAULTS)["sim"]
    shown = er.build_commands(ENTRY, repo_root=tmp_path, detector="oracle",
                              trial_dir=tmp_path / "a1", grounding=grounding,
                              run_cfg=ep.RUN_DEFAULTS, gui=True)["sim"]
    assert {"gui:=false", "rviz:=false"} <= set(headless)
    assert {"gui:=true", "rviz:=true"} <= set(shown) and not {"gui:=false"} & set(shown)

    # --gui shows one trial: several are refused before anything starts
    plan = {"version": 1, "trials": [{"trial_id": "t1", "command": "find the cup"},
                                     {"trial_id": "t2", "command": "find the cup"}]}
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan))
    assert er.main(["run", "--plan", str(plan_path), "--only", "t1,t2", "--gui"]) == 2
    assert "--gui shows one trial" in capsys.readouterr().err
    assert er.main(["run", "--plan", str(plan_path), "--gui"]) == 2  # no --only: two trials

    # warm-cache grounds the demo commands too, prints what they mean and lists them
    settings = json.loads((Path(__file__).resolve().parents[1] / "configs" / "e2_e3.json")
                          .read_text())
    settings["demo_commands"] = ["find the remote"]
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(json.dumps(settings))
    cache = tmp_path / "cache"
    assert er.main(["warm-cache", "--plan", str(plan_path), "--backend", "fake", "--pause", "0",
                    "--cache-dir", str(cache), "--config", str(settings_path)]) == 0
    printed = capsys.readouterr().out
    assert "targets:" in printed and "room_constraint:" in printed and "top rooms:" in printed
    manifest = json.loads((cache / "MANIFEST.json").read_text())
    assert manifest["demo_commands"] == ["find the remote"]
    assert manifest["commands"]["find the remote"]["kind"] == "demo"
    assert manifest["commands"]["find the remote"]["targets"]  # kept for a human to check

    commands = er.grounding_commands(plan, ["find the remote"])
    assert commands == ["find the cup", "find the remote"]
    assert er.resolve_grounding("cache", commands, tmp_path, {}, cache_dir=cache)[1] == []
    _, problems = er.resolve_grounding("cache", [*commands, "I'm thirsty"], tmp_path, {},
                                       cache_dir=cache)
    assert len(problems) == 1 and "I'm thirsty" in problems[0]  # a demo command that is not cached


def _nothing_can_start(monkeypatch, tmp_path):
    """No trial and no process of any kind (also not the pre-flight's ros2 call), and neither
    ROS nor the grounding cache is needed on the machine that runs the tests."""
    def forbidden(*args, **kwargs):
        raise AssertionError("a dry run started something")

    monkeypatch.setattr(er, "run_trial", forbidden)
    monkeypatch.setattr(er, "_quick", forbidden)
    monkeypatch.setattr(er.subprocess, "Popen", forbidden)
    monkeypatch.setattr(er.subprocess, "run", forbidden)
    monkeypatch.setattr(er, "detect_launcher", lambda override=None, **kw: er.Launcher("ros"))
    monkeypatch.setattr(
        er, "resolve_grounding",
        lambda mode, commands, out_dir, env, **kw: (
            er.GroundingSetup("cache", "fake", "m", tmp_path / "cache"), []))


def test_demo_with_no_arguments_uses_the_default_command(tmp_path, monkeypatch, capsys):
    _nothing_can_start(monkeypatch, tmp_path)
    code = er.main(["demo", "--dry-run", "--out", str(tmp_path / "demo_out"), "--machine", "t"])
    printed = capsys.readouterr().out
    assert code == 0 and "no --command given" in printed
    assert "'find me food'" in printed and "strategy ours" in printed
    assert "gui:=true" in printed and "nothing was started" in printed
    assert er.DEFAULT_DEMO_COMMAND in ep.load_config(None)["demo_commands"]  # it is cached
    # with arguments nothing changes: no default note, the given command is used
    er.main(["demo", "--command", "find the remote", "--strategy", "sweep", "--dry-run",
             "--out", str(tmp_path / "demo_out"), "--machine", "t"])
    printed = capsys.readouterr().out
    assert "no --command given" not in printed and "'find the remote'" in printed
    assert "strategy sweep" in printed


def test_main_dispatches_demo_and_run_gui_dry_runs_without_starting_anything(
        tmp_path, monkeypatch, capsys):
    """Regression: the subparsers' dest was "command", which the demo option --command then
    overwrote, so main() raised KeyError: "I'm thirsty". These go through main() itself."""
    _nothing_can_start(monkeypatch, tmp_path)

    code = er.main(["demo", "--command", "I'm thirsty", "--strategy", "ours", "--dry-run",
                    "--out", str(tmp_path / "demo_out"), "--machine", "t"])
    printed = capsys.readouterr().out
    assert code == 0
    assert "I'm thirsty" in printed and "gui:=true" in printed and "rviz:=true" in printed
    assert "nothing was started" in printed

    # run --only <id> --gui --dry-run: a one-trial plan whose scenario files exist in the repo
    entry = er.demo_entry(er.build_parser().parse_args(
        ["demo", "--command", "find the remote", "--strategy", "ours"]))
    entry.update(trial_id="e2_p01_ours", experiment="e2")
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps({"version": 1, "trials": [entry]}))
    code = er.main(["run", "--plan", str(plan_path), "--only", "e2_p01_ours", "--gui",
                    "--dry-run", "--out", str(tmp_path / "run_out"), "--machine", "t"])
    printed = capsys.readouterr().out
    assert code == 0
    assert "e2_p01_ours" in printed and "gui:=true" in printed and "rviz:=true" in printed
    assert not (tmp_path / "run_out").exists() and not (tmp_path / "demo_out").exists()
