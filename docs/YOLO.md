# YOLO detector and the YOLO-versus-oracle spike

Decisions D-180 to D-187 in [DESIGN_DECISIONS.md](DESIGN_DECISIONS.md). Status: built and run on
the Mac on 2026-11-30. **Result of the spike: NO-GO with off-the-shelf weights; E2/E3 use the
oracle detector** (section "Result of the spike" below, D-187). The node, the evaluator, the
tests and these steps stay in the repository, working and documented, as a negative result and
as a starting point for fine-tuning.

What it is: `yolo_detector_node` publishes `semantic_msgs/Detection` on `/semantic/detections`
with `source: yolo`, as a drop-in replacement for the oracle node (same topic, message, `room_id`
logic and 3-frame confirmation). `yolo_vs_oracle_node` scores it against the oracle so that the
go/no-go for E2/E3 with YOLO rests on numbers.

## Result of the spike (2026-11-30): NO-GO with off-the-shelf weights

**Setup.** One tour of K, LR and D from a fresh world on the Mac, the oracle detector
(`max_range` 3.0 m) and the YOLO detector running side by side, off-the-shelf YOLOv8n ONNX with
the OpenCV dnn backend, score threshold 0.25 and also 0.1.

**Result.**

- The oracle confirmed 5 objects (orange, apple, bowl, laptop, cup). YOLO matched **0**: recall
  0 of 4 on the covered classes (apple, a plain shape, is outside the covered total).
- Best raw scores YOLO gave: laptop 0.50 (once, up close), cup 0.16, orange 0.06, bowl 0.05.
  Nothing reached a confirmation.
- Saved debug frames: the cup is large and close, about 70 px tall in the 640 letterbox, and has
  no box above 0.05. That points to a **domain gap** on the Gazebo renders (a COCO-trained model
  does not recognise the rendered mug). Apple and orange are only about 10 to 15 px tall at
  range, which points to **scale**. Both causes appear in the frames; "points to" is a reading of
  a few frames, not a measurement.

**What worked (the pipeline is sound).** Frames flow, no callback errors, 40 to 70 ms per
inference on the CPU with OpenCV dnn (so 3 Hz is reachable), and the depth projection placed
boxes in the map frame (TF at the image time, camera_info intrinsics, reliable image QoS). The
earlier "0 frames" problem was the best-effort QoS of the image subscriptions losing the large
messages on macOS; RELIABLE QoS fixed it (section 2b).

**What the run could not check.** No detection was confirmed, so there is no position error
against the oracle, no `room_id` of a YOLO detection, no check of the z-depth assumption (D-182),
no flicker measurement (D-183), and no touch with a YOLO detection (D-164).

**Conclusion.** NO-GO for E2/E3 with off-the-shelf weights: E2 and E3 run with the oracle
detector, and YOLO is reported as a negative spike result (D-187). Fine-tuning on simulation
images (the oracle knows where every object is, so labelled frames could be generated from the
debug JPEGs and the objects file) is possible future work and out of scope for the deadline;
whether it would close the gap is untested.

**Which detector runs.** The detector is a flag, **oracle by default, yolo optional**: it is
chosen by which node is launched (`oracle_detector.launch.py` or `yolo_detector.launch.py`), and
every trial record carries the source of the qualifying detection (`detection.source`:
`oracle` or `yolo`). Run one detector node at a time for a trial; both together are only for the
spike evaluator. The E2/E3 trial runner takes a `detector` setting (default `oracle`), starts
only that node, and writes it into its run metadata (D-187).

## 1. Export the model once (outside ROS, in the repository `.venv`)

Torch and ultralytics are used only for this step and are never installed in the ROS
environment.

```
cd <repo>
source .venv/bin/activate
pip install -e ".[dev]"            # numpy, for the tests
pip install ultralytics            # large: it brings torch; only needed for the export
mkdir -p models
cd models
yolo export model=yolov8n.pt format=onnx imgsz=640 opset=12
cd ..
ls -l models/yolov8n.onnx
```

`yolo export` downloads `yolov8n.pt` (from GitHub) next to the exported file and may install
`onnx` by itself. The weights stay out of git (`/models/`, `*.pt`, `*.onnx` are in `.gitignore`).
Optional check of the exported file (needs `pip install onnxruntime` in the `.venv`; the expected
output is `[1, 3, 640, 640] (1, 84, 8400)`):

