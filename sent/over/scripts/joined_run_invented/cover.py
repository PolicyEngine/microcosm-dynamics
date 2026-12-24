"""Names the families that ``price`` can't pay as the law does.

``price`` stops at the first of these reasons. It doesn't see the others and
pays amounts that can be wrong, so ask ``not_covered`` before it.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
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
) -> Iterator[Fraction]:
    """What the record of a spouse or of former ones could give this month.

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
                yield state.pia / 2
            continue
        if child:
            yield state.pia * 3 / 4
        if long_enough and age >= AGE_50:
            share = 1 if age >= AGE_60 else Fraction(715, 1000)
            yield (credited or state.pia) * share


def disabled_with_more(case: Case, person: Person, now: int) -> bool:
    """402(b), (c) and (e) to (g): ``price`` pays only the own benefit."""
    if record_kind(person, now) is not FamilyKind.DISABILITY:
        return False
    offered = max(amounts_while_disabled(case, person, now), default=0)
    return offered > own_amount(case, person, now)


def still_tied(link: Marriage, now: int) -> bool:
    """A divorce ends the tie to a stepchild, and a death doesn't."""
    dead = link.ended == "death" and link.end <= now
    return dead or link.in_force(now)


def is_stepchild(case: Case, child: Person, now: int) -> bool:
    """416(e): on the record of a parent's spouse, who is paid or dead."""
    if now - child.born >= AGE_18 or child.has_married(now):
        return False
    return any(
        link.spouse not in child.parents
        and still_tied(link, now)
        and (link.end is None or child.born < link.end)
        and record_pays(case, case.people[link.spouse], now) is not None
        for parent in child.parents
        for link in case.people[parent].marriages
    )


def child_together(case: Case, one: int, other: int, now: int) -> bool:
    """Whether the two have had a child by this month, of whatever age."""
    return any(
        p.born <= now and {one, other} == set(p.parents)
        for p in case.people.values()
    )


def married_briefly(case: Case, person: Person, now: int) -> bool:
    """416(b), (c), (f) and (g), without what else the law accepts.

    That is a child together, which counts here, and certain earlier benefits,
    which the book doesn't show.
    """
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
            return True
    return False


def amount_from_a_claim(case: Case, worker: Person, now: int) -> Fraction:
    """The basic amount if the worker claimed this month; 0 if not insured."""
    claimant = replace(worker, retire=now, early=0, late=0)
    basis = first_amount(claimant, case.law)
    if basis is None:
        return Fraction(0)
    return record_at(claimant, basis, now, case.law, case.increases)[0].pia


def divorced_and_not_paid(case: Case, person: Person, now: int) -> bool:
    """402(b)(4)(A) and (c)(4)(A): a benefit before the worker's own claim."""
    if (
        now - person.born < AGE_62
        or record_kind(person, now) is None
        or any(link.in_force(now) for link in person.marriages)
    ):
        return False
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
                return True
    return False


#: Reasons 2 to 5, each asked for a living person and a month.
RULES = {
    2: disabled_with_more,
    3: is_stepchild,
    4: married_briefly,
    5: divorced_and_not_paid,
}


def found_in(
    case: Case, first: int, last: int
) -> Iterator[tuple[int, int, int]]:
    """Reason, month and person, with each person's first month for it."""
    for w in case.bases:
        if small_child_year(case.people, case.people[w]):
            yield 1, max(first, case.people[w].disable), w
    for person in case.people.values():
        months = [n for n in range(first, last + 1) if person.lives(n)]
        for reason, rule in RULES.items():
            when = next((n for n in months if rule(case, person, n)), None)
            if when is not None:
                yield reason, when, person.id


def not_covered(
    lives: Lives,
    laws: Iterable[SSAParameters],
    increases: Mapping[int, object],
    first: int,
    last: int,
) -> pd.DataFrame:
    """The families that ``price`` can't pay as the law does, and why.

    One row for each family and each of the ``REASONS``: the first month from
    ``first`` to ``last`` in which it holds under any of the ``laws``, and
    the person for whom it does, of several the one with the lowest number.
    Months before ``first`` aren't looked at. Reasons 3 and 4 don't ask
    whether anything is due, so an amount need not be wrong.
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
