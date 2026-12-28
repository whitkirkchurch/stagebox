import { scenario, assert } from "../support.mjs";
const empty = (w) => {
  assert.deepEqual(w.unit.global.get("qlcRunningScenes") || {}, {});
};
const active =
  (label = "Full on") =>
  async (w) => {
    if (["White", "Red", "Other cycle"].includes(label))
      await w.select("Hall full");
    await w.select(label);
  };
const noActions = (w) => w.noActions();
const noLighting = (w) => assert.deepEqual(w.commands(), []);
const forget = (w) =>
  assert.deepEqual(w.unit.global.get("stageboxLayerScene"), {});
const unchangedHall = (w) => {
  assert.ok(
    !w
      .commands()
      .some(([id]) =>
        [
          w.idFor("Stagebox hall colour white"),
          w.idFor("Stagebox hall brightness full"),
        ].includes(id),
      ),
  );
};
const base = async (w) => {
  await w.ready();
};
const stopped =
  (name = "Stagebox stage brightness full") =>
  (w) =>
    w.commanded(name, false);
const started =
  (name = "Stagebox stage brightness full") =>
  (w) =>
    w.commanded(name, true);
scenario("lighting_background", [
  // the lighting controller is ready and all lighting supplies are on and reachable
  (w) => w.ready(),
  // Stage is an exclusive layer containing "Full on" and "Half on"
  (w) => {
    assert.deepEqual(
      w.published().zones[0].brightness.map((b) => b.label),
      ["Half on", "Full on"],
    );
  },
  // both scenes are available
  (w) => {
    assert.ok(w.idFor("Stagebox stage brightness full"));
    assert.ok(w.idFor("Stagebox stage brightness half"));
  },
]);
scenario("lighting_001", [
  // no Stage scene is active
  empty,
  // I select "Full on"
  active(),
  // "Full on" is requested and highlighted
  async (w) => {
    w.commanded("Stagebox stage brightness full", true);
    await w.highlight("Full on");
  },
]);
scenario("lighting_002", [
  // "Full on" is active in Stage
  active(),
  // I select "Half on"
  active("Half on"),
  // "Full on" is stopped before "Half on" is started
  (w) =>
    assert.deepEqual(w.commands(), [
      [w.idFor("Stagebox stage brightness full"), 0],
      [w.idFor("Stagebox stage brightness half"), 1],
    ]),
  // only "Half on" is highlighted in Stage
  async (w) => {
    await w.highlight("Half on");
    await w.highlight("Full on", false);
  },
]);
scenario("lighting_003", [
  // "Full on" is the only active scene in Stage
  active(),
  // I select "Full on" again
  active(),
  // that selection causes no lighting or power action
  noActions,
  // the highlights remain unchanged
  async (w) => assert.deepEqual(await w.buttons(), w.before),
]);
scenario("lighting_004", [
  // Stage has a running base lighting cue
  async (w) => {
    await base(w);
    await w.select();
  },
  // "Full on" is its only active scene
  async (w) => {
    await w.highlight("Full on");
    await w.select("White");
  },
  // I select "Full on" again
  active(),
  // neither the scene nor its base is restarted
  noActions,
  // other layers are unaffected
  unchangedHall,
]);
scenario("lighting_005", [
  // "Full on" was selected and then Stage was turned off
  async (w) => {
    await w.select();
    await w.request("stopLayer", { layer: "stage" });
  },
  // I select "Full on"
  active(),
  // "Full on" is started and highlighted
  async (w) => {
    w.commanded("Stagebox stage brightness full", true);
    await w.highlight("Full on");
  },
]);
scenario("lighting_006", [
  // "Full on" is active in Stage
  active(),
  // a scene is active in Hall
  active("White"),
  // I select "Half on"
  active("Half on"),
  // the Hall scene is not stopped or restarted
  unchangedHall,
  // its highlight remains unchanged
  (w) => w.highlight("White"),
]);
scenario("lighting_007", [
  // Hall permits one colour scene at a time
  async (w) => {
    await w.ready();
  },
  // one Hall scene is active
  active("White"),
  // I select a different Hall scene
  active("Red"),
  // the second scene is started
  started("Stagebox hall colour red"),
  // the first scene is stopped
  (w) =>
    assert.ok(
      w
        .commands()
        .some(
          ([id, s]) => id === w.idFor("Stagebox hall colour white") && s === 0,
        ),
    ),
]);
scenario("lighting_008", [
  // Stage has an available base lighting cue
  base,
  // no Stage scene is active
  empty,
  // I select "Full on"
  active(),
  // the brightness and White layers are started
  (w) =>
    assert.deepEqual(w.commands(), [
      [w.idFor("Stagebox stage brightness full"), 1],
      [w.idFor("Stagebox stage colour white"), 1],
    ]),
]);
scenario("lighting_009", [
  // Stage requires an unavailable base lighting cue
  async (w) => {
    delete w.unit.global.get("qlcFunctionByName")[
      "stagebox stage colour white"
    ];
  },
  // I select "Full on"
  w => w.request("startScene", {scene: "stage-full"}),
  // "Full on" is not started
  noLighting,
  // a diagnostic identifies the unavailable base
  (w) => w.diagnostic(/stage colour white/),
]);
scenario("lighting_010", [
  // "Full on" refers to an unavailable lighting cue
  (w) => {
    delete w.unit.global.get("qlcFunctionByName")[
      "stagebox stage brightness full"
    ];
  },
  // Stage has no base or active scenes
  empty,
  // I request "Full on"
  (w) => w.request("startScene", { scene: "stage-full" }),
  // it is not started
  noLighting,
  // a diagnostic identifies the unavailable cue
  (w) => w.diagnostic(/Stagebox stage brightness full/),
]);
scenario("lighting_011", [
  // "Full on" and the Stage base are active
  async (w) => {
    await base(w);
    await w.select();
  },
  // I request that "Full on" stop
  (w) => w.request("stopScene", { scene: "stage-full" }),
  // "Full on" is stopped
  stopped(),
  // the Stage base is left running
  (w) => {
    assert.ok(
      w.unit.global.get("qlcRunningScenes")["stagebox stage colour white"],
    );
    assert.ok(
      !w
        .commands()
        .some(([id]) => id === w.idFor("Stagebox stage colour white")),
    );
  },
  // "Full on" will not be restored after controller recovery
  async (w) => {
    await w.request("restore");
    noLighting(w);
  },
]);
scenario("lighting_012", [
  // "Full on" and the Stage base are active
  async (w) => {
    await base(w);
    await w.select();
    await w.select("White");
  },
  // I select Off for Stage
  (w) => w.request("stopLayer", { layer: "stage" }),
  // Stage's configured scenes and base are stopped
  (w) => {
    for (const n of [
      "Stagebox stage brightness full",
      "Stagebox stage brightness half",
      "Stagebox stage colour white",
    ])
      w.commanded(n, false);
  },
  // Stage scenes will not be restored after controller recovery
  (w) => {
    const remembered = w.unit.global.get("stageboxLayerScene");
    assert.ok(!remembered["stage-brightness"] && !remembered["stage-colour"]);
  },
  // other layers are unaffected
  unchangedHall,
]);
scenario("lighting_013", [
  // lighting is active in several layers
  async (w) => {
    await w.select();
    await w.select("White");
  },
  // an available controller cue is not represented on the dashboard
  (w) => {
    w.unit.global.get("qlcFunctionByName")["outside"] = 99;
  },
  // I select "All off"
  active("All off"),
  // every available controller cue is requested to stop
  (w) => {
    assert.equal(
      w.commands().length,
      Object.keys(w.unit.global.get("qlcFunctionByName")).length,
    );
    assert.ok(w.commands().every(([, s]) => s === 0));
    assert.ok(w.commands().some(([id]) => id === 99));
  },
  // no scenes will be restored after controller recovery
  forget,
  // no supply power change is requested
  (w) => assert.deepEqual(w.powerRequests(), []),
]);
scenario("lighting_014", [
  // an unknown scene is requested
  (w) => w.request("startScene", { scene: "missing" }),
  // no lighting change is requested
  noLighting,
  // a scene-not-found diagnostic is reported
  (w) => w.diagnostic(/scene not found/),
]);
scenario("lighting_015", [
  // an unknown layer is requested to stop
  (w) => w.request("stopLayer", { layer: "missing" }),
  // no lighting change is requested
  noLighting,
  // an unknown-layer diagnostic is reported
  (w) => w.diagnostic(/unknown zone/),
]);
scenario("lighting_016", [
  // "Full on" has identity "stage-full" and lighting cue "Stagebox stage brightness full"
  (w) => assert.ok(w.functions.includes("Stagebox stage brightness full")),
  // a scene request identifies it by "<reference>"
  (w, ref) => w.request("startScene", { scene: ref }),
  // the request selects "Full on"
  started(),
]);
scenario("lighting_017", [
  // the controller calls a cue "STAGEBOX STAGE BRIGHTNESS FULL"
  (w) =>
    w.unit.qlcOnline([
      "STAGEBOX STAGE BRIGHTNESS FULL",
      "Stagebox stage colour white",
    ]),
  // the configured scene references "Stagebox stage brightness full"
  (w) => assert.ok(w.functions.includes("Stagebox stage brightness full")),
  // that scene is selected
  active(),
  // the available cue is requested to start
  started(),
]);
scenario("lighting_018", [
  // an unsupported lighting action is requested
  (w) => w.request("unsupported"),
  // no lighting change is requested
  noLighting,
  // an unsupported-action diagnostic is reported
  (w) => w.diagnostic(/unsupported/),
]);
scenario("lighting_019", [
  // an empty lighting request is submitted
  async (w) => {
    w.unit.clear();
    await w.unit.send("stagebox_lighting_action_fn", { payload: "" });
  },
  // no lighting change is requested
  noLighting,
]);
scenario("lighting_020", [
  // the controller reports both "Full on" and "Half on" running in Stage
  async (w) => {
    for (const name of [
      "Stagebox stage brightness full",
      "Stagebox stage brightness half",
    ])
      await w.unit.send("stagebox_qlc_reply_fn", {
        payload: `FUNCTION|${w.idFor(name)}|Running`,
      });
    await w.highlight("Full on");
    await w.highlight("Half on");
  },
  // a scene is active in Hall
  active("White"),
  // I select "Full on" again
  active(),
  // "Half on" is stopped without restarting "Full on"
  (w) => {
    const commands = w.commands();
    const stop = commands.findIndex(
      ([id, state]) =>
        id === w.idFor("Stagebox stage brightness half") && state === 0,
    );
    const start = commands.findIndex(
      ([id, state]) =>
        id === w.idFor("Stagebox stage brightness full") && state === 1,
    );
    assert.ok(stop >= 0 && start === -1);
  },
  // only "Full on" is highlighted in Stage
  async (w) => {
    await w.highlight("Full on");
    await w.highlight("Half on", false);
  },
  // other layers are unaffected
  unchangedHall,
]);
// Expected names are explicit at the test boundary, independent of Python naming.
const defaults = {
  palette: "rainbow",
  order: "random",
  layout: "mixed",
  transition: "fade",
  speed: "fast",
};
const cycleName = (s) =>
  `Stagebox stage mixer ${Object.values({ ...defaults, ...s }).join(" ")}`;
