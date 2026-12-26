"""Count a run's people on a census day and over a survey year.

``docs/design/open_population.md`` §§3.1, 5.2 and 5.3 compare the projected
population with a census by sex and age, and with a survey's foreign-born by
period of entry. A run holds the people of each 31 December, a census counts
on one day and a survey asks all year. ``DateRule`` declares the bridge: a
year's events and birthdays spread evenly and independently over the year.
With ``f`` the share of the year gone at the end of a day, a weight counts by

==============================  ==========  =============
During the year, the person     On a day    Over the year
==============================  ==========  =============
stays                           1           1
dies or departs                 1 - f       1/2
is born or arrives              f           1/2
arrives, then dies or departs   2f(1 - f)   1/3
==============================  ==========  =============

The last column averages the middle one. On the day, 1 - f of that weight has
the age of the December before, and f is a year older. Newborns are 0. After
the run's start nobody else is 0 in December: a year before, that person would
have been −1.

``census_cells`` and ``entry_cells`` lay out the references without a run.
``population_on`` and ``foreign_born_during`` count one gate run in the same
cells. No input has a default, because no convention here is frozen yet
(``docs/design/open_population_op0_1.md``, "Population record").
"""

from __future__ import annotations

from calendar import isleap
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from numbers import Integral, Real
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from populace_dynamics.engine.accounting import (
    ADDITION_KINDS,
    PopulationEventKind,
)
from populace_dynamics.open_population.acs_reader import (
    AcsYear,
    weighted_total_with_variance,
)
from populace_dynamics.open_population.conventions import (
    FOREIGN_BORN_COLUMN,
    ControlUniverse,
    ConventionSource,
)
from populace_dynamics.open_population.errors import (
    OpenPopulationError,
    UniverseBridgeUnresolved,
)

if TYPE_CHECKING:
    from populace_dynamics.open_population.events import FlowEvent
    from populace_dynamics.open_population.harness import OpenPopulationResult

#: The month and day of every slice the engine writes.
SLICE_DAY = (12, 31)
SEXES = ("female", "male")
#: Where a person lives; a missing value counts as ``unknown``.
STRATA = ("household", "institutional", "noninstitutional", "unknown")
#: The run itself, the start's or donors' other weights, another random draw.
VALUE_SOURCES = ("run", "design", "seed")

Refusal = type[OpenPopulationError]
#: First and last entry year; the first period starts with ``None``.
Periods = Iterable[tuple[int | None, int]]

_NATIVITIES = ("native", "foreign_born")
_UNITS = {"persons": 1, "thousands": 1000}


class SliceDayUnsupported(OpenPopulationError):
    """Refuse a rule for slices on any day but 31 December."""

    code = "SLICE_DAY_UNSUPPORTED"


class NotAGateRun(OpenPopulationError):
    """Refuse a run that did not come through the gate's own facade."""

    code = "NOT_A_GATE_RUN"


class DateOutsideRun(OpenPopulationError):
    """Refuse a day or year without the Decembers it needs."""

    code = "DATE_OUTSIDE_RUN"


class EntrantRecordMissing(OpenPopulationError):
    """Refuse a short stay that the entrants' records do not describe."""

    code = "ENTRANT_RECORD_MISSING"


class InvalidReference(OpenPopulationError):
    """Refuse a reference, or groups of ages or years, that cannot be read."""

    code = "INVALID_REFERENCE"


class InvalidRunRows(OpenPopulationError):
    """Refuse a run's rows, or a repeat's label, that cannot be counted."""

    code = "INVALID_RUN_ROWS"


@dataclass(frozen=True, slots=True)
class DateRule:
    """Declare the slices' day and the even spread of events and birthdays."""

    slice_day: tuple[int, int]
    source: ConventionSource

    def __post_init__(self) -> None:
        if (
            type(self.slice_day) is not tuple
            or not all(map(_is_integer, self.slice_day))
            or self.slice_day != SLICE_DAY
        ):
            raise SliceDayUnsupported(
                f"the rule reads slices of {SLICE_DAY}, not {self.slice_day!r}"
            )
        if type(self.source) is not ConventionSource:
            raise TypeError("a date rule needs a ConventionSource")


@dataclass(frozen=True, eq=False)
class RunCells:
    """Hold one repeat's cells, their strata and bounds, and the rule.

    ``values`` has ``cell``, ``source``, ``repeat`` and ``value``, in persons.
    ``detail`` splits each cell by stratum. Its ``least`` counts only those
    who stay all year and its ``most`` everybody there at any time.
    """

    values: pd.DataFrame
    detail: pd.DataFrame
    rule: DateRule


