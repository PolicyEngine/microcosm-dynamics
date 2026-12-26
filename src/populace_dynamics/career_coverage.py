"""Careers that keep unknown years unknown.

The career code marks a year that nobody recorded, but the readers after it
drop the mark and read the year as zero pay. Somebody with three recorded
years then gets the benefit of a career that is nearly empty, and nobody
counts her. This module keeps the mark, asks a named rule whether enough of
a career is known, and gives either a :class:`Career` or a :class:`NoCareer`
with its reason.

* :func:`careers_with_origin` reads a built 2010 cohort and its earnings
  panel. The panel is needed because the cohort's careers start at 22, and
  the law counts earlier pay too: 42 U.S.C. 415(b)(2)(B)(ii) for the
  average, 414(a) for quarters "whenever acquired".
* :func:`complete_career` applies a :class:`CoverageRule`. The rule has no
  defaults: the caller names it. Filled years (an odd year that no wave
  asked about, taken from its neighbors) and projected years count toward
  the covered share, as in the finished runs, and the shares are shown
  apart. The result keeps its rule.
* A :class:`RecordedCareer` that knows the year of entry reads a filled year
  before it as unknown, because later pay may have filled it. Pay that is
  recorded for such a year stays known: people come, leave and come back.
* :func:`counts` counts people and weight by reason, age and sex.
* :func:`amount_from` works out an amount from complete careers only.

Outside the rule's ages nothing is filled in. Pay on record there stays in
the career; a year that is marked unknown there is listed in
``Career.unknown_outside`` and not written as zero.
"""

from __future__ import annotations

import math
import operator
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from enum import Enum
from fractions import Fraction
from numbers import Integral, Rational, Real

import numpy as np
import pandas as pd

from populace_dynamics.cohorts.psid2010 import Psid2010Cohort

__all__ = [
    "BORN_HERE",
    "ENTRY_UNKNOWN",
    "ENTRY_YEAR_UNKNOWN",
    "FIRST_WORK_AGE",
    "UNKNOWN_YEARS_AS_ZERO",
    "Career",
    "CareerCoverageError",
    "CareerYear",
    "Count",
    "CoverageRule",
    "NoAmount",
    "NoCareer",
    "NoCareerReason",
    "Origin",
    "Person",
    "RecordedCareer",
    "UnknownYears",
    "amount_from",
    "careers_with_origin",
    "complete_career",
    "counts",
]

#: The label of a career in which an unknown year stands as zero pay.
UNKNOWN_YEARS_AS_ZERO = "UNKNOWN_YEARS_AS_ZERO"
#: The label of a career in which the person's own mean stands in unknown
#: years, and nobody knows whether they lie before the person came.
ENTRY_YEAR_UNKNOWN = "ENTRY_YEAR_UNKNOWN"
#: ``RecordedCareer.entered`` of somebody born in the country, and of
#: somebody for whom the source gives no entry year.
BORN_HERE = "BORN_HERE"
ENTRY_UNKNOWN = "ENTRY_UNKNOWN"
#: Years before this age aren't listed as unknown: the earnings laws start
#: at 15. Pay on record before it would still count.
FIRST_WORK_AGE = 15
#: The cohort's careers start in the year of this age.
_COHORT_FIRST_AGE = 22


class CareerCoverageError(ValueError):
    """A refusal of this module; ``code`` names the reason."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


class Origin(str, Enum):
    """Where one year's pay comes from."""

    KNOWN = "known"
    FILLED = "filled"
    PROJECTED = "projected"
    UNKNOWN = "unknown"


#: The career code's marks (``estimates.career.CareerProvenance``) that a
#: cohort's careers can carry.
_COHORT_ORIGINS = {
    "observed": Origin.KNOWN,
    "gap_imputed": Origin.FILLED,
    "projected": Origin.PROJECTED,
    "unknown": Origin.UNKNOWN,
}


class UnknownYears(str, Enum):
    """What stands in an unknown year of somebody who passes the rule."""

    #: The mean of the person's own years at the rule's ages, zeros
    #: included, in average-wage terms, times that year's index.
    OWN_MEAN = "own_mean"
    #: Zero. The career then carries ``UNKNOWN_YEARS_AS_ZERO``.
    ZERO = "zero"


