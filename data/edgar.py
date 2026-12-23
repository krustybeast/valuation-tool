"""SEC EDGAR: reported financials for a US-listed company (Phase 3).

Two layers:
- **Fetching** (EdgarClient): SEC's JSON APIs with the User-Agent the SEC requires,
  a throttle under its 10 requests/second limit, retries with backoff, and a disk cache.
- **Parsing** (pure functions, no network): companyfacts JSON → five fiscal years of
  income statement and cash flow lines, the latest balance sheet, and a share count.
  Tests run these on recorded JSON in tests/fixtures/edgar/.

Data rules (methodology.md "Live data"):
- Annual lines use 10-K facts covering 350–380 days (52/53-week years included). That
  drops the quarterly figures 10-Ks also contain.
- Facts are keyed by period **end date**, never by the `fy` field: `fy` is the fiscal
  year of the *filing*, so a 10-K's prior-year comparatives all carry the new year.
- Several tags per line, tried in priority order **year by year**, because companies
  change tags (e.g. Revenues → RevenueFromContractWithCustomer… after ASC 606).
- Duplicates for one year (the same figure in later 10-Ks): the latest-filed value
  wins, so restated years are on the same basis as recent ones.
- Balance sheet: the latest 10-K or 10-Q. Duplicates for one date: the **earliest**
  filed wins, because later filings repeat old balances rounded in footnotes (Apple's
  FY25 debt is 90,678 in the 10-K and 90,700 in the next 10-Q).
- Only standard us-gaap/dei tags are in companyfacts: company-specific lines and
  segment (dimensional) data are not, so revenue is one segment (total revenue).

Units: $M (dollars ÷ 1e6), millions of shares.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

import requests
from dotenv import load_dotenv

# --- Configuration -------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = PROJECT_ROOT / ".env"  # gitignored; holds the User-Agent below
USER_AGENT_ENV_VAR = "SEC_USER_AGENT"  # SEC asks automated clients for "Name contact-email"
DEFAULT_CACHE_DIR = PROJECT_ROOT / ".cache" / "edgar"  # gitignored

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"

# SEC fair-access limit is 10 requests/second; stay at half of it.
MIN_SECONDS_BETWEEN_REQUESTS = 0.2
REQUEST_TIMEOUT_SECONDS = 30
MAX_ATTEMPTS = 3  # first try + 2 retries
BACKOFF_SECONDS = 1.0  # doubled after each failed attempt: 1 s, 2 s
RETRY_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
SECONDS_PER_HOUR = 3600
TICKERS_CACHE_HOURS = 7 * 24  # the ticker → CIK map changes rarely
FILINGS_CACHE_HOURS = 24  # new filings appear at most daily

# --- Parsing rules ----------------------------------------------------------------------
N_HISTORICAL_YEARS = 5  # matches the template's FY21–FY25
MIN_HISTORICAL_YEARS = 3  # fewer (a recent IPO) is too little history to set assumptions
ANNUAL_MIN_DAYS, ANNUAL_MAX_DAYS = 350, 380  # one fiscal year, incl. 52/53-week years
ANNUAL_FORMS = frozenset({"10-K", "10-K/A"})
BALANCE_SHEET_FORMS = frozenset({"10-K", "10-K/A", "10-Q", "10-Q/A"})
UNITS_PER_MILLION = 1e6  # dollars → $M, shares → millions
# Reported figures are whole $M, so a gap of up to $1M is rounding, not a missing line.
ROUNDING_TOLERANCE_MILLIONS = 1.0
# SIC 6000–6799: banks, insurers, brokers, REITs. Their debt is operating (funding, not
# financing) and they have no meaningful unlevered FCF, so this DCF doesn't apply.
FINANCIAL_SIC_CODES = range(6000, 6800)

# Income statement and cash flow lines: tags in priority order.
REVENUE_TAGS = (
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "Revenues",
    "SalesRevenueNet",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
)
COGS_TAGS = (
    "CostOfGoodsAndServicesSold",
    "CostOfRevenue",
    "CostOfGoodsSold",
    "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization",
)
OPERATING_INCOME_TAGS = ("OperatingIncomeLoss",)
RD_TAGS = (
    "ResearchAndDevelopmentExpense",
    "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost",
)
SGA_TAGS = ("SellingGeneralAndAdministrativeExpense",)
# Companies without a combined SG&A line (Microsoft, Alphabet) report the two parts.
SELLING_TAGS = ("SellingAndMarketingExpense",)
GA_TAGS = ("GeneralAndAdministrativeExpense",)
TAX_TAGS = ("IncomeTaxExpenseBenefit",)
DA_TAGS = (
    "DepreciationDepletionAndAmortization",
    "DepreciationAmortizationAndAccretionNet",
    "DepreciationAndAmortization",
)
# Fallback when no cash-flow D&A line is tagged (Microsoft and Alphabet use custom tags):
# depreciation + intangibles amortisation from the notes. Often rounded (MSFT: to $100M).
DEPRECIATION_TAGS = ("Depreciation",)
AMORTIZATION_TAGS = ("AmortizationOfIntangibleAssets",)
SBC_TAGS = ("ShareBasedCompensation", "AllocatedShareBasedCompensationExpense")
CAPEX_TAGS = ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets")
# For the cost-of-debt default (interest ÷ average debt). Apple stopped tagging interest
# after FY23, so it can be missing; the default then falls back to Rf + a spread.
INTEREST_EXPENSE_TAGS = ("InterestExpenseNonoperating", "InterestExpense", "InterestExpenseDebt")
# For P/E (comps): net income attributable to the parent. us-gaap's NetIncomeLoss is
# defined as exactly that (ProfitLoss would include minority holders' share).
NET_INCOME_TAGS = ("NetIncomeLoss",)

# --- LTM (comps, methodology.md "Trading comps") ----------------------------------------
QUARTERLY_FORMS = frozenset({"10-Q", "10-Q/A"})
# A year-to-date period starts the day after the last fiscal year end. A few days' slack
# allows for 52/53-week calendars whose quarters don't start exactly on that day.
YTD_START_TOLERANCE_DAYS = 3


@dataclass(frozen=True)
class WcComponent:
    label: str
    tags: tuple[str, ...]  # priority order
    # XBRL "IncreaseDecreaseIn…" facts are positive when the balance RISES. A rising
    # asset is a cash outflow, so assets flip sign (−1) to get cash impact (+ = inflow,
    # cash-flow-statement signs, as the engine expects). A rising liability is an inflow (+1).
    cash_sign: int


WC_COMPONENTS = (
    WcComponent("Accounts receivable", (
        "IncreaseDecreaseInAccountsReceivable",
        "IncreaseDecreaseInReceivables",
        "IncreaseDecreaseInAccountsAndOtherReceivables",
    ), -1),
    WcComponent("Other receivables", ("IncreaseDecreaseInOtherReceivables",), -1),
    WcComponent("Inventories", ("IncreaseDecreaseInInventories",), -1),
    WcComponent("Prepaid expenses & other current assets", (
        "IncreaseDecreaseInPrepaidDeferredExpenseAndOtherAssets",
        "IncreaseDecreaseInPrepaidExpensesOther",
        "IncreaseDecreaseInOtherCurrentAssets",
    ), -1),
    WcComponent("Other operating assets", (
        "IncreaseDecreaseInOtherOperatingAssets",
        "IncreaseDecreaseInOtherNoncurrentAssets",
    ), -1),
    WcComponent("Accounts payable", (
        "IncreaseDecreaseInAccountsPayable",
        "IncreaseDecreaseInAccountsPayableTrade",
    ), +1),
    WcComponent("Accounts payable & accrued liabilities", (
        "IncreaseDecreaseInAccountsPayableAndAccruedLiabilities",
    ), +1),
    WcComponent("Accrued liabilities", ("IncreaseDecreaseInAccruedLiabilities",), +1),
    WcComponent("Deferred revenue", (
        "IncreaseDecreaseInContractWithCustomerLiability",
        "IncreaseDecreaseInDeferredRevenue",
    ), +1),
    WcComponent("Income taxes", (
        "IncreaseDecreaseInAccruedIncomeTaxesPayable",
        "IncreaseDecreaseInIncomeTaxesPayableNetOfIncomeTaxesReceivable",
    ), +1),
    WcComponent("Other operating liabilities", (
        "IncreaseDecreaseInOtherOperatingLiabilities",
        "IncreaseDecreaseInOtherCurrentLiabilities",
    ), +1),
)
# The combined line is used only when neither of its parts is reported, so the same
# cash flow is never counted twice.
WC_COMBINED_PARTS = {
    "Accounts payable & accrued liabilities": ("Accounts payable", "Accrued liabilities"),
}
WC_NOT_REPORTED_LABEL = "Working capital (not reported)"

# Balance sheet (approved definitions): label → tags in priority order.
# Marketable securities and short-term investments are separate balance sheet lines at
# some companies (Coca-Cola reports both), so they are separate components.
# Long-term *investments* (mostly equity stakes, e.g. Microsoft's) are not counted.
CASH_COMPONENTS = {
    "Cash & equivalents": ("CashAndCashEquivalentsAtCarryingValue", "Cash"),
    "Current marketable securities": (
        "MarketableSecuritiesCurrent",
        "AvailableForSaleSecuritiesDebtSecuritiesCurrent",
        "MarketableSecurities",  # Coca-Cola: a current-asset line without "Current"
    ),
    "Short-term investments": ("ShortTermInvestments", "OtherShortTermInvestments"),
    "Non-current marketable securities": (
        "MarketableSecuritiesNoncurrent",
        "AvailableForSaleSecuritiesDebtSecuritiesNoncurrent",
    ),
}
# Operating leases are excluded: EBIT already bears the lease cost. The
# "…AndCapitalLeaseObligations" fallbacks include finance leases, which are debt-like.
DEBT_COMPONENTS = {
    "Long-term debt, current": ("LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent"),
    "Long-term debt, non-current": ("LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"),
    "Commercial paper": ("CommercialPaper",),
    "Short-term borrowings": ("ShortTermBorrowings", "OtherShortTermBorrowings"),
}
# Used only when the current/non-current split isn't reported on the balance sheet date.
LONG_TERM_DEBT_TOTAL_TAGS = ("LongTermDebt",)
LONG_TERM_DEBT_TOTAL_LABEL = "Long-term debt (current + non-current)"
LONG_TERM_DEBT_SPLIT = ("Long-term debt, current", "Long-term debt, non-current")
# A balance-sheet total that INCLUDES commercial paper and other short-term borrowings
# (Coca-Cola's "Loans and notes payable" = CP 1,495 + other 56 at FY25). Used only when
# neither part is reported on the date, so commercial paper is never counted twice.
SHORT_TERM_DEBT_TOTAL_TAGS = ("NotesAndLoansPayable",)
SHORT_TERM_DEBT_TOTAL_LABEL = "Loans & notes payable (incl. commercial paper)"
SHORT_TERM_DEBT_PARTS = ("Commercial paper", "Short-term borrowings")
# Not part of EV (matching the DCF bridge): read only so the comps can warn when a peer's
# minority interest is large enough to distort its EV multiples.
MINORITY_INTEREST_TAGS = ("MinorityInterest",)
MINORITY_INTEREST_LABEL = "Minority interest"

COVER_SHARES_TAG = "EntityCommonStockSharesOutstanding"  # dei: cover page, latest count
BASIC_WEIGHTED_SHARES_TAGS = ("WeightedAverageNumberOfSharesOutstandingBasic",)
DILUTED_WEIGHTED_SHARES_TAGS = ("WeightedAverageNumberOfDilutedSharesOutstanding",)

USD, SHARES = "USD", "shares"


# --- Errors and results ---------------------------------------------------------------
class EdgarError(Exception):
    """A clear, user-facing reason the company can't be loaded from EDGAR."""


