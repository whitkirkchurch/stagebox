import asyncio
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_services import services

from stagebox.config import SiteConfig
from stagebox.controller import Controller
from stagebox.health_checks import DmxOutputRecovery
from stagebox.state import PowerCommand, QlcCommand
from stagebox.web import create_app


def application():
    config, _, _ = services()
    config.site.pin = "1234"
    controller = Controller(config)
    emitted = []
    host = []
    controller.emit = emitted.extend
    controller.host_action = host.append
    return controller, TestClient(create_app(controller, hardware=False)), emitted, host


def test_direct_requests_obey_power_gates():
    controller, client, emitted, _ = application()
    controller.lighting.connected = True
    controller.lighting.by_name = {f.name.lower(): i for i, f in enumerate(controller.config.dashboard.functions, 1)}
    response = client.post("/api/actions", json={"action": "startScene", "scene": "full"})
    assert response.status_code == 200
    assert response.json()["accepted"] is False
    assert emitted == []


def test_layer_off_http_request_stops_the_scene_and_allows_it_to_be_selected_again():
    controller, client, emitted, _ = application()
    controller.lighting.connected = True
    controller.lighting.by_name = {f.name.lower(): i for i, f in enumerate(controller.config.dashboard.functions, 1)}
    power = controller.power.states["lights"]
    power.desired = power.actual = power.reachable = True
    controller.power.connected = True
    power.lastSeenElapsed = controller.clock.elapsed_ms()

    def press(action):
        state = client.get("/api/state").json()
        button = next(
            button
            for section in state["sections"]
            for button in section["buttons"]
            if button["intent"]["action"] == action
        )
        assert button["enabled"]
        response = client.post("/api/actions", json=button["intent"])
        assert response.status_code == 200 and response.json()["accepted"]
        return response.json()

    press("startScene")
    assert controller.lighting.active == {"stagebox stage brightness full": True, "stagebox stage colour white": True}
    assert controller.lighting.remembered == {"stage-brightness": "stage-full", "stage-colour": "stage-white"}
    emitted.clear()

    stopped = press("stopLayer")
    assert emitted == [QlcCommand("QLC+API|setFunctionStatus|2|0"), QlcCommand("QLC+API|setFunctionStatus|1|0")]
    assert controller.lighting.active == controller.lighting.remembered == {}
    scene = next(section for section in stopped["sections"] if section["id"] == "stage-brightness")["buttons"][1]
    assert scene["color"] == controller.config.dashboard.styles.idle
    assert power.desired is True and power.actual is True

    emitted.clear()
    press("startScene")
    assert emitted == [QlcCommand("QLC+API|setFunctionStatus|1|1"), QlcCommand("QLC+API|setFunctionStatus|2|1")]
    assert controller.lighting.active == {"stagebox stage brightness full": True, "stagebox stage colour white": True}


def test_pin_and_restart_are_enforced_on_server_and_isolated_per_client():
    controller, client, _, host = application()
    controller.lighting.connected = True
    other = TestClient(client.app)
    assert client.post("/api/actions", json={"action": "reboot"}).json()["accepted"] is False
    client.post("/api/actions", json={"action": "openPin"})
    for digit in "1234":
        client.post("/api/actions", json={"action": "pinDigit", "digit": digit})
    assert client.post("/api/actions", json={"action": "pinSubmit"}).json()["page"] == "Maintenance"
    assert other.post("/api/actions", json={"action": "restartConfirm"}).json()["accepted"] is False
    client.post("/api/actions", json={"action": "restartConfirm"})
    client.post("/api/actions", json={"action": "reboot"})
    assert host == ["info", "reboot"]
    assert client.post("/api/actions", json={"action": "reboot"}).json()["accepted"] is False


def test_manual_qlc_restart_is_authorized_confirmed_and_returns_to_health_checks():
    controller, _, _, host = application()
    controller.config.site.qlc_dmx_recovery_script = "/usr/local/bin/stagebox-qlc-dmx-recovery.py"
    _, session = controller.session(None)

    assert not controller.action(session, {"action": "qlcRestartConfirm"})
    session.authorized = True
    session.page = "Maintenance"
    assert controller.action(session, {"action": "qlcRestartConfirm"})
    assert session.page == "QLC restart confirm"
    assert controller.action(session, {"action": "qlcRestartCancel"})
    assert session.page == "Maintenance" and host == []

    assert controller.action(session, {"action": "qlcRestartConfirm"})
    assert controller.action(session, {"action": "qlcRestart"})
    assert session.page == "System checks" and host == ["qlcRestart"]
    assert not controller.action(session, {"action": "qlcRestart"})


