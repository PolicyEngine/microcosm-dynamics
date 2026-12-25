"""From an invented print to the engine's table: every number by hand."""

from __future__ import annotations

import hashlib
import math
import random
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.mortality_ses import earnings_ratios
from populace_dynamics.mortality_ses.earnings_ratios import (
    COPY_COLUMNS,
    RELEASED_COPIES,
    RUNS,
    TABLE_COLUMNS,
    CopyRefusedError,
    engine_tables,
    parse_printed_copy,
    read_printed_copy,
    sorting_sizes,
)

AWKWARD = Path(__file__).with_name("invented_earnings_print.csv")
#: Lines above a copy's rows: T, B, U, K and the columns' names.
HEAD = 5
SEXES = ("female", "male")
EQUAL = ("0.2",) * 5
RATIOS = ("1.30", "1.15", "1.00", "0.85", "0.70")


def band(year, ages, ratios, shares=None, *, last=None, sexes=SEXES, rates=()):
    """The lines of one printed year and band, the same for each sex."""
    low, high = ages
    shares = shares or ("",) * len(ratios)
    rates = rates or ("",) * len(ratios)
    return [
        f"{year},{last or year},{sex},{low},{high},{g},{s},{p},{r},1"
        for sex in sexes
        for g, (s, p, r) in enumerate(
            zip(shares, ratios, rates, strict=True), 1
        )
    ]


def text_of(*bands, last_year=2022, born=1931, people="", kind=""):
    """A copy's text; ``people`` and ``kind`` fill the lines U and K."""
    head = [f"T,{last_year}", f"B,{born}", f"U,{people}", f"K,{kind}"]
    lines = [line for lines in bands for line in lines]
    return "\n".join([*head, ",".join(COPY_COLUMNS), *lines])


def copy_of(*bands, **head):
    return parse_printed_copy(text_of(*bands, **head), source="invented")


def number(tables, group, year, age, *, run="main", sex="female"):
    """A group's number in the row that covers this age in this very year."""
    table = tables.coefficients[run]
    row = table.loc[
        (table["dimension"] == "lifetime_earnings")
        & (table["category"] == str(group))
        & (table["year"] == year)
        & (table["sex"] == sex)
        & (table["age_lower"] <= age)
        & (table["age_upper"] >= age)
    ]
    assert len(row) == 1
    assert (table["age_lower"] <= table["age_upper"]).all()
    return row["log_relative_risk"].item()


def size(tables, group, year, age, *, run="main", sex="female"):
    table = tables.sizes[run]
    row = table.loc[
        (table["group"] == str(group))
        & (table["year"] == year)
        & (table["sex"] == sex)
        & (table["age_lower"] <= age)
        & (table["age_upper"] >= age)
    ]
    assert len(row) == 1
    return row["size"].item()


def assert_same_tables(one, other):
    assert tuple(one.coefficients) == tuple(other.coefficients)
    for run in one.coefficients:
        for kind in ("coefficients", "sizes"):
            pd.testing.assert_frame_equal(
                getattr(one, kind)[run],
                getattr(other, kind)[run],
                check_exact=True,
            )


# -- The formula -----------------------------------------------------------


def test_the_designs_worked_numbers():
    tables = engine_tables(copy_of(band(2010, (62, ""), RATIOS, EQUAL)))
    assert number(tables, 1, 2010, 62) == pytest.approx(0.2624, abs=5e-5)
    assert number(tables, 1, 2100, 90, run="growing") == pytest.approx(
        0.3767, abs=5e-5
    )
    uneven = ("0.3", "0.2", "0.2", "0.2", "0.1")
    tables = engine_tables(copy_of(band(2010, (62, ""), RATIOS, uneven)))
    assert number(tables, 1, 2010, 62) == pytest.approx(0.2041, abs=5e-5)


@pytest.mark.parametrize(
    ("kind", "expected"), [("rate", 0.2502), ("chance", 0.2624)]
)
def test_the_designs_worked_numbers_without_ratios(kind, expected):
    tables = engine_tables(
        copy_of(
            band(
                2010,
                (62, ""),
                ("",) * 5,
                EQUAL,
                rates=("130", "115", "100", "85", "70"),
            ),
            people="1000",
            kind=kind,
        )
    )
    assert number(tables, 1, 2010, 62) == pytest.approx(expected, abs=5e-5)


def test_sizes_are_divided_by_their_sum():
    rounded = copy_of(band(2010, (62, ""), ("1.5", "0.7"), ("0.501", "0.500")))
    tables = engine_tables(rounded)
    average = (0.501 * 1.5 + 0.500 * 0.7) / 1.001
    assert number(tables, 1, 2010, 70) == pytest.approx(
        math.log(1.5 / average), abs=1e-14
    )
    assert size(tables, 1, 2010, 70) == pytest.approx(0.501 / 1.001)


def test_the_studys_base_and_unit_of_size_do_not_matter():
    shares = ("30", "50", "20")
    one = engine_tables(
        copy_of(band(2010, (62, ""), ("1.2", "1.0", "0.5"), shares))
    )
    other = engine_tables(
        copy_of(
            band(
                2010, (62, ""), ("120", "100", "50"), ("0.30", "0.50", "0.20")
            )
        )
    )
    for group in (1, 2, 3):
        assert number(one, group, 2010, 80) == pytest.approx(
            number(other, group, 2010, 80), abs=1e-14
        )


def only_rates(*rates, year=2010, people="1", kind="rate"):
    """A copy without ratios: one open band of equal groups."""
    count = len(rates)
    lines = band(year, (62, ""), ("",) * count, ("1",) * count, rates=rates)
    return copy_of(lines, people=people, kind=kind)


@pytest.mark.parametrize(
    ("people", "low", "high"),
    [
        ("1", "0.30", "0.10"),
        ("100", "30", "10"),
        ("1000", "300.0", "100.0"),
        ("100000", "30000", "10000"),
    ],
)
def test_death_rates_stand_in_for_missing_ratios(people, low, high):
    as_rates = engine_tables(only_rates(low, high, people=people))
    lower, upper = 0.30 / 1.15, 0.10 / 1.05
    assert number(as_rates, 1, 2010, 62) == pytest.approx(
        math.log(lower / ((lower + upper) / 2)), abs=1e-14
    )
    # Printed chances stay as they are, but for the people they stand for.
    as_chances = engine_tables(
        only_rates(low, high, people=people, kind="chance")
    )
    assert number(as_chances, 1, 2010, 62) == pytest.approx(
        math.log(0.30 / 0.20), abs=1e-14
    )


