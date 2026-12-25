"""Who is paid on whose record in December 2024. Everybody is invented."""

from __future__ import annotations

import random
import sys
from dataclasses import replace
from datetime import date
from fractions import Fraction
from pathlib import Path

import pandas as pd
import pytest

from populace_dynamics.joined.opening_places import (
    CARER_GOES_ON_IF_OLD_ENOUGH,
    FILE_DOLLARS_GO_ON,
    NO_EARLIER_MONTH_UNDER_THE_MAXIMUM,
    NOTHING_BEYOND_THE_FILE,
    OWN_BENEFIT_CAME_FIRST,
    TOLERANCE,
    Member,
    amounts_on,
    last_month_of,
    opening_places,
    record_state_in,
    spouse_months,
)
from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    cohort_year,
    first_full_month,
    month_index,
    month_reached,
)
from populace_dynamics.joined.yearly_table import (
    ROSTER,
    TABLES,
    check_rows,
)
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.track_b.gross_benefits import (
    FamilyKind,
    RecordCondition,
    Role,
    increase_by_colas,
)

TWO = dict.fromkeys(range(1983, 2027), 2)
FILE_MONTH = month_index(2024, 11)
FIRST = {
    "person_id": "int64",
    "family_role": "object",
    "care_child_person_id": "Int64",
    "spouse_person_id": "Int64",
    "monthly_retirement": "float64",
    "monthly_disability": "float64",
    "monthly_survivors": "float64",
    "monthly_dependents": "float64",
}
COLUMNS = {
    name: kind
    for group in ("core", "marriage", "parents", "disability", "claims")
    for name, kind in ROSTER[group].items()
}


def todays_law() -> SSAParameters:
    """Invented wages with the full retirement ages of 42 U.S.C. 416(l)."""
    full_age = {1900: 780, 1938: 782, 1939: 784, 1940: 786, 1941: 788}
    full_age |= {1942: 790, 1943: 792, 1955: 794, 1956: 796, 1957: 798}
    full_age |= {1958: 800, 1959: 802, 1960: 804}
    credit = {1900: 0.01, 1917: 0.03, 1925: 0.035, 1927: 0.04, 1929: 0.045}
    credit |= {1931: 0.05, 1933: 0.055, 1935: 0.06, 1937: 0.065}
    credit |= {1939: 0.07, 1941: 0.075, 1943: 0.08}
    return SSAParameters(
        nawi={y: 2800 * 1.04 ** (y - 1951) for y in range(1951, 2061)},
        wage_base={1951: 1e9},
        pia_factors=(0.9, 0.32, 0.15),
        fra_months_by_birth_year=list(full_age.items()),
        early_monthly_rates=(5 / 900, 5 / 1200),
        early_first_bracket_months=36,
        delayed_credit_by_birth_year=list(credit.items()),
        pe_us_revision="INVENTED DATA - NOT A COMPARISON",
    )


LAW = todays_law()


# Made-up people. Everybody was born on 2 July.


def typed(rows, columns):
    kinds = {
        name: "object" if kind.startswith("text") else kind
        for name, kind in columns.items()
    }
    return pd.DataFrame(rows, columns=list(kinds)).astype(kinds)


def eligibility_dimes(full, year):
    """The largest amount that the increases to 2023 leave at ``full``."""
    raises = [2] * (2024 - year)
    low, high = 0, int(10 * full) + 1
    while high - low > 1:
        middle = (low + high) // 2
        if increase_by_colas(Fraction(middle, 10), raises) > full:
            high = middle
        else:
            low = middle
    return low


def retired(born, full, early=0, dimes=None):
    """A retirement record for somebody with this full benefit in 2024."""
    birth = date(born, 7, 2)
    first = month_reached(birth, LAW.fra_months(born)) - early
    return {
        "basis": "file",
        "kind": "retirement",
        "eligibility_year": born + 62,
        "eligibility_dimes": dimes or eligibility_dimes(full, born + 62),
        "aime": pd.NA,
        "first_month": first,
        "reduction_months": early,
        "credit_months": 0,
        "first_disability_month": pd.NA,
        "insured": "fully",
    }


def disabled(full, award=(2020, 9), aime=2991, dimes=None):
    year = (month_index(*award) - 5) // 12
    return {
        "basis": "file",
        "kind": "disability",
        "eligibility_year": year,
        "eligibility_dimes": dimes or eligibility_dimes(full, year),
        "aime": aime,
        "first_month": month_index(*award),
        "reduction_months": 0,
        "credit_months": 0,
        "first_disability_month": month_index(*award),
        "insured": "fully",
    }


