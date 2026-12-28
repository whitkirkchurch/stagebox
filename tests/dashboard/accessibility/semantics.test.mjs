import assert from "node:assert/strict";
import { check, api, settled } from "./fixture.mjs";

check(
  "scene selection has a programmatic state",
  { name: "Lighting", lighting: true },
  async (page, w) => {
    const full = page.getByRole("button", { name: "stage brightness half", exact: true });
    assert.equal(await full.getAttribute("aria-pressed"), "false");
    await api({
      globals: { qlcRunningScenes: { "stagebox stage brightness half": true } },
    });
    await settled(w);
    assert.equal(await full.getAttribute("aria-pressed"), "true");
    await api({ globals: { qlcRunningScenes: {} } });
    await settled(w);
    assert.equal(await full.getAttribute("aria-pressed"), "false");
  },
);
check(
  "lighting names identify zone layer and choice",
  { name: "Lighting", lighting: true },
  async (page) => {
    const expected = [
      ["stage brightness off", "Off"], ["stage brightness half", "Half"], ["stage brightness full", "Full"],
      ["main hall brightness off", "Off"], ["main hall brightness full", "Full"],
      ["main hall colour white", "White"], ["main hall colour mixed", "Mixed"],
    ];
    for (const [name, caption] of expected) {
      const control = page.getByRole("button", {name, exact: true});
      assert.equal(await control.count(), 1);
      assert.equal(await control.innerText(), caption);
    }
  },
);
for (const [scene, expected] of [
  [{ name: "Lighting" }, /power/i],
  [{ name: "Lighting", lighting: true, offline: true }, /unreachable/i],
  [{ name: "Lighting", disconnected: true }, /controller/i],
]) {
  check(`disabled scenes explain ${expected.source}`, scene, async (page) => {
    const scene = page.locator("button").filter({ hasText: /^Half$/ });
    assert.ok(await scene.isDisabled());
    const description = await scene.evaluate((el) =>
      (el.getAttribute("aria-describedby") || "")
        .split(/\s+/)
        .map((id) => document.getElementById(id)?.textContent || "")
        .join(" "),
    );
    assert.match(description, expected);
  });
}

check(
  "announcements describe results without including the controls",
  { name: "Lighting", lighting: true },
  async (page, w) => {
    for (const region of await page
      .locator(
        '[aria-live]:not([aria-live="off"]), [role="status"], [role="alert"]',
      )
      .all())
      assert.equal(await region.getByRole("button").count(), 0);
    await page.getByRole("button", { name: "stage brightness half", exact: true }).click();
    await settled(w);
    assert.ok(
      await page
        .getByRole("status")
        .filter({ hasText: /Half.*requested/ })
        .isVisible(),
    );
  },
);
check(
  "help keeps external navigation out of the kiosk",
  { name: "Help" },
  async (page) => {
    assert.equal(await page.getByRole("link").count(), 0);
  },
);
