"""Health consumers agree, including fresh evidence and bounded network probes."""

import asyncio
import json
import subprocess
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from test_deadlines import FakeClock
from test_services import services

from stagebox.audio_shutdown import SoundShutdown
from stagebox.config import AudioConfig, Configuration, SiteConfig
from stagebox.controller import Controller
from stagebox.dmx import QLC_DMX_CLEAN_MS, QLC_DMX_RESTART_TIMEOUT_MS, DmxOutputRecovery
from stagebox.health_checks import HealthChecks, internet, panel
from stagebox.runtime import Runtime
from stagebox.web import create_app


def healthy_controller():
    config, _, _ = services()
    clock = FakeClock()
    controller = Controller(config, clock)
    controller.qlc_link(True)
    controller.qlc_report(
        "QLC+API|getFunctionsList|" + "|".join(f"{i}|{f.name}" for i, f in enumerate(config.dashboard.functions, 1))
    )
    controller.mqtt_link(True)
    controller.power.report("power/lights/state", {"actual": False, "session": "boot", "sequence": 1})
    controller.health.observe("internet", True, "Internet reachable")
    return controller, clock


def test_one_report_drives_health_route_and_dashboard_even_when_supplies_are_off():
    controller, _ = healthy_controller()
    with TestClient(create_app(controller, hardware=False)) as client:
        response = client.get("/stagebox/health")
        assert response.status_code == 200
        assert response.json()["summary"] == "OK"
        assert response.json()["failures"] == []
        assert all(check["ok"] for check in response.json()["checks"])
        assert client.get("/api/state").json()["health"]["checks"] == response.json()["checks"]
        controller.mqtt_link(False)
        controller.health.observe("internet", False, "Connectivity endpoints unreachable")
        response = client.get("/stagebox/health")
        assert response.status_code == 503
        report = client.get("/api/state").json()["health"]
        assert response.json()["summary"] == report["summary"]
        assert report["failures"] == [
            "MQTT connection unavailable",
            "Lights status unavailable",
            "Internet connection unavailable",
        ]
        assert report["summary"] == ", ".join(report["failures"])


def test_expiry_uses_elapsed_time_and_cannot_leave_a_dead_monitor_green():
    controller, clock = healthy_controller()
    health = controller.health
    clock.wall -= 3_600_000
    clock.elapsed = 90_001
    report = health.report()
    assert not report["ok"]
    assert next(c for c in report["checks"] if c["id"] == "internet")["detail"] == "Check overdue"
    health.observe("internet", True, "Internet reachable")
    clock.elapsed = 120_001
    report = health.report()
    assert report["failures"] == ["Lights status unavailable"]
    controller.power.report("power/lights/state", {"actual": False, "session": "boot", "sequence": 2})
    assert health.report()["ok"]


def test_optional_checks_are_pending_until_observed_and_fail_independently():
    controller, _ = healthy_controller()
    controller.config.site.panel_health_script = "/usr/local/bin/stagebox-stack-health.sh"
    controller.config.site.audio = AudioConfig(runtime_dir="/run/stagebox-audio", sink="limited")
    health = controller.health
    assert health.report()["failures"] == ["Kiosk unavailable", "Audio output unavailable"]
    health.observe("panel", False, "Kiosk or browser unavailable")
    health.observe("audio", True, "Limited USB output available")
    assert health.report()["failures"] == ["Kiosk unavailable"]
    health.observe("panel", True, "Kiosk and browser running")
    assert health.report()["ok"]


def test_a_connected_controller_with_the_wrong_workspace_fails_cue_health():
    controller, _ = healthy_controller()
    controller.qlc_report("QLC+API|getFunctionsList|2|Other scene")
    report = controller.health.report()
    assert report["failures"] == ["Lighting controls unavailable"]
    assert (
        next(c for c in report["checks"] if c["id"] == "cues")["detail"]
        == "Missing function: Stagebox stage brightness full; Missing function: Stagebox stage colour white"
    )


def test_recovered_group_does_not_report_a_historical_restart_as_an_active_fault():
    config, _, _ = services()
    site = SiteConfig.model_validate(
        {
            "powerDevices": [
                {"name": name, "label": name, "topic": "power/" + name, "lighting": False}
                for name in ["rack", "speakers"]
            ],
            "powerGroups": [{"name": "sound", "label": "Sound", "members": ["rack", "speakers"], "delay_ms": 2000}],
        }
    )
    controller = Controller(Configuration(config.dashboard, site), FakeClock())
    controller.mqtt_link(True)
    for name in ["rack", "speakers"]:
        controller.power.report("power/" + name + "/state", {"actual": False, "session": "boot", "sequence": 1})
    status = controller.power.groups.status(site.powerGroups[0])
    assert status["reason"] == "application restarted" and not status["pending"]
    check = next(c for c in controller.health.report()["checks"] if c["id"] == "group:sound")
    assert check["ok"] and check["detail"] == "No sequencing fault"
    group = controller.power.groups.saved["sound"]
    group.phase = "recovering"
    group.reason = "switch confirmation timed out"
    check = next(c for c in controller.health.report()["checks"] if c["id"] == "group:sound")
    assert not check["ok"] and check["detail"] == "switch confirmation timed out"