class People:
    """A few people, and the four tables that they make."""

    def __init__(self):
        self.rows, self.firsts, self.weddings, self.workers = [], [], [], []

    def add(self, number, born, **more):
        record = more.pop("record", None)
        if record is not None:
            self.workers.append({"worker_id": number, **record})
        is_disabled = record is not None and record["kind"] == "disability"
        spouse, birth = more.pop("spouse", None), date(born, 7, 2)
        birth = more.pop("birth", birth)
        status = more.pop("status", None)
        if status is None:
            status = "never_married" if spouse is None else "married"
        self.firsts.append(
            {
                "person_id": number,
                "family_role": more.pop("role", "none"),
                "care_child_person_id": more.pop("care", None),
                "spouse_person_id": spouse,
                "monthly_retirement": more.pop("retirement", 0.0),
                "monthly_disability": more.pop("disability", 0.0),
                "monthly_survivors": more.pop("survivors", 0.0),
                "monthly_dependents": more.pop("dependents", 0.0),
            }
        )
        claimed = more.pop("claimed", record is not None and not is_disabled)
        parents = (*more.pop("parents", ()), None, None)
        months = LAW.fra_months(cohort_year(birth)) if claimed else None
        if claimed and record is not None:
            months -= record["reduction_months"]
        plan = "file" if claimed else None
        self.rows.append(
            {
                **{"person_id": number, "year": 2024, "age": 2024 - born},
                **{"birth_year": birth.year, "birth_month": birth.month},
                **{"birth_day": birth.day, "birth_date_drawn": True},
                **{"sex": "female", "weight": more.pop("weight", 1.5)},
                **{"household_id": 1, "entry_kind": "incumbent"},
                **{"marital_status": status, "spouse_person_id": spouse},
                **{"no_link_reason": more.pop("why", None)},
                **{"parent_person_id": parents[0]},
                **{"second_parent_person_id": parents[1]},
                **{"di_entitled": is_disabled, "di_converted": False},
                **{"di_event": "opening", "claim_plan": plan},
                **{"claim_age_months": months, "claimed": claimed},
                **{
                    "claim_year": (
                        month_reached(birth, months) // 12 if claimed else None
                    )
                },
            }
        )
        if spouse is not None and spouse < number:
            self.wed(spouse, number)
        assert not more, more
        return self

    def wed(self, one, other, start=(2000, 1), end=None, ended=""):
        for person, spouse in ((one, other), (other, one)):
            self.weddings.append(
                {
                    "person_id": person,
                    "spouse_person_id": spouse,
                    "start_month": month_index(*start),
                    "end_month": None if end is None else month_index(*end),
                    "ended": ended,
                    "known": True,
                }
            )
        return self

    @property
    def tables(self):
        return (
            typed(self.firsts, FIRST),
            typed(self.rows, COLUMNS),
            typed(self.weddings, TABLES["marriages"]),
            typed(self.workers, TABLES["records"]),
        )

    def open(self, tolerance=1, **more):
        named = {"law": LAW, "increases": TWO, "tolerance": tolerance}
        return opening_places(*self.tables, **(named | more))


def cells(table, *names):
    """The rows as tuples, with None for what's missing."""
    return [
        tuple(None if pd.isna(cell) else cell for cell in row)
        for row in table[list(names)].itertuples(index=False, name=None)
    ]


def placed(found):
    return cells(
        found.places,
        "worker_id",
        "person_id",
        "role",
        "reduction_months",
        "first_month",
        "care_child_person_id",
        "own_benefit_first",
    )


def by_themselves(found):
    return cells(
        found.file_amounts, "person_id", "role", "worker_id", "reason"
    )


def closed(found):
    return cells(found.closed_rights, "worker_id", "person_id", "relation")


def count(found, what):
    rows = found.counts.set_index("what").loc[what]
    return rows["people"], rows["weight"], rows["weighted_dollars"]


def refused(code, function, *arguments, **named):
    with pytest.raises(JoinedRunError) as caught:
        function(*arguments, **named)
    assert caught.value.code == code
    return caught.value.detail


def state(record, born):
    return record_state_in(
        {"worker_id": 1, **record},
        FILE_MONTH,
        birth_date=date(born, 7, 2),
        law=LAW,
        increases=TWO,
    )


def amounts(record, born, *members, own=None):
    """What the members get; ``own`` is person 2's record and birth year."""
    states = {1: state(record, born)}
    if own is not None:
        states[2] = state(*own)
    got = amounts_on(1, members, states, month=FILE_MONTH, law=LAW)
    return got if isinstance(got, str) else [float(x) for x in got.values()]


# The smaller functions

BERT = retired(1949, 2000, early=36, dimes=15466)
FRANK = disabled(1600, dimes=14784)


def test_the_state_of_a_record():
    bert = state(BERT, 1949)
    assert bert.pia == 2000 and bert.worker_birth_year == 1949
    assert bert.worker.reduction_months == 36
    frank = state(FRANK, 1975)
    assert (frank.kind, frank.worker) == (FamilyKind.DISABILITY, None)
    assert frank.pia == 1600
    assert float(frank.family_maximum) == 2400.2
    december = record_state_in(
        BERT,
        FILE_MONTH + 1,
        birth_date=date(1949, 7, 2),
        law=LAW,
        increases=TWO,
    )
    assert december.pia == 2040


def test_the_cohort_of_a_birth_on_new_years_day():
    record = retired(1949, 2000)
    found = record_state_in(
        record,
        FILE_MONTH,
        birth_date=date(1950, 1, 1),
        law=LAW,
        increases=TWO,
    )
    assert found.worker_birth_year == 1949


def test_the_record_of_a_dead_worker_is_refused():
    record = {**BERT, "kind": "survivor"}
    refused("RECORD_OF_THE_DEAD", state, record, 1949)


