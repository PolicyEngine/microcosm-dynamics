"""Tests of the joined run on invented families.

Each check passes on the program and fails on a planted fault: a function or
a value that the test replaces.
"""

import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction
from functools import cache
from itertools import pairwise
from pathlib import Path
from typing import NamedTuple
from zoneinfo import TZPATH

import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from joined_run_invented import checks, cover, dates, families  # noqa: E402
from joined_run_invented import price as pricing  # noqa: E402
from joined_run_invented import run as program  # noqa: E402
from joined_run_invented.book import (  # noqa: E402
    KEYS,
    family_numbers,
    month,
    month_text,
)

import populace_dynamics  # noqa: E402
from populace_dynamics.track_b.gross_benefits import (  # noqa: E402
    FamilyConfigurationUnsupported,
    FamilyKind,
    Role,
    family_benefits,
)

PACKAGE = Path(populace_dynamics.__file__).resolve().parent
REAL_LARGEST = cover.largest
README = SCRIPTS / "joined_run_invented" / "README.md"
BY_HAND = SCRIPTS / "joined_run_invented" / "by_hand.csv"
LAWS = {"today": families.todays_law, "changed": families.changed_law}
#: Family 9's months are refused from March 2027 on.
SPAN = month(2027, 1), month(2027, 4)
WHOLE = program.FIRST, program.LAST
FAULT = (AssertionError, ValueError)
REAL = {
    name: getattr(pricing, name)
    for name in (
        "applicable_cola_percents",
        "pay_by_person",
        "price",
        "read_outcome",
        "record_at",
        "reduction_months",
        "small_child_year",
    )
}


@pytest.fixture(scope="module")
def lives():
    return families.invented_lives()


@pytest.fixture(scope="module")
def whole(lives):
    return program.three_runs(lives)


def pay(lives, law="today", first=SPAN[0], last=SPAN[1]):
    law = LAWS[law]() if isinstance(law, str) else law
    return pricing.price(lives, law, families.increases(), first, last)


def account(priced, lives, law="today", first=SPAN[0], last=SPAN[1]):
    rises = families.increases()
    checks.accounts(priced, lives, LAWS[law](), rises, first, last)


def small_book(monkeypatch, people, marriages=(), careers=None, full=None):
    """A book of a few people.

    Nobody without a career here is insured. ``full`` gives, instead of
    careers, the insured people's full benefits in the year of first
    eligibility, before any increase.
    """
    monkeypatch.setattr(families, "_PEOPLE", people)
    monkeypatch.setattr(families, "_MARRIAGES", list(marriages))
    no_pay = dict.fromkeys(people, (1951, 1950, 0.0, 0.0))
    monkeypatch.setattr(families, "_PAY", no_pay | (careers or {}))

    def given_amount(person, law):
        if person.id in full:
            basis = person.eligibility_year, 4000, full[person.id]
            return pricing.Basis(*basis)

    if full:
        monkeypatch.setattr(pricing, "first_amount", given_amount)
    return families.invented_lives()


def months_of(priced, person):
    """Dollars by record for each month, or that the month is refused."""
    paid = priced.paid[priced.paid["person_id"] == person]
    found = {}
    for row in paid.itertuples():
        when = month_text(row.month)
        if row.role == "refused":
            found[when] = "refused"
        else:
            found.setdefault(when, {})[row.worker_id] = int(row.dollars)
    return found


def family_of(number):
    """The families of ``families.py`` number their people this way."""
    return number // 10


def only(lives, *numbers):
    """The book with these families and nobody else."""
    tables = {}
    for name in KEYS:
        table = getattr(lives, name)
        kept = family_of(table["person_id"]).isin(numbers)
        tables[name] = table[kept].reset_index(drop=True)
    return replace(lives, **tables)


# The book -------------------------------------------------------------------


def test_book_refuses_a_column_that_it_does_not_know(lives):
    people = lives.people.assign(claim_month=month(2030, 1))
    with pytest.raises(ValueError, match="people: columns"):
        replace(lives, people=people)


def test_digest_covers_every_value(lives):
    seen = {lives.digest()}
    later = replace(lives, known_through=lives.known_through + 1)
    seen.add(later.digest())
    changes = 0
    for name in ("people", "marriages", "careers", "homes"):
        table = getattr(lives, name)
        for column in table.columns:
            changed = replace(lives)
            value = table[column].iloc[0]
            other = "x" if isinstance(value, str) else 7
            getattr(changed, name).loc[0, column] = other
            seen.add(changed.digest())
            changes += 1
    assert changes == 20 and len(seen) == changes + 2


def test_one_career_year_changes_the_digest(lives):
    careers = lives.careers.copy()
    careers.loc[25, "earnings"] += 1
    assert replace(lives, careers=careers).digest() != lives.digest()


@pytest.mark.parametrize(
    ("table", "row", "column", "value", "message"),
    [
        ("people", 0, "sex", "unknown", "sex"),
        ("people", 0, "claim_age_months", 743, "claim plan"),
        ("people", 0, "award_month", month(2027, 3), "an award"),
        ("people", 5, "death_month", month(2035, 1), "late death"),
        ("people", 10, "award_month", month(2033, 8), "after the death"),
        ("people", 12, "parent_person_id", 999, "unknown parent"),
        ("people", 1, "person_id", 11, "repeated key"),
        ("marriages", 0, "start_month", month(1991, 1), "disagree"),
        ("marriages", [0, 1], "ended", "divorce", "without a reason"),
        ("marriages", [6, 7], "end_month", month(2025, 12), "wrong time"),
        ("careers", 3, "year", 2050, "lacks a year"),
        ("careers", 3, "earnings", -1.0, "pay"),
        ("careers", 3, "earnings", float("nan"), "pay"),
        ("homes", 0, "person_id", 999, "isn't in people"),
    ],
)
def test_book_refuses_lives_that_cannot_be(
    lives, table, row, column, value, message
):
    changed = getattr(lives, table).copy()
    changed.loc[row, column] = value
    with pytest.raises(ValueError, match=message):
        replace(lives, **{table: changed})


def test_everybody_of_50_or_over_has_a_claim_plan(lives):
    people = lives.people
    old = people["birth_month"] <= lives.known_through - 12 * 50
    alive = people["death_month"].isna()
    assert people.loc[old & alive, "claim_age_months"].notna().all()
    odd = people[people["claim_age_months"] % 12 != 0].dropna(
        subset="claim_age_months"
    )
    assert set(family_of(odd["person_id"])) == {families.BOOK_ONLY}


def a_parent_who_is_gone(book):
    book.people["parent_person_id"] = book.people["parent_person_id"] + 900


def one_more_column(book):
    book.people["claim_month"] = 0


def a_year_of_pay_gone(book):
    book.careers.loc[3, "year"] = 1900


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (a_parent_who_is_gone, "an unknown parent"),
        (one_more_column, "people: columns"),
        (a_year_of_pay_gone, "careers: person 91 lacks a year"),
    ],
)
def test_a_book_that_was_changed_later_is_refused(lives, change, message):
    """``Lives`` is frozen, but its tables aren't."""
    nine = only(lives, 9)
    change(nine)
    with pytest.raises(ValueError, match=message):
        pay(nine)


# Dates ----------------------------------------------------------------------


def claims_at_64_and_3_months(lives):
    for law, early in (("today", 33), ("changed", 21)):
        row = dates.event_dates(lives, LAWS[law]()).set_index("person_id")
        assert row.at[11, "retire"] == month(2029, 6)
        assert row.at[11, "early"] == early


def converts_by_each_law(lives):
    for law, year in (("today", 2032), ("changed", 2031)):
        when = dates.event_dates(lives, LAWS[law]())
        checks.conversion_year(lives, when, year)


def test_dates(lives, monkeypatch):
    claims_at_64_and_3_months(lives)
    converts_by_each_law(lives)
    with monkeypatch.context() as fault:

        def in_whole_years(born, months):
            return born + months // 12 * 12

        fault.setattr(dates, "plan_month", in_whole_years)
        with pytest.raises(AssertionError):
            claims_at_64_and_3_months(lives)

    def by_todays_law(year, law):
        return families.todays_law().fra_months(year)

    monkeypatch.setattr(dates, "conversion_claim_age_months", by_todays_law)
    with pytest.raises(AssertionError, match=r"converts in \[2032\]"):
        converts_by_each_law(lives)


def test_a_plan_after_an_award_does_nothing(lives):
    law = families.todays_law()
    people = lives.people.copy()
    disabled = people["award_month"].notna()
    people.loc[disabled, "claim_age_months"] = 744
    other = dates.event_dates(replace(lives, people=people), law)
    assert other.equals(dates.event_dates(lives, law))
    assert other.loc[disabled, "retire"].isna().all()


def test_a_death_before_the_claim_leaves_only_credits(monkeypatch):
    born = 1952, 3  # full retirement age 66
    book = small_book(
        monkeypatch,
        {
            1: (born, "male", None, (2020, 1), None, 840),
            2: (born, "male", None, (2016, 1), None, 840),
            3: (born, "male", None, (2019, 1), None, None),
            4: (born, "male", None, None, None, 816),
        },
    )
    when = dates.event_dates(book, families.todays_law())
    assert when["retire"].isna().tolist() == [True, True, True, False]
    assert when["early"].tolist() == [0, 0, 0, 0]
    assert when["late"].tolist() == [22, 0, 10, 24]


# Records and roles ----------------------------------------------------------


@settings(max_examples=100, deadline=None, database=None)
@given(st.sets(st.integers(720, 900), min_size=1), st.booleans())
def test_a_reduction_counts_the_months_with_the_benefit(ages, widow):
    """The person turns 67, both full retirement ages here, at 804 months."""
    law = families.todays_law()
    lives = families.invented_lives()
    hers = pricing.people_of(lives, law)[42]
    ages = sorted(ages)
    months = [hers.born + age for age in ages]
    found = pricing.reduction_months(hers, widow, months, law)
    first, now = ages[0], ages[-1]
    before = sum(age < 804 for age in ages)
    if now >= 804:
        assert found == before
    elif widow and now >= 744 > first:
        assert found == 60 + sum(age < 744 for age in ages)
    else:
        assert found == 804 - first
    without_a_gap = [hers.born + age for age in range(first, now + 1)]
    longest = pricing.reduction_months(hers, widow, without_a_gap, law)
    assert longest == max(0, 804 - first) >= found


def test_a_widow_past_full_age_is_not_reduced(lives, monkeypatch):
    span, book = (month(2031, 6), month(2031, 8)), only(lives, 11)
    assert "widow" in set(pay(book, "today", *span).paid["role"])
    monkeypatch.setattr(
        pricing,
        "reduction_months",
        lambda person, _, months, law: person.born + 800 - months[0],
    )
    with pytest.raises(ValueError, match="must be nonnegative"):
        pay(book, "today", *span)


def late_claimer_leaves_all(book):
    """What he would get if alive is what she gets, from the same increase."""
    paid = pay(book, first=month(2028, 5), last=month(2028, 6)).paid
    assert paid["role"].tolist() == ["retired_worker", "spouse", "widow"]
    assert paid["dollars"].iloc[0] == paid["dollars"].iloc[2]


def test_a_widow_gets_the_credits_of_a_late_claim(monkeypatch):
    book = small_book(
        monkeypatch,
        {
            1: ((1952, 3), "male", None, (2028, 6), None, 816),
            2: ((1953, 6), "female", None, None, None, 744),
        },
        [(1, 2, (1980, 1), (2028, 6), "death")],
        {1: (1975, 2019, 1.0, 0.0)},
    )
    late_claimer_leaves_all(book)

    def limited_to_the_basic_amount(*call):
        state, credited = REAL["record_at"](*call)
        if state.kind is FamilyKind.SURVIVOR:
            state = replace(state, rib_lim_benefit=state.pia)
        return state, credited

    monkeypatch.setattr(pricing, "record_at", limited_to_the_basic_amount)
    with pytest.raises(AssertionError):
        late_claimer_leaves_all(book)


def test_records_by_kind(lives):
    law = families.todays_law()
    people = pricing.people_of(lives, law)

    def record(person, year, number):
        who = people[person]
        return pricing.record_at(
            who,
            pricing.first_amount(who, law),
            month(year, number),
            law,
            families.increases(),
        )

    state, credited = record(111, 2031, 6)
    alive = pricing.worker_age_adjusted(state.pia, 44, 0, 1958, law)[1]
    assert (state.kind, state.worker.reduction_months, credited) == (
        FamilyKind.RETIREMENT,
        44,
        None,
    )
    state, credited = record(111, 2031, 7)
    assert state.kind is FamilyKind.SURVIVOR and credited is None
    assert state.rib_lim_benefit == alive < state.pia
    before, _ = record(71, 2032, 5)
    after, _ = record(71, 2032, 6)
    assert before.kind is FamilyKind.DISABILITY
    assert after.kind is FamilyKind.RETIREMENT and after.pia == before.pia
    assert record(61, 2033, 8)[0].eligibility_year == 2028
    assert record(61, 2033, 8)[0].rib_lim_benefit is None
    assert people[61].early_end == ("disability_year", 2028)
    assert people[81].early_end == ("death_year", 2023)
    assert people[111].early_end is None
    assert pricing.first_amount(people[101], law) is None
    assert pricing.first_amount(people[63], law) is None


@pytest.mark.parametrize(
    ("paid_years", "eligible", "expected"),
    [(9, 2022, False), (10, 2022, True), (1, 1985, False), (2, 1985, True)],
)
def test_stand_in_insured(paid_years, eligible, expected):
    career = {eligible - 1 - n: 1.0 for n in range(paid_years)}
    career |= {eligible: 1.0, eligible + 1: 1.0, 1970: 0.0}
    assert pricing.stand_in_insured(career, eligible, 1960) is expected


def test_pay_counts_up_to_the_year_before_the_claim(lives):
    law = families.todays_law()
    early = pricing.people_of(lives, law)[72]
    first = pricing.first_amount(early, law)
    more = {y: 1e5 if y >= 2029 else v for y, v in early.pay.items()}
    assert pricing.first_amount(replace(early, pay=more), law) == first
    more[2028] += 100_000
    assert pricing.first_amount(replace(early, pay=more), law) != first


def with_pay_in(book, year, dollars):
    """Gives the first person this pay in one more year of the career."""
    more = book.careers.tail(1).assign(year=year, earnings=dollars)
    careers = pd.concat([book.careers, more], ignore_index=True)
    return replace(book, careers=careers)


def average(book):
    law = families.todays_law()
    return pricing.first_amount(pricing.people_of(book, law)[1], law).aime


def test_pay_in_the_year_of_death_counts(monkeypatch):
    """Pay after 60 isn't indexed, and 35 years count: 420,000 / 420.

    The years at a few dollars each only bring insurance.
    """
    man = (1952, 3), "male", None, (2016, 6), None
    career = {1: (1974, 2015, 1e-4, 0.0)}
    book = small_book(monkeypatch, {1: (*man, 840)}, careers=career)
    assert average(book) == 0
    more = with_pay_in(book, 2016, 420_000.0)
    assert average(more) == 1000
    with pytest.raises(ValueError, match="pay after death"):
        with_pay_in(more, 2017, 1.0)
    with monkeypatch.context() as fault:

        def the_year_before(person):
            return person.first_date // 12 - 1

        fault.setattr(pricing, "last_counted_year", the_year_before)
        with pytest.raises(AssertionError):
            assert average(more) == 1000
    # Had he claimed in March 2016, that year would not count.
    book = small_book(monkeypatch, {1: (*man, 768)}, careers=career)
    assert average(with_pay_in(book, 2016, 420_000.0)) == 0


def test_a_given_full_benefit(monkeypatch):
    """Two men with the same full benefit, and widows of 70 and of 60.

    It is 1,000.00 at 62, in March 2024, and 1,020.00 from December on.
    - Own benefit, 60 months early: 36 x 5/9 and 24 x 5/12 percent, or 30
      percent, are taken off, 402(q)(1) and (9): 714.00.
    - A widow past full age gets his 714.00 or 82.5 percent of 1,020.00, if
      that is more, 402(e)(2)(D): 841.50, paid as 841.
    - One of exactly 60 gets 71.5 percent, 402(q)(1)(A): 729.30, which is
      under that limit, paid as 729.
    """
    man = (1962, 3), "male", None, (2025, 6), None, 744
    book = small_book(
        monkeypatch,
        {
            1: man,
            2: ((1955, 1), "female", None, None, None, None),
            3: man,
            4: ((1965, 6), "female", None, None, None, None),
        },
        [
            (1, 2, (1990, 1), (2025, 6), "death"),
            (3, 4, (1990, 1), (2025, 6), "death"),
        ],
    )

    def given_amount(person, law):
        return pricing.Basis(2024, 2000, 1000.0) if person.id % 2 else None

    def rows():
        paid = pay(book, first=month(2025, 5), last=month(2025, 6)).paid
        return paid[["person_id", "role", "dollars"]].values.tolist()

    monkeypatch.setattr(pricing, "first_amount", given_amount)
    expected = [
        [1, "retired_worker", 714],
        [3, "retired_worker", 714],
        [2, "widow", 841],
        [4, "widow", 729],
    ]
    assert rows() == expected
    # Without his reduction, the limit no longer holds the first widow.
    monkeypatch.setattr(
        pricing, "worker_age_adjusted", lambda full, *_: (full, full)
    )
    expected[2] = [2, "widow", 1020]
    assert rows() == expected


@pytest.fixture(scope="module")
def places(lives):
    """Everybody's places under today's law, by month."""
    laws = families.todays_law(), families.increases()
    case = pricing.case_of(lives, *laws, *WHOLE)
    return {now: found for now, found, _ in pricing.follow(case, WHOLE[1])}


@pytest.mark.parametrize(
    ("person", "when", "expected"),
    [
        (12, (2032, 7), None),
        (12, (2032, 8), (11, Role.SPOUSE, None)),
        (22, (2026, 4), None),
        (22, (2026, 5), (21, Role.DIVORCED_SPOUSE, None)),
        (42, (2025, 10), None),
        (42, (2025, 11), (41, Role.SURVIVING_DIVORCED_SPOUSE, None)),
        (62, (2028, 8), None),
        (62, (2028, 9), (61, Role.SPOUSE_CHILD_IN_CARE, 63)),
        (62, (2030, 3), (61, Role.SPOUSE_CHILD_IN_CARE, 63)),
        (62, (2030, 4), None),
        (62, (2033, 8), (61, Role.MOTHER_FATHER, 63)),
        (63, (2033, 8), (61, Role.CHILD, None)),
        (64, (2033, 8), (61, Role.WIDOW, None)),
        (82, (2034, 2), (81, Role.MOTHER_FATHER, 84)),
        (82, (2034, 3), None),
        (83, (2030, 8), (81, Role.CHILD, None)),
        (83, (2030, 9), None),
        (92, (2031, 1), None),
        (101, (2026, 7), (102, Role.SPOUSE, None)),
        (102, (2026, 7), None),
        (112, (2031, 6), (111, Role.SPOUSE, None)),
        (112, (2031, 7), (111, Role.WIDOW, None)),
    ],
)
def test_roles(places, person, when, expected):
    found = [
        (worker, place.role, place.child)
        for (worker, who), place in places[month(*when)].items()
        if who == person != worker
    ]
    assert found == ([] if expected is None else [expected])


def test_the_latest_marriage_that_qualifies(monkeypatch):
    """The second ex-husband's 100 months are too few; a new one ends all."""
    born = 1955, 1
    man = (born, "male", None, None, None, 744)
    book = small_book(
        monkeypatch,
        {n: man for n in (1, 2, 3)}
        | {4: (born, "female", None, None, None, 744)},
        [
            (1, 4, (1980, 1), (1990, 1), "divorce"),
            (2, 4, (1992, 1), (2000, 5), "divorce"),
            (3, 4, (2028, 1), None, ""),
        ],
        {n: (1977, 2016, 1.0, 0.0) for n in (1, 2, 3)},
    )
    paid = pay(book, first=month(2027, 12), last=month(2028, 1)).paid
    hers = paid[paid["person_id"] == 4]
    assert hers["worker_id"].tolist() == [1, 3]
    assert hers["role"].tolist() == ["divorced_spouse", "spouse"]


HER = (1963, 3), "female", None, None, None, 744
GONE = (1963, 3), "male", None, (2025, 6), None, None


def former_husbands(monkeypatch, men, woman, full, more=(), later=()):
    """The men are 1, 2 and so on, in the order of the marriages.

    Each marriage lasted ten years or more. The woman comes after the men and
    then ``more`` people, whom ``later`` marriages can name.
    """
    her = len(men) + 1
    people = dict(enumerate([*men, woman, *more], 1))
    ended = [
        (n, her, (1970 + 11 * n, 1), (1980 + 11 * n, 1), "divorce")
        for n in range(1, her)
    ]
    return small_book(monkeypatch, people, [*ended, *later], full=full)


def rows_of_3(priced):
    paid = priced.paid[priced.paid["person_id"] == 3]
    return paid[["month", "worker_id", "role", "dollars"]].values.tolist()


def test_a_former_spouse_gets_the_latest_record_that_pays(monkeypatch):
    """All three claim at 67, in January 2025, after five increases.

    - Her own full benefit is 926.20. She waited 4 months past full age for 4
      x 2/3 percent, or 24.60: 950.80, paid as 950.
    - Half of the second husband's 657.50 is less than her 926.20, so his
      record gives nothing, 402(b)(1)(D).
    - Half of the first one's 2,331.10 is 1,165.50. Less her own 950.80 that
      is 214.70, paid as 214. The two make 1,164.
    """
    men = [((1958, 1), "male", None, None, None, 804)] * 2
    woman = (1958, 1), "female", None, None, None, 804
    full = {1: 2111.5, 2: 595.8, 3: 839.1}
    book, now = former_husbands(monkeypatch, men, woman, full), WHOLE[0]

    def first_husband_pays():
        assert rows_of_3(pay(book, first=now, last=now)) == [
            [now, 1, "divorced_spouse", 214],
            [now, 3, "retired_worker", 950],
        ]

    first_husband_pays()
    monkeypatch.setattr(pricing, "entitled", lambda *_: True)
    with pytest.raises(AssertionError, match="2, 'divorced_spouse', 0"):
        first_husband_pays()


def test_a_record_once_picked_stays(monkeypatch):
    """The second husband claims a year after the first one and she do."""
    men = [((1958, 1), "male", None, None, None, age) for age in (804, 816)]
    woman = (1958, 1), "female", None, None, None, 804
    full = {1: 2111.5, 2: 2500.0, 3: 839.1}
    book = former_husbands(monkeypatch, men, woman, full)
    priced = pay(book, first=month(2025, 12), last=month(2026, 1))
    of_him = [row[1] for row in rows_of_3(priced) if row[1] != 3]
    assert of_him == [1, 1]
    assert priced.outcomes["reason"].eq("").all()


def test_an_own_claim_can_lead_to_another_record(monkeypatch):
    """Both former husbands died in January 2024, and she was 60 by then.

    - The second one's 500.00 has become 530.60. She came 74 of 84 months
      early, which costs 133.30: 397.30.
    - At 62, in March 2025, her own 1,006.90 pays 70 percent, or 704.80. That
      is more than 530.60, so his record gives nothing more, 402(e)(1)(D).
    - The first one's 900.00 has become 955.00. A benefit that starts now is
      60 months early, which costs 194.50: 760.50, less her own 704.80.
    """
    men = [((1960, 1), "male", None, (2024, 1), None, None)] * 2
    full = {1: 900.0, 2: 500.0, 3: 1006.9}
    book = former_husbands(monkeypatch, men, HER, full)
    priced = pay(book, first=month(2025, 2), last=month(2025, 3))
    assert rows_of_3(priced) == [
        [month(2025, 2), 2, "surviving_divorced_spouse", 397],
        [month(2025, 3), 1, "surviving_divorced_spouse", 55],
        [month(2025, 3), 3, "retired_worker", 704],
    ]


