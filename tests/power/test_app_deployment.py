"""Validate the new role's actual rendered settings against the application schema."""

import json
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from stagebox.config import Configuration, DashboardConfig, SiteConfig
from stagebox.controller import Controller
from stagebox.functions import integrity
from stagebox.state import PowerCommand, QlcCommand
from stagebox.web import create_app

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from stagebox_render import first_host, host_variables, render, render_string

REPO = Path(__file__).resolve().parents[2]


def shipped_dashboard():
    defaults = yaml.safe_load((REPO / "roles/app/defaults/main.yml").read_text())
    return DashboardConfig.model_validate(defaults["app_dashboard_config"])


def workspace_functions():
    root = ET.parse(REPO / "files/qlcplus/demo.qxw").getroot()
    return {f.attrib["Name"]: f for f in root.findall(".//{*}Function")}


def shipped_controller(site=None):
    controller = Controller(Configuration(shipped_dashboard(), site or SiteConfig()))
    controller.lighting.connected = True
    controller.lighting.by_name = {name.lower(): int(f.attrib["ID"]) for name, f in workspace_functions().items()}
    controller.lighting.by_id = {identity: name for name, identity in controller.lighting.by_name.items()}
    controller.lighting.observed = dict.fromkeys(controller.lighting.by_name, False)
    return controller


