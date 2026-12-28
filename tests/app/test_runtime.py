import asyncio
import json
from contextlib import suppress
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from test_deadlines import FakeClock
from test_mixer import mixer_controller, select
from test_services import services
from websockets.asyncio.server import serve

from stagebox.config import Configuration, SiteConfig
from stagebox.controller import Controller
from stagebox.runtime import QLC_REPLY_TIMEOUT_MS, Runtime
from stagebox.state import QlcCommand


def test_real_qlc_connection_discovers_cues_and_polls_without_hardware():
    async def exercise():
        config, _, _ = services()
        received = []
        finished = asyncio.Event()

        async def qlc(connection):
            async for payload in connection:
                received.append(payload)
                if payload == "QLC+API|getFunctionsList":
                    await connection.send("QLC+API|getFunctionsList|81|Full")
                elif payload == "QLC+API|getFunctionStatus|81":
                    await connection.send("QLC+API|getFunctionStatus|Running")
                    finished.set()

        async with serve(qlc, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            controller = Controller(Configuration(config.dashboard, SiteConfig(qlc_url=f"ws://127.0.0.1:{port}")))
            runtime = Runtime(controller)
            await runtime.start()
            try:
                await asyncio.wait_for(finished.wait(), 3)
                await asyncio.sleep(0.05)
                assert controller.lighting.by_name == {"full": 81}
                assert controller.lighting.active == {"full": True}
                assert not any("setFunctionStatus" in p for p in received)
            finally:
                await runtime.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("dmx_failed", [False, True])
def test_a_failed_qlc_stop_invalidates_release_and_never_publishes_off(dmx_failed):
    async def exercise():
        config, _, _ = services()
        controller = Controller(config, FakeClock())
        controller.lighting.connected = True
        controller.lighting.by_name = {"full": 1}
        controller.lighting.by_id = {1: "full"}
        power = controller.power
        power.link(True)
        power.report("power/lights/state", {"session": "boot", "sequence": 1, "actual": True})
        state = power.states["lights"]
        if dmx_failed:
            controller.lighting.dmx_status = "failed"
        runtime = Runtime(controller)
        published = []

        async def failed_send(payload):
            return False

        async def record(command):
            published.append(command)

        runtime.qlc.send = failed_send
        runtime.mqtt.send = record
        runtime.enqueue(power.shutdown("lights"))
        tasks = [asyncio.create_task(runtime._drain()), asyncio.create_task(runtime._drain_mqtt())]
        try:
            await asyncio.sleep(0.1)
            assert published == []
            assert not state.interlock
            assert state.desired is False and state.actual is True
            assert runtime.queue.empty()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "fault,when",
    [(None, None), *[(fault, when) for fault in ("failed", "overdue") for when in ("planning", "queued", "draining")]],
)
def test_mqtt_keeps_running_during_slow_qlc_shutdown_but_off_waits_for_the_barrier(fault, when):
    async def exercise():
        config, _, _ = services()
        controller = Controller(config, FakeClock())
        power = controller.power
        power.link(True)
        power.report("power/lights/state", {"session": "boot", "sequence": 1, "actual": True})
        controller.lighting.connected = True
        controller.lighting.by_name = {f.name.lower(): i for i, f in enumerate(config.dashboard.functions, 1)}
        controller.lighting.by_id = {i: name for name, i in controller.lighting.by_name.items()}
        if fault:
            controller.config.site.qlc_dmx_recovery_script = "/unused/dmx-helper"
            controller.health.observe("dmx", True, "Output verified")

        def fail_output():
            if fault == "failed":
                controller.lighting.dmx_status = "failed"
            else:
                controller.clock.elapsed = 90_001
                power.report("power/lights/state", {"session": "boot", "sequence": 2, "actual": True})
            assert not controller.lighting.output_available

        runtime = Runtime(controller)
        stopping, release, holding, off = (asyncio.Event() for _ in range(4))
        order = []

        async def qlc(payload):
            stopping.set()
            await release.wait()
            order.append("stop")
            return True

        async def mqtt(topic, payload, **kwargs):
            on = json.loads(payload)["on"]
            order.append("hold" if on else "off")
            (holding if on else off).set()

        runtime.qlc.send = qlc
        runtime.mqtt.connection = SimpleNamespace(publish=mqtt)
        if when == "planning":
            fail_output()
        runtime.enqueue(power.shutdown("lights"))
        if when == "queued":
            fail_output()
        tasks = [asyncio.create_task(runtime._drain()), asyncio.create_task(runtime._drain_mqtt())]
        try:
            await asyncio.wait_for(stopping.wait(), 1)
            if when == "draining":
                fail_output()
            runtime.enqueue(power.publish("lights"))
            await asyncio.wait_for(holding.wait(), 1)
            assert not off.is_set() and power.states["lights"].actual is True
            release.set()
            await asyncio.wait_for(off.wait(), 1)
            assert order == ["hold", "stop", "stop", "off"]
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    asyncio.run(exercise())