def test_an_increase_that_would_change_the_record(monkeypatch):
    """Both former husbands die in June 2025; she claimed that March.

    Her own 1,006.90 pays 70 percent, or 704.80, which is less than the second
    one's 704.90. The increase of December makes both 718.90, and then his
    record gives nothing more. The first one's would.
    """
    full = {1: 900.0, 2: 704.9, 3: 1006.9}
    book = former_husbands(monkeypatch, [GONE, GONE], HER, full)
    span = month(2025, 11), month(2026, 1)

    def reasons():
        priced = pay(book, "today", *span)
        account(priced, book, "today", *span)
        assert {2, 3} >= set(priced.paid["worker_id"])
        return priced.outcomes["reason"].tolist()

    change = pricing.RECORD_WOULD_CHANGE
    assert reasons() == ["", change, change]
    # The refusal lasts, also if his record would pay her again.
    with monkeypatch.context() as again:
        again.setattr(
            pricing,
            "entitled",
            lambda case, person, place, now: place.worker == 1
            or now != span[0] + 1,
        )
        assert reasons() == ["", change, change]
    # Without another record that would pay, his just ends for her.
    full[1] = 100.0
    assert reasons() == ["", "", ""]
    assert months_of(pay(book, "today", *span), 3) == {
        "2025-11": {2: 0, 3: 704},
        "2025-12": {3: 718},
        "2026-01": {3: 718},
    }


def claims(age, death=None):
    return (1963, 3), "male", None, death, None, age


#: Her own full benefit is 735.30 and pays 70 percent, or 514.70. That is less
#: than the 514.80 of a husband who died in June 2025. The increase of December
#: makes both 525.00, and his record gives nothing more, 402(e)(1)(D). Another
#: husband's 1,913.90 becomes 1,952.10, and her own 735.30 becomes 750.00.
LOSS = {"small": 514.8, "large": 1913.9}


@pytest.mark.parametrize(
    ("men", "sizes", "expected"),
    [
        # The later husband claims in January. Half of his is 976.05, less
        # 750.00 is 226.05. She is 50 months early, which costs 25 and 14 x
        # 5/12 percent: 156.35.
        (
            [GONE, claims(754)],
            ["small", "large"],
            {
                "2025-11": {1: 0, 3: 514},
                "2025-12": {3: 525},
                "2026-01": {2: 156, 3: 525},
            },
        ),
        # An earlier husband dies in January. 50 of 84 months cost 28.5 x
        # 50/84 percent: 1,620.90, less her own 525.00.
        (
            [claims(None, (2026, 1)), GONE],
            ["large", "small"],
            {
                "2025-11": {2: 0, 3: 514},
                "2025-12": {3: 525},
                "2026-01": {1: 1095, 3: 525},
            },
        ),
        # The later husband has been paid since October. In December she is
        # 51 months early on his record: 226.05 less 31.25 percent.
        (
            [GONE, claims(751)],
            ["small", "large"],
            {
                "2025-11": {1: 0, 3: 514},
                "2025-12": {2: 155, 3: 525},
                "2026-01": {2: 155, 3: 525},
            },
        ),
    ],
)
def test_a_record_ends_when_it_stops_paying(monkeypatch, men, sizes, expected):
    full = {n: LOSS[size] for n, size in enumerate(sizes, 1)} | {3: 735.3}
    book = former_husbands(monkeypatch, men, HER, full)
    span = month(2025, 11), month(2026, 1)
    priced = pay(book, "today", *span)
    assert months_of(priced, 3) == expected
    account(priced, book, "today", *span)


def test_any_earlier_marriage_that_pays_leaves_the_choice_open(monkeypatch):
    """The middle husband's 400.00 is under her own, the first one's isn't."""
    full = {1: 900.0, 2: 400.0, 3: LOSS["small"], 4: 735.3}
    book = former_husbands(monkeypatch, [GONE] * 3, HER, full)
    priced = pay(book, first=month(2025, 11), last=month(2026, 1))
    assert months_of(priced, 4) == {
        "2025-11": {3: 0, 4: 514},
        "2025-12": "refused",
        "2026-01": "refused",
    }


NEW = claims(744)
OPEN = {1: LOSS["large"], 2: LOSS["small"], 3: 735.3}


def test_a_new_marriage_settles_the_choice(monkeypatch):
    """She marries a paid worker in February 2026.

    His 1,625.00 pays 70 percent, or 1,137.50. Half of it less her own 750.00
    is 62.50, and 49 months early cost 25 and 13 x 5/12 percent: 43.40.
    """
    book = former_husbands(
        monkeypatch,
        [GONE, GONE],
        HER,
        OPEN | {4: 1593.2},
        [NEW],
        [(4, 3, (2026, 2), None, "")],
    )
    span = month(2025, 11), month(2026, 3)
    priced = pay(book, "today", *span)
    hers, his = months_of(priced, 3), months_of(priced, 4)
    assert hers["2025-11"] == {2: 0, 3: 514}
    assert hers["2025-12"] == hers["2026-01"] == "refused"
    assert hers["2026-02"] == hers["2026-03"] == {3: 525, 4: 43}
    assert his["2025-12"] == his["2026-01"] == {4: 1137}
    assert his["2026-02"] == {3: 0, 4: 1137}
    account(priced, book, "today", *span)


def test_a_marriage_without_a_benefit_settles_it_too(monkeypatch):
    """Her new husband isn't insured, and they divorce in August 2026.

    Then she can choose again. The first husband's record was the one that
    paid her from December 2025 on, though the program doesn't cover the
    change. So his 1,952.10 is 51 of 84 months early, 402(q)(6)(A)(iii), which
    costs 17.3 percent: 1,614.30, less her own 525.00.
    """
    book = former_husbands(
        monkeypatch,
        [GONE, GONE],
        HER,
        OPEN,
        [NEW],
        [(4, 3, (2026, 2), (2026, 8), "divorce")],
    )
    priced = pay(book, first=month(2026, 1), last=month(2026, 8))
    hers = months_of(priced, 3)
    assert hers["2026-01"] == "refused"
    assert hers["2026-02"] == hers["2026-07"] == {3: 525}
    assert hers["2026-08"] == {1: 1089, 3: 525}


def test_an_open_choice_lasts_while_she_is_entitled_again(monkeypatch):
    """Rounding to a dime makes the two amounts meet and part.

    His 427.10 and 70 percent of her 610.10 are 427.10 and 427.00, then 435.60
    twice, and in December 2026 444.30 and 444.20.
    """
    full = {1: 900.0, 2: 427.1, 3: 610.1}
    book = former_husbands(monkeypatch, [GONE, GONE], HER, full)
    priced = pay(book, first=month(2025, 11), last=month(2027, 1))
    hers = months_of(priced, 3)
    assert hers.pop("2025-11") == {2: 0, 3: 427}
    assert list(hers.values()) == ["refused"] * 14
    # Without the first husband's record there is nothing to choose.
    full[1] = 100.0
    priced = pay(book, first=month(2025, 11), last=month(2027, 1))
    on_his = {when for when, paid in months_of(priced, 3).items() if 2 in paid}
    assert on_his == {"2025-11", "2026-12", "2027-01"}


def test_a_benefit_that_starts_again_keeps_its_first_month(monkeypatch):
    """She claimed at 62, in January 2022, and was married again in 2023.

    Her former husband's 2,000.00 is 2,343.00 in January 2025, and her own
    300.00 is 318.30. 1,171.50 less 318.30 is 853.20. 402(q)(6) counts the 60
    months from January 2022 to full age: 35 percent, so 554.60. In January
    2027 she reaches full age, and 402(q)(7)(C) takes the 12 months without
    the benefit out: 1,218.75 less 331.00, less 30 percent, or 621.40.
    """
    her = (1960, 1), "female", None, None, None, 744
    book = small_book(
        monkeypatch,
        {
            1: ((1955, 1), "male", None, None, None, 744),
            2: ((1960, 1), "male", None, None, None, 744),
            3: her,
        },
        [
            (1, 3, (1980, 1), (1991, 1), "divorce"),
            (2, 3, (2023, 1), (2024, 1), "divorce"),
        ],
        full={1: 2000.0, 3: 300.0},
    )
    span = month(2025, 1), month(2027, 1)
    priced = pay(book, "today", *span)
    hers = months_of(priced, 3)
    assert hers["2025-01"] == {1: 554, 3: 222}
    assert hers["2026-12"] == {1: 577, 3: 231}
    assert hers["2027-01"] == {1: 621, 3: 231}


def test_a_divorce_does_not_start_the_benefit_again(monkeypatch):
    """402(b)(1): a wife and a divorced wife get the same kind of benefit.

    His 2,000.00 is 2,164.80 and her 300.00 is 306.00. Half of his less hers
    is 776.40, and the 60 months from her claim cost 35 percent: 504.60.
    """
    book = small_book(
        monkeypatch,
        {
            1: ((1960, 1), "male", None, None, None, 744),
            2: ((1963, 1), "female", None, None, None, 744),
        },
        [(1, 2, (1990, 1), (2026, 6), "divorce")],
        full={1: 2000.0, 2: 300.0},
    )
    priced = pay(book, first=month(2026, 5), last=month(2026, 6))
    rows = priced.paid[priced.paid["worker_id"].lt(priced.paid["person_id"])]
    assert rows["role"].tolist() == ["spouse", "divorced_spouse"]
    assert rows["dollars"].tolist() == [504, 504]


# A young mother, her child and the child's father.
MOTHER = (2007, 2), "female", None, None, None, None
BABY = (2024, 12), "male", (2, 1), None, None, None


def test_a_caregiver_can_be_under_18(monkeypatch):
    """She turns 18 in February 2025.

    - The father's 1,908.00 leaves the family 150 percent, 403(a)(6). So 954.00
      are for the mother and the child: 477.00 each.
    - If he dies, 75 percent of 1,916.00 are 1,437.00 for each, and both
      together are under the maximum.
    """
    span = month(2025, 1), month(2025, 2)
    pay_in_2024 = {1: (2022, 2024, 1.0, 0.0)}
    book = small_book(
        monkeypatch,
        {
            1: ((2000, 1), "male", None, None, (2025, 1), None),
            2: MOTHER,
            3: BABY,
        },
        [(1, 2, (2023, 12), None, "")],
        pay_in_2024,
        {1: 1908.0},
    )
    paid = pay(book, "today", *span).paid
    assert paid["dollars"].tolist() == [1908, 477, 477] * 2
    assert paid["role"].tolist()[1] == "spouse_child_in_care"
    book = small_book(
        monkeypatch,
        {
            1: ((2000, 1), "male", None, (2025, 1), None, None),
            2: MOTHER,
            3: BABY,
        },
        [(1, 2, (2023, 12), (2025, 1), "death")],
        full={1: 1916.0},
    )
    paid = pay(book, "today", *span).paid
    assert paid["dollars"].tolist() == [1437, 1437] * 2
    assert paid["role"].tolist() == ["mother_father", "child"] * 2


def test_a_married_child_gets_no_childs_benefit(monkeypatch):
    """402(d)(1)(D). The mother's own father has been paid since 2022."""
    hers = (*MOTHER[:2], (4, None), *MOTHER[3:])
    people = {
        1: ((2000, 1), "male", None, None, (2025, 1), None),
        2: hers,
        3: BABY,
        4: ((1960, 1), "male", None, None, None, 744),
    }
    book = small_book(
        monkeypatch,
        people,
        [(1, 2, (2023, 12), None, "")],
        {1: (2022, 2024, 1.0, 0.0)},
        {1: 1908.0, 4: 1000.0},
    )
    priced = pay(book, first=month(2025, 1), last=month(2025, 1))
    assert months_of(priced, 2) == {"2025-01": {1: 477}}
    # Before the marriage she was a child on her father's record.
    law, rises = families.todays_law(), families.increases()
    case = pricing.case_of(book, law, rises, *WHOLE)
    on_his = {
        now: (4, 2) in places
        for now, places, _ in pricing.follow(case, month(2025, 1))
    }
    assert on_his[month(2023, 11)] and not on_his[month(2023, 12)]
    # Once the marriage has ended, what the law says depends on the past.
    people[1] = (2000, 1), "male", None, (2025, 1), None, None
    with pytest.raises(ValueError, match="a marriage that ended before 18"):
        small_book(
            monkeypatch,
            people,
            [(1, 2, (2023, 12), (2025, 1), "death")],
        )


@pytest.mark.parametrize(
    ("claim", "death", "when", "widow"),
    [(804, (2025, 6), 6, 1375), (804, (2024, 10), 1, 1327)]
    + [(None, (2024, 7), 1, 1359)],
)
def test_a_widow_with_credits_and_a_child(
    monkeypatch, claim, death, when, widow
):
    """Nobody was a widow in May 1978, because he lived until 2024 or 2025.

    His 1,711.60 gets 8 percent a year for waiting: 6 months, or 12 if he died
    at 67 and 6 months without a claim. She is 67, 75 or 78 of 84 months early:
    1,780.00 less 22.7 or 25.4 percent, and 1,848.50 less 26.5 percent. The
    child gets 75 percent of 1,711.60. All are under the maximum of 3,138.90.
    """
    book = small_book(
        monkeypatch,
        {
            1: ((1957, 1), "male", None, death, None, claim),
            2: ((1964, 1), "female", None, None, None, None),
            3: ((2011, 1), "male", (2, 1), None, None, None),
        },
        [(1, 2, (1990, 1), death, "death")],
        full={1: 1520.0},
    )
    now = month(2025, when)
    paid = pay(book, first=now, last=now).paid
    assert paid["role"].tolist() == ["widow", "child"]
    assert paid["dollars"].tolist() == [widow, 1283]


def test_a_death_before_june_1978_leaves_the_history_open(lives, monkeypatch):
    """Somebody could have been a widow in May 1978 if he died by then."""
    law, rises = families.todays_law(), families.increases()
    him = pricing.people_of(lives, law)[111]
    basis = pricing.first_amount(him, law)
    for last_month, protected in ((5, None), (6, False)):
        dead = replace(him, death=month(1978, last_month))
        state, _ = pricing.record_at(dead, basis, SPAN[0], law, rises)
        assert state.kind is FamilyKind.SURVIVOR
        assert state.widow_drc_savings_clause is protected
    # The increases start in 1983, so such a book stops before any amount.
    book = small_book(
        monkeypatch,
        {
            1: ((1929, 1), "male", None, (1978, 5), None, None),
            2: ((1935, 1), "female", None, None, None, None),
        },
        [(1, 2, (1955, 1), (1978, 5), "death")],
        full={1: 300.0},
    )
    with pytest.raises(ValueError, match="increases: none for December 1978"):
        pay(book)


def test_a_record_that_is_refused_counts_as_one_that_pays(monkeypatch):
    """The payment rules refuse a widow with her own benefit born by 1928.

    ``cover`` takes such a record for the largest, because it could be.
    """
    men = [((1960, 1), "male", None, (2024, 1), None, None)] * 2
    woman = (1963, 3), "female", None, None, None, 744
    full = {1: 900.0, 2: 500.0, 3: 1006.9}
    book, now = former_husbands(monkeypatch, men, woman, full), SPAN[0]
    laws = families.todays_law(), families.increases()
    case = pricing.case_of(book, *laws, *SPAN)
    place = pricing.Place(2, Role.SURVIVING_DIVORCED_SPOUSE)
    assert not pricing.entitled(case, case.people[3], place, now)
    assert cover.dollars_from(case, case.people[3], place, now) == 0
    older = replace(case.people[3], born=month(1928, 1), early=0)
    bases = case.bases | {3: pricing.Basis(1990, 2000, 1006.9)}
    case = replace(case, people=case.people | {3: older}, bases=bases)
    assert pricing.entitled(case, older, place, now)
    assert cover.dollars_from(case, older, place, now) == float("inf")


def test_a_short_marriage_leaves_only_the_care_of_a_child(lives):
    law = families.todays_law()
    people = pricing.people_of(lives, law)
    his, hers, now = people[41], people[42], month(2026, 1)
    link = hers.marriages[0]
    enough = link._replace(start=link.end - 120)
    short = link._replace(start=link.end - 119)
    role = pricing.adult_role
    hers = replace(hers, marriages=(enough,))
    assert role(hers, his, enough, 9, now) is Role.SURVIVING_DIVORCED_SPOUSE
    hers = replace(hers, marriages=(short,))
    assert role(hers, his, short, 9, now) is Role.MOTHER_FATHER
    assert role(hers, his, short, None, now) is None
    younger = replace(hers, born=hers.born + 60)
    assert role(younger, his, short, 9, now) is Role.MOTHER_FATHER
    younger = replace(younger, marriages=(enough,))
    assert role(younger, his, enough, None, now) is None


def no_past():
    return pricing.Past(*({} for _ in pricing.Past._fields))


@pytest.mark.parametrize(
    ("person", "role", "when", "today", "changed"),
    [
        (72, Role.SPOUSE, (2029, 4), 60, 48),
        (22, Role.DIVORCED_SPOUSE, (2026, 5), 36, 36),
        (64, Role.WIDOW, (2033, 8), 78, 78),
        (112, Role.WIDOW, (2031, 7), 0, 0),
        (72, Role.SPOUSE_CHILD_IN_CARE, (2029, 4), 0, 0),
    ],
)
def test_reduction_months(lives, person, role, when, today, changed):
    for law, months in (
        (LAWS["today"](), today),
        (LAWS["changed"](), changed),
    ):
        people = pricing.people_of(lives, law)
        case = pricing.Case(people, {}, law, {})
        child = 9 if role is Role.SPOUSE_CHILD_IN_CARE else None
        place, past = pricing.Place(0, role, child), no_past()
        now = month(*when)
        start = pricing.start_of(case, people[person], place, past, now)
        assert start == (months, False)


def parents_who_divorce(monkeypatch, divorce, birth, death):
    """She is disabled, and he claims at 62, in January 2025."""
    people = {
        1: ((1985, 1), "female", None, None, (2024, 1), None),
        2: ((1963, 1), "male", None, None, None, 744),
        3: (birth, "male", (1, 2), death, None, None),
    }
    links = [(1, 2, (2010, 1), divorce, "divorce")]
    return small_book(monkeypatch, people, links, full={1: 1822.0})


def test_care_after_a_divorce_is_left_out_at_full_age(monkeypatch):
    """They divorce in January 2026. The child lives from July 2026 to 2027.

    - Half of her 1,895.50 is 947.75, which isn't reduced while the child is
      in his care, 402(q)(5)(A)(ii).
    - Her 1,822.00 is 2,051.60 from December 2029 on, and half is 1,025.80.
      The 60 months from his claim to 67 cost 25 and 24 x 5/12 percent: 666.70.
    - At 67 the 12 months of care are taken out, 402(q)(7)(B). The other 48
      cost 25 and 12 x 5/12 percent: 718.00.
    """
    book = parents_who_divorce(monkeypatch, (2026, 1), (2026, 7), (2027, 7))
    span = month(2026, 8), month(2030, 1)
    priced = pay(book, "today", *span)
    his = months_of(priced, 2)
    assert his["2026-08"] == {1: 947}
    assert his["2029-12"] == {1: 666}
    assert his["2030-01"] == {1: 718}
    account(priced, book, "today", *span)


def test_the_first_month_as_a_divorced_spouse_is_the_one_asked(monkeypatch):
    """Born in February 2025, a child dies in April; they divorce in March.

    His first month, January, was without the child: half of her 1,858.40 less
    35 percent. As a divorced spouse his first one is March, with the child.
    What he gets once that care ends, the payment rules don't say.
    """
    book = parents_who_divorce(monkeypatch, (2025, 3), (2025, 2), (2025, 4))
    priced = pay(book, first=month(2025, 1), last=month(2025, 4))
    his = months_of(priced, 2)
    assert his["2025-01"] == {1: 603}
    assert his["2025-03"] == {1: 929}
    assert his["2025-04"] == "refused"
    reasons = priced.outcomes["reason"].tolist()
    assert reasons == ["", "", "", "divorced_spouse_care_history"]


@pytest.mark.parametrize(
    ("born", "then"), [(1962, "divorced_spouse_care_history"), (1956, "")]
)
def test_a_divorced_spouse_whose_care_of_a_child_ends(monkeypatch, born, then):
    """What her first month had in care stays true, and stops the payment.

    But not at 70: she had the child in care up to full retirement age, so
    there is no month that would reduce her benefit, 402(q)(7)(B).
    """
    book = small_book(
        monkeypatch,
        {
            1: ((1955, 1), "male", None, None, None, 744),
            2: ((born, 1), "female", None, None, None, 744),
            3: ((2010, 6), "male", (2, 1), None, None, None),
        },
        [(1, 2, (1980, 1), (2015, 1), "divorce")],
        {1: (1977, 2016, 1.0, 0.0)},
    )
    span = month(2026, 5), month(2026, 6)
    priced = pay(book, "today", *span)
    assert priced.outcomes["reason"].tolist() == ["", then]
    may, june = months_of(priced, 2).values()
    assert june == ("refused" if then else may)
    account(priced, book, "today", *span)


def test_a_record_that_pays_again_after_a_gap(monkeypatch):
    """The child turns 18 in December 2025, the widow 60 in February 2026.

    The father's 1,000.00 is 1,104.00 in November, and the child gets 75
    percent. From December on it's 1,126.00, and the widow gets 71.5 percent.
    """
    book = small_book(
        monkeypatch,
        {
            1: ((1965, 1), "male", None, (2020, 1), None, None),
            2: ((1966, 2), "female", None, None, None, 804),
            3: ((2007, 12), "male", (2, 1), None, None, None),
        },
        [(1, 2, (1995, 1), (2020, 1), "death")],
        full={1: 1000.0},
    )
    span = month(2025, 11), month(2026, 2)
    priced = pay(book, "today", *span)
    assert months_of(priced, 3) == {"2025-11": {1: 828}}
    assert months_of(priced, 2) == {"2026-02": {1: 805}}
    account(priced, book, "today", *span)


def test_a_refusal_outlasts_a_gap(monkeypatch):
    """The family of ``test_a_refusal_outlasts_a_later_start``, and longer.

    The father dies in January 2026. The child turns 18 in December 2027 and
    the widow 60 in January 2028, so nobody is on the record for a month.
    """
    book = small_book(
        monkeypatch,
        {
            1: ((1963, 3), "male", None, (2026, 1), None, 744),
            2: ((1968, 1), "female", None, None, None, 804),
            3: ((2009, 12), "male", (2, 1), None, None, None),
        },
        [(1, 2, (2005, 1), (2026, 1), "death")],
        {1: (1985, 2024, 1.0, 0.0)},
    )
    for first in (month(2027, 11), month(2028, 1)):
        priced = pay(book, first=first, last=month(2028, 2))
        reasons = set(priced.outcomes["reason"])
        assert reasons == {"savings_clause_membership_change"}
        assert months_of(priced, 2) == {
            "2028-01": "refused",
            "2028-02": "refused",
        }


