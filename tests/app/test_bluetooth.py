import asyncio
import time
from dataclasses import replace

import pytest
from test_web import application

from stagebox.bluetooth import BluetoothService, Device
from stagebox.config import BluetoothConfig, SiteConfig

PHONE = Device("/org/bluez/hci0/dev_AA", "Alice’s phone", "AA:00:00:00:00:01", False, False)
OTHER = Device("/org/bluez/hci0/dev_BB", "Bob’s phone", "BB:00:00:00:00:02", False, False)


class Backend:
    def __init__(self):
        self.items = []
        self.windows = []
        self.removed = []
        self.fail = False
        self.events = []

    async def devices(self):
        return self.items[:]

    async def pairing(self, enabled):
        if self.fail:
            raise OSError("radio unavailable")
        self.windows.append(enabled)

    async def remove(self, device):
        self.events.append(("remove", device.path))
        self.removed.append(device.path)
        self.items = [d for d in self.items if d.path != device.path]

    async def disconnect(self, device):
        self.events.append(("disconnect", device.path))
        self.items = [replace(d, connected=False) if d.path == device.path else d for d in self.items]

    async def untrust(self, device):
        self.events.append(("untrust", device.path))
        device.trusted = False

    async def stop_playback(self, device):
        self.events.append(("stop", device.path))


async def ready():
    service = BluetoothService(lambda: None)
    backend = Backend()
    service.backend = backend
    assert service.action("bluetoothConnect")
    assert not service.action("bluetoothConnect")
    await asyncio.gather(*service.tasks)
    assert service.snapshot()["pairing"]
    return service, backend


def test_first_phone_pairs_without_a_pin_and_saved_bonds_are_retained():
    async def exercise():
        service, backend = await ready()
        assert service.name == "Stagebox"
        service.authorize(PHONE, service.pairing_id)
        assert service.candidate == PHONE
        assert "Connecting to" in service.message
        with pytest.raises(PermissionError):
            service.authorize(OTHER, service.pairing_id)
        backend.items = [replace(PHONE, paired=True, connected=True)]
        await service.refresh()
        assert service.device.name == PHONE.name
        assert not service.snapshot()["pairing"]
        assert backend.windows[-1] is False
        assert not service.action("bluetoothConnect")
        assert service.action("bluetoothDisconnect")
        await asyncio.gather(*service.tasks)
        assert service.device is None
        assert backend.items == [replace(PHONE, paired=True)]
        assert backend.removed == []
        assert service.action("bluetoothConnect")
        await asyncio.gather(*service.tasks)
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("cancel", [True, False])
def test_cancellation_and_timeout_close_radio_and_remove_only_unpaired_candidates(cancel):
    async def exercise():
        service, backend = await ready()
        backend.items = [replace(PHONE, connected=True), replace(OTHER, paired=True)]
        service.authorize(PHONE, service.pairing_id)
        if cancel:
            assert service.action("bluetoothCancel")
            await asyncio.gather(*service.tasks)
        else:
            service.deadline = time.monotonic() - 1
            await service.refresh()
            assert "timed out" in service.message
        assert service.deadline is None and service.candidate is None
        assert backend.windows[-1] is False
        assert backend.removed == [PHONE.path]
        assert backend.items == [replace(OTHER, paired=True)]
        with pytest.raises(PermissionError):
            service.authorize(PHONE, service.pairing_id)
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("closing", ["cancel", "timeout", "stop"])
@pytest.mark.parametrize("bonded", [False, True, None])
def test_closing_pairing_uses_current_bond_state_after_radio_reply(closing, bonded):
    async def exercise():
        service, backend = await ready()
        backend.items = [replace(PHONE, connected=True)]
        service.authorize(PHONE, service.pairing_id)
        pairing = backend.pairing

        async def close_radio(enabled):
            await pairing(enabled)
            # Bonding and disconnection can finish while the radio reply is pending,
            # before refresh has replaced the candidate's pre-bond snapshot.
            backend.items = [] if bonded is None else [replace(PHONE, paired=bonded)]

        backend.pairing = close_radio
        if closing == "cancel":
            assert service.action("bluetoothCancel")
            await asyncio.gather(*service.tasks)
        elif closing == "timeout":
            service.deadline = time.monotonic() - 1
            await service.refresh()
        else:
            await service.stop()
        assert service.deadline is None and service.candidate is None
        assert backend.windows[-1] is False
        assert backend.removed == ([PHONE.path] if bonded is False else [])
        assert backend.items == ([replace(PHONE, paired=True)] if bonded else [])
        backend.pairing = pairing
        await service.stop()

    asyncio.run(exercise())


