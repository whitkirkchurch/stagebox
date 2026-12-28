include <official_display.scad>
include <official_pi5.scad>

// Aligned assembly: display front face at z = 0, portrait, centred in X.
// content: "both" | "display" | "pi" | "none"
// position / rotation: move the whole display+Pi group in preview coordinates.
module touch_display_7_assembly(
    content = "both",
    position = [0, 0, 0],
    rotation = [0, 0, 0],
    z_offset = 0
) {
    translate(position)
        rotate(rotation)
            translate([0, 0, z_offset])
                _touch_display_7_assembly_body(content);
}

assembly_mesh_color = "Silver";

module _touch_display_7_assembly_body(content) {
    translate([0, -_official_center_y, -_official_front_z])
        color(assembly_mesh_color) {
            if (content == "display" || content == "both")
                _touch_display_7_mesh();
            if (content == "both" || content == "pi")
                raspberry_pi_5_official();
        }
}
