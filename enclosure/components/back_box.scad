include <../lib/mdf_panel.scad>
include <../lib/geometry.scad>
include <mount_bands.scad>
include <../official/pi5_mount.scad>
include <enttec_usb_pro_mount.scad>
include <back_box_corner_fixings.scad>

// Rear shell — open at MDF back (z = mdf_back_z), extends −Z.
back_box_plan_margin = 12;
back_box_depth_margin = 10;
back_box_print_axis_limit = 250;
back_box_wall = 2.5;
back_box_corner_radius = 5;
back_box_bottom_wall = back_box_wall;

function _back_box_mount_frame_x_extents() =
    let(
        b = _mount_frame_bounds(),
        cut = mdf_cutout_half_w(),
        over = stagebox_mdf_lug_cutout_overhang,
        pad = stagebox_mdf_lug_pad
    )
    [
        min(-b[0], -cut + over - pad),
        max(b[0], cut - over + pad)
    ];

function _back_box_packed_xmin() =
    min(
        -_official_outline_w / 2,
        _back_box_mount_frame_x_extents()[0],
        enttec_usb_pro_mount_x0()
    );

function _back_box_packed_xmax() =
    max(
        _official_outline_w / 2,
        _back_box_mount_frame_x_extents()[1],
        enttec_usb_pro_mount_x1()
    );

function _back_box_packed_ymin() =
    min(
        -_official_outline_h / 2,
        -_mount_frame_bounds()[1],
        enttec_usb_pro_mount_y0()
    );

function _back_box_packed_ymax() =
    max(
        _official_outline_h / 2,
        _mount_frame_bounds()[1],
        enttec_usb_pro_mount_y1()
    );

function _back_box_packed_z_min() =
    min(
        enttec_usb_pro_mount_z_bottom(),
        mount_frame_rear_z(),
        _official_zmin - _official_front_z + display_z_offset - _pi_mount_z_offset - 10
    );

function back_box_half_w_pos(margin = back_box_plan_margin) =
    _back_box_packed_xmax() + margin;

function back_box_half_w_neg(margin = back_box_plan_margin) =
    -_back_box_packed_xmin() + margin;

function back_box_half_h(margin = back_box_plan_margin) =
    max(-_back_box_packed_ymin(), _back_box_packed_ymax()) + margin;

function back_box_outer_w(margin = back_box_plan_margin) =
    back_box_half_w_neg(margin) + back_box_half_w_pos(margin);

function back_box_outer_h(margin = back_box_plan_margin) = 2 * back_box_half_h(margin);

function back_box_depth_for_packed() =
    mdf_back_z() - _back_box_packed_z_min() + back_box_depth_margin;

back_box_depth = back_box_depth_for_packed();

function _back_box_print_limit_assert_msg(axis, value) =
    str(
        "Back box ",
        axis,
        " ",
        value,
        " mm exceeds ",
        back_box_print_axis_limit,
        " mm print limit"
    );

module _back_box_assert_print_limits(outer_w, outer_h, depth) {
    assert(
        outer_w <= back_box_print_axis_limit,
        _back_box_print_limit_assert_msg("width", outer_w)
    );
    assert(
        outer_h <= back_box_print_axis_limit,
        _back_box_print_limit_assert_msg("height", outer_h)
    );
    assert(
        depth <= back_box_print_axis_limit,
        _back_box_print_limit_assert_msg("depth", depth)
    );
}

function back_box_profile_cx(margin = back_box_plan_margin) =
    (back_box_half_w_pos(margin) - back_box_half_w_neg(margin)) / 2;

