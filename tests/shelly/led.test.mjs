import assert from "node:assert/strict";
import { test } from "node:test";
import { shelly } from "../acceptance/fixtures/shelly.mjs";

const red = { rgb: [100, 0, 0], brightness: 10 };
const green = { rgb: [0, 100, 0], brightness: 10 };
const purple = { rgb: [100, 0, 100], brightness: 100 };
const dark = { rgb: [100, 0, 100], brightness: 0 };

test("solid colors follow heartbeat intent, replacing consumption and night mode", () => {
  const d = shelly();
  assert.deepEqual(d.led(), red);
  d.command(true);
  assert.deepEqual(d.led(), green);
  const n = d.ledCalls.length;
  d.advance(299);
  d.command(true);
  assert.equal(d.ledCalls.length, n);
  d.outsideSwitch(false);
  assert.deepEqual(d.led(), green);
  d.command(false);
  assert.deepEqual(d.led(), red);
  d.advance(600);
  assert.deepEqual(d.led(), red); // Already off at expiry, no watchdog shutdown.
});

test("lost heartbeat flashes purple after confirmed off, including while disconnected", () => {
  const d = shelly();
  d.command(true);
  d.connect(false, false);
  d.advance(299);
  assert.deepEqual(d.led(), green);
  d.advance(1);
  assert.equal(d.actual(), false);
  assert.deepEqual(d.led(), purple);
  const n = d.calls.length;
  for (let i = 0; i < 20; i++) {
    d.advance(1);
    assert.deepEqual(d.led(), i % 2 ? purple : dark);
  }
  assert.equal(d.calls.length, n);
});

test("normal on/off indication is dim while watchdog purple remains full brightness", () => {
  const d = shelly();
  assert.equal(d.led().brightness, 10);
  d.command(true);
  assert.equal(d.led().brightness, 10);
  d.connect(false, false);
  d.advance(300);
  assert.equal(d.led().brightness, 100);
  d.advance(1);
  assert.equal(d.led().brightness, 0);
});

for (const on of [true, false]) {
  test(`a valid ${on ? "on" : "off"} heartbeat clears flashing immediately`, () => {
    const d = shelly();
    d.command(true);
    const old = d.session();
    d.advance(300);
    d.connect(false, false);
    d.connect(true, false);
    const n = d.ledCalls.length;
    for (const raw of ["null", "garbage", "{}", '{"on":"true"}']) d.raw(raw);
    d.command(false, old);
    assert.equal(d.ledCalls.length, n);
    d.command(on);
    assert.deepEqual(d.led(), on ? green : red);
    d.advance(299);
    assert.deepEqual(d.led(), on ? green : red);
  });
}

test("a failed relay shutdown does not claim watchdog off", () => {
  const d = shelly();
  d.command(true);
  d.fail();
  d.advance(303);
  assert.equal(d.actual(), true);
  assert.deepEqual(d.led(), green);
  d.fail(false);
  d.advance(1);
  assert.equal(d.actual(), false);
  assert.deepEqual(d.led(), purple);
});

test("watchdog grace delays both shutdown and flashing", () => {
  const d = shelly(2000);
  d.command(true);
  d.advance(301);
  assert.equal(d.actual(), true);
  assert.deepEqual(d.led(), green);
  d.advance(1);
  assert.equal(d.actual(), false);
  assert.deepEqual(d.led(), purple);
});

test("LED RPC errors are retried without blocking relay fail-safe or MQTT", () => {
  const d = shelly();
  d.ledFail();
  d.command(true);
  assert.equal(d.actual(), true);
  d.advance(300);
  assert.equal(d.actual(), false);
  assert.equal(d.reports.at(-1).actual, false);
  d.ledFail(false);
  d.advance(2);
  assert.deepEqual(d.led(), purple);
});

test("a pending flash cannot overwrite a newly received heartbeat", () => {
  const d = shelly();
  d.command(true);
  d.advance(300);
  d.ledHold();
  d.advance(1);
  assert.equal(d.pendingLED(), 1);
  d.advance(10);
  assert.equal(d.pendingLED(), 1); // No unbounded RPC queue.
  d.command(false);
  d.ledHold(false);
  d.ledFlush();
  assert.deepEqual(d.led(), red);
});

test("a failed ON heartbeat still shows green intent and reports actual OFF", () => {
  const d = shelly();
  d.fail();
  d.command(true);
  assert.deepEqual(d.led(), green);
  assert.equal(d.reports.at(-1).actual, false);
});

test("expired external ON is corrected without losing the purple latch", () => {
  const d = shelly();
  d.command(true);
  d.advance(300);
  d.advance(1);
  d.outsideSwitch(true);
  d.advance(1);
  assert.equal(d.actual(), false);
  assert.deepEqual(d.led(), purple);
  d.advance(1);
  assert.deepEqual(d.led(), dark);
});

test("other plug UI namespaces are discovered", () => {
  const d = shelly(0, "PLUGS_UI");
  d.command(true);
  assert.deepEqual(d.led(), green);
  d.advance(300);
  assert.deepEqual(d.led(), purple);
});
