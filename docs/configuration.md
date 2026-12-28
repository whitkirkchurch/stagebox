# Configuration

Site settings can live in local `group_vars/stagebox/vars.yml` alongside
the selected inventory. See [external deployment checkout](ansible.md#external-deployment-checkout)
for keeping them in a private repository. Shared
deployment defaults live in `roles/common/defaults`; settings read by a single role
live in that role's defaults. The ownership hook checks this boundary.
[variables.md](variables.md) is generated from those sources.

Python validates configuration through `src/stagebox/config.py`. Shared device
defaults live in `src/stagebox/defaults.json`, which also supplies Ansible's heartbeat
interval. Deployment renders infrastructure settings into private site JSON; the
frontend consumes the backend's public model.

## Secrets

Keep secret values in the encrypted `inventory/secrets/stagebox.vault`.
The site and device variables reference its keys. Keep the Vault password in a
protected local source or password manager. Commit only encrypted Vault data
and configuration containing secret references. See the
[full site run](ansible.md#full-site-run) for how to load the Vault.

The application reads `/etc/stagebox/site.json`, mode `0640`; secrets are excluded
from public responses. There is no editor account or credential secret.

## Standalone bulb configuration

Keep IoTorero hosts in the separate `tasmota` inventory group, with a unique
`stagebox_tasmota_mqtt_password` per host in private inventory or Vault. The
MQTT account is `inventory_hostname`. The dedicated playbook loads shared Wi-Fi
settings from the site variables. The Tasmota group variables select the desired
web and MQTT passwords from the Vault by inventory name.

`tasmota_http_password` is the current admin password, defaulting to the desired
web password. Explicitly set it empty only for a factory-reset bulb; after a
partial run it may already be the desired password. Desired web/MQTT passwords
must be distinct random ASCII alphanumeric strings of 16–32 characters; the
SSID is alphanumeric, 2–32 characters, and WiFi password alphanumeric, 8–63.
Current HTTP authentication is separate: specials are URL-encoded, with a
32-character limit and no control characters.

Masked WiFi/MQTT password reads cannot establish equality. Use
`tasmota_rotate_passwords: true` to rotate them when SSID/broker identity is
unchanged, then return it to `false` for no-repeat steady runs. Initial setup
(including the HTTP address override) or SSID/broker identity drift seeds those
secrets. This differs from unconditional secret reapplication during deployment;
see [tasmota.md](tasmota.md) for setup, broker ordering and recovery.

## Dashboard settings

Zones, brightness levels, colours, labels and styles are defined in the repository
at `roles/app/defaults/main.yml` under `app_dashboard_config`. Ansible deploys that
configuration to `/etc/stagebox/dashboard.json` on every run; do not edit the Pi's
copy as a source of truth. Validate and test repository changes before deployment.
See [application.md](application.md) for the schema, upgrade and rollback.

Display settings remain documented in
[display-and-kiosk.md](display-and-kiosk.md#display-blanking-wayland).
