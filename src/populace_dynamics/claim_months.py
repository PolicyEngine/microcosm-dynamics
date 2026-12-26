"""The month in which people claim retirement benefits under present law.

Social Security's table 6.B5.1 gives each year's new claimants by age at
entitlement. For people who reached 66 between 2009 and 2020, when full
retirement age (FRA) was 66, it shows the pile of claims at FRA as a
column of its own. ``quiet_months`` spreads such a row over months of age,
and ``at_own_fra`` puts the pile at another person's FRA.

Months of age count from the month in which somebody attains age 0, the
day before the birthday (20 CFR 404.2(c)(4)): 744 is 62 and 840 is 70. The
first month with a benefit is 744 for births on the 2nd of a month and 745
for all others (42 U.S.C. 402(a) asks for a full month at 62).

The table can't say how claims spread over the months of one age, or over
the ages 67, 68 and 69, which share a column. The caller chooses both, and
nothing here is a default. The table counts only people who claimed, so
every result says that everybody claims by 70. That's an assumption: all
claims at 70 or later count at month 840. Disability conversions aren't
claims, so they are left out.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from types import MappingProxyType

__all__ = [
    "EVEN_11",
    "EVEN_12",
    "EVEN_LATE_AGES",
    "EVERYONE_CLAIMS_BY_70",
    "PILE_AT_67_ASSUMED",
    "ClaimMonthError",
    "ClaimMonths",
    "at_fra",
    "at_own_fra",
    "draw_month",
    "draw_word",
    "for_claim_chances",
    "fra_birth_year",
    "quiet_months",
]

#: On every row that ``quiet_months`` spreads.
EVERYONE_CLAIMS_BY_70 = "EVERYONE_CLAIMS_BY_70"
#: Nobody with an FRA of 67 had reached 66 by the end of 2025, so no row
#: shows a pile at 67. They're born from 2 January 1960 on.
PILE_AT_67_ASSUMED = "PILE_AT_67_ASSUMED"

#: Even weights for the twelve months of an age, and for the eleven months
#: of age 66 after the pile.
EVEN_12 = (Fraction(1, 12),) * 12
EVEN_11 = (Fraction(1, 11),) * 11
#: The column for 67 to 69 in three equal parts.
EVEN_LATE_AGES = MappingProxyType(dict.fromkeys((67, 68, 69), Fraction(1, 3)))

_AGE_63 = 756
_LAST = 840
_QUIET_FRA = 792
_WORDS = 2**64
_DRAW_KEY = "populace_dynamics.claim_response.v1"
_USES = ("month", "move")

#: The columns of a quiet row that count claims, and the numbers that no
#: quiet row has.
_CLAIM_COLUMNS = (
    "age62",
    "age63",
    "age64",
    "age65_before_fra",
    "age66_at_fra",
    "age66_after_fra",
    "age67_69",
    "age70plus",
)
_UNQUIET_COLUMNS = ("age65_at_fra", "age65_after_fra", "age66_before_fra")


class ClaimMonthError(ValueError):
    """A named refusal; ``code`` says which."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


def _check_now_first_age(first_age: int) -> None:
    if type(first_age) is not int or first_age not in (744, 745):
        raise ClaimMonthError(
            "BAD_FIRST_AGE", f"{first_age!r} is neither 744 nor 745"
        )


def _check_fra(fra: int) -> None:
    """The one check of a full retirement age, for shares and for laws."""
    if type(fra) is not int:
        raise ClaimMonthError("BAD_MONTH", f"the FRA {fra!r} isn't an int")
    if fra >= _LAST:
        raise ClaimMonthError("FRA_AT_70", f"at {fra} the groups run past 70")
    if fra <= _AGE_63:
        raise ClaimMonthError(
            "FRA_TOO_EARLY", f"at {fra} nobody claims before FRA"
        )


def _check_source(source: str) -> None:
    if not isinstance(source, str) or not source.strip():
        raise ClaimMonthError("NO_SOURCE", "source must be named")


def _holds_ages(table: object, ages: range) -> bool:
    """Whether a mapping holds these ages, as ints, and no others."""
    return (
        isinstance(table, Mapping)
        and all(type(age) is int for age in table)
        and set(table) == set(ages)
    )


def _check_word(word: int) -> None:
    if type(word) is not int or not 0 <= word < _WORDS:
        raise ClaimMonthError("BAD_WORD", f"{word!r} isn't a 64-bit word")


