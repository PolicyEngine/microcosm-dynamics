"""Check the population gate's cells on invented people, worked by hand.

``docs/design/open_population.md`` §§3.1, 5.2 and 5.3 ask for a declared
mapping from a census day and a survey year to the run's December slices.
Every run here goes through ``run_gate``; no census or survey file is read.
"""

from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime, timedelta
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.engine.entrant_schedule import build_entrant_schedule
from populace_dynamics.engine.loop import PeriodModules
from populace_dynamics.engine.steps import advance_age
from populace_dynamics.open_population.acs_reader import (
    AcsYear,
    ReplicateDesign,
)
from populace_dynamics.open_population.conventions import (
    ControlUniverse,
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.errors import (
    OpenPopulationError,
    UniverseBridgeUnresolved,
)
from populace_dynamics.open_population.exits import no_marital_transitions
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.newborn import (
    SexRatioPin,
    append_newborn_packet,
)
from populace_dynamics.open_population.population_gate_cells import (
    DateOutsideRun,
    DateRule,
    EntrantRecordMissing,
    InvalidReference,
    InvalidRunRows,
    NotAGateRun,
    RunCells,
    SliceDayUnsupported,
    census_cells,
    entry_cells,
    foreign_born_during,
    population_on,
)

INVENTED = ConventionSource("invented dates", ConventionStatus.INVENTED)
RULE = DateRule((12, 31), INVENTED)
CENSUS_DAY = date(2020, 4, 1)
PERIODS = ((None, 1999), (2000, 2009), (2010, 2019))
STRATA = ["household", "institutional", "noninstitutional", "unknown"]
CELL_COLUMNS = [
    "cell",
    "family",
    "source_class",
    "measure",
    "reference",
    "reference_variance",
    "eligible",
    "reason",
]


def people(year, rows):
    """Lay out invented people on 31 December of ``year``."""
    frame = pd.DataFrame(rows)
    frame["year"] = year
    if "entry_year" in frame:
        frame["entry_year"] = frame["entry_year"].astype("Int64")
    return frame


def simulate(
    start, horizon, *, gone=(), abroad=(), births=None, entrants=None, **more
):
    """Run the gate; ``gone`` die and ``abroad`` leave, by year and ID.

    ``births`` holds each year's newborn rows, or is the step that adds them.
    """

    def mortality(frame, context, rng):
        dies = [(context.year, person) in gone for person in frame.person_id]
        return frame.loc[~np.array(dies, dtype=bool)].reset_index(drop=True)

    def hazard(frame, context):
        return [
            float((context.year, person) in abroad)
            for person in frame.person_id
        ]

    def fertility(frame, context, marital, rng):
        if callable(births):
            return births(frame, context, marital, rng)
        rows = (births or {}).get(context.year, [])
        if not rows:
            return frame
        born = pd.DataFrame(rows).assign(year=context.year, age=0)
        born["person_id"] = context.synthetic_id_allocator.allocate(len(born))
        return pd.concat([frame, born], ignore_index=True)

    def unchanged(frame, *args):
        return frame

    modules = PeriodModules(
        mortality=mortality,
        aging=advance_age,
        marital_core=no_marital_transitions,
        fertility=fertility,
        disability=unchanged,
        earnings=unchanged,
        claiming=unchanged,
        household_composition=unchanged,
    )
    return run_gate(
        start,
        modules,
        GateRunRequest(horizon),
        scheduled_entries=entrants,
        emigration_hazard=hazard,
        reserved_real_ids=(),
        **more,
    )


def with_slices(result, slices):
    """Return the run with other December slices."""
    projection = replace(result.projection, slices=tuple(slices))
    return replace(result, projection=projection)


def person(person_id, sex, age, weight, stratum="household", **more):
    return {
        "person_id": person_id,
        "sex": sex,
        "age": age,
        "weight": float(weight),
        "stratum": stratum,
        **more,
    }


def census_case():
    """Run the year 2020 for the six people counted by hand."""
    start = people(
        2019,
        [
            person(1, "female", 34, 183),
            person(2, "male", 82, 366, "institutional"),
            person(3, "female", 84, 33_489),
        ],
    )
    entrants = {
        2020: people(
            2019,
            [person(4, "male", 29, 33_489), person(5, "female", 40, 33_489)],
        )
    }
    result = simulate(
        start,
        2020,
        gone={(2020, 2), (2020, 3)},
        abroad={(2020, 5)},
        births={2020: [{"sex": "male", "weight": 183.0}]},
        entrants=entrants,
    )
    return result, entrants


def survey_case():
    """Run the year 2019 for immigrants and natives counted by hand."""

    def adult(person_id, weight, foreign_born, entry_year):
        return person(
            person_id,
            "female",
            40,
            weight,
            foreign_born=foreign_born,
            entry_year=entry_year,
        )

    start = people(
        2018,
        [
            adult(1, 100, True, 1995),
            adult(2, 60, True, 2012),
            adult(3, 8, True, None),
            adult(4, 50, False, 2005),
        ],
    )
    entrants = {
        2019: people(
            2018, [adult(5, 40, True, 2019), adult(6, 30, True, 2019)]
        ).drop(columns="entry_year")
    }
    result = simulate(
        start,
        2019,
        gone={(2019, 6)},
        abroad={(2019, 2)},
        births={
            2019: [{"sex": "female", "weight": 70.0, "foreign_born": False}]
        },
        entrants=entrants,
    )
    return result, entrants


def on(result, day, entrants, **changes):
    options = {
        "top_age": 85,
        "rule": RULE,
        "entrants": entrants,
        "source": "run",
        "repeat": 0,
    }
    return population_on(result, day, **(options | changes))


def during(result, year, entrants, **changes):
    options = {
        "periods": PERIODS,
        "rule": RULE,
        "entrants": entrants,
        "source": "run",
        "repeat": 0,
    }
    return foreign_born_during(result, year, **(options | changes))


def by_cell(counted):
    return counted.values.set_index("cell")["value"]


def line(counted, cell, stratum):
    """Return a cell's value, least and most in one stratum."""
    detail = counted.detail.set_index(["cell", "stratum"])
    return detail.loc[(cell, stratum), ["value", "least", "most"]].tolist()


def near(expected):
    return pytest.approx(expected, rel=1e-9, abs=1e-12)


def filled(counted):
    """Return the cells that hold anybody."""
    values = by_cell(counted)
    return values[values != 0].to_dict()


# --- A census day ----------------------------------------------------------


def test_census_day_by_hand():
    result, entrants = census_case()
    counted = on(result, CENSUS_DAY, entrants)
    assert filled(counted) == near(
        {
            "population|female|30-34": 137,
            "population|female|35-39": 46,
            "population|male|80-84": 274,
            "population|female|80-84": 18_769,
            "population|female|85+": 6_302,
            "population|male|0-4": 46,
            "population|male|25-29": 6_302,
            "population|male|30-34": 2_116,
            "population|female|40-44": 12_604,
        }
    )


def test_run_tables_have_a_row_for_each_cell_and_stratum():
    result, entrants = census_case()
    counted = on(result, CENSUS_DAY, entrants, source="seed", repeat=3)
    assert type(counted) is RunCells
    assert counted.rule is RULE
    assert list(counted.values) == ["cell", "source", "repeat", "value"]
    assert set(counted.values["source"]) == {"seed"}
    assert set(counted.values["repeat"]) == {3}
    cells = counted.values["cell"].tolist()
    assert len(cells) == len(set(cells)) == 36
    assert cells[0] == "population|female|0-4"
    assert cells[17:19] == ["population|female|85+", "population|male|0-4"]
    assert list(counted.detail) == [
        "cell",
        "stratum",
        "value",
        "least",
        "most",
    ]
    assert list(
        zip(counted.detail["cell"], counted.detail["stratum"], strict=True)
    ) == [(cell, stratum) for cell in cells for stratum in STRATA]
    summed = counted.detail.groupby("cell")["value"].sum()
    assert by_cell(counted).to_dict() == near(summed.to_dict())
    with pytest.raises(FrozenInstanceError):
        counted.rule = None


def test_institutions_stay_in_their_cell():
    result, entrants = census_case()
    counted = on(result, CENSUS_DAY, entrants)
    cell = "population|male|80-84"
    assert by_cell(counted)[cell] == near(274)
    assert line(counted, cell, "institutional") == near([274, 0, 366])
    assert line(counted, cell, "household") == [0, 0, 0]


def test_each_stratum_has_its_own_count():
    rows = [
        person(1, "female", 50, 80, "household"),
        person(2, "female", 50, 20, "institutional"),
        person(3, "female", 50, 10, "noninstitutional"),
        person(4, "female", 50, 5, None),
    ]
    rows = [{**row, "foreign_born": True, "entry_year": 1995} for row in rows]
    result = simulate(people(2018, rows), 2019)
    for counted, cell in (
        (on(result, date(2019, 4, 1), None), "population|female|50-54"),
        (on(result, date(2019, 12, 31), None), "population|female|50-54"),
        (during(result, 2019, None), "foreign_born|to-1999"),
    ):
        assert [line(counted, cell, stratum) for stratum in STRATA] == [
            near([weight] * 3) for weight in (80, 20, 10, 5)
        ]


def test_least_counts_who_stays_and_most_counts_everybody():
    result, entrants = census_case()
    counted = on(result, CENSUS_DAY, entrants)
    share = 92 / 366
    assert line(counted, "population|female|35-39", "household") == near(
        [46, 46, 46]
    )
    # The boy's stratum is missing, and he is 0 on every day.
    assert line(counted, "population|male|0-4", "unknown") == near(
        [46, 0, 183]
    )
    assert line(counted, "population|male|30-34", "household") == near(
        [2_116, 0, 33_489 * share]
    )
    assert line(counted, "population|female|85+", "household") == near(
        [6_302, 0, 33_489 * share]
    )
    assert line(counted, "population|female|40-44", "household") == near(
        [12_604, 0, 33_489]
    )


def test_somebody_who_came_and_left_counts():
    result, entrants = census_case()
    assert not any(
        5 in frame["person_id"].tolist() for frame in result.projection.slices
    )
    counted = on(result, CENSUS_DAY, entrants)
    assert by_cell(counted)["population|female|40-44"] == near(12_604)
    survey, arrivals = survey_case()
    assert during(survey, 2019, arrivals).values["value"].sum() == near(168)


def test_a_short_stay_has_a_birthday_too():
    # Half of 2020 is gone on 1 July, so half of the 80 are there. One half
    # of those is still 44, and the other half is 45.
    entrants = {2020: people(2019, [person(2, "male", 44, 80)])}
    result = simulate(
        people(2019, [person(1, "female", 39, 80)]),
        2020,
        abroad={(2020, 2)},
        entrants=entrants,
    )
    assert filled(on(result, date(2020, 7, 1), entrants)) == near(
        {
            "population|female|35-39": 40,
            "population|female|40-44": 40,
            "population|male|40-44": 20,
            "population|male|45-49": 20,
        }
    )


def test_last_day_is_the_slice_itself():
    result, entrants = census_case()
    # The slice needs neither the December before nor the short stays.
    counted = on(result, date(2020, 12, 31), None)
    assert filled(counted) == {
        "population|female|35-39": 183,
        "population|male|0-4": 183,
        "population|male|30-34": 33_489,
    }
    assert counted.detail["value"].equals(counted.detail["least"])
    assert counted.detail["value"].equals(counted.detail["most"])
    first = on(result, date(2019, 12, 31), entrants)
    assert filled(first) == {
        "population|female|30-34": 183,
        "population|male|80-84": 366,
        "population|female|80-84": 33_489,
    }


def test_missing_stratum_column_reads_as_unknown():
    result, entrants = census_case()
    result = with_slices(
        result,
        (f.drop(columns="stratum") for f in result.projection.slices),
    )
    entrants = {2020: entrants[2020].drop(columns="stratum")}
    counted = on(result, CENSUS_DAY, entrants)
    totals = counted.detail.groupby("stratum")["value"].sum()
    assert totals["unknown"] == near(counted.values["value"].sum())
    assert totals.drop("unknown").tolist() == [0, 0, 0]


def test_a_common_year_has_365_days():
    result = simulate(
        people(2018, [person(1, "male", 50, 365)]),
        2019,
        gone={(2019, 1)},
    )
    counted = on(result, date(2019, 4, 1), {}, top_age=0)
    assert counted.values["cell"].tolist() == [
        "population|female|0+",
        "population|male|0+",
    ]
    assert counted.values["value"].tolist() == near([0, 365 - 91])


def test_a_built_schedule_describes_short_stays():
    donor = pd.DataFrame(
        {
            "person_id": [71, 72],
            "weight": [1.0, 3.0],
            "entry_age": [29, 40],
            "is_female": [False, True],
            "source_year": 2013,
            "peinusyr": 1,
            "prcitshp": 5,
            "penatvty": 1,
            "foreign_born": True,
        }
    )
    built = []

    def schedule(allocator):
        built.append(
            build_entrant_schedule(
                donor, {2020: 366 / 250}, allocator=allocator
            )
        )
        return built[0]

    # The two entrants get the IDs 2 and 3, and the weights 366 and 1,098.
    result = simulate(
        people(2019, [person(1, "male", 50, 100)]),
        2020,
        abroad={(2020, 3)},
        schedule_builder=schedule,
    )
    counted = on(result, CENSUS_DAY, built[0].frames)
    values = by_cell(counted)
    share = Fraction(92, 366)
    assert values["population|male|25-29"] == near(
        float(366 * share * (1 - share))
    )
    assert line(counted, "population|female|40-44", "unknown") == near(
        [float(1_098 * 2 * share * (1 - share)), 0, 1_098]
    )
    slices = tuple(
        frame.assign(foreign_born=frame["person_id"] > 1, entry_year=2020)
        for frame in result.projection.slices
    )
    year = during(
        with_slices(result, slices),
        2020,
        built[0].frames,
        periods=((None, 2019), (2020, 2020)),
    )
    assert year.values["value"].tolist() == near([0, 366 / 2 + 366, 0])


# --- A survey year ---------------------------------------------------------


def test_survey_year_by_hand():
    result, entrants = survey_case()
    counted = during(result, 2019, entrants)
    assert counted.values["cell"].tolist() == [
        "foreign_born|to-1999",
        "foreign_born|2000-2009",
        "foreign_born|2010-2019",
        "foreign_born|unknown",
    ]
    assert counted.values["value"].tolist() == near([100, 0, 60, 8])
    assert line(counted, "foreign_born|2010-2019", "household") == near(
        [60, 0, 130]
    )
    assert line(counted, "foreign_born|to-1999", "household") == near(
        [100, 100, 100]
    )


def test_entry_year_makes_nobody_an_immigrant():
    result, entrants = survey_case()
    # The newborn's entry year is the birth year, and a native's is 2005.
    closing = result.projection.slices[-1]
    natives = closing.loc[~closing["foreign_born"].astype(bool)]
    assert sorted(natives["entry_year"].tolist()) == [2005, 2019]
    counted = by_cell(during(result, 2019, entrants))
    assert counted["foreign_born|2000-2009"] == 0
    assert counted["foreign_born|2010-2019"] == near(60)


def test_unknown_entry_year_keeps_its_line():
    result, entrants = survey_case()
    counted = during(result, 2019, entrants)
    assert by_cell(counted)["foreign_born|to-1999"] == near(100)
    assert line(counted, "foreign_born|unknown", "household") == near(
        [8, 8, 8]
    )


def test_a_period_holds_its_first_and_its_last_year():
    start = people(
        2018,
        [
            person(n, "male", 40, 2**n, foreign_born=True, entry_year=year)
            for n, year in enumerate((1999, 2000, 2009, 2010))
        ],
    )
    counted = during(simulate(start, 2019), 2019, None)
    assert counted.values["value"].tolist() == near([1, 2 + 4, 8, 0])
    years = pd.array([1999, 2005, 2000, 2009, 2010], "Int64")
    cells = entry_cells(survey_year(entry_year=years), PERIODS, min_records=0)
    assert cells["reference"].tolist() == near([100, 40 + 20, 7, 0])


def test_natives_who_come_are_no_immigrants():
    # Recent arrivals include natives born outside the fifty states.
    start = people(
        2018,
        [person(1, "male", 40, 9, foreign_born=True, entry_year=1995)],
    )
    natives = [person(n, "male", 30, 50, foreign_born=False) for n in (2, 3)]
    entrants = {2019: people(2018, natives)}
    result = simulate(start, 2019, abroad={(2019, 3)}, entrants=entrants)
    counted = during(result, 2019, entrants)
    assert counted.values["value"].tolist() == near([9, 0, 0, 0])
    assert counted.detail["most"].sum() == near(9)


def test_newborns_of_the_newborn_step_are_natives():
    # The step also widens the roster's columns to nullable types.
    def births(frame, context, marital, rng):
        born = pd.DataFrame(
            {
                "parent_person_id": [1],
                "birth_year": [context.year],
                "birth_order": [context.year - 2018],
            }
        )
        return append_newborn_packet(
            frame,
            born,
            context,
            marital,
            rng,
            sex_ratio=SexRatioPin(0.5, INVENTED),
        )

    mother = person(1, "female", 30, 366, foreign_born=True, entry_year=1995)
    result = simulate(people(2018, [mother]), 2020, births=births)
    counted = on(result, CENSUS_DAY, None).values["value"].sum()
    assert counted == near(366 + 366 + 92)
    for year in (2019, 2020):
        periods = ((None, 1999), (2000, year))
        counted = during(result, year, None, periods=periods)
        assert counted.values["value"].tolist() == near([366, 0, 0])


# --- The references --------------------------------------------------------


def survey_year(**changes):
    persons = pd.DataFrame(
        {
            "household": range(1, 6),
            "person_number": 1,
            "person_weight": [100.0, 50.0, 40.0, 20.0, 7.0],
            "age": 40,
            "sex": "female",
            "nativity": [
                "foreign_born",
                "native",
                "foreign_born",
                "foreign_born",
                "foreign_born",
            ],
            "citizenship": "invented",
            "entry_year": pd.array([1990, 2005, 2012, 2019, None], "Int64"),
        }
    )
    replicates = np.array([[104.0, 100], [50, 50], [38, 44], [20, 17], [7, 9]])
    return AcsYear(
        2019,
        persons.assign(**changes),
        replicates,
        ReplicateDesign(2, 0.5, INVENTED),
    )


def test_survey_reference_by_hand():
    cells = entry_cells(survey_year(), PERIODS, min_records=1)
    assert list(cells) == CELL_COLUMNS
    assert cells["cell"].tolist() == [
        "foreign_born|to-1999",
        "foreign_born|2000-2009",
        "foreign_born|2010-2019",
        "foreign_born|unknown",
    ]
    assert set(cells["family"]) == {"foreign_born_entry"}
    assert set(cells["source_class"]) == {"survey"}
    assert cells["reference"].tolist() == near([100, 0, 60, 7])
    assert cells["reference_variance"].tolist() == near([8, 0, 2.5, 2])
    assert cells["eligible"].dtype == bool
    assert cells["eligible"].tolist() == [True, False, True, False]
    assert cells["measure"].tolist() == [
        "log_ratio",
        "difference",
        "log_ratio",
        "difference",
    ]
    assert cells["reason"].isna().tolist() == [True, False, True, False]


def test_a_period_with_few_records_keeps_its_reference():
    cells = entry_cells(survey_year(), PERIODS, min_records=2)
    assert cells["eligible"].tolist() == [False, False, True, False]
    assert cells["reference"].tolist() == near([100, 0, 60, 7])
    assert cells["reference_variance"].tolist() == near([8, 0, 2.5, 2])


def census(people_at_each_age=10.0, last=100):
    ages = np.arange(last + 1)
    return pd.DataFrame(
        {
            "sex": np.repeat(["female", "male"], len(ages)),
            "age": np.tile(ages, 2),
            "people": people_at_each_age,
        }
    )


def reference(table, **changes):
    options = {
        "unit": "thousands",
        "universe": ControlUniverse.RESIDENT_ROSTER,
        "top_age": 85,
        "set_aside": {},
    }
    return census_cells(table, **(options | changes))


def test_census_reference_by_hand():
    cells = reference(
        census(), set_aside={"population|male|85+": "coverage not matched"}
    )
    assert list(cells) == CELL_COLUMNS
    assert len(cells) == cells["cell"].nunique() == 36
    assert set(cells["family"]) == {"census_age_sex"}
    assert set(cells["source_class"]) == {"census"}
    assert cells["reference"].tolist() == near(2 * ([50_000] * 17 + [160_000]))
    assert cells["reference_variance"].isna().all()
    aside = cells["cell"] == "population|male|85+"
    assert cells["eligible"].tolist() == (~aside).tolist()
    assert cells.loc[aside, "reason"].tolist() == ["coverage not matched"]
    assert cells.loc[~aside, "reason"].isna().all()
    assert set(cells.loc[aside, "measure"]) == {"difference"}
    assert set(cells.loc[~aside, "measure"]) == {"log_ratio"}


def test_census_counts_stay_with_their_age_and_sex():
    # As many women at each age as the age says, and 1,000 more men.
    table = census().assign(
        people=lambda t: t["age"] + 1_000 * (t["sex"] == "male")
    )
    cells = reference(table.sample(frac=1, random_state=4), unit="persons")
    women = [sum(range(first, first + 5)) for first in range(0, 85, 5)]
    women.append(sum(range(85, 101)))
    men = [5_000 + count for count in women[:-1]] + [16_000 + women[-1]]
    assert cells["reference"].tolist() == near(women + men)


def test_reference_and_run_share_their_cells_and_unit():
    result, entrants = census_case()
    table = census()
    cells = reference(table, unit="persons")
    assert cells["reference"].tolist() == near(2 * ([50] * 17 + [160]))
    counted = on(result, CENSUS_DAY, entrants)
    assert cells["cell"].tolist() == counted.values["cell"].tolist()
    shuffled = table.sample(frac=1, random_state=3)
    pd.testing.assert_frame_equal(reference(shuffled, unit="persons"), cells)
    survey, arrivals = survey_case()
    counted = during(survey, 2019, arrivals)
    cells = entry_cells(survey_year(), PERIODS, min_records=1)
    assert cells["cell"].tolist() == counted.values["cell"].tolist()


# --- What it refuses -------------------------------------------------------


def test_each_refusal_has_its_own_code():
    refusals = [
        SliceDayUnsupported,
        NotAGateRun,
        DateOutsideRun,
        EntrantRecordMissing,
        InvalidReference,
        InvalidRunRows,
    ]
    assert all(issubclass(kind, OpenPopulationError) for kind in refusals)
    codes = {kind.code for kind in refusals}
    assert len(codes) == 6
    assert OpenPopulationError.code not in codes


@pytest.mark.parametrize(
    "slice_day",
    [
        (7, 1),
        (4, 1),
        (31, 12),
        "12-31",
        (12.0, 31.0),
        (12, 31, 0),
        (12, pd.NA),
        (pd.NA, 31),
        pd.NA,
    ],
)
def test_only_december_slices_are_supported(slice_day):
    with pytest.raises(SliceDayUnsupported):
        DateRule(slice_day, INVENTED)


def test_the_rule_has_no_defaults():
    with pytest.raises(TypeError):
        DateRule((12, 31))
    with pytest.raises(TypeError):
        DateRule((12, 31), "a guess")
    with pytest.raises(FrozenInstanceError):
        RULE.slice_day = (7, 1)


def test_production_runs_are_refused():
    result, entrants = census_case()
    result = replace(result, kind="production", scenario="invented")
    with pytest.raises(NotAGateRun):
        on(result, CENSUS_DAY, entrants)
    with pytest.raises(NotAGateRun):
        during(result, 2020, entrants, periods=((None, 2020),))


@pytest.mark.parametrize(
    "day",
    [
        date(2019, 6, 1),
        date(2018, 12, 31),
        date(2021, 1, 1),
        date(2021, 12, 31),
    ],
)
def test_days_without_their_decembers_are_refused(day):
    result, entrants = census_case()
    with pytest.raises(DateOutsideRun):
        on(result, day, entrants)


@pytest.mark.parametrize("year", [2018, 2020])
def test_survey_years_without_their_decembers_are_refused(year):
    result, entrants = survey_case()
    with pytest.raises(DateOutsideRun):
        during(result, year, entrants, periods=((None, year),))


def test_a_day_is_a_date_without_a_clock():
    result, entrants = census_case()
    for day in (datetime(2020, 4, 1), "2020-04-01", pd.NaT, pd.NA):
        with pytest.raises(TypeError):
            on(result, day, entrants)


@pytest.mark.parametrize(
    "case", ["none", "missing", "year", "nobody", "person", "weight", "close"]
)
def test_short_stays_need_their_record(case):
    result, entrants = census_case()
    cohort = entrants[2020]
    entrants = {
        "none": None,
        "missing": pd.NA,
        "year": {2019: cohort},
        "nobody": {2020: cohort.iloc[:0]},
        "person": {2020: cohort.loc[cohort["person_id"] != 5]},
        "weight": {2020: cohort.assign(weight=33_490.0)},
        "close": {2020: cohort.assign(weight=33_489.0001)},
    }[case]
    with pytest.raises(EntrantRecordMissing):
        on(result, CENSUS_DAY, entrants)


def short_stay():
    """Run 2020 with man 1, who comes and leaves, and man 9, who stays."""
    entrants = {2020: people(2019, [person(1, "male", 44, 40)])}
    result = simulate(
        people(2019, [person(9, "male", 60, 7)]),
        2020,
        abroad={(2020, 1)},
        entrants=entrants,
    )
    return result, entrants


def test_a_short_stay_needs_its_weight_exactly():
    result, entrants = short_stay()
    entrants = {2020: entrants[2020].assign(weight=40.0001)}
    with pytest.raises(EntrantRecordMissing, match="another weight"):
        on(result, CENSUS_DAY, entrants)


def test_a_short_stay_in_float32_needs_its_weight_exactly():
    # 40.1 rounds to 40.099998 in float32, and Python would round the other
    # weight as well before it compares the two.
    cohort = people(2019, [person(1, "male", 44, 40)])
    cohort["weight"] = pd.Series([np.float32(40.1)], dtype=object)
    result = simulate(
        people(2019, [person(9, "male", 60, 7)]),
        2020,
        abroad={(2020, 1)},
        entrants={2020: cohort},
    )
    counted = on(result, date(2020, 7, 1), {2020: cohort})
    assert by_cell(counted).sum() == near(7 + float(np.float32(40.1)) / 2)
    with pytest.raises(EntrantRecordMissing, match="another weight"):
        on(result, date(2020, 7, 1), {2020: cohort.assign(weight=40.1)})


@pytest.mark.parametrize("storage", ["object", "bool", "boolean"])
def test_a_yes_is_not_person_1(storage):
    # The man of 44 is gone from the records, and a woman of 22 has ``True``.
    result, entrants = short_stay()
    woman = people(2019, [person(True, "female", 22, 40)])
    woman["person_id"] = woman["person_id"].astype(storage)
    with pytest.raises(InvalidRunRows, match="person_id"):
        on(result, date(2020, 7, 1), {2020: woman})


def timed_ids(frame, value):
    """Give the last row an ID that NumPy may take for a whole number."""
    ids = [*frame["person_id"].tolist()[:-1], value]
    timed = frame.assign(
        person_id=pd.Series(ids, dtype=object, index=frame.index)
    )
    assert type(timed["person_id"].iloc[-1]) is type(value)
    return timed


TIMES = [
    np.timedelta64(1, "ns"),
    np.timedelta64(1, "s"),
    np.datetime64(1, "ns"),
    timedelta(days=1),
    pd.Timedelta(1, "ns"),
    pd.Timestamp(1),
]


@pytest.mark.parametrize("value", TIMES)
def test_a_duration_is_not_person_1(value):
    # The man of 44 is gone from the records, and a woman of 22 has his
    # number in nanoseconds.
    result, _ = short_stay()
    woman = timed_ids(people(2019, [person(1, "female", 22, 40)]), value)
    with pytest.raises(InvalidRunRows, match="entrants of 2020.*person_id"):
        on(result, date(2020, 7, 1), {2020: woman})


@pytest.mark.parametrize("value", TIMES)
def test_a_duration_is_nobody_in_a_december(value):
    result, entrants = short_stay()
    first, last = result.projection.slices
    for slices, days in (
        ((first, timed_ids(last, value)), (CENSUS_DAY, date(2020, 12, 31))),
        ((timed_ids(first, value), last), (CENSUS_DAY, date(2019, 12, 31))),
    ):
        for day in days:
            with pytest.raises(InvalidRunRows, match="rows of.*person_id"):
                on(with_slices(result, slices), day, entrants)


@pytest.mark.parametrize("storage", ["timedelta64[ns]", "datetime64[ns]"])
def test_a_column_of_durations_or_dates_holds_no_ids(storage):
    result, entrants = short_stay()
    timed = with_slices(
        result,
        (f.astype({"person_id": storage}) for f in result.projection.slices),
    )
    for day in (CENSUS_DAY, date(2020, 12, 31)):
        with pytest.raises(InvalidRunRows, match="rows of.*person_id"):
            on(timed, day, entrants)
    cohort = entrants[2020].astype({"person_id": storage})
    with pytest.raises(InvalidRunRows, match="entrants of 2020.*person_id"):
        on(result, CENSUS_DAY, {2020: cohort})


@pytest.mark.parametrize("kind", ["BIRTH", "SCHEDULED_ENTRY", "DEATH"])
@pytest.mark.parametrize("value", [np.timedelta64(1, "ns"), 1.0, True])
def test_an_event_belongs_to_a_whole_number(kind, value):
    result, entrants = census_case()
    event = next(
        e for e in result.events if e.kind is PopulationEventKind[kind]
    )
    object.__setattr__(event, "person_id", value)
    for day in (CENSUS_DAY, date(2020, 12, 31)):
        with pytest.raises(InvalidRunRows, match="an event of 2020"):
            on(result, day, entrants)


@pytest.mark.parametrize("value", [np.True_, 1.0, 1.5, "1", None, pd.NA])
def test_every_entrant_has_a_whole_number(value):
    # The row beside the man's is wrong, and its person stays.
    result, entrants = short_stay()
    cohort = people(
        2019, [person(1, "male", 44, 40), person(2, "male", 30, 5)]
    )
    cohort["person_id"] = pd.Series([1, value], dtype=object)
    with pytest.raises(InvalidRunRows, match="person_id"):
        on(result, CENSUS_DAY, {2020: cohort})


@pytest.mark.parametrize("storage", ["Int64", "uint64", "int32", "object"])
def test_whole_numbers_match_in_any_storage(storage):
    result, entrants = census_case()
    expected = on(result, CENSUS_DAY, entrants)

    def stored(frame):
        return frame.astype({"person_id": storage})

    counted = on(
        with_slices(result, map(stored, result.projection.slices)),
        CENSUS_DAY,
        {2020: stored(entrants[2020])},
    )
    pd.testing.assert_frame_equal(counted.detail, expected.detail)


def changed(result, column, value, *, place=0, slices=slice(None)):
    """Set one row of a column in the chosen December slices."""
    frames = list(result.projection.slices)
    for at in range(len(frames))[slices]:
        values = frames[at][column].astype(object).tolist()
        values[place] = value
        frames[at] = frames[at].assign(**{column: values})
    return with_slices(result, frames)


@pytest.mark.parametrize(
    ("column", "value", "message"),
    [
        ("sex", "both", "a sex is not one of"),
        ("sex", None, "a sex is not one of"),
        ("stratum", "barracks", "a stratum is not one of"),
        ("age", None, "an age is missing"),
        ("age", 35.5, "an age is not whole"),
        ("age", "35", "an age is not a number"),
        ("age", True, "an age is not a number"),
        ("age", -1, "an age is negative"),
        ("age", np.timedelta64(35, "ns"), "an age is not a number"),
        ("weight", np.timedelta64(183, "ns"), "a weight is not a number"),
        ("weight", None, "a weight is missing"),
        ("weight", -1.0, "a weight is negative"),
        ("person_id", 4, "somebody twice"),
        ("person_id", True, "person_id"),
        ("person_id", 1.0, "person_id"),
        ("person_id", None, "person_id"),
    ],
)
def test_bad_rows_stop_a_census_day(column, value, message):
    result, entrants = census_case()
    result = changed(result, column, value, slices=slice(1, 2))
    for day in (date(2020, 12, 31), CENSUS_DAY):
        with pytest.raises(InvalidRunRows, match=message):
            on(result, day, entrants)


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("sex", "male"),
        ("stratum", "institutional"),
        ("stratum", None),
        ("age", 36),
        ("weight", 184.0),
    ],
)
def test_who_stays_is_the_same_in_both_decembers(column, value):
    result, entrants = census_case()
    result = changed(result, column, value, slices=slice(1, 2))
    with pytest.raises(InvalidRunRows, match="somebody who stayed"):
        on(result, CENSUS_DAY, entrants)


