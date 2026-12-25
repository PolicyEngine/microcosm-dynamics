"""The month in which people claim retirement benefits, under present law.

Social Security's table 6.B5.1 counts new claims by whole years of age, but
it gives the claims in the month of full retirement age (FRA) a column of
their own. ``quiet_months`` turns a row of a year in which people reached 66
with an FRA of 66 into shares by month of age. ``at_own_fra`` then moves that
pile, and nothing else, to a later birth year's FRA. ``draw_word`` and
``draw_month`` give each person one month for life, which hangs only on the
seed and the person.

Months of age count from the month in which somebody attains age 0, the day
before the birthday (20 CFR 404.2(c)(4)): 744 is 62 and 840 is 70. The first
month with a benefit is 744 for births on the 2nd of a month and 745 for all
others, because the law asks for a full month at 62 (42 U.S.C. 402(a)).

The table can't say how claims spread over the months of a year of age, so
the caller has to choose the weights. It also counts only people who claimed.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from fractions import Fraction
from types import MappingProxyType

__all__ = [
    "EVEN_11",
    "EVEN_12",
    "PILE_AT_67_ASSUMED",
    "ClaimMonthError",
    "ClaimMonths",
    "at_own_fra",
    "draw_month",
    "draw_word",
    "for_claim_chances",
    "fra_birth_year",
    "quiet_months",
]

#: Even weights: twelve for a whole year of age, and eleven for the months
#: from 66 and one month on, since the pile at 66 has its own column.
EVEN_12 = (Fraction(1, 12),) * 12
EVEN_11 = (Fraction(1, 11),) * 11

#: The pile stands at 67. Nobody born from 1960 on, whose FRA that is, had
#: reached even 66 by 2025, the table's last year.
PILE_AT_67_ASSUMED = "PILE_AT_67_ASSUMED"

_AGE_62 = 62 * 12
_AGE_66 = 66 * 12
_AGE_67 = 67 * 12
_AGE_70 = 70 * 12
#: FRAs of people born from 1943 on (42 U.S.C. 416(l)).
_FRAS = range(_AGE_66, _AGE_67 + 1, 2)

_CONVERSIONS = "disability_conversion"
#: Columns that hold a number only when some other FRA than 66 is about.
_OTHER_FRAS = ("age65_at_fra", "age65_after_fra", "age66_before_fra")
#: The columns of a quiet row, with the years of age that each one covers.
#: ``age66_after_fra`` leaves out the first month of its year.
_SPREAD = {
    "age62": (62,),
    "age63": (63,),
    "age64": (64,),
    "age65_before_fra": (65,),
    "age66_after_fra": (66,),
    "age67_69": (67, 68, 69),
}
_PILE = "age66_at_fra"
_LAST = "age70plus"
_COLUMNS = {*_SPREAD, _PILE, _LAST, _CONVERSIONS, *_OTHER_FRAS}

_DRAW_KEY = "populace_dynamics.claim_response.v1"
_USES = ("month", "move")


class ClaimMonthError(ValueError):
    """The input is refused, for the reason that ``code`` names."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


def _require(condition: bool, code: str, message: str) -> None:
    if not condition:
        raise ClaimMonthError(code, message)


def fra_birth_year(birth_date: date) -> int:
    """The birth year that sets somebody's FRA.

    Births on 1 January count with the year before, because an age is
    attained on the day before the birthday. ``SSAParameters.fra_months``
    gives the FRA of the year that comes out.
    """
    return birth_date.year - (birth_date.month == birth_date.day == 1)


