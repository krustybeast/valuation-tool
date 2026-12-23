"""data/edgar.py: parsing rules on recorded SEC data, plus the fetcher with fakes.

No network. tests/fixtures/edgar/ holds SEC companyfacts and submissions JSON for AAPL,
MSFT and KO as downloaded on 2026-12-14, trimmed to the tags edgar.py reads, to 10-K/10-Q
facts and to periods ending in 2019 or later. Apple's fixture already contains its FY2026
10-K, so methodology.md's FY21–FY25 checks use `through=` / `on_or_before=` FY25's end.
NetIncomeLoss and MinorityInterest (Phase 4, LTM) were added on 2026-12-19, trimmed the
same way and limited to filings up to 2026-12-14, so they match the original snapshot.
"""

import json
import os
from datetime import date
from pathlib import Path

import pytest
import requests

from data import edgar
from data.edgar import EdgarClient, EdgarError
from tests.fixtures import apple_template as apple

FIXTURES = Path(__file__).parent / "fixtures" / "edgar"
APPLE_FY25_END = date(2025, 9, 27)
APPLE_CIK, MSFT_CIK, KO_CIK = 320193, 789019, 21344


def _companyfacts(ticker: str) -> dict:
    return json.loads((FIXTURES / f"companyfacts_{ticker}.json").read_text())


def _submissions(ticker: str) -> dict:
    return json.loads((FIXTURES / f"submissions_{ticker}.json").read_text())


def _us_gaap(ticker: str) -> dict:
    return _companyfacts(ticker)["facts"]["us-gaap"]


@pytest.fixture(scope="module")
def apple_fy21_25() -> edgar.AnnualHistory:
    return edgar.annual_history(_us_gaap("AAPL"), through=APPLE_FY25_END)


# --- Apple vs methodology.md (FY21–FY25) ------------------------------------------------
def test_apple_years(apple_fy21_25):
    assert apple_fy21_25.fiscal_years == apple.HISTORICAL_YEARS
    assert apple_fy21_25.fiscal_year_ends[-1] == APPLE_FY25_END


def test_apple_income_statement_and_cash_flow_lines_match_template(apple_fy21_25):
    h = apple_fy21_25
    assert h.revenue == apple.EXPECTED_HISTORICAL_TOTALS
    assert h.operating_income == apple.EXPECTED_HISTORICAL_EBIT
    assert h.cogs == apple.HISTORICAL_COGS
    assert h.rd == apple.HISTORICAL_RD
    assert h.sga == apple.HISTORICAL_SGA
    assert h.taxes == apple.HISTORICAL_TAXES
    assert h.da == apple.HISTORICAL_DA
    assert h.sbc == apple.HISTORICAL_SBC
    assert h.capex == apple.HISTORICAL_CAPEX
    assert not h.sga_includes_other  # the plug equals reported SG&A every year
    assert h.warnings == ()


# EDGAR's standard tag labels vs the template's 10-K captions, same figures.
APPLE_WC_LABELS = {
    "Accounts receivable": "Accounts receivable",
    "Other receivables": "Vendor non-trade receivables",
    "Inventories": "Inventories",
    "Other operating assets": "Other assets",
    "Accounts payable": "Accounts payable",
    "Other operating liabilities": "Other liabilities",
}


def test_apple_working_capital_components_match_template(apple_fy21_25):
    components = apple_fy21_25.working_capital_components
    assert {APPLE_WC_LABELS[k]: v for k, v in components.items()} == apple.HISTORICAL_WC_COMPONENTS
    totals = tuple(sum(year) for year in zip(*components.values()))
    assert totals == apple.EXPECTED_HISTORICAL_CASH_FROM_WC  # incl. FY22 1,200 and FY25 −25,000


def test_apple_working_capital_takes_each_year_from_one_filing(apple_fy21_25):
    # Apple's FY22 10-K tagged deferred revenue separately (478); later 10-Ks merged it
    # into other liabilities and restated FY22. Mixing filings counted it twice (1,678).
    assert "Deferred revenue" not in apple_fy21_25.working_capital_components


def test_apple_fy25_cash_is_132420_and_includes_noncurrent_securities():
    sheet = edgar.balance_sheet(_us_gaap("AAPL"), on_or_before=APPLE_FY25_END)
    assert sheet.as_of == APPLE_FY25_END
    assert sheet.cash_components == {
        "Cash & equivalents": 35_934,
        "Current marketable securities": 18_763,
        "Short-term investments": 0,
        "Non-current marketable securities": 77_723,
    }
    assert sheet.cash == apple.CASH  # resolves methodology.md's open question