```
python - <<'EOF'
import numpy as np, onnxruntime as ort
s = ort.InferenceSession("models/yolov8n.onnx")
name = s.get_inputs()[0].name
print(s.get_inputs()[0].shape, s.run(None, {name: np.zeros((1, 3, 640, 640), np.float32)})[0].shape)
EOF
```

If the model is somewhere else, pass `model_path:=/absolute/path.onnx` to the launch file.

## 2. Run (Ansh's Mac, pixi)

The node uses numpy, OpenCV (`cv2`) and `cv_bridge`, which are in the pixi environment, and
onnxruntime if it can be imported; otherwise it falls back to `cv2.dnn.readNetFromONNX` (no
extra install). Rebuild once, because the package has new nodes and launch files:

```
cd ~/Desktop/sem3/Robotics/ros_sim
pixi run bash -c "colcon build --symlink-install --packages-select lang_grounding_ros"
export SEMANTIC_ROOM_SEARCH_ROOT=<repo>
```

Every command below is wrapped as in [ROS.md](ROS.md): `pixi run bash -c "source
install/setup.bash && <command>"`, from `ros_sim`.

```
ros2 launch house_sim trial.launch.py                              # world, Nav2, objects
ros2 launch lang_grounding_ros yolo_detector.launch.py             # the detector
ros2 launch lang_grounding_ros yolo_detector.launch.py publish_debug:=true   # + /semantic/yolo_debug
```

On Kristika's machine run the same commands after `source install/setup.bash`.

| Parameter | Launch default | Meaning |
|---|---|---|
| `model_path` | empty: `<repo>/models/yolov8n.onnx` | the ONNX file |
| `backend` | `auto` | `auto` (onnxruntime if importable, else OpenCV dnn), `onnxruntime`, `opencv` |
| `score_threshold`, `nms_threshold` | 0.25, 0.45 | minimum class score for a box to count (launch argument `score_threshold:=0.1` lowers it); NMS IoU per class |
| `debug_dir` | empty (off) | if set, every 5 s of simulated time one JPEG (960 px wide) with all boxes scoring at least 0.05, named `yolo_<sim time>.jpg`, at most 60 files (section 2c) |
| `infer_hz` | 3.0 | inferences per second; frames that arrive in between are dropped |
| `max_range` | 3.0 | m, z-depth; the agreed E2/E3 range (D-155) |
| `match_distance` | 0.5 | m, tracker association |
| `confirm_frames`, `republish_hz` | 3, 2.0 | consecutive inferences before publishing; at most this often per object |
| `image_qos_reliability` | `reliable` | QoS of the RGB and depth subscriptions: `reliable` (volatile, keep last 10) or `best_effort`; camera_info always uses sensor-data QoS (D-184) |
| `publish_debug` | false | annotated image (half size) on `/semantic/yolo_debug` |
| `use_sim_time` | true | simulated time |

Extras with defaults in the node: `scene_graph_file`, `vocabulary_file`, `camera_frame`
(`camera_rgb_frame`), `hfov` (only if no camera_info arrives), `max_pair_dt_s` (0.2),
`stats_period_s` (10).

Inputs: `/camera/image_raw` (RGB, 1920x1080), `/camera/depth/image_raw` (`32FC1`, metres,
640x360) and `/camera/depth/camera_info` (D-097), and TF `map` to `camera_rgb_frame` at the image
time (AMCL running).

What the log shows (D-184):

- At start: the model summary and one line naming the three topics.
- The first time each topic delivers a message, one INFO line with its size, encoding and frame
  (`first RGB image on /camera/image_raw: 1920x1080, encoding rgb8, ...`, likewise depth and
  camera info).
- If no RGB frame has arrived 5 s after start: `waiting for images: ...`, repeated every 5 s,
  with the messages received so far and, for the RGB and depth topics, the publishers the node
  sees and their reliability.
- The first confirmation of each object (`first confirmed: ...`).
- Every 10 s, **always, zeros included**, one line:
  `yolo: N frames, X ms each | received (period/total) rgb a/b, depth c/d, info e/f | timer
  ticks T, without RGB W | skipped frames {...} | rejected boxes {...} | callback errors {...} |
  per label: boxes, located, published`. `frames` counts finished inferences; `rejected` reasons
  are `no_depth`, `beyond_range`, `z_range`, `outside_rooms`; `skipped frames` reasons are
  `no_tf` and `no_depth_frame`.
