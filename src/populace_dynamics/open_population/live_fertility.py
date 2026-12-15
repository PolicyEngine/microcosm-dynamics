"""Apply maternal fertility to the live roster and carry parity forward.

Follow ``docs/design/open_population.md:162,361,448,453,469,481`` for OP2(b).
The probability lookup and event schema follow ``engine/marital.py:349–400``.
Unlike that invocation's zero initialization (``:363``), each year reads its
registered parity seed and prior births from the roster. Missing parity must
not assert a childless arrival (``docs/design/open_population.md:91``).
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from numbers import Integral, Real
from types import MappingProxyType
from typing import Protocol

import numpy as np
import pandas as pd

from populace_dynamics.engine.loop import MaritalStepResult, PeriodContext
from populace_dynamics.engine.rng import ProjectionModule
from populace_dynamics.models.family_transitions.components.fertility import (
    FERTILITY_AGE_HI,
    FERTILITY_AGE_LO,
    build_fertility_lookup,
    fertility_probabilities,
)
from populace_dynamics.open_population.conventions import (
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
    return isinstance(value, Integral) and not isinstance(
        value, (bool, np.bool_)
    )


def _person_ids(frame: pd.DataFrame) -> np.ndarray:
    """Refuse IDs that cannot identify distinct roster rows (design §8)."""
    if "person_id" not in frame or frame["person_id"].duplicated().any():
        raise IdOrStreamCollision("fertility needs distinct roster person IDs")
    values = frame["person_id"].tolist()
    bounds = np.iinfo(np.int64)
    if any(
        not _integer(value) or not bounds.min <= value <= bounds.max
        for value in values
    ):
        raise IdOrStreamCollision("fertility person IDs must fit int64")
    return np.asarray(values, dtype=np.int64)


def _parities(values: list[object]) -> np.ndarray:
    """Read uncapped counts without coercing missing values into zero."""
    if any(
        not _integer(value) or not 0 <= value <= np.iinfo(np.int64).max
        for value in values
    ):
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
        ids = _person_ids(frame)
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


def _whole_number(value: object) -> int:
    """Convert an exact count or ID before comparing across numeric types."""
    if _integer(value) and not isinstance(value, np.timedelta64):
        return int(value)
    if isinstance(value, (float, np.floating)) and value.is_integer():
        return int(value)
    raise AccountingIdentityError("expected a finite whole number")


def _parity_count(value: object) -> int | None:
    """Keep missing parity distinct from a known count of zero."""
    if pd.api.types.is_scalar(value) and pd.isna(value):
        return None
    return _whole_number(value)


def _check_materialization(
    result: pd.DataFrame,
    ids: list[int],
    parity: list[object] | None,
    mothers: Counter[int],
) -> None:
    """Reconcile incumbents and additions with the year's maternal events."""
    required = {"person_id"}
    if parity is not None:
        required.add(PARITY_COLUMN)
    if mothers:
        required.add("parent_person_id")
    if (
        not isinstance(result, pd.DataFrame)
        or not result.columns.is_unique
        or required - set(result.columns)
    ):
        raise AccountingIdentityError("materializer lost required columns")

    positions = {
        _whole_number(person): i
        for i, person in enumerate(result["person_id"])
    }
    incumbents = set(ids)
    if len(positions) != len(result) or not incumbents.issubset(positions):
        raise AccountingIdentityError("materializer lost or repeated IDs")
    if parity is not None:
        counts = result[PARITY_COLUMN].tolist()
        for person, value in zip(ids, parity, strict=True):
            expected = _parity_count(value)
            if expected is not None:
                expected += mothers[person]
            if _parity_count(counts[positions[person]]) != expected:
                raise AccountingIdentityError(
                    "incumbent parity disagrees with births"
                )

    children = positions.keys() - incumbents
    if len(children) != mothers.total():
        raise AccountingIdentityError("expected one new child per birth")
    if mothers:
        links = result["parent_person_id"]
        parents = Counter(
            _whole_number(links.iat[positions[child]]) for child in children
        )
        if parents != mothers:
            raise AccountingIdentityError("child links disagree with mothers")


@dataclass(frozen=True)
class LiveRosterFertility:
    """Draw once per exposed woman and persist her uncapped parity (§7)."""

    components: FertilityComponents
    decade_rule: BirthDecadeRule
    materialize: Materializer
    draws: (
        Callable[[np.ndarray, PeriodContext], np.ndarray | Sequence[Real]]
        | None
    ) = None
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
                or isinstance(value, (bool, np.bool_))
                or not isinstance(value, Real)
                or not math.isfinite(value)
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
                values = self.draws(ids.copy(), context)
                if isinstance(values, np.ndarray):
                    valid = values.dtype.kind in "iuf"
                else:
                    valid = isinstance(values, Sequence) and all(
                        isinstance(value, Real)
                        and not isinstance(
                            value, (bool, np.bool_, np.timedelta64)
                        )
                        for value in values
                    )
                if not valid:
                    raise TypeError("expected real, non-boolean draws")
                uniforms = np.asarray(values, dtype=float)
            except (TypeError, ValueError, OverflowError) as error:
                raise FertilityDrawInvalid(
                    "replacement draws must be real, non-boolean numbers"
                ) from error
            if (
                uniforms.shape != ids.shape
                or not np.isfinite(uniforms).all()
                or (uniforms < 0).any()
                or (uniforms >= 1).any()
            ):
                raise FertilityDrawInvalid(
                    "draws must be one uniform in [0, 1) per woman"
                )
            return uniforms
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
        """Return updated incumbents and this year's raw maternal events.

        Use this for kernel comparisons without materializing child rows.
        """
        ids = _person_ids(frame)
        if PARITY_COLUMN in frame and frame[PARITY_COLUMN].dtype not in (
            np.dtype("int64"),
            pd.Int64Dtype(),
            np.dtype("object"),
        ):
            raise ParitySeedMissing(
                "parity storage must be int64, Int64 or object"
            )
        if "sex" not in frame:
            raise FertilityInputInvalid("fertility needs roster sex")
        candidate = (
            frame["sex"].eq("female").fillna(False).to_numpy(dtype=bool)
        )
        marker = OUT_OF_DOMAIN_COLUMNS["fertility"]
        if marker in frame:
            # Combine masks without mutating a read-only pandas view.
            candidate = candidate & (
                ~frame[marker].eq(True).fillna(False).to_numpy(dtype=bool)
            )
        positions = np.flatnonzero(candidate)
        if positions.size:
            if "birth_year" not in frame:
                raise FertilityInputInvalid(
                    "fertility needs female birth years"
                )
            birth_years = frame["birth_year"].iloc[positions].tolist()
            if any(
                isinstance(value, (bool, np.bool_))
                or not isinstance(value, Real)
                or not math.isfinite(value)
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
        updated = frame.copy()
        mothers = np.empty(0, dtype=np.int64)
        orders = np.empty(0, dtype=np.int64)
        if positions.size:
            if PARITY_COLUMN not in frame:
                raise ParitySeedMissing(
                    "fertile women need a parity seed column"
                )
            parity = _parities(frame[PARITY_COLUMN].iloc[positions].tolist())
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
        # The callback can edit both arguments. Snapshot the original counts
        # and generated mothers as separate columns to avoid row coercion.
        ids = list(map(int, frame["person_id"]))
        parity = (
            frame[PARITY_COLUMN].tolist() if PARITY_COLUMN in frame else None
        )
        mothers = Counter(map(int, births["parent_person_id"]))
        result = self.materialize(updated, births, context, marital, rng)
        _check_materialization(result, ids, parity, mothers)
        return result
