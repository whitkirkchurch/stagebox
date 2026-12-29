import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import FakeTimers from "@sinonjs/fake-timers";
import { readFileSync } from "node:fs";
import {
  Before,
  BeforeAll,
  After,
  AfterAll,
  Given,
  setWorldConstructor,
  setDefaultTimeout,
} from "@cucumber/cucumber";
import { createUnit, qlcCommands, POWER_MQTT } from "./fixtures/unit.mjs";
import { checkContracts } from "./coverage.mjs";
import { closeBrowser } from "./fixtures/browser.mjs";
AfterAll(closeBrowser);
export { assert, qlcCommands, POWER_MQTT };
export const contracts = JSON.parse(
  readFileSync(new URL("contracts.json", import.meta.url)),
);
export const bindings = new Map();
const dispatch = new Map();
const escape = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
// Every sentence is bound explicitly. A contract snapshot makes edits fail coverage until reviewed.
export function scenario(id, actions) {
  const contract = contracts[id];
  assert.ok(contract, `Unknown scenario ${id}`);
  assert.equal(
    actions.length,
    contract.steps.length,
    `${id}: one action/assertion per sentence required`,
  );
  bindings.set(id, actions);
  contract.steps.forEach((sentence, index) => {
    const expression =
      "^" +
      sentence
        .split(/(<[^>]+>)/)
        .map((part) =>
          part.startsWith("<")
            ? "(" +
              [...new Set(contract.parameters[part.slice(1, -1)])]
                .map(escape)
                .join("|") +
              ")"
            : escape(part),
        )
        .join("") +
      "$";
    if (!dispatch.has(expression)) {
      const handlers = new Map();
      dispatch.set(expression, handlers);
      const handler = async function (...values) {
        const action =
          handlers.get(this.id) ?? handlers.get(this.feature + "_background");
        assert.ok(
          action,
          `Sentence has no binding for ${this.id}: ${sentence}`,
        );
        await action(this, ...values);
      };
      Object.defineProperty(handler, "length", {
        value: (sentence.match(/<[^>]+>/g) || []).length,
      });
      Given(new RegExp(expression), handler);
    }
    dispatch.get(expression).set(id, actions[index]);
  });
}
const defaults = JSON.parse(
  execFileSync(
    new URL("../../.venv/bin/python", import.meta.url).pathname,
    [new URL("fixtures/dashboard_config.py", import.meta.url).pathname, "--demo-help"],
    { encoding: "utf8" },
  ),
);
export const config = () => {
  const cfg = structuredClone(defaults);
  // The existing manual-power contracts exercise that supported configuration.
  cfg.automaticLightingPower = false;
  cfg.helpUrl = "https://example.invalid/help";
  cfg.zones[0].brightness.find((b) => b.id === "full").label = "Full on";
  cfg.zones[0].brightness.find((b) => b.id === "half").label = "Half on";
  cfg.zones[1].label = "Hall";
  cfg.zones[1].brightness[0].label = "Hall full";
  cfg.zones[1].colours.push({ id: "red", label: "Red", rgb: [255, 0, 0] });
  return cfg;
};
export const functions = (cfg) =>
  JSON.parse(
    execFileSync(
      new URL("../../.venv/bin/python", import.meta.url).pathname,
      [
        new URL("fixtures/dashboard_config.py", import.meta.url).pathname,
        "--functions",
      ],
      { input: JSON.stringify(cfg), encoding: "utf8" },
    ),
  );
export class World {
  constructor() {
    this.cfg = config();
    this.unit = createUnit();
    this.functions = functions(this.cfg);
    this.cleanup = [];
  }
  async ready() {
    this.functions = functions(this.cfg);
    await this.unit.boot({ config: this.cfg });
    this.unit.qlcOnline(this.functions);
    this.unit.global.set(
      "qlcFunctionById",
      Object.fromEntries(this.functions.map((name, i) => [i + 1, name])),
    );
    this.unit.plugState({ on: true });
  }
  async apply() {
    await this.unit.boot({ config: this.cfg });
  }
  async model() {
    await this.unit.buttons({ clear: false });
    return this.unit.seen("stagebox_ui_lighting").at(-1).payload;
  }
  async buttons() {
    return this.unit.buttons({ clear: false });
  }
  async request(action, fields = {}) {
    this.unit.clear();
    await this.unit.send("stagebox_lighting_action_fn", {
      payload: { action, ...fields },
    });
  }
  async select(label = "Full on") {
    this.before = await this.buttons();
    await this.unit.press(label);
  }
  commands() {
    return qlcCommands(this.unit);
  }
  powerRequests() {
    return this.unit
      .seen(POWER_MQTT)
      .filter((m) => m.topic.endsWith("/set"))
      .map((m) => {
        // Liveness request IDs are transport metadata, not operator power actions.
        const payload = JSON.parse(m.payload);
        delete payload.request;
        return payload;
      });
  }
  idFor(name) {
    return Number(
      this.unit.global.get("qlcFunctionByName")[name.toLowerCase()],
    );
  }
  commanded(name, on) {
    assert.ok(
      this.commands().some(
        ([id, state]) => id === this.idFor(name) && state === Number(on),
      ),
      `${name} ${on ? "start" : "stop"} absent: ${JSON.stringify(this.commands())}`,
    );
  }
  noActions() {
    assert.deepEqual(this.commands(), []);
    assert.deepEqual(this.powerRequests(), []);
  }
  async highlight(label, active = true) {
    const b = (await this.buttons())[label];
    assert.ok(b, label);
    assert.equal(b.active, active);
    assert.equal(b.color, active ? this.published().styles.active : this.published().styles.idle);
  }
  published() {
    return this.unit.global.get("stageboxDashboardSceneConfig");
  }
  diagnostic(pattern) {
    assert.match(
      [...this.unit.errors, ...this.unit.warnings].join("\n"),
      pattern,
    );
  }
  state(name = "lighting") {
    return this.unit.global.get("stageboxPower")?.[name];
  }
  setState(patch, name = "lighting") {
    this.unit.plugState(patch, name);
  }
  async gates(enabled) {
    const buttons = await this.buttons();
    for (const label of ["Full on", "All off", "Off"])
      if (buttons[label]) assert.equal(buttons[label].enabled, enabled, label);
  }
}
BeforeAll(function () {
  checkContracts();
  for (const id of Object.keys(contracts))
    assert.ok(bindings.has(id), `${id}: no implementation`);
});
setWorldConstructor(World);
setDefaultTimeout(40000);
Before(async function ({ pickle }) {
  this.id = pickle.tags
    .map((t) => t.name.slice(1))
    .find((t) => /^\w+_\d{3}$/.test(t));
  assert.ok(this.id);
  this.feature = contracts[this.id].feature;
  this.clock = FakeTimers.install({ now: 1000000, toFake: ["Date", "hrtime"] });
  this.cleanup.push(() => this.clock.uninstall());
  await this.ready();
});
After(async function () {
  for (const cleanup of this.cleanup.reverse()) await cleanup();
});
