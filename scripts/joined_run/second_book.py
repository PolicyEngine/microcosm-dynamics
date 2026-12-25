"""Holds the older book of benefits against the new one, person by person.

The older book is the projection from 2024: a person's monthly amounts go
from one December to the next, by whole years, and a table of December has
the benefit for November. The new book pays by the month, from workers'
records. :func:`compare_with_2024` compares them for each November.

**Without a reason** the older amount lies above the new one by 0 to a limit
that comes from rounding alone. **With a reason** that amount is worked out
once more, here, and that takes the older amount's place. It comes from the
book of lives, the first table, the opening and the float formulas of
``ss/benefits.py``, and never from the module that priced the new book. The
reasons are a closed list, :data:`REASONS`. Anything else is a difference
that nobody explains, and :func:`require_amounts` stops there.

A reason replaces only the part of the older amount that it touches: the own
benefit, or what is paid on other people's records. Where both books agree,
no reason is named, even if one would hold.

Two family benefits on one record are scaled to the family maximum. If the
maximum cuts them and one of these people has an own benefit too, the law
hands their share to the others, and that isn't built a second time here:
such rows are counted and not compared (:data:`MAXIMUM_AND_OWN_BENEFIT`).

A month is 12 x year + month - 1.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from fractions import Fraction
from functools import cache
from math import inf

import pandas as pd
from joined_run_invented.price import stand_in_insured

from populace_dynamics.joined.opening_records import most_below, raised
from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    cohort_year,
    first_full_month,
    month_index,
    month_reached,
    year_month,
)
from populace_dynamics.ss.benefits import (
    delayed_credit,
    early_reduction,
    pia,
    spousal_benefit,
    widow_benefit,
)
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.ss.statutory_aime import aime
from populace_dynamics.track_b.gross_benefits import (
    FamilyKind,
    InsuredAtDeath,
    WorkerRecord,
    record_state,
    widow_reduction_period_months,
)

__all__ = [
    "MAXIMUM_AND_OWN_BENEFIT",
    "REASONS",
    "STATUSES",
    "compare_with_2024",
    "require_amounts",
]

CLAIM = "claim_after_2024"
UNCLAIMED = "worker_never_claimed"
ORPHAN = "child_of_a_dead_worker"
CARE = "child_in_care"
FORMER = "former_spouse"
ADULT_CHILD = "adult_child"
WHOLE_YEARS = "age_in_whole_years"
RECOVERY = "recovery"
DECEMBER = "death_in_december"
#: Why the two books can differ. Nothing is ever added to this list to let a
#: run pass.
REASONS = (
    CLAIM,
    UNCLAIMED,
    ORPHAN,
    CARE,
    FORMER,
    ADULT_CHILD,
    WHOLE_YEARS,
    RECOVERY,
    DECEMBER,
)
MAXIMUM_AND_OWN_BENEFIT = "maximum_and_own_benefit"
#: What a row can say. Only "unexplained" stops the run.
STATUSES = ("agrees", "explained", "refused", "not_compared", "unexplained")

KINDS = ("retirement", "disability", "survivors", "dependents")
#: How far below the unrounded amount a row can lie, in dollars: 1 for an
#: amount of the file, 1.30 for any row that a formula works out.
_FILE_ROW, _OTHER_ROW = Fraction(1), Fraction(13, 10)
#: Dollars this close are the same: a computer's own loss.
_SAME = 1e-6
_START = month_index(2024, 12)
_AGE_16, _AGE_18, _AGE_60, _AGE_62, _AGE_70 = (
    12 * n for n in (16, 18, 60, 62, 70)
)
_TEN_YEARS = 120
#: 42 U.S.C. 423(a)(1): paid for so many months after the disability ended.
_AFTER_RECOVERY = 2
_MOST_CREDITS = 60


# People


@dataclass(frozen=True)
class _Link:
    """One side of a marriage."""

    spouse: int
    start: int
    end: float
    ended: str


@dataclass(frozen=True)
class _Person:
    """What the book says about somebody."""

    id: int
    birth: date
    #: The month from which on ages count.
    born: int
    death: float
    plan: str | None
    claim_age: int | None
    parents: tuple[int, ...]
    links: tuple[_Link, ...]
    #: The last disability's end, if it ended.
    recovered: float
    #: Deaths of partners without a row.
    alone: tuple[int, ...]
    pay: Mapping[int, float] = field(repr=False)

    @property
    def cohort(self) -> int:
        return cohort_year(self.birth)

    def reaches(self, months: int) -> int:
        return month_reached(self.birth, months)

    def planned(self) -> float:
        """The first month of a planned retirement benefit."""
        if self.plan != "drawn":
            return inf
        return max(
            self.reaches(self.claim_age), first_full_month(self.birth, _AGE_62)
        )


def _or(cell: object, other: object) -> object:
    return other if pd.isna(cell) else cell


def _by_id(table: pd.DataFrame, key: str = "person_id") -> dict[int, list]:
    out: dict[int, list] = {}
    for row in table.itertuples(index=False):
        out.setdefault(int(getattr(row, key)), []).append(row)
    return out


def _people(book) -> dict[int, _Person]:
    """The book's people, read here and not by the pricing's own look-up."""
    links = _by_id(book.marriages)
    periods = _by_id(book.disability_periods)
    events = book.events[book.events["kind"] == "partner_death"]
    alone, pay = _by_id(events), {}
    known = book.pay.dropna(subset=["labor"])
    for one, year, labor in zip(
        known["person_id"], known["year"], known["labor"], strict=True
    ):
        pay.setdefault(int(one), {})[int(year)] = float(labor)
    found = {}
    for row in book.people.itertuples(index=False):
        one = int(row.person_id)
        birth = date(row.birth_year, row.birth_month, row.birth_day)
        last = max(
            periods.get(one, ()), key=lambda p: p.award_month, default=None
        )
        found[one] = _Person(
            id=one,
            birth=birth,
            born=month_reached(birth, 0),
            death=_or(row.death_month, inf),
            plan=_or(row.claim_plan, None),
            claim_age=_or(row.claim_age_months, None),
            parents=tuple(
                int(parent)
                for parent in (
                    row.parent_person_id,
                    row.second_parent_person_id,
                )
                if not pd.isna(parent)
            ),
            links=tuple(
                _Link(
                    int(m.spouse_person_id),
                    int(m.start_month),
                    _or(m.end_month, inf),
                    m.ended,
                )
                for m in sorted(
                    links.get(one, ()), key=lambda m: -m.start_month
                )
            ),
            recovered=inf if last is None else _or(last.end_month, inf),
            alone=tuple(int(e.month) for e in alone.get(one, ())),
            pay=pay.get(one, {}),
        )
    return found


# Records and rights


@dataclass(frozen=True)
class _Record:
    """A worker's full benefit in a month, and what others can get on it."""

    worker: int
    #: "file", "claim" or "death": how the record began.
    origin: str
    full: Fraction
    #: The own benefit over the full one, with all credits.
    factor: float
    first: int
    eligible: int
    at_eligibility: Fraction
    #: An average and the first month, for a disability record of the file.
    average: int | None = None
    disabled_since: int | None = None


