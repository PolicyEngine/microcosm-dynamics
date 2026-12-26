"""Projected deaths beside the published life tables.

Every person, weight and death here is invented.  The two published sets
of chances are the committed ones, and two tests hold them against the
person-years that the same publishers print.
"""

from __future__ import annotations

import csv
import dataclasses
import gzip
import itertools
import json
import math
import re
from decimal import Decimal
from enum import Enum
from fractions import Fraction
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from populace_dynamics import projected_deaths_check as check
from populace_dynamics.data import tr2026
from populace_dynamics.engine.loop import (
    SCHEDULED_ENTRIES_KEY,
    MaritalStepResult,
    PeriodModules,
    ProjectionEngine,
)
from populace_dynamics.harness.m6_reporting import (
    build_mortality_anchor_disclosure,
)

EXTERNAL = Path(__file__).resolve().parents[1] / "data" / "external"
SEXES = ("female", "male")
REFERENCES = ("trustees_2026", "nchs")
SOURCES = {"deaths_are": "drawn", "chances_from": ("nchs", "other")}


def invented_slice(year: int) -> pd.DataFrame:
    """150 men of weight 10: 100 of 65 and 50 of 66, three of them dead."""
    return pd.DataFrame(
        {
            "person_id": np.arange(150),
            "cal_year": year,
            "sex": "male",
            "age": [65] * 100 + [66] * 50,
            "weight": 10.0,
            "death": np.isin(np.arange(150), (0, 1, 149)),
        }
    )


def of_the_living(year: int) -> pd.DataFrame:
    """The slice of ``year`` without those who died in the one before it."""
    people = invented_slice(year)
    return people[~people["death"]].assign(death=False)


def one_row(**changes) -> pd.DataFrame:
    row = {"year": 2010, "sex": "male", "age": 65}
    row |= {"people": 100.0, "deaths": 2.0} | changes
    return pd.DataFrame([row])


YEARS = (1900, 2009, 2010, 2011, 2023, 2024, 2100)


def invented_table(rng: np.random.Generator) -> pd.DataFrame:
    """Up to 60 cells, aged 0 to 125, in years with and without NCHS."""
    table = pd.DataFrame(
        {
            "year": rng.choice(YEARS, size=60),
            "sex": rng.choice(SEXES, size=60),
            "age": rng.integers(0, 126, size=60),
            "people": rng.uniform(0.0, 5_000.0, size=60).round(3),
        }
    ).drop_duplicates(["year", "sex", "age"])
    table["deaths"] = table["people"] * rng.uniform(0.0, 1.0, len(table))
    return table


def refusal(call, *args, **kwargs) -> check.DeathCheckRefused:
    with pytest.raises(check.DeathCheckRefused) as caught:
        call(*args, **kwargs)
    return caught.value


# --- by hand ------------------------------------------------------------


@pytest.mark.parametrize(
    ("reference", "chances", "expected", "percent"),
    [
        ("trustees_2026", (0.016779, 0.018133), 25.846, 16.07),
        ("nchs", (0.016483, 0.017940), 25.453, 17.86),
    ],
)
def test_men_of_65_and_66_in_2010(reference, chances, expected, percent):
    """1,000 men of 65 and 500 of 66, of whom 30 die.

    The Trustees' q is 0.016123 at 65, 0.017446 at 66 and 0.018833 at 67.
    The chance over the year after 31 December is, at 65,
    1 - (1 - 0.016123) * (1 - 0.017446 / 2) / (1 - 0.016123 / 2).
    """
    people = check.from_mortality_slices([invented_slice(2010)])
    assert people["people"].tolist() == [1000.0, 500.0]
    assert people["deaths"].tolist() == [20.0, 10.0]
    result = check.compare_projected_deaths(people, **SOURCES)
    band = result.bands[result.bands["reference"] == reference]
    assert len(band) == 1
    band = band.iloc[0]
    assert (band["year"], band["sex"]) == (2010, "male")
    assert (band["first_age"], band["last_age"]) == (65, 74)
    assert (band["people"], band["deaths"]) == (1500.0, 30.0)
    assert band["percent"] == pytest.approx(percent, abs=5e-3)
    assert band["expected"] == pytest.approx(expected, abs=5e-4)
    assert band["standing"] == "realized"
    assert result.left_out.empty
    published = check.published_chances(reference, 2010, "male")
    assert published[65:67] == pytest.approx(chances, abs=5e-7)


def test_people_who_come_in_during_a_year_count_in_it_whole(monkeypatch):
    """100 people and 20 arrivals at 10 percent: 12 deaths are expected.

    The model's own loop adds the arrivals, and its mortality step finds
    them there.  The 12 who die are two arrivals and ten others.
    """
    slices = []

    def mortality(frame, context, rng):
        dead = frame["person_id"].isin([*range(10), 100, 101])
        part = frame[["person_id", "age", "sex", "weight"]]
        slices.append(part.assign(cal_year=context.year, death=dead))
        return frame[~dead]

    def aging(frame, context, rng):
        return frame.assign(year=context.year, age=frame["age"] + 1)

    def unchanged(frame, *others):
        return frame

    def marital(frame, context, rng):
        return MaritalStepResult(sim_years=frame, births=pd.DataFrame())

    everybody = pd.DataFrame(
        {
            "person_id": np.arange(120),
            "year": 2009,
            "sex": "female",
            "age": 70,
            "weight": 1.0,
        }
    )
    ProjectionEngine(
        PeriodModules(mortality, aging, marital, *[unchanged] * 4, unchanged)
    ).project(
        everybody[:100],
        end_year=2010,
        draw_index=0,
        metadata={SCHEDULED_ENTRIES_KEY: {2010: everybody[100:]}},
    )
    people = check.from_mortality_slices(slices)
    assert people.to_dict("records") == [
        {
            "year": 2010,
            "sex": "female",
            "age": 70,
            "people": 120.0,
            "deaths": 12.0,
        }
    ]

    def ten_percent(reference, year, sex):
        return np.full(check.AGES, 0.1)

    monkeypatch.setattr(check, "published_chances", ten_percent)
    bands = check.compare_projected_deaths(people, **SOURCES).bands
    assert bands["reference"].tolist() == list(REFERENCES)
    assert bands["people"].tolist() == [120.0, 120.0]
    assert bands["expected"].tolist() == pytest.approx([12.0, 12.0])
    assert bands["percent"].tolist() == pytest.approx([0.0, 0.0], abs=1e-9)


