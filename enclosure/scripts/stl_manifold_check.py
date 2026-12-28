#!/usr/bin/env python3
"""Count edges in an ASCII STL that are not shared by exactly two triangles.

Exits 1 if any input has bad_edges > 0, zero triangles, or is missing.
Only ASCII STL (vertex lines) — use OpenSCAD CGAL export for checked-in meshes.
"""
from collections import Counter, defaultdict
import sys
from pathlib import Path


def bad_edge_count(path: str) -> tuple[int, int, dict[int, int]]:
    tris = []
    tri = []
    with open(path) as f:
        for line in f:
            if line.strip().startswith("vertex"):
                p = tuple(round(float(x), 4) for x in line.split()[1:4])
                tri.append(p)
                if len(tri) == 3:
                    tris.append(tri)
                    tri = []
    edge_count = defaultdict(int)
    for vs in tris:
        for a, b in ((0, 1), (1, 2), (2, 0)):
            edge_count[tuple(sorted([vs[a], vs[b]]))] += 1
    incidence = Counter(c for c in edge_count.values() if c != 2)
    return len(tris), sum(incidence.values()), dict(incidence)


def main() -> None:
    if len(sys.argv) < 2:
        print("usage: stl_manifold_check.py <stl> [stl ...]", file=sys.stderr)
        sys.exit(2)

    failed = False
    for path in sys.argv[1:]:
        if not Path(path).is_file():
            print(f"{path}: file not found", file=sys.stderr)
            failed = True
            continue
        tris, bad, inc = bad_edge_count(path)
        print(f"{path}: tris={tris} bad_edges={bad} incidence={inc}")
        if tris == 0:
            print(f"{path}: no triangles (empty or binary STL?)", file=sys.stderr)
            failed = True
        if bad > 0:
            failed = True
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