class NoCareerReason(str, Enum):
    """Why somebody has no career."""

    NO_RECORD = "no_record"
    COVERAGE_TOO_LOW = "coverage_too_low"
    #: The rule is met, but a year before the person came to the country is
    #: unknown, and the person's own mean would fill it.
    BEFORE_ENTRY = "before_entry"
    #: The rule is met and no known year has pay: a true zero.
    KNOWN_NO_PAY = "known_no_pay"


# Refusals name the field and the kind of value, not the value itself: it
# can be a person's number, weight or pay.
def _is_whole(value: object) -> bool:
    # NumPy registers a length of time as an integer.
    return isinstance(value, Integral) and not isinstance(
        value, bool | np.timedelta64
    )


def _whole(value: object, name: str) -> int:
    if not _is_whole(value):
        raise CareerCoverageError(
            "NUMBER_INVALID",
            f"{name} isn't a whole number but of type {type(value).__name__}",
        )
    return operator.index(value)


def _finite(value: object) -> float | None:
    """``value`` as a finite float, or ``None`` if it isn't one."""
    if isinstance(value, bool | np.timedelta64) or not isinstance(value, Real):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _amount(value: object, name: str) -> float:
    number = _finite(value)
    if number is None or number < 0:
        raise CareerCoverageError(
            "NUMBER_INVALID",
            f"{name} isn't a finite number of zero or more "
            f"(type {type(value).__name__})",
        )
    return number


@dataclass(frozen=True)
class Person:
    """Who a career belongs to."""

    person_id: int
    birth_year: int
    sex: str
    weight: float

    def __post_init__(self) -> None:
        for name, check in (
            ("person_id", _whole),
            ("birth_year", _whole),
            ("weight", _amount),
        ):
            object.__setattr__(self, name, check(getattr(self, name), name))
        if not isinstance(self.sex, str) or not self.sex.strip():
            raise CareerCoverageError("SEX_MISSING", "a person has no sex")


@dataclass(frozen=True)
class CareerYear:
    """One year: an amount and its origin. An unknown year has none."""

    amount: float | None
    origin: Origin

    def __post_init__(self) -> None:
        if not isinstance(self.origin, Origin):
            raise CareerCoverageError(
                "ORIGIN_MISSING", f"origin is {self.origin!r}"
            )
        if self.origin is Origin.UNKNOWN:
            if self.amount is not None:
                raise CareerCoverageError(
                    "NUMBER_INVALID", "an unknown year has no amount"
                )
        else:
            object.__setattr__(self, "amount", _amount(self.amount, "pay"))


@dataclass(frozen=True)
class RecordedCareer:
    """One person's years as recorded. A year that is absent is unknown.

    ``claim_year`` is the year in which the person claims, or ``None``. The
    covered share counts the years before it. ``entered`` is the year in
    which the person came to the country, :data:`BORN_HERE` or
    :data:`ENTRY_UNKNOWN`. ``years`` is copied. A ``filled`` year before a
    known year of entry becomes ``unknown`` in the copy: its amount came
    from the years beside it, and those can be years after the entry.
    """

    person: Person
    years: Mapping[int, CareerYear]
    claim_year: int | None
    entered: int | str

    def __post_init__(self) -> None:
        if not isinstance(self.person, Person):
            raise CareerCoverageError(
                "PERSON_REQUIRED", "a recorded career belongs to a Person"
            )
        if not isinstance(self.years, Mapping) or not all(
            isinstance(item, CareerYear) for item in self.years.values()
        ):
            raise CareerCoverageError(
                "ORIGIN_MISSING", "years need a CareerYear for each year"
            )
        years = {_whole(y, "a year"): item for y, item in self.years.items()}
        object.__setattr__(self, "years", years)
        if self.claim_year is not None:
            claim = _whole(self.claim_year, "claim_year")
            object.__setattr__(self, "claim_year", claim)
        if not isinstance(self.entered, str) or (
            self.entered not in (BORN_HERE, ENTRY_UNKNOWN)
        ):
            entered = _whole(self.entered, "entered")
            # A source's code for "not known", such as 0, isn't a year.
            if entered < self.person.birth_year:
                raise CareerCoverageError(
                    "ENTRY_BEFORE_BIRTH",
                    "somebody came to the country before the year of birth",
                )
            object.__setattr__(self, "entered", entered)
            for year, item in years.items():
                if year < entered and item.origin is Origin.FILLED:
                    years[year] = CareerYear(None, Origin.UNKNOWN)