def test_nchs_has_no_table_for_2011():
    people = check.from_mortality_slices([invented_slice(2011)])
    result = check.compare_projected_deaths(people, **SOURCES)
    assert result.bands["reference"].tolist() == ["trustees_2026"]
    left = result.left_out.to_dict("records")
    assert left == [
        {
            "reference": "nchs",
            "year": 2011,
            "sex": "male",
            "reason": "no_table_for_year",
            "people": 1500.0,
            "deaths": 30.0,
        }
    ]
    assert np.isnan(check.published_chances("nchs", 2011, "male")).all()


def test_the_first_reason_that_fits_counts():
    """In a year without a table, age doesn't matter."""
    table = pd.concat([one_row(year=2011, age=age) for age in (0, 65, 99)])
    left = check.compare_projected_deaths(table, **SOURCES).left_out
    assert left[["reference", "reason", "people"]].to_numpy().tolist() == [
        ["trustees_2026", "age_0", 100.0],
        ["nchs", "no_table_for_year", 300.0],
    ]


def test_the_ages_that_each_reference_covers():
    trustees = check.published_chances("trustees_2026", 2010, "female")
    nchs = check.published_chances("nchs", 2010, "female")
    assert trustees.shape == nchs.shape == (120,)
    assert np.flatnonzero(np.isfinite(trustees)).tolist() == list(
        range(1, 120)
    )
    assert np.flatnonzero(np.isfinite(nchs)).tolist() == list(range(1, 99))
    # Past the last age the published chance at 119 itself holds.
    last = tr2026.death_probability(2010, "female")[119]
    assert trustees[119] == last
    old = pd.concat([one_row(sex="female", age=age) for age in (119, 124)])
    bands = check.compare_projected_deaths(old, **SOURCES).bands
    assert bands["expected"].tolist() == [pytest.approx(200.0 * last)]


def test_every_age_stands_in_its_band():
    edges = [0, 1, 24, 25, 44, 45, 64, 65, 74, 75, 84, 85, 98, 99, 120]
    table = pd.concat(
        [one_row(age=age, people=1.0 + age, deaths=0.5) for age in edges]
    )
    result = check.compare_projected_deaths(table, **SOURCES)
    bands = result.bands.set_index("reference")
    trustees = bands.loc["trustees_2026"]
    assert trustees["first_age"].tolist() == [1, 25, 45, 65, 75, 85, 99]
    assert trustees["last_age"].tolist()[:6] == [24, 44, 64, 74, 84, 98]
    assert trustees["last_age"].isna().tolist() == [False] * 6 + [True]
    counts = [27.0, 71.0, 111.0, 141.0, 161.0, 185.0]
    assert trustees["people"].tolist() == [*counts, 221.0]
    assert bands.loc["nchs", "people"].tolist() == counts
    left = result.left_out[["reference", "reason", "people"]]
    assert left.to_numpy().tolist() == [
        ["trustees_2026", "age_0", 1.0],
        ["nchs", "age_0", 1.0],
        ["nchs", "age_99_or_over", 221.0],
    ]


def test_years_from_2024_are_projected():
    table = pd.concat([one_row(year=year) for year in (2022, 2023, 2024)])
    bands = check.compare_projected_deaths(table, **SOURCES).bands
    trustees = bands[bands["reference"] == "trustees_2026"]
    assert trustees["standing"].tolist() == [
        "realized",
        "realized",
        "projected",
    ]


def test_percent_is_missing_where_nobody_is_expected_to_die():
    nobody = one_row(people=0.0, deaths=0.0)
    result = check.compare_projected_deaths(nobody, **SOURCES)
    assert result.bands["expected"].tolist() == [0.0, 0.0]
    assert result.bands["percent"].isna().all()


def test_a_check_keeps_what_the_caller_says_about_sources():
    result = check.compare_projected_deaths(
        one_row(), deaths_are="expected", chances_from=("trustees_2026",)
    )
    assert result.deaths_are == "expected"
    assert result.chances_from == ("trustees_2026",)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.deaths_are = "drawn"


def test_the_record_is_plain_json_for_the_empty_place():
    ages = [0, 65, 99]
    table = pd.concat([one_row(age=age) for age in ages])
    table = pd.concat([table, one_row(age=30, people=0.0, deaths=0.0)])
    result = check.compare_projected_deaths(table, **SOURCES)
    record = check.as_record(result)
    assert json.loads(json.dumps(record, allow_nan=False)) == record
    assert record["label"] == "Report only: no pass or fail"
    assert record["deaths_are"] == "drawn"
    assert record["chances_from"] == ["nchs", "other"]
    assert len(record["bands"]) == len(result.bands) == 5
    assert len(record["left_out"]) == len(result.left_out) == 3
    # Aged 30: nobody there, so no percent.  Aged 99 and over: no last age.
    assert record["bands"][0]["percent"] is None
    assert record["bands"][2]["last_age"] is None
    disclosure = build_mortality_anchor_disclosure(record)
    assert disclosure["status"] == "computed"
    assert disclosure["comparison"] == record
    assert disclosure["gated"] is False


