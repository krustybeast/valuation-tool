"""Streamlit UI for the DCF. UI only: no finance maths here.

The sidebar collects raw values (rates typed in percent). They are then turned into
engine dataclasses and valued with one engine.model.run_model() call. All validation
lives in the engine: any ValueError is shown as an error and the page stops, so it
never shows stale or half-calculated numbers.

Run with:  .venv/bin/streamlit run app.py
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from data import apple_example as apple
from engine.cash_flow import DEFAULT_INCLUDE_SBC_ADDBACK, CashFlowAssumptions
from engine.dcf import DEFAULT_MID_YEAR_CONVENTION, EquityBridgeInputs, fiscal_year_end_after
from engine.model import ModelInputs, ModelResult, run_model
from engine.operating import OperatingAssumptions
from engine.revenue import Segment
from engine.scenarios import Scenario, ScenarioRow
from engine.sensitivity import (
    DEFAULT_GROWTH_STEP,
    DEFAULT_GROWTH_STEPS_EACH_SIDE,
    DEFAULT_WACC_STEP,
    DEFAULT_WACC_STEPS_EACH_SIDE,
)
from engine.wacc import WaccInputs

# --- Display constants -----------------------------------------------------------
COMPANY_NAME = "Apple Inc."
TICKER = "AAPL"
PERCENT = 100.0  # rates are typed in percent in the UI (7.0 = 7%); the engine takes decimals
CASES = ("Upside", "Base", "Downside")  # column order matches Scenario 1, 2, 3
YEAR_LABELS = [str(y) for y in apple.PROJECTION_YEARS]
ONE_DAY = timedelta(days=1)  # the valuation date must fall before the first projected year end
# Keeps the sensitivity grid at most 17 × 17, still readable on screen.
MAX_SENSITIVITY_STEPS_EACH_SIDE = 8
PCT_FORMAT = "%.2f"  # two decimals: Rf is 4.25%
PCT_STEP = 0.1  # +/- buttons on percent inputs, in percentage points

# "Other projections" editor: column → (help text, Apple default row as decimals).
OTHER_LINES = {
    "Tax": ("Tax rate, % of EBIT (unlevered taxes)", apple.TAX_RATE),
    "D&A": ("D&A, % of revenue (added back)", apple.DA_PCT),
    "SBC": ("SBC, % of revenue (added back if the toggle is on)", apple.SBC_PCT),
    "Capex": ("Capex, % of revenue (subtracted)", apple.CAPEX_PCT),
    "WC": (
        "Cash from working capital, % of the CHANGE in revenue. "
        "+ = cash inflow (added to UFCF); negative = growth consumes cash",
        apple.WC_PCT,
    ),
    "R&D": ("R&D, % of OpEx. Display only: SG&A = OpEx − R&D", apple.RD_SHARE_OF_OPEX),
}


# --- Raw sidebar values ------------------------------------------------------------
@dataclass
class ScenarioLine:
    label: str
    table: pd.DataFrame  # years × Upside/Base/Downside, in percent
    selected: int


@dataclass
class RawInputs:
    growth: list[ScenarioLine]  # one per segment, same order as apple.HISTORICAL_SEGMENT_REVENUE
    gross_margin: ScenarioLine
    operating_margin: ScenarioLine
    other: pd.DataFrame  # years × OTHER_LINES, in percent
    risk_free_rate: float
    equity_risk_premium: float
    beta: float
    pre_tax_cost_of_debt: float
    wacc_tax_rate: float
    market_cap: float
    terminal_growth: float
    valuation_date: date
    mid_year: bool
    cash: float
    debt: float
    diluted_shares: float
    current_price: float
    include_sbc_addback: bool
    template_mode: bool
    template_wacc: float
    wacc_step: float
    wacc_steps_each_side: int
    growth_step: float
    growth_steps_each_side: int


def _pct(values) -> list[float]:
    """Decimals → percent, for display."""
    return [v * PERCENT for v in values]


def _decimals(table: pd.DataFrame, column: str, label: str) -> tuple[float, ...]:
    """Percent column → decimals. Rejects empty cells (the engine would see NaN)."""
    if table[column].isna().any():
        raise ValueError(f"{label}: every year needs a value (a cell is empty)")
    return tuple(float(v) / PERCENT for v in table[column])


def _pct_input(
    label: str, default: float, key: str, help: str | None = None, disabled: bool = False
) -> float:
    """A percent number input with a decimal default; returns the typed percent."""
    return st.number_input(
        label, value=default * PERCENT, step=PCT_STEP, format=PCT_FORMAT, key=key, help=help,
        disabled=disabled,
    )


def _scenario_line(label: str, key: str, scenarios: dict) -> ScenarioLine:
    """Selector + years × cases editor for one scenario line, inside its own expander."""
    options = [s.value for s in Scenario]
    with st.expander(label):
        selected = st.radio(
            "Scenario",
            options=options,
            index=options.index(int(scenarios["selected"])),
            format_func=lambda v: Scenario(v).name.title(),
            horizontal=True,
            key=f"{key}_selected",
        )
        default = pd.DataFrame(
            {case: _pct(scenarios[case.lower()]) for case in CASES}, index=YEAR_LABELS
        )
        default.index.name = "Year"
        table = st.data_editor(
            default,
            key=f"{key}_table",
            num_rows="fixed",
            column_config={
                case: st.column_config.NumberColumn(case, format=PCT_FORMAT, step=PCT_STEP)
                for case in CASES
            },
        )
    return ScenarioLine(label=label, table=table, selected=selected)


def _reset() -> None:
    st.session_state.clear()


def sidebar() -> tuple[RawInputs, st.delta_generator.DeltaGenerator]:
    """Draw every input. Returns the raw values and a container for the WACC build."""
    sb = st.sidebar
    sb.title("Assumptions")
    sb.button("Reset to Apple defaults", on_click=_reset, width="stretch")
    sb.caption("Rates in %. $M unless stated. Each line has its own scenario selector.")

    with sb:
        st.subheader("Revenue growth")
        growth = [
            _scenario_line(name, f"growth_{i}", apple.GROWTH_SCENARIOS[name])
            for i, name in enumerate(apple.HISTORICAL_SEGMENT_REVENUE)
        ]

        st.subheader("Margins (% of revenue)")
        gross_margin = _scenario_line("Gross margin", "gross_margin", apple.GROSS_MARGIN_SCENARIOS)
        operating_margin = _scenario_line(
            "Operating margin (drives EBIT)", "operating_margin", apple.OPERATING_MARGIN_SCENARIOS
        )

        st.subheader("Other projections")
        with st.expander("Tax, D&A, SBC, capex, WC, R&D split"):
            st.caption("Single case (no scenarios), as in the template.")
            default = pd.DataFrame(
                {col: _pct(row) for col, (_, row) in OTHER_LINES.items()}, index=YEAR_LABELS
            )
            default.index.name = "Year"
            other = st.data_editor(
                default,
                key="other_table",
                num_rows="fixed",
                column_config={
                    col: st.column_config.NumberColumn(col, help=text, format=PCT_FORMAT, step=PCT_STEP)
                    for col, (text, _) in OTHER_LINES.items()
                },
            )

        st.subheader("WACC")
        with st.expander("Cost of capital", expanded=True):
            rf = _pct_input("Risk-free rate (%)", apple.RISK_FREE_RATE, "rf", "10-year US Treasury yield")
            erp = _pct_input("Equity risk premium (%)", apple.EQUITY_RISK_PREMIUM, "erp")
            beta = st.number_input("Levered beta", value=apple.BETA, step=0.05, format="%.2f", key="beta")
            kd = _pct_input(
                "Pre-tax cost of debt (%)", apple.PRE_TAX_COST_OF_DEBT, "kd",
                "Template uses the bond coupon; the current yield to maturity is more correct",
            )
            wacc_tax = _pct_input(
                "Tax rate for the debt shield (%)", apple.WACC_TAX_RATE, "wacc_tax",
                "One rate for one constant WACC; separate from the year-by-year projection tax row",
            )
            market_cap = st.number_input(
                "Market cap ($M)", value=float(apple.MARKET_CAP), step=10_000.0, format="%.0f",
                key="market_cap",
            )
            st.caption(
                "Market cap is its own input (not price × diluted shares), so the weights "
                "match the template's $3.88T. Debt for the weights is the balance-sheet debt below."
            )
            wacc_box = st.container()

        st.subheader("Terminal value and timing")
        g = _pct_input("Terminal growth (%)", apple.TERMINAL_GROWTH, "terminal_growth", "Gordon growth g")
        valuation_date = st.date_input(
            "Valuation date",
            value=apple.FY25_END,
            min_value=apple.FY25_END,
            max_value=fiscal_year_end_after(apple.FY25_END) - ONE_DAY,
            key="valuation_date",
            help="Defaults to the FY25 year end (no stub). A later date discounts a stub period for FY26.",
        )
        mid_year = st.toggle(
            "Mid-year convention", value=DEFAULT_MID_YEAR_CONVENTION, key="mid_year",
            help="Discount each year's cash flow from mid-year. The Gordon TV moves to N − 0.5 with it.",
        )

        st.subheader("Balance sheet and market")
        cash = st.number_input("Cash & equivalents ($M)", value=float(apple.CASH), step=1_000.0, format="%.0f", key="cash")
        debt = st.number_input(
            "Total debt ($M)", value=float(apple.TOTAL_DEBT), step=1_000.0, format="%.0f", key="debt",
            help="One figure for both the WACC weights and the equity bridge",
        )
        shares = st.number_input(
            "Diluted shares (millions)", value=float(apple.DILUTED_SHARES), step=10.0, format="%.0f",
            key="shares",
        )
        price = st.number_input(
            "Current share price ($)", value=apple.CURRENT_PRICE, step=1.0, format="%.2f", key="price"
        )

        st.subheader("Options")
        sbc = st.toggle("Add back SBC", value=DEFAULT_INCLUDE_SBC_ADDBACK, key="sbc_addback")
        st.caption(
            "⚠️ Debatable. SBC is non-cash but dilutes shareholders; critics (e.g. Damodaran) "
            "treat it as a cash cost. Off = SBC is not added back to UFCF."
        )
        template_mode = st.checkbox("Template mode (use the template's WACC)", key="template_mode")
        template_wacc = _pct_input(
            "Template WACC (%)", apple.TEMPLATE_WACC, "template_wacc",
            "The template's (Rf + ERP) × β figure. Reproduces its $196.8 price.",
            disabled=not template_mode,
        )
        st.caption("Template mode only swaps the WACC. The correct-CAPM build above is still shown.")
        with st.expander("Sensitivity grid steps"):
            wacc_step = _pct_input("WACC step (%)", DEFAULT_WACC_STEP, "wacc_step")
            wacc_n = st.number_input(
                "WACC steps each side", value=DEFAULT_WACC_STEPS_EACH_SIDE, min_value=0,
                max_value=MAX_SENSITIVITY_STEPS_EACH_SIDE, key="wacc_n",
            )
            growth_step = _pct_input("Terminal growth step (%)", DEFAULT_GROWTH_STEP, "growth_step")
            growth_n = st.number_input(
                "Growth steps each side", value=DEFAULT_GROWTH_STEPS_EACH_SIDE, min_value=0,
                max_value=MAX_SENSITIVITY_STEPS_EACH_SIDE, key="growth_n",
            )

    raw = RawInputs(
        growth=growth,
        gross_margin=gross_margin,
        operating_margin=operating_margin,
        other=other,
        risk_free_rate=rf,
        equity_risk_premium=erp,
        beta=beta,
        pre_tax_cost_of_debt=kd,
        wacc_tax_rate=wacc_tax,
        market_cap=market_cap,
        terminal_growth=g,
        valuation_date=valuation_date,
        mid_year=mid_year,
        cash=cash,
        debt=debt,
        diluted_shares=shares,
        current_price=price,
        include_sbc_addback=sbc,
        template_mode=template_mode,
        template_wacc=template_wacc,
        wacc_step=wacc_step,
        wacc_steps_each_side=int(wacc_n),
        growth_step=growth_step,
        growth_steps_each_side=int(growth_n),
    )
    return raw, wacc_box


# --- Raw values → engine inputs (unit conversion only) -------------------------------
def _scenario_row(line: ScenarioLine) -> ScenarioRow:
    rows = [_decimals(line.table, case, f"{line.label} ({case})") for case in CASES]
    return ScenarioRow(*rows, selected=line.selected)


def build_model_inputs(raw: RawInputs) -> ModelInputs:
    """Build the engine dataclasses. Raises ValueError (from the engine) on invalid input."""
    segments = [
        Segment(name=name, historical=history, growth=_scenario_row(line))
        for (name, history), line in zip(apple.HISTORICAL_SEGMENT_REVENUE.items(), raw.growth)
    ]
    other = {col: _decimals(raw.other, col, OTHER_LINES[col][0]) for col in OTHER_LINES}
    return ModelInputs(
        segments=segments,
        operating=OperatingAssumptions(
            gross_margin=_scenario_row(raw.gross_margin),
            operating_margin=_scenario_row(raw.operating_margin),
            rd_share_of_opex=other["R&D"],
            tax_rate=other["Tax"],
        ),
        cash_flow=CashFlowAssumptions(
            da_pct_of_revenue=other["D&A"],
            sbc_pct_of_revenue=other["SBC"],
            wc_pct_of_revenue_change=other["WC"],
            capex_pct_of_revenue=other["Capex"],
        ),
        historicals=apple.apple_historicals(),
        wacc_inputs=WaccInputs(
            risk_free_rate=raw.risk_free_rate / PERCENT,
            equity_risk_premium=raw.equity_risk_premium / PERCENT,
            beta=raw.beta,
            pre_tax_cost_of_debt=raw.pre_tax_cost_of_debt / PERCENT,
            tax_rate=raw.wacc_tax_rate / PERCENT,
            equity_value=raw.market_cap,
            debt_value=raw.debt,
        ),
        bridge=EquityBridgeInputs(
            cash=raw.cash,
            debt=raw.debt,
            diluted_shares=raw.diluted_shares,
            current_price=raw.current_price,
        ),
        terminal_growth=raw.terminal_growth / PERCENT,
        last_fiscal_year_end=apple.FY25_END,
        valuation_date=raw.valuation_date,
        mid_year_convention=raw.mid_year,
        include_sbc_addback=raw.include_sbc_addback,
        wacc_override=raw.template_wacc / PERCENT if raw.template_mode else None,
        wacc_step=raw.wacc_step / PERCENT,
        wacc_steps_each_side=raw.wacc_steps_each_side,
        growth_step=raw.growth_step / PERCENT,
        growth_steps_each_side=raw.growth_steps_each_side,
    )


# --- Output ------------------------------------------------------------------------
def render_wacc_build(box, result: ModelResult) -> None:
    w = result.wacc
    rows = {
        "Cost of equity (Rf + β × ERP)": w.cost_of_equity,
        "After-tax cost of debt": w.after_tax_cost_of_debt,
        "Equity weight": w.equity_weight,
        "Debt weight": w.debt_weight,
        "WACC (correct CAPM)": w.wacc,
    }
    table = pd.DataFrame({"Value": [f"{v:.4%}" for v in rows.values()]}, index=list(rows))
    box.dataframe(table, width="stretch")
    if result.wacc_overridden:
        box.warning(f"Template mode: the DCF uses {result.wacc_used:.4%}, not the WACC above.")


def render_headline(result: ModelResult, raw: RawInputs) -> None:
    d = result.dcf
    top = st.columns(3)
    top[0].metric(
        "Implied share price",
        f"${d.implied_price:,.2f}",
        delta=f"{d.upside:+.1%} vs current",
        help="Upside = implied price / current price − 1 (the template has this reversed)",
    )
    top[1].metric("Current share price", f"${raw.current_price:,.2f}")
    top[2].metric(
        "Upside / (downside)",
        f"{d.upside:+.1%}",
        help="Negative = the stock looks overvalued on these assumptions",
    )

    bottom = st.columns(4)
    wacc_label = "WACC (template override)" if result.wacc_overridden else "WACC"
    bottom[0].metric(wacc_label, f"{result.wacc_used:.2%}")
    bottom[1].metric("Enterprise value ($M)", f"{d.enterprise_value:,.0f}")
    bottom[2].metric("Terminal value % of EV", f"{d.tv_pct_of_ev:.1%}")
    multiple = "n/a" if d.implied_ev_ebitda is None else f"{d.implied_ev_ebitda:.1f}x"
    bottom[3].metric(
        "Implied terminal EV/EBITDA",
        multiple,
        help="TV / final-year EBITDA (EBIT + D&A). A sanity check on the Gordon growth TV.",
    )


# --- Tables: historical (A) next to projected (E); blue = input ----------------------
INPUT_COLOR = "#2370cd"  # blue = input (template convention); readable on light and dark themes
TOTAL_BACKGROUND = "rgba(128, 128, 128, 0.15)"  # subtle tint for total rows, works on both themes
HIST_COLUMNS = [f"{y}A" for y in apple.HISTORICAL_YEARS]  # A = actual (reported)
PROJ_COLUMNS = [f"{y}E" for y in apple.PROJECTION_YEARS]  # E = estimate (projected)
ROW_HEIGHT_PX = 35  # st.dataframe row height, used to show every row without scrolling
CHART_HEIGHT_PX = 380
INCREASE_COLOR = "#257de0"  # diverging blue: adds to value
DECREASE_COLOR = "#ec4647"  # diverging red: subtracts from value
TOTAL_COLOR = "#666666"  # neutral grey for subtotals


def _money(v: float) -> str:
    """$M with banker's parentheses for negatives."""
    return f"({-v:,.0f})" if v < 0 else f"{v:,.0f}"


