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
  apart. Years before somebody came to the country aren't filled with
  later pay.
* :func:`counts` counts people and weight by reason, age and sex.
* :func:`amount_from` works out an amount from complete careers only.

Outside the rule's ages nothing is filled in. Pay on record there stays in
the career; a year without a record is listed in ``Career.unknown_outside``
and never written as zero.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from enum import Enum
from fractions import Fraction
from numbers import Integral, Rational, Real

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


def _whole(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, Integral):
        raise CareerCoverageError("NUMBER_INVALID", f"{name} is {value!r}")
    return int(value)


def _amount(value: object, name: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, Real)
        or not math.isfinite(value)
        or value < 0
    ):
        raise CareerCoverageError("NUMBER_INVALID", f"{name} is {value!r}")
    return float(value)


@dataclass(frozen=True)
class Person:
    """Who a career belongs to."""

    person_id: int
    birth_year: int
    sex: str
    weight: float

    def __post_init__(self) -> None:
        _whole(self.person_id, "person_id")
        _whole(self.birth_year, "birth_year")
        _amount(self.weight, "weight")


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
            _amount(self.amount, "pay")


@dataclass(frozen=True)
class RecordedCareer:
    """One person's years as recorded. A year that is absent is unknown.

    ``claim_year`` is the year in which the person claims, or ``None``. The
    covered share counts the years before it. ``entered`` is the year in
    which the person came to the country, :data:`BORN_HERE` or
    :data:`ENTRY_UNKNOWN`.
    """

    person: Person
    years: Mapping[int, CareerYear]
    claim_year: int | None
    entered: int | str

    def __post_init__(self) -> None:
        if not isinstance(self.entered, str) or (
            self.entered not in (BORN_HERE, ENTRY_UNKNOWN)
        ):
            _whole(self.entered, "entered")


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
            if (
                isinstance(age, bool)
                or not isinstance(age, Integral)
                or not 0 <= age <= 120
            ):
                refuse(f"{name} is {age!r}, not a whole age from 0 to 120")
        if self.first_age > self.last_age:
            refuse("first_age is above last_age")
        # Rational only: 0.8 as a float isn't four fifths, and 32 of 40
        # years would depend on its last bit.
        if (
            isinstance(self.least_share, bool)
            or not isinstance(self.least_share, Rational)
            or not 0 <= self.least_share <= 1
        ):
            refuse(
                f"least_share is {self.least_share!r}, not a Fraction from "
                "0 to 1"
            )
        if not isinstance(self.unknown_years, UnknownYears):
            refuse(f"unknown_years is {self.unknown_years!r}")
        if not isinstance(self.source, str) or not self.source.strip():
            refuse("the rule names no source")


@dataclass(frozen=True)
class Career:
    """A career that a benefit may read.

    ``years`` holds an amount for every year of the rule's ages up to the
    claim, and for each recorded year outside them. The three shares are of
    the rule's years.
    """

    person: Person
    years: Mapping[int, float]
    share_known: Fraction
    share_filled: Fraction
    share_projected: Fraction
    labels: tuple[str, ...]
    unknown_outside: tuple[int, ...]


