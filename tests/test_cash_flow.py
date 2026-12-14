"""Tests for engine/cash_flow.py against methodology.md §6–9.

Tolerances
----------
- D&A, SBC, capex, cash from WC depend only on revenue, which matches the
  template exactly → ±$1M.
- UFCF built on the engine's own NOPAT → 0.15%. NOPAT is the only input with
  hidden-decimal drift (see test_operating.py), so UFCF's absolute error equals
  NOPAT's, and since UFCF > NOPAT its relative error is smaller.
- Formula isolation: feeding the template's own (rounded) NOPAT in, UFCF must
  match the template within ±$1M. This tests the §9 formula exactly.
"""

import math

import pytest

from engine.cash_flow import CashFlowAssumptions, historical_cash_flow, project_cash_flow
from engine.operating import project_operating
from engine.revenue import project_revenue
from tests.fixtures import apple_template as apple

MILLIONS = apple.TOLERANCE_MILLIONS
PCT = apple.TOLERANCE_PCT
UFCF_REL_TOL = 0.0015  # 0.15%: inherited from NOPAT (see module docstring)
FY25_UFCF = apple.EXPECTED_HISTORICAL_UFCF[-1]


@pytest.fixture(scope="module")
def rev():
    return project_revenue(apple.apple_segments())


@pytest.fixture(scope="module")
def ops(rev):
    return project_operating(rev.totals, apple.apple_operating_assumptions())


@pytest.fixture(scope="module")
def cf(rev, ops):
    return project_cash_flow(
        rev.totals, rev.base_year_total, ops.nopat,
        apple.apple_cash_flow_assumptions(), base_year_ufcf=FY25_UFCF,
    )


@pytest.fixture(scope="module")
def cf_template_nopat(rev):
    """UFCF built on the template's own NOPAT check values (formula isolation)."""
    return project_cash_flow(
        rev.totals, rev.base_year_total, apple.EXPECTED_NOPAT,
        apple.apple_cash_flow_assumptions(), base_year_ufcf=FY25_UFCF,
    )


# --- Projected check values (§6–§9) -------------------------------------------

@pytest.mark.parametrize(
    "field, expected",
    [
        ("da", apple.EXPECTED_DA),
        ("sbc", apple.EXPECTED_SBC),
        ("cash_from_working_capital", apple.EXPECTED_CASH_FROM_WC),
        ("capex", apple.EXPECTED_CAPEX),
    ],
)
def test_revenue_driven_lines_exact(cf, field, expected):
    assert getattr(cf, field) == pytest.approx(expected, abs=MILLIONS)


def test_ufcf_within_nopat_tolerance(cf):
    assert cf.ufcf == pytest.approx(apple.EXPECTED_UFCF, rel=UFCF_REL_TOL)


def test_ufcf_formula_exact_with_template_nopat(cf_template_nopat):
    assert cf_template_nopat.ufcf == pytest.approx(apple.EXPECTED_UFCF, abs=MILLIONS)


def test_ufcf_growth_with_template_nopat(cf_template_nopat):
    assert cf_template_nopat.ufcf_growth == pytest.approx(apple.EXPECTED_UFCF_GROWTH, abs=PCT)


def test_2026_reconciliation(cf_template_nopat):
    # §9: 124,139 + 12,568 + 13,465 + 2,615 − 13,465 = 139,322 (sheet 139,321)
    cf = cf_template_nopat
    assert cf.da[0] == pytest.approx(12_568, abs=MILLIONS)
    assert cf.sbc[0] == pytest.approx(13_465, abs=MILLIONS)
    assert cf.cash_from_working_capital[0] == pytest.approx(2_615, abs=MILLIONS)
    assert cf.capex[0] == pytest.approx(13_465, abs=MILLIONS)
    assert cf.ufcf[0] == pytest.approx(139_321, abs=MILLIONS)


def test_year1_wc_uses_linked_base_year(rev, cf):
    # 8% × (448,844 − 416,161), not 8% × 2026 revenue
    assert cf.revenue_change[0] == pytest.approx(rev.totals[0] - 416_161)
    assert cf.cash_from_working_capital[0] == pytest.approx(0.08 * (rev.totals[0] - 416_161))


def test_capex_equals_sbc(cf):
    # §8 sanity check: both 3.0% of revenue, so they cancel in UFCF.
    assert cf.capex == pytest.approx(cf.sbc)


def test_ufcf_growth_year1_none_without_base(rev, ops):
    cf = project_cash_flow(rev.totals, rev.base_year_total, ops.nopat, apple.apple_cash_flow_assumptions())
    assert cf.ufcf_growth[0] is None
    assert cf.ufcf_growth[1] == pytest.approx(cf.ufcf[1] / cf.ufcf[0] - 1)


def test_ufcf_identity(ops, cf):
    for t in range(len(cf.ufcf)):
        assert cf.ufcf[t] == pytest.approx(
            ops.nopat[t] + cf.da[t] + cf.sbc[t] + cf.cash_from_working_capital[t] - cf.capex[t]
        )


