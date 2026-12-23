"""Full model: one call from inputs to valuation.

Chains the engine modules in model order, calling each one exactly once:

    historical_revenue  → project_revenue          (revenue.py)
    historical_operating → project_operating       (operating.py)
    historical_cash_flow → project_cash_flow       (cash_flow.py)
    calculate_wacc                                 (wacc.py)
    run_dcf                                        (dcf.py)
    build_sensitivity                              (sensitivity.py)

This module does **no valuation maths of its own**. It exists so the chain lives in
one place: the UI calls run_model() instead of wiring the modules together itself
(each quantity is calculated once: the template's biggest integrity flaw was
computing the same figure in two places).

Two wiring decisions, both from methodology.md:
- **Template mode** (§10): `wacc_override` replaces the computed WACC in the DCF
  and the sensitivity grid. The correct-CAPM WACC build is still calculated and
  returned, so the template's 9.1739% never enters wacc.py.
- **One debt figure** (§10, §13): the same total debt drives the WACC weight and the
  equity bridge. ModelInputs rejects inputs where the two differ.

Year-1 UFCF growth uses the last historical UFCF as its base, so it isn't blank
(Apple: 99,177 → 139,321, +40.5%, the §9 interview flag).

Units: $M; shares in millions; $ per share. Rates are decimals.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from engine.cash_flow import (
    DEFAULT_INCLUDE_SBC_ADDBACK,
    CashFlowAssumptions,
    CashFlowProjection,
    HistoricalCashFlow,
    historical_cash_flow,
    project_cash_flow,
)
from engine.dcf import (
    DEFAULT_MID_YEAR_CONVENTION,
    DcfAssumptions,
    DcfResult,
    EquityBridgeInputs,
    run_dcf,
)
from engine.operating import (
    HistoricalOperating,
    OperatingAssumptions,
    OperatingProjection,
    historical_operating,
    project_operating,
)
from engine.revenue import (
    HistoricalRevenue,
    RevenueProjection,
    Segment,
    historical_revenue,
    project_revenue,
)
from engine.sensitivity import (
    DEFAULT_GROWTH_STEP,
    DEFAULT_GROWTH_STEPS_EACH_SIDE,
    DEFAULT_WACC_STEP,
    DEFAULT_WACC_STEPS_EACH_SIDE,
    SensitivityGrid,
    build_sensitivity,
)
from engine.wacc import WaccInputs, WaccResult, calculate_wacc


def _floats(values: Sequence[float]) -> tuple[float, ...]:
    return tuple(float(x) for x in values)


@dataclass(frozen=True)
class HistoricalInputs:
    """Reported figures for the historical years, oldest first ($M).

    Segment revenue history lives in each Segment. D&A, SBC and capex are positive
    amounts. Working capital components use cash flow statement signs
    (negative = cash outflow), as reported. Lengths are checked by the
    historical_* functions, which know the revenue series.
    """

    cogs: tuple[float, ...]
    rd: tuple[float, ...]
    sga: tuple[float, ...]
    taxes: tuple[float, ...]
    da: tuple[float, ...]
    sbc: tuple[float, ...]
    capex: tuple[float, ...]
    working_capital_components: Mapping[str, tuple[float, ...]]

    def __post_init__(self) -> None:
        for name in ("cogs", "rd", "sga", "taxes", "da", "sbc", "capex"):
            object.__setattr__(self, name, _floats(getattr(self, name)))
        object.__setattr__(
            self,
            "working_capital_components",
            {k: _floats(v) for k, v in self.working_capital_components.items()},
        )


@dataclass(frozen=True)
class ModelInputs:
    segments: tuple[Segment, ...]
    operating: OperatingAssumptions
    cash_flow: CashFlowAssumptions
    historicals: HistoricalInputs
    wacc_inputs: WaccInputs
    bridge: EquityBridgeInputs
    terminal_growth: float
    last_fiscal_year_end: date
    valuation_date: date | None = None  # None → last fiscal year end (no stub; template)
    mid_year_convention: bool = DEFAULT_MID_YEAR_CONVENTION
    include_sbc_addback: bool = DEFAULT_INCLUDE_SBC_ADDBACK
    wacc_override: float | None = None  # template mode: e.g. the template's 9.1739%
    wacc_step: float = DEFAULT_WACC_STEP
    wacc_steps_each_side: int = DEFAULT_WACC_STEPS_EACH_SIDE
    growth_step: float = DEFAULT_GROWTH_STEP
    growth_steps_each_side: int = DEFAULT_GROWTH_STEPS_EACH_SIDE

    def __post_init__(self) -> None:
        object.__setattr__(self, "segments", tuple(self.segments))
        if self.wacc_inputs.debt_value != self.bridge.debt:
            raise ValueError(
                f"Debt for the WACC weights ({self.wacc_inputs.debt_value:,.0f}) must equal "
                f"debt in the equity bridge ({self.bridge.debt:,.0f}): one debt figure drives both"
            )


@dataclass(frozen=True)
class ModelResult:
    historical_revenue: HistoricalRevenue
    revenue: RevenueProjection
    historical_operating: HistoricalOperating
    operating: OperatingProjection
    historical_cash_flow: HistoricalCashFlow
    cash_flow: CashFlowProjection
    wacc: WaccResult  # correct-CAPM build, always calculated
    wacc_used: float  # wacc.wacc, or the override in template mode
    wacc_overridden: bool
    dcf_assumptions: DcfAssumptions
    dcf: DcfResult
    sensitivity: SensitivityGrid


def run_model(inputs: ModelInputs) -> ModelResult:
    """Run the whole chain once. Raises ValueError (from the engine) on invalid inputs."""
    i = inputs
    h = i.historicals

    hist_rev = historical_revenue(i.segments)
    rev = project_revenue(i.segments)

    hist_ops = historical_operating(hist_rev.totals, h.cogs, h.rd, h.sga, h.taxes)
    ops = project_operating(rev.totals, i.operating)

    hist_cf = historical_cash_flow(
        hist_rev.totals,
        hist_ops.nopat,
        h.da,
        h.sbc,
        h.working_capital_components,
        h.capex,
        include_sbc_addback=i.include_sbc_addback,
    )
    cf = project_cash_flow(
        rev.totals,
        rev.base_year_total,
        ops.nopat,
        i.cash_flow,
        base_year_ufcf=hist_cf.ufcf[-1],
        include_sbc_addback=i.include_sbc_addback,
    )

    wacc = calculate_wacc(i.wacc_inputs)
    wacc_used = wacc.wacc if i.wacc_override is None else float(i.wacc_override)

    dcf_assumptions = DcfAssumptions(
        wacc=wacc_used,
        terminal_growth=i.terminal_growth,
        last_fiscal_year_end=i.last_fiscal_year_end,
        valuation_date=i.valuation_date,
        mid_year_convention=i.mid_year_convention,
    )
    final_ebit, final_da = ops.ebit[-1], cf.da[-1]
    dcf = run_dcf(cf.ufcf, final_ebit, final_da, dcf_assumptions, i.bridge)
    sensitivity = build_sensitivity(
        cf.ufcf,
        final_ebit,
        final_da,
        dcf_assumptions,
        i.bridge,
        wacc_step=i.wacc_step,
        wacc_steps_each_side=i.wacc_steps_each_side,
        growth_step=i.growth_step,
        growth_steps_each_side=i.growth_steps_each_side,
    )

    return ModelResult(
        historical_revenue=hist_rev,
        revenue=rev,
        historical_operating=hist_ops,
        operating=ops,
        historical_cash_flow=hist_cf,
        cash_flow=cf,
        wacc=wacc,
        wacc_used=wacc_used,
        wacc_overridden=i.wacc_override is not None,
        dcf_assumptions=dcf_assumptions,
        dcf=dcf,
        sensitivity=sensitivity,
    )
