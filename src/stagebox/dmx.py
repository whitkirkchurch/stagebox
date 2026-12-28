"""One owner for guarded QLC output recovery and manual restarts."""

import asyncio
import json
from contextlib import suppress
from typing import TYPE_CHECKING

from stagebox.health import PROBE_MAX_AGE_MS

if TYPE_CHECKING:
    from stagebox.controller import Controller

QLC_DMX_RESTART_TIMEOUT_MS = 180_000
QLC_DMX_CLEAN_MS = 60_000


class DmxOutputRecovery:
    """Detect QLC USB write failures, restart once, then fail closed if needed."""

    def __init__(self, controller: "Controller") -> None:
        self.controller = controller
        self.marker: str | None = None
        self.recovery_marker: str | None = None
        self.started: int | None = None
        self.clean_since: int | None = None
        self.clean_generation = controller.lighting.disconnect_generation
        self.monitor_outage = False
        self.restart_requested = False
        self.lock = asyncio.Lock()

    @property
    def phase(self) -> str:
        return self.controller.lighting.dmx_status

    def _set(self, phase: str, detail: str) -> None:
        lighting = self.controller.lighting
        if self.phase == phase and lighting.dmx_detail == detail:
            return
        lighting.dmx_status = phase
        lighting.dmx_detail = detail
        self.controller.changed()

    async def _invoke(self, action: str) -> tuple[int, str, str]:
        script = self.controller.config.site.qlc_dmx_recovery_script
        if script is None:
            raise RuntimeError("QLC DMX recovery helper is not configured")
        process = await asyncio.create_subprocess_exec(
            "sudo",
            "-n",
            script,
            action,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), 6)
        finally:
            if process.returncode is None:
                # SIGTERM lets sudo forward cancellation to the privileged helper.
                with suppress(ProcessLookupError):
                    process.terminate()
                await process.communicate()
        return (
            process.returncode or 0,
            stdout.decode("utf-8", errors="replace"),
            stderr.decode("utf-8", errors="replace"),
        )

    def _fail(self, detail: str) -> tuple[bool, str]:
        self.monitor_outage = False
        self._set("failed", detail)
        return False, detail

    def _monitor_fail(self, detail: str) -> tuple[bool, str]:
        self.clean_since = None
        if self.phase == "healthy" or self.monitor_outage or (self.phase == "recovering" and self.started is None):
            self.monitor_outage = True
            self._set("failed", detail)
        elif self.phase == "recovering":
            if (
                self.started is not None
                and self.controller.clock.elapsed_ms() - self.started >= QLC_DMX_RESTART_TIMEOUT_MS
            ):
                return self._fail("QLC restart did not restore DMX output; lighting is unavailable.")
            self._set("recovering", detail)
        # Missing monitor evidence must not erase a hard output/restart latch.
        return False, self.controller.lighting.dmx_detail

    def _verify(self, marker: str, now: int, detail: str, *, monitor_only: bool = False) -> None:
        self.monitor_outage = False
        self.marker = self.recovery_marker = marker
        # Only a genuine restart has a deadline that can hard-latch output.
        self.started = None if monitor_only else now
        self.clean_since = now if self.controller.lighting.ready else None
        self._set("recovering", detail)

    def prepare_manual_restart(self) -> None:
        """Gate lighting synchronously, before the runtime schedules the helper."""
        self.restart_requested = True
        self.monitor_outage = False
        self.recovery_marker = None
        self.clean_since = None
        self.started = self.controller.clock.elapsed_ms()
        self._set("recovering", "QLC restart requested; verifying DMX output before restoring lighting.")

    async def manual_restart(self) -> None:
        async with self.lock:
            try:
                # Capture the current launch even before the first background
                # observation, so it cannot count as post-restart evidence.
                code, stdout, stderr = await self._invoke("scan")
                result = json.loads(stdout)
                marker = result.get("marker") if isinstance(result, dict) else None
                if code or not isinstance(marker, str) or not marker or result.get("mode") != "run":
                    raise RuntimeError(stderr.strip() or "QLC run launch marker unavailable")
                await self._restart(
                    marker,
                    self.controller.clock.elapsed_ms(),
                    "QLC restarted manually; verifying DMX output before restoring lighting.",
                )
            except asyncio.CancelledError:
                self._fail("Manual QLC restart interrupted; fresh verification required.")
                raise
            except (OSError, TimeoutError, RuntimeError, ValueError) as exc:
                self._fail(f"Manual QLC restart failed: {exc}")
            finally:
                self.restart_requested = False

    async def _restart(
        self,
        marker: str,
        now: int,
        detail: str = "QLC reported a USB DMX write error; attempting one QLC restart.",
    ) -> tuple[bool, str]:
        self.monitor_outage = False
        self.marker = marker
        self.recovery_marker = None
        self.started = now
        self.clean_since = None
        self._set("recovering", detail)
        try:
            code, _, error = await self._invoke("restart")
        except (OSError, TimeoutError, RuntimeError) as exc:
            return self._fail(f"{detail} Restart helper failed: {exc}")
        if code:
            return self._fail(f"{detail} Restart failed: {error.strip() or 'unknown error'}")
        return False, detail

    async def check(self) -> tuple[bool, str]:
        async with self.lock:
            try:
                return await self._check()
            except asyncio.CancelledError:
                self._monitor_fail("DMX output check interrupted; fresh verification required.")
                raise

    async def _check(self) -> tuple[bool, str]:
        if self.restart_requested:
            return False, self.controller.lighting.dmx_detail
        if self.controller.config.site.qlc_dmx_recovery_script is None:
            return True, "DMX output monitor not configured"
        previous = self.controller.health.observations.get("dmx")
        if previous and self.controller.clock.elapsed_ms() - previous.elapsed_ms > PROBE_MAX_AGE_MS:
            self._monitor_fail("DMX output check overdue; fresh verification required.")
        try:
            code, stdout, stderr = await self._invoke("scan")
            if code:
                raise RuntimeError(stderr.strip() or "log scan failed")
            result = json.loads(stdout)
            if not isinstance(result, dict):
                raise ValueError("unexpected scan result")
            if result.get("mode") not in ("run", "inactive"):
                raise ValueError("unexpected scan mode")
        except Exception as exc:
            return self._monitor_fail(f"DMX output monitor failed: {exc}")

        if self.restart_requested:
            return False, self.controller.lighting.dmx_detail

        if result.get("mode") != "run":
            self.clean_since = None
            now = self.controller.clock.elapsed_ms()
            if self.phase == "recovering" and self.started is not None:
                if now - self.started >= QLC_DMX_RESTART_TIMEOUT_MS:
                    return self._fail("QLC restart did not restore DMX output; lighting is unavailable.")
                return False, "QLC is not in run mode while DMX recovery is pending."
            if self.phase == "healthy":
                detail = "DMX monitor idle outside QLC run mode."
                self._set("healthy", detail)
                return True, detail
            detail = self.controller.lighting.dmx_detail
            return False, detail

        marker = result.get("marker")
        if not isinstance(marker, str) or not marker:
            return self._monitor_fail(str(result.get("detail") or "QLC show launch marker unavailable."))
        if type(result.get("error")) is not bool:
            return self._monitor_fail("DMX output monitor returned an invalid scan result.")
        error = result.get("error") is True
        now = self.controller.clock.elapsed_ms()
        generation = self.controller.lighting.disconnect_generation
        if generation != self.clean_generation:
            # A disconnect/reconnect can happen entirely between minute probes.
            self.clean_since = None
            self.clean_generation = generation

        if self.monitor_outage:
            if error:
                return await self._restart(marker, now)
            self._verify(
                marker,
                now,
                "DMX output monitor restored; verifying output before restoring lighting.",
                monitor_only=True,
            )

        if self.phase == "recovering" and self.started is None and error:
            # Clean scan verification has not spent the guarded restart yet.
            return await self._restart(marker, now)

        if self.marker is None:
            self.marker = marker
            if error:
                return await self._restart(marker, now)
        elif marker != self.marker:
            self.marker = marker
            if self.phase == "recovering":
                if error:
                    return self._fail("QLC USB DMX write errors continued after restart; lighting is unavailable.")
                self.recovery_marker = marker
                self.clean_since = now
            elif self.phase == "failed":
                if not error:
                    self._verify(marker, now, "QLC restarted manually; verifying DMX output before restoring lighting.")
            elif error:
                return await self._restart(marker, now)

        if self.phase == "healthy" and error:
            return await self._restart(marker, now)

        if self.phase == "recovering":
            if self.recovery_marker is not None:
                if marker != self.recovery_marker:
                    self.recovery_marker = marker
                    self.clean_since = now
                if error:
                    return self._fail("QLC USB DMX write errors continued after restart; lighting is unavailable.")
                if not self.controller.lighting.ready:
                    self.clean_since = None
                elif self.clean_since is None:
                    self.clean_since = now
                if (
                    self.clean_since is not None
                    and now - self.clean_since >= QLC_DMX_CLEAN_MS
                    and self.controller.lighting.ready
                ):
                    detail = "DMX output recovered after QLC restart."
                    self._set("healthy", detail)
                    self.started = None
                    self.clean_since = None
                    return True, detail
            if self.started is not None and now - self.started >= QLC_DMX_RESTART_TIMEOUT_MS:
                return self._fail("QLC restart did not restore DMX output; lighting is unavailable.")
            return False, self.controller.lighting.dmx_detail

        if self.phase == "failed":
            return False, self.controller.lighting.dmx_detail
        detail = "No QLC USB DMX write errors detected."
        self._set("healthy", detail)
        return True, detail