def test_checks_subpage_requires_the_maintenance_pin_and_has_a_return_path():
    controller, _ = healthy_controller()
    controller.config.site.pin = "1234"
    with TestClient(create_app(controller, hardware=False)) as client:
        assert client.get("/dashboard/checks").status_code == 200
        assert client.get("/api/state").json()["page"] == "Home"
        assert not client.post("/api/actions", json={"action": "showChecks"}).json()["accepted"]
        client.post("/api/actions", json={"action": "openPin"})
        for digit in "1234":
            client.post("/api/actions", json={"action": "pinDigit", "digit": digit})
        client.post("/api/actions", json={"action": "pinSubmit"})
        response = client.post("/api/actions", json={"action": "showChecks"}).json()
        assert response["page"] == "System checks"
        assert response["health"]["ok"]
        assert client.post("/api/actions", json={"action": "maintenance"}).json()["page"] == "Maintenance"


@pytest.mark.parametrize("first", [204, 302, 200, 503, "timeout"])
def test_internet_probe_requires_204_and_falls_back_without_following_redirects(monkeypatch, first):
    requests = []

    def respond(request):
        requests.append(str(request.url))
        if len(requests) == 1:
            if first == "timeout":
                raise httpx.ConnectTimeout("Unavailable")
            return httpx.Response(first, headers={"location": "https://portal.invalid/login"})
        return httpx.Response(204)

    client = httpx.AsyncClient(transport=httpx.MockTransport(respond), follow_redirects=False)
    monkeypatch.setattr("stagebox.health_checks.httpx.AsyncClient", lambda **kwargs: client)
    assert asyncio.run(internet(["https://primary.invalid/", "https://fallback.invalid/"]))[0]
    assert requests == (
        ["https://primary.invalid/"] if first == 204 else ["https://primary.invalid/", "https://fallback.invalid/"]
    )


def test_internet_fails_when_both_providers_fail(monkeypatch):
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200)))
    monkeypatch.setattr("stagebox.health_checks.httpx.AsyncClient", lambda **kwargs: client)
    assert not asyncio.run(internet(["https://primary.invalid/", "https://fallback.invalid/"]))[0]


def test_slow_primary_leaves_time_for_fallback_within_the_probe_deadline(monkeypatch):
    controller, _ = healthy_controller()
    requests = []
    cancelled = []

    async def respond(request):
        requests.append(str(request.url))
        if len(requests) == 1:
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.append(True)
        return httpx.Response(204)

    client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    monkeypatch.setattr("stagebox.health_checks.httpx.AsyncClient", lambda **kwargs: client)

    async def exercise():
        await HealthChecks(controller)._check(
            "internet", lambda: internet(["https://primary.invalid/", "https://fallback.invalid/"])
        )

    asyncio.run(exercise())
    assert cancelled == [True]
    assert requests == ["https://primary.invalid/", "https://fallback.invalid/"]
    assert controller.health.observations["internet"].ok


def test_gain_restore_failure_overrides_a_good_graph_until_recovery_or_deliberate_mute():
    controller, _ = healthy_controller()
    controller.config.site.audio = AudioConfig(runtime_dir="/unused/audio", sink="limited")
    controller.output_state.observe((10, 11))
    controller.health.observe("audio", True, "Limited USB output available")
    failing = False

    async def restore():
        if failing:
            raise OSError("Gain restoration failed")

    async def stop():
        pass

    async def exercise():
        nonlocal failing
        sound = SoundShutdown(controller, SimpleNamespace(stop=stop), SimpleNamespace(stop_audio=stop))
        sound.output = SimpleNamespace(restore=restore, fade=stop)
        with TestClient(create_app(controller, hardware=False)) as client:

            def check(ok):
                response = client.get("/stagebox/health")
                assert response.status_code == (200 if ok else 503)
                report = response.json()
                assert report["ok"] == ok
                assert client.get("/api/state").json()["health"] == {
                    key: report[key] for key in ("ok", "summary", "failures", "checks")
                }
                return next(c for c in report["checks"] if c["id"] == "audio")

            await sound.prepare_test()
            assert check(True)["ok"]
            failing = True
            await sound.restore()
            assert controller.health.observations["audio"].ok
            assert not controller.output_state.gain_ready
            assert check(False)["detail"] == "Audio gain restoration failed"
            # A fresh, successful graph probe must not hide the runtime failure.
            controller.health.observe("audio", True, "Limited USB output available")
            assert not check(False)["ok"]
            failing = False
            sound.tick()
            await sound.restore_task
            assert check(True)["ok"]
            # Deliberately muted gain is not an audio fault, even after a failure.
            failing = True
            await sound.restore()
            assert not check(False)["ok"]
            await sound.shutdown("")
            assert controller.audio_muted and not controller.output_state.gain_ready
            assert check(True)["ok"]
        await sound.stop()

    asyncio.run(exercise())


def test_probe_failure_does_not_prevent_other_results_and_cancelled_panel_is_reaped(monkeypatch):
    controller, _ = healthy_controller()

    async def exercise():
        checks = HealthChecks(controller)

        async def fail():
            raise OSError("Unavailable")

        async def success():
            return True, "Working"

        await asyncio.gather(checks._check("internet", fail), checks._check("panel", success))
        assert not controller.health.observations["internet"].ok
        assert controller.health.observations["panel"].ok
        process = await asyncio.create_subprocess_exec("sleep", "60")

        async def spawn(*args, **kwargs):
            return process

        monkeypatch.setattr("stagebox.health_checks.asyncio.create_subprocess_exec", spawn)
        task = asyncio.create_task(panel("/unused"))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert process.returncode is not None

    asyncio.run(exercise())


async def observe_dmx(recovery):
    result = await recovery.check()
    recovery.controller.health.observe("dmx", *result)
    return result