# --- Reading columns -------------------------------------------------------


def _is_number(value: object) -> bool:
    """Tell a real number from ``True``, which equals 1, and a duration.

    ``np.timedelta64`` counts as a whole number to NumPy, but isn't one.
    """
    return isinstance(value, Real) and not isinstance(
        value, (bool, np.bool_, np.timedelta64)
    )


def _is_integer(value: object) -> bool:
    return isinstance(value, Integral) and _is_number(value)


def _check_columns(
    frame: object,
    needed: Sequence[str],
    where: str,
    refusal: Refusal,
    *,
    optional: Sequence[str] = (),
) -> None:
    """Require each needed column once, and an optional one at most once."""
    if not isinstance(frame, pd.DataFrame):
        raise refusal(f"{where} are not a table")
    lacking = [name for name in needed if name not in frame.columns]
    if lacking:
        raise refusal(f"{where} lack the columns {lacking}")
    repeated = set(frame.columns[frame.columns.duplicated()])
    twice = [name for name in (*needed, *optional) if name in repeated]
    if twice:
        raise refusal(f"{where} hold twice the columns {twice}")


def _person_ids(values: pd.Series, where: str) -> np.ndarray:
    """Read whole numbers; refuse floats, booleans, durations and dates."""
    if values.isna().any() or (
        values.dtype.kind not in "iu" and not all(map(_is_integer, values))
    ):
        raise InvalidRunRows(
            f"{where} hold a person_id that is not a whole number"
        )
    try:
        return np.array(values.tolist(), dtype=np.int64)
    except OverflowError as error:
        raise InvalidRunRows(
            f"{where} hold a person_id outside the gate's range"
        ) from error


def _numbers(values: pd.Series, what: str, refusal: Refusal) -> np.ndarray:
    """Read finite numbers of 0 or more; refuse gaps and other types."""
    if values.isna().any():
        raise refusal(f"{what} is missing")
    if values.dtype.kind not in "iuf" and not all(map(_is_number, values)):
        raise refusal(f"{what} is not a number")
    numbers = values.to_numpy(dtype=np.float64)
    if not np.isfinite(numbers).all() or (numbers < 0).any():
        raise refusal(f"{what} is negative or not finite")
    return numbers


def _whole(values: pd.Series, what: str, refusal: Refusal) -> np.ndarray:
    numbers = _numbers(values, what, refusal)
    if (numbers != np.floor(numbers)).any():
        raise refusal(f"{what} is not whole")
    return numbers


def _places(
    values: pd.Series, names: Sequence[str], what: str, refusal: Refusal
) -> np.ndarray:
    """Number each value by its place in ``names``; refuse any other."""
    places = np.full(len(values), -1)
    for place, name in enumerate(names):
        places[values.isin([name]).to_numpy(dtype=bool)] = place
    if (places < 0).any():
        raise refusal(f"{what} is not one of {tuple(names)}")
    return places


def _entry_years(values: pd.Series, refusal: Refusal) -> np.ndarray:
    """Read whole entry years, keeping an unknown one as NaN."""
    known = values.notna().to_numpy(dtype=bool)
    years = np.full(len(values), np.nan)
    years[known] = _whole(values[known], "an entry year", refusal)
    return years


def _foreign_born(values: pd.Series) -> np.ndarray:
    if values.isna().any():
        raise InvalidRunRows(f"{FOREIGN_BORN_COLUMN} is missing")
    if values.dtype.kind != "b" and not all(
        isinstance(value, (bool, np.bool_)) for value in values
    ):
        raise InvalidRunRows(f"{FOREIGN_BORN_COLUMN} is not a boolean")
    return values.to_numpy(dtype=bool)


def _strata(frame: pd.DataFrame) -> np.ndarray:
    unknown = STRATA.index("unknown")
    if "stratum" not in frame:
        return np.full(len(frame), unknown)
    values = frame["stratum"].astype(object)
    values = values.where(values.notna(), "unknown")
    return _places(values, STRATA, "a stratum", InvalidRunRows)


_READERS: Mapping[str, Callable[[pd.Series], np.ndarray]] = {
    "sex": lambda values: _places(values, SEXES, "a sex", InvalidRunRows),
    "age": lambda values: _whole(values, "an age", InvalidRunRows),
    FOREIGN_BORN_COLUMN: _foreign_born,
    "entry_year": lambda values: _entry_years(values, InvalidRunRows),
}