@dataclass(frozen=True)
class Fact:
    """One reported value, already in $M (or millions of shares), with where it came from."""

    value: float
    tag: str
    form: str
    filed: str  # ISO date
    end: date
    accn: str = ""  # accession number: which filing reported it


@dataclass(frozen=True)
class AnnualHistory:
    """Reported annual figures, oldest first, $M. D&A, SBC and capex are positive amounts.

    `sga` ties historical EBIT to reported operating income:
    SG&A (& other) = revenue − COGS − R&D − operating income. When that differs from
    reported SG&A (e.g. amortisation or restructuring lines), `sga_includes_other` is True
    and the UI should label the row "SG&A & other".
    """

    fiscal_year_ends: tuple[date, ...]
    revenue: tuple[float, ...]
    cogs: tuple[float, ...]
    rd: tuple[float, ...]
    sga: tuple[float, ...]
    sga_includes_other: bool
    operating_income: tuple[float, ...]
    taxes: tuple[float, ...]
    da: tuple[float, ...]
    sbc: tuple[float, ...]
    capex: tuple[float, ...]
    working_capital_components: dict[str, tuple[float, ...]]  # cash impact, + = inflow
    sources: dict[str, str]  # line → tags and forms used
    warnings: tuple[str, ...]

    @property
    def fiscal_years(self) -> tuple[int, ...]:
        """Labels: the calendar year each fiscal year ends in (Apple FY ending Sep 2025 → 2025)."""
        return tuple(d.year for d in self.fiscal_year_ends)