def _rate(v: float) -> str:
    return f"({-v:.1%})" if v < 0 else f"{v:.1%}"


FORMATTERS = {
    "money": _money,
    "pct": _rate,
    "period": lambda v: f"{v:.2f}",
    "factor": lambda v: f"{v:.4f}",
}


@dataclass(frozen=True)
class Line:
    """One table row. None for a period = blank cells (e.g. no projection of a component)."""

    label: str
    historical: Sequence[float | None] | None
    projected: Sequence[float | None] | None
    fmt: str = "money"
    historical_is_input: bool = False
    projected_is_input: bool = False
    total: bool = False


def _cells(values: Sequence[float | None] | None, n: int) -> list[float]:
    if values is None:
        return [math.nan] * n
    return [math.nan if v is None else float(v) for v in values]


def _table(lines: list[Line], with_historical: bool = True) -> None:
    """Render lines as a styled dataframe: blue input cells, tinted total rows."""
    labels = [line.label for line in lines]
    assert len(set(labels)) == len(labels), f"duplicate row labels: {labels}"
    columns = (HIST_COLUMNS if with_historical else []) + PROJ_COLUMNS
    n_hist, n_proj = len(HIST_COLUMNS), len(PROJ_COLUMNS)

    data, css = [], []
    for line in lines:
        hist = _cells(line.historical, n_hist) if with_historical else []
        proj = _cells(line.projected, n_proj)
        data.append(hist + proj)
        flags = ([line.historical_is_input] * len(hist)) + ([line.projected_is_input] * n_proj)
        row_css = []
        for value, is_input in zip(hist + proj, flags):
            style = []
            if is_input and not math.isnan(value):
                style.append(f"color: {INPUT_COLOR}")
            if line.total:
                style.append(f"background-color: {TOTAL_BACKGROUND}")
            row_css.append("; ".join(style))
        css.append(row_css)

    frame = pd.DataFrame(data, index=labels, columns=columns)
    css_frame = pd.DataFrame(css, index=labels, columns=columns)
    styler = frame.style.apply(lambda _: css_frame, axis=None)
    for line in lines:
        styler = styler.format(
            FORMATTERS[line.fmt], subset=pd.IndexSlice[[line.label], :], na_rep=""
        )
    st.dataframe(styler, width="stretch", height=ROW_HEIGHT_PX * (len(lines) + 1) + 3)


