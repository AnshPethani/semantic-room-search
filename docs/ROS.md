# ROS 2 interfaces, the grounding service, the oracle detector and the task manager

Packages under `ros/` (decisions D-128 to D-132, D-150 to D-155, D-160 to D-167, D-170 to D-176 in
[DESIGN_DECISIONS.md](DESIGN_DECISIONS.md)):

- `house_sim` (ament_cmake, Kristika's): the Gazebo world, Nav2, objects, clutter, the touch
  controller and the room-order planner.
- `semantic_msgs` (ament_cmake): `msg/RoomProb`, `msg/Detection`, `srv/GroundCommand`.
- `lang_grounding_ros` (ament_python): thin nodes around the pure-Python code: the
  `/ground_command` service, the oracle detector and the task manager. The logic is in
  `src/lang_grounding` (which never imports ROS, D-010) and in the plain modules of the package.

Verification status (2026-11-26) is at the end of this document.

## The service

`/ground_command` (`semantic_msgs/srv/GroundCommand`)

| Field | Meaning |
|---|---|
| request `command` | the natural-language command |
| `success` | false only if no usable answer exists: library exception, timeout, empty command |
| `error` | short one-line reason when `success` is false, else empty |
| `targets` | detector classes, most likely first |
| `room_prior` | `RoomProb[]` (`room_id`, `prob`), one per room, sums to 1 |
| `room_constraint` | room IDs the command is limited to; empty means none |
| `rationale`, `model`, `latency_s` | for logs |
| `cache_hit` | true if the answer came from the on-disk cache |
| `source` | `llm`, `cache` or `fallback` (keyword table); **new, awaiting Kristika's confirmation (D-128)** |

A keyword-fallback answer (the LLM failed or answered invalidly twice) is still `success: true` with
`source: fallback`, so the planner always gets a prior. `success: false` means there is no prior.

## One-time setup (two environments, both verified)

The ROS environment is separate from the repository's Python 3.12 `.venv`, and the nodes import the
library from the repository (through `PYTHONPATH`, which the launch files set). Replace `<repo>`
with the path of this repository. The library needs pydantic (the only dependency besides the
standard library); PyYAML is already part of ROS. Put the API key in `<repo>/.env` (see
`.env.example`): the grounding node reads it with the library's own loader.

### A. Ansh's Mac: ROS 2 Jazzy in pixi (RoboStack), verified 2026-11-26

The workspace is `~/Desktop/sem3/Robotics/ros_sim` (Python 3.12.14, Gazebo GUI on).

```
cd ~/Desktop/sem3/Robotics/ros_sim
pixi add pydantic                                    # once
ln -s <repo>/ros/semantic_msgs        src/semantic_msgs         # once: symlinks into the repo
ln -s <repo>/ros/lang_grounding_ros   src/lang_grounding_ros
ln -s <repo>/ros/house_sim            src/house_sim
chmod +x <repo>/ros/house_sim/scripts/*.py           # once, see the note below
pixi run bash -c "colcon build --symlink-install --packages-select semantic_msgs lang_grounding_ros house_sim"
export SEMANTIC_ROOM_SEARCH_ROOT=<repo>              # for the launch files
```

Run every ROS command **from inside `ros_sim`**, through `pixi run`, in a non-login `bash`:

```
pixi run bash -c "source install/setup.bash && ros2 launch house_sim house_world.launch.py"
pixi run bash -c "source install/setup.bash && ros2 launch lang_grounding_ros ground_command.launch.py backend:=fake"
```

Notes: with `--symlink-install` the installed `house_sim` scripts are symlinks to the sources, so
`ros2 run house_sim ...` needs the source files to be executable; git had them non-executable, hence
the `chmod +x` (committing the executable bit would remove this step).

### B. Kristika's machine: apt ROS 2 Jazzy, Ubuntu 24.04 in WSL, verified 2026-11-17

```
pip install --user --break-system-packages "pydantic>=2"   # Ubuntu's own python3-pydantic is 1.x
cd ~/ros2_ws
colcon build --symlink-install --base-paths <repo>/ros --packages-select semantic_msgs lang_grounding_ros house_sim
source install/setup.bash
```

In both, use `--symlink-install`: the launch files find the repository through the link (or
through `SEMANTIC_ROOM_SEARCH_ROOT`).

## Run

```
ros2 launch lang_grounding_ros ground_command.launch.py                  # Gemini (default)
ros2 launch lang_grounding_ros ground_command.launch.py backend:=ollama
ros2 launch lang_grounding_ros ground_command.launch.py backend:=fake    # offline check
```

The launch file sets `PYTHONPATH` to `<repo>/src` for the node, so the library is found. With
`ros2 run` you set it yourself:

```
export PYTHONPATH=<repo>/src:$PYTHONPATH
ros2 run lang_grounding_ros ground_command_node --ros-args -p backend:=fake
```

Call it (offline check with `backend:=fake`):

```
ros2 service call /ground_command semantic_msgs/srv/GroundCommand "{command: 'find the banana'}"
```

## Parameters

| Parameter | Default (launch) | Meaning |
|---|---|---|
| `scene_graph_file` | `<repo>/data/scene_graph.json` | scene graph, loaded once at start |
| `vocabulary_file` | `<repo>/configs/vocabulary.json` | detector classes |
| `config_file` | `<repo>/configs/grounding.json` | models, timeouts, paths |
| `env_file` | `<repo>/.env` | read with the library's loader; the shell wins over the file |
| `log_dir` | `<repo>/logs` | `grounding.jsonl` is written here |
| `timeout_s` | `20.0` | longest a call may take before the node answers `success: false` |
| `backend` | `gemini` | `gemini`, `ollama` or `fake` (added, see D-129) |
| `cache_dir` | empty: the config's `.cache/grounding` | grounding cache folder; the E2/E3 runner points it at the committed `data/grounding_cache/` (D-193) |

An empty string selects the library's default for the file parameters. The launch arguments are
`repo_root`, `backend` and `timeout_s`. The repository root is found from the launch file
(symlink install), from `SEMANTIC_ROOM_SEARCH_ROOT`, or from `repo_root:=`.

## Behavior

- Start-up: the config, scene graph, vocabulary, prompts, keyword table and backend are loaded
  once. A missing key or model, or a bad file, is logged and the node exits with code 1.
- A call that raises, times out or returns a malformed result is answered with `success: false`
  and a short error. The node does not crash. After a timeout the library call cannot be
  killed; it finishes in the background, bounded by the backend's own timeout (a warning at
  start-up says when that is longer than `timeout_s`).
