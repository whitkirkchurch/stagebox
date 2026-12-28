#!/usr/bin/env python3
"""Check that role variables have one owner.

Rules (see AGENTS.md, "Ansible"):

* A variable is defined in at most one role's ``defaults/main.yml``.
* A variable defined in a role's defaults is only read by that role, unless it is defined in
  ``roles/common/defaults`` (the place for settings and names several roles share).

Defaults of every role in a play are visible to all roles, so a cross-role read compiles and runs
fine; this check makes the coupling explicit instead of accidental.
"""

from __future__ import annotations

import re
import sys
from collections import defaultdict
from pathlib import Path

import yaml

ROLES = Path(__file__).resolve().parent.parent / "roles"
SHARED_ROLE = "common"


def defined_variables() -> dict[str, list[str]]:
    owners: dict[str, list[str]] = defaultdict(list)
    for path in sorted(ROLES.glob("*/defaults/main.yml")):
        role = path.parts[-3]
        for name in yaml.safe_load(path.read_text(encoding="utf-8")) or {}:
            owners[name].append(role)
    return owners


def role_sources(role: str) -> list[Path]:
    return [
        path
        for path in sorted((ROLES / role).rglob("*"))
        if path.is_file()
        and "files" not in path.relative_to(ROLES / role).parts
        and path.relative_to(ROLES / role).as_posix() != "defaults/main.yml"
    ]


def main() -> int:
    owners = defined_variables()
    problems: list[str] = []

    for name, roles in owners.items():
        if len(roles) > 1:
            problems.append(f"{name} is defined in several roles' defaults: {', '.join(roles)}")

    private = {name: roles[0] for name, roles in owners.items() if roles[0] != SHARED_ROLE and len(roles) == 1}
    if private:
        pattern = re.compile(r"\b(" + "|".join(re.escape(name) for name in sorted(private)) + r")\b")
        for role_dir in sorted(p for p in ROLES.iterdir() if p.is_dir()):
            role = role_dir.name
            for path in role_sources(role):
                text = path.read_text(encoding="utf-8", errors="ignore")
                for name in sorted(set(pattern.findall(text))):
                    if private[name] != role:
                        problems.append(
                            f"{path.relative_to(ROLES.parent)} reads {name}, owned by role {private[name]}; "
                            f"move it to roles/{SHARED_ROLE}/defaults/main.yml"
                        )

    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