def revenue_lines(inputs: ModelInputs, result: ModelResult) -> list[Line]:
    hist, proj = result.historical_revenue, result.revenue
    lines = [
        Line(s.name, s.historical, proj.segment_revenue[s.name], historical_is_input=True)
        for s in inputs.segments
    ]
    lines.append(Line("Total net sales", hist.totals, proj.totals, total=True))
    lines += [
        Line(
            f"{s.name} growth", hist.segment_growth[s.name], proj.segment_growth[s.name],
            fmt="pct", projected_is_input=True,
        )
        for s in inputs.segments
    ]
    lines.append(Line("Total growth", hist.total_growth, proj.total_growth, fmt="pct"))
    return lines


def operating_lines(inputs: ModelInputs, result: ModelResult) -> list[Line]:
    h, hop, op = inputs.historicals, result.historical_operating, result.operating
    return [
        Line("Total net sales", result.historical_revenue.totals, result.revenue.totals),
        Line("Gross margin", hop.gross_margin, op.gross_margin, fmt="pct", projected_is_input=True),
        Line("Gross profit", hop.gross_profit, op.gross_profit, total=True),
        Line("COGS", h.cogs, op.cogs, historical_is_input=True),
        Line("R&D", h.rd, op.rd, historical_is_input=True),
        Line("SG&A", h.sga, op.sga, historical_is_input=True),
        Line("OpEx (GP − EBIT, a plug)", None, op.opex),
        Line(
            "R&D % of OpEx (display only)", None, inputs.operating.rd_share_of_opex,
            fmt="pct", projected_is_input=True,
        ),
        Line("Operating income (EBIT)", hop.ebit, op.ebit, total=True),
        Line("Operating margin", hop.operating_margin, op.operating_margin, fmt="pct", projected_is_input=True),
        Line("Tax rate (on EBIT)", hop.tax_rate, op.tax_rate, fmt="pct", projected_is_input=True),
        Line("Taxes (unlevered)", h.taxes, op.taxes, historical_is_input=True),
        Line("NOPAT", hop.nopat, op.nopat, total=True),
    ]