@pytest.mark.parametrize(
    ("people", "kind", "highest", "too_high"),
    [
        # A yearly rate of 2 is the chance 1, and a rate can be above 1.
        ("1", "rate", "2.00", "2.01"),
        ("1000", "rate", "2000", "2001"),
        ("1", "chance", "1.000", "1.001"),
        ("100", "chance", "100", "101"),
    ],
)
def test_a_chance_above_1_stops_the_run(people, kind, highest, too_high):
    head = {"people": people, "kind": kind}
    assert only_rates(highest, "0.5", **head)
    with pytest.raises(ValueError, match="chance above 1.*lines U and K"):
        only_rates(too_high, "0.5", **head)
    # Also where ratios are printed and the rates only serve as a check.
    ratios = ("1.2", "0.8")
    one = band(2010, (62, ""), ratios, rates=("0.1", "0.1"))
    other = band(2015, (62, ""), ratios, rates=("0.1", too_high))
    assert copy_of(one, **head)
    with pytest.raises(ValueError, match="chance above 1"):
        copy_of(one, other, **head)


def test_what_a_wrong_line_u_or_k_would_do(monkeypatch):
    """The two wrong tables that need a print without ratios."""
    rates = ("6500", "5750", "5000", "4250", "3500")
    right = engine_tables(only_rates(*rates, people="100000"))
    assert number(right, 1, 2010, 62) == pytest.approx(0.2561, abs=5e-5)
    with pytest.raises(ValueError, match="chance above 1"):
        only_rates(*rates, people="1")
    # The first of them exists only with the stop switched off.
    monkeypatch.setattr(earnings_ratios, "_HIGHEST_CHANCE", math.inf)
    wrong = engine_tables(only_rates(*rates, people="1"))
    assert number(wrong, 1, 2010, 62) == pytest.approx(0.0001, abs=5e-5)
    monkeypatch.undo()
    # Chances turned into chances a second time pass the stop.
    chances = ("0.26", "0.23", "0.20", "0.17", "0.14")
    right = engine_tables(only_rates(*chances, kind="chance"))
    assert number(right, 1, 2010, 62) == pytest.approx(0.2624, abs=5e-5)
    wrong = engine_tables(only_rates(*chances, kind="rate"))
    assert number(wrong, 1, 2010, 62) == pytest.approx(0.2392, abs=5e-5)


def test_one_printed_ratio_keeps_the_rates_out():
    tables = engine_tables(
        copy_of(
            band(
                2010,
                (62, 69),
                ("1.5", "0.5"),
                ("0.5", "0.5"),
                rates=("0.02", "0.01"),
            ),
            band(
                2010,
                (70, ""),
                ("", "0.5"),
                ("0.5", "0.5"),
                rates=("0.09", "0.01"),
            ),
            people="1",
            kind="rate",
        )
    )
    assert number(tables, 1, 2010, 75) == pytest.approx(math.log(1.5))


def test_a_zero_under_ratio_is_a_number_and_keeps_the_rates_out():
    head = {"people": "1", "kind": "rate"}
    rates = ("0.3", "0.1")
    assert engine_tables(
        copy_of(band(2010, (62, ""), ("-", "*"), rates=rates), **head)
    )
    copy = copy_of(band(2010, (62, ""), ("0", "-"), rates=rates), **head)
    with pytest.raises(ValueError, match="no year is printed in full"):
        engine_tables(copy)


def test_ratios_for_one_sex_keep_the_other_sexs_rates_out():
    copy = copy_of(
        band(2010, (62, ""), ("1.4", "0.6"), sexes=["female"]),
        band(2010, (62, ""), ("", ""), rates=("0.03", "0.02"), sexes=["male"]),
        people="1",
        kind="rate",
    )
    with pytest.raises(ValueError, match="for sex male"):
        engine_tables(copy)


# -- Blanks and zeros ------------------------------------------------------


DASHES = "-\u2010\u2011\u2012\u2013\u2014\u2015\u2212"


@pytest.mark.parametrize(
    "gap", ["", "0", "0.00", *DASHES, "--", "*", "**", "-*", "*\u2014*"]
)
def test_a_gap_takes_the_younger_bands_value_times_the_quotient(gap):
    shares = ("0.5", "0.3", "0.2")
    tables = engine_tables(
        copy_of(
            band(2010, (62, 69), ("1.6", "1.0", "0.4"), ("0.2", "0.2", "0.6")),
            band(2010, (70, 74), (gap, "0.9", "0.6"), shares),
            band(2010, (75, ""), ("1.1", "1.0", "0.8"), shares),
        )
    )
    # Both averages use the sizes of the band with the gap.
    quotient = (0.3 * 0.9 + 0.2 * 0.6) / (0.3 * 1.0 + 0.2 * 0.4)
    value = 1.6 * quotient
    average = 0.5 * value + 0.3 * 0.9 + 0.2 * 0.6
    assert number(tables, 1, 2010, 72) == pytest.approx(
        math.log(value / average), abs=1e-14
    )


def test_a_missing_row_is_a_blank():
    shares = ("0.5", "0.3", "0.2")
    young = band(2010, (62, 69), ("1.6", "1.0", "0.4"), shares)
    old = band(2010, (70, ""), ("-", "0.9", "0.6"), ("*", "0.3", "0.2"))
    full = engine_tables(copy_of(young, old))
    rows = [line for line in old if ",70,,1," not in line]
    assert len(rows) == len(old) - 2
    short = engine_tables(copy_of(young, rows))
    assert_same_tables(full, short)
    # A dash for a size is a blank, too: it comes from the younger band.
    assert size(full, 1, 2010, 75) == pytest.approx(0.5)


@pytest.mark.parametrize("mark", ["-*", "**", "--", DASHES + "*"])
def test_dashes_and_stars_are_blanks_in_every_column(mark):
    def tables(gap):
        young = band(
            2010, (62, 69), ("1.6", "1.0"), ("0.6", "0.4"), rates=(gap, gap)
        )
        old = band(2010, (70, ""), (gap, "0.9"), (gap, "0.4"))
        return engine_tables(copy_of(young, old))

    # Without a number under rate, the lines U and K stay empty.
    assert_same_tables(tables(mark), tables(""))


def test_sizes_are_filled_before_blanks():
    tables = engine_tables(
        copy_of(
            band(2010, (62, 69), ("1.6", "1.0", "0.4"), ("0.3", "0.4", "0.3")),
            band(2010, (70, ""), ("", "0.9", "0.6"), ("0.2", "", "0.4")),
        )
    )
    # The missing size is 0.4, so the quotient weighs the groups equally.
    value = 1.6 * (0.9 + 0.6) / (1.0 + 0.4)
    average = 0.2 * value + 0.4 * 0.9 + 0.4 * 0.6
    assert number(tables, 1, 2010, 72) == pytest.approx(
        math.log(value / average), abs=1e-14
    )


def test_a_gap_in_the_youngest_band_takes_the_next_older():
    half = ("0.5", "0.5")
    tables = engine_tables(
        copy_of(
            band(2010, (62, 69), ("", "0.8"), half),
            band(2010, (70, 74), ("", "0.9"), half),
            band(2010, (75, ""), ("1.2", "1.0"), half),
        )
    )
    # The band between has no value of its own, so it lends none.
    value = 1.2 * 0.8 / 1.0
    assert number(tables, 1, 2010, 65) == pytest.approx(
        math.log(value / ((value + 0.8) / 2)), abs=1e-14
    )


