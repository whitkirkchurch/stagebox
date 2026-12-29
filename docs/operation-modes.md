# Operation modes (`stagebox-mode`)

Use `stagebox-mode` on the Pi to switch between live output and QLC+
programming, and between the touchscreen dashboard and desktop. Set up
[virtual VNC access](vnc.md) before using programming mode.

## Two independent axes

The `qlc` and `screen` commands operate independently. The controller keeps
running, so the touchscreen can show the dashboard while you program QLC+
over VNC.

```text
                    qlc program          qlc run
                    (edit on :1)         (live on :0)
screen dashboard    kiosk + blanking     kiosk + blanking  ← usual live show
screen desktop      labwc, blank paused  labwc, blank paused
```

| Axis         | Question it answers                                                 |
| ------------ | ------------------------------------------------------------------- |
| **`qlc`**    | **Program** (TigerVNC `:1`) or **run** (`qlcplus5` on `:0`)?        |
| **`screen`** | **Dashboard** kiosk (Chromium) or **desktop** (labwc on the panel)? |

## CLI

Installed as **`/usr/local/bin/stagebox-mode`**. Run on the Pi as the kiosk user, or over SSH (the script uses `sudo -u` / user systemd for other users). Needs `/run/user/<uid>`; the **`common`** role enables **linger** for the kiosk user.

Run one of the commands below.

| Command                          | Starts / enables                                | Stops / disables                          |
| -------------------------------- | ----------------------------------------------- | ----------------------------------------- |
| `stagebox-mode qlc program`      | TigerVNC (`stagebox-vnc-virtual`), QLC+ on `:1` | Show-mode **`qlcplus5`**                  |
| `stagebox-mode qlc run`          | Show-mode **`qlcplus5`** on `:0`                | Programming QLC+, VNC `:1`                |
| `stagebox-mode screen dashboard` | **`stagebox-kiosk`**, idle blanking resumed     | —                                         |
| `stagebox-mode screen desktop`   | labwc on the panel                              | **`stagebox-kiosk`**, blanking **paused** |

**QLC run/program** does not pause or resume idle blanking on `:0`. Only **`screen desktop`** pauses it; **`screen dashboard`** (or kiosk start / **`sync-blanking`**) resumes it. With **`screen dashboard`** and **`qlc program`**, the touchscreen kiosk and blanking behave as in normal show mode.

No arguments prints usage (same text as in `roles/kiosk/templates/stagebox-mode.sh.j2`).

Blanking and the screen stack are described in [display-and-kiosk.md](display-and-kiosk.md): **`screen dashboard`** and **`screen desktop`** run **`stagebox-screen-apply.sh dashboard|desktop`**.

## Typical workflows

| Goal                                   | Commands (in order)                                           |
| -------------------------------------- | ------------------------------------------------------------- |
| **Normal operation**                   | `stagebox-mode qlc run` then `stagebox-mode screen dashboard` |
| **Edit QLC+ over VNC**, kiosk still up | `stagebox-mode qlc program` → VNC **5901** → save → `qlc run` |
| **Edit QLC+**, no kiosk                | `screen desktop` then `qlc program`                           |
| **Local desktop**                      | `screen desktop`                                              |
| **Kiosk again**                        | `screen dashboard` (QLC axis unchanged)                       |

After editing on `:1`, run **`qlc run`** before expecting live output on `:0`. VNC: [vnc.md](vnc.md).

## Manual `systemctl` (avoid if possible)

```bash
systemctl --user start|stop stagebox-vnc-virtual.service
systemctl --user start|stop qlcplus5
systemctl --user start|stop stagebox-kiosk
```

Prefer **`stagebox-mode`** so QLC program/run and blanking stay aligned.

## Ansible deploy

A playbook run with the **`qlcplus`** tag does not force **`qlc run`** when TigerVNC is up for programming. It still updates unit files and launchers; the **Restart qlcplus** handler skips restart while **`stagebox-vnc-virtual`** is active.

**`screen dashboard`** via Ansible is uncommon; if you run **`stagebox-screen-apply.sh dashboard`**, it clears transient boot-guard state but keeps **`ever-healthy`** so a healthy kiosk does not flash “Starting…” after every switch back from desktop.

## Patching Tasmota bulbs in QLC+

Use a private workspace copy for Art-Net because QLC+ stores the Pi and bulb IP
addresses in the XML. The generator updates the supplied workspace in place.
Set `STAGEBOX_INFRASTRUCTURE_INVENTORY` if the infrastructure checkout is
outside the default sibling location. The inventory map must include the
`tasmota` group. For a separate site map, pass `--inventory-map PATH`.

```sh
mkdir -p build/qlcplus
cp -n "${STAGEBOX_SITE_DIR:-.}/files/qlcplus/wcc.qxw" build/qlcplus/wcc.qxw
uv run --locked --group dev python scripts/generate-colour-cycle-matrix-functions.py \
  --patch-bulbs --workspace build/qlcplus/wcc.qxw
```

Provision each bulb in single-light mode with
`ArtNetConfig {"Cols":0,"Universe":0,"Offset":0,"Dimmer":100}` and `ArtNet Start`.
Each bulb gets its own QLC+ universe with a unicast output to its reserved
address. Every output sends Art-Net universe 0, and each fixture starts at DMX
address 1 (Tasmota offset 0).
QLC+ sends six slots per packet in Partial mode to fit the Tasmota receive buffer.

The generator also creates the **Pillars** fixture group in inventory order and
generates the same colour and mixer choices as **Main hall**. Use the generated
`wcc.dashboard.json` as the `app_dashboard_config` Ansible override when deploying
the matching workspace. Both files are generated together so the dashboard and
QLC+ use the same function names. The Full preset uses a spare DMX slot to track
selection in QLC+. Set the bulbs' Art-Net dimmer to 100% during provisioning.

The generated dashboard opts into automatic lighting power. Selecting a
brightness preset for Stage or Main hall requests the Shelly and waits for
confirmed power before starting its cues. Pillars uses Art-Net independently.
The Shelly switches off after 30 seconds with Stage and Main hall idle, even
while Pillars is running. A new Stage or Main hall request resets the countdown. **All off** cancels pending lighting requests, stops the cues and
switches off the Shelly immediately.

Install `IoTorero-Tasmota-RGBCW.qxf` from the repository fixture directory in the
QLC+ fixture library before opening the patched workspace. The generator binds
outputs to the inventoried Pi address, so use that host to exercise live output.
In QLC+ Simple Desk, set one bulb to red and another to blue, then check their
colours and independence. Check that a bulb resumes its assigned colour after
rejoining Wi-Fi.
