"""Trading comps: peer multiples, summary statistics, implied share prices.

methodology.md "Trading comps (Phase 4)". Pure: takes numbers, returns numbers.

Peer multiples (LTM; every peer built with the same definitions as the target)
    Market cap  = price × diluted shares
    EV          = market cap + debt − cash             (the DCF bridge run backwards)
    EV/Revenue  = EV / LTM revenue
    EV/EBITDA   = EV / LTM EBITDA                     (EBITDA = operating income + D&A)
    P/E         = market cap / LTM net income         (= price / EPS on the same share count)

NM ("not meaningful"): a multiple is NM if its denominator ≤ 0, its numerator ≤ 0
(negative EV), or it exceeds the cap for that multiple. So no negative multiple is
ever used. NM multiples are shown but never enter the statistics.

Statistics, per multiple, over included peers with a meaningful value
    min, 25th percentile, median, 75th percentile, max
    Quartiles: statistics.quantiles(method="inclusive") = Excel QUARTILE.INC.
    Fewer than MIN_PEERS_FOR_STATS values → no statistics ("too few peers").

Implied price (target's LTM metric × peer multiple)
    EV multiples: EV = multiple × metric → Equity = EV + cash − debt → ÷ diluted shares
    P/E:          Equity = multiple × net income → ÷ diluted shares
    Not applicable if the target's metric ≤ 0 (a multiple of a loss means nothing).
    Range = 25th–75th percentile; the median is the midpoint marker.

Units: $M; shares in millions; $ per share; multiples in x.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass

from engine.dcf import (
    EquityBridgeInputs,
    enterprise_value_from_market,
    equity_value_from_ev,
    market_capitalisation,
    price_per_share,
    upside,
)

# --- Multiples -------------------------------------------------------------------------
EV_REVENUE = "EV/Revenue"
EV_EBITDA = "EV/EBITDA"
PE = "P/E"
MULTIPLES = (EV_REVENUE, EV_EBITDA, PE)  # display order

# NM caps (approved): above these a multiple reflects depressed earnings or bad data,
# not how the market prices the business. A multiple equal to the cap is kept.
NM_CAP = {
    EV_REVENUE: 30.0,  # even high-growth software rarely trades above ~30x sales
    EV_EBITDA: 100.0,
    PE: 100.0,
}
# Quartiles of 1–2 numbers mean nothing; 3 is the smallest set with a middle value.
MIN_PEERS_FOR_STATS = 3
QUARTILES = 4  # statistics.quantiles(n=4) → 25th, 50th, 75th percentiles
QUANTILE_METHOD = "inclusive"  # = Excel QUARTILE.INC / PERCENTILE.INC

# Statistic labels, in display order. The implied range is P25 → P75.
MIN, P25, MEDIAN, P75, MAX = "Min", "25th percentile", "Median", "75th percentile", "Max"
STATISTICS = (MIN, P25, MEDIAN, P75, MAX)


# --- Inputs ---------------------------------------------------------------------------
@dataclass(frozen=True)
class LtmMetrics:
    """Last-twelve-months figures, $M. Any sign allowed: losses make a multiple NM."""

    revenue: float
    ebitda: float  # operating income + D&A
    net_income: float  # attributable to the parent

    def __post_init__(self) -> None:
        for name in ("revenue", "ebitda", "net_income"):
            value = float(getattr(self, name))
            if not math.isfinite(value):
                raise ValueError(f"LTM {name} must be a finite number")
            object.__setattr__(self, name, value)

    def metric(self, multiple: str) -> float:
        """The denominator for `multiple`."""
        return {EV_REVENUE: self.revenue, EV_EBITDA: self.ebitda, PE: self.net_income}[multiple]


@dataclass(frozen=True)
class CompanyMetrics:
    """One company (a peer or the target): its market data and LTM figures.

    `market` is the equity bridge: cash, debt, diluted shares, current price — the same
    definitions as the DCF, so peer EVs and the target's bridge use one set of rules.
    """

    ticker: str
    market: EquityBridgeInputs
    ltm: LtmMetrics
    included: bool = True  # peers only: the user's include / exclude choice

    def __post_init__(self) -> None:
        ticker = self.ticker.strip().upper()
        if not ticker:
            raise ValueError("Ticker must not be empty")
        object.__setattr__(self, "ticker", ticker)


# --- Results --------------------------------------------------------------------------
@dataclass(frozen=True)
class MultipleValue:
    value: float | None  # the raw ratio; None if the denominator is 0
    nm_reason: str | None = None  # set when NM

    @property
    def meaningful(self) -> bool:
        return self.nm_reason is None


@dataclass(frozen=True)
class PeerResult:
    ticker: str
    included: bool
    market_cap: float
    enterprise_value: float
    multiples: dict[str, MultipleValue]  # keyed by MULTIPLES


@dataclass(frozen=True)
class MultipleStats:
    n: int  # meaningful multiples from included peers
    values: dict[str, float] | None  # keyed by STATISTICS; None if too few peers
    reason: str | None = None  # why `values` is None


@dataclass(frozen=True)
class ImpliedValuation:
    target_metric: float  # the target's LTM denominator, $M
    prices: dict[str, float] | None  # implied $/share keyed by STATISTICS
    upsides: dict[str, float] | None  # implied / current − 1, keyed by STATISTICS
    reason: str | None = None  # why there is no implied price

    @property
    def low(self) -> float | None:
        return self.prices[P25] if self.prices else None

    @property
    def mid(self) -> float | None:
        return self.prices[MEDIAN] if self.prices else None

    @property
    def high(self) -> float | None:
        return self.prices[P75] if self.prices else None


@dataclass(frozen=True)
class CompsResult:
    target: PeerResult  # the target's own multiples, for comparison (never in the stats)
    peers: tuple[PeerResult, ...]
    stats: dict[str, MultipleStats]  # keyed by MULTIPLES
    implied: dict[str, ImpliedValuation]  # keyed by MULTIPLES


# --- Calculations ---------------------------------------------------------------------
def multiple_value(multiple: str, numerator: float, denominator: float) -> MultipleValue:
    """One multiple with the NM rules applied."""
    if denominator <= 0:
        what = {EV_REVENUE: "revenue", EV_EBITDA: "EBITDA", PE: "net income"}[multiple]
        value = numerator / denominator if denominator else None
        return MultipleValue(value, f"LTM {what} ≤ 0")
    value = numerator / denominator
    if numerator <= 0:
        return MultipleValue(value, "negative EV (cash exceeds market cap + debt)")
    if value > NM_CAP[multiple]:
        return MultipleValue(value, f"above the {NM_CAP[multiple]:g}x cap")
    return MultipleValue(value)


def company_multiples(company: CompanyMetrics) -> PeerResult:
    """Market cap, EV and the three LTM multiples for one company."""
    market_cap = market_capitalisation(company.market)
    ev = enterprise_value_from_market(company.market)
    numerators = {EV_REVENUE: ev, EV_EBITDA: ev, PE: market_cap}
    return PeerResult(
        ticker=company.ticker,
        included=company.included,
        market_cap=market_cap,
        enterprise_value=ev,
        multiples={
            m: multiple_value(m, numerators[m], company.ltm.metric(m)) for m in MULTIPLES
        },
    )


def summary_stats(values: Sequence[float]) -> MultipleStats:
    """Min / 25th / median / 75th / max (Excel QUARTILE.INC), or a reason there are none."""
    data = sorted(float(v) for v in values)
    if any(not math.isfinite(v) for v in data):
        raise ValueError("Multiples must be finite numbers")
    if len(data) < MIN_PEERS_FOR_STATS:
        return MultipleStats(
            len(data), None,
            f"too few peers: {len(data)} meaningful multiple(s), need {MIN_PEERS_FOR_STATS}",
        )
    p25, median, p75 = statistics.quantiles(data, n=QUARTILES, method=QUANTILE_METHOD)
    return MultipleStats(
        len(data), {MIN: data[0], P25: p25, MEDIAN: median, P75: p75, MAX: data[-1]}
    )


def implied_price(multiple: str, multiple_value_x: float, target: CompanyMetrics) -> float:
    """Target price at one peer multiple. EV multiples go through the DCF's bridge."""
    metric = target.ltm.metric(multiple)
    if multiple == PE:
        equity = multiple_value_x * metric
    else:
        equity = equity_value_from_ev(multiple_value_x * metric, target.market)
    return price_per_share(equity, target.market)