@dataclass(frozen=True)
class BalanceSheet:
    as_of: date
    cash_components: dict[str, float]  # $M; 0 where not reported
    debt_components: dict[str, float]  # $M; 0 where not reported
    sources: dict[str, str]
    # Same date; NOT in cash or debt (EV excludes it, as the DCF bridge does). Comps only.
    minority_interest: float = 0.0

    @property
    def cash(self) -> float:
        return sum(self.cash_components.values())

    @property
    def debt(self) -> float:
        return sum(self.debt_components.values())


@dataclass(frozen=True)
class SharesOutstanding:
    """Diluted shares (approved definition): latest cover-page count + the latest fiscal
    year's dilution (diluted − basic weighted average, floored at 0)."""

    cover_shares: float  # millions, basic, from the latest filing's cover page
    cover_date: date
    basic_weighted: float  # millions, latest fiscal year
    diluted_weighted: float

    @property
    def dilution(self) -> float:
        return max(self.diluted_weighted - self.basic_weighted, 0.0)

    @property
    def diluted_shares(self) -> float:
        return self.cover_shares + self.dilution


@dataclass(frozen=True)
class LtmFigures:
    """Last twelve months, $M (comps). D&A is a positive amount.

    Latest filing a 10-K: the fiscal year. A 10-Q: last FY + current year-to-date −
    prior year-to-date, both year-to-date figures from that same 10-Q.
    """

    period_end: date
    basis: str  # e.g. "FY2026 + 3 months to 2026-09-30 − 3 months to 2025-09-30 (10-Q)"
    revenue: float
    operating_income: float
    da: float
    net_income: float  # attributable to the parent
    sources: dict[str, str]  # line → the arithmetic and the tags used
    warnings: tuple[str, ...]

    @property
    def ebitda(self) -> float:
        """Operating income + D&A, as in the DCF's implied exit multiple (§12)."""
        return self.operating_income + self.da


@dataclass(frozen=True)
class EdgarData:
    ticker: str
    cik: int
    name: str
    sic: int
    sic_description: str
    history: AnnualHistory
    balance_sheet: BalanceSheet
    shares: SharesOutstanding
    warnings: tuple[str, ...]
    # Cost-of-debt inputs: the latest fiscal year's interest expense ($M, positive) and
    # total debt (approved definition) at the last two fiscal year ends, oldest first.
    # Missing pieces are None / empty; the default then falls back (engine/defaults.py).
    interest_expense: float | None = None
    fiscal_year_end_debt: tuple[float, ...] = ()
    cost_of_debt_sources: dict[str, str] = field(default_factory=dict)
    # Comps only. None if no LTM can be built (e.g. a recent IPO with no prior-year
    # comparatives); the reason is in `warnings`, and the DCF is unaffected.
    ltm: LtmFigures | None = None

    @property
    def average_debt(self) -> float | None:
        """Average of the last two fiscal year ends' debt (None if either is missing)."""
        if len(self.fiscal_year_end_debt) != 2:
            return None
        return sum(self.fiscal_year_end_debt) / 2


# --- Parsing (pure) -----------------------------------------------------------------------
def _days(start: str, end: str) -> int:
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def _raw_facts(taxonomy: Mapping, tag: str, unit: str) -> list[dict]:
    return taxonomy.get(tag, {}).get("units", {}).get(unit, [])


def _fact(f: Mapping, tag: str) -> Fact:
    return Fact(
        f["val"] / UNITS_PER_MILLION, tag, f["form"], f["filed"],
        date.fromisoformat(f["end"]), str(f.get("accn", "")),
    )


def _annual_raw(taxonomy: Mapping, tag: str, unit: str = USD) -> list[dict]:
    """A tag's full-year 10-K facts (drops 10-Qs and the quarterly figures in 10-Ks)."""
    return [
        f for f in _raw_facts(taxonomy, tag, unit)
        if f.get("form") in ANNUAL_FORMS and "start" in f
        and ANNUAL_MIN_DAYS <= _days(f["start"], f["end"]) <= ANNUAL_MAX_DAYS
    ]


def annual_facts(taxonomy: Mapping, tags: Sequence[str], unit: str = USD) -> dict[date, Fact]:
    """Fiscal year end → one annual 10-K value, merging `tags` in priority order per year.

    Within a tag, the latest-filed value for each year wins (restated comparatives).
    """
    merged: dict[date, Fact] = {}
    for tag in tags:
        best: dict[date, dict] = {}
        for f in _annual_raw(taxonomy, tag, unit):
            end = date.fromisoformat(f["end"])
            if end not in best or f["filed"] >= best[end]["filed"]:
                best[end] = f
        for end, f in best.items():
            merged.setdefault(end, _fact(f, tag))
    return merged