// Vent grid: ±X walls, 8 top + 8 bottom per side, 8 mm inset on the Z run of each slot.
back_box_louver_inset = 8;
back_box_louver_count = 8;
back_box_louver_marker_x = back_box_wall + 12;
back_box_louver_marker_y = 1.75;
back_box_louver_pitch_y = 3.85;
back_box_louver_stack_y_extra_inset = 10;
// Louvers on ±X walls: cutter is a thin slab (long in Z, thin in Y, spans wall thickness in X).
// rotate([0, 0, θ]) at the wall tilts the slot in that wall's Y–Z face — diagonal vents whose
// long edges stay vertical (parallel to Z). Do not rotate about X here: that would rake the slot
// off vertical (tilted in depth), which is a different vent style than we want.
back_box_louver_rotate_z = 45;

// Bottom-centre cable notch at the MDF-open face (z = mdf_back_z).
back_box_cable_notch_d = 16;
back_box_cable_notch_block_x = 16;
back_box_cable_notch_block_y = 8;
back_box_cable_notch_block_z = 8;

back_box_rib_inward_base = 8;
back_box_rib_inward_top = 2;

function _back_box_rib_x_positions(half_w_neg, half_w_pos, wall = back_box_wall) =
    let(
        xmin = -half_w_neg + wall,
        xmax = half_w_pos - wall,
        span = xmax - xmin
    )
    [xmin + span / 3, xmin + 2 * span / 3];

function _back_box_vertical_rib_height(cavity_h) = cavity_h + back_box_bottom_wall - 0.2;

function _back_box_rib_y_positions(half_h, wall = back_box_wall) =
    let(
        ymin = -half_h + wall,
        ymax = half_h - wall,
        span = ymax - ymin
    )
    [ymin + span / 3, ymin + 2 * span / 3];

function _back_box_shell_dims(margin = back_box_plan_margin) = [
    back_box_half_w_neg(margin),
    back_box_half_w_pos(margin),
    back_box_half_h(margin),
    mdf_back_z() - back_box_depth,
    mdf_back_z()
];

module back_box_louver_cutter(sign_x, half_w_side, y, z_center, z_run) {
    translate([sign_x * (half_w_side - back_box_wall / 2), y, z_center])
        rotate([0, 0, -sign_x * back_box_louver_rotate_z])
            cube(
                [back_box_louver_marker_x, back_box_louver_marker_y, z_run],
                center = true
            );
}

module back_box_louver_cutter_column(sign_x, half_w_side, z_center, z_run, y_start, y_step) {
    for (i = [0 : back_box_louver_count - 1])
        back_box_louver_cutter(sign_x, half_w_side, y_start - i * y_step, z_center, z_run);
}

module back_box_louvers(margin = back_box_plan_margin) {
    d = _back_box_shell_dims(margin);
    half_w_neg = d[0];
    half_w_pos = d[1];
    outer_hh = d[2];
    z_rear = d[3];
    z_front = d[4];
    inset = back_box_louver_inset;
    pitch = back_box_louver_pitch_y;
    my = back_box_louver_marker_y;
    z_run_start = z_rear + inset;
    z_run_end = z_front - inset;
    z_run = z_run_end - z_run_start;
    z_center = (z_run_start + z_run_end) / 2;
    y_edge = inset + back_box_louver_stack_y_extra_inset;
    y_top_start = outer_hh - y_edge - my / 2;
    y_bot_start = -outer_hh + y_edge + my / 2;

    back_box_louver_cutter_column(-1, half_w_neg, z_center, z_run, y_top_start, pitch);
    back_box_louver_cutter_column(-1, half_w_neg, z_center, z_run, y_bot_start, -pitch);
    back_box_louver_cutter_column(1, half_w_pos, z_center, z_run, y_top_start, pitch);
    back_box_louver_cutter_column(1, half_w_pos, z_center, z_run, y_bot_start, -pitch);
}

module back_box_cable_notch(cx, half_h, z_mdf = mdf_back_z()) {
    r = back_box_cable_notch_d / 2;
    bx = back_box_cable_notch_block_x;
    by = back_box_cable_notch_block_y;
    bz = back_box_cable_notch_block_z;
    y_bot = -half_h;
    y_circle = y_bot + r;
    z_circle = z_mdf - r;
    eps = 0.2;

