# Stagebox

Stagebox gives volunteers a touchscreen to control lights, sound and power. It
was built for Whitkirk Community Centre, where the setup cost around £300 for
the job we would otherwise have bought a roughly £3,000 commercial system to do.

It runs on 64-bit Raspberry Pi OS Desktop with labwc/Wayland, QLC+ 5, FastAPI
and a Chromium kiosk. See the [dashboard screenshots](docs/screenshots.md),
[enclosure and hardware dimensions](enclosure/README.md) or
[contribution guide](CONTRIBUTING.md).

<img src="docs/images/home.png" alt="Stagebox home screen" width="250"> <img src="docs/images/lighting-scenes-active.png" alt="Independent stage and hall lighting controls" width="250">

## Documentation

Maintainer docs live under **`docs/`** (Ansible, architecture, runtime behaviour — not touchscreen operator guides). New to the repo: start with [architecture](docs/architecture.md).

| Doc                                               | Contents                                                 |
| ------------------------------------------------- | -------------------------------------------------------- |
| [behaviour-tests.md](docs/behaviour-tests.md)     | Executable Gherkin, fixtures and known gaps              |
| [screenshots.md](docs/screenshots.md)             | Dashboard images and public asset hosting                |
| [architecture.md](docs/architecture.md)           | Services, users, ports, touch → Stagebox → QLC+          |
| [ansible.md](docs/ansible.md)                     | Inventory, bootstrap, tags, CI                           |
| [configuration.md](docs/configuration.md)         | `vars.yml`, ownership, secrets                           |
| [variables.md](docs/variables.md)                 | Every variable and default (generated)                   |
| [application.md](docs/application.md)             | Python services, configuration and migration             |
| [audio.md](docs/audio.md)                         | Limited USB output and stereo calibration                |
| [qlcplus.md](docs/qlcplus.md)                     | QLC+ install, workspace, web API                         |
| [operation-modes.md](docs/operation-modes.md)     | `stagebox-mode` (qlc + screen axes)                      |
| [vnc.md](docs/vnc.md)                             | wayvnc vs TigerVNC                                       |
| [display-and-kiosk.md](docs/display-and-kiosk.md) | Blanking, wake shield, kiosk                             |
| [watchdog.md](docs/watchdog.md)                   | updown.io and `/stagebox/health`                         |
| [shelly.md](docs/shelly.md)                       | MQTT devices, Power gate, local fail-safe                |
| [tasmota.md](docs/tasmota.md)                     | Standalone IoTorero bulbs, HTTP setup and MQTT isolation |

## Quick start

Use a spare Pi and a Mac or Linux control machine on the same network. The pinned
QLC+ build targets Bookworm arm64. Check the
[QLC+ compatibility notes](docs/qlcplus.md#install-on-raspberry-pi) before choosing
a different OS release.

### 1. Flash and boot the Pi

1. Use **Raspberry Pi Imager** (or equivalent) with **Raspberry Pi OS (64-bit) Desktop**.
2. In imager options: set **hostname**, **username/password**, **timezone**, and enable **SSH** (password auth is fine for the first hour).
3. Connect **Ethernet** (or configure Wi‑Fi in imager). Boot the Pi.
4. Find its IP (`ping hostname.local`, router DHCP list, or `arp -a`).
5. SSH once to confirm login: `ssh youruser@<pi-ip>`.

`stagebox_kiosk_user` and `ansible_user` in inventory **must match** this Linux user (example uses `pi`; Pi Imager may create a different name).

### 2. Clone the repo on your control machine

```bash
git clone https://github.com/whitkirkchurch/stagebox-public.git stagebox
cd stagebox
uv sync --locked --group dev
.venv/bin/ansible-galaxy collection install -r requirements.yml
```

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) first. Python dependencies and tool groups are declared in `pyproject.toml` and resolved in `uv.lock`.

Ansible is only in **`.venv/bin/`** — use that path for all playbooks below.

### 3. Inventory and variables

Copy the Pi-only inventory and set the Pi address and login user.

```bash
cp inventory/pi.yml.example inventory/hosts.yml
.venv/bin/ansible-inventory --graph
```

