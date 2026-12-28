#!/usr/bin/env python3
"""Sanity-check checked-in STLs against export_stls.sh / export_stl.scad part mapping.

Uses axis-aligned bounding boxes so swapped or wrong export_part outputs fail CI.
Bands are loose enough for normal aperture/bezel tweaks; tighten if geometry is stable.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Keep in sync with export_stls.sh render() calls.
STL_TO_PART: dict[str, str] = {
    "back_box.stl": "back_box",
    "enttec_holder.stl": "enttec_holder",
    "screen_holder.stl": "screen_holder",
    "bezel.stl": "bezel",
    "mdf_cutout_template.stl": "mdf_cutout_template",
}

# Per-part bbox size (dx, dy, dz) in mm — inclusive min/max.
BBOX_BANDS: dict[str, dict[str, tuple[float, float]]] = {
    "back_box": {
        "dx": (210.0, 270.0),
        "dy": (190.0, 235.0),
        "dz": (45.0, 70.0),
    },
    "bezel": {
        "dx": (125.0, 155.0),
        "dy": (190.0, 220.0),
        "dz": (2.0, 4.5),
    },
    "enttec_holder": {
        "dx": (75.0, 100.0),
        "dy": (75.0, 100.0),
        "dz": (40.0, 52.0),
    },
    "screen_holder": {
        "dx": (130.0, 165.0),
        "dy": (130.0, 165.0),
        "dz": (5.0, 20.0),
    },
    "mdf_cutout_template": {
        "dx": (125.0, 155.0),
        "dy": (190.0, 220.0),
        "dz": (0.8, 2.0),
    },
}


def stl_bbox(path: Path) -> tuple[float, float, float]:
    xs: list[float] = []
    ys: list[float] = []
    zs: list[float] = []
    with path.open() as f:
        for line in f:
            if line.strip().startswith("vertex"):
                parts = line.split()
                xs.append(float(parts[1]))
                ys.append(float(parts[2]))
                zs.append(float(parts[3]))
    if not xs:
        raise ValueError(f"{path}: no vertices (empty or binary STL?)")
    return (
        max(xs) - min(xs),
        max(ys) - min(ys),
        max(zs) - min(zs),
    )


def in_band(value: float, low: float, high: float) -> bool:
    return low <= value <= high


def check_bands(part: str, sizes: dict[str, float], path: Path) -> list[str]:
    errs: list[str] = []
    bands = BBOX_BANDS[part]
    for axis, (lo, hi) in bands.items():
        v = sizes[axis]
        if not in_band(v, lo, hi):
            errs.append(
                f"{path.name} ({part}): {axis}={v:.2f} mm outside [{lo}, {hi}]"
            )
    return errs


def check_relations(by_part: dict[str, dict[str, float]]) -> list[str]:
    errs: list[str] = []
    back = by_part["back_box"]
    enttec = by_part["enttec_holder"]
    screen = by_part["screen_holder"]
    bezel = by_part["bezel"]
    mdf = by_part["mdf_cutout_template"]

    if back["dx"] <= screen["dx"]:
        errs.append("back_box dx should exceed screen_holder (swapped export?)")
    if enttec["dx"] >= screen["dx"]:
        errs.append("enttec_holder dx should be less than screen_holder (swapped export?)")
    if enttec["dy"] >= bezel["dy"]:
        errs.append("enttec_holder dy should be less than bezel (swapped export?)")

    for axis in ("dx", "dy"):
        if abs(bezel[axis] - mdf[axis]) > 1.5:
            errs.append(
                f"bezel and mdf_cutout_template {axis} should match (~same outline); "
                f"got {bezel[axis]:.2f} vs {mdf[axis]:.2f}"
            )
    if mdf["dz"] >= bezel["dz"]:
        errs.append("mdf_cutout_template should be thinner than bezel in dz")

    fingerprints = {
        part: (round(s["dx"], 1), round(s["dy"], 1), round(s["dz"], 1))
        for part, s in by_part.items()
    }
    seen: dict[tuple[float, float, float], str] = {}
    for part, fp in fingerprints.items():
        if fp in seen:
            errs.append(
                f"{part} and {seen[fp]} share bbox {fp} (duplicate/wrong export?)"
            )
        seen[fp] = part
    return errs


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: verify_stl_exports.py <stl> [stl ...]", file=sys.stderr)
        return 2

    paths = [Path(p) for p in sys.argv[1:]]
    errors: list[str] = []
    by_part: dict[str, dict[str, float]] = {}

    for path in paths:
        name = path.name
        if name not in STL_TO_PART:
            errors.append(f"{name}: unknown file (update STL_TO_PART in verify_stl_exports.py)")
            continue
        part = STL_TO_PART[name]
        try:
            dx, dy, dz = stl_bbox(path)
        except ValueError as e:
            errors.append(str(e))
            continue
        sizes = {"dx": dx, "dy": dy, "dz": dz}
        by_part[part] = sizes
        print(f"{name}: part={part} dx={dx:.2f} dy={dy:.2f} dz={dz:.2f}")
        errors.extend(check_bands(part, sizes, path))

    expected_parts = set(STL_TO_PART.values())
    if set(by_part) == expected_parts:
        errors.extend(check_relations(by_part))
    elif by_part:
        missing = expected_parts - set(by_part)
        errors.append(f"missing STLs for parts: {sorted(missing)}")

    if errors:
        print("\nFAIL:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1

    print("OK: all STLs match export part mapping")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
