import asyncio
from dataclasses import replace

import pytest
from dbus_fast import Message, MessageType

from stagebox.bluetooth import BluetoothService, Device
from stagebox.bluez import AGENT, BlueZ

PHONE = Device("/org/bluez/hci0/dev_AA", "Phone", "AA:00:00:00:00:01", True, True)


class Bus:
    def __init__(self):
        self.sent = []
        self.calls = []
        self.sender = ":1.42"

    async def send(self, message):
        self.sent.append(message)

    async def call(self, message):
        self.calls.append(message)
        message.serial = len(self.calls)
        reply = Message.new_method_return(message)
        reply.sender = self.sender
        return reply


def request(member, body, signature, sender=":1.42"):
    return Message(
        path=AGENT, interface="org.bluez.Agent1", member=member, body=body, signature=signature, sender=sender, serial=1
    )


def test_agent_rejects_foreign_sender_and_non_audio_service():
    from test_bluetooth import Backend

    async def exercise():
        service = BluetoothService(lambda: None)
        service.device = PHONE
        service.backend = Backend()
        service.backend.items = [PHONE]
        backend = BlueZ(service, "hci0", "Stagebox")
        bus = Bus()
        backend.bus = bus
        backend.owner = ":1.42"
        assert not backend.handle(request("RequestConfirmation", [PHONE.path, 123456], "ou", ":1.99"))

        async def devices():
            return [PHONE]

        backend.devices = devices

        await backend.respond(
            request("AuthorizeService", [PHONE.path, "00001124-0000-1000-8000-00805f9b34fb"], "os"),
            backend.service.pairing_id,
        )
        assert bus.sent[-1].message_type == MessageType.ERROR
        await backend.respond(
            request("AuthorizeService", [PHONE.path, "0000110a-0000-1000-8000-00805f9b34fb"], "os"),
            backend.service.pairing_id,
        )
        assert bus.sent[-1].message_type == MessageType.METHOD_RETURN
        # A newly bonded candidate may negotiate profiles before the receiver poll.
        service.device = None
        service.authorize(PHONE, None)

        await backend.respond(
            request("AuthorizeService", [PHONE.path, "0000110a-0000-1000-8000-00805f9b34fb"], "os"),
            backend.service.pairing_id,
        )
        assert bus.sent[-1].message_type == MessageType.METHOD_RETURN

    asyncio.run(exercise())


def test_bluez_a2dp_listener_authorizes_advanced_audio_distribution_and_blocks_it_during_shutdown(caplog):
    async def exercise():
        service = BluetoothService(lambda: None)
        service.device = PHONE
        agent = BlueZ(service, "hci0", service.name)
        agent.bus = Bus()

        async def devices():
            return [PHONE]

        agent.devices = devices
        # BlueZ profiles/audio/a2dp.c authorizes ADVANCED_AUDIO_UUID (110d),
        # rather than the source/sink UUIDs advertised by each endpoint.
        message = request("AuthorizeService", [PHONE.path, "0000110d-0000-1000-8000-00805f9b34fb"], "os")
        await agent.respond(message, None)
        assert agent.bus.sent[-1].message_type == MessageType.METHOD_RETURN
        service.shutdown_requested = service.busy = True
        async with service.lock:
            await asyncio.wait_for(agent.respond(message, None), 0.2)
        assert agent.bus.sent[-1].message_type == MessageType.ERROR

    asyncio.run(exercise())
    assert "AuthorizeService 0000110d-0000-1000-8000-00805f9b34fb" in caplog.text


