"""Offline QLC workspace generation; runtime control knows no DMX channels."""

import xml.etree.ElementTree as ET
from pathlib import Path

from stagebox.config import ColourMixer, DashboardConfig
from stagebox.cycles import CYCLE_COLOURS
from stagebox.functions import Function

NS = "http://www.qlcplus.org/Workspace"
ET.register_namespace("", NS)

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
    function: Function,
    identity: int,
    group: ET.Element,
    members: dict[int, tuple[int, int, int, int]],
    mixer: ColourMixer,
) -> ET.Element:
    node = ET.Element(
        "Function", ID=str(identity), Type="RGBMatrix" if function.choices else "Scene", Name=function.name
    )
    if function.choices:
        choices = function.choices
        speed = next(value for name, value in mixer.speeds.items() if name.lower() == choices["speed"])
        if choices["transition"] == "fade":
            transition = speed.fadeMs
            duration = transition + speed.holdMs
        else:
            transition = 0
            duration = speed.snapMs
        ET.SubElement(node, "Speed", FadeIn=str(transition), FadeOut=str(transition), Duration=str(duration))
        ET.SubElement(node, "Direction").text = "Forward"
        ET.SubElement(node, "RunOrder").text = "Loop"
        ET.SubElement(node, "Algorithm", Type="Script").text = "Selectable Colour Cycle"
        ET.SubElement(node, "Color", Index="0").text = "4294901760"
        ET.SubElement(node, "ControlMode").text = "RGB"
        ET.SubElement(node, "FixtureGroup").text = group.attrib["ID"]
        palette = next(colours for name, colours in mixer.palettes.items() if name.lower() == choices["palette"])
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
    generate_functions(config, root, fixtures)
    write_workspace(root, path)


def generate_functions(config: DashboardConfig, root: ET.Element, fixtures: Path) -> None:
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
        engine.insert(index, function_xml(function, identity, group, members, config.colourMixer))


def patch_artnet_bulbs(root: ET.Element, bulbs: dict[str, str], source_ip: str) -> None:
    """Patch each Tasmota bulb at DMX address 1 on its own unicast output."""
    engine = root.find("Engine")
    if engine is None:
        raise ValueError("Workspace has no Engine")
    mapping = engine.find("InputOutputMap")
    if mapping is None:
        mapping = ET.Element("InputOutputMap")
        engine.insert(0, mapping)
    if len(set(bulbs.values())) != len(bulbs) or source_ip in bulbs.values():
        raise ValueError("Each bulb must have a unique destination distinct from the QLC+ host")

    fixtures = engine.findall("Fixture")
    stale = {
        node.findtext("Name", "")
        for node in fixtures
        if node.findtext("Manufacturer") == "IoTorero" and node.findtext("Model") == "Tasmota RGBCW"
    } - bulbs.keys()
    if stale:
        raise ValueError(f"Remove obsolete bulb fixtures and outputs in QLC+ first: {', '.join(sorted(stale))}")
    universes = {node.attrib["ID"]: node for node in mapping.findall("Universe")}
    occupied_universes = {int(identity) for identity in universes}
    occupied_universes.update(int(node.findtext("Universe", "0")) for node in fixtures)
    next_universe = max(occupied_universes, default=-1) + 1
    next_fixture = max((int(node.findtext("ID", "-1")) for node in fixtures), default=-1) + 1
    bulb_ids = {}
    for name, destination in sorted(bulbs.items()):
        matches = [node for node in fixtures if node.findtext("Name") == name]
        if matches:
            fixture = matches[0]
            universe_id = fixture.findtext("Universe", "")
            universe = universes.get(universe_id)
            if (
                len(matches) != 1
                or fixture.findtext("Manufacturer") != "IoTorero"
                or fixture.findtext("Model") != "Tasmota RGBCW"
                or fixture.findtext("Mode") != "Art-Net"
                or fixture.findtext("Address") != "0"
                or fixture.findtext("Channels") not in ("5", "6")
                or universe is None
                or universe.get("Name") != name
                or any(node is not fixture and node.findtext("Universe") == universe_id for node in fixtures)
            ):
                raise ValueError(f"Existing patch conflicts with bulb {name}")
        else:
            if any(universe.get("Name") == name for universe in universes.values()):
                raise ValueError(f"Existing universe conflicts with bulb {name}")
            universe_id = str(next_universe)
            next_universe += 1
            universe = ET.SubElement(mapping, "Universe", Name=name, ID=universe_id)
            fixture = ET.Element("Fixture")
            for tag, value in (
                ("Manufacturer", "IoTorero"),
                ("Model", "Tasmota RGBCW"),
                ("Mode", "Art-Net"),
                ("ID", str(next_fixture)),
                ("Name", name),
                ("Universe", universe_id),
                ("Address", "0"),
                ("Channels", "6"),
            ):
                ET.SubElement(fixture, tag).text = value
            next_fixture += 1
            index = max(i for i, node in enumerate(engine) if node.tag in ("InputOutputMap", "Fixture")) + 1
            engine.insert(index, fixture)

        channels = fixture.find("Channels")
        assert channels is not None
        channels.text = "6"
        bulb_ids[name] = fixture.findtext("ID", "")
        output = universe.find("Output")
        if output is not None and (output.get("Plugin") != "ArtNet" or len(universe.findall("Output")) != 1):
            raise ValueError(f"Existing output conflicts with bulb {name}")
        if output is None:
            output = ET.SubElement(universe, "Output")
        output.attrib.update(Plugin="ArtNet", Name=source_ip, UID="", Line="0")
        parameters = output.find("PluginParameters")
        if parameters is None:
            parameters = ET.SubElement(output, "PluginParameters")
        # Tasmota's receive buffer cannot hold a full 512-slot ArtDmx packet.
        parameters.attrib.update(outputIP=destination, outputUni="0", transmitMode="Partial", UniverseChannels="6")

    groups = engine.findall("FixtureGroup")
    pillars = [group for group in groups if group.findtext("Name") == "Pillars"]
    if len(pillars) > 1:
        raise ValueError("Workspace contains duplicate Pillars fixture groups")
    if pillars:
        group = pillars[0]
        for head in group.findall("Head"):
            group.remove(head)
    else:
        group_id = max((int(group.attrib["ID"]) for group in groups), default=-1) + 1
        group = ET.Element("FixtureGroup", ID=str(group_id))
        ET.SubElement(group, "Name").text = "Pillars"
        index = max(i for i, node in enumerate(engine) if node.tag in ("Fixture", "FixtureGroup")) + 1
        engine.insert(index, group)
    size = group.find("Size")
    if size is None:
        size = ET.SubElement(group, "Size")
    size.attrib.update(X=str(len(bulb_ids)), Y="1")
    for index, name in enumerate(bulbs):
        ET.SubElement(group, "Head", X=str(index), Y="0", Fixture=bulb_ids[name]).text = "0"
