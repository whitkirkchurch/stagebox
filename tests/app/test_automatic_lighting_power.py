"""Exercise automatic power against fresh relay reports and elapsed time."""

from test_deadlines import FakeClock
from test_mixer import commands, mixer_controller

from stagebox.config import Configuration, DashboardConfig
from stagebox.state import PowerCommand, PowerRelease


def setup(*, automatic=True):
    controller, session, emitted = mixer_controller(dispatch=False)
    clock = FakeClock()
    controller.clock = controller.lighting.clock = clock
    raw = controller.config.dashboard.model_dump(exclude_none=True)
    hall = next(zone for zone in raw["zones"] if zone["id"] == "hall")
    raw["zones"].append(
        {**hall, "id": "pillars", "label": "Pillars", "fixtureGroup": "Pillars", "requiresLightingPower": False}
    )
    raw["automaticLightingPower"] = automatic
    controller.replace_config(Configuration(DashboardConfig.model_validate(raw), controller.config.site))
    lighting = controller.lighting
    lighting.by_name = {f.name.lower(): i for i, f in enumerate(lighting.config.functions, 1)}
    lighting.by_id = {i: name for name, i in lighting.by_name.items()}
    lighting.desired.clear()
    lighting.observed = dict.fromkeys(lighting.by_name, False)
    supply = controller.power.states["lights"]
    supply.actual = supply.desired = False

    def report(actual, sequence):
        controller.power.report("power/lights/state", {"actual": actual, "session": "boot", "sequence": sequence})

    report(False, 1)
    return controller, session, clock, emitted, report


def relay_commands(emitted):
    return [
        command.on for command in emitted if isinstance(command, PowerCommand) and command.topic == "power/lights/set"
    ]


def test_pillars_run_with_shelly_off_and_dependent_lights_wait_for_confirmation():
    controller, session, _, emitted, report = setup()
    sections = controller.model.sections("Lighting")
    buttons = {button["id"]: button for section in sections for button in section["buttons"]}
    assert "power-lights" not in buttons
    assert buttons["pillars-full"]["enabled"] and buttons["stage-full"]["enabled"]
    assert controller.action(session, {"action": "startScene", "scene": "pillars-full"})
    assert ("stagebox pillars brightness full", 1) in commands(controller, emitted)
    assert relay_commands(emitted) == []

    emitted.clear()
    assert controller.action(session, {"action": "startScene", "scene": "stage-full"})
    assert relay_commands(emitted) == [True]
    assert ("stagebox stage brightness full", 1) not in commands(controller, emitted)

    def feedback():
        return next(
            button["feedback"]
            for section in controller.model.sections("Lighting")
            for button in section["buttons"]
            if button["id"] == "stage-full"
        )

    assert feedback() == "Starting…"
    controller.power.link(False)
    controller.tick()
    assert ("stagebox stage brightness full", 1) not in commands(controller, emitted)
    assert feedback() == "Retrying…"
    controller.power.link(True)
    report(False, 2)
    controller.tick()
    assert controller.lighting.zone_on("pillars")
    assert controller.lighting.zone_on("stage")
    assert ("stagebox stage brightness full", 1) not in commands(controller, emitted)
    report(True, 3)
    controller.tick()
    assert ("stagebox stage brightness full", 1) in commands(controller, emitted)
    assert feedback() == ""


def test_only_shelly_dependent_zones_cancel_its_idle_shutoff():
    controller, session, clock, emitted, report = setup()

    def action(name, target):
        key = "scene" if name == "startScene" else "layer"
        assert controller.action(session, {"action": name, key: target})

    action("startScene", "stage-full")
    report(True, 2)
    action("stopLayer", "stage")
    clock.elapsed = 29_999
    report(True, 3)
    controller.tick()
    assert controller.power.states["lights"].desired
    action("startScene", "pillars-full")
    clock.elapsed = 30_000
    emitted.clear()
    controller.tick()
    release = next(command for command in emitted if isinstance(command, PowerRelease))
    assert controller.lighting.zone_on("pillars")

    action("startScene", "hall-full")
    assert controller.power.publish(release.device, release.barrier) == []
    assert controller.power.states["lights"].desired

    action("stopLayer", "hall")
    clock.elapsed += 30_000
    report(True, 4)
    emitted.clear()
    controller.tick()
    release = next(command for command in emitted if isinstance(command, PowerRelease))
    assert relay_commands(controller.power.publish(release.device, release.barrier)) == [False]
    assert not controller.power.states["lights"].desired
    assert controller.lighting.zone_on("pillars")
    assert all(not cue.startswith("stagebox pillars ") or on for cue, on in commands(controller, emitted))


