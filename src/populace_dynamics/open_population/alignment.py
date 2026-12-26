"""Select whole units for the separate production replay and report changes.

Implement docs/design/open_population.md:63,132,167,190,364,374,438,459–460
(§§1, 2.8, 3, 5.3–5.4, 6.4 and 7). Gates score the unaligned run. Only
births and emigration admit selection. We also report deaths and immigration.
The caller supplies the units, model draws, contributions, fixed weights and
target convention. This module runs no projection and takes no callbacks.

Accept ordinary pandas frames with exactly the named string columns in any
order. Ignore the index. Read cells as supplied, including object columns.
Use nonblank Unicode strings for labels and reasons, booleans for flags and
Python or NumPy integers in the signed or unsigned 64-bit range for keys.
Compare text by its Unicode code points, including trailing NULs.
Accept finite nonnegative binary64 amounts (also narrower floats and integers
that convert exactly). In frames, missing reasons and unavailable totals may
use None, pd.NA or floating NaN. Callers must preserve precision before
supplying a table. We assume ordinary scalar and container behavior, no
concurrent edits and no tampering with private state. Results own their data.

Order eligible units by descending binary64 probability minus uniform, then
ascending hash and ID. The floor measures the closest ranked prefix only.
A different subset could come closer. Compare exact sums of the supplied
values and round each published amount once. Identity at the unaligned total
means equality to the exact sum. Two prefixes can round to the same float.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import NamedTuple

import numpy as np
import pandas as pd

from populace_dynamics.harness.m6_reporting import build_alignment_displacement
from populace_dynamics.open_population.conventions import (
    ComponentControls,
    ControlDirection,
    ControlUniverse,
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.errors import (
    ControlSourceUnavailable,
    OpenPopulationError,
)
from populace_dynamics.open_population.exit_law import ExitCategoryRule


class InvalidAlignmentInput(OpenPopulationError):
    """Refuse malformed tables, targets or draw coordinates."""

    code = "INVALID_ALIGNMENT_INPUT"


class MarginNotSelectable(OpenPopulationError):
    """Keep the two report-only margins out of selection."""

    code = "MARGIN_NOT_SELECTABLE"


class AlignmentRangeError(OpenPopulationError):
    """Refuse precision loss at input or overflow at reporting."""

    code = "ALIGNMENT_RANGE_ERROR"


class TargetAboveMaximum(OpenPopulationError):
    """Refuse a target beyond the eligible units' combined contribution."""

    code = "TARGET_ABOVE_MAXIMUM"


class AlignmentFidelityError(OpenPopulationError):
    """Refuse a missing or out-of-bounds finished total."""

    code = "ALIGNMENT_FIDELITY_FAIL"


class DisplacementGridError(OpenPopulationError):
    """Refuse a comparison that changes the grid or conceals availability."""

    code = "DISPLACEMENT_GRID_ERROR"


_KEYS = ("margin", "year", "stratum")
_GRID = (*_KEYS, "available", "reason")
_COMPLETE = (*_GRID, "total", "known_zero")
_SELECTABLE = ("births", "emigration")
_MARGINS = (*_SELECTABLE, "deaths", "immigration")
_REVISION = "prefix-v1"


def _is_integer(value: object) -> bool:
    return type(value) is int or (
        isinstance(value, np.integer) and value.dtype.kind in "iu"
    )


def _integer(value: object) -> int:
    """Keep every key and count as a Python integer, including uint64."""
    if _is_integer(value):
        number = int(value)
        if -(1 << 63) <= number < 1 << 64:
            return number
    raise InvalidAlignmentInput("expected a signed or unsigned 64-bit integer")


def _flag(value: object) -> bool:
    if type(value) not in (bool, np.bool_):
        raise InvalidAlignmentInput("expected a boolean flag")
    return bool(value)


def _text(value: object) -> str:
    if type(value) in (str, np.str_) and value.strip():
        try:
            return value.encode("utf-8").decode("utf-8")
        except UnicodeEncodeError as error:
            raise InvalidAlignmentInput("invalid Unicode text") from error
    raise InvalidAlignmentInput("expected nonblank text")


