"""Tests for engine/sensitivity.py against methodology.md §14.

1. The centre cell equals the headline implied price exactly (corrected, template
   mode, mid-year): it is the same run_dcf call.
2. On the template's own UFCF and the template's absolute axes, cells match §14's
   recalculated values.
3. Axis construction, shape, monotonicity, invalid cells and input validation.
"""

import pytest

from engine.cash_flow import project_cash_flow
from engine.dcf import run_dcf
from engine.operating import project_operating
from engine.revenue import project_revenue
from engine.sensitivity import (
    DEFAULT_GROWTH_STEP,
    DEFAULT_WACC_STEP,
    build_sensitivity,
    centred_axis,
)
from engine.wacc import calculate_wacc
from tests.fixtures import apple_template as apple


@pytest.fixture(scope="module")
def chain():
    rev = project_revenue(apple.apple_segments())
    ops = project_operating(rev.totals, apple.apple_operating_assumptions())
    cf = project_cash_flow(rev.totals, rev.base_year_total, ops.nopat, apple.apple_cash_flow_assumptions())
    wacc = calculate_wacc(apple.apple_wacc_inputs()).wacc
    return dict(ufcf=cf.ufcf, ebit=ops.ebit[-1], da=cf.da[-1], wacc=wacc)


def _grid_and_headline(chain, wacc, **kwargs):
    base = apple.apple_dcf_assumptions(wacc, **kwargs)
    args = (chain["ufcf"], chain["ebit"], chain["da"], base, apple.apple_bridge())
    return build_sensitivity(*args), run_dcf(*args)


# --- 1. Centre cell = headline -----------------------------------------------------

@pytest.mark.parametrize(
    "label, kwargs, expected_price",
    [
        ("corrected", {}, apple.EXPECTED_IMPLIED_PRICE),
        ("template mode", {"wacc": apple.TEMPLATE_WACC}, apple.TEMPLATE_IMPLIED_PRICE),
        ("mid-year", {"mid_year_convention": True}, apple.EXPECTED_IMPLIED_PRICE_MID_YEAR),
    ],
)
def test_centre_cell_equals_headline(chain, label, kwargs, expected_price):
    wacc = kwargs.pop("wacc", chain["wacc"])
    grid, headline = _grid_and_headline(chain, wacc, **kwargs)
    assert (grid.base_row, grid.base_col) == (4, 4)
    centre = grid.implied_prices[4][4]
    assert centre == headline.implied_price  # exact: same inputs, same call
    assert grid.upsides[4][4] == headline.upside
    assert centre == pytest.approx(expected_price, abs=0.01 if label != "template mode" else 0.05)


# --- 2. §14 recalculated values on the template's axes ------------------------------

def test_template_axes_match_recalculated_values():
    base = apple.apple_dcf_assumptions(apple.TEMPLATE_WACC)
    grid = build_sensitivity(
        apple.EXPECTED_UFCF, apple.EXPECTED_EBIT[-1], apple.EXPECTED_DA[-1], base, apple.apple_bridge(),
        wacc_values=apple.TEMPLATE_SENSITIVITY_WACC,
        growth_values=apple.TEMPLATE_SENSITIVITY_GROWTH,
    )
    assert len(grid.implied_prices) == 9
    assert all(len(row) == 11 for row in grid.implied_prices)
    # The template's base (9.1739%) is not on its own WACC axis.
    assert grid.base_row is None
    assert grid.base_col == apple.TEMPLATE_SENSITIVITY_GROWTH.index(apple.TERMINAL_GROWTH)
    for (wacc, g), expected in apple.EXPECTED_SENSITIVITY_RECALCULATED.items():
        r = grid.wacc_values.index(wacc)
        c = grid.growth_values.index(g)
        assert grid.implied_prices[r][c] == pytest.approx(expected, abs=apple.SENSITIVITY_PRICE_TOLERANCE)


# --- 3. Axes, shape, behaviour, validation ------------------------------------------