def test_what_members_get():
    def wife(born, months):
        return Member(2, Role.SPOUSE, born, months)

    assert amounts(BERT, 1949, wife(1951, 48)) == [700.0]
    assert amounts(BERT, 1949, wife(1951, 47)) == [704.1]
    husband, own = retired(1948, 2000), (retired(1952, 700, early=48), 1952)
    for months, dollars in ((48, 210.0), (36, 225.0), (0, 300.0)):
        got = amounts(husband, 1948, wife(1952, months), own=own)
        assert got == [dollars]
    husband = retired(1948, 1000)
    for months, dollars in ((35, 378.4), (36, 375.0), (37, 372.9)):
        assert amounts(husband, 1948, wife(1952, months)) == [dollars]
    carer = Member(2, Role.SPOUSE_CHILD_IN_CARE, 1977)
    child = Member(3, Role.CHILD, 2012)
    assert amounts(FRANK, 1975, carer, child) == [400.1, 400.1]
    assert amounts(FRANK, 1975, child) == [800.0]
    assert amounts(retired(1950, 1300), 1950, child) == [649.9]


def test_the_disabled_wife_with_a_child_in_care():
    own = (disabled(700, aime=1000), 1970)
    carer = Member(2, Role.SPOUSE_CHILD_IN_CARE, 1970)
    assert amounts(retired(1950, 2000), 1950, carer, own=own) == [300.0]


def test_the_rules_own_reason():
    """The rules' own word for a record that they can't work out."""
    husband = replace(
        state(retired(1948, 2000), 1948),
        conditions=frozenset({RecordCondition.ADMINISTRATIVE_FINALITY}),
    )
    wife = Member(2, Role.SPOUSE, 1952, 0)
    got = amounts_on(1, [wife], {1: husband}, month=FILE_MONTH, law=LAW)
    assert got == "administrative_finality"


@pytest.mark.parametrize(
    ("birth", "first", "low", "high"),
    [
        # Full age in July 2017; 62 from July 2013 on.
        (date(1951, 7, 2), month_index(2012, 7), 0, 48),
        (date(1951, 7, 2), month_index(2015, 7), 0, 24),
        (date(1951, 7, 2), month_index(2020, 7), 0, 0),
        # On the 3rd, 62 isn't there throughout July.
        (date(1951, 7, 3), month_index(2012, 7), 0, 47),
        # On the 1st, full age and 62 come in June and July.
        (date(1951, 7, 1), month_index(2012, 7), 0, 47),
        # 67 in July 2029, 56 months after November 2024.
        (date(1962, 7, 2), month_index(2012, 7), 56, 60),
    ],
)
def test_the_months_to_try(birth, first, low, high):
    got = spouse_months(birth, first, law=LAW, through=FILE_MONTH)
    assert (min(got), max(got), got.step) == (low, high, 1)


def test_no_months_to_try():
    for birth, first in (
        (date(1963, 7, 2), month_index(2012, 7)),
        (date(1962, 7, 2), month_index(2024, 12)),
    ):
        got = spouse_months(birth, first, law=LAW, through=FILE_MONTH)
        assert len(got) == 0


@pytest.mark.parametrize(
    ("role", "person", "child", "survivors", "last"),
    [
        ("child", date(2007, 7, 2), None, True, (2025, 6)),
        ("child", date(2007, 7, 1), None, True, (2025, 5)),
        ("carer", date(1980, 7, 2), date(2016, 7, 2), True, (2032, 6)),
        ("adult", date(1980, 7, 2), None, True, None),
        ("adult_child", date(1990, 7, 2), None, False, None),
        # The child is 16 in July 2032. 60 by then, and a month too young.
        ("carer", date(1972, 7, 31), date(2016, 7, 2), True, None),
        ("carer", date(1972, 8, 2), date(2016, 7, 2), True, (2032, 6)),
        # 62 throughout July 2032, and not on its first day.
        ("carer", date(1970, 7, 2), date(2016, 7, 2), False, None),
        ("carer", date(1970, 7, 3), date(2016, 7, 2), False, (2032, 6)),
    ],
)
def test_the_last_month(role, person, child, survivors, last):
    got = last_month_of(role, person, child, survivors)
    assert got == (None if last is None else month_index(*last))


# One record at a time


def couple(husband, born, wife, dollars, **more):
    people = People().add(1, born, record=husband, spouse=2)
    return people.add(
        2, wife, spouse=1, role="adult", dependents=dollars, **more
    )


def test_ada_on_berts_record():
    found = couple(BERT, 1949, 1951, 700.0).open(tolerance=0)
    first = month_index(2013, 7)
    assert placed(found) == [(1, 2, "spouse", 48, first, None, None)]
    assert found.file_amounts.empty and found.closed_rights.empty


def test_ada_with_an_amount_that_does_not_fit():
    found = couple(BERT, 1949, 1951, 640.0).open(tolerance=59)
    assert found.places.empty
    assert by_themselves(found) == [(2, "adult", 1, "amount_does_not_fit")]
    assert found.file_amounts["dollars"].tolist() == [640.0]
    assert found.closed_rights.empty
    assert len(couple(BERT, 1949, 1951, 640.0).open(tolerance=60).places) == 1


def test_a_wife_with_a_record_of_her_own():
    own = retired(1952, 700, early=48)
    found = couple(retired(1948, 2000), 1948, 1952, 210.0, record=own).open(0)
    first = month_index(2014, 7)
    assert placed(found) == [(1, 2, "spouse", 48, first, None, True)]
    assert count(found, OWN_BENEFIT_CAME_FIRST) == (1, 1.5, 315.0)
    # He has claimed, so a right on her record is closed.
    assert closed(found) == [(2, 1, "spouse")]


