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
from dataclasses import replace
from pathlib import Path
from zoneinfo import TZPATH

import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from joined_run_invented import checks, dates, families  # noqa: E402
from joined_run_invented import price as pricing  # noqa: E402
from joined_run_invented import run as program  # noqa: E402
from joined_run_invented.book import KEYS, month, month_text  # noqa: E402

import populace_dynamics  # noqa: E402
from populace_dynamics.track_b.gross_benefits import (  # noqa: E402
    FamilyKind,
    Role,
)

PACKAGE = Path(populace_dynamics.__file__).resolve().parent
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


def small_book(monkeypatch, people, marriages=(), careers=None):
    """A book of a few people; nobody without a career here is insured."""
    monkeypatch.setattr(families, "_PEOPLE", people)
    monkeypatch.setattr(families, "_MARRIAGES", list(marriages))
    no_pay = dict.fromkeys(people, (1951, 1950, 0.0, 0.0))
    monkeypatch.setattr(families, "_PAY", no_pay | (careers or {}))
    return families.invented_lives()


def only(lives, *numbers):
    """The book with these families and nobody else."""
    tables = {}
    for name in KEYS:
        table = getattr(lives, name)
        kept = (table["person_id"] // 10).isin(numbers)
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
    assert set(odd["person_id"] // 10) == {families.BOOK_ONLY}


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


@settings(max_examples=50, deadline=None, database=None)
@given(st.integers(720, 1200), st.sampled_from(range(60, 85, 2)))
def test_widow_months_stay_within_the_period(age, period):
    months = pricing.widow_reduction_months(age, period)
    assert 0 <= months <= period
    assert (months == 0) == (age >= 720 + period)


def test_a_widow_past_full_age_is_not_reduced(lives, monkeypatch):
    span, book = (month(2031, 6), month(2031, 8)), only(lives, 11)
    assert "widow" in set(pay(book, "today", *span).paid["role"])
    monkeypatch.setattr(
        pricing,
        "widow_reduction_months",
        lambda age, period: period - (age - 720),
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


def two_former_husbands(monkeypatch, men, woman, full):
    """A book in which 3 left husband 1 in 1991 and husband 2 in 2005.

    ``full`` gives each person's full benefit at 62, before any increase.
    """
    book = small_book(
        monkeypatch,
        {1: men[0], 2: men[1], 3: woman},
        [
            (1, 3, (1980, 1), (1991, 1), "divorce"),
            (2, 3, (1992, 1), (2005, 1), "divorce"),
        ],
    )

    def given_amount(person, law):
        return pricing.Basis(person.born // 12 + 62, 2000, full[person.id])

    monkeypatch.setattr(pricing, "first_amount", given_amount)
    return book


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
    book, now = two_former_husbands(monkeypatch, men, woman, full), WHOLE[0]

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
    book = two_former_husbands(monkeypatch, men, woman, full)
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
    woman = (1963, 3), "female", None, None, None, 744
    full = {1: 900.0, 2: 500.0, 3: 1006.9}
    book = two_former_husbands(monkeypatch, men, woman, full)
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
    men = [((1963, 3), "male", None, (2025, 6), None, None)] * 2
    woman = (1963, 3), "female", None, None, None, 744
    full = {1: 900.0, 2: 704.9, 3: 1006.9}
    book = two_former_husbands(monkeypatch, men, woman, full)
    span = month(2025, 11), month(2026, 1)

    def reasons():
        priced = pay(book, "today", *span)
        account(priced, book, "today", *span)
        assert {2, 3} >= set(priced.paid["worker_id"])
        return priced.outcomes["reason"].tolist()

    change = pricing.RECORD_WOULD_CHANGE
    assert reasons() == ["", change, change]
    # Without another record that would pay, she stays on his for nothing.
    full[1] = 100.0
    assert reasons() == ["", "", ""]
    # The refusal lasts, also if his record would pay her again.
    monkeypatch.setattr(
        pricing,
        "entitled",
        lambda case, person, place, now: place.worker == 1
        or now != span[0] + 1,
    )
    assert reasons() == ["", change, change]


def test_a_record_that_is_refused_counts_as_one_that_pays(monkeypatch):
    """The payment rules refuse a widow with her own benefit born by 1928."""
    men = [((1960, 1), "male", None, (2024, 1), None, None)] * 2
    woman = (1963, 3), "female", None, None, None, 744
    full = {1: 900.0, 2: 500.0, 3: 1006.9}
    book, now = two_former_husbands(monkeypatch, men, woman, full), SPAN[0]
    laws = families.todays_law(), families.increases()
    case = pricing.case_of(book, *laws, *SPAN)
    place = pricing.Place(2, Role.SURVIVING_DIVORCED_SPOUSE)
    assert not pricing.entitled(case, case.people[3], place, now)
    older = replace(case.people[3], born=month(1928, 1), early=0)
    bases = case.bases | {3: pricing.Basis(1990, 2000, 1006.9)}
    case = replace(case, people=case.people | {3: older}, bases=bases)
    assert pricing.entitled(case, older, place, now)


def test_a_short_marriage_leaves_only_the_care_of_a_child(lives):
    law = families.todays_law()
    people = pricing.people_of(lives, law)
    his, hers, now = people[41], people[42], month(2026, 1)
    link = hers.marriages[0]
    enough = link._replace(start=link.end - 120)
    short = link._replace(start=link.end - 119)
    role = pricing.adult_role
    assert role(hers, his, enough, 9, now) is Role.SURVIVING_DIVORCED_SPOUSE
    assert role(hers, his, short, 9, now) is None
    younger = replace(hers, born=hers.born + 60)
    assert role(younger, his, short, 9, now) is Role.MOTHER_FATHER
    assert role(younger, his, enough, None, now) is None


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
        start = pricing.role_start(role, people[person], 9, month(*when), law)
        assert start == (months, True)


def test_a_divorced_spouse_whose_care_of_a_child_ends(monkeypatch):
    """What her first month had in care stays true, and stops the payment."""
    book = small_book(
        monkeypatch,
        {
            1: ((1955, 1), "male", None, None, None, 744),
            2: ((1956, 1), "female", None, None, None, 744),
            3: ((2010, 6), "male", (2, 1), None, None, None),
        },
        [(1, 2, (1980, 1), (2015, 1), "divorce")],
        {1: (1977, 2016, 1.0, 0.0)},
    )
    span = month(2026, 5), month(2026, 6)
    priced = pay(book, "today", *span)
    reasons = priced.outcomes["reason"].tolist()
    assert reasons == ["", "divorced_spouse_care_history"]
    account(priced, book, "today", *span)


def test_a_record_that_pays_again_after_a_gap(monkeypatch):
    book = small_book(
        monkeypatch,
        {
            1: ((1968, 1), "male", None, (2020, 1), None, None),
            2: ((1970, 1), "female", None, None, None, 804),
            3: ((2008, 1), "male", (2, 1), None, None, None),
        },
        [(1, 2, (1995, 1), (2020, 1), "death")],
        {1: (1990, 2019, 1.0, 0.0)},
    )
    paid = pay(book, first=month(2025, 11), last=month(2030, 2)).paid
    assert paid["role"].tolist() == ["child"] * 2 + ["widow"] * 2
    assert paid["month"].iloc[2] == month(2030, 1)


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
    return pricing.Priced(*kept, priced.calls - lost, 0.0)


@pytest.mark.parametrize(
    ("fault", "message"),
    [
        (zero_rows_gone, "has the rows"),
        (a_dead_worker_for_a_refused_child, "2027-03, group 91 has the rows"),
        (a_payment_before_birth, "2025-01, group 81 has the rows"),
        (a_month_gone, "differ from the book"),
    ],
)
def test_accounts_miss_no_row_and_no_person(lives, whole, fault, message):
    broken = fault(whole["today"])
    with pytest.raises(AssertionError, match=message):
        account(broken, lives, "today", *WHOLE)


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
    assert set(marked["family"]) == {9}
    assert set(marked["year"]) == {2027, 2028, 2029}


def a_refused_year_is_no_zero(lives, whole):
    """Family 9's months are refused from March 2027 through August 2029."""
    table = yearly(lives, whole).loc[9]
    assert set(table[2028]) == {"refused"}
    for year, months in ((2027, 10), (2029, 8)):
        assert table[year].str.endswith(f" ({months})").all()
    june = month(2028, 6), month(2028, 6)
    of_june = {law: cut(whole[law], *june) for law in LAWS}
    table = yearly(lives, of_june, *june)
    assert set(table.index.get_level_values("family")) == set(range(1, 12))
    assert table.loc[9, 2028].tolist() == ["refused", "refused"]


def test_a_refused_year_is_no_zero(lives, whole, monkeypatch):
    a_refused_year_is_no_zero(lives, whole)

    def zero_with_a_star(paid, role):
        dollars = paid.loc[paid["role"] == role, "dollars"].sum()
        return f"{dollars}*" if "refused" in set(paid["role"]) else dollars

    monkeypatch.setattr(program, "cell", zero_with_a_star)
    with pytest.raises(AssertionError, match=r"0\*"):
        a_refused_year_is_no_zero(lives, whole)


def test_a_slow_run_fails(monkeypatch, capsys):
    monkeypatch.setattr(program, "MOST_SECONDS", 0)
    with pytest.raises(SystemExit, match="over 180 seconds"):
        program.main(last=month(2027, 4))
    assert capsys.readouterr().out.startswith("INVENTED DATA - NOT A RESULT")


# The first month ------------------------------------------------------------


def cut(priced, first, last):
    """What a longer run holds for these months."""
    tables = (
        table[table["month"].between(first, last)].reset_index(drop=True)
        for table in priced[:3]
    )
    return pricing.Priced(*tables, Counter(), 0.0)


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

        fault.setattr(pricing, "event_dates", claim_month_in_book)
        with pytest.raises(ValueError, match="people: columns"):
            today_twice(families.invented_lives())
    kept = {}
    monkeypatch.setattr(pricing, "new_guards", lambda: kept)
    with pytest.raises(ValueError, match="guard expects 2027-05"):
        today_twice(lives)


def test_groups_without_a_later_birth(lives, whole):
    checks.older_groups_match(lives, whole["today"], whole["changed"])
    law = replace(
        families.todays_law(), fra_months_by_birth_year=[(1900, 792)]
    )
    with pytest.raises(AssertionError, match="has changed"):
        checks.older_groups_match(lives, pay(lives), pay(lives, law))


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
        ("keep_or_start", lambda before, place: place),
    ],
)
def test_by_hand_catches_wrong_amounts(lives, monkeypatch, name, fault):
    monkeypatch.setattr(pricing, name, fault)
    with pytest.raises(AssertionError, match="by hand"):
        compare({law: pay(lives, law, *WHOLE) for law in LAWS})


def test_readme_counts_the_answers():
    text = README.read_text()
    assert f"- {57 - len(SECOND) - len(REFUSED)} answers matched" in text
    assert f"- {len(SECOND)} matched after a second reading" in text
    assert f"- {len(REFUSED)} can't be compared" in text
    assert "402(w)(3)" in text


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