def test_dmx_usb_error_restarts_once_and_recovers_only_after_a_clean_connected_period():
    async def exercise():
        controller, clock = healthy_controller()
        controller.config.site.qlc_dmx_recovery_script = "/usr/local/bin/qlc-dmx-helper"
        recovery = DmxOutputRecovery(controller)
        scans = iter(
            [
                {"mode": "run", "marker": "run-1", "error": True},
                {"mode": "run", "marker": "run-2", "error": False},
                {"mode": "run", "marker": "run-2", "error": False},
            ]
        )
        actions = []

        async def invoke(action):
            actions.append(action)
            return (0, json.dumps(next(scans)), "") if action == "scan" else (0, "", "")

        recovery._invoke = invoke
        ok, detail = await observe_dmx(recovery)
        assert not ok and "attempting one QLC restart" in detail
        assert actions == ["scan", "restart"]
        assert recovery.phase == "recovering"
        assert not controller.lighting.output_available
        assert not controller.health.availability()["lighting"]
        assert controller.lighting.reconcile(powered=True) == []

        ok, _ = await observe_dmx(recovery)
        assert not ok and recovery.recovery_marker == "run-2"
        clock.elapsed += QLC_DMX_CLEAN_MS
        ok, detail = await observe_dmx(recovery)
        assert ok and detail == "DMX output recovered after QLC restart."
        controller.health.observe("dmx", ok, detail)
        assert actions == ["scan", "restart", "scan", "scan"]
        assert controller.lighting.output_available
        assert controller.health.availability()["lighting"]

    asyncio.run(exercise())


def test_dmx_error_after_the_single_restart_latches_lighting_unavailable():
    async def exercise():
        controller, _ = healthy_controller()
        controller.config.site.qlc_dmx_recovery_script = "/usr/local/bin/qlc-dmx-helper"
        recovery = DmxOutputRecovery(controller)
        scans = iter(
            [
                {"mode": "run", "marker": "run-1", "error": True},
                {"mode": "run", "marker": "run-2", "error": True},
                {"mode": "run", "marker": "run-2", "error": False},
            ]
        )
        actions = []

        async def invoke(action):
            actions.append(action)
            return (0, json.dumps(next(scans)), "") if action == "scan" else (0, "", "")

        recovery._invoke = invoke
        await observe_dmx(recovery)
        ok, detail = await observe_dmx(recovery)
        assert not ok and "continued after restart" in detail
        assert recovery.phase == "failed"
        assert not controller.lighting.output_available
        assert not controller.health.availability()["lighting"]

        ok, _ = await observe_dmx(recovery)
        assert not ok and recovery.phase == "failed"
        assert actions == ["scan", "restart", "scan", "scan"]

    asyncio.run(exercise())


def test_dmx_recovery_times_out_if_restarted_qlc_never_starts_a_new_run():
    async def exercise():
        controller, clock = healthy_controller()
        controller.config.site.qlc_dmx_recovery_script = "/usr/local/bin/qlc-dmx-helper"
        recovery = DmxOutputRecovery(controller)
        scans = iter(
            [
                {"mode": "run", "marker": "run-1", "error": True},
                {"mode": "run", "marker": "run-1", "error": True},
            ]
        )

        async def invoke(action):
            return (0, json.dumps(next(scans)), "") if action == "scan" else (0, "", "")

        recovery._invoke = invoke
        await observe_dmx(recovery)
        clock.elapsed += QLC_DMX_RESTART_TIMEOUT_MS
        ok, detail = await observe_dmx(recovery)
        assert not ok and "did not restore DMX output" in detail
        assert recovery.phase == "failed"
        assert not controller.lighting.output_available

    asyncio.run(exercise())


@pytest.mark.parametrize("prior_marker", [None, "run-1"])
@pytest.mark.parametrize("failure", ["exception", "invalid", "missing-marker"])
def test_dmx_monitor_outage_recovers_from_restored_clean_scans(prior_marker, failure):
    async def exercise():
        controller, clock = healthy_controller()
        controller.config.site.qlc_dmx_recovery_script = "/unused/dmx-helper"
        recovery = DmxOutputRecovery(controller)
        actions = []
        broken = False

        async def invoke(action):
            actions.append(action)
            assert action == "scan"
            if broken:
                if failure == "exception":
                    raise OSError("temporary log outage")
                if failure == "invalid":
                    return 0, "not json", ""
                return 0, json.dumps({"mode": "run", "marker": None, "error": False}), ""
            return 0, json.dumps({"mode": "run", "marker": prior_marker or "run-2", "error": False}), ""

        recovery._invoke = invoke
        if prior_marker:
            assert (await observe_dmx(recovery))[0]
        broken = True
        assert not (await observe_dmx(recovery))[0]
        assert not controller.lighting.output_available
        broken = False
        assert not (await observe_dmx(recovery))[0]
        assert recovery.phase == "recovering"
        clock.elapsed += QLC_DMX_CLEAN_MS - 1
        assert not (await observe_dmx(recovery))[0]
        clock.elapsed += 1
        assert (await observe_dmx(recovery))[0]
        assert controller.lighting.output_available

    asyncio.run(exercise())


