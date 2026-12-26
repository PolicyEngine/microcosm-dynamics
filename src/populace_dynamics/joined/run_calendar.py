"""One form for the joined run's months, ages, ids, weights and percents.

A month is the whole number 12 x year + month - 1, so January 2025 is
24,300. An id is a whole number in tables and its plain digits as text. A
weight is an exact fraction. A yearly increase is a percent in tenths, filed
under the year of its December. Whatever doesn't fit is refused with a
:class:`JoinedRunError`. Its detail names the fault and the limit, but not the
id, year, month, day, age or percent that broke it: a message ends up in a
log. Only :func:`december_percents` names the years without an increase.
"""

from __future__ import annotations

import operator
import re
from collections.abc import Mapping
from datetime import date
from fractions import Fraction

import numpy as np

from populace_dynamics.track_b.gross_benefits import YearMonth

__all__ = [
    "LARGEST_PERCENT",
    "JoinedRunError",
    "as_date",
    "as_share",
    "cohort_year",
    "december_percents",
    "exact_number",
    "exact_weight",
    "first_full_month",
    "index_of",
    "month_index",
    "month_reached",
    "paid_year",
    "percent",
    "person_number",
    "person_text",
    "plain_int",
    "year_month",
]

#: No increase has ever been larger; a larger one is taken for a mistake.
LARGEST_PERCENT = 20
_LAST_YEAR = 9998  # The month after any month still has a date.
_PERSON = re.compile(r"0|[1-9][0-9]{0,18}")
_LARGEST_ID = 2**63 - 1  # An id's column is int64.


class JoinedRunError(ValueError):
    """A refusal of the joined run: a short code, and what is wrong."""

    def __init__(self, code: str, detail: str):
        super().__init__(code, detail)
        self.code = code
        self.detail = detail

    def __str__(self) -> str:
        return f"{self.code}: {self.detail}"


# Whole numbers


def _is_whole(value: object) -> bool:
    # NumPy files a span of time under its whole numbers.
    return isinstance(value, (int, np.integer)) and not isinstance(
        value, (bool, np.timedelta64)
    )


def _label(what: object) -> str:
    """The name for a message, if it's text without a digit.

    Anything else can be a table or an id that stands in the wrong place, so
    only its type is told.
    """
    if isinstance(what, str) and not any(sign.isdigit() for sign in what):
        return what
    return f"a value (with a {type(what).__name__} for its name)"


def plain_int(value: object, what: str = "value") -> int:
    """Python's ``int`` from a Python or NumPy whole number.

    ``what`` names the value in a message; see :func:`_label`.
    """
    if not _is_whole(value):
        raise JoinedRunError(
            "NOT_A_WHOLE_NUMBER",
            f"{_label(what)} must be a whole number, not "
            f"{type(value).__name__}",
        )
    return operator.index(value)


def person_text(value: object) -> str:
    """The id as text: 100006 gives "100006"."""
    number = plain_int(value, "person id")
    if number < 0:
        raise JoinedRunError("NOT_A_PERSON", "a person id is below 0")
    if number > _LARGEST_ID:
        raise JoinedRunError(
            "NOT_A_PERSON", "a person id is too large for the tables"
        )
    return str(number)


def person_number(text: object) -> int:
    """The id from the text that :func:`person_text` gives, and no other."""
    if not isinstance(text, str) or not _PERSON.fullmatch(text):
        raise JoinedRunError(
            "NOT_A_PERSON", "a person id must be text of plain digits"
        )
    if int(text) > _LARGEST_ID:
        raise JoinedRunError(
            "NOT_A_PERSON", "a person id is too large for the tables"
        )
    return int(text)


# Months


def _checked_year(year: object) -> int:
    year = plain_int(year, "year")
    if not 1 <= year <= _LAST_YEAR:
        raise JoinedRunError(
            "NOT_A_MONTH", f"a year is outside 1 to {_LAST_YEAR}"
        )
    return year


def _checked_index(index: object) -> int:
    index = plain_int(index, "month index")
    if not 12 <= index < 12 * (_LAST_YEAR + 1):
        raise JoinedRunError(
            "NOT_A_MONTH",
            f"a month index is outside the years 1 to {_LAST_YEAR}",
        )
    return index


def month_index(year: object, number: object) -> int:
    """The month's whole number: 12 x year + number - 1."""
    year, number = _checked_year(year), plain_int(number, "month")
    if not 1 <= number <= 12:
        raise JoinedRunError("NOT_A_MONTH", "a month is outside 1 to 12")
    return 12 * year + number - 1


def year_month(index: object) -> YearMonth:
    """The month as the family benefit rules take it."""
    year, before = divmod(_checked_index(index), 12)
    return YearMonth(year, before + 1)


def index_of(month: YearMonth) -> int:
    """The whole number of a month of the family benefit rules."""
    if not isinstance(month, YearMonth):
        raise JoinedRunError(
            "NOT_A_MONTH",
            f"a YearMonth is needed, not {type(month).__name__}",
        )
    return month_index(month.year, month.month)