    cutter_w = max(bx, back_box_cable_notch_d) + 4;

    union() {
        translate([cx, y_circle, z_circle])
            rotate([90, 0, 0])
                cylinder(d = back_box_cable_notch_d, h = cutter_w, center = true);

        translate([cx - bx / 2, y_bot - eps, z_mdf - bz])
            cube([bx, by + eps, bz + eps]);
    }
}

module _back_box_wall_rib_buttress(
    x,
    half_h,
    z0,
    rib_h,
    wall,
    sign_y,
    inward_base,
    inward_top
) {
    t = wall;
    z1 = z0 + rib_h;
    bite = stagebox_csg_eps;
    y_face = sign_y > 0 ? half_h - t + bite : -half_h + t - bite;
    y_bot = sign_y > 0 ? y_face - inward_base : y_face + inward_base;
    y_top = sign_y > 0 ? y_face - inward_top : y_face + inward_top;

    polyhedron(
        points = [
            [x - t / 2, y_face, z0],
            [x + t / 2, y_face, z0],
            [x - t / 2, y_bot, z0],
            [x + t / 2, y_bot, z0],
            [x - t / 2, y_face, z1],
            [x + t / 2, y_face, z1],
            [x - t / 2, y_top, z1],
            [x + t / 2, y_top, z1]
        ],
        faces = [
            [0, 1, 3, 2],
            [4, 6, 7, 5],
            [0, 4, 5, 1],
            [2, 3, 7, 6],
            [0, 2, 6, 4],
            [1, 5, 7, 3]
        ]
    );
}

module _back_box_side_wall_rib_buttress(
    y,
    half_w_side,
    z0,
    rib_h,
    wall,
    sign_x,
    inward_base,
    inward_top
) {
    t = wall;
    z1 = z0 + rib_h;
    bite = stagebox_csg_eps;
    x_face = sign_x < 0 ? -half_w_side + t - bite : half_w_side - t + bite;
    x_bot = sign_x < 0 ? x_face + inward_base : x_face - inward_base;
    x_top = sign_x < 0 ? x_face + inward_top : x_face - inward_top;

    polyhedron(
        points = [
            [x_face, y - t / 2, z0],
            [x_face, y + t / 2, z0],
            [x_bot, y - t / 2, z0],
            [x_bot, y + t / 2, z0],
            [x_face, y - t / 2, z1],
            [x_face, y + t / 2, z1],
            [x_top, y - t / 2, z1],
            [x_top, y + t / 2, z1]
        ],
        faces = [
            [0, 1, 3, 2],
            [4, 6, 7, 5],
            [0, 4, 5, 1],
            [2, 3, 7, 6],
            [0, 2, 6, 4],
            [1, 5, 7, 3]
        ]
    );
}

module back_box_top_bottom_ribs(half_w_neg, half_w_pos, half_h, z_rear, cavity_h) {
    z0 = z_rear;
    rib_h = _back_box_vertical_rib_height(cavity_h);
    t = back_box_wall;

    for (x = _back_box_rib_x_positions(half_w_neg, half_w_pos, t)) {
        _back_box_wall_rib_buttress(
            x,
            half_h,
            z0,
            rib_h,
            t,
            1,
            back_box_rib_inward_base,
            back_box_rib_inward_top
        );
        _back_box_wall_rib_buttress(
            x,
            half_h,
            z0,
            rib_h,
            t,
            -1,
            back_box_rib_inward_base,
            back_box_rib_inward_top
        );
    }
}

module back_box_side_ribs(half_w_neg, half_w_pos, half_h, z_rear, cavity_h) {
    z0 = z_rear;
    rib_h = _back_box_vertical_rib_height(cavity_h);
    t = back_box_wall;

