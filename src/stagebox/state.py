"""Explicit runtime state and commands at hardware boundaries."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal, TypedDict
from uuid import uuid4

if TYPE_CHECKING:
    from stagebox.config import PowerDevice


class PowerStatus(TypedDict):
    desired: bool
    actual: bool | None
    reachable: bool
    pending: bool
    lastSeen: int | None
    preFail: bool


@dataclass(frozen=True)
class DeviceStatus:
    phase: Literal["unknown", "healthy", "retrying", "down"]
    desired: bool
    actual: bool | None
    pending: bool
    lastSeen: int | None
    interlock: bool

    @property
    def reachable(self) -> bool:
        return self.phase in ("healthy", "retrying")

    @property
    def preFail(self) -> bool:
        return self.phase == "retrying"

    @property
    def healthy(self) -> bool:
        return self.phase == "healthy"

    @property
    def unsettled(self) -> bool:
        return (
            self.pending
            or self.interlock
            or (self.desired != self.actual if self.actual is not None else self.reachable)
        )

    @property
    def ready(self) -> bool:
        return self.healthy and self.actual is True and not self.unsettled

    def public(self) -> PowerStatus:
        return {
            "desired": self.desired,
            "actual": self.actual,
            "reachable": self.reachable,
            "pending": self.pending,
            "lastSeen": self.lastSeen,
            "preFail": self.preFail,
        }


@dataclass(frozen=True)
class PendingReply:
    id: str
    started: int
    sent: int


@dataclass
class DeviceState:
    desired: bool = False
    actual: bool | None = None
    reachable: bool = False
    pending: bool = False
    # Public contact time is wall time; internal expiry and resend timestamps are elapsed time.
    lastSeen: int | None = None
    lastSeenElapsed: int | None = None
    session: str | None = None
    sequence: int = -1
    retiredSessions: list[str] = field(default_factory=list)
    interlock: bool = False
    barrier: str | None = None
    lastSent: int | None = None
    lastQueried: int | None = None
    lastOn: bool | None = None
    lastConfirmed: int | None = None
    reply: PendingReply | None = None

    def status(self, now: int, device: "PowerDevice", connected: bool) -> DeviceStatus:
        contact = self.lastConfirmed if self.lastConfirmed is not None else self.lastSeenElapsed
        phase: Literal["unknown", "healthy", "retrying", "down"]
        if not connected or not self.reachable or contact is None or now - contact > device.heartbeatMs * 2:
            phase = "unknown" if self.lastSeenElapsed is None else "down"
        elif self.reply and now - self.reply.started >= device.replyTimeoutMs:
            phase = "retrying"
        else:
            phase = "healthy"
        return DeviceStatus(phase, self.desired, self.actual, self.pending, self.lastSeen, self.interlock)

    def disconnect(self) -> None:
        self.reachable = False
        self.lastQueried = None
        self.reply = None

    def request(self, now: int) -> str:
        if self.lastConfirmed is None:
            self.lastConfirmed = self.lastSeenElapsed if self.lastSeenElapsed is not None else now
        self.reply = PendingReply(str(uuid4()), self.reply.started if self.reply else now, now)
        return self.reply.id

    def report(self, payload: dict[str, object], device: "PowerDevice", now: int, wall: int) -> bool:
        actual, session, sequence = payload.get("actual"), payload.get("session"), payload.get("sequence")
        if (
            type(actual) is not bool
            or not isinstance(session, str)
            or not session
            or type(sequence) is not int
            or sequence < 0
        ):
            return False
        if session in self.retiredSessions or (session == self.session and sequence <= self.sequence):
            return False
        if self.session and self.session != session:
            self.retiredSessions = (self.retiredSessions + [self.session])[-64:]
        if self.reply and payload.get("request") == self.reply.id and now - self.reply.sent <= device.replyTimeoutMs:
            self.reply = None
        self.actual = actual
        if self.reply is None:
            self.reachable = True
            self.lastConfirmed = now
        self.lastSeen, self.lastSeenElapsed = wall, now
        self.session, self.sequence = session, sequence
        self.pending = self.interlock or self.desired != actual
        return True

    def tick(self, now: int, device: "PowerDevice", connected: bool) -> bool:
        status = self.status(now, device, connected)
        if not status.reachable:
            self.reachable = False
        if (
            status.preFail
            and self.reply
            and now - max(self.reply.sent, self.lastSent if self.lastSent is not None else self.reply.sent)
            >= device.replyTimeoutMs
        ):
            self.lastSent = None
        contact = self.lastConfirmed if self.lastConfirmed is not None else self.lastSeenElapsed
        interval = (
            device.replyTimeoutMs
            if (self.reply and contact is not None and now - contact <= device.heartbeatMs * 2)
            else device.heartbeatMs
        )
        if connected and not status.reachable and (self.lastQueried is None or now - self.lastQueried >= interval):
            self.lastQueried = now
            return True
        return False

    def heartbeat_due(self, elapsed_ms: int, interval_ms: int) -> bool:
        return self.lastSent is None or elapsed_ms - self.lastSent >= interval_ms


@dataclass
class GroupState:
    desired: bool = False
    phase: str = "recovering"
    generation: str = ""
    index: int = 0
    confirmedAt: int | None = None
    stepStarted: int | None = None
    issued: bool = False
    stepSequence: int = -1
    reason: str | None = None
    sessions: dict[str, str | None] = field(default_factory=dict)
    targets: dict[str, bool] = field(default_factory=dict)
    suppressHold: bool = False
    wasReachable: bool = False


@dataclass(frozen=True)
class QlcCommand:
    payload: str
    revision: int = field(default=0, compare=False)


@dataclass(frozen=True)
class PowerRelease:
    device: str
    barrier: str


@dataclass(frozen=True)
class PowerCommand:
    topic: str
    session: str
    on: bool
    group: str | None = None
    generation: str | None = None


@dataclass(frozen=True)
class PowerQuery:
    topic: str


HardwareCommand = QlcCommand | PowerRelease | PowerCommand | PowerQuery
