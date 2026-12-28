#!/usr/bin/env node
// Read-only group health validation, or an explicitly disruptive real-button sequence exercise.
import assert from 'node:assert/strict';
import { performance } from 'node:perf_hooks';
const [base, json, mode, deviceJson] = process.argv.slice(2);
assert.ok(base && json && ['--read-only', '--exercise'].includes(mode));
const groups = JSON.parse(json);
const health = async () => {
  const response = await fetch(`${base}/stagebox/health`, { signal: AbortSignal.timeout(5000) });
  assert.ok([200, 503].includes(response.status));
  return response.json();
};
const initialHealth = await health();
for (const group of groups) {
  const state = initialHealth.powerGroups?.[group.name];
  assert.ok(state, `missing group ${group.name}`);
  for (const name of group.members) { assert.ok(initialHealth.power[name], `missing member ${name}`); }
  assert.equal(state.reachable, group.members.every((name) => initialHealth.power[name].reachable));
}
if (mode === '--read-only') {
  const devices = JSON.parse(deviceJson || '{}');
  for (const g of groups) {
    for (const [i, name] of g.members.entries()) {
      const device = devices[name];
      assert.ok(device, `missing diagnostic address for ${name}`);
      const rpc = async (method, params = {}) => {
        const response = await fetch(`http://${device.address}/rpc`, { method: 'POST',
          body: JSON.stringify({ id: 1, method, params }), signal: AbortSignal.timeout(5000) });
        assert.ok(response.ok);
        const reply = await response.json();
        assert.ok(!reply.error, `${name}: ${method} failed`);
        return reply.result;
      };
      const script = (await rpc('Script.List')).scripts.find((s) => s.name === device.script);
      assert.ok(script?.running, `${name}: watchdog is not running`);
      let code = '';
      for (;;) {
        const chunk = await rpc('Script.GetCode', { id: script.id, offset: code.length });
        assert.ok(chunk.data || !chunk.left, 'empty script chunk');
        code += chunk.data;
        if (!chunk.left) { break; }
      }
      const grace = (g.members.length - 1 - i) * g.delay_ms;
      assert.ok(code.includes(`let GRACE_MS = ${grace};`), `${name}: wrong watchdog grace`);
    }
  }
  process.exit(0);
}
assert.equal(groups.length, 1, 'exercise one group at a time');
const group = groups[0];
assert.ok(initialHealth.powerGroups[group.name].reachable && !initialHealth.powerGroups[group.name].pending,
  'wait for fresh reports and completed recovery before exercising audio');
const initial = initialHealth.powerGroups[group.name].actual;
assert.equal(typeof initial, 'boolean');
const { chromium } = await import('playwright-core');
const browser = await chromium.launch({ headless: true,
  ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : { channel: 'chrome' }) });
const page = await browser.newPage({ viewport: { width: 720, height: 1280 } });
const caption = (on) => `Turn power ${on ? 'off' : 'on'}`;
const button = (text) => page.getByRole('button', { name: `${group.label}: ${text}`.replace(/\s+/g, ' ').trim(), exact: true })
  .or(page.getByRole('button', { name: text, exact: true }));
const waitSettled = async (on) => {
  const deadline = performance.now() + 90000;
  while (performance.now() < deadline) {
    const h = await health();
    if (!h.powerGroups[group.name].pending && h.powerGroups[group.name].actual === on) { return; }
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw Error('audio failed to settle');
};
const change = async (on, verify = true) => {
  const before = await health();
  if (before.powerGroups[group.name].actual === on && !before.powerGroups[group.name].pending) { return; }
  await button(caption(!on)).click({ timeout: 20000 });
  const order = on ? group.members : [...group.members].reverse();
  const observed = new Map();
  const deadline = performance.now() + 90000;
  while (performance.now() < deadline) {
    const h = await health();
    for (const name of order) {
      if (h.power[name].actual === on && !observed.has(name)) { observed.set(name, performance.now()); }
    }
    if (!h.powerGroups[group.name].pending && h.powerGroups[group.name].actual === on) {
      if (verify) {
        for (let i = 1; i < order.length; i++) {
          assert.ok(observed.get(order[i]) - observed.get(order[i - 1]) >= group.delay_ms - 100,
            'observed output separation was too short (100ms sampling tolerance)');
        }
      }
      return;
    }
    assert.ok(h.powerGroups[group.name].reachable, 'audio became unreachable during exercise');
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  throw Error('audio transition timed out');
};
try {
  await page.goto(`${base}/dashboard/sound`, { waitUntil: 'domcontentloaded' });
  await change(false);
  await change(true);
  await change(false);
  console.log('Audio ON and OFF ordering and delay passed (100ms observation tolerance).');
} finally {
  try { await waitSettled((await health()).powerGroups[group.name].desired); await change(initial, false); }
  finally { await browser.close(); }
}
