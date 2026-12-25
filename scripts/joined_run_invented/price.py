"""Pays every family month by month with ``track_b.gross_benefits``.

This file works out who is on whose record, in which role and from when. The
amounts, the family maximum and the refusals are ``gross_benefits``'s own,
except for two refusals, ``RECORD_WOULD_CHANGE`` and ``PROTECTION_UNKNOWN``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import date
from time import perf_counter
from typing import NamedTuple

import pandas as pd
from joined_run_invented.book import Lives, month, month_text, need
from joined_run_invented.dates import event_dates, known

from populace_dynamics.ss.benefits import pia
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.ss.statutory_aime import aime, elapsed_years
from populace_dynamics.track_b.gross_benefits import (
    Beneficiary,
    FamilyConfigurationUnsupported,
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
    family_benefits,
    household_month_outcome,
    record_state,
    widow_reduction_period_months,
    worker_age_adjusted,
)

#: No month before this one has left an amount that 42 U.S.C. 403(a)(5)
#: protects.
START = month(2025, 1)
#: Ages in months. A child counts until 18 and as in care until 16, 42 U.S.C.
#: 402(d)(1) and (s)(1); widows from 60, 402(e)(1); retirement from 62.
AGE_3, AGE_16, AGE_18, AGE_60, AGE_62 = (12 * n for n in (3, 16, 18, 60, 62))
#: No credit for waiting is earned from 70 on, 402(w)(2)(A).
AGE_70 = 12 * 70
#: The month for which POMS RS 00615.712 protects a survivor.
MAY_1978 = month(1978, 5)
#: 416(d): how long a divorced spouse has to have been married.
TEN_YEARS = 120
WIDOWS = (Role.WIDOW, Role.SURVIVING_DIVORCED_SPOUSE)
MARRIED = (Role.SPOUSE, Role.SPOUSE_CHILD_IN_CARE)
OWN_ROLE = {
    FamilyKind.RETIREMENT: "retired_worker",
    FamilyKind.DISABILITY: "disabled_worker",
}
#: Why this program refuses, see ``pick_record`` and ``protection_unknown``.
RECORD_WOULD_CHANGE = "former_spouse_record_would_change"
PROTECTION_UNKNOWN = "savings_clause_history_unknown"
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

    ``records`` holds the total that ``gross_benefits`` gives for each record.
    ``calls`` counts the group months from the first one asked for on, paid or
    refused, by ``gross_benefits`` or by this program. ``given`` has what
    ``gross_benefits`` answered and who is on a record, by month and group.
    """

    paid: pd.DataFrame
    outcomes: pd.DataFrame
    records: pd.DataFrame
    calls: Counter
    first_100_seconds: float
    given: Mapping[tuple[int, int], tuple[FamilyOutcome, set[int]]]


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

    def has_married(self, now: int) -> bool:
        return any(m.start <= now for m in self.marriages)

    def begun(self, now: int) -> bool:
        return self.first_date is not None and self.first_date <= now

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
        return OWN_ROLE.get(self.role) or self.role.value


@dataclass(frozen=True)
class Case:
    """The people of a book under one law, and what their records rest on."""

    people: Mapping[int, Person]
    bases: Mapping[int, Basis]
    law: SSAParameters
    increases: Mapping[int, object]

    def record(self, worker: int, now: int) -> tuple[RecordState, object]:
        person, basis = self.people[worker], self.bases[worker]
        return record_at(person, basis, now, self.law, self.increases)


def pay_by_person(lives: Lives) -> dict[int, dict[int, float]]:
    careers = lives.careers.groupby("person_id")
    return {
        person: dict(zip(rows["year"], rows["earnings"], strict=True))
        for person, rows in careers
    }


def people_of(lives: Lives, law: SSAParameters) -> dict[int, Person]:
    pay, marriages = pay_by_person(lives), {}
    for row in lives.marriages.itertuples(index=False):
        span = row.start_month, known(row.end_month)
        link = Marriage(row.spouse_person_id, *span, row.ended)
        marriages.setdefault(row.person_id, []).append(link)
    people = {}
    dates = event_dates(lives, law)
    both = lives.people.merge(dates, on="person_id", validate="one_to_one")
    for row in both.itertuples():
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
    # Pay is indexed up to the second year before, 42 U.S.C. 415(b)(3)(A).
    for needed in sorted({1977, year - 2, *(y for y in pay if y < year - 2)}):
        need(needed in law.nawi, f"wage index: none for {needed}")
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


