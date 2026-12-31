# Python application and native dashboard

The `stagebox` system service runs FastAPI and serves the dashboard's HTML,
CSS, JavaScript and [bundled fonts](../src/stagebox/static/fonts/README.md).
The kiosk opens `/dashboard/home`.

## Configuration

Set `app_dashboard_config` in your site variables to define zones, the Help URL
and the dashboard appearance. Start from the
[app role defaults](../roles/app/defaults/main.yml) and update the matching QLC+
workspace with the configuration. Ansible replaces `/etc/stagebox/dashboard.json`
on each run. On the Pi, validate the installed configuration and reload it with:

```bash
sudo /opt/stagebox/venv/bin/python -c 'from pathlib import Path; from stagebox.config import Configuration; Configuration.load(Path("/etc/stagebox/dashboard.json"), Path("/etc/stagebox/site.json"))'
sudo systemctl restart stagebox
```

Each zone has an `id`, `label`, QLC `fixtureGroup` name, `brightness` options,
`colours` and an optional `defaultColour` (White by default). Brightness options
have stable IDs, human-readable labels and percentages from 1 to 100. A static
colour has an RGB triple; a mixer has its default option choices:

```json
{
  "zones": [
    {
      "id": "hall",
      "label": "Main hall",
      "fixtureGroup": "Hall uplights",
      "brightness": [{ "id": "full", "label": "Full", "level": 100 }],
      "colours": [
        { "id": "white", "label": "White", "rgb": [255, 255, 255] },
        { "id": "mix", "label": "Mixed", "mixer": {} }
      ]
    }
  ]
}
```

Empty mixer defaults mean Rainbow / Random / Individual (`mixed`) / Fade / Fast.
Available choices and palette colours are defined once in `cycles.py`.
`functions.py` enumerates the expected QLC functions from validated configuration;
the generator, integrity hook, runtime control and health report share it.
Names use stable zone and option IDs, so changing labels does not rename functions.
Typed configuration models own defaults and validation; device defaults remain in
`defaults.json`.

The starter configuration provides independent Stage and Main hall zones. Each has
exclusive brightness and colour layers. Brightness controls occupy one row, with
Off first and levels in ascending order. Stage offers Off, Half and Full; its sole
warm White colour is automatic, with no colour row. Main hall offers Off and Full,
plus a Colour row with White and Mixed. More labelled brightness levels can be
configured without frontend changes.

Off stops both layers in its zone while retaining colour preference and mixer
options. Choosing a colour or changing mixer options while Off updates preference
only. Selecting brightness restores that preference, initially White. Brightness
changes preserve colour animation; colour changes preserve brightness. A lighting
power cycle leaves every zone Off, resets colour preference to White and restores
mixer defaults. Back from the mixer changes navigation only.

