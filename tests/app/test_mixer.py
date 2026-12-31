"""Exercise mixer decisions through the shared controller and HTTP boundary."""

import json
from itertools import product
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from stagebox.config import Configuration, DashboardConfig, SiteConfig
from stagebox.controller import Controller
from stagebox.state import PowerRelease, QlcCommand
from stagebox.web import create_app

DEFAULT = {"palette": "rainbow", "order": "random", "layout": "mixed", "transition": "fade", "speed": "fast"}


def dashboard():
    raw = yaml.safe_load((Path(__file__).parents[2] / "roles/app/defaults/main.yml").read_text())[
        "app_dashboard_config"
    ]
    return DashboardConfig.model_validate(raw)


CYCLE_CHOICES = dashboard().colourMixer.choices
PRESET_OPTIONS = {f.name.lower(): f.choices for f in dashboard().functions if f.choices}


def preset_name(palette, order, layout, transition, speed):
    choices = dict(zip(CYCLE_CHOICES, (palette, order, layout, transition, speed), strict=True))
    return next(f.name for f in dashboard().functions if f.choices == choices)


def mixer_controller(*, dispatch=True):
    raw = yaml.safe_load((Path(__file__).parents[2] / "roles/app/defaults/main.yml").read_text())[
        "app_dashboard_config"
    ]
    raw["automaticLightingPower"] = False
    controller = Controller(
        Configuration(
            DashboardConfig.model_validate(raw),
            SiteConfig.model_validate(
                {
                    "powerDevices": [
                        {"name": name, "label": name, "topic": "power/" + name, "lighting": name == "lights"}
                        for name in ("lights", "sound")
                    ],
                }
            ),
        )
    )
    lighting = controller.lighting
    lighting.connected = True
    names = [f.name for f in controller.config.dashboard.functions]
    lighting.by_name = {name.lower(): i for i, name in enumerate(names, 1)}
    lighting.by_id = {i: name for name, i in lighting.by_name.items()}
    controller.power.connected = True
    for state in controller.power.states.values():
        state.actual = state.desired = state.reachable = True
        state.session = "boot"
        state.lastSeenElapsed = controller.clock.elapsed_ms()
    lighting.observed = dict.fromkeys(lighting.by_name, False)
    lighting.observed["stagebox hall brightness full"] = True
    lighting.desired["stagebox hall brightness full"] = True
    emitted = []

    def emit(batch):
        emitted.extend(batch)
        if dispatch:
            for command in batch:
                if isinstance(command, QlcCommand):
                    lighting.sending(command, controller.power.powered)

    controller.emit = emit
    _, session = controller.session(None)
    return controller, session, emitted


def select(controller, session, **fields):
    return controller.action(
        session, {"action": "setMixerOption" if fields else "openMixer", "scene": "hall-mix", **fields}
    )


def commands(controller, emitted):
    return [
        (controller.lighting.by_id[int(c.payload.split("|")[2])], int(c.payload.split("|")[3]))
        for c in emitted
        if isinstance(c, QlcCommand) and "setFunctionStatus" in c.payload
    ]


def poll(controller, cue, status, *, dispatch=True):
    lighting = controller.lighting
    lighting.poll_queue = [lighting.by_name[cue]]
    command = lighting._next_poll()[0]
    if dispatch:
        assert lighting.sending(command, controller.power.powered)
    controller.qlc_report("QLC+API|getFunctionStatus|" + status)


def confirm(controller, cue):
    """A fresh poll after dispatch confirms a command; notifications cannot."""
    lighting = controller.lighting
    if pending := lighting.pending.get(cue):
        assert lighting.sending(
            QlcCommand(f"QLC+API|setFunctionStatus|{lighting.by_name[cue]}|{int(pending.on)}", pending.revision),
            controller.power.powered,
        )
    poll(controller, cue, "Running" if lighting.desired.get(cue, lighting.observed.get(cue)) else "Stopped")


@pytest.mark.parametrize("values", list(product(*CYCLE_CHOICES.values())))
def test_all_combinations_are_exclusive_and_white_and_off_stop_them(values):
    controller, session, emitted = mixer_controller()
    lighting = controller.lighting
    controller.action(session, {"action": "startScene", "scene": "stage-full"})
    controller.action(session, {"action": "startScene", "scene": "hall-white"})
    assert select(controller, session)
    for field, value in zip(CYCLE_CHOICES, values, strict=True):
        assert select(controller, session, field=field, value=value.lower())
    cue = preset_name(*(value.lower() for value in values)).lower()
    assert set(lighting.active) == {
        "stagebox stage brightness full",
        "stagebox stage colour white",
        "stagebox hall brightness full",
        cue,
    }
    assert lighting.mixer_choices["hall-mix"] == dict(zip(CYCLE_CHOICES, (v.lower() for v in values), strict=True))
    hall = next(s for s in controller.model.sections() if s["id"] == "hall-colour")
    assert [(b["label"], b.get("active")) for b in hall["buttons"][:2]] == [("White", False), ("Mixed", True)]
    emitted.clear()
    controller.action(session, {"action": "startScene", "scene": "hall-white"})
    assert commands(controller, emitted) == [(cue, 0), ("stagebox hall colour white", 1)]
    assert set(lighting.active) == {
        "stagebox stage brightness full",
        "stagebox stage colour white",
        "stagebox hall brightness full",
        "stagebox hall colour white",
    }
    assert select(controller, session)
    controller.action(session, {"action": "stopLayer", "layer": "hall"})
    assert lighting.active == {"stagebox stage brightness full": True, "stagebox stage colour white": True}


