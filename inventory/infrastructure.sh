#!/usr/bin/env bash
# Ansible executes this inventory with the project's Python, regardless of PATH.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
exec "${ROOT}/.venv/bin/python" "${ROOT}/scripts/infrastructure-inventory.py" "$@"
