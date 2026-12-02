# Demo runs for the video (GUI)

Decision D-197 in [DESIGN_DECISIONS.md](DESIGN_DECISIONS.md). Status: written on 2026-12-01
**without running anything**: the argument handling and the pre-flight check are covered by tests
(`tests/test_e23_run.py`); the windows, RViz, the pre-roll and the hold have never run (section 5).

The runner shows one trial on screen: the Gazebo window and RViz, and your screen recording
catches both. Two forms:

- `demo` runs an **ad hoc** trial for any cached command, without a plan entry (shots a to d).
- `run --only <trial_id> --gui` runs **one plan trial** with the windows (shots e to h).

`demo` with **no arguments** runs `--command "find me food" --strategy ours` (scenario `demo`,
windows on) and prints which command it chose; this is the one-command demo of the README Quick
start. Any option you give replaces its default, and with arguments nothing else changes.

Both use the same start-up, readiness checks, shutdown and cleanup as the experiment trials and
the **cached grounding**, so Kristika needs no API key. They write to
`results/demo/<machine>/trials.jsonl` and **never to `results/e2_e3/`** (`run --gui` also runs a
trial again if it has finished before). `--gui` with more than one trial is refused. Without
`--gui` nothing changes: the experiment runs stay headless.

When the simulation window is up the runner prints
`*** The simulation window is ready: START YOUR SCREEN RECORDING NOW. The trial ... starts in 15 s. ***`
and waits `run.demo_pre_roll_s` (15 s, `configs/e2_e3.json`); when the trial ends it keeps the
simulation up for `run.demo_hold_s` (8 s) and says when to stop recording, then shuts down.

## 0. Before you start (once)

The four demo commands live in `demo_commands` of `configs/e2_e3.json`. They must be in the
grounding cache (`data/grounding_cache/`): Ansh grounds them once with the Gemini key and commits
the cache, Kristika pulls it.

**Ansh, on the Mac** (key in `.env`):

```
cd ~/Desktop/sem3/Robotics/final_proj/semantic-room-search
source .venv/bin/activate
export SEMANTIC_ROOM_SEARCH_ROOT=$PWD
python -m lang_grounding.e23_run warm-cache
```

`warm-cache` prints, for each demo command, its **targets, room_constraint and the top three
rooms**: read them before you record (for example "find me food" should give food objects and put
K and D first; the bedroom command should have a room constraint of the bedrooms). Then commit and
push `data/grounding_cache/`. Until the demo commands are cached, **every** run (also the normal
ones) stops at the pre-flight check with "not in the grounding cache".

**Kristika, on WSL:** `git pull`, build and source ROS as in
[EXPERIMENTS.md](EXPERIMENTS.md) section 4, then:

```
cd /mnt/c/Users/krist/semantic-room-search
export SEMANTIC_ROOM_SEARCH_ROOT=$PWD
export PYTHONPATH=$PWD/src:$PYTHONPATH
```

Check without starting anything (prints the commands and any problem):

```
python -m lang_grounding.e23_run demo --command "find the remote" --strategy ours --dry-run     # Mac
python3 -m lang_grounding.e23_run demo --command "find the remote" --strategy ours --dry-run    # WSL
```

Close other Gazebo/RViz windows first: the runner kills this user's leftover gz/ros2 processes
at the start and the end of every run.

## 1. The shots

Each block has the command for the Mac (`python`) and for WSL (`python3`). The simulated times
and path lengths named below are from the WSL experiment run (`results/analysis/SUMMARY.md`);
a demo run can differ a little.

### a. "find the remote" (demo scene, strategy ours)

The remote is in the living room (LR) of the demo scene. The robot starts in the entry hall.

```
python -m lang_grounding.e23_run demo --command "find the remote" --strategy ours      # Mac
python3 -m lang_grounding.e23_run demo --command "find the remote" --strategy ours     # WSL
```

### b. "find me food" (a category command; also what `demo` does with no arguments)

The command names no object: the grounding turns it into several food classes and a prior over
the rooms. The demo scene has food in the kitchen (K) and the dining area (D).

```
python -m lang_grounding.e23_run demo                                                  # Mac, the same
python3 -m lang_grounding.e23_run demo                                                 # WSL, the same
python -m lang_grounding.e23_run demo --command "find me food" --strategy ours         # Mac
python3 -m lang_grounding.e23_run demo --command "find me food" --strategy ours        # WSL
```

### c. "I'm thirsty" (a need)

```
python -m lang_grounding.e23_run demo --command "I'm thirsty" --strategy ours          # Mac
python3 -m lang_grounding.e23_run demo --command "I'm thirsty" --strategy ours         # WSL
```

### d. "look in the bedroom next to the living room for a book" (relational)

The book is in bedroom 1 (B1) of the demo scene. This is the command that needs the scene graph
(which rooms are next to the living room).

```
python -m lang_grounding.e23_run demo --command "look in the bedroom next to the living room for a book" --strategy ours      # Mac
python3 -m lang_grounding.e23_run demo --command "look in the bedroom next to the living room for a book" --strategy ours     # WSL
```

