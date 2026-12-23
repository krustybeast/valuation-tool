"""A stand-in for data.live_company.load_company that uses the recorded fixtures:
KO and MSFT from tests/fixtures/edgar (Yahoo figures from tests/test_live_company.py).
Any other ticker is refused, like an unknown one."""

from data import live_company
from data.edgar import EdgarError

FIXTURE_TICKERS = ("KO", "MSFT")


def fake_load_company(ticker, today=None, price_override=None, **_):
    from tests.test_live_company import TODAY, _edgar, _market

    symbol = ticker.strip().upper()
    if symbol not in FIXTURE_TICKERS:
        raise EdgarError(f"{symbol} is not a ticker in the browser test's fixtures.")
    return live_company.build_company(_edgar(symbol), _market(symbol), TODAY)