@pytest.mark.parametrize("new_pairing", [False, True])
@pytest.mark.parametrize("connected", [False, True])
def test_media_profiles_can_connect_before_the_receiver_observes_a_connected_phone(new_pairing, connected):
    from test_bluetooth import OTHER, Backend, ready

    from stagebox.bluez import AUDIO_SERVICES

    async def exercise():
        service, radio = await ready() if new_pairing else (BluetoothService(lambda: None), Backend())
        service.backend = radio
        phone = replace(PHONE, connected=connected)
        other = replace(OTHER, paired=True)
        radio.items = [phone, other]
        if new_pairing:
            service.authorize(replace(phone, paired=False), service.pairing_id)
        agent = BlueZ(service, "hci0", service.name)
        agent.bus = Bus()
        agent.devices = radio.devices
        # A bonded service request may arrive after its pairing window has closed.
        for profile in sorted(AUDIO_SERVICES):
            await agent.respond(request("AuthorizeService", [phone.path, profile], "os"), "completed-window")
            assert agent.bus.sent[-1].message_type == MessageType.METHOD_RETURN
            assert (service.device or service.candidate).path == phone.path
            await agent.respond(request("AuthorizeService", [other.path, profile], "os"), service.pairing_id)
            assert agent.bus.sent[-1].message_type == MessageType.ERROR
        if not connected:
            assert service.device is None  # Authorization alone does not claim a live connection.
        radio.items = [replace(phone, connected=True), other]
        await service.refresh()
        assert service.device.path == phone.path
        assert service.deadline is None and not service.audio_ready
        assert radio.events == []
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("blocked", ["power", "busy", "shutdown", "unpaired"])
def test_profile_authorization_cannot_reserve_an_unavailable_receiver(blocked):
    from stagebox.bluez import AUDIO_SERVICES

    async def exercise():
        service = BluetoothService(lambda: None, can_connect=lambda: blocked != "power")
        service.busy = blocked == "busy"
        service.shutdown_requested = blocked == "shutdown"
        phone = replace(PHONE, connected=False, paired=blocked != "unpaired")
        agent = BlueZ(service, "hci0", service.name)
        agent.bus = Bus()

        async def devices():
            return [phone]

        agent.devices = devices
        for profile in AUDIO_SERVICES:
            await agent.respond(request("AuthorizeService", [phone.path, profile], "os"), service.pairing_id)
            assert agent.bus.sent[-1].message_type == MessageType.ERROR
            assert service.candidate is None and service.device is None

    asyncio.run(exercise())


def test_default_agent_cannot_pair_an_uninvited_phone():
    async def exercise():
        service = BluetoothService(lambda: None)
        backend = BlueZ(service, "hci0", "Stagebox")
        backend.bus = Bus()

        async def devices():
            return [replace(PHONE, paired=False)]

        backend.devices = devices
        await backend.respond(request("RequestConfirmation", [PHONE.path, 123456], "ou"), backend.service.pairing_id)
        assert backend.bus.sent[-1].error_name == "org.bluez.Error.Rejected"
        assert service.candidate is None

    asyncio.run(exercise())


def test_call_rejects_a_new_daemon_owner_to_trigger_agent_registration():
    async def exercise():
        backend = BlueZ(BluetoothService(lambda: None), "hci0", "Stagebox")
        backend.bus = Bus()
        backend.owner = ":1.42"
        assert await backend.call("/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects") == []
        backend.bus.sender = ":1.43"
        with pytest.raises(OSError, match="BlueZ.*changed|BlueZ.*restart"):
            await backend.call("/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")
        # The read-only probe has no registered agent and may use any current owner.
        backend.owner = ""
        assert await backend.call("/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects") == []

    asyncio.run(exercise())


def test_agent_automatically_authorizes_only_the_first_phone_in_the_current_window():
    from test_bluetooth import OTHER, ready
    from test_bluetooth import PHONE as unpaired

    async def exercise():
        service, _ = await ready()
        backend = BlueZ(service, "hci0", service.name)
        backend.bus = Bus()

        async def devices():
            return [unpaired, OTHER]

        backend.devices = devices
        await backend.respond(request("RequestAuthorization", [unpaired.path], "o"), backend.service.pairing_id)
        assert backend.bus.sent[-1].message_type == MessageType.METHOD_RETURN
        assert service.candidate.path == unpaired.path
        await backend.respond(request("RequestConfirmation", [OTHER.path, 123456], "ou"), backend.service.pairing_id)
        assert backend.bus.sent[-1].message_type == MessageType.ERROR
        await service.stop()

    asyncio.run(exercise())


