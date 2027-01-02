"""Hardware boundaries for the real receiver and sound shutdown acceptance tests."""

import asyncio
import json
import time
from contextlib import suppress
from dataclasses import replace
from types import SimpleNamespace

from dbus_fast import Message, MessageType

from stagebox.audio import CHANNEL_ACTIONS
from stagebox.audio_shutdown import AudioOutput, SoundShutdown
from stagebox.bluetooth import BluetoothService, Device
from stagebox.bluetooth_runtime import BluetoothReceiver
from stagebox.bluez import AGENT, BlueZ
from stagebox.config import Configuration, SiteConfig
from stagebox.state import DeviceState

DEMO_RECEIVER_NAME = "Whitkirk Community Centre"

PHONE = Device("/org/bluez/hci0/dev_AA", "Alice’s phone", "AA:00:00:00:00:01", False, False)
OTHER = Device("/org/bluez/hci0/dev_BB", "Bob’s phone", "BB:00:00:00:00:02", False, False)


class PhoneBackend:
    def __init__(self, records):
        self.items = []
        self.records = records
        self.playing = False
        self.block_stop = asyncio.Event()
        self.block_stop.set()
        self.fail = False

    def record(self, event, **values):
        self.records.append({"id": "bluetooth-hardware", "msg": {"event": event, "time": time.monotonic(), **values}})

    async def devices(self):
        return self.items[:]

    async def pairing(self, enabled):
        if self.fail:
            raise OSError("radio unavailable")
        self.record("pairing", enabled=enabled)

    async def remove(self, device):
        if device.connected:
            self.record("disconnect", device=device.path)
        self.record("forget", device=device.path)
        self.items = [d for d in self.items if d.path != device.path]

    async def disconnect(self, device):
        self.record("disconnect", device=device.path)
        self.items = [replace(d, connected=False) if d.path == device.path else d for d in self.items]

    async def untrust(self, device):
        self.record("untrust", device=device.path)
        device.trusted = False

    async def stop_playback(self, device):
        self.record("stop-playback", device=device.path)
        await self.block_stop.wait()
        self.playing = False


class Output(AudioOutput):
    def __init__(self, audio, records):
        super().__init__(audio)
        self.records = records
        self.fail_restore = False

    async def restore(self):
        if self.fail_restore:
            raise OSError("Gain restoration failed")
        await super().restore()

    async def node(self):
        return 42

    async def volume(self, node, gain):
        self.records.append(
            {"id": "audio-output", "msg": {"time": time.monotonic(), "gain": gain, "sink": self.audio.sink}}
        )

    async def fade(self):
        self.records.append({"id": "audio-output", "msg": {"event": "fade-start", "time": time.monotonic()}})
        await super().fade()


