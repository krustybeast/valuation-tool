"""Tests for engine/comps.py on a hand-calculated synthetic peer set.

Target T: price $50, 100m shares, cash 500, debt 1,500 → market cap 5,000, EV 6,000.
LTM revenue 2,000, EBITDA 500, net income 250 → 3.0x / 12.0x / 20.0x.

Peer  price shares cash debt | mcap   EV   | rev  EBITDA  NI  | EV/Rev EV/EBITDA  P/E
A      20    100   200  200  | 2,000 2,000 | 1,000  250   100 |  2.0     8.0     20.0
B      30    100     0 1,000 | 3,000 4,000 | 1,000  400   200 |  4.0    10.0     15.0
C      10    200   500    0  | 2,000 1,500 | 1,500  125    80 |  1.0    12.0     25.0
D      40     50   100  100  | 2,000 2,000 |   400  100   −50 |  5.0    20.0     NM (NI < 0)
E      25    100     0  500  | 2,500 3,000 | 1,000   20    10 |  3.0   150 NM    250 NM (caps)
F      15    100     0    0  | 1,500 1,500 |   500  −10    50 |  3.0    NM (≤0)  30.0

Quartiles (Excel QUARTILE.INC: position (n − 1) × q, linear interpolation):
EV/Revenue [1, 2, 3, 3, 4, 5]: 1 / 2.25 / 3 / 3.75 / 5
EV/EBITDA  [8, 10, 12, 20]:    8 / 9.5 / 11 / 14 / 20
P/E        [15, 20, 25, 30]:   15 / 18.75 / 22.5 / 26.25 / 30

Implied prices for T (EV → + 500 − 1,500 → ÷ 100; P/E: × 250 ÷ 100):
EV/Revenue × 2,000: 2.25 → $35.00, 3 → $50.00, 3.75 → $65.00
EV/EBITDA × 500:    9.5 → $37.50, 11 → $45.00, 14 → $60.00
P/E × 250:          18.75 → $46.875, 22.5 → $56.25, 26.25 → $65.625
"""

import pytest

from engine.comps import (
    EV_EBITDA,
    EV_REVENUE,
    MAX,
    MEDIAN,
    MIN,
    MIN_PEERS_FOR_STATS,
    NM_CAP,
    P25,
    P75,
    PE,
    CompanyMetrics,
    LtmMetrics,
    company_multiples,
    multiple_value,
    run_comps,
    summary_stats,
)
from engine.dcf import EquityBridgeInputs, equity_value_from_ev, price_per_share


def company(ticker, price, shares, cash, debt, revenue, ebitda, net_income, included=True):
    return CompanyMetrics(
        ticker,
        EquityBridgeInputs(cash=cash, debt=debt, diluted_shares=shares, current_price=price),
        LtmMetrics(revenue=revenue, ebitda=ebitda, net_income=net_income),
        included,
    )


TARGET = company("T", 50, 100, 500, 1500, 2000, 500, 250)
PEERS = {
    "A": dict(price=20, shares=100, cash=200, debt=200, revenue=1000, ebitda=250, net_income=100),
    "B": dict(price=30, shares=100, cash=0, debt=1000, revenue=1000, ebitda=400, net_income=200),
    "C": dict(price=10, shares=200, cash=500, debt=0, revenue=1500, ebitda=125, net_income=80),
    "D": dict(price=40, shares=50, cash=100, debt=100, revenue=400, ebitda=100, net_income=-50),
    "E": dict(price=25, shares=100, cash=0, debt=500, revenue=1000, ebitda=20, net_income=10),
    "F": dict(price=15, shares=100, cash=0, debt=0, revenue=500, ebitda=-10, net_income=50),
}


def peers(excluded=()):
    return [company(t, **kw, included=t not in excluded) for t, kw in PEERS.items()]


@pytest.fixture(scope="module")
def result():
    return run_comps(TARGET, peers())


# --- Peer multiples -------------------------------------------------------------------
EXPECTED_MULTIPLES = {  # None = NM
    "A": (2.0, 8.0, 20.0),
    "B": (4.0, 10.0, 15.0),
    "C": (1.0, 12.0, 25.0),
    "D": (5.0, 20.0, None),
    "E": (3.0, None, None),
    "F": (3.0, None, 30.0),
}


