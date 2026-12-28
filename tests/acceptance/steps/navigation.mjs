import { scenario, assert } from "../support.mjs";
import { PNG } from "pngjs";
import jsQR from "jsqr";
const nav = (w) => w.unit.seen("stagebox_ui_control").at(-1)?.payload;
const status = (w, event) =>
  w.unit.send("stagebox_qlc_ws_status_fn", { status: { event } });
const opened = (w) => w.select("Help");
scenario("navigation_001", [
  // a valid installation configuration
  (w) => assert.ok(w.published()),
  // the dashboard starts
  (w) => w.unit.send("stagebox_dashboard_boot_fn", {}),
  // Maintenance, PIN entry, Restart confirm, Wake shield and Help are initially hidden
  (w) => {
    const hidden = w.unit
      .seen("stagebox_ui_control")
      .flatMap((m) => m.payload.pages?.hide || []);
    for (const p of [
      "Maintenance",
      "PIN entry",
      "Restart confirm",
      "Wake shield",
      "Help",
    ])
      assert.ok(hidden.includes(p));
  },
]);
scenario("navigation_002", [
  // lighting is available
  (w) => w.gates(true),
  // I select Help
  opened,
  // Help is displayed without a lighting or power action
  (w) => {
    assert.equal(nav(w).page, "Help");
    w.noActions();
  },
]);
scenario("navigation_003", [
  // the controller is unavailable and lighting power is off
  (w) => {
    w.unit.global.set("stageboxQlcConnected", false);
    w.setState({ on: false, desired: false });
  },
  // the lighting controls are presented
  (w) => w.model(),
  // Help remains enabled
  async (w) => assert.equal((await w.buttons()).Help.enabled, true),
]);
scenario("navigation_004", [
  // a nonblank help URL is configured
  (w) => assert.ok(w.published().helpUrl),
  // Help is opened
  opened,
  // a QR image encodes that URL
  (w) => {
    const data = w.unit.seen("stagebox_ui_help_content").at(-1).payload;
    const png = PNG.sync.read(
      Buffer.from(data.qrDataUrl.split(",")[1], "base64"),
    );
    const decoded = jsQR(
      new Uint8ClampedArray(png.data),
      png.width,
      png.height,
    );
    assert.equal(decoded?.data, w.cfg.helpUrl);
  },
]);
scenario("navigation_005", [
  // no nonblank help URL is configured
  async (w) => {
    w.cfg.helpUrl = "  ";
    await w.ready();
  },
  // Help is opened
  opened,
  // no QR image is shown
  (w) =>
    assert.equal(
      w.unit.seen("stagebox_ui_help_content").at(-1).payload.qrDataUrl,
      "",
    ),
]);
scenario("navigation_006", [
  // Help is open
  opened,
  // I select Back to Home
  async (w) => {
    w.unit.clear();
    await w.unit.send("stagebox_help_back_fn", {});
  },
  // Lighting is selected and Help is hidden
  (w) => {
    assert.equal(nav(w).page, "Home");
    assert.deepEqual(nav(w).pages.hide, ["Help"]);
  },
  // no lighting or power action is caused by navigation
  (w) => w.noActions(),
]);
scenario("navigation_007", [
  // Lighting is visible
  (w) => w.gates(true),
  // controller contact is lost
  (w) => status(w, "disconnect"),
  // Lighting unavailable replaces Lighting
  async (w) => assert.ok((await w.model()).unavailable),
  // Lighting and Help are hidden
  (w) => assert.equal(nav(w), undefined),
  // the status bar remains available for maintenance access
  (w) => assert.ok(w.unit.seen("stagebox_ui_status_bar").length > 0),
]);
scenario("navigation_008", [
  // a custom unavailable message is configured
  async (w) => {
    w.cfg.qlcUnavailableMessage = "Contact the operator";
    await w.ready();
  },
  // Lighting unavailable is shown
  (w) => status(w, "disconnect"),
  // it displays that message
  (w) =>
    assert.equal(
      w.unit.seen("stagebox_ui_lighting").at(-1).payload.unavailable,
      "Contact the operator",
    ),
]);
scenario("navigation_009", [
  // the controller was unavailable
  (w) => status(w, "disconnect"),
  // contact is restored
  (w) => status(w, "connect"),
  // Lighting is selected and Lighting unavailable is hidden
  (w) => {
    assert.equal(nav(w), undefined);
    assert.equal(w.unit.seen("stagebox_ui_lighting").at(-1).payload.unavailable, "");
  },
]);
scenario("navigation_010", [
  // the controller is already connected and Help is open
  async (w) => {
    await status(w, "connect");
    await opened(w);
  },
  // its healthy connection status is refreshed
  (w) => status(w, "connect"),
  // Help remains selected
  (w) => assert.equal(nav(w).page, "Help"),
]);
scenario("navigation_011", [
  // the controller is <status>
  (w, state) => status(w, state === "connected" ? "connect" : "disconnect"),
  // the status bar reads "<summary>"
  (w, summary) =>
    assert.equal(
      w.unit.seen("stagebox_ui_status_bar").at(-1).payload,
      summary,
    ),
  // its appearance matches that state
  (w) => {
    const m = w.unit.seen("stagebox_ui_status_bar").at(-1);
    assert.equal(
      m.ui_update.class,
      m.payload === "OK" ? "connected" : "disconnected",
    );
  },
]);