def test_a_slow_mqtt_publish_coalesces_repeated_intent_instead_of_replaying_a_backlog():
    from stagebox.state import PowerCommand

    async def exercise():
        config, _, _ = services()
        controller = Controller(config, FakeClock())
        power = controller.power
        power.link(True)
        power.report("power/lights/state", {"session": "boot", "sequence": 1, "actual": False})
        state = power.states["lights"]
        state.desired = True
        runtime = Runtime(controller)
        entered, release, finished = (asyncio.Event() for _ in range(3))
        wire = []

        async def mqtt(topic, payload, **kwargs):
            wire.append(json.loads(payload)["on"])
            if len(wire) == 1:
                entered.set()
                await release.wait()
            else:
                finished.set()

        runtime.mqtt.connection = SimpleNamespace(publish=mqtt)
        runtime.enqueue(power.publish("lights"))
        task = asyncio.create_task(runtime._drain_mqtt())
        try:
            await asyncio.wait_for(entered.wait(), 1)
            state.desired = False
            for _ in range(200):
                runtime.enqueue([PowerCommand("power/lights/set", "boot", False)])
            release.set()
            await asyncio.wait_for(finished.wait(), 1)
            assert wire == [True, False]
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(exercise())


def test_real_drain_skips_superseded_queued_presets():
    async def exercise():
        controller, session, _ = mixer_controller(dispatch=False)
        runtime = Runtime(controller)
        controller.emit = runtime.enqueue
        sent = []
        finished = asyncio.Event()

        async def send(payload):
            sent.append(payload)
            if payload.endswith(
                f"|{controller.lighting.by_name['stagebox hall mixer spooky random mixed fade fast']}|1"
            ):
                finished.set()
            return True

        runtime.qlc.send = send
        for palette in ("rainbow", "rgb", "rainbow", "spooky"):
            assert select(controller, session, field="palette", value=palette)
        task = asyncio.create_task(runtime._drain())
        try:
            await asyncio.wait_for(finished.wait(), 2)
            starts = [
                controller.lighting.by_id[int(payload.split("|")[2])] for payload in sent if payload.endswith("|1")
            ]
            assert starts == ["stagebox hall mixer spooky random mixed fade fast"]
            assert runtime.queue.empty()
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    asyncio.run(exercise())


