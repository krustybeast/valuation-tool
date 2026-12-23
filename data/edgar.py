"""SEC EDGAR: reported financials for a US-listed company (Phase 3).

Two layers:
- **Fetching** (EdgarClient): SEC's JSON APIs (and, when operating income isn't tagged,
  the latest 10-K's XBRL calculation linkbase) with the User-Agent the SEC requires, a
  throttle under its 10 requests/second limit, retries with backoff, and a disk cache.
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
import xml.etree.ElementTree as ET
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
# A filing's folder: its file list, and the XBRL calculation linkbase used to derive
# operating income when it isn't tagged.
FILING_INDEX_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/index.json"
FILING_FILE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/{name}"
CALCULATION_FILE_SUFFIX = "_cal.xml"

# SEC fair-access limit is 10 requests/second; stay at half of it.
MIN_SECONDS_BETWEEN_REQUESTS = 0.2
REQUEST_TIMEOUT_SECONDS = 30
MAX_ATTEMPTS = 3  # first try + 2 retries
BACKOFF_SECONDS = 1.0  # doubled after each failed attempt: 1 s, 2 s
RETRY_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
SECONDS_PER_HOUR = 3600
TICKERS_CACHE_HOURS = 7 * 24  # the ticker → CIK map changes rarely
FILINGS_CACHE_HOURS = 24  # new filings appear at most daily
FILING_FILES_CACHE_HOURS = 30 * 24  # a filed document never changes

# --- Parsing rules ----------------------------------------------------------------------
N_HISTORICAL_YEARS = 5  # matches the template's FY21–FY25
MIN_HISTORICAL_YEARS = 3  # fewer (a recent IPO) is too little history to set assumptions
ANNUAL_MIN_DAYS, ANNUAL_MAX_DAYS = 350, 380  # one fiscal year, incl. 52/53-week years
# Fallback year label when a 10-K's own fiscal year isn't usable: a year ending in the
# first week of January is a 52/53-week year that ran over (JNJ's FY2022 ended 1 Jan 2023).
JANUARY_RUNOVER_DAYS = 7
# XBRL calculation linkbase (operating income fallback).
LINKBASE_NS = "{http://www.xbrl.org/2003/linkbase}"
XLINK_NS = "{http://www.w3.org/1999/xlink}"
CALCULATION_MAX_DEPTH = 10  # guards against a malformed linkbase with a cycle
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
# The "excluding acquired in-process R&D" tag comes first: a company tagging both uses the
# plain tag for its acquired IPR&D line (Johnson & Johnson: 0 / 0 / 483 / 1,841 / 109 vs
# R&D of ~14,000–17,000), and acquired IPR&D is a one-off outside the R&D run rate.
RD_TAGS = (
    "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost",
    "ResearchAndDevelopmentExpense",
)
GROSS_PROFIT_TAGS = ("GrossProfit",)
# Operating income fallback (methodology.md "Live data"): pre-tax income from continuing
# operations, before or after equity-method income depending on the filer.
PRETAX_INCOME_TAGS = (
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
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
# Non-operating lines the operating income fallback removes from pre-tax income. Values
# keep XBRL's signs: expenses positive, "income (expense)" lines positive when income.
INTEREST_INCOME_TAGS = ("InvestmentIncomeInterest", "InterestIncomeOther", "InvestmentIncomeInterestAndDividend")
NET_INTEREST_TAGS = (
    "InterestIncomeExpenseNonoperatingNet", "InterestIncomeExpenseNet", "InterestRevenueExpenseNet",
)
OTHER_NONOPERATING_TAGS = ("OtherNonoperatingIncomeExpense",)
# A total that often already includes interest (Eli Lilly's "other income (expense)"), so
# it's used only where the 10-K's calculation shows it adding up into pre-tax income.
TOTAL_NONOPERATING_TAGS = ("NonoperatingIncomeExpense",)
# Honeywell tags its interest line "interest and debt expense" (interest + debt costs).
NONOPERATING_INTEREST_EXPENSE_TAGS = INTEREST_EXPENSE_TAGS + ("InterestAndDebtExpense",)
NONOPERATING_LINES = {
    "interest expense": NONOPERATING_INTEREST_EXPENSE_TAGS,
    "interest income": INTEREST_INCOME_TAGS,
    "net interest income": NET_INTEREST_TAGS,
    "other non-operating income": OTHER_NONOPERATING_TAGS,
    "non-operating income (total)": TOTAL_NONOPERATING_TAGS,
}
# Without the 10-K's calculation: pre-tax income + interest expense − interest income −
# other non-operating income (each line's effect on pre-tax income: −1 expense, +1 income).
# Filers with no gross interest expense line report net interest instead (Nike).
LITERAL_WITH_GROSS_INTEREST = {"interest expense": -1, "interest income": 1, "other non-operating income": 1}
LITERAL_WITH_NET_INTEREST = {"net interest income": 1, "other non-operating income": 1}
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
    # Last resort: the cash flow statement's total, which adds restricted cash (usually
    # small). P&G, Chevron and Starbucks tag only this on recent balance sheets; without it
    # their latest cash date, and so the whole balance sheet, was years old (P&G: 2019).
    "Cash & equivalents": (
        "CashAndCashEquivalentsAtCarryingValue", "Cash",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
    ),
    "Current marketable securities": (
        "MarketableSecuritiesCurrent",
        "AvailableForSaleSecuritiesDebtSecuritiesCurrent",
        "MarketableSecurities",  # Coca-Cola: a current-asset line without "Current"
        "DebtSecuritiesCurrent",  # NVIDIA's balance sheet line since late 2025
    ),
    "Short-term investments": ("ShortTermInvestments", "OtherShortTermInvestments"),
    "Non-current marketable securities": (
        "MarketableSecuritiesNoncurrent",
        "AvailableForSaleSecuritiesDebtSecuritiesNoncurrent",
        "DebtSecuritiesNoncurrent",
    ),
}
# Broad "debt securities" tags that some filers use only in a note breaking down another
# line. Used only when the component named here is not reported on the date, so the same
# securities are never counted twice. (Pfizer: short-term investments 12,448 = AFS debt
# 9,118 + held-to-maturity 1,680 + equity securities 1,650.)
SECURITIES_TAGS_NOT_WITH = {
    "AvailableForSaleSecuritiesDebtSecuritiesCurrent": "Short-term investments",
    "DebtSecuritiesCurrent": "Short-term investments",
}
SECURITIES_COMPONENTS = (
    "Current marketable securities", "Short-term investments", "Non-current marketable securities",
)
# Total available-for-sale debt securities (a note figure; NVIDIA tags it). It can include
# securities already in cash equivalents, so it's counted only when no securities line is
# reported AND cash equivalents are reported as 0. Otherwise it's left out with a warning.
AFS_DEBT_TOTAL_TAGS = ("AvailableForSaleSecuritiesDebtSecurities",)
AFS_DEBT_TOTAL_LABEL = "Available-for-sale debt securities"
CASH_EQUIVALENTS_TAGS = ("CashEquivalentsAtCarryingValue",)
# Operating leases are excluded: EBIT already bears the lease cost. The
# "…AndCapitalLeaseObligations" fallbacks include finance leases, which are debt-like.
DEBT_COMPONENTS = {
    "Long-term debt, current": ("LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent"),
    "Long-term debt, non-current": ("LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"),
    "Commercial paper": ("CommercialPaper",),
    "Short-term borrowings": ("ShortTermBorrowings", "OtherShortTermBorrowings"),
}
# Used only when the current/non-current split isn't reported on the balance sheet date.
# Chevron tags only the second, which includes finance leases (debt-like, as above).
LONG_TERM_DEBT_TOTAL_TAGS = ("LongTermDebt", "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities")
LONG_TERM_DEBT_TOTAL_LABEL = "Long-term debt (current + non-current)"
LONG_TERM_DEBT_SPLIT = ("Long-term debt, current", "Long-term debt, non-current")
# A balance-sheet total that INCLUDES commercial paper and other short-term borrowings
# (Coca-Cola's "Loans and notes payable" = CP 1,495 + other 56 at FY25). Used only when
# neither part is reported on the date, so commercial paper is never counted twice.
SHORT_TERM_DEBT_TOTAL_TAGS = ("NotesAndLoansPayable",)
SHORT_TERM_DEBT_TOTAL_LABEL = "Loans & notes payable (incl. commercial paper)"
SHORT_TERM_DEBT_PARTS = ("Commercial paper", "Short-term borrowings")
# "Debt due within one year" in one figure (P&G: 17,028 at 30 Sep 2026) = current
# long-term debt + commercial paper + short-term borrowings. Used only when none of those
# parts is reported on the date (and no total above replaced one of them).
CURRENT_DEBT_TOTAL_TAGS = ("DebtCurrent",)
CURRENT_DEBT_TOTAL_LABEL = "Debt due within one year (incl. commercial paper)"
CURRENT_DEBT_PARTS = ("Long-term debt, current", "Commercial paper", "Short-term borrowings")
# Not part of EV (matching the DCF bridge): read only so the comps can warn when a peer's
# minority interest is large enough to distort its EV multiples.
MINORITY_INTEREST_TAGS = ("MinorityInterest",)
MINORITY_INTEREST_LABEL = "Minority interest"

COVER_SHARES_TAG = "EntityCommonStockSharesOutstanding"  # dei: cover page, latest count
# Cover count vs the last fiscal year's basic weighted average (both basic): a bigger gap
# means a split, spin-off, large buyback or issuance, or a tagging error. Warned, not fixed.
COVER_SHARES_MAX_GAP = 0.20
# Annual history ending this long before the latest balance sheet means a newer 10-K's
# revenue is under a tag that isn't read (a 10-Q is at most ~9 months after a FY end).
HISTORY_MAX_LAG_DAYS = 400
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

    `fiscal_years` are the company's own labels (see `fiscal_year_labels`): unique and
    consecutive, e.g. JNJ's year ending 1 Jan 2023 is FY2022.
    """

    fiscal_year_ends: tuple[date, ...]
    fiscal_years: tuple[int, ...]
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
    operating_income_derived: bool = False  # True when OperatingIncomeLoss isn't used


