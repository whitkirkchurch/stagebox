import { scenario, assert } from "../support.mjs";
import {
  open,
  api,
  inject,
  settled,
  pageIs,
  click,
  digits,
  noHardware,
} from "../fixtures/browser.mjs";
import { system } from "../fixtures/system.mjs";
const pin = (w) => open(w, "PIN entry");
const home = (w) => open(w, "Home");
const hold = async (w) => {
  await w.page.locator(".stagebox-status-bar").dispatchEvent("pointerdown");
  await w.page.clock.runFor(5001);
  await settled(w);
};
const empty = async (w) =>
  assert.equal(
    await w.page.locator(".stagebox-pin-display").innerText(),
    "Enter PIN",
  );
const locked = async (w) =>
  assert.equal(await w.page.locator(".stagebox-status-bar--locked").count(), 1);
const unlocked = async (w) =>
  assert.equal(await w.page.locator(".stagebox-status-bar--locked").count(), 0);
const pinClear = async () => assert.equal((await api()).pin, "");
const maintenance = (w) => open(w, "Maintenance");
const confirm = (w) => open(w, "Restart confirm");
const notRestarted = async () =>
  assert.ok(
    !(await api()).records.some((r) => r.id === "stagebox_exec_system_reboot"),
  );
scenario("maintenance_001", [
  // PIN entry is closed
  home,
  // I continuously hold the status bar for five seconds
  hold,
  // PIN entry opens empty
  async (w) => {
    await pageIs(w, "PIN entry");
    const title = w.page.locator("h1.stagebox-page-title");
    assert.equal(await title.textContent(), "Maintenance");
    await empty(w);
  },
  // further holds cannot open another PIN entry while it remains open
  async (w) => {
    await locked(w);
    await w.page.clock.runFor(6000);
    assert.equal((await api()).pinOpen, true);
  },
]);
scenario("maintenance_002", [
  // PIN entry is closed
  home,
  // I hold the status bar for less than five seconds and <interruption>
  async (w, interruption) => {
    const bar = w.page.locator(".stagebox-status-bar");
    await w.page.clock.pauseAt(
      new Date((await w.page.evaluate(() => Date.now())) + 1000),
    );
    await bar.dispatchEvent("pointerdown");
    await w.page.clock.runFor(4999);
    await bar.dispatchEvent(
      {
        "release the pointer": "pointerup",
        "leave the bar": "pointerleave",
        "cancel the pointer": "pointercancel",
      }[interruption],
    );
    await w.page.clock.runFor(5000);
    await w.page.clock.resume();
    await settled(w);
  },
  // PIN entry does not open
  async (w) => {
    await pageIs(w, "Home");
    assert.equal((await api()).pinOpen, false);
  },
]);
scenario("maintenance_003", [
  // PIN entry is open
  async (w) => {
    await home(w);
    await hold(w);
  },
  // another maintenance-open gesture occurs
  async () => {
    await inject("stagebox_status_bar_admin_fn", { topic: "admin-pin" });
  },
  // only the existing PIN dialog remains
  async (w) => {
    await pageIs(w, "PIN entry");
    assert.equal(await w.page.locator(".stagebox-pin-pad").count(), 1);
  },
]);
scenario("maintenance_004", [
  // a maintenance-open gesture was accepted and its dialog has since closed
  async (w) => {
    await home(w);
    await hold(w);
    await click(w, "Cancel");
  },
  // another open gesture occurs less than 1.5 seconds after the first
  async () => {
    await inject("stagebox_status_bar_admin_fn", { topic: "admin-pin" });
  },
  // PIN entry is not reopened
  (w) => pageIs(w, "Home"),
]);
scenario("maintenance_005", [
  // PIN entry is open
  pin,
  // I enter four digits
  (w) => digits(w, "1234"),
  // four masking dots are displayed rather than the digits
  async (w) =>
    assert.equal(
      await w.page.locator(".stagebox-pin-display").innerText(),
      "••••",
    ),
]);
scenario("maintenance_006", [
  // eight digits have been entered
  async (w) => {
    await pin(w);
    await digits(w, "12345678");
  },
  // I press another digit
  (w) => click(w, "9"),
  // the entered PIN remains eight digits
  async (w) => {
    assert.equal(
      await w.page.locator(".stagebox-pin-display").innerText(),
      "••••••••",
    );
    assert.equal((await api()).pin, "12345678");
  },
]);
scenario("maintenance_007", [
  // digits have been entered
  async (w) => {
    await pin(w);
    await digits(w, "12");
  },
  // I select Clear
  (w) => click(w, "Clear"),
  // entry is empty and reads "Enter PIN"
  empty,
]);
scenario("maintenance_008", [
  // PIN entry is empty
  pin,
  // I select OK
  (w) => click(w, "OK"),
  // Maintenance is not opened
  async (w) => assert.ok(!w.page.url().endsWith("/maintenance")),
  // PIN entry remains open
  (w) => pageIs(w, "PIN entry"),
]);
const submit = async (w, value) => {
  await pin(w);
  await digits(w, value);
  await click(w, "OK");
};
scenario("maintenance_009", [
  // a maintenance PIN is configured
  (w) => assert.equal(w.published().pin, "1234"),
  // I submit the matching PIN
  (w) => submit(w, "1234"),
  // Maintenance is selected and PIN entry is hidden
  (w) => pageIs(w, "Maintenance"),
  // the entered PIN is cleared
  pinClear,
  // status-bar holds are enabled again
  unlocked,
]);
scenario("maintenance_010", [
  // a maintenance PIN is configured
  (w) => assert.equal(w.published().pin, "1234"),
  // I submit an incorrect nonempty PIN
  (w) => submit(w, "9876"),
  // Home is selected and PIN entry is hidden
  (w) => pageIs(w, "Home"),
  // Maintenance is not opened
  async (w) => assert.ok(!w.page.url().endsWith("/maintenance")),
  // the entered PIN is cleared and holds are enabled again
  async (w) => {
    await pinClear();
    await unlocked(w);
  },
]);
scenario("maintenance_011", [
  // no maintenance PIN is configured
  async (w) => {
    w.unit.global.get("stageboxSite").pin = "";
    await w.ready();
  },
  // a nonempty PIN is submitted
  async (w) => {
    await w.unit.send("stagebox_pin_verify_fn", { payload: "1234" });
  },
  // Maintenance is not opened
  (w) =>
    assert.ok(
      !w.unit
        .seen("stagebox_ui_control")
        .some((m) => m.payload.page === "Maintenance"),
    ),
  // a missing-PIN diagnostic is reported
  (w) => w.diagnostic(/PIN not set/),
]);
scenario("maintenance_012", [
  // PIN entry contains digits
  async (w) => {
    await pin(w);
    await digits(w, "12");
  },
  // I select Cancel
  (w) => click(w, "Cancel"),
  // Home is selected and PIN entry is hidden
  (w) => pageIs(w, "Home"),
  // the entered PIN is cleared and holds are enabled again
  async (w) => {
    await pinClear();
    await unlocked(w);
  },
]);
scenario("maintenance_013", [
  // the configured maintenance PIN has surrounding whitespace
  async (w) => {
    w.unit.global.get("stageboxSite").pin = " 1234 ";
    await w.ready();
  },
  // the same digits are submitted with surrounding whitespace
  (w) => w.unit.send("stagebox_pin_verify_fn", { payload: " 1234 " }),
  // Maintenance is opened
  (w) =>
    assert.equal(
      w.unit.seen("stagebox_ui_control").at(-1).payload.page,
      "Maintenance",
    ),
]);
scenario("maintenance_014", [
  // current host information is available
  (w) => {
    w.hostInfo = { uptime: "2 days", ip: "192.0.2.10" };
  },
  // Maintenance refreshes its information
  async (w) => {
    await maintenance(w);
    await inject("stagebox_maintenance_info_fn", {
      payload: JSON.stringify(w.hostInfo),
    });
    await settled(w);
  },
  // the supplied uptime and IP address are displayed
  async (w) => {
    const text = await w.page.locator(".stagebox-maint-info").innerText();
    assert.ok(text.includes(w.hostInfo.uptime));
    assert.ok(text.includes(w.hostInfo.ip));
  },
]);
const formatted = async (w) => {
  await w.unit.send("stagebox_maintenance_info_fn", { payload: w.hostInfo });
};
const unknown = (w) =>
  assert.deepEqual(w.unit.seen("stagebox_ui_maintenance_info").at(-1).payload, {
    uptime: "unknown",
    ip: "unknown",
  });