def _read(
    frame: pd.DataFrame, columns: Sequence[str], where: str
) -> pd.DataFrame:
    """Read weight, stratum and ``columns``, ordered by person."""
    _check_columns(
        frame,
        ("person_id", "weight", *columns),
        where,
        InvalidRunRows,
        optional=("stratum",),
    )
    index = pd.Index(_person_ids(frame["person_id"], where), name="person_id")
    if not index.is_unique:
        raise InvalidRunRows(f"{where} hold somebody twice")
    read = {
        "weight": _numbers(frame["weight"], "a weight", InvalidRunRows),
        "stratum": _strata(frame),
        **{name: _READERS[name](frame[name]) for name in columns},
    }
    return pd.DataFrame(read, index=index).sort_index()


# --- Who was there during a year -------------------------------------------


def _check_request(
    result: OpenPopulationResult, rule: DateRule, source: str, repeat: int
) -> None:
    if type(rule) is not DateRule:
        raise TypeError("supply a DateRule")
    if not isinstance(source, str) or source not in VALUE_SOURCES:
        raise InvalidRunRows(f"{source!r} is not one of {VALUE_SOURCES}")
    if not _is_integer(repeat) or repeat < 0:
        raise InvalidRunRows("a repeat is a whole number from 0")
    kind = getattr(result, "kind", None)
    if kind != "gate":
        raise NotAGateRun(f"this run's kind is {kind!r}")


def _december(result: OpenPopulationResult, year: int) -> pd.DataFrame:
    slices = result.projection.slices
    place = year - result.start_year
    if not 0 <= place < len(slices):
        raise DateOutsideRun(f"the run holds no 31 December {year}")
    return slices[place]


def _events(result: OpenPopulationResult, year: int) -> list[FlowEvent]:
    events = [event for event in result.events if event.year == year]
    if not all(_is_integer(event.person_id) for event in events):
        raise InvalidRunRows(
            f"an event of {year} has a person_id that is not a whole number"
        )
    return events


def _born(
    result: OpenPopulationResult, rows: pd.DataFrame, year: int
) -> np.ndarray:
    """Mark the newborns of ``year`` in its December, and check who is 0."""
    births = {
        event.person_id
        for event in _events(result, year)
        if event.kind is PopulationEventKind.BIRTH
    }
    born = rows.index.isin(births)
    if "age" in rows and not np.array_equal(rows["age"] == 0, born):
        raise InvalidRunRows(
            f"in December {year} only the year's newborns are 0"
        )
    return born


def _short_stays(
    result: OpenPopulationResult,
    year: int,
    entrants: Mapping[int, pd.DataFrame] | None,
    columns: Sequence[str],
) -> pd.DataFrame | None:
    """Describe those who came and left in ``year``, whom no slice holds."""
    entered, gone = {}, set()
    for event in _events(result, year):
        if event.kind in ADDITION_KINDS:
            entered[event.person_id] = float(event.weight)
        else:
            gone.add(event.person_id)
    stays = sorted(entered.keys() & gone)
    if not stays:
        return None
    cohort = entrants.get(year) if isinstance(entrants, Mapping) else None
    if cohort is None:
        raise EntrantRecordMissing(
            f"{len(stays)} people came and left in {year}, and entrants "
            "hold nobody for that year"
        )
    where = f"the entrants of {year}"
    _check_columns(cohort, ("person_id",), where, InvalidRunRows)
    rows = cohort.loc[np.isin(_person_ids(cohort["person_id"], where), stays)]
    if "entry_year" in columns:
        rows = rows.assign(entry_year=year)
    read = _read(rows, columns, where)
    if len(read) != len(stays):
        raise EntrantRecordMissing(
            f"entrants lack {len(stays) - len(read)} of the {len(stays)} "
            f"people who came and left in {year}"
        )
    if read["weight"].tolist() != [entered[person] for person in read.index]:
        raise EntrantRecordMissing(
            f"somebody who came and left in {year} has another weight in "
            "entrants"
        )
    return read