def test_saved_phones_reconnect_but_cannot_take_over_an_active_phone():
    async def exercise():
        service = BluetoothService(lambda: None)
        backend = Backend()
        service.backend = backend
        backend.items = [replace(PHONE, paired=True), replace(OTHER, paired=True, connected=True)]
        await service.refresh()
        assert service.device.path == OTHER.path
        assert backend.removed == []
        assert service.remembered == 2
        with pytest.raises(PermissionError):
            service.authorize(replace(PHONE, paired=True), None)
        backend.items = [replace(PHONE, paired=True, connected=True), replace(OTHER, paired=True, connected=True)]
        await service.refresh()
        assert service.device.path == OTHER.path
        assert backend.items[0].paired and not backend.items[0].connected
        backend.items = [replace(PHONE, paired=True, connected=True), replace(OTHER, paired=True)]
        await service.refresh()
        assert service.device.path == PHONE.path
        assert service.remembered == 2
        assert not backend.removed
        await service.stop()

    asyncio.run(exercise())


def test_muted_output_rejects_reconnections_without_deleting_bonds():
    async def exercise():
        allowed = False
        service = BluetoothService(lambda: None, can_connect=lambda: allowed)
        backend = Backend()
        service.backend = backend
        backend.items = [replace(PHONE, paired=True, connected=True)]
        with pytest.raises(PermissionError):
            service.authorize(backend.items[0], None)
        assert not service.action("bluetoothConnect")
        await service.refresh()
        assert service.device is None and not backend.items[0].connected
        assert backend.items[0].paired and not backend.removed
        allowed = True
        service.authorize(backend.items[0], None)
        backend.items = [replace(PHONE, paired=True, connected=True)]
        await service.refresh()
        assert service.device.path == PHONE.path
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("readiness_lost_during", ["closing", "opening"])
def test_connect_rechecks_readiness_around_pairing_radio_requests(readiness_lost_during):
    async def exercise():
        allowed = True
        service = BluetoothService(lambda: None, can_connect=lambda: allowed)
        backend = Backend()
        service.backend = backend
        entered, release = asyncio.Event(), asyncio.Event()
        pairing = backend.pairing

        async def delayed_pairing(enabled):
            if enabled is (readiness_lost_during == "opening"):
                entered.set()
                await release.wait()
            await pairing(enabled)

        backend.pairing = delayed_pairing
        assert service.action("bluetoothConnect")
        task = next(iter(service.tasks))
        await entered.wait()
        allowed = False
        release.set()
        await task

        assert service.deadline is None and service.pairing_id is None
        assert backend.windows == ([False] if readiness_lost_during == "closing" else [False, True, False])
        assert "unavailable" in service.message.lower()
        await service.stop()

    asyncio.run(exercise())


def test_refresh_does_not_overwrite_audio_status_until_connection_changes():
    async def exercise():
        service = BluetoothService(lambda: None)
        backend = Backend()
        service.backend = backend
        backend.items = [replace(PHONE, paired=True, connected=True)]

        await service.refresh()
        service.audio_ready = True
        service.message = "Connected. Ready to play audio."
        await service.refresh()

        assert service.audio_ready
        assert service.message == "Connected. Ready to play audio."

        backend.items = [replace(PHONE, paired=True, connected=False)]
        await service.refresh()
        assert not service.audio_ready
        assert service.device is None
        assert service.message == "Device disconnected. Saved phones can reconnect."
        await service.stop()

    asyncio.run(exercise())