def credits_at(worker: Person, now: int) -> int:
    """The months of waiting that a living worker's benefit is raised for.

    42 U.S.C. 402(w)(3): those from before January of this year, and all of
    them from the month of turning 70 on.
    """
    if worker.retire is None or now - worker.born >= AGE_70:
        return worker.late
    january = now - now % 12
    return max(0, worker.late - max(0, worker.retire - january))


def record_at(
    worker: Person,
    basis: Basis,
    now: int,
    law: SSAParameters,
    increases: Mapping[int, object],
) -> tuple[RecordState, object]:
    """The month's record, and a dead worker's amount with credits, if any.

    A widow or widower gets all credits at once, 42 U.S.C. 402(e)(2)(C).
    """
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
        facts["worker_delayed_credit_months"] = credits_at(worker, now)
    elif kind is FamilyKind.DISABILITY:
        facts["aime"] = basis.aime
    else:
        facts["insured_at_death"] = InsuredAtDeath.FULLY
    state = record_state(WorkerRecord(**facts), law)
    if kind is not FamilyKind.SURVIVOR:
        return state, None
    # The payment rules ask whether a survivor was protected for May 1978.
    # Nobody was if the worker lived through that month.
    protected = False if worker.death > MAY_1978 else None
    state = replace(state, widow_drc_savings_clause=protected)
    if not (worker.early or worker.late):
        return state, None
    # What the worker would get this month if alive.
    _, amount = worker_age_adjusted(
        state.pia, worker.early, worker.late, birth_year, law
    )
    if worker.late:
        return state, amount
    # 402(e)(2)(D) limits a widow only if the worker's claim was early.
    return replace(state, rib_lim_benefit=amount), None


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
        and not p.has_married(now)
    ]
    return max(shared, key=lambda p: p.born).id if shared else None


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
    than in the calendar year after its own. Then the gap counts too. The
    manual speaks of living workers. For a surviving divorced spouse it's our
    reading, because 20 CFR 404.336(a)(2) has the words of 404.331(a)(2).
    """
    joined, since, ended = [], link.start, None
    for one in sorted(person.marriages, key=lambda m: m.start):
        if one.spouse != link.spouse or one.start > link.start:
            continue
        if ended is None or one.start // 12 > ended // 12 + 1:
            since = one.start
        ended = now if one.end is None else min(now, one.end)
        joined.append(ended - since)
    return Length(ended - link.start, joined[-1], max(joined))


def adult_role(
    person: Person, worker: Person, link: Marriage, child: object, now: int
) -> Role | None:
    """The first benefit of 42 U.S.C. 402(b), (c), (e), (f), (g) that fits."""
    length = married_for(person, link, now)
    long_enough = link.ended != "divorce" or length.joined >= TEN_YEARS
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
        if long_enough:
            return Role.SURVIVING_DIVORCED_SPOUSE
        if length.longest >= TEN_YEARS:
            # An earlier marriage to the same worker gives that benefit.
            return None
    # 416(d)(3) asks for no length of marriage, so this can go on after 60.
    return Role.MOTHER_FATHER if child is not None else None


def widow_period(person: Person) -> int:
    born = date(person.born // 12, person.born % 12 + 1, 2)
    return widow_reduction_period_months(born)


def reduction_months(
    person: Person, widow: bool, months: list[int], law: SSAParameters
) -> int:
    """402(q)(6) and (7): by how many months a benefit is reduced.

    ``months`` are those in which it was reduced, up to the present one. The
    reduction runs from the first of them to full retirement age. At that age
    all other months are taken out, and for a widow or widower those before
    62 already at 62.
    """
    first, now = months[0], months[-1]
    if widow:
        full = person.born + AGE_60 + widow_period(person)
    else:
        full = person.born + law.fra_months(person.born // 12)
    settled = first
    if now >= full:
        settled = full
    elif widow and now >= person.born + AGE_62:
        settled = max(first, person.born + AGE_62)
    return full - settled + sum(m < settled for m in months)


def start_of(
    case: Case, person: Person, place: Place, past: Past, now: int
) -> Start:
    """Adds this month to the ``past`` of a benefit.

    A wife's or husband's benefit is the same one after a divorce, 402(b)(1)
    and (c)(1). A widow's or widower's is another. A spouse's month with the
    worker's child in care isn't reduced and doesn't count, 402(q)(5)(A)(ii)
    and (7)(B). ``gross_benefits`` asks besides if there was one in the first
    month as a divorced spouse, whatever came before the divorce.
    """
    widow, care = place.role in WIDOWS, place.child is not None
    key, first = (place.worker, person.id), False
    if place.role is Role.DIVORCED_SPOUSE:
        first = past.care.setdefault(key, care)
    if care and not widow:
        return Start(0, first)
    months = past.had.setdefault((*key, widow), [])
    months.append(now)
    return Start(reduction_months(person, widow, months, case.law), first)


def options_for(
    case: Case, person: Person, pays: set[int], now: int
) -> list[Place]:
    """What the person's marriages give, in the order to try."""
    found = []
    for link in marriages_to_try(person, now):
        if link.spouse not in pays:
            continue
        child = care_child(case.people, person.id, link.spouse, now)
        role = adult_role(person, case.people[link.spouse], link, child, now)
        if role is not None:
            found.append(Place(link.spouse, role, child))
    return found


