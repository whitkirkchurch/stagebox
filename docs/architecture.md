# Architecture

Ansible configures a Raspberry Pi OS Desktop lighting box. QLC+ owns DMX output;
FastAPI owns lighting and power decisions; Mosquitto transports supply messages.
Chromium displays a native dashboard on labwc/Wayland. The Shelly script owns its
independent local fail-safe.

Optional standalone [IoTorero bulbs](tasmota.md) also use the Pi broker, with
separate Tasmota topics and per-bulb accounts. They are not dashboard power
devices and do not have the Shelly heartbeat or local watchdog.

```mermaid
flowchart LR
  Touch[Touchscreen] --> Browser[Chromium]
  Browser -->|HTTP intents| App[FastAPI controller]
  App -->|State events| Browser
  App <-->|Functions WebSocket| QLC[QLC+]
  QLC --> DMX[Fixtures]
  App <-->|MQTT| Broker[Mosquitto]
  Broker <--> Shelly[Shelly + local watchdog]
  Shelly --> Mains[Supply mains]
  Blanker[Display blanker] -->|Local HTTP hooks| App
```

## Appliance reliability

Stagebox must work as an unattended appliance. Temporary outages and component
restarts are expected operating conditions. Features must recover when their
dependencies return without requiring a reboot, SSH access or technical intervention.

- Keep the touchscreen responsive and show clear feedback for unavailable,
  recovering and ready states. Distinguish a requested action from confirmed
  hardware state; stale information must not appear as current success.
- Reconnect and reconcile against fresh evidence and the latest operator intent.
  Delayed replies and work from an abandoned attempt must not overwrite newer
  decisions, restore cancelled actions or bypass shutdown sequencing.
- Bound waits for external services and devices. Retry at a controlled rate and
  isolate failures so one unavailable component cannot block unrelated controls
  or required shutdown work. Preserve independent device fail-safes.
- Keep blocking work off the application event loop and audio processing in native
  audio services. Recovery and steady-state polling must avoid excessive process
  creation, repeated configuration writes and unnecessary status updates.
- Make failure, clear feedback and automatic recovery part of each feature's
  acceptance criteria. Cover interrupted operations and delayed responses with
  regression tests, and verify hardware-dependent behaviour on the Pi.

See [behaviour tests](behaviour-tests.md) for automated coverage and hardware
verification.

## Roles and services

`common` owns shared settings and the shell library. `app` deploys Python sources,
locked dependencies, configuration, host helpers and `stagebox.service` under a
dedicated account. `qlcplus` installs the DMX engine, `kiosk` runs the panel
dashboard, `display_power` handles idle blanking and `vnc` configures optional
remote desktop access. `mosquitto` manages the MQTT broker while either
device group has hosts. The separate `shelly` and `tasmota` playbooks configure
their respective devices. `watchdog` reports health remotely, `wifi` handles
Wi-Fi recovery and `hardening` configures SSH and firewall rules.

The application remains running when `stagebox-mode` changes either lighting or
screen mode. QLC+ and panel services run as the kiosk user. The application runs
as `stagebox`; fixed root-owned reboot and blank-dismiss helpers and the read-only
`stagebox-stack-health.sh panel` check are permitted through sudo. The panel check
does not call the Python health endpoint. Service filesystem protection allows the
blank-dismiss helper to update the
kiosk's runtime blank marker, while application sources and configuration remain
root-owned.

## Network

The application binds to loopback by default and uses `stagebox_app_port` for dashboard and HTTP hooks.
To allow management-network access, configure `app_listen_address` and restrict
that network at the firewall. VNC is opt-in. MQTT uses
`stagebox_mqtt_port` on loopback and the configured private LAN address. QLC+ uses
`stagebox_qlc_port` for its web API. Stagebox connects to it over loopback.
Block LAN traffic to the QLC+ port with UFW or an upstream firewall. With UFW
enabled, the role permits the Stagebox port from the admin CIDR. See [application.md](application.md), [shelly.md](shelly.md)
and [operation-modes.md](operation-modes.md). Bulb provisioning uses plaintext
LAN HTTP, including credentials in command URLs; bulb MQTT also uses plaintext
authenticated TCP. Keep both on a trusted isolated LAN; see [tasmota.md](tasmota.md).

The `wifi` role monitors the NetworkManager interface selected by `wifi_interface`
(default `wlan0`). The first check is scheduled two minutes after boot. Enabling or
restarting the timer later can trigger a check immediately. Subsequent checks run
`wifi_check_seconds` after the previous check finishes (default 30 seconds).