def _missing(value: object) -> bool:
    return (
        value is None
        or value is pd.NA
        or (isinstance(value, (float, np.floating)) and math.isnan(value))
    )


def _amount(value: object) -> float:
    if type(value) is float or type(value) in (
        np.float16,
        np.float32,
        np.float64,
    ):
        number = float(value)
    elif _is_integer(value):
        integer = int(value)
        try:
            number = float(integer)
        except OverflowError as error:
            raise InvalidAlignmentInput("amount exceeds binary64") from error
        if number != integer:
            raise AlignmentRangeError("integer loses precision in binary64")
    else:
        raise InvalidAlignmentInput("expected a numeric amount")
    if not math.isfinite(number) or number < 0:
        raise InvalidAlignmentInput("expected a finite nonnegative amount")
    return number


def _margin(value: object, *, select: bool) -> str:
    name = _text(value)
    if name not in _MARGINS:
        raise InvalidAlignmentInput("unknown demographic margin")
    if select and name not in _SELECTABLE:
        raise MarginNotSelectable(f"{name} is report-only")
    return name


def _rows(frame: pd.DataFrame, columns: tuple[str, ...]):
    """Iterate columns separately so pandas cannot promote IDs to floats."""
    if (
        not isinstance(frame, pd.DataFrame)
        or not all(type(c) in (str, np.str_) for c in frame.columns)
        or len(frame.columns) != len(columns)
        or set(frame.columns) != set(columns)
    ):
        raise InvalidAlignmentInput(f"expected exactly the columns {columns}")
    return zip(*(frame[c] for c in columns), strict=True)


def _table(columns, rows) -> pd.DataFrame:
    """Build each column in its final storage, even for empty tables."""
    records = list(rows)
    data = {}
    for i, name in enumerate(columns):
        values = [row[i] for row in records]
        if name in ("year", "unit_id", "candidates", "added", "removed"):
            series = pd.Series(map(_integer, values), dtype=object)
        elif name in ("available", "known_zero", "unaligned", "aligned"):
            series = pd.Series(map(_flag, values), dtype=bool)
        elif name in ("margin", "stratum", "reason", "status", "direction"):
            series = pd.Series(values, dtype=object)
        elif name in ("target", "tolerance", "floor", "total"):
            series = pd.Series(values, dtype="Float64")
        else:
            series = pd.Series(values, dtype="float64")
        data[name] = series
    return pd.DataFrame(data)


def _encode(values: list) -> bytes:
    return json.dumps(values, ensure_ascii=True, separators=(",", ":")).encode(
        "ascii"
    )


@dataclass(frozen=True, slots=True)
class Target:
    """Specify one cell with its tolerance in the same units.

    ``unit`` has no default, and ``"persons"`` is the one accepted word:
    published controls come in thousands, and a bare number can't say so.
    :meth:`TargetBundle.from_controls` converts them.

    An unavailable cell takes None for the total and requires a reason.
    Only such a cell may omit its tolerance by supplying None.
    """

    margin: str
    year: int
    stratum: str
    total: float | None
    tolerance: float | None
    reason: str | None = None
    unit: str = field(kw_only=True)

    def __post_init__(self) -> None:
        if type(self.unit) is not str or self.unit != "persons":
            raise InvalidAlignmentInput(
                f"a target's unit must be 'persons', not {self.unit!r}"
            )
        object.__setattr__(self, "margin", _margin(self.margin, select=True))
        object.__setattr__(self, "year", _integer(self.year))
        object.__setattr__(self, "stratum", _text(self.stratum))
        if self.total is None:
            object.__setattr__(self, "reason", _text(self.reason))
        else:
            if self.reason is not None or self.tolerance is None:
                raise InvalidAlignmentInput(
                    "a known target needs a tolerance and no reason"
                )
            # Canonicalize signed zeros in targets, leaving weights alone.
            object.__setattr__(self, "total", _amount(self.total) or 0.0)
        if self.tolerance is not None:
            object.__setattr__(
                self, "tolerance", _amount(self.tolerance) or 0.0
            )

    @property
    def key(self) -> tuple[str, int, str]:
        return self.margin, self.year, self.stratum


