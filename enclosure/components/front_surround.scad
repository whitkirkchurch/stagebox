include <../lib/mdf_panel.scad>
include <../lib/geometry.scad>

// Printed trim on MDF front: outer ring (rounded), through opening (rounded), shallow square recess for glass.
module front_surround_preview() {
    ow = bezel_outer_w();
    oh = bezel_outer_h();
    tw = bezel_through_w();
    th = bezel_through_h();
    aw = screen_aperture_w();
    ah = screen_aperture_h();

    assert(
        ow >= 2 * bezel_outer_corner_r && oh >= 2 * bezel_outer_corner_r,
        "bezel outer too small for corner radius"
    );
    assert(
        tw >= 2 * bezel_inner_corner_r && th >= 2 * bezel_inner_corner_r,
        "bezel through opening too small for corner radius"
    );
    assert(ow > aw && oh > ah, "aperture must fit inside bezel outer");
    assert(tw <= aw && th <= ah, "through opening must not exceed shared aperture");

    color(stagebox_hardware_color)
        translate([0, 0, mdf_front_z])
            difference() {
                linear_extrude(bezel_depth)
                    rounded_rect_2d(ow, oh, bezel_outer_corner_r);
                translate([0, 0, -0.01])
                    linear_extrude(bezel_depth + 0.02)
                        rounded_rect_2d(tw, th, bezel_inner_corner_r);
                translate([0, 0, -0.01])
                    linear_extrude(bezel_screen_recess_depth + 0.01)
                        square([aw, ah], center = true);
            }
}
