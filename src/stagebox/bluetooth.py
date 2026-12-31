"""One-device Bluetooth receiver with an operator-opened, bounded pairing window."""

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Literal, Protocol
from uuid import uuid4

from stagebox.config import BLUETOOTH_NAME

logger = logging.getLogger(__name__)


@dataclass
class Device:
    path: str
    name: str
    address: str
    paired: bool
    connected: bool
    trusted: bool = False


@dataclass
class Reservation:
    """One phone owns the receiver until its pairing or audio request completes."""

    device: Device
    kind: Literal["pair", "replace", "audio"]
    expires: float

    def accepts(self, device: Device) -> bool:
        # Paired and Connected can both describe the old bond. Replacement
        # requires a subsequent BlueZ audio service authorization.
        return self.device.path == device.path and self.kind != "replace"

    def expired(self, devices: list[Device], now: float) -> bool:
        return (
            self.kind == "audio"
            and now >= self.expires
            and not any(d.path == self.device.path and d.connected for d in devices)
        )


@dataclass
class PairingCleanup:
    """Keep the closing window's decision separate from future connections."""

    pending: Reservation | None
    paths: set[str] | None = None

    def needs_cleanup(self, device: Device) -> bool:
        if not device.paired:
            return self.pending is not None and self.pending.device.path == device.path
        return device.connected and not (self.pending and self.pending.accepts(device))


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
        self.cleanup: PairingCleanup | None = None
        self.deadline: float | None = None
        self.pairing_id: str | None = None
        self.message = "Bluetooth is not configured."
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
                    await self.refresh()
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
            self.message = "Bluetooth action failed. Check the Pi’s Bluetooth radio and try again."
        finally:
            self.opening_pairing = False
            self.busy = False
            self.changed()

    async def close_pairing(self) -> None:
        if self.deadline is not None and not self.device and not self.shutdown_requested:
            self.cleanup = PairingCleanup(self.reservation)
        self.deadline = None
        self.pairing_id = None
        self.reservation = None
        if self.backend is None:
            return
        await self.backend.pairing(False)
        cleanup = self.cleanup
        if cleanup is None or self.shutdown_requested:
            return
        # BlueZ can report Connected before calling the agent, or complete
        # a new bond while visibility is closing. Inspect the final state.
        devices = await self.backend.devices()
        if cleanup.paths is None:
            cleanup.paths = {d.path for d in devices if cleanup.needs_cleanup(d)}
        for device in devices:
            if self.shutdown_requested:
                return
            if device.path not in cleanup.paths or not cleanup.needs_cleanup(device):
                continue
            if device.paired:
                await self.backend.disconnect(device)
            else:
                await self.backend.remove(device)
            cleanup.paths.discard(device.path)
        self.cleanup = None

    def authorize_pairing(self, device: Device, pairing_id: str | None) -> None:
        # BlueZ also uses the pairing agent when a saved phone asks to replace its bond.
        if self.device or self.deadline is None or time.monotonic() >= self.deadline or pairing_id is None:
            raise PermissionError("Pairing is not open")
        self.authorize(device, pairing_id, pairing=True)

    def authorize(self, device: Device, pairing_id: str | None, *, pairing: bool = False) -> None:
        # A reservation is made before any await: competing phones cannot both pair.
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
        if not device.paired and (
            self.device or self.deadline is None or self.pairing_id is None or time.monotonic() >= self.deadline
        ):
            raise PermissionError("Pairing is not open")
        kind: Literal["pair", "replace", "audio"] = "audio"
        if not device.paired:
            kind = "pair"
        elif pairing:
            kind = "replace"
        if self.reservation is None or self.reservation.kind != kind:
            self.reservation = Reservation(device, kind, time.monotonic() + 10)
        self.message = f"Connecting to {device.name}…"
        self.changed()

    async def refresh(self) -> None:
        assert self.backend is not None
        previous_snapshot = self.snapshot()
        if self.cleanup and not self.shutdown_requested:
            await self.close_pairing()
            self.message = "Pairing closed. Tap Connect device to try again."
        if not self.shutdown_requested and self.deadline and time.monotonic() >= self.deadline:
            await self.close_pairing()
            self.message = "Pairing timed out. Tap Connect device to try again."
        devices = await self.backend.devices()
        if self.shutdown_requested or (not self.can_play() and any(d.connected or not d.paired for d in devices)):
            self.shutdown_requested = True
            await self._shutdown_devices(devices)
            return
        if self.reservation and self.reservation.expired(devices, time.monotonic()):
            self.reservation = None
            self.message = "Connection timed out. Please try again."
        self.remembered = sum(d.paired for d in devices)
        # Trusted devices bypass Agent1 service authorization. Keep their bonds but
        # require the agent's free-receiver check before another audio connection.
        for device in devices:
            if device.paired and device.trusted:
                await self.backend.untrust(device)
                device.trusted = False
        pairing_open = self.deadline is not None
        accepting = self.can_connect()
        bonded = [
            d
            for d in devices
            if d.paired
            and d.connected
            # A saved device can briefly show Connected before BlueZ asks to repair its bond.
            and (not pairing_open or (self.reservation and self.reservation.accepts(d)))
            and self.can_play()
            and (accepting or (self.device and self.device.path == d.path))
        ]
        # Preserve the active connection; remembered phones cannot take it over.
        preferred = self.device or self.candidate
        selected = next((d for d in bonded if preferred and d.path == preferred.path), None)
        if selected is None and self.candidate is None and bonded:
            selected = sorted(bonded, key=lambda d: (not d.connected, d.address))[0]
        for device in devices:
            if self.shutdown_requested:
                await self._shutdown_devices()
                return
            if device.connected and (selected is None or device.path != selected.path):
                # BlueZ may connect before the agent asks for consent and reserves a phone.
                if (
                    selected is None
                    and self.deadline is not None
                    and self.can_connect()
                    and time.monotonic() < self.deadline
                    and (self.candidate is None or device.path == self.candidate.path)
                ):
                    continue
                if device.paired:
                    reason = "receiver occupied" if selected or self.candidate else "sound not ready"
                    logger.info("Bluetooth saved phone disconnected by receiver: %s", reason)
                    await self.backend.disconnect(device)
                else:
                    await self.backend.remove(device)
        if self.shutdown_requested:
            await self._shutdown_devices()
            return
        previous = self.device
        self.device = selected
        if selected:
            changed_connection = previous is None or selected.path != previous.path
            if changed_connection or self.deadline is not None:
                await self.close_pairing()
                if self.shutdown_requested:
                    await self._shutdown_devices()
                    return
            if changed_connection:
                logger.info("Bluetooth phone connected")
                self.audio_ready = False
                self.message = "Connected. Waiting for audio."
        elif previous:
            logger.info("Bluetooth link lost (audio routed: %s)", self.audio_ready)
            self.audio_ready = False
            self.message = "Device disconnected. Saved phones can reconnect."
        if self.snapshot() != previous_snapshot:
            self.changed()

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

    async def _shutdown_devices(self, devices: list[Device] | None = None) -> None:
        """Stop before disconnecting, with the caller already holding the service lock."""
        assert self.backend is not None
        self.busy = True
        try:
            await self.close_pairing()
            stopped = True
            cleanup_failed = False
            devices = devices if devices is not None else await self.backend.devices()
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
            self.message = "Bluetooth cleanup failed. Output is muted; receiver will retry."
        finally:
            self.busy = False
            self.changed()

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
            self.device = None
            self.stopping_device = None
            self.deadline = None
            self.pairing_id = None
            self.audio_ready = False
            self.changed()
