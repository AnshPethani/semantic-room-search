# E2/E3 tables

Touch success = the Gazebo truth check passes AND the touched model is the planted target (model name `obj_<target with spaces as underscores>_<k>`). Every trial has one class: `found_touched_correct`, `touched_wrong_object`, `found_touch_failed` (a target was detected, the touch or its truth check failed, or there is no Gazebo verdict), `not_found`, `timeout`, `grounding_failed` (a failed trial, D-008) or `infra_failure` (not a task outcome; left out of every rate). "Found" is reported separately: the first detection is of the planted target class.

### Table 1: E2 by strategy (all placements, and without p03)

Touch success = Gazebo truth check passes and the planted target was touched. Times are simulated seconds. t detect is over the trials that detected the target.

| trials | strategy | n | found | found, 95% CI | touch success | touch success, 95% CI | t detect, median (s) | t detect, mean (s) | t finish, median (s) | t finish, mean (s) | path, median (m) | path, mean (m) | rooms visited, median | collisions, mean |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all | ours | 10 | 10/10 | 100% (72–100%) | 9/10 | 90% (60–98%) | 49.2 | 107.3 | 69.1 | 125.5 | 11.1 | 18.1 | 1.50 | 0.00 |
| all | nearest | 10 | 10/10 | 100% (72–100%) | 8/10 | 80% (49–94%) | 102.3 | 115.8 | 123.7 | 134.1 | 19.3 | 21.3 | 1.50 | 0.00 |
| all | sweep | 10 | 10/10 | 100% (72–100%) | 9/10 | 90% (60–98%) | 98.7 | 134.8 | 119.9 | 153.2 | 17.4 | 21.3 | 1.50 | 0.00 |
| all | oracle | 10 | 10/10 | 100% (72–100%) | 9/10 | 90% (60–98%) | 32.4 | 38.3 | 52.8 | 56.6 | 8.84 | 9.16 | 0.50 | 0.00 |
| excl p03 | ours | 9 | 9/9 | 100% (70–100%) | 8/9 | 89% (57–98%) | 65.7 | 116.6 | 85.8 | 135.1 | 13.9 | 19.3 | 2 | 0.00 |
| excl p03 | nearest | 9 | 9/9 | 100% (70–100%) | 7/9 | 78% (45–94%) | 116.8 | 126.0 | 139.5 | 144.7 | 23.1 | 22.9 | 2 | 0.00 |
| excl p03 | sweep | 9 | 9/9 | 100% (70–100%) | 8/9 | 89% (57–98%) | 109.7 | 147.2 | 132.8 | 166.0 | 19.2 | 22.8 | 2 | 0.00 |
| excl p03 | oracle | 9 | 9/9 | 100% (70–100%) | 8/9 | 89% (57–98%) | 33.3 | 40.0 | 53.4 | 58.6 | 9.41 | 9.37 | 1 | 0.00 |

### Table 2: E2 plausible against implausible placements, per strategy

Groups with fewer than 5 trials are flagged: read these as single cases.

| strategy | placements | n | found | touch success | t finish, median (s) | path, median (m) | flag |
|---|---|---|---|---|---|---|---|
| ours | plausible | 8 | 8/8 | 7/8 | 48.3 | 8.00 | – |
| ours | implausible | 2 | 2/2 | 2/2 | 267.5 | 33.8 | small n |
| nearest | plausible | 8 | 8/8 | 6/8 | 76.5 | 11.9 | – |
| nearest | implausible | 2 | 2/2 | 2/2 | 241.9 | 35.7 | small n |
| sweep | plausible | 8 | 8/8 | 7/8 | 75.7 | 11.9 | – |
| sweep | implausible | 2 | 2/2 | 2/2 | 305.4 | 36.6 | small n |
| oracle | plausible | 8 | 8/8 | 7/8 | 48.3 | 8.05 | – |
| oracle | implausible | 2 | 2/2 | 2/2 | 60.9 | 10.7 | small n |

### Table 3a: E2 per placement, sim time to finish (s)

One row per placement: the same world under every strategy. The median and mean rows are over the placements of that set.

