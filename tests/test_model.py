"""Tests for engine/model.py: the full chain in one call, against methodology.md.

run_model only wires the modules together, so these tests check that the wiring
reproduces the headline check values and that each option reaches the right step.
Tolerances follow test_dcf.py (engine figures are given to the cent).
"""

from dataclasses import replace

import pytest

from engine.model import run_model
from tests.fixtures import apple_template as apple

MILLIONS = apple.TOLERANCE_MILLIONS
PRICE_ABS = 0.005  # engine check values are given to the cent


@pytest.fixture(scope="module")
def result():
    return run_model(apple.apple_model_inputs())


# --- Headline values -------------------------------------------------------------

def test_corrected_headline(result):
    assert result.wacc.wacc == pytest.approx(apple.EXPECTED_WACC, abs=apple.WACC_TOLERANCE)
    assert result.wacc_used == result.wacc.wacc
    assert result.wacc_overridden is False
    assert result.dcf.enterprise_value == pytest.approx(apple.EXPECTED_ENTERPRISE_VALUE, abs=MILLIONS)
    assert result.dcf.implied_price == pytest.approx(apple.EXPECTED_IMPLIED_PRICE, abs=PRICE_ABS)
    assert result.dcf.upside == pytest.approx(apple.EXPECTED_UPSIDE, abs=0.0005)


def test_template_mode():
    r = run_model(apple.apple_model_inputs(wacc_override=apple.TEMPLATE_WACC))
    assert r.wacc_used == apple.TEMPLATE_WACC
    assert r.wacc_overridden is True
    # The correct-CAPM build is still calculated and returned alongside.
    assert r.wacc.wacc == pytest.approx(apple.EXPECTED_WACC, abs=apple.WACC_TOLERANCE)
    assert r.dcf.implied_price == pytest.approx(apple.EXPECTED_IMPLIED_PRICE_TEMPLATE_MODE, abs=PRICE_ABS)


def test_mid_year():
    r = run_model(apple.apple_model_inputs(mid_year_convention=True))
    assert r.dcf.implied_price == pytest.approx(apple.EXPECTED_IMPLIED_PRICE_MID_YEAR, abs=PRICE_ABS)


@pytest.mark.parametrize(
    "overrides",
    [{}, {"wacc_override": apple.TEMPLATE_WACC}, {"mid_year_convention": True}],
    ids=["corrected", "template mode", "mid-year"],
)
def test_sensitivity_centre_equals_headline(overrides):
    r = run_model(apple.apple_model_inputs(**overrides))
    grid = r.sensitivity
    assert grid.implied_prices[grid.base_row][grid.base_col] == r.dcf.implied_price
    assert grid.wacc_values[grid.base_row] == r.wacc_used


def test_sensitivity_steps_are_passed_through():
    r = run_model(apple.apple_model_inputs(wacc_step=0.01, wacc_steps_each_side=2, growth_steps_each_side=1))
    assert len(r.sensitivity.wacc_values) == 5
    assert len(r.sensitivity.growth_values) == 3
    assert r.sensitivity.wacc_values[1] - r.sensitivity.wacc_values[0] == pytest.approx(0.01)


# --- Wiring of the intermediate steps -----------------------------------------------

def test_projection_lines(result):
    assert result.revenue.totals == pytest.approx(apple.EXPECTED_PROJECTED_TOTALS, abs=MILLIONS)
    assert result.cash_flow.ufcf == pytest.approx(apple.EXPECTED_UFCF, rel=0.0015)
    assert result.dcf.terminal_ebitda == result.operating.ebit[-1] + result.cash_flow.da[-1]


def test_historical_lines(result):
    assert result.historical_revenue.totals == pytest.approx(apple.EXPECTED_HISTORICAL_TOTALS, abs=MILLIONS)
    assert result.historical_operating.nopat == pytest.approx(apple.EXPECTED_HISTORICAL_NOPAT, abs=MILLIONS)
    assert result.historical_cash_flow.ufcf == pytest.approx(apple.EXPECTED_HISTORICAL_UFCF, abs=MILLIONS)


def test_year_one_ufcf_growth_uses_last_historical_ufcf(result):
    # Wiring, exactly: year-1 growth is measured against the last historical UFCF.
    expected = result.cash_flow.ufcf[0] / result.historical_cash_flow.ufcf[-1] - 1
    assert result.cash_flow.ufcf_growth[0] == pytest.approx(expected)
    # §9 interview flag: 99,177 → 139,321 is +40.5% on the template. The engine gets
    # 40.38%: its 2026 UFCF is ~0.07% lower (1-dp margin inputs, §3 "Testing
    # tolerance"), and on a 99,177 base that moves growth by ~0.1pp. Hence 0.2pp here.
    assert result.cash_flow.ufcf_growth[0] == pytest.approx(apple.EXPECTED_UFCF_GROWTH[0], abs=0.002)


def test_sbc_addback_off_removes_exactly_sbc(result):
    off = run_model(apple.apple_model_inputs(include_sbc_addback=False))
    for with_sbc, without, sbc in zip(result.cash_flow.ufcf, off.cash_flow.ufcf, result.cash_flow.sbc):
        assert with_sbc - without == pytest.approx(sbc)
    # Historical UFCF follows the same toggle, so year-1 growth stays like-for-like.
    assert off.historical_cash_flow.ufcf[-1] == pytest.approx(
        result.historical_cash_flow.ufcf[-1] - apple.HISTORICAL_SBC[-1]
    )
    assert off.dcf.implied_price < result.dcf.implied_price


def test_valuation_date_is_passed_through():
    from datetime import date

    r = run_model(apple.apple_model_inputs(valuation_date=date(2026, 2, 15)))
    assert r.dcf_assumptions.valuation_date == date(2026, 2, 15)
    assert r.dcf.stub_fraction < 1


# --- Validation ---------------------------------------------------------------------

def test_debt_must_match_between_wacc_and_bridge():
    bridge = replace(apple.apple_bridge(), debt=apple.TOTAL_DEBT + 1)
    with pytest.raises(ValueError, match="one debt figure"):
        apple.apple_model_inputs(bridge=bridge)


def test_invalid_terminal_growth_raises():
    with pytest.raises(ValueError, match="greater than terminal growth"):
        run_model(apple.apple_model_inputs(terminal_growth=0.09))


def test_invalid_override_raises():
    with pytest.raises(ValueError, match="greater than terminal growth"):
        run_model(apple.apple_model_inputs(wacc_override=0.02))
