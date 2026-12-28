import { scenario, assert } from "../support.mjs";
import { supplies } from "../fixtures/power.mjs";
import { system } from "../fixtures/system.mjs";
const inspect = async (w) => {
  await w.unit.send("stagebox_health_fn", {});
  w.health = w.unit.seen("stagebox_http_health_res").at(-1);
};
const healthy = (w) => assert.equal(w.health.statusCode, 200);
scenario("operations_001", [
  // the controller is <contact>
  (w, contact) =>
    w.unit.global.set("stageboxQlcConnected", contact === "connected"),
  // application health is checked
  inspect,
  // controller health is <health>
  (w, h) => assert.equal(w.health.statusCode, h === "healthy" ? 200 : 503),
]);
scenario("operations_002", [
  // controller contact is healthy
  (w) => w.unit.global.set("stageboxQlcConnected", true),
  // its last application message was received a long time ago
  (w) => w.unit.global.set("stageboxQlcLastRx", Date.now() - 900000),
  // health is inspected
  inspect,
  // controller health remains healthy
  healthy,
  // the elapsed message age is reported
  (w) => assert.equal(w.health.payload.qlcLastRxAgeMs, 900000),
]);
scenario("operations_003", [
  // no controller application message has been received
  (w) => w.unit.global.set("stageboxQlcLastRx", null),
  // health is inspected
  inspect,
  // last-message age is reported as unknown
  (w) => assert.equal(w.health.payload.qlcLastRxAgeMs, null),
]);
scenario("operations_004", [
  // controller contact is healthy
  (w) => w.unit.global.set("stageboxQlcConnected", true),
  // lighting supplies are intentionally off
  (w) => w.setState({ desired: false, on: false }),
  // application health is checked
  inspect,
  // controller health remains healthy
  healthy,
]);
scenario("operations_005", [
  // named supplies have different desired, confirmed and availability states
  async (w) => {
    await supplies(w);
    w.setState(
      { desired: false, actual: true, reachable: false, pending: true },
      "hall",
    );
  },
  // application health is inspected
  inspect,
  // each supply's desired output, confirmed output, reachability, transition status and last-seen time are reported
  (w) => {
    for (const name of ["lighting", "hall"])
      for (const key of [
        "desired",
        "actual",
        "reachable",
        "pending",
        "lastSeen",
      ])
        assert.equal(w.health.payload.power[name][key], w.state(name)[key]);
  },
]);
scenario("operations_006", [
  // no supply is configured
  async (w) => {
    w.unit.global.get("stageboxSite").powerDevices = [];
    await w.ready();
  },
  // application health is inspected
  inspect,
  // no supply entries are reported
  (w) => assert.deepEqual(w.health.payload.power, {}),
]);
scenario("operations_007", [
  // no remote-monitoring destination is configured
  (w) => system(w, { stagebox_updown_ping_url: "" }),
  // monitoring configuration is applied
  (w) => {
    w.monitoring = w.system.configureMonitoring();
  },
  // no remote monitoring ping is scheduled
  (w) => {
    assert.equal(w.monitoring.scriptSkipped, true);
    assert.equal(w.monitoring.unitsSkipped, true);
    assert.deepEqual(w.monitoring.requests, [
      "stagebox-updown-watchdog.timer",
      "stagebox-updown-watchdog-change.timer",
      "stagebox-updown-watchdog.service",
      "stagebox-updown-watchdog-change.service",
    ].map((name) => ({
      boundary: "ansible.builtin.systemd",
      arguments: {
        name,
        enabled: false,
        state: "stopped",
      },
    })));
  },
]);
const monitor = (w) =>
  system(w, { stagebox_updown_ping_url: "https://example.invalid/ping" });
const pinged = (w) =>
  w.system
    .calls()
    .some((c) => c[0] === "curl" && c.includes("https://example.invalid/ping"));
const pingBodies = (w) => w.system.calls()
  .filter((c) => c[0] === "curl" && c.includes("https://example.invalid/ping"))
  .map((c) => {
    assert.ok(c.includes("Content-Type: text/plain"));
    assert.ok(c.includes("--data-raw"));
    return c[c.indexOf("--data-raw") + 1];
  });
