#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
export OPENSCADPATH="$ROOT${OPENSCADPATH:+:$OPENSCADPATH}"

OUT="${OUT:-stl}"
FN="${FN:-64}"

openscad_cmd() {
    if command -v openscad >/dev/null 2>&1; then
        openscad "$@"
        return
    fi
    if [[ -x "/Applications/OpenSCAD.app/Contents/MacOS/OpenSCAD" ]]; then
        "/Applications/OpenSCAD.app/Contents/MacOS/OpenSCAD" "$@"
        return
    fi
    echo "error: OpenSCAD not found (install OpenSCAD or add it to PATH)" >&2
    exit 1
}

mkdir -p "$OUT"

render() {
    local part="$1"
    local outfile="$2"
    echo "→ $OUT/$outfile ($part, \$fn=$FN)"
    # CGAL tessellation keeps countersunk screw seats manifold (Manifold backend still flags some).
    openscad_cmd -q --backend=CGAL \
        -o "$OUT/$outfile" \
        -D "export_part=\"$part\"" \
        -D "\$fn=$FN" \
        export_stl.scad
}

# export_part in export_stl.scad — keep each filename aligned with its part (do not swap).
render back_box back_box.stl
render enttec_holder enttec_holder.stl
render screen_holder screen_holder.stl
render bezel bezel.stl
render mdf_cutout_template mdf_cutout_template.stl

echo "Done: $OUT/"
