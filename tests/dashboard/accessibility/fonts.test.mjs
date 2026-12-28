import assert from "node:assert/strict";
import { check } from "./fixture.mjs";

check(
  "local fonts load and are used for dashboard text",
  { name: "Home" },
  async (page) => {
    // Registering a family alone is insufficient: failed downloads can silently fall back.
    await page.evaluate(async () => {
      const fonts = [...document.fonts].filter(
        (font) => font.family === "Lato",
      );
      if (!fonts.length) throw Error("No local Lato faces registered");
      for (const font of fonts) {
        try {
          await font.load();
        } catch (cause) {
          throw Error(`Lato ${font.weight} failed to load`, { cause });
        }
      }
    });
    const cdp = await page.context().newCDPSession(page);
    try {
      await cdp.send("DOM.enable");
      await cdp.send("CSS.enable");
      const { root } = await cdp.send("DOM.getDocument");
      for (const selector of ["h1", "button", "#connection-status"]) {
        const { nodeId } = await cdp.send("DOM.querySelector", {
          nodeId: root.nodeId,
          selector,
        });
        const { fonts } = await cdp.send("CSS.getPlatformFontsForNode", {
          nodeId,
        });
        assert.ok(
          fonts.length &&
            fonts.every(
              (font) => font.isCustomFont && font.familyName.startsWith("Lato"),
            ),
          `${selector} is using fallback fonts: ${JSON.stringify(fonts)}`,
        );
      }
    } finally {
      await cdp.detach();
    }
  },
);
