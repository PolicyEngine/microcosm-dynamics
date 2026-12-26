"""The two-ratio mortality method against realized death probabilities.

Every method and realized table here is invented, except where a test
names the committed Trustees Report tables.
"""

from __future__ import annotations

import csv
import gzip
import importlib.util
import json
import math
from collections import defaultdict
from dataclasses import replace
from functools import cache
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.cola_track_a.mortality import (
    Tr2008YearAwareMortality,
    load_tr2008_mortality,
)
from populace_dynamics.data import tr2008, tr2026
from populace_dynamics.two_ratio_mortality_check import (
    RealizedMortality,
    TwoRatioCheck,
    TwoRatioCheckRefused,
    band_table,
    cohort_table,
    compare,
    life_expectancy_table,
    realized_from_trustees_2026,
)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "report_two_ratio_mortality_check.py"
SOURCES = ROOT / "data" / "external" / "tr2026" / "sources"
SEXES = ("female", "male")
PARTS = ["base_table", "group_rate", "age_pattern", "cap"]
SPLIT = ["gap", *PARTS]
AGES = 120


def table(fill: float, changes: dict[int, float] | None = None, size=AGES):
    out = np.full(size, float(fill))
    for age, value in (changes or {}).items():
        out[age] = value
    return out


def invented_method(qx, ratios, *, cls=Tr2008YearAwareMortality, base=2004):
    by_sex = qx if isinstance(qx, dict) else dict.fromkeys(SEXES, qx)
    padded = {sex: np.append(q, q[-1]) for sex, q in by_sex.items()}
    return cls(
        qx_by_sex=padded,
        ratio_by_year=ratios,
        alternative="INVENTED",
        base_year=base,
    )


def invented_realized(base_q, q_by_year, ratio, *, base=2004):
    return RealizedMortality(
        base_year=base,
        base_q=dict.fromkeys(SEXES, base_q),
        q={(year, sex): q for year, q in q_by_year.items() for sex in SEXES},
        ratio=ratio,
        sources={},
    )


def flat_pair(years=(2010,)):
    """One in two dies at every age, on both sides."""
    ratios = dict.fromkeys(years, (1.0, 1.0))
    return (
        invented_method(table(0.5), ratios),
        invented_realized(
            table(0.5), dict.fromkeys(years, table(0.5)), ratios
        ),
    )


def cell(check, year, sex, age):
    rows = check.cells
    found = rows[
        (rows["year"] == year) & (rows["sex"] == sex) & (rows["age"] == age)
    ]
    assert len(found) == 1
    return found.iloc[0]


def refusal(call, reason, *, year=None, sex=None, age=None):
    with pytest.raises(TwoRatioCheckRefused) as caught:
        call()
    error = caught.value
    assert isinstance(error, ValueError)
    assert (error.reason, error.year, error.sex, error.age) == (
        reason,
        year,
        sex,
        age,
    )


@cache
def committed():
    years = range(2009, 2024)
    realized = realized_from_trustees_2026()
    return realized, compare(load_tr2008_mortality(years), realized, years)


# --- the split ------------------------------------------------------------


@pytest.mark.parametrize("sex", SEXES)
def test_split_uses_the_ratio_of_each_age_group(sex):
    method = invented_method(
        table(0.3, {64: 0.022, 65: 0.022}), {2010: (0.95, 0.9)}
    )
    realized = invented_realized(
        table(0.3, {64: 0.02, 65: 0.02}),
        {2010: table(0.3, {64: 0.0144, 65: 0.0144})},
        {2010: (0.85, 0.8)},
    )
    check = compare(method, realized, [2010])
    at_64, at_65 = (cell(check, 2010, sex, age) for age in (64, 65))
    assert at_64[["b", "r", "n", "R", "q"]].tolist() == [
        *(0.022, 0.95, 0.02, 0.85, 0.0144)
    ]
    assert at_65[["b", "r", "n", "R", "q"]].tolist() == [
        *(0.022, 0.9, 0.02, 0.8, 0.0144)
    ]
    assert at_64["p"] == pytest.approx(0.0209, abs=1e-15)
    assert at_64[SPLIT].tolist() == pytest.approx(
        [0.3725, 0.0953, 0.1112, 0.1660, 0], abs=5.1e-5
    )
    assert at_65[SPLIT].tolist() == pytest.approx(
        [0.3185, 0.0953, 0.1178, 0.1054, 0], abs=5.1e-5
    )


def test_split_shows_where_the_method_stops_at_one():
    method = invented_method(table(0.3, {90: 0.8}), {2010: (1.0, 1.5)})
    realized = invented_realized(
        table(0.3, {90: 0.8}),
        {2010: table(0.3, {90: 1.0})},
        {2010: (1.0, 1.5)},
    )
    row = cell(compare(method, realized, [2010]), 2010, "male", 90)
    assert row["p"] == 1.0
    assert row[SPLIT].tolist() == pytest.approx(
        [0, 0, 0, 0.1823, -0.1823], abs=5e-5
    )


def test_split_of_the_committed_tables_for_men_at_65_in_2010():
    realized, check = committed()
    assert realized.ratio[2010] == (248.5 / 270.2, 4641.9 / 5109.7)
    row = cell(check, 2010, "male", 65)
    assert row[["b", "r", "n", "R", "q", *SPLIT]].tolist() == pytest.approx(
        [
            *(0.017976, 1.0127, 0.017954, 0.9084, 0.016123),
            *(0.1214, 0.0012, 0.1086, 0.0115, 0),
        ],
        abs=1e-4,
    )


def test_each_sex_starts_from_its_own_chance_of_2004():
    """At 65 in the 2026 report: 0.011605 for women, 0.017954 for men."""
    _, check = committed()
    for sex, code, at_65 in (
        ("female", "F", 0.011605),
        ("male", "M", 0.017954),
    ):
        assert cell(check, 2010, sex, 65)["n"] == at_65
        with (SOURCES / f"DeathProbsE_{code}_Hist_TR2026.csv").open(
            encoding="utf-8"
        ) as handle:
            printed = [
                row for row in csv.reader(handle) if row[:1] == ["2004"]
            ]
        assert len(printed) == 1
        rows = check.cells[
            (check.cells["year"] == 2010) & (check.cells["sex"] == sex)
        ]
        assert rows["n"].tolist() == [float(q) for q in printed[0][1:]]


