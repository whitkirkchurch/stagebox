#!/usr/bin/env bash
# Shakedown of a deployed stagebox: checks the services, deployed files, Stagebox, QLC+, the
# Shelly plug and the kiosk over SSH, and prints PASS/FAIL per check.
#
# Hosts come from the selected Ansible inventory; private application settings come from
# local group_vars/host_vars (via ansible-inventory), so nothing is hard-coded.
#
#   verify-pi.sh                     read-only checks; safe on a live unit
#   verify-pi.sh --exercise          also drives the unit through its code paths: QLC+ run/program,
#                                    screen dashboard/desktop, blanking, and the Shelly plug (the
#                                    dashboard Power and scene buttons, an unreachable plug, the
#                                    heartbeat re-asserting the desired state, and the plug fail-safe
#                                    when Stagebox stops). The lights go off and the touchscreen blanks
#                                    for a while, so do not run it during a show. It ends on "qlc run"
#                                    + "screen dashboard" with the exercised zones off. Manual
#                                    power sites restore the relay's starting state. Automatic
#                                    sites finish idle and read back Pillars PWM output.
#   verify-pi.sh --exercise --quick  as --exercise, without the plug waits of several minutes (the
#                                    heartbeat and fail-safe checks)
#
# The plug exercise presses the real dashboard buttons in headless Chrome (tests/dashboard, run
# `npm ci` at the repository root first), asks QLC+ directly what is running, and reads fresh confirmed state over MQTT.
# Single-quoted $(...) below is deliberately expanded by the shell on the Pi, not here.
# shellcheck disable=SC2016
set -uo pipefail

EXERCISE=false
QUICK=false
DEVICE=""
VAULT_FILE=""
for arg in "$@"; do
  case "${arg}" in
    --exercise) EXERCISE=true ;;
    --quick) QUICK=true ;;
    --device=*) DEVICE="${arg#--device=}" ;;
    --vault-file=*) VAULT_FILE="${arg#--vault-file=}" ;;
    *)
      echo "usage: $(basename "$0") [--exercise [--quick]] [--device=name] [--vault-file=path]" >&2
      exit 2
      ;;
  esac
done
if [[ "${QUICK}" == true && "${EXERCISE}" != true ]]; then
  echo "--quick only applies with --exercise" >&2
  exit 2
fi

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="${ROOT}/.venv/bin/python"
for tool in "${ROOT}/.venv/bin/ansible-inventory" "${PYTHON}"; do
  [[ -x "${tool}" ]] || {
    echo "Missing ${tool} (see docs/ansible.md to create the venv)" >&2
    exit 1
  }
done

# shellcheck source=scripts/load-inventory.sh
source "${ROOT}/scripts/load-inventory.sh"
if [[ -n "${VAULT_FILE}" ]]; then
  # ansible-inventory redacts Vault values in its JSON output.
  VAULT_VALUES="$("${ROOT}/.venv/bin/ansible-vault" view "${VAULT_FILE}")" || exit 1
fi
INVENTORY="$("${PYTHON}" "${ROOT}/scripts/resolve-verification-inventory.py" --vault-fd \
  3< <(printf '%s' "${VAULT_VALUES:-}") < <(printf '%s' "${INVENTORY}"))" || exit 1
unset VAULT_VALUES

