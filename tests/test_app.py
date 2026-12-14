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


# --- Projection tables and bridge ----------------------------------------------------

@pytest.fixture(scope="module")
def model():
    from engine.model import run_model

    inputs = apple.apple_model_inputs()
    return inputs, run_model(inputs)


def _line(lines, label):
    return next(line for line in lines if line.label == label)


def test_tables_and_bridge_render():
    at = _run()
    labels = {tuple(df.value.index) for df in at.dataframe}
    assert any("Unlevered free cash flow" in idx for idx in labels)
    assert any("Equity value" in idx for idx in labels)
    assert len(at.tabs) == 4


def test_input_colouring_follows_template_convention(model):
    import app

    inputs, result = model
    # Reported historicals are inputs; their projections are calculated.
    iphone = _line(app.revenue_lines(inputs, result), "iPhone")
    assert iphone.historical_is_input and not iphone.projected_is_input
    # Assumption rates are inputs in the projection, calculated in history.
    gm = _line(app.operating_lines(inputs, result), "Gross margin")
    assert gm.projected_is_input and not gm.historical_is_input
    # Totals and UFCF are always calculated.
    for lines, label in (
        (app.revenue_lines(inputs, result), "Total net sales"),
        (app.operating_lines(inputs, result), "Operating income (EBIT)"),
        (app.cash_flow_lines(inputs, result), "Unlevered free cash flow"),
    ):
        line = _line(lines, label)
        assert not line.historical_is_input and not line.projected_is_input


def test_table_rows_are_engine_outputs(model):
    import app

    inputs, result = model
    ufcf = _line(app.cash_flow_lines(inputs, result), "Unlevered free cash flow")
    assert ufcf.projected == result.cash_flow.ufcf
    assert ufcf.historical == result.historical_cash_flow.ufcf
    pv = _line(app.discounting_lines(result), "PV of UFCF")
    assert pv.projected == result.dcf.pv_ufcf


def test_sbc_label_follows_toggle(model):
    import app
    from dataclasses import replace
    from engine.model import run_model

    inputs, result = model
    assert any(line.label == "(+) SBC" for line in app.cash_flow_lines(inputs, result))
    off = replace(inputs, include_sbc_addback=False)
    assert any(line.label == "SBC (not added back)" for line in app.cash_flow_lines(off, run_model(off)))