def test_cells_have_one_row_per_year_sex_and_age_in_order():
    _, check = committed()
    cells = check.cells
    assert cells.columns.tolist() == [
        *("year", "sex", "age", "b", "r", "p", "n", "R", "q"),
        *SPLIT,
    ]
    keys = list(cells[["year", "sex", "age"]].itertuples(index=False))
    assert [tuple(key) for key in keys] == [
        (year, sex, age)
        for year in range(2009, 2024)
        for sex in SEXES
        for age in range(AGES)
    ]
    assert np.abs(cells["gap"] - cells[PARTS].sum(axis=1)).max() < 1e-12


def test_the_order_of_the_years_asked_for_changes_nothing():
    method, realized = flat_pair((2010, 2011, 2012))
    want = compare(method, realized, [2010, 2011, 2012]).cells
    for years in ([2012, 2010, 2011], iter([2011, 2012, 2010, 2011])):
        got = compare(method, realized, years).cells
        pd.testing.assert_frame_equal(got, want)


def test_realized_tables_name_their_sources():
    realized, _ = committed()
    assert realized.base_year == 2004
    assert set(realized.q) == {
        (y, s) for y in range(2009, 2024) for s in SEXES
    }
    keys = {
        f"{year} {name}"
        for year in (2004, *range(2009, 2024))
        for name in (*SEXES, "under_65", "65_and_over")
    }
    assert set(realized.sources) == keys
    for key, options in (
        ("2010 male", ("death_probability", 2010, {"sex": "male"})),
        ("2010 under_65", ("asadr", 2010, {"group": "under_65"})),
    ):
        series, year, qualifier = options
        origin = tr2026.value_provenance(series, year, **qualifier)
        text = realized.sources[key]
        for part in (origin.source, origin.source_file, origin.source_sha256):
            assert part in text


# --- the tables -----------------------------------------------------------


def test_band_weighs_ages_by_the_realized_survivors():
    method = invented_method(table(0.5, {65: 1.0}), {2010: (1.0, 1.0)})
    _, realized = flat_pair()
    bands = band_table(
        compare(method, realized, [2010]), periods=((2010, 2010),)
    )
    assert bands.columns.tolist() == [
        *("first_year", "last_year", "sex", "first_age", "last_age"),
        *("method", "realized", "percent"),
    ]
    assert len(bands) == 14
    old = bands["first_age"] == 65
    assert bands.loc[old, "percent"].tolist() == pytest.approx(
        [50.05, 50.05], abs=0.005
    )
    assert (bands.loc[~old, "percent"] == 0).all()
    assert bands.loc[bands["sex"] == "male", "realized"].sum() == (
        pytest.approx(100_000)
    )


def test_bands_add_up_the_years_of_a_period():
    _, check = committed()
    whole = band_table(check)
    assert list(whole.groupby(["first_year", "last_year"]).groups) == [
        (2009, 2019),
        (2020, 2023),
    ]
    single = band_table(check, periods=[(y, y) for y in range(2020, 2024)])
    summed = single.groupby(["sex", "first_age"])[["method", "realized"]].sum()
    late = whole[whole["first_year"] == 2020].set_index(["sex", "first_age"])
    pd.testing.assert_frame_equal(summed, late[["method", "realized"]])


def test_life_expectancy_at_65():
    ratios = {2010: (1.0, 0.8)}
    _, realized = flat_pair()
    table_ = life_expectancy_table(
        compare(invented_method(table(0.5), ratios), realized, [2010])
    )
    assert table_["sex"].tolist() == ["female", "male"]
    assert table_["method"].tolist() == pytest.approx([2.0, 2.0])
    assert table_["realized"].tolist() == pytest.approx([1.5, 1.5])
    assert table_["difference"].tolist() == pytest.approx([0.5, 0.5])


def test_life_expectancy_begins_at_65_and_not_at_66():
    """0.5 from 66 on is 1.5 years; 65 has a chance of its own."""
    ratios = {2010: (1.0, 1.0)}
    check = compare(
        invented_method(table(0.5, {65: 0.4}), ratios),
        invented_realized(
            table(0.5), {2010: table(0.5, {65: 0.2, 64: 0.9})}, ratios
        ),
        [2010],
    )
    made = life_expectancy_table(check)
    # 1 - 0.4 / 2 + 0.6 * 1.5 against 1 - 0.2 / 2 + 0.8 * 1.5.
    assert made["method"].tolist() == pytest.approx([1.7, 1.7])
    assert made["realized"].tolist() == pytest.approx([2.1, 2.1])


def test_the_tables_have_these_bands_and_these_periods():
    _, check = committed()
    keys = ["first_year", "last_year", "sex", "first_age", "last_age"]
    assert band_table(check)[keys].values.tolist() == [
        [first, last, sex, first_age, last_age]
        for first, last in ((2009, 2019), (2020, 2023))
        for sex in SEXES
        for first_age, last_age in (
            *((0, 24), (25, 44), (45, 64), (65, 74)),
            *((75, 84), (85, 99), (100, 119)),
        )
    ]
    keys = ["first_year", "last_year", "sex", "start_age"]
    assert cohort_table(check)[keys].values.tolist() == [
        [first, last, sex, start_age]
        for first, last in ((2009, 2019), (2009, 2023))
        for sex in SEXES
        for start_age in (50, 55, 60, 65, 70, 75, 80, 85)
    ]


def test_cohort_grows_older_and_moves_through_the_years():
    method = invented_method(table(0.02), {2010: (0.5, 0.8), 2011: (0.5, 0.6)})
    realized = invented_realized(
        table(0.02),
        {2010: table(0.02), 2011: table(0.02)},
        dict.fromkeys((2010, 2011), (1.0, 1.0)),
    )
    cohorts = cohort_table(
        compare(method, realized, [2010, 2011]),
        start_ages=(64,),
        periods=((2010, 2011),),
    )
    assert cohorts["start_age"].tolist() == [64, 64]
    assert cohorts["method"].tolist() == pytest.approx([0.97812] * 2)
    assert cohorts["realized"].tolist() == pytest.approx([0.9604] * 2)
    assert cohorts["difference"].tolist() == pytest.approx([0.01772] * 2)