@pytest.mark.parametrize(("place", "age"), [(1, 0), (2, 1)])
def test_only_newborns_are_0_in_their_december(place, age):
    # In December 2020 the man who arrived is second, and the boy third.
    result, entrants = census_case()
    result = changed(result, "age", age, place=place, slices=slice(1, 2))
    for day in (CENSUS_DAY, date(2020, 12, 31)):
        with pytest.raises(InvalidRunRows, match="only the year's newborns"):
            on(result, day, entrants)


def test_a_baby_of_the_first_december_counts():
    # The run holds no births before its start, so nobody can say more.
    result = simulate(people(2019, [person(1, "female", 0, 366)]), 2020)
    for day in (date(2019, 12, 31), CENSUS_DAY, date(2020, 12, 31)):
        assert filled(on(result, day, None)) == near(
            {"population|female|0-4": 366}
        )


def test_a_baby_who_arrives_is_in_the_first_group():
    # She comes at 0, and is 1 in December. A day of 2020 is 1 of 366.
    baby = person(2, "female", 0, 366)
    entrants = {2020: people(2019, [baby])}
    start = people(2019, [person(1, "male", 50, 5)])
    stays = simulate(start, 2020, entrants=entrants)
    leaves = simulate(start, 2020, entrants=entrants, abroad={(2020, 2)})
    assert stays.projection.slices[-1]["age"].tolist() == [51, 1]
    for gone in range(1, 367):
        day = date(2019, 12, 31) + timedelta(days=gone)
        there = by_cell(on(stays, day, entrants))
        assert there["population|female|0-4"] == near(gone)
        assert there.sum() == near(gone + 5)
        there = by_cell(on(leaves, day, entrants))
        short = 2 * gone * (366 - gone) / 366
        assert there["population|female|0-4"] == near(short)
        assert there.sum() == near(short + 5)


