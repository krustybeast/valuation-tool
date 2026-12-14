"""Apple inputs and check values, transcribed from docs/methodology.md.

Sections: revenue (§1–3), costs & NOPAT (§3–5), cash flow (§6–9), WACC (§10), DCF (§11–13). Later modules append their own.
Units: $M. Rates as decimals (0.07 = 7%).
"""

from datetime import date

from engine.cash_flow import CashFlowAssumptions
from engine.dcf import DcfAssumptions, EquityBridgeInputs
from engine.operating import OperatingAssumptions
from engine.revenue import Segment
from engine.scenarios import Scenario, ScenarioRow
from engine.wacc import WaccInputs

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


# =============================================================================
# Cash flow (methodology.md §3 other assumptions, §6 D&A/SBC, §7 WC, §8 CapEx, §9 UFCF)
# =============================================================================
DA_PCT = _pct(*(2.8,) * 10)  # % of total revenue
SBC_PCT = _pct(*(3.0,) * 10)  # % of total revenue
WC_PCT = _pct(*(8.0,) * 10)  # % of CHANGE in revenue; + = cash inflow (added in UFCF)
CAPEX_PCT = _pct(*(3.0,) * 10)  # % of total revenue


def apple_cash_flow_assumptions(wc_pct: tuple[float, ...] | None = None) -> CashFlowAssumptions:
    """Build Apple's cash flow assumptions; optionally override the WC % row."""
    return CashFlowAssumptions(
        da_pct_of_revenue=DA_PCT,
        sbc_pct_of_revenue=SBC_PCT,
        wc_pct_of_revenue_change=wc_pct if wc_pct is not None else WC_PCT,
        capex_pct_of_revenue=CAPEX_PCT,
    )


# --- Historical inputs, FY21–FY25 (§6–§8) -------------------------------------
HISTORICAL_DA = (11_284, 11_104, 11_519, 11_445, 11_698)
HISTORICAL_SBC = (7_906, 9_038, 10_833, 11_688, 12_863)
HISTORICAL_CAPEX = (11_085, 10_708, 10_959, 9_447, 12_715)  # positive; subtracted
# Cash flow statement signs: negative = cash outflow (WC investment).
HISTORICAL_WC_COMPONENTS = {
    "Accounts receivable": (-10_125, -1_823, -1_688, -3_788, -6_682),
    "Vendor non-trade receivables": (-3_903, -7_520, 1_271, -1_356, -347),
    "Inventories": (-2_642, 1_484, -1_618, -1_046, 1_400),
    "Other assets": (-8_042, -6_499, -5_684, -11_731, -9_197),
    "Accounts payable": (12_326, 9_448, -1_889, 6_020, 902),
    "Other liabilities": (7_475, 6_110, 3_031, 15_552, -11_076),
}

# --- Check values: historical (§6–§9) -----------------------------------------
EXPECTED_HISTORICAL_DA_PCT = (0.031, 0.028, 0.030, 0.029, 0.028)
EXPECTED_HISTORICAL_SBC_PCT = (0.022, 0.023, 0.028, 0.030, 0.031)
EXPECTED_HISTORICAL_CAPEX_PCT = (0.030, 0.027, 0.029, 0.024, 0.031)
EXPECTED_HISTORICAL_CASH_FROM_WC = (-4_911, 1_200, -6_577, 3_651, -25_000)
EXPECTED_HISTORICAL_WC_PCT = (None, 0.042, 0.596, 0.471, -0.995)
EXPECTED_HISTORICAL_UFCF = (97_616, 110_771, 102_376, 110_804, 99_177)
EXPECTED_HISTORICAL_UFCF_GROWTH = (None, 0.135, -0.076, 0.082, -0.105)

# --- Check values: projected 2026–2035 (§6–§9) --------------------------------
EXPECTED_DA = (
    12_568, 13_518, 14_503, 15_520, 16_571,
    17_628, 18_682, 19_724, 20_745, 21_787,
)
EXPECTED_SBC = (
    13_465, 14_484, 15_538, 16_629, 17_755,
    18_887, 20_016, 21_133, 22_227, 23_343,
)
EXPECTED_CASH_FROM_WC = (
    2_615, 2_715, 2_813, 2_908, 3_002,
    3_019, 3_011, 2_978, 2_917, 2_976,
)
EXPECTED_CAPEX = EXPECTED_SBC  # §8: capex % = SBC % = 3.0% every year
EXPECTED_UFCF = (
    139_321, 150_734, 162_898, 175_410, 188_247,
    199_806, 210_915, 221_399, 231_379, 241_577,
)
EXPECTED_UFCF_GROWTH = (0.405, 0.082, 0.081, 0.077, 0.073, 0.061, 0.056, 0.050, 0.045, 0.044)


# =============================================================================
# WACC (methodology.md §10)
# =============================================================================
RISK_FREE_RATE = 0.0425  # exact cell value (template displays 4.3%)
EQUITY_RISK_PREMIUM = 0.042  # Damodaran
BETA = 1.1  # levered, Yahoo Finance
PRE_TAX_COST_OF_DEBT = 0.048  # coupon on outstanding bonds (YTM would be more correct)
WACC_TAX_RATE = 0.16  # historical effective rate
MARKET_CAP = 3_880_000  # $3.88T, $M
TOTAL_DEBT = 90_510  # $M, same figure as the Conclusion tab's equity bridge

# The template typed rounded weights; used only to confirm its 8.7587%.
TEMPLATE_EQUITY_WEIGHT = 0.977
TEMPLATE_DEBT_WEIGHT = 0.023