| trials | placement | target | room | plausible | ours | nearest | sweep | oracle |
|---|---|---|---|---|---|---|---|---|
| all | p01 | bowl | K | yes | 39.6 | 40.5 | 39.9 | 41.9 |
| all | p02 | sandwich | K | yes | 35.7 | 34.9 | 34.8 | 34.7 |
| all | p03 | cup | K | yes | 38.9 | 39.0 | 38.7 | 38.8 |
| all | p04 | remote | LR | yes | 52.4 | 107.9 | 107.1 | 52.1 |
| all | p05 | cell phone | B1 | yes | 284.7 | 276.7 | 331.4 | 105.4 |
| all | p06 | orange | B2 | no | 235.9 | 230.2 | 238.0 | 62.8 |
| all | p07 | banana | D | yes | 138.3 | 139.5 | 132.8 | 53.4 |
| all | p08 | laptop | B2 | yes | 85.8 | 173.6 | 192.6 | 73.6 |
| all | p09 | bottle | B1 | no | 299.0 | 253.5 | 372.9 | 59.1 |
| all | p10 | apple | K | yes | 44.3 | 45.1 | 44.3 | 44.4 |
| all | median | – | – | – | 69.1 | 123.7 | 119.9 | 52.8 |
| all | mean | – | – | – | 125.5 | 134.1 | 153.2 | 56.6 |
| excl p03 | p01 | bowl | K | yes | 39.6 | 40.5 | 39.9 | 41.9 |
| excl p03 | p02 | sandwich | K | yes | 35.7 | 34.9 | 34.8 | 34.7 |
| excl p03 | p04 | remote | LR | yes | 52.4 | 107.9 | 107.1 | 52.1 |
| excl p03 | p05 | cell phone | B1 | yes | 284.7 | 276.7 | 331.4 | 105.4 |
| excl p03 | p06 | orange | B2 | no | 235.9 | 230.2 | 238.0 | 62.8 |
| excl p03 | p07 | banana | D | yes | 138.3 | 139.5 | 132.8 | 53.4 |
| excl p03 | p08 | laptop | B2 | yes | 85.8 | 173.6 | 192.6 | 73.6 |
| excl p03 | p09 | bottle | B1 | no | 299.0 | 253.5 | 372.9 | 59.1 |
| excl p03 | p10 | apple | K | yes | 44.3 | 45.1 | 44.3 | 44.4 |
| excl p03 | median | – | – | – | 85.8 | 139.5 | 132.8 | 53.4 |
| excl p03 | mean | – | – | – | 135.1 | 144.7 | 166.0 | 58.6 |

### Table 3b: E2 per placement, path length (m)

One row per placement: the same world under every strategy. The median and mean rows are over the placements of that set.

| trials | placement | target | room | plausible | ours | nearest | sweep | oracle |
|---|---|---|---|---|---|---|---|---|
| all | p01 | bowl | K | yes | 7.25 | 7.28 | 7.23 | 7.19 |
| all | p02 | sandwich | K | yes | 5.62 | 5.62 | 5.62 | 5.62 |
| all | p03 | cup | K | yes | 7.24 | 7.24 | 7.26 | 7.26 |
| all | p04 | remote | LR | yes | 7.75 | 15.6 | 15.6 | 7.82 |
| all | p05 | cell phone | B1 | yes | 40.3 | 44.6 | 47.2 | 10.2 |
| all | p06 | orange | B2 | no | 40.2 | 28.8 | 28.0 | 12.0 |
| all | p07 | banana | D | yes | 23.0 | 23.1 | 19.2 | 10.1 |
| all | p08 | laptop | B2 | yes | 13.9 | 29.8 | 29.1 | 13.7 |
| all | p09 | bottle | B1 | no | 27.4 | 42.6 | 45.2 | 9.41 |
| all | p10 | apple | K | yes | 8.26 | 8.27 | 8.27 | 8.27 |
| all | median | – | – | – | 11.1 | 19.3 | 17.4 | 8.84 |
| all | mean | – | – | – | 18.1 | 21.3 | 21.3 | 9.16 |
| excl p03 | p01 | bowl | K | yes | 7.25 | 7.28 | 7.23 | 7.19 |
| excl p03 | p02 | sandwich | K | yes | 5.62 | 5.62 | 5.62 | 5.62 |
| excl p03 | p04 | remote | LR | yes | 7.75 | 15.6 | 15.6 | 7.82 |
| excl p03 | p05 | cell phone | B1 | yes | 40.3 | 44.6 | 47.2 | 10.2 |
| excl p03 | p06 | orange | B2 | no | 40.2 | 28.8 | 28.0 | 12.0 |
| excl p03 | p07 | banana | D | yes | 23.0 | 23.1 | 19.2 | 10.1 |
| excl p03 | p08 | laptop | B2 | yes | 13.9 | 29.8 | 29.1 | 13.7 |
| excl p03 | p09 | bottle | B1 | no | 27.4 | 42.6 | 45.2 | 9.41 |
| excl p03 | p10 | apple | K | yes | 8.26 | 8.27 | 8.27 | 8.27 |
| excl p03 | median | – | – | – | 13.9 | 23.1 | 19.2 | 9.41 |
| excl p03 | mean | – | – | – | 19.3 | 22.9 | 22.8 | 9.37 |