- An exception in any callback is logged once per distinct error with its text and traceback,
  and counted under `callback errors`.

## 2b. Nothing is processed: the 2026-11-30 case

**Resolved (spike run, 2026-11-30): the QoS hypothesis was right.** With RELIABLE image
subscriptions frames flow (RGB and depth arrive, 40 to 70 ms per inference). The best-effort
(sensor-data) QoS had been losing the large messages on macOS. The text below is the history of
how it was narrowed down.

**Update, after the second run (new evidence).** With the instrumented node: camera_info (small)
arrived about 150 times per 10 s, depth (0.9 MB) arrived once in 100+ s and RGB (6 MB) never.
The timer ticked on schedule and there were no callback errors, so the executor, the callbacks
and the timer are healthy: **candidate 1 below is refuted.** The publishers are RELIABLE; the
node subscribed with `qos_profile_sensor_data` (best-effort, depth 5); `touch_target.py`, which
gets depth correctly, uses the default profile (reliable, volatile, keep last 1). The
**hypothesis, not yet confirmed**, is candidate 2: on macOS the large messages are lost under
best-effort QoS (a best-effort reader drops a whole sample when one UDP fragment is lost, and
nothing repairs it; a reliable reader gets the fragments retransmitted). The earlier test that
received the topic at full rate with best-effort used `ros2 topic`, a different process, and is
not evidence for this one. Change made: the RGB and depth subscriptions now use RELIABLE,
VOLATILE, KEEP_LAST 10, selectable with the parameter `image_qos_reliability` (`reliable`, the
default, or `best_effort`; launch argument of the same name), so the two can be compared without
a code edit. camera_info keeps the sensor-data QoS. What the first log lines should show is at
the end of this section.

Original symptom (Mac, pixi): `yolo: 0 frames, 0 ms each | no boxes` every 10 s, no warning, no error,
`/semantic/yolo_debug` silent. The old node returned silently whenever it held no RGB frame, and
`frames` counts only finished inferences, so the log could not say whether images ever arrived.
Reasoning from the facts (a depth, TF or model problem would each have printed a warning or an
error; only "no RGB frame held" is silent), in order of likelihood:

1. **REFUTED by the second run (fixed anyway, as a precaution).** The node was spun by two
   executors. The old node
   called `TransformListener(buffer, self, spin_thread=True)` on itself. With `spin_thread=True`
   rclpy adds the given node to a second executor in a new thread, while `rclpy.spin(node)` adds
   it to the global one; a node can belong to only one executor, so the two take it from each
   other and the node's subscriptions and timers are served by whichever won, with stale wait
   sets in the other. That is unsupported and can silently starve individual entities (here
   probably the big 6 MB RGB subscription). It is also the one structural difference from the
   code that works: `touch_target.py` puts TF on its **own** node and thread (its comment says TF
   on the working node goes stale behind the image callbacks), and the oracle uses a plain
   listener with no thread. Why the statistics timer kept firing while a subscription did not is
   not explained by this; that is why it is ranked as a likely cause and not a certain one.
   Fix: the listener now lives on a second node `yolo_detector_tf` with its own thread (as in
   `touch_target.py`), and the lookups are non-blocking (below). Evidence: after the change,
   `received ... rgb` is above 0 in the next statistics line.
2. **HYPOTHESIS NOW (not confirmed): large messages are lost under best-effort QoS.** A 6 MB
   image at 30 Hz
   through DDS on macOS is heavy, and a best-effort reader drops a whole sample if one fragment
   is lost. Against it: another process receives the topic at full rate with both reliabilities.
   Evidence: with the new log, `received depth` and `info` above 0 but `rgb` 0 points here (the
   small topics arrive, the large one does not), and the `waiting for images` line shows the
   publisher the node sees and its reliability. Also `ros2 topic info -v /camera/image_raw`
   must list `yolo_detector` as a subscription with best-effort reliability.
3. **The inference timer does not tick (clock).** Both timers use simulated time; if `/clock`
   stalled, the statistics timer would stop too, which it did not, so this is unlikely.
   Evidence: `timer ticks` in the statistics line (about 30 per 10 s at 3 Hz when the simulation
   runs in real time; fewer if the real-time factor is below 1).