@pytest.mark.parametrize("abroad", [(), {(2020, 2)}])
def test_nobody_arrives_before_her_birth(abroad):
    # At -1 she would be 0 in December, and none of the year's newborns.
    entrants = {2020: people(2019, [person(2, "female", -1, 366)])}
    start = people(2019, [person(1, "male", 50, 5)])
    result = simulate(start, 2020, entrants=entrants, abroad=abroad)
    message = "an age is negative" if abroad else "only the year's newborns"
    with pytest.raises(InvalidRunRows, match=message):
        on(result, CENSUS_DAY, entrants)
    last = date(2020, 12, 31)
    if abroad:
        assert filled(on(result, last, entrants)) == {
            "population|male|50-54": 5
        }
    else:
        with pytest.raises(InvalidRunRows, match=message):
            on(result, last, entrants)


@pytest.mark.parametrize(
    ("column", "value", "message"),
    [
        ("foreign_born", None, "foreign_born is missing"),
        ("foreign_born", "yes", "foreign_born is not a boolean"),
        ("foreign_born", 1, "foreign_born is not a boolean"),
        ("entry_year", 2020, "entered after 2019"),
        ("entry_year", 1995.5, "an entry year is not whole"),
        (
            "entry_year",
            np.timedelta64(1995, "ns"),
            "an entry year is not a number",
        ),
        ("stratum", "barracks", "a stratum is not one of"),
    ],
)
def test_bad_rows_stop_a_survey_year(column, value, message):
    result, entrants = survey_case()
    with pytest.raises(InvalidRunRows, match=message):
        during(changed(result, column, value), 2019, entrants)