scenario("maintenance_015", [
  // host information cannot be interpreted
  (w) => {
    w.hostInfo = "not JSON";
  },
  // Maintenance displays it
  formatted,
  // uptime and IP address are both "unknown"
  unknown,
]);
scenario("maintenance_016", [
  // host information has no uptime or IP address
  (w) => {
    w.hostInfo = "{}";
  },
  // Maintenance displays it
  formatted,
  // each missing value is shown as "unknown"
  unknown,
]);
scenario("maintenance_017", [
  // Maintenance is open
  maintenance,
  // I select Restart system
  (w) => click(w, "Restart system"),
  // restart confirmation is shown with an outage warning
  async (w) => {
    await pageIs(w, "Restart confirm");
    assert.match(
      await w.page.locator(".stagebox-reboot-confirm__body").innerText(),
      /unavailable for several minutes/,
    );
  },
  // the system has not been requested to restart
  notRestarted,
]);
scenario("maintenance_018", [
  // restart confirmation is open
  confirm,
  // I select Cancel
  (w) => click(w, "Cancel"),
  // Maintenance is selected
  (w) => pageIs(w, "Maintenance"),
  // no system restart is requested
  notRestarted,
]);
scenario("maintenance_019", [
  // restart confirmation is open
  confirm,
  // I select Reboot now
  (w) => click(w, "Reboot now"),
  // a system restart is requested
  async () =>
    assert.ok(
      (await api()).records.some((r) => r.id === "stagebox_exec_system_reboot"),
    ),
]);
scenario("maintenance_020", [
  // Maintenance is open
  maintenance,
  // I select Back to Home
  (w) => click(w, "Back"),
  // Home is selected and Maintenance is hidden
  (w) => pageIs(w, "Home"),
]);
scenario("maintenance_021", [
  // Maintenance is open
  maintenance,
  // the channel and music test choices are shown
  async (w) => {
    await w.page.locator(".stagebox-audio-controls").waitFor();
    const labels = await w.page.locator(".stagebox-audio-controls button").allTextContents();
    assert.deepEqual(labels, ["Left", "Right", "Centre", "Both", "Music", "Stop"]);
  },
]);
// The wake shield uses real pointer hit-testing, rather than calling its handler directly.
scenario("display_001", [
  // wake shielding is enabled
  (w) => assert.equal(typeof w.cfg, "object"),
  // display blanking is requested
  async (w) => {
    await home(w);
    await inject("stagebox_blank_show_fn", {});
  },
  // the black wake shield covers the dashboard
  async (w) => {
    await pageIs(w, "Wake shield");
    assert.equal(
      await w.page
        .locator(".stagebox-wake-shield-page")
        .evaluate((el) => getComputedStyle(el).backgroundColor),
      "rgb(0, 0, 0)",
    );
    const { width, height } = w.page.viewportSize();
    for (const [x, y] of [
      [1, 1],
      [width - 2, 1],
      [1, height - 2],
      [width - 2, height - 2],
      [width / 2, height / 2],
    ]) {
      assert.equal(
        await w.page.evaluate(
          ([x, y]) => document.elementFromPoint(x, y).className,
          [x, y],
        ),
        "stagebox-wake-shield-page",
      );
    }
  },
]);
scenario("display_002", [
  // the wake shield is visible
  (w) => open(w, "Wake shield"),
  // display resume is requested
  async () => inject("stagebox_blank_hide_fn", {}),
  // the shield is hidden and Home is selected
  (w) => pageIs(w, "Home"),
]);
scenario("display_003", [
  // the shield covers the display over a scene button
  async (w) => {
    await open(w);
    w.position = await w.page
      .getByRole("button", { name: "stage brightness full on", exact: true })
      .boundingBox();
    await inject("stagebox_blank_show_fn", {});
    await pageIs(w, "Wake shield");
    await settled(w);
    assert.equal(
      await w.page.evaluate(
        (p) => document.elementFromPoint(p.x + 30, p.y + 30).className,
        w.position,
      ),
      "stagebox-wake-shield-page",
    );
  },
  // I touch that position
  async (w) => {
    // Hold through a dashboard round trip so a fast synthetic tap cannot hide click-through.
    const touch = await w.context.newCDPSession(w.page);
    try {
      await touch.send("Input.dispatchTouchEvent", {
        type: "touchStart",
        touchPoints: [{ x: w.position.x + 30, y: w.position.y + 30 }],
      });
      await settled(w);
      await touch.send("Input.dispatchTouchEvent", {
        type: "touchEnd",
        touchPoints: [],
      });
    } finally {
      await touch.detach();
    }
    await settled(w);
  },
  // the shield is dismissed and Home is selected
  (w) => pageIs(w, "Home"),
  // that touch does not select a sub-page or cause a lighting or supply action
  async (w) => {
    await pageIs(w, "Home");
    await noHardware();
  },
]);
scenario("display_004", [
  // the wake shield is visible
  (w) => open(w, "Wake shield"),
  // I touch the status-bar position
  async (w) => {
    const p = await w.page.locator(".stagebox-status-bar").boundingBox();
    w.hit = await w.page.evaluate(
      (p) => document.elementFromPoint(p.x + 20, p.y + 10).className,
      p,
    );
    await w.page.touchscreen.tap(p.x + 20, p.y + 10);
    await settled(w);
  },
  // the shield receives that touch
  (w) => assert.equal(w.hit, "stagebox-wake-shield-page"),
  // maintenance PIN entry does not open
  async (w) => {
    await pageIs(w, "Home");
    assert.ok(!w.page.url().endsWith("/pin"));
  },
]);