def test_dmx_recovery_owner_uses_only_the_privileged_fixed_restart_helper(monkeypatch):
    calls = []

    async def communicate():
        return b"", b""

    async def create_process(*args, **kwargs):
        calls.append(args)
        return SimpleNamespace(communicate=communicate, returncode=0)

    monkeypatch.setattr("stagebox.health_checks.asyncio.create_subprocess_exec", create_process)
    config, _, _ = services()
    config.site.qlc_dmx_recovery_script = "/usr/local/bin/stagebox-qlc-dmx-recovery.py"

    asyncio.run(DmxOutputRecovery(Controller(config))._invoke("restart"))

    assert calls == [("sudo", "-n", config.site.qlc_dmx_recovery_script, "restart")]


def test_public_state_has_no_pin_or_mqtt_password_and_foreign_origin_is_rejected():
    _, client, _, _ = application()
    snapshot = client.get("/api/state").text
    assert "1234" not in snapshot and "password" not in snapshot
    assert (
        client.post(
            "/api/actions", json={"action": "showHelp"}, headers={"Origin": "https://elsewhere.invalid"}
        ).status_code
        == 403
    )


def test_no_test_injection_endpoint_is_installed_in_production():
    _, client, _, _ = application()
    assert client.post("/__test", json={"reset": True}).status_code == 404


def test_blank_hooks_gate_actions_and_wake_never_sends_hardware_commands():
    _, client, emitted, host = application()
    assert client.post("/stagebox/blank/on").status_code == 200
    assert client.post("/api/actions", json={"action": "togglePower", "device": "lights"}).json()["accepted"] is False
    assert client.post("/api/actions", json={"action": "wake"}).json()["page"] == "Home"
    assert emitted == [] and host == ["wake"]


def test_obsolete_power_command_is_rejected_at_transport_boundary():
    controller, _, _, _ = application()
    power = controller.power
    state = power.states["lights"]
    state.reachable = power.connected = True
    state.desired = True
    state.session = "new"
    assert not power.valid(PowerCommand("power/lights/set", "old", True))
    assert not power.valid(PowerCommand("power/lights/set", "new", False))


@pytest.mark.parametrize("actual", [True, False, None])
def test_unreachable_sound_and_lights_share_disabled_style_and_preserve_output(actual):
    config, _, _ = services()
    config.site = SiteConfig.model_validate(
        {
            "powerDevices": [
                {"name": "lights", "label": "Lights", "topic": "power/lights"},
                {"name": "rack", "label": "Rack", "topic": "power/rack", "lighting": False},
                {"name": "speakers", "label": "Speakers", "topic": "power/speakers", "lighting": False},
            ],
            "powerGroups": [{"name": "sound", "label": "Sound", "members": ["rack", "speakers"], "delay_ms": 2000}],
        }
    )
    controller = Controller(config)
    controller.power.connected = True
    for name, state in controller.power.states.items():
        state.actual = actual
        state.desired = actual is True
        state.reachable = name == "rack"  # One lost member makes the whole sound group unavailable.
    with TestClient(create_app(controller, hardware=False)) as client:
        buttons = client.get("/api/state").json()["sections"][0]["buttons"]
    assert [b["label"] for b in buttons] == ["Sound: Unreachable", "Lights: Unreachable"]
    assert all(not b["enabled"] and b["color"] == config.dashboard.styles.idle for b in buttons)
    assert all(s.actual is actual and s.desired is (actual is True) for s in controller.power.states.values())

    # Fresh contact restores enabled controls offering a red power-off action.
    controller.lighting.by_name = {f.name.lower(): i for i, f in enumerate(controller.config.dashboard.functions, 1)}
    for state in controller.power.states.values():
        state.reachable = state.actual = state.desired = True
        state.lastSeenElapsed = controller.clock.elapsed_ms()
    controller.power.groups.saved["sound"].phase = "settled"
    controller.power.groups.saved["sound"].desired = True
    buttons = controller.model.sections()[0]["buttons"]
    assert all(
        b["enabled"]
        and b["color"] == config.dashboard.styles.idle
        and b["borderColor"] == config.dashboard.styles.allOff.buttonColor
        for b in buttons
    )
