"""Tests of the task manager's trial loop (D-160 to D-166). No ROS needed.

The loop (trial.py) lives in the ROS package and the planner (room_order.py) in house_sim, so
both are loaded by path, as the other ROS-side tests do. The robot is a scripted fake.
"""

import importlib
import importlib.util
import json
import math
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from lang_grounding.grounding_output import load_vocabulary
from lang_grounding.oracle_detector import OracleObject, load_objects
from lang_grounding.scene_graph import load_scene_graph

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
PKG = ROOT / "ros" / "lang_grounding_ros"


def _load(name, path, **kwargs):
    spec = importlib.util.spec_from_file_location(name, path, **kwargs)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


room_order = _load("room_order", ROOT / "ros" / "house_sim" / "scripts" / "room_order.py")
_pkg_dir = PKG / "lang_grounding_ros"
_load("lang_grounding_ros", _pkg_dir / "__init__.py", submodule_search_locations=[str(_pkg_dir)])
trial = importlib.import_module("lang_grounding_ros.trial")
TrialConfig, TrialRunner = trial.TrialConfig, trial.TrialRunner

GRAPH = load_scene_graph(DATA / "scene_graph.json")
VOCAB = load_vocabulary()
ROOMS = trial.room_dicts(GRAPH)
OBJECTS = list(load_objects(DATA / "objects_demo.json", VOCAB).objects)
START = (1.65, 6.55, 0.0)  # the entry hall
PRIOR = {"E": 0.05, "K": 0.5, "LR": 0.15, "D": 0.15, "B1": 0.075, "B2": 0.075}
CANDIDATES = ["K", "LR", "D", "B1", "B2"]
BANANA = trial.Seen("banana", 1.0, (0.6, 0.6, 0.02), "K", "oracle", 0.0)


class FakeRobot:
    """A scripted robot: every action takes `step_s` simulated seconds; detections and bumper
    contacts can be delivered during the n-th motion (go_to and spin are counted together)."""

    spin_method = "fake"

    def __init__(self, *, ground=None, inject=None, contacts=None, fail=(), nav_costs=None,
                 touch=None, step_s=5.0, on_touch=None):
        self.t = 1000.0
        self.pos = START
        self.step_s = step_s
        self.ground_result = ground or trial.GroundResult(
            True, ("banana",), PRIOR, (), "llm", 1.1, "fake-model")
        self.inject, self.contacts = inject or {}, contacts or {}
        self.fail, self.nav_costs, self.on_touch = set(fail), nav_costs, on_touch
        self.touch_result = touch or trial.TouchResult(True, "contact", 0.047, 1.0)
        self.calls, self.n_motion = [], 0
        self.inbox = self.collisions = None  # set by run_trial

    def now(self):
        return self.t

    def pose(self):
        return self.pos

    def ground(self, command, timeout_s):
        self.calls.append(("ground", command))
        self.t += 1.0
        if isinstance(self.ground_result, Exception):
            raise self.ground_result
        return self.ground_result

    def travel_costs(self, xy, rooms):
        return self.nav_costs(xy, rooms) if self.nav_costs else None

    def _motion(self, interrupt, reached=True):
        self.n_motion += 1
        self.t += self.step_s
        if self.n_motion in self.inject:
            self.inbox.add(replace(self.inject[self.n_motion], arrival_s=self.t))
        if self.n_motion in self.contacts:
            self.collisions.update(self.contacts[self.n_motion], self.t)
        if interrupt():
            return trial.INTERRUPTED
        return trial.REACHED if reached else trial.FAILED

    def go_to(self, x, y, yaw, *, timeout_s, interrupt):
        self.calls.append(("go_to", round(x, 2), round(y, 2)))
        status = self._motion(interrupt, reached=(round(x, 2), round(y, 2)) not in self.fail)
        if status == trial.REACHED:
            self.pos = (x, y, yaw)
        return status

    def spin(self, *, timeout_s, interrupt):
        self.calls.append(("spin",))
        return self._motion(interrupt)

    def stop(self):
        self.calls.append(("stop",))

    def touch(self, seen, model_name, yaw):
        self.calls.append(("touch", model_name))
        self.t += 10.0
        if self.on_touch:
            self.on_touch(self)
        return self.touch_result


def run_trial(robot, strategy="ours", objects=OBJECTS, **kwargs):
    cfg = TrialConfig(command="find the banana", strategy=strategy, trial_id="t1", **kwargs)
    robot.inbox, robot.collisions = trial.DetectionInbox(), trial.CollisionCounter()
    meter = trial.PathLengthMeter()
    runner = TrialRunner(cfg, ROOMS, robot, room_order, inbox=robot.inbox,
                         collisions=robot.collisions, meter=meter, objects=objects)
    return runner.run()