def cash_flow_lines(inputs: ModelInputs, result: ModelResult) -> list[Line]:
    h, hcf, cf = inputs.historicals, result.historical_cash_flow, result.cash_flow
    a = inputs.cash_flow
    sbc_label = "(+) SBC" if inputs.include_sbc_addback else "SBC (not added back)"
    lines = [
        Line("NOPAT", result.historical_operating.nopat, result.operating.nopat),
        Line("(+) D&A", h.da, cf.da, historical_is_input=True),
        Line("D&A % of revenue", hcf.da_pct, a.da_pct_of_revenue, fmt="pct", projected_is_input=True),
        Line(sbc_label, h.sbc, cf.sbc, historical_is_input=True),
        Line("SBC % of revenue", hcf.sbc_pct, a.sbc_pct_of_revenue, fmt="pct", projected_is_input=True),
    ]
    lines += [
        Line(f"WC: {name}", values, None, historical_is_input=True)
        for name, values in h.working_capital_components.items()
    ]
    lines += [
        Line("(+) Cash from working capital", hcf.cash_from_working_capital, cf.cash_from_working_capital),
        Line(
            "WC % of Δ revenue (+ = inflow)", hcf.wc_pct_of_revenue_change, a.wc_pct_of_revenue_change,
            fmt="pct", projected_is_input=True,
        ),
        Line("(−) Capex", h.capex, cf.capex, historical_is_input=True),
        Line("Capex % of revenue", hcf.capex_pct, a.capex_pct_of_revenue, fmt="pct", projected_is_input=True),
        Line("Unlevered free cash flow", hcf.ufcf, cf.ufcf, total=True),
        Line("UFCF growth", hcf.ufcf_growth, cf.ufcf_growth, fmt="pct"),
    ]
    return lines


