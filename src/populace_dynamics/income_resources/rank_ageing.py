"""Age each unit's wealth, pension or other income by its rank at the start.

A unit is a household or an adult. An amount is a balance or a year's
sum. Each unit keeps the rank that it has within its group in the start
year. In a later year it gets the amount that has this rank in the start
year's cross-section of the group it is in by then, times the growth of
the amount's index. A unit that gets no amount is counted under the
reason. :func:`fit_ranks` ranks the units at the start, and
:func:`age_amounts` gives the amounts of a later year.

A rank is the share of the group's weight below the unit's amount, plus
half the share at it, so equal amounts have one rank. Only units with a
known amount count in these shares. Zeros are the exception: a draw of
each unit's own puts them in an order that holds for the whole
projection. The amount for a rank is the smallest one whose share of
weight at or below it reaches the rank; a difference below 1e-12 is
rounding. No amount is interpolated or rounded.

What the caller passes, by ``docs/plans/microcosm-start.md`` section 2.3:

* **An index for each amount**, all from the run's own baseline: wages for
  amounts like earnings, prices for pensions with cost-of-living
  increases, and PolicyEngine-US's uprating for the rest.
* **Groups.** Households by the head's sex, five-year age band, and
  couple or single. Adults by sex and five-year age band. Couple or
  single must mean the same in both years. If a couple that lives
  together counts at the start and only a married one later, a home
  changes its group without a cause.
* **Household amounts from the starting wealth tables:** the parts of the
  total ``net_worth`` (``liquid_assets``, ``ira_annuity``,
  ``other_property``, ``home_equity`` and ``debts``), made null where
  ``wealth_state`` is ``does_not_add_up``; and ``accounts_known``, null
  where ``accounts_unknown`` isn't 0.
* **Adults' amounts:** ``pension_income``, in dollars of the year before
  the survey wave, which the caller brings. The starting wealth tables
  only say whether there was any: ``has_pension_income`` ``no`` is 0, and
  ``yes`` without dollars or any other word is null. Only adults whose
  ``present`` is ``yes`` have one.
* **Age, sex, weights and draws**, which those tables lack. A draw is
  uniform, keyed by the unit's id and the amount's name, and fixed for
  the projection.

The caller counts the units it leaves out, for a weight of 0 or an
unknown ``present``.

A key is text or a finite number, and 1 and 1.0 are the same key. Anything
else is refused in both tables. Blank text names nobody, and yes or no would
match the numbers 1 and 0, so such a unit could get another one's amount.

What the rule can't do. The rule carries today's age profile forward. For
younger people's pensions that can be too high or too low. It can end a
pension again, and a withdrawal can exceed its account. No rule says yet
which rank a household has after a marriage, a divorce or a death, so it
has no amount from its first change on.
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from numbers import Integral, Real

import numpy as np
import pandas as pd

__all__ = [
    "AMOUNT_STATES",
    "GONE",
    "TOTAL_STATES",
    "AgedAmounts",
    "RankAgeingError",
    "RankedAmount",
    "StartRanks",
    "age_amounts",
    "fit_ranks",
]

#: An amount's states. The first that applies holds.
AMOUNT_STATES = (
    "not_at_start",
    "changed",
    "unknown_at_start",
    "no_group",
    "group_thin",
    "aged",
)
#: A total's states: every part is aged, or one isn't.
TOTAL_STATES = ("aged", "part_missing")
#: The count of an amount's units at the start without a later row.
GONE = "gone"
#: A rank this close to a share of the weight equals it.
_TIE = 1e-12


class RankAgeingError(ValueError):
    """An input that is refused. ``code`` names the reason.

    From :func:`fit_ranks`: ``NAMES_INVALID``, ``MIN_KNOWN_INVALID``,
    ``INDEX_INVALID``, ``COLUMN_MISSING``, ``KEY_INVALID``,
    ``WEIGHT_INVALID``, ``AMOUNT_INVALID`` and ``DRAW_INVALID``. From
    :func:`age_amounts`: ``YEAR_TOO_EARLY``, ``INDEX_INVALID``,
    ``COLUMN_MISSING``, ``KEY_INVALID``, ``WEIGHT_INVALID`` and
    ``CHANGED_INVALID``.
    """

    def __init__(self, code: str, detail: str) -> None:
        self.code = code
        super().__init__(f"{code}: {detail}")


@dataclass(frozen=True)
class RankedAmount:
    """An amount to rank: its column, and what ages it."""

    name: str
    #: The column of the uniform draws that put its zeros in order.
    draw: str
    #: The year of its dollars.
    dollar_year: int
    #: The level of its index in each year.
    index: Mapping[int, float]


@dataclass(frozen=True, eq=False)
class StartRanks:
    """The start year's ranks and cross-sections, from :func:`fit_ranks`."""

    key: tuple[str, ...]
    amounts: tuple[RankedAmount, ...]
    totals: Mapping[str, Mapping[str, int]]
    min_known: int
    #: Key, ``amount``, ``group``, ``weight``, ``known`` and ``rank``: a row
    #: for each unit and amount. ``known`` is false for a null amount.
    ranks: pd.DataFrame
    #: ``amount``, ``group``, ``value``, ``weight`` and
    #: ``share_at_or_below``: a row for each different value.
    cross_section: pd.DataFrame


