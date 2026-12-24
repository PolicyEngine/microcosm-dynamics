"""Names five kinds of families that ``price`` can't pay as the law does.

``price`` stops at the first of these reasons. It doesn't see the others and
pays amounts that can be wrong, so ask ``not_covered`` before it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import replace
from fractions import Fraction

import pandas as pd
from joined_run_invented.book import Lives, family_numbers
from joined_run_invented.price import (
    AGE_18,
    AGE_60,
    AGE_62,
    TEN_YEARS,
    Case,
    Marriage,
    Person,
    care_child,
    case_of,
    first_amount,
    follow,
    marriages_to_try,
    record_at,
    record_kind,
    small_child_year,
)

from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.track_b.gross_benefits import FamilyKind

REASONS = {
    1: "a disabled worker with a small child and a year without pay",
    2: "a disabled person who could get more on another's record",
    3: "a stepchild of a worker who is paid or dead",
    4: "a benefit soon after the wedding",
    5: "a divorced spouse of a worker who hasn't claimed yet",
}
#: A disabled widow's or widower's age in months, 42 U.S.C. 402(e)(1)(B)(ii).
AGE_50 = 12 * 50
#: Months of marriage before a death, 416(c) and (g), and before a spouse's
#: benefit, 416(b) and (f).
NINE_MONTHS, ONE_YEAR = 9, 12
#: Months from the divorce to a benefit on an unpaid worker's record,
#: 402(b)(4)(A) and (c)(4)(A).
TWO_YEARS = 24
COLUMNS = ("family", "reason", "person_id", "month")


def record_pays(case: Case, worker: Person, now: int) -> FamilyKind | None:
    """What an insured worker's record pays this month, if it pays."""
    return record_kind(worker, now) if worker.id in case.bases else None


def own_amount(case: Case, person: Person, now: int) -> Fraction:
    """The person's own basic amount, before any reduction for age."""
    if record_pays(case, person, now) is None:
        return Fraction(0)
    return case.record(person.id, now)[0].pia


def amounts_while_disabled(
    case: Case, person: Person, now: int
) -> Iterator[tuple[int, Fraction]]:
    """What a spouse's or former ones' records could give, with the worker.

    Not rounded, and not reduced for age, except for widows and widowers under
    60: half of a living worker's amount, 402(b) and (c); 75 percent of a dead
    one's for the parent of a child under 16, 402(g); and for a widow or
    widower the whole amount with the worker's credits, 402(e) and (f), or
    71.5 percent of it under 60, 402(q)(1) and (6).
    """
    age = now - person.born
    for link in marriages_to_try(person, now):
        worker, married = case.people[link.spouse], link.in_force(now)
        kind = record_pays(case, worker, now)
        if kind is None:
            continue
        state, credited = case.record(worker.id, now)
        child = care_child(case.people, person.id, worker.id, now) is not None
        long_enough = (
            married
            or link.ended != "divorce"
            or link.end - link.start >= TEN_YEARS
        )
        if kind is not FamilyKind.SURVIVOR:
            if (long_enough and age >= AGE_62) or (married and child):
                yield worker.id, state.pia / 2
            continue
        if child:
            yield worker.id, state.pia * 3 / 4
        if long_enough and age >= AGE_50:
            share = 1 if age >= AGE_60 else Fraction(715, 1000)
            yield worker.id, (credited or state.pia) * share


def disabled_with_more(case: Case, person: Person, now: int) -> set[int]:
    """402(b), (c) and (e) to (g): ``price`` pays only the own benefit."""
    if record_kind(person, now) is not FamilyKind.DISABILITY:
        return set()
    own = own_amount(case, person, now)
    offers = amounts_while_disabled(case, person, now)
    return {worker for worker, amount in offers if amount > own}


def still_tied(link: Marriage, now: int) -> bool:
    """A divorce ends the tie to a stepchild, and a death doesn't."""
    dead = link.ended == "death" and link.end <= now
    return dead or link.in_force(now)


def is_stepchild(case: Case, child: Person, now: int) -> set[int]:
    """416(e): on the record of a parent's spouse, who is paid or dead."""
    if now - child.born >= AGE_18 or child.has_married(now):
        return set()
    return {
        link.spouse
        for parent in child.parents
        for link in case.people[parent].marriages
        if link.spouse not in child.parents
        and still_tied(link, now)
        and (link.end is None or child.born < link.end)
        and record_pays(case, case.people[link.spouse], now) is not None
    }


def child_together(case: Case, one: int, other: int, now: int) -> bool:
    """Whether the two have had a child by this month, of whatever age."""
    return any(
        p.born <= now and {one, other} == set(p.parents)
        for p in case.people.values()
    )