def implied_valuation(
    multiple: str, stats: MultipleStats, target: CompanyMetrics
) -> ImpliedValuation:
    metric = target.ltm.metric(multiple)
    if metric <= 0:
        return ImpliedValuation(metric, None, None, f"{target.ticker}'s LTM metric is ≤ 0")
    if stats.values is None:
        return ImpliedValuation(metric, None, None, stats.reason)
    prices = {s: implied_price(multiple, x, target) for s, x in stats.values.items()}
    upsides = {s: upside(p, target.market) for s, p in prices.items()}
    return ImpliedValuation(metric, prices, upsides)


def run_comps(target: CompanyMetrics, peers: Sequence[CompanyMetrics]) -> CompsResult:
    """Peer multiples → statistics → the target's implied price range."""
    tickers = [p.ticker for p in peers]
    duplicates = sorted({t for t in tickers if tickers.count(t) > 1})
    if duplicates:
        raise ValueError(f"Duplicate peer ticker(s): {', '.join(duplicates)}")
    if target.ticker in tickers:
        raise ValueError(f"{target.ticker} is the target; it can't be its own peer")

    peer_results = tuple(company_multiples(p) for p in peers)
    stats = {
        m: summary_stats([
            p.multiples[m].value for p in peer_results
            if p.included and p.multiples[m].meaningful
        ])
        for m in MULTIPLES
    }
    return CompsResult(
        target=company_multiples(target),
        peers=peer_results,
        stats=stats,
        implied={m: implied_valuation(m, stats[m], target) for m in MULTIPLES},
    )
