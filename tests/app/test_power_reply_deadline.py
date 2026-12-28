"""Reply deadlines measure published requests and tolerate bounded recovery."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_deadlines import FakeClock
from test_services import services

from stagebox.config import Configuration, SiteConfig
from stagebox.controller import Controller
from stagebox.state import PowerCommand, PowerQuery
from stagebox.transports import MqttClient
from stagebox.web import create_app


def setup(grouped=False):
    config, _, _ = services()
    names = ["rack", "speakers"] if grouped else ["lights"]
    site = SiteConfig.model_validate(
        {
            "powerDevices": [
                {"name": name, "label": name, "topic": "power/" + name, "lighting": False} for name in names
            ],
            "powerGroups": [{"name": "sound", "label": "Sound", "members": names, "delay_ms": 2000}] if grouped else [],
        }
    )
    clock = FakeClock()
    controller = Controller(Configuration(config.dashboard, site), clock)
    controller.mqtt_link(True)
    for name in names:
        report(controller.power, name=name)
    return controller, clock


def report(power, request=None, name="lights", actual=False, session="boot"):
    state = power.states[name]
    power.report(
        "power/" + name + "/state",
        {
            "session": session,
            "sequence": state.sequence + 1,
            "actual": actual,
            "request": request,
        },
    )


def publish(power):
    commands = power.tick()
    return [(command, power.request(command)) for command in commands if power.valid(command)]


@pytest.mark.parametrize("elapsed, caption", [(5000, "Retrying"), (60_001, "Unreachable")])
def test_health_controls_and_validation_share_current_status_before_the_next_tick(elapsed, caption):
    from test_health import healthy_controller

    controller, clock = healthy_controller()
    power = controller.power
    state = power.states["lights"]
    state.actual = state.desired = True
    command = power.publish("lights")[0]
    power.request(command)
    clock.elapsed = elapsed  # Deliberately do not run the housekeeping tick.
    assert state.reachable  # The stored report remains evidence, not the status decision.
    assert not power.powered and not power.status("lights").ready
    check = next(c for c in controller.health.report()["checks"] if c["id"] == "power:lights")
    assert not check["ok"]
    button = controller.model.sections("Lighting")[0]["buttons"][0]
    assert button["label"] == caption and not button["enabled"]
    assert controller.model.health()["power"]["lights"] == power.status("lights").public()
    if caption == "Unreachable":
        assert not power.valid(command)
    assert state.actual is True and state.desired is True


def test_five_second_timeout_retries_and_current_reply_restores_health_and_controls():
    controller, clock = setup()
    power = controller.power
    state = power.states["lights"]
    state.actual = state.desired = True
    first = publish(power)[0][1]
    clock.elapsed = 4999
    assert publish(power) == [] and not power.status("lights").preFail
    clock.elapsed = 5000
    retried = publish(power)
    assert len(retried) == 1 and isinstance(retried[0][0], PowerCommand)
    current = retried[0][1]
    assert current != first and power.status("lights").preFail and state.reachable
    assert state.actual is True and state.desired is True
    assert power.toggle("lights") == []
    assert power.tick() == []  # No retries on intervening one-second ticks.
    button = controller.model.sections("Sound")[0]["buttons"][0]
    assert button["label"] == "Retrying" and not button["enabled"]
    with TestClient(create_app(controller, hardware=False)) as client:
        health = client.get("/stagebox/health").json()
        check = next(c for c in health["checks"] if c["id"] == "power:lights")
        assert not check["ok"] and check["detail"] == "Reply overdue; retrying"
        assert health["power"]["lights"]["preFail"] is True
    clock.elapsed += 1
    report(power, current, actual=True)
    assert not power.status("lights").preFail and state.reachable and state.reply is None
    assert controller.model.sections("Sound")[0]["buttons"][0]["enabled"]
    assert publish(power) == []
    clock.elapsed = 35_000
    assert len(publish(power)) == 1  # Normal cadence resumes after the last assertion.


@pytest.mark.parametrize("jump", [-3_600_000, 3_600_000])
def test_unsolicited_obsolete_and_late_reports_cannot_extend_failure_window(jump):
    controller, clock = setup()
    power = controller.power
    state = power.states["lights"]
    first = publish(power)[0][1]
    clock.wall += jump
    for elapsed in range(5000, 60_001, 5000):
        clock.elapsed = elapsed
        retries = publish(power)
        assert len(retries) == 1 and isinstance(retries[0][0], PowerCommand)
        assert power.status("lights").preFail and state.reply.started == 0
        report(power, first)  # Old request IDs still carry real output evidence.
        report(power)  # Spontaneous telemetry is not a heartbeat acknowledgement.
        assert power.status("lights").preFail
    clock.elapsed = 60_001
    publish(power)
    assert not state.reachable and not power.status("lights").preFail
    assert state.actual is False and state.desired is False
    report(power, first)
    assert not state.reachable
    # Down devices are probed without renewing the plug watchdog.
    clock.elapsed = 90_001
    query, current = publish(power)[0]
    assert isinstance(query, PowerQuery)
    clock.elapsed += 5001
    report(power, current)  # Even the latest reply is stale beyond its deadline.
    assert not state.reachable
    clock.elapsed += 30_000
    query, current = publish(power)[0]
    report(power, current)
    assert state.reachable and not power.status("lights").preFail


def test_deadline_starts_when_sent_and_retries_do_not_move_the_original_deadline():
    async def exercise():
        controller, clock = setup()
        power = controller.power
        transport = MqttClient(controller)
        wire = []

        async def send(topic, payload, **kwargs):
            wire.append((topic, json.loads(payload)))

        transport.connection = SimpleNamespace(publish=send)
        command = power.tick()[0]  # Generated and queued, not yet on MQTT.
        clock.elapsed = 4000
        assert power.tick() == [] and not power.status("lights").preFail
        await transport.send(command)
        assert power.states["lights"].reply.started == 4000
        clock.elapsed = 8999
        assert power.tick() == []
        clock.elapsed = 9000
        retry = power.tick()[0]
        await transport.send(retry)
        assert len(wire) == 2 and wire[0][1]["request"] != wire[1][1]["request"]
        assert power.status("lights").preFail
        assert power.states["lights"].reply.started == 4000
        controller.mqtt_link(False)
        assert not power.status("lights").preFail and not power.states["lights"].reachable
        assert power.states["lights"].reply is None
        controller.mqtt_link(True)
        assert isinstance(power.tick()[0], PowerQuery)

    asyncio.run(exercise())


def test_a_blocked_publish_queue_cannot_accumulate_retries_each_tick():
    controller, clock = setup()
    power = controller.power
    publish(power)
    clock.elapsed = 5000
    assert len(power.tick()) == 1
    # Leave that retry queued: only one further request may queue per five seconds.
    for elapsed in range(6000, 10_000, 1000):
        clock.elapsed = elapsed
        assert power.tick() == []
    clock.elapsed = 10_000
    assert len(power.tick()) == 1
    assert power.states["lights"].reply.started == 0


def test_group_retries_do_not_start_the_next_load_or_reset_operator_intent():
    controller, clock = setup(grouped=True)
    power = controller.power
    group = power.site.powerGroups[0]
    publish(power)
    # Confirm initial OFF assertions, then begin the ON sequence.
    for name in group.members:
        report(power, (power.states[name].reply.id if power.states[name].reply else None), name=name)
    assert power.groups.toggle(group)
    publish(power)
    clock.elapsed = 5000
    retries = publish(power)
    assert retries and all(not c.on for c, _ in retries if c.topic == "power/speakers/set")
    assert power.groups.saved["sound"].desired is True
    assert power.groups.status(group)["preFail"] is True
    report(power, name="rack", actual=True)
    clock.elapsed += 2001
    assert all(not c.on for c, _ in publish(power) if c.topic == "power/speakers/set")
    assert power.groups.saved["sound"].index == 0
    for name in group.members:
        report(
            power, (power.states[name].reply.id if power.states[name].reply else None), name=name, actual=name == "rack"
        )
    power.tick()
    clock.elapsed += 2000
    commands = publish(power)
    assert any(c.topic == "power/speakers/set" and c.on for c, _ in commands)


@pytest.mark.parametrize("overdue_member", ["rack", "speakers"])
@pytest.mark.parametrize("elapsed,caption", [(5000, "Retrying"), (60_001, "Unreachable")])
def test_unavailable_sound_group_rejects_toggle_without_starting_audio_shutdown(overdue_member, elapsed, caption):
    controller, clock = setup(grouped=True)
    power = controller.power
    group = power.site.powerGroups[0]
    for name in group.members:
        report(power, name=name, actual=True)
    state = power.groups.begin(group, True)
    state.phase = "settled"
    publish(power)
    for name in group.members:
        if name != overdue_member:
            report(power, power.states[name].reply.id, name=name, actual=True)
    clock.elapsed = elapsed  # No housekeeping tick updates the stored reachability.
    status = power.groups.status(group)
    assert status["actual"] is True and not status["pending"]
    assert status["preFail"] == (caption == "Retrying")
    assert status["reachable"] == (caption == "Retrying")
    assert power.states[overdue_member].reachable
    shutdowns, emitted = [], []
    controller.sound_shutdown = shutdowns.append
    controller.emit = emitted.extend
    _, session = controller.session(None)
    button = controller.model.sections("Sound")[0]["buttons"][0]
    assert button["label"] == caption and not button["enabled"]
    assert not controller.action(session, {"action": "togglePower", "device": group.name})
    assert not power.audio_hold and not shutdowns and not emitted
    assert power.groups.saved[group.name].desired is True
    if caption == "Unreachable":
        return
    # A current reply restores the normal fade-before-OFF path.
    publish(power)
    report(power, power.states[overdue_member].reply.id, name=overdue_member, actual=True)
    controller.action(session, {"action": "togglePower", "device": group.name})
    assert power.audio_hold and shutdowns == [group.name]
