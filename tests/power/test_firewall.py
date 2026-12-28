"""Reconcile the real Ansible rule journal with a simulated UFW boundary."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import test_provisioning as provisioning


class FirewallTests(unittest.TestCase):
    def fixture(self, root):
        journal = root / "managed.json"
        state = root / "ufw.json"
        unrelated = {"from_ip": "10.0.0.99", "to_ip": "10.0.0.10", "port": "22", "proto": "tcp"}
        state.write_text(json.dumps([unrelated]))
        edge = root / "ufw.py"
        edge.write_text("""import json, pathlib, sys
state, journal, failure = map(pathlib.Path, sys.argv[1:4])
operation, params = sys.argv[4], json.loads(sys.argv[5])
assert params.pop("rule") == "allow"
assert params.pop("delete", False) == (operation == "delete")
assert params in json.loads(journal.read_text()), "rule missing from recovery journal"
rules = json.loads(state.read_text())
changed = params in rules if operation == "delete" else params not in rules
if changed:
    if operation == "delete": rules.remove(params)
    else: rules.append(params)
state.write_text(json.dumps(rules))
if operation == "add" and failure.exists():
    failure.unlink()
    raise SystemExit("simulated interruption after adding a rule")
print(json.dumps({"changed": changed}))
""")
        source = provisioning.tasks("roles/mosquitto/tasks/firewall.yml")
        for task in source:
            if "ansible.builtin.copy" in task:
                for key in ("owner", "group"):
                    task["ansible.builtin.copy"].pop(key)
            if "community.general.ufw" in task:
                params = task.pop("community.general.ufw")
                task["ansible.builtin.command"] = {
                    "argv": [
                        sys.executable,
                        str(edge),
                        str(state),
                        str(journal),
                        str(root / "fail"),
                        "delete" if params.get("delete") else "add",
                        json.dumps(params),
                    ]
                }
                task["register"] = "mosquitto_fixture_ufw"
                task["changed_when"] = "(mosquitto_fixture_ufw.stdout | from_json).changed"

        def run(devices, *, enabled=True, port=1883, address="10.0.0.10"):
            inventory = {
                "all": {
                    "hosts": {"localhost": {}},
                    "children": {"shelly": {"hosts": {name: {"ansible_host": ip} for name, ip in devices.items()}}},
                }
            }
            play = {
                "vars": {
                    "mosquitto_firewall_rules_file": str(journal),
                    "stagebox_enable_ufw": enabled,
                    "stagebox_mqtt_port": port,
                    "stagebox_mqtt_lan_address": address,
                }
            }
            if devices:
                play["tasks"] = source
                result = provisioning.ProvisioningTests().run_play(play, inventory)
            else:
                # Exercise the actual zero-device role path, without service or firewall changes.
                cleanup = provisioning.tasks("roles/mosquitto/tasks/absent.yml")
                cleanup[0]["loop"] = [str(root / ("absent-" + Path(path).name)) for path in cleanup[0]["loop"]]
                play["roles"] = ["mosquitto"]
                result = provisioning.ProvisioningTests().run_play(
                    play,
                    inventory,
                    broker_cleanup=cleanup,
                    broker_firewall=source,
                )
            return result

        return run, state, journal, unrelated

    def test_rule_reconciliation_preserves_unrelated_rules_and_revokes_obsolete_entries(self):
        with tempfile.TemporaryDirectory() as temp:
            run, state, journal, unrelated = self.fixture(Path(temp))
            initial = {"first": "10.0.0.2", "second": "10.0.0.3"}
            result = run(initial)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(len(json.loads(journal.read_text())), 2)
            result = run(initial)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertRegex(result.stdout, r"changed=0\s+")
            # Remove a peer and change source address, listener address and port together.
            result = run({"first": "10.0.0.4"}, port=1884, address="10.0.0.11")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            changed = {"from_ip": "10.0.0.4", "to_ip": "10.0.0.11", "port": "1884", "proto": "tcp"}
            self.assertEqual(json.loads(state.read_text()), [unrelated, changed])
            self.assertEqual(json.loads(journal.read_text()), [changed])
            result = run({"first": "10.0.0.4"}, enabled=False)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(json.loads(state.read_text()), [unrelated])
            self.assertFalse(journal.exists())
            result = run(initial)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = run({})
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(json.loads(state.read_text()), [unrelated])
            self.assertFalse(journal.exists())

    def test_interrupted_addition_is_journaled_and_can_be_revoked_on_next_run(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            run, state, journal, unrelated = self.fixture(root)
            (root / "fail").touch()
            result = run({"first": "10.0.0.2", "second": "10.0.0.3"})
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(len(json.loads(journal.read_text())), 2)
            self.assertGreater(len(json.loads(state.read_text())), 1)
            result = run({})
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(json.loads(state.read_text()), [unrelated])
            self.assertFalse(journal.exists())

    def test_invalid_device_addresses_cannot_build_or_mutate_firewall_rules(self):
        with tempfile.TemporaryDirectory() as temp:
            run, state, journal, unrelated = self.fixture(Path(temp))
            for address in ["10.0.0.2", "172.16.0.2", "172.31.0.2", "192.168.1.2"]:
                with self.subTest(valid=address):
                    result = run({"first": address})
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertEqual(json.loads(journal.read_text())[0]["from_ip"], address)
            previous_state, previous_journal = state.read_text(), journal.read_text()
            for address in [
                "0.0.0.0",
                "8.8.8.8",
                "127.0.0.1",
                "0.0.0.0/0",
                "10.0.0.0/24",
                "*",
                "device.example.org",
                "10.0.0.256",
                "192.168.1",
                "172.32.0.2",
                "::1",
                "",
                "10.0.0.2\n",
                "192.168.1.2\r",
                "10.0.0.2\nrule injected",
                "010.0.0.2",
                "10.00.0.2",
                "172.16.00.2",
                "192.168.1.02",
            ]:
                with self.subTest(invalid=address):
                    result = run({"first": "10.0.0.2", "invalid": address})
                    self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn("reserved private IPv4 ansible_host", result.stdout)
                    self.assertNotIn("Build firewall rules for current managed devices", result.stdout)
                    self.assertEqual(state.read_text(), previous_state)
                    self.assertEqual(journal.read_text(), previous_journal)
            # Disabling managed rules must still revoke them, even with an invalid new source.
            result = run({"invalid": "0.0.0.0/0"}, enabled=False)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(json.loads(state.read_text()), [unrelated])
            self.assertFalse(journal.exists())


if __name__ == "__main__":
    unittest.main()
