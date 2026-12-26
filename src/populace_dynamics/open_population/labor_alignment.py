"""Align covered workers and their average pay beside the unaligned run.

Implement the labor part of ``docs/design/open_population.md`` §§3.1, 5.3,
5.4 and 7. One call projects the same people twice, once as the earnings law
draws them and once moved to given targets, and lists everybody moved. Whole
people move, at fixed weights, and one factor a year scales pay. Gates score
the unaligned run, and no other module of ``open_population/`` may import this
one.

Weights and targets for people may be whole numbers, fractions, floats or
decimals. Each becomes the fraction that it is, and people are added up and
chosen in fractions, so a float of 0.1 is a little more than a tenth. Lines,
margins and averages are floats.

A year's table holds a row a person. Pay is the year's covered pay, in that
year's dollars, before any taxable maximum. ``standing`` says what the law
knows:

``drawn``
    The law drew this year. The person works if ``uniform < chance``, and
    ``pay`` is what they earn if they work. It may be missing at chance 0.
    The forward law works the other way round: there a high uniform means
    work, so its table holds one minus the uniform. The law for ages 65 to 69
    (``older_earnings.py``) already goes by a low one.
``fixed``
    Known, not drawn. The person works if ``pay`` is above 0.
``unknown``
    Covered work is unknown. These people never count towards a target, and
    their results are missing, not 0.

The law draws in even years only. ``write_back`` puts aligned amounts where
the next draw reads them. Read aligned pay from ``YearResult.people``, never
from the frame: whether the frame holds the year's factor is the caller's
choice, and an odd year's factor never gets there.

Everything here is in the earnings law's own dollars, because the next draw
reads the frame. A run whose baseline has another average wage divides its
pay target by the year's rescaling factor, aligns, writes back, and only
then moves pay to the baseline's wages. Rescaled pay never comes back here.
The year's rescaling factor is the one of ``wage_path.on_baseline``: in an odd
year, the baseline's index of that year over the law's index of the year
before.
"""

from __future__ import annotations

import math
import operator
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from types import MappingProxyType
from typing import Any, NamedTuple

import numpy as np
import pandas as pd

from populace_dynamics.engine.earnings_domain import (
    EARNINGS_DOMAIN_COLUMN,
    earnings_domain_mask,
)
from populace_dynamics.engine.forward_earnings import REFRESH_STATE_COLUMN
from populace_dynamics.harness.m6_reporting import build_alignment_displacement
from populace_dynamics.open_population.conventions import ConventionSource
from populace_dynamics.open_population.errors import (
    ControlSourceUnavailable,
    OpenPopulationError,
)

__all__ = [
    "InvalidLaborInput",
    "LaborPair",
    "LaborRun",
    "LaborTargets",
    "OutsideEarningsLaw",
    "PayTarget",
    "PayTargetMissed",
    "PeopleTarget",
    "ReplayDiffers",
    "RosterChanged",
    "StateDisagrees",
    "TargetOutOfReach",
    "YearResult",
    "YearWithoutDraw",
    "align_year",
    "run_beside",
    "write_back",
]


class InvalidLaborInput(OpenPopulationError):
    """Refuse a malformed table, target, frame or argument."""

    code = "INVALID_LABOR_INPUT"


class TargetOutOfReach(OpenPopulationError):
    """Refuse a number of workers that moving people can't reach."""

    code = "TARGET_OUT_OF_REACH"


class PayTargetMissed(OpenPopulationError):
    """Refuse an average that no factor gives within its tolerance."""

    code = "PAY_TARGET_MISSED"


class YearWithoutDraw(OpenPopulationError):
    """Refuse to move people in an odd year, when the law draws nobody."""

    code = "YEAR_WITHOUT_DRAW"


class StateDisagrees(OpenPopulationError):
    """Refuse a frame that doesn't hold the people or pay of its table."""

    code = "STATE_DISAGREES"


class OutsideEarningsLaw(OpenPopulationError):
    """Refuse known covered work for people whom the law doesn't cover."""

    code = "OUTSIDE_EARNINGS_LAW"


class ReplayDiffers(OpenPopulationError):
    """Refuse two runs that differ by more than the alignment."""

    code = "REPLAY_DIFFERS"


class RosterChanged(OpenPopulationError):
    """Refuse a draw that adds or drops somebody or changes a weight."""

    code = "ROSTER_CHANGED"


