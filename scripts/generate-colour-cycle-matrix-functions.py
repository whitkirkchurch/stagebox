#!/usr/bin/env python3
"""Generate QLC zone functions or patch inventoried Art-Net bulbs."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from stagebox.config import DashboardConfig
from stagebox.cycles import CYCLE_COLOURS
from stagebox.functions import integrity
from stagebox.workspace import generate, generate_functions, patch_artnet_bulbs, read_xml, write_workspace

ROOT = Path(__file__).resolve().parents[1]


def script_colours(source: str) -> str:
    before, start, rest = source.partition("    // BEGIN GENERATED COLOURS\n")
    _, end, after = rest.partition("    // END GENERATED COLOURS\n")
    if not start or not end:
        raise ValueError("Colour script is missing its generated colour markers")
    entries = ",\n".join(f'        {{ key: "{name}", rgb: 0x{colour[1:]} }}' for name, colour in CYCLE_COLOURS.items())
    return before + start + "    var PALETTE = [\n" + entries + "\n    ];\n" + end + after


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, help="Dashboard JSON; defaults to the Ansible starter configuration")
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--patch-bulbs", action="store_true", help="Patch Art-Net bulbs in the supplied workspace")
    parser.add_argument("--dashboard-output", type=Path, help="Override the Pillars dashboard JSON output path")
    parser.add_argument("--inventory-map", type=Path, default=None)
    parser.add_argument("--stagebox-host", default="pi-stagebox", help="Inventory alias of the QLC+ host")
    parser.add_argument("--fixtures", type=Path, default=ROOT / "files/qlcplus/fixtures")
    parser.add_argument("--script", type=Path, default=ROOT / "files/qlcplus/rgbscripts/selectable-colour-cycle.js")
    parser.add_argument("--check", action="store_true", help="Check expected names without writing files")
    args = parser.parse_args()
    if args.config:
        config = DashboardConfig.model_validate_json(args.config.read_text())
    else:
        import yaml

        config = DashboardConfig.model_validate(
            yaml.safe_load((ROOT / "roles/app/defaults/main.yml").read_text())["app_dashboard_config"]
        )
    if args.patch_bulbs:
        if args.workspace is None or args.check:
            parser.error("--patch-bulbs needs an explicit --workspace and writes the patch in place")
        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts/infrastructure-inventory.py"),
                "--list",
                *(["--mapping", str(args.inventory_map)] if args.inventory_map else []),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode:
            parser.exit(1, result.stderr)
        inventory = json.loads(result.stdout)
        bulbs = inventory.get("tasmota", {}).get("hosts", [])
        hosts = inventory["_meta"]["hostvars"]
        if not bulbs or args.stagebox_host not in hosts:
            parser.error("The inventory must contain Tasmota bulbs and the QLC+ host")
        try:
            root = read_xml(args.workspace)
            patch_artnet_bulbs(
                root, {name: hosts[name]["ansible_host"] for name in bulbs}, hosts[args.stagebox_host]["ansible_host"]
            )
            config_data = config.model_dump(exclude_none=True)
            hall = next((zone for zone in config_data["zones"] if zone["id"] == "hall"), None)
            if hall is None or any(item["level"] != 100 for item in hall["brightness"]):
                raise ValueError("Pillars requires a hall template with a single full-brightness preset")
            pillars = {
                **hall,
                "id": "pillars",
                "label": "Pillars",
                "fixtureGroup": "Pillars",
                "requiresLightingPower": False,
            }
            config_data["automaticLightingPower"] = True
            config_data["zones"] = [zone for zone in config_data["zones"] if zone["id"] != "pillars"] + [pillars]
            config = DashboardConfig.model_validate(config_data)
            generate_functions(config, root, args.fixtures)
            dashboard = args.dashboard_output or args.workspace.with_suffix(".dashboard.json")
            if dashboard.resolve() == args.workspace.resolve():
                raise ValueError("The dashboard output and the workspace must be separate files")
            write_workspace(root, args.workspace)
            dashboard.write_text(config.model_dump_json(indent=2, exclude_none=True) + "\n")
        except (OSError, ValueError) as error:
            parser.exit(1, str(error) + "\n")
        print(f"Patched {len(bulbs)} Art-Net bulbs and Pillars functions in {args.workspace}")
        print(f"Wrote matching dashboard configuration to {dashboard}")
        return
    args.workspace = args.workspace or ROOT / "files/qlcplus/demo.qxw"
    try:
        source = args.script.read_text()
        updated = script_colours(source)
        if args.check:
            root = read_xml(args.workspace)
            faults = integrity(config.functions, (node.attrib["Name"] for node in root.findall("Engine/Function")))
            if source != updated:
                faults.append("QLC script colours differ from the shared palette")
            if faults:
                raise ValueError(
                    "\n".join(faults)
                    + "\nRegenerate with: uv run --group dev python scripts/generate-colour-cycle-matrix-functions.py"
                )
            print(f"All {len(config.functions)} expected QLC functions exist exactly once")
        else:
            generate(config, args.workspace, args.fixtures)
            if source != updated:
                args.script.write_text(updated)
            print(f"Generated {len(config.functions)} QLC functions in {args.workspace}")
    except ValueError as error:
        parser.exit(1, str(error) + "\n")


if __name__ == "__main__":
    main()
