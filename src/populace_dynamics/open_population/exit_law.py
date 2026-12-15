"""Size OP4 emigration probabilities on mortality survivors.

Implement ``docs/design/open_population.md`` §§3.1, 3.2, 5.4, 7, 8 and 10
under ruling d1925. The sealed loop appends entrants before mortality and
ages survivors afterward (``engine/loop.py:271–307``). Use age as it stands
in the mortality slot for the year about to close. The entrant frame carries
the activation year and kind separately from nativity
(``engine/entrant_schedule.py:299–320``).

This is the unaligned law. It matches outflows in expectation and leaves
weights fixed. OP6 selects whole units against realized targets. Composition
stays report-only under EMIGRATION_UNIDENTIFIED (§8).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from itertools import chain
from numbers import Real
from sys import float_info
from types import MappingProxyType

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
    """Refuse invalid risks or a search that cannot bracket the target."""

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


def _named(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _nonnegative(value: object) -> bool:
    return (
        isinstance(value, Real)
        and not isinstance(value, (bool, np.bool_))
        and math.isfinite(value)
        and value >= 0
    )


def _whole(value: object) -> bool:
    return _nonnegative(value) and value == int(value)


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
            if not _interval(lo, hi) or not _named(sex):
                raise ExitShapeInvalid("invalid age interval or sex")
            if not isinstance(foreign, (bool, np.bool_)):
                raise ExitShapeInvalid("foreign_born must be boolean")
            if foreign:
                if not _interval(start, end):
                    raise ExitShapeInvalid("invalid years since entry")
            elif not (pd.isna(start) and pd.isna(end)):
                raise ExitShapeInvalid("native duration bounds must be null")
            if not _nonnegative(q) or q > 1:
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
            cells.append(
                (
                    int(lo),
                    int(hi),
                    str(sex),
                    bool(foreign),
                    int(start) if foreign else None,
                    int(end) if foreign else None,
                    float(q),
                )
            )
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
        sex = frame["sex"].to_numpy()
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
                & (sex == label)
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
                f"no exit stratum for age={age[i]}, sex={sex[i]}, "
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
        if self.unit_column is not None and not _named(self.unit_column):
            raise ExitUnitInvalid("name an exit unit column or supply None")

    def _codes(self, frame: pd.DataFrame) -> np.ndarray:
        if self.unit_column is None:
            return np.arange(len(frame))
        if (
            self.unit_column not in frame
            or frame[self.unit_column].isna().any()
        ):
            raise ExitUnitInvalid(f"missing unit in {self.unit_column}")
        return pd.factorize(frame[self.unit_column])[0]


@dataclass(frozen=True)
class ExitCategoryRule:
    """Map control components to categories and label survivors in ID order."""

    components_by_category: Mapping[str, tuple[str, ...]]
    category_of: Callable[[pd.DataFrame, PeriodContext], Sequence[str]]
    source: ConventionSource

    def __post_init__(self) -> None:
        _require_source(self.source)
        if not callable(self.category_of) or not self.components_by_category:
            raise ExitCategoryInvalid("supply categories and a row rule")
        groups = dict(self.components_by_category)
        for label, names in groups.items():
            if not (
                _named(label)
                and isinstance(names, tuple)
                and names
                and all(_named(name) for name in names)
            ):
                raise ExitCategoryInvalid(
                    "name each category and its components"
                )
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


class _WeightedExits:
    """Normalize before multiplying and preserve signed residuals.

    Reserve one bit per doubling of the roster size and two more for
    differences of residuals. If this would force a nonzero input into
    the subnormal range, use exact binary fractions for that category.
    """

    def __init__(self, weights: np.ndarray, target: float) -> None:
        largest = max(target, weights.max(initial=0.0))
        shift = 1022 - len(weights).bit_length() - math.frexp(largest)[1]
        smallest = weights[weights > 0].min(initial=target or math.inf)
        self.exact = math.ldexp(smallest, shift) < float_info.min
        if self.exact:
            self.shift = 0
            self.weights = tuple(Fraction(float(w)) for w in weights)
            self.goal = Fraction(target)
        else:
            self.shift = shift
            self.weights = np.ldexp(weights, shift)
            self.goal = math.ldexp(target, shift)

    def total(
        self, p: np.ndarray, *, subtract_target: bool
    ) -> float | Fraction:
        """Include the negative target before rounding any category total."""
        offset = -self.goal if subtract_target else 0
        if self.exact:
            return sum(
                (
                    w * Fraction(float(q))
                    for w, q in zip(self.weights, p, strict=True)
                ),
                offset,
            )
        return math.fsum(chain((offset,), self.weights * p))


def _expose(
    scale: Fraction,
    risks: list[Fraction],
    index: np.ndarray,
    entrants: np.ndarray,
    timing: ExitTimingConvention,
) -> np.ndarray:
    """Evaluate one scale, keeping exact distances to distinct caps.

    Each table risk is a binary fraction. Multiply once per distinct risk
    and subtract before rounding. Near one, even a single lost bit can
    materially change a fractional exposure (conventions.py:228–245).
    """
    annual = [min(risk * scale, 1) for risk in risks]
    p = np.asarray(annual, dtype=float)[index]
    if not entrants.any():
        return p

    # The shared log1p calculation preserves small annual risks. Near a
    # cap, take the log of the exact product's survival distance instead.
    share = timing.entry_year_exit_share
    ordinary = entrants
    if 0 < share < 1:
        near = np.array([0.5 < q < 1 for q in annual], dtype=bool)
        timed = np.zeros(len(annual))
        for i in np.flatnonzero(near):
            survival = float(1 - annual[i])
            timed[i] = -math.expm1(share * math.log(survival))
        refine = entrants & near[index]
        p[refine] = timed[index[refine]]
        ordinary = entrants & ~refine
    if ordinary.any():
        p[ordinary] = timing.entry_year_probability(p[ordinary])
    return p


def _size(
    category: str,
    target: float,
    weights: np.ndarray,
    risks: np.ndarray,
    entrants: np.ndarray,
    timing: ExitTimingConvention,
) -> np.ndarray:
    """Bisect the common scale before taking unit means.

    Each unit's weight times its mean is its members' weighted sum. Sum
    directly here so each bisection step can skip grouping.

    At 2**-1075 even risk one rounds to zero. At 2**1074 the smallest
    positive binary64 risk reaches one. At most 12 exponent bisections
    leave a factor of two, followed by at most 128 scale bisections.
    """
    if not np.isfinite(risks).all() or (risks < 0).any() or (risks > 1).any():
        raise ExitBracketInvalid("invalid risk in scale bracket")
    if target == 0:
        return np.zeros_like(risks)

    mass = _WeightedExits(weights, target)
    distinct, index = np.unique(risks, return_inverse=True)
    original = [Fraction(float(q)) for q in distinct]

    def evaluate(scale: Fraction) -> np.ndarray:
        return _expose(scale, original, index, entrants, timing)

    limit = (risks > 0).astype(float)
    if entrants.any():
        limit[entrants] = timing.entry_year_probability(limit[entrants])

    def residual(p: np.ndarray) -> float | Fraction:
        if not np.isfinite(p).all():
            raise ExitBracketInvalid("nonfinite bracket probabilities")
        return mass.total(p, subtract_target=True)

    capacity = residual(limit)
    if capacity < 0:
        raise ExitControlBeyondRiskSet(
            f"{category} cannot reach {target} persons after timing"
        )
    if capacity == 0:
        return limit

    lo, hi = -1075, 1074
    while hi - lo > 1:
        exponent = (lo + hi) // 2
        trial = evaluate(Fraction(2) ** exponent)
        gap = residual(trial)
        if gap == 0:
            return trial
        if gap < 0:
            lo = exponent
        else:
            hi = exponent
    low, high = Fraction(2) ** lo, Fraction(2) ** hi
    left, right = evaluate(low), evaluate(high)
    lower, upper = residual(left), residual(right)
    if not lower < 0 < upper:
        raise ExitBracketInvalid("scale search stalled outside the target")
    for _ in range(128):
        middle = (low + high) / 2
        probabilities = evaluate(middle)
        gap = residual(probabilities)
        if gap == 0:
            return probabilities
        if gap < 0:
            low, left, lower = middle, probabilities, gap
        else:
            high, right, upper = middle, probabilities, gap

    # Distinct positive binary64 risks differ by at least 2**-53
    # relatively. At 128 bits only entrants at one and the same cap
    # can still vary materially, even for shares close to zero.
    return left + (right - left) * float(-lower / (upper - lower))


def _unit_means(
    codes: np.ndarray, weights: np.ndarray, probabilities: np.ndarray
) -> np.ndarray:
    """Keep zero-weight people on the roster (engine/accounting.py:802–805)."""
    # Grouped floating-point sums compensate for lost low bits when one
    # member outweighs many others. Codes are dense and start at zero.
    largest = np.zeros(len(codes))
    np.maximum.at(largest, codes, weights)
    shift = 1022 - len(codes).bit_length() - np.frexp(largest)[1]
    weights = np.ldexp(weights, shift[codes])
    grouped = pd.DataFrame(
        {
            "weight": weights,
            "exits": weights * probabilities,
            "p": probabilities,
        }
    ).groupby(codes)
    totals = grouped.sum()
    # An all-zero unit contributes nothing at any scale. Use the limit
    # as equal positive weights vanish, retaining singleton probabilities.
    means = totals["exits"] / totals["weight"]
    return means.fillna(grouped["p"].mean()).to_numpy()[codes]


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
    mass = _WeightedExits(weights, target)
    residual = mass.total(p, subtract_target=True)
    if abs(residual) > mass.goal / 10**12:
        raise ExitPrecisionUnavailable(
            f"{category} misses {target} persons by more than 1e-12 relative"
        )
    try:
        return math.ldexp(mass.total(p, subtract_target=False), -mass.shift)
    except OverflowError as error:
        raise ExitPrecisionUnavailable("expected exits overflowed") from error


@dataclass(frozen=True)
class AlignedExitLaw:
    """Match expected exits on the unaligned path (design §§3.1, 5.4).

    Require exact zeros and a relative error of at most 1e-12 in each
    category after timing and unit averaging.
    """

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
        assigned = [
            name
            for names in self.categories.components_by_category.values()
            for name in names
        ]
        if sorted(assigned) != list(self.controls.components()):
            raise ExitCategoryInvalid(
                "assign each control component exactly once"
            )

    def require_frozen(self) -> None:
        """Require every input's source to have reached its freeze (§8)."""
        for item in (
            self.shape,
            self.controls,
            self.units,
            self.categories,
            self.timing,
        ):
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
    ) -> tuple[np.ndarray, dict[str, float]]:
        controls = self.controls.for_year(context.year)
        groups = self.categories.components_by_category
        # Sum in a stable order even for direct calls outside the harness.
        order = np.argsort(survivors["person_id"].to_numpy())
        frame = survivors.iloc[order].reset_index(drop=True)
        if "weight" not in frame or not all(
            _nonnegative(w) for w in frame["weight"]
        ):
            raise ExitWeightInvalid("expected finite nonnegative weights")
        weights = frame["weight"].to_numpy(dtype=float)
        risks, entrants = self.shape._risks(frame, context.year)
        # A zero share removes current arrivals from the risk set before
        # sizing their relatives (design §5.4, conventions.py:207–211).
        excluded = entrants & (self.timing.entry_year_exit_share == 0)
        codes = self._unit_codes(frame, excluded)
        raw = self.categories.category_of(frame.copy(deep=True), context)
        labels = np.asarray(raw, dtype=object)
        if labels.shape != (len(frame),) or not all(
            _named(label) and label in groups for label in labels
        ):
            raise ExitCategoryInvalid(
                "supply one declared category per survivor"
            )
        by_unit = np.empty(len(frame), dtype=object)
        by_unit[codes] = labels
        if not np.array_equal(labels, by_unit[codes]):
            raise ExitUnitSplit(
                "members of an exit unit must share a category"
            )

        probabilities = np.zeros(len(frame))
        targets = {
            category: _target(controls, names)
            for category, names in groups.items()
        }
        for category, target in targets.items():
            selected = (labels == category) & ~excluded
            probabilities[selected] = _size(
                category,
                target,
                weights[selected],
                risks[selected],
                entrants[selected],
                self.timing,
            )
        if self.units.unit_column is not None:
            probabilities = _unit_means(codes, weights, probabilities)
        expected = {}
        for category, target in targets.items():
            selected = labels == category
            expected[category] = _expected(
                category, weights[selected], probabilities[selected], target
            )
        result = np.empty_like(probabilities)
        result[order] = probabilities
        return result, expected

    def __call__(
        self, survivors: pd.DataFrame, context: PeriodContext
    ) -> np.ndarray:
        """Return each survivor's unit probability in survivor order."""
        return self._solve(survivors, context)[0]

    def expected_exits(
        self, survivors: pd.DataFrame, context: PeriodContext
    ) -> Mapping[str, float]:
        """Sum the returned probabilities at fixed weights, in persons."""
        return self._solve(survivors, context)[1]
