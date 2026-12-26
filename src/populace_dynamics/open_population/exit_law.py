"""Size OP4 emigration probabilities on mortality survivors.

Implement ``docs/design/open_population.md`` §§3.1, 3.2, 5.4, 7, 8 and 10
under ruling d1925. The sealed loop appends entrants before mortality and
ages survivors afterward (``engine/loop.py:271–307``). Use age as it stands
in the mortality slot for the year about to close. The entrant frame carries
the activation year and kind separately from nativity
(``engine/entrant_schedule.py:299–320``).

Weights and annual risks must be exact in binary64. Match outflows in
expectation at fixed weights. OP6 selects whole units against realized
targets. Composition stays report-only under EMIGRATION_UNIDENTIFIED (§8).

For annual risk r and scale s, set q = min(1, s*r). Current-year
immigrants face 1 - (1 - q)**share and everyone else faces q. Choose the
least scale at which expected weighted exits reach the category target
in persons, even at capacity. A zero target gives exact zeros. Exclude
zero-share arrivals before sizing or forming units.

Before unit averaging, return correctly rounded binary64 probabilities
in categories without fractional exposure and probabilities within one
ulp of the exact values otherwise. Average the returned values exactly
by weight (equally for an all-zero unit) and round once. Require the
exact weighted sum after averaging to meet the target within 1e-12
relative and report that sum rounded once. Refuse uncertified results.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, fields
from decimal import ROUND_CEILING, ROUND_FLOOR, Context, Decimal
from fractions import Fraction
from functools import partial
from numbers import Real
from types import MappingProxyType
from typing import Any, NamedTuple

import numpy as np
import pandas as pd

from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_COLUMN,
    ENTRY_KIND_IMMIGRANT,
)
from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.open_population.conventions import (
    FOREIGN_BORN_COLUMN,
    ComponentControls,
    ControlDirection,
    ControlUniverse,
    ConventionSource,
    ExitTimingConvention,
)
from populace_dynamics.open_population.errors import (
    ControlSourceUnavailable,
    ExtrapolationUndeclared,
    IdOrStreamCollision,
    OpenPopulationError,
)


class ExitShapeInvalid(OpenPopulationError):
    """Refuse malformed or ambiguous probability cells."""

    code = "EXIT_SHAPE_INVALID"


class ExitDirectionInvalid(OpenPopulationError):
    """Refuse controls for arrivals."""

    code = "EXIT_DIRECTION_INVALID"


class ExitCategoryInvalid(OpenPopulationError):
    """Refuse a rule that fails to partition components or label survivors."""

    code = "EXIT_CATEGORY_INVALID"


class ExitUnitInvalid(OpenPopulationError):
    """Refuse an undefined exit unit."""

    code = "EXIT_UNIT_INVALID"


class ExitUnitSplit(OpenPopulationError):
    """Refuse a unit that spans exit categories."""

    code = "EXIT_UNIT_SPLIT"


class ExitWeightInvalid(OpenPopulationError):
    """Refuse weights outside the accountant's domain."""

    code = "EXIT_WEIGHT_INVALID"


class ExitBracketInvalid(OpenPopulationError):
    """Refuse an invalid annual risk before sizing."""

    code = "EXIT_BRACKET_INVALID"


class ExitPrecisionUnavailable(OpenPopulationError):
    """Refuse an unrepresentable control or miss in the final probabilities."""

    code = "EXIT_PRECISION_UNAVAILABLE"


class ExitControlBeyondRiskSet(OpenPopulationError):
    """Refuse a control larger than the attainable exit weight."""

    code = "EXIT_CONTROL_BEYOND_RISK_SET"


_COLUMNS = [
    "age_lo",
    "age_hi",
    "sex",
    FOREIGN_BORN_COLUMN,
    "years_since_entry_lo",
    "years_since_entry_hi",
    "probability",
]


def _require_source(source: ConventionSource) -> None:
    if type(source) is not ConventionSource:
        raise TypeError("each exit convention needs a ConventionSource")


def _label(value: object) -> str:
    """Read the string value even when an enum formats it differently."""
    return str.__str__(value) if isinstance(value, str) else ""


