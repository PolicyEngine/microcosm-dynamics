"""The joined run's months, ages, ids, weights and percents, by hand."""

from __future__ import annotations

import pickle
import random
from datetime import date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    as_date,
    as_share,
    cohort_year,
    december_percents,
    exact_number,
    exact_weight,
    first_full_month,
    index_of,
    month_index,
    month_reached,
    paid_year,
    percent,
    person_number,
    person_text,
    plain_int,
    year_month,
)
from populace_dynamics.track_b.arf import age_attainment_month
from populace_dynamics.track_b.gross_benefits import YearMonth


def refused(code, function, *arguments):
    with pytest.raises(JoinedRunError) as caught:
        function(*arguments)
    assert caught.value.code == code
    assert str(caught.value).startswith(f"{code}: ")
    return str(caught.value)


def test_the_error_is_a_value_error_and_survives_a_worker_process():
    error = JoinedRunError("SOME_CODE", "what is wrong")
    again = pickle.loads(pickle.dumps(error))
    for one in (error, again):
        assert isinstance(one, ValueError)
        assert (one.code, one.detail) == ("SOME_CODE", "what is wrong")
        assert str(one) == "SOME_CODE: what is wrong"


@pytest.mark.parametrize(
    ("year", "number", "index"),
    [
        (2026, 3, 24_314),
        (2024, 11, 24_298),
        (2024, 12, 24_299),
        (2025, 1, 24_300),
        (2026, 12, 24_323),
    ],
)
def test_the_whole_number_of_a_month(year, number, index):
    assert month_index(year, number) == index
    assert month_index(np.int64(year), np.int32(number)) == index
    assert year_month(np.int64(index)) == YearMonth(year, number)
    assert index_of(YearMonth(year, number)) == index
    assert as_date(index) == date(year, number, 1)


def test_the_year_of_payment():
    assert paid_year(24_323) == 2027
    assert paid_year(24_322) == 2026


def test_every_month_from_1900_to_2100_there_and_back():
    for index in range(12 * 1900, 12 * 2101):
        assert index_of(year_month(index)) == index
        assert paid_year(index) == as_date(index + 1).year


def test_a_day_of_a_month():
    assert as_date(24_314, 31) == date(2026, 3, 31)
    refused("NOT_A_DATE", as_date, month_index(2026, 9), 31)
    refused("NOT_A_WHOLE_NUMBER", as_date, 24_314, 1.0)


@pytest.mark.parametrize(
    "asked",
    [
        lambda: month_index(2026, 0),
        lambda: month_index(2026, 13),
        lambda: month_index(0, 1),
        lambda: month_index(9999, 1),
        lambda: year_month(11),
        lambda: year_month(12 * 9999),
        lambda: as_date(11),
        lambda: paid_year(12 * 9999),
        lambda: index_of(YearMonth(9999, 1)),
        lambda: index_of(24_314),
        lambda: month_reached(date(1, 1, 1), 0),
        lambda: cohort_year(date(1, 1, 1)),
        lambda: first_full_month(date(9998, 12, 3), 0),
    ],
)
def test_not_a_month(asked):
    # Each of these is the whole message: it doesn't show the number.
    assert refused("NOT_A_MONTH", asked) in (
        "NOT_A_MONTH: a year is outside 1 to 9998",
        "NOT_A_MONTH: a month is outside 1 to 12",
        "NOT_A_MONTH: a month index is outside the years 1 to 9998",
        "NOT_A_MONTH: a YearMonth is needed, not int",
    )


def test_the_ends_of_the_calendar():
    assert as_date(month_index(1, 1)) == date(1, 1, 1)
    assert paid_year(month_index(9998, 12)) == 9999


# Born, 744 months reached, throughout a month from, cohort year.
AGE_62 = [
    (date(1964, 5, 1), (2026, 4), (2026, 5), 1964),
    (date(1964, 5, 2), (2026, 5), (2026, 5), 1964),
    (date(1964, 5, 3), (2026, 5), (2026, 6), 1964),
    (date(1964, 5, 31), (2026, 5), (2026, 6), 1964),
    (date(1964, 1, 1), (2025, 12), (2026, 1), 1963),
]


@pytest.mark.parametrize(("born", "reached", "full", "cohort"), AGE_62)
def test_the_table_of_ages(born, reached, full, cohort):
    assert month_reached(born, 744) == month_index(*reached)
    assert first_full_month(born, np.int64(744)) == month_index(*full)
    assert cohort_year(born) == cohort


def test_the_last_month_before_18():
    eighteen = month_reached(date(2008, 12, 2), 216)
    assert eighteen == month_index(2026, 12)
    assert year_month(eighteen - 1) == YearMonth(2026, 11)