@pytest.mark.parametrize("ticker", list(PEERS))
def test_peer_multiples(result, ticker):
    peer = next(p for p in result.peers if p.ticker == ticker)
    for m, expected in zip((EV_REVENUE, EV_EBITDA, PE), EXPECTED_MULTIPLES[ticker]):
        mv = peer.multiples[m]
        if expected is None:
            assert not mv.meaningful
        else:
            assert mv.meaningful and mv.value == pytest.approx(expected)


def test_market_cap_and_ev(result):
    b = next(p for p in result.peers if p.ticker == "B")
    assert b.market_cap == pytest.approx(3000)
    assert b.enterprise_value == pytest.approx(4000)


def test_target_multiples_shown_for_comparison(result):
    t = result.target
    assert (t.market_cap, t.enterprise_value) == pytest.approx((5000, 6000))
    assert [t.multiples[m].value for m in (EV_REVENUE, EV_EBITDA, PE)] == pytest.approx([3, 12, 20])


# --- NM rules -------------------------------------------------------------------------
def test_negative_denominator_is_nm_and_keeps_raw_value():
    mv = multiple_value(PE, 2000, -50)
    assert not mv.meaningful and mv.value == pytest.approx(-40) and "≤ 0" in mv.nm_reason


def test_zero_denominator_is_nm_without_value():
    mv = multiple_value(EV_EBITDA, 1000, 0)
    assert not mv.meaningful and mv.value is None


def test_negative_ev_is_nm():
    net_cash = company("N", 10, 100, 1500, 0, 1000, 100, 50)  # EV = 1,000 − 1,500 = −500
    r = company_multiples(net_cash)
    assert r.enterprise_value == pytest.approx(-500)
    assert not r.multiples[EV_REVENUE].meaningful
    assert not r.multiples[EV_EBITDA].meaningful
    assert "negative EV" in r.multiples[EV_REVENUE].nm_reason
    assert r.multiples[PE].value == pytest.approx(20)  # P/E uses market cap, unaffected


@pytest.mark.parametrize("m", [EV_REVENUE, EV_EBITDA, PE])
def test_cap_is_inclusive(m):
    cap = NM_CAP[m]
    assert multiple_value(m, cap * 10, 10).meaningful
    above = multiple_value(m, cap * 10 + 1, 10)
    assert not above.meaningful and "cap" in above.nm_reason


def test_approved_caps():
    assert NM_CAP == {EV_REVENUE: 30.0, EV_EBITDA: 100.0, PE: 100.0}


# --- Statistics -----------------------------------------------------------------------
EXPECTED_STATS = {
    EV_REVENUE: (6, 1.0, 2.25, 3.0, 3.75, 5.0),
    EV_EBITDA: (4, 8.0, 9.5, 11.0, 14.0, 20.0),
    PE: (4, 15.0, 18.75, 22.5, 26.25, 30.0),
}


@pytest.mark.parametrize("m", list(EXPECTED_STATS))
def test_stats_match_excel_quartile_inc(result, m):
    n, *values = EXPECTED_STATS[m]
    s = result.stats[m]
    assert s.n == n
    assert [s.values[k] for k in (MIN, P25, MEDIAN, P75, MAX)] == pytest.approx(values)


def test_odd_count_quartiles():
    s = summary_stats([12, 8, 10])  # sorted [8, 10, 12]: positions 0.5, 1, 1.5
    assert [s.values[k] for k in (MIN, P25, MEDIAN, P75, MAX)] == pytest.approx([8, 9, 10, 11, 12])


def test_too_few_peers():
    assert MIN_PEERS_FOR_STATS == 3
    s = summary_stats([8, 10])
    assert s.values is None and s.n == 2 and "too few" in s.reason


def test_excluded_peer_leaves_stats_but_stays_in_table():
    r = run_comps(TARGET, peers(excluded=("C",)))
    assert len(r.peers) == 6
    c = next(p for p in r.peers if p.ticker == "C")
    assert not c.included and c.multiples[EV_EBITDA].value == pytest.approx(12)
    s = r.stats[EV_EBITDA]  # [8, 10, 20]
    assert s.n == 3
    assert [s.values[k] for k in (MIN, P25, MEDIAN, P75, MAX)] == pytest.approx([8, 9, 10, 15, 20])


