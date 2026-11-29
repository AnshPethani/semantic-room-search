#!/usr/bin/env python3
"""Measure the downloaded Fuel models chosen for the targets (D-172).

For each model: the axis-aligned bounding box of its visual meshes, in the model's own frame
and in meters (mesh vertices x the <scale> in model.sdf, shifted by the visual's pose). Reads
.obj, .dae and .glb meshes from the local Fuel cache (default ~/.gz/fuel); standard library
only. Rotations inside the mesh file (a .dae node or .glb node transform) and rotated visuals
are not applied: the model is reported with a WARNING, and its box must be checked by eye.

    python3 model_sizes.py                  # the chosen models (CHOSEN below)
    python3 model_sizes.py --root DIR       # another cache directory
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

# Class -> (owner, model name) as chosen in the gallery (D-170, 2026-11-29). Lower case, as
# the Fuel cache stores them.
CHOSEN = {
    "banana": ("mjcarroll", "banana for scale"),
    "orange": ("gambit", "orange"),
    "sandwich": ("googleresearch", "sandwich_meal"),
    "bottle": ("iche033", "water bottle"),
    "cup": ("googleresearch", "ace_coffee_mug_kristen_16_oz_cup"),
    "bowl": ("googleresearch", "room_essentials_bowl_turquiose"),
    "book": ("googleresearch", "eat_to_live_the_amazing_nutrientrich_program_for_fast_and_"
                               "sustained_weight_loss_revised_edition_book"),
    "laptop": ("googleresearch", "travel_mate_p_series_notebook"),
    "cell phone": ("openrobotics", "samsung j8 black"),
    "teddy bear": ("googleresearch", "lovable_huggable_cuddly_boutique_teddy_bear_beige"),
}

Box = tuple[list[float], list[float]]  # (min xyz, max xyz)


class MeshError(ValueError):
    pass


def _merge(a: Box | None, b: Box) -> Box:
    if a is None:
        return [list(b[0]), list(b[1])]
    return ([min(x, y) for x, y in zip(a[0], b[0], strict=True)],
            [max(x, y) for x, y in zip(a[1], b[1], strict=True)])


def _box_of(points) -> Box:
    box = None
    for p in points:
        box = _merge(box, (p, p))
    if box is None:
        raise MeshError("no vertices")
    return box


# ------------------------------------------------------------------------------ meshes

def obj_box(path: Path) -> tuple[Box, list[str]]:
    pts = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("v "):
                pts.append([float(v) for v in line.split()[1:4]])
    return _box_of(pts), []


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def dae_box(path: Path) -> tuple[Box, list[str]]:
    root = ET.parse(path).getroot()
    warnings = []
    unit = 1.0
    for el in root.iter():
        if _local(el.tag) == "unit" and el.get("meter"):
            unit = float(el.get("meter"))
            break
    arrays = {el.get("id"): el for el in root.iter() if _local(el.tag) == "float_array"}
    pts = []
    for el in root.iter():
        if _local(el.tag) != "vertices":
            continue
        for inp in el:
            if _local(inp.tag) == "input" and inp.get("semantic") == "POSITION":
                src_id = inp.get("source", "").lstrip("#")
                src = next((s for s in root.iter()
                            if _local(s.tag) == "source" and s.get("id") == src_id), None)
                fa = None if src is None else next(
                    (c for c in src.iter() if _local(c.tag) == "float_array"), None)
                if fa is None:
                    fa = arrays.get(src_id)
                if fa is None:
                    raise MeshError(f"POSITION source {src_id} not found")
                vals = [float(v) for v in fa.text.split()]
                pts += [vals[i:i + 3] for i in range(0, len(vals) - 2, 3)]
    for el in root.iter():
        if _local(el.tag) in ("matrix", "rotate", "scale") and el.text:
            vals = [float(v) for v in el.text.split()]
            identity = {"matrix": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
                        "scale": [1, 1, 1]}.get(_local(el.tag))
            if _local(el.tag) == "rotate" and abs(vals[-1]) > 1e-9 or \
                    identity is not None and vals != identity:
                warnings.append(f"{path.name}: node transform <{_local(el.tag)}> not applied")
                break
    box = _box_of(pts)
    return ([v * unit for v in box[0]], [v * unit for v in box[1]]), warnings


def glb_box(path: Path) -> tuple[Box, list[str]]:
    data = path.read_bytes()
    magic, _version, _length = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF":
        raise MeshError(f"{path.name}: not a .glb file")
    chunk_len, chunk_type = struct.unpack_from("<I4s", data, 12)
    if chunk_type != b"JSON":
        raise MeshError(f"{path.name}: first chunk is not JSON")
    gltf = json.loads(data[20:20 + chunk_len])
    box, warnings = None, []
    for mesh in gltf.get("meshes", []):
        for prim in mesh.get("primitives", []):
            acc = gltf["accessors"][prim["attributes"]["POSITION"]]
            if "min" not in acc or "max" not in acc:
                raise MeshError(f"{path.name}: POSITION accessor without min/max")
            box = _merge(box, (acc["min"][:3], acc["max"][:3]))
    for node in gltf.get("nodes", []):
        if any(k in node for k in ("matrix", "rotation", "scale", "translation")):
            warnings.append(f"{path.name}: node transform not applied")
            break
    if box is None:
        raise MeshError(f"{path.name}: no meshes")
    return box, warnings


READERS = {".obj": obj_box, ".dae": dae_box, ".glb": glb_box}


# ------------------------------------------------------------------------------ models

def latest_version(model_root: Path) -> Path:
    versions = [p for p in model_root.iterdir() if p.is_dir() and p.name.isdigit()]
    if not versions:
        raise MeshError(f"no downloaded version under {model_root}")
    return max(versions, key=lambda p: int(p.name))


def resolve_mesh(model_dir: Path, uri: str) -> Path:
    parts = [p for p in uri.split("model://", 1)[-1].split("/") if p]
    rel = Path(*parts)
    candidates = [model_dir / Path(*parts[i:]) for i in range(len(parts))]
    for c in candidates:
        if c.is_file():
            return c
    found = sorted(model_dir.rglob(rel.name))
    if found:
        return found[0]
    raise MeshError(f"mesh {uri} not found in {model_dir}")


def model_box(model_dir: Path) -> tuple[Box, list[str]]:
    """Bounding box of all visual meshes of model.sdf in the model frame, in meters."""
    sdf = ET.parse(model_dir / "model.sdf").getroot()
    box, warnings = None, []
    for visual in sdf.iter("visual"):
        mesh = visual.find("geometry/mesh")
        if mesh is None:
            continue
        path = resolve_mesh(model_dir, mesh.findtext("uri").strip())
        reader = READERS.get(path.suffix.lower())
        if reader is None:
            raise MeshError(f"unsupported mesh type {path.name}")
        (lo, hi), w = reader(path)
        warnings += w
        scale = [float(v) for v in (mesh.findtext("scale") or "1 1 1").split()]
        lo = [v * s for v, s in zip(lo, scale, strict=True)]
        hi = [v * s for v, s in zip(hi, scale, strict=True)]
        lo, hi = [min(a, b) for a, b in zip(lo, hi, strict=True)], \
                 [max(a, b) for a, b in zip(lo, hi, strict=True)]
        pose = [float(v) for v in (visual.findtext("pose") or "0 0 0 0 0 0").split()]
        if any(abs(v) > 1e-9 for v in pose[3:6]):
            warnings.append(f"visual {visual.get('name')}: rotated pose not applied")
        lo = [v + d for v, d in zip(lo, pose[:3], strict=True)]
        hi = [v + d for v, d in zip(hi, pose[:3], strict=True)]
        box = _merge(box, (lo, hi))
    if box is None:
        raise MeshError(f"{model_dir}: no mesh visual in model.sdf")
    return box, warnings


def report(label: str, model_dir: Path, box: Box, warnings: list[str]) -> str:
    lo, hi = box
    size = [h - low for low, h in zip(lo, hi, strict=True)]
    lines = [f"{label}: {model_dir}",
             "  size  x {:.3f}  y {:.3f}  z {:.3f} m".format(*size),
             "  min   x {:+.3f}  y {:+.3f}  z {:+.3f}".format(*lo),
             "  max   x {:+.3f}  y {:+.3f}  z {:+.3f}".format(*hi)]
    lines += [f"  WARNING {w}" for w in warnings]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=Path.home() / ".gz" / "fuel")
    args = ap.parse_args(argv)
    failed = 0
    for label, (owner, name) in CHOSEN.items():
        try:
            d = latest_version(args.root / "fuel.gazebosim.org" / owner / "models" / name)
            box, warnings = model_box(d)
            print(report(label, d, box, warnings))
        except (OSError, MeshError, ET.ParseError, KeyError, ValueError) as exc:
            print(f"{label}: ERROR {exc}")
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
