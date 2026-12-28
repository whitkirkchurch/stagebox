# QLC+

## Install on Raspberry Pi

QLC+ v5 is not in stock Bookworm arm64 apt. Default **`qlcplus_install_method: download`** fetches a pinned `.deb` (`qlcplus_deb_url` / `qlcplus_deb_sha256` in `roles/qlcplus/defaults/main.yml`). Alternatives: **`copy`** (`files/qlcplus/`), **`obs`** (amd64). Skip: `--skip-tags qlcplus`.

On Pi OS **Trixie**, Qt dependencies may need a matching build; if QLC+ fails at launch, use a Trixie-aligned deb from QLC+ reserved builds.

The upstream package has no systemd unit. The **`qlcplus`** role installs a **user** service (`qlcplus5`) running `qlcplus-qml` with **`--web`** when `qlcplus_web_enable: true` (default port **9999**).

```bash
systemctl --user status qlcplus5
ss -tlnp | grep 9999
```

## Web API and Stagebox

- HTTP UI: `http://127.0.0.1:9999/` on the Pi
- WebSocket: `ws://127.0.0.1:9999/qlcplusWS` (see [application.md](application.md))

UFW does **not** expose 9999 on the VLAN when enabled — only localhost and on-box processes use it.

Set `qlcplus_web_enable: false` or `qlcplus_web_auth: true` in `vars.yml` if you need different behaviour.

## Workspace

- Default path: **`qlcplus_workspace_path`** → `~/Desktop/wcc.qxw` (via `qlcplus_workspace_desktop_file`)
- The **qlcplus** role copies `files/qlcplus/wcc.qxw` to that path when the file exists in the repo, and skips it when `qlcplus_workspace_path` is empty. A differing Pi-side file is first backed up next to it (`wcc.qxw.<n>.<timestamp>~`), and show mode restarts only if the file changed (never while programming on `:1`)
- Show and program launchers pass **`--open`** when the file exists (`stagebox-qlcplus-show.sh`, `stagebox-qlcplus-programming.sh`)

Supply the site workspace at `files/qlcplus/wcc.qxw` in the deployment directory. The packaged `demo.qxw` uses synthetic fixtures and backs the public regression tests. Programming over VNC saves to the Pi’s Desktop copy, so run `propose-qlc-workspace.sh` before the next playbook run; otherwise Ansible replaces those changes with the repo copy (the old file is kept as a timestamped backup). The scripts below work out the Pi-side location the way the role does, from `vars.yml` over the role defaults (so a custom `stagebox_kiosk_user`, `stagebox_qlc_service_user` or `qlcplus_workspace_path` is honoured), using the PyYAML in `.venv`. They stop with an error if the path is empty (no workspace) or uses a template other than plain variable references.

| Command                                             | What it does                                                                                                                |
| --------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| `scripts/sync-qlc-workspace.sh pull [FILE]`         | Copy the Pi’s workspace to `files/qlcplus/wcc.qxw` (or `FILE`)                                                              |
| `scripts/sync-qlc-workspace.sh push`                | Copy `files/qlcplus/wcc.qxw` to the Pi without a playbook run; then `stagebox-mode qlc run` to reload                       |
| `scripts/sync-qlc-workspace.sh pull-fixtures [DIR]` | Copy the Pi’s custom fixture definitions to `files/qlcplus/fixtures/` (or `DIR`), removing any that are no longer on the Pi |
| `scripts/propose-qlc-workspace.sh`                  | Pull the workspace and fixtures from the Pi into a temporary worktree of `origin/main`, then commit, push and open a PR     |
| `scripts/propose-qlc-workspace.sh --dry-run`        | Same, but print the PR description (including added, removed and renamed functions) and publish nothing                     |

After programming on the Pi, run `propose-qlc-workspace.sh` from your site deployment to keep its workspace and fixture definitions in step. It does nothing when they already match.

