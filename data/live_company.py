"""A live ticker as a CompanyData: SEC EDGAR + Yahoo Finance + engine/defaults.py.

`build_company` is pure (tests run it on recorded EDGAR JSON and fake market data);
`load_company` fetches and then calls it. Failures the user can act on raise
CompanyLoadError (or EdgarError) with a clear message; nothing else is swallowed.
"""

from __future__ import annotations

from datetime import date

from data.company import CompanyData
from data.edgar import EdgarClient, EdgarData, load_edgar
from data.market import MarketClient, MarketData, load_market
from engine.defaults import N_PROJECTION_YEARS, LiveCompanyInputs, default_inputs
from engine.model import HistoricalInputs

DATA_SOURCE = "SEC EDGAR + Yahoo Finance"
SGA_WITH_OTHER_LABEL = "SG&A & other"


class CompanyLoadError(Exception):
    """A clear, user-facing reason a live ticker can't be valued (e.g. no price)."""


def _money(value: float) -> str:
    return f"{value:,.0f}"


def build_company(
    edgar: EdgarData, market: MarketData, today: date, price_override: float | None = None
) -> CompanyData:
    """Defaults for a live ticker, with a source row for every figure."""
    h = edgar.history
    if price_override:
        price, price_source = float(price_override), "entered by you"
    elif market.price.value is not None:
        price, price_source = market.price.value, market.price.source
    else:
        raise CompanyLoadError(
            f"Yahoo has no current price for {edgar.ticker} ({market.price.warning}). "
            "Enter it under \"Price override\" and load again."
        )

    historicals = HistoricalInputs(
        cogs=h.cogs, rd=h.rd, sga=h.sga, taxes=h.taxes, da=h.da, sbc=h.sbc, capex=h.capex,
        working_capital_components=h.working_capital_components,
    )
    sheet = edgar.balance_sheet
    defaults = default_inputs(
        LiveCompanyInputs(
            revenue=h.revenue,
            historicals=historicals,
            last_fiscal_year_end=h.fiscal_year_ends[-1],
            cash=sheet.cash,
            debt=sheet.debt,
            diluted_shares=edgar.shares.diluted_shares,
            price=price,
            raw_beta=market.beta.value,
            risk_free_rate=market.risk_free_rate.value,
            interest_expense=edgar.interest_expense,
            average_debt=edgar.average_debt,
        ),
        today,
    )

    shares = edgar.shares
    rows: list[tuple[str, str, str]] = [
        ("Company", f"{edgar.name} (CIK {edgar.cik})", f"SEC EDGAR, SIC {edgar.sic}: {edgar.sic_description}"),
        ("Fiscal years", f"FY{h.fiscal_years[0]}–FY{h.fiscal_years[-1]}",
         f"10-K filings; last year ended {h.fiscal_year_ends[-1]:%d %b %Y}"),
        *((f"History: {label}", "", text) for label, text in h.sources.items()),
        *((f"Cash: {label}", _money(v), sheet.sources[label]) for label, v in sheet.cash_components.items()),
        *((f"Debt: {label}", _money(v), sheet.sources[label]) for label, v in sheet.debt_components.items()),
        ("Balance sheet date", f"{sheet.as_of:%d %b %Y}", "latest 10-K or 10-Q; cash and debt on the same date"),
        ("Diluted shares", f"{shares.diluted_shares:,.1f}m",
         f"cover page {shares.cover_shares:,.1f}m ({shares.cover_date:%d %b %Y}) + FY dilution "
         f"{shares.dilution:,.1f}m (diluted − basic weighted average)"),
        ("Current price", f"${price:,.2f}", price_source),
        ("Raw beta", f"{market.beta.value:.2f}", market.beta.source),
        ("Risk-free rate", f"{market.risk_free_rate.value:.2%}", market.risk_free_rate.source),
        *((label, "", text) for label, text in edgar.cost_of_debt_sources.items()),
    ]
    for label in ("shares", "market_cap"):
        reference = getattr(market, label)
        if reference.value is not None:
            unit = "m" if label == "shares" else ""
            rows.append((f"Yahoo {label.replace('_', ' ')} (reference)", f"{reference.value:,.1f}{unit}", reference.source))
    rows += [(f"Default: {label}", "", text) for label, text in defaults.sources.items()]

    last_year = h.fiscal_years[-1]
    return CompanyData(
        name=edgar.name,
        ticker=edgar.ticker,
        data_source=f"{DATA_SOURCE}, loaded {today:%d %b %Y}",
        historical_years=h.fiscal_years,
        projection_years=tuple(range(last_year + 1, last_year + 1 + N_PROJECTION_YEARS)),
        defaults=defaults.inputs,
        sources=tuple(rows),
        warnings=edgar.warnings + tuple(w for w in market.warnings if not w.startswith("Price"))
        + defaults.warnings,
        raw_beta=market.beta.value,
        raw_beta_source=market.beta.short_source,
        sga_label=SGA_WITH_OTHER_LABEL if h.sga_includes_other else "SG&A",
    )


def load_company(
    ticker: str,
    today: date | None = None,
    price_override: float | None = None,
    edgar_client: EdgarClient | None = None,
    market_client: MarketClient | None = None,
) -> CompanyData:
    """Fetch EDGAR and Yahoo data for `ticker` and build its CompanyData.

    Raises EdgarError or CompanyLoadError with a message for the user.
    """
    if not ticker.strip():
        raise CompanyLoadError("Enter a ticker.")
    edgar = load_edgar(ticker, edgar_client)  # first: rejects unknown tickers and financials
    market = load_market(edgar.ticker, market_client)
    return build_company(edgar, market, today or date.today(), price_override)
