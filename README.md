# semantic-room-search

LLM-grounded semantic object search in a known floorplan (CSC 591 Advanced Robotics).

The `lang_grounding` package turns a natural-language command into target objects and a
probability prior over rooms. It is pure Python with no ROS dependency; the ROS 2 packages that use
it (the grounding service, the oracle detector, the task manager) are in `ros/`.

## Setup

```
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env   # then fill in GEMINI_API_KEY and GEMINI_MODEL
```

`.env` at the repository root is read automatically by the CLI and by anything that loads the
configuration (`load_config`), so there is no need to `export` the variables. A variable that
is already set in the shell wins over the file. `.env` is gitignored; never commit it. Use
`--env-file <path>` on the CLI to read a different file (a relative path is relative to the
repository root).

## Try it

```
# offline, no key needed
python -m lang_grounding.ground "find the banana" --backend fake --no-log

# Gemini, using the key and model from .env
python -m lang_grounding.ground "find the banana" --backend gemini --no-log
```

## ROS 2

`ros/semantic_msgs` (messages and the `/ground_command` service type) and `ros/lang_grounding_ros`
(thin nodes around this library) are built in a ROS 2 Jazzy environment of their own, not in the
`.venv`: pixi (RoboStack) on Ansh's Mac, apt ROS 2 on Ubuntu in WSL on Kristika's machine (both
verified, with the steps in [docs/ROS.md](docs/ROS.md), which also has the run commands,
parameters and what has and has not been exercised).

The same package also has the oracle detector (`oracle_detector_node`, `/semantic/detections`):
a perfect-camera stand-in for YOLO that reads `data/objects_<scenario>.json`. Its logic is
`src/lang_grounding/oracle_detector.py` (no ROS); see the same document.

`task_manager_node` runs one search trial per call (grounding, room order, Nav2 to viewpoints,
turns, detections, touch) and appends a record to `results/trials/trials.jsonl`; its loop is
`ros/lang_grounding_ros/lang_grounding_ros/trial.py` (no ROS, tested with a fake robot).

## Tests and lint

```
pytest
ruff check .
```

Design decisions are tracked in [docs/DESIGN_DECISIONS.md](docs/DESIGN_DECISIONS.md).