def test_reopening_and_same_option_do_not_restart_and_back_keeps_choices():
    controller, session, emitted = mixer_controller()
    assert select(controller, session, field="speed", value="slow")
    assert select(controller, session)
    assert session.page == "Colour mixer"
    emitted.clear()
    assert select(controller, session)
    assert select(controller, session, field="speed", value="slow")
    assert controller.action(session, {"action": "lights"})
    assert emitted == [] and session.page == "Lighting"
    controller.action(session, {"action": "stopAll"})
    assert controller.lighting.mixer_choices["hall-mix"]["speed"] == "slow"


def test_external_preset_highlights_colours_and_updates_options():
    controller, session, _ = mixer_controller()
    cue = "stagebox hall mixer rgb sequence together snap slow"
    controller.qlc_report(f"FUNCTION|{controller.lighting.by_name[cue]}|Running")
    assert controller.lighting.mixer_choices["hall-mix"] == PRESET_OPTIONS[cue]
    assert next(b for s in controller.model.sections() for b in s["buttons"] if b["label"] == "Mixed")["active"]
    assert select(controller, session)
    assert session.page == "Colour mixer"


@pytest.mark.parametrize("action", ["change", "reopen"])
def test_discovery_refresh_preserves_acknowledged_mixer_before_status_poll(action):
    controller, session, emitted = mixer_controller()
    lighting = controller.lighting
    rainbow = "stagebox hall mixer rainbow random mixed fade fast"
    assert select(controller, session)
    controller.qlc_report(f"FUNCTION|{lighting.by_name[rainbow]}|Running")
    confirm(controller, rainbow)
    assert rainbow not in lighting.pending
    functions = "|".join(f"{i}|{name}" for i, name in lighting.by_id.items())
    controller.qlc_report("QLC+API|getFunctionsList|" + functions)
    emitted.clear()
    if action == "change":
        assert select(controller, session, field="palette", value="rgb")
        assert (rainbow, 0) in commands(controller, emitted)
        assert commands(controller, emitted)[-1] == ("stagebox hall mixer rgb random mixed fade fast", 1)
    else:
        assert select(controller, session)
        assert commands(controller, emitted) == []


def test_discovery_refresh_prunes_removed_functions_and_reconciles_retained_status():
    controller, session, _ = mixer_controller()
    lighting = controller.lighting
    rainbow = "stagebox hall mixer rainbow random mixed fade fast"
    assert select(controller, session)
    controller.qlc_report(f"FUNCTION|{lighting.by_name[rainbow]}|Running")
    controller.action(session, {"action": "startScene", "scene": "stage-full"})
    functions = "|".join(
        f"{i}|{name}" for i, name in lighting.by_id.items() if name != "stagebox stage brightness full"
    )
    controller.qlc_report("QLC+API|getFunctionsList|" + functions)
    assert "stagebox stage brightness full" not in lighting.observed
    assert lighting.active[rainbow]
    confirm(controller, rainbow)
    poll(controller, rainbow, "Stopped")
    assert rainbow not in lighting.observed  # The corrective start is now in flight.
    assert lighting.pending[rainbow].on
    assert lighting.active[rainbow]


def test_reconnect_discovery_discards_unowned_active_state_from_previous_connection():
    controller, _, emitted = mixer_controller()
    lighting = controller.lighting
    rainbow = "stagebox hall mixer rainbow random mixed fade fast"
    functions = "|".join(f"{i}|{name}" for i, name in lighting.by_id.items())
    controller.qlc_report(f"FUNCTION|{lighting.by_name[rainbow]}|Running")
    assert lighting.active[rainbow]
    controller.qlc_link(False)
    controller.qlc_link(True)
    emitted.clear()
    controller.qlc_report("QLC+API|getFunctionsList|" + functions)
    assert lighting.active == {"stagebox hall brightness full": True}
    assert commands(controller, emitted) == [("stagebox hall brightness full", 1)]


def test_discovery_retires_pending_start_of_a_removed_function():
    controller, session, _ = mixer_controller()
    lighting = controller.lighting
    rgb = "stagebox hall mixer rgb random mixed fade fast"
    rainbow = "stagebox hall mixer rainbow random mixed fade fast"
    assert select(controller, session, field="palette", value="rgb")
    controller.action(session, {"action": "startScene", "scene": "hall-white"})
    functions = "|".join(f"{i}|{name}" for i, name in lighting.by_id.items() if name != rgb)
    controller.qlc_report("QLC+API|getFunctionsList|" + functions)
    controller.qlc_report(f"FUNCTION|{lighting.by_name[rainbow]}|Running")
    assert rgb not in lighting.pending
    assert lighting.mixer_choices["hall-mix"] == {**DEFAULT, "palette": "rgb"}
    assert lighting.active["stagebox hall colour white"]


@pytest.mark.parametrize(
    "action", ["white", "hall-off", "all-scenes-off", "sound", "mqtt", "qlc", "retained", "obsolete"]
)
def test_non_power_cycle_events_preserve_choices(action):
    controller, session, _ = mixer_controller()
    assert select(controller, session, field="palette", value="rgb")
    if action == "white":
        controller.action(session, {"action": "startScene", "scene": "hall-white"})
    elif action == "hall-off":
        controller.action(session, {"action": "stopLayer", "layer": "hall"})
    elif action == "all-scenes-off":
        controller.action(session, {"action": "stopAll"})
    elif action == "sound":
        controller.action(session, {"action": "togglePower", "device": "sound"})
    elif action == "mqtt":
        controller.mqtt_link(False)
    elif action == "qlc":
        controller.qlc_link(False)
    else:
        state = controller.power.states["lights"]
        state.sequence = 10
        controller.power.report(
            "power/lights/state", {"actual": False, "session": "boot", "sequence": 1}, action == "retained"
        )
    assert controller.lighting.mixer_choices["hall-mix"]["palette"] == "rgb"


