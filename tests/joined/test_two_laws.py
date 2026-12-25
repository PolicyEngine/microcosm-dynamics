"""Tests of two laws on the same lives. Everybody here is made up.

Fay (1), born in 1950, has a full benefit of 1,600.00 before December 2024.
Gus (2), born in 1964, claims at 62 in 2026, so no increase before that of
December 2026 is on his benefit, and Hal (3) has died.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from fractions import Fraction as F
from types import SimpleNamespace

import pandas as pd
import pytest

from populace_dynamics.joined.lives_book import Book
from populace_dynamics.joined.payments import (
    listed_people,
    payment_rows,
    received,
)
from populace_dynamics.joined.price_group import (
    Lives,
    Opening,
    StandInRecords,
    price_group,
)
from populace_dynamics.joined.run_calendar import JoinedRunError, month_index
from populace_dynamics.joined.two_laws import (
    WORK_HELD_FIXED,
    Reform,
    by_birth_group,
    compare_people,
    lower_increases,
)
from populace_dynamics.joined.yearly_table import TABLES, empty_rows
from tests.track_b_gross_benefit_support import ssa_params

LAW = replace(ssa_params(), wage_base={1951: 1e9})
FAY, GUS, HAL = 1, 2, 3
PERCENTS = dict.fromkeys(range(1983, 2024), 0) | {
    2024: 2.5,
    2025: 2.8,
    2026: 3.6,
}
TODAY = Reform("today", LAW, PERCENTS)
LOWER = lower_increases(TODAY, "lower", points=1, first=2025)


def table(name, *rows):
    types = empty_rows(name).dtypes
    if not rows:
        return empty_rows(name)
    return pd.DataFrame(rows, columns=list(types.index)).astype(types)


def somebody(number, born, weight, **more):
    cells = dict.fromkeys(TABLES["people"]) | {
        "person_id": number,
        "birth_year": born,
        "birth_month": 3,
        "birth_day": 2,
        "birth_date_drawn": True,
        "sex": "female",
        "weight": weight,
        "entry_kind": "incumbent",
        "first_year": 2024,
        "first_status": "never_married",
    }
    return cells | more


def book_of(**others):
    dead = {"death_month": month_index(2025, 6)}
    planned = {"claim_plan": "drawn", "claim_age_months": 744}
    people = [
        somebody(FAY, 1950, 2.0, claim_plan="file", claim_age_months=792),
        somebody(GUS, 1964, 3.0, sex="male", **planned),
        somebody(HAL, 1958, 5.0, sex="male", **dead),
    ]
    pay = [
        {
            "person_id": GUS,
            "year": year,
            "labor": 30_000.0,
            "labor_origin": "filled",
        }
        for year in range(1986, 2025)
    ]
    tables = {
        "people": table("people", *people),
        "disability_periods": table("disability_periods"),
        "homes": table("homes"),
        "marriages": table("marriages"),
        "events": table("events"),
        "pay": table("past_pay", *pay),
        "known_through": month_index(2027, 12),
    }
    return Book(**(tables | others))


BOOK = book_of()
OPENING = Opening(
    records=table(
        "records",
        {
            "worker_id": FAY,
            "basis": "file",
            "kind": "retirement",
            "eligibility_year": 2012,
            "eligibility_dimes": 16_000,
            "first_month": month_index(2016, 3),
            "reduction_months": 0,
            "credit_months": 0,
            "insured": "fully",
        },
    ),
    file_amounts=table("file_amounts"),
    places=table("places"),
    closed_rights=table("closed_rights"),
)


def paid(reform, book=BOOK):
    """The two paid people under a law, as a run gives it."""
    lives = Lives.of(book)
    weights = book.people.set_index("person_id")["weight"].to_dict()
    years = price_group(
        [FAY, GUS, HAL],
        lives,
        OPENING,
        StandInRecords(lives, reform.law),
        law_name=reform.name,
        law=reform.law,
        increases=reform.increases,
        months_paid_after_recovery=2,
        last=month_index(2027, 11),
    )
    parts = [payment_rows(year, weights) for year in years]
    payments = pd.concat(parts, ignore_index=True)
    money = [
        received(
            *(payments, listed_people(book, year), year),
            unknown_kind="retirement",
        )
        for year in (2025, 2026, 2027)
    ]
    return SimpleNamespace(
        reform=reform,
        payments=payments,
        person_money=pd.concat(money, ignore_index=True),
        book_digest=book.digest(),
    )


@pytest.fixture(scope="module")
def runs():
    return paid(TODAY), paid(LOWER)


def refusal(code, act):
    with pytest.raises(JoinedRunError) as caught:
        act()
    assert caught.value.code == code


# What the two laws pay


def test_a_point_less_costs_192_and_then_408(runs):
    """12 x 1,685 against 12 x 1,669, and 12 x 1,746 against 12 x 1,712."""
    people = compare_people(*runs, BOOK).people
    fay = people[people["person_id"] == FAY]
    assert fay["year"].tolist() == [2025, 2026, 2027]
    assert fay["dollars_one"].tolist() == [19_680, 20_220, 20_952]
    assert fay["dollars_other"].tolist() == [19_680, 20_028, 20_544]
    assert fay["difference"].tolist() == [0, -192, -408]
    assert fay["cause"].tolist() == ["", "increase", "increase"]
    assert set(fay["weight"]) == {2.0}


@pytest.mark.parametrize(
    ("run", "monthly"),
    [
        (0, {2024: 1_640, 2025: F(16_859, 10), 2026: F(17_465, 10)}),
        (1, {2024: 1_640, 2025: F(16_695, 10), 2026: F(17_129, 10)}),
    ],
)
def test_the_lower_increase_starts_in_december_2025(runs, run, monthly):
    """1,640.00 for December 2024 under both laws."""
    rows = runs[run].payments
    due = rows[rows["person_id"] == FAY].set_index("benefit_month")
    for year, dollars in monthly.items():
        month = month_index(year, 12)
        assert due.loc[month, "due_dimes"] == 10 * dollars
        if year < 2026:
            assert due.loc[month + 11, "due_dimes"] == 10 * dollars


def test_an_increase_before_first_eligibility_touches_nobody(runs):
    """Gus is paid from March 2026 on, and only December 2026 raises him."""
    today, lower = (
        run.payments[run.payments["person_id"] == GUS].set_index(
            "benefit_month"
        )["due_dimes"]
        for run in runs
    )
    assert today.index[0] == month_index(2026, 3)
    first = slice(month_index(2026, 3), month_index(2026, 11))
    assert today.loc[first].equals(lower.loc[first])
    month = month_index(2026, 12)
    assert lower.loc[month] < today.loc[month]


def test_the_sums_by_ten_years_of_birth(runs):
    compared = compare_people(*runs, BOOK)
    groups = by_birth_group(compared, BOOK).set_index(["born_from", "year"])
    fay = groups.loc[1950, 2026]
    # Hal, of 1958, has died, and he counts among the people of 2025 alone.
    assert groups.loc[1950, 2025]["people"] == 2
    assert groups.loc[1950, 2025]["weight"] == 7
    assert (fay["people"], fay["weight"]) == (1, 2)
    assert (fay["dollars_one"], fay["dollars_other"]) == (40_440, 40_056)
    assert fay["loss_percent"] == pytest.approx(100 * 192 / 20_220)
    assert groups.loc[1960, 2025]["loss_percent"] == 0
    assert groups["people_refused"].sum() == 0
    assert (groups["loss_percent"] >= 0).all()


def test_each_table_says_that_work_is_held_fixed(runs):
    compared = compare_people(*runs, BOOK)
    assert compared.held_fixed == WORK_HELD_FIXED
    for each in (
        compared.people,
        compared.only_one,
        compared.neither,
        by_birth_group(compared, BOOK),
    ):
        assert each.attrs["held_fixed"] == WORK_HELD_FIXED


# Whom a law refuses


def refused(run, person, year, reason):
    """The same run with one refused month in the year."""
    payments, money = run.payments.copy(), run.person_money.copy()
    rows = payments.index[
        (payments["person_id"] == person) & (payments["paid_year"] == year)
    ]
    payments.loc[rows[0], ["due_dimes", "paid_cents"]] = pd.NA
    payments.loc[rows[0], "reason"] = reason
    row = (money["person_id"] == person) & (money["year"] == year)
    money.loc[row, "retirement"] = pd.NA
    money.loc[row, "refused_months"] = 1
    parts = vars(run) | {"payments": payments, "person_money": money}
    return SimpleNamespace(**parts)


def test_whom_just_one_law_answers_stands_apart(runs):
    today, lower = runs
    compared = compare_people(
        refused(today, GUS, 2027, "one"),
        refused(lower, FAY, 2026, "two"),
        BOOK,
    )
    rows = compared.only_one.set_index("person_id")
    assert rows.loc[FAY, "law"] == "today"
    assert rows.loc[FAY, "dollars"] == 20_220
    assert rows.loc[FAY, "reason"] == "two"
    assert (rows.loc[GUS, "law"], rows.loc[GUS, "reason"]) == ("lower", "one")
    assert len(compared.people) + len(rows) == len(today.person_money)
    groups = by_birth_group(compared, BOOK).set_index(["born_from", "year"])
    assert groups.loc[1950, 2026]["people"] == 0
    assert groups.loc[1950, 2026]["people_refused"] == 1
    assert groups.loc[1950, 2026]["weight_refused"] == 2


def test_whom_both_laws_refuse_is_not_lost(runs):
    both = [refused(run, FAY, 2026, "why") for run in runs]
    compared = compare_people(*both, BOOK)
    assert not len(compared.only_one)
    [row] = compared.neither.to_dict("records")
    assert (row["person_id"], row["year"]) == (FAY, 2026)
    assert (row["reason_one"], row["reason_other"]) == ("why", "why")


# What is refused


def test_another_book_is_refused(runs):
    today, lower = runs
    heavier = BOOK.people.assign(weight=BOOK.people["weight"] + 1)
    other = book_of(people=heavier)
    refusal("OTHER_BOOK", lambda: compare_people(today, lower, other))
    elsewhere = paid(LOWER, other)
    refusal("OTHER_BOOK", lambda: compare_people(today, elsewhere, BOOK))
    refusal("OTHER_BOOK", lambda: compare_people(today, elsewhere, other))


def named(run, reform):
    """The run as if this law had paid it."""
    parts = {
        name: getattr(run, name).assign(law=reform.name)
        for name in ("payments", "person_money")
    }
    return SimpleNamespace(**(vars(run) | parts | {"reform": reform}))


def test_two_laws_need_two_names(runs):
    refusal("SAME_NAME", lambda: compare_people(runs[0], runs[0], BOOK))


def test_other_parameters_are_not_built(runs):
    later = replace(LAW, early_first_bracket_months=35)
    other = named(runs[1], Reform("other", later, PERCENTS))
    refusal("LAW_NOT_BUILT", lambda: compare_people(runs[0], other, BOOK))


def test_the_past_stays(runs):
    refusal(
        "PAST_CHANGED",
        lambda: lower_increases(TODAY, "early", points=1, first=2024),
    )
    early = Reform("early", LAW, PERCENTS | {2024: 1.5})
    refusal(
        "PAST_CHANGED",
        lambda: compare_people(runs[0], named(runs[1], early), BOOK),
    )


def test_no_increase_below_zero():
    refusal(
        "INCREASE_BELOW_ZERO",
        lambda: lower_increases(TODAY, "none", points=3, first=2025),
    )
    none = lower_increases(TODAY, "none", points=2.8, first=2025)
    assert none.increases[2025] == 0
    assert none.increases[2026] == F(8, 10)


def test_a_second_law_has_the_same_years(runs):
    short = {y: p for y, p in PERCENTS.items() if y != 2026}
    other = named(runs[1], Reform("short", LAW, short))
    refusal("INCREASE_MISSING", lambda: compare_people(runs[0], other, BOOK))


def test_a_run_carries_its_own_laws_name(runs):
    wrong = SimpleNamespace(
        **(vars(runs[1]) | {"reform": Reform("else", LAW, LOWER.increases)})
    )
    refusal("OTHER_LAW", lambda: compare_people(runs[0], wrong, BOOK))


def test_a_reform_is_checked_and_frozen():
    given = dict(PERCENTS)
    reform = Reform("mine", LAW, given)
    given[2025] = 9
    assert reform.increases[2025] == F(28, 10)
    with pytest.raises(FrozenInstanceError):
        reform.name = "yours"
    refusal("NO_NAME", lambda: Reform("", LAW, PERCENTS))
    refusal("PERCENT_NOT_IN_TENTHS", lambda: Reform("x", LAW, {2025: 0.028}))
    assert LOWER.increases[2025] == F(18, 10)
    assert LOWER.increases[2024] == F(25, 10)
