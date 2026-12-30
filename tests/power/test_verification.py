"""Run the real device exercise's routing against harmless shell stubs, without a Pi."""

from __future__ import annotations

import json
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


class VerificationTests(unittest.TestCase):
    def test_verifier_resolves_only_needed_vault_values(self):
        inventory = {
            "stagebox": {"hosts": ["pi"]},
            "tasmota": {"hosts": ["bulb"]},
            "_meta": {
                "hostvars": {
                    "pi": {
                        "ansible_user": "kiosk",
                        "stagebox_kiosk_user": "{{ ansible_user }}",
                        "app_maintenance_pin": "{{ vault_pin }}",
                        "stagebox_updown_ping_url": "{{ vault_updown }}",
                        "vault_pin": "5555",
                        "vault_updown": "https://example.invalid/monitor",
                    },
                    "bulb": {
                        "vault_passwords": {"bulb": "simulator-only"},
                        "tasmota_web_password": "{{ vault_passwords[inventory_hostname] }}",
                    },
                }
            },
        }
        helper = REPO / "scripts/resolve-verification-inventory.py"
        result = subprocess.run(
            [sys.executable, str(helper)], input=json.dumps(inventory), capture_output=True, text=True, check=True
        )
        hosts = json.loads(result.stdout)["_meta"]["hostvars"]
        self.assertEqual(hosts["pi"]["stagebox_kiosk_user"], "kiosk")
        self.assertEqual(hosts["pi"]["app_maintenance_pin"], "5555")
        self.assertEqual(hosts["pi"]["stagebox_updown_ping_url"], "https://example.invalid/monitor")
        self.assertEqual(hosts["bulb"]["tasmota_web_password"], "simulator-only")
        self.assertNotIn("vault_pin", hosts["pi"])
        self.assertNotIn("vault_passwords", hosts["bulb"])
        self.assertEqual(result.stderr, "")

        # Direct extra vars override inventory, including fields missing from inventory.
        inventory["_meta"]["hostvars"]["pi"]["app_maintenance_pin"] = ""
        del inventory["_meta"]["hostvars"]["bulb"]["tasmota_web_password"]
        with tempfile.TemporaryFile(mode="w+t") as vault:
            json.dump({"app_maintenance_pin": "9876", "tasmota_web_password": "actual-test-password"}, vault)
            vault.seek(0)
            result = subprocess.run(
                [
                    "bash",
                    "-c",
                    'exec "$1" "$2" --vault-fd 3<&"$3"',
                    "bash",
                    sys.executable,
                    str(helper),
                    str(vault.fileno()),
                ],
                input=json.dumps(inventory),
                capture_output=True,
                text=True,
                check=True,
                pass_fds=(vault.fileno(),),
            )
        hosts = json.loads(result.stdout)["_meta"]["hostvars"]
        self.assertEqual(hosts["pi"]["app_maintenance_pin"], "9876")
        self.assertEqual(hosts["bulb"]["tasmota_web_password"], "actual-test-password")
        self.assertNotIn("vault_pin", hosts["pi"])
        self.assertNotIn("vault_passwords", hosts["bulb"])

    def test_full_automatic_exercise_verifies_pillar_pwm_readback(self):
        script = (REPO / "scripts/verify-pi.sh").read_text()
        exercise = script[script.index("start_zone() {") : script.index("lighting_supply_unreachable() {")]
        setup = """
QUICK=false PILLARS_CONFIGURED=true IDLE_SECONDS=30
BEAT_MS=1000 MISS_LIMIT=5 APP_PORT=1880
relay=false stage=false hall=false pillars=false
check() { echo "$1"; shift; "$@"; }
ok() { return 0; }
prepare_bulb_probe() { return 0; }
settle_bulbs() { bulbs_show "$1"; }
prepare_other_supplies() { return 0; }
restore_other_supplies() { return 0; }
bulbs_show() {
  if [[ "$1" == white ]]; then
    [[ "$pillars" == true && "$relay" == false ]] || return 1
    white_reads=$((${white_reads:-0} + 1))
    [[ "$white_reads" == 1 || "$FAIL_PWM" == false ]]
  else
    [[ "$pillars" == false ]]
  fi
}
sleep() { return 0; }
plug_is() { [[ "$relay" == "$1" ]]; }
plug_is_rpc() { [[ "$1" == false ]]; }
qlc_running() {
  for zone in stage hall pillars; do
    if [[ "${!zone}" == true ]]; then echo "Stagebox $zone brightness full"; fi
  done
}
qlc_zone_none_running() { [[ "${!1}" == false ]]; }
wait_for() {
  shift
  if [[ "$*" == 'plug_is false' && "$stage" == false && "$hall" == false ]]; then
    relay=false
  fi
  "$@"
}
dashboard() {
  case "$1" in
    first-scene) echo "$2" ;;
    click)
      printf -v "$2" true
      [[ "$2" == pillars ]] || relay=true
      ;;
    scene-off) printf -v "$2" false ;;
  esac
}
outside_switch_undone() { return 0; }
block_plug() { return 0; }
unblock_plug() { return 0; }
lighting_supply_unreachable() { return 0; }
remote() { return 0; }
"""
        exercise = (
            exercise[: exercise.index("prepare_bulb_probe() {")]
            + exercise[exercise.index("automatic_lighting_exercise() {") :]
        )
        for fail_pwm in ("false", "true"):
            with self.subTest(fail_pwm=fail_pwm):
                result = subprocess.run(
                    [
                        "bash",
                        "-eu",
                        "-c",
                        f"FAIL_PWM={fail_pwm}\n" + setup + exercise + "automatic_lighting_exercise",
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, int(fail_pwm == "true"), result.stdout + result.stderr)
                self.assertIn("all Tasmota bulbs report white PWM with the Shelly off", result.stdout)
                self.assertIn("all Tasmota bulbs still report white PWM after the relay cutoff", result.stdout)
                self.assertEqual("all Tasmota bulbs return to zero PWM duty" in result.stdout, fail_pwm == "false")

    def test_outage_checks_require_disabled_controls_and_automatic_recovery(self):
        script = (REPO / "scripts/verify-pi.sh").read_text()
        outage = script[
            script.index('    echo "== exercise: unreachable plug"') : script.index('    echo "== exercise: heartbeat"')
        ]
        recovery_start = script.index("recovered_after_unblock() {")
        recovery = script[recovery_start : script.index("# Switch the plug directly", recovery_start)]
        broker_start = script.index('    if [[ "${QUICK}" != true ]]; then\n      echo "== exercise: broker failure"')
        broker = script[broker_start : script.index('    check "plug returned to its starting state')]
        setup = """POWER_LIGHTING=true
    QUICK=false
SCENE='Test scene'
PLUG_BLOCKED=false
FAILSAFE_WAIT=375
check() { shift; "$@"; }
block_plug() { return 0; }
unblock_plug() { return 0; }
power_page() { echo sound; }
wait_for() { echo "wait $1"; shift; "$@"; }
button_is() {
  case "$*" in
    'disabled Unreachable sound' | 'disabled Test scene') return 0 ;;
    'enabled Turn power off sound' | 'enabled Turn power off') return 0 ;;
    *) return 9 ;;
  esac
}
dashboard() { echo 'unexpected dashboard action'; return 9; }
plug_is() { [[ "$1" == true ]]; }
plug_is_rpc() { [[ "$1" == false ]]; }
power_on_via_button() { return 0; }
power_off_via_button() { return 0; }
remote() { return 0; }
"""
        result = subprocess.run(
            ["bash", "-eu", "-o", "pipefail", "-c", setup + recovery + outage + broker],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("wait 100", result.stdout)
        self.assertNotIn("unexpected dashboard action", result.stdout)

    def test_stopped_service_failsafe_uses_independent_relay_status(self):
        script = (REPO / "scripts/verify-pi.sh").read_text()
        exercise = script[
            script.index('    echo "== exercise: plug fail-safe"') : script.index(
                '    if [[ "${QUICK}" != true ]]; then\n      echo "== exercise: broker failure"'
            )
        ]
        setup = """QUICK=false
BEAT_MS=60000 MISS_LIMIT=5 APP_PORT=1880
check() { echo "$1"; shift; "$@"; }
power_on_via_button() { return 0; }
remote() { return 0; }
wait_for() { echo "wait $1 $2"; shift; "$@"; }
plug_is_rpc() { [[ "$APP_STOPPED" == true && "$1" == false ]]; }
plug_is() { [[ "$APP_STOPPED" == false && "$1" == false ]]; }
button_is() { [[ "$APP_STOPPED" == false ]]; }
"""
        result = subprocess.run(
            ["bash", "-eu", "-o", "pipefail", "-c", setup + exercise],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("wait 375 plug_is_rpc", result.stdout)

    def test_monitoring_requires_both_timers_to_be_active(self):
        script = (REPO / "scripts/verify-pi.sh").read_text()
        check = script[
            script.index('  check "regular and health-change monitoring timers active"') : script.index(
                '  check "monitoring has delivered an OK or ERROR state"'
            )
        ]
        for regular, change in [(True, True), (True, False), (False, True), (False, False)]:
            with self.subTest(regular=regular, change=change):
                setup = f"REGULAR_ACTIVE={str(regular).lower()}\nCHANGE_ACTIVE={str(change).lower()}\n"
                setup += """systemctl() {
  [[ "$1" == is-active && "$2" == --quiet ]] || return 2
  shift 2
  for unit in "$@"; do
    case "$unit" in
      stagebox-updown-watchdog.timer) [[ "$REGULAR_ACTIVE" == true ]] && return 0 ;;
      stagebox-updown-watchdog-change.timer) [[ "$CHANGE_ACTIVE" == true ]] && return 0 ;;
    esac
  done
  return 3
}
export -f systemctl
export REGULAR_ACTIVE CHANGE_ACTIVE
remote() { bash -c "$1"; }
check() { shift; "$@"; }
"""
                result = subprocess.run(
                    ["bash", "-eu", "-o", "pipefail", "-c", setup + check],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode == 0, regular and change, result.stdout + result.stderr)

    def test_realtime_thread_check_targets_pipewire_not_policy_daemon(self):
        script = (REPO / "scripts/verify-pi.sh").read_text()
        services = script[
            script.index('if [[ "$(inv audio_enabled)" == true ]]') : script.index(
                'if [[ "$(inv bluetooth_enabled)" == true ]]'
            )
        ]
        self.assertIn("systemctl show stagebox-audio -p MainPID", services)
        self.assertIn("PipeWire audio engine has a real-time thread", services)
        self.assertNotIn("systemctl show stagebox-audio-policy -p MainPID", services)

    def test_config_directory_uses_shared_default_and_host_override(self):
        script = (REPO / "scripts/verify-pi.sh").read_text()
        preflight = script[script.index("inv() {") : script.index('PI="$(inv host)"')]
        for override, expected in [(None, "/etc/stagebox"), ("/custom/stagebox", "/custom/stagebox")]:
            with self.subTest(override=override):
                hostvars = {"ansible_host": "10.0.0.20"}
                if override is not None:
                    hostvars["app_config_dir"] = override
                inventory = {"_meta": {"hostvars": {"pi": hostvars}}, "stagebox": {"hosts": ["pi"]}}
                setup = f"PYTHON={shlex.quote(sys.executable)}\nROOT={shlex.quote(str(REPO))}\n"
                setup += "DEVICE=''\n" + f"INVENTORY={shlex.quote(json.dumps(inventory))}\n"
                result = subprocess.run(
                    ["bash", "-eu", "-o", "pipefail", "-c", setup + preflight + "inv config_dir\n"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(result.stdout, expected + "\n")

    def test_button_mode_reads_selected_device_overrides_and_role_defaults(self):
        script = (REPO / "scripts/verify-pi.sh").read_text()
        preflight = script[script.index("inv() {") : script.index('PI="$(inv host)"')]
        inventory = {
            "_meta": {
                "hostvars": {
                    "first": {"ansible_host": "10.0.0.20"},
                    "second": {
                        "ansible_host": "10.0.0.21",
                        "stagebox_shelly_button_mode": "momentary",
                        "stagebox_shelly_switch_id": 1,
                    },
                }
            },
            "shelly": {"hosts": ["first", "second"]},
        }
        for device, expected in [("first", "detached\n0\n"), ("second", "momentary\n1\n")]:
            with self.subTest(device=device):
                setup = f"PYTHON={shlex.quote(sys.executable)}\nROOT={shlex.quote(str(REPO))}\n"
                setup += f"DEVICE={device}\nINVENTORY={shlex.quote(json.dumps(inventory))}\n"
                result = subprocess.run(
                    ["bash", "-eu", "-o", "pipefail", "-c", setup + preflight + "inv button_mode\ninv switch_id\n"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(result.stdout, expected)

    def test_button_mode_check_reads_configuration_and_rejects_wrong_or_missing_modes(self):
        script = (REPO / "scripts/verify-pi.sh").read_text()
        helper = script[script.index("plug_button_mode_matches() {") : script.index("# Poll every 2s")]
        for component, actual, expected, success in [
            ("pluguk_ui", "detached", "detached", True),
            ("plugs_ui", "momentary", "momentary", True),
            ("pluguk_ui", "momentary", "detached", False),
            ("unrelated", "detached", "detached", False),
        ]:
            with self.subTest(component=component, actual=actual, expected=expected):
                config = {"result": {component: {"controls": {"switch:1": {"in_mode": actual}}}}}
                setup = f"PYTHON={shlex.quote(sys.executable)}\nPLUG_SWITCH_ID=1\nBUTTON_MODE={expected}\n"
                setup += 'plug_rpc() { [[ "$1" == Shelly.GetConfig ]] || return 9; cat; }\n'
                result = subprocess.run(
                    ["bash", "-eu", "-o", "pipefail", "-c", setup + helper + "plug_button_mode_matches\n"],
                    input=json.dumps(config),
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)

    def test_button_matches_consume_all_dashboard_output_under_pipefail(self):
        script = (REPO / "scripts/verify-pi.sh").read_text()
        helpers = script[script.index('NODE_DEPS="') : script.index("plug_call() {")]
        peers = script[script.index("prepare_other_supplies() {") : script.index("# Expanded by the shell on the Pi")]
        setup = "ROOT=fixture\nPI=fixture\nPOWER_PREFIX='Lighting: '\n"
        # More than a pipe buffer after the matching rows makes an early-reader exit deterministic.
        stubs = """
dashboard() {
    if [[ "$1" == first-scene ]]; then printf 'Other scene 1\\n'; return; fi
  printf 'enabled\\tLighting: Turn power off\\nenabled\\tPeer: Turn power on\\n'
  printf 'enabled\\tOther scene %s\\n' {1..10000}
}
inv() { [[ "$1" == device_count ]] && echo 2; }
"""
        actions = """button_is enabled 'Turn power off'
other_button_enabled 'Peer: Turn power on'
if button_is enabled 'Turn power on'; then exit 1; fi
if other_button_enabled 'Peer: Turn power off'; then exit 1; fi
scene=$(first_scene)
[[ "$scene" == 'Other scene 1' ]]
"""
        result = subprocess.run(
            ["bash", "-eu", "-o", "pipefail", "-c", setup + helpers + peers + stubs + actions],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_mqtt_listener_check_ignores_wildcard_peers_and_rejects_wildcard_bindings(self):
        script = (REPO / "scripts/verify-pi.sh").read_text()
        check = next(line for line in script.splitlines() if 'check "MQTT has no wildcard listener"' in line)
        for local, peer, success in [
            ("10.0.0.10:1883", "0.0.0.0:*", True),
            ("127.0.0.1:1883", "0.0.0.0:*", True),
            ("[::1]:1883", "[::]:*", True),
            ("0.0.0.0:1883", "0.0.0.0:*", False),
            ("[::]:1883", "[::]:*", False),
            (":::1883", ":::*", False),
            ("*:1883", "*:*", False),
        ]:
            with self.subTest(local=local, peer=peer):
                setup = f"MQTT_PORT=1883\nLISTENER={shlex.quote(f'LISTEN 0 128 {local} {peer}')}\n"
                setup += """ss() { printf '%s\\n' "$LISTENER"; }
export -f ss
export LISTENER
remote() { bash -c "$1"; }
check() { shift; "$@"; }
"""
                result = subprocess.run(
                    ["bash", "-eu", "-o", "pipefail", "-c", setup + check],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)

    def test_selected_and_peer_prefixes_match_browser_whitespace_normalization(self):
        script = (REPO / "scripts/verify-pi.sh").read_text()
        preflight = script[script.index("inv() {") : script.index('PI="$(inv host)"')]
        for selected, peer, expected_selected, expected_peer in [
            ("  Front  fixtures  ", "Hall\u00a0\u00a0fixtures", "Front fixtures : ", "Hall fixtures: "),
            ("\ufeffFront\u2003fixtures", "  PA [main]  ", "Front fixtures: ", "PA [main] : "),
        ]:
            with self.subTest(selected=selected, peer=peer):
                inventory = {
                    "_meta": {
                        "hostvars": {
                            "selected": {"ansible_host": "10.0.0.20", "stagebox_power_label": selected},
                            "peer": {"ansible_host": "10.0.0.21", "stagebox_power_label": peer},
                        }
                    },
                    "shelly": {"hosts": ["selected", "peer"]},
                }
                setup = f"PYTHON={shlex.quote(sys.executable)}\nROOT={shlex.quote(str(REPO))}\nDEVICE=selected\n"
                setup += f"INVENTORY={shlex.quote(json.dumps(inventory))}\n"
                result = subprocess.run(
                    ["bash", "-eu", "-o", "pipefail", "-c", setup + preflight + "inv label\ninv other_devices\n"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(result.stdout, expected_selected + "\npeer\ttrue\t" + expected_peer + "\n")

    def test_group_selection_and_peer_controls(self):
        script = (REPO / "scripts/verify-pi.sh").read_text()
        preflight = script[script.index("inv() {") : script.index('PI="$(inv host)"')]
        group = {"name": "audio", "label": "Audio", "members": ["rack", "speakers"], "delay_ms": 2000}
        inventory = {
            "_meta": {
                "hostvars": {
                    "pi": {"stagebox_power_groups": [group]},
                    "lighting": {"ansible_host": "10.0.0.20", "stagebox_power_label": "Lighting"},
                    "rack": {"ansible_host": "10.0.0.21", "stagebox_power_lighting": False},
                    "speakers": {"ansible_host": "10.0.0.22", "stagebox_power_lighting": False},
                }
            },
            "stagebox": {"hosts": ["pi"]},
            "shelly": {"hosts": ["lighting", "rack", "speakers"]},
        }
        for selected in ["audio", "rack", "speakers", "lighting"]:
            with self.subTest(selected=selected):
                setup = f"PYTHON={shlex.quote(sys.executable)}\nROOT={shlex.quote(str(REPO))}\nDEVICE={selected}\n"
                setup += f"INVENTORY={shlex.quote(json.dumps(inventory))}\n"
                result = subprocess.run(
                    [
                        "bash",
                        "-eu",
                        "-o",
                        "pipefail",
                        "-c",
                        setup + preflight + "inv device\ninv device_count\ninv label\ninv other_devices\n",
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                expected = (
                    "lighting\n2\n\naudio\tfalse\t\n" if selected == "lighting" else "audio\n2\n\nlighting\ttrue\t\n"
                )
                self.assertEqual(result.stdout, expected)

    def test_power_prefixes_count_supplies_on_each_page(self):
        script = (REPO / "scripts/verify-pi.sh").read_text()
        preflight = script[script.index("inv() {") : script.index('PI="$(inv host)"')]
        for roles, selected, expected in [
            ([True, False], "first", "\nsecond\tfalse\t\n"),
            ([True, True, False], "first", "First: \nsecond\ttrue\tSecond: \nthird\tfalse\t\n"),
            ([True, False, False], "second", "Second: \nfirst\ttrue\t\nthird\tfalse\tThird: \n"),
            ([False], "first", "\n"),
        ]:
            with self.subTest(roles=roles, selected=selected):
                names = ["first", "second", "third"][: len(roles)]
                inventory = {
                    "_meta": {
                        "hostvars": {
                            name: {
                                "ansible_host": f"10.0.0.{index + 20}",
                                "stagebox_power_lighting": lighting,
                                "stagebox_power_label": name.capitalize(),
                            }
                            for index, (name, lighting) in enumerate(zip(names, roles, strict=True))
                        }
                    },
                    "shelly": {"hosts": names},
                }
                setup = f"PYTHON={shlex.quote(sys.executable)}\nROOT={shlex.quote(str(REPO))}\nDEVICE={selected}\n"
                setup += f"INVENTORY={shlex.quote(json.dumps(inventory))}\n"
                result = subprocess.run(
                    ["bash", "-eu", "-o", "pipefail", "-c", setup + preflight + "inv label\ninv other_devices\n"],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(result.stdout, expected)

    def test_zone_cleanup_checks_both_layers_without_stopping_other_zones(self):
        script = (REPO / "scripts/verify-pi.sh").read_text()
        helpers = script[script.index("qlc_zone_none_running() {") : script.index("# Recovery is automatic")]
        for running, probe_ok, success in [
            ("Stagebox hall brightness full\nStagebox hall colour white", True, True),
            ("Stagebox stage brightness half", True, False),
            ("STAGEBOX STAGE COLOUR WHITE", True, False),
            ("", False, False),
        ]:
            with self.subTest(running=running, probe_ok=probe_ok):
                setup = f"PYTHON={shlex.quote(sys.executable)}\nSCENE='stage brightness half'\n"
                setup += f"RUNNING={shlex.quote(running)}\nPROBE_OK={str(probe_ok).lower()}\n"
                stubs = """
dashboard() { [[ "$*" == 'scene-off stage brightness half lights' ]] || return 9; echo stage; }
qlc_running() { "$PROBE_OK" || return 1; printf '%s\\n' "$RUNNING"; }
wait_for() { shift; "$@"; }
"""
                result = subprocess.run(
                    ["bash", "-eu", "-o", "pipefail", "-c", setup + helpers + stubs + "stop_scene_via_button"],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)

    def test_failure_cleanup_uses_zone_off_before_restoring_supplies(self):
        script = (REPO / "scripts/verify-pi.sh").read_text()
        cleanup = script[script.index("cleanup() {") : script.index("trap cleanup EXIT")]
        with tempfile.TemporaryDirectory() as temp:
            calls = Path(temp) / "calls"
            setup = f"CALLS={shlex.quote(str(calls))}\n"
            stubs = """
PLUG_BLOCKED=false BROKER_STOPPED=false APP_STOPPED=false QLC_PROGRAM=false SCREEN_DESKTOP=false
AUTOMATIC_EXERCISING=false
PLUG_EXERCISING=true POWER_LIGHTING=false APP_PORT=1880
wait_for() { return 0; }
qlc_any_running() { return 0; }
stop_scene_via_button() { echo zone-off >> "$CALLS"; }
restore_plug() { echo restore-selected >> "$CALLS"; }
restore_other_supplies() { echo restore-peers >> "$CALLS"; }
"""
            result = subprocess.run(
                ["bash", "-eu", "-o", "pipefail", "-c", setup + stubs + cleanup + "cleanup"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(calls.read_text().splitlines(), ["zone-off", "restore-selected", "restore-peers"])

    def test_power_button_routing_preserves_scene_labels_and_selection(self):
        script = (REPO / "scripts/verify-pi.sh").read_text()
        helpers = script[script.index('NODE_DEPS="') : script.index("plug_call() {")]
        powers = (
            "Turn power on",
            "Turn power off",
            "Unreachable",
            "Unknown",
            "Powering on",
            "Powering off",
        )
        scenes = ("Powerful Show", "power station", "Power turning off soon")
        with tempfile.TemporaryDirectory() as temp:
            calls = Path(temp) / "calls"
            for count, prefix in ((1, ""), (2, "Lighting: ")):
                for power, page in ((power, page) for power in powers for page in ("lights", "sound")):
                    with self.subTest(count=count, power=power, page=page):
                        calls.unlink(missing_ok=True)
                        buttons = [f"enabled\t{prefix}{power}"]
                        if count > 1:
                            buttons.append("enabled\tPA: Unreachable")
                        buttons += [f"enabled\t{scene}" for scene in scenes] + ["enabled\tAll off", "enabled\tHelp"]
                        setup = "ROOT=fixture\nPI=fixture\nAPP_PORT=1880\n"
                        setup += f"POWER_PREFIX={shlex.quote(prefix)}\nCALLS={shlex.quote(str(calls))}\n"
                        setup += f"BUTTONS={shlex.quote(chr(10).join(buttons))}\n"
                        setup += f'inv() {{ [[ "$1" == device_count ]] && echo {count}; }}\n'
                        stubs = """
node() {
    case "$4" in
        list) printf '%s\\n' "$BUTTONS" ;;
        first-scene) printf 'Powerful Show\\n'; printf '%s\\t%s\\n' "$3" "$4" >> "$CALLS" ;;
        click) printf '%s\\t%s\\t%s\\n' "$3" "$4" "$5" >> "$CALLS" ;;
        *) return 9 ;;
    esac
}
"""
                        actions = (
                            f"dashboard click {shlex.quote(power)} {page}\n"
                            f"button_is enabled {shlex.quote(power)} {page}\n"
                        )
                        for scene in scenes:
                            actions += f"dashboard click {shlex.quote(scene)}\nbutton_is enabled {shlex.quote(scene)}\n"
                        actions += '[[ "$(first_scene)" == "Powerful Show" ]]\n'
                        result = subprocess.run(
                            ["bash", "-eu", "-o", "pipefail", "-c", setup + stubs + helpers + actions],
                            capture_output=True,
                            text=True,
                            check=False,
                        )
                        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                        self.assertEqual(
                            calls.read_text().splitlines(),
                            [f"{page}\tclick\t{prefix}{power}"]
                            + [f"lights\tclick\t{scene}" for scene in scenes]
                            + ["lights\tfirst-scene"],
                        )

    def test_invalid_selected_or_peer_names_fail_before_any_remote_commands(self):
        script = (REPO / "scripts/verify-pi.sh").read_text()
        start = script.index("inv() {")
        end = script.index('PI="$(inv host)"', start)
        with tempfile.TemporaryDirectory() as temp:
            attempted = Path(temp) / "remote"
            injected = Path(temp) / "injected"
            malicious = f"device'; touch {injected}; #"
            for selected, peers, success in [
                ("valid-name_2", ["valid-name_2", "other-device_3"], True),
                (malicious, [malicious], False),
                ("valid", ["valid", malicious], False),
                (malicious, ["valid"], False),
                ("valid", ["valid", "peer$(touch injected)"], False),
                ("valid", ["valid", "peer\nextra"], False),
                ("unknown", ["valid"], False),
                ("", [], True),
            ]:
                with self.subTest(selected=selected, peers=peers):
                    attempted.unlink(missing_ok=True)
                    inventory = {
                        "_meta": {"hostvars": {name: {"ansible_host": "10.0.0.20"} for name in peers}},
                        "shelly": {"hosts": peers},
                    }
                    setup = f"PYTHON={shlex.quote(sys.executable)}\nROOT={shlex.quote(str(REPO))}\n"
                    setup += f"DEVICE={shlex.quote(selected)}\nINVENTORY={shlex.quote(json.dumps(inventory))}\n"
                    # The script uses set -uo pipefail, so its explicit preflight must propagate failure.
                    result = subprocess.run(
                        [
                            "bash",
                            "-u",
                            "-o",
                            "pipefail",
                            "-c",
                            setup + script[start:end] + f"touch {shlex.quote(str(attempted))}\n",
                        ],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
                    self.assertEqual(attempted.exists(), success)
                    self.assertFalse(injected.exists())
                    if not success:
                        self.assertEqual(result.returncode, 2)

    def test_inventory_fields_are_validated_before_remote_commands(self):
        script = (REPO / "scripts/verify-pi.sh").read_text()
        preflight = script[script.index("inv() {") : script.index('PI="$(inv host)"')]
        with tempfile.TemporaryDirectory() as temp:
            attempted = Path(temp) / "remote"
            injected = Path(temp) / "injected"
            malicious = f"10.0.0.20; touch {injected}; #"
            cases = (
                [
                    ("selected", "ansible_host", value, False)
                    for value in (
                        malicious,
                        "10.0.0.20\n",
                        "10.0.0.20\r",
                        "0.0.0.0",
                        "8.8.8.8",
                        "10.0.0.0/24",
                        "shelly.local",
                        "10.0.0.256",
                        "010.0.0.20",
                        "10.00.0.20",
                        "172.16.00.20",
                        "192.168.1.020",
                        123,
                    )
                ]
                + [
                    ("peer", "ansible_host", malicious, False),
                    ("peer", "stagebox_power_label", "peer\ninjected\tfalse\tlabel", False),
                    ("selected", "stagebox_power_label", "selected\r", False),
                    ("selected", "stagebox_power_label", "", False),
                    ("peer", "stagebox_power_label", "", False),
                    ("peer", "stagebox_power_label", None, False),
                    ("peer", "stagebox_power_label", 42, False),
                    ("selected", "stagebox_power_label", "Fixture supply", True),
                ]
                + [
                    ("pi", "stagebox_mqtt_port", value, False)
                    for value in (f"1883; touch {injected}; #", "1883\n", "1883\r", 0, 65536, 1883.5, True)
                ]
                + [("pi", "stagebox_mqtt_port", value, True) for value in (1, 65535, "1883")]
                + [("selected", "ansible_host", value, True) for value in ("10.0.0.20", "172.16.0.20", "192.168.1.20")]
                + [
                    (name, "stagebox_power_lighting", value, False)
                    for name in ("selected", "peer")
                    for value in (
                        f"true\nattacker'; touch {injected}; #",
                        "true\tfalse",
                        "true",
                        "false",
                        None,
                        0,
                        1,
                        [],
                        {},
                    )
                ]
                + [
                    (name, "stagebox_power_lighting", value, True)
                    for name in ("selected", "peer")
                    for value in (True, False)
                ]
            )
            for name, key, value, success in cases:
                with self.subTest(name=name, key=key, value=value):
                    attempted.unlink(missing_ok=True)
                    inventory = {
                        "_meta": {
                            "hostvars": {
                                "pi": {"ansible_host": "pi.local", "stagebox_mqtt_port": 1883},
                                "selected": {"ansible_host": "10.0.0.20"},
                                "peer": {"ansible_host": "10.0.0.21"},
                            }
                        },
                        "stagebox": {"hosts": ["pi"]},
                        "shelly": {"hosts": ["selected", "peer"]},
                    }
                    inventory["_meta"]["hostvars"][name][key] = value
                    setup = f"PYTHON={shlex.quote(sys.executable)}\nROOT={shlex.quote(str(REPO))}\nDEVICE=selected\n"
                    setup += f"INVENTORY={shlex.quote(json.dumps(inventory))}\n"
                    result = subprocess.run(
                        [
                            "bash",
                            "-u",
                            "-o",
                            "pipefail",
                            "-c",
                            setup + preflight + f"touch {shlex.quote(str(attempted))}\n",
                        ],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(result.returncode, 0 if success else 2, result.stdout + result.stderr)
                    self.assertEqual(attempted.exists(), success)
                    self.assertFalse(injected.exists())

    def exercise(self, lighting):
        script = (REPO / "scripts/verify-pi.sh").read_text()
        start = script.index('    echo "== exercise: Shelly plug and dashboard Power button"')
        end = script.index('    echo "== exercise: plug fail-safe"', start)
        stubs = """
QUICK=true
INITIAL_OUTPUT=false
check() { echo "$1"; shift; "$@"; }
ok() { return 0; }
prepare_other_supplies() { return 0; }
first_scene() { echo 'Test scene'; }
button_is() { return 0; }
power_on_via_button() { return 0; }
power_off_via_button() { return 0; }
start_scene_via_button() { return 0; }
stop_scene_via_button() { echo 'zone Off'; }
block_plug() { return 0; }
unblock_plug() { return 0; }
press_until() { return 0; }
recovered_after_unblock() { return 0; }
plug_is() { return 0; }
qlc_any_running() { return 0; }
qlc_none_running() { return 0; }
wait_for() { shift; "$@"; }
dashboard() { echo "dashboard $*"; }
"""
        result = subprocess.run(
            ["bash", "-eu", "-c", f"POWER_LIGHTING={str(lighting).lower()}\n" + stubs + script[start:end]],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def test_independent_load_preserves_scene_controls_and_qlc(self):
        output = self.exercise(False)
        self.assertNotIn("scene buttons are disabled", output)
        self.assertNotIn("QLC+ has no function running after power off", output)
        self.assertIn("independent device OFF leaves QLC+ running", output)
        self.assertIn("independent device outage leaves scene buttons enabled", output)
        self.assertIn("zone Off", output)
        self.assertNotIn("dashboard click All off", output)

    def test_lighting_supply_still_exercises_scene_gate_and_shutdown(self):
        output = self.exercise(True)
        self.assertIn("scene buttons are disabled while the plug is off", output)
        self.assertIn("scene buttons are disabled while the plug is unreachable", output)
        self.assertIn("QLC+ has no function running after power off", output)
        self.assertNotIn("independent device", output)

    def test_every_peer_is_snapshotted_and_restored_after_service_outages(self):
        script = (REPO / "scripts/verify-pi.sh").read_text()
        inv = script[script.index("inv() {") : script.index('PI="$(inv host)"')]
        helpers = script[script.index("prepare_other_supplies() {") : script.index("# Expanded by the shell on the Pi")]
        peers = {
            "selected": {},
            "lighting-peer": {},
            "independent-on": {"stagebox_power_lighting": False},
            "independent-off": {"stagebox_power_lighting": False},
        }
        for index, variables in enumerate(peers.values(), start=20):
            variables["ansible_host"] = f"10.0.0.{index}"
        inventory = {"_meta": {"hostvars": peers}, "shelly": {"hosts": list(peers)}}
        setup = f"PYTHON={shlex.quote(sys.executable)}\nROOT={shlex.quote(str(REPO))}\nDEVICE=selected\n"
        setup += f"INVENTORY={shlex.quote(json.dumps(inventory))}\n"
        stubs = """
PI=fixture
APP_DIR=fixture
APP_PORT=1880
CONFIG_DIR=fixture
OTHER_RESTORE_NAMES=()
OTHER_RESTORE_PREFIXES=()
OTHER_RESTORE_OUTPUTS=()
# Plain variables (output_<name with _ for ->) rather than an associative array, for bash 3.2.
names=(lighting-peer independent-on independent-off)
output_lighting_peer=false
output_independent_on=true
output_independent_off=false
get_output() { local var="output_${1//-/_}"; printf '%s' "${!var}"; }
set_output() { printf -v "output_${1//-/_}" '%s' "$2"; }
remote() {
  local name
  for name in "${names[@]}"; do
    if [[ "$1" == *"'$name'"* ]]; then printf '%s\\n' "$(get_output "$name")"; return; fi
  done
  return 1
}
node() {
  local label="${@: -1}" name
  for name in "${names[@]}"; do
    if [[ "$label" == "$name: Turn power on" ]]; then set_output "$name" true; echo "ON $name"; return; fi
    if [[ "$label" == "$name: Turn power off" ]]; then set_output "$name" false; echo "OFF $name"; return; fi
  done
  return 1
}
dashboard() {
  local name
  for name in "${names[@]}"; do
    if [[ "$(get_output "$name")" == true ]]; then printf 'enabled\\t%s: Turn power off\\n' "$name";
    else printf 'enabled\\t%s: Turn power on\\n' "$name"; fi
  done
}
wait_for() { shift; "$@"; }
"""
        for outage in (False, True):
            with self.subTest(outage=outage):
                actions = """prepare_other_supplies
[[ "${#OTHER_RESTORE_NAMES[@]}" == 3 ]]
[[ "$output_independent_on" == true && "$output_independent_off" == false ]]
"""
                if outage:
                    actions += 'for name in "${names[@]}"; do set_output "$name" false; done\n'
                actions += """restore_other_supplies
[[ "$output_lighting_peer" == false && "$output_independent_on" == true ]]
[[ "$output_independent_off" == false && "${#OTHER_RESTORE_NAMES[@]}" == 0 ]]
"""
                result = subprocess.run(
                    ["bash", "-eu", "-o", "pipefail", "-c", setup + inv + stubs + helpers + actions],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("ON lighting-peer", result.stdout)
                self.assertNotIn("ON independent-off", result.stdout)
                self.assertEqual("ON independent-on" in result.stdout, outage)


if __name__ == "__main__":
    unittest.main()