def test_unchanged_playback_polls_do_not_rewrite_radio_or_publish_state():
    async def exercise():
        changes = []
        service = BluetoothService(lambda: changes.append(service.snapshot()))
        backend = Backend()
        service.backend = backend
        backend.items = [replace(PHONE, paired=True, connected=True, trusted=True)]
        await service.refresh()
        assert backend.events == [("untrust", PHONE.path)]
        assert backend.windows == [False]
        assert len(changes) == 1
        backend.events.clear()
        backend.windows.clear()
        changes.clear()
        for _ in range(120):
            await service.refresh()
        assert backend.events == []
        assert backend.windows == []
        assert changes == []
        # Unexpected extra devices must still be removed promptly during steady playback.
        backend.items.append(replace(OTHER, paired=True, connected=True))
        await service.refresh()
        assert backend.removed == []
        assert not backend.items[-1].connected
        await service.stop()
        # Re-registration must reapply the trust and pairing guard to the existing bond.
        service.backend = backend
        await service.refresh()
        assert not backend.items[0].trusted
        assert backend.windows[-1] is False
        await service.stop()

    asyncio.run(exercise())


def test_adapter_failure_is_visible_and_shutdown_clears_stale_backend():
    async def exercise():
        service, backend = await ready()
        backend.fail = True
        assert service.action("bluetoothCancel")
        await asyncio.gather(*service.tasks)
        assert "failed" in service.message and not service.busy
        with pytest.raises(OSError):
            await service.stop()
        assert service.backend is None

    asyncio.run(exercise())


def test_shutdown_remains_pending_until_backend_is_available():
    async def exercise():
        service = BluetoothService(lambda: None)
        await service.shutdown_devices()
        assert service.shutdown_requested

    asyncio.run(exercise())


def test_bluetooth_requires_limited_audio_and_http_actions_obey_blank_and_origin():
    with pytest.raises(ValueError):
        SiteConfig(bluetooth=BluetoothConfig())
    controller, client, _, _ = application()
    assert not client.post("/api/actions", json={"action": "bluetoothConnect"}).json()["accepted"]
    assert (
        client.post(
            "/api/actions", json={"action": "bluetoothConnect"}, headers={"Origin": "https://foreign.test"}
        ).status_code
        == 403
    )
    client.post("/stagebox/blank/on")
    assert not client.post("/api/actions", json={"action": "bluetoothConnect"}).json()["accepted"]
    assert controller.bluetooth.device is None


def test_unpaired_connection_survives_poll_until_first_phone_is_reserved():
    async def exercise():
        service, backend = await ready()
        backend.items = [replace(PHONE, connected=True), replace(OTHER, connected=True)]
        await service.refresh()
        assert backend.removed == []
        service.authorize(PHONE, service.pairing_id)
        await service.refresh()
        assert backend.removed == [OTHER.path]
        assert service.candidate == PHONE
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("expired", [False, True])
def test_unpaired_connection_is_removed_outside_the_pairing_window(expired):
    async def exercise():
        service, backend = await ready()
        service.deadline = time.monotonic() - 1 if expired else None
        backend.items = [replace(PHONE, connected=True)]
        await service.refresh()
        assert backend.removed == [PHONE.path]
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("pairing_expired", [False, True])
def test_shutdown_during_device_poll_stops_playback_before_removing_devices(pairing_expired):
    async def exercise():
        service, backend = await ready()
        phone = replace(PHONE, paired=not pairing_expired, connected=True)
        if pairing_expired:
            service.authorize(PHONE, service.pairing_id)
            service.deadline = time.monotonic() - 1
        else:
            service.device = phone
        backend.items = [phone]
        polling, resume = asyncio.Event(), asyncio.Event()

        async def devices():
            polling.set()
            await resume.wait()
            return backend.items[:]

        backend.devices = devices

        async def poll():
            async with service.lock:
                await service.refresh()

        poll_task = asyncio.create_task(poll())
        await polling.wait()
        shutdown = asyncio.create_task(service.shutdown_devices())
        await asyncio.sleep(0)
        assert service.shutdown_requested
        resume.set()
        await asyncio.gather(poll_task, shutdown)
        assert backend.events == [("stop", PHONE.path), ("remove" if pairing_expired else "disconnect", PHONE.path)]
        assert backend.items == ([] if pairing_expired else [replace(PHONE, paired=True)])
        assert service.device is None
        assert not service.shutdown_requested and not service.busy
        await service.stop()

    asyncio.run(exercise())


