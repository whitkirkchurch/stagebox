"""Fade the shared output before independently stopping receivers and sequencing mains."""

import asyncio
import json
import logging
from contextlib import suppress

from stagebox.audio import AudioPlayer, pipewire_environment
from stagebox.bluetooth_runtime import BluetoothReceiver
from stagebox.config import AudioConfig
from stagebox.controller import Controller

logger = logging.getLogger(__name__)
FADE_SECONDS = 0.5


class AudioOutput:
    def __init__(self, audio: AudioConfig) -> None:
        self.audio = audio
        self.muted = False
        self.lock = asyncio.Lock()

    async def command(self, *arguments: str) -> bytes:
        process = await asyncio.create_subprocess_exec(
            *arguments,
            env=pipewire_environment(self.audio),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            output, _ = await asyncio.wait_for(process.communicate(), 2)
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
        if process.returncode:
            raise OSError("Private audio output unavailable")
        return output

    async def node(self) -> int:
        objects = json.loads(await self.command("pw-dump", "--remote=pipewire-0"))
        node = next(
            (
                int(item["id"])
                for item in objects
                if item.get("type") == "PipeWire:Interface:Node"
                and (item.get("info") or {}).get("props", {}).get("node.name") == self.audio.sink
            ),
            None,
        )
        if node is None:
            raise ValueError("The limited output sink is missing")
        return node

    async def volume(self, node: int, gain: float) -> None:
        # The named limited sink's stream software volume attenuates every source.
        # The commissioned limiter controls and physical USB gain are never changed.
        await self.command(
            "pw-cli",
            "--remote=pipewire-0",
            "set-param",
            str(node),
            "Props",
            json.dumps({"channelVolumes": [gain, gain]}),
        )

    async def fade(self) -> None:
        async with self.lock:
            if self.muted:
                return
            node = await self.node()
            loop = asyncio.get_running_loop()
            start = loop.time()
            for step in range(1, 11):
                await asyncio.sleep(max(0, start + step * FADE_SECONDS / 10 - loop.time()))
                await self.volume(node, 1 - step / 10)
            self.muted = True

    async def restore(self) -> None:
        async with self.lock:
            await self.volume(await self.node(), 1)
            self.muted = False


class SoundShutdown:
    def __init__(self, controller: Controller, player: AudioPlayer, receiver: BluetoothReceiver) -> None:
        self.controller, self.player, self.receiver = controller, player, receiver
        audio = controller.config.site.audio
        self.output = AudioOutput(audio) if audio else None
        self.task: asyncio.Task[None] | None = None
        self.cleanup: asyncio.Task[None] | None = None
        self.restore_task: asyncio.Task[None] | None = None
        self.startup_pending = self.output is not None
        player.prepare = self.prepare_test

    def action(self, device: str) -> None:
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self.shutdown(device))

    async def shutdown(self, device: str) -> None:
        try:
            if self.restore_task:
                self.restore_task.cancel()
                with suppress(asyncio.CancelledError):
                    await self.restore_task
            if self.output:
                try:
                    await self.output.fade()
                except (OSError, TimeoutError, ValueError):
                    self.controller.audio_message = "Audio fade unavailable. Stopping playback and shutting down."
                    logger.warning("Audio fade unavailable; continuing shutdown")
            self.controller.bluetooth.request_shutdown()
            self.controller.audio_muted = True
            self.controller.output_state.invalidate_gain()
            self.controller.output_state.gain_failed = False
            self.startup_pending = False
            await self.player.stop()
            await self.receiver.stop_audio()
            # Mains shutdown never waits for a phone, its AVRCP reply, or BlueZ cleanup.
            if self.cleanup is None or self.cleanup.done():
                self.cleanup = asyncio.create_task(self.controller.bluetooth.shutdown_devices())
            self.controller.finish_audio_shutdown(self.controller.audio_shutdown_device)
        except asyncio.CancelledError:
            self.controller.finish_audio_shutdown(self.controller.audio_shutdown_device)
            raise
        finally:
            self.controller.power.audio_hold = False
            self.controller.changed()

    def tick(self) -> None:
        if not self.output or self.controller.power.audio_hold:
            return
        power = self.controller.power
        if not power.sound_ready:
            self.controller.sound_state.observe_power()
            return
        if not power.sound_configured and not self.startup_pending and self.controller.audio_muted:
            return
        state = self.controller.output_state
        if self.controller.config.site.bluetooth is not None and state.identity is None:
            return
        if not state.gain_ready and (self.restore_task is None or self.restore_task.done()):
            self.restore_task = asyncio.create_task(self.restore())

    async def prepare_test(self) -> None:
        # Admin calibration is independent of managed mains (manual power is supported).
        if self.output:
            state = self.controller.output_state
            state.invalidate_gain()
            self.controller.changed()
            generation = state.generation
            try:
                await self.output.restore()
                if not state.restored(generation):
                    raise OSError("Audio output changed during gain restoration")
                self.controller.audio_muted = False
                self.startup_pending = False
            except (OSError, TimeoutError, ValueError):
                state.invalidate_gain()
                state.gain_failed = True
                raise
            finally:
                self.controller.changed()

    async def restore(self) -> None:
        if self.output:
            try:
                await self.prepare_test()
            except (OSError, TimeoutError, ValueError):
                self.controller.audio_message = "Audio output unavailable. Check the audio service."
            self.controller.changed()

    async def stop(self) -> None:
        if self.task:
            # A graceful app shutdown must not interrupt an active fade before
            # local playback has stopped and sound power has been released.
            with suppress(asyncio.CancelledError):
                await asyncio.shield(self.task)
        independent = (self.cleanup, self.restore_task)
        for task in independent:
            if task and not task.done():
                task.cancel()
        await asyncio.gather(*(task for task in independent if task), return_exceptions=True)
