"""Scenario selection: pick the Upside, Base or Downside row for an assumption.

Mirrors the template's nested IF (methodology.md §2):
    =IF($I10=1, Upside, IF($I10=2, Base, Downside))
with one deliberate deviation (#3): the selector must be exactly 1, 2 or 3.
The template silently treats any other value as Downside; we raise instead.

One selector applies to every projection year of that line (the template's
absolute `$I` column reference). Scenarios are chosen per line item, not globally.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum


class Scenario(IntEnum):
    """Selector values used by the template."""

    UPSIDE = 1
    BASE = 2
    DOWNSIDE = 3


def validate_selector(selected: object) -> Scenario:
    """Return `selected` as a Scenario, or raise ValueError if it isn't 1, 2 or 3.

    Only real ints are accepted. `True` (a bool is an int in Python), `2.0`
    and `"2"` are rejected so that a bad UI value can't slip through.
    """
    if isinstance(selected, bool) or not isinstance(selected, int):
        raise ValueError(
            f"Scenario selector must be an int in {{1, 2, 3}}, got {selected!r} "
            f"({type(selected).__name__})"
        )
    if selected not in (Scenario.UPSIDE, Scenario.BASE, Scenario.DOWNSIDE):
        raise ValueError(
            f"Scenario selector must be 1 (Upside), 2 (Base) or 3 (Downside), got {selected}"
        )
    return Scenario(selected)


def pick_scenario(
    upside: Sequence[float],
    base: Sequence[float],
    downside: Sequence[float],
    selected: int,
) -> tuple[float, ...]:
    """Return the row chosen by `selected` (1 = Upside, 2 = Base, 3 = Downside)."""
    scenario = validate_selector(selected)
    lengths = {len(upside), len(base), len(downside)}
    if len(lengths) != 1:
        raise ValueError(
            "Upside, Base and Downside rows must have the same length, got "
            f"{len(upside)}, {len(base)}, {len(downside)}"
        )
    if lengths == {0}:
        raise ValueError("Scenario rows must not be empty")
    # All three rows, not just the selected one: a blank (NaN) cell in an unselected
    # case would otherwise surface only when someone switches to it.
    for name, row in (("Upside", upside), ("Base", base), ("Downside", downside)):
        if any(not math.isfinite(float(x)) for x in row):
            raise ValueError(f"{name} row must contain only finite numbers (no blanks, NaN or inf)")

    rows = {Scenario.UPSIDE: upside, Scenario.BASE: base, Scenario.DOWNSIDE: downside}
    return tuple(float(x) for x in rows[scenario])


@dataclass(frozen=True)
class ScenarioRow:
    """One assumption line: three cases plus a per-line selector.

    This is the single source of truth for that assumption (the template's
    Assumptions tab). Validated on construction.
    """

    upside: tuple[float, ...]
    base: tuple[float, ...]
    downside: tuple[float, ...]
    selected: int

    def __post_init__(self) -> None:
        # Store rows as tuples so the frozen dataclass is truly immutable.
        object.__setattr__(self, "upside", tuple(self.upside))
        object.__setattr__(self, "base", tuple(self.base))
        object.__setattr__(self, "downside", tuple(self.downside))
        # Run the full validation once, at construction.
        pick_scenario(self.upside, self.base, self.downside, self.selected)

    @property
    def values(self) -> tuple[float, ...]:
        """The selected row."""
        return pick_scenario(self.upside, self.base, self.downside, self.selected)

    def __len__(self) -> int:
        return len(self.base)