def _exact(value: object) -> float | None:
    """Return a finite nonnegative number that binary64 holds exactly."""
    # NumPy registers its durations as integers.
    if isinstance(value, (bool, np.timedelta64)):
        return None
    # Compare integers in Python so NumPy cannot round both operands.
    if isinstance(value, np.integer):
        value = value.item()
    try:
        if isinstance(value, (Real, Decimal)):
            number = float(value)
            if math.isfinite(number) and number >= 0 and number == value:
                return number
    except (OverflowError, ValueError):
        pass
    return None


def _binary64(value: object, refusal: type[OpenPopulationError]) -> float:
    number = _exact(value)
    if number is None:
        raise refusal("expected a finite nonnegative value exact in binary64")
    return number


def _whole(value: object) -> bool:
    number = _exact(value)
    return number is not None and number.is_integer()


def _interval(lo: object, hi: object) -> bool:
    return _whole(lo) and _whole(hi) and lo <= hi


class _ExitTable:
    """Keep the dataclass input required and expose a fresh frame per read."""

    def __get__(self, shape: ExitLawShape | None, owner: type) -> pd.DataFrame:
        if shape is None:
            # A dataclass asks the descriptor for a default on the class.
            raise AttributeError("table")
        return pd.DataFrame.from_records(shape._cells, columns=_COLUMNS)

    def __set__(self, shape: ExitLawShape, table: pd.DataFrame) -> None:
        if (
            not isinstance(table, pd.DataFrame)
            or table.empty
            or not table.columns.is_unique
            or set(table) != set(_COLUMNS)
        ):
            raise ExitShapeInvalid(
                f"expected a nonempty table with {_COLUMNS}"
            )
        cells = []
        table = table[_COLUMNS]
        groups = {}
        for lo, hi, sex, foreign, start, end, q in table.itertuples(
            index=False, name=None
        ):
            sex = _label(sex)
            if not _interval(lo, hi) or not sex.strip():
                raise ExitShapeInvalid("invalid age interval or sex")
            if not isinstance(foreign, (bool, np.bool_)):
                raise ExitShapeInvalid("foreign_born must be boolean")
            if foreign:
                if not _interval(start, end):
                    raise ExitShapeInvalid("invalid years since entry")
            elif not (pd.isna(start) and pd.isna(end)):
                raise ExitShapeInvalid("native duration bounds must be null")
            q = _binary64(q, ExitShapeInvalid)
            if q > 1:
                raise ExitShapeInvalid("probability must lie in [0, 1]")
            previous = groups.setdefault((sex, foreign), [])
            for a, b, c, d in previous:
                if (
                    lo <= b
                    and a <= hi
                    and (not foreign or (start <= d and c <= end))
                ):
                    raise ExitShapeInvalid("overlapping exit strata")
            previous.append((lo, hi, start, end))
            duration = (int(start), int(end)) if foreign else (None, None)
            cells.append((int(lo), int(hi), sex, bool(foreign), *duration, q))
        object.__setattr__(shape, "_cells", tuple(cells))