@dataclass(frozen=True, eq=False)
class AgedAmounts:
    """A later year's amounts, from :func:`age_amounts`."""

    #: Key, ``year``, ``group`` and ``weight``, then each amount and total
    #: in the year's dollars, and its state in ``NAME_state``.
    amounts: pd.DataFrame
    #: ``year``, ``amount``, ``state``, ``units`` and ``weight``: a row for
    #: each amount or total and each state it can have.
    counts: pd.DataFrame


def fit_ranks(
    start: pd.DataFrame,
    *,
    key: str | Sequence[str],
    amounts: tuple[RankedAmount, ...],
    totals: Mapping[str, Mapping[str, int]],
    min_known: int,
) -> StartRanks:
    """Rank each known amount within its unit's group.

    ``start`` has a row for each unit: the ``key`` columns, ``group``,
    ``weight``, the amounts and their draws. A null amount is unknown, and
    0 is none. ``totals`` are sums of aged amounts, never ranked: each maps
    its parts to 1 or -1. A group is used for an amount if at least
    ``min_known`` of its units have a known one.
    """
    key = (key,) if isinstance(key, str) else tuple(key)
    amounts = tuple(amounts)
    _check_names(key, amounts, totals)
    if not (_is_real(min_known, Integral) and min_known >= 1):
        raise RankAgeingError(
            "MIN_KNOWN_INVALID", "min_known isn't a whole number above 0"
        )
    amounts = tuple(_with_checked_index(amount) for amount in amounts)
    columns = [name for a in amounts for name in (a.name, a.draw)]
    start = _checked_units(start, key, columns, "start")
    group, weight = _groups(start), start["weight"].to_numpy()

    ranks, cells = [], []
    for amount in amounts:
        value = _numbers(start[amount.name], "AMOUNT_INVALID")
        if np.isinf(value).any():
            raise RankAgeingError("AMOUNT_INVALID", f"{amount.name}: infinite")
        known, zero = ~np.isnan(value), value == 0
        draw = np.zeros(len(value))
        draw[zero] = _numbers(start[amount.draw][zero], "DRAW_INVALID")
        if not ((draw >= 0) & (draw < 1)).all():
            raise RankAgeingError(
                "DRAW_INVALID", f"{amount.draw}: a zero's draw isn't in [0, 1)"
            )
        rank = np.full(len(value), np.nan)
        for name, at in _rows_by_group(group, known):
            rank[at], cell = _rank_group(value[at], draw[at], weight[at])
            cells += [(amount.name, name, *row) for row in cell]
        table = start[[*key]].copy()
        table["amount"] = amount.name
        table["group"] = start["group"]
        table["weight"] = weight
        table["known"] = known
        table["rank"] = rank
        ranks.append(table)
    return StartRanks(
        key=key,
        amounts=amounts,
        totals={name: dict(parts) for name, parts in totals.items()},
        min_known=min_known,
        ranks=pd.concat(ranks, ignore_index=True),
        cross_section=pd.DataFrame(
            cells,
            columns=[
                "amount",
                "group",
                "value",
                "weight",
                "share_at_or_below",
            ],
        ),
    )


