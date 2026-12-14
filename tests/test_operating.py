"""Tests for engine/operating.py against methodology.md §3–5.

Why some tolerances are wider than CLAUDE.md's 0.1%
---------------------------------------------------
The template's Base operating-margin row (Assumptions I45–R45) and R&D % row
(I49–R49) are pasted values with hidden decimals (e.g. 2027 OM is really
33.1657500501694%, displayed 33.2%). The fixture uses the 1-dp values shown in
methodology.md; we chose not to capture the full-precision cells.

Measured gap between engine (1-dp inputs) and template check values:
  - Gross profit, COGS:        exact (gross margin is typed at 1 dp)   → ±$1M
  - Operating income (EBIT):   up to 0.116% (2028)                    → 0.15%
  - Taxes, NOPAT:              same as EBIT (tax rates are exact)     → 0.15%
  - R&D, SG&A:                 up to 0.32% (2028; OpEx is a small      → 0.35%
                               difference of two large numbers, so the
                               OM rounding is amplified, plus the R&D %
                               rounding)
These gaps come from inputs, not from the logic: identity tests below check the
formulas exactly.
"""

import pytest

from engine.operating import OperatingAssumptions, historical_operating, project_operating
from engine.revenue import project_revenue
from engine.scenarios import Scenario, ScenarioRow
from tests.fixtures import apple_template as apple

MILLIONS = apple.TOLERANCE_MILLIONS
PCT = apple.TOLERANCE_PCT
EBIT_REL_TOL = 0.0015  # 0.15%: EBIT, taxes, NOPAT (see module docstring)
SPLIT_REL_TOL = 0.0035  # 0.35%: R&D, SG&A (see module docstring)


@pytest.fixture(scope="module")
def revenue():
    return project_revenue(apple.apple_segments()).totals


@pytest.fixture(scope="module")
def ops(revenue):
    return project_operating(revenue, apple.apple_operating_assumptions())


# --- Projected check values (§4, §5) ------------------------------------------

def test_gross_profit_exact(ops):
    assert ops.gross_profit == pytest.approx(apple.EXPECTED_GROSS_PROFIT, abs=MILLIONS)


def test_cogs_exact(ops):
    assert ops.cogs == pytest.approx(apple.EXPECTED_COGS, abs=MILLIONS)


@pytest.mark.parametrize(
    "field, expected, rel",
    [
        ("ebit", apple.EXPECTED_EBIT, EBIT_REL_TOL),
        ("taxes", apple.EXPECTED_TAXES, EBIT_REL_TOL),
        ("nopat", apple.EXPECTED_NOPAT, EBIT_REL_TOL),
        ("rd", apple.EXPECTED_RD, SPLIT_REL_TOL),
        ("sga", apple.EXPECTED_SGA, SPLIT_REL_TOL),
    ],
)
def test_margin_driven_lines_within_tolerance(ops, field, expected, rel):
    assert getattr(ops, field) == pytest.approx(expected, rel=rel)


def test_2026_reconciliation(ops):
    # 2026 OM is 32.93% in the template vs 32.9% here, hence the tolerances.
    assert ops.gross_profit[0] == pytest.approx(214_098, abs=MILLIONS)
    assert ops.cogs[0] == pytest.approx(234_745, abs=MILLIONS)
    assert ops.ebit[0] == pytest.approx(147_785, rel=EBIT_REL_TOL)
    assert ops.opex[0] == pytest.approx(apple.EXPECTED_2026_OPEX, rel=SPLIT_REL_TOL)
    assert ops.rd[0] == pytest.approx(37_469, rel=SPLIT_REL_TOL)
    assert ops.sga[0] == pytest.approx(28_845, rel=SPLIT_REL_TOL)
    assert ops.taxes[0] == pytest.approx(23_646, rel=EBIT_REL_TOL)
    assert ops.nopat[0] == pytest.approx(124_139, rel=EBIT_REL_TOL)


def test_selected_rates_passed_through(ops):
    assert ops.gross_margin == apple.GROSS_MARGIN_SCENARIOS["base"]
    assert ops.operating_margin == apple.OPERATING_MARGIN_SCENARIOS["base"]
    assert ops.tax_rate == apple.TAX_RATE


# --- Identities (exact; these test the formulas, independent of input rounding) --

def test_identities(revenue, ops):
    for t in range(len(revenue)):
        assert ops.gross_profit[t] + ops.cogs[t] == pytest.approx(revenue[t])
        assert ops.gross_profit[t] == pytest.approx(revenue[t] * ops.gross_margin[t])
        assert ops.ebit[t] == pytest.approx(revenue[t] * ops.operating_margin[t])
        assert ops.opex[t] == pytest.approx(ops.gross_profit[t] - ops.ebit[t])
        assert ops.rd[t] + ops.sga[t] == pytest.approx(ops.opex[t])
        assert ops.nopat[t] == pytest.approx(ops.ebit[t] * (1 - ops.tax_rate[t]))