The dashboard binds to loopback, and remote desktop is disabled by default. For
remote access on a trusted management network, see
[network architecture](docs/architecture.md#network) and [VNC](docs/vnc.md).
Leave UFW off until key-based SSH works from the management subnet.

Use [the full example inventory](inventory/hosts.yml.example) and
[site variables template](inventory/group_vars/stagebox/vars.yml.example) to add
Shelly or Tasmota devices. Keep local credentials in a protected Vault. A private
repo can supply the entire site through an
[external deployment checkout](docs/ansible.md#external-deployment-checkout).

### 4. SSH key for Ansible

```bash
ssh-keygen -t ed25519 -f ~/.ssh/stagebox_pi_ed25519 -C "stagebox ansible" -N ""
```

Install the public key on the Pi (password prompted once):

```bash
./scripts/bootstrap-ssh-key.sh
```

The script reads the selected Ansible inventory and uses `ssh-copy-id`, then tests login directly with the new key.

Alternative — key in `vars.yml` first, then:

```bash
# Paste contents of ~/.ssh/stagebox_pi_ed25519.pub into stagebox_admin_ssh_public_key
.venv/bin/ansible-playbook playbooks/bootstrap-ssh-key.yml --ask-pass
```

Verify key login: `ssh -i ~/.ssh/stagebox_pi_ed25519 youruser@<pi-ip>`.

### 5. Run the site playbook

```bash
.venv/bin/ansible-playbook playbooks/site.yml
```

The first run installs QLC+, the dashboard and locked runtime dependencies. Add
`-e @/absolute/path/to/site.vault` when your configuration uses Vault variables.
See [application migration](docs/application.md#upgrade-and-rollback) for existing installations.

Optional reboot at the end:

```bash
.venv/bin/ansible-playbook playbooks/site.yml -e stagebox_reboot_after_run=true
```

Re-run is idempotent. Tag reference: [docs/ansible.md](docs/ansible.md).

### 6. QLC+ workspace and modes

Supply your own QLC+ workspace at `files/qlcplus/wcc.qxw` or in the private deployment. The role backs up a differing workspace on the Pi before replacing it. The checked-in `demo.qxw` is synthetic and is used by the test suite. See [workspace configuration](docs/qlcplus.md#workspace).

**Normal live show** on the touchscreen (after the workspace is on the Pi):

```bash
stagebox-mode qlc run
stagebox-mode screen dashboard
```

Use **`stagebox-mode`** on the Pi (or over SSH). **`qlc`** (run or program) and **`screen`** (dashboard or desktop) are separate axes; Stagebox is not toggled by this tool.

With [VNC configured](docs/vnc.md), edit a workspace while the kiosk stays up: `stagebox-mode qlc program`, connect to **5901**, save, then `stagebox-mode qlc run`. What each command starts and stops, and the other workflows, are in [docs/operation-modes.md](docs/operation-modes.md). QLC+ install and API: [docs/qlcplus.md](docs/qlcplus.md). VNC: [docs/vnc.md](docs/vnc.md).

### 7. Post-install checks

`scripts/verify-pi.sh` checks the Pi and any configured plugs and bulbs. Pass
`--vault-file=/absolute/path/to/site.vault` if your deployment uses a Vault. It is
read-only by default. Add `--exercise` to also drive the unit: it switches QLC+
and the screen between their modes, and presses the real dashboard buttons to
turn the plug on and off, start scenes, and check the unreachable-plug, heartbeat
and fail-safe behaviour (it briefly blocks a device's MQTT connection with
`iptables` and stops Stagebox and the broker). The lights go on and off and the
screen blanks, so never run it during a show. The plug returns to its starting
state afterwards. Select a device with `--device=<inventory-name>` when testing
multiple supplies. The full run takes about fifteen minutes because of the
heartbeat and fail-safe waits. Add `--quick` to skip those. Run `npm ci` at the
repository root first to install the browser test dependencies.

| Check                      | Command / URL                                                                                    |
| -------------------------- | ------------------------------------------------------------------------------------------------ |
| Application service        | `systemctl status stagebox` on the Pi                                                            |
| Dashboard (kiosk target)   | `http://127.0.0.1:1880/dashboard/home` on the Pi                                                 |
| QLC+ web (localhost on Pi) | `http://127.0.0.1:9999`                                                                          |
| Health endpoint            | `curl -s http://127.0.0.1:1880/stagebox/health` on the Pi                                        |
| User services              | `systemctl --user status qlcplus5 stagebox-kiosk stagebox-display-blank-wayland` (as kiosk user) |

On the Pi, turn off **Settings → Screen blanking** in Raspberry Pi OS if it conflicts with `display_power` (second `swayidle`). See [docs/display-and-kiosk.md](docs/display-and-kiosk.md).

When SSH from `stagebox_admin_cidr` is stable, set **`stagebox_enable_ufw: true`** in `vars.yml` and run `.venv/bin/ansible-playbook playbooks/site.yml --tags hardening`.

To edit scenes or upgrade an installation, see [docs/application.md](docs/application.md).

## What gets installed

[docs/architecture.md](docs/architecture.md) describes what each role owns, the services it runs and the files it installs. Role tags are in [docs/ansible.md](docs/ansible.md#tags).

## CI

Pull requests run pre-commit, playbook syntax checks, unit tests and behaviour acceptance tests in CI; see [docs/ansible.md](docs/ansible.md#ci).

## Try it without hardware

Install the Python dependencies as above, then use Node.js 24 and Chromium to
run the [behaviour suite](docs/behaviour-tests.md) or
[generate demo screenshots](docs/screenshots.md). The browser fixtures exercise
the actual dashboard through simulated hardware interfaces.

## License

Stagebox project files are available under the [MIT license](LICENSE).
Bundled Lato fonts have their own [license and notices](src/stagebox/static/fonts/LICENSE.txt).