def test_a_group_blank_in_two_bands_in_a_row_takes_the_printed_value():
    tables = engine_tables(
        copy_of(
            band(
                2010, (62, 64), ("1.40", "1.00", "0.60"), ("0.5", "0.3", "0.2")
            ),
            band(2010, (65, 69), ("", "1.05", "0.80"), ("0.3", "0.3", "0.4")),
            band(2010, (70, ""), ("", "1.02", "0.90"), ("0.4", "0.3", "0.3")),
        )
    )
    # From 62-64 both times: what was filled in at 65-69 isn't printed.
    young = 1.40 * (0.3 * 1.05 + 0.4 * 0.80) / (0.3 * 1.00 + 0.4 * 0.60)
    old = 1.40 * (1.02 + 0.90) / (1.00 + 0.60)
    for age, value, others in (
        (65, young, (0.3, 0.3 * 1.05 + 0.4 * 0.80)),
        (75, old, (0.4, 0.3 * 1.02 + 0.3 * 0.90)),
    ):
        average = others[0] * value + others[1]
        assert number(tables, 1, 2010, age) == pytest.approx(
            math.log(value / average), abs=1e-14
        )
    assert number(tables, 1, 2010, 75) == pytest.approx(0.2973, abs=5e-5)


def test_only_printed_groups_enter_the_quotient():
    tables = engine_tables(
        copy_of(
            band(
                2010, (62, 64), ("1.40", "1.00", "0.60"), ("0.5", "0.3", "0.2")
            ),
            band(2010, (65, 69), ("", "1.10", "0.90"), ("0.3", "0.3", "0.4")),
            band(2010, (70, ""), ("", "", "0.75"), ("0.4", "0.3", "0.3")),
        )
    )
    # Two blanks from two bands: each shares only the third group with 70.
    first, second = 1.40 * 0.75 / 0.60, 1.10 * 0.75 / 0.90
    average = 0.4 * first + 0.3 * second + 0.3 * 0.75
    for group, value in ((1, first), (2, second), (3, 0.75)):
        assert number(tables, group, 2010, 75) == pytest.approx(
            math.log(value / average), abs=1e-14
        )


def test_sizes_that_add_to_zero_stop_the_run():
    copy = copy_of(
        band(2010, (62, 64), ("1.40", "1.00", ""), ("0.5", "0.3", "0.2")),
        band(2010, (65, ""), ("1.20", "1.00", "0.80"), ("0", "0.0", "0.000")),
    )
    with pytest.raises(ValueError, match="add to zero"):
        engine_tables(copy)


#: From 65 on, the only group that both bands print has the size 0.
YOUNG = (("1.40", "1.00", ""), ("0.5", "0.3", "0.2"))
OLD = (("1.20", "", "0.80"), ("0", "0.5", "0.5"))


def test_between_ratios_a_shared_group_of_size_zero_does_not_count():
    tables = engine_tables(
        copy_of(band(2010, (62, 64), *YOUNG), band(2010, (65, ""), *OLD))
    )
    # At 62-64 that group has a size, so there it does count.
    for age, expected in (
        (62, (0.1653, -0.1711, -0.2401)),
        (65, (0.2877, 0.1054, -0.1178)),
    ):
        for group, value in enumerate(expected, 1):
            assert number(tables, group, 2010, age) == pytest.approx(
                value, abs=5e-5
            )


def without_ratios(year, ages, rates, shares, **more):
    """A band that prints rates or chances and no ratios."""
    blanks = ("",) * len(rates)
    return band(year, ages, blanks, shares, rates=rates, **more)


@pytest.mark.parametrize("kind", ["rate", "chance"])
@pytest.mark.parametrize(
    ("people", "bands", "message"),
    [
        (
            "100",
            [
                without_ratios(2010, (62, 64), *YOUNG),
                without_ratios(2010, (65, ""), *OLD),
            ],
            "female, 2010, the band from age 65, group 2:",
        ),
        (
            "1",
            [
                without_ratios(2010, (62, 64), ("0.015", ""), ("1", "1")),
                without_ratios(2010, (65, ""), ("", "0.060"), ("1", "1")),
            ],
            "female, 2010, the band from age 62, group 2:",
        ),
        (
            # Women print every number, and men in 2010.
            "1",
            [
                without_ratios(2010, (62, ""), ("0.03", "0.02"), ("1", "1")),
                without_ratios(
                    2014,
                    (62, ""),
                    ("0.03", "0.02"),
                    ("1", "1"),
                    sexes=["female"],
                ),
                without_ratios(
                    2014, (62, 74), ("0.02", "-"), ("1", "1"), sexes=["male"]
                ),
                without_ratios(
                    2014, (75, ""), ("*", "0.05"), ("1", "1"), sexes=["male"]
                ),
            ],
            "male, 2014, the band from age 62, group 2:",
        ),
    ],
)
def test_between_rates_or_chances_a_missing_quotient_stops_the_run(
    kind, people, bands, message
):
    """Rates rise with age, so a quotient of 1 would carry a level over."""
    copy = copy_of(*bands, people=people, kind=kind)
    with pytest.raises(ValueError, match=f"^{message}"):
        engine_tables(copy)


@pytest.mark.parametrize("rates", [False, True])
def test_between_ratios_the_quotient_without_a_shared_group_is_one(rates):
    half = ("0.5", "0.5")
    young, old, head = (), (), {}
    if rates:
        # Rates beside the ratios change nothing, and nothing stops.
        young, old = ("0.02", ""), ("", "0.09")
        head = {"people": "1", "kind": "rate"}
    tables = engine_tables(
        copy_of(
            band(2010, (62, 69), ("1.4", ""), half, rates=young),
            band(2010, (70, ""), ("", "0.5"), half, rates=old),
            **head,
        )
    )
    expected = math.log(1.4 / ((1.4 + 0.5) / 2))
    assert number(tables, 1, 2010, 65) == pytest.approx(expected)
    assert number(tables, 1, 2010, 75) == pytest.approx(expected)


def test_a_year_that_lacks_a_group_is_not_printed_for_that_sex_only():
    half = ("0.5", "0.5")
    tables = engine_tables(
        copy_of(
            band(2010, (62, ""), ("1.4", "0.6"), half),
            band(2015, (62, ""), ("", "0.7"), half, sexes=["male"]),
            band(2015, (62, ""), ("1.2", "0.8"), half, sexes=["female"]),
        )
    )
    # The year stands in the table for both, since women have it.
    assert number(tables, 1, 2015, 70) == pytest.approx(math.log(1.2))
    assert number(tables, 1, 2015, 70, sex="male") == pytest.approx(
        math.log(1.4)
    )