@pytest.mark.parametrize("born", [(2024, 6), (2026, 1)])
def test_a_refused_december_leaves_open_what_is_protected(monkeypatch, born):
    """Of two children, whom the maximum cuts, one dies in December 2026.

    That is the month of an increase, so 403(a)(5) can protect November's
    total. His former wife had the child who dies in care when they divorced,
    so December is refused for that reason. She marries again in January.

    - With the other child, all later months have to be refused, as they are
      in a family without her.
    - If that child dies in January, he's alone, and there is nobody whose
      benefit a higher total could raise. His 2,000.00 has become 2,080.80
      and pays 70 percent, or 1,456.50.
    """
    claims_at_62 = (1963, 3), "male", None, None, None, 744
    people = {
        1: claims_at_62,
        2: ((1963, 3), "female", None, None, None, 744),
        3: claims_at_62,
        4: (born, "male", (1, 2), (2026, 12), None, None),
        5: ((2015, 6), "male", (1, None), None, None, None),
        11: claims_at_62,
        12: ((2015, 6), "male", (11, None), None, None, None),
        13: ((2015, 6), "male", (11, None), None, None, None),
    }
    links = [
        (1, 2, (1990, 1), (2026, 3), "divorce"),
        (3, 2, (2027, 1), None, ""),
    ]
    span = month(2026, 11), month(2027, 2)
    december = "divorced_spouse_care_history"

    def reasons():
        full = {1: 2000.0, 11: 2000.0}
        book = small_book(monkeypatch, people, links, full=full)
        priced = pay(book, "today", *span)
        account(priced, book, "today", *span)
        found = priced.outcomes.set_index("group")["reason"]
        # Another family, which the maximum cuts too, is paid all the time.
        assert found[11].tolist() == [""] * 4
        return found[1].tolist(), months_of(priced, 1)

    unknown = "savings_clause_history_unknown"
    assert reasons()[0] == ["", december, unknown, unknown]
    other = people[5]
    people[5] = *other[:3], (2027, 1), None, None
    alone, his = reasons()
    assert alone == ["", december, "", ""]
    assert his["2027-01"] == his["2027-02"] == {1: 1456}
    # A family without her, in which the payment rules see it themselves.
    people[5], links[:] = other, []
    people[4] = born, "male", (1, None), (2026, 12), None, None
    assert reasons()[0] == ["", *["savings_clause_membership_change"] * 3]


def two_linked_workers(monkeypatch, changes=()):
    """Workers 1 and 3 are married to each other up to December 2026.

    Before, each was married to somebody without a record, 2 and 4, for 35
    years. A child of each couple, 5 and 6, was born just before the divorce.
    When 6 dies in November 2026 and 5 in December, first the record of 3 and
    then that of 1 is refused, because a divorced spouse's care of a child
    has ended. In January 2 and 4 marry. Child 7 has worker 1 alone.

    Both workers' 1,892.80 at 62 becomes 1,930.60 and then 1,969.20, and the
    family maximum of 3,444.00 becomes 3,512.80 and 3,583.00. In November it
    leaves 1,582.20 to 5 and 7, who would get 965.30 each.
    """
    people = {n: claims(744) for n in (1, 2, 3, 4)} | {
        5: ((2025, 4), "male", (1, 2), (2026, 12), None, None),
        6: ((2025, 4), "male", (3, 4), (2026, 11), None, None),
        7: ((2015, 6), "male", (1, None), None, None, None),
    }
    links = [
        (1, 2, (1990, 1), (2025, 5), "divorce"),
        (3, 4, (1990, 1), (2025, 5), "divorce"),
        (1, 3, (2025, 6), (2026, 12), "divorce"),
        (2, 4, (2027, 1), None, ""),
    ]
    pay_of_both = dict.fromkeys((1, 3), (1985, 2024, 1.0, 0.0))
    return small_book(monkeypatch, people | dict(changes), links, pay_of_both)


def reasons_by_month(priced):
    """The reason of each group, by month."""
    found = {}
    for row in priced.outcomes.itertuples():
        found.setdefault(month_text(row.month), {})[row.group] = row.reason
    return found


CARE_ENDED = "divorced_spouse_care_history"


@pytest.mark.parametrize("law", LAWS)
@pytest.mark.parametrize(
    "changes",
    [
        {},
        # Child 7 dies in January, and another one is born.
        {
            7: ((2015, 6), "male", (1, None), (2027, 1), None, None),
            8: ((2027, 1), "male", (1, None), None, None, None),
        },
    ],
)
def test_a_refused_november_can_hide_a_cut(monkeypatch, changes, law):
    """November is refused for the record of 3, which is linked with 1's.

    So nobody sees that the maximum cut the benefits on the record of 1. In
    December that record is refused itself, just as benefits rise, and what
    403(a)(5) protects from then on stays open. Worker 3 is alone in January,
    and 70 percent of 1,969.20 are 1,378.40.
    """
    book = two_linked_workers(monkeypatch, changes)
    november, january = month(2026, 11), month(2027, 1)
    for first in (january, november):
        priced = pay(book, law, first, january)
        account(priced, book, law, first, january)
        found = reasons_by_month(priced)
        assert found["2027-01"] == {1: "savings_clause_history_unknown", 3: ""}
        assert months_of(priced, 1)["2027-01"] == "refused"
        assert months_of(priced, 3)["2027-01"] == {3: 1378}
    assert found["2026-11"] == {1: CARE_ENDED}
    assert found["2026-12"] == {1: CARE_ENDED, 3: CARE_ENDED}


def test_a_hidden_cut_on_the_second_record(monkeypatch):
    """Here the workers stay married, and the cut is on the record of 3.

    November is refused for the record of 1, whose child 5 dies, and December
    for that of 3, whose child 6 does. The maximum had cut 6 and 7. Child 7
    turns 18 in March 2027: up to then the household is refused, and from then
    on nobody is left whose benefit a protected total could raise.
    """
    dead = claims(744, (2027, 1))
    book = small_book(
        monkeypatch,
        {
            1: claims(744),
            2: dead,
            3: ((1962, 8), *dead[1:3], None, None, 744),
            4: dead,
            5: ((2025, 4), "male", (1, 2), (2026, 11), None, None),
            6: ((2025, 4), "male", (3, 4), (2026, 12), None, None),
            7: ((2009, 3), "male", (3, None), None, None, None),
        },
        [
            (1, 2, (1990, 1), (2025, 5), "divorce"),
            (3, 4, (1990, 1), (2025, 5), "divorce"),
            (1, 3, (2025, 6), None, ""),
        ],
        {1: (1985, 2024, 1.0, 0.0), 3: (1985, 2024, 0.6, 0.0)},
    )
    span = month(2026, 11), month(2027, 3)
    priced = pay(book, "today", *span)
    account(priced, book, "today", *span)
    open_ = "savings_clause_history_unknown"
    assert reasons_by_month(priced) == {
        "2026-11": {1: CARE_ENDED},
        "2026-12": {1: CARE_ENDED},
        "2027-01": {1: open_},
        "2027-02": {1: open_},
        "2027-03": {1: ""},
    }


def test_what_is_protected_stays_open_after_the_next_increase(monkeypatch):
    """Child 7 stays on the record of 1, and benefits rise in December 2027."""
    book = two_linked_workers(monkeypatch)
    span = month(2027, 1), month(2028, 2)
    reasons = reasons_by_month(pay(book, "today", *span))
    assert len(reasons) == 14
    for when, found in reasons.items():
        assert found[1] == "savings_clause_history_unknown", when


@pytest.mark.parametrize("law", LAWS)
def test_a_december_that_is_worked_out_settles_november(monkeypatch, law):
    """The same people, but child 5 lives on.

    November is refused for the record of 3 as before. December is worked out
    for the record of 1, whose members are the same: the maximum leaves
    1,613.80 to the two children, 806.90 each. The payment rules have seen
    both months, and the later ones are paid.
    """
    lives_on = {5: ((2025, 4), "male", (1, 2), None, None, None)}
    book = two_linked_workers(monkeypatch, lives_on)
    span = month(2026, 11), month(2027, 1)
    priced = pay(book, law, *span)
    account(priced, book, law, *span)
    assert reasons_by_month(priced) == {
        "2026-11": {1: CARE_ENDED},
        "2026-12": {1: "", 3: CARE_ENDED},
        "2027-01": {1: "", 3: ""},
    }
    for person, dollars in ((1, 1378), (5, 806), (7, 806)):
        his = months_of(priced, person)
        assert his["2026-12"] == his["2027-01"] == {1: dollars}


def test_everybody_leaves_a_record_as_benefits_rise(monkeypatch):
    """A widow and a child share the maximum up to November 2025.

    The child turns 18 and the widow dies in December. With nobody left the
    total falls just as the amounts rise, and what 403(a)(5) protects then is
    open. So the divorced wife, who turns 60 in February, is refused.
    """
    book = small_book(
        monkeypatch,
        {
            1: ((1962, 1), "male", None, (2020, 1), None, None),
            2: ((1964, 1), "female", None, (2025, 12), None, None),
            3: ((2007, 12), "male", (2, 1), None, None, None),
            4: ((1966, 2), "female", None, None, None, None),
        },
        [
            (1, 4, (1985, 1), (1996, 1), "divorce"),
            (1, 2, (1997, 1), (2020, 1), "death"),
        ],
        full={1: 800.0},
    )
    priced = pay(book, first=month(2025, 11), last=month(2026, 2))
    assert priced.outcomes["month"].tolist() == [
        span := month(2025, 11),
        span + 3,
    ]
    assert priced.outcomes["reason"].tolist() == [
        "",
        "savings_clause_membership_change",
    ]


@settings(max_examples=50, deadline=None, database=None)
@given(
    st.dictionaries(
        st.integers(1, 12), st.sets(st.integers(1, 12), max_size=3)
    )
)
def test_linked_records_share_nobody_across_groups(members):
    members = {w: {w, *people} for w, people in members.items()}
    groups = pricing.linked(members)
    assert sorted(w for g in groups for w in g) == sorted(members)
    reach = [set().union(*(members[w] for w in g)) for g in groups]
    assert sum(map(len, reach)) == len(set().union(*reach))
    for group, people in zip(groups, reach, strict=True):
        joined, left = {group[0]}, set(group[1:])
        while more := {
            w
            for w in left
            if members[w] & set().union(*(members[j] for j in joined))
        }:
            joined, left = joined | more, left - more
        assert not left and people


# Credits for a late claim ---------------------------------------------------


@pytest.mark.parametrize(
    ("born", "age", "expected"),
    [
        ((1958, 7), 804, {"2025-07": 1104, "2025-12": 1126, "2026-01": 1156}),
        ((1959, 1), 806, {"2026-03": 1118, "2027-01": 1156}),
        ((1956, 7), 836, {"2026-03": 1468, "2026-06": 1468, "2026-07": 1483}),
    ],
)
def test_a_year_pays_the_credits_from_before_it(
    monkeypatch, born, age, expected
):
    """402(w)(3): the credits up to December count from January on.

    His 1,000.00 at 62 is 1,104.00 after five increases, 1,126.00 after six
    and 1,171.40 after eight. A month of waiting brings 2/3 percent of that.

    - He is of full age in March 2025 and claims in July. None of the 4 months
      lies before 2025, so it's 1,104.00, and 1,126.00 from December on. In
      January 2026 all 4 count, for 30.00.
    - He is of full age in November 2025 and claims in March 2026. Two of the
      4 months lie before 2026, for 14.70: 1,118.70. In January 2027 all 4
      bring 30.00 on 1,126.00.
    - He is of full age in November 2022 and claims in March 2026. Of the 40
      months 38 lie before 2026, for 296.70: 1,468.10. In July he turns 70,
      and all 40 bring 312.30: 1,483.70.
    """
    man = born, "male", None, None, None, age
    book = small_book(monkeypatch, {1: man}, full={1: 1000.0})
    first, *_, last = (month(*map(int, when.split("-"))) for when in expected)
    his = months_of(pay(book, first=first, last=last), 1)
    assert min(his) == min(expected)
    assert {when: his[when][1] for when in expected} == expected