def test_a_newborn_without_nativity_stops_a_survey_year():
    adult = person(1, "female", 30, 9, foreign_born=True, entry_year=2001)
    result = simulate(
        people(2018, [adult]),
        2019,
        births={2019: [{"sex": "male", "weight": 9.0}]},
    )
    assert on(result, date(2019, 12, 31), None).values["value"].sum() == 18
    with pytest.raises(InvalidRunRows, match="foreign_born is missing"):
        during(result, 2019, None)


@pytest.mark.parametrize("column", ["person_id", "sex", "age", "weight"])
def test_needed_columns_stop_a_census_day(column):
    result, entrants = census_case()
    without = with_slices(
        result, (f.drop(columns=column) for f in result.projection.slices)
    )
    for day in (CENSUS_DAY, date(2020, 12, 31)):
        with pytest.raises(InvalidRunRows, match=column):
            on(without, day, entrants)
    with pytest.raises(InvalidRunRows, match=column):
        on(result, CENSUS_DAY, {2020: entrants[2020].drop(columns=column)})


@pytest.mark.parametrize("column", ["foreign_born", "entry_year"])
def test_needed_columns_stop_a_survey_year(column):
    result, entrants = survey_case()
    without = with_slices(
        result, (f.drop(columns=column) for f in result.projection.slices)
    )
    with pytest.raises(InvalidRunRows, match=column):
        during(without, 2019, entrants)


