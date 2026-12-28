import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { spawnSync } from "node:child_process";
import { readFileSync, rmSync } from "node:fs";
import { checkContracts } from "./coverage.mjs";
const cwd = new URL(".", import.meta.url).pathname;
const cucumber = join(dirname(createRequire(import.meta.url).resolve("@cucumber/cucumber/package.json")), "bin/cucumber.js");
const all = checkContracts();
rmSync(new URL("results.json", import.meta.url), { force: true });
const result = spawnSync(
  process.execPath,
  [
    cucumber,
    "--config",
    "cucumber.cjs",
    "--format",
    "progress",
    "--format",
    "json:results.json",
    ...process.argv.slice(2),
  ],
  { cwd, stdio: "inherit" },
);
if (result.error) throw result.error;
if (![0, 1].includes(result.status)) process.exit(result.status ?? 1);
const scenarios = JSON.parse(
  readFileSync(new URL("results.json", import.meta.url)),
)
  .flatMap((f) => f.elements)
  .filter((s) => s.type === "scenario");
if (!scenarios.length) throw new Error("No scenarios ran");
let passed = 0,
  unexpected = 0;
if (!process.argv.slice(2).length && scenarios.length !== all.length) {
  console.error(`Expected ${all.length} cases, got ${scenarios.length}`);
  unexpected++;
}
for (const s of scenarios) {
  const id = s.tags
    .map((t) => t.name.slice(1))
    .find((t) => /^\w+_\d{3}$/.test(t));
  const failures = s.steps.filter((step) => step.result.status === "failed");
  const hookFailures = [...(s.before || []), ...(s.after || [])].filter(
    (h) => h.result.status !== "passed",
  );
  const other = s.steps.filter((step) =>
    ["undefined", "ambiguous", "pending"].includes(step.result.status),
  );
  if (
    failures.length ||
    other.length ||
    hookFailures.length ||
    s.steps.some((step) => step.result.status !== "passed")
  ) {
    unexpected++;
    console.error(`REGRESSION ${id}: ${s.name}`);
  } else passed++;
}
console.log(`${passed} passed; ${unexpected} failed.`);
process.exitCode = unexpected ? 1 : result.status;