@dataclass(frozen=True)
class BalanceSheet:
    as_of: date
    cash_components: dict[str, float]  # $M; 0 where not reported
    debt_components: dict[str, float]  # $M; 0 where not reported
    sources: dict[str, str]
    # Same date; NOT in cash or debt (EV excludes it, as the DCF bridge does). Comps only.
    minority_interest: float = 0.0
    warnings: tuple[str, ...] = ()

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
class IncomeStatementLayout:
    """How a 10-K's income statement adds non-operating lines into pre-tax income, read
    from the filing's XBRL calculation linkbase. Operating income = pre-tax income − Σ
    effect × line, so each line is removed exactly once, with the filer's own sign."""

    effects: dict[str, float]  # NONOPERATING_LINES label → +1 (adds to pre-tax income) / −1
    concepts: dict[str, str]  # label → the us-gaap tag the 10-K used
    company_lines: tuple[str, ...]  # company-specific lines (not in companyfacts), kept in EBIT
    source: str = ""  # which filing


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


def _runover_label(end: date) -> int:
    """The calendar year a fiscal year ends in, or the year before for one ending in the
    first week of January (a 52/53-week year that ran over)."""
    return end.year - 1 if end.month == 1 and end.day <= JANUARY_RUNOVER_DAYS else end.year