def test_a_wife_can_not_start_before_her_husband():
    """Born in 1950 and on time, he starts in 2016: 24 months at most."""
    own = retired(1952, 700, early=48)
    found = couple(retired(1950, 2000), 1950, 1952, 210.0, record=own).open(1)
    assert by_themselves(found) == [(2, "adult", 1, "amount_does_not_fit")]
    found = couple(retired(1950, 1000), 1950, 1952, 375.0).open(1)
    assert by_themselves(found) == [(2, "adult", 1, "amount_does_not_fit")]


@pytest.mark.parametrize(
    ("his_first", "first"),
    # Born in July 1945, she reached 66, her full retirement age, in July 2011.
    [((2015, 3), (2015, 3)), ((2009, 3), (2011, 7)), ((2011, 8), (2011, 8))],
)
def test_nobody_is_a_spouse_before_the_worker_is_paid(his_first, first):
    """The later of her full retirement age and his first month."""
    husband = {**retired(1943, 2000), "first_month": month_index(*his_first)}
    found = couple(husband, 1943, 1945, 1000.0).open(tolerance=0)
    first = month_index(*first)
    assert placed(found) == [(1, 2, "spouse", 0, first, None, None)]


def test_of_two_equal_numbers_of_months_the_smaller_counts():
    """Half of 10 dollars less 1 or 2 parts in 144 is 4.90 in dimes."""
    found = couple(retired(1948, 10), 1948, 1952, 4.9).open(tolerance=0)
    assert placed(found)[0][3] == 1


@pytest.mark.parametrize("kind", ["retirement", "disability"])
def test_a_wife_whose_own_benefit_has_no_record(kind):
    """What she gets on his record depends on her own full benefit."""
    husband = retired(1948, 300)
    people = couple(husband, 1948, 1945, 150.0, **{kind: 700.0})
    found = people.open(tolerance=0)
    assert found.places.empty
    assert by_themselves(found) == [(2, "adult", 1, "OWN_RECORD_MISSING")]
    assert found.file_amounts["dollars"].tolist() == [150.0]
    # Half of 300 is what she gets if she has no benefit of her own.
    assert len(couple(husband, 1948, 1945, 150.0).open(0).places) == 1


def test_a_carer_whose_own_benefit_has_no_record():
    """The child's share hangs on hers, so its dollars go on too."""
    people = franks()
    people.firsts[1]["monthly_disability"] = 50.0
    reason = "OWN_RECORD_MISSING"
    assert by_themselves(people.open(tolerance=10_000)) == [
        (2, "carer", 1, reason),
        (3, "child", 1, reason),
    ]


def test_the_worker_needs_no_record_beyond_the_one_there():
    """His own dollars have a record, and so have hers."""
    own = retired(1952, 700, early=48)
    people = couple(
        *(retired(1948, 2000), 1948, 1952, 210.0),
        record=own,
        retirement=490.0,
    )
    people.firsts[0]["monthly_retirement"] = 2000.0
    assert len(people.open(tolerance=0).places) == 1


def test_a_wife_of_375_dollars():
    found = couple(retired(1948, 1000), 1948, 1952, 375.0).open(0)
    first = month_index(2015, 7)
    assert placed(found) == [(1, 2, "spouse", 36, first, None, None)]


def test_a_disabled_wife_with_a_child_in_care():
    people = People().add(1, 1950, record=retired(1950, 2000), spouse=2)
    own = disabled(700, aime=1000)
    people.add(
        2, 1970, record=own, spouse=1, role="carer", care=3, dependents=300.0
    ).add(3, 2012, parents=(1, 2))
    found = people.open(0)
    role = "spouse_child_in_care"
    assert placed(found) == [(1, 2, role, 0, None, 3, True)]
    # The child has a right on both, and he has claimed.
    assert closed(found) == [
        (1, 3, "child"),
        (2, 1, "spouse"),
        (2, 3, "child"),
    ]


def franks(wife=400.0, child=400.0):
    people = People().add(1, 1975, record=FRANK, spouse=2)
    cells = {"role": "carer", "care": 3} if wife else {}
    people.add(2, 1977, spouse=1, dependents=wife, **cells)
    role = "child" if child else "none"
    return people.add(
        3, 2012, parents=(1, 2), role=role, dependents=child, weight=2.0
    )


def test_franks_family_shares_the_maximum():
    found = franks().open(tolerance=1)
    assert placed(found) == [
        (1, 2, "spouse_child_in_care", 0, None, 3, None),
        (1, 3, "child", 0, None, None, None),
    ]
    assert count(found, "place: child") == (1, 2.0, 800.0)
    assert found.closed_rights.empty


def test_one_misfit_spoils_the_family():
    found = franks().open(tolerance=0.05)
    reason = "amount_does_not_fit"
    assert found.places.empty
    assert by_themselves(found) == [
        (2, "carer", 1, reason),
        (3, "child", 1, reason),
    ]
    last = found.file_amounts["last_month"].tolist()
    assert last == [month_index(2028, 6), month_index(2030, 6)]
    # 0.10 is the gap, exactly.
    assert len(franks().open(tolerance=0.1).places) == 2


def test_franks_child_alone():
    found = franks(wife=0.0).open()
    assert by_themselves(found) == [(3, "child", 1, "amount_does_not_fit")]
    # The wife would be paid for the child in care.
    assert closed(found) == [(1, 2, "spouse")]


def test_a_child_with_too_little():
    people = People().add(1, 1950, record=retired(1950, 1300))
    people.add(2, 2012, parents=(1,), role="child", dependents=400.0)
    found = people.open()
    assert by_themselves(found) == [(2, "child", 1, "amount_does_not_fit")]