def test_apple_fy25_debt_components():
    # The template's 90,510 isn't in EDGAR; the approved definition gives 98,657.
    sheet = edgar.balance_sheet(_us_gaap("AAPL"), on_or_before=APPLE_FY25_END)
    assert sheet.debt_components == {
        "Long-term debt, current": 12_350,
        "Long-term debt, non-current": 78_328,
        "Commercial paper": 7_979,
        "Short-term borrowings": 0,
    }
    assert sheet.debt == 98_657


def test_apple_template_debt_and_shares_are_from_the_q1_fy26_10q():
    # The template mixes dates: cash at FY25 year end, but debt and shares from the
    # 10-Q for the quarter ended 2025-12-27 (filed Jan 2026, the template's "Feb '26").
    q1 = edgar.balance_sheet(_us_gaap("AAPL"), on_or_before=date(2025, 12, 27))
    assert q1.as_of == date(2025, 12, 27)
    assert q1.debt == pytest.approx(apple.TOTAL_DEBT, abs=apple.TOLERANCE_MILLIONS)  # 90,509
    cover = [f for f in _companyfacts("AAPL")["facts"]["dei"][edgar.COVER_SHARES_TAG]["units"]["shares"]
             if f["end"] == "2026-01-16"]
    assert cover[0]["val"] / 1e6 == pytest.approx(apple.DILUTED_SHARES, abs=0.5)  # basic count


def test_apple_balance_sheet_uses_the_original_filing_not_rounded_repeats():
    # FY25 LongTermDebt: 90,678 in the 10-K, repeated as 90,700 in the next 10-Q.
    facts = edgar.instant_facts(_us_gaap("AAPL"), ("LongTermDebt",))
    assert facts[APPLE_FY25_END].value == 90_678
    assert facts[APPLE_FY25_END].form == "10-K"


def test_apple_latest_pull():
    data = edgar.parse_edgar("AAPL", APPLE_CIK, _submissions("AAPL"), _companyfacts("AAPL"))
    assert data.name == "Apple Inc."
    assert data.sic == 3571
    assert data.history.fiscal_years == (2022, 2023, 2024, 2025, 2026)
    assert data.balance_sheet.as_of == date(2026, 9, 26)
    assert data.balance_sheet.cash == pytest.approx(136_935)
    assert data.balance_sheet.debt == pytest.approx(80_111)
    shares = data.shares
    assert shares.cover_shares == pytest.approx(14_532.2, abs=0.1)
    assert shares.dilution == pytest.approx(58.4, abs=0.1)
    assert shares.diluted_shares == shares.cover_shares + shares.dilution
    assert data.warnings == ()


# --- Microsoft: no D&A or SG&A tag, short-term investments -------------------------------
@pytest.fixture(scope="module")
def msft() -> edgar.EdgarData:
    return edgar.parse_edgar("MSFT", MSFT_CIK, _submissions("MSFT"), _companyfacts("MSFT"))


def test_msft_da_falls_back_to_depreciation_plus_amortization(msft):
    h = msft.history
    assert h.fiscal_years[-1] == 2026
    assert h.da[-1] == 34_300 + 4_700  # Depreciation + AmortizationOfIntangibleAssets
    assert any(w.startswith("D&A: no cash-flow D&A tag") for w in msft.warnings)
    assert "AmortizationOfIntangibleAssets" in h.sources["D&A"]


def test_msft_sga_compared_with_selling_plus_ga(msft):
    # No combined SG&A tag: S&M + G&A matches the plug, so no "& other" label, no warning.
    h = msft.history
    assert not h.sga_includes_other
    assert h.sga[-1] == 26_710 + 7_956
    assert not any(w.startswith("SG&A") for w in msft.warnings)


def test_msft_cash_counts_short_term_investments(msft):
    sheet = msft.balance_sheet
    assert sheet.as_of == date(2026, 9, 30)
    assert sheet.cash_components["Short-term investments"] == 44_228
    assert sheet.cash == 20_281 + 44_228  # long-term (equity) investments not counted


def test_msft_cost_of_debt_inputs(msft):
    assert msft.interest_expense == 3_051  # InterestExpenseNonoperating, FY26
    assert msft.fiscal_year_end_debt == (43_151, 40_294)  # FY25 and FY26 10-K balance sheets
    assert msft.average_debt == pytest.approx(41_722.5)
    assert "InterestExpenseNonoperating" in msft.cost_of_debt_sources["Interest expense"]


