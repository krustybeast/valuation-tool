"""data/market.py: parsing, fallbacks, timeouts and caching with a fake Yahoo source.

Offline, except the one test marked `live` (run with `pytest --live`).
"""

import math
import statistics
import threading
from datetime import datetime, timezone

import pytest

from data import market
from data.market import MarketClient, MarketValue

AAPL_QUOTE = {"lastPrice": 263.8, "shares": 14_681_000_000, "marketCap": 3.88e12, "currency": "USD"}
AAPL_PROFILE = {"beta": 1.1}
TREASURY_QUOTE = {"lastPrice": 4.25, "currency": "USD"}  # ^TNX is quoted in percent
FIXED_NOW = datetime(2026, 12, 14, 9, 30, tzinfo=timezone.utc)
CURRENT_MONTH = "2026-12"  # FIXED_NOW's month: unfinished, so never used in a beta


def _months_back(n: int, last: str = "2026-11") -> list[str]:
    """n consecutive "YYYY-MM" labels ending at `last`, oldest first."""
    year, mon = map(int, last.split("-"))
    out = []
    for _ in range(n):
        out.append(f"{year:04d}-{mon:02d}")
        year, mon = (year - 1, 12) if mon == 1 else (year, mon - 1)
    return out[::-1]


def _closes(returns: list[float], start: float = 100.0, last: str = "2026-11") -> dict[str, float]:
    """Month-end closes that produce `returns`, ending at `last` (len(returns) + 1 prices)."""
    prices = [start]
    for r in returns:
        prices.append(prices[-1] * (1 + r))
    return dict(zip(_months_back(len(prices), last), prices))


# Index returns that wander (no pattern a bug could hide behind), 72 months of them.
INDEX_RETURNS = [0.03 * math.sin(1.7 * i) + 0.01 * math.cos(0.6 * i) for i in range(72)]
NOISE = [0.004 * math.cos(2.3 * i) for i in range(72)]
STOCK_RETURNS = [0.002 + 1.3 * m + e for m, e in zip(INDEX_RETURNS, NOISE)]


class FakeSource:
    """Answers from dicts; an Exception value is raised; `block` makes calls hang."""

    def __init__(self, quotes=None, profiles=None, block: threading.Event | None = None, histories=None):
        self.quotes = {"AAPL": AAPL_QUOTE, market.TREASURY_10Y_SYMBOL: TREASURY_QUOTE} | (quotes or {})
        self.profiles = {"AAPL": AAPL_PROFILE} | (profiles or {})
        self.histories = {
            "AAPL": _closes(STOCK_RETURNS), market.BETA_INDEX_SYMBOL: _closes(INDEX_RETURNS),
        } | (histories or {})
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

    def monthly_closes(self, symbol):
        return self._answer(self.histories, symbol)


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
    yahoo = market.parse_beta({"beta": 1})
    assert market.parse_beta({"beta": 0.262}) == MarketValue(
        0.262, yahoo.source, short_source=market.BETA_SHORT_YAHOO
    )


def test_failed_profile_calculates_beta_and_says_why():
    data = _client(FakeSource(profiles={"AAPL": RuntimeError("429")})).get("AAPL")
    assert data.beta.ok
    assert data.beta.source.startswith("Calculated (Yahoo request failed (RuntimeError))")
    assert data.price.ok


def test_failed_profile_and_history_falls_back_and_says_why():
    source = FakeSource(profiles={"AAPL": RuntimeError("429")}, histories={"AAPL": RuntimeError("429")})
    data = _client(source).get("AAPL")
    assert data.beta.value == market.FALLBACK_BETA
    assert data.beta.warning.startswith("Yahoo request failed (RuntimeError); price history")
    assert data.beta.short_source == market.BETA_SHORT_FALLBACK


# --- Calculated beta (Yahoo's profile has none) --------------------------------------------------
def _expected_beta(stock_returns, index_returns):
    """Independent check: statistics' sample covariance / sample variance."""
    return statistics.covariance(stock_returns, index_returns) / statistics.variance(index_returns)


def test_regression_beta_is_the_ols_slope_of_the_last_60_returns():
    beta, n = market.regression_beta(_closes(STOCK_RETURNS), _closes(INDEX_RETURNS), CURRENT_MONTH)
    assert n == market.BETA_LOOKBACK_MONTHS
    last = slice(-market.BETA_LOOKBACK_MONTHS, None)
    assert beta == pytest.approx(_expected_beta(STOCK_RETURNS[last], INDEX_RETURNS[last]), rel=1e-12)
    assert beta == pytest.approx(1.3, abs=0.05)  # the slope the series were built with


def test_exact_linear_relation_gives_its_slope():
    stock = [0.01 + 1.5 * m for m in INDEX_RETURNS[:40]]
    beta, n = market.regression_beta(_closes(stock), _closes(INDEX_RETURNS[:40]), CURRENT_MONTH)
    assert (round(beta, 12), n) == (1.5, 40)


def test_unfinished_current_month_is_dropped():
    stock, index = _closes(STOCK_RETURNS[:50]), _closes(INDEX_RETURNS[:50])
    with_partial = stock | {CURRENT_MONTH: stock["2026-11"] * 3}, index | {CURRENT_MONTH: index["2026-11"]}
    assert market.regression_beta(*with_partial, CURRENT_MONTH) == market.regression_beta(stock, index, CURRENT_MONTH)


