"""data/live_company.py: EDGAR + Yahoo + defaults → CompanyData, offline.

Phase 3's "done" check: AAPL (Sept FYE), MSFT (June FYE) and KO (Dec FYE, no R&D) each
produce a working DCF with no manual input. Recorded EDGAR JSON; market data fixed here.
"""

import json
import math
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from data import edgar, live_company
from data import market as market_module
from data.edgar import EdgarClient
from data.live_company import CompanyLoadError, build_company, load_company
from data.market import MarketClient, MarketData, MarketValue
from engine import defaults
from engine.model import run_model

FIXTURES = Path(__file__).parent / "fixtures" / "edgar"
TODAY = date(2026, 12, 14)  # the day the fixtures were recorded
CIKS = {"AAPL": 320193, "MSFT": 789019, "KO": 21344}
# Yahoo figures on 2026-12-14: price, raw beta.
MARKET = {"AAPL": (339.2, 1.071), "MSFT": (439.4, 1.057), "KO": (93.4, 0.262)}
RISK_FREE = 0.0489


def _edgar(ticker: str) -> edgar.EdgarData:
    facts = json.loads((FIXTURES / f"companyfacts_{ticker}.json").read_text())
    subs = json.loads((FIXTURES / f"submissions_{ticker}.json").read_text())
    return edgar.parse_edgar(ticker, CIKS[ticker], subs, facts)


def _market(ticker: str, price: float | None = None, missing_price: bool = False) -> MarketData:
    default_price, beta = MARKET.get(ticker, (100.0, 1.0))
    return MarketData(
        ticker=ticker,
        price=(MarketValue(None, "Yahoo", "not available; enter the current price") if missing_price
               else MarketValue(price or default_price, "Yahoo: last price")),
        beta=MarketValue(beta, "Yahoo: beta", short_source=market_module.BETA_SHORT_YAHOO),
        risk_free_rate=MarketValue(RISK_FREE, "Yahoo: ^TNX"),
        shares=MarketValue(None, "Yahoo", "not available"),
        market_cap=MarketValue(None, "Yahoo", "not available"),
        fetched_at=datetime(2026, 12, 14, tzinfo=timezone.utc),
    )


@pytest.fixture(scope="module", params=["AAPL", "MSFT", "KO"])
def company(request):
    return build_company(_edgar(request.param), _market(request.param), TODAY)


# --- Phase 3 done: three tickers, no manual input ------------------------------------------
def test_values_with_no_manual_input(company):
    result = run_model(company.defaults)
    assert math.isfinite(result.dcf.implied_price) and result.dcf.implied_price > 0
    assert company.defaults.valuation_date == TODAY


def test_year_labels(company):
    assert len(company.historical_years) == 5
    assert company.projection_years == tuple(
        range(company.historical_years[-1] + 1, company.historical_years[-1] + 11)
    )


def test_live_company_has_no_template_and_is_keyed_apart_from_the_example(company):
    assert company.template_wacc is None
    assert company.key.startswith(live_company.DATA_SOURCE)


def test_sources_cover_balance_sheet_components_and_every_default(company):
    items = [row[0] for row in company.sources]
    assert any(i.startswith("Cash: ") for i in items) and any(i.startswith("Debt: ") for i in items)
    assert {f"Default: {label}" for label in (
        "Revenue growth", "Beta", "Capex", "Pre-tax cost of debt", "Valuation date")} <= set(items)
    assert all(len(row) == 3 for row in company.sources)


def test_raw_beta_kept_beside_blume_default(company):
    raw = MARKET[company.ticker][1]
    assert company.raw_beta == raw
    assert company.defaults.wacc_inputs.beta == pytest.approx(
        defaults.BLUME_RAW_WEIGHT * raw + defaults.BLUME_MARKET_WEIGHT
    )


def test_calculated_beta_is_the_raw_beta_and_blume_still_applies():
    from dataclasses import replace
    calculated = MarketValue(
        0.31, "Calculated (Yahoo has no beta): OLS slope of 60 monthly price returns vs the S&P 500 (^GSPC)",
        short_source=market_module.BETA_SHORT_CALCULATED,
    )
    c = build_company(_edgar("KO"), replace(_market("KO"), beta=calculated), TODAY)
    assert c.raw_beta == 0.31 and c.raw_beta_source == market_module.BETA_SHORT_CALCULATED
    assert c.defaults.wacc_inputs.beta == pytest.approx(
        defaults.BLUME_RAW_WEIGHT * 0.31 + defaults.BLUME_MARKET_WEIGHT
    )
    row = next(r for r in c.sources if r[0] == "Raw beta")
    assert row[1:] == ("0.31", calculated.source)