def as_date(index: object, day: object = 1) -> date:
    """A day of the month, the first unless another is asked for."""
    year, before = divmod(_checked_index(index), 12)
    day = plain_int(day, "day")
    try:
        return date(year, before + 1, day)
    except (ValueError, OverflowError):
        raise JoinedRunError(
            "NOT_A_DATE", "the month has no such day"
        ) from None


def paid_year(index: object) -> int:
    """The year in which the benefit for this month is paid.

    A benefit is paid in the month after the one that it is for.
    """
    return (_checked_index(index) + 1) // 12


# Ages in months


def _birth(birth_date: object) -> date:
    if type(birth_date) is not date:
        raise JoinedRunError(
            "NOT_A_DATE",
            "a birth date must be a datetime.date, not "
            f"{type(birth_date).__name__}",
        )
    return birth_date


def _birthday_month(birth_date: object, months: object) -> int:
    """The month of the birthday on which the age is so many months."""
    birth_date, months = _birth(birth_date), plain_int(months, "age in months")
    if months < 0:
        raise JoinedRunError(
            "AGE_BELOW_ZERO", "an age in months must be 0 or more"
        )
    return month_index(birth_date.year, birth_date.month) + months


def month_reached(birth_date: date, months: int) -> int:
    """The month in which somebody reaches this age.

    That is on the day before the birthday, 20 CFR 404.2(c)(4), so for
    births on the 1st it is in the month before. It serves full retirement
    age, 16, 18, 50 and 60, but not the start of a benefit at 62: see
    :func:`first_full_month`.
    """
    month = _birthday_month(birth_date, months)
    return _checked_index(month - (birth_date.day == 1))


def first_full_month(birth_date: date, months: int) -> int:
    """The first month throughout which somebody has this age.

    A retirement or spouse's benefit at 62 starts then, 42 U.S.C. 402(a)
    and (b). Whoever is born on the 1st or 2nd has the age on the first day
    of the birthday's month already; everybody else has to wait for the next.
    """
    month = _birthday_month(birth_date, months)
    return _checked_index(month + (birth_date.day > 2))


def cohort_year(birth_date: date) -> int:
    """The year of the day before the birthday.

    It is the ``birth_year`` that the payment rules ask for.
    """
    return _checked_index(month_reached(birth_date, 0)) // 12


# Exact numbers


def exact_number(value: object, what: str = "value") -> Fraction:
    """The number as a fraction; a float counts by its shortest decimal.

    ``numpy.float32`` is refused, because widening it changes that decimal.
    """
    if _is_whole(value):
        return Fraction(operator.index(value))
    if isinstance(value, Fraction):
        # A fraction can hold NumPy's narrow numbers, which overflow.
        return Fraction(
            operator.index(value.numerator), operator.index(value.denominator)
        )
    if isinstance(value, float) and np.isfinite(value):
        return Fraction(repr(float(value)))
    found = value if isinstance(value, float) else type(value).__name__
    raise JoinedRunError(
        "NOT_A_NUMBER",
        f"{_label(what)} must be a finite number, not {found}",
    )


def exact_weight(value: object) -> Fraction:
    """A weight as a fraction, above 0."""
    weight = exact_number(value, "weight")
    if weight <= 0:
        raise JoinedRunError("BAD_WEIGHT", "a weight must be above 0")
    return weight


# Increases


def percent(value: object) -> Fraction:
    """A yearly increase in percent, a whole number of tenths.

    42 U.S.C. 415(i)(1)(D) rounds it to a tenth. So a share such as 0.028
    can't pass for a percent.
    """
    number = exact_number(value, "percent")
    if not 0 <= number <= LARGEST_PERCENT:
        raise JoinedRunError(
            "PERCENT_OUT_OF_RANGE",
            f"an increase is outside 0 to {LARGEST_PERCENT} percent",
        )
    if (10 * number).denominator != 1:
        raise JoinedRunError(
            "PERCENT_NOT_IN_TENTHS",
            "an increase is not a whole number of tenths of a percent",
        )
    return number


def as_share(value: object) -> Fraction:
    """The percent as a share: 2.8 gives 0.028, exactly."""
    return percent(value) / 100


def december_percents(
    percents: Mapping[int, object], first: int, last: int
) -> dict[int, Fraction]:
    """The increase of each December from ``first`` to ``last``.

    A year without one is refused, because no entry doesn't mean 0 percent.
    Every key has to be a whole number, those of other years included: 2027.0
    or ``True`` would be found under 2027 or 1 without a word.
    """
    first, last = _checked_year(first), _checked_year(last)
    if last < first:
        raise JoinedRunError(
            "YEARS_REVERSED", "the last year is before the first"
        )
    years = range(first, last + 1)
    if not hasattr(percents, "keys"):
        raise JoinedRunError(
            "NOT_A_MAPPING",
            "the increases must be filed under their years, not a "
            f"{type(percents).__name__}",
        )
    percents = {
        plain_int(year, "the year of an increase"): percents[year]
        for year in percents.keys()
    }
    missing = [str(year) for year in years if year not in percents]
    if missing:
        raise JoinedRunError(
            "INCREASE_MISSING",
            f"no increase for December of {', '.join(missing)}",
        )
    return {year: percent(percents[year]) for year in years}