def twice(frame, column):
    """Return the frame with one column repeated at its end."""
    return pd.concat([frame, frame[[column]]], axis=1)


@pytest.mark.parametrize(
    "column", ["person_id", "sex", "age", "weight", "stratum"]
)
def test_a_column_there_twice_stops_a_census_day(column):
    result, entrants = census_case()
    doubled = with_slices(
        result, (twice(frame, column) for frame in result.projection.slices)
    )
    for day in (CENSUS_DAY, date(2020, 12, 31)):
        with pytest.raises(InvalidRunRows, match=f"twice.*{column}"):
            on(doubled, day, entrants)
    with pytest.raises(InvalidRunRows, match=f"twice.*{column}"):
        on(result, CENSUS_DAY, {2020: twice(entrants[2020], column)})


@pytest.mark.parametrize("column", ["foreign_born", "entry_year"])
def test_a_column_there_twice_stops_a_survey_year(column):
    result, entrants = survey_case()
    doubled = with_slices(
        result, (twice(frame, column) for frame in result.projection.slices)
    )
    with pytest.raises(InvalidRunRows, match=f"twice.*{column}"):
        during(doubled, 2019, entrants)


def test_a_column_nobody_reads_may_be_there_twice():
    result, entrants = census_case()
    expected = on(result, CENSUS_DAY, entrants)
    doubled = with_slices(
        result, (twice(frame, "year") for frame in result.projection.slices)
    )
    counted = on(doubled, CENSUS_DAY, entrants)
    pd.testing.assert_frame_equal(counted.values, expected.values)


