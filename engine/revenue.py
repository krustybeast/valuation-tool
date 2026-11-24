"""Segment revenue: historical totals/growth and the projection.

methodology.md §1 (Revenue H), §2 (Revenue P), §3 (growth scenarios).

    Revenue_t       = Revenue_(t−1) × (1 + g_t)          per segment, g_t from the selected scenario
    Total_t         = Σ segment revenue_t
    Total growth_t  = Total_t / Total_(t−1) − 1          from totals, never an average of segment rates

Deviation #4: the projection base year is the last historical value (linked),
not a separately typed input as on the template's Revenue (P) tab.

Units: $M. Rates are decimals (0.07 = 7%).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from engine.scenarios import ScenarioRow


@dataclass(frozen=True)
class Segment:
    """A revenue segment: name, historical revenue ($M, oldest first) and growth scenarios."""

    name: str
    historical: tuple[float, ...]
    growth: ScenarioRow

    def __post_init__(self) -> None:
        object.__setattr__(self, "historical", tuple(float(x) for x in self.historical))
        if not self.name:
            raise ValueError("Segment name must not be empty")
        if not self.historical:
            raise ValueError(f"Segment {self.name!r}: historical revenue must not be empty")
        if any(x < 0 for x in self.historical):
            raise ValueError(f"Segment {self.name!r}: historical revenue must be >= 0")
        # Growth of −100% or worse would make revenue zero or negative.
        if any(g <= -1.0 for g in self.growth.values):
            raise ValueError(f"Segment {self.name!r}: growth rates must be > −100%")


@dataclass(frozen=True)
class HistoricalRevenue:
    segment_growth: dict[str, tuple[float | None, ...]]  # first year None (blank in template)
    totals: tuple[float, ...]
    total_growth: tuple[float | None, ...]


@dataclass(frozen=True)
class RevenueProjection:
    segment_revenue: dict[str, tuple[float, ...]]  # projected years only
    segment_growth: dict[str, tuple[float, ...]]  # the selected rates actually applied
    base_year_total: float  # last historical total; Revenue_(t−1) for projection year 1
    totals: tuple[float, ...]
    total_growth: tuple[float, ...]


def _growth_series(values: Sequence[float]) -> tuple[float | None, ...]:
    """Year-over-year growth; None for the first year, or where the prior year is 0."""
    out: list[float | None] = [None]
    for prev, cur in zip(values, values[1:]):
        out.append(None if prev == 0 else cur / prev - 1)
    return tuple(out)


def _validate_segments(segments: Sequence[Segment]) -> None:
    if not segments:
        raise ValueError("At least one revenue segment is required")
    names = [s.name for s in segments]
    if len(set(names)) != len(names):
        raise ValueError(f"Segment names must be unique, got {names}")
    if len({len(s.historical) for s in segments}) != 1:
        raise ValueError("All segments must have the same number of historical years")
    if len({len(s.growth) for s in segments}) != 1:
        raise ValueError("All segments must have the same number of projection years")


def _sum_by_year(series: Sequence[Sequence[float]]) -> tuple[float, ...]:
    return tuple(sum(year) for year in zip(*series))


def historical_revenue(segments: Sequence[Segment]) -> HistoricalRevenue:
    """Totals and growth for the historical period (Revenue H)."""
    _validate_segments(segments)
    totals = _sum_by_year([s.historical for s in segments])
    return HistoricalRevenue(
        segment_growth={s.name: _growth_series(s.historical) for s in segments},
        totals=totals,
        total_growth=_growth_series(totals),
    )


def project_revenue(segments: Sequence[Segment]) -> RevenueProjection:
    """Project each segment with its selected growth rates (Revenue P)."""
    _validate_segments(segments)
    base_year_total = sum(s.historical[-1] for s in segments)
    if base_year_total <= 0:
        raise ValueError("Base-year total revenue must be > 0")

    segment_revenue: dict[str, tuple[float, ...]] = {}
    segment_growth: dict[str, tuple[float, ...]] = {}
    for seg in segments:
        rates = seg.growth.values
        revenue = seg.historical[-1]  # linked base year (deviation #4)
        projected: list[float] = []
        for g in rates:
            revenue = revenue * (1 + g)
            projected.append(revenue)
        segment_revenue[seg.name] = tuple(projected)
        segment_growth[seg.name] = rates

    totals = _sum_by_year(list(segment_revenue.values()))
    prior_totals = (base_year_total,) + totals[:-1]
    total_growth = tuple(cur / prev - 1 for prev, cur in zip(prior_totals, totals))

    return RevenueProjection(
        segment_revenue=segment_revenue,
        segment_growth=segment_growth,
        base_year_total=base_year_total,
        totals=totals,
        total_growth=total_growth,
    )