def test_tables_are_sorted_by_their_keys():
    _, check = committed()
    cohorts = cohort_table(
        check, start_ages=(85, 50), periods=((2009, 2023), (2009, 2019))
    )
    assert cohorts.equals(
        cohorts.sort_values(
            ["first_year", "last_year", "sex", "start_age"], ignore_index=True
        )
    )
    bands = band_table(check, periods=((2020, 2023), (2009, 2019)))
    assert bands.equals(band_table(check))
    assert len(cohort_table(check)) == 2 * 2 * 8


# --- a table that somebody rebuilt ----------------------------------------


def two_years():
    """0.2 at every age, times (0.5, 1.25) in 2012 and (1, 0.75) in 2013."""
    method = invented_method(
        table(0.2), {2012: (0.5, 1.25), 2013: (1.0, 0.75)}
    )
    realized = invented_realized(
        table(0.1),
        {2012: table(0.125), 2013: table(0.25)},
        {2012: (0.8, 1.0), 2013: (1.0, 1.0)},
    )
    return compare(method, realized, [2012, 2013])


def three_tables(check):
    periods = ((2012, 2013),)
    return (
        band_table(check, periods),
        life_expectancy_table(check),
        cohort_table(check, (64,), periods),
    )


def test_ages_come_from_their_column_and_not_from_the_order_of_the_rows():
    check = two_years()
    cells = check.cells
    want = three_tables(check)
    # Aged 64 and then 65: 0.9 x 0.85 against 0.875 x 0.75.
    assert want[2]["method"].tolist() == pytest.approx([0.765] * 2)
    assert want[2]["realized"].tolist() == pytest.approx([0.65625] * 2)
    # A quarter dies each year from 65 on.
    assert want[1]["method"].tolist()[:2] == pytest.approx([3.5] * 2)
    for order in (cells[::-1], cells.sample(frac=1, random_state=1)):
        for reset in (order, order.reset_index(drop=True)):
            made = three_tables(TwoRatioCheck(cells=reset))
            for got, expected in zip(made, want, strict=True):
                pd.testing.assert_frame_equal(got, expected)


@pytest.mark.parametrize("which", [0, 1, 2])
def test_a_table_needs_each_age_once_for_both_sexes(which):
    cells = two_years().cells
    makers = (
        lambda check: band_table(check, ((2012, 2013),)),
        life_expectancy_table,
        lambda check: cohort_table(check, (64,), ((2012, 2013),)),
    )
    make = makers[which]
    men = (cells["year"] == 2013) & (cells["sex"] == "male")
    at_64 = men & (cells["age"] == 64)

    def refused(changed, reason, age, sex="male"):
        refusal(
            lambda: make(TwoRatioCheck(cells=changed)),
            reason,
            year=2013,
            sex=sex,
            age=age,
        )

    refused(cells[~at_64], "ages_incomplete", 64)
    refused(pd.concat([cells, cells[at_64]]), "age_repeated", 64)
    older = cells[at_64].assign(age=120)
    refused(pd.concat([cells, older]), "age_unknown", None)
    for ages in (cells["age"], cells["age"].astype("Int64")):
        gap = cells.assign(age=ages.mask(at_64))
        refused(gap, "ages_incomplete", 64)
    refused(cells[~men], "year_missing", None)
    for column in ("p", "q"):
        gap = cells.assign(**{column: cells[column].mask(at_64)})
        refused(gap, "value_unusable", 64)


@pytest.mark.parametrize("ordered", [True, False])
@pytest.mark.parametrize("column", ["age", "year", "sex"])
def test_the_order_of_categories_changes_nothing(column, ordered):
    """pandas sorts a category by its own order, and not by the number."""
    cells = two_years().cells
    want = three_tables(TwoRatioCheck(cells=cells))
    values = cells[column].unique().tolist()
    middle = len(values) // 2
    unused = {"age": 120, "year": 2014, "sex": "other"}[column]
    for order in (
        *(values, values[::-1]),
        [*values[middle:], unused, *values[:middle]],
    ):
        made = pd.Categorical(cells[column], categories=order, ordered=ordered)
        got = three_tables(TwoRatioCheck(cells.assign(**{column: made})))
        for table_, expected in zip(got, want, strict=True):
            pd.testing.assert_frame_equal(table_, expected)


def test_a_whole_number_of_any_type_is_an_age_and_a_year():
    cells = two_years().cells
    want = three_tables(TwoRatioCheck(cells=cells))
    for column in ("age", "year"):
        for dtype in ("float64", "Int64", "Float64", "int16", object):
            changed = cells.assign(**{column: cells[column].astype(dtype)})
            got = three_tables(TwoRatioCheck(cells=changed))
            for table_, expected in zip(got, want, strict=True):
                pd.testing.assert_frame_equal(table_, expected)


# numpy converts a date to a number, a length of 2012 ns to 2012, and a
# complex number to its real part.
DATE, LENGTH = np.datetime64("2012-01-01", "ns"), np.timedelta64(2012, "ns")
NO_KEY = [None, math.nan, pd.NA, pd.NaT, True, 2012.5, "2012", math.inf]
NO_KEY += [DATE, LENGTH, np.complex128(2012 + 1j)]


def makers():
    return (
        lambda check: band_table(check, ((2012, 2012),)),
        life_expectancy_table,
        lambda check: cohort_table(check, (64,), ((2012, 2012),)),
    )


@pytest.mark.parametrize("bad", NO_KEY, ids=repr)
def test_a_row_without_a_year_is_refused_and_not_dropped(bad):
    """2012.5 took the place of 2012, and a missing 2013 left no trace."""
    cells = two_years().cells
    whole_year = cells["year"] == 2013
    one_row = whole_year & (cells["sex"] == "male") & (cells["age"] == 7)
    for where, sex in ((whole_year, "female"), (one_row, "male")):
        years = cells["year"].astype(object)
        years[where] = pd.Series([bad] * len(cells), dtype=object)
        changed = cells.assign(year=years)
        for make in makers():
            refusal(
                lambda make=make, changed=changed: make(
                    TwoRatioCheck(cells=changed)
                ),
                "year_unknown",
                sex=sex,
            )


@pytest.mark.parametrize("bad", [None, math.nan, pd.NA, True, "other", 1])
def test_a_row_without_a_known_sex_is_refused_and_not_dropped(bad):
    cells = two_years().cells
    sexes = cells["sex"].astype(object)
    men = (cells["year"] == 2013) & (cells["sex"] == "male")
    sexes[men] = pd.Series([bad] * len(cells), dtype=object)
    for changed in (
        cells.assign(sex=sexes),
        # Rows beside a complete table are no better.
        pd.concat([cells, cells[men].assign(sex=sexes[men])]),
    ):
        for make in makers():
            refusal(
                lambda make=make, changed=changed: make(
                    TwoRatioCheck(cells=changed)
                ),
                "sex_unknown",
                year=2013,
            )