def test_delayed_agent_authorization_is_rejected_after_cancel_and_new_window():
    from test_bluetooth import PHONE as unpaired
    from test_bluetooth import ready

    async def exercise():
        service, _ = await ready()
        backend = BlueZ(service, "hci0", service.name)
        backend.bus = Bus()
        started, resume = asyncio.Event(), asyncio.Event()

        async def devices():
            started.set()
            await resume.wait()
            return [unpaired]

        backend.devices = devices
        old = asyncio.create_task(
            backend.respond(request("RequestAuthorization", [unpaired.path], "o"), backend.service.pairing_id)
        )
        await started.wait()
        service.action("bluetoothCancel")
        await asyncio.gather(*service.tasks)
        service.action("bluetoothConnect")
        await asyncio.gather(*service.tasks)
        new_window = service.pairing_id
        resume.set()
        await old
        assert backend.bus.sent[-1].message_type == MessageType.ERROR
        assert service.pairing_id == new_window and service.candidate is None
        await service.stop()

    asyncio.run(exercise())


def test_current_phone_can_use_avrcp_without_authorizing_a_competing_phone():
    from stagebox.bluez import AUDIO_SERVICES

    async def exercise():
        service = BluetoothService(lambda: None)
        service.device = PHONE
        backend = BlueZ(service, "hci0", service.name)
        backend.bus = Bus()

        async def devices():
            return [PHONE]

        backend.devices = devices
        for profile in AUDIO_SERVICES:
            await backend.respond(request("AuthorizeService", [PHONE.path, profile], "os"), backend.service.pairing_id)
            assert backend.bus.sent[-1].message_type == MessageType.METHOD_RETURN
        assert {
            "0000110c-0000-1000-8000-00805f9b34fb",
            "0000110e-0000-1000-8000-00805f9b34fb",
            "0000110f-0000-1000-8000-00805f9b34fb",
        } <= AUDIO_SERVICES

    asyncio.run(exercise())


@pytest.mark.parametrize("problem", ["none", "connections", "trusted", "name"])
def test_read_only_probe_allows_multiple_saved_phones_but_checks_connection_authorization_and_name(
    problem, tmp_path, monkeypatch
):
    from dbus_fast import Variant

    from stagebox.bluez import verify_receiver
    from stagebox.config import BLUETOOTH_NAME

    path = tmp_path / "site.json"
    path.write_text('{"audio":{"runtime_dir":"/run/test-audio","sink":"limited"},"bluetooth":{}}')
    calls = []

    class ProbeBus(Bus):
        def __init__(self, **kwargs):
            super().__init__()

        async def connect(self):
            return self

        def disconnect(self):
            pass

        async def call(self, message):
            calls.append(message.member)
            message.serial = len(calls)
            if message.member == "GetAll":
                return Message.new_method_return(
                    message,
                    "a{sv}",
                    [
                        {
                            "Powered": Variant("b", True),
                            "UUIDs": Variant("as", ["0000110b-0000-1000-8000-00805f9b34fb"]),
                            "Alias": Variant("s", "Wrong name" if problem == "name" else BLUETOOTH_NAME),
                        }
                    ],
                )
            assert message.member == "GetManagedObjects"
            return Message.new_method_return(
                message,
                "a{oa{sa{sv}}}",
                [
                    {
                        "/org/bluez/hci0/dev_" + name: {
                            "org.bluez.Device1": {
                                "Address": Variant("s", name),
                                "Alias": Variant("s", name),
                                "Paired": Variant("b", True),
                                "Connected": Variant("b", problem == "connections"),
                                "Trusted": Variant("b", problem == "trusted"),
                            }
                        }
                        for name in ("AA", "BB")
                    }
                ],
            )

    monkeypatch.setattr("stagebox.bluez.MessageBus", ProbeBus)
    if problem == "none":
        asyncio.run(verify_receiver(str(path)))
    else:
        with pytest.raises(ValueError):
            asyncio.run(verify_receiver(str(path)))
    assert set(calls) <= {"GetAll", "GetManagedObjects"}


