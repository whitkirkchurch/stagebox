include <../lib/mdf_panel.scad>
include <../lib/fasteners.scad>
include <../lib/geometry.scad>

back_box_corner_pad = stagebox_mdf_lug_pad;

module _back_box_corner_pad_2d(
    sign_x,
    sign_y,
    half_w_neg,
    half_w_pos,
    half_h,
    cx,
    outer_w,
    outer_h,
    outer_r,
    block = back_box_corner_pad
) {
    x_lo = sign_x > 0 ? half_w_pos - block : -half_w_neg;
    y_lo = sign_y > 0 ? half_h - block : -half_h;

    intersection() {
        translate([x_lo, y_lo])
            square([block, block]);
        rounded_rect_2d(outer_w, outer_h, outer_r, cx);
    }
}

module _back_box_corner_pad_screw(
    sign_x,
    sign_y,
    half_w_neg,
    half_w_pos,
    half_h,
    z_rear,
    z_mdf,
    block = back_box_corner_pad
) {
    xc = sign_x > 0 ? half_w_pos - block / 2 : -half_w_neg + block / 2;
    yc = sign_y > 0 ? half_h - block / 2 : -half_h + block / 2;
    stagebox_mdf_lug_screw_cut(xc, yc, z_rear, z_mdf);
}

module back_box_corner_mdf_screw_cutters(
    half_w_neg,
    half_w_pos,
    half_h,
    z_rear,
    z_mdf,
    block = back_box_corner_pad
) {
    for (sx = [-1, 1], sy = [-1, 1])
        _back_box_corner_pad_screw(
            sx,
            sy,
            half_w_neg,
            half_w_pos,
            half_h,
            z_rear,
            z_mdf,
            block
        );
}

// Thick corner pillars (12 mm lug) on top of the thin shell wall; screws cut here and in the shell.
module back_box_corner_pads(
    half_w_neg,
    half_w_pos,
    half_h,
    cx,
    outer_w,
    outer_h,
    outer_r,
    z_rear,
    z_front
) {
    h = z_front - z_rear;

    for (sx = [-1, 1], sy = [-1, 1])
        difference() {
            translate([0, 0, z_rear])
                linear_extrude(h)
                    _back_box_corner_pad_2d(
                        sx,
                        sy,
                        half_w_neg,
                        half_w_pos,
                        half_h,
                        cx,
                        outer_w,
                        outer_h,
                        outer_r
                    );
            _back_box_corner_pad_screw(
                sx,
                sy,
                half_w_neg,
                half_w_pos,
                half_h,
                z_rear,
                z_front
            );
        }
}