def test_a_wife_too_young_for_any_months():
    found = couple(BERT, 1949, 1964, 700.0).open(tolerance=10_000)
    assert by_themselves(found) == [(2, "adult", 1, "amount_does_not_fit")]


def test_a_refusal_of_the_payment_rules_is_the_reason():
    old = {**retired(1950, 2000), "eligibility_year": 1982}
    found = couple(old, 1950, 1951, 700.0).open()
    why = "eligibility_before_1983"
    assert by_themselves(found) == [(2, "adult", 1, why)]
    # Also if it is the own record that the rules refuse.
    own = {**retired(1952, 700), "eligibility_year": 1982}
    people = couple(retired(1948, 2000), 1948, 1952, 210.0, record=own)
    assert by_themselves(people.open()) == [(2, "adult", 1, why)]


def test_a_child_with_two_possible_records():
    people = People().add(1, 1960, record=retired(1960, 1000, early=60))
    people.add(2, 1961, record=retired(1961, 1000, early=60))
    people.add(3, 2012, parents=(1, 2), role="child", dependents=500.0)
    found = people.open()
    assert by_themselves(found) == [(3, "child", None, "two_possible_records")]
    # On neither record is there a place or an amount, so both stay closed.
    assert closed(found) == [(1, 3, "child"), (2, 3, "child")]


def test_a_widow_beside_somebody_elses_record():
    """Lena: nobody knows her late husband, so no record is hers."""
    people = People().add(1, 1950, record=retired(1950, 1600))
    people.add(2, 1969, status="widowed", role="adult", survivors=800.0)
    found = people.open(tolerance=10_000)
    assert by_themselves(found) == [(2, "adult", None, "record_unknown")]
    assert found.places.empty and found.closed_rights.empty


def test_children_of_18_and_over():
    """18 in November 2024, in December, and long ago."""
    people = People().add(1, 1950, record=retired(1950, 1300))
    for number, birth, role in (
        (2, date(2006, 12, 1), "child"),
        (3, date(2006, 12, 2), "child"),
        (4, date(1990, 7, 2), "adult_child"),
    ):
        people.add(
            *(number, birth.year),
            birth=birth,
            parents=(1,),
            role=role,
            dependents=400.0,
        )
    found = people.open()
    assert by_themselves(found) == [
        (2, "adult_child", None, "role_not_built"),
        (3, "child", 1, "amount_does_not_fit"),
        (4, "adult_child", None, "role_not_built"),
    ]
    last = [None, FILE_MONTH, None]
    assert cells(found.file_amounts, "last_month") == [(x,) for x in last]
    assert found.closed_rights.empty


# Closed rights


def test_former_spouses():
    worker = {"record": retired(1950, 1300), "status": "divorced"}
    single = {"status": "divorced", "claimed": True}
    people = People().add(1, 1950, **worker)
    people.add(2, 1951, **single).wed(1, 2, (1990, 1), (2000, 1), "divorce")
    people.add(3, 1951, **single).wed(1, 3, (1980, 1), (1989, 12), "divorce")
    people.add(4, 1951, status="divorced")
    people.wed(1, 4, (1970, 1), (1980, 1), "divorce")
    people.add(5, 1951, claimed=True, status="married", why="abroad")
    people.wed(1, 5, (1960, 1), (1970, 1), "divorce")
    # Married twice to the same worker, each time for ten years.
    people.add(6, 1951, **single)
    people.wed(1, 6, (1940, 1), (1950, 1), "divorce")
    people.wed(1, 6, (1950, 2), (1960, 2), "divorce")
    found = people.open()
    assert closed(found) == [(1, 2, "former_spouse"), (1, 6, "former_spouse")]
    assert count(found, NOTHING_BEYOND_THE_FILE)[:2] == (2, 3.0)


def test_closed_children():
    """A child of 17 is one, one of 18 and a married one aren't."""
    people = People().add(1, 1950, record=retired(1950, 1300))
    people.add(2, 2007, parents=(1,))
    people.add(3, 2006, parents=(1,))
    people.add(4, 2007, parents=(1,), status="married", why="abroad")
    people.add(5, 2006, parents=(1,), birth=date(2006, 12, 2))
    people.add(6, 2007, parents=(1,), birth=date(2007, 1, 2))
    assert closed(people.open()) == [(1, 2, "child"), (1, 6, "child")]


def test_a_wife_with_a_child_under_16_of_both():
    def family(child, parents):
        people = People().add(1, 1950, record=retired(1950, 1300), spouse=2)
        people.add(2, 1970, spouse=1).add(3, child, parents=parents)
        return [row for row in closed(people.open()) if row[2] == "spouse"]

    assert family(2010, (1, 2)) == family(2010, (2, 1)) == [(1, 2, "spouse")]
    assert family(2008, (1, 2)) == family(2010, (1,)) == []


def test_a_disabled_wife_has_no_closed_right():
    people = People().add(1, 1950, record=retired(1950, 1300), spouse=2)
    people.add(2, 1970, spouse=1, record=disabled(700, aime=1000))
    people.add(3, 2012, parents=(1, 2))
    # He has claimed and isn't disabled, so he has one on her record.
    assert closed(people.open()) == [
        (1, 3, "child"),
        (2, 1, "spouse"),
        (2, 3, "child"),
    ]


# The worked example of the projection from 2024

