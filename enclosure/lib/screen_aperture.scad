include <../official/official_display.scad>

// Display outline (STEP bbox) drives all of the below.
// screen_aperture_oversize: added to outline width and height (mm per axis, not per side).
// Keep equal to mesh_official.MDF_CUTOUT_OVERSIZE for display_z_offset regeneration.
// Bezel outer = outline + 2×exterior_overlap; through-hole = aperture − 2×screen_overlap (rounded).
screen_aperture_oversize = 4;
bezel_outer_corner_r = 8;
bezel_inner_corner_r = 5;

// Bezel trim ring (display outline is the reference).
bezel_exterior_overlap_per_side = 7;
// Inset of the through-opening from the aperture edge toward the display (per side).
bezel_screen_overlap_per_side = 8;
bezel_depth = 3;
bezel_screen_recess_depth = 1.5;

function screen_aperture_w() = _official_outline_w + screen_aperture_oversize;
function screen_aperture_h() = _official_outline_h + screen_aperture_oversize;

function bezel_outer_w() = _official_outline_w + 2 * bezel_exterior_overlap_per_side;
function bezel_outer_h() = _official_outline_h + 2 * bezel_exterior_overlap_per_side;

function bezel_through_w() =
    screen_aperture_w() - 2 * bezel_screen_overlap_per_side;
function bezel_through_h() =
    screen_aperture_h() - 2 * bezel_screen_overlap_per_side;

// Legacy names used by mount frame, Enttec placement, mesh_official.py.
function mdf_cutout_w() = screen_aperture_w();
function mdf_cutout_h() = screen_aperture_h();
function mdf_cutout_half_w() = screen_aperture_w() / 2;
function mdf_cutout_half_h() = screen_aperture_h() / 2;