# Print one value from the inventory: the first host of the stagebox and shelly groups and the
# variables the checks need. Prints nothing when the value is not set. Shelly settings fall back
# to the role defaults, which ansible-inventory does not list.
inv() {
  "${PYTHON}" -c '
import json
import ipaddress
import os
import re
import shlex
import sys

import yaml

data = json.load(sys.stdin)
hostvars = data["_meta"]["hostvars"]
with open(os.path.join(sys.argv[2], "roles/common/defaults/main.yml")) as defaults:
    common_defaults = yaml.safe_load(defaults)
with open(os.path.join(sys.argv[2], "src/stagebox/defaults.json")) as defaults:
    device_defaults = json.load(defaults)



def first(group):
    hosts = data.get(group, {}).get("hosts", [])
    return hosts[0] if hosts else None


pi = first("stagebox")
plugs = data.get("shelly", {}).get("hosts", [])
power_groups = hostvars.get(pi, {}).get("stagebox_power_groups", [])
if not isinstance(power_groups, list):
    raise SystemExit("Power groups must be a list")
member_names = []
group_names = []
for group in power_groups:
    if (not isinstance(group, dict) or not isinstance(group.get("name"), str) or
            not re.fullmatch(r"[a-zA-Z0-9_-]+", group["name"])):
        raise SystemExit("Invalid power group name")
    if group["name"] in plugs or group["name"] in group_names:
        raise SystemExit("Power group names must be unique")
    label = group.get("label")
    if not isinstance(label, str) or not label.strip() or re.search(r"[\x00-\x1f\x7f]", label):
        raise SystemExit("Invalid power group label")
    members = group.get("members")
    if not isinstance(members, list) or len(members) < 2:
        raise SystemExit("Power groups need at least two members")
    if type(group.get("delay_ms")) is not int or group["delay_ms"] <= 0:
        raise SystemExit("Invalid power group delay")
    for name in members:
        if not isinstance(name, str) or name not in plugs or name in member_names:
            raise SystemExit("Power group members must be distinct managed devices")
        if hostvars[name].get("stagebox_power_lighting", device_defaults["lighting"]) is not False:
            raise SystemExit("Power group members must be independent loads")
        member_names.append(name)
    settings = [tuple(hostvars[name].get(key, hostvars.get(pi, {}).get(key, fallback))
                      for key, fallback in (("stagebox_shelly_heartbeat_expect_ms", device_defaults["heartbeatMs"]),
                                            ("stagebox_shelly_heartbeat_miss_limit", common_defaults["stagebox_shelly_heartbeat_miss_limit"]))) for name in members]
    if any(value != settings[0] for value in settings):
        raise SystemExit("Grouped heartbeat and watchdog settings must match")
    group_names.append(group["name"])
selected_group = next((g for g in power_groups if sys.argv[3] == g["name"] or sys.argv[3] in g["members"]), None)
plug = selected_group["members"][0] if selected_group else sys.argv[3] or first("shelly")
controls = [name for name in plugs if name not in member_names] + group_names
if (plug and not re.fullmatch(r"[a-zA-Z0-9_-]+", plug)) or any(
    not re.fullmatch(r"[a-zA-Z0-9_-]+", name) for name in plugs
):
    raise SystemExit("Shelly device names must use letters, numbers, underscores or hyphens")
if plug and plug not in plugs:
    raise SystemExit("--device must name a host in the shelly group")

# Addresses and ports enter remote shell commands. Validate the original strings, never trim/coerce bad input.
private_networks = [ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
for name in plugs:
    raw_address = hostvars[name].get("ansible_host", "")
    if not isinstance(raw_address, str):
        raise SystemExit("Every Shelly ansible_host must be a private IPv4 address")
    try:
        address = ipaddress.IPv4Address(raw_address)
    except (ipaddress.AddressValueError, ValueError):
        raise SystemExit("Every Shelly ansible_host must be a private IPv4 address")
    if not any(address in network for network in private_networks):
        raise SystemExit("Every Shelly ansible_host must be a private IPv4 address")
    label = hostvars[name].get("stagebox_power_label", name)
    if not isinstance(label, str) or not label or re.search(r"[\x00-\x1f\x7f]", label):
        raise SystemExit("Shelly labels must be nonempty single-line text without control characters")
    if not isinstance(hostvars[name].get("stagebox_power_lighting", device_defaults["lighting"]), bool):
        raise SystemExit("Every Shelly stagebox_power_lighting value must be a boolean")
port = hostvars.get(pi, {}).get("stagebox_mqtt_port", common_defaults["stagebox_mqtt_port"])
if plugs and (not re.fullmatch(r"[0-9]+", str(port)) or not 1 <= int(port) <= 65535):
    raise SystemExit("MQTT port must be an integer from 1 to 65535")


def lighting_control(name):
    return name not in group_names and hostvars[name].get("stagebox_power_lighting", device_defaults["lighting"])


def power_prefix(name):
    if sum(lighting_control(peer) == lighting_control(name) for peer in controls) == 1:
        return ""
    # Match browser JavaScript whitespace normalization; ASCII controls were rejected above.
    whitespace = r"[ \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+"
    group = next((g for g in power_groups if g["name"] == name), None)
    label = group["label"] if group else hostvars[name].get("stagebox_power_label", name)
    return re.sub(whitespace, " ", label + ": ").lstrip(" ")


what = sys.argv[1]
if what == "host" and pi:
    print(hostvars[pi]["ansible_host"])
elif what == "user" and pi:
    print(hostvars[pi].get("ansible_user", ""))
elif what == "panel_config" and pi:
    variables = hostvars[pi]
    user = variables.get("stagebox_kiosk_user", "{{ ansible_user }}")
    if user == "{{ ansible_user }}":
        user = variables["ansible_user"]
    home = variables.get("stagebox_kiosk_home", common_defaults["stagebox_kiosk_home"])
    home = home.replace("{{ stagebox_kiosk_user }}", user)
    print(shlex.quote(os.path.join(home, ".config/wf-panel-pi/wf-panel-pi.ini")))
elif what == "key" and pi:
    print(os.path.expanduser(hostvars[pi].get("ansible_ssh_private_key_file", "")))
elif what == "monitoring_enabled" and pi:
    print(str(bool(hostvars[pi].get("stagebox_updown_ping_url", "").strip())).lower())
elif what == "plug" and plug:
    print(hostvars[plug]["ansible_host"])
elif what == "switch_name" and plug:
    print(hostvars[plug].get("stagebox_shelly_switch_name", hostvars[plug].get("stagebox_power_label", plug)).strip())
elif what == "switch_id" and plug:
    with open(os.path.join(sys.argv[2], "roles/shelly/defaults/main.yml")) as defaults:
        print(hostvars[plug].get("stagebox_shelly_switch_id", yaml.safe_load(defaults)["stagebox_shelly_switch_id"]))
elif what == "device" and plug:
    print(selected_group["name"] if selected_group else plug)
elif what == "devices":
    print(" ".join(plugs))
elif what == "tasmota_passwords":
    print(json.dumps({name: hostvars[name].get("tasmota_web_password") for name in data.get("tasmota", {}).get("hosts", [])}))
elif what == "tasmota_targets":
    print(json.dumps({name: hostvars[name]["ansible_host"] for name in data.get("tasmota", {}).get("hosts", [])}))
elif what == "device_count":
    print(len(controls))
elif what == "label" and plug:
    print(power_prefix(selected_group["name"] if selected_group else plug))
elif what == "lighting" and plug:
    print(str(hostvars[plug].get("stagebox_power_lighting", device_defaults["lighting"])).lower())
elif what == "other_devices":
    for name in controls:
        if name != (selected_group["name"] if selected_group else plug):
            lighting = str(lighting_control(name)).lower()
            print(name + "\t" + lighting + "\t" + power_prefix(name))
elif what == "group":
    if selected_group:
        print(json.dumps(selected_group))
elif what == "groups":
    print(json.dumps(power_groups))
elif what == "group_devices":
    with open(os.path.join(sys.argv[2], "roles/shelly/defaults/main.yml")) as defaults:
        script_name = yaml.safe_load(defaults)["stagebox_shelly_script_name"]
    print(json.dumps({name: {"address": hostvars[name]["ansible_host"],
                            "script": hostvars[name].get("stagebox_shelly_script_name", script_name)}
                      for name in member_names}))
elif what == "port":
    print(port)
elif what in ("app_dir", "config_dir", "app_port", "qlc_port", "audio_enabled", "audio_user", "bluetooth_enabled", "wifi_enabled") and pi:
    role, variable = {
        "app_dir": ("app", "app_install_dir"),
        "config_dir": ("common", "app_config_dir"),
        "app_port": ("common", "stagebox_app_port"),
        "qlc_port": ("common", "stagebox_qlc_port"),
        "audio_enabled": ("app", "app_audio_enabled"),
        "bluetooth_enabled": ("app", "app_bluetooth_enabled"),
        "audio_user": ("app", "app_user"),
        "wifi_enabled": ("wifi", "wifi_enabled"),
    }[what]
    with open(os.path.join(sys.argv[2], "roles", role, "defaults/main.yml")) as defaults:
        role_defaults = yaml.safe_load(defaults)
        value = hostvars[pi].get(variable, role_defaults[variable])
        if what == "bluetooth_enabled" and value == "{{ app_audio_enabled }}":
            value = hostvars[pi].get("app_audio_enabled", role_defaults["app_audio_enabled"])
    if what in ("audio_enabled", "bluetooth_enabled", "wifi_enabled"):
        if not isinstance(value, bool):
            raise SystemExit(f"{variable} must be a boolean")
        print(str(value).lower())
    elif what == "audio_user":
        if not isinstance(value, str) or not re.fullmatch(r"[a-z_][a-z0-9_-]*", value):
            raise SystemExit("app_user must be a valid service account name")
        print(value)
    else:
        print(value)
elif what == "pin" and pi:
    print(hostvars[pi].get("app_maintenance_pin", ""))
elif what == "bulbs":
    bulbs = data.get("tasmota", {}).get("hosts", [])
    if any(not re.fullmatch(r"[a-zA-Z0-9_-]{1,20}", name) for name in bulbs):
        raise SystemExit("Invalid Tasmota inventory name")
    for name in bulbs:
        print(name)
elif what == "bulb":
    bulb = hostvars[sys.argv[4]]
    print(json.dumps({"name": sys.argv[4], "address": bulb["ansible_host"], "password": bulb["tasmota_web_password"]}))
elif what in ("script", "button_mode", "switch_id") and plug:
    variable = {
        "script": "stagebox_shelly_script_name",
        "button_mode": "stagebox_shelly_button_mode",
        "switch_id": "stagebox_shelly_switch_id",
    }[what]
    value = hostvars[plug].get(variable)
    if value is None or (what == "script" and not value):
        with open(os.path.join(sys.argv[2], "roles/shelly/defaults/main.yml")) as defaults:
            value = yaml.safe_load(defaults)[variable]
    print(value)
' "$1" "${ROOT}" "${DEVICE}" "${2:-}" <<<"${INVENTORY}"
}

# Validate the selection, peers and inventory fields before constructing any remote command.
inv devices >/dev/null || exit 2

PI="$(inv host)"
PI_USER="$(inv user)"
KEY="$(inv key)"
PLUG="$(inv plug)"
DEVICE="$(inv device)"
POWER_PREFIX="$(inv label)"
POWER_LIGHTING="$(inv lighting)"
MQTT_PORT="$(inv port)"
QLC_PORT="$(inv qlc_port)"
APP_PORT="$(inv app_port)"
CONFIG_DIR="$(inv config_dir)"
APP_DIR="$(inv app_dir)"
PIN="$(inv pin)"
SCRIPT_NAME="$(inv script)"
BUTTON_MODE="$(inv button_mode)"
PLUG_SWITCH_ID="$(inv switch_id)"
[[ -n "${PI}" ]] || {
  echo "No host in the stagebox group of the selected inventory" >&2
  exit 1
}

SSH=(ssh -o BatchMode=yes -o ConnectTimeout=8)
[[ -n "${KEY}" ]] && SSH+=(-o IdentitiesOnly=yes -i "${KEY}")
SSH+=(-- "${PI_USER:+${PI_USER}@}${PI}")

pass=0
fail=0
ok() {
  echo "PASS  $1"
  pass=$((pass + 1))
}
bad() {
  echo "FAIL  $1${2:+  -- $2}"
  fail=$((fail + 1))
}
check() {
  local name="$1" out status=0
  shift
  out="$("$@" 2>&1)" || status=$?
  if ((status == 0)); then
    ok "${name}"
    return 0
  fi
  # Last two non-empty lines of output; a silent failure still says why it failed.
  out="$(grep -v '^[[:space:]]*$' <<<"${out}" | tail -n 2 | tr '\n' ' ' || true)"
  bad "${name}" "${out:-command exited with status ${status}}"
  return 1
}
remote() { "${SSH[@]}" "$@"; }
plug_rpc() { curl -fsS -m 5 -X POST "http://${PLUG}/rpc" -d "{\"id\":1,\"method\":\"$1\"}"; }
plug_switch_name_matches() {
  plug_rpc Shelly.GetConfig | "${PYTHON}" -c '
import json
import sys

config = json.load(sys.stdin)["result"]
actual = config["switch:" + sys.argv[1]]["name"]
assert actual == sys.argv[2], (actual, sys.argv[2])
' "$(inv switch_id)" "$(inv switch_name)"
}
plug_script_running() {
  plug_rpc Script.List | "${PYTHON}" -c '
import json
import sys

scripts = json.load(sys.stdin)["result"]["scripts"]
assert any(s["name"] == sys.argv[1] and s["running"] for s in scripts), scripts
' "${SCRIPT_NAME}"
}

plug_button_mode_matches() {
  plug_rpc Shelly.GetConfig | "${PYTHON}" -c '
import json
import sys

config = json.load(sys.stdin)["result"]
channel = "switch:" + str(int(sys.argv[1]))
modes = [
    component.get("controls", {}).get(channel, {}).get("in_mode")
    for name, component in config.items()
    if name.startswith("plug") and name.endswith("_ui")
]
assert modes == [sys.argv[2]], f"expected button mode {sys.argv[2]}, got {modes}"
' "${PLUG_SWITCH_ID}" "${BUTTON_MODE}"
}

# Poll every 2s until the command succeeds; fail after the given number of seconds.
wait_for() {
  local seconds="$1"
  local deadline=$((SECONDS + seconds))
  shift
  until "$@" >/dev/null 2>&1; do
    if ((SECONDS >= deadline)); then
      echo "timed out after ${seconds}s waiting for: $*" >&2
      return 1
    fi
    sleep 2
  done
}

NODE_DEPS="${ROOT}/node_modules/playwright-core"
is_power_button_label() {
  case "$1" in
    "Turn power on" | "Turn power off" | "Unreachable" | "Unknown" | \
      "Powering on" | "Powering off") return 0 ;;
    *) return 1 ;;
  esac
}
dashboard() {
  local action="$1" label="${2:-}" page="${3:-lights}"
  if is_power_button_label "${label}"; then label="${POWER_PREFIX}${label}"; fi
  if [[ -n "${label}" ]]; then
    node "${ROOT}/tests/dashboard/press.mjs" "http://${PI}:${APP_PORT}" "${page}" "${action}" "${label}"
  else
    node "${ROOT}/tests/dashboard/press.mjs" "http://${PI}:${APP_PORT}" "${page}" "${action}"
  fi
}
power_page() { [[ "${POWER_LIGHTING}" == true ]] && echo lights || echo sound; }
# button_is <enabled|disabled> <label>: whether the dashboard shows that button in that state.
# Consume all rows: grep -q can close the pipe early and fail its producer under pipefail.
button_is() {
  local label="$2" page="${3:-lights}"
  if is_power_button_label "${label}"; then label="${POWER_PREFIX}${label}"; fi
  dashboard list "" "${page}" | grep -Fx "$(printf '%s\t%s' "$1" "${label}")" >/dev/null
}
# Select the first configured scene from the Lighting page, independent of power-control count.
first_scene() { dashboard first-scene "" lights; }