@pytest.mark.parametrize("shutdown", ["toggle", "all-off", "physical", "disconnected"])
def test_lighting_power_cycle_resets_choices_without_automatic_scene_start(shutdown):
    controller, session, emitted = mixer_controller()
    assert select(controller, session, field="palette", value="rgb")
    emitted.clear()
    if shutdown == "physical":
        controller.power.report("power/lights/state", {"actual": False, "session": "boot", "sequence": 1})
    elif shutdown == "all-off":
        controller.action(session, {"action": "allPowerOff"})
    else:
        if shutdown == "disconnected":
            controller.qlc_link(False)
        controller.action(session, {"action": "togglePower", "device": "lights"})
    assert controller.lighting.mixer_choices["hall-mix"] == DEFAULT
    assert controller.lighting.remembered == {}
    assert not any(on for _, on in commands(controller, emitted))
    for release in [c for c in emitted if isinstance(c, PowerRelease)]:
        controller.power.publish(release.device, release.barrier)
    controller.power.states["lights"].desired = False
    controller.power.report("power/lights/state", {"actual": False, "session": "boot", "sequence": 2})
    controller.power.toggle("lights")
    controller.power.report("power/lights/state", {"actual": True, "session": "boot", "sequence": 3})
    assert controller.lighting.mixer_choices["hall-mix"] == DEFAULT
    assert all(command.payload.endswith("|0") for command in controller.lighting.action("restore", powered=True))


def test_reconnect_restores_the_changed_combination():
    controller, session, emitted = mixer_controller()
    assert select(controller, session, field="palette", value="rgb")
    functions = dict(controller.lighting.by_id)
    controller.qlc_link(False)
    controller.qlc_link(True)
    emitted.clear()
    payload = "QLC+API|getFunctionsList|" + "|".join(f"{i}|{name}" for i, name in functions.items())
    controller.qlc_report(payload)
    assert ("stagebox hall mixer rgb random mixed fade fast", 1) in commands(controller, emitted)
    assert controller.lighting.mixer_choices["hall-mix"]["palette"] == "rgb"


@pytest.mark.parametrize("target", ["hall-white", "hall-mix"])
@pytest.mark.parametrize("confirmed", [False, True])
def test_first_selection_after_power_reset_and_reconnect_cleans_unknown_siblings(target, confirmed):
    controller, session, emitted = mixer_controller()
    lighting = controller.lighting
    rgb = "stagebox hall mixer rgb random mixed fade fast"
    assert select(controller, session, field="palette", value="rgb")
    actual = {"stagebox stage brightness full", "stagebox hall brightness full", rgb}
    functions = "|".join(f"{i}|{name}" for i, name in lighting.by_id.items())
    controller.power.report("power/lights/state", {"actual": False, "session": "boot", "sequence": 1})
    controller.power.report("power/lights/state", {"actual": True, "session": "boot", "sequence": 2})
    assert lighting.remembered == {}
    controller.qlc_link(False)
    controller.qlc_link(True)
    controller.qlc_report("QLC+API|getFunctionsList|" + functions)
    assert lighting.active == {}
    for name, on in commands(controller, emitted):
        if not on:
            actual.discard(name)
    cue = (
        "stagebox hall colour white" if target == "hall-white" else "stagebox hall mixer rainbow random mixed fade fast"
    )
    if confirmed:
        actual.add(cue)
        controller.qlc_report(f"FUNCTION|{lighting.by_name[cue]}|Running")
    # No status evidence for the surviving RGB preset has arrived yet.
    emitted.clear()
    assert controller.action(session, {"action": "startScene", "scene": target})
    assert not any(on for _, on in commands(controller, emitted))
    controller.action(session, {"action": "startScene", "scene": "hall-full"})
    selected = commands(controller, emitted)
    assert not any(name.startswith("stagebox stage ") for name, _ in selected)
    assert (cue, 1) in selected
    for name, on in selected:
        if on:
            actual.add(name)
        else:
            actual.discard(name)
    assert actual == {"stagebox hall brightness full", cue}
    emitted.clear()
    assert controller.action(session, {"action": "startScene", "scene": target})
    assert commands(controller, emitted) == []


def test_completed_reconnect_scan_does_not_sweep_confirmed_idle_presets():
    controller, session, emitted = mixer_controller()
    lighting = controller.lighting
    functions = "|".join(f"{i}|{name}" for i, name in lighting.by_id.items())
    controller.qlc_link(False)
    controller.qlc_link(True)
    controller.qlc_report("QLC+API|getFunctionsList|" + functions)
    while lighting.poll_current is not None:
        controller.qlc_report("QLC+API|getFunctionStatus|Stopped")
    emitted.clear()
    assert select(controller, session)
    assert commands(controller, emitted) == [("stagebox hall mixer rainbow random mixed fade fast", 1)]


