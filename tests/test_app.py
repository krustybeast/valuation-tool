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


def _w(at: AppTest, name: str) -> str:
    """A sidebar input's key in the app's current generation (see app.widget_key)."""
    import app
    try:
        generation = at.session_state[app.GENERATION_KEY]
    except KeyError:
        generation = 0
    return f"{name}{app.WIDGET_KEY_SEPARATOR}{generation}"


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


def test_headline_ev_is_compact_and_labels_short():
    at = _run()
    ev = next(m for m in at.metric if m.label == "Enterprise value")
    assert ev.value == "$3.06T"
    labels = {m.label for m in at.metric}
    assert {"TV % of EV", "TV / EBITDA"} <= labels


@pytest.mark.parametrize("millions, shown", [
    (3_061_522, "$3.06T"),
    (1_000_000, "$1.00T"),
    (304_210, "$304.2B"),
    (8_450, "$8.4B"),  # 8.45 rounds half to even in Python's format
    (1_000, "$1.0B"),
    (950, "$950M"),
    (-12_300, "-$12.3B"),
])
def test_compact_money(millions, shown):
    import app
    assert app._compact_money(millions) == shown


def test_mid_year_toggle():
    at = _run(mid=lambda a: a.toggle(key=_w(a, "mid_year")).set_value(True))
    assert _price(at) == pytest.approx(apple.EXPECTED_IMPLIED_PRICE_MID_YEAR, abs=0.005)


def test_template_mode():
    at = _run(tmpl=lambda a: a.checkbox(key=_w(a, "template_mode")).check())
    assert _price(at) == pytest.approx(apple.EXPECTED_IMPLIED_PRICE_TEMPLATE_MODE, abs=0.005)
    assert any(m.label == "WACC (template override)" for m in at.metric)


def test_sbc_addback_off_lowers_price():
    at = _run(sbc=lambda a: a.toggle(key=_w(a, "sbc_addback")).set_value(False))
    assert _price(at) < apple.EXPECTED_IMPLIED_PRICE


def test_scenario_selector_reaches_model():
    # iPhone (segment 0) from Upside to Base: lower growth → lower price.
    at = _run(iphone=lambda a: a.radio(key=_w(a, "growth_0_selected")).set_value(2))
    assert _price(at) < apple.EXPECTED_IMPLIED_PRICE


def test_invalid_input_shows_error_not_crash():
    # g = 9% ≥ WACC 8.76%: the engine rejects it; the app shows an error and no stale price.
    at = _run(g=lambda a: a.number_input(key=_w(a, "terminal_growth")).set_value(9.0))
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


def _bridge_index(at: AppTest) -> list[str]:
    return list(next(df.value for df in at.dataframe if "Equity value" in df.value.index).index)


def test_apple_shares_labelled_basic():
    # The template's 14,681m is a basic count: labelled as such, number unchanged.
    at = _run()
    assert at.number_input(key=_w(at, "shares")).label == "Basic shares (millions)"
    assert at.number_input(key=_w(at, "shares")).value == apple.DILUTED_SHARES
    assert "÷ Basic shares (m)" in _bridge_index(at)


def test_other_company_shares_labelled_diluted():
    at = _run_other()
    assert at.number_input(key=_w(at, "shares")).label == "Diluted shares (millions)"
    assert "÷ Diluted shares (m)" in _bridge_index(at)


def test_other_company_renders_from_its_own_data():
    from engine.model import run_model
    from tests.fixtures.other_company import N_HIST, SEGMENT_NAME, other_company

    at = _run_other()
    assert not at.error
    assert at.title[0].value.startswith("Other Co. (OTHR)")
    # One segment → one growth expander; no template → no template-mode checkbox.
    assert [e.label for e in at.expander][0] == SEGMENT_NAME
    assert not any(r.key.startswith("growth_1_selected__g") for r in at.radio)
    assert not any(c.key.startswith("template_mode__g") for c in at.checkbox)
    # Defaults come from the company (2.5% terminal growth, not Apple's 3%).
    assert at.number_input(key=_w(at, "terminal_growth")).value == pytest.approx(2.5)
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

    at = _run(mid=lambda a: a.toggle(key=_w(a, "mid_year")).set_value(True))
    assert at.toggle(key=_w(at, "mid_year")).value
    at.session_state[app.COMPANY_STATE_KEY] = other_company()
    at.run()
    assert not at.exception, at.exception
    assert not at.toggle(key=_w(at, "mid_year")).value  # back to the new company's default
    assert at.number_input(key=_w(at, "terminal_growth")).value == pytest.approx(2.5)