def fiscal_year_labels(us_gaap: Mapping, ends: Sequence[date]) -> tuple[int, ...]:
    """Each fiscal year's label, as the company names it: the `fy` of the 10-K that first
    reported the year (its own annual report; later 10-Ks repeat it under their own `fy`).

    Companies differ, so no date rule fits all: Home Depot calls the year ending
    2 Feb 2025 fiscal 2024, Walmart calls the year ending 31 Jan 2025 fiscal 2025.
    Used only if every label is the end year or the one before and the labels run
    consecutively; otherwise all labels count back from the last year's
    `_runover_label`, so they are always unique and consecutive.
    """
    own: list[int | None] = []
    for end in ends:
        reported = [
            f for tag in REVENUE_TAGS for f in _annual_raw(us_gaap, tag)
            if f["end"] == end.isoformat() and f.get("fp") == "FY"
        ]
        first = min(reported, key=lambda f: f["filed"], default=None)
        fy = first.get("fy") if first else None
        own.append(fy if isinstance(fy, int) and fy in (end.year - 1, end.year) else None)
    if None not in own and all(b == a + 1 for a, b in zip(own, own[1:])):
        return tuple(own)
    last = _runover_label(ends[-1])
    return tuple(range(last - len(ends) + 1, last + 1))


def annual_history(
    us_gaap: Mapping,
    n_years: int = N_HISTORICAL_YEARS,
    through: date | None = None,
    layout: IncomeStatementLayout | None = None,
) -> AnnualHistory:
    """The last `n_years` fiscal years (ending on or before `through`, if given).

    `layout` (from the latest 10-K's calculation linkbase) is used only if operating
    income has to be derived.
    """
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

    labels = fiscal_year_labels(us_gaap, ends)
    fy = dict(zip(ends, labels))
    sources: dict[str, str] = {}
    warnings: list[str] = []

    def line(label: str, tags: Sequence[str], required: bool, absolute: bool = False,
             facts: Mapping[date, Fact] | None = None):
        facts = annual_facts(us_gaap, tags) if facts is None else facts
        missing = [e for e in ends if e not in facts]
        if missing:
            years = ", ".join(f"FY{fy[e]}" for e in missing)
            if required:
                raise EdgarError(f"No {label} reported for {years} (tags tried: {', '.join(tags)}).")
            warnings.append(f"{label}: not reported for {years}; set to 0.")
        found = [facts[e] for e in ends if e in facts]
        sources[label] = _source(found) if found else "not reported (set to 0)"
        values = tuple(facts[e].value if e in facts else 0.0 for e in ends)
        return tuple(abs(v) for v in values) if absolute else values

    revenue = line("Revenue", REVENUE_TAGS, required=True, facts=revenue_facts)
    reported_oi = annual_facts(us_gaap, OPERATING_INCOME_TAGS)
    derived = not all(e in reported_oi for e in ends)
    if derived:
        operating_income, oi_source, oi_warning = derive_operating_income(
            us_gaap, ends, labels, revenue, layout
        )
        sources["Operating income"] = oi_source
        warnings.append(oi_warning)
    else:
        operating_income = line("Operating income", OPERATING_INCOME_TAGS, required=True,
                                facts=reported_oi)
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
        fiscal_years=labels,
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
        operating_income_derived=derived,
    )


