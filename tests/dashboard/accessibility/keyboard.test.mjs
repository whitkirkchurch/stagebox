import assert from "node:assert/strict";
import { check, states, settled, controls, api } from "./fixture.mjs";

async function tabTo(page, name) {
  const control = page.getByRole("button", { name, exact: true });
  for (let i = 0; i <= (await page.getByRole("button").count()); i++) {
    if (await control.evaluate((el) => el === document.activeElement))
      return control;
    await page.keyboard.press("Tab");
  }
  assert.fail(`Cannot reach ${name} with Tab`);
}

for (const scene of states.filter((s) => s.name !== "Wake shield")) {
  check(`keyboard reachability ${scene.file}`, scene, async (page) => {
    const scope = scene.pairing ? page.getByRole("dialog") : page;
    for (const control of await controls(scope).all()) {
      if (await control.isDisabled()) continue;
      if (!scene.pairing) await page.keyboard.press("Tab");
      assert.ok(
        await control.evaluate((el) => el === document.activeElement),
        `Tab did not reach ${await control.textContent()}`,
      );
      assert.ok(await control.evaluate((el) => {
        const rect = el.getBoundingClientRect();
        const footer = document.querySelector(el.closest(".stagebox-navigation")
          ? ".stagebox-status-bar" : ".stagebox-footer");
        return rect.top >= 0 && rect.bottom <= footer.getBoundingClientRect().top;
      }), `Keyboard focus is behind the footer: ${await control.textContent()}`);
    }
  });
}
check("keyboard navigation", { name: "Home" }, async (page, w) => {
  await tabTo(page, "Lights");
  await page.keyboard.press("Enter");
  await settled(w);
  assert.ok(
    await page
      .getByRole("heading", { name: "Lights", exact: true })
      .evaluate((el) => el === document.activeElement),
  );
  await tabTo(page, "Back");
  await page.keyboard.press("Space");
  await page.waitForURL("**/dashboard/home");
});
for (const mode of ["update", "disconnect", "restart"]) {
  check(
    `keyboard action keeps streamed state after ${mode}`,
    { name: "Sound", sound: true },
    async (page, w) => {
      await page.addInitScript(() => {
        const NativeEventSource = window.EventSource;
        window.EventSource = class extends NativeEventSource {
          constructor(...args) {
            super(...args);
            window.testStream = this;
          }
        };
      });
      await page.reload({ waitUntil: "domcontentloaded" });
      await page.waitForFunction(() => window.testStream);
      await api({ bluetooth: { setup: true, on: true } });
      await settled(w);
      const { promise: held, resolve: release } = Promise.withResolvers();
      await page.route("**/api/actions", async (route) => {
        const response = await route.fetch();
        await held;
        await route.fulfill({ response });
      });
      try {
        await tabTo(page, "Connect device");
        await page.keyboard.press("Space");
        const cancel = page.getByRole("button", {
          name: "Cancel",
          exact: true,
        });
        await cancel.waitFor();
        if (mode !== "update")
          await page.evaluate(() =>
            window.testStream.dispatchEvent(new Event("error")),
          );
        if (mode === "restart") {
          const snapshot = await (
            await page.request.get(new URL("/api/state", page.url()).href)
          ).json();
          await page.evaluate((next) => {
            window.testStream.dispatchEvent(new Event("open"));
            window.testStream.dispatchEvent(
              new MessageEvent("message", {
                data: JSON.stringify({ ...next, revision: 0, page: "Home" }),
              }),
            );
          }, snapshot);
        }
        const response = page.waitForResponse("**/api/actions");
        release();
        await response;
        await settled(w);
        const current =
          mode === "update"
            ? cancel
            : page.getByRole("heading", {
                name: mode === "restart" ? "Home" : "Sound",
                exact: true,
              });
        if (mode === "disconnect") {
          assert.equal(await cancel.count(), 0);
          assert.ok(await current.evaluate((el) => el === document.activeElement));
        }
        assert.ok(await current.isVisible());
      } finally {
        release();
      }
    },
  );
}
for (const [name, role, label] of [
  ["Lighting", "heading", "Lights"],
  ["Help", "button", "Back"],
  ["Sound", "button", "Back"],
]) {
  check(
    `keyboard focus survives ${role} replacement`,
    { name, lighting: true },
    async (page, w) => {
      const control = page.getByRole(role, { name: label, exact: true });
      await control.focus();
      await api({ globals: { stageboxQlcConnected: false } });
      await settled(w);
      const focused =
        name === "Lighting"
          ? page.getByRole("heading", {
              name: "Lighting unavailable",
              exact: true,
            })
          : control;
      assert.ok(await focused.evaluate((el) => el === document.activeElement));
    },
  );
}
check(
  "keyboard focus survives a scene change",
  { name: "Lighting", lighting: true },
  async (page, w) => {
    await tabTo(page, "stage brightness half");
    await page.keyboard.press("Space");
    await settled(w);
    assert.ok(
      await page
        .getByRole("button", { name: "stage brightness half", exact: true })
        .evaluate((el) => el === document.activeElement),
    );
  },
);
for (const key of ["Space", "Enter"]) {
  check(
    `keyboard wakes display with ${key}`,
    { name: "Wake shield" },
    async (page) => {
      await page.getByRole("button", { name: "Wake display" }).focus();
      await page.keyboard.press(key);
      await page.waitForURL("**/dashboard/home", { timeout: 3000 });
    },
  );
}

check(
  "keyboard retains focus when a request loses connection",
  { name: "Lighting", lighting: true },
  async (page, w) => {
    await tabTo(page, "stage brightness half");
    await w.context.route("**/api/actions", (route) => route.abort());
    await page.keyboard.press("Space");
    await page.waitForFunction(() =>
      document
        .querySelector("#connection-status")
        .textContent.includes("Connection lost"),
    );
    assert.ok(
      await page.evaluate(
        () =>
          document.activeElement !== document.body &&
          document.activeElement !== document.documentElement &&
          !document.activeElement.disabled,
      ),
    );
  },
);

check("blanking takes focus from pairing", { name: "Sound", sound: true, pairing: true }, async (page, w) => {
  await api({ messages: [{ id: "stagebox_ui_control", msg: { payload: { page: "Wake shield" } } }] });
  await settled(w);
  const wake = page.getByRole("button", { name: "Wake display" });
  await wake.waitFor();
  assert.ok(await wake.evaluate(el => el === document.activeElement));
  await page.keyboard.press("Space");
  await page.waitForURL("**/dashboard/home");
});
