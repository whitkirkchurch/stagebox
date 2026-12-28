"""Independent brightness/colour state and preference-only changes while Off."""

import pytest
from fastapi.testclient import TestClient
from test_mixer import commands, dashboard, mixer_controller, poll

from stagebox.config import Configuration, DashboardConfig
from stagebox.controller import Controller
from stagebox.web import create_app


def off_controller(config=None):
    controller, session, emitted = mixer_controller()
    if config:
        controller = Controller(Configuration(config, controller.config.site))
        controller.lighting.connected = True
        controller.lighting.by_name = {f.name.lower(): i for i, f in enumerate(config.functions, 1)}
        controller.lighting.by_id = {i: name for name, i in controller.lighting.by_name.items()}
        controller.power.connected = True
        for state in controller.power.states.values():
            state.desired = state.actual = state.reachable = True
        _, session = controller.session(None)

        def dispatch(batch):
            emitted.extend(batch)
            for command in batch:
                controller.lighting.sending(command, controller.power.powered)

        controller.emit = dispatch
    for state in controller.power.states.values():
        state.lastSeen = controller.clock.wall_ms()
        state.lastSeenElapsed = controller.clock.elapsed_ms()
    controller.lighting.desired.clear()
    controller.lighting.observed = dict.fromkeys(controller.lighting.by_name, False)
    return controller, session, emitted


def start(controller, session, scene):
    assert controller.action(session, {"action": "startScene", "scene": scene})


@pytest.mark.parametrize("reference", ["id", "label", "cue", "padded-id"])
@pytest.mark.parametrize("missing_preset", [False, True])
def test_mixer_refresh_preserves_resolved_zone_and_option_changes(reference, missing_preset):
    raw = dashboard().model_dump()
    hall_mix = raw["zones"][1]["colours"][-1]
    raw["zones"][0]["colours"].append({**hall_mix, "label": "Stage mix"})
    hall_mix["label"] = "Hall mix"
    controller, session, emitted = off_controller(DashboardConfig.model_validate(raw))
    start(controller, session, "stage-full")
    start(controller, session, "hall-full")
    assert controller.action(session, {"action": "openMixer", "scene": "stage-mix"})
    stage_choices = controller.lighting.mixer_choices["stage-mix"].copy()
    scene = controller.config.dashboard.find_scene("hall-mix")
    assert scene is not None
    if missing_preset:
        del controller.lighting.by_name[scene.cue.lower()]
    alias = {"id": scene.id, "label": scene.label, "cue": scene.cue, "padded-id": f" {scene.id} "}[reference]

    with TestClient(create_app(controller, hardware=False)) as client:
        opened = client.post("/api/actions", json={"action": "openMixer", "scene": alias}).json()
        assert opened["accepted"] and opened["page"] == "Colour mixer"
        assert client.get("/dashboard/mixer").status_code == 200
        refreshed = client.get("/api/state").json()
        assert refreshed["page"] == "Colour mixer"
        buttons = [button for row in refreshed["mixerSections"] for button in row["buttons"]]
        assert {button["intent"]["scene"] for button in buttons} == {"hall-mix"}
        spooky = next(button for button in buttons if button["label"] == "Festive")
        assert spooky["enabled"]
        assert spooky["swatches"] == ["#ff0000", "#00ff00", "#ffd8a8"]
        emitted.clear()
        assert client.post("/api/actions", json=spooky["intent"]).json()["accepted"]

    assert controller.lighting.mixer_choices["hall-mix"]["palette"] == "spooky"
    assert controller.lighting.mixer_choices["stage-mix"] == stage_choices
    hall_spooky = "stagebox hall mixer spooky random mixed fade fast"
    changes = commands(controller, emitted)
    assert (hall_spooky, 1) in changes
    assert all(cue.startswith("stagebox hall ") for cue, _ in changes)
    assert set(controller.lighting.active) == {
        "stagebox stage brightness full",
        "stagebox stage mixer rainbow random mixed fade fast",
        "stagebox hall brightness full",
        hall_spooky,
    }


def test_stage_brightness_row_is_sorted_and_single_white_is_automatic():
    controller, session, emitted = off_controller()
    rows = controller.model.sections("Lighting")
    stage = [row for row in rows if row.get("zone") == "stage"]
    assert len(stage) == 1
    assert stage[0]["title"] == "Brightness"
    assert [b["label"] for b in stage[0]["buttons"]] == ["Off", "Half", "Full"]
    assert stage[0]["buttons"][0]["active"]
    start(controller, session, "stage-half")
    assert set(controller.lighting.active) == {"stagebox stage brightness half", "stagebox stage colour white"}
    emitted.clear()
    start(controller, session, "stage-full")
    assert commands(controller, emitted) == [
        ("stagebox stage brightness half", 0),
        ("stagebox stage brightness full", 1),
    ]