def test_apple_has_no_recent_interest_expense():
    data = edgar.parse_edgar("AAPL", APPLE_CIK, _submissions("AAPL"), _companyfacts("AAPL"))
    assert data.interest_expense is None  # untagged since FY23
    assert data.fiscal_year_end_debt == (98_657, 80_111)  # still read: FY25 and FY26
    assert "not reported" in data.cost_of_debt_sources["Interest expense"]


def test_average_debt_needs_both_year_ends():
    tax = _tax(CashAndCashEquivalentsAtCarryingValue=[_f(10, "2023-12-31", "2024-02-01")],
               LongTermDebt=[_f(50, "2023-12-31", "2024-02-01")])
    interest, debts, _ = edgar.cost_of_debt_inputs(tax, [date(2022, 12, 31), date(2023, 12, 31)])
    assert (interest, debts) == (None, ())


# --- Coca-Cola: no R&D, loans & notes payable ------------------------------------------------
@pytest.fixture(scope="module")
def ko() -> edgar.EdgarData:
    return edgar.parse_edgar("KO", KO_CIK, _submissions("KO"), _companyfacts("KO"))


def test_ko_missing_rd_is_zero_with_a_warning(ko):
    assert ko.history.rd == (0.0,) * 5
    assert any(w.startswith("R&D: not reported") for w in ko.warnings)
    assert ko.history.sga_includes_other  # KO has "other operating charges"


def test_ko_fy25_short_term_debt_from_parts():
    sheet = edgar.balance_sheet(_us_gaap("KO"), on_or_before=date(2025, 12, 31))
    assert sheet.debt_components["Commercial paper"] == 1_495
    assert sheet.debt_components["Short-term borrowings"] == 56
    assert edgar.SHORT_TERM_DEBT_TOTAL_LABEL not in sheet.debt_components  # not counted twice
    assert sheet.cash_components["Current marketable securities"] == 1_934
    assert sheet.cash_components["Short-term investments"] == 3_602


def test_ko_latest_short_term_debt_from_total_when_parts_missing(ko):
    # The 10-Q reports only "Loans and notes payable".
    sheet = ko.balance_sheet
    assert sheet.as_of == date(2026, 10, 2)
    assert sheet.debt_components == {
        "Long-term debt, current": 4_923,
        "Long-term debt, non-current": 36_623,
        edgar.SHORT_TERM_DEBT_TOTAL_LABEL: 73,
    }
    assert "Commercial paper" not in sheet.sources


# --- LTM (comps) on recorded data: hand-calculated from the filings' figures, $M --------------
def test_apple_ltm_latest_filing_is_the_10k():
    ltm = edgar.ltm_figures(_us_gaap("AAPL"))  # FY26 10-K filed after the Q3 10-Q
    assert ltm.period_end == date(2026, 9, 26)
    assert ltm.basis == "FY2026 (10-K)"
    assert (ltm.revenue, ltm.operating_income, ltm.da, ltm.net_income) == (
        478_834, 158_063, 13_423, 132_175)
    assert ltm.ebitda == 158_063 + 13_423
    assert ltm.warnings == ()


def test_apple_ltm_from_the_q3_10q_uses_ytd_not_the_3_month_figures():
    # The Q3 FY26 10-Q also reports 3-month figures (revenue 109,417 / 94,036): not used.
    ltm = edgar.ltm_figures(_us_gaap("AAPL"), through=date(2026, 6, 27))
    assert ltm.period_end == date(2026, 6, 27)
    assert ltm.basis == "FY2025 + YTD to 2026-06-27 − YTD to 2025-06-28 (10-Q)"
    assert ltm.revenue == 416_161 + 364_357 - 313_695  # 466,823
    assert ltm.operating_income == 133_050 + 122_432 - 100_623  # 154,859
    assert ltm.da == 11_698 + 9_973 - 8_571  # 13,100
    assert ltm.net_income == 112_010 + 101_464 - 84_544  # 128,930
    assert "FY2025 416,161 + YTD 364,357 − prior YTD 313,695" in ltm.sources["Revenue"]


def test_msft_ltm_q1_with_da_from_the_notes(msft):
    ltm = msft.ltm
    assert ltm.period_end == date(2026, 9, 30)
    assert ltm.revenue == 331_839 + 92_279 - 77_673  # 346,445
    assert ltm.operating_income == 155_237 + 45_915 - 37_961  # 163,191
    assert ltm.net_income == 133_749 + 36_629 - 27_747  # 142,631
    # Same D&A definition as the annual history: depreciation + amortisation, notes.
    assert ltm.da == (34_300 + 4_700) + (11_100 + 1_000) - (7_100 + 1_500)  # 42,500
    assert ltm.warnings == ()


