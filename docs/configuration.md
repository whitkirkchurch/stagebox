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
from public responses.

## Optional devices

Use the [full inventory example](../inventory/hosts.yml.example) and the
[site variables template](../inventory/group_vars/stagebox/vars.yml.example)
as references. See [Shelly power devices](shelly.md) for managed supplies,
[Tasmota bulbs](tasmota.md) for standalone bulb settings and credential
rotation, and [audio commissioning](audio.md) for USB and Bluetooth audio.

## Dashboard settings

Set `app_dashboard_config` in your local site variables to configure zones,
brightness, colours, labels and styles. See the starter configuration in
[the app role defaults](../roles/app/defaults/main.yml). Ansible replaces
`/etc/stagebox/dashboard.json` on every run, so make and test changes on the
control machine before deploying.
See [application.md](application.md) for the schema, upgrade and rollback.

`automaticLightingPower` enables scene-driven control of the configured lighting
supplies and is enabled in the shipped dashboard. Set
`requiresLightingPower: false` on any independently powered zone.
`lightingIdleSeconds` sets the delay after the last zone that uses the lighting
supply goes idle and defaults to 30 seconds. The [Pillars generator](operation-modes.md#patching-tasmota-bulbs-in-qlc)
enables automatic lighting power and marks Pillars independent in its generated
dashboard config.

Display settings remain documented in
[display-and-kiosk.md](display-and-kiosk.md#display-blanking-wayland).
