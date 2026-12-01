"""Tests of the E2/E3 plan (D-190): deterministic, never room E, exactly 80/20, shards. No ROS.

Building a plan runs the simulation's placement rules for every candidate position, so the full
plan is built once per test run (needs PyYAML, a dev dependency).
"""

import copy
import json
import re
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")  # the placement code of house_sim reads YAML

from lang_grounding import e23_plan as ep  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ep.load_config(ROOT / "configs" / "e2_e3.json")


@pytest.fixture(scope="module")
def built():
    return ep.build_plan(CONFIG, ROOT)


def small_config(seed=1):
    cfg = copy.deepcopy(CONFIG)
    cfg["plan"]["seed"] = seed
    cfg["plan"]["e2"].update(placements=3, implausible=1)
    cfg["plan"]["e3"].update(placements=1, clutter_levels=[0, 5], clutter_seeds=[1])
    return cfg


def test_the_plan_is_deterministic_and_the_seed_changes_it():
    first, files = ep.build_plan(small_config(), ROOT)
    again, files_again = ep.build_plan(small_config(), ROOT)
    assert (first, files) == (again, files_again)  # the same on every machine
    other, _ = ep.build_plan(small_config(seed=2), ROOT)
    assert other["placements"] != first["placements"]
    assert other["config_hash"] != first["config_hash"]
    assert len({t["seed"] for t in first["trials"]}) == len(first["trials"])


def test_no_target_in_room_e_and_every_scenario_passes_the_placement_rules(built):
    plan, files = built
    ho = ep._house_objects(ROOT)
    house = ROOT / "ros" / "house_sim"
    layout = ho.load_yaml(house / "layout" / "house_layout.yaml")
    catalog = ho.load_yaml(house / "objects" / "catalog.yaml")
    base = ho.load_yaml(house / "objects" / "scenarios" / "demo.yaml")
    for p in plan["placements"]:
        assert p["room"] in {"K", "LR", "D", "B1", "B2"}  # never E
        scenario = yaml.safe_load(files[p["scenario_file"]])
        placed = ho.place_objects(layout, catalog, scenario)  # raises on a broken rule
        target = next(o for o in placed if o["label"] == p["target"])
        assert target["room"] == p["room"] and [target["x"], target["y"]] == p["xy"]
        others = [o for o in scenario["objects"] if o["label"] != p["target"]]
        assert others == [o for o in base["objects"] if o["label"] != p["target"]]  # untouched
        truth = json.loads(files[p["objects_file"]])
        assert truth["scenario"] == p["scenario"] and len(truth["objects"]) == 12
    assert all(t["no_target_rooms"] == ["E"] for t in plan["trials"])


def test_the_split_between_plausible_and_implausible_is_exactly_80_20(built):
    plan, _ = built
    placements, pc = plan["placements"], plan["config"]
    assert len(placements) == 10 and sum(p["plausible"] for p in placements) == 8
    assert len({p["target"] for p in placements}) == 10  # ten different classes
    priors = ep.class_room_priors(
        ROOT / "configs" / "keyword_rooms.json", [p["target"] for p in placements])
    for p in placements:
        prior = priors[p["target"]][p["room"]]
        if p["plausible"]:
            assert prior >= pc["plausible_min_prior"]
        else:
            assert prior <= pc["implausible_max_prior"]


def test_trial_counts_ids_and_the_paired_design(built):
    plan, _ = built
    trials = plan["trials"]
    ids = [t["trial_id"] for t in trials]
    e2 = [t for t in trials if t["experiment"] == "e2"]
    e3 = [t for t in trials if t["experiment"] == "e3"]
    assert (len(e2), len(e3), len(ids), len(set(ids))) == (40, 20, 60, 60)
    for p in plan["placements"]:  # paired: every placement under every strategy
        got = {t["strategy"] for t in e2 if t["placement"] == p["id"]}
        assert got == {"ours", "nearest", "sweep", "oracle"}
    assert "e2_p03_ours" in ids and "e3_c10_s2_p01" in ids
    assert all(t["clutter_count"] == 0 and t["clutter_seed"] is None for t in e2)
    assert all(t["strategy"] == "ours" and t["clutter_count"] in (5, 10)
               and t["clutter_seed"] in (1, 2) for t in e3)
    chosen = plan["e3"]["placements"]  # 5 of the 10, in the same 4 to 1 ratio
    assert len(chosen) == 5 and {t["placement"] for t in e3} == set(chosen)
    assert sum(p["plausible"] for p in plan["placements"] if p["id"] in chosen) == 4
    assert plan["e3"]["level0_trial_ids"] == [f"e2_{pid}_ours" for pid in chosen]
    assert set(plan["e3"]["level0_trial_ids"]) <= set(ids)  # level 0 reuses the E2 trials


def test_commands_vary_and_shards_partition_the_plan(built):
    plan, _ = built
    assert len({p["template"] for p in plan["placements"]}) >= 3
    for p in plan["placements"]:
        assert p["target"] in p["command"]
        assert re.fullmatch(r"[A-Za-z][A-Za-z0-9 '?.,!-]*", p["command"])  # plain for -p cmd:=...
    ids = [t["trial_id"] for t in plan["trials"]]
    for n in (1, 2, 3, 7):
        parts = [[t["trial_id"] for t in ep.shard_trials(plan["trials"], i, n)]
                 for i in range(1, n + 1)]
        flat = [x for part in parts for x in part]
        assert sorted(flat) == sorted(ids) and len(flat) == len(set(flat))  # no gap, no overlap
        assert max(map(len, parts)) - min(map(len, parts)) <= 1
    assert ep.parse_shard("2/3") == (2, 3)
    for bad in ("0/2", "3/2", "a/b", "2"):
        with pytest.raises(ep.PlanError, match="--shard"):
            ep.parse_shard(bad)


def test_bad_settings_are_rejected():
    good = copy.deepcopy(CONFIG["plan"])
    ep.check_plan_config(good)

    def bad(mutate, match):
        cfg = copy.deepcopy(good)
        mutate(cfg)
        with pytest.raises(ep.PlanError, match=match):
            ep.check_plan_config(cfg)

    bad(lambda c: c["e3"].update(strategy="random"), "e3.strategy")
    bad(lambda c: c["e2"].update(implausible=11), "implausible")
    bad(lambda c: c["command_templates"].append("find: the {n}"), "command template")
    bad(lambda c: c["command_templates"].append("find the cup"), "command template")
    bad(lambda c: c["e3"].update(clutter_seeds=[]), "clutter_seeds")
    bad(lambda c: c.pop("seed"), "missing 'seed'")
