import assert from "node:assert/strict";
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const { generateMessages } = require("@cucumber/gherkin");
const { IdGenerator, SourceMediaType } = require("@cucumber/messages");
export function readContracts() {
  const collected = {},
    cases = [];
  for (const file of readdirSync(
    new URL("../../specs/features/", import.meta.url),
  ).filter((f) => f.endsWith(".feature"))) {
    const uri = `../../specs/features/${file}`;
    const messages = generateMessages(
      readFileSync(new URL(uri, import.meta.url), "utf8"),
      uri,
      SourceMediaType.TEXT_X_CUCUMBER_GHERKIN_PLAIN,
      {
        includeGherkinDocument: true,
        includePickles: true,
        newId: IdGenerator.uuid(),
      },
    );
    assert.ok(!messages.some((m) => m.parseError), `${file}: invalid Gherkin`);
    const doc = messages.find((m) => m.gherkinDocument)?.gherkinDocument;
    assert.ok(doc?.feature, file);
    for (const child of doc.feature.children) {
      if (child.background)
        collected[file.slice(0, -8) + "_background"] = {
          feature: file.slice(0, -8),
          steps: child.background.steps.map((s) => s.text),
        };
      if (child.scenario) {
        const s = child.scenario,
          id = s.tags
            .map((t) => t.name.slice(1))
            .find((t) => /^\w+_\d{3}$/.test(t));
        assert.ok(id, `${file}:${s.name} missing stable identity`);
        assert.ok(!collected[id], `duplicate ${id}`);
        const parameters = {};
        for (const example of s.examples) {
          for (const [column, cell] of example.tableHeader.cells.entries())
            parameters[cell.value] = example.tableBody.map(
              (row) => row.cells[column].value,
            );
        }
        collected[id] = {
          feature: file.slice(0, -8),
          steps: s.steps.map((s) => s.text),
          parameters,
        };
      }
    }
    cases.push(...messages.filter((m) => m.pickle).map((m) => m.pickle));
  }
  return { collected, cases };
}
export function checkContracts() {
  const { collected, cases } = readContracts();
  const snapshot = JSON.parse(
    readFileSync(new URL("contracts.json", import.meta.url)),
  );
  for (const [id, c] of Object.entries(collected)) {
    const saved = snapshot[id];
    assert.ok(saved, `${id}: no reviewed contract`);
    if (id.endsWith("_background")) delete saved.parameters;
    assert.deepEqual(
      saved,
      c,
      `${id}: scenario changed; review bindings and regenerate contracts`,
    );
  }
  assert.deepEqual(Object.keys(snapshot).sort(), Object.keys(collected).sort());
  return cases;
}
if (process.argv[1] === new URL(import.meta.url).pathname) {
  if (process.argv.includes("--update")) {
    const { collected } = readContracts();
    writeFileSync(
      new URL("contracts.json", import.meta.url),
      JSON.stringify(collected, null, 2) + "\n",
    );
  } else {
    const cases = checkContracts();
    console.log(`Reviewed contracts: ${cases.length} expanded cases`);
  }
}
