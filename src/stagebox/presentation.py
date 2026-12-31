"""One public control model consumed by every dashboard client."""

import base64
import io
from typing import NotRequired, TypedDict

import qrcode
from qrcode.image.pil import PilImage

from stagebox.config import PowerDevice, PowerGroup
from stagebox.cycles import CYCLE_COLOURS
from stagebox.health import HealthService
from stagebox.lighting import LightingService
from stagebox.power import PowerService


class Button(TypedDict):
    id: str
    label: str
    intent: dict[str, str]
    color: str
    textColor: str
    enabled: bool
    active: NotRequired[bool]
    disabledReason: NotRequired[str]
    swatches: NotRequired[list[str]]
    ariaLabel: NotRequired[str]
    borderColor: NotRequired[str]
    feedback: NotRequired[str]


class Section(TypedDict):
    id: str
    title: str
    buttons: list[Button]
    zone: NotRequired[str]
    zoneLabel: NotRequired[str]


def power_label(state: dict[str, object]) -> str:
    if not state["reachable"]:
        return "Unreachable"
    if state.get("preFail"):
        return "Retrying"
    if state.get("transition"):
        return "Powering on" if state["desired"] else "Powering off"
    if state["actual"] is None:
        return "Unknown"
    if state["desired"] != state["actual"]:
        return "Powering on" if state["desired"] else "Powering off"
    return "Turn power off" if state["actual"] else "Turn power on"