def counts(robot, kind):
    return sum(1 for c in robot.calls if c[0] == kind)


# ----------------------------------------------------------------- rooms and prior

def test_candidate_rooms_exclude_e_and_the_prior_is_renormalized():
    rooms = trial.candidate_rooms(ROOMS, ("E",))
    assert [r["id"] for r in rooms] == CANDIDATES
    prior = trial.restrict_prior(PRIOR, CANDIDATES)
    assert sum(prior.values()) == pytest.approx(1.0) and prior["K"] == pytest.approx(0.5 / 0.95)
    no_mass = trial.restrict_prior({r: 0.0 for r in PRIOR}, CANDIDATES)
    assert no_mass == {r: 0.2 for r in CANDIDATES}  # uniform if the prior has no mass left
    assert [r["id"] for r in trial.candidate_rooms(ROOMS, ("E", "D"))] == ["K", "LR", "B1", "B2"]
    with pytest.raises(trial.TrialConfigError, match="unknown"):
        trial.candidate_rooms(ROOMS, ("E", "ZZ"))
    with pytest.raises(trial.TrialConfigError, match="every room"):
        trial.candidate_rooms(ROOMS, tuple(r["id"] for r in ROOMS))

    rec = run_trial(FakeRobot())  # in a trial: E is never searched and the logged prior skips it
    assert "E" not in rec["room_order"] and "E" not in rec["prior"]
    assert sum(rec["prior"].values()) == pytest.approx(1.0)
    rec = run_trial(FakeRobot(), no_target_rooms=("E", "D"))
    assert sorted(rec["room_order"]) == ["B1", "B2", "K", "LR"]


def test_ours_follows_the_planner_with_straight_line_costs():
    rooms = trial.candidate_rooms(ROOMS, ("E",))
    prior = trial.restrict_prior(PRIOR, CANDIDATES)
    costs = room_order.straight_line_travel(START[:2], rooms)
    expected = room_order.next_room("ours", rooms, [], costs, prior)
    rec = run_trial(FakeRobot())
    assert rec["room_order"][0] == expected
    assert rec["travel_cost_source"] == "straight_line"
    assert rec["decisions"][0]["cost_source"] == "straight_line"


# ----------------------------------------------------------------- detection and touch

@pytest.mark.parametrize("motion", [1, 2])  # 1: while driving to the viewpoint; 2: while turning
def test_a_detection_cancels_the_motion_and_starts_the_touch(motion):
    robot = FakeRobot(inject={motion: BANANA})
    rec = run_trial(robot)
    assert rec["result"] == trial.FOUND_TOUCHED and rec["failure_reason"] == ""
    assert rec["sim_time_first_detection_s"] == pytest.approx(1.0 + 5.0 * motion)
    kinds = [c[0] for c in robot.calls]
    assert kinds.index("stop") < kinds.index("touch")  # motion cancelled before the touch
    assert robot.n_motion == motion  # nothing was started after the detection
    assert ("touch", "obj_banana_0") in robot.calls  # the object the detection is of
    assert rec["detection"]["label"] == "banana" and rec["touch"]["outcome"] == "contact"
    assert rec["touch"]["model"] == "obj_banana_0" and rec["targets"] == ["banana"]


def test_touch_failure_and_unmatched_detection_are_their_own_end_state():
    failed = trial.TouchResult(False, "unseen", detail="RESULT ...")
    rec = run_trial(FakeRobot(inject={1: BANANA}, touch=failed))
    assert rec["result"] == trial.FOUND_TOUCH_FAILED and rec["failure_reason"] == "touch:unseen"
    far = replace(BANANA, position=(20.0, 20.0, 0.02))
    robot = FakeRobot(inject={1: far})
    rec = run_trial(robot)
    assert rec["result"] == trial.FOUND_TOUCH_FAILED
    assert rec["failure_reason"] == "touch:no_object_match" and counts(robot, "touch") == 0


