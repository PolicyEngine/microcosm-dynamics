"""Apply maternal fertility to the live roster and carry parity forward.

Follow docs/design/open_population.md:162,361,446–448,453,469–470,481.
Use engine/marital.py:338–402 for the lookup and event schema. Carry each
registered seed and prior births forward across years.

Roster contract
---------------
Use unique string labels and scalar cells (pandas.api.types.is_scalar).
Require distinct, nonmissing int64 or Int64 person IDs unless there are no
rows (engine/accounting.py:565–572). The fertility marker accepts only Python
or NumPy booleans and missing values. Only True excludes someone.

Keep parity, birth_order and parent_person_id as nullable Int64 on every
return when present. Accept int64 and object storage with exact integers or
missing cells. Counts must be nonnegative. Refuse floats even if they look
integral because a previous join may already have rounded them. Columns
without rows may start with any storage.
The loop joins scheduled entrants before fertility (engine/loop.py:271–286,
317–322), so start with nullable columns for the first join. ParitySeed.seed
supplies nullable parity and leaves omitted people missing.

Materializer contract
---------------------
Replacement draws and the materializer see read-only person ordinals and
share the run allocator. Call the materializer once per year with the updated
frame, births, context, marital state and generator, even without births.
The packet leaves the generator untouched. The materializer may
reorder rows and promote storage. It must return each incumbent once with
every value unchanged after the parity increment. In each new column an
incumbent's cell must be missing or a Python or NumPy False. Numeric zero
fails this test. Only BirthEntryAdapter adds entry_kind and entry_year
(open_population/births.py:91–104).

Pair ascending child IDs with events in mother-ID order. Check each child's
mother and birth year, age zero and maternal weight, household and start
weight where present, and the event order if supplied. Newborn parity must
be missing or integer zero (docs/design/open_population.md:80,447–448).
Propagate the materializer's own OpenPopulationError unchanged.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from numbers import Real
from types import MappingProxyType
from typing import Protocol

import numpy as np
import pandas as pd

from populace_dynamics.engine.entrant_schedule import ENTRY_KIND_COLUMN
from populace_dynamics.engine.loop import MaritalStepResult, PeriodContext
from populace_dynamics.engine.rng import ProjectionModule
from populace_dynamics.models.family_transitions.components.fertility import (
    FERTILITY_AGE_HI,
    FERTILITY_AGE_LO,
    build_fertility_lookup,
    fertility_probabilities,
)
from populace_dynamics.open_population.conventions import (
    BIRTH_ORDER_COLUMN,
    LIVE_FERTILITY_STREAM_TAG,
    OUT_OF_DOMAIN_COLUMNS,
    PARITY_COLUMN,
    ConventionSource,
)
from populace_dynamics.open_population.errors import (
    AccountingIdentityError,
    ExtrapolationUndeclared,
    IdOrStreamCollision,
    OpenPopulationError,
)

PARITY_SEED_METHODS = frozenset(
    {"own_children_in_household", "cps_june_children_ever_born"}
)


class ParitySeedMissing(OpenPopulationError):
    """Refuse absent, invalid or unfrozen parity information."""

    code = "PARITY_SEED_MISSING"


class BirthDecadeRuleInvalid(OpenPopulationError):
    """Refuse a malformed birth-decade convention."""

    code = "BIRTH_DECADE_RULE_INVALID"


class FertilityInputInvalid(OpenPopulationError):
    """Refuse malformed roster fields, a fit or a delegated callable."""

    code = "FERTILITY_INPUT_INVALID"


class FertilityDrawInvalid(OpenPopulationError):
    """Refuse replacement draws that are not one uniform per woman."""

    code = "FERTILITY_DRAW_INVALID"


def _integer(value: object) -> bool:
    """NumPy also registers durations as integers. Check the scalar kind."""
    return type(value) is int or (
        isinstance(value, np.integer) and value.dtype.kind in "iu"
    )


def _real(value: object) -> bool:
    """Keep durations and booleans out of real-valued fields."""
    if isinstance(value, np.generic):
        return value.dtype.kind in "iuf"
    return isinstance(value, Real) and not isinstance(value, bool)


_SIGNED_64 = (np.dtype("int64"), pd.Int64Dtype())
_MARKER = OUT_OF_DOMAIN_COLUMNS["fertility"]
_BOOLEAN = (bool, np.bool_)
_CALLBACK_ERRORS = (
    ArithmeticError,
    AttributeError,
    LookupError,
    TypeError,
    ValueError,
)


def _validate_roster(frame: pd.DataFrame) -> np.ndarray:
    """Validate labels, cells and markers and return distinct signed IDs."""
    if not isinstance(frame, pd.DataFrame):
        raise FertilityInputInvalid("fertility needs a roster with person_id")
    if not all(isinstance(name, str) for name in frame.columns):
        raise FertilityInputInvalid("roster columns need string labels")
    if not frame.columns.is_unique:
        duplicates = frame.columns[frame.columns.duplicated()]
        if "person_id" in duplicates:
            raise IdOrStreamCollision("duplicate person_id columns")
        raise FertilityInputInvalid(f"duplicate {duplicates[0]} columns")
    if "person_id" not in frame:
        raise IdOrStreamCollision("missing person_id column")
    ids = frame["person_id"]
    if ids.empty:
        return np.empty(0, dtype=np.int64)
    for name, series in frame.items():
        for row, value in enumerate(series):
            if not pd.api.types.is_scalar(value):
                raise FertilityInputInvalid(
                    f"person_id {ids.iat[row]} needs a scalar in {name}"
                )
            if name == _MARKER and not (
                isinstance(value, _BOOLEAN) or pd.isna(value)
            ):
                raise FertilityInputInvalid(
                    f"person_id {ids.iat[row]} needs a boolean or missing {name}"
                )
    if ids.dtype not in _SIGNED_64 or ids.isna().any():
        raise IdOrStreamCollision("person_id needs nonmissing int64 or Int64")
    repeated = ids.duplicated()
    if repeated.any():
        raise IdOrStreamCollision(
            f"duplicate person_id {ids[repeated].iat[0]}"
        )
    return ids.to_numpy(dtype=np.int64)


def _count(value: object) -> bool:
    """Accept only exact counts that fit persistent storage."""
    return _integer(value) and 0 <= int(value) <= np.iinfo(np.int64).max


def _normalize_storage(frame: pd.DataFrame, ids: np.ndarray) -> None:
    """Validate exact counts and links before casting to nullable storage."""
    for name in (PARITY_COLUMN, BIRTH_ORDER_COLUMN, "parent_person_id"):
        if name not in frame:
            continue
        values = frame[name]
        link = name == "parent_person_id"
        refusal = (
            ParitySeedMissing
            if name == PARITY_COLUMN
            else FertilityInputInvalid
        )
        exact = (*_SIGNED_64, np.dtype("object"))
        if len(values) and values.dtype not in exact:
            label = "parent_person_id child links" if link else name
            raise refusal(f"{label} storage must be int64, Int64 or object")
        minimum = -(2**63) if link else 0
        for person, value in zip(ids, values, strict=True):
            if not pd.isna(value) and not (
                _integer(value) and minimum <= int(value) < 2**63
            ):
                raise refusal(f"person_id {person} has invalid {name}")
        if values.dtype != pd.Int64Dtype():
            frame[name] = pd.array(
                [pd.NA if pd.isna(v) else int(v) for v in values],
                dtype="Int64",
            )


def _parities(values: list[object]) -> np.ndarray:
    """Read uncapped counts without coercing missing values into zero."""
    if not all(_count(value) for value in values):
        raise ParitySeedMissing("parity must be a non-negative int64 integer")
    return np.asarray(values, dtype=np.int64)


@dataclass(frozen=True)
class ParitySeed:
    """Label and apply a caller-supplied parity mapping (design §3.1)."""

    parity: Mapping[int, int]
    method: str
    source: ConventionSource

    def __post_init__(self) -> None:
        if (
            type(self.method) is not str
            or self.method not in PARITY_SEED_METHODS
        ):
            raise ParitySeedMissing("parity needs a named seed method")
        if type(self.source) is not ConventionSource:
            raise ParitySeedMissing("parity needs a ConventionSource")
        if not isinstance(self.parity, Mapping):
            raise ParitySeedMissing(
                "parity seeds must map person IDs to counts"
            )
        rows = dict(self.parity)
        if any(not _integer(person_id) for person_id in rows):
            raise ParitySeedMissing("seed person IDs must be integers")
        _parities(list(rows.values()))
        object.__setattr__(self, "parity", MappingProxyType(rows))

    def seed(self, frame: pd.DataFrame) -> pd.DataFrame:
        """Initialize parity without adding IDs or filling omitted people."""
        ids = _validate_roster(frame)
        if set(self.parity) - set(ids):
            raise ParitySeedMissing("a seeded person ID is off the roster")
        out = frame.copy()
        out[PARITY_COLUMN] = pd.array(
            [self.parity.get(int(person_id), pd.NA) for person_id in ids],
            dtype="Int64",
        )
        return out

    def require_frozen(self) -> None:
        """Refuse a seed whose source has not reached its freeze."""
        self.source.require_frozen(ParitySeedMissing, "the parity seed")


@dataclass(frozen=True, slots=True)
class BirthDecadeRule:
    """Declare how a caller treats cohorts outside the fit (design §8)."""

    kind: str
    source: ConventionSource
    continuation_decade: int | None = None

    def __post_init__(self) -> None:
        if type(self.kind) is not str or self.kind not in {
            "refuse",
            "continue_from",
            "zero_outside_fit",
        }:
            raise BirthDecadeRuleInvalid("unknown birth-decade rule")
        if type(self.source) is not ConventionSource:
            raise BirthDecadeRuleInvalid(
                "a decade rule needs a ConventionSource"
            )
        if self.kind == "continue_from":
            if not _integer(self.continuation_decade):
                raise BirthDecadeRuleInvalid(
                    "continuation needs an integer decade"
                )
        elif self.continuation_decade is not None:
            raise BirthDecadeRuleInvalid("only continuation names a decade")


class FertilityComponents(Protocol):
    """Expose only the fitted fertility table this step consumes."""

    fertility: dict[tuple[int, int, int], float]


Materializer = Callable[
    [
        pd.DataFrame,
        pd.DataFrame,
        PeriodContext,
        MaritalStepResult,
        np.random.Generator,
    ],
    pd.DataFrame,
]

Uniform = float | np.float64
Draws = np.ndarray | list[Uniform] | tuple[Uniform, ...]


def _result_ids(result: pd.DataFrame, reference: int | str) -> np.ndarray:
    """Report storage errors at the materializer boundary this year."""
    try:
        ids = _validate_roster(result)
        _normalize_storage(result, ids)
        return ids
    except OpenPopulationError as error:
        raise AccountingIdentityError(
            f"materializer for person_id {reference} returned invalid storage: {error}"
        ) from error


def _number(value: object) -> object:
    # NumPy can promote a mixed comparison to float and lose an odd ID.
    if isinstance(value, np.generic) and value.dtype.kind in "iuf":
        return value.item()
    return value


def _same_value(expected: object, actual: object) -> bool:
    """Compare missingness and exact values across nullable representations."""
    if expected is actual:
        return True
    if pd.isna(expected) or pd.isna(actual):
        return pd.isna(expected) and pd.isna(actual)
    if isinstance(expected, _BOOLEAN) != isinstance(actual, _BOOLEAN):
        return False
    if _real(expected) != _real(actual):
        return False
    try:
        return bool(_number(expected) == _number(actual))
    except (TypeError, ValueError, ArithmeticError):
        return False


@dataclass(frozen=True)
class _Birth:
    mother: int
    year: int
    order: int


def _check_field(
    person: int, name: str, expected: object, actual: object
) -> None:
    if not _same_value(expected, actual):
        raise AccountingIdentityError(
            f"person_id {person} has inconsistent {name}"
        )


def _check_children(
    result: pd.DataFrame,
    positions: dict[int, int],
    incumbents: dict[str, list[object]],
    parents: dict[int, int],
    events: list[_Birth],
) -> None:
    """Pair increasing child IDs with events in mother order."""
    children = sorted(positions.keys() - parents.keys())
    if len(children) != len(events):
        if len(children) > len(events):
            problem = f"unexpected child person_id {children[len(events)]}"
        else:
            problem = (
                f"missing child for person_id {events[len(children)].mother}"
            )
        raise AccountingIdentityError(problem)
    for child, event in zip(children, events, strict=True):
        row = positions[child]
        expected: dict[str, object] = {
            "parent_person_id": event.mother,
            "birth_year": event.year,
        }
        if "age" in incumbents:
            expected["age"] = 0
        for name in ("weight", "household_id", "start_weight"):
            if name in incumbents:
                expected[name] = incumbents[name][parents[event.mother]]
        if BIRTH_ORDER_COLUMN in result:
            expected[BIRTH_ORDER_COLUMN] = event.order
        for name, value in expected.items():
            if name not in result:
                raise AccountingIdentityError(
                    f"person_id {child} lacks {name}"
                )
            _check_field(child, name, value, result[name].iat[row])
        if PARITY_COLUMN in result:
            count = result[PARITY_COLUMN].iat[row]
            if not pd.isna(count) and count != 0:
                raise AccountingIdentityError(
                    f"person_id {child} has invalid {PARITY_COLUMN}"
                )


def _snapshot(
    frame: pd.DataFrame, updated: pd.DataFrame, events: list[_Birth]
) -> dict[str, list[object]]:
    """Keep independent columns of scalars before delegating the append."""
    columns = {name: series.tolist() for name, series in updated.items()}
    mothers = {event.mother for event in events}
    if PARITY_COLUMN in frame:
        for person, value, actual in zip(
            columns["person_id"],
            frame[PARITY_COLUMN],
            columns[PARITY_COLUMN],
            strict=True,
        ):
            expected = int(value) + 1 if person in mothers else value
            _check_field(person, PARITY_COLUMN, expected, actual)
    return columns


def _check_materialization(
    result: pd.DataFrame,
    incumbents: dict[str, list[object]],
    events: list[_Birth],
) -> None:
    """Compare every supplied field by ID, including in birthless years."""
    parents = {
        int(person): i for i, person in enumerate(incumbents["person_id"])
    }
    reference = next(iter(parents), "unknown")
    returned = _result_ids(result, reference)
    positions = {int(person): i for i, person in enumerate(returned)}
    for person in parents:
        if person not in positions:
            raise AccountingIdentityError(
                f"missing incumbent person_id {person}"
            )
    for name in incumbents:
        if name not in result:
            raise AccountingIdentityError(
                f"person_id {reference} lacks {name}"
            )
    for name, series in result.items():
        expected = incumbents.get(name)
        if expected is None and name in (ENTRY_KIND_COLUMN, "entry_year"):
            raise AccountingIdentityError(
                f"materializer for person_id {reference} added reserved {name}"
            )
        actual = series.tolist()
        for person, i in parents.items():
            value = actual[positions[person]]
            if expected is not None:
                _check_field(person, name, expected[i], value)
            elif not (
                pd.isna(value) or (isinstance(value, _BOOLEAN) and not value)
            ):
                raise AccountingIdentityError(
                    f"person_id {person} has a value in new column {name}"
                )
    _check_children(result, positions, incumbents, parents, events)


def _callback_context(context: PeriodContext) -> PeriodContext:
    """Protect the mapping the loop extends each year (engine/loop.py:358–360)."""
    return replace(
        context, person_ordinals=MappingProxyType(context.person_ordinals)
    )


@dataclass(frozen=True)
class LiveRosterFertility:
    """Draw once per woman at risk and persist her uncapped parity (§7)."""

    components: FertilityComponents
    decade_rule: BirthDecadeRule
    materialize: Materializer
    draws: Callable[[np.ndarray, PeriodContext], Draws] | None = None
    _lookup: np.ndarray = field(init=False, repr=False, compare=False)
    _decades: Mapping[int, int] = field(init=False, repr=False, compare=False)
    _cells: frozenset[tuple[int, int, int]] = field(
        init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        if type(self.decade_rule) is not BirthDecadeRule:
            raise BirthDecadeRuleInvalid("fertility needs a BirthDecadeRule")
        if not callable(self.materialize):
            raise FertilityInputInvalid("fertility needs a materializer")
        if self.draws is not None and not callable(self.draws):
            raise FertilityInputInvalid("replacement draws must be callable")
        table = getattr(self.components, "fertility", None)
        if not isinstance(table, Mapping):
            raise FertilityInputInvalid(
                "components need a fitted fertility table"
            )
        for key, value in table.items():
            if (
                not isinstance(key, tuple)
                or len(key) != 3
                or not all(_integer(part) for part in key)
                or not FERTILITY_AGE_LO <= key[0] <= FERTILITY_AGE_HI
                or not 0 <= key[1] <= 3
                or key[2] % 10 != 0
                or not _real(value)
                or not 0 <= value <= 1
            ):
                raise FertilityInputInvalid("invalid fitted fertility cell")
        lookup, decades = build_fertility_lookup(table)
        if (
            self.decade_rule.kind == "continue_from"
            and self.decade_rule.continuation_decade not in decades
        ):
            raise ExtrapolationUndeclared(
                "continuation decade is absent from the fit, from "
                f"{self.decade_rule.source.record}"
            )
        lookup.setflags(write=False)
        object.__setattr__(self, "_lookup", lookup)
        object.__setattr__(self, "_decades", MappingProxyType(decades))
        object.__setattr__(self, "_cells", frozenset(table))

    def require_frozen(self) -> None:
        """Refuse a decade convention whose source is still provisional."""
        self.decade_rule.source.require_frozen(
            ExtrapolationUndeclared, "the birth-decade rule"
        )

    def _decade_indices(self, decades: np.ndarray) -> np.ndarray:
        indices = np.asarray(
            [self._decades.get(int(decade), -1) for decade in decades],
            dtype=np.int64,
        )
        missing = indices < 0
        if self.decade_rule.kind == "zero_outside_fit":
            return indices
        if self.decade_rule.kind == "continue_from":
            later = missing & (decades > max(self._decades))
            indices[later] = self._decades[
                self.decade_rule.continuation_decade
            ]
            missing = indices < 0
        if missing.any():
            raise ExtrapolationUndeclared(
                f"birth decades {sorted(set(decades[missing].tolist()))} "
                f"outside the fit under {self.decade_rule.kind}, from "
                f"{self.decade_rule.source.record}"
            )
        return indices

    def _probabilities(
        self, ages: np.ndarray, parity: np.ndarray, decades: np.ndarray
    ) -> np.ndarray:
        """Resolve each cohort and check support before the dense lookup."""
        indices = self._decade_indices(decades)
        resolved = {i: int(decade) for decade, i in self._decades.items()}
        for age, count, index in zip(ages, parity, indices, strict=True):
            if index < 0:
                # Only zero_outside_fit can leave a cohort unresolved.
                continue
            # The dense lookup fills holes with zero and caps parity at three
            # (models/family_transitions/components/fertility.py:156–194).
            cell = (int(age), min(int(count), 3), resolved[index])
            if cell not in self._cells:
                raise ExtrapolationUndeclared(
                    f"missing fertility cell {cell} under {self.decade_rule.kind}, "
                    f"from {self.decade_rule.source.record}"
                )
        return fertility_probabilities(ages, parity, indices, self._lookup)

    def _uniforms(self, ids: np.ndarray, context: PeriodContext) -> np.ndarray:
        if self.draws is not None:
            try:
                values = self.draws(ids.copy(), _callback_context(context))
            except _CALLBACK_ERRORS as error:
                raise FertilityDrawInvalid(
                    "invalid replacement draws"
                ) from error
            if type(values) is np.ndarray:
                valid = (
                    values.dtype == np.dtype("float64")
                    and values.shape == ids.shape
                    and np.isfinite(values).all()
                    and (values >= 0).all()
                    and (values < 1).all()
                )
            else:
                valid = (
                    type(values) in (list, tuple)
                    and len(values) == ids.size
                    and all(
                        type(value) in (float, np.float64) and 0 <= value < 1
                        for value in values
                    )
                )
            if not valid:
                raise FertilityDrawInvalid(
                    "draws must be one float64 uniform in [0, 1) per woman"
                )
            return np.asarray(values, dtype=np.float64)
        registry = context.rng_registry
        if registry is None:
            raise IdOrStreamCollision(
                "fertility needs the context RNG registry"
            )
        try:
            ordinals = [
                context.person_ordinals[int(person_id)] for person_id in ids
            ]
        except KeyError as error:
            raise IdOrStreamCollision(
                "a fertile woman has no RNG ordinal"
            ) from error
        if any(
            not _integer(ordinal) or ordinal < 0 for ordinal in ordinals
        ) or len(set(ordinals)) != len(ordinals):
            raise IdOrStreamCollision(
                "fertility needs distinct non-negative ordinals"
            )
        return np.asarray(
            [
                registry.tagged_child_generator(
                    context.period_index,
                    ProjectionModule.FERTILITY,
                    LIVE_FERTILITY_STREAM_TAG,
                    ordinal,
                ).random()
                for ordinal in ordinals
            ]
        )

    def generate_events(
        self, frame: pd.DataFrame, context: PeriodContext
    ) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Return incumbents and raw maternal events for comparison only.

        Projections use the callable step to materialize and reconcile the
        children. Returning only the first frame would discard the births.
        """
        ids = _validate_roster(frame)
        updated = frame.copy()
        _normalize_storage(updated, ids)
        if "sex" not in frame:
            raise FertilityInputInvalid("fertility needs roster sex")
        candidate = (
            frame["sex"].eq("female").fillna(False).to_numpy(dtype=bool)
        )
        if _MARKER in frame:
            excluded = np.fromiter(
                (False if pd.isna(v) else v for v in frame[_MARKER]),
                dtype=bool,
            )
            candidate = candidate & ~excluded
        positions = np.flatnonzero(candidate)
        if positions.size:
            if "birth_year" not in frame:
                raise FertilityInputInvalid(
                    "fertility needs female birth years"
                )
            birth_years = frame["birth_year"].iloc[positions].tolist()
            if any(
                not _real(value)
                or not np.iinfo(np.int64).min
                <= _number(value)
                <= np.iinfo(np.int64).max
                or value != int(value)
                for value in birth_years
            ):
                raise FertilityInputInvalid(
                    "female birth years must be known integers"
                )
            ages = np.asarray(
                [context.year - int(value) for value in birth_years]
            )
            positions = positions[
                (ages >= FERTILITY_AGE_LO) & (ages <= FERTILITY_AGE_HI)
            ]
        positions = positions[np.argsort(ids[positions], kind="stable")]
        mothers = np.empty(0, dtype=np.int64)
        orders = np.empty(0, dtype=np.int64)
        if positions.size:
            if PARITY_COLUMN not in frame:
                raise ParitySeedMissing(
                    "fertile women need a parity seed column"
                )
            parity = _parities(updated[PARITY_COLUMN].iloc[positions].tolist())
            birth_years = (
                frame["birth_year"].iloc[positions].to_numpy(dtype=np.int64)
            )
            decades = birth_years // 10 * 10
            ages = context.year - birth_years
            probabilities = self._probabilities(ages, parity, decades)
            born = self._uniforms(ids[positions], context) < probabilities
            if (parity[born] == np.iinfo(np.int64).max).any():
                raise ParitySeedMissing(
                    "a birth would overflow persistent parity"
                )
            mothers = ids[positions[born]]
            orders = parity[born] + 1
            # Positional assignment also works when index labels repeat.
            updated.iloc[
                positions[born], updated.columns.get_loc(PARITY_COLUMN)
            ] = orders
        births = pd.DataFrame(
            {
                "parent_person_id": mothers,
                "birth_year": pd.array(
                    [context.year] * len(mothers), dtype="Int64"
                ),
                "birth_order": pd.array(orders, dtype="Int64"),
                "record_type": pd.array(
                    ["birth"] * len(mothers), dtype="string"
                ),
                "is_event": np.ones(len(mothers), dtype=bool),
            }
        )
        return updated, births

    def __call__(
        self,
        frame: pd.DataFrame,
        context: PeriodContext,
        marital: MaritalStepResult,
        rng: np.random.Generator,
    ) -> pd.DataFrame:
        """Materialize exactly once and check the result against the draws."""
        updated, births = self.generate_events(frame, context)
        # Snapshot each event before the callback can edit its arguments.
        # The allocator increases IDs in event order (engine/steps.py:488–490,
        # engine/loop.py:54–56).
        events = [
            _Birth(int(mother), int(year), int(order))
            for mother, year, order in zip(
                births["parent_person_id"],
                births["birth_year"],
                births[BIRTH_ORDER_COLUMN],
                strict=True,
            )
        ]
        incumbents = _snapshot(frame, updated, events)
        try:
            result = self.materialize(
                updated, births, _callback_context(context), marital, rng
            )
            _check_materialization(result, incumbents, events)
        except OpenPopulationError:
            raise
        except _CALLBACK_ERRORS as error:
            reference = next(iter(incumbents["person_id"]), "unknown")
            raise AccountingIdentityError(
                f"materializer failed for person_id {reference}: {error}"
            ) from error
        return result
