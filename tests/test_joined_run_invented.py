"""Tests of the joined run on invented families.

Each check passes on the program and fails on a planted fault: a function or
a value that the test replaces.
"""

import json
import os
import subprocess
import sys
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
from joined_run_invented.book import month  # noqa: E402

import populace_dynamics  # noqa: E402
from populace_dynamics.track_b.gross_benefits import (  # noqa: E402
    FamilyKind,
    Role,
)

PACKAGE = Path(populace_dynamics.__file__).resolve().parent
BY_HAND = SCRIPTS / "joined_run_invented" / "by_hand.csv"
LAWS = {"today": families.todays_law, "changed": families.changed_law}
#: Family 9's months are refused until August 2029.
SPAN = month(2029, 7), month(2029, 10)
FAULT = (AssertionError, ValueError)
REAL = {
    name: getattr(pricing, name)
    for name in ("read_outcome", "price", "pay_by_person", "record_at")
}


@pytest.fixture(scope="module")
def lives():
    return families.invented_lives()


@pytest.fixture(scope="module")
def whole(lives):
    return program.three_runs(lives)


def pay(lives, law="today", first=SPAN[0], last=SPAN[1], rises=None):
    law = LAWS[law]() if isinstance(law, str) else law
    rises = rises or families.increases()
    when = dates.event_dates(lives, law)
    return pricing.price(lives, when, law, rises, first, last)


def small_book(monkeypatch, people, marriages=(), careers=None):
    """A book of a few people; nobody without a career here is insured."""
    monkeypatch.setattr(families, "_PEOPLE", people)
    monkeypatch.setattr(families, "_MARRIAGES", list(marriages))
    no_pay = dict.fromkeys(people, (1951, 1950, 0.0, 0.0))
    monkeypatch.setattr(families, "_PAY", no_pay | (careers or {}))
    return families.invented_lives()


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
    span = month(2031, 6), month(2031, 8)
    paid = pay(lives, first=span[0], last=span[1]).paid
    assert "widow" in set(paid.loc[paid["group"] == 111, "role"])
    monkeypatch.setattr(
        pricing,
        "widow_reduction_months",
        lambda age, period: period - (age - 720),
    )
    with pytest.raises(ValueError, match="must be nonnegative"):
        pay(lives, first=span[0], last=span[1])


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
    people = pricing.people_of(lives, dates.event_dates(lives, law))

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
    when = dates.event_dates(lives, law)
    early = pricing.people_of(lives, when)[72]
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
    people = pricing.people_of(book, dates.event_dates(book, law))
    return pricing.first_amount(people[1], law).aime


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
def test_roles(lives, person, when, expected):
    law = families.todays_law()
    people = pricing.people_of(lives, dates.event_dates(lives, law))
    bases = {w: pricing.first_amount(p, law) for w, p in people.items()}
    bases = {w: basis for w, basis in bases.items() if basis}
    roles = pricing.roles_at(people, bases, month(*when))
    found = [(w, *role) for (w, p), role in roles.items() if p == person]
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


def test_a_short_marriage_leaves_only_the_care_of_a_child(lives):
    law = families.todays_law()
    people = pricing.people_of(lives, dates.event_dates(lives, law))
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
        people = pricing.people_of(lives, dates.event_dates(lives, law))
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
    priced = pay(book, first=month(2026, 5), last=month(2026, 6))
    reasons = priced.outcomes["reason"].tolist()
    assert reasons == ["", "divorced_spouse_care_history"]
    checks.refused_months_have_rows(priced)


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


def test_rows_add_up(lives, whole, monkeypatch):
    for priced in (*whole.values(), pay(lives)):
        assert priced.calls["paid"] and priced.calls["refused"]
        checks.rows_add_up(priced)
        checks.refused_months_have_rows(priced)
    for fault, check, message in (
        (own_twice, checks.rows_add_up, "don't add up"),
        (refusal_as_zero, checks.rows_add_up, "months got lost"),
        (refused_rows_dropped, checks.refused_months_have_rows, "all its row"),
    ):
        monkeypatch.setattr(pricing, "read_outcome", fault)
        with pytest.raises(AssertionError, match=message):
            check(pay(lives))


def test_yearly_table_holds_every_dollar(whole):
    table = program.yearly_dollars(whole).set_index(["family", "law", "role"])
    cells = table.stack()
    dollars = cells.str.rstrip("*").astype(int).sum()
    assert dollars == sum(whole[law].paid["dollars"].sum() for law in LAWS)
    starred = cells[cells.str.endswith("*")].reset_index()
    assert set(starred["family"]) == {9}
    assert set(starred["year"]) == {2027, 2028, 2029}


