#!/usr/bin/env node
// Drive the live dashboard like an operator, for scripts/verify-pi.sh --exercise.
//
//   node press.mjs <base-url> <sound|lights> list
//   node press.mjs <base-url> <sound|lights> click <label>
//   node press.mjs <base-url> <sound|lights> wait <label> [secs]
//   node press.mjs <base-url> lights first-scene [zone-id]
//   node press.mjs <base-url> lights scene-off <scene-accessible-name>
//
// Run `npm ci` at the repository root first. Uses the installed Google Chrome; set CHROME_PATH to the
// executable of another Chromium-based browser.
import { chromium } from 'playwright-core';

const [rawBase, pageName, command, label, secs] = process.argv.slice(2);
if (
  !rawBase ||
  !['sound', 'lights'].includes(pageName) ||
  !['list', 'click', 'wait', 'first-scene', 'scene-off'].includes(command) ||
  (['click', 'wait', 'scene-off'].includes(command) && !label) ||
  (['first-scene', 'scene-off'].includes(command) && pageName !== 'lights')
) {
  console.error(
    'usage: press.mjs <base-url> <sound|lights> list | click <accessible-name> | wait <accessible-name> [seconds] | lights first-scene | lights scene-off <scene-accessible-name>',
  );
  process.exit(2);
}
const base = new URL(rawBase).origin;

// Runs in the page: every button on the selected operator page with its enabled state.
const readButtons = () =>
  [...document.querySelectorAll('.stagebox-page button')].map((b) => ({
    label: b.getAttribute('aria-label') || b.innerText.replace(/\s+/g, ' ').trim(),
    enabled: !b.disabled,
  }));

const browser = await chromium.launch({
  headless: true,
  ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : { channel: 'chrome' }),
});
let code = 0;
try {
  const page = await browser.newPage({ viewport: { width: 720, height: 1280 } });
  await page.goto(`${base}/dashboard/${pageName}`, { waitUntil: 'domcontentloaded' });
  // The page renders controls after loading application state.
  await page.waitForSelector('.stagebox-page button', { timeout: 20000 });

  const click = async (name) => {
    const [response] = await Promise.all([
      page.waitForResponse(r => r.url() === `${base}/api/actions` && r.request().method() === 'POST'),
      page.getByRole('button', { name, exact: true, disabled: false }).first().click({ timeout: 20000 }),
    ]);
    if (!response.ok() || !(await response.json()).accepted) throw Error('Dashboard rejected the action');
  };
  if (['first-scene', 'scene-off'].includes(command)) {
    const response = await page.request.get(`${base}/api/state`);
    if (!response.ok()) throw Error(`Dashboard state: HTTP ${response.status()}`);
    const state = await response.json();
    const brightness = state.lightingSections.filter(s => s.zone && s.id === `${s.zone}-brightness`);
    if (command === 'first-scene') {
      const scene = brightness.filter(s => !label || s.zone === label)
        .flatMap(s => s.buttons).find(b => b.intent.action === 'startScene');
      if (!scene) throw Error('No brightness scene configured');
      console.log(scene.ariaLabel);
    } else {
      const section = brightness.find(s => s.buttons.some(b => b.intent.action === 'startScene' && b.ariaLabel === label));
      const off = section?.buttons.find(b => b.intent.action === 'stopLayer');
      if (!off) throw Error('No zone Off control for the exercise scene');
      await click(off.ariaLabel);
      console.log(section.zone);
    }
  } else if (command === 'list') {
    for (const b of await page.$$eval('.stagebox-page button', readButtons)) {
      console.log(`${b.enabled ? 'enabled' : 'disabled'}\t${b.label}`);
    }
  } else {
    if (command === 'click') {
      await click(label);
    } else await page.getByRole('button', { name: label, exact: true }).first().waitFor({ timeout: Number(secs ?? 30) * 1000 });
  }
} catch (error) {
  console.error(`${command} ${label ?? ''}: ${error.message.split('\n')[0]}`);
  code = 1;
} finally {
  await browser.close();
}
process.exit(code);
