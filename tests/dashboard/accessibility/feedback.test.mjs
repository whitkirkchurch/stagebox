import assert from "node:assert/strict";
import { check } from "./fixture.mjs";

const inkSelector = ".stagebox-button__ripple";
const highlight = (control) =>
  control.evaluate((el) => Number(getComputedStyle(el, "::before").opacity));

async function pauseRipple(control) {
  // Inspect a painted frame without racing the short CSS animation on slow CI.
  await control.evaluate((el) => {
    for (const name of ["pointerdown", "keydown"])
      el.addEventListener(name, () => {
        const animation = el
          .querySelector(".stagebox-button__ripple")
          ?.getAnimations()[0];
        if (animation) {
          animation.pause();
          animation.currentTime = 100;
        }
      });
  });
}

async function holdTouch(page, control) {
  const box = await control.boundingBox();
  const touch = await page.context().newCDPSession(page);
  await touch.send("Input.dispatchTouchEvent", {
    type: "touchStart",
    touchPoints: [{ x: box.x + 40, y: box.y + 40 }],
  });
  return async (type = "touchEnd") => {
    await touch.send("Input.dispatchTouchEvent", {
      type,
      touchPoints: [],
    });
    await touch.detach();
  };
}

check(
  "touch feedback appears before a server response and cleans up",
  { name: "Home" },
  async (page) => {
    const { promise: held, resolve: release } = Promise.withResolvers();
    const { promise: intercepted, resolve: intercept } =
      Promise.withResolvers();
    let requests = 0;
    await page.route("**/api/actions", async (route) => {
      requests++;
      intercept();
      await held;
      await route.continue();
    });
    try {
      const sound = page.getByRole("button", { name: "Sound", exact: true });
      await pauseRipple(sound);
      assert.equal(await highlight(sound), 0);
      const lift = await holdTouch(page, sound);
      const ink = sound.locator(inkSelector);
      assert.equal(await ink.count(), 1);
      assert.equal(await ink.getAttribute("aria-hidden"), "true");
      const style = await ink.evaluate((el) => {
        const style = getComputedStyle(el);
        return {
          x: parseFloat(el.style.left),
          y: parseFloat(el.style.top),
          opacity: Number(style.opacity),
          pointerEvents: style.pointerEvents,
          transform: style.transform,
        };
      });
      assert.ok(Math.abs(style.x - 40) < 1);
      assert.ok(Math.abs(style.y - 40) < 1);
      assert.ok(style.opacity > 0, "the ripple must be painted");
      assert.notEqual(style.transform, "none");
      assert.equal(style.pointerEvents, "none");
      assert.ok((await highlight(sound)) > 0);
      assert.equal(requests, 0, "touch-down must not submit an action");

      await lift();
      await intercepted;
      assert.equal(requests, 1);
      assert.equal(
        await sound.evaluate((el) =>
          el.classList.contains("stagebox-button--pressed"),
        ),
        false,
      );
      // Chromium can retain its native :active state briefly after a tap.
      await page.waitForFunction(
        (el) => Number(getComputedStyle(el, "::before").opacity) === 0,
        await sound.elementHandle(),
      );
      assert.ok(await page.getByRole("heading", { name: "Home" }).isVisible());
      assert.equal(
        await ink.count(),
        1,
        "feedback must not wait for a response",
      );
      await ink.evaluate(async (el) => {
        const animation = el.getAnimations()[0];
        animation.play();
        await animation.finished;
      });
      await ink.waitFor({ state: "detached" });

      const response = page.waitForResponse("**/api/actions");
      release();
      assert.ok((await response).ok());
      await page.waitForURL("**/dashboard/sound");
      assert.equal(requests, 1, "feedback must not duplicate the action");
    } finally {
      release();
    }
  },
);

for (const key of ["Space", "Enter"]) {
  check(
    `keyboard feedback centres the ripple for ${key}`,
    { name: "Home" },
    async (page) => {
      const { promise: held, resolve: release } = Promise.withResolvers();
      await page.route("**/api/actions", async (route) => {
        await held;
        await route.continue();
      });
      try {
        const sound = page.getByRole("button", { name: "Sound", exact: true });
        await pauseRipple(sound);
        await sound.focus();
        await page.keyboard.down(key);
        const ink = sound.locator(inkSelector);
        assert.equal(await ink.count(), 1);
        const centred = await ink.evaluate((el) => {
          const box = el.parentElement.getBoundingClientRect();
          return (
            parseFloat(el.style.left) === box.width / 2 &&
            parseFloat(el.style.top) === box.height / 2
          );
        });
        assert.ok(centred, "keyboard feedback must originate at the centre");
        await page.keyboard.up(key);
      } finally {
        release();
      }
    },
  );
}

check(
  "reduced motion retains the pressed highlight without a ripple",
  { name: "Home" },
  async (page) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    const sound = page.getByRole("button", { name: "Sound", exact: true });
    assert.equal(await highlight(sound), 0);
    const lift = await holdTouch(page, sound);
    assert.ok((await highlight(sound)) > 0);
    assert.equal(await sound.locator(inkSelector).count(), 0);
    await lift();
    await page.waitForURL("**/dashboard/sound");
    assert.equal(await page.locator(inkSelector).count(), 0);
  },
);

check(
  "cancelled touch clears the highlight and allows another tap",
  { name: "Home" },
  async (page) => {
    const requests = [];
    page.on("request", (request) => {
      if (request.url().endsWith("/api/actions")) requests.push(request);
    });
    const sound = page.getByRole("button", { name: "Sound", exact: true });
    const cancel = await holdTouch(page, sound);
    assert.ok((await highlight(sound)) > 0);
    await cancel("touchCancel");
    assert.equal(await highlight(sound), 0);
    assert.equal(requests.length, 0);
    const lift = await holdTouch(page, sound);
    assert.ok((await highlight(sound)) > 0);
    await lift();
    await page.waitForURL("**/dashboard/sound");
    assert.equal(requests.length, 1);
  },
);

check(
  "disabled buttons suppress both ripple and pressed highlight",
  { name: "Lighting" },
  async (page) => {
    const scene = page.getByRole("button", { name: "stage brightness half", exact: true });
    assert.ok(await scene.isDisabled());
    const lift = await holdTouch(page, scene);
    assert.equal(await scene.locator(inkSelector).count(), 0);
    assert.equal(await highlight(scene), 0);
    await lift();
    // Exercise the disabled guard even on browsers that suppress native events.
    await scene.dispatchEvent("pointerdown", { isPrimary: true, button: 0 });
    assert.equal(await scene.locator(inkSelector).count(), 0);
  },
);

check(
  "wake shield stays black without button feedback",
  { name: "Wake shield" },
  async (page) => {
    const shield = page.getByRole("button", { name: "Wake display" });
    const lift = await holdTouch(page, shield);
    assert.equal(await shield.locator(inkSelector).count(), 0);
    assert.equal(
      await shield.evaluate((el) => getComputedStyle(el).backgroundColor),
      "rgb(0, 0, 0)",
    );
    assert.equal(
      await shield.evaluate((el) => getComputedStyle(el, "::before").content),
      "none",
    );
    await lift();
    await page.waitForURL("**/dashboard/home");
    assert.equal(await page.locator(inkSelector).count(), 0);
  },
);