def test_deferred_shutdown_stops_playback_when_backend_recovers():
    async def exercise():
        service = BluetoothService(lambda: None)
        await service.shutdown_devices()
        backend = Backend()
        backend.items = [replace(PHONE, paired=True, connected=True)]
        service.backend = backend
        async with service.lock:
            await service.refresh()
        assert backend.events == [("stop", PHONE.path), ("disconnect", PHONE.path)]
        assert service.device is None and not service.shutdown_requested
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("backend_fails", [False, True])
def test_shutdown_waiting_for_receiver_teardown_defers_cleanup_until_recovery(backend_fails):
    async def exercise():
        service, backend = await ready()
        backend.items = [replace(PHONE, paired=True, connected=True)]
        closing, resume = asyncio.Event(), asyncio.Event()
        pairing = backend.pairing

        async def close_radio(enabled):
            closing.set()
            await resume.wait()
            if backend_fails:
                raise OSError("radio unavailable")
            await pairing(enabled)

        backend.pairing = close_radio
        teardown = asyncio.create_task(service.stop())
        await closing.wait()
        shutdown = asyncio.create_task(service.shutdown_devices())
        await asyncio.sleep(0)
        assert service.shutdown_requested and service.backend is backend
        resume.set()
        result = await asyncio.gather(teardown, return_exceptions=True)
        assert isinstance(result[0], OSError) if backend_fails else result == [None]
        await shutdown
        assert service.backend is None and service.shutdown_requested
        recovered = Backend()
        recovered.items = backend.items[:]
        service.backend = recovered
        async with service.lock:
            await service.refresh()
        assert recovered.events == [("stop", PHONE.path), ("disconnect", PHONE.path)]
        assert recovered.items == [replace(PHONE, paired=True)]
        assert not service.shutdown_requested and not service.busy
        await service.stop()

    asyncio.run(exercise())


def test_shutdown_stops_an_in_progress_pairing_candidate_before_removal():
    async def exercise():
        service, backend = await ready()
        backend.items = [replace(PHONE, connected=True)]
        service.authorize(PHONE, service.pairing_id)
        await service.shutdown_devices()
        assert backend.events == [("stop", PHONE.path), ("remove", PHONE.path)]
        assert service.candidate is None
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("bonding_during", ["close_pairing", "stop_playback"])
@pytest.mark.parametrize("from_refresh", [False, True])
def test_shutdown_retains_bonds_completed_during_cleanup(bonding_during, from_refresh):
    async def exercise():
        service, backend = await ready()
        backend.items = [replace(PHONE, connected=True)]
        service.authorize(PHONE, service.pairing_id)
        reached, resume = asyncio.Event(), asyncio.Event()
        pairing, stop_playback = backend.pairing, backend.stop_playback

        async def wait_for_bonding():
            reached.set()
            await resume.wait()

        async def close_radio(enabled):
            await pairing(enabled)
            if not enabled and bonding_during == "close_pairing":
                await wait_for_bonding()

        async def stop_phone(device):
            await stop_playback(device)
            if bonding_during == "stop_playback":
                await wait_for_bonding()

        backend.pairing, backend.stop_playback = close_radio, stop_phone

        async def cleanup():
            if from_refresh:
                service.shutdown_requested = True
                async with service.lock:
                    await service.refresh()
            else:
                await service.shutdown_devices()

        task = asyncio.create_task(cleanup())
        await reached.wait()
        backend.items = [replace(PHONE, paired=True, connected=True)]
        resume.set()
        await task
        assert backend.events == [("stop", PHONE.path), ("disconnect", PHONE.path)]
        assert backend.items == [replace(PHONE, paired=True)]
        assert service.remembered == 1 and not service.shutdown_requested
        assert service.device is None and not service.busy
        await service.stop()

    asyncio.run(exercise())