def test_reset_button_keeps_the_company():
    at = _run_other()
    at.toggle(key=_w(at, "mid_year")).set_value(True).run()
    at.button[0].click().run()
    assert not at.toggle(key=_w(at, "mid_year")).value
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
    at = _run(n=lambda a: a.number_input(key=_w(a, "wacc_n")).set_value(2))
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


# --- Company picker (live tickers, with the loader faked) ---------------------------------------
def _ko_company():
    from data.live_company import build_company
    from tests.test_live_company import TODAY, _edgar, _market

    return build_company(_edgar("KO"), _market("KO"), TODAY)


@pytest.fixture
def fake_loader(monkeypatch):
    """Replace the network loader; records the tickers asked for."""
    from data import live_company

    calls = []

    def load(ticker, price_override=None, **_):
        calls.append((ticker, price_override))
        if ticker.strip().upper() == "JPM":
            from data.edgar import EdgarError
            raise EdgarError("JPMORGAN CHASE & CO is a financial company (SIC 6021).")
        return _ko_company()

    monkeypatch.setattr(live_company, "load_company", load)
    return calls


def _live(at: AppTest) -> AppTest:
    at.radio(key="loader_source").set_value("Live ticker (SEC + Yahoo)").run()
    return at


def _load(at: AppTest, ticker: str) -> AppTest:
    at.text_input(key="loader_ticker").input(ticker)
    next(b for b in at.button if b.label == "Load").click().run()
    assert not at.exception, at.exception
    return at


def test_picker_defaults_to_apple_example():
    at = _run()
    assert at.radio(key="loader_source").value == "Apple example (template)"
    assert not at.text_input  # no ticker form until "Live ticker" is chosen


def test_live_mode_keeps_apple_until_a_ticker_is_loaded(fake_loader):
    at = _live(_run())
    assert "Apple Inc." in at.title[0].value
    assert any("Enter a US ticker" in i.value for i in at.sidebar.info)
    assert fake_loader == []


def test_loading_a_ticker_values_it(fake_loader):
    at = _load(_live(_run()), "ko")
    ko = _ko_company()
    assert at.title[0].value == "COCA COLA CO (KO): DCF valuation"
    assert fake_loader == [("ko", None)]
    from engine.model import run_model
    assert _price(at) == pytest.approx(run_model(ko.defaults).dcf.implied_price, abs=0.005)
    assert at.number_input(key=_w(at, "beta")).value == pytest.approx(ko.defaults.wacc_inputs.beta)
    assert any("Raw beta (Yahoo" in c.value for c in at.sidebar.caption)
    assert any(e.label.startswith("Data sources and checks") for e in at.expander)
    assert len(at.warning) == len(ko.warnings) + 1  # each check, plus the notice under the headline
    assert not at.checkbox  # no template mode for live tickers


def test_sources_panel_collapsed_below_headline_with_notice(fake_loader):
    at = _load(_live(_run()), "ko")
    n = len(_ko_company().warnings)
    panel = next(e for e in at.expander if e.label.startswith("Data sources and checks"))
    assert panel.label == f"Data sources and checks ({n} to check)"
    assert panel.proto.expanded is False
    notice = at.warning[0]
    assert notice.value == f'{n} data items to check: see "Data sources and checks" below.'
    # Order on the page: headline metrics, then the notice, then the panel.
    order = [type(el).__name__ + ":" + str(getattr(el, "label", getattr(el, "value", "")))
             for el in at.main]
    metric = max(i for i, s in enumerate(order) if s.startswith("Metric:"))
    notice_at = next(i for i, s in enumerate(order) if s.startswith("Warning:") and "data items to check" in s)
    panel_at = next(i for i, s in enumerate(order) if s.startswith("Expander:Data sources"))
    assert metric < notice_at < panel_at


