// STL export driver — run via export_stls.sh
export_part = "back_box";

include <lib/panel_mount_dims.scad>
include <components/mount_bands.scad>
include <components/front_surround.scad>
include <components/back_box.scad>
include <components/enttec_usb_pro_mount.scad>
include <components/mdf_cutout_template.scad>

$fn = 64;

if (export_part == "back_box") {
    render()
        back_box_preview();
} else if (export_part == "enttec_holder") {
    enttec_usb_pro_mount_preview();
} else if (export_part == "screen_holder") {
    mount_frame_preview();
} else if (export_part == "bezel") {
    front_surround_preview();
} else if (export_part == "mdf_cutout_template") {
    mdf_cutout_template_preview();
} else {
    assert(false, str("unknown export_part: ", export_part));
}
