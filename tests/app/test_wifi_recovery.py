"""Exercise the deployed helper across outages; only NetworkManager and time are faked."""

import importlib.util
import subprocess
from pathlib import Path

import pytest


@pytest.fixture
def helper(tmp_path, monkeypatch):
    path = Path(__file__).resolve().parents[2] / "roles/wifi/files/stagebox-wifi-recovery.py"
    spec = importlib.util.spec_from_file_location("wifi_recovery", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.STATE = tmp_path / "run" / "state.json"
    device = {"state": 30, "type": "wifi", "managed": "yes", "radio": "enabled", "addresses": "", "time": 0}
    calls = []

    def run(args, **kwargs):
        assert kwargs["timeout"] == 40
        assert kwargs["env"]["LC_ALL"] == "C"
        calls.append(args)
        if "connect" in args:
            raise subprocess.TimeoutExpired(args, 40)
        if "general" in args:
            return subprocess.CompletedProcess(args, 0, device["radio"])
        if device.get("error"):
            raise subprocess.CalledProcessError(10, args)
        return subprocess.CompletedProcess(
            args,
            0,
            (
                f"GENERAL.TYPE:{device['type']}\nGENERAL.STATE:{device['state']} (state)\n"
                f"GENERAL.NM-MANAGED:{device['managed']}\n{device['addresses']}"
            ),
        )

    monkeypatch.setattr(module.subprocess, "run", run)
    monkeypatch.setattr(module.time, "monotonic", lambda: device["time"])
    return module, device, calls


def test_outage_retries_with_cooldown_then_stops_after_recovery(helper, capsys):
    module, device, calls = helper
    for tick in range(3):
        device["time"] = tick * 30
        module.check("wlan0", 3, 300)
    assert [call for call in calls if "connect" in call] == [["nmcli", "--wait", "30", "device", "connect", "wlan0"]]
    device["time"] = 359
    module.check("wlan0", 3, 300)
    assert len([call for call in calls if "connect" in call]) == 1
    device["time"] = 360
    module.check("wlan0", 3, 300)
    assert len([call for call in calls if "connect" in call]) == 2
    device.update(state=100, addresses="IP4.ADDRESS[1]:192.0.2.5/24")
    for _tick in range(20):
        device["time"] += 30
        module.check("wlan0", 3, 300)
    assert len([call for call in calls if "connect" in call]) == 2
    assert "WiFi recovered" in capsys.readouterr().out


@pytest.mark.parametrize(
    "overrides",
    [
        {"radio": "disabled"},
        {"managed": "no"},
        {"type": "ethernet"},
        {"state": 20},
        {"state": 50},
        {"error": True},
    ],
)
def test_preserves_disabled_unmanaged_and_activating_devices(helper, overrides):
    module, device, calls = helper
    # Two genuine failures before NetworkManager starts reporting an indeterminate state.
    module.check("wlan0", 3, 300)
    module.check("wlan0", 3, 300)
    device_before = device.copy()
    device.update(overrides)
    for _ in range(3):
        module.check("wlan0", 3, 300)
    assert not any("connect" in call for call in calls)

    device.clear()
    device.update(device_before)
    module.check("wlan0", 3, 300)
    assert sum("connect" in call for call in calls) == 1


def test_interrupted_save_preserves_last_record_and_does_not_reconnect(helper, monkeypatch):
    module, _, calls = helper
    module.check("wlan0", 2, 300)
    previous = module.STATE.read_bytes()

    def disk_full(path, contents):
        path.write_bytes(contents[:5].encode())
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "write_text", disk_full)
        with pytest.raises(OSError, match="disk full"):
            module.check("wlan0", 2, 300)
    assert module.STATE.read_bytes() == previous
    assert not any("connect" in call for call in calls)

    module.check("wlan0", 2, 300)
    assert sum("connect" in call for call in calls) == 1


def test_cooldown_survives_healthy_reading_followed_by_new_outage(helper):
    module, device, calls = helper
    module.check("wlan0", 1, 300)
    device.update(state=100, addresses="IP4.ADDRESS[1]:192.0.2.1/24")
    module.check("wlan0", 1, 300)
    device.update(state=30, time=299)
    module.check("wlan0", 1, 300)
    assert sum("connect" in call for call in calls) == 1
    device["time"] = 300
    module.check("wlan0", 1, 300)
    assert sum("connect" in call for call in calls) == 2


@pytest.mark.parametrize(
    "address,healthy",
    [
        ("192.0.2.4/24", True),
        ("2001:db8::4/64", True),
        ("fe80::123/64", False),
        ("169.254.3.4/16", False),
        ("", False),
    ],
)
def test_requires_association_and_usable_address(helper, address, healthy):
    module, device, _ = helper
    device.update(state=100, addresses=f"IP6.ADDRESS[1]:{address}")
    assert module.health("wlan0") is healthy
    device["state"] = 30
    assert module.health("wlan0") is False


def test_brief_drop_does_not_reconnect_and_next_outage_gets_full_grace(helper):
    module, device, calls = helper
    module.check("wlan0", 3, 300)
    module.check("wlan0", 3, 300)
    device.update(state=100, addresses="IP4.ADDRESS[1]:192.0.2.5/24")
    module.check("wlan0", 3, 300)
    device["state"] = 30
    module.check("wlan0", 3, 300)
    module.check("wlan0", 3, 300)
    assert not any("connect" in call for call in calls)


@pytest.mark.parametrize("record", ["{", "[]", '{"failures": "two", "last_attempt": 0}'])
def test_invalid_state_starts_a_fresh_grace_period(helper, record):
    module, _, calls = helper
    module.STATE.parent.mkdir()
    module.STATE.write_text(record)
    module.check("wlan0", 2, 300)
    assert not any("connect" in call for call in calls)
    module.check("wlan0", 2, 300)
    assert sum("connect" in call for call in calls) == 1
