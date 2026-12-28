"""Native regressions for power protocol endurance and shipped configuration."""

from dataclasses import dataclass

import pytest

from stagebox.config import DashboardConfig, SiteConfig
from stagebox.lighting import LightingService
from stagebox.power import PowerService
from stagebox.state import PowerCommand, PowerQuery, PowerRelease


@dataclass
class FakeClock:
    now: int = 1000

    def wall_ms(self):
        return self.now

    def elapsed_ms(self):
        return self.now


def power_service(devices=None):
    dashboard = DashboardConfig.model_validate(
        {
            "zones": [
                {
                    "id": "stage",
                    "label": "Stage",
                    "fixtureGroup": "Stage",
                    "brightness": [{"id": "full", "label": "Full", "level": 100}],
                    "colours": [{"id": "white", "label": "White", "rgb": [255, 255, 255]}],
                }
            ],
        }
    )
    site = SiteConfig.model_validate(
        {
            "powerDevices": devices
            if devices is not None
            else [{"name": "lights", "label": "Lights", "topic": "power/lights"}]
        }
    )
    clock = FakeClock()
    lighting = LightingService(dashboard)
    lighting.connected = True
    lighting.by_name = {"full": 1}
    power = PowerService(site, lighting, clock)
    power.link(True)
    return power, clock


def test_reconnect_history_is_bounded_and_recent_sessions_stay_retired():
    power, _ = power_service()
    for i in range(100):
        power.report("power/lights/state", {"session": f"boot-{i}", "sequence": 1, "actual": False})
    state = power.states["lights"]
    assert len(state.retiredSessions) == 64
    power.report("power/lights/state", {"session": "boot-98", "sequence": 100, "actual": True})
    assert state.session == "boot-99" and state.actual is False


@pytest.mark.parametrize(
    "payload",
    [
        None,
        "null",
        "{",
        {},
        {"actual": 1, "session": "s", "sequence": 1},
        {"actual": True, "session": "s", "sequence": True},
    ],
)
def test_malformed_reports_never_change_state(payload):
    power, _ = power_service()
    power.report("power/lights/state", payload)
    power.report("unknown/state", {"actual": True, "session": "s", "sequence": 1})
    assert power.states["lights"].actual is None
    assert not power.states["lights"].reachable


def test_outages_keep_intent_and_confirmed_output_and_require_fresh_state():
    power, clock = power_service()
    state = power.states["lights"]
    state.desired = True
    power.report("power/lights/state", {"actual": True, "session": "boot", "sequence": 1})
    power.report("power/lights/online", "false")
    assert state.actual is True and state.desired is True
    assert power.tick() == [PowerQuery("power/lights/get")] and not power.powered
    power.link(False)
    clock.now += 60000
    power.link(True)
    power.report("power/lights/online", "true", retained=True)
    power.report("power/lights/state", {"actual": True, "session": "boot", "sequence": 2}, retained=True)
    assert not state.reachable and power.tick() == [PowerQuery("power/lights/get")]
    power.report("power/lights/state", {"actual": True, "session": "boot", "sequence": 2})
    assert power.tick() == [PowerCommand("power/lights/set", "boot", True)]


def test_heartbeat_renews_pending_intent_until_the_script_becomes_silent():
    power, clock = power_service()
    state = power.states["lights"]
    state.desired = True
    for sequence in range(1, 11):
        power.report("power/lights/state", {"actual": False, "session": "boot", "sequence": sequence})
        assert state.pending and state.desired is True
        assert power.tick() == [PowerCommand("power/lights/set", "boot", True)]
        clock.now += 60000
    clock.now += 60001
    assert power.tick() == [PowerQuery("power/lights/get")]
    assert not state.reachable and state.actual is False and state.desired is True


def test_independent_output_changes_never_gate_lighting():
    power, _ = power_service([{"name": "rack", "label": "Rack", "topic": "power/rack", "lighting": False}])
    power.report("power/rack/state", {"actual": True, "session": "boot", "sequence": 1})
    assert power.publish("rack") == [PowerCommand("power/rack/set", "boot", False)]
    power.report("power/rack/online", "false")
    assert power.powered


def test_multiple_lighting_supplies_keep_separate_release_barriers():
    power, _ = power_service([{"name": name, "label": name, "topic": "power/" + name} for name in ["front", "side"]])
    for name in power.states:
        power.report("power/" + name + "/state", {"actual": True, "session": name, "sequence": 1})
    commands = power.tick()
    releases = [command for command in commands if isinstance(command, PowerRelease)]
    assert len(releases) == 2 and releases[0].barrier != releases[1].barrier
    assert power.publish("front", releases[1].barrier) == []
    assert power.states["front"].interlock
    for release in releases:
        assert power.publish(release.device, release.barrier) == [
            PowerCommand("power/" + release.device + "/set", release.device, False)
        ]