def instant_facts(taxonomy: Mapping, tags: Sequence[str], unit: str = USD) -> dict[date, Fact]:
    """Balance sheet date → one 10-K/10-Q value, merging `tags` in priority order per date.

    Within a tag, the EARLIEST-filed value for each date wins: that's the filing whose
    balance sheet it is; later filings repeat it as a (sometimes rounded) comparative.
    """
    merged: dict[date, Fact] = {}
    for tag in tags:
        best: dict[date, dict] = {}
        for f in _raw_facts(taxonomy, tag, unit):
            if f.get("form") not in BALANCE_SHEET_FORMS or "start" in f:
                continue
            end = date.fromisoformat(f["end"])
            if end not in best or f["filed"] < best[end]["filed"]:
                best[end] = f
        for end, f in best.items():
            merged.setdefault(end, _fact(f, tag))
    return merged


def _source(facts: Sequence[Fact]) -> str:
    tags = dict.fromkeys(f"us-gaap:{f.tag}" for f in facts)
    forms = sorted({f.form for f in facts})
    return f"{', '.join(tags)} ({', '.join(forms)})"


def fiscal_year_ends(revenue: Mapping[date, Fact], n_years: int, through: date | None) -> list[date]:
    """The latest run of up to `n_years` consecutive fiscal year ends (oldest first)."""
    ends = sorted(e for e in revenue if through is None or e <= through)
    if not ends:
        return []
    run = [ends[-1]]
    for end in reversed(ends[:-1]):
        if len(run) == n_years:
            break
        if not ANNUAL_MIN_DAYS <= (run[0] - end).days <= ANNUAL_MAX_DAYS:
            break  # a gap or a changed fiscal year end: older years aren't comparable
        run.insert(0, end)
    return run


def annual_history(
    us_gaap: Mapping, n_years: int = N_HISTORICAL_YEARS, through: date | None = None
) -> AnnualHistory:
    """The last `n_years` fiscal years (ending on or before `through`, if given)."""
    revenue_facts = annual_facts(us_gaap, REVENUE_TAGS)
    ends = fiscal_year_ends(revenue_facts, n_years, through)
    if not ends:
        raise EdgarError(
            "No annual (10-K) revenue found. Foreign filers (20-F/40-F, IFRS) aren't supported."
        )
    if len(ends) < MIN_HISTORICAL_YEARS:
        raise EdgarError(
            f"Only {len(ends)} consecutive fiscal year(s) of 10-K data; at least "
            f"{MIN_HISTORICAL_YEARS} are needed to set assumptions."
        )

    sources: dict[str, str] = {}
    warnings: list[str] = []

    def line(label: str, tags: Sequence[str], required: bool, absolute: bool = False,
             facts: Mapping[date, Fact] | None = None):
        facts = annual_facts(us_gaap, tags) if facts is None else facts
        missing = [e for e in ends if e not in facts]
        if missing:
            years = ", ".join(f"FY{e.year}" for e in missing)
            if required:
                raise EdgarError(f"No {label} reported for {years} (tags tried: {', '.join(tags)}).")
            warnings.append(f"{label}: not reported for {years}; set to 0.")
        found = [facts[e] for e in ends if e in facts]
        sources[label] = _source(found) if found else "not reported (set to 0)"
        values = tuple(facts[e].value if e in facts else 0.0 for e in ends)
        return tuple(abs(v) for v in values) if absolute else values

    revenue = line("Revenue", REVENUE_TAGS, required=True, facts=revenue_facts)
    operating_income = line("Operating income", OPERATING_INCOME_TAGS, required=True)
    cogs = line("COGS", COGS_TAGS, required=False)
    rd = line("R&D", RD_TAGS, required=False)
    taxes = line("Taxes", TAX_TAGS, required=False)
    # D&A, SBC and capex are positive amounts in the engine. Capex is reported as a
    # positive payment; abs() guards against a filer tagging it negative.
    da_facts, da_note = _da_facts(us_gaap, ends)
    da = line("D&A", DA_TAGS + DEPRECIATION_TAGS, required=False, absolute=True, facts=da_facts)
    if da_note:
        warnings.append(da_note)
        sources["D&A"] += f"; {da_note}"
    sbc = line("SBC", SBC_TAGS, required=False, absolute=True)
    capex = line("Capex", CAPEX_TAGS, required=False, absolute=True)

    # SG&A (& other) is the plug that ties historical EBIT to reported operating income,
    # so it is never "missing". The reported figure is only compared, to label the row.
    sga = tuple(r - c - d - oi for r, c, d, oi in zip(revenue, cogs, rd, operating_income))
    reported_sga, reported_source = _reported_sga(us_gaap, ends)
    sga_includes_other = any(
        reported is None or abs(plug - reported) > ROUNDING_TOLERANCE_MILLIONS
        for plug, reported in zip(sga, reported_sga)
    )
    sources["SG&A"] = (
        "derived: revenue − COGS − R&D − operating income, so EBIT ties to the 10-K"
        + (" (includes operating lines other than SG&A)" if sga_includes_other else "")
        + f"; reported SG&A: {reported_source}"
    )

    wc, wc_source = _working_capital(us_gaap, ends)
    if not wc:
        warnings.append("Working capital: no standard change-in-WC lines reported; set to 0.")
        wc = {WC_NOT_REPORTED_LABEL: (0.0,) * len(ends)}
    sources["Working capital"] = (
        f"{wc_source}. Standard us-gaap tags only: company-specific lines are not in "
        "EDGAR's companyfacts, so the total may differ from the 10-K."
    )

    return AnnualHistory(
        fiscal_year_ends=tuple(ends),
        revenue=revenue,
        cogs=cogs,
        rd=rd,
        sga=sga,
        sga_includes_other=sga_includes_other,
        operating_income=operating_income,
        taxes=taxes,
        da=da,
        sbc=sbc,
        capex=capex,
        working_capital_components=wc,
        sources=sources,
        warnings=tuple(warnings),
    )


