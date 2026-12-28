# Ansible

## Control machine setup and SSH

First-time setup (virtualenv, inventory files, SSH key bootstrap) is the [quick start in the README](../README.md#quick-start). Run Ansible from **`.venv/bin/ansible-playbook`**, never a global install. `pre-commit install` is optional and matches CI. The collection installer reads the upstream Git tags pinned in `requirements.yml`.

Set `stagebox_admin_ssh_public_key` in `vars.yml` and keep `stagebox_ssh_pubkey_authentication: true` so hardening leaves pubkey auth enabled. If pubkey auth was disabled on the Pi, run `--tags hardening` once after bootstrapping the key.

## Shared inventory

The default inventory is the local `inventory/hosts.yml`. Copy
`inventory/pi.yml.example` for a Pi-only deployment or use
`inventory/hosts.yml.example` to see the optional device groups. Keep group and
host overrides alongside the selected inventory. Inspect host selection with
`.venv/bin/ansible-inventory --graph`.

An external inventory can use the provided adapter to map deployment device IDs
to records in a central inventory. The adapter reads host addresses from
`all.hosts` and uses the deployment's mapping to keep MQTT device IDs stable.
Treat `ansible-inventory --list` output as private because it can contain secrets.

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

Run `scripts/verify-pi.sh --vault-file=inventory/secrets/stagebox.vault` with the
same Vault password source as provisioning. It checks the Pi, Shelly plugs and
bulb HTTP and MQTT access. See [README](../README.md#7-post-install-checks).

## Tags

The **`display`** tag maps to role `display_power` (not a tag named `display_power`).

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

`update` is a second tag on the `common` role, not a separate role. The apt dist-upgrade it exists for only runs when `stagebox_apt_upgrade: true`.

Examples:

```bash
.venv/bin/ansible-playbook playbooks/site.yml -e @inventory/secrets/stagebox.vault --tags app
.venv/bin/ansible-playbook playbooks/site.yml -e @inventory/secrets/stagebox.vault --tags display,kiosk
.venv/bin/ansible-playbook playbooks/shelly.yml -e @inventory/secrets/stagebox.vault
.venv/bin/ansible-playbook playbooks/site.yml -e @inventory/secrets/stagebox.vault --skip-tags qlcplus
```

Shelly Gen2 plug WiFi / Bluetooth / default-off / **on-plug heartbeat script** provision is **`playbooks/shelly.yml`** (control machine → the plug in the `shelly` inventory group over HTTP); it is not part of `site.yml` — see [shelly.md](shelly.md).

Standalone IoTorero bulbs use [playbooks/tasmota.yml](../playbooks/tasmota.yml),
not the Shelly playbook or a `site.yml` device tag. It provisions the `tasmota`
group over local HTTP, one bulb at a time (`serial: 1`), explicitly loads the
private stagebox vars file, and loads shared common MQTT defaults without replacing
inventory overrides. Provision the Pi broker first with `site.yml --tags mqtt`;
its accounts and firewall lifecycle cover the union of Shellys and bulbs.
See [tasmota.md](tasmota.md) for factory-AP setup, credentials and recovery limits.

## CI

Pull requests run pre-commit for linting and static analysis, plus `ansible-playbook --syntax-check` with example inventory copied to `hosts.yml`. The independent `shelly-tests` and `power-tests` jobs run device firmware regression tests and power provisioning/verification tests. The `app-tests` job runs Python tests and strict mypy. The `acceptance` job runs the [behaviour acceptance and accessibility suites](behaviour-tests.md) on a shared runner. See `.github/workflows/ci.yml` and `.pre-commit-config.yaml`.

The `power-tests` job runs two pytest workers on one Actions runner, so the tests share one dependency install. The job allows 20 minutes for setup and tests, logs test progress, and reports the ten slowest tests when the suite finishes.

| Hook                  | Checks                                                                                                                                                                                                      |
| --------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| ansible-lint/yamllint | Roles, playbooks, YAML style                                                                                                                                                                                |
| prettier              | YAML, JSON, Markdown formatting                                                                                                                                                                             |
| zizmor                | GitHub Actions workflow security                                                                                                                                                                            |
| ruff                  | Python lint + format (`scripts/`, `roles/*/files`)                                                                                                                                                          |
| shellcheck            | Every shell script outside `enclosure/` (not covered yet); `*.sh.j2` templates are first rendered with role defaults + example inventory (`scripts/lint-shell.py`)                                          |
| role variables        | `scripts/check-role-variables.py`: one owner per variable; shared ones live in `roles/common/defaults`                                                                                                      |
| mypy                  | Strict application typing using the locked uv project environment                                                                                                                                           |
| uv lock               | Check dependency metadata against the canonical lock                                                                                                                                                        |
| Gherkin contracts     | `tests/acceptance/coverage.mjs`: valid Gherkin, unique scenario identities and reviewed contract snapshots                                                                                                  |
| eslint                | Dashboard JavaScript, QLC+ RGB scripts and repo scripts                                                                                                                                                     |
| generated docs        | `scripts/generate-docs.py`: rewrites the generated tables in `docs/` from role defaults, meta, `site.yml` and task files (fails if it changed anything; stage and rerun) and fails on broken relative links |

The published mypy hook uses `uv run --locked` with project dependencies; other hooks install their own environments.
