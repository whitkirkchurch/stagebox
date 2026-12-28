"""Render role templates with the example inventory (no Pi, no gitignored files).

Shared by lint and doc-generation scripts. Variable precedence, lowest first:
role defaults (all roles), example group_vars, example host vars, then stub facts.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import init_plugin_loader
from ansible.template import Templar, trust_as_template

init_plugin_loader()

REPO = Path(__file__).resolve().parent.parent
INVENTORY_EXAMPLE = REPO / "inventory" / "hosts.yml.example"
GROUP_VARS_DIR = REPO / "inventory" / "group_vars"

# Facts normally gathered or set at runtime.
STUB_FACTS: dict[str, Any] = {
    "common_kiosk_uid": "1000",
    "ansible_facts": {},
}


def _trust(value: Any) -> Any:
    """Mark strings as templates so nested ``{{ }}`` in variable values resolve, as in a play."""
    if isinstance(value, str):
        return trust_as_template(value)
    if isinstance(value, dict):
        return {key: _trust(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_trust(item) for item in value]
    return value


def _load_yaml(path: Path) -> Any:
    with path.open(encoding="utf-8") as handle:
        return _trust(yaml.safe_load(handle) or {})


def _walk_groups(name: str, node: dict, groups: dict[str, list[str]], hostvars: dict[str, dict]) -> list[str]:
    """Return hosts under ``name``; fill ``groups`` and ``hostvars`` from a YAML inventory node."""
    hosts: list[str] = []
    for host, host_vars in (node.get("hosts") or {}).items():
        hosts.append(host)
        hostvars.setdefault(host, {}).update(host_vars or {})
    for child, child_node in (node.get("children") or {}).items():
        hosts.extend(_walk_groups(child, child_node or {}, groups, hostvars))
    groups[name] = sorted(set(groups.get(name, []) + hosts))
    return hosts


def _example_group_vars(group: str) -> dict:
    merged: dict = {}
    flat = GROUP_VARS_DIR / f"{group}.yml.example"
    if flat.is_file():
        merged.update(_load_yaml(flat))
    nested = GROUP_VARS_DIR / group
    if nested.is_dir():
        for path in sorted(nested.glob("*.example")):
            merged.update(_load_yaml(path))
    return merged


def role_defaults() -> dict:
    merged: dict = {}
    for path in sorted(REPO.glob("roles/*/defaults/main.yml")):
        merged.update(_load_yaml(path))
    return merged


def example_inventory() -> tuple[dict[str, list[str]], dict[str, dict]]:
    """Groups and per-host variables (group_vars merged in) from the example inventory."""
    groups: dict[str, list[str]] = {}
    raw_hostvars: dict[str, dict] = {}
    inventory = _load_yaml(INVENTORY_EXAMPLE)
    _walk_groups("all", inventory.get("all") or {}, groups, raw_hostvars)
    groups.setdefault("ungrouped", [])

    hostvars: dict[str, dict] = {}
    for host, own in raw_hostvars.items():
        merged = dict(_example_group_vars("all"))
        for group in sorted(groups):
            if group != "all" and host in groups[group]:
                merged.update(_example_group_vars(group))
        merged.update(own)
        merged["inventory_hostname"] = host
        merged["group_names"] = sorted(g for g in groups if g != "all" and host in groups[g])
        hostvars[host] = merged
    return groups, hostvars


def host_variables(host: str) -> dict:
    groups, hostvars = example_inventory()
    if host not in hostvars:
        raise KeyError(f"{host} is not in {INVENTORY_EXAMPLE.relative_to(REPO)}")
    variables = role_defaults()
    variables.update(hostvars[host])
    variables.update(STUB_FACTS)
    variables.update(
        {
            "groups": groups,
            "hostvars": hostvars,
            "playbook_dir": str(REPO / "playbooks"),
        }
    )
    return variables


def first_host(group: str) -> str:
    groups, _ = example_inventory()
    if not groups.get(group):
        raise KeyError(f"group {group!r} has no hosts in {INVENTORY_EXAMPLE.relative_to(REPO)}")
    return groups[group][0]


def render_string(text: str, variables: dict) -> str:
    """Resolve ``{{ }}`` in a string (a task ``dest``, say) against ``variables``."""
    return Templar(loader=DataLoader(), variables=variables).template(trust_as_template(text))


def render(template: Path, variables: dict) -> str:
    """Render a role template the way ansible.builtin.template does (search path = its templates dir)."""
    templar = Templar(loader=DataLoader(), variables=variables).copy_with_new_env(
        searchpath=[os.fspath(template.parent)],
    )
    source = template.read_text(encoding="utf-8")
    return templar.template(trust_as_template(source))
