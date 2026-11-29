"""Checks of the Fuel model gallery world (D-170). No network: only the file is read."""
import json
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
GALLERY = REPO / "ros" / "house_sim" / "worlds" / "model_gallery.sdf"
FUEL = "https://fuel.gazebosim.org/1.0/"
NO_FUEL_MODEL = {"apple", "remote"}  # searched 2026-11-29, nothing found (D-170)


def _vocabulary():
    path = REPO / "configs" / "vocabulary.json"
    return json.loads(path.read_text(encoding="utf-8"))["vocabulary"]


def _includes():
    world = ET.parse(GALLERY).getroot().find("world")
    return world.findall("include")


def _label(name):
    # gallery_<label>_<k>, spaces in the label as underscores
    assert name.startswith("gallery_"), name
    stem, k = name[len("gallery_"):].rsplit("_", 1)
    assert k.isdigit(), name
    return stem.replace("_", " "), int(k)


def test_every_include_is_a_static_fuel_model():
    incs = _includes()
    assert incs
    for inc in incs:
        assert inc.findtext("uri").startswith(FUEL), inc.findtext("name")
        assert "/models/" in inc.findtext("uri")
        assert inc.findtext("static") == "true"


def test_names_are_unique_and_name_vocabulary_classes():
    names = [inc.findtext("name") for inc in _includes()]
    assert len(names) == len(set(names))
    vocab = set(_vocabulary())
    for name in names:
        assert _label(name)[0] in vocab, name


def test_one_first_choice_per_class_except_those_without_a_model():
    first = [_label(inc.findtext("name"))[0] for inc in _includes()
             if _label(inc.findtext("name"))[1] == 0]
    assert Counter(first) == Counter(set(first))  # no class twice
    assert set(first) == set(_vocabulary()) - NO_FUEL_MODEL


def test_positions_do_not_overlap():
    poses = [tuple(float(v) for v in inc.findtext("pose").split()[:2]) for inc in _includes()]
    assert len(poses) == len(set(poses))
    for i, a in enumerate(poses):
        for b in poses[i + 1:]:
            assert max(abs(a[0] - b[0]), abs(a[1] - b[1])) >= 0.5
