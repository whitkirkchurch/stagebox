// Official Raspberry Pi Touch Display 2 (7″) mesh from STEP RP-009154-DD-1.
// Regenerate STL: python3 mesh_official.py --fetch --display

// Bounding box of the STEP in its native orientation (mm).
_official_xmin = -60.12;
_official_xmax = 60.12;
_official_ymin = -91.73;
_official_ymax = 97.60;
_official_zmin = -9.95;
_official_zmax = 5.02;

_official_center_y = (_official_ymin + _official_ymax) / 2;
_official_front_z = _official_zmax;

// Behind the glass (aligned coords, mm). STEP-derived.
_bezel_shoulder_z = -0.15;
// Deepest bezel point used for MDF gap (see screen_aperture_oversize). STEP-derived.
_bezel_mdf_overlap_z_min = -0.7000;

_official_outline_w = _official_xmax - _official_xmin;
_official_outline_h = _official_ymax - _official_ymin;

module _touch_display_7_mesh() {
    import("touch-display-2-7inch.stl", convexity = 10);
}
