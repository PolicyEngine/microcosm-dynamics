"""A claiming step that draws a month among those still ahead.

The step in ``engine/claiming.py`` draws a whole age from 62 to 70, also
one that has gone by, so everybody whose age has passed claims in the first
projected year. ``claim_by_month`` draws a month of age instead, from the
months still ahead, with the pile of claims at each person's own full
retirement age (FRA). Give it to ``PeriodModules.claiming``. Finished runs
keep the old step.

**Months of age** count from the month in which somebody attains age 0, the
day before the birthday (20 CFR 404.2(c)(4)): 744 is 62 and 840 is 70. The
first month with a benefit is 744 for births on the 2nd of a month and 745
for all others (42 U.S.C. 402(a)). Waiting past 70 earns nothing
(402(w)(2)(A)), so nobody has a month after 840; whoever is unclaimed then
stays so, and is counted.

**Rows.** Going up by year of age, the chance of a claim within a year of
age is what is still ahead of its share, over that and all later shares, in
the row of the calendar year in which that year of age begins. Years after
``last_row`` take that row.

**Random numbers.** One word for each person, from SHA-256 of the seed, the
draw, the year in which the plan is drawn and the person's id. Neither the
order of the rows nor other people matter. The year belongs to it: a run
that stops and starts again would otherwise ask the people who are left,
whose words are the high ones, with the same words, and they would claim too
late.

That claims at FRA move on to 67 for births from 1960 is an assumption
(``PILE_AT_67_ASSUMED``). So are the weights of the months within an age and
the split of the table's column for 67 to 69, which the caller chooses. The
table counts only people who claimed (``EVERYONE_CLAIMS_BY_70``).
"""

from __future__ import annotations

import calendar
import hashlib
from collections.abc import Callable, Mapping, MutableMapping, Sequence
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from typing import Any

import numpy as np
import pandas as pd

from populace_dynamics.claim_months import (
    ClaimMonthError,
    ClaimMonths,
    at_fra,
    at_own_fra,
    draw_month,
    draw_word,
    fra_birth_year,
)
from populace_dynamics.engine.entrant_domains import outside_process
from populace_dynamics.engine.loop import PeriodContext

__all__ = [
    "BIRTH_DATE_DRAWN",
    "NO_MONTH_LEFT",
    "ClaimingPlanError",
    "MonthlyClaims",
    "claim_by_month",
    "draw_birth_dates",
    "months_ahead",
]

#: The label of a run whose birth dates come from :func:`draw_birth_dates`.
BIRTH_DATE_DRAWN = "BIRTH_DATE_DRAWN"

#: What ``claim_plan`` says of somebody unclaimed who has passed 70.
NO_MONTH_LEFT = "no_month_left"

_LAST = 840
_KEY = "populace_dynamics.claiming_by_month.v1"

FraSchedule = Callable[[int], int]


