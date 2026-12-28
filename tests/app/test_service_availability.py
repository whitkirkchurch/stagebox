"""Service blinds follow their own dependencies and recover from fresh evidence."""

from test_deadlines import FakeClock
from test_services import services

from stagebox.config import Configuration, SiteConfig
from stagebox.controller import Controller


def service_controller():
    config, _, _ = services()
    site = SiteConfig.model_validate(
        {
            "powerDevices": [
                {"name": name, "label": name, "topic": "power/" + name, "lighting": name == "lights"}
                for name in ["lights", "rack", "speakers"]
            ],
            "powerGroups": [{"name": "audio", "label": "Sound", "members": ["rack", "speakers"], "delay_ms": 2000}],
            "audio": {"runtime_dir": "/unused/audio", "sink": "limited"},
        }
    )
    controller = Controller(Configuration(config.dashboard, site), FakeClock())
    controller.qlc_link(True)
    controller.qlc_report("QLC+API|getFunctionsList|1|Full")
    controller.mqtt_link(True)
    for name in ["lights", "rack", "speakers"]:
        controller.mqtt_report(
            "power/" + name + "/state",
            '{"actual":false,"session":"boot","sequence":1}',
            False,
        )
    controller.health.observe("audio", True, "Audio output available")
    controller.health.observe("internet", True, "Internet reachable")
    return controller


def test_power_off_and_unrelated_failures_do_not_blind_working_services():
    controller = service_controller()
    _, session = controller.session(None)
    assert controller.snapshot(session)["availability"] == {"lighting": True, "sound": True}
    assert all(not state.actual for state in controller.power.states.values())
    controller.health.observe("internet", False, "Internet down")
    controller.config.site.panel_health_script = "/unused/panel"
    controller.health.observe("panel", False, "Panel check failed")
    assert controller.snapshot(session)["availability"] == {"lighting": True, "sound": True}

    controller.power.groups.saved["audio"].phase = "switching"
    controller.power.groups.saved["audio"].desired = True
    controller.power.groups.saved["audio"].reason = None
    assert controller.snapshot(session)["availability"] == {"lighting": True, "sound": True}


def test_lighting_faults_leave_sound_available_and_clear_after_recovery():
    controller = service_controller()
    _, session = controller.session(None)
    controller.qlc_link(False)
    assert controller.snapshot(session)["availability"] == {"lighting": False, "sound": True}
    controller.qlc_link(True)
    # Connection restores the page; controls wait for discovery. Missing expected
    # functions remain diagnostic while working controls stay usable.
    assert controller.snapshot(session)["availability"] == {"lighting": True, "sound": True}
    controller.qlc_report("QLC+API|getFunctionsList|1|Full")
    assert controller.snapshot(session)["availability"] == {"lighting": True, "sound": True}
    assert not controller.health.report()["ok"]
    controller.power.states["lights"].reachable = False
    assert controller.snapshot(session)["availability"] == {"lighting": False, "sound": True}
    controller.mqtt_report("power/lights/state", '{"actual":false,"session":"boot","sequence":2}', False)
    assert controller.snapshot(session)["availability"] == {"lighting": True, "sound": True}


def test_dmx_hard_failure_disables_lighting_actions_but_keeps_power_available():
    controller = service_controller()
    controller.config.site.qlc_dmx_recovery_script = "/unused/dmx-helper"
    controller.lighting.dmx_status = "failed"
    controller.lighting.dmx_detail = "QLC USB DMX write errors continued after restart."
    _, session = controller.session(None)
    assert controller.snapshot(session)["availability"]["lighting"] is False
    buttons = controller.snapshot(session)["lightingSections"]
    controls = [
        button
        for section in buttons
        for button in section["buttons"]
        if button.get("intent", {}).get("action") == "startScene"
    ]
    assert controls and all(not button["enabled"] for button in controls)
    assert not controller.action(session, {"action": "startScene", "scene": "stage-full"})
    assert controller.action(session, {"action": "togglePower", "device": "rack"})


def test_sound_faults_leave_lighting_available_and_clear_after_recovery():
    controller = service_controller()
    _, session = controller.session(None)
    controller.health.observe("audio", False, "Output unavailable")
    assert controller.snapshot(session)["availability"] == {"lighting": True, "sound": False}
    controller.health.observe("audio", True, "Output available")
    assert controller.snapshot(session)["availability"] == {"lighting": True, "sound": True}
    controller.power.states["rack"].reachable = False
    assert controller.snapshot(session)["availability"] == {"lighting": True, "sound": False}
    controller.mqtt_report("power/rack/state", '{"actual":false,"session":"boot","sequence":2}', False)
    assert controller.snapshot(session)["availability"] == {"lighting": True, "sound": True}
    controller.power.groups.saved["audio"].phase = "recovering"
    controller.power.groups.saved["audio"].reason = "switch confirmation timed out"
    assert controller.snapshot(session)["availability"] == {"lighting": True, "sound": False}


def test_shared_broker_recovery_waits_for_ordered_sound_reconciliation():
    controller = service_controller()
    _, session = controller.session(None)
    controller.mqtt_link(False)
    assert controller.snapshot(session)["availability"] == {"lighting": False, "sound": False}
    controller.mqtt_link(True)
    for name in ["lights", "rack", "speakers"]:
        controller.mqtt_report(
            "power/" + name + "/state",
            '{"actual":false,"session":"boot","sequence":2}',
            False,
        )
    assert controller.snapshot(session)["availability"] == {"lighting": True, "sound": False}
    controller.tick()
    controller.mqtt_report("power/speakers/state", '{"actual":false,"session":"boot","sequence":3}', False)
    controller.clock.elapsed += 2000
    controller.tick()
    controller.mqtt_report("power/rack/state", '{"actual":false,"session":"boot","sequence":3}', False)
    assert controller.snapshot(session)["availability"] == {"lighting": True, "sound": True}


def test_sound_health_blocks_new_pairing_without_interrupting_playback():
    controller = service_controller()
    for state in controller.power.states.values():
        state.desired = state.actual = True
    group = controller.power.groups.saved["audio"]
    group.desired, group.phase = True, "settled"
    controller.audio_muted = False
    controller.output_state.observe((1, 2))
    controller.output_state.restored(controller.output_state.generation)
    assert controller.bluetooth.can_connect()

    controller.health.observe("audio", False, "Audio health probe failed")
    assert not controller.bluetooth.can_connect()
    assert controller.bluetooth.can_play()
    controller.health.observe("audio", True, "Output available")
    assert controller.bluetooth.can_connect()
    controller.qlc_link(False)
    assert controller.bluetooth.can_connect()

    controller.power.states["rack"].reachable = False
    assert not controller.bluetooth.can_connect()
    assert controller.bluetooth.can_play()