plug_call() { curl -fsS -m 5 -X POST "http://${PLUG}/rpc" -d "$1"; }
plug_output() {
  remote "sudo -n ${APP_DIR}/venv/bin/python -m stagebox.probe ${CONFIG_DIR}/site.json power '${DEVICE}'"
}
plug_is() { [[ "$(plug_output)" == "$1" ]]; }
# Independent relay probe for service outages; HTTP remains diagnostics only.
plug_is_rpc() {
  local output
  output="$(plug_call "{\"id\":1,\"method\":\"Switch.GetStatus\",\"params\":{\"id\":${SWITCH_ID}}}" | "${PYTHON}" -c 'import json,sys; print(str(json.load(sys.stdin)["result"]["output"]).lower())')" || return 1
  [[ "${output}" == "$1" ]]
}
# Switch the plug directly, behind Stagebox's back.
plug_set() { plug_call "{\"id\":1,\"method\":\"Switch.Set\",\"params\":{\"id\":${SWITCH_ID},\"on\":$1}}"; }

# Prints the heartbeat script's settings as read from the plug: switch id, beat ms, miss limit.
plug_script_settings() {
  "${PYTHON}" - "${PLUG}" "${SCRIPT_NAME}" <<'EOF'
import json
import re
import sys
import urllib.request


def rpc(method, params=None):
    body = json.dumps({"id": 1, "method": method, "params": params or {}}).encode()
    with urllib.request.urlopen(f"http://{sys.argv[1]}/rpc", body, timeout=5) as response:
        return json.load(response)["result"]


script_id = next(s["id"] for s in rpc("Script.List")["scripts"] if s["name"] == sys.argv[2])
code = ""
while True:
    chunk = rpc("Script.GetCode", {"id": script_id, "offset": len(code)})
    code += chunk["data"]
    if not chunk.get("left"):
        break
print(*(re.search(rf"let {name} = (\d+);", code).group(1) for name in ("SWITCH_ID", "BEAT_MS", "MISS_LIMIT")))
EOF
}

# Prints the names of the functions QLC+ reports as running, asked over its own web socket.
qlc_running() {
  remote "sudo -n ${APP_DIR}/venv/bin/python -m stagebox.probe ${CONFIG_DIR}/site.json running"
}
# A failed probe is a failure either way, never "nothing running".
qlc_any_running() {
  local out
  out="$(qlc_running)" || return 1
  [[ -n "${out}" ]]
}
qlc_none_running() {
  local out
  out="$(qlc_running)" || return 1
  [[ -z "${out}" ]]
}