def test_a_band_without_values_counts_as_not_printed():
    half, ratios = ("0.5", "0.5"), ("1.4", "0.6")
    young = band(2010, (62, 64), ratios, half)
    middle = band(2010, (65, 69), ("0.0", ""), ("0.9", "0.1"))
    old = band(2010, (70, 74), ("1.2", "0.8"))
    top = band(2010, (75, ""), ("-", "*"), ("0.8", "0.2"))
    later = [
        band(2014, (62, 67), ("1.3", "0.7"), ("0.6", "0.4")),
        band(2014, (68, ""), ("1.1", "0.9"), ("0.7", "0.3")),
    ]
    dashes = engine_tables(copy_of(young, middle, old, top, *later))
    # Its ages take the next printed year's number and size.
    for age, low, share in (
        (64, 1.4, 0.5),
        (65, 1.3, 0.6),
        (67, 1.3, 0.6),
        (68, 1.1, 0.7),
        (69, 1.1, 0.7),
        (74, 1.2, 0.5),
        (75, 1.1, 0.7),
    ):
        average = share * low + (1 - share) * (2 - low)
        assert number(dashes, 1, 2010, age) == pytest.approx(
            math.log(low / average), abs=1e-14
        )
        # Nor do its sizes serve the band of 70 to 74, which has none.
        assert size(dashes, 1, 2010, age) == pytest.approx(share)
    # Rows of dashes and no rows at all give the same.
    assert_same_tables(dashes, engine_tables(copy_of(young, old, *later)))


def test_a_band_without_values_for_one_sex_stays_for_the_other():
    half = ("0.5", "0.5")
    tables = engine_tables(
        copy_of(
            band(2010, (62, 69), ("1.4", "0.6"), half),
            band(2010, (70, ""), ("", ""), half, sexes=["male"]),
            band(2010, (70, ""), ("1.2", "0.8"), half, sexes=["female"]),
        )
    )
    assert number(tables, 1, 2010, 75) == pytest.approx(math.log(1.2))
    assert number(tables, 1, 2010, 75, sex="male") == pytest.approx(
        math.log(1.4)
    )


def test_a_year_that_lacks_a_group_lends_no_size():
    ratios = ("1.4", "0.6")
    tables = engine_tables(
        copy_of(
            band(2010, (62, ""), ratios, ("0.3", "0.7")),
            band(2015, (62, ""), ("1.9", ""), ("0.9", "0.1")),
            band(2016, (62, ""), ratios),
        )
    )
    assert size(tables, 1, 2016, 70) == pytest.approx(0.3)


def test_a_year_printed_for_neither_sex_is_not_listed():
    half = ("0.5", "0.5")
    tables = engine_tables(
        copy_of(
            band(2010, (62, ""), ("1.4", "0.6"), half),
            band(2015, (62, ""), ("", "0.7"), half),
        )
    )
    assert set(tables.coefficients["main"]["year"]) == {2010}


# -- Missing sizes ---------------------------------------------------------


def test_a_missing_size_comes_from_the_younger_band_then_the_older():
    ratios = ("1.4", "0.6")
    tables = engine_tables(
        copy_of(
            band(2010, (62, 64), ratios, ("", "0.5")),
            band(2010, (65, 69), ratios, ("0.3", "0.7")),
            band(2010, (70, 74), ratios, ("", "0.9")),
            band(2010, (75, ""), ratios, ("0.4", "0.6")),
        )
    )
    # It comes over as printed; only then is the band divided by its sum.
    assert size(tables, 1, 2010, 63) == pytest.approx(0.3 / 0.8)
    assert size(tables, 1, 2010, 72) == pytest.approx(0.3 / 1.2)


def test_a_year_without_sizes_takes_the_nearest_the_earlier_of_two():
    ratios = ("1.4", "0.6")
    tables = engine_tables(
        copy_of(
            band(2010, (62, 69), ratios, ("0.1", "0.9")),
            band(2010, (70, ""), ratios, ("0.2", "0.8")),
            band(2013, (60, 64), ratios),
            band(2013, (65, ""), ratios),
            band(2016, (62, 74), ratios, ("0.6", "0.4")),
            band(2016, (75, ""), ratios, ("0.7", "0.3")),
            band(2017, (62, 64), ratios),
            band(2017, (65, 74), ratios),
            band(2017, (75, ""), ratios),
        )
    )
    assert size(tables, 1, 2013, 63) == pytest.approx(0.1)
    # The band over there that holds this band's youngest age.
    assert size(tables, 1, 2013, 72) == pytest.approx(0.1)
    assert size(tables, 1, 2017, 70) == pytest.approx(0.6)
    assert size(tables, 1, 2017, 80) == pytest.approx(0.7)


def test_a_size_from_another_year_starts_at_the_same_first_age():
    ratios = ("1.4", "0.6")
    tables = engine_tables(
        copy_of(
            band(2010, (62, 64), ratios, ("0.1", "0.9")),
            band(2010, (65, 69), ratios, ("0.2", "0.8")),
            band(2010, (70, 74), ratios, ("", "0.5")),
            band(2010, (75, ""), ratios, ("0.4", "0.6")),
            band(2015, (62, 64), ratios),
            band(2015, (65, 69), ratios),
            band(2015, (70, 74), ratios),
            band(2015, (75, 77), ratios),
            band(2015, (78, ""), ratios),
        )
    )
    # The band that begins at the same age; without a size there or without
    # such a band, the next younger one.
    for age, share in ((62, 0.1), (65, 0.2), (75, 0.4), (78, 0.4)):
        assert size(tables, 1, 2015, age) == pytest.approx(share)
    assert size(tables, 1, 2015, 70) == pytest.approx(0.2 / 0.7)


def test_a_size_from_another_year_comes_from_an_older_band_last():
    ratios = ("1.4", "0.6")
    tables = engine_tables(
        copy_of(
            band(2010, (62, 64), ratios, ("", "0.5")),
            band(2010, (65, 69), ratios, ("0.2", "0.8")),
            band(2010, (70, ""), ratios, ("0.3", "0.7")),
            band(2015, (62, ""), ratios, ("", "0.8")),
            band(2015, (60, 61), ratios, ("", "0.8")),
        )
    )
    # From the nearest older band of 2010, not from the oldest.
    assert size(tables, 1, 2015, 70) == pytest.approx(0.2)


def test_a_group_without_a_size_in_any_year_makes_all_equal():
    ratios = ("1.4", "1.0", "0.6")
    tables = engine_tables(
        copy_of(
            band(2010, (62, ""), ratios, ("0.5", "", "0.2"), sexes=["male"]),
            band(
                2010, (62, ""), ratios, ("0.5", "0.3", "0.2"), sexes=SEXES[:1]
            ),
        )
    )
    # For that sex alone, and also where the other groups have sizes.
    for group, share in ((1, 0.5), (2, 0.3), (3, 0.2)):
        assert size(tables, group, 2010, 70) == pytest.approx(share)
        assert size(tables, group, 2010, 70, sex="male") == pytest.approx(
            1 / 3
        )