# --- the two sources of people and deaths -------------------------------


def invented_log(**changes) -> pd.DataFrame:
    cells = {
        "sex": ["female", "male"],
        "band_lower": [70, 70],
        "band_upper": [70, 70],
        "weight": [40.0, 30.0],
        "expected_deaths_applied": [0.5, 0.75],
    }
    return pd.DataFrame(cells | changes)


def test_a_cell_log_gives_a_row_for_each_cell():
    empty = invented_log().iloc[:0]
    log = {2012: invented_log(), 2011: invented_log(), 2013: empty}
    table = check.from_cell_log(log)
    assert table.to_numpy().tolist() == [
        [2011, "female", 70, 40.0, 0.5],
        [2011, "male", 70, 30.0, 0.75],
        [2012, "female", 70, 40.0, 0.5],
        [2012, "male", 70, 30.0, 0.75],
    ]
    assert list(table) == ["year", "sex", "age", "people", "deaths"]


def test_slices_may_have_the_same_person_in_two_years():
    table = check.from_mortality_slices(
        [of_the_living(2011), invented_slice(2010).iloc[::-1]]
    )
    assert table["year"].tolist() == [2010, 2010, 2011, 2011]
    assert table["people"].tolist() == [1000.0, 500.0, 980.0, 490.0]
    assert table["deaths"].tolist() == [20.0, 10.0, 0.0, 0.0]


@pytest.mark.parametrize("dies_again", [True, False])
@pytest.mark.parametrize("later", [2011, 2013])
def test_nobody_dies_twice_or_is_there_after_dying(dies_again, later):
    """Person 149, aged 66, and person 1, aged 65, died in 2010."""
    after = of_the_living(later)
    extra = invented_slice(later).iloc[[149, 1]].assign(death=dies_again)
    after = pd.concat([after, extra])
    for slices in (
        [invented_slice(2010), after],
        [after.iloc[::-1], invented_slice(2010).iloc[::-1]],
    ):
        caught = refusal(check.from_mortality_slices, slices)
        assert caught.reason == "row_after_death"
        assert caught.cell == {"year": later, "sex": "male", "age": 65}
        assert "(2 rows)" in str(caught)


def test_slices_in_which_nobody_dies_pass_whatever_the_row_labels():
    slices = [of_the_living(2010).set_axis([7] * 147), of_the_living(2011)]
    table = check.from_mortality_slices(slices)
    assert table["people"].tolist() == [980.0, 490.0] * 2
    assert table["deaths"].tolist() == [0.0] * 4


def test_a_person_may_come_in_later_and_die_then():
    born_later = invented_slice(2012).assign(person_id=np.arange(150) + 200)
    slices = [invented_slice(2010), of_the_living(2011), born_later]
    table = check.from_mortality_slices(slices)
    assert table.groupby("year")["deaths"].sum().tolist() == [30.0, 0.0, 30.0]


def test_a_death_counts_with_the_weight_of_the_one_who_died():
    frame = (
        invented_slice(2010)
        .iloc[:3]
        .assign(weight=[1.0, 2.0, 6.0], death=[False, True, False])
    )
    table = check.from_mortality_slices([frame])
    assert table[["people", "deaths"]].to_numpy().tolist() == [[9.0, 2.0]]


# --- refusals -----------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"people": np.nan}, "value_unusable"),
        ({"people": -1.0, "deaths": -2.0}, "value_unusable"),
        ({"people": np.inf}, "value_unusable"),
        ({"people": "many"}, "value_unusable"),
        ({"deaths": np.nan}, "value_unusable"),
        ({"deaths": -0.5}, "value_unusable"),
        ({"deaths": np.inf, "people": np.inf}, "value_unusable"),
        ({"deaths": 100.5}, "value_unusable"),
        ({"age": -1}, "value_unusable"),
        ({"age": 65.5}, "value_unusable"),
        ({"age": np.nan}, "value_unusable"),
        ({"sex": "other"}, "value_unusable"),
        ({"sex": None}, "value_unusable"),
        ({"sex": pd.NA}, "value_unusable"),
        ({"year": 2010.5}, "value_unusable"),
        ({"people": "100"}, "value_unusable"),
        ({"people": True, "deaths": 0.0}, "value_unusable"),
        ({"people": np.timedelta64(100, "ns")}, "value_unusable"),
        ({"deaths": "2"}, "value_unusable"),
        ({"deaths": True}, "value_unusable"),
        ({"age": "65"}, "value_unusable"),
        ({"age": True}, "value_unusable"),
        ({"age": 1e19}, "value_unusable"),
        ({"age": Decimal("64.9999999999999999")}, "value_unusable"),
        ({"age": 65 - Fraction(1, 10**20)}, "value_unusable"),
        ({"year": Decimal("2010.0000000000000001")}, "value_unusable"),
        ({"year": "2010"}, "value_unusable"),
        ({"year": 1899}, "year_not_covered"),
        ({"year": 2101}, "year_not_covered"),
    ],
)
def test_a_row_that_cannot_be_used_is_refused(changes, reason):
    # As objects, because pandas would turn a yes among numbers into 1.
    rows = [one_row(age=30), one_row(**changes)]
    table = pd.concat([row.astype(object) for row in rows])
    caught = refusal(check.compare_projected_deaths, table, **SOURCES)
    assert caught.reason == reason
    assert isinstance(caught, ValueError)
    assert set(caught.cell) == {"year", "sex", "age"}
    for name, value in changes.items():
        if name in caught.cell:
            got = caught.cell[name]
            assert (pd.isna(got) and pd.isna(value)) or got == value