# Refuse the device's MQTT connection to the Pi, so Stagebox sees it as unreachable.
PLUG_BLOCK="INPUT -s ${PLUG:-0.0.0.0} -p tcp --dport ${MQTT_PORT} -j REJECT --reject-with tcp-reset"
PLUG_BLOCKED=false
APP_STOPPED=false
BROKER_STOPPED=false
block_plug() { remote "sudo -n iptables -I ${PLUG_BLOCK}"; }
unblock_plug() { remote "sudo -n iptables -C ${PLUG_BLOCK} && sudo -n iptables -D ${PLUG_BLOCK}"; }
# Set while the exercise has QLC+ in programming mode or the screen on the desktop.
QLC_PROGRAM=false
SCREEN_DESKTOP=false
# Set from the moment the plug exercise records the plug's starting state until it is restored.
PLUG_EXERCISING=false
AUTOMATIC_EXERCISING=false
STAGE_SCENE=""
HALL_SCENE=""
PILLARS_SCENE=""
OTHER_RESTORE_NAMES=()
OTHER_RESTORE_PREFIXES=()
OTHER_RESTORE_OUTPUTS=()
OTHER_RESTORE_PAGES=()
power_settled() { button_is enabled "Turn power on" "$(power_page)" || button_is enabled "Turn power off" "$(power_page)"; }
# Whatever happens, do not leave the Pi cut off from the plug, Stagebox stopped, QLC+ in programming
# mode, the kiosk hidden, the exercised zone running or the plug in the state the exercise left it in.
cleanup() {
  [[ "${PLUG_BLOCKED}" == true ]] && unblock_plug >/dev/null 2>&1
  [[ "${BROKER_STOPPED}" == true ]] && remote "sudo -n systemctl start mosquitto" >/dev/null 2>&1
  [[ "${APP_STOPPED}" == true ]] && remote "sudo -n systemctl start stagebox" >/dev/null 2>&1
  [[ "${QLC_PROGRAM}" == true ]] && remote "${BIN}/stagebox-mode qlc run" >/dev/null 2>&1
  [[ "${SCREEN_DESKTOP}" == true ]] && remote "${BIN}/stagebox-mode screen dashboard" >/dev/null 2>&1
  if [[ "${AUTOMATIC_EXERCISING}" == true ]]; then
    stop_automatic_zones >/dev/null 2>&1 || echo "Could not turn every exercised zone off during cleanup." >&2
  fi
  if [[ "${PLUG_EXERCISING}" == true ]]; then
    PLUG_EXERCISING=false
    # The plug is switched through Stagebox, so wait for it and for the dashboard to settle first.
    # Powering off stops any scene QLC+ is still running.
    if wait_for 120 remote "curl -fsS -m 5 -o /dev/null http://127.0.0.1:${APP_PORT}/stagebox/health" &&
      wait_for 90 power_settled; then
      if qlc_any_running; then
        if [[ "${POWER_LIGHTING}" == true ]]; then
          power_off_via_button >/dev/null 2>&1
        else
          stop_scene_via_button >/dev/null 2>&1
        fi
      fi
      restore_plug >/dev/null 2>&1
    fi
  fi
  restore_other_supplies >/dev/null 2>&1
  return 0
}
trap cleanup EXIT
trap 'exit 130' INT TERM

# Operator actions on the dashboard, each waiting for the plug and the button to follow.
power_on_via_button() {
  dashboard click "Turn power on" "$(power_page)" && wait_for 30 plug_is true && wait_for 30 button_is enabled "Turn power off" "$(power_page)"
}
power_off_via_button() {
  dashboard click "Turn power off" "$(power_page)" && wait_for 30 plug_is false && wait_for 30 button_is enabled "Turn power on" "$(power_page)"
}
start_scene_via_button() {
  dashboard click "${SCENE}" lights && wait_for 20 qlc_any_running
}
qlc_zone_none_running() {
  local output
  output="$(qlc_running)" || return 1
  "${PYTHON}" -c 'import sys; assert not any(name.casefold().startswith("stagebox " + sys.argv[1] + " ") for name in sys.stdin.read().splitlines())' "$1" <<<"${output}"
}
stop_scene_via_button() {
  local zone
  [[ -n "${SCENE:-}" ]] || return 1
  zone="$(dashboard scene-off "${SCENE}" lights)" || return 1
  [[ -n "${zone}" ]] && wait_for 20 qlc_zone_none_running "${zone}"
}

