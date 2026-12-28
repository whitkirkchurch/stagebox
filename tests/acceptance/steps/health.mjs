import { scenario, assert } from "../support.mjs";
import { api, open, click } from "../fixtures/browser.mjs";

scenario("health_001", [
  (w) => open(w, "Home"),
  async (w) => {
    await api({ health: { internet: false }, globals: { stageboxMqttConnected: false } });
    await w.page.waitForFunction(() => document.querySelector(".stagebox-status-bar").textContent.includes("Internet"));
  },
  async (w) => {
    const report = await w.page.evaluate(async () => (await (await fetch("/api/state")).json()).health);
    assert.equal(await w.page.locator("#connection-status").textContent(), report.failures.join(", "));
    assert.deepEqual(report.failures, ["MQTT connection unavailable", "Lighting status unavailable", "Internet connection unavailable"]);
    assert.ok(await w.page.locator(".stagebox-status-bar").evaluate(el => el.classList.contains("disconnected")));
    assert.equal(await w.page.evaluate(async () => (await fetch("/stagebox/health")).status), 503);
  },
  async (w) => {
    await api({ globals: { stageboxMqttConnected: true }, health: { internet: true } });
    await w.page.waitForFunction(() => document.querySelector("#connection-status").textContent === "OK");
  },
  async (w) => {
    assert.equal(await w.page.locator("#connection-status").textContent(), "OK");
    assert.ok(await w.page.locator(".stagebox-status-bar").evaluate(el => el.classList.contains("connected")));
    assert.equal(await w.page.evaluate(async () => (await fetch("/stagebox/health")).status), 200);
    // Exercise a real gain-restoration failure with a valid output graph, then
    // the runtime's automatic retry. All health consumers must agree.
    await api({ bluetooth: { setup: true, on: true } });
    await api({ bluetooth: { failGain: true } });
    await w.page.waitForFunction(() => document.querySelector("#connection-status").textContent === "Audio output unavailable");
    assert.ok(await w.page.locator(".stagebox-status-bar").evaluate(el => el.classList.contains("disconnected")));
    assert.equal(await w.page.evaluate(async () => (await fetch("/stagebox/health")).status), 503);
    const report = await w.page.evaluate(async () => (await (await fetch("/stagebox/health")).json()));
    assert.equal(report.checks.find(c => c.id === "audio").detail, "Audio gain restoration failed");
    await api({ bluetooth: { failGain: false, tick: true } });
    await w.page.waitForFunction(() => document.querySelector("#connection-status").textContent === "OK");
    assert.equal(await w.page.evaluate(async () => (await fetch("/stagebox/health")).status), 200);
    await api({ bluetooth: { powerState: "off", tick: true } });
    assert.equal(await w.page.evaluate(async () => (await fetch("/stagebox/health")).status), 200);
  },
]);

scenario("health_002", [
  (w) => open(w, "Maintenance"),
  async (w) => {
    await click(w, "System checks");
    await w.page.waitForURL("**/dashboard/checks");
  },
  async (w) => {
    const report = await w.page.evaluate(async () => (await (await fetch("/api/state")).json()).health);
    const sections = w.page.locator(".stagebox-section");
    assert.equal(await sections.count(), report.checks.length);
    for (const [index, check] of report.checks.entries()) {
      assert.equal(await sections.nth(index).locator("h2").textContent(), check.label);
      assert.equal(await sections.nth(index).locator(".stagebox-check--ok").textContent(), "OK");
      assert.ok((await sections.nth(index).locator(".stagebox-check__time").textContent()).startsWith("Last checked:"));
    }
  },
  async (w) => {
    await click(w, "Back to maintenance");
    await w.page.waitForURL("**/dashboard/maintenance");
  },
]);
