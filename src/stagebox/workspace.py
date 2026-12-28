"""Offline QLC workspace generation; runtime control knows no DMX channels."""

import xml.etree.ElementTree as ET
from pathlib import Path

from stagebox.config import DashboardConfig
from stagebox.cycles import CYCLE_COLOURS, CYCLE_PALETTES
from stagebox.functions import Function

NS = "http://www.qlcplus.org/Workspace"
ET.register_namespace("", NS)

SLOW_SEQUENCE_DURATION_MS = 1500  # 40 BPM
FAST_SEQUENCE_DURATION_MS = 500  # 120 BPM
BRIGHTNESS_FADE_IN_MS = 500
BRIGHTNESS_FADE_OUT_MS = 750


def read_xml(path: Path) -> ET.Element:
    root = ET.parse(path, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))).getroot()
    # Both .qxw and .qxf have a default namespace. Work on local tag names.
    for node in root.iter():
        if isinstance(node.tag, str):
            node.tag = node.tag.rsplit("}", 1)[-1]
    return root


def write_workspace(root: ET.Element, path: Path) -> None:
    root.set("xmlns", NS)
    ET.indent(root, space=" ")
    text = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE Workspace>\n' + ET.tostring(root, encoding="unicode") + "\n"
    )
    temporary = path.with_suffix(".tmp")
    temporary.write_text(text)
    temporary.replace(path)


def channel_map(fixture: ET.Element, definitions: list[ET.Element]) -> tuple[int, int, int, int]:
    profiles = [
        profile
        for profile in definitions
        if all(profile.findtext(key) == fixture.findtext(key) for key in ("Manufacturer", "Model"))
    ]
    label = f"{fixture.findtext('Manufacturer')} {fixture.findtext('Model')} / {fixture.findtext('Mode')}"
    if len(profiles) != 1:
        raise ValueError(f"Expected one fixture definition for {label}; found {len(profiles)}")
    profile = profiles[0]
    modes = [mode for mode in profile.findall("Mode") if mode.get("Name") == fixture.findtext("Mode")]
    if len(modes) != 1 or len(modes[0].findall("Head")) > 1:
        raise ValueError(f"Unsupported fixture mode: {label}")
    channels = []
    for preset in ("IntensityMasterDimmer", "IntensityRed", "IntensityGreen", "IntensityBlue"):
        names = {channel.get("Name") for channel in profile.findall("Channel") if channel.get("Preset") == preset}
        matches = [int(channel.attrib["Number"]) for channel in modes[0].findall("Channel") if channel.text in names]
        if len(matches) != 1:
            raise ValueError(f"Expected one {preset} channel for {label}")
        channels.append(matches[0])
    if len(set(channels)) != 4 or any(
        channel < 0 or channel >= int(fixture.findtext("Channels", "0")) for channel in channels
    ):
        raise ValueError(f"Invalid channel mapping for {label}")
    return channels[0], channels[1], channels[2], channels[3]