start_zone() { dashboard click "$1" lights; }
stop_zone() { dashboard scene-off "$1" lights; }
stop_automatic_zones() {
  local scene result=0
  for scene in "${STAGE_SCENE}" "${HALL_SCENE}" "${PILLARS_SCENE}"; do
    [[ -z "${scene}" ]] || stop_zone "${scene}" || result=1
  done
  return "${result}"
}
qlc_zone_running() {
  qlc_running | grep -i "^Stagebox $1 brightness " >/dev/null
}
prepare_bulb_probe() {
  BULB_TARGETS="$(inv tasmota_targets)" || return 1
  if [[ "${BULB_TARGETS}" == '{}' ]]; then
    echo "Pillars is configured but there are no bulbs in the tasmota inventory group."
    return 1
  fi
  BULB_PASSWORDS="$(inv tasmota_passwords)" || return 1
}
bulbs_show() {
  "${PYTHON}" "${ROOT}/scripts/probe-tasmota-pwm.py" "${BULB_TARGETS}" "$1" <<<"${BULB_PASSWORDS}"
}
settle_bulbs() {
  wait_for 20 bulbs_show "$1" && return 0
  bulbs_show "$1"
}
automatic_lighting_exercise() {
  local stopped_at remaining
  STAGE_SCENE="$(dashboard first-scene stage lights)" || return 1
  HALL_SCENE="$(dashboard first-scene hall lights)" || return 1
  if [[ "${PILLARS_CONFIGURED}" == true ]]; then
    PILLARS_SCENE="$(dashboard first-scene pillars lights)" || return 1
    if [[ "${QUICK}" != true ]]; then
      prepare_bulb_probe || return 1
      ok "load inventory and credentials for each Pillars bulb"
    fi
  else
    echo "SKIP  Pillars hardware checks (Pillars is absent from the deployed dashboard)"
  fi
  AUTOMATIC_EXERCISING=true
  if [[ "${QUICK}" != true ]]; then
    prepare_other_supplies automatic || return 1
    ok "record independent supplies before the watchdog exercises"
  fi
  check "start with all exercise zones off" stop_automatic_zones || return 1
  check "Shelly starts the exercise off" wait_for "$((IDLE_SECONDS + 30))" plug_is false || return 1

  if [[ -n "${PILLARS_SCENE}" ]]; then
    if [[ "${QUICK}" != true ]]; then
      check "all Tasmota bulbs start with zero PWM duty" settle_bulbs dark || return 1
    fi
    check "Pillars starts with the Shelly off" start_zone "${PILLARS_SCENE}" || return 1
    check "QLC+ is running Pillars" wait_for 20 qlc_zone_running pillars || return 1
    check "Pillars did not energize the Shelly" plug_is false || return 1
    if [[ "${QUICK}" != true ]]; then
      local pillar_controls
      pillar_controls="$(dashboard list "" lights)" || return 1
      if grep -Fxq "$(printf 'enabled\tpillars colour white')" <<<"${pillar_controls}"; then
        check "select Pillars white for PWM verification" dashboard click "pillars colour white" lights || return 1
      fi
      check "all Tasmota bulbs report white PWM with the Shelly off" settle_bulbs white || return 1
    fi
  fi
  check "Stage requests lighting power" start_zone "${STAGE_SCENE}" || return 1
  check "Shelly confirms Stage's power request" wait_for 45 plug_is true || return 1
  check "QLC+ runs Stage after the power request" wait_for 20 qlc_zone_running stage || return 1
  check "Main hall runs on the same supply" start_zone "${HALL_SCENE}" || return 1
  check "QLC+ runs Main hall" wait_for 20 qlc_zone_running hall || return 1
  check "stop Stage while Main hall is active" stop_zone "${STAGE_SCENE}" || return 1
  if [[ "${QUICK}" != true ]]; then
    sleep "${IDLE_SECONDS}"
    check "Main hall keeps the Shelly on beyond the idle delay" plug_is true || return 1
  fi
  stopped_at=${SECONDS}
  check "stop the last Shelly-dependent zone" stop_zone "${HALL_SCENE}" || return 1
  remaining=$((stopped_at + IDLE_SECONDS - SECONDS - 3))
  if ((remaining > 0)); then
    sleep "${remaining}"
    check "Shelly is still on just before the idle deadline" plug_is true || return 1
  fi
  remaining=$((stopped_at + IDLE_SECONDS + 25 - SECONDS))
  check "Shelly switches off after the idle delay" wait_for "$((remaining > 0 ? remaining : 1))" plug_is false || return 1
  if [[ -n "${PILLARS_SCENE}" ]]; then
    check "Pillars remains active after the Shelly switches off" qlc_zone_running pillars || return 1
    if [[ "${QUICK}" != true ]]; then
      check "all Tasmota bulbs still report white PWM after the relay cutoff" bulbs_show white || return 1
    fi
    check "turn Pillars off from the dashboard" stop_zone "${PILLARS_SCENE}" || return 1
    check "QLC+ stops the Pillars functions" wait_for 20 qlc_zone_none_running pillars || return 1
    if [[ "${QUICK}" != true ]]; then
      check "all Tasmota bulbs return to zero PWM duty" settle_bulbs dark || return 1
    fi
  fi
  if [[ "${QUICK}" != true ]]; then
    echo "== exercise: automatic lighting supply recovery"
    check "request Stage before interrupting plug contact" start_zone "${STAGE_SCENE}" || return 1
    check "plug is on before interrupting contact" wait_for 45 plug_is true || return 1
    check "heartbeat reasserts the Stage request after a local switch-off" outside_switch_undone false true || return 1

    PLUG_BLOCKED=true
    check "cut the Pi off from the plug" block_plug || return 1
    local contact_wait=$((2 * BEAT_MS / 1000 + 120))
    check "wait for fresh plug contact to expire" wait_for "${contact_wait}" lighting_supply_unreachable || return 1
    check "restore the Pi's access to the plug" unblock_plug || return 1
    PLUG_BLOCKED=false
    check "Stage demand restores relay power after contact returns" wait_for 100 plug_is true || return 1
    check "Stage functions resume after plug recovery" wait_for 20 qlc_zone_running stage || return 1

    echo "== exercise: automatic lighting supply fail-safe"
    local failsafe_wait=$(((BEAT_MS * MISS_LIMIT + BEAT_MS) / 1000 + 15))
    APP_STOPPED=true
    check "stop Stagebox" remote "sudo -n systemctl stop stagebox" || return 1
    check "plug switches itself off without Stagebox heartbeats" wait_for "${failsafe_wait}" plug_is_rpc false || return 1
    check "restart Stagebox" remote "sudo -n systemctl start stagebox" || return 1
    APP_STOPPED=false
    check "Stagebox recovers after the watchdog exercise" wait_for 120 remote \
      "curl -fsS -m 5 -o /dev/null http://127.0.0.1:${APP_PORT}/stagebox/health" || return 1
    check "Stage can request power after restart" start_zone "${STAGE_SCENE}" || return 1
    check "plug confirms the fresh Stage request" wait_for 45 plug_is true || return 1

    echo "== exercise: automatic lighting supply broker failure"
    BROKER_STOPPED=true
    check "stop MQTT broker" remote "sudo -n systemctl stop mosquitto" || return 1
    check "local watchdog forces OFF despite broker failure" wait_for "${failsafe_wait}" plug_is_rpc false || return 1
    check "restart MQTT broker" remote "sudo -n systemctl start mosquitto" || return 1
    BROKER_STOPPED=false
    check "Stage demand returns after the broker recovers" wait_for 100 plug_is true || return 1
    check "turn Stage off" stop_zone "${STAGE_SCENE}" || return 1
    check "return the automatic supply to idle" wait_for "$((IDLE_SECONDS + 30))" plug_is false || return 1
    check "independent supplies returned to their starting states" restore_other_supplies || return 1
  fi
  AUTOMATIC_EXERCISING=false
}

lighting_supply_unreachable() {
  curl -fsS -m 5 "http://${PI}:${APP_PORT}/api/state" | "${PYTHON}" -c '
import json, sys
checks = json.load(sys.stdin)["health"]["checks"]
assert any(check["id"] == "power:" + sys.argv[1] and not check["ok"]
           and check["detail"] == "No fresh device report" for check in checks)
' "${DEVICE}"
}
# Recovery is automatic: unreachable controls are disabled, not retry actions.
recovered_after_unblock() {
  wait_for 100 button_is enabled "Turn power off" "$(power_page)"
}
# Switch the plug directly (<on|off as true|false>), then wait for Stagebox's heartbeat to undo it.
outside_switch_undone() { plug_set "$1" >/dev/null && wait_for 100 plug_is "$2"; }
restore_plug() {
  if [[ "${INITIAL_OUTPUT}" == true ]]; then
    plug_is true || power_on_via_button
  else
    plug_is false || power_off_via_button
  fi
}

