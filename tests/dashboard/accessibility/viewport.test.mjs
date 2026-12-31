import assert from "node:assert/strict";
import { check, states, api, settled } from "./fixture.mjs";
import {
  allowsPageScrolling,
  findClipped,
  findHorizontalOverflow,
  findOutsideScreenEdges,
  findOutsideViewport,
  findUnreachableControls,
  lastControlClearOfStatusBar,
} from "../layout.mjs";

check(
  "Stage brightness controls share a row with Full on the right",
  { name: "Lighting", lighting: true },
  async (page) => {
    const half = page.getByRole("button", {
      name: "stage brightness half",
      exact: true,
    });
    const full = page.locator(".stagebox-section").filter({has: page.getByRole("heading", {name: "Stage", exact: true})}).getByRole("button", {name: "stage brightness full", exact: true});
    const left = await half.boundingBox();
    const right = await full.boundingBox();
    assert.equal(left.y, right.y);
    assert.equal(left.height, right.height);
    assert.equal(left.width, right.width);
    assert.ok(left.x + left.width < right.x);
    await half.focus();
    await page.keyboard.press("Tab");
    assert.ok(await full.evaluate((el) => el === document.activeElement));
  },
);

for (const scene of states) {
  check(`kiosk viewport ${scene.file}`, scene, async (page) => {
    assert.deepEqual(await page.evaluate(findClipped, 2), []);
    assert.deepEqual(await page.evaluate(findHorizontalOverflow, 2), []);
    assert.deepEqual(await page.evaluate(findOutsideScreenEdges, 2), []);
    const check = allowsPageScrolling(new URL(page.url()).pathname)
      ? findUnreachableControls
      : findOutsideViewport;
    assert.deepEqual(await page.evaluate(check, 2), []);
    const back = page.locator(".stagebox-navigation button");
    if (await back.count()) {
      const button = await back.boundingBox();
      const status = await page.locator(".stagebox-status-bar").boundingBox();
      assert.equal(button.x, 28);
      assert.equal(button.width, page.viewportSize().width - 56);
      assert.equal(button.y + button.height, status.y - 16);
    }
  });
}

check(
  "default Lighting layout fits without a supply switch",
  { name: "Lighting", automaticPower: true },
  async (page) => {
    const full = page.getByRole("button", { name: "stage brightness full", exact: true });
    assert.ok(await full.isEnabled());
    assert.equal(await page.getByRole("button", { name: "Turn power on", exact: true }).count(), 0);
    assert.deepEqual(await page.evaluate(findOutsideViewport, 2), []);
  },
);

for (const scene of [
  { name: "Lighting", description: "with the Shelly off" },
  {
    name: "Lighting",
    description: "while Stage is waiting for power",
    actions: [{ action: "startScene", scene: "stage-full" }],
  },
  {
    name: "Lighting",
    description: "while the Shelly is unreachable",
    offline: true,
    actions: [{ action: "startScene", scene: "stage-full" }],
  },
  {
    name: "Colour mixer",
    description: "with the Pillars mixer open",
    actions: [{ action: "openMixer", scene: "pillars-mix" }],
  },
]) {
  check(
    `Pillars configuration fits the fixed screen ${scene.description}`,
    { ...scene, pillars: true },
    async (page) => {
      if (scene.name === "Lighting") {
        await page.getByRole("heading", { name: "Pillars", exact: true }).waitFor();
        const full = page.getByRole("button", { name: "pillars brightness full", exact: true });
        assert.ok(await full.isEnabled());
        assert.equal(await page.getByRole("button", { name: "Turn power on", exact: true }).count(), 0);
        if (scene.actions) {
          const stage = page.getByRole("button", { name: "stage brightness full", exact: true });
          await stage.getByText(scene.offline ? "Retrying…" : "Starting…").waitFor();
        }
      } else {
        await page.getByRole("heading", { name: "Colour mixer", exact: true }).waitFor();
        const result = await page.request.get(new URL("/api/state", page.url()).href);
        const { mixerSections } = await result.json();
        assert.ok(mixerSections.some(({ buttons }) =>
          buttons.some(({ intent }) => intent.scene === "pillars-mix"),
        ));
      }
      assert.deepEqual(await page.evaluate(findClipped, 2), []);
      assert.deepEqual(await page.evaluate(findHorizontalOverflow, 2), []);
      assert.deepEqual(await page.evaluate(findOutsideViewport, 2), []);
    },
  );
}

check(
  "lighting buttons keep their positions through start, retry and cancellation",
  { name: "Lighting", pillars: true },
  async (page, w) => {
    const full = page.getByRole("button", { name: "stage brightness full", exact: true });
    const off = page.getByRole("button", { name: "stage brightness off", exact: true });
    const layout = () => page.locator(
      ".stagebox-page button, .stagebox-page h3, .stagebox-navigation button",
    ).evaluateAll((elements) => elements.map((el) => el.getBoundingClientRect().toJSON()));
    const original = await layout();
    await full.click();
    await full.getByText("Starting…", { exact: true }).waitFor();
    assert.deepEqual(await layout(), original);

    await api({ globals: { stageboxMqttConnected: false } });
    await settled(w);
    await full.getByText("Retrying…", { exact: true }).waitFor();
    assert.deepEqual(await layout(), original);

    await off.click();
    await full.getByText("Retrying…", { exact: true }).waitFor({ state: "hidden" });
    assert.deepEqual(await layout(), original);
    assert.deepEqual(await page.evaluate(findOutsideViewport, 2), []);
  },
);

