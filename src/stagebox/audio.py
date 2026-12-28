"""Channel-selectable playback checks through the mandatory limited sink."""

import asyncio
import json
import os
import subprocess
from collections.abc import Awaitable, Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

from stagebox.config import AudioConfig, SiteConfig
from stagebox.controller import Controller

RATE = 48_000
CHANNEL_ACTIONS = {
    "audioTestLeft": "left",
    "audioTestRight": "right",
    "audioTestCentre": "centre",
    "audioTestBoth": "both",
    "audioTest": "both",
    "audioTestMusic": "music",
}
NOISE_PLAYBACK_TIMEOUT = 20
MUSIC_PLAYBACK_TIMEOUT = 240


def pipewire_environment(audio: AudioConfig) -> dict[str, str]:
    return {
        **os.environ,
        "XDG_RUNTIME_DIR": audio.runtime_dir,
        "PIPEWIRE_RUNTIME_DIR": audio.runtime_dir,
        "PIPEWIRE_REMOTE": "pipewire-0",
    }


def resolve_music_file(audio: AudioConfig) -> Path:
    source = Path(audio.music)
    if not source.is_file():
        raise FileNotFoundError(f"Audio test MP3 is missing: {source}")
    return source


def resolve_noise_file(audio: AudioConfig, channel: str) -> Path:
    """Find the checked-in channel-specific white-noise clip."""
    if channel not in {"left", "right", "centre", "both"}:
        raise ValueError(f"Unsupported channel: {channel}")
    source = Path(audio.noise_dir) / f"audio-test-{channel}.wav"
    if not source.is_file():
        raise FileNotFoundError(f"Audio test noise clip is missing: {source}")
    return source


async def play_file(path: Path, audio: AudioConfig, environment: dict[str, str], timeout: int) -> None:
    process = await asyncio.create_subprocess_exec(
        "pw-play",
        "--remote=pipewire-0",
        f"--target={audio.sink}",
        "--volume=0.4",
        "--properties={ node.dont-fallback=true node.dont-reconnect=true stream.dont-remix=true }",
        str(path),
        env=environment,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        if await asyncio.wait_for(process.wait(), timeout) != 0:
            raise OSError("Audio playback failed")
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            await process.wait()


class AudioPlayer:
    def __init__(self, controller: Controller) -> None:
        self.controller = controller
        self.task: asyncio.Task[None] | None = None
        self.prepare: Callable[[], Awaitable[None]] | None = None

    def action(self, action: str) -> None:
        if action == "audioStop":
            if self.task is not None:
                self.task.cancel()
        elif action in CHANNEL_ACTIONS:
            if self.task is not None and not self.task.done():
                self.task.cancel()
            self.task = asyncio.create_task(self._play(action))
            self.task.add_done_callback(self._finished)

    def _finished(self, task: asyncio.Task[None]) -> None:
        if task is not self.task:
            return
        # A stop can arrive before the playback coroutine has started.
        self.controller.audio_playing = False
        if task.cancelled():
            self.controller.audio_message = "Audio test stopped."
        self.controller.changed()

    async def _play(self, action: str) -> None:
        message = "Audio test complete."
        try:
            audio = self.controller.config.site.audio
            if audio is None:
                raise OSError("Audio is not configured")
            channel = CHANNEL_ACTIONS.get(action, "both")
            await asyncio.to_thread(verify_output, audio)
            if self.prepare:
                await self.prepare()
            # The private server and explicit target prevent desktop/default-sink fallback.
            environment = pipewire_environment(audio)
            timeout = NOISE_PLAYBACK_TIMEOUT
            if channel == "music":
                path = resolve_music_file(audio)
                timeout = MUSIC_PLAYBACK_TIMEOUT
            else:
                path = resolve_noise_file(audio, channel)
            await play_file(path, audio, environment, timeout)
        except asyncio.CancelledError:
            message = "Audio test stopped."
            raise
        except (OSError, TimeoutError, ValueError, subprocess.SubprocessError, FileNotFoundError):
            message = "Audio test unavailable. Check the USB output and audio service."
        finally:
            if asyncio.current_task() is self.task:
                self.controller.audio_playing = False
                self.controller.audio_message = message
                self.controller.changed()

    async def stop(self) -> None:
        if self.task is not None:
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task


def verify_output(audio: AudioConfig) -> None:
    """Read-only deployment probe, run as the application account."""
    result = subprocess.run(
        ["pw-dump", "--remote=pipewire-0"],
        env=pipewire_environment(audio),
        capture_output=True,
        text=True,
        check=True,
        timeout=5,
    )
    verify_graph(audio, json.loads(result.stdout))


def verify_graph(audio: AudioConfig, objects: list[dict[str, Any]]) -> tuple[int, int]:
    """Apply the same output guard to a probe or a monitored graph snapshot."""
    items = {
        (item.get("info") or {}).get("props", {}).get("node.name"): item
        for item in objects
        if item["type"] == "PipeWire:Interface:Node"
    }
    nodes = {name: (item.get("info") or {}).get("props", {}) for name, item in items.items()}
    if audio.sink not in nodes or "stagebox-usb" in nodes:
        raise ValueError("The limited sink must be present and the raw USB sink hidden")
    output = nodes.get("stagebox-limiter-output", {})
    if (
        output.get("target.object") != "stagebox-usb"
        or output.get("node.dont-fallback") is not True
        or output.get("node.dont-reconnect") is not True
    ):
        raise ValueError("The limiter must target only the configured USB output")
    return (
        int(nodes[audio.sink].get("object.serial", items[audio.sink]["id"])),
        int(output.get("object.serial", items["stagebox-limiter-output"]["id"])),
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["verify"])
    parser.add_argument("path", type=Path)
    arguments = parser.parse_args()
    configured_audio = SiteConfig.model_validate_json(arguments.path.read_text()).audio
    if configured_audio is None:
        raise ValueError("Audio is not configured")
    verify_output(configured_audio)
