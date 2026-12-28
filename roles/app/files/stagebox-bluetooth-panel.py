#!/usr/bin/python3
"""Disable only the competing Bluetooth widget in the kiosk user's Wayland panel."""

import argparse
import configparser
import json
import re
from pathlib import Path


def settings(config: Path, defaults: Path) -> dict[tuple[str, str], str]:
    if not defaults.is_file():
        raise ValueError("The packaged wf-panel-pi defaults are missing")
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.read([defaults, config])
    if not parser.has_option("panel", "widgets_right"):
        raise ValueError("The packaged panel widget defaults are incomplete")
    return {
        (section, key): parser.get(section, key)
        for section in ("panel", "dock")
        for key in ("widgets_left", "widgets_right")
        if parser.has_option(section, key)
    }


def disable(config: Path, defaults: Path) -> bool:
    replacements = {
        pair: " ".join(widget for widget in value.split() if widget != "bluetooth")
        for pair, value in settings(config, defaults).items()
        if "bluetooth" in value.split()
    }
    if not replacements:
        return False
    lines = config.read_text().splitlines(keepends=True) if config.exists() else []
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    for (section, key), value in replacements.items():
        start = entry = None
        current_section = None
        # ConfigParser(strict=False) uses the last key, including repeated sections.
        for index, line in enumerate(lines):
            header = re.match(r"\s*\[([^]]+)\]", line)
            if header:
                current_section = header[1]
                if current_section == section:
                    start = index
            elif current_section == section and re.match(rf"\s*{key}\s*=", line, re.IGNORECASE):
                entry = index
        if start is None:
            lines.extend(["\n" if lines else "", f"[{section}]\n", f"{key}={value}\n"])
            continue
        if entry is None:
            lines.insert(start + 1, f"{key}={value}\n")
        else:
            prefix = lines[entry].split("=", 1)[0]
            lines[entry] = f"{prefix}={value}\n"
    config.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    config.write_text("".join(lines))
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--defaults", type=Path, default=Path("/etc/xdg/wf-panel-pi/wf-panel-pi.ini"))
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        disabled = all("bluetooth" not in value.split() for value in settings(args.config, args.defaults).values())
        print(json.dumps({"disabled": disabled}))
        raise SystemExit(0 if disabled else 1)
    print(json.dumps({"changed": disable(args.config, args.defaults)}))