@pytest.mark.parametrize("missing", ["discovery", "status"])
def test_stalled_status_scan_reconnects_before_accepting_more_status_evidence(missing):
    async def exercise():
        config, _, _ = services()
        clock = FakeClock()
        missed, recovered = asyncio.Event(), asyncio.Event()
        connections = 0

        async def qlc(connection):
            nonlocal connections
            connections += 1
            current = connections
            async for payload in connection:
                if payload == "QLC+API|getFunctionsList":
                    if missing == "discovery" and current == 1:
                        missed.set()
                        continue
                    await connection.send("QLC+API|getFunctionsList|81|Full")
                elif payload == "QLC+API|getFunctionStatus|81":
                    if current == 1:
                        missed.set()
                    else:
                        await connection.send("QLC+API|getFunctionStatus|Running")
                        recovered.set()

        async with serve(qlc, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            controller = Controller(
                Configuration(config.dashboard, SiteConfig(qlc_url=f"ws://127.0.0.1:{port}")), clock
            )
            runtime = Runtime(controller)
            await runtime.start()
            try:
                await asyncio.wait_for(missed.wait(), 3)
                clock.elapsed = QLC_REPLY_TIMEOUT_MS - 1
                await runtime._poll()
                await runtime._tick()
                assert connections == 1
                clock.wall += 3_600_000
                controller.qlc_report("FUNCTION|81|Stopped")
                clock.elapsed += 1
                await runtime._tick()
                await asyncio.wait_for(recovered.wait(), 3)
                assert connections == 2
            finally:
                await runtime.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("count", [637, 2501])
def test_progressing_scan_can_outlast_the_poll_interval_without_reconnecting(monkeypatch, count):
    async def exercise():
        config, _, _ = services()
        clock = FakeClock()
        controller = Controller(config, clock)
        runtime = Runtime(controller)
        controller.emit = runtime.enqueue
        connection = SimpleNamespace(close=AsyncMock())
        runtime.qlc.connection = connection
        completed = asyncio.Event()
        requests = []
        sleep = asyncio.sleep

        async def paced(_):
            clock.elapsed += 50
            await sleep(0)

        async def send(payload):
            requests.append(payload)
            if payload == "QLC+API|getFunctionsList":
                controller.qlc_report(payload + "|" + "|".join(f"{i}|Fixture {i}" for i in range(1, count + 1)))
            else:
                await runtime._poll()
                await runtime._tick()
                controller.qlc_report("QLC+API|getFunctionStatus|Stopped")
                if payload.endswith(f"|{count}"):
                    completed.set()
            return True

        monkeypatch.setattr("stagebox.runtime.asyncio.sleep", paced)
        runtime.qlc.send = send
        controller.qlc_link(True)
        task = asyncio.create_task(runtime._drain())
        try:
            await asyncio.wait_for(completed.wait(), 5)
            assert clock.elapsed > (30_000 if count == 637 else 120_000)
            assert requests == ["QLC+API|getFunctionsList"] + [
                f"QLC+API|getFunctionStatus|{i}" for i in range(1, count + 1)
            ]
            assert controller.lighting.poll_current is None
            assert controller.lighting.request_started is None
            connection.close.assert_not_awaited()
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    asyncio.run(exercise())


def test_runtime_schedules_qlc_discovery_every_two_minutes(monkeypatch):
    async def exercise():
        config, _, _ = services()
        controller = Controller(Configuration(config.dashboard, SiteConfig(qlc_url="ws://127.0.0.1:1")))
        runtime = Runtime(controller)
        intervals = []

        async def idle():
            await asyncio.Event().wait()

        def periodic(seconds, callback):
            intervals.append((seconds, callback))
            return idle()

        monkeypatch.setattr("stagebox.runtime.periodic", periodic)
        await runtime.start()
        await runtime.stop()
        assert intervals == [(1, runtime._tick), (120, runtime._poll)]

    asyncio.run(exercise())


@pytest.mark.parametrize("phase", ["queued", "sent"])
def test_queue_overflow_recovers_an_abandoned_status_scan_on_a_fresh_connection(phase):
    async def exercise():
        config, _, _ = services()
        clock = FakeClock()
        queued, sent, released, recovered = (asyncio.Event() for _ in range(4))
        connections = 0
        queries = []

        async def qlc(connection):
            nonlocal connections
            connections += 1
            current = connections
            async for payload in connection:
                queries.append((current, payload))
                if payload == "QLC+API|getFunctionsList":
                    await connection.send(payload + ("|81|Full" if current == 1 else "|82|Full|83|Additional cue"))
                elif current == 1:
                    sent.set()  # Deliberately leave this request unanswered.
                else:
                    await connection.send("QLC+API|getFunctionStatus|Running")

        async with serve(qlc, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            controller = Controller(
                Configuration(config.dashboard, SiteConfig(qlc_url=f"ws://127.0.0.1:{port}")), clock
            )
            runtime = Runtime(controller)
            runtime.queue = asyncio.Queue(maxsize=2)
            original_send = runtime.qlc.send

            async def hold_discovery(payload):
                result = await original_send(payload)
                if phase == "queued" and connections == 1 and payload == "QLC+API|getFunctionsList":
                    await released.wait()
                return result

            runtime.qlc.send = hold_discovery
            await runtime.start()

            def emit(commands):
                runtime.enqueue(commands)
                if any(c.payload == "QLC+API|getFunctionStatus|81" for c in commands if isinstance(c, QlcCommand)):
                    queued.set()
                if controller.lighting.observed.get("additional cue"):
                    recovered.set()

            controller.emit = emit
            lighting = controller.lighting
            try:
                await asyncio.wait_for(queued.wait() if phase == "queued" else sent.wait(), 3)
                assert lighting.poll_current == 81
                assert lighting.request_started == (None if phase == "queued" else 0)
                clock.elapsed = 10_000
                runtime.enqueue([QlcCommand("QLC+API|getFunctionsList")] * 3)
                assert runtime.queue.empty()
                assert lighting.poll_current == 81
                assert lighting.request_started == (10_000 if phase == "queued" else 0)
                deadline = lighting.request_started + QLC_REPLY_TIMEOUT_MS
                clock.elapsed += 5000
                runtime.enqueue([QlcCommand("QLC+API|getFunctionsList")] * 3)
                assert lighting.request_started == deadline - QLC_REPLY_TIMEOUT_MS
                released.set()
                await runtime._poll()
                assert runtime.queue.empty()  # Do not reuse an ambiguous reply stream.
                clock.elapsed = deadline - 1
                await runtime._tick()
                assert connections == 1
                clock.elapsed = deadline
                await runtime._tick()
                await asyncio.wait_for(recovered.wait(), 3)
                assert connections == 2
                assert ((1, "QLC+API|getFunctionStatus|81") in queries) == (phase == "sent")
                assert (2, "QLC+API|getFunctionStatus|82") in queries
                assert (2, "QLC+API|getFunctionStatus|83") in queries
                assert lighting.by_id == {82: "full", 83: "additional cue"}
                assert lighting.observed == {"full": True, "additional cue": True}
                assert lighting.poll_current is None and lighting.request_started is None
            finally:
                released.set()
                await runtime.stop()

    asyncio.run(exercise())