### Table 4: E3 by clutter level

Strategy ours on placements p01, p02, p03, p04, p06. Clutter 0 is the E2 trials of the same strategy and placements, not run again.

| trials | clutter | n | found | found, 95% CI | touch success | touch success, 95% CI | t detect, median (s) | t detect, mean (s) | t finish, median (s) | t finish, mean (s) | path, median (m) | path, mean (m) | rooms visited, median | collisions, mean |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 0 | 5 | 5/5 | 100% (57–100%) | 5/5 | 100% (57–100%) | 25.5 | 62.5 | 39.6 | 80.5 | 7.25 | 13.6 | 1 | 0.00 |
| all | 5 | 10 | 10/10 | 100% (72–100%) | 10/10 | 100% (72–100%) | 27.9 | 61.4 | 65.9 | 93.9 | 7.84 | 12.5 | 1.00 | 0.00 |
| all | 10 | 10 | 9/10 | 90% (60–98%) | 9/10 | 90% (60–98%) | 27.7 | 84.1 | 89.3 | 143.0 | 8.11 | 18.0 | 1.00 | 0.00 |
| excl p03 | 0 | 4 | 4/4 | 100% (51–100%) | 4/4 | 100% (51–100%) | 29.2 | 72.3 | 46.0 | 90.9 | 7.50 | 15.2 | 1.00 | 0.00 |
| excl p03 | 5 | 8 | 8/8 | 100% (68–100%) | 8/8 | 100% (68–100%) | 31.4 | 71.4 | 88.5 | 107.7 | 8.51 | 13.8 | 1.00 | 0.00 |
| excl p03 | 10 | 8 | 8/8 | 100% (68–100%) | 8/8 | 100% (68–100%) | 29.0 | 91.4 | 89.3 | 127.8 | 8.10 | 15.4 | 1.00 | 0.00 |

### Table 4b: E3 by clutter level and clutter seed

Clutter 0 has no seed.

| trials | clutter | seed | n | found | found, 95% CI | touch success | touch success, 95% CI | t finish, median (s) | path, median (m) | collisions, mean |
|---|---|---|---|---|---|---|---|---|---|---|
| all | 0 | - | 5 | 5/5 | 100% (57–100%) | 5/5 | 100% (57–100%) | 39.6 | 7.25 | 0.00 |
| all | 5 | 1 | 5 | 5/5 | 100% (57–100%) | 5/5 | 100% (57–100%) | 81.9 | 8.64 | 0.00 |
| all | 5 | 2 | 5 | 5/5 | 100% (57–100%) | 5/5 | 100% (57–100%) | 39.5 | 7.29 | 0.00 |
| all | 10 | 1 | 5 | 4/5 | 80% (38–96%) | 4/5 | 80% (38–96%) | 94.4 | 8.66 | 0.00 |
| all | 10 | 2 | 5 | 5/5 | 100% (57–100%) | 5/5 | 100% (57–100%) | 43.0 | 7.56 | 0.00 |
| excl p03 | 0 | - | 4 | 4/4 | 100% (51–100%) | 4/4 | 100% (51–100%) | 46.0 | 7.50 | 0.00 |
| excl p03 | 5 | 1 | 4 | 4/4 | 100% (51–100%) | 4/4 | 100% (51–100%) | 89.7 | 8.74 | 0.00 |
| excl p03 | 5 | 2 | 4 | 4/4 | 100% (51–100%) | 4/4 | 100% (51–100%) | 67.3 | 7.81 | 0.00 |
| excl p03 | 10 | 1 | 4 | 4/4 | 100% (51–100%) | 4/4 | 100% (51–100%) | 89.3 | 8.02 | 0.00 |
| excl p03 | 10 | 2 | 4 | 4/4 | 100% (51–100%) | 4/4 | 100% (51–100%) | 92.9 | 8.87 | 0.00 |

