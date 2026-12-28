import { execFileSync } from "node:child_process";
import { scenario, assert } from "../support.mjs";
import { system } from "../fixtures/system.mjs";
const dashboard = (w) => system(w);
const desktop = (w) => {
  system(w);
  assert.equal(w.system.run("screen", "desktop"), 0);
  w.system.clear();
};
const noGuard = (w) =>
  assert.ok(
    !w.system
      .calls()
      .some(
        (c) =>
          c[0] === "systemctl" &&
          c.includes("start") &&
          c.includes("stagebox-boot-guard.service"),
      ),
  );
const recovering = (w) => {
  system(w);
  w.system.file("stagebox-kiosk/ever-healthy");
  w.system.update({ browser: false });
  w.system.watch();
  assert.equal(w.system.guardMode(), "recovering");
};
const guardModel = (w) =>
  JSON.parse(
    execFileSync(
      new URL("../../../.venv/bin/python", import.meta.url).pathname,
      [
        new URL("../fixtures/guard-model.py", import.meta.url).pathname,
        w.system.root,
        w.system.guardMode() || "starting",
      ],
      { encoding: "utf8" },
    ),
  );
scenario("display_005", [
  // dashboard mode is active and blanking is enabled
  (w) => system(w, { stagebox_display_blank_seconds: 45 }),
  // the configured idle interval passes without input
  (w) => {
    w.system.update({ idleElapsed: 45 });
    assert.equal(w.system.run("blank", "run"), 0);
  },
  // display blanking occurs
  (w) =>
    assert.ok(
      w.system
        .calls()
        .some((c) => c[0] === "curl" && c.some((a) => a.endsWith("/blank/on"))),
    ),
]);
scenario("display_006", [
  // wake shielding is disabled
  (w) => system(w, { stagebox_display_wake_shield: false }),
  // the display blanks
  (w) => w.system.run("blank", "off"),
  // no dashboard wake shield is shown
  (w) =>
    assert.ok(
      !w.system
        .calls()
        .some((c) => c[0] === "curl" && c.some((a) => a.endsWith("/blank/on"))),
    ),
]);
scenario("display_007", [
  // panel power-off is disabled and wake shielding is enabled
  (w) =>
    system(w, {
      stagebox_display_hdmi_power_off: false,
      stagebox_display_wake_shield: true,
    }),
  // the display blanks
  (w) => w.system.run("blank", "off"),
  // the wake shield is shown and panel power remains on
  (w) => {
    assert.ok(
      w.system
        .calls()
        .some((c) => c[0] === "curl" && c.some((a) => a.endsWith("/blank/on"))),
    );
    assert.ok(
      !w.system
        .calls()
        .some(
          (c) =>
            c[0] === "vcgencmd" || (c[0] === "wlopm" && c.includes("--off")),
        ),
    );
  },
]);
scenario("display_008", [
  // dashboard mode is active
  dashboard,
  // screen mode changes to desktop
  (w) => w.system.run("screen", "desktop"),
  // the kiosk closes and idle blanking pauses
  (w) => {
    assert.equal(w.system.code, 0);
    assert.equal(w.system.units["stagebox-kiosk.service"], false);
    assert.ok(w.system.read("stagebox-blank/paused") !== null);
  },
]);
scenario("display_009", [
  // desktop mode is active with blanking paused
  desktop,
  // screen mode changes to dashboard
  (w) => w.system.run("screen", "dashboard"),
  // the kiosk opens and idle blanking resumes
  (w) => {
    assert.equal(w.system.code, 0);
    assert.equal(w.system.units["stagebox-kiosk.service"], true);
    assert.equal(w.system.read("stagebox-blank/paused"), null);
  },
]);
scenario("display_010", [
  // dashboard mode is active and the panel is healthy
  dashboard,
  // idle blanking has stopped unexpectedly
  (w) => {
    w.system.units[w.system.vars.stagebox_display_blank_unit] = false;
    w.system.save();
  },
  // the configured recovery interval passes
  (w) => w.system.watch(),
  // idle blanking is restored
  (w) => {
    assert.ok(
      w.system
        .calls()
        .some(
          (c) =>
            c[0] === "systemctl" &&
            c.includes("restart") &&
            c.includes(w.system.vars.stagebox_display_blank_unit),
        ),
    );
  },
]);
scenario("display_011", [
  // dashboard mode is active and the panel is already blanked
  (w) => {
    system(w);
    w.system.file("stagebox-blank/blanked");
  },
  // blanking health is checked
  (w) => w.system.run("screen", "sync-blanking"),
  // the panel is not woken merely by that check
  (w) => {
    assert.equal(w.system.code, 0);
    assert.equal(w.system.read("stagebox-blank/blanked"), "");
    assert.ok(
      !w.system
        .calls()
        .some(
          (c) =>
            c[0] === "wlopm" ||
            c[0] === "vcgencmd" ||
            (c[0] === "curl" && c.some((a) => a.endsWith("/blank/off"))),
        ),
    );
  },
]);
scenario("display_012", [
  // desktop mode is active
  desktop,
  // blanking health is checked
  (w) => w.system.run("screen", "sync-blanking"),
  // blanking remains paused
  (w) => {
    assert.equal(w.system.code, 0);
    assert.ok(w.system.read("stagebox-blank/paused") !== null);
    assert.deepEqual(w.system.calls(), []);
  },
]);
scenario("kiosk_001", [
  // startup shielding is enabled and the panel has never been healthy
  (w) => {
    system(w);
    w.system.update({ browser: false });
  },
  // the desktop session starts
  (w) => w.system.watch(),
  // a full-screen guard shows the configured starting message
  (w) => {
    assert.equal(w.system.guardMode(), "starting");
    assert.equal(w.system.units["stagebox-boot-guard.service"], true);
    w.guard = guardModel(w);
    assert.equal(w.guard.text, "Test starting");
    assert.ok(w.guard.calls.some((c) => c[0] === "fullscreen"));
    assert.ok(
      w.guard.calls.some((c) => c[0] === "set_keep_above" && c[1] === true),
    );
  },
  // touches cannot reach desktop controls
  (w) => {
    assert.deepEqual(w.guard.swallows, {
      "button-press-event": true,
      "button-release-event": true,
      "scroll-event": true,
      "touch-event": true,
    });
  },
]);
scenario("kiosk_002", [
  // the guard is visible
  (w) => {
    system(w);
    w.system.units["stagebox-boot-guard.service"] = true;
    w.system.save();
  },
  // the dashboard service responds
  (w) => w.system.update({ controller: true }),
  // its browser window is not running
  (w) => w.system.update({ browser: false }),
  // panel health is checked
  (w) => w.system.watch(),
  // the guard remains visible
  (w) => assert.equal(w.system.units["stagebox-boot-guard.service"], true),
]);
const visible = (w) => {
  system(w, {
    kiosk_boot_guard_hide_delay_seconds: 3,
    kiosk_kiosk_watch_interval_seconds: 1,
  });
  w.system.units["stagebox-boot-guard.service"] = true;
  w.system.save();
};
const hidden = (w) =>
  assert.equal(w.system.units["stagebox-boot-guard.service"], false);
