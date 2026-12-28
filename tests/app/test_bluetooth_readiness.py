import asyncio
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_bluetooth import PHONE, Backend
from test_web import application

from stagebox.audio_shutdown import SoundShutdown
from stagebox.config import Configuration, SiteConfig
from stagebox.controller import Controller


def receiver(grouped):
    names = [] if grouped is None else (["rack", "speakers"] if grouped else ["sound"])
    site = SiteConfig.model_validate(
        {
            "audio": {"runtime_dir": "/run/test", "sink": "limited"},
            "bluetooth": {},
            "powerDevices": [
                {"name": name, "label": name, "topic": "power/" + name, "lighting": False} for name in names
            ],
            "powerGroups": [{"name": "audio", "label": "Sound", "members": names, "delay_ms": 2000}] if grouped else [],
        }
    )
    controller = Controller(Configuration(application()[0].config.dashboard, site))
    # The hardware boundary has supplied a valid sink and limiter, not restored gain.
    controller.output_state.observe((10, 11))
    controller.health.observe("audio", True, "Limited output available")
    backend = Backend()
    backend.items = [replace(PHONE, paired=True)]
    controller.bluetooth.backend = backend
    controller.power.connected = True
    return controller, backend


def power_state(controller, state):
    for device in controller.power.states.values():
        device.actual = device.desired = state != "off"
        device.reachable = state != "unreachable"
        device.pending = state == "pending"
        device.session = "boot"
        device.lastSeen = controller.clock.wall_ms()
        device.lastSeenElapsed = controller.clock.elapsed_ms()
    for group in controller.power.groups.saved.values():
        group.desired = state != "off"
        group.phase = "starting" if state == "pending" else "settled"
        group.reason = None


@pytest.mark.parametrize("grouped", [False, True])
def test_recovered_output_unblocks_power_controls_after_failed_admin_test_while_off(grouped):
    async def exercise():
        controller, _ = receiver(grouped)
        power_state(controller, "off")
        failing, attempts = True, 0

        async def restore():
            nonlocal attempts
            attempts += 1
            if failing:
                raise OSError("Output unavailable")

        sound = SoundShutdown(controller, SimpleNamespace(), SimpleNamespace())
        sound.output = SimpleNamespace(restore=restore)
        with pytest.raises(OSError):
            await sound.prepare_test()
        assert controller.output_state.gain_failed
        controller.health.observe("audio", False, "Output unavailable")
        assert not controller.sound_state.controls_available

        failing = False
        controller.health.observe("audio", True, "Limited output available")
        sound.tick()
        assert controller.sound_state.controls_available
        assert controller.audio_muted and not controller.sound_state.can_play()
        assert not controller.bluetooth.can_connect()
        assert attempts == 1, "a successful probe must not restore gain or undo deliberate mute"
        assert controller.output_state.gain_failed, "diagnostics retain the failed restore until actual recovery"
        _, session = controller.session(None)
        session.page = "Sound"
        snapshot = controller.snapshot(session)
        assert snapshot["availability"]["sound"]
        assert all(button["enabled"] for section in snapshot["soundSections"] for button in section["buttons"])
        await sound.stop()
        await controller.bluetooth.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("grouped", [False, True, None])
def test_restart_keeps_bluetooth_blocked_until_power_and_retained_gain_are_ready(grouped):
    async def exercise():
        controller, backend = receiver(grouped)
        assert controller.audio_muted
        restored, release = asyncio.Event(), asyncio.Event()
        gain = 0

        async def stop():
            pass

        async def restore():
            nonlocal gain
            restored.set()
            await release.wait()
            gain = 1

        shutdown = SoundShutdown(controller, SimpleNamespace(stop=stop), SimpleNamespace(stop_audio=stop))
        shutdown.output = SimpleNamespace(restore=restore)
        if grouped is not None:
            for state in ("off", "unreachable", "pending"):
                power_state(controller, state)
                shutdown.tick()
                assert shutdown.restore_task is None
                assert not controller.bluetooth.snapshot()["connectable"]
                assert not controller.bluetooth.action("bluetoothConnect")
                with pytest.raises(PermissionError):
                    controller.bluetooth.authorize(backend.items[0], None)
        power_state(controller, "on")
        shutdown.tick()
        await restored.wait()
        assert gain == 0 and controller.audio_muted
        assert not controller.bluetooth.snapshot()["connectable"]
        release.set()
        await shutdown.restore_task
        assert gain == 1 and not controller.audio_muted
        assert controller.bluetooth.snapshot()["connectable"]
        controller.bluetooth.authorize(backend.items[0], None)
        backend.items = [replace(PHONE, paired=True, connected=True)]
        await controller.bluetooth.refresh()
        assert controller.bluetooth.device.path == PHONE.path
        await shutdown.stop()
        await controller.bluetooth.stop()

    asyncio.run(exercise())


