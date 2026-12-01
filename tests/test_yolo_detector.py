"""Tests of the YOLO detector core, glue and packaging (D-180 to D-184). No ROS, no model file.

The ONNX model is replaced by a fake that returns a prepared output tensor, so these tests cover
everything around the model (preprocessing, decoding, depth, projection, tracking, rejection) but
not the model itself: decoding the real YOLOv8n output has to be checked on the Mac (docs/YOLO.md).
"""

import importlib
import importlib.util
import json
import math
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")  # a dev dependency, see pyproject.toml

from lang_grounding import yolo_detector as yd  # noqa: E402
from lang_grounding.grounding_output import load_vocabulary  # noqa: E402
from lang_grounding.oracle_detector import DEFAULT_HFOV, CameraPose  # noqa: E402
from lang_grounding.scene_graph import load_scene_graph  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "ros" / "lang_grounding_ros"
GRAPH = load_scene_graph(ROOT / "data" / "scene_graph.json")
VOCAB = load_vocabulary()
COLUMNS = yd.class_columns(VOCAB)
LB = yd.Letterbox(scale=1 / 3, left=0, top=140, width=1920, height=1080)  # a 1920x1080 image
K = yd.Intrinsics.from_hfov(640, 360)
RGB = np.zeros((1080, 1920, 3), dtype=np.uint8)


def make_output(entries, n=200):
    """A YOLOv8 output [1, 84, n]; entries are (label, score, cx, cy, w, h) in letterbox pixels."""
    out = np.zeros((1, 84, n), dtype=np.float32)
    for i, (label, score, cx, cy, w, h) in enumerate(entries):
        out[0, :4, i] = (cx, cy, w, h)
        out[0, 4 + yd.COCO_NAMES.index(label), i] = score
    return out


# a banana in the middle of the image: RGB box (860, 440)-(1060, 640)
BANANA_AHEAD = make_output([("banana", 0.9, 320, 320, 66.7, 66.7)])


class FakeModel:
    def __init__(self, output):
        self.output, self.calls = output, 0

    def run(self, tensor):
        assert tensor.shape == (1, 3, 640, 640) and tensor.dtype == np.float32
        self.calls += 1
        return self.output


def obs(label, x, y, score=0.8, z=0.1):
    return yd.Observation(label, score, (x, y, z), "K")


# ----------------------------------------------------------------- classes, letterbox, decoding

def test_vocabulary_maps_to_coco_ids_and_letterbox_fits_1920x1080():
    assert len(yd.COCO_NAMES) == 80
    assert COLUMNS == {
        "banana": 46, "apple": 47, "orange": 49, "sandwich": 48, "bottle": 39, "cup": 41,
        "bowl": 45, "book": 73, "laptop": 63, "remote": 65, "cell phone": 67, "teddy bear": 77}
    with pytest.raises(yd.YoloError, match="flux capacitor"):
        yd.class_columns(["cup", "flux capacitor"])

    image = np.zeros((1080, 1920, 3), dtype=np.uint8)
    image[..., 0] = 255  # pure red
    tensor, lb = yd.letterbox(image)
    assert tensor.shape == (1, 3, 640, 640) and tensor.dtype == np.float32
    assert (lb.left, lb.top) == (0, 140) and lb.scale == pytest.approx(1 / 3)
    assert tensor[0, 0, 0, 0] == pytest.approx(114 / 255)  # grey border above the picture
    assert tensor[0, 0, 320, 320] == pytest.approx(1.0)  # RGB order: red channel first
    assert tensor[0, 1, 320, 320] == pytest.approx(0.0)
    assert lb.to_image(320, 320) == pytest.approx((960, 540))
    with pytest.raises(yd.YoloError, match="RGB image"):
        yd.letterbox(np.zeros((10, 10), dtype=np.uint8))


