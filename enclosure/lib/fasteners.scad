include <mdf_panel.scad>

// Screw holes and CSG slack shared by printed parts.

stagebox_csg_eps = 0.05;
stagebox_screw_past_mdf = 4;

// MDF lug screws (countersunk): nominal thread, clearance on radius, head seat at MDF-side pad.
mdf_lug_screw_pad_depth = 3;
mdf_lug_screw_d = 3;
mdf_lug_screw_clearance_margin = 0.2;
mdf_lug_screw_head_d = 6;
mdf_lug_screw_bore_margin = 1;
mdf_lug_screw_csink_angle = 90;

function mdf_lug_screw_hole_d() = mdf_lug_screw_d + 2 * mdf_lug_screw_clearance_margin;
function mdf_lug_screw_bore_d() = mdf_lug_screw_head_d + 2 * mdf_lug_screw_bore_margin;

function mdf_lug_screw_csink_depth() =
    let(
        r_head = mdf_lug_screw_head_d / 2,
        r_hole = mdf_lug_screw_hole_d() / 2,
        half_angle = mdf_lug_screw_csink_angle / 2
    )
    (r_head - r_hole) / tan(half_angle);

// MDF-facing printed plate / lug thickness (−Z from MDF back to cavity-side screw seat).
enttec_mount_plate_depth = mdf_lug_screw_pad_depth;
// Screen mount MDF lug arms (frame rails stay mount_frame_thickness).
screen_support_plate_depth = mdf_lug_screw_pad_depth;

// z_parent_rear … z_mdf_face: printed parent; z_mdf_face = MDF back (cavity side).
// Pad (last mdf_lug_screw_pad_depth): countersink mouth = head_d, taper to hole_d toward MDF.
// Parent above pad: bore_d clearance only — step at the pad plane (not a single 8 mm cone).
module stagebox_mdf_lug_screw_cut(xc, yc, z_parent_rear, z_mdf_face) {
    eps = stagebox_csg_eps;
    pad = mdf_lug_screw_pad_depth;
    hole_d = mdf_lug_screw_hole_d();
    head_d = mdf_lug_screw_head_d;
    bore_d = mdf_lug_screw_bore_d();
    cone_h = mdf_lug_screw_csink_depth();
    parent_height = z_mdf_face - z_parent_rear;
    parent_above_pad = max(0, parent_height - pad);
    fn = max(64, $fn);

    assert(
        parent_height + eps >= pad,
        str("screw parent height ", parent_height, " mm < pad depth ", pad, " mm")
    );
    assert(
        cone_h <= pad + eps,
        str(
            "countersink depth ",
            cone_h,
            " mm exceeds pad ",
            pad,
            " mm (check head/hole/angle)"
        )
    );

    translate([xc, yc, z_parent_rear - eps])
        union() {
            cylinder(d = hole_d, h = parent_height + 2 * eps, $fn = fn);
            if (parent_above_pad > eps)
                cylinder(d = bore_d, h = parent_above_pad + 2 * eps, $fn = fn);
            translate([0, 0, parent_height - pad - eps])
                cylinder(d1 = head_d, d2 = hole_d, h = cone_h + 2 * eps, $fn = fn);
        }
}

// Square lug pad biting into MDF margin (mount frame + back-box corners).
stagebox_mdf_lug_pad = 12;
stagebox_mdf_lug_cutout_overhang = 2;

// Display rear boss holes (M2.5).
m25_hole_d = 2.75;
m25_cbore_d = 5;
m25_cbore_depth = 4;
