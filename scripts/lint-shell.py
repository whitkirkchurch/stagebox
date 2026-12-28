#!/usr/bin/env python3
"""shellcheck every shell script in the repo, rendering Jinja templates first.

Templates are rendered with role defaults plus the example inventory, so this
also fails when a template references an undefined variable.

``enclosure/`` is deliberately not scanned (not covered by the integrity checks yet).
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from stagebox_render import REPO, first_host, host_variables, render

SEARCH_DIRS = ("roles", "scripts", "files", "playbooks", "inventory")
SHEBANG_SHELLS = ("sh", "bash")


def is_shell(path: Path) -> bool:
    try:
        first = path.read_text(encoding="utf-8").split("\n", 1)[0]
    except (UnicodeDecodeError, OSError):
        return False
    if not first.startswith("#!"):
        return False
    interpreter = first[2:].split()
    if not interpreter:
        return False
    name = Path(interpreter[0]).name
    if name == "env" and len(interpreter) > 1:
        name = interpreter[1]
    return name in SHEBANG_SHELLS


def shell_sources() -> list[Path]:
    found = []
    for top in SEARCH_DIRS:
        for path in sorted((REPO / top).rglob("*")):
            if path.is_file() and is_shell(path):
                found.append(path)
    return found


def main() -> int:
    shellcheck = shutil.which("shellcheck")
    if not shellcheck:
        print("shellcheck not found (pre-commit installs it via shellcheck-py)", file=sys.stderr)
        return 2

    variables = host_variables(first_host("stagebox"))
    failures = 0
    with tempfile.TemporaryDirectory(prefix="stagebox-shellcheck-") as tmp:
        tmp_root = Path(tmp)
        targets: list[tuple[Path, Path]] = []
        for source in shell_sources():
            rel = source.relative_to(REPO)
            if source.suffix != ".j2":
                targets.append((rel, source))
                continue
            rendered = tmp_root / rel.with_suffix("")
            rendered.parent.mkdir(parents=True, exist_ok=True)
            try:
                rendered.write_text(render(source, variables), encoding="utf-8")
            except Exception as exc:  # noqa: BLE001 - report any templating error per file
                print(f"{rel}: render failed: {exc}", file=sys.stderr)
                failures += 1
                continue
            targets.append((rel, rendered))

        for rel, path in targets:
            result = subprocess.run(
                [shellcheck, "--format=gcc", "--external-sources", str(path)],
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode != 0:
                failures += 1
                for line in (result.stdout + result.stderr).splitlines():
                    print(line.replace(str(path), f"{rel}{' (rendered)' if path != REPO / rel else ''}"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