class ClaimingPlanError(ValueError):
    """A named refusal; ``code`` says which."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


@dataclass(frozen=True)
class MonthlyClaims:
    """What a run by months has to choose; nothing here has a default."""

    months: Mapping[tuple[str, int], ClaimMonths]
    last_row: int
    seed: int


def _hash(*parts: object) -> int:
    text = "|".join([_KEY, *map(str, parts)])
    return int.from_bytes(
        hashlib.sha256(text.encode("ascii")).digest()[:8], "big"
    )


def _start_month(born: date) -> int:
    """The calendar month, counted from year 0, of the day before birth."""
    return born.year * 12 + born.month - 1 - (born.day == 1)


def _first_claim_month(born: date) -> int:
    return 744 if born.day == 2 else 745


def draw_birth_dates(
    person_ids: Sequence[int], birth_years: Sequence[int], *, seed: int
) -> pd.DataFrame:
    """Even birth dates for people of whom only the birth year is known.

    Returns ``birth_month`` and ``birth_day``, row by row. A run that uses
    them carries the label :data:`BIRTH_DATE_DRAWN`.
    """
    rows = []
    for person_id, year in zip(person_ids, birth_years, strict=True):
        year = int(year)
        word = _hash("birth_date", seed, int(person_id))
        days = 365 + calendar.isleap(year)
        born = date.fromordinal(
            date(year, 1, 1).toordinal() + (word * days >> 64)
        )
        rows.append((born.month, born.day))
    index = person_ids.index if isinstance(person_ids, pd.Series) else None
    return pd.DataFrame(
        rows, columns=["birth_month", "birth_day"], index=index, dtype="int64"
    )


def _own_fra(born: date, fra_schedule: Any) -> int:
    lookup = getattr(fra_schedule, "fra_months", fra_schedule)
    year = fra_birth_year(born)
    try:
        return int(lookup(year))
    except (KeyError, TypeError) as error:
        raise ClaimingPlanError(
            "FRA_MISSING", f"no full retirement age for births in {year}"
        ) from error


def _own_row(
    months: Mapping[tuple[str, int], ClaimMonths],
    sex: str,
    year: int,
    first: int,
    fra: int,
) -> ClaimMonths:
    """One row of the table with the person's first month and FRA."""
    try:
        row = months[sex, year]
    except KeyError:
        raise ClaimingPlanError(
            "ROW_MISSING", f"no claims by month for {sex}, {year}"
        ) from None
    if row.first_age > first:
        raise ClaimingPlanError(
            "FIRST_MONTH_MISSING",
            f"the row for {sex}, {year} starts at {row.first_age}, but "
            f"births on the 2nd of a month can claim from {first}",
        )
    if row.first_age < first:
        shares = dict(row.shares)
        shares[first] = shares.get(first, Fraction(0)) + shares.pop(
            row.first_age, Fraction(0)
        )
        row = ClaimMonths(shares, row.fra, first, row.source, row.labels)
    try:
        return at_own_fra(row, fra)
    except ClaimMonthError as error:
        code = "FRA_MISSING" if row.fra == 792 else "ROW_ALREADY_MOVED"
        raise ClaimingPlanError(code, str(error)) from error