# Bring other lighting supplies up so shared scene controls can be exercised on a multi-device box.
# Record every peer, including independent loads: service outages can switch them all OFF.
prepare_other_supplies() {
  local mode="${1:-manual}"
  [[ "${AUTOMATIC_POWER:-false}" != true ]] || mode=automatic
  local name lighting prefix output page
  while IFS=$'\t' read -r name lighting prefix; do
    [[ -n "${name}" ]] || continue
    [[ "${mode}" != automatic || "${lighting}" != true ]] || continue
    page=sound
    [[ "${lighting}" == true ]] && page=lights
    output="$(remote "sudo -n ${APP_DIR}/venv/bin/python -m stagebox.probe ${CONFIG_DIR}/site.json power '${name}'")" || return 1
    [[ "${output}" == true || "${output}" == false ]] || return 1
    OTHER_RESTORE_NAMES+=("${name}")
    OTHER_RESTORE_PREFIXES+=("${prefix}")
    OTHER_RESTORE_OUTPUTS+=("${output}")
    OTHER_RESTORE_PAGES+=("${page}")
    if [[ "${lighting}" == true && "${output}" == false ]]; then
      node "${ROOT}/tests/dashboard/press.mjs" "http://${PI}:${APP_PORT}" "${page}" click "${prefix}Turn power on" || return 1
      wait_for 100 other_button_enabled "${prefix}Turn power off" "${page}" || return 1
    fi
  done < <(inv other_devices)
}
other_button_enabled() { dashboard list "" "${2:-lights}" | grep -Fx "$(printf 'enabled\t%s' "$1")" >/dev/null; }
other_supply_settled() {
  other_button_enabled "$1Turn power on" "${2:-lights}" || other_button_enabled "$1Turn power off" "${2:-lights}"
}
restore_other_supplies() {
  local i name prefix output wanted page
  for i in "${!OTHER_RESTORE_NAMES[@]}"; do
    name="${OTHER_RESTORE_NAMES[i]}"
    prefix="${OTHER_RESTORE_PREFIXES[i]}"
    wanted="${OTHER_RESTORE_OUTPUTS[i]}"
    page="${OTHER_RESTORE_PAGES[i]}"
    wait_for 100 other_supply_settled "${prefix}" "${page}" || return 1
    output="$(remote "sudo -n ${APP_DIR}/venv/bin/python -m stagebox.probe ${CONFIG_DIR}/site.json power '${name}'")" || return 1
    if [[ "${output}" != "${wanted}" ]]; then
      if [[ "${wanted}" == true ]]; then
        node "${ROOT}/tests/dashboard/press.mjs" "http://${PI}:${APP_PORT}" "${page}" click "${prefix}Turn power on" || return 1
        wait_for 100 other_button_enabled "${prefix}Turn power off" "${page}" || return 1
      else
        node "${ROOT}/tests/dashboard/press.mjs" "http://${PI}:${APP_PORT}" "${page}" click "${prefix}Turn power off" || return 1
        wait_for 100 other_button_enabled "${prefix}Turn power on" "${page}" || return 1
      fi
    fi
  done
  OTHER_RESTORE_NAMES=()
  OTHER_RESTORE_PREFIXES=()
  OTHER_RESTORE_OUTPUTS=()
  OTHER_RESTORE_PAGES=()
}

# Expanded by the shell on the Pi, not here. The kiosk user's systemd needs the runtime dir.
RUNTIME_DIR='/run/user/$(id -u)'
USER_ENV="XDG_RUNTIME_DIR=${RUNTIME_DIR}"
BLANK_MARKER="${RUNTIME_DIR}/stagebox-blank/paused"
BIN=/usr/local/bin
APP_SINCE='$(systemctl show stagebox -p ActiveEnterTimestamp --value)'

echo "== services"
if [[ -n "${PLUG}" ]]; then
  check "Mosquitto active" remote "systemctl is-active --quiet mosquitto"
  # Only the local-address column counts; the peer column of a listener is always 0.0.0.0:*.
  check "MQTT has no wildcard listener" remote "! ss -ltnH '( sport = :${MQTT_PORT} )' | awk '{print \$4}' | grep -Eq '^(0\.0\.0\.0|\*|\[::\]|::):'"
fi
check "stagebox system unit active" remote "systemctl is-active --quiet stagebox"
if [[ "$(inv wifi_enabled)" == true ]]; then
  check "WiFi recovery timer enabled and running" remote \
    'systemctl is-enabled --quiet stagebox-wifi-recovery.timer && systemctl is-active --quiet stagebox-wifi-recovery.timer'
fi
check "Stagebox has no restart loop" remote '[ "$(systemctl show stagebox -p NRestarts --value)" -le 1 ]'
if [[ "$(inv audio_enabled)" == true ]]; then
  check "private audio server active" remote "systemctl is-active --quiet stagebox-audio"
  check "mandatory audio policy active" remote "systemctl is-active --quiet stagebox-audio-policy"
  # PipeWire owns the audio graph and must have an actual RT-scheduled thread.
  # WirePlumber is its policy/control daemon; it needs RT permission for node
  # management, but its own threads are not expected to process audio in RT.
  check "PipeWire audio engine has a real-time thread" remote \
    "ps -L -p \"\$(systemctl show stagebox-audio -p MainPID --value)\" -o rtprio= | awk '\$1 ~ /^[0-9]+$/ && \$1 > 0 {found=1} END {exit !found}'"
  check "limited output present and raw USB output hidden" remote \
    "sudo -n -u $(inv audio_user) ${APP_DIR}/venv/bin/python -m stagebox.audio verify ${CONFIG_DIR}/site.json"
fi
if [[ "$(inv bluetooth_enabled)" == true ]]; then
  check "Pi Bluetooth service active" remote "systemctl is-active --quiet bluetooth"
  check "BlueZ asks Stagebox to authorize re-pairing" remote \
    "python3 -c 'import configparser; c = configparser.ConfigParser(); c.read(\"/etc/bluetooth/main.conf\"); raise SystemExit(c.get(\"General\", \"JustWorksRepairing\", fallback=\"never\") != \"confirm\")'"
  check "desktop Bluetooth widget cannot show pairing dialogs" remote \
    "/usr/local/bin/stagebox-bluetooth-panel --check --config $(inv panel_config)"
  check "Pi advertises an A2DP sink with at most one connection" remote \
    "sudo -n -u $(inv audio_user) ${APP_DIR}/venv/bin/python -m stagebox.bluez ${CONFIG_DIR}/site.json --health-url http://127.0.0.1:${APP_PORT}/stagebox/health"
fi
check "qlcplus5 user unit active (or programming mode up)" remote \
  "${USER_ENV} systemctl --user is-active --quiet qlcplus5 || ${USER_ENV} systemctl --user is-active --quiet stagebox-vnc-virtual"

echo "== deployed files"
check "Python application installed" remote "${APP_DIR}/venv/bin/python -c 'import stagebox.web'"
check "site.json present, mode 0640" remote \
  "[ \"\$(sudo -n stat -c %a ${CONFIG_DIR}/site.json)\" = 640 ]"
check "dashboard configuration validates" remote \
  "sudo -n ${APP_DIR}/venv/bin/python -c \"from pathlib import Path; from stagebox.config import Configuration; Configuration.load(Path('${CONFIG_DIR}/dashboard.json'), Path('${CONFIG_DIR}/site.json'))\""
if [[ -n "${PIN}" ]]; then
  # The PIN goes over stdin, so whatever characters it holds are never parsed by the remote shell.
  check "site json carries the maintenance PIN" remote \
    "sudo -n python3 -c \"import json,sys;sys.exit(0 if str(json.load(open(sys.argv[1])).get('pin','')).strip()==sys.stdin.read().strip() else 'Deployed maintenance PIN differs from inventory')\" ${CONFIG_DIR}/site.json" < <(printf "%s" "${PIN}")
else
  echo "SKIP  site json PIN (app_maintenance_pin is not set)"
fi
if [[ -n "${PLUG}" ]]; then
  check "site json points at the plug" remote \
    "sudo -n python3 -c \"import json,sys;d=json.load(open(sys.argv[1]));assert any(p['name']==sys.argv[2] for p in d['powerDevices']+d.get('powerGroups',[]))\" ${CONFIG_DIR}/site.json '${DEVICE}'"
fi

echo "== Stagebox runtime"
check "dashboard responds" remote "curl -fsS -m 8 -o /dev/null http://127.0.0.1:${APP_PORT}/dashboard"
check "no application exceptions since service start" remote \
  "! journalctl -u stagebox --since \"${APP_SINCE}\" --no-pager | grep -E 'Traceback|ERROR'"