def test_decode_keeps_vocabulary_classes_applies_threshold_and_nms():
    entries = [
        ("banana", 0.90, 320, 320, 66.7, 66.7),
        ("banana", 0.60, 324, 322, 66.7, 66.7),  # the same banana again: removed by NMS
        ("cup", 0.80, 320, 320, 66.7, 66.7),  # another class at the same place: kept
        ("person", 0.95, 100, 300, 50, 50),  # not in the vocabulary: ignored
        ("bowl", 0.20, 500, 320, 60, 60),  # below the 0.25 threshold
    ]
    boxes = yd.decode_output(make_output(entries), COLUMNS, LB)
    assert [(b.label, round(b.score, 2)) for b in boxes] == [("banana", 0.9), ("cup", 0.8)]
    b = boxes[0]
    assert (b.x1, b.y1, b.x2, b.y2) == pytest.approx((860, 440, 1060, 640), abs=1)
    # the diagnostic: the best raw score of every vocabulary class, below the threshold too
    top = yd.top_scores(make_output(entries), COLUMNS)
    assert set(top) == set(COLUMNS) and top["bowl"] == pytest.approx(0.2)
    assert top["banana"] == pytest.approx(0.9) and top["apple"] == 0.0
    # the [1, 8400, 84] layout gives the same boxes
    swapped = yd.decode_output(make_output(entries).transpose(0, 2, 1), COLUMNS, LB)
    assert [(x.label, x.score) for x in swapped] == [(x.label, x.score) for x in boxes]
    # an anchor that thinks "person" still reports its best vocabulary class
    mixed = make_output([("cup", 0.4, 320, 320, 60, 60)])
    mixed[0, 4, 0] = 0.9
    assert [x.label for x in yd.decode_output(mixed, COLUMNS, LB)] == ["cup"]
    with pytest.raises(yd.ModelError, match="unexpected model output"):
        yd.decode_output(np.zeros((1, 85, 10)), COLUMNS, LB)
    keep = yd.nms(np.array([[0, 0, 10, 10], [1, 1, 11, 11], [50, 50, 60, 60]], dtype=float),
                  np.array([0.5, 0.9, 0.8]), 0.45)
    assert keep == [1, 2]


# ----------------------------------------------------------------- depth and projection

def test_box_depth_is_the_median_of_the_valid_central_values():
    depth = np.full((360, 640), 3.0, dtype=np.float32)  # background
    depth[150:210, 290:350] = 2.0  # the object, under the box
    depth[170:175, 310:315] = np.nan
    depth[180, 320], depth[181, 320], depth[182, 320] = np.inf, 0.0, -1.0
    box = yd.Box("banana", 0.9, 860, 440, 1060, 640)
    assert yd.depth_pixel(box, (1920, 1080), depth.shape) == pytest.approx((320, 180))
    assert yd.box_depth(depth, box, (1920, 1080)) == pytest.approx(2.0)
    nothing = np.full((360, 640), np.nan, dtype=np.float32)
    assert yd.box_depth(nothing, box, (1920, 1080)) is None
    edge = yd.Box("cup", 0.5, 1900, 1070, 1920, 1080)  # a box in the corner still has pixels
    assert yd.box_depth(depth, edge, (1920, 1080)) == pytest.approx(3.0)


def test_projection_uses_the_body_style_camera_frame_and_tf_pose():
    assert K.fx == pytest.approx(320 / math.tan(DEFAULT_HFOV / 2)) and (K.cx, K.cy) == (320, 180)
    assert yd.pixel_to_camera(320, 180, 2.0, K) == pytest.approx((2.0, 0.0, 0.0))
    x, y, z = yd.pixel_to_camera(220, 100, 2.0, K)  # left of and above the centre
    assert x == 2.0 and y == pytest.approx(100 / K.fx * 2) and z == pytest.approx(80 / K.fy * 2)
    _, y, z = yd.pixel_to_camera(420, 260, 2.0, K)  # right of and below the centre
    assert y < 0 and z < 0
    # a 5 cm object in the 640 letterbox: 1920x1080 RGB, 640x360 depth, same field of view
    near = yd.letterbox_object_px(0.05, 1.0, K.fy, 360, 1920, 1080)
    assert near == pytest.approx(0.05 * K.fy)  # about 28 px; the letterbox scale is 1/3 too
    assert yd.letterbox_object_px(0.05, 2.0, K.fy, 360, 1920, 1080) == pytest.approx(near / 2)
    info = yd.Intrinsics.from_camera_info([500, 0, 320.5, 0, 510, 180.5, 0, 0, 1], 640, 360)
    assert (info.fx, info.fy, info.cx, info.cy) == (500, 510, 320.5, 180.5)
    with pytest.raises(yd.YoloError, match="camera matrix"):
        yd.Intrinsics.from_camera_info([0] * 9, 640, 360)

    cam = CameraPose.planar(1.0, 2.0, 0.5, math.pi / 2)  # facing +y
    assert cam.to_map((2, 0, 0)) == pytest.approx((1, 4, 0.5))  # 2 m ahead
    assert cam.to_map((0, 1, 0)) == pytest.approx((0, 2, 0.5))  # 1 m to the left is -x
    tilted = CameraPose(1, 2, 3, qx=0.3, qy=-0.2, qz=0.5, qw=0.8)  # not normalised on purpose
    p = (0.3, -1.2, 0.8)
    assert tilted.to_camera(tilted.to_map(p)) == pytest.approx(p)