def _da_facts(us_gaap: Mapping, ends: Sequence[date]) -> tuple[dict[date, Fact], str | None]:
    """D&A by year: the cash-flow D&A tag, else depreciation + intangibles amortisation
    from the notes. Returns (facts, a warning naming the fallback years, or None)."""
    facts = annual_facts(us_gaap, DA_TAGS)
    depreciation = annual_facts(us_gaap, DEPRECIATION_TAGS)
    amortization = annual_facts(us_gaap, AMORTIZATION_TAGS)
    fallback_years = []
    for end in ends:
        if end in facts or end not in depreciation:
            continue
        dep, amort = depreciation[end], amortization.get(end)
        facts[end] = Fact(
            dep.value + (amort.value if amort else 0.0),
            f"{dep.tag}+{amort.tag}" if amort else dep.tag,
            dep.form, dep.filed, end, dep.accn,
        )
        fallback_years.append(f"FY{end.year}")
    if not fallback_years:
        return facts, None
    return facts, (
        f"D&A: no cash-flow D&A tag for {', '.join(fallback_years)}; used depreciation + "
        "intangibles amortisation from the notes (often rounded, and may leave out other "
        "amortisation). Check it against the cash flow statement."
    )


def _reported_sga(us_gaap: Mapping, ends: Sequence[date]) -> tuple[list[float | None], str]:
    """Reported SG&A by year (None if not reported): the SG&A tag, else selling &
    marketing + general & administrative. For comparison with the plug only."""
    sga = annual_facts(us_gaap, SGA_TAGS)
    selling, ga = annual_facts(us_gaap, SELLING_TAGS), annual_facts(us_gaap, GA_TAGS)
    values: list[float | None] = []
    used: list[Fact] = []
    for end in ends:
        if end in sga:
            values.append(sga[end].value)
            used.append(sga[end])
        elif end in selling and end in ga:
            values.append(selling[end].value + ga[end].value)
            used += [selling[end], ga[end]]
        else:
            values.append(None)
    return values, (_source(used) if used else "not reported")


def _working_capital(
    us_gaap: Mapping, ends: Sequence[date]
) -> tuple[dict[str, tuple[float, ...]], str]:
    """Components as cash impact (+ = inflow); a component appears if reported in any year.

    Each year's components all come from ONE filing: the latest 10-K reporting that year.
    Companies regroup working capital lines, and a later 10-K restates old years on the
    new grouping. Taking each tag's latest value separately would mix groupings and
    double count (Apple's deferred revenue was its own line through FY22, then merged
    into other liabilities and restated: mixing gave FY22 1,678 instead of 1,200).
    """
    raw = {
        component.label: {tag: _annual_raw(us_gaap, tag) for tag in component.tags}
        for component in WC_COMPONENTS
    }
    filing_for_year: dict[date, tuple[str, str]] = {}  # end → (filed, accn), latest wins
    for by_tag in raw.values():
        for facts in by_tag.values():
            for f in facts:
                end = date.fromisoformat(f["end"])
                if end in ends:
                    key = (f["filed"], str(f.get("accn", "")))
                    filing_for_year[end] = max(filing_for_year.get(end, key), key)

    found: dict[str, tuple[float, ...]] = {}
    used: dict[str, list[Fact]] = {}
    for component in WC_COMPONENTS:
        per_year: dict[date, Fact] = {}
        for end in ends:
            if end not in filing_for_year:
                continue
            accn = filing_for_year[end][1]
            for tag in component.tags:  # priority order, within that one filing
                match = next(
                    (f for f in raw[component.label][tag]
                     if f["end"] == end.isoformat() and str(f.get("accn", "")) == accn),
                    None,
                )
                if match:
                    per_year[end] = _fact(match, tag)
                    break
        if not per_year:
            continue
        found[component.label] = tuple(
            component.cash_sign * per_year[e].value if e in per_year else 0.0 for e in ends
        )
        used[component.label] = list(per_year.values())
    for combined, parts in WC_COMBINED_PARTS.items():
        if combined in found and any(p in found for p in parts):
            del found[combined], used[combined]
    all_used = [f for hits in used.values() for f in hits]
    return found, (_source(all_used) if all_used else "none reported")


def balance_sheet(us_gaap: Mapping, on_or_before: date | None = None) -> BalanceSheet:
    """Cash and debt components on the latest 10-K/10-Q balance sheet date.

    The date is the latest one with cash & equivalents reported; every other component
    is read on that same date (0 if not reported there).
    """
    cash_label = next(iter(CASH_COMPONENTS))
    cash_facts = instant_facts(us_gaap, CASH_COMPONENTS[cash_label])
    dates = [d for d in cash_facts if on_or_before is None or d <= on_or_before]
    if not dates:
        raise EdgarError("No balance sheet cash figure found in 10-K/10-Q filings.")
    as_of = max(dates)

    sources: dict[str, str] = {}

    def read(components: Mapping[str, Sequence[str]]) -> dict[str, float]:
        values = {}
        for label, tags in components.items():
            fact = instant_facts(us_gaap, tags).get(as_of)
            values[label] = fact.value if fact else 0.0
            sources[label] = _source([fact]) if fact else "not reported (0)"
        return values

    def use_total_if_parts_missing(
        debt: dict[str, float], parts: Sequence[str], total_label: str, total_tags: Sequence[str]
    ) -> dict[str, float]:
        """Swap `parts` for a reported total when none of the parts is reported on the date."""
        if any(debt[label] for label in parts):
            return debt
        total = instant_facts(us_gaap, total_tags).get(as_of)
        if not total:
            return debt
        replaced: dict[str, float] = {}
        for label, value in debt.items():
            if label == parts[0]:
                replaced[total_label] = total.value  # keep the total where its parts were
                sources[total_label] = _source([total])
            if label in parts:
                del sources[label]
            else:
                replaced[label] = value
        return replaced

    cash = read(CASH_COMPONENTS)
    debt = read(DEBT_COMPONENTS)
    debt = use_total_if_parts_missing(
        debt, LONG_TERM_DEBT_SPLIT, LONG_TERM_DEBT_TOTAL_LABEL, LONG_TERM_DEBT_TOTAL_TAGS
    )
    debt = use_total_if_parts_missing(
        debt, SHORT_TERM_DEBT_PARTS, SHORT_TERM_DEBT_TOTAL_LABEL, SHORT_TERM_DEBT_TOTAL_TAGS
    )
    minority = instant_facts(us_gaap, MINORITY_INTEREST_TAGS).get(as_of)
    sources[MINORITY_INTEREST_LABEL] = (
        _source([minority]) + "; not in EV" if minority else "not reported (0)"
    )
    return BalanceSheet(
        as_of=as_of, cash_components=cash, debt_components=debt, sources=sources,
        minority_interest=minority.value if minority else 0.0,
    )