@dataclass(frozen=True)
class ClaimMonths:
    """The share of claims in each month of age, with the pile at ``fra``.

    ``shares`` runs from ``first_age`` to 840 without a gap and adds up to
    1. ``labels`` follows from ``fra`` and can't be set.
    """

    shares: Mapping[int, Fraction]
    fra: int
    first_age: int
    source: str
    labels: tuple[str, ...] = field(init=False)

    def __post_init__(self) -> None:
        _require(
            type(self.first_age) is int
            and self.first_age in (_AGE_62, _AGE_62 + 1),
            "BAD_FIRST_AGE",
            f"first_age must be 744 or 745, not {self.first_age!r}",
        )
        _require(
            type(self.fra) is int and self.fra in _FRAS,
            "NOT_PRESENT_LAW",
            f"fra must be 792, 794, ... or 804, not {self.fra!r}",
        )
        _require(
            isinstance(self.shares, Mapping)
            and list(self.shares) == list(range(self.first_age, _AGE_70 + 1)),
            "BAD_MONTH",
            "shares must run from first_age to 840 without a gap",
        )
        _require(
            _are_shares(tuple(self.shares.values())),
            "BAD_SHARE",
            "shares must be Fractions of zero or more that add up to 1",
        )
        object.__setattr__(self, "shares", MappingProxyType(dict(self.shares)))
        object.__setattr__(
            self,
            "labels",
            (PILE_AT_67_ASSUMED,) if self.fra == _AGE_67 else (),
        )


def _are_shares(shares: Sequence[Fraction]) -> bool:
    return (
        all(type(one) is Fraction and one >= 0 for one in shares)
        and sum(shares) == 1
    )


def _exact_shares(raw: Mapping[str, float | None]) -> dict[str, Fraction]:
    _require(
        isinstance(raw, Mapping), "BAD_SHARE", "raw must be a row's columns"
    )
    _require(
        raw.get(_PILE) is not None
        and all(raw.get(name) is None for name in _OTHER_FRAS),
        "ROW_NOT_QUIET",
        "the row isn't from a year in which people reached 66 with an FRA "
        "of 66 (2009 to 2020)",
    )
    _require(
        set(raw) == _COLUMNS,
        "BAD_SHARE",
        "raw must hold the table's twelve columns and no other",
    )
    exact = {}
    for name in (*_SPREAD, _PILE, _LAST):
        share = raw[name]
        _require(
            isinstance(share, int | float | Fraction)
            and not isinstance(share, bool)
            and math.isfinite(share)
            and share >= 0,
            "BAD_SHARE",
            f"{name} must be a finite number of zero or more, not {share!r}",
        )
        # The decimals as printed: 23.5 and not its nearest binary number.
        exact[name] = Fraction(str(share))
    total = sum(exact.values())
    _require(total > 0, "BAD_SHARE", "every share is zero")
    return {name: share / total for name, share in exact.items()}


def _check_weights(month_weights: Mapping[int, Sequence[Fraction]]) -> None:
    _require(
        isinstance(month_weights, Mapping)
        and set(month_weights) == set(range(62, 70)),
        "BAD_WEIGHTS",
        "month_weights must hold the ages from 62 to 69 and no other",
    )
    for age, weights in month_weights.items():
        size = 11 if age == 66 else 12
        _require(
            isinstance(weights, Sequence)
            and len(weights) == size
            and _are_shares(weights),
            "BAD_WEIGHTS",
            f"the weights at {age} must be {size} Fractions of zero or more "
            "that add up to 1",
        )


