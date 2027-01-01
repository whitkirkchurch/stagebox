"""Decide the next Bluetooth operation from a single observation of the radio."""

from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Literal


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
class BondReplacements:
    """A replacement can outlive both the pairing window and the radio link."""

    generation: int = 0
    pending: dict[str, int] = field(default_factory=dict)

    def guard(self, path: str) -> None:
        # Approval and cancellation each invalidate earlier audio requests.
        self.generation += 1
        self.pending[path] = self.generation

    def authorize_audio(self, path: str, arrival: int) -> None:
        if arrival < self.pending.get(path, 0):
            raise PermissionError("Audio request predates the current bond decision")
        self.pending.pop(path, None)


@dataclass(frozen=True)
class RadioChange:
    operation: Literal["untrust", "disconnect", "remove"]
    device: Device

    @classmethod
    def release(cls, device: Device) -> "RadioChange":
        return cls("disconnect" if device.paired else "remove", device)


@dataclass
class PairingCleanup:
    """Remember which links belong to the closing window, never their bond state."""

    pending: Reservation | None
    paths: set[str] | None = None

    def next_change(self, devices: list[Device]) -> RadioChange | None:
        if self.paths is None:
            # A saved phone may connect before the agent is called. Conversely
            # the reserved phone may only appear while another disconnects.
            self.paths = {d.path for d in devices if d.connected}
            if self.pending:
                self.paths.add(self.pending.device.path)
        for device in devices:
            if device.path not in self.paths:
                continue
            if device.paired:
                if device.connected and not (self.pending and self.pending.accepts(device)):
                    return RadioChange.release(device)
            elif device.connected or (self.pending and device.path == self.pending.device.path):
                return RadioChange.release(device)
        return None


def connection_step(
    devices: list[Device],
    *,
    active: Device | None,
    reservation: Reservation | None,
    pairing: bool,
    accepting: bool,
    awaiting_audio: Collection[str],
) -> RadioChange | Device | None:
    """Return one radio change OR the phone to route once the radio is settled."""
    # Trusted phones bypass Agent1 service authorization.
    for device in devices:
        if device.paired and device.trusted:
            return RadioChange("untrust", device)

    connected = [d for d in devices if d.connected and d.paired]
    selected = next((d for d in connected if active and d.path == active.path), None)
    if selected is None and accepting:
        if reservation:
            selected = next((d for d in connected if reservation.accepts(d)), None)
        elif not pairing:
            # A cancelled repair may report Connected after cleanup finished.
            saved = (d for d in connected if d.path not in awaiting_audio)
            selected = min(saved, key=lambda d: d.address, default=None)

    for device in devices:
        if not device.connected or device is selected:
            continue
        # Leave room for BlueZ to authorize the first phone while pairing.
        if pairing and accepting and selected is None and (not reservation or device.path == reservation.device.path):
            continue
        return RadioChange.release(device)
    return selected