def test_detection_rules_threshold_any_target_and_stale_detections():
    inbox = trial.DetectionInbox()
    inbox.start(100.0)
    inbox.add(trial.Seen("banana", 0.9, (0, 0, 0), "K", "oracle", 99.0))  # before the trial
    assert inbox.received == 0
    for label, conf, t in [("cup", 0.9, 101.0), ("banana", 0.3, 102.0), ("apple", 0.9, 103.0)]:
        inbox.add(trial.Seen(label, conf, (0, 0, 0), "K", "oracle", t))
    assert inbox.first_qualifying(("banana",), 0.5) is None  # low confidence
    assert inbox.first_qualifying(("book",), 0.5) is None  # not a target
    assert inbox.first_qualifying(("banana", "cup"), 0.5).label == "cup"  # any target counts
    assert inbox.first_qualifying(("apple", "cup"), 0.5).label == "cup"  # the earliest one
    inbox.start(200.0)
    assert inbox.first_qualifying(("cup",), 0.5) is None  # a new trial starts empty

    cups = [OracleObject("obj_cup_0", "cup", "D", (8.2, 0.75, 0.05)),
            OracleObject("obj_cup_1", "cup", "K", (1.0, 1.0, 0.05))]
    assert trial.resolve_target_name("cup", (8.3, 0.8, 0.05), cups, 0.5).name == "obj_cup_0"
    assert trial.resolve_target_name("cup", (4.0, 4.0, 0.05), cups, 0.5) is None  # too far
    assert trial.resolve_target_name("bowl", (8.2, 0.75, 0.05), cups, 0.5) is None
    assert trial.true_room(("teddy bear", "banana"), OBJECTS, CANDIDATES) == "B2"
    assert trial.true_room(("banana",), OBJECTS, ["D"]) is None


def test_detector_field_and_the_detection_source_filter():
    inbox = trial.DetectionInbox(source="oracle")
    inbox.start(0.0)
    inbox.add(replace(BANANA, source="yolo", arrival_s=1.0))  # a stray second detector
    assert inbox.received == 0 and inbox.ignored == 1
    inbox.add(replace(BANANA, arrival_s=2.0))
    assert inbox.received == 1 and inbox.first_qualifying(("banana",), 0.5).source == "oracle"
    anything = trial.DetectionInbox()  # the default accepts every source: behaviour unchanged
    anything.start(0.0)
    anything.add(replace(BANANA, source="yolo", arrival_s=1.0))
    assert anything.received == 1 and anything.ignored == 0

    rec = run_trial(FakeRobot(), detector="oracle", detection_source="oracle")
    assert rec["detector"] == "oracle" and rec["detection_source"] == "oracle"
    assert rec["detections_ignored"] == 0
    assert run_trial(FakeRobot())["detector"] is None  # not stated
    with pytest.raises(trial.TrialConfigError, match="detector"):
        run_trial(FakeRobot(), detector="radar")


# ----------------------------------------------------------------- the search loop

def test_all_rooms_searched_without_success():
    robot = FakeRobot()
    rec = run_trial(robot)
    viewpoints = sum(len(r["viewpoints"]) for r in ROOMS if r["id"] in CANDIDATES)
    assert rec["result"] == trial.NOT_FOUND and rec["failure_reason"] == "all_rooms_searched"
    assert sorted(rec["room_order"]) == sorted(CANDIDATES)  # every room once, E never
    assert counts(robot, "spin") == viewpoints  # a full turn at every viewpoint
    assert set(rec["arrivals"]) == set(CANDIDATES) and rec["rooms_skipped"] == []
    assert rec["sim_time_first_detection_s"] is None and rec["touch"] is None
    assert counts(robot, "ground") == 1
    assert [trial.EXIT_CODES[r] for r in (trial.FOUND_TOUCHED, trial.FOUND_TOUCH_FAILED,
                                          trial.NOT_FOUND, trial.TIMEOUT)] == [0, 0, 0, 0]


def test_timeouts_end_the_trial_and_stop_the_robot():
    robot = FakeRobot(step_s=100.0)
    rec = run_trial(robot, timeout_s=250.0)
    assert rec["result"] == trial.TIMEOUT and rec["failure_reason"] == "timeout"
    assert robot.calls[-1] == ("stop",) and rec["sim_time_finish_s"] >= 250.0
    ticks = iter([0.0] + [10_000.0] * 1000)  # the real clock jumps while the simulation stands
    cfg = TrialConfig(command="find the banana", trial_id="t1")
    robot = FakeRobot()
    robot.inbox, robot.collisions = trial.DetectionInbox(), trial.CollisionCounter()
    runner = TrialRunner(cfg, ROOMS, robot, room_order, inbox=robot.inbox,
                         collisions=robot.collisions, meter=trial.PathLengthMeter(),
                         wall_clock=lambda: next(ticks))
    assert runner.run()["result"] == trial.TIMEOUT