### Table 4c: E3 by clutter level and placement

| trials | clutter | placement | target | n | found | touch success | t finish, median (s) | path, median (m) | collisions, mean |
|---|---|---|---|---|---|---|---|---|---|
| all | 0 | p01 | bowl | 1 | 1/1 | 1/1 | 39.6 | 7.25 | 0.00 |
| all | 0 | p02 | sandwich | 1 | 1/1 | 1/1 | 35.7 | 5.62 | 0.00 |
| all | 0 | p03 | cup | 1 | 1/1 | 1/1 | 38.9 | 7.24 | 0.00 |
| all | 0 | p04 | remote | 1 | 1/1 | 1/1 | 52.4 | 7.75 | 0.00 |
| all | 0 | p06 | orange | 1 | 1/1 | 1/1 | 235.9 | 40.2 | 0.00 |
| all | 5 | p01 | bowl | 2 | 2/2 | 2/2 | 44.7 | 8.04 | 0.00 |
| all | 5 | p02 | sandwich | 2 | 2/2 | 2/2 | 58.1 | 6.19 | 0.00 |
| all | 5 | p03 | cup | 2 | 2/2 | 2/2 | 38.8 | 7.24 | 0.00 |
| all | 5 | p04 | remote | 2 | 2/2 | 2/2 | 96.3 | 8.51 | 0.00 |
| all | 5 | p06 | orange | 2 | 2/2 | 2/2 | 231.7 | 32.5 | 0.00 |
| all | 10 | p01 | bowl | 2 | 2/2 | 2/2 | 38.0 | 6.69 | 0.00 |
| all | 10 | p02 | sandwich | 2 | 2/2 | 2/2 | 61.5 | 6.69 | 0.00 |
| all | 10 | p03 | cup | 2 | 1/2 | 1/2 | 203.7 | 28.1 | 0.00 |
| all | 10 | p04 | remote | 2 | 2/2 | 2/2 | 118.7 | 9.43 | 0.00 |
| all | 10 | p06 | orange | 2 | 2/2 | 2/2 | 292.9 | 38.8 | 0.00 |
| excl p03 | 0 | p01 | bowl | 1 | 1/1 | 1/1 | 39.6 | 7.25 | 0.00 |
| excl p03 | 0 | p02 | sandwich | 1 | 1/1 | 1/1 | 35.7 | 5.62 | 0.00 |
| excl p03 | 0 | p04 | remote | 1 | 1/1 | 1/1 | 52.4 | 7.75 | 0.00 |
| excl p03 | 0 | p06 | orange | 1 | 1/1 | 1/1 | 235.9 | 40.2 | 0.00 |
| excl p03 | 5 | p01 | bowl | 2 | 2/2 | 2/2 | 44.7 | 8.04 | 0.00 |
| excl p03 | 5 | p02 | sandwich | 2 | 2/2 | 2/2 | 58.1 | 6.19 | 0.00 |
| excl p03 | 5 | p04 | remote | 2 | 2/2 | 2/2 | 96.3 | 8.51 | 0.00 |
| excl p03 | 5 | p06 | orange | 2 | 2/2 | 2/2 | 231.7 | 32.5 | 0.00 |
| excl p03 | 10 | p01 | bowl | 2 | 2/2 | 2/2 | 38.0 | 6.69 | 0.00 |
| excl p03 | 10 | p02 | sandwich | 2 | 2/2 | 2/2 | 61.5 | 6.69 | 0.00 |
| excl p03 | 10 | p04 | remote | 2 | 2/2 | 2/2 | 118.7 | 9.43 | 0.00 |
| excl p03 | 10 | p06 | orange | 2 | 2/2 | 2/2 | 292.9 | 38.8 | 0.00 |

### Table 7: mean SPL (success weighted by path length)

SPL_i = S_i · l_i / max(p_i, l_i): S_i = 1 for a found_touched_correct trial and 0 otherwise, p_i = the trial's path length, l_i = the shortest path of the placement. The true shortest (geodesic) path is not recorded, so l_i is the best observed one: the minimum path length among the successful E2 trials of any strategy on the same placement. A failed trial scores 0, so the mean is over all trials of the group (infrastructure failures excluded).

