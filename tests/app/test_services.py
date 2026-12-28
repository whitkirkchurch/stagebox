import pytest

from stagebox.clock import SystemClock
from stagebox.config import Configuration, DashboardConfig, SiteConfig
from stagebox.lighting import LightingService
from stagebox.power import PowerService
from stagebox.state import PowerCommand, PowerRelease, QlcCommand


def services():
    cfg = DashboardConfig.model_validate(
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
    site = SiteConfig.model_validate({"powerDevices": [{"name": "lights", "label": "Lights", "topic": "power/lights"}]})
    lighting = LightingService(cfg)
    power = PowerService(site, lighting, SystemClock())
    lighting.connected = power.connected = True
    for state in power.states.values():
        state.lastSeenElapsed = power.clock.elapsed_ms()
    lighting.by_name = {"stagebox stage brightness full": 1, "stagebox stage colour white": 2}
    return Configuration(cfg, site), lighting, power


def test_off_waits_for_qlc_release_and_fresh_confirmation():
    _, lighting, power = services()
    state = power.states["lights"]
    state.desired = state.actual = state.reachable = True
    state.session = "boot"
    commands = power.toggle("lights")
    assert isinstance(commands[0], QlcCommand)
    assert isinstance(commands[-1], PowerRelease)
    assert power.publish("lights")[0].on is True
    release = commands[-1]
    off = power.publish(release.device, release.barrier)
    assert off == [PowerCommand("power/lights/set", "boot", False)]
    assert state.actual is True
    assert not power.powered
    power.report("power/lights/state", {"actual": False, "session": "boot", "sequence": 1})
    assert state.actual is False and not power.status("lights").unsettled


def test_superseded_release_cannot_cut_power():
    _, _, power = services()
    state = power.states["lights"]
    state.desired = state.actual = state.reachable = True
    state.session = "boot"
    old = power.shutdown("lights")[-1]
    power.recover()
    new = power.shutdown("lights")[-1]
    assert power.publish(old.device, old.barrier) == []
    assert state.interlock and state.barrier == new.barrier


def test_all_off_stops_scenes_when_lighting_supply_is_unreachable():
    _, lighting, power = services()
    lighting.observed["stagebox stage brightness full"] = True
    state = power.states["lights"]
    state.desired = state.actual = True
    state.reachable = False
    commands = power.all_off()
    assert QlcCommand("QLC+API|setFunctionStatus|1|0") in commands


def test_retained_and_old_reports_do_not_confirm_output():
    _, _, power = services()
    power.report("power/lights/state", {"actual": True, "session": "boot", "sequence": 2}, retained=True)
    assert power.states["lights"].actual is None
    power.report("power/lights/state", {"actual": False, "session": "boot", "sequence": 3})
    power.report("power/lights/state", {"actual": True, "session": "boot", "sequence": 2})
    assert power.states["lights"].actual is False


def test_invalid_replacement_keeps_previous_config():
    config, _, _ = services()
    previous = config.dashboard
    with pytest.raises(ValueError):
        config.dashboard = DashboardConfig.model_validate({"layers": [], "scenes": []})
    assert config.dashboard is previous


@pytest.mark.parametrize("url", ["", "http://stagebox.local/help", "  https://example.test/help  "])
def test_help_url_accepts_web_links_and_can_be_disabled(url):
    data = services()[0].dashboard.model_dump()
    config = DashboardConfig.model_validate({**data, "helpUrl": url})
    assert config.helpUrl == url.strip()


@pytest.mark.parametrize("url", ["javascript:alert(1)", "data:text/html,help", "/help"])
def test_help_url_rejects_non_web_links(url):
    data = services()[0].dashboard.model_dump()
    with pytest.raises(ValueError):
        DashboardConfig.model_validate({**data, "helpUrl": url})
