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


# --- Any company, not just Apple ------------------------------------------------------

def _run_other() -> AppTest:
    import app
    from tests.fixtures.other_company import other_company

    at = AppTest.from_file(APP_PATH, default_timeout=TIMEOUT_SECONDS)
    at.session_state[app.COMPANY_STATE_KEY] = other_company()
    at.run()
    assert not at.exception, at.exception
    return at


def test_other_company_renders_from_its_own_data():
    from engine.model import run_model
    from tests.fixtures.other_company import N_HIST, SEGMENT_NAME, other_company

    at = _run_other()
    assert not at.error
    assert at.title[0].value.startswith("Other Co. (OTHR)")
    # One segment → one growth expander; no template → no template-mode checkbox.
    assert [e.label for e in at.expander][0] == SEGMENT_NAME
    assert not any(r.key == "growth_1_selected" for r in at.radio)
    assert not any(c.key == "template_mode" for c in at.checkbox)
    # Defaults come from the company (2.5% terminal growth, not Apple's 3%).
    assert at.number_input(key="terminal_growth").value == pytest.approx(2.5)
    expected = run_model(other_company().defaults).dcf.implied_price
    assert _price(at) == pytest.approx(expected, abs=0.005)
    # Tables use the company's years: 4 actuals.
    revenue = next(df.value for df in at.dataframe if SEGMENT_NAME in df.value.index)
    assert [c for c in revenue.columns if c.endswith("A")] == [
        f"{y}A" for y in apple.HISTORICAL_YEARS[-N_HIST:]
    ]


def test_changing_company_resets_inputs():
    import app
    from tests.fixtures.other_company import other_company

    at = _run(mid=lambda a: a.toggle(key="mid_year").set_value(True))
    assert at.toggle(key="mid_year").value
    at.session_state[app.COMPANY_STATE_KEY] = other_company()
    at.run()
    assert not at.exception, at.exception
    assert not at.toggle(key="mid_year").value  # back to the new company's default
    assert at.number_input(key="terminal_growth").value == pytest.approx(2.5)


def test_reset_button_keeps_the_company():
    at = _run_other()
    at.toggle(key="mid_year").set_value(True).run()
    at.button[0].click().run()
    assert not at.toggle(key="mid_year").value
    assert at.title[0].value.startswith("Other Co.")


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


# --- Sensitivity grid ----------------------------------------------------------------

def test_sensitivity_centre_cell_equals_headline():
    at = _run()
    grid = at.table[0].value
    assert grid.shape == (9, 9)
    centre = grid.iat[4, 4]
    assert f"${centre:,.2f}" == next(m for m in at.metric if m.label == "Implied share price").value


def test_sensitivity_steps_from_sidebar():
    at = _run(n=lambda a: a.number_input(key="wacc_n").set_value(2))
    assert at.table[0].value.shape == (5, 9)


def test_sensitivity_frames_mark_base_cell_and_undefined_cells(model):
    import app

    inputs, result = model
    prices, css = app.sensitivity_frames(result)
    grid = result.sensitivity
    assert prices.iat[grid.base_row, grid.base_col] == result.dcf.implied_price
    assert "outline" in css.iat[grid.base_row, grid.base_col]
    assert sum("outline" in c for c in css.to_numpy().ravel()) == 1


def test_upside_color_scale():
    import app

    assert app.upside_color(None) == ""
    assert "#efefef" in app.upside_color(0.0)  # neutral at the current price
    assert "#257de0" in app.upside_color(app.SENSITIVITY_COLOR_CLIP)  # saturated blue
    assert "#257de0" in app.upside_color(2.0)  # clipped
    assert "#ec4647" in app.upside_color(-app.SENSITIVITY_COLOR_CLIP)  # saturated red


def test_sensitivity_undefined_cells_are_blank_and_uncoloured():
    import app
    from engine.model import run_model

    # 2% WACC steps: the bottom rows (0.76%, 2.76%) fall to or below g, where TV is undefined.
    result = run_model(apple.apple_model_inputs(wacc_step=0.02))
    prices, css = app.sensitivity_frames(result)
    undefined = prices.isna()
    assert undefined.to_numpy().any()
    assert all(c == "" for c in css.to_numpy()[undefined.to_numpy()])