@dataclass(frozen=True)
class ExitLawShape:
    """Declare inclusive whole-year cells and null durations for natives."""

    table: pd.DataFrame = _ExitTable()
    source: ConventionSource

    def __post_init__(self) -> None:
        _require_source(self.source)

    def _risks(
        self, frame: pd.DataFrame, year: int
    ) -> tuple[np.ndarray, np.ndarray]:
        """Look up annual risks and mark only this year's immigrant entries."""
        for name in ("age", "sex", FOREIGN_BORN_COLUMN):
            if name not in frame or frame[name].isna().any():
                raise ExtrapolationUndeclared(f"missing {name} at risk")
        if not all(_whole(age) for age in frame["age"]):
            raise ExtrapolationUndeclared("invalid age at risk")
        age = frame["age"].to_numpy()
        sex, labels = pd.factorize(frame["sex"].map(_label))
        label_codes = {label: i for i, label in enumerate(labels)}
        born = frame[FOREIGN_BORN_COLUMN]
        if not all(isinstance(v, (bool, np.bool_)) for v in born):
            raise ExtrapolationUndeclared("invalid foreign_born at risk")
        foreign = born.to_numpy(dtype=bool)
        immigrant = np.zeros(len(frame), dtype=bool)
        if ENTRY_KIND_COLUMN in frame:
            immigrant = (
                frame[ENTRY_KIND_COLUMN]
                .eq(ENTRY_KIND_IMMIGRANT)
                .to_numpy(dtype=bool, na_value=False)
            )
        needs_year = foreign | immigrant
        duration = np.zeros(len(frame))
        if needs_year.any():
            if "entry_year" not in frame:
                raise ExtrapolationUndeclared("missing entry_year at risk")
            entered = frame.loc[needs_year, "entry_year"]
            if not all(_whole(v) and v <= year for v in entered):
                raise ExtrapolationUndeclared("missing or invalid entry_year")
            duration[needs_year] = year - entered.to_numpy(dtype=float)

        risks = np.full(len(frame), np.nan)
        for lo, hi, label, abroad, start, end, q in self._cells:
            match = (
                (age >= lo)
                & (age <= hi)
                & (sex == label_codes.get(label, -1))
                & (foreign == abroad)
            )
            if abroad:
                match &= (duration >= start) & (duration <= end)
            risks[match] = q
        uncovered = np.flatnonzero(np.isnan(risks))
        if uncovered.size:
            i = uncovered[0]
            years = duration[i] if foreign[i] else None
            raise ExtrapolationUndeclared(
                f"no exit stratum for age={age[i]}, sex={labels[sex[i]]}, "
                f"foreign_born={foreign[i]}, years_since_entry={years}"
            )
        return risks, immigrant & (duration == 0)


@dataclass(frozen=True, slots=True)
class ExitUnitRule:
    """Choose individual draws or name the column that groups survivors."""

    unit_column: str | None
    source: ConventionSource

    def __post_init__(self) -> None:
        _require_source(self.source)
        column = self.unit_column
        if column is not None and not _label(column).strip():
            raise ExitUnitInvalid("name an exit unit column or supply None")

    def _codes(self, frame: pd.DataFrame) -> np.ndarray:
        column = self.unit_column
        if column is None:
            return np.arange(len(frame))
        if column not in frame or frame[column].isna().any():
            raise ExitUnitInvalid(f"missing unit in {column}")
        return pd.factorize(frame[column])[0]


@dataclass(frozen=True)
class ExitCategoryRule:
    """Map control components to categories and label survivors in ID order.

    A Series must keep the frame's ordered integer positions as its index.
    """

    components_by_category: Mapping[str, tuple[str, ...]]
    category_of: Callable[[pd.DataFrame, PeriodContext], Sequence[str]]
    source: ConventionSource

    def __post_init__(self) -> None:
        _require_source(self.source)
        if not callable(self.category_of) or not self.components_by_category:
            raise ExitCategoryInvalid("supply categories and a row rule")
        groups = {}
        for key, names in self.components_by_category.items():
            label = _label(key)
            if not label.strip() or label in groups:
                raise ExitCategoryInvalid("supply distinct category names")
            if not isinstance(names, tuple) or not names:
                raise ExitCategoryInvalid("supply a tuple of components")
            groups[label] = tuple(map(_label, names))
            if not all(name.strip() for name in groups[label]):
                raise ExitCategoryInvalid("name each category's components")
        object.__setattr__(
            self, "components_by_category", MappingProxyType(groups)
        )

    @classmethod
    def pooled(
        cls, components: Sequence[str], source: ConventionSource
    ) -> ExitCategoryRule:
        """Assign every survivor and component to one pooled category."""
        return cls(
            {"pooled": tuple(components)},
            lambda frame, context: ["pooled"] * len(frame),
            source,
        )


# Express every binary64 weight or probability in units of 2**-1074.
_ONE = 1 << 1074


def _ticks(value: float) -> int:
    n, d = value.as_integer_ratio()
    return n << (1075 - d.bit_length())


class _Cell(NamedTuple):
    risk: Fraction
    fractional: bool
    weight: int