@dataclass(frozen=True, slots=True)
class TargetBundle:
    """Snapshot a list or tuple of targets with its required provenance.

    Hash just the sorted cells, using compact ASCII JSON arrays, exact float
    hex strings and null for missing values. Source metadata never seeds ties.
    """

    targets: tuple[Target, ...] | list[Target]
    source: ConventionSource
    digest: str = field(init=False)

    def __post_init__(self) -> None:
        if type(self.source) is not ConventionSource:
            raise ControlSourceUnavailable("targets need a ConventionSource")
        if type(self.targets) not in (list, tuple) or not all(
            type(t) is Target for t in self.targets
        ):
            raise InvalidAlignmentInput("expected a list or tuple of targets")
        cells = tuple(sorted(self.targets, key=lambda t: t.key))
        if len({t.key for t in cells}) != len(cells):
            raise InvalidAlignmentInput("duplicate target key")
        payload = [
            [
                *t.key,
                None if t.total is None else t.total.hex(),
                None if t.tolerance is None else t.tolerance.hex(),
                t.reason,
            ]
            for t in cells
        ]
        object.__setattr__(self, "targets", cells)
        object.__setattr__(
            self, "digest", hashlib.sha256(_encode(payload)).hexdigest()
        )

    @classmethod
    def from_controls(
        cls,
        controls: ComponentControls,
        *,
        categories: ExitCategoryRule,
        margin: str,
        years: Iterable[int],
        tolerance: float,
    ) -> TargetBundle:
        """Turn resident outflow controls, in thousands, into persons.

        ``categories`` is the rule of the run's exit law. Each of its
        categories becomes the stratum of that name, one target for each year
        with the sum of its components, as the law sizes it. Every component
        has to stand in exactly one category. A rule that isn't frozen is the
        bundle's source, so :meth:`require_frozen` stops its targets.
        ``tolerance`` is in persons too. Controls that count the Social
        Security area are refused by name, as the exit law refuses them.
        """
        if type(controls) is not ComponentControls:
            raise InvalidAlignmentInput("targets need ComponentControls")
        if controls.direction is not ControlDirection.OUTFLOW:
            raise InvalidAlignmentInput("these controls don't count outflow")
        if _margin(margin, select=True) != "emigration":
            raise InvalidAlignmentInput(
                "outflow controls give targets for emigration only"
            )
        controls.require_universe(ControlUniverse.RESIDENT_ROSTER)
        if not isinstance(categories, ExitCategoryRule):
            raise InvalidAlignmentInput("targets need an ExitCategoryRule")
        groups = categories.components_by_category
        named = sorted(name for names in groups.values() for name in names)
        if named != list(controls.components()):
            raise InvalidAlignmentInput(
                "every control component must stand in exactly one category"
            )
        targets = []
        for year in map(_integer, years):
            thousands = controls.for_year(year)
            for category, names in groups.items():
                total = 1000 * math.fsum(thousands[name] for name in names)
                targets.append(
                    Target(
                        margin,
                        year,
                        category,
                        total,
                        tolerance,
                        unit="persons",
                    )
                )
        if not targets:
            raise InvalidAlignmentInput("name at least one year")
        frozen = categories.source.status is ConventionStatus.FROZEN
        return cls(targets, controls.source if frozen else categories.source)

    def require_frozen(self) -> None:
        """Demand pinned provenance for production (design §8, line 480)."""
        self.source.require_frozen(ControlSourceUnavailable, "targets")


# Every finite binary64 value is an integer multiple of the least subnormal.
# Keep one such integer per running sum, even when the exponents differ by
# thousands of bits. Integer true division rounds to binary64 only at export.
_SCALE = 1 << 1074


def _ticks(value: float) -> int:
    numerator, denominator = value.as_integer_ratio()
    return numerator << (1075 - denominator.bit_length())


def _rounded(ticks: int) -> float:
    try:
        return ticks / _SCALE
    except OverflowError as error:
        raise AlignmentRangeError("total overflows binary64") from error


class _Candidate(NamedTuple):
    unit_id: int
    stratum: str
    weight: float
    contribution: float
    probability: float
    uniform: float

    @property
    def unaligned(self) -> bool:
        # Match open_population/exits.py:170, including equality.
        return self.uniform < self.probability

    @property
    def eligible(self) -> bool:
        return self.probability > 0 and self.contribution > 0