def test_default_axes(chain):
    grid, _ = _grid_and_headline(chain, chain["wacc"])
    assert grid.wacc_values == pytest.approx([chain["wacc"] + k * 0.005 for k in range(-4, 5)])
    assert grid.growth_values == pytest.approx([0.02 + k * 0.0025 for k in range(9)])
    assert grid.wacc_values[4] == chain["wacc"]
    assert grid.growth_values[4] == apple.TERMINAL_GROWTH
    assert len(grid.implied_prices) == 9 and all(len(r) == 9 for r in grid.implied_prices)


def test_steps_are_parameters(chain):
    base = apple.apple_dcf_assumptions(chain["wacc"])
    grid = build_sensitivity(
        chain["ufcf"], chain["ebit"], chain["da"], base, apple.apple_bridge(),
        wacc_step=0.0025, wacc_steps_each_side=2, growth_step=0.005, growth_steps_each_side=1,
    )
    assert grid.wacc_values == pytest.approx([chain["wacc"] + k * 0.0025 for k in range(-2, 3)])
    assert grid.growth_values == pytest.approx([0.025, 0.03, 0.035])
    assert (grid.base_row, grid.base_col) == (2, 1)


def test_price_falls_with_wacc_and_rises_with_growth(chain):
    grid, _ = _grid_and_headline(chain, chain["wacc"])
    p = grid.implied_prices
    for row in p:
        assert all(a < b for a, b in zip(row, row[1:]))  # g ascending → price up
    for col in zip(*p):
        assert all(a > b for a, b in zip(col, col[1:]))  # WACC ascending → price down


def test_upside_uses_current_price(chain):
    grid, _ = _grid_and_headline(chain, chain["wacc"])
    for prices, upsides in zip(grid.implied_prices, grid.upsides):
        for price, up in zip(prices, upsides):
            assert up == pytest.approx(price / apple.CURRENT_PRICE - 1)


def test_cells_with_wacc_not_above_growth_are_none(chain):
    base = apple.apple_dcf_assumptions(chain["wacc"])
    grid = build_sensitivity(
        chain["ufcf"], chain["ebit"], chain["da"], base, apple.apple_bridge(),
        wacc_values=(0.03, 0.04, chain["wacc"]),
        growth_values=(0.03, 0.035),
    )
    assert grid.implied_prices[0] == (None, None)  # 3% WACC: = g, then < g
    assert grid.implied_prices[1][0] is not None and grid.implied_prices[1][1] is not None
    assert grid.upsides[0] == (None, None)
    assert grid.base_row == 2 and grid.base_col == 0


def test_invalid_base_raises(chain):
    with pytest.raises(ValueError, match="greater than terminal growth"):
        apple.apple_dcf_assumptions(0.03)


def test_centred_axis():
    assert centred_axis(0.03, DEFAULT_GROWTH_STEP, 0) == (0.03,)
    axis = centred_axis(0.087597, DEFAULT_WACC_STEP, 2)
    assert axis[2] == 0.087597
    assert axis == pytest.approx((0.077597, 0.082597, 0.087597, 0.092597, 0.097597))


@pytest.mark.parametrize(
    "base, step, n, match",
    [
        (0.03, 0.0, 2, "step must be > 0"),
        (0.03, -0.005, 2, "step must be > 0"),
        (0.03, 0.005, -1, ">= 0"),
        (0.03, 0.005, 2.0, "integer"),
        (0.03, 0.005, True, "integer"),
        (float("nan"), 0.005, 2, "finite"),
    ],
)
def test_centred_axis_validation(base, step, n, match):
    with pytest.raises(ValueError, match=match):
        centred_axis(base, step, n)


@pytest.mark.parametrize(
    "wacc_values, growth_values, match",
    [
        ((), None, "at least one value"),
        ((0.08, 0.08), None, "duplicate"),
        (None, (0.02, float("inf")), "finite"),
    ],
)
def test_axis_validation(chain, wacc_values, growth_values, match):
    base = apple.apple_dcf_assumptions(chain["wacc"])
    with pytest.raises(ValueError, match=match):
        build_sensitivity(
            chain["ufcf"], chain["ebit"], chain["da"], base, apple.apple_bridge(),
            wacc_values=wacc_values, growth_values=growth_values,
        )