def test_shutdown_can_authorize_current_avrcp_without_waiting_for_its_own_lock():
    async def exercise():
        service = BluetoothService(lambda: None, can_connect=lambda: False)
        service.device = PHONE
        service.shutdown_requested = service.busy = True
        backend = BlueZ(service, "hci0", service.name)
        backend.bus = Bus()

        async def devices():
            return [PHONE]

        backend.devices = devices
        async with service.lock:
            await asyncio.wait_for(
                backend.respond(
                    request("AuthorizeService", [PHONE.path, "0000110e-0000-1000-8000-00805f9b34fb"], "os"),
                    backend.service.pairing_id,
                ),
                0.2,
            )
            assert backend.bus.sent[-1].message_type == MessageType.METHOD_RETURN
            await asyncio.wait_for(
                backend.respond(
                    request("AuthorizeService", [PHONE.path, "0000110a-0000-1000-8000-00805f9b34fb"], "os"),
                    backend.service.pairing_id,
                ),
                0.2,
            )
            assert backend.bus.sent[-1].message_type == MessageType.ERROR

    asyncio.run(exercise())


@pytest.mark.parametrize("deferred", [False, True])
@pytest.mark.parametrize("stop_fails", [False, True])
def test_shutdown_authorizes_only_its_playback_control_target_during_stop(deferred, stop_fails):
    from test_bluetooth import OTHER, Backend

    from stagebox.bluez import A2DP_SERVICES, AUDIO_SERVICES

    async def exercise():
        service = BluetoothService(lambda: None, can_connect=lambda: False)
        radio = Backend()
        radio.items = [PHONE, replace(OTHER, paired=True)]
        agent = BlueZ(service, "hci0", service.name)
        agent.bus = Bus()
        agent.devices = radio.devices

        async def authorize(device, profile):
            await asyncio.wait_for(agent.respond(request("AuthorizeService", [device.path, profile], "os"), None), 0.2)
            return agent.bus.sent[-1].message_type

        async def stop_phone(device):
            assert service.lock.locked()
            for profile in AUDIO_SERVICES - A2DP_SERVICES:
                assert await authorize(device, profile) == MessageType.METHOD_RETURN
                assert await authorize(OTHER, profile) == MessageType.ERROR
            for profile in A2DP_SERVICES:
                assert await authorize(device, profile) == MessageType.ERROR
                assert await authorize(OTHER, profile) == MessageType.ERROR
            await Backend.stop_playback(radio, device)
            if stop_fails:
                raise OSError("Phone rejected playback stop")

        radio.stop_playback = stop_phone
        if deferred:
            await service.shutdown_devices()
            assert service.shutdown_requested
            service.backend = radio
            assert service.device is None
            async with service.lock:
                await service.refresh()
        else:
            service.backend, service.device = radio, PHONE
            await service.shutdown_devices()
        assert radio.events == [("stop", PHONE.path), ("disconnect", PHONE.path)]
        assert not service.shutdown_requested and not service.busy
        # Playback-control permission must end with cleanup, even after Stop fails.
        assert await authorize(PHONE, "0000110e-0000-1000-8000-00805f9b34fb") == MessageType.ERROR
        await service.stop()

    asyncio.run(exercise())


