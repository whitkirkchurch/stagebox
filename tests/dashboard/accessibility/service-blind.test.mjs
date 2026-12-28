import assert from "node:assert/strict";
import { check, api, settled } from "./fixture.mjs";
import { noHardware } from "../../acceptance/fixtures/browser.mjs";
import { findOutsideViewport } from "../layout.mjs";

for (const [service, scene] of [
  ["Lighting", { name: "Lighting", lighting: true, disconnected: true }],
  ["Lighting", { name: "Lighting", lighting: true, offline: true }],
  ["Sound", { name: "Sound", offline: true }],
  ["Sound", { name: "Sound", sound: true, healthFailed: true }],
]) {
  check(`${service} blind ${JSON.stringify(scene)}`, scene, async (page, w) => {
    const blind = page.getByRole("region", {
      name: `${service} unavailable`,
      exact: true,
    });
    assert.equal(
      await blind.evaluate((el) => getComputedStyle(el).backgroundColor),
      "rgba(0, 0, 0, 0.75)",
    );
    assert.equal(
      await blind.evaluate((el) => getComputedStyle(el).backdropFilter),
      "blur(8px)",
    );
    assert.equal(
      await blind.evaluate((el) => getComputedStyle(el).opacity),
      "1",
    );
    assert.ok(
      await page
        .getByRole("alert")
        .getByRole("heading", { name: `${service} unavailable`, exact: true })
        .isVisible(),
    );
    assert.deepEqual(await page.getByRole("button").allTextContents(), [
      "Back",
    ]);
    const box = await blind.boundingBox();
    const footer = await page.locator(".stagebox-footer").boundingBox();
    assert.equal(box.y, 0);
    assert.equal(box.y + box.height, footer.y);
    assert.deepEqual(await page.evaluate(findOutsideViewport, 2), []);

    const power = page.locator(".stagebox-page [inert] button").first();
    const target = await power.boundingBox();
    const requests = [];
    page.on("request", (request) => {
      if (new URL(request.url()).pathname === "/api/actions")
        requests.push(request.postData());
    });
    // A real pointer press over the underlying power key must hit the blind.
    await page.mouse.click(
      target.x + target.width / 2,
      target.y + target.height / 2,
    );
    await settled(w);
    assert.deepEqual(requests, []);
    await page.getByRole("button", { name: "Back", exact: true }).click();
    await page.waitForURL("**/dashboard/home");
    await noHardware();
  });
}

for (const name of ["Lighting", "Lighting unavailable"])
  check(
    `${name} blind recovers in place without action requests`,
    { name, lighting: true, disconnected: true },
    async (page, w) => {
      await page
        .getByRole("heading", { name: "Lighting unavailable", exact: true })
        .waitFor();
      const path = new URL(page.url()).pathname;
      await api({
        globals: { stageboxQlcConnected: true },
        health: { audio: true },
      });
      await settled(w);
      assert.equal(await page.locator(".stagebox-service-blind").count(), 0);
      assert.equal(new URL(page.url()).pathname, path);
      assert.ok(
        await page
          .getByRole("button", { name: "stage brightness half", exact: true })
          .isEnabled(),
      );
      await noHardware();
    },
  );

check(
  "Sound blind recovers in place after the audio service returns",
  { name: "Sound", sound: true, healthFailed: true },
  async (page, w) => {
    await page
      .getByRole("heading", { name: "Sound unavailable", exact: true })
      .waitFor();
    await api({ health: { audio: true } });
    await settled(w);
    assert.equal(await page.locator(".stagebox-service-blind").count(), 0);
    assert.ok(page.url().endsWith("/dashboard/sound"));
    assert.ok(
      await page
        .getByRole("button", { name: "Turn power off", exact: true })
        .isEnabled(),
    );
    await noHardware();
  },
);

for (const scene of [
  { name: "Lighting" },
  { name: "Sound" },
  { name: "Sound", starting: true },
]) {
  check(
    `normal power state does not show a service blind ${JSON.stringify(scene)}`,
    scene,
    async (page) => {
      assert.equal(await page.locator(".stagebox-service-blind").count(), 0);
    },
  );
}

check(
  "recovered audio leaves power-on available after a failed gain restore with power off",
  { name: "Sound" },
  async (page, w) => {
    await api({ bluetooth: { setup: true, on: false } });
    await api({ bluetooth: { failGain: true }, health: { audio: false } });
    await settled(w);
    await page
      .getByRole("heading", { name: "Sound unavailable", exact: true })
      .waitFor();
    await api({ bluetooth: { failGain: false }, health: { audio: true } });
    await settled(w);
    assert.equal(await page.locator(".stagebox-service-blind").count(), 0);
    assert.ok(
      await page
        .getByRole("button", { name: "Turn power on", exact: true })
        .isEnabled(),
    );
    assert.ok(
      await page
        .getByRole("button", { name: "Connect device", exact: true })
        .isDisabled(),
    );
    await noHardware();
  },
);

check(
  "a Lighting outage keeps Sound available through Home",
  { name: "Lighting", lighting: true, disconnected: true },
  async (page) => {
    await page.getByRole("button", { name: "Back", exact: true }).click();
    await page.waitForURL("**/dashboard/home");
    await page.getByRole("button", { name: "Sound", exact: true }).click();
    await page.waitForURL("**/dashboard/sound");
    assert.equal(await page.locator(".stagebox-service-blind").count(), 0);
    await noHardware();
  },
);

check(
  "a Sound outage keeps Lighting available through Home",
  { name: "Sound", lighting: true, sound: true, healthFailed: true },
  async (page) => {
    await page.getByRole("button", { name: "Back", exact: true }).click();
    await page.waitForURL("**/dashboard/home");
    await page.getByRole("button", { name: "Lights", exact: true }).click();
    await page.waitForURL("**/dashboard/lights");
    assert.equal(await page.locator(".stagebox-service-blind").count(), 0);
    assert.ok(
      await page.getByRole("button", { name: "stage brightness half", exact: true }).isEnabled(),
    );
    await noHardware();
  },
);

check(
  "the maintenance hold remains reachable above the service blind",
  { name: "Lighting", disconnected: true },
  async (page) => {
    const bar = await page.locator(".stagebox-status-bar").boundingBox();
    await page.mouse.move(bar.x + bar.width / 2, bar.y + bar.height / 2);
    await page.mouse.down();
    await page.clock.runFor(5000);
    await page.mouse.up();
    await page.waitForURL("**/dashboard/pin");
    assert.equal(await page.locator(".stagebox-service-blind").count(), 0);
    assert.deepEqual(await page.evaluate(findOutsideViewport, 2), []);
    await noHardware();
  },
);
