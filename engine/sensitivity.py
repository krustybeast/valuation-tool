"""Sensitivity grid: implied share price across WACC × terminal growth.

methodology.md §14 (Sensitivity), deviation #5.

The template's grid was pasted as values and had gone stale (+0.7% off the live
model). Here every cell is recalculated live by calling dcf.run_dcf with the base
assumptions, changing only WACC and terminal growth. Everything else (UFCF,
terminal EBIT and D&A, valuation date / stub, mid-year toggle, equity bridge) is
held fixed. This module does no valuation maths of its own.

Axes are centred on the base case: axis_k = base + k × step, k = −n … +n.
Because k = 0 gives exactly the base value, the centre cell is the same run_dcf
call as the headline and matches the headline implied price exactly.

Defaults: WACC ±4 steps of 0.5% (9 rows; 6.76%–10.76% for Apple's 8.76%), terminal
growth ±4 steps of 0.25% (9 columns; 2.0%–4.0% around 3%). The steps are parameters
so the UI can change them.

A cell where the DCF is undefined (WACC ≤ g, WACC ≤ 0, g ≤ −100%) is None, so one
bad corner doesn't break the table. An invalid base case still raises, because the
base DcfAssumptions can't be constructed.

Units: $ per share for prices. Rates are decimals.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

from engine.dcf import DcfAssumptions, EquityBridgeInputs, run_dcf

# WACC rows: 0.5% steps, as in the template's grid (§14).
DEFAULT_WACC_STEP = 0.005
# 4 steps each side → 9 rows, a 4pp span like the template's 7.0%–11.0%.
DEFAULT_WACC_STEPS_EACH_SIDE = 4
# Terminal growth columns: 0.25% steps (finer than the template's 0.5%; g is the
# more sensitive input near the base case).
DEFAULT_GROWTH_STEP = 0.0025
# 4 steps each side → 9 columns, 2.0%–4.0% around a 3% base.
DEFAULT_GROWTH_STEPS_EACH_SIDE = 4


@dataclass(frozen=True)
class SensitivityGrid:
    wacc_values: tuple[float, ...]  # rows
    growth_values: tuple[float, ...]  # columns
    implied_prices: tuple[tuple[float | None, ...], ...]  # [row][col]; None = DCF undefined
    upsides: tuple[tuple[float | None, ...], ...]  # implied / current − 1, from run_dcf
    base_row: int | None  # index of the base WACC in wacc_values; None if not on the axis
    base_col: int | None  # index of the base terminal growth in growth_values


def centred_axis(base: float, step: float, steps_each_side: int) -> tuple[float, ...]:
    """Ascending axis base + k × step for k = −n … +n. The centre is exactly `base`."""
    if not (math.isfinite(base) and math.isfinite(step)):
        raise ValueError("Axis base and step must be finite numbers")
    if step <= 0:
        raise ValueError(f"Axis step must be > 0, got {step}")
    if isinstance(steps_each_side, bool) or not isinstance(steps_each_side, int):
        raise ValueError("Steps each side must be an integer")
    if steps_each_side < 0:
        raise ValueError("Steps each side must be >= 0")
    n = steps_each_side
    return tuple(base + k * step for k in range(-n, n + 1))


def _validate_axis(name: str, values: Sequence[float]) -> tuple[float, ...]:
    axis = tuple(float(v) for v in values)
    if not axis:
        raise ValueError(f"{name} axis must have at least one value")
    if any(not math.isfinite(v) for v in axis):
        raise ValueError(f"{name} axis values must be finite numbers")
    if len(set(axis)) != len(axis):
        raise ValueError(f"{name} axis has duplicate values")
    return axis


def _index_of(axis: tuple[float, ...], value: float) -> int | None:
    return axis.index(value) if value in axis else None


def build_sensitivity(
    ufcf: Sequence[float],
    final_year_ebit: float,
    final_year_da: float,
    base: DcfAssumptions,
    bridge: EquityBridgeInputs,
    wacc_values: Sequence[float] | None = None,
    growth_values: Sequence[float] | None = None,
    wacc_step: float = DEFAULT_WACC_STEP,
    wacc_steps_each_side: int = DEFAULT_WACC_STEPS_EACH_SIDE,
    growth_step: float = DEFAULT_GROWTH_STEP,
    growth_steps_each_side: int = DEFAULT_GROWTH_STEPS_EACH_SIDE,
) -> SensitivityGrid:
    """Implied price for every (WACC, g) pair, each from its own run_dcf call.

    Axes default to centred on the base case (steps as given). Explicit axes are used
    as passed, in the order passed; the base case may then be off the grid.
    """
    if wacc_values is None:
        wacc_values = centred_axis(base.wacc, wacc_step, wacc_steps_each_side)
    if growth_values is None:
        growth_values = centred_axis(base.terminal_growth, growth_step, growth_steps_each_side)
    waccs = _validate_axis("WACC", wacc_values)
    growths = _validate_axis("Terminal growth", growth_values)

    prices: list[tuple[float | None, ...]] = []
    upsides: list[tuple[float | None, ...]] = []
    for w in waccs:
        row_prices: list[float | None] = []
        row_upsides: list[float | None] = []
        for g in growths:
            try:
                # DcfAssumptions owns the validity rules (WACC > g etc.); reuse them.
                cell = replace(base, wacc=w, terminal_growth=g)
            except ValueError:
                row_prices.append(None)
                row_upsides.append(None)
                continue
            result = run_dcf(ufcf, final_year_ebit, final_year_da, cell, bridge)
            row_prices.append(result.implied_price)
            row_upsides.append(result.upside)
        prices.append(tuple(row_prices))
        upsides.append(tuple(row_upsides))

    return SensitivityGrid(
        wacc_values=waccs,
        growth_values=growths,
        implied_prices=tuple(prices),
        upsides=tuple(upsides),
        base_row=_index_of(waccs, base.wacc),
        base_col=_index_of(growths, base.terminal_growth),
    )
