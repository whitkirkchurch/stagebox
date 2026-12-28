import asyncio
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_bluetooth import OTHER, PHONE, Backend, ready
from test_web import application

from stagebox.audio_shutdown import SoundShutdown
from stagebox.bluetooth import BluetoothService
from stagebox.config import AudioConfig


@pytest.mark.parametrize("poll_during", ["player", "receiver"])
def test_shutdown_hands_phone_to_stop_cleanup_before_awaiting_local_players(poll_during):
    async def exercise():
        controller = application()[0]
        controller.config.site.audio = AudioConfig(runtime_dir="/run/test", sink="limited")
        service, backend = await ready()
        controller.bluetooth = service
        service.can_connect = lambda: not controller.audio_muted
        service.device = replace(PHONE, paired=True, connected=True)
        backend.items = [service.device]
        faded = False

        async def fade():
            nonlocal faded
            faded = True

        async def local_stop(which):
            assert faded
            if which == poll_during:
                async with service.lock:
                    await service.refresh()
                assert backend.events == [("stop", PHONE.path), ("disconnect", PHONE.path)]

        async def player_stop():
            await local_stop("player")

        async def receiver_stop():
            await local_stop("receiver")

        shutdown = SoundShutdown(
            controller, SimpleNamespace(stop=player_stop), SimpleNamespace(stop_audio=receiver_stop)
        )
        shutdown.output = SimpleNamespace(fade=fade)
        await shutdown.shutdown("audio")
        await shutdown.cleanup
        assert backend.items == [replace(PHONE, paired=True)]
        await shutdown.stop()
        await service.stop()

    asyncio.run(exercise())


def test_poll_already_untrusting_a_phone_switches_to_shutdown_before_disconnect():
    async def exercise():
        allowed = True
        service = BluetoothService(lambda: None, can_connect=lambda: allowed)
        backend = Backend()
        service.backend = backend
        backend.items = [replace(PHONE, paired=True, connected=True, trusted=True)]
        entered, resume = asyncio.Event(), asyncio.Event()
        original = backend.untrust

        async def untrust(device):
            entered.set()
            await resume.wait()
            await original(device)

        backend.untrust = untrust

        async def poll():
            async with service.lock:
                await service.refresh()

        polling = asyncio.create_task(poll())
        await entered.wait()
        shutdown = asyncio.create_task(service.shutdown_devices())
        await asyncio.sleep(0)
        allowed = False
        resume.set()
        await asyncio.gather(polling, shutdown)
        assert backend.events == [("untrust", PHONE.path), ("stop", PHONE.path), ("disconnect", PHONE.path)]
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("arrival_during", ["stop", "disconnect"])
@pytest.mark.parametrize("saved", [False, True])
@pytest.mark.parametrize("known", [False, True])
def test_shutdown_retries_late_connections_before_declaring_cleanup_complete(arrival_during, saved, known):
    async def exercise():
        service, backend = await ready()
        backend.items = [replace(PHONE, paired=True, connected=True)]
        if known:
            backend.items.append(replace(OTHER, paired=True))
        entered, resume = asyncio.Event(), asyncio.Event()
        original = backend.stop_playback if arrival_during == "stop" else backend.disconnect

        async def delayed(device):
            await original(device)
            if device.path == PHONE.path:
                entered.set()
                await resume.wait()

        if arrival_during == "stop":
            backend.stop_playback = delayed
        else:
            backend.disconnect = delayed
        cleanup = asyncio.create_task(service.shutdown_devices())
        await entered.wait()
        backend.items = [d for d in backend.items if d.path != OTHER.path] + [
            replace(OTHER, paired=saved, connected=True)
        ]
        resume.set()
        await cleanup
        assert service.shutdown_requested
        assert any(d.connected and d.path == OTHER.path for d in backend.items)
        async with service.lock:
            await service.refresh()
        assert not service.shutdown_requested
        assert not any(d.connected for d in backend.items)
        events = [event for event in backend.events if event[1] == OTHER.path]
        assert events == [("stop", OTHER.path), ("disconnect" if saved else "remove", OTHER.path)]
        assert service.remembered == 1 + int(saved)
        await service.stop()

    asyncio.run(exercise())