@pytest.mark.parametrize("bad", [None, pd.NA, True, 1.5, "1", math.inf])
def test_an_age_that_is_not_a_whole_number_is_refused(bad):
    cells = two_years().cells
    at_one = (cells["year"] == 2013) & (cells["age"] == 1)
    ages = cells["age"].astype(object)
    ages[at_one] = pd.Series([bad] * len(cells), dtype=object)
    for changed, reason, age in (
        (cells.assign(age=ages), "ages_incomplete", 1),
        (
            pd.concat([cells, cells[at_one].assign(age=ages[at_one])]),
            "age_unknown",
            None,
        ),
    ):
        for make in makers():
            refusal(
                lambda make=make, changed=changed: make(
                    TwoRatioCheck(cells=changed)
                ),
                reason,
                year=2013,
                sex="female",
                age=age,
            )


@pytest.mark.parametrize("bad", [None, math.nan, pd.NA, 1.5])
def test_extra_rows_without_an_age_are_not_one_age_twice(bad):
    cells = two_years().cells
    men = (cells["year"] == 2013) & (cells["sex"] == "male")
    for ages in ([3], [3, 4]):
        extra = cells[men & cells["age"].isin(ages)]
        missing = pd.Series([bad] * len(ages), extra.index, dtype=object)
        changed = pd.concat([cells, extra.assign(age=missing)])
        for make in makers():
            refusal(
                lambda make=make, changed=changed: make(
                    TwoRatioCheck(cells=changed)
                ),
                "age_unknown",
                year=2013,
                sex="male",
            )


def test_a_table_without_rows_is_refused():
    nothing = TwoRatioCheck(cells=two_years().cells.iloc[:0])
    for make in makers():
        refusal(lambda make=make: make(nothing), "year_missing")


def test_an_age_or_a_period_asked_for_twice_is_refused():
    check = two_years()
    period = (2012, 2013)
    refusal(
        lambda: cohort_table(check, (64, 70, 64), (period,)),
        "age_repeated",
        age=64,
    )
    for make in (
        lambda periods: band_table(check, periods),
        lambda periods: cohort_table(check, (64,), periods),
    ):
        refusal(
            lambda make=make: make((period, (2013, 2013), period)),
            "period_repeated",
            year=2012,
        )
        # The same first year alone is no repetition.
        assert len(make((period, (2012, 2012)))) in (4, 28)


# --- refusals -------------------------------------------------------------


def test_projected_probabilities_are_not_realized():
    refusal(
        lambda: realized_from_trustees_2026(range(2009, 2025)),
        "year_not_realized",
        year=2024,
        sex="female",
    )
    refusal(
        lambda: realized_from_trustees_2026([2010], base_year=2024),
        "year_not_realized",
        year=2024,
        sex="female",
    )


def test_a_period_can_be_a_tuple_a_list_or_a_row_of_an_array():
    check = two_years()
    pairs = [(2012, 2013), (2012, 2012)]
    want = cohort_table(check, (64,), pairs)
    mixed = [list(pairs[0]), pairs[1]]
    for periods in (np.array(pairs), mixed):
        got = cohort_table(check, (64,), periods)
        pd.testing.assert_frame_equal(got, want)
    for periods in (np.array([pairs[0]] * 2), [pairs[0], list(pairs[0])]):
        refusal(
            lambda periods=periods: band_table(check, periods),
            "period_repeated",
            year=2012,
        )


@pytest.mark.parametrize(
    "period",
    [
        *(None, 2012, "2012", (2012,), (2012, 2013, 2013), ()),
        *((2012, None), (2012, 2012.5), ("2012", "2013"), (True, 2013)),
        {2012, 2013},
    ],
    ids=repr,
)
def test_a_period_needs_a_first_and_a_last_year(period):
    check = two_years()
    for make in (band_table, cohort_table):
        refusal(
            lambda make=make: make(check, periods=(period,)), "year_unknown"
        )


@pytest.mark.parametrize("age", [None, pd.NA, math.nan, 64.5, "64", True])
def test_a_first_age_has_to_be_a_whole_number(age):
    check = two_years()
    refusal(
        lambda: cohort_table(check, (70, age), ((2012, 2013),)), "age_unknown"
    )
    want = cohort_table(check, (64,), ((2012, 2013),))
    got = cohort_table(check, (64.0,), ((2012.0, 2013.0),))
    pd.testing.assert_frame_equal(got, want)


@pytest.mark.parametrize("year", NO_KEY, ids=repr)
def test_years_to_compare_have_to_be_whole_numbers(year):
    method, realized = flat_pair((2012, 2013))
    for years in ([year], [2013, year]):
        refusal(
            lambda years=years: compare(method, realized, years),
            "year_unknown",
        )
        refusal(
            lambda years=years: realized_from_trustees_2026(years),
            "year_unknown",
        )
    refusal(
        lambda: realized_from_trustees_2026([2010], base_year=year),
        "year_unknown",
    )


def test_the_loader_takes_a_year_of_any_number_type():
    want = realized_from_trustees_2026([2010])
    got = realized_from_trustees_2026([2010.0], base_year=np.float64(2004))
    assert (got.sources, got.ratio) == (want.sources, want.ratio)
    assert {type(year) for year in (got.base_year, *got.ratio)} == {int}


# --- where the realized numbers come from ----------------------------------

Q_NAME, RATE_NAME = "tr2026_death_probs_historical", "tr2026_v_a1_historical"
PROJECTED = "tr2026_death_probs_alt2; DeathProbsE_F_Alt2_TR2026.csv; sha256 0"


def with_sources(realized, years, changes):
    """Listed sources for every number, apart from ``changes``."""
    sources = {
        f"{year} {name}": f"{source}; a file; sha256 0"
        for year in (2004, *years)
        for name, source in (
            *((sex, Q_NAME) for sex in SEXES),
            *((group, RATE_NAME) for group in ("under_65", "65_and_over")),
        )
    }
    return replace(realized, sources={**sources, **changes})


PLACES = {
    "male": {"sex": "male"},
    "female": {"sex": "female"},
    "under_65": {"age": 0},
    "65_and_over": {"age": 65},
}


