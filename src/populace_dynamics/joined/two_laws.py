"""Who loses what under a second law, on the same lives.

A :class:`Reform` is a law and its yearly increases under a name; today's law
is one too. For now a second law can only change the increases, from that of
December 2025 on: the benefits of the start are worked back from the file
once, under today's law, and hold every earlier increase.

:func:`compare_people` holds what each person was paid in a year under two
laws against each other, and :func:`by_birth_group` adds that up by ten years
of birth. Both say :data:`WORK_HELD_FIXED`: nobody works, claims or dies
otherwise because of the second law.

A year in which the rules refuse somebody a month has no sum. Such people
stand in ``Compared.only_one`` if just one law answers, else in
``Compared.neither``, so nobody is lost.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Protocol

import pandas as pd

from populace_dynamics.joined.lives_book import Book
from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    exact_number,
    exact_weight,
    percent,
    plain_int,
)
from populace_dynamics.joined.yearly_table import _refuse, check_rows
from populace_dynamics.ss.params import SSAParameters

__all__ = [
    "FIRST_CHANGE",
    "WORK_HELD_FIXED",
    "Compared",
    "Reform",
    "by_birth_group",
    "compare_people",
    "lower_increases",
]

#: What every comparison of two laws takes for granted.
WORK_HELD_FIXED = "everybody works, claims and dies as under today's law"
#: The first December whose increase a second law can change.
FIRST_CHANGE = 2025

_PARTS = ["retirement", "disability", "survivors", "dependents"]
_KEY = ["person_id", "year"]


@dataclass(frozen=True)
class Reform:
    """A law with its increases, in percent by the year of their December."""

    name: str
    law: SSAParameters
    increases: Mapping[int, object]

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name:
            raise JoinedRunError("NO_NAME", "a law needs a name")
        checked = {
            plain_int(year, "year"): percent(value)
            for year, value in self.increases.items()
        }
        object.__setattr__(self, "increases", dict(sorted(checked.items())))


def lower_increases(
    today: Reform, name: str, *, points: object, first: int
) -> Reform:
    """Today's law with each increase from ``first`` on lower by ``points``.

    ``points`` are percentage points: 1 makes 2.8 percent 1.8.
    """
    first, points = plain_int(first, "year"), exact_number(points, "points")
    if first < FIRST_CHANGE:
        raise JoinedRunError(
            "PAST_CHANGED",
            f"an increase before December {FIRST_CHANGE} can't change",
        )
    changed = {
        year: value - points if year >= first else value
        for year, value in today.increases.items()
    }
    below = sum(value < 0 for value in changed.values())
    if below:
        raise JoinedRunError(
            "INCREASE_BELOW_ZERO", f"{below} increase(s) would be below 0"
        )
    return Reform(name, today.law, changed)


class _Money(Protocol):
    """The part of a run that is compared here."""

    reform: Reform
    person_money: pd.DataFrame
    payments: pd.DataFrame
    book_digest: str


@dataclass(frozen=True, eq=False)
class Compared:
    """What two laws paid each person in each year, in whole dollars.

    ``people`` has ``person_id``, ``year``, ``weight``, ``dollars_one``,
    ``dollars_other``, ``difference``, which is the other's less the one's,
    and ``cause``: "increase" where they differ. ``only_one`` has whom just
    one law answers, with the name of that ``law``, its ``dollars`` and the
    other's ``reason``. ``neither`` has whom both refuse.
    """

    one: str
    other: str
    people: pd.DataFrame
    only_one: pd.DataFrame
    neither: pd.DataFrame
    held_fixed: str = field(default=WORK_HELD_FIXED)


def _check_laws(one: Reform, other: Reform) -> None:
    if one.name == other.name:
        raise JoinedRunError("SAME_NAME", "two laws with one name")
    if one.law != other.law:
        raise JoinedRunError(
            "LAW_NOT_BUILT", "for now two laws differ in increases alone"
        )
    years = one.increases.keys() | other.increases.keys()
    past = [
        year
        for year in years
        if year < FIRST_CHANGE
        and one.increases.get(year) != other.increases.get(year)
    ]
    if past:
        raise JoinedRunError(
            "PAST_CHANGED",
            f"{len(past)} increase(s) before December {FIRST_CHANGE} differ",
        )
    if one.increases.keys() != other.increases.keys():
        raise JoinedRunError(
            "INCREASE_MISSING", "only one law has an increase for some year"
        )


def _year_money(run: _Money) -> pd.DataFrame:
    """Each person's dollars in a year, and why they aren't known."""
    money = run.person_money
    check_rows("person_money", money)
    if (money["law"] != run.reform.name).any():
        raise JoinedRunError(
            "OTHER_LAW", "the money of a run carries another law's name"
        )
    refused = run.payments[run.payments["reason"].notna()]
    reasons = (
        refused.sort_values(["person_id", "benefit_month", "reason"])
        .drop_duplicates(["person_id", "paid_year"])
        .set_index(["person_id", "paid_year"])["reason"]
    )
    keys = pd.MultiIndex.from_frame(money[_KEY])
    unknown = money["refused_months"] > 0
    dollars = money[_PARTS].sum(axis=1, skipna=False).astype("Int64")
    out = money[_KEY].assign(
        dollars=dollars.mask(unknown).to_numpy(),
        reason=reasons.reindex(keys).astype("object").to_numpy(),
    )
    _refuse(
        {"AMOUNT_OR_REASON": out["dollars"].isna() == out["reason"].isna()}
    )
    return out


def compare_people(one: _Money, other: _Money, book: Book) -> Compared:
    """What each person got under two laws, on the same book."""
    _check_laws(one.reform, other.reform)
    if {one.book_digest, other.book_digest} != {book.digest()}:
        raise JoinedRunError(
            "OTHER_BOOK", "the two laws weren't paid on this book"
        )
    both = _year_money(one).merge(
        _year_money(other),
        on=_KEY,
        how="outer",
        suffixes=("_one", "_other"),
        indicator="side",
        validate="one_to_one",
    )
    weight = book.people.set_index("person_id")["weight"]
    _refuse(
        {
            "OTHER_PEOPLE": both["side"] != "both",
            "UNKNOWN_PERSON": ~both["person_id"].isin(weight.index),
        }
    )
    both = both.sort_values(_KEY, ignore_index=True)
    both.insert(2, "weight", both["person_id"].map(weight))
    first, second = both["dollars_one"], both["dollars_other"]
    answered = first.notna() & second.notna()

    people = both[answered].reset_index(drop=True)
    difference = people["dollars_other"] - people["dollars_one"]
    people = people[[*_KEY, "weight", "dollars_one", "dollars_other"]].assign(
        difference=difference,
        cause=difference.ne(0).map({True: "increase", False: ""}),
    )
    single = both[first.notna() != second.notna()].reset_index(drop=True)
    by_one = single["dollars_one"].notna()
    only_one = single[[*_KEY, "weight"]].assign(
        law=by_one.map({True: one.reform.name, False: other.reform.name}),
        dollars=single["dollars_one"].fillna(single["dollars_other"]),
        reason=single["reason_other"].where(by_one, single["reason_one"]),
    )
    neither = both[first.isna() & second.isna()].reset_index(drop=True)
    neither = neither[[*_KEY, "weight", "reason_one", "reason_other"]]
    for table in (people, only_one, neither):
        table.attrs["held_fixed"] = WORK_HELD_FIXED
    return Compared(
        *(one.reform.name, other.reform.name, people, only_one, neither)
    )


def by_birth_group(compared: Compared, book: Book) -> pd.DataFrame:
    """The two laws by ten years of birth and by year.

    A row has ``people`` and ``weight`` whom both laws answer, the weighted
    ``dollars_one`` and ``dollars_other``, and ``loss_percent``, by how much
    the other is lower. Beside them ``people_refused`` and
    ``weight_refused`` count whoever at least one law doesn't answer.
    """
    births = book.people.set_index("person_id")["birth_year"] // 10 * 10
    found: dict[tuple[int, int], list] = {}

    def line(person: int, year: int) -> list:
        key = int(births[person]), int(year)
        return found.setdefault(key, [0, *[Fraction()] * 3, 0, Fraction()])

    names = [*_KEY, "weight"]
    paid = compared.people[[*names, "dollars_one", "dollars_other"]]
    for person, year, weight, *dollars in paid.itertuples(
        index=False, name=None
    ):
        cells, weight = line(person, year), exact_weight(weight)
        cells[0] += 1
        cells[1] += weight
        cells[2] += weight * int(dollars[0])
        cells[3] += weight * int(dollars[1])
    for table in (compared.only_one, compared.neither):
        for person, year, weight in table[names].itertuples(
            index=False, name=None
        ):
            cells = line(person, year)
            cells[4] += 1
            cells[5] += exact_weight(weight)
    out = pd.DataFrame(
        [
            {
                "born_from": born,
                "born_to": born + 9,
                "year": year,
                "people": people,
                "weight": float(weight),
                "dollars_one": float(one),
                "dollars_other": float(other),
                "loss_percent": (
                    float(100 * (one - other) / one) if one else 0.0
                ),
                "people_refused": refused,
                "weight_refused": float(refused_weight),
            }
            for (born, year), (
                *(people, weight, one, other, refused, refused_weight),
            ) in sorted(found.items())
        ]
    )
    out.attrs["held_fixed"] = WORK_HELD_FIXED
    return out
