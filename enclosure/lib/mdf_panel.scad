include <../official/official_display.scad>
include <screen_aperture.scad>

// MDF front panel — aligned coords: display glass at z = 0, centred on origin.
mdf_thickness = 18;
mdf_margin = 70;
mdf_front_z = 0;

// Preview only: backdrop pad beyond back-box envelope (preview.scad uses back_box_plan_margin).
mdf_preview_backdrop_pad = 12;

bezel_to_mdf_gap = 0.5;
display_z_offset = mdf_front_z + bezel_to_mdf_gap - _bezel_mdf_overlap_z_min;

// Bezel trim / cutout sizes: screen_aperture.scad (bezel_outer_w(), screen_aperture_w(), etc.).

mdf_color = [0.12, 0.12, 0.13];
stagebox_hardware_color = [0.35, 0.38, 0.42];

function mdf_panel_w(margin = mdf_margin) = _official_outline_w + 2 * margin;
function mdf_panel_h(margin = mdf_margin) = _official_outline_h + 2 * margin;
function mdf_half_w(margin = mdf_margin) = mdf_panel_w(margin) / 2;
function mdf_half_h(margin = mdf_margin) = mdf_panel_h(margin) / 2;
function mdf_back_z(thickness = mdf_thickness, front_z = mdf_front_z) = front_z - thickness;

// Preview backdrop: thin MDF slab (mdf_thickness). +pad on model X and Y → world X and Z
// when preview uses assembly_rotation = [90, 0, 0].
module mdf_backdrop_preview(
    half_w_neg,
    half_w_pos,
    half_h,
    cx,
    pad = mdf_preview_backdrop_pad,
    thickness = mdf_thickness,
    front_z = mdf_front_z
) {
    w = half_w_neg + half_w_pos + 2 * pad;
    h = 2 * half_h + 2 * pad;
    z_center = front_z - thickness / 2;
    aw = screen_aperture_w();
    ah = screen_aperture_h();

    color(mdf_color)
        difference() {
            translate([cx, 0, z_center])
                cube([w, h, thickness], center = true);
            translate([0, 0, z_center])
                cube([aw, ah, thickness + 0.4], center = true);
        }
}