@pytest.mark.parametrize("year", [2004, 2024])
@pytest.mark.parametrize(
    ("name", "source", "reason"),
    [
        ("female", PROJECTED, "year_not_realized"),
        ("male", PROJECTED, "year_not_realized"),
        ("under_65", "tr2026_v_a1_projected; a", "year_not_realized"),
        ("65_and_over", "tr2026_v_a1_projected", "year_not_realized"),
        # Words don't say it: only a listed name does.
        ("male", "forecasted death probabilities", "source_not_listed"),
        ("male", "non-projected historical rates", "source_not_listed"),
        ("male", "Projected chances", "source_not_listed"),
        ("male", "TR 2026, Alt. 2", "source_not_listed"),
        ("male", "invented", "source_not_listed"),
        # The name has to be exact, and that of the right table.
        ("male", Q_NAME.upper(), "source_not_listed"),
        ("male", f"{Q_NAME}_alt2; a", "source_not_listed"),
        ("male", f"not {Q_NAME}; a", "source_not_listed"),
        ("male", f"a; {Q_NAME}", "source_not_listed"),
        ("male", RATE_NAME, "source_not_listed"),
        ("under_65", Q_NAME, "source_not_listed"),
        ("under_65", "tr2026_v_a1_provisional; a", "source_not_listed"),
        ("male", "", "source_not_listed"),
        ("male", None, "source_not_listed"),
        ("65_and_over", 2010, "source_not_listed"),
    ],
)
def test_a_source_that_is_not_listed_as_realized_is_refused(
    name, source, reason, year
):
    method, realized = flat_pair((2010, 2024))
    changed = with_sources(realized, (2010, 2024), {f"{year} {name}": source})
    refusal(
        lambda: compare(method, changed, [2010, 2024]),
        reason,
        year=year,
        **PLACES[name],
    )
    # A year that isn't compared doesn't matter.
    if year == 2024:
        compare(method, changed, [2010])


def test_listed_sources_and_tables_without_any_source_pass():
    method, realized = flat_pair((2010,))
    compare(method, realized, [2010])
    for changes in (
        {},
        {"2010 male": Q_NAME, "2010 under_65": RATE_NAME},
        {"2010 65_and_over": "tr2026_v_a1_preliminary; a table"},
    ):
        compare(method, with_sources(realized, (2010,), changes), [2010])


@pytest.mark.parametrize("name", PLACES)
@pytest.mark.parametrize("year", [2004, 2024])
def test_a_number_without_a_source_beside_named_ones_is_refused(name, year):
    """A year that somebody adds to the loader's object needs its lines."""
    method, realized = flat_pair((2024,))
    named = with_sources(realized, (2024,), {})
    key = f"{year} {name}"
    left = {k: v for k, v in named.sources.items() if k != key}
    for sources in (left, {**left, key.replace(" ", "  "): "forecast"}):
        refusal(
            lambda sources=sources: compare(
                method, replace(realized, sources=sources), [2024]
            ),
            "source_not_listed",
            year=year,
            **PLACES[name],
        )


def test_every_source_of_the_loader_is_realized_or_projected():
    """The names of today. A new one needs a line in the module's list."""
    method, realized = flat_pair((2010,))
    found = defaultdict(set)
    for year in range(1940, 2101):
        for name in PLACES:
            series, key = (
                ("death_probability", "sex")
                if name in SEXES
                else ("asadr", "group")
            )
            origin = tr2026.value_provenance(series, year, **{key: name})
            found[name, origin.source].add(year)
    result = defaultdict(set)
    for (name, source), years in found.items():
        changed = with_sources(realized, (2010,), {f"2010 {name}": source})
        try:
            compare(method, changed, [2010])
        except TwoRatioCheckRefused as error:
            result[error.reason, name] |= years
        else:
            result["realized", name] |= years
    for sex in SEXES:
        assert result["realized", sex] == set(range(1940, 2024))
        assert result["year_not_realized", sex] == set(range(2024, 2101))
    for group in ("under_65", "65_and_over"):
        assert result["realized", group] == set(range(1940, 2025))
        # Part of 2025's deaths: no chances of that year are realized.
        assert result["source_not_listed", group] == {2025}
        assert result["year_not_realized", group] == set(range(2026, 2101))


@pytest.mark.parametrize(
    ("series", "place"),
    [
        ("death_probability", {"year": 2004, "sex": "female"}),
        ("asadr", {"year": 2004, "age": 0}),
    ],
)
def test_the_loader_refuses_a_name_that_is_new(monkeypatch, series, place):
    known = tr2026.value_provenance

    def renamed(which, year, **options):
        origin = known(which, year, **options)
        if which == series:
            return replace(origin, source="tr2027_historical")
        return origin

    monkeypatch.setattr(tr2026, "value_provenance", renamed)
    refusal(
        lambda: realized_from_trustees_2026([2010]),
        "source_not_listed",
        **place,
    )


@pytest.mark.parametrize("form", [float, np.float64, np.int16])
def test_a_year_of_another_number_type_finds_its_source(form):
    """2024.0 is the year 2024, also where the sources are looked up."""
    method, realized = flat_pair((2024,))
    for key in ("2024 male", "2004 male"):
        named = replace(
            with_sources(realized, (2024,), {key: PROJECTED}),
            base_year=form(2004),
        )
        refusal(
            lambda named=named: compare(method, named, [form(2024)]),
            "year_not_realized",
            year=int(key[:4]),
            sex="male",
        )
    want = compare(method, realized, [2024]).cells
    got = compare(method, realized, [form(2024)]).cells
    pd.testing.assert_frame_equal(got, want)


def test_the_reports_own_projected_years_are_refused_by_compare():
    """What the loader refuses doesn't get in as an object either."""
    method, realized = flat_pair((2024,))
    q, changes = {}, {}
    for sex in SEXES:
        q[2024, sex] = tr2026.death_probability(2024, sex)
        origin = tr2026.value_provenance("death_probability", 2024, sex=sex)
        changes[f"2024 {sex}"] = f"{origin.source}; {origin.source_file}"
    refusal(
        lambda: compare(
            method,
            with_sources(replace(realized, q=q), (2024,), changes),
            [2024],
        ),
        "year_not_realized",
        year=2024,
        sex="female",
    )