def test_everybody_dead_is_not_more_deaths_than_people():
    table = one_row(deaths=100.0)
    bands = check.compare_projected_deaths(table, **SOURCES).bands
    assert bands["deaths"].tolist() == [100.0, 100.0]


@pytest.mark.parametrize("column", ["year", "sex", "age", "people", "deaths"])
def test_a_missing_column_is_refused(column):
    table = one_row().drop(columns=column)
    caught = refusal(check.compare_projected_deaths, table, **SOURCES)
    assert (caught.reason, caught.cell) == ("column_missing", column)


def test_nothing_and_a_repeated_row_are_refused():
    empty = one_row().iloc[:0]
    caught = refusal(check.compare_projected_deaths, empty, **SOURCES)
    assert caught.reason == "nothing_given"
    twice = pd.concat([one_row(), one_row(people=7.0)])
    caught = refusal(check.compare_projected_deaths, twice, **SOURCES)
    assert caught.reason == "row_repeated"
    assert caught.cell == {"year": 2010, "sex": "male", "age": 65}


#: What isn't text, and can't be looked up in a list of names.
NOT_TEXT = [
    *(pd.NA, float("nan"), 3, b"nchs", np.array(["nchs"]), np.array("nchs")),
    np.array(["nchs", "other"]),
]


@pytest.mark.parametrize(
    "changes",
    [
        {"deaths_are": ""},
        {"deaths_are": None},
        {"deaths_are": "counted"},
        {"chances_from": ()},
        {"chances_from": ("nchs", "a colleague")},
        # Almost the name is another name.
        {"chances_from": ("nchs ",)},
        {"deaths_are": "Drawn"},
        {"chances_from": "nchs"},
        {"chances_from": None},
        *({"deaths_are": value} for value in NOT_TEXT),
        *({"chances_from": value} for value in NOT_TEXT),
        *({"chances_from": (value,)} for value in NOT_TEXT),
        *({"chances_from": ["nchs", value]} for value in NOT_TEXT),
    ],
)
def test_an_unnamed_source_is_refused(changes):
    caught = refusal(
        check.compare_projected_deaths, one_row(), **(SOURCES | changes)
    )
    assert caught.reason == "source_not_named"
    assert caught.cell == next(iter(changes))


@pytest.mark.parametrize(
    ("args", "reason"),
    [
        (("hmd", 2010, "male"), "source_not_named"),
        (("nchs", 2010, "men"), "value_unusable"),
        (("nchs", 2010.5, "male"), "value_unusable"),
        (("nchs", 2101, "male"), "year_not_covered"),
        (("trustees_2026", 1899, "male"), "year_not_covered"),
    ],
)
def test_chances_that_nobody_published_are_refused(args, reason):
    assert refusal(check.published_chances, *args).reason == reason


@pytest.mark.parametrize("value", [*NOT_TEXT, None, np.array(["male"])])
def test_a_reference_or_a_sex_that_isnt_text_is_refused(value):
    caught = refusal(check.published_chances, value, 2010, "male")
    assert (caught.reason, caught.cell) == ("source_not_named", "reference")
    caught = refusal(check.published_chances, "nchs", 2010, value)
    assert caught.reason == "value_unusable"
    rows = pd.concat([one_row(age=30), one_row()]).astype(object)
    sexes = np.array(["male", None], dtype=object)
    sexes[1] = value
    caught = refusal(
        check.compare_projected_deaths, rows.assign(sex=sexes), **SOURCES
    )
    assert caught.reason == "value_unusable"
    assert (caught.cell["year"], caught.cell["age"]) == (2010, 65)


class Named(str, Enum):
    """Text that Python prints as something else."""

    NCHS = "nchs"


def test_numpy_text_counts_and_comes_out_as_pythons():
    rows = one_row(sex=np.str_("male")).astype(object)
    result = check.compare_projected_deaths(
        rows,
        deaths_are=np.str_("drawn"),
        chances_from=[np.str_("trustees_2026"), Named.NCHS],
    )
    assert result.chances_from == ("trustees_2026", "nchs")
    names = [result.deaths_are, *result.chances_from, *result.bands["sex"]]
    assert {type(name) for name in names} == {str}
    record = check.as_record(result)
    assert json.loads(json.dumps(record, allow_nan=False)) == record
    plain = check.compare_projected_deaths(one_row(), **SOURCES)
    pd.testing.assert_frame_equal(result.bands, plain.bands)
    chances = check.published_chances(np.str_("nchs"), 2010, np.str_("male"))
    same = check.published_chances("nchs", 2010, "male")
    assert np.array_equal(chances, same, equal_nan=True)


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"band_upper": [70, 79]}, "band_too_wide"),
        ({"band_lower": [70, 60]}, "band_too_wide"),
        ({"band_upper": [70, np.nan]}, "band_too_wide"),
        ({"band_lower": [70, np.nan]}, "value_unusable"),
        ({"sex": ["male", "male"]}, "row_repeated"),
        ({"weight": [40.0, -1.0]}, "value_unusable"),
        ({"expected_deaths_applied": [0.5, np.nan]}, "value_unusable"),
    ],
)
def test_a_cell_log_that_cannot_be_used_is_refused(changes, reason):
    log = {2012: invented_log(**changes)}
    assert refusal(check.from_cell_log, log).reason == reason


