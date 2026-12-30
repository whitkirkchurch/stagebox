"""Power intent, fresh output evidence, heartbeat assertions and shutdown barriers."""

import json
from uuid import uuid4

from stagebox.clock import Clock
from stagebox.config import SiteConfig
from stagebox.groups import PowerGroups
from stagebox.lighting import LightingService
from stagebox.state import DeviceState, DeviceStatus, HardwareCommand, PowerCommand, PowerQuery, PowerRelease


class PowerService:
    def __init__(self, site: SiteConfig, lighting: LightingService, clock: Clock) -> None:
        self.site = site
        self.lighting = lighting
        self.clock = clock
        self.states = {device.name: DeviceState() for device in site.powerDevices}
        self.connected = False
        self.groups = PowerGroups(site.powerGroups, site.powerDevices, self.states, clock, lambda: self.connected)
        self.audio_hold = False
        self.lighting_idle_since: int | None = None
        self.lighting_forced_off = False

    @property
    def powered(self) -> bool:
        return all(self.status(d.name).ready for d in self.site.powerDevices if d.lighting)

    @property
    def sound_configured(self) -> bool:
        return any(not device.lighting for device in self.site.powerDevices)

    @property
    def sound_reported_on(self) -> bool:
        return all(self.states[device.name].actual is True for device in self.site.powerDevices if not device.lighting)

    @property
    def sound_ready(self) -> bool:
        controls = [self.groups.status(group) for group in self.site.powerGroups]
        return (
            not self.audio_hold
            and all(c["reachable"] and c["actual"] is True and not c["pending"] for c in controls)
            and all(self.status(device.name).ready for device in self.site.powerDevices if not device.lighting)
        )

    def status(self, name: str) -> DeviceStatus:
        return self.groups.device_status(name)

    def off_blocked(self, name: str) -> bool:
        device = next(d for d in self.site.powerDevices if d.name == name)
        state = self.states[name]
        return (
            device.lighting
            and self.status(name).reachable
            and (state.desired or state.actual is True)
            and (self.lighting.connected and not self.lighting.by_name)
        )

    def link(self, connected: bool) -> None:
        self.connected = connected
        for state in self.states.values():
            state.disconnect()
        self.groups.observe()

    def report(self, topic: str, payload: object, retained: bool = False) -> None:
        device = next((d for d in self.site.powerDevices if topic in (d.topic + "/state", d.topic + "/online")), None)
        if device is None:
            return
        state = self.states[device.name]
        if topic.endswith("/online"):
            if str(payload).lower() == "false":
                state.reachable = False
            self.groups.observe()
            return
        if retained or not self.connected:
            return
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except ValueError:
                return
        if not isinstance(payload, dict):
            return
        previous = state.actual
        if state.report(payload, device, self.clock.elapsed_ms(), self.clock.wall_ms()):
            if (
                device.lighting
                and state.actual is False
                and previous is not False
                and not self.lighting.config.automaticLightingPower
            ):
                self.lighting.reset_mixers(power_cycle=True, dependent_only=True)
            self.groups.observe()

    def shutdown(self, name: str) -> list[HardwareCommand]:
        state = self.states[name]
        state.barrier = str(uuid4())
        state.interlock = state.pending = True
        config = self.lighting.config
        cues = {f.name.lower() for f in config.functions} | self.lighting.by_name.keys() | self.lighting.desired.keys()
        stops = self.lighting.stop_cues(cues - config.independent_cues)
        return [*stops, PowerRelease(name, state.barrier)]

    def recover_shutdowns(self) -> None:
        for state in self.states.values():
            if state.interlock:
                state.interlock = False
                state.barrier = None
                state.lastSent = None
                state.pending = state.desired != state.actual

    def recover(self) -> None:
        self.recover_shutdowns()
        self.groups.reset()

    def toggle(self, name: str) -> list[HardwareCommand]:
        group = next((g for g in self.site.powerGroups if g.name == name), None)
        if group:
            return list(self.groups.commands(group)) if self.groups.toggle(group) else []
        if self.groups.member_of(name) or name not in self.states or self.off_blocked(name):
            return []
        device = next(d for d in self.site.powerDevices if d.name == name)
        if device.lighting and self.lighting.config.automaticLightingPower:
            return []
        state = self.states[name]
        status = self.status(name)
        if status.preFail:
            return []
        if status.reachable and status.unsettled:
            return []
        state.desired = not state.actual if status.reachable else True
        state.pending = True
        state.interlock = False
        state.barrier = None
        if device.lighting and not state.desired:
            self.lighting.reset_mixers(power_cycle=True, dependent_only=True)
        if not state.desired and device.lighting and self.lighting.connected:
            return self.shutdown(name)
        return self.publish(name)

    def all_off(self, *, audio: bool = True, lighting: bool = True) -> list[HardwareCommand]:
        commands: list[HardwareCommand] = []
        if lighting:
            self.lighting.reset_mixers(power_cycle=True)
            if self.lighting.config.automaticLightingPower:
                self.lighting_forced_off = True
                commands.extend(self.lighting.action("stopAll", safety_stops=True))
        for group in self.site.powerGroups if audio else []:
            group_state = self.groups.reconcile(group)
            if group_state.desired:
                self.groups.begin(group, False)
            commands.extend(self.groups.commands(group))
        for device in self.site.powerDevices:
            if (
                self.groups.member_of(device.name)
                or (device.lighting and not lighting)
                or (not device.lighting and not audio)
            ):
                continue
            state = self.states[device.name]
            state.desired = False
            state.pending = state.actual is not False or state.interlock
            commands.extend(self.publish(device.name))
        if lighting and not self.lighting.config.automaticLightingPower:
            if any(isinstance(command, PowerRelease) for command in commands):
                commands[:0] = self.lighting.stop_cues(set(self.lighting.config.independent_cues))
            else:
                commands.extend(self.lighting.action("stopAll", safety_stops=True))
        return commands

    def publish(self, name: str, release: str | None = None) -> list[HardwareCommand]:
        group = next((g for g in self.site.powerGroups if g.name == name), None)
        if group:
            return [] if self.audio_hold else list(self.groups.commands(group))
        if self.groups.member_of(name) or name not in self.states:
            return []
        state = self.states[name]
        device = next(d for d in self.site.powerDevices if d.name == name)
        if self.audio_hold and not device.lighting:
            return []
        if release:
            if not state.interlock or release != state.barrier:
                return []
            state.interlock = False
            state.barrier = None
        if not self.status(name).reachable or not state.session:
            return []
        on = True if state.interlock else state.desired
        if (
            not state.desired
            and device.lighting
            and state.actual is not False
            and self.lighting.connected
            and not state.interlock
        ):
            if not self.lighting.by_name:
                on = True
            elif not release:
                return self.shutdown(name)
        state.lastSent = self.clock.elapsed_ms()
        state.lastOn = on
        return [PowerCommand(device.topic + "/set", state.session, on)]

    def request(self, command: PowerCommand | PowerQuery) -> str:
        """Start the reply clock at the publication boundary, never while queued."""
        device = next(d for d in self.site.powerDevices if command.topic in (d.topic + "/set", d.topic + "/get"))
        return self.states[device.name].request(self.clock.elapsed_ms())

    def sync_lighting_power(self) -> list[HardwareCommand]:
        config = self.lighting.config
        if not config.automaticLightingPower:
            return []
        dependent_brightness = {
            f.name.lower() for f in config.functions if f.level is not None
        } - config.independent_cues
        requested = dependent_brightness & self.lighting.active.keys()
        needs_supply = any(self.lighting.desired.get(cue) for cue in requested)
        if needs_supply:
            self.lighting_forced_off = False
        now = self.clock.elapsed_ms()
        if requested:
            self.lighting_idle_since = None
        elif self.lighting_idle_since is None:
            self.lighting_idle_since = now
        idle = (
            self.lighting_idle_since is not None and now - self.lighting_idle_since >= config.lightingIdleSeconds * 1000
        )

        commands: list[HardwareCommand] = []
        for device in self.site.powerDevices:
            if not device.lighting:
                continue
            state = self.states[device.name]
            hold_supply = (state.desired or state.actual is True) and not idle and not self.lighting_forced_off
            desired = needs_supply or hold_supply
            if desired == state.desired:
                continue
            state.desired = desired
            state.pending = state.actual != desired or (desired and state.lastOn is False)
            if desired:
                state.interlock = False
                state.barrier = None
            commands.extend(self.publish(device.name))
        return commands

    def tick(self) -> list[HardwareCommand]:
        now = self.clock.elapsed_ms()
        power_commands = self.sync_lighting_power()
        names = []
        queries: list[HardwareCommand] = []
        for device in self.site.powerDevices:
            state = self.states[device.name]
            if state.tick(now, device, self.connected):
                queries.append(PowerQuery(device.topic + "/get"))
            if (
                not self.groups.member_of(device.name)
                and self.status(device.name).reachable
                and state.session
                and state.heartbeat_due(now, device.heartbeatMs)
            ):
                names.append(device.name)
        self.groups.observe()
        names.extend(g.name for g in self.site.powerGroups)
        return queries + power_commands + [command for name in names for command in self.publish(name)]

    def valid(self, command: PowerCommand | PowerQuery) -> bool:
        if isinstance(command, PowerQuery):
            return self.connected and any(
                command.topic == device.topic + "/get" and not self.status(device.name).reachable
                for device in self.site.powerDevices
            )
        if not self.connected or not self.groups.valid(command):
            return False
        device = next((d for d in self.site.powerDevices if d.topic + "/set" == command.topic), None)
        if device is None:
            return False
        state = self.states[device.name]
        if self.audio_hold and not device.lighting:
            return False
        return (
            self.status(device.name).reachable
            and state.session == command.session
            and (
                command.group is not None
                or command.on == (True if state.interlock or self.off_blocked(device.name) else state.desired)
            )
        )
