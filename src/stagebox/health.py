"""Shared health decisions for the dashboard, diagnostics and remote heartbeat."""

from dataclasses import dataclass
from typing import TypedDict

from stagebox.audio_state import OutputReadiness
from stagebox.functions import integrity
from stagebox.lighting import LightingService
from stagebox.power import PowerService

PROBE_MAX_AGE_MS = 90_000


class Check(TypedDict):
    id: str
    label: str
    ok: bool
    detail: str
    checkedAt: int | None


class Report(TypedDict):
    ok: bool
    summary: str
    failures: list[str]
    checks: list[Check]


@dataclass
class Observation:
    ok: bool
    detail: str
    wall_ms: int
    elapsed_ms: int


class HealthService:
    def __init__(self, lighting: LightingService, power: PowerService, output: OutputReadiness) -> None:
        self.lighting = lighting
        self.power = power
        self.output = output
        self.observations: dict[str, Observation] = {}
        self.lighting.output_check = self._output_available

    def observe(self, identity: str, ok: bool, detail: str) -> None:
        clock = self.power.clock
        self.observations[identity] = Observation(ok, detail, clock.wall_ms(), clock.elapsed_ms())

    def _observed(self, identity: str, label: str, fault: str | None = None) -> Check:
        result = self.observations.get(identity)
        if fault:
            ok, detail, checked = False, fault, self.power.clock.wall_ms()
        elif result is None:
            ok, detail, checked = False, "Awaiting first check", None
        elif self.power.clock.elapsed_ms() - result.elapsed_ms > PROBE_MAX_AGE_MS:
            ok, detail, checked = False, "Check overdue", result.wall_ms
        else:
            ok, detail, checked = result.ok, result.detail, result.wall_ms
        return {"id": identity, "label": label, "ok": ok, "detail": detail, "checkedAt": checked}

    def _output_available(self) -> bool:
        return not self.power.site.qlc_dmx_recovery_script or self._observed("dmx", "DMX output")["ok"]

    def availability(self, report: Report | None = None) -> dict[str, bool]:
        checks = {check["id"]: check["ok"] for check in (report or self.report())["checks"]}
        dependencies = {"lighting": {"qlc"}, "sound": set[str]()}
        if self.power.site.qlc_dmx_recovery_script:
            dependencies["lighting"].add("dmx")
        if self.power.site.audio:
            # Control availability follows the output probe. A failed gain restore
            # remains diagnostic and blocks playback, without hiding power-on.
            checks["audio"] = self._observed("audio", "Audio output")["ok"]
            dependencies["sound"].add("audio")
        for device in self.power.site.powerDevices:
            if device.lighting and (
                self.lighting.config.automaticLightingPower or self.lighting.config.independent_cues
            ):
                # The page can show pending requests or operate independent zones during a supply outage.
                continue
            service = "lighting" if device.lighting else "sound"
            dependencies[service].update({"mqtt", "power:" + device.name})
        dependencies["sound"].update("group:" + group.name for group in self.power.site.powerGroups)
        return {
            service: all(checks.get(check, False) for check in required) for service, required in dependencies.items()
        }

    def report(self) -> Report:
        clock, site = self.power.clock, self.power.site
        checks: list[Check] = []

        def add(identity: str, label: str, ok: bool, detail: str, checked_at: int | None) -> None:
            checks.append({"id": identity, "label": label, "ok": ok, "detail": detail, "checkedAt": checked_at})

        def observed(identity: str, label: str, fault: str | None = None) -> None:
            checks.append(self._observed(identity, label, fault))

        add(
            "qlc",
            "QLC connection",
            self.lighting.connected,
            "Connected" if self.lighting.connected else "Disconnected",
            clock.wall_ms(),
        )
        faults = integrity(
            self.lighting.config.functions,
            (name for name in self.lighting.by_id.values() if name in self.lighting.by_name),
        )
        add(
            "cues",
            "Lighting controls",
            self.lighting.ready and not faults,
            "; ".join(faults) if faults else "Available",
            clock.wall_ms(),
        )
        if site.qlc_dmx_recovery_script:
            observed("dmx", "DMX output", None if self.lighting.dmx_status == "healthy" else self.lighting.dmx_detail)
        if site.powerDevices:
            add(
                "mqtt",
                "MQTT connection",
                self.power.connected,
                "Connected" if self.power.connected else "Disconnected",
                clock.wall_ms(),
            )
        for device in site.powerDevices:
            status = self.power.status(device.name)
            add(
                "power:" + device.name,
                device.label + " status",
                status.healthy,
                "Reply overdue; retrying"
                if status.preFail
                else ("Receiving device reports" if status.healthy else "No fresh device report"),
                status.lastSeen,
            )
        for group in site.powerGroups:
            group_status = self.power.groups.status(group)
            reason = group_status.get("reason")
            fault = bool(reason) and bool(group_status["pending"])
            add(
                "group:" + group.name,
                group.label + " sequencing",
                not fault,
                str(reason) if fault else "No sequencing fault",
                clock.wall_ms(),
            )
        if site.panel_health_script:
            observed("panel", "Kiosk")
        if site.audio:
            observed("audio", "Audio output", "Audio gain restoration failed" if self.output.gain_failed else None)
        observed("internet", "Internet connection")
        failures = [check["label"] + " unavailable" for check in checks if not check["ok"]]
        return {"ok": not failures, "summary": ", ".join(failures) or "OK", "failures": failures, "checks": checks}