def test_missing_unused_preset_does_not_blind_lights_or_block_working_controls():
    controller, _, _ = mixer_controller()
    clock = controller.power.clock
    for state in controller.power.states.values():
        state.lastSeenElapsed = clock.elapsed_ms()
    missing = "stagebox hall mixer spooky sequence together snap slow"
    del controller.lighting.by_name[missing]
    with TestClient(create_app(controller, hardware=False)) as client:
        assert client.post("/api/actions", json={"action": "openMixer", "scene": "hall-mix"}).json()["accepted"]
        lights = client.post("/api/actions", json={"action": "lights"}).json()
        assert lights["page"] == "Lighting"
        assert lights["availability"]["lighting"]
        buttons = {button["id"]: button for section in lights["lightingSections"] for button in section["buttons"]}
        assert all(buttons[name]["enabled"] for name in ("hall-white", "hall-mix", "stage-full", "stop-hall"))
        assert "stop-all" not in buttons
        assert next(
            button for section in lights["sections"] for button in section["buttons"] if button["id"] == "stop-all"
        )["enabled"]
        check = next(check for check in lights["health"]["checks"] if missing in check["detail"].lower())
        assert not check["ok"]
        for action in (
            {"action": "startScene", "scene": "hall-white"},
            {"action": "startScene", "scene": "stage-full"},
            {"action": "stopLayer", "layer": "hall"},
            {"action": "openMixer", "scene": "hall-mix"},
        ):
            assert client.post("/api/actions", json=action).json()["accepted"]
        # Required ordinary cues and layer bases still gate the lighting service.
        del controller.lighting.by_name["stagebox hall brightness full"]
        assert client.get("/api/state").json()["availability"]["lighting"]


def test_old_white_running_poll_cannot_restart_the_acknowledged_mixer():
    controller, session, emitted = mixer_controller()
    lighting = controller.lighting
    controller.action(session, {"action": "startScene", "scene": "hall-white"})
    lighting.poll_queue = [lighting.by_name["stagebox hall colour white"]]
    lighting._next_poll()
    assert select(controller, session)
    rainbow = "stagebox hall mixer rainbow random mixed fade fast"
    controller.qlc_report(f"FUNCTION|{lighting.by_name[rainbow]}|Running")
    controller.qlc_report("QLC+API|getFunctionStatus|Running")
    assert "stagebox hall colour white" not in lighting.active
    emitted.clear()
    assert select(controller, session)
    assert commands(controller, emitted) == []


def test_old_white_stopped_poll_cannot_hide_a_newer_start_from_the_mixer():
    controller, session, emitted = mixer_controller()
    lighting = controller.lighting
    lighting.poll_queue = [lighting.by_name["stagebox hall colour white"]]
    lighting._next_poll()
    controller.action(session, {"action": "startScene", "scene": "hall-white"})
    controller.qlc_report("QLC+API|getFunctionStatus|Stopped")
    assert lighting.active["stagebox hall colour white"]
    emitted.clear()
    assert select(controller, session)
    assert ("stagebox hall colour white", 0) in commands(controller, emitted)


@pytest.mark.parametrize(("previous", "selected"), [("rainbow", "rgb"), ("white", "rgb"), ("rainbow", "white")])
@pytest.mark.parametrize("missing", [None, "preset", "base"])
def test_reconnect_reconciles_mixer_layer_after_losing_replacement_batch(previous, selected, missing):
    controller, session, emitted = mixer_controller()
    lighting = controller.lighting
    rainbow = "stagebox hall mixer rainbow random mixed fade fast"
    rgb = "stagebox hall mixer rgb random mixed fade fast"
    target = rgb if selected == "rgb" else "stagebox hall colour white"
    if previous == "rainbow":
        assert select(controller, session)
        controller.qlc_report(f"FUNCTION|{lighting.by_name[rainbow]}|Running")
    else:
        controller.action(session, {"action": "startScene", "scene": "hall-white"})
    actual = {cue for cue, on in commands(controller, emitted) if on} | {"stagebox hall brightness full"}
    # Stage is running independently and must not receive restoration commands.
    actual.add("stagebox stage brightness full")
    controller.qlc_report(f"FUNCTION|{lighting.by_name['stagebox stage brightness full']}|Running")
    emitted.clear()
    if selected == "rgb":
        assert select(controller, session, field="palette", value="rgb")
    else:
        controller.action(session, {"action": "startScene", "scene": "hall-white"})
    functions = dict(lighting.by_id)
    if missing:
        functions = {
            i: name
            for i, name in functions.items()
            if name != (target if missing == "preset" else "stagebox hall brightness full")
        }
    # Runtime discards the replacement batch on disconnect before QLC executes it.
    controller.discard_queued = emitted.clear
    controller.qlc_link(False)
    controller.qlc_link(True)
    controller.qlc_report("QLC+API|getFunctionsList|" + "|".join(f"{i}|{name}" for i, name in functions.items()))
    restored = commands(controller, emitted)
    if missing == "preset":
        assert not any(" colour " in cue or " mixer " in cue for cue, _ in restored)
        return
    assert not any(cue.startswith("stagebox stage ") for cue, _ in restored)
    for cue, on in restored:
        if on:
            actual.add(cue)
        else:
            actual.discard(cue)
    assert actual == {"stagebox stage brightness full", "stagebox hall brightness full", target}


def test_late_reports_for_earlier_taps_do_not_overwrite_the_latest_choices():
    controller, session, _ = mixer_controller()
    assert select(controller, session)
    assert select(controller, session, field="palette", value="rgb")
    assert select(controller, session, field="speed", value="slow")
    for old in ("stagebox hall mixer rainbow random mixed fade fast", "stagebox hall mixer rgb random mixed fade fast"):
        controller.qlc_report(f"FUNCTION|{controller.lighting.by_name[old]}|Running")
    assert controller.lighting.mixer_choices["hall-mix"] == {**DEFAULT, "palette": "rgb", "speed": "slow"}
    latest = "stagebox hall mixer rgb random mixed fade slow"
    controller.qlc_report(f"FUNCTION|{controller.lighting.by_name[latest]}|Running")
    confirm(controller, latest)
    assert latest not in controller.lighting.pending
    external = "stagebox hall mixer rgb sequence together snap slow"
    controller.qlc_report(f"FUNCTION|{controller.lighting.by_name[external]}|Running")
    assert controller.lighting.mixer_choices["hall-mix"] == PRESET_OPTIONS[latest]