def test_without_any_size_the_groups_are_equal():
    tables = engine_tables(copy_of(band(2010, (62, ""), RATIOS)))
    assert number(tables, 1, 2010, 62) == pytest.approx(math.log(1.3))
    assert size(tables, 5, 2010, 62) == pytest.approx(0.2)


# -- Ages ------------------------------------------------------------------


def test_the_first_band_is_cut_at_62_or_reaches_down_to_it():
    half = ("0.5", "0.5")
    for first in (60, 65):
        tables = engine_tables(
            copy_of(
                band(2010, (first, 69), ("1.4", "0.6"), half),
                band(2010, (70, ""), ("1.2", "0.8"), half),
            )
        )
        assert number(tables, 1, 2010, 61) == 0
        assert number(tables, 1, 2010, 62) == pytest.approx(math.log(1.4))
        assert number(tables, 1, 2010, 69) == pytest.approx(math.log(1.4))
        assert number(tables, 1, 2010, 70) == pytest.approx(math.log(1.2))


def test_ages_past_the_last_band_borrow_step_by_step_from_later_years():
    half = ("0.5", "0.5")
    tables = engine_tables(
        copy_of(
            band(2010, (62, ""), ("1.9", "0.1"), half),
            band(2014, (62, ""), ("1.7", "0.3"), half),
            band(2020, (62, 84), ("1.5", "0.5"), ("0.6", "0.4")),
            band(2020, (85, 89), ("1.3", "0.7"), half),
        )
    )
    # Born in 1931 or later: at most 78 in 2010 and 82 in 2014.
    past = math.log(1.5 / (0.6 * 1.5 + 0.4 * 0.5))
    expected = {
        2010: {78: 1.9, 79: 1.7, 82: 1.7, 83: past, 85: 1.3, 120: 1.3},
        2014: {78: 1.7, 82: 1.7, 83: past, 85: 1.3},
        2020: {62: past, 84: past, 85: 1.3, 120: 1.3},
    }
    for year, ages in expected.items():
        for age, value in ages.items():
            value = value if value == past else math.log(value)
            assert number(tables, 1, year, age) == pytest.approx(value)
    # The size comes along with the number.
    assert size(tables, 1, 2010, 84) == pytest.approx(0.6)


def test_an_open_band_of_several_years_ends_with_the_last_years_oldest():
    half = ("0.5", "0.5")
    tables = engine_tables(
        copy_of(
            band(2010, (62, ""), ("1.9", "0.1"), half, last=2013),
            band(2020, (62, ""), ("1.5", "0.5"), half),
        )
    )
    # Born in 1931 or later: 81 in 2013, the last year of the first print.
    assert number(tables, 1, 2010, 81) == pytest.approx(math.log(1.9))
    assert number(tables, 1, 2010, 82) == pytest.approx(math.log(1.5))


def test_ages_in_a_gap_borrow_step_by_step_from_later_years():
    half = ("0.5", "0.5")
    tables = engine_tables(
        copy_of(
            band(2010, (62, 64), ("1.9", "0.1"), half),
            band(2010, (75, ""), ("1.8", "0.2"), half),
            band(2014, (62, 69), ("1.7", "0.3"), half),
            band(2014, (75, ""), ("1.6", "0.4"), half),
            band(2020, (62, 71), ("1.5", "0.5"), half),
            band(2020, (72, ""), ("1.4", "0.6"), ("0.6", "0.4")),
        )
    )
    last = math.log(1.4 / (0.6 * 1.4 + 0.4 * 0.6))
    expected = {64: 1.9, 65: 1.7, 69: 1.7, 70: 1.5, 71: 1.5, 75: 1.8}
    for age, value in expected.items():
        assert number(tables, 1, 2010, age) == pytest.approx(math.log(value))
    for year in (2010, 2014):
        for age in (72, 74):
            assert number(tables, 1, year, age) == pytest.approx(last)
            assert size(tables, 1, year, age) == pytest.approx(0.6)
    # The ages past both bands come from 2020 as well.
    assert number(tables, 1, 2014, 82) == pytest.approx(math.log(1.6))
    assert number(tables, 1, 2014, 83) == pytest.approx(last)


def test_a_later_band_across_the_border_of_two_bands_adds_nothing():
    half = ("0.5", "0.5")
    tables = engine_tables(
        copy_of(
            band(2010, (62, 64), ("1.9", "0.1"), half),
            band(2010, (65, 69), ("1.8", "0.2"), half),
            band(2020, (62, ""), ("1.7", "0.3"), half),
        )
    )
    table = tables.coefficients["main"]
    ages = table.loc[
        (table["year"] == 2010)
        & (table["category"] == "1")
        & (table["sex"] == "female"),
        ["age_lower", "age_upper"],
    ]
    assert ages.to_numpy().tolist() == [
        [0, 61],
        [62, 64],
        [65, 69],
        [70, 120],
    ]


def test_in_the_last_printed_year_each_band_reaches_up_to_the_next():
    half = ("0.5", "0.5")
    tables = engine_tables(
        copy_of(
            band(2010, (62, 64), ("1.9", "0.1"), half),
            band(2010, (70, 74), ("1.8", "0.2"), half),
            band(2010, (80, 84), ("1.7", "0.3"), half),
        )
    )
    for run in ("main", "growing"):
        year = 2010 if run == "main" else 2100
        power = 1.0 if run == "main" else 1.5
        for ages, low in (((62, 69), 1.9), ((70, 79), 1.8), ((80, 120), 1.7)):
            value, other = low**power, (2 - low) ** power
            for age in ages:
                assert number(tables, 1, year, age, run=run) == pytest.approx(
                    math.log(value / ((value + other) / 2)), abs=1e-14
                )


def test_an_open_band_does_not_end_before_its_first_age():
    half = ("0.5", "0.5")
    tables = engine_tables(
        copy_of(
            band(2010, (62, 84), ("1.4", "0.6"), half),
            band(2010, (85, ""), ("1.1", "0.9"), half),
            band(2020, (62, ""), ("1.2", "0.8"), half),
        )
    )
    # Nobody whom the study counts is 85 in 2010, but it prints the band.
    assert number(tables, 1, 2010, 84) == pytest.approx(math.log(1.4))
    assert number(tables, 1, 2010, 85) == pytest.approx(math.log(1.1))
    assert number(tables, 1, 2010, 86) == pytest.approx(math.log(1.2))


def test_an_open_band_never_passes_age_120():
    half = ("0.5", "0.5")
    tables = engine_tables(
        copy_of(
            band(2010, (62, ""), ("1.4", "0.6"), half),
            band(2020, (62, ""), ("1.2", "0.8"), half),
            born=1880,
        )
    )
    assert number(tables, 1, 2010, 120) == pytest.approx(math.log(1.4))
    assert tables.coefficients["main"]["age_upper"].max() == 120