def _present(
    result: OpenPopulationResult,
    year: int,
    entrants: Mapping[int, pd.DataFrame] | None,
    columns: Sequence[str],
) -> pd.DataFrame:
    """List everybody there at any time in ``year``, once.

    ``came`` and ``left`` say what happened during the year. ``age`` is the
    age on the December before, and 0 for the newborn. The rule has no line
    for somebody who stays but moves to another stratum or skips an age.
    """
    before = _read(
        _december(result, year - 1), columns, f"the rows of {year - 1}"
    )
    after = _read(_december(result, year), columns, f"the rows of {year}")
    born = _born(result, after, year)
    if "age" in columns:
        after["age"] = after["age"].to_numpy() - ~born
    kept = before.index.isin(after.index)
    already = after.index.isin(before.index)
    if not before[kept].equals(after[already]):
        raise InvalidRunRows(
            f"the Decembers around {year} differ on somebody who stayed, in "
            f"one of {['weight', 'stratum', *columns]}"
        )
    parts = [
        before.assign(came=False, left=~kept),
        after[~already].assign(came=True, left=False),
    ]
    passing = _short_stays(result, year, entrants, columns)
    if passing is not None:
        parts.append(passing.assign(came=True, left=True))
    return pd.concat(parts).sort_index()


def _shares(
    people: pd.DataFrame, *, came: float, left: float, both: float
) -> np.ndarray:
    """Give everybody the line of the date rule that fits; staying is 1."""
    arrived = people["came"].to_numpy(dtype=bool)
    departed = people["left"].to_numpy(dtype=bool)
    return np.select(
        [arrived & departed, arrived, departed], [both, came, left], 1.0
    )


def _tally(
    names: Sequence[str],
    cell: np.ndarray,
    people: pd.DataFrame,
    weight: np.ndarray,
    counted: np.ndarray,
    *,
    rule: DateRule,
    source: str,
    repeat: int,
) -> RunCells:
    """Add up weights by cell and stratum, in the order of the rows."""
    lines = cell * len(STRATA) + people["stratum"].to_numpy()
    stayed = _shares(people, came=0, left=0, both=0)

    def total(amounts: np.ndarray) -> np.ndarray:
        return np.bincount(
            lines, weights=amounts, minlength=len(names) * len(STRATA)
        )

    detail = pd.DataFrame(
        {
            "cell": np.repeat(names, len(STRATA)),
            "stratum": np.tile(STRATA, len(names)),
            "value": total(weight * counted),
            "least": total(weight * stayed),
            "most": total(weight),
        }
    )
    values = pd.DataFrame(
        {
            "cell": list(names),
            "source": source,
            "repeat": int(repeat),
            "value": detail["value"]
            .to_numpy()
            .reshape(len(names), len(STRATA))
            .sum(axis=1),
        }
    )
    return RunCells(values=values, detail=detail, rule=rule)


# --- Cells -----------------------------------------------------------------


def _checked_top_age(top_age: object) -> int:
    if not _is_integer(top_age) or top_age < 0 or top_age % 5:
        raise InvalidReference("top_age is a multiple of 5, from 0")
    return int(top_age)


def _age_sex_names(top_age: int) -> list[str]:
    """Name five-year groups by sex, the last from ``top_age`` upwards."""
    groups = [f"{first}-{first + 4}" for first in range(0, top_age, 5)]
    return [
        f"population|{sex}|{group}"
        for sex in SEXES
        for group in (*groups, f"{top_age}+")
    ]