def entitled(case: Case, person: Person, place: Place, now: int) -> bool:
    """Whether ``gross_benefits`` calls the person entitled on this record.

    Only the person's own benefit can rule that out, 402(b)(1)(D), (e)(1)(D)
    and (g)(1)(C), so nobody else on the record counts here, nor a child in
    care or a reduction. A record that ``gross_benefits`` refuses counts as
    one that pays: then the month's own call refuses the family.
    """
    if person.id not in case.bases or not record_kind(person, now):
        return True
    states = {w: case.record(w, now) for w in (place.worker, person.id)}
    alone = place._replace(child=None)
    try:
        result = family_benefits(
            states[place.worker][0],
            [beneficiary(alone, person, states)],
            payment_month=year_month(now),
            params=case.law,
            standalone=True,
        )
    except FamilyConfigurationUnsupported:
        return True
    return result.beneficiaries[0].entitled


def goes_on(used: Place | None, place: Place) -> bool:
    return used is not None and used[:2] == place[:2]


def pick_record(
    case: Case,
    person: Person,
    options: list[Place],
    used: Place | None,
    now: int,
) -> tuple[Place | None, bool]:
    """The record that a person uses, and whether that change isn't covered.

    A current spouse leaves no choice. Among former spouses it's the latest
    marriage's on which ``gross_benefits`` calls the person entitled, and that
    one is ``used`` as long as it does. When it stops, an earlier marriage may
    pay instead. This program covers that only in the month in which the
    person's own benefit starts. If nothing pays, the person is without a
    record until something does.
    """
    if not options or options[0].role in MARRIED:
        return next(iter(options), None), False
    paying = [o for o in options if entitled(case, person, o, now)]
    kept = next((o for o in options if goes_on(used, o)), None)
    if kept in paying:
        return kept, False
    own_starts = person.retired(now) and not person.retired(now - 1)
    earlier = options[options.index(kept) + 1 :] if kept else []
    uncovered = not own_starts and any(o in paying for o in earlier)
    return next(iter(paying), None), uncovered


class Past(NamedTuple):
    """What the months so far leave to the next one, by person.

    ``used`` has the place on another's record that the rules give. ``open_``
    has the former spouse's record that a person used before a change that
    this program doesn't cover. ``had`` has the reduced months of a benefit,
    and ``care`` if a divorced spouse's first month had a child in care.
    """

    used: dict[int, Place]
    open_: dict[int, Place]
    had: dict[tuple[int, int, bool], list[int]]
    care: dict[tuple[int, int], bool]


def places_at(
    case: Case, now: int, past: Past
) -> tuple[dict[tuple[int, int], Place], Past]:
    """The month's places by (worker, person), given what came before."""
    kinds = {w: record_kind(case.people[w], now) for w in case.bases}
    pays = {w for w, kind in kinds.items() if kind}
    places, used, open_ = {}, {}, {}
    for person in case.people.values():
        if not person.lives(now):
            continue
        if person.id in pays:
            places[person.id, person.id] = Place(person.id, kinds[person.id])
        if now - person.born < AGE_18 and not person.has_married(now):
            # 402(d)(1)(D): a marriage ends a child's benefit.
            for parent in person.parents:
                if parent in pays:
                    places[parent, person.id] = Place(parent, Role.CHILD)
        if record_kind(person, now) is FamilyKind.DISABILITY:
            continue
        before = past.used.get(person.id)
        options = options_for(case, person, pays, now)
        place, uncovered = pick_record(case, person, options, before, now)
        if place:
            start = start_of(case, person, place, past, now)
            place = used[person.id] = place._replace(start=start)
        stays = past.open_.get(person.id, before if uncovered else None)
        if stays and options and options[0].role not in MARRIED:
            # The family is refused, and nobody moves to another record.
            same = [o for o in options if goes_on(stays, o)] or options
            place = open_[person.id] = same[0]._replace(start=stays.start)
        if place:
            places[place.worker, person.id] = place
    return places, past._replace(used=used, open_=open_)