def test_failed_playback_stop_still_disconnects_the_phone_and_cleanup_failure_retries():
    async def exercise():
        service = BluetoothService(lambda: None)
        backend = Backend()
        service.backend = backend
        backend.items = [replace(PHONE, paired=True, connected=True), replace(OTHER, paired=True, connected=True)]
        original_disconnect = backend.disconnect

        async def stop_playback(device):
            backend.events.append(("stop", device.path))
            raise OSError("Phone does not support playback control")

        async def disconnect(device):
            if device.path == PHONE.path:
                raise OSError("Device temporarily unavailable")
            await original_disconnect(device)

        backend.stop_playback, backend.disconnect = stop_playback, disconnect
        await service.shutdown_devices()
        assert service.shutdown_requested and not service.busy
        assert [d.path for d in backend.items if d.connected] == [PHONE.path]
        assert ("disconnect", OTHER.path) in backend.events
        backend.disconnect = original_disconnect
        async with service.lock:
            await service.refresh()
        assert not service.shutdown_requested and not any(d.connected for d in backend.items)
        assert backend.events[-2:] == [("stop", PHONE.path), ("disconnect", PHONE.path)]
        assert "did not accept playback stop" in service.message
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("waiting_on", ["poll", "connect"])
def test_shutdown_cancels_connect_before_it_can_reopen_pairing(waiting_on):
    async def exercise():
        service = BluetoothService(lambda: None)
        backend = Backend()
        service.backend = backend
        entered, resume = asyncio.Event(), asyncio.Event()

        async def devices():
            entered.set()
            await resume.wait()
            return []

        backend.devices = devices

        async def poll():
            async with service.lock:
                await service.refresh()

        poll_task = None
        if waiting_on == "poll":
            poll_task = asyncio.create_task(poll())
            await entered.wait()
        assert service.action("bluetoothConnect")
        actions = tuple(service.tasks)
        if waiting_on == "connect":
            await entered.wait()
        else:
            await asyncio.sleep(0)
        shutdown = asyncio.create_task(service.shutdown_devices())
        await asyncio.sleep(0)
        resume.set()
        await asyncio.wait_for(asyncio.gather(shutdown, *([poll_task] if poll_task else [])), 3)
        assert not service.snapshot()["pairing"]
        assert backend.windows[-1] is False
        assert not service.busy and not service.shutdown_requested
        assert all(task.cancelled() for task in actions)
        # The operator can deliberately open a new window after shutdown completes.
        assert service.action("bluetoothConnect")
        await asyncio.gather(*service.tasks)
        assert service.snapshot()["pairing"]
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("backend_fails", [False, True])
def test_recovery_clears_busy_when_action_is_cancelled_before_starting(backend_fails):
    async def exercise():
        service = BluetoothService(lambda: None)
        backend = Backend()
        service.backend = backend
        assert service.action("bluetoothConnect")
        backend.fail = backend_fails
        if backend_fails:
            with pytest.raises(OSError):
                await service.stop()
        else:
            await service.stop()
        assert not service.busy and service.backend is None
        assert not service.tasks
        service.backend = Backend()
        async with service.lock:
            await service.refresh()
        assert service.action("bluetoothConnect")
        await asyncio.gather(*service.tasks)
        assert service.snapshot()["pairing"]
        await service.stop()

    asyncio.run(exercise())