def test_missing_years_and_sexes_are_refused():
    method, realized = flat_pair((2010, 2011))
    refusal(
        lambda: realized_from_trustees_2026([2101]),
        "year_missing",
        year=2101,
        sex="female",
    )
    refusal(
        lambda: compare(method, realized, [2010, 2012]),
        "year_missing",
        year=2012,
    )
    refusal(lambda: compare(method, realized, []), "year_missing")
    without_ratio = replace(realized, ratio={2010: (1.0, 1.0)})
    refusal(
        lambda: compare(method, without_ratio, [2010, 2011]),
        "year_missing",
        year=2011,
    )
    q = {key: v for key, v in realized.q.items() if key != (2011, "male")}
    refusal(
        lambda: compare(method, replace(realized, q=q), [2010, 2011]),
        "year_missing",
        year=2011,
        sex="male",
    )
    base_q = {"male": table(0.5)}
    refusal(
        lambda: compare(method, replace(realized, base_q=base_q), [2010]),
        "year_missing",
        year=2004,
        sex="female",
    )


@pytest.mark.parametrize("make", [band_table, cohort_table])
def test_a_period_with_an_uncovered_year_is_refused(make):
    method, realized = flat_pair((2010, 2012))
    check = compare(method, realized, [2010, 2012])
    refusal(
        lambda: make(check, periods=((2010, 2012),)),
        "year_missing",
        year=2011,
    )
    refusal(
        lambda: make(check, periods=((2012, 2010),)),
        "year_missing",
        year=2012,
    )


def test_different_base_years_are_refused():
    method, realized = flat_pair()
    refusal(
        lambda: compare(method, replace(realized, base_year=2005), [2010]),
        "base_year_differs",
        year=2005,
    )


def test_ratios_from_another_base_year_are_refused():
    """The method's chances stay those of 2004, whatever its ratios say.

    At 65 women's chance is 0.011511 in the method. The 2026 report has
    0.011605 for 2004 and 0.010927 for 2007, so the later year would show
    a revision of 5 percent that nobody made.
    """
    method = load_tr2008_mortality([2010], base_year=2007)
    realized = realized_from_trustees_2026([2010], base_year=2007)
    assert method.qx_by_sex["female"][65] == 0.011511
    assert realized.base_q["female"][65] == 0.010927
    refusal(
        lambda: compare(method, realized, [2010]),
        "base_year_differs",
        year=2007,
    )
    both = "of 2004, its ratios start from 2007"
    with pytest.raises(TwoRatioCheckRefused, match=both):
        compare(method, realized, [2010])


@pytest.mark.parametrize("base", [2003, 2005, 2004.5, None])
def test_the_base_year_is_that_of_the_methods_chances(base):
    method, realized = flat_pair()
    refusal(
        lambda: compare(
            replace(method, base_year=base),
            replace(realized, base_year=base),
            [2010],
        ),
        "base_year_differs",
        year=base,
    )


@pytest.mark.parametrize(
    "base", [pd.NA, "2004", np.timedelta64(2004, "ns")], ids=repr
)
@pytest.mark.parametrize("which", ["method", "realized", "both"])
def test_a_base_year_that_is_not_a_number_is_refused(base, which):
    method, realized = flat_pair()
    if which != "realized":
        method = replace(method, base_year=base)
    if which != "method":
        realized = replace(realized, base_year=base)
    with pytest.raises(TwoRatioCheckRefused) as caught:
        compare(method, realized, [2010])
    assert caught.value.reason == "base_year_differs"


@pytest.mark.parametrize("size", [119, 121])
def test_a_realized_table_needs_120_ages(size):
    method, realized = flat_pair()
    q = {**realized.q, (2010, "male"): table(0.5, size=size)}
    refusal(
        lambda: compare(method, replace(realized, q=q), [2010]),
        "ages_incomplete",
        year=2010,
        sex="male",
    )
    base_q = {**realized.base_q, "female": table(0.5, size=size)}
    refusal(
        lambda: compare(method, replace(realized, base_q=base_q), [2010]),
        "ages_incomplete",
        year=2004,
        sex="female",
    )


@pytest.mark.parametrize("bad", [math.nan, 0.0, -0.1, 1.1])
def test_unusable_probabilities_are_refused(bad):
    method, realized = flat_pair()
    broken = table(0.5, {70: bad})
    q = {**realized.q, (2010, "male"): broken}
    refusal(
        lambda: compare(method, replace(realized, q=q), [2010]),
        "value_unusable",
        year=2010,
        sex="male",
        age=70,
    )
    base_q = {**realized.base_q, "male": broken}
    refusal(
        lambda: compare(method, replace(realized, base_q=base_q), [2010]),
        "value_unusable",
        year=2004,
        sex="male",
        age=70,
    )


def without_age_34(form):
    """0.5 at every age, and at 34 no value over a hidden 0.125."""
    values = table(0.5, {34: 0.125})
    if form == "masked":
        return np.ma.masked_array(values, mask=values == 0.125)
    values = values.astype(object)
    values[34] = {
        **{"NA": pd.NA, "None": None, "text": "missing"},
        **{"digits": "0.125", "true": True},
    }[form]
    return values


@pytest.mark.parametrize(
    "form", ["masked", "NA", "None", "text", "digits", "true"]
)
def test_masked_and_missing_probabilities_are_refused(form):
    method, realized = flat_pair()
    broken = without_age_34(form)
    for values in (broken, broken.tolist() if form != "masked" else broken):
        q = {**realized.q, (2010, "male"): values}
        base_q = {**realized.base_q, "male": values}
        for changed, year in (({"q": q}, 2010), ({"base_q": base_q}, 2004)):
            with pytest.raises(TwoRatioCheckRefused) as caught:
                compare(method, replace(realized, **changed), [2010])
            error = caught.value
            assert (error.reason, error.year, error.sex, error.age) == (
                *("value_unusable", year, "male", 34),
            )
            assert "0.125" not in str(error)


def test_lengths_of_time_are_not_probabilities():
    """numpy lists 1 ns as the number 1, which could be a probability."""
    method, realized = flat_pair()
    for unit in ("ns", "D"):
        lengths = np.ones(120, dtype=f"timedelta64[{unit}]")
        q = {**realized.q, (2010, "male"): lengths}
        refusal(
            lambda q=q: compare(method, replace(realized, q=q), [2010]),
            "value_unusable",
            year=2010,
            sex="male",
            age=0,
        )