def test_ko_ltm_ytd_matched_by_start_date_not_length(ko):
    # KO's quarters end on Fridays: the YTDs are 274 days (to 2 Oct 2026) and 268 (to 26 Sep 2025).
    ltm = ko.ltm
    assert ltm.basis == "FY2025 + YTD to 2026-10-02 − YTD to 2025-09-26 (10-Q)"
    assert ltm.revenue == 47_941 + 39_232 - 36_119  # 51,054
    assert ltm.operating_income == 13_762 + 13_496 - 11_921  # 15,337
    assert ltm.da == 1_050 + 783 - 814  # 1,019
    assert ltm.ebitda == 15_337 + 1_019
    assert ltm.net_income == 13_107 + 12_358 - 10_836  # 14,629


def test_minority_interest_read_but_not_in_cash_or_debt(ko, msft):
    sheet = ko.balance_sheet
    assert sheet.minority_interest == 2_161  # 10-Q at 2 Oct 2026
    assert sheet.debt == 4_923 + 36_623 + 73  # unchanged: EV excludes minority interest
    assert "not in EV" in sheet.sources[edgar.MINORITY_INTEREST_LABEL]
    assert msft.balance_sheet.minority_interest == 0.0


# --- LTM rules on synthetic data (calendar FY; 10-Q accession numbers stand for one filing) ----
def _q(val, start, end, filed="2024-05-01", accn="q1-2024"):
    return _f(val, end, filed, start=start, form="10-Q", accn=accn)


def _ltm_tax(**extra) -> dict:
    """FY2022–23 10-Ks plus a Q1 2024 10-Q: YTD 2024 and the Q1 2023 comparative."""
    tags = {
        "Revenues": [_year(2022, 90, "2023-02-01"), _year(2023, 100, "2024-02-01"),
                     _q(30, "2024-01-01", "2024-03-31"), _q(25, "2023-01-01", "2023-03-31")],
        "OperatingIncomeLoss": [_year(2023, 20, "2024-02-01"),
                                _q(8, "2024-01-01", "2024-03-31"), _q(5, "2023-01-01", "2023-03-31")],
        "NetIncomeLoss": [_year(2023, 15, "2024-02-01"),
                          _q(6, "2024-01-01", "2024-03-31"), _q(4, "2023-01-01", "2023-03-31")],
        "DepreciationDepletionAndAmortization": [
            _year(2023, 10, "2024-02-01"),
            _q(3, "2024-01-01", "2024-03-31"), _q(2, "2023-01-01", "2023-03-31")],
    }
    tags.update(extra)
    return _tax(**tags)


def test_ltm_fy_plus_ytd_minus_prior_ytd():
    ltm = edgar.ltm_figures(_ltm_tax())
    assert (ltm.revenue, ltm.operating_income, ltm.net_income, ltm.da) == (105, 23, 17, 11)
    assert ltm.period_end == date(2024, 3, 31)


def test_ltm_comparative_comes_from_the_same_10q():
    # The Q1 2023 10-Q's own figure (24) differs from the comparative restated in the Q1 2024
    # 10-Q (25): the LTM must use the restated one, from the same filing as the current YTD.
    tax = _ltm_tax()
    tax["Revenues"]["units"]["USD"].append(
        _q(24, "2023-01-01", "2023-03-31", filed="2023-05-01", accn="q1-2023"))
    assert edgar.ltm_figures(tax).revenue == 100 + 30 - 25


def test_ltm_missing_quarterly_da_uses_last_fy_da_with_a_warning():
    ltm = edgar.ltm_figures(_ltm_tax(DepreciationDepletionAndAmortization=[
        _year(2023, 10, "2024-02-01")]))
    assert ltm.da == 10
    assert ltm.ebitda == 23 + 10  # LTM EBIT + last FY D&A
    assert any("LTM D&A" in w for w in ltm.warnings)


def test_ltm_without_a_prior_year_comparative_is_an_error():
    with pytest.raises(EdgarError, match="no year-to-date Net income"):
        edgar.ltm_figures(_ltm_tax(NetIncomeLoss=[
            _year(2023, 15, "2024-02-01"), _q(6, "2024-01-01", "2024-03-31")]))


