import asyncio
import json
import subprocess
from unittest.mock import Mock

import pytest
from dbus_fast import Message
from test_web import application

from stagebox.bluetooth import Device
from stagebox.bluetooth_runtime import BluetoothReceiver
from stagebox.config import AudioConfig, BluetoothConfig

OUTPUTS = [
    {"id": 10, "type": "PipeWire:Interface:Node", "info": {"props": {"node.name": "limited"}}},
    {
        "id": 11,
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


def test_bluetooth_audio_uses_only_the_paired_input_and_private_limited_sink(monkeypatch):
    controller, _, _, _ = application()
    controller.config.site.audio = AudioConfig(runtime_dir="/run/test-audio", sink="limited")
    controller.bluetooth.device = Device("/phone", "Phone", "AA:00:00:00:00:01", True, True)
    controller.output_state.observe((10, 11))
    controller.output_state.restored(controller.output_state.generation)
    calls = []
    processes = []
    node = {"id": 42, "visible": True}

    class Process:
        def __init__(self, dump):
            self.returncode = None
            self.killed = False
            self.stdout = asyncio.StreamReader()
            if dump:
                self.update()

        def update(self):
            self.stdout.feed_data(
                json.dumps(
                    [{"id": 0, "type": "PipeWire:Interface:Core", "info": {"props": {"core.name": "pipewire-0"}}}]
                    + OUTPUTS
                    + [{"id": 42, "info": None}, {"id": 43, "info": None}]
                    + [
                        {
                            "id": node["id"] if "AA_" in name else 900,
                            "type": "PipeWire:Interface:Node",
                            "info": {"props": {"media.class": "Audio/Source", "node.name": name}},
                        }
                        for name in (
                            ["bluez_input.BB_00_00_00_00_02.0"]
                            + (["bluez_input.AA_00_00_00_00_01.0"] if node["visible"] else [])
                        )
                    ]
                ).encode()
            )

        def kill(self):
            self.killed = True
            self.returncode = -9

        async def wait(self):
            return self.returncode

    async def spawn(*args, **kwargs):
        calls.append((args, kwargs))
        process = Process(args[0] == "pw-dump")
        processes.append(process)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    async def exercise():
        receiver = BluetoothReceiver(controller)
        await receiver.route_audio()
        command, options = calls[-1]
        assert command[0] == "pw-loopback"
        assert "--capture=bluez_input.AA_00_00_00_00_01.0" in command
        assert "--playback=limited" in command
        assert options["env"]["PIPEWIRE_RUNTIME_DIR"] == "/run/test-audio"
        assert any("node.dont-fallback=true" in a for a in command)
        # A fade must keep its source running until the ramp has actually reached zero.
        playback = receiver.process
        controller.power.audio_hold = True
        for _ in range(120):
            await receiver.route_audio()
        assert not playback.killed
        assert [args[0] for args, _ in calls] == ["pw-dump", "pw-loopback"]
        assert "--monitor" in calls[0][0]
        node["id"] = 43
        processes[0].update()
        await asyncio.sleep(0)
        await receiver.route_audio()
        assert playback.killed and receiver.process is not playback
        node["visible"] = False
        processes[0].update()
        await asyncio.sleep(0)
        await receiver.route_audio()
        assert receiver.process is None
        assert all("BB_00" not in " ".join(args) for args, _ in calls if args[0] == "pw-loopback")
        node["visible"] = True
        processes[0].update()
        await asyncio.sleep(0)
        await receiver.route_audio()
        playback = receiver.process
        controller.audio_muted = True
        await receiver.route_audio()
        assert playback.killed and not controller.bluetooth.audio_ready
        controller.bluetooth.device = None
        for _ in range(120):
            await receiver.route_audio()
        assert [args[0] for args, _ in calls].count("pw-dump") == 1
        await receiver.graph.stop()
        assert processes[0].killed

    asyncio.run(exercise())


def test_subprocess_verification_failure_keeps_receiver_retrying(monkeypatch):
    controller, _, _, _ = application()
    controller.config.site.audio = AudioConfig(runtime_dir="/run/test-audio", sink="limited")
    controller.config.site.bluetooth = BluetoothConfig()
    controller.bluetooth.device = Device("/phone", "Phone", "AA:00:00:00:00:01", True, True)

    class Backend:
        def __init__(self, service, adapter, name):
            pass

        async def connect(self):
            pass

        async def stop(self):
            pass

    async def refresh():
        assert controller.bluetooth.lock.locked()

    async def stop_service():
        pass

    async def stop_loop(_seconds):
        raise asyncio.CancelledError

    controller.bluetooth.refresh = refresh
    controller.bluetooth.stop = stop_service
    monkeypatch.setattr("stagebox.bluetooth_runtime.BlueZ", Backend)
    monkeypatch.setattr(
        "stagebox.bluetooth_runtime.verify_graph",
        lambda audio, objects: (_ for _ in ()).throw(subprocess.CalledProcessError(1, "pw-dump")),
    )

    async def graph_read(self):
        return []

    monkeypatch.setattr("stagebox.pipewire.PipeWireGraph.read", graph_read)
    monkeypatch.setattr("stagebox.bluetooth_runtime.asyncio.sleep", stop_loop)

    async def exercise():
        receiver = BluetoothReceiver(controller)
        try:
            await receiver.run()
        except asyncio.CancelledError:
            pass
        assert "audio unavailable" in controller.bluetooth.message

    asyncio.run(exercise())


def test_daemon_restart_re_registers_the_touchscreen_pairing_agent(monkeypatch):
    async def exercise():
        controller, _, _, _ = application()
        controller.config.site.audio = AudioConfig(runtime_dir="/run/test-audio", sink="limited")
        controller.config.site.bluetooth = BluetoothConfig()
        owner = ":1.42"
        polls = 0
        registrations = []
        registered_again = asyncio.Event()

        class Bus:
            def __init__(self, **_options):
                self.serial = 0

            async def connect(self):
                return self

            def add_message_handler(self, handler):
                pass

            def disconnect(self):
                pass

            async def call(self, message):
                nonlocal owner, polls
                self.serial += 1
                message.serial = self.serial
                if message.member == "GetNameOwner":
                    reply = Message.new_method_return(message, "s", [owner])
                elif message.member == "GetManagedObjects":
                    polls += 1
                    if polls == 2:
                        owner = ":1.43"
                    reply = Message.new_method_return(message, "a{oa{sa{sv}}}", [{}])
                else:
                    reply = Message.new_method_return(message)
                    if message.member in ("RegisterAgent", "RequestDefaultAgent"):
                        registrations.append((owner, message.member))
                    if message.member == "RegisterAgent":
                        assert message.body[1] == "NoInputNoOutput"
                    if owner == ":1.43" and message.member == "RequestDefaultAgent":
                        registered_again.set()
                reply.sender = owner
                return reply

        monkeypatch.setattr("stagebox.bluez.MessageBus", Bus)
        receiver = BluetoothReceiver(controller)
        task = asyncio.create_task(receiver.run())
        try:
            await asyncio.wait_for(registered_again.wait(), 5)
            assert registrations == [
                (":1.42", "RegisterAgent"),
                (":1.42", "RequestDefaultAgent"),
                (":1.43", "RegisterAgent"),
                (":1.43", "RequestDefaultAgent"),
            ]
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    asyncio.run(exercise())


@pytest.mark.parametrize(("phase", "change"), [("graph", "disconnect"), ("spawn", "disconnect"), ("spawn", "shutdown")])
def test_audio_startup_cannot_route_a_stale_phone(monkeypatch, phase, change):
    async def exercise():
        controller, _, _, _ = application()
        controller.config.site.audio = AudioConfig(runtime_dir="/run/test-audio", sink="limited")
        controller.output_state.observe((10, 11))
        controller.output_state.restored(controller.output_state.generation)
        controller.bluetooth.device = Device("/phone", "Phone", "AA:00:00:00:00:01", True, True)
        receiver = BluetoothReceiver(controller)
        started, resume = asyncio.Event(), asyncio.Event()

        process = Mock(spec=asyncio.subprocess.Process, returncode=None)

        async def graph_read():
            if phase == "graph":
                started.set()
                await resume.wait()
            return OUTPUTS + [
                {
                    "id": 42,
                    "type": "PipeWire:Interface:Node",
                    "info": {"props": {"media.class": "Audio/Source", "node.name": "bluez_input.AA_00_00_00_00_01.0"}},
                }
            ]

        async def spawn(*args, **kwargs):
            assert phase == "spawn", "Disconnected phone must not start an audio process"
            started.set()
            await resume.wait()
            return process

        receiver.graph.read = graph_read
        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
        routing = asyncio.create_task(receiver.route_audio())
        await asyncio.wait_for(started.wait(), 1)
        if change == "shutdown":
            controller.bluetooth.request_shutdown()
            await receiver.stop_audio()
        else:
            controller.bluetooth.device = None
        message = controller.bluetooth.message
        resume.set()
        await routing
        if phase == "spawn":
            process.kill.assert_called_once()
            process.wait.assert_awaited_once()
        assert receiver.process is None and not controller.bluetooth.audio_ready
        assert receiver.source is None and receiver.source_id is None
        assert controller.bluetooth.message == message

    asyncio.run(exercise())
