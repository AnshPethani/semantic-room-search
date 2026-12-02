# semantic-room-search

LLM-grounded semantic object search in a known floorplan (CSC 591 Advanced Robotics).

A natural-language command ("find me food", "I'm thirsty") is turned by an LLM into target objects
and a probability prior over the rooms of a known house. A simulated TurtleBot 3 (Gazebo, Nav2)
visits the rooms in an order that trades the prior against the travel cost, detects the target and
touches it.

## Quick start

Every command is run from the repository root. `<repo>` is its path.

### 1. Prerequisites

- Ubuntu 24.04 (or WSL2 with it) with **ROS 2 Jazzy**, **Gazebo Harmonic** (`ros-jazzy-ros-gz`),
  **Nav2** (`ros-jazzy-navigation2`, `ros-jazzy-nav2-bringup`) and the TurtleBot 3 packages
  (`ros-jazzy-turtlebot3-gazebo`, `-msgs`, `-description`), and **Python 3.12**. `colcon` is needed
  to build.
- On a Mac: ROS 2 Jazzy in a pixi (RoboStack) workspace instead of apt.
- Both setups, as they were verified, are in [docs/ROS.md](docs/ROS.md) (section "One-time
  setup"); the apt packages are listed in [ros/house_sim/README.md](ros/house_sim/README.md).
- The first simulation downloads the object models from Gazebo Fuel, so it needs internet once
  (they are cached in `~/.gz/fuel`).
- No Gemini API key is needed for anything in this Quick start except grounding a command that is
  not in the committed cache (steps 4 and 5).

### 2. Get the code and build

```
git clone <the repository URL> semantic-room-search && cd semantic-room-search
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"                        # the library, pytest, ruff, pyyaml, numpy
export SEMANTIC_ROOM_SEARCH_ROOT=$PWD          # the launch files find the repository through it
chmod +x ros/house_sim/scripts/*.py            # the scripts must be executable
export TURTLEBOT3_MODEL=waffle
pip install --user --break-system-packages "pydantic>=2"   # for the ROS nodes' own Python
```

Build the three ROS packages in a ROS workspace of their own (not in the `.venv`):

```
source /opt/ros/jazzy/setup.bash
mkdir -p ~/ros2_ws && cd ~/ros2_ws
colcon build --symlink-install --base-paths <repo>/ros \
    --packages-select semantic_msgs lang_grounding_ros house_sim
source install/setup.bash
cd <repo>
```

On a Mac the same `colcon build` is run through `pixi run` in the pixi workspace; the commands are
in [docs/ROS.md](docs/ROS.md), section A. Keep ROS sourced in the shell that you start the demo
from (Linux); on the Mac the runner finds the pixi workspace itself (`ROS_SIM_DIR`, or
`--launcher pixi:<dir>`).

### 3. Run the tests (no ROS, no API key, no network)

```
pytest
ruff check .
```

`pytest` runs `tests/` in the `.venv`; all tests should pass and none needs ROS, Gazebo or a key
(the ROS nodes' logic is tested with fakes). `ruff check .` should report no problems.

### 4. The one-command demo

```
python -m lang_grounding.e23_run demo --dry-run     # optional: prints the commands and any problem, starts nothing
python -m lang_grounding.e23_run demo               # the demo
```

With no arguments the demo runs the command **"find me food"** with the strategy `ours` in the
demo scene (it prints which command it chose). It starts Gazebo (with its window), RViz, Nav2, the
grounding service, the oracle detector and the task manager, runs that one search, keeps the
windows open for 8 s and shuts everything down. It prints when the windows are ready, waits 15 s
(time to start a screen recording), then the search starts. The record of the run (room order,
decisions, touch result) is the last line of `results/demo/<machine>/trials.jsonl`.

The four demo commands (`find the remote`, `find me food`, `I'm thirsty`, `look in the bedroom
next to the living room for a book`) and the 10 experiment commands are answered from the
committed grounding cache `data/grounding_cache/` (answers of a Gemini model, replayed): **no API
key and no network are needed for them.** Pick one with, for example:

```
python -m lang_grounding.e23_run demo --command "I'm thirsty" --strategy nearest
```

`--strategy` is `ours`, `nearest`, `sweep` or `oracle`. A command that is not in the cache is
refused by the pre-flight check; `--grounding fake` accepts any command but answers with scripted
(not model) answers. To ground any other command with a real model, use step 5. All options and
the shots used for the video: [docs/DEMO.md](docs/DEMO.md). **The demo's windows have not yet been
run end to end** (the headless runs of the same code were, see "What works").

### 5. The live grounding on its own (command to targets and room prior)

```
python -m lang_grounding.ground "find the banana" --backend fake --no-log     # offline, scripted
cp .env.example .env     # then set GEMINI_API_KEY and GEMINI_MODEL (a key is needed from here on)
python -m lang_grounding.ground "find the banana" --backend gemini --no-log
python -m lang_grounding.ground "find the banana" --backend ollama --no-log   # a local Ollama server
```

It prints the JSON answer: targets, the room prior, the room constraint, the source (`llm`,
`cache` or `fallback`) and the latency. `.env` at the repository root is read automatically and is
gitignored; a variable already set in the shell wins. The model name is a setting
(`GEMINI_MODEL`), never in the code.

### 6. Reproduce the experiments

```
python -m lang_grounding.e23_run plan --check            # the committed plan of 60 trials is reproduced
python -m lang_grounding.e23_run run                     # all 60 trials, headless, resumable (about 8 hours; --only e2_p01_ours runs one)
python -m lang_grounding.e23_analyze --input results/e2_e3/<machine>/trials.jsonl   # tables and figures
```

`run` writes to `results/e2_e3/<machine>/` (the host name); `e23_analyze` needs
`pip install -e ".[analysis]"` for the figures only, and writes to `results/analysis/`. The
committed results of our run (60 of 60 trials, on WSL) are in `results/e2_e3/wsl/` and the tables
in `results/analysis/`. Commands for both machines, the shards, the time and troubleshooting:
[docs/EXPERIMENTS.md](docs/EXPERIMENTS.md); the grounding experiment E1: [docs/E1_RESULTS.md](docs/E1_RESULTS.md).

## Repository map

- `src/lang_grounding/`: the pure-Python library (no ROS): grounding loop, backends, cache,
  scene graph, room-order and result logic, the E1 and E2/E3 tools (`e23_*.py`), the detector
  logic.
- `ros/`: ROS 2 packages: `house_sim` (Gazebo house, Nav2, objects, clutter, touch controller),
  `semantic_msgs` (messages and the `/ground_command` service) and `lang_grounding_ros` (thin nodes
  around the library: grounding service, oracle and YOLO detectors, task manager).
- `tests/`: pytest tests (no ROS needed). `configs/`: settings, vocabulary, the E2/E3 settings
  (`e2_e3.json`). `data/`: scene graph, object truth files, the committed grounding cache.
- `results/`: E1 results, the E2/E3 plan and result lines, the analysis, demo records.
- `docs/`: [DESIGN_DECISIONS.md](docs/DESIGN_DECISIONS.md) (every design choice),
  [ROS.md](docs/ROS.md), [EXPERIMENTS.md](docs/EXPERIMENTS.md), [DEMO.md](docs/DEMO.md),
  [YOLO.md](docs/YOLO.md), [E1_RESULTS.md](docs/E1_RESULTS.md).

## What works / known limitations

- E1 (39 commands, grounding top-1 / top-2): Gemini with the scene graph 88.5% / 97.4%, keyword
  baseline 76.9% / 84.4%, uniform 37.2% / 62.6%, local Ollama model 26.9% / 62.0%.
- E2/E3: all 60 planned trials ran (headless, WSL, 0 infrastructure failures): 54 touched the
  planted target, 5 found it but failed the touch check, 1 did not find it (clutter 10).
- **All experiments use the oracle detector** (a perfect camera that reads the object truth file,
  range 3 m). The YOLO detector node works, but off-the-shelf YOLOv8n found 0 of 4 objects in the
  simulation (negative result, [docs/YOLO.md](docs/YOLO.md)).
- Flat objects fail the touch: the cell phone (8 mm thick) is found but the bumper sits above it
  (4 of the 5 touch failures).
- One house (12 x 9 m, six rooms, room E never searched), one robot, one scene graph; single runs
  per trial, no repeats, so the numbers carry wide intervals and no significance claims.
- Some commands ground to several targets (the cup command gives cup, bottle, bowl; 8 of the 60
  trials), and the room order is not drawn in RViz.
- The demo's GUI mode (Gazebo window, RViz, pre-roll) has been written and tested only with fakes.

## ROS 2 details

`ros/semantic_msgs` (messages and the `/ground_command` service type) and `ros/lang_grounding_ros`
(thin nodes around this library) are built in a ROS 2 Jazzy environment of their own, not in the
`.venv`: pixi (RoboStack) on Ansh's Mac, apt ROS 2 on Ubuntu in WSL on Kristika's machine (both
verified, with the steps in [docs/ROS.md](docs/ROS.md), which also has the run commands,
parameters and what has and has not been exercised).

The same package also has the oracle detector (`oracle_detector_node`, `/semantic/detections`):
a perfect-camera stand-in for YOLO that reads `data/objects_<scenario>.json`. Its logic is
`src/lang_grounding/oracle_detector.py` (no ROS); see the same document. Its `max_range`
parameter defaults to 3.0 m, the range agreed for E2 and E3 (D-155).

`yolo_detector_node` is the camera-based alternative to the oracle (same topic and message,
`source: yolo`; YOLOv8n exported once to ONNX outside ROS), and `yolo_vs_oracle_node` scores it
against the oracle (recall, false positives, position error, go/no-go). The spike was run and was
**NO-GO with off-the-shelf weights** (recall 0 of 4), so the experiments use the oracle: the
detector is a flag, `oracle` by default, `yolo` optional. Result, export and run steps and
suggested report wording are in [docs/YOLO.md](docs/YOLO.md).

`task_manager_node` runs one search trial per call (grounding, room order, Nav2 to viewpoints,
turns, detections, touch) and appends a record to `results/trials/trials.jsonl`; its loop is
`ros/lang_grounding_ros/lang_grounding_ros/trial.py` (no ROS, tested with a fake robot).

## E2/E3 experiments

`python -m lang_grounding.e23_run` makes the experiment plan (`plan`), grounds its commands once
with the model so the other machine needs no key (`warm-cache`), runs the trials unattended, one
fresh headless simulation each, resumable and splittable between machines (`run --shard 1/2`),
and combines the results (`merge`); `demo` and `run --gui` show one trial with the windows.
`python -m lang_grounding.e23_analyze` makes the tables and figures. Run on 2026-12-01; commands
for the Mac and for WSL, times and troubleshooting are in
[docs/EXPERIMENTS.md](docs/EXPERIMENTS.md).

## API keys and configuration

`.env` at the repository root is read automatically by the CLI and by anything that loads the
configuration (`load_config`), so there is no need to `export` the variables. A variable that
is already set in the shell wins over the file. `.env` is gitignored; never commit it. Use
`--env-file <path>` on the CLI to read a different file (a relative path is relative to the
repository root).

Design decisions are tracked in [docs/DESIGN_DECISIONS.md](docs/DESIGN_DECISIONS.md).
