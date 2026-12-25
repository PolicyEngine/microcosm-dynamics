"""Names eight kinds of families that ``price`` can't pay as the law does.

``price`` stops at the first of these reasons. It doesn't see the others and
pays amounts that can be wrong, so ask ``not_covered`` before it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import replace
from fractions import Fraction
from math import inf

import pandas as pd
from joined_run_invented.book import Lives, family_numbers
from joined_run_invented.price import (
    AGE_18,
    AGE_60,
    AGE_62,
    TEN_YEARS,
    WIDOWS,
    Case,
    Marriage,
    Past,
    Person,
    Place,
    beneficiary,
    care_child,
    case_of,
    first_amount,
    follow,
    marriages_to_try,
    married_for,
    options_for,
    record_at,
    record_kind,
    small_child_year,
    start_of,
    widow_period,
    year_month,
)

from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.track_b.gross_benefits import (
    FamilyConfigurationUnsupported,
    FamilyKind,
    Role,
    family_benefits,
)

REASONS = {
    1: "a disabled worker with a small child and a year without pay",
    2: "a disabled person who could get more on another's record",
    3: "a stepchild of a worker who is paid or dead",
    4: "a benefit soon after the wedding",
    5: "a divorced spouse of a worker who hasn't claimed yet",
    6: "a former spouse of two workers, who may be due another amount",
    7: "a widow or widower who married again after 60",
    8: "a former spouse with ten years only over two marriages to a worker",
}
#: The month's places by (worker, person), and who is refused: ``follow``.
Month = tuple[int, dict[tuple[int, int], Place], set[int]]
#: A disabled widow's or widower's age in months, 42 U.S.C. 402(e)(1)(B)(ii).
AGE_50 = 12 * 50
#: Months of marriage before a death, 416(c) and (g), and before a spouse's
#: benefit, 416(b) and (f).
NINE_MONTHS, ONE_YEAR = 9, 12
#: Months from the divorce to a benefit on an unpaid worker's record,
#: 402(b)(4)(A) and (c)(4)(A).
TWO_YEARS = 24
#: Months in which a widow's or widower's disability has to begin, 402(e)(4).
SEVEN_YEARS = 84
#: What somebody gets for the care of the worker's child instead.
CARE_ROLE = {
    Role.DIVORCED_SPOUSE: Role.SPOUSE_CHILD_IN_CARE,
    Role.WIDOW: Role.MOTHER_FATHER,
    Role.SURVIVING_DIVORCED_SPOUSE: Role.MOTHER_FATHER,
}
COLUMNS = ("family", "reason", "person_id", "month")


def record_pays(case: Case, worker: Person, now: int) -> FamilyKind | None:
    """What an insured worker's record pays this month, if it pays."""
    return record_kind(worker, now) if worker.id in case.bases else None


def own_amount(case: Case, person: Person, now: int) -> Fraction:
    """The person's own basic amount, before any reduction for age."""
    if record_pays(case, person, now) is None:
        return Fraction(0)
    return case.record(person.id, now)[0].pia


def disabled_from(person: Person) -> int:
    """The first month in which the disability can have begun.

    We take it to be in the year of the award, and the book doesn't say when.
    So its January counts, which can name somebody without need.
    """
    return person.disable - person.disable % 12


def disabled_in_time(case: Case, person: Person, worker: Person) -> bool:
    """402(e)(4) and (f)(4): within 84 months after the worker's death.

    They count from the last month with their child in care if that is later,
    because of the mother's or father's benefit.
    """
    if person.disable is None or worker.death is None:
        return person.disable is not None
    since = range(person.disable, worker.death - 1, -1)
    cared = (
        now
        for now in since
        if care_child(case.people, person.id, worker.id, now) is not None
    )
    last = next(cared, worker.death)
    return disabled_from(person) <= last + SEVEN_YEARS


def came_late(
    case: Case, person: Person, wedding: Marriage, worker: Person
) -> bool:
    """402(e)(3) and (f)(3): whether it leaves the worker's record as it was.

    That's a wedding from 60 on, or from 50 on if disabled by then and in time
    for a benefit on that record.
    """
    age = wedding.start - person.born
    return age >= AGE_60 or (
        age >= AGE_50
        and person.disable is not None
        and disabled_from(person) <= wedding.start
        and disabled_in_time(case, person, worker)
    )


def without_late_wedding(case: Case, person: Person, now: int) -> Person:
    """The person as a widow or widower, if this month's marriage came late.

    For the law such a wedding never happened. That leaves every earlier
    marriage as it was, also one that came after 60 itself: each can give a
    benefit on its own worker's record. The person is the same one if no
    record is left as it was.
    """
    current = next((m for m in person.marriages if m.in_force(now)), None)
    if current is None:
        return person
    kept = tuple(
        link
        for link in person.marriages
        if link is not current
        and came_late(case, person, current, case.people[link.spouse])
    )
    return replace(person, marriages=kept) if kept else person


