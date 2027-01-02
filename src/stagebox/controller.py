"""Application coordination: services decide; the runtime executes hardware commands."""

from collections.abc import Callable
from dataclasses import dataclass
from uuid import uuid4

from stagebox.audio_state import OutputReadiness, SoundReadiness
from stagebox.bluetooth import BluetoothService
from stagebox.clock import Clock, SystemClock
from stagebox.config import BLUETOOTH_NAME, Configuration
from stagebox.health import HealthService
from stagebox.lighting import LightingService
from stagebox.maintenance import PAGE_PATHS, MaintenanceSession
from stagebox.power import PowerService
from stagebox.presentation import DashboardModel
from stagebox.state import HardwareCommand

SESSION_IDLE_MS = 3_600_000
SESSION_LIMIT = 64


class SessionCapacityError(RuntimeError):
    """All dashboard session slots are held by active clients."""


@dataclass
class ClientSession:
    maintenance: MaintenanceSession
    last_seen: int
    active_streams: int = 0


class Controller:
    def __init__(self, config: Configuration, clock: Clock | None = None) -> None:
        self.config = config
        self.clock = clock or SystemClock()
        self.lighting = LightingService(config.dashboard, self.clock)
        self.power = PowerService(config.site, self.lighting, self.clock)
        self.output_state = OutputReadiness()
        self.health = HealthService(self.lighting, self.power, self.output_state)
        # PipeWire outlives this process and may retain the shutdown gain.
        self.sound_state = SoundReadiness(
            self.power, self.output_state, self.health, muted=config.site.audio is not None
        )
        self.model = DashboardModel(self.lighting, self.power, self.health)
        self.sessions: dict[str, ClientSession] = {}
        self.blanked = False
        self.revision = 0
        self.emit: Callable[[list[HardwareCommand]], None] = lambda commands: None
        self.host_action: Callable[[str], None] = lambda action: None
        self.discard_queued: Callable[[], None] = lambda: None
        self.audio_action: Callable[[str], None] = lambda action: None
        self.audio_shutdown_device = ""
        self.sound_shutdown: Callable[[str], None] = self.finish_audio_shutdown
        self.audio_playing = False
        self.audio_message = ""
        self.bluetooth = BluetoothService(
            self.changed,
            config.site.bluetooth.pairing_timeout if config.site.bluetooth else 120,
            config.site.bluetooth.name if config.site.bluetooth else BLUETOOTH_NAME,
            can_connect=lambda: self.sound_state.can_connect(),
            can_play=lambda: self.sound_state.can_play(),
            can_control=lambda: not self.power.audio_hold,
        )
        if config.site.bluetooth:
            self.bluetooth.message = "Starting the Pi Bluetooth receiver…"
        self._help = self.model.help()

    def changed(self) -> None:
        self.revision += 1

    @property
    def audio_muted(self) -> bool:
        return self.sound_state.muted

    @audio_muted.setter
    def audio_muted(self, muted: bool) -> None:
        self.sound_state.muted = muted

    def session(self, identity: str | None) -> tuple[str, MaintenanceSession]:
        now = self.clock.elapsed_ms()
        for key in list(self.sessions):
            if not self.sessions[key].active_streams and now - self.sessions[key].last_seen > SESSION_IDLE_MS:
                del self.sessions[key]
        if identity not in self.sessions:
            if len(self.sessions) >= SESSION_LIMIT:
                inactive = [key for key, client in self.sessions.items() if not client.active_streams]
                if not inactive:
                    raise SessionCapacityError("Dashboard connection limit reached")
                oldest = min(inactive, key=lambda key: self.sessions[key].last_seen)
                del self.sessions[oldest]
            identity = str(uuid4())
            maintenance = MaintenanceSession(self.clock)
            maintenance.page = "Home"
            self.sessions[identity] = ClientSession(maintenance, now)
        assert identity is not None
        client = self.sessions[identity]
        client.last_seen = now
        return identity, client.maintenance

    def snapshot(self, session: MaintenanceSession) -> dict[str, object]:
        page = "Wake shield" if self.blanked and session.kiosk else session.page
        health = self.health.report()
        return {
            "revision": self.revision,
            "page": page,
            "paths": PAGE_PATHS,
            "sections": self.model.sections(),
            "lightingSections": self.model.sections("Lighting"),
            "mixerSections": self.model.mixer_sections(session.mixer_scene),
            "soundSections": self.model.sections("Sound"),
            "connected": self.lighting.connected,
            "health": health,
            "availability": self.health.availability(health),
            "pinOpen": session.pin_open,
            "pinDisplay": "•" * len(session.pin_draft) or "Enter PIN",
            "hostInfo": session.host_info,
            "bluetooth": {
                "name": self.bluetooth.name,
                **self.bluetooth.snapshot(),
                "powerReady": self.power.sound_ready,
            },
            "audioShutdown": self.power.audio_hold,
            "audioTest": {
                "configured": self.config.site.audio is not None,
                "playing": self.audio_playing,
                "message": self.audio_message,
            },
            "help": self._help,
            "unavailableMessage": self.config.dashboard.qlcUnavailableMessage,
        }

    def replace_config(self, config: Configuration) -> None:
        # A replacement is fully validated before any live references change.
        previous_site = self.config.site
        self.config = config
        self.lighting.config = config.dashboard
        if config.site.qlc_dmx_recovery_script != previous_site.qlc_dmx_recovery_script:
            self.lighting.dmx_status = "healthy"
            self.lighting.dmx_detail = "DMX output monitor is starting."
        for identity, changed in (
            ("dmx", config.site.qlc_dmx_recovery_script != previous_site.qlc_dmx_recovery_script),
            ("audio", config.site.audio != previous_site.audio),
            ("panel", config.site.panel_health_script != previous_site.panel_health_script),
            ("internet", config.site.internet_check_urls != previous_site.internet_check_urls),
        ):
            if changed:
                self.health.observations.pop(identity, None)
        previous_preferences = self.lighting.colour_preferences
        previous_choices = self.lighting.mixer_choices
        self.lighting.reset_mixers()
        mixer_options = config.dashboard.colourMixer.choices
        for scene_id, defaults in self.lighting.mixer_choices.items():
            saved = previous_choices.get(scene_id, {})
            defaults.update(
                (field, option.lower())
                for field, options in mixer_options.items()
                for option in options
                if saved.get(field) == option.lower()
            )
        for zone in config.dashboard.zones:
            preference = previous_preferences.get(zone.id)
            selected = config.dashboard.find_scene(preference) if preference else None
            if selected and selected.zone == zone.id and selected.kind == "colour":
                self.lighting.colour_preferences[zone.id] = selected.id
        old_states, connected = self.power.states, self.power.connected
        self.power = PowerService(config.site, self.lighting, self.clock)
        self.power.connected = connected
        self.power.states.update({name: state for name, state in old_states.items() if name in self.power.states})
        self.health.power = self.power
        self.sound_state = SoundReadiness(self.power, self.output_state, self.health, muted=self.audio_muted)
        self.model = DashboardModel(self.lighting, self.power, self.health)
        self._help = self.model.help()
        self.changed()

    def qlc_link(self, connected: bool) -> None:
        if not connected:
            self.discard_queued()
        self.emit(list(self.lighting.link(connected)))
        for client in self.sessions.values():
            client.maintenance.controller(connected)
        self.changed()

    def qlc_report(self, payload: str) -> None:
        self.emit(list(self.lighting.report(payload, self.power.powered, self.clock.wall_ms())))
        self.changed()

    def mqtt_link(self, connected: bool) -> None:
        self.power.link(connected)
        self.changed()

    def mqtt_report(self, topic: str, payload: str, retained: bool) -> None:
        self.power.report(topic, payload, retained)
        self.changed()

    def tick(self) -> None:
        self.emit(self.power.tick())
        self.emit(list(self.lighting.reconcile(self.power.powered)))
        self.changed()

    def blank(self, enabled: bool) -> None:
        self.blanked = enabled
        if not enabled:
            for client in self.sessions.values():
                if client.maintenance.kiosk:
                    client.maintenance.page = "Home"
        self.changed()

    def request_audio_shutdown(self, device: str) -> None:
        if self.power.audio_hold:
            if not device:
                self.audio_shutdown_device = ""
            return
        self.audio_shutdown_device = device
        self.power.audio_hold = True
        self.audio_message = "Fading output before shutdown…"
        self.sound_shutdown(device)

    def finish_audio_shutdown(self, device: str) -> None:
        self.power.audio_hold = False
        if device:
            group = next((g for g in self.config.site.powerGroups if g.name == device), None)
            if group:
                state = self.power.groups.reconcile(group)
                if state.desired:
                    self.power.groups.begin(group, False)
                self.emit(list(self.power.groups.commands(group)))
            elif device in self.power.states:
                self.power.states[device].desired = False
                self.emit(self.power.publish(device))
        else:
            self.emit(self.power.all_off(lighting=False))
        self.changed()

    def action(self, session: MaintenanceSession, intent: dict[str, str]) -> bool:
        action = intent.get("action", "")
        if self.blanked and session.kiosk and action != "wake":
            return False
        if action in ("openMixer", "setMixerOption"):
            field, value = intent.get("field", ""), intent.get("value", "")
            if action == "setMixerOption" and not field:
                return False
            scene = self.config.dashboard.find_scene(intent.get("scene", ""))
            if scene is None or not scene.mixer:
                return False
            accepted, commands = self.lighting.mixer_action(
                scene.id,
                self.power.powered,
                field if action == "setMixerOption" else "",
                value if action == "setMixerOption" else "",
            )
            if not accepted and (
                action != "openMixer" or not self.lighting.ready or self.model.lighting_disabled_reason(scene.zone)
            ):
                return False
            self.emit(list(commands))
            if action == "openMixer":
                session.mixer_scene = scene.id
                session.page = "Colour mixer"
        elif action in ("startScene", "stopScene", "stopLayer", "stopAll"):
            config = self.config.dashboard
            reference = intent.get("layer" if action == "stopLayer" else "scene", "")
            scene = config.find_scene(reference)
            layer = config.find_layer(reference)
            zone = scene.zone if scene else layer.zone if layer else reference
            if action == "stopAll" and config.automaticLightingPower:
                self.emit(self.power.all_off(audio=False))
                self.changed()
                return True
            safe_stop = config.automaticLightingPower and action in ("stopScene", "stopLayer")
            if not safe_stop and self.model.lighting_disabled_reason(zone):
                return False
            if action == "startScene" and scene and scene.mixer:
                accepted, mixer_commands = self.lighting.mixer_action(scene.id, self.power.powered)
                if not accepted:
                    return False
                self.emit(list(mixer_commands))
                self.changed()
                return True
            self.emit(list(self.lighting.action(action, reference, self.power.powered, safety_stops=safe_stop)))
            self.emit(self.power.sync_lighting_power())
        elif action == "allPowerOff":
            self.emit(self.power.all_off(audio=False))
            self.request_audio_shutdown("")
        elif action in ("sound", "lights"):
            session.page = "Sound" if action == "sound" else "Lighting"
        elif action == "togglePower":
            name = intent.get("device", "")
            group = next((g for g in self.config.site.powerGroups if g.name == name), None)
            sound_device = next(
                (
                    d
                    for d in self.config.site.powerDevices
                    if d.name == name and not d.lighting and not self.power.groups.member_of(d.name)
                ),
                None,
            )
            if (group or sound_device) and self.power.audio_hold:
                return False
            group_status = self.power.groups.status(group) if group else None
            if group_status and not self.power.groups.can_toggle(group_status):
                return False
            turning_off = (
                bool(group_status["actual"]) if group_status else bool(sound_device and self.power.status(name).ready)
            )
            if turning_off:
                self.request_audio_shutdown(name)
            else:
                self.emit(self.power.toggle(name))
        elif action.startswith("bluetooth"):
            if action == "bluetoothForgetAll" and not (session.authorized and session.page == "Maintenance"):
                return False
            return self.bluetooth.action(action)
        elif action == "showHelp":
            session.page = "Help"
        elif action == "home":
            session.cancel_pin()
            session.authorized = False
        elif action == "openPin":
            session.open_pin()
        elif action == "pinDigit":
            digit = intent.get("digit", "")
            if session.pin_open and digit in "0123456789" and len(digit) == 1 and len(session.pin_draft) < 8:
                session.pin_draft += digit
        elif action == "pinClear":
            session.pin_draft = ""
        elif action == "pinCancel":
            session.cancel_pin()
        elif action == "pinSubmit":
            session.verify(session.pin_draft, self.config.site.pin)
            if session.authorized:
                self.host_action("info")
        elif action == "restartConfirm" and session.authorized:
            session.page = "Restart confirm"
        elif (
            action == "qlcRestartConfirm"
            and session.authorized
            and session.page == "Maintenance"
            and self.config.site.qlc_dmx_recovery_script
        ):
            session.page = "QLC restart confirm"
        elif action == "showChecks" and session.authorized:
            session.page = "System checks"
        elif action == "maintenance" and session.authorized:
            session.page = "Maintenance"
        elif (
            action
            in (
                "audioTest",
                "audioTestLeft",
                "audioTestRight",
                "audioTestCentre",
                "audioTestBoth",
                "audioTestMusic",
                "audioStop",
            )
            and session.authorized
            and session.page == "Maintenance"
        ):
            if self.config.site.audio is None or (action != "audioStop" and self.power.audio_hold):
                return False
            if action == "audioStop":
                self.audio_playing = False
            else:
                channel = {
                    "audioTestLeft": "left",
                    "audioTestRight": "right",
                    "audioTestCentre": "centre",
                    "audioTestBoth": "both",
                    "audioTest": "both",
                    "audioTestMusic": "music",
                }[action]
                self.audio_playing = True
                if channel == "music":
                    self.audio_message = "Playing the reference test music clip."
                else:
                    self.audio_message = f"Playing {channel} white-noise test for 10 seconds."
            self.audio_action(action)
        elif action == "restartCancel" and session.authorized:
            session.page = "Maintenance"
        elif action == "qlcRestartCancel" and session.authorized and session.page == "QLC restart confirm":
            session.page = "Maintenance"
        elif (
            action == "qlcRestart"
            and session.authorized
            and session.page == "QLC restart confirm"
            and self.config.site.qlc_dmx_recovery_script
        ):
            session.page = "System checks"
            self.host_action("qlcRestart")
        elif action == "reboot" and session.authorized and session.page == "Restart confirm":
            session.authorized = False
            self.host_action("reboot")
        elif action == "wake":
            self.blank(False)
            self.host_action("wake")
        else:
            return False
        self.changed()
        return True
