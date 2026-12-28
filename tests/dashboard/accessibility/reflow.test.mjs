import assert from "node:assert/strict";
import { check, states, settled } from "./fixture.mjs";
import {
  findClipped,
  findHorizontalOverflow,
  findOutsideScreenEdges,
  findUnreachableControls,
  lastControlClearOfStatusBar,
} from "../layout.mjs";

for (const [width, textSize] of [
  [320, 100],
  [720, 200],
]) {
  for (const scene of states.filter((s) => s.name !== "Wake shield")) {
    check(
      `reflow ${scene.file} ${width}px ${textSize}% text`,
      scene,
      async (page, w) => {
        await page.addStyleTag({
          content: `html { font-size: ${textSize}%; }`,
        });
        await settled(w);
        assert.deepEqual(await page.evaluate(findClipped, 2), []);
        assert.deepEqual(await page.evaluate(findHorizontalOverflow, 2), []);
        assert.deepEqual(await page.evaluate(findOutsideScreenEdges, 2), []);
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth + 2,
          ),
          "Page needs horizontal scrolling",
        );
        if (await page.locator(".stagebox-page button").count())
          assert.equal(await page.evaluate(lastControlClearOfStatusBar), null);
        assert.deepEqual(await page.evaluate(findUnreachableControls, 2), []);
      },
      { width, height: 1280 },
    );
  }
}
