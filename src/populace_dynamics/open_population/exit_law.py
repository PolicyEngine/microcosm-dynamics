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
from numbers import Real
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


@dataclass(frozen=True)
class ExitLawShape:
    """Declare inclusive whole-year cells and null durations for natives."""

    table: pd.DataFrame
    source: ConventionSource

    def __post_init__(self) -> None:
        _require_source(self.source)
        if (
            not isinstance(self.table, pd.DataFrame)
            or self.table.empty
            or not self.table.columns.is_unique
            or set(self.table) != set(_COLUMNS)
        ):
            raise ExitShapeInvalid(
                f"expected a nonempty table with {_COLUMNS}"
            )
        table = self.table[_COLUMNS].copy(deep=True)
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
        object.__setattr__(self, "table", table)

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
        for lo, hi, label, abroad, start, end, q in self.table.itertuples(
            index=False, name=None
        ):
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
    """Map control components to categories and label survivors in row order."""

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


def _refine_exposure(
    left: np.ndarray,
    right: np.ndarray,
    expose: Callable[[np.ndarray], np.ndarray],
    weights: np.ndarray,
    target: float,
) -> np.ndarray:
    """Bisect the remaining annual risk when adjacent scales straddle a cap.

    A fractional exposure can magnify one last bit of annual probability
    into a material difference. Work conditionally on surviving the lower
    risk. Under the shared constant-hazard convention (conventions.py:228–230)
    successive exposures multiply survival probabilities. This lets us
    halve the remaining interval even when the annual midpoint rounds to 1.
    """
    remaining = np.divide(
        right - left, 1 - left, out=np.zeros_like(left), where=left < 1
    )
    low, high = expose(left), expose(right)
    for _ in range(53):
        middle = low + (1 - low) * expose(remaining / 2)
        total = math.fsum(weights * middle)
        if abs(total - target) <= 1e-13 * target:
            return middle
        if total < target:
            low = middle
            remaining /= 2 - remaining
        else:
            high = middle
            remaining /= 2

    # After another binary64 significand of bisection, only the common
    # jump at annual risk 1 can remain material. Share its residual pro rata.
    lower = math.fsum(weights * low)
    upper = math.fsum(weights * high)
    return low + (high - low) * ((target - lower) / (upper - lower))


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
    """
    if target == 0:
        return np.zeros_like(risks)

    has_entries = entrants.any()

    def expose(annual: np.ndarray) -> np.ndarray:
        if has_entries:
            annual[entrants] = timing.entry_year_probability(annual[entrants])
        return annual

    limit = expose((risks > 0).astype(float))
    maximum = math.fsum(weights * limit)
    if target > maximum:
        raise ExitControlBeyondRiskSet(
            f"{category} needs {target} persons but can reach only {maximum}"
        )
    if target == maximum:
        return limit

    # Double the upper scale in the products themselves. Keeping up to
    # twice the cap preserves the entire next half-interval and lets even
    # subnormal risks reach the cap without overflowing the scale.
    low, high = 0.0, 1.0
    upper = risks
    while True:
        capped = expose(np.minimum(1.0, upper))
        total = math.fsum(weights * capped)
        if total == target:
            return capped
        if total > target:
            break
        low = 0.5
        upper = np.minimum(2.0, 2.0 * upper)

    while True:
        middle = (low + high) / 2
        if middle == low or middle == high:
            return _refine_exposure(
                np.minimum(1.0, low * upper),
                np.minimum(1.0, high * upper),
                expose,
                weights,
                target,
            )
        probabilities = expose(np.minimum(1.0, middle * upper))
        total = math.fsum(weights * probabilities)
        if abs(total - target) <= 1e-13 * target:
            return probabilities
        if total < target:
            low = middle
        else:
            high = middle


def _unit_means(
    codes: np.ndarray, weights: np.ndarray, probabilities: np.ndarray
) -> np.ndarray:
    """Keep zero-weight people on the roster (engine/accounting.py:802–805)."""
    # Grouped floating-point sums compensate for lost low bits when one
    # member outweighs many others. Codes are dense and start at zero.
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


@dataclass(frozen=True)
class AlignedExitLaw:
    """Match expected exits by category on the unaligned path (§§3.1, 5.4)."""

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

    def exit_unit_leads(
        self, survivors: pd.DataFrame, context: PeriodContext
    ) -> np.ndarray:
        """Return the lowest-ordinal surviving member's ID for each row."""
        ids = survivors["person_id"].to_numpy()
        if self.units.unit_column is None:
            return ids.copy()
        codes = self.units._codes(survivors)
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
        frame = survivors.iloc[order]
        if "weight" not in frame or not all(
            _nonnegative(w) for w in frame["weight"]
        ):
            raise ExitWeightInvalid("expected finite nonnegative weights")
        weights = frame["weight"].to_numpy(dtype=float)
        risks, entrants = self.shape._risks(frame, context.year)
        codes = self.units._codes(frame)
        raw = self.categories.category_of(survivors.copy(deep=True), context)
        labels = np.asarray(raw, dtype=object)
        if labels.shape != (len(frame),) or not all(
            _named(label) and label in groups for label in labels
        ):
            raise ExitCategoryInvalid(
                "supply one declared category per survivor"
            )
        labels = labels[order]
        by_unit = np.empty(len(frame), dtype=object)
        by_unit[codes] = labels
        if not np.array_equal(labels, by_unit[codes]):
            raise ExitUnitSplit(
                "members of an exit unit must share a category"
            )

        probabilities = np.empty(len(frame))
        for category, components in groups.items():
            target = 1000 * math.fsum(controls[name] for name in components)
            selected = labels == category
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
        weighted = weights * probabilities
        expected = {
            category: math.fsum(weighted[labels == category])
            for category in groups
        }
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