def apple_wacc_inputs(equity_value: float = MARKET_CAP, debt_value: float = TOTAL_DEBT) -> WaccInputs:
    """Apple's WACC inputs; market values by default."""
    return WaccInputs(
        risk_free_rate=RISK_FREE_RATE,
        equity_risk_premium=EQUITY_RISK_PREMIUM,
        beta=BETA,
        pre_tax_cost_of_debt=PRE_TAX_COST_OF_DEBT,
        tax_rate=WACC_TAX_RATE,
        equity_value=equity_value,
        debt_value=debt_value,
    )


# --- Check values (§10) ---------------------------------------------------------
EXPECTED_COST_OF_EQUITY = 0.0887  # 4.25% + 1.1 × 4.2%
EXPECTED_AFTER_TAX_COST_OF_DEBT = 0.04032  # 4.8% × (1 − 16%)
EXPECTED_WACC = 0.087597  # corrected CAPM, market-value weights (headline)
EXPECTED_WACC_TEMPLATE_WEIGHTS = 0.087587  # corrected CAPM, template's 97.7% / 2.3%
TEMPLATE_WACC = 0.091739  # template's (Rf + ERP) × β; for dcf.py template-mode test
WACC_TOLERANCE = 0.000001  # ±0.0001pp: check values are given to 4 dp of a percent


# =============================================================================
# DCF (methodology.md §11 PV of UFCF, §12 Terminal Value, §13 Conclusion)
# =============================================================================
FY25_END = date(2025, 9, 27)  # Apple FY25 year end; default valuation date (no stub)
TERMINAL_GROWTH = 0.03  # Gordon growth g (template input)
CASH = 132_420  # $M, cash & equivalents (open question: incl. LT securities?)
# TOTAL_DEBT (90,510) is defined in the WACC section and reused for the bridge.
DILUTED_SHARES = 14_681  # millions; labelled "#000's" on the sheet. Basic vs diluted unconfirmed
CURRENT_PRICE = 263.8  # $ per share


def apple_bridge() -> EquityBridgeInputs:
    return EquityBridgeInputs(
        cash=CASH, debt=TOTAL_DEBT, diluted_shares=DILUTED_SHARES, current_price=CURRENT_PRICE
    )


def apple_dcf_assumptions(wacc: float, **kwargs) -> DcfAssumptions:
    return DcfAssumptions(
        wacc=wacc, terminal_growth=TERMINAL_GROWTH, last_fiscal_year_end=FY25_END, **kwargs
    )


# --- Check values: template sheet (WACC 9.1739%) --------------------------------
TEMPLATE_PV_UFCF = (
    127_614, 126_466, 125_187, 123_475, 121_376,
    118_004, 114_097, 109_704, 105_015, 100_431,
)
TEMPLATE_SUM_PV_UFCF = 1_171_369
TEMPLATE_TERMINAL_VALUE = 4_030_234
TEMPLATE_PV_TERMINAL_VALUE = 1_675_483
TEMPLATE_EBITDA_2035 = 287_817
TEMPLATE_IMPLIED_EV_EBITDA = 14.0
TEMPLATE_ENTERPRISE_VALUE = 2_846_852
TEMPLATE_TV_PCT_OF_EV = 0.589
TEMPLATE_EQUITY_VALUE = 2_888_762
TEMPLATE_IMPLIED_PRICE = 196.8
TEMPLATE_UPSIDE_AS_SHOWN = 0.341  # reversed formula: current / implied − 1
# The sheet's WACC is shown to 4 dp, so TV-driven values carry ~1e-5 relative noise.
TEMPLATE_REL_TOL = 0.00002

# --- Check values: engine, corrected WACC 8.7597% (full chain, 1-dp inputs) -----
EXPECTED_SUM_PV_UFCF = 1_195_466
EXPECTED_TERMINAL_VALUE = 4_321_208
EXPECTED_PV_TERMINAL_VALUE = 1_866_055
EXPECTED_ENTERPRISE_VALUE = 3_061_522
EXPECTED_TV_PCT_OF_EV = 0.6095
EXPECTED_IMPLIED_EV_EBITDA = 15.01
EXPECTED_EQUITY_VALUE = 3_103_432
EXPECTED_IMPLIED_PRICE = 211.39  # headline corrected price
EXPECTED_UPSIDE = -0.1987
EXPECTED_IMPLIED_PRICE_TEMPLATE_UFCF = 211.34  # same WACC, template's own UFCF
EXPECTED_IMPLIED_PRICE_MID_YEAR = 220.33  # mid-year, Gordon TV at N − 0.5


# =============================================================================
# Sensitivity (methodology.md §14)
# =============================================================================
# The template's absolute axes (rows top → bottom, columns left → right).
TEMPLATE_SENSITIVITY_WACC = tuple(x / 1000 for x in range(110, 65, -5))  # 11.0% … 7.0%
TEMPLATE_SENSITIVITY_GROWTH = tuple(x / 1000 for x in range(-5, 50, 5))  # −0.5% … 4.5%

# §14 "Recalculated" column: the template's own UFCF, cash, debt and shares, recalculated
# live (the sheet's pasted grid is ~0.7% higher and stale). (WACC, g) → $ per share.
EXPECTED_SENSITIVITY_RECALCULATED = {
    (0.090, 0.030): 202.64,
    (0.095, 0.030): 186.61,
    (0.110, -0.005): 126.17,
    (0.070, 0.045): 441.39,
}
SENSITIVITY_PRICE_TOLERANCE = 0.01  # ±1¢: §14 values are given to the cent
