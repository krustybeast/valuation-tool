"""Apple check values, transcribed from docs/methodology.md.

The inputs live in data/apple_example.py (shared with the app) and are re-exported
here, so tests can keep using `apple.<NAME>` for inputs and check values alike.
This file holds the expected outputs and tolerances only.

Sections: revenue (§1–3), costs & NOPAT (§3–5), cash flow (§6–9), WACC (§10), DCF (§11–13),
sensitivity (§14). Units: $M. Rates as decimals (0.07 = 7%).
"""

from data.apple_example import (  # noqa: F401  (re-exported inputs)
    BETA,
    CAPEX_PCT,
    CASH,
    CURRENT_PRICE,
    DA_PCT,
    DILUTED_SHARES,
    EQUITY_RISK_PREMIUM,
    FY25_END,
    GROSS_MARGIN_SCENARIOS,
    GROWTH_SCENARIOS,
    HISTORICAL_CAPEX,
    HISTORICAL_COGS,
    HISTORICAL_DA,
    HISTORICAL_RD,
    HISTORICAL_SBC,
    HISTORICAL_SEGMENT_REVENUE,
    HISTORICAL_SGA,
    HISTORICAL_TAXES,
    HISTORICAL_WC_COMPONENTS,
    HISTORICAL_YEARS,
    MARKET_CAP,
    OPERATING_MARGIN_SCENARIOS,
    PRE_TAX_COST_OF_DEBT,
    PROJECTION_YEARS,
    RD_SHARE_OF_OPEX,
    RISK_FREE_RATE,
    SBC_PCT,
    TAX_RATE,
    TERMINAL_GROWTH,
    TOTAL_DEBT,
    WACC_TAX_RATE,
    WC_PCT,
    apple_bridge,
    apple_cash_flow_assumptions,
    apple_dcf_assumptions,
    apple_historicals,
    apple_model_inputs,
    apple_operating_assumptions,
    apple_segments,
    apple_wacc_inputs,
)

# --- Tolerances (CLAUDE.md "Testing") ---------------------------------------
TOLERANCE_MILLIONS = 1  # ±$1M on $M values (template displays whole $M)
TOLERANCE_PCT = 0.001  # ±0.1pp on rates the template displays at 1 dp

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
# The template typed rounded weights; used only to confirm its 8.7587%.
TEMPLATE_EQUITY_WEIGHT = 0.977
TEMPLATE_DEBT_WEIGHT = 0.023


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
EXPECTED_IMPLIED_PRICE_TEMPLATE_MODE = 196.82  # full chain at the template's 9.1739% (§13)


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
