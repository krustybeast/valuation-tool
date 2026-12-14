"""engine/defaults.py: default assumptions for live tickers.

Uses Apple's FY21–FY25 history from methodology.md as the "reported" input, so every
expected value is a hand calculation on documented numbers.
"""

import math
import statistics
from dataclasses import replace
from datetime import date

import pytest

from engine import defaults as d
from engine.defaults import LiveCompanyInputs, default_inputs
from engine.model import run_model
from engine.scenarios import Scenario
from tests.fixtures import apple_template as apple

N = d.N_PROJECTION_YEARS
REVENUE = apple.EXPECTED_HISTORICAL_TOTALS  # 365,817 … 416,161
FY25_END = date(2025, 9, 27)
TODAY = date(2026, 2, 16)  # inside FY26: a stub period
PRICE, RAW_BETA, RF = 263.8, 1.1, 0.0425
CASH, DEBT, SHARES = 132_420.0, 98_657.0, 14_737.0


def _company(**overrides) -> LiveCompanyInputs:
    fields = dict(
        revenue=REVENUE, historicals=apple.apple_historicals(), last_fiscal_year_end=FY25_END,
        cash=CASH, debt=DEBT, diluted_shares=SHARES, price=PRICE, raw_beta=RAW_BETA,
        risk_free_rate=RF,
    )
    fields.update(overrides)
    return LiveCompanyInputs(**fields)


@pytest.fixture(scope="module")
def apple_defaults() -> d.Defaults:
    return default_inputs(_company(), TODAY)


# --- Revenue growth ---------------------------------------------------------------------------
def test_growth_starts_at_cagr_and_fades_to_terminal_growth(apple_defaults):
    cagr = (416_161 / 365_817) ** (1 / 4) - 1  # 4 years of growth, FY21 → FY25: 3.28%
    row = apple_defaults.inputs.segments[0].growth
    assert row.base[0] == pytest.approx(cagr)
    assert row.base[-1] == pytest.approx(d.TERMINAL_GROWTH)
    steps = [b - a for a, b in zip(row.base, row.base[1:])]
    assert steps == pytest.approx([steps[0]] * (N - 1))  # linear
    assert row.selected == Scenario.BASE


def test_growth_cases_spread_in_year_one_and_converge(apple_defaults):
    row = apple_defaults.inputs.segments[0].growth
    assert row.upside[0] - row.base[0] == pytest.approx(d.GROWTH_CASE_SPREAD)
    assert row.base[0] - row.downside[0] == pytest.approx(d.GROWTH_CASE_SPREAD)
    assert row.upside[-1] == pytest.approx(row.base[-1]) == pytest.approx(row.downside[-1])


@pytest.mark.parametrize("last, start", [(365_817 * 3, d.GROWTH_CAGR_RANGE[1]),
                                         (365_817 * 0.5, d.GROWTH_CAGR_RANGE[0])])
def test_extreme_cagr_clamped_with_warning(last, start):
    row, _, warnings = d.growth_default((365_817, 380_000, 390_000, 400_000, last), 0.025, N)
    assert row.base[0] == pytest.approx(start)
    assert warnings and "outside" in warnings[0]


def test_single_segment_named_total_revenue(apple_defaults):
    (segment,) = apple_defaults.inputs.segments
    assert segment.name == d.SEGMENT_NAME
    assert segment.historical == REVENUE


# --- Margins ----------------------------------------------------------------------------------------
def test_margins_are_three_year_averages_flat_in_base(apple_defaults):
    gp = apple.EXPECTED_HISTORICAL_GROSS_PROFIT[-3:]
    ebit = apple.EXPECTED_HISTORICAL_EBIT[-3:]
    rev = REVENUE[-3:]
    gm = statistics.fmean(g / r for g, r in zip(gp, rev))  # 45.7%
    om = statistics.fmean(e / r for e, r in zip(ebit, rev))  # 31.1%
    ops = apple_defaults.inputs.operating
    assert ops.gross_margin.base == pytest.approx((gm,) * N)
    assert ops.operating_margin.base == pytest.approx((om,) * N)


def test_margin_cases_equal_in_year_one_then_drift(apple_defaults):
    gm = apple_defaults.inputs.operating.gross_margin
    assert gm.upside[0] == gm.base[0] == gm.downside[0]
    assert gm.upside[-1] - gm.base[-1] == pytest.approx(d.MARGIN_CASE_DRIFT_PER_YEAR * (N - 1))
    assert gm.base[-1] - gm.downside[-1] == pytest.approx(d.MARGIN_CASE_DRIFT_PER_YEAR * (N - 1))