def function_xml(
    function: Function, identity: int, group: ET.Element, members: dict[int, tuple[int, int, int, int]]
) -> ET.Element:
    node = ET.Element(
        "Function", ID=str(identity), Type="RGBMatrix" if function.choices else "Scene", Name=function.name
    )
    if function.choices:
        choices = function.choices
        slow, fade = choices["speed"] == "slow", choices["transition"] == "fade"
        duration = SLOW_SEQUENCE_DURATION_MS if slow else FAST_SEQUENCE_DURATION_MS
        transition = (5000 if slow else 500) if fade else 0
        ET.SubElement(node, "Speed", FadeIn=str(transition), FadeOut=str(transition), Duration=str(duration))
        ET.SubElement(node, "Direction").text = "Forward"
        ET.SubElement(node, "RunOrder").text = "Loop"
        ET.SubElement(node, "Algorithm", Type="Script").text = "Selectable Colour Cycle"
        ET.SubElement(node, "Color", Index="0").text = "4294901760"
        ET.SubElement(node, "ControlMode").text = "RGB"
        ET.SubElement(node, "FixtureGroup").text = group.attrib["ID"]
        palette = next(colours for name, colours in CYCLE_PALETTES.items() if name.lower() == choices["palette"])
        props = {
            "enable" + colour[0].upper() + colour[1:]: "On" if colour in palette else "Off" for colour in CYCLE_COLOURS
        }
        props.update({"order": choices["order"].capitalize(), "layout": choices["layout"].capitalize()})
        for key, value in sorted(props.items()):
            ET.SubElement(node, "Property", Name=key, Value=value)
    else:
        if function.kind == "brightness":
            fade_in, fade_out = BRIGHTNESS_FADE_IN_MS, BRIGHTNESS_FADE_OUT_MS
        else:
            fade_in = fade_out = 0
        ET.SubElement(node, "Speed", FadeIn=str(fade_in), FadeOut=str(fade_out), Duration="0")
        for fixture, channels in members.items():
            values = (
                [(channels[0], function.level * 255 // 100)]
                if function.level is not None
                else list(zip(channels[1:], function.rgb or (), strict=True))
            )
            ET.SubElement(node, "FixtureVal", ID=str(fixture)).text = ",".join(
                str(value) for pair in values for value in pair
            )
    return node


def generate(config: DashboardConfig, path: Path, fixtures: Path) -> None:
    root = read_xml(path)
    engine = root.find("Engine")
    if engine is None:
        raise ValueError("Workspace has no Engine")
    definitions = [read_xml(file) for file in sorted(fixtures.glob("*.qxf"))]
    existing = engine.findall("Function")
    identities = [int(node.attrib["ID"]) for node in existing]
    if len(set(identities)) != len(identities):
        raise ValueError("Workspace contains duplicate function IDs")
    by_name: dict[str, ET.Element] = {}
    for node in existing:
        key = node.attrib["Name"].casefold()
        if key in by_name:
            raise ValueError(f"Workspace contains duplicate function name: {key}")
        by_name[key] = node
    next_id = max(identities, default=-1) + 1
    bindings = {}
    occupied: set[int] = set()
    for zone in config.zones:
        groups = [g for g in engine.findall("FixtureGroup") if g.findtext("Name") == zone.fixtureGroup]
        if len(groups) != 1:
            raise ValueError(f"Expected one QLC fixture group named {zone.fixtureGroup}")
        group = groups[0]
        members = {}
        for head in group.findall("Head"):
            identity = int(head.attrib["Fixture"])
            if identity in occupied or head.text != "0":
                raise ValueError(f"Fixture {identity} is shared between groups, duplicated or uses an unsupported head")
            matches = [fixture for fixture in engine.findall("Fixture") if fixture.findtext("ID") == str(identity)]
            if len(matches) != 1:
                raise ValueError(f"Unknown or duplicate fixture {identity} in {zone.fixtureGroup}")
            occupied.add(identity)
            members[identity] = channel_map(matches[0], definitions)
        if not members:
            raise ValueError(f"Empty fixture group: {zone.fixtureGroup}")
        bindings[zone.id] = (group, members)
    expected = {function.name.casefold() for function in config.functions}
    for node in existing:
        if node.attrib["Name"].startswith("Stagebox ") and node.attrib["Name"].casefold() not in expected:
            raise ValueError(
                f"Obsolete generated function {node.attrib['Name']}; remove it and its references in QLC first"
            )
    for function in config.functions:
        previous = by_name.get(function.name.casefold())
        if previous is not None:
            identity = int(previous.attrib["ID"])
            index = list(engine).index(previous)
            engine.remove(previous)
        else:
            identity, next_id = next_id, next_id + 1
            index = next((i for i, node in enumerate(engine) if node.tag in ("Monitor", "VideoCapture")), len(engine))
        group, members = bindings[function.zone]
        engine.insert(index, function_xml(function, identity, group, members))
    write_workspace(root, path)