For an [external deployment checkout](ansible.md#external-deployment-checkout),
the role and helpers use its workspace and fixtures. The proposal script
opens the PR in the deployment repository.

### Custom fixtures

Fixture definitions you add on the Pi (QLC+ **Fixture Editor**) are saved to `~/.qlcplus/fixtures/*.qxf` (`qlcplus_fixtures_user_dir`). The repo copies live in `files/qlcplus/fixtures/`, and the **qlcplus** role installs every `*.qxf` there to that directory on each run, restarting show mode only if one changed (never while programming on `:1`). Ansible never deletes a fixture from the Pi; `pull-fixtures` and `propose-qlc-workspace.sh` mirror the Pi’s set into git, including removals.

## Show vs program (QLC runtime)

| Mode           | Display | How it runs                                                                                                      |
| -------------- | ------- | ---------------------------------------------------------------------------------------------------------------- |
| **Run (show)** | `:0`    | User unit **`qlcplus5`**, Qt **offscreen** on Wayland — no QLC window on the touchscreen; DMX and web API active |
| **Program**    | `:1`    | QLC+ via **`stagebox-qlcplus-programming.sh`** on TigerVNC; for editing the workspace                            |

Switching between these is **`stagebox-mode qlc run|program`** — see [operation-modes.md](operation-modes.md).

Entering program mode stops only the show-mode `qlcplus5` service; the Chromium kiosk and idle blanking carry on. A playbook run does not switch back to show mode while programming is active; see [Ansible deploy](operation-modes.md#ansible-deploy).

In run mode, Stagebox monitors the current QLC show log for Enttec USB bulk-write
failures. It attempts one guarded `qlcplus5` restart per fault, then requires a
fresh QLC run with no further USB errors and a healthy WebSocket before restoring
lighting controls. Persistent errors leave lighting unavailable until a later
manual QLC restart passes verification. Programming mode is never restarted by
this monitor. It cannot verify DMX signal beyond the USB interface; check the
physical DMX chain if QLC reports healthy output but fixtures do not respond.

At each show launch, the launcher atomically writes a small `.log.launch` record
next to the show log, with its file identity, header offset and unique launch
header. Each probe validates that header and reads at most 1 MiB of the current
run's tail; it never scans the accumulated log history. Missing or stale records,
replaced logs and truncated headers fail closed until a fresh launch supplies
matching evidence. Deploy the QLC launcher with the application recovery helper;
changing the launcher requests a show-mode restart and preserves programming mode.

Automatic recovery, deployment restarts and both `stagebox-mode qlc` commands hold the same kernel
lock throughout their checks and service changes. Recovery uses `try-restart`,
so it cannot start an inactive show service. The common role provisions
`stagebox_qlc_mode_lock` in a root-owned directory with a root-owned, read-only
file for callers (including kiosk); do not move it under a user-writable
directory or delete it while Stagebox is running. Locks release when the holder
exits, including after a crash; the file itself persists across deploys and reboots.
Failed user-systemd queries (including a missing session bus) are monitor
failures, not evidence that QLC is intentionally inactive. Lighting remains
unavailable until monitoring returns and output passes fresh verification.

Monitor-only outages remain recoverable on the same QLC launch after 60 seconds
of clean scans with a healthy WebSocket, even if verification is interrupted for
more than 180 seconds. The 180-second hard-latch timeout applies only to genuine
QLC restarts.

The fixed-purpose recovery helper bounds lock waits and child commands to five
seconds. Cancelling a probe or shutting down Stagebox terminates and reaps the
helper and its child commands, preventing an abandoned request from restarting
QLC later. This does not undo a service restart already accepted by systemd.

**3D design view** is **not supported** on the Pi programming desktop (TigerVNC **`:1`**). **`stagebox-qlcplus-programming.sh`** passes **`--no3d`** by default (`qlcplus_programming_disable_3d`); use 2D design views over VNC.

## Hall brightness and colour (workspace)

Each lighting zone has a QLC fixture group and separate brightness and colour
functions. Their names are generated from zone configuration rather than manually
mapped in the dashboard. See [workspace generation](qlcplus-colour-cycle.md#workspace-generation).

The Stage group contains fixtures **1** and **9**; the Hall group contains fixtures
**2–7** in their existing matrix order. Stage Half/Full write only dimmers (**127**
and **255**), and Stage White writes warm RGB (**255, 214, 153**). Hall Full writes
dimmers; Hall White and every mixer preset write RGB. Zone Off stops both layers;
other zones continue independently. Regenerate the workspace whenever configured
brightness levels, colours or mixer availability change.
