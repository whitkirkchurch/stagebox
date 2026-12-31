"""Desired lighting state and reconciliation against fresh controller evidence."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from stagebox.clock import Clock, SystemClock
from stagebox.config import DashboardConfig, Layer, Scene
from stagebox.cycles import CYCLE_CHOICES
from stagebox.state import QlcCommand


@dataclass
class Pending:
    on: bool
    revision: int
    sent: bool = False
    safety_stop: bool = False


class LightingService:
    def __init__(self, config: DashboardConfig, clock: Clock | None = None) -> None:
        self.config = config
        self.clock = clock or SystemClock()
        self.connected = False
        self.disconnect_generation = 0
        self.output_check: Callable[[], bool] = lambda: True
        self.dmx_status = "healthy"
        self.dmx_detail = "No QLC USB DMX write errors detected."
        self.by_name: dict[str, int] = {}
        self.by_id: dict[int, str] = {}
        self.desired: dict[str, bool] = {}
        self.observed: dict[str, bool] = {}
        self.pending: dict[str, Pending] = {}
        self.revision = 0
        self.poll_queue: list[int] = []
        self.poll_current: int | None = None
        self.poll_evidence: tuple[str, int] | None = None
        self.discovering = False
        self.request_started: int | None = None
        self.last_rx: int | None = None
        self.diagnostics: list[str] = []
        self.mixer_choices: dict[str, dict[str, str]] = {}
        self.colour_preferences: dict[str, str] = {}
        self.reset_mixers()

    @property
    def active(self) -> dict[str, bool]:
        """Selections follow local intent; untouched cues follow the controller."""
        return {
            cue: True
            for cue in self.observed.keys() | self.desired.keys()
            if self.desired.get(cue, self.observed.get(cue, False))
        }

    @property
    def remembered(self) -> dict[str, str]:
        return {
            scene.layer: scene.id
            for layer in self.config.layers
            for scene in self.config.layer_scenes(layer)
            if self.desired.get(self.scene_cue(scene).lower())
        }

    def reset_mixers(self, *, power_cycle: bool = False, dependent_only: bool = False) -> None:
        zones = {zone.id for zone in self.config.zones if not dependent_only or zone.requiresLightingPower}
        self.mixer_choices = {
            **(self.mixer_choices if dependent_only else {}),
            **{
                scene.id: scene.defaults.copy()
                for scene in self.config.scenes
                if scene.zone in zones and scene.defaults is not None
            },
        }
        self.colour_preferences = {
            **(self.colour_preferences if dependent_only else {}),
            **{zone.id: f"{zone.id}-{zone.defaultColour}" for zone in self.config.zones if zone.id in zones},
        }
        if power_cycle:
            configured = {f.name.lower() for f in self.config.functions}
            cues = configured | self.desired.keys() | self.by_name.keys()
            if dependent_only:
                cues -= self.config.independent_cues
            self.desired.update(dict.fromkeys(cues, False))

    def cue_powered(self, cue: str | None, powered: bool) -> bool:
        return powered or (cue is not None and cue in self.config.independent_cues)

    def scene_cue(self, scene: Scene) -> str:
        return scene.cue_for(self.mixer_choices.get(scene.id) if scene.mixer else None)

    def scene_cues(self, scene: Scene) -> tuple[str, ...]:
        return tuple(f.name.lower() for f in scene.functions)

    def layer_cues(self, layer: Layer) -> set[str]:
        return {cue for scene in self.config.layer_scenes(layer) for cue in self.scene_cues(scene)}

    def zone_on(self, zone: str) -> bool:
        return any(
            self.active.get(f.name.lower()) for f in self.config.functions if f.zone == zone and f.level is not None
        )

    def scene_active(self, scene: Scene) -> bool:
        if scene.kind == "colour":
            return self.colour_preferences[scene.zone] == scene.id
        return bool(self.active.keys() & set(self.scene_cues(scene)))

    @property
    def ready(self) -> bool:
        return self.connected and bool(self.by_name)

    @property
    def output_available(self) -> bool:
        return self.dmx_status == "healthy" and self.output_check()

    def interrupted(self) -> None:
        self.observed.clear()
        self.pending.clear()
        # A dropped queued query cannot receive a reply, but still owns the
        # reply stream until reconnect. Keep a deadline even before dispatch.
        if self.request_started is None and (self.discovering or self.poll_current is not None):
            self.request_started = self.clock.elapsed_ms()

    def link(self, connected: bool) -> list[QlcCommand]:
        self.connected = connected
        if not connected:
            self.disconnect_generation += 1
            self.interrupted()
            self.poll_queue.clear()
            self.poll_current = None
            self.poll_evidence = None
            self.discovering = False
            self.request_started = None
            self.by_name.clear()
            self.by_id.clear()
            return []
        return [QlcCommand("QLC+API|getFunctionsList")]

    def _stop_order(self, cues: Iterable[str]) -> list[str]:
        active = {cue for cue, on in self.observed.items() if on} | {cue for cue, p in self.pending.items() if p.on}
        bases = {f.name.lower() for f in self.config.functions if f.level is not None}
        return sorted(cues, key=lambda cue: (cue in bases, cue not in active, cue))

    def _targets(self) -> dict[str, bool]:
        targets = self.desired.copy()
        for layer in self.config.layers:
            cues = self.layer_cues(layer)
            if any(targets.get(cue) and cue not in self.by_name for cue in cues):
                # An unavailable replacement must leave working lighting alone.
                targets = {cue: on for cue, on in targets.items() if cue not in cues}
        return targets

    def reconcile(self, powered: bool, *, stop: Iterable[str] = (), safety_stops: bool = False) -> list[QlcCommand]:
        if not self.ready or (not self.output_available and not safety_stops):
            return []
        targets = self._targets()
        bases = {f.name.lower() for f in self.config.functions if f.level is not None}
        order = self._stop_order(cue for cue, on in targets.items() if not on)
        order += sorted((cue for cue, on in targets.items() if on), key=lambda cue: (cue not in bases, cue))
        forced = set(stop)
        commands = []
        for cue in order:
            on, pending = targets[cue], self.pending.get(cue)
            if cue not in self.by_name or (on and (not self.cue_powered(cue, powered) or not self.output_available)):
                continue
            if pending and not pending.sent and pending.on != on and self.observed.get(cue) == on and cue not in forced:
                self.pending.pop(cue)
                continue
            if cue not in forced and (pending.on == on if pending else self.observed.get(cue) == on):
                continue
            if pending is None or pending.on != on:
                self.revision += 1
                pending = self.pending[cue] = Pending(on, self.revision)
            # Shutdown stops must drain before mains OFF, even during a DMX fault.
            pending.safety_stop |= safety_stops and not on
            commands.append(QlcCommand(f"QLC+API|setFunctionStatus|{self.by_name[cue]}|{int(on)}", pending.revision))
        return commands

    def sending(self, command: QlcCommand, powered: bool) -> bool:
        """Drop obsolete queued transitions and capture evidence at wire dispatch."""
        if command.payload == "QLC+API|getFunctionsList":
            if not self.connected or self.discovering or self.poll_current is not None:
                return False
            self.discovering = True
            self.request_started = self.clock.elapsed_ms()
            return True
        parts = command.payload.split("|")
        if len(parts) < 3 or not parts[2].isdigit():
            return True
        cue = self.by_id.get(int(parts[2]))
        if parts[1] == "getFunctionStatus":
            if not self.connected or not cue or int(parts[2]) != self.poll_current:
                return False
            pending = self.pending.get(cue or "")
            self.poll_evidence = (cue, pending.revision if pending and pending.sent else 0)
            self.request_started = self.clock.elapsed_ms()
            return True
        if parts[1] != "setFunctionStatus":
            return True
        pending = self.pending.get(cue or "")
        if not self.output_available and not (pending and pending.safety_stop and len(parts) == 4 and parts[3] == "0"):
            if pending is not None and pending.revision == command.revision and not pending.sent:
                # This revision never reached QLC; retry intent after recovery
                # without trusting an observation from before the outage.
                self.pending.pop(cue or "", None)
                self.observed.pop(cue or "", None)
            return False
        if pending is None or pending.revision != command.revision or self.desired.get(cue or "") != pending.on:
            return False
        if (pending.on and not self.cue_powered(cue, powered)) or cue not in self._targets():
            self.pending.pop(cue or "", None)
            return False
        pending.sent = True
        self.observed.pop(cue or "", None)
        return True

    def mixer_action(
        self, reference: str, powered: bool, field: str = "", value: str = ""
    ) -> tuple[bool, list[QlcCommand]]:
        scene = self.config.find_scene(reference)
        if scene is None or not scene.mixer or not self.ready or not self.output_available:
            return False, []
        choices = self.mixer_choices[scene.id].copy()
        if field:
            if field not in CYCLE_CHOICES or value not in (option.lower() for option in CYCLE_CHOICES[field]):
                return False, []
            choices[field] = value
        previous = self.mixer_choices[scene.id]
        self.mixer_choices[scene.id] = choices
        if not self._select(scene, powered):
            self.mixer_choices[scene.id] = previous
            return False, []
        return True, self.reconcile(powered)

    def _select(self, scene: Scene, powered: bool) -> bool:
        layer = self.config.find_layer(scene.layer)
        assert layer is not None
        preference = self.config.find_scene(self.colour_preferences[scene.zone])
        assert preference is not None
        required = [self.scene_cue(scene)]
        if scene.kind == "brightness":
            required.append(self.scene_cue(preference))
        missing = next((name for name in required if name.lower() not in self.by_name), "")
        if missing or (
            not self.cue_powered(self.scene_cue(scene).lower(), powered) and not self.config.automaticLightingPower
        ):
            if missing:
                self.diagnostics.append(f"QLC function not found: {missing}")
            return False
        # Taking ownership while Off also protects the preference from late
        # controller reports, without starting a colour function.
        self.desired.update(dict.fromkeys(self.layer_cues(layer), False))
        if scene.kind == "colour":
            self.colour_preferences[scene.zone] = scene.id
            if not self.zone_on(scene.zone):
                return True
        self.desired[self.scene_cue(scene).lower()] = True
        if scene.kind == "brightness":
            colour_layer = self.config.find_layer(preference.layer)
            assert colour_layer is not None
            self.desired.update(dict.fromkeys(self.layer_cues(colour_layer), False))
            self.desired[self.scene_cue(preference).lower()] = True
        return True

    def action(
        self, action: str, reference: str = "", powered: bool = False, *, safety_stops: bool = False
    ) -> list[QlcCommand]:
        stop: set[str] = set()
        if action == "startScene":
            scene = self.config.find_scene(reference)
            if scene is None:
                self.diagnostics.append(f"scene not found: {reference}")
                return []
            if not self.ready or not self._select(scene, powered):
                return []
        elif action == "stopScene":
            scene = self.config.find_scene(reference)
            stop.update(self.scene_cues(scene) if scene else (reference.strip().lower(),))
            if scene and scene.kind == "brightness" and self.scene_cue(scene).lower() in self.config.independent_cues:
                remaining = self.active.keys() - stop
                if not any(
                    f.zone == scene.zone and f.level is not None and f.name.lower() in remaining
                    for f in self.config.functions
                ):
                    stop.update(f.name.lower() for f in self.config.functions if f.zone == scene.zone)
        elif action == "stopLayer":
            layers = [layer for layer in self.config.layers if layer.zone == reference]
            if not layers:
                layers = [layer for layer in self.config.layers if layer.id == reference]
            if not layers:
                self.diagnostics.append(f'unknown zone "{reference}"')
                return []
            stop.update(cue for layer in layers for cue in self.layer_cues(layer))
        elif action == "stopAll":
            stop.update(self.by_name.keys() | self.desired.keys())
        elif action != "restore":
            if action:
                self.diagnostics.append(f"unsupported lighting intent: {action}")
            return []
        return self.stop_cues(stop, powered, safety_stops=safety_stops)

    def stop_cues(self, cues: set[str], powered: bool = False, *, safety_stops: bool = True) -> list[QlcCommand]:
        self.desired.update(dict.fromkeys(cues, False))
        return self.reconcile(powered, stop=cues, safety_stops=safety_stops)

    def _next_poll(self) -> list[QlcCommand]:
        self.request_started = None
        self.poll_current = self.poll_queue.pop(0) if self.poll_queue else None
        self.poll_evidence = None
        return [QlcCommand(f"QLC+API|getFunctionStatus|{self.poll_current}")] if self.poll_current is not None else []

    def report(self, payload: str, powered: bool, now: int) -> list[QlcCommand]:
        self.last_rx = now
        parts = payload.split("|")
        if payload.startswith("QLC+API|getFunctionsList|"):
            self.discovering = False
            self.request_started = None
            previous = self.by_name
            self.by_id = {
                int(parts[i]): parts[i + 1].lower()
                for i in range(2, len(parts) - 1, 2)
                if parts[i].isdigit() and parts[i + 1]
            }
            self.by_name = {name: identity for identity, name in self.by_id.items()}
            unchanged = {cue for cue in self.by_name if self.by_name[cue] == previous.get(cue)}
            self.observed = {cue: on for cue, on in self.observed.items() if cue in unchanged}
            self.pending = {cue: p for cue, p in self.pending.items() if cue in unchanged}
            self.poll_queue = [identity for identity in self.by_id if identity != self.poll_current]
            return self.reconcile(powered) + (self._next_poll() if self.poll_current is None else [])
        if payload.startswith("QLC+API|getFunctionStatus|") and len(parts) > 2:
            cue, revision = self.poll_evidence or ("", 0)
            pending = self.pending.get(cue or "")
            if (
                cue
                and self.by_name.get(cue) == self.poll_current
                and parts[2] in ("Running", "Stopped")
                and (pending is None or pending.revision == revision)
            ):
                self.observed[cue] = parts[2] == "Running"
                self.pending.pop(cue, None)
                self._adopt(cue, powered)
            return self.reconcile(powered) + self._next_poll()
        if parts[0] == "FUNCTION" and len(parts) >= 3 and parts[1].isdigit() and parts[2] in ("Running", "Stopped"):
            cue = self.by_id.get(int(parts[1]), "")
            # Notifications have no command identity. Only fresh polls confirm
            # owned cues; delayed notifications cannot acknowledge a newer tap.
            if cue and cue not in self.desired:
                self.observed[cue] = parts[2] == "Running"
                self._adopt(cue, powered)
        return []

    def _adopt(self, cue: str, powered: bool) -> None:
        if not self.cue_powered(cue, powered) or not self.observed.get(cue):
            return
        for scene in self.config.scenes:
            layer = self.config.find_layer(scene.layer)
            assert layer is not None
            if scene.kind != "colour" or self.layer_cues(layer).intersection(self.desired):
                continue
            function = next((f for f in scene.functions if f.name.lower() == cue), None)
            if function:
                self.colour_preferences[scene.zone] = scene.id
                if function.choices is not None:
                    self.mixer_choices[scene.id] = function.choices.copy()
