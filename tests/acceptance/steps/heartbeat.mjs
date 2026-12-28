import { scenario, assert } from "../support.mjs";
import { shelly } from "../fixtures/shelly.mjs";
import { independent, report, due, poll } from "../fixtures/power.mjs";
const local = (w) => {
  w.device = shelly();
};
const localOn = (w) => {
  local(w);
  w.device.command(true);
};
const near = (w) => {
  localOn(w);
  w.device.advance(290);
};
const expires = (w) => {
  w.device.advance(10);
  assert.equal(w.device.actual(), false);
  assert.equal(w.device.calls.at(-1), false);
};
const localOff = (w) => {
  localOn(w);
  w.device.advance(300);
  assert.equal(w.device.actual(), false);
};
scenario("heartbeat_001", [
  // a reachable independent supply has desired <desired> and confirmed <confirmed>
  async (w, desired, confirmed) => {
    await independent(w);
    w.setState({ desired: desired === "on", actual: confirmed === "on" });
    w.before = w.state().actual;
  },
  // its assertion interval expires
  due,
  // it is requested to be <desired>
  (w, desired) => assert.equal(w.powerRequests().at(-1).on, desired === "on"),
  // its confirmed output is not changed merely by that request
  (w) => assert.equal(w.state().actual, w.before),
]);
scenario("heartbeat_002", [
  // a reachable supply is Powering on
  (w) => w.setState({ desired: true, actual: false, pending: true }),
  // its next assertion interval expires without matching confirmation
  due,
  // its desired on state is reasserted
  (w) => assert.equal(w.powerRequests().at(-1).on, true),
]);
scenario("heartbeat_003", [
  // a lighting supply is desired off and confirmed on
  (w) => w.setState({ desired: false, actual: true }),
  // its lighting stop requests have not all been sent
  async (w) => {
    w.unit.pauseQlc();
    await due(w);
    assert.ok(w.unit.queuedQlc() > 0);
  },
  // an assertion is due
  due,
  // an on assertion may maintain the supply
  (w) => assert.ok(w.powerRequests().some((r) => r.on)),
  // no off assertion bypasses lighting shutdown
  (w) => assert.ok(w.powerRequests().every((r) => r.on)),
]);
scenario("heartbeat_004", [
  // a supply is unavailable with desired on
  (w) => w.setState({ desired: true, reachable: false }),
  // its assertion interval expires
  due,
  // no power action is sent to it
  (w) => w.noActions(),
  // its desired output remains on
  (w) => assert.equal(w.state().desired, true),
]);
scenario("heartbeat_005", [
  // a supply became unavailable before an assertion was due
  (w) => w.setState({ reachable: false, lastSent: 0 }),
  // contact recovers with fresh output evidence
  async (w) => {
    await report(w, { actual: true });
    await poll(w);
  },
  // its due assertion uses its current desired state
  (w) => assert.equal(w.powerRequests().at(-1).on, true),
  // later assertions follow its configured interval
  async (w) => {
    await poll(w);
    assert.deepEqual(w.powerRequests(), []);
    w.clock.tick(60000);
    await poll(w);
    assert.equal(w.powerRequests().length, 1);
  },
]);
scenario("heartbeat_006", [
  // a configured supply and a newly started application
  (w) => w.unit.global.set("stageboxPower", {}),
  // fresh output evidence makes the supply available
  (w) => report(w, { actual: true }),
  // the application reconciles that supply towards off
  async (w) => {
    assert.equal(w.state().desired, false);
    await due(w);
    assert.equal(w.powerRequests().at(-1).on, false);
  },
]);
for (const [id, on] of [
  ["007", true],
  ["008", false],
])
  scenario(`heartbeat_${id}`, [
    near,
    (w) => {
      w.device.command(on);
      w.renewed = w.device.calls.length;
    },
    (w) => assert.equal(w.device.calls.at(-1), on),
    (w) => {
      if (on) {
        w.device.advance(299);
        assert.equal(w.device.calls.length, w.renewed);
        w.device.advance(1);
        assert.equal(w.device.actual(), false);
      } else {
        // Make renewal observable: an external ON past the old deadline must survive until the new one.
        w.device.advance(20);
        w.device.outsideSwitch(true);
        w.device.advance(1);
        assert.equal(w.device.actual(), true);
        assert.equal(w.device.calls.length, w.renewed);
        w.device.advance(278);
        assert.equal(w.device.actual(), true);
        w.device.advance(1);
        assert.equal(w.device.actual(), false);
      }
    },
  ]);
