"""Tests of the survey cells, on invented people only."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.history_attachment.survey_cells import (
    Cells,
    Rows,
    age_band,
    birth_years,
    drop_people,
    usable_rows,
)

NAN = math.nan
INF = math.inf
INDEX = {1996: 100.0, 1997: 130.0, 1998: 131.0, 1999: 140.0, 2005: 200.0}


def demographic(*rows):
    return pd.DataFrame(rows, columns=["person_id", "period", "age"])


def earnings(*rows):
    return pd.DataFrame(
        rows, columns=["person_id", "period", "earnings", "weight"]
    )


def deaths(**codes):
    return pd.DataFrame(
        {
            "person_id": [int(name[1:]) for name in codes],
            "sex_code": list(codes.values()),
        }
    )


def births(**years):
    return pd.Series({int(name[1:]): year for name, year in years.items()})


def made_rows(*rows):
    """Rows from (person, year, age, sex, amount, weight)."""
    columns = zip(*rows, strict=True)
    kinds = ["int64"] * 4 + ["float64"] * 2
    return Rows(
        *(np.array(c, dtype=k) for c, k in zip(columns, kinds, strict=True))
    )


def test_age_bands():
    found = [age_band(age) for age in range(16, 31)]
    assert found == [0] * 4 + [1] * 5 + [2] * 5 + [3]
    assert age_band(np.int64(64)) == 9
    assert age_band(65) == 10
    # No top band: 100 to 104 is still a band of its own.
    assert [age_band(a) for a in (99, 100, 104, 105)] == [16, 17, 17, 18]


@pytest.mark.parametrize("age", [15, 0, -1, 16.0, True, None])
def test_no_band_for_other_ages(age):
    with pytest.raises(ValueError):
        age_band(age)


def test_birth_year_comes_from_the_latest_usable_age():
    table = demographic(
        # Person 2's latest row has no usable age, so 1990 decides.
        (2, 2001, 999),
        (2, 1980, 31),
        (2, 1990, 40),
        # Person 1's ages disagree over time; the latest one decides.
        (1, 1970, 20),
        (1, 1999, 50),
        # Ages 1 and 120 are usable, 0 and 121 are not.
        (3, 1990, 1),
        (3, 1991, 0),
        (4, 1990, 120),
        (4, 1991, 121),
        # Nobody's age: person 5.
        (5, 1990, 0),
        (5, 1991, 999),
        # Person 6 has two ages in the deciding period.
        (6, 1995, 30),
        (6, 1995, 31),
        (6, 1990, 25),
        # Person 7 has two in an earlier period only.
        (7, 1990, 25),
        (7, 1990, 26),
        (7, 1995, 30),
        # Person 8 has the same age twice.
        (8, 1995, 30),
        (8, 1995, 30),
    )
    found, counts = birth_years(table)
    assert found.to_dict() == {
        1: 1949,
        2: 1950,
        3: 1989,
        4: 1870,
        7: 1965,
        8: 1965,
    }
    assert found.index.is_monotonic_increasing
    assert found.dtype == np.int64
    assert counts == {"no usable age": 1, "different ages": 1}


def test_a_missing_age_is_not_usable():
    found, counts = birth_years(
        demographic((1, 1990, 40.0), (1, 1991, NAN), (2, 1990, NAN))
    )
    assert found.to_dict() == {1: 1950}
    assert counts == {"no usable age": 1, "different ages": 0}


def test_an_unusable_age_beside_a_usable_one_is_an_error():
    table = demographic((1, 1990, 40), (1, 1990, 999))
    with pytest.raises(ValueError, match="one row for a person and period"):
        birth_years(table)
    # Two different usable ages already leave the person out.
    table = demographic((1, 1990, 40), (1, 1990, 41), (1, 1990, 999))
    found, counts = birth_years(table)
    assert found.empty
    assert counts == {"no usable age": 0, "different ages": 1}


def test_birth_years_refuse_a_broken_table():
    with pytest.raises(ValueError, match="age"):
        birth_years(demographic((1, 1990, 40.5)))
    with pytest.raises(ValueError, match="period"):
        birth_years(demographic((1, 1990.0, 40)))
    with pytest.raises(ValueError, match="person_id"):
        birth_years(demographic((1, 1990, 40)).drop(columns="person_id"))


def test_usable_rows_sort_and_attach():
    rows, counts = usable_rows(
        # The reader's own age and any other column are not used.
        earnings(
            (9, 1991, 500.0, 2.0),
            (3, 1992, -40.0, 1.5),
            (9, 1990, 0.0, 2.5),
            (3, 1985, 70.0, 1.0),
        ).assign(age=77, role="head"),
        births(p9=1950, p3=1970),
        deaths(p3=2, p9=1, p5=1),
    )
    assert rows.person.tolist() == [3, 3, 9, 9]
    assert rows.year.tolist() == [1985, 1992, 1990, 1991]
    assert rows.age.tolist() == [15, 22, 40, 41]
    assert rows.sex.tolist() == [2, 2, 1, 1]
    assert rows.amount.tolist() == [70.0, 0.0, 0.0, 500.0]
    assert rows.weight.tolist() == [1.0, 1.5, 2.5, 2.0]
    assert set(counts.values()) == {0}


def test_every_reason_to_leave_has_its_count():
    table = earnings(
        (1, 1990, 10.0, 1.0),  # stays
        (1, 1991, NAN, 1.0),  # amount
        (1, 1992, INF, 1.0),  # amount
        (1, 1993, -INF, 1.0),  # amount
        (1, 1994, 10.0, 0.0),  # weight
        (1, 1995, 10.0, -1.0),  # weight
        (1, 1996, 10.0, NAN),  # weight
        (1, 1997, 10.0, INF),  # weight
        (2, 1990, 10.0, 1.0),  # no birth year
        (3, 1990, 10.0, 1.0),  # sex 9
        (4, 1990, 10.0, 1.0),  # not in the sex table
        (5, 1990, NAN, 0.0),  # amount and weight
    )
    rows, counts = usable_rows(
        table,
        births(p1=1950, p3=1950, p4=1950, p5=1950),
        deaths(p1=1, p2=2, p3=9, p5=1),
    )
    assert rows.person.tolist() == [1]
    assert rows.year.tolist() == [1990]
    assert counts == {
        "no finite amount": 4,
        "no finite positive weight": 5,
        "no birth year": 1,
        "no sex": 2,
        "more than one row for the year": 0,
        "rows that left": 11,
    }


@pytest.mark.parametrize(
    "second",
    [
        (1, 1990, 10.0, 1.0),  # the same row again
        (1, 1990, 20.0, 1.0),
        (1, 1990, NAN, 1.0),  # it would leave for another reason too
        (1, 1990, 10.0, 0.0),
    ],
)
def test_a_person_with_two_rows_for_a_year_enters_with_neither(second):
    table = earnings(
        (1, 1990, 10.0, 1.0),
        (1, 1991, 11.0, 1.0),
        (2, 1990, 12.0, 1.0),
        second,
    )
    rows, counts = usable_rows(
        table, births(p1=1950, p2=1950), deaths(p1=1, p2=1)
    )
    assert list(zip(rows.person, rows.year, strict=True)) == [
        (1, 1991),
        (2, 1990),
    ]
    assert counts["more than one row for the year"] == 2
    assert counts["rows that left"] == 2


def test_usable_rows_of_an_empty_table():
    table = earnings((1, 1990, 1.0, 1.0)).iloc[:0]
    rows, counts = usable_rows(table, births(p1=1950), deaths(p1=1))
    assert rows.person.size == 0
    assert counts["rows that left"] == 0


def test_usable_rows_refuse_broken_tables():
    table = earnings((1, 1990, 1.0, 1.0))
    born, sexes = births(p1=1950), deaths(p1=1)
    twice = pd.concat([sexes, sexes])
    with pytest.raises(ValueError, match="more than one row"):
        usable_rows(table, born, twice)
    with pytest.raises(ValueError, match="more than one birth year"):
        usable_rows(table, pd.concat([born, born]), sexes)
    with pytest.raises(ValueError, match="birth years"):
        usable_rows(table, born.astype(float), sexes)
    with pytest.raises(ValueError, match="weight"):
        usable_rows(table.drop(columns="weight"), born, sexes)
    with pytest.raises(ValueError, match="earnings"):
        usable_rows(table.assign(earnings="1"), born, sexes)
    with pytest.raises(ValueError, match="person_id"):
        usable_rows(table.assign(person_id=1.0), born, sexes)


def test_drop_people_takes_every_row_of_a_person():
    rows = made_rows(
        (1, 1990, 30, 1, 5.0, 1.0),
        (1, 1991, 31, 1, 6.0, 1.0),
        (2, 1990, 30, 2, 7.0, 1.0),
        (3, 1980, 20, 1, 8.0, 2.0),
    )
    left = drop_people(rows, [3, 1, 99])
    assert left.person.tolist() == [2]
    assert left.amount.tolist() == [7.0]
    assert drop_people(rows, frozenset({2})).person.tolist() == [1, 1, 3]
    assert drop_people(rows, np.array([2])).person.tolist() == [1, 1, 3]
    assert drop_people(rows, []).person.tolist() == [1, 1, 2, 3]
    assert rows.person.size == 4
    for bad in ([1.0], [True], ["1"], "1"):
        with pytest.raises(ValueError, match="whole number"):
            drop_people(rows, bad)


ROWS = made_rows(
    # Unsorted on purpose. Men in 1996, by band: 1, 1, 2, 4.
    (30, 1996, 24, 1, 50.0, 1.0),
    (10, 1996, 20, 1, 0.0, 2.0),
    (20, 1996, 25, 1, 0.0, 3.0),
    (40, 1996, 39, 1, 90.0, 4.0),
    # A woman of the same age, a man of 15, and another year.
    (50, 1996, 22, 2, 70.0, 5.0),
    (60, 1996, 15, 1, 80.0, 6.0),
    (30, 1995, 23, 1, 45.0, 7.0),
)


def test_a_cell_holds_its_own_people_by_rising_id():
    cell = Cells(ROWS, INDEX).cell(1, 1, 1996)
    assert cell.person.tolist() == [10, 30]
    assert cell.amount.tolist() == [0.0, 50.0]
    assert cell.weight.tolist() == [2.0, 1.0]
    assert cell.zero_share == (2.0, 3.0)
    amounts, weights = cell.earners()
    assert amounts.tolist() == [50.0]
    assert weights.tolist() == [1.0]


def test_a_person_under_16_is_in_no_cell_of_that_year():
    cells = Cells(ROWS, INDEX)
    for band in range(6):
        assert 60 not in cells.cell(1, band, 1996).person
    assert cells.cell(1, 0, 1996).person.size == 0


def test_an_empty_cell():
    cells = Cells(ROWS, INDEX)
    for cell in (
        cells.cell(1, 1, 1950),  # a year without rows
        cells.cell(1, 3, 1996),  # a band without people
        cells.cell(1, 1, 1997),  # odd years are never made up here
        cells.odd_year_cell(1, 1, 1999),
    ):
        assert cell.person.size == 0
        assert [a.size for a in cell.earners()] == [0, 0]
        with pytest.raises(ValueError, match="nobody"):
            _ = cell.zero_share


def test_cells_made_from_no_rows():
    table = earnings((1, 1996, NAN, 1.0))
    left, _ = usable_rows(table, births(p1=1950), deaths(p1=1))
    for rows in (left, drop_people(ROWS, range(10, 61, 10))):
        assert rows.person.size == 0
        cells = Cells(rows, INDEX)
        for cell in (cells.cell(1, 1, 1996), cells.odd_year_cell(1, 1, 1997)):
            sizes = [a.size for a in (cell.person, cell.amount, cell.weight)]
            assert sizes == [0, 0, 0]
            assert [a.size for a in cell.earners()] == [0, 0]
            with pytest.raises(ValueError, match="nobody"):
                _ = cell.zero_share
        for needs_earner in (False, True):
            assert cells.nearest(1, 1, 1996, needs_earner) is None
            assert cells.nearest(1, 1, 1997, needs_earner, True) is None


def test_zero_share_rounds_each_sum_once():
    big = 2.0**53
    rows = made_rows(
        (1, 1990, 30, 1, 0.0, big),
        (2, 1990, 30, 1, 0.0, 1.0),
        (3, 1990, 30, 1, 0.0, 1.0),
        (4, 1990, 30, 1, 9.0, 1.0),
        (5, 1990, 30, 1, 9.0, 1.0),
    )
    cell = Cells(rows, INDEX).cell(1, 3, 1990)
    # Step by step, every added 1 would be lost.
    assert cell.zero_share == (big + 2, big + 4)
    assert float(np.cumsum(cell.weight)[-1]) == big


def test_the_odd_year_cell_uses_the_age_in_the_odd_year():
    cells = Cells(ROWS, INDEX)
    # In 1997: 10 is 21, 20 is 26, 30 is 25, 40 is 40, 60 is 16.
    found = {
        band: cells.odd_year_cell(1, band, 1997).person.tolist()
        for band in range(6)
    }
    assert found == {0: [60], 1: [10], 2: [20, 30], 3: [], 4: [], 5: [40]}


def test_the_odd_year_cell_scales_amounts_and_keeps_weights():
    rows = made_rows((1, 1996, 30, 2, 3.0, 1.25), (2, 1996, 30, 2, 0.0, 2.5))
    cells = Cells(rows, {1996: 7.0, 1997: 11.0})
    cell = cells.odd_year_cell(2, 3, 1997)
    assert cell.amount.tolist() == [3.0 * (11.0 / 7.0), 0.0]
    assert cell.weight.tolist() == [1.25, 2.5]
    # The even year keeps its own amounts, before and after.
    assert cells.cell(2, 3, 1996).amount.tolist() == [3.0, 0.0]


@pytest.mark.parametrize("year", [1995, 1996, 1998, 2004, 1997.0, True])
def test_no_odd_year_cell_for_other_years(year):
    cells = Cells(ROWS, INDEX)
    with pytest.raises(ValueError):
        cells.odd_year_cell(1, 1, year)
    with pytest.raises(ValueError):
        cells.nearest(1, 1, year, odd_year=True)


def test_nearest_prefers_the_own_band_then_the_younger_on_a_tie():
    cells = Cells(ROWS, INDEX)  # men in 1996: bands 1, 2 and 4
    used = [cells.nearest(1, band, 1996)[1] for band in range(8)]
    assert used == [1, 1, 2, 2, 4, 4, 4, 4]
    cell, band = cells.nearest(1, 3, 1996)
    assert (cell.person.tolist(), band) == ([20], 2)


def test_nearest_can_be_older():
    rows = made_rows(
        (1, 1990, 18, 1, 1.0, 1.0), (2, 1990, 41, 1, 1.0, 1.0)
    )  # bands 0 and 5
    cells = Cells(rows, INDEX)
    used = [cells.nearest(1, band, 1990)[1] for band in range(7)]
    assert used == [0, 0, 0, 5, 5, 5, 5]


def test_nearest_with_an_earner():
    # Band 2 holds nobody with earnings, so only bands 1 and 4 count. Band
    # 3 is one step from 4 and two from 1.
    cells = Cells(ROWS, INDEX)
    used = [
        cells.nearest(1, band, 1996, needs_earner=True)[1] for band in range(6)
    ]
    assert used == [1, 1, 1, 4, 4, 4]
    # The cell that is used still holds its people without earnings.
    cell, _ = cells.nearest(1, 2, 1996, needs_earner=True)
    assert cell.person.tolist() == [10, 30]


def test_nearest_in_an_odd_year():
    cells = Cells(ROWS, INDEX)  # men in 1997: bands 0, 1, 2 and 5
    used = [
        cells.nearest(1, band, 1997, odd_year=True)[1] for band in range(7)
    ]
    assert used == [0, 1, 2, 2, 5, 5, 5]
    cell, band = cells.nearest(1, 3, 1997, needs_earner=True, odd_year=True)
    assert band == 2
    assert cell.amount.tolist() == [0.0, 50.0 * (130.0 / 100.0)]


def test_nearest_finds_nobody():
    cells = Cells(ROWS, INDEX)
    assert cells.nearest(1, 1, 1950) is None
    assert cells.nearest(1, 1, 1997) is None
    assert cells.nearest(2, 1, 1995) is None
    young = made_rows((1, 1990, 15, 1, 5.0, 1.0))
    assert Cells(young, INDEX).nearest(1, 0, 1990) is None
    idle = made_rows((1, 1990, 30, 1, 0.0, 1.0))
    assert Cells(idle, INDEX).nearest(1, 3, 1990, needs_earner=True) is None


@pytest.mark.parametrize(
    ("sex", "band", "year"),
    [
        (0, 1, 1996),
        (9, 1, 1996),
        ("male", 1, 1996),
        (True, 1, 1996),
        (1, -1, 1996),
        (1, 1.0, 1996),
        (1, 1, 1996.0),
        (1, 1, "1996"),
    ],
)
def test_a_cell_that_cannot_exist_is_refused(sex, band, year):
    cells = Cells(ROWS, INDEX)
    with pytest.raises(ValueError):
        cells.cell(sex, band, year)
    with pytest.raises(ValueError):
        cells.nearest(sex, band, year)


def test_cells_against_a_slow_count():
    rng = np.random.default_rng(11)
    rows = made_rows(
        *(
            (p, y, int(a) + y - 1990, int(s), float(x), float(w))
            for p, a, s, x, w in zip(
                range(1, 201),
                rng.integers(10, 80, 200),
                rng.integers(1, 3, 200),
                rng.choice([0.0, 10.0, 25.5], 200),
                rng.uniform(1, 50, 200),
                strict=True,
            )
            for y in (1994, 1996)
        )
    )
    bounds = [(16, 19)] + [(low, low + 4) for low in range(20, 100, 5)]
    cells = Cells(rows, INDEX)
    table = list(zip(rows.person, rows.year, rows.age, rows.sex, strict=True))
    for sex in (1, 2):
        for band, (low, high) in enumerate(bounds):
            for year, shift, get in (
                (1994, 0, cells.cell),
                (1996, 0, cells.cell),
                (1997, 1, cells.odd_year_cell),
            ):
                expected = [
                    p
                    for p, y, a, s in table
                    if s == sex
                    and y == year - shift
                    and low <= a + shift <= high
                ]
                assert get(sex, band, year).person.tolist() == expected


def test_nothing_is_printed(capsys):
    table = earnings((1, 1990, 1.0, 1.0), (2, 1990, NAN, 1.0))
    born, _ = birth_years(demographic((1, 1990, 40), (2, 1990, 0)))
    rows, _ = usable_rows(table, born, deaths(p1=1, p2=1))
    Cells(drop_people(rows, [2]), INDEX).nearest(1, 5, 1990)
    printed = capsys.readouterr()
    assert printed.out == printed.err == ""