def shares_outstanding(
    us_gaap: Mapping, dei: Mapping, fiscal_year_end: date
) -> tuple[SharesOutstanding, list[str]]:
    """Latest cover-page shares + the fiscal year's dilution. Returns (shares, warnings)."""
    warnings: list[str] = []
    basic = annual_facts(us_gaap, BASIC_WEIGHTED_SHARES_TAGS, SHARES).get(fiscal_year_end)
    diluted = annual_facts(us_gaap, DILUTED_WEIGHTED_SHARES_TAGS, SHARES).get(fiscal_year_end)
    if diluted is None and basic is None:
        raise EdgarError(f"No weighted-average share count reported for FY{fiscal_year_end.year}.")
    basic_m = basic.value if basic else diluted.value
    diluted_m = diluted.value if diluted else basic.value
    if basic is None or diluted is None:
        warnings.append("Shares: basic or diluted weighted average missing; dilution set to 0.")

    cover = _latest_cover_shares(dei)
    if cover is None:
        warnings.append(
            "Shares: no cover-page share count (common with several share classes); "
            "using the diluted weighted average instead. Check it."
        )
        cover_m, cover_date = diluted_m, fiscal_year_end
        basic_m = diluted_m  # no dilution on top of a figure that already includes it
    else:
        cover_m, cover_date = cover
    return (
        SharesOutstanding(
            cover_shares=cover_m, cover_date=cover_date,
            basic_weighted=basic_m, diluted_weighted=diluted_m,
        ),
        warnings,
    )


def _latest_cover_shares(dei: Mapping) -> tuple[float, date] | None:
    """(millions, date) from the latest filing's cover page. Several values in one filing
    (one per share class) are summed."""
    facts = [f for f in _raw_facts(dei, COVER_SHARES_TAG, SHARES)
             if f.get("form") in BALANCE_SHEET_FORMS]
    if not facts:
        return None
    latest = max(facts, key=lambda f: (f["filed"], f["end"]))
    same_filing = [f for f in facts if f.get("accn") == latest.get("accn") and f["end"] == latest["end"]]
    total = sum(f["val"] for f in same_filing)
    return total / UNITS_PER_MILLION, date.fromisoformat(latest["end"])


def check_industry(name: str, submissions: Mapping) -> tuple[int, str]:
    """(SIC code, description). Raises EdgarError for financial companies."""
    sic_text = str(submissions.get("sic") or "").strip()
    description = submissions.get("sicDescription") or "unknown industry"
    sic = int(sic_text) if sic_text.isdigit() else 0
    if sic in FINANCIAL_SIC_CODES:
        raise EdgarError(
            f"{name} is a financial company (SIC {sic}: {description}). An unlevered DCF "
            "doesn't fit banks, insurers or REITs: their debt is part of operations, not "
            "financing, so there's no meaningful unlevered free cash flow. They are usually "
            "valued on equity cash flows or multiples like P/B and P/E instead."
        )
    return sic, description


def parse_edgar(ticker: str, cik: int, submissions: Mapping, companyfacts: Mapping) -> EdgarData:
    """Everything the model needs from EDGAR, as of the latest filings."""
    name = submissions.get("name") or companyfacts.get("entityName") or ticker
    sic, sic_description = check_industry(name, submissions)
    facts = companyfacts.get("facts", {})
    us_gaap, dei = facts.get("us-gaap", {}), facts.get("dei", {})
    if not us_gaap:
        raise EdgarError(f"{name} has no US GAAP financial data in EDGAR (IFRS filers aren't supported).")

    history = annual_history(us_gaap)
    sheet = balance_sheet(us_gaap)
    shares, share_warnings = shares_outstanding(us_gaap, dei, history.fiscal_year_ends[-1])
    interest, year_end_debt, debt_sources = cost_of_debt_inputs(us_gaap, history.fiscal_year_ends)
    # LTM is for the comps only: if it can't be built, the DCF still loads.
    ltm_warnings: tuple[str, ...] = ()
    try:
        ltm = ltm_figures(us_gaap)
    except EdgarError as err:
        ltm, ltm_warnings = None, (f"LTM (comps): can't be built: {err}.",)
    return EdgarData(
        ticker=ticker,
        cik=cik,
        name=name,
        sic=sic,
        sic_description=sic_description,
        history=history,
        balance_sheet=sheet,
        shares=shares,
        warnings=history.warnings + tuple(share_warnings) + ltm_warnings,
        interest_expense=interest,
        fiscal_year_end_debt=year_end_debt,
        cost_of_debt_sources=debt_sources,
        ltm=ltm,
    )


def cost_of_debt_inputs(
    us_gaap: Mapping, fiscal_year_ends: Sequence[date]
) -> tuple[float | None, tuple[float, ...], dict[str, str]]:
    """(latest FY interest expense, debt at the last two FY ends, sources).

    Debt at a fiscal year end uses the balance sheet rules above, read on exactly that
    date (the 10-K's own balance sheet), so it matches the year the interest is for.
    """
    last = fiscal_year_ends[-1]
    fact = annual_facts(us_gaap, INTEREST_EXPENSE_TAGS).get(last)
    sources = {"Interest expense": _source([fact]) if fact else f"not reported for FY{last.year}"}
    debts = []
    for end in fiscal_year_ends[-2:]:
        try:
            sheet = balance_sheet(us_gaap, on_or_before=end)
        except EdgarError:
            break
        if sheet.as_of != end:
            break  # no balance sheet on that exact date
        debts.append(sheet.debt)
    if len(debts) != 2:
        debts = []
    sources["Average debt"] = (
        f"debt at FY{fiscal_year_ends[-2].year} and FY{last.year} year ends (10-K balance sheets)"
        if debts else "not available"
    )
    return (abs(fact.value) if fact else None), tuple(debts), sources


@dataclass(frozen=True)
class _QuarterlyFiling:
    """The 10-Q an LTM is built from, and the fiscal years its YTD periods start after."""

    accn: str
    form: str
    end: date
    last_fy_end: date  # current YTD starts the day after this
    prior_fy_end: date  # prior-year YTD (the comparative) starts the day after this


