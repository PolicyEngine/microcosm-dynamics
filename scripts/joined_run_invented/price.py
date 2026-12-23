"""Pays every family month by month with ``track_b.gross_benefits``.

This file works out who is on whose record, in which role and from when. The
amounts, the family maximum and the refusals are ``gross_benefits``'s own.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from time import perf_counter
from typing import NamedTuple

import pandas as pd
from joined_run_invented.book import Lives, month, need
from joined_run_invented.dates import known

from populace_dynamics.claiming import months_early
from populace_dynamics.ss.benefits import pia
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.ss.statutory_aime import aime
from populace_dynamics.track_b.gross_benefits import (
    Beneficiary,
    FamilyKind,
    FamilyOutcome,
    HouseholdRecord,
    InsuredAtDeath,
    RecordState,
    Role,
    SavingsClauseGuard,
    WorkerRecord,
    YearMonth,
    applicable_cola_percents,
    household_month_outcome,
    record_state,
    widow_reduction_period_months,
    worker_age_adjusted,
)

#: Ages in months. A child counts until 18 and as in care until 16, 42 U.S.C.
#: 402(d)(1) and (s)(1); widows from 60, 402(e)(1); retirement from 62.
AGE_16, AGE_18, AGE_60, AGE_62 = 16 * 12, 18 * 12, 60 * 12, 62 * 12
#: 416(d): how long a divorced spouse has to have been married.
TEN_YEARS = 120
WIDOWS = (Role.WIDOW, Role.SURVIVING_DIVORCED_SPOUSE)
OWN_ROLE = {
    FamilyKind.RETIREMENT: "retired_worker",
    FamilyKind.DISABILITY: "disabled_worker",
}
PAID = {
    "month": "int64",
    "group": "int64",
    "worker_id": "int64",
    "person_id": "int64",
    "role": "str",
    "dollars": "Int64",
}
OUTCOMES = {
    "month": "int64",
    "group": "int64",
    "people": "int64",
    "dollars": "Int64",
    "reason": "str",
}
RECORDS = {"month": "int64", "worker_id": "int64", "dollars": "int64"}


class Priced(NamedTuple):
    """``paid`` has a row for each benefit, ``outcomes`` one for each call.

    ``records`` holds the total that ``gross_benefits`` gives for each record
    and ``calls`` its own count of paid and refused months.
    """

    paid: pd.DataFrame
    outcomes: pd.DataFrame
    records: pd.DataFrame
    calls: Counter
    first_100_seconds: float


class Marriage(NamedTuple):
    spouse: int
    start: int
    end: int | None
    ended: str

    def in_force(self, now: int) -> bool:
        """The month of a divorce or death no longer counts."""
        return self.start <= now and (self.end is None or now < self.end)


@dataclass(frozen=True)
class Person:
    id: int
    born: int
    parents: tuple[int, ...]
    death: int | None
    retire: int | None
    disable: int | None
    convert: int | None
    early: int
    late: int
    pay: Mapping[int, float]
    marriages: tuple[Marriage, ...]

    @property
    def first_date(self) -> int | None:
        """The month of the first award, claim or death."""
        dates = (self.disable, self.retire, self.death)
        return min((d for d in dates if d is not None), default=None)

    @property
    def early_end(self) -> tuple[str, int] | None:
        """The award or, without one, a death before 62, with its year."""
        if self.disable is not None:
            return "disability_year", self.disable // 12
        if self.death is not None and self.death - self.born < AGE_62:
            return "death_year", self.death // 12
        return None

    @property
    def eligibility_year(self) -> int:
        """42 U.S.C. 415(a)(3)(B) and 403(a)(2): that year, or age 62's."""
        return self.early_end[1] if self.early_end else self.born // 12 + 62

    def lives(self, now: int) -> bool:
        return self.born <= now and (self.death is None or now < self.death)

    def retired(self, now: int) -> bool:
        dates = (self.retire, self.convert)
        return any(d is not None and d <= now for d in dates)


class Basis(NamedTuple):
    """What a worker's record starts from, before any increase."""

    year: int
    aime: int
    pia: float


def pay_by_person(lives: Lives) -> dict[int, dict[int, float]]:
    careers = lives.careers.groupby("person_id")
    return {
        person: dict(zip(rows["year"], rows["earnings"], strict=True))
        for person, rows in careers
    }


