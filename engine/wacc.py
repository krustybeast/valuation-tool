"""Weighted average cost of capital.

methodology.md §10 (WACC).

    Cost of equity (CAPM)   Ke = Rf + β × ERP
    After-tax cost of debt     = Kd × (1 − t)
    Weights                 %E = E / (E + D),   %D = D / (E + D)
    WACC                       = Ke × %E + Kd × (1 − t) × %D

Deviation #1: the template computes Ke = (Rf + ERP) × β, which wrongly
multiplies the risk-free rate by beta (9.30% vs 8.87% for Apple). Only correct
CAPM is implemented here. "Template mode" is reproduced in dcf.py by passing the
template's WACC (9.1739%) directly, so the wrong formula never enters the engine.

Weights are calculated from market values (market equity, book debt, the
standard banker approach), not typed in as percentages, so they stay consistent
with the market cap and debt inputs. The template typed rounded weights
(97.7% / 2.3%); with Apple's $3.88T / $90,510M the unrounded weights give
WACC 8.7597% instead of the template-weight 8.7587%.

The tax rate here is its own input (the template's single 16%), not the
projection's year-by-year tax row: one constant WACC needs one rate. The UI may
default it to the first projected year's rate.

No preferred equity or minority interest (Apple has none). The WACC > terminal
growth check lives in dcf.py, which knows g.

Units: $M for values. Rates are decimals (0.0425 = 4.25%).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, fields


@dataclass(frozen=True)
class WaccInputs:
    risk_free_rate: float  # 10-year US Treasury yield
    equity_risk_premium: float
    beta: float  # levered
    pre_tax_cost_of_debt: float
    tax_rate: float  # rate for the debt tax shield
    equity_value: float  # market capitalisation, $M
    debt_value: float  # total debt, $M

    def __post_init__(self) -> None:
        for f in fields(self):
            value = float(getattr(self, f.name))
            if not math.isfinite(value):
                raise ValueError(f"{f.name} must be a finite number, got {value}")
            object.__setattr__(self, f.name, value)

        if self.risk_free_rate < 0:
            raise ValueError("Risk-free rate must be >= 0")
        if self.equity_risk_premium <= 0:
            raise ValueError("Equity risk premium must be > 0")
        # A negative beta is possible in theory but almost always a data error here.
        if self.beta <= 0:
            raise ValueError("Beta must be > 0")
        if self.pre_tax_cost_of_debt < 0:
            raise ValueError("Pre-tax cost of debt must be >= 0")
        if not 0 <= self.tax_rate < 1:
            raise ValueError("Tax rate must be >= 0% and < 100%")
        if self.equity_value <= 0:
            raise ValueError("Equity value (market cap) must be > 0")
        if self.debt_value < 0:
            raise ValueError("Debt value must be >= 0")


@dataclass(frozen=True)
class WaccResult:
    cost_of_equity: float
    after_tax_cost_of_debt: float
    equity_weight: float
    debt_weight: float
    wacc: float


def calculate_wacc(inputs: WaccInputs) -> WaccResult:
    """WACC with correct CAPM and market-value weights."""
    i = inputs
    cost_of_equity = i.risk_free_rate + i.beta * i.equity_risk_premium
    after_tax_cost_of_debt = i.pre_tax_cost_of_debt * (1 - i.tax_rate)
    total = i.equity_value + i.debt_value
    equity_weight = i.equity_value / total
    debt_weight = i.debt_value / total
    wacc = cost_of_equity * equity_weight + after_tax_cost_of_debt * debt_weight
    return WaccResult(
        cost_of_equity=cost_of_equity,
        after_tax_cost_of_debt=after_tax_cost_of_debt,
        equity_weight=equity_weight,
        debt_weight=debt_weight,
        wacc=wacc,
    )