_COLUMNS = (
    "person_id",
    "stratum",
    "weight",
    "standing",
    "chance",
    "uniform",
    "pay",
)
#: What counts as a number. NumPy calls a length of time an integer and Python
#: a yes, so we name the kinds that are allowed.
_WHOLE = (int, *(np.dtype(c).type for c in np.typecodes["AllInteger"]))
_REAL = (
    *_WHOLE,
    float,
    Fraction,
    *(np.dtype(c).type for c in np.typecodes["Float"]),
)
_KEYS = ("margin", "year", "stratum")
_MARGINS = ("covered_workers", "covered_pay")
#: Where the next draw reads this year's amounts. It moves ``gen_earn_w2`` to
#: ``gen_earn_w4`` itself (``engine/steps.py``), so we never write the latter.
_PAY_COLUMNS = ("earnings", "gen_earn_w2")


def _missing(value: object) -> bool:
    return (
        value is None
        or value is pd.NA
        or (isinstance(value, (float, np.floating)) and math.isnan(value))
    )


def _integer(value: object, what: str) -> int:
    if type(value) not in _WHOLE:
        raise InvalidLaborInput(f"{what} must be an integer")
    return operator.index(value)


def _number(value: object, what: str) -> float:
    """Return a finite number of at least 0 as a float."""
    if type(value) not in _REAL:
        raise InvalidLaborInput(f"{what} must be a number")
    try:
        number = float(value)
    except OverflowError as error:
        raise InvalidLaborInput(f"{what} is too large") from error
    if not math.isfinite(number) or number < 0:
        raise InvalidLaborInput(f"{what} must be finite and at least 0")
    return number


def _exact(value: object, what: str) -> Fraction:
    """Return a finite number of at least 0 as the fraction that it is."""
    if type(value) in _WHOLE:
        value = operator.index(value)
    elif type(value) is Decimal and value.is_nan():
        raise InvalidLaborInput(f"{what} must be finite and at least 0")
    elif type(value) not in (*_REAL, Decimal):
        raise InvalidLaborInput(f"{what} must be a number")
    # Totals come out as floats, so a number beyond their range is refused.
    _number(float(value) if type(value) is Decimal else value, what)
    return Fraction(*value.as_integer_ratio())


