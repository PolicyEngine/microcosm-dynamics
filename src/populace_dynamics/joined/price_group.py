"""One group of records, all its months, under one law.

:func:`price_group` turns the book of a run's lives into the benefits that are
due month by month, from December 2024 on. The amounts, the family maximum
and most refusals are those of :mod:`populace_dynamics.track_b.gross_benefits`.
This module works out who is on whose record, in which role and from when.

Its functions about places, roles, months of reduction and records, and those
about families that can't be paid, are copies of ``price.py``, ``cover.py``
and ``dates.py`` of pull request 740, a script. What differs: a group is
smaller than a family there, the start is the file's December 2024, records
are asked for, and a reason refuses from its first month on.

A month is 12 x year + month - 1. An age counts from
:func:`~.run_calendar.month_reached`, and the birth year of every rule is
:func:`~.run_calendar.cohort_year`.

**A group** is everybody who was ever married to each other, directly or
through others, and the known parents of a child. Its children are not in it,
but they're paid on its records here. So is the file amount of the role
"child" of somebody whose parent is known: whether it goes on depends on the
parents' records. All other rows of a person come with that person's group.

**A refusal** has one of three reaches:

* the text of ``new_records`` refuses the places on that record. If the
  person without an amount is on another's record too, that one is refused as
  well, because an own benefit comes off there;
* a reason of the payment rules, and :data:`RECORD_WOULD_CHANGE` and
  :data:`PROTECTION_UNKNOWN`, refuse the linked records as long as they hold;
* the reasons of :data:`TO_THE_END` refuse the linked records, and everybody
  on them, from their first month to the end.

A file amount that depends on a refused amount is refused with it.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from fractions import Fraction
from math import inf
from typing import NamedTuple, Protocol

import pandas as pd

from populace_dynamics.claiming import months_early, months_late
from populace_dynamics.joined.lives_book import Book, _cells, _table
from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    exact_number,
    first_full_month,
    month_index,
    month_reached,
    percent,
    plain_int,
    year_month,
)
from populace_dynamics.joined.yearly_table import (
    TABLES,
    _refuse,
    check_rows,
    empty_rows,
)
from populace_dynamics.ss.benefits import pia
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.ss.statutory_aime import aime
from populace_dynamics.track_b.gross_benefits import (
    Beneficiary,
    FamilyConfigurationUnsupported,
    FamilyKind,
    FamilyOutcome,
    HouseholdRecord,
    InsuredAtDeath,
    InvalidFamilyInput,
    OwnBenefit,
    OwnBenefitKind,
    RecordState,
    Role,
    SavingsClauseGuard,
    WorkerRecord,
    applicable_cola_percents,
    family_benefits,
    floor_dime,
    household_benefits,
    household_month_outcome,
    record_state,
    widow_reduction_period_months,
    worker_age_adjusted,
)

__all__ = [
    "ENDED_BENEFIT_BACK_ONTO_THE_FILE_AMOUNT",
    "FILE_AMOUNT_ENDS_WITH_THE_WORKER",
    "LARGER_AMOUNT_ALONE",
    "MONTHS_PAID_AFTER_RECOVERY",
    "NEVER_MEANS_NO_OWN_BENEFIT",
    "NOTHING_BEYOND_THE_FILE",
    "OWN_BENEFIT_FIRST_OFF_THE_FILE_AMOUNT",
    "WIDOW_CLAIMS_AT_ONCE",
    "GroupYear",
    "Lives",
    "NewRecords",
    "Opening",
    "StandInRecords",
    "answer",
    "price_group",
    "record_groups",
]

#: The first month: the file's benefits of November 2024, raised.
START = month_index(2024, 12)

# Rules by name

#: A disability benefit is paid for the month in which the disability ended
#: and for so many more, two by 42 U.S.C. 423(a)(1).
MONTHS_PAID_AFTER_RECOVERY = "months_paid_after_recovery"
#: A right that the file doesn't pay stays closed while that worker lives.
NOTHING_BEYOND_THE_FILE = "nothing_beyond_the_file"
#: A survivor's benefit starts with the death or with 60, if later.
WIDOW_CLAIMS_AT_ONCE = "widow_claims_at_once"
#: The plan "never" counts as a claim of a spouse's benefit.
NEVER_MEANS_NO_OWN_BENEFIT = "never_means_no_own_benefit"
#: An own benefit that starts after 2024 comes off the file amount.
OWN_BENEFIT_FIRST_OFF_THE_FILE_AMOUNT = "own_benefit_first_off_the_file_amount"
#: After a recovery the last own amount is added to the file amount, but a
#: survivor's amount of an adult under 60 ends.
ENDED_BENEFIT_BACK_ONTO_THE_FILE_AMOUNT = (
    "ended_benefit_back_onto_the_file_amount"
)
#: A dependent's amount ends with the last month of the worker.
FILE_AMOUNT_ENDS_WITH_THE_WORKER = "file_amount_ends_with_the_worker"
#: Of a file amount and a new place only the larger is paid, 402(k)(2).
LARGER_AMOUNT_ALONE = "larger_amount_alone"

# Reasons

RECORD_WOULD_CHANGE = "former_spouse_record_would_change"
PROTECTION_UNKNOWN = "savings_clause_history_unknown"
DISABLED_ON_ANOTHER_RECORD = "disabled_on_another_record"
STEPCHILD = "stepchild"
MARRIED_BRIEFLY = "married_briefly"
DIVORCED_WORKER_UNPAID = "divorced_worker_unpaid"
TWO_FORMER_SPOUSES = "two_former_spouses"
MARRIED_AGAIN_AFTER_60 = "married_again_after_60"
OWN_FILE_AMOUNT = "own_file_amount"
#: These refuse the linked records from their first month to the end.
TO_THE_END = (
    DISABLED_ON_ANOTHER_RECORD,
    STEPCHILD,
    MARRIED_BRIEFLY,
    DIVORCED_WORKER_UNPAID,
    TWO_FORMER_SPOUSES,
    MARRIED_AGAIN_AFTER_60,
    OWN_FILE_AMOUNT,
)
LATE_WORKER_WITHOUT_RECORD = "late_worker_without_record"
LATE_PARTNER_UNKNOWN = "late_partner_unknown"
ENDED_DISABILITY_PERIOD = "ended_disability_period"
#: An award in the month of full retirement age or later.
AWARD_AT_FULL_AGE = "award_at_full_retirement_age"
#: Texts of ``new_records`` that mean: nobody is on this record.
NOBODY = ("not_insured", "never_claimed_by_70")

# Ages in months: a child counts until 18 and as in care until 16, 42 U.S.C.
# 402(d)(1) and (s)(1); widows from 60, 402(e)(1), or if disabled from 50;
# retirement from 62; no credit for waiting from 70 on, 402(w)(2)(A).
_AGE_16, _AGE_18, _AGE_50, _AGE_60, _AGE_62, _AGE_70 = (
    12 * n for n in (16, 18, 50, 60, 62, 70)
)
#: 416(d): how long a divorced spouse has to have been married.
_TEN_YEARS = 120
#: Months of marriage before a death, 416(c) and (g), and before a spouse's
#: benefit, 416(b) and (f).
_NINE_MONTHS, _ONE_YEAR = 9, 12
#: Months from the divorce to a benefit on an unpaid worker's record,
#: 402(b)(4)(A) and (c)(4)(A).
_TWO_YEARS = 24
#: Months in which a survivor's disability has to begin, 402(e)(4).
_SEVEN_YEARS = 84
#: The month for which POMS RS 00615.712 protects a survivor.
_MAY_1978 = month_index(1978, 5)
_FIRST_ELIGIBILITY_YEAR = 1983

_WIDOWS = (Role.WIDOW, Role.SURVIVING_DIVORCED_SPOUSE)
_MARRIED = (Role.SPOUSE, Role.SPOUSE_CHILD_IN_CARE)
_SPOUSES = (*_MARRIED, Role.DIVORCED_SPOUSE)
_OWN_ROLE = {
    FamilyKind.RETIREMENT: "retired_worker",
    FamilyKind.DISABILITY: "disabled_worker",
}
#: What somebody gets for the care of the worker's child instead.
_CARE_ROLE = {
    Role.DIVORCED_SPOUSE: Role.SPOUSE_CHILD_IN_CARE,
    Role.WIDOW: Role.MOTHER_FATHER,
    Role.SURVIVING_DIVORCED_SPOUSE: Role.MOTHER_FATHER,
}
_EVENTS = {
    "claim": FamilyKind.RETIREMENT,
    "award": FamilyKind.DISABILITY,
    "death": FamilyKind.SURVIVOR,
}
#: The kind of record behind an own file amount, by its reason.
_OWN_KIND = {
    "retirement_before_62": "retirement",
    "cut_by_earnings_test": "retirement",
    "disabled_before_july_1980": "disability",
}


# What one group is due


@dataclass(frozen=True, eq=False)
class GroupYear:
    """What some groups are due in a calendar year of benefit months.

    ``amounts``, ``record_months``, ``rules_used`` and ``records`` are tables
    of :data:`~.yearly_table.TABLES`. ``rules_used`` has whom a rule touched
    for the first time in this year. ``records`` are as they stand in
    December or in the last month priced.
    """

    law: str
    year: int
    amounts: pd.DataFrame
    record_months: pd.DataFrame
    rules_used: pd.DataFrame
    records: pd.DataFrame

    def __post_init__(self) -> None:
        if not isinstance(self.law, str) or not self.law:
            raise JoinedRunError("NO_NAME", "a law needs a name")
        object.__setattr__(self, "year", plain_int(self.year, "year"))
        months = {
            "amounts": "benefit_month",
            "record_months": "benefit_month",
            "rules_used": "first_month",
        }
        for name in (*months, "records"):
            table = getattr(self, name)
            check_rows(name, table)
            object.__setattr__(self, name, table.copy())
        faults = {}
        for name, month in months.items():
            table = getattr(self, name)
            faults[f"TWO_LAWS ({name})"] = table["law"] != self.law
            faults[f"WRONG_YEAR ({name})"] = table[month] // 12 != self.year
        due = self.amounts["due_dimes"]
        answered = due.notna()
        faults["AMOUNT_OR_REASON"] = answered == self.amounts["reason"].notna()
        faults["AMOUNT_BELOW_ZERO"] = due.fillna(0) < 0
        faults["PEOPLE_BELOW_ZERO"] = self.record_months["people"] < 0
        _refuse(faults)


# Lives


class Marriage(NamedTuple):
    """One side of a marriage."""

    spouse: int
    start: int
    end: int | None
    ended: str

    def in_force(self, now: int) -> bool:
        """The month of a divorce or death no longer counts."""
        return self.start <= now and (self.end is None or now < self.end)


class Period(NamedTuple):
    """A disability: when it began, was first paid, and ended."""

    start: int
    award: int
    end: int | None


@dataclass(frozen=True)
class Person:
    """What the book says about somebody, whatever the law."""

    id: int
    birth: date
    #: The month from which on ages count, and the first one here.
    born: int
    since: int
    death: int | None
    departure: int | None
    plan: str | None
    claim_age: int | None
    parents: tuple[int, ...]
    marriages: tuple[Marriage, ...] = ()
    periods: tuple[Period, ...] = ()
    #: The deaths of partners without a row.
    alone: tuple[int, ...] = ()

    @property
    def cohort(self) -> int:
        return self.born // 12

    def lives(self, now: int) -> bool:
        return self.since <= now and (self.death is None or now < self.death)

    def has_married(self, now: int) -> bool:
        return any(m.start <= now for m in self.marriages)

    def is_married(self, now: int) -> bool:
        return any(m.in_force(now) for m in self.marriages)

    def is_child(self, now: int) -> bool:
        """402(d)(1)(D): a marriage ends a child's benefit."""
        return now - self.born < _AGE_18 and not self.has_married(now)

    def planned(self) -> int | None:
        """The month of the plan's claim, whatever else happens."""
        if self.plan != "drawn":
            return None
        if self.claim_age is None:
            raise JoinedRunError(
                "CLAIM_MONTH_MISSING", "a drawn plan has no age"
            )
        return max(
            month_reached(self.birth, self.claim_age),
            first_full_month(self.birth, _AGE_62),
            self.since,
        )


