"""Target objects: catalog, scenario files, placement checks, SDF and truth files (D-070 to D-074).

ROS-free (standard library, PyYAML and the generate_house / room_goals helpers), so the
placement rules are tested with plain pytest. spawn_objects.launch.py uses place_objects()
to spawn the objects into the running Gazebo world.

Truth files for the oracle detector (D-074), from the repository root:
    python ros/house_sim/scripts/house_objects.py           # every scenario
    python ros/house_sim/scripts/house_objects.py demo      # one scenario
writes data/objects_<scenario>.json.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from generate_house import (  # noqa: E402
    PKG,
    REPO,
    door_on_segment,
    door_panel_box,
    is_exterior,
    point_in_polygon,
    wall_box,
    wall_pieces,
    wall_segments,
)
from room_goals import room_goals  # noqa: E402

# Placement rules (D-072), in meters. Distances are from the object's footprint circle.
WALL_CLEARANCE = 0.3    # to wall surfaces and the closed exterior door panel
DOOR_CLEARANCE = 0.5    # to every door gap (same rule as the proposal's clutter)
GOAL_CLEARANCE = 0.6    # to every room tour goal (room_goals.py)
START_CLEARANCE = 0.8   # to the robot start pose
OBJECT_SPACING = 0.3    # between objects

MODEL_PREFIX = "obj_"


class ObjectError(ValueError):
    """A catalog or scenario entry is invalid or breaks a placement rule."""


def load_yaml(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


# ---------------------------------------------------------------- shapes
FUEL_PREFIX = "https://fuel.gazebosim.org/"


def check_spec(label, spec):
    shape = spec.get("shape")
    needed = {"box": ("size",), "cylinder": ("radius", "length"), "sphere": ("radius",)}
    if shape not in needed:
        raise ObjectError(f"class '{label}': unknown shape {shape!r}")
    for key in needed[shape]:
        if key not in spec:
            raise ObjectError(f"class '{label}': {shape} needs '{key}'")
    visual = spec.get("visual")
    if visual is not None:
        uri, pose = visual.get("uri"), visual.get("pose")
        if not isinstance(uri, str) or not uri.startswith(FUEL_PREFIX) or "<" in uri:
            raise ObjectError(f"class '{label}': visual uri must be a {FUEL_PREFIX} model")
        if not (isinstance(pose, list) and len(pose) == 6
                and all(isinstance(v, (int, float)) for v in pose)):
            raise ObjectError(f"class '{label}': visual pose must be 6 numbers")


def footprint_radius(spec):
    if spec["shape"] == "box":
        return math.hypot(spec["size"][0], spec["size"][1]) / 2
    return spec["radius"]


def height(spec):
    return {"box": lambda: spec["size"][2], "cylinder": lambda: spec["length"],
            "sphere": lambda: 2 * spec["radius"]}[spec["shape"]]()


def model_name(label, k):
    """Gazebo model name: obj_<label with spaces as underscores>_<k> (D-073)."""
    return f"{MODEL_PREFIX}{label.replace(' ', '_')}_{k}"


def label_from_model_name(name):
    """Inverse of model_name (COCO names contain spaces but no underscores)."""
    if not name.startswith(MODEL_PREFIX):
        raise ValueError(f"not an object model name: {name}")
    return name[len(MODEL_PREFIX):].rsplit("_", 1)[0].replace("_", " ")


def object_sdf(name, spec):
    """Static model `name`, origin at the object's center: the shape as its collision, drawn
    either as the plain shape or, with a `visual` entry, as the nested Fuel model (D-173).
    Bumper contacts with the nested model still start with `name::`."""
    if spec["shape"] == "box":
        geom = "<box><size>{:.4f} {:.4f} {:.4f}</size></box>".format(*spec["size"])
    elif spec["shape"] == "cylinder":
        geom = (f"<cylinder><radius>{spec['radius']:.4f}</radius>"
                f"<length>{spec['length']:.4f}</length></cylinder>")
    else:
        geom = f"<sphere><radius>{spec['radius']:.4f}</radius></sphere>"
    visual = spec.get("visual")
    if visual is None:
        r, g, b = spec["color"]
        drawn = f"""
      <visual name="visual">
        <geometry>{geom}</geometry>
        <material><ambient>{r} {g} {b} 1</ambient><diffuse>{r} {g} {b} 1</diffuse></material>
      </visual>"""
        nested = ""
    else:
        # The visual pose is given from the floor below the center; the model origin is the
        # center, half the height above the floor.
        x, y, z, roll, pitch, yaw = visual["pose"]
        pose = f"{x} {y} {round(z - height(spec) / 2, 4)} {roll} {pitch} {yaw}"
        drawn = ""
        nested = f"""
    <include>
      <uri>{visual["uri"]}</uri>
      <name>visual_model</name>
      <pose>{pose}</pose>
      <static>true</static>
    </include>"""
    return f"""<?xml version="1.0"?>
<sdf version="1.8">
  <model name="{name}">
    <static>true</static>
    <link name="link">
      <collision name="collision"><geometry>{geom}</geometry></collision>{drawn}
    </link>{nested}
  </model>
