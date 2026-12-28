// Open in OpenSCAD from the enclosure/ directory.
// Meshes: `python3 mesh_official.py --fetch --display --pi` here first.
include <official/official_assembly.scad>
include <lib/mdf_panel.scad>
include <components/mount_bands.scad>
include <components/front_surround.scad>
include <components/back_box.scad>
include <components/enttec_usb_pro_mount.scad>

$fn = 32;

assembly_position = [0, 0, 0];
assembly_rotation = [90, 0, 0];

/* [Printed enclosure] */
show_mdf = true;
show_mount_frame = true;
show_front_surround = true;
show_back_box = true;
show_enttec_usb_pro_mount = true;

/* [Reference hardware] */
show_touch_display = false;
show_raspberry_pi = false;
show_enttec_usb_pro = false;

function _touch_display_assembly_content() =
    show_touch_display && show_raspberry_pi
        ? "both"
        : show_touch_display
            ? "display"
            : show_raspberry_pi
                ? "pi"
                : "none";

module stagebox_preview() {
    pad = back_box_plan_margin;
    half_w_neg = back_box_half_w_neg();
    half_w_pos = back_box_half_w_pos();
    half_h = back_box_half_h();
    cx = back_box_profile_cx();

    if (show_mdf)
        mdf_backdrop_preview(half_w_neg, half_w_pos, half_h, cx, pad);
    if (show_front_surround)
        front_surround_preview();
    if (_touch_display_assembly_content() != "none")
        touch_display_7_assembly(
            content = _touch_display_assembly_content(),
            z_offset = display_z_offset
        );
    if (show_mount_frame)
        mount_frame_preview();
    if (show_back_box)
        back_box_preview();
    if (show_enttec_usb_pro_mount)
        enttec_usb_pro_mount_preview();
    if (show_enttec_usb_pro)
        enttec_usb_pro_reference_preview();

    echo(str(
        "Back box outer (mm): ",
        back_box_outer_w(),
        " W × ",
        back_box_outer_h(),
        " H × ",
        back_box_depth,
        " D — plan margin ",
        back_box_plan_margin,
        ", depth margin ",
        back_box_depth_margin
    ));
}

translate(assembly_position)
    rotate(assembly_rotation)
        stagebox_preview();