# ----------------------------------------------------------------- tracker

def test_tracker_confirms_after_three_frames_republishes_at_2hz_and_resets_on_a_miss():
    t = yd.YoloTracker()
    assert t.update([obs("banana", 1.0, 1.0, 0.6)], 0.0).detections == []
    assert t.update([obs("banana", 1.1, 1.0, 0.8)], 0.33).detections == []
    result = t.update([obs("banana", 1.2, 1.0, 1.0)], 0.67)
    (det,) = result.detections
    assert (det.label, det.source, det.room_id) == ("banana", "yolo", "K")
    assert det.confidence == pytest.approx(0.8)  # the mean score
    assert det.position == pytest.approx((1.1, 1.0, 0.1))  # the mean position
    assert result.first_confirmed == [det]
    assert t.update([obs("banana", 1.1, 1.0)], 1.0).detections == []  # 0.33 s after: too soon
    assert len(t.update([obs("banana", 1.1, 1.0)], 1.33).detections) == 1
    t.update([], 1.67)  # one frame without it: the count starts again
    assert t.update([obs("banana", 1.1, 1.0)], 2.0).detections == []
    assert t.update([obs("banana", 1.1, 1.0)], 2.33).detections == []
    again = t.update([obs("banana", 1.1, 1.0)], 2.67)
    assert len(again.detections) == 1 and again.first_confirmed == []  # not "first" any more

    t = yd.YoloTracker(room_at=lambda x, y: "LR")  # the room comes from the scene graph
    for i in range(3):
        result = t.update([obs("cup", 2, 2)], i * 0.5)
    assert result.detections[0].room_id == "LR"


def test_tracker_associates_by_label_and_distance():
    t = yd.YoloTracker()
    for i in range(3):  # two cups 1 m apart and a bowl on one of them
        result = t.update([obs("cup", 2, 2), obs("bowl", 2, 2), obs("cup", 3, 2)], i * 0.5)
    assert sorted(d.label for d in result.detections) == ["bowl", "cup", "cup"]
    t = yd.YoloTracker()
    t.update([obs("cup", 1, 1)], 0.0)
    t.update([obs("cup", 1, 1)], 0.5)
    assert t.update([obs("cup", 2.5, 1)], 1.0).detections == []  # 1.5 m away: a new track
    with pytest.raises(yd.YoloError):
        yd.YoloTracker(confirm_frames=0)


# ----------------------------------------------------------------- pipeline

def run_frames(depth_value, cam, frames=3, output=BANANA_AHEAD):
    pipe = yd.YoloPipeline(FakeModel(output), GRAPH, VOCAB)
    depth = np.full((360, 640), depth_value, dtype=np.float32)
    result = None
    for i in range(frames):
        result = pipe.process(RGB, depth, K, cam, i * 0.33)
    return result


def test_pipeline_locates_a_detection_and_rejects_impossible_points():
    cam = CameraPose.planar(1.6, 1.0, 0.117, math.pi)  # in the kitchen, facing -x
    result = run_frames(1.0, cam)
    (det,) = result.detections
    assert det.label == "banana" and det.room_id == "K" and det.source == "yolo"
    assert det.position == pytest.approx((0.6, 1.0, 0.117), abs=1e-3)  # 1 m ahead of the camera
    assert det.confidence == pytest.approx(0.9) and result.located[0].rejected == ""

    def rejected(depth_value, pose):
        result = run_frames(depth_value, pose, frames=1)
        assert result.detections == []
        return result.located[0].rejected

    assert rejected(4.0, cam) == "beyond_range"  # farther than max_range 3.0 m
    assert rejected(float("nan"), cam) == "no_depth"
    assert rejected(1.0, CameraPose.planar(-5.0, 1.0, 0.117, math.pi)) == "outside_rooms"
    assert rejected(1.0, CameraPose.planar(1.6, 1.0, 5.0, math.pi)) == "z_range"  # 5 m high

    # a weak cup (0.10) is below the threshold: not located, but listed for the diagnostics
    weak = make_output([("banana", 0.9, 320, 320, 66.7, 66.7), ("cup", 0.1, 500, 320, 60, 60)])
    result = run_frames(1.0, cam, frames=1, output=weak)
    assert [item.box.label for item in result.located] == ["banana"]
    assert [b.label for b in result.candidates] == ["banana", "cup"]
    assert result.top_scores["cup"] == pytest.approx(0.1)

    model = FakeModel(BANANA_AHEAD)
    pipe = yd.YoloPipeline(model, GRAPH, VOCAB)
    missing = pipe.process(RGB, np.ones((360, 640), dtype=np.float32), K, None, 0.0)
    assert missing.no_tf and missing.located == [] and model.calls == 0  # no TF: nothing runs
    assert pipe.skip_frame(1.0).no_tf and model.calls == 0  # what the node calls without TF


