"""Tests for engine/dcf.py against methodology.md §11–13.

Three layers:
1. Formula isolation: the template's own UFCF, EBIT and D&A at the template's
   WACC (9.1739%) must reproduce the sheet's PV / TV / EV / price. The sheet's
   WACC is rounded to 4 dp, so TV-driven values carry ~1e-5 relative noise.
2. Template mode: the full engine chain with WACC forced to 9.1739% → $196.8.
3. Corrected: the full engine chain with WACC 8.7597% → $211.39.
Full-chain values are tested at 0.15%, inherited from NOPAT (hidden-decimal
margin inputs; see test_operating.py).
"""

from datetime import date

import pytest

from engine.cash_flow import project_cash_flow
from engine.dcf import DcfAssumptions, EquityBridgeInputs, discount_periods, run_dcf
from engine.operating import project_operating
from engine.revenue import project_revenue
from engine.wacc import calculate_wacc
from tests.fixtures import apple_template as apple

MILLIONS = apple.TOLERANCE_MILLIONS
CHAIN_REL_TOL = 0.0015  # 0.15%: inherited from NOPAT
TMPL_REL = apple.TEMPLATE_REL_TOL


# --- Fixtures ----------------------------------------------------------------------

@pytest.fixture(scope="module")
def chain():
    """Full engine chain: revenue → operating → cash flow, plus corrected WACC."""
    rev = project_revenue(apple.apple_segments())
    ops = project_operating(rev.totals, apple.apple_operating_assumptions())
    cf = project_cash_flow(rev.totals, rev.base_year_total, ops.nopat, apple.apple_cash_flow_assumptions())
    wacc = calculate_wacc(apple.apple_wacc_inputs()).wacc
    return dict(ufcf=cf.ufcf, ebit=ops.ebit[-1], da=cf.da[-1], wacc=wacc)


def _value_chain(chain, wacc=None, **kwargs):
    return run_dcf(
        chain["ufcf"], chain["ebit"], chain["da"],
        apple.apple_dcf_assumptions(wacc if wacc is not None else chain["wacc"], **kwargs),
        apple.apple_bridge(),
    )


@pytest.fixture(scope="module")
def corrected(chain):
    return _value_chain(chain)


@pytest.fixture(scope="module")
def template_isolated():
    """Template's own UFCF / EBIT / D&A at the template's WACC."""
    return run_dcf(
        apple.EXPECTED_UFCF, apple.EXPECTED_EBIT[-1], apple.EXPECTED_DA[-1],
        apple.apple_dcf_assumptions(apple.TEMPLATE_WACC), apple.apple_bridge(),
    )


# --- 1. Formula isolation vs the template sheet ------------------------------------

def test_template_pv_of_each_year(template_isolated):
    assert template_isolated.discount_periods == tuple(float(t) for t in range(1, 11))
    assert template_isolated.pv_ufcf == pytest.approx(apple.TEMPLATE_PV_UFCF, abs=MILLIONS)


@pytest.mark.parametrize(
    "field, expected",
    [
        ("sum_pv_ufcf", apple.TEMPLATE_SUM_PV_UFCF),
        ("terminal_value", apple.TEMPLATE_TERMINAL_VALUE),
        ("pv_terminal_value", apple.TEMPLATE_PV_TERMINAL_VALUE),
        ("enterprise_value", apple.TEMPLATE_ENTERPRISE_VALUE),
        ("equity_value", apple.TEMPLATE_EQUITY_VALUE),
    ],
)
def test_template_valuation_lines(template_isolated, field, expected):
    assert getattr(template_isolated, field) == pytest.approx(expected, rel=TMPL_REL)


def test_template_ebitda_multiple_and_tv_share(template_isolated):
    r = template_isolated
    assert r.terminal_ebitda == pytest.approx(apple.TEMPLATE_EBITDA_2035, abs=MILLIONS)
    assert r.implied_ev_ebitda == pytest.approx(apple.TEMPLATE_IMPLIED_EV_EBITDA, abs=0.05)
    assert r.tv_pct_of_ev == pytest.approx(apple.TEMPLATE_TV_PCT_OF_EV, abs=0.001)


def test_template_implied_price(template_isolated):
    assert template_isolated.implied_price == pytest.approx(apple.TEMPLATE_IMPLIED_PRICE, abs=0.05)


def test_upside_not_reversed(template_isolated):
    # Template shows +34.1% (current / implied − 1). Correct: implied / current − 1 ≈ −25.4%.
    r = template_isolated
    assert r.upside == pytest.approx(r.implied_price / apple.CURRENT_PRICE - 1)
    assert r.upside == pytest.approx(-0.254, abs=0.001)
    assert apple.CURRENT_PRICE / r.implied_price - 1 == pytest.approx(apple.TEMPLATE_UPSIDE_AS_SHOWN, abs=0.001)


# --- 2. Template mode (full chain, WACC forced to 9.1739%) --------------------------