@pytest.mark.parametrize("new_marker", [False, True])
def test_dmx_first_usb_error_during_monitor_only_verification_gets_one_restart(new_marker):
    async def exercise():
        controller, clock = healthy_controller()
        controller.config.site.qlc_dmx_recovery_script = "/unused/dmx-helper"
        recovery = DmxOutputRecovery(controller)
        marker = "run-1"
        broken = True
        error = False
        actions = []

        async def invoke(action):
            actions.append(action)
            if action == "restart":
                return 0, "", ""
            if broken:
                raise OSError("temporary log outage")
            return 0, json.dumps({"mode": "run", "marker": marker, "error": error}), ""

        recovery._invoke = invoke
        assert not (await observe_dmx(recovery))[0]
        broken = False
        assert not (await observe_dmx(recovery))[0]
        assert recovery.phase == "recovering" and recovery.started is None
        clock.elapsed += 30_000
        if new_marker:
            marker = "run-2"
        error = True
        assert not (await observe_dmx(recovery))[0]
        assert actions.count("restart") == 1
        assert recovery.phase == "recovering" and recovery.started == clock.elapsed
        # A subsequent error on the actual restarted launch must still latch.
        marker = "run-3"
        assert not (await observe_dmx(recovery))[0]
        assert recovery.phase == "failed"
        assert actions.count("restart") == 1

    asyncio.run(exercise())


@pytest.mark.parametrize("origin", ["monitor", "automatic", "manual"])
def test_dmx_disconnect_between_probes_requires_a_new_uninterrupted_clean_minute(origin):
    async def exercise():
        controller, clock = healthy_controller()
        controller.config.site.qlc_dmx_recovery_script = "/unused/dmx-helper"
        recovery = DmxOutputRecovery(controller)
        marker = "run-1"
        broken = origin == "monitor"
        error = origin == "automatic"

        async def invoke(action):
            if action == "restart":
                return 0, "", ""
            if broken:
                raise OSError("temporary log outage")
            return 0, json.dumps({"mode": "run", "marker": marker, "error": error}), ""

        def reconnect():
            controller.qlc_link(False)
            controller.qlc_link(True)
            controller.qlc_report(
                "QLC+API|getFunctionsList|"
                + "|".join(f"{i}|{f.name}" for i, f in enumerate(controller.config.dashboard.functions, 1))
            )
            assert controller.lighting.ready

        recovery._invoke = invoke
        if origin == "manual":
            recovery.prepare_manual_restart()
            await recovery.manual_restart()
        else:
            assert not (await observe_dmx(recovery))[0]
        broken = error = False
        marker = "run-2"
        assert not (await observe_dmx(recovery))[0]
        for _ in range(2):
            clock.elapsed += 30_000
            reconnect()  # No monitor probe observes the disconnected state.
            clock.elapsed += 30_000
            assert not (await observe_dmx(recovery))[0]
            assert not controller.lighting.output_available
        clock.elapsed += QLC_DMX_CLEAN_MS - 1
        assert not (await observe_dmx(recovery))[0]
        clock.elapsed += 1
        assert (await observe_dmx(recovery))[0]
        assert controller.lighting.output_available

    asyncio.run(exercise())


@pytest.mark.parametrize("origin", ["monitor", "automatic", "manual"])
@pytest.mark.parametrize("interruption", ["scan", "inactive", "disconnected"])
def test_dmx_monitor_verification_outage_does_not_become_a_restart_timeout(origin, interruption):
    async def exercise():
        controller, clock = healthy_controller()
        controller.config.site.qlc_dmx_recovery_script = "/unused/dmx-helper"
        recovery = DmxOutputRecovery(controller)
        marker = "run-1"
        error = origin == "automatic"
        broken = origin == "monitor"
        mode = "run"
        actions = []

        async def invoke(action):
            actions.append(action)
            if action == "restart":
                return 0, "", ""
            if broken:
                raise OSError("temporary log outage")
            return 0, json.dumps({"mode": mode, "marker": marker, "error": error}), ""

        recovery._invoke = invoke
        if origin == "manual":
            recovery.prepare_manual_restart()
            await recovery.manual_restart()
        else:
            assert not (await observe_dmx(recovery))[0]
        broken = error = False
        if origin != "monitor":
            marker = "run-2"
        assert not (await observe_dmx(recovery))[0]
        assert recovery.phase == "recovering"
        clock.elapsed += 30_000
        broken = interruption == "scan"
        mode = "inactive" if interruption == "inactive" else "run"
        if interruption == "disconnected":
            controller.qlc_link(False)
        assert not (await observe_dmx(recovery))[0]
        clock.elapsed += QLC_DMX_RESTART_TIMEOUT_MS
        assert not (await observe_dmx(recovery))[0]
        assert not controller.lighting.output_available

        broken = False
        mode = "run"
        controller.qlc_link(True)
        controller.qlc_report(
            "QLC+API|getFunctionsList|"
            + "|".join(f"{i}|{f.name}" for i, f in enumerate(controller.config.dashboard.functions, 1))
        )
        assert not (await observe_dmx(recovery))[0]
        if origin == "monitor":
            assert recovery.phase == "recovering"
            clock.elapsed += QLC_DMX_CLEAN_MS - 1
            assert not (await observe_dmx(recovery))[0]
            clock.elapsed += 1
            assert (await observe_dmx(recovery))[0]
            assert controller.lighting.output_available
            assert "restart" not in actions
        else:
            assert recovery.phase == "failed"
            assert "did not restore DMX output" in controller.lighting.dmx_detail
            clock.elapsed += QLC_DMX_CLEAN_MS
            assert not (await observe_dmx(recovery))[0]
            assert not controller.lighting.output_available
            assert actions.count("restart") == 1

    asyncio.run(exercise())


