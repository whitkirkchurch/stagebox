import { EventEmitter } from "node:events";
import { assert, POWER_MQTT } from "../support.mjs";
export const report = (w, patch = {}, name = "lighting", metadata = {}) =>
  w.unit.send("stagebox_power_state_fn", {
    topic: `stagebox/power/${name}/state`,
    payload: { actual: false, session: "boot-1", sequence: 1,
      request: w.state(name)?.reply?.id, ...patch },
    ...metadata,
  });
export const link = (w, connected) =>
  w.unit.send("stagebox_power_state_fn", {
    topic: "mqtt-link",
    payload: connected,
  });
export const poll = async (w) => {
  w.unit.clear();
  await w.unit.send("stagebox_shelly_poll_fn", {});
};
export const due = async (w) => {
  if (w.state()) w.state().lastSent = null;
  await poll(w);
};
export const toggle = async (w, name = "lighting") => {
  w.unit.clear();
  await w.unit.send("stagebox_shelly_power_toggle_fn", {
    payload: { action: "togglePower", device: name },
  });
};
export const supplies = async (
  w,
  names = ["lighting", "hall"],
  independent = false,
) => {
  w.unit.global.get("stageboxSite").powerDevices = names.map((name, i) => ({
    name,
    label: i ? "Hall supply" : "Stage supply",
    topic: `stagebox/power/${name}`,
    lighting: !(independent && i),
    heartbeatMs: 60000,
  }));
  await w.ready();
  for (const name of names) w.setState({ on: true }, name);
};
export const independent = async (w) => {
  w.unit.global.get("stageboxSite").powerDevices[0].lighting = false;
  await w.ready();
};
export const orderedOff = (w) => {
  const hardware = w.unit
    .arrivals()
    .filter((id) => ["stagebox_qlc_ws_out", POWER_MQTT].includes(id));
  assert.ok(w.commands().length > 0);
  assert.ok(w.commands().every(([, s]) => s === 0));
  assert.deepEqual(hardware, [
    ...Array(w.commands().length).fill("stagebox_qlc_ws_out"),
    POWER_MQTT,
  ]);
  assert.equal(w.powerRequests().at(-1)?.on, false);
};
export function transport(w) {
  const events = new EventEmitter();
  const start = () => w.unit.recover();
  events.on("flows:started", start);
  start();
  return { events, start };
}