def test_template_mode_reproduces_196_8(chain):
    r = _value_chain(chain, wacc=apple.TEMPLATE_WACC)
    assert r.implied_price == pytest.approx(apple.TEMPLATE_IMPLIED_PRICE, rel=CHAIN_REL_TOL)
    assert r.enterprise_value == pytest.approx(apple.TEMPLATE_ENTERPRISE_VALUE, rel=CHAIN_REL_TOL)


# --- 3. Corrected valuation (full chain, WACC 8.7597%) -------------------------------

def test_corrected_wacc_used(chain):
    assert chain["wacc"] == pytest.approx(apple.EXPECTED_WACC, abs=apple.WACC_TOLERANCE)


@pytest.mark.parametrize(
    "field, expected",
    [
        ("sum_pv_ufcf", apple.EXPECTED_SUM_PV_UFCF),
        ("terminal_value", apple.EXPECTED_TERMINAL_VALUE),
        ("pv_terminal_value", apple.EXPECTED_PV_TERMINAL_VALUE),
        ("enterprise_value", apple.EXPECTED_ENTERPRISE_VALUE),
        ("equity_value", apple.EXPECTED_EQUITY_VALUE),
        ("implied_price", apple.EXPECTED_IMPLIED_PRICE),
    ],
)
def test_corrected_valuation(corrected, field, expected):
    assert getattr(corrected, field) == pytest.approx(expected, rel=CHAIN_REL_TOL)


def test_corrected_headline_price_exact(corrected):
    # Regression pin on the engine's own figure (documented in methodology.md §13).
    assert corrected.implied_price == pytest.approx(apple.EXPECTED_IMPLIED_PRICE, abs=0.005)


def test_corrected_ratios(corrected):
    assert corrected.tv_pct_of_ev == pytest.approx(apple.EXPECTED_TV_PCT_OF_EV, abs=0.0005)
    assert corrected.implied_ev_ebitda == pytest.approx(apple.EXPECTED_IMPLIED_EV_EBITDA, abs=0.005)
    assert corrected.upside == pytest.approx(apple.EXPECTED_UPSIDE, abs=0.0005)
    assert corrected.upside < 0  # implied < current → looks overvalued


def test_corrected_on_template_ufcf(chain):
    r = run_dcf(
        apple.EXPECTED_UFCF, apple.EXPECTED_EBIT[-1], apple.EXPECTED_DA[-1],
        apple.apple_dcf_assumptions(chain["wacc"]), apple.apple_bridge(),
    )
    assert r.implied_price == pytest.approx(apple.EXPECTED_IMPLIED_PRICE_TEMPLATE_UFCF, abs=0.005)


def test_capm_fix_raises_price(chain, corrected):
    template = _value_chain(chain, wacc=apple.TEMPLATE_WACC)
    assert corrected.implied_price - template.implied_price == pytest.approx(14.6, abs=0.1)


# --- Identities ---------------------------------------------------------------------

def test_identities(chain, corrected):
    r = corrected
    assert r.sum_pv_ufcf == pytest.approx(sum(r.pv_ufcf))
    assert r.enterprise_value == pytest.approx(r.sum_pv_ufcf + r.pv_terminal_value)
    assert r.equity_value == pytest.approx(r.enterprise_value + apple.CASH - apple.TOTAL_DEBT)
    assert r.implied_price == pytest.approx(r.equity_value / apple.DILUTED_SHARES)
    assert r.terminal_ebitda == pytest.approx(chain["ebit"] + chain["da"])
    assert r.implied_ev_ebitda == pytest.approx(r.terminal_value / r.terminal_ebitda)
    assert r.terminal_value == pytest.approx(chain["ufcf"][-1] * 1.03 / (chain["wacc"] - 0.03))


# --- Mid-year convention --------------------------------------------------------------

def test_mid_year_periods_and_tv(chain, corrected):
    mid = _value_chain(chain, mid_year_convention=True)
    assert mid.discount_periods == pytest.approx([t - 0.5 for t in range(1, 11)])
    # Gordon TV moves to N − 0.5 as well
    assert mid.terminal_discount_period == pytest.approx(9.5)
    assert corrected.terminal_discount_period == pytest.approx(10.0)
    assert mid.terminal_value == corrected.terminal_value
    # Every PV, including TV, scales by (1 + WACC)^0.5, so EV does too
    assert mid.enterprise_value == pytest.approx(corrected.enterprise_value * (1 + chain["wacc"]) ** 0.5)
    assert mid.implied_price == pytest.approx(apple.EXPECTED_IMPLIED_PRICE_MID_YEAR, abs=0.005)


# --- Valuation date / stub period ---------------------------------------------------------

def test_default_valuation_date_is_last_fy_end(chain, corrected):
    a = apple.apple_dcf_assumptions(0.09)
    assert a.valuation_date == apple.FY25_END
    assert corrected.stub_fraction == 1.0
    assert corrected.ufcf_in_period == chain["ufcf"]  # no year-1 scaling


def test_explicit_valuation_date_equal_to_fy_end_matches_default(chain, corrected):
    r = _value_chain(chain, valuation_date=apple.FY25_END)
    assert r.implied_price == corrected.implied_price


