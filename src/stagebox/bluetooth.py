"""One-device Bluetooth receiver with an operator-opened, bounded pairing window."""

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import asdict
from typing import Literal, Protocol
from uuid import uuid4

from stagebox.bluetooth_policy import BondReplacements, PairingCleanup, RadioChange, Reservation, connection_step
from stagebox.bluetooth_policy import Device as Device
from stagebox.config import BLUETOOTH_NAME

logger = logging.getLogger(__name__)


class _RadioPending(OSError):
    """BlueZ acknowledged a write but has not reported the change yet."""


class BluetoothBackend(Protocol):
    async def devices(self) -> list[Device]: ...
    async def pairing(self, enabled: bool) -> None: ...
    async def remove(self, device: Device) -> None: ...
    async def disconnect(self, device: Device) -> None: ...
    async def untrust(self, device: Device) -> None: ...
    async def stop_playback(self, device: Device) -> None: ...


class BluetoothService:
    def __init__(
        self,
        changed: Callable[[], None],
        timeout: int = 120,
        name: str = BLUETOOTH_NAME,
        *,
        can_connect: Callable[[], bool] = lambda: True,
        can_play: Callable[[], bool] | None = None,
        can_control: Callable[[], bool] = lambda: True,
    ) -> None:
        self.changed = changed
        self.timeout = timeout
        self.name = name
        self.can_connect = can_connect
        self.can_play = can_play or (lambda: self.can_connect())
        self.can_control = can_control
        self.remembered = 0
        self.backend: BluetoothBackend | None = None
        self.device: Device | None = None
        self.stopping_device: Device | None = None
        self.reservation: Reservation | None = None
        self.replacements = BondReplacements()
        self.cleanup: PairingCleanup | None = None
        self.deadline: float | None = None
        self.pairing_id: str | None = None
        self.message = "Bluetooth is not configured."
        # Routing updates the diagnostic message every poll. Operator feedback
        # belongs to the action or pairing attempt that produced it.
        self.notice = ""
        self.audio_failed = False
        self.busy = False
        self.opening_pairing = False
        self.shutdown_requested = False
        self.audio_ready = False
        self.tasks: set[asyncio.Task[None]] = set()
        self.lock = asyncio.Lock()

    @property
    def candidate(self) -> Device | None:
        return self.reservation.device if self.reservation else None

    def snapshot(self) -> dict[str, object]:
        return {
            "available": self.backend is not None,
            "pairing": self.deadline is not None,
            "remaining": max(0, int(self.deadline - time.monotonic())) if self.deadline else 0,
            "device": asdict(self.device) if self.device else None,
            "candidate": asdict(self.candidate) if self.candidate else None,
            "remembered": self.remembered,
            "connectable": self.can_connect(),
            "message": self.message,
            "notice": self.notice or ("Bluetooth audio is unavailable. Please try again." if self.audio_failed else ""),
            "busy": self.busy,
            "audioReady": self.audio_ready,
            "actions": {action: self.can_action(action) for action in self.actions},
        }

    actions = ("bluetoothConnect", "bluetoothDisconnect", "bluetoothCancel", "bluetoothForgetAll")

    def can_action(self, action: str) -> bool:
        if self.backend is None or self.shutdown_requested or not self.can_control():
            return False
        if self.busy or action not in self.actions:
            return False
        if action == "bluetoothCancel":
            return self.deadline is not None
        if action == "bluetoothConnect" and (self.device or self.deadline or self.cleanup):
            return False
        if action == "bluetoothConnect" and not self.can_connect():
            return False
        return True

    def action(self, action: str) -> bool:
        if not self.can_action(action):
            return False
        self.notice = ""
        self.busy = True
        self.opening_pairing = action == "bluetoothConnect"
        self.message = (
            "Preparing pairing…"
            if action == "bluetoothConnect"
            else "Forgetting all devices…"
            if action == "bluetoothForgetAll"
            else "Cancelling pairing…"
            if action == "bluetoothCancel"
            else "Disconnecting device…"
        )
        self.changed()
        task = asyncio.create_task(self._action(action))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return True

    async def _action(self, action: str) -> None:
        assert self.backend is not None
        try:
            async with self.lock:
                # A poll may have completed a saved connection while Cancel waited for the lock.
                if action == "bluetoothCancel":
                    if self.deadline is not None:
                        await self.close_pairing()
                        self.message = "Pairing cancelled."
                    return
                if action == "bluetoothConnect":
                    # Connect is only available with no open window. Reset radio
                    # visibility without dropping a saved phone's reservation.
                    await self.backend.pairing(False)
                    if self.shutdown_requested or not self.can_connect():
                        self.message = "Audio is unavailable. Check sound power and try again."
                        return
                    # Reconcile actual connections before opening a window.
                    await self._update_connection()
                    if self.shutdown_requested or not self.can_connect():
                        self.message = "Audio is unavailable. Check sound power and try again."
                        return
                    if self.device:
                        self.message = "Connected. Waiting for audio."
                        return
                    await self.backend.pairing(True)
                    if self.shutdown_requested or not self.can_connect():
                        await self.close_pairing()
                        self.message = "Audio became unavailable. Check sound power and try again."
                        return
                    self.deadline = time.monotonic() + self.timeout
                    self.pairing_id = str(uuid4())
                    self.message = (
                        f"Pairing mode. Select {self.name} in your device's Bluetooth settings. No PIN is needed."
                    )
                    return
                await self.close_pairing()
                if action == "bluetoothForgetAll":
                    for device in await self.backend.devices():
                        await self.backend.remove(device)
                    self.device = None
                    self.replacements.pending.clear()
                    self.remembered = 0
                    self.audio_ready = False
                    self.message = "All devices disconnected and forgotten."
                elif action == "bluetoothDisconnect":
                    if self.device:
                        logger.info("Bluetooth disconnect requested on dashboard")
                        await self.backend.disconnect(self.device)
                        self.device = None
                    self.audio_ready = False
                    self.message = "Device disconnected. Saved phones can reconnect."
        except (OSError, TimeoutError):
            self.notice = "Bluetooth action failed. Please try again."
            self.message = "Bluetooth action failed. Check the Pi’s Bluetooth radio and try again."
        finally:
            self.opening_pairing = False
            self.busy = False
            self.changed()

    async def cancel_from_agent(self, pairing_id: str | None, *, requires_pin: bool = False) -> None:
        async with self.lock:
            if pairing_id is None or pairing_id != self.pairing_id:
                return
            await self.close_pairing()
            if requires_pin:
                reason = "This device requires a PIN. Use a phone that supports pairing without a PIN."
            else:
                reason = "Pairing cancelled. Tap Connect device to try again."
            self.notice = self.message = reason
            self.changed()

    async def close_pairing(self) -> None:
        self.notice = ""
        if self.deadline is not None and not self.device and not self.shutdown_requested:
            self.cleanup = PairingCleanup(self.reservation)
        if self.reservation and self.reservation.kind == "replace":
            self.replacements.guard(self.reservation.device.path)
        self.deadline = None
        self.pairing_id = None
        self.reservation = None
        if self.backend is None:
            return
        await self.backend.pairing(False)
        if self.cleanup and not self.shutdown_requested:
            await self._reconcile(self.cleanup.next_change)
            if not self.shutdown_requested:
                self.cleanup = None

    async def _reconcile(self, decide: Callable[[list[Device]], RadioChange | Device | None]) -> Device | None:
        """Every radio write invalidates both the device list and the decision.

        Agent callbacks must be able to authorize while we hold the service
        lock waiting for BlueZ. Never carry a selection across that wait.
        """
        assert self.backend is not None
        attempted: set[tuple[str, str]] = set()
        devices = await self.backend.devices()
        # Allow one trust change and one release per device. A stream of
        # late arrivals must not monopolise the service lock.
        budget = 2 * len(devices)
        while not self.shutdown_requested:
            self.remembered = sum(d.paired for d in devices)
            step = decide(devices)
            if not isinstance(step, RadioChange):
                return step
            # A reply need not mean BlueZ has applied the change. Leave
            # ownership intact for retry rather than spinning on the radio.
            key = step.operation, step.device.path
            if key in attempted or len(attempted) >= budget:
                raise _RadioPending("Bluetooth radio change still pending")
            attempted.add(key)
            if step.operation == "untrust":
                await self.backend.untrust(step.device)
            elif step.operation == "disconnect":
                logger.info("Bluetooth saved phone disconnected by receiver")
                await self.backend.disconnect(step.device)
            else:
                await self.backend.remove(step.device)
            devices = await self.backend.devices()
        return None

    def authorize_pairing(self, device: Device, pairing_id: str | None) -> None:
        # A saved phone asking to replace its bond also needs an open window.
        self.authorize(device, pairing_id, pairing=True)

    def authorize(
        self, device: Device, pairing_id: str | None, *, pairing: bool = False, arrival: int | None = None
    ) -> None:
        # A reservation is made before any await: competing phones cannot both pair.
        now = time.monotonic()
        if (pairing or not device.paired) and (
            self.device or self.deadline is None or now >= self.deadline or pairing_id is None
        ):
            raise PermissionError("Pairing is not open")
        if (
            self.shutdown_requested
            or self.cleanup is not None
            # A saved phone may request audio while Connect device is preparing the radio.
            or (self.busy and not (self.opening_pairing and device.paired))
            or not self.can_connect()
            or (self.device and self.device.path != device.path)
            or pairing_id != self.pairing_id
        ):
            raise PermissionError("Receiver is busy or pairing attempt expired")
        if self.candidate and self.candidate.path != device.path:
            raise PermissionError("Only one device may connect")
        if self.device and self.device.path == device.path and device.paired:
            return
        kind: Literal["pair", "replace", "audio"] = "audio"
        if not device.paired:
            kind = "pair"
        elif pairing:
            kind = "replace"
            self.replacements.guard(device.path)
        else:
            self.replacements.authorize_audio(device.path, self.replacements.generation if arrival is None else arrival)
        if self.reservation is None or self.reservation.kind != kind:
            self.reservation = Reservation(device, kind, now + 10)
        self.notice = ""
        self.message = f"Connecting to {device.name}…"
        self.changed()

    def _observe_connections(self, devices: list[Device]) -> RadioChange | Device | None:
        if not self.can_play() and any(d.connected or not d.paired for d in devices):
            self.shutdown_requested = True
            return None
        # Retire a lost link immediately, even if a different phone needs
        # several polls to disconnect before we can select a successor.
        if self.device and not any(d.path == self.device.path and d.paired and d.connected for d in devices):
            self.device = None
            logger.info("Bluetooth link lost (audio routed: %s)", self.audio_ready)
            self.audio_ready = False
            self.notice = ""
            self.message = "Device disconnected. Saved phones can reconnect."
        now = time.monotonic()
        if self.deadline is not None and now >= self.deadline:
            return None
        if self.reservation and self.reservation.expired(devices, now):
            self.reservation = None
            self.notice = self.message = "Connection timed out. Please try again."
        return connection_step(
            devices,
            active=self.device,
            reservation=self.reservation,
            pairing=self.deadline is not None,
            accepting=self.can_connect(),
            awaiting_audio=self.replacements.pending,
        )

    async def refresh(self) -> None:
        previous_snapshot = self.snapshot()
        try:
            await self._update_connection()
        except _RadioPending:
            # Retry on the next poll without restarting the receiver or
            # interrupting an active phone because another is slow to leave.
            if self.cleanup:
                self.notice = "Finishing pairing. Please wait…"
        if self.snapshot() != previous_snapshot:
            self.changed()

    async def _update_connection(self) -> None:
        if self.cleanup and not self.shutdown_requested:
            await self.close_pairing()
            self.message = "Pairing closed. Tap Connect device to try again."
        selected = await self._reconcile(self._observe_connections)
        if not self.shutdown_requested and self.deadline is not None and time.monotonic() >= self.deadline:
            await self.close_pairing()
            self.notice = self.message = "Pairing timed out. Tap Connect device to try again."
            selected = await self._reconcile(self._observe_connections)
        if self.shutdown_requested:
            await self._shutdown_devices()
            return
        if selected:
            changed_connection = self.device is None or selected.path != self.device.path
            self.device = selected
            if changed_connection or self.deadline is not None:
                await self.close_pairing()
                if self.shutdown_requested:
                    await self._shutdown_devices()
                    return
            if changed_connection:
                logger.info("Bluetooth phone connected")
                self.audio_ready = False
                self.message = "Connected. Waiting for audio."

    def request_shutdown(self) -> None:
        """Reserve shutdown synchronously, before local playback cleanup can yield."""
        self.shutdown_requested = True
        for task in self.tasks:
            task.cancel()

    async def shutdown_devices(self) -> None:
        self.request_shutdown()
        await self._cancel_actions()
        async with self.lock:
            # Receiver teardown can clear the backend while we await this lock.
            # Leave the request pending so refresh can retry after recovery.
            if self.backend is not None and self.shutdown_requested:
                await self._shutdown_devices()
                self.changed()

    async def _shutdown_devices(self) -> None:
        """Stop before disconnecting, with the caller already holding the service lock."""
        assert self.backend is not None
        self.busy = True
        try:
            await self.close_pairing()
            stopped = True
            cleanup_failed = False
            devices = await self.backend.devices()
            self.remembered = sum(device.paired for device in devices)
            for device in devices:
                if device.paired and not device.connected:
                    continue
                current = next((d for d in await self.backend.devices() if d.path == device.path), None)
                if current is None:
                    continue
                device = current
                if device.connected:
                    self.stopping_device = device
                    try:
                        await self.backend.stop_playback(device)
                    except (OSError, TimeoutError):
                        stopped = False
                        self.message = "Device did not accept playback stop; disconnecting."
                    finally:
                        self.stopping_device = None
                if device.connected or not device.paired:
                    try:
                        # Closing pairing and stopping playback both await BlueZ.
                        # A phone can finish bonding during either operation.
                        current = next((d for d in await self.backend.devices() if d.path == device.path), None)
                        if current is None:
                            continue
                        if current.paired:
                            logger.info("Bluetooth saved phone disconnected during audio shutdown or output loss")
                            await self.backend.disconnect(current)
                        else:
                            await self.backend.remove(current)
                    except (OSError, TimeoutError):
                        cleanup_failed = True
            if cleanup_failed:
                raise OSError("Bluetooth cleanup incomplete")
            remaining = await self.backend.devices()
            self.remembered = sum(device.paired for device in remaining)
            if any(device.connected or not device.paired for device in remaining):
                raise OSError("Bluetooth connections still require shutdown cleanup")
            self.device = None
            self.cleanup = None
            self.shutdown_requested = False
            self.audio_ready = False
            self.message = (
                "Audio stopped. Devices disconnected; saved pairings retained."
                if stopped
                else "Devices disconnected; saved pairings retained. Phone did not accept playback stop."
            )
        except (OSError, TimeoutError):
            self.notice = "Could not disconnect the device. Sound is muted while we retry."
            self.message = "Bluetooth cleanup failed. Output is muted; receiver will retry."
        finally:
            self.busy = False

    async def _cancel_actions(self) -> None:
        # Actions can hold or await the service lock; drain them before taking it.
        tasks = tuple(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def stop(self) -> None:
        try:
            await self._cancel_actions()
            async with self.lock:
                if self.backend:
                    await self.close_pairing()
        finally:
            self.opening_pairing = False
            self.busy = False
            self.backend = None
            self.audio_failed = False
            self.device = None
            self.stopping_device = None
            self.deadline = None
            self.pairing_id = None
            self.audio_ready = False
            self.changed()