@pytest.mark.parametrize("first_observation", [True, False])
def test_manual_qlc_restart_uses_runtime_recovery_owner_and_gates_before_request(monkeypatch, first_observation):
    async def exercise():
        controller, clock = healthy_controller()
        controller.config.site.qlc_dmx_recovery_script = "/unused/dmx-helper"
        checks = HealthChecks(controller)
        monkeypatch.setattr("stagebox.runtime.HealthChecks", lambda _: checks)
        runtime = Runtime(controller)
        recovery = checks.dmx
        marker = "run-1"
        actions = []

        async def invoke(action):
            actions.append(action)
            if action == "restart":
                assert not controller.lighting.output_available
                return 0, "", ""
            return 0, json.dumps({"mode": "run", "marker": marker, "error": False}), ""

        async def bypass(action):
            pytest.fail("manual restart bypassed DMX recovery owner")

        recovery._invoke = invoke
        runtime.host.execute = bypass
        controller.host_action = runtime.host_action
        if first_observation:
            assert (await observe_dmx(recovery))[0]
        _, session = controller.session(None)
        session.authorized = True
        session.page = "Maintenance"
        assert controller.action(session, {"action": "qlcRestartConfirm"})
        assert controller.action(session, {"action": "qlcRestart"})
        assert not controller.lighting.output_available
        assert not controller.health.availability()["lighting"]
        assert controller.lighting.reconcile(powered=True) == []
        await asyncio.gather(*runtime.host_tasks)
        assert actions == (["scan"] if first_observation else []) + ["scan", "restart"]
        clock.elapsed += QLC_DMX_CLEAN_MS
        assert not (await observe_dmx(recovery))[0]  # Old launch cannot verify a restart.
        marker = "run-2"
        assert not (await observe_dmx(recovery))[0]
        clock.elapsed += QLC_DMX_CLEAN_MS - 1
        assert not (await observe_dmx(recovery))[0]
        clock.elapsed += 1
        assert (await observe_dmx(recovery))[0]
        assert controller.lighting.output_available

    asyncio.run(exercise())


@pytest.mark.parametrize("manual", [True, False])
def test_dmx_failed_restart_latch_survives_monitor_outage(manual):
    async def exercise():
        controller, clock = healthy_controller()
        controller.config.site.qlc_dmx_recovery_script = "/unused/dmx-helper"
        recovery = DmxOutputRecovery(controller)
        broken = False
        error = not manual
        marker = "run-1"
        actions = []

        async def invoke(action):
            actions.append(action)
            if action == "restart":
                return 1, "", "restart refused"
            if broken:
                raise OSError("temporary log outage")
            return 0, json.dumps({"mode": "run", "marker": marker, "error": error}), ""

        recovery._invoke = invoke
        if manual:
            recovery.prepare_manual_restart()
            await recovery.manual_restart()
        else:
            assert not (await observe_dmx(recovery))[0]
        assert recovery.phase == "failed"
        assert "restart refused" in controller.lighting.dmx_detail
        broken = True
        assert not (await observe_dmx(recovery))[0]
        broken = error = False
        clock.elapsed += QLC_DMX_CLEAN_MS
        assert not (await observe_dmx(recovery))[0]
        assert recovery.phase == "failed"
        assert actions.count("restart") == 1
        # A genuinely new clean launch may recover the hard latch.
        marker = "run-2"
        assert not (await observe_dmx(recovery))[0]
        clock.elapsed += QLC_DMX_CLEAN_MS
        assert (await observe_dmx(recovery))[0]

    asyncio.run(exercise())


@pytest.mark.parametrize("interruption", ["scan", "inactive", "disconnected"])
def test_dmx_clean_verification_restarts_after_missing_evidence(interruption):
    async def exercise():
        controller, clock = healthy_controller()
        controller.config.site.qlc_dmx_recovery_script = "/unused/dmx-helper"
        recovery = DmxOutputRecovery(controller)
        marker = "run-1"
        mode = "run"
        broken = False

        async def invoke(action):
            if action == "restart":
                return 0, "", ""
            if broken:
                raise OSError("temporary log outage")
            return 0, json.dumps({"mode": mode, "marker": marker, "error": False}), ""

        recovery._invoke = invoke
        recovery.prepare_manual_restart()
        await recovery.manual_restart()
        marker = "run-2"
        assert not (await observe_dmx(recovery))[0]
        clock.elapsed += 30_000
        broken = interruption == "scan"
        mode = "inactive" if interruption == "inactive" else "run"
        if interruption == "disconnected":
            controller.qlc_link(False)
        assert not (await observe_dmx(recovery))[0]
        broken = False
        mode = "run"
        controller.qlc_link(True)
        controller.qlc_report(
            "QLC+API|getFunctionsList|"
            + "|".join(f"{i}|{f.name}" for i, f in enumerate(controller.config.dashboard.functions, 1))
        )
        clock.elapsed += 30_000
        assert not (await observe_dmx(recovery))[0]
        clock.elapsed += QLC_DMX_CLEAN_MS - 1
        assert not (await observe_dmx(recovery))[0]
        clock.elapsed += 1
        assert (await observe_dmx(recovery))[0]

    asyncio.run(exercise())


def test_manual_dmx_restart_does_not_invoke_restart_outside_run_mode():
    async def exercise():
        controller, _ = healthy_controller()
        controller.config.site.qlc_dmx_recovery_script = "/unused/dmx-helper"
        recovery = DmxOutputRecovery(controller)
        actions = []

        async def invoke(action):
            actions.append(action)
            return 0, json.dumps({"mode": "inactive", "marker": None, "error": False}), ""

        recovery._invoke = invoke
        recovery.prepare_manual_restart()
        await recovery.manual_restart()
        assert actions == ["scan"]
        assert recovery.phase == "failed" and not controller.lighting.output_available
        assert not (await observe_dmx(recovery))[0]

    asyncio.run(exercise())