def _latest_quarterly_filing(
    us_gaap: Mapping, fy_ends: Sequence[date], through: date | None
) -> _QuarterlyFiling | None:
    """The latest 10-Q with a period ending after the last fiscal year end (None if the
    latest filing is the 10-K). Found from revenue, which every 10-Q reports."""
    last_fy_end = fy_ends[-1]
    candidates = [
        f for tag in REVENUE_TAGS for f in _raw_facts(us_gaap, tag, USD)
        if f.get("form") in QUARTERLY_FORMS and "start" in f
        and date.fromisoformat(f["end"]) > last_fy_end
        and (through is None or date.fromisoformat(f["end"]) <= through)
    ]
    if not candidates:
        return None
    latest = max(candidates, key=lambda f: (f["end"], f["filed"]))  # an amendment wins
    if len(fy_ends) < 2:
        raise EdgarError(
            "no prior fiscal year to match the 10-Q's prior-year comparatives (a recent "
            "IPO or spin-off?)"
        )
    return _QuarterlyFiling(
        accn=str(latest.get("accn", "")), form=latest["form"],
        end=date.fromisoformat(latest["end"]),
        last_fy_end=last_fy_end, prior_fy_end=fy_ends[-2],
    )


def _ytd_fact(
    us_gaap: Mapping, tag: str, filing: _QuarterlyFiling, prior_year: bool
) -> Fact | None:
    """A year-to-date fact from `filing`: the current YTD (ending on the 10-Q's date) or the
    prior-year comparative (the latest period in the 10-Q starting after the prior FY end).

    Matched on the START date, the day after a fiscal year end, which also tells a YTD
    figure apart from the 3-month figure beside it. Not on length: Coca-Cola's 9-month
    YTDs are 274 and 268 days, because its quarters end on Fridays.
    """
    fy_end = filing.prior_fy_end if prior_year else filing.last_fy_end
    expected_start = fy_end + timedelta(days=1)
    matches = [
        f for f in _raw_facts(us_gaap, tag, USD)
        if str(f.get("accn", "")) == filing.accn and "start" in f
        and abs((date.fromisoformat(f["start"]) - expected_start).days) <= YTD_START_TOLERANCE_DAYS
        and (date.fromisoformat(f["end"]) <= filing.last_fy_end if prior_year
             else date.fromisoformat(f["end"]) == filing.end)
    ]
    if not matches:
        return None
    return _fact(max(matches, key=lambda f: f["end"]), tag)


def _ytd_pair(
    us_gaap: Mapping, tags: Sequence[str], filing: _QuarterlyFiling
) -> tuple[float, float, list[Fact]] | None:
    """(current YTD, prior YTD, facts) summed over `tags`; None unless every tag has both."""
    current = [_ytd_fact(us_gaap, tag, filing, prior_year=False) for tag in tags]
    prior = [_ytd_fact(us_gaap, tag, filing, prior_year=True) for tag in tags]
    if any(f is None for f in current + prior):
        return None
    return sum(f.value for f in current), sum(f.value for f in prior), current + prior


def ltm_figures(us_gaap: Mapping, through: date | None = None) -> LtmFigures:
    """LTM revenue, operating income, D&A and net income (methodology.md "Trading comps").

    Latest filing a 10-K → that fiscal year. A 10-Q → last FY + current YTD − prior YTD,
    both YTD figures from that one 10-Q (it restates the comparative on its own basis,
    the reason working capital also takes each year from one filing). `through` limits
    the latest period end, for testing as of an earlier filing.

    Each line's YTD tries the fiscal year's own tag first, then the line's other tags.
    D&A uses exactly the fiscal year's definition (the cash-flow tag, or depreciation +
    amortisation from the notes); if the 10-Q lacks it, LTM D&A = last FY D&A, with a
    warning. Raises EdgarError if revenue, operating income or net income can't be built.
    """
    revenue_facts = annual_facts(us_gaap, REVENUE_TAGS)
    fy_ends = fiscal_year_ends(revenue_facts, 2, through)
    if not fy_ends:
        raise EdgarError("no annual (10-K) revenue to build an LTM from")
    last_fy = fy_ends[-1]
    filing = _latest_quarterly_filing(us_gaap, fy_ends, through)
    sources: dict[str, str] = {}
    warnings: list[str] = []
    prior_ytd_end: dict[str, date] = {}  # line → where its prior-year YTD ends

    def fy_only(label: str, fy: Fact) -> float:
        sources[label] = f"FY{last_fy.year} {fy.value:,.0f}; {_source([fy])}"
        return fy.value

    def build(label: str, fy: Fact, candidates: Sequence[Sequence[str]]) -> float | None:
        """FY + current YTD − prior YTD with the first tag set the 10-Q has for both."""
        if filing is None:
            return fy_only(label, fy)
        for tags in dict.fromkeys(tuple(t) for t in candidates):
            pair = _ytd_pair(us_gaap, tags, filing)
            if pair:
                current, prior, facts = pair
                value = fy.value + current - prior
                prior_ytd_end[label] = facts[-1].end
                sources[label] = (
                    f"FY{last_fy.year} {fy.value:,.0f} + YTD {current:,.0f} − prior YTD "
                    f"{prior:,.0f} = {value:,.0f}; {_source([fy, *facts])}"
                )
                return value
        return None

    def required(label: str, tags: Sequence[str], fy_facts: Mapping[date, Fact] | None = None) -> float:
        fy = (annual_facts(us_gaap, tags) if fy_facts is None else fy_facts).get(last_fy)
        if fy is None:
            raise EdgarError(f"no {label} reported for FY{last_fy.year}")
        value = build(label, fy, [(fy.tag,), *((t,) for t in tags)])
        if value is None:
            raise EdgarError(
                f"the {filing.form} for the period to {filing.end} has no year-to-date "
                f"{label} with a prior-year comparative"
            )
        return value

    revenue = required("Revenue", REVENUE_TAGS, revenue_facts)
    operating_income = required("Operating income", OPERATING_INCOME_TAGS)
    net_income = required("Net income", NET_INCOME_TAGS)

    da_fy = _da_facts(us_gaap, [last_fy])[0].get(last_fy)
    if da_fy is None:
        da = 0.0
        sources["D&A"] = f"not reported for FY{last_fy.year} (0)"
        warnings.append(f"LTM D&A: not reported for FY{last_fy.year}; set to 0, so EBITDA = EBIT.")
    else:
        da = build("D&A", da_fy, [da_fy.tag.split("+")])  # the FY's own definition only
        if da is None:
            da = fy_only("D&A", da_fy)
            sources["D&A"] += "; last FY used (no year-to-date D&A in the 10-Q)"
            warnings.append(
                f"LTM D&A: the 10-Q to {filing.end} doesn't report year-to-date D&A on the "
                f"same basis as FY{last_fy.year}; used FY{last_fy.year} D&A, so LTM EBITDA = "
                "LTM EBIT + last FY D&A."
            )
        da = abs(da)  # a positive amount, as in the annual history

    if filing is None:
        period_end, basis = last_fy, f"FY{last_fy.year} (10-K)"
    else:
        period_end = filing.end
        basis = (
            f"FY{last_fy.year} + YTD to {filing.end} − YTD to "
            f"{prior_ytd_end['Revenue']} ({filing.form})"
        )
    return LtmFigures(
        period_end=period_end, basis=basis, revenue=revenue,
        operating_income=operating_income, da=da, net_income=net_income,
        sources=sources, warnings=tuple(warnings),
    )