def test_beta_caption_names_its_source(fake_loader):
    at = _load(_live(_run()), "ko")
    assert any(c.value.startswith("Raw beta (Yahoo, 5-year monthly): 0.26.") for c in at.sidebar.caption)


def test_apple_example_has_no_checks_notice():
    at = _run()
    assert not any("to check" in w.value for w in at.warning)
    assert not any(e.label.startswith("Data sources") for e in at.expander)


def test_load_resets_inputs_to_the_new_defaults(fake_loader):
    at = _live(_run())
    at.number_input(key=_w(at, "beta")).set_value(2.0).run()
    _load(at, "KO")
    assert at.number_input(key=_w(at, "beta")).value == pytest.approx(_ko_company().defaults.wacc_inputs.beta)


def test_load_error_shown_and_current_company_kept(fake_loader):
    at = _load(_live(_run()), "JPM")
    assert any("financial company" in e.value for e in at.sidebar.error)
    still = "Not loaded. The page still shows Apple Inc. (AAPL); its figures are unchanged."
    assert any(still in e.value for e in at.sidebar.error)
    assert any(w.value == "Couldn't load JPM. " + still.removeprefix("Not loaded. ") for w in at.main.warning)
    assert "Apple Inc." in at.title[0].value
    assert _price(at) == pytest.approx(apple.EXPECTED_IMPLIED_PRICE, abs=0.005)


def test_refused_ticker_names_the_live_company_still_shown(fake_loader):
    at = _load(_load(_live(_run()), "KO"), "JPM")
    assert any("The page still shows COCA COLA CO (KO)" in e.value for e in at.sidebar.error)
    assert at.title[0].value.startswith("COCA COLA CO (KO)")


def test_single_segment_has_no_duplicate_total_rows():
    import app
    from engine.model import run_model

    ko = _ko_company()
    labels = [line.label for line in app.revenue_lines(ko.defaults, run_model(ko.defaults))]
    assert labels == ["Total revenue", "Total revenue growth"]


def test_multi_segment_keeps_total_rows(model):
    import app

    labels = [line.label for line in app.revenue_lines(*model)]
    assert "Total net sales" in labels and "Total growth" in labels


def test_tables_show_blank_not_none_for_missing_cells():
    at = _run()
    revenue = next(df.value for df in at.dataframe if "iPhone growth" in df.value.index)
    first_year = revenue.columns[0]
    assert revenue.loc["iPhone growth", first_year] == ""  # no prior year to grow from
    for df in at.dataframe:
        cells = df.value.astype(str).to_numpy().ravel()
        assert not any(c in ("None", "nan", "NaN") for c in cells), list(df.value.index)[:3]


def test_switching_back_to_apple_and_to_live_again(fake_loader):
    at = _load(_live(_run()), "KO")
    at.radio(key="loader_source").set_value("Apple example (template)").run()
    assert _price(at) == pytest.approx(apple.EXPECTED_IMPLIED_PRICE, abs=0.005)
    _live(at)
    assert at.title[0].value.startswith("COCA COLA CO")
    assert len(fake_loader) == 1  # restored from session, not reloaded


def test_price_override_passed_to_loader(fake_loader):
    at = _live(_run())
    at.number_input(key="loader_price").set_value(90.0)
    _load(at, "KO")
    assert fake_loader == [("KO", 90.0)]


def test_terminal_value_table_title_sits_over_the_label_column():
    # A long header over the narrow value column was cut off at about 1200px.
    import app

    at = _run()
    table = next(df.value for df in at.dataframe if "Terminal growth (g)" in df.value.index)
    assert table.index.name == app.TERMINAL_TABLE_TITLE == "Terminal value"
    assert list(table.columns) == [app.TERMINAL_VALUE_COLUMN]


def test_waterfall_axis_names_are_short_and_hover_names_full():
    import json

    at = _run()
    chart = json.loads(at.get("plotly_chart")[0].proto.spec)["data"][0]
    assert chart["x"] == ["PV of<br>UFCF", "PV of<br>TV", "EV", "Cash", "Debt", "Equity"]
    assert chart["hovertext"] == [
        "PV of UFCF", "PV of terminal value", "Enterprise value", "Cash", "Debt", "Equity value"]
    assert all(len(part) <= 6 for name in chart["x"] for part in name.split("<br>"))
