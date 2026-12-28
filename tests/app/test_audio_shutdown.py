import asyncio
from types import SimpleNamespace

from test_web import application

from stagebox.audio_shutdown import AudioOutput, SoundShutdown
from stagebox.audio_state import OutputReadiness
from stagebox.config import AudioConfig


def test_fade_then_power_is_independent_of_slow_phone_cleanup():
    async def exercise():
        controller, _, _, _ = application()
        controller.config.site.audio = AudioConfig(runtime_dir="/run/test", sink="stagebox-limited")
        events = []
        release = asyncio.Event()

        class Output:
            muted = False

            async def fade(self):
                events.append("fade-start")
                await asyncio.sleep(0)
                events.append("fade-zero")
                self.muted = True

            async def restore(self):
                events.append("restore-unity")
                self.muted = False

        async def stop_test():
            events.append("stop-test")

        async def stop_receiver():
            events.append("stop-receiver")

        async def disconnect():
            events.append("phone-stop")
            await release.wait()
            events.append("disconnected")

        player = SimpleNamespace(stop=stop_test)
        receiver = SimpleNamespace(stop_audio=stop_receiver)
        shutdown = SoundShutdown(controller, player, receiver)
        shutdown.output = Output()
        controller.bluetooth.shutdown_devices = disconnect
        controller.finish_audio_shutdown = lambda device: events.append("power-off")
        shutdown.action("audio")
        await shutdown.task
        await asyncio.sleep(0)
        assert events[:4] == ["fade-start", "fade-zero", "stop-test", "stop-receiver"]
        assert "power-off" in events and "disconnected" not in events
        release.set()
        await shutdown.cleanup
        assert events.index("fade-zero") < events.index("phone-stop") < events.index("disconnected")
        assert events.index("fade-zero") < events.index("power-off")
        # Explicit admin test restores gain even with no reachable or powered supplies.
        assert not controller.power.powered
        await player.prepare()
        assert events[-1] == "restore-unity"
        await shutdown.stop()

    asyncio.run(exercise())


def test_runtime_stop_waits_for_active_fade_and_local_playback_cleanup():
    async def exercise():
        controller, _, _, _ = application()
        events = []
        fade_started, finish_fade = asyncio.Event(), asyncio.Event()
        local_stop_started, finish_local_stop = asyncio.Event(), asyncio.Event()

        async def fade():
            events.append("fade-start")
            fade_started.set()
            await finish_fade.wait()
            events.append("fade-complete")

        async def stop_player():
            events.append("local-stop-start")
            local_stop_started.set()
            await finish_local_stop.wait()
            events.append("local-stop-complete")

        async def stop_receiver():
            events.append("receiver-stop")

        async def phone_cleanup():
            try:
                await asyncio.Event().wait()
            finally:
                events.append("phone-cleanup-cancelled")

        shutdown = SoundShutdown(
            controller,
            SimpleNamespace(stop=stop_player),
            SimpleNamespace(stop_audio=stop_receiver),
        )
        shutdown.output = SimpleNamespace(fade=fade)
        controller.finish_audio_shutdown = lambda device: events.append("power-release")
        shutdown.action("sound")
        await fade_started.wait()
        shutdown.cleanup = asyncio.create_task(phone_cleanup())

        stopping = asyncio.create_task(shutdown.stop())
        await asyncio.sleep(0)
        assert not shutdown.task.done()
        finish_fade.set()
        await local_stop_started.wait()
        assert "power-release" not in events
        finish_local_stop.set()
        await stopping

        assert events.index("fade-complete") < events.index("local-stop-complete")
        assert events.index("local-stop-complete") < events.index("power-release")
        assert events[-1] == "phone-cleanup-cancelled"

    asyncio.run(exercise())


