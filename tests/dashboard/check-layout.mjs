#!/usr/bin/env node
// Browser check that no dashboard panel is clipped, run against a live Stagebox.
//
//   npm ci && npm test --workspace tests/dashboard -- http://<pi>:1880
//
// The kiosk hides scrollbars, so content that overflows a fixed-size box is
// silently cut off. For each page this fails on any element that
// hides or scrolls overflowing content, checks horizontal screen edges, and
// requires regular pages to fit above the status bar without scrolling.
// Maintenance pages may scroll, with every control reachable above the status bar.
// Set STAGEBOX_MAINTENANCE_PIN to include protected pages in this browser session.
// Outage blinds are checked when present. A sleeping local session checks only
// its wake shield; this command never wakes the display or changes hardware.
//
// Uses the installed Google Chrome, so no browser download is needed. Set CHROME_PATH to the
// executable of another Chromium-based browser.
import { chromium } from "playwright-core";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const PUBLIC_PAGES = ["home", "sound", "lights", "help"];
const PROTECTED_PAGES = ["maintenance", "checks", "restart-confirm"];
// The unit always runs on a Raspberry Pi Touch Display 2 in portrait.
const VIEWPORT = { width: 720, height: 1280 };
// Tolerance for sub-pixel rounding in scrollHeight vs clientHeight.
const SLACK_PX = 2;

import {
  allowsPageScrolling,
  findClipped,
  findHorizontalOverflow,
  findOutsideScreenEdges,
  findUnreachableControls,
  findOutsideViewport,
} from "./layout.mjs";

export async function checkDashboardLayout(page, base, { pin } = {}) {
  const result = { checked: [], skipped: [], outages: [], problems: [] };
  if (pin && !/^\d{1,8}$/.test(pin))
    throw Error("STAGEBOX_MAINTENANCE_PIN must contain 1–8 digits");

  async function load(name) {
    const response = await page.goto(`${base}/dashboard/${name}`, {
      waitUntil: "domcontentloaded",
    });
    if (!response?.ok()) throw Error(`${name}: HTTP ${response?.status()}`);
    await page.waitForSelector(
      ".stagebox-page > div:visible, .stagebox-wake-shield-page:visible",
      { timeout: 15000 },
    );
  }

  async function select(intent, expectedPage, path) {
    const response = await page.request.post(`${base}/api/actions`, {
      data: intent,
    });
    if (!response.ok()) throw Error(`${path}: HTTP ${response.status()}`);
    const state = await response.json();
    if (!state.accepted || state.page !== expectedPage)
      throw Error(`${path}: authentication or page selection rejected`);
    await page.waitForURL(`${base}/dashboard/${path}`);
  }

  async function audit(name) {
    await page.evaluate(() => document.fonts.ready);
    // Never count another page as coverage of an inaccessible route.
    if (new URL(page.url()).pathname !== `/dashboard/${name}`) {
      throw Error(`${name}: rendered ${new URL(page.url()).pathname}`);
    }
    for (const check of [
      findClipped,
      findHorizontalOverflow,
      findOutsideScreenEdges,
      allowsPageScrolling(new URL(page.url()).pathname)
        ? findUnreachableControls
        : findOutsideViewport,
    ]) {
      for (const problem of await page.evaluate(check, SLACK_PX))
        result.problems.push(`${name}: ${problem}`);
    }
    result.checked.push(name);
    const blind = page.locator(".stagebox-service-blind");
    if (await blind.count())
      result.outages.push(await blind.getAttribute("aria-label"));
  }

  await load("home");
  const response = await page.request.get(`${base}/api/state`);
  if (!response.ok()) throw Error(`State: HTTP ${response.status()}`);
  if ((await response.json()).page === "Wake shield") {
    await audit("wake-shield");
    result.skipped.push(
      "public and maintenance pages (display asleep in this session)",
    );
    return result;
  }

  try {
    for (const name of PUBLIC_PAGES) {
      if (name !== "home") await load(name);
      await audit(name);
    }
    await select({ action: "openPin" }, "PIN entry", "pin");
    await audit("pin");
    if (pin) {
      for (const digit of pin)
        await select({ action: "pinDigit", digit }, "PIN entry", "pin");
      await select({ action: "pinSubmit" }, "Maintenance", "maintenance");
      await audit("maintenance");
      await select({ action: "showChecks" }, "System checks", "checks");
      await audit("checks");
      await select({ action: "maintenance" }, "Maintenance", "maintenance");
      await select(
        { action: "restartConfirm" },
        "Restart confirm",
        "restart-confirm",
      );
      await audit("restart-confirm");
    } else {
      result.skipped.push(
        `${PROTECTED_PAGES.join(", ")} (set STAGEBOX_MAINTENANCE_PIN)`,
      );
    }
    result.skipped.push("wake-shield (not active in this session)");
    if (!result.outages.length)
      result.skipped.push("unavailable views (no service outage observed)");
    return result;
  } finally {
    // Clear the draft PIN and revoke this checker's Maintenance authorization.
    await page.request
      .post(`${base}/api/actions`, { data: { action: "home" } })
      .catch(() => undefined);
  }
}

async function main() {
  const base = (
    process.argv[2] ??
    process.env.STAGEBOX_URL ??
    "http://127.0.0.1:1880"
  ).replace(/\/$/, "");
  const browser = await chromium.launch({
    headless: true,
    ...(process.env.CHROME_PATH
      ? { executablePath: process.env.CHROME_PATH }
      : { channel: "chrome" }),
  });
  try {
    const page = await browser.newPage({ viewport: VIEWPORT, hasTouch: true });
    const result = await checkDashboardLayout(page, base, {
      pin: process.env.STAGEBOX_MAINTENANCE_PIN,
    });
    for (const skipped of result.skipped)
      console.log(`not checked: ${skipped}`);
    if (result.problems.length) {
      console.error(result.problems.join("\n"));
      process.exitCode = 1;
    } else {
      console.log(
        `dashboard layout ok: ${result.checked.length} pages at ${VIEWPORT.width}x${VIEWPORT.height}: ${result.checked.join(", ")}`,
      );
      if (result.outages.length)
        console.log(`outage views checked: ${result.outages.join(", ")}`);
    }
  } finally {
    await browser.close();
  }
}

if (
  process.argv[1] &&
  resolve(process.argv[1]) === fileURLToPath(import.meta.url)
)
  await main().catch((error) => {
    console.error(error.message);
    process.exitCode = 1;
  });