def follow(
    case: Case, last: int
) -> Iterator[tuple[int, dict[tuple[int, int], Place], set[int]]]:
    """Each month's places, from the first record on.

    The month in which a role starts can lie before ``START``. The third
    value holds the people whose family is refused, because a change of
    records among former spouses isn't covered. That lasts until they marry
    again or no former spouse's record is left to choose.
    """
    past = Past({}, {}, {}, {})
    dates = (case.people[w].first_date for w in case.bases)
    for now in range(min([START, *dates]), last + 1):
        places, past = places_at(case, now, past)
        yield now, places, set(past.open_)


def beneficiary(
    place: Place,
    person: Person,
    states: Mapping[int, tuple[RecordState, object]],
) -> Beneficiary:
    """One person on a record, with only the facts that the role takes."""
    facts, role, start = {}, place.role, place.start
    own = states[person.id][0].worker if person.id in states else None
    care = str(place.child) if place.child is not None else False
    if role in WIDOWS:
        facts["reduction_period_months"] = widow_period(person)
        facts["original_benefit_basis"] = states[place.worker][1]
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


def on_records(places: Iterable[tuple[int, int]]) -> dict[int, set[int]]:
    """Each worker's record to the living people who are on it."""
    members = {}
    for worker, person in places:
        members.setdefault(worker, set()).add(person)
    return members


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
    now: int,
    group: int,
    outcome: FamilyOutcome,
    living: Mapping[int, int],
    reason: str | None,
) -> tuple[list, tuple, list]:
    """The rows of ``paid``, ``outcomes`` and ``records`` for one call.

    ``living`` maps each living member to a record that they are on. A month
    that is refused for a ``reason`` gives each a row without an amount.
    """
    if reason is not None:
        rows = [
            (now, group, worker, person, "refused", None)
            for person, worker in sorted(living.items())
        ]
        return rows, (now, group, len(living), None, reason), []
    rows, records = [], []
    for key, result in outcome.benefits.records.items():
        worker = int(key)
        if result.whole_dollar_worker is not None:
            role, dollars = OWN_ROLE[result.kind], result.whole_dollar_worker
            rows.append((now, group, worker, worker, role, dollars))
        for row in result.beneficiaries:
            person = int(row.beneficiary_id)
            dollars = row.whole_dollar_auxiliary
            rows.append((now, group, worker, person, row.role.value, dollars))
        records.append((now, worker, result.record_total_whole_dollars))
    total = outcome.benefits.record_total_whole_dollars
    return rows, (now, group, len(living), total, ""), records


def new_guards() -> dict[int, SavingsClauseGuard]:
    return {}


def protection_unknown(
    outcome: FamilyOutcome, workers: list[int], now: int, cut: dict, doubt: set
) -> bool:
    """Whether 403(a)(5) may protect a total that nobody has worked out.

    ``cut`` has the last month in which the maximum cut a record's benefits.
    If that is November and December is refused, ``gross_benefits`` forgets
    it, though benefits rise. Then all later months are in ``doubt`` in which
    somebody is on the record whose benefit a higher total could raise. A
    refused month counts as a cut for each of the household's records. This
    doesn't look into them one by one, so it refuses more than it must.

    A worker who is alone on the record goes on being paid. The maximum never
    reduces the worker's own benefit, 403(a)(4), so no protected total raises
    it. That is a choice: ``gross_benefits`` would refuse such a month if a
    benefit was reduced for age and it had seen the family change in December.
    """
    if outcome.unsupported is not None:
        if now % 12 == 11:
            doubt |= {w for w in workers if cut.get(w) == now - 1}
        cut |= dict.fromkeys(workers, now)
        return False
    records = {w: outcome.benefits.records[str(w)] for w in workers}
    cut |= {w: now for w in workers if records[w].family_maximum_binding}
    there = (b for w in doubt & {*workers} for b in records[w].beneficiaries)
    return any(b.subject_to_family_maximum for b in there)