def test_configuration_refresh_preserves_the_live_mixer_selection_and_recovery_intent():
    controller, session, _ = mixer_controller()
    assert select(controller, session, field="palette", value="rgb")
    controller.replace_config(controller.config)
    assert controller.lighting.mixer_choices["hall-mix"]["palette"] == "rgb"
    assert controller.lighting.remembered["hall-colour"] == "hall-mix"
    assert controller.lighting.desired["stagebox hall mixer rgb random mixed fade fast"]
    assert controller.lighting.pending["stagebox hall mixer rgb random mixed fade fast"].on


def test_configuration_refresh_falls_back_only_for_removed_mixer_choices():
    controller, session, _ = mixer_controller()
    assert select(controller, session, field="palette", value="rgb")
    raw = controller.config.dashboard.model_dump()
    speeds = raw["colourMixer"]["speeds"]
    speeds["Medium"] = speeds.pop("Fast")
    mixer = next(colour["mixer"] for colour in raw["zones"][1]["colours"] if colour["mixer"] is not None)

    with pytest.raises(ValueError, match="unsupported mixer speed"):
        DashboardConfig.model_validate(raw)

    mixer["speed"] = "medium"
    controller.replace_config(Configuration(DashboardConfig.model_validate(raw), controller.config.site))
    assert controller.lighting.mixer_choices["hall-mix"] == {**DEFAULT, "palette": "rgb", "speed": "medium"}
    assert controller.model.mixer_sections("hall-mix")


def test_legacy_labels_do_not_override_site_option_names():
    controller, _, _ = mixer_controller()
    raw = controller.config.dashboard.model_dump()
    options = raw["colourMixer"]
    for palette in ("Mixed", "Individual", "Festive"):
        options["palettes"][palette] = ["red"]
    for speed in ("Spooky", "Festive"):
        options["speeds"][speed] = options["speeds"]["Fast"]

    controller.replace_config(Configuration(DashboardConfig.model_validate(raw), controller.config.site))
    labels = {
        row["id"]: [button["label"] for button in row["buttons"]] for row in controller.model.mixer_sections("hall-mix")
    }
    assert labels["mixer-palette"] == ["Rainbow", "RGB", "Spooky", "Mixed", "Individual", "Festive"]
    assert labels["mixer-speed"] == ["Slow", "Fast", "Spooky", "Festive"]
    assert labels["mixer-layout"] == ["Together", "Individual"]


def test_round_trip_preset_changes_acknowledge_each_start_separately():
    controller, session, emitted = mixer_controller()
    lighting = controller.lighting
    rainbow = "stagebox hall mixer rainbow random mixed fade fast"
    rgb = "stagebox hall mixer rgb random mixed fade fast"
    assert select(controller, session)
    assert select(controller, session, field="palette", value="rgb")
    assert select(controller, session, field="palette", value="rainbow")
    for previous in (rainbow, rgb):
        controller.qlc_report(f"FUNCTION|{lighting.by_name[previous]}|Running")
        assert lighting.mixer_choices["hall-mix"] == DEFAULT
    emitted.clear()
    assert select(controller, session, field="speed", value="slow")
    slow = "stagebox hall mixer rainbow random mixed fade slow"
    assert commands(controller, emitted)[-1] == (slow, 1)
    controller.qlc_report(f"FUNCTION|{lighting.by_name[rainbow]}|Running")
    assert lighting.mixer_choices["hall-mix"] == {**DEFAULT, "speed": "slow"}
    controller.qlc_report(f"FUNCTION|{lighting.by_name[slow]}|Running")
    confirm(controller, slow)
    assert slow not in lighting.pending


@pytest.mark.parametrize("refresh", [False, True])
def test_interleaved_stopped_reports_do_not_hide_queued_starts_from_exclusivity(refresh):
    controller, session, emitted = mixer_controller()
    lighting = controller.lighting
    rainbow = "stagebox hall mixer rainbow random mixed fade fast"
    rgb = "stagebox hall mixer rgb random mixed fade fast"
    assert select(controller, session)
    assert select(controller, session, field="palette", value="rgb")
    assert select(controller, session, field="palette", value="rainbow")
    for cue, status in ((rainbow, "Running"), (rainbow, "Stopped"), (rgb, "Running")):
        controller.qlc_report(f"FUNCTION|{lighting.by_name[cue]}|{status}")
    if refresh:
        controller.replace_config(controller.config)
    before = len(commands(controller, emitted))
    assert select(controller, session, field="speed", value="slow")
    changed = commands(controller, emitted)[before:]
    assert (rainbow, 0) in changed
    assert not lighting.pending[rgb].on and lighting.pending[rgb].sent
    slow = "stagebox hall mixer rainbow random mixed fade slow"
    assert changed[-1] == (slow, 1)
    actual = {"stagebox hall brightness full"}
    for cue, on in commands(controller, emitted):
        if on:
            actual.add(cue)
        else:
            actual.discard(cue)
    assert actual == {"stagebox hall brightness full", slow}


def test_reopening_a_queued_start_after_old_stopped_reports_does_not_restart():
    controller, session, emitted = mixer_controller()
    lighting = controller.lighting
    rainbow = "stagebox hall mixer rainbow random mixed fade fast"
    rgb = "stagebox hall mixer rgb random mixed fade fast"
    assert select(controller, session)
    assert select(controller, session, field="palette", value="rgb")
    assert select(controller, session, field="palette", value="rainbow")
    for cue, status in ((rainbow, "Running"), (rainbow, "Stopped"), (rgb, "Running"), (rgb, "Stopped")):
        controller.qlc_report(f"FUNCTION|{lighting.by_name[cue]}|{status}")
    assert lighting.scene_active(lighting.config.find_scene("hall-mix"))
    emitted.clear()
    assert select(controller, session)
    assert emitted == []


