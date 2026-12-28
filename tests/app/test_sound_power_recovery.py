import asyncio
from types import SimpleNamespace

import pytest
from test_web import application

from stagebox.audio_shutdown import SoundShutdown
from stagebox.bluetooth import Device
from stagebox.config import Configuration, SiteConfig
from stagebox.controller import Controller


def sound_controller(grouped):
    devices = ["rack", "speakers"] if grouped else ["sound"]
    site = SiteConfig.model_validate(
        {
            "audio": {"runtime_dir": "/run/test", "sink": "limited"},
            "powerDevices": [
                {"name": name, "label": name, "topic": "power/" + name, "lighting": False} for name in devices
            ],
            "powerGroups": (
                [{"name": "audio", "label": "Sound", "members": devices, "delay_ms": 2000}] if grouped else []
            ),
        }
    )
    controller = Controller(Configuration(application()[0].config.dashboard, site))
    # These cases start with a previously reconciled, audible output.
    controller.audio_muted = False
    power = controller.power
    power.connected = True
    for state in power.states.values():
        state.actual = state.desired = state.reachable = True
        state.session = "boot"
        state.lastSeenElapsed = power.clock.elapsed_ms()
    if grouped:
        power.groups.saved["audio"].desired = True
        power.groups.saved["audio"].phase = "settled"
    return controller


@pytest.mark.parametrize("fade_fails", [False, True])
def test_gain_recovers_when_sound_cycles_off_and_on_between_ticks(fade_fails):
    async def exercise():
        controller = sound_controller(grouped=False)
        restored = []

        async def stop():
            pass

        class Output:
            async def fade(self):
                if fade_fails:
                    raise OSError("Audio service temporarily unavailable")

            async def restore(self):
                restored.append(True)

        shutdown = SoundShutdown(controller, SimpleNamespace(stop=stop), SimpleNamespace(stop_audio=stop))
        shutdown.output = Output()
        controller.output_state.restored(controller.output_state.generation)
        controller.sound_shutdown = shutdown.action
        _, session = controller.session(None)
        assert controller.action(session, {"action": "togglePower", "device": "sound"})
        await shutdown.task
        await shutdown.cleanup
        controller.mqtt_report("power/sound/state", {"actual": False, "session": "boot", "sequence": 1}, False)
        assert controller.action(session, {"action": "togglePower", "device": "sound"})
        controller.mqtt_report("power/sound/state", {"actual": True, "session": "boot", "sequence": 2}, False)
        # No runtime tick saw the intermediate off state.
        shutdown.tick()
        assert shutdown.restore_task is not None
        await shutdown.restore_task
        assert restored == [True]
        assert not controller.audio_muted and controller.output_state.gain_ready
        await shutdown.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("member", ["rack", "speakers"])
def test_direct_group_member_toggle_has_no_shutdown_side_effects(member):
    controller = sound_controller(grouped=True)
    requests, commands = [], []
    controller.sound_shutdown = requests.append
    controller.emit = commands.extend
    phone = Device("/phone", "Phone", "AA:00:00:00:00:01", True, True)
    controller.bluetooth.device = phone
    _, session = controller.session(None)
    controller.action(session, {"action": "togglePower", "device": member})
    assert not requests and not commands
    assert not controller.power.audio_hold and not controller.audio_muted
    assert controller.bluetooth.device is phone
    assert all(state.actual and state.desired for state in controller.power.states.values())
    # The public group control still enters the proper fade-and-shutdown sequence.
    assert controller.action(session, {"action": "togglePower", "device": "audio"})
    assert requests == ["audio"] and controller.power.audio_hold
