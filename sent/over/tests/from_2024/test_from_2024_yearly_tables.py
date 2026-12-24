"""The yearly tables, and the chance of death built from a life table.

Figures are compared with the captured files by reading them here, without
``populace_dynamics.data.tr2026``.
"""

from __future__ import annotations

import copy
import csv
import gzip
import json
import pickle
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from populace_dynamics.data.life_table import period_life_table
from populace_dynamics.from_2024.yearly_tables import (
    LAST_AGE,
    MissingFigureError,
    YearlyTables,
    chance_of_death,
)

DATA = Path(__file__).resolve().parents[2] / "data" / "external" / "tr2026"
CODES = {"female": "F", "male": "M"}
#: Social Security's announced maximums to 2026, and the loader's habit of
#: holding more years than these tables use.
PARAMETERS = SimpleNamespace(
    wage_base={2023: 160_200.0, 2024: 168_600.0, 2025: 176_100.0}
    | {2026: 184_500.0},
    pe_us_revision="abc1234",
)


@pytest.fixture(scope="module")
def published() -> YearlyTables:
    return YearlyTables.published(PARAMETERS)


def printed_life_table(sex: str, year: int) -> dict[str, np.ndarray]:
    """The published period life table's whole-number columns."""
    name = f"PerLifeTables_{CODES[sex]}_Alt2_TR2026.csv.gz"
    with gzip.open(DATA / "sources" / name, "rt") as file:
        rows = [row for row in csv.reader(file) if row[0] == str(year)]
    assert [int(row[1]) for row in rows] == list(range(LAST_AGE + 1))
    columns = np.array([[float(x) for x in row[2:6]] for row in rows]).T
    return dict(zip(("q", "l", "d", "L"), columns, strict=True))


def invented(**changes: object) -> YearlyTables:
    """Tables for 2025 to 2027 in which every figure is there."""
    q = np.linspace(0.001, 0.9, LAST_AGE + 1)
    figures = {
        "wage_index": {2025: 100.0, 2026: 110.0, 2027: 120.0},
        "taxable_maximum": {2025: 200.0, 2026: 210.0, 2027: 220.0},
        "increase": {2024: 1.0, 2025: 2.0, 2026: 3.0},
        "death_probability": {
            (year, sex): q for year in (2025, 2026, 2027) for sex in CODES
        },
    }
    return YearlyTables.invented(**(figures | changes))


# --- the published figures ----------------------------------------------


def captured(table: str, column: str) -> dict[int, float]:
    raw = json.loads((DATA / "tr2026_parameters.json").read_text())["tables"]
    assert raw[table]["columns"][2] == column
    return {row[0]: row[2] for row in raw[table]["rows"]}


def test_figures_before_the_notice_are_the_captured_cells(published):
    increase = captured("V.C1", "cola_percent")
    for year in (2023, 2024, 2025):
        assert published.increase(year) == increase[year]
    assert published.wage_index(2024) == captured("VI.G1", "awi")[2024]
    # The same cells, typed from the report's tables.
    assert published.wage_index(2024) == 69_846.57
    assert [published.increase(y) for y in (2024, 2025)] == [2.5, 2.8]


def test_announced_figures_replace_the_projected_ones(published):
    """The report has 72,025.07 for 2025 and 2.7 percent for 2026.

    The wage index then grows as the report's own does: by hand,
    72,800.33 * 78,286.92 / 72,025.07 = 79,129.58 in 2027.
    """
    index = captured("VI.G1", "awi")
    assert published.wage_index(2025) == 72_800.33
    for year in (2026, 2027):
        assert published.wage_index(year) == pytest.approx(
            72_800.33 * index[year] / index[2025], rel=1e-12
        )
    assert published.wage_index(2027) == pytest.approx(79_129.58, abs=0.005)
    assert published.increase(2026) == 3.6
    assert published.taxable_maximum(2026) == 184_500.0
    assert published.taxable_maximum(2027) == 192_300.0


def test_the_maximums_follow_from_the_wage_index(published):
    """The rule of section 230(b) of the Social Security Act.

    60,600 dollars times the wage index of two years before over that of
    1992, to the nearest 300.
    """
    index = captured("VI.G1", "awi") | {2025: published.wage_index(2025)}
    for year in (2024, 2025, 2026, 2027):
        base = 60_600 * index[year - 2] / index[1992]
        assert published.taxable_maximum(year) == 300 * round(base / 300)


@pytest.mark.parametrize("sex", ["female", "male"])
@pytest.mark.parametrize("year", [2024, 2025, 2026, 2027])
def test_death_probabilities_are_the_captured_cells(published, year, sex):
    name = f"DeathProbsE_{CODES[sex]}_Alt2_TR2026.csv"
    with open(DATA / "sources" / name) as file:
        rows = [row for row in csv.reader(file) if row and row[0] == str(year)]
    assert len(rows) == 1
    table = published.death_tables[year, sex]
    assert list(table.probability) == [float(x) for x in rows[0][1:]]


