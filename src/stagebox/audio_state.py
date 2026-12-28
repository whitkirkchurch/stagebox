"""Current output evidence, kept separate from the operator's mute intent."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from stagebox.health import HealthService
    from stagebox.power import PowerService


@dataclass
class OutputReadiness:
    identity: tuple[int, int] | None = None
    generation: int = 0
    gain_generation: int | None = None
    gain_failed: bool = False

    @property
    def gain_ready(self) -> bool:
        return self.gain_generation == self.generation

    @property
    def ready(self) -> bool:
        return self.identity is not None and self.gain_ready

    def observe(self, identity: tuple[int, int] | None) -> None:
        if identity != self.identity:
            self.identity = identity
            self.generation += 1
            self.invalidate_gain()

    def invalidate_gain(self) -> None:
        self.gain_generation = None

    def restored(self, generation: int) -> bool:
        if generation != self.generation:
            return False
        self.gain_generation = generation
        self.gain_failed = False
        return True


class SoundReadiness:
    """Shared sound policy: controls, existing playback and new connections differ."""

    def __init__(self, power: "PowerService", output: OutputReadiness, health: "HealthService", *, muted: bool) -> None:
        self.power, self.output, self.health = power, output, health
        self.muted = muted

    @property
    def controls_available(self) -> bool:
        return self.health.availability()["sound"]

    def can_play(self) -> bool:
        return not self.muted and self.output.ready

    def can_connect(self) -> bool:
        return self.can_play() and self.power.sound_ready and self.controls_available

    def observe_power(self) -> None:
        # Contact loss alone cannot invalidate a working sink's gain.
        if not self.power.audio_hold and not self.power.sound_reported_on:
            self.output.invalidate_gain()