    for (y = _back_box_rib_y_positions(half_h, t)) {
        _back_box_side_wall_rib_buttress(
            y,
            half_w_neg,
            z0,
            rib_h,
            t,
            -1,
            back_box_rib_inward_base,
            back_box_rib_inward_top
        );
        _back_box_side_wall_rib_buttress(
            y,
            half_w_pos,
            z0,
            rib_h,
            t,
            1,
            back_box_rib_inward_base,
            back_box_rib_inward_top
        );
    }
}

// Cavity floor grid: two X-aligned + two Y-aligned ribs at wall-rib ⅓ / ⅔ positions.
module back_box_floor_grid_ribs(half_w_neg, half_w_pos, half_h, z_rear) {
    t = back_box_wall;
    eps = stagebox_csg_eps;
    z0 = z_rear - eps;
    rib_h = back_box_bottom_wall + t + 2 * eps;
    xmin = -half_w_neg + t;
    xmax = half_w_pos - t;
    ymin = -half_h + t;
    ymax = half_h - t;
    // Full span to inner wall faces so floor grid meets vertical wall ribs (same ⅓ / ⅔ lines).
    bite = stagebox_csg_eps;
    y_lo = ymin - bite;
    y_hi = ymax + bite;
    x_lo = xmin - bite;
    x_hi = xmax + bite;

    translate([0, 0, z0])
        linear_extrude(rib_h)
            union() {
                for (x = _back_box_rib_x_positions(half_w_neg, half_w_pos, t))
                    translate([x, (y_lo + y_hi) / 2])
                        square([t, y_hi - y_lo], center = true);
                for (y = _back_box_rib_y_positions(half_h, t))
                    translate([(x_lo + x_hi) / 2, y])
                        square([x_hi - x_lo, t], center = true);
            }
}

module back_box_preview(margin = back_box_plan_margin) {
    half_w_neg = back_box_half_w_neg(margin);
    half_w_pos = back_box_half_w_pos(margin);
    half_h = back_box_half_h(margin);
    cx = back_box_profile_cx(margin);

    outer_w = half_w_neg + half_w_pos;
    outer_h = 2 * half_h;
    outer_r = back_box_corner_radius;
    inner_r = max(1, outer_r - back_box_wall);

    inner_w = outer_w - 2 * back_box_wall;
    inner_h = outer_h - 2 * back_box_wall;

    z_front = mdf_back_z();
    z_rear = z_front - back_box_depth;
    cavity_h = back_box_depth - back_box_bottom_wall + 0.2;

    assert(outer_w >= 2 * outer_r && outer_h >= 2 * outer_r);
    assert(inner_w >= 2 * inner_r && inner_h >= 2 * inner_r);
    assert(back_box_depth > back_box_bottom_wall + back_box_wall);

    _back_box_assert_print_limits(outer_w, outer_h, back_box_depth);

    color(stagebox_hardware_color)
        union() {
            difference() {
                translate([0, 0, z_rear])
                    linear_extrude(back_box_depth)
                        rounded_rect_2d(outer_w, outer_h, outer_r, cx);

                translate([0, 0, z_rear + back_box_bottom_wall - 0.1])
                    linear_extrude(cavity_h)
                        rounded_rect_2d(inner_w, inner_h, inner_r, cx);

                back_box_louvers(margin);
                back_box_cable_notch(cx, half_h, z_front);
                back_box_corner_mdf_screw_cutters(
                    half_w_neg,
                    half_w_pos,
                    half_h,
                    z_rear,
                    z_front
                );
            }

            back_box_top_bottom_ribs(half_w_neg, half_w_pos, half_h, z_rear, cavity_h);
            back_box_side_ribs(half_w_neg, half_w_pos, half_h, z_rear, cavity_h);
            back_box_floor_grid_ribs(half_w_neg, half_w_pos, half_h, z_rear);

            back_box_corner_pads(
                half_w_neg,
                half_w_pos,
                half_h,
                cx,
                outer_w,
                outer_h,
                outer_r,
                z_rear,
                z_front
            );
        }
}
