import pytest

from engine.scenarios import Scenario, ScenarioRow, pick_scenario

UP = (0.07, 0.065)
BASE = (0.05, 0.045)
DOWN = (0.03, 0.03)


@pytest.mark.parametrize(
    "selected, expected",
    [(1, UP), (2, BASE), (3, DOWN), (Scenario.UPSIDE, UP), (Scenario.BASE, BASE), (Scenario.DOWNSIDE, DOWN)],
)
def test_pick_scenario_returns_selected_row(selected, expected):
    assert pick_scenario(UP, BASE, DOWN, selected) == expected


def test_pick_scenario_returns_tuple_of_floats():
    result = pick_scenario([1, 2], [3, 4], [5, 6], 2)
    assert result == (3.0, 4.0)
    assert isinstance(result, tuple)


@pytest.mark.parametrize("bad", [0, 4, -1, True, False, 2.0, "2", None])
def test_pick_scenario_rejects_invalid_selector(bad):
    # Template deviation #3: no silent fallback to Downside.
    with pytest.raises(ValueError, match="selector"):
        pick_scenario(UP, BASE, DOWN, bad)


def test_pick_scenario_rejects_unequal_lengths():
    with pytest.raises(ValueError, match="same length"):
        pick_scenario(UP, BASE, (0.03,), 1)


def test_pick_scenario_rejects_empty_rows():
    with pytest.raises(ValueError, match="empty"):
        pick_scenario((), (), (), 1)


def test_scenario_row_values_and_len():
    row = ScenarioRow(upside=UP, base=BASE, downside=DOWN, selected=Scenario.BASE)
    assert row.values == BASE
    assert len(row) == 2


def test_scenario_row_stores_tuples():
    row = ScenarioRow(upside=list(UP), base=list(BASE), downside=list(DOWN), selected=1)
    assert isinstance(row.upside, tuple)


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(upside=UP, base=BASE, downside=DOWN, selected=4),
        dict(upside=UP, base=BASE, downside=(0.03,), selected=1),
        dict(upside=(), base=(), downside=(), selected=1),
    ],
)
def test_scenario_row_validates_on_construction(kwargs):
    with pytest.raises(ValueError):
        ScenarioRow(**kwargs)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
@pytest.mark.parametrize("case", ["upside", "base", "downside"])
def test_rejects_non_finite_values_in_any_row(case, bad):
    rows = dict(upside=(0.05, 0.04), base=(0.03, 0.03), downside=(0.01, 0.01))
    rows[case] = (rows[case][0], bad)
    with pytest.raises(ValueError, match="finite"):
        pick_scenario(**rows, selected=2)
    with pytest.raises(ValueError, match="finite"):
        ScenarioRow(**rows, selected=2)
