"""Streamlit UI for the DCF. UI only: no finance maths here.

The sidebar collects raw values (rates typed in percent). They are then turned into
engine dataclasses and valued with one engine.model.run_model() call. All validation
lives in the engine: any ValueError is shown as an error and the page stops, so it
never shows stale or half-calculated numbers.

Run with:  .venv/bin/streamlit run app.py
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd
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
        result = run_model(build_model_inputs(raw))
    except ValueError as err:
        st.error(f"Can't value the company with these inputs: {err}")
        st.stop()

    render_wacc_build(wacc_box, result)
    render_headline(result, raw)


main()