def test_ltm_10q_after_a_single_fiscal_year_is_an_error():
    tax = _ltm_tax()
    tax["Revenues"]["units"]["USD"].pop(0)  # only FY2023 on record
    with pytest.raises(EdgarError, match="recent IPO"):
        edgar.ltm_figures(tax)


def test_no_ltm_leaves_the_dcf_data_intact():
    tax = _minimal_income()  # 10-Ks with no net income: no LTM
    tax.update(_tax(CashAndCashEquivalentsAtCarryingValue=[_f(10, "2023-12-31", "2024-02-01")],
                    WeightedAverageNumberOfDilutedSharesOutstanding=[]))
    tax["WeightedAverageNumberOfDilutedSharesOutstanding"]["units"] = {
        "shares": [_year(2023, 5, "2024-02-01")]}
    facts = {"facts": {"us-gaap": tax, "dei": {}}}
    data = edgar.parse_edgar("TEST", 1, {"sic": "3571"}, facts)
    assert data.ltm is None
    assert any(w.startswith("LTM (comps): can't be built: no Net income") for w in data.warnings)
    assert data.history.revenue == (100, 101, 102)


# --- Parsing rules on synthetic data ----------------------------------------------------------
def _f(val, end, filed, start=None, form="10-K", accn=None):
    """One raw companyfacts fact (val in dollars)."""
    fact = {"val": val * 1e6, "end": end, "filed": filed, "form": form,
            "accn": accn or f"accn-{filed}"}
    if start:
        fact["start"] = start
    return fact


def _year(fy: int, val, filed, **kw):
    """A calendar fiscal year's 10-K fact."""
    return _f(val, f"{fy}-12-31", filed, start=f"{fy}-01-01", **kw)


def _tax(**tags) -> dict:
    return {tag: {"units": {"USD": facts}} for tag, facts in tags.items()}


def _minimal_income(years=(2021, 2022, 2023)) -> dict:
    """Revenue and operating income, each year in its own 10-K."""
    return _tax(
        Revenues=[_year(y, 100 + y - 2021, f"{y + 1}-02-01") for y in years],
        OperatingIncomeLoss=[_year(y, 20, f"{y + 1}-02-01") for y in years],
    )


def test_facts_keyed_by_period_end_not_fy():
    # A 10-K's prior-year comparative carries the filing's fy; it must land on its own end.
    filing = [_year(2023, 130, "2024-02-01"), _year(2022, 120, "2024-02-01")]
    for f in filing:
        f["fy"] = 2023
    facts = edgar.annual_facts(_tax(Revenues=filing), ("Revenues",))
    assert {e.year: f.value for e, f in facts.items()} == {2023: 130, 2022: 120}


def test_quarterly_facts_inside_a_10k_and_10q_facts_are_ignored():
    tax = _tax(Revenues=[
        _year(2023, 400, "2024-02-01"),
        _f(110, "2023-12-31", "2024-02-01", start="2023-10-01"),  # Q4 in the 10-K
        _f(300, "2023-09-30", "2023-11-01", start="2023-01-01", form="10-Q"),
    ])
    facts = edgar.annual_facts(tax, ("Revenues",))
    assert list(facts) == [date(2023, 12, 31)]
    assert facts[date(2023, 12, 31)].value == 400


def test_annual_restatement_latest_filed_wins():
    tax = _tax(Revenues=[_year(2022, 120, "2023-02-01"), _year(2022, 118, "2024-02-01")])
    assert edgar.annual_facts(tax, ("Revenues",))[date(2022, 12, 31)].value == 118


def test_balance_sheet_earliest_filed_wins():
    tax = _tax(LongTermDebt=[_f(90_678, "2025-09-27", "2025-10-31"),
                             _f(90_700, "2025-09-27", "2026-01-30", form="10-Q")])
    assert edgar.instant_facts(tax, ("LongTermDebt",))[date(2025, 9, 27)].value == 90_678


def test_tags_merged_year_by_year_in_priority_order():
    tax = _tax(
        Revenues=[_year(2017, 90, "2018-02-01"), _year(2018, 95, "2019-02-01")],
        RevenueFromContractWithCustomerExcludingAssessedTax=[
            _year(2018, 96, "2019-02-01"), _year(2019, 100, "2020-02-01")],
    )
    facts = edgar.annual_facts(tax, edgar.REVENUE_TAGS)
    assert {e.year: (f.value, f.tag) for e, f in facts.items()} == {
        2017: (90, "Revenues"),
        2018: (96, "RevenueFromContractWithCustomerExcludingAssessedTax"),
        2019: (100, "RevenueFromContractWithCustomerExcludingAssessedTax"),
    }


