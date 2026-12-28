import {
  mkdtempSync,
  readFileSync,
  writeFileSync,
  mkdirSync,
  existsSync,
  rmSync,
  symlinkSync,
  copyFileSync,
  chmodSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { execFileSync, spawnSync } from "node:child_process";
import net from "node:net";
import { assert } from "../support.mjs";
const repo = new URL("../../../", import.meta.url).pathname;
export class System {
  constructor(w, variables = {}) {
    this.root = mkdtempSync(join(tmpdir(), "stagebox-system-"));
    w.cleanup.push(() => rmSync(this.root, { recursive: true, force: true }));
    this.variables = variables;
    this.render();
    this.runtime = join(this.root, "run/user", String(process.getuid()));
    mkdirSync(this.runtime, { recursive: true });
    mkdirSync(join(this.root, "home"), { recursive: true });
    mkdirSync(join(this.root, "fake"));
    copyFileSync(
      new URL("command.py", import.meta.url),
      join(this.root, "fake/command.py"),
    );
    chmodSync(join(this.root, "fake/command.py"), 0o755);
    for (const name of [
      "systemctl",
      "sudo",
      "pgrep",
      "pkill",
      "curl",
      "logger",
      "sleep",
      "date",
      "swayidle",
      "wlopm",
      "vcgencmd",
      "xdpyinfo",
      "nohup",
    ])
      symlinkSync("command.py", join(this.root, "fake", name));
    // Prefer the host's flock; macOS falls back to the descriptor-only adapter.
    const flock = spawnSync("bash", ["-c", "command -v flock"], {
      encoding: "utf8",
    });
    symlinkSync(
      flock.status === 0 ? flock.stdout.trim() : "command.py",
      join(this.root, "fake/flock"),
    );
    this.control = { browser: true, controller: true, now: 1000 };
    this.units = {
      "stagebox-kiosk.service": true,
      "stagebox-boot-guard.service": false,
      "qlcplus5.service": true,
      "stagebox-vnc-virtual.service": false,
    };
    this.save();
    this.env = {
      ...process.env,
      PATH: `${this.root}/fake:${process.env.PATH}`,
      STAGEBOX_TEST_ROOT: this.root,
    };
    this.socket = net.createServer();
    this.socket.listen(join(this.runtime, "wayland-0"));
    w.cleanup.push(() => new Promise((resolve) => this.socket.close(resolve)));
  }
  render() {
    this.paths = JSON.parse(
      execFileSync(
        join(repo, ".venv/bin/python"),
        [
          new URL("render.py", import.meta.url).pathname,
          this.root,
          JSON.stringify(this.variables),
        ],
        {
          env: {
            ...process.env,
            ANSIBLE_LOCAL_TEMP: join(this.root, "ansible"),
          },
          encoding: "utf8",
        },
      ),
    );
    this.vars = JSON.parse(readFileSync(join(this.root, "variables.json")));
  }
  save() {
    writeFileSync(
      join(this.root, "control.json"),
      JSON.stringify(this.control),
    );
    writeFileSync(join(this.root, "units.json"), JSON.stringify(this.units));
  }
  update(patch) {
    this.control = {
      ...JSON.parse(readFileSync(join(this.root, "control.json"))),
      ...patch,
    };
    this.save();
  }
  read(relative) {
    return existsSync(join(this.runtime, relative))
      ? readFileSync(join(this.runtime, relative), "utf8")
      : null;
  }
  file(relative, content = "") {
    const p = join(this.runtime, relative);
    mkdirSync(join(p, ".."), { recursive: true });
    writeFileSync(p, content);
  }
  calls() {
    const p = join(this.root, "calls.jsonl");
    return existsSync(p)
      ? readFileSync(p, "utf8")
          .trim()
          .split("\n")
          .filter(Boolean)
          .map(JSON.parse)
      : [];
  }
  clear() {
    writeFileSync(join(this.root, "calls.jsonl"), "");
  }
  run(script, ...args) {
    try {
      this.output = execFileSync("bash", [this.paths[script], ...args], {
        env: this.env,
        encoding: "utf8",
        // Several real shell/Python processes run per simulated watch tick.
        // Keep a finite host deadline without changing the appliance's clock.
        timeout: 20000,
        stdio: ["ignore", "pipe", "pipe"],
      });
      this.code = 0;
    } catch (e) {
      if (e.code === "ETIMEDOUT") throw e;
      this.output = `${e.stdout || ""}${e.stderr || ""}`;
      this.code = e.status;
    }
    this.control = JSON.parse(readFileSync(join(this.root, "control.json")));
    this.units = JSON.parse(readFileSync(join(this.root, "units.json")));
    return this.code;
  }
  watch(count = 1) {
    this.update({ maxSleeps: count, sleeps: 0 });
    assert.equal(this.run("watch"), 99);
    this.update({ maxSleeps: null, sleeps: 0 });
  }
  configureMonitoring() {
    return JSON.parse(
      execFileSync(
        join(repo, ".venv/bin/python"),
        [new URL("monitoring-config.py", import.meta.url).pathname, this.root],
        { env: this.env, encoding: "utf8", timeout: 25000 },
      ),
    );
  }
  mode() {
    return this.read("stagebox-screen/mode")?.trim() || "dashboard";
  }
  guardMode() {
    return this.read("stagebox-kiosk/guard-state")?.match(/mode=(\w+)/)?.[1];
  }
}
export const system = (w, variables = {}) => {
  w.system = new System(w, variables);
  return w.system;
};