def _grouped(
    table: pd.DataFrame, key: str, *columns: str
) -> dict[int, list[tuple]]:
    out: dict[int, list[tuple]] = {}
    for one, *rest in _cells(table, (key, *columns)):
        out.setdefault(one, []).append(tuple(rest))
    return out


def _lowest(book: Book) -> dict[int, int]:
    """Everybody's group: the lowest id in it."""
    ids = sorted(book.people["person_id"].tolist())
    links: dict[int, set[int]] = {person: set() for person in ids}
    pairs = _cells(book.marriages, ("person_id", "spouse_person_id"))
    if not all(one in links and other in links for one, other in pairs):
        raise JoinedRunError(
            "UNKNOWN_PERSON", "a marriage of somebody who isn't in the book"
        )
    parents = ("parent_person_id", "second_parent_person_id")
    # A parent without a row has no record to share.
    pairs += [p for p in _cells(book.people, parents) if links.keys() >= {*p}]
    for one, other in pairs:
        links[one].add(other)
        links[other].add(one)
    groups: dict[int, int] = {}
    for lowest in ids:
        new = {lowest} - groups.keys()
        while new:
            groups |= dict.fromkeys(new, lowest)
            new = set().union(*(links[p] for p in new)) - groups.keys()
    return groups


def record_groups(book: Book) -> pd.DataFrame:
    """Each person's ``group_id``: the lowest id among people whose records go
    through together.

    Everybody is joined with whoever they were ever married to, and a child's
    two known parents with each other, but not with the child.
    """
    rows = sorted(_lowest(book).items())
    return pd.DataFrame(rows, columns=["person_id", "group_id"]).astype(
        "int64"
    )


@dataclass(frozen=True, eq=False)
class Lives:
    """A book to look things up in, built once for all groups and laws."""

    people: Mapping[int, Person]
    groups: Mapping[int, int]
    #: The people of each group by its lowest id.
    members: Mapping[int, tuple[int, ...]]
    #: Each parent's children, and those of two known parents by the couple.
    children: Mapping[int, tuple[int, ...]]
    couples: Mapping[frozenset[int], tuple[int, ...]]
    #: Pay by person and year; None for a year that nobody knows.
    pay: Mapping[int, Mapping[int, float | None]]
    known_through: int

    @classmethod
    def of(cls, book: Book) -> Lives:
        marriages = _grouped(
            *(book.marriages, "person_id", "spouse_person_id"),
            *("start_month", "end_month", "ended"),
        )
        periods = _grouped(
            *(book.disability_periods, "person_id"),
            *("start_month", "award_month", "end_month"),
        )
        deaths = book.events[book.events["kind"].isin(["partner_death"])]
        if deaths["month"].isna().any():
            raise JoinedRunError(
                "NOT_A_MONTH", "the death of a partner without a month"
            )
        alone = _grouped(deaths, "person_id", "month")
        names = list(TABLES["people"])
        people, children, couples = {}, {}, {}
        for cells in _cells(book.people, names):
            row = dict(zip(names, cells, strict=True))
            one = row["person_id"]
            birth = date(
                row["birth_year"], row["birth_month"], row["birth_day"]
            )
            first = month_index(birth.year, birth.month)
            both = (row["parent_person_id"], row["second_parent_person_id"])
            parents = tuple(p for p in both if p is not None)
            people[one] = Person(
                id=one,
                birth=birth,
                born=month_reached(birth, 0),
                since=max(first, row["arrival_month"] or first),
                death=row["death_month"],
                departure=row["departure_month"],
                plan=row["claim_plan"],
                claim_age=row["claim_age_months"],
                parents=parents,
                marriages=tuple(
                    sorted(
                        (Marriage(*m) for m in marriages.get(one, ())),
                        key=lambda m: m.start,
                    )
                ),
                periods=tuple(
                    sorted(
                        (Period(*p) for p in periods.get(one, ())),
                        key=lambda p: p.award,
                    )
                ),
                alone=tuple(sorted(m for (m,) in alone.get(one, ()))),
            )
            for parent in parents:
                children.setdefault(parent, []).append(one)
            if len(parents) == 2:
                couples.setdefault(frozenset(parents), []).append(one)
        pay: dict[int, dict[int, float | None]] = {}
        for one, year, labor in _cells(
            book.pay, ("person_id", "year", "labor")
        ):
            pay.setdefault(one, {})[year] = labor
        groups, members = _lowest(book), {}
        for one, lowest in sorted(groups.items()):
            members.setdefault(lowest, []).append(one)

        def fixed(index: dict) -> dict:
            return {key: tuple(sorted(ids)) for key, ids in index.items()}

        return cls(
            people=people,
            groups=groups,
            members=fixed(members),
            children=fixed(children),
            couples=fixed(couples),
            pay=pay,
            known_through=book.known_through,
        )


# The start


@dataclass(frozen=True, eq=False)
class Opening:
    """Who is paid what in December 2024, by the file.

    The four are tables of :data:`~.yearly_table.TABLES`.
    """

    records: pd.DataFrame
    file_amounts: pd.DataFrame
    places: pd.DataFrame
    closed_rights: pd.DataFrame
    #: The lives that the tables have been compared with.
    _checked: Lives | None = field(init=False, repr=False, default=None)
    #: The rows by the worker, the person, the worker and the worker.
    _index: Mapping[str, Mapping[int, list[dict]]] = field(
        init=False, repr=False
    )

    def __post_init__(self) -> None:
        keys = {
            "records": "worker_id",
            "file_amounts": "person_id",
            "places": "worker_id",
            "closed_rights": "worker_id",
        }
        index = {}
        for name, key in keys.items():
            table = getattr(self, name)
            check_rows(name, table)
            object.__setattr__(self, name, table.copy())
            names, rows = list(TABLES[name]), {}
            for cells in _cells(table, names):
                row = dict(zip(names, cells, strict=True))
                rows.setdefault(row[key], []).append(row)
            index[name] = rows
        object.__setattr__(self, "_index", index)
        self._check()

    def _check(self) -> None:
        """Refuse tables that don't go together."""
        records, places, amounts = self.records, self.places, self.file_amounts
        pair, workers = ["worker_id", "person_id"], records["worker_id"]
        own = amounts["kind"] == "own"
        rights = pd.concat(
            [
                places[pair].astype("Int64"),
                self.closed_rights[pair].astype("Int64"),
                amounts.loc[~own & amounts["worker_id"].notna(), pair],
            ]
        )
        _refuse(
            {
                "PLACE_WITHOUT_A_RECORD": ~places["worker_id"].isin(workers),
                "WRONG_RECORD": (records["insured"] == "no")
                | (records["first_month"] > START),
                "WRONG_PLACE": (places["worker_id"] == places["person_id"])
                | (places["reduction_months"] < 0)
                | (places["first_month"].fillna(START) > START),
                "AMOUNT_BELOW_ZERO": amounts["dollars"] < 0,
                "TWO_OWN_AMOUNTS": own & amounts["person_id"].isin(workers),
                "RIGHT_TWICE": rights.duplicated(),
            }
        )

    def _fits(self, lives: Lives) -> None:
        """Refuse the rows of somebody who isn't in the book."""
        if self._checked is lives:
            return
        for name in ("records", "file_amounts", "places", "closed_rights"):
            table = getattr(self, name)
            for column in table.columns.intersection(
                ["worker_id", "person_id", "care_child_person_id"]
            ):
                if not {*table[column].dropna()} <= lives.people.keys():
                    raise JoinedRunError(
                        "UNKNOWN_PERSON", f"{name} has somebody else"
                    )
        object.__setattr__(self, "_checked", lives)

    @classmethod
    def of(cls, opening_records: object, opening_places: object) -> Opening:
        """Join what the two pieces about December 2024 give."""
        parts = [
            table
            for table in (
                opening_records.file_amounts,
                opening_places.file_amounts,
            )
            if len(table)
        ]
        kinds = empty_rows("file_amounts").dtypes
        amounts = (
            pd.concat([p.astype(kinds) for p in parts], ignore_index=True)
            if parts
            else empty_rows("file_amounts")
        )
        return cls(
            records=opening_records.records,
            file_amounts=amounts,
            places=opening_places.places,
            closed_rights=opening_places.closed_rights,
        )

    def rows(self, name: str, one: int) -> list[dict]:
        return self._index[name].get(one, [])


# Records of later claims, awards and deaths


class NewRecords(Protocol):
    """Gives the records that start after December 2024.

    An object can have a third method, ``if_claimed(person_id, month)``, which
    answers like ``new`` for a claim that hasn't happened. With it a divorced
    spouse of an unpaid worker is refused only if half of that amount is
    above the own one. Without it nobody knows, and the person is refused.
    """

    def new(self, person_id: int, event: str, month: int) -> dict | str:
        """The row of ``records`` after a "claim", an "award" or a "death".

        A text says why there is none. ``not_insured`` and
        ``never_claimed_by_70`` mean that nobody is on this record.
        """

    def january(self, row: dict, year: int) -> dict | str:
        """The row from January of ``year`` + 1 on, after that December."""


def stand_in_insured(
    career: Mapping[int, float], eligibility_year: int, birth_year: int
) -> bool:
    """A stand-in for the insured-status test: ``price.py``.

    42 U.S.C. 414(a)(1) asks for one credit for each year after the one of
    turning 21 and before first eligibility, at least 6 and at most 40. Here
    each earlier year with any pay brings four.
    """
    paid = sum(v > 0 for y, v in career.items() if y < eligibility_year)
    needed = min(40, max(6, eligibility_year - birth_year - 22))
    return 4 * paid >= needed