def people_of(lives: Lives, dates: pd.DataFrame) -> dict[int, Person]:
    pay, marriages = pay_by_person(lives), {}
    for row in lives.marriages.itertuples(index=False):
        marriages.setdefault(row.person_id, []).append(
            Marriage(
                row.spouse_person_id,
                row.start_month,
                known(row.end_month),
                row.ended,
            )
        )
    people = {}
    for row in lives.people.merge(dates, on="person_id").itertuples():
        parents = (row.parent_person_id, row.second_parent_person_id)
        people[row.person_id] = Person(
            id=row.person_id,
            born=row.birth_month,
            parents=tuple(int(p) for p in parents if not pd.isna(p)),
            death=known(row.death_month),
            retire=known(row.retire),
            disable=known(row.disable),
            convert=known(row.convert),
            early=row.early,
            late=row.late,
            pay=pay.get(row.person_id, {}),
            marriages=tuple(marriages.get(row.person_id, ())),
        )
    return dict(sorted(people.items()))


def stand_in_insured(
    career: Mapping[int, float], eligibility_year: int, birth_year: int
) -> bool:
    """A stand-in for the insured-status test, to keep this program small.

    42 U.S.C. 414(a)(1) asks for one credit for each year after the one of
    turning 21 and before first eligibility, at least 6 and at most 40. Here
    each earlier year with any pay brings four.
    """
    paid = sum(v > 0 for y, v in career.items() if y < eligibility_year)
    needed = min(40, max(6, eligibility_year - birth_year - 22))
    return 4 * paid >= needed


def last_counted_year(person: Person) -> int:
    """The last year whose pay counts, 42 U.S.C. 415(b)(2)(B)(ii).

    With an award or a claim that is the year before it. Someone who dies
    without either has the year of death counted too.
    """
    year = person.first_date // 12
    return year if person.first_date == person.death else year - 1


def first_amount(person: Person, law: SSAParameters) -> Basis | None:
    """The record at first eligibility; None if there never is one."""
    if person.first_date is None:
        return None
    year, birth_year = person.eligibility_year, person.born // 12
    if not stand_in_insured(person.pay, year, birth_year):
        return None
    last = last_counted_year(person)
    pay = {y: v for y, v in person.pay.items() if y <= last}
    dated = [person.early_end] if person.early_end else []
    average = aime(pay, birth_year, law, **dict(dated))
    return Basis(year, average, pia(average, year, law))


def record_kind(worker: Person, now: int) -> FamilyKind | None:
    """What the worker's record pays this month, if it pays."""
    if worker.death is not None and now >= worker.death:
        return FamilyKind.SURVIVOR
    if worker.retired(now):
        return FamilyKind.RETIREMENT
    if worker.disable is not None and now >= worker.disable:
        return FamilyKind.DISABILITY
    return None


def record_at(
    worker: Person,
    basis: Basis,
    now: int,
    law: SSAParameters,
    increases: Mapping[int, object],
) -> tuple[RecordState, object]:
    """The month's record, and a dead worker's amount with credits, if any."""
    kind, birth_year = record_kind(worker, now), worker.born // 12
    first_dib = worker.disable and year_month(worker.disable)
    facts = {
        "kind": kind,
        "eligibility_year": basis.year,
        "eligibility_pia": basis.pia,
        "cola_percents": applicable_cola_percents(
            basis.year, year_month(now), increases
        ),
        "worker_birth_year": birth_year,
        "first_dib_entitlement": first_dib,
    }
    if kind is FamilyKind.RETIREMENT:
        facts["worker_reduction_months"] = worker.early
        facts["worker_delayed_credit_months"] = worker.late
    elif kind is FamilyKind.DISABILITY:
        facts["aime"] = basis.aime
    else:
        facts["insured_at_death"] = InsuredAtDeath.FULLY
    state = record_state(WorkerRecord(**facts), law)
    if kind is not FamilyKind.SURVIVOR or not (worker.early or worker.late):
        return state, None
    # What the worker would get this month if alive.
    _, amount = worker_age_adjusted(
        state.pia, worker.early, worker.late, birth_year, law
    )
    if worker.late:
        return state, amount
    # 402(e)(2)(D) limits a widow only if the worker's claim was early.
    limited = WorkerRecord(**facts, rib_lim_benefit=amount)
    return record_state(limited, law), None