@dataclass(frozen=True)
class CoverageRule:
    """Which share of which years has to be known. No defaults.

    ``source`` says who set the rule.
    """

    first_age: int
    last_age: int
    least_share: Fraction
    unknown_years: UnknownYears
    source: str

    def __post_init__(self) -> None:
        def refuse(message: str) -> None:
            raise CareerCoverageError("COVERAGE_RULE_INVALID", message)

        for name in ("first_age", "last_age"):
            age = getattr(self, name)
            if not _is_whole(age) or not 0 <= age <= 120:
                refuse(f"{name} is {age!r}, not a whole age from 0 to 120")
            # A narrow NumPy integer can't be added to a birth year.
            object.__setattr__(self, name, operator.index(age))
        if self.first_age > self.last_age:
            refuse("first_age is above last_age")
        # Rational only: 0.8 as a float isn't four fifths, and 32 of 40
        # years would depend on its last bit.
        if (
            isinstance(self.least_share, bool | np.timedelta64)
            or not isinstance(self.least_share, Rational)
            or not 0 <= self.least_share <= 1
        ):
            refuse(
                f"least_share is {self.least_share!r}, not a Fraction from "
                "0 to 1"
            )
        share = Fraction(
            operator.index(self.least_share.numerator),
            operator.index(self.least_share.denominator),
        )
        object.__setattr__(self, "least_share", share)
        if not isinstance(self.unknown_years, UnknownYears):
            refuse(f"unknown_years is {self.unknown_years!r}")
        if not isinstance(self.source, str) or not self.source.strip():
            refuse("the rule names no source")


@dataclass(frozen=True)
class Career:
    """A career that a benefit may read.

    ``years`` holds an amount for every year of the rule's ages up to the
    claim, and for each recorded year outside them. The three shares are of
    the rule's years. ``rule`` is the rule that completed the career.
    """

    person: Person
    years: Mapping[int, float]
    share_known: Fraction
    share_filled: Fraction
    share_projected: Fraction
    labels: tuple[str, ...]
    unknown_outside: tuple[int, ...]
    rule: CoverageRule


@dataclass(frozen=True)
class NoCareer:
    """Somebody without a career, and why. No amount follows from it.

    ``rule`` is the rule that she or he was asked about.
    """

    person: Person
    reason: NoCareerReason
    share_known: Fraction
    share_filled: Fraction
    share_projected: Fraction
    rule: CoverageRule


@dataclass(frozen=True)
class NoAmount:
    """No amount, because these people's careers aren't known."""

    because: tuple[NoCareer, ...]


@dataclass(frozen=True)
class Count:
    """People and weight of one reason, age and sex.

    ``reason`` is ``career`` for people who have one. ``missing`` is true
    where pay isn't known, and false for ``known_no_pay``.
    """

    reason: str
    age: int
    sex: str
    people: int
    weight: float
    missing: bool


# ---------------------------------------------------------------------------
# From the cohort
# ---------------------------------------------------------------------------
def _columns(
    table: object, names: Iterable[str], code: str, what: str
) -> pd.DataFrame:
    if not isinstance(table, pd.DataFrame):
        raise CareerCoverageError(code, f"{what} isn't a table")
    missing = sorted(set(names) - set(table.columns))
    if missing:
        raise CareerCoverageError(code, f"{what} has no {missing}")
    return table


def _whole_cells(column: pd.Series, code: str, what: str) -> list[int]:
    """The column's integers, or a refusal with the number of bad cells."""
    cells = column.tolist()
    bad = sum(not _is_whole(cell) for cell in cells)
    if bad:
        raise CareerCoverageError(
            code, f"{bad} rows of {what} have no whole {column.name}"
        )
    return [operator.index(cell) for cell in cells]


def _by_member(
    given: object, members: set[int], code: str, stranger: str, what: str
) -> dict[int, object]:
    """A caller's mapping by person, without anybody who isn't a member."""
    if not isinstance(given, Mapping):
        raise CareerCoverageError(code, f"{what} isn't a mapping by person")
    bad = sum(not _is_whole(person) for person in given)
    if bad:
        raise CareerCoverageError(
            "NUMBER_INVALID", f"{bad} keys of {what} aren't whole numbers"
        )
    found = {operator.index(person): value for person, value in given.items()}
    strangers = len(set(found) - members)
    if strangers:
        raise CareerCoverageError(
            stranger, f"{what} names {strangers} people who aren't members"
        )
    return found