def amounts_while_disabled(
    case: Case, person: Person, now: int
) -> Iterator[tuple[int, Fraction]]:
    """What a spouse's or former ones' records could give, with the worker.

    Not rounded, and not reduced for age, except for widows and widowers under
    60: half of a living worker's amount, 402(b) and (c); 75 percent of a dead
    one's for the parent of a child under 16, 402(g); and for a widow or
    widower the whole amount with the worker's credits, 402(e) and (f), or
    71.5 percent of it under 60, 402(q)(1) and (6), if disabled in time.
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
            or married_for(person, link, now).this >= TEN_YEARS
        )
        if kind is not FamilyKind.SURVIVOR:
            if (long_enough and age >= AGE_62) or (married and child):
                yield worker.id, state.pia / 2
            continue
        if child:
            yield worker.id, state.pia * 3 / 4
        if long_enough and (
            age >= AGE_60
            or age >= AGE_50
            and disabled_in_time(case, person, worker)
        ):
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
    """416(b), (c), (f) and (g), without most of what else the law accepts.

    A child together counts here. Not asked: benefits that the person had or
    could have had before the wedding, an adoption, an accident, and a second
    wedding of the same two, 416(k). So this can name them without need.
    """
    found = set()
    for link in person.marriages:
        then, worker = now, case.people[link.spouse]
        if link.ended == "death" and link.end <= now:
            then = link.end
            brief = married_for(person, link, now).this < NINE_MONTHS
        else:
            brief = (
                link.in_force(now)
                and married_for(person, link, now).this < ONE_YEAR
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


def claim_not_needed(case: Case, link: Marriage, now: int) -> bool:
    """402(b)(4)(A): the worker isn't paid, is 62 and long divorced."""
    worker = case.people[link.spouse]
    return (
        now - link.end >= TWO_YEARS
        and now - worker.born >= AGE_62
        and record_pays(case, worker, now) is None
    )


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
            and married_for(person, link, now).this >= TEN_YEARS
            and claim_not_needed(case, link, now)
        ):
            half = amount_from_a_claim(case, worker, now) / 2
            if half > own_amount(case, person, now):
                found.add(worker.id)
    return found


def ten_years_only_together(case: Case, person: Person, now: int) -> set[int]:
    """416(d): marriages to one worker that reach ten years only as a sum.

    Nobody has read yet which gap between the two still counts, so any gap
    does here. This doesn't ask whether anything is due.
    """
    age, found = now - person.born, set()
    single = without_late_wedding(case, person, now)
    kind = record_kind(person, now)
    latest = {}
    for link in marriages_to_try(single, now):
        latest.setdefault(link.spouse, link)
    for link in latest.values():
        worker, length = case.people[link.spouse], married_for(
            person, link, now
        )
        divorced = link.ended == "divorce" and not link.in_force(now)
        if not (divorced and length.longest < TEN_YEARS <= length.together):
            continue
        pays = record_pays(case, worker, now)
        if pays is FamilyKind.SURVIVOR:
            disabled = kind is FamilyKind.DISABILITY
            could = age >= AGE_60 or (
                disabled
                and age >= AGE_50
                and disabled_in_time(case, person, worker)
            )
        else:
            # A late wedding ends what a living worker's record gives.
            could = (
                single is person
                and age >= AGE_62
                and kind is not None
                and (
                    pays is not None
                    or claim_not_needed(case, link, now)
                    and amount_from_a_claim(case, worker, now) > 0
                )
            )
        if could:
            found.add(worker.id)
    return found


#: Reasons 2 to 5 and 8, each asked for a living person and a month. A rule
#: gives the workers on whose records ``price`` can go wrong.
RULES = {
    2: disabled_with_more,
    3: is_stepchild,
    4: married_briefly,
    5: divorced_and_not_paid,
    8: ten_years_only_together,
}


