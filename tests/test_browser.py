"""Browser test (Playwright): switching company resets every sidebar input.

AppTest can't catch this bug class. In a real browser a widget whose key is unchanged
keeps its identity, and the frontend sends its old value back even after the key is
deleted from session_state. So a newly loaded ticker was valued with the previous
company's cash, debt, shares, price, WACC inputs and terminal growth, and Reset did
nothing. The fix (app.widget_key) puts a generation counter in every sidebar key.

Runs only with `pytest --browser` (needs requirements-dev.txt, and Chromium from
`playwright install chromium` or a local Google Chrome). Offline: the app runs through
tests/browser/fake_live_app.py, which loads KO and MSFT from the recorded fixtures.
"""

import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
import requests

pytestmark = pytest.mark.browser
sync_api = pytest.importorskip("playwright.sync_api", reason="dev dependency: pip install -r requirements-dev.txt")

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "tests" / "browser" / "fake_live_app.py"
START_TIMEOUT_SECONDS = 60
UI_TIMEOUT_MS = 30_000  # a company load or a rerun, generous for slow CI machines
VIEWPORT = {"width": 1400, "height": 1000}

CASH = "Cash & equivalents ($M)"
PRICE = "Current share price ($)"
SHARES_PATTERN = r"shares \(millions\)"  # "Basic shares" for Apple, "Diluted shares" for live


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server():
    port = _free_port()
    env = os.environ | {"PYTHONPATH": str(ROOT)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "streamlit", "run", str(APP), "--server.headless=true",
         f"--server.port={port}", "--browser.gatherUsageStats=false"],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )
    url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    while True:
        try:
            if requests.get(f"{url}/_stcore/health", timeout=1).ok:
                break
        except requests.RequestException:
            pass
        if proc.poll() is not None or time.monotonic() > deadline:
            proc.kill()
            pytest.fail(f"Streamlit didn't start: {proc.stderr.read().decode()[-2000:]}")
        time.sleep(0.25)
    yield url
    proc.terminate()
    proc.wait(timeout=10)


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except sync_api.Error:
            try:
                b = p.chromium.launch(channel="chrome")  # a local Google Chrome
            except sync_api.Error:
                pytest.skip("no browser: run `playwright install chromium`")
        yield b
        b.close()


def _expected(company) -> dict[str, str]:
    """The sidebar's text for cash, price and shares (the inputs' own formats)."""
    b = company.defaults.bridge
    return {"cash": f"{b.cash:.0f}", "price": f"{b.current_price:.2f}", "shares": f"{b.diluted_shares:.0f}"}


def _field(page, name):
    """A sidebar number input by its label (role, so help buttons don't match too)."""
    return page.get_by_role("spinbutton", name=name, exact=isinstance(name, str))


def _check(page, company, title_start: str) -> None:
    expect = sync_api.expect
    title = page.get_by_role("heading", level=1).filter(has_text="DCF valuation")
    expect(title).to_contain_text(title_start, timeout=UI_TIMEOUT_MS)
    want = _expected(company)
    for name, key in ((CASH, "cash"), (PRICE, "price"), (re.compile(SHARES_PATTERN), "shares")):
        field = _field(page, name)
        # During a rerun Streamlit keeps the old generation's widget on screen until the
        # run ends; wait for the run to finish (one widget left) before reading it.
        expect(field).to_have_count(1, timeout=UI_TIMEOUT_MS)
        expect(field).to_have_value(want[key], timeout=UI_TIMEOUT_MS)


def _load(page, ticker: str) -> None:
    box = page.get_by_placeholder("e.g. MSFT")
    box.fill(ticker)
    page.get_by_role("button", name="Load", exact=True).click()


def test_company_switch_and_reset_refill_the_sidebar(server, browser):
    from data.apple_example import apple_company
    from tests.browser.fake_loader import fake_load_company

    apple, ko, msft = apple_company(), fake_load_company("KO"), fake_load_company("MSFT")
    # The three must differ, or the checks below couldn't tell them apart.
    assert len({tuple(_expected(c).values()) for c in (apple, ko, msft)}) == 3

    page = browser.new_page(viewport=VIEWPORT)
    page.goto(server)
    _check(page, apple, "Apple Inc. (AAPL)")

    page.get_by_text("Live ticker (SEC + Yahoo)").click()
    _load(page, "KO")
    _check(page, ko, "COCA COLA CO (KO)")  # not Apple's figures

    _load(page, "MSFT")
    _check(page, msft, "MICROSOFT CORP (MSFT)")  # not KO's figures

    # Edit: the typed values must stick on the same company...
    for label, value in ((CASH, "12345"), (PRICE, "1.00")):
        field = _field(page, label)
        field.fill(value)
        field.press("Enter")
        sync_api.expect(field).to_have_value(value, timeout=UI_TIMEOUT_MS)
    page.wait_for_timeout(1000)  # let the rerun finish before resetting
    sync_api.expect(_field(page, CASH)).to_have_value("12345", timeout=UI_TIMEOUT_MS)

    # ...and Reset must bring back MSFT's defaults.
    page.get_by_role("button", name="Reset to MSFT defaults").click()
    _check(page, msft, "MICROSOFT CORP (MSFT)")

    page.get_by_text("Apple example (template)").click()
    _check(page, apple, "Apple Inc. (AAPL)")  # not MSFT's figures
    page.close()