def careers_with_origin(
    cohort: Psid2010Cohort,
    earnings_panel: pd.DataFrame,
    *,
    claim_years: Mapping[int, int],
    entry_years: Mapping[int, int | str],
) -> dict[int, RecordedCareer]:
    """Every member's recorded years, with amount and origin.

    ``earnings_panel`` is the panel that the cohort was built from
    (``Psid2010Inputs.observed_earnings``). From 22 on the cohort's own
    careers hold; before 22, a year with pay on record is ``known`` and
    every other year from 15 on is ``unknown``. Nothing is filled before
    22. ``claim_years`` gives the claim year by person; whoever isn't in it
    hasn't claimed. ``entry_years`` gives ``RecordedCareer.entered`` by
    person, and every member has to be in it. Neither may name anybody else.
    The cohort fills an odd year without asking when somebody came; the
    :class:`RecordedCareer` takes that back before a known year of entry.
    """
    careers = getattr(cohort, "careers", None)
    if not isinstance(careers, pd.DataFrame) or (
        "provenance" not in careers.columns
    ):
        raise CareerCoverageError(
            "ORIGIN_MISSING", "these careers don't say where pay comes from"
        )
    where = "the cohort's careers"
    _columns(
        careers, ("person_id", "year", "earnings"), "COHORT_INVALID", where
    )
    persons = _columns(
        getattr(cohort, "persons", None),
        ("person_id", "birth_year", "sex", "weight"),
        "COHORT_INVALID",
        "the table of members",
    )
    _columns(
        earnings_panel,
        ("person_id", "period", "earnings"),
        "PANEL_INVALID",
        "the earnings panel",
    )

    ids = _whole_cells(
        persons["person_id"], "NUMBER_INVALID", "the table of members"
    )
    members = set(ids)
    if len(members) < len(ids):
        raise CareerCoverageError(
            "PERSON_TWICE", f"{len(ids) - len(members)} members stand twice"
        )
    claims = _by_member(
        claim_years,
        members,
        "CLAIM_YEARS_MISSING",
        "CLAIM_WITHOUT_PERSON",
        "claim_years",
    )
    entries = _by_member(
        entry_years,
        members,
        "ENTRY_YEAR_MISSING",
        "ENTRY_WITHOUT_PERSON",
        "entry_years",
    )
    without = len(members - set(entries))
    if without:
        raise CareerCoverageError(
            "ENTRY_YEAR_MISSING",
            f"{without} members have no year of entry, {BORN_HERE} or "
            f"{ENTRY_UNKNOWN}",
        )

    origins = [
        None if pd.isna(mark) else _COHORT_ORIGINS.get(str(mark))
        for mark in careers["provenance"].tolist()
    ]
    unmarked = origins.count(None)
    if unmarked:
        raise CareerCoverageError(
            "ORIGIN_MISSING", f"{unmarked} years have no mark that we know"
        )
    places = list(
        zip(
            _whole_cells(careers["person_id"], "NUMBER_INVALID", where),
            _whole_cells(careers["year"], "NUMBER_INVALID", where),
            strict=True,
        )
    )
    if len(set(places)) < len(places):
        raise CareerCoverageError(
            "YEAR_TWICE",
            f"{len(places) - len(set(places))} years of a person stand twice",
        )
    having = {pid for pid, _ in places}
    if having - members:
        raise CareerCoverageError(
            "CAREER_WITHOUT_PERSON",
            f"{len(having - members)} careers belong to nobody in the cohort",
        )
    if members - having:
        raise CareerCoverageError(
            "CAREER_MISSING",
            f"{len(members - having)} members have no row in the careers",
        )
    rows: dict[int, dict[int, CareerYear]] = defaultdict(dict)
    for (pid, year), earnings, origin in zip(
        places, careers["earnings"].tolist(), origins, strict=True
    ):
        rows[pid][year] = CareerYear(
            None if origin is Origin.UNKNOWN else earnings, origin
        )

    # As in the career code: several rows of one year add up, and a year
    # whose rows are all empty isn't on record.
    panel = "the earnings panel"
    parts: dict[tuple[int, int], list[float]] = defaultdict(list)
    for pid, year, earnings in zip(
        _whole_cells(earnings_panel["person_id"], "PANEL_INVALID", panel),
        _whole_cells(earnings_panel["period"], "PANEL_INVALID", panel),
        earnings_panel["earnings"].tolist(),
        strict=True,
    ):
        if pid in members and year <= cohort.start_year:
            if pd.isna(earnings):
                continue
            parts[pid, year].append(_amount(earnings, "pay in the panel"))
    on_record: dict[int, dict[int, float]] = defaultdict(dict)
    for (pid, year), found in parts.items():
        on_record[pid][year] = math.fsum(found)

    result = {}
    unknown = CareerYear(None, Origin.UNKNOWN)
    for pid, birth, sex, weight in zip(
        ids,
        _whole_cells(
            persons["birth_year"], "NUMBER_INVALID", "the table of members"
        ),
        persons["sex"].tolist(),
        persons["weight"].tolist(),
        strict=True,
    ):
        years = rows[pid]
        known = {
            year: item.amount
            for year, item in years.items()
            if item.origin is Origin.KNOWN
        }
        start = birth + _COHORT_FIRST_AGE
        from_panel = {y: a for y, a in on_record[pid].items() if y >= start}
        # Sums of several rows may differ in the last bit with their order.
        if set(known) != set(from_panel) or not all(
            math.isclose(known[year], from_panel[year], rel_tol=1e-12)
            for year in known
        ):
            raise CareerCoverageError(
                "PANEL_MISMATCH",
                "the panel isn't the one that a member's career was built "
                "from",
            )
        for year in range(birth + FIRST_WORK_AGE, cohort.start_year + 1):
            years.setdefault(year, unknown)
        for year, amount in on_record[pid].items():
            if year < start:
                years[year] = CareerYear(amount, Origin.KNOWN)
        result[pid] = RecordedCareer(
            person=Person(pid, birth, sex, weight),
            years=dict(sorted(years.items())),
            claim_year=claims.get(pid),
            entered=entries[pid],
        )
    return result