def _text(value: object, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidLaborInput(f"{what} must be text that isn't blank")
    return str(value)


def _flag(value: object, what: str) -> bool:
    if not isinstance(value, bool):
        raise InvalidLaborInput(f"{what} must be True or False")
    return value


def _set_target(
    target: PeopleTarget | PayTarget,
    name: str,
    read: Callable[[object, str], float | Fraction],
    *,
    above_zero: bool,
) -> None:
    """Check a target's number, tolerance and reason, and store what we read."""
    number, tolerance = getattr(target, name), target.tolerance
    if number is None:
        _text(target.reason, "an unavailable target's reason")
    elif target.reason is not None or tolerance is None:
        raise InvalidLaborInput(
            "a known target needs a tolerance and takes no reason"
        )
    for field, value in ((name, number), ("tolerance", tolerance)):
        if value is None:
            continue
        checked = read(value, f"a target's {field}")
        if above_zero and checked == 0:
            raise InvalidLaborInput(f"a target's {field} must be above 0")
        object.__setattr__(target, field, checked)


@dataclass(frozen=True)
class PeopleTarget:
    """Give the covered workers of one year and stratum.

    ``people`` counts weighted persons, not thousands, with covered pay at any
    time in the year. An unavailable target has ``None`` there and a reason.
    The number and its tolerance are stored as fractions.
    """

    year: int
    stratum: str
    people: Fraction | None
    tolerance: Fraction | None
    reason: str | None

    def __post_init__(self) -> None:
        object.__setattr__(self, "year", _integer(self.year, "a year"))
        object.__setattr__(self, "stratum", _text(self.stratum, "a stratum"))
        _set_target(self, "people", _exact, above_zero=False)


@dataclass(frozen=True)
class PayTarget:
    """Give one year's average pay per covered worker, in its own dollars.

    An unavailable target has ``None`` for the average and a reason.
    """

    year: int
    average: float | None
    tolerance: float | None
    reason: str | None

    def __post_init__(self) -> None:
        object.__setattr__(self, "year", _integer(self.year, "a year"))
        _set_target(self, "average", _number, above_zero=True)


@dataclass(frozen=True)
class LaborTargets:
    """Hold all years' targets and the baseline that they come from.

    ``source`` names the run's own baseline, with empty tuples too.
    """

    people: tuple[PeopleTarget, ...]
    pay: tuple[PayTarget, ...]
    source: ConventionSource

    def __post_init__(self) -> None:
        if type(self.source) is not ConventionSource:
            raise ControlSourceUnavailable("targets need a ConventionSource")
        for cells, kind in (
            (self.people, PeopleTarget),
            (self.pay, PayTarget),
        ):
            if type(cells) is not tuple or any(
                type(cell) is not kind for cell in cells
            ):
                raise InvalidLaborInput(f"expected a tuple of {kind.__name__}")
        keys = [(cell.year, cell.stratum) for cell in self.people]
        years = [cell.year for cell in self.pay]
        if len(set(keys)) < len(keys) or len(set(years)) < len(years):
            raise InvalidLaborInput("two targets for one cell")


@dataclass(frozen=True, eq=False)
class YearResult:
    """Hold one year as drawn and as aligned.

    The averages are pay per covered worker as drawn, after people moved and
    at the end, or ``None`` without a worker. ``factor`` is ``None`` without a
    pay target. ``people`` has the table's columns, then ``works_before``,
    ``works_after``, ``pay_before`` and ``pay_after``, missing for the
    unknown. ``moved`` lists everybody added or removed, both by person ID.
    ``lines`` has a row a stratum, with workers, ``floor`` (the distance left
    to the target) and every weight in weighted persons.
    """

    year: int
    factor: float | None
    average_drawn: float | None
    average_moved: float | None
    average_final: float | None
    people: pd.DataFrame
    moved: pd.DataFrame
    lines: pd.DataFrame


@dataclass(frozen=True, eq=False)
class LaborRun:
    """Hold one run's frames and results by year, and its complete table.

    The aligned run's frames in even years are those after ``write_back``.
    ``margins`` has a row for each margin, year and stratum.
    """

    frames: Mapping[int, pd.DataFrame]
    results: Mapping[int, YearResult]
    margins: pd.DataFrame


@dataclass(frozen=True, eq=False)
class LaborPair:
    """Hold the unaligned run, the aligned run and the distance between them.

    ``displacement`` has a record for each margin. No corridor limits it yet.
    """

    unaligned: LaborRun
    aligned: LaborRun
    displacement: Mapping[str, dict[str, Any]]
    corridor_status: str = "not_available"


class _Person(NamedTuple):
    """One checked row, with ``None`` for a missing number."""

    person_id: int
    stratum: str
    weight: Fraction
    standing: str
    chance: float | None
    uniform: float | None
    pay: float | None

    @property
    def works(self) -> bool:
        """Whether the person works as drawn, or is known to work."""
        if self.standing == "drawn":
            return self.uniform < self.chance
        return self.standing == "fixed" and self.pay > 0

    @property
    def movable(self) -> bool:
        return self.standing == "drawn" and self.chance > 0 and self.weight > 0

    @property
    def rank(self) -> tuple[float, int]:
        """Sort by chance minus uniform, highest first, then by ID."""
        return self.uniform - self.chance, self.person_id


def _read_person(cells: tuple) -> _Person:
    person_id, stratum, weight, standing, *numbers = cells
    person_id = _integer(person_id, "a person ID")
    standing = _text(standing, "a person's standing")
    chance, uniform, pay = (
        None if _missing(value) else _number(value, f"a person's {name}")
        for name, value in zip(_COLUMNS[4:], numbers, strict=True)
    )
    if standing == "drawn":
        if chance is None or uniform is None or max(chance, uniform) > 1:
            raise InvalidLaborInput(
                "a person's chance and uniform must be from 0 to 1"
            )
        if pay == 0 or (pay is None and chance > 0):
            raise InvalidLaborInput(
                "a person's pay if working must be above 0"
            )
    elif standing == "fixed":
        if pay is None or (chance, uniform) != (None, None):
            raise InvalidLaborInput(
                "a person's pay is known, and nothing else"
            )
    elif standing == "unknown":
        if (chance, uniform, pay) != (None, None, None):
            raise InvalidLaborInput(
                "a person's chance, uniform and pay are unknown"
            )
    else:
        raise InvalidLaborInput(
            "a person's standing isn't drawn, fixed or unknown"
        )
    return _Person(
        person_id,
        _text(stratum, "a person's stratum"),
        _exact(weight, "a person's weight"),
        standing,
        chance,
        uniform,
        pay,
    )


def _read_table(table: pd.DataFrame) -> list[_Person]:
    if (
        not isinstance(table, pd.DataFrame)
        or len(table.columns) != len(_COLUMNS)
        or set(table.columns) != set(_COLUMNS)
    ):
        raise InvalidLaborInput(
            f"expected a table with the columns {_COLUMNS}"
        )
    people, faults = [], Counter()
    for cells in zip(*(table[name] for name in _COLUMNS), strict=True):
        try:
            people.append(_read_person(cells))
        except InvalidLaborInput as error:
            faults[str(error).removeprefix(f"{error.code}: ")] += 1
    if faults:
        # Count the rows and name nobody. The order of the rows is no matter.
        raise InvalidLaborInput(
            "; ".join(
                f"{count} rows: {detail}"
                for detail, count in sorted(faults.items())
            )
        )
    if len({person.person_id for person in people}) < len(people):
        raise InvalidLaborInput("a person has two rows")
    return people


def _rounded(value: Fraction) -> float:
    try:
        return float(value)
    except OverflowError as error:
        raise InvalidLaborInput("a total is too large") from error


def _weight(people: list[_Person]) -> Fraction:
    return sum((person.weight for person in people), Fraction(0))


def _average(pairs: list[tuple[Fraction, float]]) -> Fraction | None:
    """Return the exact average of ``(weight, pay)`` pairs, if there is one."""
    weight = sum((w for w, _ in pairs), Fraction(0))
    if weight == 0:
        return None
    total = sum((w * Fraction(y) for w, y in pairs), Fraction(0))
    return total / weight


def _choose(
    ranked: list[_Person], goal: Fraction
) -> tuple[list[_Person], Fraction]:
    """Return the first people whose weights come closest, and the distance.

    A tie goes to the fewest moves, then to no overshoot, then to the fewest
    people. Weights here are above 0, so the first two always decide. Those
    who work as drawn stand first, because ``uniform < chance`` exactly where
    chance minus uniform is above 0. So ``k`` workers take ``k - drawn`` moves.
    """
    drawn = sum(person.works for person in ranked)
    total = Fraction(0)
    best = (goal, drawn, False, 0)
    for k, person in enumerate(ranked, 1):
        total += person.weight
        best = min(best, (abs(total - goal), abs(k - drawn), total > goal, k))
    return ranked[: best[3]], best[0]


def _align_stratum(
    label: str, people: list[_Person], cell: PeopleTarget | None, year: int
) -> tuple[dict[str, object], set[int]]:
    """Return a stratum's line and the IDs of those who work in the end."""
    before = [person for person in people if person.works]
    unknown = [person for person in people if person.standing == "unknown"]
    after, floor, within = before, None, None
    if cell is None:
        status, reason = "untargeted", f"no people target for {year}"
    elif cell.people is None:
        status, reason = "unavailable", cell.reason
    else:
        status = "aligned_beside_unknown" if unknown else "aligned"
        reason = None
        movable = sorted(
            (person for person in people if person.movable),
            key=lambda person: person.rank,
        )
        stay = [person for person in before if not person.movable]
        goal = cell.people - _weight(stay)
        over = goal - _weight(movable)
        if goal < 0 or over > 0:
            # Two floats can look alike, so say how far apart they are.
            raise TargetOutOfReach(
                f"{year}, {label}: {_rounded(cell.people)} workers, but only "
                f"{_rounded(_weight(stay))} to "
                f"{_rounded(_weight(stay) + _weight(movable))} are possible, "
                f"so the target is {_rounded(max(-goal, over))} too "
                f"{'low' if goal < 0 else 'high'}"
            )
        chosen, floor = _choose(movable, goal)
        after = stay + chosen
        within = floor <= cell.tolerance
    first = {person.person_id for person in before}
    last = {person.person_id for person in after}
    added = [person for person in after if person.person_id not in first]
    removed = [person for person in before if person.person_id not in last]
    line = {
        "stratum": label,
        "target": (
            None
            if cell is None or cell.people is None
            else _rounded(cell.people)
        ),
        "workers_before": _rounded(_weight(before)),
        "workers_after": _rounded(_weight(after)),
        "floor": None if floor is None else _rounded(floor),
        "within_tolerance": within,
    }
    for name, group in (
        ("added", added),
        ("removed", removed),
        ("unknown", unknown),
    ):
        line[f"people_{name}"] = len(group)
        line[f"weight_{name}"] = _rounded(_weight(group))
    return {**line, "reason": reason, "status": status}, last


_LINE_TYPES = {
    "stratum": "object",
    "target": "Float64",
    "workers_before": "float64",
    "workers_after": "float64",
    "floor": "Float64",
    "within_tolerance": "boolean",
    "people_added": "int64",
    "weight_added": "float64",
    "people_removed": "int64",
    "weight_removed": "float64",
    "people_unknown": "int64",
    "weight_unknown": "float64",
    "reason": "object",
    "status": "object",
}
_MARGIN_TYPES = {
    "margin": "object",
    "year": "int64",
    "stratum": "object",
    "available": "bool",
    "reason": "object",
    "total": "float64",
    "known_zero": "bool",
}


def _table(rows: list[dict], types: Mapping[str, str]) -> pd.DataFrame:
    """Build each column in its own type, for empty tables too."""
    return pd.DataFrame(
        {
            name: pd.Series([row[name] for row in rows], dtype=kind)
            for name, kind in types.items()
        }
    )


def _scale(
    pay: dict[int, float], weights: dict[int, Fraction], target: PayTarget
) -> tuple[float, dict[int, float]]:
    """Return the factor that meets the target, and everybody's scaled pay."""
    average = _average([(weights[i], y) for i, y in pay.items()])
    if average is None:
        raise PayTargetMissed(f"nobody works in {target.year} to scale")
    factor = _rounded(Fraction(target.average) / average)
    scaled = {i: y * factor for i, y in pay.items()}
    # A pay of 0 would drop a worker, and an infinite one has no average.
    if any(not 0 < y < math.inf for y in scaled.values()):
        raise PayTargetMissed(f"{target.year}: pay leaves a float's range")
    final = _average([(weights[i], y) for i, y in scaled.items()])
    distance = abs(final - Fraction(target.average))
    if distance > Fraction(target.tolerance):
        raise PayTargetMissed(
            f"{target.year}: the average misses {target.average} by "
            f"{_rounded(distance)}, above the tolerance {target.tolerance}"
        )
    return factor, scaled


def align_year(
    table: pd.DataFrame, *, year: int, targets: LaborTargets
) -> YearResult:
    """Move people to the year's targets, then scale pay to its average.

    In each stratum the fixed workers count and stay. Drawn people with chance
    and weight above 0 stand in line by chance minus uniform, highest first,
    and the first ones work: as many as come closest to the target. Then the
    factor, the target over the average after people moved, multiplies all
    covered pay, fixed workers' too. The unknown never count.

    Once a stratum has a target for the year, each of the others needs one.
    Tables in the result go by person ID and by stratum, whatever the order
    of the rows.
    """
    year = _integer(year, "a year")
    if type(targets) is not LaborTargets:
        raise ControlSourceUnavailable("alignment needs LaborTargets")
    rows = _read_table(table)
    order = sorted(range(len(rows)), key=lambda row: rows[row].person_id)
    people = [rows[row] for row in order]

    cells = {
        cell.stratum: cell for cell in targets.people if cell.year == year
    }
    strata: dict[str, list[_Person]] = {label: [] for label in cells}
    for person in people:
        if cells and person.stratum not in cells:
            raise ControlSourceUnavailable(
                f"no people target for {person.stratum} in {year}, from "
                f"{targets.source.record}"
            )
        strata.setdefault(person.stratum, []).append(person)
    lines, working = [], set()
    for label in sorted(strata):
        line, workers = _align_stratum(
            label, strata[label], cells.get(label), year
        )
        lines.append(line)
        working |= workers

    weights = {p.person_id: p.weight for p in people}
    drawn = {p.person_id: p.pay for p in people if p.works}
    moved = {p.person_id: p.pay for p in people if p.person_id in working}
    factor, final = None, moved
    for target in targets.pay:
        if target.year == year and target.average is not None:
            factor, final = _scale(moved, weights, target)

    known = [person.standing != "unknown" for person in people]
    ids = [person.person_id for person in people]
    result = table.iloc[order].reset_index(drop=True)
    for name, pay in (("works_before", drawn), ("works_after", moved)):
        result[name] = pd.array(
            [i in pay if k else None for i, k in zip(ids, known, strict=True)],
            dtype="boolean",
        )
    for name, pay in (("pay_before", drawn), ("pay_after", final)):
        result[name] = np.array(
            [
                pay.get(i, 0.0) if k else math.nan
                for i, k in zip(ids, known, strict=True)
            ],
            dtype=np.float64,
        )
    changed = np.array([(i in drawn) != (i in moved) for i in ids], dtype=bool)
    movers = result.loc[changed, ["person_id", "weight"]].reset_index(
        drop=True
    )
    movers["direction"] = pd.Series(
        ["added" if i in moved else "removed" for i in movers["person_id"]],
        dtype=object,
    )

    averages = []
    for pay in (drawn, moved, final):
        average = _average([(weights[i], y) for i, y in pay.items()])
        averages.append(None if average is None else _rounded(average))
    return YearResult(
        year, factor, *averages, result, movers, _table(lines, _LINE_TYPES)
    )


def _floats(column: pd.Series, name: str) -> np.ndarray:
    """Return a new array with NaN for every missing cell.

    Look at each cell before the conversion, which would read text as a
    number and a yes as one.
    """
    if any(type(v) not in _REAL and not _missing(v) for v in column):
        raise InvalidLaborInput(f"{name} must hold numbers")
    try:
        return column.to_numpy(dtype=np.float64, na_value=np.nan, copy=True)
    except OverflowError as error:
        raise InvalidLaborInput(f"{name} is too large") from error


def _roster(frame: pd.DataFrame) -> list[tuple[int, Fraction]]:
    """Return everybody's ID and exact weight, in the frame's order."""
    needed = {"person_id", "weight"}
    if not isinstance(frame, pd.DataFrame) or not needed <= set(frame.columns):
        raise InvalidLaborInput("the frame needs a person_id and a weight")
    if not frame.columns.is_unique:
        raise InvalidLaborInput("the frame has two columns of one name")
    return [
        (_integer(i, "a person ID"), _exact(w, "a person's weight"))
        for i, w in zip(frame["person_id"], frame["weight"], strict=True)
    ]


def _match(frame: pd.DataFrame, result: YearResult) -> pd.DataFrame:
    """Return the result's people in the frame's order, or refuse the frame."""
    held = _roster(frame)
    ids = [i for i, _ in held]
    rows = {i: row for row, i in enumerate(result.people["person_id"])}
    if len(ids) != len(rows) or set(ids) != set(rows):
        raise StateDisagrees(f"{result.year}: the frame has other people")
    people = result.people.iloc[[rows[i] for i in ids]]
    if held != _roster(people):
        raise StateDisagrees(f"{result.year}: the frame has other weights")
    if EARNINGS_DOMAIN_COLUMN in frame:
        try:
            covered = earnings_domain_mask(frame)
        except ValueError as error:
            raise InvalidLaborInput(str(error)) from error
        outside = ~covered & (people["standing"] != "unknown").to_numpy()
        if outside.any():
            raise OutsideEarningsLaw(
                f"{result.year}: {int(outside.sum())} people whom the law "
                "doesn't cover must be unknown"
            )
    return people


def write_back(
    frame: pd.DataFrame, result: YearResult, *, factor_in_state: bool
) -> pd.DataFrame:
    """Return a copy of an even year's frame with the aligned amounts.

    Take the frame from ``apply_earnings``. ``earnings`` and ``gen_earn_w2``
    get each amount that changed, and ``gen_earn_refresh_state``, if there,
    becomes missing for those moved. ``gen_earn_w4`` stays, because the next
    draw moves ``gen_earn_w2`` there. Whoever is outside ``earnings_domain``
    has to be ``unknown``; without that column nobody is checked for this.

    ``factor_in_state`` stores pay after the factor if ``True``, and before it
    if ``False``. The law ranks stored pay against its own wage index, so a
    stored factor shifts everybody's rank in the next draw.
    """
    _flag(factor_in_state, "factor_in_state")
    if type(result) is not YearResult:
        raise InvalidLaborInput("expected a YearResult")
    if result.year % 2:
        raise YearWithoutDraw(f"the law draws nobody in {result.year}")
    people = _match(frame, result)
    if not set(_PAY_COLUMNS) <= set(frame.columns):
        raise InvalidLaborInput(f"the frame needs {_PAY_COLUMNS}")

    def works(name: str) -> np.ndarray:
        return people[name].to_numpy(dtype=bool, na_value=False)

    before = _floats(people["pay_before"], "pay_before")
    after = _floats(people["pay_after" if factor_in_state else "pay"], "pay")
    after = np.where(works("works_after"), after, 0.0)
    known = (people["standing"] != "unknown").to_numpy()
    changed = known & (after != before)
    moved = works("works_before") != works("works_after")

    out = frame.copy()
    for name in _PAY_COLUMNS:
        held = _floats(frame[name], name)
        if (held[changed] != before[changed]).any():
            raise StateDisagrees(
                f"{result.year}: {name} isn't the drawn covered pay of "
                "everybody whose pay changes"
            )
        if changed.any():
            held[changed] = after[changed]
            out[name] = held
    if REFRESH_STATE_COLUMN in frame and moved.any():
        state = _floats(frame[REFRESH_STATE_COLUMN], REFRESH_STATE_COLUMN)
        state[moved] = np.nan
        out[REFRESH_STATE_COLUMN] = state
    return out


_Draw = Callable[[pd.DataFrame, int], tuple[pd.DataFrame, pd.DataFrame]]


def _open(start: Callable[[], pd.DataFrame]) -> pd.DataFrame:
    frame = start()
    if not isinstance(frame, pd.DataFrame):
        raise InvalidLaborInput("start() must return a frame")
    return frame.copy()


def _draw_year(
    draw: _Draw, frame: pd.DataFrame, year: int, targets: LaborTargets
) -> tuple[pd.DataFrame, YearResult]:
    """Draw one year on a copy, align its table and match it to the frame.

    The draw keeps everybody and every weight, in any order of the rows, since
    workers who come or go would look like people whom the alignment moved.
    A table that doesn't show the frame's own pay names the wrong workers, so
    it is refused. Only the unknown are left out.
    """
    returned = draw(frame.copy(), year)
    if type(returned) is not tuple or len(returned) != 2:
        raise InvalidLaborInput("draw() must return a frame and its table")
    drawn, table = returned
    before, after = Counter(_roster(frame)), Counter(_roster(drawn))
    if before != after:
        raise RosterChanged(
            f"the draw of {year} has {(after - before).total()} people that "
            f"the frame before it lacks, and lacks {(before - after).total()} "
            "of its people, by ID and weight"
        )
    result = align_year(table, year=year, targets=targets)
    if year % 2 and (result.people["standing"] == "drawn").any():
        raise YearWithoutDraw(f"somebody is drawn in {year}")
    people = _match(drawn, result)
    if "earnings" not in drawn:
        raise InvalidLaborInput("the frame needs earnings")
    known = (people["standing"] != "unknown").to_numpy()
    held = _floats(drawn["earnings"], "earnings")[known]
    if (held != _floats(people["pay_before"], "pay_before")[known]).any():
        raise StateDisagrees(f"{year}: the table lacks the frame's own pay")
    return drawn.copy(), result


def _read_rows(result: YearResult) -> list[_Person]:
    return _read_table(result.people[list(_COLUMNS)])


def _uniforms(result: YearResult) -> dict[int, float]:
    drawn = result.people[result.people["standing"] == "drawn"]
    return dict(zip(drawn["person_id"], drawn["uniform"], strict=True))


def _margins(
    results: Mapping[int, YearResult], strata: list[str]
) -> pd.DataFrame:
    """Return a row for each margin, year and stratum.

    A stratum without anybody is a known zero. One with only unknown people is
    unavailable. A total of 0 beside unknown people is no known zero.
    """
    rows = []
    for margin in _MARGINS:
        for year, result in results.items():
            known = dict.fromkeys(strata, 0)
            unknown = dict.fromkeys(strata, 0)
            totals = dict.fromkeys(strata, Fraction(0))
            for label, weight, works, pay in zip(
                *(
                    result.people[name]
                    for name in (
                        "stratum",
                        "weight",
                        "works_after",
                        "pay_after",
                    )
                ),
                strict=True,
            ):
                if _missing(works):
                    unknown[label] += 1
                    continue
                known[label] += 1
                amount = int(works) if margin == "covered_workers" else pay
                totals[label] += _exact(weight, "a weight") * Fraction(amount)
            for label in strata:
                available = known[label] > 0 or unknown[label] == 0
                rows.append(
                    {
                        "margin": margin,
                        "year": year,
                        "stratum": label,
                        "available": available,
                        "reason": (
                            None
                            if available
                            else "everybody's covered work is unknown"
                        ),
                        "total": (
                            _rounded(totals[label]) if available else math.nan
                        ),
                        "known_zero": totals[label] == 0
                        and unknown[label] == 0,
                    }
                )
    return _table(rows, _MARGIN_TYPES)


def _displacement(
    unaligned: pd.DataFrame, aligned: pd.DataFrame
) -> dict[str, dict[str, Any]]:
    """Return each margin's displacement over its available cells."""
    apart = unaligned["available"] != aligned["available"]
    if apart.any():
        cell = unaligned.loc[apart, list(_KEYS)].iloc[0].tolist()
        raise ReplayDiffers(f"{cell} is available in one run only")
    records = {}
    for margin in _MARGINS:
        rows = unaligned["available"] & (unaligned["margin"] == margin)
        pair = (unaligned[rows], aligned[rows]) if rows.any() else (None, None)
        records[margin] = build_alignment_displacement(
            *pair,
            key_columns=_KEYS,
            value_columns=("total",),
            unavailable_reason="no available cells",
        )
    return records


def _check_run(years: object, targets: object) -> tuple[int, ...]:
    """Refuse years or targets that can't work, before anybody is drawn."""
    if not isinstance(years, (list, tuple, range)) or not years:
        raise InvalidLaborInput("years must be a list, a tuple or a range")
    years = tuple(_integer(year, "a year") for year in years)
    if years != tuple(range(years[0], years[0] + len(years))):
        raise InvalidLaborInput("years must be consecutive")
    if type(targets) is not LaborTargets:
        raise ControlSourceUnavailable("a run needs LaborTargets")
    for cell in (*targets.people, *targets.pay):
        if cell.year not in years:
            raise InvalidLaborInput(f"a target for {cell.year} is outside")
    for cell in targets.people:
        if cell.year % 2 and cell.people is not None:
            raise YearWithoutDraw(
                f"nobody can move in {cell.year}, so it takes no people target"
            )
    return years


def run_beside(
    start: Callable[[], pd.DataFrame],
    draw: _Draw,
    years: list[int] | tuple[int, ...] | range,
    *,
    targets: LaborTargets,
    factor_in_state: bool,
) -> LaborPair:
    """Project the same people twice, as drawn and aligned to the targets.

    ``start()`` gives a fresh frame. ``draw(frame, year)`` applies the year's
    ``apply_earnings`` and returns the new frame and its table. It must depend
    on nothing but the two, so that both runs draw the same luck. The table
    has to show the frame's own pay: in every year of both runs, ``earnings``
    is ``pay_before`` for everybody who isn't ``unknown``. Each draw returns
    the people that it was given, at the same weights. The unaligned
    run finishes first, without any target. In the aligned run, ``write_back``
    stores even years' amounts for the next draw. An odd year only carries
    pay: a factor goes to its result, and not into the frame.

    Up to the first year with a known target, that year's draw included, both
    runs must draw equal frames and equal tables.
    """
    years = _check_run(years, targets)
    _flag(factor_in_state, "factor_in_state")
    if not callable(start) or not callable(draw):
        raise InvalidLaborInput("start and draw must be functions")
    first_target = min(
        (
            *(cell.year for cell in targets.people if cell.people is not None),
            *(cell.year for cell in targets.pay if cell.average is not None),
        ),
        default=years[-1],
    )

    untargeted = LaborTargets((), (), targets.source)
    opening = frame = _open(start)
    before_frames, before = {}, {}
    for year in years:
        frame, before[year] = _draw_year(draw, frame, year, untargeted)
        before_frames[year] = frame

    frame = _open(start)
    if not frame.equals(opening):
        raise ReplayDiffers("the two runs start from different frames")
    after_frames, after = {}, {}
    for year in years:
        frame, after[year] = _draw_year(draw, frame, year, targets)
        if year <= first_target and not (
            frame.equals(before_frames[year])
            and _read_rows(after[year]) == _read_rows(before[year])
        ):
            raise ReplayDiffers(
                f"{year} was drawn differently the second time"
            )
        mine, theirs = _uniforms(after[year]), _uniforms(before[year])
        if any(mine[i] != theirs[i] for i in mine.keys() & theirs.keys()):
            raise ReplayDiffers(f"somebody has two uniforms in {year}")
        if year % 2 == 0:
            frame = write_back(
                frame, after[year], factor_in_state=factor_in_state
            )
        after_frames[year] = frame

    strata = sorted(
        {
            label
            for results in (before, after)
            for result in results.values()
            for label in result.lines["stratum"]
        }
    )
    unaligned, aligned = (
        LaborRun(
            MappingProxyType(frames),
            MappingProxyType(results),
            _margins(results, strata),
        )
        for frames, results in ((before_frames, before), (after_frames, after))
    )
    return LaborPair(
        unaligned,
        aligned,
        MappingProxyType(_displacement(unaligned.margins, aligned.margins)),
    )