def test_stub_period(chain, corrected):
    val = date(2026, 2, 15)  # 141 of 365 days of FY26 elapsed
    r = _value_chain(chain, valuation_date=val)
    stub = (date(2026, 9, 27) - val).days / 365
    assert r.stub_fraction == pytest.approx(stub)
    assert r.ufcf_in_period[0] == pytest.approx(chain["ufcf"][0] * stub)
    assert r.ufcf_in_period[1:] == pytest.approx(chain["ufcf"][1:])
    assert r.discount_periods == pytest.approx([stub + t for t in range(10)])
    assert r.terminal_discount_period == pytest.approx(stub + 9)
    assert r.terminal_value == corrected.terminal_value


def test_stub_period_mid_year():
    assert discount_periods(3, 0.6, mid_year=True) == pytest.approx((0.3, 1.1, 2.1))
    assert discount_periods(3, 1.0, mid_year=True) == pytest.approx((0.5, 1.5, 2.5))
    assert discount_periods(3, 0.6, mid_year=False) == pytest.approx((0.6, 1.6, 2.6))


@pytest.mark.parametrize("val", [date(2025, 9, 26), date(2026, 9, 27), date(2027, 1, 1)])
def test_rejects_valuation_date_outside_first_year(val):
    with pytest.raises(ValueError, match="Valuation date"):
        apple.apple_dcf_assumptions(0.09, valuation_date=val)


def test_leap_day_fiscal_year_end():
    a = DcfAssumptions(0.09, 0.02, last_fiscal_year_end=date(2024, 2, 29), valuation_date=date(2024, 8, 29))
    assert a.stub_fraction == pytest.approx((date(2025, 2, 28) - date(2024, 8, 29)).days / 365)


# --- Hand calculation -------------------------------------------------------------------

def test_simple_hand_calculation():
    # UFCF 100, 110; WACC 10%, g 2%; EBIT 120, D&A 10; cash 50, debt 30; 10 shares; price 100
    r = run_dcf(
        (100.0, 110.0), 120.0, 10.0,
        DcfAssumptions(0.10, 0.02, last_fiscal_year_end=date(2024, 12, 31)),
        EquityBridgeInputs(cash=50.0, debt=30.0, diluted_shares=10.0, current_price=100.0),
    )
    pv1, pv2 = 100 / 1.1, 110 / 1.1**2
    tv = 110 * 1.02 / 0.08  # 1,402.5
    pv_tv = tv / 1.1**2
    ev = pv1 + pv2 + pv_tv
    assert r.pv_ufcf == pytest.approx((pv1, pv2))
    assert r.terminal_value == pytest.approx(1402.5)
    assert r.enterprise_value == pytest.approx(ev)
    assert r.terminal_ebitda == pytest.approx(130.0)
    assert r.implied_ev_ebitda == pytest.approx(1402.5 / 130)
    assert r.equity_value == pytest.approx(ev + 20)
    assert r.implied_price == pytest.approx((ev + 20) / 10)
    assert r.upside == pytest.approx((ev + 20) / 10 / 100 - 1)


def test_nonpositive_ebitda_gives_no_multiple():
    r = run_dcf((100.0,), -20.0, 10.0, DcfAssumptions(0.1, 0.02, date(2024, 12, 31)),
                EquityBridgeInputs(0.0, 0.0, 1.0, 1.0))
    assert r.terminal_ebitda == pytest.approx(-10.0)
    assert r.implied_ev_ebitda is None


# --- Validation ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "wacc, g, match",
    [
        (0.03, 0.03, "must be greater than terminal growth"),
        (0.03, 0.04, "must be greater than terminal growth"),
        (0.0, -0.01, "WACC must be > 0"),
        (0.1, -1.0, "Terminal growth"),
        (float("nan"), 0.02, "finite"),
    ],
)
def test_rejects_bad_rates(wacc, g, match):
    with pytest.raises(ValueError, match=match):
        DcfAssumptions(wacc, g, date(2024, 12, 31))


@pytest.mark.parametrize(
    "kwargs, match",
    [
        (dict(cash=-1.0), "Cash"),
        (dict(debt=-1.0), "Debt"),
        (dict(diluted_shares=0.0), "shares"),
        (dict(current_price=0.0), "price"),
        (dict(cash=float("inf")), "finite"),
    ],
)
def test_rejects_bad_bridge(kwargs, match):
    base = dict(cash=1.0, debt=1.0, diluted_shares=1.0, current_price=1.0)
    with pytest.raises(ValueError, match=match):
        EquityBridgeInputs(**{**base, **kwargs})


def test_rejects_empty_ufcf():
    with pytest.raises(ValueError, match="at least one"):
        run_dcf((), 1.0, 1.0, DcfAssumptions(0.1, 0.02, date(2024, 12, 31)), EquityBridgeInputs(0, 0, 1, 1))


def test_rejects_nonfinite_ufcf():
    with pytest.raises(ValueError, match="finite"):
        run_dcf((1.0, float("nan")), 1.0, 1.0, DcfAssumptions(0.1, 0.02, date(2024, 12, 31)),
                EquityBridgeInputs(0, 0, 1, 1))