def test_ages_agree_with_the_other_rule_in_the_code():
    draw = random.Random(1)
    first = date(1900, 1, 1)
    for _ in range(5_000):
        born = first + timedelta(days=draw.randrange(73_000))
        months = draw.randrange(1_440)
        assert year_month(month_reached(born, months)) == (
            age_attainment_month(born, months)
        )


def test_the_first_full_month_by_dates_alone():
    draw = random.Random(2)
    for _ in range(5_000):
        born = date(
            draw.randint(1900, 2050), draw.randint(1, 12), draw.randint(1, 28)
        )
        months = draw.randrange(1_440)
        years, rest = divmod(born.month - 1 + months, 12)
        birthday = date(born.year + years, rest + 1, born.day)
        has_the_age = birthday - timedelta(days=1)
        day = has_the_age.replace(day=1)
        while day < has_the_age:
            day = (day + timedelta(days=31)).replace(day=1)
        assert as_date(first_full_month(born, months)) == day


def test_an_age_of_0_months():
    born = date(1964, 5, 2)
    assert month_reached(born, 0) == month_index(1964, 5)
    assert first_full_month(born, 0) == month_index(1964, 5)


@pytest.mark.parametrize("function", [month_reached, first_full_month])
def test_wrong_ages(function):
    born = date(1964, 5, 1)
    for months in (0.5, -1.0, 744.0, True, None):
        refused("NOT_A_WHOLE_NUMBER", function, born, months)
    for months in (-1, -12, np.int64(-1)):
        refused("AGE_BELOW_ZERO", function, born, months)
    for wrong in (
        datetime(1964, 5, 1),
        pd.Timestamp(1964, 5, 1),
        np.datetime64("1964-05-01"),
        "1964-05-01",
        None,
    ):
        refused("NOT_A_DATE", function, wrong, 744)
        refused("NOT_A_DATE", cohort_year, wrong)


def test_plain_int():
    for value in (5, np.int64(5), np.uint8(5)):
        assert plain_int(value) == 5
        assert type(plain_int(value)) is int
    for wrong in (
        5.0,
        np.float64(5),
        True,
        np.bool_(True),
        "5",
        None,
        float("nan"),
        pd.NA,
        Fraction(5),
        np.timedelta64(5, "D"),
    ):
        assert "pay year" in refused(
            "NOT_A_WHOLE_NUMBER", plain_int, wrong, "pay year"
        )


def test_ids():
    assert person_text(np.int64(100_006)) == "100006"
    assert person_number("100006") == 100_006
    assert person_number(person_text(0)) == 0
    for wrong in ("007", "+7", " 7", "7\n", "", "-7", "7.0", "٧", 7, None):
        refused("NOT_A_PERSON", person_number, wrong)
    assert "77" not in refused("NOT_A_PERSON", person_text, -77)
    refused("NOT_A_WHOLE_NUMBER", person_text, 7.0)


def test_an_id_fits_in_the_tables():
    most = 2**63 - 1
    assert person_number(person_text(most)) == most
    for wrong in (most + 1, np.uint64(most + 1), 10**5000):
        refused("NOT_A_PERSON", person_text, wrong)
    for wrong in (str(most + 1), "9" * 5000):
        assert "9" not in refused("NOT_A_PERSON", person_number, wrong)


def test_a_weight_counts_by_its_decimal():
    assert exact_weight(1234.56) == Fraction(30864, 25)
    assert exact_weight(np.float64(1234.56)) == Fraction(30864, 25)
    assert exact_weight(np.int64(3)) == 3
    assert exact_weight(Fraction(1, 3)) == Fraction(1, 3)
    for wrong in (0, 0.0, -1, -0.5):
        refused("BAD_WEIGHT", exact_weight, wrong)


def test_drawn_weights():
    draw = random.Random(3)
    for _ in range(5_000):
        places = draw.randint(0, 4)
        text = f"{draw.randint(1, 10**9) / 10**places:.{places}f}"
        assert exact_weight(float(text)) == Fraction(text)


def test_not_a_number():
    for wrong in (
        np.float32(2.5),
        True,
        np.bool_(True),
        "2.5",
        Decimal("2.5"),
        float("inf"),
        float("nan"),
        np.float64("nan"),
        None,
        pd.NA,
    ):
        assert "pay" in refused("NOT_A_NUMBER", exact_number, wrong, "pay")
        refused("NOT_A_NUMBER", exact_weight, wrong)
        refused("NOT_A_NUMBER", percent, wrong)