### e. Side by side: `e2_p08_ours` and `e2_p08_sweep` (laptop in bedroom 2)

The same world (scenario `e2_e3_p08`) under two strategies. Record them one after the other, the
same way, and put the two videos side by side in the editor. In the experiment run `ours` needed
85.8 s of simulated time and 13.9 m, `sweep` 192.6 s and 29.1 m.

```
python -m lang_grounding.e23_run run --only e2_p08_ours --gui      # Mac
python -m lang_grounding.e23_run run --only e2_p08_sweep --gui     # Mac
python3 -m lang_grounding.e23_run run --only e2_p08_ours --gui     # WSL
python3 -m lang_grounding.e23_run run --only e2_p08_sweep --gui    # WSL
```

### f. Implausible placement: `e2_p06_ours` (orange in bedroom 2)

An orange in a bedroom: the prior ranks the kitchen first, so `ours` searches K, LR and D before
B2. A long clip (about 236 s and 40 m in the experiment run): speed it up (section 2).

```
python -m lang_grounding.e23_run run --only e2_p06_ours --gui      # Mac
python3 -m lang_grounding.e23_run run --only e2_p06_ours --gui     # WSL
```

### g. Clutter: `e3_c10_s2_p04` (10 clutter objects, seed 2, remote in the living room)

```
python -m lang_grounding.e23_run run --only e3_c10_s2_p04 --gui      # Mac
python3 -m lang_grounding.e23_run run --only e3_c10_s2_p04 --gui     # WSL
```

### h. The honest failure: `e2_p05_ours` (cell phone, a flat object)

The cell phone is 8 mm thick: the robot finds it, but the touch does not pass the Gazebo check
(`found_touch_failed`; the robot's bumper sits above a flat object, D-095). It failed under all
four strategies in the experiment run. Say so in the video: it is a limit of the touch step, not
of the search.

```
python -m lang_grounding.e23_run run --only e2_p05_ours --gui      # Mac
python3 -m lang_grounding.e23_run run --only e2_p05_ours --gui     # WSL
```

After a run, the record (the room order, the decisions with the travel costs, the touch result)
is the last line of `results/demo/<machine>/trials.jsonl`.

## 2. Tips

- **Screen recording.** Mac: Cmd+Shift+5 (Record Entire Screen), or QuickTime Player, File, New
  Screen Recording. WSL: Gazebo and RViz open as WSLg windows on the Windows desktop; record with
  OBS Studio (Display Capture, or Window Capture for each window) or Xbox Game Bar (Win+Alt+R,
  records the active window only). Start the recording when the runner prints the
  "START YOUR SCREEN RECORDING NOW" line and stop it after the "trial has ended" line.
- **Resolution.** Record at 1920x1080, 30 fps. Put the Gazebo window and RViz side by side (each
  about half of the screen) before the run; make RViz fonts and the Gazebo window large enough
  to read at 1080p. Close everything else on the screen.
- **RViz must show the path and the room order.** In RViz (Fixed Frame `map`) enable the Map, the
  robot model, the Nav2 global plan (a Path display on `/plan`) and the local plan. **No node draws
  the room order in RViz**: the repository publishes no marker for it. Show it another way: read
  `room_order` and `decisions` from the record after the run and add them as text in the editor,
  or show the terminal of the runner. This has not been checked in RViz.
- **Long clips.** The searches in f and h take 4 to 5 minutes of simulated time. Speed up the
  driving with a speed ramp in the video editor (2x to 4x) and play the final approach and the touch
  at normal speed. Do not change the simulation speed itself.
- **Pre-roll and hold.** `run.demo_pre_roll_s` and `run.demo_hold_s` in `configs/e2_e3.json` set
  the wait before the trial and after it (15 s and 8 s).
- **If something fails.** The runner shuts everything down and prints the reason; the logs of the
  processes are in `results/demo/<machine>/trials/<id>/a1/`. Ctrl-C stops the run and cleans up.

## 3. What a run writes

`results/demo/<machine>/trials.jsonl` (one line per demo run, the same fields as the experiment
lines with `experiment: demo` or the plan's `experiment`) and the per-trial log folders (not
committed). Nothing is written under `results/e2_e3/`.

## 4. Changing the commands

The demo commands are `demo_commands` in `configs/e2_e3.json` (plain text: letters, digits and
`' ? . , ! -`). After changing them, run `warm-cache` again on the Mac and commit the cache. A
command that is not in the list still runs with `demo` if its answer is in the cache.

## 5. Not verified (needs a run)

The Gazebo window and RViz starting through `trial.launch.py gui:=true rviz:=true` from the
runner on WSL and on the Mac (RViz in the pixi environment in particular), the pre-roll and hold
timing, the shutdown of GUI processes (the cleanup patterns include `gz sim` and `rviz2`), whether
the Nav2 path is visible in the default RViz configuration, and the four demo answers of the
model (read them in the `warm-cache` output).