| experiment | trials | strategy / clutter | n | successes | mean SPL |
|---|---|---|---|---|---|
| E2 | all placements | ours | 10 | 9 | 0.71 |
| E2 | all placements | nearest | 10 | 8 | 0.56 |
| E2 | all placements | sweep | 10 | 9 | 0.61 |
| E2 | all placements | oracle | 10 | 9 | 0.90 |
| E2 | plausible only | ours | 8 | 7 | 0.80 |
| E2 | plausible only | nearest | 8 | 6 | 0.62 |
| E2 | plausible only | sweep | 8 | 7 | 0.69 |
| E2 | plausible only | oracle | 8 | 7 | 0.87 |
| E2 | implausible only | ours | 2 | 2 | 0.32 |
| E2 | implausible only | nearest | 2 | 2 | 0.32 |
| E2 | implausible only | sweep | 2 | 2 | 0.32 |
| E2 | implausible only | oracle | 2 | 2 | 1.00 |
| E2 | excl p03 | ours | 9 | 8 | 0.67 |
| E2 | excl p03 | nearest | 9 | 7 | 0.51 |
| E2 | excl p03 | sweep | 9 | 8 | 0.57 |
| E2 | excl p03 | oracle | 9 | 8 | 0.89 |
| E3 | all | clutter 0 | 5 | 5 | 0.86 |
| E3 | all | clutter 5 | 10 | 10 | 0.82 |
| E3 | all | clutter 10 | 10 | 9 | 0.69 |
| E3 | excl p03 | clutter 0 | 4 | 4 | 0.82 |
| E3 | excl p03 | clutter 5 | 8 | 8 | 0.78 |
| E3 | excl p03 | clutter 10 | 8 | 8 | 0.74 |

### Table 7b: the best observed shortest path per placement

No successful trial on a placement: no reference path, and every SPL there is 0.

| placement | target | room | plausible | shortest observed (m) | best_trial | successful_e2_trials |
|---|---|---|---|---|---|---|
| p01 | bowl | K | yes | 7.19 | e2_p01_oracle | 4 |
| p02 | sandwich | K | yes | 5.62 | e2_p02_oracle | 4 |
| p03 | cup | K | yes | 7.24 | e2_p03_nearest | 4 |
| p04 | remote | LR | yes | 7.75 | e2_p04_ours | 4 |
| p05 | cell phone | B1 | yes | – | – | 0 |
| p06 | orange | B2 | no | 12.0 | e2_p06_oracle | 4 |
| p07 | banana | D | yes | 10.1 | e2_p07_oracle | 4 |
| p08 | laptop | B2 | yes | 13.7 | e2_p08_oracle | 3 |
| p09 | bottle | B1 | no | 9.41 | e2_p09_oracle | 4 |
| p10 | apple | K | yes | 8.26 | e2_p10_ours | 4 |

### Proposal goals (the goals of Table 1 of the proposal)

| goal | measured | status |
|---|---|---|
| Grounding: top-1 >= 80% and top-2 >= 90% (E1, n = 39) | top-1 / top-2, gemini_full is the method of the system: gemini_full 88.5% / 97.4% (met); gemini_names_only 80.8% / 93.6% (met); keyword 76.9% / 84.4% (not met); uniform 37.2% / 62.6% (not met); ollama_full 26.9% / 62.0% (not met); ollama_names_only 6.0% / 37.6% (not met) | met |
| Success >= 85% over >= 30 trials per method | touch success over all trials of the method: ours: 28/30 = 93.3%; nearest: 8/10 = 80.0%; sweep: 9/10 = 90.0%; oracle: 9/10 = 90.0%; fewer than 30 trials: nearest (10), sweep (10), oracle (10) | partly met (ours meet it; nearest: 10 trials, fewer than 30, success 80.0%, below 85%; sweep: 10 trials, fewer than 30; oracle: 10 trials, fewer than 30) |
| SPL: ours greater than nearest and sweep (E2, mean SPL, best-observed shortest path) | mean SPL, all placements: ours 0.706, nearest 0.556, sweep 0.612, oracle 0.899; plausible only: ours 0.802, nearest 0.615, sweep 0.686, oracle 0.873; excl p03: ours 0.673, nearest 0.506, sweep 0.569, oracle 0.888 | met |
| Path length and time to find at least 30% lower than sweep, plausible placements (time to find = sim time to the first detection) | 8 plausible placements; path median: ours 8.0, sweep 11.9, 33% lower; path mean: ours 14.2, sweep 17.4, 19% lower; time to find median: ours 29.2, sweep 56.4, 48% lower; time to find mean: ours 71.1, sweep 96.2, 26% lower | partly met (30% reached for path median, time to find median; not for path mean, time to find mean) |
| Collisions: share of E3 clutter-5 trials with any collision <= 5% | 0 of 10 trials (0.0%) | met |
| Touch success >= 90% of found targets | overall (unique trials): 54/59 found targets touched = 91.5%; E2 alone: 35/40 found targets touched = 87.5%; E3 alone: 19/19 found targets touched = 100.0% | partly met (met for overall (unique trials), E3 alone; not for E2 alone) |
| LLM latency, hosted vs local (E1; the task gave no numeric threshold: counted as met when both are measured and compared) | hosted (gemini_full) mean 1.05 s, median 1.06, p95 1.33; local (ollama_full, llama3.1:8b) mean 4.29 s, median 4.12, p95 4.86; the hosted mean is 4.1 times lower | met |