def age_amounts(
    ranks: StartRanks, later: pd.DataFrame, year: int
) -> AgedAmounts:
    """Give each unit of ``year`` the amounts that its ranks have by then.

    ``later`` has a row for each unit in ``year``: the key columns,
    ``group``, ``weight``, and ``changed``, true from the year in which a
    marriage, a divorce or a death changed the household. For an adult's
    own amounts ``changed`` is false. An id that is text in one year and a
    number in the other would match no unit, so it is refused.
    """
    factors = {amount.name: _factor(amount, year) for amount in ranks.amounts}
    key = [*ranks.key]
    later = _checked_units(later, ranks.key, ["changed"], "later")
    for name in key:
        old, new = _kind(ranks.ranks[name]), _kind(later[name])
        if old and new and old != new:
            raise RankAgeingError(
                "KEY_INVALID", f"{name} is {old} at the start and {new} later"
            )
    changed = later["changed"].to_numpy(dtype=object)
    if not all(isinstance(flag, bool | np.bool_) for flag in changed):
        raise RankAgeingError("CHANGED_INVALID", "changed isn't a Boolean")
    changed = changed.astype(bool)
    now, weight = _groups(later), later["weight"].to_numpy()

    aged = later[key].copy()
    aged["year"] = year
    aged["group"] = later["group"]
    aged["weight"] = weight
    counts = []
    for name, factor in factors.items():
        rows = ranks.ranks[ranks.ranks["amount"] == name]
        position = pd.MultiIndex.from_frame(rows[key]).get_indexer(
            pd.MultiIndex.from_frame(later[key])
        )
        # A unit that wasn't there at the start has the position -1, which
        # picks the value appended here.
        known = np.append(rows["known"], False)[position]
        rank = np.append(rows["rank"], np.nan)[position]
        then = np.append(_groups(rows), None)[position]

        units = rows.loc[rows["known"], "group"].value_counts()
        used = units.index[units >= ranks.min_known]
        no_group = pd.isna(then) | pd.isna(now)
        thin = ~(pd.Series(then).isin(used) & pd.Series(now).isin(used))
        state = np.select(
            [position < 0, changed, ~known, no_group, thin],
            AMOUNT_STATES[:-1],
            AMOUNT_STATES[-1],
        )

        value = np.full(len(later), np.nan)
        cells = ranks.cross_section[ranks.cross_section["amount"] == name]
        cells = dict(list(cells.groupby("group")))
        for group, at in _rows_by_group(now, state == "aged"):
            cell = cells[group]
            # The first share that isn't below the rank.
            reached = np.searchsorted(
                cell["share_at_or_below"], rank[at] - _TIE
            )
            value[at] = cell["value"].to_numpy()[reached] * factor
        aged[name], aged[f"{name}_state"] = value, state

        counts += _count(name, state, AMOUNT_STATES, weight)
        gone = ~np.isin(np.arange(len(rows)), position)
        counts += _count(
            name, np.where(gone, GONE, ""), (GONE,), rows["weight"].to_numpy()
        )
    for name, parts in ranks.totals.items():
        whole = np.all([aged[f"{p}_state"] == "aged" for p in parts], axis=0)
        state = np.where(whole, *TOTAL_STATES)
        # A part without an amount is NaN, and makes the sum NaN.
        aged[name] = sum(sign * aged[part] for part, sign in parts.items())
        aged[f"{name}_state"] = state
        counts += _count(name, state, TOTAL_STATES, weight)
    table = pd.DataFrame(
        counts, columns=["amount", "state", "units", "weight"]
    )
    table.insert(0, "year", year)
    return AgedAmounts(amounts=aged, counts=table)


def _rank_group(
    value: np.ndarray, draw: np.ndarray, weight: np.ndarray
) -> tuple[np.ndarray, list[tuple[float, float, float]]]:
    """Rank one group's units, and list its values, weights and shares."""
    draws = draw[value == 0]
    if len(np.unique(draws)) < len(draws):
        raise RankAgeingError(
            "DRAW_INVALID", "two zeros of a group have the same draw"
        )
    order = np.lexsort((draw, value))
    total = math.fsum(weight)
    rank, cell = np.empty(len(value)), []
    below: list[float] = []
    for equal in np.split(order, np.flatnonzero(np.diff(value[order])) + 1):
        # Each zero has a step of its own. Other equal amounts share one.
        steps = equal[:, None] if value[equal[0]] == 0 else equal[None, :]
        for step in steps:
            here = weight[step].tolist()
            middle = math.fsum([*below, *(w / 2 for w in here)]) / total
            if middle <= math.fsum(below) / total + _TIE:
                raise RankAgeingError(
                    "WEIGHT_INVALID", "a weight is lost in its group's sum"
                )
            rank[step] = middle
            below = _exact_sum([*below, *here])
        share = math.fsum(below) / total
        cell.append((value[equal[0]] + 0.0, math.fsum(weight[equal]), share))
    return rank, cell


def _exact_sum(terms: list[float]) -> list[float]:
    """A few floats that add up to the terms exactly.

    With them, a running ``math.fsum`` needn't go over every weight again,
    and is still the one that all the weights would give.
    """
    parts: list[float] = []
    while rest := math.fsum([*terms, *(-part for part in parts)]):
        parts.append(rest)
    return parts


def _count(
    name: str, state: np.ndarray, states: Sequence[str], weight: np.ndarray
) -> list[tuple[str, str, int, float]]:
    """Count one amount's units in each state, by number and weight."""
    return [
        (name, one, int((state == one).sum()), math.fsum(weight[state == one]))
        for one in states
    ]


def _rows_by_group(
    group: np.ndarray, used: np.ndarray
) -> Iterator[tuple[str, np.ndarray]]:
    """Yield each group and the positions of its used rows."""
    at = np.flatnonzero(used)
    for name, rows in pd.Series(at).groupby(group[at]):
        yield name, rows.to_numpy()


