# Stagebox enclosure (7″ Touch Display 2)

OpenSCAD project for the printed enclosure and related parts. Open [`preview.scad`](preview.scad) from this **`enclosure/`** directory so `include <lib/…>` paths resolve.

## Layout

| Path                                                                      | Contents                                                                                                                  |
| ------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| [`preview.scad`](preview.scad)                                            | Assembly preview                                                                                                          |
| [`export_stl.scad`](export_stl.scad) / [`export_stls.sh`](export_stls.sh) | Printable part export                                                                                                     |
| [`mesh_official.py`](mesh_official.py)                                    | Fetch Pi / display STEP, export preview meshes; updates display bbox in SCAD (Pi pose lives in `official/pi5_mount.scad`) |
| [`official/`](official/)                                                  | Raspberry Pi & display STEP/STL, mesh alignment SCAD                                                                      |
| [`lib/`](lib/)                                                            | Shared parameters (`screen_aperture`, `mdf_panel`, `panel_mount_dims`, `fasteners`, `geometry`, Enttec envelope)          |
| [`components/`](components/)                                              | Stagebox parts (frame, bezel, back box, Enttec mount)                                                                     |
| [`stl/`](stl/)                                                            | Checked-in print meshes; regenerate with `./export_stls.sh` after SCAD changes                                            |

## Meshes

Reference Pi/display meshes under `official/` are **not** in git. From this directory:

```bash
python3 -m pip install cadquery numpy
python3 mesh_official.py --fetch --display --pi
```

Writes under `official/` (e.g. `touch-display-2-7inch.stl`, `raspberry-pi-5.stl`). Pass only the actions you need: `--fetch`, `--display`, `--pi`, `--write-pi-mount` (optional Kabsch seed for `pi5_mount.scad`), `--pi-decimate` / `--pi-faces` (with `--pi`). Pi STL uses 0.15 mm tessellation; if Manifold struggles: `python3 mesh_official.py --pi --pi-decimate`. Pi pose in preview is **`official/pi5_mount.scad`** (edit by hand; only run `--write-pi-mount` if standoff geometry changes).

## STLs

```bash
./export_stls.sh
```

→ `stl/back_box.stl`, `stl/enttec_holder.stl`, `stl/screen_holder.stl`, `stl/bezel.stl`, `stl/mdf_cutout_template.stl` (commit after regenerating). Optional: `OUT=build FN=32 ./export_stls.sh`. Exports use OpenSCAD’s **CGAL** backend (ASCII STL). Locally: `python3 scripts/verify_stl_exports.py stl/*.stl` and `python3 scripts/stl_manifold_check.py stl/*.stl`. CI job **enclosure-stl** runs both on every PR.

## Sources

| Document                                                                                                                                                                | Role                   |
| ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------- |
| [RP-009154-DD-1](https://pip-assets.raspberrypi.com/categories/1083-raspberry-pi-touch-display-2/documents/RP-009154-DD-1-raspberry-pi-touch-display-2-step-7inch.step) | 7″ display STEP        |
| [RP-010429-MM-1](https://pip-assets.raspberrypi.com/categories/1083-raspberry-pi-touch-display-2/documents/RP-010429-MM-1-touch-display-2-7-inch-product-brief.pdf)     | Hole layout on drawing |
| [RP-010083-CA](https://pip-assets.raspberrypi.com/categories/892-raspberry-pi-5/documents/RP-010083-CA-1-rpi-5%203D%20STEP%20-%20No%20Graphics%20small%20file.zip)      | Pi 5 STEP              |

In [`preview.scad`](preview.scad) Customizer: printed parts default on; reference hardware (display, Pi, Enttec unit) defaults off.
