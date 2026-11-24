import pytest

from engine.revenue import Segment, historical_revenue, project_revenue
from engine.scenarios import Scenario, ScenarioRow
from tests.fixtures import apple_template as apple

MILLIONS = apple.TOLERANCE_MILLIONS
PCT = apple.TOLERANCE_PCT


# --- Historical (methodology.md §1) ------------------------------------------

def test_historical_totals():
    hist = historical_revenue(apple.apple_segments())
    assert hist.totals == pytest.approx(apple.EXPECTED_HISTORICAL_TOTALS, abs=MILLIONS)


def test_historical_total_growth():
    hist = historical_revenue(apple.apple_segments())
    assert hist.total_growth[0] is None
    assert hist.total_growth[1:] == pytest.approx(apple.EXPECTED_HISTORICAL_TOTAL_GROWTH[1:], abs=PCT)


def test_historical_segment_growth_first_year_blank():
    hist = historical_revenue(apple.apple_segments())
    for growth in hist.segment_growth.values():
        assert growth[0] is None
        assert len(growth) == len(apple.HISTORICAL_YEARS)


# --- Projection (methodology.md §2) ------------------------------------------

@pytest.fixture
def projection():
    return project_revenue(apple.apple_segments())


def test_base_year_total_is_fy25(projection):
    assert projection.base_year_total == pytest.approx(416_161, abs=MILLIONS)


def test_2026_segment_reconciliation(projection):
    for name, expected in apple.EXPECTED_2026_SEGMENT_REVENUE.items():
        assert projection.segment_revenue[name][0] == pytest.approx(expected, abs=MILLIONS), name


def test_2026_total_growth(projection):
    assert projection.total_growth[0] == pytest.approx(apple.EXPECTED_2026_TOTAL_GROWTH, abs=PCT)


def test_projected_totals(projection):
    assert len(projection.totals) == len(apple.PROJECTION_YEARS)
    assert projection.totals == pytest.approx(apple.EXPECTED_PROJECTED_TOTALS, abs=MILLIONS)


def test_2035_segment_revenue(projection):
    for name, expected in apple.EXPECTED_2035_SEGMENT_REVENUE.items():
        assert projection.segment_revenue[name][-1] == pytest.approx(expected, abs=MILLIONS), name


def test_total_equals_sum_of_segments(projection):
    for t, total in enumerate(projection.totals):
        assert total == pytest.approx(sum(seg[t] for seg in projection.segment_revenue.values()))


def test_total_growth_is_from_totals(projection):
    totals = (projection.base_year_total,) + projection.totals
    for t, g in enumerate(projection.total_growth):
        assert g == pytest.approx(totals[t + 1] / totals[t] - 1)


def test_selected_growth_rates_applied(projection):
    assert projection.segment_growth["Mac"] == apple.GROWTH_SCENARIOS["Mac"]["base"]
    assert projection.segment_growth["iPhone"] == apple.GROWTH_SCENARIOS["iPhone"]["upside"]


def test_changing_selector_changes_output(projection):
    iphone_base = project_revenue(apple.apple_segments({"iPhone": Scenario.BASE}))
    assert iphone_base.totals[-1] < projection.totals[-1]
    # Other segments unaffected
    assert iphone_base.segment_revenue["Mac"] == projection.segment_revenue["Mac"]


def test_base_year_is_linked_to_history(projection):
    # Deviation #4: no separately typed FY25. Changing history moves the projection.
    segments = apple.apple_segments()
    iphone = segments[0]
    segments[0] = Segment(
        name=iphone.name,
        historical=iphone.historical[:-1] + (iphone.historical[-1] + 1_000,),
        growth=iphone.growth,
    )
    bumped = project_revenue(segments)
    assert bumped.segment_revenue["iPhone"][0] == pytest.approx(
        projection.segment_revenue["iPhone"][0] + 1_000 * 1.07
    )
    assert all(b > p for b, p in zip(bumped.totals, projection.totals))


def test_single_segment_company():
    # Default for non-Apple tickers: one segment = total revenue.
    row = ScenarioRow(upside=(0.2, 0.2), base=(0.10, 0.05), downside=(0.0, 0.0), selected=2)
    proj = project_revenue([Segment("Total revenue", (80.0, 100.0), row)])
    assert proj.base_year_total == 100.0
    assert proj.totals == pytest.approx((110.0, 115.5))
    assert proj.total_growth == pytest.approx((0.10, 0.05))


# --- Validation ---------------------------------------------------------------

def _row(n=2, selected=2, base=None):
    base = base if base is not None else (0.05,) * n
    return ScenarioRow(upside=(0.1,) * n, base=base, downside=(0.0,) * n, selected=selected)


def test_rejects_no_segments():
    with pytest.raises(ValueError, match="At least one"):
        project_revenue([])
    with pytest.raises(ValueError, match="At least one"):
        historical_revenue([])


def test_rejects_duplicate_names():
    segs = [Segment("A", (10.0,), _row()), Segment("A", (20.0,), _row())]
    with pytest.raises(ValueError, match="unique"):
        project_revenue(segs)


def test_rejects_mismatched_history_lengths():
    segs = [Segment("A", (10.0, 11.0), _row()), Segment("B", (20.0,), _row())]
    with pytest.raises(ValueError, match="historical years"):
        project_revenue(segs)


def test_rejects_mismatched_projection_lengths():
    segs = [Segment("A", (10.0,), _row(n=2)), Segment("B", (20.0,), _row(n=3))]
    with pytest.raises(ValueError, match="projection years"):
        project_revenue(segs)


def test_rejects_empty_history():
    with pytest.raises(ValueError, match="must not be empty"):
        Segment("A", (), _row())


def test_rejects_empty_name():
    with pytest.raises(ValueError, match="name"):
        Segment("", (10.0,), _row())


def test_rejects_negative_history():
    with pytest.raises(ValueError, match=">= 0"):
        Segment("A", (10.0, -1.0), _row())


@pytest.mark.parametrize("g", [-1.0, -1.5])
def test_rejects_growth_at_or_below_minus_100pct(g):
    with pytest.raises(ValueError, match="−100%"):
        Segment("A", (10.0,), _row(base=(0.05, g)))


def test_rejects_zero_base_year_total():
    with pytest.raises(ValueError, match="Base-year total"):
        project_revenue([Segment("A", (10.0, 0.0), _row())])


def test_growth_blank_when_prior_year_zero():
    hist = historical_revenue([Segment("New", (0.0, 50.0), _row()), Segment("Old", (100.0, 100.0), _row())])
    assert hist.segment_growth["New"] == (None, None)
    assert hist.total_growth[1] == pytest.approx(0.5)
