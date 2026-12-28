#!/usr/bin/env bash
# JSON host facts for the maintenance dashboard (stdout only).
set -euo pipefail

uptime_text=""
if command -v uptime >/dev/null 2>&1; then
  uptime_text="$(uptime -p 2>/dev/null | sed 's/^up //' | sed 's/,  /, /g' || true)"
fi
if [[ -z "${uptime_text}" && -r /proc/uptime ]]; then
  secs="$(awk '{print int($1)}' /proc/uptime)"
  days=$((secs / 86400))
  hrs=$(((secs % 86400) / 3600))
  mins=$(((secs % 3600) / 60))
  if ((days > 0)); then
    uptime_text="${days} day(s), ${hrs} hour(s)"
  elif ((hrs > 0)); then
    uptime_text="${hrs} hour(s), ${mins} minute(s)"
  else
    uptime_text="${mins} minute(s)"
  fi
fi
[[ -n "${uptime_text}" ]] || uptime_text="unknown"

ip=""
if command -v ip >/dev/null 2>&1; then
  ip="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i = 1; i <= NF; i++) if ($i == "src") { print $(i + 1); exit }}' || true)"
fi
if [[ -z "${ip}" ]]; then
  ip="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
fi
[[ -n "${ip}" ]] || ip="unknown"

UPTIME="${uptime_text}" IP="${ip}" exec /usr/bin/python3 -c 'import json, os; print(json.dumps({"uptime": os.environ["UPTIME"], "ip": os.environ["IP"]}))'
