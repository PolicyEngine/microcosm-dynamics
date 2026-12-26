"""From a person's yearly pay to fully, currently and disability insured.

``insured_status`` decides insured status from a ``CoverageYear`` for every
year since birth, or since 1937 if that's later. This module builds those from
a career of yearly rows and asks the rule once for each test. A year whose
quarters of coverage can't be told from the row goes to the rule as unknown,
never as zero: the rule then answers if zero and four quarters there give the
same answer, and refuses by name if they don't.

A year with some sure quarters and a possible one goes in as unknown as well.
If the rule then refuses, it's asked twice more, with the fewest and with the
most quarters of all such years. Equal answers are certain. The outcome is
then the one with the fewest quarters: its lists of quarters and its date last
insured belong to them. A date holds only if both outcomes in ``asked_twice``
give it.

By 42 U.S.C. 413(a)(2), a quarter before 1978 needed "$50 or more in wages",
which a year's total doesn't show. Self-employment income of $400, or pay at
the year's maximum, filled all four quarters, so only such years are
credited. From 1978 on, a year's pay is divided by the year's amount. Pay
whose coverage isn't known leaves a year known only if it couldn't add a
quarter.

Pay before 1951 stays unknown by choice. The last year's row holds the whole
year's pay, so an answer is hindsight. Citizenship, periods of disability
and people without a birth date stay with the caller.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum
from fractions import Fraction
from math import isfinite
from numbers import Integral, Rational, Real
from types import MappingProxyType
from typing import Any

import numpy as np

from populace_dynamics.track_b._insured_status_qc import (
    QC_AMOUNTS,
    _annual_wage_limit,
)
from populace_dynamics.track_b.gross_benefits import InvalidFamilyInput
from populace_dynamics.track_b.insured_status import (
    CoverageYear,
    EarningsProvenance,
    InsuredOutcome,
    InsuredTest,
    Person,
    evaluate_insured_status,
    insured_status,
)

__all__ = [
    "CareerCoverage",
    "CareerInsuredStatus",
    "CareerYear",
    "YearOrigin",
    "career_insured_status",
    "coverage_years",
    "zero_years",
]

#: The rule's history starts here, or at birth if that is later.
_FIRST_RULE_YEAR = 1937
_FIRST_CREDITED_YEAR = 1951
_FIRST_AMOUNT_YEAR = min(QC_AMOUNTS)
_LAST_PUBLISHED_YEAR = max(QC_AMOUNTS)
#: 413(d)(2) rounds each year's amount to a multiple of ten dollars.
_AMOUNT_STEP = 10
#: 413(a)(2) and 411(b): a year's self-employment income that fills all four
#: quarters before 1978.
_FULL_YEAR_SELF_EMPLOYMENT = 400


class YearOrigin(Enum):
    """Where a year's row comes from. FILLED is assumed or imputed."""

    REPORTED = "reported"
    PROJECTED = "projected"
    FILLED = "filled"
    UNKNOWN = "unknown"


def _exact(value: Any, label: str) -> Fraction:
    """A nonnegative number as a fraction of built-in integers.

    Only a float goes through the decimal that it prints as. Every other
    number is exact already, and a float would round it.
    """
    if isinstance(value, (bool, np.bool_)) or not isinstance(
        value, (Real, Decimal)
    ):
        raise ValueError(f"{label} must be a number, not {value!r}")
    if isinstance(value, Rational):
        number = Fraction(int(value.numerator), int(value.denominator))
    else:
        exact = isinstance(value, Decimal)
        if (exact and value.is_nan()) or not isfinite(value):
            raise ValueError(f"{label} must be finite, not {value!r}")
        number = Fraction(value if exact else repr(float(value)))
    if number < 0:
        raise ValueError(f"{label} cannot be negative: {value!r}")
    return number