# ---------------------------------------------------------------------------
# The rule
# ---------------------------------------------------------------------------
def _index(wage_index: Mapping[int, float], year: int) -> float:
    try:
        there = year in wage_index
    except TypeError:
        there = False
    if not there:
        raise CareerCoverageError(
            "WAGE_INDEX_MISSING", f"the wage index has no {year}"
        )
    value = wage_index[year]
    number = _finite(value)
    if number is None or number <= 0:
        raise CareerCoverageError(
            "WAGE_INDEX_NOT_POSITIVE",
            f"the wage index has {value!r} in {year}",
        )
    return number


def complete_career(
    career: RecordedCareer,
    rule: CoverageRule,
    wage_index: Mapping[int, float],
) -> Career | NoCareer:
    """A career under the rule, or the reason why there is none."""
    if not isinstance(rule, CoverageRule):
        raise CareerCoverageError(
            "COVERAGE_RULE_MISSING", "name the rule: there is no default"
        )
    if not isinstance(career, RecordedCareer):
        raise CareerCoverageError(
            "ORIGIN_MISSING", "a bare career doesn't say where pay comes from"
        )
    birth = career.person.birth_year
    last = birth + rule.last_age
    if career.claim_year is not None:
        last = min(last, career.claim_year - 1)
    window = range(birth + rule.first_age, last + 1)
    if not window:
        raise CareerCoverageError(
            "NO_YEARS_TO_COVER",
            "somebody claims before the rule's first age is over",
        )
    unknown_year = CareerYear(None, Origin.UNKNOWN)
    inside = {year: career.years.get(year, unknown_year) for year in window}

    def share(origin: Origin) -> Fraction:
        found = sum(item.origin is origin for item in inside.values())
        return Fraction(found, len(window))

    shares = {
        "share_known": share(Origin.KNOWN),
        "share_filled": share(Origin.FILLED),
        "share_projected": share(Origin.PROJECTED),
    }
    amounts = {
        year: item.amount
        for year, item in career.years.items()
        if item.origin is not Origin.UNKNOWN
    }
    empty = [year for year in window if year not in amounts]
    own_mean = rule.unknown_years is UnknownYears.OWN_MEAN
    before_entry = not isinstance(career.entered, str) and any(
        year < career.entered for year in empty
    )
    own_years = [year for year in window if year in amounts]
    reason = None
    if not amounts:
        reason = NoCareerReason.NO_RECORD
    elif sum(shares.values()) < rule.least_share:
        reason = NoCareerReason.COVERAGE_TOO_LOW
    elif own_mean and before_entry:
        reason = NoCareerReason.BEFORE_ENTRY
    elif own_mean and not own_years:
        raise CareerCoverageError(
            "NO_OWN_YEARS",
            "somebody has no known year at the rule's ages to take a mean of",
        )
    elif not any(amounts.values()):
        reason = NoCareerReason.KNOWN_NO_PAY
    if reason is not None:
        return NoCareer(
            person=career.person, reason=reason, rule=rule, **shares
        )

    labels: tuple[str, ...] = ()
    if empty and not own_mean:
        labels = (UNKNOWN_YEARS_AS_ZERO,)
        amounts.update(dict.fromkeys(empty, 0.0))
    elif empty:
        own = [amounts[year] / _index(wage_index, year) for year in own_years]
        mean = math.fsum(own) / len(own)
        amounts.update(
            {year: mean * _index(wage_index, year) for year in empty}
        )
        if career.entered == ENTRY_UNKNOWN:
            labels = (ENTRY_YEAR_UNKNOWN,)
    return Career(
        person=career.person,
        years=dict(sorted(amounts.items())),
        labels=labels,
        unknown_outside=tuple(
            sorted(
                year
                for year, item in career.years.items()
                if item.origin is Origin.UNKNOWN and year not in inside
            )
        ),
        rule=rule,
        **shares,
    )