def test_missing_optional_lines_are_zero_with_warnings():
    h = edgar.annual_history(_minimal_income())
    assert h.fiscal_years == (2021, 2022, 2023)
    assert h.cogs == h.da == h.capex == (0.0, 0.0, 0.0)
    assert h.sga == tuple(r - 20 for r in h.revenue)  # plug
    assert h.sga_includes_other  # nothing reported to compare with
    assert h.working_capital_components == {edgar.WC_NOT_REPORTED_LABEL: (0.0, 0.0, 0.0)}
    for label in ("COGS", "D&A", "Capex", "Working capital"):
        assert any(w.startswith(label) for w in h.warnings)
    assert not any(w.startswith("SG&A") for w in h.warnings)


def test_missing_operating_income_is_an_error():
    tax = _minimal_income()
    tax["OperatingIncomeLoss"]["units"]["USD"].pop()  # drop FY2023
    with pytest.raises(EdgarError, match="No Operating income reported for FY2023"):
        edgar.annual_history(tax)


def test_too_few_years_is_an_error():
    with pytest.raises(EdgarError, match="Only 2 consecutive"):
        edgar.annual_history(_minimal_income(years=(2022, 2023)))


def test_no_annual_revenue_is_an_error():
    with pytest.raises(EdgarError, match="No annual"):
        edgar.annual_history({})


def test_a_gap_in_years_ends_the_run():
    h_years = edgar.fiscal_year_ends(
        edgar.annual_facts(_minimal_income(years=(2018, 2020, 2021, 2022, 2023)), ("Revenues",)),
        n_years=5, through=None,
    )
    assert [e.year for e in h_years] == [2020, 2021, 2022, 2023]


def test_working_capital_one_filing_per_year():
    tax = _minimal_income()
    # FY2021 first filed with deferred revenue as its own line, then restated in the
    # FY2023 10-K with deferred revenue folded into other liabilities.
    tax |= _tax(
        IncreaseDecreaseInContractWithCustomerLiability=[_year(2021, 5, "2022-02-01")],
        IncreaseDecreaseInOtherOperatingLiabilities=[
            _year(2021, 10, "2022-02-01"),
            _year(2021, 15, "2024-02-01", accn="fy23-10k"),
            _year(2022, 12, "2024-02-01", accn="fy23-10k"),
            _year(2023, 11, "2024-02-01", accn="fy23-10k"),
        ],
    )
    wc = edgar.annual_history(tax).working_capital_components
    assert wc == {"Other operating liabilities": (15, 12, 11)}  # no deferred revenue


def test_working_capital_asset_signs_flip_to_cash_impact():
    tax = _minimal_income() | _tax(
        IncreaseDecreaseInAccountsReceivable=[_year(y, 7, f"{y + 1}-02-01") for y in (2021, 2022, 2023)],
        IncreaseDecreaseInAccountsPayable=[_year(y, 3, f"{y + 1}-02-01") for y in (2021, 2022, 2023)],
    )
    wc = edgar.annual_history(tax).working_capital_components
    assert wc["Accounts receivable"] == (-7, -7, -7)  # receivables rose: cash outflow
    assert wc["Accounts payable"] == (3, 3, 3)


def test_combined_working_capital_line_dropped_when_parts_reported():
    years = (2021, 2022, 2023)
    tax = _minimal_income() | _tax(
        IncreaseDecreaseInAccountsPayable=[_year(y, 3, f"{y + 1}-02-01") for y in years],
        IncreaseDecreaseInAccountsPayableAndAccruedLiabilities=[
            _year(y, 9, f"{y + 1}-02-01") for y in years],
    )
    wc = edgar.annual_history(tax).working_capital_components
    assert "Accounts payable & accrued liabilities" not in wc
    assert wc["Accounts payable"] == (3, 3, 3)


def test_long_term_debt_total_used_only_without_the_split():
    tax = _tax(
        CashAndCashEquivalentsAtCarryingValue=[_f(10, "2025-12-31", "2026-02-01")],
        LongTermDebt=[_f(50, "2025-12-31", "2026-02-01")],
    )
    sheet = edgar.balance_sheet(tax)
    assert sheet.debt_components[edgar.LONG_TERM_DEBT_TOTAL_LABEL] == 50
    assert "Long-term debt, current" not in sheet.debt_components
    assert sheet.debt == 50


