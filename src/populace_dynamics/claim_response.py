"""How one person's claiming month moves when full retirement age changes.

``move_month`` takes a claiming month under present law and gives the same
person's month under a reform, for a stated run: which share of the people
before, at and just after their full retirement age (FRA) moves with it.
The runs are assumptions to compare, not findings. ``LOW``, ``PILE_ONLY``
and ``HIGH`` are three of them, and in ``NOBODY_MOVES`` nobody moves. No
run is a default.

Nobody claims in the past. Both functions take ``not_before``, the person's
month of age in the first month in which they can still claim, or the first
month under today's law for somebody who hasn't reached that. A move to an
earlier month ends there. A drawn month before ``not_before`` is refused:
that person has claimed already, and a law that comes later moves nobody
who has.

People in a couple are taken to choose alone, which every ``Move`` says. The
mean that ``mean_months_added`` returns is a bare number without labels.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from fractions import Fraction

from populace_dynamics.claim_months import (
    ClaimMonthError,
    ClaimMonths,
    _check_now_first_age,
    _check_word,
)

__all__ = [
    "CLAIMS_HELD_FIXED",
    "COUPLES_CHOOSE_ALONE",
    "HIGH",
    "LOW",
    "NOBODY_MOVES",
    "OUTSIDE_PAST",
    "PILE_ONLY",
    "RAISED_TO_ENTRY",
    "RAISED_TO_FIRST_AGE",
    "ClaimGroup",
    "Law",
    "Move",
    "RunShares",
    "mean_months_added",
    "move_month",
]

#: On every ``Move``.
COUPLES_CHOOSE_ALONE = "COUPLES_CHOOSE_ALONE"
#: The FRA is the same under both laws, so no claim moves with it.
CLAIMS_HELD_FIXED = "CLAIMS_HELD_FIXED"
#: The month lay before the reform's first possible month, which is where
#: the person now claims.
RAISED_TO_FIRST_AGE = "RAISED_TO_FIRST_AGE"
#: The month lay in the past, so the person claims in the first month in
#: which they still can. Of the two limits, the later one gives the label,
#: and the first age if they are the same month.
RAISED_TO_ENTRY = "RAISED_TO_ENTRY"
#: The reform's FRA is above 67, which no cohort has seen, or below the
#: person's own today, and no FRA has fallen yet.
OUTSIDE_PAST = "OUTSIDE_PAST"

_AGE_63, _AGE_67, _AGE_70 = 756, 804, 840
_WORDS = 2**64


class ClaimGroup(Enum):
    """Where a claiming month lies, by the person's own FRA."""

    AGE_62 = "age_62"
    BEFORE = "before"
    AT_FRA = "at_fra"
    AFTER = "after"
    LATER = "later"


@dataclass(frozen=True)
class Law:
    """One person's FRA and first possible month, in months of age."""

    fra: int
    first_age: int

    def __post_init__(self) -> None:
        if type(self.fra) is not int:
            raise TypeError("fra must be an int")
        if self.fra >= _AGE_70:
            raise ClaimMonthError(
                "FRA_AT_70", f"at {self.fra} the groups run past 70"
            )
        if self.fra <= _AGE_63:
            raise ClaimMonthError(
                "FRA_TOO_EARLY", f"at {self.fra} nobody claims before FRA"
            )
        if (
            type(self.first_age) is not int
            or not 744 <= self.first_age <= _AGE_70
        ):
            raise ClaimMonthError(
                "BAD_FIRST_AGE", f"{self.first_age!r} isn't from 744 to 840"
            )


@dataclass(frozen=True)
class RunShares:
    """The share of each group that moves by the whole change of the FRA.

    With ``spread_rest``, the others who claim at FRA spread evenly over
    the months before the old one.
    """

    before: Fraction | int
    at_fra: Fraction | int
    after: Fraction | int
    spread_rest: bool

    def __post_init__(self) -> None:
        for name in ("before", "at_fra", "after"):
            share = getattr(self, name)
            if type(share) not in (int, Fraction) or not 0 <= share <= 1:
                raise ClaimMonthError(
                    "BAD_RUN", f"{name} is {share!r}, not a share"
                )
        if type(self.spread_rest) is not bool:
            raise ClaimMonthError("BAD_RUN", "spread_rest must be a bool")


NOBODY_MOVES = RunShares(0, 0, 0, False)
LOW = RunShares(0, Fraction(3, 4), 0, True)
PILE_ONLY = RunShares(0, 1, 0, False)
HIGH = RunShares(Fraction(1, 2), 1, 1, False)


@dataclass(frozen=True)
class Move:
    """The month under the reform, and how it came about."""

    month: int
    group: ClaimGroup
    labels: tuple[str, ...]


def _group(month: int, fra: int) -> ClaimGroup:
    if month < _AGE_63:
        return ClaimGroup.AGE_62
    if month < fra:
        return ClaimGroup.BEFORE
    if month == fra:
        return ClaimGroup.AT_FRA
    if month < fra + 12:
        return ClaimGroup.AFTER
    return ClaimGroup.LATER