4. **cv_bridge, OpenCV dnn or the ONNX model.** Cannot explain zero frames: none of them runs
   before an RGB frame is held, and an exception would have been logged. They are the next
   suspects once frames flow (slow `cv2.dnn` on the CPU, an unsupported layer): the `ms each`
   figure and `callback errors` show it.

Other changes made with it: the timer no longer waits for TF (a blocking `lookup_transform` in a
timer callback blocks the node's executor); it keeps the last 6 RGB frames (about 0.2 s) and
processes the newest one that TF already covers (`frames skipped no_tf` and a warning if none).
`tf_timeout_s` is gone.

**What to look for on the next run** (in this order):

1. After start: `first RGB image on /camera/image_raw: 1920x1080, encoding rgb8` (then depth and
   camera info). If the RGB line appears, rank 1 was the cause; go on to `frames` and `ms each`.
   Not within 5 s: `waiting for images: ... (messages received so far: rgb 0, depth N, info M)`
   with the publishers: depth and info above 0 means rank 2 (large-message transport or QoS on
   the RGB topic); all three 0 means the node's subscriptions get nothing (check
   `ros2 topic info -v`, the DDS setup, `ROS_DOMAIN_ID`).
2. In the 10 s line: `timer ticks` 0 means rank 3; ticks above 0 and `without RGB` equal to
   them means the subscription callback is not delivering (rank 1 or 2).
3. `callback errors` and any `callback failed` block: the exception text and traceback.
4. With `rgb` above 0: `frames` above 0 and `ms each`. `skipped frames {'no_tf': ...}` means TF
   at the image time (see section 4); `{'no_depth_frame': ...}` means depth and RGB are more
   than 0.2 s apart. Then `rejected boxes` and `first confirmed`.

**If reliable QoS was the cause, the first log lines should show:**

- the start-up line: `subscribed to /camera/image_raw and /camera/depth/image_raw
  (image_qos_reliability=reliable, volatile, keep last 10) and /camera/depth/camera_info
  (sensor-data QoS); ...`
- within a few seconds `first RGB image on /camera/image_raw: 1920x1080, encoding rgb8` and the
  depth line, and no `waiting for images`;
- in the first 10 s line, `received (period/total)` with `rgb` and `depth` well above 0 (the
  topics run at about 30 and 15 Hz, so up to a few hundred and about 150 per 10 s of simulated
  time; the Mac may deliver fewer if the real-time factor is low), `info` about 150, then
  `frames` above 0 and a `ms each` figure.

If rgb and depth are still near 0 with `reliable`, the hypothesis is wrong (or only part of
it): try `image_qos_reliability:=best_effort` for comparison, check
`ros2 topic info -v /camera/image_raw` for the subscription's QoS and compatibility, and look at
the DDS setup (rmw, UDP buffer and datagram limits on macOS, `ROS_LOCALHOST_ONLY`).
Reliable delivery of 6 MB at 30 Hz may itself back-pressure the bridge's publisher; if the
simulation slows down, lower the camera rate or use `best_effort` with a smaller depth.

If the RGB frames still never arrive, a quick experiment is to run the node with
`ros2 run lang_grounding_ros yolo_detector_node --ros-args -p use_sim_time:=true` (no launch
file; export `PYTHONPATH=<repo>/src:$PYTHONPATH` first, as in ROS.md) and, in another terminal, `ros2 topic hz /camera/image_raw`.

## 2c. Why does YOLO miss objects? (diagnostics, D-186)

Observed on a K/LR/D tour: the oracle confirmed orange, apple, bowl, laptop and cup; YOLO made
boxes only for the laptop and confirmed nothing. Frames flow, 40 to 70 ms each. Two different
things could be wrong: the objects are **too small** in the 640x640 model input, or the model
**scores them low** on Gazebo renders (a domain gap). The node now shows which.

Run, with the JPEGs on and a lower threshold to see weak boxes in the log (use a directory that
exists or can be created; an absolute path is safest):

```
ros2 launch lang_grounding_ros yolo_detector.launch.py \
    debug_dir:=/tmp/yolo_debug score_threshold:=0.1 publish_debug:=true
```

