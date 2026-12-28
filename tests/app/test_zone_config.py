"""Zone configuration rejects unsafe or ambiguous lighting definitions."""

import pytest
from test_mixer import dashboard

from stagebox.config import DashboardConfig


@pytest.mark.parametrize(
    "problem", ["old", "duplicate-zone", "duplicate-group", "duplicate-option", "level", "default", "rgb", "mixer"]
)
def test_invalid_zone_configuration(problem):
    data = dashboard().model_dump()
    stage, hall = data["zones"]
    if problem == "old":
        data = {"layers": [], "scenes": []}
    elif problem == "duplicate-zone":
        hall["id"] = stage["id"]
    elif problem == "duplicate-group":
        hall["fixtureGroup"] = stage["fixtureGroup"]
    elif problem == "duplicate-option":
        stage["brightness"][1]["id"] = "half"
    elif problem == "level":
        stage["brightness"][0]["level"] = 0
    elif problem == "default":
        hall["defaultColour"] = "missing"
    elif problem == "rgb":
        stage["colours"][0]["rgb"] = [256, 0, 0]
    else:
        hall["colours"][-1]["mixer"]["speed"] = "unknown"
    with pytest.raises(ValueError):
        DashboardConfig.model_validate(data)


def test_labels_do_not_change_function_names_and_brightness_is_sorted():
    original = dashboard()
    data = original.model_dump()
    data["zones"][0]["label"] = "New stage label"
    data["zones"][0]["brightness"].reverse()
    data["zones"][0]["brightness"][0]["label"] = "Bright"
    changed = DashboardConfig.model_validate(data)
    assert {f.name for f in changed.functions} == {f.name for f in original.functions}
    assert [s.id for s in changed.scenes if s.layer == "stage-brightness"] == ["stage-half", "stage-full"]


@pytest.mark.parametrize("option", ["all", "hall"])
def test_scene_identities_cannot_shadow_home_or_zone_off_controls(option):
    data = dashboard().model_dump()
    data["zones"][0]["id"] = "stop"
    data["zones"][0]["brightness"][0]["id"] = option
    with pytest.raises(ValueError, match="duplicate controls"):
        DashboardConfig.model_validate(data)
