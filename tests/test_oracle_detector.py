"""Tests of the oracle detector (D-150 to D-154). No ROS needed.

The ROS package lives outside src/, so its plain-Python glue module is loaded by path, as in
tests/test_ros_node.py.
"""

import importlib
import importlib.util
import json
import logging
import math
import sys
from pathlib import Path

import pytest

from lang_grounding.grounding_output import load_vocabulary
from lang_grounding.oracle_detector import (
    DEFAULT_HFOV,
    DEFAULT_MAX_RANGE,
    CameraPose,
    ObjectsFileError,
    OccupancyGrid,
    OracleDetector,
    OracleObject,
    VisibilityChecker,
    in_view,
    load_objects,
    load_occupancy,
    load_visibility,
    vertical_fov,
    view_angles,
)
from lang_grounding.scene_graph import load_scene_graph

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
PKG = ROOT / "ros" / "lang_grounding_ros"
MAP_YAML = ROOT / "ros" / "house_sim" / "maps" / "house_map.yaml"


def _load_ros_package():
    pkg_dir = PKG / "lang_grounding_ros"
    spec = importlib.util.spec_from_file_location(
        "lang_grounding_ros", pkg_dir / "__init__.py", submodule_search_locations=[str(pkg_dir)])
    module = importlib.util.module_from_spec(spec)
    sys.modules["lang_grounding_ros"] = module
    spec.loader.exec_module(module)


_load_ros_package()
oracle = importlib.import_module("lang_grounding_ros.oracle")

GRAPH = load_scene_graph(DATA / "scene_graph.json")
VOCAB = load_vocabulary()
OPEN_GRID = OccupancyGrid.from_rows(["." * 30] * 30, 1.0, (-10.0, -10.0))  # no walls at all
BANANA = OracleObject("obj_banana_0", "banana", "K", (0.6, 0.6, 0.02), 0.0, 0.04, 0.09)
FACING = CameraPose.planar(1.6, 0.6, 0.117, math.pi)  # 1 m from the banana, looking at it
AWAY = CameraPose.planar(1.6, 0.6, 0.117, 0.0)  # same place, looking the other way


def detector(objects, **kwargs):
    return OracleDetector(objects, GRAPH, VisibilityChecker(OPEN_GRID, GRAPH), **kwargs)


# ----------------------------------------------------------------- field of view and axes

def test_in_view_front_behind_fov_and_range():
    cam = CameraPose.planar(0.0, 0.0, 0.1, 0.0)  # facing +x
    assert in_view(cam, (2, 0, 0.1))
    assert not in_view(cam, (-2, 0, 0.1))  # behind
    assert not in_view(cam, (2, 2, 0.1))  # 45 degrees to the side; half the hfov is 29.5
    assert not in_view(cam, (2, 0, 1.5))  # 35 degrees up; half the vfov is about 17.6
    assert DEFAULT_MAX_RANGE == 3.0  # agreed for E2/E3 (D-155)
    assert not in_view(cam, (3.1, 0, 0.1))  # beyond the default max_range 3
    assert not in_view(cam, (0.2, 0, 0.1))  # closer than min_range 0.3
    assert in_view(cam, (2.9, 0, 0.1)) and in_view(cam, (0.35, 0, 0.1))
    assert in_view(cam, (4.9, 0, 0.1), max_range=5.0)  # still a parameter
    assert vertical_fov() == pytest.approx(2 * math.atan(math.tan(DEFAULT_HFOV / 2) * 9 / 16))


def test_body_style_camera_axes():
    # Facing +y, the robot's left is -x. Body style: x forward, y left, z up, so an object on
    # the left has a positive azimuth (left of the image centre), one above a positive elevation.
    cam = CameraPose.planar(0.0, 0.0, 0.1, math.pi / 2)
    left, right = view_angles(cam, (-1, 2, 0.1)), view_angles(cam, (1, 2, 0.1))
    assert left[0] > 0 > right[0] and left[0] == pytest.approx(-right[0])
    assert view_angles(cam, (0, 2, 0.5))[1] > 0
    assert view_angles(cam, (0, -2, 0.1)) is None  # behind the camera
    assert in_view(cam, (-1, 2, 0.1)) and in_view(cam, (1, 2, 0.1))
    # a general rotation: rolled by 90 degrees about x, the camera's left points up
    rolled = CameraPose(0, 0, 0, qx=math.sin(math.pi / 4), qw=math.cos(math.pi / 4))
    azimuth, elevation, _ = view_angles(rolled, (2, 0, 1))
    assert azimuth > 0 and elevation == pytest.approx(0, abs=1e-9)