What you get:

- **One `scale:` line**, once camera_info and the first RGB image are known: how many pixels
  tall a 5 cm object is at 1 m and at 2 m in the 640 letterbox, computed from the camera_info
  focal length, the image heights and the letterbox scale. With the simulated camera (hfov
  1.02974 rad, fy about 566 px at 360 rows, RGB 1920x1080) that is about 28 px at 1 m and 14 px
  at 2 m; the line also quotes a rough rule of thumb (YOLOv8 rarely finds objects below about
  10 to 15 px). The rule of thumb is not measured here.
- **`raw top scores: ...` in every 10 s statistics line:** for each of the 12 classes the highest
  score the model gave it on any anchor in that window, before any threshold, listing only
  classes above 0.05 (for example `laptop 0.61, cup 0.12`), or `none`. It is computed over all
  anchors, not only the best class per anchor.
- **JPEGs in `debug_dir`:** the RGB frame with every box scoring at least 0.05, labelled with
  class and score; green means above `score_threshold`, orange below it. The decoder only
  keeps the 12 vocabulary classes, so a wrong label on an object shows up as a box with another
  vocabulary label and its score.

How to read it, per object that the oracle confirmed (or that you can see in the camera image):

| Observation | Meaning | What to do |
|---|---|---|
| Raw top score low (about 0.05 to 0.25) for the class, and the JPEG has an orange box on the object | **Domain gap:** the model sees the object but scores Gazebo renders low | Lower `score_threshold` (try 0.1) and let the spike (section 3) measure the false positives; if that does not work, another or fine-tuned model |
| Raw top score low everywhere, for every class and every distance | Domain gap again (nothing looks like COCO to the model) | Check the debug image for what the model sees; consider a larger model (yolov8s) |
| The class is missing from `raw top scores` (or `none`) although the object is in view | **Scale problem or no recognition at all** | Compare with the `scale:` line: if the object is under about 15 px at that distance it is too small; drive closer (1 m) and see whether the score appears. If the score appears only when close, it is scale; if it stays missing at 1 m with the object well over 30 px, it is a domain gap |
| Scores of 0.25 or more, a green box, but nothing confirmed | Not the model: look at `rejected boxes` (`no_depth`, `beyond_range`, `z_range`, `outside_rooms`) and at flicker (a miss resets the 3-frame count, D-183) | Try `confirm_frames:=2` for the test; check the depth under the box |
| A box on the object but with another class | Class confusion (for example apple versus orange, bowl versus cup) | Report it; it counts as a miss and a false positive in the spike |

The cleanest test of scale against domain gap is distance: put the robot 0.5 to 1 m from one
object and read `raw top scores` for it. High there and low at 2 to 3 m is scale; low at both is
a domain gap. Nothing in this has been run yet.

## 3. The spike: YOLO against the oracle

Run the oracle and YOLO detectors together (both publish on `/semantic/detections`, the
evaluator tells them apart by `source`), start the evaluator, drive the robot through the
house, and stop the evaluator with Ctrl-C. Do not start the task manager meanwhile: it would
react to both detectors.

```
ros2 launch house_sim trial.launch.py                              # terminal 1
ros2 launch lang_grounding_ros oracle_detector.launch.py           # terminal 2 (max_range 3.0)
ros2 launch lang_grounding_ros yolo_detector.launch.py publish_debug:=true   # terminal 3
ros2 launch lang_grounding_ros yolo_vs_oracle.launch.py output_file:=/tmp/yolo_spike.json   # 4
ros2 run house_sim room_tour.py                                    # terminal 5: K, LR, D, B2, B1, E
```

The tour visits every room but does not turn at the viewpoints, so it sees only what is ahead of
the robot; to see more of each room, drive by hand with teleop (turning in place in each room).
The oracle's objects are the reference: a run that never sees the bedrooms simply has no oracle
objects there, so it says nothing about them. Ctrl-C on the evaluator prints:

```
label        oracle matched  recall  yolo false_pos  err_m
banana ... (one line per class), ALL, COVERED
GO or NO-GO: covered-class recall ... (need 0.80), precision ... (need 0.80)
```

