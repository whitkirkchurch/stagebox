"""Run the actual role and URI requests against a disposable Tasmota HTTP simulator."""

from __future__ import annotations

import json
import os
import shutil
import string
import subprocess
import tempfile
import threading
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import test_provisioning as provisioning
import yaml
from ansible import constants

REPO = provisioning.REPO
# Independent hardware contract: do not derive expected GPIOs from the role under test.
TEMPLATE = {
    "NAME": "IoTorero RGBCW Bulb",
    "ARCH": "ESP32C3",
    "GPIO": [0, 0, 0, 416, 417, 418, 419, 420, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    "FLAG": 0,
    "BASE": 1,
}
VARS = {
    "stagebox_tasmota_password_placeholder_pattern": provisioning.tasks("roles/common/defaults/main.yml")[
        "stagebox_tasmota_password_placeholder_pattern"
    ],
    "ansible_host": "10.0.0.31",
    "stagebox_mqtt_lan_address": "10.0.0.10",
    "stagebox_mqtt_port": 1883,
    "stagebox_mqtt_user": "stagebox",
    "stagebox_tasmota_mqtt_password": "Mqtt9abcDEF123456789",
    "tasmota_web_password": "Web9abcDEF1234567890",
    "tasmota_wifi_ssid": "PrivateWifi",
    "tasmota_wifi_password": "Wifi9abcDEF123456789",
    "tasmota_read_attempts": 2,
    "tasmota_read_delay": 1,
    "tasmota_http_timeout": 1,
}


class Bulb:
    def __init__(self):
        self.settings = {}
        self.template = {**TEMPLATE, "NAME": "Factory"}
        self.module = {"1": "Factory"}
        self.password = ""
        self.requests = []
        self.addresses = []
        self.reject = ""
        self.fail_write = False
        self.read_failures = 0
        self.mqtt = True

    def command(self, command):
        name, _, value = command.partition(" ")
        if command == self.reject:
            return {"Command": "Unknown"}
        if name in ("Backlog", "Backlog3"):
            commands = value.split("; ")
            assert len(commands) <= 30
            for entry in commands:
                self.command(entry)
            return {}
        if name == "Template":
            if value:
                self.template = json.loads(value)
            # ARCH need not be returned by the firmware.
            return {key: val for key, val in self.template.items() if key != "ARCH"}
        if name == "Module":
            if value:
                self.module = {value: "IoTorero RGBCW Bulb"}
            return {"Module": self.module}
        if name == "Status":
            assert value == "2", "Never query full credential-bearing status"
            return {"StatusFWR": {"Version": "16.0.0(tasmota32c3)", "Hardware": "ESP32-C3"}}
        if name == "State":
            return {"MqttCount": int(self.mqtt)}
        if name == "WebPassword2":
            self.password = value
            return {"WebPassword": "****"}
        if name == "Restart":
            # Mimic the installed bulbs resuming with output on after a warm restart.
            self.settings["Power1"] = "ON"
            return {name: "Restarting"}
        if name in ("Password3", "MqttPassword2"):
            return {name: "****"}
        if value:
            self.settings[name] = value
        result = self.settings.get(name, "factory")
        key = "POWER" if name == "Power1" else name
        if name == "WifiConfig":
            result = {result: "Retry"}
        if name == "Webserver" and result == "2":
            result = "Active for Admin on bulb with IP address 10.0.0.31"
        return {key: result}


@contextmanager
def serve(bulb):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            query = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
            command = query["cmnd"][0]
            address = query["address"][0]
            bulb.addresses.append(address)
            assert self.headers["Referer"] == f"http://{address}/"
            assert query.get("user") in (None, ["admin"])
            if bulb.password and query.get("password") != [bulb.password]:
                self.send_error(401)
                return
            if "user" in query:
                bulb.requests.append(command)
            if bulb.read_failures and command == "Status 2":
                bulb.read_failures -= 1
                self.send_error(503)
                return
            if bulb.fail_write and command.startswith("Backlog3 "):
                self.send_error(503)
                return
            payload = json.dumps(bulb.command(command)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


class TasmotaTests(unittest.TestCase):
    def run_role(self, bulb, *, host="bulb1", peers=None, **overrides):
        with tempfile.TemporaryDirectory() as temp, serve(bulb) as port:
            root = Path(temp)
            role = root / "roles/tasmota"
            shutil.copytree(REPO / "roles/tasmota", role)
            # Redirect only the HTTP boundary; preserve real URI validation, headers and credentials.
            for file_name in ("http.yml", "main.yml"):
                source = yaml.safe_load((role / "tasks" / file_name).read_text())

                def boundary(tasks):
                    for task in tasks:
                        if "ansible.builtin.uri" in task:
                            task.setdefault("vars", {})["original_url"] = task["ansible.builtin.uri"]["url"]
                            task["ansible.builtin.uri"]["url"] = (
                                "{{ original_url | regex_replace('^http://[^/]+', "
                                f"'http://127.0.0.1:{port}') }}}}&address={{{{ tasmota_address }}}}"
                            )
                        if "ansible.builtin.pause" in task:
                            task["ansible.builtin.pause"] = {"seconds": 0}
                        for key in ("block", "rescue"):
                            if key in task:
                                boundary(task[key])

                boundary(source)
                (role / "tasks" / file_name).write_text(yaml.safe_dump(source))
            inventory = root / "inventory.yml"
            hosts = {host: {}, **(peers or {})}
            inventory.write_text(yaml.safe_dump({"all": {"children": {"tasmota": {"hosts": hosts}}}}))
            playbook = root / "play.yml"
            playbook.write_text(
                yaml.safe_dump(
                    [
                        {
                            "hosts": "tasmota",
                            "connection": "local",
                            "gather_facts": False,
                            "become": False,
                            "serial": 1,
                            "vars": {**VARS, "tasmota_http_password": "", **overrides},
                            "roles": ["tasmota"],
                        }
                    ]
                )
            )
            return subprocess.run(
                [str(provisioning.ANSIBLE), "-i", str(inventory), str(playbook)],
                cwd=REPO,
                env={
                    **os.environ,
                    "ANSIBLE_HOME": str(root / "ansible"),
                    "ANSIBLE_ROLES_PATH": str(root / "roles"),
                    "ANSIBLE_COLLECTIONS_PATH": os.pathsep.join(constants.COLLECTIONS_PATHS),
                },
                text=True,
                capture_output=True,
                timeout=180,
                check=False,
            )

    def test_factory_ap_then_lan_and_no_repeat_writes(self):
        bulb = Bulb()
        bulb.read_failures = 1
        result = self.run_role(bulb, tasmota_http_host="192.168.4.1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(bulb.requests.count("Status 2"), 2)
        self.assertEqual(bulb.addresses[0], "192.168.4.1")
        self.assertEqual(bulb.addresses[-1], VARS["ansible_host"])
        self.assertEqual(bulb.template, TEMPLATE)
        self.assertEqual(bulb.module, {"0": "IoTorero RGBCW Bulb"})
        self.assertEqual(bulb.settings["Topic"], "bulb/bulb1")
        self.assertEqual(bulb.settings["SetOption128"], "OFF")
        self.assertEqual(bulb.settings["SetOption65"], "OFF")
        self.assertEqual(bulb.settings["GroupTopic1"], "bulb-group-bulb1")
        self.assertEqual(bulb.settings["Power1"], "OFF")
        # Firmware resets SetOption19 at MQTT initialization; enforce discovery isolation via broker ACLs.
        self.assertNotIn("SetOption19", bulb.settings)
        writes = [c for c in bulb.requests if c.startswith("Backlog3 ")]
        self.assertEqual(len(writes), 1)
        self.assertTrue(writes[0].endswith("; Restart 1"))
        self.assertNotIn("Power1 OFF", writes[0])
        self.assertGreater(bulb.requests.index("Power1 OFF"), bulb.requests.index(writes[0]))
        for value in (
            VARS["tasmota_web_password"],
            VARS["tasmota_wifi_password"],
            VARS["stagebox_tasmota_mqtt_password"],
        ):
            self.assertNotIn(value, result.stdout + result.stderr)
        bulb.requests.clear()
        result = self.run_role(bulb, tasmota_http_password=VARS["tasmota_web_password"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(any(c.startswith("Backlog") or c == "Module 0" for c in bulb.requests))
        self.assertRegex(result.stdout, r"changed=0\s+")

    def test_unprotected_bulb_sets_password_even_when_desired_password_was_supplied(self):
        bulb = Bulb()
        result = self.run_role(bulb, tasmota_http_password=VARS["tasmota_web_password"], stagebox_mqtt_port=40000)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(bulb.password, VARS["tasmota_web_password"])
        self.assertEqual(bulb.settings["MqttPort"], "40000")

    def test_ap_override_requires_one_target_even_with_serial_enabled(self):
        for peers, overrides in (
            ({"bulb2": {}}, {"tasmota_http_host": "192.168.4.1"}),
            ({"bulb2": {"tasmota_http_host": "192.168.4.1"}}, {}),
        ):
            with self.subTest(peers=peers, overrides=overrides):
                bulb = Bulb()
                result = self.run_role(bulb, peers=peers, **overrides)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(bulb.addresses, [])

    def test_multiple_lan_targets_without_ap_override_can_start(self):
        bulb = Bulb()
        bulb.reject = "Status 2"
        result = self.run_role(bulb, peers={"bulb2": {}})
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(bulb.requests, ["Status 2"] * 3)

    def test_safe_wifi_punctuation_is_preserved(self):
        password = "Wifi" + "".join(c for c in string.punctuation if c not in ';"{}') + "9"
        for ssid in ("whitkirk-devices", "Lighting_LAN.2", "failed-wifi"):
            with self.subTest(ssid=ssid):
                bulb = Bulb()
                result = self.run_role(bulb, host="error-bulb", tasmota_wifi_ssid=ssid, tasmota_wifi_password=password)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(bulb.settings["SSId1"], ssid)
                writes = [c for c in bulb.requests if c.startswith("Backlog3 ")]
                self.assertEqual(len(writes), 1)
                self.assertIn(f"Password3 {password}", writes[0].split("; "))
                self.assertNotIn(password, result.stdout + result.stderr)

    def test_failed_mutation_is_not_replayed_and_recovery_is_clear(self):
        bulb = Bulb()
        bulb.fail_write = True
        result = self.run_role(bulb)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(sum(c.startswith("Backlog3 ") for c in bulb.requests), 1)
        self.assertIn("Writes are never retried automatically", result.stdout)

    def test_unknown_queries_fail_before_mutation(self):
        bulb = Bulb()
        bulb.reject = "Status 2"
        result = self.run_role(bulb)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(bulb.requests, ["Status 2"] * 3)

    def test_invalid_inputs_fail_before_http(self):
        for host in ("0", "1"):
            with self.subTest(host=host):
                bulb = Bulb()
                result = self.run_role(bulb, host=host)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(bulb.requests, [])
        for overrides in [
            {"tasmota_wifi_ssid": "0"},
            {"tasmota_wifi_ssid": "1"},
            {"tasmota_wifi_ssid": '"'},
            {"tasmota_wifi_ssid": "two words"},
            {"tasmota_wifi_ssid": "SSID;Restart"},
            {"tasmota_wifi_ssid": "SSID\nRestart"},
            {"tasmota_wifi_password": "Wifi;Restart 1"},
            {"tasmota_wifi_password": "Wifi;Restart"},
            {"tasmota_wifi_password": "Wifi{secret9"},
            {"tasmota_wifi_password": "Wifi}secret9"},
            {"tasmota_wifi_password": 'Wifi"secret9'},
            {"tasmota_wifi_password": "Wifi secret9"},
            {"tasmota_wifi_password": "Wifi\tsecret9"},
            {"tasmota_wifi_password": "Wifi\nRestart9"},
            {"tasmota_wifi_password": "Wifi\x00secret9"},
            {"tasmota_wifi_password": "Wifi\x7fsecret9"},
            {"tasmota_wifi_password": "Wifiésecret9"},
            {"tasmota_wifi_password": "short!9"},
            {"tasmota_wifi_password": "W" * 64},
            {"tasmota_web_password": "X" * 33},
            {"stagebox_tasmota_mqtt_password": "A" * 15},
            {"stagebox_tasmota_mqtt_password": "ExamplePassword1234"},
            {"ansible_host": "10.0.0.31\n"},
            {"tasmota_http_host": "10.0.0.31:80/path"},
            {"stagebox_mqtt_lan_address": "8.8.8.8"},
        ]:
            with self.subTest(overrides=overrides):
                bulb = Bulb()
                result = self.run_role(bulb, **overrides)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(bulb.requests, [])

    def test_existing_special_character_http_password_is_encoded_and_rotated(self):
        bulb = Bulb()
        bulb.password = "old &?+#/% password"
        result = self.run_role(bulb, tasmota_http_password=bulb.password)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(bulb.password, VARS["tasmota_web_password"])
        self.assertNotIn("old &?+#/% password", result.stdout + result.stderr)

    def test_explicit_rotation_and_mqtt_failure(self):
        bulb = Bulb()
        result = self.run_role(bulb)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        bulb.requests.clear()
        bulb.mqtt = False
        result = self.run_role(bulb, tasmota_http_password=VARS["tasmota_web_password"], tasmota_rotate_passwords=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(sum(c.startswith("Backlog3 ") for c in bulb.requests), 1)
        self.assertIn("broker credentials/ACLs", result.stdout)


if __name__ == "__main__":
    unittest.main()