scenario("operations_008", [
  // remote monitoring is enabled
  monitor,
  // panel and controller health both succeed
  (w) => {
    assert.equal(w.system.run("health", "show"), 0);
    w.system.clear();
  },
  // monitoring is due
  (w) => w.system.run("watchdog"),
  // the configured remote monitor receives an OK body on every scheduled run
  (w) => {
    assert.equal(w.system.code, 0);
    assert.deepEqual(pingBodies(w), ["OK"]);
    assert.equal(w.system.run("watchdog"), 0);
    assert.deepEqual(pingBodies(w), ["OK", "OK"]);
  },
]);
scenario("operations_009", [
  // remote monitoring is enabled
  monitor,
  // <failure>
  (w, f) => {
    w.system.update({
      browser: !f.includes("panel"),
      controller: !f.includes("controller"),
    });
    w.monitorFailures = [
      ...(f.includes("controller") ? ["QLC connection unavailable"] : []),
      ...(f.includes("panel") ? ["Kiosk unavailable"] : []),
    ].join("\n");
  },
  // monitoring is due
  (w) => w.system.run("watchdog"),
  // the configured remote monitor receives a newline-delimited list of failed checks
  (w) => {
    assert.equal(w.system.code, 0);
    assert.deepEqual(pingBodies(w), [w.monitorFailures]);
  },
]);
scenario("operations_010", [
  // dashboard mode is active and its kiosk and browser are healthy
  (w) => system(w),
  // controller contact is lost
  (w) => w.system.update({ controller: false }),
  // panel and show health are checked
  (w) => {
    w.panel = w.system.run("health", "panel");
    w.show = w.system.run("health", "show");
  },
  // panel health succeeds and show health fails
  (w) => {
    assert.equal(w.panel, 0);
    assert.equal(w.show, 1);
  },
]);
scenario("operations_011", [
  // dashboard mode is active
  (w) => system(w),
  // lighting mode changes to programming
  (w) => w.system.run("mode", "qlc", "program"),
  // the programming workspace replaces live lighting operation
  (w) => {
    assert.equal(w.system.code, 0);
    assert.equal(w.system.units["qlcplus5.service"], false);
    assert.equal(w.system.units["stagebox-vnc-virtual.service"], true);
  },
  // the dashboard service and kiosk remain running
  (w) => {
    assert.equal(w.system.units["stagebox-kiosk.service"], true);
    assert.ok(
      !w.system
        .calls()
        .some(
          (c) => c[0] === "systemctl" && c.some((a) => a.includes("stagebox.service")),
        ),
    );
  },
  // idle blanking remains enabled
  (w) => assert.equal(w.system.read("stagebox-blank/paused"), null),
]);
scenario("operations_012", [
  // lighting mode is programming and screen mode is desktop
  (w) => {
    system(w);
    w.system.run("screen", "desktop");
    w.system.units["stagebox-vnc-virtual.service"] = true;
    w.system.units["qlcplus5.service"] = false;
    w.system.save();
    w.system.clear();
  },
  // lighting mode changes to run
  (w) => w.system.run("mode", "qlc", "run"),
  // live lighting operation replaces the programming workspace
  (w) => {
    assert.equal(w.system.code, 0);
    assert.equal(w.system.units["stagebox-vnc-virtual.service"], false);
    assert.equal(w.system.units["qlcplus5.service"], true);
  },
  // screen mode stays desktop with blanking paused
  (w) => {
    assert.equal(w.system.mode(), "desktop");
    assert.ok(w.system.read("stagebox-blank/paused") !== null);
  },
]);
scenario("operations_013", [
  // lighting mode is programming
  (w) => {
    system(w);
    w.system.units["stagebox-vnc-virtual.service"] = true;
    w.system.save();
  },
  // screen mode changes between desktop and dashboard
  (w) => {
    w.system.run("screen", "desktop");
    w.system.run("screen", "dashboard");
  },
  // lighting remains in programming mode
  (w) => {
    assert.equal(w.system.units["stagebox-vnc-virtual.service"], true);
    assert.ok(
      !w.system
        .calls()
        .some((c) => c[0] === "systemctl" && c.includes("qlcplus5.service")),
    );
  },
]);
scenario("operations_014", [
  // a programming workspace is active
  (w) => {
    system(w);
    w.system.units["stagebox-vnc-virtual.service"] = true;
    w.system.save();
  },
  // lighting-service deployment configuration is updated
  (w) => w.system.run("deployment"),
  // live lighting operation is not automatically restarted
  (w) => {
    assert.equal(w.system.code, 0);
    assert.ok(!w.system.calls().some((c) => c.includes("restart")));
  },
]);
scenario("operations_015", [
  // the mode command is invoked without arguments
  (w) => {
    system(w);
    w.system.run("mode");
  },
  // usage explains independent lighting run or program and screen dashboard or desktop choices
  (w) => {
    assert.equal(w.system.code, 2);
    assert.match(w.system.output, /qlc program\|run/);
    assert.match(w.system.output, /screen dashboard\|desktop/);
  },
]);
scenario("operations_016", [
  // remote monitoring has reported a healthy show
  (w) => {
    monitor(w);
    assert.equal(w.system.run("watchdog"), 0);
    w.system.clear();
  },
  // controller contact is lost and then restored between scheduled heartbeats
  (w) => {
    assert.equal(w.system.run("watchdog", "--on-change"), 0);
    assert.equal(pinged(w), false);
    w.system.update({ controller: false });
    assert.equal(w.system.run("watchdog", "--on-change"), 0);
    assert.equal(w.system.run("watchdog", "--on-change"), 0);
    w.system.update({ controller: true });
    assert.equal(w.system.run("watchdog", "--on-change"), 0);
    assert.equal(w.system.run("watchdog", "--on-change"), 0);
  },
  // monitoring sends the failure list and OK once each without repeating unchanged health
  (w) => assert.deepEqual(pingBodies(w), ["QLC connection unavailable", "OK"]),
]);
scenario("operations_017", [
  // remote monitoring has no delivered state and its destination is unavailable
  (w) => {
    monitor(w);
    w.system.update({ pingFails: true });
  },
  // a health-change report fails and the destination becomes available again
  (w) => {
    assert.equal(w.system.run("watchdog", "--on-change"), 1);
    w.system.update({ pingFails: false });
  },
  // the next health check retries the current state and then suppresses duplicates
  (w) => {
    assert.equal(w.system.run("watchdog", "--on-change"), 0);
    assert.equal(w.system.run("watchdog", "--on-change"), 0);
    assert.deepEqual(pingBodies(w), ["OK", "OK"]);
  },
]);
