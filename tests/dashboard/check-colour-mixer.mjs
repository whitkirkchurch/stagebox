#!/usr/bin/env node
// Inspect a separate dashboard session without issuing any hardware actions.
import assert from "node:assert/strict";

const [base] = process.argv.slice(2);
assert.ok(base, "dashboard URL is required");
let cookie = "";
const get = async path => {
  const response = await fetch(new URL(path, base), {
    headers: cookie ? { Cookie: cookie } : {},
    signal: AbortSignal.timeout(5000),
  });
  assert.ok(response.ok, `${path}: HTTP ${response.status}`);
  const session = response.headers.get("set-cookie");
  if (session) cookie = session.split(";")[0];
  return response;
};
const initial = await (await get("/api/state")).json();
const controls = initial.lightingSections.flatMap(s => s.buttons);
if (!controls.some(b => b.intent.action === "openMixer")) {
  console.log("No colour mixer configured; static scene controls retained.");
} else {
  await get("/dashboard/mixer");
  const state = await (await get("/api/state")).json();
  assert.equal(state.page, "Colour mixer");
  assert.equal(state.mixerSections.length, 5);
  for (const [i, field] of ["palette", "order", "layout", "transition", "speed"].entries()) {
    const row = state.mixerSections[i];
    assert.equal(row.id, `mixer-${field}`);
    assert.ok(row.buttons.length > 0, `No options for ${field}`);
    assert.equal(new Set(row.buttons.map(b => b.label.toLowerCase())).size, row.buttons.length);
    assert.equal(new Set(row.buttons.map(b => b.intent.value)).size, row.buttons.length);
    assert.equal(row.buttons.filter(b => b.active).length, 1);
    for (const button of row.buttons) {
      assert.equal(button.intent.action, "setMixerOption");
      assert.equal(button.intent.field, field);
      assert.equal(typeof button.enabled, "boolean");
      if (field === "palette") {
        assert.ok(Array.isArray(button.swatches) && button.swatches.length > 0);
        for (const swatch of button.swatches) assert.match(swatch, /^#[0-9a-f]{6}$/i);
      }
      if (!button.enabled) assert.ok(button.disabledReason);
    }
  }
  console.log("Colour mixer exposes five option rows with one selected choice each.");
}
