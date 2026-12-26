"""Turn a gate run's births into births per woman and the share of boys.

Implement ``docs/design/open_population.md`` §§5.1 and 5.3 and the birth
record of ``open_population_op0_1.md`` beside it.

Published birth rates go by the mother's age at the birth. A slice holds the
age a on 31 December, because ``advance_age`` (``engine/steps.py``) runs
before the births step. Until her birthday that year the woman was a − 1.
``AgeAtBirthRule`` says which share of her births and of her woman-year goes
to that age. One half follows if birthdays and births spread evenly.

Every sum is in weights, and a rate is a group's births over its woman-years.
The model draws births once a year for the women then present (design §2.2),
so each woman in the year's slice is one woman-year, arrivals too. Those who
died or left are none. The year's newborns are 0 in that slice. Anybody else
of 0 there would have been −1 a year before, so such a slice is refused.

Official rates count births from age 45 on at 45 to 49 and those under 15
apart (``scripts/fetch_nchs_asfr.py``). The rule says where births at the two
ends go. Women of those ages never enter a group. One half is close but not
exact for a group that takes in births from outside.

``birth_cells`` can be frozen before any run. ``births_in_run`` reads one
run against it. Nothing here scores a result, and no published value is
stored here.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import Enum
from types import MappingProxyType
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.open_population.conventions import (
    OUT_OF_DOMAIN_COLUMNS,
    ConventionSource,
    _amount,
)
from populace_dynamics.open_population.errors import OpenPopulationError

if TYPE_CHECKING:
    from populace_dynamics.open_population.events import FlowEvent
    from populace_dynamics.open_population.harness import OpenPopulationResult

#: The published age groups, by the mother's age at the birth.
AGE_GROUPS = ("15-19", "20-24", "25-29", "30-34", "35-39", "40-44", "45-49")
UNDER_15 = "under 15"
FROM_50 = "50 and over"
BOYS = "boys"
GIRLS = "girls"
#: What one birth per woman reads in each unit of a rate.
RATE_UNITS = {"per_woman": 1, "per_1000_women": 1000}
SHARE_OF_BIRTHS = "share_of_births"
BOYS_PER_1000_GIRLS = "boys_per_1000_girls"
#: A run, its start or donors under other weights, or another draw of chance.
RUN_SOURCES = ("run", "design", "seed")

_AGE_ROWS = (UNDER_15, *AGE_GROUPS, FROM_50)
#: The first age of every row after ``UNDER_15``.
_FIRST_AGES = (15, 20, 25, 30, 35, 40, 45, 50)
#: On 31 December, those of 0 and 1 were born that year or the year before.
_YOUNGEST_MOTHER = 2
_LINK = "parent_person_id"
#: What a column of durations or dates can hold, as pandas' own types too.
_TIMES = (np.timedelta64, np.datetime64, timedelta, date)
_OUT_OF_DOMAIN = OUT_OF_DOMAIN_COLUMNS["fertility"]
_RATE = "birth_rate"
_SHARE = "share_of_boys"


class NotAGateRun(OpenPopulationError):
    """Refuse a run that didn't come from the unaligned gate facade."""

    code = "BIRTH_GATE_NOT_A_GATE_RUN"


class YearOutsideRun(OpenPopulationError):
    """Refuse a cell whose year the run didn't project."""

    code = "BIRTH_GATE_YEAR_OUTSIDE_RUN"


class BirthNotTraceable(OpenPopulationError):
    """Refuse a birth without its child and one exact mother in the slice."""

    code = "BIRTH_GATE_BIRTH_NOT_TRACEABLE"


class InvalidRunRows(OpenPopulationError):
    """Refuse a slice whose rows or columns can't be read."""

    code = "BIRTH_GATE_INVALID_RUN_ROWS"


class RateUndefined(OpenPopulationError):
    """Refuse an eligible cell with nothing to divide by."""

    code = "BIRTH_GATE_RATE_UNDEFINED"


class InvalidBirthReference(OpenPopulationError):
    """Refuse a malformed table of published values."""

    code = "BIRTH_GATE_INVALID_REFERENCE"


class SexRatioAlreadyUsed(OpenPopulationError):
    """Refuse to test the share of boys in a year that set the sex ratio."""

    code = "BIRTH_GATE_SEX_RATIO_ALREADY_USED"


class InvalidBirthCall(OpenPopulationError):
    """Refuse an unknown or out-of-range setting."""

    code = "BIRTH_GATE_INVALID_CALL"


