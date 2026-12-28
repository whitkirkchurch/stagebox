import { scenario, assert, config } from "../support.mjs";
import { poll, report } from "../fixtures/power.mjs";
const valid = (w) => {
  w.cfg = config();
};
const apply = (w) => w.apply();
const display = async (w) => {
  await w.apply();
  w.rendered = await w.model();
};
const devices = (w) => w.unit.global.get("stageboxSite").powerDevices;
const diagnose = (w) => {
  assert.ok(w.unit.errors.length);
};
scenario("configuration_001", [
  valid,
  apply,
  (w) =>
    assert.deepEqual(
      w.published().zones.map((z) => z.id),
      w.cfg.zones.map((z) => z.id),
    ),
]);
const problems = {
  "no zones": (w) => {
    w.cfg.zones = [];
  },
  "no brightness options": (w) => {
    w.cfg.zones[0].brightness = [];
  },
  "a zone without an identity": (w) => {
    delete w.cfg.zones[0].id;
  },
  "a zone without a label": (w) => {
    delete w.cfg.zones[0].label;
  },
  "duplicate zone identities": (w) => {
    w.cfg.zones[1].id = "stage";
  },
  "an option without an identity": (w) => {
    delete w.cfg.zones[0].brightness[0].id;
  },
  "an option without a label": (w) => {
    delete w.cfg.zones[0].brightness[0].label;
  },
  "duplicate option identities": (w) => {
    w.cfg.zones[0].brightness[1].id = "half";
  },
  "an unknown default colour": (w) => {
    w.cfg.zones[0].defaultColour = "missing";
  },
  "a colour with two types": (w) => {
    w.cfg.zones[0].colours[0].mixer = {};
  },
  "a zone without a fixture group": (w) => {
    delete w.cfg.zones[0].fixtureGroup;
  },
  "a supply without an identity": (w) => {
    delete devices(w)[0].name;
  },
  "a supply without a label": (w) => {
    delete devices(w)[0].label;
  },
  "two supplies sharing an identity": (w) => {
    devices(w).push({ ...devices(w)[0], topic: "other" });
  },
  "two supplies sharing a device address": (w) => {
    devices(w).push({ ...devices(w)[0], name: "other" });
  },
  "a noninteger heartbeat interval": (w) => {
    devices(w)[0].heartbeatMs = 1000.5;
  },
  "a heartbeat interval below one second": (w) => {
    devices(w)[0].heartbeatMs = 999;
  },
};
const reject = async (w) => {
  try {
    await w.apply();
    w.rejected = false;
  } catch (error) {
    assert.match(error.message, /dashboard config rejected/);
    w.rejected = true;
  }
};
scenario("configuration_002", [
  valid,
  (w, problem) => problems[problem](w),
  reject,
  (w) => {
    assert.equal(w.rejected, true);
    diagnose(w);
  },
]);
scenario("configuration_003", [
  async (w) => {
    await w.apply();
    w.previous = structuredClone(w.published());
  },
  async (w) => {
    w.cfg.zones = [];
    await reject(w);
  },
  (w) => assert.equal(w.rejected, true),
  (w) => assert.deepEqual(w.published(), w.previous),
]);
scenario("configuration_004", [
  (w) => {
    delete w.cfg.zones[0].defaultColour;
  },
  apply,
  (w) => assert.equal(w.published().zones[0].defaultColour, "white"),
  async (w) =>
    assert.equal(
      (await w.model()).sections.find((s) => s.id === "stage-brightness")
        .buttons[0].label,
      "Off",
    ),
]);
scenario("configuration_005", [
  (w) => {
    w.cfg.zones[1].colours.find((c) => c.mixer).mixer = {};
  },
  apply,
  (w) =>
    assert.deepEqual(
      w.published().zones[1].colours.find((c) => c.mixer).mixer,
      {
        palette: "rainbow",
        order: "random",
        layout: "mixed",
        transition: "fade",
        speed: "fast",
      },
    ),
]);
scenario("configuration_006", [
  (w) => {
    w.cfg.zones.reverse();
    w.cfg.zones[1].brightness.reverse();
  },
  display,
  (w) =>
    assert.deepEqual(
      [
        ...new Set(
          w.rendered.sections.filter((s) => s.zone).map((s) => s.zone),
        ),
      ],
      ["hall", "stage"],
    ),
  (w) =>
    assert.deepEqual(
      w.rendered.sections
        .find((s) => s.id === "stage-brightness")
        .buttons.map((b) => b.id),
      ["stop-stage", "stage-half", "stage-full"],
    ),
]);
scenario("configuration_007", [
  (w) => {
    w.cfg.zones.shift();
  },
  display,
  (w) => assert.ok(!w.rendered.sections.some((s) => s.zone === "stage")),
  (w) => assert.ok(w.rendered.sections.some((s) => s.zone === "hall")),
]);
scenario("configuration_008", [
  // installation settings specify a maintenance PIN and named supplies
  (w) => {
    w.unit.global.get("stageboxSite").pin = "6789";
    devices(w)[0].label = "House lights";
  },
  // the configuration is applied
  apply,
  // maintenance uses the configured PIN
  async (w) => {
    await w.unit.send("stagebox_pin_verify_fn", { payload: "6789" });
    assert.equal(
      w.unit.seen("stagebox_ui_control").at(-1).payload.page,
      "Maintenance",
    );
  },
  // the configured supplies appear in Power
  async (w) =>
    assert.equal(
      (await w.model()).sections[0].buttons[0].intent.device,
      "lighting",
    ),
]);
scenario("configuration_009", [
  // a supply omits its lighting role and heartbeat interval
  (w) => {
    delete devices(w)[0].lighting;
    delete devices(w)[0].heartbeatMs;
  },
  // the configuration is applied
  apply,
  // it gates lighting and is reasserted every 30 seconds
  async (w) => {
    w.setState({ actual: false, desired: false });
    await w.gates(false);
    w.setState({ actual: true, desired: true, lastSent: Date.now() });
    w.clock.tick(29999);
    await poll(w);
    assert.deepEqual(w.powerRequests(), []);
    w.clock.tick(1);
    await poll(w);
    assert.equal(w.powerRequests().length, 1);
    assert.equal(w.powerRequests()[0].on, true);
  },
]);
scenario("configuration_010", [
  // a supply is configured as independent with a 30-second heartbeat interval
  (w) => {
    devices(w)[0].lighting = false;
    devices(w)[0].heartbeatMs = 30000;
  },
  // the configuration is applied
  apply,
  // it does not gate lighting
  async (w) => {
    w.setState({ actual: false, desired: false, reachable: false });
    await w.gates(true);
  },
  // its state is reasserted every 30 seconds while reachable
  async (w) => {
    w.setState({ actual: true, desired: true, lastSent: Date.now() });
    w.clock.tick(29999);
    await poll(w);
    assert.deepEqual(w.powerRequests(), []);
    w.clock.tick(1);
    await poll(w);
    assert.equal(w.powerRequests().length, 1);
    assert.equal(w.powerRequests()[0].on, true);
    await report(w, { actual: true });
    w.clock.tick(30000);
    await poll(w);
    assert.equal(w.powerRequests().length, 1);
  },
]);
scenario("configuration_011", [
  // the configuration overrides only the Help button colour
  (w) => {
    w.cfg.styles.help = { buttonColor: "#123456" };
  },
  // the dashboard is displayed
  display,
  // Help uses that colour
  (w) =>
    assert.equal(w.rendered.sections.at(-1).buttons.at(-1).color, "#123456"),
  // other unspecified appearance settings retain their defaults
  (w) => {
    const defaults = w.unit.global.get("stagebox").dashboard_config;
    assert.equal(typeof defaults, "function");
    assert.equal(w.rendered.sections[1].buttons.find(b => b.id === "stage-full").color, "#3d3d48");
  },
]);
scenario("configuration_012", [
  // the shared style defines selected and unselected colours
  (w) => {
    w.cfg.styles.active = "#123456";
    w.cfg.styles.idle = "#654321";
  },
  // it changes between those states
  async (w) => {
    await w.ready();
    w.inactive = (await w.buttons())["Full on"].color;
    await w.select();
  },
  // its button uses the corresponding shared colour
  async (w) => {
    assert.equal(w.inactive, "#654321");
    assert.equal((await w.buttons())["Full on"].color, "#123456");
  },
]);
scenario("configuration_013", [
  // custom zone titles and brightness labels
  (w) => {
    w.cfg.zones[0].label = "Main stage";
    w.cfg.zones[0].brightness.find((b) => b.id === "full").label = "Bright";
  },
  // Lighting is displayed
  display,
  // those configured labels are used
  (w) => {
    assert.equal(w.rendered.sections[1].zoneLabel, "Main stage");
    assert.deepEqual(
      w.rendered.sections[1].buttons.map((b) => b.label),
      ["Off", "Half on", "Bright"],
    );
  },
]);
scenario("configuration_014", [
  // the help URL and unavailable message have surrounding whitespace
  (w) => {
    w.cfg.helpUrl = "  https://example.invalid/help  ";
    w.cfg.qlcUnavailableMessage = "  Please wait  ";
  },
  // those settings are used
  apply,
  // surrounding whitespace is removed
  (w) => {
    assert.equal(w.published().helpUrl, "https://example.invalid/help");
    assert.equal(w.published().qlcUnavailableMessage, "Please wait");
  },
]);
scenario("configuration_015", [
  // no nonblank unavailable message is configured
  (w) => {
    w.cfg.qlcUnavailableMessage = "   ";
  },
  // lighting becomes unavailable
  async (w) => {
    await w.apply();
    await w.unit.send("stagebox_qlc_ws_status_fn", {
      status: { event: "disconnect" },
    });
  },
  // the standard unavailable message is displayed
  (w) => {
    assert.equal(
      w.unit.seen("stagebox_ui_lighting").at(-1).payload.unavailable,
      "Lighting controls unavailable. Please contact a member of our team for help.",
    );
  },
]);
