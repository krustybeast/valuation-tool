"""Apple example inputs, transcribed from docs/methodology.md.

This is the app's pre-loaded company and the inputs for the test fixtures. It holds
**inputs only**: the expected outputs (check values) live in
tests/fixtures/apple_template.py, next to the tests that use them.

Static constants; no network calls.
Units: $M for financials, millions for share counts, $ per share. Rates as decimals (0.07 = 7%).
"""

from datetime import date

from data.company import CompanyData
from engine.cash_flow import CashFlowAssumptions
from engine.dcf import DcfAssumptions, EquityBridgeInputs
from engine.model import HistoricalInputs, ModelInputs
from engine.operating import OperatingAssumptions
from engine.revenue import Segment
from engine.scenarios import Scenario, ScenarioRow
from engine.wacc import WaccInputs

# --- Periods -----------------------------------------------------------------
HISTORICAL_YEARS = (2021, 2022, 2023, 2024, 2025)  # Apple FY (ends late September)
PROJECTION_YEARS = tuple(range(2026, 2036))  # 10 years


def _pct(*values: float) -> tuple[float, ...]:
    """Percent → decimal, so the rows below read like the methodology tables."""
    return tuple(v / 100 for v in values)


# =============================================================================
# Revenue (methodology.md §1 Revenue H, §3 growth scenarios)
# =============================================================================
HISTORICAL_SEGMENT_REVENUE = {
    "iPhone": (191_973, 205_489, 200_583, 201_183, 209_586),
    "Mac": (35_190, 40_177, 29_357, 29_984, 33_708),
    "iPad": (31_862, 29_292, 28_300, 26_694, 28_023),
    "Wearables, Home & Access.": (38_367, 41_241, 39_845, 37_005, 35_686),
    "Services": (68_425, 78_129, 85_200, 96_169, 109_158),
}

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


# =============================================================================
# Costs & NOPAT (methodology.md §3 cost assumptions, §4 Costs, §5 NOPAT)
# =============================================================================
# 1-dp values as shown in methodology.md. The template's Base OM and R&D % rows
# carry hidden decimals, so EBIT-driven outputs only match within a widened
# tolerance (methodology.md §3 "Testing tolerance").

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


# Historical reported figures, FY21–FY25 (§4, §5)
HISTORICAL_COGS = (212_981, 223_546, 214_137, 210_352, 220_960)
HISTORICAL_RD = (21_914, 26_251, 29_915, 31_370, 34_550)
HISTORICAL_SGA = (21_973, 25_094, 24_932, 26_097, 27_601)
HISTORICAL_TAXES = (14_527, 19_300, 16_741, 29_749, 20_719)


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


# Historical reported figures, FY21–FY25 (§6–§8)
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


# =============================================================================
# WACC (methodology.md §10)
# =============================================================================
RISK_FREE_RATE = 0.0425  # 10-year US Treasury; exact cell value (template displays 4.3%)
EQUITY_RISK_PREMIUM = 0.042  # Damodaran
BETA = 1.1  # levered, Yahoo Finance
PRE_TAX_COST_OF_DEBT = 0.048  # coupon on outstanding bonds (YTM would be more correct)
WACC_TAX_RATE = 0.16  # historical effective rate
MARKET_CAP = 3_880_000  # $3.88T, $M
# $M; used for both the WACC weight and the equity bridge. = LT debt + commercial paper at
# 27 Dec 2025 (Q1 FY26 10-Q), not at FY25 year end like cash (methodology.md §13).
TOTAL_DEBT = 90_510
# The template's own WACC from its wrong CAPM, (Rf + ERP) × β. Never computed by the
# engine; passed as wacc_override ("template mode") to reproduce the sheet's $196.8.
TEMPLATE_WACC = 0.091739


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


# =============================================================================
# DCF (methodology.md §11 PV of UFCF, §12 Terminal Value, §13 Conclusion)
# =============================================================================
FY25_END = date(2025, 9, 27)  # Apple FY25 year end; default valuation date (no stub)
TERMINAL_GROWTH = 0.03  # Gordon growth g (template input)
# $M at FY25 year end: cash & equivalents + current + NON-current marketable securities
# (35,934 + 18,763 + 77,723, checked against EDGAR; methodology.md §13).
CASH = 132_420
# Millions (labelled "#000's" on the sheet). Despite the name, this is the template's BASIC
# cover-page count from the Q1 FY26 10-Q (methodology.md §13); kept so the check values hold.
DILUTED_SHARES = 14_681
CURRENT_PRICE = 263.8  # $ per share
# The app labels the share count as basic, because it is (see DILUTED_SHARES above).
APPLE_SHARES_LABEL = "Basic shares"
APPLE_SHARES_NOTE = (
    "The template's figure is the basic cover-page count from the Q1 FY26 10-Q, not a "
    "diluted count; kept as is so the template's check values hold. Adding dilution would "
    "lower the implied price slightly."
)


def apple_bridge() -> EquityBridgeInputs:
    return EquityBridgeInputs(
        cash=CASH, debt=TOTAL_DEBT, diluted_shares=DILUTED_SHARES, current_price=CURRENT_PRICE
    )


def apple_dcf_assumptions(wacc: float, **kwargs) -> DcfAssumptions:
    return DcfAssumptions(
        wacc=wacc, terminal_growth=TERMINAL_GROWTH, last_fiscal_year_end=FY25_END, **kwargs
    )


# =============================================================================
# Full model inputs (engine/model.py)
# =============================================================================
def apple_historicals() -> HistoricalInputs:
    return HistoricalInputs(
        cogs=HISTORICAL_COGS,
        rd=HISTORICAL_RD,
        sga=HISTORICAL_SGA,
        taxes=HISTORICAL_TAXES,
        da=HISTORICAL_DA,
        sbc=HISTORICAL_SBC,
        capex=HISTORICAL_CAPEX,
        working_capital_components=HISTORICAL_WC_COMPONENTS,
    )


def apple_model_inputs(**overrides) -> ModelInputs:
    """Apple's full model inputs (the app's defaults). Keyword overrides replace any field."""
    fields = dict(
        segments=apple_segments(),
        operating=apple_operating_assumptions(),
        cash_flow=apple_cash_flow_assumptions(),
        historicals=apple_historicals(),
        wacc_inputs=apple_wacc_inputs(),
        bridge=apple_bridge(),
        terminal_growth=TERMINAL_GROWTH,
        last_fiscal_year_end=FY25_END,
    )
    fields.update(overrides)
    return ModelInputs(**fields)


# =============================================================================
# The app's default company
# =============================================================================
COMPANY_NAME = "Apple Inc."
TICKER = "AAPL"
DATA_SOURCE = "Apple example (methodology.md template)"


def apple_company() -> CompanyData:
    """Apple as a CompanyData: the app's default company."""
    return CompanyData(
        name=COMPANY_NAME,
        ticker=TICKER,
        data_source=DATA_SOURCE,
        historical_years=HISTORICAL_YEARS,
        projection_years=PROJECTION_YEARS,
        defaults=apple_model_inputs(),
        template_wacc=TEMPLATE_WACC,
        shares_label=APPLE_SHARES_LABEL,
        shares_note=APPLE_SHARES_NOTE,
    )
