# Operation modes (`stagebox-mode`)

How you switch **QLC+ run/program**, **touchscreen kiosk vs desktop**, and **idle blanking** on an already-provisioned Pi. QLC+ packaging and the web API are in [qlcplus.md](qlcplus.md).

## Two independent axes

**QLC** (where the engine runs and whether you are editing) and **screen** (what appears on the physical touchscreen) are switched separately. There is no single “show mode” shortcut.

**Stagebox** (`stagebox.service`) is a system service; `stagebox-mode` does not stop it. The dashboard can stay on the panel while QLC+ runs on VNC for programming.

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

```bash
stagebox-mode qlc program | run
stagebox-mode screen dashboard | desktop
```

| Command                | Starts / enables                                | Stops / disables                          |
| ---------------------- | ----------------------------------------------- | ----------------------------------------- |
| **`qlc program`**      | TigerVNC (`stagebox-vnc-virtual`), QLC+ on `:1` | Show-mode **`qlcplus5`**                  |
| **`qlc run`**          | Show-mode **`qlcplus5`** on `:0`                | Programming QLC+, VNC `:1`                |
| **`screen dashboard`** | **`stagebox-kiosk`**, idle blanking resumed     | —                                         |
| **`screen desktop`**   | labwc on the panel                              | **`stagebox-kiosk`**, blanking **paused** |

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