def test_an_empty_or_short_cell_log_is_refused():
    assert refusal(check.from_cell_log, {}).reason == "nothing_given"
    empty = {2012: invented_log().iloc[:0]}
    assert refusal(check.from_cell_log, empty).reason == "nothing_given"
    for column in invented_log():
        log = {2012: invented_log().drop(columns=column)}
        caught = refusal(check.from_cell_log, log)
        assert (caught.reason, caught.cell) == ("column_missing", column)


@pytest.mark.parametrize(
    ("column", "value", "reason"),
    [
        ("death", None, "value_unusable"),
        ("death", "yes", "value_unusable"),
        ("death", 1, "value_unusable"),
        ("weight", np.nan, "value_unusable"),
        ("weight", -1.0, "value_unusable"),
        ("weight", np.inf, "value_unusable"),
        ("sex", "M", "value_unusable"),
        ("age", 65.5, "value_unusable"),
        ("age", -1, "value_unusable"),
        ("person_id", None, "value_unusable"),
        ("person_id", 3.0, "value_unusable"),
        ("person_id", True, "value_unusable"),
        ("person_id", "3", "value_unusable"),
        ("person_id", " ", "value_unusable"),
        ("person_id", np.nan, "value_unusable"),
        ("person_id", pd.NA, "value_unusable"),
        ("person_id", np.timedelta64(3, "D"), "value_unusable"),
        ("weight", True, "value_unusable"),
        ("weight", "10", "value_unusable"),
        ("person_id", 4, "row_repeated"),
        ("cal_year", 2101, "year_not_covered"),
    ],
)
def test_a_slice_that_cannot_be_used_is_refused(column, value, reason):
    frame = invented_slice(2010).astype({column: object})
    frame.loc[3, column] = value
    caught = refusal(check.from_mortality_slices, [frame])
    assert caught.reason == reason
    assert "person_id" not in caught.cell


BAD_COLUMNS = [
    ("age", True),
    ("cal_year", True),
    ("weight", True),
    ("weight", False),
    ("person_id", True),
    ("person_id", 3.0),
    ("death", 1),
    ("death", 0.0),
]


@pytest.mark.parametrize(("column", "value"), BAD_COLUMNS)
def test_a_good_slice_beside_a_bad_one_repairs_nothing(column, value):
    """Put together with numbers, a column of yeses would become ones."""
    good = invented_slice(2010)
    bad = pd.DataFrame(
        {
            **{"person_id": [900], "cal_year": 2011, "sex": "male"},
            **{"age": 71, "weight": 10.0, "death": True},
        }
    ).assign(**{column: value})
    assert bad[column].dtype != object
    objects = good.astype(object)
    for slices in ([bad], [good, bad], [bad, good], [objects, bad]):
        caught = refusal(check.from_mortality_slices, slices)
        assert caught.reason == "value_unusable"
        assert column.removeprefix("cal_") in str(caught)
        assert "(1 rows)" in str(caught)


def test_of_several_bad_slices_the_first_is_named():
    slices = [
        invented_slice(year).assign(weight=True) for year in (2012, 2011)
    ]
    for given in (slices, slices[::-1]):
        caught = refusal(
            check.from_mortality_slices, [invented_slice(2010), *given]
        )
        assert caught.reason == "value_unusable"
        assert caught.cell["year"] == given[0]["cal_year"].iloc[0]


@pytest.mark.parametrize("name", ["person_id", "age", "cal_year"])
def test_signed_and_unsigned_whole_numbers_mix(name):
    plain = [invented_slice(2010), of_the_living(2011)]
    expected = check.from_mortality_slices(plain)
    for kinds in (("int64", "uint64"), ("uint64", "int16"), ("Int64", "int8")):
        if name != "age":
            kinds = [kind.replace("int8", "int16") for kind in kinds]
        mixed = [
            frame.astype({name: kind})
            for frame, kind in zip(plain, kinds, strict=True)
        ]
        again = check.from_mortality_slices(mixed)
        pd.testing.assert_frame_equal(again, expected)
    # One person is the same one in every kind of number.
    twice = [plain[0], plain[0].astype({"person_id": "uint64"})]
    caught = refusal(check.from_mortality_slices, twice)
    assert caught.reason == "row_repeated"


@pytest.mark.parametrize(
    "changes",
    [
        {"weight": [True, True], "expected_deaths_applied": 0.0},
        {"expected_deaths_applied": [True, True]},
        {"band_lower": [True, True], "band_upper": [1, 1]},
    ],
)
def test_a_good_log_beside_a_bad_one_repairs_nothing(changes):
    bad = invented_log(**changes)
    for log in (
        {2012: bad},
        {2011: invented_log(), 2012: bad},
        {2012: bad, 2011: invented_log()},
    ):
        caught = refusal(check.from_cell_log, log)
        assert caught.reason == "value_unusable"
        assert caught.cell["year"] == 2012


@pytest.mark.parametrize(
    "year", [True, "2010", 2010.5, None, (2010, 2011), pd.NA]
)
def test_a_log_whose_year_is_no_year_is_refused(year):
    # Two years as one key would go to the two rows, one each.
    for log in (
        {year: invented_log()},
        {2012: invented_log(), year: invented_log()},
    ):
        assert refusal(check.from_cell_log, log).reason == "value_unusable"