def married_briefly(case: Case, person: Person, now: int) -> set[int]:
    """416(b), (c), (f) and (g), without what else the law accepts.

    That is a child together, which counts here, and certain earlier benefits,
    which the book doesn't show.
    """
    found = set()
    for link in person.marriages:
        then, worker = now, case.people[link.spouse]
        if link.ended == "death" and link.end <= now:
            then = link.end
            brief = then - link.start < NINE_MONTHS
        else:
            brief = (
                link.in_force(now)
                and now - link.start < ONE_YEAR
                and person.retired(now)
                and record_pays(case, worker, now) is not None
            )
        if brief and not child_together(case, person.id, worker.id, then):
            found.add(worker.id)
    return found


def amount_from_a_claim(case: Case, worker: Person, now: int) -> Fraction:
    """The basic amount if the worker claimed this month; 0 if not insured."""
    claimant = replace(worker, retire=now, early=0, late=0)
    basis = first_amount(claimant, case.law)
    if basis is None:
        return Fraction(0)
    return record_at(claimant, basis, now, case.law, case.increases)[0].pia


def divorced_and_not_paid(case: Case, person: Person, now: int) -> set[int]:
    """402(b)(4)(A) and (c)(4)(A): a benefit before the worker's own claim."""
    if (
        now - person.born < AGE_62
        or record_kind(person, now) is None
        or any(link.in_force(now) for link in person.marriages)
    ):
        return set()
    found = set()
    for link in person.marriages:
        worker = case.people[link.spouse]
        if (
            link.ended == "divorce"
            and link.end - link.start >= TEN_YEARS
            and now - link.end >= TWO_YEARS
            and now - worker.born >= AGE_62
            and record_pays(case, worker, now) is None
        ):
            half = amount_from_a_claim(case, worker, now) / 2
            if half > own_amount(case, person, now):
                found.add(worker.id)
    return found


#: Reasons 2 to 5, each asked for a living person and a month. A rule gives
#: the workers on whose records ``price`` can go wrong.
RULES = {
    2: disabled_with_more,
    3: is_stepchild,
    4: married_briefly,
    5: divorced_and_not_paid,
}


def records_used(
    case: Case, first: int, last: int
) -> dict[int, set[tuple[int, bool]]]:
    """By person, the others' records that ``price`` has them on.

    Each with whether the worker is alive, because a widow's or widower's
    benefit is another one than a spouse's.
    """
    used = {}
    for now, places, _ in follow(case, last):
        for worker, person in places if now >= first else ():
            if worker != person:
                record = worker, case.people[worker].lives(now)
                used.setdefault(person, set()).add(record)
    return used


def began_wrongly(
    case: Case,
    person: Person,
    rule: Callable[[Case, Person, int], set[int]],
    used: set[tuple[int, bool]],
    first: int,
) -> bool:
    """Whether the rule held before ``first`` for a benefit that goes on.

    The law starts that benefit in another month than ``price``, and 402(q)
    reduces it for good by the age at its start. A start at full retirement
    age or later brings no reduction, so nothing is left of it.
    """
    full = person.born + case.law.fra_months(person.born // 12)
    begun = first if person.first_date is None else person.first_date
    return any(
        (worker, case.people[worker].lives(now)) in used
        for now in range(begun, min(first, full))
        for worker in rule(case, person, now)
    )


def found_in(
    case: Case, first: int, last: int
) -> Iterator[tuple[int, int, int]]:
    """Reason, month and person, with each person's first month for it."""
    for w in case.bases:
        if small_child_year(case.people, case.people[w]):
            yield 1, max(first, case.people[w].disable), w
    used = records_used(case, first, last)
    for person in case.people.values():
        months = [n for n in range(first, last + 1) if person.lives(n)]
        others = used.get(person.id, set())
        for reason, rule in RULES.items():
            when = next((n for n in months if rule(case, person, n)), None)
            if others and began_wrongly(case, person, rule, others, first):
                when = first
            if when is not None:
                yield reason, when, person.id


def not_covered(
    lives: Lives,
    laws: Iterable[SSAParameters],
    increases: Mapping[int, object],
    first: int,
    last: int,
) -> pd.DataFrame:
    """Five kinds of families that ``price`` can't pay as the law does.

    One row for each family and each of the ``REASONS``: the first month from
    ``first`` to ``last`` in which it holds under any of the ``laws``, and
    the person for whom it does, of several the one with the lowest number.
    The month is ``first`` too if the reason held only before it, but for a
    benefit that ``price`` still pays from ``first`` to ``last``, reduced for
    another age than the law's. An amount need not be wrong: reasons 3 and 4
    don't ask whether anything is due, and reason 2 compares amounts before
    the reduction for age and the family maximum.
    """
    families, earliest = family_numbers(lives), {}
    for law in laws:
        case = case_of(lives, law, increases, first, last)
        for reason, *found in found_in(case, first, last):
            key = families[found[1]], reason
            earliest[key] = min(found, earliest.get(key, found))
    rows = [
        (*key, person, now) for key, (now, person) in sorted(earliest.items())
    ]
    return pd.DataFrame(rows, columns=list(COLUMNS)).astype("int64")