def discounting_lines(result: ModelResult) -> list[Line]:
    d = result.dcf
    return [
        Line("Unlevered free cash flow", None, result.cash_flow.ufcf),
        Line("UFCF in period (year 1 × stub)", None, d.ufcf_in_period),
        Line("Discount period (years)", None, d.discount_periods, fmt="period"),
        Line("Discount factor", None, d.discount_factors, fmt="factor"),
        Line("PV of UFCF", None, d.pv_ufcf, total=True),
    ]


def render_projections(inputs: ModelInputs, result: ModelResult) -> None:
    st.subheader("Projections")
    st.caption(
        f":blue[Blue] = input (reported figure or assumption); default colour = calculated. "
        "A = actual, E = estimate. $M unless stated."
    )
    tabs = st.tabs(["Revenue", "Operating / NOPAT", "Cash flow / UFCF", "Discounting"])
    with tabs[0]:
        _table(revenue_lines(inputs, result))
    with tabs[1]:
        _table(operating_lines(inputs, result))
        st.caption("EBIT is driven by the operating margin; OpEx is the plug and the R&D/SG&A split is display only.")
    with tabs[2]:
        _table(cash_flow_lines(inputs, result))
        st.caption(
            "Working capital uses cash-flow-statement signs: positive = cash inflow, added to UFCF. "
            "Capex is shown positive and subtracted."
        )
    with tabs[3]:
        _table(discounting_lines(result), with_historical=False)
        st.caption(
            f"Stub fraction {result.dcf.stub_fraction:.3f} "
            f"({'mid-year' if inputs.mid_year_convention else 'end-of-year'} discounting). "
            f"WACC used {result.wacc_used:.4%}."
        )


