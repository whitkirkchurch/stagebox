import { scenario, assert } from "../support.mjs";
import {
  report,
  link,
  poll,
  due,
  toggle,
  supplies,
  independent,
  orderedOff,
  transport,
} from "../fixtures/power.mjs";
const display = async (w) => {
  w.rendered = await w.model();
};
const on = (w) => w.setState({ on: true });
const off = (w) => w.setState({ on: false, desired: false });
const ready = (w) =>
  assert.equal(w.unit.global.get("stageboxQlcConnected"), true);
const disconnect = (w) => w.unit.global.set("stageboxQlcConnected", false);
const noCues = (w) => w.unit.global.set("qlcFunctionByName", {});
const noLighting = (w) => assert.deepEqual(w.commands(), []);
const noPower = (w) => assert.deepEqual(w.powerRequests(), []);
const requested = (on) => (w) => assert.equal(w.powerRequests().at(-1)?.on, on);
const desired = (on) => (w) => assert.equal(w.state().desired, on);
const gated = (w) => w.gates(false);
const enabled = (w) => w.gates(true);
const unavailable = (w) => w.setState({ reachable: false });
const offline = async (w) => {
  await w.unit.send("stagebox_power_state_fn", {
    topic: "stagebox/power/lighting/online",
    payload: "false",
  });
};
scenario("power_001", [
  // no supply is configured
  async (w) => {
    w.unit.global.get("stageboxSite").powerDevices = [];
    await w.ready();
  },
  // the lighting controller is ready
  ready,
  // Lighting is displayed
  display,
  // no Power section is shown
  (w) => assert.ok(!w.rendered.sections.some((s) => s.id === "power")),
  // lighting is not gated by supply state
  enabled,
]);
scenario("power_002", [
  // named supplies are configured
  (w) => supplies(w),
  // Lighting is displayed
  display,
  // Power is the first section
  (w) => assert.equal(w.rendered.sections[0].id, "power"),
  // each supply has its own button in configuration order
  (w) =>
    assert.deepEqual(
      w.rendered.sections[0].buttons.map((b) => b.intent.device),
      ["lighting", "hall"],
    ),
]);
scenario("power_003", [
  // a reachable lighting supply is settled off
  off,
  // I select its Turn power on control
  (w) => w.select("Turn power on"),
  // its desired power becomes on
  desired(true),
  // it is requested to turn on
  requested(true),
  // no lighting scene is started
  noLighting,
]);
scenario("power_004", [
  // the controller is ready
  ready,
  // a lighting supply has been asked to turn on but is still confirmed off
  (w) => w.setState({ actual: false, desired: true, pending: true }),
  // Lighting is displayed
  display,
  // scene, layer Off and All off controls are disabled
  gated,
  // that supply's toggle is disabled
  async (w) => assert.equal((await w.buttons())["Powering on"].enabled, false),
  // Help is enabled
  async (w) => assert.equal((await w.buttons()).Help.enabled, true),
]);
scenario("power_005", [
  // the controller is ready
  ready, // all other lighting supplies are on, reachable and settled
  on, // the remaining supply confirms the requested on state
  (w) => report(w, { actual: true }), // scene, layer Off and All off controls become enabled
  enabled,
]);
scenario("power_006", [
  // the controller is ready
  ready,
  // a reachable lighting supply is settled on
  on,
  // I select its Turn power off control
  (w) => w.select("Turn power off"),
  // all available controller cues are requested to stop before the supply is requested off
  orderedOff,
  // scene controls are disabled immediately
  gated,
]);
scenario("power_007", [
  // the controller is ready and a lighting supply is on
  on,
  // power off is selected
  async (w) => {
    w.unit.pauseQlc();
    await toggle(w);
  },
  // stop requests have been sent but the controller has not confirmed completion
  async (w) => {
    await w.unit.drainQlc(w.functions.length);
    assert.equal(w.state().actual, true);
    assert.equal(w.unit.queuedQlc(), 1);
  },
  // the supply can be requested off after those stop requests
  async (w) => {
    await w.unit.drainQlc();
    orderedOff(w);
  },
]);
scenario("power_008", [
  // the lighting controller is unavailable
  disconnect,
  // a reachable lighting supply is settled on
  on,
  // an off selection is submitted for that supply
  (w) => toggle(w),
  // the supply is requested off without a controller stop request
  (w) => {
    requested(false)(w);
    noLighting(w);
  },
]);
scenario("power_009", [
  // a lighting supply is on
  on,
  // the controller is connected but available cues are not yet known
  noCues,
  // an off selection is submitted
  (w) => toggle(w),
  // the supply is not requested off by that selection
  noPower,
  // its toggle remains disabled
  async (w) =>
    assert.equal((await w.buttons())["Turn power off"].enabled, false),
]);
scenario("power_010", [
  // a reachable lighting supply is settled off
  off,
  // controller cues are not yet known
  noCues,
  // I select Turn power on
  (w) => w.select("Turn power on"),
  // that supply is requested on
  requested(true),
]);
scenario("power_011", [
  // a supply is unreachable
  (w) => {
    unavailable(w);
    w.beforeDesired = w.state().desired;
  },
  // its Power control is displayed
  display,
  // it is labelled Unreachable with the standard disabled grey style
  (w) => {
    const button = w.rendered.sections[0].buttons[0];
    assert.equal(button.label, "Unreachable");
    assert.equal(button.enabled, false);
    assert.equal(button.color, w.published().styles.idle);
  },
  // its desired power is preserved
  (w) => assert.equal(w.state().desired, w.beforeDesired),
  // its last confirmed output is preserved
  (w) => assert.equal(w.state().actual, true),
]);
scenario("power_012", [
  // a lighting supply was confirmed on
  on,
  // contact with it is lost
  offline,
  // its last confirmed output remains on
  (w) => assert.equal(w.state().actual, true),
  // its desired output is preserved
  desired(true),
  // scene controls become disabled
  gated,
]);
scenario("power_013", [
  // one configured supply has <state>
  (w, state) => {
    const reachable = !state.startsWith("unreachable");
    const actual = state.includes("output not confirmed")
      ? null
      : state.includes("confirmed on");
    const desired = state.includes("desired on");
    w.setState({ actual, desired, reachable });
  },
  // its button is displayed
  display,
  // it is labelled "<label>"
  (w, label) => assert.equal(w.rendered.sections[0].buttons[0].label, label),
  (w, colour) => {
    const styles = w.published().styles;
    const control = w.rendered.sections[0].buttons[0];
    assert.equal(control.color, colour === "green" ? styles.powerOn : styles.idle);
    assert.equal(control.borderColor, colour === "red" ? styles.allOff.buttonColor : "");
  },
]);
scenario("power_014", [
  // the controller is ready
  ready,
  // at least one required lighting supply is off
  off,
  // a scene start is requested outside the dashboard
  (w) => w.request("startScene", { scene: "stage-full" }),
  // neither the scene nor its base is requested to start
  noLighting,
]);
scenario("power_015", [
  // the controller is ready
  ready,
  // a required lighting supply is off
  off,
  // a configured scene is requested to stop outside the dashboard
  (w) => w.request("stopScene", { scene: "stage-full" }),
  // that scene is requested to stop
  (w) => w.commanded("Stagebox stage brightness full", false),
]);
scenario("power_016", [
  // a power request names an unconfigured supply
  (w) => toggle(w, "unknown"), // no configured supply or lighting cue is changed
  (w) => w.noActions(),
]);
scenario("power_017", [
  // two lighting supplies are required
  (w) => supplies(w),
  // one is on, reachable and settled
  on,
  // the other is off, unreachable or changing state
  async (w) => {
    w.setState({ on: false, desired: false }, "hall");
  },
  // shared scene controls are disabled
  gated,
]);
scenario("power_018", [
  // the controller is ready and all required lighting supplies are available
  (w) => supplies(w, ["lighting", "independent"], true),
  // an independent supply is off or unreachable
  async (w) => {
    w.setState(
      { actual: false, desired: false, reachable: false },
      "independent",
    );
  },
  // scene controls remain enabled
  enabled,
]);
scenario("power_019", [
  // scenes are active and an independent supply is on and reachable
  async (w) => {
    await supplies(w, ["lighting", "independent"], true);
    await w.select();
    w.before = structuredClone(w.unit.global.get("qlcRunningScenes"));
  },
  // the independent supply is turned off
  (w) => toggle(w, "independent"),
  // no lighting scene is stopped or restarted
  noLighting,
  // scene selections remain unchanged
  (w) => assert.deepEqual(w.unit.global.get("qlcRunningScenes"), w.before),
]);
scenario("power_020", [
  // supplies labelled "Stage supply" and "Hall supply" are both settled on
  (w) => supplies(w),
  // Power is displayed
  display,
  // buttons read "Stage supply: Turn power off" and "Hall supply: Turn power off"
  (w) =>
    assert.deepEqual(
      w.rendered.sections[0].buttons.map((b) => b.label),
      ["Stage supply: Turn power off", "Hall supply: Turn power off"],
    ),
]);
scenario("power_021", [
  // two reachable supplies
  async (w) => {
    await supplies(w);
    w.before = structuredClone(w.state("hall"));
  },
  // one is toggled or confirms a changed output
  (w) => toggle(w),
  // the other supply's desired and confirmed outputs are unchanged
  (w) => assert.deepEqual(w.state("hall"), w.before),
]);
scenario("power_022", [
  // a supply is reachable but its output is not confirmed
  (w) => w.setState({ actual: null, desired: false }),
  // its Power control is displayed
  display,
  // it is labelled Unknown and cannot be selected
  (w) => {
    const b = w.rendered.sections[0].buttons[0];
    assert.equal(b.label, "Unknown");
    assert.equal(b.enabled, false);
  },
]);
scenario("power_023", [
  // a reachable supply has desired off and confirmed on
  (w) => w.setState({ actual: true, desired: false }),
  // its status is displayed
  display,
  // it remains Powering off with its toggle disabled
  (w) => {
    const b = w.rendered.sections[0].buttons[0];
    assert.equal(b.label, "Powering off");
    assert.equal(b.enabled, false);
  },
  // it is not presented as settled off
  (w) =>
    assert.ok(
      !w.rendered.sections[0].buttons.some((b) => b.label === "Turn power on"),
    ),
]);
scenario("power_recovery_001", [
  // a supply is confirmed on
  on,
  // it is requested to turn off
  (w) => toggle(w),
  // its desired output is off
  desired(false),
  // its confirmed output remains on until fresh confirmation arrives
  (w) => assert.equal(w.state().actual, true),
]);
scenario("power_recovery_002", [
  // a supply is Powering off
  (w) => w.setState({ on: true, desired: false, pending: true }),
  // fresh evidence confirms its output off
  (w) => report(w),
  // lighting shutdown sequencing is complete
  (w) => assert.equal(w.state().interlock ?? false, false),
  // it is reachable and settled off
  (w) => {
    assert.equal(w.state().reachable, true);
    assert.equal(w.state().pending, false);
    assert.equal(w.state().actual, false);
  },
]);
scenario("power_recovery_003", [
  // a supply has desired off
  (w) => w.setState({ desired: false }),
  // fresh evidence confirms output on
  (w) => report(w, { actual: true }),
  // desired output remains off
  desired(false),
  // the discrepancy is corrected by subsequent power assertion
  async (w) => {
    await due(w);
    requested(false)(w);
  },
]);
scenario("power_recovery_004", [
  // a supply has freshly confirmed off
  (w) => report(w, { sequence: 4 }),
  // older evidence claims it is on
  (w) => report(w, { sequence: 3, actual: true }),
  // its confirmed output remains off
  (w) => assert.equal(w.state().actual, false),
]);
scenario("power_recovery_005", [
  // a supply has an accepted output confirmation
  async (w) => {
    await report(w);
    w.lastSeen = w.state().lastSeen;
  },
  // the same confirmation is delivered again
  async (w) => {
    w.clock.tick(1000);
    await report(w);
  },
  // it does not extend the period for which contact is considered current
  (w) => assert.equal(w.state().lastSeen, w.lastSeen),
]);
scenario("power_recovery_006", [
  // contact was lost and then re-established with fresh output evidence
  async (w) => {
    await report(w);
    await offline(w);
    await report(w, { session: "boot-2", actual: true });
  },
  // delayed evidence from the previous contact arrives
  (w) => report(w, { session: "boot-1", sequence: 99 }),
  // the new confirmed output remains authoritative
  (w) => {
    assert.equal(w.state().session, "boot-2");
    assert.equal(w.state().actual, true);
  },
]);
scenario("power_recovery_007", [
  // a supply is unreachable
  unavailable,
  // it announces availability without fresh output confirmation
  (w) =>
    w.unit.send("stagebox_power_state_fn", {
      topic: "stagebox/power/lighting/online",
      payload: "true",
      retain: true,
    }),
  // it is not treated as confirmed on or off
  (w) => assert.equal(w.state().reachable, false),
  // lighting controls remain gated
  gated,
]);
scenario("power_recovery_008", [
  // several supplies have confirmed outputs and desired states
  async (w) => {
    await supplies(w);
    w.before = structuredClone(w.unit.global.get("stageboxPower"));
  },
  // shared communication with them fails
  (w) => link(w, false),
  // all are unavailable
  (w) => {
    for (const s of Object.values(w.unit.global.get("stageboxPower")))
      assert.equal(s.reachable, false);
  },
  // their last confirmed outputs and desired states are preserved
  (w) => {
    for (const [name, s] of Object.entries(w.before)) {
      assert.equal(w.state(name).actual, s.actual);
      assert.equal(w.state(name).desired, s.desired);
    }
  },
]);
scenario("power_recovery_009", [
  // shared communication has recovered after an outage
  async (w) => {
    await link(w, false);
    await link(w, true);
  },
  // a supply has not yet provided fresh output confirmation
  (w) => assert.equal(w.state().reachable, false),
  // that supply remains unavailable
  (w) => assert.equal(w.state().reachable, false),
]);
scenario("power_recovery_010", [
  // a supply has a 60-second assertion interval
  on,
  // more than 120 seconds pass without fresh output evidence
  async (w) => {
    w.clock.tick(120001);
    await poll(w);
  },
  // it becomes unavailable without assuming its output off
  (w) => {
    assert.equal(w.state().reachable, false);
    assert.equal(w.state().actual, true);
  },
]);
const held = async (w) => {
  w.setState({ desired: false, actual: true });
  w.unit.pauseQlc();
  await due(w);
};
scenario("power_recovery_011", [
  // a reachable lighting supply is desired off
  (w) => w.setState({ desired: false }),
  // lighting stop requests are still waiting to be sent
  held,
  // power assertion is due
  due,
  // it does not request that supply off before those stop requests are sent
  (w) => assert.ok(w.powerRequests().every((r) => r.on === true)),
]);
scenario("power_recovery_012", [
  // a newly started application desires lighting power off
  (w) => {
    w.unit.global.set("stageboxPower", {});
  },
  // a supply freshly confirms on
  (w) => report(w, { actual: true }),
  // the controller is ready
  ready,
  // the desired state is reconciled
  due,
  // all available lighting cues are requested to stop before that supply is requested off
  orderedOff,
]);
scenario("power_recovery_013", [
  // lighting power is desired off but confirmed on
  (w) => w.setState({ desired: false, actual: true }),
  // the connected controller's available cues are not known
  noCues,
  // periodic assertion is due
  due,
  // the supply may be requested to stay on while lighting shutdown is arranged
  requested(true),
  // desired power remains off
  desired(false),
]);
scenario("power_recovery_014", [
  // a lighting shutdown is underway
  held,
  // the connected controller loses its available-cue information before the off request
  async (w) => {
    noCues(w);
    await w.unit.drainQlc();
  },
  // the supply is not requested off until stop requests can be arranged using current cues
  async (w) => {
    assert.ok(w.powerRequests().every((r) => r.on));
    w.unit.qlcOnline(w.functions);
    await due(w);
    await w.unit.drainQlc();
    requested(false)(w);
  },
]);
const interrupted = async (w, keepQueue = false) => {
  w.runtime = transport(w);
  await held(w);
  w.oldBarrier = w.state().barrier;
  if (!keepQueue) w.unit.rebuildQlc();
  w.runtime.events.emit("flows:started");
};
scenario("power_recovery_015", [
  // desired lighting power is off and confirmed power is on
  (w) => w.setState({ desired: false, actual: true }),
  // an application component restarts before a shutdown request completes
  (w) => interrupted(w),
  // control resumes with current controller and supply information
  async (w) => {
    await due(w);
    await w.unit.drainQlc();
  },
  // fresh lighting stop requests precede the supply off request
  orderedOff,
  // the original desired output remains off
  desired(false),
]);
scenario("power_recovery_016", [
  // an interrupted lighting shutdown has been replaced with a new shutdown attempt
  async (w) => {
    await interrupted(w, true);
    await due(w);
  },
  // delayed work from the earlier attempt completes
  async (w) => {
    await w.unit.drainQlc(w.functions.length + 1);
  },
  // it cannot request supply off ahead of the newer attempt's lighting stops
  async (w) => {
    noPower(w);
    assert.equal(w.state().interlock, true);
    await w.unit.drainQlc();
    requested(false)(w);
  },
]);
scenario("power_recovery_017", [
  // two lighting supplies have interrupted shutdown attempts
  async (w) => {
    await supplies(w);
    for (const name of ["lighting", "hall"])
      w.setState({ desired: false, actual: true }, name);
    w.runtime = transport(w);
    w.unit.pauseQlc();
    await due(w);
    w.unit.rebuildQlc();
    w.runtime.events.emit("flows:started");
  },
  // control resumes
  async (w) => {
    await poll(w);
    await w.unit.drainQlc();
  },
  // each supply is requested off only after its required lighting stop requests
  (w) => {
    const hardware = w.unit
      .arrivals()
      .filter((id) =>
        ["stagebox_qlc_ws_out", "stagebox_power_mqtt"].includes(id),
      );
    assert.deepEqual(hardware, [
      ...Array(w.functions.length).fill("stagebox_qlc_ws_out"),
      "stagebox_power_mqtt",
      ...Array(w.functions.length).fill("stagebox_qlc_ws_out"),
      "stagebox_power_mqtt",
    ]);
    assert.equal(w.powerRequests().length, 2);
    assert.ok(w.powerRequests().every((r) => r.on === false));
  },
]);
scenario("power_recovery_018", [
  // an independent supply is desired off but confirmed on
  async (w) => {
    await independent(w);
    await w.select();
    w.setState({ desired: false, actual: true });
  },
  // it is reconciled
  due,
  // it is requested off without changing active lighting
  (w) => {
    noLighting(w);
    requested(false)(w);
    assert.ok(
      w.unit.global.get("qlcRunningScenes")["stagebox stage brightness full"],
    );
  },
]);
scenario("power_recovery_019", [
  // an unreachable supply's desired state was changed to on by an operator retry
  async (w) => {
    unavailable(w);
    await toggle(w);
  },
  // fresh contact is re-established
  (w) => report(w),
  // the supply is requested on according to the current desired state
  async (w) => {
    await due(w);
    requested(true)(w);
  },
  // an obsolete off request is not replayed
  (w) => assert.ok(w.powerRequests().every((r) => r.on)),
]);
scenario("power_recovery_020", [
  // power was previously requested on and later desired off
  async (w) => {
    off(w);
    await toggle(w);
    await report(w, { actual: true });
    await toggle(w);
    await link(w, false);
  },
  // communication recovers after an outage
  async (w) => {
    w.unit.clear();
    await link(w, true);
    await report(w, { actual: false, session: "new" });
    await due(w);
  },
  // the obsolete on request is not replayed
  (w) =>
    assert.ok(
      w.powerRequests().length > 0 &&
        w.powerRequests().every((r) => r.on === false),
    ),
]);