def test_a_slow_run_fails(monkeypatch, capsys):
    monkeypatch.setattr(program, "MOST_SECONDS", 0)
    with pytest.raises(SystemExit, match="over 180 seconds"):
        program.main(last=month(2027, 4))
    assert capsys.readouterr().out.startswith("INVENTED DATA - NOT A RESULT")


# The two laws ---------------------------------------------------------------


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

        fault.setattr(program, "event_dates", claim_month_in_book)
        with pytest.raises(ValueError, match="people: columns"):
            today_twice(families.invented_lives())
    kept = {}
    monkeypatch.setattr(pricing, "new_guards", lambda: kept)
    with pytest.raises(ValueError, match="guard expects 2029-11"):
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
    span = {"first": month(2033, 11), "last": month(2034, 2)}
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
    women_trade_places(lives)
    monkeypatch.setattr(
        pricing,
        "marriages_to_try",
        lambda person, now: [m for m in person.marriages if m.in_force(now)],
    )
    with pytest.raises(AssertionError, match="nothing on his record"):
        women_trade_places(lives)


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
    law = families.todays_law()
    lives = families.invented_lives(2054)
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
        gone = careers["person_id"].eq(62) & careers["year"].eq(2054)
        found["lives"] = replace(lives, careers=careers[~gone])
    elif name == "wage index":
        found["law"] = replace(
            law, nawi={y: v for y, v in law.nawi.items() if y < 2044}
        )
    else:
        found["increases"] = families.increases(2053)
    return found


def stops_and_names(name):
    given_ = shortened(name)
    when = dates.event_dates(given_["lives"], given_["law"])
    try:
        pricing.price(dates=when, first=LATE - 1, last=LATE, **given_)
    except ValueError as error:
        assert str(error).startswith(f"{name}: "), str(error)
    else:
        raise AssertionError(f"{name} is too short, and nothing stopped")


def extending(name):
    """A ``price`` that carries the last value of one input on."""

    def fault(lives, dates, law, increases, first, last):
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
        return REAL["price"](lives, dates, law, increases, first, last)

    return fault


def test_a_later_last_month():
    found = long_inputs()
    when = dates.event_dates(found["lives"], found["law"])
    priced = pricing.price(dates=when, first=LATE - 1, last=LATE, **found)
    checks.rows_add_up(priced)
    assert priced.paid["month"].max() == LATE and priced.calls["paid"]


@pytest.mark.parametrize(
    "name", ["known_through", "careers", "wage index", "increases"]
)
def test_a_short_input_stops_the_run(name, monkeypatch):
    stops_and_names(name)
    monkeypatch.setattr(pricing, "price", extending(name))
    with pytest.raises(AssertionError, match="nothing stopped"):
        stops_and_names(name)


# Amounts by hand ------------------------------------------------------------


def program_answers(priced):
    """Dollars by question; missing where the month was refused."""
    asked = families.questions().set_index("question")
    found = {}
    for number, row in asked.iterrows():
        paid = priced[row["law"]].paid
        hers = paid[
            (paid["month"] == row["month"])
            & (paid["person_id"] == row["person_id"])
        ]
        found[number] = hers["dollars"].sum(skipna=False) if len(hers) else 0
    return pd.Series(found, dtype="Int64")


def differences(answers, given_):
    """Compares every question that the payment rules answered."""
    assert set(given_.index) == set(answers.index), "not the same questions"
    kept = answers.dropna()
    return [
        f"question {n}: {given_[n]} by hand, {kept[n]} here"
        for n in kept.index
        if given_[n] != kept[n]
    ]


def by_hand():
    return pd.read_csv(BY_HAND).set_index("question")["dollars"]


def test_by_hand(whole):
    answers = program_answers(whole)
    refused = answers.index[answers.isna()].tolist()
    print(f"{len(refused)} questions not compared, months refused: {refused}")
    assert BY_HAND.exists(), (
        "by_hand.csv is not in the program's folder yet, so no amount has"
        " been compared with one worked out from the statute"
    )
    wrong = differences(answers, by_hand())
    assert not wrong, "\n".join(wrong)


def test_by_hand_catches_wrong_amounts(lives, whole, monkeypatch):
    """Until there is a by_hand.csv, the program's own answers stand in."""
    answers = program_answers(whole)
    expected = by_hand() if BY_HAND.exists() else answers.fillna(-1)

    def rerun(rises=None):
        span = {"first": program.FIRST, "last": program.LAST}
        return {law: pay(lives, law, rises=rises, **span) for law in LAWS}

    small = dict.fromkeys(families.increases(), 0.02)
    assert differences(program_answers(rerun(small)), expected)
    monkeypatch.setattr(
        pricing, "keep_or_start", lambda before, key, start: start
    )
    assert differences(program_answers(rerun()), expected)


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