def _candidates(frame: pd.DataFrame) -> list[_Candidate]:
    units = []
    seen = set()
    for uid, label, w, c, p, u in _rows(frame, _Candidate._fields):
        unit = _Candidate(
            _integer(uid),
            _text(label),
            _amount(w),
            _amount(c),
            _amount(p),
            _amount(u),
        )
        if unit.unit_id in seen:
            raise InvalidAlignmentInput("duplicate unit ID")
        if unit.probability > 1 or unit.uniform >= 1:
            raise InvalidAlignmentInput(
                "probability must be in [0, 1] and uniform in [0, 1)"
            )
        seen.add(unit.unit_id)
        units.append(unit)
    return units


def _tie_key(draw_index: int, digest: str, key: tuple, uid: int) -> int:
    """Take the first eight SHA-256 bytes as an unsigned big-endian key."""
    encoded = _encode([draw_index, digest, *key, _REVISION, uid])
    return int.from_bytes(hashlib.sha256(encoded).digest()[:8], "big")


def _rank(unit: _Candidate, draw_index: int, digest: str, key: tuple):
    return (
        -(unit.probability - unit.uniform),
        _tie_key(draw_index, digest, key, unit.unit_id),
        unit.unit_id,
    )


def _prefix(
    ranked: list[_Candidate], target: float
) -> tuple[int, int, int, int]:
    """Return length, exact chosen sum, distance and maximum in ticks."""
    goal = _ticks(target)
    baseline = sum(unit.unaligned for unit in ranked)
    # The unaligned choices form a prefix too, so their symmetric difference
    # from a prefix of length k contains exactly abs(k - baseline) units.
    best = (goal, baseline, False, 0)
    chosen = running = 0
    for k, unit in enumerate(ranked, 1):
        running += _ticks(unit.contribution)
        criteria = (abs(running - goal), abs(k - baseline), running > goal, k)
        if criteria < best:
            best = criteria
            chosen = running
    return best[3], chosen, best[0], running


class _Outcome(NamedTuple):
    unit_id: int
    stratum: str
    weight: float
    contribution: float
    unaligned: bool
    aligned: bool


class _Cell(NamedTuple):
    margin: str
    year: int
    stratum: str
    candidates: int
    target: float | None
    tolerance: float | None
    unaligned_total: float
    aligned_total: float
    floor: float | None
    maximum: float
    added: int
    removed: int
    added_weight: float
    removed_weight: float
    status: str
    reason: str | None
    floor_ticks: int | None


@dataclass(frozen=True, slots=True)
class _Selection:
    """Expose fresh tables from immutable unit and cell records."""

    _outcomes: tuple[_Outcome, ...]
    _cells: tuple[_Cell, ...]

    @property
    def outcomes(self) -> pd.DataFrame:
        """Return whole-unit outcomes in input order."""
        return _table(_Outcome._fields, self._outcomes)

    @property
    def cells(self) -> pd.DataFrame:
        """Return an accounting row per stratum in label order."""
        return _table(_Cell._fields[:-1], self._cells)

    @property
    def displaced(self) -> pd.DataFrame:
        """Keep both directions, with original weights and contributions."""
        return _table(
            (*_Outcome._fields[:4], "direction"),
            (
                (*row[:4], "added" if row.aligned else "removed")
                for row in self._outcomes
                if row.aligned != row.unaligned
            ),
        )


def _weight(units: list[_Candidate]) -> float:
    try:
        return math.fsum(unit.weight for unit in units)
    except OverflowError as error:
        raise AlignmentRangeError("weight sum overflows binary64") from error