def test_every_figure_has_a_source_and_a_standing(published):
    standing = {
        name: {year: cell.standing for year, cell in cells.items()}
        for name, cells in (
            ("index", published.wage_indexes),
            ("maximum", published.taxable_maximums),
            ("increase", published.increases),
        )
    }
    assert standing == {
        "index": {
            2024: "actual",
            2025: "announced",
            2026: "projected",
            2027: "projected",
        },
        "maximum": {
            2024: "actual",
            2025: "actual",
            2026: "actual",
            2027: "announced",
        },
        "increase": {
            2023: "actual",
            2024: "actual",
            2025: "actual",
            2026: "announced",
        },
    }
    assert {t.standing for t in published.death_tables.values()} == {
        "projected"
    }
    assert "VI.G1" in published.wage_indexes[2026].place
    assert "2026" in published.wage_indexes[2026].place
    assert "V.C1" in published.increases[2025].place
    for cell in (
        published.wage_indexes[2025],
        published.wage_indexes[2026],
        published.increases[2026],
        published.taxable_maximums[2027],
    ):
        assert "91 FR 6738" in cell.place
    assert "abc1234" in published.taxable_maximums[2026].place
    place = published.death_tables[2026, "male"].place
    assert "DeathProbsE_M_Alt2_TR2026.csv" in place and "2026" in place


# --- what is missing ----------------------------------------------------


def test_published_tables_have_every_figure_to_2027(published):
    published.require(range(2024, 2028))
    with pytest.raises(MissingFigureError, match="wage index.*2028"):
        published.require([2028])
    with pytest.raises(MissingFigureError, match="taxable maximum.*2028"):
        published.taxable_maximum(2028)


@pytest.mark.parametrize(
    ("year", "amount"),
    [(2024, 1.0), (2025, 1.0), (2026, 1.0), (2027, 190_200.0)],
)
def test_a_maximum_nobody_announced_is_refused(year, amount):
    """A forecast for 2027, too: 190,200 follows from the report's index."""
    odd = SimpleNamespace(
        wage_base=PARAMETERS.wage_base | {year: amount},
        pe_us_revision="abc1234",
    )
    with pytest.raises(ValueError, match=f"{year}.*announced"):
        YearlyTables.published(odd)


def test_the_maximum_of_2027_is_the_notices_listed_or_not(published):
    listed = SimpleNamespace(
        wage_base=PARAMETERS.wage_base | {2027: 192_300.0},
        pe_us_revision="abc1234",
    )
    tables = YearlyTables.published(listed)
    assert tables.taxable_maximums == published.taxable_maximums


def test_a_maximum_that_the_parameters_lack_is_missing():
    short = SimpleNamespace(
        wage_base={2024: 168_600.0, 2026: 184_500.0}, pe_us_revision="abc1234"
    )
    tables = YearlyTables.published(short)
    assert tables.taxable_maximum(2026) == 184_500
    assert tables.taxable_maximum(2027) == 192_300
    with pytest.raises(MissingFigureError, match="taxable maximum.*2025"):
        tables.require(range(2024, 2028))


def test_a_year_needs_the_increase_of_the_december_before():
    invented().require([2025, 2026, 2027])
    assert invented().increase(2026) == 3.0
    with pytest.raises(MissingFigureError, match="December 2027"):
        invented().increase(2027)
    short = invented(increase={2025: 2.0, 2026: 3.0})
    with pytest.raises(MissingFigureError, match="December 2024"):
        short.require([2025, 2026])


def test_a_missing_year_sex_or_age_is_named():
    q = np.linspace(0.001, 0.9, LAST_AGE + 1)
    one_sex = invented(death_probability={(2025, "female"): q})
    assert one_sex.death_rate(2025, 40, "female") > 0
    with pytest.raises(MissingFigureError, match="2025, male"):
        one_sex.death_rate(2025, 40, "male")
    with pytest.raises(MissingFigureError, match="2026, female"):
        one_sex.death_rate(2026, 40, "female")
    with pytest.raises(MissingFigureError, match="2025, male"):
        one_sex.require([2025])
    gap = q.copy()
    gap[57] = np.nan
    for broken in (gap, q[:57]):
        tables = invented(
            death_probability={(2025, "female"): q, (2025, "male"): broken}
        )
        with pytest.raises(MissingFigureError, match="male, age 57"):
            tables.require([2025])
        with pytest.raises(MissingFigureError, match="male, age 57"):
            tables.death_rate(2025, 20, "male")
    with pytest.raises(MissingFigureError, match="age -1"):
        invented().death_rate(2025, -1, "male")
    with pytest.raises(MissingFigureError, match="other"):
        invented().death_rate(2025, 40, "other")


