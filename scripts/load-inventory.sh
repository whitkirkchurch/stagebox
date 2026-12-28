#!/usr/bin/env bash
# Shared by local helpers; honour ANSIBLE_INVENTORY overrides and work from any directory.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SITE_DIR="${STAGEBOX_SITE_DIR:-${ROOT}}"
INVENTORY="$(ANSIBLE_CONFIG="${ANSIBLE_CONFIG:-${ROOT}/ansible.cfg}" \
  "${ROOT}/.venv/bin/ansible-inventory" --playbook-dir "${SITE_DIR}/inventory" --list)" || exit 1
inventory_value() {
  "${ROOT}/.venv/bin/python" -c '
import json, os, sys
data = json.load(sys.stdin)
hosts = data.get("stagebox", {}).get("hosts", [])
if len(hosts) != 1:
    sys.exit("Expected exactly one host in the stagebox group")
value = data["_meta"]["hostvars"][hosts[0]].get(sys.argv[1], "")
print(os.path.expanduser(value) if sys.argv[1] == "ansible_ssh_private_key_file" else value)
' "$1" <<<"${INVENTORY}"
}
