# Behaviour acceptance tests

The 257 scenarios in [`specs/features`](../specs/features/) expand into 361 executable cases. The Gherkin describes operator-visible behaviour; the Python adapter maps existing assertions onto production service boundaries. Reviewed contracts include the Main hall colour mixer alongside the existing static colour-cycle scenes.

Run from the repository root, using Node.js 24, the project Python venv and Chromium:

```bash
uv sync --locked --group dev
npm ci
npm test --prefix tests/acceptance
```

JavaScript tooling uses npm workspaces and one root lock; both browser suites use
the single Playwright version declared in the root `package.json`.

Set `CHROME_PATH` if Chromium is installed somewhere other than `/usr/bin/chromium`. Alternatively, install the Playwright browser with `cd tests/acceptance && npx playwright-core install --with-deps chromium`, then use the executable path returned by `require('playwright-core').chromium.executablePath()`.

`npm test` runs every case with two Cucumber workers and writes one combined
`tests/acceptance/results.json`. Each worker owns its application adapters, browser
and local server; scenarios within a worker run sequentially. Both workers share
one dependency installation. For serial debugging, use
`npm test --prefix tests/acceptance -- --parallel 0`.
Every unmet scenario, setup/cleanup error, or missing or ambiguous binding fails
the run; there are no allowlisted failures. `npm run test:strict --prefix
tests/acceptance` invokes Cucumber directly.

CI runs acceptance and accessibility in sequence on the same runner with one
dependency install. Each suite uploads its own results even if the other fails.
Acceptance also generates the documentation screenshots. Publication waits for
both browser suites and all other CI checks to pass.

The first-wake-touch regression (`display_003`) holds the touch through a dashboard round trip before releasing it, so it covers the event timing that previously allowed a scene click through the shield. `display_004` checks that the shield receives a touch at the maintenance status-bar position.

`display_013` combines the rendered panel-wake script with the real dashboard. It completes the first touch before and after panel wake while the blank marker still exists, checking that wake restores power without reopening the shield or causing a lighting action.

To run one behaviour:

```bash
npm test --prefix tests/acceptance -- --tags @lighting_002
```

## What executes

- **Service cases:** production Python lighting, power and configuration services. QLC commands and power publishes are recorded at their external boundaries. Each scenario gets fresh application state. A fake clock drives application deadlines.
- **Shelly cases:** the actual provisioned JavaScript, with simulated Shelly switch, MQTT callbacks and monotonic timers. Switch failures, reconnects and external output changes are controllable.
- **Browser cases:** real FastAPI, rendering production HTML, CSS and JavaScript in Chromium at 720 × 1280. Pointer events, PIN entry, navigation, QR decoding and layout use the real UI. QLC reports are injected at its input boundary; privileged helper commands are recorded.
- **Colour mixer cases:** real option rows, immediate scene changes, aggregate highlighting, Back navigation, unavailable combinations and lighting power-cycle defaults. Missing presets remain diagnostic without blocking working Lights controls or access to alternatives. Python regressions retain all 48 combinations and delayed-report cases, and independently model QLC output to verify convergence through White/Mixed round trips, rapid option changes, lost commands, stale polls, reconnects with changed IDs and missing targets. Transport tests verify obsolete queued transitions are skipped and stalled status scans reconnect safely. Preferred selections remain authoritative after controller changes; untouched layers still reflect external changes. Adapter JSON round trips preserve desired state, observations and pending commands.
- **Host-script cases:** actual Ansible-rendered scripts and the deployment handler, with install/runtime paths relocated into a disposable tree. External service, display and network commands are simulated. The guard's Python code uses a recording GTK adapter to check window flags, message selection and event swallowing.

No physical QLC installation, Shelly or Pi is needed. These checks establish application decisions and requested actions. They do not establish physical light output, real MQTT timing, HDMI behaviour, or GTK stacking in labwc. Use [`verify-pi.sh`](../scripts/verify-pi.sh) and physical touchscreen checks for that acceptance layer.

The hardware exercise checks that MQTT outages disable the power controls and that
desired ON recovers automatically when connectivity returns. While Stagebox or
the broker is stopped, fail-safe checks read the relay directly over diagnostic
HTTP rather than depending on MQTT state reports. Normal operation checks still
use fresh MQTT confirmations; power actions go through the dashboard.

## Maintaining bindings

[`contracts.json`](../tests/acceptance/contracts.json) is a reviewed snapshot of each scenario's sentences and outline values. [`steps`](../tests/acceptance/steps/) supplies one action or assertion per sentence. Exact sentences and enumerated example values are registered with Cucumber; there is no generic fallback that silently passes unimplemented steps. Startup checks require every scenario and background to have a binding.

After changing a scenario, review its implementation and regenerate the snapshot:

```bash
node tests/acceptance/coverage.mjs --update
npm test --prefix tests/acceptance
```

Pre-commit runs linting and static analysis, including the coverage hook that rejects unreviewed scenario edits, duplicate identities and invalid Gherkin. CI runs the complete suite on pull requests, including stacked branches, and uploads the Cucumber results. Lighting and fail-safe contracts run in Gherkin; native Python regressions additionally cover bootstrap, transport lifecycle, bounded session history and shutdown barriers. Provisioning and device firmware checks run separately in the independent CI `power-tests` and `shelly-tests` jobs (see [local commands](application.md#application-behaviour-tests)). The deployed-dashboard layout command shares its assertions with the acceptance runner.