class OutsideAges(Enum):
    """Say where births outside ages 15 to 49 go."""

    SET_ASIDE = "set_aside"
    NEAREST_GROUP = "nearest_group"


@dataclass(frozen=True, slots=True)
class AgeAtBirthRule:
    """Bridge the age on 31 December to the age at the birth.

    ``year_younger`` is the share of a woman's births and of her woman-year
    that goes to the age before. The rest goes to her age on 31 December.
    ``under_15`` and ``from_50`` place births at those ages. They never move
    a woman-year.
    """

    year_younger: float
    under_15: OutsideAges
    from_50: OutsideAges
    source: ConventionSource

    def __post_init__(self) -> None:
        try:
            share = _number(self.year_younger, "year_younger")
        except (ValueError, OverflowError) as error:
            raise InvalidBirthCall(str(error)) from error
        if not 0 <= share <= 1:
            raise InvalidBirthCall("year_younger must lie in [0, 1]")
        if type(self.under_15) is not OutsideAges:
            raise InvalidBirthCall("under_15 must be OutsideAges")
        if type(self.from_50) is not OutsideAges:
            raise InvalidBirthCall("from_50 must be OutsideAges")
        if type(self.source) is not ConventionSource:
            raise InvalidBirthCall("the rule needs a ConventionSource")
        object.__setattr__(self, "year_younger", share)


@dataclass(frozen=True, eq=False, init=False)
class BirthCells:
    """Hold the cells to score and the unit of each cell's reference.

    Both stay as they were checked. ``cells`` is a new copy each time, and
    ``units`` can only be read.
    """

    units: Mapping[str, str]
    _cells: pd.DataFrame = field(repr=False)

    def __init__(self, cells: pd.DataFrame, units: Mapping[str, str]) -> None:
        object.__setattr__(self, "units", MappingProxyType(dict(units)))
        object.__setattr__(self, "_cells", cells.copy())

    @property
    def cells(self) -> pd.DataFrame:
        """Return a copy of the table of cells."""
        return self._cells.copy()

    def __reduce__(self) -> tuple[object, ...]:
        """Let another process have the cells: a read-only view can't go."""
        return type(self), (self._cells, dict(self.units))


@dataclass(frozen=True, eq=False)
class RunCells:
    """Hold one run's value for every cell, and the sums behind them.

    ``detail`` splits births and woman-years by the rule's ``year_younger``,
    before any birth moves to the nearest group.
    """

    values: pd.DataFrame
    detail: pd.DataFrame
    rule: AgeAtBirthRule


def _number(value: object, what: str) -> float:
    """Return a finite number as a float.

    ``np.timedelta64`` counts as a whole number to NumPy, but isn't one.
    """
    if isinstance(value, np.timedelta64):
        raise ValueError(f"{what} is a duration, not a number")
    return _amount(value, what)


def _is_id(value: object) -> bool:
    """Tell a whole number from ``True``, which equals 1, and a duration."""
    return isinstance(value, (int, np.integer)) and not isinstance(
        value, (bool, np.timedelta64)
    )


def _whole(value: object) -> int | None:
    """Return a whole number exactly, or None for anything else.

    A floating type holds every whole number only below a limit, 2**24 in
    float32 and 2**53 in float64. From there on it may have been rounded.
    """
    if isinstance(value, np.generic) and value.dtype.kind in "iu":
        return int(value)
    if isinstance(value, (float, np.floating)):
        limit = 2 ** (np.finfo(type(value)).nmant + 1)
        exact = value.is_integer() and abs(value) < limit
        return int(value) if exact else None
    return value if type(value) is int else None


def _twice(frame: pd.DataFrame, columns: Iterable[str]) -> list[str]:
    """List those of ``columns`` that the frame has more than once."""
    repeated = set(frame.columns[frame.columns.duplicated()])
    return [name for name in columns if name in repeated]


def _missing(value: object) -> bool:
    return pd.isna(value) is True