def test_old_pairing_window_cannot_authorize_a_replacement_attempt():
    async def exercise():
        service, backend = await ready()
        old_window = service.pairing_id
        service.authorize(PHONE, old_window)
        assert service.action("bluetoothCancel")
        await asyncio.gather(*service.tasks)
        assert service.action("bluetoothConnect")
        await asyncio.gather(*service.tasks)
        with pytest.raises(PermissionError):
            service.authorize(PHONE, old_window)
        service.authorize(OTHER, service.pairing_id)
        assert service.candidate == OTHER
        assert backend.windows[-1] is True
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("muted", [False, True])
def test_forget_all_removes_connected_and_idle_saved_devices_and_pairing_candidate(muted):
    async def exercise():
        service, backend = await ready()
        service.can_connect = lambda: not muted
        backend.items = [replace(PHONE, paired=True, connected=True), replace(OTHER, paired=True)]
        assert service.action("bluetoothForgetAll")
        await asyncio.gather(*service.tasks)
        assert set(backend.removed) == {PHONE.path, OTHER.path}
        assert not backend.items
        assert service.device is None and service.remembered == 0
        assert service.deadline is None
        assert "forgotten" in service.message
        await service.stop()

    asyncio.run(exercise())


def test_forget_all_requires_an_authorized_maintenance_page():
    from stagebox.maintenance import MaintenanceSession

    controller, _, _, _ = application()
    actions = []
    controller.bluetooth.action = lambda action: actions.append(action) or True
    session = MaintenanceSession(controller.clock)
    assert not controller.action(session, {"action": "bluetoothForgetAll"})
    session.page = "Maintenance"
    assert not controller.action(session, {"action": "bluetoothForgetAll"})
    session.authorized = True
    session.page = "Sound"
    assert not controller.action(session, {"action": "bluetoothForgetAll"})
    session.page = "Maintenance"
    assert controller.action(session, {"action": "bluetoothForgetAll"})
    assert actions == ["bluetoothForgetAll"]


@pytest.mark.parametrize("pairing", [False, True])
def test_failed_saved_phone_connection_cannot_reserve_receiver_indefinitely(pairing):
    async def exercise():
        service, backend = await ready() if pairing else (BluetoothService(lambda: None), Backend())
        service.backend = backend
        backend.items = [replace(PHONE, paired=True), replace(OTHER, paired=True)]
        service.authorize(backend.items[0], service.pairing_id)
        service.reservation.expires = time.monotonic() - 1
        await service.refresh()
        service.authorize(backend.items[1], service.pairing_id)
        assert service.candidate.path == OTHER.path
        await service.stop()

    asyncio.run(exercise())


