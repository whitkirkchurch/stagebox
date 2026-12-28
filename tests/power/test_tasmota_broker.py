"""Exercise Tasmota broker guards, templates and lifecycle with local provisioning fixtures."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import test_provisioning as provisioning


class TasmotaBrokerTests(unittest.TestCase):
    def inventory(self, bulbs=None, plugs=None):
        return {
            "all": {
                "hosts": {"localhost": {}},
                "children": {
                    "tasmota": {"hosts": bulbs or {}},
                    "shelly": {"hosts": plugs or {}},
                },
            }
        }

    def variables(self):
        return {
            "stagebox_mqtt_user": "stagebox",
            "stagebox_tasmota_password_placeholder_pattern": provisioning.tasks("roles/common/defaults/main.yml")[
                "stagebox_tasmota_password_placeholder_pattern"
            ],
            "stagebox_mqtt_password": "BrokerAccount123456",
            "stagebox_mqtt_port": 1883,
            "stagebox_mqtt_lan_address": "10.0.0.10",
        }

    def run_play(self, play, inventory, **kwargs):
        return provisioning.ProvisioningTests().run_play(play, inventory, **kwargs)

    def test_tasmota_guards_reject_invalid_ids_passwords_and_account_collisions(self):
        valid = "BulbPassword123456"
        cases = [
            ("bulb", valid, {}, {}, True),
            ("B" * 20, "A" * 16, {}, {}, True),
            ("bulb", "Z" * 32, {}, {}, True),
            ("B" * 21, valid, {}, {}, False),
            ("bad/topic", valid, {}, {}, False),
            ("bad+topic", valid, {}, {}, False),
            ("bad#topic", valid, {}, {}, False),
            ("bulb\n", valid, {}, {}, False),
            ("0", valid, {}, {}, False),
            ("1", valid, {}, {}, False),
            ("bulb", None, {}, {}, False),
            ("bulb", "A" * 15, {}, {}, False),
            ("bulb", "A" * 33, {}, {}, False),
            ("bulb", "PasswordWithPunctuation!", {}, {}, False),
            ("bulb", "PasswordWithUnicodeé", {}, {}, False),
            ("bulb", "PasswordWithNewline\n", {}, {}, False),
            ("bulb", "change-this-password", {}, {}, False),
            ("bulb", "ChangeThisPassword", {}, {}, False),
            ("bulb", "MyExamplePassword1234", {}, {}, False),
            ("bulb", "<unique random password>", {}, {}, False),
            ("stagebox", valid, {}, {}, False),
            ("bulb", valid, {"bulb": {"stagebox_shelly_mqtt_password": "PlugPassword123456"}}, {}, False),
            ("bulb", "BrokerAccount123456", {}, {}, False),
            ("bulb", valid, {"plug": {"stagebox_shelly_mqtt_password": valid}}, {}, False),
            ("bulb", valid, {}, {"peer": {"stagebox_tasmota_mqtt_password": valid}}, False),
        ]
        for name, password, plugs, peers, success in cases:
            with self.subTest(name=name, password=password), tempfile.TemporaryDirectory() as temp:
                destination = Path(temp) / "passwd"
                bulbs = {name: {} if password is None else {"stagebox_tasmota_mqtt_password": password}, **peers}
                result = self.run_play(
                    {
                        "vars": self.variables(),
                        "tasks": provisioning.tasks("roles/mosquitto/tasks/present.yml")[:4]
                        + [
                            {
                                "ansible.builtin.template": {
                                    "src": str(provisioning.REPO / "roles/mosquitto/templates/stagebox.passwd.j2"),
                                    "dest": str(destination),
                                    "mode": "0600",
                                },
                                "no_log": True,
                            }
                        ],
                    },
                    self.inventory(bulbs, plugs),
                    verbose=True,
                )
                self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
                self.assertEqual(destination.exists(), success)
                for secret in [password, "BrokerAccount123456", "PlugPassword123456"]:
                    if secret:
                        self.assertNotIn(secret, result.stdout + result.stderr)

    def test_lifecycle_and_templates_for_empty_shelly_tasmota_and_mixed_inventories(self):
        for bulbs, plugs in [
            ({}, {}),
            ({}, {"plug": {"stagebox_shelly_mqtt_password": "PlugPassword123456"}}),
            ({"lamp": {"stagebox_tasmota_mqtt_password": "LampPassword123456"}}, {}),
            (
                {
                    "lamp": {"stagebox_tasmota_mqtt_password": "LampPassword123456"},
                    "peer": {"stagebox_tasmota_mqtt_password": "PeerPassword123456"},
                },
                {"plug": {"stagebox_shelly_mqtt_password": "PlugPassword123456"}},
            ),
        ]:
            with self.subTest(bulbs=bool(bulbs), plugs=bool(plugs)), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                lifecycle = provisioning.tasks("roles/mosquitto/tasks/main.yml")
                # Keep actual lifecycle conditions; stub only the provisioning/removal boundaries.
                for task, marker in zip(lifecycle, ["broker absent", "broker present"], strict=True):
                    task.pop("ansible.builtin.include_tasks")
                    task["ansible.builtin.debug"] = {"msg": marker}
                render = [
                    {
                        "ansible.builtin.template": {
                            "src": str(provisioning.REPO / f"roles/mosquitto/templates/stagebox.{suffix}.j2"),
                            "dest": str(root / suffix),
                            "mode": "0600",
                        },
                        "no_log": True,
                    }
                    for suffix in ["conf", "acl", "passwd"]
                ]
                result = self.run_play(
                    {
                        "vars": self.variables(),
                        "tasks": lifecycle + provisioning.tasks("roles/mosquitto/tasks/present.yml")[:4] + render,
                    },
                    self.inventory(bulbs, plugs),
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("broker present" if bulbs or plugs else "broker absent", result.stdout)
                self.assertNotIn("broker absent" if bulbs or plugs else "broker present", result.stdout)
                self.assertEqual("listener 1883 10.0.0.10" in (root / "conf").read_text(), bool(bulbs or plugs))
                accounts = {}
                current = None
                for line in (root / "acl").read_text().splitlines():
                    if line.startswith("user "):
                        current = line.removeprefix("user ")
                        accounts[current] = set()
                    elif line:
                        accounts[current].add(line)
                expected_application = set()
                for name in plugs:
                    expected_application.update(
                        {
                            f"topic write stagebox/power/{name}/set",
                            f"topic write stagebox/power/{name}/get",
                            f"topic read stagebox/power/{name}/state",
                            f"topic read stagebox/power/{name}/online",
                        }
                    )
                    self.assertEqual(
                        accounts[name],
                        {
                            f"topic read stagebox/power/{name}/set",
                            f"topic read stagebox/power/{name}/get",
                            f"topic write stagebox/power/{name}/state",
                            f"topic write stagebox/power/{name}/online",
                        },
                    )
                for name in bulbs:
                    expected_application.update(
                        {
                            f"topic write cmnd/bulb/{name}/#",
                            f"topic read stat/bulb/{name}/#",
                            f"topic read tele/bulb/{name}/#",
                        }
                    )
                    self.assertEqual(
                        accounts[name],
                        {
                            f"topic read cmnd/bulb/{name}/#",
                            f"topic read cmnd/bulb-group-{name}/#",
                            f"topic write stat/bulb/{name}/#",
                            f"topic write tele/bulb/{name}/#",
                        },
                    )
                self.assertEqual(accounts["stagebox"], expected_application)
                self.assertEqual(set(accounts), {"stagebox", *bulbs, *plugs})
                self.assertEqual(
                    set((root / "passwd").read_text().splitlines()),
                    {
                        "stagebox:BrokerAccount123456",
                        *(f"{name}:{values['stagebox_tasmota_mqtt_password']}" for name, values in bulbs.items()),
                        *(f"{name}:{values['stagebox_shelly_mqtt_password']}" for name, values in plugs.items()),
                    },
                )

    def test_tasmota_only_listener_requires_private_lan_binding(self):
        for address in ["", "0.0.0.0", "8.8.8.8", "10.0.0.256", "10.0.0.10\n"]:
            with self.subTest(address=address):
                result = self.run_play(
                    {
                        "tasks": provisioning.tasks("roles/mosquitto/tasks/present.yml")[:4],
                        "vars": {**self.variables(), "stagebox_mqtt_lan_address": address},
                    },
                    self.inventory({"lamp": {"stagebox_tasmota_mqtt_password": "LampPassword123456"}}),
                )
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_firewall_reconciles_union_and_removes_last_bulb_rule(self):
        with tempfile.TemporaryDirectory() as temp:
            journal = Path(temp) / "firewall.json"
            source = provisioning.tasks("roles/mosquitto/tasks/firewall.yml")
            for task in source:
                if "ansible.builtin.copy" in task:
                    for key in ["owner", "group"]:
                        task["ansible.builtin.copy"].pop(key)
                if "community.general.ufw" in task:
                    boundary = task.pop("community.general.ufw")
                    task["ansible.builtin.debug"] = {"msg": boundary}
            for bulbs, plugs, expected in [
                ({"lamp": {"ansible_host": "10.0.0.2"}}, {"plug": {"ansible_host": "10.0.0.3"}}, 2),
                ({"lamp": {"ansible_host": "10.0.0.2"}}, {}, 1),
                ({}, {}, 0),
            ]:
                result = self.run_play(
                    {
                        "tasks": source,
                        "vars": {
                            **self.variables(),
                            "stagebox_enable_ufw": True,
                            "mosquitto_firewall_rules_file": str(journal),
                        },
                    },
                    self.inventory(bulbs, plugs),
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(journal.exists(), expected > 0)
                if expected:
                    rules = json.loads(journal.read_text())
                    self.assertEqual(len(rules), expected)
                    self.assertEqual(
                        {rule["from_ip"] for rule in rules},
                        {v["ansible_host"] for v in [*bulbs.values(), *plugs.values()]},
                    )
                    self.assertTrue(all(rule["to_ip"] == "10.0.0.10" and rule["port"] == "1883" for rule in rules))
                else:
                    self.assertIn('"delete": true', result.stdout)
                    self.assertIn('"from_ip": "10.0.0.2"', result.stdout)

    def test_password_installation_censors_parent_block_and_vars(self):
        source = provisioning.tasks("roles/mosquitto/tasks/present.yml")
        guard = source[2]
        self.assertTrue(guard["no_log"])
        self.assertIn("mosquitto_account_passwords", guard["vars"])
        block = next(task for task in source if task["name"] == "Install changed broker passwords securely")
        self.assertTrue(block["no_log"])
        self.assertIn("lookup('template', 'stagebox.passwd.j2')", block["when"])


if __name__ == "__main__":
    unittest.main()
