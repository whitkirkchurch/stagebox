"""Execute provisioning guards and reseeding against disposable local files, without hardware."""

from __future__ import annotations

import copy
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml
from ansible import constants

from stagebox.config import Configuration, DashboardConfig, SiteConfig
from stagebox.controller import Controller

REPO = Path(__file__).resolve().parents[2]
# Use the current test venv's Ansible.
ANSIBLE = Path(sys.executable).parent / "ansible-playbook"


def tasks(path):
    return yaml.safe_load((REPO / path).read_text())


class ProvisioningTests(unittest.TestCase):
    def run_play(
        self,
        play,
        inventory=None,
        *,
        broker_cleanup=None,
        broker_firewall=None,
        shelly_rpc=None,
        verbose=False,
        limit=None,
    ):
        with tempfile.TemporaryDirectory(prefix="stagebox-provisioning-") as temp:
            root = Path(temp)
            playbook = root / "play.yml"
            inventory_file = root / "inventory.yml"
            if shelly_rpc is not None:
                shelly_role = root / "roles/shelly"
                shutil.copytree(REPO / "roles/shelly", shelly_role)
                shutil.copytree(REPO / "roles/common", root / "roles/common")
                (shelly_role / "tasks/rpc.yml").write_text(yaml.safe_dump(shelly_rpc))
                (shelly_role / "tasks/heartbeat_script.yml").write_text(
                    yaml.safe_dump([{"ansible.builtin.debug": {"msg": "script deployment boundary"}}])
                )
            if broker_cleanup is not None or broker_firewall is not None:
                broker_role = root / "roles/mosquitto"
                shutil.copytree(REPO / "roles/mosquitto", broker_role)
                if broker_cleanup is not None:
                    (broker_role / "tasks/absent.yml").write_text(yaml.safe_dump(broker_cleanup))
                if broker_firewall is not None:
                    (broker_role / "tasks/firewall.yml").write_text(yaml.safe_dump(broker_firewall))
                play = copy.deepcopy(play)
                play.setdefault("vars", {}).setdefault("stagebox_enable_ufw", False)
                play["vars"].setdefault("mosquitto_firewall_rules_file", str(root / "firewall.json"))
            play = copy.deepcopy(play)
            play.setdefault("vars", {})["stagebox_device_defaults_file"] = str(REPO / "src/stagebox/defaults.json")
            play["vars"].setdefault(
                "stagebox_device_defaults", json.loads((REPO / "src/stagebox/defaults.json").read_text())
            )
            playbook.write_text(
                yaml.safe_dump(
                    [{"hosts": "localhost", "connection": "local", "gather_facts": False, "become": False, **play}]
                )
            )
            inventory_file.write_text(yaml.safe_dump(inventory or {"all": {"hosts": {"localhost": {}}}}))
            return subprocess.run(
                [
                    str(ANSIBLE),
                    *(["-vvv"] if verbose else []),
                    *(["--limit", limit] if limit else []),
                    "-i",
                    str(inventory_file),
                    str(playbook),
                ],
                cwd=REPO,
                env={
                    **os.environ,
                    "ANSIBLE_HOME": str(root / "ansible"),
                    "ANSIBLE_ROLES_PATH": os.pathsep.join([str(root / "roles"), str(REPO / "roles")]),
                    "ANSIBLE_COLLECTIONS_PATH": os.pathsep.join(constants.COLLECTIONS_PATHS),
                },
                capture_output=True,
                text=True,
                check=False,
                timeout=60,
            )

    def test_renamed_kiosk_settings_fail_before_provisioning(self):
        guard = tasks("roles/common/tasks/main.yml")[0]
        for name in ["kiosk_nodered_wait_attempts", "kiosk_nodered_wait_delay_seconds"]:
            with self.subTest(name=name):
                result = self.run_play({"tasks": [guard], "vars": {name: 7}})
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("Rename them in vars.yml", result.stdout)
        result = self.run_play(
            {"tasks": [guard], "vars": {"kiosk_app_wait_attempts": 7, "kiosk_app_wait_delay_seconds": 2}}
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_inventory_template_keeps_vnc_password_in_the_secrets_section(self):
        source = (REPO / "inventory/group_vars/stagebox/vars.yml.example").read_text()
        start = source.index("# --- Secrets:")
        end = source.index("# --- Behaviour", start)
        secrets = yaml.safe_load(source[start:end])
        self.assertIn("stagebox_vnc_virtual_password", secrets)
        self.assertEqual(
            secrets["stagebox_vnc_virtual_password"],
            tasks("roles/vnc/defaults/main.yml")["stagebox_vnc_virtual_password"],
        )

    def test_zero_devices_reconcile_broker_without_credentials(self):
        site = tasks("playbooks/site.yml")[0]
        broker = next(role for role in site["roles"] if role["role"] == "mosquitto")
        for managed, service_exists in [(False, True), (True, True), (True, False)]:
            with self.subTest(managed=managed, service_exists=service_exists), tempfile.TemporaryDirectory() as temp:
                cleanup = tasks("roles/mosquitto/tasks/absent.yml")
                paths = [Path(temp) / Path(path).name for path in cleanup[0]["loop"]]
                cleanup[0]["loop"] = [str(path) for path in paths]
                if managed:
                    for path in paths:
                        path.write_text("previously managed")
                block = cleanup[1]["block"]
                # Stub the service boundary; execute real conditions and filesystem cleanup locally.
                block[0] = {
                    "ansible.builtin.set_fact": {
                        "ansible_facts": {"services": {"mosquitto.service": {}} if service_exists else {}}
                    }
                }
                service = block[1].pop("ansible.builtin.systemd")
                self.assertEqual(service, {"name": "mosquitto", "enabled": False, "state": "stopped"})
                block[1]["ansible.builtin.debug"] = {"msg": "managed broker stop/disable requested"}
                for attempt in range(2):
                    result = self.run_play({"roles": [broker]}, broker_cleanup=cleanup)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertTrue(all(not path.exists() for path in paths))
                    self.assertEqual(
                        "managed broker stop/disable requested" in result.stdout,
                        managed and service_exists and attempt == 0,
                    )
                    self.assertNotIn("Validate broker credentials", result.stdout)
                    self.assertNotIn("Install Mosquitto and diagnostic clients", result.stdout)
                    if not managed or attempt == 1:
                        self.assertRegex(result.stdout, r"changed=0\s+")

    def test_account_passwords_must_be_distinct(self):
        validation = tasks("roles/mosquitto/tasks/present.yml")[:3]
        for name, first, second, success in [
            ("distinct", "first-device-password", "second-device-password", True),
            ("device reuse", "first-device-password", "first-device-password", False),
            ("application account reuse", "broker-account-password", "second-device-password", False),
        ]:
            with self.subTest(name=name):
                inventory = {
                    "all": {
                        "hosts": {"localhost": {}},
                        "children": {
                            "shelly": {
                                "hosts": {
                                    "first": {"stagebox_shelly_mqtt_password": first},
                                    "second": {"stagebox_shelly_mqtt_password": second},
                                }
                            }
                        },
                    }
                }
                result = self.run_play(
                    {
                        "tasks": validation,
                        "vars": {
                            "stagebox_mqtt_password": "broker-account-password",
                            "stagebox_mqtt_user": "stagebox",
                            "stagebox_mqtt_lan_address": "10.0.0.10",
                            "stagebox_mqtt_port": 1883,
                        },
                    },
                    inventory,
                )
                self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
                self.assertNotIn(first, result.stdout + result.stderr)
                self.assertNotIn(second, result.stdout + result.stderr)

    def test_power_labels_are_validated_before_site_config_rendering(self):
        guard = next(
            task for task in tasks("roles/app/tasks/main.yml") if task["name"] == "Validate managed power device labels"
        )
        for name, override, success in [
            ("first", {}, True),
            ("first", {"stagebox_power_label": "Front fixtures"}, True),
            ("first", {"stagebox_power_label": ""}, False),
            ("second", {"stagebox_power_label": ""}, False),
            ("second", {"stagebox_power_label": None}, False),
            ("second", {"stagebox_power_label": 42}, False),
            ("second", {"stagebox_power_label": "Side\nfixtures"}, False),
        ]:
            with self.subTest(name=name, override=override), tempfile.TemporaryDirectory() as temp:
                site_file = Path(temp) / "site.json"
                result = self.run_play(
                    {
                        "tasks": [
                            guard,
                            {
                                "ansible.builtin.template": {
                                    "src": str(REPO / "roles/app/templates/site.json.j2"),
                                    "dest": str(site_file),
                                    "mode": "0600",
                                },
                                "no_log": True,
                            },
                        ],
                        "vars": {
                            **tasks("roles/common/defaults/main.yml"),
                            **tasks("roles/app/defaults/main.yml"),
                            "stagebox_power_groups": [],
                            "stagebox_shelly_heartbeat_expect_ms": 60000,
                            "stagebox_mqtt_port": 1883,
                            "stagebox_mqtt_user": "stagebox",
                            "app_maintenance_pin": "",
                            "app_audio_enabled": False,
                            "app_bluetooth_enabled": False,
                            "stagebox_qlc_port": 9999,
                            "app_reboot_script": "/test/reboot",
                            "app_blank_dismiss_script": "/test/wake",
                            "app_host_info_script": "/test/info",
                        },
                    },
                    {
                        "all": {
                            "hosts": {"localhost": {}},
                            "children": {
                                "shelly": {
                                    "hosts": {
                                        "first": override if name == "first" else {},
                                        "second": override if name == "second" else {},
                                    }
                                }
                            },
                        }
                    },
                )
                self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
                self.assertEqual(site_file.exists(), success)
                if not success:
                    self.assertIn("Power labels must be nonempty text", result.stdout)
                    continue
                site = json.loads(site_file.read_text())
                expected = [override.get("stagebox_power_label", "first"), "second"]
                self.assertEqual([d["label"] for d in site["powerDevices"]], expected)
                # Individual supply buttons are shown in manual mode.
                dashboard_config = tasks("roles/app/defaults/main.yml")["app_dashboard_config"]
                dashboard = DashboardConfig.model_validate({**dashboard_config, "automaticLightingPower": False})
                controller = Controller(Configuration(dashboard, SiteConfig.model_validate(site)))
                _, session = controller.session(None)
                buttons = [
                    button["label"]
                    for section in controller.snapshot(session)["sections"]
                    for button in section["buttons"]
                ]
                for label in expected:
                    self.assertIn(label + ": Unreachable", buttons)

    def test_example_passwords_are_rejected_before_rendering_credentials(self):
        examples = [
            tasks("inventory/group_vars/stagebox/vars.yml.example")["stagebox_mqtt_password"],
            tasks("inventory/hosts.yml.example")["all"]["children"]["shelly"]["hosts"]["shelly-lighting"][
                "stagebox_shelly_mqtt_password"
            ],
            "<unique random password, at least 16 characters>",
        ]
        for account in ("broker", "device"):
            for password in examples:
                with self.subTest(account=account, password=password), tempfile.TemporaryDirectory() as temp:
                    password_file = Path(temp) / "passwords"
                    site_file = Path(temp) / "site.json"
                    render = []
                    for template, destination in [
                        ("roles/mosquitto/templates/stagebox.passwd.j2", password_file),
                        ("roles/app/templates/site.json.j2", site_file),
                    ]:
                        render.append(
                            {
                                "ansible.builtin.template": {
                                    "src": str(REPO / template),
                                    "dest": str(destination),
                                    "mode": "0600",
                                },
                                "no_log": True,
                            }
                        )
                    inventory = {
                        "all": {
                            "hosts": {"localhost": {}},
                            "children": {
                                "shelly": {
                                    "hosts": {
                                        "device": {
                                            "stagebox_shelly_mqtt_password": password
                                            if account == "device"
                                            else "valid-device-test-password"
                                        }
                                    }
                                }
                            },
                        }
                    }
                    result = self.run_play(
                        {
                            "tasks": tasks("roles/mosquitto/tasks/present.yml")[:3] + render,
                            "vars": {
                                "stagebox_mqtt_password": password
                                if account == "broker"
                                else "valid-broker-test-password",
                                "stagebox_mqtt_user": "stagebox",
                                "stagebox_mqtt_lan_address": "10.0.0.10",
                                "stagebox_mqtt_port": 1883,
                                "stagebox_power_groups": [],
                                "stagebox_shelly_heartbeat_expect_ms": 60000,
                                "app_maintenance_pin": "",
                                "app_audio_enabled": False,
                                "app_bluetooth_enabled": False,
                                "stagebox_qlc_port": 9999,
                                "app_reboot_script": "/test/reboot",
                                "app_blank_dismiss_script": "/test/wake",
                                "app_host_info_script": "/test/info",
                            },
                        },
                        inventory,
                        verbose=True,
                    )
                    self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertFalse(password_file.exists())
                    self.assertFalse(site_file.exists())
                    self.assertNotIn(password, result.stdout + result.stderr)
                    self.assertIn("censored", result.stdout)

    def shelly_configuration(
        self,
        address,
        password,
        success,
        *,
        name="device",
        port=1883,
        broker_password="valid-broker-test-password",
        broker_user="stagebox",
        ui_component="PLUGUK_UI",
        button_mode=None,
    ):
        # Run the standalone play's actual defaults and role. Stub only RPC/script hardware edges.
        standalone = tasks("playbooks/shelly.yml")[1]
        pre_tasks = copy.deepcopy(standalone["pre_tasks"])
        pre_tasks[0]["ansible.builtin.include_vars"]["file"] = str(REPO / "roles/common/defaults/main.yml")
        with tempfile.TemporaryDirectory() as temp:
            rpc_calls = Path(temp)
            result = self.run_play(
                {
                    "hosts": standalone["hosts"],
                    "pre_tasks": pre_tasks,
                    "roles": standalone["roles"],
                    "vars": {
                        "stagebox_mqtt_lan_address": address,
                        "stagebox_mqtt_port": port,
                        "stagebox_mqtt_password": broker_password,
                        "stagebox_mqtt_user": broker_user,
                        "stagebox_shelly_wifi_ssid": "test-lan",
                        "stagebox_shelly_wifi_password": "test-wifi-password",
                    },
                },
                {
                    "all": {
                        "children": {
                            "shelly": {
                                "hosts": {
                                    name: {
                                        "stagebox_shelly_mqtt_password": password,
                                        **({"stagebox_shelly_button_mode": button_mode} if button_mode else {}),
                                    }
                                }
                            }
                        }
                    }
                },
                shelly_rpc=[
                    {
                        "ansible.builtin.copy": {
                            "content": "{{ shelly_rpc_params | default({}) | to_json }}",
                            "dest": str(rpc_calls / "{{ shelly_rpc_method }}.json"),
                            "mode": "0600",
                        },
                        "no_log": True,
                    },
                    {
                        "ansible.builtin.set_fact": {
                            "shelly_rpc_result": {
                                "json": {
                                    "result": {
                                        "restart_required": False,
                                        "methods": [ui_component + ".SetConfig"],
                                    }
                                }
                            }
                        }
                    },
                ],
                verbose=True,
            )
            self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
            self.assertNotIn(password, result.stdout + result.stderr)
            self.assertNotIn(broker_password, result.stdout + result.stderr)
            if success:
                button_config = json.loads((rpc_calls / (ui_component + ".SetConfig.json")).read_text())
                self.assertEqual(
                    button_config,
                    {"config": {"controls": {"switch:0": {"in_mode": button_mode or "detached"}}}},
                )
                config = json.loads((rpc_calls / "MQTT.SetConfig.json").read_text())["config"]
                self.assertEqual(config["server"], address + ":" + str(port))
                self.assertEqual(config["pass"], password)
                self.assertEqual(config["user"], name)
                # The documented Gen2 schema distinguishes RPC from native component control.
                self.assertLessEqual(
                    set(config),
                    {
                        "enable",
                        "server",
                        "user",
                        "pass",
                        "topic_prefix",
                        "rpc_ntf",
                        "status_ntf",
                        "enable_rpc",
                        "enable_control",
                        "ssl_ca",
                        "use_client_cert",
                    },
                )
                for flag in ("rpc_ntf", "status_ntf", "enable_rpc", "enable_control", "use_client_cert"):
                    self.assertIs(config[flag], False)
                self.assertIsNone(config["ssl_ca"])
                self.assertTrue((rpc_calls / "WiFi.SetConfig.json").exists())
            else:
                self.assertEqual(list(rpc_calls.iterdir()), [], "invalid config must fail before any RPC")
                self.assertIn("Require MQTT broker configuration", result.stdout)
                self.assertIn("censored", result.stdout)

    def test_shelly_button_mode_uses_model_ui_and_inventory_override(self):
        for component, mode in [("PLUGUK_UI", None), ("PLUGS_UI", "momentary")]:
            with self.subTest(component=component, mode=mode):
                self.shelly_configuration(
                    "10.0.0.10", "valid-device-test-password", True, ui_component=component, button_mode=mode
                )

    def test_grouped_provisioning_checks_every_member_before_any_writes(self):
        for limit, output, unreachable, serial, success in [
            ("rack", False, False, None, False),
            ("speakers", False, False, None, False),
            ("rack,speakers", True, False, None, False),
            ("rack,speakers", False, True, None, False),
            ("rack,speakers", False, False, 1, False),
            ("rack,speakers", False, False, None, True),
            (None, True, False, None, False),
            (None, False, False, None, True),
            ("lights", True, False, None, True),
        ]:
            with self.subTest(limit=limit, output=output, unreachable=unreachable, serial=serial):
                play = copy.deepcopy(tasks("playbooks/shelly.yml")[1])
                del play["vars_files"]
                play["pre_tasks"][0]["ansible.builtin.include_vars"]["file"] = str(
                    REPO / "roles/common/defaults/main.yml"
                )
                if serial:
                    play["serial"] = serial
                play["vars"] = {
                    "stagebox_power_groups": [
                        {"name": "audio", "label": "Sound", "members": ["rack", "speakers"], "delay_ms": 2000}
                    ],
                    "stagebox_mqtt_lan_address": "10.0.0.10",
                    "stagebox_mqtt_password": "valid-broker-test-password",
                    "stagebox_shelly_wifi_ssid": "test-lan",
                    "stagebox_shelly_wifi_password": "test-wifi-password",
                }
                inventory = {
                    "all": {
                        "children": {
                            "shelly": {
                                "hosts": {
                                    name: {
                                        "stagebox_power_lighting": name == "lights",
                                        "stagebox_shelly_mqtt_password": f"valid-{name}-test-password",
                                    }
                                    for name in ["rack", "speakers", "lights"]
                                }
                            }
                        }
                    }
                }
                with tempfile.TemporaryDirectory() as temp:
                    calls = Path(temp)
                    result = self.run_play(
                        play,
                        inventory,
                        limit=limit,
                        shelly_rpc=[
                            {
                                "ansible.builtin.fail": {"msg": "simulated unreachable speakers"},
                                "when": (
                                    "inventory_hostname == 'speakers' and shelly_rpc_method == 'Switch.GetStatus' and "
                                    + str(unreachable).lower()
                                ),
                            },
                            {
                                "ansible.builtin.copy": {
                                    "content": "{{ shelly_rpc_params | default({}) | to_json }}",
                                    "dest": str(calls / "{{ inventory_hostname }}-{{ shelly_rpc_method }}.json"),
                                    "mode": "0600",
                                },
                                "no_log": True,
                            },
                            {
                                "ansible.builtin.set_fact": {
                                    "shelly_rpc_result": {
                                        "json": {
                                            "result": {
                                                "output": "{{ inventory_hostname == 'speakers' and "
                                                + str(output).lower()
                                                + " }}",
                                                "restart_required": False,
                                                "methods": ["PLUGUK_UI.SetConfig"],
                                            }
                                        }
                                    }
                                }
                            },
                        ],
                    )
                    self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
                    recorded = {path.name for path in calls.iterdir()}
                    if success:
                        selected = limit.split(",") if limit else ["rack", "speakers", "lights"]
                        for name in selected:
                            self.assertIn(f"{name}-Switch.SetConfig.json", recorded)
                    else:
                        self.assertTrue(all(name.endswith("-Switch.GetStatus.json") for name in recorded), recorded)
                        if limit in ["rack", "speakers"] or serial:
                            self.assertEqual(recorded, set())

    def test_standalone_shelly_requires_a_password_distinct_from_application(self):
        for password, success in [
            ("valid-broker-test-password", False),
            ("valid-device-test-password", True),
        ]:
            with self.subTest(success=success):
                self.shelly_configuration("10.0.0.10", password, success)

    def test_standalone_shelly_requires_a_username_distinct_from_application(self):
        for broker_user, success in [("device", False), ("different-account", True)]:
            with self.subTest(broker_user=broker_user):
                self.shelly_configuration("10.0.0.10", "valid-device-test-password", success, broker_user=broker_user)

    def test_heartbeat_script_starts_after_mqtt_restart_or_immediately_when_no_restart_is_needed(self):
        heartbeat = tasks("roles/shelly/tasks/heartbeat_script.yml")
        selected = [
            copy.deepcopy(task)
            for task in heartbeat
            if task["name"] in ("Enable Shelly heartbeat script on boot", "Start Shelly heartbeat script")
        ]
        selected.append(copy.deepcopy(tasks("roles/shelly/tasks/main.yml")[-1]))
        for task in selected:
            task["ansible.builtin.include_tasks"] = "{{ playbook_dir }}/roles/shelly/tasks/rpc.yml"
        for restart in (False, True):
            with self.subTest(restart=restart), tempfile.TemporaryDirectory() as temp:
                calls = Path(temp) / "calls.jsonl"
                result = self.run_play(
                    {
                        "tasks": selected,
                        "vars": {
                            "stagebox_shelly_script_id": 1,
                            "stagebox_shelly_script_name": "stagebox-heartbeat",
                            "stagebox_shelly_restart_required": restart,
                            "shelly_rpc_result": {"json": {"result": {"restart_required": False}}},
                        },
                    },
                    shelly_rpc=[
                        {
                            "ansible.builtin.lineinfile": {
                                "path": str(calls),
                                "create": True,
                                "mode": "0600",
                                "line": (
                                    "{{ {'method': shelly_rpc_method, "
                                    "'params': shelly_rpc_params | default({})} | to_json }}"
                                ),
                            }
                        }
                    ],
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                recorded = [json.loads(line) for line in calls.read_text().splitlines()]
                self.assertEqual(
                    [call["method"] for call in recorded],
                    ["Script.SetConfig", "Shelly.Reboot" if restart else "Script.Start"],
                )
                self.assertIs(recorded[0]["params"]["config"]["enable"], True)

    def test_standalone_shelly_rejects_example_device_passwords(self):
        for password in [
            "change-this-device-password",
            "change-this-broker-password",
            "<another unique random password>",
            "test-password-with\rcontrol",
        ]:
            with self.subTest(password=password):
                self.shelly_configuration("10.0.0.10", password, False)

    def test_standalone_shelly_requires_private_ipv4_broker(self):
        for address, success in [
            ("10.0.0.10", True),
            ("172.16.0.10", True),
            ("192.168.1.10", True),
            ("", False),
            ("0.0.0.0", False),
            ("8.8.8.8", False),
            ("127.0.0.1", False),
            ("172.15.0.10", False),
            ("172.32.0.10", False),
            ("10.0.0.256", False),
            ("192.168.1", False),
            ("192.168.1.10:1883", False),
            ("broker.example.org", False),
            ("::1", False),
            ("10.0.0.10\n", False),
            ("192.168.1.10\r", False),
            ("10.0.0.10\nserver injected", False),
            ("010.0.0.10", False),
            ("10.00.0.10", False),
            ("172.16.00.10", False),
            ("192.168.1.010", False),
        ]:
            with self.subTest(address=address):
                self.shelly_configuration(address, "valid-device-test-password", success)

    def test_standalone_shelly_rejects_identifier_and_port_injection(self):
        for name, port in [
            ("device\n", 1883),
            ("device\r", 1883),
            ("device", "1883\n"),
            ("device", "1883; command"),
            ("device", 0),
            ("device", 65536),
        ]:
            with self.subTest(name=name, port=port):
                self.shelly_configuration("10.0.0.10", "valid-device-test-password", False, name=name, port=port)

    def test_broker_rejects_identifier_address_port_and_password_control_characters(self):
        for override, device in [
            ({}, "device"),
            ({"stagebox_mqtt_user": "device"}, "device"),
            ({"stagebox_mqtt_user": "stagebox\n"}, "device"),
            ({"stagebox_mqtt_user": "stagebox\r"}, "device"),
            ({}, "device\n"),
            ({"stagebox_mqtt_lan_address": "10.0.0.10\n"}, "device"),
            ({"stagebox_mqtt_lan_address": "010.0.0.10"}, "device"),
            ({"stagebox_mqtt_lan_address": "10.00.0.10"}, "device"),
            ({"stagebox_mqtt_lan_address": "172.16.00.10"}, "device"),
            ({"stagebox_mqtt_lan_address": "192.168.1.010"}, "device"),
            ({"stagebox_mqtt_port": "1883\n"}, "device"),
            ({"stagebox_mqtt_port": "1883; command"}, "device"),
            ({"stagebox_mqtt_port": 0}, "device"),
            ({"stagebox_mqtt_port": 65536}, "device"),
            ({"stagebox_mqtt_password": "test-password-with\rcontrol"}, "device"),
        ]:
            with self.subTest(override=override, device=device), tempfile.TemporaryDirectory() as temp:
                password_file = Path(temp) / "passwords"
                variables = {
                    "stagebox_mqtt_user": "stagebox",
                    "stagebox_mqtt_password": "valid-broker-test-password",
                    "stagebox_mqtt_lan_address": "10.0.0.10",
                    "stagebox_mqtt_port": 1883,
                    **override,
                }
                result = self.run_play(
                    {
                        "vars": variables,
                        "tasks": tasks("roles/mosquitto/tasks/present.yml")[:3]
                        + [
                            {
                                "ansible.builtin.template": {
                                    "src": str(REPO / "roles/mosquitto/templates/stagebox.passwd.j2"),
                                    "dest": str(password_file),
                                    "mode": "0600",
                                },
                                "no_log": True,
                            }
                        ],
                    },
                    {
                        "all": {
                            "hosts": {"localhost": {}},
                            "children": {
                                "shelly": {
                                    "hosts": {device: {"stagebox_shelly_mqtt_password": "valid-device-test-password"}}
                                }
                            },
                        }
                    },
                    verbose=True,
                )
                valid = not override and device == "device"
                self.assertEqual(result.returncode == 0, valid, result.stdout + result.stderr)
                self.assertEqual(password_file.exists(), valid)
                self.assertNotIn(variables["stagebox_mqtt_password"], result.stdout + result.stderr)

    def test_tempfile_failure_preserves_original_error(self):
        source = tasks("roles/mosquitto/tasks/present.yml")
        provision = next(task for task in source if task["name"] == "Install changed broker passwords securely")
        result = self.run_play(
            {
                "tasks": [
                    {
                        "block": [
                            {
                                "ansible.builtin.fail": {"msg": "original tempfile failure"},
                                "register": "mosquitto_password_temp",
                            }
                        ],
                        "always": provision["always"],
                    }
                ]
            }
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("original tempfile failure", result.stdout)
        self.assertNotIn("has no attribute", result.stdout + result.stderr)
        self.assertIn("skipped=1", result.stdout)

    def test_site_configuration_redacts_verbose_output(self):
        source = tasks("roles/app/tasks/main.yml")
        deploy = copy.deepcopy(next(task for task in source if task["name"] == "Deploy site configuration and secrets"))
        deploy["ansible.builtin.template"].update(
            src=str(REPO / "roles/app/templates/site.json.j2"), group=str(os.getgid()), owner=str(os.getuid())
        )
        secret = "private-application-broker-token"
        with tempfile.TemporaryDirectory() as temp:
            variables = {**tasks("roles/common/defaults/main.yml"), **tasks("roles/app/defaults/main.yml")}
            variables.update(
                app_config_dir=temp,
                stagebox_bin_dir="/test",
                stagebox_qlc_port=9999,
                stagebox_mqtt_port=1883,
                stagebox_mqtt_user="stagebox",
                stagebox_mqtt_password=secret,
                stagebox_power_groups=[],
            )
            result = self.run_play(
                {
                    "tasks": [deploy],
                    "vars": variables,
                    "handlers": [
                        {"name": "Restart stagebox application", "ansible.builtin.debug": {"msg": "restart"}},
                        {"name": "Restart stagebox kiosk", "ansible.builtin.debug": {"msg": "restart"}},
                    ],
                },
                verbose=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(json.loads((Path(temp) / "site.json").read_text())["mqtt"]["password"], secret)
            self.assertNotIn(secret, result.stdout + result.stderr)
            self.assertIn("censored", result.stdout)

    def test_installed_artifacts_exclude_temporary_passwords(self):
        sys.path.insert(0, str(REPO / "scripts"))
        try:
            generator = runpy.run_path(str(REPO / "scripts/generate-docs.py"))
            artifacts = dict(generator["installed_files"]("mosquitto", {}))
        finally:
            sys.path.pop(0)
        self.assertIn("/etc/mosquitto/stagebox.passwd", artifacts)
        self.assertIn("/etc/mosquitto/conf.d/stagebox.conf", artifacts)
        self.assertFalse(any("mosquitto_password_temp" in path for path in artifacts))

    def test_dashboard_deployment_replaces_local_configuration_with_repository_config(self):
        seed = copy.deepcopy(
            next(
                task
                for task in tasks("roles/app/tasks/main.yml")
                if task["name"] == "Deploy repository dashboard configuration"
            )
        )
        seed["ansible.builtin.copy"].update(group=str(os.getgid()), owner=str(os.getuid()))
        for existing in (False, True):
            with self.subTest(existing=existing), tempfile.TemporaryDirectory() as temp:
                path = Path(temp) / "dashboard.json"
                custom = {"operator": "saved scenes"}
                if existing:
                    path.write_text(json.dumps(custom))
                variables = tasks("roles/app/defaults/main.yml")
                variables.update(app_config_dir=temp)
                result = self.run_play(
                    {
                        "tasks": [seed],
                        "vars": variables,
                        "handlers": [
                            {"name": "Restart stagebox application", "ansible.builtin.debug": {"msg": "restart"}},
                            {"name": "Restart stagebox kiosk", "ansible.builtin.debug": {"msg": "restart"}},
                        ],
                    }
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(json.loads(path.read_text()), variables["app_dashboard_config"])


if __name__ == "__main__":
    unittest.main()
