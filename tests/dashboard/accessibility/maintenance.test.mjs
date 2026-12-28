import assert from "node:assert/strict";
import { api, check } from "./fixture.mjs";

check(
  "manual QLC restart is confirmed and routed through the monitor helper",
  { name: "Maintenance", qlcRecovery: true },
  async (page) => {
    await page.getByRole("button", { name: "Restart QLC", exact: true }).click();
    await page.waitForURL("**/dashboard/qlc-restart-confirm");
    assert.match(
      await page.locator(".stagebox-reboot-confirm__body").innerText(),
      /only works in live run mode.*DMX output will be checked/s,
    );
    await page.getByRole("button", { name: "Cancel", exact: true }).click();
    await page.waitForURL("**/dashboard/maintenance");
    assert.equal(
      (await api()).records.some((record) => record.id === "stagebox_exec_qlc_restart"),
      false,
    );

    await page.getByRole("button", { name: "Restart QLC", exact: true }).click();
    await page.waitForURL("**/dashboard/qlc-restart-confirm");
    await page.getByRole("button", { name: "Restart QLC", exact: true }).click();
    await page.waitForURL("**/dashboard/checks");
    assert.equal(
      (await api()).records.some((record) => record.id === "stagebox_exec_qlc_restart"),
      true,
    );
  },
);

check(
  "manual QLC restart is hidden without the DMX recovery monitor",
  { name: "Maintenance" },
  async (page) => {
    assert.equal(
      await page.getByRole("button", { name: "Restart QLC", exact: true }).count(),
      0,
    );
  },
);