def months_ahead(
    sex: str,
    born: date,
    year: int,
    *,
    months: Mapping[tuple[str, int], ClaimMonths],
    last_row: int,
    fra_schedule: FraSchedule | Any,
) -> ClaimMonths:
    """The chance of each month of age still ahead in January of ``year``.

    ``months`` maps a sex and a claim year to what ``quiet_months`` gives
    for it, before ``at_own_fra``. ``fra_schedule`` maps a birth year to its
    FRA in months, or has a method ``fra_months`` that does.
    """
    start, first = _start_month(born), _first_claim_month(born)
    now = max(year * 12 - start, first)
    if now > _LAST:
        raise ClaimingPlanError(
            "NO_MONTH_LEFT", f"born on {born}, past 70 before {year}"
        )
    fra = _own_fra(born, fra_schedule)
    shares: dict[int, Fraction] = {}
    labels: dict[str, None] = {}
    sources: dict[str, None] = {}
    waiting = Fraction(1)
    for age in range(now // 12, _LAST // 12 + 1):
        begins = (start + age * 12) // 12
        row = _own_row(months, sex, min(begins, last_row), first, fra)
        ahead = {
            month: share
            for month, share in row.shares.items()
            if month >= max(now, age * 12)
        }
        left = sum(ahead.values())
        if left == 0:
            raise ClaimingPlanError(
                "ROW_WITHOUT_MONTH",
                f"{row.source}: nobody claims from month "
                f"{max(now, age * 12)} on",
            )
        labels |= dict.fromkeys(row.labels)
        sources |= {row.source: None}
        this_age = Fraction(0)
        for month, share in ahead.items():
            if month < (age + 1) * 12:
                shares[month] = waiting * share / left
                this_age += share / left
        waiting *= 1 - this_age
        if waiting == 0:
            break
    return ClaimMonths(shares, fra, first, "; ".join(sources), tuple(labels))


def _flags(frame: pd.DataFrame, column: str) -> tuple[np.ndarray, np.ndarray]:
    """Where a column is true, and where it is missing."""
    if column not in frame:
        return np.zeros(len(frame), bool), np.ones(len(frame), bool)
    missing = frame[column].isna().to_numpy(dtype=bool)
    values = frame[column].to_numpy(dtype=object)
    known = values[~missing]
    if not all(isinstance(value, bool | np.bool_) for value in known):
        raise ValueError(f"{column} must contain booleans or missing")
    true = np.zeros(len(frame), dtype=bool)
    true[~missing] = known.astype(bool)
    return true, missing


def _whole(frame: pd.DataFrame, column: str) -> pd.Series:
    """A column of whole numbers or missing; all missing if it isn't there."""
    if column not in frame:
        return pd.Series(pd.NA, index=frame.index, dtype="Int64")
    return frame[column].astype("Int64")


def _birth_date(year: int, month: Any, day: Any, person_id: object) -> date:
    if pd.isna(month) or pd.isna(day):
        raise ClaimingPlanError(
            "BIRTH_DATE_MISSING",
            f"person {person_id} may claim, but the birth month or day is "
            "missing; draw_birth_dates gives even ones",
        )
    try:
        return date(year, int(month), int(day))
    except ValueError as error:
        raise ClaimingPlanError(
            "BIRTH_DATE_MISSING",
            f"person {person_id}: {year}-{month}-{day} is no date",
        ) from error


def _count(frame: pd.DataFrame, rows: list[int]) -> dict[str, Any]:
    """People and weight; the weight is None if the frame has none."""
    weight = None
    if "weight" in frame:
        weight = float(frame["weight"].iloc[rows].sum())
    return {"people": len(rows), "weight": weight}


def claim_by_month(
    frame: pd.DataFrame,
    context: PeriodContext,
    rng: np.random.Generator,
    *,
    months: Mapping[tuple[str, int], ClaimMonths],
    last_row: int,
    seed: int,
    fra_schedule: FraSchedule | Any,
    claim_log: MutableMapping[int, dict[str, Any]] | None = None,
) -> pd.DataFrame:
    """Draw claiming months, and mark the claims that fall in this year.

    Asked are people who haven't claimed, aren't entitled to disability
    benefits and haven't converted from them, from the year of their first
    claim month on; not those whom ``outside_process`` puts outside
    ``"claiming"``. Each gets one plan, in the first year in which they are
    asked. A plan rests while a disability award lasts. If its month went
    by meanwhile, it is drawn again among the months still ahead; a month
    still ahead stays. Somebody who converts at FRA needs no plan any more:
    the conversion is the claim, without a draw, for everybody, and drops
    an open plan.

    ``months``, ``last_row`` and ``fra_schedule`` are those of
    :func:`months_ahead`. ``last_row`` has no default: 2020 was the first
    year of the pandemic, so a run says which row it ends on.

    Writes ``claim_age_months``, ``claim_age`` (whole years), ``claim_at_fra``
    (true only for a month drawn here), ``claimed``, ``claim_year`` (the
    calendar year of the month, once it is reached) and ``claim_plan``
    (:data:`NO_MONTH_LEFT` or missing).

    ``claim_log[year]`` gets people and weight ``"outside"`` (of an age to
    claim, but never asked), with ``"no_month_left"`` and ``"drawn_again"``,
    and the ``"labels"`` of the plans drawn in the year.
    """
    del rng
    year = int(context.year)
    needed = {"person_id", "sex", "birth_year"} - set(frame.columns)
    if needed:
        raise ValueError(f"claiming frame is missing columns {sorted(needed)}")
    if "year" in frame and not (frame["year"] == year).all():
        raise ValueError(f"the claiming step expects the year {year}")
    if len(frame) and not {"claimed", "claim_year"} <= set(frame.columns):
        raise ClaimingPlanError(
            "CLAIM_HISTORY_MISSING",
            "the frame must say who has claimed, and in which year",
        )

    claimed, unknown = _flags(frame, "claimed")
    entitled, _ = _flags(frame, "di_entitled")
    conversion_year = _whole(frame, "di_conversion_year")
    converted = _flags(frame, "di_converted")[0]
    converted |= conversion_year.notna().to_numpy(dtype=bool)
    awarded = _whole(frame, "di_award_year").notna().to_numpy(dtype=bool)
    outside = outside_process(frame, "claiming")

    plan = _whole(frame, "claim_age_months").to_numpy(
        dtype="float64", na_value=np.nan
    )
    old_plan = _whole(frame, "claim_age").notna().to_numpy(dtype=bool)
    waiting = ~claimed & ~converted
    if (waiting & old_plan & np.isnan(plan)).any():
        raise ClaimingPlanError(
            "PLAN_WITHOUT_MONTH",
            "somebody unclaimed has a planned age without a month, as the "
            "older step draws it",
        )

    birth_year = frame["birth_year"].to_numpy(dtype=np.int64)
    person_ids = frame["person_id"].to_numpy()
    sex = frame["sex"].astype(str).to_numpy()
    blank = pd.Series(pd.NA, index=frame.index, dtype="Int64")
    birth_month = frame.get("birth_month", blank).to_numpy(dtype=object)
    birth_day = frame.get("birth_day", blank).to_numpy(dtype=object)

    draw_seed = _hash("draw", seed, int(context.draw_index), year)
    plans: dict[tuple[str, date], ClaimMonths] = {}
    groups: dict[str, list[int]] = {
        "outside": [],
        "no_month_left": [],
        "drawn_again": [],
    }
    labels: set[str] = set()
    pile = _flags(frame, "claim_at_fra")[0]
    new_claim = converted & ~claimed
    of_age = waiting & ~entitled & (year - birth_year >= 62)
    for row in np.flatnonzero(of_age):
        month, day = birth_month[row], birth_day[row]
        if outside[row] and (pd.isna(month) or pd.isna(day)):
            groups["outside"].append(row)
            continue
        born = _birth_date(int(birth_year[row]), month, day, person_ids[row])
        start, first = _start_month(born), _first_claim_month(born)
        if (start + first) // 12 > year:
            continue
        if outside[row]:
            groups["outside"].append(row)
            continue
        if unknown[row]:
            raise ClaimingPlanError(
                "CLAIM_HISTORY_MISSING",
                f"person {person_ids[row]} may have claimed before {year}, "
                "and the frame doesn't say",
            )
        now = max(year * 12 - start, first)
        if now > _LAST:
            groups["no_month_left"].append(row)
            continue
        if plan[row] < now:
            if not awarded[row]:
                raise ClaimingPlanError(
                    "PLAN_PASSED",
                    f"person {person_ids[row]} planned month "
                    f"{int(plan[row])}, which passed before {year} without "
                    "a claim or a disability award",
                )
            groups["drawn_again"].append(row)
            plan[row] = np.nan
        if np.isnan(plan[row]):
            if (sex[row], born) not in plans:
                plans[sex[row], born] = months_ahead(
                    sex[row],
                    born,
                    year,
                    months=months,
                    last_row=last_row,
                    fra_schedule=fra_schedule,
                )
            chances = plans[sex[row], born]
            word = draw_word(int(person_ids[row]), draw_seed, "month")
            drawn = draw_month(chances, word)
            plan[row] = drawn
            pile[row] = at_fra(drawn, chances)
            labels.update(chances.labels)
        new_claim[row] = (start + int(plan[row])) // 12 == year

    plan[new_claim & converted] = np.nan
    pile[new_claim & converted] = False
    out = frame.copy()
    out["claim_age_months"] = pd.array(
        [pd.NA if np.isnan(x) else int(x) for x in plan], dtype="Int64"
    )
    out["claim_at_fra"] = pile
    whole_age = _whole(frame, "claim_age").copy()
    rewrite = waiting | new_claim
    whole_age[rewrite] = out.loc[rewrite, "claim_age_months"] // 12
    out["claim_age"] = whole_age
    out["claimed"] = claimed | new_claim
    claim_year = _whole(frame, "claim_year").copy()
    claim_year[new_claim] = conversion_year[new_claim].fillna(year)
    out["claim_year"] = claim_year
    status = np.full(len(frame), None, dtype=object)
    status[groups["no_month_left"]] = NO_MONTH_LEFT
    out["claim_plan"] = pd.array(status, dtype="string")
    if claim_log is not None:
        claim_log[year] = {
            name: _count(frame, rows) for name, rows in groups.items()
        } | {"labels": sorted(labels)}
    return out