def test_cancel_waiting_for_poll_does_not_disconnect_a_reconnected_phone():
    async def exercise():
        service, backend = await ready()
        phone = replace(PHONE, paired=True, connected=True)
        service.authorize(phone, service.pairing_id)
        backend.items = [phone]
        async with service.lock:
            assert service.action("bluetoothCancel")
            await service.refresh()
        await asyncio.gather(*service.tasks)
        assert not service.action("bluetoothCancel")
        assert service.device == phone
        assert backend.events == []
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("when", ["before", "queued", "opening"])
def test_saved_phone_can_authorize_audio_while_connect_prepares_the_radio(when):
    async def exercise():
        service = BluetoothService(lambda: None)
        backend = Backend()
        service.backend = backend
        phone = replace(PHONE, paired=True)
        backend.items = [phone]
        pairing = backend.pairing

        async def open_radio(enabled):
            await pairing(enabled)
            if enabled:
                with pytest.raises(PermissionError):
                    service.authorize(OTHER, None)
                service.authorize(phone, None)
                with pytest.raises(PermissionError):
                    service.authorize(replace(OTHER, paired=True), None)

        backend.pairing = open_radio
        if when == "before":
            service.authorize(phone, None)
        assert service.action("bluetoothConnect")
        if when == "queued":
            service.authorize(phone, None)
        reservation = service.reservation
        await asyncio.gather(*service.tasks)
        backend.items = [replace(phone, connected=True)]
        if when != "opening":
            assert service.reservation is reservation
        # A successful connection takes precedence over an expired reservation.
        service.reservation.expires = time.monotonic() - 1
        await service.refresh()
        assert service.device == backend.items[0]
        assert service.deadline is None
        assert backend.events == []
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("end", ["cancel", "timeout", "audio", "outage"])
def test_replacement_requires_fresh_audio_authorization(end):
    async def exercise():
        service, backend = await ready()
        phone = replace(PHONE, paired=True, connected=True)
        backend.items = [phone]
        service.authorize_pairing(phone, service.pairing_id)
        await service.refresh()
        assert service.device is None and service.deadline is not None
        if end == "audio":
            service.authorize(phone, service.pairing_id)
            await service.refresh()
            assert service.device == phone and service.deadline is None
            assert backend.events == []
        else:
            if end == "outage":
                service.can_play = lambda: True
                service.can_connect = lambda: False
            elif end == "timeout":
                service.deadline = time.monotonic() - 1
            else:
                assert service.action("bluetoothCancel")
                await asyncio.gather(*service.tasks)
            await service.refresh()
            assert service.device is None
            assert backend.events == [("disconnect", phone.path)]
            assert backend.items == [replace(phone, connected=False)]
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("timeout", [False, True])
@pytest.mark.parametrize("authorized", [False, True])
def test_closing_window_only_keeps_authorized_saved_links(timeout, authorized):
    async def exercise():
        service, backend = await ready()
        phone = replace(PHONE, paired=True, connected=True)
        backend.items = [phone]
        await service.refresh()
        assert service.device is None
        if authorized:
            service.authorize(phone, service.pairing_id)
        if timeout:
            service.deadline = time.monotonic() - 1
        else:
            assert service.action("bluetoothCancel")
            await asyncio.gather(*service.tasks)
        await service.refresh()
        assert service.device == (phone if authorized else None)
        assert backend.events == ([] if authorized else [("disconnect", phone.path)])
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("replacement", [False, True])
@pytest.mark.parametrize("response", ["error", "still-connected"])
def test_cancel_retries_failed_disconnect_before_selecting_saved_phone(replacement, response):
    async def exercise():
        service, backend = await ready()
        phone = replace(PHONE, paired=True, connected=True)
        backend.items = [phone]
        if replacement:
            service.authorize_pairing(phone, service.pairing_id)
        disconnect = backend.disconnect

        async def fail_once(device):
            backend.disconnect = disconnect
            if response == "error":
                raise OSError("busy")
            # BlueZ acknowledged Disconnect but still reports the link as connected.

        backend.disconnect = fail_once
        assert service.action("bluetoothCancel")
        await asyncio.gather(*service.tasks)
        assert not service.can_action("bluetoothConnect")
        other = replace(OTHER, paired=True, connected=True)
        backend.items.append(other)
        await service.refresh()
        assert backend.events == [("disconnect", phone.path)]
        assert service.device == other
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("closing", ["cancel", "timeout"])
@pytest.mark.parametrize("initial", ["new-bond", "replacement", "absent-replacement"])
def test_closing_window_rechecks_candidate_during_other_disconnect(closing, initial):
    async def exercise():
        service, backend = await ready()
        other = replace(OTHER, paired=True, connected=True)
        replacement = initial != "new-bond"
        phone = replace(PHONE, paired=replacement, connected=not replacement)
        bonded = replace(PHONE, paired=True, connected=True)
        # For a replacement, the phone can become connected after its turn in the initial scan.
        backend.items = [phone, other] if replacement else [other, phone]
        if initial == "absent-replacement":
            backend.items = [other]
        service.authorize_pairing(phone, service.pairing_id)
        disconnect = backend.disconnect

        async def disconnect_and_finish_bond(device):
            await disconnect(device)
            if device.path == OTHER.path:
                backend.items = [d for d in backend.items if d.path != PHONE.path] + [bonded]

        backend.disconnect = disconnect_and_finish_bond
        if closing == "cancel":
            assert service.action("bluetoothCancel")
            await asyncio.gather(*service.tasks)
        else:
            service.deadline = time.monotonic() - 1
        await service.refresh()
        assert not service.snapshot()["pairing"]
        assert not backend.removed
        assert replace(OTHER, paired=True) in backend.items
        assert replace(PHONE, paired=True, connected=not replacement) in backend.items
        assert service.device == (None if replacement else bonded)
        await service.stop()

    asyncio.run(exercise())