def _select_cell(
    key: tuple[str, int, str],
    units: list[_Candidate],
    target: Target | None,
    draw_index: int,
    digest: str,
) -> tuple[_Cell, set[int]]:
    """Compute the accounting row and the IDs that switch in this cell."""
    eligible = [unit for unit in units if unit.eligible]
    before = sum(_ticks(u.contribution) for u in eligible if u.unaligned)
    added, removed = [], []
    goal = target.total if target else None
    floor = None
    if goal is None:
        status = "unavailable" if target else "untargeted"
        reason = target.reason if target else "no target for margin and year"
        after = before
        maximum = sum(_ticks(u.contribution) for u in eligible)
    else:
        status, reason = "aligned", None
        eligible.sort(key=lambda u: _rank(u, draw_index, digest, key))
        length, after, floor, maximum = _prefix(eligible, goal)
        if _ticks(goal) > maximum:
            limit = _rounded(maximum)
            detail = ""
            if limit == goal:
                gap = _rounded(_ticks(goal) - maximum)
                detail = f" (rounded, short by {gap})"
            raise TargetAboveMaximum(
                f"{key} target {goal} exceeds maximum {limit}{detail}"
            )
        for index, unit in enumerate(eligible):
            selected = index < length
            if selected != unit.unaligned:
                (added if selected else removed).append(unit)
    cell = _Cell(
        *key,
        len(units),
        goal,
        target.tolerance if target else None,
        _rounded(before),
        _rounded(after),
        None if floor is None else _rounded(floor),
        _rounded(maximum),
        len(added),
        len(removed),
        _weight(added),
        _weight(removed),
        status,
        reason,
        floor,
    )
    return cell, {unit.unit_id for unit in added + removed}


def select_units(
    candidates: pd.DataFrame,
    *,
    margin: str,
    year: int,
    draw_index: int,
    bundle: TargetBundle,
) -> _Selection:
    """Align one margin and year and return outcomes, cells and displaced.

    Supply unique unit_id, stratum, weight, contribution, probability and
    uniform columns. Only the contribution counts towards the target. Keep
    zero-probability and zero-contribution units fixed. Require every label
    when this margin and year have any targets. Include empty target cells.
    Use bundle.require_frozen() separately when a freeze is required.
    """
    margin = _margin(margin, select=True)
    year = _integer(year)
    draw_index = _integer(draw_index)
    if draw_index < 0:
        raise InvalidAlignmentInput("draw index must be nonnegative")
    if type(bundle) is not TargetBundle:
        raise ControlSourceUnavailable("selection needs a target bundle")
    targets = {
        t.stratum: t
        for t in bundle.targets
        if t.margin == margin and t.year == year
    }
    units = _candidates(candidates)
    groups: dict[str, list[_Candidate]] = {s: [] for s in targets}
    for unit in units:
        if targets and unit.stratum not in targets:
            raise ControlSourceUnavailable(
                f"missing target for {(margin, year, unit.stratum)}"
            )
        groups.setdefault(unit.stratum, []).append(unit)
    changed: set[int] = set()
    cells = []
    for label in sorted(groups):
        cell, switches = _select_cell(
            (margin, year, label),
            groups[label],
            targets.get(label),
            draw_index,
            bundle.digest,
        )
        cells.append(cell)
        changed.update(switches)
    outcomes = tuple(
        _Outcome(
            *unit[:4],
            unit.unaligned,
            unit.unaligned ^ (unit.unit_id in changed),
        )
        for unit in units
    )
    return _Selection(outcomes, tuple(cells))


def _key(margin, year, stratum) -> tuple[str, int, str]:
    return _margin(margin, select=False), _integer(year), _text(stratum)


def _totals(frame: pd.DataFrame) -> dict[tuple[str, int, str], float]:
    totals = {}
    for margin, year, label, total in _rows(frame, (*_KEYS, "total")):
        key = _key(margin, year, label)
        if key in totals:
            raise InvalidAlignmentInput(f"duplicate total for {key}")
        totals[key] = _amount(total)
    return totals


def check_fidelity(
    selection: _Selection, totals: pd.DataFrame
) -> pd.DataFrame:
    """Check finished totals against the prefix floor plus tolerance (§5.3).

    Pass the result of select_units and once-rounded margin, year, stratum,
    total rows for that selection. Require all targeted cells. Mark each
    other cell unchecked even if a total was supplied. At the recorded
    aligned value, use its known exact distance: rounding the total can
    otherwise move it outside its own floor. Changes that round to that same
    value cannot be distinguished. Test every other value exactly.
    """
    if type(selection) is not _Selection:
        raise InvalidAlignmentInput("expected a selection result")
    observed = _totals(totals)
    rows = []
    for cell in selection._cells:
        key = cell[:3]
        total = observed.pop(key, None)
        status = "unchecked"
        if cell.target is not None:
            if total is None:
                raise AlignmentFidelityError(f"missing total for {key}")
            if total != cell.aligned_total and (
                abs(_ticks(total) - _ticks(cell.target))
                > cell.floor_ticks + _ticks(cell.tolerance)
            ):
                raise AlignmentFidelityError(
                    f"{key} total {total} misses target {cell.target} "
                    f"beyond floor {cell.floor} plus {cell.tolerance}"
                )
            status = "checked"
        rows.append((*key, total, status, cell.reason))
    if observed:
        raise InvalidAlignmentInput("total outside the selection")
    return _table((*_KEYS, "total", "status", "reason"), rows)


