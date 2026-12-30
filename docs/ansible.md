# Ansible

## Control machine setup and SSH

Follow [Getting started](../README.md#getting-started) for a standalone Pi.
Run Ansible from the project virtual environment. The collection installer uses
the Git tags pinned in [requirements.yml](../requirements.yml).

The SSH bootstrap helper installs the key selected by inventory and tests login.
To use the bootstrap playbook instead, set `stagebox_admin_ssh_public_key` in
your local site variables and run:

```bash
.venv/bin/ansible-playbook playbooks/bootstrap-ssh-key.yml --ask-pass
```

Keep `stagebox_ssh_pubkey_authentication: true`. Test key login from
`stagebox_admin_cidr` before enabling UFW or disabling SSH password logins.
Apply these changes with `playbooks/site.yml --tags hardening`.

## Shared inventory

The default inventory is `inventory/hosts.yml`. Use the
[Pi-only example](../inventory/pi.yml.example) for one Pi or the
[full example](../inventory/hosts.yml.example) for optional device groups.
Keep overrides in `group_vars` and `host_vars` beside the selected inventory.
Check host selection with `.venv/bin/ansible-inventory --graph`.
Keep `ansible-inventory --list` output private because it can contain secrets.

Use the [external deployment checkout](#external-deployment-checkout) to
resolve addresses from a central inventory. The adapter reads `all.hosts` and
uses the deployment's mapping to keep MQTT device IDs stable.

## External deployment checkout

A private deployment can select the shared Stagebox playbooks with two absolute
paths. Set `STAGEBOX_SITE_DIR` to the deployment directory and
`ANSIBLE_INVENTORY` to the deployment's inventory source. Ansible loads
`group_vars` and `host_vars` alongside that inventory. The Shelly and Tasmota
playbooks load shared site variables from
`${STAGEBOX_SITE_DIR}/inventory/group_vars/stagebox/vars.yml`.

An infrastructure-backed deployment can call
`inventory/infrastructure.sh` from its own inventory script. Set
`STAGEBOX_INFRASTRUCTURE_INVENTORY` to the central hosts file. The adapter
reads `${STAGEBOX_SITE_DIR}/inventory/infrastructure-map.yml` for the device
mapping. Give the playbooks the deployment Vault path with `-e @<path>` and
`verify-pi.sh` the same path with `--vault-file=<path>`.

Keep the workspace and custom fixtures under
`${STAGEBOX_SITE_DIR}/files/qlcplus/`. The QLC+ deployment and workspace helpers
use that location. Workspace PRs target the Git repository containing the
deployment directory. Use the site variables for the live
`app_dashboard_config` so its scene names match that workspace.

## Full site run

For an installation using Vault, supply its file explicitly and set
`ANSIBLE_VAULT_PASSWORD_FILE` to a protected local password source. The minimal
Pi-only example needs no Vault. Apply the Pi playbook first so the broker has
the accounts used by the device playbooks.

```bash
.venv/bin/ansible-playbook playbooks/site.yml -e @inventory/secrets/stagebox.vault
.venv/bin/ansible-playbook playbooks/shelly.yml -e @inventory/secrets/stagebox.vault
.venv/bin/ansible-playbook playbooks/tasmota.yml -e @inventory/secrets/stagebox.vault
```

Optional reboot at end (default off): `-e stagebox_reboot_after_run=true` or set in `vars.yml`. Handlers restart services; reboot is mainly for kernel/display stack changes.

## Verifying a run

For a standalone Pi with the default loopback listener, check the dashboard and
`http://127.0.0.1:1880/stagebox/health` on the Pi.

For a deployment with the dashboard reachable from the control machine, run
`./scripts/verify-pi.sh` for read-only checks of the Pi and configured devices.
The script uses SSH, Node.js and the Pi's inventory address to check the
dashboard. For Vault-backed deployments, pass `--vault-file=<path>` and use the
same Vault password source as provisioning. The verifier reads the encrypted
Vault directly and reports the failing Tasmota HTTP request, setting, or MQTT
status check without printing passwords.

During a maintenance window, use `--exercise` to test dashboard controls,
operation modes, power sequencing and recovery on real devices. The QLC+
programming check requires the virtual VNC desktop. It switches
outputs and briefly interrupts the broker and Stagebox. Run `npm ci` first.
Allow about 15 minutes for the full run, or add `--quick` to skip heartbeat and
fail-safe waits. Use `--device=<inventory-name>` to select a managed supply.

## Tags

Use the `display` tag to run the `display_power` role.

<!-- prettier-ignore-start -->
<!-- BEGIN GENERATED: tags -->
| Tag | Role | What it applies |
| --- | --- | --- |
| `common` | `common` | Baseline packages and apt hygiene for stagebox |
| `update` | `common` | Baseline packages and apt hygiene for stagebox |
| `vnc` | `vnc` | Enable Raspberry Pi OS RealVNC for remote QLC+ programming |
| `hardening` | `hardening` | SSH, unattended upgrades, and UFW for stagebox VLAN |
| `wifi` | `wifi` | Bounded automatic recovery of Pi WiFi through NetworkManager |
| `qlcplus` | `qlcplus` | Install QLC+ 5.2.x from pinned upstream deb |
| `mqtt` | `mosquitto` | Authenticated local MQTT broker for managed MQTT devices |
| `app` | `mosquitto` | Authenticated local MQTT broker for managed MQTT devices |
| `app` | `app` | FastAPI lighting and power controller with a native touchscreen dashboard |
| `display` | `display_power` | Disable OS sleep; blank the Wayland display with swayidle |
| `kiosk` | `kiosk` | Chromium kiosk for Stagebox dashboard |
| `watchdog` | `watchdog` | Periodic and health-change updown.io reporting with OK or newline-delimited failure bodies |
<!-- END GENERATED: tags -->
<!-- prettier-ignore-end -->

The `update` tag selects `common`. Set `stagebox_apt_upgrade: true` to run
its distribution upgrade task.

```bash
.venv/bin/ansible-playbook playbooks/site.yml --tags app
.venv/bin/ansible-playbook playbooks/site.yml --tags display,kiosk
```

Use the separate [Shelly](shelly.md) and [Tasmota](tasmota.md) playbooks after
provisioning the Pi broker.

## CI

The [CI workflow](../.github/workflows/ci.yml) runs pre-commit, Ansible syntax
checks, application and device tests, [behaviour tests](behaviour-tests.md),
accessibility checks and enclosure validation. See
[pre-commit configuration](../.pre-commit-config.yaml) for the hook list.
The generated-docs hook rebuilds reference tables and checks relative links.