def test_a_mask_of_the_method_is_kept_too():
    method, realized = flat_pair()
    values = np.ma.append(without_age_34("masked"), [0.5])
    assert values.mask.sum() == 1
    masked = replace(
        method, qx_by_sex={"female": table(0.5, size=121), "male": values}
    )
    refusal(
        lambda: compare(masked, realized, [2010]),
        "value_unusable",
        year=2004,
        sex="male",
        age=34,
    )

    class Masking(Tr2008YearAwareMortality):
        def probabilities_for_year(self, frame, year):
            p = super().probabilities_for_year(frame, year)
            return np.ma.masked_array(p, mask=frame["age"] == 34)

    refusal(
        lambda: compare(
            invented_method(table(0.5), {2010: (1.0, 1.0)}, cls=Masking),
            realized,
            [2010],
        ),
        "value_unusable",
        year=2010,
        sex="female",
        age=34,
    )


def test_a_mask_that_hides_nothing_changes_nothing():
    method, realized = flat_pair()
    want = compare(method, realized, [2010]).cells
    for values in (
        np.ma.masked_array(table(0.5), mask=False),
        table(0.5).tolist(),
        table(0.5).astype(object),
    ):
        q = {(2010, sex): values for sex in SEXES}
        got = compare(method, replace(realized, q=q), [2010]).cells
        pd.testing.assert_frame_equal(got, want)


def test_a_zero_probability_of_the_method_is_refused():
    _, realized = flat_pair()
    method = invented_method(table(0.5, {3: 0.0}), {2010: (1.0, 1.0)})
    refusal(
        lambda: compare(method, realized, [2010]),
        "value_unusable",
        year=2004,
        sex="female",
        age=3,
    )


@pytest.mark.parametrize(
    "bad",
    [
        *(0.0, -1.0, math.nan, math.inf, None, pd.NA, np.ma.masked),
        *("missing", "1.0", True),
    ],
    ids=repr,
)
@pytest.mark.parametrize("place, age", [(0, 0), (1, 65)])
def test_unusable_realized_ratios_are_refused(bad, place, age):
    method, realized = flat_pair()
    pair = [1.0, 1.0]
    pair[place] = bad
    refusal(
        lambda: compare(
            method, replace(realized, ratio={2010: tuple(pair)}), [2010]
        ),
        "value_unusable",
        year=2010,
        age=age,
    )


@pytest.mark.parametrize(
    "pair",
    [
        *((1.0,), None, (1.0, 0.9, 0.8), "text", "12", b"12", ()),
        *(1.0, np.array(1.0), np.array([1.0]), {1.0, 0.9}, {1.0: 1, 0.9: 1}),
    ],
    ids=repr,
)
def test_realized_ratios_have_to_be_a_pair(pair):
    method, realized = flat_pair((2010, 2011))
    ratio = {2010: (1.0, 1.0), 2011: pair}
    refusal(
        lambda: compare(method, replace(realized, ratio=ratio), [2010, 2011]),
        "value_unusable",
        year=2011,
    )


@pytest.mark.parametrize("kind", [list, np.array, pd.Series])
def test_a_pair_can_be_a_list_or_an_array(kind):
    method, realized = flat_pair()
    want = compare(method, replace(realized, ratio={2010: (1.0, 0.9)}), [2010])
    got = compare(
        method, replace(realized, ratio={2010: kind([1.0, 0.9])}), [2010]
    )
    pd.testing.assert_frame_equal(got.cells, want.cells)


def test_a_masked_realized_ratio_is_refused():
    method, realized = flat_pair()
    pair = np.ma.masked_array([1.0, 0.9], mask=[False, True])
    refusal(
        lambda: compare(method, replace(realized, ratio={2010: pair}), [2010]),
        "value_unusable",
        year=2010,
        age=65,
    )


def test_a_band_without_realized_deaths_is_refused():
    method, _ = flat_pair()
    realized = invented_realized(
        table(0.5), {2010: table(0.5, {70: 1.0})}, {2010: (1.0, 1.0)}
    )
    check = compare(method, realized, [2010])
    refusal(
        lambda: band_table(check, periods=((2010, 2010),)),
        "value_unusable",
        year=2010,
        sex="female",
        age=75,
    )


def test_a_changed_method_is_refused():
    class Changed(Tr2008YearAwareMortality):
        def probabilities_for_year(self, frame, year):
            p = super().probabilities_for_year(frame, year)
            hit = (frame["age"] == 80) & (frame["sex"] == "male")
            return np.where(hit, p * (1 + 1e-8), p)

    _, realized = flat_pair()
    method = invented_method(table(0.5), {2010: (1.0, 1.0)}, cls=Changed)
    refusal(
        lambda: compare(method, realized, [2010]),
        "parts_do_not_add_up",
        year=2010,
        sex="male",
        age=80,
    )


def test_a_cohort_past_the_last_age_is_refused():
    method, realized = flat_pair((2010, 2011))
    check = compare(method, realized, [2010, 2011])
    periods = ((2010, 2011),)
    assert len(cohort_table(check, start_ages=(118,), periods=periods)) == 2
    for age in (119, -1):
        refusal(
            lambda age=age: cohort_table(
                check, start_ages=(age,), periods=periods
            ),
            "cohort_not_covered",
            year=2011 if age == 119 else 2010,
            age=age,
        )


# --- properties -----------------------------------------------------------


@cache
def drawn_pairs():
    rng = np.random.default_rng(20261224)
    pairs = []
    for _ in range(200):
        qx = {sex: rng.uniform(0.0005, 0.95, AGES) for sex in SEXES}
        ratios = {
            year: tuple(rng.uniform(0.6, 1.4, 2)) for year in (2010, 2011)
        }
        realized = RealizedMortality(
            base_year=2004,
            base_q={sex: rng.uniform(0.0005, 0.95, AGES) for sex in SEXES},
            q={
                (year, sex): rng.uniform(0.0005, 0.95, AGES)
                for year in (2010, 2011)
                for sex in SEXES
            },
            ratio={
                year: tuple(rng.uniform(0.6, 1.4, 2)) for year in (2010, 2011)
            },
            sources={},
        )
        pairs.append((qx, ratios, realized, float(rng.uniform(0.5, 0.99))))
    return pairs


def moved(before, after, column, by, where):
    change = after.cells[column] - before.cells[column]
    expected = np.where(where, by, 0.0)
    assert np.abs(change - expected).max() < 1e-12