def test_dmx_health_requires_a_fresh_monitor_observation():
    controller, clock = healthy_controller()
    controller.config.site.qlc_dmx_recovery_script = "/unused/dmx-helper"

    def check():
        return next(c for c in controller.health.report()["checks"] if c["id"] == "dmx")

    assert check()["detail"] == "Awaiting first check"
    assert not controller.lighting.output_available
    controller.health.observe("dmx", True, "No QLC USB DMX write errors detected.")
    assert check()["ok"]
    assert controller.lighting.output_available
    clock.elapsed += 90_001
    assert check()["detail"] == "Check overdue"
    assert not controller.lighting.output_available


def test_overdue_dmx_monitor_blocks_actions_and_queued_commands_until_fresh_evidence():
    controller, clock = healthy_controller()
    controller.config.site.qlc_dmx_recovery_script = "/unused/dmx-helper"
    controller.health.observe("dmx", True, "Output verified")
    controller.power.states["lights"].desired = True
    controller.power.report("power/lights/state", {"actual": True, "session": "boot", "sequence": 2})
    _, session = controller.session(None)
    queued = controller.lighting.action("startScene", "stage-full", True)
    assert queued
    clock.elapsed += 90_001
    controller.power.report("power/lights/state", {"actual": True, "session": "boot", "sequence": 3})
    assert not controller.health.availability()["lighting"]
    assert not controller.action(session, {"action": "startScene", "scene": "stage-full"})
    assert all(not controller.lighting.sending(command, True) for command in queued)
    assert not controller.lighting.pending
    assert controller.lighting.reconcile(True) == []
    controller.health.observe("dmx", True, "Output verified")
    assert controller.health.availability()["lighting"]
    assert controller.lighting.reconcile(True)


@pytest.mark.parametrize("phase", ["healthy", "recovering", "failed"])
def test_dashboard_refresh_preserves_health_evidence_and_dmx_recovery_owner(phase):
    controller, _ = healthy_controller()
    controller.config.site.qlc_dmx_recovery_script = "/unused/dmx-helper"
    checks = HealthChecks(controller)
    controller.lighting.dmx_status = phase
    controller.lighting.dmx_detail = "Current recovery state"
    controller.health.observe("dmx", phase == "healthy", "Current recovery state")
    health = controller.health
    before = health.report()
    controller.replace_config(controller.config)
    assert controller.health is health
    assert controller.health.power is controller.power
    assert checks.dmx.phase == controller.lighting.dmx_status == phase
    assert controller.health.report() == before
    assert controller.lighting.output_available == (phase == "healthy")