def test_an_age_is_whole_before_it_becomes_a_float():
    almost = Decimal("64.9999999999999999")
    assert float(almost) == 65.0
    frame = invented_slice(2010).iloc[:3].astype({"age": object})
    for age in (Decimal(65), Fraction(65), 65.0, np.uint8(65)):
        frame["age"] = pd.Series([age] * 3, dtype=object)
        table = check.from_mortality_slices([frame])
        assert table["age"].tolist() == [65]
    frame["age"] = pd.Series([almost] * 3, dtype=object)
    caught = refusal(check.from_mortality_slices, [frame])
    assert caught.reason == "value_unusable"
    # Both ends of a cell, too.
    log = invented_log().astype(object)
    whole = pd.Series([Decimal(70)] * 2, dtype=object)
    nearly = pd.Series([Decimal("69.9999999999999999")] * 2, dtype=object)
    same = check.from_cell_log({2012: log.assign(band_lower=whole)})
    assert same["age"].tolist() == [70, 70]
    for changes, reason in (
        ({"band_lower": nearly}, "value_unusable"),
        ({"band_upper": nearly}, "band_too_wide"),
        ({"band_lower": nearly, "band_upper": nearly}, "value_unusable"),
    ):
        caught = refusal(check.from_cell_log, {2012: log.assign(**changes)})
        assert caught.reason == reason


@pytest.mark.skipif(
    np.finfo(np.longdouble).eps == np.finfo(float).eps,
    reason="this computer has no wider float",
)
def test_a_wide_float_just_under_a_whole_age_is_refused():
    almost = np.longdouble(65) - np.longdouble(2) ** -57
    assert float(almost) == 65.0
    for age, passes in ((np.longdouble(65), True), (almost, False)):
        frame = invented_slice(2010).iloc[:3]
        frame = frame.assign(age=np.array([age] * 3, dtype=np.longdouble))
        if passes:
            assert len(check.from_mortality_slices([frame])) == 1
        else:
            caught = refusal(check.from_mortality_slices, [frame])
            assert caught.reason == "value_unusable"


def test_the_repeated_person_named_is_the_same_in_any_order():
    """One person of 65 and 66, one of 101 and, in 2011, a woman of 65."""
    rows = [
        *((7, 2010, "male", 65), (7, 2010, "male", 66)),
        *((8, 2010, "male", 101), (8, 2010, "male", 101)),
        *((9, 2011, "male", 65), (9, 2011, "female", 65)),
    ]
    frame = pd.DataFrame(rows, columns=["person_id", "cal_year", "sex", "age"])
    frame = frame.assign(weight=1.0, death=False)
    seen = set()
    for order in itertools.permutations(range(6)):
        mixed = frame.iloc[list(order)]
        slices = [mixed[:2], mixed[2:]]
        caught = refusal(check.from_mortality_slices, slices)
        assert caught.reason == "row_repeated"
        assert caught.cell == {"year": 2011, "sex": "female", "age": 65}
        seen.add(str(caught))
    (message,) = seen
    assert "(6 rows)" in message


def test_the_lowest_age_is_lowest_as_a_number():
    table = pd.concat([one_row(age=age, people=-1.0) for age in (100, 9, 30)])
    caught = refusal(check.compare_projected_deaths, table, **SOURCES)
    assert caught.cell["age"] == 9
    # Then the sex counts, and then the year.
    rows = [one_row(year=year, people=-1.0) for year in (2012, 2011)]
    rows.append(one_row(year=2010, age=66, people=-1.0))
    for given in (rows, rows[::-1]):
        caught = refusal(
            check.compare_projected_deaths, pd.concat(given), **SOURCES
        )
        assert caught.cell == {"year": 2011, "sex": "male", "age": 65}
        # A woman of that age comes before him, in any year.
        woman = one_row(year=2013, sex="female", people=-1.0)
        caught = refusal(
            check.compare_projected_deaths,
            pd.concat([given[0], woman, *given[1:]]),
            **SOURCES,
        )
        assert caught.cell == {"year": 2013, "sex": "female", "age": 65}
    # But an older woman comes after him.
    rows = [one_row(sex="female", age=66, people=-1.0), one_row(people=-1.0)]
    caught = refusal(
        check.compare_projected_deaths, pd.concat(rows), **SOURCES
    )
    assert caught.cell == {"year": 2010, "sex": "male", "age": 65}


def test_empty_short_and_repeated_slices_are_refused():
    assert refusal(check.from_mortality_slices, []).reason == "nothing_given"
    for column in invented_slice(2010):
        short = invented_slice(2010).drop(columns=column)
        caught = refusal(check.from_mortality_slices, [short])
        assert (caught.reason, caught.cell) == ("column_missing", column)
    # Two draws of one year may not be put together.
    twice = [invented_slice(2010), invented_slice(2010)]
    caught = refusal(check.from_mortality_slices, twice)
    assert caught.reason == "row_repeated"


#: What none of the public functions takes for any of its arguments.
NOTHING_USABLE = {
    "None": None,
    "NA": pd.NA,
    "array_of_None": np.array([None]),
    "array_of_a_number": np.array([2010.5]),
    "array_without_a_dimension": np.array(None),
    "list_of_None": [None],
    "list_of_a_number": [2010.5],
    "number": 2010.5,
}