@dataclass(frozen=True)
class _Right:
    """What somebody can be paid on another's record."""

    record: _Record
    #: Before the family maximum, any cut for age and any own benefit.
    original: float
    #: The amount over the own benefit, from the share of the original one
    #: that the family maximum leaves, and from that of a mother or father.
    amount: Callable[[float, float], float]
    reasons: frozenset[str]
    #: Former spouses are outside the family maximum, 403(a)(3)(C).
    counts: bool = True
    #: What the original amount would be for a mother or father instead.
    as_parent: float | None = None


@dataclass(frozen=True)
class _Answer:
    """The amount that a reason gives, by its two parts."""

    own: float
    others: float
    own_reasons: frozenset[str]
    other_reasons: frozenset[str]
    skipped: bool = False


class _November:
    """Everybody's amounts for one November, by the reasons' own rules."""

    def __init__(
        self,
        people: Mapping[int, _Person],
        first: Mapping[int, object],
        opening,
        homes: Mapping[tuple[int, int], int],
        law: SSAParameters,
        increases: Mapping[int, Fraction],
        year: int,
    ):
        self.people, self.first, self.law = people, first, law
        self.year, self.now = year, month_index(year, 11)
        self.increases = increases
        self.up = 1.0
        for each in range(2024, year):
            self.up *= 1 + float(increases[each]) / 100
        self.rows = {
            int(row.worker_id): row
            for row in opening.records.itertuples(index=False)
        }
        self.files = _by_id(
            opening.file_amounts[opening.file_amounts["kind"] != "own"]
        )
        self.places = _by_id(opening.places)
        self.closed = {
            (int(row.worker_id), int(row.person_id))
            for row in opening.closed_rights.itertuples(index=False)
        }
        self.recovered_homes = {
            homes.get((one, year_))
            for one, person in people.items()
            if person.recovered < inf
            for year_ in [int(person.recovered) // 12]
            if year_ <= year
        }
        self.homes = homes
        self.children: dict[frozenset[int], list[_Person]] = {}
        for person in people.values():
            if len(person.parents) == 2:
                pair = frozenset(person.parents)
                self.children.setdefault(pair, []).append(person)
        self.record = cache(self._record)
        #: The older book's table of this December, by person.
        self.older: Mapping[int, object] = {}

    # Own benefits

    def paid_own(self, one: int) -> float:
        """The file's own benefit, raised, whether it still runs or not."""
        row = self.first.get(one)
        if row is None:
            return 0.0
        return (row.monthly_retirement + row.monthly_disability) * self.up

    def own_ends(self, person: _Person) -> float:
        """The last month of a disability benefit after a recovery."""
        return person.recovered + _AFTER_RECOVERY

    def is_disabled(self, person: _Person) -> bool:
        """Paid for a disability this month, so no claim plan counts."""
        row = self.first.get(person.id)
        if row is None or not row.monthly_disability > 0:
            return False
        full = person.reaches(self.law.fra_months(person.cohort))
        return self.now <= self.own_ends(person) and self.now < full

    def claimed(self, person: _Person) -> bool:
        """Whether a claim counts for a spouse's benefit, too."""
        row = self.first.get(person.id)
        if self.now < first_full_month(person.birth, _AGE_62):
            return False
        if row is not None and row.monthly_disability > 0:
            # It turns into a retirement benefit at full retirement age.
            full = person.reaches(self.law.fra_months(person.cohort))
            if person.recovered == inf:
                return full <= self.now
        return person.plan in ("file", "never") or (
            person.planned() <= self.now
        )

    def claim_first(self, person: _Person) -> int:
        """The month in which a spouse's claim counts from."""
        at_62 = first_full_month(person.birth, _AGE_62)
        row = self.first.get(person.id)
        if row is not None and row.monthly_disability > 0:
            full = person.reaches(self.law.fra_months(person.cohort))
            if person.recovered == inf:
                return max(at_62, full)
        if person.plan == "drawn":
            return max(at_62, int(person.planned()))
        return at_62

    def claims_here(self, person: _Person) -> bool:
        """``claim_after_2024``: an own claim that came after the start."""
        row = self.first.get(person.id)
        return (
            _START < person.planned() <= self.now
            and person.planned() < person.death
            and not (row is not None and row.monthly_disability > 0)
        )

    def career_record(
        self, person: _Person, origin: str, month: int
    ) -> _Record | None:
        """A record from the book's yearly pay, or None if not insured."""
        law, cohort, dated = self.law, person.cohort, {}
        age, eligible = month - person.born, cohort + 62
        if origin == "death" and age < _AGE_62:
            dated = {"death_year": month // 12}
            eligible = min(eligible, month // 12)
        # Pay counts up to the year before a claim, or that of the death.
        last = month // 12 - (origin == "claim")
        pay = {y: v for y, v in person.pay.items() if y <= last}
        if not stand_in_insured(pay, eligible, cohort):
            return None
        start = Fraction(
            round(10 * pia(aime(pay, cohort, law, **dated), eligible, law)), 10
        )
        months = age - law.fra_months(cohort)
        factor = 1 + self._credit(months, cohort)
        if origin == "claim":
            factor -= early_reduction(-months, law)
        return _Record(
            person.id,
            origin,
            self._raised(start, eligible),
            factor,
            month,
            eligible,
            start,
        )

    def _credit(self, months: int, cohort: int) -> float:
        """402(w)(2): credits run from full retirement age to 70.

        ``delayed_credit`` stops at the law's ``max_delayed_months`` too, 48
        by default. Whoever was born before 1943 has up to 60 months, and the
        projection's start sets it so.
        """
        law = replace(self.law, max_delayed_months=_MOST_CREDITS)
        return delayed_credit(months, cohort, law)

    def _raised(self, amount: Fraction, eligible: int) -> Fraction:
        """An amount of the first eligibility at this November's level."""
        return raised(
            amount, [self.increases[y] for y in range(eligible, self.year)]
        )

    def _record(self, one: int) -> _Record | None:
        """The record on which others can be paid this month, if any."""
        person = self.people.get(one)
        if person is None:
            return None
        row, now, law = self.rows.get(one), self.now, self.law
        if row is not None:
            if min(now, person.death) > self.own_ends(person):
                return None
            start = Fraction(int(row.eligibility_dimes), 10)
            eligible = int(row.eligibility_year)
            factor = (
                1
                - early_reduction(int(row.reduction_months), law)
                + self._credit(int(row.credit_months), person.cohort)
            )
            return _Record(
                one,
                "file",
                self._raised(start, eligible),
                factor,
                int(row.first_month),
                eligible,
                start,
                _or(row.aime, None),
                _or(row.first_disability_month, None),
            )
        if self.paid_own(one) > 0:
            return None  # An amount without a record.
        if self.claims_here(person):
            return self.career_record(person, "claim", int(person.planned()))
        if person.death <= now and person.plan != "never":
            return self.career_record(person, "death", int(person.death))
        return None

    def own(self, person: _Person) -> tuple[float, frozenset[str]]:
        """The own benefit and the reasons why the older one is another."""
        paid = self.paid_own(person.id)
        if paid > 0:
            if person.recovered // 12 <= self.year:
                left = paid if self.now <= self.own_ends(person) else 0.0
                return left, frozenset({RECOVERY})
            return paid, frozenset()
        if not self.claims_here(person):
            return 0.0, frozenset()
        record = self.record(person.id)
        if record is None:
            return 0.0, frozenset({CLAIM})
        factor, month = record.factor, record.first
        if factor > 1 and self.now - person.born < _AGE_70:
            # 402(w)(3): in the year of the claim only the months of waiting
            # before its January count.
            january = self.now - self.now % 12
            months = month - person.born - self.law.fra_months(person.cohort)
            months -= max(0, month - january)
            factor = 1 + self._credit(months, person.cohort)
        return float(record.full) * factor, frozenset({CLAIM})

    # What is paid on other people's records

    def file_amounts(
        self, person: _Person
    ) -> tuple[float, frozenset[str], bool]:
        """What still runs of the file's amounts on others' records."""
        total, reasons, now = 0.0, set(), self.now
        rows = self.files.get(person.id, ())
        back = 0.0
        if person.recovered // 12 <= self.year and rows:
            reasons.add(RECOVERY)
            if now > self.own_ends(person):
                back = self.paid_own(person.id) * (person.id in self.rows)
        for row in rows:
            last = _or(row.last_month, inf)
            if row.role == "carer":
                reasons.add(CARE)
            if row.kind == "dependents":
                worker = self._payer(person, row)
                if worker is not None:
                    last = min(last, worker.death - 1, self.own_ends(worker))
                    if worker.recovered // 12 <= self.year:
                        reasons.add(RECOVERY)
                if row.role in ("adult", "carer"):
                    last = min([last, *(m - 1 for m in person.alone)])
            if row.role in ("child", "adult_child"):
                home = self.homes.get((person.id, self.year))
                if home in self.recovered_homes:
                    reasons.add(RECOVERY)
            ended = self.own_ends(person)
            if (
                (row.kind, row.role) == ("survivors", "adult")
                and now > ended
                and ended + 1 - person.born < _AGE_60
            ):
                continue
            if now <= last:
                total += row.dollars * self.up + back
                back = 0.0
        return total, frozenset(reasons), bool(rows)

    def _payer(self, person: _Person, row) -> _Person | None:
        """Whose death or recovery ends a dependent's amount."""
        if not pd.isna(row.worker_id):
            return self.people[int(row.worker_id)]
        if row.role in ("adult", "carer"):
            for link in person.links:
                if link.start <= _START < link.end:
                    return self.people.get(link.spouse)
        return None

    def _is_shut(self, worker: int, one: int) -> bool:
        """What the file doesn't pay stays unpaid while the worker lives."""
        person = self.people[one]
        first = self.first.get(one)
        settled = person.plan == "never" or (
            first is not None and not pd.isna(first.di_conversion_year)
        )
        return (
            (worker, one) in self.closed
            or (settled and worker in self.rows)
            or any(
                _or(row.worker_id, None) == worker
                for row in self.files.get(one, ())
            )
        )

    def _young_child(self, one: int, other: int) -> bool:
        return any(
            child.born <= self.now < min(child.reaches(_AGE_16), child.death)
            and not child.links
            for child in self.children.get(frozenset((one, other)), ())
        )

    def rights(self, person: _Person) -> list[_Right]:
        """What the book gives the person on other people's records."""
        now, found = self.now, []
        if now < person.reaches(_AGE_18) and not person.links:
            for parent in person.parents:
                record = self.record(parent)
                if record is None:
                    continue
                dead = self.people[parent].death <= now
                if not dead and self._is_shut(parent, person.id):
                    if not self._has_place(parent, person.id):
                        continue
                original = float(record.full) * (0.75 if dead else 0.5)
                reasons = {ORPHAN} if dead else set()
                if record.origin == "claim":
                    reasons.add(CLAIM)
                found.append(
                    _Right(
                        record,
                        original,
                        lambda share, _, original=original: share * original,
                        frozenset(reasons),
                    )
                )
        if self.is_disabled(person):
            return found
        current = [m for m in person.links if m.start <= now < m.end]
        for link in current or person.links:
            right = self._marriage_right(person, link)
            if right is not None:
                found.append(right)
        return found

    def _has_place(self, worker: int, one: int) -> bool:
        return any(
            int(row.worker_id) == worker for row in self.places.get(one, ())
        )

    def _marriage_right(self, person: _Person, link: _Link) -> _Right | None:
        record = self.record(link.spouse)
        if record is None or link.start > self.now:
            return None
        worker, now, law = self.people[link.spouse], self.now, self.law
        dead = worker.death <= now
        long_enough = (
            link.ended != "divorce" or link.end - link.start >= _TEN_YEARS
        )
        care = self._young_child(person.id, worker.id)
        own, _ = self.own(person)
        own_record = self.record(person.id) if own else None
        full, reasons = float(record.full), set()
        if record.origin == "claim":
            reasons.add(CLAIM)
        if self.claims_here(person):
            reasons.add(CLAIM)
        if care and dead:
            reasons.add(CARE)

        if not dead:
            place = next(
                (
                    row
                    for row in self.places.get(person.id, ())
                    if int(row.worker_id) == worker.id
                ),
                None,
            )
            if place is None and self._is_shut(worker.id, person.id):
                return None
            if care and now < link.end:
                return _Right(
                    record,
                    full / 2,
                    lambda share, _: max(0.0, share * full / 2 - own),
                    frozenset(reasons),
                )
            if not (long_enough and self.claimed(person)):
                return None
            age = person.reaches(law.fra_months(person.cohort))
            first = max(record.first, self.claim_first(person))
            months = max(0, age - first)
            if place is not None:
                months = int(place.reduction_months)
            own_full = float(own_record.full) if own_record else own
            return _Right(
                record,
                full / 2,
                lambda share, _: spousal_benefit(
                    own_full, share * full, months, law
                ),
                frozenset(reasons),
                link.ended != "divorce",
            )

        divorced = link.ended == "divorce"
        if divorced:
            reasons.add(FORMER)
        elif record.origin == "death":
            reasons.add(UNCLAIMED)
        at_60 = person.reaches(_AGE_60)
        old = now >= at_60 and long_enough
        if not (old or care):
            return None
        months, own_law = 0, law
        if old:
            # The benefit starts with the death, with 60, or once an own
            # disability benefit has ended.
            starts = [at_60, int(worker.death)]
            if self.own_ends(person) < now:
                starts.append(int(self.own_ends(person)) + 1)
            span = widow_reduction_period_months(person.birth)
            months = max(0, at_60 + span - max(starts))
            own_law = replace(law, survivor_reduction_period_months=span)
            if not divorced and min(months, span) != self._older_months(
                person, span
            ):
                reasons.add(WHOLE_YEARS)
        original = full * max(1.0, record.factor) if old else 0.75 * full

        def amount(share: float, parent_share: float) -> float:
            """With the late worker's child in care the cut for age stops at
            what a mother or father gets, 402(q)(5)(D)."""
            widow = 0.0
            if old:
                widow = widow_benefit(
                    own, share * full, months, record.factor, own_law
                )
            parent = 0.75 * parent_share * full * care
            return max(widow, parent, own) - own

        return _Right(
            *(record, original, amount, frozenset(reasons), not divorced),
            as_parent=0.75 * full if old and care else None,
        )

    def _older_months(self, person: _Person, span: int) -> int | None:
        """The months to full age that the older book counts: by its age in
        whole years, in the year in which the benefit started."""
        row = self.older.get(person.id)
        if row is None:
            return None
        year = _or(row.survivor_started_year, row.year)
        return min(max(0, _AGE_60 + span - 12 * (year - row.birth_year)), span)

    # The family maximum

    def _maximum(self, record: _Record) -> float:
        """What the family can be paid beside a living worker, or in all."""
        worker = self.people[record.worker]
        dead = worker.death <= self.now
        full_age = worker.reaches(self.law.fra_months(worker.cohort))
        disabled = (
            record.disabled_since is not None and self.now < full_age
        ) and not dead
        kind = FamilyKind.RETIREMENT
        facts: dict[str, object] = {}
        if dead:
            kind = FamilyKind.SURVIVOR
            facts["insured_at_death"] = InsuredAtDeath.FULLY
        elif disabled:
            kind, facts["aime"] = FamilyKind.DISABILITY, int(record.average)
        if record.disabled_since is not None:
            facts["first_dib_entitlement"] = year_month(
                int(record.disabled_since)
            )
        state = record_state(
            WorkerRecord(
                kind=kind,
                eligibility_year=record.eligible,
                eligibility_pia=record.at_eligibility,
                cola_percents=tuple(
                    self.increases[y]
                    for y in range(record.eligible, self.year)
                ),
                worker_birth_year=worker.cohort,
                **facts,
            ),
            self.law,
        )
        return float(state.family_maximum - (0 if dead else state.pia))

    def answer(self, older: Mapping[int, object]) -> dict[int, _Answer]:
        """Everybody's amounts and reasons. ``older`` is December's table."""
        self.older = older
        now, own, files, rights = self.now, {}, {}, {}
        for one, person in self.people.items():
            if not person.born <= now < person.death:
                continue
            own[one] = self.own(person)
            files[one] = self.file_amounts(person)
            rights[one] = self.rights(person)
        # Whoever has more by the file isn't on the record, and the others'
        # shares then rise, so this takes more than one round.
        out: set[tuple[int, int]] = set()
        while True:
            on: dict[int, list[tuple[int, _Right]]] = {}
            for one, found in rights.items():
                for right in found:
                    if right.counts and (right.record.worker, one) not in out:
                        on.setdefault(right.record.worker, []).append(
                            (one, right)
                        )
            shares, parents, skipped = {}, {}, set()
            for worker, rows in on.items():
                total = sum(right.original for _, right in rows)
                left = self._maximum(rows[0][1].record)
                shares[worker] = min(1.0, left / total) if total else 1.0
                for one, right in rows:
                    if right.as_parent is not None:
                        # As a parent she would leave the others more.
                        other = total - right.original + right.as_parent
                        parents[worker, one] = min(1.0, left / other)
                if shares[worker] < 1 and len(rows) > 1:
                    if any(own[one][0] > 0 for one, _ in rows):
                        skipped |= {one for one, _ in rows}
            best, leave = {}, set()
            for one, found in rights.items():
                running, _, has_file = files[one]
                net = running
                if CLAIM in own[one][1]:
                    net = max(0.0, running - own[one][0])
                amounts = [0.0]
                for right in found:
                    worker = right.record.worker
                    share = shares.get(worker, 1.0) if right.counts else 1.0
                    parent = parents.get((worker, one), share)
                    amount = right.amount(share, parent)
                    amounts.append(amount)
                    if has_file and net > amount:
                        leave.add((worker, one))
                best[one] = max(net, *amounts)
            if leave <= out:
                break
            out |= leave
        answers = {}
        for one, amount in best.items():
            person = self.people[one]
            reasons = set(files[one][1]) | {
                reason for right in rights[one] for reason in right.reasons
            }
            if CLAIM in own[one][1] and files[one][2]:
                reasons.add(CLAIM)
            reasons |= self._events(person)
            own_reasons = set(own[one][1])
            if person.death == now + 1:
                own_reasons.add(DECEMBER)
            answers[one] = _Answer(
                own[one][0],
                amount,
                frozenset(own_reasons),
                frozenset(reasons),
                one in skipped,
            )
        return answers

    def _events(self, person: _Person) -> set[str]:
        """Reasons that hold without a right: what the older book does by the
        end of December, and survivors on whose worker's record nobody is."""
        found, december = set(), self.now + 1
        for months in (_AGE_18, _AGE_60):
            if person.reaches(months) == december:
                found.add(WHOLE_YEARS)
        first = self.first.get(person.id)
        if first is not None and not pd.isna(first.care_child_person_id):
            child = self.people[int(first.care_child_person_id)]
            if child.reaches(_AGE_16) == december:
                found.add(WHOLE_YEARS)
        if (
            first is not None
            and first.reports_disability
            and _START < person.reaches(_AGE_18) <= december
        ):
            found.add(ADULT_CHILD)
        if person.death == december or december in person.alone:
            found.add(DECEMBER)
        for link in person.links:
            worker = self.people.get(link.spouse)
            if worker is None or link.ended != "death":
                continue
            if worker.death == december:
                found.add(DECEMBER)
            elif (
                self.paid_own(worker.id) == 0
                and worker.death <= self.now
                and not self.claims_here(worker)
            ):
                found.add(UNCLAIMED)
            if (
                worker.recovered // 12 <= self.year
                and self.paid_own(worker.id) > 0
            ):
                found.add(RECOVERY)
        return found


# The comparison


def _limits(
    lives, opening, law: SSAParameters, increases: Mapping[int, Fraction]
):
    """How far below an unrounded amount a person's payments can lie."""
    records = {
        int(row["worker_id"]): row
        for row in opening.records.to_dict("records")
    }
    factors = lives.start.first_table.set_index("person_id")["claim_factor"]

    @cache
    def of_record(worker: int, year: int, whole: bool) -> Fraction:
        record, factor = records[worker], factors[worker]
        if whole:
            # The full benefit: months early or late don't belong to it.
            record = record | {"reduction_months": 0, "credit_months": 0}
            factor = 1
        return most_below(record, factor, year, law=law, increases=increases)

    def limits(rows: Iterable, year: int) -> tuple[Fraction, Fraction]:
        """For the older amount, and for one that a reason gives."""
        by_reason = extra = Fraction()
        for row in rows:
            worker = None if pd.isna(row.worker_id) else int(row.worker_id)
            if row.source == "file":
                by_reason += _FILE_ROW
            elif worker == row.person_id and worker in records:
                by_reason += of_record(worker, year, False)
            else:
                by_reason += _OTHER_ROW
                if worker in records:
                    extra += of_record(worker, year, True)
        return by_reason + extra, by_reason

    return limits


def compare_with_2024(lives, opening, today) -> pd.DataFrame:
    """A row for each November and everybody in the older table of that
    December, or dead in it.

    ``amount_2024`` is the older amount, missing for the dead, and ``paid``
    the new one, missing if a month is refused. ``status`` is one of
    :data:`STATUSES`. A row that is "explained" names its ``reason``, two
    joined by " + ", and has the reason's own ``amount``; ``limit`` says how
    far the one that counts may lie above ``paid``. One that is "refused" or
    "not_compared" has the text of that in ``reason``.
    """
    book, law = lives.book, today.reform.law
    increases = today.reform.increases
    people = _people(book)
    first = {
        int(row.person_id): row
        for row in lives.start.first_table.itertuples(index=False)
    }
    homes = {
        (int(one), int(year)): int(home)
        for one, year, home in zip(
            *(book.homes[n] for n in ("person_id", "year", "household_id")),
            strict=True,
        )
    }
    weights = dict(
        zip(book.people["person_id"], book.people["weight"], strict=True)
    )
    limits = _limits(lives, opening, law, increases)
    lines = []
    for year in range(2025, book.known_through // 12 + 1):
        now = month_index(year, 11)
        older = {
            int(row.person_id): row
            for row in lives.projection.tables[year].itertuples(index=False)
        }
        paid = _by_id(today.payments[today.payments["benefit_month"] == now])
        answers = _November(
            people, first, opening, homes, law, increases, year
        ).answer(older)
        dead = [p.id for p in people.values() if p.death == now + 1]
        for one in sorted({*older, *dead}):
            lines.append(
                {"year": year, "person_id": one, "weight": weights[one]}
                | _line(
                    older.get(one),
                    paid.get(one, []),
                    answers.get(one),
                    limits(paid.get(one, []), year),
                )
            )
    return pd.DataFrame(lines)


def _line(
    older, rows: list, answer: _Answer | None, limits: tuple
) -> dict[str, object]:
    amount = None
    if older is not None:
        amount = float(sum(getattr(older, f"monthly_{k}") for k in KINDS))
    line = {
        "amount_2024": amount,
        "paid": None,
        "status": "",
        "reason": "",
        "amount": None,
        "limit": float(limits[0]),
    }
    refused = sorted({row.reason for row in rows if not pd.isna(row.reason)})
    if refused:
        return line | {"status": "refused", "reason": " + ".join(refused)}
    paid = sum(int(row.paid_cents) for row in rows) / 100
    line["paid"] = paid
    if amount is not None and _within(amount, paid, limits[0]):
        return line | {"status": "agrees"}
    line["status"] = "unexplained"
    if answer is None:
        return line
    if answer.skipped:
        return line | {
            "status": "not_compared",
            "reason": MAXIMUM_AND_OWN_BENEFIT,
        }
    held = answer.own_reasons | answer.other_reasons
    if not held:
        return line
    own, others = answer.own, answer.others
    if older is not None:
        # Only the part that a reason touches is worked out again.
        if not answer.own_reasons:
            own = older.monthly_retirement + older.monthly_disability
        if not answer.other_reasons:
            others = older.monthly_survivors + older.monthly_dependents
    line |= {
        "reason": " + ".join(r for r in REASONS if r in held),
        "amount": own + others,
        "limit": float(limits[1]),
    }
    if _within(own + others, paid, limits[1]):
        line["status"] = "explained"
    return line


def _within(amount: float, paid: float, limit: Fraction) -> bool:
    return -_SAME <= amount - paid <= float(limit) + _SAME


def require_amounts(compared: pd.DataFrame) -> None:
    """Stop at a difference that no reason explains with its own amount."""
    wrong = compared["status"] == "unexplained"
    if wrong.any():
        raise JoinedRunError(
            "DIFFERENCE_WITHOUT_AMOUNT",
            f"{int(wrong.sum())} of {len(compared)} rows",
        )