check "health endpoint returns OK" remote "curl -fsS -m 8 http://127.0.0.1:${APP_PORT}/stagebox/health | grep -qi ok"
check "unified checks include fresh internet connectivity" remote \
  "curl -fsS -m 8 http://127.0.0.1:${APP_PORT}/stagebox/health | python3 -c 'import json,sys,time; h=json.load(sys.stdin); assert h[\"ok\"] and h[\"summary\"] == \"OK\" and not h[\"failures\"]; c=next(c for c in h[\"checks\"] if c[\"id\"] == \"internet\"); assert c[\"ok\"] and c[\"checkedAt\"] is not None and time.time()*1000-c[\"checkedAt\"] <= 90000'"
check "maintenance checks route responds" remote \
  "curl -fsS -m 8 -o /dev/null http://127.0.0.1:${APP_PORT}/dashboard/checks"
check "dashboard state endpoint responds" remote "curl -fsS -m 8 -o /dev/null http://127.0.0.1:${APP_PORT}/api/state"
check "colour mixer controls are available when configured" node "${ROOT}/tests/dashboard/check-colour-mixer.mjs" \
  "http://${PI}:${APP_PORT}"

echo "== QLC+ connectivity"
check "QLC+ web API answers" remote \
  "[ \"\$(curl -sS -m 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:${QLC_PORT}/)\" = 200 ]"
check "Stagebox websocket client connected to QLC+" remote \
  "ss -tn state established '( dport = :${QLC_PORT} )' | grep -q ${QLC_PORT}"

if [[ -n "${PLUG}" ]]; then
  echo "== Shelly plug"
  check "plug RPC reachable" plug_rpc Shelly.GetDeviceInfo
  check "plug physical button mode matches configuration" plug_button_mode_matches
  check "outlet name matches inventory" plug_switch_name_matches
  # Read-only: provisioning RPC checks configuration and the script; fresh MQTT state checks the control transport.
  check "heartbeat script is running" plug_script_running
  for managed_device in $(inv devices); do
    check "fresh MQTT state from ${managed_device}" remote \
      "sudo -n ${APP_DIR}/venv/bin/python -m stagebox.probe ${CONFIG_DIR}/site.json power '${managed_device}'"
  done
fi

bulbs="$(inv bulbs)" || exit 2
if [[ -n "${bulbs}" ]]; then
  echo "== Tasmota bulbs"
  while IFS= read -r bulb; do
    bulb_config="$(inv bulb "${bulb}")" || exit 2
    check "admin HTTP, fast recovery and fresh MQTT state from ${bulb}" remote \
      "sudo -n ${APP_DIR}/venv/bin/python -m stagebox.probe ${CONFIG_DIR}/site.json tasmota" < <(printf "%s" "${bulb_config}")
  done <<<"${bulbs}"
fi

check "deployed power groups match inventory" remote \
  "sudo -n python3 -c \"import json,sys;d=json.load(open(sys.argv[1]));assert d.get('powerGroups',[])==json.load(sys.stdin)\" ${CONFIG_DIR}/site.json" <<<"$(inv groups)"
check "power group health is available" node "${ROOT}/tests/dashboard/check-audio-power.mjs" \
  "http://${PI}:${APP_PORT}" "$(inv groups)" --read-only "$(inv group_devices)"

echo "== kiosk / screen"
check "screen mode is readable" remote "${BIN}/stagebox-screen-apply.sh mode"
check "Chromium kiosk running" remote "pgrep -x chromium >/dev/null"
check "show stack healthy" remote "${BIN}/stagebox-stack-health.sh show"
if [[ "$(inv monitoring_enabled)" == true ]]; then
  check "regular and health-change monitoring timers active" remote \
    "systemctl is-active --quiet stagebox-updown-watchdog.timer && \
    systemctl is-active --quiet stagebox-updown-watchdog-change.timer"
  check "monitoring has delivered an OK or ERROR state" remote \
    "sudo -n grep -xE 'OK|ERROR' /run/stagebox-watchdog/status"
fi
check "kiosk user units active" remote \
  "${USER_ENV} systemctl --user is-active --quiet stagebox-display-blank-wayland stagebox-kiosk stagebox-window-stack"
# The watcher only exists with the boot guard (kiosk_boot_guard); the guard itself stops once the panel is healthy.
check "kiosk watcher active (when installed)" remote \
  "! ${USER_ENV} systemctl --user cat stagebox-kiosk-watch.service >/dev/null 2>&1 || ${USER_ENV} systemctl --user is-active --quiet stagebox-kiosk-watch"

if [[ "${EXERCISE}" == true && -n "$(inv group)" ]]; then
  check "sequenced audio dashboard exercise" node "${ROOT}/tests/dashboard/check-audio-power.mjs" \
    "http://${PI}:${APP_PORT}" "[$(inv group)]" --exercise
  echo "passed=${pass} failed=${fail}"
  [[ "${fail}" -eq 0 ]]
  exit
fi