def test_all_off_cancels_a_queued_start_and_stops_independent_lights():
    controller, session, _, emitted, report = setup()
    assert controller.action(session, {"action": "startScene", "scene": "stage-full"})
    assert controller.action(session, {"action": "startScene", "scene": "pillars-full"})
    emitted.clear()
    assert controller.action(session, {"action": "stopAll"})
    assert ("stagebox pillars brightness full", 0) in commands(controller, emitted)
    report(True, 2)
    controller.tick()
    assert not controller.power.states["lights"].desired
    assert not any(on for _, on in commands(controller, emitted))


def test_manual_supply_off_preserves_independent_lighting():
    for physical in (True, False):
        controller, session, _, emitted, report = setup(automatic=False)
        controller.power.states["lights"].desired = True
        report(True, 2)
        assert controller.action(session, {"action": "startScene", "scene": "stage-full"})
        assert controller.action(session, {"action": "startScene", "scene": "pillars-full"})
        emitted.clear()
        if physical:
            report(False, 3)
        else:
            assert controller.action(session, {"action": "togglePower", "device": "lights"})
        assert not controller.lighting.zone_on("stage")
        assert controller.lighting.zone_on("pillars")
        assert all(not cue.startswith("stagebox pillars ") or on for cue, on in commands(controller, emitted))


def test_stopping_last_brightness_scene_allows_idle_cutoff_with_colour_selected():
    controller, session, clock, emitted, report = setup()
    assert controller.action(session, {"action": "startScene", "scene": "stage-full"})
    report(True, 2)
    assert controller.action(session, {"action": "stopScene", "scene": "stage-full"})
    assert not controller.lighting.zone_on("stage")
    assert any(cue.startswith("stagebox stage colour ") for cue in controller.lighting.active)
    clock.elapsed = 29_999
    report(True, 3)
    controller.tick()
    assert controller.power.states["lights"].desired
    clock.elapsed = 30_000
    emitted.clear()
    controller.tick()
    release = next(command for command in emitted if isinstance(command, PowerRelease))
    assert relay_commands(controller.power.publish(release.device, release.barrier)) == [False]


def test_all_off_stops_each_zone_once_before_releasing_an_active_supply():
    controller, session, _, _, report = setup()
    assert controller.action(session, {"action": "startScene", "scene": "stage-full"})
    report(True, 2)
    assert controller.action(session, {"action": "startScene", "scene": "pillars-full"})
    batch = controller.power.all_off(audio=False)
    release = next(i for i, command in enumerate(batch) if isinstance(command, PowerRelease))
    stops = commands(controller, batch[:release])
    assert stops.count(("stagebox stage brightness full", 0)) == 1
    assert stops.count(("stagebox pillars brightness full", 0)) == 1


def test_stopping_independent_brightness_also_turns_off_its_colour_output():
    controller, session, _, emitted, _ = setup()
    assert controller.action(session, {"action": "startScene", "scene": "pillars-full"})
    assert any(cue.startswith("stagebox pillars colour ") for cue in controller.lighting.active)
    emitted.clear()
    assert controller.action(session, {"action": "stopScene", "scene": "pillars-full"})
    assert not any(cue.startswith("stagebox pillars ") for cue in controller.lighting.active)
    assert any(cue.startswith("stagebox pillars colour ") and not on for cue, on in commands(controller, emitted))
    assert controller.lighting.colour_preferences["pillars"] == "pillars-white"