@dataclass(frozen=True)
class CareerYear:
    """One year of a career, in that year's dollars.

    ``wages`` are covered wages. ``self_employment_income`` follows 42
    U.S.C. 411(b): 0 if net earnings were under $400, though beside high
    wages amounts under $400 occur. ``unresolved_pay`` is pay whose coverage
    isn't known. ``note`` holds the convention id of a FILLED year, which
    needs one, or the reason for an UNKNOWN one. An UNKNOWN year has no
    amounts; every other year needs the first two.
    """

    year: int
    origin: YearOrigin
    wages: Fraction | None = None
    self_employment_income: Fraction | None = None
    unresolved_pay: Fraction = 0
    note: str | None = None

    def __post_init__(self) -> None:
        if isinstance(self.year, bool) or not isinstance(self.year, Integral):
            raise TypeError(f"year must be a whole year, not {self.year!r}")
        object.__setattr__(self, "year", int(self.year))
        if not isinstance(self.origin, YearOrigin):
            raise TypeError(f"origin must be a YearOrigin: {self.origin!r}")
        if self.note is not None:
            if not isinstance(self.note, str):
                raise TypeError(f"note must be text, not {self.note!r}")
            object.__setattr__(self, "note", str(self.note))
        unresolved = _exact(self.unresolved_pay, f"unresolved pay {self.year}")
        object.__setattr__(self, "unresolved_pay", unresolved)
        if self.origin is YearOrigin.UNKNOWN:
            if (
                self.wages is not None
                or self.self_employment_income is not None
                or unresolved
            ):
                raise ValueError(f"{self.year} is unknown, so has no amounts")
            return
        for name in ("wages", "self_employment_income"):
            amount = _exact(getattr(self, name), f"{name} {self.year}")
            object.__setattr__(self, name, amount)
        if self.origin is YearOrigin.FILLED:
            if self.note is None or not self.note.strip():
                raise ValueError(f"{self.year} is filled: name the convention")
        elif self.note is not None:
            raise ValueError(
                f"{self.year} is {self.origin.value}, so takes no note"
            )

    @property
    def pay(self) -> Fraction | None:
        """Wages plus self-employment income, None for an UNKNOWN year."""
        if self.origin is YearOrigin.UNKNOWN:
            return None
        return self.wages + self.self_employment_income


def zero_years(
    first: int, last: int, convention_id: str
) -> tuple[CareerYear, ...]:
    """FILLED rows of 0 from ``first`` to ``last``, under a named convention.

    Nothing in this module calls it: no gap is zero by default. Somebody whose
    rows start at birth has no year before them: ``last`` is then the year
    before ``first``, and there are no rows.
    """
    if last < first - 1:
        raise ValueError(f"the last year, {last}, is before {first}")
    return tuple(
        CareerYear(year, YearOrigin.FILLED, 0, 0, note=convention_id)
        for year in range(first, last + 1)
    )


@dataclass(frozen=True)
class CareerCoverage:
    """What the rule gets for a career, and what it can't be told.

    ``years`` holds every year that the rule wants. ``origins`` gives each of
    them its row's origin, UNKNOWN where there is no row. ``unknown`` names
    why a year went to the rule as unknown. ``left_out`` lists the years of
    rows before 1937 or after the last year. ``possible`` holds the fewest and
    the most quarters of each year whose reason is ``coverage_unresolved``.
    """

    years: Mapping[int, CoverageYear]
    origins: Mapping[int, YearOrigin]
    unknown: Mapping[int, str]
    left_out: tuple[int, ...]
    possible: Mapping[int, tuple[int, int]]

    def __post_init__(self) -> None:
        for name in ("years", "origins", "unknown", "possible"):
            object.__setattr__(
                self, name, MappingProxyType(dict(getattr(self, name)))
            )
        object.__setattr__(self, "left_out", tuple(self.left_out))


@dataclass(frozen=True)
class CareerInsuredStatus:
    """One person-month: the coverage, and each test's answer or refusal.

    ``asked_twice`` holds the outcomes with the fewest and with the most
    possible quarters, for each test that only these two answer. The first of
    them is the test's outcome. Its date last insured and its lists of quarters
    belong to the fewest quarters, and a date holds only if both give it.
    """

    coverage: CareerCoverage
    outcomes: Mapping[InsuredTest, InsuredOutcome]
    asked_twice: Mapping[InsuredTest, tuple[InsuredOutcome, InsuredOutcome]]

    def __post_init__(self) -> None:
        for name in ("outcomes", "asked_twice"):
            object.__setattr__(
                self, name, MappingProxyType(dict(getattr(self, name)))
            )