def _check_not_before(not_before: int, now: Law) -> None:
    if (
        type(not_before) is not int
        or not now.first_age <= not_before <= _AGE_70
    ):
        raise ClaimMonthError(
            "BAD_MONTH",
            f"not_before is {not_before!r}, not from {now.first_age} to 840",
        )


def _check_laws(now: Law, reform: Law, run: RunShares) -> None:
    _check_now_first_age(now.first_age)
    if reform.first_age < now.first_age:
        raise ClaimMonthError(
            "BAD_FIRST_AGE",
            "the reform lets people claim earlier, and nothing here says "
            "who would",
        )
    if type(run) is not RunShares:
        raise ClaimMonthError("BAD_RUN", f"{run!r} isn't a RunShares")


def _share_that_moves(
    group: ClaimGroup, now: Law, reform: Law, run: RunShares
) -> Fraction:
    if now.fra == reform.fra:
        return Fraction(0)
    shares = {
        ClaimGroup.BEFORE: run.before,
        ClaimGroup.AT_FRA: run.at_fra,
        ClaimGroup.AFTER: run.after,
    }
    return Fraction(shares.get(group, 0))


def _spreads(group: ClaimGroup, now: Law, reform: Law, run: RunShares) -> bool:
    return (
        run.spread_rest
        and group is ClaimGroup.AT_FRA
        and now.fra != reform.fra
    )


def _shifted(month: int, now: Law, reform: Law) -> int:
    return min(month + reform.fra - now.fra, _AGE_70)


def move_month(
    month: int,
    *,
    now: Law,
    reform: Law,
    run: RunShares,
    word: int,
    not_before: int,
) -> Move:
    """One person's claiming month under the reform.

    ``not_before`` is the first month of age in which the person can still
    claim. ``month`` can't lie before it, and the move ends there at the
    earliest.

    ``word`` is ``draw_word(person_id, seed, "move")``. It must not be the
    word that drew the month, or the month would decide who moves.
    """
    _check_laws(now, reform, run)
    if type(month) is not int or not now.first_age <= month <= _AGE_70:
        raise ClaimMonthError(
            "BAD_MONTH", f"{month!r} isn't from {now.first_age} to 840"
        )
    _check_not_before(not_before, now)
    if month < not_before:
        raise ClaimMonthError(
            "BAD_MONTH",
            f"somebody who claimed at {month} isn't still waiting at "
            f"{not_before}",
        )
    _check_word(word)
    group = _group(month, now.fra)
    share = _share_that_moves(group, now, reform, run)
    point = Fraction(word, _WORDS)

    labels = [COUPLES_CHOOSE_ALONE]
    if now.fra == reform.fra:
        labels.append(CLAIMS_HELD_FIXED)
    if reform.fra > _AGE_67 or reform.fra < now.fra:
        labels.append(OUTSIDE_PAST)
    if point < share:
        month = _shifted(month, now, reform)
    elif _spreads(group, now, reform, run):
        place = (point - share) / (1 - share) * (now.fra - now.first_age)
        month = now.first_age + int(place)
    if month < max(reform.first_age, not_before):
        if not_before > reform.first_age:
            month = not_before
            labels.append(RAISED_TO_ENTRY)
        else:
            month = reform.first_age
            labels.append(RAISED_TO_FIRST_AGE)
    return Move(month, group, tuple(labels))


def mean_months_added(
    months: ClaimMonths,
    *,
    now: Law,
    reform: Law,
    run: RunShares,
    not_before: int,
) -> Fraction:
    """The exact mean of the months that ``move_month`` adds.

    ``months`` must stand at the FRA and first month of ``now``. Only the
    months from ``not_before`` on count, with their shares taken as one. The
    months that the rest of the pile spreads over count as equally likely.
    """
    _check_laws(now, reform, run)
    if months.first_age != now.first_age:
        raise ClaimMonthError(
            "BAD_FIRST_AGE",
            f"the shares start at {months.first_age}, now at {now.first_age}",
        )
    if months.fra != now.fra:
        raise ClaimMonthError(
            "NOT_PRESENT_LAW",
            f"the pile stands at {months.fra}, now's FRA is {now.fra}",
        )
    _check_not_before(not_before, now)
    ahead = {
        month: share
        for month, share in months.shares.items()
        if month >= not_before
    }
    left = sum(ahead.values())
    if left == 0:
        raise ClaimMonthError(
            "NO_MONTH_LEFT", f"no claims from month {not_before} on"
        )
    earliest = max(reform.first_age, not_before)
    earlier = range(now.first_age, now.fra)
    total = Fraction(0)
    for month, weight in ahead.items():
        group = _group(month, now.fra)
        share = _share_that_moves(group, now, reform, run)
        moved = max(_shifted(month, now, reform), earliest)
        if _spreads(group, now, reform, run):
            spread = sum(max(one, earliest) for one in earlier)
            rest = Fraction(spread, len(earlier))
        else:
            rest = Fraction(max(month, earliest))
        total += weight * (share * moved + (1 - share) * rest - month)
    return total / left