def test_grounding_failure_or_a_crash_is_the_error_end_state():
    failed = trial.GroundResult(False, error="timed out after 20 s")
    rec = run_trial(FakeRobot(ground=failed))
    assert rec["result"] == trial.ERROR and rec["failure_reason"].startswith("grounding_failed")
    assert rec["grounding"]["success"] is False and trial.EXIT_CODES[trial.ERROR] == 1
    robot = FakeRobot(ground=RuntimeError("boom"))
    rec = run_trial(robot)  # an exception never escapes the trial
    assert rec["result"] == trial.ERROR and "RuntimeError: boom" in rec["failure_reason"]
    assert robot.calls[-1] == ("stop",)
    with pytest.raises(trial.TrialConfigError, match="strategy"):
        run_trial(FakeRobot(), strategy="random")


def test_baseline_strategies_use_the_same_targets_and_their_own_order():
    sweep = run_trial(FakeRobot(), "sweep")
    assert sweep["room_order"] == ["K", "LR", "D", "B2", "B1"]  # the planner's sweep, without E
    cheap_lr = {"K": 50.0, "LR": 1.0, "D": 60.0, "B1": 70.0, "B2": 80.0}
    nearest = run_trial(FakeRobot(nav_costs=lambda xy, rooms: dict(cheap_lr)), "nearest")
    assert nearest["room_order"][0] == "LR" and nearest["travel_cost_source"] == "nav2"
    teddy = trial.GroundResult(True, ("teddy bear",), PRIOR, (), "llm", 1.0, "fake-model")
    robot = FakeRobot(ground=teddy)
    oracle = run_trial(robot, "oracle")
    assert oracle["room_order"][0] == "B2"  # the room that really holds the teddy bear
    assert counts(robot, "ground") == 1 and oracle["targets"] == ["teddy bear"]
    assert oracle["targets_source"] == "ground_command"
    absent = run_trial(FakeRobot(), "oracle", objects=[])
    assert any("oracle" in n for n in absent["notes"])  # no truth: nearest instead


def test_unreachable_viewpoints_are_skipped_and_so_are_rooms_without_one():
    k = next(r for r in ROOMS if r["id"] == "K")["viewpoints"]
    d = next(r for r in ROOMS if r["id"] == "D")["viewpoints"]
    fail = {(round(k[0][0], 2), round(k[0][1], 2))} | {(round(x, 2), round(y, 2)) for x, y in d}
    robot = FakeRobot(fail=fail)
    rec = run_trial(robot)
    viewpoints = sum(len(r["viewpoints"]) for r in ROOMS if r["id"] in CANDIDATES)
    assert rec["rooms_skipped"] == ["D"] and "D" in rec["room_order"]
    assert "K" in rec["arrivals"] and "D" not in rec["arrivals"]  # K still got its other viewpoint
    assert counts(robot, "spin") == viewpoints - len(d) - 1
    assert rec["result"] == trial.NOT_FOUND


# ------------------------------------------------------------ collisions, touch output, records

def test_collisions_count_episodes_and_not_the_final_touch_contact():
    c = trial.CollisionCounter(hold_s=0.3)
    for t in (1.0, 1.1, 1.2):
        c.update({"wall_3"}, t)
    assert c.count == 1  # one contact episode, however long
    c.update({"wall_3"}, 2.0)
    c.update({"clutter_box_0"}, 2.0)
    c.update({"obj_cup_0"}, 3.0)  # bumping the target before the touch step does count
    assert c.count == 4
    c.ignore({"obj_cup_0"})
    c.update({"obj_cup_0"}, 9.0)  # the touch itself does not
    assert c.count == 4
    c.update({"wall_1"}, 9.0)
    assert c.count == 5

    def during_touch(robot):
        robot.collisions.update({"obj_banana_0", "wall_2"}, robot.t)

    robot = FakeRobot(inject={2: BANANA}, contacts={1: {"clutter_box_0"}}, on_touch=during_touch)
    rec = run_trial(robot)
    assert rec["collisions"] == 2 and rec["collision_models"] == ["clutter_box_0", "wall_2"]
    meter = trial.PathLengthMeter()
    for i in range(41):  # 1.0 m in 0.025 m steps: about 0.25 m/s sampled at 10 Hz
        meter.update(0.025 * i, 0.0)
    meter.update(1.4, 0.0)  # a late sample: 0.4 m is still driving
    meter.update(6.0, 3.0)  # a pose jump of almost 6 m (reset or teleport): not driving
    for i in range(1, 21):  # 0.5 m more, measured from the new pose
        meter.update(6.0 + 0.025 * i, 3.0)
    assert meter.length == pytest.approx(1.9)


