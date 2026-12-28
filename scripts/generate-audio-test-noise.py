#!/usr/bin/env python3
"""Regenerate the checked-in deterministic Stagebox white-noise test clips."""

from __future__ import annotations

import random
import struct
import wave
from pathlib import Path

RATE = 48_000
SECONDS = 10
PEAK = 0.15
CHANNELS = ("left", "right", "centre", "both")
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "files" / "audio"


def samples_for(channel: str) -> bytes:
    amplitude = int(32767 * PEAK)
    random_source = random.Random(0)
    samples = bytearray(RATE * SECONDS * 4)
    for frame in range(RATE * SECONDS):
        left = right = 0
        if channel in {"left", "both"}:
            left = random_source.randint(-amplitude, amplitude)
        if channel in {"right", "both"}:
            right = random_source.randint(-amplitude, amplitude)
        if channel == "centre":
            left = right = random_source.randint(-amplitude, amplitude)
        struct.pack_into("<hh", samples, frame * 4, left, right)
    return bytes(samples)


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    for channel in CHANNELS:
        path = OUTPUT_DIR / f"audio-test-{channel}.wav"
        with wave.open(str(path), "wb") as output:
            output.setparams((2, 2, RATE, 0, "NONE", "not compressed"))
            output.writeframes(samples_for(channel))
        print(path)


if __name__ == "__main__":
    main()
