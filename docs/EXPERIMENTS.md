# Running E2 and E3 (the trial runner)

Decisions D-190 to D-194 in [DESIGN_DECISIONS.md](DESIGN_DECISIONS.md). Status: **run on
2026-12-01**: all 60 planned trials finished on WSL (Kristika's machine) and two ran on the Mac;
section 9 has the measured numbers, section 7 what the runs verified and what is still unverified.
The runner was written on 2026-11-30; D-190 to D-194 are Accepted as built, and Kristika has not
reviewed them. The plan, the result bookkeeping and the command building are also covered by tests
(`tests/test_e23_plan.py`, `tests/test_e23_run.py`).

The runner is `python -m lang_grounding.e23_run` (code: `src/lang_grounding/e23_*.py`, settings:
`configs/e2_e3.json`). It starts ROS only as processes, so it runs in the repository `.venv` on the
Mac and in plain Python on WSL.

## 1. What is run

**Plan (60 trials, same on both machines).** `plan` writes `results/plans/e2_e3_plan.json` and one
scenario file per placement (`results/plans/scenarios/`) from a fixed seed.

- **E2: 10 placements x 4 strategies (ours, nearest, sweep, oracle) = 40 trials.** The same ten
  placements are used for every strategy (paired design). A placement is the demo scenario with
  one target class moved into a room: 8 plausible (a room with a keyword-table prior of at least
  0.20 for that class) and 2 implausible (prior at most 0.075), 80/20. The target is never in
  room E; the task manager never searches E (`no_target_rooms`). The other 11 objects stay where
  they are. Ten different target classes; each placement has one command text (five phrasings).
- **E3: strategy `ours` on 5 of the E2 placements (4 plausible, 1 implausible), clutter 0, 5 and
  10, with 2 clutter seeds for 5 and 10: 20 trials.** Clutter 0 has no seed and is the same world
  as the E2 `ours` trial, so level 0 is those 5 E2 trials, not run again.
- **Why not 45 trials for E3:** 3 seeds at 3 levels on 5 placements would be 85 trials in total;
  that is more than the time allows, so E3 is reduced to the 20 trials above (60 in all). To
  change it, edit `configs/e2_e3.json` (`e3.clutter_seeds`, `e3.placements`), run `plan` again and
  commit the new plan.

Trial ids: `e2_p03_ours`, `e3_c10_s2_p01` (clutter 10, seed 2, placement p01).

**Per trial** the runner starts a fresh headless simulation (`trial.launch.py ... gui:=false
rviz:=false`, with the placement's scenario file and the clutter settings), waits until the camera,
lidar, odometry and bumper topics exist and Nav2 is active and the objects are spawned, starts the
grounding service and the detector, runs the task manager (`timeout_s` 600), reads its record and
shuts everything down (the whole process group, then leftover gz/ruby/ros2 processes) before the
next trial. A simulation is never reused.

**Detector:** `--detector oracle` (default, `max_range` 3.0 m) or `--detector yolo` (the YOLO node
with reliable image QoS). The YOLO spike was NO-GO (D-187), so use the oracle for the results; with
`yolo` the output folder is `<machine>-yolo` so the results never mix. The runner passes the flag
to the task manager as `detector` and `detection_source`: the trial record then says which
detector the trial used (`detector`), and detections of any other source are ignored and counted
(`detections_ignored`), so a stray second detector cannot leak into a trial. Without
`detection_source` (for example a hand-started task manager) every source is accepted, as before.
The merge table has a `detector` column and warns if one group mixes detectors.

**Grounding without a key or network (D-193).** The commands of the plan are grounded once on a
machine with the Gemini key (`warm-cache`) and the answers are committed in
`data/grounding_cache/` (with a `MANIFEST.json` naming the backend and model). The runner starts
the grounding node on that cache, so every trial's `grounding_source` is `cache` (the answer came
from the model named in the manifest). A command that is not in the cache stops the run at the
pre-flight check; it never silently falls back to the keyword table.

**Results.** One folder per machine, `results/e2_e3/<machine>/`:

- `trials.jsonl`: one line per trial. `status` is `finished` (a task outcome) or `infra_failure`.
  Task outcomes (`outcome`): `found_touched`, `found_touch_failed` (the touch failed or no known
  object matched the detection), `not_found`, `timeout`, `grounding_failed` (a failed grounding
  call is a failed trial). Infrastructure failures (simulation did not start, Nav2 never ready,
  topics missing, a process crashed, the task manager could not reach TF, Nav2 or the grounding
  service, an exception in the trial) are retried once and then recorded as `infra_failure`;
  **summaries never count them as task failures.** Each line also has the plan entry, the
  attempts with their reasons, wall and sim time, the grounding source, the machine and the
  complete task manager record.
- `trials/<trial_id>/a1/` (and `a2/`): the logs of each process (`sim`, `ground`, `detector`,
  `task_manager`), compressed and cut to the last 20000 lines, and the task manager's own
  `trials.jsonl`. These folders are not committed (`.gitignore`); `trials.jsonl` is.

## 2. Pre-flight checklist (every machine, every session)

1. `git pull` (plan, scenarios, grounding cache, code).
2. Build and source ROS (below). The package list changed with the YOLO and ground-node changes,
   so build again after a pull.
3. `chmod +x ros/house_sim/scripts/*.py` (needed on the Mac, D-132).
4. `SEMANTIC_ROOM_SEARCH_ROOT` points at the repository.
5. Fuel models downloaded and `fix_fuel_textures.py` run on this machine (D-171).
6. No other simulation, `ros2` or Gazebo process running (the runner kills leftovers of this
   user's gz/ros2/ruby processes, so close anything you want to keep).
7. `plan --check` says the plan is identical, and `run --dry-run` finds no problems.

## 3. Ansh's Mac (pixi)

The runner runs in the repository `.venv`; it starts every ROS command through
`pixi run bash -c "source install/setup.bash && ..."` from `~/Desktop/sem3/Robotics/ros_sim` (found
automatically; or set `ROS_SIM_DIR`, or pass `--launcher pixi:<dir>`).

```
cd ~/Desktop/sem3/Robotics/final_proj/semantic-room-search
git pull
source .venv/bin/activate
pip install -e ".[dev]"
chmod +x ros/house_sim/scripts/*.py
export SEMANTIC_ROOM_SEARCH_ROOT=$PWD
(cd ~/Desktop/sem3/Robotics/ros_sim && pixi run bash -c "colcon build --symlink-install --packages-select semantic_msgs lang_grounding_ros house_sim")
```

Once (the plan and the grounding cache are made here, then committed for Kristika; needs the key
in `.env`, `GEMINI_API_KEY` and `GEMINI_MODEL`, D-011):

```
python -m lang_grounding.e23_run plan
python -m lang_grounding.e23_run warm-cache
git add results/plans data/grounding_cache      # then commit and push
```

Every session:

```
python -m lang_grounding.e23_run plan --check                     # identical to the committed plan
python -m lang_grounding.e23_run run --dry-run                    # what would run; problems listed
python -m lang_grounding.e23_run run --only e2_p01_ours           # one trial first
python -m lang_grounding.e23_run run --shard 1/2                  # Ansh's half of the plan
python -m lang_grounding.e23_run run --shard 1/2                  # the same command resumes
python -m lang_grounding.e23_run merge                            # after both halves are in
```

## 4. Kristika's WSL (apt ROS 2)

ROS 2 must be sourced in the shell that starts the runner; the runner then runs the `ros2`
commands directly. The runner is plain `python3` with the library on `PYTHONPATH` (pydantic is
installed already, PyYAML comes with ROS). Use your repository path:

```
cd /mnt/c/Users/krist/semantic-room-search
git pull
chmod +x ros/house_sim/scripts/*.py
cd ~/ros2_ws && colcon build --symlink-install --base-paths /mnt/c/Users/krist/semantic-room-search/ros --packages-select semantic_msgs lang_grounding_ros house_sim && source install/setup.bash
cd /mnt/c/Users/krist/semantic-room-search
export SEMANTIC_ROOM_SEARCH_ROOT=$PWD
export PYTHONPATH=$PWD/src:$PYTHONPATH
```

No key and no network are needed for the grounding: the committed cache is used.

```
python3 -m lang_grounding.e23_run plan --check                    # identical to Ansh's plan
python3 -m lang_grounding.e23_run run --dry-run
python3 -m lang_grounding.e23_run run --only e2_p01_ours --out ~/e23_out/wsl
python3 -m lang_grounding.e23_run run --shard 2/2 --out ~/e23_out/wsl       # Kristika's half
python3 -m lang_grounding.e23_run run --shard 2/2 --out ~/e23_out/wsl       # resumes
python3 -m lang_grounding.e23_run merge --inputs ~/e23_out/wsl
```

`--out` puts the logs in the WSL file system, which is much faster than `/mnt/c`; copy
`~/e23_out/wsl/trials.jsonl` into `results/e2_e3/wsl/` (a folder with that file) to commit it. If
ROS is not sourced in that shell, pass `--launcher source:$HOME/ros2_ws/install/setup.bash`.

## 5. Time

**Measured (2026-12-01, 60 trials on WSL):** wall time per trial median 334 s (5.6 minutes), max
1682 s (`e3_c10_s1_p03`), **8.32 hours in total**; on the Mac 87 s (`e2_p01_ours`) and 291 s
(`e2_p06_sweep`) for the same trials that took 224 s and 881 s on WSL. The estimate made before the
run follows; the measured median is inside it and the total is above it (the estimate was 4 to 8
hours). Per trial: simulation start-up and Nav2 about
1 to 2.5 minutes, spawning 20 to 30 s, grounding and detector 10 s, the trial itself (t001 took
40 s and t002 92 s of simulated time; the limit is 600 s) one to ten minutes depending on the
real-time factor, shutdown about 15 s: **about 4 to 8 minutes per trial, 15 at worst** (a trial
that hits the 600 s timeout, or an infrastructure failure that is retried). **60 trials: about 4
to 8 hours in all, 2 to 4 hours per machine** with a 2-way split. A trial that fails for
infrastructure reasons costs two attempts.

## 6. Troubleshooting

- **Leftover processes** (a slow Mac, a trial killed by hand): `pgrep -fl "gz sim|ros2|ruby"`. The
  runner kills this user's leftovers at the start and end of every trial (`--no-cleanup` turns it
  off; the patterns are `run.leftover_patterns` in `configs/e2_e3.json`). By hand:
  `pkill -KILL -f "gz sim"; pkill -KILL -f ros2`.
- **Port or DDS conflicts, a second simulation seen:** the runner sets `ROS_DOMAIN_ID` (77),
  `ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST` and a private `GZ_PARTITION`, so two machines on one
  network do not see each other. Another ROS session on the same machine with domain 77 still
  does: change `run.ros_domain_id`.
- **"simulation not ready: topics missing" / "Nav2 bt_navigator is not active":** read
  `results/e2_e3/<machine>/trials/<id>/a1/sim.log.gz` (`zcat ... | tail -80`). Raise
  `run.sim_ready_timeout_s` on a slow machine. To look at it by hand:
  `ros2 launch house_sim trial.launch.py gui:=false rviz:=false` and `ros2 topic list`.
- **"not in the grounding cache":** the plan, the prompt files, the scene graph or the model changed
  since `warm-cache`; run it again on the Mac and commit `data/grounding_cache/`.
- **"ROS cannot find lang_grounding_ros":** build and source the workspace (checklist).
- **A trial seems stuck:** the task manager has its own limits; the runner kills it after
  `run.trial_wall_timeout_s` (2400 s) and records an infrastructure failure.
- **Stop the run:** Ctrl-C. The current trial is shut down and not recorded; run the same command
  again to resume. The merge shows what is still missing or only an infrastructure failure.
- **Check on a half-finished run:** `python -m lang_grounding.e23_run merge --inputs <folder>`
  (it writes `results/e2_e3/merged/` too; leave it out of later merges, the default skips it)
  prints the coverage table at any time (planned, finished, infrastructure failures, missing, and
  `found_touched` over finished trials).

## 7. What the runs verified, and what is still unverified

**Exercised by the real runs (60 trials on WSL, 2 on the Mac):** the runner on both machines (the
result lines do not record which launcher kind was used), the headless simulation with scenario files and clutter,
the readiness checks, the grounding service on the committed cache (all 60 trials report source
`cache`), the oracle detector with `detection_source` (0 ignored detections), the task manager
exit codes and records, the result lines, and the analysis of the file.

**Not exercised (no real data): the retry after an infrastructure failure (0 infrastructure
failures, 0 retried trials), Ctrl-C and resume, `--shard` and `merge` (the WSL run was the whole
plan in plan order, the Mac ran two single trials), `--detector yolo` in a trial, and the `source:`
launcher.** The leftover cleanup and the private DDS/Gazebo settings are part of every trial
unless `--no-cleanup` was given; the result files do not show whether they were needed or
whether that flag was used.

The list below was written before the runs and is kept for reference. Everything that starts a
process: the launcher on both machines (`pixi run bash -c ...`,
`source:`), whether `gui:=false` gives a working headless simulation with camera sensors on the
Mac, the readiness checks (`ros2 topic list --no-daemon`, `ros2 lifecycle get /bt_navigator`,
`gz model --list`), stopping a process group cleanly (`ros2 launch` through `pixi run`), the
leftover cleanup patterns, the private DDS/Gazebo settings, parameter passing of the command text
through `-p command:=...`, and the time per trial. Also unverified: that the grounding node starts
with a placeholder Gemini key when everything is cached, and that all ten commands pass the model's
validator on the Mac (`warm-cache` says so).

## 8. Analysis (tables, figures, summary)

```
pip install -e ".[analysis]"                 # matplotlib, for the figures only
python -m lang_grounding.e23_analyze         # reads results/e2_e3/wsl/trials.jsonl
python -m lang_grounding.e23_analyze --input results/e2_e3/wsl/trials.jsonl \
    --mac results/e2_e3/Anshs-MacBook-Air/trials.jsonl --out results/analysis
```

It does not use `merge`: the input is the one folder with all 60 trials (the Mac file is only the
cross-machine check of `e2_p01_ours` and `e2_p06_sweep`). It writes to `results/analysis/`:
CSV files of every table, `tables.md` (all tables, for pasting into the report), `SUMMARY.md`
(the measured numbers and the caveats generated from the data), and `fig_a_*`, `fig_b_*`,
`fig_c_*` as PNG and SVG (without matplotlib the tables are still written).

**Success is defined before anything is computed (D-190, D-195):** a trial is a *touch success*
only if the Gazebo truth check passes **and** the touched model is the planted target (model name
`obj_<target, spaces as underscores>_<k>`). Every trial gets one class: `found_touched_correct`,
`touched_wrong_object` (the robot went for a model that is not the planted target),
`found_touch_failed` (a target was detected, but the touch or its truth check failed, or no
Gazebo verdict exists), `not_found`, `timeout`, `grounding_failed` (a failed trial, D-008; none
expected) or `infra_failure` (not a task outcome; left out of every rate and shown separately).
*Found* is reported on its own: the first detection is of the planted target class. Some
commands ground to several targets (for example "I'm looking for the cup" gives cup, bottle,
bowl); the analysis counts the trials with more than one target and the trials that touched a
non-planted object, and computes tables 1, 3 and 4 a second time without placement p03 (its
trials ground to three targets), side by side in `SUMMARY.md`. Rates come with 95% Wilson
intervals. The tables: 1 E2 by strategy; 2 plausible against implausible placements (small n is
flagged); 3 paired per placement (time and path length); 4 E3 by clutter level, seed and
placement (level 0 = the reused E2 `ours` trials); 7 mean SPL (below); 5 every trial that is not
correct; 6 run
quality (attempts, infrastructure failures, ignored detections, wall time, grounding sources).

**SPL (the proposal's metric, table 7).** `SPL_i = S_i * l_i / max(p_i, l_i)`: `S_i` is 1 for a
`found_touched_correct` trial and 0 otherwise, `p_i` is the trial's `path_length_m`, and `l_i` is
the shortest path of the placement. **The true shortest (geodesic) path is not recorded, so `l_i`
is the best observed one:** the minimum `path_length_m` among the successful E2 trials of any
strategy on the same placement (table 7b lists it per placement; a placement without any
successful trial has no reference, and every SPL there is 0). So SPL measures the distance to the
best run that was seen, not to the optimum. A failed trial scores 0 and the mean is over all
trials of the group (infrastructure failures excluded). The mean SPL is reported per E2 strategy
(all placements, plausible only, implausible only, and without p03) and per E3 clutter level.

**Proposal goals.** `SUMMARY.md` and `tables.md` have a table with one row per goal of Table 1 of
the proposal, computed from the trials and from `results/analysis/e1_table.csv` (`--e1`): grounding
top-1 >= 80% and top-2 >= 90% (the other E1 methods are listed too); success >= 85% over >= 30
trials per method (the trials per strategy are counted, so methods with fewer than 30 are named);
SPL of ours above nearest and sweep; path length and time to find (time to the first detection) at
least 30% lower than sweep on the plausible placements (medians and means); the share of E3
clutter-5 trials with any collision <= 5%; touch success >= 90% of found targets (all 60 unique
trials, E2 alone and E3 alone); and LLM latency hosted against local (the task gave no numeric
threshold for it: the row counts as met when both are measured and compared). The status is `met`,
`not met` or `partly met (reason)`; `not assessed` appears only if an input is missing.

## 9. The measured run (2026-12-01), from `results/analysis/SUMMARY.md`

- **60 of 60 trials finished on WSL (Kristika's machine), 0 infrastructure failures**, no trial
  with a second attempt, oracle detector and grounding from the cache in all 60. Wall time per
  trial: median 334 s, max 1682 s, **8.32 h in total**. The Mac ran two of the same trials: 87 s
  and 291 s wall, path lengths 0.20 m and 0.83 m longer than on WSL, both
  `found_touched_correct`.
- **Classes:** 54 `found_touched_correct`, 5 `found_touch_failed`, 1 `not_found`. The five touch
  failures are p05 (cell phone in B1) under all four strategies and p08 (laptop in B2) under
  `nearest`; the `not_found` trial is `e3_c10_s1_p03` (clutter 10, seed 1, the longest trial).
  E2: target found in 40 of 40 trials, touch success 35 of 40.
- **Multi-target grounding.** The command for placement p03, "I'm looking for the cup", grounded to
  `targets` = [cup, bottle, bowl] (cache answer of `gemini-3.5-flash-lite`). That affects 8 of
  the 60 trials (4 in E2, 4 in E3). **No trial touched a non-planted object** (0
  `touched_wrong_object`), so the success definition (section 8) was not affected, and the
  analysis also reports tables 1, 3 and 4 without p03. The plan assumed single-target commands
  (D-190); this phrasing was not one after grounding.
- Interpretation, intervals, the sensitivity run and the caveats are in `results/analysis/`
  (`SUMMARY.md`, `tables.md`, the figures); this section only records the run.

## 10. Demo mode (for the video)

Written 2026-12-01, not run; step by step in [DEMO.md](DEMO.md), decision D-197.

- `python -m lang_grounding.e23_run demo --command "<text>" --strategy ours|nearest|sweep|oracle
  [--scenario demo] [--clutter-count N --clutter-seed S] [--detector oracle]` runs one ad hoc trial
  with the Gazebo window and RViz (`gui:=true rviz:=true`), using the same start-up, readiness,
  shutdown and cleanup as the plan trials and the cached grounding (the same pre-flight check). It
  writes to `results/demo/<machine>/`, never to `results/e2_e3/`.
- `run --only <trial_id> --gui` does the same for one plan trial (it is refused for more than one
  trial, writes to `results/demo/<machine>/` and runs the trial even if it has finished). Without
  `--gui` the runner behaves as before.
- The runner prints when the simulation window is ready ("start your screen recording now"),
  waits `run.demo_pre_roll_s` (15 s), and keeps the simulation up `run.demo_hold_s` (8 s) after the
  trial.
- `configs/e2_e3.json` has `demo_commands` (find the remote; find me food; I'm thirsty; look in
  the bedroom next to the living room for a book). `warm-cache` grounds and caches them with the
  plan's commands, prints for each its targets, room constraint and top three rooms, and lists them
  in the manifest. **The pre-flight check of every run now also covers the demo commands**, so
  after pulling this change a run stops with "not in the grounding cache" until `warm-cache` has
  been run again on the Mac and `data/grounding_cache/` committed.