@pytest.mark.filterwarnings("error")
def test_a_fraction_of_narrow_numbers_counts_in_full():
    narrow = Fraction(np.int16(40))
    assert exact_number(narrow) * 1800 == 72_000
    assert exact_weight(narrow) * 1800 == 72_000
    tenths = Fraction(np.int8(14), np.int8(5))
    assert percent(tenths) * 1000 == 2800
    assert as_share(tenths) * 1000 == 28
    found = december_percents({2024: tenths}, 2024, 2024)
    assert found[2024] * 1000 == 2800
    for number in (exact_number(narrow), percent(tenths), found[2024]):
        assert type(number.numerator) is int
        assert type(number.denominator) is int


def test_huge_numbers_are_refused_by_name():
    # Python writes no whole number of more than 4,300 digits.
    huge, born = 10**5000, date(1964, 5, 2)
    refused("NOT_A_MONTH", month_index, huge, 1)
    refused("NOT_A_MONTH", month_index, 2024, -huge)
    refused("NOT_A_MONTH", year_month, huge)
    refused("NOT_A_MONTH", month_reached, born, huge)
    refused("NOT_A_MONTH", first_full_month, born, huge)
    refused("NOT_A_DATE", as_date, 24_300, huge)
    refused("PERCENT_OUT_OF_RANGE", percent, huge)
    refused("PERCENT_OUT_OF_RANGE", percent, -huge)
    refused("NOT_A_MONTH", december_percents, {}, 1, huge)


def test_percents():
    assert percent(2.8) == Fraction(14, 5)
    assert as_share(2.8) == Fraction(7, 250)
    assert percent(np.float64(3.6)) == Fraction(18, 5)
    assert percent(0) == 0
    assert percent(20) == 20


@pytest.mark.parametrize(
    ("value", "code"),
    [
        (0.028, "PERCENT_NOT_IN_TENTHS"),
        (2.85, "PERCENT_NOT_IN_TENTHS"),
        (25, "PERCENT_OUT_OF_RANGE"),
        (20.1, "PERCENT_OUT_OF_RANGE"),
        (-1, "PERCENT_OUT_OF_RANGE"),
        (True, "NOT_A_NUMBER"),
    ],
)
def test_not_a_percent(value, code):
    refused(code, percent, value)
    refused(code, as_share, value)
    refused(code, december_percents, {2024: value}, 2024, 2024)


def test_the_increase_of_each_december():
    listed = {2022: 99, 2023: 3.2, 2024: 2.5, 2025: np.float64(2.8)}
    found = december_percents(listed, np.int64(2023), 2025)
    assert found == {
        2023: Fraction(16, 5),
        2024: Fraction(5, 2),
        2025: Fraction(14, 5),
    }
    assert {type(year) for year in found} == {int}
    message = refused(
        "INCREASE_MISSING",
        december_percents,
        {2023: 3.2, 2025: 2.8},
        2023,
        2025,
    )
    assert "2024" in message
    assert "2023" not in message
    refused("YEARS_REVERSED", december_percents, listed, 2025, 2023)
    refused("YEARS_REVERSED", december_percents, listed, 2025, 2024)
    assert december_percents(listed, 2024, 2024) == {2024: Fraction(5, 2)}


@pytest.mark.parametrize(
    "wrong", [None, 5, "2023", [2023, 2024], (2023,), iter([2023])]
)
def test_increases_that_are_not_filed_under_their_years(wrong):
    refused("NOT_A_MAPPING", december_percents, wrong, 2023, 2024)


@pytest.mark.parametrize(
    "year",
    [2027.0, np.float64(2027), np.float32(2027), True, "2027", None],
)
def test_every_year_of_an_increase_is_a_whole_number(year):
    # The faulty year is asked for, and then it's beside the one asked for.
    message = refused(
        "NOT_A_WHOLE_NUMBER", december_percents, {year: 2.7}, 2027, 2027
    )
    assert "the year of an increase" in message
    beside = {2028: 2.5, year: 2.7}
    refused("NOT_A_WHOLE_NUMBER", december_percents, beside, 2028, 2028)
    in_a_series = pd.Series([2.5, 2.7], index=[2026.0, 2027.0])
    refused("NOT_A_WHOLE_NUMBER", december_percents, in_a_series, 2026, 2027)


def test_a_numpy_year_of_an_increase_counts_as_pythons():
    for kind in (np.int64, np.int16, np.uint32):
        listed = {kind(2027): 2.7, kind(2031): 99}
        found = december_percents(listed, 2027, 2027)
        assert found == {2027: Fraction(27, 10)}
        assert [type(year) for year in found] == [int]
    in_a_series = pd.Series([2.5, 2.7], index=[2026, 2027])
    found = december_percents(in_a_series, 2026, 2027)
    assert found == {2026: Fraction(5, 2), 2027: Fraction(27, 10)}


