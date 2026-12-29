# Stagebox

Stagebox turns a Raspberry Pi and touchscreen into a control panel for venue
lighting and sound. Operators can select lighting looks and switch configured
supplies without opening the lighting editor. Technicians configure fixtures and
scenes in QLC+.

The [site playbook](playbooks/site.yml) applies a set of Ansible roles to the Pi.
It installs QLC+ for DMX output, the Stagebox controller and dashboard, and
Chromium in kiosk mode. Managed power supplies, USB and Bluetooth audio, remote
programming and health reporting are optional.

<img src="docs/images/home.png" alt="Stagebox home screen" width="250"> <img src="docs/images/lighting-scenes-active.png" alt="Independent stage and hall lighting controls" width="250">

## Getting started

Deploy a single Pi using a local inventory. The steps below use the included
Pi-only example and require no shared inventory, Vault or managed power plugs.

### 1. Prepare the Pi and control machine

- Use Raspberry Pi Imager to install **Raspberry Pi OS Desktop (64-bit,
  Bookworm)**. The default QLC+ package targets Bookworm arm64. See
  [QLC+ compatibility](docs/qlcplus.md#install-on-raspberry-pi) for other releases.
- Set a username, enable SSH and connect the Pi to the network. Connect the
  touchscreen and confirm you can log in over SSH. The login user needs sudo.
- On a Mac or Linux control machine, install
  [uv](https://docs.astral.sh/uv/getting-started/installation/), then run:

```bash
git clone https://github.com/whitkirkchurch/stagebox.git
cd stagebox
uv sync --locked --group dev
.venv/bin/ansible-galaxy collection install -r requirements.yml
```

### 2. Configure inventory and SSH

From the repository root, copy the example:

```bash
cp inventory/pi.yml.example inventory/hosts.yml
```

Set `ansible_host` to the Pi's address. Set both `ansible_user` and
`stagebox_kiosk_user` to the user created in Raspberry Pi Imager. Check that
Ansible selects `pi-stagebox` and install an SSH key:

```bash
.venv/bin/ansible-inventory --graph
ssh-keygen -t ed25519 -f ~/.ssh/stagebox_pi_ed25519 -C "stagebox ansible"
./scripts/bootstrap-ssh-key.sh
```

Load passphrase-protected keys into your SSH agent before running Ansible. If
you already have a working SSH key, set `ansible_ssh_private_key_file` to its
path and skip key generation and bootstrap. See
[Ansible and SSH hardening](docs/ansible.md#control-machine-setup-and-ssh)
before enabling UFW or disabling password login.

### 3. Deploy the Pi

```bash
.venv/bin/ansible-playbook playbooks/site.yml
```

The touchscreen should open the dashboard. On the Pi, check the controller with
`systemctl status stagebox` or open `http://127.0.0.1:1880/dashboard/home`.
The dashboard listens on loopback and VNC starts disabled. See
[network settings](docs/architecture.md#network) and [VNC](docs/vnc.md) for
management access. The lighting checks need the workspace and cues configured
in the next step.

### 4. Configure lighting for your venue

Save your QLC+ workspace at `files/qlcplus/wcc.qxw` on the control machine and
place any custom fixture definitions in `files/qlcplus/fixtures/`. Set
`app_dashboard_config` in `inventory/group_vars/stagebox/vars.yml` to match
your zones and fixture groups. Follow the [workspace setup](docs/qlcplus.md#workspace) and
[scene generation](docs/qlcplus-colour-cycle.md#workspace-generation) guides,
then run the site playbook again. Ansible keeps a timestamped backup when it
replaces an existing workspace on the Pi. Save Pi-side edits back to your
deployment before provisioning again.

Connect and test your DMX fixtures. For normal operation, run these commands on
the Pi as the kiosk user:

```bash
stagebox-mode qlc run
stagebox-mode screen dashboard
```

On the Pi, open the dashboard and confirm each zone responds. Check
`http://127.0.0.1:1880/stagebox/health` for missing cues or unavailable services.
See [operation modes](docs/operation-modes.md) for programming workflows and the
[configuration guide](docs/configuration.md) for optional hardware and secrets.

For automatic lighting, the full `scripts/verify-pi.sh --exercise` checks that Stage requests the Shelly, Main hall holds it past the idle delay, and the relay switches off after the last dependent zone stops. If the deployed dashboard includes Pillars, the full exercise reads each Tasmota bulb’s LED PWM duties to verify white with the Shelly off, white after the relay cutoff, and zero output after Pillars Off.

Allow around 15–20 minutes for the full exercise, depending on the configured watchdog. `--quick` skips LED PWM readback and longer recovery checks. Manual-power exercises restore the relay's starting state. Automatic-lighting exercises end with the exercised zones off and the Shelly idle.

## Try it without hardware

Generate [dashboard screenshots](docs/screenshots.md) or run the
[behaviour tests](docs/behaviour-tests.md) with simulated hardware. Both use
the real dashboard and require the project Python environment, Node.js 24
and Chromium.

## Documentation

| Task                                             | Guide                                                                                                                                                  |
| ------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Deploy, update or verify a Pi                    | [Ansible](docs/ansible.md), [configuration](docs/configuration.md), [variable reference](docs/variables.md)                                            |
| Configure fixtures, scenes or programming access | [QLC+](docs/qlcplus.md), [scene generation](docs/qlcplus-colour-cycle.md), [operation modes](docs/operation-modes.md), [VNC](docs/vnc.md)              |
| Set up audio or managed devices                  | [USB and Bluetooth audio](docs/audio.md), [Shelly power devices](docs/shelly.md), [Tasmota bulbs](docs/tasmota.md)                                     |
| Maintain the appliance                           | [Architecture](docs/architecture.md), [application](docs/application.md), [display and kiosk](docs/display-and-kiosk.md), [watchdog](docs/watchdog.md) |
| Build an enclosure or contribute                 | [Enclosure](enclosure/README.md), [contributing](CONTRIBUTING.md)                                                                                      |

## License

Stagebox is available under the [MIT license](LICENSE). Bundled Lato fonts have
their own [license and notices](src/stagebox/static/fonts/LICENSE.txt).