def test_off_colour_changes_only_preference_and_resume_restores_it():
    controller, session, emitted = off_controller()
    assert controller.action(session, {"action": "openMixer", "scene": "hall-mix"})
    assert controller.action(
        session, {"action": "setMixerOption", "scene": "hall-mix", "field": "palette", "value": "spooky"}
    )
    assert commands(controller, emitted) == []
    assert not controller.lighting.active
    assert controller.lighting.colour_preferences["hall"] == "hall-mix"
    start(controller, session, "hall-full")
    expected = {"stagebox hall brightness full", "stagebox hall mixer spooky random mixed fade fast"}
    assert set(controller.lighting.active) == expected
    controller.action(session, {"action": "stopLayer", "layer": "hall"})
    assert not controller.lighting.active
    assert controller.lighting.mixer_choices["hall-mix"]["palette"] == "spooky"
    start(controller, session, "hall-full")
    assert set(controller.lighting.active) == expected
    controller.action(session, {"action": "stopLayer", "layer": "hall"})
    emitted.clear()
    start(controller, session, "hall-white")
    assert not any(on for _, on in commands(controller, emitted))
    start(controller, session, "hall-full")
    assert set(controller.lighting.active) == {"stagebox hall brightness full", "stagebox hall colour white"}


def test_two_mixers_and_brightness_levels_are_independent():
    raw = dashboard().model_dump()
    raw["zones"][0]["colours"].append(raw["zones"][1]["colours"][-1])
    raw["zones"][1]["brightness"].append({"id": "low", "label": "Low", "level": 25})
    controller, session, emitted = off_controller(DashboardConfig.model_validate(raw))
    start(controller, session, "stage-half")
    start(controller, session, "hall-low")
    for zone, palette in (("stage", "rgb"), ("hall", "spooky")):
        assert controller.action(
            session, {"action": "setMixerOption", "scene": zone + "-mix", "field": "palette", "value": palette}
        )
    expected = {
        "stagebox stage brightness half",
        "stagebox stage mixer rgb random mixed fade fast",
        "stagebox hall brightness low",
        "stagebox hall mixer spooky random mixed fade fast",
    }
    assert set(controller.lighting.active) == expected
    emitted.clear()
    start(controller, session, "hall-full")
    assert commands(controller, emitted) == [("stagebox hall brightness low", 0), ("stagebox hall brightness full", 1)]
    emitted.clear()
    controller.action(session, {"action": "stopLayer", "layer": "stage"})
    assert all(cue.startswith("stagebox stage ") and not on for cue, on in commands(controller, emitted))
    assert set(controller.lighting.active) == {
        "stagebox hall brightness full",
        "stagebox hall mixer spooky random mixed fade fast",
    }
    controller.lighting.reset_mixers(power_cycle=True)
    assert not controller.lighting.active
    assert controller.lighting.colour_preferences == {"stage": "stage-white", "hall": "hall-white"}
    assert all(choice["palette"] == "rainbow" for choice in controller.lighting.mixer_choices.values())


@pytest.mark.parametrize("report", ["notification", "poll"])
@pytest.mark.parametrize("preference", ["white", "mix"])
def test_colour_preference_chosen_while_off_survives_late_reports(report, preference):
    controller, session, emitted = off_controller()
    lighting = controller.lighting
    if preference == "mix":
        assert controller.action(
            session, {"action": "setMixerOption", "scene": "hall-mix", "field": "palette", "value": "spooky"}
        )
        old_cue = "stagebox hall colour white"
        expected = "stagebox hall mixer spooky random mixed fade fast"
    else:
        start(controller, session, "hall-white")
        old_cue = "stagebox hall mixer rainbow random mixed fade fast"
        expected = "stagebox hall colour white"
    assert commands(controller, emitted) == []
    if report == "notification":
        controller.qlc_report(f"FUNCTION|{lighting.by_name[old_cue]}|Running")
    else:
        poll(controller, old_cue, "Running")
    assert lighting.colour_preferences["hall"] == f"hall-{preference}"
    assert not lighting.zone_on("hall")
    assert not any(on for _, on in commands(controller, emitted))
    start(controller, session, "hall-full")
    assert set(lighting.active) == {"stagebox hall brightness full", expected}


def test_sole_mixer_remains_visible_and_can_be_edited_while_off():
    raw = dashboard().model_dump()
    hall = raw["zones"][1]
    hall["colours"] = [hall["colours"][-1]]
    hall["defaultColour"] = "mix"
    controller, session, emitted = off_controller(DashboardConfig.model_validate(raw))
    row = next(row for row in controller.model.sections("Lighting") if row["id"] == "hall-colour")
    assert [b["label"] for b in row["buttons"]] == ["Mixed"]
    assert row["buttons"][0]["enabled"]
    assert controller.action(session, row["buttons"][0]["intent"])
    rows = controller.model.mixer_sections("hall-mix")
    assert [row["title"] for row in rows] == ["Palette", "Order", "Layout", "Transition", "Speed"]
    spooky = next(b for b in rows[0]["buttons"] if b["label"] == "Festive")
    assert spooky["enabled"] and controller.action(session, spooky["intent"])
    assert commands(controller, emitted) == []
    start(controller, session, "hall-full")
    assert set(controller.lighting.active) == {
        "stagebox hall brightness full",
        "stagebox hall mixer spooky random mixed fade fast",
    }