scenario("heartbeat_009", [
  // a supply is on with a 60-second expected interval and a five-interval expiry
  localOn,
  // 300 seconds pass without a valid assertion
  (w) => w.device.advance(300),
  // the supply's local fail-safe requests off on its next check
  (w) => {
    assert.equal(w.device.actual(), false);
    assert.equal(w.device.calls.at(-1), false);
  },
]);
scenario("heartbeat_010", [
  // a supply is on and received a valid assertion less than the expiry period ago
  localOn,
  // the fail-safe checks the deadline
  (w) => w.device.advance(299),
  // it does not request off for missed assertions
  (w) => {
    assert.equal(w.device.actual(), true);
    assert.deepEqual(w.device.calls, [true]);
  },
]);
scenario("heartbeat_011", [
  // a supply is on and its independent fail-safe is active
  localOn,
  // the application stops and no valid assertions arrive
  (w) => w.device.advance(300),
  // the supply is requested off at or after its configured expiry
  (w) => assert.equal(w.device.actual(), false),
]);
scenario("heartbeat_012", [
  // a supply is on and its independent fail-safe is active
  localOn,
  // communication is lost and no valid assertions arrive
  (w) => {
    w.device.connect(false, false);
    w.device.advance(300);
  },
  // the supply is requested off at or after its configured expiry
  (w) => assert.equal(w.device.actual(), false),
]);
scenario("heartbeat_013", [
  // a supply is on and close to fail-safe expiry
  near,
  // a malformed assertion arrives
  (w) => {
    w.before = w.device.calls.length;
    for (const raw of ["null", "bad JSON", "{}", '{"on":"true"}'])
      w.device.raw(raw);
  },
  // it does not change output or renew the deadline
  (w) => {
    assert.equal(w.device.calls.length, w.before);
    assert.equal(w.device.actual(), true);
  },
  // the supply still expires on time
  expires,
]);
scenario("heartbeat_014", [
  // a supply has re-established communication and is close to fail-safe expiry
  (w) => {
    localOn(w);
    w.oldSession = w.device.session();
    w.device.connect(false, false);
    w.device.connect(true, false);
    w.device.advance(290);
  },
  // an assertion from its earlier communication period arrives
  (w) => {
    w.before = w.device.calls.length;
    w.device.command(false, w.oldSession);
  },
  // it does not change output or renew the deadline
  (w) => {
    assert.equal(w.device.calls.length, w.before);
    assert.equal(w.device.actual(), true);
  },
  // the supply still expires on time
  expires,
]);
scenario("heartbeat_015", [
  // a supply is close to fail-safe expiry
  near,
  // communication reconnects without a valid current assertion
  (w) => {
    w.device.connect(false, false);
    w.device.connect(true, false);
  },
  // it still expires at the original deadline
  expires,
]);
scenario("heartbeat_016", [
  // a supply is confirmed off
  local,
  // an on request fails to change the physical output
  (w) => {
    w.device.fail();
    w.device.command(true);
  },
  // the supply still reports off
  (w) => assert.equal(w.device.reports.at(-1).actual, false),
  // it is not treated as confirmed on
  (w) => assert.equal(w.device.actual(), false),
]);
scenario("heartbeat_017", [
  // a supply is confirmed off
  local,
  // its physical output is changed externally to on
  (w) => w.device.outsideSwitch(true),
  // fresh evidence reports on rather than its earlier off state
  (w) => {
    assert.equal(w.device.reports.at(-1).actual, true);
    assert.ok(w.device.reports.at(-1).sequence > w.device.reports[0].sequence);
  },
]);
scenario("heartbeat_018", [
  // the fail-safe deadline has expired with output on
  (w) => {
    localOn(w);
    w.device.fail();
    w.device.advance(299);
  },
  // an off attempt fails
  (w) => w.device.advance(1),
  // the independent fail-safe retries while output remains on
  (w) => {
    assert.equal(w.device.actual(), true);
    const n = w.device.calls.length;
    w.device.advance(2);
    assert.equal(w.device.calls.length, n + 2);
    w.device.fail(false);
    w.device.advance(1);
    assert.equal(w.device.actual(), false);
  },
]);
scenario("heartbeat_019", [
  // the fail-safe has expired and output is confirmed off
  localOff,
  // an external action turns output on without a valid assertion
  (w) => w.device.outsideSwitch(true),
  // the local fail-safe requests off again
  (w) => {
    w.device.advance(1);
    assert.equal(w.device.actual(), false);
  },
]);
scenario("heartbeat_020", [
  // the fail-safe has expired and output is confirmed off
  localOff,
  // subsequent fail-safe checks run
  (w) => {
    w.before = w.device.calls.length;
    w.device.advance(600);
  },
  // no repeated switch action is requested
  (w) => assert.equal(w.device.calls.length, w.before),
]);
scenario("heartbeat_021", [
  // a supply is on with its independent fail-safe active
  localOn,
  // wall-clock time changes without a new valid assertion
  (w) => {
    w.clock.setSystemTime(100000);
    w.device.advance(299);
  },
  // expiry still follows elapsed time since the last valid assertion
  (w) => {
    assert.equal(w.device.actual(), true);
    w.device.advance(1);
    assert.equal(w.device.actual(), false);
  },
]);