# --- EV → equity bridge -------------------------------------------------------------
def render_bridge(inputs: ModelInputs, result: ModelResult) -> None:
    d, b = result.dcf, inputs.bridge
    st.subheader("Enterprise value → equity value")
    left, right = st.columns([2, 3])

    with left:
        rows = [
            (f"PV of UFCF ({PROJ_COLUMNS[0]}–{PROJ_COLUMNS[-1]})", _money(d.sum_pv_ufcf)),
            ("PV of terminal value", _money(d.pv_terminal_value)),
            ("Enterprise value", _money(d.enterprise_value)),
            ("(+) Cash & equivalents", _money(b.cash)),
            ("(−) Total debt", f"({b.debt:,.0f})"),
            ("Equity value", _money(d.equity_value)),
            ("÷ Diluted shares (m)", f"{b.diluted_shares:,.0f}"),
            ("Implied share price ($)", f"{d.implied_price:,.2f}"),
        ]
        totals = {"Enterprise value", "Equity value", "Implied share price ($)"}
        bridge = pd.DataFrame({"$M": [v for _, v in rows]}, index=[k for k, _ in rows])
        styled = bridge.style.apply(
            lambda col: [f"background-color: {TOTAL_BACKGROUND}" if i in totals else "" for i in col.index]
        )
        st.dataframe(styled, width="stretch", height=ROW_HEIGHT_PX * (len(rows) + 1) + 3)

        multiple = "n/a" if d.implied_ev_ebitda is None else f"{d.implied_ev_ebitda:.1f}x"
        terminal = [
            ("Terminal growth (g)", f"{inputs.terminal_growth:.2%}"),
            ("Terminal value (undiscounted)", _money(d.terminal_value)),
            ("TV discount period (years)", f"{d.terminal_discount_period:.2f}"),
            ("TV % of enterprise value", f"{d.tv_pct_of_ev:.1%}"),
            (f"EBITDA {PROJ_COLUMNS[-1]} (EBIT + D&A)", _money(d.terminal_ebitda)),
            ("Implied EV/EBITDA (TV / EBITDA)", multiple),
        ]
        st.dataframe(
            pd.DataFrame({"Terminal value": [v for _, v in terminal]}, index=[k for k, _ in terminal]),
            width="stretch",
        )

    with right:
        steps = [
            ("PV of UFCF", "relative", d.sum_pv_ufcf),
            ("PV of TV", "relative", d.pv_terminal_value),
            ("Enterprise value", "total", d.enterprise_value),
            ("Cash", "relative", b.cash),
            ("Debt", "relative", -b.debt),  # sign only sets the bar's direction
            ("Equity value", "total", d.equity_value),
        ]
        labels = [_money(v) for _, _, v in steps]
        fig = go.Figure(
            go.Waterfall(
                x=[s[0] for s in steps],
                measure=[s[1] for s in steps],
                # Plotly draws "total" bars as the running sum, which equals the engine's
                # EV and equity; the labels and hover always show the engine values.
                y=[v if m == "relative" else 0 for _, m, v in steps],
                text=labels,
                textposition="outside",
                hovertemplate="%{x}: $%{text}M<extra></extra>",
                increasing={"marker": {"color": INCREASE_COLOR}},
                decreasing={"marker": {"color": DECREASE_COLOR}},
                totals={"marker": {"color": TOTAL_COLOR}},
                connector={"line": {"width": 1, "color": TOTAL_COLOR}},
            )
        )
        fig.update_layout(
            title="EV → equity bridge ($M)",
            height=CHART_HEIGHT_PX,
            showlegend=False,
            margin={"t": 50, "b": 20, "l": 10, "r": 10},
            yaxis={"tickformat": ",.0f", "rangemode": "tozero"},
        )
        st.plotly_chart(fig, width="stretch")
        st.caption("Equity = EV + cash − debt. Implied price = equity ÷ diluted shares.")