def test_a_band_that_ends_before_62_only_lends():
    copy = copy_of(
        band(2010, (55, 61), ("1.8", "0.9"), ("0.9", "0.1")),
        band(2010, (62, ""), ("", "0.6"), ("0.4", "0.6")),
    )
    tables = engine_tables(copy)
    value = 1.8 * 0.6 / 0.9
    assert number(tables, 1, 2010, 61) == 0
    assert number(tables, 1, 2010, 62) == pytest.approx(
        math.log(value / (0.4 * value + 0.6 * 0.6))
    )
    sizes = sorting_sizes(copy)["size"].tolist()
    assert sizes == pytest.approx([0.4, 0.6, 0.4, 0.6])
    # Nor does it fill a gap: the first band from 62 on reaches down to it.
    half = ("0.5", "0.5")
    tables = engine_tables(
        copy_of(
            band(2010, (55, 61), ("1.8", "0.2"), half),
            band(2010, (62, 64), ("", ""), half),
            band(2010, (65, ""), ("1.4", "0.6"), half),
            band(2015, (62, ""), ("1.2", "0.8"), half),
        )
    )
    assert number(tables, 1, 2010, 62) == pytest.approx(math.log(1.4))


def test_a_year_that_prints_only_ages_below_62():
    half = ("0.5", "0.5")
    young = band(2010, (55, 61), ("1.8", "0.2"), half)
    later = band(2015, (62, ""), ("1.2", "0.8"), half)
    tables = engine_tables(copy_of(young, later))
    assert number(tables, 1, 2010, 62) == pytest.approx(math.log(1.2))
    # With no later print, the last band reaches up to 120.
    tables = engine_tables(copy_of(young))
    for age, expected in (
        (61, 0.0),
        (62, math.log(1.8)),
        (120, math.log(1.8)),
    ):
        assert number(tables, 1, 2010, age) == pytest.approx(expected)


def test_an_open_band_that_ends_before_62_only_lends():
    half = ("0.5", "0.5")
    tables = engine_tables(
        copy_of(
            band(2005, (60, ""), ("1.8", "0.2"), half),
            band(2015, (62, ""), ("1.2", "0.8"), half),
            born=1950,
        )
    )
    # The oldest whom the study counts are 54 in 2005, so the band ends at
    # 60, and in 2010 everybody from 62 on takes the numbers of 2015.
    for age in (62, 80, 120):
        assert number(tables, 1, 2010, age) == pytest.approx(math.log(1.2))


def test_sorting_sizes_where_no_band_reaches_62_are_the_last_bands():
    ratios = ("1.4", "0.6")
    copy = copy_of(
        band(2010, (50, 54), ratios, ("0.9", "0.1")),
        band(2010, (55, 61), ratios, ("0.3", "0.7")),
        band(2015, (62, ""), ratios, ("0.5", "0.5")),
    )
    sizes = sorting_sizes(copy)
    assert sizes.loc[sizes["year"] == 2010, "size"].tolist() == pytest.approx(
        [0.3, 0.7] * 2
    )


# -- Years and runs --------------------------------------------------------


def test_2010_takes_the_last_print_up_to_then_or_else_the_first_after():
    half = ("0.5", "0.5")
    tables = engine_tables(
        copy_of(
            band(2004, (62, ""), ("1.9", "0.1"), half, sexes=["female"]),
            band(2008, (62, ""), ("1.8", "0.2"), half, sexes=["female"]),
            band(2012, (62, ""), ("1.4", "0.6"), half, last=2015),
            band(2017, (62, ""), ("1.2", "0.8"), half, sexes=["male"]),
        )
    )
    assert set(tables.coefficients["main"]["year"]) == {2010, 2012, 2017}
    assert number(tables, 1, 2010, 70) == pytest.approx(math.log(1.8))
    assert number(tables, 1, 2010, 70, sex="male") == pytest.approx(
        math.log(1.4)
    )
    # Several years printed together count from their first.
    assert number(tables, 1, 2012, 70) == pytest.approx(math.log(1.4))
    assert number(tables, 1, 2017, 70) == pytest.approx(math.log(1.4))


def test_growing_and_shrinking_start_after_the_studys_last_year():
    half = ("0.5", "0.5")
    tables = engine_tables(
        copy_of(
            band(2010, (62, ""), ("1.6", "0.8"), half),
            band(2018, (62, ""), ("1.4", "0.6"), half, last=2020),
        )
    )
    for run, sign in (("growing", 1), ("shrinking", -1)):
        years = sorted(set(tables.coefficients[run]["year"]))
        assert years == [2010, 2018, *range(2023, 2101)]
        assert number(tables, 1, 2018, 70, run=run) == pytest.approx(
            math.log(1.4)
        )
        for year in (2023, 2061, 2100):
            power = 1 + sign * 0.5 * (year - 2022) / 78
            low, high = 1.4**power, 0.6**power
            assert number(tables, 1, year, 100, run=run) == pytest.approx(
                math.log(low / ((low + high) / 2)), abs=1e-14
            )


def test_the_run_before_the_pandemic_knows_nothing_of_later_prints():
    ratios = ("1.4", "0.6")
    tables = engine_tables(
        copy_of(
            band(2010, (62, 74), ratios, ("0.5", "0.5")),
            band(2010, (75, ""), ("1.3", "0.7"), ("0.5", "0.5")),
            band(2017, (62, ""), ("1.2", "0.8")),
            band(2018, (62, ""), ("1.9", "0.1"), ("0.1", "0.9"), last=2020),
        )
    )
    run = "before_pandemic"
    assert set(tables.coefficients[run]["year"]) == {2010, 2017}
    assert number(tables, 1, 2010, 120, run=run) == pytest.approx(
        math.log(1.2)
    )
    # The nearest size overall stands in 2018, which doesn't count here.
    assert size(tables, 1, 2017, 70, run=run) == pytest.approx(0.5)
    assert size(tables, 1, 2017, 70) == pytest.approx(0.1)
    assert not tables.left_out


def test_without_an_early_print_that_run_is_left_out_and_said_so():
    tables = engine_tables(
        copy_of(band(2019, (62, ""), RATIOS, EQUAL, last=2021))
    )
    assert set(tables.coefficients) == set(RUNS) - {"before_pandemic"}
    assert "left out" in tables.left_out["before_pandemic"]


def test_one_sex_without_an_early_print_is_enough_to_leave_it_out():
    tables = engine_tables(
        copy_of(
            band(2015, (62, ""), ("1.4", "0.6"), sexes=["female"]),
            band(2015, (62, ""), ("1.4", "-"), sexes=["male"]),
            band(2021, (62, ""), ("1.4", "0.6")),
        )
    )
    assert "before_pandemic" not in tables.coefficients
    assert "sex male" in tables.left_out["before_pandemic"]


