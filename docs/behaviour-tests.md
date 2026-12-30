# Behaviour acceptance tests

The [Gherkin scenarios](../specs/features/) cover operator-visible behaviour
using the production services and simulated hardware.

Run from the repository root, using Node.js 24, the project Python venv and Chromium:

```bash
uv sync --locked --group dev
npm ci
npm test --prefix tests/acceptance
```

Set `CHROME_PATH` to your Chromium executable if it is outside
`/usr/bin/chromium`. To install the Playwright browser, run
`npx playwright-core install chromium`.

The suite uses two Cucumber workers and writes `tests/acceptance/results.json`.
Each case requires an explicit step binding. For serial debugging, add
`-- --parallel 0` to the test command.

To run one behaviour:

```bash
npm test --prefix tests/acceptance -- --tags @lighting_002
```

## What executes

- **Service cases:** production Python lighting, power and configuration services. QLC commands and power publishes are recorded at their external boundaries. Each scenario gets fresh application state. A fake clock drives application deadlines.
- **Shelly cases:** the actual provisioned JavaScript, with simulated Shelly switch, MQTT callbacks and monotonic timers. Switch failures, reconnects and external output changes are controllable.
- **Browser cases:** real FastAPI, rendering production HTML, CSS and JavaScript in Chromium at 720 × 1280. Pointer events, PIN entry, navigation, QR decoding and layout use the real UI. QLC reports are injected at its input boundary; privileged helper commands are recorded.
- **Host-script cases:** actual Ansible-rendered scripts and the deployment handler, with install/runtime paths relocated into a disposable tree. External service, display and network commands are simulated. The guard's Python code uses a recording GTK adapter to check window flags, message selection and event swallowing.

Use the [Pi deployment checks](ansible.md#verifying-a-run) and a physical
touchscreen to verify fixture output, MQTT timing, HDMI blanking and labwc
window stacking.

## Maintaining bindings

[`contracts.json`](../tests/acceptance/contracts.json) is a reviewed snapshot of each scenario's sentences and outline values. [`steps`](../tests/acceptance/steps/) supplies one action or assertion per sentence. Exact sentences and enumerated example values are registered with Cucumber; there is no generic fallback that silently passes unimplemented steps. Startup checks require every scenario and background to have a binding.

After an approved scenario change, review its implementation and regenerate the snapshot:

```bash
node tests/acceptance/coverage.mjs --update
npm test --prefix tests/acceptance
```

The pre-commit coverage hook rejects unreviewed scenario edits, duplicate
scenario IDs and invalid Gherkin. See [application behaviour tests](application.md#application-behaviour-tests)
for related unit and accessibility checks.