@pytest.mark.parametrize(
    "change",
    [
        {"source": "bootstrap"},
        {"source": None},
        {"source": pd.NA},
        {"source": ["run"]},
        {"repeat": -1},
        {"repeat": 0.5},
        {"repeat": True},
        {"repeat": pd.NA},
        {"repeat": np.timedelta64(1, "ns")},
    ],
)
def test_unknown_repeats_are_refused(change):
    result, entrants = census_case()
    with pytest.raises(InvalidRunRows):
        on(result, CENSUS_DAY, entrants, **change)
    survey, arrivals = survey_case()
    with pytest.raises(InvalidRunRows):
        during(survey, 2019, arrivals, **change)


@pytest.mark.parametrize(
    "number", [np.uint8, np.uint16, np.int16, np.int64, np.uint64]
)
def test_limits_may_be_numpy_numbers(number):
    result, entrants = census_case()
    pd.testing.assert_frame_equal(
        on(result, CENSUS_DAY, entrants, top_age=number(85)).detail,
        on(result, CENSUS_DAY, entrants).detail,
    )
    pd.testing.assert_frame_equal(
        reference(census(), top_age=number(85)), reference(census())
    )
    pd.testing.assert_frame_equal(
        entry_cells(survey_year(), PERIODS, min_records=number(2)),
        entry_cells(survey_year(), PERIODS, min_records=2),
    )