def test_pairing_window_is_captured_at_message_arrival_before_the_response_task_runs():
    from test_bluetooth import PHONE as unpaired
    from test_bluetooth import ready

    async def exercise():
        service, _ = await ready()
        backend = BlueZ(service, "hci0", service.name)
        backend.bus = Bus()
        backend.owner = ":1.42"

        async def devices():
            return [unpaired]

        backend.devices = devices
        assert backend.handle(request("RequestAuthorization", [unpaired.path], "o"))
        # A later window can start before the queued coroutine gets its first turn.
        service.pairing_id = "replacement-window"
        await asyncio.gather(*backend.tasks)
        assert backend.bus.sent[-1].message_type == MessageType.ERROR
        assert service.candidate is None and service.pairing_id == "replacement-window"
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("member", ["Cancel", "Release"])
def test_phone_cancellation_closes_current_window_and_clears_connecting_feedback(member):
    from test_bluetooth import PHONE as unpaired
    from test_bluetooth import ready

    async def exercise():
        service, radio = await ready()
        service.authorize(unpaired, service.pairing_id)
        radio.items = [replace(unpaired, connected=True)]
        backend = BlueZ(service, "hci0", service.name)
        backend.bus = Bus()
        await backend.respond(request(member, [], ""), service.pairing_id)
        assert service.deadline is None and service.candidate is None
        assert radio.windows[-1] is False and unpaired.path in radio.removed
        assert "cancelled" in service.message
        assert service.snapshot()["notice"] == service.message
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "member, signature, extra", [("RequestAuthorization", "o", []), ("RequestConfirmation", "ou", [1])]
)
def test_saved_phone_can_replace_its_bond_only_in_the_current_pairing_window(member, signature, extra):
    from test_bluetooth import ready

    async def exercise():
        service, radio = await ready()
        phone = replace(PHONE, connected=False)
        radio.items = [phone]
        agent = BlueZ(service, "hci0", service.name)
        agent.bus = Bus()
        agent.devices = radio.devices
        pairing = request(member, [phone.path, *extra], signature)
        window = service.pairing_id

        await agent.respond(pairing, "expired-window")
        assert agent.bus.sent[-1].error_name == "org.bluez.Error.Rejected"
        radio.items = [replace(phone, connected=True)]
        await service.refresh()
        assert service.pairing_id == window
        assert service.device is None
        assert radio.events == []
        await agent.respond(pairing, window)
        assert agent.bus.sent[-1].message_type == MessageType.METHOD_RETURN
        assert service.candidate == replace(phone, connected=True)

        await service.refresh()
        assert service.device is None and service.pairing_id == window
        await service.close_pairing()
        await agent.respond(pairing, None)
        assert agent.bus.sent[-1].error_name == "org.bluez.Error.Rejected"
        assert radio.items == [phone]
        assert radio.events == [("disconnect", phone.path)]

        audio = request("AuthorizeService", [phone.path, "0000110d-0000-1000-8000-00805f9b34fb"], "os")
        await agent.respond(audio, None)
        assert agent.bus.sent[-1].message_type == MessageType.METHOD_RETURN
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("arrival", ["queued", "lookup", "before-cancel"])
def test_audio_request_must_follow_latest_bond_decision(arrival):
    from test_bluetooth import ready

    async def exercise():
        service, radio = await ready()
        radio.items = [PHONE]
        agent = BlueZ(service, "hci0", service.name)
        agent.bus = Bus()
        agent.owner = ":1.42"
        started, resume = asyncio.Event(), asyncio.Event()

        async def lookup():
            started.set()
            await resume.wait()
            return [PHONE]

        agent.devices = lookup
        audio = request("AuthorizeService", [PHONE.path, "0000110d-0000-1000-8000-00805f9b34fb"], "os")
        if arrival == "before-cancel":
            service.authorize_pairing(PHONE, service.pairing_id)
        assert agent.handle(audio)
        if arrival != "queued":
            await started.wait()
        if arrival == "before-cancel":
            await service.close_pairing()
        else:
            service.authorize_pairing(PHONE, service.pairing_id)
        resume.set()
        await asyncio.gather(*agent.tasks)
        assert agent.bus.sent[-1].message_type == MessageType.ERROR
        await service.refresh()
        assert service.device is None
        assert service.snapshot()["pairing"] == (arrival != "before-cancel")

        await agent.respond(audio, service.pairing_id)
        assert agent.bus.sent[-1].message_type == MessageType.METHOD_RETURN
        radio.items = [PHONE]
        await service.refresh()
        assert service.device == PHONE
        await service.stop()

    asyncio.run(exercise())
