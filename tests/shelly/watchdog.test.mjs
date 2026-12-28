// Protocol and endurance checks; fail-safe behaviours run from heartbeat.feature.
import assert from "node:assert/strict";
import { test } from "node:test";
import { shelly } from "../acceptance/fixtures/shelly.mjs";

test("heartbeats and discovery echo request IDs but spontaneous reports do not", () => {
  const device = shelly();
  device.command(false, device.session(), "beat-1");
  assert.equal(device.reports.at(-1).request, "beat-1");
  device.query(JSON.stringify({ request: "probe-2" }));
  assert.equal(device.reports.at(-1).request, "probe-2");
  device.outsideSwitch(true);
  assert.equal(device.reports.at(-1).request, undefined);
  device.connect(false, false);
  device.connect(true, false);
  assert.equal(device.reports.at(-1).request, undefined);
});

test("a slow relay still acknowledges receipt immediately with confirmed current output", () => {
  const device = shelly();
  device.switchHold();
  device.command(true, device.session(), "slow");
  assert.equal(device.reports.at(-1).request, "slow");
  assert.equal(device.reports.at(-1).actual, false);
  device.switchFlush();
  assert.equal(device.reports.at(-1).actual, true);
  assert.equal(device.reports.at(-1).request, undefined);
});

test("idle plugs have no periodic reports or relay calls", () => {
  const device = shelly();
  const initial = device.reports.length;
  device.advance(600);
  assert.equal(device.reports.length, initial);
  assert.deepEqual(device.calls, []);
});

test("30-second controller heartbeats receive state replies without redundant relay calls", () => {
  const device = shelly(0, "PLUGUK_UI", 30000);
  device.command(true);
  for (let i = 0; i < 20; i++) {
    const count = device.reports.length;
    device.advance(30);
    assert.equal(device.reports.length, count);
    device.command(true);
    assert.equal(device.reports.length, count + 1);
    assert.equal(device.reports.at(-1).actual, true);
  }
  assert.deepEqual(device.calls, [true]);
  device.advance(149);
  assert.equal(device.actual(), true);
  device.advance(1);
  assert.equal(device.actual(), false);
});

test("measurement telemetry does not flood state reports but relay changes report immediately", () => {
  const device = shelly();
  const count = device.reports.length;
  for (let i = 0; i < 10000; i++) device.telemetry();
  assert.equal(device.reports.length, count);
  device.outsideSwitch(true);
  assert.equal(device.reports.length, count + 1);
  assert.equal(device.reports.at(-1).actual, true);
});

test("state discovery returns actual without switching or extending the watchdog", () => {
  const device = shelly();
  device.command(true);
  device.advance(290);
  const count = device.reports.length;
  device.query();
  assert.equal(device.reports.length, count + 1);
  assert.equal(device.reports.at(-1).actual, true);
  device.query("bad JSON");
  assert.equal(device.reports.length, count + 1);
  assert.deepEqual(device.calls, [true]);
  device.advance(10);
  assert.equal(device.actual(), false);
});

test("slow relay calls stay bounded and reconcile newer intent", () => {
  const device = shelly();
  device.switchHold();
  device.command(true);
  for (let i = 0; i < 10; i++) device.command(false);
  assert.deepEqual(device.calls, [true]);
  device.switchHold(false);
  device.switchFlush();
  assert.deepEqual(device.calls, [true, false]);
  assert.equal(device.reports.at(-1).actual, false);
});

test("slow fail-safe relay calls cannot accumulate on watchdog ticks", () => {
  const device = shelly();
  device.command(true);
  device.switchHold();
  const count = device.reports.length;
  device.advance(600);
  assert.deepEqual(device.calls, [true, false]);
  assert.equal(device.reports.length, count);
  device.switchFlush();
  assert.equal(device.actual(), false);
});

test("periodic desired assertions renew the local fail-safe", () => {
  const device = shelly();
  for (let i = 0; i < 10; i++) {
    device.advance(60);
    device.command(true);
  }
  assert.equal(device.actual(), true);
  device.advance(300);
  assert.equal(device.actual(), false);
});

test("a reconnect between timer ticks rotates session without renewing the watchdog", () => {
  const device = shelly();
  const oldSession = device.session();
  device.connect(false, false);
  device.connect(true, false);
  assert.notEqual(device.session(), oldSession);
  assert.equal(device.reports.at(-1).sequence, 1);
  device.command(true, oldSession);
  assert.equal(device.actual(), false);
  device.command(true);
  device.advance(290);
  const previousSession = device.session();
  device.connect(false, false);
  device.connect(true, false);
  device.command(true, previousSession);
  device.advance(10);
  assert.equal(device.actual(), false);
});

test("reports contain confirmed actual, including failed switching and external changes", () => {
  const device = shelly();
  device.fail();
  device.command(true);
  assert.equal(device.reports.at(-1).actual, false);
  device.outsideSwitch(true);
  assert.equal(device.reports.at(-1).actual, true);
  assert.ok(device.reports.every((r) => r.qos === 0 && r.retain === false));
  assert.ok(
    device.reports.every(
      (r, i, list) => i === 0 || r.sequence > list[i - 1].sequence,
    ),
  );
});