def normalize_ticker(ticker: str) -> str:
    """Upper case; SEC writes share classes with a dash (BRK.B → BRK-B)."""
    return ticker.strip().upper().replace(".", "-")


def find_cik(ticker: str, tickers_json: Mapping) -> tuple[int, str]:
    """(CIK, company title) for a ticker, from SEC's company_tickers.json."""
    wanted = normalize_ticker(ticker)
    for row in tickers_json.values():
        if str(row.get("ticker", "")).upper() == wanted:
            return int(row["cik_str"]), str(row.get("title", wanted))
    raise EdgarError(f"Ticker {wanted!r} not found in SEC's list of US-listed companies.")


# --- Fetching ----------------------------------------------------------------------------
def user_agent_from_env() -> str:
    """The User-Agent from the environment, else from the project's .env file."""
    load_dotenv(ENV_FILE, override=False)  # a real environment variable wins (e.g. on a host)
    value = os.environ.get(USER_AGENT_ENV_VAR, "").strip()
    if "@" not in value:
        raise EdgarError(
            f"{USER_AGENT_ENV_VAR} is not set. The SEC requires a contact for automated "
            f"requests: add a line {USER_AGENT_ENV_VAR}=\"<your name> <your email address>\" "
            f"to {ENV_FILE.name} in the project folder."
        )
    return value


class EdgarClient:
    """SEC JSON fetcher: User-Agent, throttle, retries with backoff, disk cache."""

    def __init__(
        self,
        user_agent: str | None = None,
        cache_dir: Path | None = DEFAULT_CACHE_DIR,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.user_agent = user_agent or user_agent_from_env()
        self.cache_dir = cache_dir  # None disables the disk cache
        self.session = session or requests.Session()
        self._sleep, self._clock = sleep, clock
        self._last_request: float | None = None

    def get_json(self, url: str, cache_name: str, max_age_hours: float) -> dict:
        path = self.cache_dir / cache_name if self.cache_dir else None
        if path and path.exists() and time.time() - path.stat().st_mtime < max_age_hours * SECONDS_PER_HOUR:
            return json.loads(path.read_text())
        data = self._fetch(url)
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data))
            tmp.replace(path)  # atomic: a crash never leaves a half-written cache file
        return data

    def _throttle(self) -> None:
        if self._last_request is not None:
            wait = MIN_SECONDS_BETWEEN_REQUESTS - (self._clock() - self._last_request)
            if wait > 0:
                self._sleep(wait)
        self._last_request = self._clock()

    def _fetch(self, url: str) -> dict:
        headers = {"User-Agent": self.user_agent, "Accept-Encoding": "gzip, deflate"}
        delay, problem = BACKOFF_SECONDS, ""
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._throttle()
            try:
                response = self.session.get(url, headers=headers, timeout=REQUEST_TIMEOUT_SECONDS)
            except requests.RequestException as err:
                problem = f"network error ({type(err).__name__})"
            else:
                if response.status_code == 200:
                    try:
                        return response.json()
                    except ValueError:
                        problem = "a response that isn't JSON"
                elif response.status_code == 404:
                    raise EdgarError(f"SEC has no data at {url} (404).")
                elif response.status_code == 403:
                    raise EdgarError(
                        f"SEC refused the request (403). Check that {USER_AGENT_ENV_VAR} in "
                        f"{ENV_FILE.name} is your name followed by your email address."
                    )
                elif response.status_code in RETRY_STATUS_CODES:
                    problem = f"HTTP {response.status_code}"
                else:
                    raise EdgarError(f"SEC returned HTTP {response.status_code} for {url}.")
            if attempt < MAX_ATTEMPTS:
                self._sleep(delay)
                delay *= 2
        raise EdgarError(f"Couldn't reach SEC EDGAR after {MAX_ATTEMPTS} attempts: {problem}.")


@lru_cache(maxsize=1)
def default_client() -> EdgarClient:
    """One shared client per process, so the throttle covers every request."""
    return EdgarClient()


def load_edgar(ticker: str, client: EdgarClient | None = None) -> EdgarData:
    """Fetch and parse a company's EDGAR data. Raises EdgarError with a clear message."""
    client = client or default_client()
    tickers = client.get_json(TICKERS_URL, "company_tickers.json", TICKERS_CACHE_HOURS)
    cik, _ = find_cik(ticker, tickers)
    submissions = client.get_json(
        SUBMISSIONS_URL.format(cik=cik), f"submissions_{cik}.json", FILINGS_CACHE_HOURS
    )
    facts = client.get_json(
        COMPANYFACTS_URL.format(cik=cik), f"companyfacts_{cik}.json", FILINGS_CACHE_HOURS
    )
    return parse_edgar(normalize_ticker(ticker), cik, submissions, facts)
