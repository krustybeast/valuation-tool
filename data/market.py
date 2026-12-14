"""Market data from Yahoo Finance via yfinance (Phase 3): price, beta, risk-free rate.

yfinance is an unofficial scraper: it breaks, throttles and hangs. So nothing here
raises to the UI. Every field is a MarketValue: a value (or None), where it came from,
and a warning when the value is missing or a named fallback. Each Yahoo call runs with
a timeout, and complete results are cached in memory for a short time.

What each field is used for (defaults are set in step 4, engine/defaults.py):
- price: the bridge's current price. **No fallback**: a missing price stays empty and
  the user types it (the engine rejects price ≤ 0 with a clear message).
- beta: CAPM. Yahoo's is a raw 5-year monthly beta vs the S&P 500 (not Bloomberg's
  adjusted beta). Fallback 1.0.
- risk-free rate: the 10-year US Treasury yield (^TNX). Fallback 4.25%.
- shares and market cap: reference only. The bridge uses EDGAR's diluted share count,
  and the WACC's equity value is price × that count (approved), so both use the same
  shares. Yahoo's figures are shown beside them as a cross-check.

Units: $ per share, $M for market cap, millions of shares, rates as decimals.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from typing import Protocol

from data.edgar import normalize_ticker

# --- Configuration -------------------------------------------------------------------
FETCH_TIMEOUT_SECONDS = 10.0  # per Yahoo call; a hung call is abandoned, not awaited
CACHE_MINUTES = 15  # prices move, but refetching on every app rerun invites throttling
SECONDS_PER_MINUTE = 60
UNITS_PER_MILLION = 1e6  # $ → $M, shares → millions
EXPECTED_CURRENCY = "USD"  # EDGAR filers on US exchanges; a non-USD quote is the wrong listing

TREASURY_10Y_SYMBOL = "^TNX"  # CBOE 10-year Treasury yield index, quoted in percent (4.25 = 4.25%)
PERCENT = 100.0
# A yield outside this range is bad data (e.g. an old ×10 quote of 42.5), not a market move.
RISK_FREE_RATE_RANGE = (0.0, 0.15)
# Fallbacks, each used with a warning:
FALLBACK_RISK_FREE_RATE = 0.0425  # the Apple template's Rf (methodology.md §10)
FALLBACK_BETA = 1.0  # the market's beta: assumes average systematic risk
# A beta ≤ 0 makes the cost of equity ≤ Rf, which a DCF can't defend; above this cap it's
# almost certainly bad data. Either way, the fallback is used.
BETA_MAX = 5.0

YAHOO = "Yahoo Finance (yfinance)"


# --- Results ---------------------------------------------------------------------------
@dataclass(frozen=True)
class MarketValue:
    value: float | None
    source: str
    warning: str | None = None  # set when the value is missing or a fallback

    @property
    def ok(self) -> bool:
        return self.warning is None


@dataclass(frozen=True)
class MarketData:
    ticker: str
    price: MarketValue  # $ per share
    beta: MarketValue
    risk_free_rate: MarketValue  # decimal
    shares: MarketValue  # millions, Yahoo's basic count (reference)
    market_cap: MarketValue  # $M, Yahoo's (reference)
    fetched_at: datetime  # UTC

    @property
    def fields(self) -> dict[str, MarketValue]:
        return {
            "Price": self.price, "Beta": self.beta, "Risk-free rate": self.risk_free_rate,
            "Shares (Yahoo)": self.shares, "Market cap (Yahoo)": self.market_cap,
        }

    @property
    def warnings(self) -> tuple[str, ...]:
        return tuple(f"{label}: {v.warning}" for label, v in self.fields.items() if v.warning)


# --- Yahoo access (replaceable in tests) ---------------------------------------------------
class QuoteSource(Protocol):
    def quote(self, symbol: str) -> Mapping:
        """lastPrice, shares, marketCap, currency (yfinance fast_info keys)."""

    def profile(self, symbol: str) -> Mapping:
        """At least `beta` (yfinance info)."""


QUOTE_KEYS = ("lastPrice", "shares", "marketCap", "currency")


class YFinanceSource:
    """The real source. Reads every key inside the call, because fast_info is lazy:
    its network requests happen on key access, and they must run under the timeout."""

    def quote(self, symbol: str) -> Mapping:
        import yfinance as yf  # imported here: slow to import, and only needed live

        info = yf.Ticker(symbol).fast_info
        return {key: info.get(key) for key in QUOTE_KEYS}

    def profile(self, symbol: str) -> Mapping:
        import yfinance as yf

        return dict(yf.Ticker(symbol).info or {})


# --- Parsing (pure) --------------------------------------------------------------------------
def _finite(x) -> float | None:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def parse_price(quote: Mapping) -> MarketValue:
    source = f"{YAHOO}: last price"
    price = _finite(quote.get("lastPrice"))
    currency = quote.get("currency")
    if currency and currency != EXPECTED_CURRENCY:
        return MarketValue(None, source, f"quoted in {currency}, not {EXPECTED_CURRENCY}; enter the price")
    if price is None or price <= 0:
        return MarketValue(None, source, "not available; enter the current price")
    return MarketValue(price, source)


def parse_beta(profile: Mapping) -> MarketValue:
    beta = _finite(profile.get("beta"))
    if beta is None:
        return _beta_fallback("not available")
    if not 0 < beta <= BETA_MAX:
        return _beta_fallback(f"Yahoo's {beta:.2f} is outside (0, {BETA_MAX:g}]")
    return MarketValue(beta, f"{YAHOO}: 5-year monthly beta vs S&P 500 (raw, unadjusted)")


def _beta_fallback(reason: str) -> MarketValue:
    return MarketValue(
        FALLBACK_BETA, "fallback: market beta",
        f"{reason}; using {FALLBACK_BETA:g} (the market's beta). Check it.",
    )


def parse_risk_free_rate(quote: Mapping) -> MarketValue:
    quoted = _finite(quote.get("lastPrice"))
    low, high = RISK_FREE_RATE_RANGE
    if quoted is not None and low < quoted / PERCENT <= high:
        return MarketValue(quoted / PERCENT, f"{YAHOO}: 10-year US Treasury yield ({TREASURY_10Y_SYMBOL})")
    reason = "not available" if quoted is None else f"{TREASURY_10Y_SYMBOL} quote {quoted:g} looks wrong"
    return _risk_free_fallback(reason)


def _risk_free_fallback(reason: str) -> MarketValue:
    return MarketValue(
        FALLBACK_RISK_FREE_RATE, "fallback: the Apple template's 10-year Treasury yield",
        f"{reason}; using {FALLBACK_RISK_FREE_RATE:.2%}. Check today's 10-year yield.",
    )


def parse_millions(quote: Mapping, key: str, what: str) -> MarketValue:
    value = _finite(quote.get(key))
    source = f"{YAHOO}: {what} (reference only)"
    if value is None or value <= 0:
        return MarketValue(None, source, "not available (reference only, not used)")
    return MarketValue(value / UNITS_PER_MILLION, source)


# --- Fetching ----------------------------------------------------------------------------------
class MarketClient:
    """Yahoo fetcher with a per-call timeout and a short in-memory cache.

    Only complete results (no warnings) are cached, so a failed or partial fetch is
    retried on the next request instead of being served stale for CACHE_MINUTES.
    """

    def __init__(
        self,
        source: QuoteSource | None = None,
        timeout_seconds: float = FETCH_TIMEOUT_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self.source = source or YFinanceSource()
        self.timeout_seconds = timeout_seconds
        self._clock, self._now = clock, now
        self._cache: dict[str, tuple[float, MarketData]] = {}
        # A call that hangs past its timeout keeps running in its thread; we just stop waiting.
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="yahoo")

    def get(self, ticker: str) -> MarketData:
        symbol = normalize_ticker(ticker)
        cached = self._cache.get(symbol)
        if cached and self._clock() - cached[0] < CACHE_MINUTES * SECONDS_PER_MINUTE:
            return cached[1]

        # The three calls are independent: run them in parallel, each with its timeout.
        quote_job = self._pool.submit(self.source.quote, symbol)
        profile_job = self._pool.submit(self.source.profile, symbol)
        treasury_job = self._pool.submit(self.source.quote, TREASURY_10Y_SYMBOL)
        quote, quote_error = self._result(quote_job)
        profile, profile_error = self._result(profile_job)
        treasury, treasury_error = self._result(treasury_job)

        def failed(error: str, value: MarketValue) -> MarketValue:
            """Keep a fallback value, but say why it was needed."""
            return MarketValue(value.value, value.source, "; ".join(filter(None, (error, value.warning))))

        price = parse_price(quote)
        shares = parse_millions(quote, "shares", "shares outstanding")
        market_cap = parse_millions(quote, "marketCap", "market cap")
        if quote_error:
            price, shares, market_cap = (failed(quote_error, v) for v in (price, shares, market_cap))
        beta = failed(profile_error, parse_beta(profile)) if profile_error else parse_beta(profile)
        rf = parse_risk_free_rate(treasury)
        if treasury_error:
            rf = failed(treasury_error, rf)

        data = MarketData(
            ticker=symbol, price=price, beta=beta, risk_free_rate=rf,
            shares=shares, market_cap=market_cap, fetched_at=self._now(),
        )
        if not data.warnings:
            self._cache[symbol] = (self._clock(), data)
        return data

    def _result(self, job) -> tuple[Mapping, str | None]:
        """(data, None) or ({}, a short reason). Never raises."""
        try:
            return job.result(timeout=self.timeout_seconds) or {}, None
        except FutureTimeout:
            return {}, f"Yahoo didn't answer within {self.timeout_seconds:g}s"
        except Exception as err:  # yfinance raises anything from KeyError to HTTP errors
            return {}, f"Yahoo request failed ({type(err).__name__})"


@lru_cache(maxsize=1)
def default_client() -> MarketClient:
    """One shared client per process, so the cache is shared."""
    return MarketClient()


def load_market(ticker: str, client: MarketClient | None = None) -> MarketData:
    """Price, beta and risk-free rate for a ticker. Never raises for data problems."""
    return (client or default_client()).get(ticker)