def birth_cells(
    published: pd.DataFrame, *, sex_ratio_years: Iterable[int]
) -> BirthCells:
    """List the cells with their references, before any run is read.

    ``published`` has the columns ``year``, ``group``, ``value``, ``unit`` and
    ``set_aside``, and eight rows a year: the seven groups and ``boys``. A
    value is missing until it's opened. ``set_aside`` is a reason, or missing
    in eligible cells. A rate keeps its unit. Boys per 1,000 girls become the
    share of boys among births.

    ``sex_ratio_years`` are the years behind the run's ``SexRatioPin``
    (``newborn.py``). Their share of boys tests nothing, so it must be set
    aside.
    """
    try:
        used = {_whole(year) for year in sex_ratio_years}
    except TypeError as error:
        raise InvalidBirthCall("sex_ratio_years must be years") from error
    if None in used:
        raise InvalidBirthCall("sex_ratio_years must be whole numbers")
    rows = _published_rows(published)
    table, units = [], {}
    for year in sorted({year for year, _ in rows}):
        for group in (*AGE_GROUPS, BOYS):
            value, unit, reason = rows[year, group]
            eligible = _missing(reason)
            if not eligible and not (type(reason) is str and reason.strip()):
                raise InvalidBirthReference(
                    f"{group} in {year} needs a reason in words, or none"
                )
            boys = group == BOYS
            if boys and eligible and year in used:
                raise SexRatioAlreadyUsed(
                    f"the sex ratio comes from {year}, so set its boys aside"
                )
            reference = _reference(value, unit, f"{group} in {year}", boys)
            if reference == 0 and eligible:
                raise InvalidBirthReference(
                    f"{group} in {year} is 0, which needs a rule of its own"
                )
            family = _SHARE if boys else _RATE
            name = f"{family}|{year}" if boys else f"{family}|{year}|{group}"
            units[name] = SHARE_OF_BIRTHS if boys else unit
            table.append(
                {
                    "cell": name,
                    "family": family,
                    "source_class": "administrative",
                    "measure": "log_ratio" if eligible else "difference",
                    "reference": reference,
                    "reference_variance": math.nan,
                    "eligible": eligible,
                    "reason": None if eligible else reason,
                }
            )
    if len(set(units.values()) & set(RATE_UNITS)) > 1:
        raise InvalidBirthReference("the rates come in two units")
    return BirthCells(cells=pd.DataFrame(table), units=units)


def _published_rows(
    published: object,
) -> dict[tuple[int, str], tuple[object, object, object]]:
    """Check the shape of the table before any value is read."""
    columns = ("year", "group", "value", "unit", "set_aside")
    if not isinstance(published, pd.DataFrame) or not set(columns) <= set(
        published.columns
    ):
        raise InvalidBirthReference(f"published values need {columns}")
    if twice := _twice(published, columns):
        raise InvalidBirthReference(f"published values have twice {twice}")
    expected = {*AGE_GROUPS, BOYS}
    rows, count = {}, 0
    for raw_year, group, value, unit, reason in zip(
        *(published[column].tolist() for column in columns), strict=True
    ):
        year = _whole(raw_year)
        if year is None:
            raise InvalidBirthReference(f"{raw_year!r} isn't a year")
        if type(group) is not str or group not in expected:
            raise InvalidBirthReference(f"{group!r} in {year} isn't a group")
        rows[year, group] = value, unit, reason
        count += 1
    if not count or not (
        count == len(rows) == len(expected) * len({year for year, _ in rows})
    ):
        raise InvalidBirthReference(
            "each year needs one row for each group and one for boys"
        )
    return rows


def _reference(value: object, unit: object, what: str, boys: bool) -> float:
    """Check one published value, and turn a sex ratio into a share."""
    known = (SHARE_OF_BIRTHS, BOYS_PER_1000_GIRLS) if boys else RATE_UNITS
    if type(unit) is not str or unit not in known:
        raise InvalidBirthReference(f"{what} has the unknown unit {unit!r}")
    if _missing(value):
        return math.nan
    try:
        amount = _number(value, what)
    except (ValueError, OverflowError) as error:
        raise InvalidBirthReference(str(error)) from error
    if not boys:
        if not 0 <= amount <= RATE_UNITS[unit]:
            raise InvalidBirthReference(
                f"{what} must lie between 0 and {RATE_UNITS[unit]} {unit}"
            )
        return amount
    if unit == BOYS_PER_1000_GIRLS and amount > 0:
        amount = amount / (1000 + amount)
    if not 0 < amount < 1:
        raise InvalidBirthReference(
            f"{what} must be a share strictly between 0 and 1"
        )
    return amount


