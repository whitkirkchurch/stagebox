#!/usr/bin/env python3
"""Generate zone functions, or check their presence without changing the workspace."""

import argparse
from pathlib import Path

from stagebox.config import DashboardConfig
from stagebox.cycles import CYCLE_COLOURS
from stagebox.functions import integrity
from stagebox.workspace import generate, read_xml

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
    parser.add_argument("--workspace", type=Path, default=ROOT / "files/qlcplus/demo.qxw")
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
