"""Tests of the YOLO-versus-oracle scoring (D-185). Pure Python, no ROS."""

import json

import pytest

from lang_grounding.detector_compare import (
    ObjectCollector,
    TrackedObject,
    build_report,
    format_report,
    match_objects,
    report_to_dict,
    verdict,
)


def obj(label, x, y, z=0.1):
    return TrackedObject(label, x, y, z)


def test_collector_merges_nearby_detections_of_one_label_into_a_running_mean():
    c = ObjectCollector(0.25)
    for label, x, y in [("cup", 1.0, 1.0), ("cup", 1.1, 1.0), ("cup", 3.0, 3.0),
                        ("bowl", 1.0, 1.0)]:
        c.add(label, (x, y, 0.1))
    got = c.objects()  # sorted by label, then x
    assert [(o.label, o.n) for o in got] == [("bowl", 1), ("cup", 2), ("cup", 1)]
    assert got[1].x == pytest.approx(1.05) and got[1].y == pytest.approx(1.0)
    with pytest.raises(ValueError, match="positive"):
        ObjectCollector(0)


def test_matching_is_one_to_one_nearest_first_and_needs_the_same_label():
    oracle = [obj("cup", 1, 1), obj("cup", 3, 3), obj("bowl", 5, 5)]
    yolo = [obj("cup", 1.2, 1.0), obj("cup", 1.3, 1.0), obj("bowl", 5.0, 6.0), obj("cup", 9, 9)]
    matches, missed, extra = match_objects(oracle, yolo, 0.5)
    assert [(m.oracle.label, round(m.distance, 2)) for m in matches] == [("cup", 0.2)]
    assert [(o.label, o.x) for o in missed] == [("cup", 3), ("bowl", 5)]  # not found by YOLO
    assert [(y.label, y.x) for y in extra] == [("cup", 1.3), ("bowl", 5.0), ("cup", 9)]
    matches, _, _ = match_objects([obj("cup", 1, 1)], [obj("bowl", 1, 1)], 0.5)
    assert matches == []  # the right place with the wrong label is not a match


def test_report_counts_recall_false_positives_error_and_the_verdict():
    oracle = [obj("banana", 1, 1), obj("cup", 2, 2), obj("apple", 3, 3), obj("remote", 4, 4)]
    yolo = [obj("banana", 1.1, 1.0), obj("cup", 5, 5), obj("bowl", 6, 6)]
    labels = ["banana", "cup", "bowl", "apple", "remote"]
    rep = build_report(oracle, yolo, labels, exclude=("apple", "remote"))
    rows = {r.label: r for r in rep.rows}
    assert (rows["banana"].matched, rows["banana"].recall) == (1, 1.0)
    assert rows["banana"].mean_error_m == pytest.approx(0.1)
    assert (rows["cup"].matched, rows["cup"].false_positives, rows["cup"].recall) == (0, 1, 0.0)
    assert (rows["bowl"].oracle, rows["bowl"].false_positives, rows["bowl"].recall) == (0, 1, None)
    assert (rep.total.oracle, rep.total.matched) == (4, 1)
    covered = rep.covered  # apple and remote left out
    assert (covered.oracle, covered.matched, covered.yolo, covered.false_positives) == (2, 1, 3, 2)

    go, line = verdict(rep)
    assert not go and line.startswith("NO-GO") and "recall 0.50" in line
    assert "only 2 oracle objects" in line
    text = format_report(rep, line)
    assert "banana" in text and "COVERED leaves out: apple, remote" in text and line in text
    assert json.loads(json.dumps(report_to_dict(rep)))["covered"]["matched"] == 1

    five = [obj("cup", float(i), 0.0) for i in range(5)]
    go, line = verdict(build_report(five, five, ["cup"]))
    assert go and line.startswith("GO") and "only" not in line
    go, line = verdict(build_report([], [obj("cup", 1, 1)], ["cup"]))
    assert not go and "no objects" in line
