# VNC

Remote desktop is disabled by default. Set `stagebox_enable_vnc: true` only on a
trusted management network. Supply a unique virtual-desktop password if using TigerVNC.

The `vnc` role configures three related ideas:

1. **Pi VNC** enabled via `raspi-config`
2. **wayvnc** on **5900** — mirrors the physical **`:0`** labwc session (what the touchscreen shows)
3. **TigerVNC** on **5901** — optional virtual **`:1`** Openbox desktop for QLC programming

RealVNC’s X11 “service mode” is disabled on Wayland when `stagebox_vnc_disable_realvnc_x11_service: true` so it does not bind **5900** instead of wayvnc.

## Ports

| Port | Service        | Session | Auth                                         |
| ---- | -------------- | ------- | -------------------------------------------- |
| 5900 | wayvnc         | `:0`    | Linux user (TLS may prompt)                  |
| 5901 | tigervncserver | `:1`    | Site-defined `stagebox_vnc_virtual_password` |

Programming uses **`tigervncpasswd`**, not RealVNC’s `vncpasswd` (port 5901 will not accept RealVNC password files).

With **`stagebox_vnc_virtual_resize_to_viewport: true`** (default), the `:1` desktop size follows the viewer window; **`stagebox_vnc_virtual_geometry`** is the initial size (default 1280×720).

## Clients

TigerVNC Viewer and RealVNC Viewer work. macOS Screen Sharing is often incompatible with wayvnc/TigerVNC security types.

## Without `stagebox-mode`

```bash
systemctl --user start stagebox-vnc-virtual.service
systemctl --user stop stagebox-vnc-virtual.service
```

`stagebox_vnc_virtual_autostart` defaults to **false**. After initial QLC setup you can set **`stagebox_vnc_virtual_enable: false`** and re-run `--tags vnc,hardening` to remove TigerVNC and the 5901 UFW rule.

## Checks

```bash
ss -tlnp | grep -E '5900|5901'
systemctl status wayvnc --no-pager
systemctl --user status stagebox-vnc-virtual.service --no-pager
raspi-config nonint get_vnc   # 0 = enabled
```

5901 refused → start programming via `stagebox-mode qlc program` or the user unit above. 5900 empty → confirm wayvnc and an active graphical login (lightdm autologin counts).