@pytest.mark.parametrize("number", [np.uint16, np.int16, np.int64, np.uint64])
def test_years_may_be_numpy_numbers(number):
    periods = [
        (None if first is None else number(first), number(last))
        for first, last in PERIODS
    ]
    result, entrants = survey_case()
    pd.testing.assert_frame_equal(
        during(result, number(2019), entrants, periods=periods).detail,
        during(result, 2019, entrants).detail,
    )
    pd.testing.assert_frame_equal(
        entry_cells(survey_year(), periods, min_records=1),
        entry_cells(survey_year(), PERIODS, min_records=1),
    )
    with pytest.raises(DateOutsideRun, match="31 December 2017"):
        during(result, number(2018), entrants, periods=((None, 2018),))


@pytest.mark.parametrize(
    "top_age", [84, -5, 85.0, None, pd.NA, True, np.timedelta64(85, "ns")]
)
def test_open_groups_start_at_a_multiple_of_five(top_age):
    result, entrants = census_case()
    with pytest.raises(InvalidReference):
        on(result, CENSUS_DAY, entrants, top_age=top_age)
    with pytest.raises(InvalidReference):
        reference(census(), top_age=top_age)


@pytest.mark.parametrize(
    "periods",
    [
        (),
        ((None, 2009), (2009, 2019)),
        ((None, 1999), (2001, 2019)),
        ((None, 1999), (2000, 2018)),
        ((None, 1999), (2000, 2020)),
        ((1900, 1999), (2000, 2019)),
        ((None, 1999), (None, 2019)),
        ((None, 1999), (2010, 2019), (2000, 2009)),
        ((None, 2009), (2010, 2004), (2005, 2019)),
        ((None, 1999), (2000.0, 2019)),
        ((None, 1999), (2000, np.timedelta64(2019, "ns"))),
        ((None, None),),
        (2019,),
        ((pd.NA, 1999), (2000, 2019)),
        ((None, 1999), (pd.NA, 2019)),
        ((None, pd.NA),),
        ((None, 1999), (2000, pd.NA)),
        pd.NA,
    ],
)
def test_periods_must_join_up_to_the_survey_year(periods):
    result, entrants = survey_case()
    with pytest.raises(InvalidReference):
        during(result, 2019, entrants, periods=periods)
    with pytest.raises(InvalidReference):
        entry_cells(survey_year(), periods, min_records=1)


@pytest.mark.parametrize(
    "table",
    [
        census().iloc[1:],
        census().iloc[:-1],
        pd.concat([census(), census().iloc[[7]]]),
        census().query("sex == 'female'"),
        census().replace({"sex": {"male": "both"}}),
        census().assign(people=np.where(np.arange(202) == 3, -1.0, 10)),
        census().assign(people=np.nan),
        census().assign(age=lambda t: t["age"] + 0.5),
        census().drop(columns="people"),
        census().iloc[:0],
        census(0.0),
    ],
    ids=[
        "no newborns",
        "one last age",
        "repeated",
        "one sex",
        "another sex",
        "negative",
        "missing",
        "half ages",
        "no column",
        "empty",
        "eligible zero",
    ],
)
def test_incomplete_census_tables_are_refused(table):
    with pytest.raises(InvalidReference):
        reference(table)


@pytest.mark.parametrize("column", ["sex", "age", "people"])
def test_a_census_column_there_twice_is_refused(column):
    with pytest.raises(InvalidReference, match=f"twice.*{column}"):
        reference(twice(census(), column))
    assert len(reference(twice(census().assign(note="-"), "note"))) == 36


def test_a_census_is_a_table():
    for table in (None, pd.NA, {"sex": [], "age": [], "people": []}):
        with pytest.raises(InvalidReference, match="people"):
            reference(table)


def test_the_open_group_starts_within_the_table():
    aside = {f"population|{sex}|85+": "none" for sex in ("female", "male")}
    with pytest.raises(InvalidReference, match="above the last age"):
        reference(census(last=84), set_aside=aside)
    assert len(reference(census(last=85))) == 36


def test_a_zero_can_be_set_aside():
    table = census()
    table.loc[table["age"] >= 100, "people"] = 0.0
    with pytest.raises(InvalidReference):
        reference(table, top_age=100)
    aside = {f"population|{sex}|100+": "none" for sex in ("female", "male")}
    cells = reference(table, top_age=100, set_aside=aside)
    assert cells.loc[~cells["eligible"], "reference"].tolist() == [0, 0]


@pytest.mark.parametrize(
    "change",
    [
        {"unit": "millions"},
        {"unit": None},
        {"unit": pd.NA},
        {"set_aside": None},
        {"set_aside": pd.NA},
        {"set_aside": {"population|male|85+": pd.NA}},
        {"set_aside": {"population|male|90+": "invented"}},
        {"set_aside": {"population|male|85+": " "}},
        {"set_aside": {"population|male|85+": None}},
    ],
)
def test_unknown_units_and_cells_are_refused(change):
    with pytest.raises(InvalidReference):
        reference(census(), **change)


@pytest.mark.parametrize(
    "universe", [ControlUniverse.SOCIAL_SECURITY_AREA, None, pd.NA]
)
def test_only_residents_are_compared(universe):
    with pytest.raises(UniverseBridgeUnresolved):
        reference(census(), universe=universe)


@pytest.mark.parametrize(
    "change",
    [
        {"nativity": "born at sea"},
        {"entry_year": pd.array([1990, 2005, 2012, 2020, None], "Int64")},
        {"person_weight": 0.0},
    ],
)
def test_unusable_survey_years_are_refused(change):
    with pytest.raises(InvalidReference):
        entry_cells(survey_year(**change), PERIODS, min_records=1)


@pytest.mark.parametrize(
    "min_records", [-1, 0, 1.5, None, pd.NA, True, np.timedelta64(2, "ns")]
)
def test_min_records_must_leave_no_eligible_zero(min_records):
    # With 0 the period without immigrants would be eligible at 0.
    with pytest.raises(InvalidReference):
        entry_cells(survey_year(), PERIODS, min_records=min_records)


def test_a_native_may_have_any_entry_year():
    years = pd.array([1990, 2025, 2012, 2019, None], "Int64")
    cells = entry_cells(survey_year(entry_year=years), PERIODS, min_records=1)
    assert cells["reference"].tolist() == near([100, 0, 60, 7])


# --- Properties on drawn runs ----------------------------------------------


def drawn_people(rng, ids, year):
    """Draw invented people, some immigrants without an entry year."""
    foreign_born = rng.random(len(ids)) < 0.5
    dated = rng.random(len(ids)) < 0.8
    strata = np.array([*STRATA[:3], None], dtype=object)
    entered = rng.integers(1960, year + 1, len(ids))
    return people(
        year,
        {
            "person_id": ids,
            "sex": rng.choice(["female", "male"], len(ids)),
            "age": rng.integers(0, 101, len(ids)),
            "weight": rng.uniform(0.5, 2_000, len(ids)),
            "stratum": strata[rng.integers(0, 4, len(ids))],
            "foreign_born": foreign_born,
            "entry_year": pd.Series(entered, dtype="Int64").where(dated),
        },
    )