@pytest.mark.parametrize("value", NOTHING_USABLE)
@pytest.mark.parametrize(
    ("name", "says"),
    [
        ("people", "column_missing at year:"),
        ("deaths_are", "source_not_named at deaths_are:"),
        ("chances_from", "source_not_named at chances_from:"),
        ("reference", "source_not_named at reference:"),
        ("year", "value_unusable at .*: year isn't whole"),
        ("sex", "value_unusable at .*: sex must be in"),
        ("cell_log", "value_unusable at cell_log:"),
        # What one can go through is looked at item by item.
        (
            "slices",
            "value_unusable at slices:|column_missing at person_id:",
        ),
        ("check", "value_unusable at check:"),
    ],
)
def test_each_public_argument_refuses_by_name(name, says, value):
    given = NOTHING_USABLE[value]
    call, arguments = {
        **dict.fromkeys(
            ("people", "deaths_are", "chances_from"),
            (check.compare_projected_deaths, {"people": one_row()} | SOURCES),
        ),
        **dict.fromkeys(
            ("reference", "year", "sex"),
            (
                check.published_chances,
                {"reference": "nchs", "year": 2010, "sex": "male"},
            ),
        ),
        "cell_log": (
            check.from_cell_log,
            {"cell_log": {2012: invented_log()}},
        ),
        "slices": (
            check.from_mortality_slices,
            {"slices": [invented_slice(2010)]},
        ),
        "check": (
            check.as_record,
            {"check": check.compare_projected_deaths(one_row(), **SOURCES)},
        ),
    }[name]
    call(**arguments)
    caught = refusal(call, **(arguments | {name: given}))
    assert re.match(says, str(caught))


def test_the_row_labels_of_a_log_say_nothing():
    plain = check.from_cell_log({2012: invented_log()})
    for labels in ([pd.NA, 0], [7, 7], [1, 0]):
        log = invented_log().set_axis(pd.Index(labels, dtype=object))
        pd.testing.assert_frame_equal(check.from_cell_log({2012: log}), plain)


def without_an_age(table):
    del table["tables"]["male"][99]


def with_a_chance_over_1(table):
    table["tables"]["male"][60]["qx"] = 1.5


def of_another_year(table):
    table["vintage_year"] = 2009


def with_an_age_twice(table):
    rows = table["tables"]["male"]
    rows.append(rows[60] | {"qx": 0.5})


def with_a_chance_in_words(table):
    table["tables"]["male"][60]["qx"] = "0.01"


def without_a_sex(table):
    del table["tables"]["male"]


def of_this_year_and_a_fraction(table):
    table["vintage_year"] = 2010.0


def of_this_year_in_words(table):
    table["vintage_year"] = "2010"


@pytest.mark.parametrize(
    "change",
    [
        without_an_age,
        with_a_chance_over_1,
        of_another_year,
        with_an_age_twice,
        with_a_chance_in_words,
        without_a_sex,
        of_this_year_and_a_fraction,
        of_this_year_in_words,
    ],
)
def test_an_nchs_file_that_changed_is_refused(change, tmp_path, monkeypatch):
    table = json.loads(check.NCHS_PATHS[2010].read_text(encoding="utf-8"))
    change(table)
    caught = refused_file(json.dumps(table), tmp_path, monkeypatch)
    assert caught.reason == "table_changed"
    assert caught.cell == ("nchs.json", "male")


def refused_file(text, tmp_path, monkeypatch) -> check.DeathCheckRefused:
    """The refusal of men's chances from a file of 2010 with this text."""
    path = tmp_path / "nchs.json"
    path.write_text(text, encoding="utf-8")
    monkeypatch.setitem(check.NCHS_PATHS, 2010, path)
    check._nchs_exact_age.cache_clear()
    try:
        return refusal(check.published_chances, "nchs", 2010, "male")
    finally:
        check._nchs_exact_age.cache_clear()


@pytest.mark.parametrize("last_first", [False, True])
@pytest.mark.parametrize(
    ("age", "written"),
    [
        (65, "64.9999999999999999"),
        (65, "65.0"),
        (65, '"65"'),
        (65, "null"),
        (65, "[65]"),
        (1, "true"),
        (1, "1.0"),
        # An age that the report itself doesn't look up.
        (0, "false"),
    ],
)
def test_an_nchs_age_is_a_whole_number_as_json_writes_it(
    age, written, last_first, tmp_path, monkeypatch
):
    """Python finds 65.0 under 65 and ``True`` under 1."""
    table = json.loads(check.NCHS_PATHS[2010].read_text(encoding="utf-8"))
    rows = table["tables"]["male"]
    assert {type(row["age"]) for row in rows} == {int}
    if last_first:
        rows.reverse()
    place = [row["age"] for row in rows].index(age)
    rows[place]["age"] = "HERE"
    text = json.dumps(table).replace('"HERE"', written)
    caught = refused_file(text, tmp_path, monkeypatch)
    assert caught.reason == "table_changed"
    assert caught.cell == ("nchs.json", "male", place)


def test_a_refusal_counts_rows_whatever_their_order():
    bad = [one_row(age=age, people=-7.25) for age in (30, 65, 70)]
    seen = set()
    for order in ((0, 1, 2), (2, 1, 0), (1, 2, 0)):
        table = pd.concat([one_row(age=20), *(bad[i] for i in order)])
        caught = refusal(check.compare_projected_deaths, table, **SOURCES)
        assert caught.cell == {"year": 2010, "sex": "male", "age": 30}
        seen.add(str(caught))
    (message,) = seen
    assert "(3 rows)" in message
    assert "7.25" not in message