# --- Sensitivity grid ----------------------------------------------------------------
# Diverging scale keyed on the engine's upside (implied / current − 1), so the neutral
# midpoint is exactly the current share price. Blue ↔ red rather than green ↔ red:
# red/green is the pair colour-blind readers most often confuse.
SENSITIVITY_UPSIDE_COLOR = (0x25, 0x7D, 0xE0)  # blue pole: implied price above current
SENSITIVITY_DOWNSIDE_COLOR = (0xEC, 0x46, 0x47)  # red pole: implied price below current
SENSITIVITY_NEUTRAL_COLOR = (0xEF, 0xEF, 0xEF)  # grey midpoint: implied = current
SENSITIVITY_TEXT_COLOR = "#191919"  # dark text on every tinted cell, in light and dark themes
# Colour saturates at ±50% upside, so the cells near the current price still differ visibly.
SENSITIVITY_COLOR_CLIP = 0.5
BASE_CELL_STYLE = "font-weight: bold; outline: 2px solid #191919; outline-offset: -2px"


def upside_color(upside: float | None) -> str:
    """Cell background for an upside: grey at 0, blending to blue (+) or red (−) at ±clip."""
    if upside is None or math.isnan(upside):
        return ""
    t = min(abs(upside) / SENSITIVITY_COLOR_CLIP, 1.0)
    pole = SENSITIVITY_UPSIDE_COLOR if upside > 0 else SENSITIVITY_DOWNSIDE_COLOR
    rgb = (round(n + (p - n) * t) for n, p in zip(SENSITIVITY_NEUTRAL_COLOR, pole))
    return "background-color: #{:02x}{:02x}{:02x}; color: {}".format(*rgb, SENSITIVITY_TEXT_COLOR)


