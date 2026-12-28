include <mdf_panel.scad>
include <fasteners.scad>

// Enttec DMX USB Pro (70304) — unit envelope for packing and reference preview.
enttec_usb_pro_length = 80;
enttec_usb_pro_width = 58;
enttec_usb_pro_height = 40;

enttec_usb_pro_cutout_gap = 8;
enttec_usb_pro_outset_x = 15;

function enttec_usb_pro_packed_x0() =
    let(cutout_hw = mdf_cutout_half_w())
    -cutout_hw
    - enttec_usb_pro_cutout_gap
    - enttec_usb_pro_width
    - enttec_usb_pro_outset_x;

function enttec_usb_pro_packed_x1() = enttec_usb_pro_packed_x0() + enttec_usb_pro_width;

function enttec_usb_pro_y0() = -enttec_usb_pro_length / 2;
function enttec_usb_pro_y1() = enttec_usb_pro_length / 2;

function enttec_usb_pro_z_top_on_plate() = mdf_back_z() - enttec_mount_plate_depth;
function enttec_usb_pro_z_bottom_on_plate() =
    enttec_usb_pro_z_top_on_plate() - enttec_usb_pro_height;