def test_rd_split_is_display_only(revenue, ops):
    other = project_operating(revenue, apple.apple_operating_assumptions(rd_share=(0.3,) * 10))
    assert other.ebit == ops.ebit
    assert other.nopat == ops.nopat
    assert other.rd != ops.rd


def test_operating_margin_selector_drives_ebit(revenue, ops):
    upside = project_operating(revenue, apple.apple_operating_assumptions(om_selected=Scenario.UPSIDE))
    assert all(u >= b for u, b in zip(upside.ebit, ops.ebit))
    assert upside.nopat[-1] > ops.nopat[-1]


def test_gross_margin_selector_changes_opex_not_ebit(revenue, ops):
    upside = project_operating(revenue, apple.apple_operating_assumptions(gm_selected=Scenario.UPSIDE))
    assert upside.ebit == ops.ebit
    assert upside.gross_profit[-1] > ops.gross_profit[-1]
    assert upside.opex[-1] > ops.opex[-1]


# --- Historical (§4, §5) ------------------------------------------------------

@pytest.fixture(scope="module")
def hist():
    return historical_operating(
        apple.EXPECTED_HISTORICAL_TOTALS,
        apple.HISTORICAL_COGS,
        apple.HISTORICAL_RD,
        apple.HISTORICAL_SGA,
        apple.HISTORICAL_TAXES,
    )


def test_historical_values(hist):
    assert hist.gross_profit == pytest.approx(apple.EXPECTED_HISTORICAL_GROSS_PROFIT, abs=MILLIONS)
    assert hist.ebit == pytest.approx(apple.EXPECTED_HISTORICAL_EBIT, abs=MILLIONS)
    assert hist.nopat == pytest.approx(apple.EXPECTED_HISTORICAL_NOPAT, abs=MILLIONS)


def test_historical_rates(hist):
    assert hist.gross_margin == pytest.approx(apple.EXPECTED_HISTORICAL_GROSS_MARGIN, abs=PCT)
    assert hist.operating_margin == pytest.approx(apple.EXPECTED_HISTORICAL_OPERATING_MARGIN, abs=PCT)
    assert hist.tax_rate == pytest.approx(apple.EXPECTED_HISTORICAL_TAX_RATE, abs=PCT)


def test_historical_rejects_unequal_lengths():
    with pytest.raises(ValueError, match="same length"):
        historical_operating((100.0, 110.0), (50.0,), (10.0, 10.0), (10.0, 10.0), (5.0, 5.0))


def test_historical_rejects_nonpositive_revenue():
    with pytest.raises(ValueError, match="revenue"):
        historical_operating((0.0,), (0.0,), (0.0,), (0.0,), (0.0,))


# --- Validation ---------------------------------------------------------------

def _assumptions(gm=(0.5, 0.5), om=(0.3, 0.3), rd=(0.5, 0.5), tax=(0.2, 0.2)):
    return OperatingAssumptions(
        gross_margin=ScenarioRow(gm, gm, gm, 2),
        operating_margin=ScenarioRow(om, om, om, 2),
        rd_share_of_opex=rd,
        tax_rate=tax,
    )


def test_simple_hand_calculation():
    ops = project_operating((100.0, 200.0), _assumptions())
    assert ops.gross_profit == pytest.approx((50.0, 100.0))
    assert ops.ebit == pytest.approx((30.0, 60.0))
    assert ops.rd == pytest.approx((10.0, 20.0))
    assert ops.sga == pytest.approx((10.0, 20.0))
    assert ops.nopat == pytest.approx((24.0, 48.0))


def test_rejects_row_length_mismatch():
    with pytest.raises(ValueError, match="same number of years"):
        _assumptions(tax=(0.2,))


def test_rejects_revenue_length_mismatch():
    with pytest.raises(ValueError, match="Revenue has 3 years"):
        project_operating((100.0, 100.0, 100.0), _assumptions())


def test_rejects_operating_margin_above_gross_margin():
    with pytest.raises(ValueError, match="exceeds gross margin"):
        _assumptions(om=(0.3, 0.6))


def test_rejects_gross_margin_above_100pct():
    with pytest.raises(ValueError, match="<= 100%"):
        _assumptions(gm=(0.5, 1.1))


@pytest.mark.parametrize("rd", [(-0.1, 0.5), (0.5, 1.1)])
def test_rejects_rd_share_out_of_range(rd):
    with pytest.raises(ValueError, match="R&D share"):
        _assumptions(rd=rd)


@pytest.mark.parametrize("tax", [(-0.01, 0.2), (0.2, 1.0)])
def test_rejects_tax_rate_out_of_range(tax):
    with pytest.raises(ValueError, match="Tax rate"):
        _assumptions(tax=tax)


def test_rejects_nonpositive_revenue():
    with pytest.raises(ValueError, match="> 0"):
        project_operating((100.0, 0.0), _assumptions())


def test_negative_ebit_gives_tax_credit():
    # Template behaviour: taxes = EBIT × t even when EBIT < 0.
    ops = project_operating((100.0, 100.0), _assumptions(om=(-0.1, -0.1)))
    assert ops.taxes[0] == pytest.approx(-2.0)
    assert ops.nopat[0] == pytest.approx(-8.0)
