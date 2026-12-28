include <../lib/mdf_panel.scad>
include <../lib/geometry.scad>

mdf_cutout_template_thickness = 1.2;

// Outer profile matches the printed bezel for alignment; centre hole = MDF display cutout.
module mdf_cutout_template_preview() {
    ow = bezel_outer_w();
    oh = bezel_outer_h();
    aw = screen_aperture_w();
    ah = screen_aperture_h();
    r_out = bezel_outer_corner_r;
    t = mdf_cutout_template_thickness;

    assert(ow >= 2 * r_out && oh >= 2 * r_out, "template outer too small for corner radius");
    assert(aw < ow && ah < oh, "aperture must fit inside bezel outer");

    difference() {
        linear_extrude(t)
            rounded_rect_2d(ow, oh, r_out);
        translate([0, 0, -0.01])
            linear_extrude(t + 0.02)
                square([aw, ah], center = true);
    }
}