def _axis_labels(values: Sequence[float]) -> list[str]:
    """Percent labels; extra decimals only if 2 dp would make two labels identical."""
    for decimals in (2, 4, 6):
        labels = [f"{v:.{decimals}%}" for v in values]
        if len(set(labels)) == len(labels):
            return labels
    return [repr(v) for v in values]


def sensitivity_frames(result: ModelResult) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(prices, css) for the grid; rows = WACC, columns = terminal growth."""
    grid = result.sensitivity
    rows, cols = _axis_labels(grid.wacc_values), _axis_labels(grid.growth_values)
    prices = pd.DataFrame(
        [[math.nan if p is None else p for p in row] for row in grid.implied_prices],
        index=rows,
        columns=cols,
        dtype=float,
    )
    css = pd.DataFrame(
        [[upside_color(u) for u in row] for row in grid.upsides], index=rows, columns=cols
    )
    if grid.base_row is not None and grid.base_col is not None:
        base = css.iat[grid.base_row, grid.base_col]
        css.iat[grid.base_row, grid.base_col] = f"{base}; {BASE_CELL_STYLE}".lstrip("; ")
    prices.index.name = "WACC ↓  g →"
    return prices, css


def render_sensitivity(inputs: ModelInputs, result: ModelResult) -> None:
    st.subheader("Sensitivity: implied share price ($) by WACC and terminal growth")
    prices, css = sensitivity_frames(result)
    styler = prices.style.apply(lambda _: css, axis=None).format(
        lambda v: f"{v:,.2f}", na_rep="n/a"
    )
    st.table(styler)
    st.caption(
        f"Each cell is a full DCF run with only WACC and g changed. "
        f"Blue = above the current ${inputs.bridge.current_price:,.2f}, red = below; "
        f"colour saturates at ±{SENSITIVITY_COLOR_CLIP:.0%}. Outlined cell = base case "
        "(equals the headline price). n/a = WACC ≤ g, where Gordon growth is undefined. "
        "Step sizes are in the sidebar under Options."
    )


def main() -> None:
    st.set_page_config(page_title=f"{TICKER} DCF", layout="wide")
    raw, wacc_box = sidebar()

    st.title(f"{COMPANY_NAME} ({TICKER}): DCF valuation")
    st.caption(
        f"Unlevered free cash flow DCF, {len(YEAR_LABELS)}-year projection "
        f"({YEAR_LABELS[0]}–{YEAR_LABELS[-1]}). Base year FY{apple.HISTORICAL_YEARS[-1]} "
        f"(ended {apple.FY25_END:%d %b %Y}). $M unless stated."
    )

    try:
        inputs = build_model_inputs(raw)
        result = run_model(inputs)
    except ValueError as err:
        st.error(f"Can't value the company with these inputs: {err}")
        st.stop()

    render_wacc_build(wacc_box, result)
    render_headline(result, raw)
    st.divider()
    render_bridge(inputs, result)
    st.divider()
    render_sensitivity(inputs, result)
    st.divider()
    render_projections(inputs, result)


if __name__ == "__main__":  # Streamlit runs the script as __main__; tests import it
    main()