See [workspace generation](qlcplus-colour-cycle.md#workspace-generation) for fixture
requirements, generation and the pre-commit integrity check.

## Site configuration

Ansible renders `/etc/stagebox/site.json` from private inventory. It contains the
maintenance PIN, named supplies and groups, MQTT credentials, QLC URL and fixed
host helper paths. It is root-owned, readable by the service group, and mode `0640`.
Set `app_maintenance_pin` in inventory, not dashboard JSON. The browser receives
only the public control model, never the PIN or MQTT password.

Shared ports, service names and heartbeat settings belong to `roles/common/defaults`.
Role-specific paths and bootstrap settings belong to `roles/app/defaults`.

Optional USB audio uses a private PipeWire server and a mandatory stereo limiter.
The PIN-protected maintenance panel offers a repeatable stereo reference and a stop
button, with no volume controls. See [audio commissioning](audio.md).

## QLC integration rules

`LightingService` separates desired output, observed controller state and pending
commands. Selecting a scene sets the desired cues for its layer; one reconciler
stops unwanted cues and starts missing ones, with brightness started first and stopped
last. Highlights show the preferred selection. Once selected, a layer stays under
dashboard control until application restart, including an explicit Off selection.
Untouched layers reflect direct QLC changes and can adopt an external mixer preset.

`QlcClient` owns one reconnecting WebSocket using the Functions API. Cue IDs and
observations are discarded on disconnection; desired output survives and is
reconciled after rediscovery. Obsolete queued transitions are skipped before
sending. Fresh status polls confirm commands and retry differences; anonymous
notifications cannot acknowledge a newer selection. Polling runs every two minutes;
if an individual request goes unanswered for 30 seconds, its connection is reopened
to discard late replies safely. Confirmed matching cues are not restarted. In
automatic mode, a supply outage preserves scene requests so they can resume.
All off cancels those requests and resets colour preferences and mixer choices.
With a manual supply switch, a power cycle resets both the preferences and the
desired output.
If queue recovery discards a status request, the scan retains a deadline for
reconnection, including when the request had not reached the wire. Repeated
interruptions cannot extend that deadline indefinitely.
When a DMX monitor outage drops a queued, unsent transition, only its matching
pending revision and stale observation are discarded. Desired output is retried
after recovery without requiring a reconnect; sent and newer revisions are preserved.

## Power

`PowerService` separates desired output from fresh confirmed output. Retained,
duplicate and obsolete reports cannot establish fresh contact. Clean QoS 0 MQTT
sessions have no application offline queue. Commands are checked against current
intent and device session at the publication boundary.

`DeviceState` owns contact evidence, request correlation and retry scheduling.
One immutable `DeviceStatus` is calculated from that evidence and the current
monotonic time. Health checks, power controls, group sequencing and transport
validation consume the same status, so contact expiry and pre-fail are effective
even before the next housekeeping tick. The pending reply stores its original
start time and the current attempt together; unrelated output reports update
actual state without extending confirmed contact. Configuration refresh preserves
the live MQTT connection and existing device evidence.

The controller sends expected state every 30 seconds by default; each plug replies
with actual state. Plugs also report connection and relay changes, without a periodic
report timer. Read-only state requests discover sessions after controller restarts
and retry unreachable devices at the heartbeat interval without renewing their watchdogs.

Replies must echo the current request ID within five seconds of publication
(`replyTimeoutMs`, default 5000). A missed reply enters pre-fail and shows **Retrying**
while assertions retry every five seconds. Desired and confirmed state remain intact.
A timely current reply recovers automatically; unrelated or obsolete reports cannot
reset the deadline. After two heartbeat periods without confirmed contact, the device
is unreachable and only read-only discovery probes continue. `/stagebox/health`
exposes `preFail` and the shared system check explains when a reply is overdue.

Heartbeat cadence, contact expiry, PIN cooldown and group sequencing use monotonic
elapsed time; wall time is retained only for public contact timestamps and diagnostics.

Lighting shutdown sends all QLC stops through a paced queue before a generation-tagged
release permits mains OFF. An interrupted queue invalidates its barrier; the next
tick arranges fresh stops. While cue IDs are unknown, ON assertions can maintain
supply without replacing desired OFF. MQTT delivery runs independently of the paced
QLC queue and coalesces pending requests to the latest per device. The shutdown
release still passes through the QLC queue before an OFF request can be published;
all requests are validated again when sent. `PowerGroups` sequences independent loads in
configured ON order and reverse OFF order, using fresh confirmation and monotonic
delays. The Shelly watchdog remains independent of Python, the broker and dashboard.

## HTTP and dashboard

`GET /api/state` supplies the control model; `GET /api/events` streams updates.
`POST /api/actions` accepts operator intents and applies service decisions.
Mixer actions use `openMixer` with a `scene` ID, or `setMixerOption` with `scene`,
`field` and `value`. Fields are `palette`, `order`, `layout`, `transition` and
`speed`; values use the lowercase canonical choices (`mixed` for Individual).
Scene labels and cue names are also accepted and resolved to a scene ID before
remembering the client's mixer, so refreshing preserves the selected zone.
Snapshots include `mixerSections` for the client's selected mixer; the selected
options are shared across clients while navigation remains per client.
Unavailable controls cannot be bypassed with direct HTTP requests. Maintenance
sessions are isolated by HTTP-only browser-session cookies. Active event streams
keep their server session alive; disconnected sessions expire after an hour of
inactivity. Active clients are preserved when the session limit is reached. Restart requires a verified PIN and
subsequent server-side confirmation. The PIN is convenience gating on the lighting
LAN, not a replacement for network access controls.

Power buttons omit redundant page names when there is a single supply control on
the page. Turn power on has a green fill. Turn power off, zone Off and Home All off
have a bold red border and neutral fill. A selected zone Off
keeps its blue highlight inside that border. Changing, unknown and unreachable
power controls stay neutral. The text always states the action or condition.

The touchscreen home page links to separate Sound and Lighting controls, Help,
and the all-off action. Help returns directly to Home without issuing hardware
commands.

When a service is unavailable, its Lighting or Sound page has a 75% black blind
with an opaque message and an 8px Gaussian blur over the underlying controls,
which cannot be clicked or focused. Back and the maintenance status bar remain
usable. The blind adds no page height and clears automatically when the service
recovers without changing pages.
During a Sound outage, the blind also covers Disconnect device and Cancel pairing.
Losing contact with sound power retains the current phone connection and saved
bonds while the receiver rejects new pairing and reconnection. An existing window keeps its
normal timeout. Back does not cycle power or change the connection; authorized
Maintenance cleanup remains available.
Lighting availability follows controller readiness and lighting-supply health. Sound
availability follows its supplies, sequencing and configured audio-output health.
The Lighting controls health check covers every expected brightness, static colour
and mixer function. A missing function makes the overall health endpoint return
503 and names the fault. Working controls and zone Off remain usable; unavailable
selections are disabled. The fault clears on rediscovery, immediately on reconnect
or at the next two-minute refresh.
When the QLC DMX monitor sees an Enttec USB bulk-write failure in the current
show-mode log, it marks lighting unavailable and attempts one guarded restart of
`qlcplus5`. It then requires a new QLC run, a clean log and a connected controller
for one minute before restoring controls. A repeated output error, failed restart
or missing new run latches a hard failure; no restart loop is attempted. A later
manual QLC restart can recover the monitor after the same clean verification.
Temporary scan failures also disable lighting, but do not create a hard output
latch: restored valid scans begin a fresh one-minute clean verification, even
before the first launch marker was observed. A first USB write error during that
monitor-only verification still gets the single guarded restart. Missing scans,
inactive run mode or any controller disconnect reset that clean interval, even
if the controller reconnects and rediscovers its cues between monitor probes.
The monitor does not restart QLC while programming mode is active. The health
check cannot verify light at the fixtures; it detects QLC's reported USB write
failure only.
The PIN-protected Maintenance screen also offers **Restart QLC** when this
monitor is configured. The operator confirms the brief lighting interruption;
the same guarded helper refuses the request outside live run mode. Lighting is
disabled before the request, including when it was healthy. System checks shows
the shared recovery monitor waiting for a new launch marker and one minute of
clean, connected, ready evidence before restoring lighting controls. If the
current launch marker cannot be read, the request fails closed without restarting.
The backend owns these availability decisions and Bluetooth action permissions;
the dashboard only renders them. Output health makes the power controls available,
while restored gain, mute intent and confirmed mains readiness separately gate
playback and new Bluetooth connections. A failed Maintenance gain restore therefore
cannot hide power-on after the output probe recovers. Following power contact loss,
the existing ordered recovery turns speakers off before the rack and leaves Sound
off until the operator turns it on again.
Intentional power-off, normal power sequencing and unrelated internet or kiosk
faults do not obscure working services. Lighting retains the configured
`qlcUnavailableMessage` as its explanation.

`GET /stagebox/health` returns 200 only when every configured check passes, or 503
with `failures`, a comma-separated `summary`, and the full `checks` list. Existing
QLC, power and power-group diagnostic fields remain available. The dashboard uses
the same report: green **OK** or a red comma-separated list of failures. The
PIN-protected Maintenance panel links to **System checks**, listing each check,
its status, details and last check time.

Checks cover QLC contact and cue availability, DMX output recovery, MQTT and fresh
reports from every configured supply, power-group sequencing faults, the kiosk,
optional limited USB audio, and internet connectivity. Intentional supply OFF is healthy. Kiosk, audio
and internet probes run immediately at startup and every minute; missing results
or results over 90 seconds old fail health. Connection and supply checks read the
live runtime state without opening extra hardware connections or sending commands.
DMX command dispatch uses the same recovery phase and probe freshness as the
health report, so an overdue check also disables lighting commands already queued.
A restored monitor must pass a fresh minute of verification. Dashboard configuration
refreshes preserve health observations and existing recovery faults.
Probe exceptions fail that check while other checks and subsequent runs continue;
application shutdown still cancels the loop.

Audio health also includes live gain-restoration failures, even when the limited
output graph passes its probe. Successful restoration clears the fault; deliberate
mute or supply OFF does not itself fail health.

Internet probes try `https://connectivitycheck.gstatic.com/generate_204`, then
`https://cp.cloudflare.com/generate_204` if needed. Either exact HTTP 204 response
passes; redirects and captive-portal pages do not. Each request has a three-second
deadline for the entire attempt, including connection, TLS and response headers,
so a slow primary leaves time for the fallback. Each background check has an
eight-second deadline. Site configuration
can override `internet_check_urls` with other HTTPS 204 endpoints (set
`app_internet_check_urls` in Ansible inventory). This checks
outbound DNS/TLS/HTTPS reachability; the updown ping separately verifies delivery to
the monitor. See [watchdog](watchdog.md) for scheduled and health-change reporting.

Local-only `POST /stagebox/blank/on` and `/off` preserve display hooks.
The wake shield consumes the complete first touch before dismissing, including its
release click, and accepts Enter or Space. Maintenance entry remains a five-second
pointer hold on the status footer, followed by PIN entry.
Page navigation moves focus to the heading, and state updates retain focus on
headings, buttons and links when they remain available. Late responses cannot roll back newer streamed
state. Display sleep gates loopback kiosk clients;
LAN clients retain their own navigation and controls while the panel sleeps. Browser disconnection disables controls until state is received again.

Enabled buttons give immediate touch feedback with a pressed highlight and a
short ripple from the tap position, without waiting for a server response.
Keyboard activation centres the ripple. Reduced-motion preferences keep the
pressed highlight and suppress the animation. This acknowledges the input;
scene highlights and status messages still report the resulting state.

Dashboard surface, text and status colours are defined together in
`src/stagebox/static/dashboard.css`. Error and connection text use lighter colours
than the red/green button fills so both uses retain readable contrast. The status
bar uses 18px text at the default browser size. Configurable scene colours remain
in dashboard JSON; check text contrast when changing those overrides.

## Upgrade and rollback

Schedule a maintenance window and save QLC workspace edits through the normal
capture workflow. Rename these private inventory overrides if present:

| Old variable                        | Replacement                    |
| ----------------------------------- | ------------------------------ |
| `stagebox_nodered_port`             | `stagebox_app_port`            |
| `nodered_dashboard_maintenance_pin` | `app_maintenance_pin`          |
| `qlcplus_web_port`                  | `stagebox_qlc_port`            |
| `kiosk_nodered_wait_attempts`       | `kiosk_app_wait_attempts`      |
| `kiosk_nodered_wait_delay_seconds`  | `kiosk_app_wait_delay_seconds` |

Remove editor secrets and flow-seeding overrides. Run the complete site playbook so
kiosk, firewall and watchdog references also change. The `app` tag includes the
broker for subsequent application-only updates.

Before upgrading from the old layers/scenes schema, back up dashboard JSON and the
QLC workspace. Convert dashboard configuration to zones, preserving site labels,
styles and Help settings; configure a fixture group for each zone. Validate the
new configuration and regenerate/check the workspace using that same JSON before
installing either. Unknown custom mappings require an explicit operator decision.
The repository ships only the new schema: there is no automatic conversion or
legacy configuration parser. Ansible deploys the repository dashboard JSON and
validates it before stopping the old service. Keep a Pi-side backup for reference
until the conversion has been verified.

To roll back the zones conversion, check out the previous release on the control
machine, restore its inventory variable names, and run that release's full site
playbook. Its repository dashboard configuration and matching QLC workspace are
deployed together. The previous Python application requires its `layers`/`scenes`
JSON; retain the saved pre-conversion Pi configuration as a recovery reference.

For a rollback to a Node-RED release, its role reinstalls the runtime; restore saved
flows if necessary without forcing starter flows. Verify the dashboard and physical
devices before returning the box to use.

## Accessibility checks

Run `npm run test:a11y` after installing the test dependencies and Chromium.
The checks reuse the hardware-isolated acceptance runtime, including the shipped
scene choices and demo power supplies. External requests are blocked.
CI runs them after the behaviour suite in the required `acceptance` job and
uploads a separate JUnit report, axe findings (including items requiring manual
review) and screenshots of failing checks.
Font checks load every declared Lato weight and inspect Chromium's rendered faces
to catch silent fallback fonts.

Scene buttons expose their running state with `aria-pressed` and the existing
highlight. Zone Off buttons display “Off”. Lighting controls have accessible names containing
the zone, layer and option, such as “stage brightness half” and “main hall colour mixed”. Disabled
scenes have a shared explanation, and concise status regions announce connection
changes and requests without making the whole dashboard a live region. Help has
a normal link alongside its QR code. `helpUrl` accepts HTTP(S) URLs or an empty
string to omit the link and QR code.

At the 720×1280 touchscreen's normal text size, every regular user-facing page
must fit entirely inside the viewport above the fixed footer. The layout
check measures the footer's actual height and fails on vertical overflow,
horizontal overflow, or content beneath the bar. Scrolling content into view does
not satisfy this check. The wake shield must cover the full viewport.

Only Maintenance, System checks and Restart confirm may scroll. PIN entry must
fit without scrolling. Maintenance buttons and links must remain reachable above
the footer. Separate accessibility reflow checks at 320 CSS pixels and 200% text size
allow vertical scrolling so enlarged content remains accessible.

Run `npm test --workspace tests/dashboard -- http://<pi>:1880` for the shared layout
checks against a live dashboard (`CHROME_PATH` selects a Chromium executable).
By default it visits Home, Sound, Lights, Help and PIN entry using supported
navigation. Set `STAGEBOX_MAINTENANCE_PIN` in the environment to authenticate the
checker's own session and include Maintenance, System checks and Restart confirm.
It clears the PIN and authorization afterwards. A missing PIN reports those pages
as not checked; an incorrect PIN or page mismatch fails the run.

The live checker audits outage blinds when they are present on Sound or Lights.
If its local session is asleep, it checks only the wake shield and reports the
other pages as not checked. It never wakes the screen or changes hardware.
The isolated `test:a11y` suite exercises every page and controlled unavailable and
wake-shield state without a Pi or maintenance credentials. It also checks the
three-zone Pillars layout at 720×1280, including when the Shelly is off or
unreachable, and verifies that the live checker exits with a failure for an
oversized Lighting page.

Actionable buttons and links must meet Stagebox’s 44×44 CSS-pixel target
policy, which is stricter than the WCAG AA minimum. The small status footer and
its five-second pointer hold are intentional accessibility exceptions: there is
no Maintenance button or keyboard alternative for entry. The footer reserves its
measured height, and compact control grids adapt to the available width.

Automation complements keyboard, VoiceOver/TalkBack and device voice-control
checks. It does not establish that announcements, names or physical text sizes
are useful to an operator.

## Application behaviour tests

```bash
uv sync --locked --group dev
node --test tests/shelly/*.test.mjs
.venv/bin/pytest -n 2 --dist=worksteal tests/power
uv run --locked pytest
uv run --locked mypy
uv run --locked pre-commit run --all-files
npm test --prefix tests/acceptance
```

Python regressions and the unchanged Gherkin suite exercise the production application.
Shelly checks execute the provisioned device firmware. No test loads the previous
application or dashboard. See [behaviour-tests.md](behaviour-tests.md) for hardware coverage limits.

Runtime and tooling dependencies are declared in `pyproject.toml` and resolved in
`uv.lock`. Ansible deploys both and runs `uv sync --locked --no-dev --no-editable`
against the Pi's system Python; development groups are never installed on the Pi.
Both the application and development tooling require Python `>=3.13,<3.14`.
The control-machine interpreter is pinned to `3.13.16` in `.python-version`.
Renovate preserves the compatibility range and requires Dependency Dashboard approval
before creating PRs for Python major or minor updates; patch updates retain normal automation.
The published mypy hook runs through uv with the locked application libraries and
stubs, and the published uv hook checks that the lock matches the project metadata.

## Operator pages

Home has double-height Sound and Lights buttons, followed by a separated standard All off button.
Sound contains the sound power control. Lights shows the scene controls and a
separate Off action per zone. Stage and Main hall request their shared supply when
selected and release it after 30 seconds of idle time. Independently powered zones
such as Pillars leave the shared supply alone.
Starting and retry feedback appears inside the selected brightness button. The
button grid and Back row keep their positions while this feedback changes.
Sound, Lights, Help and Maintenance use the same Back label to return Home.
Back stays in a shared footer row above the status bar, including while content
scrolls. The row is hidden on pages without Back. Content and keyboard scrolling
reserve the footer's measured height so it cannot cover controls.
The maintenance PIN screen shares the Maintenance heading and page-title styling.
The Lighting outage blind never redirects Home or Sound.
Home All off requests both power shutdown sequences, including during startup or an outage. Speakers switch off
before the rack; lighting retains the QLC stop barrier. Repeated shutdown requests do not restart the audio delay.

Sound also displays a no-PIN pairing window and the connected phone's identity. The receiver is
named Stagebox. Phones remain remembered after disconnecting, with only one
active connection allowed. Maintenance includes Bluetooth **Forget all devices** for deleting all
saved pairings; this action requires an authorized Maintenance session.
Powering sound off fades the shared output before asynchronously stopping phone playback,
disconnecting all devices and running ordered speaker/rack power-off. See [USB audio and Bluetooth](audio.md).
