#!/usr/bin/env bash
# Pull or push the live QLC+ workspace between the Pi and files/qlcplus/wcc.qxw.
# To record the Pi's current workspace in git, use propose-qlc-workspace.sh instead.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=scripts/load-inventory.sh
source "${ROOT}/scripts/load-inventory.sh"
KEY="$(inventory_value ansible_ssh_private_key_file)"
KEY="${KEY:-${HOME}/.ssh/stagebox_pi_ed25519}"
LOCAL="${SITE_DIR}/files/qlcplus/wcc.qxw"
LOCAL_FIXTURES="${SITE_DIR}/files/qlcplus/fixtures"
REMOTE_USER="$(inventory_value ansible_user)"
REMOTE_HOST="$(inventory_value ansible_host)"
SSH_TARGET="${REMOTE_USER}@${REMOTE_HOST}"

# Pi-side locations (qlcplus_workspace_path, qlcplus_fixtures_user_dir) are resolved the way the
# role does: vars.yml over the role defaults, with plain "{{ name }}" references substituted, so
# overriding stagebox_qlc_service_user, stagebox_kiosk_user or the workspace file name is honoured. An
# empty value means the role does not use that location, and any other template cannot be resolved.
resolve_var() {
  local name="$1" python="${ROOT}/.venv/bin/python"
  [[ -x "${python}" ]] || {
    echo "Missing ${python} (see docs/ansible.md to create the venv)" >&2
    return 1
  }
  "${python}" - "${ROOT}" "${name}" 3<<<"${INVENTORY}" <<'PY'
import json
import os
import re
import sys

import yaml

root, name = sys.argv[1:3]
merged = {}
for path in (
    f"{root}/roles/common/defaults/main.yml",
    f"{root}/roles/qlcplus/defaults/main.yml",
):
    with open(path, encoding="utf-8") as handle:
        merged.update(yaml.safe_load(handle) or {})

data = json.load(os.fdopen(3))
pi = data["stagebox"]["hosts"][0]
merged.update(data["_meta"]["hostvars"][pi])

reference = re.compile(r"\{\{\s*(\w+)\s*\}\}")
value = merged.get(name)
for _ in range(10):
    if not isinstance(value, str) or not reference.search(value):
        break
    value = reference.sub(lambda m: str(merged.get(m.group(1), m.group(0))), value)
if not value:
    sys.exit(f"{name} is empty, so there is nothing to sync")
if "{{" in str(value):
    sys.exit(f"{name} could not be resolved from vars.yml and the role defaults: {value}")
print(value)
PY
}

# Single-quote a value for the remote shell, which may not be bash.
sq() {
  local q="'"
  printf "'%s'" "${1//$q/$q\\$q$q}"
}

usage() {
  cat >&2 <<EOF
Usage: $(basename "$0") pull [FILE]
       $(basename "$0") push
       $(basename "$0") pull-fixtures [DIR]

  pull           Copy workspace from Pi → FILE (default ${LOCAL})
  push           Copy ${LOCAL} to the workspace path on the Pi (then restart QLC if needed)
  pull-fixtures  Copy the Pi's custom fixture definitions (*.qxf) → DIR (default ${LOCAL_FIXTURES}),
                 removing any definition in DIR that is no longer on the Pi
EOF
  exit 2
}

cmd="${1:-}"
case "${cmd}" in
  pull)
    dest="${2:-${LOCAL}}"
    remote_path="$(resolve_var qlcplus_workspace_path)"
    mkdir -p "$(dirname "${dest}")"
    scp -i "${KEY}" -o BatchMode=yes "${SSH_TARGET}:${remote_path}" "${dest}"
    echo "Saved to ${dest}"
    ;;
  push)
    [[ -f "${LOCAL}" ]] || {
      echo "Missing ${LOCAL} — edit locally or pull first" >&2
      exit 1
    }
    remote_path="$(resolve_var qlcplus_workspace_path)"
    scp -i "${KEY}" -o BatchMode=yes "${LOCAL}" "${SSH_TARGET}:${remote_path}"
    echo "Uploaded to ${remote_path}"
    echo "On the Pi: stagebox-mode qlc run  (or program) to reload the workspace."
    ;;
  pull-fixtures)
    dest="${2:-${LOCAL_FIXTURES}}"
    remote_dir="$(resolve_var qlcplus_fixtures_user_dir)"
    # List and download into a staging directory first, so any failure leaves DIR untouched.
    listing="$(ssh -i "${KEY}" -o BatchMode=yes "${SSH_TARGET}" "find $(sq "${remote_dir}") -maxdepth 1 -type f -name '*.qxf'" | sort)"
    staging="$(mktemp -d)"
    trap 'rm -rf "${staging}"' EXIT
    while IFS= read -r file; do
      [[ -n "${file}" ]] || continue
      scp -q -i "${KEY}" -o BatchMode=yes "${SSH_TARGET}:${file}" "${staging}/"
    done <<<"${listing}"
    mkdir -p "${dest}"
    find "${dest}" -maxdepth 1 -name '*.qxf' -delete
    find "${staging}" -maxdepth 1 -name '*.qxf' -exec mv {} "${dest}/" \;
    echo "Saved $(find "${dest}" -maxdepth 1 -name '*.qxf' | wc -l | tr -d ' ') fixture definition(s) to ${dest}"
    ;;
  *) usage ;;
esac
