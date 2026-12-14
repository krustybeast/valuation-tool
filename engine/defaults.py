"""Default assumptions for a live ticker, from its reported history (Phase 3, step 4).

Pure: plain numbers in (reported history, balance sheet, market data), a ModelInputs
out, plus a source line for every default and warnings where a rule had to step in.
Every default stays editable in the app. Rules and reasons: methodology.md
"Live data → Default assumptions". The Apple example doesn't use this module: it keeps
the template's own assumptions.

Historical ratios (margins, tax rates, % of revenue) come from the engine's own
historical_operating / historical_cash_flow, so they are calculated once, the same way
the app's historical columns show them.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta

from engine.cash_flow import CashFlowAssumptions, historical_cash_flow
from engine.dcf import EquityBridgeInputs, fiscal_year_end_after
from engine.model import HistoricalInputs, ModelInputs
from engine.operating import OperatingAssumptions, historical_operating
from engine.revenue import Segment
from engine.scenarios import Scenario, ScenarioRow
from engine.wacc import WaccInputs

N_PROJECTION_YEARS = 10  # the template's projection length (methodology.md §2)
SEGMENT_NAME = "Total revenue"  # EDGAR has no segment data (methodology.md "Live data")

# Revenue growth: start at the historical CAGR and fade linearly to terminal growth by
# the final year, so growth has converged when the Gordon formula takes over.
GROWTH_CAGR_RANGE = (-0.10, 0.25)  # a CAGR outside this is a one-off (M&A, crisis), not a run-rate
GROWTH_CASE_SPREAD = 0.02  # upside / downside = base ± 2pp in year 1, fading to 0 with the base

# Margins: recent years are the best guide to the run-rate.
MARGIN_AVERAGE_YEARS = 3
MARGIN_CASE_DRIFT_PER_YEAR = 0.0025  # upside / downside drift ±0.25pp a year from year 2 (template shape)
MAX_GROSS_MARGIN = 1.0

# Tax: the median effective rate ignores one-offs (Apple FY24: 24.1% from a one-time charge).
TAX_RATE_RANGE = (0.10, 0.30)  # outside this, the effective rate is distorted, not a run-rate
STATUTORY_TAX_RATE = 0.21  # US federal rate since 2018: fallback when EBIT ≤ 0 in every year

# D&A, SBC, capex: % of revenue, averaged over the same recent years as margins.
CASH_FLOW_AVERAGE_YEARS = 3
# Capex starts at its recent average and fades linearly to D&A % by the final year: in the
# terminal year (which the Gordon formula grows forever) capex ≈ D&A, a steady state. Holding
# an investment-cycle peak flat (Microsoft: 25% capex vs 10% D&A) would understate value.
# Working capital: 0% of the change in revenue (approved). Historical ratios swing wildly
# (Apple: 4% → 60% → 47% → −100%), so an average would be noise; it's shown, not used.
DEFAULT_WC_PCT = 0.0

# WACC
TERMINAL_GROWTH = 0.025  # approved for live tickers: below Rf, inside long-run nominal GDP growth
EQUITY_RISK_PREMIUM = 0.042  # Damodaran, as in the Apple template (methodology.md §10); update yearly
# Blume adjustment (Bloomberg's "adjusted beta"): betas drift toward 1 over time, so the
# forward-looking estimate is 2/3 raw + 1/3 market. Approved as the live default.
BLUME_RAW_WEIGHT = 0.67
BLUME_MARKET_WEIGHT = 0.33
# Cost of debt: interest expense ÷ average debt is kept if it lands in this band over Rf;
# outside it (old low coupons, floating-rate noise, capitalised interest) it's unreliable.
COST_OF_DEBT_SPREAD_RANGE = (0.0, 0.06)
FALLBACK_DEBT_SPREAD = 0.015  # ≈ a BBB-rated spread over Treasuries


@dataclass(frozen=True)
class LiveCompanyInputs:
    """What the defaults need, as plain numbers ($M, millions of shares, $ per share).

    `revenue` and `historicals` cover the same fiscal years, oldest first.
    """

    revenue: tuple[float, ...]
    historicals: HistoricalInputs
    last_fiscal_year_end: date
    cash: float
    debt: float
    diluted_shares: float
    price: float  # must be > 0: the bridge and the WACC's equity value need it
    raw_beta: float
    risk_free_rate: float
    interest_expense: float | None = None  # latest fiscal year; None if not reported
    average_debt: float | None = None  # average of the last two fiscal year ends

    def __post_init__(self) -> None:
        object.__setattr__(self, "revenue", tuple(float(x) for x in self.revenue))
        for name in ("cash", "debt", "diluted_shares", "price", "raw_beta", "risk_free_rate"):
            value = getattr(self, name)
            if not math.isfinite(value):
                raise ValueError(f"{name} must be a finite number, got {value}")
        if self.price <= 0:
            raise ValueError("A current price > 0 is needed to set default assumptions")
        if len(self.revenue) < 2:
            raise ValueError("At least two historical years are needed to set default assumptions")


@dataclass(frozen=True)
class Defaults:
    inputs: ModelInputs
    sources: dict[str, str]  # assumption → how its default was set
    warnings: tuple[str, ...] = field(default=())


def _mean_last(values: Sequence[float], n: int) -> float:
    return statistics.fmean(values[-n:])


def linear_fade(start: float, end: float, n: int) -> tuple[float, ...]:
    """`start` in year 1, `end` in year n, straight line between."""
    if n == 1:
        return (end,)
    return tuple(start + (end - start) * t / (n - 1) for t in range(n))


def _pct(x: float) -> str:
    return f"{x:.1%}"


def growth_default(revenue: Sequence[float], terminal_growth: float, n: int) -> tuple[ScenarioRow, str, list[str]]:
    """CAGR over the historical window, faded linearly to terminal growth in year n."""
    years = len(revenue) - 1
    cagr = (revenue[-1] / revenue[0]) ** (1 / years) - 1
    low, high = GROWTH_CAGR_RANGE
    start = min(max(cagr, low), high)
    warnings = []
    if start != cagr:
        warnings.append(
            f"Revenue growth: the {years}-year CAGR of {_pct(cagr)} is outside "
            f"[{_pct(low)}, {_pct(high)}]; starting from {_pct(start)} instead. Check it."
        )
    base = linear_fade(start, terminal_growth, n)
    remaining = linear_fade(1.0, 0.0, n)  # weight on the year-1 spread: 1 → 0
    row = ScenarioRow(
        upside=tuple(b + GROWTH_CASE_SPREAD * w for b, w in zip(base, remaining)),
        base=tuple(base),
        downside=tuple(b - GROWTH_CASE_SPREAD * w for b, w in zip(base, remaining)),
        selected=int(Scenario.BASE),
    )
    source = (
        f"{years}-year revenue CAGR {_pct(cagr)}, faded linearly to terminal growth "
        f"{_pct(terminal_growth)} by year {n}; upside / downside ±{GROWTH_CASE_SPREAD:.0%} in year 1, "
        "converging to the base"
    )
    return row, source, warnings


def margin_defaults(gross_margins: Sequence[float], operating_margins: Sequence[float], n: int):
    """(gross row, operating row, sources): recent average, cases drifting apart from year 2."""
    gm = min(_mean_last(gross_margins, MARGIN_AVERAGE_YEARS), MAX_GROSS_MARGIN)
    om = min(_mean_last(operating_margins, MARGIN_AVERAGE_YEARS), gm)  # OpEx can't be negative

    def drifting(level: float) -> ScenarioRow:
        drift = [MARGIN_CASE_DRIFT_PER_YEAR * t for t in range(n)]  # 0 in year 1 (template shape)
        return ScenarioRow(
            upside=tuple(min(level + d, MAX_GROSS_MARGIN) for d in drift),
            base=(level,) * n,
            downside=tuple(level - d for d in drift),
            selected=int(Scenario.BASE),
        )

    gross, operating = drifting(gm), drifting(om)
    # Keep each case's operating margin at or below its gross margin (engine rule).
    operating = ScenarioRow(
        upside=tuple(min(o, g) for o, g in zip(operating.upside, gross.upside)),
        base=operating.base,
        downside=tuple(min(o, g) for o, g in zip(operating.downside, gross.downside)),
        selected=operating.selected,
    )
    drift_note = (
        f"flat; upside / downside drift ±{MARGIN_CASE_DRIFT_PER_YEAR:.2%} a year from year 2"
    )
    sources = {
        "Gross margin": f"{MARGIN_AVERAGE_YEARS}-year average {_pct(gm)}, {drift_note}",
        "Operating margin": f"{MARGIN_AVERAGE_YEARS}-year average {_pct(om)}, {drift_note}",
    }
    return gross, operating, sources


def tax_default(tax_rates: Sequence[float], ebit: Sequence[float]) -> tuple[float, str, list[str]]:
    """Median effective rate over years with positive EBIT, clamped to TAX_RATE_RANGE."""
    rates = [r for r, e in zip(tax_rates, ebit) if e > 0]
    if not rates:
        return STATUTORY_TAX_RATE, f"US statutory rate {_pct(STATUTORY_TAX_RATE)}", [
            "Tax rate: EBIT ≤ 0 in every historical year, so no effective rate; "
            f"using the statutory {_pct(STATUTORY_TAX_RATE)}."
        ]
    median = statistics.median(rates)
    low, high = TAX_RATE_RANGE
    rate = min(max(median, low), high)
    warnings = []
    if rate != median:
        warnings.append(
            f"Tax rate: median effective rate {_pct(median)} is outside "
            f"[{_pct(low)}, {_pct(high)}]; using {_pct(rate)}. Check it."
        )
    return rate, f"median effective rate (taxes ÷ EBIT) over {len(rates)} years: {_pct(median)}", warnings


def beta_default(raw_beta: float) -> tuple[float, str]:
    adjusted = BLUME_RAW_WEIGHT * raw_beta + BLUME_MARKET_WEIGHT
    return adjusted, (
        f"Blume-adjusted {adjusted:.2f} = {BLUME_RAW_WEIGHT} × raw {raw_beta:.2f} "
        f"+ {BLUME_MARKET_WEIGHT} (raw beta shown for reference)"
    )


def cost_of_debt_default(
    interest_expense: float | None, average_debt: float | None, risk_free_rate: float, debt: float
) -> tuple[float, str, list[str]]:
    fallback = risk_free_rate + FALLBACK_DEBT_SPREAD
    fallback_text = f"Rf {_pct(risk_free_rate)} + {FALLBACK_DEBT_SPREAD:.1%} spread = {fallback:.2%}"
    if debt == 0:
        return fallback, f"{fallback_text} (no debt, so it doesn't affect WACC)", []
    if interest_expense is None or not average_debt or average_debt <= 0:
        return fallback, fallback_text, [
            f"Cost of debt: interest expense or debt history not reported; using {fallback_text}. Check it."
        ]
    implied = abs(interest_expense) / average_debt
    low, high = COST_OF_DEBT_SPREAD_RANGE
    if risk_free_rate + low <= implied <= risk_free_rate + high:
        return implied, (
            f"interest expense {abs(interest_expense):,.0f} ÷ average debt {average_debt:,.0f} = {implied:.2%}"
        ), []
    return fallback, fallback_text, [
        f"Cost of debt: interest ÷ average debt = {implied:.2%}, outside Rf + "
        f"[{low:.0%}, {high:.0%}] (old coupons or capitalised interest); using {fallback_text}. Check it."
    ]


def valuation_date_default(last_fiscal_year_end: date, today: date) -> tuple[date, str, list[str]]:
    """Today, kept inside [last FY end, FY1 end) as the engine requires."""
    fy1_end = fiscal_year_end_after(last_fiscal_year_end)
    latest = fy1_end - timedelta(days=1)
    if today < last_fiscal_year_end:
        return last_fiscal_year_end, "last fiscal year end (today is before it)", []
    if today > latest:
        return latest, f"{latest} (day before FY1 end)", [
            f"Valuation date: today is past the first projected year end ({fy1_end}): the "
            f"10-K for that year isn't in EDGAR yet. Valuing as of {latest}."
        ]
    return today, "today (pairs with today's price and market cap)", []


def default_inputs(company: LiveCompanyInputs, today: date, n_years: int = N_PROJECTION_YEARS) -> Defaults:
    """Every model input for a live ticker, with its source."""
    h = company.historicals
    sources: dict[str, str] = {}
    warnings: list[str] = []

    hist_ops = historical_operating(company.revenue, h.cogs, h.rd, h.sga, h.taxes)
    hist_cf = historical_cash_flow(
        company.revenue, hist_ops.nopat, h.da, h.sbc, h.working_capital_components, h.capex
    )

    growth, sources["Revenue growth"], w = growth_default(company.revenue, TERMINAL_GROWTH, n_years)
    warnings += w
    gross, operating, margin_sources = margin_defaults(hist_ops.gross_margin, hist_ops.operating_margin, n_years)
    sources |= margin_sources
    tax_rate, sources["Tax rate"], w = tax_default(hist_ops.tax_rate, hist_ops.ebit)
    warnings += w

    opex = h.rd[-1] + h.sga[-1]
    rd_share = min(max(h.rd[-1] / opex, 0.0), 1.0) if opex > 0 else 0.0
    sources["R&D % of OpEx"] = f"last year's share {_pct(rd_share)} (display split only)"

    def pct_of_revenue(label: str, history: Sequence[float]) -> tuple[float, ...]:
        level = _mean_last(history, CASH_FLOW_AVERAGE_YEARS)
        sources[label] = f"{CASH_FLOW_AVERAGE_YEARS}-year average {_pct(level)} of revenue, flat"
        return (level,) * n_years

    da = pct_of_revenue("D&A", hist_cf.da_pct)
    sbc = pct_of_revenue("SBC", hist_cf.sbc_pct)
    capex_start = _mean_last(hist_cf.capex_pct, CASH_FLOW_AVERAGE_YEARS)
    capex = linear_fade(capex_start, da[-1], n_years)
    sources["Capex"] = (
        f"{CASH_FLOW_AVERAGE_YEARS}-year average {_pct(capex_start)} of revenue, fading linearly "
        f"to D&A {_pct(da[-1])} by year {n_years} (steady state: capex ≈ D&A in the terminal year)"
    )
    revenue_change = company.revenue[-1] - company.revenue[0]
    aggregate_wc = sum(hist_cf.cash_from_working_capital[1:]) / revenue_change if revenue_change else None
    sources["Working capital"] = (
        f"{DEFAULT_WC_PCT:.0%} of the change in revenue (historical ratios too volatile to project"
        + (f"; aggregate over the window: {_pct(aggregate_wc)}" if aggregate_wc is not None else "")
        + ")"
    )

    beta, sources["Beta"] = beta_default(company.raw_beta)
    cost_of_debt, sources["Pre-tax cost of debt"], w = cost_of_debt_default(
        company.interest_expense, company.average_debt, company.risk_free_rate, company.debt
    )
    warnings += w
    equity_value = company.price * company.diluted_shares
    sources["Market cap"] = (
        f"price ${company.price:,.2f} × diluted shares {company.diluted_shares:,.1f}m "
        "(the same share count as the bridge)"
    )
    sources["Equity risk premium"] = f"{_pct(EQUITY_RISK_PREMIUM)} (Damodaran, as in the Apple template)"
    sources["Terminal growth"] = f"{_pct(TERMINAL_GROWTH)} (live-ticker default)"
    valuation_date, sources["Valuation date"], w = valuation_date_default(company.last_fiscal_year_end, today)
    warnings += w

    inputs = ModelInputs(
        segments=(Segment(SEGMENT_NAME, company.revenue, growth),),
        operating=OperatingAssumptions(
            gross_margin=gross,
            operating_margin=operating,
            rd_share_of_opex=(rd_share,) * n_years,
            tax_rate=(tax_rate,) * n_years,
        ),
        cash_flow=CashFlowAssumptions(
            da_pct_of_revenue=da,
            sbc_pct_of_revenue=sbc,
            wc_pct_of_revenue_change=(DEFAULT_WC_PCT,) * n_years,
            capex_pct_of_revenue=capex,
        ),
        historicals=h,
        wacc_inputs=WaccInputs(
            risk_free_rate=company.risk_free_rate,
            equity_risk_premium=EQUITY_RISK_PREMIUM,
            beta=beta,
            pre_tax_cost_of_debt=cost_of_debt,
            tax_rate=tax_rate,
            equity_value=equity_value,
            debt_value=company.debt,
        ),
        bridge=EquityBridgeInputs(
            cash=company.cash,
            debt=company.debt,
            diluted_shares=company.diluted_shares,
            current_price=company.price,
        ),
        terminal_growth=TERMINAL_GROWTH,
        last_fiscal_year_end=company.last_fiscal_year_end,
        valuation_date=valuation_date,
    )
    return Defaults(inputs=inputs, sources=sources, warnings=tuple(warnings))
