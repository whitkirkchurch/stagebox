# Watchdog (updown.io)

Optional **systemd timers** that report the box's health to updown.io. Disabled when **`stagebox_updown_ping_url`** is empty (default).

## Schedule

- First run **`stagebox_watchdog_boot_delay`** after boot (default **5min**) — allows Stagebox, QLC+, and kiosk to start
- A regular heartbeat every **`stagebox_watchdog_interval`** (default **6h**), whether healthy or unhealthy
- An extra report when local health changes between **OK** and **ERROR**, checked every **`stagebox_watchdog_check_interval`** (default **1min**, matching the health loop, after the previous check finishes)
- Ansible triggers one run when reporting is enabled or updated

Health-change reports do not reset the regular heartbeat schedule. Unchanged health
sends no extra ping unless a delivery is pending. Both timers share a lock and the
last successfully delivered state under `/run/stagebox-watchdog`. A pending marker keeps failed deliveries
eligible for retry on the next health-change check, including scheduled heartbeats
whose health matches the last delivered state. Retries send the current health;
successful delivery clears the marker. The status file is replaced atomically so
verification always sees a complete delivered state. State is cleared on reboot,
so the first check reports even if health matches the state before reboot.

Configure updown.io grace/interval **longer than the timer period** (e.g. **8h** grace for a 6h timer) so one missed cycle does not page you.

## Ping body and health decision

Every ping is an HTTP **POST** with **`Content-Type: text/plain`** and a body of
**`OK`** when healthy, or a newline-delimited list of failed checks when unhealthy,
with no trailing newline. Configure the updown.io check to require an exact
**`OK`** body so a failure list marks it unhealthy; missed pings still detect a powered-off box or a lost network connection.

`/usr/local/bin/stagebox-updown-watchdog.sh` calls **`stagebox-stack-health.sh show`**,
which requests **`GET /stagebox/health`**. The Python application's unified report
is the health decision for both the dashboard and the remote ping. It includes
QLC and cue availability, MQTT, every device's fresh status, sequencing faults, kiosk,
optional audio and a minute-by-minute internet check. See
[application health](application.md#http-and-dashboard) for check details.

The shell **`panel`** subcommand still checks dashboard mode, the kiosk unit and
Chromium independently for boot-guard recovery. Python calls this read-only check
through a sudo rule restricted to the exact `panel` argument. **`show`** and the
legacy **`app-qlc`** alias both consume the Python report; neither runs a second
set of health decisions. There is no recursive health request.

If any check fails, has not run yet, or has gone stale, each entry in the unified
report's `failures` list is sent on its own line, for example:

```text
QLC connection unavailable
MQTT connection unavailable
```

If Python is down or unresponsive, the body is `Stagebox health report unavailable`.
An invalid report produces `Stagebox health report invalid`. Recovery sends **`OK`**
on the next health-change check. The local status file remains **`OK`** or
**`ERROR`**; changes to the failure list while still unhealthy are included in the
next regular heartbeat.

This is **remote visibility**, not local panel recovery: the guard does not care if QLC+ is down. **`stagebox.service`** and **`stagebox-kiosk.service`** use systemd **`Restart=on-failure`** on the Pi.

Configure **`stagebox_stack_health_url`** in the kiosk role defaults (not the watchdog role).

## Verify on the Pi

```bash
/usr/local/bin/stagebox-stack-health.sh panel
/usr/local/bin/stagebox-stack-health.sh show
/usr/local/bin/stagebox-updown-watchdog.sh
journalctl -t stagebox-watchdog
systemctl status stagebox-updown-watchdog.timer
systemctl status stagebox-updown-watchdog-change.timer
sudo cat /run/stagebox-watchdog/status
```

Deploy: **`--tags app,kiosk,watchdog`**. The health route is part of the Python application.
