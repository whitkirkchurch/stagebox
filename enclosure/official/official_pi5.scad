include <pi5_mount.scad>

module raspberry_pi_5_official() {
    // Positive _pi_mount_z_offset is applied toward −Z (away from the glass).
    translate([0, 0, -_pi_mount_z_offset])
        multmatrix(_pi5_mount_matrix)
            import("raspberry-pi-5.stl", convexity = 3);
}
