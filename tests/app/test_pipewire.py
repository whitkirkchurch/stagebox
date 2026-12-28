import asyncio
import json

import pytest

from stagebox.audio import verify_graph
from stagebox.config import AudioConfig
from stagebox.pipewire import PipeWireGraph


def test_monitor_handles_chunked_updates_removal_id_reuse_and_server_restart(monkeypatch):
    processes = []

    class Process:
        returncode = None

        def __init__(self):
            self.stdout = asyncio.StreamReader()
            self.killed = False

        def kill(self):
            self.killed = True
            self.returncode = -9

        async def wait(self):
            return self.returncode

    async def spawn(*args, **options):
        assert args == ("pw-dump", "--remote=pipewire-0", "--monitor", "--no-colors")
        assert options["env"]["PIPEWIRE_RUNTIME_DIR"] == "/run/test-audio"
        process = Process()
        processes.append(process)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    async def exercise():
        graph = PipeWireGraph(AudioConfig(runtime_dir="/run/test-audio", sink="limited"))
        first_read = asyncio.create_task(graph.read())
        await asyncio.sleep(0)
        process = processes[0]
        initial = json.dumps(
            [
                {"id": 0, "type": "PipeWire:Interface:Core", "info": {"props": {"core.name": "pipewire-0"}}},
                {"id": 1, "type": "PipeWire:Interface:Node", "info": {"props": {"node.name": "Téléphone"}}},
                {"id": 2, "type": "PipeWire:Interface:Client", "info": {"props": {"application.name": "ignored"}}},
            ],
            ensure_ascii=False,
        ).encode()
        # Split inside a UTF-8 character and JSON object, not on array/line boundaries.
        split = initial.index(b"\xc3") + 1
        process.stdout.feed_data(initial[:split])
        await asyncio.sleep(0)
        assert not first_read.done()
        process.stdout.feed_data(initial[split:])
        assert (await first_read)[0]["info"]["props"]["node.name"] == "Téléphone"
        assert len(graph.nodes) == 1
        process.stdout.feed_data(
            json.dumps(
                [{"id": 1, "type": "PipeWire:Interface:Node", "info": {"state": "running", "params": {"large": []}}}]
            ).encode()
        )
        await asyncio.sleep(0)
        assert (await graph.read())[0]["info"] == {"props": {"node.name": "Téléphone"}, "state": "running"}
        process.stdout.feed_data(
            b'[{"id":1,"info":null}]\n'
            + json.dumps(
                [{"id": 1, "type": "PipeWire:Interface:Node", "info": {"props": {"node.name": "Replacement"}}}]
            ).encode()
        )
        await asyncio.sleep(0)
        assert (await graph.read())[0]["info"] == {"props": {"node.name": "Replacement"}}
        for _ in range(120):
            await graph.read()
        assert len(processes) == 1
        process.stdout.feed_eof()
        await asyncio.sleep(0)
        with pytest.raises(OSError, match="disconnected"):
            await graph.read()
        assert process.killed
        assert not graph.nodes
        assert graph.process is graph.task is None
        assert not graph.ready.is_set()
        replacement = asyncio.create_task(graph.read())
        await asyncio.sleep(0)
        processes[1].stdout.feed_data(b'[{"id":0,"type":"PipeWire:Interface:Core","info":{"props":{}}}]')
        assert await replacement == []
        await graph.stop()
        assert processes[1].killed

    asyncio.run(exercise())


def test_monitor_waits_for_initial_core_snapshot_before_reporting_ready(monkeypatch):
    class Process:
        returncode = None

        def __init__(self):
            self.stdout = asyncio.StreamReader()

        def kill(self):
            self.returncode = -9

        async def wait(self):
            return self.returncode

    processes = []

    async def spawn(*args, **kwargs):
        process = Process()
        processes.append(process)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    async def exercise():
        graph = PipeWireGraph(AudioConfig(runtime_dir="/run/test-audio", sink="limited"))
        first_read = asyncio.create_task(graph.read())
        await asyncio.sleep(0)
        process = processes[0]
        process.stdout.feed_data(b'[{"id":17,"info":null}]')
        await asyncio.sleep(0)
        assert not first_read.done()
        process.stdout.feed_data(
            b'[{"id":0,"type":"PipeWire:Interface:Core","info":{"props":{}},'
            b'"version":4},{"id":1,"type":"PipeWire:Interface:Node","info":{"props":{"node.name":"limited"}}}]'
        )
        assert [node["info"]["props"]["node.name"] for node in await first_read] == ["limited"]
        await graph.stop()

    asyncio.run(exercise())


def test_monitor_failure_before_initial_snapshot_is_reported_and_reaped(monkeypatch):
    class Process:
        returncode = 1

        def __init__(self):
            self.stdout = asyncio.StreamReader()
            self.stdout.feed_eof()

    async def spawn(*args, **kwargs):
        return Process()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    async def exercise():
        graph = PipeWireGraph(AudioConfig(runtime_dir="/run/test-audio", sink="limited"))
        with pytest.raises(OSError, match="disconnected"):
            await graph.read()
        await graph.stop()

    asyncio.run(exercise())


def test_monitored_graph_keeps_the_output_guard_when_the_limiter_disappears():
    audio = AudioConfig(runtime_dir="/run/test-audio", sink="limited")
    nodes = [
        {"id": 1, "type": "PipeWire:Interface:Node", "info": {"props": {"node.name": "limited"}}},
        {
            "id": 2,
            "type": "PipeWire:Interface:Node",
            "info": {
                "props": {
                    "node.name": "stagebox-limiter-output",
                    "target.object": "stagebox-usb",
                    "node.dont-fallback": True,
                    "node.dont-reconnect": True,
                }
            },
        },
    ]
    verify_graph(audio, nodes)
    with pytest.raises(ValueError, match="limited sink"):
        verify_graph(audio, nodes[1:])
    with pytest.raises(ValueError, match="limiter must target"):
        verify_graph(audio, nodes[:1])
    with pytest.raises(ValueError, match="limited sink"):
        verify_graph(
            audio, nodes + [{"type": "PipeWire:Interface:Node", "info": {"props": {"node.name": "stagebox-usb"}}}]
        )