def test_background_connectivity_runs_at_startup_then_every_minute(monkeypatch):
    controller, clock = healthy_controller()
    calls = []
    delays = []

    async def reachable(urls):
        calls.append(clock.elapsed)
        return True, "Internet reachable"

    async def sleep(delay):
        delays.append(delay)
        clock.elapsed += 60_000
        if len(delays) == 2:
            raise asyncio.CancelledError

    monkeypatch.setattr("stagebox.health_checks.internet", reachable)
    monkeypatch.setattr("stagebox.health_checks.asyncio.sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(HealthChecks(controller).run())
    assert calls == [0, 60_000]
    assert all(59 < delay <= 60 for delay in delays)
    assert controller.health.observations["internet"].elapsed_ms == 60_000


@pytest.mark.parametrize(
    "malformed",
    [None, {}, [{}], [{"type": "PipeWire:Interface:Node"}], [{"type": "PipeWire:Interface:Node", "info": None}]],
)
def test_malformed_audio_probe_is_isolated_and_recovers_on_the_next_cycle(monkeypatch, malformed):
    controller, clock = healthy_controller()
    controller.config.site.panel_health_script = "/unused/panel"
    controller.config.site.audio = AudioConfig(runtime_dir="/unused/audio", sink="limited")
    calls = {"internet": [], "panel": [], "audio": []}
    snapshots = []

    async def internet(urls):
        calls["internet"].append(clock.elapsed)
        return True, "Internet reachable"

    async def panel(script):
        calls["panel"].append(clock.elapsed)
        return True, "Kiosk and browser running"

    async def read_graph(self):
        calls["audio"].append(clock.elapsed)
        valid = [
            {"id": 10, "type": "PipeWire:Interface:Node", "info": {"props": {"node.name": "limited"}}},
            {
                "id": 11,
                "type": "PipeWire:Interface:Node",
                "info": {
                    "props": {
                        "node.name": "stagebox-limiter-output",
                        "target.object": "stagebox-usb",
                        "node.dont-fallback": True,
                        "node.dont-reconnect": True,
                    }
                },
            },
        ]
        return malformed if len(calls["audio"]) == 1 else valid

    async def sleep(delay):
        snapshots.append(controller.health.report())
        for observation in controller.health.observations.values():
            assert observation.elapsed_ms == clock.elapsed
        if len(snapshots) == 2:
            raise asyncio.CancelledError
        clock.elapsed += 60_000
        clock.wall += 60_000

    monkeypatch.setattr("stagebox.health_checks.internet", internet)
    monkeypatch.setattr("stagebox.health_checks.panel", panel)
    monkeypatch.setattr("stagebox.pipewire.PipeWireGraph.read", read_graph)
    monkeypatch.setattr("stagebox.health_checks.AUDIO_INITIAL_SETTLE_SECONDS", 0)
    monkeypatch.setattr("stagebox.health_checks.asyncio.sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(HealthChecks(controller).run())
    assert all(times == [0, 60_000] for times in calls.values())
    assert snapshots[0]["failures"] == ["Audio output unavailable"]
    assert snapshots[1]["ok"]


@pytest.fixture
def audio_monitor(monkeypatch):
    processes = []

    class Process:
        returncode = None

        def __init__(self):
            self.stdout = asyncio.StreamReader()
            self.killed = False
            self.waited = False

        def feed(self, objects):
            self.stdout.feed_data(json.dumps(objects).encode())

        def kill(self):
            self.killed = True
            self.returncode = -9

        async def wait(self):
            self.waited = True
            return self.returncode

    async def spawn(*args, **kwargs):
        assert args == ("pw-dump", "--remote=pipewire-0", "--monitor", "--no-colors")
        process = Process()
        processes.append(process)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    return processes


def audio_nodes():
    return [
        {"id": 0, "type": "PipeWire:Interface:Core", "info": {"props": {}}},
        {"id": 32, "type": "PipeWire:Interface:Node", "info": {"props": {"node.name": "limited"}}},
        {
            "id": 33,
            "type": "PipeWire:Interface:Node",
            "info": {
                "props": {
                    "node.name": "stagebox-limiter-output",
                    "target.object": "stagebox-usb",
                    "node.dont-fallback": True,
                    "node.dont-reconnect": True,
                }
            },
        },
    ]


def audio_checks():
    controller, _ = healthy_controller()
    controller.config.site.audio = AudioConfig(runtime_dir="/unused/audio", sink="limited")
    controller.config.site.bluetooth = None
    return HealthChecks(controller)


def test_audio_health_settles_initial_permissions_and_reuses_one_monitor_without_bluetooth(audio_monitor):
    async def exercise():
        checks = audio_checks()
        probe = asyncio.create_task(checks._check("audio", checks.audio_output))
        await asyncio.sleep(0)
        process = audio_monitor[0]
        process.feed(
            audio_nodes()
            + [{"id": 17, "type": "PipeWire:Interface:Node", "info": {"props": {"node.name": "stagebox-usb"}}}]
        )
        await asyncio.sleep(0.01)
        assert not probe.done()  # Core is ready, but the raw sink is still visible.
        process.feed([{"id": 17, "info": None}])
        await probe
        assert checks.controller.health.observations["audio"].ok
        for _ in range(120):
            await checks._check("audio", checks.audio_output)
            assert checks.controller.health.observations["audio"].ok
        assert len(audio_monitor) == 1
        await checks.audio_graph.stop()
        assert process.killed and process.waited

    asyncio.run(exercise())


@pytest.mark.parametrize("fault", ["raw", "sink", "output", "target", "fallback", "reconnect"])
def test_audio_health_fails_permanent_invalid_graph_and_recovers_on_same_monitor(monkeypatch, audio_monitor, fault):
    monkeypatch.setattr("stagebox.health_checks.AUDIO_INITIAL_SETTLE_SECONDS", 0.02)

    async def exercise():
        checks = audio_checks()
        nodes = audio_nodes()
        if fault == "raw":
            nodes.append(
                {"id": 17, "type": "PipeWire:Interface:Node", "info": {"props": {"node.name": "stagebox-usb"}}}
            )
        elif fault in {"sink", "output"}:
            nodes.pop(1 if fault == "sink" else 2)
        else:
            key = {
                "target": "target.object",
                "fallback": "node.dont-fallback",
                "reconnect": "node.dont-reconnect",
            }[fault]
            nodes[2]["info"]["props"][key] = "desktop" if fault == "target" else False
        probe = asyncio.create_task(checks._check("audio", checks.audio_output))
        await asyncio.sleep(0)
        process = audio_monitor[0]
        process.feed(nodes)
        await asyncio.wait_for(probe, 0.5)
        assert not checks.controller.health.observations["audio"].ok
        # A failed initial validation must not respawn or grant another grace period.
        monkeypatch.setattr("stagebox.health_checks.AUDIO_INITIAL_SETTLE_SECONDS", 10)
        await asyncio.wait_for(checks._check("audio", checks.audio_output), 0.1)
        assert not checks.controller.health.observations["audio"].ok
        process.feed(audio_nodes() + [{"id": 17, "info": None}])
        await asyncio.sleep(0)
        await checks._check("audio", checks.audio_output)
        assert checks.controller.health.observations["audio"].ok
        # A genuine fault after recovery fails immediately, even if it then recovers.
        process.feed([{"id": 32, "info": None}, {"id": 33, "info": None}, *nodes])
        await asyncio.sleep(0)
        await asyncio.wait_for(checks._check("audio", checks.audio_output), 0.1)
        assert not checks.controller.health.observations["audio"].ok
        assert len(audio_monitor) == 1
        await checks.audio_graph.stop()

    asyncio.run(exercise())


def test_audio_health_disconnect_invalidates_cache_reaps_and_reconnects(audio_monitor):
    async def exercise():
        checks = audio_checks()
        probe = asyncio.create_task(checks._check("audio", checks.audio_output))
        await asyncio.sleep(0)
        process = audio_monitor[0]
        process.feed(audio_nodes())
        await probe
        assert checks.controller.health.observations["audio"].ok
        process.stdout.feed_eof()
        await asyncio.sleep(0)
        await checks._check("audio", checks.audio_output)
        assert not checks.controller.health.observations["audio"].ok
        assert not checks.audio_graph.nodes
        assert checks.audio_graph.task is checks.audio_graph.process is None
        assert process.killed and process.waited
        probe = asyncio.create_task(checks._check("audio", checks.audio_output))
        await asyncio.sleep(0)
        audio_monitor[1].feed(audio_nodes())
        await probe
        assert checks.controller.health.observations["audio"].ok
        assert len(audio_monitor) == 2
        await checks.audio_graph.stop()

    asyncio.run(exercise())


@pytest.mark.parametrize("during_startup", [False, True])
def test_audio_health_shutdown_reaps_monitor(monkeypatch, audio_monitor, during_startup):
    async def internet(urls):
        return True, "Internet reachable"

    monkeypatch.setattr("stagebox.health_checks.internet", internet)

    async def exercise():
        checks = audio_checks()
        task = asyncio.create_task(checks.run())
        # Allow run(), gather() and the audio probe to start, without a real server.
        for _ in range(10):
            await asyncio.sleep(0)
            if audio_monitor:
                break
        process = audio_monitor[0]
        if not during_startup:
            process.feed(audio_nodes())
            for _ in range(20):
                await asyncio.sleep(0)
                if "audio" in checks.controller.health.observations:
                    break
            assert checks.controller.health.observations["audio"].ok
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert process.killed and process.waited
        assert checks.audio_graph.task is checks.audio_graph.process is None
        assert not checks.audio_graph.nodes

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "error,reason",
    [
        (ValueError("The limited sink must be present"), "The limited sink must be present"),
        (subprocess.CalledProcessError(1, ["pw-dump"], stderr="Connection refused"), "Connection refused"),
        (subprocess.TimeoutExpired(["pw-dump"], 5, stderr="Server unresponsive"), "Server unresponsive"),
        (TimeoutError(), "No exception message"),
        (ValueError(), "No exception message"),
    ],
)
def test_probe_logs_exception_and_subprocess_stderr_then_recovery(caplog, error, reason):
    controller, _ = healthy_controller()
    checks = HealthChecks(controller)

    async def fail():
        raise error

    async def recover():
        return True, "Limited USB output available"

    with caplog.at_level("INFO", logger="stagebox.health_checks"):
        asyncio.run(checks._check("audio", fail))
        assert not controller.health.observations["audio"].ok
        assert "Health probe audio failed" in caplog.text
        assert type(error).__name__ in caplog.text
        assert reason in caplog.text
        assert caplog.records[-1].exc_info is not None
        asyncio.run(checks._check("audio", recover))
        asyncio.run(checks._check("audio", recover))
    assert controller.health.observations["audio"].ok
    assert caplog.text.count("Health probe audio recovered") == 1


def test_unsuccessful_probe_result_is_logged_without_an_exception(caplog):
    controller, _ = healthy_controller()

    async def fail():
        return False, "Kiosk or browser unavailable"

    asyncio.run(HealthChecks(controller)._check("panel", fail))
    assert "Health probe panel failed: Kiosk or browser unavailable" in caplog.text


def test_outer_probe_deadline_is_distinguished_from_probe_raised_timeout(monkeypatch, caplog):
    controller, _ = healthy_controller()
    monkeypatch.setattr("stagebox.health_checks.PROBE_TIMEOUT_SECONDS", 0.01)

    async def blocked():
        await asyncio.Event().wait()

    asyncio.run(HealthChecks(controller)._check("audio", blocked))
    assert "Probe exceeded 0.01-second deadline" in caplog.text
    assert not controller.health.observations["audio"].ok


def test_cancelled_dmx_check_requires_fresh_clean_verification(monkeypatch):
    async def exercise():
        controller, clock = healthy_controller()
        controller.config.site.qlc_dmx_recovery_script = "/unused/dmx-helper"
        checks = HealthChecks(controller)
        controller.health.observe("dmx", True, "Output verified")
        started = asyncio.Event()

        async def blocked(action):
            started.set()
            await asyncio.Event().wait()

        monkeypatch.setattr(checks.dmx, "_invoke", blocked)
        task = asyncio.create_task(checks._check("dmx", checks.dmx.check))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not controller.lighting.output_available

        async def clean(action):
            assert action == "scan"
            return 0, json.dumps({"mode": "run", "marker": "same-launch", "error": False}), ""

        monkeypatch.setattr(checks.dmx, "_invoke", clean)
        await checks._check("dmx", checks.dmx.check)
        assert not controller.lighting.output_available
        clock.elapsed += QLC_DMX_CLEAN_MS
        await checks._check("dmx", checks.dmx.check)
        assert controller.lighting.output_available

    asyncio.run(exercise())


def test_overdue_dmx_probe_restarts_clean_verification_without_restarting_qlc():
    async def exercise():
        controller, clock = healthy_controller()
        controller.config.site.qlc_dmx_recovery_script = "/unused/dmx-helper"
        checks = HealthChecks(controller)

        async def clean(action):
            assert action == "scan"
            return 0, json.dumps({"mode": "run", "marker": "same-launch", "error": False}), ""

        checks.dmx._invoke = clean
        await checks._check("dmx", checks.dmx.check)
        assert controller.lighting.output_available
        clock.elapsed += 90_001
        assert not controller.lighting.output_available
        await checks._check("dmx", checks.dmx.check)
        assert not controller.lighting.output_available
        clock.elapsed += QLC_DMX_CLEAN_MS
        await checks._check("dmx", checks.dmx.check)
        assert controller.lighting.output_available

    asyncio.run(exercise())


def test_cancelling_a_probe_does_not_record_a_failure(caplog):
    controller, _ = healthy_controller()

    async def cancelled():
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(HealthChecks(controller)._check("audio", cancelled))
    assert "audio" not in controller.health.observations
    assert not caplog.records