def year_month(now: int) -> YearMonth:
    return YearMonth(now // 12, now % 12 + 1)


def marriages_to_try(person: Person, now: int) -> Iterable[Marriage]:
    """The current marriage; without one, the ended ones, latest first."""
    begun = [m for m in person.marriages if m.start <= now]
    current = [m for m in begun if m.in_force(now)]
    return current or sorted(begun, key=lambda m: -m.start)


def care_child(
    people: Mapping[int, Person], one: int, other: int, now: int
) -> int | None:
    """The youngest child under 16 of these two people."""
    shared = [
        p
        for p in people.values()
        if {one, other} == set(p.parents)
        and p.lives(now)
        and now - p.born < AGE_16
    ]
    return max(shared, key=lambda p: p.born).id if shared else None


def adult_role(
    person: Person, worker: Person, link: Marriage, child: object, now: int
) -> Role | None:
    """The first benefit of 42 U.S.C. 402(b), (c), (e), (f), (g) that fits."""
    long_enough = link.ended != "divorce" or link.end - link.start >= TEN_YEARS
    if link.in_force(now):
        if child is not None:
            return Role.SPOUSE_CHILD_IN_CARE
        return Role.SPOUSE if person.retired(now) else None
    if worker.lives(now):
        if long_enough and person.retired(now):
            return Role.DIVORCED_SPOUSE
        return None
    if now - person.born >= AGE_60:
        if link.ended == "death":
            return Role.WIDOW
        return Role.SURVIVING_DIVORCED_SPOUSE if long_enough else None
    return Role.MOTHER_FATHER if child is not None else None


def roles_at(
    people: Mapping[int, Person], bases: Mapping[int, Basis], now: int
) -> dict[tuple[int, int], tuple[Role, int | None]]:
    """(worker, person) to the person's role and their child in care."""
    pays = {w for w in bases if record_kind(people[w], now)}
    roles = {}
    for person in people.values():
        if not person.lives(now):
            continue
        if now - person.born < AGE_18:
            for parent in person.parents:
                if parent in pays:
                    roles[parent, person.id] = Role.CHILD, None
            continue
        if record_kind(person, now) is FamilyKind.DISABILITY:
            continue
        for link in marriages_to_try(person, now):
            if link.spouse not in pays:
                continue
            child = care_child(people, person.id, link.spouse, now)
            role = adult_role(person, people[link.spouse], link, child, now)
            if role is not None:
                roles[link.spouse, person.id] = role, child
                break
    return roles


class Start(NamedTuple):
    """What the month in which a role starts fixes for good."""

    reduction: int
    child_in_care: bool


def widow_reduction_months(age: int, period: int) -> int:
    """Months before survivor full retirement age, counted from 60."""
    return max(0, period - (age - AGE_60))


def widow_period(person: Person) -> int:
    born = date(person.born // 12, person.born % 12 + 1, 2)
    return widow_reduction_period_months(born)


def role_start(
    role: Role, person: Person, child: object, now: int, law: SSAParameters
) -> Start:
    """402(q): the months by which this benefit starts early."""
    age, months = now - person.born, 0
    if role in WIDOWS:
        months = widow_reduction_months(age, widow_period(person))
    elif role in (Role.SPOUSE, Role.DIVORCED_SPOUSE):
        months = months_early(age, person.born // 12, law)
    return Start(months, child is not None)


def keep_or_start(
    before: Mapping[tuple, Start], key: tuple, start: Start
) -> Start:
    """A role that goes on keeps what its first month fixed."""
    return before.get(key, start)


def beneficiary(
    role: Role,
    child: int | None,
    person: Person,
    active: Mapping[tuple, Start],
    worker: int,
    states: Mapping[int, tuple[RecordState, object]],
) -> Beneficiary:
    """One person on a record, with only the facts that the role takes."""
    facts, start = {}, active[worker, person.id, role]
    own = states[person.id][0].worker if person.id in states else None
    care = str(child) if child is not None else False
    if role in WIDOWS:
        facts["reduction_period_months"] = widow_period(person)
        facts["original_benefit_basis"] = states[worker][1]
        facts["child_in_care"] = care
    elif role is Role.DIVORCED_SPOUSE:
        facts["child_in_care"] = care
        facts["first_entitlement_child_in_care"] = start.child_in_care
    if own is not None and role in (Role.SPOUSE, Role.DIVORCED_SPOUSE):
        # Both start only once the person's own claim has been made.
        facts["own_benefit_first"] = True
    return Beneficiary(
        beneficiary_id=str(person.id),
        role=role,
        reduction_months=start.reduction,
        own_benefit=own,
        birth_year=person.born // 12,
        **facts,
    )


def linked(members: Mapping[int, set[int]]) -> list[list[int]]:
    """Workers whose records share a person, wherever they live."""
    groups: list[tuple[set[int], list[int]]] = []
    for worker, people in sorted(members.items()):
        people, workers = set(people), [worker]
        for group in [g for g in groups if g[0] & people]:
            groups.remove(group)
            people |= group[0]
            workers += group[1]
        groups.append((people, sorted(workers)))
    return sorted(workers for _, workers in groups)


def read_outcome(
    now: int, group: int, outcome: FamilyOutcome, living: Mapping[int, int]
) -> tuple[list, tuple, list]:
    """The rows of ``paid``, ``outcomes`` and ``records`` for one call.

    ``living`` maps each living member to a record that they are on. A
    refused month gives each of them a row without an amount.
    """
    if outcome.unsupported is not None:
        rows = [
            (now, group, worker, person, "refused", None)
            for person, worker in sorted(living.items())
        ]
        reason = outcome.unsupported.reason.value
        return rows, (now, group, len(living), None, reason), []
    rows, records = [], []
    for key, result in outcome.benefits.records.items():
        worker = int(key)
        if result.whole_dollar_worker is not None:
            role, dollars = OWN_ROLE[result.kind], result.whole_dollar_worker
            rows.append((now, group, worker, worker, role, dollars))
        for row in result.beneficiaries:
            person, dollars = (
                int(row.beneficiary_id),
                row.whole_dollar_auxiliary,
            )
            rows.append((now, group, worker, person, row.role.value, dollars))
        records.append((now, worker, result.record_total_whole_dollars))
    total = outcome.benefits.record_total_whole_dollars
    return rows, (now, group, len(living), total, ""), records


def new_guards() -> dict[int, SavingsClauseGuard]:
    """No month before the first one priced has left a protected amount."""
    return {}


def check_reach(
    people: Mapping[int, Person],
    lives: Lives,
    law: SSAParameters,
    increases: Mapping[int, object],
    last: int,
) -> None:
    """Stops, and names what is too short, instead of extending it."""
    need(last <= lives.known_through, "known_through: the book ends earlier")
    year = last // 12
    for p in people.values():
        end = year if p.death is None else min(year, p.death // 12 - 1)
        need(
            end < p.born // 12 + 22 or end in p.pay,
            f"careers: person {p.id} has none for {end}",
        )
    begun = [p for p in people.values() if (p.first_date or last + 1) <= last]
    years = sorted({p.eligibility_year for p in begun})
    for needed in {1977, *(y - 2 for y in years)} if years else ():
        need(needed in law.nawi, f"wage index: none for {needed}")
    decembers = range(years[0], (last + 1) // 12) if years else ()
    for needed in decembers:
        need(needed in increases, f"increases: none for December {needed}")


def price(
    lives: Lives,
    dates: pd.DataFrame,
    law: SSAParameters,
    increases: Mapping[int, object],
    first: int = month(2025, 1),
    last: int = month(2034, 12),
) -> Priced:
    """Every family's benefits for each month from ``first`` to ``last``.

    Roles are followed from the first record on, also before ``first``,
    because the month in which a role starts fixes its reduction.
    """
    people = people_of(lives, dates)
    check_reach(people, lives, law, increases, last)
    begun = {w: p.first_date or last + 1 for w, p in people.items()}
    bases = {
        w: basis
        for w, start in begun.items()
        if start <= last and (basis := first_amount(people[w], law))
    }
    guards, active = new_guards(), {}
    paid, outcomes, records, calls = [], [], [], Counter()
    clock, first_100 = perf_counter(), 0.0
    for now in range(min([first, *(begun[w] for w in bases)]), last + 1):
        roles, before, active = roles_at(people, bases, now), active, {}
        for (w, p), (role, child) in roles.items():
            start = role_start(role, people[p], child, now, law)
            active[w, p, role] = keep_or_start(before, (w, p, role), start)
        if now < first:
            continue
        paying = (w for w in bases if record_kind(people[w], now))
        members = {w: {w} for w in paying if people[w].lives(now)}
        for w, p in roles:
            members.setdefault(w, {w}).add(p)
        states = {
            w: record_at(people[w], bases[w], now, law, increases)
            for w in members
        }
        for old in set(guards) - set(members):
            del guards[old]
        for workers in linked(members):
            asked, living = {}, {}
            for w in workers:
                others = [
                    beneficiary(*roles[w, p], people[p], active, w, states)
                    for p in sorted(members[w] - {w})
                ]
                asked[str(w)] = HouseholdRecord(str(w), states[w][0], others)
                for p in members[w]:
                    if people[p].lives(now):
                        living.setdefault(p, p if p in members else w)
                if w not in guards:
                    guards[w] = SavingsClauseGuard(
                        year_month(now), earlier_months_unknown=False
                    )
            outcome = household_month_outcome(
                asked,
                payment_month=year_month(now),
                params=law,
                guards={str(w): guards[w] for w in workers},
            )
            calls["paid" if outcome.unsupported is None else "refused"] += 1
            if calls.total() == 100:
                first_100 = perf_counter() - clock
            rows = read_outcome(now, workers[0], outcome, living)
            paid += rows[0]
            outcomes.append(rows[1])
            records += rows[2]
    return Priced(
        _table(paid, PAID, ["month", "group", "worker_id", "person_id"]),
        _table(outcomes, OUTCOMES, ["month", "group"]),
        _table(records, RECORDS, ["month", "worker_id"]),
        calls,
        first_100,
    )


def _table(rows: list, types: dict[str, str], keys: list[str]) -> pd.DataFrame:
    table = pd.DataFrame(rows, columns=list(types)).astype(types)
    return table.sort_values(keys, ignore_index=True)