for (const offset of [-80, 80]) {
  check(
    `viewport rejects content past the ${offset < 0 ? "left" : "right"} edge`,
    { name: "Home" },
    async (page) => {
      assert.deepEqual(await page.evaluate(findOutsideViewport, 2), []);
      await page.addStyleTag({
        content: `.stagebox-page { transform: translateX(${offset}px); }`,
      });
      assert.ok((await page.evaluate(findOutsideViewport, 2)).length > 0);
    },
  );
}

check(
  "viewport rejects a control above the top edge",
  { name: "Home" },
  async (page) => {
    assert.deepEqual(await page.evaluate(findOutsideViewport, 2), []);
    await page.addStyleTag({
      content:
        ".stagebox-home > button:first-of-type { position: fixed; top: -100px; }",
    });
    assert.ok(
      (await page.evaluate(findOutsideViewport, 2)).some((problem) =>
        problem.includes("Sound:"),
      ),
    );
  },
);

check(
  "viewport rejects content beneath the status bar without document overflow",
  { name: "Home" },
  async (page) => {
    assert.deepEqual(await page.evaluate(findOutsideViewport, 2), []);
    await page.addStyleTag({
      content:
        ".stagebox-home__off button:last-child { position: fixed; bottom: 0; left: 28px; width: calc(100% - 56px); }",
    });
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollHeight <= innerHeight,
      ),
    );
    assert.ok(
      (await page.evaluate(findOutsideViewport, 2)).some((problem) =>
        problem.includes("Help:"),
      ),
    );
  },
);

check(
  "viewport rejects a content control behind the Back row",
  { name: "Lighting", lighting: true },
  async (page) => {
    assert.deepEqual(await page.evaluate(findOutsideViewport, 2), []);
    const back = await page.locator(".stagebox-navigation button").boundingBox();
    await page.getByRole("button", { name: "stage brightness full", exact: true }).evaluate((el, box) => {
      Object.assign(el.style, {
        position: "fixed",
        left: `${box.x}px`,
        top: `${box.y}px`,
        width: `${box.width}px`,
      });
    }, back);
    assert.ok((await page.evaluate(findOutsideViewport, 2)).some((problem) => problem.includes("Full")));
    assert.ok((await page.evaluate(findUnreachableControls, 2)).some((problem) => problem.includes("Full")));
  },
);

check(
  "scrolling an oversized regular page cannot satisfy the viewport check",
  { name: "Lighting", lighting: true },
  async (page, w) => {
    for (let i = 0; i < 25; i++)
      w.cfg.zones.push({
        id: `extra-${i}`,
        label: `Extra ${i}`,
        fixtureGroup: `Extra ${i}`,
        brightness: [{ id: "full", label: "Extra full", level: 100 }],
        colours: [{ id: "white", label: "White", rgb: [255, 255, 255] }],
      });
    await api({ config: w.cfg });
    await settled(w);
    assert.ok((await page.evaluate(findOutsideViewport, 2)).length > 0);
    assert.equal(await page.evaluate(lastControlClearOfStatusBar), null);
    assert.ok((await page.evaluate(findOutsideViewport, 2)).length > 0);
  },
);

check(
  "PIN entry has no scrolling exemption",
  { name: "PIN entry" },
  async (page) => {
    assert.equal(allowsPageScrolling(new URL(page.url()).pathname), false);
    await page.evaluate(() => {
      const detail = document.createElement("p");
      detail.textContent = "Oversized PIN page";
      detail.style.height = "1500px";
      document.querySelector(".stagebox-pin-pad").prepend(detail);
    });
    assert.ok((await page.evaluate(findOutsideViewport, 2)).length > 0);
  },
);

for (const name of ["Maintenance", "System checks", "Restart confirm", "QLC restart confirm"]) {
  check(
    `maintenance scrolling is permitted on ${name}`,
    { name },
    async (page) => {
      assert.ok(allowsPageScrolling(new URL(page.url()).pathname));
      const back = page.locator(".stagebox-navigation button");
      const before = await back.count() ? await back.boundingBox() : null;
      await page.evaluate(() => {
        const detail = document.createElement("p");
        detail.textContent = "Long maintenance details";
        detail.style.height = "1500px";
        document.querySelector(".stagebox-page > div").prepend(detail);
      });
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollHeight > innerHeight,
        ),
      );
      assert.deepEqual(await page.evaluate(findUnreachableControls, 2), []);
      if (before) assert.deepEqual(await back.boundingBox(), before);
    },
  );
}