- Calls run in a `MultiThreadedExecutor` (4 threads) with a reentrant callback group, and each
  call waits for a worker thread with the timeout; a slow call does not block other calls.

## Oracle detector (`oracle_detector_node`, D-150 to D-154)

Publishes `semantic_msgs/Detection` on `/semantic/detections` as if a perfect camera had seen
the objects of `data/objects_<scenario>.json` (`source: oracle`), so the task manager and E2 to
E4 can run without YOLO. The commands below are for Kristika's setup; on the Mac wrap each one as
in the setup section above (`pixi run bash -c "source install/setup.bash && ..."` from `ros_sim`).

```
colcon build --symlink-install --base-paths <repo>/ros --packages-select semantic_msgs lang_grounding_ros
source install/setup.bash
ros2 launch house_sim trial.launch.py                          # world, Nav2 (TF map -> camera), objects
ros2 launch lang_grounding_ros oracle_detector.launch.py        # scenario:=demo by default
ros2 topic echo /semantic/detections
```

The node needs TF `map` to `camera_rgb_frame` (AMCL running) and simulated time; the library is
imported from `<repo>/src` (the launch file sets `PYTHONPATH`) and needs pydantic, as for
`/ground_command`. An object is published when it is in the camera's field of view and range, no
wall is between camera and object, and it has been so for 3 consecutive ticks (5 Hz); then at
most twice a second while it stays in view. Detections carry the object's centre in the `map`
frame, `confidence` 1.0 and `room_id` from `data/scene_graph.json`.