def from_january_only(worker, now):
    """402(w)(3) without the exception for the month of turning 70."""
    late = worker.late
    if worker.retire is not None:
        late -= max(0, worker.retire - now // 12 * 12)
    return max(0, late)


def test_a_claim_at_70_brings_all_credits_at_once(monkeypatch):
    """Born in July 1956, he claims at 70, 44 months after full age.

    They bring 343.60 on 1,171.40: 1,515.00. Only 38 of them lie before the
    January of that year, for 296.70: 1,468.10.
    """
    man = (1956, 7), "male", None, None, None, 840
    book = small_book(monkeypatch, {1: man}, full={1: 1000.0})
    now = month(2026, 7)

    def his():
        return months_of(pay(book, first=now, last=now), 1)["2026-07"][1]

    assert his() == 1515
    monkeypatch.setattr(pricing, "credits_at", from_january_only)
    assert his() == 1468


def test_a_widow_gets_all_credits_at_once(monkeypatch):
    """He claims 4 months late, in July 2025, and dies in October.

    In September he gets 1,104.00 without credits. For her 402(e)(2)(C) counts
    all of them, 29.40: 1,133.40. She is of full age.
    """
    book = small_book(
        monkeypatch,
        {
            1: ((1958, 7), "male", None, (2025, 10), None, 804),
            2: ((1957, 1), "female", None, None, None, None),
        },
        [(1, 2, (1985, 1), (2025, 10), "death")],
        full={1: 1000.0},
    )

    def his_and_hers():
        priced = pay(book, first=month(2025, 9), last=month(2025, 10))
        return months_of(priced, 1), months_of(priced, 2)

    his = {"2025-09": {1: 1104}}
    assert his_and_hers() == (his, {"2025-10": {1: 1133}})

    def january_for_the_dead_too(worker, basis, now, *more):
        late = from_january_only(worker, now)
        return REAL["record_at"](replace(worker, late=late), basis, now, *more)

    monkeypatch.setattr(pricing, "record_at", january_for_the_dead_too)
    assert his_and_hers() == (his, {"2025-10": {1: 1104}})


def test_a_wifes_own_credits_count_from_january(whole):
    """Person 112 is of full age in July 2025 and claims in November.

    - In November her own amount is 652.60. Half of her husband's 1,993.20 is
      996.60, and the rest of it 344.00.
    - The increase makes them 665.60 and 2,033.00: 350.90 are left.
    - In January her 4 months bring 17.70: 683.30, which leaves 333.20.
    """
    for law in LAWS:
        span = month(2025, 11), month(2026, 1)
        assert months_of(cut(whole[law], *span), 112) == {
            "2025-11": {111: 344, 112: 652},
            "2025-12": {111: 350, 112: 665},
            "2026-01": {111: 333, 112: 683},
        }


def test_own_credits_in_january_can_end_a_record(monkeypatch):
    """She claims 4 months late, in July 2025. The two men died in June.

    - In December her 1,000.00 of 2020 is 1,126.00, and the later husband's
      1,050.00 of 2022 is 1,136.40, so his record pays 10.40 more.
    - In January her credits make it 1,156.00, and his record ends for her.
      The earlier husband's 1,298.70 would pay instead, and the program
      doesn't cover that change.
    """
    men = [((1960, 1), "male", None, (2025, 6), None, None)] * 2
    woman = (1958, 7), "female", None, None, None, 804
    full = {1: 1200.0, 2: 1050.0, 3: 1000.0}
    book = former_husbands(monkeypatch, men, woman, full)
    priced = pay(book, first=month(2025, 12), last=month(2026, 1))
    hers = months_of(priced, 3)
    assert hers == {"2025-12": {2: 10, 3: 1126}, "2026-01": "refused"}
    reasons = priced.outcomes["reason"].tolist()
    assert reasons == ["", pricing.RECORD_WOULD_CHANGE]


# The reduction for age, counted a second way --------------------------------

NOTHING, REDUCED, CARE = "no benefit", "reduced", "child in care"


class Count(NamedTuple):
    """What 402(q) keeps of the months of one benefit, up to some month.

    ``period`` counts the months of the reduction period of paragraph (6) so
    far, and ``kept`` those that paragraph (7) leaves in it. ``care`` says if
    a child was in care in the first month as a divorced spouse.
    """

    begun: bool = False
    period: int = 0
    kept: int = 0
    care: bool | None = None

    def then(self, state, age, full, widow, divorced):
        begun, period, kept, care = self
        if age == full or (widow and age == 744):
            # (1)(B)(ii): what (7) excludes is taken out in these two months.
            period = kept
        # A spouse's period begins in the first month without a child in
        # care, (5)(C) and (6)(A)(ii), and a widow's in the first month at
        # all. It ends with the month before full retirement age, (6)(B).
        begun = begun or state == REDUCED
        if begun and age < full:
            period, kept = period + 1, kept + (state == REDUCED)
        if divorced and care is None and state != NOTHING:
            care = state == CARE
        return Count(begun, period, kept, care)

    def months(self, age, full):
        return self.period + max(0, full - 1 - age)


#: The worker's full benefit in January 2026, when he claims or dies.
FULL = 2000
REFUSAL = "divorced_spouse_care_history"


@cache
def dollars_by_hand(months, care, state, widow, divorced):
    """402(q)(1) and (9), or why the payment rules refuse the month."""
    if widow:
        lost = Fraction(FULL * 285 * months, 1000 * 84)
        return int(FULL - Fraction(-(-lost * 10 // 1), 10))
    if state == CARE:
        # The child shares what the family maximum leaves with a wife, but
        # not with a divorced wife.
        return FULL // 2 if divorced else "paid"
    if care and months:
        return REFUSAL
    first, later = min(months, 36), max(0, months - 36)
    percent = first * Fraction(25, 36) + later * Fraction(5, 12)
    return int(Fraction(FULL, 2) * (100 - percent) / 100)


def places_of(state, widow, divorced):
    """What the state means for person 2, on the record of 1."""
    child = 3 if state == CARE else None
    if widow:
        role = Role.WIDOW
    elif divorced:
        role = Role.DIVORCED_SPOUSE
    else:
        role = Role.SPOUSE if child is None else Role.SPOUSE_CHILD_IN_CARE
    return [] if state == NOTHING else [pricing.Place(1, role, child)]


def one_benefit(monkeypatch, law, born, widow):
    """A case of three people, and what the payment rules give person 2."""
    now, dead = month(2026, 1), (2026, 1) if widow else None
    book = small_book(
        monkeypatch,
        {
            1: ((1964, 1), "male", None, dead, None, None if widow else 744),
            2: (born, "female", None, None, None, None),
            3: ((2025, 1), "female", (1, 2), None, None, None),
        },
        full={1: float(FULL)},
    )
    laws = LAWS[law](), families.increases()
    case, answers = pricing.case_of(book, *laws, now, now), {}

    def ask(place):
        states, there = {1: case.record(1, now)}, {2: place}
        if place.child:
            there[3] = pricing.Place(1, Role.CHILD)
        try:
            found = family_benefits(
                states[1][0],
                [
                    pricing.beneficiary(one, case.people[p], states)
                    for p, one in there.items()
                ],
                payment_month=pricing.year_month(now),
                params=case.law,
                standalone=True,
            )
        except FamilyConfigurationUnsupported as refused:
            return refused.reason.value
        return found.beneficiaries[0].whole_dollar_auxiliary

    def answer(place):
        if place not in answers:
            answers[place] = ask(place)
        return answers[place]

    return case, answer


def every_history(monkeypatch, law, born, widow, states, divorces):
    """Counts the reduction of every history twice, month by month to 70.

    A history has one state in each stretch between the ages that matter: the
    first month and the one after it, 62, the month before full retirement
    age, that age, the month after it, and 70; also 64, for more orders before
    that. A divorce comes at the start of a stretch, or never. Returns how
    many histories have no refused month, and how many have one.
    """
    case, answer = one_benefit(monkeypatch, law, born, widow)
    birth, first = case.people[2].born, 720 if widow else 744
    full = 804 if widow else case.law.fra_months(born[0])
    cuts = {first, first + 1, 744, 745, 768}
    cuts |= {full - 1, full, full + 1, 840, 841}
    stretches = [range(*pair) for pair in pairwise(sorted(cuts))]
    there, ended, wrong = [], Counter(), []

    def options_for(_, person, *more):
        return there if person.id == 2 else []

    monkeypatch.setattr(pricing, "options_for", options_for)

    def go_on(so_far, past, count, refused, divorce):
        if len(so_far) == len(stretches):
            ended[refused] += 1
            return
        divorced = len(so_far) >= divorce
        for state in states:
            there[:] = places_of(state, widow, divorced)
            mine, by_law, odd = deepcopy(past), count, refused
            for age in stretches[len(so_far)]:
                now = birth + age
                places, mine = pricing.places_at(case, now, mine)
                by_law = by_law.then(state, age, full, widow, divorced)
                place = places.get((1, 2))
                assert not mine.open_ and bool(place) == (state != NOTHING)
                if place is None:
                    continue
                months = by_law.months(age, full), bool(by_law.care)
                right = dollars_by_hand(*months, state, widow, divorced)
                found, start = answer(place), place.start
                if right == "paid" and isinstance(found, int):
                    right = found
                if state == CARE:
                    # Not reduced now, whatever the other months were.
                    months = 0, months[1]
                if found != right or start != months:
                    wrong.append(
                        f"{(*so_far, state)}, divorce {divorce}, age {age}:"
                        f" {start} pays {found}, not {months} and {right}"
                    )
                odd |= found == REFUSAL
            go_on((*so_far, state), mine, by_law, odd, divorce)

    for divorce in divorces:
        go_on((), no_past(), Count(), False, divorce)
    assert not wrong, f"{len(wrong)} months are wrong. {wrong[0]}"
    return ended[False], ended[True]


#: In the seven stretches of a spouse's history; the last one is never.
DIVORCES = range(8)


@pytest.mark.parametrize(
    ("law", "born"), [("today", (1964, 1)), ("changed", (1965, 1))]
)
def test_every_history_of_a_spouses_reduction(monkeypatch, law, born):
    """3 states in 7 stretches make 2,187 histories for each divorce.

    The payment rules refuse 2,918. In all of them a child was in care in the
    first month as a divorced spouse, and a reduced month follows.
    """
    states = NOTHING, REDUCED, CARE
    found = every_history(monkeypatch, law, born, False, states, DIVORCES)
    assert found == (8 * 3**7 - 2918, 2918)


def test_every_history_of_a_widows_reduction(monkeypatch):
    """From 60 on there are 9 stretches, and 2 states make 512 histories."""
    states = NOTHING, REDUCED
    found = every_history(monkeypatch, "today", (1964, 1), True, states, [9])
    assert found == (512, 0)


# The rows -------------------------------------------------------------------


def own_twice(*call):
    rows, outcome, records = REAL["read_outcome"](*call)
    own = [r for r in rows if r[4] in pricing.OWN_ROLE.values()]
    return rows + own, outcome, records


def refusal_as_zero(*call):
    rows, (now, group, people, dollars, _), records = REAL["read_outcome"](
        *call
    )
    rows = [(*r[:4], "spouse", 0) if r[5] is None else r for r in rows]
    dollars = 0 if dollars is None else dollars
    return rows, (now, group, people, dollars, ""), records


def refused_rows_dropped(*call):
    rows, outcome, records = REAL["read_outcome"](*call)
    return [r for r in rows if r[5] is not None], outcome, records


def test_accounts(lives, whole, monkeypatch):
    for law in LAWS:
        priced = whole[law]
        assert priced.calls["paid"] and priced.calls["refused"]
        account(priced, lives, law, *WHOLE)
    account(pay(lives), lives)
    for fault, message in (
        (own_twice, "has the rows"),
        (refusal_as_zero, "months got lost"),
        (refused_rows_dropped, "has the rows"),
    ):
        monkeypatch.setattr(pricing, "read_outcome", fault)
        priced = pay(lives)
        with pytest.raises(AssertionError, match=message):
            account(priced, lives)


def zero_rows_gone(priced):
    kept = priced.paid["dollars"].ne(0).fillna(True)
    return priced._replace(paid=priced.paid[kept])


def another_person(priced, rows, person):
    paid = priced.paid.copy()
    assert rows.any()
    paid.loc[rows, "person_id"] = person
    return priced._replace(paid=paid)


def a_dead_worker_for_a_refused_child(priced):
    child = priced.paid["person_id"].eq(93)
    return another_person(
        priced, child & priced.paid["role"].eq("refused"), 81
    )


def a_payment_before_birth(priced):
    child = priced.paid["person_id"].eq(83)
    return another_person(
        priced, child & priced.paid["month"].eq(WHOLE[0]), 63
    )


def a_month_gone(priced):
    now = month(2028, 1)
    kept = [table[table["month"] != now] for table in priced[:3]]
    gone = priced.outcomes.loc[priced.outcomes["month"] == now, "dollars"]
    lost = Counter("refused" if no else "paid" for no in gone.isna())
    assert lost["refused"] and lost["paid"]
    return pricing.Priced(*kept, priced.calls - lost, 0.0, priced.given)


def dollars_of_another(priced):
    """100 dollars of 83's in January 2025 go to 82."""
    paid = priced.paid.copy()
    for person, more in ((83, -100), (82, 100)):
        row = paid["month"].eq(WHOLE[0]) & paid["person_id"].eq(person)
        assert row.sum() == 1
        paid.loc[row, "dollars"] += more
    return priced._replace(paid=paid)


def refused_on_another_record(priced):
    paid = priced.paid.copy()
    paid.loc[paid["role"].eq("refused"), "worker_id"] = 81
    return priced._replace(paid=paid)


def refused_for(nothing):
    """Every refusal has this instead of a reason."""

    def fault(priced):
        table, reasons = priced.outcomes, priced.outcomes["reason"].tolist()
        reasons = [nothing if reason else "" for reason in reasons]
        reasons = pd.Series(reasons, index=table.index, dtype=object)
        return priced._replace(outcomes=table.assign(reason=reasons))

    return fault


@pytest.mark.parametrize(
    ("fault", "message"),
    [
        (zero_rows_gone, "has the rows"),
        (a_dead_worker_for_a_refused_child, "2027-03, group 91 has .* others"),
        (a_payment_before_birth, "2025-01, group 81 has the rows"),
        (a_month_gone, "differ from the book"),
        (dollars_of_another, "2025-01, group 81 pays"),
        (refused_on_another_record, "2027-03, group 91 has .* others"),
        *((refused_for(it), "has no reason") for it in ("", "  ", None)),
        (refused_for(pd.NA), "has no reason"),
    ],
)
def test_accounts_miss_no_row_and_no_person(lives, whole, fault, message):
    broken = fault(whole["today"])
    with pytest.raises(AssertionError, match=message):
        account(broken, lives, "today", *WHOLE)


END = 2034, 12
#: Worker, person, role, first and last month: who gets what from 2025 on, by
#: the rules of facts.md. A month here is a birth plus an age, a claim, an
#: award, a death or the end of a marriage. Family 7 follows below.
ROLES = [
    (11, 11, "retired_worker", (2029, 6), END),
    (12, 12, "retired_worker", (2032, 8), END),
    (11, 12, "spouse", (2032, 8), END),
    (12, 11, "spouse", (2032, 8), END),
    # 21 and 31 get nothing on their former wives' records, 402(c)(1)(D).
    (21, 21, "retired_worker", (2025, 1), END),
    (22, 22, "retired_worker", (2026, 5), END),
    (21, 22, "divorced_spouse", (2026, 5), END),
    (31, 31, "retired_worker", (2025, 1), END),
    (32, 32, "retired_worker", (2026, 5), END),
    (31, 32, "divorced_spouse", (2026, 5), END),
    (41, 41, "retired_worker", (2025, 1), (2025, 10)),
    (41, 42, "surviving_divorced_spouse", (2025, 11), END),
    (42, 42, "retired_worker", (2030, 3), END),
    (51, 51, "retired_worker", (2025, 1), (2025, 10)),
    (51, 52, "surviving_divorced_spouse", (2025, 11), END),
    (52, 52, "retired_worker", (2030, 3), END),
    (61, 61, "disabled_worker", (2028, 9), (2033, 7)),
    (61, 62, "spouse_child_in_care", (2028, 9), (2030, 3)),
    (61, 62, "mother_father", (2033, 8), END),
    (61, 63, "child", (2028, 9), END),
    (61, 64, "widow", (2033, 8), END),
    # The younger child turns 16 in March 2034, the older one 18 in 2030.
    (81, 82, "mother_father", (2025, 1), (2034, 2)),
    (81, 83, "child", (2025, 1), (2030, 8)),
    (81, 84, "child", (2025, 1), END),
    # The child turns 16 in September 2027 and 18 in September 2029.
    (92, 92, "disabled_worker", (2025, 1), END),
    (92, 91, "spouse_child_in_care", (2025, 1), (2027, 8)),
    (92, 91, "spouse", (2027, 9), END),
    (91, 91, "retired_worker", (2027, 3), END),
    (92, 93, "child", (2025, 1), (2029, 8)),
    (91, 93, "child", (2027, 3), (2029, 8)),
    (102, 102, "retired_worker", (2025, 4), END),
    (102, 101, "spouse", (2026, 7), END),
    (111, 111, "retired_worker", (2025, 1), (2031, 6)),
    (112, 112, "retired_worker", (2025, 11), END),
    (111, 112, "spouse", (2025, 11), (2031, 6)),
    (112, 111, "spouse", (2025, 11), (2031, 6)),
    (111, 112, "widow", (2031, 7), END),
]
#: The disabled worker 71 turns 67 in June 2032 and 66 a year before.
CONVERTS = {"today": (2032, 6), "changed": (2031, 6)}
EVERYBODY = range(1, 12)
#: The payment rules refuse a child of two paid workers.
TWO_PAID_PARENTS = month(2027, 3), month(2029, 8)


def roles_by_hand(law, first, last, numbers):
    year, june = CONVERTS[law]
    seven = [
        (71, 71, "disabled_worker", (2025, 1), (year, june - 1)),
        (71, 71, "retired_worker", (year, june), END),
        (72, 71, "spouse", (year, june), END),
        (72, 72, "retired_worker", (2029, 4), END),
        (71, 72, "spouse", (2029, 4), END),
    ]
    rows = Counter()
    for worker, person, role, start, end in ROLES + seven:
        if family_of(person) not in numbers:
            continue
        span = max(first, month(*start)), min(last, month(*end))
        for now in range(span[0], span[1] + 1):
            refused = TWO_PAID_PARENTS[0] <= now <= TWO_PAID_PARENTS[1]
            if family_of(person) == 9 and refused:
                rows[now, 0, person, "refused"] = 1
            else:
                rows[now, worker, person, role] += 1
    return rows


def same_roles(priced, law, first, last, numbers=EVERYBODY):
    paid = priced.paid.assign(
        worker_id=priced.paid["worker_id"].mask(
            priced.paid["role"].eq("refused"), 0
        )
    )
    names = ["month", "worker_id", "person_id", "role"]
    found = Counter(paid[names].itertuples(index=False, name=None))
    right = roles_by_hand(law, first, last, numbers)
    missing, extra = sorted(right - found), sorted(found - right)
    assert not missing, f"missing: {missing[:3]}"
    assert not extra, f"extra: {extra[:3]}"


#: Family 6 before and after the increase of December 2034.
LAST_TWO = {
    62: {"2034-11": {61: 1445}, "2034-12": {61: 1473}},
    63: {"2034-11": {61: 1445}, "2034-12": {61: 1473}},
    64: {"2034-11": {61: 1416}, "2034-12": {61: 1445}},
}


def family_6_is_paid(priced):
    """The mother, the child and the widow share 4,817.00, then 4,913.30.

    The father's 2,575.00 and then 2,626.50 give 75, 75 and 100 percent, which
    the maximum cuts in proportion. The widow was 78 of 84 months early.
    """
    for person, right in LAST_TWO.items():
        found = months_of(priced, person)
        assert found == right, f"{person} gets {found}"


def test_everybody_has_the_roles_worked_out_by_hand(lives, whole):
    for law in LAWS:
        same_roles(whole[law], law, *WHOLE)
        family_6_is_paid(cut(whole[law], month(2034, 11), WHOLE[1]))


def test_a_role_for_nothing_is_one_too_many(lives, monkeypatch):
    pair, span = only(lives, 2), (month(2026, 4), month(2026, 6))
    same_roles(pay(pair, "today", *span), "today", *span, [2])
    monkeypatch.setattr(pricing, "entitled", lambda *_: True)
    with pytest.raises(AssertionError, match="extra: .*22, 21, 'divorced"):
        same_roles(pay(pair, "today", *span), "today", *span, [2])


def test_a_role_that_is_gone_for_a_month(lives, monkeypatch):
    six, span = only(lives, 6), (month(2034, 11), WHOLE[1])
    real = pricing.adult_role

    def not_in_november(person, worker, link, child, now):
        if (person.id, now) == (64, span[0]):
            return None
        return real(person, worker, link, child, now)

    monkeypatch.setattr(pricing, "adult_role", not_in_november)
    with pytest.raises(AssertionError, match="missing: .*61, 64, 'widow'"):
        same_roles(pay(six, "today", *span), "today", *span, [6])


def test_a_reduction_that_starts_again(lives, monkeypatch):
    six, span = only(lives, 6), (month(2034, 11), WHOLE[1])
    family_6_is_paid(pay(six, "today", *span))

    def from_december(person, widow, months, law):
        later = [m for m in months if m >= WHOLE[1]]
        return REAL["reduction_months"](person, widow, later or months, law)

    monkeypatch.setattr(pricing, "reduction_months", from_december)
    with pytest.raises(AssertionError, match="64 gets .*{61: 1551}"):
        family_6_is_paid(pay(six, "today", *span))


def yearly(lives, priced, first=WHOLE[0], last=WHOLE[1]):
    table = program.yearly_dollars(lives, priced, first, last)
    table = table.set_index(["family", "law", "role"])
    return table.rename_axis(columns="year")


def test_yearly_table_holds_every_dollar(lives, whole):
    cells = yearly(lives, whole).stack()
    known = cells[cells != "refused"]
    dollars = known.str.split().str[0].astype(int).sum()
    assert dollars == sum(whole[law].paid["dollars"].sum() for law in LAWS)
    marked = cells[~cells.str.isdigit()].reset_index()
    assert set(marked["family"]) == {91}
    assert set(marked["year"]) == {2027, 2028, 2029}


def a_refused_year_is_no_zero(lives, whole):
    """Family 9's months are refused from March 2027 through August 2029."""
    table = yearly(lives, whole).loc[91]
    assert set(table[2028]) == {"refused"}
    for year, months in ((2027, 10), (2029, 8)):
        assert table[year].str.endswith(f" ({months})").all()
    june = month(2028, 6), month(2028, 6)
    of_june = {law: cut(whole[law], *june) for law in LAWS}
    table = yearly(lives, of_june, *june)
    numbers = set(table.index.get_level_values("family"))
    assert numbers == set(range(11, 112, 10))
    assert table.loc[91, 2028].tolist() == ["refused", "refused"]


def test_a_refused_year_is_no_zero(lives, whole, monkeypatch):
    a_refused_year_is_no_zero(lives, whole)

    def zero_with_a_star(paid, role, asked):
        dollars = paid.loc[paid["role"] == role, "dollars"].sum()
        return f"{dollars}*" if "refused" in set(paid["role"]) else dollars

    monkeypatch.setattr(program, "cell", zero_with_a_star)
    with pytest.raises(AssertionError, match=r"0\*"):
        a_refused_year_is_no_zero(lives, whole)


def test_a_table_never_mixes_two_families(lives, whole):
    june = month(2028, 6), month(2028, 6)
    of_june = {law: cut(whole[law], *june) for law in LAWS}
    paid = of_june["today"].paid
    paid["person_id"] = paid["person_id"].replace(93, 102)
    with pytest.raises(AssertionError, match="of two families"):
        yearly(lives, of_june, *june)


def test_a_slow_run_fails(monkeypatch, capsys):
    monkeypatch.setattr(program, "MOST_SECONDS", 0)
    with pytest.raises(SystemExit, match="over 180 seconds"):
        program.main(last=month(2027, 4))
    printed = capsys.readouterr().out
    assert printed.startswith("INVENTED DATA - NOT A RESULT")
    # The heading of the yearly table, and what the README says about it.
    assert "\nDollars for the months of each year, not paid in it (" in printed
    assert "the benefits for the twelve months of that year" in (
        README.read_text()
    )


# The first month ------------------------------------------------------------


def cut(priced, first, last):
    """What a longer run holds for these months."""
    tables = (
        table[table["month"].between(first, last)].reset_index(drop=True)
        for table in priced[:3]
    )
    return pricing.Priced(*tables, Counter(), 0.0, {})


def a_later_start_changes_nothing(longer, book, *spans):
    for span in spans:
        checks.same_result(cut(longer, *span), pay(book, "today", *span))


def test_a_later_start_changes_nothing(lives, whole):
    a_later_start_changes_nothing(
        whole["today"],
        lives,
        (month(2025, 12), month(2026, 1)),
        (month(2027, 3), month(2027, 4)),
        (month(2029, 9), month(2030, 3)),
        (month(2033, 8), month(2034, 12)),
    )


def test_a_refusal_outlasts_a_later_start(monkeypatch):
    """A child turns 16 in December 2025, just as benefits rise.

    So the mother's benefit ends in that month. The family got less than its
    parts before, because of the maximum, and the total falls. What 403(a)(5)
    then protects isn't settled, so the month and all later ones are refused.
    """
    book = small_book(
        monkeypatch,
        {
            1: ((1963, 3), "male", None, None, None, 744),
            2: ((1980, 1), "female", None, None, None, 804),
            3: ((2009, 12), "male", (2, 1), None, None, None),
        },
        [(1, 2, (2005, 1), None, "")],
        {1: (1985, 2024, 1.0, 0.0)},
    )
    first, last = month(2025, 11), month(2026, 2)
    longer = pay(book, first=first, last=last)
    refused = ["savings_clause_membership_change"] * 3
    assert longer.outcomes["reason"].tolist() == ["", *refused]
    spans = (first + 1, last), (last, last)
    a_later_start_changes_nothing(longer, book, *spans)
    monkeypatch.setattr(pricing, "START", first + 1)
    with pytest.raises(AssertionError, match="gave two results"):
        a_later_start_changes_nothing(longer, book, spans[0])


def test_a_window_that_cannot_be_priced(lives, monkeypatch):
    def stops(first, last):
        with pytest.raises(ValueError, match="window: "):
            pay(lives, first=first, last=last)

    stops(WHOLE[0] + 1, WHOLE[0])
    stops(WHOLE[0] - 1, WHOLE[0])
    monkeypatch.setattr(pricing, "check_reach", lambda *_: None)
    with pytest.raises(pytest.fail.Exception, match="DID NOT RAISE"):
        stops(WHOLE[0] + 1, WHOLE[0])


# The two laws ---------------------------------------------------------------


def test_no_other_law_can_set_the_dates(lives):
    """``price`` takes no dates: it gets them from the book and the law."""
    other = dates.event_dates(lives, families.changed_law())
    given_ = lives, families.todays_law(), families.increases()
    with pytest.raises(TypeError, match="dates"):
        pricing.price(*given_, *SPAN, dates=other)


def today_twice(lives):
    priced = program.three_runs(lives, *SPAN)
    checks.same_result(priced["today"], priced["again"])


def test_the_same_law_twice(lives, whole, monkeypatch):
    checks.same_result(whole["today"], whole["again"])
    today_twice(families.invented_lives())
    with monkeypatch.context() as fault:

        def claim_month_in_book(book, law):
            when = dates.event_dates(book, law)
            book.people["claim_month"] = when["retire"]
            return when

        # ``price`` works on tables of its own, so the book stays as it is.
        fault.setattr(pricing, "event_dates", claim_month_in_book)
        book = families.invented_lives()
        today_twice(book)
        assert "claim_month" not in book.people
    kept = {}
    monkeypatch.setattr(pricing, "new_guards", lambda: kept)
    with pytest.raises(ValueError, match="guard expects 2027-05"):
        today_twice(only(lives, 8))


def test_groups_without_a_later_birth(lives, whole):
    """Families 2 to 5, 10 and 11 have nobody born from 1965 on."""
    paid = whole["today"].paid
    older = family_of(paid["person_id"]).isin([2, 3, 4, 5, 10, 11]).sum()
    both = whole["today"], whole["changed"]
    assert checks.older_groups_match(lives, *both) == older > 0
    law = replace(
        families.todays_law(), fra_months_by_birth_year=[(1900, 792)]
    )
    with pytest.raises(AssertionError, match="has changed"):
        checks.older_groups_match(lives, pay(lives), pay(lives, law))


def test_a_change_of_law_can_link_two_people(monkeypatch):
    """A disabled man of 1965 and his former wife of 1960, who earned more.

    Under the changed law he gets a benefit on her record a year earlier. Hers
    is the same under both.
    """
    book = small_book(
        monkeypatch,
        {
            1: ((1965, 6), "male", None, None, (2022, 9), None),
            2: ((1960, 2), "female", None, None, None, 744),
        },
        [(1, 2, (1985, 1), (2001, 1), "divorce")],
        full={1: 900.0, 2: 2900.0},
    )
    span = month(2031, 5), month(2031, 7)
    today, changed = (pay(book, law, *span) for law in LAWS)
    assert months_of(today, 2) == months_of(changed, 2)
    assert "2031-06" in months_of(changed, 1)
    # Only her row of May: he is born in 1965 himself.
    assert checks.older_groups_match(book, today, changed) == 1
    june = (pay(book, law, span[0] + 1, span[0] + 1) for law in LAWS)
    assert checks.older_groups_match(book, *june) == 0
    paid = changed.paid.copy()
    paid.loc[paid["month"].eq(span[0]), "dollars"] += 1
    with pytest.raises(AssertionError, match="has changed"):
        checks.older_groups_match(book, today, changed._replace(paid=paid))


def test_a_refused_month_hides_no_record(monkeypatch):
    """Her later husband's record ends for her in December 2031.

    - Her own 806.80 in November pays 70 percent, or 564.70, and his is
      564.80. In December both are 576.00.
    - The earlier husband's is 570.10 then. Under the changed law he had
      waited 6 months for 4 percent, so it's 592.90 and would pay her. So her
      month is refused. The two men are born in 1965, and nothing in her one
      refused row says so.
    - Person 4 has nothing to do with them: 2,000.00 with five and then six
      increases, less 30 percent.
    """
    man = (1965, 1), "male", None, (2031, 7), None, None
    book = small_book(
        monkeypatch,
        {
            1: ((1964, 1), "female", None, None, None, 744),
            2: man,
            3: ((1965, 6), "male", None, (2031, 6), None, None),
            4: ((1964, 1), "male", None, None, None, 744),
        },
        [
            (1, 2, (1984, 1), (1995, 1), "divorce"),
            (1, 3, (1996, 1), (2007, 1), "divorce"),
        ],
        full={1: 730.8, 2: 516.6, 3: 522.0, 4: 2000.0},
    )
    span = month(2031, 11), month(2031, 12)
    today, changed = (pay(book, law, *span) for law in LAWS)
    assert months_of(today, 1) == {
        "2031-11": {1: 564, 3: 0},
        "2031-12": {1: 576},
    }
    assert months_of(changed, 1)["2031-12"] == "refused"
    his = {"2031-11": {4: 1545}, "2031-12": {4: 1576}}
    assert months_of(today, 4) == months_of(changed, 4) == his
    assert checks.older_groups_match(book, today, changed) == 2


# Careers and row order ------------------------------------------------------


def women_trade_places(lives):
    """Family 2 and 3 have like men and women, and so have 4 and 5."""
    swap = {21: 31, 31: 21, 41: 51, 51: 41}
    careers = lives.careers.copy()
    careers["person_id"] = careers["person_id"].replace(swap)
    span = {"first": month(2030, 3), "last": month(2030, 6)}
    own, other = {}, {}
    for name, book in (
        ("before", lives),
        ("after", replace(lives, careers=careers)),
    ):
        paid = pay(book, **span).paid
        for woman in (22, 32, 42, 52):
            hers = paid[paid["person_id"] == woman]
            mine = hers["role"] == "retired_worker"
            own[name, woman] = hers.loc[mine, "dollars"].tolist()
            other[name, woman] = hers.loc[~mine, "dollars"].tolist()
    for one, two in ((22, 32), (42, 52)):
        assert len(other["before", one]) == 4, "nothing on his record"
        for woman in (one, two):
            assert min(other["before", woman]) > 0
            assert own["before", woman] == own["after", woman] != []
        assert other["before", one] != other["before", two]
        assert other["before", one] == other["after", two]
        assert other["before", two] == other["after", one]


def test_swapped_careers(lives, monkeypatch):
    pairs = only(lives, 2, 3, 4, 5)
    women_trade_places(pairs)
    monkeypatch.setattr(
        pricing,
        "marriages_to_try",
        lambda person, now: [m for m in person.marriages if m.in_force(now)],
    )
    with pytest.raises(AssertionError, match="nothing on his record"):
        women_trade_places(pairs)


def order_does_not_count(lives):
    tables = {
        name: getattr(lives, name).sample(frac=1, random_state=3)
        for name in ("people", "marriages", "careers", "homes")
    }
    shuffled = replace(lives, **tables)
    assert shuffled.digest() == lives.digest()
    checks.same_result(pay(lives), pay(shuffled))


def by_row_order(lives):
    """Gives the first career in the table to the first person, and so on."""
    real = REAL["pay_by_person"](lives)
    first_seen = lives.careers["person_id"].drop_duplicates()
    people = lives.people["person_id"]
    people = people[people.isin(first_seen)]
    return {p: real[c] for p, c in zip(people, first_seen, strict=True)}


def test_row_order(lives, monkeypatch):
    order_does_not_count(lives)
    right = pay(lives)
    monkeypatch.setattr(pricing, "pay_by_person", by_row_order)
    checks.same_result(right, pay(lives))
    with pytest.raises(FAULT):
        order_does_not_count(lives)


# The last month -------------------------------------------------------------

LATE = month(2054, 12)


def long_inputs():
    """Family 8 up to 2054, when the widow has long been paid."""
    law = families.todays_law()
    lives = only(families.invented_lives(2054), 8)
    rises = families.increases(2054)
    return {"lives": lives, "law": law, "increases": rises}


def shortened(name):
    """The long inputs with one of them a year or a month too short."""
    found = long_inputs()
    lives, law = found["lives"], found["law"]
    if name == "known_through":
        found["lives"] = replace(lives, known_through=LATE - 1)
    elif name == "careers":
        careers = lives.careers
        gone = careers["person_id"].eq(82) & careers["year"].eq(2054)
        found["lives"] = replace(lives, careers=careers[~gone])
    elif name == "wage index":
        found["law"] = replace(
            law, nawi={y: v for y, v in law.nawi.items() if y < 2044}
        )
    else:
        found["increases"] = families.increases(2053)
    return found


def stops_and_names(name):
    try:
        pricing.price(first=LATE - 1, last=LATE, **shortened(name))
    except ValueError as error:
        assert str(error).startswith(f"{name}: "), str(error)
    else:
        raise AssertionError(f"{name} is too short, and nothing stopped")


def extending(name):
    """A ``price`` that carries the last value of one input on."""

    def fault(lives, law, increases, first, last):
        if name == "known_through":
            lives = replace(lives, known_through=last)
        elif name == "careers":
            ends = lives.careers.groupby("person_id").tail(1)
            more = ends[ends["year"] == 2053].assign(year=2054)
            both = pd.concat([lives.careers, more], ignore_index=True)
            lives = replace(lives, careers=both)
        elif name == "wage index":
            end = max(law.nawi)
            more = {y: law.nawi[end] for y in range(end, 2061)}
            law = replace(law, nawi=law.nawi | more)
        else:
            increases = increases | {2054: increases[2053]}
        return REAL["price"](lives, law, increases, first, last)

    return fault


def test_a_later_last_month():
    found, span = long_inputs(), (LATE - 1, LATE)
    priced = pricing.price(first=span[0], last=span[1], **found)
    checks.accounts(priced, *found.values(), *span)
    assert priced.paid["month"].max() == LATE and priced.calls["paid"]


@pytest.mark.parametrize(
    "name", ["known_through", "careers", "wage index", "increases"]
)
def test_a_short_input_stops_the_run(name, monkeypatch):
    stops_and_names(name)
    monkeypatch.setattr(pricing, "price", extending(name))
    with pytest.raises(AssertionError, match="nothing stopped"):
        stops_and_names(name)


@pytest.mark.parametrize("gone", [1977, 1995, 2019])
def test_each_counted_year_needs_its_wage_index(lives, gone):
    """2019 is the second year before 2021, when person 21 turns 62."""

    def without(year):
        law = families.todays_law()
        kept = {y: v for y, v in law.nawi.items() if y != year}
        return replace(law, nawi=kept)

    with pytest.raises(ValueError, match=f"^wage index: none for {gone}$"):
        pay(only(lives, 2), without(gone))
    assert pay(only(lives, 2), without(1979)).calls["paid"]


def one_worker(monkeypatch, person, dollars=None, more=None, links=()):
    """Person 1 and perhaps others; ``dollars`` replaces some years' pay."""
    people = {1: person} | (more or {})
    career = {1: (person[0][0] + 22, 2024, 1.0, 0.0)}
    book = small_book(monkeypatch, people, links, career)
    careers = book.careers.copy()
    for year, amount in (dollars or {}).items():
        row = careers["person_id"].eq(1) & careers["year"].eq(year)
        assert row.sum() == 1
        careers.loc[row, "earnings"] = amount
    return replace(book, careers=careers)


def test_pay_over_the_ceiling_is_refused(monkeypatch):
    claimant = (1963, 3), "male", None, None, None, 744
    book = one_worker(monkeypatch, claimant, {2024: 2e9})
    now = month(2025, 3)
    with pytest.raises(ValueError, match="person 1 has pay over .* in 2024"):
        pay(book, first=now, last=now)
    at_the_ceiling = one_worker(monkeypatch, claimant, {2024: 1e9})
    assert pay(at_the_ceiling, first=now, last=now).calls["paid"]


#: Disabled in March 2027 at 26, so one fifth of 4 elapsed years: none.
YOUNG = (2001, 1), "male", None, None, (2027, 3), None
IN_2025 = {2023: 12e3, 2024: 12e3, 2025: 0.0, 2026: 12e3}


def test_a_year_with_a_small_child_is_refused(monkeypatch):
    """215(b)(2)(A): 2025 might be left out of his average.

    Over 48 months it's 780, which gives 702 dollars. Over 36 months it's
    1,040, which gives 936.
    """
    now = month(2027, 3)
    child = {2: ((2025, 1), "female", (1, None), None, None, None)}

    def stops(person=YOUNG, dollars=IN_2025, more=child, links=()):
        book = one_worker(monkeypatch, person, dollars, more, links)
        message = r"person 1 had no pay in 2025 .* section 215\(b\)\(2\)\(A\)"
        with pytest.raises(ValueError, match=message):
            pay(book, first=now, last=now)

    stops()
    # His wife's child counts as well, in the years of the marriage.
    hers = {
        2: ((2002, 1), "female", None, None, None, None),
        3: ((2025, 1), "female", (2, None), None, None, None),
    }
    stops(more=hers, links=[(1, 2, (2025, 12), None, "")])

    def goes_on(person=YOUNG, dollars=IN_2025, more=child, links=()):
        book = one_worker(monkeypatch, person, dollars, more, links)
        return pay(book, first=now, last=now).paid["dollars"].iloc[0]

    assert goes_on(more={}) == 702
    assert goes_on(more=hers, links=[(1, 2, (2026, 1), None, "")]) == 702
    assert goes_on(dollars=IN_2025 | {2025: 1.0}) == 702
    # One fifth of 10 elapsed years are 2. A child born in January 2022 is 3
    # in all of 2025, and one born in February isn't.
    older = (1995, 1), *YOUNG[1:]
    turned_3 = {2: ((2022, 1), "female", (1, None), None, None, None)}
    turns_3 = {2: ((2022, 2), "female", (1, None), None, None, None)}
    assert goes_on(older, {2025: 0.0}, turned_3) > 0
    stops(older, {2025: 0.0}, turns_3)
    # One fifth of 15 years or more are 3 already.
    assert goes_on(((1990, 1), *YOUNG[1:]), {2025: 0.0}) > 0


@pytest.mark.parametrize(
    ("hers", "born", "died", "start", "end", "refused"),
    [
        # A former wife's child, born after the divorce.
        (True, (2025, 12), None, (2024, 1), (2025, 2), False),
        # A child turns 3 in the month of the marriage, or the month after.
        (True, (2022, 2), None, (2025, 2), None, False),
        (True, (2022, 3), None, (2025, 2), None, True),
        # A child who died before the marriage.
        (True, (2024, 1), (2025, 5), (2025, 6), None, False),
        # He can have lived with the child for a part of the last month.
        (True, (2025, 12), None, (2024, 1), (2025, 12), True),
        (True, (2024, 1), None, (2023, 1), (2025, 1), True),
        (False, (2024, 1), (2025, 1), None, None, True),
        (False, (2024, 1), (2024, 12), None, None, False),
    ],
)
def test_a_month_with_a_small_child(
    monkeypatch, hers, born, died, start, end, refused
):
    """The marriage, the child's life and its age under 3 share a month."""
    more = {
        2: ((2002, 1), "female", None, None, None, None),
        3: (born, "female", (2 if hers else 1, None), died, None, None),
    }
    links = [(1, 2, start, end, "divorce" if end else "")] if start else []
    book = one_worker(monkeypatch, YOUNG, IN_2025, more, links)
    now = month(2027, 3)
    if refused:
        with pytest.raises(ValueError, match="person 1 had no pay in 2025"):
            pay(book, first=now, last=now)
    else:
        assert months_of(pay(book, first=now, last=now), 1) == {
            "2027-03": {1: 702}
        }


def test_each_award_so_far_is_asked_about_small_children(monkeypatch):
    """The award of March 2027 stops no run that ends in February.

    An award of 2024 does, though the worker and the child are dead by 2025
    and nobody is left to be paid. He had no pay in 2022.
    """
    child = {2: ((2025, 1), "female", (1, None), None, None, None)}
    book, now = one_worker(monkeypatch, YOUNG, IN_2025, child), month(2027, 2)
    assert pay(book, first=now, last=now).paid.empty
    with pytest.raises(ValueError, match="person 1 had no pay in 2025"):
        pay(book, first=now, last=now + 1)
    him = (1998, 1), "male", None, (2024, 8), (2024, 3), None
    child = {2: ((2022, 1), "female", (1, None), (2023, 2), None, None)}
    book = one_worker(monkeypatch, him, {2022: 0.0}, child)
    with pytest.raises(ValueError, match="person 1 had no pay in 2022"):
        pay(book, first=WHOLE[0], last=WHOLE[0])
    book = one_worker(monkeypatch, him, {2022: 1.0}, child)
    assert not pay(book, first=WHOLE[0], last=WHOLE[0]).calls


def credit(eligible):
    """402(w)(6), in 24ths of a percent for a month of waiting."""
    if eligible < 1979:
        return 2
    if eligible < 1987:
        return 6
    if eligible > 2004:
        return 16
    return credit(eligible - 1) + eligible % 2


def test_credits_by_year_of_birth(monkeypatch):
    """Born in January 1942, he claimed 12 months past 65 and 10 months.

    His full benefit of 836.80 at 62 has become 1,267.10 in January 2025. He
    waited for 7.5 percent, so 1,362.10. With 8 percent it would be 1,368.40.
    """
    law = families.todays_law()
    for born in range(1900, 1970):
        a_year = law.delayed_credit_annual_rate(born)
        assert round(a_year * 100, 6) == credit(born + 62) / 2, born
    born = (1942, 1), "male", None, None, None, 802
    career = {1: (1964, 2006, 1.0, 0.0)}
    book = small_book(monkeypatch, {1: born}, careers=career)
    assert pay(book, first=WHOLE[0], last=WHOLE[0]).paid["dollars"][0] == 1362


# Families -------------------------------------------------------------------


def test_the_eleven_families_keep_their_people(lives):
    numbers = family_numbers(lives)
    assert set(numbers) == set(lives.people["person_id"])
    for person, family in numbers.items():
        assert family == family_of(person) * 10 + 1


def test_a_family_is_everybody_who_is_linked(monkeypatch):
    """Marriages and parenthood link, also when they lie in the past.

    12 was married to 40 and is now to 33. 5 is a child of 40 alone, and 7 one
    of 33 and of 21, who is dead. 60 is the widower of 50. 8 has nobody.
    """
    man = (1960, 1), "male", None, None, None, None
    woman = (1960, 1), "female", None, None, None, None
    book = small_book(
        monkeypatch,
        {
            5: ((1985, 1), "male", (40, None), None, None, None),
            7: ((1986, 1), "male", (21, 33), None, None, None),
            8: man,
            12: woman,
            21: (*woman[:3], (1990, 1), None, None),
            33: man,
            40: man,
            50: (*woman[:3], (2001, 1), None, None),
            60: man,
        },
        [
            (12, 40, (1984, 1), (1991, 1), "divorce"),
            (12, 33, (1995, 1), None, ""),
            (50, 60, (1984, 1), (2001, 1), "death"),
        ],
    )
    linked = dict.fromkeys((5, 7, 12, 21, 33, 40), 5)
    assert family_numbers(book) == linked | {8: 8, 50: 50, 60: 50}


def test_a_child_whose_number_is_another_familys(lives):
    """Family 9 with its child as person 5: the same months and dollars."""
    nine = only(lives, 9)
    tables = {name: getattr(nine, name).replace(93, 5) for name in KEYS}
    other = replace(nine, **tables)
    before, after = pay(nine), pay(other)
    assert months_of(before, 93) == months_of(after, 5) != {}
    assert months_of(before, 92) == months_of(after, 92)
    account(after, other)
    table = yearly(other, {law: pay(other, law) for law in LAWS}, *SPAN)
    assert set(table.index.get_level_values("family")) == {5}


# What the program can't price -----------------------------------------------


def span(first, last):
    return month(*first), month(*last)


def named(book, first, last, laws=("today", "changed")):
    """The rows of ``not_covered``, with their months as text."""
    laws, rises = [LAWS[law]() for law in laws], families.increases()
    found = cover.not_covered(book, laws, rises, first, last)
    assert list(found.columns) == ["family", "reason", "person_id", "month"]
    rows = found.itertuples(index=False, name=None)
    return [(*row, month_text(now)) for *row, now in rows]


def only_with_a_fault(monkeypatch, book, months, fault, row):
    """The book is covered. A rule that lacks one condition names it."""
    assert named(book, *months) == []
    with monkeypatch.context() as planted:
        planted.setattr(cover, *fault)
        assert named(book, *months) == [row]


def always(answer):
    return lambda *_: answer


#: Faults: a rule without one of its conditions.
NO_OWN_AMOUNT = "own_amount", always(Fraction(0))
NO_CHILD_COUNTS = "child_together", always(False)


def case_at(book, now, law="today"):
    laws = LAWS[law](), families.increases()
    return pricing.case_of(book, *laws, WHOLE[0], now)


def test_the_eleven_families_are_covered(lives):
    assert named(lives, *WHOLE) == []


def test_price_stops_at_a_small_child_and_the_case_does_not(monkeypatch):
    """``not_covered`` needs the case of the family that it names."""
    child = {2: ((2025, 1), "female", (1, None), None, None, None)}
    book, now = one_worker(monkeypatch, YOUNG, IN_2025, child), month(2027, 3)
    case = case_at(book, now)
    assert pricing.small_child_year(case.people, case.people[1]) == 2025
    with pytest.raises(ValueError, match="person 1 had no pay in 2025"):
        pay(book, first=now, last=now)


def test_a_small_child_of_a_dead_worker(monkeypatch):
    """The same worker dies ten months after the award.

    The child's benefit rests on the average from the award.
    """
    child = {2: ((2025, 1), "female", (1, None), None, None, None)}
    dead = *YOUNG[:3], (2028, 1), *YOUNG[4:]
    book = one_worker(monkeypatch, dead, IN_2025, child)
    months = span((2028, 1), (2028, 6))
    assert named(book, *months) == [(1, 1, 1, "2028-01")]
    with pytest.raises(ValueError, match="person 1 had no pay in 2025"):
        pay(book, first=months[0], last=months[1])


def test_a_small_child_is_named(monkeypatch):
    """Reason 1: the family of ``test_a_year_with_a_small_child_is_refused``.

    Without insurance there's no amount that could be wrong.
    """
    child = {2: ((2025, 1), "female", (1, None), None, None, None)}
    months, row = span((2027, 1), (2027, 5)), (1, 1, 1, "2027-03")
    book = one_worker(monkeypatch, YOUNG, IN_2025, child)
    assert named(book, *months) == [row]
    assert named(book, months[1], months[1]) == [(1, 1, 1, "2027-05")]
    assert named(book, *span((2027, 1), (2027, 2))) == []
    no_pay = one_worker(monkeypatch, YOUNG, dict.fromkeys(IN_2025, 0.0), child)
    assert named(no_pay, *months) == []

    def whatever_the_pay(people, worker):
        return REAL["small_child_year"](people, replace(worker, pay={}))

    one_dollar = IN_2025 | {2025: 1.0}
    book = one_worker(monkeypatch, YOUNG, one_dollar, child)
    fault = "small_child_year", whatever_the_pay
    only_with_a_fault(monkeypatch, book, months, fault, row)


STILL_MARRIED = (1990, 1), None, ""
WIDOWED = (1990, 1), (2025, 5), "death"
AFTER_120_MONTHS = (1990, 1), (2000, 1), "divorce"
AFTER_119_MONTHS = (1990, 1), (1999, 12), "divorce"
AT_15, AT_16 = (
    (born, "male", (2, 1), None, None, None) for born in ((2009, 7), (2009, 6))
)


@pytest.mark.parametrize(
    ("dead", "born", "marriage", "child", "expected"),
    [
        # Alive and paid: half, at 62 or in a marriage with a child under 16.
        (False, (1963, 6), STILL_MARRIED, None, ["585.7"]),
        (False, (1963, 7), STILL_MARRIED, None, []),
        (False, (1970, 1), STILL_MARRIED, AT_15, ["585.7"]),
        (False, (1970, 1), STILL_MARRIED, AT_16, []),
        (False, (1970, 1), AFTER_120_MONTHS, AT_15, []),
        (False, (1963, 6), AFTER_120_MONTHS, None, ["585.7"]),
        (False, (1963, 6), AFTER_119_MONTHS, None, []),
        # This marriage ends a month later.
        (False, (1963, 6), ((2024, 1), (2025, 7), "divorce"), None, ["585.7"]),
        # Dead: 75 percent with the child, 71.5 from 50 and 100 from 60 on.
        (True, (1980, 1), WIDOWED, AT_15, ["878.55"]),
        (True, (1980, 1), WIDOWED, AT_16, []),
        (True, (1975, 7), WIDOWED, None, []),
        (True, (1975, 6), WIDOWED, None, ["1094.379"]),
        (True, (1975, 6), WIDOWED, AT_15, ["878.55", "1094.379"]),
        (True, (1965, 7), WIDOWED, None, ["1094.379"]),
        (True, (1965, 6), WIDOWED, None, ["1530.6"]),
        # Only a divorced person needs the 120 months, and no mother does.
        (True, (1965, 6), ((2023, 5), *WIDOWED[1:]), None, ["1530.6"]),
        (True, (1965, 6), AFTER_120_MONTHS, None, ["1530.6"]),
        (True, (1965, 6), AFTER_119_MONTHS, None, []),
        (True, (1965, 6), AFTER_119_MONTHS, AT_15, ["878.55"]),
    ],
)
def test_what_a_disabled_person_could_get(
    monkeypatch, dead, born, marriage, child, expected
):
    """402(b), (c), (e), (f) and (g), before any reduction for age.

    His 1,000.00 at 62 is 1,171.40 in June 2025, after eight increases. He
    claimed at 70, in January, and the 46 months bring 359.20: 1,530.60. A
    wife gets half and a mother 75 percent of the 1,171.40, and a widow gets
    100 or 71.5 percent of the 1,530.60.
    """
    death = (2025, 5) if dead else None
    people = {
        1: ((1955, 1), "male", None, death, None, 840),
        2: (born, "female", None, None, (2025, 1), None),
    }
    people |= {3: child} if child else {}
    links = [(1, 2, *marriage)]
    book = small_book(monkeypatch, people, links, full={1: 1000.0})
    case, now = case_at(book, month(2025, 6)), month(2025, 6)
    found = cover.amounts_while_disabled(case, case.people[2], now)
    assert list(found) == [(1, Fraction(amount)) for amount in expected]
    assert cover.own_amount(case, case.people[2], now) == 0


def test_a_disabled_person_with_two_former_spouses(monkeypatch):
    """The later one's 500.00 is 585.60 now, and 765.10 with credits.

    One of the two is enough to be above her own 1,000.00. A new marriage
    leaves neither record to ``price``. She marries at 60, so the law still
    pays from them, 402(e)(3): that's reason 7.
    """
    man = (1955, 1), "male", None, (2025, 5), None, 840
    people = {
        1: man,
        2: man,
        3: ((1965, 6), "female", None, None, (2025, 1), None),
        4: ((1965, 6), "male", None, None, None, None),
    }
    links = [
        (1, 3, (1980, 1), (1991, 1), "divorce"),
        (2, 3, (1992, 1), (2003, 1), "divorce"),
    ]
    now = month(2025, 6)

    def offered():
        full = {1: 1000.0, 2: 500.0, 3: 1000.0}
        book = small_book(monkeypatch, people, links, full=full)
        case = case_at(book, now)
        found = cover.amounts_while_disabled(case, case.people[3], now)
        return list(found), named(book, now, now)

    amounts = [(2, Fraction("765.1")), (1, Fraction("1530.6"))]
    assert offered() == (amounts, [(1, 2, 3, "2025-06")])
    links.append((4, 3, (2025, 6), None, ""))
    assert offered() == ([], [(1, 7, 3, "2025-06")])


#: A man, his disabled wife or former wife, and what they earned: people,
#: marriages and careers.
BOOK_A = (
    {
        1: ((1985, 3), "male", None, (2027, 6), None, None),
        2: ((2000, 5), "female", None, None, (2026, 4), None),
        3: ((2022, 8), "male", (2, 1), None, None, None),
    },
    [(1, 2, (2020, 6), (2027, 6), "death")],
    {1: (2007, 2026, 1.0, 0.0)},
)
BOOK_B = (
    {
        1: ((1965, 3), "male", None, (2026, 6), None, None),
        2: ((1978, 5), "female", None, None, (2023, 4), None),
    },
    [(1, 2, (1999, 6), (2015, 6), "divorce")],
    {1: (1987, 2025, 1.5, 0.0), 2: (2000, 2022, 0.1, 0.0)},
)
BOOK_C = (
    {
        1: ((1955, 3), "male", None, (2027, 5), None, 840),
        2: ((1965, 6), "female", None, None, (2022, 9), None),
    },
    [(1, 2, (1990, 6), (2027, 5), "death")],
    {1: (1977, 2024, 1.0, 0.0), 2: (1987, 2021, 1.05, 0.0)},
)


def with_her_pay(book, first, last, share):
    return *book[:2], book[2] | {2: (first, last, share, 0.0)}


def with_him(book, man, *links):
    return book[0] | {1: man}, list(links) or book[1], book[2]


@pytest.mark.parametrize(
    ("book", "when", "offered", "own"),
    [
        (BOOK_A, (2027, 6), "1537.2", 0),
        (BOOK_B, (2028, 5), "1951.378", "361.4"),
        (BOOK_C, (2027, 5), "2284.7", "1919.8"),
    ],
)
def test_a_disabled_person_is_named(monkeypatch, book, when, offered, own):
    """Reason 2: what she could get on his record is above her own amount.

    - A: he dies at 42. His best 15 years average 4,261 a month, which gives
      2,049.60, and 75 percent are for the mother of his son. She has no pay.
    - B: he dies at 61. 34 years average 6,137, which gives 2,623.30, or
      2,729.20 after two increases. From 50 on his former wife could get 71.5
      percent. Her own 327.60 is 361.40 after five.
    - C: 35 years average 3,036, which gives 1,434.90, or 1,748.50 after ten
      increases. He waited 46 months, for 536.20. His widow is 61. Her own
      1,739.10 is 1,919.80 after five.
    """
    lives, now = small_book(monkeypatch, *book), month(*when)
    case = case_at(lives, now)
    hers = case, case.people[2], now
    assert [*cover.amounts_while_disabled(*hers)] == [(1, Fraction(offered))]
    assert cover.own_amount(*hers) == Fraction(own)
    assert named(lives, now - 2, now + 2) == [(1, 2, 2, month_text(now))]


@pytest.mark.parametrize(
    ("book", "when", "own", "fault"),
    [
        # Four years at 90 percent of the average wage give her 1,848.20.
        (
            with_her_pay(BOOK_A, 2022, 2025, 0.9),
            (2027, 6),
            "1885.1",
            NO_OWN_AMOUNT,
        ),
        # 23 years at 110 percent give her 1,867.90.
        (
            with_her_pay(BOOK_B, 2000, 2022, 1.1),
            (2028, 5),
            "2062.1",
            NO_OWN_AMOUNT,
        ),
        # They were married for 119 months.
        (
            (BOOK_B[0], [(1, 2, (2005, 7), (2015, 6), "divorce")], BOOK_B[2]),
            (2028, 5),
            "361.4",
            ("TEN_YEARS", 119),
        ),
        # He claims at full age, with no credits and less pay: 1,704.40.
        (
            with_him(BOOK_C, (*BOOK_C[0][1][:5], 794)),
            (2027, 5),
            "1919.8",
            NO_OWN_AMOUNT,
        ),
    ],
)
def test_a_disabled_person_is_not_named(monkeypatch, book, when, own, fault):
    lives, now = small_book(monkeypatch, *book), month(*when)
    case = case_at(lives, now)
    assert cover.own_amount(case, case.people[2], now) == Fraction(own)
    months, row = (now - 2, now + 2), (1, 2, 2, month_text(now))
    only_with_a_fault(monkeypatch, lives, months, fault, row)


def test_a_converted_person_is_not_disabled_any_more(monkeypatch):
    """The changed law converts the woman of book C at 66, in June 2031.

    He dies in January 2032. Today's law converts her in June, so one of the
    two laws is enough to name them.
    """
    man = *BOOK_C[0][1][:3], (2032, 1), None, 840
    link = 1, 2, (1990, 6), (2032, 1), "death"
    book = small_book(monkeypatch, *with_him(BOOK_C, man, link))
    months, row = span((2031, 12), (2032, 2)), (1, 2, 2, "2032-01")
    assert named(book, *months, ["today"]) == [row]
    assert named(book, *months, ["changed"]) == []
    assert named(book, *months) == [row]

    def she_never_converts(person, now):
        found = pricing.record_kind(person, now)
        return FamilyKind.DISABILITY if person.id == 2 else found

    monkeypatch.setattr(cover, "record_kind", she_never_converts)
    assert named(book, *months, ["changed"]) == [row]


#: He's paid from March 2025 on. His wife has a son of 10.
STEPFAMILY = {
    1: ((1963, 3), "male", None, None, None, 744),
    2: ((1975, 1), "female", None, None, None, None),
    3: ((2015, 1), "male", (2, None), None, None, None),
}
FULL_CAREER = {1: (1985, 2024, 1.0, 0.0)}


def stepfather(death=None, claim=None):
    return (1963, 3), "male", None, death, None, claim


def son(born=(2015, 1), parents=(2, None), death=None):
    return born, "male", parents, death, None, None


@pytest.mark.parametrize(
    ("people", "wedding", "end", "careers", "expected"),
    [
        ({}, (2020, 1), None, FULL_CAREER, "2025-03"),
        ({}, (2020, 1), (2025, 4), FULL_CAREER, "2025-03"),
        ({}, (2025, 5), None, FULL_CAREER, "2025-05"),
        # He isn't insured, or doesn't claim.
        ({}, (2020, 1), None, {}, None),
        ({1: stepfather()}, (2020, 1), None, FULL_CAREER, None),
        # The son turns 18, died, comes later or is the man's own.
        ({3: son((2007, 4))}, (2020, 1), None, FULL_CAREER, "2025-03"),
        ({3: son((2007, 3))}, (2020, 1), None, FULL_CAREER, None),
        ({3: son(death=(2025, 3))}, (2020, 1), None, FULL_CAREER, None),
        ({3: son((2025, 7))}, (2020, 1), None, FULL_CAREER, "2025-07"),
        ({3: son(parents=(2, 1))}, (2020, 1), None, FULL_CAREER, None),
    ],
)
def test_a_stepchild_is_named(
    monkeypatch, people, wedding, end, careers, expected
):
    """Reason 3, 416(e)."""
    links = [(1, 2, wedding, end, "divorce" if end else "")]
    book = small_book(monkeypatch, STEPFAMILY | people, links, careers)
    row = (1, 3, 3, expected)
    found = named(book, *span((2025, 1), (2025, 12)))
    assert found == ([row] if expected else [])


def test_a_divorce_ends_the_tie_to_a_stepchild(monkeypatch):
    """They divorce in the month in which he claims."""
    links = [(1, 2, (2020, 1), (2025, 3), "divorce")]
    book = small_book(monkeypatch, STEPFAMILY, links, FULL_CAREER)
    months, row = span((2025, 1), (2025, 12)), (1, 3, 3, "2025-03")
    fault = "still_tied", always(True)
    only_with_a_fault(monkeypatch, book, months, fault, row)


@pytest.mark.parametrize(
    ("dies", "born", "careers", "expected"),
    [
        (1, (2015, 1), FULL_CAREER, "2025-02"),
        (1, (2015, 1), {}, None),
        # Born to her alone in the month before his death, and in that month.
        (1, (2025, 1), FULL_CAREER, "2025-02"),
        (1, (2025, 2), FULL_CAREER, None),
        # The mother dies, and he claims a month later.
        (2, (2015, 1), FULL_CAREER, "2025-03"),
    ],
)
def test_a_death_leaves_the_tie_to_a_stepchild(
    monkeypatch, dies, born, careers, expected
):
    death = 2025, 2
    people = STEPFAMILY | {3: son(born)}
    people[dies] = *people[dies][:3], death, None, people[dies][5]
    links = [(1, 2, (2020, 1), death, "death")]
    book = small_book(monkeypatch, people, links, careers)
    found = named(book, *span((2025, 1), (2025, 12)))
    assert found == ([(1, 3, 3, expected)] if expected else [])


def test_a_married_stepchild_gets_nothing(monkeypatch):
    girl = (2008, 1), "female", None, None, None, None
    people = STEPFAMILY | {3: son((2008, 1)), 4: girl}
    for wedding, expected in (((2025, 4), "2025-03"), ((2025, 3), None)):
        links = [(1, 2, (2020, 1), None, ""), (3, 4, wedding, None, "")]
        book = small_book(monkeypatch, people, links, FULL_CAREER)
        found = named(book, *span((2025, 1), (2025, 12)))
        assert found == ([(1, 3, 3, expected)] if expected else [])


def test_a_family_has_one_row_for_a_reason(monkeypatch):
    """Two stepsons, one of them born in June, and another family."""
    people = STEPFAMILY | {
        3: son((2025, 6)),
        4: son(),
        6: stepfather(claim=746),
        7: STEPFAMILY[2],
        8: son(parents=(7, None)),
    }
    links = [(1, 2, (2020, 1), None, ""), (6, 7, (2020, 1), None, "")]
    careers = FULL_CAREER | {6: FULL_CAREER[1]}
    book = small_book(monkeypatch, people, links, careers)
    found = named(book, *span((2025, 1), (2025, 12)))
    assert found == [(1, 3, 4, "2025-03"), (6, 3, 8, "2025-05")]
    found = named(book, *span((2025, 7), (2025, 12)))
    assert found == [(1, 3, 3, "2025-07"), (6, 3, 8, "2025-07")]


def child_of_both(born, death=None):
    return {3: (born, "male", (2, 1), death, None, None)}


WIDOWED_SOON = {
    1: stepfather((2026, 9)),
    2: ((1965, 1), "female", None, None, None, None),
}


@pytest.mark.parametrize(
    ("people", "ended", "first", "expected"),
    [
        ({}, "death", (2026, 1), "2026-09"),
        ({}, "death", (2026, 11), "2026-11"),
        # A child of hers alone, and one that is born later.
        ({3: son((1990, 1))}, "death", (2026, 1), "2026-09"),
        (child_of_both((2026, 10)), "death", (2026, 1), "2026-09"),
        (child_of_both((2026, 10)), "death", (2026, 11), "2026-11"),
        (child_of_both((2026, 9)), "death", (2026, 1), None),
        (child_of_both((1990, 1), (1991, 1)), "death", (2026, 1), None),
        # She has died herself, or they were divorced by then.
        (
            {2: ((1965, 1), "female", None, (2026, 10), None, None)},
            "death",
            (2026, 11),
            None,
        ),
        ({}, "divorce", (2026, 1), None),
    ],
)
def test_a_death_soon_after_the_wedding_is_named(
    monkeypatch, people, ended, first, expected
):
    """Reason 4, 416(c) and (g): they married in January 2026."""
    end = (2026, 9) if ended == "death" else (2026, 8)
    links = [(1, 2, (2026, 1), end, ended)]
    people = WIDOWED_SOON | people
    book = small_book(monkeypatch, people, links, FULL_CAREER)
    found = named(book, *span(first, (2026, 12)))
    assert found == ([(1, 4, 2, expected)] if expected else [])


def test_a_death_after_nine_months_is_not_named(monkeypatch):
    months, death = span((2026, 1), (2026, 12)), (2026, 10)
    people = WIDOWED_SOON | {1: stepfather(death)}
    links = [(1, 2, (2026, 1), death, "death")]
    book = small_book(monkeypatch, people, links, FULL_CAREER)
    fault, row = ("NINE_MONTHS", 10), (1, 4, 2, "2026-10")
    only_with_a_fault(monkeypatch, book, months, fault, row)
    # Nor is one after eight months, if they have a grown child.
    people, death = WIDOWED_SOON | child_of_both((1990, 1)), (2026, 9)
    links = [(1, 2, (2026, 1), death, "death")]
    book = small_book(monkeypatch, people, links, FULL_CAREER)
    row = 1, 4, 2, "2026-09"
    only_with_a_fault(monkeypatch, book, months, NO_CHILD_COUNTS, row)


def paid_couple(monkeypatch, wedding, his=744, hers=744, more=None, end=None):
    """He turns 62 in January 2022, and she in January 2025."""
    people = {
        1: ((1960, 1), "male", None, None, None, his),
        2: ((1963, 1), "female", None, None, None, hers),
    }
    links = [(1, 2, wedding, end, "divorce" if end else "")]
    careers = {1: (1982, 2024, 1.0, 0.0)}
    return small_book(monkeypatch, people | (more or {}), links, careers)


@pytest.mark.parametrize(
    ("given_", "expected"),
    [
        ({}, "2025-01"),
        # She claims after 11 months, and after 12. He claims in June.
        ({"hers": 755}, "2025-12"),
        ({"hers": 756}, None),
        ({"his": 785}, "2025-06"),
        ({"hers": None}, None),
        ({"his": None}, None),
        # They divorce, and she claims in that month.
        ({"hers": 745, "end": (2025, 2)}, None),
        # A child of both is born in March.
        ({"hers": 745, "more": child_of_both((2025, 3))}, "2025-02"),
        ({"hers": 746, "more": child_of_both((2025, 3))}, None),
    ],
)
def test_a_spouse_soon_after_the_wedding_is_named(
    monkeypatch, given_, expected
):
    """Reason 4, 416(b) and (f): they married in January 2025."""
    book = paid_couple(monkeypatch, (2025, 1), **given_)
    found = named(book, *span((2025, 1), (2026, 12)))
    assert found == ([(1, 4, 2, expected)] if expected else [])


def test_a_spouse_after_twelve_months_is_not_named(monkeypatch):
    months, row = span((2025, 1), (2026, 12)), (1, 4, 2, "2025-01")
    book = paid_couple(monkeypatch, (2024, 1))
    only_with_a_fault(monkeypatch, book, months, ("ONE_YEAR", 13), row)
    grown = child_of_both((1990, 1))
    book = paid_couple(monkeypatch, (2025, 1), more=grown)
    only_with_a_fault(monkeypatch, book, months, NO_CHILD_COUNTS, row)


def test_each_law_is_asked(monkeypatch):
    """Two disabled people marry.

    The changed law converts her in June 2031 and today's a year later. Then
    she gets a wife's benefit. That is 6 months after a wedding in December
    2030, or 18. After one in January 2032 it's the first month, or 5 months.
    Her own amount is above half of his all the time.
    """

    def married_in(*wedding):
        people = {
            1: ((1970, 1), "male", None, None, (2022, 9), None),
            2: ((1965, 6), "female", None, None, (2022, 9), None),
        }
        careers = {1: (1992, 2021, 1.0, 0.0), 2: (1987, 2021, 1.0, 0.0)}
        links = [(1, 2, wedding, None, "")]
        return small_book(monkeypatch, people, links, careers)

    months, book = span((2030, 1), (2032, 12)), married_in(2032, 1)
    rows = [(1, 4, 2, when) for when in ("2032-06", "2032-01")]
    assert named(book, *months, ["today"]) == rows[:1]
    for laws in (["changed"], ["changed", "today"], ["today", "changed"]):
        assert named(book, *months, laws) == rows[1:]
    book, row = married_in(2030, 12), (1, 4, 2, "2031-06")
    assert named(book, *months, ["today"]) == []
    assert named(book, *months, ["changed"]) == [row]
    with pytest.raises(SystemExit, match="family 1, 2031-06, person 2: "):
        program.main(last=month(2031, 6))


def divorced(
    monkeypatch,
    his=((1962, 3), "male", None, None, None, 804),
    hers=((1963, 3), "female", None, None, None, 744),
    wedding=(1995, 1),
    end=(2010, 1),
    careers=None,
    more=None,
    links=(),
):
    """She turns 62 in March 2025. He is 63 then and claims at 67."""
    people = {1: his, 2: hers} | (more or {})
    first = his[0][0] + 22
    pay_of_both = {1: (first, 2024, 1.0, 0.0), 2: (1985, 2024, 0.2, 0.0)}
    ended = "death" if his[3] == end else "divorce"
    links = [(1, 2, wedding, end, ended), *links]
    return small_book(
        monkeypatch, people, links, pay_of_both | (careers or {})
    )


def him(born=(1962, 3), death=None, claim=804):
    return born, "male", None, death, None, claim


def her(award=None, claim=744):
    return (1963, 3), "female", None, None, award, claim


@pytest.mark.parametrize(
    ("given_", "expected"),
    [
        ({}, "2025-03"),
        # She claims a year later, or is disabled and turns 62.
        ({"hers": her(claim=756)}, "2026-03"),
        ({"hers": her((2023, 1), None)}, "2025-03"),
        ({"hers": her(claim=None)}, None),
        # He turns 62 in July.
        ({"his": him((1963, 7))}, "2025-07"),
        # He's paid, or dead, or isn't insured.
        ({"his": him(claim=744)}, None),
        ({"his": him(claim=757)}, "2025-03"),
        ({"his": him(claim=756)}, None),
        ({"his": him(death=(2025, 3))}, None),
        ({"careers": {1: (1984, 1992, 1.0, 0.0)}}, None),
        # Divorced for 24 months in January 2026.
        ({"end": (2024, 1)}, "2026-01"),
        # She's married to another man, up to June 2025 or for good.
        (
            {
                "more": {3: him()},
                "links": [(3, 2, (2020, 1), (2025, 6), "divorce")],
            },
            "2025-06",
        ),
        ({"more": {3: him()}, "links": [(3, 2, (2020, 1), None, "")]}, None),
        # She marries him in 2026.
        (
            {"more": {3: him()}, "links": [(3, 2, (2026, 1), None, "")]},
            "2025-03",
        ),
    ],
)
def test_a_divorced_spouse_of_an_unpaid_worker_is_named(
    monkeypatch, given_, expected
):
    """Reason 5, 402(b)(4)(A) and (c)(4)(A)."""
    book = divorced(monkeypatch, **given_)
    found = named(book, *span((2025, 1), (2026, 12)))
    assert found == ([(1, 5, 2, expected)] if expected else [])


def test_a_divorced_spouse_is_not_named(monkeypatch):
    months, row = span((2025, 1), (2025, 12)), (1, 5, 2, "2025-03")
    book = divorced(monkeypatch, end=(2004, 12))
    only_with_a_fault(monkeypatch, book, months, ("TEN_YEARS", 119), row)
    # Divorced for 23 months.
    book, last = divorced(monkeypatch, end=(2024, 1)), (1, 5, 2, "2025-12")
    only_with_a_fault(monkeypatch, book, months, ("TWO_YEARS", 23), last)
    # Her own 1,892.80 is above half of his 1,859.10.
    book = divorced(monkeypatch, careers={2: (1985, 2024, 1.0, 0.0)})
    only_with_a_fault(monkeypatch, book, months, NO_OWN_AMOUNT, row)
    # He's 61, and turns 62 in March 2029.
    book = divorced(monkeypatch, him((1967, 3)))
    months, row = span((2029, 1), (2029, 2)), (1, 5, 2, "2029-01")
    only_with_a_fault(monkeypatch, book, months, ("AGE_62", 732), row)


def test_each_parent_and_each_marriage_counts(monkeypatch):
    """The one that matters comes second in the book.

    - The son's father is known too, and his mother's husband is paid.
    - She was married before, and claims two months after her second wedding.
    - Her first marriage lasted for 3 years and her second one for 15.
    """
    months, before = span((2025, 1), (2025, 12)), (1985, 1)
    people = STEPFAMILY | {3: son(parents=(4, 2)), 4: him()}
    links = [(1, 2, (2020, 1), None, "")]
    book = small_book(monkeypatch, people, links, FULL_CAREER)
    assert named(book, *months) == [(1, 3, 3, "2025-03")]
    people = {1: him(claim=744), 2: her(claim=744), 4: him()}
    links = [(4, 2, before, (2000, 1), "divorce"), (1, 2, (2025, 1), None, "")]
    book = small_book(monkeypatch, people, links, FULL_CAREER)
    assert named(book, *months) == [(1, 4, 2, "2025-03")]
    people = {1: him(), 2: her(), 4: him()}
    links = [
        (4, 2, before, (1988, 1), "divorce"),
        (1, 2, (1995, 1), (2010, 1), "divorce"),
    ]
    book = small_book(monkeypatch, people, links, FULL_CAREER)
    assert named(book, *months) == [(1, 5, 2, "2025-03")]


#: Benefits that ``price`` started before 2025 in another month than the law.
WIDOWED_WHILE_DISABLED = (
    {
        1: ((1955, 1), "male", None, (2014, 1), None, None),
        2: ((1957, 6), "female", None, None, (2012, 1), None),
    },
    [(1, 2, (1980, 1), (2014, 1), "death")],
    {1: (1977, 2013, 1.0, 0.0), 2: (1979, 2011, 0.2, 0.0)},
)
WED_AND_CLAIMED = (
    {
        1: ((1960, 1), "male", None, None, None, 744),
        2: ((1961, 6), "female", None, None, None, 744),
    },
    [(1, 2, (2023, 6), None, "")],
    {1: (1982, 2021, 1.0, 0.0)},
)
CLAIMED_BEFORE_HIM = (
    {
        1: ((1959, 1), "male", None, None, None, 791),
        2: ((1961, 3), "female", None, None, None, 744),
    },
    [(1, 2, (1990, 1), (2010, 1), "divorce")],
    {1: (1982, 2023, 1.0, 0.0)},
)


@pytest.mark.parametrize(
    ("book", "reason", "paid", "months", "by_law"),
    [
        (WIDOWED_WHILE_DISABLED, 2, 979, 74, 543),
        (WED_AND_CLAIMED, 4, 580, 48, 624),
        (CLAIMED_BEFORE_HIM, 5, 650, 60, 573),
    ],
)
def test_what_began_before_the_window_is_named(
    monkeypatch, book, reason, paid, months, by_law
):
    """The reason is gone by 2025, and the reduction for age stays wrong.

    - His average of 2,555 gives 1,229.40 in 2014, and 1,527.80 after eleven
      increases. She was widowed at 56 while disabled, so 402(q) leaves her
      71.5 percent, 1,092.30, and 543.60 above her own 548.70. ``price``
      starts at her conversion in December 2023, not reduced: 979.10.
    - He has been paid since 2022. They marry in June 2023, and she claims
      at 62 in that month. Half of his 1,785.70 is 892.85. 60 months early
      leave 580.35. The law starts a year later: 48 months, 624.99.
    - She claims at 62 in March 2023, and he in December 2024. Half of his
      1,764.00 is 882.00. ``price`` starts with him, 39 months early: 650.47.
      The law starts with her, 60 months early: 573.30.
    """
    lives, now = small_book(monkeypatch, *book), month(2025, 1)
    assert named(lives, now, now + 11) == [(1, reason, 2, "2025-01")]
    # So also for a window that starts later.
    assert named(lives, now + 5, now + 5) == [(1, reason, 2, "2025-06")]

    def hers():
        return months_of(pay(lives, first=now, last=now), 2)["2025-01"][1]

    assert hers() == paid
    monkeypatch.setattr(pricing, "reduction_months", always(months))
    assert hers() == by_law


@pytest.mark.parametrize(
    ("book", "man", "woman", "links", "found"),
    [
        # She claims twelve months after the wedding.
        (WED_AND_CLAIMED, {}, {}, [(1, 2, (2022, 6), None, "")], None),
        # They marry a month before her full retirement age, and at it.
        (
            WED_AND_CLAIMED,
            {},
            {0: (1957, 6), 5: 797},
            [(1, 2, (2023, 11), None, "")],
            4,
        ),
        (
            WED_AND_CLAIMED,
            {},
            {0: (1957, 6), 5: 798},
            [(1, 2, (2023, 12), None, "")],
            None,
        ),
        # He dies before 2025. A widow's benefit is a new one.
        (
            WED_AND_CLAIMED,
            {3: (2024, 12)},
            {},
            [(1, 2, (2023, 6), (2024, 12), "death")],
            None,
        ),
        (CLAIMED_BEFORE_HIM, {3: (2024, 12)}, {}, None, None),
        # They divorce before 2025, and nothing is paid any more.
        (
            WED_AND_CLAIMED,
            {},
            {},
            [(1, 2, (2023, 6), (2024, 12), "divorce")],
            None,
        ),
    ],
)
def test_what_is_left_of_the_months_before_the_window(
    monkeypatch, book, man, woman, links, found
):
    """An earlier month counts only for a reduced benefit that goes on."""
    people, given_links, careers = book
    changed = {}
    for person, changes in ((1, man), (2, woman)):
        row = dict(enumerate(people[person])) | changes
        changed[person] = tuple(row.values())
    lives = small_book(monkeypatch, changed, links or given_links, careers)
    now = month(2025, 1)
    rows = [(1, found, 2, "2025-01")] if found else []
    assert named(lives, now, now + 11) == rows


def test_only_the_record_in_use_counts_from_before_the_window(monkeypatch):
    """She claims in March 2023, and her first husband in December 2024.

    - She's on his record, so she's named for January 2025. Her second one
      hasn't claimed and turns 62 only in July.
    - Or she marries again in October 2023, and that husband claims 13 months
      later. She's on his record then, and nothing is wrong with it.
    """
    people, links, careers = CLAIMED_BEFORE_HIM
    man = (1963, 7), "male", None, None, None, None
    careers = careers | {3: (1985, 2024, 1.0, 0.0)}
    now, last = span((2025, 1), (2025, 12))
    later = 3, 2, (2010, 2), (2020, 3), "divorce"
    both = people | {3: man}, [*links, later], careers
    only_the_second = {2: people[2], 3: man}, [later], careers
    book = small_book(monkeypatch, *only_the_second)
    assert named(book, now, last) == [(2, 5, 2, "2025-07")]
    book = small_book(monkeypatch, *both)
    assert named(book, now, last) == [(1, 5, 2, "2025-01")]
    man = (1960, 11), *man[1:5], 768
    wed = 3, 2, (2023, 10), None, ""
    again = people | {3: man}, [*links, wed], careers
    book = small_book(monkeypatch, *again)
    paid = months_of(pay(book, first=now, last=now), 2)
    assert set(paid["2025-01"]) == {3}
    assert named(book, now, last) == []


def test_each_law_has_its_own_full_age_before_the_window(monkeypatch):
    """They marry in June 2031, when she turns 66, and she claims.

    By the changed law that is her full retirement age, so nothing is reduced.
    """
    people = {
        1: ((1960, 1), "male", None, None, None, 744),
        2: ((1965, 6), "female", None, None, None, 792),
    }
    links, careers = [(1, 2, (2031, 6), None, "")], {1: (1982, 2021, 1.0, 0.0)}
    book, now = small_book(monkeypatch, people, links, careers), month(2033, 1)
    assert named(book, now, now, ["changed"]) == []
    assert named(book, now, now, ["today"]) == [(1, 4, 2, "2033-01")]


def test_a_widows_own_full_age_ends_the_earlier_look(monkeypatch):
    """Born in June 1957: 66 and 2 months for a widow, 66 and 6 for herself."""
    people, _, careers = WIDOWED_WHILE_DISABLED
    now = month(2025, 1)
    for death, found in (((2023, 7), [(1, 2, 2, "2025-01")]), ((2023, 8), [])):
        dead = *people[1][:3], death, *people[1][4:]
        links = [(1, 2, (1980, 1), death, "death")]
        book = small_book(monkeypatch, people | {1: dead}, links, careers)
        assert named(book, now, now) == found


#: Two former husbands, in the order of the weddings. Both are paid, the first
#: from 2017 on and the second from January 2022 on.
EARLIER = (1955, 1), "male", None, None, None, 744
LATER = (1960, 1), "male", None, None, None, 744
OF_BOTH = (1958, 6), "female", None, None, None, 744


@pytest.mark.parametrize(
    ("death", "full", "worker", "months", "paid"),
    [
        ((2024, 6), 700.0, 2, 8, 689),
        (None, 900.0, 1, 56, 130),
    ],
)
def test_the_larger_of_two_former_husbands_records(
    monkeypatch, death, full, worker, months, paid
):
    """Reason 6, 402(k)(2)(B). She claims at 62, in June 2020.

    - The second one's 2,000.00 is 2,122.40 in January 2025. Half of it is
      1,061.20, less her own 331.00 is 730.20. The law pays that from January
      2022 on, 37 months early: 25 and 5/12 percent less, or 544.61.
    - ``price`` keeps her with the first one. After his death it starts with
      the second one, 8 months early: 5.6 percent less, or 689.63.
    - Or the first one lives. Half of his 1,054.10 is 527.05, less 331.00 is
      196.05. 56 months early leave two thirds: 130.70.
    """
    first = *EARLIER[:3], death, *EARLIER[4:]
    sizes = {1: full, 2: 2000.0, 3: 300.0}
    book = former_husbands(monkeypatch, [first, LATER], OF_BOTH, sizes)
    now = month(2025, 1)
    assert months_of(pay(book, first=now, last=now), 3)["2025-01"] == {
        worker: paid,
        3: 237,
    }
    assert named(book, now, now + 5) == [(1, 6, 3, "2025-01")]
    case, role = case_at(book, now), Role.DIVORCED_SPOUSE
    for man, early, dollars in ((worker, months, paid), (2, 37, 544)):
        place = pricing.Place(man, role, start=pricing.Start(early, False))
        given_ = case, case.people[3], place, now
        assert cover.dollars_from(*given_) == dollars


def test_two_former_husbands_without_a_difference(monkeypatch):
    """Both are paid when she claims, and the later one's record is larger.

    So ``price`` pays what the law does. Or half of the later one's 500.00 is
    less than her own 300.00, and only the earlier one's record gives more.
    """
    now, sizes = month(2025, 1), {1: 1900.0, 2: 2000.0, 3: 300.0}
    second = *EARLIER[:5], 756
    book = former_husbands(monkeypatch, [EARLIER, second], OF_BOTH, sizes)
    row = 1, 6, 3, "2025-01"

    def the_first_one_only(case, person, options, past, now):
        return REAL_LARGEST(case, person, options[-1:], past, now)

    fault = "largest", the_first_one_only
    only_with_a_fault(monkeypatch, book, (now, now + 5), fault, row)
    sizes[2] = 500.0
    book = former_husbands(monkeypatch, [EARLIER, LATER], OF_BOTH, sizes)
    assert named(book, now, now + 5) == []


def test_two_marriages_to_the_same_man_are_one_record(monkeypatch):
    """He dies in June 2019, four years after their second wedding.

    She's 62 then, and her benefit starts 50 months early for a widow.
    """
    people = {
        1: ((1955, 1), "male", None, (2019, 6), None, None),
        2: ((1957, 6), "female", None, None, None, None),
    }
    links = [
        (1, 2, (1980, 1), (1995, 1), "divorce"),
        (1, 2, (2015, 1), (2019, 6), "death"),
    ]
    book = small_book(monkeypatch, people, links, full={1: 1200.0})
    now = month(2025, 1)
    assert named(book, now, now) == []


def test_a_refused_month_has_no_amount_to_compare(monkeypatch):
    """The family of ``test_an_increase_that_would_change_the_record``.

    The first husband's record would give more from June on. From December on
    ``price`` refuses the family.
    """
    full = {1: 900.0, 2: 704.9, 3: 1006.9}
    book = former_husbands(monkeypatch, [GONE, GONE], HER, full)
    assert named(book, *span((2025, 11), (2026, 1))) == [(1, 6, 3, "2025-11")]
    assert named(book, *span((2025, 12), (2026, 1))) == []


#: Her first husband died in 2010, and she turns 60 in June 2017.
WIDOW = {
    1: ((1955, 1), "male", None, (2010, 1), None, None),
    2: ((1957, 6), "female", None, None, None, 804),
    3: ((1957, 1), "male", None, None, None, 792),
}
WED_IN_1980 = 1, 2, (1980, 1), (2010, 1), "death"


def married_again(monkeypatch, start, end=None, people=None, full=None):
    links = [WED_IN_1980, (3, 2, start, end, "divorce" if end else "")]
    people = WIDOW | (people or {})
    if people[1][3] is None:
        links[0] = 1, 2, (1980, 1), (2010, 1), "divorce"
    return small_book(monkeypatch, people, links, full=full or {1: 1200.0})


@pytest.mark.parametrize(
    ("end", "paid"), [((2022, 6), {"2025-01": {1: 1452}}), (None, {})]
)
def test_a_widow_who_marries_after_60_is_named(monkeypatch, end, paid):
    """Reason 7, 402(e)(3). Her benefit starts at 60, 74 months early.

    - His 1,200.00 of 2010 is 1,614.20 after 15 increases. The law goes on
      with 71.5 percent of it: 1,154.15.
    - She marries in June 2018, and ``price`` stops. If they divorce in June
      2022 it starts again. At full age, 66 and 2 months, it leaves 48 months
      out: 26 of 74 cost 10 percent, so 1,452.56.
    """
    now = month(2025, 1)
    book = married_again(monkeypatch, (2018, 6), end)
    assert months_of(pay(book, first=now, last=now), 2) == paid
    assert named(book, now, now + 5) == [(1, 7, 2, "2025-01")]
    case, start = case_at(book, now), pricing.Start(74, False)
    place = pricing.Place(1, Role.WIDOW, start=start)
    assert cover.dollars_from(case, case.people[2], place, now) == 1154


DISABLED_AT_52 = *WIDOW[2][:4], (2009, 7), None


@pytest.mark.parametrize(
    ("start", "end", "people", "full", "expected"),
    [
        # At 60, and a month before. That wedding ends the benefit for good,
        # until the divorce.
        ((2017, 6), (2022, 6), {}, {}, 7),
        ((2017, 5), (2022, 6), {}, {}, None),
        # At her full age for a widow, and a month before.
        ((2023, 8), (2024, 6), {}, {}, None),
        ((2023, 7), (2024, 6), {}, {}, 7),
        # Half of the new husband's is more than the first one's.
        ((2018, 6), None, {}, {1: 300.0, 3: 2400.0}, None),
        # Her first husband is alive, and they were divorced.
        (
            (2020, 6),
            None,
            {1: EARLIER, 2: OF_BOTH},
            {1: 2000.0, 2: 300.0},
            None,
        ),
        # She was disabled at 52 and turns 50 in June 2007.
        ((2016, 6), None, {2: DISABLED_AT_52}, {1: 1200.0, 2: 300.0}, 7),
        ((2016, 6), None, {}, {}, None),
    ],
)
def test_which_wedding_counts_for_a_widow(
    monkeypatch, start, end, people, full, expected
):
    now = month(2025, 1)
    book = married_again(monkeypatch, start, end, people, full)
    rows = [(1, expected, 2, "2025-01")] if expected else []
    assert named(book, now, now + 5, ["today"]) == rows


def test_a_disabled_widow_who_marries_after_50(monkeypatch):
    """Up to her conversion at 67 only her own benefit is paid.

    Her own amount is below the first husband's. A former husband who is alive
    can't give her anything while she's married, 402(b)(1)(C).
    """
    disabled = (1965, 6), "female", None, None, (2012, 1), None
    full, now = {1: 1200.0, 2: 300.0}, month(2025, 1)
    for wedding, found in (
        ((2015, 6), [(1, 7, 2, "2025-01")]),
        ((2015, 5), []),
    ):
        book = married_again(monkeypatch, wedding, None, {2: disabled}, full)
        assert named(book, now, now + 5) == found
    full[2] = 1500.0
    book = married_again(monkeypatch, (2015, 6), None, {2: disabled}, full)
    assert named(book, now, now + 5) == []
    older = (1960, 6), *disabled[1:]
    people, full = {1: EARLIER, 2: older}, {1: 2000.0, 2: 300.0}
    book = married_again(monkeypatch, (2020, 7), None, people, full)
    assert named(book, now, now + 5) == []


def test_an_amount_has_to_be_above_the_own_one(monkeypatch):
    """Half of his 1,859.10 is 929.55, for a former wife.

    A widow of 60 is offered the 1,061.20 that a man's 1,000.00 of 2022 has
    become, and has as much herself.
    """
    book, months = divorced(monkeypatch), span((2025, 3), (2025, 11))
    for own, found in (("929.54", [(1, 5, 2, "2025-03")]), ("929.55", [])):
        with monkeypatch.context() as given_own:
            given_own.setattr(cover, "own_amount", always(Fraction(own)))
            assert named(book, *months) == found
    people = {
        1: ((1960, 1), "male", None, (2025, 5), None, None),
        2: ((1965, 6), "female", None, None, (2022, 9), None),
    }
    links, now = [(1, 2, (1990, 1), (2025, 5), "death")], month(2025, 6)
    for his, found in ((1001.0, [(1, 2, 2, "2025-06")]), (1000.0, [])):
        full = {1: his, 2: 1000.0}
        book = small_book(monkeypatch, people, links, full=full)
        assert named(book, now, now) == found


def test_the_amount_is_the_one_from_a_claim_in_that_month(monkeypatch):
    """He has worked since 2008. She claims at 67, in March 2030.

    - The 22 years up to 2029 average 2,506 over 35 years. That gives 1,411.50,
      or 1,589.20 after six increases. Half is 794.60, above her 780.90.
    - From a claim at 62 only 16 years would count: 1,309.90, and half of it
      is 654.95.
    """
    his, hers = him(claim=840), her(claim=804)
    careers = {1: (2008, 2031, 1.0, 0.0)}
    book = divorced(monkeypatch, his, hers, careers=careers)
    now = month(2030, 3)
    case = case_at(book, now)
    asked = cover.amount_from_a_claim(case, case.people[1], now)
    assert asked == Fraction("1589.2")
    assert cover.own_amount(case, case.people[2], now) == Fraction("780.9")
    months, row = (now - 2, now + 2), (1, 5, 2, "2030-03")
    assert named(book, *months) == [row]
    monkeypatch.setattr(pricing, "last_counted_year", always(2023))
    asked = cover.amount_from_a_claim(case, case.people[1], now)
    assert asked == Fraction("1309.9")
    assert named(book, *months) == []


def test_the_run_stops_before_it_prices(monkeypatch):
    links = [(1, 2, (2020, 1), None, "")]
    small_book(monkeypatch, STEPFAMILY, links, FULL_CAREER)

    def too_late(*_):
        raise AssertionError("it has priced first")

    monkeypatch.setattr(program, "price", too_late)
    with pytest.raises(SystemExit, match="family 1, 2025-03, person 3: "):
        program.main(last=month(2025, 4))
    # In February nobody is paid, so there is nothing to stop for.
    with pytest.raises(AssertionError, match="it has priced first"):
        program.main(last=month(2025, 2))


# Two records, or two marriages to the same worker ---------------------------

#: The full benefit of 2024 for an average of 3,000 a month: 90 percent of
#: 1,051 and 32 percent of the rest. It's 1,600.80 after December's increase.
OF_2024 = 1569.5


@pytest.mark.parametrize("sexes", [("male", "female"), ("female", "male")])
def test_a_first_marriage_after_60_outlasts_a_second_one(monkeypatch, sexes):
    """Reason 7, 402(e)(3)(A) and (f)(3)(A): also if both came after 60.

    - She marries at 60 and is widowed in January 2024, at 64. Her benefit
      starts 32 of 80 months early: 28.5 x 32/80 percent of 1,600.80 leave
      1,418.30.
    - The wedding of March 2024 doesn't count for the law. ``price`` pays her
      nothing from that month on.
    """
    his, hers = sexes
    people = {
        1: ((1962, 1), his, None, (2024, 1), None, None),
        2: ((1960, 1), hers, None, None, None, None),
        3: ((1960, 1), his, None, None, None, None),
    }
    links = [
        (1, 2, (2020, 2), (2024, 1), "death"),
        (3, 2, (2024, 3), None, ""),
    ]
    book = small_book(monkeypatch, people, links, full={1: OF_2024})
    now = month(2025, 1)
    assert months_of(pay(book, first=now, last=now), 2) == {}
    assert named(book, now, now + 5) == [(1, 7, 2, "2025-01")]
    case, start = case_at(book, now), pricing.Start(32, False)
    place = pricing.Place(1, Role.WIDOW, start=start)
    assert cover.dollars_from(case, case.people[2], place, now) == 1418


@pytest.mark.parametrize("sexes", [("male", "female"), ("female", "male")])
def test_a_divorced_parent_keeps_the_care_benefit_at_60(monkeypatch, sexes):
    """402(g) and 416(d)(3) ask for no ten years, before 60 or after.

    - They were married from 2010 to 2016. He dies in January 2025, and three
      quarters of his 1,593.90 are 1,195.40 for each of the two.
    - She turns 60 in February 2025, which changes nothing. The child turns 16
      in January 2028, so December 2027 is her last month, 402(s)(1). Three
      increases have made 1,593.90 into 1,691.30: 1,268.40 for each.
    """
    his, hers = sexes
    people = {
        1: ((1963, 1), his, None, (2025, 1), None, None),
        2: ((1965, 2), hers, None, None, None, None),
        3: ((2012, 1), "male", (1, 2), None, None, None),
    }
    links = [(1, 2, (2010, 1), (2016, 1), "divorce")]
    book = small_book(monkeypatch, people, links, full={1: 1593.9})
    months = span((2025, 1), (2028, 1))
    priced = pay(book, "today", *months)
    hers, childs = months_of(priced, 2), months_of(priced, 3)
    assert hers["2025-01"] == hers.get("2025-02") == {1: 1195}
    assert hers["2027-12"] == childs["2027-12"] == {1: 1268}
    assert "2028-01" not in hers and "2028-01" in childs
    paid = priced.paid[priced.paid["person_id"] == 2]
    assert set(paid["role"]) == {"mother_father"} and len(paid) == 36
    account(priced, book, "today", *months)
    assert named(book, *months) == []


#: She turns 60 in January 2025. Her first husband died a year before and her
#: second one in that month, each after more than ten years. The son of the
#: first one is 13.
CARE_AT_60 = {
    1: ((1962, 1), "male", None, (2024, 1), None, None),
    2: ((1959, 1), "male", None, (2025, 1), None, None),
    3: ((1965, 1), "female", None, None, None, None),
    4: ((2011, 6), "male", (1, 3), None, None, None),
}


@pytest.mark.parametrize(
    ("father", "full", "paid", "worker", "found"),
    [
        # The first record is larger only because of the child.
        (1, {1: OF_2024, 2: 1502.3}, 1162, 2, [(1, 6, 3, "2025-01")]),
        # The son is the second one's, and that record is the one in use.
        (2, {1: 1594.0, 2: 1472.7}, 1195, 2, []),
    ],
)
def test_the_care_of_a_child_counts_on_both_records(
    monkeypatch, father, full, paid, worker, found
):
    """Reason 6 and the floor of 402(q)(5)(D).

    - The two records stand at 1,600.80 and 1,625.90. A benefit that starts at
      60 keeps 71.5 percent: 1,144.50 and 1,162.50. In a month with the child
      in care the cut can't go below 75 percent: 1,200.60 on the first one.
      ``price`` pays the later record's 1,162.
    - Or the later record stands at 1,593.90 and has the child: 1,195.40. The
      other one's 1,625.80 leaves 1,162.40, so ``price`` pays the larger one.
    """
    people = CARE_AT_60 | {4: (*CARE_AT_60[4][:2], (father, 3), *[None] * 3)}
    links = [
        (1, 3, (1990, 1), (2012, 1), "divorce"),
        (2, 3, (2013, 1), (2023, 6), "divorce"),
    ]
    book = small_book(monkeypatch, people, links, full=full)
    now = month(2025, 1)
    hers = months_of(pay(book, first=now, last=now), 3)["2025-01"]
    assert hers == {worker: paid}
    assert named(book, now, now) == found
    case = case_at(book, now)
    offered = {
        place.worker: cover.dollars_from(
            case,
            case.people[3],
            place._replace(start=pricing.Start(84, False)),
            now,
        )
        for place in pricing.options_for(case, case.people[3], {1, 2}, now)
    }
    assert offered == ({1: 1200, 2: 1162} if found else {1: 1162, 2: 1195})


@pytest.mark.parametrize("death", [None, (2024, 1)])
@pytest.mark.parametrize("hers", [None, 300.0, 700.0, 1300.0])
@pytest.mark.parametrize("claim", [744, 804])
def test_the_amount_with_a_child_is_the_one_from_the_whole_record(
    monkeypatch, death, hers, claim
):
    """``dollars_from`` leaves the child off the record, for the maximum.

    Wherever the maximum doesn't cut the whole record, this gives the same
    amount: for a divorced wife, a surviving one and a widow, with a small, a
    larger or no benefit of her own, and with an early or a later claim.
    """
    people = {
        1: ((1956, 1), "male", None, death, None, claim),
        2: ((1960, 6), "female", None, None, None, 744),
        3: ((2012, 1), "male", (1, 2), None, None, None),
    }
    links = [(1, 2, (1990, 1), (2020, 1), "divorce")]
    full = {1: 1400.0} | ({2: hers} if hers else {})
    book, now = small_book(monkeypatch, people, links, full=full), WHOLE[0]
    case = case_at(book, now)
    states = {w: case.record(w, now) for w in case.bases}
    if death:
        roles = Role.WIDOW, Role.SURVIVING_DIVORCED_SPOUSE
        starts = [pricing.Start(n, False) for n in (0, 30, 80)]
    else:
        roles, starts = (Role.DIVORCED_SPOUSE,), [pricing.Start(0, True)]
    child = pricing.beneficiary(
        pricing.Place(1, Role.CHILD), case.people[3], states
    )
    compared = 0
    for role in roles:
        for start in starts:
            place = pricing.Place(1, role, 3, start)
            result = family_benefits(
                states[1][0],
                [pricing.beneficiary(place, case.people[2], states), child],
                payment_month=pricing.year_month(now),
                params=case.law,
                standalone=True,
            )
            if result.family_maximum_binding:
                continue
            compared += 1
            assert cover.dollars_from(case, case.people[2], place, now) == (
                result.by_id()["2"].whole_dollar_auxiliary
            )
    assert compared >= 1


def twice_to_the_same(monkeypatch, *spans, his=None, more=None, links=()):
    """Both are born in January 1963. She claims at 62, in January 2025."""
    man = (1963, 1), "male", None, None, None, 744
    people = {
        1: man[:3] + tuple((his or {}).get(n, man[n]) for n in (3, 4, 5)),
        2: ((1963, 1), "female", None, None, None, 744),
    }
    ended = [(1, 2, *each, "divorce") for each in spans]
    return small_book(
        monkeypatch,
        people | (more or {}),
        [*ended, *links],
        {1: (1985, 2024, 1.0, 0.0)},
        full={1: 1593.9},
    )


SIX_YEARS = (1990, 1), (1996, 1)
SIX_MORE = (1997, 1), (2003, 1)
IN_2024 = {3: (2024, 6), 5: None}


@pytest.mark.parametrize(
    ("spans", "met"),
    [
        # The manual's own two examples, by the month.
        (((1980, 5), (1986, 5), (1987, 7), (1990, 9)), True),
        (((1980, 5), (1986, 5), (1988, 1), (1990, 9)), False),
        # The calendar year counts: 23 months are no gap, and 13 can be one.
        (((1980, 1), (1986, 1), (1987, 12), (1990, 1)), True),
        (((1980, 1), (1986, 12), (1988, 1), (1990, 1)), False),
        # 120 months from the first wedding to the last divorce, and 119.
        (((1980, 1), (1986, 1), (1987, 1), (1990, 1)), True),
        (((1980, 1), (1986, 1), (1987, 1), (1989, 12)), False),
        # Ten years before the first divorce are enough, whatever came later.
        (((1970, 1), (1982, 1), (1987, 1), (1989, 1)), True),
        # Three marriages: both gaps count, or the first or the second alone.
        (
            ((1980, 1), (1984, 1), (1985, 1), (1987, 1), (1988, 1), (1990, 1)),
            1,
        ),
        (
            ((1980, 1), (1984, 1), (1986, 1), (1987, 1), (1988, 1), (1990, 1)),
            0,
        ),
        (
            ((1980, 1), (1984, 1), (1985, 1), (1987, 1), (1989, 1), (1990, 1)),
            0,
        ),
        (
            ((1970, 1), (1971, 1), (1980, 1), (1985, 1), (1986, 1), (1990, 1)),
            1,
        ),
        # Ten years before the second divorce, over a gap.
        (
            ((1970, 1), (1974, 1), (1975, 1), (1980, 1), (1985, 1), (1986, 1)),
            1,
        ),
    ],
)
@pytest.mark.parametrize("dead", [False, True])
def test_the_ten_years_of_two_marriages_to_one_worker(
    monkeypatch, spans, met, dead
):
    """POMS RS 00202.005 A, and the same for a survivor.

    Ten years from the first wedding to the last divorce, if the second
    wedding came by the end of the calendar year after the first divorce's.
    Amounts are in the next test. This one asks only whether there is one.
    """
    pairs = [each for each in zip(spans[::2], spans[1::2], strict=True)]
    his = {3: (2024, 6), 5: None} if dead else {}
    people = {
        1: ((1950, 1), "male", None, his.get(3), None, his.get(5, 744)),
        2: ((1950, 1), "female", None, None, None, 744),
    }
    ended = [(1, 2, *each, "divorce") for each in pairs]
    now = WHOLE[0]
    book = small_book(monkeypatch, people, ended, full={1: 1000.0})
    paid = pay(book, first=now, last=now).paid
    role = "surviving_divorced_spouse" if dead else "divorced_spouse"
    assert paid.loc[paid["person_id"] == 2, "role"].tolist() == [role] * met
    assert named(book, now, now) == []


@pytest.mark.parametrize(
    ("spans", "his", "paid", "found"),
    [
        # Six and six years, with a gap that counts: 156 months in all.
        ((SIX_YEARS, SIX_MORE), {}, 517, None),
        # The same gap, for a worker who dies at 61, and for one who waits.
        ((SIX_YEARS, SIX_MORE), IN_2024, 1256, None),
        ((SIX_YEARS, SIX_MORE), {5: 840}, None, 5),
        # A wedding a year too late, so each marriage stands by itself.
        ((SIX_YEARS, ((1998, 1), (2004, 1))), {}, None, None),
        ((SIX_YEARS, ((1998, 1), (2004, 1))), IN_2024, None, None),
        ((SIX_YEARS, ((1998, 1), (2004, 1))), {5: 840}, None, None),
        # Twelve years, and five years later two more.
        ((((1980, 1), (1992, 1)), ((1997, 1), (1999, 1))), {}, 517, None),
        (
            (((1980, 1), (1992, 1)), ((1997, 1), (1999, 1))),
            IN_2024,
            1256,
            None,
        ),
        # One marriage over the whole time.
        ((((1990, 1), (2003, 1)),), {}, 517, None),
        ((((1990, 1), (2003, 1)),), IN_2024, 1256, None),
    ],
)
def test_two_marriages_pay_what_one_over_the_whole_time_does(
    monkeypatch, spans, his, paid, found
):
    """416(d)(1) and (2), by the manual's rule for the gap.

    - Half of his 1,593.90 is 796.95. She claims at 62, 60 months early: 36 at
      25/36 and 24 at 5/12 of a percent are 35 percent. That leaves 518.01, or
      517.90 after rounding down half the amount first.
    - If he dies in June 2024, December's increase makes it 1,625.70. She was
      61 and 5 months old, 67 of the 84 months from 60 to 67 early. 28.5 x
      67/84 percent less leave 1,256.10.
    - If he waits, his record could pay her before his claim: reason 5.
    """
    book, now = twice_to_the_same(monkeypatch, *spans, his=his), WHOLE[0]
    priced = pay(book, first=now, last=now)
    hers = months_of(priced, 2).get("2025-01", {})
    assert hers == ({1: paid} if paid else {})
    rows = [(1, found, 2, "2025-01")] if found else []
    assert named(book, now, now + 5) == rows


@pytest.mark.parametrize(
    ("second", "found"),
    [
        # Twelve years, and later three more. The last divorce was in 2023.
        (((2020, 1), (2023, 3)), "2025-03"),
        (None, "2025-01"),
    ],
)
def test_the_two_years_run_from_the_last_divorce(monkeypatch, second, found):
    """Reason 5, 402(b)(4)(A) and 20 CFR 404.331(f).

    He's 64 and waits until 70. She's 62 or over. A benefit on his record
    before his claim needs two years after the divorce, and a second marriage
    to him starts them again.
    """
    people = {
        1: ((1960, 6), "male", None, None, None, 840),
        2: ((1961, 6), "female", None, None, None, 744),
    }
    spans = [((1983, 1), (1995, 1)), *([second] if second else [])]
    links = [(1, 2, *each, "divorce") for each in spans]
    careers = {1: (1985, 2024, 1.0, 0.0)}
    book = small_book(monkeypatch, people, links, careers)
    assert named(book, WHOLE[0], WHOLE[0] + 5) == [(1, 5, 2, found)]


def test_a_gap_does_not_count_for_a_new_weddings_first_year(monkeypatch):
    """416(b) and (c) ask how long this marriage has lasted, not both.

    They were married for twelve years and marry again a year later, in May
    2024. For the first year of a spouse's benefit only the months since then
    count here, so reason 4 names her until April 2025.
    """
    people = {
        1: ((1963, 1), "male", None, None, None, 744),
        2: ((1963, 1), "female", None, None, None, 744),
    }
    links = [
        (1, 2, (2011, 1), (2023, 5), "divorce"),
        (1, 2, (2024, 5), None, ""),
    ]
    book = small_book(monkeypatch, people, links, full={1: 1593.9})
    case = case_at(book, WHOLE[1])
    briefly = [
        month_text(now)
        for now in range(WHOLE[0], WHOLE[0] + 12)
        if cover.married_briefly(case, case.people[2], now)
    ]
    assert briefly == ["2025-01", "2025-02", "2025-03", "2025-04"]
    # Nor does it count for the nine months before a death, in reason 4.
    people[1] = (*people[1][:3], (2025, 1), None, 744)
    links[1] = (1, 2, (2024, 5), (2025, 1), "death")
    book = small_book(monkeypatch, people, links, full={1: 1593.9})
    assert named(book, WHOLE[0], WHOLE[0] + 5) == [(1, 4, 2, "2025-01")]


@pytest.mark.parametrize(
    ("second", "found"),
    [(SIX_MORE, [2]), (((1998, 1), (2004, 1)), [])],
)
def test_a_disabled_survivor_of_two_short_marriages(
    monkeypatch, second, found
):
    """Reason 2 asks for the same ten years, 402(e)(1)(B)(ii).

    She's 50 and disabled, with 300 of her own. 71.5 percent of his amount
    would be more.
    """
    people = {
        1: ((1963, 1), "male", None, (2024, 6), None, None),
        2: ((1975, 1), "female", None, None, (2024, 3), None),
    }
    links = [(1, 2, *each, "divorce") for each in (SIX_YEARS, second)]
    full, now = {1: 1593.9, 2: 300.0}, WHOLE[0]
    book = small_book(monkeypatch, people, links, full=full)
    assert [row[1] for row in named(book, now, now + 5)] == found


def test_the_readme_names_the_rule_for_two_marriages_to_one_worker():
    text = README.read_text()
    for words in (
        "POMS RS 00202.005",
        "no later than the calendar year immediately following the calendar"
        " year of the divorce",
        "at least 10 years immediately before your divorce became final",
        "20 CFR 404.336(a)(2)",
        "That's our reading",
    ):
        assert words in text, words


def test_the_months_run_from_her_claim_and_not_from_62(monkeypatch):
    """402(q)(6)(A)(ii): she's 62 in January 2025 and claims at 64.

    Two former husbands were paid all along. Half of the second one's 1,658.20
    is 829.10. The 36 months from her claim to 67 cost 25 percent: 621.80.
    The 60 months from 62 would cost 35 percent: 538.90.
    """
    man = (1963, 1), "male", None, None, None, 744
    woman = (1963, 1), "female", None, None, None, 768
    full, now = {1: 1000.0, 2: 1593.9}, month(2027, 1)
    book = former_husbands(monkeypatch, [man, man], woman, full)
    assert months_of(pay(book, first=now, last=now), 3) == {
        "2027-01": {2: 621}
    }
    assert named(book, now - 1, now + 5) == []
    case, her_, past = case_at(book, now), 3, no_past()
    options = pricing.options_for(case, case.people[her_], {1, 2}, now)
    most = cover.largest(case, case.people[her_], options, past, now)
    assert most == 621
    assert set(map(tuple, past.had.values())) == {(now,)}


def test_the_readme_calls_the_reduction_months_an_assumption():
    text = README.read_text()
    assert (
        "For comparison we assume that each qualifying record starts accruing"
        " reduction months when it's first available under our filing rules,"
        " including months when another record pays more."
    ) in text
    for words in (
        "The statute leaves this open",
        "404.411(a) and 404.407(e)",
        "never from 62 (42 U.S.C. 402(q)(6)(A)(ii))",
        "Who claimed on one record alone doesn't get the other one's benefit",
    ):
        assert words in text, words
    assert "By the law it counts from the first month" not in text
    assert "(r)(1)" not in text and "402(r)(1)" not in cover.largest.__doc__


def disabled_later(monkeypatch, death, award, wedding=None, child=None):
    """She's born in 1970. Half a century old, she's disabled, and marries."""
    people = {
        1: ((1965, 1), "male", None, death, None, None),
        2: ((1970, 1), "female", None, None, award, None),
        3: ((1970, 1), "male", None, None, None, None),
    }
    people |= {4: (child, "male", (1, 2), None, None, None)} if child else {}
    links = [(1, 2, (1995, 1), death, "death")]
    links += [(3, 2, wedding, None, "")] if wedding else []
    full = {1: 1569.5, 2: 270.0}
    return small_book(monkeypatch, people, links, full=full)


@pytest.mark.parametrize(("wedding", "reason"), [(None, 2), ((2024, 11), 7)])
@pytest.mark.parametrize(
    ("death", "child", "in_time"),
    [
        # The month of the death and the 84 after it end in January 2021.
        ((2014, 1), None, False),
        # They end in December 2023, or in January 2024: the disability began
        # in the year of the award, perhaps in its first month.
        ((2016, 12), None, False),
        ((2017, 1), None, True),
        # The mother's benefit ran until the child turned 16: December 2016
        # is the last month, or January 2017.
        ((2014, 1), (2001, 1), False),
        ((2014, 1), (2001, 2), True),
    ],
)
def test_a_survivors_disability_has_to_begin_in_time(
    monkeypatch, death, child, in_time, wedding, reason
):
    """402(e)(4): within seven years, for reason 2 and for reason 7.

    She's awarded in May 2024. She stays single, or marries in November, at
    54. Too late for the period, a wedding under 60 isn't one that the law
    leaves out either, also once she's 60.
    """
    now = month(2025, 1)
    book = disabled_later(monkeypatch, death, (2024, 5), wedding, child)
    hers = months_of(pay(book, first=now, last=now), 2)
    assert hers == {"2025-01": {2: 275}}
    rows = [(1, reason, 2, "2025-01")] if in_time else []
    assert named(book, now, now + 5) == rows


def test_a_wedding_at_54_after_a_late_disability_counts_at_60(monkeypatch):
    """A wedding at 60 is left out, whatever came before."""
    months = span((2030, 1), (2030, 3))
    for wedding, found in (((2024, 11), []), ((2030, 1), [7])):
        book = disabled_later(monkeypatch, (2014, 1), (2024, 5), wedding)
        assert [row[1] for row in named(book, *months)] == found


def test_one_refused_month_is_not_a_refused_year(monkeypatch):
    """Both parents claim in December 2025, and the child is on both records.

    That month is refused. From January to November nobody had a benefit, so
    the year has 0 dollars and one refused month. The next year is refused.
    """
    parent = (1963, 12), "male", None, None, None, 744
    book = small_book(
        monkeypatch,
        {
            1: parent,
            2: (parent[0], "female", *parent[2:]),
            3: ((2011, 1), "male", (1, 2), None, None, None),
        },
        [(1, 2, (2005, 1), None, "")],
        full={1: 1593.9, 2: 1593.9},
    )
    for first, cells in (
        ((2025, 1), ["0 (1)", "refused"]),
        # Of the months asked for in 2025, all are refused.
        ((2025, 12), ["refused", "refused"]),
    ):
        months = month(*first), month(2026, 12)
        priced = {law: pay(book, law, *months) for law in LAWS}
        for law in LAWS:
            refused = priced[law].outcomes["reason"].ne("").sum()
            assert refused == len(priced[law].outcomes) == 13
        table = yearly(book, priced, *months)
        assert table.values.tolist() == [cells, cells]
    # Without December there is no refused month, and nothing to pay.
    months = month(2025, 1), month(2025, 11)
    priced = {law: pay(book, law, *months) for law in LAWS}
    assert yearly(book, priced, *months).values.tolist() == [["0"], ["0"]]


def test_the_month_just_before_the_window_counts(monkeypatch):
    """She claims in December 2024 and he a month later, so reason 5 holds in
    December only. ``price`` starts her benefit a month late.
    """
    people, links, careers = CLAIMED_BEFORE_HIM
    man = (1960, 1), *people[1][1:5], 780
    woman = (1962, 12), *people[2][1:5], 744
    book = small_book(monkeypatch, {1: man, 2: woman}, links, careers)
    now = month(2025, 1)
    assert months_of(pay(book, first=now, last=now), 2).keys() == {"2025-01"}
    assert named(book, now, now + 5) == [(1, 5, 2, "2025-01")]


def test_a_record_that_pays_only_later_in_the_window_counts(monkeypatch):
    """Her first husband was unpaid in 2023, and she could have had a benefit.

    He claims in June 2024. She's married to another man from January 2024 to
    February 2025, and then ``price`` starts her on the first one's record.
    """
    people, links, careers = CLAIMED_BEFORE_HIM
    man = (1960, 6), *people[1][1:5], 768
    other = (1961, 1), "male", None, None, None, None
    links = [*links, (3, 2, (2024, 1), (2025, 2), "divorce")]
    book = small_book(monkeypatch, people | {1: man, 3: other}, links, careers)
    first, last = span((2025, 1), (2025, 6))
    hers = months_of(pay(book, first=first, last=last), 2)
    assert min(hers) == "2025-02"
    assert named(book, first, last) == [(1, 5, 2, "2025-01")]


def test_an_award_and_a_wedding_in_one_month(monkeypatch):
    """402(e)(3): at 55, with both in March 2024, the wedding doesn't count.

    The disability began in the year of the award, perhaps in January. So a
    wedding from then on may not count either, and she's named. One in the
    December before does count.
    """
    now = month(2025, 1)
    for wedding, found in (
        ((2024, 3), [(1, 7, 2, "2025-01")]),
        ((2024, 1), [(1, 7, 2, "2025-01")]),
        ((2023, 12), []),
    ):
        book = disabled_later(monkeypatch, (2020, 1), (2024, 3), wedding)
        people = dict(families._PEOPLE)
        people[2] = (1968, 11), *people[2][1:]
        links = families._MARRIAGES
        full = {1: 1569.5, 2: 270.0}
        book = small_book(monkeypatch, people, links, full=full)
        assert named(book, now, now + 5) == found


def test_the_oldest_of_three_records_counts(monkeypatch):
    """Three husbands, eleven years each in all. The first one has the most.

    She claims at 62, in January 2025, with all three paid. ``price`` has her
    on the last one's record.
    """
    man = (1963, 1), "male", None, None, None, 744
    woman = (1963, 1), "female", None, None, None, 744
    full, now = {1: 2000.0, 2: 1000.0, 3: 1000.0}, month(2025, 1)
    book = former_husbands(monkeypatch, [man] * 3, woman, full)
    assert months_of(pay(book, first=now, last=now), 4) == {
        "2025-01": {3: 325}
    }
    assert named(book, now, now + 5) == [(1, 6, 4, "2025-01")]


def test_a_surviving_divorced_spouse_who_marries_at_62(monkeypatch):
    """Reason 7 is for her too, not only for a widow, 402(e)(3)(A)."""
    people = {
        1: ((1960, 1), "male", None, (2020, 1), None, None),
        2: ((1962, 1), "female", None, None, None, None),
        3: ((1962, 1), "male", None, None, None, None),
    }
    links = [
        (1, 2, (1990, 1), (2005, 1), "divorce"),
        (3, 2, (2024, 1), None, ""),
    ]
    book = small_book(monkeypatch, people, links, full={1: 1500.0})
    now = month(2025, 1)
    assert months_of(pay(book, first=now, last=now), 2) == {}
    assert named(book, now, now + 5) == [(1, 7, 2, "2025-01")]


def test_a_long_first_marriage_to_the_same_worker_is_enough_at_60(monkeypatch):
    """The second one was short, and their child is 13.

    After eleven years in the first one she's a surviving divorced spouse, so
    from 60 on she doesn't fall back on the benefit for the care of the child.
    He dies when she's 66, six months before her full age for a widow. 28.5 x
    6/78 percent of 1,593.90 leave 1,558.90. A mother would get 1,195.40.
    """
    people = {
        1: ((1963, 1), "male", None, (2025, 1), None, None),
        2: ((1959, 1), "female", None, None, None, None),
        3: ((2011, 6), "male", (1, 2), None, None, None),
    }
    links = [
        (1, 2, (1984, 1), (1995, 1), "divorce"),
        (1, 2, (2010, 1), (2013, 1), "divorce"),
    ]
    book = small_book(monkeypatch, people, links, full={1: 1593.9})
    now = month(2025, 1)
    paid = pay(book, first=now, last=now).paid
    hers = paid[paid["person_id"] == 2]
    assert hers["role"].tolist() == ["surviving_divorced_spouse"]
    assert hers["dollars"].tolist() == [1558]
    assert named(book, now, now) == []


def test_a_care_benefit_has_no_reduction_that_could_be_wrong(monkeypatch):
    """She was disabled when he died in 2018, and could have had more then.

    Since her conversion in August 2023 she has had the benefit for the care
    of their child. It isn't reduced for age, so nothing is left of the years
    before, and nobody has to be named. 75 percent of his 1,000.00 of 2018,
    1,148.50 by January 2025, are 861.30. She isn't insured herself.
    """
    people = {
        1: ((1958, 5), "male", None, (2018, 4), None, None),
        2: ((1957, 2), "female", None, None, (2007, 10), None),
        3: ((2010, 4), "male", (1, 2), None, None, None),
    }
    links = [(1, 2, (2009, 3), (2013, 9), "divorce")]
    book = small_book(monkeypatch, people, links, full={1: 1000.0})
    now = month(2025, 1)
    assert months_of(pay(book, first=now, last=now), 2) == {
        "2025-01": {1: 861}
    }
    assert named(book, now, now + 5) == []
    # In 2018 reason 2 did hold.
    case = case_at(book, now)
    assert cover.disabled_with_more(case, case.people[2], month(2018, 5))


# Amounts by hand ------------------------------------------------------------

#: The SHA-256 of the file with the 57 questions.
QUESTIONS = "8f5bf3e9f1039b046bc92a276a88fc257bf2edb482b8f6b593f868fcfd013627"
#: June 2028, which the payment rules refuse for family 9.
REFUSED = {42, 43, 44}
#: The answers that hold for the second reading of a rule.
SECOND = {25, 26, 27}


def program_answers(priced, asked):
    """Dollars by question; missing where the month was refused."""
    found = {}
    for row in asked.itertuples():
        paid = priced[row.law].paid
        now, who = paid["month"] == row.month, paid["person_id"]
        hers = paid.loc[now & (who == row.person_id), "dollars"]
        found[row.question] = hers.sum(skipna=False) if len(hers) else 0
    return pd.Series(found, dtype="Int64")


def compare(priced):
    """Each of the 54 amounts that both sides have, and why 3 are missing."""
    asked = families.questions()
    text = asked.assign(month=asked["month"].map(month_text))
    text = text.to_csv(index=False).encode()
    assert hashlib.sha256(text).hexdigest() == QUESTIONS, "other questions"
    by_hand = pd.read_csv(BY_HAND).set_index("question")
    assert by_hand.index.tolist() == list(range(1, 58))
    second = by_hand.index[by_hand["answer"] == "second"]
    assert set(second) == SECOND and by_hand["answer"].ne("first").sum() == 3
    answers = program_answers(priced, asked)
    refused = set(answers.index[answers.isna()])
    assert refused == REFUSED, f"no amount for the questions {refused}"
    answers = answers.dropna()
    assert len(answers) == 54
    given_ = by_hand["dollars"]
    wrong = [
        f"question {n}: {given_[n]} by hand, {here} here"
        for n, here in answers.items()
        if given_[n] != here
    ]
    assert not wrong, "\n".join(wrong)


def test_by_hand(whole):
    compare(whole)
    nothing = {}
    for law, priced in whole.items():
        no_amount = priced.paid["dollars"].mask(priced.paid["month"] > 0)
        paid = priced.paid.assign(dollars=no_amount)
        nothing[law] = priced._replace(paid=paid)
    with pytest.raises(AssertionError, match="no amount for the questions"):
        compare(nothing)


def percents_as_shares(year, now, rises):
    rises = dict.fromkeys(rises, 0.02)
    return REAL["applicable_cola_percents"](year, now, rises)


@pytest.mark.parametrize(
    ("name", "fault"),
    [
        ("applicable_cola_percents", percents_as_shares),
        (
            "reduction_months",
            lambda person, widow, months, law: REAL["reduction_months"](
                person, widow, months[-1:], law
            ),
        ),
    ],
)
def test_by_hand_catches_wrong_amounts(lives, monkeypatch, name, fault):
    monkeypatch.setattr(pricing, name, fault)
    with pytest.raises(AssertionError, match="by hand"):
        compare({law: pay(lives, law, *WHOLE) for law in LAWS})


def test_readme_names_the_departures_and_the_refused_books():
    text = README.read_text()
    assert f"- {57 - len(SECOND) - len(REFUSED)} answers matched" in text
    assert f"- {len(SECOND)} matched after a second reading" in text
    assert f"- {len(REFUSED)} can't be compared" in text
    apart = text.split("## Where it departs from the law")[1].split("\n## ")[0]
    assert "A departure can make a payment too high or too low." in apart
    for section in (
        "402(k)(2)(B)",
        "402(e)(3)",
        "415(f)",
        "special minimum",
        "415(a)(1)(C)",
        "423(c)(2)",
    ):
        assert section in apart, section
    for number in (6, 7):
        assert f"(reason {number} below)" in apart, number
    assert "402(w)" not in apart
    refused = text.split("## Books that it refuses")[1].split("\n## ")[0]
    for word in ("215(b)(2)(A)", "ceiling", "before 18", "1983"):
        assert word in refused, word
    assert "another family" not in refused
    for words in (
        "also if they were changed after the book was built",
        "award that has begun by the end of the months asked for",
        "also if nobody is left to be paid on that record",
        "also where the parent's record could never have paid",
        "each of its records counts as cut, so it refuses more than it must",
        "if a benefit was reduced for age and they had seen the family change",
        "A worker who is alone on the record goes on being paid",
    ):
        assert words in refused, words
    assert "a reason in words" in text
    assert "only if it ends the benefit that is being paid" in text
    hidden = text.split("## What it can't show")[1]
    assert "`price` refuses only reason 1" in hidden
    for reason in cover.REASONS:
        assert f"\n  {reason}. " in hidden, reason
    assert "`price` pays only for the care of a child of the two" in hidden
    # What not_covered doesn't ask, so that it can name somebody needlessly.
    for words in ("(402(e)(4))", "416(b), (c) and (k)", "on an application"):
        assert words in hidden, words
    assert "for seven kinds of families" in text
    assert len(cover.REASONS) == 7
    for section in ("(g)(1)(E)", "402(h)", "402(d)(1)(H)"):
        assert section in hidden, section
    assert "A family is everybody who is linked" in text
    assert "11 to 111 for families 1 to 11" in text


# Staying apart --------------------------------------------------------------


def nothing_imports_the_folder(folder):
    files = sorted(folder.rglob("*.py"))
    assert files
    named = [f.name for f in files if "joined_run_invented" in f.read_text()]
    assert not named, f"imported by {named}"


def test_no_import_from_the_package(tmp_path):
    nothing_imports_the_folder(PACKAGE)
    (tmp_path / "made_up.py").write_text(
        "from joined_run_invented import price\n"
    )
    with pytest.raises(AssertionError, match="made_up.py"):
        nothing_imports_the_folder(tmp_path)


CHILD = """
import json, os, sys
opened = []
def hook(event, args):
    if event == "open" and not isinstance(args[0], int):
        opened.append(os.path.abspath(os.fsdecode(args[0])))
sys.addaudithook(hook)
path, last, extra = json.loads(sys.argv[1])
sys.path[:] = path
from joined_run_invented import run
if extra:
    open(extra).close()
run.main(last=last)
sys.stderr.write("OPENED" + json.dumps(opened))
"""


def opened_by_the_run(extra=None):
    path = [str(SCRIPTS), str(PACKAGE.parent), *filter(None, sys.path)]
    found = subprocess.run(
        [sys.executable, "-B", "-I", "-S", "-c", CHILD]
        + [json.dumps([path, month(2027, 6), extra])],
        capture_output=True,
        text=True,
        timeout=170,
    )
    assert found.returncode == 0, found.stderr[-2000:]
    assert found.stdout.startswith("INVENTED DATA - NOT A RESULT\nStand-ins:")
    return json.loads(found.stderr.split("OPENED")[1])


def no_data_file(opened):
    """Python's own files, installed libraries and program text are no data."""
    ours = (PACKAGE, SCRIPTS / "joined_run_invented")
    roots = {sys.prefix, sys.base_prefix, os.path.dirname(os.__file__)}
    roots |= {p for p in sys.path if p.endswith("site-packages")}
    # The system's time zones and version, which Python's library reads.
    roots |= {*TZPATH, "/System/Library/CoreServices"}
    roots = [os.path.realpath(r) + os.sep for r in roots]
    data = []
    for name in map(os.path.realpath, opened):
        text = Path(name).suffix in (".py", ".pyc")
        if text and any(Path(name).is_relative_to(o) for o in ours):
            continue
        if not name.startswith((*roots, "/dev/")):
            data.append(name)
    assert opened and not data, f"opened {data}"


def test_no_data_file_is_opened(tmp_path):
    no_data_file(opened_by_the_run())
    extra = tmp_path / "made_up.csv"
    extra.write_text("x\n")
    with pytest.raises(AssertionError, match="made_up.csv"):
        no_data_file(opened_by_the_run(str(extra)))