def test_balance_sheet_without_cash_is_an_error():
    with pytest.raises(EdgarError, match="cash"):
        edgar.balance_sheet({})


# --- Shares ---------------------------------------------------------------------------------
def _shares_tax(basic, diluted, fy_end="2025-12-31"):
    return {
        "WeightedAverageNumberOfSharesOutstandingBasic": {"units": {"shares": [
            _f(basic, fy_end, "2026-02-01", start="2025-01-01")]}},
        "WeightedAverageNumberOfDilutedSharesOutstanding": {"units": {"shares": [
            _f(diluted, fy_end, "2026-02-01", start="2025-01-01")]}},
    }


def test_cover_shares_summed_across_classes_in_the_latest_filing():
    dei = {edgar.COVER_SHARES_TAG: {"units": {"shares": [
        _f(500, "2025-10-20", "2025-11-01", form="10-Q", accn="old"),
        _f(300, "2026-01-25", "2026-02-01", accn="new"),  # class A
        _f(200, "2026-01-25", "2026-02-01", accn="new"),  # class B
    ]}}}
    shares, warnings = edgar.shares_outstanding(_shares_tax(490, 495), dei, date(2025, 12, 31))
    assert shares.cover_shares == 500
    assert shares.cover_date == date(2026, 1, 25)
    assert shares.dilution == 5
    assert shares.diluted_shares == 505
    assert warnings == []


def test_no_cover_shares_falls_back_to_diluted_weighted_average():
    shares, warnings = edgar.shares_outstanding(_shares_tax(490, 495), {}, date(2025, 12, 31))
    assert shares.diluted_shares == 495  # no dilution added on top
    assert any("no cover-page share count" in w for w in warnings)


def test_dilution_floored_at_zero():
    dei = {edgar.COVER_SHARES_TAG: {"units": {"shares": [_f(500, "2026-01-25", "2026-02-01")]}}}
    shares, _ = edgar.shares_outstanding(_shares_tax(495, 490), dei, date(2025, 12, 31))
    assert shares.diluted_shares == 500


def test_no_weighted_shares_is_an_error():
    with pytest.raises(EdgarError, match="weighted-average"):
        edgar.shares_outstanding({}, {}, date(2025, 12, 31))


# --- Industry, tickers --------------------------------------------------------------------
def test_financial_companies_rejected():
    with pytest.raises(EdgarError, match="financial company"):
        edgar.check_industry("A Bank", {"sic": "6021", "sicDescription": "National Commercial Banks"})


@pytest.mark.parametrize("sic", ["5999", "6800", "3571"])
def test_non_financial_sic_accepted(sic):
    assert edgar.check_industry("X", {"sic": sic})[0] == int(sic)


def test_missing_sic_accepted_as_unknown():
    assert edgar.check_industry("X", {}) == (0, "unknown industry")


def test_normalize_ticker():
    assert edgar.normalize_ticker(" brk.b ") == "BRK-B"


def test_find_cik():
    tickers = {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
               "1": {"cik_str": 1067983, "ticker": "BRK-B", "title": "Berkshire Hathaway"}}
    assert edgar.find_cik("aapl", tickers) == (320193, "Apple Inc.")
    assert edgar.find_cik("BRK.B", tickers)[0] == 1067983
    with pytest.raises(EdgarError, match="not found"):
        edgar.find_cik("ZZZZ", tickers)


# --- Fetching (fake session, sleep and clock) -------------------------------------------------
class FakeTime:
    def __init__(self):
        self.now, self.sleeps = 0.0, []

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    def clock(self):
        return self.now


class FakeResponse:
    def __init__(self, status_code, payload=None):
        self.status_code, self._payload = status_code, payload

    def json(self):
        if self._payload is None:
            raise ValueError("not JSON")
        return self._payload


class FakeSession:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def get(self, url, headers, timeout):
        self.calls.append((url, headers))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def _client(session, tmp_path=None):
    t = FakeTime()
    client = EdgarClient(user_agent="Test Agent test-contact", cache_dir=tmp_path,
                         session=session, sleep=t.sleep, clock=t.clock)
    return client, t


def test_sends_user_agent():
    session = FakeSession(FakeResponse(200, {"ok": 1}))
    client, _ = _client(session)
    assert client.get_json("https://x", "x.json", 1) == {"ok": 1}
    assert session.calls[0][1]["User-Agent"] == "Test Agent test-contact"