| Parameter | Launch default | Meaning |
|---|---|---|
| `objects_file` | `<repo>/data/objects_<scenario>.json` | ground truth (D-074); only labels in the vocabulary are used |
| `scene_graph_file`, `vocabulary_file` | `<repo>/data/scene_graph.json`, `<repo>/configs/vocabulary.json` | room IDs; detector classes |
| `map_file` | `<repo>/ros/house_sim/maps/house_map.yaml` | static map for line of sight; if unreadable, "same room only" and one warning |
| `max_range`, `min_range` | 3.0, 0.3 | m, distance from the camera; 3.0 is the agreed E2/E3 range (D-155) |
| `hz` | 5.0 | detector ticks per second |
| `noise_std`, `seed` | 0.0, 0 | m, optional gaussian noise on the published position (seeded) |
| `hfov`, `camera_frame`, `tf_max_age_s` | 1.02974, `camera_rgb_frame`, 0.5 | extras: field of view (D-097), TF frame, oldest accepted TF |
| `use_sim_time` | `true` | simulated time |

Launch arguments: `scenario`, `repo_root`, `max_range`, `min_range`, `hz`, `noise_std`, `seed`,
`use_sim_time`. The default `max_range` is 3.0 m, the range agreed with Kristika for E2 and E3
(D-155); it stays a parameter, so a run with another value (for example `max_range:=5.0`) should
say so in its results. The TF warning printed before AMCL is initialized is expected: the `map`
frame appears once the initial pose is set. Verified status: see the end of this document.

## YOLO detector (`yolo_detector_node`, D-180 to D-187)

**Result: NO-GO with off-the-shelf weights (spike of 2026-11-30, recall 0 of 4); E2 to E4 use the
oracle detector, and the detector is a flag: `oracle` by default, `yolo` optional (D-187).** Launch
one detector node at a time for a trial: `oracle_detector.launch.py` (default) or
`yolo_detector.launch.py`; the trial record's `detection.source` says which one produced the
qualifying detection. The YOLO node and its evaluator stay in the repository, working and
documented, as a negative result.

A camera-based replacement for the oracle: same topic (`/semantic/detections`), same message,
`source: yolo`, same `room_id` logic and 3-frame confirmation. It needs the exported ONNX model,
`/camera/image_raw`, `/camera/depth/image_raw`, `/camera/depth/camera_info` and TF. The spike
evaluator `yolo_vs_oracle_node` scores it against the oracle. Export steps, run commands,
parameters, the spike result and the list of what has not been verified: [YOLO.md](YOLO.md).

## Task manager (`task_manager_node`, D-160 to D-166)

Runs one search trial and exits: command, `/ground_command`, room order (`room_order.py`), Nav2 to
a viewpoint, a 360 degree turn, detections, then approach and touch (`touch_target.py`; with
`touch_truth` the touch is checked against the real robot and target poses read from Gazebo,
D-176, not against the scenario file). A failed grounding call is a failed trial (result `error`,
D-008). Rooms in `no_target_rooms` (E) are never searched; the trial runner must also never place
a target there (D-161). Start
`trial.launch.py` (world, Nav2, objects, clutter), `ground_command.launch.py` and
`oracle_detector.launch.py` first. The harness calls it once per trial:

```
ros2 run lang_grounding_ros task_manager_node --ros-args \
    -p command:="find the banana" -p strategy:=ours -p scenario:=demo -p trial_id:=t001 -p seed:=1
ros2 launch lang_grounding_ros task_manager.launch.py command:="I'm thirsty" strategy:=nearest
```

For many trials, unattended, use the E2/E3 runner (a fresh simulation per trial, retries, resume,
shards, merge): [EXPERIMENTS.md](EXPERIMENTS.md).