def test_real_fade_targets_only_limited_sink_over_half_a_second(monkeypatch):
    async def exercise():
        output = AudioOutput(AudioConfig(runtime_dir="/run/test", sink="limited"))
        events = []

        async def command(*args):
            events.append((asyncio.get_running_loop().time(), args))
            if args[0] == "pw-dump":
                return b'[{"id":42,"type":"PipeWire:Interface:Node","info":{"props":{"node.name":"limited"}}}]'
            return b""

        output.command = command
        await output.fade()
        gains = [args[-1] for _, args in events[1:]]
        assert len(gains) == 10
        assert all(args[:5] == ("pw-cli", "--remote=pipewire-0", "set-param", "42", "Props") for _, args in events[1:])
        assert "0.0" in gains[-1]
        assert events[-1][0] - events[0][0] >= 0.49
        assert output.muted
        await output.restore()
        assert not output.muted and "1" in events[-1][1][-1]

    asyncio.run(exercise())


def test_audio_node_skips_pipewire_objects_without_info():
    async def exercise():
        output = AudioOutput(AudioConfig(runtime_dir="/run/test", sink="limited"))

        async def command(*args):
            return (
                b'[{"id":1,"type":"PipeWire:Interface:Node"},'
                b'{"id":42,"type":"PipeWire:Interface:Node","info":{"props":{"node.name":"limited"}}}]'
            )

        output.command = command
        assert await output.node() == 42

    asyncio.run(exercise())


def test_sound_gain_is_reconciled_for_standalone_power_device():
    from stagebox.state import DeviceState

    async def exercise():
        device = SimpleNamespace(name="sound", lighting=False)
        state = DeviceState(actual=True, reachable=True, desired=True)
        power = SimpleNamespace(
            audio_hold=False,
            sound_ready=True,
            sound_configured=True,
            groups=SimpleNamespace(status=lambda _: {"actual": True, "pending": False}, member_of=lambda _: None),
            states={"sound": state},
        )
        controller = SimpleNamespace(
            config=SimpleNamespace(
                site=SimpleNamespace(
                    audio=AudioConfig(runtime_dir="/run/test", sink="limited"),
                    bluetooth=None,
                    powerGroups=[],
                    powerDevices=[device],
                )
            ),
            power=power,
            audio_muted=True,
            output_state=OutputReadiness(),
            changed=lambda: None,
        )
        player = SimpleNamespace(prepare=None)
        shutdown = SoundShutdown(controller, player, SimpleNamespace())
        restored = []

        async def restore_output():
            restored.append(True)

        shutdown.output = SimpleNamespace(restore=restore_output)
        shutdown.tick()
        await shutdown.restore_task
        assert restored == [True]
        assert not controller.audio_muted

    asyncio.run(exercise())


def test_fading_holds_audio_commands_and_duplicate_toggles_are_rejected():
    from stagebox.config import Configuration, DashboardConfig, SiteConfig
    from stagebox.controller import Controller
    from stagebox.state import PowerCommand

    config = Configuration(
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
        SiteConfig.model_validate(
            {
                "powerDevices": [
                    {"name": n, "label": n, "topic": "power/" + n, "lighting": False} for n in ["rack", "speakers"]
                ],
                "powerGroups": [{"name": "audio", "label": "Sound", "members": ["rack", "speakers"], "delay_ms": 2000}],
            }
        ),
    )
    controller = Controller(config)
    power = controller.power
    power.connected = True
    for s in power.states.values():
        s.actual = s.desired = s.reachable = True
        s.session = "boot"
        s.lastSeenElapsed = power.clock.elapsed_ms()
    power.groups.saved["audio"].phase = "settled"
    power.groups.saved["audio"].desired = True
    requests = []
    controller.sound_shutdown = requests.append
    _, session = controller.session(None)
    assert controller.action(session, {"action": "togglePower", "device": "audio"})
    assert requests == ["audio"] and power.audio_hold
    assert not controller.action(session, {"action": "togglePower", "device": "audio"})
    assert power.publish("audio") == []
    assert not power.valid(PowerCommand("power/rack/set", "boot", True))
    assert controller.action(session, {"action": "allPowerOff"})
    assert requests == ["audio"]
