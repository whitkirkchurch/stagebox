"""Execute group provisioning guards and watchdog rendering without hardware."""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

import test_provisioning as provisioning
from test_provisioning import REPO, tasks


class PowerGroupTests(unittest.TestCase):
    run_play = provisioning.ProvisioningTests.run_play

    def test_group_guards(self):
        valid = {"name": "audio", "label": "Audio", "members": ["rack", "speakers"], "delay_ms": 2000}
        cases = [
            ([valid], {}, True),
            ([{**valid, "name": "rack"}], {}, False),
            ([{**valid, "name": "audio\n"}], {}, False),
            ([{**valid, "members": ["rack", "rack"]}], {}, False),
            ([{**valid, "members": ["rack", "missing"]}], {}, False),
            ([{**valid, "delay_ms": 0}], {}, False),
            ([{**valid, "delay_ms": "2000"}], {}, False),
            ([{**valid, "label": "bad\nlabel"}], {}, False),
            ([valid, {**valid, "name": "other"}], {}, False),
            ([valid], {"stagebox_power_lighting": True}, False),
            ([valid], {"stagebox_shelly_heartbeat_expect_ms": 30000}, False),
            ([valid], {"stagebox_shelly_heartbeat_miss_limit": 2}, False),
        ]
        for groups, override, success in cases:
            with self.subTest(groups=groups, override=override):
                result = self.run_play(
                    {
                        "vars": {
                            "stagebox_power_groups": groups,
                            "stagebox_shelly_heartbeat_expect_ms": 60000,
                            "stagebox_shelly_heartbeat_miss_limit": 5,
                        },
                        "tasks": tasks("roles/common/tasks/power_groups.yml"),
                    },
                    {
                        "all": {
                            "hosts": {"localhost": {}},
                            "children": {
                                "shelly": {
                                    "hosts": {
                                        "rack": {"stagebox_power_lighting": False},
                                        "speakers": {"stagebox_power_lighting": False, **override},
                                    }
                                }
                            },
                        }
                    },
                )
                self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)

    def test_group_site_and_watchdog_rendering(self):
        group = {"name": "audio", "label": "Audio", "members": ["rack", "speakers"], "delay_ms": 2000}
        for name, grace in [("rack", 2000), ("speakers", 0)]:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temp:
                script = Path(temp) / "watchdog.js"
                site = Path(temp) / "site.json"
                setup = copy.deepcopy(tasks("roles/shelly/tasks/heartbeat_script.yml")[:2])
                result = self.run_play(
                    {
                        "vars": {
                            **tasks("roles/common/defaults/main.yml"),
                            **tasks("roles/app/defaults/main.yml"),
                            "stagebox_power_groups": [group],
                            "inventory_hostname": name,
                            "stagebox_shelly_switch_id": 0,
                            "stagebox_shelly_led_brightness": 10,
                            "stagebox_shelly_heartbeat_expect_ms": 60000,
                            "stagebox_shelly_heartbeat_miss_limit": 5,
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
                        "tasks": [
                            *setup,
                            *[
                                {
                                    "ansible.builtin.template": {
                                        "src": str(REPO / src),
                                        "dest": str(dest),
                                        "mode": "0600",
                                    }
                                }
                                for src, dest in [
                                    ("roles/shelly/templates/stagebox-heartbeat.js.j2", script),
                                    ("roles/app/templates/site.json.j2", site),
                                ]
                            ],
                        ],
                    },
                    {
                        "all": {
                            "hosts": {"localhost": {}},
                            "children": {
                                "shelly": {
                                    "hosts": {
                                        "rack": {"stagebox_power_lighting": False},
                                        "speakers": {"stagebox_power_lighting": False},
                                    }
                                }
                            },
                        }
                    },
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(f"let GRACE_MS = {grace};", script.read_text())
                self.assertEqual(json.loads(site.read_text())["powerGroups"], [group])