`PYTHONPATH` needs `<repo>/src` and `<repo>/ros/house_sim/scripts` (`room_order.py` is not
installed by `house_sim`; the launch file sets both, `ros2 run` needs you to export them).
Parameters (all but `command` have defaults): `strategy` (ours, nearest, sweep, oracle),
`scenario`, `trial_id`, `seed` (recorded only), `timeout_s` (600, simulated), `wall_timeout_s`
(1800), `output_dir` (`<repo>/results/trials`), `no_target_rooms` (comma-separated, default `E`),
`confidence_threshold` (0.5), `detector` (`oracle` or `yolo`, recorded in the trial record) and
`detection_source` (only detections with this `source` count; empty: any, D-187), `ground_timeout_s`, `goto_timeout_s`, `spin_timeout_s`,
`spin_method` (`nav2` or `cmd_vel`), `touch_truth` (true), `touch_*_timeout_s`, `objects_file`,
`scene_graph_file`, `vocabulary_file`, `startup_timeout_s`.

One line per trial is appended to `<output_dir>/trials.jsonl` (targets, grounding source and
latency, prior, room order, arrival times, times to first detection and to finish, path length,
collisions, result, failure reason, touch gap and bearing) and a one-line summary is printed.
Result values: `found_touched`, `found_touch_failed`, `not_found`, `timeout`, `error`. Exit code:
0 for the first four, 1 for `error` (the record is still written), 2 for bad inputs or when
TF, Nav2 or `/ground_command` are missing.

The `--position`, `--label` and `--yaw` options of `touch_target.py` (D-164) are our change to
Kristika's file; she has accepted it. With `--truth` the script reads the target's pose from
Gazebo (D-176) when it can, and the TRUTH line says whether it came from `gazebo` or was `given`.
The loop itself (`trial.py`) is tested with a fake robot in `tests/test_task_manager.py`.

## Verification status (2026-11-26)

Verified live on Ansh's Mac (ROS 2 Jazzy in pixi, Gazebo GUI), and for the grounding node also on
Kristika's WSL setup (2026-11-17):

- Build of `semantic_msgs`, `lang_grounding_ros` and `house_sim` with `--symlink-install`; the
  launch files find the repository and set `PYTHONPATH`.
- `house_world`: Gazebo runs; `/bumper`, `/camera/image_raw`, `/camera/depth/image_raw` and its
  camera info, `/odom` and `/scan` are present.
- `/ground_command`: `backend:=fake` and `backend:=gemini` (1.2 s); the second identical call is a
  cache hit (`source: cache`, 0.0004 s).
- Oracle detector: detections match `data/objects_demo.json` (positions, `room_id`, frame `map`,
  `source: oracle`, confidence 1.0); no bedroom objects are detected from K or LR.
- Task manager: two trials with `ours`. t001 "find the banana": `found_touched`, 40.6 s simulated,
  path 7.0 m, 0 collisions, touch gap 0.049 m, Gazebo check PASS; the banana was detected at 10.3 s
  while the robot was still driving to the viewpoint. t002 "find the teddy bear": rooms LR then B2
  (B2 over B1 on cost, 3.755 m against 4.181 m), `found_touched`, 92.2 s, path 14.9 m, 0
  collisions, gap 0.134 m, PASS. Costs came from Nav2 and the Nav2 spin worked.

Not exercised yet (listed as unverified in the decisions):

- `backend:=ollama` through the node; any `success: false` answer, a timeout, a `source: fallback`
  answer; the node's start-up failure exit code.
- Oracle detector: noise, `use_sim_time` false, the fallback without a map, the 2 Hz limit
  measured, a stale TF, decor in the objects file.
- Task manager: the `nearest`, `sweep` and `oracle` strategies; a failed grounding call; all
  timeouts; the end states `found_touch_failed`, `not_found` and `timeout`; the exit codes; the
  `cmd_vel` turn and the repeat after a failed Nav2 spin; a skipped viewpoint; a collision with
  clutter; multi-target commands; `ros2 run` without the launch file.
- YOLO: 10 of the 12 classes have realistic Fuel models (D-170); apple and remote are still plain
  shapes. The YOLO spike was run and was NO-GO (D-187, YOLO.md); E2 to E4 use the oracle.
- The runs above were made with the plain shapes; the trials have not been repeated on the
  realistic models (D-170 to D-176).
