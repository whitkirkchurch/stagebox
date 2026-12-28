include <../lib/mdf_panel.scad>
include <../lib/panel_mount_dims.scad>
include <../lib/fasteners.scad>

mount_frame_rail = 4;
mount_frame_thickness = 5;
mount_frame_hull_anchor_x = 2;
// How far the hull anchor bites into the frame from the outer bar face at ±ox (rest sticks out).
mount_frame_hull_face_overlap = 1;
mount_lug_hull_anchor_x = 2;

function mount_frame_front_z() = _panel_mount_boss_back_z + display_z_offset;

function mount_frame_rear_z() = mount_frame_front_z() - mount_frame_thickness;

function _mount_frame_bounds() =
    let(
        hx = max(abs(_panel_mount_ll[0]), abs(_panel_mount_lr[0])),
        hy = max(abs(_panel_mount_ll[1]), abs(_panel_mount_ul[1])),
        r = mount_frame_rail
    )
    [hx + r, hy + r, hx - r, hy - r];

module _mount_frame_rails(z_rear, frame_h, ox, oy, ix, iy) {
    translate([-ox, iy, z_rear])
        cube([2 * ox, oy - iy, frame_h]);
    translate([-ox, -oy, z_rear])
        cube([2 * ox, oy - iy, frame_h]);
    translate([-ox, -iy, z_rear])
        cube([ox - ix, 2 * iy, frame_h]);
    translate([ix, -iy, z_rear])
        cube([ox - ix, 2 * iy, frame_h]);
}

module _mount_mdf_edge_pad(sign_x, y_bar_min, y_bar_max) {
    z_mdf = mdf_back_z();
    pad_x = stagebox_mdf_lug_pad;
    over = stagebox_mdf_lug_cutout_overhang;
    cut_x = mdf_cutout_half_w();
    y_w = y_bar_max - y_bar_min;
    pad_h = screen_support_plate_depth;
    z0 = z_mdf - pad_h;

    if (sign_x > 0)
        translate([cut_x - over, y_bar_min, z0])
            cube([pad_x, y_w, pad_h]);
    else
        translate([-cut_x + over - pad_x, y_bar_min, z0])
            cube([pad_x, y_w, pad_h]);
}

module _mount_frame_to_mdf_hull(sign_x, y_bar_min, y_bar_max, ox, z_rear, frame_h) {
    z_mdf = mdf_back_z();
    over = stagebox_mdf_lug_cutout_overhang;
    cut_x = mdf_cutout_half_w();
    bite = mount_frame_hull_anchor_x;
    y_w = y_bar_max - y_bar_min;
    pad_h = screen_support_plate_depth;
    z_pad = z_mdf - pad_h;

    lug_bite = mount_lug_hull_anchor_x;

    lap = min(mount_frame_hull_face_overlap, bite - 0.1);

    if (sign_x > 0) {
        hull() {
            translate([ox - lap, y_bar_min, z_rear])
                cube([bite, y_w, frame_h]);
            translate([cut_x - over, y_bar_min, z_pad])
                cube([lug_bite, y_w, pad_h]);
        }
    } else {
        hull() {
            translate([-ox - bite + lap, y_bar_min, z_rear])
                cube([bite, y_w, frame_h]);
            translate([-cut_x + over - lug_bite, y_bar_min, z_pad])
                cube([lug_bite, y_w, pad_h]);
        }
    }
}

module _mount_frame_to_mdf_hulls(ox, oy, ix, iy, z_rear, frame_h) {
    _mount_frame_to_mdf_hull(1, iy, oy, ox, z_rear, frame_h);
    _mount_frame_to_mdf_hull(-1, iy, oy, ox, z_rear, frame_h);
    _mount_frame_to_mdf_hull(1, -oy, -iy, ox, z_rear, frame_h);
    _mount_frame_to_mdf_hull(-1, -oy, -iy, ox, z_rear, frame_h);
}

function _mdf_lug_center_x(sign_x) =
    let(
        pad_x = stagebox_mdf_lug_pad,
        over = stagebox_mdf_lug_cutout_overhang,
        cut_x = mdf_cutout_half_w()
    )
    sign_x > 0
        ? cut_x - over + pad_x / 2
        : -cut_x + over - pad_x / 2;

module _mdf_lug_screw_bore(sign_x, y_bar_min, y_bar_max) {
    z_mdf = mdf_back_z();
    pad = screen_support_plate_depth;
    xc = _mdf_lug_center_x(sign_x);
    yc = (y_bar_min + y_bar_max) / 2;
    stagebox_mdf_lug_screw_cut(xc, yc, z_mdf - pad, z_mdf);
}

module _mount_mdf_edge_pads(oy, iy) {
    _mount_mdf_edge_pad(1, iy, oy);
    _mount_mdf_edge_pad(-1, iy, oy);
    _mount_mdf_edge_pad(1, -oy, -iy);
    _mount_mdf_edge_pad(-1, -oy, -iy);
}

module _mount_mdf_lug_screw_holes(oy, iy) {
    _mdf_lug_screw_bore(1, iy, oy);
    _mdf_lug_screw_bore(-1, iy, oy);
    _mdf_lug_screw_bore(1, -oy, -iy);
    _mdf_lug_screw_bore(-1, -oy, -iy);
}

module _m25_hole_pocket(z_rear, frame_h) {
    z0 = z_rear - stagebox_csg_eps;
    h = frame_h + 2 * stagebox_csg_eps;
    translate([0, 0, z0])
        cylinder(d = m25_hole_d, h = h);
    translate([0, 0, z0])
        cylinder(d = m25_cbore_d, h = m25_cbore_depth + stagebox_csg_eps);
}

module mount_frame_preview() {
    b = _mount_frame_bounds();
    ox = b[0];
    oy = b[1];
    ix = b[2];
    iy = b[3];
    z_rear = mount_frame_rear_z();
    frame_h = mount_frame_thickness;

    assert(ix > 0 && iy > 0, "mount_frame_rail too large for boss span");
    assert(m25_cbore_depth <= frame_h, "counterbore deeper than frame");

    holes = [_panel_mount_ll, _panel_mount_lr, _panel_mount_ul, _panel_mount_ur];

    union() {
        color(stagebox_hardware_color)
            difference() {
                union() {
                    _mount_frame_rails(z_rear, frame_h, ox, oy, ix, iy);
                    _mount_frame_to_mdf_hulls(ox, oy, ix, iy, z_rear, frame_h);
                }
                for (h = holes)
                    translate([h[0], h[1], 0])
                        _m25_hole_pocket(z_rear, frame_h);
            }
        color(stagebox_hardware_color)
            difference() {
                _mount_mdf_edge_pads(oy, iy);
                _mount_mdf_lug_screw_holes(oy, iy);
            }
    }
}
