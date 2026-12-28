#!/usr/bin/env python3
"""Fetch official display / Pi 5 CAD and export preview STLs under official/.

Typical: ``--fetch``, then ``--display`` and/or ``--pi`` for the exports you need.
``--write-pi-mount`` optionally re-seeds pi5_mount.scad from STEP; preview uses checked-in pose.
"""

from __future__ import annotations

import argparse
import itertools
import sys
import zipfile
from pathlib import Path
from urllib.request import urlretrieve

import numpy as np

HERE = Path(__file__).resolve().parent
OFFICIAL = HERE / "official"

DISPLAY_STEP_URL = (
    "https://pip-assets.raspberrypi.com/categories/1083-raspberry-pi-touch-display-2/"
    "documents/RP-009154-DD-1-raspberry-pi-touch-display-2-step-7inch.step"
)
PI5_ZIP_URL = (
    "https://pip-assets.raspberrypi.com/categories/892-raspberry-pi-5/documents/"
    "RP-010083-CA-1-rpi-5%203D%20STEP%20-%20No%20Graphics%20small%20file.zip"
)

DISPLAY_STEP = OFFICIAL / ".reference-step-7inch.step"
DISPLAY_STL = OFFICIAL / "touch-display-2-7inch.stl"
PI5_ZIP = OFFICIAL / ".reference-pi5-step.zip"
PI5_STEP = OFFICIAL / "rpi-5b_no_graphics.step"
PI5_STL = OFFICIAL / "raspberry-pi-5.stl"
DISPLAY_SCAD = OFFICIAL / "official_display.scad"
PI5_MOUNT_SCAD = OFFICIAL / "pi5_mount.scad"

PI5_EXPORT_TOLERANCE = 0.15
PI5_EXPORT_ANGULAR = 0.15

# Optional decimation for OpenSCAD Manifold (--pi-decimate).
PI5_DECIMATE_TOLERANCE = 3.5
PI5_DECIMATE_FACES = 25_000


