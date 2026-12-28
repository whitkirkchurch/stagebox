"""Real FastAPI dashboard with hardware recording confined to this test process."""

import json
import socket
import time

import uvicorn
from bluetooth import ReceiverFixture
from fastapi import Request
from python_unit import DEFAULT_CONFIG, Adapter

from stagebox.audio_state import SoundReadiness
from stagebox.config import Configuration, DashboardConfig, SiteConfig
from stagebox.controller import Controller
from stagebox.health import HealthService
from stagebox.presentation import DashboardModel
from stagebox.state import DeviceState
from stagebox.web import create_app

site = SiteConfig.model_validate(
    {
        "pin": "1234",
        "powerDevices": [{"name": "lighting", "label": "Lighting", "topic": "stagebox/power/lighting"}],
    }
)


class BrowserController(Controller):
    initial_page = "Lighting"

    def session(self, identity):
        existing = identity in self.sessions
        identity, client = super().session(identity)
        if not existing:
            client.page = self.initial_page
            client.pin_open = self.initial_page == "PIN entry"
            client.authorized = self.initial_page in (
                "Maintenance",
                "System checks",
                "Restart confirm",
                "QLC restart confirm",
            )
        return identity, client


controller = BrowserController(Configuration(DashboardConfig.model_validate(DEFAULT_CONFIG), site))
app = create_app(controller, hardware=False)
records = []
receiver_fixture = ReceiverFixture(controller, records)


def adapter():
    instance = Adapter({}, controller=controller)
    if controller.sessions:
        instance.session = list(controller.sessions.values())[-1].maintenance
    return instance


def emit(commands):
    instance = adapter()
    instance.commands(commands)
    for record in instance.records:
        record["msg"]["time"] = time.monotonic()
    records.extend(instance.records)


controller.emit = emit
controller.host_action = lambda action: records.append(
    {
        "id": {
            "reboot": "stagebox_exec_system_reboot",
            "wake": "stagebox_exec_blank_dismiss",
            "info": "stagebox_exec_host_info",
            "qlcRestart": "stagebox_exec_qlc_restart",
        }[action],
        "msg": {"payload": ""},
    }
)


@app.post("/__test")
async def test_boundary(request: Request):
    global site
    body = await request.json()
    bluetooth_result = None
    if body.get("reset"):
        await receiver_fixture.reset()
        controller.sound_shutdown = controller.finish_audio_shutdown
        if controller.config.site.bluetooth is not None:
            site = SiteConfig.model_validate(
                {
                    "pin": "1234",
                    "powerDevices": [{"name": "lighting", "label": "Lighting", "topic": "stagebox/power/lighting"}],
                }
            )
            controller.replace_config(Configuration(controller.config.dashboard, site))
    if "bluetooth" in body:
        bluetooth_result = await receiver_fixture.command(body["bluetooth"])
    if body.get("globals", {}).get("stageboxSite"):
        site = SiteConfig.model_validate(body["globals"]["stageboxSite"])
        controller.replace_config(Configuration(controller.config.dashboard, site))
    if body.get("config"):
        controller.replace_config(Configuration(DashboardConfig.model_validate(body["config"]), site))
        controller.power.connected = True
    if body.get("reset"):
        records.clear()
        controller.audio_playing = False
        controller.audio_message = ""
        lighting = controller.lighting
        lighting.desired.clear()
        lighting.pending.clear()
        lighting.poll_current = None
        lighting.poll_evidence = None
        lighting.discovering = False
        lighting.request_started = None
        lighting.reset_mixers()
        lighting.connected = True
        lighting.by_name = {f.name.lower(): i for i, f in enumerate(lighting.config.functions, 1)}
        lighting.by_id = {i: name for name, i in lighting.by_name.items()}
        lighting.observed = dict.fromkeys(lighting.by_name, False)
        controller.power.connected = True
        controller.power.states["lighting"] = DeviceState(
            desired=True,
            actual=True,
            reachable=True,
            session="test",
            lastSeen=controller.clock.wall_ms(),
            lastSeenElapsed=controller.clock.elapsed_ms(),
        )
        controller.blanked = False
        for client in controller.sessions.values():
            client.maintenance.cancel_pin()
            client.maintenance.last_open = -1500
            client.maintenance.overlay_connected = True
    if body.get("globals"):
        observations = controller.health.observations.copy()
        current = adapter().export()
        current["globals"].update(body["globals"])
        if "qlcRunningScenes" in body["globals"]:
            current["globals"]["qlcObservedCues"] = body["globals"]["qlcRunningScenes"]
        current["globals"]["stageboxSite"] = site.model_dump()
        if "now" in body:
            current["now"] = body["now"]
        replacement = Adapter(current)
        controller.lighting = replacement.lighting
        controller.power = replacement.power
        # Keep the real site's optional services and recorded health evidence;
        # the legacy unit adapter only needs power-device metadata.
        controller.power.site = site
        controller.health = HealthService(controller.lighting, controller.power, controller.output_state)
        controller.sound_state = SoundReadiness(
            controller.power, controller.output_state, controller.health, muted=controller.audio_muted
        )
        controller.model = DashboardModel(controller.lighting, controller.power, controller.health)
        controller.health.observations = observations
    if body.get("reset") or body.get("globals") or body.get("config"):
        controller.health.observe("internet", True, "Internet reachable")
    for identity, result in body.get("health", {}).items():
        controller.health.observe(identity, result, "Working" if result else "Unavailable")
    instance = adapter()
    for message in body.get("messages", []):
        instance.send(message["id"], message["msg"])
    records.extend(instance.records)
    for record in instance.records:
        if record["id"] == "stagebox_ui_control" and record["msg"]["payload"].get("page"):
            page = record["msg"]["payload"]["page"]
            controller.initial_page = page
            controller.blanked = page == "Wake shield"
            for client in controller.sessions.values():
                client.maintenance.page = page
                if page == "PIN entry":
                    client.maintenance.pin_open = True
                    client.maintenance.pin_draft = ""
                if page in ("Maintenance", "System checks", "Restart confirm"):
                    client.maintenance.authorized = True
        elif record["id"] == "stagebox_ui_maintenance_info":
            for client in controller.sessions.values():
                client.maintenance.host_info = record["msg"]["payload"]
    if body:
        controller.changed()
    client = list(controller.sessions.values())[-1].maintenance if controller.sessions else instance.session
    return {
        "records": records,
        "bluetoothResult": bluetooth_result,
        "power": {n: s.__dict__ for n, s in controller.power.states.items()},
        "running": controller.lighting.active,
        "functions": controller.lighting.by_name,
        "remembered": controller.lighting.remembered,
        "pin": client.pin_draft,
        "pinOpen": client.pin_open,
    }


if __name__ == "__main__":
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    print(json.dumps({"port": sock.getsockname()[1]}, separators=(",", ":")), flush=True)
    uvicorn.Server(uvicorn.Config(app, log_level="warning")).run(sockets=[sock])
