import { scenario, assert } from "../support.mjs";
const power = (w) => w.setState({ on: true });
const disconnect = async (w) => {
  await w.unit.send("stagebox_qlc_ws_status_fn", {
    status: { event: "disconnect" },
  });
  w.unit.clear();
};
const reconnect = async (w) => {
  await w.unit.send("stagebox_qlc_ws_status_fn", {
    status: { event: "connect" },
  });
};
const list = async (w, names = w.functions, offset = 1) => {
  await w.unit.send("stagebox_qlc_reply_fn", {
    payload:
      "QLC+API|getFunctionsList|" +
      names.flatMap((name, i) => [offset + i, name]).join("|"),
  });
};
const recover = async (w) => {
  await disconnect(w);
  await reconnect(w);
  await list(w);
};
const selected = async (w) => {
  await w.ready();
  await w.select();
};
const noStart = (w) => assert.ok(w.commands().every(([, s]) => s === 0));
const report = (w, name, status) =>
  w.unit.send("stagebox_qlc_reply_fn", {
    payload: `FUNCTION|${w.idFor(name)}|${status}`,
  });
scenario("controller_001", [
  // all lighting supplies are on and reachable
  power,
  // the controller becomes connected before available cues are known
  async (w) => {
    await disconnect(w);
    await reconnect(w);
  },
  // scene controls, layer Off and All off remain disabled
  (w) => w.gates(false),
]);
scenario("controller_002", [
  // all lighting supplies are on and reachable
  power,
  // the connected controller exposes no lighting cues
  async (w) => {
    await disconnect(w);
    await reconnect(w);
    await list(w, []);
  },
  // scene controls remain disabled
  (w) => w.gates(false),
]);
scenario("controller_003", [
  // a scene was available before controller interruption
  (w) => assert.ok(w.idFor("Stagebox stage brightness full")),
  // the controller recovers with the same named cue in a changed workspace
  async (w) => {
    await disconnect(w);
    await reconnect(w);
    await list(
      w,
      ["Stagebox stage brightness full", "Stagebox stage colour white"],
      90,
    );
  },
  // the inactive scene is selected with lighting power available
  async (w) => {
    power(w);
    await w.select();
  },
  // the current cue is selected successfully
  (w) =>
    assert.deepEqual(
      w.commands(),
      [
        ["90", 1],
        ["91", 1],
      ].map(([id, s]) => [Number(id), s]),
    ),
]);
scenario("controller_004", [
  // an exclusive layer had a selected scene before controller interruption
  selected,
  // all lighting supplies are on and reachable
  power,
  // the controller recovers and that scene is available
  recover,
  // its base, if configured, is started before the selected scene
  (w) => {
    const starts = w.commands().filter(([, s]) => s === 1);
    assert.deepEqual(starts, [
      [w.idFor("Stagebox stage brightness full"), 1],
      [w.idFor("Stagebox stage colour white"), 1],
    ]);
  },
]);
scenario("controller_005", [
  // an exclusive layer had a selected scene before controller interruption
  selected,
  // a required supply is off
  (w) => w.setState({ on: false, desired: false }),
  // the controller recovers
  recover,
  // neither that scene nor its base is started
  noStart,
]);
scenario("controller_006", [
  // All off was selected before controller interruption
  async (w) => {
    await w.select();
    await w.select("All off");
  },
  // the controller recovers
  recover,
  // no scene is restored
  noStart,
]);
scenario("controller_007", [
  // Stage Off was selected before controller interruption
  async (w) => {
    await w.select();
    await w.request("stopLayer", { layer: "stage" });
  },
  // Hall had a selected exclusive scene
  async (w) => {
    await w.select("Hall full");
    await w.select("White");
  },
  // the controller recovers with lighting power available
  recover,
  // Stage remains off
  (w) =>
    assert.ok(
      !w
        .commands()
        .some(
          ([id, s]) =>
            id === Number(w.idFor("Stagebox stage brightness full")) && s === 1,
        ),
    ),
  // Hall's selected scene is restored
  (w) => w.commanded("Stagebox hall colour white", true),
]);
scenario("controller_008", [
  // the controller is ready and an exclusive scene is selected
  (w) => w.select(),
  // the application's periodic controller-state check runs
  async (w) => {
    w.unit.clear();
    await list(w);
  },
  // that check does not start or restart the scene
  noStart,
]);
scenario("controller_009", [
  // the preferred scene stopped at the controller
  (w) => w.select(),
  // the periodic controller-state check completes
  async (w) => {
    w.unit.clear();
    await list(w);
    while (w.unit.global.get("qlcStatusPollCurrent") !== w.idFor("Stagebox stage brightness full")) {
      await w.unit.send("stagebox_qlc_reply_fn", {payload: "QLC+API|getFunctionStatus|Stopped"});
    }
    await w.unit.send("stagebox_qlc_reply_fn", {payload: "QLC+API|getFunctionStatus|Stopped"});
  },
  // the preferred scene remains selected and is requested again
  async (w) => {
    await w.highlight("Full on", true);
    w.commanded("Stagebox stage brightness full", true);
  },
]);
scenario("controller_010", [
  // a configured scene is available
  (w) => assert.ok(w.idFor("Stagebox stage brightness full")),
  // the controller reports it as <state>
  (w, state) =>
    report(
      w,
      "Stagebox stage brightness full",
      state === "running" ? "Running" : "Stopped",
    ),
  // its button is <highlight>
  (w, highlight) => w.highlight("Full on", highlight === "highlighted"),
]);
scenario("controller_011", [
  // configured scenes have established highlights
  (w) => w.select(),
  // the controller reports an unknown cue running
  async (w) => {
    w.before = await w.buttons();
    await w.unit.send("stagebox_qlc_reply_fn", {
      payload: "FUNCTION|999|Running",
    });
  },
  // those highlights do not change
  async (w) => assert.deepEqual(await w.buttons(), w.before),
]);
scenario("controller_012", [
  // a configured scene has an established highlight
  (w) => w.select(),
  // the controller reports an unrecognised status for it
  async (w) => {
    w.before = await w.buttons();
    await report(w, "Stagebox stage brightness full", "Unexpected");
  },
  // its highlight remains unchanged
  async (w) => assert.deepEqual(await w.buttons(), w.before),
]);
scenario("controller_013", [
  // lighting was available
  power,
  // contact with the controller is lost
  disconnect,
  // scene selections cannot start lighting
  async (w) => {
    await w.select();
    noStart(w);
  },
]);
scenario("controller_014", [
  // contact with the controller is lost
  disconnect,
  // a scene request is submitted outside the dashboard
  (w) => w.request("startScene", { scene: "stage-full" }),
  // no scene start is requested
  noStart,
]);
scenario("controller_015", [
  // the controller previously exposed several cues
  (w) => assert.ok(w.functions.length > 1),
  // it reconnects with a different set of cues
  async (w) => {
    await disconnect(w);
    await reconnect(w);
    await list(
      w,
      ["Stagebox stage brightness half", "Stagebox stage colour white"],
      80,
    );
  },
  // future scene requests use the currently available cues
  async (w) => {
    await w.request("startScene", { scene: "stage-half" });
    assert.deepEqual(w.commands(), [
      [80, 1],
      [81, 1],
    ]);
    await w.request("startScene", { scene: "stage-full" });
    assert.ok(w.commands().every(([, s]) => s === 0));
    w.diagnostic(/Stagebox stage brightness full/);
  },
]);
