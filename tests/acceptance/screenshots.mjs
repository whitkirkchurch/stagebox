// Render the real dashboard in the existing hardware-isolated acceptance runtime.
import assert from "node:assert/strict";
import { spawn, execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { chromium } from "playwright-core";
import { configureLightingScene } from "./fixtures/lighting_scene.mjs";

const root = new URL("../../", import.meta.url);
const output = resolve(root.pathname, "build/dashboard-screenshots");
const demo = JSON.parse(
  readFileSync(new URL("screenshots/demo.json", import.meta.url)),
);
const dashboard = JSON.parse(
  execFileSync(
    new URL("../../.venv/bin/python", import.meta.url).pathname,
    [new URL("fixtures/dashboard_config.py", import.meta.url).pathname],
    { encoding: "utf8" },
  ),
);
const viewport = { width: 720, height: 1280 };
const cases = JSON.parse(
  readFileSync(new URL("screenshots/cases.json", import.meta.url)),
);
rmSync(output, { recursive: true, force: true });
mkdirSync(output, { recursive: true });
const runtime = spawn(
  new URL("../../.venv/bin/python", import.meta.url).pathname,
  [new URL("fixtures/runtime.py", import.meta.url).pathname],
  {
    stdio: ["ignore", "pipe", "pipe"],
  },
);
let browser;
try {
  const base = await new Promise((resolve, reject) => {
    let stdout = "",
      stderr = "";
    const deadline = setTimeout(
      () => reject(Error(`Fixture startup timed out: ${stderr}`)),
      30000,
    );
    runtime.on("error", reject);
    runtime.on("exit", (code) => {
      clearTimeout(deadline);
      reject(Error(`Fixture exited ${code}: ${stderr}`));
    });
    runtime.stderr.on("data", (data) => {
      stderr += data;
    });
    runtime.stdout.on("data", (data) => {
      stdout += data;
      const match = stdout.match(/\{"port":(\d+)\}/);
      if (match) {
        clearTimeout(deadline);
        resolve(`http://127.0.0.1:${match[1]}`);
      }
    });
  });
  const api = async (body) => {
    const response = await fetch(`${base}/__test`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body.globals ? {...body, now: 1767268800000} : body),
    });
    assert.equal(response.status, 200, await response.clone().text());
    return response.json();
  };
  browser = await chromium.launch({
    executablePath: process.env.CHROME_PATH || chromium.executablePath(),
    headless: true,
    args: ["--no-sandbox"],
  });
  for (const scene of cases) {
    const context = await browser.newContext({
      viewport,
      deviceScaleFactor: 1,
      hasTouch: true,
      locale: "en-GB",
      timezoneId: "Europe/London",
      colorScheme: "light",
      reducedMotion: "reduce",
    });
    try {
      // All assets must come from the fixture, never a deployed Pi or external service.
      await context.route("**/*", (route) =>
        new URL(route.request().url()).origin === base
          ? route.continue()
          : route.abort(),
      );
      const page = await context.newPage();
      await page.clock.install({ time: new Date("2026-01-01T12:00:00Z") });
      await api({ reset: true, globals: { stageboxSite: demo.site } });
      await api({ config: dashboard });
      const state = (actual) => ({
        desired: actual,
        actual,
        reachable: !scene.offline,
        pending: false,
        session: "documentation",
        sequence: 1,
        lastSeen: 1767268800000,
        lastSeenElapsed: 0,
      });
      const power = {
        lighting: state(!!scene.lighting),
        rack: state(!!scene.sound || !!scene.starting),
        speakers: state(!!scene.sound),
      };
      await api({
        health: { audio: true, internet: true },
        globals: {
          stageboxQlcConnected: !scene.disconnected,
          stageboxMqttConnected: !scene.offline,
          stageboxPower: power,
          stageboxPowerGroups: {
            audio: {
              desired: !!scene.sound || !!scene.starting,
              phase: "settled",
            },
          },
          qlcRunningScenes: scene.active
            ? {
                "stagebox stage brightness half": true,
                "stagebox stage colour white": true,
                "stagebox hall brightness full": true,
                "stagebox hall colour white": true,
              }
            : {},
        },
      });
      await configureLightingScene(api, scene);
      const target = scene.page || "lights",
        name = scene.name || "Lighting";
      const navigate = {
        id: "stagebox_ui_control",
        msg: { payload: { page: name, pages: { show: [name] } } },
      };
      await api({ messages: [navigate] });
      const response = await page.goto(`${base}/dashboard/${target}`, {
        waitUntil: "domcontentloaded",
      });
      assert.ok(response?.ok(), `${scene.file}: dashboard HTTP failure`);
      await page
        .locator(".stagebox-page, .stagebox-wake-shield-page")
        .first()
        .waitFor();
      await api({
        messages: [
          { id: "stagebox_scene_ui_sync_fn", msg: { topic: "refresh" } },
          { id: "stagebox_qlc_status_watch_fn", msg: {} },
          { id: "stagebox_help_qr_fn", msg: {} },
          { id: "stagebox_ui_status_bar", msg: { topic: "pin-unlock" } },
          {
            id: "stagebox_maintenance_info_fn",
            msg: {
              payload: JSON.stringify({ uptime: "2 days", ip: "192.0.2.10" }),
            },
          },
          navigate,
        ],
      });
      await page.waitForURL(`**/dashboard/${target}`);
      await page.clock.runFor(1000);
      await page.evaluate(() => document.fonts.ready);
      const expectedTitle = {
        home: "Home",
        sound: "Sound",
        lights: "Lights",
        mixer: "Colour mixer",
        maintenance: "Maintenance",
        checks: "System checks",
        pin: "Maintenance",
        help: "Help",
      }[target];
      const contentEdges = await page.evaluate(() => {
        const main = document.querySelector("main");
        const style = getComputedStyle(main);
        const rect = main.getBoundingClientRect();
        const left = rect.left + parseFloat(style.paddingLeft);
        return [left, rect.right - parseFloat(style.paddingRight)];
      });
      if (expectedTitle) {
        const title = await page.waitForFunction((expected) => {
          const element = document.querySelector("h1.stagebox-page-title");
          if (!element || element.textContent !== expected) return false;
          const rect = element.getBoundingClientRect();
          if (!rect.width || !rect.height) return false;
          return {
            x: rect.x,
            marginBottom: getComputedStyle(element).marginBottom,
          };
        }, expectedTitle);
        const titleMetrics = await title.jsonValue();
        assert.equal(
          titleMetrics.x,
          contentEdges[0],
          `${scene.file}: title left edge`,
        );
        assert.equal(
          titleMetrics.marginBottom,
          "12px",
          `${scene.file}: title spacing`,
        );
      }
      if (target === "home") {
        const button = await page.waitForFunction(() => {
          const element = [...document.querySelectorAll("main button")].find(
            (button) => button.textContent === "Sound",
          );
          if (!element) return false;
          const rect = element.getBoundingClientRect();
          return rect.width && rect.height ? [rect.x, rect.right] : false;
        });
        assert.deepEqual(
          await button.jsonValue(),
          contentEdges,
          "home button edges",
        );
      }
      if (target === "pin") {
        const pad = await page.waitForFunction(() => {
          const element = document.querySelector(".stagebox-pin-pad");
          if (!element) return false;
          const rect = element.getBoundingClientRect();
          return rect.width && rect.height ? [rect.x, rect.right] : false;
        });
        assert.deepEqual(
          await pad.jsonValue(),
          contentEdges,
          "PIN keypad edges",
        );
      }
      if (target === "home") {
        for (const name of ["Sound", "Lights", "All off"]) {
          await page.getByRole("button", { name, exact: true }).waitFor();
        }
      }
      if (target === "sound") {
        const soundCaption = scene.offline
          ? "Unreachable"
          : scene.starting
            ? "Powering on"
            : scene.sound
              ? "Turn power off"
              : "Turn power on";
        const sound = page.getByRole("button", {
          name: soundCaption,
          exact: true,
        });
        await sound.waitFor();
        assert.equal(
          await sound.isEnabled(),
          !scene.starting && !scene.offline,
          scene.file,
        );
        assert.equal(
          await page.getByRole("button", { name: "stage brightness half", exact: true }).count(),
          0,
          scene.file,
        );
      }
      if (target === "lights") {
        const lightingCaption = scene.offline
          ? "Unreachable"
          : scene.lighting
            ? "Turn power off"
            : "Turn power on";
        const lighting = page.getByRole("button", {
          name: lightingCaption,
          exact: true,
        });
        await lighting.waitFor();
        assert.equal(await lighting.isEnabled(), !scene.offline, scene.file);
        assert.equal(
          await page
            .getByRole("button", { name: "stage brightness half", exact: true })
            .isEnabled(),
          !!scene.lighting && !scene.offline,
          scene.file,
        );
        await page
          .getByRole("button", { name: "main hall colour mixed", exact: true })
          .waitFor();
        assert.deepEqual(
          await page
            .locator(".stagebox-lights .stagebox-section__title")
            .allTextContents(),
          ["Power", "Stage", "Brightness", "Main hall", "Brightness", "Colour"],
          scene.file,
        );
        assert.equal(
          await page.getByRole("button", { name: "Help", exact: true }).count(),
          0,
          scene.file,
        );
      }
      if (target === "maintenance") {
        for (const label of ["Left", "Right", "Centre", "Both", "Music"])
          assert.equal(
            await page
              .getByRole("button", { name: label, exact: true })
              .isEnabled(),
            true,
            scene.file,
          );
        assert.equal(
          await page
            .getByRole("button", { name: "Stop", exact: true })
            .isEnabled(),
          false,
          scene.file,
        );
      }
      if (target === "mixer") {
        const rows = page.locator(".stagebox-mixer .stagebox-section");
        assert.equal(await rows.count(), 5);
        for (const [i, row] of (await rows.all()).entries()) {
          assert.equal(await row.getByRole("button").count(), i === 0 ? 3 : 2);
          assert.equal(await row.locator('[aria-pressed="true"]').count(), 1);
          assert.equal(
            await row.getByRole("button").first().isEnabled(),
            !!scene.lighting,
          );
        }
        assert.ok(
          await page
            .getByRole("button", { name: "Back", exact: true })
            .isEnabled(),
        );
      }
      const snapshot = await api({});
      assert.equal(
        snapshot.records.some((r) => r.id === "stagebox_exec_system_reboot"),
        false,
        "Restart command executed",
      );
      const filename = `${scene.file}.png`;
      await page.screenshot({
        path: resolve(output, filename),
        animations: "disabled",
        caret: "hide",
        style: ":focus { outline: none !important; }",
      });
      console.log(`Captured ${filename}`);
      if (scene.file === "lighting-scenes-active") {
        // Exercise the demo against the runtime's function list, beyond checking its label.
        await page
          .getByRole("button", { name: "main hall colour mixed", exact: true })
          .click();
        await page.waitForURL("**/dashboard/mixer");
        const selected = await api({});
        const cue = "stagebox hall mixer rainbow random mixed fade fast";
        assert.ok(selected.running[cue], "Mixed preset was not started");
        assert.ok(
          selected.running["stagebox hall brightness full"],
          "Hall brightness was interrupted",
        );
        assert.ok(
          selected.running["stagebox stage brightness half"],
          "Stage brightness was interrupted",
        );
      }
    } finally {
      await context.close();
    }
  }
  writeFileSync(resolve(output, ".nojekyll"), "");
} finally {
  if (browser) await browser.close();
  if (runtime.exitCode === null && runtime.signalCode === null) {
    const stopped = new Promise((resolve) => runtime.once("exit", resolve));
    runtime.kill();
    await stopped;
  }
}