Disconnection, a failed connection or association without a usable IPv4 or IPv6
address counts as a failure. After `wifi_failure_threshold` failed observations
(default 3), the helper asks NetworkManager to connect that interface. Provision
its WiFi credentials in Raspberry Pi OS first. Attempts, including those that
time out, are spaced by at least `wifi_retry_seconds` (default 300 seconds).
An unreadable status, disabled radio, unmanaged interface or connection in
progress pauses the failure count. A healthy reading clears it and logs recovery.

The check only measures local WiFi association and addressing. Maintenance
connectivity checks report internet reachability independently. View recovery
attempts with `journalctl -u stagebox-wifi-recovery.service`. To stop recovery,
set `wifi_enabled: false` in inventory and deploy with `--tags wifi`.

During a maintenance window, interrupt and restore the access point and confirm
the Pi rejoins, obtains an address and logs recovery. Leave the Pi's radio enabled
during this test.

## Installed files

Every file the roles template or copy onto the Pi, with the task that installs it. Paths are rendered with the example inventory.

<!-- prettier-ignore-start -->
<!-- BEGIN GENERATED: installed-files -->
_Generated by `scripts/generate-docs.py`; edit the source files, not this block._

| Role | Installed path | Task |
| --- | --- | --- |
| `common` | `/usr/local/bin/stagebox-lib.sh` | Deploy shared shell library |
| `vnc` | `/etc/wayvnc/config` | Deploy wayvnc config for remote TigerVNC / RealVNC clients |
| `vnc` | `/home/pi/.config/tigervnc/xstartup` | Deploy TigerVNC xstartup session |
| `vnc` | `/home/pi/.config/tigervnc/config` | Deploy TigerVNC server defaults |
| `vnc` | `/home/pi/.config/systemd/user/stagebox-vnc-virtual.service` | Deploy TigerVNC virtual desktop user service |
| `vnc` | `/home/pi/.config/systemd/user/stagebox-vnc-virtual.service` | Deploy RealVNC virtual desktop user service |
| `hardening` | `/etc/apt/apt.conf.d/20auto-upgrades` | Configure unattended security upgrades |
| `hardening` | `/etc/ssh/sshd_config.d/99-stagebox.conf` | Harden SSH configuration |
| `wifi` | `/usr/local/bin/stagebox-wifi-recovery.py` | Install WiFi recovery helper |
| `wifi` | `/etc/systemd/system/stagebox-wifi-recovery.service` | Install WiFi recovery units |
| `wifi` | `/etc/systemd/system/stagebox-wifi-recovery.timer` | Install WiFi recovery units |
| `qlcplus` | `/var/cache/stagebox/qlcplus5_5.2.2-1_arm64.deb` | Copy QLC+ package from control machine |
| `qlcplus` | `/home/pi/.qlcplus/fixtures/IoTorero-Tasmota-RGBCW.qxf` | Install custom QLC+ fixture definitions |
| `qlcplus` | `/home/pi/.qlcplus/fixtures/Stagebox-Demo-RGB.qxf` | Install custom QLC+ fixture definitions |
| `qlcplus` | `/tmp/qt6-websockets-abi.equivs` | Deploy Qt6 websockets ABI shim control file |
| `qlcplus` | `/home/pi/.qlcplus/rgbscripts/selectable-colour-cycle.js` | Install custom RGB matrix scripts |
| `qlcplus` | `/usr/local/bin/stagebox-qlcplus-show.sh` | Deploy QLC+ show-mode launcher (touchscreen :0) |
| `qlcplus` | `/usr/local/bin/stagebox-qlcplus-programming.sh` | Deploy QLC+ programming launcher (software rendering for VNC) |
| `qlcplus` | `/home/pi/.config/systemd/user/qlcplus5.service` | Deploy QLC+ user systemd unit |
| `qlcplus` | `/etc/apt/preferences.d/qlcplus-debian-block` | Block Debian QLC+ 4.x packages |
| `mosquitto` | `/etc/mosquitto/stagebox.ufw.json` | Record broker firewall rules before reconciliation |
| `mosquitto` | `/etc/mosquitto/stagebox.ufw.json` | Record reconciled broker firewall rules |
| `mosquitto` | `/etc/mosquitto/stagebox.passwd` | Deploy hashed broker passwords |
| `mosquitto` | `/etc/mosquitto/stagebox.credentials.sha256` | Record installed credential fingerprint |
| `mosquitto` | `/etc/mosquitto/conf.d/stagebox.conf` | Deploy broker config and topic permissions |
| `mosquitto` | `/etc/mosquitto/stagebox.acl` | Deploy broker config and topic permissions |
| `app` | `/usr/share/stagebox/Journey_To_Ascend.mp3` | Install the site reference MP3 when supplied |
| `app` | `/usr/share/stagebox/audio-test-left.wav` | Install checked-in channel-specific white-noise clips |
| `app` | `/usr/share/stagebox/audio-test-right.wav` | Install checked-in channel-specific white-noise clips |
| `app` | `/usr/share/stagebox/audio-test-centre.wav` | Install checked-in channel-specific white-noise clips |
| `app` | `/usr/share/stagebox/audio-test-both.wav` | Install checked-in channel-specific white-noise clips |
| `app` | `/etc/stagebox/audio/pipewire.conf` | Deploy private audio graph and policy |
| `app` | `/etc/stagebox/audio/limiter.conf` | Deploy private audio graph and policy |
| `app` | `/etc/stagebox/audio/wireplumber.conf.d/90-stagebox.conf` | Deploy private audio graph and policy |
| `app` | `/etc/systemd/system/stagebox-audio.service` | Deploy private audio services |
| `app` | `/etc/systemd/system/stagebox-audio-policy.service` | Deploy private audio services |
| `app` | `/usr/local/bin/stagebox-bluetooth-panel` | Install desktop Bluetooth widget configuration helper |
| `app` | `/home/pi/.config/wireplumber/wireplumber.conf.d/90-stagebox-bluetooth.conf` | Reserve Bluetooth audio for the private Stagebox server |
| `app` | `/etc/polkit-1/rules.d/50-stagebox-bluetooth.rules` | Allow Stagebox to own the default Bluetooth pairing agent |
| `app` | `/opt/stagebox/src/stagebox/__init__.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/__main__.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/audio.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/audio_shutdown.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/audio_state.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/bluetooth.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/bluetooth_policy.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/bluetooth_runtime.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/bluez.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/clock.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/config.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/controller.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/cycles.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/dmx.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/functions.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/groups.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/health.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/health_checks.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/lighting.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/maintenance.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/pipewire.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/power.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/presentation.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/probe.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/runtime.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/state.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/transports.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/web.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/workspace.py` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/defaults.json` | Deploy Python application sources |
| `app` | `/opt/stagebox/src/stagebox/static/dashboard.css` | Deploy native dashboard assets |
| `app` | `/opt/stagebox/src/stagebox/static/dashboard.js` | Deploy native dashboard assets |
| `app` | `/opt/stagebox/src/stagebox/static/fonts/LICENSE.txt` | Deploy native dashboard assets |
| `app` | `/opt/stagebox/src/stagebox/static/fonts/Lato-Bold.ttf` | Deploy native dashboard assets |
| `app` | `/opt/stagebox/src/stagebox/static/fonts/Lato-Medium.ttf` | Deploy native dashboard assets |
| `app` | `/opt/stagebox/src/stagebox/static/fonts/Lato-Regular.ttf` | Deploy native dashboard assets |
| `app` | `/opt/stagebox/src/stagebox/static/fonts/Lato-Semibold.ttf` | Deploy native dashboard assets |
| `app` | `/opt/stagebox/src/stagebox/static/fonts/README.md` | Deploy native dashboard assets |
| `app` | `/opt/stagebox/src/stagebox/static/index.html` | Deploy native dashboard assets |
| `app` | `/opt/stagebox/pyproject.toml` | Deploy package metadata and locked runtime dependencies |
| `app` | `/opt/stagebox/uv.lock` | Deploy package metadata and locked runtime dependencies |
| `app` | `/etc/stagebox/dashboard.json` | Deploy repository dashboard configuration |
| `app` | `/etc/stagebox/site.json` | Deploy site configuration and secrets |
| `app` | `{{ app_reboot_script }}` | Deploy fixed host helpers |
| `app` | `{{ app_host_info_script }}` | Deploy fixed host helpers |
| `app` | `/usr/local/bin/stagebox-qlc-dmx-recovery.py` | Deploy QLC DMX recovery helper |
| `app` | `/usr/local/bin/stagebox-blank-dismiss.sh` | Deploy blank dismiss helper |
| `app` | `/etc/sudoers.d/stagebox-app` | Allow only the fixed privileged host helpers |
| `app` | `/etc/systemd/system/stagebox.service` | Deploy Stagebox application service |
| `display_power` | `/etc/systemd/logind.conf.d/stagebox.conf` | Prevent systemd logind idle sleep |
| `display_power` | `/usr/local/bin/stagebox-display-blank-wayland.sh` | Deploy Wayland display blanking script |
| `display_power` | `/usr/local/bin/stagebox-sync-display-blanking.sh` | Deploy display blanking sync helper (kiosk / resume) |
| `display_power` | `/home/pi/.config/systemd/user/stagebox-display-blank-wayland.service` | Deploy display blanking user service |
| `kiosk` | `/etc/lightdm/lightdm.conf.d/50-stagebox-autologin.conf` | Configure lightdm autologin |
| `kiosk` | `/usr/local/etc/stagebox/screen-stack.conf` | Deploy declarative screen stack manifest |
| `kiosk` | `/usr/local/bin/stagebox-screen-apply.sh` | Deploy screen mode apply script |
| `kiosk` | `/usr/local/bin/stagebox-stack-health.sh` | Deploy show stack health checks |
| `kiosk` | `/usr/local/share/fonts/stagebox/LICENSE.txt` | Install vendored Lato for the boot guard |
| `kiosk` | `/usr/local/share/fonts/stagebox/Lato-Bold.ttf` | Install vendored Lato for the boot guard |
| `kiosk` | `/usr/local/share/fonts/stagebox/Lato-Medium.ttf` | Install vendored Lato for the boot guard |
| `kiosk` | `/usr/local/share/fonts/stagebox/Lato-Regular.ttf` | Install vendored Lato for the boot guard |
| `kiosk` | `/usr/local/share/fonts/stagebox/Lato-Semibold.ttf` | Install vendored Lato for the boot guard |
| `kiosk` | `/usr/local/share/fonts/stagebox/README.md` | Install vendored Lato for the boot guard |
| `kiosk` | `/usr/local/etc/stagebox/boot-guard-messages.conf` | Deploy boot guard on-screen messages config |
| `kiosk` | `/usr/local/bin/stagebox-boot-guard.py` | Deploy boot guard Python helper |
| `kiosk` | `/usr/local/bin/stagebox-boot-guard.sh` | Deploy boot guard shell helper |
| `kiosk` | `/home/pi/.config/systemd/user/stagebox-boot-guard.service` | Deploy boot guard user service |
| `kiosk` | `/usr/local/bin/stagebox-kiosk-watch.sh` | Deploy kiosk health watch script |
| `kiosk` | `/home/pi/.config/systemd/user/stagebox-kiosk-watch.service` | Deploy kiosk health watch user service |
| `kiosk` | `/usr/local/bin/stagebox-window-stack.sh` | Deploy window stacking helper |
| `kiosk` | `/home/pi/.config/systemd/user/stagebox-window-stack.service` | Deploy window stacking user service |
| `kiosk` | `/home/pi/.config/labwc/rc.xml` | Seed labwc rc.xml from system default |
| `kiosk` | `/home/pi/.config/labwc/rc.xml` | Seed minimal labwc rc.xml when no system default |
| `kiosk` | `/usr/local/bin/stagebox-labwc-early-autostart.sh` | Deploy labwc early session helper |
| `kiosk` | `/home/pi/.config/autostart/00-stagebox-boot-guard.desktop` | Deploy boot guard XDG autostart (early in labwc session) |
| `kiosk` | `/home/pi/.config/stagebox-kiosk/Default/Preferences` | Seed Chromium kiosk profile preferences |
| `kiosk` | `/usr/local/bin/stagebox-chromium-kiosk.sh` | Deploy Chromium kiosk launcher |
| `kiosk` | `/usr/local/bin/stagebox-kiosk-wmctrl-fullscreen.sh` | Deploy wmctrl fullscreen helper for Chromium on labwc |
| `kiosk` | `/home/pi/.config/systemd/user/stagebox-kiosk.service` | Deploy Chromium kiosk user service |
| `kiosk` | `/usr/local/bin/stagebox-mode` | Install stagebox-mode helper script |
| `watchdog` | `/usr/local/bin/stagebox-updown-watchdog.sh` | Deploy updown watchdog script |
| `watchdog` | `/etc/systemd/system/stagebox-updown-watchdog.service` | Deploy updown watchdog systemd units |
| `watchdog` | `/etc/systemd/system/stagebox-updown-watchdog.timer` | Deploy updown watchdog systemd units |
| `watchdog` | `/etc/systemd/system/stagebox-updown-watchdog-change.service` | Deploy updown watchdog systemd units |
| `watchdog` | `/etc/systemd/system/stagebox-updown-watchdog-change.timer` | Deploy updown watchdog systemd units |
<!-- END GENERATED: installed-files -->
<!-- prettier-ignore-end -->

## Repository layout

Production Python and dashboard assets are under `src/stagebox`. Deployment lives
in `roles/` and `playbooks/`. Reviewed behaviour is under `specs/features`; adapters
and browser fixtures live in `tests/acceptance`. Native application regressions live
in `tests/app`, provisioning checks in `tests/power`, and device firmware checks in
`tests/shelly`.