def _checked_amounts(quarter_amounts: Mapping[int, int] | None) -> dict:
    """Published amounts, and the caller's later ones once checked."""
    if quarter_amounts is None:
        return dict(QC_AMOUNTS)
    if not isinstance(quarter_amounts, Mapping):
        raise ValueError("quarter_amounts must map years to whole dollars")
    given: dict[int, int] = {}
    for pair in quarter_amounts.items():
        for item in pair:
            if isinstance(item, bool) or not isinstance(item, Integral):
                raise ValueError(
                    "quarter_amounts takes whole years and dollars, not "
                    f"{item!r}"
                )
        year, amount = map(int, pair)
        if year in given:
            raise ValueError(f"quarter_amounts holds {year} twice")
        given[year] = amount
    amounts = dict(QC_AMOUNTS)
    floor = QC_AMOUNTS[_LAST_PUBLISHED_YEAR]
    for year, amount in sorted(given.items()):
        if year <= _LAST_PUBLISHED_YEAR:
            if QC_AMOUNTS.get(year) != amount:
                raise ValueError(
                    f"{amount} is not the published amount for {year}"
                )
        elif amount < floor:
            raise ValueError(
                f"the amount for {year}, {amount}, is below the earlier "
                f"{floor}; 42 U.S.C. 413(d)(2) lets none fall"
            )
        elif amount % _AMOUNT_STEP:
            raise ValueError(
                f"the amount for {year}, {amount}, isn't a multiple of ten "
                "dollars, to which 42 U.S.C. 413(d)(2) rounds"
            )
        else:
            amounts[year] = floor = amount
    return amounts


def _first_of_month(value: date, label: str) -> None:
    if value.day != 1:
        raise ValueError(f"{label} must be the first day of a month")


def _not_before_birth(value: date, birth: date, label: str) -> None:
    if (value.year, value.month) < (birth.year, birth.month):
        raise ValueError(
            f"the {label}, {value:%Y-%m}, is before birth in {birth:%Y-%m}"
        )


def _declared(row: CareerYear) -> dict[str, Any]:
    """The provenance under which a known row goes to the rule."""
    if row.origin is YearOrigin.FILLED:
        return {
            "provenance": EarningsProvenance.CONVENTION_FILLED,
            "convention_id": row.note,
        }
    return {"provenance": EarningsProvenance.OBSERVED}


