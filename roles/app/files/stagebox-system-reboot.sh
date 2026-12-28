#!/usr/bin/env bash
# Reboot the host (invoked via sudo from Stagebox maintenance UI).
set -euo pipefail
exec /usr/bin/systemctl reboot
