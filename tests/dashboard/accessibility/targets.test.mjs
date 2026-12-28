import assert from "node:assert/strict";
import { check, states, controls } from "./fixture.mjs";

// Stagebox's target policy is 44px, above WCAG AA's 24px minimum.
// The small, pointer-only maintenance footer is an intentional exception.
for (const width of [320, 720]) {
  for (const scene of states) {
    check(
      `targets ${scene.file} ${width}px`,
      scene,
      async (page) => {
        for (const control of await controls(page).all()) {
          if (await control.isDisabled()) continue;
          const box = await control.boundingBox();
          assert.ok(
            box && box.width >= 44 && box.height >= 44,
            `${await control.textContent()}: ${JSON.stringify(box)}; needs 44×44px`,
          );
        }
      },
      { width, height: 1280 },
    );
  }
}
