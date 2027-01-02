"""Verify generated DMX behavior and offline integrity without running QLC."""

import shutil
import subprocess
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from test_mixer import dashboard

from stagebox.functions import integrity
from stagebox.workspace import channel_map, generate, patch_artnet_bulbs, read_xml, write_workspace

ROOT = Path(__file__).parents[2]
FIXTURES = ROOT / "files/qlcplus/fixtures"


@pytest.fixture
def workspace(tmp_path):
    path = tmp_path / "test.qxw"
    shutil.copy(ROOT / "files/qlcplus/demo.qxw", path)
    return path


def test_pillars_use_short_artnet_packets_for_tasmota_receive_buffer(workspace):
    root = read_xml(workspace)
    patch_artnet_bulbs(root, {"pillar-east": "192.0.2.10", "pillar-west": "192.0.2.11"}, "192.0.2.1")
    outputs = root.findall('Engine/InputOutputMap/Universe/Output[@Plugin="ArtNet"]/PluginParameters')
    assert [(output.get("outputIP"), output.get("outputUni")) for output in outputs] == [
        ("192.0.2.10", "0"),
        ("192.0.2.11", "0"),
    ]
    assert all(output.get("transmitMode") == "Partial" and output.get("UniverseChannels") == "6" for output in outputs)


def test_workspace_is_complete_and_generation_is_deterministic_preserving_unrelated_content(workspace):
    root = read_xml(workspace)
    engine = root.find("Engine")
    ET.SubElement(engine, "Function", ID="888", Type="Scene", Name="Operator scene")
    write_workspace(root, workspace)
    generate(dashboard(), workspace, FIXTURES)
    first = workspace.read_bytes()
    generate(dashboard(), workspace, FIXTURES)
    assert workspace.read_bytes() == first
    functions = read_xml(workspace).findall("Engine/Function")
    assert integrity(dashboard().functions, [f.get("Name") for f in functions]) == []
    assert next(f for f in functions if f.get("Name") == "Operator scene").get("ID") == "888"
    assert next(f for f in functions if f.get("Name") == "Stagebox stage brightness full").get("ID") == "0"
    assert len(functions) == 54


def test_brightness_and_colour_write_separate_channels_with_warm_stage_white(workspace):
    functions = {f.get("Name"): f for f in read_xml(workspace).findall("Engine/Function")}
    for name, values in (
        ("Stagebox stage brightness half", "0,127"),
        ("Stagebox stage brightness full", "0,255"),
        ("Stagebox stage colour white", "1,255,2,214,3,153"),
    ):
        entries = functions[name].findall("FixtureVal")
        assert {f.get("ID") for f in entries} == {"1", "9"}
        assert all(f.text == values for f in entries)
    assert {f.get("ID") for f in functions["Stagebox hall brightness full"].findall("FixtureVal")} == {
        "2",
        "3",
        "4",
        "5",
        "6",
        "7",
    }
    for function in dashboard().functions:
        if function.kind == "brightness":
            node = functions[function.name]
            assert node.find("Speed").attrib == {"FadeIn": "500", "FadeOut": "750", "Duration": "0"}
        if function.kind == "colour" and not function.choices:
            assert functions[function.name].find("Speed").attrib == {
                "FadeIn": "0",
                "FadeOut": "0",
                "Duration": "0",
            }
        if not function.choices:
            continue
        node = functions[function.name]
        assert node.findtext("FixtureGroup") == "0"
        props = {p.get("Name"): p.get("Value") for p in node.findall("Property")}
        assert props["order"].lower() == function.choices["order"]
        assert props["layout"].lower() == function.choices["layout"]
        if function.choices["palette"] == "spooky":
            assert {
                name[6:].lower() for name, value in props.items() if name.startswith("enable") and value == "On"
            } == {"red", "green", "warmwhite"}
        speed = node.find("Speed").attrib
        transition, duration = {
            ("slow", "fade"): (5000, 6500),
            ("slow", "snap"): (0, 1500),
            ("fast", "fade"): (400, 500),
            ("fast", "snap"): (0, 500),
        }[function.choices["speed"], function.choices["transition"]]
        assert speed == {"FadeIn": str(transition), "FadeOut": str(transition), "Duration": str(duration)}
        assert max(int(speed["FadeIn"]), int(speed["FadeOut"])) < int(speed["Duration"])


@pytest.mark.parametrize("problem", ["group", "shared", "definition", "mode", "channel"])
def test_unsupported_workspace_fails_without_modifying_it(workspace, tmp_path, problem):
    fixtures = tmp_path / "fixtures"
    shutil.copytree(FIXTURES, fixtures)
    root = read_xml(workspace)
    if problem == "group":
        root.find("Engine/FixtureGroup/Name").text = "Unknown"
    elif problem == "shared":
        root.find("Engine/FixtureGroup/Head").set("Fixture", "1")
    elif problem == "mode":
        root.find("Engine/Fixture/Mode").text = "Unknown"
    elif problem == "definition":
        (fixtures / "Stagebox-Demo-RGB.qxf").unlink()
    else:
        profile = read_xml(fixtures / "Stagebox-Demo-RGB.qxf")
        profile.find("Channel").set("Preset", "Unknown")
        ET.ElementTree(profile).write(fixtures / "Stagebox-Demo-RGB.qxf")
    write_workspace(root, workspace)
    before = workspace.read_bytes()
    with pytest.raises(ValueError):
        generate(dashboard(), workspace, fixtures)
    assert workspace.read_bytes() == before