def test_the_first_and_the_last_year_are_whole_numbers():
    listed = {2023: 3.2, 2024: 2.5, 2025: 2.8}
    assert len(december_percents(listed, 2024, 2025)) == 2
    for first, last in (
        *((2024.5, 2025), (2023, 2024.5), (2024.5, 2024.5)),
        *((2024.0, 2025), (2023, np.float64(2024)), ("2024", 2025)),
    ):
        refused("NOT_A_WHOLE_NUMBER", december_percents, listed, first, last)


BORN = date(1964, 5, 2)


def test_a_table_in_the_place_of_a_number_is_not_printed():
    table = pd.DataFrame({"person_id": [100_006], "pay": [100_006.5]})
    listed = {2024: 2.5}
    for wrong in (table, table["person_id"], table.to_numpy(), [100_006]):
        for function, *arguments in (
            *((plain_int, wrong), (person_text, wrong)),
            *((person_number, wrong), (month_index, wrong, 1)),
            *((month_index, 2024, wrong), (year_month, wrong)),
            *((index_of, wrong), (as_date, wrong), (as_date, 24_300, wrong)),
            *((paid_year, wrong), (month_reached, wrong, 744)),
            *((month_reached, BORN, wrong), (first_full_month, wrong, 744)),
            *((first_full_month, BORN, wrong), (cohort_year, wrong)),
            *((exact_number, wrong), (exact_weight, wrong), (percent, wrong)),
            *((as_share, wrong), (december_percents, wrong, 2024, 2024)),
            *((december_percents, {2024: wrong}, 2024, 2024),),
            *((december_percents, listed, wrong, 2024),),
            *((december_percents, listed, 2024, wrong),),
        ):
            with pytest.raises(JoinedRunError) as caught:
                function(*arguments)
            assert "100006" not in str(caught.value), function


def test_a_table_in_the_place_of_a_label_is_not_printed():
    homes = pd.DataFrame({"person_id": [100_006], "household_id": [100_007]})
    for label in (
        *(homes, homes["person_id"], homes.to_numpy(), [100_006], 100_006),
        *("100006", "p100006", np.int64(100_006), None, {100_006: 1}),
        *(("homes", 100_006), b"100006", np.str_("a100006")),
    ):
        for code, function in (
            ("NOT_A_WHOLE_NUMBER", plain_int),
            ("NOT_A_NUMBER", exact_number),
        ):
            message = refused(code, function, None, label)
            assert "10000" not in message
            assert f"(with a {type(label).__name__} for its name)" in message
            assert message.endswith("number, not NoneType")
        assert plain_int(5, label) == exact_number(5, label) == 5
    # A name in words stays.
    assert refused("NOT_A_NUMBER", exact_number, None, "weight") == (
        "NOT_A_NUMBER: weight must be a finite number, not NoneType"
    )


def test_a_day_a_month_or_an_id_is_not_printed():
    # 30 February 1953: neither the year nor the day.
    message = refused("NOT_A_DATE", as_date, 12 * 1953 + 1, 30)
    assert message == "NOT_A_DATE: the month has no such day"
    assert "77" not in refused("NOT_A_MONTH", month_index, 1953, 77)
    assert "77" not in refused("AGE_BELOW_ZERO", month_reached, BORN, -77)


def test_a_pay_in_the_place_of_an_increase_is_not_printed():
    # Somebody's pay under its years looks like a list of increases.
    pay = pd.Series([77_123.0, 0.77], index=[2023, 2024])
    for first, last, message in (
        (2023, 2023, "PERCENT_OUT_OF_RANGE: an increase is outside 0 to 20"),
        (2024, 2024, "PERCENT_NOT_IN_TENTHS: an increase is not a whole"),
        (2024, 2023, "YEARS_REVERSED: the last year is before the first"),
    ):
        code = message.split(":")[0]
        found = refused(code, december_percents, pay, first, last)
        assert found.startswith(message)
        assert "77" not in found
    for wrong in (77_123, -77, 0.77):
        with pytest.raises(JoinedRunError) as caught:
            percent(wrong)
        assert "77" not in str(caught.value)
    # The years that have to be filled are named.
    missing = refused("INCREASE_MISSING", december_percents, pay, 2023, 2026)
    assert missing.endswith("no increase for December of 2025, 2026")


def test_the_callers_increases_stay_as_they_are():
    listed = {2025: 2.8, 2024: np.float64(2.5)}
    found = december_percents(listed, 2024, 2025)
    listed[2024] = 9
    assert found == {2024: Fraction(5, 2), 2025: Fraction(14, 5)}
    found[2025] = 0
    assert listed == {2025: 2.8, 2024: 9}
