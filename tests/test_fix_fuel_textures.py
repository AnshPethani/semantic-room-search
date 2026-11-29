"""Tests for fix_fuel_textures.py (D-171) on a fake Fuel cache in a temporary folder."""
import importlib.util
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "ros" / "house_sim" / "scripts"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


fx = _load("fix_fuel_textures")

SDF = """<sdf><model><link><visual><material><pbr><metal>
<albedo_map>materials/textures/texture.png</albedo_map>
</metal></pbr></material></visual></link></model></sdf>"""
MTL = "newmtl m\nmap_Kd ../materials/textures/texture.png\n# my_texture.png stays\n"


def _model(root, owner, name, version="1"):
    d = root / "fuel.gazebosim.org" / owner / "models" / name / version
    (d / "materials" / "textures").mkdir(parents=True)
    (d / "meshes").mkdir()
    (d / "materials" / "textures" / "texture.png").write_bytes(b"\x89PNG" + name.encode())
    (d / "model.sdf").write_text(SDF, encoding="utf-8")
    (d / "meshes" / "model.mtl").write_text(MTL, encoding="utf-8")
    (d / "meshes" / "model.glb").write_bytes(b"glTF texture.png binary")
    return d


def test_prefix_is_file_name_safe(tmp_path):
    d = tmp_path / "x" / "o" / "models" / "Samsung J8 Black" / "2"
    assert fx.prefix_for(d) == "samsung_j8_black_"


def test_replace_name_only_whole_names():
    assert fx.replace_name("a/texture.png b", "texture.png", "m_texture.png") == \
        "a/m_texture.png b"
    assert fx.replace_name("my_texture.png", "texture.png", "m_texture.png") == "my_texture.png"
    assert fx.replace_name("texture.png.bak", "texture.png", "x") == "texture.png.bak"


def test_two_models_get_distinct_textures(tmp_path):
    a = _model(tmp_path, "GoogleResearch", "SANDWICH_MEAL")
    b = _model(tmp_path, "GoogleResearch", "Travel_Mate_P_series_Notebook")
    assert fx.main(["--root", str(tmp_path)]) == 0
    ta = a / "materials" / "textures" / "sandwich_meal_texture.png"
    tb = b / "materials" / "textures" / "travel_mate_p_series_notebook_texture.png"
    assert ta.read_bytes().endswith(b"SANDWICH_MEAL")
    assert tb.read_bytes().endswith(b"Travel_Mate_P_series_Notebook")
    assert not (a / "materials" / "textures" / "texture.png").exists()
    assert "materials/textures/sandwich_meal_texture.png" in (a / "model.sdf").read_text()
    mtl = (b / "meshes" / "model.mtl").read_text()
    assert "map_Kd ../materials/textures/travel_mate_p_series_notebook_texture.png" in mtl
    assert "my_texture.png stays" in mtl
    assert (b / "meshes" / "model.glb").read_bytes() == b"glTF texture.png binary"


def test_running_twice_changes_nothing_more(tmp_path):
    a = _model(tmp_path, "GoogleResearch", "SANDWICH_MEAL")
    fx.main(["--root", str(tmp_path)])
    before = {p: p.read_bytes() for p in a.rglob("*") if p.is_file()}
    assert fx.fix_model(a) == []
    assert {p: p.read_bytes() for p in a.rglob("*") if p.is_file()} == before


def test_dry_run_changes_nothing(tmp_path):
    a = _model(tmp_path, "GoogleResearch", "SANDWICH_MEAL")
    before = {p: p.read_bytes() for p in a.rglob("*") if p.is_file()}
    notes = fx.fix_model(a, dry_run=True)
    assert any(n.startswith("rename") for n in notes)
    assert {p: p.read_bytes() for p in a.rglob("*") if p.is_file()} == before


def test_missing_cache_is_an_error(tmp_path):
    assert fx.main(["--root", str(tmp_path / "nope")]) == 1