# ----------------------------------------------------------------- confirmation and publishing

def test_confirmation_needs_three_ticks_resets_and_survives_lost_tf():
    det = detector([BANANA])
    first = [det.tick(FACING, i * 0.2) for i in range(3)]
    assert [len(r.detections) for r in first] == [0, 0, 1]
    assert first[2].first_confirmed == ["obj_banana_0"]
    assert det.tick(AWAY, 0.6).detections == []  # left the view: the counter resets
    assert det.tick(FACING, 0.8).detections == [] and det.tick(FACING, 1.0).detections == []
    again = det.tick(FACING, 1.2)
    assert len(again.detections) == 1  # three ticks again
    assert again.first_confirmed == []  # only the very first confirmation is "first"
    det.tick(None, 1.4)  # TF lost: nothing is in view, everything resets
    assert det.tick(FACING, 1.6).detections == [] and det.tick(FACING, 1.8).detections == []
    assert len(det.tick(FACING, 2.0).detections) == 1


def test_a_confirmed_object_is_republished_at_most_twice_a_second():
    det = detector([BANANA])
    times = [i * 0.2 for i in range(15)]  # 5 Hz for 2.8 s, always in view
    published = [t for t in times if det.tick(FACING, t).detections]
    assert published == pytest.approx([0.4, 1.0, 1.6, 2.2, 2.8])
    assert all(b - a >= 0.5 for a, b in zip(published, published[1:], strict=False))


def test_noise_is_seeded_and_off_by_default():
    def positions(seed, std):
        det = detector([BANANA], noise_std=std, seed=seed)
        return [d.position for i in range(20) for d in det.tick(FACING, i * 0.6).detections]

    assert set(positions(1, 0.0)) == {(0.6, 0.6, 0.02)}  # no noise: the exact map position
    noisy = positions(1, 0.05)
    assert noisy == positions(1, 0.05) and noisy != positions(2, 0.05)
    assert any(p != (0.6, 0.6, 0.02) for p in noisy)


# ----------------------------------------------------------------- objects file, vocabulary, rooms

def test_objects_file_vocabulary_filter_decor_and_errors(tmp_path):
    demo = DATA / "objects_demo.json"
    few = load_objects(demo, ["banana", "cup"])
    assert [o.name for o in few.objects] == ["obj_banana_0", "obj_cup_0"]
    assert few.scenario == "demo" and "apple" in few.ignored and "banana" not in few.ignored
    full = load_objects(demo, VOCAB)
    assert len(full.objects) == 12 and full.ignored == ()
    assert (full.objects[0].label, full.objects[0].room) == ("banana", "K")
    assert full.objects[0].position == (0.6, 0.6, 0.02)  # z is the object's centre

    path = tmp_path / "objects_x.json"
    path.write_text(json.dumps({"scenario": "x", "frame": "map", "units": "m", "objects": [
        {"name": "decor_sofa_0", "label": "sofa", "room": "E"},  # decor: only name and label needed
        {"name": "obj_cup_0", "label": "cup", "room": "D", "position": [8.2, 0.75],
         "height": 0.1}]}))
    got = load_objects(path, VOCAB)
    assert [o.name for o in got.objects] == ["obj_cup_0"] and got.ignored == ("sofa",)
    assert got.objects[0].position == (8.2, 0.75, 0.05)  # [x, y] only: z = height / 2

    cup = {"name": "a", "label": "cup", "position": [1, 2]}
    for bad, match in [({"frame": "odom", "objects": []}, "frame"),
                       ({"objects": [{**cup, "position": [1]}]}, "position"),
                       ({"objects": [cup, cup]}, "duplicate")]:
        path.write_text(json.dumps(bad))
        with pytest.raises(ObjectsFileError, match=match):
            load_objects(path, VOCAB)


def test_room_id_comes_from_the_scene_graph():
    assert GRAPH.room_at(0.6, 0.6) == "K" and GRAPH.room_at(8.2, 5.5) == "LR"
    assert GRAPH.room_at(4.0, 2.0) == "K"  # the notch of the L-shaped LR belongs to K
    assert GRAPH.room_at(-3.0, -3.0) == ""  # outside all rooms
    assert {"K", "LR"} <= set(GRAPH.rooms_at(5.1, 2.8, tol=0.05))  # in the doorway
    det = detector([BANANA])
    result = [det.tick(FACING, i * 0.2) for i in range(3)][2]
    assert result.detections[0].room_id == "K"
    outside = OracleObject("obj_cup_9", "cup", "", (-2.0, 2.0, 0.05))
    det = detector([outside])
    cam = CameraPose.planar(-0.5, 2.0, 0.117, math.pi)
    assert [det.tick(cam, i * 0.2) for i in range(3)][2].detections[0].room_id == ""