COUPLES = "Ada-Bert Carl-Cora Dora-Dirk Frank-Fay Hugo-Hilda Edna-Edgar"
PARENTS = {
    "Finn": "Frank Fay",
    "Gwen": "Gail",
    "Gus": "Gail",
    "Gabe": "Gail",
    "Leo": "Lena",
}
RECORDS = {
    "Bert": BERT,
    "Carl": disabled(1500),
    "Dora": disabled(900, aime=1200),
    "Dirk": retired(1950, 1300),
    "Frank": FRANK,
    "Hugo": retired(1934, 2000),
    "Ivo": retired(1946, 1500),
    "Jo": retired(1945, 1000, early=18),
    "Edna": retired(1962, 1571.4, early=60),
    "Edgar": retired(1950, 1300),
    "Walt": retired(1950, 1500),
}


def worked_people():
    families = pytest.importorskip("populace_dynamics.from_2024.families")
    first, number = families.worked_example(), families.NUMBERS
    name_of = {i: name for name, i in number.items()}
    people = People()
    for row in first.itertuples(index=False):
        name = name_of[row.person_id]
        people.add(
            *(row.person_id, row.birth_year),
            record=RECORDS.get(name),
            spouse=(
                None
                if pd.isna(row.spouse_person_id)
                else int(row.spouse_person_id)
            ),
            status=row.marital_status,
            why=(None if pd.isna(row.no_link_reason) else row.no_link_reason),
            parents=[number[n] for n in PARENTS.get(name, "").split()],
        )
    return first, people, name_of


def test_the_worked_example():
    first, people, name_of = worked_people()
    tables = (first, *people.tables[1:])
    found = opening_places(*tables, law=LAW, increases=TWO, tolerance=1)

    def named(table, *names):
        return [
            tuple(name_of.get(cell, cell) for cell in row)
            for row in cells(table, *names)
        ]

    names = ("worker_id", "person_id", "role")
    assert set(named(found.places, *names)) == {
        ("Bert", "Ada", "spouse"),
        ("Frank", "Fay", "spouse_child_in_care"),
        ("Frank", "Finn", "child"),
    }
    months = dict(cells(found.places, "person_id", "reduction_months"))
    assert sorted(months.values()) == [0, 0, 48]
    june = {year: month_index(year, 6) for year in (2025, 2032, 2034)}
    unknown = [
        ("Gail", "carer", 900.0, june[2032]),
        ("Gwen", "child", 900.0, june[2034]),
        ("Gus", "child", 900.0, june[2032]),
        ("Gabe", "child", 900.0, june[2025]),
        ("Ines", "adult", 650.0, None),
        ("Jo", "adult", 400.0, None),
        ("Lena", "adult", 800.0, None),
    ]
    got = cells(
        found.file_amounts, "person_id", "role", "dollars", "last_month"
    )
    assert [(name_of[i], *rest) for i, *rest in got] == unknown
    assert set(found.file_amounts["reason"]) == {"record_unknown"}
    assert found.file_amounts["worker_id"].isna().all()
    names = ("worker_id", "person_id", "relation")
    assert set(named(found.closed_rights, *names)) == {
        ("Dora", "Dirk", "spouse"),
        ("Edna", "Edgar", "spouse"),
        ("Edgar", "Edna", "spouse"),
    }


# What stops the run


def test_refusals():
    def refuse(code, people, **more):
        return refused(code, people.open, **more)

    for bad in (-1, None, True, float("nan"), float("inf"), "1", pd.NA):
        refuse("BAD_TOLERANCE", franks(), tolerance=bad)
    refuse("INCREASE_MISSING", franks(), increases={2020: 2})
    for role in ("none", None, pd.NA, "uncle"):
        people = franks()
        people.firsts[2]["family_role"] = role
        assert refuse("ROLE_MISSING", people) == "ROLE_MISSING: 1 people"
    for care in (None, 99):
        people = franks()
        people.firsts[1]["care_child_person_id"] = care
        refuse("CARE_CHILD_MISSING", people)
    for dollars in (float("nan"), -1.0, float("inf")):
        people = franks()
        people.firsts[2]["monthly_survivors"] = dollars
        refuse("AMOUNT_MISSING", people)
        for name in ("monthly_retirement", "monthly_disability"):
            people = franks()
            people.firsts[1][name] = dollars
            refuse("AMOUNT_MISSING", people)
    people = franks()
    people.workers[0]["worker_id"] = 77
    assert "77" not in refuse("RECORD_WITHOUT_A_ROW", people)
    people = franks()
    people.weddings.clear()
    refuse("MARRIAGE_MISSING", people)
    people = franks()
    people.firsts[1]["spouse_person_id"] = 3
    refuse("LINK_DISAGREES", people)


@pytest.mark.parametrize("name", ["monthly_dependents", "monthly_disability"])
def test_a_missing_amount_in_any_column_type(name):
    for kind, cell in (("Float64", pd.NA), ("object", None), ("object", "9")):
        first, *others = franks().tables
        first[name] = first[name].astype(kind)
        first.loc[2, name] = cell
        named = {"law": LAW, "increases": TWO, "tolerance": 1}
        refused("AMOUNT_MISSING", opening_places, first, *others, **named)