class StandInRecords:
    """Records from the book's yearly pay, for runs without real careers.

    A copy of ``first_amount`` of ``price.py``. A year without a row counts
    as one without pay. A year that nobody knows refuses the person.
    """

    def __init__(self, lives: Lives, law: SSAParameters):
        self._lives, self._law = lives, law

    def new(self, person_id: int, event: str, month: int) -> dict | str:
        person = _person(self._lives, person_id)
        if event not in _EVENTS:
            raise JoinedRunError("UNKNOWN_EVENT", f"there is no {event!r}")
        if any(p.end is not None and p.end <= month for p in person.periods):
            return ENDED_DISABILITY_PERIOD
        if event == "award":
            planned = person.planned()
            if person.plan == "file" or (planned or month) < month:
                return "award_after_early_claim"
        if event == "death" and person.plan == "never":
            return "never_claimed_by_70"
        return self._amount(person, event, month)

    def january(self, row: dict, year: int) -> dict | str:
        return row

    def if_claimed(self, person_id: int, month: int) -> dict | str:
        """What a claim in this month would give."""
        return self._amount(_person(self._lives, person_id), "claim", month)

    def _amount(self, person: Person, event: str, month: int) -> dict | str:
        law, cohort = self._law, person.cohort
        age, eligible, dated = month - person.born, cohort + 62, {}
        if event == "award":
            dated = {"disability_year": month // 12}
        elif event == "death" and age < _AGE_62:
            dated = {"death_year": month // 12}
        eligible = min([eligible, *dated.values()])
        if eligible < _FIRST_ELIGIBILITY_YEAR:
            return "eligible_before_1983"
        # Pay counts up to the year before, or up to that of the death,
        # 42 U.S.C. 415(b)(2)(B)(ii).
        last = month // 12 - (event != "death")
        career = {
            year: labor
            for year, labor in self._lives.pay.get(person.id, {}).items()
            if year <= last
        }
        if None in career.values():
            return "pay_unknown"
        if not stand_in_insured(career, eligible, cohort):
            return "not_insured"
        needed = {1977, eligible - 2, *(y for y in career if y < eligible - 2)}
        lacking = sorted(needed - law.nawi.keys())
        if lacking:
            raise JoinedRunError(
                "WAGE_INDEX_MISSING", f"none for {lacking[0]}"
            )
        average = aime(career, cohort, law, **dated)
        early = months_early(age, cohort, law) if event == "claim" else 0
        late = months_late(age, cohort, law) if event != "award" else 0
        return {
            "worker_id": person.id,
            "basis": "career",
            "kind": _EVENTS[event].value,
            "eligibility_year": eligible,
            "eligibility_dimes": round(10 * pia(average, eligible, law)),
            "aime": int(average),
            "first_month": month,
            "reduction_months": early,
            "credit_months": late,
            "first_disability_month": month if event == "award" else None,
            "insured": "fully",
        }


def _person(lives: Lives, one: int) -> Person:
    if one not in lives.people:
        raise JoinedRunError("UNKNOWN_PERSON", "nobody has this id")
    return lives.people[one]


def answer(
    outcome: FamilyOutcome | None, reason: str | None
) -> dict[tuple[int, int], Fraction] | str:
    """The month's amounts by worker and person, or why there are none.

    They come after the family maximum and before whole dollars. This is the
    only way from an outcome to amounts, and a reason wins over a paid one.
    """
    if reason is not None:
        return reason
    if outcome.unsupported is not None:
        return outcome.unsupported.reason.value
    found = {}
    for key, result in outcome.benefits.records.items():
        worker = int(key)
        if result.worker_benefit is not None:
            found[worker, worker] = result.worker_benefit
        for row in result.beneficiaries:
            found[worker, int(row.beneficiary_id)] = row.auxiliary_payable
    return found


# Dates under a law


class Spell(NamedTuple):
    """A disability benefit: ``last`` is its last month after a recovery.

    Without one it goes on until a death or full retirement age.
    """

    award: int
    end: int | None
    last: int | None


class Dates(NamedTuple):
    """The months that a law sets in somebody's life."""

    full_age: int
    #: The first month throughout which the person is 62.
    at_62: int
    spells: tuple[Spell, ...]
    #: Awards from full retirement age on, which no rule covers.
    late_awards: tuple[int, ...]
    claim: int | None

    def spell(self, now: int) -> Spell | None:
        """The disability that is paid this month."""
        for spell in self.spells:
            last = self.full_age - 1 if spell.last is None else spell.last
            if spell.award <= now <= last:
                return spell
        return None

    @property
    def converts(self) -> bool:
        return bool(self.spells) and self.spells[-1].last is None


def dates_of(
    person: Person, law: SSAParameters, after: int, void: Iterable[int] = ()
) -> Dates:
    """When somebody claims, is paid for a disability and reaches full age.

    During a disability and after its change into a retirement benefit no
    plan counts. A benefit that was still paid in the month before full
    retirement age becomes a retirement benefit, 42 U.S.C. 402(a)(3).
    ``void`` has the awards that gave nothing.
    """
    full = month_reached(person.birth, law.fra_months(person.cohort))
    spells, late = [], []
    for period in person.periods:
        if period.award in void:
            continue
        if period.award >= full:
            late.append(period.award)
            continue
        last = None if period.end is None else period.end + after
        if last is not None and last >= full - 1:
            last = None
        spells.append(Spell(period.award, period.end, last))
    claim = person.planned()
    if person.plan == "file":
        # Whoever recovers claims again.
        claim = START if spells and spells[-1].last is not None else None
    for spell in spells:
        if claim is not None and spell.award <= claim:
            if spell.last is None:
                claim = None
            else:
                claim = max(claim, spell.last + 1)
    if person.plan == "file" and claim is not None and claim <= START:
        claim = None
    if None not in (claim, person.death) and claim >= person.death:
        claim = None
    return Dates(
        full_age=full,
        at_62=first_full_month(person.birth, _AGE_62),
        spells=tuple(spells),
        late_awards=tuple(late),
        claim=claim,
    )


# Records


@dataclass
class _Record:
    """A worker's record, or the reason why nobody knows its amount."""

    worker: int
    event: FamilyKind
    first: int
    row: dict | None
    reason: str | None = None
    #: The last month of a disability benefit after a recovery.
    last: int | None = None
    #: It pays nobody any more. The next event asks for a new one.
    ended: bool = False
    #: Of a worker without a claim: there for a refusal alone.
    unclaimed: bool = False
    kind: FamilyKind | None = None
    guard: SavingsClauseGuard | None = None
    #: The last month in which the maximum cut the benefits, and whether
    #: 403(a)(5) may protect a total that nobody has worked out.
    cut: int | None = None
    doubt: bool = False
    #: The month's state, and what it was made from.
    known: tuple = (None, None)

    @property
    def pays(self) -> bool:
        return self.kind is not None and not (self.ended or self.unclaimed)


def _checked_record(
    row: Mapping[str, object], person: Person, event: str, month: int
) -> dict:
    """An answer of ``new_records`` as Python values, checked."""
    names = TABLES["records"]
    if not isinstance(row, Mapping) or row.keys() != names.keys():
        raise JoinedRunError(
            "WRONG_RECORD", "a new record needs the columns of records"
        )
    if any(pd.api.types.is_bool(cell) for cell in row.values()):
        raise JoinedRunError("WRONG_RECORD", "a new record has true or false")
    try:
        table = _table("records", [tuple(row[name] for name in names)])
    except (TypeError, ValueError) as error:
        raise JoinedRunError(
            "WRONG_RECORD", "a new record has a cell of another type"
        ) from error
    check_rows("records", table)
    [cells] = _cells(table, names)
    row = dict(zip(names, cells, strict=True))
    death = person.death if event != "death" else None
    if (
        row["worker_id"] != person.id
        or row["kind"] != _EVENTS[event].value
        or row["first_month"] < month
        or (event != "claim" and row["first_month"] != month)
        or (death is not None and row["first_month"] >= death)
        or row["insured"] == "no"
        or _below_zero(row)
    ):
        raise JoinedRunError(
            "WRONG_RECORD",
            f"a new record after {_article(event)} of another worker, kind, "
            "month or insured status, or with a number below 0",
        )
    return row


def _below_zero(row: Mapping) -> bool:
    names = ("eligibility_dimes", "aime", "reduction_months", "credit_months")
    return any((row[name] or 0) < 0 for name in names)


def _article(event: str) -> str:
    return "an award" if event == "award" else f"a {event}"


def _credits_at(row: Mapping, person: Person, now: int) -> int:
    """The months of waiting that a living worker's benefit is raised for.

    42 U.S.C. 402(w)(3): those from before January of this year, and all of
    them from the month of turning 70 on. The file's factor has all at once.
    """
    late = row["credit_months"]
    if row["basis"] == "file" or now - person.born >= _AGE_70:
        return late
    january = now - now % 12
    return max(0, late - max(0, row["first_month"] - january))


def _state_of(
    row: Mapping,
    person: Person,
    kind: FamilyKind,
    now: int,
    law: SSAParameters,
    colas: tuple[Fraction, ...],
) -> tuple[RecordState, Fraction | None]:
    """The month's record, and a dead worker's amount with credits, if any.

    A widow or widower gets all credits at once, 42 U.S.C. 402(e)(2)(C).
    """
    early, late = row["reduction_months"], row["credit_months"]
    disabled = row["first_disability_month"]
    facts = {
        "kind": kind,
        "eligibility_year": row["eligibility_year"],
        "eligibility_pia": Fraction(row["eligibility_dimes"], 10),
        "cola_percents": colas,
        "worker_birth_year": person.cohort,
        "first_dib_entitlement": (
            None if disabled is None else year_month(disabled)
        ),
    }
    if kind is FamilyKind.RETIREMENT:
        facts["worker_reduction_months"] = early
        facts["worker_delayed_credit_months"] = _credits_at(row, person, now)
    elif kind is FamilyKind.DISABILITY:
        facts["aime"] = row["aime"]
    else:
        facts["insured_at_death"] = (
            InsuredAtDeath.FULLY
            if row["insured"] == "fully"
            else InsuredAtDeath.CURRENTLY_ONLY
        )
    state = record_state(WorkerRecord(**facts), law)
    if kind is not FamilyKind.SURVIVOR:
        return state, None
    # The payment rules ask whether a survivor was protected for May 1978.
    # Nobody was if the worker lived through that month.
    protected = False if person.death > _MAY_1978 else None
    state = replace(state, widow_drc_savings_clause=protected)
    if not (early or late):
        return state, None
    # What the worker would get this month if alive.
    _, amount = worker_age_adjusted(state.pia, early, late, person.cohort, law)
    if late:
        return state, amount
    # 402(e)(2)(D) limits a widow only if the worker's claim was early.
    return replace(state, rib_lim_benefit=amount), None


def _own_benefit(state: RecordState) -> OwnBenefit:
    """What a living worker's record pays the worker."""
    if state.kind is FamilyKind.DISABILITY:
        return OwnBenefit(
            OwnBenefitKind.DISABILITY,
            state.pia,
            birth_year=state.worker_birth_year,
        )
    return state.worker


# Places


class Start(NamedTuple):
    """What the earlier months of a benefit mean for this one."""

    reduction: int
    child_in_care: bool


class Place(NamedTuple):
    """A person's benefit on a worker's record, or a worker's own one."""

    worker: int
    role: Role | FamilyKind
    child: int | None = None
    start: Start = Start(0, False)

    @property
    def name(self) -> str:
        return _OWN_ROLE.get(self.role) or self.role.value


class Past(NamedTuple):
    """What the months so far leave to the next one, by person.

    ``used`` has the place on another's record that the rules give. ``open_``
    has the former spouse's record that a person used before a change that
    the rules here don't cover. ``had`` has the reduced months of a benefit,
    and ``care`` if a divorced spouse's first month had a child in care.
    """

    used: dict[int, Place]
    open_: dict[int, Place]
    had: dict[tuple[int, int, bool], list[int]]
    care: dict[tuple[int, int], bool]

    def copy(self) -> Past:
        had = {key: list(months) for key, months in self.had.items()}
        return Past(dict(self.used), dict(self.open_), had, dict(self.care))


class Length(NamedTuple):
    """Months of one marriage, and of what counts for the ten years.

    ``joined`` runs from the first wedding to the same person to the end of
    this marriage, if each gap between counts. ``longest`` is the largest
    ``joined`` of this marriage and the earlier ones to that person.
    """

    this: int
    joined: int
    longest: int


def married_for(person: Person, link: Marriage, now: int) -> Length:
    """How long a marriage has lasted by this month, or by its end.

    416(d) asks for ten years before the divorce. By POMS RS 00202.005 A an
    earlier divorce doesn't interrupt them if the two married again no later
    than in the calendar year after its own. Then the gap counts too. For a
    surviving divorced spouse that's our reading, as in ``price.py``.
    """
    joined, since, ended = [], link.start, None
    for one in person.marriages:
        if one.spouse != link.spouse or one.start > link.start:
            continue
        if ended is None or one.start // 12 > ended // 12 + 1:
            since = one.start
        ended = now if one.end is None else min(now, one.end)
        joined.append(ended - since)
    return Length(ended - link.start, joined[-1], max(joined))


def marriages_to_try(person: Person, now: int) -> list[Marriage]:
    """The current marriage; without one, the ended ones, latest first."""
    begun = [m for m in person.marriages if m.start <= now]
    current = [m for m in begun if m.in_force(now)]
    return current or sorted(begun, key=lambda m: -m.start)


def reduction_months(
    person: Person, widow: bool, months: list[int], full_age: int
) -> int:
    """402(q)(6) and (7): by how many months a benefit is reduced.

    ``months`` are those in which it was reduced, up to the present one. The
    reduction runs from the first of them to full retirement age. At that age
    all other months are taken out, and for a widow or widower those before
    62 already at 62.
    """
    first, now = months[0], months[-1]
    if widow:
        full = (
            person.born + _AGE_60 + widow_reduction_period_months(person.birth)
        )
    else:
        full = full_age
    settled = first
    if now >= full:
        settled = full
    elif widow and now >= person.born + _AGE_62:
        settled = max(first, person.born + _AGE_62)
    return full - settled + sum(m < settled for m in months)


def linked(members: Mapping[int, set[int]]) -> list[list[int]]:
    """Workers whose records share a person."""
    groups: list[tuple[set[int], list[int]]] = []
    for worker, people in sorted(members.items()):
        people, workers = set(people), [worker]
        for group in [g for g in groups if g[0] & people]:
            groups.remove(group)
            people |= group[0]
            workers += group[1]
        groups.append((people, sorted(workers)))
    return sorted(workers for _, workers in groups)


def on_records(places: Iterable[tuple[int, int]]) -> dict[int, set[int]]:
    """Each worker's record to the living people who are on it."""
    members: dict[int, set[int]] = {}
    for worker, person in places:
        members.setdefault(worker, set()).add(person)
    return members


def _still_tied(link: Marriage, now: int) -> bool:
    """A divorce ends the tie to a stepchild, and a death doesn't."""
    dead = link.ended == "death" and link.end <= now
    return dead or link.in_force(now)


def ways_to_pay(place: Place) -> list[Place]:
    """The benefits whose larger one this record pays, with nobody else on it.

    With the worker's child in care, a widow's or widower's reduction for age
    can't go below what a mother or father gets, 402(q)(5)(D), and a divorced
    spouse gets what a wife or husband with the child does, 402(q)(5)(A)(ii).
    """
    alone = place._replace(child=None)
    if place.child is None or place.role not in _CARE_ROLE:
        return [alone]
    care = Place(place.worker, _CARE_ROLE[place.role])
    return [alone, care] if place.role in _WIDOWS else [care]


class _Finding(NamedTuple):
    """A reason to refuse, for whom, and the records that it concerns."""

    reason: str
    person: int
    workers: tuple[int, ...]
    #: What the person is due and the places here don't show.
    place: Place | None = None


@dataclass
class _FileAmount:
    """A file amount that goes on beside the rules, before any own benefit."""

    person: int
    kind: str
    role: str
    dollars: Fraction
    worker: int | None
    reason: str
    #: The last month by age, death or a recovery, and that of the worker.
    last: float
    with_worker: float
    over: bool = False
    #: Why nobody knows any more whether it goes on.
    refused: str | None = None

    def runs(self, now: int) -> bool:
        return not self.over and now <= min(self.last, self.with_worker)


# One group


class _Terms(NamedTuple):
    """What holds for every group of one call."""

    lives: Lives
    opening: Opening
    ask: NewRecords
    law_name: str
    law: SSAParameters
    increases: dict[int, Fraction]
    after: int
    last: int


class _Group:
    """The people of one group and their children, month by month."""

    def __init__(self, members: Iterable[int], terms: _Terms):
        self.terms, lives = terms, terms.lives
        self.law, self.increases = terms.law, terms.increases
        self.members = sorted(members)
        inside = set(self.members)
        kids = {k for one in inside for k in lives.children.get(one, ())}
        self.scope = sorted(inside | kids)
        self.people = {one: lives.people[one] for one in self.scope}
        for person in self.people.values():
            if person.departure is not None and person.departure <= terms.last:
                raise JoinedRunError(
                    "DEPARTURE_NOT_BUILT",
                    "somebody leaves, and payments abroad aren't built",
                )
        self.dates = {
            one: dates_of(self.people[one], self.law, terms.after)
            for one in self.members
        }
        self.void: dict[int, set[int]] = {}
        self.records: dict[int, _Record] = {}
        self.pending: dict[int, _Record] = {}
        #: Rights that are skipped while that worker lives, and the pairs of
        #: a worker and a person, with whether the worker lived, that had a
        #: right in December 2024.
        self.closed: set[tuple[int, int]] = set()
        self.stood: set[tuple[int, int, bool]] = set()
        #: Spouses by the file, who have claimed that benefit.
        self.in_file: set[tuple[int, int]] = set()
        self.past = Past({}, {}, {}, {})
        #: For whoever is married again: how long each record could pay.
        self.trackers: dict[int, tuple[Past, Past]] = {}
        self.decided: set[tuple] = set()
        self.declined: set[tuple] = set()
        #: Since when and why records and people are refused to the end.
        self.stuck_records: dict[int, tuple[int, str]] = {}
        self.stuck_people: dict[int, tuple[int, str]] = {}
        self.held: dict[tuple[int, int], tuple[Place, bool]] = {}
        self.last_own: dict[int, Fraction | str] = {}
        self.touched: dict[tuple[str, int], int] = {}
        self.colas: dict[tuple[int, int], tuple[Fraction, ...]] = {}
        self.amounts: list[tuple] = []
        self.months: list[tuple] = []
        self._open_records()
        self.files = [
            amount
            for one in self.scope
            for row in terms.opening.rows("file_amounts", one)
            if self._is_mine(row)
            for amount in [self._file_amount(row)]
        ]

    # The start

    def _open_records(self) -> None:
        opening = self.terms.opening
        for one in self.members:
            for row in opening.rows("records", one):
                spell = self.dates[one].spell(START)
                kind = FamilyKind(row["kind"])
                disabled = kind is FamilyKind.DISABILITY
                young = START < self.dates[one].full_age
                alive = self.people[one].lives(START)
                if (disabled and spell is None and young) or alive == (
                    kind is FamilyKind.SURVIVOR
                ):
                    raise JoinedRunError(
                        "OPENING_DISAGREES",
                        "the book has no such disability or death",
                    )
                self.records[one] = _Record(
                    one,
                    event=kind,
                    first=row["first_month"],
                    row=dict(row),
                    last=spell.last if disabled and spell else None,
                )
            for row in opening.rows("closed_rights", one):
                self.closed.add((one, row["person_id"]))

    def _is_mine(self, row: Mapping) -> bool:
        """A child's amount goes with its parents' records."""
        one, lives = row["person_id"], self.terms.lives
        if row["role"] == "child" and row["kind"] != "own":
            for parent in self.people[one].parents:
                if parent in lives.people:
                    return parent in self.dates
        return one in self.dates

    def _last_paid(self, worker: int) -> float:
        """The last month of a worker's own benefit that is known now."""
        person = self.terms.lives.people.get(worker)
        if person is None:
            raise JoinedRunError(
                "UNKNOWN_PERSON", "the worker of a file amount isn't there"
            )
        months = [inf if person.death is None else person.death - 1]
        spell = dates_of(person, self.law, self.terms.after).spell(START)
        if spell is not None and spell.last is not None:
            months.append(spell.last)
        return min(months)

    def _file_amount(self, row: Mapping) -> _FileAmount:
        person, worker = self.people[row["person_id"]], row["worker_id"]
        last = [inf if row["last_month"] is None else row["last_month"]]
        if person.death is not None:
            last.append(person.death - 1)
        with_worker = inf
        if row["kind"] == "dependents":
            if worker is None and row["role"] in ("adult", "carer"):
                spouses = [
                    m.spouse for m in person.marriages if m.in_force(START)
                ]
                # A spouse without a row can still die.
                gone = [m for m in person.alone if m > START]
                with_worker = min([inf, *(m - 1 for m in gone)])
                worker = spouses[0] if spouses else None
            if worker is not None:
                with_worker = min(with_worker, self._last_paid(worker))
        elif row["kind"] == "own" and person.id in self.dates:
            kind = _OWN_KIND.get(row["reason"])
            spell = self.dates[person.id].spell(START)
            if kind == "disability" and spell and spell.last is not None:
                last.append(spell.last)
        return _FileAmount(
            person=person.id,
            kind=row["kind"],
            role=row["role"],
            dollars=exact_number(row["dollars"], "a file amount"),
            worker=person.id if row["kind"] == "own" else row["worker_id"],
            reason=row["reason"],
            last=min(last),
            with_worker=with_worker,
        )

    def _file_places(self) -> dict[tuple[int, int], Place]:
        """December's places by the file, and the months behind them."""
        found = {}
        for worker in self.members:
            for row in self.terms.opening.rows("places", worker):
                one = row["person_id"]
                if one not in self.people:
                    raise JoinedRunError(
                        "PLACE_OF_A_STRANGER",
                        "a place of somebody who was never married to the "
                        "worker and isn't a child",
                    )
                person, role = self.people[one], Role(row["role"])
                place = Place(worker, role, row["care_child_person_id"])
                widow, key = role in _WIDOWS, (worker, one)
                if role is Role.DIVORCED_SPOUSE:
                    self.past.care[key] = place.child is not None
                if (
                    widow
                    or (role in _SPOUSES and row["reduction_months"])
                    or (role in _SPOUSES and row["first_month"] is not None)
                ):
                    first = row["first_month"]
                    if first is None:
                        full = self._full_age(one, widow)
                        first = min(full - row["reduction_months"], START)
                    if role is not Role.SPOUSE_CHILD_IN_CARE:
                        months = list(range(first, START + 1))
                        self.past.had[(*key, widow)] = months
                        reduction = reduction_months(
                            person, widow, months, self._full_age(one, False)
                        )
                        care = self.past.care.get(key, False)
                        place = place._replace(start=Start(reduction, care))
                if role in _SPOUSES:
                    self.in_file.add(key)
                if role is not Role.CHILD:
                    self.past.used[one] = place
                found[key] = place
        return found

    def _full_age(self, one: int, widow: bool) -> int:
        person = self.people[one]
        if widow:
            period = widow_reduction_period_months(person.birth)
            return person.born + _AGE_60 + period
        return self.dates[one].full_age

    # The records of a month

    def _touch(self, rule: str, person: int, now: int) -> None:
        self.touched.setdefault((rule, person), now)

    def _new(self, one: int, event: str, now: int) -> dict | str:
        found = self.terms.ask.new(one, event, now)
        if isinstance(found, str):
            if not found:
                raise JoinedRunError("WRONG_RECORD", "a text without words")
            return found
        return _checked_record(found, self.people[one], event, now)

    def _put(self, one: int, event: str, now: int, found: dict | str) -> None:
        """Start a record with an answer, or a refusal."""
        kind = _EVENTS[event]
        spell = self.dates[one].spell(now) if event == "award" else None
        last = spell.last if spell else None
        if isinstance(found, dict):
            first = found["first_month"]
            record = _Record(one, kind, first, found, last=last)
        else:
            record = _Record(one, kind, now, None, reason=found, last=last)
        self.pending[one] = record

    def _own_file_amount(self, one: int, now: int) -> _FileAmount | None:
        for amount in self.files:
            if (amount.person, amount.kind) == (one, "own"):
                return amount if amount.runs(now) else None
        return None

    def _events(self, now: int) -> None:
        """Ask for the records of this month's awards, claims and deaths."""
        for one in self.members:
            person, dates = self.people[one], self.dates[one]
            record = self.records.get(one)
            running = (
                record is not None
                and not (record.ended or record.unclaimed)
                and (record.last is None or now <= record.last)
            )
            if person.death == now:
                self._death(person, record if running else None, now)
                continue
            late = now in dates.late_awards
            spell = dates.spell(now)
            if late or (spell is not None and spell.award == now):
                found = (
                    AWARD_AT_FULL_AGE if late else self._new(one, "award", now)
                )
                file = self._own_file_amount(one, now)
                if found in NOBODY:
                    self.void.setdefault(one, set()).add(now)
                    dates = dates_of(
                        *(person, self.law, self.terms.after, self.void[one])
                    )
                    claim = dates.claim
                    if claim is not None and claim < now:
                        # It has come and was asked about, or the disability
                        # stood in its way until now.
                        claim = None if running else now
                    dates = dates._replace(claim=claim)
                    self.dates[one] = dates
                elif isinstance(found, dict):
                    self._put(one, "award", now, found)
                    if file:
                        file.over = True
                elif file:
                    file.refused = file.refused or found
                elif running:
                    record.reason = record.reason or found
                else:
                    self._put(one, "award", now, found)
            if (
                dates.claim == now
                and not running
                and one not in self.pending
                and not self._own_file_amount(one, now)
            ):
                found = self._new(one, "claim", now)
                if found not in NOBODY:
                    self._put(one, "claim", now, found)

    def _death(self, person: Person, record: _Record | None, now: int) -> None:
        one = person.id
        self.pending.pop(one, None)
        if any(
            (a.person, a.kind) == (one, "own") and a.runs(now - 1)
            for a in self.files
        ):
            self._put(one, "death", now, LATE_WORKER_WITHOUT_RECORD)
            return
        if record is not None and record.row is not None:
            spells = self.dates[one].spells
            recovered = (
                record.last is not None
                and bool(spells)
                and any(s.end is not None and s.end <= now for s in spells)
            )
            if not recovered:
                return
        found = self._new(one, "death", now)
        if found not in NOBODY:
            self._put(one, "death", now, found)
        elif one in self.records:
            self.records[one].ended = True

    def _january(self, now: int) -> None:
        """Ask about the record of everybody who lived in December."""
        year = now // 12 - 1
        for one in self.members:
            person = self.people[one]
            for record in (self.records.get(one), self.pending.get(one)):
                if (
                    record is None
                    or record.row is None
                    or record.reason is not None
                    or record.ended
                    or (record.last is not None and record.last < now)
                    or not person.lives(now - 1)
                ):
                    continue
                found = self.terms.ask.january(dict(record.row), year)
                if isinstance(found, str):
                    if not found:
                        raise JoinedRunError(
                            "WRONG_RECORD", "a text without words"
                        )
                    record.reason = found
                    continue
                fixed = ("eligibility_dimes", "aime")
                if (
                    not isinstance(found, Mapping)
                    or found.keys() != record.row.keys()
                    or any(
                        found[name] != cell
                        for name, cell in record.row.items()
                        if name not in fixed
                    )
                ):
                    raise JoinedRunError(
                        "WRONG_RECORD",
                        "January changes more than an amount and an average",
                    )
                dimes, average = (found[name] for name in fixed)
                record.row |= {
                    "eligibility_dimes": plain_int(dimes, "an amount"),
                    "aime": (
                        None
                        if average is None
                        else plain_int(average, "an average")
                    ),
                }
                if _below_zero(record.row):
                    raise JoinedRunError(
                        "WRONG_RECORD", "January gives an amount below 0"
                    )

    def _kinds(self, now: int) -> None:
        """What each record pays this month, if it pays."""
        for one, record in list(self.pending.items()):
            if record.first <= now:
                self.records[one] = self.pending.pop(one)
        for one, record in self.records.items():
            if record.ended:
                continue
            person = self.people[one]
            if not person.lives(now):
                record.kind = FamilyKind.SURVIVOR
            elif record.event is FamilyKind.DISABILITY:
                if record.last is not None and now > record.last:
                    record.ended = True
                elif now >= self.dates[one].full_age:
                    record.kind = FamilyKind.RETIREMENT
                else:
                    record.kind = FamilyKind.DISABILITY
            else:
                record.kind = record.event
            if record.row is not None and not record.ended:
                record.row["kind"] = record.kind.value

    def _colas(self, eligible: int, now: int) -> tuple[Fraction, ...]:
        """The increases since first eligibility, as the payment rules take
        them: a built-in dict, whatever mapping the caller has."""
        key = eligible, (now + 1) // 12
        if key not in self.colas:
            years = range(eligible, key[1])
            lacking = [year for year in years if year not in self.increases]
            if lacking:
                raise JoinedRunError(
                    "INCREASE_MISSING", f"none for December of {lacking[0]}"
                )
            self.colas[key] = applicable_cola_percents(
                eligible,
                year_month(now),
                {year: self.increases[year] for year in years},
            )
        return self.colas[key]

    def _state(
        self, worker: int, now: int
    ) -> tuple[RecordState, Fraction | None]:
        record, person = self.records[worker], self.people[worker]
        row = record.row
        credits = _credits_at(row, person, now)
        made_from = (
            *(record.kind, row["eligibility_dimes"], row["aime"], credits),
            self._colas(row["eligibility_year"], now),
        )
        if record.known[0] != made_from:
            try:
                state = _state_of(
                    *(row, person, record.kind, now, self.law, made_from[-1])
                )
            except InvalidFamilyInput as error:
                raise JoinedRunError("WRONG_RECORD", str(error)) from error
            record.known = made_from, state
        return record.known[1]

    # Who is on which record

    def _kind(self, worker: int) -> FamilyKind | None:
        record = self.records.get(worker)
        return record.kind if record is not None and record.pays else None

    def _unknown(self, worker: int) -> str | None:
        """Why nobody knows the amount behind a record, if so."""
        record = self.records.get(worker)
        return record.reason if record is not None and record.pays else None

    def _filed(self, person: Person, now: int, worker: int) -> bool:
        """Whether a spouse's benefit has been claimed.

        A claim counts for the own benefit and for that of a spouse.
        """
        dates = self.dates[person.id]
        if (worker, person.id) in self.in_file:
            return True
        if now < dates.at_62:
            return False
        return self._claimed(person, now)

    def _claimed(self, person: Person, now: int) -> bool:
        dates, record = self.dates[person.id], self.records.get(person.id)
        return (
            person.plan in ("file", "never")
            or (dates.claim is not None and dates.claim <= now)
            or (dates.converts and dates.full_age <= now)
            or (
                record is not None
                and record.kind is FamilyKind.RETIREMENT
                and record.pays
                and record.row is not None
                and record.row["basis"] == "file"
            )
        )

    def care_child(self, one: int, other: int, now: int) -> int | None:
        """The youngest child under 16 of these two people."""
        shared = [
            child
            for child in self.terms.lives.couples.get(
                frozenset((one, other)), ()
            )
            if self.people[child].lives(now)
            and now - self.people[child].born < _AGE_16
            and not self.people[child].has_married(now)
        ]
        return max(
            shared, key=lambda c: (self.people[c].born, -c), default=None
        )

    def _adult_role(
        self,
        person: Person,
        worker: Person,
        link: Marriage,
        child: int | None,
        now: int,
    ) -> Role | None:
        """The first benefit of 42 U.S.C. 402(b), (c), (e), (f), (g)."""
        length = married_for(person, link, now)
        long_enough = link.ended != "divorce" or length.joined >= _TEN_YEARS
        if link.in_force(now):
            if child is not None:
                return Role.SPOUSE_CHILD_IN_CARE
            return Role.SPOUSE if self._filed(person, now, worker.id) else None
        if worker.lives(now):
            if long_enough and self._filed(person, now, worker.id):
                return Role.DIVORCED_SPOUSE
            return None
        row = self.records[worker.id].row
        # A currently insured worker leaves nothing but care, 402(e)(1).
        fully = row is None or row["insured"] == "fully"
        if now - person.born >= _AGE_60 and fully:
            if link.ended == "death":
                return Role.WIDOW
            if long_enough:
                return Role.SURVIVING_DIVORCED_SPOUSE
            if length.longest >= _TEN_YEARS:
                # An earlier marriage to the same worker gives that benefit.
                return None
        # 416(d)(3) asks for no length of marriage, so it goes on after 60.
        return Role.MOTHER_FATHER if child is not None else None

    def _options(
        self, person: Person, now: int, *, all_: bool = False
    ) -> list[Place]:
        """What the person's marriages give, in the order to try.

        Without those that are closed or were given up, unless ``all_``.
        """
        found = []
        for link in marriages_to_try(person, now):
            worker = link.spouse
            if self._kind(worker) is None:
                continue
            child = self.care_child(person.id, worker, now)
            role = self._adult_role(
                person, self.people[worker], link, child, now
            )
            if role is None:
                continue
            place = Place(worker, role, child)
            if all_ or not self._is_shut(place, person.id, now):
                found.append(place)
        return found

    def _choice(self, place: Place, one: int, now: int) -> tuple:
        """What counts as one benefit when the larger amount is chosen."""
        alive = self.people[place.worker].lives(now)
        return place.worker, one, alive, place.role in _WIDOWS

    def _is_shut(self, place: Place, one: int, now: int) -> bool:
        pair = place.worker, one
        files = [
            a
            for a in self.files
            if a.person == one and a.kind != "own" and a.runs(now)
        ]
        if self.people[place.worker].lives(now):
            if pair in self.closed:
                self._touch(NOTHING_BEYOND_THE_FILE, one, now)
                return True
            if any(a.worker == place.worker for a in files):
                return True
        # Once the larger file amount has ended, nothing stands in the way.
        return bool(files) and self._choice(place, one, now) in self.declined

    def _start_of(
        self, person: Person, place: Place, past: Past, now: int
    ) -> Start:
        """Adds this month to the ``past`` of a benefit.

        A wife's or husband's benefit is the same one after a divorce,
        402(b)(1) and (c)(1). A widow's or widower's is another. A spouse's
        month with the worker's child in care isn't reduced and doesn't
        count, 402(q)(5)(A)(ii) and (7)(B). The payment rules ask besides if
        there was one in the first month as a divorced spouse.
        """
        widow, care = place.role in _WIDOWS, place.child is not None
        key, first = (place.worker, person.id), False
        if place.role is Role.DIVORCED_SPOUSE:
            first = past.care.setdefault(key, care)
        if care and not widow:
            return Start(0, first)
        months = past.had.setdefault((*key, widow), [])
        months.append(now)
        full = self.dates[person.id].full_age
        return Start(reduction_months(person, widow, months, full), first)

    def _beneficiary(
        self, place: Place, person: Person, now: int, *, alone: bool = False
    ) -> Beneficiary:
        """One person on a record, with only the facts that the role takes."""
        facts, role, start = {}, place.role, place.start
        own = None
        if self._kind(person.id) is not None and not self._unknown(person.id):
            own = _own_benefit(self._state(person.id, now)[0])
        care = str(place.child) if place.child is not None else False
        if role in _WIDOWS:
            facts["reduction_period_months"] = widow_reduction_period_months(
                person.birth
            )
            facts["original_benefit_basis"] = self._state(place.worker, now)[1]
            facts["child_in_care"] = care
        elif role is Role.DIVORCED_SPOUSE:
            facts["child_in_care"] = care
            facts["first_entitlement_child_in_care"] = start.child_in_care
        if own is not None and role in (Role.SPOUSE, Role.DIVORCED_SPOUSE):
            facts["own_benefit_first"] = self._own_first(place, person.id)
        return Beneficiary(
            beneficiary_id=str(person.id),
            role=role,
            reduction_months=start.reduction,
            own_benefit=own,
            birth_year=person.cohort,
            **facts,
        )

    def _own_first(self, place: Place, one: int) -> bool:
        """Whether the own benefit came first, or both at once.

        The file doesn't say it, and its amounts are fitted as if it had.
        """
        record = self.records[one]
        months = self.past.had.get((place.worker, one, False))
        return (
            record.row["basis"] == "file"
            or not months
            or record.first <= months[0]
        )

    def _alone(self, place: Place, person: Person, now: int) -> object | None:
        """The person's row if nobody else were on this record, or None."""
        if (
            self._kind(place.worker) is None
            or self._unknown(place.worker)
            or self._unknown(person.id)
        ):
            return None
        try:
            result = family_benefits(
                self._state(place.worker, now)[0],
                [self._beneficiary(place, person, now)],
                payment_month=year_month(now),
                params=self.law,
                standalone=True,
            )
        except FamilyConfigurationUnsupported:
            return None
        return result.beneficiaries[0]

    def _entitled(self, person: Person, place: Place, now: int) -> bool:
        """Whether the payment rules call the person entitled on this record.

        Only the person's own benefit can rule that out, 402(b)(1)(D),
        (e)(1)(D) and (g)(1)(C). A record that is refused counts as one that
        pays: then the month's own call refuses the family.
        """
        if self._kind(person.id) is None:
            return True
        row = self._alone(place._replace(child=None), person, now)
        return row is None or row.entitled

    def _pick(
        self,
        person: Person,
        options: list[Place],
        used: Place | None,
        now: int,
    ) -> tuple[Place | None, bool]:
        """The record that a person uses, and whether that change isn't
        covered: ``pick_record`` of ``price.py``.

        A current spouse leaves no choice. Among former spouses it's the
        latest marriage's on which the person is entitled, and that one stays
        as long as it pays. When it stops, an earlier marriage may pay
        instead. That is covered only in the month in which the person's own
        benefit starts.
        """
        if not options or options[0].role in _MARRIED:
            return next(iter(options), None), False
        paying = [o for o in options if self._entitled(person, o, now)]
        kept = next((o for o in options if used and used[:2] == o[:2]), None)
        if kept in paying:
            return kept, False
        own_starts = self._claimed(person, now) and not self._claimed(
            person, now - 1
        )
        earlier = options[options.index(kept) + 1 :] if kept else []
        uncovered = not own_starts and any(o in paying for o in earlier)
        return next(iter(paying), None), uncovered

    def _places(
        self, now: int, past: Past
    ) -> tuple[dict[tuple[int, int], Place], Past]:
        """The month's places by (worker, person), given what came before."""
        places, used, open_ = {}, {}, {}
        for one in self.scope:
            person = self.people[one]
            if not person.lives(now):
                continue
            kind = self._kind(one)
            if kind is not None:
                places[one, one] = Place(one, kind)
            if person.is_child(now):
                for parent in person.parents:
                    place = Place(parent, Role.CHILD)
                    if self._kind(parent) and not self._is_shut(
                        place, one, now
                    ):
                        places[parent, one] = place
            if one not in self.dates:
                continue
            options = self._options(person, now)
            if kind is FamilyKind.DISABILITY:
                # Only a spouse's place of the file goes on beside it.
                options = [
                    o
                    for o in options
                    if (o.worker, one) in self.in_file
                    and self.people[o.worker].lives(now)
                ]
                if not options:
                    continue
            before = past.used.get(one)
            place, uncovered = self._pick(person, options, before, now)
            if place:
                start = self._start_of(person, place, past, now)
                place = used[one] = place._replace(start=start)
            stays = past.open_.get(one, before if uncovered else None)
            if stays and options and options[0].role not in _MARRIED:
                # The family is refused, and nobody moves to another record.
                same = [o for o in options if stays[:2] == o[:2]] or options
                place = open_[one] = same[0]._replace(start=stays.start)
            if place:
                places[place.worker, one] = place
        return places, past._replace(used=used, open_=open_)

    # What the rules here can't pay

    def _disability_began(self, person: Person) -> int | None:
        """When the last disability began, insured for a benefit or not."""
        return person.periods[-1].start if person.periods else None

    def _disabled_in_time(self, person: Person, worker: Person) -> bool:
        """402(e)(4) and (f)(4): within 84 months after the worker's death.

        They count from the last month with their child in care if that is
        later, because of the mother's or father's benefit.
        """
        began = self._disability_began(person)
        if began is None or worker.death is None:
            return began is not None
        cared = (
            now
            for now in range(began, worker.death - 1, -1)
            if self.care_child(person.id, worker.id, now) is not None
        )
        return began <= next(cared, worker.death) + _SEVEN_YEARS

    def _without_late_wedding(self, person: Person, now: int) -> Person:
        """The person as a widow or widower, if this month's marriage came
        late: 402(e)(3) and (f)(3).

        That's a wedding from 60 on, or from 50 on if disabled by then and in
        time for a benefit on that record. For the law it never happened. The
        person is the same one if no record is left as it was.
        """
        current = next((m for m in person.marriages if m.in_force(now)), None)
        if current is None:
            return person
        age = current.start - person.born
        began = self._disability_began(person)

        def came_late(worker: int) -> bool:
            return age >= _AGE_60 or (
                age >= _AGE_50
                and began is not None
                and began <= current.start
                and self._disabled_in_time(person, self.people[worker])
            )

        kept = tuple(
            link
            for link in person.marriages
            if link is not current and came_late(link.spouse)
        )
        return replace(person, marriages=kept) if kept else person

    def _offers(
        self, person: Person, now: int
    ) -> Iterator[tuple[Place, Fraction | None]]:
        """What the records of a spouse or former ones could give somebody
        who is disabled. None: nobody knows the amount.

        Not rounded, and not reduced for age, except for widows and widowers
        under 60: half of a living worker's amount, 402(b) and (c); 75
        percent of a dead one's for the parent of a child under 16, 402(g);
        and for a widow or widower the whole amount with the worker's
        credits, 402(e) and (f), or 71.5 percent of it under 60, 402(q)(1)
        and (6), if disabled in time.
        """
        age = now - person.born
        for link in marriages_to_try(person, now):
            worker, married = self.people[link.spouse], link.in_force(now)
            if self._kind(worker.id) is None:
                continue
            full = credited = None
            if self._unknown(worker.id) is None:
                state, credited = self._state(worker.id, now)
                full, credited = state.pia, credited or state.pia
            child = self.care_child(person.id, worker.id, now)
            long_enough = (
                link.ended != "divorce"
                or married
                or married_for(person, link, now).joined >= _TEN_YEARS
            )

            def offer(
                role: Role, share: Fraction, amount: Fraction | None
            ) -> tuple[Place, Fraction | None]:
                value = None if amount is None else amount * share
                return Place(worker.id, role, child), value  # noqa: B023

            if worker.lives(now):
                if married and child is not None:
                    role = Role.SPOUSE_CHILD_IN_CARE
                    yield offer(role, Fraction(1, 2), full)
                elif long_enough and age >= _AGE_62:
                    role = Role.SPOUSE if married else Role.DIVORCED_SPOUSE
                    yield offer(role, Fraction(1, 2), full)
                continue
            if child is not None:
                yield offer(Role.MOTHER_FATHER, Fraction(3, 4), full)
            row = self.records[worker.id].row
            if not long_enough or (row and row["insured"] != "fully"):
                continue
            widowed = link.ended == "death"
            if age >= _AGE_60:
                role = (
                    Role.WIDOW if widowed else Role.SURVIVING_DIVORCED_SPOUSE
                )
                yield offer(role, Fraction(1), credited)
            elif age >= _AGE_50 and self._disabled_in_time(person, worker):
                role = (
                    Role.DISABLED_WIDOW
                    if widowed
                    else Role.DISABLED_SURVIVING_DIVORCED_SPOUSE
                )
                yield offer(role, Fraction(715, 1000), credited)

    def _disabled_uninsured(self, person: Person, now: int) -> bool:
        """Under full retirement age, disabled, and not insured for it.

        No claim plan counts during a disability. ``cover.py`` names these
        people like other disabled ones, with an own amount of 0.
        """
        void = self.void.get(person.id, ())
        return now < self.dates[person.id].full_age and any(
            p.award in void
            and p.award <= now
            and (p.end is None or now < p.end)
            for p in person.periods
        )

    def _uninsured_offers(self, person: Person, now: int) -> list[Place]:
        """What another's record could give somebody without an own benefit
        during a disability."""
        if not self._disabled_uninsured(person, now):
            return []
        offers = self._offers(person, now)
        return [place for place, amount in offers if amount != 0]

    def _more_offers(self, person: Person, now: int) -> dict[int, Place]:
        """By worker, what is above a disabled person's own amount."""
        if self._unknown(person.id):
            return {}
        own = self._state(person.id, now)[0].pia
        return {
            place.worker: place
            for place, amount in self._offers(person, now)
            if amount is None or amount > own
        }

    def _stepparents(self, child: Person, now: int) -> set[int]:
        """416(e): a parent's spouses who are paid, or dead and insured."""
        if not child.is_child(now):
            return set()
        return {
            link.spouse
            for parent in child.parents
            if parent in self.dates
            for link in self.people[parent].marriages
            if link.spouse not in child.parents
            and _still_tied(link, now)
            and (link.end is None or child.born < link.end)
            and self._kind(link.spouse) is not None
        }

    def _brief(self, person: Person, place: Place, now: int) -> bool:
        """416(b), (c), (f) and (g): married too shortly for this benefit.

        A child together is enough. Not asked: benefits that the person had
        or could have had before the wedding, an adoption, an accident, and a
        second wedding of the same two, 416(k).
        """
        link = next(
            (
                m
                for m in marriages_to_try(person, now)
                if m.spouse == place.worker
            ),
            None,
        )
        if link is None:
            return False
        length = married_for(person, link, now).this
        if place.role in _MARRIED:
            brief, then = length < _ONE_YEAR, now
        elif link.ended == "death":
            brief, then = length < _NINE_MONTHS, link.end
        else:
            return False
        couple = frozenset((person.id, place.worker))
        return brief and not any(
            self.people[child].since <= then
            for child in self.terms.lives.couples.get(couple, ())
        )

    def _unpaid_former(self, person: Person, now: int) -> list[int]:
        """402(b)(4)(A) and (c)(4)(A): former spouses who are 62, divorced
        for two years, and haven't claimed."""
        paid = (
            self._claimed(person, now)
            or self._kind(person.id)
            or self._disabled_uninsured(person, now)
        )
        if (
            now < self.dates[person.id].at_62
            or not paid
            or person.is_married(now)
        ):
            return []
        found, ends = [], {}
        for link in marriages_to_try(person, now):
            worker = self.people[link.spouse]
            # The latest comes first. A later marriage to the same worker
            # starts the two years again, 20 CFR 404.331(f).
            last = ends.setdefault(worker.id, link.end)
            if (
                link.ended == "divorce"
                and worker.lives(now)
                and married_for(person, link, now).joined >= _TEN_YEARS
                and now - last >= _TWO_YEARS
                and now - worker.born >= _AGE_62
                and not self._claimed(worker, now)
                and self._kind(worker.id) is None
                and self._own_file_amount(worker.id, now) is None
                and worker.id not in found
            ):
                found.append(worker.id)
        return found

    def _half_is_more(self, person: Person, worker: int, now: int) -> bool:
        """Whether half of what the worker would have is above the own one."""
        asked = getattr(self.terms.ask, "if_claimed", None)
        if asked is None or self._unknown(person.id):
            return True
        row = asked(worker, now)
        if isinstance(row, str):
            return row not in NOBODY
        own = Fraction(0)
        if self._kind(person.id) is not None:
            own = self._state(person.id, now)[0].pia
        state, _ = _state_of(
            dict(row) | {"reduction_months": 0, "credit_months": 0},
            self.people[worker],
            FamilyKind.RETIREMENT,
            now,
            self.law,
            self._colas(row["eligibility_year"], now),
        )
        return state.pia / 2 > own

    def _largest(
        self, person: Person, options: list[Place], past: Past, now: int
    ) -> tuple[float, Place | None]:
        """402(k)(2)(B): the most that one of these records pays.

        ``past`` keeps the months in which each record could pay, used or
        not. We assume that the reduction for age counts from the first of
        them. A record that is refused pays without end. Of two marriages to
        the same person the later one counts.
        """
        best: tuple[float, Place | None] = (0, None)
        for place in {place.worker: place for place in options[::-1]}.values():
            start = self._start_of(person, place, past, now)
            dollars = self._dollars(person, place._replace(start=start), now)
            if dollars > best[0]:
                best = dollars, place
        return best

    def _dollars(self, person: Person, place: Place, now: int) -> float:
        """What this record alone pays the person besides the own benefit."""
        rows = [self._alone(way, person, now) for way in ways_to_pay(place)]
        if None in rows:
            return inf
        return max(row.whole_dollar_auxiliary for row in rows)

    def _other_records(
        self,
        person: Person,
        places: Mapping[tuple[int, int], Place],
        now: int,
    ) -> Iterator[_Finding]:
        """Reasons 6 and 7 of ``cover.py``, for whoever has married twice."""
        one = person.id
        if one not in self.trackers:
            self.trackers[one] = self.past.copy(), self.past.copy()
        law, widowed = self.trackers[one]
        before = self._without_late_wedding(person, now)
        if self._kind(one) is FamilyKind.DISABILITY:
            # Only the own benefit is paid, and another reason is about that.
            now_more = self._more_offers(person, now)
            for worker, place in self._more_offers(before, now).items():
                if (
                    worker not in now_more
                    and not self.people[worker].lives(now)
                    and self._is_new(worker, one, now)
                ):
                    yield _Finding(
                        MARRIED_AGAIN_AFTER_60, one, (worker,), place
                    )
            return
        options = self._options(person, now)
        everything = self._options(person, now, all_=True)
        others = [
            place
            for place in self._options(before, now)
            if place.role in _WIDOWS
            and place not in everything
            and self._is_new(place.worker, one, now)
        ]
        here = [
            self._dollars(person, place, now)
            for (worker, who), place in places.items()
            if who == one != worker and place.role is not Role.CHILD
        ]
        most, _ = self._largest(person, options, law, now)
        late, best = self._largest(person, options + others, widowed, now)
        if one in self.past.open_:
            return  # Refused already, so there's no amount to compare.
        if most != sum(here) and any(
            self._is_new(place.worker, one, now) for place in options
        ):
            workers = tuple(place.worker for place in options)
            yield _Finding(TWO_FORMER_SPOUSES, one, workers)
        if late != most and others:
            place = best if best in others else others[0]
            workers = (place.worker, *(o.worker for o in options))
            yield _Finding(MARRIED_AGAIN_AFTER_60, one, workers, place)

    def _is_new(self, worker: int, one: int, now: int) -> bool:
        """Whether this right didn't stand in December 2024."""
        alive = self.people[worker].lives(now)
        return (worker, one, alive) not in self.stood

    def _findings(
        self, places: Mapping[tuple[int, int], Place], now: int
    ) -> Iterator[_Finding]:
        """The reasons of :data:`TO_THE_END` that hold this month."""
        for one in self.scope:
            person = self.people[one]
            if not person.lives(now):
                continue
            for worker in sorted(self._stepparents(person, now)):
                if self._is_new(worker, one, now):
                    place = Place(worker, Role.CHILD)
                    yield _Finding(STEPCHILD, one, (worker,), place)
            if one not in self.dates:
                continue
            if len(person.marriages) > 1 and one not in self.stuck_people:
                yield from self._other_records(person, places, now)
            if self._kind(one) is FamilyKind.DISABILITY:
                for worker, place in self._more_offers(person, now).items():
                    if self._is_new(worker, one, now):
                        yield _Finding(
                            *(DISABLED_ON_ANOTHER_RECORD, one),
                            *((worker,), place),
                        )
            for place in self._uninsured_offers(person, now):
                if self._is_new(place.worker, one, now):
                    yield _Finding(
                        *(DISABLED_ON_ANOTHER_RECORD, one),
                        *((place.worker,), place),
                    )
            for worker in self._unpaid_former(person, now):
                if self._is_new(worker, one, now) and self._half_is_more(
                    person, worker, now
                ):
                    place = Place(worker, Role.DIVORCED_SPOUSE)
                    yield _Finding(
                        DIVORCED_WORKER_UNPAID, one, (worker,), place
                    )
        for (worker, one), place in places.items():
            if worker == one or not self._is_new(worker, one, now):
                continue
            if self._own_file_amount(one, now) is not None:
                yield _Finding(OWN_FILE_AMOUNT, one, (worker,))
            if place.role is not Role.CHILD and self._brief(
                self.people[one], place, now
            ):
                yield _Finding(MARRIED_BRIEFLY, one, (worker,))

    def _refuse_to_the_end(
        self, places: dict[tuple[int, int], Place], now: int
    ) -> None:
        """Note this month's reasons, and whom they reach from now on."""
        for pair, (place, alive) in list(self.held.items()):
            person = self.people[pair[1]]
            if (
                not person.lives(now)
                or self.people[pair[0]].lives(now) != alive
                or (place.role is Role.CHILD and not person.is_child(now))
            ):
                del self.held[pair]
            else:
                places.setdefault(pair, place)
        found: list[_Finding] = []
        for finding in list(self._findings(places, now)):
            place = finding.place
            if place is not None:
                pair = place.worker, finding.person
                places.setdefault(pair, place)
                alive = self.people[place.worker].lives(now)
                if self._unknown(place.worker) is None:
                    self.held[pair] = place, alive
                if self._kind(place.worker) is None:
                    self._unclaimed(place.worker, now)
            if any(self._unknown(w) is None for w in finding.workers):
                found.append(finding)
        members = {
            worker: people
            for worker, people in on_records(places).items()
            if self._unknown(worker) is None
        }
        for workers in linked(members):
            people = set().union(*(members[w] for w in workers))
            reasons = [
                (now, f.reason) for f in found if {*workers} & {*f.workers}
            ]
            reasons += [
                self.stuck_records[w]
                for w in workers
                if w in self.stuck_records
            ]
            reasons += [
                self.stuck_people[p] for p in people if p in self.stuck_people
            ]
            if reasons:
                first = min(reasons)
                for worker in workers:
                    self.stuck_records.setdefault(worker, first)
                for one in people:
                    self.stuck_people.setdefault(one, first)

    def _unclaimed(self, worker: int, now: int) -> None:
        """A record of somebody who hasn't claimed, for a refusal alone."""
        record = _Record(worker, FamilyKind.RETIREMENT, now, None)
        record.unclaimed, record.kind = True, FamilyKind.RETIREMENT
        self.records[worker] = record

    # The month's amounts

    def _asked(
        self, places: Mapping[tuple[int, int], Place]
    ) -> tuple[dict[int, set[int]], list[tuple[list[int], str | None]]]:
        """Who is on each record that can be priced, the records that go
        through together, and why these are refused before they do."""
        members: dict[int, set[int]] = {
            worker: set()
            for worker, record in self.records.items()
            if record.pays and record.reason is None
        }
        for worker, one in places:
            if worker in members:
                members[worker].add(one)
        found = []
        for workers in linked(members):
            people = set().union(*(members[w] for w in workers))
            stuck = [
                self.stuck_records[w]
                for w in workers
                if w in self.stuck_records
            ]
            # An own amount that nobody knows comes off here.
            own = [
                text
                for one in sorted(people)
                if (text := self._unknown(one)) is not None
            ]
            reason = min(stuck)[1] if stuck else next(iter(own), None)
            found.append((workers, reason))
        return members, found

    def _household(
        self,
        workers: list[int],
        members: Mapping[int, set[int]],
        places: Mapping[tuple[int, int], Place],
        now: int,
    ) -> dict[str, HouseholdRecord]:
        return {
            str(w): HouseholdRecord(
                str(w),
                self._state(w, now)[0],
                [
                    self._beneficiary(places[w, p], self.people[p], now)
                    for p in sorted(members[w] - {w})
                ],
            )
            for w in workers
        }

    def _trial(
        self, places: Mapping[tuple[int, int], Place], now: int
    ) -> dict[tuple[int, int], Fraction | str]:
        """The month's amounts, or reasons, without any record's history."""
        found: dict[tuple[int, int], Fraction | str] = {
            pair: self._unknown(pair[0]) or "" for pair in places
        }
        members, groups = self._asked(places)
        for workers, reason in groups:
            pairs = [(w, p) for w in workers for p in members[w]]
            if reason is None and pairs:
                try:
                    result = household_benefits(
                        self._household(workers, members, places, now),
                        payment_month=year_month(now),
                        params=self.law,
                    )
                except FamilyConfigurationUnsupported as error:
                    reason = error.reason.value
                else:
                    for key, benefits in result.records.items():
                        for row in benefits.beneficiaries:
                            pair = int(key), int(row.beneficiary_id)
                            found[pair] = row.auxiliary_payable
                        if benefits.worker_benefit is not None:
                            found[int(key), int(key)] = benefits.worker_benefit
            if reason is not None:
                found |= dict.fromkeys(pairs, reason)
        return found

    def _settle(self, now: int) -> dict[tuple[int, int], Place]:
        """The month's places, once the larger amounts have been chosen.

        Of a survivor's or dependent's file amount and a new place on
        another's record only the larger is paid, chosen in the first month.
        """
        while True:
            files: dict[int, list[_FileAmount]] = {}
            for amount in self.files:
                if amount.kind != "own" and amount.runs(now):
                    files.setdefault(amount.person, []).append(amount)
            past = self.past.copy() if files else self.past
            places, past = self._places(now, past)
            new = [
                (pair, choice)
                for pair, place in places.items()
                if pair[0] != pair[1] and pair[1] in files
                for choice in [self._choice(place, pair[1], now)]
                if choice not in self.decided
            ]
            declined = False
            trial = self._trial(places, now) if new else {}
            for (worker, one), choice in new:
                self.decided.add(choice)
                self._touch(LARGER_AMOUNT_ALONE, one, now)
                found, own = trial[worker, one], trial.get((one, one))
                if self._own_file_amount(one, now) is not None:
                    found = OWN_FILE_AMOUNT
                elif isinstance(own, str) and self._comes_off(one):
                    found = own
                if isinstance(found, str):
                    for amount in files[one]:
                        amount.refused = amount.refused or found
                    continue
                off = own if own and self._comes_off(one) else Fraction(0)
                running = sum(amount.dollars for amount in files[one]) - off
                if found >= running:
                    for amount in files[one]:
                        amount.over = True
                else:
                    self.declined.add(choice)
                    declined = True
            if not declined:
                self.past = past
                return places

    def _comes_off(self, one: int) -> bool:
        """Whether an own benefit comes off the file amount.

        One that the file has too is off it already.
        """
        record = self.records.get(one)
        return record is not None and record.pays and record.first > START

    def _protected(
        self, outcome: FamilyOutcome | None, workers: list[int], now: int
    ) -> bool:
        """Whether 403(a)(5) may protect a total that nobody has worked out.

        ``cut`` has the last month in which the maximum cut a record's
        benefits. If that is November and December is refused, the payment
        rules forget it, though benefits rise. Then all later months are in
        doubt in which somebody is on the record whose benefit a higher total
        could raise. A refused month counts as a cut for each of the records.
        """
        records = [self.records[w] for w in workers]
        if outcome is None or outcome.unsupported is not None:
            for record in records:
                if now % 12 == 11 and record.cut == now - 1:
                    record.doubt = True
                record.cut = now
            return False
        unknown = False
        for record in records:
            result = outcome.benefits.records[str(record.worker)]
            if result.family_maximum_binding:
                record.cut = now
            unknown |= record.doubt and any(
                b.subject_to_family_maximum for b in result.beneficiaries
            )
        return unknown

    def _price(
        self, places: Mapping[tuple[int, int], Place], now: int
    ) -> tuple[dict[tuple[int, int], Fraction | str], dict[int, str | None]]:
        """Each place's amount or reason, and each record's reason."""
        month = year_month(now)
        found: dict[tuple[int, int], Fraction | str] = {}
        why: dict[int, str | None] = {}
        for worker, record in self.records.items():
            stuck = self.stuck_records.get(worker)
            why[worker] = record.reason or (stuck[1] if stuck else None)
        for worker, one in places:
            if why[worker] is not None:
                found[worker, one] = why[worker]
        members, groups = self._asked(places)
        for workers, reason in groups:
            if any(w in self.stuck_records for w in workers):
                continue
            people = set().union(*(members[w] for w in workers))
            guards = {}
            for worker in workers:
                record = self.records[worker]
                if record.guard is None:
                    record.guard = SavingsClauseGuard(
                        month, earlier_months_unknown=False
                    )
                guards[str(worker)] = record.guard
            if reason is not None:
                for worker in workers:
                    self.records[worker].guard.skip(
                        month, pia=self._state(worker, now)[0].pia
                    )
                self._protected(None, workers, now)
                result: dict | str = reason
            else:
                outcome = household_month_outcome(
                    self._household(workers, members, places, now),
                    payment_month=month,
                    params=self.law,
                    guards=guards,
                )
                unknown = self._protected(outcome, workers, now)
                if outcome.unsupported is None:
                    if people & self.past.open_.keys():
                        reason = RECORD_WOULD_CHANGE
                    elif unknown:
                        reason = PROTECTION_UNKNOWN
                result = answer(outcome, reason)
            for worker in workers:
                pairs = [(worker, one) for one in members[worker]]
                if isinstance(result, str):
                    found |= dict.fromkeys(pairs, result)
                    if pairs:
                        why[worker] = result
                else:
                    found |= {pair: result[pair] for pair in pairs}
        return found, why

    # File amounts

    def _advance_files(self, now: int) -> None:
        """What a new month changes in the file amounts, before the rules."""
        for one in self.members if now > START else ():
            record = self.records.get(one)
            if record is None or record.last is None or record.last != now - 1:
                continue
            # The last month of a disability benefit was the one before.
            running = [
                a
                for a in self.files
                if (a.person, a.kind != "own") == (one, True) and a.runs(now)
            ]
            own = self.last_own.get(one, Fraction(0))
            back = own if record.first <= START else Fraction(0)
            young = now - self.people[one].born < _AGE_60
            for amount in running:
                self._touch(ENDED_BENEFIT_BACK_ONTO_THE_FILE_AMOUNT, one, now)
                if (amount.kind, amount.role, young) == (
                    *("survivors", "adult"),
                    True,
                ):
                    amount.over = True
                elif isinstance(back, str):
                    amount.refused = amount.refused or back
                else:
                    amount.dollars += back
                    back = Fraction(0)
        for amount in self.files:
            person = self.people[amount.person]
            if (
                amount.kind != "own"
                and now > START
                and amount.runs(now)
                and any(m.start == now for m in person.marriages)
            ):
                raise JoinedRunError(
                    "WEDDING_WITH_A_FILE_AMOUNT",
                    "nobody knows what a wedding changes in a file amount",
                )
            if (
                not amount.over
                and now == amount.with_worker + 1
                and now <= amount.last
            ):
                self._touch(
                    FILE_AMOUNT_ENDS_WITH_THE_WORKER, amount.person, now
                )
            if now % 12 == 11:
                year = now // 12
                amount.dollars *= 1 + self.increases[year] / 100

    def _file_rows(
        self, found: Mapping[tuple[int, int], Fraction | str], now: int
    ) -> None:
        left: dict[int, Fraction] = {}
        for amount in self.files:
            if not amount.runs(now):
                continue
            one, reason = amount.person, amount.refused
            due = amount.dollars
            if amount.kind == "own":
                kind = _OWN_KIND.get(amount.reason, "unknown")
                spells = self.dates[one].spells if one in self.dates else ()
                if kind == "unknown" and any(
                    s.last is not None and START <= s.last < now
                    for s in spells
                ):
                    # Nobody knows how much of it was for the disability.
                    reason = reason or ENDED_DISABILITY_PERIOD
            elif amount.kind == "survivors":
                kind = "survivor"
            else:
                known = self.records.get(amount.worker)
                kind = known.kind.value if known and known.kind else "unknown"
            if amount.kind != "own" and self._comes_off(one):
                self._touch(OWN_BENEFIT_FIRST_OFF_THE_FILE_AMOUNT, one, now)
                own = found[one, one]
                if isinstance(own, str):
                    reason = reason or own
                else:
                    off = min(due, left.get(one, own))
                    left[one] = left.get(one, own) - off
                    due -= off
            self.amounts.append(
                (
                    *(self.terms.law_name, now, amount.worker, one, kind),
                    amount.role,
                    None if reason else int(10 * floor_dime(due)),
                    *("file", reason),
                )
            )

    # Month by month

    def _late_partners(self, now: int) -> None:
        """Survivors of 60 or over of a partner whom nobody knows."""
        for one in self.members if now > START else ():
            person = self.people[one]
            deaths = [m for m in person.alone if START < m <= now]
            if (
                not deaths
                or not person.lives(now)
                or now - person.born < _AGE_60
                or any(
                    m.in_force(now)
                    and m.start > deaths[-1]
                    and m.start - person.born < _AGE_60
                    for m in person.marriages
                )
            ):
                continue
            self._touch(WIDOW_CLAIMS_AT_ONCE, one, now)
            for amount in self.files:
                if (amount.person, amount.kind != "own") == (one, True):
                    amount.refused = amount.refused or LATE_PARTNER_UNKNOWN
            self.amounts.append(
                (
                    *(self.terms.law_name, now, None, one, "survivor"),
                    *(Role.WIDOW.value, None, "rules", LATE_PARTNER_UNKNOWN),
                )
            )

    def _first_places(self) -> dict[tuple[int, int], Place]:
        """December 2024: the file decides who is paid."""
        for one in self.members:
            person, dates = self.people[one], self.dates[one]
            if (
                not person.lives(START)
                or one in self.records
                or self._own_file_amount(one, START)
            ):
                continue
            spell = dates.spell(START)
            event, month = "claim", dates.claim
            if spell is not None:
                event, month = "award", spell.award
            if month is not None and month <= START:
                if self._new(one, event, month) not in NOBODY:
                    self._beyond(f"an own benefit after {_article(event)}")
                if spell is not None:
                    self.void[one] = {month}
                    self.dates[one] = dates_of(
                        *(person, self.law, self.terms.after, {month})
                    )
        of_file = self._file_places()
        for one in self.scope:
            person = self.people[one]
            if not person.lives(START):
                continue
            rights = self._stepparents(person, START)
            if person.is_child(START):
                rights |= {p for p in person.parents if self._kind(p)}
            if one in self.dates:
                before = self._without_late_wedding(person, START)
                for someone in (person, before):
                    options = self._options(someone, START, all_=True)
                    rights |= {o.worker for o in options}
                    if self._kind(one) is FamilyKind.DISABILITY:
                        offers = self._offers(someone, START)
                        rights |= {o.worker for o, _ in offers}
                rights |= {*self._unpaid_former(person, START)}
            self._stand(rights, one)
        for worker, one in (*of_file, *self.closed):
            self._stand({worker}, one)
        for amount in self.files:
            if amount.worker is not None and amount.worker in self.people:
                self._stand({amount.worker}, amount.person)

        while True:
            places, _ = self._places(START, self.past.copy())
            beyond = [
                (pair, place)
                for pair, place in places.items()
                if pair[0] != pair[1] and pair not in of_file
                # Without a right by the law there's nothing beyond the file.
                and self._entitled(self.people[pair[1]], place, START)
            ]
            for (worker, one), place in beyond:
                person = self.people[one]
                row = (self.records[one].row if self._kind(one) else None) or {
                    "first_disability_month": None
                }
                converted = self._kind(one) is FamilyKind.RETIREMENT and (
                    row["first_disability_month"] is not None
                )
                if place.role not in (*_MARRIED, Role.DIVORCED_SPOUSE) or not (
                    person.plan == "never" or converted
                ):
                    self._beyond("a benefit on another's record")
                self.closed.add((worker, one))
                self._touch(NOTHING_BEYOND_THE_FILE, one, START)
            if not beyond:
                break
        for (_, one), place in of_file.items():
            self.decided.add(self._choice(place, one, START))
        return places | of_file

    def _stand(self, workers: Iterable[int], one: int) -> None:
        for worker in workers:
            if worker in self.people:
                alive = self.people[worker].lives(START)
                self.stood.add((worker, one, alive))

    @staticmethod
    def _beyond(what: str) -> None:
        raise JoinedRunError(
            "RIGHT_BEYOND_THE_OPENING",
            f"the rules give {what} in December 2024, and no table has it",
        )

    def _month(self, now: int) -> None:
        self._advance_files(now)
        if now == START:
            self._kinds(now)
            places = self._first_places()
        else:
            if now % 12 == 0:
                self._january(now)
            self._events(now)
            self._kinds(now)
            places = self._settle(now)
            for (worker, one), place in places.items():
                new = worker != one and self._is_new(worker, one, now)
                if new and place.role in _WIDOWS:
                    self._touch(WIDOW_CLAIMS_AT_ONCE, one, now)
                if (
                    new
                    and place.role in (Role.SPOUSE, Role.DIVORCED_SPOUSE)
                    and self.people[one].plan == "never"
                ):
                    self._touch(NEVER_MEANS_NO_OWN_BENEFIT, one, now)
            self._refuse_to_the_end(places, now)
        found, why = self._price(places, now)
        law = self.terms.law_name
        on = dict.fromkeys(self.records, 0)
        for (worker, one), place in places.items():
            on[worker] += 1
            due = found[worker, one]
            known = not isinstance(due, str)
            self.amounts.append(
                (
                    *(law, now, worker, one),
                    *(self.records[worker].kind.value, place.name),
                    int(10 * due) if known else None,
                    *("rules", None if known else due),
                )
            )
            if worker == one:
                self.last_own[one] = due
        for worker, record in self.records.items():
            self.months.append(
                (law, worker, now, record.kind.value, on[worker], why[worker])
            )
            spells = self.dates[worker].spells
            for spell in spells if record.last is not None else ():
                if spell.last == record.last and spell.end < now <= spell.last:
                    self._touch(MONTHS_PAID_AFTER_RECOVERY, worker, now)
        self._late_partners(now)
        self._file_rows(found, now)

    def year(self, year: int) -> tuple[list, list, list, list]:
        """The rows of a year's four tables. Ask for each year in turn."""
        first = max(START, month_index(year, 1))
        self.amounts, self.months = [], []
        for now in range(first, min(self.terms.last, 12 * year + 11) + 1):
            self._month(now)
        rules = [
            (self.terms.law_name, rule, one, now)
            for (rule, one), now in self.touched.items()
            if now // 12 == year
        ]
        records = [
            tuple(record.row[name] for name in TABLES["records"])
            for record in self.records.values()
            if record.row is not None
        ]
        return self.amounts, self.months, rules, records


def price_group(
    people: Iterable[int],
    lives: Lives,
    opening: Opening,
    new_records: NewRecords,
    *,
    law_name: str,
    law: SSAParameters,
    increases: Mapping[int, object],
    months_paid_after_recovery: int,
    last: int,
) -> Iterator[GroupYear]:
    """What some groups are due, a calendar year at a time.

    ``people`` are the ids of one or more groups of :func:`record_groups`,
    ``increases`` comes from :func:`~.run_calendar.december_percents`, and
    ``last`` is the last month. The year 2024 has December alone. Each group
    is priced by itself, so its rows don't depend on the others.
    """
    ids = {plain_int(one, "person id") for one in people}
    for one in ids:
        _person(lives, one)
    lowest = sorted({lives.groups[one] for one in ids})
    if sum(len(lives.members[group]) for group in lowest) != len(ids):
        raise JoinedRunError("HALF_A_GROUP", "a group has more people")
    last = plain_int(last, "last month")
    if not START <= last <= lives.known_through:
        raise JoinedRunError(
            "OUTSIDE_THE_BOOK",
            f"the months run from {START} to {lives.known_through}",
        )
    after = plain_int(months_paid_after_recovery, "months after a recovery")
    if after < 0:
        raise JoinedRunError(
            "NOT_A_WHOLE_NUMBER", "months after a recovery must be 0 or more"
        )
    if not isinstance(law_name, str) or not law_name:
        raise JoinedRunError("NO_NAME", "a law needs a name")
    percents = {
        plain_int(year, "year"): percent(value)
        for year, value in increases.items()
    }
    lacking = [y for y in range(2024, (last + 1) // 12) if y not in percents]
    if lacking:
        raise JoinedRunError(
            "INCREASE_MISSING", f"none for December of {lacking[0]}"
        )
    opening._fits(lives)
    terms = _Terms(
        *(lives, opening, new_records, law_name, law, percents, after, last)
    )
    return _years([_Group(lives.members[g], terms) for g in lowest], terms)


def _years(groups: list[_Group], terms: _Terms) -> Iterator[GroupYear]:
    names = ("amounts", "record_months", "rules_used", "records")
    for year in range(START // 12, terms.last // 12 + 1):
        rows: list[list] = [[], [], [], []]
        for group in groups:
            for whole, part in zip(rows, group.year(year), strict=True):
                whole += part
        # A missing worker comes first.
        rows[0].sort(key=lambda r: (*r[:2], r[2] or -1, r[3], r[4], r[7]))
        for table in rows[1:]:
            table.sort(key=lambda r: r[:3])
        yield GroupYear(
            law=terms.law_name,
            year=year,
            **{
                name: _table(name, table)
                for name, table in zip(names, rows, strict=True)
            },
        )
