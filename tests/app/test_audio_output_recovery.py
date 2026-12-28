import asyncio
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_bluetooth import PHONE
from test_bluetooth_readiness import power_state, receiver
from test_bluetooth_runtime import OUTPUTS

from stagebox.audio_shutdown import SoundShutdown
from stagebox.bluetooth_runtime import BluetoothReceiver


class Process:
    returncode = None

    def kill(self):
        self.returncode = -9

    async def wait(self):
        return self.returncode


async def output_fixture(monkeypatch, grouped=False):
    controller, backend = receiver(grouped)
    power_state(controller, "on")
    player = BluetoothReceiver(controller)
    graph = deepcopy(OUTPUTS)
    processes, gains = [], []
    graph_state = {"nodes": graph, "error": False}

    async def read():
        if graph_state["error"]:
            raise OSError("PipeWire monitor disconnected")
        return graph_state["nodes"]

    async def spawn(*args, **kwargs):
        process = Process()
        processes.append(process)
        return process

    async def restore():
        gains.append(1)

    async def stop():
        pass

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    player.graph.read = read
    sound = SoundShutdown(controller, SimpleNamespace(stop=stop), player)
    sound.output = SimpleNamespace(restore=restore, fade=stop)
    await player.route_audio()
    await sound.prepare_test()
    assert controller.bluetooth.snapshot()["connectable"]
    return controller, backend, player, sound, graph_state, processes, gains


@pytest.mark.parametrize("playing", [False, True])
@pytest.mark.parametrize("failure", ["sink", "limiter", "raw_output", "monitor"])
def test_output_loss_blocks_idle_and_active_bluetooth_and_recovers_gain(monkeypatch, playing, failure):
    async def exercise():
        controller, backend, player, sound, graph, processes, gains = await output_fixture(monkeypatch)
        if playing:
            phone = replace(PHONE, paired=True, connected=True)
            controller.bluetooth.device = phone
            backend.items = [phone]
            graph["nodes"].append(
                {
                    "id": 42,
                    "type": "PipeWire:Interface:Node",
                    "info": {"props": {"media.class": "Audio/Source", "node.name": "bluez_input.AA_00_00_00_00_01.0"}},
                }
            )
            await player.route_audio()
            assert len(processes) == 1
        valid = deepcopy(graph["nodes"])
        if failure == "monitor":
            graph["error"] = True
        elif failure == "raw_output":
            graph["nodes"].append(
                {"id": 12, "type": "PipeWire:Interface:Node", "info": {"props": {"node.name": "stagebox-usb"}}}
            )
        else:
            del graph["nodes"][0 if failure == "sink" else 1]
        with pytest.raises((OSError, ValueError)):
            await player.route_audio()
        assert not controller.bluetooth.snapshot()["connectable"]
        assert not controller.bluetooth.action("bluetoothConnect")
        with pytest.raises(PermissionError):
            controller.bluetooth.authorize(backend.items[0], None)
        assert all(process.returncode == -9 for process in processes)
        assert not controller.bluetooth.audio_ready
        graph["error"], graph["nodes"] = False, valid
        await player.route_audio()
        assert not controller.bluetooth.snapshot()["connectable"]
        sound.tick()
        await sound.restore_task
        assert gains == [1, 1]
        assert controller.bluetooth.snapshot()["connectable"]
        await player.route_audio()
        assert len(processes) == (2 if playing else 0)
        await sound.stop()
        await player.stop_audio()
        await controller.bluetooth.stop()

    asyncio.run(exercise())


def test_unmanaged_output_recovers_an_outage_but_preserves_deliberate_all_off(monkeypatch):
    async def exercise():
        controller, _, player, sound, graph, _, gains = await output_fixture(monkeypatch, None)
        graph["error"] = True
        with pytest.raises(OSError):
            await player.route_audio()
        graph["error"] = False
        await player.route_audio()
        sound.tick()
        await sound.restore_task
        assert gains == [1, 1] and controller.bluetooth.snapshot()["connectable"]
        await sound.shutdown("")
        await sound.cleanup
        graph["error"] = True
        with pytest.raises(OSError):
            await player.route_audio()
        graph["error"] = False
        await player.route_audio()
        sound.tick()
        await asyncio.sleep(0)
        assert gains == [1, 1] and controller.audio_muted
        assert not controller.bluetooth.snapshot()["connectable"]
        await sound.prepare_test()
        assert gains == [1, 1, 1] and controller.bluetooth.snapshot()["connectable"]
        await sound.stop()
        await controller.bluetooth.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("replacement", ["sink", "limiter", "restart"])
def test_replaced_output_cannot_be_marked_ready_by_a_previous_gain_restore(monkeypatch, replacement):
    async def exercise():
        controller, _, player, sound, graph, _, _ = await output_fixture(monkeypatch)
        power_state(controller, "off")
        sound.tick()
        power_state(controller, "on")
        entered, release = asyncio.Event(), asyncio.Event()

        async def restore():
            entered.set()
            await release.wait()

        sound.output.restore = restore
        sound.tick()
        await entered.wait()
        if replacement == "restart":
            graph["error"] = True
            with pytest.raises(OSError):
                await player.route_audio()
            graph["error"] = False  # A restarted server may reuse the same object IDs.
        else:
            node = graph["nodes"][0 if replacement == "sink" else 1]
            node["info"]["props"]["object.serial"] = 999
        await player.route_audio()
        release.set()
        await sound.restore_task
        assert not controller.bluetooth.snapshot()["connectable"]
        sound.tick()
        await sound.restore_task
        assert controller.bluetooth.snapshot()["connectable"]
        await sound.stop()
        await controller.bluetooth.stop()

    asyncio.run(exercise())
