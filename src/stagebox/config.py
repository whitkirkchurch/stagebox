"""Canonical application defaults and atomic, validated configuration loading."""

import json
from functools import cached_property
from pathlib import Path
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StrictInt, TypeAdapter, model_validator

from stagebox.cycles import CYCLE_CHOICES, CYCLE_COLOURS, CYCLE_PALETTES
from stagebox.functions import Function, enumerate_functions

Identity = Annotated[str, Field(min_length=1)]
Identifier = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]*$")]
UNAVAILABLE_MESSAGE = "Lighting controls unavailable. Please contact a member of our team for help."
DEVICE_DEFAULTS = json.loads((Path(__file__).parent / "defaults.json").read_text())
BLUETOOTH_NAME = "Stagebox"


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, hide_input_in_errors=True)


class ButtonStyle(Model):
    buttonColor: str = "#be3030"
    textColor: str = "#f8f8f2"


class HelpStyle(ButtonStyle):
    buttonColor: str = "#be98f4"
    textColor: str = "#121218"


class Styles(Model):
    text: str = "#f8f8f2"
    activeText: str = "#121218"
    idle: str = "#3d3d48"
    active: str = "#73b6f8"
    powerOn: str = "#327935"
    layerOff: ButtonStyle = Field(default_factory=ButtonStyle)
    allOff: ButtonStyle = Field(default_factory=ButtonStyle)
    help: HelpStyle = Field(default_factory=HelpStyle)


class MixerOptions(Model):
    palette: str = "rainbow"
    order: str = "random"
    layout: str = "mixed"
    transition: str = "fade"
    speed: str = "fast"


class MixerSpeed(Model):
    fadeMs: Annotated[StrictInt, Field(gt=0)]
    holdMs: Annotated[StrictInt, Field(gt=0)]
    snapMs: Annotated[StrictInt, Field(gt=0)]


MixerLabel = Annotated[str, Field(pattern=r"^[A-Z][A-Za-z0-9-]*$")]


class ColourMixer(Model):
    palettes: Annotated[dict[MixerLabel, tuple[str, ...]], Field(min_length=1)] = Field(
        default_factory=lambda: dict(CYCLE_PALETTES)
    )
    speeds: Annotated[dict[MixerLabel, MixerSpeed], Field(min_length=1)] = Field(
        default_factory=lambda: {
            "Slow": MixerSpeed(fadeMs=5000, holdMs=1500, snapMs=1500),
            "Fast": MixerSpeed(fadeMs=400, holdMs=100, snapMs=500),
        }
    )

    @model_validator(mode="after")
    def valid_options(self) -> Self:
        for options in (self.palettes, self.speeds):
            if len({label.lower() for label in options}) != len(options):
                raise ValueError("mixer option names must be unique ignoring case")
        for colours in self.palettes.values():
            if not colours or len(set(colours)) != len(colours) or set(colours) - CYCLE_COLOURS.keys():
                raise ValueError("mixer palettes need distinct, supported colours")
        return self

    @property
    def choices(self) -> dict[str, tuple[str, ...]]:
        return {"palette": tuple(self.palettes), **CYCLE_CHOICES, "speed": tuple(self.speeds)}


class Brightness(Model):
    id: Identifier
    label: Identity
    level: Annotated[StrictInt, Field(gt=0, le=100)]


class Colour(Model):
    id: Identifier
    label: Identity
    rgb: (
        tuple[
            Annotated[StrictInt, Field(ge=0, le=255)],
            Annotated[StrictInt, Field(ge=0, le=255)],
            Annotated[StrictInt, Field(ge=0, le=255)],
        ]
        | None
    ) = None
    mixer: MixerOptions | None = None

    @model_validator(mode="after")
    def one_kind(self) -> Self:
        if (self.rgb is None) == (self.mixer is None):
            raise ValueError("a colour needs either rgb or mixer defaults")
        return self


class Zone(Model):
    id: Identifier
    label: Identity
    fixtureGroup: Identity
    requiresLightingPower: bool = True
    brightness: Annotated[list[Brightness], Field(min_length=1)]
    colours: Annotated[list[Colour], Field(min_length=1)]
    defaultColour: Identifier = "white"

    @model_validator(mode="after")
    def references(self) -> Self:
        ids = [item.id for item in self.brightness] + [item.id for item in self.colours]
        if len(ids) != len(set(ids)):
            raise ValueError("zone option identities must be unique")
        if len({item.level for item in self.brightness}) != len(self.brightness):
            raise ValueError("brightness percentages must be unique")
        if self.defaultColour not in {item.id for item in self.colours}:
            raise ValueError("unknown default colour")
        if sum(item.mixer is not None for item in self.colours) > 1:
            raise ValueError("only one mixer is supported per zone")
        return self