class DashboardModel:
    def __init__(self, lighting: LightingService, power: PowerService, health: HealthService) -> None:
        self.lighting = lighting
        self.power = power
        self.health_service = health

    def sections(self, page: str | None = None) -> list[Section]:
        lighting, power = self.lighting, self.power
        cfg, styles = lighting.config, lighting.config.styles
        sections: list[Section] = []
        supplies: list[PowerDevice | PowerGroup] = [
            *power.site.powerGroups,
            *(
                d
                for d in power.site.powerDevices
                if not power.groups.member_of(d.name) and not (d.lighting and cfg.automaticLightingPower)
            ),
        ]
        if page is not None:
            supplies = [d for d in supplies if (isinstance(d, PowerDevice) and d.lighting) == (page == "Lighting")]
        total = len(supplies)
        if supplies:
            buttons: list[Button] = []
            for device in supplies:
                grouped = isinstance(device, PowerGroup)
                if grouped:
                    group = next(g for g in power.site.powerGroups if g.name == device.name)
                    state = power.groups.status(group)
                    enabled = power.groups.can_toggle(state)
                else:
                    s = power.status(device.name)
                    state = dict(s.public())
                    enabled = s.reachable and not s.preFail and not s.unsettled and not power.off_blocked(device.name)
                if power.audio_hold and (isinstance(device, PowerGroup) or not device.lighting):
                    enabled = False
                turning_off = enabled and state["actual"] is True
                label = (device.label + ": " if total > 1 else "") + power_label(state)
                buttons.append(
                    {
                        "id": "power-" + device.name,
                        "label": label,
                        "intent": {"action": "togglePower", "device": device.name},
                        "color": styles.powerOn if enabled and not turning_off else styles.idle,
                        "borderColor": styles.allOff.buttonColor if turning_off else "",
                        "textColor": styles.allOff.textColor if turning_off else styles.text,
                        "enabled": enabled,
                    }
                )
            sections.append({"id": "power", "title": "Power", "buttons": buttons})
        if page == "Sound":
            return sections
        reason = self.lighting_disabled_reason()
        all_off_enabled = cfg.automaticLightingPower or not reason
        for zone in cfg.zones:
            reason = self.lighting_disabled_reason(zone.id)
            enabled = not reason
            automatic_supply = cfg.automaticLightingPower and zone.requiresLightingPower
            for kind in ("brightness", "colour"):
                if kind == "colour" and len(zone.colours) == 1 and zone.colours[0].mixer is None:
                    continue
                layer = cfg.find_layer(f"{zone.id}-{kind}")
                assert layer is not None
                buttons = []
                if kind == "brightness":
                    active = not lighting.zone_on(zone.id)
                    buttons.append(
                        {
                            "id": "stop-" + zone.id,
                            "label": "Off",
                            "intent": {"action": "stopLayer", "layer": zone.id},
                            "color": styles.active if active else styles.idle,
                            "borderColor": styles.layerOff.buttonColor,
                            "textColor": styles.activeText if active else styles.layerOff.textColor,
                            "enabled": enabled or cfg.automaticLightingPower,
                            "active": active,
                            "disabledReason": reason,
                        }
                    )
                for scene in cfg.layer_scenes(layer):
                    active = lighting.scene_active(scene)
                    available = lighting.scene_cue(scene).lower() in lighting.by_name
                    if kind == "brightness":
                        preference = cfg.find_scene(lighting.colour_preferences[zone.id])
                        assert preference is not None
                        available = available and lighting.scene_cue(preference).lower() in lighting.by_name
                    buttons.append(
                        {
                            "id": scene.id,
                            "label": scene.label,
                            "intent": {"action": "openMixer" if scene.mixer else "startScene", "scene": scene.id},
                            "color": styles.active if active else styles.idle,
                            "textColor": styles.activeText if active else styles.text,
                            "enabled": enabled and (available or scene.mixer),
                            "active": active,
                            "disabledReason": reason
                            or ("This scene is unavailable at the lighting controller." if not available else ""),
                        }
                    )
                    if kind == "brightness" and automatic_supply:
                        buttons[-1]["feedback"] = self.start_feedback() if active and not power.powered else ""
                for control in buttons:
                    control["ariaLabel"] = f"{zone.label} {kind} {control['label']}".lower()
                sections.append(
                    {
                        "id": layer.id,
                        "title": kind.capitalize(),
                        "buttons": buttons,
                        "zone": zone.id,
                        "zoneLabel": zone.label,
                    }
                )
        if page == "Lighting":
            return sections
        buttons = [
            {
                "id": "stop-all",
                "label": "All off",
                "intent": {"action": "stopAll"},
                "color": styles.idle,
                "borderColor": styles.allOff.buttonColor,
                "textColor": styles.allOff.textColor,
                "enabled": all_off_enabled,
            },
            {
                "id": "help",
                "label": "Help",
                "intent": {"action": "showHelp"},
                "color": styles.help.buttonColor,
                "textColor": styles.help.textColor,
                "enabled": True,
            },
        ]
        sections.append({"id": "all", "title": "", "buttons": buttons})
        return sections

    def start_feedback(self) -> str:
        if any(not self.power.status(d.name).healthy for d in self.power.site.powerDevices if d.lighting):
            return "Retrying…"
        return "Starting…"

    def zone_requires_power(self, zone: str) -> bool:
        return next((z.requiresLightingPower for z in self.lighting.config.zones if z.id == zone), True)

    def lighting_disabled_reason(self, zone: str = "") -> str:
        lighting, power = self.lighting, self.power
        if lighting.dmx_status == "recovering":
            return "Lighting controller is recovering from a DMX output fault. Please wait."
        if lighting.dmx_status == "failed":
            return "DMX output failed. Lighting controls are unavailable; please ask a member of our team for help."
        if not lighting.output_available:
            return "DMX output verification is unavailable. Please wait for a fresh check."
        if not lighting.connected:
            return "Lighting controller disconnected."
        if not lighting.ready:
            return "Lighting controller is preparing the scene controls."
        if power.powered or lighting.config.automaticLightingPower or not self.zone_requires_power(zone):
            return ""
        supplies = [power.status(d.name) for d in power.site.powerDevices if d.lighting]
        if any(not s.reachable for s in supplies):
            return "Lighting power supply unreachable. Please ask a member of our team for help."
        if any(s.preFail for s in supplies):
            return "Lighting power supply is not responding. Retrying."
        if any(s.unsettled for s in supplies):
            return "Waiting for lighting power to settle."
        return "Turn lighting power on to use scene controls."

    def mixer_sections(self, reference: str) -> list[Section]:
        scene = self.lighting.config.find_scene(reference)
        if scene is None or not scene.mixer:
            return []
        reason = self.lighting_disabled_reason(scene.zone)
        choices = self.lighting.mixer_choices[scene.id]
        styles = self.lighting.config.styles
        sections: list[Section] = []
        labels = {("layout", "Mixed"): "Individual"}
        if not any(name.lower() == "festive" for name in self.lighting.config.colourMixer.palettes):
            labels["palette", "Spooky"] = "Festive"
        mixer = self.lighting.config.colourMixer
        for field, options in mixer.choices.items():
            buttons: list[Button] = []
            for option in options:
                value = option.lower()
                target = scene.cue_for({**choices, field: value})
                available = target.lower() in self.lighting.by_name
                active = choices[field] == value
                buttons.append(
                    {
                        "id": f"mixer-{scene.id}-{field}-{value}",
                        "label": labels.get((field, option), option),
                        "intent": {"action": "setMixerOption", "scene": scene.id, "field": field, "value": value},
                        "color": styles.active if active else styles.idle,
                        "textColor": styles.activeText if active else styles.text,
                        "enabled": not reason and available,
                        "active": active,
                        "disabledReason": reason
                        or (
                            "This colour combination is unavailable at the lighting controller."
                            if not available
                            else ""
                        ),
                    }
                )
                if field == "palette":
                    buttons[-1]["swatches"] = [CYCLE_COLOURS[colour] for colour in mixer.palettes[option]]
            sections.append({"id": f"mixer-{field}", "title": field.capitalize(), "buttons": buttons})
        return sections

    def health(self) -> dict[str, object]:
        age = self.power.clock.wall_ms() - self.lighting.last_rx if self.lighting.last_rx is not None else None
        return {
            **self.health_service.report(),
            "qlcWebSocket": self.lighting.connected,
            "qlcLastRxAgeMs": age,
            "power": {name: self.power.status(name).public() for name in self.power.states},
            "powerGroups": {g.name: self.power.groups.status(g) for g in self.power.site.powerGroups},
        }

    def help(self) -> dict[str, str]:
        url = self.lighting.config.helpUrl
        if not url:
            return {"helpUrl": "", "qrDataUrl": ""}
        qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=2)
        qr.add_data(url)
        qr.make(fit=True)
        out = io.BytesIO()
        qr.make_image(image_factory=PilImage, fill_color="black", back_color="white").save(out)
        return {"helpUrl": url, "qrDataUrl": "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()}