def test_throttle_spaces_requests():
    session = FakeSession(FakeResponse(200, {}), FakeResponse(200, {}))
    client, t = _client(session)
    client.get_json("https://a", "a.json", 1)
    client.get_json("https://b", "b.json", 1)
    assert t.sleeps == [pytest.approx(edgar.MIN_SECONDS_BETWEEN_REQUESTS)]


def test_retries_with_backoff_then_succeeds():
    session = FakeSession(FakeResponse(503), requests.ConnectionError(), FakeResponse(200, {"ok": 1}))
    client, t = _client(session)
    assert client.get_json("https://x", "x.json", 1) == {"ok": 1}
    assert t.sleeps == [edgar.BACKOFF_SECONDS, 2 * edgar.BACKOFF_SECONDS]


def test_gives_up_after_max_attempts():
    session = FakeSession(*[FakeResponse(429)] * edgar.MAX_ATTEMPTS)
    client, _ = _client(session)
    with pytest.raises(EdgarError, match="after 3 attempts: HTTP 429"):
        client.get_json("https://x", "x.json", 1)


def test_404_fails_without_retry():
    session = FakeSession(FakeResponse(404))
    client, _ = _client(session)
    with pytest.raises(EdgarError, match="404"):
        client.get_json("https://x", "x.json", 1)
    assert len(session.calls) == 1


def test_403_points_at_the_user_agent():
    client, _ = _client(FakeSession(FakeResponse(403)))
    with pytest.raises(EdgarError, match=edgar.USER_AGENT_ENV_VAR):
        client.get_json("https://x", "x.json", 1)


def test_disk_cache_hit_and_expiry(tmp_path):
    session = FakeSession(FakeResponse(200, {"v": 1}), FakeResponse(200, {"v": 2}))
    client, _ = _client(session, tmp_path)
    assert client.get_json("https://x", "x.json", 1) == {"v": 1}
    assert client.get_json("https://x", "x.json", 1) == {"v": 1}  # from disk
    assert len(session.calls) == 1
    old = (tmp_path / "x.json").stat().st_mtime - 2 * edgar.SECONDS_PER_HOUR
    os.utime(tmp_path / "x.json", (old, old))
    assert client.get_json("https://x", "x.json", 1) == {"v": 2}  # expired: refetched
    assert len(session.calls) == 2


def test_missing_user_agent_is_a_clear_error(monkeypatch, tmp_path):
    monkeypatch.setattr(edgar, "ENV_FILE", tmp_path / ".env")  # no file there
    monkeypatch.delenv(edgar.USER_AGENT_ENV_VAR, raising=False)
    with pytest.raises(EdgarError, match=f"add a line {edgar.USER_AGENT_ENV_VAR}="):
        edgar.user_agent_from_env()


def test_user_agent_read_from_env_file(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(f'{edgar.USER_AGENT_ENV_VAR}="Test Agent test@contact"\n')
    monkeypatch.setattr(edgar, "ENV_FILE", env_file)
    monkeypatch.delenv(edgar.USER_AGENT_ENV_VAR, raising=False)
    assert edgar.user_agent_from_env() == "Test Agent test@contact"
    monkeypatch.delenv(edgar.USER_AGENT_ENV_VAR, raising=False)  # load_dotenv set it


def test_load_edgar_end_to_end_with_recorded_responses():
    tickers = {"0": {"cik_str": KO_CIK, "ticker": "KO", "title": "COCA COLA CO"}}
    session = FakeSession(FakeResponse(200, tickers), FakeResponse(200, _submissions("KO")),
                          FakeResponse(200, _companyfacts("KO")))
    client, _ = _client(session)
    data = edgar.load_edgar("ko", client)
    assert (data.ticker, data.cik, data.name) == ("KO", KO_CIK, "COCA COLA CO")
    assert [url for url, _ in session.calls] == [
        edgar.TICKERS_URL,
        edgar.SUBMISSIONS_URL.format(cik=KO_CIK),
        edgar.COMPANYFACTS_URL.format(cik=KO_CIK),
    ]


# --- Live (opt-in: pytest --live; needs SEC_USER_AGENT in .env) -------------------------------
@pytest.mark.live
def test_live_sec_apple(tmp_path):
    data = edgar.load_edgar("AAPL", EdgarClient(cache_dir=tmp_path))
    assert data.cik == APPLE_CIK
    assert len(data.history.fiscal_years) == edgar.N_HISTORICAL_YEARS
    assert data.balance_sheet.cash > 0 and data.shares.diluted_shares > 0
