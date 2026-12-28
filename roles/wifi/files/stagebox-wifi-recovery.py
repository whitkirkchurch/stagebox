#!/usr/bin/env python3
"""One bounded NetworkManager check; systemd serializes invocations and owns state."""

import ipaddress
import json
import math
import os
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

STATE = Path("/run/stagebox-wifi/state.json")


def nmcli(*args: str) -> str:
    return subprocess.run(
        ["nmcli", "--wait", "30", *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=40,
        env={**os.environ, "LC_ALL": "C"},
    ).stdout.strip()


def health(interface: str) -> bool | None:
    """None means unavailable, disabled, unmanaged or already activating: leave it alone."""
    if nmcli("-g", "WIFI", "general") != "enabled":
        return None
    fields = nmcli(
        "-t",
        "--escape",
        "no",
        "-f",
        "GENERAL.TYPE,GENERAL.STATE,GENERAL.NM-MANAGED,IP4.ADDRESS,IP6.ADDRESS",
        "device",
        "show",
        interface,
    ).splitlines()
    values = dict(line.split(":", 1) for line in fields if ":" in line)
    state = int(values["GENERAL.STATE"].partition(" ")[0])
    if values["GENERAL.TYPE"] != "wifi" or values["GENERAL.NM-MANAGED"] != "yes":
        return None
    # NetworkManager states: disconnected (30), activated (100), failed (120).
    if state in (30, 120):
        return False
    if state != 100:
        return None
    for field, value in values.items():
        if value and field.startswith(("IP4.ADDRESS", "IP6.ADDRESS")):
            address = ipaddress.ip_interface(value).ip
            if not (address.is_link_local or address.is_loopback or address.is_unspecified):
                return True
    return False


@dataclass(frozen=True)
class RecoveryState:
    failures: int = 0
    last_attempt: float | None = None


def load_state() -> RecoveryState:
    try:
        record = json.loads(STATE.read_text())
        failures = record["failures"]
        last_attempt = record["last_attempt"]
        if type(failures) is not int or failures < 0:
            raise ValueError("invalid failure count")
        if last_attempt is not None and (type(last_attempt) not in (float, int) or not math.isfinite(last_attempt)):
            raise ValueError("invalid reconnect timestamp")
        return RecoveryState(failures, last_attempt)
    except FileNotFoundError:
        return RecoveryState()
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        print(f"Ignoring invalid WiFi recovery state: {error}", flush=True)
        return RecoveryState()


def save_state(state: RecoveryState) -> None:
    STATE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # systemd runs one check at a time. Replace only after the entire record is closed.
    temporary = STATE.with_suffix(".tmp")
    try:
        temporary.write_text(json.dumps(asdict(state)))
        temporary.replace(STATE)
    finally:
        temporary.unlink(missing_ok=True)


def reconnect(interface: str) -> None:
    print(f"WiFi unhealthy on {interface}; requesting NetworkManager reconnect", flush=True)
    try:
        nmcli("device", "connect", interface)
    except (subprocess.SubprocessError, OSError) as error:
        print(f"WiFi reconnect failed; will retry after cooldown: {error}", flush=True)


def check(interface: str, threshold: int, retry_seconds: int) -> None:
    try:
        healthy = health(interface)
    except (subprocess.SubprocessError, OSError, ValueError, KeyError) as error:
        print(f"WiFi status unavailable: {error}", flush=True)
        return
    if healthy is None:
        return

    previous = load_state()
    if healthy:
        if previous.failures:
            save_state(RecoveryState(0, previous.last_attempt))
            print(f"WiFi recovered on {interface}", flush=True)
        return

    failures = min(previous.failures + 1, threshold)
    now = time.monotonic()
    cooldown_elapsed = previous.last_attempt is None or now - previous.last_attempt >= retry_seconds
    if failures >= threshold and cooldown_elapsed:
        # Record the attempt first so failed and interrupted reconnects also respect cooldown.
        save_state(RecoveryState(failures, now))
        reconnect(interface)
    elif failures != previous.failures:
        save_state(RecoveryState(failures, previous.last_attempt))


if __name__ == "__main__":
    check(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
