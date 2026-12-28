// Pi 5 (RP-010083-CA) → Touch Display 2 standoffs, in display STEP coordinates.
// Canonical world-space pose for preview/enclosure; edit here or seed from --write-pi-mount.
// Regenerate from STEP (Kabsch only): python3 mesh_official.py --write-pi-mount

_pi_mount_z_offset_auto = 1.9781;
_pi_mount_z_offset_extra = 4.0;  // additional −Z clearance (mm)
_pi_mount_z_offset = _pi_mount_z_offset_auto + _pi_mount_z_offset_extra;

_pi5_mount_matrix = [
    [0, -1, 0, 27.325],
    [-1, 0, 0, 44.225],
    [0, 0, -1, -4.01812],
    [0, 0, 0, 1],
];