@pytest.mark.parametrize("replacement", ["white", "hall-off", "all-off"])
def test_stopped_poll_retires_cancelled_start_and_preserves_local_mixer_preference(replacement):
    controller, session, emitted = mixer_controller()
    lighting = controller.lighting
    rgb = "stagebox hall mixer rgb random mixed fade fast"
    rainbow = "stagebox hall mixer rainbow random mixed fade fast"
    assert select(controller, session, field="palette", value="rgb")
    if replacement == "white":
        controller.action(session, {"action": "startScene", "scene": "hall-white"})
    elif replacement == "hall-off":
        controller.action(session, {"action": "stopLayer", "layer": "hall"})
    else:
        controller.action(session, {"action": "stopAll"})
    lighting.poll_queue = [lighting.by_name[rgb], lighting.by_name[rainbow]]
    lighting._next_poll()
    controller.qlc_report("QLC+API|getFunctionStatus|Stopped")
    controller.qlc_report("QLC+API|getFunctionStatus|Running")
    assert lighting.mixer_choices["hall-mix"] == {**DEFAULT, "palette": "rgb"}
    assert not lighting.desired[rainbow]
    emitted.clear()
    assert select(controller, session)
    controller.action(session, {"action": "startScene", "scene": "hall-full"})
    assert commands(controller, emitted)[-1] == (rgb, 1)


def test_old_stopped_poll_cannot_retire_a_new_start_of_the_same_preset():
    controller, session, _ = mixer_controller()
    lighting = controller.lighting
    rainbow = "stagebox hall mixer rainbow random mixed fade fast"
    assert select(controller, session)
    lighting.poll_queue = [lighting.by_name[rainbow]]
    lighting._next_poll()
    assert select(controller, session, field="palette", value="rgb")
    assert select(controller, session, field="palette", value="rainbow")
    controller.qlc_report("QLC+API|getFunctionStatus|Stopped")
    assert lighting.pending[rainbow].on
    assert lighting.pending[rainbow].sent
    assert lighting.active[rainbow]


def test_old_stopped_poll_cannot_hide_a_newer_acknowledged_start():
    controller, session, emitted = mixer_controller()
    lighting = controller.lighting
    rainbow = "stagebox hall mixer rainbow random mixed fade fast"
    rgb = "stagebox hall mixer rgb random mixed fade fast"
    assert select(controller, session)
    lighting.poll_queue = [lighting.by_name[rainbow]]
    lighting._next_poll()
    assert select(controller, session, field="palette", value="rgb")
    assert select(controller, session, field="palette", value="rainbow")
    for cue in (rainbow, rgb, rainbow):
        controller.qlc_report(f"FUNCTION|{lighting.by_name[cue]}|Running")
    assert lighting.desired[rainbow]
    controller.qlc_report("QLC+API|getFunctionStatus|Stopped")
    emitted.clear()
    assert select(controller, session, field="speed", value="slow")
    assert (rainbow, 0) in commands(controller, emitted)


def test_old_status_poll_cannot_acknowledge_a_later_start_of_the_same_preset():
    controller, session, emitted = mixer_controller()
    lighting = controller.lighting
    rainbow = "stagebox hall mixer rainbow random mixed fade fast"
    rgb = "stagebox hall mixer rgb random mixed fade fast"
    assert select(controller, session)
    lighting.poll_queue = [lighting.by_name[rainbow]]
    lighting._next_poll()
    assert select(controller, session, field="palette", value="rgb")
    assert select(controller, session, field="palette", value="rainbow")
    controller.qlc_report(f"FUNCTION|{lighting.by_name[rainbow]}|Running")
    controller.qlc_report("QLC+API|getFunctionStatus|Running")
    controller.qlc_report(f"FUNCTION|{lighting.by_name[rgb]}|Running")
    assert lighting.mixer_choices["hall-mix"] == DEFAULT
    emitted.clear()
    assert select(controller, session, field="speed", value="slow")
    assert commands(controller, emitted)[-1] == ("stagebox hall mixer rainbow random mixed fade slow", 1)


def test_poll_after_all_starts_reconciles_missing_function_notifications():
    controller, session, _ = mixer_controller()
    lighting = controller.lighting
    rainbow = "stagebox hall mixer rainbow random mixed fade fast"
    rgb = "stagebox hall mixer rgb random mixed fade fast"
    assert select(controller, session)
    assert select(controller, session, field="palette", value="rgb")
    assert select(controller, session, field="palette", value="rainbow")
    confirm(controller, rainbow)
    assert rainbow not in lighting.pending
    controller.qlc_report(f"FUNCTION|{lighting.by_name[rgb]}|Running")
    assert lighting.mixer_choices["hall-mix"] == DEFAULT


def test_old_poll_cannot_undo_a_newer_fully_acknowledged_selection():
    controller, session, _ = mixer_controller()
    lighting = controller.lighting
    rainbow = "stagebox hall mixer rainbow random mixed fade fast"
    rgb = "stagebox hall mixer rgb random mixed fade fast"
    assert select(controller, session)
    assert select(controller, session, field="palette", value="rgb")
    lighting.poll_queue = [lighting.by_name[rgb]]
    lighting._next_poll()
    assert select(controller, session, field="palette", value="rainbow")
    for previous in (rainbow, rgb, rainbow):
        controller.qlc_report(f"FUNCTION|{lighting.by_name[previous]}|Running")
    controller.qlc_report("QLC+API|getFunctionStatus|Running")
    assert lighting.mixer_choices["hall-mix"] == DEFAULT