</sdf>
"""


# ---------------------------------------------------------------- placement
def point_segment_distance(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def dist_to_box(p, box):
    cx, cy, sx, sy = box
    return math.hypot(max(abs(p[0] - cx) - sx / 2, 0.0), max(abs(p[1] - cy) - sy / 2, 0.0))


def door_gap(layout, door):
    """End points of a door's gap on its wall center-line."""
    seg = next(s for s in wall_segments(layout) if door_on_segment(door, s))
    cx, cy = door["center"]
    h = door["width"] / 2
    if abs(seg[0][1] - seg[1][1]) < 1e-6:  # horizontal wall
        return (cx - h, cy), (cx + h, cy)
    return (cx, cy - h), (cx, cy + h)


def place_objects(layout, catalog, scenario):
    """Check a scenario against the layout and return one dict per object, in file order:
    name, label, room, x, y, z (half the height, so it rests on the floor), yaw, radius, sdf.
    Raises ObjectError naming the object and the broken rule.
    """
    classes = catalog["classes"]
    for label, spec in classes.items():
        check_spec(label, spec)
    rooms = {r["id"]: r for r in layout["rooms"]}
    t = layout["house"]["wall_thickness"]
    obstacles = [wall_box(p, t) for p in wall_pieces(layout)]
    obstacles += [door_panel_box(layout, d) for d in layout["doors"] if is_exterior(d)]
    gaps = [door_gap(layout, d) for d in layout["doors"]]
    goals = room_goals(layout["rooms"])
    start = (layout["robot_start"]["x"], layout["robot_start"]["y"])

    placed, counts = [], {}
    for i, obj in enumerate(scenario["objects"]):
        label, room = obj["label"], obj["room"]
        where = f"object {i} ({label} in {room})"
        if label not in classes:
            raise ObjectError(f"{where}: unknown class '{label}'")
        if room not in rooms:
            raise ObjectError(f"{where}: unknown room '{room}'")
        spec = classes[label]
        r = footprint_radius(spec)
        x, y = (float(v) for v in obj["xy"])
        p = (x, y)

        if not point_in_polygon(p, rooms[room]["polygon"]):
            raise ObjectError(f"{where}: {list(p)} is not inside room {room}")
        checks = [
            ("walls", min(dist_to_box(p, b) for b in obstacles), WALL_CLEARANCE),
            ("door gaps", min(point_segment_distance(p, a, b) for a, b in gaps), DOOR_CLEARANCE),
            ("room goals", min(math.hypot(x - gx, y - gy) for gx, gy, _ in goals.values()),
             GOAL_CLEARANCE),
            ("robot start", math.hypot(x - start[0], y - start[1]), START_CLEARANCE),
        ]
        for what, dist, need in checks:
            if dist - r < need:
                raise ObjectError(f"{where}: {dist - r:.2f} m from {what}, needs {need} m")
        for q in placed:
            gap = math.hypot(x - q["x"], y - q["y"]) - r - q["radius"]
            if gap < OBJECT_SPACING:
                raise ObjectError(f"{where}: {gap:.2f} m from {q['name']}, needs "
                                  f"{OBJECT_SPACING} m")

        k = counts.get(label, 0)
        counts[label] = k + 1
        name = model_name(label, k)
        placed.append({"name": name, "label": label, "room": room, "x": x, "y": y,
                       "z": round(height(spec) / 2, 4), "yaw": float(obj.get("yaw", 0.0)),
                       "radius": r, "sdf": object_sdf(name, spec)})
    return placed


# ---------------------------------------------------------------- truth files (D-074)
def truth(scenario_name, placed, catalog):
    """Ground truth for the oracle detector: one entry per spawned object, in spawn order.

    position = center of the object in the map frame (z = half its height); height and
    radius (footprint circle) let the oracle decide what part of the object is in view.
    """
    classes = catalog["classes"]
    return {
        "scenario": scenario_name,
        "frame": "map",
        "units": "m",
        "objects": [{
            "name": o["name"],
            "label": o["label"],
            "room": o["room"],
            "position": [o["x"], o["y"], o["z"]],
            "yaw": o["yaw"],
            "height": round(height(classes[o["label"]]), 4),
            "radius": round(o["radius"], 4),
        } for o in placed],
    }


def dump_truth(t):
    """2-space JSON, one object per line block, LF line endings, trailing newline."""
    return json.dumps(t, indent=2) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Write data/objects_<scenario>.json truth files.")
    ap.add_argument("scenarios", nargs="*", help="scenario names (default: all)")
    ap.add_argument("--data-dir", default=str(REPO / "data"))
    args = ap.parse_args(argv)

    scen_dir = PKG / "objects" / "scenarios"
    names = args.scenarios or sorted(p.stem for p in scen_dir.glob("*.yaml"))
    layout = load_yaml(PKG / "layout" / "house_layout.yaml")
    catalog = load_yaml(PKG / "objects" / "catalog.yaml")
    for name in names:
        try:
            placed = place_objects(layout, catalog, load_yaml(scen_dir / f"{name}.yaml"))
        except (OSError, ObjectError) as exc:
            print(f"ERROR: scenario {name}: {exc}", file=sys.stderr)
            return 1
        out = Path(args.data_dir) / f"objects_{name}.json"
        out.write_bytes(dump_truth(truth(name, placed, catalog)).encode())
        print(f"wrote {out} ({len(placed)} objects)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
