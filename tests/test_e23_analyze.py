"""Test of the E2/E3 analysis (D-195) on a fixture of six fake trials, one per outcome class."""

import json

import pytest

from lang_grounding import e23_analyze as an
from lang_grounding.e23_results import read_lines


def line(tid, placement, strategy, target, *, status="finished", outcome="found_touched",
         plausible=True, detection=None, model=None, truth=None, targets=None, t_finish=40.0,
         path=7.0, arrivals=None, room_order=("K",)):
    plan = {"trial_id": tid, "experiment": "e2", "placement": placement, "strategy": strategy,
            "clutter_count": 0, "clutter_seed": None, "target": target, "plausible": plausible,
            "room": "K"}
    base = {"trial_id": tid, "experiment": "e2", "status": status, "machine": "wsl",
            "detector": "oracle", "plan": plan, "wall_s": 200.0, "grounding_source": "cache",
            "attempts": [{"n": 1}]}
    if status != "finished":
        return {**base, "outcome": None, "infra_reason": "sim crashed", "record": None,
                "attempts": [{"n": 1}, {"n": 2}], "grounding_source": None}
    record = {
        "targets": targets or [target], "room_order": list(room_order), "collisions": 0,
        "arrivals": {"K": 20.0} if arrivals is None else arrivals, "detector": "oracle",
        "detections_ignored": 0, "sim_time_finish_s": t_finish, "path_length_m": path,
        "sim_time_first_detection_s": 12.0 if detection else None,
        "detection": {"label": detection} if detection else None,
        "touch": {"model": model, "outcome": "depth", "truth": truth} if model else None}
    return {**base, "outcome": outcome, "failure_reason": "", "record": record}


OK = {"pass": True, "gap_m": 0.137, "bearing_deg": 0.4}
LINES = [
    line("e2_p01_ours", "p01", "ours", "bowl", detection="bowl", model="obj_bowl_0", truth=OK),
    line("e2_p03_ours", "p03", "ours", "cup", detection="bowl", model="obj_bowl_0", truth=OK,
         targets=["cup", "bottle", "bowl"], plausible=False),  # touched a non-planted object
    line("e2_p02_ours", "p02", "ours", "sandwich", outcome="found_touch_failed",
         detection="sandwich", model="obj_sandwich_0",
         truth={"pass": False, "gap_m": 0.3, "bearing_deg": 20.0}),
    line("e2_p02_nearest", "p02", "nearest", "sandwich", outcome="not_found", arrivals={},
         room_order=("K", "LR")),
    line("e2_p02_sweep", "p02", "sweep", "sandwich", outcome="timeout", t_finish=600.0),
    line("e2_p01_oracle", "p01", "oracle", "bowl", status="infra_failure"),
]


def test_classification_tables_sensitivity_and_outputs(tmp_path):
    rows, extra = an.build_rows(LINES)
    assert extra == 0
    assert [r["cls"] for r in rows] == [
        an.CORRECT, an.WRONG, an.TOUCH_FAILED, an.NOT_FOUND, an.TIMEOUT, an.INFRA]
    assert [r["found"] for r in rows] == [True, False, True, False, False, False]
    assert [r["touch_success"] for r in rows] == [True] + [False] * 5
    assert rows[1]["touched_nontarget"] and rows[1]["n_targets"] == 3
    assert rows[5]["t_finish"] is None  # an infrastructure failure has no measurements
    assert an.planted_model("obj_cell_phone_0", "cell phone")
    assert an.planted_model("obj_cup_10", "cup") and not an.planted_model("obj_cupcake_0", "cup")

    assert an.wilson(0, 0) is None
    lo, hi = an.wilson(10, 10)
    assert lo == pytest.approx(0.722, abs=0.002) and hi == pytest.approx(1.0)
    assert an.wilson(0, 10)[0] == pytest.approx(0.0, abs=1e-12)
    for k in (0, 10, 9):  # error bars are never negative, whatever the rounding does
        below, above = an.error_bars(k / 10, *an.wilson(k, 10))
        assert below >= 0.0 and above >= 0.0

    table = an.table_e2_by_strategy(rows, "p03")
    ours = {r["set"]: r for r in table.rows if r["strategy"] == "ours"}
    assert (ours["all"]["n"], ours["all"]["found_k"], ours["all"]["touch_k"]) == (3, 2, 1)
    assert (ours["excl p03"]["n"], ours["excl p03"]["found_k"]) == (2, 2)  # p03 left out
    oracle = next(r for r in table.rows if r["strategy"] == "oracle" and r["set"] == "all")
    assert (oracle["n"], oracle["infra"]) == (0, 1)  # an infrastructure failure is not in n
    facts = an.multi_target_facts(rows)
    assert (facts["multi"], facts["of"], facts["touched_nontarget"]) == (1, 5, 1)
    changed, _ = an.compare_sets(rows, "p03")
    assert any(c.startswith("n:") for c in changed)

    mac = tmp_path / "mac.jsonl"
    mac.write_text(json.dumps(line("e2_p01_ours", "p01", "ours", "bowl", detection="bowl",
                                   model="obj_bowl_0", truth=OK, path=7.5)) + "\n")
    source = tmp_path / "trials.jsonl"
    source.write_text("".join(json.dumps(x) + "\n" for x in LINES))
    result = an.analyze(source, tmp_path / "out", mac, figures=False)
    out = tmp_path / "out"
    assert (out / "e2_by_strategy.csv").read_text().splitlines()[0].startswith("set,strategy,n")
    summary = (out / "SUMMARY.md").read_text()
    assert "excl p03" in summary and "## Caveats" in summary and "found_touched_correct" in summary
    caveats = " ".join(result["caveats"])
    assert "p02" in caveats and "more than one target" in caveats  # every strategy failed on p02
    fail_table = next(t for t in result["tables"] if t.name == "failures")
    assert {r["trial_id"] for r in fail_table.rows} == {
        "e2_p03_ours", "e2_p02_ours", "e2_p02_nearest", "e2_p02_sweep", "e2_p01_oracle"}
    cross = [r for r in result["cross"].rows if r["trial_id"] == "e2_p01_ours"]
    assert cross[1]["machine"] == "mac" and cross[1]["path_diff_m"] == pytest.approx(0.5)
    assert len(read_lines(source)) == 6
