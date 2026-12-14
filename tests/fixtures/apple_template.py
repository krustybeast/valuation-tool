"""Apple inputs and check values, transcribed from docs/methodology.md.

Sections: revenue (§1–3), costs & NOPAT (§3–5). Later modules append their own.
Units: $M. Rates as decimals (0.07 = 7%).
"""

from engine.operating import OperatingAssumptions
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


# =============================================================================
# Costs & NOPAT (methodology.md §3 cost assumptions, §4 Costs, §5 NOPAT)
# =============================================================================
# Inputs are the 1-dp values shown in methodology.md. The template's Base OM
# and R&D % rows carry hidden decimals, so EBIT-driven lines only match within
# a widened tolerance (see tests/test_operating.py).

GROSS_MARGIN_SCENARIOS = dict(
    upside=_pct(47.7, 48.2, 48.7, 49.2, 49.7, 50.2, 50.7, 51.2, 51.7, 52.2),
    base=_pct(47.7, 47.9, 48.2, 48.5, 48.8, 49.1, 49.4, 49.7, 50.0, 50.3),
    downside=_pct(47.7, 47.4, 47.1, 46.8, 46.5, 46.2, 45.9, 45.6, 45.3, 45.0),
    selected=Scenario.BASE,
)

OPERATING_MARGIN_SCENARIOS = dict(
    upside=_pct(32.9, 33.3, 33.7, 34.1, 34.5, 34.9, 35.3, 35.7, 36.1, 36.5),
    base=_pct(32.9, 33.2, 33.5, 33.7, 33.9, 34.1, 34.2, 34.2, 34.2, 34.2),
    downside=_pct(32.9, 32.7, 32.5, 32.3, 32.1, 31.9, 31.7, 31.5, 31.3, 31.1),
    selected=Scenario.BASE,
)

# SG&A % (43.5 / 42.6 / … / 35.5) is not an input: SG&A = OpEx − R&D (deviation #7).
# The template's R&D % + SG&A % = 100% every year, so this is equivalent.
RD_SHARE_OF_OPEX = _pct(56.5, 57.4, 58.3, 59.2, 60.1, 61.0, 61.9, 62.8, 63.7, 64.5)

TAX_RATE = _pct(16.0, 16.0, 16.0, 16.0, 16.0, 16.5, 17.0, 17.5, 18.0, 18.5)


def apple_operating_assumptions(
    gm_selected: int | None = None,
    om_selected: int | None = None,
    rd_share: tuple[float, ...] | None = None,
) -> OperatingAssumptions:
    """Build Apple's operating assumptions; optionally override selectors or the R&D share."""
    gm, om = GROSS_MARGIN_SCENARIOS, OPERATING_MARGIN_SCENARIOS
    return OperatingAssumptions(
        gross_margin=ScenarioRow(
            gm["upside"], gm["base"], gm["downside"],
            gm_selected if gm_selected is not None else int(gm["selected"]),
        ),
        operating_margin=ScenarioRow(
            om["upside"], om["base"], om["downside"],
            om_selected if om_selected is not None else int(om["selected"]),
        ),
        rd_share_of_opex=rd_share if rd_share is not None else RD_SHARE_OF_OPEX,
        tax_rate=TAX_RATE,
    )


# --- Historical inputs, FY21–FY25 (§4, §5) ------------------------------------
HISTORICAL_COGS = (212_981, 223_546, 214_137, 210_352, 220_960)
HISTORICAL_RD = (21_914, 26_251, 29_915, 31_370, 34_550)
HISTORICAL_SGA = (21_973, 25_094, 24_932, 26_097, 27_601)
HISTORICAL_TAXES = (14_527, 19_300, 16_741, 29_749, 20_719)

# --- Check values: historical (§4, §5) ----------------------------------------
EXPECTED_HISTORICAL_GROSS_PROFIT = (152_836, 170_782, 169_148, 180_683, 195_201)
EXPECTED_HISTORICAL_GROSS_MARGIN = (0.418, 0.433, 0.441, 0.462, 0.469)
EXPECTED_HISTORICAL_EBIT = (108_949, 119_437, 114_301, 123_216, 133_050)
EXPECTED_HISTORICAL_OPERATING_MARGIN = (0.298, 0.303, 0.298, 0.315, 0.320)
EXPECTED_HISTORICAL_TAX_RATE = (0.133, 0.162, 0.146, 0.241, 0.156)
EXPECTED_HISTORICAL_NOPAT = (94_422, 100_137, 97_560, 93_467, 112_331)

# --- Check values: projected 2026–2035 (§4, §5) -------------------------------
EXPECTED_GROSS_PROFIT = (
    214_098, 231_254, 249_651, 268_837, 288_814,
    309_118, 329_601, 350_101, 370_448, 391_381,
)
EXPECTED_COGS = (
    234_745, 251_531, 268_297, 285_466, 303_018,
    320_450, 337_607, 354_328, 370_448, 386_712,
)
EXPECTED_EBIT = (
    147_785, 160_120, 173_312, 186_883, 200_801,
    214_562, 227_978, 240_845, 253_313, 266_031,
)
EXPECTED_RD = (
    37_469, 40_847, 44_531, 48_549, 52_929,
    57_708, 62_921, 68_606, 74_572, 80_881,
)
EXPECTED_SGA = (
    28_845, 30_288, 31_808, 33_405, 35_083,
    36_847, 38_701, 40_650, 42_563, 44_469,
)
EXPECTED_TAXES = (
    23_646, 25_619, 27_730, 29_901, 32_128,
    35_403, 38_756, 42_148, 45_596, 49_216,
)
EXPECTED_NOPAT = (
    124_139, 134_500, 145_582, 156_982, 168_673,
    179_160, 189_222, 198_697, 207_717, 216_815,
)
EXPECTED_2026_OPEX = 66_313  # §4 reconciliation: GP 214,098 − OI 147,785 (rounded)
