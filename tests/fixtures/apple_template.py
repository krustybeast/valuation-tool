"""Apple inputs and check values, transcribed from docs/methodology.md.

Revenue sections only (§1–3). Later modules append their own sections.
Units: $M. Rates as decimals (0.07 = 7%).
"""

from engine.revenue import Segment
from engine.scenarios import Scenario, ScenarioRow

# --- Tolerances (CLAUDE.md "Testing") ---------------------------------------
TOLERANCE_MILLIONS = 1  # ±$1M on $M values (template displays whole $M)
TOLERANCE_PCT = 0.001  # ±0.1pp on rates the template displays at 1 dp

# --- Periods -----------------------------------------------------------------
HISTORICAL_YEARS = (2021, 2022, 2023, 2024, 2025)  # Apple FY (ends late September)
PROJECTION_YEARS = tuple(range(2026, 2036))  # 10 years

# --- §1 Revenue (H): historical segment revenue, FY21–FY25 -------------------
HISTORICAL_SEGMENT_REVENUE = {
    "iPhone": (191_973, 205_489, 200_583, 201_183, 209_586),
    "Mac": (35_190, 40_177, 29_357, 29_984, 33_708),
    "iPad": (31_862, 29_292, 28_300, 26_694, 28_023),
    "Wearables, Home & Access.": (38_367, 41_241, 39_845, 37_005, 35_686),
    "Services": (68_425, 78_129, 85_200, 96_169, 109_158),
}

# --- §3 Assumptions: revenue growth scenarios, 2026–2035 ---------------------
def _pct(*values: float) -> tuple[float, ...]:
    return tuple(v / 100 for v in values)


GROWTH_SCENARIOS = {
    "iPhone": dict(
        upside=_pct(7.0, 6.5, 6.0, 5.5, 5.0, 4.5, 4.0, 3.5, 3.0, 3.0),
        base=_pct(5.0, 4.5, 4.0, 3.5, 3.0, 3.0, 3.0, 3.0, 3.0, 3.0),
        downside=_pct(3.0, 3.0, 3.0, 3.0, 3.0, 3.0, 3.0, 3.0, 3.0, 3.0),
        selected=Scenario.UPSIDE,
    ),
    "Mac": dict(
        upside=_pct(7.0, 6.5, 6.0, 5.5, 5.0, 4.5, 4.0, 3.5, 3.0, 2.5),
        base=_pct(4.5, 4.0, 3.5, 3.0, 2.5, 2.5, 2.5, 2.5, 2.5, 2.5),
        downside=_pct(2.5, 2.5, 2.5, 2.5, 2.5, 2.5, 2.5, 2.5, 2.5, 2.5),
        selected=Scenario.BASE,
    ),
    "iPad": dict(
        upside=_pct(6.5, 6.0, 5.5, 5.0, 4.5, 4.0, 3.5, 3.0, 2.5, 2.5),
        base=_pct(4.0, 3.5, 3.0, 2.5, 2.5, 2.5, 2.5, 2.5, 2.5, 2.5),
        downside=_pct(2.5, 2.5, 2.5, 2.5, 2.5, 2.5, 2.5, 2.5, 2.5, 2.5),
        selected=Scenario.UPSIDE,
    ),
    "Wearables, Home & Access.": dict(
        upside=_pct(10.5, 10.5, 10.5, 10.5, 10.5, 10.0, 9.5, 9.0, 8.5, 8.0),
        base=_pct(9.0, 9.0, 9.0, 9.0, 9.0, 8.5, 8.0, 7.5, 7.0, 6.5),
        downside=_pct(9.0, 9.0, 8.5, 8.0, 7.5, 7.0, 6.5, 6.0, 5.5, 5.0),
        selected=Scenario.BASE,
    ),
    "Services": dict(
        upside=_pct(10.5, 10.5, 10.5, 10.5, 10.5, 10.0, 9.5, 9.0, 8.5, 8.0),
        base=_pct(9.5, 9.5, 9.5, 9.5, 9.5, 9.0, 8.5, 8.0, 7.5, 7.0),
        downside=_pct(9.0, 9.0, 9.0, 9.0, 9.0, 8.5, 8.0, 7.5, 7.0, 6.5),
        selected=Scenario.UPSIDE,
    ),
}


def apple_segments(selected_overrides: dict[str, int] | None = None) -> list[Segment]:
    """Build Apple's segments; optionally override individual scenario selectors."""
    overrides = selected_overrides or {}
    segments = []
    for name, history in HISTORICAL_SEGMENT_REVENUE.items():
        s = GROWTH_SCENARIOS[name]
        row = ScenarioRow(
            upside=s["upside"],
            base=s["base"],
            downside=s["downside"],
            selected=overrides.get(name, int(s["selected"])),
        )
        segments.append(Segment(name=name, historical=history, growth=row))
    return segments


# --- Check values: §1 Revenue (H) ---------------------------------------------
EXPECTED_HISTORICAL_TOTALS = (365_817, 394_328, 383_285, 391_035, 416_161)
EXPECTED_HISTORICAL_TOTAL_GROWTH = (None, 0.078, -0.028, 0.020, 0.064)

# --- Check values: §2 Revenue (P) ---------------------------------------------
EXPECTED_2026_SEGMENT_REVENUE = {
    "iPhone": 224_257,
    "Mac": 35_225,
    "iPad": 29_844,
    "Wearables, Home & Access.": 38_898,
    "Services": 120_620,
}
EXPECTED_2026_TOTAL_GROWTH = 0.079

EXPECTED_PROJECTED_TOTALS = (
    448_844, 482_786, 517_949, 554_303, 591_832,
    629_568, 667_208, 704_429, 740_896, 778_093,
)

EXPECTED_2035_SEGMENT_REVENUE = {
    "iPhone": 334_663,
    "Mac": 45_290,
    "iPad": 42_657,
    "Wearables, Home & Access.": 78_818,
    "Services": 276_665,
}