def births_in_run(
    result: OpenPopulationResult,
    cells: BirthCells,
    *,
    rule: AgeAtBirthRule,
    source: str,
    repeat: int,
) -> RunCells:
    """Work out every cell's value in one unaligned gate run.

    ``source`` is ``run`` for the run itself, ``design`` for the start's or
    the donors' other weights and ``seed`` for another draw of chance. A
    ``design`` repeat keeps the run's draws. ``repeat`` counts from 0.
    """
    if type(cells) is not BirthCells:
        raise InvalidBirthCall("cells must come from birth_cells")
    if type(rule) is not AgeAtBirthRule:
        raise InvalidBirthCall("births need an AgeAtBirthRule")
    if type(source) is not str or source not in RUN_SOURCES:
        raise InvalidBirthCall(f"source must be one of {RUN_SOURCES}")
    number = _whole(repeat)
    if number is None or number < 0:
        raise InvalidBirthCall("repeat must be a whole number from 0")
    kind = getattr(result, "kind", None)
    if kind != "gate":
        raise NotAGateRun(f"births need an unaligned gate run, not {kind!r}")

    table = cells.cells
    names = table["cell"].tolist()
    years = sorted({int(name.split("|")[1]) for name in names})
    for year in years:
        if not result.start_year < year <= result.horizon:
            raise YearOutsideRun(
                f"{year} isn't in {result.start_year + 1} to {result.horizon}"
            )
    born: dict[int, list[FlowEvent]] = {year: [] for year in years}
    for event in result.events:
        if event.kind == PopulationEventKind.BIRTH and event.year in born:
            born[event.year].append(event)
    tallies = {
        year: _tally(
            result.projection.slices[year - result.start_year],
            born[year],
            rule.year_younger,
            year,
        )
        for year in years
    }

    values = []
    for name, eligible in zip(names, table["eligible"], strict=True):
        _, year, *group = name.split("|")
        births, base = _parts(tallies[int(year)], group, rule)
        if base > 0:
            scale = RATE_UNITS[cells.units[name]] if group else 1
            values.append(scale * births / base)
        elif eligible:
            raise RateUndefined(
                f"{name} has no {'woman-years' if group else 'births'}"
            )
        else:
            values.append(math.nan)
    return RunCells(
        values=pd.DataFrame(
            {
                "cell": names,
                "source": source,
                "repeat": number,
                "value": np.asarray(values, dtype=np.float64),
            }
        ),
        detail=pd.concat(
            [
                tally.reset_index().assign(year=year)[
                    ["year", "group", *tally.columns]
                ]
                for year, tally in tallies.items()
            ],
            ignore_index=True,
        ),
        rule=rule,
    )


def _parts(
    tally: pd.DataFrame, group: Sequence[str], rule: AgeAtBirthRule
) -> tuple[float, float]:
    """Return a cell's births, moved as the rule says, and its base."""
    births = tally["births"]
    if not group:
        return births[BOYS], births[BOYS] + births[GIRLS]
    (name,) = group
    total = births[name]
    if name == AGE_GROUPS[0] and rule.under_15 is OutsideAges.NEAREST_GROUP:
        total += births[UNDER_15]
    if name == AGE_GROUPS[-1] and rule.from_50 is OutsideAges.NEAREST_GROUP:
        total += births[FROM_50]
    return total, tally.loc[name, "woman_years"]


def _tally(
    frame: pd.DataFrame,
    events: Sequence[FlowEvent],
    younger: float,
    year: int,
) -> pd.DataFrame:
    """Sum one year's births and woman-years by age at the birth."""
    female, ages, weights, flagged = _people(frame, year)
    mothers, boys = _trace(frame, events, female, ages, weights, year)
    born = weights[mothers]
    births = _by_age(ages[mothers], born, younger)
    women = _by_age(ages[female], weights[female], younger)
    if flagged is None:
        out = [math.nan] * len(_AGE_ROWS)
    else:
        rows = female & flagged
        out = _by_age(ages[rows], weights[rows], younger)
    births += [math.fsum(born[boys]), math.fsum(born[~boys])]
    return pd.DataFrame(
        {
            "births": births,
            "woman_years": women + [math.nan] * 2,
            "woman_years_out_of_domain": out + [math.nan] * 2,
        },
        index=pd.Index([*_AGE_ROWS, BOYS, GIRLS], name="group"),
    )


def _by_age(
    ages: np.ndarray, weights: np.ndarray, younger: float
) -> list[float]:
    """Split weights between the rows of a − 1 and a on 31 December."""
    before = np.digitize(ages - 1, _FIRST_AGES)
    after = np.digitize(ages, _FIRST_AGES)
    return [
        younger * math.fsum(weights[before == row])
        + (1 - younger) * math.fsum(weights[after == row])
        for row in range(len(_AGE_ROWS))
    ]