scenario("kiosk_003", [
  // the guard is visible
  visible, // the kiosk and browser remain healthy for the configured hide delay
  (w) => w.system.watch(4), // the guard is hidden
  hidden,
]);
scenario("kiosk_004", [
  // dashboard mode is active and the panel has previously been healthy
  (w) => {
    system(w);
    w.system.file("stagebox-kiosk/ever-healthy");
  },
  // the browser exits unexpectedly
  (w) => {
    w.system.update({ browser: false });
    w.system.watch();
  },
  // the guard shows the configured recovering message
  (w) => {
    assert.equal(w.system.guardMode(), "recovering");
    assert.equal(guardModel(w).text, "Test recovering");
  },
]);
scenario("kiosk_005", [
  // the guard is showing recovery
  recovering,
  // the configured failure grace expires without a healthy panel
  (w) => {
    w.system.update({
      now:
        w.system.control.now +
        w.system.vars.kiosk_boot_guard_failure_grace_seconds,
    });
    w.system.watch();
  },
  // it shows the configured unavailable message
  (w) => {
    assert.equal(w.system.guardMode(), "unavailable");
    assert.equal(guardModel(w).text, "Test unavailable");
  },
]);
scenario("kiosk_006", [
  // the recovering guard is visible
  (w) => {
    visible(w);
    w.system.file("stagebox-kiosk/ever-healthy");
    w.system.update({ browser: false });
    w.system.watch();
  },
  // the panel becomes healthy for the configured hide delay
  (w) => {
    w.system.update({ browser: true });
    w.system.watch(4);
  },
  // the guard is hidden
  hidden,
]);
scenario("kiosk_007", [
  // desktop mode is active
  desktop,
  // kiosk exit is handled
  (w) => w.system.run("screen", "on-kiosk-exit"),
  // the guard is not started
  noGuard,
]);
scenario("kiosk_008", [
  // the kiosk and browser are healthy
  dashboard,
  // controller contact is lost
  (w) => w.system.update({ controller: false }),
  // the desktop guard is not started for that loss
  (w) => {
    w.system.watch();
    noGuard(w);
  },
  // the dashboard handles lighting availability
  async (w) => {
    await w.unit.send("stagebox_qlc_ws_status_fn", {
      status: { event: "disconnect" },
    });
    assert.equal(
      w.unit.seen("stagebox_ui_lighting").at(-1).payload.unavailable,
      w.published().qlcUnavailableMessage,
    );
  },
]);
scenario("kiosk_009", [
  // the panel has previously been healthy
  (w) => {
    system(w);
    w.system.file("stagebox-kiosk/ever-healthy");
  },
  // screen mode returns from desktop to dashboard
  (w) => {
    w.system.run("screen", "desktop");
    w.system.run("screen", "dashboard");
    w.system.update({ browser: false });
    w.system.watch();
  },
  // it is not treated as an initial boot
  (w) => {
    assert.equal(w.system.read("stagebox-kiosk/ever-healthy"), "");
    assert.equal(w.system.guardMode(), "recovering");
  },
]);
scenario("kiosk_010", [
  // the dashboard service is not yet available
  (w) => {
    system(w);
    w.system.update({ dashboardReadyAfter: 3 });
  },
  // the kiosk starts
  (w) => {
    const text = execFileSync("cat", [w.system.paths["kiosk-unit"]], {
      encoding: "utf8",
    });
    w.preStart = text
      .split("\n")
      .find((line) => line.startsWith("ExecStartPre=/bin/bash -c "));
    assert.ok(w.preStart);
    const command = w.preStart.slice("ExecStartPre=/bin/bash -c '".length, -1);
    w.output = execFileSync("bash", ["-c", command], {
      env: w.system.env,
      encoding: "utf8",
      timeout: 5000,
    });
  },
  // its browser waits for dashboard availability
  (w) => {
    const calls = w.system.calls();
    assert.equal(calls.filter((c) => c[0] === "curl").length, 3);
    assert.equal(calls.filter((c) => c[0] === "sleep").length, 2);
  },
]);