- **oracle**: objects the oracle confirmed. **matched**: of those, objects YOLO also confirmed
  with the same label within 0.5 m (horizontal). **recall** = matched / oracle. **yolo**: objects
  YOLO confirmed. **false_pos**: YOLO objects with no oracle object of that label within 0.5 m.
  **err_m**: mean horizontal distance of the matches.
- COVERED leaves out apple and remote, which are still plain shapes (D-167); they stay in the
  table. The verdict is advice, not a gate: read the table, look at `/semantic/yolo_debug`, and
  decide which classes E2/E3 with YOLO may name. Report the table in the final report either way.
- `err_m` includes a systematic part: YOLO's point is on the object's front surface, the
  oracle's is its centre (D-182).

## 4. What is not verified (needs a run)

After the spike run (2026-11-30), items 4, 5 and 6 and the decoding part of item 1 were
exercised and worked (boxes with sensible scores, TF at the image time, 40 to 70 ms per frame,
reliable QoS). Item 7 was answered: off-the-shelf weights do not find these objects (section
"Result of the spike"). Items 2, 3, 8 and 9 stay open because no YOLO detection was ever
confirmed. The list is kept as written for whoever picks up the fine-tuning.

1. **ONNX decoding on the real model.** The decoder is tested on synthetic tensors with the
   layout [1, 84, 8400] (and the transposed one). That the exported YOLOv8n really has that
   layout and class order, and that letterbox plus decoding gives correct boxes on a camera
   image, is unchecked. Look at `/semantic/yolo_debug` first.
2. **z-depth assumption.** The projection assumes the Gazebo depth image holds the distance along
   the optical axis, not the ray length (D-182). Check on a wall.
3. **Camera intrinsics.** fx, fy, cx and cy are read from `/camera/depth/camera_info`; not
   checked that the camera_info of the bridge is correct (the fallback is the 1.02974 rad field
   of view with the principal point at the centre).
4. **TF at the image stamp.** The non-blocking lookup at the RGB image time, with the TF
   listener on its own node and thread (D-184), under `use_sim_time`: not run. If many frames
   are skipped as `no_tf`, the transform for the image time is not in the buffer yet; looking up
   the latest transform (as the oracle does) is the fallback.
5. **Frame rate on the Mac.** Inference time per frame (shown in the log) and whether 3 Hz is
   reachable, and with onnxruntime or only OpenCV dnn, is unknown. OpenCV dnn with this ONNX file
   (opset 12) is the fallback path and may differ from onnxruntime.
6. **Message and image QoS.** The RGB and depth subscriptions are reliable by default after the
   second run (section 2b); that this fixes the missing images is a hypothesis until a run
   confirms it, and whether reliable delivery of 6 MB at 30 Hz slows the simulation is unknown.
7. **Classes.** How well YOLOv8n recognizes the Fuel models (banana and sandwich are weak
   matches, the teddy bear lies on its back, D-170, D-173) and the two plain shapes: this is
   what the spike measures.
8. **Confirmation with flicker.** A missed inference resets an object's count (D-183), so
   at 3 Hz an object that flickers may never be confirmed; the spike shows it as missing recall.
9. **Touch step with YOLO.** The task manager still names the touched model from the objects
   file (D-164) and its confidence threshold is 0.5 (D-162); neither was changed or tested with
   YOLO.

## 5. Suggested wording for the report

For the final report (paste and adapt; the numbers are from the 2026-11-30 spike):

> We also evaluated an off-the-shelf YOLOv8n detector (COCO weights exported to ONNX, run on the
> CPU with OpenCV at 40 to 70 ms per frame) as a replacement for the oracle detector, using the
> same topic, message and three-frame confirmation. On a tour of the kitchen, living room and
> dining area the oracle confirmed five target objects and YOLO confirmed none (recall 0 of 4 on
> the classes with realistic models); its best scores were 0.50 for the laptop and 0.16 or lower
> for the cup, orange and bowl, even with the threshold lowered to 0.1. The saved frames point to
> two causes: a domain gap between Gazebo renders and the COCO photographs the model was trained
> on (a cup about 70 pixels tall in the model input received no box above 0.05), and small size
> (apple and orange were only 10 to 15 pixels tall at range). We therefore ran E2 and E3 with the
> oracle detector and report the YOLO result as a negative spike result; the detector node and the
> evaluator that scores it against the oracle are in the repository, and fine-tuning on simulation
> images is left as future work.
