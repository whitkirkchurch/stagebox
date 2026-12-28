"""Ordered independent loads: forward ON, reverse OFF, fresh confirmation between steps."""

from collections.abc import Callable
from uuid import uuid4

from stagebox.clock import Clock
from stagebox.config import PowerDevice, PowerGroup
from stagebox.state import DeviceState, DeviceStatus, GroupState, PowerCommand


class PowerGroups:
    def __init__(
        self,
        groups: list[PowerGroup],
        devices: list[PowerDevice],
        states: dict[str, DeviceState],
        clock: Clock,
        connected: Callable[[], bool],
    ) -> None:
        self.groups = groups
        self.devices = {d.name: d for d in devices}
        self.states = states
        self.clock = clock
        self.saved: dict[str, GroupState] = {}
        self._connected = connected
        self.reset()

    @property
    def connected(self) -> bool:
        return self._connected()

    def member_of(self, name: str) -> PowerGroup | None:
        return next((group for group in self.groups if name in group.members), None)

    def device_status(self, name: str) -> DeviceStatus:
        return self.states[name].status(self.clock.elapsed_ms(), self.devices[name], self.connected)

    def begin(self, group: PowerGroup, desired: bool = False, reason: str | None = None) -> GroupState:
        state = GroupState(
            desired=desired,
            phase="recovering" if reason or not desired else "switching",
            generation=str(uuid4()),
            reason=reason,
        )
        self.saved[group.name] = state
        return state

    def reset(self) -> None:
        for group in self.groups:
            self.begin(group, reason="application restarted")

    def reconcile(self, group: PowerGroup) -> GroupState:
        g = self.saved.get(group.name) or self.begin(group)
        states = [self.states[name] for name in group.members]
        statuses = [self.device_status(name) for name in group.members]
        reachable = all(status.reachable and state.session for status, state in zip(statuses, states, strict=True))
        changed = any(g.sessions.get(name) and g.sessions[name] != self.states[name].session for name in group.members)
        if changed or (
            not reachable and (g.wasReachable or g.phase != "recovering" or g.desired or g.confirmedAt is not None)
        ):
            g = self.begin(group, reason="device reconnected" if changed else "communication lost")
        g.wasReachable = reachable
        g.sessions = {name: self.states[name].session for name in group.members}
        if not reachable:
            g.targets = {}
            speakers = group.members[-1]
            if self.device_status(speakers).reachable:
                g.targets[speakers] = False
            for s in states:
                s.desired = False
            return g
        now = self.clock.elapsed_ms()
        order = group.members if g.desired else list(reversed(group.members))
        if g.phase == "settled":
            if any(s.actual != g.desired for s in states):
                self.begin(group, reason="unexpected output change")
                return self.reconcile(group)
        elif not g.desired and g.reason == "application restarted" and all(s.actual is False for s in states):
            g.phase = "settled"
        else:
            if any(self.states[name].actual != g.desired for name in order[: g.index]) or (
                g.desired and g.index == 0 and any(s.actual is not False for s in states[1:])
            ):
                self.begin(group, reason="sequence prerequisite changed")
                return self.reconcile(group)
            if g.stepStarted is None:
                g.stepStarted = now
            step = self.states[order[g.index]]
            if (
                g.issued
                and step.sequence > g.stepSequence
                and step.actual == g.desired
                and not any(s.preFail for s in statuses)
            ):
                if g.confirmedAt is None:
                    g.confirmedAt = now
                if g.index == len(order) - 1:
                    g.phase = "settled"
                elif now - g.confirmedAt >= group.delay_ms:
                    g.index += 1
                    g.confirmedAt = None
                    g.stepStarted = now
                    g.issued = False
            else:
                g.confirmedAt = None
                if now - g.stepStarted >= 30000:
                    if g.phase != "recovering":
                        self.begin(group, reason="switch confirmation timed out")
                        return self.reconcile(group)
                    g.reason = "switch confirmation timed out"
                    g.suppressHold = True
        g.targets = {}
        for i, name in enumerate(order):
            on = (
                g.desired
                if g.phase == "settled" or i <= g.index
                else (False if g.desired else self.states[name].actual is True)
            )
            if not on or not g.suppressHold:
                g.targets[name] = on
            self.states[name].desired = on
        return g

    def observe(self) -> None:
        for group in self.groups:
            self.reconcile(group)

    def status(self, group: PowerGroup) -> dict[str, object]:
        g = self.saved.get(group.name)
        members = [self.device_status(name) for name in group.members]
        actual = (
            True
            if all(s.actual is True for s in members)
            else (False if all(s.actual is False for s in members) else None)
        )
        return {
            "desired": g.desired if g else False,
            "actual": actual,
            "reachable": all(s.reachable for s in members),
            "preFail": any(s.preFail for s in members),
            "pending": not g or g.phase != "settled" or actual != g.desired,
            "transition": bool(g and g.phase != "settled"),
            "phase": g.phase if g else "recovering",
            "reason": g.reason if g else None,
        }

    @staticmethod
    def can_toggle(status: dict[str, object]) -> bool:
        return bool(status["reachable"] and not status["preFail"] and not status["pending"])

    def toggle(self, group: PowerGroup) -> bool:
        self.reconcile(group)
        status = self.status(group)
        if not self.can_toggle(status):
            return False
        self.begin(group, not bool(status["actual"]))
        return True

    def commands(self, group: PowerGroup) -> list[PowerCommand]:
        g = self.reconcile(group)
        if not self.connected:
            return []
        now = self.clock.elapsed_ms()
        if g.phase == "settled" and not any(
            self.states[n].heartbeat_due(now, self.devices[n].heartbeatMs) for n in group.members
        ):
            return []
        step_name = None
        new_sequence = g.phase != "settled" and not g.issued and g.index == 0
        if g.phase != "settled" and not g.issued:
            order = group.members if g.desired else list(reversed(group.members))
            name = order[g.index]
            if name in g.targets:
                g.issued = True
                g.stepSequence = self.states[name].sequence
                step_name = name
        out = []
        for name, on in g.targets.items():
            s = self.states[name]
            if (
                self.device_status(name).reachable
                and s.session
                and (
                    new_sequence
                    or name == step_name
                    or s.lastOn != on
                    or s.heartbeat_due(now, self.devices[name].heartbeatMs)
                )
            ):
                s.lastSent = now
                s.lastOn = on
                out.append(PowerCommand(self.devices[name].topic + "/set", s.session, on, group.name, g.generation))
        return out

    def valid(self, command: PowerCommand) -> bool:
        group = next((group for group in self.groups if group.name == command.group), None)
        if group is None:
            return command.group is None
        g = self.reconcile(group)
        name = next((n for n in group.members if self.devices[n].topic + "/set" == command.topic), None)
        if name is None:
            return False
        s = self.states[name]
        return (
            g.generation == command.generation
            and self.device_status(name).reachable
            and s.session == command.session
            and (g.targets.get(name) == command.on)
        )