# ---------------------------------------------------------------------------
# What follows from it
# ---------------------------------------------------------------------------
def counts(
    results: Iterable[Career | NoCareer], *, year: int
) -> tuple[Count, ...]:
    """People and weight by reason, age in ``year`` and sex.

    Each person may stand in ``results`` once, and has to be born by
    ``year``.
    """
    year = _whole(year, "year")
    people: Counter[int] = Counter()
    unborn = 0
    weights: dict[tuple[str, int, str], list[float]] = defaultdict(list)
    for result in results:
        if isinstance(result, Career):
            reason = "career"
        elif isinstance(result, NoCareer):
            reason = result.reason.value
        else:
            raise CareerCoverageError(
                "CAREER_REQUIRED", f"{type(result).__name__} isn't a result"
            )
        person = result.person
        people[person.person_id] += 1
        unborn += year < person.birth_year
        key = (reason, year - person.birth_year, person.sex)
        weights[key].append(float(person.weight))
    twice = sum(found > 1 for found in people.values())
    if twice:
        raise CareerCoverageError(
            "PERSON_TWICE", f"{twice} people have more than one result"
        )
    if unborn:
        raise CareerCoverageError(
            "YEAR_BEFORE_BIRTH", f"{unborn} people are born after {year}"
        )
    known = ("career", NoCareerReason.KNOWN_NO_PAY.value)
    return tuple(
        Count(
            reason=reason,
            age=age,
            sex=sex,
            people=len(found),
            weight=math.fsum(found),
            missing=reason not in known,
        )
        for (reason, age, sex), found in sorted(weights.items())
    )


def amount_from(
    compute: Callable[..., float],
    worker: Career | NoCareer,
    dependent: Career | NoCareer | None = None,
) -> float | NoAmount:
    """``compute`` on the worker's years, or on both people's.

    A benefit on a worker's record needs his :class:`Career`. A husband's or
    wife's extra also depends on the own benefit of the ``dependent``: with
    a career it's worked out, with ``known_no_pay`` it's a known zero (an
    empty history), and otherwise nobody can say what the extra is.
    """
    people = [worker] if dependent is None else [worker, dependent]
    for result in people:
        if not isinstance(result, Career | NoCareer):
            raise CareerCoverageError(
                "CAREER_REQUIRED",
                f"a benefit takes a Career, not {type(result).__name__}",
            )
    because = tuple(
        result
        for place, result in enumerate(people)
        if isinstance(result, NoCareer)
        and (place == 0 or result.reason is not NoCareerReason.KNOWN_NO_PAY)
    )
    if because:
        return NoAmount(because)
    return compute(
        *(
            dict(result.years) if isinstance(result, Career) else {}
            for result in people
        )
    )
