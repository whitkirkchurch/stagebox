"""Render the real receiver configuration and exercise its commissioning guards."""

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import test_provisioning as provisioning
import yaml
from test_provisioning import REPO, tasks

from stagebox.config import AudioConfig, SiteConfig
from stagebox.pipewire import PipeWireGraph

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from stagebox_render import first_host, host_variables, render


class BluetoothDeploymentTests(unittest.TestCase):
    run_play = provisioning.ProvisioningTests.run_play

    def test_repairing_uses_the_stagebox_agent_and_restarts_bluez(self):
        policy = next(
            task
            for task in tasks("roles/app/tasks/bluetooth.yml")
            if task.get("community.general.ini_file", {}).get("option") == "JustWorksRepairing"
        )
        self.assertEqual(policy["community.general.ini_file"]["section"], "General")
        self.assertEqual(policy["community.general.ini_file"]["value"], "confirm")
        self.assertEqual(policy["when"], "app_bluetooth_enabled | bool")
        handler = next(task for task in tasks("roles/app/handlers/main.yml") if task["name"] == policy["notify"])
        self.assertEqual(handler["ansible.builtin.systemd"], {"name": "bluetooth", "state": "restarted"})

    def test_bluetooth_requires_commissioned_audio_and_bounded_pairing(self):
        defaults = yaml.safe_load((REPO / "roles/app/defaults/main.yml").read_text())
        variables = {k: v for k, v in defaults.items() if k.startswith("app_bluetooth_")}
        variables.update(app_bluetooth_enabled=True, app_audio_enabled=True)
        guard = tasks("roles/app/tasks/bluetooth.yml")[:1]
        for change, valid in [
            ({}, True),
            ({"app_audio_enabled": False}, False),
            ({"app_bluetooth_enabled": "false"}, False),
            ({"app_bluetooth_adapter": "hci0\nbad"}, False),
            ({"app_bluetooth_pairing_timeout": 0}, False),
            ({"app_bluetooth_pairing_timeout": 301}, False),
            ({"app_bluetooth_name": ""}, False),
        ]:
            with self.subTest(change=change):
                result = self.run_play({"vars": {**variables, **change}, "tasks": guard})
                self.assertEqual(result.returncode == 0, valid, result.stdout + result.stderr)

    def test_pi_is_a_sink_with_device_volume_and_no_desktop_claim(self):
        variables = host_variables(first_host("stagebox"))
        variables.update(
            app_audio_enabled=True, app_audio_alsa_card="MyUSB", app_audio_ceiling_db=-12, app_bluetooth_enabled=True
        )
        site = SiteConfig.model_validate_json(render(REPO / "roles/app/templates/site.json.j2", variables))
        self.assertEqual(site.bluetooth.adapter, "hci0")
        self.assertEqual(site.bluetooth.name, "Stagebox")
        self.assertEqual(site.audio.sink, "stagebox-limited")
        policy = render(REPO / "roles/app/templates/audio-wireplumber.conf.j2", variables)
        self.assertIn("bluez5.roles = [ a2dp_sink ]", policy)
        self.assertNotIn("bluez5.codecs = [ sbc ]", policy)
        rules = dict(
            re.findall(
                r'matches\s*=\s*\[\s*\{\s*(?:device|node)\.name\s*=\s*"([^"]+)"\s*\}\s*\]'
                r"\s*actions\s*=\s*\{\s*update-props\s*=\s*\{([^}]+)\}",
                policy,
                re.S,
            )
        )
        self.assertIn("bluez5.media-source-role = input", rules["~bluez_card.*"])
        self.assertNotIn("bluez5.media-source-role", rules["~bluez_input.*"])
        self.assertIn("node.pause-on-idle = false", rules["~bluez_input.*"])
        self.assertIn("bluez5.enable-hw-volume = true", policy)
        self.assertNotIn("bluez5.hw-volume = []", policy)
        self.assertIn("monitor.bluez.seat-monitoring = disabled", policy)
        self.assertIn("hide-parent = true", policy)
        disabled = render(
            REPO / "roles/app/templates/audio-wireplumber.conf.j2", {**variables, "app_bluetooth_enabled": False}
        )
        self.assertIn("monitor.bluez = disabled", disabled)
        self.assertNotIn("bluez5.roles", disabled)

    def test_bluetooth_server_loads_the_device_export_factory(self):
        variables = host_variables(first_host("stagebox"))
        variables.update(app_audio_enabled=True, app_audio_alsa_card="MyUSB", app_audio_ceiling_db=-12)
        for enabled in (True, False):
            with self.subTest(bluetooth=enabled):
                server = render(
                    REPO / "roles/app/templates/audio-pipewire.conf.j2",
                    {**variables, "app_bluetooth_enabled": enabled},
                )
                modules = server.split("context.modules = [", 1)[1].split("context.objects", 1)[0]
                self.assertEqual("libpipewire-module-client-device" in modules, enabled)

    @unittest.skipUnless(shutil.which("pipewire") and shutil.which("pw-dump"), "PipeWire test binaries not installed")
    def test_private_pipewire_server_exports_the_bluetooth_device_factory(self):
        variables = host_variables(first_host("stagebox"))
        variables.update(app_audio_enabled=True, app_audio_alsa_card="MyUSB", app_audio_ceiling_db=-12)
        for enabled in (True, False):
            with self.subTest(bluetooth=enabled), tempfile.TemporaryDirectory(prefix="stagebox-pw-") as directory:
                root = Path(directory)
                server = render(
                    REPO / "roles/app/templates/audio-pipewire.conf.j2",
                    {**variables, "app_bluetooth_enabled": enabled},
                )
                # Keep the production modules and SPA mappings; omit only the physical USB device.
                config = root / "pipewire.conf"
                config.write_text(server.split("context.objects =", 1)[0] + "context.objects = []\n")
                environment = {**os.environ, "XDG_RUNTIME_DIR": directory, "PIPEWIRE_RUNTIME_DIR": directory}
                daemon = subprocess.Popen(
                    ["pipewire", "-c", str(config)],
                    env=environment,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                try:
                    deadline = time.monotonic() + 10
                    while not (root / "pipewire-0").exists() and daemon.poll() is None:
                        self.assertLess(time.monotonic(), deadline, "Private PipeWire socket did not appear")
                        time.sleep(0.05)
                    if daemon.poll() is not None:
                        self.fail("Private PipeWire startup failed: " + daemon.communicate(timeout=5)[1])
                    result = subprocess.run(
                        ["pw-dump", "--remote=pipewire-0"],
                        env=environment,
                        text=True,
                        capture_output=True,
                        timeout=10,
                        check=True,
                    )
                    factories = {
                        item["info"]["props"]["factory.name"]
                        for item in json.loads(result.stdout)
                        if item["type"] == "PipeWire:Interface:Factory"
                    }
                    self.assertIn("client-node", factories)
                    self.assertEqual("client-device" in factories, enabled)
                    # CI has no rtprio privileges; deployment checks assert actual RT threads.
                    asyncio.run(self.exercise_monitor(directory, environment))
                finally:
                    if daemon.poll() is None:
                        daemon.terminate()
                    try:
                        daemon.communicate(timeout=5)
                    except subprocess.TimeoutExpired:
                        daemon.kill()
                        daemon.communicate(timeout=5)

    async def exercise_monitor(self, directory, environment):
        """A real monitor must see property deltas and removals without reconnecting."""
        graph = PipeWireGraph(AudioConfig(runtime_dir=directory, sink="limited"))
        try:
            self.assertEqual(await graph.read(), [])
            process = graph.process
            create = await asyncio.create_subprocess_exec(
                "pw-cli",
                "--remote=pipewire-0",
                "create-node",
                "adapter",
                "{ factory.name=support.null-audio-sink node.name=monitor-test media.class=Audio/Sink "
                "object.linger=true audio.position=[FL FR] }",
                env=environment,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, error = await asyncio.wait_for(create.communicate(), 5)
            self.assertEqual(create.returncode, 0, error.decode())

            async def wait_for_node(present):
                async with asyncio.timeout(5):
                    while True:
                        nodes = await graph.read()
                        found = next(
                            (n for n in nodes if n["info"].get("props", {}).get("node.name") == "monitor-test"), None
                        )
                        if bool(found) == present:
                            return found
                        await asyncio.sleep(0.01)

            node = await wait_for_node(True)
            destroy = await asyncio.create_subprocess_exec(
                "pw-cli",
                "--remote=pipewire-0",
                "destroy",
                str(node["id"]),
                env=environment,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, error = await asyncio.wait_for(destroy.communicate(), 5)
            self.assertEqual(destroy.returncode, 0, error.decode())
            await wait_for_node(False)
            self.assertIs(graph.process, process)
        finally:
            await graph.stop()

    def test_only_stagebox_owns_bluetooth_dialogs(self):
        configure = next(
            t
            for t in tasks("roles/app/tasks/bluetooth.yml")
            if t["name"] == "Disable the competing desktop Bluetooth panel widget"
        )
        self.assertEqual(configure["when"], "app_bluetooth_enabled | bool")
        self.assertEqual(configure["become_user"], "{{ stagebox_kiosk_user }}")
        self.assertEqual(configure["ansible.builtin.command"]["argv"][0], "/usr/local/bin/stagebox-bluetooth-panel")
        self.assertFalse(
            any(
                t.get("ansible.builtin.apt", {}).get("state") == "absent"
                for t in tasks("roles/app/tasks/bluetooth.yml")
            )
        )