@pytest.mark.parametrize("report", ["notification", "poll"])
def test_physical_power_cycle_ignores_pre_shutdown_preset_reports_until_selection(report):
    controller, session, emitted = mixer_controller()
    lighting = controller.lighting
    rgb = "stagebox hall mixer rgb random mixed fade fast"
    assert select(controller, session, field="palette", value="rgb")
    controller.qlc_report(f"FUNCTION|{lighting.by_name[rgb]}|Running")
    confirm(controller, rgb)
    for sequence, actual in enumerate((False, True), 1):
        controller.mqtt_report(
            "power/lights/state", json.dumps({"actual": actual, "session": "boot", "sequence": sequence}), False
        )
    assert controller.power.powered
    if report == "poll":
        lighting.poll_queue = [lighting.by_name[rgb]]
        lighting._next_poll()
        controller.qlc_report("QLC+API|getFunctionStatus|Running")
    else:
        controller.qlc_report(f"FUNCTION|{lighting.by_name[rgb]}|Running")
    assert not lighting.desired[rgb]
    assert lighting.mixer_choices["hall-mix"] == DEFAULT
    emitted.clear()
    assert select(controller, session)
    controller.action(session, {"action": "startScene", "scene": "hall-full"})
    assert not lighting.pending[rgb].on
    assert commands(controller, emitted)[-1] == ("stagebox hall mixer rainbow random mixed fade fast", 1)


@pytest.mark.parametrize("palette", ["rgb", "rainbow"])
@pytest.mark.parametrize(("field", "value"), [("palette", "rainbow"), ("speed", "fast")])
def test_highlighted_option_after_power_cycle_reconciles_the_open_mixer(palette, field, value):
    controller, session, emitted = mixer_controller()
    lighting = controller.lighting
    controller.action(session, {"action": "startScene", "scene": "stage-full"})
    assert select(controller, session, field="palette", value=palette)
    assert select(controller, session)
    previous = f"stagebox hall mixer {palette} random mixed fade fast"
    default = "stagebox hall mixer rainbow random mixed fade fast"
    controller.qlc_report(f"FUNCTION|{lighting.by_name[previous]}|Running")
    confirm(controller, previous)
    for sequence, actual in enumerate((False, True), 1):
        controller.mqtt_report(
            "power/lights/state", json.dumps({"actual": actual, "session": "boot", "sequence": sequence}), False
        )
    assert session.page == "Colour mixer"
    assert lighting.mixer_choices["hall-mix"] == DEFAULT
    assert not any(lighting.desired.values())
    emitted.clear()
    assert select(controller, session, field=field, value=value)
    assert not any(lighting.desired.values())
    controller.action(session, {"action": "startScene", "scene": "hall-full"})
    assert lighting.desired[default]
    assert set(lighting.active) == {"stagebox hall brightness full", default}
    assert lighting.remembered["hall-colour"] == "hall-mix"
    assert lighting.active[default]
    if palette == "rgb":
        assert (default, 1) in commands(controller, emitted)
    emitted.clear()
    assert select(controller, session, field=field, value=value)
    assert emitted == []


@pytest.mark.parametrize("missing", ["preset", "base"])
def test_highlighted_option_after_reset_still_validates_availability(missing):
    controller, session, emitted = mixer_controller()
    lighting = controller.lighting
    assert select(controller, session, field="palette", value="rgb")
    assert select(controller, session)
    rgb = "stagebox hall mixer rgb random mixed fade fast"
    controller.qlc_report(f"FUNCTION|{lighting.by_name[rgb]}|Running")
    for sequence, actual in enumerate((False, True), 1):
        controller.mqtt_report(
            "power/lights/state", json.dumps({"actual": actual, "session": "boot", "sequence": sequence}), False
        )
    del lighting.by_name[
        "stagebox hall mixer rainbow random mixed fade fast" if missing == "preset" else "stagebox hall brightness full"
    ]
    emitted.clear()
    assert select(controller, session, field="palette", value="rainbow") == (missing == "base")
    assert not any(on for _, on in commands(controller, emitted))
    assert not lighting.desired[rgb]
    assert lighting.mixer_choices["hall-mix"] == DEFAULT
    assert not any(lighting.desired.values())


@pytest.mark.parametrize("boundary", ["configuration", "connection"])
def test_power_cycle_defaults_survive_refresh_and_reconnect(boundary):
    controller, session, emitted = mixer_controller()
    lighting = controller.lighting
    rgb = "stagebox hall mixer rgb random mixed fade fast"
    assert select(controller, session, field="palette", value="rgb")
    controller.qlc_report(f"FUNCTION|{lighting.by_name[rgb]}|Running")
    functions = dict(lighting.by_id)
    for sequence, actual in enumerate((False, True), 1):
        controller.mqtt_report(
            "power/lights/state", json.dumps({"actual": actual, "session": "boot", "sequence": sequence}), False
        )
    emitted.clear()
    if boundary == "configuration":
        controller.replace_config(controller.config)
    else:
        controller.qlc_link(False)
        controller.qlc_link(True)
        controller.qlc_report("QLC+API|getFunctionsList|" + "|".join(f"{i}|{name}" for i, name in functions.items()))
    controller.qlc_report(f"FUNCTION|{lighting.by_name[rgb]}|Running")
    assert lighting.mixer_choices["hall-mix"] == DEFAULT
    assert all(not on for _, on in commands(controller, emitted))
    assert select(controller, session)
    controller.action(session, {"action": "startScene", "scene": "hall-full"})
    assert commands(controller, emitted)[-1] == ("stagebox hall mixer rainbow random mixed fade fast", 1)