class ApplicationDeploymentTests(unittest.TestCase):
    def test_spooky_workspace_presets_enable_only_red_green_and_warm_white(self):
        functions = workspace_functions()
        cycles = {name.lower() for name in functions if name.startswith("Stagebox hall mixer ")}
        self.assertEqual(cycles, {f.name.lower() for f in shipped_dashboard().functions if f.choices})
        self.assertEqual(integrity(shipped_dashboard().functions, functions), [])
        spooky = [f for name, f in functions.items() if name.startswith("Stagebox hall mixer spooky ")]
        self.assertEqual(len(spooky), 16)
        self.assertEqual({int(f.attrib["ID"]) for f in spooky}, set(range(40, 56)))
        for function in spooky:
            properties = {p.attrib["Name"]: p.attrib["Value"] for p in function.findall("{*}Property")}
            self.assertEqual(
                {name for name, value in properties.items() if name.startswith("enable") and value == "On"},
                {"enableRed", "enableGreen", "enableWarmWhite"},
            )
            rainbow = functions[function.attrib["Name"].replace("spooky", "rainbow")]
            self.assertEqual(function.find("{*}Speed").attrib, rainbow.find("{*}Speed").attrib)
            self.assertEqual(function.find("{*}FixtureGroup").text, "0")

    def test_shipped_configuration_offers_lighting_controls(self):
        root = Path(__file__).resolve().parents[2]
        defaults = yaml.safe_load((root / "roles/app/defaults/main.yml").read_text())
        dashboard = DashboardConfig.model_validate(defaults["app_dashboard_config"])
        controller = Controller(Configuration(dashboard, SiteConfig()))
        controller.lighting.connected = True
        controller.lighting.by_name = {scene.cue.lower(): i for i, scene in enumerate(dashboard.scenes, 1)}
        sections = controller.model.sections()
        assert any(
            button["enabled"] and button["intent"]["action"] == "startScene"
            for section in sections
            for button in section["buttons"]
        )
        assert not any(section["id"] == "power" for section in sections)

    def test_shipped_cues_use_the_restored_stage_and_hall_fixtures(self):
        functions = workspace_functions()
        dashboard = shipped_dashboard()
        for scene in dashboard.scenes:
            self.assertIn(scene.cue, functions)
        self.assertEqual(dashboard.find_scene("hall-mix").cue, "Stagebox hall mixer rainbow random mixed fade fast")
        for name, level in [("Stagebox stage brightness full", 255), ("Stagebox stage brightness half", 127)]:
            values = {v.attrib["ID"]: v.text for v in functions[name].findall("{*}FixtureVal")}
            self.assertEqual(set(values), {"1", "9"})
            for channels in values.values():
                self.assertEqual([int(n) for n in channels.split(",")][:2], [0, level])
        for name in ["Stagebox hall brightness full", "Stagebox hall colour white"]:
            self.assertEqual(
                {v.attrib["ID"] for v in functions[name].findall("{*}FixtureVal")}, {str(i) for i in range(2, 8)}
            )

    def test_shipped_panels_select_and_stop_independently(self):
        controller = shipped_controller()
        lighting = controller.lighting
        sections = controller.model.sections()
        self.assertEqual(
            [(s["title"], [b["label"] for b in s["buttons"]]) for s in sections if s.get("zone") in {"stage", "hall"}],
            [
                ("Brightness", ["Off", "Half", "Full"]),
                ("Brightness", ["Off", "Full"]),
                ("Colour", ["White", "Mixed"]),
            ],
        )

        def commands(action, reference, expected):
            batch = lighting.action(action, reference, powered=True)
            self.assertEqual(
                batch,
                [
                    QlcCommand(f"QLC+API|setFunctionStatus|{lighting.by_name[name.lower()]}|{on}")
                    for name, on in expected
                ],
            )
            for command in batch:
                self.assertTrue(lighting.sending(command, True))

        colours = "Stagebox hall mixer rainbow random mixed fade fast"
        commands(
            "startScene", "stage-full", [("Stagebox stage brightness full", 1), ("Stagebox stage colour white", 1)]
        )
        commands("startScene", "hall-full", [("Stagebox hall brightness full", 1), ("Stagebox hall colour white", 1)])
        commands("startScene", "hall-mix", [("Stagebox hall colour white", 0), (colours, 1)])
        commands(
            "startScene", "stage-half", [("Stagebox stage brightness full", 0), ("Stagebox stage brightness half", 1)]
        )
        self.assertTrue(lighting.active[colours.lower()])
        commands("startScene", "hall-white", [(colours, 0), ("Stagebox hall colour white", 1)])
        self.assertTrue(lighting.active["stagebox stage brightness half"])
        hall_cues = [
            "Stagebox hall colour white",
            *sorted((name for name in workspace_functions() if name.startswith("Stagebox hall mixer ")), key=str.lower),
        ]
        commands(
            "stopLayer",
            "hall",
            [
                (name, 0)
                for name in sorted(hall_cues, key=lambda name: (not lighting.active.get(name.lower()), name.lower()))
            ]
            + [("Stagebox hall brightness full", 0)],
        )
        self.assertTrue(lighting.active["stagebox stage brightness half"])
        self.assertEqual(lighting.remembered, {"stage-brightness": "stage-half", "stage-colour": "stage-white"})
        self.assertEqual(lighting.diagnostics, [])

    def test_shipped_zone_off_intents_stop_both_layers_only_in_the_target_zone_over_http(self):
        for zone in shipped_dashboard().zones:
            with self.subTest(zone=zone.id), TestClient(create_app(shipped_controller(), hardware=False)) as client:
                controller = client.app.state.controller
                lighting = controller.lighting
                emitted = []
                controller.emit = emitted.extend
                for scene_id in ("stage-full", "hall-full", "hall-mix"):
                    response = client.post("/api/actions", json={"action": "startScene", "scene": scene_id})
                    self.assertTrue(response.json()["accepted"])
                running = dict(lighting.active)
                emitted.clear()
                section = next(
                    s for s in client.get("/api/state").json()["sections"] if s["id"] == zone.id + "-brightness"
                )
                button = next(b for b in section["buttons"] if b["intent"]["action"] == "stopLayer")
                self.assertTrue(button["enabled"])
                response = client.post("/api/actions", json=button["intent"])
                self.assertTrue(response.json()["accepted"])
                cues = {f.name.lower() for f in lighting.config.functions if f.zone == zone.id}
                self.assertEqual(
                    {int(c.payload.split("|")[2]) for c in emitted}, {lighting.by_name[cue] for cue in cues}
                )
                self.assertTrue(all(c.payload.endswith("|0") for c in emitted))
                self.assertEqual(lighting.active, {cue: on for cue, on in running.items() if cue not in cues})
                self.assertEqual(lighting.colour_preferences["hall"], "hall-mix")
                self.assertEqual(lighting.diagnostics, [])

    def test_shipped_all_off_intent_still_stops_every_controller_cue_over_http(self):
        controller = shipped_controller()
        lighting = controller.lighting
        emitted = []
        controller.emit = emitted.extend
        with TestClient(create_app(controller, hardware=False)) as client:
            for scene_id in ("stage-full", "hall-full", "hall-mix"):
                client.post("/api/actions", json={"action": "startScene", "scene": scene_id})
            running = dict(lighting.active)
            emitted.clear()
            button = next(s for s in client.get("/api/state").json()["sections"] if s["id"] == "all")["buttons"][0]
            response = client.post("/api/actions", json=button["intent"])
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json()["accepted"])
            self.assertEqual(
                emitted,
                [
                    QlcCommand(f"QLC+API|setFunctionStatus|{lighting.by_name[name]}|0")
                    for name in sorted(
                        lighting.by_name,
                        key=lambda cue: (
                            cue in {f.name.lower() for f in lighting.config.functions if f.level is not None},
                            not running.get(cue, False),
                            cue,
                        ),
                    )
                ],
            )
            self.assertEqual(lighting.active, {})
            self.assertEqual(lighting.remembered, {})

    def test_screenshots_use_the_canonical_shipped_dashboard_configuration(self):
        fixture = REPO / "tests/acceptance/fixtures/dashboard_config.py"
        configuration = subprocess.check_output([sys.executable, str(fixture)], text=True)
        self.assertEqual(DashboardConfig.model_validate_json(configuration), shipped_dashboard())
        demo = json.loads((REPO / "tests/acceptance/screenshots/demo.json").read_text())
        self.assertNotIn("dashboard", demo)

    def test_restored_panels_keep_the_sequenced_sound_control(self):
        demo = json.loads((REPO / "tests/acceptance/screenshots/demo.json").read_text())
        site = SiteConfig.model_validate(demo["site"])
        controller = shipped_controller(site)
        controller.mqtt_link(True)
        controller.power.states["lighting"].desired = True
        for device in site.powerDevices:
            controller.mqtt_report(
                device.topic + "/state",
                json.dumps({"actual": device.name == "lighting", "session": device.name, "sequence": 1}),
                False,
            )
        buttons = {b["label"]: b for s in controller.model.sections() for b in s["buttons"]}
        self.assertEqual(
            [b["intent"]["device"] for b in buttons.values() if b["intent"]["action"] == "togglePower"],
            ["audio", "lighting"],
        )
        for label in ["Half", "Mixed", "Sound: Turn power on"]:
            self.assertTrue(buttons[label]["enabled"])
        commands = controller.power.toggle("audio")
        self.assertTrue(all(isinstance(c, PowerCommand) for c in commands))
        self.assertEqual(
            [(c.topic, c.on) for c in commands],
            [("stagebox/power/rack/set", True), ("stagebox/power/speakers/set", False)],
        )
        buttons = {b["label"]: b for s in controller.model.sections() for b in s["buttons"]}
        for label in ["Half", "Mixed"]:
            self.assertTrue(buttons[label]["enabled"])
        self.assertEqual(controller.lighting.active, {})

    def test_rendered_site_matches_devices_groups_and_shared_endpoints(self):
        variables = host_variables(first_host("stagebox"))
        variables.update(
            groups={"shelly": ["lighting", "rack", "speakers"]},
            hostvars={
                "lighting": {"stagebox_power_label": "Lights"},
                "rack": {"stagebox_power_lighting": False},
                "speakers": {"stagebox_power_lighting": False},
            },
            app_maintenance_pin="8765",
            stagebox_mqtt_password="test-broker-password",
            stagebox_qlc_port=10001,
            stagebox_mqtt_port=1885,
            stagebox_power_groups=[
                {"name": "audio", "label": "Sound", "members": ["rack", "speakers"], "delay_ms": 2000}
            ],
        )
        site = SiteConfig.model_validate_json(render(REPO / "roles/app/templates/site.json.j2", variables))
        self.assertEqual(site.qlc_url, "ws://127.0.0.1:10001/qlcplusWS")
        self.assertEqual(site.internet_check_urls, SiteConfig().internet_check_urls)
        self.assertEqual(site.panel_health_script, render_string(variables["stagebox_stack_health_script"], variables))
        variables["app_internet_check_urls"] = ["https://example.invalid/connectivity"]
        custom_site = SiteConfig.model_validate_json(render(REPO / "roles/app/templates/site.json.j2", variables))
        self.assertEqual(custom_site.internet_check_urls, variables["app_internet_check_urls"])
        self.assertEqual(site.mqtt.port, 1885)
        self.assertEqual([d.name for d in site.powerDevices], ["lighting", "rack", "speakers"])
        canonical = json.loads((REPO / "src/stagebox/defaults.json").read_text())
        self.assertEqual(site.powerDevices[0].heartbeatMs, canonical["heartbeatMs"])
        self.assertEqual(site.powerDevices[0].replyTimeoutMs, canonical["replyTimeoutMs"])
        self.assertEqual(
            int(render_string(variables["stagebox_shelly_heartbeat_expect_ms"], variables)), canonical["heartbeatMs"]
        )
        dashboard = DashboardConfig.model_validate(variables["app_dashboard_config"])
        controller = Controller(Configuration(dashboard, site))
        _, session = controller.session(None)
        public = json.dumps(controller.snapshot(session))
        self.assertNotIn("8765", public)
        self.assertNotIn("test-broker-password", public)

    def test_reply_deadlines_follow_global_and_per_device_inventory_overrides(self):
        for heartbeat, first, second, expected in [
            (1000, {}, {}, [(1000, 1000), (1000, 1000)]),
            (
                30_000,
                {"stagebox_shelly_heartbeat_expect_ms": 1000},
                {"stagebox_shelly_heartbeat_expect_ms": 3000},
                [(1000, 1000), (3000, 3000)],
            ),
            (
                30_000,
                {"stagebox_power_reply_timeout_ms": 2000},
                {"stagebox_power_reply_timeout_ms": 4000},
                [(30_000, 2000), (30_000, 4000)],
            ),
        ]:
            with self.subTest(heartbeat=heartbeat, first=first, second=second):
                variables = host_variables(first_host("stagebox"))
                variables.update(
                    groups={"shelly": ["first", "second"]},
                    hostvars={"first": first, "second": second},
                    stagebox_shelly_heartbeat_expect_ms=heartbeat,
                    stagebox_power_groups=[],
                    stagebox_mqtt_password="test-broker-password",
                )
                site = SiteConfig.model_validate_json(render(REPO / "roles/app/templates/site.json.j2", variables))
                self.assertEqual([(d.heartbeatMs, d.replyTimeoutMs) for d in site.powerDevices], expected)

    def test_explicit_inventory_reply_deadlines_still_require_valid_bounds(self):
        for heartbeat, reply in [(1000, 2000), (30_000, 999)]:
            with self.subTest(heartbeat=heartbeat, reply=reply):
                variables = host_variables(first_host("stagebox"))
                variables.update(
                    groups={"shelly": ["first"]},
                    hostvars={"first": {"stagebox_power_reply_timeout_ms": reply}},
                    stagebox_shelly_heartbeat_expect_ms=heartbeat,
                    stagebox_power_groups=[],
                    stagebox_mqtt_password="test-broker-password",
                )
                with self.assertRaises(ValueError):
                    SiteConfig.model_validate_json(render(REPO / "roles/app/templates/site.json.j2", variables))

    def test_upgrade_validates_before_service_cutover_and_deploys_repository_settings(self):
        tasks = yaml.safe_load((REPO / "roles/app/tasks/main.yml").read_text())
        names = [t["name"] for t in tasks]
        self.assertFalse(any("migration" in name.lower() for name in names))
        self.assertLess(
            names.index("Validate configuration before stopping the old service"),
            names.index("Stop and disable Node-RED before taking over its port"),
        )
        self.assertLess(
            names.index("Wait for the native dashboard route"), names.index("Remove retired Node.js runtime")
        )
        dashboard = next(t for t in tasks if t["name"] == "Deploy repository dashboard configuration")
        self.assertTrue(dashboard["ansible.builtin.copy"]["force"])

    def test_uv_sync_sets_executable_permissions_on_the_runtime_venv(self):
        tasks = yaml.safe_load((REPO / "roles/app/tasks/main.yml").read_text())
        install_root = next(t for t in tasks if "Ensure the Stagebox install root is executable" in t["name"])
        self.assertEqual(install_root["ansible.builtin.file"]["path"], "{{ app_install_dir }}")
        self.assertEqual(install_root["ansible.builtin.file"]["owner"], "root")
        self.assertEqual(install_root["ansible.builtin.file"]["group"], "{{ app_user }}")
        self.assertEqual(install_root["ansible.builtin.file"]["mode"], "0755")

        task = next(t for t in tasks if "Ensure the Stagebox venv is executable" in t["name"])
        self.assertEqual(task["ansible.builtin.file"]["path"], "{{ app_install_dir }}/venv")
        self.assertTrue(task["ansible.builtin.file"]["recurse"])
        self.assertEqual(task["ansible.builtin.file"]["owner"], "root")
        self.assertEqual(task["ansible.builtin.file"]["group"], "{{ app_user }}")
        self.assertEqual(task["ansible.builtin.file"]["mode"], "0755")

    def test_kiosk_can_stat_config_files_without_reading_them(self):
        tasks = yaml.safe_load((REPO / "roles/app/tasks/main.yml").read_text())
        task = next(t for t in tasks if "inspect configuration metadata without reading secrets" in t["name"])
        self.assertEqual(task["ansible.builtin.file"]["path"], "{{ app_config_dir }}")
        self.assertEqual(task["ansible.builtin.file"]["mode"], "0751")
        config_files = [t for t in tasks if t["name"] == "Deploy site configuration and secrets"]
        self.assertEqual(config_files[0]["ansible.builtin.template"]["mode"], "0640")
