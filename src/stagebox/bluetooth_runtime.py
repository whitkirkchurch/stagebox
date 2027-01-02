"""Recovering receiver and explicit Bluetooth-to-limiter audio routing."""

import asyncio
import logging
import subprocess
from contextlib import suppress

from stagebox.audio import pipewire_environment, verify_graph
from stagebox.bluetooth import Device
from stagebox.bluez import BlueZ
from stagebox.controller import Controller
from stagebox.pipewire import PipeWireGraph

logger = logging.getLogger(__name__)


class BluetoothReceiver:
    def __init__(self, controller: Controller) -> None:
        self.controller = controller
        self.process: asyncio.subprocess.Process | None = None
        self.source: str | None = None
        self.source_id: int | None = None
        self.backend: BlueZ | None = None
        audio = controller.config.site.audio
        self.graph = PipeWireGraph(audio) if audio else None

    async def stop_audio(self) -> None:
        if self.process and self.process.returncode is None:
            with suppress(ProcessLookupError):
                self.process.kill()
            await self.process.wait()
        self.process, self.source, self.source_id = None, None, None
        self.controller.bluetooth.audio_ready = False

    def _can_route(self, device: Device) -> bool:
        service = self.controller.bluetooth
        return (
            device == service.device
            and device.connected
            and self.controller.sound_state.can_play()
            and not service.busy
            and not service.shutdown_requested
        )

    async def route_audio(self) -> None:
        service = self.controller.bluetooth
        audio = self.controller.config.site.audio
        device = service.device
        if audio is None:
            await self.stop_audio()
            return
        assert self.graph is not None
        try:
            # The output can disappear while no phone is connected. Keep the same
            # persistent monitor running while idle, muted, and during recovery.
            sources = await self.graph.read()
            self.controller.output_state.observe(verify_graph(audio, sources))
        except (OSError, TimeoutError, ValueError, subprocess.SubprocessError):
            self.controller.output_state.observe(None)
            await self.stop_audio()
            raise
        if device is None or not self._can_route(device):
            await self.stop_audio()
            if device and device == service.device and self.controller.audio_muted:
                service.message = "Connected. Audio output is muted."
            return
        # Check node identity every poll: a phone may replace its source after pausing.
        # Only this paired address can be relinked; output fallback remains forbidden.
        address = device.address.replace(":", "_").lower()
        source = next(
            (
                item
                for item in sources
                if (props := (item.get("info") or {}).get("props", {})).get("media.class") == "Audio/Source"
                and str(props.get("node.name", "")).lower().startswith("bluez_input." + address)
            ),
            None,
        )
        if source is None:
            await self.stop_audio()
            service.message = "Connected. Waiting for the device's audio stream."
            return
        name = str(source["info"]["props"]["node.name"])
        source_id = int(source["info"]["props"].get("object.serial", source["id"]))
        if self.process and self.process.returncode is None and self.source_id == source_id:
            service.audio_ready = True
            service.message = "Connected. Ready to play audio."
            return
        await self.stop_audio()
        if not self._can_route(device):
            return
        self.process = await asyncio.create_subprocess_exec(
            "pw-loopback",
            "--remote=pipewire-0",
            f"--capture={name}",
            f"--playback={audio.sink}",
            "--channels=2",
            "--channel-map=FL,FR",
            "--capture-props={ node.dont-fallback=true node.dont-reconnect=true }",
            "--playback-props={ node.dont-fallback=true node.dont-reconnect=true stream.dont-remix=true }",
            env=pipewire_environment(audio),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        # Shutdown may have already stopped audio while the child was starting.
        if not self._can_route(device):
            await self.stop_audio()
            return
        self.source, self.source_id = name, source_id
        service.message = "Connected. Starting audio routing…"

    async def run(self) -> None:
        cfg = self.controller.config.site.bluetooth
        if cfg is None:
            return
        service = self.controller.bluetooth
        while True:
            backend = self.backend = BlueZ(service, cfg.adapter, cfg.name)
            try:
                await backend.connect()
                service.backend = backend
                async with service.lock:
                    await service.refresh()
                service.message = "Tap Connect device to pair." if not service.device else service.message
                self.controller.changed()
                while True:
                    async with service.lock:
                        await service.refresh()
                    previous = service.snapshot()
                    try:
                        await self.route_audio()
                    except (OSError, TimeoutError, ValueError, subprocess.SubprocessError):
                        self.controller.output_state.observe(None)
                        await self.stop_audio()
                        if self.graph:
                            await self.graph.stop()
                        service.audio_failed = True
                        service.message = "Bluetooth audio unavailable. Check the USB output and audio service."
                    else:
                        service.audio_failed = False
                    if service.snapshot() != previous:
                        self.controller.changed()
                    await asyncio.sleep(0.5)
            except (OSError, TimeoutError):
                logger.warning("Bluetooth receiver unavailable; retrying")
                service.message = "Bluetooth unavailable. Check the Pi’s Bluetooth radio; retrying…"
            finally:
                self.controller.output_state.observe(None)
                await self.stop_audio()
                if self.graph:
                    await self.graph.stop()
                with suppress(OSError, TimeoutError):
                    await service.stop()
                await backend.stop()
                self.controller.changed()
            await asyncio.sleep(2)