def _linear_scale(cells: list[_Cell], goal: int) -> Fraction:
    """Remove capped terms in descending risk order until the root fits."""
    slope = sum(c.weight * c.risk for c in cells)
    for cell in reversed(cells[1:]):
        if goal * cell.risk <= slope:
            break
        goal -= cell.weight
        slope -= cell.weight * cell.risk
    return goal / slope


def _power_bound(x: Fraction, share: Decimal, ctx: Context) -> Fraction:
    """Bound x**share in the context's direction for 0 < x < 1.

    Division and multiplication round outwards. Decimal rounds sqrt,
    ln and exp to nearest, so step out one neighbour after each. All
    operations increase with their argument since the share is positive.
    """
    step = ctx.next_minus if ctx.rounding == ROUND_FLOOR else ctx.next_plus
    base = ctx.divide(Decimal(x.numerator), Decimal(x.denominator))
    if share == Decimal("0.5"):
        return Fraction(step(ctx.sqrt(base)))
    exponent = ctx.multiply(share, step(ctx.ln(base)))
    return Fraction(step(ctx.exp(exponent)))


def _bounds(cells, share, down, up, scale):
    """Subtract exactly before applying conventions.py:228–245."""
    lower, upper = [], []
    for risk, fractional, _ in cells:
        q = min(risk * scale, Fraction(1))
        if fractional and 0 < q < 1:
            lower.append(max(Fraction(0), 1 - _power_bound(1 - q, share, up)))
            upper.append(1 - _power_bound(1 - q, share, down))
        else:
            lower.append(q)
            upper.append(q)
    return lower, upper


def _mass(cells: list[_Cell], p: list[Fraction]) -> Fraction:
    return sum(c.weight * v for c, v in zip(cells, p, strict=True))


def _certify(cells, goal, lower, upper):
    """Intersect each interval with the target minus all other terms.

    Near a cap only one entrant cell may still span many floats. The
    remaining mass can pin it even if its annual survival is arbitrarily
    small. Across a rounding midpoint, rounding the interval centre costs
    at most half a step plus half the interval width.
    """
    excess = _mass(cells, upper) - goal
    deficit = goal - _mass(cells, lower)
    result = []
    for cell, lo, hi in zip(cells, lower, upper, strict=True):
        if cell.weight:
            lo, hi = max(lo, hi - excess / cell.weight), min(
                hi, lo + deficit / cell.weight
            )
        if float(lo) != float(hi) and (hi - lo) * 2**16 > math.ulp(float(lo)):
            return None
        result.append(float((lo + hi) / 2))
    return result


_PRECISIONS = (40, 80, 160, 320, 640, 1280)


def _fractional(cells, goal, share, low, high, slope):
    """Bisect exact scales, making only certified comparisons.

    The last positive-weight risk to cap contributes at least slope
    per unit scale throughout the bracket. If the target lies inside a
    trial's mass interval, that slope bounds the root's distance on both
    sides. Refine uncertain evaluations and refuse at the work limit.
    """
    precisions = iter(_PRECISIONS)
    digits = next(precisions)
    for _ in range(54):
        down = Context(prec=digits, rounding=ROUND_FLOOR)
        up = Context(prec=digits, rounding=ROUND_CEILING)
        bounds = partial(_bounds, cells, share, down, up)
        refine = low == high
        for _ in range(72):
            if refine:
                break
            mid = (low + high) / 2
            lower, upper = bounds(mid)
            left, right = _mass(cells, lower), _mass(cells, upper)
            if right < goal:
                low = mid
            elif left > goal:
                high = mid
            else:
                low = max(low, mid - (right - goal) / slope)
                high = min(high, mid + (goal - left) / slope)
                refine = True
        left, right = bounds(low), bounds(high)
        result = _certify(cells, goal, left[0], right[1])
        if result is not None:
            return result, (low + high) / 2
        # Continue bisecting at this precision if only scale uncertainty
        # remains. Otherwise improve the endpoint evaluations as well.
        if not refine and all(
            float(a) == float(b)
            for pair in (left, right)
            for a, b in zip(*pair, strict=True)
        ):
            continue
        digits = next(precisions, None)
        if digits is None:
            break
    raise ExitPrecisionUnavailable("cannot certify exit probabilities")


