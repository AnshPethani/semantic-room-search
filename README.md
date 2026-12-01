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
`src/lang_grounding/oracle_detector.py` (no ROS); see the same document. Its `max_range`
parameter defaults to 3.0 m, the range agreed for E2 and E3 (D-155).

`yolo_detector_node` is the camera-based alternative to the oracle (same topic and message,
`source: yolo`; YOLOv8n exported once to ONNX outside ROS), and `yolo_vs_oracle_node` scores it
against the oracle (recall, false positives, position error, go/no-go). The spike was run and was
**NO-GO with off-the-shelf weights** (recall 0 of 4), so the experiments use the oracle: the
detector is a flag, `oracle` by default, `yolo` optional. Both nodes stay documented and working;
result, export and run steps and suggested report wording are in [docs/YOLO.md](docs/YOLO.md).

`task_manager_node` runs one search trial per call (grounding, room order, Nav2 to viewpoints,
turns, detections, touch) and appends a record to `results/trials/trials.jsonl`; its loop is
`ros/lang_grounding_ros/lang_grounding_ros/trial.py` (no ROS, tested with a fake robot).

## E2/E3 experiments

`python -m lang_grounding.e23_run` makes the experiment plan (`plan`), grounds its commands once
with the model so the other machine needs no key (`warm-cache`), runs the trials unattended, one
fresh headless simulation each, resumable and splittable between machines (`run --shard 1/2`),
and combines the results (`merge`). Written but not yet run; commands for the Mac and for WSL,
expected times and troubleshooting are in [docs/EXPERIMENTS.md](docs/EXPERIMENTS.md).

## Tests and lint

```
pytest
ruff check .
```

Design decisions are tracked in [docs/DESIGN_DECISIONS.md](docs/DESIGN_DECISIONS.md).
