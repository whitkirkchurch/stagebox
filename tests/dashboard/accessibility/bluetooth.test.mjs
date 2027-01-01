import assert from "node:assert/strict";
import AxeBuilder from "@axe-core/playwright";
import { api, check, settled } from "./fixture.mjs";

// A native modal intentionally hides the Sound page controls from accessibility queries.
for (const viewport of [
  { width: 720, height: 1280 },
  { width: 320, height: 480 },
]) {
  check(
    `Bluetooth pairing accessibility at ${viewport.width}px`,
    { name: "Sound", sound: true, pairing: true },
    async (page) => {
      const dialog = page.getByRole("dialog", { name: "Pairing mode" });
      await dialog.waitFor();
      const cancel = dialog.getByRole("button", { name: "Cancel", exact: true });
      assert.ok(await cancel.evaluate((el) => el === document.activeElement));
      const panel = await dialog.boundingBox();
      const target = await cancel.boundingBox();
      assert.ok(panel && panel.x >= 0 && panel.x + panel.width <= viewport.width);
      assert.ok(target && target.width >= 44 && target.height >= 44);
      assert.ok(target.y >= 0 && target.y + target.height <= viewport.height);
      const { violations } = await new AxeBuilder({ page }).analyze();
      assert.deepEqual(violations.map(({ id }) => id), []);
      await page.keyboard.press("Escape");
      await dialog.waitFor({ state: "hidden" });
      const connect = page.getByRole("button", { name: "Connect device", exact: true });
      assert.ok(await connect.evaluate((el) => el === document.activeElement));
    },
    viewport,
  );
}

check(
  "a saved phone timeout is announced inside the pairing dialog",
  { name: "Sound", sound: true, pairing: true },
  async (page, w) => {
    const progress = page.getByRole("dialog").getByRole("status");
    const original = await progress.elementHandle();
    assert.equal(await original.innerText(), "");
    await api({ bluetooth: { rememberPhone: true, agent: "AuthorizeService" } });
    await settled(w);
    assert.ok(await progress.evaluate((node, first) => node === first, original));
    assert.match(await progress.innerText(), /Connecting to/);
    await api({ bluetooth: { expireReservation: true } });
    await settled(w);
    assert.ok(await progress.evaluate((node, first) => node === first, original));
    assert.match(await progress.innerText(), /timed out/);
  },
);

check(
  "pairing announces output loss and restores instructions on recovery",
  { name: "Sound", sound: true, pairing: true },
  async (page, w) => {
    const dialog = page.getByRole("dialog");
    const progress = dialog.getByRole("status");
    await api({ bluetooth: { gainPending: true } });
    await settled(w);
    assert.match(await progress.innerText(), /output is not ready/);
    assert.doesNotMatch(await dialog.innerText(), /Open Bluetooth settings/);
    await api({ bluetooth: { tick: true } });
    await settled(w);
    assert.equal(await progress.innerText(), "");
    assert.match(await dialog.innerText(), /Open Bluetooth settings/);
  },
);

check(
  "failed disconnect remains visible through routine audio updates",
  { name: "Sound", sound: true, pairing: true },
  async (page, w) => {
    await api({ bluetooth: { authorize: true, paired: true, fail: true } });
    await settled(w);
    await page.getByRole("button", { name: "Disconnect device" }).click();
    const section = page.locator(".stagebox-bluetooth");
    await section.getByText(/action failed/).waitFor();
    await api({ bluetooth: { route: true } });
    await settled(w);
    assert.match(await section.innerText(), /action failed/);
    assert.match(await section.innerText(), /Alice’s phone/);
    await api({ bluetooth: { drop: true } });
    await settled(w);
    assert.doesNotMatch(await section.innerText(), /action failed/);
  },
);