# --- Company-specific -------------------------------------------------------------------------
def test_msft_cost_of_debt_from_interest_over_average_debt():
    c = build_company(_edgar("MSFT"), _market("MSFT"), TODAY)
    assert c.defaults.wacc_inputs.pre_tax_cost_of_debt == pytest.approx(3_051 / ((43_151 + 40_294) / 2))
    assert not any(w.startswith("Cost of debt") for w in c.warnings)


def test_apple_cost_of_debt_falls_back_without_interest():
    c = build_company(_edgar("AAPL"), _market("AAPL"), TODAY)
    assert c.defaults.wacc_inputs.pre_tax_cost_of_debt == pytest.approx(RISK_FREE + defaults.FALLBACK_DEBT_SPREAD)
    assert any(w.startswith("Cost of debt") for w in c.warnings)


def test_ko_labels_sga_and_other_and_warns_about_rd():
    c = build_company(_edgar("KO"), _market("KO"), TODAY)
    assert c.sga_label == live_company.SGA_WITH_OTHER_LABEL
    assert any(w.startswith("R&D") for w in c.warnings)


def test_bridge_uses_edgar_balance_sheet_and_shares():
    e = _edgar("AAPL")
    b = build_company(e, _market("AAPL"), TODAY).defaults.bridge
    assert (b.cash, b.debt, b.diluted_shares) == (
        e.balance_sheet.cash, e.balance_sheet.debt, e.shares.diluted_shares)


# --- Price -----------------------------------------------------------------------------------------
def test_missing_price_asks_for_an_override():
    with pytest.raises(CompanyLoadError, match="Price override"):
        build_company(_edgar("KO"), _market("KO", missing_price=True), TODAY)


def test_price_override_used_and_sourced():
    c = build_company(_edgar("KO"), _market("KO", missing_price=True), TODAY, price_override=90.0)
    assert c.defaults.bridge.current_price == 90.0
    assert ("Current price", "$90.00", "entered by you") in c.sources
    assert c.defaults.wacc_inputs.equity_value == pytest.approx(90.0 * c.defaults.bridge.diluted_shares)


# --- load_company with fake fetchers ---------------------------------------------------------------
class _Response:
    def __init__(self, payload):
        self.status_code, self._payload = 200, payload

    def json(self):
        return self._payload


class _Session:
    def __init__(self, *payloads):
        self.payloads = list(payloads)

    def get(self, url, headers, timeout):
        return _Response(self.payloads.pop(0))


class _Quotes:
    def quote(self, symbol):
        return {"lastPrice": 4.89 if symbol.startswith("^") else 93.4, "currency": "USD"}

    def profile(self, symbol):
        return {"beta": 0.262}


def test_load_company_end_to_end():
    tickers = {"0": {"cik_str": CIKS["KO"], "ticker": "KO", "title": "COCA COLA CO"}}
    session = _Session(
        tickers,
        json.loads((FIXTURES / "submissions_KO.json").read_text()),
        json.loads((FIXTURES / "companyfacts_KO.json").read_text()),
    )
    c = load_company(
        "ko", today=TODAY,
        edgar_client=EdgarClient(user_agent="Test Agent test-contact", cache_dir=None, session=session,
                                 sleep=lambda s: None),
        market_client=MarketClient(_Quotes()),
    )
    assert (c.ticker, c.name) == ("KO", "COCA COLA CO")
    assert c.defaults.bridge.current_price == 93.4
    assert c.defaults.wacc_inputs.risk_free_rate == pytest.approx(0.0489)


def test_blank_ticker_rejected_before_any_request():
    with pytest.raises(CompanyLoadError, match="Enter a ticker"):
        load_company("  ")


# --- Operating income not tagged (fixtures recorded 2026-12-23) ------------------------------
@pytest.mark.parametrize("ticker, cik, years", [
    ("JNJ", 200406, (2021, 2022, 2023, 2024, 2025)),  # 52/53-week years, unique labels
    ("NKE", 320187, (2022, 2023, 2024, 2025, 2026)),
])
def test_untagged_operating_income_values_with_no_manual_input(ticker, cik, years):
    facts = json.loads((FIXTURES / f"companyfacts_{ticker}.json").read_text())
    subs = json.loads((FIXTURES / f"submissions_{ticker}.json").read_text())
    layout = edgar.income_statement_layout((FIXTURES / f"calculation_{ticker}.xml").read_text())
    company = build_company(edgar.parse_edgar(ticker, cik, subs, facts, layout), _market(ticker), TODAY)
    assert company.historical_years == years
    assert company.projection_years[0] == years[-1] + 1
    result = run_model(company.defaults)
    assert math.isfinite(result.dcf.implied_price) and result.dcf.implied_price > 0
    assert any(w.startswith("Operating income") for w in company.warnings)
    assert any(label == "History: Operating income" and text.startswith("derived")
               for label, _, text in company.sources)