def test_output_recovery_retries_and_admin_test_does_not_bypass_power_gate():
    async def exercise():
        controller, _ = receiver(False)
        power_state(controller, "on")
        attempts = 0

        async def restore():
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise OSError("PipeWire is down")

        shutdown = SoundShutdown(controller, SimpleNamespace(), SimpleNamespace())
        shutdown.output = SimpleNamespace(restore=restore)
        shutdown.tick()
        await shutdown.restore_task
        assert controller.audio_muted and not controller.bluetooth.snapshot()["connectable"]
        assert "unavailable" in controller.audio_message
        shutdown.tick()
        await shutdown.restore_task
        assert attempts == 2 and controller.bluetooth.snapshot()["connectable"]
        power_state(controller, "off")
        controller.audio_muted = True
        await shutdown.prepare_test()
        assert attempts == 3 and not controller.audio_muted
        assert not controller.bluetooth.snapshot()["connectable"]
        await shutdown.stop()
        await controller.bluetooth.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("grouped", [False, True])
def test_failed_gain_recovery_after_a_ready_output_blocks_connections_until_retry(grouped):
    async def exercise():
        controller, backend = receiver(grouped)
        power_state(controller, "on")
        failing = False

        async def restore():
            if failing:
                raise OSError("PipeWire failed during power recovery")

        shutdown = SoundShutdown(controller, SimpleNamespace(), SimpleNamespace())
        shutdown.output = SimpleNamespace(restore=restore)
        await shutdown.prepare_test()
        assert controller.bluetooth.snapshot()["connectable"]
        power_state(controller, "off")
        shutdown.tick()
        power_state(controller, "on")
        failing = True
        for _ in range(2):
            shutdown.tick()
            await shutdown.restore_task
            assert not controller.bluetooth.snapshot()["connectable"]
            assert not controller.bluetooth.action("bluetoothConnect")
            with pytest.raises(PermissionError):
                controller.bluetooth.authorize(backend.items[0], None)
        failing = False
        shutdown.tick()
        await shutdown.restore_task
        assert controller.bluetooth.snapshot()["connectable"]
        await shutdown.stop()
        await controller.bluetooth.stop()

    asyncio.run(exercise())


def test_failed_admin_gain_restore_also_invalidates_previous_readiness():
    async def exercise():
        controller, _ = receiver(False)
        power_state(controller, "on")
        failing = False

        async def restore():
            if failing:
                raise OSError("USB output unavailable")

        sound = SoundShutdown(controller, SimpleNamespace(), SimpleNamespace())
        sound.output = SimpleNamespace(restore=restore)
        await sound.prepare_test()
        assert controller.bluetooth.snapshot()["connectable"]
        failing = True
        with pytest.raises(OSError):
            await sound.prepare_test()
        assert not controller.bluetooth.snapshot()["connectable"]
        failing = False
        await sound.prepare_test()
        assert controller.bluetooth.snapshot()["connectable"]
        await sound.stop()
        await controller.bluetooth.stop()

    asyncio.run(exercise())


def test_power_shutdown_gates_new_connections_but_keeps_active_audio_until_faded():
    async def exercise():
        controller, backend = receiver(True)
        power_state(controller, "on")
        controller.audio_muted = False
        controller.output_state.restored(controller.output_state.generation)
        phone = replace(PHONE, paired=True, connected=True)
        controller.bluetooth.device = phone
        backend.items = [phone]
        controller.power.audio_hold = True
        assert not controller.bluetooth.snapshot()["connectable"]
        await controller.bluetooth.refresh()
        assert controller.bluetooth.device is not None
        assert backend.events == []
        controller.bluetooth.request_shutdown()
        controller.audio_muted = True
        await controller.bluetooth.refresh()
        assert backend.events == [("stop", PHONE.path), ("disconnect", PHONE.path)]
        await controller.bluetooth.stop()

    asyncio.run(exercise())


def test_unmanaged_sound_shutdown_stays_muted_after_startup_has_completed():
    async def exercise():
        controller, _ = receiver(None)
        restored = []

        async def restore():
            restored.append(True)

        async def stop():
            pass

        shutdown = SoundShutdown(controller, SimpleNamespace(stop=stop), SimpleNamespace(stop_audio=stop))
        shutdown.output = SimpleNamespace(restore=restore, fade=stop)
        shutdown.tick()
        await shutdown.restore_task
        assert restored == [True] and not controller.audio_muted
        await shutdown.shutdown("")
        await shutdown.cleanup
        shutdown.tick()
        await asyncio.sleep(0)
        assert controller.audio_muted and restored == [True]
        await shutdown.prepare_test()
        assert not controller.audio_muted and restored == [True, True]
        await shutdown.stop()
        await controller.bluetooth.stop()

    asyncio.run(exercise())


def test_shutdown_cancels_pending_gain_recovery_before_fading():
    async def exercise():
        controller, _ = receiver(False)
        power_state(controller, "on")
        entered = asyncio.Event()
        events = []

        async def restore():
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                events.append("restore-cancelled")

        async def fade():
            events.append("faded")

        async def stop():
            pass

        shutdown = SoundShutdown(controller, SimpleNamespace(stop=stop), SimpleNamespace(stop_audio=stop))
        shutdown.output = SimpleNamespace(restore=restore, fade=fade)
        shutdown.tick()
        await entered.wait()
        await shutdown.shutdown("sound")
        await shutdown.cleanup
        assert events == ["restore-cancelled", "faded"]
        assert controller.audio_muted and not shutdown.startup_pending
        await shutdown.stop()
        await controller.bluetooth.stop()

    asyncio.run(exercise())
