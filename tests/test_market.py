"""data/market.py: parsing, fallbacks, timeouts and caching with a fake Yahoo source.

Offline, except the one test marked `live` (run with `pytest --live`).
"""

import math
import threading
from datetime import datetime, timezone

import pytest

from data import market
from data.market import MarketClient, MarketValue

AAPL_QUOTE = {"lastPrice": 263.8, "shares": 14_681_000_000, "marketCap": 3.88e12, "currency": "USD"}
AAPL_PROFILE = {"beta": 1.1}
TREASURY_QUOTE = {"lastPrice": 4.25, "currency": "USD"}  # ^TNX is quoted in percent
FIXED_NOW = datetime(2026, 12, 14, 9, 30, tzinfo=timezone.utc)


class FakeSource:
    """Answers from dicts; an Exception value is raised; `block` makes calls hang."""

    def __init__(self, quotes=None, profiles=None, block: threading.Event | None = None):
        self.quotes = {"AAPL": AAPL_QUOTE, market.TREASURY_10Y_SYMBOL: TREASURY_QUOTE} | (quotes or {})
        self.profiles = {"AAPL": AAPL_PROFILE} | (profiles or {})
        self.block = block
        self.calls = []

    def _answer(self, table, symbol):
        self.calls.append(symbol)
        if self.block is not None:
            self.block.wait()
        answer = table.get(symbol, {})
        if isinstance(answer, Exception):
            raise answer
        return answer

    def quote(self, symbol):
        return self._answer(self.quotes, symbol)

    def profile(self, symbol):
        return self._answer(self.profiles, symbol)


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def _client(source=None, **kw):
    kw.setdefault("now", lambda: FIXED_NOW)
    return MarketClient(source or FakeSource(), **kw)


# --- Happy path ----------------------------------------------------------------------------
def test_all_fields_with_units():
    data = _client().get("AAPL")
    assert data.ticker == "AAPL"
    assert data.price == MarketValue(263.8, f"{market.YAHOO}: last price")
    assert data.beta.value == 1.1
    assert data.risk_free_rate.value == pytest.approx(0.0425)  # 4.25 % → decimal
    assert data.shares.value == pytest.approx(14_681)  # millions
    assert data.market_cap.value == pytest.approx(3_880_000)  # $M
    assert data.fetched_at == FIXED_NOW
    assert data.warnings == ()
    assert all(v.ok for v in data.fields.values())


def test_ticker_normalized_like_sec():
    source = FakeSource(quotes={"BRK-B": AAPL_QUOTE}, profiles={"BRK-B": AAPL_PROFILE})
    assert _client(source).get(" brk.b ").ticker == "BRK-B"
    assert "BRK-B" in source.calls


# --- Price: never a fallback ------------------------------------------------------------------
@pytest.mark.parametrize("price", [None, 0, -5, math.nan, math.inf, "n/a"])
def test_bad_price_is_empty_with_a_warning(price):
    value = market.parse_price({"lastPrice": price, "currency": "USD"})
    assert value.value is None
    assert "enter the current price" in value.warning


def test_non_usd_price_rejected():
    value = market.parse_price({"lastPrice": 100.0, "currency": "EUR"})
    assert value.value is None
    assert "EUR" in value.warning


def test_failed_quote_leaves_price_empty_and_says_why():
    data = _client(FakeSource(quotes={"AAPL": KeyError("currentTradingPeriod")})).get("AAPL")
    assert data.price.value is None
    assert data.price.warning.startswith("Yahoo request failed (KeyError)")
    assert data.shares.value is None and data.market_cap.value is None
    assert data.beta.ok and data.risk_free_rate.ok  # independent calls still succeed
    assert any(w.startswith("Price: ") for w in data.warnings)


# --- Beta and risk-free rate: named fallbacks ----------------------------------------------------
@pytest.mark.parametrize("beta", [None, math.nan, 0, -0.3, market.BETA_MAX + 0.1])
def test_bad_beta_falls_back_to_market_beta(beta):
    value = market.parse_beta({"beta": beta})
    assert value.value == market.FALLBACK_BETA
    assert "Check it" in value.warning


def test_low_but_positive_beta_kept():
    assert market.parse_beta({"beta": 0.262}) == MarketValue(0.262, market.parse_beta({"beta": 1}).source)


def test_failed_profile_falls_back_and_says_why():
    data = _client(FakeSource(profiles={"AAPL": RuntimeError("429")})).get("AAPL")
    assert data.beta.value == market.FALLBACK_BETA
    assert data.beta.warning.startswith("Yahoo request failed (RuntimeError); not available")
    assert data.price.ok


@pytest.mark.parametrize("quoted", [None, 0, 42.5, -1])  # 42.5: the old ×10 ^TNX scaling
def test_bad_treasury_yield_falls_back(quoted):
    value = market.parse_risk_free_rate({"lastPrice": quoted})
    assert value.value == market.FALLBACK_RISK_FREE_RATE
    assert "Check today's 10-year yield" in value.warning


def test_failed_treasury_falls_back():
    source = FakeSource(quotes={market.TREASURY_10Y_SYMBOL: ConnectionError()})
    data = _client(source).get("AAPL")
    assert data.risk_free_rate.value == market.FALLBACK_RISK_FREE_RATE
    assert "ConnectionError" in data.risk_free_rate.warning


# --- Timeout ----------------------------------------------------------------------------------------
def test_hung_calls_time_out_without_raising():
    release = threading.Event()
    try:
        data = _client(FakeSource(block=release), timeout_seconds=0.05).get("AAPL")
    finally:
        release.set()  # let the abandoned threads finish
    assert data.price.value is None
    assert "didn't answer within 0.05s" in data.price.warning
    assert data.beta.value == market.FALLBACK_BETA
    assert data.risk_free_rate.value == market.FALLBACK_RISK_FREE_RATE


# --- Cache ------------------------------------------------------------------------------------------
def test_complete_result_cached_until_it_expires():
    source, clock = FakeSource(), FakeClock()
    client = _client(source, clock=clock)
    first = client.get("AAPL")
    assert client.get("aapl") is first  # same symbol after normalisation
    assert len(source.calls) == 3  # quote, profile, ^TNX: once
    clock.now += market.CACHE_MINUTES * market.SECONDS_PER_MINUTE
    assert client.get("AAPL") is not first
    assert len(source.calls) == 6


def test_result_with_warnings_not_cached():
    source = FakeSource(profiles={"AAPL": {}})  # beta missing → fallback → warning
    client = _client(source, clock=FakeClock())
    client.get("AAPL")
    client.get("AAPL")
    assert len(source.calls) == 6  # refetched: a fallback shouldn't stick for 15 minutes


# --- Live (opt-in) ------------------------------------------------------------------------------------
@pytest.mark.live
def test_live_yahoo_apple():
    data = MarketClient().get("AAPL")
    assert data.price.ok and data.price.value > 0, data.warnings
    assert data.risk_free_rate.ok, data.warnings