def test_channel_mapping_uses_mode_metadata_instead_of_assuming_channel_order():
    fixture = read_xml(ROOT / "files/qlcplus/demo.qxw").find("Engine/Fixture")
    profile = read_xml(FIXTURES / "Stagebox-Demo-RGB.qxf")
    mode = profile.find("Mode")
    for node in mode.findall("Channel")[:4]:
        node.set("Number", str(3 - int(node.get("Number"))))
    assert channel_map(fixture, [profile]) == (3, 2, 1, 0)


def test_integrity_hook_reports_missing_and_duplicate_names_without_writing(workspace):
    root = read_xml(workspace)
    engine = root.find("Engine")
    missing = engine.find("Function")
    name = missing.get("Name")
    engine.remove(missing)
    duplicate = engine.find("Function")
    ET.SubElement(engine, "Function", duplicate.attrib)
    write_workspace(root, workspace)
    before = workspace.read_bytes()
    result = subprocess.run(
        [
            str(ROOT / ".venv/bin/python"),
            str(ROOT / "scripts/generate-colour-cycle-matrix-functions.py"),
            "--check",
            "--workspace",
            str(workspace),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert f"Missing function: {name}" in result.stderr
    assert "Duplicate function:" in result.stderr and "Regenerate with:" in result.stderr
    assert workspace.read_bytes() == before


def test_generates_independent_matrices_for_both_zone_groups(workspace):
    from stagebox.config import DashboardConfig

    data = dashboard().model_dump()
    data["zones"][0]["colours"].append({"id": "mix", "label": "Mixed", "mixer": {}})
    config = DashboardConfig.model_validate(data)
    generate(config, workspace, FIXTURES)
    functions = {node.get("Name"): node for node in read_xml(workspace).findall("Engine/Function")}
    assert len(functions) == 101
    for definition in config.functions:
        if definition.choices:
            assert functions[definition.name].findtext("FixtureGroup") == ("1" if definition.zone == "stage" else "0")


def test_integrity_hook_detects_and_generator_repairs_script_palette_drift(workspace, tmp_path):
    script = tmp_path / "cycle.js"
    original = (ROOT / "files/qlcplus/rgbscripts/selectable-colour-cycle.js").read_text()
    script.write_text(original.replace("0xff8800", "0xff7700"))
    command = [
        str(ROOT / ".venv/bin/python"),
        str(ROOT / "scripts/generate-colour-cycle-matrix-functions.py"),
        "--workspace",
        str(workspace),
        "--script",
        str(script),
    ]
    before = workspace.read_bytes(), script.read_bytes()
    result = subprocess.run([*command, "--check"], capture_output=True, text=True)
    assert result.returncode == 1
    assert "QLC script colours differ from the shared palette" in result.stderr
    assert (workspace.read_bytes(), script.read_bytes()) == before
    subprocess.run(command, check=True, capture_output=True)
    assert script.read_text() == original
    subprocess.run([*command, "--check"], check=True, capture_output=True)


def test_site_mixer_options_drive_generated_cues(workspace):
    from stagebox.config import DashboardConfig

    data = dashboard().model_dump()
    data["colourMixer"]["palettes"]["Rainbow"] = ["red", "orange", "yellow", "green", "cyan", "blue", "purple"]
    data["colourMixer"]["speeds"]["Medium"] = {"fadeMs": 2000, "holdMs": 500, "snapMs": 1000}
    data["zones"][1]["colours"][-1]["mixer"]["speed"] = "medium"
    config = DashboardConfig.model_validate(data)
    generate(config, workspace, FIXTURES)

    from stagebox.lighting import LightingService

    lighting = LightingService(config)
    lighting.mixer_choices["hall-mix"]["speed"] = "fast"
    lighting.reset_mixers(power_cycle=True)
    assert lighting.mixer_choices["hall-mix"]["speed"] == "medium"

    scene = config.find_scene("hall-mix")
    assert scene is not None and scene.defaults is not None
    name = scene.cue_for({**scene.defaults, "speed": "medium"})
    functions = {node.get("Name"): node for node in read_xml(workspace).findall("Engine/Function")}
    node = functions[name]
    assert node.find("Speed").attrib == {"FadeIn": "2000", "FadeOut": "2000", "Duration": "2500"}
    assert {prop.get("Name") for prop in node.findall("Property") if prop.get("Value") == "On"} == {
        "enableRed",
        "enableOrange",
        "enableYellow",
        "enableGreen",
        "enableCyan",
        "enableBlue",
        "enablePurple",
    }
