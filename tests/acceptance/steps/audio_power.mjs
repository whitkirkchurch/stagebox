import { scenario, assert, POWER_MQTT } from "../support.mjs";
import { report, poll, toggle, link, transport } from "../fixtures/power.mjs";
import { shelly } from "../fixtures/shelly.mjs";

const outputs = (w, name) => w.unit.seen(POWER_MQTT)
  .filter((m) => m.topic === `stagebox/power/${name}/set`).map((m) => JSON.parse(m.payload).on);
const only = (name, on) => (w) => {
  // Between bounded retries, the previously published target must still be in force.
  assert.equal(w.state(name).lastOn, on, `${name} has no matching request`);
  assert.equal(w.state(name).desired, on);
  assert.ok(outputs(w, name).every((value) => value === on), `${name} requested out of order`);
};
const audioState = (w) => w.unit.groupState(w.published().powerGroups[0]);
const caption = (text, enabled) => async (w) => {
  const button = (await w.buttons())[`Sound: ${text}`];
  assert.ok(button, text);
  assert.equal(button.enabled, enabled);
};
const advance = async (w, ms) => { w.clock.tick(ms); await poll(w); };
const rack = (w, on, session = "boot-1") => report(w, { actual: on, session, sequence: ++w.audioSequence }, "rack");
const speakers = (w, on) => report(w, { actual: on, sequence: ++w.audioSequence }, "speakers");
const start = (w) => toggle(w, "audio");
const rackOn = async (w) => { await start(w); await rack(w, true); };
const on = async (w) => {
  await rackOn(w);
  await advance(w, 2000);
  await speakers(w, true);
  assert.equal(audioState(w).pending, false);
};
const recovery = (w) => {
  only("speakers", false)(w);
  assert.ok(outputs(w, "rack").every((value) => value), "rack cut before speaker confirmation");
};
const finishRecovery = async (w) => {
  await speakers(w, false);
  await advance(w, 1999);
  assert.ok(outputs(w, "rack").every((value) => value));
  await advance(w, 1);
  only("rack", false)(w);
  await rack(w, false);
};
const cancelled = (w) => assert.equal(audioState(w).desired, false);
const onlySpeakersOff = async (w) => { await poll(w); only("speakers", false)(w); };
scenario("audio_power_background", [async (w) => {
  const site = w.unit.global.get("stageboxSite");
  site.powerDevices.push(...["rack", "speakers"].map((name) => ({
    name, label: name, topic: `stagebox/power/${name}`, lighting: false, heartbeatMs: 60000
  })));
  site.powerGroups = [{ name: "audio", label: "Sound", members: ["rack", "speakers"], delay_ms: 2000 }];
  w.audioSequence = 0;
  await w.ready();
  await rack(w, false);
  await speakers(w, false);
  w.unit.clear();
}]);
scenario("audio_power_001", [
  async (w) => { w.audioButtons = await w.buttons(); },
  (w) => {
    const power = Object.values(w.audioButtons).filter((b) => b.intent.action === "togglePower");
    assert.deepEqual(power.map((b) => b.intent.device), ["audio", "lighting"]);
    assert.ok(w.audioButtons["Sound: Turn power on"]);
  },
  (w) => w.gates(true)
]);
scenario("audio_power_002", [
  start,
  (w) => { only("rack", true)(w); only("speakers", false)(w); assert.deepEqual(w.commands(), []); },
  caption("Powering on", false),
  async (w) => { await rack(w, true); await advance(w, 1999); },
  only("speakers", false),
  (w) => advance(w, 1),
  only("speakers", true),
  (w) => speakers(w, true),
  caption("Turn power off", true)
]);
scenario("audio_power_003", [
  on, start,
  (w) => { only("speakers", false)(w); only("rack", true)(w); assert.deepEqual(w.commands(), []); },
  caption("Powering off", false),
  async (w) => { await speakers(w, false); await advance(w, 1999); },
  only("rack", true),
  (w) => advance(w, 1),
  only("rack", false),
  (w) => rack(w, false),
  caption("Turn power on", true)
]);
scenario("audio_power_004", [start, (w) => advance(w, 10000), only("speakers", false)]);
scenario("audio_power_005", [
  async (w) => {
    for (const device of ["rack", "speakers"]) {
      await w.unit.send("stagebox_shelly_power_toggle_fn", { payload: { action: "togglePower", device } });
      await w.unit.send("stagebox_power_publish_fn", { device });
    }
  },
  (w) => assert.deepEqual(w.powerRequests(), [])
]);
scenario("audio_power_006", [
  rackOn,
  async (w) => { await w.unit.send("stagebox_power_state_fn", { topic: "stagebox/power/speakers/online", payload: "false" }); await poll(w); },
  caption("Unreachable", false),
  (w) => assert.ok(w.unit.seen(POWER_MQTT).filter((m) => m.powerGroup).every((m) => JSON.parse(m.payload).on === false)),
  async (w) => { await speakers(w, false); await poll(w); },
  recovery, finishRecovery,
  async (w) => { await caption("Turn power on", true)(w); cancelled(w); }
]);
scenario("audio_power_007", [
  rackOn,
  async (w) => { w.clock.tick(1000); await rack(w, true, "reconnected"); await poll(w); },
  cancelled, onlySpeakersOff
]);
scenario("audio_power_008", [
  start, (w) => advance(w, 30000), cancelled,
  async (w) => {
    await w.unit.send("stagebox_health_fn", {});
    const body = w.unit.seen("stagebox_http_health_res").at(-1)?.payload;
    assert.match(body.powerGroups.audio.reason, /confirmation timed out/);
  }
]);
scenario("audio_power_009", [
  on,
  async (w) => {
    transport(w);
    await link(w, true);
    await rack(w, true);
    await speakers(w, true);
    await poll(w);
  },
  recovery, finishRecovery,
  async (w) => { await caption("Turn power on", true)(w); cancelled(w); }
]);
scenario("audio_power_010", [
  async (w) => { await start(w); w.oldAudioCommand = w.unit.seen(POWER_MQTT).find((m) => JSON.parse(m.payload).on); },
  (w) => link(w, false),
  (w) => assert.equal(w.unit.validCommand(w.oldAudioCommand), false)
]);
scenario("audio_power_011", [
  (w) => { w.rackPlug = shelly(2000); w.speakerPlug = shelly(); w.rackPlug.command(true); w.speakerPlug.command(true); },
  (w) => { w.rackPlug.advance(300); w.speakerPlug.advance(300); },
  (w) => { assert.equal(w.speakerPlug.actual(), false); assert.equal(w.rackPlug.actual(), true); },
  (w) => { w.rackPlug.advance(2); w.speakerPlug.advance(2); },
  (w) => assert.equal(w.rackPlug.actual(), false)
]);
scenario("audio_power_012", [
  rackOn,
  async (w) => { w.clock.setSystemTime(Date.now() + 3600000); await rack(w, true); await speakers(w, false); await poll(w); },
  only("speakers", false),
  (w) => advance(w, 2000),
  only("speakers", true)
]);
scenario("audio_power_013", [
  async (w) => { await rackOn(w); await advance(w, 2000); },
  async (w) => { await rack(w, false); await poll(w); },
  cancelled, onlySpeakersOff
]);
scenario("audio_power_014", [on, start, (w) => advance(w, 10000), only("rack", true)]);

const freshRecovery = async (w) => {
  await link(w, true);
  await rack(w, true);
  await speakers(w, false);
  await poll(w);
};
scenario("audio_power_015", [
  async (w) => { await rackOn(w); await advance(w, 2000); },
  (w) => link(w, false), freshRecovery, recovery,
  async (w) => { await advance(w, 10000); only("rack", true)(w); }
]);
scenario("audio_power_016", [
  on,
  async (w) => { await start(w); await speakers(w, false); await advance(w, 2000); only("rack", false)(w); },
  (w) => link(w, false), freshRecovery, recovery, finishRecovery,
  async (w) => { await caption("Turn power on", true)(w); cancelled(w); }
]);
scenario("audio_power_017", [
  start, start,
  async (w) => { assert.equal(audioState(w).desired, true); await poll(w); only("speakers", false)(w); }
]);