def test_an_empty_or_misspelled_request_is_refused():
    with pytest.raises(ValueError, match="year"):
        invented().require([])
    with pytest.raises(ValueError, match="series"):
        invented().require([2025], only=())
    with pytest.raises(ValueError, match="deaths"):
        invented().require([2025], only=("deaths",))
    with pytest.raises(TypeError):
        invented().death_rate(2025, 40.5, "male")


# --- the chance of death ------------------------------------------------


@pytest.mark.parametrize("sex", ["female", "male"])
@pytest.mark.parametrize("year", [2025, 2026, 2027])
def test_chance_agrees_with_the_printed_person_years(published, year, sex):
    """``L`` is printed in whole persons, so its ratio is off by 1/L."""
    lived = printed_life_table(sex, year)["L"]
    ages = np.arange(100)
    chance = [published.death_rate(year, int(age), sex) for age in ages]
    printed = 1 - lived[1:101] / lived[:100]
    assert (np.abs(chance - printed) <= 1.01 / lived[:100]).all()


def test_the_age_worked_by_hand(published):
    """A man of 60 at the end of 2024, with the table of 2025."""
    q60, q61 = 0.010771, 0.011789
    by_hand = 1 - (1 - q60) * (1 - q61 / 2) / (1 - q60 / 2)
    assert round(by_hand, 6) == 0.011277
    assert published.death_rate(2025, 60, "male") == pytest.approx(by_hand)


@pytest.mark.parametrize("sex", ["female", "male"])
@pytest.mark.parametrize("year", [2025, 2026, 2027])
def test_a_stationary_population_loses_the_tables_deaths(published, year, sex):
    """With ``L`` people at each age, ``L[0]`` die and age 1 takes over.

    100,000 are born each year and 100,000 die: ``L[0]`` of those alive at
    the start of the year, and the rest among the newborn. The probability
    at exact age, for people who are half a year older, loses too few.
    """
    table = published.death_tables[year, sex]
    life = period_life_table(table.probability, f0=table.f0)
    ages = np.arange(LAST_AGE + 1)
    chance = published.death_rates(year, ages, np.repeat(sex, len(ages)))
    assert (life.Lx * chance).sum() == pytest.approx(life.Lx[0], rel=1e-12)
    np.testing.assert_allclose(
        life.Lx[:118] * (1 - chance[:118]), life.Lx[1:119], rtol=1e-12
    )
    exact_age = (life.Lx * np.array(table.probability)).sum()
    assert exact_age < 0.97 * life.Lx[0]


def test_the_last_ages_share_the_last_probability(published):
    q = np.array(published.death_tables[2025, "male"].probability)
    chance = [published.death_rate(2025, age, "male") for age in (118, 119)]
    # 118 needs the person-years of the one year of age 119, not of 119 and
    # every later age.
    assert chance[0] == pytest.approx(
        1 - (1 - q[118]) * (1 - q[119] / 2) / (1 - q[118] / 2)
    )
    assert chance[1] == pytest.approx(q[119])
    for age in (120, 121, 135):
        assert published.death_rate(2025, age, "male") == chance[1]


def test_infants_alive_in_december_have_passed_the_worst(published):
    table = published.death_tables[2025, "male"]
    chance = published.death_rate(2025, 0, "male")
    q0, q1 = table.probability[:2]
    assert chance == pytest.approx(
        1 - (1 - q0) * (1 - q1 / 2) / (1 - table.f0 * q0)
    )
    assert q1 < chance < q0 / 5


def test_chances_of_zero_and_one():
    ages = np.arange(LAST_AGE + 5)
    assert not chance_of_death(np.zeros(120), f0=0.5).any()
    assert (chance_of_death(np.ones(120), f0=0.5) == 1).all()
    for value in (0.0, 1.0):
        tables = invented(
            death_probability={
                (2025, sex): np.full(120, value) for sex in CODES
            }
        )
        rates = tables.death_rates(2025, ages, np.repeat("male", len(ages)))
        assert (rates == value).all()


def test_an_age_the_table_lets_nobody_reach_has_chance_one():
    q = np.full(120, 0.1)
    q[80] = 1.0
    chance = chance_of_death(q, f0=0.5)
    assert (chance[80:] == 1).all() and (chance[1:79] < 0.11).all()