def _size(*inputs: Any) -> np.ndarray:
    """Return the probabilities of ``_scaled`` alone."""
    return _scaled(*inputs)[0]


def _scaled(
    category: str,
    target: float,
    weights: np.ndarray,
    risks: np.ndarray,
    entrants: np.ndarray,
    timing: ExitTimingConvention,
) -> tuple[np.ndarray, Fraction]:
    """Collapse equal risks and exposures before solving for the least scale.

    Return the probabilities and the scale behind them.
    """
    if not np.isfinite(risks).all() or (risks < 0).any() or (risks > 1).any():
        raise ExitBracketInvalid("invalid risk in scale bracket")
    if target == 0:
        return np.zeros_like(risks), Fraction(0)

    share = timing.entry_year_exit_share
    # The low bit marks a current arrival. Keys stay in risk order.
    distinct, codes = np.unique(risks, return_inverse=True)
    keys, index = np.unique(2 * codes + entrants, return_inverse=True)
    annual, arrived = distinct[keys // 2], keys % 2 == 1
    totals = [0] * len(keys)
    for i, w in zip(index.tolist(), weights.tolist(), strict=True):
        totals[i] += _ticks(w)
    goal = _ticks(target)
    # Cancel common factors before repeated rational products.
    unit = math.gcd(goal, *totals)
    goal //= unit
    cells = [
        _Cell(Fraction(float(r)), entered and share < 1, w // unit)
        for r, entered, w in zip(annual, arrived, totals, strict=True)
    ]
    positive = [c for c in cells if c.risk and c.weight]
    capacity = sum(c.weight for c in positive)
    if goal > capacity:
        raise ExitControlBeyondRiskSet(
            f"{category} cannot reach {target} persons after timing"
        )
    last = positive[0]
    low, high = Fraction(0), 1 / last.risk
    if goal == capacity:
        low = high
    elif not any(c.fractional for c in positive):
        low = high = _linear_scale(positive, goal)
    if any(c.fractional and c.risk for c in cells):
        slope = last.weight * last.risk
        if last.fractional:
            slope *= Fraction(share)
        values, low = _fractional(
            cells, goal, Decimal(share), low, high, slope
        )
    else:
        values = [float(min(1, low * c.risk)) for c in cells]
    return np.asarray(values)[index], low


def _unit_means(
    codes: np.ndarray, weights: np.ndarray, probabilities: np.ndarray
) -> np.ndarray:
    """Keep zero-weight people on the roster (engine/accounting.py:802–805).

    Splitting a member can change a weightless unit's plain mean because
    each copy counts once. Positive-mass units use weights instead.
    """
    means = np.empty(len(codes))
    means[codes] = probabilities
    mixed = np.zeros(len(codes), dtype=bool)
    mixed[codes[means[codes] != probabilities]] = True
    groups = {}
    for row in np.flatnonzero(mixed[codes]):
        i = codes[row]
        mass, exits, total, count = groups.get(i, (0, 0, 0, 0))
        w, p = _ticks(float(weights[row])), _ticks(float(probabilities[row]))
        groups[i] = mass + w, exits + w * p, total + p, count + 1
    for i, (mass, exits, total, count) in groups.items():
        means[i] = exits / (mass * _ONE) if mass else total / (count * _ONE)
    return means[codes]


def _target(controls: Mapping[str, float], names: tuple[str, ...]) -> float:
    """Convert the component sum to persons within binary64 range."""
    try:
        target = 1000 * math.fsum(controls[name] for name in names)
    except OverflowError as error:
        raise ExitPrecisionUnavailable("component sum overflowed") from error
    if not math.isfinite(target):
        raise ExitPrecisionUnavailable("outflow in persons overflowed")
    return target


def _expected(
    category: str, weights: np.ndarray, p: np.ndarray, target: float
) -> float:
    """Check the returned binary64 probabilities after unit averaging."""
    total = sum(
        _ticks(w) * _ticks(q)
        for w, q in zip(weights.tolist(), p.tolist(), strict=True)
    )
    goal = _ticks(target) * _ONE
    if abs(total - goal) * 10**12 > goal:
        raise ExitPrecisionUnavailable(
            f"{category} misses {target} persons by more than 1e-12 relative"
        )
    try:
        return total / (_ONE * _ONE)
    except OverflowError as error:
        raise ExitPrecisionUnavailable("expected exits overflowed") from error


@dataclass(frozen=True)
class AlignedExitLaw:
    """Match expected exits on the unaligned path (design §§3.1, 5.4)."""

    shape: ExitLawShape
    controls: ComponentControls
    units: ExitUnitRule
    categories: ExitCategoryRule
    timing: ExitTimingConvention

    def __post_init__(self) -> None:
        for value, kind in (
            (self.shape, ExitLawShape),
            (self.controls, ComponentControls),
            (self.units, ExitUnitRule),
            (self.categories, ExitCategoryRule),
            (self.timing, ExitTimingConvention),
        ):
            if not isinstance(value, kind):
                raise TypeError(f"an exit law needs {kind.__name__}")
        if self.controls.direction is not ControlDirection.OUTFLOW:
            raise ExitDirectionInvalid("exit controls must describe outflow")
        self.controls.require_universe(ControlUniverse.RESIDENT_ROSTER)
        groups = self.categories.components_by_category
        assigned = [name for names in groups.values() for name in names]
        if sorted(assigned) != list(self.controls.components()):
            raise ExitCategoryInvalid(
                "assign each control component exactly once"
            )

    def require_frozen(self) -> None:
        """Require every input's source to have reached its freeze (§8)."""
        for field in fields(AlignedExitLaw):
            item = getattr(self, field.name)
            item.source.require_frozen(
                ControlSourceUnavailable, type(item).__name__
            )

    def validate_empty_risk_set(self, context: PeriodContext) -> None:
        """Check availability and zero outflow even if nobody survived."""
        if any(self.controls.for_year(context.year).values()):
            raise ExitControlBeyondRiskSet(
                f"positive outflow with no survivors in {context.year}"
            )

    def _unit_codes(
        self, frame: pd.DataFrame, excluded: np.ndarray
    ) -> np.ndarray:
        """Keep unexposed entrants out of both family means and lead draws."""
        codes = self.units._codes(frame)
        if self.units.unit_column is not None and excluded.any():
            # Each excluded survivor gets its own zero-probability row.
            codes[excluded] = -1 - np.flatnonzero(excluded)
            codes = pd.factorize(codes)[0]
        return codes

    def exit_unit_leads(
        self, survivors: pd.DataFrame, context: PeriodContext
    ) -> np.ndarray:
        """Return the lowest eligible ordinal's ID or an excluded row's own."""
        ids = survivors["person_id"].to_numpy()
        if self.units.unit_column is None:
            return ids.copy()
        excluded = np.zeros(len(survivors), dtype=bool)
        if self.timing.entry_year_exit_share == 0:
            _, excluded = self.shape._risks(survivors, context.year)
        codes = self._unit_codes(survivors, excluded)
        leads = {}
        try:
            for code, person in zip(codes, ids, strict=True):
                ordinal = context.person_ordinals[person]
                if code not in leads or ordinal < leads[code][0]:
                    leads[code] = (ordinal, person)
        except KeyError as error:
            raise IdOrStreamCollision(
                "exit unit member lacks an ordinal"
            ) from error
        return np.asarray([leads[code][1] for code in codes], dtype=ids.dtype)

    def _solve(
        self, survivors: pd.DataFrame, context: PeriodContext
    ) -> tuple[np.ndarray, dict[str, float], np.ndarray]:
        """Return applied chances, expected exits and whole-year risks."""
        controls = self.controls.for_year(context.year)
        groups = self.categories.components_by_category
        # Give the category rule canonical rows even outside the harness.
        order = np.argsort(survivors["person_id"].to_numpy())
        frame = survivors.iloc[order].reset_index(drop=True)
        # Keep weights exact in binary64 (engine/accounting.py:609–650).
        column = frame.get("weight")
        if not isinstance(column, pd.Series):
            raise ExitWeightInvalid("supply one weight column")
        if column.dtype == np.float64:
            weights = column.to_numpy()
            if not np.isfinite(weights).all() or (weights < 0).any():
                raise ExitWeightInvalid("expected finite nonnegative weights")
        else:
            weights = np.fromiter(
                (_binary64(w, ExitWeightInvalid) for w in column), float
            )
        risks, entrants = self.shape._risks(frame, context.year)
        # A zero share removes current arrivals from the risk set before
        # sizing their relatives (design §5.4, conventions.py:207–211).
        excluded = entrants & (self.timing.entry_year_exit_share == 0)
        codes = self._unit_codes(frame, excluded)
        raw = self.categories.category_of(frame.copy(deep=True), context)
        if isinstance(raw, (str, Mapping)) or not (
            isinstance(raw, Sequence) or getattr(raw, "ndim", None) == 1
        ):
            raise ExitCategoryInvalid("supply one label per survivor")
        # Index.equals alone can equate Boolean keys with positions 0 and 1.
        if isinstance(raw, pd.Series) and (
            not pd.api.types.is_integer_dtype(raw.index.dtype)
            or not raw.index.equals(frame.index)
        ):
            raise ExitCategoryInvalid("keep the ordered integer index")
        positions = {label: i for i, label in enumerate(groups)}
        indices = np.fromiter((positions.get(_label(x), -1) for x in raw), int)
        if len(indices) != len(frame) or (indices < 0).any():
            raise ExitCategoryInvalid("need one declared label per survivor")
        by_unit = np.empty_like(indices)
        by_unit[codes] = indices
        if not np.array_equal(indices, by_unit[codes]):
            raise ExitUnitSplit("exit unit members must share a category")

        probabilities, annual = np.zeros(len(frame)), np.zeros(len(frame))
        targets = {k: _target(controls, names) for k, names in groups.items()}
        for i, (category, target) in enumerate(targets.items()):
            selected = (indices == i) & ~excluded
            probabilities[selected], scale = _scaled(
                category,
                target,
                weights[selected],
                risks[selected],
                entrants[selected],
                self.timing,
            )
            # People whose share is zero have a whole-year risk all the same.
            members = indices == i
            distinct, at = np.unique(risks[members], return_inverse=True)
            annual[members] = np.array(
                [float(min(1, scale * Fraction(float(r)))) for r in distinct]
            )[at]
        if self.units.unit_column is not None:
            probabilities = _unit_means(codes, weights, probabilities)
        expected = {}
        for i, (category, target) in enumerate(targets.items()):
            selected = indices == i
            expected[category] = _expected(
                category, weights[selected], probabilities[selected], target
            )
        result = np.empty_like(probabilities)
        result[order] = probabilities
        whole_year = np.empty_like(annual)
        whole_year[order] = annual
        return result, expected, whole_year

    def __call__(
        self, survivors: pd.DataFrame, context: PeriodContext
    ) -> np.ndarray:
        """Return each survivor's unit probability in survivor order."""
        return self._solve(survivors, context)[0]

    def annual_risk(
        self, survivors: pd.DataFrame, context: PeriodContext
    ) -> np.ndarray:
        """Return each survivor's own scaled risk for a whole year.

        This is ``min(1, scale * risk)``, before a current arrival's share
        of the year is applied and before a unit's members are averaged. A
        schedule applies the share itself, so hand it this risk and never
        the probability that ``__call__`` returns.
        """
        return self._solve(survivors, context)[2]

    @property
    def sources(self) -> dict[str, dict[str, str]]:
        """Name each input's source and how far it has been admitted."""
        inputs = {
            field.name: getattr(self, field.name).source
            for field in fields(AlignedExitLaw)
        }
        return {
            name: {"record": source.record, "status": source.status.value}
            for name, source in inputs.items()
        }

    def expected_exits(
        self, survivors: pd.DataFrame, context: PeriodContext
    ) -> Mapping[str, float]:
        """Sum the returned probabilities at fixed weights, in persons."""
        return self._solve(survivors, context)[1]