def records_used(
    case: Case, months: Iterable[Month], first: int
) -> dict[int, set[tuple[int, bool]]]:
    """By person, the others' records that ``price`` has them on.

    Each with whether the worker is alive, because a widow's or widower's
    benefit is another one than a spouse's. A mother's or father's benefit is
    never reduced for age, so it doesn't matter when that one began.
    """
    used = {}
    for now, places, _ in months:
        for (worker, person), place in places.items() if now >= first else ():
            if worker != person and place.role is not Role.MOTHER_FATHER:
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
    begun = first if person.first_date is None else person.first_date
    for now in range(begun, first):
        for worker in rule(case, person, now):
            alive = case.people[worker].lives(now)
            # A widow's or widower's full age can come earlier, 416(l)(2).
            full = person.born + (
                case.law.fra_months(person.born // 12)
                if alive
                else AGE_60 + widow_period(person)
            )
            if now < full and (worker, alive) in used:
                return True
    return False


def ways_to_pay(place: Place) -> list[Place]:
    """The benefits whose larger one this record pays, with nobody else on it.

    With the worker's child in care, a widow's or widower's reduction for age
    can't go below what a mother or father gets, 402(q)(5)(D), and a divorced
    spouse gets what a wife or husband with the child does, 402(q)(5)(A)(ii).
    So the child counts without being on the record, where it would bring in
    the family maximum.
    """
    alone = place._replace(child=None)
    if place.child is None or place.role not in CARE_ROLE:
        return [alone]
    care = Place(place.worker, CARE_ROLE[place.role])
    return [alone, care] if place.role in WIDOWS else [care]


def dollars_from(case: Case, person: Person, place: Place, now: int) -> float:
    """What this record alone pays the person besides the own benefit.

    Infinite if the payment rules refuse the record.
    """
    states = {
        w: case.record(w, now)
        for w in (place.worker, person.id)
        if record_pays(case, case.people[w], now)
    }
    found = []
    for way in ways_to_pay(place):
        try:
            result = family_benefits(
                states[place.worker][0],
                [beneficiary(way, person, states)],
                payment_month=year_month(now),
                params=case.law,
                standalone=True,
            )
        except FamilyConfigurationUnsupported:
            return inf
        found.append(result.beneficiaries[0].whole_dollar_auxiliary)
    return max(found)


def largest(
    case: Case, person: Person, options: list[Place], past: Past, now: int
) -> float:
    """402(k)(2)(B): the most that one of these records pays.

    ``past`` keeps the months in which each record could pay, used or not. We
    assume that the reduction for age counts from the first of them, as if
    everybody had claimed on each record then. The statute leaves that open;
    20 CFR 404.411(a) and 404.407(e) point to it. A divorced spouse's months
    start with the claim, never at 62, 402(q)(6)(A)(ii). Of two marriages to
    the same person the later one counts.
    """
    found = [0]
    for place in {place.worker: place for place in options[::-1]}.values():
        start = start_of(case, person, place, past, now)
        place = place._replace(start=start)
        found.append(dollars_from(case, person, place, now))
    return max(found)


def on_another_record(
    case: Case, person: Person, months: Iterable[Month], first: int
) -> dict[int, int]:
    """The first month for reasons 6 and 7, for somebody with two marriages.

    It compares what the place in ``price`` pays with the largest of the
    person's records, and that with the largest if a late wedding doesn't
    count. A month that ``price`` refuses has no amount to compare.
    """
    found, law, widowed = {}, *(Past({}, {}, {}, {}) for _ in range(2))
    for now, places, refused in months:
        if not person.lives(now):
            continue
        before = without_late_wedding(case, person, now)
        if record_kind(person, now) is FamilyKind.DISABILITY:
            # ``price`` pays only the own benefit, and reason 2 is about that.
            more = disabled_with_more(case, before, now)
            more -= disabled_with_more(case, person, now)
            reasons = {7: any(not case.people[w].lives(now) for w in more)}
        else:
            pays = {
                w for w in case.bases if record_pays(case, case.people[w], now)
            }
            options = options_for(case, person, pays, now)
            others = [
                place
                for place in options_for(case, before, pays, now)
                if place.role in WIDOWS and place not in options
            ]
            here = [
                dollars_from(case, person, place, now)
                for (worker, who), place in places.items()
                if who == person.id != worker and place.role is not Role.CHILD
            ]
            most = largest(case, person, options, law, now)
            late = largest(case, person, options + others, widowed, now)
            reasons = {6: most != sum(here), 7: late != most}
        if now >= first and person.id not in refused:
            for reason in (r for r, holds in reasons.items() if holds):
                found.setdefault(reason, now)
    return found


def found_in(
    case: Case, first: int, last: int
) -> Iterator[tuple[int, int, int]]:
    """Reason, month and person, with each person's first month for it."""
    for w in case.bases:
        if small_child_year(case.people, case.people[w]):
            yield 1, max(first, case.people[w].disable), w
    every = list(follow(case, last))
    used = records_used(case, every, first)
    for person in case.people.values():
        if len(person.marriages) > 1:
            found = on_another_record(case, person, every, first)
            for reason, when in found.items():
                yield reason, when, person.id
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
    """Eight kinds of families that ``price`` can't pay as the law does.

    One row for each family and each of the ``REASONS``: the first month from
    ``first`` to ``last`` in which it holds under any of the ``laws``, and
    the person for whom it does, of several the one with the lowest number.
    The month is ``first`` too if the reason held only before it, but for a
    benefit that ``price`` still pays from ``first`` to ``last``, reduced for
    another age than the law's. An amount need not be wrong: reasons 3, 4
    and 8 don't ask whether anything is due, reason 2 compares amounts before
    the reduction for age and the family maximum, and 2, 4 and 5 leave out
    some of what the law asks or accepts. The README has the list. Reasons 6 and 7
    compare what each record pays by itself, without the family maximum.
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
