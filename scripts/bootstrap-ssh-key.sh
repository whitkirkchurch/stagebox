#!/usr/bin/env bash
# Install ~/.ssh/stagebox_pi_ed25519 on the Pi (password prompted once).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=scripts/load-inventory.sh
source "${ROOT}/scripts/load-inventory.sh"
KEY="$(inventory_value ansible_ssh_private_key_file)"
KEY="${KEY:-${HOME}/.ssh/stagebox_pi_ed25519}"
PUB="${KEY}.pub"

if [[ ! -f "$PUB" ]]; then
  echo "Missing ${PUB}. Generate with:"
  echo "  ssh-keygen -t ed25519 -f ${KEY} -C \"stagebox ansible\" -N \"\""
  exit 1
fi

HOST="$(inventory_value ansible_host)"
USER="$(inventory_value ansible_user)"

echo "Copying key to ${USER}@${HOST} ..."
ssh-copy-id -i "$PUB" -o IdentitiesOnly=yes "${USER}@${HOST}"

echo "Testing key login ..."
ssh -i "${KEY}" -o BatchMode=yes -o IdentitiesOnly=yes "${USER}@${HOST}" 'echo SSH key login OK'

echo "Done. Ansible will use ${KEY} via the selected Ansible inventory."
