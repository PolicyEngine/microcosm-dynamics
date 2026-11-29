"""Apply maternal fertility to the live roster and carry parity forward.

Implement ``docs/design/open_population.md`` §§3.1 (OP2(b)), 5.4 and 7–8.
The probability lookup and event schema follow ``engine/marital.py:349–400``.
Unlike that invocation's zero initialization (``:363``), each year reads its
registered parity seed and prior births from the roster. Missing parity must
not assert a childless arrival (``engine/entrant_domains.py:50–55``).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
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


@dataclass(frozen=True)
class LiveRosterFertility:
    """Draw once per exposed woman and persist her uncapped parity (§7)."""

    components: FertilityComponents
    decade_rule: BirthDecadeRule
    materialize: Materializer
    draws: Callable[[np.ndarray, PeriodContext], np.ndarray] | None = None
    _lookup: np.ndarray = field(init=False, repr=False, compare=False)
    _decades: Mapping[int, int] = field(init=False, repr=False, compare=False)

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

    def _uniforms(self, ids: np.ndarray, context: PeriodContext) -> np.ndarray:
        if self.draws is not None:
            try:
                uniforms = np.asarray(
                    self.draws(ids.copy(), context), dtype=float
                )
            except (TypeError, ValueError) as error:
                raise FertilityDrawInvalid(
                    "replacement draws must be numeric"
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

    def __call__(
        self,
        frame: pd.DataFrame,
        context: PeriodContext,
        marital: MaritalStepResult,
        rng: np.random.Generator,
    ) -> pd.DataFrame:
        """Apply one year's risk set, then call the materializer exactly once."""
        ids = _person_ids(frame)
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
            probabilities = fertility_probabilities(
                context.year - birth_years,
                parity,
                self._decade_indices(decades),
                self._lookup,
            )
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
        return self.materialize(updated, births, context, marital, rng)
