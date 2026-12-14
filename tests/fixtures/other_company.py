"""A non-Apple test company: one segment (total revenue), 4 historical years, no template.

Shaped like what a live ticker will load (Phase 3): total revenue as a single segment
and no template WACC. The numbers are Apple's FY22–FY25 totals, which is fine: the
point is the shape, not the values.
"""

from dataclasses import replace

from data import apple_example as apple
from data.company import CompanyData
from engine.model import HistoricalInputs
from engine.revenue import Segment
from engine.scenarios import Scenario, ScenarioRow

N_HIST = 4  # fewer than Apple's 5, to prove nothing assumes five years
FLAT_GROWTH = 0.04  # 4% every year in every case: simple and valid
SEGMENT_NAME = "Total revenue"


def _last(values):
    return tuple(values)[-N_HIST:]


def other_company() -> CompanyData:
    totals = [sum(year) for year in zip(*apple.HISTORICAL_SEGMENT_REVENUE.values())]
    row = (FLAT_GROWTH,) * len(apple.PROJECTION_YEARS)
    segment = Segment(
        name=SEGMENT_NAME,
        historical=_last(totals),
        growth=ScenarioRow(row, row, row, selected=int(Scenario.BASE)),
    )
    h = apple.apple_historicals()
    historicals = HistoricalInputs(
        cogs=_last(h.cogs), rd=_last(h.rd), sga=_last(h.sga), taxes=_last(h.taxes),
        da=_last(h.da), sbc=_last(h.sbc), capex=_last(h.capex),
        working_capital_components={k: _last(v) for k, v in h.working_capital_components.items()},
    )
    defaults = replace(
        apple.apple_model_inputs(), segments=(segment,), historicals=historicals, terminal_growth=0.025
    )
    return CompanyData(
        name="Other Co.",
        ticker="OTHR",
        data_source="test fixture",
        historical_years=apple.HISTORICAL_YEARS[-N_HIST:],
        projection_years=apple.PROJECTION_YEARS,
        defaults=defaults,
    )
