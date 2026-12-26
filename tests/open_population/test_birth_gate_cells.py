"""Invented runs with births whose rates can be worked out by hand."""

from __future__ import annotations

import ast
import copy
import inspect
import math
import pickle
from dataclasses import FrozenInstanceError, replace

import numpy as np
import pandas as pd
import pytest
from pandas.testing import assert_frame_equal

from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.engine.loop import MaritalStepResult, PeriodModules
from populace_dynamics.engine.steps import (
    advance_age,
    materialize_maternal_births,
)
from populace_dynamics.open_population import birth_gate_cells as module
from populace_dynamics.open_population.birth_gate_cells import (
    AGE_GROUPS,
    AgeAtBirthRule,
    BirthCells,
    BirthNotTraceable,
    InvalidBirthCall,
    InvalidBirthReference,
    InvalidRunRows,
    NotAGateRun,
    OutsideAges,
    RateUndefined,
    SexRatioAlreadyUsed,
    YearOutsideRun,
    birth_cells,
    births_in_run,
)
from populace_dynamics.open_population.conventions import (
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.errors import OpenPopulationError
from populace_dynamics.open_population.exits import no_marital_transitions
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.newborn import (
    NewbornPacketStep,
    SexRatioPin,
)

START = 2030
YEAR = 2031
SOURCE = ConventionSource(
    "invented birth convention", ConventionStatus.INVENTED
)
SET_ASIDE = OutsideAges.SET_ASIDE
NEAREST_GROUP = OutsideAges.NEAREST_GROUP
GROUPS = ("15-19", "20-24", "25-29", "30-34", "35-39", "40-44", "45-49")
AGE_ROWS = ("under 15", *GROUPS, "50 and over")
BETWEEN = GROUPS[1:-1]
FLAG = "out_of_domain_fertility"
LINK = "parent_person_id"
DURATION = "timedelta64[ns]"
MOMENT = "datetime64[ns]"


def _rule(year_younger=0.5, under_15=SET_ASIDE, from_50=SET_ASIDE):
    return AgeAtBirthRule(
        year_younger=year_younger,
        under_15=under_15,
        from_50=from_50,
        source=SOURCE,
    )


def _published(
    years=(YEAR,),
    *,
    value=0.1,
    unit="per_woman",
    boys=0.5,
    boys_unit="share_of_births",
    set_aside=(),
):
    """Give eight rows a year. ``set_aside`` names groups in every year."""
    rows = [
        (
            year,
            group,
            boys if group == "boys" else value,
            boys_unit if group == "boys" else unit,
            "invented reason" if group in set_aside else None,
        )
        for year in years
        for group in (*GROUPS, "boys")
    ]
    return pd.DataFrame(
        rows, columns=["year", "group", "value", "unit", "set_aside"]
    )


def _cells(years=(YEAR,), *, sex_ratio_years=(2019,), **published):
    return birth_cells(
        _published(years, **published), sex_ratio_years=sex_ratio_years
    )


def _start(ages, weights, *, sexes=None, year=START, first_id=1):
    """Hold people by their age on 31 December of the year after ``year``."""
    count = len(ages)
    return pd.DataFrame(
        {
            "person_id": np.arange(first_id, first_id + count),
            "year": year,
            "age": np.asarray(ages, dtype=np.int64) - 1,
            "sex": ["female"] * count if sexes is None else sexes,
            "weight": np.asarray(weights, dtype=np.float64),
        }
    )


def _unchanged(frame, *args):
    return frame


def _run(start, births, *, horizon=YEAR, deaths=None, arrivals=None):
    """Run the gate with named births, {year: [(mother, child's sex)]}."""

    def mortality(frame, context, rng):
        dead = (deaths or {}).get(context.year, [])
        return frame.loc[~frame["person_id"].isin(dead)].copy()

    def fertility(frame, context, marital, rng):
        named = births.get(context.year, [])
        mothers = [mother for mother, _ in named]
        out = materialize_maternal_births(
            frame,
            pd.DataFrame(
                {"parent_person_id": mothers, "birth_year": context.year},
                index=range(len(mothers)),
            ),
            context,
            rng,
        )
        born = ~out["person_id"].isin(frame["person_id"])
        out.loc[born, "sex"] = [sex for _, sex in named]
        return out

    modules = PeriodModules(
        mortality=mortality,
        aging=advance_age,
        marital_core=no_marital_transitions,
        fertility=fertility,
        disability=_unchanged,
        earnings=_unchanged,
        claiming=_unchanged,
        household_composition=_unchanged,
    )
    return run_gate(
        start,
        modules,
        GateRunRequest(horizon=horizon),
        scheduled_entries=arrivals,
        reserved_real_ids=(),
    )


def _score(result, cells, rule=None, *, source="run", repeat=0):
    return births_in_run(
        result,
        cells,
        rule=_rule() if rule is None else rule,
        source=source,
        repeat=repeat,
    )


def _values(scored):
    return scored.values.set_index("cell")["value"].to_dict()


def _rate(group, year=YEAR):
    return f"birth_rate|{year}|{group}"


def _detail(scored, year=YEAR):
    rows = scored.detail
    return rows.loc[rows["year"] == year].set_index("group")


def _with_slice(result, frame, year=YEAR):
    """Replace one year's slice, as a fault in a later step would."""
    slices = list(result.projection.slices)
    slices[year - result.start_year] = frame
    return replace(
        result, projection=replace(result.projection, slices=tuple(slices))
    )


def _slice(result, year=YEAR):
    return result.projection.slices[year - result.start_year].copy()


def _two_years():
    """Two births in 2031, then an arrival's birth and a death in 2032."""
    start = _start(
        [20, 20, 25, 24, 27, 17, 32, 37, 42, 47],
        [2, 3, 4, 5, 4, 1, 1, 1, 1, 1],
    )
    arrival = _start([22], [1], year=YEAR, first_id=50)
    return _run(
        start,
        {YEAR: [(1, "male"), (3, "female")], YEAR + 1: [(50, "male")]},
        horizon=YEAR + 1,
        deaths={YEAR + 1: [5]},
        arrivals={YEAR + 1: arrival},
    )


@pytest.mark.parametrize(
    ("year_younger", "expected"),
    [
        (
            0,
            {
                (YEAR, "15-19"): 0,
                (YEAR, "20-24"): 1 / 5,
                (YEAR, "25-29"): 1 / 2,
                (YEAR + 1, "20-24"): 1 / 6,
            },
        ),
        (
            0.5,
            {
                (YEAR, "15-19"): 2 / 7,
                (YEAR, "20-24"): 6 / 19,
                (YEAR, "25-29"): 1 / 3,
                (YEAR + 1, "20-24"): 2 / 17,
            },
        ),
    ],
)
def test_two_years_by_hand(year_younger, expected):
    years = (YEAR, YEAR + 1)
    values = _values(_score(_two_years(), _cells(years), _rule(year_younger)))
    for year in years:
        for group in GROUPS:
            assert values[_rate(group, year)] == pytest.approx(
                expected.get((year, group), 0), rel=1e-12
            )


def test_births_split_by_a_quarter():
    """The woman of 20 gives 1 of her 4 births to 19, and 1 of 4 years."""
    run = _run(
        _start([20, 22, 18], [4, 6, 3]),
        {YEAR: [(1, "male"), (3, "female")]},
    )
    cells = _cells(set_aside=[g for g in GROUPS if g not in GROUPS[:2]])
    scored = _score(run, cells, _rule(0.25))
    births = _detail(scored)["births"]
    assert births[["15-19", "20-24"]].tolist() == [1 + 3, 3]
    values = _values(scored)
    assert values[_rate("15-19")] == 4 / 4
    assert values[_rate("20-24")] == 3 / 9
    assert values["share_of_boys|2031"] == 4 / 7


def test_a_departure_changes_who_remains():
    """She counts nowhere, and the rate of those who remain is higher."""
    start = _start([22, 23], [1, 1])
    births = {YEAR: [(1, "male")]}
    cells = _cells(set_aside=[g for g in GROUPS if g != "20-24"])
    stays = _score(_run(start, births), cells, _rule(0))
    leaves = _score(_run(start, births, deaths={YEAR: [2]}), cells, _rule(0))
    assert _values(stays)[_rate("20-24")] == 1 / 2
    assert _values(leaves)[_rate("20-24")] == 1
    assert _detail(leaves).loc["20-24", "woman_years"] == 1


def test_share_of_boys_is_weighted():
    values = _values(_score(_two_years(), _cells((YEAR, YEAR + 1))))
    assert values["share_of_boys|2031"] == pytest.approx(1 / 3, rel=1e-12)
    assert values["share_of_boys|2032"] == 1


def test_values_follow_the_unit_of_the_rates():
    run = _two_years()
    per_woman = _score(run, _cells(), _rule(0))
    per_1000 = _score(
        run, _cells(value=200.0, unit="per_1000_women"), _rule(0)
    )
    assert _values(per_1000)[_rate("20-24")] == 200
    assert _values(per_1000)[_rate("25-29")] == 500
    assert _values(per_1000)["share_of_boys|2031"] == pytest.approx(1 / 3)
    assert_frame_equal(per_1000.detail, per_woman.detail)


def test_detail_by_hand():
    """Women of 25 give half to 24; the 2031 girl is one in 2032."""
    scored = _score(_two_years(), _cells((YEAR, YEAR + 1)))
    first, second = _detail(scored), _detail(scored, YEAR + 1)
    assert list(first.index) == [*AGE_ROWS, "boys", "girls"]
    births = {"15-19": 1, "20-24": 3, "25-29": 2, "boys": 2, "girls": 4}
    assert first["births"].to_dict() == {
        row: births.get(row, 0) for row in first.index
    }
    women = {"under 15": 4, "15-19": 3.5, "20-24": 9.5, "25-29": 6}
    women |= {"30-34": 1, "35-39": 1, "40-44": 1, "45-49": 1}
    assert first["woman_years"].dropna().to_dict() == {
        row: women.get(row, 0) for row in AGE_ROWS
    }
    # The ages are 21, 21, 26, 25, 18, 33, 38, 43 and 48, and 22 arrives.
    assert second.loc["20-24", "woman_years"] == 8.5
    assert second.loc["25-29", "woman_years"] == 6.5
    assert second["births"].to_dict() == {
        row: 1 if row in ("20-24", "boys") else 0 for row in second.index
    }
    assert first.loc[["boys", "girls"], "woman_years"].isna().all()
    assert scored.rule == _rule()


@pytest.mark.parametrize(
    ("setting", "youngest", "oldest"),
    [(SET_ASIDE, 1 / 5, 1 / 4), (NEAREST_GROUP, 2 / 5, 1 / 2)],
)
def test_only_births_move_at_the_ends(setting, youngest, oldest):
    run = _run(
        _start([15, 16, 47, 50], [2, 4, 3, 2]),
        {YEAR: [(1, "male"), (4, "female")]},
    )
    cells = _cells(set_aside=BETWEEN)
    scored = _score(run, cells, _rule(under_15=setting, from_50=setting))
    values = _values(scored)
    assert values["birth_rate|2031|15-19"] == pytest.approx(youngest)
    assert values["birth_rate|2031|45-49"] == pytest.approx(oldest)
    # The detail stays as it was before any birth moved.
    detail = _detail(scored)
    assert detail["births"].to_dict() == {
        **dict.fromkeys(AGE_ROWS, 0),
        **{"under 15": 1, "15-19": 1, "45-49": 1, "50 and over": 1},
        **{"boys": 2, "girls": 2},
    }
    assert detail.loc["under 15", "woman_years"] == 1 + 2
    assert detail.loc["15-19", "woman_years"] == 1 + 4
    assert detail.loc["45-49", "woman_years"] == 3 + 1
    assert detail.loc["50 and over", "woman_years"] == 1


def test_each_end_moves_its_own_births():
    # Half of the 2 births at 15 were at 14, and half of the 6 at 50 at 50.
    run = _run(
        _start([15, 16, 47, 50], [2, 4, 3, 6]),
        {YEAR: [(1, "male"), (4, "female")]},
    )
    cells = _cells(set_aside=BETWEEN)
    aside = _values(_score(run, cells))
    moved = _values(
        _score(run, cells, _rule(0.5, NEAREST_GROUP, NEAREST_GROUP))
    )
    assert (aside[_rate("15-19")], aside[_rate("45-49")]) == (1 / 5, 3 / 6)
    assert (moved[_rate("15-19")], moved[_rate("45-49")]) == (2 / 5, 6 / 6)


def test_each_end_follows_its_own_setting():
    run = _run(
        _start([15, 16, 47, 50], [2, 4, 3, 2]),
        {YEAR: [(1, "male"), (4, "female")]},
    )
    cells = _cells(set_aside=BETWEEN)
    young = _values(_score(run, cells, _rule(under_15=NEAREST_GROUP)))
    old = _values(_score(run, cells, _rule(from_50=NEAREST_GROUP)))
    assert (young[_rate("15-19")], young[_rate("45-49")]) == (2 / 5, 1 / 4)
    assert (old[_rate("15-19")], old[_rate("45-49")]) == (1 / 5, 1 / 2)


def test_chances_by_age_on_the_day_come_back():
    """200 women who are a on 31 December have 2a − 19 births.

    Half of the year's births come before the birthday, at a − 1. At age x
    the yearly chance is (x − 9)/100, so 200 women have
    100 (a − 10)/100 + 100 (a − 9)/100 births.
    """
    ages = np.repeat(np.arange(14, 52), 200)
    start = _start(ages, np.ones(len(ages)))
    mothers = [
        int(person)
        for age in range(14, 52)
        for person in start.loc[start["age"] == age - 1, "person_id"][
            : 2 * age - 19
        ]
    ]
    run = _run(
        start,
        {YEAR: [(m, ("male", "female")[m % 2]) for m in mothers]},
    )
    chances = {
        group: np.mean([(x - 9) / 100 for x in range(low, low + 5)])
        for group, low in zip(GROUPS, range(15, 50, 5), strict=True)
    }
    assert list(chances.values()) == pytest.approx(
        [0.08, 0.13, 0.18, 0.23, 0.28, 0.33, 0.38]
    )
    spread, reached = (
        _values(_score(run, _cells(), _rule(share))) for share in (0.5, 0)
    )
    for group, chance in chances.items():
        assert spread[_rate(group)] == pytest.approx(chance, rel=1e-12)
        assert reached[_rate(group)] == pytest.approx(
            chance - 0.005, rel=1e-12
        )


def test_one_half_is_not_exact_for_moved_births():
    """200 women of each age from 45 to 50 on 31 December, chances as above.

    By age at the birth, 380 births are at 45 to 49 and 200 / 2 * 0.41 = 41
    at 50, so 0.421 per woman of 45 to 49 with those moved. One half puts
    81 / 2 = 40.5 at 50. The births at 49 make up for that, unless the ones
    at 50 count too.
    """
    ages = np.repeat(np.arange(45, 51), 200)
    start = _start(ages, np.ones(len(ages)))
    births = [
        (int(person), "male")
        for age in range(45, 51)
        for person in start.loc[start["age"] == age - 1, "person_id"][
            : 2 * age - 19
        ]
    ]
    run = _run(start, {YEAR: births})
    cells = _cells(set_aside=GROUPS[:-1])
    aside, moved = (
        _values(_score(run, cells, _rule(from_50=setting)))[_rate("45-49")]
        for setting in (SET_ASIDE, NEAREST_GROUP)
    )
    assert aside == pytest.approx(0.380, rel=1e-12)
    assert moved == pytest.approx(0.4205, rel=1e-12)


def test_zero_rate_stays():
    """Women without a birth give 0, and every cell keeps its row."""
    run = _run(
        _start([17, 22, 27, 32, 37, 42, 47], [1] * 7), {YEAR: [(2, "male")]}
    )
    cells = _cells()
    scored = _score(run, cells, _rule(0), source="seed", repeat=3)
    assert scored.values["cell"].tolist() == cells.cells["cell"].tolist()
    assert list(scored.values.columns) == ["cell", "source", "repeat", "value"]
    assert set(scored.values["source"]) == {"seed"}
    assert set(scored.values["repeat"]) == {3}
    assert _values(scored) == {
        **{_rate(group): float(group == "20-24") for group in GROUPS},
        "share_of_boys|2031": 1,
    }


def test_a_cell_set_aside_keeps_its_row_without_a_value():
    run = _run(_start([22], [1]), {})
    others = [group for group in GROUPS if group != "20-24"]
    cells = _cells(set_aside=(*others, "boys"))
    values = _values(_score(run, cells, _rule(0)))
    assert values.pop(_rate("20-24")) == 0
    assert len(values) == 7
    assert all(math.isnan(value) for value in values.values())


def test_a_cell_set_aside_still_shows_its_value():
    cells = _cells((YEAR, YEAR + 1), set_aside=("20-24", "boys"))
    values = _values(_score(_two_years(), cells, _rule(0)))
    assert values[_rate("20-24")] == 1 / 5
    assert values["share_of_boys|2032"] == 1


def test_women_out_of_domain_stay_in_the_rates():
    start = _start([22, 23, 24, 26, 30], [1, 2, 3, 4, 5])
    start[FLAG] = pd.array([True, False, None, True, True], dtype="boolean")
    start.loc[4, "sex"] = "male"
    run = _run(start, {YEAR: [(2, "male")]})
    cells = _cells(set_aside=[g for g in GROUPS if g != "20-24"])
    scored = _score(run, cells, _rule(0))
    assert _values(scored)[_rate("20-24")] == 2 / 6
    column = "woman_years_out_of_domain"
    assert _detail(scored)[column].dropna().to_dict() == {
        **dict.fromkeys(AGE_ROWS, 0),
        **{"20-24": 1, "25-29": 4},
    }
    half = _detail(_score(run, cells, _rule(0.5)))[column]
    assert (half["20-24"], half["25-29"]) == (1, 4)

    del start[FLAG]
    plain = _score(_run(start, {YEAR: [(2, "male")]}), cells, _rule(0))
    assert _detail(plain)[column].isna().all()


def test_women_out_of_domain_split_by_the_rule():
    """A quarter of the women of 20 and of 25 goes to the group below."""
    start = _start([20, 25], [4, 8])
    start[FLAG] = pd.array([True, True], dtype="boolean")
    run = _run(start, {})
    scored = _score(run, _cells(set_aside=(*GROUPS, "boys")), _rule(0.25))
    out = _detail(scored)["woman_years_out_of_domain"]
    assert out[["15-19", "20-24", "25-29"]].tolist() == [1, 3 + 2, 6]


@pytest.mark.parametrize("source", ["run", "design", "seed"])
def test_every_source_is_kept(source):
    scored = _score(_two_years(), _cells(), source=source, repeat=2)
    assert set(scored.values["source"]) == {source}


def test_newborn_step_stores_exact_links():
    """Mothers above 2**53 stay exact in the step's ``Int64`` links."""
    first = 2**53 + 1
    start = _start([22, 24, 27, 33], [1, 2, 4, 8], first_id=first)
    start["person_id"] = start["person_id"].astype("Int64")

    def marital(frame, context, rng):
        return MaritalStepResult(
            sim_years=frame.iloc[0:0].copy(),
            births=pd.DataFrame(
                {
                    "parent_person_id": [first, first + 1, first + 2],
                    "birth_year": context.year,
                    "birth_order": 1,
                }
            ),
        )

    modules = PeriodModules(
        mortality=_unchanged,
        aging=advance_age,
        marital_core=marital,
        fertility=NewbornPacketStep(SexRatioPin(0.5, SOURCE)),
        disability=_unchanged,
        earnings=_unchanged,
        claiming=_unchanged,
        household_composition=_unchanged,
    )
    run = run_gate(
        start, modules, GateRunRequest(horizon=YEAR), reserved_real_ids=()
    )
    frame = _slice(run)
    assert frame["parent_person_id"].dtype == "Int64"
    cells = _cells(set_aside=("15-19", *GROUPS[4:]))
    scored = _score(run, cells, _rule(0))
    values = _values(scored)
    assert values[_rate("20-24")] == 1
    assert values[_rate("25-29")] == 1
    assert values[_rate("30-34")] == 0
    children = frame.loc[frame["parent_person_id"].notna()]
    boys = children.loc[children["sex"] == "male", "weight"].sum()
    assert values["share_of_boys|2031"] == boys / 7
    # The step keeps newborns out of the fertility model's domain.
    out = _detail(scored)["woman_years_out_of_domain"]
    assert out["under 15"] == 7 - boys
    assert out["20-24"] == 0


def test_cells_have_names_units_and_reasons():
    cells = _cells(
        (YEAR + 1, YEAR),
        value=120.0,
        unit="per_1000_women",
        set_aside=("45-49",),
    )
    table = cells.cells
    names = [
        name
        for year in (YEAR, YEAR + 1)
        for name in (
            *(_rate(group, year) for group in GROUPS),
            f"share_of_boys|{year}",
        )
    ]
    assert AGE_GROUPS == GROUPS
    assert table["cell"].tolist() == names
    assert list(table.columns) == [
        "cell",
        "family",
        "source_class",
        "measure",
        "reference",
        "reference_variance",
        "eligible",
        "reason",
    ]
    assert table["family"].tolist() == [n.split("|")[0] for n in names]
    assert set(table["source_class"]) == {"administrative"}
    assert table["reference_variance"].isna().all()
    aside = table["cell"].str.endswith("|45-49")
    assert table["eligible"].dtype == bool
    assert table["eligible"].tolist() == (~aside).tolist()
    assert set(table.loc[aside, "measure"]) == {"difference"}
    assert set(table.loc[~aside, "measure"]) == {"log_ratio"}
    assert set(table.loc[aside, "reason"]) == {"invented reason"}
    assert table.loc[~aside, "reason"].isna().all()
    assert table["reference"].tolist() == ([120.0] * 7 + [0.5]) * 2
    assert cells.units == {
        name: (
            "per_1000_women"
            if name.startswith("birth_rate")
            else "share_of_births"
        )
        for name in names
    }
    with pytest.raises(FrozenInstanceError):
        cells.units = {}


def test_the_units_can_only_be_read():
    cells = _cells(set_aside=[g for g in GROUPS if g != "20-24"])
    before = _values(_score(_two_years(), cells, _rule(0)))[_rate("20-24")]
    with pytest.raises(TypeError):
        cells.units[_rate("20-24")] = "per_1000_women"
    after = _values(_score(_two_years(), cells, _rule(0)))[_rate("20-24")]
    assert before == after == 1 / 5


def test_the_cells_keep_their_own_copies():
    table, units = _cells().cells, dict(_cells().units)
    cells = BirthCells(cells=table, units=units)
    table["reference"] = 0.0
    units[_rate("20-24")] = "per_1000_women"
    assert_frame_equal(cells.cells, _cells().cells)
    assert cells.units == _cells().units


def test_an_edited_table_does_not_reach_the_cells():
    run = _run(_start([22], [1]), {})
    cells = _cells(set_aside=GROUPS)
    kept = cells.cells
    table = cells.cells
    table["eligible"] = False
    table.loc[:, "cell"] = _rate("20-24")
    table.loc[:, "reference"] = 0.0
    assert_frame_equal(cells.cells, kept)
    with pytest.raises(RateUndefined, match=r"share_of_boys\|2031"):
        _score(run, cells)


@pytest.mark.parametrize(
    "again", [copy.deepcopy, lambda cells: pickle.loads(pickle.dumps(cells))]
)
def test_the_cells_can_go_to_another_process(again):
    cells = _cells(unit="per_1000_women", set_aside=("45-49",))
    there = again(cells)
    assert type(there) is type(cells)
    assert_frame_equal(there.cells, cells.cells)
    assert there.units == cells.units
    with pytest.raises(TypeError):
        there.units[_rate("20-24")] = "per_woman"
    assert_frame_equal(
        _score(_two_years(), there).values, _score(_two_years(), cells).values
    )


@pytest.mark.parametrize(("ratio", "share"), [(1050, 21 / 41), (800, 4 / 9)])
def test_sex_ratio_becomes_a_share(ratio, share):
    cells = _cells(boys=ratio, boys_unit="boys_per_1000_girls")
    boys = cells.cells.set_index("cell").loc["share_of_boys|2031"]
    assert boys["reference"] == pytest.approx(share, rel=1e-15)
    assert cells.units["share_of_boys|2031"] == "share_of_births"


def test_cells_can_be_frozen_before_the_values_are_open():
    published = _published(value=None, boys=None)
    cells = birth_cells(published, sex_ratio_years=[])
    assert cells.cells["reference"].isna().all()
    assert cells.cells["eligible"].all()
    assert _values(_score(_two_years(), cells, _rule(0)))[
        _rate("20-24")
    ] == pytest.approx(1 / 5)


def test_a_zero_rate_may_be_set_aside():
    published = _published()
    zero = published["group"] == "45-49"
    published.loc[zero, "value"] = 0.0
    published.loc[zero, "set_aside"] = "a zero needs its own rule"
    row = birth_cells(published, sex_ratio_years=()).cells.iloc[6]
    assert (row["reference"], row["measure"]) == (0, "difference")


def _edit(row, **changes):
    def edit(published):
        rows = published["group"] == row
        for column, value in changes.items():
            published[column] = published[column].astype(object)
            published.loc[rows, column] = value
        return published

    return edit


@pytest.mark.parametrize(
    "edit",
    [
        lambda p: p.iloc[1:],
        lambda p: p.iloc[:0],
        lambda p: pd.concat([p, p.iloc[[0]]]),
        lambda p: p.drop(columns="unit"),
        lambda p: None,
        _edit("15-19", group="10-14"),
        _edit("15-19", year=2031.5),
        _edit("15-19", unit="per_100_women"),
        _edit("15-19", unit=None),
        _edit("15-19", unit=pd.NA),
        _edit("15-19", group=pd.NA),
        _edit("15-19", year=pd.NA),
        _edit("15-19", unit="share_of_births"),
        _edit("15-19", unit="per_1000_women"),
        _edit("15-19", unit="per_1000_women", set_aside="invented reason"),
        _edit("15-19", value=-0.01),
        _edit("15-19", value=1.01),
        _edit("15-19", value=math.inf),
        _edit("15-19", value="0.1"),
        _edit("15-19", value=np.timedelta64(1, "ns")),
        _edit("15-19", year=np.timedelta64(2031, "ns")),
        _edit("15-19", value=0.0),
        _edit("15-19", set_aside=" "),
        _edit("15-19", set_aside=True),
        _edit("boys", unit="per_woman"),
        _edit("boys", value=0.0),
        _edit("boys", value=1.0),
        _edit("boys", value=0, unit="boys_per_1000_girls"),
        _edit("boys", value=-3000, unit="boys_per_1000_girls"),
        _edit("boys", value=-1000, unit="boys_per_1000_girls"),
        _edit("boys", value=1050),
    ],
)
def test_bad_references_are_refused(edit):
    with pytest.raises(InvalidBirthReference, match="REFERENCE"):
        birth_cells(edit(_published()), sex_ratio_years=())


def _twice(frame, column):
    """Return the frame with one column repeated at its end."""
    return pd.concat([frame, frame[[column]]], axis=1)


@pytest.mark.parametrize(
    "column", ["year", "group", "value", "unit", "set_aside"]
)
def test_a_published_column_there_twice_is_refused(column):
    with pytest.raises(InvalidBirthReference, match=f"twice.*{column}"):
        birth_cells(_twice(_published(), column), sex_ratio_years=())
    noted = _twice(_published().assign(note="-"), "note")
    assert len(birth_cells(noted, sex_ratio_years=()).cells) == 8


@pytest.mark.parametrize(
    ("row", "unit"),
    [
        ("15-19", "per_100_women"),
        ("15-19", "per_1000_women"),
        ("boys", "per_woman"),
    ],
)
def test_a_wrong_unit_is_refused_before_the_values_are_open(row, unit):
    published = _edit(row, unit=unit)(_published(value=None, boys=None))
    with pytest.raises(InvalidBirthReference, match="unit"):
        birth_cells(published, sex_ratio_years=())


def test_a_rate_above_one_per_woman_is_refused_in_either_unit():
    unit = "per_1000_women"
    assert _cells(value=1000.0, unit=unit).cells["reference"].iloc[0] == 1000
    with pytest.raises(InvalidBirthReference, match="1000"):
        _cells(value=1000.5, unit=unit)


def test_two_units_among_the_rates_are_refused_across_years():
    published = pd.concat(
        [
            _published((YEAR,)),
            _published((YEAR + 1,), value=100.0, unit="per_1000_women"),
        ]
    )
    with pytest.raises(InvalidBirthReference, match="two units"):
        birth_cells(published, sex_ratio_years=())


def test_boys_need_setting_aside_in_a_year_behind_the_pin():
    years = (YEAR, YEAR + 1)
    with pytest.raises(SexRatioAlreadyUsed, match="2032"):
        _cells(years, sex_ratio_years=(2019, YEAR + 1))
    with pytest.raises(SexRatioAlreadyUsed, match="2032"):
        _cells(years, boys=None, sex_ratio_years=(YEAR + 1,))
    aside = _cells(years, sex_ratio_years=years, set_aside=("boys",))
    assert not aside.cells.set_index("cell").loc["share_of_boys|2031"][
        "eligible"
    ]


def test_each_year_behind_the_pin_is_checked():
    """Boys are aside in the second of two years, but not in the first."""
    published = pd.concat(
        [_published((YEAR,)), _published((YEAR + 1,), set_aside=("boys",))]
    )
    for years in ((YEAR, YEAR + 1), (YEAR + 1, YEAR), (YEAR,)):
        with pytest.raises(SexRatioAlreadyUsed, match="2031"):
            birth_cells(published, sex_ratio_years=years)
    cells = birth_cells(published, sex_ratio_years=(YEAR + 1,)).cells
    assert cells.loc[7, "eligible"] and not cells.loc[15, "eligible"]


def test_only_a_gate_run_is_read():
    production = replace(_two_years(), kind="production")
    with pytest.raises(NotAGateRun, match="production"):
        _score(production, _cells())


@pytest.mark.parametrize("year", [START - 1, START, YEAR + 2])
def test_a_year_outside_the_run_is_refused(year):
    with pytest.raises(YearOutsideRun, match=str(year)):
        _score(_two_years(), _cells((YEAR, year)))


def _one_birth():
    """Person 1 has person 4, a boy; person 2 is a man."""
    start = _start([22, 40, 23], [2, 2, 3], sexes=["female", "male", "female"])
    return _run(start, {YEAR: [(1, "male")]})


def _set(person, column, value):
    def edit(frame):
        frame[column] = frame[column].astype(object)
        frame.loc[frame["person_id"] == person, column] = value
        return frame

    return edit


ONE_BIRTH_CELLS = {"set_aside": [g for g in GROUPS if g != "20-24"]}


@pytest.mark.parametrize(
    "edit",
    [
        lambda f: f.loc[f["person_id"] != 4],
        lambda f: f.loc[f["person_id"] != 1],
        lambda f: f.drop(columns="parent_person_id"),
        _set(1, "sex", "male"),
        _set(1, "weight", 2.5),
        _set(1, "weight", 2.00001),
        _set(4, "parent_person_id", None),
        _set(4, "parent_person_id", pd.NA),
        _set(4, "parent_person_id", math.nan),
        _set(4, "parent_person_id", pd.NaT),
        _set(4, "parent_person_id", np.timedelta64("NaT", "ns")),
        _set(4, "parent_person_id", 1.5),
        _set(4, "parent_person_id", 2),
        _set(4, "parent_person_id", 99),
        _set(4, "parent_person_id", True),
        _set(4, "parent_person_id", "1"),
    ],
)
def test_a_birth_without_an_exact_mother_is_refused(edit):
    run = _one_birth()
    assert _values(_score(run, _cells(**ONE_BIRTH_CELLS), _rule(0)))[
        _rate("20-24")
    ] == pytest.approx(2 / 5)
    with pytest.raises(BirthNotTraceable, match="BIRTH_NOT_TRACEABLE"):
        _score(_with_slice(run, edit(_slice(run))), _cells(**ONE_BIRTH_CELLS))


@pytest.mark.parametrize("parent", [3, 4])
def test_a_child_of_the_year_is_nobodys_mother(parent):
    """Girls 3 and 4 are born this year, and each weighs what 1 and 2 do."""
    run = _run(
        _start([22, 23], [1, 1]), {YEAR: [(1, "female"), (2, "female")]}
    )
    cells = _cells(set_aside=(*GROUPS, "boys"))
    assert _values(_score(run, cells, _rule(0)))[_rate("20-24")] == 1
    frame = _set(3, "parent_person_id", parent)(_slice(run))
    with pytest.raises(BirthNotTraceable, match="same year"):
        _score(_with_slice(run, frame), cells, _rule(0))


def _baby_arrives(age):
    """A girl of ``age`` arrives, and the woman of 22 has a boy."""
    baby = _start([22], [1], first_id=50).assign(age=age)
    return _run(
        _start([22], [1]), {YEAR: [(1, "male")]}, arrivals={YEAR: baby}
    )


def test_a_girl_who_arrives_as_a_baby_is_nobodys_mother():
    """She comes at 0, and is 1 in December."""
    run = _baby_arrives(0)
    cells = _cells(**ONE_BIRTH_CELLS)
    scored = _score(run, cells, _rule(0))
    assert _values(scored)[_rate("20-24")] == 1
    women = _detail(scored)["woman_years"].dropna()
    assert women[women != 0].to_dict() == {"under 15": 1, "20-24": 1}

    frame = _slice(run)
    assert frame.set_index("person_id").loc[50, "age"] == 1
    (child,) = frame.loc[frame["parent_person_id"].notna(), "person_id"]
    changed = _with_slice(run, _set(child, "parent_person_id", 50)(frame))
    with pytest.raises(BirthNotTraceable, match="the year before"):
        _score(changed, cells, _rule(0))


def test_nobody_arrives_before_her_birth():
    """At −1 she would be 0 in December, and none of the year's births."""
    run = _baby_arrives(-1)
    with pytest.raises(InvalidRunRows, match="somebody else is"):
        _score(run, _cells(**ONE_BIRTH_CELLS))


def test_a_girl_of_the_run_is_no_mother_in_the_next_year():
    """The girl of 2031 is 1 in 2032. The check asks nothing from 2 on."""
    run = _run(
        _start([22], [1]),
        {YEAR: [(1, "female")], YEAR + 2: [(1, "male")]},
        horizon=YEAR + 2,
    )
    late = _run(
        _start([22], [1]),
        {YEAR: [(1, "female")], YEAR + 1: [(1, "male")]},
        horizon=YEAR + 1,
    )
    frame = _set(3, "parent_person_id", 2)(_slice(late, YEAR + 1))
    with pytest.raises(BirthNotTraceable, match="the year before"):
        _score(
            _with_slice(late, frame, YEAR + 1),
            _cells((YEAR + 1,), set_aside=GROUPS),
        )
    frame = _set(3, "parent_person_id", 2)(_slice(run, YEAR + 2))
    scored = _score(
        _with_slice(run, frame, YEAR + 2),
        _cells((YEAR + 2,), set_aside=GROUPS),
    )
    assert _detail(scored, YEAR + 2).loc["under 15", "births"] == 1


def _late_birth():
    """The woman of 50 has a girl, person 3, beside a woman of 48."""
    return _run(_start([50, 48], [1, 1]), {YEAR: [(1, "female")]})


@pytest.mark.parametrize("age", [1, 48])
def test_a_newborn_with_another_age_is_refused(age):
    run = _late_birth()
    cells = _cells(set_aside=[g for g in GROUPS if g != "45-49"])
    rule = _rule(0.5, from_50=NEAREST_GROUP)
    # The woman of 48 gives one year, and the one of 50 half of one at 49.
    assert _values(_score(run, cells, rule))[_rate("45-49")] == 1 / 1.5
    frame = _set(3, "age", age)(_slice(run))
    with pytest.raises(InvalidRunRows, match="not all newborns are 0"):
        _score(_with_slice(run, frame), cells, rule)


def test_somebody_else_of_0_is_refused():
    run = _late_birth()
    with pytest.raises(InvalidRunRows, match="somebody else is"):
        _score(
            _with_slice(run, _set(2, "age", 0)(_slice(run))),
            _cells(set_aside=(*GROUPS, "boys")),
        )


def test_a_child_who_died_in_its_first_year_is_refused():
    """The slice lacks the boy, and his birth can't be counted."""
    run = _one_birth()
    frame = _slice(run)
    left = frame.loc[frame["person_id"] != 4]
    with pytest.raises(BirthNotTraceable, match="child 4 isn't in"):
        _score(_with_slice(run, left), _cells(**ONE_BIRTH_CELLS))


@pytest.mark.parametrize(
    "storage",
    ["float16", "float32", "Float32", "float64", "Float64", "Int64", "object"],
)
def test_small_links_pass_in_any_storage(storage):
    run = _one_birth()
    frame = _slice(run)
    frame["parent_person_id"] = frame["parent_person_id"].astype(storage)
    values = _values(
        _score(_with_slice(run, frame), _cells(**ONE_BIRTH_CELLS), _rule(0))
    )
    assert values[_rate("20-24")] == 2 / 5


@pytest.mark.parametrize(
    ("storage", "limit"),
    [("float16", 2**11), ("float32", 2**24), ("Float32", 2**24)],
)
def test_a_link_stops_where_its_storage_rounds(storage, limit):
    """At the limit itself, the number after it may have been rounded."""
    run = _one_birth()
    for mother, exact in ((limit - 1, True), (limit, False)):
        frame = _slice(run)
        frame["person_id"] = frame["person_id"].replace({1: mother})
        links = frame["parent_person_id"].replace(1, mother).astype(storage)
        assert links.iat[-1] == mother
        frame["parent_person_id"] = links
        changed = _with_slice(run, frame)
        if exact:
            values = _values(
                _score(changed, _cells(**ONE_BIRTH_CELLS), _rule(0))
            )
            assert values[_rate("20-24")] == 2 / 5
        else:
            with pytest.raises(BirthNotTraceable, match="exact"):
                _score(changed, _cells(**ONE_BIRTH_CELLS))


@pytest.mark.parametrize("large", [2**53, 2**53 + 1, 2**62 + 1])
def test_large_links_pass_as_integers_and_not_as_floats(large):
    run = _one_birth()
    frame = _slice(run)
    frame["person_id"] = frame["person_id"].replace({1: large})
    whole = _set(4, "parent_person_id", large)(frame.copy())
    values = _values(
        _score(_with_slice(run, whole), _cells(**ONE_BIRTH_CELLS), _rule(0))
    )
    assert values[_rate("20-24")] == 2 / 5
    rounded = _set(4, "parent_person_id", float(large))(frame.copy())
    with pytest.raises(BirthNotTraceable):
        _score(_with_slice(run, rounded), _cells(**ONE_BIRTH_CELLS))


def test_a_large_float_link_below_the_limit_passes():
    run = _one_birth()
    frame = _slice(run)
    assert frame["parent_person_id"].dtype == "float64"
    large = 2**53 - 1
    frame["person_id"] = frame["person_id"].replace({1: large})
    frame["parent_person_id"] = frame["parent_person_id"].replace(1, large)
    values = _values(
        _score(_with_slice(run, frame), _cells(**ONE_BIRTH_CELLS), _rule(0))
    )
    assert values[_rate("20-24")] == 2 / 5


@pytest.mark.parametrize(
    "edit",
    [
        _set(3, "sex", "F"),
        _set(3, "sex", None),
        _set(2, "age", None),
        _set(2, "age", math.nan),
        _set(2, "age", 40.5),
        _set(2, "age", "40"),
        lambda f: f.drop(columns="age"),
        lambda f: f.assign(**{FLAG: "no"}),
        lambda f: f.assign(**{FLAG: 0}),
        lambda f: f.assign(**{FLAG: 1}),
        lambda f: f.assign(**{FLAG: 1.0}),
        lambda f: _set(1, FLAG, 1)(f.assign(**{FLAG: False})),
        _set(1, "person_id", True),
        _set(3, "person_id", np.timedelta64(3, "ns")),
        _set(3, "person_id", np.timedelta64(7, "ns")),
        _set(3, "person_id", np.datetime64(7, "ns")),
        lambda f: f.assign(person_id=f["person_id"].astype(DURATION)),
        lambda f: f.assign(person_id=f["person_id"].astype(MOMENT)),
        _set(4, "parent_person_id", np.timedelta64(1, "ns")),
        _set(4, "parent_person_id", np.datetime64(1, "ns")),
        lambda f: f.assign(parent_person_id=1).astype({LINK: DURATION}),
        lambda f: f.assign(parent_person_id=1).astype({LINK: MOMENT}),
        _set(2, "age", np.timedelta64(40, "ns")),
        _set(2, "age", -1),
        _set(2, "age", -1.0),
        _set(2, "weight", np.timedelta64(2, "ns")),
        _set(3, "person_id", 3.0),
        _set(3, "person_id", None),
        _set(3, "person_id", 2),
        _set(2, "weight", None),
        _set(2, "weight", pd.NA),
        _set(2, "weight", math.nan),
        _set(2, "weight", -1.0),
        _set(2, "weight", "2"),
        _set(2, "weight", True),
    ],
)
def test_unreadable_rows_are_refused(edit):
    run = _one_birth()
    with pytest.raises(InvalidRunRows, match="2031"):
        _score(_with_slice(run, edit(_slice(run))), _cells(**ONE_BIRTH_CELLS))


def test_a_duration_adds_no_woman():
    """To NumPy 7 nanoseconds are a whole number, and equal person 7."""
    run = _run(_start([22], [1], first_id=7), {YEAR: [(7, "male")]})
    cells = _cells(**ONE_BIRTH_CELLS)
    assert _values(_score(run, cells, _rule(0)))[_rate("20-24")] == 1
    frame = _slice(run)
    row = frame.iloc[[0]].astype({"person_id": object})
    row["person_id"] = pd.Series([np.timedelta64(7, "ns")], dtype=object)
    more = pd.concat([frame.astype({"person_id": object}), row])
    assert [type(person) for person in more["person_id"]][-1] is np.timedelta64
    with pytest.raises(InvalidRunRows, match="whole number"):
        _score(_with_slice(run, more), cells, _rule(0))


@pytest.mark.parametrize(
    "value", [np.timedelta64(4, "ns"), np.datetime64(4, "ns"), 4.0, True]
)
def test_the_child_of_a_birth_has_a_whole_number(value):
    run = _one_birth()
    (birth,) = [e for e in run.events if e.kind == PopulationEventKind.BIRTH]
    assert birth.person_id == 4
    object.__setattr__(birth, "person_id", value)
    with pytest.raises(InvalidRunRows, match="a birth of 2031"):
        _score(run, _cells(**ONE_BIRTH_CELLS))


@pytest.mark.parametrize(
    "column",
    ["person_id", "sex", "age", "weight", "parent_person_id", FLAG],
)
def test_a_column_there_twice_in_a_slice_is_refused(column):
    run = _one_birth()
    frame = _twice(_slice(run).assign(**{FLAG: False}), column)
    with pytest.raises(InvalidRunRows, match=f"2031.*twice.*{column}"):
        _score(_with_slice(run, frame), _cells(**ONE_BIRTH_CELLS))


def test_settings_may_be_numpy_numbers():
    published = _published()
    published["year"] = published["year"].astype("uint64")
    cells = birth_cells(published, sex_ratio_years=np.array([2019], "uint16"))
    scored = _score(
        _two_years(), cells, _rule(np.float32(0.25)), repeat=np.uint64(3)
    )
    plain = _score(_two_years(), _cells(), _rule(0.25), repeat=3)
    assert_frame_equal(scored.values, plain.values)
    with pytest.raises(SexRatioAlreadyUsed):
        _cells(sex_ratio_years=[np.uint64(YEAR)])


def test_whole_ages_pass_in_any_storage():
    run = _one_birth()
    expected = _score(run, _cells(**ONE_BIRTH_CELLS)).values
    for storage in ("float64", "Int64", "object"):
        frame = _slice(run)
        frame["age"] = frame["age"].astype(storage)
        actual = _score(_with_slice(run, frame), _cells(**ONE_BIRTH_CELLS))
        assert_frame_equal(actual.values, expected)


def test_an_eligible_cell_without_a_base_is_refused():
    run = _run(_start([22], [1]), {})
    with pytest.raises(RateUndefined, match=r"birth_rate\|2031\|15-19"):
        _score(run, _cells(set_aside=("boys",)))
    with pytest.raises(RateUndefined, match=r"share_of_boys\|2031"):
        _score(run, _cells(set_aside=GROUPS))


@pytest.mark.parametrize(
    "change",
    [
        {"year_younger": -0.1},
        {"year_younger": 1.1},
        {"year_younger": math.nan},
        {"year_younger": True},
        {"year_younger": "0.5"},
        {"year_younger": np.timedelta64(1, "ns")},
        {"year_younger": pd.NA},
        {"under_15": "set_aside"},
        {"under_15": pd.NA},
        {"from_50": None},
        {"source": "invented birth convention"},
    ],
)
def test_a_bad_rule_is_refused(change):
    settings = {
        "year_younger": 0.5,
        "under_15": SET_ASIDE,
        "from_50": SET_ASIDE,
        "source": SOURCE,
    }
    assert AgeAtBirthRule(**settings).year_younger == 0.5
    with pytest.raises(InvalidBirthCall):
        AgeAtBirthRule(**(settings | change))


def test_the_rule_has_no_defaults_and_is_frozen():
    with pytest.raises(TypeError):
        AgeAtBirthRule()
    with pytest.raises(FrozenInstanceError):
        _rule().year_younger = 0


@pytest.mark.parametrize(
    "change",
    [
        {"repeat": -1},
        {"repeat": 0.5},
        {"repeat": True},
        {"repeat": None},
        {"repeat": pd.NA},
        {"repeat": np.timedelta64(1, "ns")},
        {"source": "bootstrap"},
        {"source": None},
        {"source": pd.NA},
        {"rule": None},
        {"cells": pd.DataFrame()},
    ],
)
def test_a_bad_call_is_refused(change):
    call = {"cells": _cells(), "rule": _rule(), "source": "run", "repeat": 0}
    call |= change
    with pytest.raises(InvalidBirthCall):
        births_in_run(_two_years(), call.pop("cells"), **call)


@pytest.mark.parametrize(
    "years", [2019, "2019", [2019.5], [None], [pd.NA], pd.NA, [True]]
)
def test_unreadable_sex_ratio_years_are_refused(years):
    with pytest.raises(InvalidBirthCall):
        _cells(sex_ratio_years=years)


def test_refusals_have_their_own_codes():
    refusals = [
        value
        for value in vars(module).values()
        if inspect.isclass(value)
        and issubclass(value, OpenPopulationError)
        and value is not OpenPopulationError
    ]
    codes = {refusal.code for refusal in refusals}
    assert len(refusals) == len(codes) == 8
    assert all(code.startswith("BIRTH_GATE_") for code in codes)
    assert str(NotAGateRun("text")).startswith("BIRTH_GATE_")


def test_the_module_imports_no_aligned_or_baseline_code():
    """Keep targets out of the gate's own imports (design §5.1)."""
    imported = set()
    for node in ast.walk(ast.parse(inspect.getsource(module))):
        if isinstance(node, ast.ImportFrom):
            imported.add(node.module)
        elif isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
    ours = {name for name in imported if name.startswith("populace_dynamics")}
    assert ours == {
        "populace_dynamics.engine.accounting",
        "populace_dynamics.open_population.conventions",
        "populace_dynamics.open_population.errors",
        # The next two are only read for types.
        "populace_dynamics.open_population.events",
        "populace_dynamics.open_population.harness",
    }


def _drawn(seed):
    """Draw 60 people, their births in two years and a rule."""
    rng = np.random.default_rng([20261224, seed])
    count = 60
    start = _start(
        rng.integers(1, 65, count),
        rng.uniform(0.1, 5000, count),
        sexes=rng.choice(["female", "male"], count, p=[0.8, 0.2]).tolist(),
    )
    start[FLAG] = pd.array(rng.random(count) < 0.2, dtype="boolean")
    start.loc[rng.random(count) < 0.2, FLAG] = pd.NA
    # Whoever is 0 in the first frame is 1 in the next, and no mother.
    women = start.loc[
        (start["sex"] == "female") & (start["age"] > 0), "person_id"
    ].to_numpy()
    births = {
        year: [
            (int(mother), str(rng.choice(["male", "female"])))
            for mother in rng.choice(women, rng.integers(1, 15), replace=False)
        ]
        for year in (YEAR, YEAR + 1)
    }
    rule = _rule(
        float(rng.choice([0, 1, 0.5, rng.random()])),
        *(
            OutsideAges(o)
            for o in rng.choice([o.value for o in OutsideAges], 2)
        ),
    )
    return start, births, rule


ALL_ASIDE = {"set_aside": (*GROUPS, "boys")}


@pytest.mark.parametrize("seed", range(50))
def test_births_and_woman_years_are_kept(seed):
    start, births, rule = _drawn(seed)
    run = _run(start, births, horizon=YEAR + 1)
    years = (YEAR, YEAR + 1)
    scored = _score(run, _cells(years, **ALL_ASIDE), rule)
    for year in years:
        detail = _detail(scored, year)
        born = math.fsum(
            event.weight
            for event in run.events
            if event.kind == PopulationEventKind.BIRTH and event.year == year
        )
        ages = detail.loc[list(AGE_ROWS)]
        both = detail.loc[["boys", "girls"], "births"].sum()
        assert ages["births"].sum() == pytest.approx(born, rel=1e-12)
        assert both == pytest.approx(born, rel=1e-12)
        frame = _slice(run, year)
        women = frame.loc[frame["sex"] == "female"]
        assert ages["woman_years"].sum() == pytest.approx(
            women["weight"].sum(), rel=1e-12
        )
        flagged = women[FLAG].fillna(False).astype(bool)
        assert ages["woman_years_out_of_domain"].sum() == pytest.approx(
            women.loc[flagged, "weight"].sum(), rel=1e-12
        )


@pytest.mark.parametrize("seed", range(50))
def test_order_and_scale_change_no_value(seed):
    start, births, rule = _drawn(seed)
    cells = _cells((YEAR, YEAR + 1), **ALL_ASIDE)
    run = _run(start, births, horizon=YEAR + 1)
    expected = _score(run, cells, rule).values
    assert expected["value"].notna().sum() >= 8

    shuffled = run
    for year in (YEAR, YEAR + 1):
        frame = _slice(run, year).sample(frac=1, random_state=seed)
        shuffled = _with_slice(shuffled, frame, year)
    heavier = _run(
        start.assign(weight=start["weight"] * 8), births, horizon=YEAR + 1
    )
    for other in (shuffled, heavier):
        assert_frame_equal(
            _score(other, cells, rule).values, expected, rtol=1e-12, atol=0
        )