def _age_sex_cell(
    sex: np.ndarray, age: np.ndarray, top_age: int
) -> np.ndarray:
    """Place people in the order of ``_age_sex_names``."""
    group = (np.minimum(age, top_age) // 5).astype(np.int64)
    return sex * (top_age // 5 + 1) + group


def _checked_periods(
    periods: Periods, year: int
) -> tuple[tuple[int | None, int], ...]:
    """Require periods that join without a gap and end in ``year``.

    Look at the type first: a missing year has no truth value to compare.
    """
    try:
        pairs = tuple((first, last) for first, last in periods)
    except (TypeError, ValueError) as error:
        raise InvalidReference(
            "a period is a pair of first and last entry year"
        ) from error
    start, checked = None, []
    for first, last in pairs:
        if (
            not (first is None or _is_integer(first))
            or not _is_integer(last)
            or first != start
            or (first is not None and last < first)
        ):
            raise InvalidReference(
                "periods start with None and follow each other without a gap"
            )
        start = int(last) + 1
        checked.append((None if first is None else int(first), int(last)))
    if start != year + 1:
        raise InvalidReference(f"the last period must end in {year}")
    return tuple(checked)


def _entry_names(periods: tuple[tuple[int | None, int], ...]) -> list[str]:
    return [
        *(
            f"foreign_born|{'to' if first is None else first}-{last}"
            for first, last in periods
        ),
        "foreign_born|unknown",
    ]


def _entry_cell(
    entry_year: np.ndarray,
    periods: tuple[tuple[int | None, int], ...],
    refusal: Refusal,
) -> np.ndarray:
    """Place immigrants by entry year; an unknown one has the last cell."""
    lasts = [last for _, last in periods]
    if (entry_year > lasts[-1]).any():
        raise refusal(f"an immigrant entered after {lasts[-1]}")
    return np.where(
        np.isnan(entry_year), len(lasts), np.searchsorted(lasts, entry_year)
    )


# --- The references --------------------------------------------------------


def _cells(
    names: Sequence[str],
    *,
    family: str,
    source_class: str,
    reference: Sequence[float],
    variance: Sequence[float] | float,
    reasons: Sequence[str | None],
) -> pd.DataFrame:
    """Lay out references; a cell with a reason is not eligible."""
    eligible = [reason is None for reason in reasons]
    for name, value, compared in zip(names, reference, eligible, strict=True):
        if compared and not value > 0:
            raise InvalidReference(f"{name} is eligible, and its reference 0")
    return pd.DataFrame(
        {
            "cell": list(names),
            "family": family,
            "source_class": source_class,
            "measure": [
                "log_ratio" if compared else "difference"
                for compared in eligible
            ],
            "reference": np.asarray(reference, dtype=np.float64),
            "reference_variance": variance,
            "eligible": eligible,
            "reason": pd.Series(reasons, dtype=object),
        }
    )


def census_cells(
    people: pd.DataFrame,
    *,
    unit: str,
    universe: ControlUniverse,
    top_age: int,
    set_aside: Mapping[str, str],
) -> pd.DataFrame:
    """Lay out a census by sex and five-year age group, in persons.

    ``people`` has ``sex``, ``age`` and ``people`` for every age from 0, the
    last "and over". ``top_age`` starts the open group. ``set_aside`` maps
    the cells that are not to be compared to the reasons.
    """
    if universe is not ControlUniverse.RESIDENT_ROSTER:
        raise UniverseBridgeUnresolved(
            f"no bridge leads from {universe!r} to the resident roster"
        )
    if type(unit) is not str or unit not in _UNITS:
        raise InvalidReference(f"{unit!r} is not one of {tuple(_UNITS)}")
    top_age = _checked_top_age(top_age)
    names = _age_sex_names(top_age)
    _check_columns(
        people, ("sex", "age", "people"), "people", InvalidReference
    )
    sex = _places(people["sex"], SEXES, "a sex", InvalidReference)
    age = _whole(people["age"], "an age", InvalidReference)
    count = _numbers(people["people"], "a number of people", InvalidReference)
    if not len(age):
        raise InvalidReference("people has no rows")
    order = np.lexsort((age, sex))
    for place, name in enumerate(SEXES):
        ages = age[order][sex[order] == place]
        if not np.array_equal(ages, np.arange(len(age) / 2)):
            raise InvalidReference(
                f"{name} needs each age from 0 to the same last age once"
            )
    if top_age > age.max():
        raise InvalidReference(f"top_age {top_age} is above the last age")
    if not isinstance(set_aside, Mapping):
        raise InvalidReference("set_aside maps cells to reasons")
    unknown = set(set_aside) - set(names)
    if unknown:
        raise InvalidReference(f"no such cell to set aside: {unknown}")
    if not all(
        type(reason) is str and reason.strip() for reason in set_aside.values()
    ):
        raise InvalidReference("a cell set aside needs a reason in words")
    reference = _UNITS[unit] * np.bincount(
        _age_sex_cell(sex, age, top_age)[order], weights=count[order]
    )
    return _cells(
        names,
        family="census_age_sex",
        source_class="census",
        reference=reference,
        variance=np.nan,
        reasons=[set_aside.get(name) for name in names],
    )


def entry_cells(
    acs: AcsYear, periods: Periods, *, min_records: int
) -> pd.DataFrame:
    """Lay out a survey year's foreign-born by period of entry, in persons.

    A period with fewer records than ``min_records`` keeps its value and
    variance but is set aside, as those without an entry year always are.
    """
    if type(acs) is not AcsYear:
        raise TypeError("supply an AcsYear")
    if not _is_integer(min_records) or min_records < 0:
        raise InvalidReference("min_records is a whole number from 0")
    periods = _checked_periods(periods, acs.year)
    names = _entry_names(periods)
    persons = acs.persons
    foreign_born = _places(
        persons["nativity"], _NATIVITIES, "a nativity", InvalidReference
    ) == _NATIVITIES.index("foreign_born")
    cell = np.full(len(persons), -1)
    cell[foreign_born] = _entry_cell(
        _entry_years(
            persons.loc[foreign_born, "entry_year"], InvalidReference
        ),
        periods,
        InvalidReference,
    )
    reference, variance, reasons = [], [], []
    for place, name in enumerate(names):
        records = cell == place
        value, spread = weighted_total_with_variance(acs, records)
        reference.append(value)
        variance.append(spread)
        if name == names[-1]:
            reasons.append("entry_year_unknown")
        elif records.sum() < min_records:
            reasons.append("too_few_records")
        else:
            reasons.append(None)
    return _cells(
        names,
        family="foreign_born_entry",
        source_class="survey",
        reference=reference,
        variance=variance,
        reasons=reasons,
    )


# --- The run ---------------------------------------------------------------


def population_on(
    result: OpenPopulationResult,
    day: date,
    *,
    top_age: int,
    rule: DateRule,
    entrants: Mapping[int, pd.DataFrame] | None,
    source: str,
    repeat: int,
) -> RunCells:
    """Count a run's people by sex and age at the end of ``day``.

    ``entrants`` maps a year to the people scheduled to enter in it, as
    ``run_gate`` took them (``None`` if nobody was), and describes those who
    came and left within one year. On 31 December the slice itself is the
    answer, once the year's births agree with who is 0 in it.
    """
    _check_request(result, rule, source, repeat)
    if type(day) is not date:
        raise TypeError("day must be a datetime.date")
    top_age = _checked_top_age(top_age)
    names = _age_sex_names(top_age)
    columns = ("sex", "age")
    if (day.month, day.day) == rule.slice_day:
        people = _read(
            _december(result, day.year), columns, f"the rows of {day.year}"
        ).assign(came=False, left=False)
        if day.year > result.start_year:
            _born(result, people, day.year)
        cell = _age_sex_cell(
            people["sex"].to_numpy(), people["age"].to_numpy(), top_age
        )
        weight = people["weight"].to_numpy()
        counted = np.ones(len(people))
    else:
        gone = day.timetuple().tm_yday / (366 if isleap(day.year) else 365)
        people = _present(result, day.year, entrants, columns)
        counted = _shares(
            people, came=gone, left=1 - gone, both=2 * gone * (1 - gone)
        )
        sex, age = people["sex"].to_numpy(), people["age"].to_numpy()
        # Everybody counts twice: before this year's birthday, and after it.
        # A newborn is in the first group both times.
        cell = np.concatenate(
            [
                _age_sex_cell(sex, age, top_age),
                _age_sex_cell(sex, age + 1, top_age),
            ]
        )
        weight = np.concatenate(
            [share * people["weight"].to_numpy() for share in (1 - gone, gone)]
        )
        counted = np.tile(counted, 2)
        people = pd.concat([people, people])
    return _tally(
        names,
        cell,
        people,
        weight,
        counted,
        rule=rule,
        source=source,
        repeat=repeat,
    )


def foreign_born_during(
    result: OpenPopulationResult,
    year: int,
    *,
    periods: Periods,
    rule: DateRule,
    entrants: Mapping[int, pd.DataFrame] | None,
    source: str,
    repeat: int,
) -> RunCells:
    """Average a run's foreign-born over ``year``, by period of entry.

    ``foreign_born`` alone decides who is one, because newborns and natives
    can have an entry year. ``entrants`` is what ``population_on`` takes.
    """
    _check_request(result, rule, source, repeat)
    if not _is_integer(year):
        raise TypeError("year must be a whole number")
    year = int(year)
    periods = _checked_periods(periods, year)
    people = _present(
        result, year, entrants, (FOREIGN_BORN_COLUMN, "entry_year")
    )
    people = people[people[FOREIGN_BORN_COLUMN]]
    return _tally(
        _entry_names(periods),
        _entry_cell(people["entry_year"].to_numpy(), periods, InvalidRunRows),
        people,
        people["weight"].to_numpy(),
        _shares(people, came=1 / 2, left=1 / 2, both=1 / 3),
        rule=rule,
        source=source,
        repeat=repeat,
    )