def test_month_gaps_are_not_turned_into_multi_month_returns():
    stock, index = _closes(STOCK_RETURNS[:50]), _closes(INDEX_RETURNS[:50])
    gap = sorted(stock)[25]
    del stock[gap]  # missing month: the two returns either side of it are lost
    _, n = market.regression_beta(stock, index, CURRENT_MONTH)
    assert n == 48


def test_only_months_in_both_series_are_used():
    stock = _closes(STOCK_RETURNS[:40])
    index = _closes(INDEX_RETURNS)  # longer: extra index months are ignored
    _, n = market.regression_beta(stock, index, CURRENT_MONTH)
    assert n == 40


@pytest.mark.parametrize("months, ok", [(market.BETA_MIN_MONTHS, True), (market.BETA_MIN_MONTHS - 1, False)])
def test_needs_at_least_36_monthly_returns(months, ok):
    value = market.calculated_beta(
        _closes(STOCK_RETURNS[:months]), _closes(INDEX_RETURNS[:months]), CURRENT_MONTH, "Yahoo has no beta"
    )
    if ok:
        assert value.ok and value.value == pytest.approx(1.3, abs=0.1)
        assert f"OLS slope of {months} monthly price returns" in value.source
    else:
        assert value.value == market.FALLBACK_BETA
        assert value.warning.startswith(
            f"Yahoo has no beta; too little price history to calculate one ({months} monthly returns, need 36)"
        )
        assert "Check it" in value.warning


def test_calculated_beta_outside_range_falls_back():
    stock = [-0.8 * m for m in INDEX_RETURNS[:40]]  # negative beta
    value = market.calculated_beta(_closes(stock), _closes(INDEX_RETURNS[:40]), CURRENT_MONTH, "Yahoo has no beta")
    assert value.value == market.FALLBACK_BETA
    assert "calculated beta -0.80 is outside" in value.warning


def test_flat_index_gives_no_beta():
    beta, _ = market.regression_beta(_closes(STOCK_RETURNS[:40]), _closes([0.0] * 40), CURRENT_MONTH)
    assert beta is None


@pytest.mark.parametrize("profile, why", [
    ({}, "Yahoo has no beta"),
    ({"beta": 9.0}, "Yahoo's beta 9.00 is outside (0, 5]"),
])
def test_client_calculates_beta_when_yahoos_is_unusable(profile, why):
    source = FakeSource(profiles={"AAPL": profile})
    data = _client(source).get("AAPL")
    assert data.beta.ok and data.warnings == ()
    assert data.beta.value == pytest.approx(market.regression_beta(
        source.histories["AAPL"], source.histories[market.BETA_INDEX_SYMBOL], CURRENT_MONTH)[0])
    assert data.beta.source.startswith(f"Calculated ({why}): OLS slope of 60 monthly price returns")
    assert "^GSPC" in data.beta.source
    assert data.beta.short_source == market.BETA_SHORT_CALCULATED
    assert {"AAPL", market.BETA_INDEX_SYMBOL} <= set(source.calls)


def test_yahoos_beta_used_without_fetching_history():
    source = FakeSource()
    data = _client(source).get("AAPL")
    assert data.beta.value == 1.1 and data.beta.short_source == market.BETA_SHORT_YAHOO
    assert market.BETA_INDEX_SYMBOL not in source.calls


def test_short_history_keeps_the_fallback_warning():
    source = FakeSource(profiles={"AAPL": {}}, histories={"AAPL": _closes(STOCK_RETURNS[:20])})
    data = _client(source).get("AAPL")
    assert data.beta.value == market.FALLBACK_BETA
    assert any(w.startswith("Beta: Yahoo has no beta; too little price history") for w in data.warnings)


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
    source = FakeSource(quotes={market.TREASURY_10Y_SYMBOL: {}})  # no yield → fallback → warning
    client = _client(source, clock=FakeClock())
    client.get("AAPL")
    client.get("AAPL")
    assert len(source.calls) == 6  # refetched: a fallback shouldn't stick for 15 minutes


def test_calculated_beta_is_cached_like_any_complete_result():
    source = FakeSource(profiles={"AAPL": {}})
    client = _client(source, clock=FakeClock())
    first = client.get("AAPL")
    assert client.get("AAPL") is first
    assert len(source.calls) == 5  # quote, profile, ^TNX, AAPL history, ^GSPC history


# --- Live (opt-in) ------------------------------------------------------------------------------------
@pytest.mark.live
def test_live_yahoo_apple():
    data = MarketClient().get("AAPL")
    assert data.price.ok and data.price.value > 0, data.warnings
    assert data.risk_free_rate.ok, data.warnings


@pytest.mark.live
@pytest.mark.parametrize("ticker", ["MSFT", "KO", "AAPL"])
def test_live_calculated_beta_close_to_yahoos(ticker):
    """The calculated beta should land near Yahoo's own (same window, index and frequency)."""
    source = market.YFinanceSource()
    yahoo = market.parse_beta(source.profile(ticker))
    month = f"{datetime.now(timezone.utc):%Y-%m}"
    beta, n = market.regression_beta(
        source.monthly_closes(ticker), source.monthly_closes(market.BETA_INDEX_SYMBOL), month
    )
    assert n == market.BETA_LOOKBACK_MONTHS
    if yahoo.ok:
        assert beta == pytest.approx(yahoo.value, abs=0.10)  # matched to ±0.001 on 2026-12-23