def _kabsch(a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    ac, bc = a.mean(0), b.mean(0)
    p, d = a - ac, b - bc
    h = p.T @ d
    u, _, vt = np.linalg.svd(h)
    r = vt.T @ u.T
    if np.linalg.det(r) < 0:
        vt[-1, :] *= -1
        r = vt.T @ u.T
    t = bc - r @ ac
    return r, t


def pi_mount_holes() -> np.ndarray:
    return np.array(
        [
            [3.5, 2.825, 1.306],
            [61.5, 2.825, 1.306],
            [3.5, 51.825, 1.306],
            [61.5, 51.825, 1.306],
        ]
    )


def display_standoffs_from_step(step_path: Path) -> np.ndarray:
    import cadquery as cq

    disp = cq.importers.importStep(str(step_path))
    verts = [v.toTuple() for v in disp.val().Vertices()]
    # Boss bottom vertices (z ≈ -9.9) give XY; mating face toward Pi is z ≈ -5.3…-6.0.
    foot = [p for p in verts if -10.5 < p[2] < -9.3]
    if len(foot) < 4:
        raise RuntimeError("Could not find standoff vertices on display STEP")

    x_neg = float(np.mean([p[0] for p in foot if p[0] < 0]))
    x_pos = float(np.mean([p[0] for p in foot if p[0] > 0]))
    y_lo, y_hi = min(p[1] for p in foot), max(p[1] for p in foot)
    x_half = (x_pos - x_neg) / 2
    y_c = (y_lo + y_hi) / 2
    y_half = (y_hi - y_lo) / 2

    mating = [p for p in verts if -7.0 < p[2] < -5.0]
    # Top of standoff boss (Pi sits on this face), not mid-boss median.
    z = float(max(p[2] for p in mating)) if mating else -5.324

    return np.array(
        [
            [-x_half, y_c - y_half, z],
            [x_half, y_c - y_half, z],
            [-x_half, y_c + y_half, z],
            [x_half, y_c + y_half, z],
        ]
    )


def _rt_to_4x4(r: np.ndarray, t: np.ndarray) -> np.ndarray:
    m = np.eye(4)
    m[:3, :3] = r
    m[:3, 3] = t
    return m


def _spin_180_about_z(center: np.ndarray) -> np.ndarray:
    rz = np.diag([-1.0, -1.0, 1.0])
    spin = np.eye(4)
    spin[:3, :3] = rz
    spin[:3, 3] = center - rz @ center
    return spin


def _spin_180_about_x(center: np.ndarray) -> np.ndarray:
    rx = np.diag([1.0, -1.0, -1.0])
    spin = np.eye(4)
    spin[:3, :3] = rx
    spin[:3, 3] = center - rx @ center
    return spin


def _canonicalize_pi_mount_orientation(m: np.ndarray, center: np.ndarray) -> np.ndarray:
    """Coplanar Kabsch fits can flip ±Z; canonical pose has Pi +Z toward display −Z."""
    if m[2, 2] > 0.0:
        m = _spin_180_about_x(center) @ m
    return m


def compute_pi5_mount_matrix(display_step: Path) -> np.ndarray:
    """Kabsch Pi standoff holes onto display standoffs; fixed 180° Z spin at standoff centre.

    Only for optional ``--write-pi-mount``. Preview/enclosure use ``pi5_mount.scad`` as canonical
    world-space pose; edit that file directly for GPIO/USB facing.
    """
    pi = pi_mount_holes()
    disp = display_standoffs_from_step(display_step)
    candidates: list[tuple[float, tuple[int, ...], np.ndarray]] = []
    align_tol_mm = 0.5

    for perm in itertools.permutations(range(4)):
        r, t = _kabsch(pi[list(perm)], disp)
        m = _rt_to_4x4(r, t)
        errs = [
            np.linalg.norm((m @ np.append(pi[i], 1.0))[:3] - disp[perm.index(i)])
            for i in range(4)
        ]
        max_err = max(errs)
        if max_err > align_tol_mm:
            continue
        candidates.append((max_err, perm, m))

    if not candidates:
        raise RuntimeError(
            f"No Pi orientation aligns all four standoffs within {align_tol_mm} mm"
        )

    center = disp.mean(axis=0)
    spin_z = _spin_180_about_z(center)
    scored: list[tuple[float, tuple[int, ...], np.ndarray]] = []
    for max_err, perm, m0 in candidates:
        m = _canonicalize_pi_mount_orientation(spin_z @ m0, center)
        scored.append((max_err, perm, m))
    scored.sort(key=lambda c: (c[0], c[1], c[2][2, 2]))
    max_err, _perm, m = scored[0]
    if max_err > 0.001:
        print(f"note: mount alignment max error {max_err:.4f} mm", file=sys.stderr)
    return m


def compute_pi_mount_z_offset(display_step: Path, m: np.ndarray, clearance: float = 0.35) -> float:
    """Shift Pi −Z (rearward) so mesh clears standoff collar above the mating plane."""
    import cadquery as cq

    if not PI5_STEP.is_file():
        return 2.0

    pi = cq.importers.importStep(str(PI5_STEP))
    bb = pi.val().BoundingBox()
    corners = [
        np.array([bb.xmin, bb.ymin, bb.zmin]),
        np.array([bb.xmax, bb.ymin, bb.zmin]),
        np.array([bb.xmin, bb.ymax, bb.zmin]),
        np.array([bb.xmax, bb.ymax, bb.zmin]),
    ]
    pi_z_toward_display = max((m @ np.append(p, 1.0))[2] for p in corners)

    disp = cq.importers.importStep(str(display_step))
    verts = [v.toTuple() for v in disp.val().Vertices()]
    standoffs = display_standoffs_from_step(display_step)
    collar_z = max(
        p[2]
        for p in verts
        for s in standoffs
        if abs(p[0] - s[0]) < 8 and abs(p[1] - s[1]) < 8 and -10 < p[2] < 0
    )
    return float(max(0.0, pi_z_toward_display - collar_z + clearance))


def _read_pi_mount_z_extra() -> float:
    import re

    if not PI5_MOUNT_SCAD.is_file():
        return 6.0
    text = PI5_MOUNT_SCAD.read_text()
    match = re.search(r"_pi_mount_z_offset_extra\s*=\s*([0-9.+-]+)", text)
    return float(match.group(1)) if match else 6.0


def write_pi5_mount_scad(m: np.ndarray, z_offset: float) -> None:
    z_extra = _read_pi_mount_z_extra()
    lines = [
        "// Pi 5 (RP-010083-CA) → Touch Display 2 standoffs, in display STEP coordinates.",
        "// Canonical world-space pose for preview/enclosure; edit here or seed from --write-pi-mount.",
        "// Regenerate from STEP (Kabsch only): python3 mesh_official.py --write-pi-mount",
        "",
        f"_pi_mount_z_offset_auto = {z_offset:.4f};",
        f"_pi_mount_z_offset_extra = {z_extra:.4f};  // additional −Z clearance (mm)",
        "_pi_mount_z_offset = _pi_mount_z_offset_auto + _pi_mount_z_offset_extra;",
        "",
        "_pi5_mount_matrix = [",
        f"    [{m[0,0]:.6g}, {m[0,1]:.6g}, {m[0,2]:.6g}, {m[0,3]:.6g}],",
        f"    [{m[1,0]:.6g}, {m[1,1]:.6g}, {m[1,2]:.6g}, {m[1,3]:.6g}],",
        f"    [{m[2,0]:.6g}, {m[2,1]:.6g}, {m[2,2]:.6g}, {m[2,3]:.6g}],",
        "    [0, 0, 0, 1],",
        "];",
        "",
    ]
    PI5_MOUNT_SCAD.write_text("\n".join(lines))


# Must match screen_aperture_oversize in lib/screen_aperture.scad (mm added to outline W and H).
MDF_CUTOUT_OVERSIZE = 4.0


def _display_bbox_align_offset(step_path: Path) -> np.ndarray:
    """Same Y/Z shift as official_assembly.scad (bbox centre Y, front face Z)."""
    import cadquery as cq

    disp = cq.importers.importStep(str(step_path))
    bb = disp.val().BoundingBox()
    cy = (bb.ymin + bb.ymax) / 2
    fz = bb.zmax
    return np.array([0.0, cy, fz])


def _display_verts_aligned(step_path: Path) -> np.ndarray:
    import cadquery as cq

    disp = cq.importers.importStep(str(step_path))
    verts = np.array([v.toTuple() for v in disp.val().Vertices()])
    return verts - _display_bbox_align_offset(step_path)


def bezel_shoulder_z_aligned(step_path: Path) -> float:
    """Max aligned Z on housing behind the glass."""
    aligned = _display_verts_aligned(step_path)
    behind = aligned[aligned[:, 2] < -0.05]
    if len(behind) == 0:
        raise RuntimeError("Could not find bezel shoulder vertices on display STEP")
    return float(behind[:, 2].max())


def bezel_mdf_overlap_z_min(step_path: Path, cutout_oversize: float = MDF_CUTOUT_OVERSIZE) -> float:
    """Min aligned Z in the bezel band that would overlap an MDF flange (outline + cutout oversize)."""
    aligned = _display_verts_aligned(step_path)
    hx_o = (aligned[:, 0].max() - aligned[:, 0].min()) / 2
    hy_o = (aligned[:, 1].max() - aligned[:, 1].min()) / 2
    # MDF flange band: between display outline (hx_o) and rectangular cutout (outline + cutout_oversize).
    hx_i = hx_o - cutout_oversize / 2
    hy_i = hy_o - cutout_oversize / 2
    x, y = aligned[:, 0], aligned[:, 1]
    in_outline = (np.abs(x) <= hx_o) & (np.abs(y) <= hy_o)
    outside_aperture = (np.abs(x) > hx_i) | (np.abs(y) > hy_i)
    overlap = in_outline & outside_aperture & (aligned[:, 2] < 0)
    if not overlap.any():
        behind = in_outline & (aligned[:, 2] < 0)
        return float(aligned[behind, 2].min()) if behind.any() else 0.0
    return float(aligned[overlap, 2].min())


def write_display_bbox_scad(bb, shoulder_z: float, overlap_z_min: float) -> None:
    content = DISPLAY_SCAD.read_text()
    # Only replace bbox block if present — keep module as-is
    import re

    block = (
        f"_official_xmin = {bb.xmin:.2f};\n"
        f"_official_xmax = {bb.xmax:.2f};\n"
        f"_official_ymin = {bb.ymin:.2f};\n"
        f"_official_ymax = {bb.ymax:.2f};\n"
        f"_official_zmin = {bb.zmin:.2f};\n"
        f"_official_zmax = {bb.zmax:.2f};"
    )
    new = re.sub(
        r"_official_xmin = .*?\n_official_zmax = .*?;",
        block,
        content,
        count=1,
        flags=re.DOTALL,
    )
    new = re.sub(
        r"_bezel_shoulder_z = [0-9.+-]+;",
        f"_bezel_shoulder_z = {shoulder_z:.4f};",
        new,
        count=1,
    )
    new = re.sub(
        r"_bezel_mdf_overlap_z_min = [0-9.+-]+;",
        f"_bezel_mdf_overlap_z_min = {overlap_z_min:.4f};",
        new,
        count=1,
    )
    DISPLAY_SCAD.write_text(new)


def export_pi_stl(pi_assy, out_path: Path) -> None:
    import cadquery as cq

    cq.exporters.export(
        pi_assy,
        str(out_path),
        tolerance=PI5_EXPORT_TOLERANCE,
        angularTolerance=PI5_EXPORT_ANGULAR,
    )
    size_mb = out_path.stat().st_size / 1e6
    print(f"Wrote {out_path} (full quality, {size_mb:.1f} MB)")


def export_pi_stl_decimated(pi_assy, out_path: Path, target_faces: int) -> None:
    """Coarse tessellation, repair, and decimation for OpenSCAD Manifold."""
    import tempfile

    import cadquery as cq
    import trimesh
    from fast_simplification import simplify

    with tempfile.NamedTemporaryFile(suffix=".stl", delete=False) as tmp:
        rough = Path(tmp.name)
    try:
        cq.exporters.export(
            pi_assy,
            str(rough),
            tolerance=PI5_DECIMATE_TOLERANCE,
            angularTolerance=0.35,
        )
        mesh = trimesh.load(rough, force="mesh")
        if isinstance(mesh, trimesh.Scene):
            mesh = trimesh.util.concatenate(tuple(mesh.geometry.values()))

        mesh.merge_vertices(merge_tex=True, merge_norm=True)
        mesh.update_faces(mesh.unique_faces())
        mesh.remove_unreferenced_vertices()
        trimesh.repair.fix_normals(mesh)
        trimesh.repair.fill_holes(mesh)

        faces_before = len(mesh.faces)
        while len(mesh.faces) > target_faces:
            goal = max(target_faces, int(len(mesh.faces) * 0.55))
            verts, faces = simplify(mesh.vertices, mesh.faces, target_count=goal)
            mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
            mesh.merge_vertices()
            if len(mesh.faces) >= faces_before:
                break
            faces_before = len(mesh.faces)
        trimesh.repair.fix_normals(mesh)

        if not mesh.is_watertight:
            print(
                "warning: Pi mesh still not watertight after repair; "
                "OpenSCAD may warn — try lowering --pi-faces",
                file=sys.stderr,
            )

        mesh.export(out_path)
        size_mb = out_path.stat().st_size / 1e6
        print(
            f"Wrote {out_path} ({len(mesh.faces)} faces, {size_mb:.1f} MB, "
            f"was {faces_before} faces before decimation)"
        )
    finally:
        rough.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Official Touch Display 2 / Pi 5 STEP → STL and display alignment SCAD."
    )
    parser.add_argument(
        "--fetch",
        action="store_true",
        help="Download display / Pi STEP into official/ if missing",
    )
    parser.add_argument(
        "--display",
        action="store_true",
        help="Export display STL and update official_display.scad",
    )
    parser.add_argument(
        "--pi",
        action="store_true",
        help="Export Pi 5 STL (see --pi-decimate)",
    )
    parser.add_argument(
        "--write-pi-mount",
        action="store_true",
        help="Overwrite official/pi5_mount.scad from STEP (Kabsch + fixed 180° Z; no GPIO/USB guess)",
    )
    parser.add_argument(
        "--pi-decimate",
        action="store_true",
        help="Export a decimated Pi STL for OpenSCAD Manifold (default: full quality)",
    )
    parser.add_argument(
        "--pi-faces",
        type=int,
        default=PI5_DECIMATE_FACES,
        help="With --pi-decimate: target triangle count",
    )
    args = parser.parse_args()

    if args.pi_decimate and not args.pi:
        parser.error("--pi-decimate requires --pi")

    wants_work = args.fetch or args.write_pi_mount or args.display or args.pi
    if not wants_work:
        parser.error(
            "specify at least one of --fetch, --display, --pi, --write-pi-mount"
        )

    try:
        import cadquery as cq
    except ImportError:
        print("Install cadquery: python3 -m pip install cadquery", file=sys.stderr)
        return 1

    if args.fetch:
        OFFICIAL.mkdir(parents=True, exist_ok=True)
        if not DISPLAY_STEP.is_file():
            print("Fetching display STEP…", file=sys.stderr)
            urlretrieve(DISPLAY_STEP_URL, DISPLAY_STEP)
        if not PI5_STEP.is_file():
            print("Fetching Pi 5 STEP zip…", file=sys.stderr)
            urlretrieve(PI5_ZIP_URL, PI5_ZIP)
            with zipfile.ZipFile(PI5_ZIP) as zf:
                zf.extract("rpi-5b_no_graphics.step", OFFICIAL)

    if args.write_pi_mount:
        if not DISPLAY_STEP.is_file():
            print(f"Missing {DISPLAY_STEP}", file=sys.stderr)
            return 1
        m = compute_pi5_mount_matrix(DISPLAY_STEP)
        z_off = compute_pi_mount_z_offset(DISPLAY_STEP, m)
        write_pi5_mount_scad(m, z_off)
        print(f"Updated {PI5_MOUNT_SCAD} (z offset {z_off:.2f} mm)")
        return 0

    if args.display:
        if not DISPLAY_STEP.is_file():
            print(f"Missing {DISPLAY_STEP}", file=sys.stderr)
            return 1
        disp = cq.importers.importStep(str(DISPLAY_STEP))
        cq.exporters.export(disp, str(DISPLAY_STL), tolerance=0.1, angularTolerance=0.1)
        bb = disp.val().BoundingBox()
        shoulder = bezel_shoulder_z_aligned(DISPLAY_STEP)
        overlap_z = bezel_mdf_overlap_z_min(DISPLAY_STEP)
        write_display_bbox_scad(bb, shoulder, overlap_z)
        print(
            f"Wrote {DISPLAY_STL} (shoulder z {shoulder:.4f}, "
            f"MDF overlap z_min {overlap_z:.4f} mm aligned)"
        )

    if args.pi:
        if not PI5_STEP.is_file():
            print(f"Missing {PI5_STEP} (use --fetch)", file=sys.stderr)
            return 1
        pi = cq.importers.importStep(str(PI5_STEP))
        if args.pi_decimate:
            try:
                import trimesh  # noqa: F401
                from fast_simplification import simplify  # noqa: F401
            except ImportError:
                print(
                    "For --pi-decimate: python3 -m pip install trimesh fast-simplification",
                    file=sys.stderr,
                )
                return 1
            export_pi_stl_decimated(pi, PI5_STL, target_faces=args.pi_faces)
        else:
            export_pi_stl(pi, PI5_STL)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