def _grid_row(margin, year, stratum, available, reason):
    key = _key(margin, year, stratum)
    if _flag(available):
        if not _missing(reason):
            raise DisplacementGridError(f"available cell {key} has a reason")
        return key, None
    return key, _text(reason)


def complete_table(grid: pd.DataFrame, totals: pd.DataFrame) -> pd.DataFrame:
    """Fill omitted available cells with known zero (design §5.4, line 374).

    Key both inputs by margin, year and stratum. Supply available and reason
    on the grid and total on the sparse run table. Never infer a grid from
    those totals. Preserve grid order and mark unavailable totals missing.
    """
    amounts = _totals(totals)
    rows = []
    seen = set()
    for row in _rows(grid, _GRID):
        key, reason = _grid_row(*row)
        if key in seen:
            raise DisplacementGridError(f"duplicate grid key {key}")
        seen.add(key)
        if reason is None:
            total = amounts.pop(key, 0.0)
            rows.append((*key, True, None, total, total == 0))
        else:
            rows.append((*key, False, reason, None, False))
    if amounts:
        raise DisplacementGridError(
            f"total outside the available grid for {next(iter(amounts))}"
        )
    return _table(_COMPLETE, rows)


def _read_complete(table: pd.DataFrame):
    grid = {}
    available = {}
    for *row, total, known_zero in _rows(table, _COMPLETE):
        key, reason = _grid_row(*row)
        if key in grid:
            raise DisplacementGridError(f"duplicate grid key {key}")
        grid[key] = reason
        zero = _flag(known_zero)
        if reason is None:
            amount = _amount(total)
            if zero != (amount == 0):
                raise DisplacementGridError(f"wrong zero marker for {key}")
            available[key] = amount
        elif zero or not _missing(total):
            raise DisplacementGridError(f"unavailable cell {key} has a value")
    return grid, available


def _available_table(keys, amounts):
    if not keys:
        return None
    table = _table((*_KEYS, "total"), ((*key, amounts[key]) for key in keys))
    # Pandas can treat a NUL as the end of a merge key. Encode the whole
    # column in both inputs so an escaped spelling stays distinct too.
    if any("\0" in label for label in table["stratum"]):
        table["stratum"] = table["stratum"].map(json.dumps)
    return table


def compare_tables(unaligned: pd.DataFrame, aligned: pd.DataFrame) -> dict:
    """Report separate displacements for the margins in two complete tables.

    Require identical cells and reasons, in any order. The sealed reducer
    takes only available rows (harness/m6_reporting.py:365–401). When none
    exist use its explicit unavailable path (lines 336–346). Return the
    excluded cells with each record and leave corridors open (§5.3).
    """
    grid, before = _read_complete(unaligned)
    other, after = _read_complete(aligned)
    if grid != other:
        raise DisplacementGridError("the two runs have different grids")
    result = {}
    for margin in sorted({key[0] for key in grid}):
        keys = sorted(key for key in grid if key[0] == margin)
        present = [key for key in keys if grid[key] is None]

        record = build_alignment_displacement(
            _available_table(present, before),
            _available_table(present, after),
            key_columns=_KEYS,
            value_columns=("total",),
            unavailable_reason="no available cells",
        )
        result[margin] = {
            "displacement": record,
            "unavailable": _table(
                _COMPLETE,
                (
                    (*key, False, grid[key], None, False)
                    for key in keys
                    if grid[key] is not None
                ),
            ),
            "corridor_status": "not_available",
        }
    return result
