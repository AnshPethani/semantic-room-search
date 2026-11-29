"""Tests for model_sizes.py (D-172) on small hand-made meshes in a temporary folder."""
import importlib.util
import json
import struct
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "ros" / "house_sim" / "scripts"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ms = _load("model_sizes")

OBJ = "# cube\nv 0 0 0\nv 0.2 0.1 0.05\nv 0.1 -0.1 0.0\nvn 0 0 1\nvt 0.5 0.5\n"

DAE = """<?xml version="1.0"?>
<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">
  <asset><unit name="centimeter" meter="0.01"/></asset>
  <library_geometries><geometry id="g"><mesh>
    <source id="pos"><float_array id="pos-array" count="6">-5 0 0 5 8 2</float_array></source>
    <vertices id="v"><input semantic="POSITION" source="#pos"/></vertices>
  </mesh></geometry></library_geometries>
  <library_visual_scenes><visual_scene id="s"><node>
    <matrix>1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1</matrix>
  </node></visual_scene></library_visual_scenes>
</COLLADA>
"""


def _glb(path, gltf):
    js = json.dumps(gltf).encode()
    js += b" " * (-len(js) % 4)
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 20 + len(js))
                     + struct.pack("<I4s", len(js), b"JSON") + js)


def _model(root, owner, name, mesh_file, mesh_text_or_none, sdf_mesh_uri, scale=None,
           pose=None, version="3"):
    d = root / "fuel.gazebosim.org" / owner / "models" / name / version
    (d / "meshes").mkdir(parents=True)
    if mesh_text_or_none is not None:
        (d / "meshes" / mesh_file).write_text(mesh_text_or_none, encoding="utf-8")
    scale_xml = f"<scale>{scale}</scale>" if scale else ""
    pose_xml = f"<pose>{pose}</pose>" if pose else ""
    (d / "model.sdf").write_text(
        f"<sdf><model name='m'><link name='l'><visual name='v'>{pose_xml}<geometry><mesh>"
        f"<uri>{sdf_mesh_uri}</uri>{scale_xml}</mesh></geometry></visual></link></model></sdf>",
        encoding="utf-8")
    return d


def test_obj_box(tmp_path):
    p = tmp_path / "m.obj"
    p.write_text(OBJ, encoding="utf-8")
    (lo, hi), warnings = ms.obj_box(p)
    assert lo == [0.0, -0.1, 0.0] and hi == [0.2, 0.1, 0.05] and warnings == []


def test_dae_box_applies_unit(tmp_path):
    p = tmp_path / "m.dae"
    p.write_text(DAE, encoding="utf-8")
    (lo, hi), warnings = ms.dae_box(p)
    assert lo == pytest.approx([-0.05, 0.0, 0.0]) and hi == pytest.approx([0.05, 0.08, 0.02])
    assert warnings == []  # identity matrix


def test_dae_box_warns_about_node_rotation(tmp_path):
    p = tmp_path / "m.dae"
    p.write_text(DAE.replace("<matrix>1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1</matrix>",
                             "<rotate>1 0 0 90</rotate>"), encoding="utf-8")
    assert ms.dae_box(p)[1]


def test_glb_box_reads_accessor_bounds(tmp_path):
    p = tmp_path / "m.glb"
    _glb(p, {"meshes": [{"primitives": [{"attributes": {"POSITION": 0}},
                                         {"attributes": {"POSITION": 1}}]}],
             "accessors": [{"min": [-0.03, 0, -0.03], "max": [0.03, 0.24, 0.03]},
                           {"min": [-0.04, 0.1, 0], "max": [0, 0.25, 0.01]}],
             "nodes": [{"mesh": 0, "rotation": [0, 0, 0, 1]}]})
    (lo, hi), warnings = ms.glb_box(p)
    assert lo == [-0.04, 0, -0.03] and hi == [0.03, 0.25, 0.03]
    assert warnings  # node transform reported


def test_glb_rejects_other_files(tmp_path):
    p = tmp_path / "m.glb"
    p.write_bytes(b"NOPE" + bytes(16))
    with pytest.raises(ms.MeshError):
        ms.glb_box(p)


def test_model_box_applies_scale_and_pose(tmp_path):
    d = _model(tmp_path, "o", "m", "model.obj", OBJ, "model://m/meshes/model.obj",
               scale="2 2 2", pose="1 0 0.5 0 0 0")
    (lo, hi), warnings = ms.model_box(d)
    assert lo == pytest.approx([1.0, -0.2, 0.5]) and hi == pytest.approx([1.4, 0.2, 0.6])
    assert warnings == []


def test_model_box_warns_about_rotated_visual(tmp_path):
    d = _model(tmp_path, "o", "m", "model.obj", OBJ, "meshes/model.obj",
               pose="0 0 0 1.5708 0 0")
    assert ms.model_box(d)[1]


def test_resolve_mesh_handles_fuel_urls(tmp_path):
    d = _model(tmp_path, "o", "m", "phone.dae", DAE,
               "https://fuel.gazebosim.org/1.0/o/models/m/tip/files/meshes/phone.dae")
    assert ms.resolve_mesh(d, "https://fuel.gazebosim.org/1.0/o/models/m/tip/files/meshes/"
                              "phone.dae") == d / "meshes" / "phone.dae"
    with pytest.raises(ms.MeshError):
        ms.resolve_mesh(d, "meshes/missing.obj")


def test_latest_version(tmp_path):
    for v in ("2", "10", "9"):
        (tmp_path / v).mkdir()
    assert ms.latest_version(tmp_path).name == "10"


def test_chosen_models_cover_the_vocabulary_except_apple_and_remote():
    vocab = json.loads((REPO / "configs" / "vocabulary.json").read_text(encoding="utf-8"))
    assert set(ms.CHOSEN) == set(vocab["vocabulary"]) - {"apple", "remote"}


def test_main_reports_missing_models(tmp_path, capsys):
    assert ms.main(["--root", str(tmp_path)]) == 1
    assert "banana: ERROR" in capsys.readouterr().out