class ReceiverFixture:
    def __init__(self, controller, records):
        self.controller, self.records = controller, records
        self.backend = PhoneBackend(records)
        self.sound = None
        self.output = None

    async def reset(self):
        if self.sound:
            await self.sound.stop()
        with suppress(OSError, TimeoutError):
            await self.controller.bluetooth.stop()

    async def authorize_audio(self, phone):
        agent = BlueZ(self.controller.bluetooth, "hci0", self.controller.bluetooth.name)

        class Bus:
            async def send(self, reply):
                if reply.message_type != MessageType.METHOD_RETURN:
                    raise PermissionError("Phone's audio profile was rejected")

        agent.bus = Bus()
        agent.devices = self.backend.devices
        # Pairing/ACL connection alone is not an audio connection. Exercise the
        # real agent before the phone reports Connected, as BlueZ may do on the Pi.
        # BlueZ's A2DP listener requests 110d, not the advertised sink UUID 110b.
        for profile in ("110d", "110e"):
            await agent.respond(
                Message(
                    path=AGENT,
                    interface="org.bluez.Agent1",
                    member="AuthorizeService",
                    signature="os",
                    body=[phone.path, f"0000{profile}-0000-1000-8000-00805f9b34fb"],
                    serial=1,
                ),
                self.controller.bluetooth.pairing_id,
            )
        self.backend.record("audio-authorized", device=phone.path)

    async def setup(self, on=False):
        await self.reset()
        cfg = self.controller.config
        site = SiteConfig.model_validate(
            {
                "pin": "1234",
                "audio": {"runtime_dir": "/run/test-audio", "sink": "stagebox-limited"},
                "bluetooth": {"name": DEMO_RECEIVER_NAME},
                "powerDevices": [
                    {"name": n, "label": n, "topic": "stagebox/power/" + n, "lighting": n == "lighting"}
                    for n in ["lighting", "rack", "speakers"]
                ],
                "powerGroups": [{"name": "audio", "label": "Sound", "members": ["rack", "speakers"], "delay_ms": 2000}],
            }
        )
        self.controller.replace_config(Configuration(cfg.dashboard, site))
        self.controller.audio_muted = True
        self.controller.output_state.observe(None)
        self.controller.output_state.observe((10, 11))
        self.controller.power.connected = True
        for name in self.controller.power.states:
            self.controller.power.states[name] = DeviceState(
                actual=on if name != "lighting" else True,
                desired=on if name != "lighting" else True,
                reachable=True,
                session="test",
                sequence=1,
                lastSeen=self.controller.clock.wall_ms(),
                lastSeenElapsed=self.controller.clock.elapsed_ms(),
            )
        self.controller.power.groups.saved["audio"].desired = on
        self.controller.power.groups.saved["audio"].phase = "settled"
        self.controller.bluetooth = BluetoothService(
            self.controller.changed,
            name=DEMO_RECEIVER_NAME,
            can_connect=lambda: self.controller.sound_state.can_connect(),
            can_play=lambda: self.controller.sound_state.can_play(),
            can_control=lambda: not self.controller.power.audio_hold,
        )
        self.backend = PhoneBackend(self.records)
        self.controller.bluetooth.backend = self.backend
        self.controller.bluetooth.message = "Tap Connect device to pair."
        self.controller.health.observe("audio", True, "Limited USB output available")
        self.controller.health.observe("internet", True, "Internet reachable")
        self.output = Output(site.audio, self.records)

        async def stop_test():
            self.controller.audio_playing = False
            self.records.append({"id": "audio-test", "msg": {"event": "stopped", "time": time.monotonic()}})

        async def stop_receiver():
            self.records.append({"id": "audio-receiver", "msg": {"event": "stopped", "time": time.monotonic()}})

        self.sound = SoundShutdown(
            self.controller, SimpleNamespace(stop=stop_test), SimpleNamespace(stop_audio=stop_receiver)
        )
        self.sound.output = self.output
        self.controller.sound_shutdown = self.sound.action

        def audio_action(action):
            async def playback():
                if action in CHANNEL_ACTIONS:
                    await self.sound.prepare_test()
                    self.records.append({"id": "audio-test", "msg": {"event": "playing", "sink": site.audio.sink}})
                else:
                    await stop_test()

            asyncio.create_task(playback())

        self.controller.audio_action = audio_action
        if on:
            await self.sound.restore()
        self.records.clear()
        self.controller.changed()

    async def route(self):
        # Exercise production routing; only PipeWire process creation/output is replaced.
        class Process:
            returncode = None

            def __init__(self):
                self.stdout = asyncio.StreamReader()
                self.stdout.feed_data(
                    json.dumps(
                        [
                            {"id": 0, "type": "PipeWire:Interface:Core", "info": {"props": {}}},
                            {
                                "id": 10,
                                "type": "PipeWire:Interface:Node",
                                "info": {"props": {"node.name": "stagebox-limited"}},
                            },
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
                            {
                                "id": 42,
                                "type": "PipeWire:Interface:Node",
                                "info": {
                                    "props": {
                                        "media.class": "Audio/Source",
                                        "node.name": "bluez_input.AA_00_00_00_00_01.0",
                                    }
                                },
                            },
                        ]
                    ).encode()
                )

            async def wait(self):
                return self.returncode

            def kill(self):
                self.returncode = -9

        async def spawn(*arguments, **options):
            self.backend.record("audio-process", command=arguments[0])
            if arguments[0] == "pw-loopback":
                self.records.append(
                    {
                        "id": "audio-receiver",
                        "msg": {
                            "event": "route",
                            "arguments": arguments,
                            "runtime": options["env"]["PIPEWIRE_RUNTIME_DIR"],
                        },
                    }
                )
            return Process()

        original_spawn = asyncio.create_subprocess_exec
        try:
            asyncio.create_subprocess_exec = spawn
            receiver = BluetoothReceiver(self.controller)
            for _ in range(120):
                await self.controller.bluetooth.refresh()
                await receiver.route_audio()
            await receiver.stop_audio()
            await receiver.graph.stop()
        finally:
            asyncio.create_subprocess_exec = original_spawn

    async def command(self, data):
        if "setup" in data:
            await self.setup(data.get("on", False))
        service = self.controller.bluetooth
        phone = OTHER if data.get("other") else PHONE
        if data.get("powerOffline"):
            self.controller.mqtt_report("stagebox/power/" + data["powerOffline"] + "/online", "false", False)
        if data.get("powerReport"):
            report = data["powerReport"]
            state = self.controller.power.states[report["device"]]
            self.controller.mqtt_report(
                "stagebox/power/" + report["device"] + "/state",
                json.dumps(
                    {
                        "actual": report["actual"],
                        "session": state.session,
                        "sequence": state.sequence + 1,
                        "request": report.get("request", state.reply.id if state.reply else None),
                    }
                ),
                False,
            )
        if data.get("powerState"):
            state = data["powerState"]
            for name, device in self.controller.power.states.items():
                if name != "lighting":
                    device.actual = device.desired = state != "off"
                    device.reachable = state != "unreachable"
                    device.pending = state == "pending"
            group = self.controller.power.groups.saved["audio"]
            group.desired = state != "off"
            group.phase = "starting" if state == "pending" else "settled"
            group.reason = None
        if data.get("gainPending"):
            self.controller.audio_muted = self.output.muted = True
            self.controller.output_state.invalidate_gain()
        if "failGain" in data:
            self.output.fail_restore = data["failGain"]
            if self.output.fail_restore:
                await self.sound.restore()
        if data.get("outputLost"):
            receiver = BluetoothReceiver(self.controller)

            async def unavailable_graph():
                raise OSError("PipeWire graph monitor disconnected")

            receiver.graph.read = unavailable_graph
            with suppress(OSError):
                await receiver.route_audio()
        if data.get("rememberPhone"):
            self.backend.items.append(replace(PHONE, paired=True))
            await service.refresh()
        if data.get("soundTick"):
            self.sound.tick()
        if data.get("refresh"):
            await service.refresh()
        if data.get("authorize"):
            self.backend.items = [d for d in self.backend.items if d.path != phone.path] + [phone]
            service.authorize(phone, service.pairing_id)
        if data.get("paired"):
            self.backend.items = [d for d in self.backend.items if d.path != phone.path] + [replace(phone, paired=True)]
            await self.authorize_audio(phone)
            self.backend.items = [d for d in self.backend.items if d.path != phone.path] + [
                replace(phone, paired=True, connected=True)
            ]
            self.backend.playing = True
            await service.refresh()
            service.audio_ready = True
        if data.get("second"):
            try:
                service.authorize(OTHER, service.pairing_id)
            except PermissionError:
                self.backend.record("second-rejected")
        if data.get("agent"):
            agent = BlueZ(service, "hci0", service.name)
            replies = []

            class Bus:
                async def send(self, reply):
                    replies.append(reply)

            agent.bus = Bus()

            async def devices():
                return [next((d for d in self.backend.items if d.path == phone.path), phone)]

            agent.devices = devices
            kind = data["agent"]
            profile = "0000110d-0000-1000-8000-00805f9b34fb"
            message = Message(
                path=AGENT,
                interface="org.bluez.Agent1",
                member=kind,
                signature="ou" if kind == "RequestConfirmation" else "os" if kind == "AuthorizeService" else "o",
                body=(
                    [phone.path, 123456]
                    if kind == "RequestConfirmation"
                    else [phone.path, profile]
                    if kind == "AuthorizeService"
                    else [phone.path]
                ),
                serial=1,
            )
            if data.get("stale"):
                started, release = asyncio.Event(), asyncio.Event()

                async def delayed_devices():
                    started.set()
                    await release.wait()
                    return [phone]

                agent.devices = delayed_devices
                pending = asyncio.create_task(agent.respond(message, agent.service.pairing_id))
                await started.wait()
                service.action("bluetoothCancel")
                await asyncio.gather(*service.tasks)
                service.action("bluetoothConnect")
                await asyncio.gather(*service.tasks)
                release.set()
                await pending
            else:
                await agent.respond(message, agent.service.pairing_id)
            self.backend.record("agent-reply", accepted=replies[-1].message_type == MessageType.METHOD_RETURN)
        if data.get("drop"):
            self.backend.items = [replace(PHONE, paired=True, connected=False)]
            await service.refresh()
        if data.get("expireReservation"):
            assert service.reservation is not None
            service.reservation.expires = time.monotonic() - 1
            await service.refresh()
        if data.get("expire"):
            service.deadline = time.monotonic() - 1
            await service.refresh()
        if data.get("extraDevice"):
            self.backend.items.append(replace(OTHER, paired=True, connected=True))
        if data.get("rememberOther"):
            self.backend.items.append(replace(OTHER, paired=True))
            await service.refresh()
        if data.get("blockStop"):
            self.backend.block_stop.clear()
        if data.get("releaseStop"):
            self.backend.block_stop.set()
            if self.sound and self.sound.cleanup:
                await self.sound.cleanup
        if data.get("fadeComplete") and self.sound and self.sound.task:
            await self.sound.task
            await asyncio.sleep(0.05)
        if data.get("confirmSpeakersOff"):
            self.controller.power.report(
                "stagebox/power/speakers/state",
                {
                    "actual": False,
                    "session": "test",
                    "sequence": 2,
                    "request": (
                        self.controller.power.states["speakers"].reply.id
                        if self.controller.power.states["speakers"].reply
                        else None
                    ),
                },
            )
            self.controller.tick()
        if data.get("tick"):
            self.controller.tick()
            self.sound.tick()
            if self.sound.restore_task:
                await self.sound.restore_task
        if data.get("countdownTick") and service.deadline:
            service.deadline -= 1
        if data.get("route"):
            await self.route()
        if data.get("fail"):
            self.backend.fail = True
        if data.get("reconnect"):
            self.backend.items = [replace(d, connected=True) if d.path == phone.path else d for d in self.backend.items]
            await service.refresh()
        if data.get("mute"):
            self.output.muted = True
        self.controller.changed()
        return {
            "playing": self.backend.playing,
            "devices": [d.path for d in self.backend.items if d.connected],
            "remembered": [d.path for d in self.backend.items if d.paired],
            "bluetooth": service.snapshot(),
        }
