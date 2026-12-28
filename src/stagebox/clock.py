"""Time boundaries: elapsed deadlines never depend on changes to wall time."""

import time
from typing import Protocol


class Clock(Protocol):
    def wall_ms(self) -> int: ...
    def elapsed_ms(self) -> int: ...


class SystemClock:
    def wall_ms(self) -> int:
        return int(time.time() * 1000)

    def elapsed_ms(self) -> int:
        return time.monotonic_ns() // 1_000_000