# ----------------------------------------------------------------- visibility

def test_without_a_map_visibility_falls_back_to_the_same_room(caplog, tmp_path):
    with caplog.at_level(logging.WARNING, logger="lang_grounding.oracle_detector"):
        vis = VisibilityChecker(None, GRAPH, "no map in this test")
    assert len(caplog.records) == 1 and "same room only" in caplog.records[0].getMessage()
    assert vis.warning and not vis.uses_map
    caplog.clear()
    assert vis.visible((3.0, 2.0), (4.5, 0.6))  # both in K
    assert not vis.visible((3.0, 0.75), (5.7, 0.75))  # K and D share a wall but have no door
    assert vis.visible((5.1, 2.8), (6.5, 2.8)) and vis.visible((5.1, 2.8), (3.5, 2.8))  # doorway
    assert caplog.records == []  # warned once only
    missing = load_visibility(tmp_path / "none.yaml", GRAPH)
    assert not missing.uses_map and "cannot read" in missing.warning
    assert not load_visibility("", GRAPH).uses_map
    assert load_visibility(MAP_YAML, GRAPH).uses_map


def test_walls_block_the_view_on_a_small_occupancy_grid():
    grid = OccupancyGrid.from_rows(["......", "..#...", "......"], 1.0, (0.0, 0.0))
    assert not grid.line_clear((0.5, 1.5), (4.5, 1.5))  # the wall cell is in the way
    assert grid.line_clear((0.5, 0.5), (4.5, 0.5)) and grid.line_clear((0.5, 2.5), (4.5, 2.5))
    assert not grid.line_clear((0.5, 1.5), (9.0, 1.5))  # a point outside the map is never clear
    assert grid.is_occupied(2.5, 1.5) and not grid.is_occupied(2.5, 0.5)


def test_real_house_map_orientation_and_lines_of_sight():
    grid = load_occupancy(MAP_YAML)
    assert (grid.width, grid.height, grid.resolution) == (260, 200, 0.05)
    assert grid.origin == (-0.5, -0.5)
    assert grid.is_occupied(5.1, 0.75)  # the wall between K and D
    assert grid.is_occupied(1.8, 9.0)  # the closed exterior door, top of the image
    assert grid.is_occupied(2.0, 0.0)  # the south outer wall, bottom of the image
    assert not grid.is_occupied(3.0, 2.0) and not grid.is_occupied(1.65, 6.55)  # inside K and E
    vis = VisibilityChecker(grid, GRAPH)
    assert vis.visible((3.0, 2.0), (4.5, 0.6))  # K to K
    assert not vis.visible((3.0, 0.75), (5.7, 0.75))  # K to D through a wall
    assert vis.visible((3.5, 2.8), (6.5, 2.8))  # K to LR through the doorway d_K_LR
    assert not vis.visible((3.5, 3.5), (6.5, 3.5))  # the same wall, away from the doorway


# ----------------------------------------------------------------- the glue and the package

def test_build_oracle_from_the_repository_files(tmp_path):
    setup = oracle.build_oracle(objects_file=str(DATA / "objects_demo.json"))
    assert setup.warnings == () and "map ray cast" in setup.summary
    assert "range=0.3-3 m" in setup.summary  # the D-155 default
    assert len(setup.objects.objects) == 12
    ticks = [setup.detector.tick(FACING, i * 0.2) for i in range(3)]
    (det,) = ticks[2].detections  # only the banana is in front of this camera
    assert (det.label, det.room_id, det.source, det.confidence) == ("banana", "K", "oracle", 1.0)
    assert det.position == (0.6, 0.6, 0.02)

    no_map = oracle.build_oracle(
        objects_file=str(DATA / "objects_demo.json"), map_file=str(tmp_path / "none.yaml"))
    assert len(no_map.warnings) == 1 and "same room only" in no_map.summary
    with pytest.raises(ValueError, match="objects_file"):
        oracle.build_oracle(objects_file="")


def test_package_registers_the_oracle_node():
    setup_py = (PKG / "setup.py").read_text()
    assert "oracle_detector_node = lang_grounding_ros.oracle_detector_node:main" in setup_py
    assert "launch/oracle_detector.launch.py" in setup_py
    for relative in ("launch/oracle_detector.launch.py",
                     "lang_grounding_ros/oracle_detector_node.py"):
        assert (PKG / relative).is_file()
    node = (PKG / "lang_grounding_ros" / "oracle_detector_node.py").read_text()
    assert '"/semantic/detections"' in node and "camera_rgb_frame" in node