def table_number(value: object, name: str) -> Fraction:
    """A number of the table, exactly as printed."""
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or value < 0
    ):
        raise ClaimMonthError(
            "BAD_SHARE", f"{name} is {value!r}, not a number from zero up"
        )
    return Fraction(str(value))


def fra_birth_year(birth_date: date) -> int:
    """The birth year that sets the FRA.

    Somebody born on 1 January attains each age on 31 December, so that
    person counts with the year before.
    """
    if type(birth_date) is not date:
        raise TypeError("birth_date must be a date")
    return birth_date.year - (birth_date.month == birth_date.day == 1)


@dataclass(frozen=True)
class ClaimMonths:
    """The share of claims at each month of age. Shares add up to 1.

    A month that isn't named has the share zero. The FRA lies between 63
    and 70, as in ``Law``.
    """

    shares: Mapping[int, Fraction]
    fra: int
    first_age: int
    source: str
    labels: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _check_now_first_age(self.first_age)
        _check_fra(self.fra)
        _check_source(self.source)
        for month, share in self.shares.items():
            if type(month) is not int or not self.first_age <= month <= _LAST:
                raise ClaimMonthError(
                    "BAD_MONTH",
                    f"{month!r} isn't from {self.first_age} to {_LAST}",
                )
            if type(share) is not Fraction or share < 0:
                raise ClaimMonthError(
                    "BAD_SHARE", f"the share at {month} is {share!r}"
                )
        if sum(self.shares.values()) != 1:
            raise ClaimMonthError("BAD_SHARE", "the shares don't add up to 1")
        ordered = MappingProxyType(dict(sorted(self.shares.items())))
        object.__setattr__(self, "shares", ordered)


def _check_weights(month_weights: Mapping[int, Sequence[Fraction]]) -> None:
    if not _holds_ages(month_weights, range(62, 70)):
        raise ClaimMonthError(
            "BAD_WEIGHTS", "month_weights must hold the ages 62 to 69"
        )
    for age, weights in month_weights.items():
        size = 11 if age == 66 else 12
        if (
            not isinstance(weights, Sequence)
            or len(weights) != size
            or not all(type(one) is Fraction and one >= 0 for one in weights)
            or sum(weights) != 1
        ):
            raise ClaimMonthError(
                "BAD_WEIGHTS",
                f"age {age} needs {size} Fractions from zero up that add "
                "up to 1",
            )


def _check_late_ages(late_ages: Mapping[int, Fraction]) -> None:
    if (
        not _holds_ages(late_ages, range(67, 70))
        or not all(
            type(one) is Fraction and one >= 0 for one in late_ages.values()
        )
        or sum(late_ages.values()) != 1
    ):
        raise ClaimMonthError(
            "BAD_WEIGHTS",
            "late_ages needs Fractions from zero up for 67, 68 and 69 that "
            "add up to 1",
        )


def quiet_months(
    raw: Mapping[str, int | float | None],
    month_weights: Mapping[int, Sequence[Fraction]],
    *,
    first_age: int,
    late_ages: Mapping[int, Fraction],
    source: str,
) -> ClaimMonths:
    """Spread one quiet row of the table over months of age.

    ``raw`` is a row's ``raw`` mapping for a year from 2009 to 2020. The
    pile stands in month 792 and everybody of 70 or more in month 840. The
    column for 67 to 69 splits over the three ages by ``late_ages``, and
    ``EVEN_LATE_AGES`` gives a third to each. ``month_weights`` spreads
    each age over its months: eleven of them for 66, from 793 on.
    With ``first_age`` 745, month 744's share moves there.
    """
    _check_now_first_age(first_age)
    _check_weights(month_weights)
    _check_late_ages(late_ages)
    _check_source(source)
    if raw.get("age66_at_fra") is None or any(
        raw.get(name) is not None for name in _UNQUIET_COLUMNS
    ):
        raise ClaimMonthError(
            "ROW_NOT_QUIET", f"{source}: not everybody's FRA was 66"
        )
    row = {name: table_number(raw.get(name), name) for name in _CLAIM_COLUMNS}
    total = sum(row.values())
    if total == 0:
        raise ClaimMonthError("BAD_SHARE", f"{source}: nobody claimed")

    ages = {62: row["age62"], 63: row["age63"], 64: row["age64"]}
    ages |= {65: row["age65_before_fra"], 66: row["age66_after_fra"]}
    ages |= {age: row["age67_69"] * late_ages[age] for age in (67, 68, 69)}
    shares = dict.fromkeys(range(first_age, _LAST + 1), Fraction(0))
    for age, share in ages.items():
        start = _QUIET_FRA + 1 if age == 66 else age * 12
        for place, weight in enumerate(month_weights[age]):
            month = max(start + place, first_age)
            shares[month] += share * weight / total
    shares[_QUIET_FRA] = row["age66_at_fra"] / total
    shares[_LAST] = row["age70plus"] / total
    labels = (EVERYONE_CLAIMS_BY_70,)
    return ClaimMonths(shares, _QUIET_FRA, first_age, source, labels)