### Table 5: every trial that is not found_touched_correct

| trial_id | class | strategy | target | room | plausible | reason | touch_outcome | truth gap (m) | truth bearing (deg) | collisions | rooms_searched | rooms_reached |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| e2_p05_ours | found_touch_failed | ours | cell phone | B1 | yes | touch:truth_fail | truth_fail | 0.11 | 19.2 | 0 | LR>B2>K>D>B1 | LR,B2,K,D,B1 |
| e2_p05_nearest | found_touch_failed | nearest | cell phone | B1 | yes | touch:truth_fail | truth_fail | 0.12 | 16.2 | 0 | K>LR>D>B2>B1 | K,LR,D,B2,B1 |
| e2_p05_sweep | found_touch_failed | sweep | cell phone | B1 | yes | touch:truth_fail | truth_fail | 0.10 | 24.4 | 0 | K>LR>D>B2>B1 | K,LR,D,B2,B1 |
| e2_p05_oracle | found_touch_failed | oracle | cell phone | B1 | yes | touch:truth_fail | truth_fail | 0.11 | 20.2 | 0 | B1 | B1 |
| e2_p08_nearest | found_touch_failed | nearest | laptop | B2 | yes | touch:truth_fail | truth_fail | 0.03 | -15.8 | 0 | K>LR>D>B2 | K,LR,D |
| e3_c10_s1_p03 | not_found | ours | cup | K | yes | all_rooms_searched | – | – | – | 0 | K>LR>D>B1>B2 | K,LR,D,B1,B2 |

### Table 6: run quality

| item | value |
|---|---|
| trials (one row per trial id) | 60 |
| extra lines for the same trial id (dropped) | 0 |
| finished (a task outcome) | 60 |
| infrastructure failures | 0 |
| trials with more than one attempt | 0 |
| trials with detections_ignored > 0 | 0 |
| trials whose record has no detector field (older code) | 0 |
| touches without a Gazebo verdict | 0 |
| wall time per trial, median (s) | 334.2 |
| wall time per trial, max (s) | 1681.9 |
| wall time per trial, longest trial | e3_c10_s1_p03 |
| wall time of all trials (hours) | 8.32 |
| grounding source | cache: 60 |
| grounding mode | cache: 60 |
| detector | oracle: 60 |
| machine | Kristika: 60 |
| classes | found_touched_correct: 54, found_touch_failed: 5, not_found: 1 |

### Cross-machine check (Mac against WSL, one trial each)

| trial_id | machine | class | found | t detect (s) | t finish (s) | path (m) | collisions | wall (s) | path, mac minus wsl (m) |
|---|---|---|---|---|---|---|---|---|---|
| e2_p01_ours | wsl | found_touched_correct | yes | 25.5 | 39.6 | 7.25 | 0 | 224.2 | – |
| e2_p01_ours | mac | found_touched_correct | yes | 26.8 | 41.2 | 7.45 | 0 | 86.6 | 0.20 |
| e2_p06_sweep | wsl | found_touched_correct | yes | 218.4 | 238.0 | 28.0 | 0 | 881.1 | – |
| e2_p06_sweep | mac | found_touched_correct | yes | 214.7 | 234.6 | 28.8 | 0 | 291.4 | 0.83 |