def drawn_run(rng):
    """Draw a run over 2019 and 2020 with every way to come and go."""
    start = drawn_people(rng, np.arange(1, rng.integers(20, 50)), 2018)
    entrants = {
        year: drawn_people(rng, first + np.arange(12), year - 1).drop(
            columns="entry_year"
        )
        for year, first in ((2019, 101), (2020, 201))
    }
    gone, abroad = set(), set()
    for year in (2019, 2020):
        for person_id in [*start["person_id"], *range(101, 213)]:
            draw = rng.random()
            if draw < 0.2:
                gone.add((year, person_id))
            elif draw < 0.4:
                abroad.add((year, person_id))
    births = {
        year: [
            {
                "sex": str(rng.choice(["female", "male"])),
                "weight": rng.uniform(0.5, 2_000),
                "foreign_born": False,
            }
            for _ in range(5)
        ]
        for year in (2019, 2020)
    }
    result = simulate(
        start, 2020, gone=gone, abroad=abroad, births=births, entrants=entrants
    )
    return result, entrants


@pytest.fixture(scope="module")
def drawn_runs():
    rng = np.random.default_rng(20_261_224)
    return [drawn_run(rng) for _ in range(50)]


def short_stays(result, year):
    """Weigh those who came and left in ``year`` from the events alone."""
    events = [event for event in result.events if event.year == year]
    entered = {
        event.person_id: event.weight
        for event in events
        if event.kind is PopulationEventKind.SCHEDULED_ENTRY
    }
    left = {
        event.person_id
        for event in events
        if event.kind
        in (PopulationEventKind.DEATH, PopulationEventKind.EMIGRATION)
    }
    return sum(entered[person_id] for person_id in entered.keys() & left)


def test_a_day_sums_to_its_decembers(drawn_runs):
    rng = np.random.default_rng(1)
    brief = 0
    for result, entrants in drawn_runs:
        year = int(rng.integers(2019, 2021))
        length = 366 if year == 2020 else 365
        gone = int(rng.integers(1, length))
        day = date(year - 1, 12, 31) + timedelta(days=gone)
        share = gone / length
        before, after = (
            result.projection.slices[place]["weight"].sum()
            for place in (year - 2019, year - 2018)
        )
        stays = short_stays(result, year)
        brief += stays > 0
        counted = on(result, day, entrants)
        assert counted.values["value"].sum() == near(
            (1 - share) * before
            + share * after
            + 2 * share * (1 - share) * stays
        )
    assert brief > 40


def test_shuffled_rows_change_nothing(drawn_runs):
    rng = np.random.default_rng(2)

    def shuffle(frame):
        return frame.iloc[rng.permutation(len(frame))]

    for result, entrants in drawn_runs:
        order = rng.permutation(len(result.events))
        moved = replace(
            with_slices(result, map(shuffle, result.projection.slices)),
            events=tuple(result.events[place] for place in order),
        )
        mixed = {year: shuffle(entrants[year]) for year in (2020, 2019)}
        periods = ((None, 1999), (2000, 2020))
        for one, other in (
            (on(result, CENSUS_DAY, entrants), on(moved, CENSUS_DAY, mixed)),
            (
                during(result, 2020, entrants, periods=periods),
                during(moved, 2020, mixed, periods=periods),
            ),
        ):
            pd.testing.assert_frame_equal(
                one.values, other.values, rtol=1e-9, atol=0
            )
            pd.testing.assert_frame_equal(
                one.detail, other.detail, rtol=1e-9, atol=0
            )


def test_values_lie_between_least_and_most(drawn_runs):
    for result, entrants in drawn_runs:
        for counted in (
            on(result, CENSUS_DAY, entrants),
            on(result, date(2019, 11, 5), entrants, top_age=70),
            during(result, 2019, entrants),
        ):
            detail = counted.detail
            assert (detail["least"] <= detail["value"]).all()
            assert (detail["value"] <= detail["most"]).all()
            assert (detail["least"] < detail["most"]).any()


def test_a_year_of_days_averages_to_the_survey_year():
    def immigrant(person_id, weight, entry_year):
        return person(
            person_id,
            "male",
            30,
            weight,
            foreign_born=True,
            entry_year=entry_year,
        )

    start = people(
        2018,
        [
            immigrant(1, 100, 1995),
            immigrant(2, 60, 2012),
            immigrant(3, 90, None),
        ],
    )
    entrants = {
        2019: people(2018, [immigrant(4, 40, 2019), immigrant(5, 7_000, 2019)])
    }
    result = simulate(
        start,
        2019,
        gone={(2019, 2), (2019, 5)},
        abroad={(2019, 3)},
        births={
            2019: [{"sex": "female", "weight": 70.0, "foreign_born": True}]
        },
        entrants=entrants,
    )
    totals = [
        on(result, date(2018, 12, 31) + timedelta(days=gone), entrants)
        .values["value"]
        .sum()
        for gone in range(366)
    ]
    average = (sum(totals) - (totals[0] + totals[-1]) / 2) / 365
    survey = during(result, 2019, entrants).values["value"].sum()
    assert survey == near(100 + (60 + 90 + 40 + 70) / 2 + 7_000 / 3)
    assert average == pytest.approx(survey, rel=1e-5)


# --- Counting days instead of using the share of the year ------------------


def counted_shares():
    """Count birthdays, events and pairs of events for 1 April 2020."""
    days, census_day = range(1, 367), 92
    older = Fraction(sum(day <= census_day for day in days), 366)
    there_after_arrival = Fraction(sum(day <= census_day for day in days), 366)
    there_before_exit = Fraction(sum(day > census_day for day in days), 366)
    pairs = present = 0
    for arrival in days:
        for leaving in range(arrival, 367):
            weight = 1 if leaving == arrival else 2
            pairs += weight
            present += weight * (arrival <= census_day < leaving)
    return (
        older,
        there_after_arrival,
        there_before_exit,
        Fraction(present, pairs),
    )


def test_counting_days_gives_the_same_people():
    older, arrived, still_there, passing = counted_shares()
    younger = 1 - older
    exact = {
        "population|female|30-34": 183 * younger,
        "population|female|35-39": 183 * older,
        "population|male|80-84": 366 * still_there,
        "population|female|80-84": 33_489 * still_there * younger,
        "population|female|85+": 33_489 * still_there * older,
        "population|male|0-4": 183 * arrived,
        "population|male|25-29": 33_489 * arrived * younger,
        "population|male|30-34": 33_489 * arrived * older,
        "population|female|40-44": 33_489 * passing,
    }
    assert exact == {
        "population|female|30-34": 137,
        "population|female|35-39": 46,
        "population|male|80-84": 274,
        "population|female|80-84": 18_769,
        "population|female|85+": 6_302,
        "population|male|0-4": 46,
        "population|male|25-29": 6_302,
        "population|male|30-34": 2_116,
        "population|female|40-44": 12_604,
    }
    result, entrants = census_case()
    counted = filled(on(result, CENSUS_DAY, entrants))
    assert counted == near({cell: float(n) for cell, n in exact.items()})
