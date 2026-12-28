"""Safety deadlines stay elapsed-time deadlines when the system clock changes."""

from dataclasses import dataclass

import pytest
from test_services import services

from stagebox.config import SiteConfig
from stagebox.maintenance import MaintenanceSession
from stagebox.power import PowerService
from stagebox.state import PowerCommand, PowerQuery


@dataclass
class FakeClock:
    wall: int = 1_000_000
    elapsed: int = 0

    def wall_ms(self):
        return self.wall

    def elapsed_ms(self):
        return self.elapsed


@pytest.mark.parametrize("jump", [-3_600_000, 3_600_000])
def test_pin_cooldown_ignores_wall_clock_corrections(jump):
    clock = FakeClock()
    maintenance = MaintenanceSession(clock)
    assert maintenance.open_pin()
    maintenance.cancel_pin()
    clock.wall += jump
    clock.elapsed = 1499
    assert not maintenance.open_pin()
    clock.elapsed = 1500
    assert maintenance.open_pin()


@pytest.mark.parametrize("jump", [-3_600_000, 3_600_000])
def test_heartbeat_cadence_and_contact_expiry_ignore_wall_clock_corrections(jump):
    config, lighting, _ = services()
    clock = FakeClock()
    power = PowerService(config.site, lighting, clock)
    interval = config.site.powerDevices[0].heartbeatMs
    power.link(True)
    state = power.states["lights"]
    state.desired = True
    power.report("power/lights/state", {"actual": True, "session": "boot", "sequence": 1})
    seen = state.lastSeen
    assert power.tick() == [PowerCommand("power/lights/set", "boot", True)]
    assert power.tick() == []  # Elapsed timestamp zero is a valid sent time.
    clock.wall += jump
    clock.elapsed = interval - 1
    assert power.tick() == [] and state.reachable
    clock.elapsed = interval
    assert power.tick() == [PowerCommand("power/lights/set", "boot", True)]
    assert state.lastSeen == seen
    clock.elapsed = interval * 2
    assert power.tick() and state.reachable
    clock.elapsed = interval * 2 + 1
    assert power.tick() == [PowerQuery("power/lights/get")] and not state.reachable
    assert state.actual is True and state.desired is True
    power.report("power/lights/state", {"actual": True, "session": "boot", "sequence": 2})
    assert state.reachable and state.lastSeen == clock.wall
    assert state.lastSeenElapsed == clock.elapsed


@pytest.mark.parametrize("jump", [-3_600_000, 3_600_000])
def test_settled_group_heartbeat_uses_elapsed_time(jump):
    _, lighting, _ = services()
    site = SiteConfig.model_validate(
        {
            "powerDevices": [
                {"name": name, "label": name, "topic": "power/" + name, "lighting": False}
                for name in ["rack", "speakers"]
            ],
            "powerGroups": [{"name": "sound", "label": "Sound", "members": ["rack", "speakers"], "delay_ms": 2000}],
        }
    )
    clock = FakeClock()
    power = PowerService(site, lighting, clock)
    interval = site.powerDevices[0].heartbeatMs
    power.link(True)
    for name in power.states:
        power.report("power/" + name + "/state", {"actual": False, "session": name, "sequence": 1})
    assert len(power.tick()) == 2
    assert power.tick() == []
    clock.wall += jump
    clock.elapsed = interval - 1
    assert power.tick() == []
    clock.elapsed = interval
    assert [(c.topic, c.on) for c in power.tick()] == [("power/speakers/set", False), ("power/rack/set", False)]
