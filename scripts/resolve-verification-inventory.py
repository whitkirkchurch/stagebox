"""Resolve only the inventory values used by the deployed-site verifier."""

import json
import os
import sys

import yaml
from ansible.errors import AnsibleError
from stagebox_render import _trust, render_string


def main() -> None:
    data = json.load(sys.stdin)
    hosts = data["_meta"]["hostvars"]
    try:
        vault = {}
        if sys.argv[1:] == ["--vault-fd"]:
            with os.fdopen(3) as source:
                vault = yaml.safe_load(source) or {}
        if not isinstance(vault, dict):
            raise ValueError
    except (OSError, ValueError, yaml.YAMLError):
        sys.exit("Cannot load verification Vault values.")
    for group, fields in (
        ("stagebox", ("stagebox_kiosk_user", "app_maintenance_pin", "stagebox_updown_ping_url")),
        ("tasmota", ("tasmota_web_password",)),
    ):
        for name in data.get(group, {}).get("hosts", []):
            variables = hosts[name]
            context = _trust({**variables, **vault, "inventory_hostname": name})
            for field in fields:
                if field in variables:
                    try:
                        variables[field] = render_string(variables[field], context)
                    except AnsibleError:
                        sys.exit(f"Cannot resolve {field} for {name}. Supply the site Vault with --vault-file.")
    for variables in hosts.values():
        for field in list(variables):
            if field.startswith("vault_"):
                del variables[field]
    json.dump(data, sys.stdout)


if __name__ == "__main__":
    main()
