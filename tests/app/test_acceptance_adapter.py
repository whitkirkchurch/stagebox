"""Keep reconstructed acceptance state faithful to the live lighting service."""

import json
from pathlib import Path

import pytest
from test_mixer import mixer_controller, select


@pytest.fixture
def round_trip(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "acceptance" / "fixtures"))
    from python_unit import Adapter

    def rebuild(controller):
        adapter = Adapter({"globals": {"stageboxSite": controller.config.site.model_dump()}}, controller)
        snapshot = adapter.export()
        snapshot.update(now=controller.clock.wall_ms(), elapsed=controller.clock.elapsed_ms())
        return Adapter(json.loads(json.dumps(snapshot)))

    return rebuild


def test_pending_reply_round_trip_preserves_the_original_deadline_and_current_request(round_trip):
    from test_power_reply_deadline import publish, report, setup

    controller, clock = setup()
    first = publish(controller.power)[0][1]
    clock.elapsed = 5000
    current = publish(controller.power)[0][1]
    restored = round_trip(controller).power
    assert restored.states["lights"].reply.id == current
    assert restored.states["lights"].reply.started == 0
    assert restored.status("lights").preFail
    report(restored, first)
    assert restored.status("lights").preFail
    report(restored, current)
    assert restored.status("lights").healthy


@pytest.mark.parametrize("acknowledged", [False, True])
def test_old_stopped_poll_preserves_newer_start_across_json_round_trip(round_trip, acknowledged):
    controller, session, _ = mixer_controller()
    lighting = controller.lighting
    rainbow = "stagebox hall mixer rainbow random mixed fade fast"
    rgb = "stagebox hall mixer rgb random mixed fade fast"
    assert select(controller, session)
    lighting.poll_queue = [lighting.by_name[rainbow]]
    lighting._next_poll()
    assert select(controller, session, field="palette", value="rgb")
    assert select(controller, session, field="palette", value="rainbow")
    for cue in (rainbow, rgb, rainbow) if acknowledged else (rainbow, rgb):
        controller.qlc_report(f"FUNCTION|{lighting.by_name[cue]}|Running")
    rebuilt = round_trip(controller)
    controller.qlc_report("QLC+API|getFunctionStatus|Stopped")
    rebuilt.send("stagebox_qlc_reply_fn", {"payload": "QLC+API|getFunctionStatus|Stopped"})
    assert lighting.active[rainbow]
    assert rebuilt.lighting.active == lighting.active
    assert rebuilt.lighting.mixer_choices == lighting.mixer_choices
    assert rebuilt.lighting.desired == lighting.desired
    assert rebuilt.lighting.observed == lighting.observed
    assert rebuilt.lighting.pending == lighting.pending


def test_pending_start_stays_active_without_restart_across_json_round_trip(round_trip):
    controller, session, _ = mixer_controller()
    lighting = controller.lighting
    rainbow = "stagebox hall mixer rainbow random mixed fade fast"
    rgb = "stagebox hall mixer rgb random mixed fade fast"
    assert select(controller, session)
    assert select(controller, session, field="palette", value="rgb")
    assert select(controller, session, field="palette", value="rainbow")
    for cue, status in ((rainbow, "Running"), (rainbow, "Stopped"), (rgb, "Running"), (rgb, "Stopped")):
        controller.qlc_report(f"FUNCTION|{lighting.by_name[cue]}|{status}")
    rebuilt = round_trip(controller)
    assert rebuilt.lighting.scene_active(rebuilt.lighting.config.find_scene("hall-mix"))
    rebuilt.send("stagebox_lighting_action_fn", {"payload": {"action": "openMixer", "scene": "hall-mix"}})
    assert not any(record["id"] == "stagebox_qlc_ws_out" for record in rebuilt.records)


def test_unknown_siblings_are_stopped_after_reconnect_across_json_round_trip(round_trip):
    controller, _, _ = mixer_controller()
    lighting = controller.lighting
    functions = "|".join(f"{i}|{name}" for i, name in lighting.by_id.items())
    controller.qlc_link(False)
    controller.qlc_link(True)
    controller.qlc_report("QLC+API|getFunctionsList|" + functions)
    controller.replace_config(controller.config)
    rebuilt = round_trip(controller)
    rebuilt.send("stagebox_lighting_action_fn", {"payload": {"action": "openMixer", "scene": "hall-mix"}})
    target = "stagebox hall mixer rainbow random mixed fade fast"
    stops = {
        record["msg"]["payload"]
        for record in rebuilt.records
        if record["id"] == "stagebox_qlc_ws_out" and record["msg"]["payload"].endswith("|0")
    }
    hall = lighting.config.find_layer("hall-colour")
    assert stops == {
        f"QLC+API|setFunctionStatus|{lighting.by_name[cue]}|0" for cue in lighting.layer_cues(hall) - {target}
    }