def small_child_year(people: Mapping[int, Person], worker: Person) -> int:
    """A year that 215(b)(2)(A) might leave out of a disabled worker's average.

    That is a year without pay in which the worker lived with a child under 3,
    the worker's own or that of the worker's spouse, if one fifth of the
    elapsed years gives fewer than 3 years to leave out. The book doesn't say
    who lived together then. So one month is enough, and the month in which a
    child dies or a marriage ends counts too. 0 if there's no such year.
    """
    if worker.disable is None:
        return 0
    award = worker.disable // 12
    elapsed = elapsed_years(worker.born // 12, disability_year=award)
    for now in range(12 * 1951, 12 * award) if elapsed // 5 < 3 else ():
        links = (m for m in worker.marriages if m.start <= now)
        couple = {m.spouse for m in links if m.end is None or now <= m.end}
        small = any(
            p.born <= now < p.born + AGE_3
            and now <= (p.death or now)
            and (couple | {worker.id}) & set(p.parents)
            for p in people.values()
        )
        if small and not worker.pay.get(now // 12):
            return now // 12
    return 0


def check_reach(
    people: Mapping[int, Person],
    lives: Lives,
    law: SSAParameters,
    increases: Mapping[int, object],
    first: int,
    last: int,
) -> None:
    """Stops, and names what is too short, instead of extending it."""
    span = f"{month_text(first)} to {month_text(last)}"
    need(START <= first <= last, f"window: {span} is no stretch after 2024")
    need(last <= lives.known_through, "known_through: the book ends earlier")
    year = last // 12
    for p in people.values():
        end = year if p.death is None else min(year, p.death // 12 - 1)
        enough = end < p.born // 12 + 22 or end in p.pay
        need(enough, f"careers: person {p.id} has none for {end}")
        for y, dollars in p.pay.items():
            over = f"careers: person {p.id} has pay over the ceiling in {y}"
            need(dollars <= law.wage_base_for(y), over)
        if p.begun(last):
            for needed in range(p.eligibility_year, (last + 1) // 12):
                found = needed in increases
                need(found, f"increases: none for December {needed}")


def case_of(
    lives: Lives,
    law: SSAParameters,
    increases: Mapping[int, object],
    first: int,
    last: int,
) -> Case:
    people = people_of(replace(lives), law)  # checks the tables again
    check_reach(people, lives, law, increases, first, last)
    begun = [p for p in people.values() if p.begun(last)]
    bases = {p.id: basis for p in begun if (basis := first_amount(p, law))}
    return Case(people, bases, law, increases)


def price(
    lives: Lives,
    law: SSAParameters,
    increases: Mapping[int, object],
    first: int = START,
    last: int = month(2034, 12),
) -> Priced:
    """Every family's benefits for each month from ``first`` to ``last``.

    A later ``first`` changes no row: all months from ``START`` on are priced,
    because 42 U.S.C. 403(a)(5) can carry an amount into the next month. Of
    the families that ``cover.not_covered`` names it stops only for a small
    child's year without pay. It can pay the others wrongly.
    """
    case, guards = case_of(lives, law, increases, first, last), new_guards()
    for w in case.bases:
        year = small_child_year(case.people, case.people[w])
        need(
            not year,
            f"careers: person {w} had no pay in {year} and perhaps a child"
            " under 3 at home, section 215(b)(2)(A)",
        )
    paid, outcomes, records, calls, given = [], [], [], Counter(), {}
    clock, first_100, cut, doubt = perf_counter(), 0.0, {}, set()
    for now, places, open_ in follow(case, last):
        if now < START:
            continue
        # The history of a record goes on while nobody is on it.
        members = {w: set() for w in guards} | on_records(places)
        states = {w: case.record(w, now) for w in members}
        for workers in linked(members):
            asked, living = {}, {}
            for w in workers:
                others = [
                    beneficiary(places[w, p], case.people[p], states)
                    for p in sorted(members[w] - {w})
                ]
                asked[str(w)] = HouseholdRecord(str(w), states[w][0], others)
                for p in members[w]:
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
            unknown = protection_unknown(outcome, workers, now, cut, doubt)
            if now < first or not living:
                continue
            reason = PROTECTION_UNKNOWN if unknown else None
            if outcome.unsupported is not None:
                reason = outcome.unsupported.reason.value
            elif open_ & living.keys():
                reason = RECORD_WOULD_CHANGE
            calls["paid" if reason is None else "refused"] += 1
            if calls.total() == 100:
                first_100 = perf_counter() - clock
            given[now, workers[0]] = outcome, {*workers, *living}
            rows = read_outcome(now, workers[0], outcome, living, reason)
            paid += rows[0]
            outcomes.append(rows[1])
            records += rows[2]
    return Priced(
        _table(paid, PAID, ["month", "group", "worker_id", "person_id"]),
        _table(outcomes, OUTCOMES, ["month", "group"]),
        _table(records, RECORDS, ["month", "worker_id"]),
        calls,
        first_100,
        given,
    )


def _table(rows: list, types: dict[str, str], keys: list[str]) -> pd.DataFrame:
    table = pd.DataFrame(rows, columns=list(types)).astype(types)
    return table.sort_values(keys, ignore_index=True)