def test_reconnect_drops_old_start_acknowledgements_and_restores_before_polling():
    controller, session, emitted = mixer_controller()
    lighting = controller.lighting
    rainbow = "stagebox hall mixer rainbow random mixed fade fast"
    assert select(controller, session)
    assert select(controller, session, field="palette", value="rgb")
    assert select(controller, session, field="palette", value="rainbow")
    functions = dict(lighting.by_id)
    controller.qlc_link(False)
    assert lighting.pending == {}
    controller.qlc_link(True)
    emitted.clear()
    controller.qlc_report("QLC+API|getFunctionsList|" + "|".join(f"{i}|{name}" for i, name in functions.items()))
    assert emitted[-1].payload.startswith("QLC+API|getFunctionStatus|")
    assert commands(controller, emitted)[-1] == (rainbow, 1)
    controller.qlc_report(f"FUNCTION|{lighting.by_name[rainbow]}|Running")
    confirm(controller, rainbow)
    assert rainbow not in lighting.pending


@pytest.mark.parametrize("failure", ["cue", "base", "power", "controller", "field", "value"])
def test_rejected_changes_leave_white_and_options_unchanged(failure):
    controller, session, emitted = mixer_controller()
    controller.action(session, {"action": "startScene", "scene": "hall-white"})
    if failure in ("cue", "base"):
        del controller.lighting.by_name[
            "stagebox hall mixer rgb random mixed fade fast" if failure == "cue" else "stagebox hall brightness full"
        ]
    elif failure == "power":
        controller.power.states["lights"].actual = False
    elif failure == "controller":
        controller.qlc_link(False)
    emitted.clear()
    accepted = select(
        controller,
        session,
        field="bad" if failure == "field" else "palette",
        value="bad" if failure == "value" else "rgb",
    )
    if failure == "base":
        assert accepted
        assert controller.lighting.active["stagebox hall mixer rgb random mixed fade fast"]
        return
    assert not accepted
    assert emitted == []
    assert controller.lighting.active["stagebox hall colour white"]
    assert controller.lighting.mixer_choices["hall-mix"] == DEFAULT


def test_clients_share_choices_but_not_navigation_and_http_cannot_bypass_gating():
    controller, _, emitted = mixer_controller()
    app = create_app(controller, hardware=False)
    with TestClient(app) as first, TestClient(app) as second:
        second.get("/dashboard/lights")
        assert (
            first.post("/api/actions", json={"action": "openMixer", "scene": "hall-mix"}).json()["page"]
            == "Colour mixer"
        )
        result = first.post(
            "/api/actions", json={"action": "setMixerOption", "scene": "hall-mix", "field": "speed", "value": "slow"}
        ).json()
        assert result["accepted"]
        other = second.get("/api/state").json()
        assert other["page"] == "Lighting"
        assert next(b for s in other["lightingSections"] for b in s["buttons"] if b["label"] == "Mixed")["active"]
        first.get("/dashboard/mixer")
        choices = first.get("/api/state").json()["mixerSections"]
        assert next(b for s in choices for b in s["buttons"] if b["label"] == "Slow")["active"]
        assert first.post("/api/actions", json={"action": "lights"}).json()["page"] == "Lighting"
        controller.power.states["lights"].actual = False
        emitted.clear()
        rejected = first.post(
            "/api/actions", json={"action": "setMixerOption", "scene": "hall-mix", "field": "speed", "value": "fast"}
        ).json()
        assert not rejected["accepted"] and emitted == []


@pytest.mark.parametrize("invalid", ["type", "exclusive", "duplicate", "default"])
def test_mixer_configuration_requires_one_kind_and_valid_defaults(invalid):
    data = dashboard().model_dump()
    scene = data["zones"][-1]["colours"][-1]
    if invalid == "type":
        scene["rgb"] = [0, 0, 0]
    elif invalid == "exclusive":
        data["zones"][-1]["exclusive"] = False
    elif invalid == "duplicate":
        data["zones"][-1]["colours"].append({**scene, "id": "duplicate"})
    else:
        scene["mixer"]["speed"] = "unknown"
    with pytest.raises(ValueError):
        DashboardConfig.model_validate(data)


def test_dashboard_supports_mixers_in_different_colour_layers():
    data = dashboard().model_dump()
    data["zones"][0]["colours"].append(data["zones"][-1]["colours"][-1])
    config = DashboardConfig.model_validate(data)
    assert len(config.functions) == 101
    assert len({f.name for f in config.functions}) == 101


def test_hall_off_prioritizes_unacknowledged_spooky_start_before_inactive_presets():
    controller, session, emitted = mixer_controller()
    lighting = controller.lighting
    spooky = "stagebox hall mixer spooky random mixed fade fast"
    rgb = "stagebox hall mixer rgb random mixed fade fast"
    assert select(controller, session, field="palette", value="spooky")
    assert select(controller, session, field="palette", value="rgb")
    assert select(controller, session, field="palette", value="spooky")
    for cue, status in ((spooky, "Running"), (spooky, "Stopped"), (rgb, "Running"), (rgb, "Stopped")):
        controller.qlc_report(f"FUNCTION|{lighting.by_name[cue]}|{status}")
    emitted.clear()
    controller.action(session, {"action": "stopLayer", "layer": "hall"})
    stops = commands(controller, emitted)
    assert stops[0] == (spooky, 0)
    assert stops[-1] == ("stagebox hall brightness full", 0)
    assert {cue for cue, on in stops if not on} == {
        "stagebox hall colour white",
        "stagebox hall brightness full",
        *PRESET_OPTIONS,
    }
    assert len(stops) == len(PRESET_OPTIONS) + 2