def test_a_child_in_care_is_under_16():
    """The file pays November 2024, so 16 can come in December at the first."""
    for birth, passes in (
        (date(2008, 12, 2), True),
        (date(2008, 12, 1), False),
        (date(1990, 7, 2), False),
    ):
        people = People().add(1, 1980, role="carer", care=2, survivors=9.0)
        people.add(2, birth.year, birth=birth)
        if passes:
            assert cells(people.open().file_amounts, "last_month") == [
                (FILE_MONTH,)
            ]
        else:
            refused("CARE_CHILD_TOO_OLD", people.open)


def test_a_record_that_begins_after_the_file():
    people = franks()
    people.workers[0]["first_month"] = FILE_MONTH
    assert len(people.open().places) == 2
    people.workers[0]["first_month"] = FILE_MONTH + 1
    refused("RECORD_NOT_BEGUN", people.open)


def test_other_people():
    first, *others = franks().tables
    named = {"law": LAW, "increases": TWO, "tolerance": 1}
    for wrong in (first[1:], first.assign(person_id=[1, 2, 4])):
        refused("OTHER_PEOPLE", opening_places, wrong, *others, **named)
    twice = pd.concat([first, first[:1]])
    refused("REPEATED_PERSON", opening_places, twice, *others, **named)
    for name in ("family_role", "monthly_retirement"):
        wrong = first.drop(columns=name)
        refused("WRONG_COLUMNS", opening_places, wrong, *others, **named)


def test_the_tolerance_has_no_default():
    with pytest.raises(TypeError):
        opening_places(*franks().tables, law=LAW, increases=TWO)


# Properties


def many_families(draw, size=25):
    """Families with a retired or disabled worker and drawn amounts."""
    people, number = People(), 0
    for _ in range(size):
        husband, wife, child = number + 1, number + 2, number + 3
        number += 3
        if draw.random() < 0.5:
            record, born = FRANK, 1975
        else:
            born = draw.randrange(1945, 1955)
            record = retired(born, draw.choice([800, 800, 1300]))
        role = draw.choice(["none", "adult", "carer"])
        dollars = draw.choice([400.0, 400.4, 401.0, 300.0, 650.0, 80.0])
        people.add(husband, born, record=record, spouse=wife)
        people.add(
            *(wife, draw.randrange(1948, 1985)),
            spouse=husband,
            role=role,
            care=child if role == "carer" else None,
            dependents=0.0 if role == "none" else dollars,
            survivors=dollars if draw.random() < 0.1 and role != "none" else 0,
        )
        role = draw.choice(["none", "child"])
        parents = draw.choice([(), (husband,), (husband, wife)])
        people.add(
            *(child, draw.randrange(2009, 2020)),
            parents=parents,
            role=role,
            dependents=0.0 if role == "none" else dollars,
            weight=0.5 + 100 * (child % 7),
        )
    return people


@pytest.mark.parametrize("seed", range(4))
def test_every_dollar_once_in_any_order(seed):
    people = many_families(random.Random(seed))
    first, *others = people.tables
    named = {"law": LAW, "increases": TWO}
    found = opening_places(first, *others, tolerance=1, **named)
    for name in ("places", "file_amounts", "closed_rights"):
        check_rows(name, getattr(found, name))
    assert len(found.places) and len(found.file_amounts)
    dependents = first.set_index("person_id")["monthly_dependents"]
    total = dependents[found.places["person_id"]].sum()
    total += found.file_amounts["dollars"].sum()
    everything = first["monthly_survivors"].sum() + dependents.sum()
    assert total == pytest.approx(everything, abs=1e-6)
    what = found.counts["what"]
    each = what.str.startswith(("place: ", "file amount: "))
    dollars = found.counts.loc[each, "weighted_dollars"].sum()
    paid = first["monthly_survivors"] + first["monthly_dependents"]
    weighted = (paid * others[0]["weight"]).sum()
    assert dollars == pytest.approx(weighted, abs=1e-6)
    who = found.file_amounts.query("kind == 'dependents'")["person_id"]
    who = [*who, *found.places["person_id"]]
    assert sorted(who) == sorted(dependents.index[dependents > 0])

    mixed = [t.sample(frac=1, random_state=seed) for t in (first, *others)]
    again = opening_places(*mixed, tolerance=1, **named)
    for name in ("places", "file_amounts", "closed_rights", "counts"):
        pd.testing.assert_frame_equal(
            getattr(again, name), getattr(found, name)
        )
    sizes = [
        len(opening_places(first, *others, tolerance=t, **named).places)
        for t in (0, 0.1, 1, 10, 100, 1000)
    ]
    assert sizes == sorted(sizes)


@pytest.mark.parametrize("seed", range(4))
def test_drawn_months_give_the_same_amount_back(seed):
    """300 couples in all."""
    draw = random.Random(seed)
    for _ in range(75):
        his, hers = draw.randrange(1940, 1955), draw.randrange(1940, 1955)
        birth = date(hers, 7, 2)
        early = draw.randint(0, LAW.fra_months(his) - 744)
        husband = retired(his, draw.randrange(500, 3500), early)
        full = month_reached(birth, LAW.fra_months(hers))
        start = max(first_full_month(birth, 744), husband["first_month"])
        months = draw.randint(0, max(0, full - start))
        wife = Member(2, Role.SPOUSE, hers, months)
        dollars = amounts(husband, his, wife)[0]
        found = couple(husband, his, hers, dollars).open(tolerance=0)
        (place,) = placed(found)
        again = Member(2, Role.SPOUSE, hers, place[3])
        assert amounts(husband, his, again) == [dollars]
        assert place[3] <= months
        assert place[4] == max(full - place[3], husband["first_month"])


