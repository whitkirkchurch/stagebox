// The acceptance runtime records hardware commands; these checks never use a Pi.
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync } from "node:fs";
import { after, test } from "node:test";
import { configureLightingScene } from "../../acceptance/fixtures/lighting_scene.mjs";
import {
  api,
  open,
  settled,
  closeBrowser,
} from "../../acceptance/fixtures/browser.mjs";

export { api, settled };
export const controls = (page) =>
  page.getByRole("button").or(page.getByRole("link"));
export const output = new URL("../../../build/accessibility/", import.meta.url);
const read = (path) => JSON.parse(readFileSync(new URL(path, import.meta.url)));
const demo = read("../../acceptance/screenshots/demo.json");
const config = JSON.parse(
  execFileSync(new URL("../../../.venv/bin/python", import.meta.url).pathname, [
    new URL("../../acceptance/fixtures/dashboard_config.py", import.meta.url)
      .pathname,
    "--demo-help",
  ]),
);
export const states = [
  ...read("../../acceptance/screenshots/cases.json"),
  { file: "help", name: "Help" },
  { file: "restart", name: "Restart confirm" },
  { file: "unavailable", name: "Lighting unavailable", disconnected: true },
  { file: "disconnected", name: "Lighting", disconnected: true },
  { file: "unreachable", name: "Lighting", lighting: true, offline: true },
  { file: "starting", name: "Sound", starting: true },
  { file: "sound-unreachable", name: "Sound", offline: true },
  {
    file: "sound-audio-failed",
    name: "Sound",
    sound: true,
    healthFailed: true,
  },
  { file: "wake", name: "Wake shield" },
  { file: "status-holding", name: "Home", holding: true },
  { file: "connection-lost", name: "Home", connectionLost: true },
  { file: "audio-playing", name: "Maintenance", playing: true },
  { file: "audio-unconfigured", name: "Maintenance", noAudio: true },
  { file: "maintenance-qlc-restart", name: "Maintenance", qlcRecovery: true },
  { file: "checks-good", name: "System checks" },
  { file: "checks-bad", name: "System checks", healthFailed: true },
  { file: "home-health-failures", name: "Home", healthFailed: true },
];
after(closeBrowser);

export function check(name, scene, run, viewport) {
  test(name, { timeout: 30000 }, async (t) => {
    const w = { cfg: structuredClone(config), cleanup: [], viewport };
    // Keep existing manual-power scenarios alongside the default automatic layout.
    if (!scene.automaticPower && !scene.pillars) w.cfg.automaticLightingPower = false;
    if (scene.pillars) {
      const hall = w.cfg.zones.find((zone) => zone.id === "hall");
      w.cfg.zones.push({
        ...structuredClone(hall),
        id: "pillars",
        label: "Pillars",
        fixtureGroup: "Pillars",
        requiresLightingPower: false,
      });
    }
    t.after(async () => {
      for (const close of w.cleanup.reverse()) await close();
    });
    try {
      const site = structuredClone(demo.site);
      if (scene.noAudio) delete site.audio;
      if (scene.qlcRecovery)
        site.qlc_dmx_recovery_script = "/usr/local/bin/stagebox-qlc-dmx-recovery.py";
      await api({ globals: { stageboxSite: site } });
      await open(w, scene.name);
      w.page.setDefaultTimeout(5000);
      w.page.setDefaultNavigationTimeout(5000);
      const power = (actual) => ({
        desired: actual,
        actual,
        reachable: !scene.offline,
        pending: false,
        session: "accessibility",
        sequence: 1,
        lastSeen: Date.now(),
        lastSeenElapsed: 0,
      });
      await api({
        health: {
          audio: !scene.healthFailed,
          internet: !scene.healthFailed,
          ...(scene.qlcRecovery ? { dmx: true } : {}),
        },
        globals: {
          stageboxQlcConnected: !scene.disconnected,
          stageboxMqttConnected: !scene.offline,
          stageboxPower: {
            lighting: power(!!scene.lighting),
            rack: power(!!scene.sound || !!scene.starting),
            speakers: power(!!scene.sound),
          },
          stageboxPowerGroups: {
            audio: {
              desired: !!scene.sound || !!scene.starting,
              phase: scene.starting ? "switching" : "settled",
            },
          },
          qlcRunningScenes: scene.active
            ? {
                "stagebox stage brightness full": true,
                "stagebox hall colour white": true,
              }
            : {},
        },
      });
      await configureLightingScene(api, scene);
      await settled(w);
      if (scene.pairing) {
        await api({ bluetooth: { setup: true, on: true } });
        await settled(w);
        await w.page.getByRole("button", { name: "Connect device", exact: true }).click();
        await w.page.getByRole("dialog", { name: "Pairing mode" }).waitFor();
      }
      if (scene.holding) {
        // The gesture timing is covered by acceptance tests; audit its painted state.
        await w.page
          .locator(".stagebox-status-bar")
          .evaluate((el) => el.classList.add("stagebox-status-bar--holding"));
      }
      if (scene.playing) {
        await w.page.getByRole("button", { name: "Left", exact: true }).click();
        await settled(w);
      }
      if (scene.connectionLost) {
        await w.context.route("**/api/events", (route) => route.abort());
        await w.page.reload({ waitUntil: "domcontentloaded" });
        await w.page.waitForFunction(() =>
          document
            .querySelector("#connection-status")
            .textContent.includes("Connection lost"),
        );
      }
      await w.page.evaluate(() => document.fonts.ready);
      await run(w.page, w);
    } catch (error) {
      mkdirSync(output, { recursive: true });
      if (w.page)
        await w.page.screenshot({
          path: new URL(`${name.replace(/[^\w-]/g, "-")}.png`, output).pathname,
          fullPage: true,
          style: ":focus { outline: none !important; }",
        });
      throw error;
    }
  });
}