def _coverage_year(
    row: CareerYear,
    amounts: Mapping[int, int],
    *,
    whole_year: bool,
) -> CoverageYear | str | tuple[int, int]:
    """A known row for the rule, or the reason why its quarters are unknown.

    If only unresolved pay leaves them open, it's the fewest and the most.

    ``whole_year`` is false in the last year that the rule wants, and in a
    year of birth after March. Quarters there may lie outside the record. The
    last year stays unknown even if its last quarter has begun.
    """
    year, pay = row.year, row.pay
    declared = _declared(row)
    nothing = not pay and not row.unresolved_pay

    if year < _FIRST_AMOUNT_YEAR:
        if nothing:
            return CoverageYear(**declared, quarterly_wages=(Fraction(0),) * 4)
        if (
            whole_year
            and year >= _FIRST_CREDITED_YEAR
            and (
                row.self_employment_income >= _FULL_YEAR_SELF_EMPLOYMENT
                or pay >= _annual_wage_limit(year)
            )
        ):
            return CoverageYear(**declared, qc_quarters=(True,) * 4)
        return "quarters_before_1978"

    if nothing:
        count = 0
    elif year not in amounts:
        return "no_quarter_amount"
    else:
        count = min(4, pay // amounts[year])
        most = min(4, (pay + row.unresolved_pay) // amounts[year])
        if count != most:
            return count, most
    if year > _LAST_PUBLISHED_YEAR:
        return CoverageYear(**declared, qc_count=count)
    return CoverageYear(
        **declared,
        wages=row.wages,
        self_employment=row.self_employment_income,
    )


def coverage_years(
    person: Person,
    career: Iterable[CareerYear],
    month: date,
    *,
    coverage_end_month: date | None = None,
    quarter_amounts: Mapping[int, int] | None = None,
) -> CareerCoverage:
    """The years that the insured-status rule wants, from a career's rows.

    The rule wants every year from birth, or 1937 if later, to the earliest
    of ``month``, death and ``coverage_end_month``. ``quarter_amounts`` maps
    years to whole dollars, after 2027 to multiples of ten that never fall;
    without one, pay after 2027 stays unknown.

    ``month`` and ``coverage_end_month`` can't lie before the month of birth;
    ``insured_status`` checks both again. ``Person`` itself refuses a death
    before birth.
    """
    _first_of_month(month, "month")
    amounts = _checked_amounts(quarter_amounts)
    birth = person.birth_date
    _not_before_birth(month, birth, "month")
    ends = [] if person.death_date is None else [person.death_date.year]
    if coverage_end_month is not None:
        _first_of_month(coverage_end_month, "coverage_end_month")
        _not_before_birth(coverage_end_month, birth, "coverage end")
        ends.append(coverage_end_month.year)
    last = min([month.year, *ends])

    rows: dict[int, CareerYear] = {}
    for row in career:
        if not isinstance(row, CareerYear):
            raise TypeError(f"a career holds CareerYear rows, not {row!r}")
        if row.year in rows:
            raise ValueError(f"two rows for {row.year}")
        if row.year < birth.year:
            raise ValueError(f"the row for {row.year} is before birth")
        if any(row.year > end for end in ends) and (
            row.pay or row.unresolved_pay
        ):
            raise ValueError(f"pay in {row.year}, after death or coverage end")
        rows[row.year] = row

    years: dict[int, CoverageYear] = {}
    origins: dict[int, YearOrigin] = {}
    unknown: dict[int, str] = {}
    possible: dict[int, tuple[int, int]] = {}
    for year in range(max(_FIRST_RULE_YEAR, birth.year), last + 1):
        row = rows.get(year)
        if row is None:
            declared = "no_row"
        elif row.origin is YearOrigin.UNKNOWN:
            declared = "declared_unknown"
        else:
            # The rule calls a quarter credited before birth, after the
            # month or after a death an input error.
            declared = _coverage_year(
                row,
                amounts,
                whole_year=year < last
                and (year > birth.year or birth.month <= 3),
            )
        if isinstance(declared, tuple):
            possible[year] = declared
            declared = "coverage_unresolved"
        if isinstance(declared, str):
            unknown[year] = declared
            declared = CoverageYear(EarningsProvenance.UNKNOWN)
        years[year] = declared
        origins[year] = YearOrigin.UNKNOWN if row is None else row.origin
    return CareerCoverage(
        years,
        origins,
        unknown,
        tuple(sorted(set(rows) - set(years))),
        possible,
    )


def career_insured_status(
    key: str,
    weight: Real | Decimal,
    person: Person,
    career: Iterable[CareerYear],
    month: date,
    *,
    tests: tuple[InsuredTest, ...] = (
        InsuredTest.FULLY,
        InsuredTest.CURRENTLY,
        InsuredTest.DISABILITY,
    ),
    coverage_end_month: date | None = None,
    quarter_amounts: Mapping[int, int] | None = None,
    totalization_credits: tuple[str, ...] = (),
) -> CareerInsuredStatus:
    """Ask the insured-status rule about a career, test by test.

    Each outcome holds the rule's own answer or refusal, for
    ``count_family_outcomes`` to count test by test. A test that it refuses is
    asked again with the fewest and with the most quarters of the years in
    ``possible``. If both answer alike, that's the answer; otherwise the first
    refusal stays. ``InsuredTest.ALL`` is an error, because one refusal would
    hide the other answers. ``person`` goes to the rule unchanged.
    """
    tests = tuple(tests)
    if InsuredTest.ALL in tests:
        raise ValueError(
            "name each test: with ALL, one refusal hides the rest"
        )
    weight = _exact(weight, "weight")
    career = tuple(career)
    coverage = coverage_years(
        person,
        career,
        month,
        coverage_end_month=coverage_end_month,
        quarter_amounts=quarter_amounts,
    )

    def ask(
        test: InsuredTest, years: dict[int, CoverageYear]
    ) -> InsuredOutcome:
        return evaluate_insured_status(
            key,
            weight,
            lambda: insured_status(
                person,
                years,
                month,
                test=test,
                coverage_end_month=coverage_end_month,
                totalization_credits=totalization_credits,
            ),
        )

    first = dict(coverage.years)
    rows = {row.year: row for row in career}
    fewest, most = (
        first
        | {
            year: CoverageYear(**_declared(rows[year]), qc_count=counts[end])
            for year, counts in coverage.possible.items()
        }
        for end in (0, 1)
    )
    outcomes: dict[InsuredTest, InsuredOutcome] = {}
    asked_twice: dict[InsuredTest, tuple[InsuredOutcome, InsuredOutcome]] = {}
    for test in tests:
        outcomes[test] = ask(test, first)
        if outcomes[test].supported or not coverage.possible:
            continue
        try:
            both = ask(test, fewest), ask(test, most)
        except InvalidFamilyInput:
            # The first question was valid, so it's these quarters that can't
            # support a period of disability on record. That's no answer.
            continue
        if not all(outcome.supported for outcome in both):
            continue
        low, high = (
            getattr(outcome.result, test.value).insured for outcome in both
        )
        if low is high:
            outcomes[test] = both[0]
            asked_twice[test] = both
    return CareerInsuredStatus(coverage, outcomes, asked_twice)
