from test_web import application

from stagebox.config import Configuration, DashboardConfig, SiteConfig
from stagebox.controller import Controller
from stagebox.state import PowerCommand, PowerRelease, QlcCommand


def test_public_pages_and_back_do_not_send_hardware():
    controller, client, emitted, _ = application()
    assert client.get("/api/state").json()["page"] == "Home"
    for path, page in [("sound", "Sound"), ("lights", "Lighting"), ("home", "Home")]:
        assert client.get("/dashboard/" + path).status_code == 200
        assert client.get("/api/state").json()["page"] == page
        assert client.post("/api/actions", json={"action": "home"}).json()["page"] == "Home"
    assert emitted == []
    client.post("/api/actions", json={"action": "sound"})
    controller.qlc_link(False)
    assert client.get("/api/state").json()["page"] == "Sound"
    controller.qlc_link(True)
    assert client.get("/api/state").json()["page"] == "Sound"


def test_separate_power_controls_and_all_off_cancels_audio_startup():
    site = SiteConfig.model_validate(
        {
            "powerDevices": [
                {"name": n, "label": n, "topic": "power/" + n, "lighting": n == "lights"}
                for n in ["lights", "rack", "speakers"]
            ],
            "powerGroups": [{"name": "audio", "label": "Sound", "members": ["rack", "speakers"], "delay_ms": 2000}],
        }
    )
    controller = Controller(
        Configuration(
            DashboardConfig.model_validate(
                {
                    "zones": [
                        {
                            "id": "stage",
                            "label": "Stage",
                            "fixtureGroup": "Stage",
                            "brightness": [{"id": "full", "label": "Full", "level": 100}],
                            "colours": [{"id": "white", "label": "White", "rgb": [255, 255, 255]}],
                        }
                    ],
                }
            ),
            site,
        )
    )
    controller.lighting.connected = True
    controller.lighting.by_name = {"full": 1}
    power = controller.power
    power.connected = True
    for name, s in power.states.items():
        s.actual = s.desired = name == "lights"
        s.reachable = True
        s.session = "boot"
        s.lastSeenElapsed = power.clock.elapsed_ms()
    power.groups.observe()
    assert controller.model.sections("Sound")[0]["buttons"][0]["intent"]["device"] == "audio"
    assert controller.model.sections("Lighting")[0]["buttons"][0]["intent"]["device"] == "lights"
    assert all(
        button["label"] != "Help" for section in controller.model.sections("Lighting") for button in section["buttons"]
    )
    power.toggle("audio")
    power.states["rack"].actual = True
    power.states["rack"].sequence = 1
    commands = power.all_off()
    assert not power.groups.saved["audio"].desired
    assert (
        PowerCommand("power/speakers/set", "boot", False, "audio", power.groups.saved["audio"].generation) in commands
    )
    assert any(isinstance(c, PowerCommand) and c.topic == "power/rack/set" and c.on for c in commands)
    assert any(isinstance(c, QlcCommand) for c in commands)
    release = next(c for c in commands if isinstance(c, PowerRelease))
    assert power.publish(release.device, release.barrier) == [PowerCommand("power/lights/set", "boot", False)]
    generation = power.groups.saved["audio"].generation
    power.all_off()
    assert power.groups.saved["audio"].generation == generation
