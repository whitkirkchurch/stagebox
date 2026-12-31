import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { check, api } from "./fixture.mjs";
import { noHardware } from "../../acceptance/fixtures/browser.mjs";
import { checkDashboardLayout } from "../check-layout.mjs";

const run = (page, options) =>
  checkDashboardLayout(page, new URL(page.url()).origin, options);
const state = async (page) =>
  (await page.request.get(new URL("/api/state", page.url()).href)).json();

const runCli = (page) =>
  promisify(execFile)(
    process.execPath,
    [
      new URL("../check-layout.mjs", import.meta.url).pathname,
      new URL(page.url()).origin,
    ],
    {
      env: {
        ...process.env,
        CHROME_PATH: process.env.CHROME_PATH || "/usr/bin/chromium",
        STAGEBOX_MAINTENANCE_PIN: "",
      },
      timeout: 20000,
    },
  );

check(
  "live checker CLI succeeds in a fresh browser session",
  { name: "Home" },
  async (page) => {
    const { stdout } = await runCli(page);
    assert.match(stdout, /dashboard layout ok: 5 pages/);
    assert.match(stdout, /not checked: maintenance, checks, restart-confirm/);
    await noHardware();
  },
);

check(
  "live checker selects public pages and PIN without authorization",
  { name: "Home" },
  async (page) => {
    const result = await run(page);
    assert.deepEqual(result.problems, []);
    assert.deepEqual(result.checked, [
      "home",
      "sound",
      "lights",
      "help",
      "pin",
    ]);
    assert.ok(
      result.skipped.some((entry) =>
        entry.includes("STAGEBOX_MAINTENANCE_PIN"),
      ),
    );
    assert.equal((await state(page)).pinOpen, false);
    await noHardware();
  },
);

check(
  "live checker unlocks its own session and visits every protected page",
  { name: "Home" },
  async (page) => {
    const result = await run(page, { pin: "1234" });
    assert.deepEqual(result.problems, []);
    assert.deepEqual(result.checked, [
      "home",
      "sound",
      "lights",
      "help",
      "pin",
      "maintenance",
      "checks",
      "restart-confirm",
    ]);
    const response = await page.request.post(
      new URL("/api/actions", page.url()).href,
      {
        data: { action: "restartConfirm" },
      },
    );
    assert.equal(
      (await response.json()).accepted,
      false,
      "checker must revoke its authorization",
    );
    await noHardware();
  },
);

check(
  "live checker rejects an incorrect PIN without claiming protected coverage",
  { name: "Home" },
  async (page) => {
    await assert.rejects(
      run(page, { pin: "0000" }),
      /maintenance: authentication or page selection rejected/,
    );
    assert.equal((await state(page)).pinOpen, false);
    await noHardware();
  },
);

check(
  "live checker rejects a route that renders a different page",
  { name: "Home" },
  async (page) => {
    await page.route("**/dashboard/sound", async (route) => {
      const response = await page.request.get(
        new URL("/dashboard/home", page.url()).href,
      );
      await route.fulfill({ response });
    });
    await assert.rejects(run(page), /sound: rendered \/dashboard\/home/);
    await noHardware();
  },
);

check(
  "live checker audits an actual outage on the Lighting page",
  { name: "Home", disconnected: true },
  async (page) => {
    const result = await run(page);
    assert.deepEqual(result.problems, []);
    assert.deepEqual(result.outages, ["Lighting unavailable"]);
    assert.ok(result.checked.includes("lights"));
    await noHardware();
  },
);

check(
  "live checker audits a sleeping session without waking the display",
  { name: "Wake shield" },
  async (page) => {
    const result = await run(page);
    assert.deepEqual(result.problems, []);
    assert.deepEqual(result.checked, ["wake-shield"]);
    assert.ok(result.skipped.some((entry) => entry.includes("display asleep")));
    assert.equal((await state(page)).page, "Wake shield");
    await noHardware();
  },
);

check(
  "live checker exits unsuccessfully when Lighting exceeds the viewport",
  { name: "Home" },
  async (page, w) => {
    for (let i = 0; i < 25; i++)
      w.cfg.zones.push({
        id: `extra-${i}`,
        label: `Extra ${i}`,
        fixtureGroup: `Extra ${i}`,
        brightness: [{ id: "full", label: "Extra full", level: 100 }],
        colours: [{ id: "white", label: "White", rgb: [255, 255, 255] }],
      });
    await api({ config: w.cfg, health: { audio: true } });
    await assert.rejects(runCli(page), (error) => {
      assert.equal(error.code, 1);
      assert.match(error.stderr, /lights: .*exceeds viewport/);
      return true;
    });
    await noHardware();
  },
);