def _effect_terms(effects: Mapping[str, float]) -> str:
    """'+ interest expense − interest income …': what pre-tax income is adjusted by."""
    return " ".join(f"{'+' if w < 0 else '−'} {label}" for label, w in effects.items())


def derive_operating_income(
    us_gaap: Mapping,
    ends: Sequence[date],
    labels: Sequence[int],
    revenue: Sequence[float],
    layout: IncomeStatementLayout | None,
) -> tuple[tuple[float, ...], str, str]:
    """Operating income when OperatingIncomeLoss isn't reported for every year.

    Every year is derived the same way (never a mix of reported and derived years), so
    margins stay comparable. Methods, first that covers every year:
    1. Pre-tax income − non-operating lines. With `layout`, exactly the lines and signs
       in the 10-K's income statement calculation. Without it, pre-tax income + interest
       expense − interest income − other non-operating income (or − net interest income
       where no gross interest expense is tagged), each where tagged.
    2. Gross profit (or revenue − COGS) − SG&A − R&D.
    Returns (values, source, warning). Raises EdgarError if neither method works.
    """
    fy = dict(zip(ends, labels))
    pretax = annual_facts(us_gaap, PRETAX_INCOME_TAGS)
    lines = {label: annual_facts(us_gaap, tags) for label, tags in NONOPERATING_LINES.items()}
    reported = annual_facts(us_gaap, OPERATING_INCOME_TAGS)
    have = [e for e in ends if e in reported]
    if have:
        tagged = (f"us-gaap:OperatingIncomeLoss is reported for {len(have)} of {len(ends)} years "
                  f"({', '.join(f'FY{fy[e]}' for e in have)}), so every year is derived the same way "
                  "to keep margins comparable")
    else:
        tagged = "not tagged (no us-gaap:OperatingIncomeLoss)"

    def compare(values: Sequence[float]) -> str:
        pairs = [f"FY{fy[e]} {v:,.0f} vs {reported[e].value:,.0f}"
                 for e, v in zip(ends, values) if e in reported]
        return f" Derived vs reported: {'; '.join(pairs)}." if pairs else ""

    # 1. Pre-tax income − non-operating lines.
    if all(e in pretax for e in ends):
        if layout is not None:
            effects_by_year = [dict(layout.effects) for _ in ends]
        else:
            effects_by_year = [
                LITERAL_WITH_GROSS_INTEREST if e in lines["interest expense"]
                else LITERAL_WITH_NET_INTEREST if e in lines["net interest income"]
                else None
                for e in ends
            ]
        if None not in effects_by_year:
            values, not_reported, used = [], [], [pretax[e] for e in ends]
            for e, effects in zip(ends, effects_by_year):
                removed = 0.0
                for label, w in effects.items():
                    fact = lines[label].get(e)
                    if fact is None:
                        not_reported.append(f"{label} FY{fy[e]}")
                        continue
                    removed += w * fact.value
                    used.append(fact)
                values.append(pretax[e].value - removed)
            last = ends[-1]
            contributions = [  # each line's signed effect on EBIT: −effect × value
                -w * lines[label][last].value
                for label, w in effects_by_year[-1].items() if last in lines[label]
            ]
            arithmetic = " ".join(
                [f"{pretax[last].value:,.0f}"]
                + [f"{'+' if c >= 0 else '−'} {abs(c):,.0f}" for c in contributions]
            )
            terms = _effect_terms(effects_by_year[-1])
            if layout is not None:
                how = (f"pre-tax income {terms}: the non-operating lines and signs of the income "
                       f"statement calculation in the {layout.source or 'latest 10-K'}")
                if layout.company_lines:
                    how += (f"; company-specific lines stay in EBIT: "
                            f"{', '.join(layout.company_lines)}")
            else:
                variants = sorted({_effect_terms(x) for x in effects_by_year})
                how = (f"pre-tax income {' / '.join(variants)}, where tagged. The 10-K's calculation "
                       "linkbase wasn't available, so if the company reports interest inside "
                       "\"other (income) expense\", interest may be counted twice")
            gaps = f" Not reported, counted as 0: {', '.join(not_reported)}." if not_reported else ""
            source = (f"derived: {how}. FY{fy[last]}: {arithmetic} = {values[-1]:,.0f}. "
                      f"{_source(used)}.{gaps}")
            warning = (f"Operating income: {tagged}. Derived as {how}. Check it against the "
                       f"10-K income statement.{gaps}{compare(values)}")
            return tuple(values), source, warning

    # 2. Gross profit − SG&A − R&D.
    gross = annual_facts(us_gaap, GROSS_PROFIT_TAGS)
    cogs = annual_facts(us_gaap, COGS_TAGS)
    rd = annual_facts(us_gaap, RD_TAGS)
    sga, sga_source = _reported_sga(us_gaap, ends)
    if all(e in gross or e in cogs for e in ends) and None not in sga:
        values, used = [], []
        for e, rev, s in zip(ends, revenue, sga):
            gp = gross[e].value if e in gross else rev - cogs[e].value
            used.append(gross[e] if e in gross else cogs[e])
            if e in rd:
                used.append(rd[e])
            values.append(gp - s - (rd[e].value if e in rd else 0.0))
        how = ("gross profit (or revenue − COGS) − SG&A − R&D. No pre-tax income and interest "
               "lines to work from; other operating lines (restructuring, amortisation, "
               "impairments) are left out, so EBIT may be overstated")
        source = (f"derived: {how}. FY{fy[ends[-1]]}: {values[-1]:,.0f}. {_source(used)}; "
                  f"SG&A: {sga_source}.")
        warning = (f"Operating income: {tagged}. Derived as {how}. Check it against the 10-K "
                   f"income statement.{compare(values)}")
        return tuple(values), source, warning

    missing = [f"FY{fy[e]}" for e in ends if e not in reported]
    raise EdgarError(
        f"No Operating income reported for {', '.join(missing)}, and it can't be derived: "
        "the filings tag neither pre-tax income with interest lines nor gross profit, "
        "SG&A and R&D for every year."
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
    used: dict[str, Fact] = {}
    warnings: list[str] = []

    def read(components: Mapping[str, Sequence[str]]) -> dict[str, float]:
        values = {}
        for label, tags in components.items():
            fact = instant_facts(us_gaap, tags).get(as_of)
            values[label] = fact.value if fact else 0.0
            sources[label] = _source([fact]) if fact else "not reported (0)"
            if fact:
                used[label] = fact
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
    for label, fact in list(used.items()):
        overlapping = SECURITIES_TAGS_NOT_WITH.get(fact.tag)
        if overlapping and cash.get(overlapping):
            cash[label] = 0.0
            sources[label] = (
                f"not counted: us-gaap:{fact.tag} ({fact.value:,.0f}) may be part of "
                f"{overlapping.lower()}"
            )
    if not any(cash[label] for label in SECURITIES_COMPONENTS):
        afs = instant_facts(us_gaap, AFS_DEBT_TOTAL_TAGS).get(as_of)
        if afs and afs.value > 0:
            equivalents = instant_facts(us_gaap, CASH_EQUIVALENTS_TAGS).get(as_of)
            if equivalents is not None and equivalents.value == 0:
                cash[AFS_DEBT_TOTAL_LABEL] = afs.value
                sources[AFS_DEBT_TOTAL_LABEL] = (
                    f"{_source([afs])}; no marketable securities line is reported and cash "
                    "equivalents are 0, so none of it is already in cash & equivalents"
                )
            else:
                warnings.append(
                    f"Cash: {afs.value:,.0f} of available-for-sale debt securities "
                    f"(us-gaap:AvailableForSaleSecuritiesDebtSecurities, {as_of:%d %b %Y}) not "
                    "counted. No marketable securities line is tagged, and the filing doesn't "
                    "say how much of that total is already in cash & equivalents, so adding it "
                    "could double count. Check the balance sheet and add any marketable "
                    "securities to cash by hand."
                )
    debt = read(DEBT_COMPONENTS)
    debt = use_total_if_parts_missing(
        debt, LONG_TERM_DEBT_SPLIT, LONG_TERM_DEBT_TOTAL_LABEL, LONG_TERM_DEBT_TOTAL_TAGS
    )
    debt = use_total_if_parts_missing(
        debt, SHORT_TERM_DEBT_PARTS, SHORT_TERM_DEBT_TOTAL_LABEL, SHORT_TERM_DEBT_TOTAL_TAGS
    )
    if all(label in debt for label in CURRENT_DEBT_PARTS):
        debt = use_total_if_parts_missing(
            debt, CURRENT_DEBT_PARTS, CURRENT_DEBT_TOTAL_LABEL, CURRENT_DEBT_TOTAL_TAGS
        )
    minority = instant_facts(us_gaap, MINORITY_INTEREST_TAGS).get(as_of)
    sources[MINORITY_INTEREST_LABEL] = (
        _source([minority]) + "; not in EV" if minority else "not reported (0)"
    )
    return BalanceSheet(
        as_of=as_of, cash_components=cash, debt_components=debt, sources=sources,
        minority_interest=minority.value if minority else 0.0,
        warnings=tuple(warnings),
    )


def shares_outstanding(
    us_gaap: Mapping, dei: Mapping, fiscal_year_end: date, label: int | None = None
) -> tuple[SharesOutstanding, list[str]]:
    """Latest cover-page shares + the fiscal year's dilution. Returns (shares, warnings).
    `label` names the fiscal year in messages (default: the year it ends in)."""
    warnings: list[str] = []
    basic = annual_facts(us_gaap, BASIC_WEIGHTED_SHARES_TAGS, SHARES).get(fiscal_year_end)
    diluted = annual_facts(us_gaap, DILUTED_WEIGHTED_SHARES_TAGS, SHARES).get(fiscal_year_end)
    if diluted is None and basic is None:
        raise EdgarError(
            f"No weighted-average share count reported for FY{label or fiscal_year_end.year}."
        )
    basic_m = basic.value if basic else diluted.value
    diluted_m = diluted.value if diluted else basic.value
    if basic is None or diluted is None:
        warnings.append("Shares: basic or diluted weighted average missing; dilution set to 0.")

    cover = _latest_cover_shares(dei)
    if cover is not None and cover[1] < fiscal_year_end:
        # Stale: a company that stopped tagging a total (Nike's latest is July 2015, before
        # its 2-for-1 split: 855m vs 1,481m now). Counts from before the last year end are
        # never used.
        stale = (f" (the latest, {cover[0]:,.1f}m on {cover[1]:%d %b %Y}, is older than the "
                 f"FY{label or fiscal_year_end.year} year end)")
        cover = None
    else:
        stale = " (common with several share classes)"
    if cover is None:
        warnings.append(
            f"Shares: no current cover-page share count{stale}; "
            "using the diluted weighted average instead. Check it."
        )
        cover_m, cover_date = diluted_m, fiscal_year_end
        basic_m = diluted_m  # no dilution on top of a figure that already includes it
    else:
        cover_m, cover_date = cover
        gap = cover_m / basic_m - 1 if basic_m else 0.0
        if abs(gap) > COVER_SHARES_MAX_GAP:
            warnings.append(
                f"Shares: the cover-page count ({cover_m:,.1f}m on {cover_date:%d %b %Y}) is "
                f"{gap:+.0%} vs the FY{label or fiscal_year_end.year} basic weighted average "
                f"({basic_m:,.1f}m): a split, spin-off, large buyback or issuance, or a "
                "tagging error. The cover count is used; check it."
            )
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


def income_statement_layout(calculation_xml: str, source: str = "") -> IncomeStatementLayout | None:
    """The non-operating lines in a 10-K's income statement calculation (XBRL linkbase).

    Finds the calculation tree that adds up to pre-tax income from revenue or gross profit
    (the income statement; the largest such tree, so not a segment note). Walks it from
    pre-tax income, multiplying the weights on the way down: a known non-operating line
    is recorded with its overall effect (+1 adds to pre-tax income, −1 subtracts) and not
    walked into, so a line inside another (Merck's interest, inside "other (income)
    expense, net") is never counted on its own. None if no such tree is found.
    """
    try:
        root = ET.fromstring(calculation_xml)
    except ET.ParseError:
        return None
    line_of = {tag: label for label, tags in NONOPERATING_LINES.items() for tag in tags}
    top_line = set(REVENUE_TAGS) | set(GROSS_PROFIT_TAGS)
    best: tuple[int, IncomeStatementLayout] | None = None
    for link in root.iter(f"{LINKBASE_NS}calculationLink"):
        concept = {
            loc.get(f"{XLINK_NS}label"): loc.get(f"{XLINK_NS}href", "").rsplit("#", 1)[-1]
            for loc in link.iter(f"{LINKBASE_NS}loc")
        }
        children: dict[str, list[tuple[str, float]]] = {}
        for arc in link.iter(f"{LINKBASE_NS}calculationArc"):
            if arc.get("use") == "prohibited":
                continue
            parent, child = concept.get(arc.get(f"{XLINK_NS}from")), concept.get(arc.get(f"{XLINK_NS}to"))
            if parent and child:
                children.setdefault(parent, []).append((child, float(arc.get("weight", "1"))))
        for pretax_tag in PRETAX_INCOME_TAGS:
            start = f"us-gaap_{pretax_tag}"
            if start not in children:
                continue
            effects: dict[str, float] = {}
            concepts: dict[str, str] = {}
            company: list[str] = []
            seen = {"nodes": 0, "top_line": False}

            def walk(node: str, weight: float, depth: int) -> None:
                seen["nodes"] += 1
                prefix, _, name = node.partition("_")
                if prefix == "us-gaap" and name in line_of:
                    label = line_of[name]
                    effects[label] = effects.get(label, 0.0) + weight
                    concepts[label] = name
                    return
                if prefix == "us-gaap" and name in top_line:
                    seen["top_line"] = True
                kids = children.get(node, [])
                if not kids and prefix != "us-gaap":
                    company.append(f"{prefix}:{name}")
                if depth < CALCULATION_MAX_DEPTH:
                    for child, w in kids:
                        walk(child, weight * w, depth + 1)

            walk(start, 1.0, 0)
            if not seen["top_line"]:
                continue  # e.g. the tax note's domestic + foreign split
            layout = IncomeStatementLayout(
                effects={k: v for k, v in effects.items() if v}, concepts=concepts,
                company_lines=tuple(dict.fromkeys(company)), source=source,
            )
            if best is None or seen["nodes"] > best[0]:
                best = (seen["nodes"], layout)
    return best[1] if best else None


def parse_edgar(
    ticker: str,
    cik: int,
    submissions: Mapping,
    companyfacts: Mapping,
    layout: IncomeStatementLayout | None = None,
) -> EdgarData:
    """Everything the model needs from EDGAR, as of the latest filings. `layout` is the
    latest 10-K's income statement calculation, needed only if operating income isn't
    tagged (load_edgar fetches it then)."""
    name = submissions.get("name") or companyfacts.get("entityName") or ticker
    sic, sic_description = check_industry(name, submissions)
    facts = companyfacts.get("facts", {})
    us_gaap, dei = facts.get("us-gaap", {}), facts.get("dei", {})
    if not us_gaap:
        raise EdgarError(f"{name} has no US GAAP financial data in EDGAR (IFRS filers aren't supported).")

    history = annual_history(us_gaap, layout=layout)
    sheet = balance_sheet(us_gaap)
    shares, share_warnings = shares_outstanding(
        us_gaap, dei, history.fiscal_year_ends[-1], label=history.fiscal_years[-1]
    )
    interest, year_end_debt, debt_sources = cost_of_debt_inputs(
        us_gaap, history.fiscal_year_ends, labels=history.fiscal_years
    )
    dates = _staleness_warnings(history, sheet)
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
        warnings=history.warnings + sheet.warnings + dates + tuple(share_warnings) + ltm_warnings,
        interest_expense=interest,
        fiscal_year_end_debt=year_end_debt,
        cost_of_debt_sources=debt_sources,
        ltm=ltm,
    )