def test_configuration_refresh_discards_a_colour_preference_reused_as_brightness():
    controller, session, _ = off_controller()
    assert controller.action(session, {"action": "openMixer", "scene": "hall-mix"})
    raw = dashboard().model_dump()
    hall = raw["zones"][1]
    hall["brightness"].append({"id": "mix", "label": "Low", "level": 25})
    hall["colours"] = [hall["colours"][0]]
    controller.replace_config(Configuration(DashboardConfig.model_validate(raw), controller.config.site))
    assert controller.lighting.colour_preferences["hall"] == "hall-white"
    start(controller, session, "hall-full")
    assert set(controller.lighting.active) == {"stagebox hall brightness full", "stagebox hall colour white"}


def test_scene_identity_takes_priority_over_another_zones_configurable_label():
    raw = dashboard().model_dump()
    raw["zones"][0]["brightness"][0]["label"] = "hall-full"
    controller, session, _ = off_controller(DashboardConfig.model_validate(raw))
    start(controller, session, "hall-full")
    assert set(controller.lighting.active) == {"stagebox hall brightness full", "stagebox hall colour white"}


@pytest.mark.parametrize("zone_id", ["stage-brightness", "stage-colour"])
def test_zone_off_does_not_stop_another_zones_layer_with_the_same_identity(zone_id):
    raw = dashboard().model_dump()
    raw["zones"][1]["id"] = zone_id
    controller, session, emitted = off_controller(DashboardConfig.model_validate(raw))
    start(controller, session, "stage-full")
    start(controller, session, f"{zone_id}-full")
    emitted.clear()
    assert controller.action(session, {"action": "stopLayer", "layer": zone_id})
    assert set(controller.lighting.active) == {"stagebox stage brightness full", "stagebox stage colour white"}
    assert commands(controller, emitted)
    assert all(cue.startswith(f"stagebox {zone_id} ") and not on for cue, on in commands(controller, emitted))


@pytest.mark.parametrize(
    "missing",
    [
        "Stagebox stage brightness half",
        "Stagebox hall colour white",
        "Stagebox hall mixer spooky sequence together snap slow",
    ],
)
def test_health_reports_missing_scene_and_recovers_without_blinding_other_controls(missing):
    controller, session, _ = off_controller()

    def discover(names):
        controller.qlc_report("QLC+API|getFunctionsList|" + "|".join(f"{i}|{name}" for i, name in enumerate(names, 1)))

    names = [f.name for f in controller.config.dashboard.functions]
    discover([name for name in names if name != missing])
    check = next(c for c in controller.health.report()["checks"] if c["id"] == "cues")
    assert not check["ok"] and missing in check["detail"]
    assert controller.health.availability()["lighting"]
    off = next(b for row in controller.model.sections("Lighting") for b in row["buttons"] if b["id"] == "stop-hall")
    assert off["enabled"]
    start(controller, session, "stage-full")
    assert controller.lighting.zone_on("stage")
    discover(names)
    assert next(c for c in controller.health.report()["checks"] if c["id"] == "cues")["ok"]


def test_zone_accessible_names_and_page_power_labels():
    controller, _, _ = off_controller()
    rows = controller.model.sections("Lighting")
    controls = {button["id"]: button for row in rows for button in row["buttons"]}
    assert controls["stage-half"]["ariaLabel"] == "stage brightness half"
    assert controls["stop-stage"]["ariaLabel"] == "stage brightness off"
    assert controls["hall-mix"]["ariaLabel"] == "main hall colour mixed"
    assert controls["hall-mix"]["label"] == "Mixed"
    assert "stop-all" not in controls
    assert any(button["id"] == "stop-all" for row in controller.model.sections() for button in row["buttons"])
    for page in ("Lighting", "Sound"):
        power = next(row for row in controller.model.sections(page) if row["id"] == "power")
        assert [button["label"] for button in power["buttons"]] == ["Turn power off"]


@pytest.mark.parametrize(
    "actual,pending,reachable", [(False, False, True), (True, False, True), (True, True, True), (True, False, False)]
)
def test_power_colour_matches_the_action(actual, pending, reachable):
    controller, _, _ = off_controller()
    state = controller.power.states["lights"]
    state.actual = state.desired = actual
    state.pending, state.reachable = pending, reachable
    control = controller.model.sections("Lighting")[0]["buttons"][0]
    styles = controller.config.dashboard.styles
    if pending or not reachable:
        assert not control["enabled"] and control["color"] == styles.idle
        assert not control["borderColor"]
    else:
        assert control["enabled"]
        assert control["label"] == ("Turn power off" if actual else "Turn power on")
        assert control["color"] == (styles.idle if actual else styles.powerOn)
        assert control["borderColor"] == (styles.allOff.buttonColor if actual else "")