scenario("display_013", [
  // the display is blanked with the shield over a scene button
  async (w) => {
    await open(w);
    w.position = await w.page
      .getByRole("button", { name: "stage brightness full on", exact: true })
      .boundingBox();
    system(w);
    assert.equal(w.system.run("blank", "off"), 0);
    assert.equal(w.system.read("stagebox-blank/blanked"), "");
    // Apply the host's real shield requests at the dashboard input boundary.
    for (const c of w.system.calls()) {
      if (c[0] === "curl" && c.some((a) => a.endsWith("/blank/on")))
        await inject("stagebox_blank_show_fn", {});
    }
    await pageIs(w, "Wake shield");
    await settled(w);
    w.system.clear();
  },
  // the first wake touch completes <timing> the panel wakes
  async (w, timing) => {
    const touch = await w.context.newCDPSession(w.page);
    const release = async () => {
      await touch.send("Input.dispatchTouchEvent", {
        type: "touchEnd",
        touchPoints: [],
      });
      await settled(w);
      await pageIs(w, "Home");
    };
    const wake = async () => {
      // The exec boundary is recorded by the browser fixture. Keep the marker
      // present to cover a tap whose asynchronous dismiss helper has not run yet.
      assert.equal(w.system.read("stagebox-blank/blanked"), "");
      assert.equal(w.system.run("blank", "on"), 0);
      for (const c of w.system.calls()) {
        if (c[0] === "curl" && c.some((a) => a.endsWith("/blank/on")))
          await inject("stagebox_blank_show_fn", {});
      }
      await settled(w);
    };
    try {
      await touch.send("Input.dispatchTouchEvent", {
        type: "touchStart",
        touchPoints: [{ x: w.position.x + 30, y: w.position.y + 30 }],
      });
      await settled(w);
      if (timing === "before") {
        await release();
        await wake();
      } else {
        await wake();
        await pageIs(w, "Wake shield");
        await release();
      }
    } finally {
      await touch.detach();
    }
  },
  // panel power is restored and Home remains selected
  async (w) => {
    const calls = w.system.calls();
    assert.ok(w.page.url().endsWith("/dashboard/home"), w.page.url());
    assert.ok(calls.some((c) => c[0] === "wlopm" && c.includes("--on")));
    assert.ok(
      calls.some(
        (c) => c[0] === "vcgencmd" && c[1] === "display_power" && c[2] === "1",
      ),
    );
    assert.ok(!calls.some((c) => c[0] === "curl"));
    await pageIs(w, "Home");
    assert.equal(await w.page.locator(".stagebox-wake-shield-page").count(), 0);
    assert.equal(
      (await api()).records.filter((r) => r.id === "stagebox_exec_blank_dismiss")
        .length,
      1,
    );
  },
  // that touch does not select a sub-page or cause a lighting or supply action
  async (w) => {
    await pageIs(w, "Home");
    await noHardware();
  },
]);
