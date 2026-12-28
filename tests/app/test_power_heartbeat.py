"""Controller-driven heartbeats recover without unsolicited periodic plug reports."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from test_deadlines import FakeClock
from test_services import services

from stagebox.config import Configuration, SiteConfig
from stagebox.controller import Controller
from stagebox.state import PowerCommand, PowerQuery
from stagebox.transports import MqttClient


@pytest.mark.parametrize("grouped", [False, True])
def test_discovery_retries_lost_reports_and_recovers_after_controller_reconnection(grouped):
    config, _, _ = services()
    site = SiteConfig.model_validate(
        {
            "powerDevices": [
                {"name": name, "label": name, "topic": "power/" + name, "lighting": False}
                for name in (["rack", "speakers"] if grouped else ["lights"])
            ],
            "powerGroups": (
                [{"name": "sound", "label": "Sound", "members": ["rack", "speakers"], "delay_ms": 2000}]
                if grouped
                else []
            ),
        }
    )
    clock = FakeClock()
    controller = Controller(Configuration(config.dashboard, site), clock)
    power = controller.power
    queries = [PowerQuery(device.topic + "/get") for device in site.powerDevices]
    assert power.tick() == []  # No offline sends.
    power.link(True)
    assert power.tick() == queries
    assert power.tick() == []
    clock.wall -= 3_600_000
    clock.elapsed = 29_999
    assert power.tick() == []
    clock.elapsed = 30_000
    assert power.tick() == queries  # Initial queries or responses may be lost.

    def report(sequence):
        for device in site.powerDevices:
            power.report(device.topic + "/state", {"actual": False, "session": "boot", "sequence": sequence})

    report(1)
    assert all(state.reachable for state in power.states.values())
    commands = power.tick()
    assert len(commands) == len(queries)
    assert all(isinstance(command, PowerCommand) and command.on is False for command in commands)
    assert not any(power.valid(query) for query in queries)
    report(2)
    clock.elapsed += 30_000
    assert all(isinstance(command, PowerCommand) for command in power.tick())

    # Lost replies expire contact; only read-only discovery is then permitted.
    clock.elapsed += 30_001
    assert power.tick() == queries
    assert not any(state.reachable for state in power.states.values())
    assert all(power.valid(query) for query in queries)
    report(3)
    assert all(state.reachable for state in power.states.values())
    power.link(False)
    assert power.tick() == []
    assert not any(power.valid(query) for query in queries)
    power.link(True)
    assert power.tick() == queries
    report(4)
    assert all(state.reachable for state in power.states.values())


def test_state_queries_use_non_retained_qos_zero_and_cannot_address_other_devices():
    async def exercise():
        config, _, _ = services()
        controller = Controller(config, FakeClock())
        transport = MqttClient(controller)
        published = []

        async def publish(*args, **kwargs):
            published.append((args, kwargs))

        query = PowerQuery("power/lights/get")
        await transport.send(query)
        assert published == []
        transport.connection = SimpleNamespace(publish=publish)
        controller.mqtt_link(True)
        for command in controller.power.tick():
            await transport.send(command)
        assert len(published) == 1
        assert published[0][0][0] == "power/lights/get"
        assert published[0][1] == {"qos": 0, "retain": False}
        request = json.loads(published[0][0][1])["request"]
        assert request == controller.power.states["lights"].reply.id
        await transport.send(PowerQuery("power/other/get"))
        controller.power.report(
            "power/lights/state", {"actual": False, "session": "boot", "sequence": 1, "request": request}
        )
        await transport.send(query)  # Queued discovery is skipped after fresh evidence arrives.
        assert len(published) == 1

    asyncio.run(exercise())
