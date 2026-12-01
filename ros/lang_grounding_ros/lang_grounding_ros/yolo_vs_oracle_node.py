"""Spike evaluator: scores the YOLO detector against the oracle (D-185). Thin: the matching and
the report are in lang_grounding.detector_compare.

    ros2 launch lang_grounding_ros yolo_vs_oracle.launch.py

Run it next to oracle_detector.launch.py and yolo_detector.launch.py while the robot drives
through the house. Both detectors publish on /semantic/detections; this node tells them apart by
the `source` field. It prints the report every `report_period_s`, and again when stopped with
Ctrl-C (that last one is the result of the run). See docs/YOLO.md.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import rclpy
from rclpy.logging import get_logger
from rclpy.node import Node
from semantic_msgs.msg import Detection

try:
    from lang_grounding.detector_compare import (
        ObjectCollector,
        build_report,
        format_report,
        report_to_dict,
        verdict,
    )
    from lang_grounding.grounding_output import load_vocabulary
except ImportError as exc:  # the library is not on the Python path
    raise ImportError(
        "cannot import the lang_grounding library "
        f"({exc}); put <repo>/src on PYTHONPATH, see docs/ROS.md"
    ) from exc

TOPIC = "/semantic/detections"
PARAMETERS = {
    "match_distance": 0.5,          # m
    "oracle_merge_distance": 0.25,  # m: oracle detections this close are one object
    "report_period_s": 30.0,        # s between reports; the last one comes at shutdown
    "output_file": "",              # empty: no file; else the report is written there as JSON
    "vocabulary_file": "",          # empty: <repo>/configs/vocabulary.json
    "exclude_labels": "apple,remote",  # plain shapes, no realistic model (D-167)
    "min_recall": 0.8,
    "min_precision": 0.8,
}


class YoloVsOracleNode(Node):
    def __init__(self) -> None:
        super().__init__("yolo_vs_oracle")
        p = {name: self.declare_parameter(name, default).value
             for name, default in PARAMETERS.items()}
        if p["report_period_s"] <= 0:
            raise ValueError("report_period_s must be positive")
        self._match_distance = float(p["match_distance"])
        self._min_recall, self._min_precision = float(p["min_recall"]), float(p["min_precision"])
        self._exclude = tuple(s.strip() for s in str(p["exclude_labels"]).split(",") if s.strip())
        self._output = str(p["output_file"])
        self._labels = tuple(load_vocabulary(p["vocabulary_file"] or None))
        self._oracle = ObjectCollector(float(p["oracle_merge_distance"]))
        self._yolo = ObjectCollector(self._match_distance)
        self._messages: Counter[str] = Counter()
        self.create_subscription(Detection, TOPIC, self._on_detection, 100)
        self._timer = self.create_timer(float(p["report_period_s"]), self.report)
        self.get_logger().info(
            f"comparing source 'yolo' with source 'oracle' on {TOPIC}; Ctrl-C prints the result")

    def _on_detection(self, msg: Detection) -> None:
        position = (msg.position.x, msg.position.y, msg.position.z)
        if msg.source == "oracle":
            self._oracle.add(msg.label, position)
        elif msg.source == "yolo":
            self._yolo.add(msg.label, position)
        else:
            return
        self._messages[msg.source] += 1

    def report(self) -> None:
        rep = build_report(self._oracle.objects(), self._yolo.objects(), self._labels,
                           match_distance=self._match_distance, exclude=self._exclude)
        go, line = verdict(rep, min_recall=self._min_recall, min_precision=self._min_precision)
        counts = (f"detection messages: oracle {self._messages['oracle']}, "
                  f"yolo {self._messages['yolo']}")
        print(f"{format_report(rep, line)}\n{counts}", flush=True)
        if self._output:
            data = {**report_to_dict(rep), "go": go, "verdict": line,
                    "messages": dict(self._messages)}
            try:
                path = Path(self._output).expanduser()
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            except OSError as exc:
                self.get_logger().error(f"cannot write {self._output}: {exc}")


def main(args=None) -> int:
    rclpy.init(args=args)
    node = None
    try:
        node = YoloVsOracleNode()
        rclpy.spin(node)
    except ValueError as exc:  # bad parameters or vocabulary file
        get_logger("yolo_vs_oracle").error(f"startup failed: {exc}")
        return 1
    except KeyboardInterrupt:
        pass
    finally:
        if node is not None:
            node.report()  # the result of the run
            node.destroy_node()
        rclpy.try_shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