def old_ages_of_2011(check):
    return (check.cells["year"] == 2011) & (check.cells["age"] >= 65)


def test_scaling_one_years_method_ratio_moves_gap_and_group_rate():
    years = [2010, 2011]
    capped_seen = 0
    for qx, ratios, realized, c in drawn_pairs():
        before = compare(invented_method(qx, ratios), realized, years)
        scaled = {**ratios, 2011: (ratios[2011][0], ratios[2011][1] * c)}
        after = compare(invented_method(qx, scaled), realized, years)
        where = old_ages_of_2011(before)
        capped = (before.cells["cap"] < 0) | (after.cells["cap"] < 0)
        capped_seen += int((capped & where).sum())
        moved(before, after, "group_rate", math.log(c), where)
        free = ~(capped & where)
        change = (after.cells["gap"] - before.cells["gap"])[free]
        expected = np.where(where, math.log(c), 0.0)[free]
        assert np.abs(change - expected).max() < 1e-12
        for column in ("base_table", "age_pattern"):
            moved(before, after, column, 0.0, where)
        assert (
            before.cells["cap"][free] - after.cells["cap"][free]
        ).abs().max() < 1e-12
    assert capped_seen > 0


def test_scaling_realized_inputs_moves_only_the_split():
    years = [2010, 2011]
    for qx, ratios, realized, c in drawn_pairs():
        method = invented_method(qx, ratios)
        before = compare(method, realized, years)
        everywhere = np.ones(len(before.cells), dtype=bool)
        base_q = {sex: q * c for sex, q in realized.base_q.items()}
        after = compare(method, replace(realized, base_q=base_q), years)
        moved(before, after, "base_table", -math.log(c), everywhere)
        moved(before, after, "age_pattern", math.log(c), everywhere)
        for column in ("gap", "group_rate", "cap"):
            moved(before, after, column, 0.0, everywhere)

        low, high = realized.ratio[2011]
        ratio = {**realized.ratio, 2011: (low, high * c)}
        after = compare(method, replace(realized, ratio=ratio), years)
        where = old_ages_of_2011(before)
        moved(before, after, "group_rate", -math.log(c), where)
        moved(before, after, "age_pattern", math.log(c), where)
        for column in ("gap", "base_table", "cap"):
            moved(before, after, column, 0.0, where)


def test_the_method_as_realized_shows_no_difference():
    years = [2010, 2011]
    periods = ((2010, 2011),)
    for qx, ratios, _, _ in drawn_pairs():
        # At most 0.6 x 1.4: with a probability of one, nobody would
        # reach the later bands.
        qx = {sex: np.minimum(values, 0.6) for sex, values in qx.items()}
        method = invented_method(qx, ratios)
        q = {
            (year, sex): method.probabilities_for_year(
                pd.DataFrame({"age": range(AGES), "sex": sex}), year
            )
            for year in years
            for sex in SEXES
        }
        same = RealizedMortality(
            base_year=2004, base_q=qx, q=q, ratio=ratios, sources={}
        )
        check = compare(method, same, years)
        assert check.cells["gap"].abs().max() < 1e-12
        assert band_table(check, periods)["percent"].abs().max() < 1e-12
        for made in (
            life_expectancy_table(check),
            cohort_table(check, periods=periods),
        ):
            assert made["difference"].abs().max() < 1e-12


# --- the actuaries' own life tables ---------------------------------------


@cache
def actuaries_tables():
    """``l(x)`` and ``d(x)`` as printed, by year, sex and age."""
    survivors = defaultdict(dict)
    deaths = defaultdict(dict)
    for code, sex in (("F", "female"), ("M", "male")):
        name = f"PerLifeTables_{code}_Hist_TR2026.csv.gz"
        with gzip.open(SOURCES / name, "rt", encoding="utf-8") as handle:
            rows = list(csv.reader(handle))
        assert rows[4][:5] == ["Year", "x", "q(x)", "l(x)", "d(x)"]
        for row in rows[5:]:
            if row and 2009 <= int(row[0]) <= 2023:
                key = int(row[0]), sex
                survivors[key][int(row[1])] = float(row[3])
                deaths[key][int(row[1])] = float(row[4])
    assert len(survivors) == 30
    return survivors, deaths


def test_realized_deaths_match_the_actuaries_life_tables():
    _, check = committed()
    _, deaths = actuaries_tables()
    bands = band_table(check, periods=[(y, y) for y in range(2009, 2024)])
    assert len(bands) == 15 * 2 * 7
    for row in bands.itertuples():
        printed = deaths[row.first_year, row.sex]
        total = sum(printed[a] for a in range(row.first_age, row.last_age + 1))
        assert abs(row.realized - total) <= 4


def test_realized_cohorts_match_the_actuaries_life_tables():
    _, check = committed()
    survivors, _ = actuaries_tables()
    cohorts = cohort_table(check)
    assert len(cohorts) == 32
    for row in cohorts.itertuples():
        share = 1.0
        for k, year in enumerate(range(row.first_year, row.last_year + 1)):
            printed = survivors[year, row.sex]
            age = row.start_age + k
            share *= printed[age + 1] / printed[age]
        assert row.realized == pytest.approx(share, abs=1e-4)


# --- the script -----------------------------------------------------------


def load_script():
    spec = importlib.util.spec_from_file_location("two_ratio_report", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_script_writes_the_same_report_twice(tmp_path):
    main = load_script().main
    first, second = tmp_path / "a.json", tmp_path / "b.json"
    main(["--out", str(first)])
    main(["--out", str(second)])
    assert first.read_bytes() == second.read_bytes()
    with pytest.raises(FileExistsError):
        main(["--out", str(first)])
    assert first.read_bytes() == second.read_bytes()

    report = json.loads(first.read_text(encoding="utf-8"))
    realized, check = committed()
    assert len(report["cells"]) == len(check.cells)
    assert len(report["bands"]) == 28
    assert len(report["life_expectancy"]) == 30
    assert len(report["cohorts"]) == 32
    assert report["sources"] == realized.sources
    assert report["file_sha256"] == {
        "tr2008": dict(tr2008.FILE_SHA256),
        "tr2026": dict(tr2026.FILE_SHA256),
    }
    assert report["standing"] == ("Report only: no threshold, no pass or fail")
    text = first.read_text(encoding="utf-8")
    assert text == json.dumps(report, indent=1, sort_keys=True) + "\n"
