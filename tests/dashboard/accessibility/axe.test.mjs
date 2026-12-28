import assert from "node:assert/strict";
import { mkdirSync, writeFileSync } from "node:fs";
import AxeBuilder from "@axe-core/playwright";
import { check, states, output } from "./fixture.mjs";

for (const scene of states) {
  check(`axe ${scene.file}`, scene, async (page) => {
    const { violations, incomplete } = await new AxeBuilder({ page }).analyze();
    mkdirSync(output, { recursive: true });
    writeFileSync(
      new URL(`axe-${scene.file}.json`, output),
      JSON.stringify({ violations, incomplete }, null, 2),
    );
    assert.deepEqual(
      violations.map(({ id, help, nodes }) => ({
        id,
        help,
        elements: nodes.map(({ target, failureSummary }) => ({
          target,
          failureSummary,
        })),
      })),
      [],
    );
  });
}