def test_the_run_before_the_pandemic_has_its_own_last_year():
    half = ("0.5", "0.5")
    tables = engine_tables(
        copy_of(
            band(2016, (62, 64), ("1.4", "0.6"), half),
            band(2016, (70, 74), ("1.3", "0.7"), half),
            band(2021, (62, ""), ("1.2", "0.8"), half),
        )
    )
    # 2021 lends its ages to 2016 in the main run, but not in this one.
    for age, main, early in ((65, 1.2, 1.4), (80, 1.2, 1.3)):
        assert number(tables, 1, 2016, age) == pytest.approx(math.log(main))
        assert number(
            tables, 1, 2016, age, run="before_pandemic"
        ) == pytest.approx(math.log(early))


# -- The awkward print as a whole ------------------------------------------


@pytest.fixture(scope="module")
def awkward():
    return read_printed_copy(AWKWARD, source="invented")


@pytest.fixture(scope="module")
def awkward_tables(awkward):
    return engine_tables(awkward)


def test_groups_average_one_at_every_age_in_every_run(awkward_tables):
    assert tuple(awkward_tables.coefficients) == RUNS
    for run in RUNS:
        sizes = awkward_tables.sizes[run]
        cell = ["year", "sex", "age_lower", "age_upper"]
        numbers = awkward_tables.coefficients[run]
        numbers = numbers.loc[numbers["dimension"] == "lifetime_earnings"]
        numbers = numbers.rename(columns={"category": "group"})
        both = sizes.merge(numbers, on=[*cell, "group"], validate="1:1")
        assert len(both) == len(sizes)
        both["part"] = both["size"] * np.exp(both["log_relative_risk"])
        sums = both.groupby(cell)[["size", "part"]].sum()
        np.testing.assert_allclose(sums, 1.0, rtol=0, atol=1e-14)


def test_every_category_covers_every_age_once(awkward_tables):
    for table in awkward_tables.coefficients.values():
        assert tuple(table.columns) == TABLE_COLUMNS
        keys = ["year", "dimension", "category", "sex"]
        for _, rows in table.groupby(keys):
            rows = rows.sort_values("age_lower")
            lower, upper = rows["age_lower"], rows["age_upper"]
            assert lower.iloc[0] == 0 and upper.iloc[-1] == 120
            assert (lower <= upper).all()
            assert (lower.to_numpy()[1:] == upper.to_numpy()[:-1] + 1).all()
        plain = table["category"].isin(["none", "not_modeled"])
        young = table["age_upper"] < 62
        assert (table.loc[plain | young, "log_relative_risk"] == 0).all()
        assert table.groupby(keys).ngroups == 8 * 2 * table["year"].nunique()


def test_a_shuffled_copy_gives_the_same_tables(awkward, awkward_tables):
    lines = AWKWARD.read_text().splitlines()
    rows = lines[HEAD:]
    random.Random(3).shuffle(rows)
    shuffled = parse_printed_copy(
        "\n".join([*lines[:HEAD], *rows]), source="invented"
    )
    assert_same_tables(engine_tables(shuffled), awkward_tables)
    pd.testing.assert_frame_equal(
        sorting_sizes(shuffled), sorting_sizes(awkward), check_exact=True
    )


@pytest.mark.parametrize(
    ("people", "kind"), [(100000, "rate"), (1, "chance"), (100, "chance")]
)
def test_rates_or_chances_in_place_of_ratios(awkward_tables, people, kind):
    """The same print without ratios gives the same tables."""
    lines = AWKWARD.read_text().splitlines()
    head = [*lines[:2], f"U,{people}", f"K,{kind}", lines[HEAD - 1]]
    rows = []
    for line in lines[HEAD:]:
        cell = dict(zip(COPY_COLUMNS, line.split(","), strict=True))
        if cell["ratio"] not in ("", "-"):
            # An invented chance for everybody of this band and sex.
            level = 0.01 * 1.09 ** (int(cell["age_lower"]) - 60)
            chance = float(cell["ratio"]) * level
            value = chance / (1 - chance / 2) if kind == "rate" else chance
            cell["rate"] = f"{value * people:.17f}"
        cell["ratio"] = ""
        rows.append(",".join(cell.values()))
    copy = parse_printed_copy("\n".join([*head, *rows]), source="invented")
    again = engine_tables(copy)
    for run in RUNS:
        pd.testing.assert_frame_equal(
            again.coefficients[run],
            awkward_tables.coefficients[run],
            check_exact=False,
            rtol=0,
            atol=1e-10,
        )
        pd.testing.assert_frame_equal(
            again.sizes[run], awkward_tables.sizes[run], check_exact=True
        )


def test_the_awkward_prints_two_blank_bands(awkward, awkward_tables):
    blank = {
        (row.year, row.sex, row.age_lower)
        for row in awkward.rows
        if not row.ratio
    }
    # One between two others, for women only, and one at the top.
    assert (2018, "female", 70) in blank
    assert {(2018, "female", 85), (2018, "male", 85)} <= blank
    for sex, age in (("female", 72), ("female", 85), ("male", 88)):
        for group in range(1, 6):
            assert number(awkward_tables, group, 2018, age, sex=sex) == number(
                awkward_tables, group, 2020, age, sex=sex
            )


def test_sorting_sizes_skip_a_youngest_band_without_values():
    ratios = ("1.4", "0.6")
    copy = copy_of(
        band(2010, (62, 64), ("", "0"), ("0.9", "0.1")),
        band(2010, (65, 69), ratios, ("0.3", "")),
        band(2010, (70, ""), ratios, ("0.4", "0.6")),
        band(2014, (62, ""), ("1.4", ""), ("0.8", "0.2")),
    )
    sizes = sorting_sizes(copy)
    assert set(sizes["year"]) == {2010}
    # Filled by the size rules and divided by the sum, as in the main run.
    assert sizes["size"].tolist() == pytest.approx([1 / 3, 2 / 3] * 2)


def test_sorting_sizes_are_the_youngest_bands_for_each_sex(awkward):
    sizes = sorting_sizes(awkward)
    years = {
        sex: sorted(set(sizes.loc[sizes["sex"] == sex, "year"]))
        for sex in SEXES
    }
    # Men lack a group in 2016, so that year isn't printed for them.
    assert years["female"] == [2008, 2012, 2016, 2018, 2020]
    assert years["male"] == [2008, 2012, 2018, 2020]
    printed = [
        float(row.share)
        for row in awkward.rows
        if (row.year, row.sex, row.age_lower) == (2018, "male", 60)
    ]
    ours = sizes.loc[(sizes["year"] == 2018) & (sizes["sex"] == "male")]
    np.testing.assert_allclose(
        ours["size"], np.array(printed) / sum(printed), rtol=1e-14
    )


# -- Reading a copy --------------------------------------------------------


