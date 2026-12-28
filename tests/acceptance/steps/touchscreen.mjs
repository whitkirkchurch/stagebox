import { scenario, assert } from "../support.mjs";
import {
  open,
  api,
  inject,
  settled,
  noHardware,
} from "../fixtures/browser.mjs";
// Same checks are also reusable against a deployed dashboard.
import {
  allowsPageScrolling,
  findClipped,
  findOutsideScreenEdges,
  findOutsideViewport,
  findUnreachableControls,
} from "../../dashboard/layout.mjs";
scenario("touchscreen_background", [
  // the touchscreen viewport is 720 pixels wide and 1280 pixels high
  (w) => {
    w.viewport = { width: 720, height: 1280 };
  },
]);
scenario("touchscreen_001", [
  // "<page>" is displayed
  (w, name) => open(w, name),
  // its content is not clipped by fixed containers
  async (w) => assert.deepEqual(await w.page.evaluate(findClipped, 2), []),
  // every page except Maintenance, System checks and Restart confirm fits above the status bar without scrolling
  async (w) => {
    const check = allowsPageScrolling(new URL(w.page.url()).pathname)
      ? findUnreachableControls
      : findOutsideViewport;
    assert.deepEqual(await w.page.evaluate(check, 2), []);
  },
  // actionable controls can be reached
  async (w) => {
    assert.deepEqual(await w.page.evaluate(findOutsideScreenEdges, 2), []);
    for (const control of await w.page
      .locator(".stagebox-page button:not([disabled]), .stagebox-navigation button:not([disabled])")
      .all()) {
      await control.scrollIntoViewIfNeeded();
      assert.ok(await control.isVisible());
    }
    assert.deepEqual(await w.page.evaluate(findUnreachableControls, 2), []);
  },
]);
scenario("touchscreen_002", [
  // enough visible scenes to exceed the viewport
  async (w) => {
    for (let i = 0; i < 25; i++)
      w.cfg.zones.push({
        id: `extra-${i}`,
        label: `Extra ${i}`,
        fixtureGroup: `Extra ${i}`,
        brightness: [{ id: "full", label: "Extra full", level: 100 }],
        colours: [{ id: "white", label: "White", rgb: [255, 255, 255] }],
      });
  },
  // Lighting is displayed
  (w) => open(w),
  // the viewport check reports overflowing content
  async (w) =>
    assert.ok((await w.page.evaluate(findOutsideViewport, 2)).length > 0),
]);
scenario("touchscreen_003", [
  // a dashboard page is displayed
  (w) => open(w),
  // no dashboard sidebar or app bar is shown
  async (w) => {
    for (const selector of [".v-app-bar", ".v-navigation-drawer"])
      for (const el of await w.page.locator(selector).all())
        assert.equal(await el.isVisible(), false);
  },
]);
scenario("touchscreen_004", [
  // scene controls or the status bar are held or tapped
  async (w) => {
    await open(w);
    await w.page
      .locator(".stagebox-lights__btn")
      .first()
      .dispatchEvent("pointerdown");
    await w.page.locator(".stagebox-status-bar").dispatchEvent("pointerdown");
  },
  // their text is not selected
  async (w) => {
    assert.equal(
      await w.page
        .locator(".stagebox-lights__btn")
        .first()
        .evaluate((el) => getComputedStyle(el).userSelect),
      "none",
    );
    assert.equal(
      await w.page
        .locator(".stagebox-status-bar")
        .evaluate((el) => getComputedStyle(el).userSelect),
      "none",
    );
    assert.equal(
      await w.page.evaluate(() => window.getSelection().toString()),
      "",
    );
  },
]);
scenario("touchscreen_005", [
  // a scene control is disabled by controller or power availability
  async (w) => {
    await open(w);
    await api({
      globals: {
        stageboxPower: {
          lighting: {
            desired: false,
            actual: false,
            reachable: true,
            lastSeen: Date.now(),
            lastSeenElapsed: 0,
          },
        },
      },
      messages: [{ id: "stagebox_scene_ui_sync_fn", msg: {} }],
    });
    await settled(w);
    assert.equal(
      await w.page
        .getByRole("button", { name: "stage brightness full on", exact: true })
        .isDisabled(),
      true,
    );
  },
  // I tap it
  async (w) => {
    const p = await w.page
      .getByRole("button", { name: "stage brightness full on", exact: true })
      .boundingBox();
    await w.page.touchscreen.tap(p.x + 20, p.y + 20);
    await settled(w);
  },
  // no scene start is requested
  noHardware,
]);
scenario("touchscreen_006", [
  // a configured scene changes from inactive to running
  async (w) => {
    await open(w);
    w.off = await w.page
      .getByRole("button", { name: "stage brightness full on", exact: true })
      .evaluate((el) => getComputedStyle(el).backgroundColor);
    const data = await api({});
    await inject("stagebox_qlc_reply_fn", { payload: `FUNCTION|${data.functions["stagebox stage brightness full"]}|Running` });
  },
  // its button is refreshed
  (w) => settled(w),
  // its appearance changes from the configured inactive style to the active style
  async (w) => {
    const on = await w.page
      .getByRole("button", { name: "stage brightness full on", exact: true })
      .evaluate((el) => getComputedStyle(el).backgroundColor);
    const expected = await w.page.evaluate(
      (styles) => [styles.idle, styles.active].map((colour) => {
        const swatch = document.createElement("span");
        swatch.style.backgroundColor = colour;
        return swatch.style.backgroundColor;
      }),
      w.published().styles,
    );
    assert.deepEqual([w.off, on], expected);
  },
]);
scenario("touchscreen_007", [
  // a help URL is configured
  (w) => assert.ok(w.cfg.helpUrl),
  // Help is displayed
  (w) => open(w, "Help"),
  // the QR image fits within the page width without clipping
  async (w) => {
    const img = w.page.locator(".stagebox-help__qr-img");
    await img.waitFor();
    assert.equal(
      await img.evaluate((el) => el.complete && el.naturalWidth > 0),
      true,
    );
    const rect = await img.boundingBox();
    assert.ok(rect.x >= 0 && rect.x + rect.width <= 720);
  },
]);
scenario("touchscreen_008", [
  // a status-bar hold is in progress
  async (w) => {
    await open(w);
    await w.page.locator(".stagebox-status-bar").dispatchEvent("pointerdown");
    await w.page.clock.runFor(1000);
  },
  // that status bar is removed from the displayed interface
  async (w) => {
    await w.page.evaluate(() => window.stagebox.destroy());
  },
  // the abandoned hold cannot later open PIN entry
  async (w) => {
    await w.page.clock.runFor(6000);
    await settled(w);
    assert.equal((await api()).pinOpen, false);
    assert.equal(await w.page.locator(".stagebox-status-bar").count(), 0);
  },
]);
scenario("touchscreen_009", [
  (w) => open(w, "Home"),
  async (w) => {
    const bounds = async (name) =>
      w.page.getByRole("button", { name, exact: true }).boundingBox();
    const height = async (name) => (await bounds(name)).height;
    assert.equal(await height("Sound"), 2 * (await height("All off")));
    assert.equal(await height("Lights"), 2 * (await height("All off")));
    const sound = await bounds("Sound");
    const lights = await w.page
      .getByRole("button", { name: "Lights", exact: true })
      .boundingBox();
    const off = await w.page
      .getByRole("button", { name: "All off", exact: true })
      .boundingBox();
    assert.equal(lights.y - sound.y - sound.height, 32);
    assert.equal(off.y - lights.y - lights.height, 32);
  },
  async (w) => {
    const allOff = await w.page
      .getByRole("button", { name: "All off", exact: true })
      .boundingBox();
    const help = await w.page
      .getByRole("button", { name: "Help", exact: true })
      .boundingBox();
    assert.equal(help.y - allOff.y - allOff.height, 32);
  },
  async (w) => {
    await w.page.getByRole("button", { name: "Sound", exact: true }).click();
    await w.page.waitForURL("**/dashboard/sound");
    await w.page.getByRole("button", { name: "Back", exact: true }).click();
  },
  async (w) => {
    await w.page.waitForURL("**/dashboard/home");
    await noHardware();
  },
  async (w) => {
    await w.page.getByRole("button", { name: "Lights", exact: true }).click();
    await w.page.waitForURL("**/dashboard/lights");
    assert.equal(
      await w.page.getByRole("button", { name: "Help", exact: true }).count(),
      0,
    );
    await w.page.getByRole("button", { name: "Back", exact: true }).click();
  },
  async (w) => {
    await w.page.waitForURL("**/dashboard/home");
    await noHardware();
  },
  async (w) => {
    await w.page.getByRole("button", { name: "Help", exact: true }).click();
    await w.page.waitForURL("**/dashboard/help");
  },
  async (w) => {
    assert.equal(
      await w.page
        .getByRole("heading", { name: "Help", exact: true })
        .isVisible(),
      true,
    );
    await noHardware();
  },
  async (w) => {
    await w.page.getByRole("button", { name: "Back", exact: true }).click();
  },
  async (w) => {
    await w.page.waitForURL("**/dashboard/home");
    await noHardware();
  },
]);
scenario("touchscreen_010", [
  async (w, name) => {
    w.pageTitleExpected = name;
    await open(w, name === "Lights" ? "Lighting" : name);
  },
  async (w) => {
    const title = w.page.locator("h1.stagebox-page-title");
    assert.equal(await title.textContent(), w.pageTitleExpected);
    assert.deepEqual(
      await title.evaluate((el) => {
        const style = getComputedStyle(el);
        return [style.fontSize, style.fontWeight, style.lineHeight];
      }),
      ["34px", "600", "42.5px"],
    );
  },
]);
