// Compatibility vocabulary for the unchanged acceptance assertions; all decisions execute Python.
import { spawn, execFileSync } from "node:child_process";
import { createInterface } from "node:readline";
import { AfterAll } from "@cucumber/cucumber";
const python = new URL("../../../.venv/bin/python", import.meta.url).pathname;
const script = new URL("python_unit.py", import.meta.url).pathname;
let worker;
const pending = [];
function rpc(data) {
  if (!worker) {
    worker = spawn(python, [script], { stdio: ["pipe", "pipe", "inherit"] });
    createInterface({ input: worker.stdout }).on("line", line => pending.shift()?.resolve(JSON.parse(line)));
    worker.on("exit", code => { for (const request of pending.splice(0)) request.reject(Error(`Python adapter exited ${code}`)); });
  }
  return new Promise((resolve, reject) => {
    pending.push({ resolve, reject });
    worker.stdin.write(JSON.stringify(data) + "\n");
  });
}
AfterAll(async () => {
  if (worker) {
    const exited = new Promise(resolve => worker.once("exit", resolve));
    worker.stdin.end();
    await exited;
  }
});
export const POWER_MQTT = "stagebox_power_mqtt";
export const QLC_WEBSOCKET = "stagebox_qlc_ws_out";
const elapsedMs = () => Number(process.hrtime.bigint() / 1000000n);
export const qlcCommands = unit => unit.seen(QLC_WEBSOCKET)
  .filter(m => m.payload.startsWith("QLC+API|setFunctionStatus|"))
  .map(m => m.payload.split("|").slice(2).map(Number));
export function createUnit({ devices = [{ name: "lighting", label: "Lighting", topic: "stagebox/power/lighting", heartbeatMs: 60000, lighting: true }] } = {}) {
  let globals = { stageboxSite: { pin: "1234", powerDevices: devices }, stageboxMqttConnected: true };
  let flow = {}, queue = [], paused = false;
  const records = [], errors = [], warnings = [], statuses = [];
  const global = { get: key => key === "stagebox" ? { dashboard_config: config => absorb(runSync({ config })) } : globals[key], set: (key, value) => { globals[key] = value; } };
  const clear = () => { records.length = 0; };
  const data = extra => ({ globals, flow, queue, paused, now: Date.now(), elapsed: elapsedMs(), ...extra });
  const absorb = result => {
    if (result.error) { errors.push(result.error); throw Error(result.error); }
    globals = result.globals;
    flow = result.flow;
    queue = result.queue;
    records.push(...result.records);
    errors.push(...result.errors);
    return result;
  };
  const run = async extra => absorb(await rpc(data(extra)));
  const runSync = extra => {
    const result = JSON.parse(execFileSync(python, [script], { input: JSON.stringify(data(extra)) + "\n", encoding: "utf8" }));
    return result;
  };
  const unit = {
    global, errors, warnings, statuses,
    flowFor: () => ({ get: key => flow[key], set: (key, value) => { flow[key] = value; } }),
    seen: id => records.filter(r => r.id === id).map(r => r.msg),
    arrivals: () => records.map(r => r.id), clear,
    send: (id, msg) => run({ id, msg }),
    pauseQlc: () => { paused = true; }, queuedQlc: () => queue.length,
    rebuildQlc: () => { queue = []; },
    drainQlc: (count) => run({ operation: "drain", ...(Number.isFinite(count) ? { count } : {}) }),
    recover: () => absorb(runSync({ operation: "recover" })),
    groupState: group => runSync({ operation: "groupStatus", group }),
    validCommand: msg => runSync({ operation: "validCommand", msg }),
    async boot({ config } = {}) { await run({ config }); clear(); },
    qlcOnline(names) {
      global.set("stageboxQlcConnected", true);
      global.set("qlcFunctionByName", Object.fromEntries(names.map((n, i) => [n.toLowerCase(), i + 1])));
      global.set("qlcObservedCues", Object.fromEntries(names.map(n => [n.toLowerCase(), false])));
    },
    plugState(patch, name = devices[0]?.name) {
      const { on, lastSeen = Date.now(), lastSent, ...rest } = patch;
      // Existing setup timestamps use wall time; translate them to the native deadline clock.
      const elapsed = elapsedMs();
      globals.stageboxPower = { ...(globals.stageboxPower || {}), [name]: {
        desired: true, actual: on ?? true, reachable: true, pending: false, session: "boot-1", sequence: 0,
        lastSeen, lastSeenElapsed: elapsed - (Date.now() - lastSeen),
        lastSent: lastSent ? elapsed - (Date.now() - lastSent) : null,
        lastQueried: null,
        lastOn: null, preFail: false, lastConfirmed: null, reply: null,
        retiredSessions: [], interlock: false, barrier: null, ...rest,
      } };
    },
    async buttons({ clear: forget = true } = {}) {
      await unit.send("stagebox_scene_ui_sync_fn", {});
      const sections = unit.seen("stagebox_ui_lighting").at(-1).payload.sections;
      if (forget) clear();
      return Object.fromEntries(sections.flatMap(s => s.buttons).map(b => [b.label, b]));
    },
    async press(label) {
      const button = (await unit.buttons())[label];
      if (!button) throw Error(`no button labelled "${label}"`);
      if (!button.enabled) return { pressed: false, button };
      const id = button.intent.action === "togglePower" ? "stagebox_shelly_power_toggle_fn" : button.intent.action === "showHelp" ? "stagebox_help_show_fn" : "stagebox_lighting_action_fn";
      await unit.send(id, { payload: button.intent });
      return { pressed: true, button };
    },
  };
  return unit;
}