# ----------------------------------------------------------------- model loading, glue, package

def test_backend_choice_and_a_missing_model(tmp_path):
    assert yd.choose_backend("auto", ["onnxruntime", "opencv"]) == "onnxruntime"
    assert yd.choose_backend("auto", ["opencv"]) == "opencv"
    assert yd.choose_backend("opencv", ["onnxruntime", "opencv"]) == "opencv"
    with pytest.raises(yd.ModelError, match="neither"):
        yd.choose_backend("auto", [])
    with pytest.raises(yd.ModelError, match="cannot be imported"):
        yd.choose_backend("onnxruntime", ["opencv"])
    with pytest.raises(yd.YoloError, match="backend must be"):
        yd.choose_backend("torch", ["opencv"])
    with pytest.raises(yd.ModelError, match="yolo export"):
        yd.load_model(tmp_path / "none.onnx")


def _load_ros_package():
    pkg_dir = PKG / "lang_grounding_ros"
    spec = importlib.util.spec_from_file_location(
        "lang_grounding_ros", pkg_dir / "__init__.py", submodule_search_locations=[str(pkg_dir)])
    module = importlib.util.module_from_spec(spec)
    sys.modules["lang_grounding_ros"] = module
    spec.loader.exec_module(module)


def test_glue_builds_the_pipeline_and_the_package_registers_the_nodes(tmp_path):
    _load_ros_package()
    glue = importlib.import_module("lang_grounding_ros.yolo")
    setup = glue.build_yolo(model=FakeModel(BANANA_AHEAD))
    assert len(setup.vocabulary) == 12 and "range<=3 m" in setup.summary
    assert (glue.DEFAULT_MODEL.parent.name, glue.DEFAULT_MODEL.name) == ("models", "yolov8n.onnx")
    with pytest.raises(ValueError, match="yolo export"):
        glue.build_yolo(model_path=str(tmp_path / "none.onnx"))
    vocab = tmp_path / "vocabulary.json"
    vocab.write_text(json.dumps({"vocabulary": ["cup", "flux capacitor"]}))
    with pytest.raises(ValueError, match="flux capacitor"):
        glue.build_yolo(model=FakeModel(BANANA_AHEAD), vocabulary_file=str(vocab))

    setup_py = (PKG / "setup.py").read_text()
    for needle in ("yolo_detector_node = lang_grounding_ros.yolo_detector_node:main",
                   "yolo_vs_oracle_node = lang_grounding_ros.yolo_vs_oracle_node:main",
                   "launch/yolo_detector.launch.py", "launch/yolo_vs_oracle.launch.py"):
        assert needle in setup_py
    for relative in ("launch/yolo_detector.launch.py", "launch/yolo_vs_oracle.launch.py",
                     "lang_grounding_ros/yolo_detector_node.py",
                     "lang_grounding_ros/yolo_vs_oracle_node.py"):
        assert (PKG / relative).is_file()
    node = (PKG / "lang_grounding_ros" / "yolo_detector_node.py").read_text()
    for needle in ('"/semantic/detections"', '"/camera/image_raw"', '"/camera/depth/image_raw"',
                   '"/camera/depth/camera_info"', '"/semantic/yolo_debug"', "camera_rgb_frame",
                   "raw top scores", '"debug_dir"', '"image_qos_reliability"'):
        assert needle in node
    # the TF listener lives on its own node: the main node must never be given to a second
    # executor (D-184, the silent "no frame processed" bug)
    assert "TransformListener(self._tf_buffer, self," not in node
    assert "self._tf_node" in node and "waiting for images" in node
