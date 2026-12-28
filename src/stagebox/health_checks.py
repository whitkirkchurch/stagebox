"""Bounded, read-only background probes; requests only read the shared report."""

import asyncio
import logging
import subprocess
from collections.abc import Awaitable, Callable
from contextlib import suppress
from functools import partial
from typing import TYPE_CHECKING

import httpx

from stagebox.audio import verify_graph
from stagebox.dmx import DmxOutputRecovery
from stagebox.pipewire import PipeWireGraph

if TYPE_CHECKING:
    from stagebox.controller import Controller

PROBE_TIMEOUT_SECONDS = 8
AUDIO_INITIAL_SETTLE_SECONDS = 1
logger = logging.getLogger(__name__)


async def internet(urls: list[str]) -> tuple[bool, str]:
    async with httpx.AsyncClient(timeout=3, follow_redirects=False) as client:
        for url in urls:
            try:
                async with asyncio.timeout(3), client.stream("GET", url) as response:
                    if response.status_code == 204:
                        return True, "Internet reachable"
            except (TimeoutError, httpx.HTTPError, httpx.InvalidURL):
                pass
    return False, "Connectivity endpoints unreachable or unexpected response"


async def panel(script: str) -> tuple[bool, str]:
    process = await asyncio.create_subprocess_exec(
        "sudo", "-n", script, "panel", stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL
    )
    try:
        code = await asyncio.wait_for(process.wait(), 5)
        return code == 0, "Kiosk and browser running" if code == 0 else "Kiosk or browser unavailable"
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            await process.wait()


class HealthChecks:
    def __init__(self, controller: "Controller") -> None:
        self.controller = controller
        self.dmx = DmxOutputRecovery(controller)
        audio = controller.config.site.audio
        self.audio_graph = PipeWireGraph(audio) if audio else None

    async def audio_output(self) -> tuple[bool, str]:
        assert self.audio_graph is not None
        graph = self.audio_graph
        initial = graph.task is None
        objects = await graph.read()
        # Core discovery can precede WirePlumber's per-client permission updates.
        # Only a new monitor gets a bounded settling window, never a later fault.
        deadline = asyncio.get_running_loop().time() + (AUDIO_INITIAL_SETTLE_SECONDS if initial else 0)
        while True:
            try:
                verify_graph(graph.audio, objects)
            except ValueError:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    raise
                await asyncio.sleep(min(0.05, remaining))
                objects = await graph.read()
            else:
                return True, "Limited USB output available"

    async def _check(self, identity: str, probe: Callable[[], Awaitable[tuple[bool, str]]]) -> None:
        health = self.controller.health
        previous = health.observations.get(identity)
        deadline = asyncio.timeout(PROBE_TIMEOUT_SECONDS)
        try:
            async with deadline:
                ok, detail = await probe()
        except Exception as error:
            # Isolate each probe; cancellation (a BaseException) must still propagate.
            ok, detail = False, "Check failed or timed out"
            stderr = (
                error.stderr if isinstance(error, (subprocess.CalledProcessError, subprocess.TimeoutExpired)) else None
            )
            logger.warning(
                "Health probe %s failed: %s: %s; stderr=%s",
                identity,
                type(error).__name__,
                f"Probe exceeded {PROBE_TIMEOUT_SECONDS}-second deadline"
                if deadline.expired()
                else (str(error) or "No exception message"),
                str(stderr)[:2000] if stderr else "(none)",
                exc_info=True,
            )
        else:
            if not ok:
                logger.warning("Health probe %s failed: %s", identity, detail)
        if ok and previous is not None and not previous.ok:
            logger.info("Health probe %s recovered: %s", identity, detail)
        health.observe(identity, ok, detail)
        self.controller.changed()

    async def run(self) -> None:
        try:
            while True:
                site = self.controller.config.site

                started = asyncio.get_running_loop().time()
                probes = [self._check("internet", partial(internet, site.internet_check_urls))]
                if site.qlc_dmx_recovery_script:
                    probes.append(self._check("dmx", self.dmx.check))
                if site.panel_health_script:
                    probes.append(self._check("panel", partial(panel, site.panel_health_script)))
                if site.audio:
                    probes.append(self._check("audio", self.audio_output))
                await asyncio.gather(*probes)
                await asyncio.sleep(max(0, 60 - (asyncio.get_running_loop().time() - started)))
        finally:
            if self.audio_graph:
                await self.audio_graph.stop()
