// Centred rounded rectangle in the XY plane (OpenSCAD offset profile).
module rounded_rect_2d(w, h, corner_r, cx = 0) {
    translate([cx, 0, 0])
        offset(r = corner_r)
            square([w - 2 * corner_r, h - 2 * corner_r], center = true);
}
