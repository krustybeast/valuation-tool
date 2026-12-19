"""DCF valuation: discounting, terminal value, EV → equity bridge, implied price.

methodology.md §11 (PV of UFCF), §12 (Terminal Value), §13 (Conclusion).

Timing (deviation #6: explicit valuation date, stub period)
    FY1 end        = last fiscal year end + 1 year
    stub           = days(valuation date → FY1 end) / days(last FY end → FY1 end)
    UFCF in period = UFCF_1 × stub for year 1 (the part of FY1 not yet elapsed); full UFCF_t after
    End-of-year    period_t = stub + (t − 1)
    Mid-year       period_1 = stub / 2;  period_t = stub + (t − 1) − 0.5 for t ≥ 2
    valuation date = last FY end  ⇒  stub = 1, periods 1…N (or 0.5…N−0.5): the template exactly.
    Cash and debt are assumed to be as of the valuation date.

Present value
    PV_t     = UFCF in period_t / (1 + WACC)^period_t
    TV       = UFCF_N × (1 + g) / (WACC − g)          Gordon growth, full-year UFCF_N
    PV of TV = TV / (1 + WACC)^tv_period
      end-of-year: tv_period = end of year N (stub + N − 1; = N in the template)
      mid-year:    tv_period = the final year's mid-year period (= N − 0.5 with no stub).
                   The perpetuity's cash flows also arrive mid-year, so the Gordon TV
                   moves half a year earlier too. An exit-multiple TV (not built yet)
                   would stay at end of year N: it prices the business at a point in time.

Outputs
    EV            = Σ PV_t + PV of TV;   TV % of EV = PV of TV / EV
    EBITDA_N      = EBIT_N + D&A_N  (computed once, here)
    Implied EV/EBITDA = TV / EBITDA_N  (trailing year-N EBITDA, as in the template)
    Equity        = EV + Cash − Debt
    Implied price = Equity / diluted shares
    Upside        = implied price / current price − 1   (deviation #2; template reverses it)

Units: $M; shares in millions; $ per share. Rates are decimals.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

# Template default: end-of-year discounting (methodology.md §11).
DEFAULT_MID_YEAR_CONVENTION = False
# Mid-year convention: cash flows arrive half-way through each year.
MID_YEAR_OFFSET = 0.5


def fiscal_year_end_after(d: date) -> date:
    """The fiscal year end one year after `d`: same calendar date (29 Feb → 28 Feb).

    Used for FY1 end (the first projected year end). Public so the UI can bound the
    valuation-date picker without doing date maths itself.
    """
    try:
        return d.replace(year=d.year + 1)
    except ValueError:
        return d.replace(year=d.year + 1, day=28)


@dataclass(frozen=True)
class DcfAssumptions:
    wacc: float
    terminal_growth: float
    last_fiscal_year_end: date  # end of the last historical year (Apple FY25: 2025-09-27)
    valuation_date: date | None = None  # None → last_fiscal_year_end (no stub; template)
    mid_year_convention: bool = DEFAULT_MID_YEAR_CONVENTION

    def __post_init__(self) -> None:
        object.__setattr__(self, "wacc", float(self.wacc))
        object.__setattr__(self, "terminal_growth", float(self.terminal_growth))
        if self.valuation_date is None:
            object.__setattr__(self, "valuation_date", self.last_fiscal_year_end)

        if not (math.isfinite(self.wacc) and math.isfinite(self.terminal_growth)):
            raise ValueError("WACC and terminal growth must be finite numbers")
        if self.wacc <= 0:
            raise ValueError(f"WACC must be > 0, got {self.wacc:.4%}")
        if self.terminal_growth <= -1:
            raise ValueError("Terminal growth must be > −100%")
        if self.wacc <= self.terminal_growth:
            raise ValueError(
                f"WACC ({self.wacc:.4%}) must be greater than terminal growth "
                f"({self.terminal_growth:.4%}); Gordon growth TV is undefined otherwise"
            )
        fy1_end = fiscal_year_end_after(self.last_fiscal_year_end)
        if not self.last_fiscal_year_end <= self.valuation_date < fy1_end:
            raise ValueError(
                f"Valuation date {self.valuation_date} must be on or after the last fiscal "
                f"year end {self.last_fiscal_year_end} and before the first projected year "
                f"end {fy1_end}"
            )

    @property
    def stub_fraction(self) -> float:
        """Fraction of projection year 1 remaining after the valuation date (1.0 = none elapsed)."""
        fy1_end = fiscal_year_end_after(self.last_fiscal_year_end)
        return (fy1_end - self.valuation_date).days / (fy1_end - self.last_fiscal_year_end).days


@dataclass(frozen=True)
class EquityBridgeInputs:
    cash: float  # $M, as of the valuation date
    debt: float  # $M, total debt, as of the valuation date
    diluted_shares: float  # millions
    current_price: float  # $ per share

    def __post_init__(self) -> None:
        for name in ("cash", "debt", "diluted_shares", "current_price"):
            value = float(getattr(self, name))
            if not math.isfinite(value):
                raise ValueError(f"{name} must be a finite number")
            object.__setattr__(self, name, value)
        if self.cash < 0:
            raise ValueError("Cash must be >= 0")
        if self.debt < 0:
            raise ValueError("Debt must be >= 0 (entered as a positive amount)")
        if self.diluted_shares <= 0:
            raise ValueError("Diluted shares must be > 0")
        if self.current_price <= 0:
            raise ValueError("Current price must be > 0")


def equity_value_from_ev(enterprise_value: float, bridge: EquityBridgeInputs) -> float:
    """EV → equity: Equity = EV + Cash − Debt (methodology.md §13).

    The one place this bridge is calculated: the DCF and trading comps both call it.
    """
    return float(enterprise_value) + bridge.cash - bridge.debt


def price_per_share(equity_value: float, bridge: EquityBridgeInputs) -> float:
    """Implied price = Equity / diluted shares."""
    return float(equity_value) / bridge.diluted_shares


def market_capitalisation(bridge: EquityBridgeInputs) -> float:
    """Market value of equity = current price × diluted shares ($M)."""
    return bridge.current_price * bridge.diluted_shares


def enterprise_value_from_market(bridge: EquityBridgeInputs) -> float:
    """Market EV = market cap + Debt − Cash: the bridge run backwards, so a comps
    multiple built on it and applied through equity_value_from_ev round-trips exactly."""
    return market_capitalisation(bridge) + bridge.debt - bridge.cash


def upside(implied_price: float, bridge: EquityBridgeInputs) -> float:
    """implied / current − 1 (deviation #2; negative = stock looks overvalued)."""
    return implied_price / bridge.current_price - 1


@dataclass(frozen=True)
class DcfResult:
    stub_fraction: float
    discount_periods: tuple[float, ...]
    discount_factors: tuple[float, ...]
    ufcf_in_period: tuple[float, ...]  # year 1 × stub fraction
    pv_ufcf: tuple[float, ...]
    sum_pv_ufcf: float
    terminal_value: float
    terminal_discount_period: float
    pv_terminal_value: float
    enterprise_value: float
    tv_pct_of_ev: float
    terminal_ebitda: float
    implied_ev_ebitda: float | None  # None if terminal EBITDA <= 0
    equity_value: float
    implied_price: float
    upside: float  # implied / current − 1; negative = stock looks overvalued


def discount_periods(n_years: int, stub: float, mid_year: bool) -> tuple[float, ...]:
    """Discount exponent for each projection year (see module docstring)."""
    ends = [stub + t for t in range(n_years)]  # end of each year, in years from valuation date
    if not mid_year:
        return tuple(ends)
    starts = [0.0] + ends[:-1]
    return tuple((s + e) / 2 for s, e in zip(starts, ends))


def run_dcf(
    ufcf: Sequence[float],
    final_year_ebit: float,
    final_year_da: float,
    assumptions: DcfAssumptions,
    bridge: EquityBridgeInputs,
) -> DcfResult:
    """Value the company from projected UFCF (full fiscal years, oldest first)."""
    flows = tuple(float(x) for x in ufcf)
    if not flows:
        raise ValueError("UFCF must have at least one projection year")
    if any(not math.isfinite(x) for x in (*flows, final_year_ebit, final_year_da)):
        raise ValueError("UFCF, final-year EBIT and D&A must be finite numbers")

    a = assumptions
    stub = a.stub_fraction
    periods = discount_periods(len(flows), stub, a.mid_year_convention)
    factors = tuple(1 / (1 + a.wacc) ** p for p in periods)
    in_period = (flows[0] * stub,) + flows[1:]
    pv = tuple(f * d for f, d in zip(in_period, factors))
    sum_pv = sum(pv)

    terminal_value = flows[-1] * (1 + a.terminal_growth) / (a.wacc - a.terminal_growth)
    # Gordon TV sits at the final cash flow's period: end of year N, or N − 0.5 under mid-year.
    tv_period = periods[-1]
    pv_tv = terminal_value / (1 + a.wacc) ** tv_period
    ev = sum_pv + pv_tv

    ebitda = float(final_year_ebit) + float(final_year_da)
    equity = equity_value_from_ev(ev, bridge)
    price = price_per_share(equity, bridge)

    return DcfResult(
        stub_fraction=stub,
        discount_periods=periods,
        discount_factors=factors,
        ufcf_in_period=in_period,
        pv_ufcf=pv,
        sum_pv_ufcf=sum_pv,
        terminal_value=terminal_value,
        terminal_discount_period=tv_period,
        pv_terminal_value=pv_tv,
        enterprise_value=ev,
        tv_pct_of_ev=pv_tv / ev,
        terminal_ebitda=ebitda,
        implied_ev_ebitda=terminal_value / ebitda if ebitda > 0 else None,
        equity_value=equity,
        implied_price=price,
        upside=upside(price, bridge),
    )
