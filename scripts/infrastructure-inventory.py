"""Expose infrastructure addresses under stable Stagebox device identities."""

import argparse
import ipaddress
import json
import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def inventory(source, mapping):
    # Read only host intent, never infrastructure group_vars or its Vault.
    hosts = yaml.safe_load(source.read_text())["all"]["hosts"]
    groups = yaml.safe_load(mapping.read_text())
    result = {"_meta": {"hostvars": {}}}
    for group, members in groups.items():
        result[group] = {"hosts": list(members)}
        for alias, identity in members.items():
            address = str(ipaddress.IPv4Address(hosts[identity]["ip"]))
            if alias in result["_meta"]["hostvars"]:
                raise ValueError("Repeated Stagebox device identity")
            result["_meta"]["hostvars"][alias] = {"ansible_host": address}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--list", action="store_true")
    mode.add_argument("--host")
    parser.add_argument("--mapping", type=Path, default=None)
    args = parser.parse_args()
    source = Path(
        os.environ.get(
            "STAGEBOX_INFRASTRUCTURE_INVENTORY",
            ROOT.parent / "infrastructure/inventory/hosts.yml",
        )
    ).expanduser()
    try:
        site = Path(os.environ.get("STAGEBOX_SITE_DIR", ROOT))
        data = inventory(source, args.mapping or site / "inventory/infrastructure-map.yml")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, yaml.YAMLError):
        # Parser diagnostics can contain confidential source text.
        parser.exit(1, "Cannot load infrastructure host inventory; check its path, host IDs and IPv4 addresses.\n")
    print(json.dumps(data if args.list else data["_meta"]["hostvars"].get(args.host, {})))


if __name__ == "__main__":
    main()