def test_upside_gross_margin_capped_and_operating_margin_kept_below_it():
    gross, operating, _ = d.margin_defaults([0.99] * 3, [0.99] * 3, N)
    assert max(gross.upside) == d.MAX_GROSS_MARGIN
    assert all(o <= g for o, g in zip(operating.upside, gross.upside))


# --- Tax --------------------------------------------------------------------------------------------
def test_tax_rate_is_the_median_effective_rate(apple_defaults):
    median = statistics.median(t / e for t, e in zip(apple.HISTORICAL_TAXES, apple.EXPECTED_HISTORICAL_EBIT))
    assert median == pytest.approx(20_719 / 133_050)  # FY25 15.6%; FY24's one-off 24.1% ignored
    assert apple_defaults.inputs.operating.tax_rate == pytest.approx((median,) * N)
    assert apple_defaults.inputs.wacc_inputs.tax_rate == pytest.approx(median)  # one tax rate


def test_tax_rate_clamped_and_loss_years_ignored():
    rate, _, warnings = d.tax_default([0.45, 0.50, -0.2], [100, 100, -50])
    assert rate == d.TAX_RATE_RANGE[1]
    assert warnings


def test_tax_rate_statutory_when_ebit_never_positive():
    rate, _, warnings = d.tax_default([0.1, 0.2], [-1, -2])
    assert rate == d.STATUTORY_TAX_RATE
    assert "statutory" in warnings[0]


# --- Cash flow lines -------------------------------------------------------------------------------
def _avg_pct(history):
    return statistics.fmean(x / r for x, r in zip(history[-3:], REVENUE[-3:]))


def test_da_and_sbc_are_three_year_average_pct_of_revenue(apple_defaults):
    cf = apple_defaults.inputs.cash_flow
    assert cf.da_pct_of_revenue == pytest.approx((_avg_pct(apple.HISTORICAL_DA),) * N)
    assert cf.sbc_pct_of_revenue == pytest.approx((_avg_pct(apple.HISTORICAL_SBC),) * N)


def test_capex_fades_from_its_average_to_da_by_the_final_year(apple_defaults):
    capex = apple_defaults.inputs.cash_flow.capex_pct_of_revenue
    assert capex[0] == pytest.approx(_avg_pct(apple.HISTORICAL_CAPEX))  # 2.8%
    assert capex[-1] == pytest.approx(_avg_pct(apple.HISTORICAL_DA))  # 2.9%: capex = D&A
    steps = [b - a for a, b in zip(capex, capex[1:])]
    assert steps == pytest.approx([steps[0]] * (N - 1))  # linear
    assert "fading linearly to D&A" in apple_defaults.sources["Capex"]


def test_capex_above_da_fades_down():
    # Microsoft-style build-out: capex far above D&A in every historical year.
    h = apple.apple_historicals()
    heavy = replace(h, capex=tuple(r * 0.25 for r in REVENUE), da=tuple(r * 0.10 for r in REVENUE))
    capex = default_inputs(_company(historicals=heavy), TODAY).inputs.cash_flow.capex_pct_of_revenue
    assert capex[0] == pytest.approx(0.25)
    assert capex[-1] == pytest.approx(0.10)
    assert list(capex) == sorted(capex, reverse=True)


@pytest.mark.parametrize("start, end, n, expected", [
    (0.25, 0.10, 4, (0.25, 0.20, 0.15, 0.10)),
    (0.0, 1.0, 2, (0.0, 1.0)),
    (0.3, 0.1, 1, (0.1,)),
])
def test_linear_fade(start, end, n, expected):
    assert d.linear_fade(start, end, n) == pytest.approx(expected)


def test_working_capital_zero_with_historical_ratio_in_source(apple_defaults):
    assert apple_defaults.inputs.cash_flow.wc_pct_of_revenue_change == (0.0,) * N
    aggregate = sum(apple.EXPECTED_HISTORICAL_CASH_FROM_WC[1:]) / (416_161 - 365_817)  # −53.1%
    assert f"{aggregate:.1%}" in apple_defaults.sources["Working capital"]


def test_rd_share_is_last_years(apple_defaults):
    share = 34_550 / (34_550 + 27_601)
    assert apple_defaults.inputs.operating.rd_share_of_opex == pytest.approx((share,) * N)


