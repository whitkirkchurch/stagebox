import { spawn } from "node:child_process";
import { chromium } from "playwright-core";
import assert from "node:assert/strict";
const paths = {
  Home: "home",
  Sound: "sound",
  Lighting: "lights",
  "Colour mixer": "mixer",
  Help: "help",
  "PIN entry": "pin",
  Maintenance: "maintenance",
  "System checks": "checks",
  "Restart confirm": "restart-confirm",
  "QLC restart confirm": "qlc-restart-confirm",
  "Lighting unavailable": "unavailable",
  "Wake shield": "wake-shield",
};
let runtime, browser, base, starting;
async function start() {
  if (starting) return starting;
  starting = (async () => {
    runtime = spawn(
      new URL("../../../.venv/bin/python", import.meta.url).pathname,
      [new URL("runtime.py", import.meta.url).pathname],
      { stdio: ["ignore", "pipe", "pipe"] },
    );
    base = await new Promise((resolve, reject) => {
      let output = "",
        errors = "";
      const deadline = setTimeout(
        () => reject(Error(`FastAPI failed to start: ${errors} ${output}`)),
        30000,
      );
      runtime.stderr.on("data", (d) => {
        errors += d;
      });
      runtime.on("exit", (code) => {
        clearTimeout(deadline);
        reject(Error(`FastAPI exited ${code}: ${errors} ${output}`));
      });
      runtime.stdout.on("data", (d) => {
        output += d;
        const match = output.match(/\{"port":(\d+)\}/);
        if (match) {
          clearTimeout(deadline);
          resolve(`http://127.0.0.1:${match[1]}`);
        }
      });
    });
    browser = await chromium.launch({
      executablePath: process.env.CHROME_PATH || "/usr/bin/chromium",
      headless: true,
      args: ["--no-sandbox"],
    });
  })();
  return starting;
}
export async function api(body = {}) {
  await start();
  const response = await fetch(`${base}/__test`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  assert.equal(response.status, 200, await response.clone().text());
  return response.json();
}
export async function open(w, name = "Lighting") {
  await start();
  if (!w.page) {
    w.context = await browser.newContext({
      viewport: w.viewport ?? { width: 720, height: 1280 },
      hasTouch: true,
    });
    await w.context.route("**/*", (route) =>
      new URL(route.request().url()).origin === base
        ? route.continue()
        : route.abort(),
    );
    w.page = await w.context.newPage();
    await w.page.clock.install({ time: new Date() });
    w.cleanup.push(() => w.context.close());
    await api({ reset: true, config: w.cfg });
  }

  assert.ok(paths[name], name);
  await api({
    messages: [
      {
        id: "stagebox_ui_control",
        msg: { payload: { page: name, pages: { show: [name] } } },
      },
    ],
  });
  await w.page.goto(`${base}/dashboard/${paths[name]}`, {
    waitUntil: "domcontentloaded",
  });
  await w.page
    .locator(".stagebox-page, .stagebox-wake-shield-page")
    .first()
    .waitFor();
  await api({
    messages: [
      { id: "stagebox_scene_ui_sync_fn", msg: { topic: "refresh" } },
      { id: "stagebox_qlc_status_watch_fn", msg: {} },
      { id: "stagebox_help_qr_fn", msg: {} },
      { id: "stagebox_ui_status_bar", msg: { topic: "pin-unlock" } },
    ],
  });
  await inject("stagebox_ui_control", {
    payload: { page: name, pages: { show: [name] } },
  });
  await pageIs(w, name);
  await w.page.clock.runFor(1000);
  if (name === "Lighting")
    await w.page.locator(".stagebox-section")
      .filter({has: w.page.getByRole("heading", {name: w.cfg.zones[0].label, exact: true})})
      .getByRole("button", {name: `${w.cfg.zones[0].label} brightness ${w.cfg.zones[0].brightness.find(b => b.id === "full").label}`.toLowerCase(), exact: true})
      .waitFor();
}
export const inject = (id, msg) => api({ messages: [{ id, msg }] });
export async function settled(w) {
  await w.page.clock.runFor(300);
  await w.page.waitForTimeout(150);
  return api();
}
export async function pageIs(w, name) {
  await w.page.waitForURL(`**/dashboard/${paths[name]}`);
}
export async function click(w, label) {
  const button = w.page.getByRole("button", { name: label, exact: true });
  await button.waitFor({ state: "visible" });
  assert.equal(await button.isVisible(), true);
  await button.click();
  await settled(w);
}
export async function digits(w, value) {
  for (const d of value) await click(w, d);
}
export async function noHardware() {
  const data = await api();
  assert.deepEqual(
    data.records.filter((r) =>
      [
        "stagebox_qlc_ws_out",
        "stagebox_power_mqtt",
        "stagebox_exec_system_reboot",
        "stagebox_exec_qlc_restart",
      ].includes(r.id),
    ),
    [],
  );
}
export async function closeBrowser() {
  if (browser) await browser.close();
  if (runtime && runtime.exitCode === null && runtime.signalCode === null) {
    const exited = new Promise((resolve) => runtime.once("exit", resolve));
    runtime.kill();
    await exited;
  }
}