const awaiting = async (w) => {
  w.unit.global.get("stageboxSite").powerDevices[0].heartbeatMs = 30000;
  await independent(w);
  w.setState({ actual: true, desired: true });
  await poll(w);
  w.firstRequest = w.state().reply?.id;
  assert.ok(w.firstRequest);
};
const freshReply = (w, request = w.state().reply?.id) => report(w, {
  actual: true, sequence: w.state().sequence + 1, request,
});
const restored = async (w) => {
  assert.equal(w.state().preFail, false);
  assert.equal(w.state().reachable, true);
  assert.equal(w.state().actual, true);
  assert.equal(w.state().desired, true);
  const button = (await w.buttons())["Turn power off"];
  assert.ok(button?.enabled);
};
scenario("heartbeat_022", [
  awaiting,
  async (w) => {
    w.clock.tick(4999);
    await poll(w);
    assert.equal(w.state().preFail, false);
    w.noActions();
    w.clock.tick(1);
    await poll(w);
  },
  async (w) => {
    assert.equal(w.state().preFail, true);
    assert.equal(w.state().reachable, true);
    assert.equal(w.state().actual, true);
    assert.equal(w.state().desired, true);
    const buttons = await w.buttons();
    assert.ok(buttons.Retrying);
    assert.equal(buttons.Retrying.enabled, false);
  },
  async (w) => {
    assert.notEqual(w.state().reply?.id, w.firstRequest);
    // buttons() clears captured transport output, so check the next interval explicitly.
    for (let i = 0; i < 4; i++) {
      w.clock.tick(1000);
      await poll(w);
      w.noActions();
    }
    w.clock.tick(1000);
    await poll(w);
    assert.equal(w.powerRequests().length, 1);
    assert.equal(w.powerRequests()[0].on, true);
  },
  (w) => freshReply(w),
  restored,
]);
scenario("heartbeat_023", [
  awaiting,
  async (w) => {
    for (let i = 0; i < 12; i++) {
      w.clock.tick(5000);
      await poll(w);
      assert.equal(w.powerRequests().length, 1);
      await freshReply(w, null);
      assert.equal(w.state().preFail, true);
    }
    w.clock.tick(1);
    await poll(w);
  },
  async (w) => {
    assert.equal(w.state().reachable, false);
    assert.equal(w.state().actual, true);
    assert.equal(w.state().desired, true);
    assert.ok((await w.buttons()).Unreachable);
    w.noActions();
  },
  async (w) => {
    await freshReply(w, w.firstRequest);
    assert.equal(w.state().reachable, false);
  },
  (w) => freshReply(w),
  restored,
]);
