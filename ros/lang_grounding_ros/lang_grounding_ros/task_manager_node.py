"""The task manager: runs one search trial and exits (D-160 to D-166).

Thin: the decisions are in trial.py. This file is the robot side: Nav2, TF, the /ground_command
client, /semantic/detections, /bumper and the touch_target.py process.

    ros2 run lang_grounding_ros task_manager_node --ros-args \
        -p command:="find the banana" -p strategy:=ours -p trial_id:=t001

Needs house_nav.launch.py (or trial.launch.py), the /ground_command node and the oracle detector
running. Exit code: 0 for a completed trial (found and touched, touch failed, not found, timeout),
1 if the trial ended in the "error" state (a record is written), 2 for bad inputs or when the
other nodes are not there. The record goes to <output_dir>/trials.jsonl, one line per trial.
"""

from __future__ import annotations

import itertools
import math
import shlex
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import rclpy
from geometry_msgs.msg import PoseStamped, TwistStamped
from nav2_simple_commander.robot_navigator import BasicNavigator, TaskResult
from rclpy.parameter import Parameter
from rclpy.time import Time
from ros_gz_interfaces.msg import Contacts
from semantic_msgs.msg import Detection
from semantic_msgs.srv import GroundCommand
from tf2_ros import Buffer, TransformException, TransformListener

try:
    import room_order

    from lang_grounding.config import REPO_ROOT
    from lang_grounding.grounding_output import load_vocabulary
    from lang_grounding.oracle_detector import load_objects
    from lang_grounding.scene_graph import load_scene_graph

    from .trial import (
        EXIT_CODES,
        FAILED,
        INTERRUPTED,
        REACHED,
        TIMED_OUT,
        CollisionCounter,
        DetectionInbox,
        GroundResult,
        PathLengthMeter,
        Seen,
        TouchResult,
        TrialConfig,
        TrialRunner,
        build_touch_command,
        parse_touch_output,
        room_dicts,
        summary_line,
        write_record,
    )
except ImportError as exc:  # the library or the planner is not on the Python path
    raise ImportError(
        "cannot import lang_grounding or room_order "
        f"({exc}); PYTHONPATH needs <repo>/src and <repo>/ros/house_sim/scripts, see docs/ROS.md"
    ) from exc

ROBOT_MODEL = "waffle"  # Gazebo model name of the robot; its own links are not collisions
SPIN_RATE = 0.6  # rad/s of the cmd_vel turn
PARAMETERS = {
    "command": "",
    "strategy": "ours",             # ours, nearest, sweep or oracle
    "scenario": "demo",
    "trial_id": "",
    "seed": 0,                      # recorded only
    "timeout_s": 600.0,             # simulated seconds for the whole trial
    "wall_timeout_s": 1800.0,       # real seconds
    "output_dir": "",               # empty: <repo>/results/trials
    "objects_file": "",             # empty: <repo>/data/objects_<scenario>.json
    "scene_graph_file": "",         # empty: <repo>/data/scene_graph.json
    "vocabulary_file": "",          # empty: <repo>/configs/vocabulary.json
    "no_target_rooms": "E",         # comma-separated room IDs that are never searched
    "confidence_threshold": 0.5,
    "detector": "",                 # "oracle" or "yolo": recorded in the trial record
    "detection_source": "",         # only detections with this source count; empty: any
    "ground_timeout_s": 25.0,       # real seconds for /ground_command
    "goto_timeout_s": 180.0,        # simulated seconds per viewpoint
    "spin_timeout_s": 60.0,
    "spin_method": "nav2",          # nav2 (Nav2 spin behavior) or cmd_vel
    "search_cost_per_viewpoint": 0.0,  # 0: the planner's default
    "touch_command": "ros2 run house_sim touch_target.py",
    "touch_truth": True,            # check the touch against Gazebo's pose (D-094)
    "touch_nav_timeout_s": 120.0,
    "touch_servo_timeout_s": 60.0,
    "touch_wall_timeout_s": 600.0,  # real seconds for the whole touch process
    "startup_timeout_s": 60.0,      # real seconds to wait for TF, the service and Nav2
}


def _wrap(a: float) -> float:
    return math.atan2(math.sin(a), math.cos(a))