@dataclass(frozen=True)
class NoCareer:
    """Somebody without a career, and why. No amount follows from it."""

    person: Person
    reason: NoCareerReason
    share_known: Fraction
    share_filled: Fraction
    share_projected: Fraction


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
    person, and every member has to be in it.
    """
    careers = getattr(cohort, "careers", None)
    if not isinstance(careers, pd.DataFrame) or (
        "provenance" not in careers.columns
    ):
        raise CareerCoverageError(
            "ORIGIN_MISSING", "these careers don't say where pay comes from"
        )
    missing = {"person_id", "period", "earnings"} - set(earnings_panel)
    if missing:
        raise CareerCoverageError(
            "PANEL_INVALID", f"the earnings panel has no {sorted(missing)}"
        )
    rows: dict[int, dict[int, CareerYear]] = defaultdict(dict)
    for pid, year, earnings, mark in careers[
        ["person_id", "year", "earnings", "provenance"]
    ].itertuples(index=False, name=None):
        origin = None if pd.isna(mark) else _COHORT_ORIGINS.get(str(mark))
        if origin is None:
            raise CareerCoverageError(
                "ORIGIN_MISSING", f"person {pid} has the mark {mark!r}"
            )
        if int(year) in rows[int(pid)]:
            raise CareerCoverageError(
                "YEAR_TWICE", f"person {pid} has {year} twice"
            )
        rows[int(pid)][int(year)] = CareerYear(
            None if origin is Origin.UNKNOWN else float(earnings), origin
        )

    # As in the career code: several rows of one year add up, and a year
    # whose rows are all empty isn't on record.
    panel = earnings_panel[
        earnings_panel["person_id"].isin(set(cohort.persons["person_id"]))
        & (earnings_panel["period"] <= cohort.start_year)
    ]
    recorded = (
        panel.groupby(["person_id", "period"])["earnings"]
        .sum(min_count=1)
        .dropna()
    )
    on_record: dict[int, dict[int, float]] = defaultdict(dict)
    for (pid, year), earnings in recorded.items():
        on_record[int(pid)][int(year)] = float(earnings)

    result = {}
    for row in cohort.persons.itertuples(index=False):
        pid, birth = int(row.person_id), int(row.birth_year)
        years = rows[pid]
        known = {
            year: item.amount
            for year, item in years.items()
            if item.origin is Origin.KNOWN
        }
        start = birth + _COHORT_FIRST_AGE
        from_panel = {y: a for y, a in on_record[pid].items() if y >= start}
        if known != from_panel:
            raise CareerCoverageError(
                "PANEL_MISMATCH",
                f"the panel isn't the one that person {pid}'s career was "
                "built from",
            )
        unknown = CareerYear(None, Origin.UNKNOWN)
        for year in range(birth + FIRST_WORK_AGE, cohort.start_year + 1):
            years.setdefault(year, unknown)
        for year, amount in on_record[pid].items():
            if year < start:
                years[year] = CareerYear(amount, Origin.KNOWN)
        if pid not in entry_years:
            raise CareerCoverageError(
                "ENTRY_YEAR_MISSING",
                f"person {pid} has no year of entry, {BORN_HERE} or "
                f"{ENTRY_UNKNOWN}",
            )
        claim = claim_years.get(pid)
        result[pid] = RecordedCareer(
            person=Person(pid, birth, str(row.sex), float(row.weight)),
            years=dict(sorted(years.items())),
            claim_year=None if claim is None else _whole(claim, "claim_year"),
            entered=entry_years[pid],
        )
    strangers = sorted(set(claim_years) - set(result))
    if strangers:
        raise CareerCoverageError(
            "CLAIM_WITHOUT_PERSON", f"claims of {strangers[:5]}"
        )
    return result


# ---------------------------------------------------------------------------
# The rule
# ---------------------------------------------------------------------------
def _index(wage_index: Mapping[int, float], year: int) -> float:
    if year not in wage_index:
        raise CareerCoverageError(
            "WAGE_INDEX_MISSING", f"the wage index has no {year}"
        )
    value = wage_index[year]
    if (
        isinstance(value, bool)
        or not isinstance(value, Real)
        or not math.isfinite(value)
        or value <= 0
    ):
        raise CareerCoverageError(
            "WAGE_INDEX_NOT_POSITIVE",
            f"the wage index has {value!r} in {year}",
        )
    return float(value)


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
            f"person {career.person.person_id} claims before the rule's "
            "first age",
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
        year: float(item.amount)
        for year, item in career.years.items()
        if item.origin is not Origin.UNKNOWN
    }
    empty = [year for year in window if year not in amounts]
    own_mean = rule.unknown_years is UnknownYears.OWN_MEAN
    before_entry = not isinstance(career.entered, str) and any(
        year < career.entered for year in empty
    )
    reason = None
    if not amounts:
        reason = NoCareerReason.NO_RECORD
    elif sum(shares.values()) < rule.least_share:
        reason = NoCareerReason.COVERAGE_TOO_LOW
    elif own_mean and before_entry:
        reason = NoCareerReason.BEFORE_ENTRY
    elif not any(amounts.values()):
        reason = NoCareerReason.KNOWN_NO_PAY
    if reason is not None:
        return NoCareer(person=career.person, reason=reason, **shares)

    labels: tuple[str, ...] = ()
    if empty and not own_mean:
        labels = (UNKNOWN_YEARS_AS_ZERO,)
        amounts.update(dict.fromkeys(empty, 0.0))
    elif empty:
        own = [
            amounts[year] / _index(wage_index, year)
            for year in window
            if year in amounts
        ]
        if not own:
            raise CareerCoverageError(
                "NO_OWN_YEARS",
                f"person {career.person.person_id} has no known year at the "
                "rule's ages to take a mean of",
            )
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
        **shares,
    )


# ---------------------------------------------------------------------------
# What follows from it
# ---------------------------------------------------------------------------
def counts(
    results: Iterable[Career | NoCareer], *, year: int
) -> tuple[Count, ...]:
    """People and weight by reason, age in ``year`` and sex."""
    year = _whole(year, "year")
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
        key = (reason, year - person.birth_year, person.sex)
        weights[key].append(float(person.weight))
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
