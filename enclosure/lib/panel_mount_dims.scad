include <mdf_panel.scad>

// Locked rear boss hole axes (aligned mm, same frame as official_assembly).
// X: RP-010429 rear horizontal pitch 70.71 mm → |x| = 35.355.
// Y/Z: mesh fit at this |x|; trim nudges for preview alignment only.

_panel_mount_hole_x = 35.355;
_panel_mount_y_half_base = 69.6260;
_panel_mount_z_base = -8.9600;
_panel_mount_boss_back_base = -9.46;

panel_mount_y_half_nudge = 0.35;
panel_mount_z_nudge = 0.12;

_panel_mount_hole_y_upper = _panel_mount_y_half_base + panel_mount_y_half_nudge;
_panel_mount_hole_y_lower = -_panel_mount_y_half_base - panel_mount_y_half_nudge;
_panel_mount_hole_z = _panel_mount_z_base + panel_mount_z_nudge;
_panel_mount_boss_back_z = _panel_mount_boss_back_base + panel_mount_z_nudge;

_panel_mount_ll = [-_panel_mount_hole_x, _panel_mount_hole_y_lower, _panel_mount_hole_z];
_panel_mount_lr = [_panel_mount_hole_x, _panel_mount_hole_y_lower, _panel_mount_hole_z];
_panel_mount_ul = [-_panel_mount_hole_x, _panel_mount_hole_y_upper, _panel_mount_hole_z];
_panel_mount_ur = [_panel_mount_hole_x, _panel_mount_hole_y_upper, _panel_mount_hole_z];
