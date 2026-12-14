"""Cash flow build: D&A, SBC, working capital, capex → unlevered free cash flow.

methodology.md §6 (D&A and SBC), §7 (Working Capital), §8 (CapEx), §9 (UFCF).

    D&A_t                       = D&A %_t × Revenue_t
    SBC_t                       = SBC %_t × Revenue_t
    ΔRevenue_t                  = Revenue_t − Revenue_(t−1)        year 1 uses the linked base year
    cash_from_working_capital_t = WC %_t × ΔRevenue_t             + = cash INFLOW
    Capex_t                     = Capex %_t × Revenue_t           stored positive, subtracted
    UFCF_t = NOPAT_t + D&A_t + SBC_t + cash_from_working_capital_t − Capex_t

⚠️ Working-capital sign rule (methodology.md §9): the WC line is stored as its
**cash impact** (cash flow statement sign: positive = inflow) and is always
**added**. It is never called `delta_nwc`, because the textbook ΔNWC has the
opposite sign (positive = investment, subtracted). With Apple's +8%, revenue
growth *releases* cash; a negative WC % makes growth *consume* cash.

SBC add-back: the template adds SBC back (treats it as non-cash). That's
debatable, since SBC dilutes shareholders, so `include_sbc_addback=False` treats SBC
as a cash cost instead (drops the term from UFCF). Default True = template.

No scenarios on these lines (single case, as on the template's Assumptions tab).
D&A, SBC and capex are % of **total** revenue; WC is % of the **change** in revenue.

Units: $M. Rates are decimals (0.028 = 2.8%).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

# Template default (methodology.md §9): SBC is added back as a non-cash charge.
DEFAULT_INCLUDE_SBC_ADDBACK = True


def _floats(values: Sequence[float]) -> tuple[float, ...]:
    return tuple(float(x) for x in values)


def _growth(values: Sequence[float], prior: float | None) -> tuple[float | None, ...]:
    """Year-over-year growth. None where there is no prior year or the prior is 0."""
    priors = (prior,) + tuple(values[:-1])
    return tuple(None if p is None or p == 0 else v / p - 1 for p, v in zip(priors, values))


def _ufcf(
    nopat: Sequence[float],
    da: Sequence[float],
    sbc: Sequence[float],
    cash_from_working_capital: Sequence[float],
    capex: Sequence[float],
    include_sbc_addback: bool,
) -> tuple[float, ...]:
    """§9: UFCF = NOPAT + D&A + SBC + cash_from_working_capital − Capex (one place only)."""
    sbc_term = sbc if include_sbc_addback else (0.0,) * len(sbc)
    return tuple(
        n + d + s + w - c
        for n, d, s, w, c in zip(nopat, da, sbc_term, cash_from_working_capital, capex)
    )


@dataclass(frozen=True)
class CashFlowAssumptions:
    da_pct_of_revenue: tuple[float, ...]
    sbc_pct_of_revenue: tuple[float, ...]
    wc_pct_of_revenue_change: tuple[float, ...]  # cash impact: + = inflow as revenue grows
    capex_pct_of_revenue: tuple[float, ...]

    def __post_init__(self) -> None:
        rows = {
            "D&A %": "da_pct_of_revenue",
            "SBC %": "sbc_pct_of_revenue",
            "WC %": "wc_pct_of_revenue_change",
            "Capex %": "capex_pct_of_revenue",
        }
        for attr in rows.values():
            object.__setattr__(self, attr, _floats(getattr(self, attr)))

        lengths = {label: len(getattr(self, attr)) for label, attr in rows.items()}
        if len(set(lengths.values())) != 1:
            raise ValueError(f"Cash flow assumption rows must have the same number of years, got {lengths}")
        if lengths["D&A %"] == 0:
            raise ValueError("Cash flow assumption rows must not be empty")

        for label, attr in rows.items():
            if any(not math.isfinite(x) for x in getattr(self, attr)):
                raise ValueError(f"{label} must be finite numbers")
        # WC % may be negative (growth consumes cash: the conservative case in §9).
        # The other three are % of revenue and must be >= 0. A negative capex %
        # usually means it was entered with cash-flow-statement signs.
        for label in ("D&A %", "SBC %", "Capex %"):
            if any(x < 0 for x in getattr(self, rows[label])):
                raise ValueError(f"{label} of revenue must be >= 0")

    def __len__(self) -> int:
        return len(self.da_pct_of_revenue)


@dataclass(frozen=True)
class CashFlowProjection:
    da: tuple[float, ...]
    sbc: tuple[float, ...]
    revenue_change: tuple[float, ...]
    cash_from_working_capital: tuple[float, ...]  # + = inflow; ADDED in UFCF
    capex: tuple[float, ...]  # positive; SUBTRACTED in UFCF
    include_sbc_addback: bool
    ufcf: tuple[float, ...]
    ufcf_growth: tuple[float | None, ...]  # year 1 None unless base_year_ufcf given


@dataclass(frozen=True)
class HistoricalCashFlow:
    da_pct: tuple[float, ...]
    sbc_pct: tuple[float, ...]
    capex_pct: tuple[float, ...]
    cash_from_working_capital: tuple[float, ...]  # sum of components, CFS signs
    wc_pct_of_revenue_change: tuple[float | None, ...]  # first year None
    ufcf: tuple[float, ...]
    ufcf_growth: tuple[float | None, ...]


def project_cash_flow(
    revenue_totals: Sequence[float],
    base_year_revenue: float,
    nopat: Sequence[float],
    assumptions: CashFlowAssumptions,
    base_year_ufcf: float | None = None,
    include_sbc_addback: bool = DEFAULT_INCLUDE_SBC_ADDBACK,
) -> CashFlowProjection:
    """Project D&A, SBC, cash from WC, capex and UFCF.

    `base_year_revenue` is the last historical total (RevenueProjection.base_year_total),
    used as Revenue_(t−1) for year 1. `nopat` comes from OperatingProjection.nopat.
    `base_year_ufcf` (last historical UFCF) is only used for year-1 UFCF growth.
    """
    revenue = _floats(revenue_totals)
    nopat_ = _floats(nopat)
    n = len(assumptions)
    if len(revenue) != n:
        raise ValueError(f"Revenue has {len(revenue)} years but cash flow assumptions have {n}")
    if len(nopat_) != n:
        raise ValueError(f"NOPAT has {len(nopat_)} years but cash flow assumptions have {n}")
    if any(r <= 0 for r in revenue):
        raise ValueError("Projected revenue must be > 0 in every year")
    if base_year_revenue <= 0:
        raise ValueError("Base-year revenue must be > 0")

    a = assumptions
    da = tuple(p * r for p, r in zip(a.da_pct_of_revenue, revenue))
    sbc = tuple(p * r for p, r in zip(a.sbc_pct_of_revenue, revenue))
    prior = (float(base_year_revenue),) + revenue[:-1]
    revenue_change = tuple(r - p for r, p in zip(revenue, prior))
    cash_from_wc = tuple(p * d for p, d in zip(a.wc_pct_of_revenue_change, revenue_change))
    capex = tuple(p * r for p, r in zip(a.capex_pct_of_revenue, revenue))
    ufcf = _ufcf(nopat_, da, sbc, cash_from_wc, capex, include_sbc_addback)

    return CashFlowProjection(
        da=da,
        sbc=sbc,
        revenue_change=revenue_change,
        cash_from_working_capital=cash_from_wc,
        capex=capex,
        include_sbc_addback=include_sbc_addback,
        ufcf=ufcf,
        ufcf_growth=_growth(ufcf, base_year_ufcf),
    )


def historical_cash_flow(
    revenue_totals: Sequence[float],
    nopat: Sequence[float],
    da: Sequence[float],
    sbc: Sequence[float],
    working_capital_components: Mapping[str, Sequence[float]],
    capex: Sequence[float],
    include_sbc_addback: bool = DEFAULT_INCLUDE_SBC_ADDBACK,
) -> HistoricalCashFlow:
    """Historical % rows, cash from WC and UFCF from reported figures.

    `working_capital_components` use cash flow statement signs (negative = cash
    outflow), as reported. A single "Change in WC" component is fine.
    D&A, SBC and capex are positive amounts.
    """
    revenue, nopat_, da_, sbc_, capex_ = (
        _floats(s) for s in (revenue_totals, nopat, da, sbc, capex)
    )
    if not working_capital_components:
        raise ValueError("At least one working capital component is required")
    components = {k: _floats(v) for k, v in working_capital_components.items()}

    lengths = {len(s) for s in (revenue, nopat_, da_, sbc_, capex_, *components.values())}
    if len(lengths) != 1:
        raise ValueError(
            "Historical revenue, NOPAT, D&A, SBC, WC components and capex must have the same length"
        )
    if not revenue:
        raise ValueError("Historical series must not be empty")
    if any(r <= 0 for r in revenue):
        raise ValueError("Historical revenue must be > 0 in every year")
    for label, series in (("D&A", da_), ("SBC", sbc_), ("Capex", capex_)):
        if any(x < 0 for x in series):
            raise ValueError(f"Historical {label} must be >= 0 (enter it as a positive amount)")

    cash_from_wc = tuple(sum(year) for year in zip(*components.values()))
    wc_pct: list[float | None] = [None]  # no prior-year revenue for the first year
    for prev, cur, w in zip(revenue, revenue[1:], cash_from_wc[1:]):
        wc_pct.append(None if cur == prev else w / (cur - prev))

    ufcf = _ufcf(nopat_, da_, sbc_, cash_from_wc, capex_, include_sbc_addback)
    return HistoricalCashFlow(
        da_pct=tuple(x / r for x, r in zip(da_, revenue)),
        sbc_pct=tuple(x / r for x, r in zip(sbc_, revenue)),
        capex_pct=tuple(x / r for x, r in zip(capex_, revenue)),
        cash_from_working_capital=cash_from_wc,
        wc_pct_of_revenue_change=tuple(wc_pct),
        ufcf=ufcf,
        ufcf_growth=_growth(ufcf, None),
    )
