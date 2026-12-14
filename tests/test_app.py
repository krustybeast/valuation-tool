"""Headless tests for app.py (Streamlit AppTest).

These check that the UI is wired to the engine correctly: the app shows the engine's
check values (methodology.md) and each toggle reaches the model. Finance logic itself
is tested in the engine tests.
"""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from tests.fixtures import apple_template as apple

APP_PATH = str(Path(__file__).resolve().parents[1] / "app.py")
TIMEOUT_SECONDS = 30  # first run imports pandas/streamlit; generous to avoid flaky CI


def _run(**changes) -> AppTest:
    at = AppTest.from_file(APP_PATH, default_timeout=TIMEOUT_SECONDS).run()
    for change in changes.values():
        change(at)
    if changes:
        at.run()
    assert not at.exception, at.exception
    return at


def _price(at: AppTest) -> float:
    metric = next(m for m in at.metric if m.label == "Implied share price")
    return float(metric.value.lstrip("$").replace(",", ""))


def test_loads_with_corrected_headline():
    at = _run()
    assert _price(at) == pytest.approx(apple.EXPECTED_IMPLIED_PRICE, abs=0.005)
    upside = next(m for m in at.metric if m.label == "Upside / (downside)")
    assert upside.value == f"{apple.EXPECTED_UPSIDE:+.1%}"
    assert not at.error


def test_mid_year_toggle():
    at = _run(mid=lambda a: a.toggle(key="mid_year").set_value(True))
    assert _price(at) == pytest.approx(apple.EXPECTED_IMPLIED_PRICE_MID_YEAR, abs=0.005)


def test_template_mode():
    at = _run(tmpl=lambda a: a.checkbox(key="template_mode").check())
    assert _price(at) == pytest.approx(apple.EXPECTED_IMPLIED_PRICE_TEMPLATE_MODE, abs=0.005)
    assert any(m.label == "WACC (template override)" for m in at.metric)


def test_sbc_addback_off_lowers_price():
    at = _run(sbc=lambda a: a.toggle(key="sbc_addback").set_value(False))
    assert _price(at) < apple.EXPECTED_IMPLIED_PRICE


def test_scenario_selector_reaches_model():
    # iPhone (segment 0) from Upside to Base: lower growth → lower price.
    at = _run(iphone=lambda a: a.radio(key="growth_0_selected").set_value(2))
    assert _price(at) < apple.EXPECTED_IMPLIED_PRICE


def test_invalid_input_shows_error_not_crash():
    # g = 9% ≥ WACC 8.76%: the engine rejects it; the app shows an error and no stale price.
    at = _run(g=lambda a: a.number_input(key="terminal_growth").set_value(9.0))
    assert at.error
    assert "terminal growth" in at.error[0].value
    assert not any(m.label == "Implied share price" for m in at.metric)
