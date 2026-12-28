#!/usr/bin/env python3
"""Simulate external commands, not stagebox policy. Never touch host services or devices."""

import fcntl
import json
import os
import subprocess
import sys
from pathlib import Path

root = Path(os.environ["STAGEBOX_TEST_ROOT"])
name = Path(sys.argv[0]).name
args = sys.argv[1:]
control = json.loads((root / "control.json").read_text())
with (root / "calls.jsonl").open("a") as log:
    log.write(json.dumps([name, *args]) + "\n")
units_path = root / "units.json"
units = json.loads(units_path.read_text())
if name == "flock":
    # macOS lacks util-linux flock. Lock the shell's inherited open-file
    # description, as BSD flock does, so the parent retains it after we exit.
    descriptor = args[1:] if args[:1] == ["--exclusive"] else args
    if len(descriptor) != 1 or not descriptor[0].isdigit():
        raise RuntimeError(f"Unsupported flock invocation: {args!r}")
    fcntl.flock(int(descriptor[0]), fcntl.LOCK_EX)
    sys.exit(0)
if name == "systemctl":
    operation = next((a for a in args if a in ["cat", "is-active", "start", "stop", "restart"]), None)
    unit = args[-1]
    if operation == "is-active":
        sys.exit(0 if units.get(unit, False) else 1)
    if operation in ["start", "stop", "restart"]:
        units[unit] = operation != "stop"
        units_path.write_text(json.dumps(units))
    sys.exit(0)
if name == "pgrep":
    pattern = args[-1]
    found = (
        control.get("browser", True)
        if pattern == "chromium"
        else units.get("stagebox-boot-guard.service", False)
        if "boot-guard" in pattern
        else units.get("stagebox-vnc-virtual.service", False)
    )
    if found:
        print("12345")
    sys.exit(0 if found else 1)
if name == "curl":
    if any("/dashboard/" in a for a in args):
        control["dashboardChecks"] = control.get("dashboardChecks", 0) + 1
        (root / "control.json").write_text(json.dumps(control))
        sys.exit(0 if control["dashboardChecks"] >= control.get("dashboardReadyAfter", 1) else 22)
    health = any("/stagebox/health" in a for a in args)
    if not health and control.get("pingFails", False):
        sys.exit(22)
    # The HTTP boundary now represents the unified report, including the kiosk.
    mode = root / "run/user" / str(os.getuid()) / "stagebox-screen/mode"
    failures = []
    if not control.get("controller", True):
        failures.append("QLC connection unavailable")
    if (
        not control.get("browser", True)
        or not units.get("stagebox-kiosk.service", False)
        or (mode.exists() and mode.read_text().strip() == "desktop")
    ):
        failures.append("Kiosk unavailable")
    if health and "--write-out" in args:
        print(json.dumps({"ok": not failures, "failures": failures}))
        print("503" if failures else "200")
        sys.exit(0)
    sys.exit(0 if not health or not failures else 22)
if name == "date":
    print(control.get("now", 1000))
    sys.exit(0)
if name == "sleep":
    control["now"] = control.get("now", 1000) + int(float(args[0]))
    control["sleeps"] = control.get("sleeps", 0) + 1
    (root / "control.json").write_text(json.dumps(control))
    sys.exit(99 if control.get("maxSleeps") and control["sleeps"] >= control["maxSleeps"] else 0)
if name == "swayidle":
    index = args.index("timeout")
    if control.get("idleElapsed", 0) >= int(args[index + 1]):
        subprocess.run(["bash", "-c", args[index + 2]], check=True)
    sys.exit(0)
if name == "sudo":
    raise RuntimeError("Unexpected sudo: fixture must render the current user")
sys.exit(0)
