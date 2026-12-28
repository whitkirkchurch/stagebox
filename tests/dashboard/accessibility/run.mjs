import { spawnSync } from "node:child_process";
import { mkdirSync, readdirSync, rmSync } from "node:fs";

const directory = new URL(".", import.meta.url);
const output = new URL("../../../build/accessibility/", import.meta.url);
rmSync(output, { recursive: true, force: true });
mkdirSync(output, { recursive: true });
const result = spawnSync(
  process.execPath,
  [
    "--test",
    "--test-concurrency=2",
    "--test-reporter=spec",
    "--test-reporter-destination=stdout",
    "--test-reporter=junit",
    `--test-reporter-destination=${new URL("results.xml", output).pathname}`,
    ...process.argv.slice(2),
    ...readdirSync(directory)
      .filter((name) => name.endsWith(".test.mjs"))
      .map((name) => new URL(name, directory).pathname),
  ],
  { stdio: "inherit" },
);
if (result.error) throw result.error;
process.exitCode = result.status ?? 1;