def test_the_rules_are_listed():
    found = franks().open(tolerance=0.5)
    assert found.counts["what"].is_unique
    columns = ["what", "people", "weight", "weighted_dollars"]
    assert list(found.counts) == columns
    assert count(found, NO_EARLIER_MONTH_UNDER_THE_MAXIMUM)[0] == 2
    assert count(found, TOLERANCE) == (2, 3.5, 1400.0)
    assert found.tolerance == 0.5
    assert count(found, CARER_GOES_ON_IF_OLD_ENOUGH)[0] == 0


def test_counts_are_weighted():
    people = People()
    for number, weight, dollars in ((1, 1000, 200.0), (2, 3000, 100.0)):
        people.add(
            *(number, 1950),
            status="widowed",
            role="adult",
            survivors=dollars,
            weight=float(weight),
        )
    found = people.open()
    for what in (
        "file amount: survivors, adult, record_unknown",
        FILE_DOLLARS_GO_ON,
    ):
        assert count(found, what) == (2, 4000, 500_000)


def test_counts_have_a_row_for_each_amount():
    """Somebody paid as a widow and as a wife is counted twice."""
    people = couple(retired(1948, 300), 1948, 1945, 150.0, survivors=50.0)
    found = people.open(tolerance=0)
    assert count(found, "place: spouse") == (1, 1.5, 225.0)
    found = couple(BERT, 1949, 1951, 640.0, survivors=50.0).open()
    assert count(found, FILE_DOLLARS_GO_ON) == (2, 3.0, 1035.0)


# The invented file, once its programs are there


def invented(homes, seed):
    """The opening of an invented file, its records and its places."""
    scripts = Path(__file__).resolve().parents[2] / "scripts"
    if not (scripts / "joined_run" / "invented_opening.py").exists():
        pytest.skip("the made-up opening isn't there")
    records = pytest.importorskip("populace_dynamics.joined.opening_records")
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    from joined_run.invented_opening import invented_opening

    start = invented_opening(homes, seed, LAW, plans_through=2030)
    own = records.opening_records(
        *(start.first_table, start.roster, start.awards),
        law=LAW,
        increases=TWO,
    )
    found = opening_places(
        *(start.first_table, start.roster, start.marriages, own.records),
        law=LAW,
        increases=TWO,
        tolerance=1,
    )
    return start, own.records, found


@pytest.mark.parametrize(
    ("homes", "seed", "survivors", "children", "ends", "goes_on", "shut"),
    [
        (60, 10, (4, 3), 4, 7, 0, (2, 2, 0)),
        (400, 5, (27, 9), 30, 38, 1, (35, 7, 6)),
    ],
)
def test_the_invented_file(
    homes, seed, survivors, children, ends, goes_on, shut
):
    _, _, found = invented(homes, seed)
    assert found.places.empty
    table = found.file_amounts
    late = table[table["kind"] == "survivors"]["role"].value_counts()
    assert (late.get("adult", 0), late.get("carer", 0)) == survivors
    assert (table["role"] == "child").sum() == children
    assert table["last_month"].notna().sum() == ends
    assert count(found, CARER_GOES_ON_IF_OLD_ENOUGH)[0] == goes_on
    relations = found.closed_rights["relation"].value_counts()
    got = [relations.get(r, 0) for r in ("spouse", "child", "former_spouse")]
    assert tuple(got) == shut


@pytest.mark.parametrize(("homes", "seed"), [(60, 10), (150, 1), (400, 5)])
def test_closed_rights_against_the_monthly_program(homes, seed, monkeypatch):
    """The same people in another program, which asks if anything is paid."""
    start, records, found = invented(homes, seed)
    from joined_run_invented import price

    monkeypatch.setattr(price, "entitled", lambda *_: True)
    december = FILE_MONTH + 1
    links = {}
    for row in start.marriages.itertuples(index=False):
        end = None if pd.isna(row.end_month) else int(row.end_month)
        link = price.Marriage(
            row.spouse_person_id, row.start_month, end, row.ended
        )
        links.setdefault(row.person_id, []).append(link)
    awards = dict(start.awards.itertuples(index=False, name=None))
    people = {}
    for row in start.roster.itertuples(index=False):
        parents = (row.parent_person_id, row.second_parent_person_id)
        born = date(row.birth_year, row.birth_month, row.birth_day)
        people[row.person_id] = price.Person(
            id=row.person_id,
            born=month_index(row.birth_year, row.birth_month),
            parents=tuple(int(p) for p in parents if not pd.isna(p)),
            death=None,
            retire=(
                month_reached(born, int(row.claim_age_months))
                if row.claimed and not pd.isna(row.claim_age_months)
                else None
            ),
            disable=awards.get(row.person_id),
            convert=None,
            early=0,
            late=0,
            pay={},
            marriages=tuple(links.get(row.person_id, ())),
        )
    bases = dict.fromkeys(records["worker_id"])
    case = price.Case(people, bases, LAW, TWO)
    places, _ = price.places_at(case, december, price.Past({}, {}, {}, {}))
    expected = {pair for pair in places if pair[0] != pair[1]}
    there = set(cells(found.places, "worker_id", "person_id"))
    there |= set(cells(found.file_amounts, "worker_id", "person_id"))
    ours = set(cells(found.closed_rights, "worker_id", "person_id"))
    assert ours and ours == expected - there