def test_a_person_is_refused_without_the_number():
    frame = invented_slice(2010).assign(person_id=np.arange(150) + 987_000)
    twice = pd.concat([frame, frame.iloc[:2]])
    caught = refusal(check.from_mortality_slices, [twice])
    assert caught.reason == "row_repeated"
    assert "(4 rows)" in str(caught)
    assert "987" not in str(caught)


def test_two_columns_of_one_name_are_refused():
    table = one_row()
    table.insert(0, "people", 5.0, allow_duplicates=True)
    caught = refusal(check.compare_projected_deaths, table, **SOURCES)
    assert caught.reason == "column_repeated"


def test_sources_of_people_that_are_no_collection_are_refused():
    for call, value in (
        (check.from_cell_log, None),
        (check.from_cell_log, [invented_log()]),
        (check.from_mortality_slices, None),
        (check.from_mortality_slices, invented_slice(2010)),
    ):
        assert refusal(call, value).reason == "value_unusable"


def test_the_order_of_people_changes_no_last_digit():
    rng = np.random.default_rng(20261225)
    frame = pd.DataFrame(
        {
            "person_id": np.arange(3_000),
            "cal_year": rng.choice([2010, 2011], 3_000),
            "sex": rng.choice(SEXES, 3_000),
            "age": rng.integers(60, 64, 3_000),
            "weight": rng.lognormal(0, 3, 3_000),
            "death": rng.random(3_000) < 0.3,
        }
    )
    given = frame.copy(deep=True)
    first = check.from_mortality_slices([frame])
    pd.testing.assert_frame_equal(frame, given)
    for _ in range(5):
        mixed = frame.iloc[rng.permutation(len(frame))]
        again = check.from_mortality_slices([mixed[::2], mixed[1::2]])
        pd.testing.assert_frame_equal(again, first, check_exact=True)
        table = first.iloc[rng.permutation(len(first))]
        for name in ("bands", "left_out"):
            pd.testing.assert_frame_equal(
                *(
                    getattr(
                        check.compare_projected_deaths(rows, **SOURCES), name
                    )
                    for rows in (table, first)
                ),
                check_exact=True,
            )


def test_every_kind_of_number_counts_the_same():
    plain = check.compare_projected_deaths(one_row(), **SOURCES).bands
    for kind in (int, np.int16, np.uint8, np.float32, Decimal):
        row = one_row().astype(object)
        for name in ("people", "deaths"):
            row[name] = pd.Series([kind(int(row[name][0]))], dtype=object)
        bands = check.compare_projected_deaths(row, **SOURCES).bands
        pd.testing.assert_frame_equal(bands, plain)


# --- properties ---------------------------------------------------------


def test_bands_and_left_out_add_up_to_everybody():
    rng = np.random.default_rng(20261224)
    for _ in range(200):
        table = invented_table(rng)
        result = check.compare_projected_deaths(table, **SOURCES)
        for reference in REFERENCES:
            for column in ("people", "deaths"):
                parts = [
                    part.loc[part["reference"] == reference, column].sum()
                    for part in (result.bands, result.left_out)
                ]
                assert sum(parts) == pytest.approx(
                    table[column].sum(), rel=1e-12
                )


def test_deaths_at_a_multiple_of_the_chance_give_that_percent():
    rng = np.random.default_rng(20261224)
    seen = 0
    for reference in REFERENCES:
        chances = {
            (year, sex): check.published_chances(reference, year, sex)
            for year in YEARS
            for sex in SEXES
        }
        for _ in range(200):
            table = invented_table(rng)
            chance = [
                chances[row.year, row.sex][min(row.age, 119)]
                for row in table.itertuples()
            ]
            more = rng.uniform(-0.5, 0.0)
            deaths = (1.0 + more) * table["people"] * chance
            table["deaths"] = deaths.fillna(0.0)
            bands = check.compare_projected_deaths(table, **SOURCES).bands
            bands = bands[bands["reference"] == reference]
            seen += len(bands)
            assert bands["percent"].to_numpy() == pytest.approx(
                100.0 * more, abs=1e-9
            )
    assert seen > 2_000


# --- against the publishers' own person-years ---------------------------


@pytest.mark.parametrize("sex", SEXES)
def test_trustees_chances_are_those_of_the_printed_person_years(sex):
    name = f"PerLifeTables_{sex[0].upper()}_Hist_TR2026.csv.gz"
    path = EXTERNAL / "tr2026" / "sources" / name
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream.read().splitlines()[4:])
        lived = {
            (int(row["Year"]), int(row["x"])): float(row["L(x)"])
            for row in rows
            if row["Year"] in ("2010", "2023")
        }
    for year in (2010, 2023):
        chances = check.published_chances("trustees_2026", year, sex)
        for age in range(1, 90):
            printed = 1.0 - lived[year, age + 1] / lived[year, age]
            assert chances[age] == pytest.approx(printed, abs=5e-5)


@pytest.mark.parametrize("sex", SEXES)
@pytest.mark.parametrize("year", [2010, 2023])
def test_nchs_chances_are_those_of_its_own_person_years(year, sex):
    path = EXTERNAL / f"nchs_life_tables_{year}.json"
    rows = json.loads(path.read_text(encoding="utf-8"))["tables"][sex]
    lived = {row["age"]: row["Lx"] for row in rows}
    chances = check.published_chances("nchs", year, sex)
    for age in range(1, 99):
        printed = 1.0 - lived[age + 1] / lived[age]
        assert math.isclose(chances[age], printed, abs_tol=1e-6)
