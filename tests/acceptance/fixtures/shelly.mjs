import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

// Execute the actual provisioned script with simulated Shelly MQTT, switch and monotonic timers.
const source = readFileSync(
  new URL(
    "../../../roles/shelly/templates/stagebox-heartbeat.js.j2",
    import.meta.url,
  ),
  "utf8",
)
  .replace("{{ stagebox_shelly_switch_id | int }}", "0")
  .replace("{{ stagebox_shelly_led_brightness | int }}", "10")
  .replace("{{ stagebox_shelly_heartbeat_miss_limit | int }}", "5")
  .replace(
    "{{ ('stagebox/power/' ~ inventory_hostname) | to_json }}",
    '"stagebox/power/test"',
  );
export function shelly(graceMs = 0, ui = "PLUGUK_UI", heartbeatMs = 60000) {
  let seconds = 0,
    actual = false,
    online = true,
    status,
    onConnect,
    onDisconnect;
  let failSwitch = false, failLED = false, holdLED = false, holdSwitch = false;
  const pendingLED = [], ledCalls = [], pendingSwitch = [];
  const subscriptions = new Map();
  const receive = (topic, payload) => subscriptions.get(topic)(topic, payload);
  let led = null;
  const reports = [],
    timers = [],
    calls = [];
  const context = vm.createContext({
    Date,
    MQTT: {
      isConnected: () => online,
      setConnectHandler: (handler) => {
        onConnect = handler;
      },
      setDisconnectHandler: (handler) => {
        onDisconnect = handler;
      },
      // On-device contract: https://shelly-api-docs.shelly.cloud/gen2/Scripts/APIs/MQTT/#mqttsubscribe
      subscribe: (topic, handler) => {
        assert.equal(typeof topic, "string");
        assert.equal(
          typeof handler,
          "function",
          "MQTT.subscribe takes the callback as its second argument",
        );
        subscriptions.set(topic, handler);
      },
      publish: (topic, payload, qos, retain) =>
        reports.push({ topic, ...JSON.parse(payload), qos, retain }),
    },
    Shelly: {
      getComponentStatus: (component) =>
        component === "sys" ? { uptime: seconds } : { output: actual },
      addStatusHandler: (handler) => {
        status = handler;
      },
      call: (method, params, callback) => {
        if (method === "Shelly.ListMethods") {
          callback({methods: ["Switch.Set", ui + ".SetConfig"]}, 0);
          return;
        }
        if (method === ui + ".SetConfig") {
          const config = JSON.parse(JSON.stringify(params.config));
          assert.deepEqual(Object.keys(config), ["leds"]);
          assert.equal(config.leds.mode, "switch");
          assert.equal(config.leds.night_mode.enable, false);
          assert.deepEqual(config.leds.colors["switch:0"].on, config.leds.colors["switch:0"].off);
          ledCalls.push(config.leds);
          const finish = () => {
            if (!failLED) led = config.leds.colors["switch:0"].off;
            callback({}, failLED ? 1 : 0);
          };
          if (holdLED) pendingLED.push(finish);
          else finish();
          return;
        }
        assert.equal(method, "Switch.Set");
        calls.push(params.on);
        const finish = () => {
          if (!failSwitch) actual = params.on;
          callback({}, failSwitch ? 1 : 0);
        };
        if (holdSwitch) pendingSwitch.push(finish);
        else finish();
      },
    },
    Timer: {
      set: (ms, repeat, handler) => timers.push({ period: ms / 1000, handler }),
    },
  });
  vm.runInContext(source
    .replace("{{ stagebox_shelly_heartbeat_expect_ms | int }}", String(heartbeatMs))
    .replace("{{ shelly_watchdog_grace_ms | int }}", String(graceMs)), context);
  const advance = (count) => {
    for (let i = 0; i < count; i++) {
      seconds++;
      for (const timer of timers)
        if (seconds % timer.period === 0) timer.handler();
    }
  };
  advance(1);
  return {
    advance,
    led: () => led,
    ledCalls,
    ledFail: (value = true) => { failLED = value; },
    ledHold: (value = true) => { holdLED = value; },
    ledFlush: () => { const next = pendingLED.shift(); assert.ok(next); next(); },
    pendingLED: () => pendingLED.length,
    reports,
    calls,
    switchHold: (value = true) => { holdSwitch = value; },
    switchFlush: () => { const next = pendingSwitch.shift(); assert.ok(next); next(); },
    query: (payload = "{}") => receive("stagebox/power/test/get", payload),
    telemetry: () => status({ component: "switch:0" }),
    actual: () => actual,
    session: () => reports.at(-1).session,
    raw: (payload) => receive("stagebox/power/test/set", payload),
    command: (on, session = reports.at(-1).session, request) =>
      receive("stagebox/power/test/set", JSON.stringify({ on, session, request })),
    connect: (value, tick = true) => {
      online = value;
      if (value) onConnect();
      else onDisconnect();
      if (tick) advance(1);
    },
    outsideSwitch: (on) => {
      actual = on;
      status({ component: "switch:0" });
    },
    fail: (value = true) => {
      failSwitch = value;
    },
  };
}