def _make_pose(nav: BasicNavigator, x: float, y: float, yaw: float = 0.0) -> PoseStamped:
    pose = PoseStamped()
    pose.header.frame_id = "map"
    pose.header.stamp = nav.get_clock().now().to_msg()
    pose.pose.position.x, pose.pose.position.y = float(x), float(y)
    pose.pose.orientation.z, pose.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
    return pose


@dataclass(frozen=True)
class Options:
    spin_method: str
    touch_command: tuple[str, ...]
    touch_truth: bool
    touch_nav_timeout_s: float
    touch_servo_timeout_s: float
    touch_wall_timeout_s: float


class RosRobot:
    """The robot side of a trial (the `Robot` protocol of trial.py). Everything runs on the
    navigator node, which is spun inside the loops below (as in touch_target.py)."""

    def __init__(self, nav: BasicNavigator, tf: Buffer, opts: Options) -> None:
        self.nav, self.tf, self.opts = nav, tf, opts
        self._spin_method = opts.spin_method
        self._cmd = nav.create_publisher(TwistStamped, "/cmd_vel", 10)
        self._client = nav.create_client(GroundCommand, "/ground_command")

    @property
    def spin_method(self) -> str:
        return self._spin_method

    # ---- time, pose, velocity

    def now(self) -> float:
        return self.nav.get_clock().now().nanoseconds * 1e-9

    def lookup(self, frame: str) -> tuple[float, float, float] | None:
        """(x, y, yaw) of base_link in `frame`, or None if TF does not have it."""
        try:
            t = self.tf.lookup_transform(frame, "base_link", Time())
        except TransformException:
            return None
        q = t.transform.rotation
        yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
        return t.transform.translation.x, t.transform.translation.y, yaw

    def pose(self) -> tuple[float, float, float] | None:
        return self.lookup("map")

    def _send(self, v: float, w: float) -> None:
        msg = TwistStamped()
        msg.header.stamp = self.nav.get_clock().now().to_msg()
        msg.header.frame_id = "base_link"
        msg.twist.linear.x, msg.twist.angular.z = v, w
        self._cmd.publish(msg)

    # ---- grounding

    def ground(self, command: str, timeout_s: float) -> GroundResult:
        if not self._client.wait_for_service(timeout_sec=min(5.0, timeout_s)):
            return GroundResult(False, error="/ground_command is not available")
        request = GroundCommand.Request()
        request.command = command
        future = self._client.call_async(request)
        rclpy.spin_until_future_complete(self.nav, future, timeout_sec=timeout_s)
        if not future.done() or future.result() is None:
            future.cancel()
            return GroundResult(False, error=f"no answer from /ground_command in {timeout_s:g} s")
        r = future.result()
        return GroundResult(
            success=bool(r.success), targets=tuple(r.targets),
            room_prior={p.room_id: float(p.prob) for p in r.room_prior} or None,
            room_constraint=tuple(r.room_constraint), source=r.source,
            latency_s=float(r.latency_s), model=r.model, error=r.error)

    # ---- driving

    def travel_costs(self, xy, rooms) -> dict[str, float] | None:
        """Nav2 path length from here to each room's nearest viewpoint (D-141); inf if Nav2
        finds no path."""
        start = _make_pose(self.nav, xy[0], xy[1])
        costs: dict[str, float] = {}
        for room in rooms:
            best = math.inf
            for vx, vy in room["viewpoints"]:
                try:
                    path = self.nav.getPath(start, _make_pose(self.nav, vx, vy))
                except Exception:
                    path = None
                if path is not None and path.poses:
                    pts = [(p.pose.position.x, p.pose.position.y) for p in path.poses]
                    best = min(best, sum(math.dist(a, b) for a, b in itertools.pairwise(pts)))
            costs[room["id"]] = best
        return costs

    def _wait_task(self, timeout_s, interrupt) -> str:
        """Wait for the Nav2 task in progress; cancel it on an interrupt or a timeout."""
        t0, wall0, cancelled = self.now(), time.monotonic(), None
        while not self.nav.isTaskComplete():
            if cancelled is None:
                if interrupt():
                    self.nav.cancelTask()
                    cancelled = INTERRUPTED
                elif self.now() - t0 > timeout_s:
                    self.nav.cancelTask()
                    cancelled = TIMED_OUT
            elif time.monotonic() - wall0 > timeout_s + 30.0:
                break  # Nav2 never confirmed the cancel; do not hang
        if cancelled:
            return cancelled
        return REACHED if self.nav.getResult() == TaskResult.SUCCEEDED else FAILED

    def go_to(self, x, y, yaw, *, timeout_s, interrupt) -> str:
        if not self.nav.goToPose(_make_pose(self.nav, x, y, yaw)):
            return FAILED
        return self._wait_task(timeout_s, interrupt)

    def spin(self, *, timeout_s, interrupt) -> str:
        """A full 360 degree turn in place: the Nav2 spin behavior, or cmd_vel (D-163)."""
        if self._spin_method == "nav2":
            accepted = self.nav.spin(spin_dist=2 * math.pi,
                                     time_allowance=int(max(1, min(timeout_s, 120))))
            status = self._wait_task(timeout_s, interrupt) if accepted else FAILED
            if status != FAILED:
                return status
            self._spin_method = "nav2+cmd_vel"  # the Nav2 spin failed: turn with cmd_vel instead
        return self._spin_cmd_vel(timeout_s, interrupt)

    def _spin_cmd_vel(self, timeout_s, interrupt) -> str:
        odom = self.lookup("odom")
        if odom is None:
            return FAILED
        last, turned, t0 = odom[2], 0.0, self.now()
        status = REACHED
        while turned < 2 * math.pi - 0.05:
            if interrupt():
                status = INTERRUPTED
                break
            if self.now() - t0 > timeout_s:
                status = TIMED_OUT
                break
            self._send(0.0, SPIN_RATE)
            rclpy.spin_once(self.nav, timeout_sec=0.05)
            odom = self.lookup("odom")
            if odom is not None:
                turned += abs(_wrap(odom[2] - last))
                last = odom[2]
        for _ in range(5):
            self._send(0.0, 0.0)
        return status

    def stop(self) -> None:
        try:
            self.nav.cancelTask()
        except Exception:  # no task in progress
            pass
        for _ in range(5):
            self._send(0.0, 0.0)
            rclpy.spin_once(self.nav, timeout_sec=0.02)

    # ---- touch

    def touch(self, seen: Seen, model_name: str, yaw: float) -> TouchResult:
        """Run touch_target.py for the detection (D-164) and read its RESULT and TRUTH lines.
        This node keeps spinning meanwhile, so /bumper and odometry still reach the collision
        counter and the path length meter."""
        o = self.opts
        cmd = build_touch_command(
            o.touch_command, model_name, seen.label, seen.position, yaw,
            o.touch_nav_timeout_s, o.touch_servo_timeout_s, o.touch_truth)
        print("--> " + " ".join(cmd), flush=True)
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, bufsize=1)
        except OSError as exc:
            return TouchResult(False, "touch_not_started", detail=str(exc))
        lines: list[str] = []

        def read() -> None:
            for line in proc.stdout:
                lines.append(line)
                print("    " + line.rstrip(), flush=True)

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        wall0, timed_out = time.monotonic(), False
        while proc.poll() is None:
            rclpy.spin_once(self.nav, timeout_sec=0.05)
            if time.monotonic() - wall0 > o.touch_wall_timeout_s:
                timed_out = True
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                break
        reader.join(timeout=5)
        result = parse_touch_output("".join(lines), proc.returncode, o.touch_truth)
        if timed_out and result.outcome == "no_result":
            return TouchResult(False, "touch_timeout", detail="touch_target.py was stopped")
        return result