def quiet_months(
    raw: Mapping[str, float | None],
    month_weights: Mapping[int, Sequence[Fraction]],
    *,
    first_age: int,
    source: str,
) -> ClaimMonths:
    """Spread one quiet row of table 6.B5.1 over the months of age.

    ``raw`` is ``load_claim_age_reference(path).row(sex, year)["raw"]`` for
    a year from 2009 to 2020. Don't read it through
    ``claim_age_distribution``, which gives 2022 for every later year.
    Disability benefits that turned into retirement benefits aren't claims,
    so they're left out and the rest is taken as the whole.

    The pile at FRA stands in month 792 and everybody from 70 on in 840.
    ``month_weights`` spreads the other years of age: twelve weights each
    for 62 to 65 and 67 to 69, and eleven for 66, from month 793 on. The
    table has one share for 67 to 69, which splits evenly over the three.

    ``first_age`` is the first month with a benefit. If that's 745, the
    share of month 744 moves there.
    """
    exact = _exact_shares(raw)
    _check_weights(month_weights)
    shares = dict.fromkeys(range(_AGE_62, _AGE_70 + 1), Fraction(0))
    for name, ages in _SPREAD.items():
        for age in ages:
            weights = month_weights[age]
            start = age * 12 + (12 - len(weights))
            for month, weight in enumerate(weights, start):
                shares[month] = exact[name] / len(ages) * weight
    shares[_AGE_66] = exact[_PILE]
    shares[_AGE_70] = exact[_LAST]
    if first_age == _AGE_62 + 1:
        shares[first_age] += shares.pop(_AGE_62)
    return ClaimMonths(
        shares=shares, fra=_AGE_66, first_age=first_age, source=source
    )


def at_own_fra(months: ClaimMonths, fra: int) -> ClaimMonths:
    """Move the pile from 66 to ``fra``, and leave every other month alone.

    ``fra`` is the person's own under present law, from 792 to 804. The pile
    can be told apart only while it's alone in month 792, so ``months`` must
    come straight from ``quiet_months``.
    """
    _require(
        months.fra == _AGE_66,
        "NOT_PRESENT_LAW",
        f"the pile was already moved to {months.fra}",
    )
    _require(
        type(fra) is int and fra in _FRAS,
        "NOT_PRESENT_LAW",
        f"fra must be 792, 794, ... or 804, not {fra!r}",
    )
    shares = dict(months.shares)
    pile = shares[_AGE_66]
    shares[_AGE_66] = Fraction(0)
    shares[fra] += pile
    return ClaimMonths(
        shares=shares,
        fra=fra,
        first_age=months.first_age,
        source=months.source,
    )


def draw_word(person_id: int, seed: int, use: str) -> int:
    """A person's own random number, from 0 to 2**64 - 1.

    ``use`` is ``month`` for the month under present law, and ``move`` for
    whether that month moves with the FRA. The two are independent, and
    neither depends on who else is in the run.
    """
    _require(
        type(person_id) is int and type(seed) is int and use in _USES,
        "BAD_WORD",
        "a word needs an int for the person and the seed, and month or move, "
        f"not {person_id!r}, {seed!r} and {use!r}",
    )
    key = f"{_DRAW_KEY}|{seed}|{person_id}|{use}"
    digest = hashlib.sha256(key.encode("ascii")).digest()
    return int.from_bytes(digest[:8], "big")


def draw_month(months: ClaimMonths, word: int) -> int:
    """The first month whose running total exceeds ``word / 2**64``."""
    _require(
        type(word) is int and 0 <= word < 2**64,
        "BAD_WORD",
        f"word must be an int from 0 to 2**64 - 1, not {word!r}",
    )
    left = Fraction(word, 2**64)
    for month, share in months.shares.items():
        if left < share:
            return month
        left -= share
    raise AssertionError("shares that add up to 1 exceed every word")


def for_claim_chances(
    months: ClaimMonths,
) -> tuple[Mapping[int, Fraction], Mapping[int, tuple[Fraction, ...]]]:
    """Each age's share from 62 to 70, and twelve weights for 62 to 69.

    That's the form in which a schedule of monthly chances takes them. The
    labels stay behind on ``months``, so carry them along. An age without a
    share is refused: no weights follow from it.
    """
    shares = {}
    weights = {}
    for age in range(62, 70):
        twelve = [
            months.shares.get(month, Fraction(0))
            for month in range(age * 12, age * 12 + 12)
        ]
        total = sum(twelve)
        _require(
            total > 0,
            "BAD_SHARE",
            f"age {age} has no share, so it has no weights",
        )
        shares[age] = total
        weights[age] = tuple(share / total for share in twelve)
    shares[70] = months.shares[_AGE_70]
    return MappingProxyType(shares), MappingProxyType(weights)
