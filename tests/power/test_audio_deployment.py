"""Exercise audio commissioning guards and render the actual private graph."""

import json
import sys
import unittest
from pathlib import Path

import test_provisioning as provisioning
import yaml
from test_provisioning import REPO, tasks

from stagebox.config import SiteConfig

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from stagebox_render import first_host, host_variables, render


class AudioDeploymentTests(unittest.TestCase):
    run_play = provisioning.ProvisioningTests.run_play

    def test_uncommissioned_or_ambiguous_audio_is_rejected(self):
        defaults = yaml.safe_load((REPO / "roles/app/defaults/main.yml").read_text())
        variables = {key: value for key, value in defaults.items() if key.startswith("app_audio_")}
        variables.update(app_audio_enabled=True, app_audio_alsa_card="Device", app_audio_ceiling_db=-12)
        guards = tasks("roles/app/tasks/audio.yml")[:2]
        for override, valid in [
            ({}, True),
            ({"app_audio_enabled": False, "app_audio_ceiling_db": None}, True),
            ({"app_audio_enabled": "false"}, False),
            ({"app_audio_ceiling_db": None}, False),
            ({"app_audio_ceiling_db": 0}, False),
            ({"app_audio_ceiling_db": -61}, False),
            ({"app_audio_ceiling_db": "-12"}, False),
            ({"app_audio_alsa_card": ""}, False),
            ({"app_audio_alsa_card": "1"}, False),
            ({"app_audio_alsa_card": "Device\n"}, False),
            ({"app_audio_alsa_device": True}, False),
            ({"app_audio_sink": "stagebox-usb"}, False),
            ({"app_audio_sink": "stagebox-limiter-output"}, False),
            ({"app_audio_runtime_dir": "/run/user"}, False),
            ({"app_audio_mixer_control": 'Speaker"\nExecStart=bad'}, False),
        ]:
            with self.subTest(override=override):
                result = self.run_play({"vars": {**variables, **override}, "tasks": guards})
                self.assertEqual(result.returncode == 0, valid, result.stdout + result.stderr)

    def test_rendered_audio_uses_a_private_server_and_explicit_limited_sink(self):
        variables = host_variables(first_host("stagebox"))
        variables.update(app_audio_enabled=True, app_audio_alsa_card="MyUSB", app_audio_ceiling_db=-12)
        site = SiteConfig.model_validate_json(render(REPO / "roles/app/templates/site.json.j2", variables))
        self.assertEqual(site.audio.runtime_dir, "/run/stagebox-audio")
        self.assertEqual(site.audio.sink, "stagebox-limited")
        self.assertEqual(site.audio.music, "/usr/share/stagebox/Journey_To_Ascend.mp3")
        self.assertEqual(site.audio.noise_dir, "/usr/share/stagebox")
        server = render(REPO / "roles/app/templates/audio-pipewire.conf.j2", variables)
        limiter = render(REPO / "roles/app/templates/audio-limiter.conf.j2", variables)
        policy = render(REPO / "roles/app/templates/audio-wireplumber.conf.j2", variables)
        self.assertIn('api.alsa.path = "hw:CARD=MyUSB,DEV=0"', server)
        self.assertIn('"Limit (dB)" = -12', limiter)
        self.assertIn('"Input gain (dB)" = 0', limiter)
        self.assertIn("node.dont-fallback = true", limiter)
        self.assertIn("node.dont-reconnect = true", limiter)
        self.assertIn("hide-parent = true", policy)
        self.assertIn("mixin.stateless", policy)
        self.assertIn("node.software-dsp = required", policy)
        disabled = render(REPO / "roles/app/templates/site.json.j2", {**variables, "app_audio_enabled": False})
        self.assertIsNone(json.loads(disabled)["audio"])

    def test_checked_in_noise_clips_are_installed_for_every_channel(self):
        install = next(
            task
            for task in tasks("roles/app/tasks/audio.yml")
            if task["name"] == "Install checked-in channel-specific white-noise clips"
        )
        self.assertEqual(install["loop"], ["left", "right", "centre", "both"])
        self.assertIn("files/audio/audio-test-", install["ansible.builtin.copy"]["src"])
        self.assertIn("app_audio_noise_dir", install["ansible.builtin.copy"]["dest"])
        self.assertIn("audio-test-{{ item }}.wav", install["ansible.builtin.copy"]["dest"])

    def test_every_audio_process_can_schedule_realtime_without_a_desktop_broker(self):
        variables = host_variables(first_host("stagebox"))
        variables.update(app_audio_enabled=True, app_audio_alsa_card="MyUSB", app_audio_ceiling_db=-12)
        for name in ("stagebox", "stagebox-audio", "stagebox-audio-policy"):
            unit = render(REPO / f"roles/app/templates/{name}.service.j2", variables)
            self.assertIn("LimitRTPRIO=88", unit)
            self.assertIn("LimitMEMLOCK=67108864", unit)
        server = render(REPO / "roles/app/templates/audio-pipewire.conf.j2", variables)
        self.assertIn("libpipewire-module-rt", server)
        self.assertIn("rtkit.enabled = false", server)
        self.assertIn("rtportal.enabled = false", server)


if __name__ == "__main__":
    unittest.main()
