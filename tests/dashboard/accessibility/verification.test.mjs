import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { api, check } from "./fixture.mjs";

const execute = promisify(execFile);
async function press(page, name, command, label) {
  const { stdout } = await execute(process.execPath, [
    new URL("../press.mjs", import.meta.url).pathname,
    new URL(page.url()).origin,
    name,
    command,
    ...(label ? [label] : []),
  ], { timeout: 20000 });
  return stdout.trim();
}

check("live verifier discovers and waits for a brightness scene using its accessible name",
  { name: "Lighting" }, async (page) => {
    const scene = await press(page, "lights", "first-scene");
    assert.equal(scene, "stage brightness half");
    await press(page, "lights", "wait", scene);
    const rows = (await press(page, "lights", "list")).split("\n");
    assert.ok(rows.includes(`disabled\t${scene}`));
    assert.ok(rows.includes("enabled\tTurn power on"));
  });

check("live verifier stops both exercise layers while preserving other zones and supplies",
  { name: "Lighting", lighting: true, sound: true }, async (page) => {
    await api({ messages: [{ id: "stagebox_lighting_action_fn", msg: {
      payload: { action: "startScene", scene: "hall-full" },
    } }] });
    const before = await api({});
    const scene = await press(page, "lights", "first-scene");
    await press(page, "lights", "click", scene);
    let data = await api({});
    assert.ok(data.running["stagebox stage brightness half"]);
    assert.ok(data.running["stagebox stage colour white"]);
    assert.equal(await press(page, "lights", "scene-off", scene), "stage");
    data = await api({});
    assert.deepEqual(Object.keys(data.running).sort(), [
      "stagebox hall brightness full", "stagebox hall colour white",
    ]);
    assert.deepEqual(data.power, before.power);
    assert.equal(data.records.slice(before.records.length).filter(r => r.id === "stagebox_power_mqtt").length, 0);
  });