def at_own_fra(months: ClaimMonths, fra: int) -> ClaimMonths:
    """Move the pile, and nothing else, from 66 to the person's own FRA.

    ``months`` must come from ``quiet_months``: once moved, the pile can't
    be told from the other claims in its month.
    """
    if months.fra != _QUIET_FRA:
        raise ClaimMonthError(
            "NOT_PRESENT_LAW", f"the pile has already moved to {months.fra}"
        )
    if type(fra) is not int or fra not in range(792, 805, 2):
        raise ClaimMonthError(
            "NOT_PRESENT_LAW", f"no FRA from 66 to 67 is {fra!r} months"
        )
    shares = dict(months.shares)
    pile = shares.get(_QUIET_FRA, Fraction(0))
    shares[_QUIET_FRA] = Fraction(0)
    shares[fra] = shares.get(fra, Fraction(0)) + pile
    labels = months.labels + ((PILE_AT_67_ASSUMED,) if fra == 804 else ())
    return ClaimMonths(shares, fra, months.first_age, months.source, labels)


def draw_word(person_id: int, seed: int, use: str) -> int:
    """64 random bits for one person and one use, ``month`` or ``move``."""
    if type(person_id) is not int or type(seed) is not int or use not in _USES:
        raise ClaimMonthError(
            "BAD_WORD",
            f"no word for person {person_id!r}, seed {seed!r}, use {use!r}",
        )
    key = f"{_DRAW_KEY}|{seed}|{person_id}|{use}"
    digest = hashlib.sha256(key.encode("ascii")).digest()
    return int.from_bytes(digest[:8], "big")


def draw_month(
    months: ClaimMonths, word: int, *, not_before: int | None = None
) -> int:
    """The first month whose running total exceeds ``word / 2**64``.

    ``not_before`` is the first month of age that's still ahead when the
    plan is drawn. Earlier months then count 0, and the rest is divided by
    its sum.
    """
    _check_word(word)
    if not_before is not None and type(not_before) is not int:
        raise ClaimMonthError("BAD_MONTH", f"{not_before!r} isn't a month")
    ahead = {
        month: share
        for month, share in months.shares.items()
        if not_before is None or month >= not_before
    }
    left = sum(ahead.values())
    if left == 0:
        raise ClaimMonthError(
            "NO_MONTH_LEFT", f"no claims from month {not_before} on"
        )
    point, total = Fraction(word, _WORDS) * left, Fraction(0)
    for month, share in ahead.items():
        total += share
        if total > point:
            return month
    raise AssertionError("the word is below 1, so a month was found")


def at_fra(month: int, months: ClaimMonths) -> bool:
    """Whether the month is the person's own FRA.

    That claim is an outcome of its own and has a factor of 1.
    """
    if type(month) is not int or not months.first_age <= month <= _LAST:
        raise ClaimMonthError(
            "BAD_MONTH", f"{month!r} isn't from {months.first_age} to {_LAST}"
        )
    return month == months.fra


def for_claim_chances(
    months: ClaimMonths,
) -> tuple[dict[int, Fraction], dict[int, tuple[Fraction, ...]]]:
    """The shares by age from 62 to 70, and the weights of 62 to 69.

    This is the form that a monthly chance of claiming is worked out from.
    An age without a share gets even weights, which then weigh nothing.
    """
    shares, weights = {70: months.shares.get(_LAST, Fraction(0))}, {}
    for age in range(62, 70):
        parts = [
            months.shares.get(age * 12 + place, Fraction(0))
            for place in range(12)
        ]
        shares[age] = sum(parts)
        weights[age] = (
            tuple(part / shares[age] for part in parts)
            if shares[age]
            else EVEN_12
        )
    return dict(sorted(shares.items())), weights
