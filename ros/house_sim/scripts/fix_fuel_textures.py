#!/usr/bin/env python3
"""Give every texture image in the local Gazebo Fuel cache a unique file name (D-171).

The Google Scanned Objects models on Fuel all call their texture `texture.png`. Gazebo reuses
an already loaded texture of the same name, so every such model showed the texture of the
first one loaded (the sandwich). This script renames each texture image to
`<model>_<old name>` and updates the references to it in the model's text files (.sdf,
.config, .mtl, .dae, .material, .gltf). Binary meshes (.glb) are not touched.

Only the local download cache is changed (default ~/.gz/fuel); nothing in the repository.
Safe to run again: names that already start with the model's prefix are left alone.

    python3 fix_fuel_textures.py              # fix the cache
    python3 fix_fuel_textures.py --dry-run    # only print what would change
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tga", ".bmp"}
TEXT_SUFFIXES = {".sdf", ".config", ".mtl", ".dae", ".material", ".gltf"}
_NAME_CHARS = r"A-Za-z0-9_.\-"


def model_dirs(root: Path) -> list[Path]:
    """Every downloaded model version: <root>/<server>/<owner>/models/<name>/<version>."""
    return sorted(p for p in root.glob("*/*/models/*/*") if p.is_dir())


def prefix_for(model_dir: Path) -> str:
    """<name>_ from .../models/<name>/<version>, made file-name safe."""
    name = model_dir.parent.name
    return re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_").lower() + "_"


def replace_name(text: str, old: str, new: str) -> str:
    """Replace the file name `old` where it stands alone (not inside a longer name)."""
    pattern = rf"(?<![{_NAME_CHARS}]){re.escape(old)}(?![{_NAME_CHARS}])"
    return re.sub(pattern, new, text)


def fix_model(model_dir: Path, dry_run: bool = False) -> list[str]:
    """Rename the textures of one model and update its references; returns change notes."""
    prefix = prefix_for(model_dir)
    renames: dict[str, str] = {}
    images = [p for p in model_dir.rglob("*")
              if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES]
    for img in images:
        if img.name.startswith(prefix):
            continue
        renames[img.name] = prefix + img.name
    if not renames:
        return []
    notes = []
    for img in images:
        if img.name in renames:
            notes.append(f"rename {img} -> {renames[img.name]}")
            if not dry_run:
                img.rename(img.with_name(renames[img.name]))
    for f in model_dir.rglob("*"):
        if not f.is_file() or f.suffix.lower() not in TEXT_SUFFIXES:
            continue
        text = f.read_text(encoding="utf-8", errors="surrogateescape")
        new = text
        for old, renamed in renames.items():
            new = replace_name(new, old, renamed)
        if new != text:
            notes.append(f"update {f}")
            if not dry_run:
                f.write_text(new, encoding="utf-8", errors="surrogateescape")
    return notes


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=Path.home() / ".gz" / "fuel",
                    help="Fuel cache directory (default ~/.gz/fuel)")
    ap.add_argument("--dry-run", action="store_true", help="print changes, change nothing")
    args = ap.parse_args(argv)
    if not args.root.is_dir():
        print(f"no Fuel cache at {args.root}", file=sys.stderr)
        return 1
    total = 0
    for d in model_dirs(args.root):
        notes = fix_model(d, args.dry_run)
        for n in notes:
            print(n)
        total += bool(notes)
    verb = "would change" if args.dry_run else "changed"
    print(f"{verb} {total} model(s) under {args.root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