# --- WACC inputs ---------------------------------------------------------------------------------------
def test_blume_adjusted_beta_with_raw_in_source(apple_defaults):
    assert apple_defaults.inputs.wacc_inputs.beta == pytest.approx(0.67 * 1.1 + 0.33)
    assert "raw 1.10" in apple_defaults.sources["Beta"]


@pytest.mark.parametrize("raw, adjusted", [(1.0, 1.0), (0.262, 0.50554), (2.0, 1.67)])
def test_blume_pulls_beta_toward_one(raw, adjusted):
    assert d.beta_default(raw)[0] == pytest.approx(adjusted)


def test_equity_value_is_price_times_bridge_shares(apple_defaults):
    i = apple_defaults.inputs
    assert i.wacc_inputs.equity_value == pytest.approx(PRICE * SHARES)
    assert i.wacc_inputs.debt_value == i.bridge.debt == DEBT
    assert (i.bridge.cash, i.bridge.diluted_shares, i.bridge.current_price) == (CASH, SHARES, PRICE)
    assert i.wacc_inputs.risk_free_rate == RF
    assert i.wacc_inputs.equity_risk_premium == d.EQUITY_RISK_PREMIUM


def test_cost_of_debt_from_interest_when_plausible():
    kd, source, warnings = d.cost_of_debt_default(5_000, 90_000, RF, DEBT)
    assert kd == pytest.approx(5_000 / 90_000)  # 5.56%: inside Rf + [0%, 6%]
    assert warnings == []
    assert "interest expense" in source


@pytest.mark.parametrize("interest, avg_debt", [(2_000, 90_000), (12_000, 90_000), (None, 90_000), (5_000, None)])
def test_cost_of_debt_falls_back_to_rf_plus_spread(interest, avg_debt):
    kd, _, warnings = d.cost_of_debt_default(interest, avg_debt, RF, DEBT)
    assert kd == pytest.approx(RF + d.FALLBACK_DEBT_SPREAD)
    assert warnings and "Check it" in warnings[0]


def test_no_debt_means_no_cost_of_debt_warning():
    kd, _, warnings = d.cost_of_debt_default(None, None, RF, 0.0)
    assert kd == pytest.approx(RF + d.FALLBACK_DEBT_SPREAD)
    assert warnings == []


# --- Valuation date ------------------------------------------------------------------------------------
def test_valuation_date_is_today(apple_defaults):
    assert apple_defaults.inputs.valuation_date == TODAY
    assert apple_defaults.inputs.terminal_growth == d.TERMINAL_GROWTH


def test_valuation_date_clamped_before_fy1_end():
    valued, _, warnings = d.valuation_date_default(FY25_END, date(2026, 10, 15))
    assert valued == date(2026, 9, 26)  # FY1 end 2026-09-27 minus a day
    assert "isn't in EDGAR yet" in warnings[0]


def test_valuation_date_not_before_last_fiscal_year_end():
    assert d.valuation_date_default(FY25_END, date(2025, 9, 1))[0] == FY25_END


# --- Whole model ---------------------------------------------------------------------------------------
def test_defaults_run_through_the_model(apple_defaults):
    result = run_model(apple_defaults.inputs)
    assert math.isfinite(result.dcf.implied_price) and result.dcf.implied_price > 0
    assert result.wacc_used == pytest.approx(result.wacc.wacc)  # no template override


def test_every_default_has_a_source(apple_defaults):
    assert set(apple_defaults.sources) == {
        "Revenue growth", "Gross margin", "Operating margin", "Tax rate", "R&D % of OpEx",
        "D&A", "SBC", "Capex", "Working capital", "Beta", "Pre-tax cost of debt",
        "Market cap", "Equity risk premium", "Terminal growth", "Valuation date",
    }


def test_apple_defaults_only_warn_about_cost_of_debt(apple_defaults):
    assert len(apple_defaults.warnings) == 1
    assert apple_defaults.warnings[0].startswith("Cost of debt")


# --- Input validation ------------------------------------------------------------------------------------
@pytest.mark.parametrize("price", [0.0, -1.0])
def test_price_required(price):
    with pytest.raises(ValueError, match="price > 0"):
        _company(price=price)


def test_non_finite_input_rejected():
    with pytest.raises(ValueError, match="raw_beta"):
        _company(raw_beta=math.nan)


def test_needs_two_years():
    h = apple.apple_historicals()
    one_year = replace(h, **{k: getattr(h, k)[-1:] for k in ("cogs", "rd", "sga", "taxes", "da", "sbc", "capex")})
    with pytest.raises(ValueError, match="two historical years"):
        _company(revenue=REVENUE[-1:], historicals=one_year)
