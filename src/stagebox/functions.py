"""Expected QLC functions: one enumeration for generation, control and integrity."""

from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import product
from typing import TYPE_CHECKING

from stagebox.cycles import CYCLE_CHOICES

if TYPE_CHECKING:
    from stagebox.config import Zone


@dataclass
class Function:
    name: str
    zone: str
    option: str
    kind: str
    level: int | None = None
    rgb: tuple[int, int, int] | None = None
    choices: dict[str, str] | None = None


def enumerate_functions(zones: Iterable["Zone"]) -> Iterator[Function]:
    for zone in zones:
        for brightness in zone.brightness:
            yield Function(
                f"Stagebox {zone.id} brightness {brightness.id}",
                zone.id,
                brightness.id,
                "brightness",
                level=brightness.level,
            )
        for colour in zone.colours:
            if colour.mixer is None:
                yield Function(f"Stagebox {zone.id} colour {colour.id}", zone.id, colour.id, "colour", rgb=colour.rgb)
            else:
                for values in product(*CYCLE_CHOICES.values()):
                    choices = dict(zip(CYCLE_CHOICES, (value.lower() for value in values), strict=True))
                    yield Function(
                        " ".join(("Stagebox", zone.id, "mixer", *choices.values())),
                        zone.id,
                        colour.id,
                        "colour",
                        choices=choices,
                    )


def integrity(expected: Iterable[Function], names: Iterable[str]) -> list[str]:
    counts = Counter(name.casefold() for name in names)
    return [
        f"{'Missing' if not counts[f.name.casefold()] else 'Duplicate'} function: {f.name}"
        for f in expected
        if counts[f.name.casefold()] != 1
    ]