@settings(max_examples=200, deadline=None)
@given(
    q=st.lists(st.floats(0, 1), min_size=2, max_size=120),
    f0=st.floats(0, 1),
)
def test_chance_is_a_probability_between_its_two_ages(q, f0):
    """The chance lies between the probabilities at the two exact ages."""
    q = np.array(q)
    chance = chance_of_death(q, f0=f0)
    assert chance.shape == q.shape
    assert ((chance >= 0) & (chance <= 1)).all()
    reached = np.cumprod(np.append(1.0, 1 - q[:-1])) > 1e-9
    held = np.append(q, q[-1])
    low, high = (f(held[:-1], held[1:]) for f in (np.minimum, np.maximum))
    inside = (chance >= low - 1e-9) & (chance <= high + 1e-9)
    assert (inside | ~reached)[1:].all()


# --- one table a year ---------------------------------------------------


def test_a_change_of_2026_leaves_2025_alone(published):
    ages = np.arange(LAST_AGE + 1)
    sexes = np.repeat("male", len(ages))
    old = published.death_tables[2026, "male"]
    doubled = replace(
        old, probability=np.minimum(np.array(old.probability) * 2, 1)
    )
    changed = replace(
        published,
        death_tables=published.death_tables | {(2026, "male"): doubled},
    )
    for year, same in ((2025, True), (2026, False), (2027, True)):
        before = published.death_rates(year, ages, sexes)
        after = changed.death_rates(year, ages, sexes)
        assert np.array_equal(before, after) is same
    np.testing.assert_array_equal(
        published.death_rates(2026, ages, np.repeat("female", len(ages))),
        changed.death_rates(2026, ages, np.repeat("female", len(ages))),
    )


def test_men_and_women_have_their_own_table(published):
    both = published.death_rates(
        2025, np.array([60, 60, 61]), np.array(["male", "female", "male"])
    )
    assert both[0] > both[1] and both[2] > both[0]
    assert both[1] == published.death_rate(2025, 60, "female")


def test_the_object_is_frozen(published):
    with pytest.raises(FrozenInstanceError):
        published.wage_indexes = {}
    with pytest.raises(TypeError):
        published.taxable_maximums[2027] = published.taxable_maximums[2026]
    with pytest.raises(ValueError, match="read-only"):
        published.death_tables[2025, "male"].chance[0] = 0.0
    with pytest.raises(ValueError, match="WRITEABLE"):
        published.death_tables[2025, "male"].chance.setflags(write=True)
    given_by_caller = {2025: 100.0}
    tables = invented(wage_index=given_by_caller)
    given_by_caller[2026] = 1.0
    with pytest.raises(MissingFigureError):
        tables.wage_index(2026)


@pytest.mark.parametrize(
    "duplicate",
    [
        copy.copy,
        copy.deepcopy,
        lambda tables: pickle.loads(pickle.dumps(tables)),
    ],
    ids=["copy", "deepcopy", "pickle"],
)
def test_copies_have_the_same_figures_and_are_frozen_too(published, duplicate):
    """Draws that run in several processes each get a copy."""
    ages = np.arange(LAST_AGE + 1)
    before = published.death_rates(2025, ages, np.repeat("male", len(ages)))
    twin = duplicate(published)
    assert twin.wage_indexes == published.wage_indexes
    assert twin.taxable_maximums == published.taxable_maximums
    assert twin.increases == published.increases
    assert twin.death_tables.keys() == published.death_tables.keys()
    for key, table in published.death_tables.items():
        other = twin.death_tables[key]
        assert (other.probability, other.f0) == (table.probability, table.f0)
        assert (other.source, other.place) == (table.source, table.place)
        assert other.standing == table.standing
    after = twin.death_rates(2025, ages, np.repeat("male", len(ages)))
    np.testing.assert_array_equal(before, after)
    with pytest.raises(TypeError):
        twin.increases[2030] = twin.increases[2025]
    with pytest.raises(ValueError, match="WRITEABLE"):
        twin.death_tables[2025, "male"].chance.setflags(write=True)


@pytest.mark.parametrize(
    "changes",
    [
        {"wage_index": {2025: -1.0}},
        {"taxable_maximum": {2025: float("nan")}},
        {"increase": {2025: float("inf")}},
        {"death_probability": {(2025, "male"): [0.5, 1.2]}},
        {"death_probability": {(2025, "male"): np.zeros(121)}},
        {"death_probability": {(2025, "males"): np.zeros(120)}},
        {"f0": 1.5},
    ],
)
def test_impossible_figures_are_refused(changes):
    with pytest.raises(ValueError):
        invented(**changes)


def test_invented_figures_say_so():
    tables = invented()
    cells = (
        *tables.wage_indexes.values(),
        *tables.taxable_maximums.values(),
        *tables.increases.values(),
        *tables.death_tables.values(),
    )
    assert {cell.standing for cell in cells} == {"invented"}
