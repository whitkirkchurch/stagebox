"""One persistent, read-only graph monitor instead of repeated PipeWire clients."""

import asyncio
import codecs
import json
from contextlib import suppress
from typing import Any

from stagebox.audio import pipewire_environment
from stagebox.config import AudioConfig


class PipeWireGraph:
    def __init__(self, audio: AudioConfig) -> None:
        self.audio = audio
        self.nodes: dict[int, dict[str, Any]] = {}
        self.process: asyncio.subprocess.Process | None = None
        self.task: asyncio.Task[None] | None = None
        self.ready = asyncio.Event()

    async def read(self) -> list[dict[str, Any]]:
        if self.task is None:
            self.process = await asyncio.create_subprocess_exec(
                "pw-dump",
                "--remote=pipewire-0",
                "--monitor",
                "--no-colors",
                env=pipewire_environment(self.audio),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            self.task = asyncio.create_task(self._watch())
        try:
            await asyncio.wait_for(self.ready.wait(), 5)
            if self.task.done():
                self.task.result()
        except BaseException:
            # Never retain a disconnected or malformed monitor's cached graph.
            await self.stop()
            raise
        return list(self.nodes.values())

    async def _watch(self) -> None:
        assert self.process and self.process.stdout
        decoder = json.JSONDecoder()
        utf8 = codecs.getincrementaldecoder("utf-8")()
        pending = ""
        synchronized = False
        try:
            while chunk := await self.process.stdout.read(65536):
                pending += utf8.decode(chunk)
                while pending := pending.lstrip():
                    try:
                        changes, end = decoder.raw_decode(pending)
                    except json.JSONDecodeError:
                        break  # A JSON array may span any number of pipe reads.
                    for item in changes:
                        identity = int(item["id"])
                        if item.get("info") is None:
                            self.nodes.pop(identity, None)
                        elif item.get("type") == "PipeWire:Interface:Node":
                            # State/parameter-only changes need not repeat the node properties.
                            node = self.nodes.setdefault(identity, {"id": identity, "type": item["type"], "info": {}})
                            node["info"].update({k: v for k, v in item["info"].items() if k != "params"})
                        elif item.get("type") == "PipeWire:Interface:Core" and item.get("info") is not None:
                            synchronized = True
                    pending = pending[end:]
                    if synchronized:
                        self.ready.set()
            raise OSError("PipeWire graph monitor disconnected")
        finally:
            self.ready.set()

    async def stop(self) -> None:
        if self.task:
            self.task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await self.task
        if self.process and self.process.returncode is None:
            with suppress(ProcessLookupError):
                self.process.kill()
            await self.process.wait()
        self.process, self.task = None, None
        self.nodes.clear()
        self.ready.clear()