# --- Working-capital sign rule (§7, §9) ----------------------------------------

def test_wc_inflow_is_added(ops, cf):
    # 2026: +2,615 is a cash inflow and RAISES UFCF.
    assert cf.cash_from_working_capital[0] > 0
    without_wc = ops.nopat[0] + cf.da[0] + cf.sbc[0] - cf.capex[0]
    assert cf.ufcf[0] - without_wc == pytest.approx(cf.cash_from_working_capital[0])


def test_zero_wc_pct_is_wc_neutral(rev, ops, cf):
    neutral = project_cash_flow(
        rev.totals, rev.base_year_total, ops.nopat, apple.apple_cash_flow_assumptions(wc_pct=(0.0,) * 10)
    )
    assert neutral.cash_from_working_capital == (0.0,) * 10
    for t in range(10):
        assert neutral.ufcf[t] == pytest.approx(ops.nopat[t] + cf.da[t] + cf.sbc[t] - cf.capex[t])
    assert all(n < c for n, c in zip(neutral.ufcf, cf.ufcf))


def test_negative_wc_pct_means_growth_consumes_cash(rev, ops, cf):
    conservative = project_cash_flow(
        rev.totals, rev.base_year_total, ops.nopat, apple.apple_cash_flow_assumptions(wc_pct=(-0.08,) * 10)
    )
    assert all(w < 0 for w in conservative.cash_from_working_capital)
    assert all(lo < hi for lo, hi in zip(conservative.ufcf, cf.ufcf))


def test_falling_revenue_with_positive_wc_pct_is_outflow():
    # D&A/SBC/capex zeroed so UFCF = NOPAT + cash_from_WC isolates the sign.
    a = _assumptions(da=(0.0, 0.0), sbc=(0.0, 0.0), wc=(0.1, 0.1), capex=(0.0, 0.0))
    cf = project_cash_flow((90.0, 80.0), 100.0, (10.0, 10.0), a)
    assert cf.cash_from_working_capital == pytest.approx((-1.0, -1.0))
    assert cf.ufcf == pytest.approx((9.0, 9.0))


# --- SBC add-back toggle ---------------------------------------------------------

def test_sbc_addback_default_on(cf):
    assert cf.include_sbc_addback is True


def test_sbc_addback_off_lowers_ufcf_by_sbc(rev, ops, cf):
    off = project_cash_flow(
        rev.totals, rev.base_year_total, ops.nopat, apple.apple_cash_flow_assumptions(),
        include_sbc_addback=False,
    )
    assert off.include_sbc_addback is False
    assert off.sbc == cf.sbc  # SBC still projected and displayed
    for t in range(10):
        assert cf.ufcf[t] - off.ufcf[t] == pytest.approx(cf.sbc[t])


def test_sbc_addback_off_historical():
    on = _apple_historical()
    off = _apple_historical(include_sbc_addback=False)
    for t in range(5):
        assert on.ufcf[t] - off.ufcf[t] == pytest.approx(apple.HISTORICAL_SBC[t])


# --- Historical (§6–§9) ------------------------------------------------------------

def _apple_historical(**kwargs):
    return historical_cash_flow(
        apple.EXPECTED_HISTORICAL_TOTALS,
        apple.EXPECTED_HISTORICAL_NOPAT,
        apple.HISTORICAL_DA,
        apple.HISTORICAL_SBC,
        apple.HISTORICAL_WC_COMPONENTS,
        apple.HISTORICAL_CAPEX,
        **kwargs,
    )


@pytest.fixture(scope="module")
def hist():
    return _apple_historical()


def test_historical_pct_rows(hist):
    assert hist.da_pct == pytest.approx(apple.EXPECTED_HISTORICAL_DA_PCT, abs=PCT)
    assert hist.sbc_pct == pytest.approx(apple.EXPECTED_HISTORICAL_SBC_PCT, abs=PCT)
    assert hist.capex_pct == pytest.approx(apple.EXPECTED_HISTORICAL_CAPEX_PCT, abs=PCT)


def test_historical_cash_from_wc_is_component_sum(hist):
    assert hist.cash_from_working_capital == pytest.approx(apple.EXPECTED_HISTORICAL_CASH_FROM_WC, abs=0)


def test_historical_wc_pct(hist):
    assert hist.wc_pct_of_revenue_change[0] is None
    assert hist.wc_pct_of_revenue_change[1:] == pytest.approx(apple.EXPECTED_HISTORICAL_WC_PCT[1:], abs=PCT)


def test_historical_ufcf(hist):
    # §9: 2025 = 112,331 + 11,698 + 12,863 + (25,000) − 12,715 = 99,177
    assert hist.ufcf == pytest.approx(apple.EXPECTED_HISTORICAL_UFCF, abs=MILLIONS)
    assert hist.ufcf_growth[0] is None
    assert hist.ufcf_growth[1:] == pytest.approx(apple.EXPECTED_HISTORICAL_UFCF_GROWTH[1:], abs=PCT)


