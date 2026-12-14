"""Tests for engine/wacc.py against methodology.md §10 (corrected CAPM)."""

import math

import pytest

from engine.wacc import WaccInputs, calculate_wacc
from tests.fixtures import apple_template as apple

TOL = apple.WACC_TOLERANCE


@pytest.fixture(scope="module")
def result():
    return calculate_wacc(apple.apple_wacc_inputs())


# --- Apple check values ------------------------------------------------------------

def test_cost_of_equity_correct_capm(result):
    assert result.cost_of_equity == pytest.approx(apple.EXPECTED_COST_OF_EQUITY, abs=TOL)


def test_after_tax_cost_of_debt(result):
    assert result.after_tax_cost_of_debt == pytest.approx(apple.EXPECTED_AFTER_TAX_COST_OF_DEBT, abs=TOL)


def test_headline_wacc_market_value_weights(result):
    # $3.88T market cap, $90,510M debt → %E 97.72%, %D 2.28%
    assert result.equity_weight == pytest.approx(3_880_000 / 3_970_510)
    assert result.wacc == pytest.approx(apple.EXPECTED_WACC, abs=TOL)


def test_template_rounded_weights_give_8_7587():
    # Weights depend only on the ratio, so passing 97.7 / 2.3 reproduces the
    # template's typed weights exactly.
    r = calculate_wacc(apple.apple_wacc_inputs(
        equity_value=apple.TEMPLATE_EQUITY_WEIGHT, debt_value=apple.TEMPLATE_DEBT_WEIGHT,
    ))
    assert r.equity_weight == pytest.approx(0.977)
    assert r.debt_weight == pytest.approx(0.023)
    assert r.wacc == pytest.approx(apple.EXPECTED_WACC_TEMPLATE_WEIGHTS, abs=TOL)


def test_corrected_wacc_below_template_wacc(result):
    # The template's (Rf + ERP) × β overstates WACC by ~0.41pp.
    assert apple.TEMPLATE_WACC - result.wacc == pytest.approx(0.00414, abs=0.0001)


# --- CAPM correctness ---------------------------------------------------------------

def test_not_template_capm(result):
    template_ke = (apple.RISK_FREE_RATE + apple.EQUITY_RISK_PREMIUM) * apple.BETA
    assert template_ke == pytest.approx(0.09295)
    assert result.cost_of_equity != pytest.approx(template_ke)


def test_risk_free_rate_moves_ke_one_for_one():
    def ke(rf):
        return calculate_wacc(_inputs(rf=rf, beta=1.5)).cost_of_equity
    # β does not multiply Rf: +1pp Rf → +1pp Ke, whatever the beta
    assert ke(0.05) - ke(0.04) == pytest.approx(0.01)


# --- Identities and behaviour --------------------------------------------------------

def test_identities(result):
    assert result.equity_weight + result.debt_weight == pytest.approx(1.0)
    assert result.wacc == pytest.approx(
        result.cost_of_equity * result.equity_weight
        + result.after_tax_cost_of_debt * result.debt_weight
    )


def test_zero_debt_wacc_equals_ke():
    r = calculate_wacc(_inputs(debt=0.0))
    assert r.debt_weight == 0.0
    assert r.wacc == pytest.approx(r.cost_of_equity)


def test_more_debt_lowers_wacc_when_debt_is_cheaper():
    low = calculate_wacc(_inputs(debt=10.0))
    high = calculate_wacc(_inputs(debt=50.0))
    assert high.after_tax_cost_of_debt < high.cost_of_equity
    assert high.wacc < low.wacc


def test_higher_tax_rate_lowers_wacc():
    assert calculate_wacc(_inputs(tax=0.3)).wacc < calculate_wacc(_inputs(tax=0.1)).wacc


def test_simple_hand_calculation():
    # Ke = 4% + 1.5 × 5% = 11.5%; Kd(1−t) = 6% × 0.75 = 4.5%; 75/25
    # WACC = 11.5% × 0.75 + 4.5% × 0.25 = 9.75%
    r = calculate_wacc(_inputs(rf=0.04, erp=0.05, beta=1.5, kd=0.06, tax=0.25, equity=75.0, debt=25.0))
    assert r.cost_of_equity == pytest.approx(0.115)
    assert r.after_tax_cost_of_debt == pytest.approx(0.045)
    assert r.wacc == pytest.approx(0.0975)


# --- Validation ------------------------------------------------------------------------

def _inputs(rf=0.04, erp=0.05, beta=1.0, kd=0.05, tax=0.2, equity=100.0, debt=20.0):
    return WaccInputs(
        risk_free_rate=rf, equity_risk_premium=erp, beta=beta, pre_tax_cost_of_debt=kd,
        tax_rate=tax, equity_value=equity, debt_value=debt,
    )


@pytest.mark.parametrize(
    "kwargs, match",
    [
        (dict(rf=-0.01), "Risk-free rate"),
        (dict(erp=0.0), "Equity risk premium"),
        (dict(beta=0.0), "Beta"),
        (dict(beta=-0.5), "Beta"),
        (dict(kd=-0.01), "cost of debt"),
        (dict(tax=-0.01), "Tax rate"),
        (dict(tax=1.0), "Tax rate"),
        (dict(equity=0.0), "Equity value"),
        (dict(debt=-1.0), "Debt value"),
    ],
)
def test_rejects_invalid_inputs(kwargs, match):
    with pytest.raises(ValueError, match=match):
        _inputs(**kwargs)


@pytest.mark.parametrize("bad", [math.nan, math.inf])
@pytest.mark.parametrize("field", ["rf", "erp", "beta", "kd", "tax", "equity", "debt"])
def test_rejects_nonfinite(field, bad):
    with pytest.raises(ValueError, match="finite"):
        _inputs(**{field: bad})