def _people(
    frame: pd.DataFrame, year: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray | None]:
    """Read each row's sex, age, weight and flag, or refuse the slice."""
    needed = ("person_id", "sex", "age", "weight")
    lost = set(needed) - set(frame.columns)
    if lost:
        raise InvalidRunRows(f"the slice of {year} has no {sorted(lost)}")
    if twice := _twice(frame, (*needed, _LINK, _OUT_OF_DOMAIN)):
        raise InvalidRunRows(f"the slice of {year} has twice {twice}")
    people = frame["person_id"].tolist()
    if not all(map(_is_id, people)):
        raise InvalidRunRows(
            f"{year} has a person_id that isn't a whole number"
        )
    if len(set(people)) < len(people):
        raise InvalidRunRows(f"{year} has somebody twice")
    female = frame["sex"].isin(["female"]).to_numpy(dtype=bool)
    male = frame["sex"].isin(["male"]).to_numpy(dtype=bool)
    if not (female | male).all():
        raise InvalidRunRows(f"{year} has a sex other than female or male")
    ages = [_whole(age) for age in frame["age"].tolist()]
    if None in ages:
        raise InvalidRunRows(f"{year} has an age that's missing or not whole")
    if min(ages, default=0) < 0:
        raise InvalidRunRows(f"{year} has an age below 0")
    try:
        weights = [_number(w, "a weight") for w in frame["weight"].tolist()]
    except (ValueError, OverflowError) as error:
        raise InvalidRunRows(f"{year}: {error}") from error
    if min(weights, default=0) < 0:
        raise InvalidRunRows(f"{year} has a negative weight")
    flagged = None
    if _OUT_OF_DOMAIN in frame:
        flags = frame[_OUT_OF_DOMAIN]
        if not all(
            isinstance(flag, (bool, np.bool_)) for flag in flags.dropna()
        ):
            raise InvalidRunRows(
                f"{year} has a value of {_OUT_OF_DOMAIN} that isn't a flag"
            )
        flagged = flags.isin([True]).to_numpy(dtype=bool)
    return (
        female,
        np.asarray(ages, dtype=np.int64),
        np.asarray(weights, dtype=np.float64),
        flagged,
    )


def _newborns(
    rows: Mapping[int, int],
    events: Sequence[FlowEvent],
    ages: np.ndarray,
    year: int,
) -> list[int]:
    """Find each birth's child by position, and check who is 0.

    A child who died in its first year isn't in the slice, and is refused.
    """
    children = []
    for event in events:
        if not _is_id(event.person_id):
            raise InvalidRunRows(
                f"a birth of {year} has a person_id that isn't a whole number"
            )
        child = rows.get(event.person_id)
        if child is None:
            raise BirthNotTraceable(
                f"child {event.person_id} isn't in the slice of {year}"
            )
        children.append(child)
    born = np.isin(np.arange(len(ages)), children)
    if not np.array_equal(ages == 0, born):
        raise InvalidRunRows(
            f"in December {year} not all newborns are 0, or somebody else is"
        )
    return children


def _trace(
    frame: pd.DataFrame,
    events: Sequence[FlowEvent],
    female: np.ndarray,
    ages: np.ndarray,
    weights: np.ndarray,
    year: int,
) -> tuple[np.ndarray, np.ndarray]:
    """Find each birth's mother by position, and whether it's a boy."""
    rows = {person: i for i, person in enumerate(frame["person_id"].tolist())}
    children = _newborns(rows, events, ages, year)
    links = frame.get(_LINK)
    mothers, boys = [], []
    for event, child in zip(events, children, strict=True):
        link = None if links is None else links.iat[child]
        if isinstance(link, _TIMES) and not _missing(link):
            raise InvalidRunRows(
                f"{year} has a {_LINK} that's a duration or a date"
            )
        # A join can store links as floats.
        parent = _whole(link)
        if parent is None:
            raise BirthNotTraceable(
                f"child {event.person_id} has no exact {_LINK}"
            )
        mother = rows.get(parent)
        if mother is None or not female[mother]:
            raise BirthNotTraceable(
                f"{year} has no woman {parent}, mother of {event.person_id}"
            )
        if ages[mother] < _YOUNGEST_MOTHER:
            raise BirthNotTraceable(
                f"{parent}, mother of {event.person_id}, was born in the "
                "same year or the year before"
            )
        if weights[mother] != event.weight:
            raise BirthNotTraceable(
                f"the weight of {parent} isn't that of the birth of "
                f"{event.person_id}"
            )
        mothers.append(mother)
        boys.append(not female[child])
    return np.asarray(mothers, dtype=np.int64), np.asarray(boys, dtype=bool)