def test_historical_single_wc_component():
    h = historical_cash_flow((100.0, 110.0), (20.0, 22.0), (3.0, 3.0), (2.0, 2.0),
                             {"Change in WC": (-1.0, -2.0)}, (4.0, 4.0))
    assert h.cash_from_working_capital == (-1.0, -2.0)
    assert h.wc_pct_of_revenue_change == (None, pytest.approx(-0.2))
    assert h.ufcf == pytest.approx((20.0, 21.0))


def test_historical_flat_revenue_wc_pct_is_none():
    h = historical_cash_flow((100.0, 100.0), (20.0, 20.0), (3.0, 3.0), (2.0, 2.0),
                             {"WC": (1.0, 1.0)}, (4.0, 4.0))
    assert h.wc_pct_of_revenue_change == (None, None)


def test_historical_rejects_unequal_lengths():
    with pytest.raises(ValueError, match="same length"):
        historical_cash_flow((100.0, 110.0), (20.0, 22.0), (3.0, 3.0), (2.0, 2.0),
                             {"WC": (1.0,)}, (4.0, 4.0))


def test_historical_rejects_no_wc_components():
    with pytest.raises(ValueError, match="working capital component"):
        historical_cash_flow((100.0,), (20.0,), (3.0,), (2.0,), {}, (4.0,))


def test_historical_rejects_negative_capex():
    with pytest.raises(ValueError, match="Capex must be >= 0"):
        historical_cash_flow((100.0,), (20.0,), (3.0,), (2.0,), {"WC": (0.0,)}, (-4.0,))


def test_historical_rejects_nonpositive_revenue():
    with pytest.raises(ValueError, match="revenue"):
        historical_cash_flow((0.0,), (20.0,), (3.0,), (2.0,), {"WC": (0.0,)}, (4.0,))


# --- Validation and hand calculation -------------------------------------------------

def _assumptions(da=(0.05, 0.05), sbc=(0.02, 0.02), wc=(0.1, 0.1), capex=(0.04, 0.04)):
    return CashFlowAssumptions(
        da_pct_of_revenue=da, sbc_pct_of_revenue=sbc,
        wc_pct_of_revenue_change=wc, capex_pct_of_revenue=capex,
    )


def test_simple_hand_calculation():
    # Revenue 100 → 110 → 120; NOPAT 20, 22
    cf = project_cash_flow((110.0, 120.0), 100.0, (20.0, 22.0), _assumptions(), base_year_ufcf=20.0)
    assert cf.da == pytest.approx((5.5, 6.0))
    assert cf.sbc == pytest.approx((2.2, 2.4))
    assert cf.revenue_change == pytest.approx((10.0, 10.0))
    assert cf.cash_from_working_capital == pytest.approx((1.0, 1.0))
    assert cf.capex == pytest.approx((4.4, 4.8))
    # 20 + 5.5 + 2.2 + 1 − 4.4 = 24.3; 22 + 6 + 2.4 + 1 − 4.8 = 26.6
    assert cf.ufcf == pytest.approx((24.3, 26.6))
    assert cf.ufcf_growth == pytest.approx((24.3 / 20 - 1, 26.6 / 24.3 - 1))


def test_rejects_row_length_mismatch():
    with pytest.raises(ValueError, match="same number of years"):
        _assumptions(capex=(0.04,))


def test_rejects_empty_rows():
    with pytest.raises(ValueError, match="must not be empty"):
        _assumptions(da=(), sbc=(), wc=(), capex=())


@pytest.mark.parametrize("field", ["da", "sbc", "capex"])
def test_rejects_negative_pct_of_revenue(field):
    with pytest.raises(ValueError, match=">= 0"):
        _assumptions(**{field: (0.03, -0.01)})


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_rejects_nonfinite_wc_pct(bad):
    with pytest.raises(ValueError, match="WC % must be finite"):
        _assumptions(wc=(0.1, bad))


def test_allows_large_negative_wc_pct():
    assert _assumptions(wc=(-2.0, 1.5)).wc_pct_of_revenue_change == (-2.0, 1.5)


def test_rejects_revenue_length_mismatch():
    with pytest.raises(ValueError, match="Revenue has 3 years"):
        project_cash_flow((1.0, 1.0, 1.0), 1.0, (1.0, 1.0), _assumptions())


def test_rejects_nopat_length_mismatch():
    with pytest.raises(ValueError, match="NOPAT has 1 years"):
        project_cash_flow((1.0, 1.0), 1.0, (1.0,), _assumptions())


def test_rejects_nonpositive_revenue():
    with pytest.raises(ValueError, match="Projected revenue"):
        project_cash_flow((100.0, 0.0), 100.0, (1.0, 1.0), _assumptions())


def test_rejects_nonpositive_base_year_revenue():
    with pytest.raises(ValueError, match="Base-year revenue"):
        project_cash_flow((100.0, 100.0), 0.0, (1.0, 1.0), _assumptions())