if [[ "${EXERCISE}" == true ]]; then
  if ! DEPLOYED_DASHBOARD="$(remote "sudo -n cat ${CONFIG_DIR}/dashboard.json")" ||
    ! read -r AUTOMATIC_POWER PILLARS_CONFIGURED IDLE_SECONDS < <(
      "${PYTHON}" -c '
import json, sys
config = json.load(sys.stdin)
delay = config.get("lightingIdleSeconds", 30)
assert type(delay) is int and delay > 0
pillars = any(zone["id"] == "pillars" for zone in config["zones"])
print(str(config.get("automaticLightingPower", False)).lower(), str(pillars).lower(), delay)
' <<<"${DEPLOYED_DASHBOARD}"
    ); then
    bad "read the deployed dashboard power configuration"
    exit 1
  fi
  echo "== exercise: QLC+ programming mode"
  mode() { remote "${BIN}/stagebox-mode $*"; }
  QLC_PROGRAM=true
  check "qlc program" mode qlc program
  sleep 4
  check "programming VNC desktop is up" remote "${USER_ENV} systemctl --user is-active --quiet stagebox-vnc-virtual"
  check "show-mode QLC+ is stopped" remote "! ${USER_ENV} systemctl --user is-active --quiet qlcplus5"
  check "VNC listens on 5901" remote "ss -ltn | grep -q ':5901 '"
  check "qlc run" mode qlc run && QLC_PROGRAM=false
  sleep 3
  check "show-mode QLC+ is running" remote "${USER_ENV} systemctl --user is-active --quiet qlcplus5"
  check "programming VNC desktop is stopped" remote "! ${USER_ENV} systemctl --user is-active --quiet stagebox-vnc-virtual"
  check "QLC+ web API answers again" remote \
    "[ \"\$(curl -sS -m 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:${QLC_PORT}/)\" = 200 ]"

  echo "== exercise: screen desktop and back"
  SCREEN_DESKTOP=true
  check "screen desktop" mode screen desktop
  sleep 2
  check "screen mode reports desktop" remote "[ \"\$(${BIN}/stagebox-screen-apply.sh mode)\" = desktop ]"
  check "panel health reports the kiosk stopped on the desktop" remote "! ${BIN}/stagebox-stack-health.sh panel"
  check "blanking is paused on the desktop" remote "test -f ${BLANK_MARKER}"
  check "screen dashboard" mode screen dashboard && SCREEN_DESKTOP=false
  sleep 8
  check "screen mode reports dashboard" remote "[ \"\$(${BIN}/stagebox-screen-apply.sh mode)\" = dashboard ]"
  check "show stack healthy again" remote "${BIN}/stagebox-stack-health.sh show"
  check "Chromium kiosk running again" remote "pgrep -x chromium >/dev/null"
  check "blanking is resumed on the dashboard" remote "test ! -e ${BLANK_MARKER}"

  echo "== exercise: blanking and window stack"
  check "sync-blanking" remote "${BIN}/stagebox-screen-apply.sh sync-blanking"
  check "window stack once" remote "${BIN}/stagebox-window-stack.sh once"
  # One remote command: the kiosk watcher's sync-blanking removes the marker on a dashboard screen, so a
  # separate round trip between pausing and checking can lose the race.
  check "blanking pause leaves the paused marker" remote "${BIN}/stagebox-display-blank-wayland.sh pause && test -f ${BLANK_MARKER}"
  check "blanking resume" remote "${BIN}/stagebox-display-blank-wayland.sh resume"
  check "resume clears the paused marker" remote "test ! -e ${BLANK_MARKER}"
  check "show stack healthy as root" remote "sudo -n ${BIN}/stagebox-stack-health.sh show"

  if [[ -z "${PLUG}" ]]; then
    echo "SKIP  plug exercise (no shelly group in the inventory)"
  elif ! command -v node >/dev/null || [[ ! -d "${NODE_DEPS}" ]]; then
    bad "plug exercise needs node and \`npm ci\` at the repository root"
  elif ! read -r SWITCH_ID BEAT_MS MISS_LIMIT < <(plug_script_settings); then
    bad "read the heartbeat script settings from the plug"
  elif [[ "${AUTOMATIC_POWER}" == true && "${POWER_LIGHTING}" == true ]]; then
    echo "== exercise: automatic lighting power and Pillars"
    if ! automatic_lighting_exercise; then
      bad "automatic lighting and Pillars exercise did not complete"
    fi
  # Without a known starting state there is nothing to restore, so do not touch the plug at all.
  elif ! INITIAL_OUTPUT="$(plug_output)" || [[ "${INITIAL_OUTPUT}" != true && "${INITIAL_OUTPUT}" != false ]]; then
    bad "read the plug's starting state" "expected true or false, got '${INITIAL_OUTPUT:-}'"
  else
    echo "== exercise: Shelly plug and dashboard Power button"
    PLUG_EXERCISING=true
    if ! prepare_other_supplies; then
      bad "other supplies ready for the exercise"
      exit 1
    fi
    ok "other supplies ready for the exercise"
    SCENE="$(first_scene)"
    check "found the first scene button" test -n "${SCENE}"

    if [[ "${INITIAL_OUTPUT}" == true ]]; then
      check "Power button turns the plug off" power_off_via_button
    fi
    if [[ "${POWER_LIGHTING}" == true ]]; then
      check "scene buttons are disabled while the plug is off" button_is disabled "${SCENE}"
    else
      check "independent device OFF leaves scene buttons enabled" button_is enabled "${SCENE}"
    fi
    check "Power button turns the plug on" power_on_via_button
    check "scene buttons are enabled once the plug is on" wait_for 20 button_is enabled "${SCENE}"
    check "scene button starts a function in QLC+" start_scene_via_button

    echo "== exercise: unreachable plug"
    PLUG_BLOCKED=true
    if ! check "cut the Pi off from the plug" block_plug; then
      PLUG_BLOCKED=false
      echo "SKIP  unreachable-plug checks"
    else
      check "device MQTT outage disables power controls" \
        wait_for 150 button_is disabled "Unreachable" "$(power_page)"
      if [[ "${POWER_LIGHTING}" == true ]]; then
        check "scene buttons are disabled while the plug is unreachable" button_is disabled "${SCENE}"
      else
        check "independent device outage leaves scene buttons enabled" button_is enabled "${SCENE}"
      fi
      check "restore the Pi's access to the plug" unblock_plug && PLUG_BLOCKED=false
      check "desired ON recovers automatically once the plug is reachable again" recovered_after_unblock
      check "plug is on after recovering" plug_is true
    fi

    echo "== exercise: heartbeat"
    if [[ "${QUICK}" == true ]]; then
      echo "SKIP  heartbeat re-assertion (--quick)"
    else
      echo "      (each of these waits for the next heartbeat, up to a minute)"
      check "heartbeat switches the plug back on after an outside switch-off" outside_switch_undone false true
    fi

    echo "== exercise: power off with a scene running"
    check "scene button starts a function in QLC+ again" start_scene_via_button
    check "Power button turns the plug off" power_off_via_button
    if [[ "${POWER_LIGHTING}" == true ]]; then
      check "QLC+ has no function running after power off" qlc_none_running
      check "scene buttons are disabled after power off" button_is disabled "${SCENE}"
    else
      check "independent device OFF leaves QLC+ running" qlc_any_running
      check "independent device OFF leaves scene buttons enabled" button_is enabled "${SCENE}"
      check "zone Off stops both exercise layers" stop_scene_via_button
    fi
    if [[ "${QUICK}" != true ]]; then
      check "heartbeat switches the plug back off after an outside switch-on" outside_switch_undone true false
    fi

    echo "== exercise: plug fail-safe"
    if [[ "${QUICK}" == true ]]; then
      echo "SKIP  fail-safe when Stagebox stops (--quick)"
    else
      FAILSAFE_WAIT=$(((BEAT_MS * MISS_LIMIT + BEAT_MS) / 1000 + 15))
      check "Power button turns the plug on before the fail-safe test" power_on_via_button
      APP_STOPPED=true
      check "stop Stagebox" remote "sudo -n systemctl stop stagebox"
      echo "      (waiting up to ${FAILSAFE_WAIT}s for the plug to give up on the missing heartbeats)"
      check "plug switches itself off when the heartbeats stop" wait_for "${FAILSAFE_WAIT}" plug_is_rpc false
      check "start Stagebox" remote "sudo -n systemctl start stagebox" && APP_STOPPED=false
      check "Stagebox is healthy again" wait_for 120 remote "curl -fsS -m 5 -o /dev/null http://127.0.0.1:${APP_PORT}/stagebox/health"
      check "dashboard offers Power on again, with the plug off" wait_for 60 button_is enabled "Turn power on"
      check "plug is still off after Stagebox restarted" plug_is false
    fi

    if [[ "${QUICK}" != true ]]; then
      echo "== exercise: broker failure"
      check "Power on before broker failure" power_on_via_button
      BROKER_STOPPED=true
      check "stop MQTT broker" remote "sudo -n systemctl stop mosquitto"
      check "broker outage disables power controls" wait_for 30 button_is disabled "Unreachable" "$(power_page)"
      check "local watchdog forces OFF despite broker failure" wait_for "${FAILSAFE_WAIT}" plug_is_rpc false
      check "restart MQTT broker" remote "sudo -n systemctl start mosquitto" && BROKER_STOPPED=false
      check "fresh desired ON recovers after broker restart" wait_for 100 button_is enabled "Turn power off"
      check "Power OFF still works after broker restart" power_off_via_button
    fi

    check "plug returned to its starting state (${INITIAL_OUTPUT})" restore_plug && PLUG_EXERCISING=false
    check "other supplies returned to their starting states" restore_other_supplies
  fi
fi

echo
echo "passed=${pass} failed=${fail}"
[[ "${fail}" -eq 0 ]]