class Layer(Model):
    """Internal exclusivity boundary, derived from a zone."""

    id: str
    zone: str


class Scene(Model):
    """Internal selectable option; functions are supplied by the shared enumeration."""

    id: str
    label: str
    layer: str
    zone: str
    kind: str
    functions: list[Function]
    defaults: dict[str, str] | None = None

    @property
    def mixer(self) -> bool:
        return self.defaults is not None

    @property
    def cue(self) -> str:
        return self.cue_for(self.defaults)

    def cue_for(self, choices: dict[str, str] | None) -> str:
        return next(f.name for f in self.functions if f.choices == choices)


class PowerDevice(Model):
    name: Identity
    label: Identity
    topic: Identity
    lighting: bool = DEVICE_DEFAULTS["lighting"]
    heartbeatMs: Annotated[StrictInt, Field(ge=1000)] = DEVICE_DEFAULTS["heartbeatMs"]
    replyTimeoutMs: Annotated[StrictInt, Field(ge=1000)] = DEVICE_DEFAULTS["replyTimeoutMs"]

    @model_validator(mode="after")
    def reply_deadline(self) -> Self:
        if self.replyTimeoutMs > self.heartbeatMs:
            raise ValueError("replyTimeoutMs must not exceed heartbeatMs")
        return self


class PowerGroup(Model):
    name: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]+$")]
    label: Identity
    members: Annotated[list[str], Field(min_length=2)]
    delay_ms: Annotated[StrictInt, Field(gt=0)]


class DashboardConfig(Model):
    zones: Annotated[list[Zone], Field(min_length=1)]
    automaticLightingPower: bool = False
    lightingIdleSeconds: Annotated[StrictInt, Field(gt=0)] = 30
    helpUrl: str = ""
    qlcUnavailableMessage: str = UNAVAILABLE_MESSAGE
    styles: Styles = Field(default_factory=Styles)
    colourMixer: ColourMixer = Field(default_factory=ColourMixer)

    @model_validator(mode="after")
    def references(self) -> Self:
        if len({zone.id for zone in self.zones}) != len(self.zones):
            raise ValueError("zones need unique identities")
        if len({zone.fixtureGroup.casefold() for zone in self.zones}) != len(self.zones):
            raise ValueError("each zone needs a separate fixture group")
        self.helpUrl = self.helpUrl.strip()
        if self.helpUrl:
            TypeAdapter(HttpUrl).validate_python(self.helpUrl)
        self.qlcUnavailableMessage = self.qlcUnavailableMessage.strip() or UNAVAILABLE_MESSAGE
        for zone in self.zones:
            for colour in zone.colours:
                if colour.mixer is not None:
                    for field, options in self.colourMixer.choices.items():
                        if getattr(colour.mixer, field) not in (option.lower() for option in options):
                            raise ValueError(f"unsupported mixer {field} for zone {zone.id}")
        controls = [
            *(scene.id for scene in self.scenes),
            *(f"stop-{zone.id}" for zone in self.zones),
            "stop-all",
            "help",
        ]
        if len(set(controls)) != len(controls):
            raise ValueError("zone and option identities produce duplicate controls")
        return self

    @cached_property
    def functions(self) -> list[Function]:
        return list(enumerate_functions(self.zones, self.colourMixer.choices))

    @cached_property
    def independent_cues(self) -> frozenset[str]:
        independent = {zone.id for zone in self.zones if not zone.requiresLightingPower}
        return frozenset(f.name.lower() for f in self.functions if f.zone in independent)

    @cached_property
    def layers(self) -> list[Layer]:
        return [Layer(id=f"{zone.id}-{kind}", zone=zone.id) for zone in self.zones for kind in ("brightness", "colour")]

    @cached_property
    def scenes(self) -> list[Scene]:
        return [
            Scene(
                id=f"{zone.id}-{option.id}",
                label=option.label,
                zone=zone.id,
                layer=f"{zone.id}-{kind}",
                kind=kind,
                functions=[f for f in self.functions if f.zone == zone.id and f.option == option.id],
                defaults=option.mixer.model_dump() if isinstance(option, Colour) and option.mixer else None,
            )
            for zone in self.zones
            for kind, options in (
                ("brightness", sorted(zone.brightness, key=lambda b: b.level)),
                ("colour", zone.colours),
            )
            for option in options
        ]

    def find_scene(self, reference: str) -> Scene | None:
        reference = reference.strip()
        return next((scene for scene in self.scenes if scene.id == reference), None) or next(
            (scene for scene in self.scenes if reference in (scene.label, scene.cue)), None
        )

    def find_layer(self, reference: str) -> Layer | None:
        return next((layer for layer in self.layers if layer.id == reference.strip()), None)

    def layer_scenes(self, layer: Layer) -> list[Scene]:
        return [scene for scene in self.scenes if scene.layer == layer.id]