def test_excluding_below_minimum_removes_implied_price():
    r = run_comps(TARGET, peers(excluded=("C", "D")))  # EV/EBITDA: [8, 10]
    assert r.stats[EV_EBITDA].values is None
    assert r.implied[EV_EBITDA].prices is None and "too few" in r.implied[EV_EBITDA].reason
    assert r.implied[EV_REVENUE].prices is not None  # other multiples unaffected


def test_no_peers():
    r = run_comps(TARGET, [])
    assert all(s.n == 0 and s.values is None for s in r.stats.values())


# --- Implied prices -------------------------------------------------------------------
EXPECTED_PRICES = {  # 25th, median, 75th
    EV_REVENUE: (35.0, 50.0, 65.0),
    EV_EBITDA: (37.5, 45.0, 60.0),
    PE: (46.875, 56.25, 65.625),
}


@pytest.mark.parametrize("m", list(EXPECTED_PRICES))
def test_implied_price_range(result, m):
    iv = result.implied[m]
    assert (iv.low, iv.mid, iv.high) == pytest.approx(EXPECTED_PRICES[m])
    assert iv.upsides[P25] == pytest.approx(iv.low / 50 - 1)


def test_implied_at_min_and_max(result):
    iv = result.implied[EV_EBITDA]  # 8x → 4,000 − 1,000 = $30; 20x → 10,000 − 1,000 = $90
    assert (iv.prices[MIN], iv.prices[MAX]) == pytest.approx((30.0, 90.0))


def test_ev_multiples_use_the_dcf_bridge(result):
    """The comps price is the DCF bridge applied to multiple × metric."""
    iv = result.implied[EV_REVENUE]
    ev = result.stats[EV_REVENUE].values[MEDIAN] * TARGET.ltm.revenue
    expected = price_per_share(equity_value_from_ev(ev, TARGET.market), TARGET.market)
    assert iv.mid == pytest.approx(expected)


def test_round_trip_clones_return_current_price():
    """Peers identical to the target must value it at exactly its own price."""
    clones = [
        CompanyMetrics(t, TARGET.market, TARGET.ltm) for t in ("X1", "X2", "X3")
    ]
    r = run_comps(TARGET, clones)
    for m in (EV_REVENUE, EV_EBITDA, PE):
        assert list(r.implied[m].prices.values()) == pytest.approx([50.0] * 5)
        assert list(r.implied[m].upsides.values()) == pytest.approx([0.0] * 5)


def test_target_with_loss_has_no_pe_price():
    loss_target = company("T", 50, 100, 500, 1500, 2000, 500, -10)
    r = run_comps(loss_target, peers())
    assert r.implied[PE].prices is None and "≤ 0" in r.implied[PE].reason
    assert r.implied[EV_EBITDA].prices is not None


# --- Validation -----------------------------------------------------------------------
def test_duplicate_peers_rejected():
    with pytest.raises(ValueError, match="Duplicate"):
        run_comps(TARGET, [company("a", 1, 1, 0, 0, 1, 1, 1), company("A ", 1, 1, 0, 0, 1, 1, 1)])


def test_target_cannot_be_its_own_peer():
    with pytest.raises(ValueError, match="own peer"):
        run_comps(TARGET, [company("t", 1, 1, 0, 0, 1, 1, 1)])


def test_empty_ticker_rejected():
    with pytest.raises(ValueError, match="Ticker"):
        company(" ", 1, 1, 0, 0, 1, 1, 1)


@pytest.mark.parametrize("field", ["revenue", "ebitda", "net_income"])
def test_non_finite_ltm_rejected(field):
    values = {"revenue": 1.0, "ebitda": 1.0, "net_income": 1.0} | {field: float("nan")}
    with pytest.raises(ValueError, match="finite"):
        LtmMetrics(**values)


def test_bad_market_data_rejected_by_bridge():
    with pytest.raises(ValueError, match="shares"):
        company("Z", 10, 0, 0, 0, 1, 1, 1)
    with pytest.raises(ValueError, match="price"):
        company("Z", 0, 10, 0, 0, 1, 1, 1)