const cycle = async (w, choices = {}) => {
  w.cfg.zones[0].colours.push({
    id: "cycle",
    label: "Cycle",
    mixer: { ...defaults, ...choices },
  });
  w.cycle = cycleName(choices);
  await w.ready();
  await w.select();
};
scenario("colour_cycles_background", [
  // the lighting controller is ready and all lighting supplies are available
  (w) => w.ready(),
]);
scenario("colour_cycles_001", [
  // an available inactive colour-cycle scene with palette <palette>, order <order>, layout <layout>, transition <transition> and speed <speed>
  (w, palette, order, layout, transition, speed) =>
    cycle(w, {
      palette: palette === "RGB" ? "rgb" : palette,
      order,
      layout,
      transition,
      speed,
    }).then(() => {
      w.cycle = cycleName({ palette, order, layout, transition, speed });
    }),
  // that scene is selected
  active("Cycle"),
  // the lighting controller is asked to run the scene matching all five configured choices
  (w) => {
    assert.deepEqual(
      w.commands(),
      [[w.idFor("Stagebox stage colour white"), 0], [w.idFor(w.cycle), 1]],
    );
  },
  // that scene is highlighted
  (w) => w.highlight("Cycle"),
]);
scenario("colour_cycles_002", [
  // a colour-cycle scene omits its palette, order, layout, transition and speed
  (w) => cycle(w),
  // that available inactive scene is selected
  active("Cycle"),
  // it selects rainbow, sequence, together, fade and slow
  (w) =>
    w.commanded("Stagebox stage mixer rainbow random mixed fade fast", true),
]);
scenario("colour_cycles_003", [
  (w) => {
    w.cfg.zones[0].colours.push({
      id: "cycle",
      label: "Cycle",
      mixer: {
        palette: "bad",
        order: "bad",
        layout: "bad",
        transition: "bad",
        speed: "bad",
      },
    });
  },
  async (w) => {
    try {
      await w.apply();
    } catch (error) {
      w.rejected = error;
    }
  },
  (w) => assert.match(w.rejected?.message || "", /unsupported mixer/),
]);
const twoCycles = async (w) => {
  await cycle(w);
  w.cfg.zones[1].colours.find((c) => c.mixer).label = "Other cycle";
  await w.ready();
};
scenario("colour_cycles_004", [
  // two configured colour-cycle scenes differ
  twoCycles,
  // the controller reports only one as running
  async (w) => {
    w.unit.global.set("stageboxDesiredCues", {});
    await w.unit.send("stagebox_qlc_reply_fn", {
      payload: `FUNCTION|${w.idFor(w.cycle)}|Running`,
    });
  },
  // only that scene is highlighted
  async (w) => {
    await w.highlight("Cycle");
    await w.highlight("Other cycle", false);
  },
]);
scenario("colour_cycles_005", [
  // two colour-cycle scenes run in independent zones
  async (w) => {
    await twoCycles(w);
    await w.ready();
    await w.select("Cycle");
    await w.select("Hall full");
    await w.select("Other cycle");
  },
  // one is requested to stop
  (w) => w.request("stopScene", { scene: "stage-cycle" }),
  // the other is not stopped or restarted
  (w) => {
    assert.ok(
      !w
        .commands()
        .some(
          ([id]) =>
            id ===
            w.idFor("Stagebox hall mixer rainbow random mixed fade fast"),
        ),
    );
  },
]);
scenario("colour_cycles_006", [
  // an ordinary scene is active in an exclusive layer containing a colour-cycle scene
  async (w) => {
    await cycle(w);
    await w.select();
  },
  // the available colour-cycle scene is selected
  active("Cycle"),
  // the ordinary scene is stopped before the colour-cycle scene is started
  (w) =>
    assert.deepEqual(w.commands(), [
      [w.idFor("Stagebox stage colour white"), 0],
      [w.idFor(w.cycle), 1],
    ]),
]);
scenario("colour_cycles_007", [
  // a configured colour-cycle scene is unavailable at the controller
  async (w) => {
    await cycle(w);
    delete w.unit.global.get("qlcFunctionByName")[w.cycle.toLowerCase()];
  },
  // its brightness layer remains available
  (w) =>
    assert.ok(
      w.unit.global.get("qlcRunningScenes")["stagebox stage brightness full"],
    ),
  // it is selected
  (w) => w.request("startScene", { scene: "stage-cycle" }),
  // it is not started
  noLighting,
  // a diagnostic identifies the unavailable cycle
  (w) => w.diagnostic(/Stagebox stage mixer/),
]);
scenario("colour_cycles_008", [
  // a colour-cycle scene is the only active scene in its exclusive layer
  async (w) => {
    await cycle(w);
    await w.select("Cycle");
  },
  // it is selected again
  active("Cycle"),
  // no lighting or supply action is caused by that selection
  noActions,
  // the animation is not restarted
  (w) => assert.ok(!w.commands().some(([, s]) => s === 1)),
]);
