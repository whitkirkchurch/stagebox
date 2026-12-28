include <mount_bands.scad>
include <../lib/enttec_usb_pro.scad>

// Enttec DMX USB Pro — mount (70304). Unit footprint 58×80 mm on the plate top.
enttec_usb_pro_mount_rim = 2.5;
enttec_usb_pro_mount_plate_t = enttec_mount_plate_depth;

enttec_usb_pro_mount_corner = 5;
enttec_usb_pro_mount_corner_extra_h = 0.4;
enttec_usb_pro_mount_corner_h =
    enttec_usb_pro_height + enttec_usb_pro_mount_plate_t + enttec_usb_pro_mount_corner_extra_h;
enttec_usb_pro_mount_corner_notch = 3;
enttec_usb_pro_mount_corner_notch_h = enttec_usb_pro_height + enttec_usb_pro_mount_corner_extra_h;
enttec_usb_pro_mount_lug = stagebox_mdf_lug_pad;
// Hollow in the main plate (toward the box); inset from plate edges on X and Y.
enttec_usb_pro_mount_plate_box_pocket_margin = 6;

module _enttec_usb_pro_mount_plate_box_pocket(pw, pl, t, z_bot) {
    m = enttec_usb_pro_mount_plate_box_pocket_margin;
    inner_w = pw - 2 * m;
    inner_l = pl - 2 * m;
    assert(
        inner_w > 0 && inner_l > 0,
        str(
            "Enttec plate pocket: margin ",
            m,
            " mm too large for plate ",
            pw,
            "×",
            pl,
            " mm"
        )
    );
    translate([m, m, z_bot - stagebox_csg_eps])
        cube([inner_w, inner_l, t + 2 * stagebox_csg_eps]);
}

function enttec_usb_pro_mount_plate_w() =
    enttec_usb_pro_width + 2 * enttec_usb_pro_mount_rim;

function enttec_usb_pro_mount_plate_l() =
    enttec_usb_pro_length + 2 * enttec_usb_pro_mount_rim;

// +X lug outer face (local x = pw + lug) flush with MDF display cutout −X edge.
function enttec_usb_pro_mount_plate_x0() =
    -mdf_cutout_half_w()
    - enttec_usb_pro_mount_plate_w()
    - enttec_usb_pro_mount_lug;

function enttec_usb_pro_mount_plate_y0() =
    enttec_usb_pro_y0() - enttec_usb_pro_mount_rim;

function enttec_usb_pro_mount_x0() =
    enttec_usb_pro_mount_plate_x0() - enttec_usb_pro_mount_lug;

function enttec_usb_pro_mount_x1() =
    enttec_usb_pro_mount_plate_x0()
    + enttec_usb_pro_mount_plate_w()
    + enttec_usb_pro_mount_lug;

function enttec_usb_pro_mount_y0() = enttec_usb_pro_mount_plate_y0();

function enttec_usb_pro_mount_y1() =
    enttec_usb_pro_mount_plate_y0() + enttec_usb_pro_mount_plate_l();

// Highest Z on the mount (plate top at MDF back).
function enttec_usb_pro_mount_z_top() = mdf_back_z();

function enttec_usb_pro_mount_z_bottom() =
    min(
        mdf_back_z()
        - enttec_usb_pro_mount_plate_t
        - enttec_usb_pro_mount_corner_h,
        enttec_usb_pro_z_bottom_on_plate()
    );

module enttec_usb_pro_mount_body() {
    pw = enttec_usb_pro_mount_plate_w();
    pl = enttec_usb_pro_mount_plate_l();
    t = enttec_usb_pro_mount_plate_t;
    z_bot = mdf_back_z() - t;
    c = enttec_usb_pro_mount_corner;
    ch = enttec_usb_pro_mount_corner_h;
    n = enttec_usb_pro_mount_corner_notch;
    nh = enttec_usb_pro_mount_corner_notch_h;
    lug = enttec_usb_pro_mount_lug;
    screw_y = pl / 2;

    difference() {
        union() {
            translate([0, 0, z_bot])
                cube([pw, pl, t]);

            translate([-lug, screw_y - lug / 2, z_bot])
                cube([lug, lug, t]);

            translate([pw, screw_y - lug / 2, z_bot])
                cube([lug, lug, t]);

            for (ox = [0, pw - c], oy = [0, pl - c])
                translate([ox, oy, z_bot - ch])
                    cube([c, c, ch]);
        }

        for (ox = [0, pw - c], oy = [0, pl - c]) {
            nx = ox == 0 ? c - n : ox;
            ny = oy == 0 ? c - n : oy;
            translate([nx, ny, z_bot - nh])
                cube([n, n, nh]);
        }

        stagebox_mdf_lug_screw_cut(-lug / 2, screw_y, z_bot, mdf_back_z());
        stagebox_mdf_lug_screw_cut(pw + lug / 2, screw_y, z_bot, mdf_back_z());

        _enttec_usb_pro_mount_plate_box_pocket(pw, pl, t, z_bot);
    }
}

module enttec_usb_pro_mount_preview() {
    translate([
        enttec_usb_pro_mount_plate_x0(),
        enttec_usb_pro_mount_plate_y0(),
        0
    ])
        color(stagebox_hardware_color)
            enttec_usb_pro_mount_body();
}

// Reference envelope (58×80×40 mm) seated on the printed mount plate.
module enttec_usb_pro_reference_preview() {
    x0 = enttec_usb_pro_mount_plate_x0() + enttec_usb_pro_mount_rim;
    y0 = enttec_usb_pro_mount_plate_y0() + enttec_usb_pro_mount_rim;
    z0 = enttec_usb_pro_z_bottom_on_plate();

    color([0.18, 0.18, 0.2])
        translate([x0, y0, z0])
            cube([enttec_usb_pro_width, enttec_usb_pro_length, enttec_usb_pro_height]);
}
