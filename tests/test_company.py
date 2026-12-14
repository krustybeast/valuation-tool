"""CompanyData: the app's company-agnostic input bundle."""

from dataclasses import replace

import pytest

from data.apple_example import apple_company
from data.company import CompanyData
from engine.model import run_model
from tests.fixtures import apple_template as apple
from tests.fixtures.other_company import other_company


def test_apple_company_is_the_template_inputs():
    company = apple_company()
    assert company.defaults == apple.apple_model_inputs()
    assert company.template_wacc == apple.TEMPLATE_WACC
    assert company.historical_years == apple.HISTORICAL_YEARS
    assert run_model(company.defaults).dcf.implied_price == pytest.approx(
        apple.EXPECTED_IMPLIED_PRICE, abs=0.005
    )


def test_other_company_runs():
    company = other_company()
    assert len(company.defaults.segments) == 1
    assert company.template_wacc is None
    assert run_model(company.defaults).dcf.implied_price > 0


def test_key_separates_example_from_live_data_for_same_ticker():
    example = apple_company()
    live = replace(example, data_source="SEC EDGAR")
    assert example.ticker == live.ticker and example.key != live.key


def test_rejects_year_labels_that_do_not_match_history():
    company = apple_company()
    with pytest.raises(ValueError, match="historical year labels"):
        replace(company, historical_years=company.historical_years[1:])


def test_rejects_year_labels_that_do_not_match_projection():
    company = apple_company()
    with pytest.raises(ValueError, match="projection year labels"):
        replace(company, projection_years=company.projection_years[:-1])


def test_rejects_empty_ticker():
    with pytest.raises(ValueError, match="ticker"):
        replace(apple_company(), ticker="")