def test_touch_output_is_parsed_and_the_gazebo_check_decides():
    result = ("RESULT obj_cup_0: SUCCEEDED (depth); front-to-target gap 0.136 m, bearing error "
              "2.3 deg; depth sightings 12, estimate moved 0.050 m from the AMCL-based start\n")
    truth_pass = "TRUTH obj_cup_0: gap 0.136 m, bearing 2.1 deg, PASS (Gazebo pose 1.0 2.0 0.3)\n"
    got = trial.parse_touch_output("noise\n" + result + truth_pass, 0)
    assert got.success and got.outcome == "depth"
    assert (got.gap_m, got.bearing_deg) == (0.136, 2.3)
    assert got.truth == {"pass": True, "gap_m": 0.136, "bearing_deg": 2.1}
    failed_truth = truth_pass.replace("PASS", "FAIL")
    bad = trial.parse_touch_output(result + failed_truth, 0)
    assert not bad.success and bad.outcome == "truth_fail"  # the controller's claim is not enough
    assert trial.parse_touch_output(result + failed_truth, 0, truth=False).success
    assert trial.parse_touch_output(result + "TRUTH obj_cup_0: no Gazebo pose\n", 0).success
    unseen = trial.parse_touch_output(result.replace("SUCCEEDED (depth)", "FAILED (unseen)"), 1)
    assert not unseen.success and unseen.outcome == "unseen"
    assert trial.parse_touch_output("RESULT x: FAILED (no standoff reached)\n", 1).gap_m is None
    assert trial.parse_touch_output("Traceback ...", 1).outcome == "no_result"
    cmd = trial.build_touch_command(["ros2", "run", "house_sim", "touch_target.py"], "obj_cup_0",
                                    "cup", (8.2, 0.75, 0.05), 0.0, 120.0, 60.0, True)
    assert cmd[:4] == ["ros2", "run", "house_sim", "touch_target.py"]
    assert cmd[cmd.index("--name") + 1] == "obj_cup_0" and cmd[cmd.index("--label") + 1] == "cup"
    i = cmd.index("--position")
    assert cmd[i + 1:i + 4] == ["8.2000", "0.7500", "0.0500"]
    assert "--no-back-off" in cmd and cmd[-1] == "--truth"


def test_the_trial_record_is_one_strict_json_line_with_the_logged_fields(tmp_path):
    costs = {"K": math.inf, "LR": 5.0, "D": 9.0, "B1": 12.0, "B2": 14.0}
    rec = run_trial(FakeRobot(nav_costs=lambda xy, rooms: dict(costs), inject={3: BANANA}))
    path = tmp_path / "out" / "trials.jsonl"
    trial.write_record(path, rec)
    trial.write_record(path, rec)
    lines = path.read_text().splitlines()
    assert len(lines) == 2
    loaded = json.loads(json.dumps(rec, allow_nan=False))  # no inf or nan anywhere
    assert json.loads(lines[0]) == loaded
    for key in ("trial_id", "strategy", "command", "targets", "grounding", "prior", "room_order",
                "arrivals", "sim_time_first_detection_s", "sim_time_finish_s", "path_length_m",
                "collisions", "result", "failure_reason", "touch", "spin_method"):
        assert key in loaded, key
    assert loaded["grounding"]["source"] == "llm" and loaded["grounding"]["latency_s"] == 1.1
    assert loaded["decisions"][0]["travel_m"]["K"] is None  # infinite cost, written as null
    assert trial.summary_line(rec).startswith("TRIAL t1 ours: found_touched in ")


def test_task_manager_is_registered_and_touch_target_takes_a_position():
    setup_py = (PKG / "setup.py").read_text()
    assert "task_manager_node = lang_grounding_ros.task_manager_node:main" in setup_py
    assert "launch/task_manager.launch.py" in setup_py
    node = (PKG / "lang_grounding_ros" / "task_manager_node.py").read_text()
    for needle in ('"/semantic/detections"', '"/ground_command"', '"/bumper"', "room_order"):
        assert needle in node
    touch = (ROOT / "ros" / "house_sim" / "scripts" / "touch_target.py").read_text()
    for needle in ('"--position"', '"--label"', '"--yaw"', '"--name", required=True'):
        assert needle in touch  # the new options, and --name is still required as before