def _staleness_warnings(history: AnnualHistory, sheet: BalanceSheet) -> tuple[str, ...]:
    """Dates that don't line up: a balance sheet older than the last fiscal year end (cash
    tagged differently in recent filings), or history that stops a year before the latest
    balance sheet (revenue tagged differently in the latest 10-K)."""
    last = history.fiscal_year_ends[-1]
    warnings = []
    if sheet.as_of < last:
        warnings.append(
            f"Balance sheet: the latest cash figure found is dated {sheet.as_of:%d %b %Y}, "
            f"before the FY{history.fiscal_years[-1]} year end ({last:%d %b %Y}), so cash and "
            "debt are stale. Enter current figures from the latest 10-K or 10-Q."
        )
    elif (sheet.as_of - last).days > HISTORY_MAX_LAG_DAYS:
        warnings.append(
            f"History: the last fiscal year found ends {last:%d %b %Y}, but the balance sheet "
            f"is dated {sheet.as_of:%d %b %Y}: a newer 10-K's revenue may be tagged in a way "
            "that isn't read, so the history may be a year or more out of date."
        )
    return tuple(warnings)


def cost_of_debt_inputs(
    us_gaap: Mapping, fiscal_year_ends: Sequence[date], labels: Sequence[int] | None = None
) -> tuple[float | None, tuple[float, ...], dict[str, str]]:
    """(latest FY interest expense, debt at the last two FY ends, sources). `labels`
    name the fiscal years in the sources (default: the years they end in).

    Debt at a fiscal year end uses the balance sheet rules above, read on exactly that
    date (the 10-K's own balance sheet), so it matches the year the interest is for.
    """
    last = fiscal_year_ends[-1]
    names = list(labels) if labels else [e.year for e in fiscal_year_ends]
    fact = annual_facts(us_gaap, INTEREST_EXPENSE_TAGS).get(last)
    sources = {"Interest expense": _source([fact]) if fact else f"not reported for FY{names[-1]}"}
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
        f"debt at FY{names[-2]} and FY{names[-1]} year ends (10-K balance sheets)"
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
    last_label = fiscal_year_labels(us_gaap, fy_ends)[-1]
    filing = _latest_quarterly_filing(us_gaap, fy_ends, through)
    sources: dict[str, str] = {}
    warnings: list[str] = []
    prior_ytd_end: dict[str, date] = {}  # line → where its prior-year YTD ends

    def fy_only(label: str, fy: Fact) -> float:
        sources[label] = f"FY{last_label} {fy.value:,.0f}; {_source([fy])}"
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
                    f"FY{last_label} {fy.value:,.0f} + YTD {current:,.0f} − prior YTD "
                    f"{prior:,.0f} = {value:,.0f}; {_source([fy, *facts])}"
                )
                return value
        return None

    def required(label: str, tags: Sequence[str], fy_facts: Mapping[date, Fact] | None = None) -> float:
        fy = (annual_facts(us_gaap, tags) if fy_facts is None else fy_facts).get(last_fy)
        if fy is None:
            raise EdgarError(f"no {label} reported for FY{last_label}")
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
        sources["D&A"] = f"not reported for FY{last_label} (0)"
        warnings.append(f"LTM D&A: not reported for FY{last_label}; set to 0, so EBITDA = EBIT.")
    else:
        da = build("D&A", da_fy, [da_fy.tag.split("+")])  # the FY's own definition only
        if da is None:
            da = fy_only("D&A", da_fy)
            sources["D&A"] += "; last FY used (no year-to-date D&A in the 10-Q)"
            warnings.append(
                f"LTM D&A: the 10-Q to {filing.end} doesn't report year-to-date D&A on the "
                f"same basis as FY{last_label}; used FY{last_label} D&A, so LTM EBITDA = "
                "LTM EBIT + last FY D&A."
            )
        da = abs(da)  # a positive amount, as in the annual history

    if filing is None:
        period_end, basis = last_fy, f"FY{last_label} (10-K)"
    else:
        period_end = filing.end
        basis = (
            f"FY{last_label} + YTD to {filing.end} − YTD to "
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
        return json.loads(self._cached(url, cache_name, max_age_hours, as_json=True))

    def get_text(self, url: str, cache_name: str, max_age_hours: float) -> str:
        """A text document (e.g. a filing's XBRL linkbase), cached like JSON."""
        return self._cached(url, cache_name, max_age_hours, as_json=False)

    def _cached(self, url: str, cache_name: str, max_age_hours: float, as_json: bool) -> str:
        path = self.cache_dir / cache_name if self.cache_dir else None
        if path and path.exists() and time.time() - path.stat().st_mtime < max_age_hours * SECONDS_PER_HOUR:
            return path.read_text()
        data = self._fetch(url, as_json)
        text = json.dumps(data) if as_json else data
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(text)
            tmp.replace(path)  # atomic: a crash never leaves a half-written cache file
        return text

    def _throttle(self) -> None:
        if self._last_request is not None:
            wait = MIN_SECONDS_BETWEEN_REQUESTS - (self._clock() - self._last_request)
            if wait > 0:
                self._sleep(wait)
        self._last_request = self._clock()

    def _fetch(self, url: str, as_json: bool = True) -> dict | str:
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
                    if not as_json:
                        return response.text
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
    us_gaap = facts.get("facts", {}).get("us-gaap", {})
    ends = fiscal_year_ends(annual_facts(us_gaap, REVENUE_TAGS), N_HISTORICAL_YEARS, None)
    layout = None
    if ends and not all(e in annual_facts(us_gaap, OPERATING_INCOME_TAGS) for e in ends):
        layout = fetch_income_statement_layout(client, cik, submissions, ends[-1])
    return parse_edgar(normalize_ticker(ticker), cik, submissions, facts, layout)


def annual_report_filing(submissions: Mapping, fiscal_year_end: date) -> tuple[str, str] | None:
    """(accession number, period end) of the 10-K for `fiscal_year_end`, else the latest
    10-K in the submissions' recent filings (listed newest first). None if there is none."""
    recent = submissions.get("filings", {}).get("recent", {})
    annual = [
        (accn, period)
        for form, accn, period in zip(
            recent.get("form", []), recent.get("accessionNumber", []), recent.get("reportDate", [])
        )
        if form == "10-K"
    ]
    exact = next((f for f in annual if f[1] == fiscal_year_end.isoformat()), None)
    return exact or (annual[0] if annual else None)


def fetch_income_statement_layout(
    client: EdgarClient, cik: int, submissions: Mapping, fiscal_year_end: date
) -> IncomeStatementLayout | None:
    """The latest 10-K's income statement calculation, or None if it can't be fetched or
    read (the operating income fallback then uses the literal formula, with a warning)."""
    filing = annual_report_filing(submissions, fiscal_year_end)
    if filing is None:
        return None
    accn, period = filing
    folder = accn.replace("-", "")
    try:
        index = client.get_json(
            FILING_INDEX_URL.format(cik=cik, folder=folder), f"index_{folder}.json",
            FILING_FILES_CACHE_HOURS,
        )
        names = [item.get("name", "") for item in index.get("directory", {}).get("item", [])]
        name = next((n for n in names if n.endswith(CALCULATION_FILE_SUFFIX)), None)
        if name is None:
            return None
        xml = client.get_text(
            FILING_FILE_URL.format(cik=cik, folder=folder, name=name), f"calculation_{folder}.xml",
            FILING_FILES_CACHE_HOURS,
        )
    except EdgarError:
        return None
    return income_statement_layout(xml, source=f"10-K for the year ended {period} ({name})")