# --------------------------------------------------------------------------- start-up

def _read_options(nav: BasicNavigator) -> dict:
    nav.declare_parameters("", [(name, default) for name, default in PARAMETERS.items()])
    return {name: nav.get_parameter(name).value for name in PARAMETERS}


def _path(value: str, default: Path) -> Path:
    if not value:
        return default
    p = Path(value).expanduser()
    return p if p.is_absolute() else REPO_ROOT / p


def main(args=None) -> int:
    rclpy.init(args=args)
    nav = BasicNavigator("task_manager")
    nav.set_parameters([Parameter("use_sim_time", Parameter.Type.BOOL, True)])
    tf_node, tf_listener = None, None
    try:
        p = _read_options(nav)
        cfg = TrialConfig(
            command=p["command"], strategy=p["strategy"], scenario=p["scenario"],
            trial_id=p["trial_id"], seed=int(p["seed"]), timeout_s=float(p["timeout_s"]),
            wall_timeout_s=float(p["wall_timeout_s"]),
            no_target_rooms=tuple(r.strip() for r in p["no_target_rooms"].split(",") if r.strip()),
            confidence_threshold=float(p["confidence_threshold"]),
            detector=str(p["detector"]), detection_source=str(p["detection_source"]),
            ground_timeout_s=float(p["ground_timeout_s"]),
            goto_timeout_s=float(p["goto_timeout_s"]), spin_timeout_s=float(p["spin_timeout_s"]),
            search_cost_per_viewpoint=float(p["search_cost_per_viewpoint"]) or None)
        if p["spin_method"] not in ("nav2", "cmd_vel"):
            raise ValueError("spin_method must be nav2 or cmd_vel")
        graph = load_scene_graph(_path(p["scene_graph_file"], REPO_ROOT / "data" /
                                       "scene_graph.json"))
        vocabulary = load_vocabulary(_path(p["vocabulary_file"], REPO_ROOT / "configs" /
                                           "vocabulary.json"))
        objects_path = _path(p["objects_file"],
                             REPO_ROOT / "data" / f"objects_{cfg.scenario}.json")
        objects = list(load_objects(objects_path, vocabulary).objects)
        opts = Options(
            p["spin_method"], tuple(shlex.split(p["touch_command"])), bool(p["touch_truth"]),
            float(p["touch_nav_timeout_s"]), float(p["touch_servo_timeout_s"]),
            float(p["touch_wall_timeout_s"]))
        output = _path(p["output_dir"], REPO_ROOT / "results" / "trials") / "trials.jsonl"

        # TF gets its own node and thread, as in touch_target.py, so poses never go stale.
        tf_node = rclpy.create_node(
            "task_manager_tf",
            parameter_overrides=[Parameter("use_sim_time", Parameter.Type.BOOL, True)])
        tf_buffer = Buffer()
        tf_listener = TransformListener(tf_buffer, tf_node, spin_thread=True)
        robot = RosRobot(nav, tf_buffer, opts)
        inbox = DetectionInbox(source=cfg.detection_source)
        collisions, meter = CollisionCounter(), PathLengthMeter()

        def on_detection(msg: Detection) -> None:
            inbox.add(Seen(msg.label, float(msg.confidence),
                           (msg.position.x, msg.position.y, msg.position.z), msg.room_id,
                           msg.source, robot.now()))

        def on_contacts(msg: Contacts) -> None:
            models = {c.name.split("::")[0] for pair in msg.contacts
                      for c in (pair.collision1, pair.collision2)}
            models -= {"", ROBOT_MODEL}
            if models:
                collisions.update(models, robot.now())

        def on_odometry() -> None:
            odom = robot.lookup("odom")
            if odom is not None:
                meter.update(odom[0], odom[1])

        nav.create_subscription(Detection, "/semantic/detections", on_detection, 10)
        nav.create_subscription(Contacts, "/bumper", on_contacts, 10)
        nav.create_timer(0.1, on_odometry)

        # Infrastructure check: without these nodes there is no trial to run (exit code 2).
        start, limit = time.monotonic(), float(p["startup_timeout_s"])
        while not (tf_buffer.can_transform("map", "base_link", Time())
                   and tf_buffer.can_transform("odom", "base_link", Time())):
            rclpy.spin_once(nav, timeout_sec=0.1)
            if time.monotonic() - start > limit:
                raise RuntimeError("no TF map -> base_link and odom -> base_link (AMCL running?)")
        if not nav.nav_to_pose_client.wait_for_server(timeout_sec=limit):
            raise RuntimeError("the Nav2 action server NavigateToPose is not available")
        if not robot._client.wait_for_service(timeout_sec=limit):
            raise RuntimeError("the /ground_command service is not available")

        runner = TrialRunner(cfg, room_dicts(graph), robot, room_order, inbox=inbox,
                             collisions=collisions, meter=meter, objects=objects)
        record = runner.run()
        write_record(output, record)
        print(summary_line(record), flush=True)
        return EXIT_CODES[record["result"]]
    except (ValueError, RuntimeError) as exc:  # bad inputs, or the other nodes are not there
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    finally:
        try:
            if tf_listener is not None:
                tf_listener.executor.shutdown()
                tf_listener.dedicated_listener_thread.join()
        except AttributeError:
            pass
        nav.destroy_node()
        if tf_node is not None:
            tf_node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    sys.exit(main())
