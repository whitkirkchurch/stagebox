# Display and kiosk

## Kiosk

The `kiosk` role configures lightdm autologin into labwc, **`stagebox-kiosk.service`** (Chromium → `stagebox_kiosk_url`), and **`stagebox-mode`** for switching screen modes.

**Show vs desktop** is declared in **`/usr/local/etc/stagebox/screen-stack.conf`** and applied by **`stagebox-screen-apply.sh`** (`dashboard` | `desktop`). Mode is recorded under `$XDG_RUNTIME_DIR/stagebox-screen/mode`. **`stagebox-mode screen dashboard|desktop`** calls that script; do not start/stop kiosk units by hand unless debugging.

Chromium waits for the dashboard URL before starting. **`stagebox-screen-apply.sh sync-blanking`** runs from the kiosk unit when Chromium starts. While the panel is healthy in dashboard mode, **`stagebox-kiosk-watch`** calls **`sync-blanking`** about every **`kiosk_blank_self_heal_interval_seconds`** (default 30) to restart a stopped blank unit or dead **`swayidle`**. It does not wake the panel when blanking is already armed (so idle blank is not cancelled every 30s).

### Boot guard

When **`kiosk_boot_guard`** is true (default), **`stagebox-labwc-early-autostart.sh`** is the first line of **`/etc/xdg/labwc/autostart`**: **`swaybg`** paints black before **`pcmanfm-pi`** / **`wf-panel-pi`**, then **`stagebox-boot-guard.sh run`** starts the full-screen Gtk shield (XDG autostart and **`stagebox-boot-guard.service`** remain fallbacks). Copy comes from **`/usr/local/etc/stagebox/boot-guard-messages.conf`** (Ansible vars **`kiosk_boot_guard_*_message`**, default “Starting…” for boot). Touches hit the guard instead of the panel (Wi‑Fi, menus, etc.) while Stagebox and Chromium are still coming up.

The guard stays up through **`stagebox-kiosk`** `ExecStartPre` (dashboard URL wait) and while Chromium is starting. It is **not** dropped when Stagebox answers that URL — only **`stagebox-kiosk-watch`** stops it after **`stagebox-stack-health.sh panel`** has been healthy for **`kiosk_boot_guard_hide_delay_seconds`** (kiosk unit active and Chromium running). When Chromium exits (crash or restart), **`ExecStopPost`** runs **`stagebox-screen-apply.sh on-kiosk-exit`**, which skips the guard when screen mode is **desktop** (`$XDG_RUNTIME_DIR/stagebox-screen/mode`).

**`stagebox-kiosk-watch.service`** calls **`stagebox-stack-health.sh panel`** (~1s): **`stagebox-kiosk`** + **Chromium** only. It does **not** check Stagebox or QLC+ — when QLC+ is down, Stagebox switches to the **Lighting unavailable** dashboard page (see [application.md](application.md)); the status bar remains for maintenance. Until **`panel`** has been healthy once, the guard shows **`kiosk_boot_guard_starting_message`** (“Starting…”). After that, a dead kiosk or missing Chromium shows **`kiosk_boot_guard_recovering_message`**; after **`kiosk_boot_guard_failure_grace_seconds`** (default 30), **`kiosk_boot_guard_unavailable_message`**. Recovery clears the guard after **`kiosk_boot_guard_hide_delay_seconds`** (default **10**) once **`panel`** is healthy again.

**`kiosk_boot_guard_hide_delay_seconds`** keeps the guard up briefly after **`panel`** first passes so Chromium can paint over the desktop; set **0** to hide the guard as soon as **`panel`** is healthy.

The guard unit is **not** hooked to **`graphical-session.target`** (that target can bounce when other session apps exit while Chromium is still up). It is started from labwc early autostart, **`stagebox-kiosk-watch`**, kiosk **`ExecStartPre`**, and **`on-kiosk-exit`**.

Disable with **`kiosk_boot_guard: false`** in inventory.

```bash
systemctl --user status stagebox-boot-guard.service stagebox-kiosk-watch.service
cat /run/user/$(id -u)/stagebox-kiosk/guard-state
```

## Display blanking (Wayland)

`display_power` masks system sleep targets and runs **`stagebox-display-blank-wayland.service`** (user unit) executing `stagebox-display-blank-wayland.sh run`:

- **`swayidle`** fires after `stagebox_display_blank_seconds`
- Optional panel/HDMI off via **wlopm** or **vcgencmd** when `stagebox_display_hdmi_power_off: true`

Disable **Raspberry Pi OS Control Centre → Screen blanking** if it installs a second `swayidle`.

### Wake shield (Dashboard, not Gtk overlay)

When `stagebox_display_wake_shield: true`, the blank script **POSTs** to Stagebox:

- `/stagebox/blank/on` → show Dashboard **Wake shield** page (full-screen black ui-template)
- `/stagebox/blank/off` → hide page (explicit resume/pause path)

The wake page consumes the first completed tap before sending dismiss → **UI navigation** back to Lighting and running **`sudo stagebox-blank-dismiss.sh`** to clear blank state under `/run/user/…/stagebox-blank/`. It stays in place while the touch is held, so the release cannot operate a scene beneath it.

Input wake (`swayidle`'s resume callback, or the blank helper's `on` command) only restores panel power. The shield is already armed before panel power-off; wake does not request it again, so a delayed wake handler cannot put the black page back after the tap dismisses it.

The shield renders directly under the document body, above dashboard cards and the global maintenance status bar. This keeps every part of the screen covered while the shield is visible.

Set **`stagebox_display_hdmi_power_off: false`** to debug wake without cutting panel power. Set **`stagebox_display_wake_shield: false`** to skip the HTTP wake page entirely.

`stagebox-mode screen desktop` **pauses** blanking; `screen dashboard` (or kiosk start) **resumes** via `stagebox-sync-display-blanking.sh`. Self-heal does not override **desktop** mode (blanking stays paused until **`screen dashboard`**).

Manual tests (kiosk user):

```bash
/usr/local/bin/stagebox-display-blank-wayland.sh off
/usr/local/bin/stagebox-display-blank-wayland.sh on
/usr/local/bin/stagebox-display-blank-wayland.sh pause
/usr/local/bin/stagebox-display-blank-wayland.sh resume
pgrep -a swayidle
journalctl -t stagebox-blank -b
```

## labwc

Ansible merges **window rules** (boot guard on top, QLC+ below, X11 Chromium maximize) into `<windowRules>` in `~/.config/labwc/rc.xml`. On **labwc**, Chromium **`--kiosk`** still opens a small X11 window: **`stagebox-chromium-kiosk.sh`** uses **`--ozone-platform=x11`** and a dedicated profile under **`~/.config/stagebox-kiosk`**, then **`stagebox-kiosk-wmctrl-fullscreen.sh`** sizes that window to the panel with **`wmctrl`** (panel size from **`wlr-randr`**). **stagebox-window-stack** repeats that while the kiosk runs.