def _groups(frame: pd.DataFrame) -> np.ndarray:
    """The groups as objects, ``None`` where one is null."""
    group = frame["group"].to_numpy(dtype=object, copy=True)
    group[frame["group"].isna().to_numpy()] = None
    return group


def _is_real(value: object, kind: type = Real) -> bool:
    return isinstance(value, kind) and not isinstance(value, bool)


def _is_key(one: object) -> bool:
    """Whether this is text that isn't blank or a finite number."""
    if isinstance(one, str):
        return bool(one.strip())
    return _is_real(one) and abs(one) < math.inf


def _numbers(column: pd.Series, code: str) -> np.ndarray:
    """The column as floats, ``NaN`` where it is null."""
    held = column.notna().to_numpy()
    values = column[held].tolist()
    if not all(_is_real(value) for value in values):
        raise RankAgeingError(code, f"{column.name}: a value is no number")
    numbers = np.full(len(column), np.nan)
    numbers[held] = values
    return numbers


def _kind(keys: pd.Series) -> str:
    """What a checked column of ids holds, empty if it has no row."""
    if keys.empty:
        return ""
    return "text" if isinstance(keys.iloc[0], str) else "a number"


def _checked_units(
    frame: pd.DataFrame, key: tuple[str, ...], columns: list[str], where: str
) -> pd.DataFrame:
    """The table with new row labels, its keys and weights checked."""
    for name in [*key, "group", "weight", *columns]:
        if list(frame.columns).count(name) != 1:
            raise RankAgeingError(
                "COLUMN_MISSING", f"{where} doesn't have one column {name}"
            )
    frame = frame.reset_index(drop=True)
    keys = frame[[*key]]
    if keys.isna().any(axis=None):
        raise RankAgeingError("KEY_INVALID", f"{where}: a key is missing")
    for name in key:
        if not all(map(_is_key, keys[name])):
            raise RankAgeingError(
                "KEY_INVALID",
                f"{where}: {name} holds something but text and finite "
                "numbers, or blank text",
            )
        if len({isinstance(one, str) for one in keys[name]}) > 1:
            raise RankAgeingError(
                "KEY_INVALID", f"{where}: {name} mixes text and numbers"
            )
    if keys.duplicated().any():
        raise RankAgeingError("KEY_INVALID", f"{where}: a key is repeated")
    weight = _numbers(frame["weight"], "WEIGHT_INVALID")
    if not ((weight > 0) & (weight < np.inf)).all():
        raise RankAgeingError(
            "WEIGHT_INVALID", f"{where}: a weight isn't finite and above 0"
        )
    frame["weight"] = weight
    return frame


def _check_names(
    key: tuple[str, ...],
    amounts: tuple[RankedAmount, ...],
    totals: Mapping[str, Mapping[str, int]],
) -> None:
    ranked = [amount.name for amount in amounts]
    names = [*ranked, *totals]
    results = [*names, *(f"{name}_state" for name in names)]
    for columns in (
        [*key, "amount", "group", "weight", "known", "rank"],
        [*key, "year", "group", "weight", *results],
    ):
        if len(set(columns)) < len(columns):
            raise RankAgeingError(
                "NAMES_INVALID", "two columns of a result have one name"
            )
    if not key or not ranked:
        raise RankAgeingError("NAMES_INVALID", "no key or no amount is named")
    for name, parts in totals.items():
        if not parts or not all(
            part in ranked and sign in (1, -1) for part, sign in parts.items()
        ):
            raise RankAgeingError(
                "NAMES_INVALID",
                f"{name} isn't a sum of ranked amounts with signs 1 or -1",
            )


def _with_checked_index(amount: RankedAmount) -> RankedAmount:
    """The amount with a copy of its index, the levels as Python floats."""
    index = dict(amount.index) if isinstance(amount.index, Mapping) else {}
    if amount.dollar_year not in index or not all(
        _is_real(level) and 0 < level < math.inf for level in index.values()
    ):
        raise RankAgeingError(
            "INDEX_INVALID",
            f"{amount.name}: the index lacks the year of its dollars, or a "
            "level isn't finite and above 0",
        )
    levels = {year: float(level) for year, level in index.items()}
    return replace(amount, index=levels)


def _factor(amount: RankedAmount, year: int) -> float:
    """The growth of the amount's index from the year of its dollars."""
    if year < amount.dollar_year:
        raise RankAgeingError(
            "YEAR_TOO_EARLY",
            f"{amount.name} is in dollars of {amount.dollar_year}, "
            f"after {year}",
        )
    if year not in amount.index:
        raise RankAgeingError(
            "INDEX_INVALID", f"{amount.name}: the index lacks {year}"
        )
    return amount.index[year] / amount.index[amount.dollar_year]