def test_numbers_stay_text_as_printed():
    copy = copy_of(band(2010, (62, ""), ("1.30", "0.70"), ("0.50", "0.50")))
    assert [row.ratio for row in copy.rows[:2]] == ["1.30", "0.70"]
    assert copy.rows[0].share == "0.50" and copy.rows[0].age_upper is None
    assert copy.people_per_rate is None and copy.rate_kind is None
    copy = only_rates("1300.0", "700", people="100000", kind="chance")
    assert [row.rate for row in copy.rows[:2]] == ["1300.0", "700"]
    assert (copy.people_per_rate, copy.rate_kind) == (100000, "chance")


def test_no_real_copy_is_released():
    assert RELEASED_COPIES == frozenset()


@pytest.mark.parametrize(
    ("source", "file_name"),
    [
        ("Actuarial Study 129", "print.csv"),
        ("Study No. 124", "print.csv"),
        ("CBO", "print.csv"),
        ("invented", "ssa_study_129.csv"),
        ("invented, like S1", "print.csv"),
        ("a table", "print.csv"),
        ("", ""),
    ],
)
def test_a_real_or_unnamed_source_is_refused(source, file_name):
    with pytest.raises(CopyRefusedError):
        parse_printed_copy(
            AWKWARD.read_bytes(), source=source, file_name=file_name
        )


def test_a_real_source_on_a_page_is_refused_too():
    text = AWKWARD.read_text().replace(",,1\n", ",,Study 129 p. 1\n")
    with pytest.raises(CopyRefusedError):
        parse_printed_copy(text, source="invented")


def test_only_the_released_bytes_pass_under_a_real_name(monkeypatch):
    data = AWKWARD.read_bytes()
    released = frozenset({hashlib.sha256(data).hexdigest()})
    monkeypatch.setattr(earnings_ratios, "RELEASED_COPIES", released)
    copy = parse_printed_copy(data, source="Actuarial Study 129")
    assert copy.sha256 in released
    with pytest.raises(CopyRefusedError):
        parse_printed_copy(data + b"\n", source="Actuarial Study 129")


GOOD = text_of(
    band(2010, (62, 69), ("1.4", "0.6"), rates=("900", "600")),
    band(2010, (70, ""), ("1.2", "0.8")),
    people="100000",
    kind="rate",
)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("T,2022", "2022", "expected a line 'T,'"),
        ("B,1931", "B,", "expected a line 'B,'"),
        ("U,100000", "U,", "U and K go together"),
        ("K,rate", "K,", "U and K go together"),
        ("U,100000\nK,rate", "U,\nK,", "needs the lines U and K"),
        ("U,100000", "U,10000", "expected a line 'U,'"),
        ("U,100000", "U,100,000", "expected a line 'U,'"),
        ("U,100000\n", "", "expected a line 'U,'"),
        # A number of people is written just so, and the lines have an order.
        ("U,100000", "U,01000", "expected a line 'U,'"),
        ("U,100000\nK,rate", "K,rate\nU,100000", "expected a line 'U,'"),
        ("T,2022\nB,1931", "B,1931\nT,2022", "expected a line 'T,'"),
        ("K,rate", "K,ratio", "expected a line 'K,'"),
        ("U,100000", "U,100", "chance above 1"),
        (",900,", ",1,900,", "10 cells"),
        ("share,ratio", "ratio,share", "fifth line"),
        ("T,2022", "T,2100", "before 2100"),
        ("T,2022", "T,2009", "after T"),
        (",1.4,", ",1.4*,", "plain number"),
        # Only the digits 0 to 9 and at most one point.
        (",1.4,", ",\u0661.\u0664,", "plain number"),
        (",1.4,", ",\uff11.\uff14,", "plain number"),
        (",1.4,", ",1e1,", "plain number"),
        (",1.4,", ",+1.4,", "plain number"),
        (",1.4,", ",1_4,", "plain number"),
        (",1.4,", ',"1,400",', "plain number"),
        (",1.4,", ",1.4.0,", "plain number"),
        (",1.4,", ", 1.4,", "plain number"),
        (",900,", ",\uff19\uff10\uff10,", "plain number"),
        ("T,2022", "T,\uff12\uff10\uff12\uff12", "expected a line 'T,'"),
        ("B,1931", "B, 1931", "expected a line 'B,'"),
        ("male,62,69", "male,\u0666\u0662,69", "whole number"),
        ("male,62,69", "male,62,\u0666\u0669", "whole or empty"),
        (",70,,2,,0.8,,1", ",70,,\u0662,,0.8,,1", "whole number"),
        # A row of empty cells is no row that a study prints.
        ("K,rate\n", "K,rate\n,,,,,,,,,\n", "fifth line"),
        ("2010,2010,male,70,,2", ",,,,,,,,,\n2010,2010,male,70,,2", "year"),
        (",1.4,", ",-1.4,", "plain number"),
        ("2010,2010,male,70,,2", "2010,2010,men,70,,2", "sex must"),
        ("2010,2010,male,70,,2", "2010,2010,male,70,,4", "count up"),
        ("2010,2010,male,70,,2", "2010,2010,male,70,,1", "stands twice"),
        ("2010,2010,male,70,,2", "2010,2011,male,70,,2", "same year"),
        ("2010,2010,male,70,,2", "2010,2009,male,70,,2", "before year"),
        ("male,62,69", "male,62,70", "overlap"),
        ("male,62,69,1", "male,62,68,1", "begin at the same age"),
        ("male,62,69", "male,62,", "only the oldest band"),
    ],
)
def test_a_wrong_copy_is_refused(old, new, message):
    assert old in GOOD
    parse_printed_copy(GOOD, source="invented")
    with pytest.raises(ValueError, match=message):
        parse_printed_copy(GOOD.replace(old, new), source="invented")


def test_no_band_passes_age_120():
    half = ("0.5", "0.5")
    lone = copy_of(band(2010, (62, 120), ("1.4", "0.6"), half))
    assert number(engine_tables(lone), 1, 2010, 120) == pytest.approx(
        math.log(1.4)
    )
    for ages in ((62, 121), (121, ""), (121, 125)):
        with pytest.raises(ValueError, match="lie in 0-120"):
            copy_of(band(2010, ages, ("1.4", "0.6"), half))


def test_a_lone_zero_under_rate_needs_the_lines_u_and_k():
    lines = band(2010, (62, ""), ("1.4", "0.6"), rates=("0", "-"))
    assert copy_of(lines, people="1000", kind="chance")
    with pytest.raises(ValueError, match="needs the lines U and K"):
        copy_of(lines)


def test_lines_u_and_k_without_a_rate_are_refused():
    with pytest.raises(ValueError, match="no rate stands"):
        copy_of(band(2010, (62, ""), ("1.4", "0.6")), people="1", kind="rate")


def test_a_sex_without_a_full_year_is_refused():
    copy = copy_of(
        band(2010, (62, ""), ("1.4", "0.6"), sexes=["female"]),
        band(2010, (62, ""), ("1.4", ""), sexes=["male"]),
    )
    with pytest.raises(ValueError, match="for sex male"):
        engine_tables(copy)