class MqttConfig(Model):
    host: str
    port: int
    username: str
    password: str = Field(repr=False)


class AudioConfig(Model):
    runtime_dir: Annotated[str, Field(pattern=r"^/[^\s]+$")]
    sink: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.-]+$")]
    music: str = "/usr/share/stagebox/Journey_To_Ascend.mp3"
    noise_dir: Annotated[str, Field(pattern=r"^/[^\s]+$")] = "/usr/share/stagebox"


class BluetoothConfig(Model):
    adapter: Annotated[str, Field(pattern=r"^hci[0-9]+$")] = "hci0"
    name: Annotated[str, Field(min_length=1, max_length=64)] = BLUETOOTH_NAME
    pairing_timeout: Annotated[int, Field(ge=30, le=300)] = 120


class SiteConfig(Model):
    pin: str = Field(default="", repr=False)
    powerDevices: list[PowerDevice] = Field(default_factory=list)
    powerGroups: list[PowerGroup] = Field(default_factory=list)
    mqtt: MqttConfig | None = None
    qlc_url: str | None = None
    qlc_dmx_recovery_script: str | None = None
    reboot_script: str | None = None
    blank_dismiss_script: str | None = None
    host_info_script: str | None = None
    audio: AudioConfig | None = None
    bluetooth: BluetoothConfig | None = None
    panel_health_script: str | None = None
    internet_check_urls: Annotated[list[Annotated[str, Field(pattern=r"^https://")]], Field(min_length=1)] = Field(
        default_factory=lambda: [
            "https://connectivitycheck.gstatic.com/generate_204",
            "https://cp.cloudflare.com/generate_204",
        ]
    )

    @model_validator(mode="after")
    def devices_and_groups(self) -> Self:
        names = [d.name for d in self.powerDevices]
        topics = [d.topic for d in self.powerDevices]
        if len(set(names)) != len(names) or len(set(topics)) != len(topics):
            raise ValueError("power devices need unique names/topics")
        used: set[str] = set()
        group_names: set[str] = set()
        devices = {d.name: d for d in self.powerDevices}
        for group in self.powerGroups:
            if group.name in names or group.name in group_names:
                raise ValueError("power groups need unique names")
            if not group.label.strip() or any(ord(c) < 32 or ord(c) == 127 for c in group.label):
                raise ValueError("power groups need valid labels")
            group_names.add(group.name)
            heartbeat: int | None = None
            for name in group.members:
                device = devices.get(name)
                if device is None or device.lighting or name in used or heartbeat not in (None, device.heartbeatMs):
                    raise ValueError(
                        "power group members must be distinct non-lighting devices with matching heartbeats"
                    )
                used.add(name)
                heartbeat = device.heartbeatMs
        if self.bluetooth is not None and self.audio is None:
            raise ValueError("Bluetooth requires the commissioned limited USB output")
        self.pin = self.pin.strip()
        return self


class Configuration:
    """Validate both files before publishing a replacement to the application."""

    def __init__(self, dashboard: DashboardConfig, site: SiteConfig) -> None:
        self.dashboard = dashboard
        self.site = site

    @classmethod
    def load(cls, dashboard_path: Path, site_path: Path) -> Self:
        return cls(
            DashboardConfig.model_validate(json.loads(dashboard_path.read_text())),
            SiteConfig.model_validate(json.loads(site_path.read_text())),
        )