def test_repair_during_other_disconnect_requires_fresh_audio_authorization():
    async def exercise():
        service, backend = await ready()
        phone = replace(PHONE, paired=True, connected=True)
        backend.items = [phone, replace(OTHER, paired=True, connected=True)]
        window = service.pairing_id
        service.authorize(phone, window)
        disconnect = backend.disconnect

        async def disconnect_and_request_repair(device):
            await disconnect(device)
            if device.path == OTHER.path:
                service.authorize_pairing(phone, window)

        backend.disconnect = disconnect_and_request_repair
        await service.refresh()
        assert backend.events == [("disconnect", OTHER.path)]
        assert service.device is None
        assert service.snapshot()["pairing"]
        service.authorize(phone, window)
        await service.refresh()
        assert service.device == phone
        assert not service.snapshot()["pairing"]
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("active_remains", [True, False])
def test_slow_disconnect_of_an_extra_phone_keeps_only_live_playback(active_remains):
    async def exercise():
        service, backend = await ready()
        phone = replace(PHONE, paired=True, connected=True)
        service.authorize(phone, service.pairing_id)
        backend.items = [phone]
        await service.refresh()
        service.audio_ready = True
        backend.items.append(replace(OTHER, paired=True, connected=True))
        disconnect = backend.disconnect

        async def slow_disconnect(device):
            backend.events.append(("pending", device.path))
            if not active_remains:
                # Sound power is no longer confirmed. Existing playback can
                # continue but a new connection is still disallowed.
                service.can_play = lambda: True
                service.can_connect = lambda: False
                backend.items = [d for d in backend.items if d.path != PHONE.path]
            backend.disconnect = disconnect

        backend.disconnect = slow_disconnect
        await service.refresh()
        assert backend.events == [("pending", OTHER.path)]
        if active_remains:
            assert service.device == phone and service.audio_ready
            await service.refresh()
            assert backend.events[-1] == ("disconnect", OTHER.path)
            assert service.device == phone and service.audio_ready
        else:
            assert not service.audio_ready
            assert service.device is None
        await service.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("closing", ["cancel", "timeout"])
def test_late_replacement_needs_fresh_audio_but_other_saved_phones_are_free_to_connect(closing):
    async def exercise():
        service, backend = await ready()
        saved = replace(PHONE, paired=True)
        backend.items = [saved]
        service.authorize_pairing(saved, service.pairing_id)
        if closing == "cancel":
            assert service.action("bluetoothCancel")
            await asyncio.gather(*service.tasks)
        else:
            service.deadline = time.monotonic() - 1
            await service.refresh()

        late = replace(saved, connected=True)
        other = replace(OTHER, paired=True, connected=True)
        backend.items = [late, other]
        await service.refresh()
        assert service.device == other
        assert backend.items == [saved, other]
        backend.items = [late]
        await service.refresh()
        assert service.device is None and backend.items == [saved]
        service.authorize(saved, None)
        backend.items = [late]
        await service.refresh()
        assert service.device == late and not backend.removed
        await service.stop()

    asyncio.run(exercise())
