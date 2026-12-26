"""Apply maternal fertility to the live roster and carry parity forward.

Follow docs/design/open_population.md:162,361,446–448,453,469–470,481.
Use engine/marital.py:338–402 for the lookup and event schema.

Roster contract
---------------
Use unique string labels and immutable scalar cells. Reject containers and
np.void records. Require distinct, nonmissing int64 or Int64 person IDs.
Keep parity, birth_order and parent_person_id as Int64. Accept int64 or
object with exact integers or missing cells. Counts must be nonnegative.
Accept any empty storage (engine/accounting.py:565–572). ParitySeed.seed
prepares empty person IDs, counts and both parent links as Int64 before
the first join (engine/loop.py:182–187,203–206,281–286). Hand over empty
person IDs as Int64 and require the materializer to return them that way.

The loop joins entrants before fertility (engine/loop.py:271–286,317–322).
Give the opening roster and every entrant cohort matching nullable integer
storage for links. Store an opening second_parent_person_id as Int64, int64
or object, or leave it out. The step returns that link as Int64, and the
panel joins the opening slice with later ones (engine/loop.py:152,218), so
UInt64 or float storage there becomes Float64 and rounds IDs of 2**53 or
more. On input and return, refuse floats of magnitude 2**53 or more in
every _id column because they may hide rounding. Keep the stricter integer
rules above. ParitySeed.seed leaves omitted people missing.

Order and horizon
-----------------
The step writes the year's marital result into the roster before anything
else (open_population/marital_merge.py).

A girl born in the run joins at 15, the first age of the fertility table,
with the parity of 0 from her birth packet. In the year in which she turns
15 the step clears her fertility marker, and no other, and asks her like
everybody else. BirthEntryAdapter's entry_kind says who was born in a run.
A table takes her if her birth decade is in the fit, or if the decade rule
is continue_from and the decade is later than the fit. If it can't take
her, the step refuses the run by LATER_GENERATION_UNDEFINED in the year of
her birth, unless the run ends before she is 15. It refuses the same way
any other marked woman of 15 to 49 on the roster, because no rule says how
she would join. A marked woman's birth year gives her age. If it is missing,
the roster's age counts instead, and if that is missing too, the step stops
the run by FERTILITY_INPUT_INVALID. A girl who joins at 15 and already counts
children stops the run by PARITY_SEED_MISSING: the table starts at 15, so she
can't have any. Every year in which a girl born in the run is 15 or older
rests on this rule (docs/design/open_population.md, section 3.6).

Continuing covers only decades after the last fitted one. The run stops at
the first cell of age and number of children without a chance. Smoothing
(models/family_transitions/components/fertility.py) reaches up to two years
beyond the observed ages.

Materializer contract
---------------------
Call the materializer annually with the updated frame, births, context,
marital state and generator, even without births. Leave the generator
untouched. The step checks both callables' results and gives each read-only
ordinals and its own streams, sharing metadata and the allocator.
It cannot sandbox code that patches modules or rewrites the run's objects.
Pass through OpenPopulationError from either callable. Wrap ArithmeticError,
AttributeError, LookupError, TypeError and ValueError in FertilityDrawInvalid
for draws or AccountingIdentityError for the packet. Other exceptions such
as RuntimeError stop the run unchanged.

Return each incumbent once in any order with every post-increment value
unchanged. Outside the four special fields above, keep each dtype or use
Int64 for signed integers, UInt64 for unsigned integers, boolean for bool,
and float64, Float64, Int64 or UInt64 for floats. Other columns, including
categories and sparse columns, may change to Int64, UInt64, boolean, object
or string storage.

Only add parent_person_id, second_parent_person_id,
second_parent_unlinked_reason, deceased_parent_person_id, birth_order,
foreign_born, synthetic_entry
and the five OUT_OF_DOMAIN_COLUMNS. New incumbent cells must be missing.
Only synthetic_entry and the five domain flags also accept Python or NumPy
False, never numeric zero. BirthEntryAdapter adds entry_kind and entry_year
(births.py:91–104).

Keep returned second_parent_person_id and deceased_parent_person_id values
as Int64 after checking the packet. Accept missing or whole signed int64
values. For floats require
an absolute value below 2**(np.finfo(dtype).nmant + 1) and keep the 2**53
ceiling above. Reject booleans, fractions and all complex cells. OP2(a)
chooses the second parent (design §5.4).

Pair ascending child IDs with events in mother-ID order. Check each child's
mother and birth year, age zero and maternal weight, household and start
weight where present, and the event order if supplied. Newborn parity must
be missing or integer zero (docs/design/open_population.md:80,447–448).
Fertility markers must be Python or NumPy booleans or missing. Only True
excludes a person. A woman of 15 to 49 who keeps it stops the run. OP2(a)
sets the intended newborn flags.

Compare shorter horizons only with the same opening roster and full schedule
within both horizons. The loop numbers even later entrants before the first
year (engine/loop.py:242–266). Removing someone preserves others' draws only
at fixed ordinals. Raising probabilities preserves births for one year with
fixed roster and draws. Later parity and rosters can differ.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, MutableMapping
from dataclasses import dataclass, field, replace
from numbers import Real
from types import MappingProxyType
from typing import Protocol

import numpy as np
import pandas as pd

from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_BIRTH,
    ENTRY_KIND_COLUMN,
)
from populace_dynamics.engine.loop import (
    SCHEDULED_ENTRIES_KEY,
    MaritalStepResult,
    PeriodContext,
)
from populace_dynamics.engine.rng import ProjectionModule
from populace_dynamics.models.family_transitions.components.fertility import (
    FERTILITY_AGE_HI,
    FERTILITY_AGE_LO,
    build_fertility_lookup,
    fertility_probabilities,
)
from populace_dynamics.open_population.conventions import (
    BIRTH_ORDER_COLUMN,
    FOREIGN_BORN_COLUMN,
    LIVE_FERTILITY_STREAM_TAG,
    OUT_OF_DOMAIN_COLUMNS,
    PARITY_COLUMN,
    SECOND_PARENT_COLUMN,
    SECOND_PARENT_UNLINKED_COLUMN,
    ConventionSource,
)
from populace_dynamics.open_population.errors import (
    AccountingIdentityError,
    ExtrapolationUndeclared,
    IdOrStreamCollision,
    OpenPopulationError,
)
from populace_dynamics.open_population.events import FlowEvent
from populace_dynamics.open_population.marital_merge import (
    settle_marital_state,
)
from populace_dynamics.open_population.newborn import DECEASED_PARENT_COLUMN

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


class LaterGenerationUndefined(OpenPopulationError):
    """Refuse a marked woman of fertile age whom no rule lets in."""

    code = "LATER_GENERATION_UNDEFINED"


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


def _whole(value: object) -> bool:
    """Whether ``value`` is a whole number of at most 64 bits."""
    bounds = np.iinfo(np.int64)
    return (
        _real(value)
        and bounds.min <= _number(value) <= bounds.max
        and value == int(value)
    )


_SIGNED_64 = (np.dtype("int64"), pd.Int64Dtype())
_NORMALIZED = (PARITY_COLUMN, BIRTH_ORDER_COLUMN, "parent_person_id")
_FLAGS = ("synthetic_entry", *OUT_OF_DOMAIN_COLUMNS.values())
_NEW_COLUMNS = (
    "parent_person_id",
    SECOND_PARENT_COLUMN,
    SECOND_PARENT_UNLINKED_COLUMN,
    DECEASED_PARENT_COLUMN,
    BIRTH_ORDER_COLUMN,
    FOREIGN_BORN_COLUMN,
    *_FLAGS,
)
#: Links that a materializer may return in any exact storage.
_PARENT_LINKS = (SECOND_PARENT_COLUMN, DECEASED_PARENT_COLUMN)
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
        identifier = name.endswith("_id")
        for row, value in enumerate(series):
            if isinstance(value, np.void) or not pd.api.types.is_scalar(value):
                raise FertilityInputInvalid(
                    f"person_id {ids.iat[row]} needs a scalar in {name}"
                )
            if (
                identifier
                and isinstance(value, (float, np.floating))
                and abs(value) >= 2**53
            ):
                raise IdOrStreamCollision(
                    f"person_id {ids.iat[row]} has a possibly rounded {name}"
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


def _prepare_empty(frame: pd.DataFrame) -> None:
    """Give empty fields nullable storage before the loop joins entrants."""
    if frame.empty:
        for name in ("person_id", *_NORMALIZED, *_PARENT_LINKS):
            if name in frame:
                frame[name] = pd.array([], dtype="Int64")


def _normalize_storage(frame: pd.DataFrame, ids: np.ndarray) -> None:
    """Validate exact counts and links before casting to nullable storage."""
    for name in _NORMALIZED:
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
        _prepare_empty(out)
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
        if not ids.size and result["person_id"].dtype != pd.Int64Dtype():
            raise IdOrStreamCollision("empty person_id must stay Int64")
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


def _compatible_storage(before: object, after: object) -> bool:
    """Allow only the packet's storage changes, even for missing cells."""
    if before == after:
        return True
    types = pd.api.types
    signed, unsigned = pd.Int64Dtype(), pd.UInt64Dtype()
    if not isinstance(before, (pd.CategoricalDtype, pd.SparseDtype)):
        if types.is_signed_integer_dtype(before):
            return after == signed
        if types.is_unsigned_integer_dtype(before):
            return after == unsigned
        if types.is_bool_dtype(before):
            return after == pd.BooleanDtype()
        if types.is_float_dtype(before):
            return after in (
                signed,
                unsigned,
                np.dtype("float64"),
                pd.Float64Dtype(),
            )
    other = (signed, unsigned, pd.BooleanDtype(), np.dtype(object))
    return after in other or types.is_string_dtype(after)


def _normalize_parent_link(result: pd.DataFrame, name: str) -> None:
    """Check the returned link at its original precision before conversion."""
    links = result[name]
    if links.dtype == pd.Int64Dtype():
        return
    exact = []
    # Series iteration can widen float32 to Python float. Read each scalar
    # directly so boxed and nullable floats retain their own precision too.
    for row, person in enumerate(result["person_id"]):
        value = links.iat[row]
        # Pandas also treats a complex number with a NaN part as missing.
        if pd.isna(value) and not isinstance(
            value, (complex, np.complexfloating)
        ):
            exact.append(pd.NA)
            continue
        if isinstance(value, (float, np.floating)):
            if abs(value) >= 2 ** (np.finfo(type(value)).nmant + 1):
                raise AccountingIdentityError(
                    f"person_id {person} has a possibly rounded {name}"
                )
            if value.is_integer():
                value = int(value)
        if not _integer(value) or not -(2**63) <= int(value) < 2**63:
            raise AccountingIdentityError(
                f"person_id {person} has invalid {name}"
            )
        exact.append(int(value))
    result[name] = pd.array(exact, dtype="Int64")


def _check_materialization(
    result: pd.DataFrame,
    incumbents: dict[str, list[object]],
    events: list[_Birth],
    dtypes: dict[str, object],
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
        if name in ("person_id", *_NORMALIZED):
            continue
        if not _compatible_storage(dtypes[name], result[name].dtype):
            raise AccountingIdentityError(
                f"person_id {reference} changed {name} storage "
                f"from {dtypes[name]} to {result[name].dtype}"
            )
    for name, series in result.items():
        expected = incumbents.get(name)
        if expected is None and name not in _NEW_COLUMNS:
            raise AccountingIdentityError(
                f"materializer for person_id {reference} added unexpected {name}"
            )
        actual = series.tolist()
        for person, i in parents.items():
            value = actual[positions[person]]
            if expected is not None:
                _check_field(person, name, expected[i], value)
            elif not pd.isna(value) and not (
                name in _FLAGS and isinstance(value, _BOOLEAN) and not value
            ):
                raise AccountingIdentityError(
                    f"person_id {person} has a value in new column {name}"
                )
    _check_children(result, positions, incumbents, parents, events)
    for name in _PARENT_LINKS:
        if name in result:
            _normalize_parent_link(result, name)


@dataclass(frozen=True)
class _AtRisk:
    """The year's women at risk, by position in the roster, in ID order."""

    ids: np.ndarray
    updated: pd.DataFrame
    positions: np.ndarray
    ages: np.ndarray
    parity: np.ndarray
    decades: np.ndarray
    # Marked women of fertile age whom no rule lets in, by position.
    refused: np.ndarray
    refused_birth_years: tuple[int, ...]


def _fertile_ages(
    frame: pd.DataFrame, marked: np.ndarray, year: int, before_aging: bool
) -> np.ndarray:
    """The age that each marked woman reaches this year, or -1.

    -1 stands for an age that isn't fertile, and for everybody else. If the
    birth year is missing, the frame's age counts, plus one if the frame is
    from before the year's aging.
    """
    ages = np.full(len(frame), -1)
    rows = np.flatnonzero(marked)
    absent = [None] * len(rows)
    born, had = (
        frame[name].iloc[rows].tolist() if name in frame else absent
        for name in ("birth_year", "age")
    )
    for row, birth_year, age in zip(rows, born, had, strict=True):
        if not pd.isna(birth_year):
            if not _whole(birth_year):
                raise FertilityInputInvalid(
                    "female birth years must be known integers"
                )
            reached = year - int(birth_year)
        elif _whole(age) and age >= 0:
            reached = int(age) + before_aging
        else:
            raise FertilityInputInvalid(
                f"marked woman {frame['person_id'].iat[row]} has neither a "
                "birth year nor a whole age, so nobody can say whether she "
                "is of fertile age"
            )
        if FERTILITY_AGE_LO <= reached <= FERTILITY_AGE_HI:
            ages[row] = reached
    return ages


def _last_year(context: PeriodContext) -> int | None:
    """The run's last year, by the stream registry's number of periods."""
    periods = getattr(context.rng_registry, "n_periods", None)
    if periods is None:
        return None
    return int(context.year) + int(periods) - int(context.period_index)


def _later_generation(
    birth_year: int, last: int | None, why: str
) -> LaterGenerationUndefined:
    return LaterGenerationUndefined(
        f"a girl born in {birth_year} turns {FERTILITY_AGE_LO} in "
        f"{birth_year + FERTILITY_AGE_LO}, the run's last year is "
        f"{'unknown' if last is None else last}, and {why}"
    )


def _girl_born(result: pd.DataFrame, incumbents: list[object]) -> bool:
    if "sex" not in result or len(result) == len(incumbents):
        return False
    children = ~result["person_id"].isin(incumbents)
    girls = result["sex"].eq("female").fillna(False) & children
    return bool(girls.any())


def _callback_context(context: PeriodContext) -> PeriodContext:
    """Protect the mapping the loop extends each year (engine/loop.py:358–360)."""
    registry = context.rng_registry
    return replace(
        context,
        person_ordinals=MappingProxyType(context.person_ordinals),
        rng_registry=None if registry is None else replace(registry),
    )


@dataclass(frozen=True)
class LiveRosterFertility:
    """Draw once per woman at risk and persist her uncapped parity (§7).

    ``entry_year_log``, when given, gets a year's scheduled arrivals:
    ``arrived_women`` who were asked, by weight, their
    ``arrived_expected_births`` as the step draws them, and
    ``arrived_births_too_many``, the half that falls before an arrival in
    the middle of the year. :meth:`log_leavers` adds the other end after
    the run. Neither changes a draw.
    """

    components: FertilityComponents
    decade_rule: BirthDecadeRule
    materialize: Materializer
    draws: Callable[[np.ndarray, PeriodContext], Draws] | None = None
    entry_year_log: MutableMapping[int, dict[str, float]] | None = None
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

    def _takes(self, birth_year: int) -> bool:
        """Whether the table has chances for a girl of ``birth_year``."""
        decade = int(birth_year) // 10 * 10
        return decade in self._decades or (
            self.decade_rule.kind == "continue_from"
            and decade > max(self._decades)
        )

    def _table_refuses(self, birth_year: int) -> str:
        return (
            f"the fit lacks her birth decade {birth_year // 10 * 10} under "
            f"{self.decade_rule.kind}, from {self.decade_rule.source.record}"
        )

    def _check_later_generation(
        self,
        result: pd.DataFrame,
        incumbents: list[object],
        context: PeriodContext,
    ) -> None:
        """Stop in the year of the birth, not fifteen years of run later."""
        year = int(context.year)
        if self._takes(year) or not _girl_born(result, incumbents):
            return
        last = _last_year(context)
        if last is None or year + FERTILITY_AGE_LO <= last:
            raise _later_generation(year, last, self._table_refuses(year))

    def _refuse_marked(self, risk: _AtRisk, last: int | None) -> None:
        """Stop at a marked woman of fertile age whom no rule lets in."""
        if not risk.refused_birth_years:
            return
        first = min(risk.refused_birth_years)
        why = (
            "she keeps her fertility marker: no rule lets her in, "
            "because she wasn't born in the run or is past "
            f"{FERTILITY_AGE_LO}"
            if self._takes(first)
            else self._table_refuses(first)
        )
        raise _later_generation(first, last, why)

    def _admitted(
        self, frame: pd.DataFrame, ages: np.ndarray, year: int
    ) -> np.ndarray:
        """The marked girls of 15 who were born in a run and join now."""
        joining = ages == FERTILITY_AGE_LO
        if (
            not joining.any()
            or ENTRY_KIND_COLUMN not in frame
            or not self._takes(year - FERTILITY_AGE_LO)
        ):
            return np.zeros(len(frame), dtype=bool)
        born = frame[ENTRY_KIND_COLUMN].eq(ENTRY_KIND_BIRTH).fillna(False)
        return joining & born.to_numpy(dtype=bool)

    @staticmethod
    def _early_children(
        updated: pd.DataFrame, joining: np.ndarray
    ) -> np.ndarray:
        """The girls who join at 15 and already count children."""
        if PARITY_COLUMN not in updated:
            return np.zeros(len(updated), dtype=bool)
        children = updated[PARITY_COLUMN].gt(0).fillna(False)
        return joining & children.to_numpy(dtype=bool)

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

    def _known_chances(self, risk: _AtRisk) -> np.ndarray:
        """Each woman's chance, or NaN where the table and the rule have none."""
        chances = np.full(risk.positions.size, np.nan)
        for i in range(risk.positions.size):
            one = slice(i, i + 1)
            try:
                chances[one] = self._probabilities(
                    risk.ages[one], risk.parity[one], risk.decades[one]
                )
            except ExtrapolationUndeclared:
                continue
        return chances

    def _uniforms(self, ids: np.ndarray, context: PeriodContext) -> np.ndarray:
        if self.draws is not None:
            try:
                values = self.draws(ids.copy(), _callback_context(context))
            except OpenPopulationError:
                raise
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

    def _log_arrivals(
        self,
        ids: np.ndarray,
        weights: pd.Series | None,
        probabilities: np.ndarray,
        context: PeriodContext,
    ) -> None:
        """Count the women asked in the year in which they arrive."""
        if self.entry_year_log is None:
            return
        entries = context.metadata.get(SCHEDULED_ENTRIES_KEY, {})
        arrived = set()
        for year, cohort in entries.items():
            if int(year) == context.year:
                arrived.update(cohort["person_id"].tolist())
        rows = np.fromiter((int(i) in arrived for i in ids), dtype=bool)
        if rows.any() and weights is None:
            raise FertilityInputInvalid("the entry-year log needs weights")
        weight = (
            weights.to_numpy(dtype=np.float64)[rows]
            if rows.any()
            else np.empty(0)
        )
        births = float((weight * probabilities[rows]).sum())
        self.entry_year_log.setdefault(int(context.year), {}).update(
            arrived_women=float(weight.sum()),
            arrived_expected_births=births,
            arrived_births_too_many=births / 2.0,
        )

    def log_leavers(
        self,
        slices: Iterable[pd.DataFrame],
        events: Iterable[FlowEvent],
        *,
        scheduled_entries: Mapping[int, pd.DataFrame] | None = None,
    ) -> None:
        """Add the women who left to the log, and the births they missed.

        People leave in the first step of a year, so whoever leaves isn't
        asked in it. She was here for half the year on average, so half of
        her year's chance is missing. Pass the finished run's ``slices``
        and ``events``. Somebody may leave in the year of her arrival; the
        run's ``scheduled_entries`` hold her then.

        ``left_women`` are the women of 15 to 49 who left, by weight. Some
        have no known chance: the table and the decade rule give none, or
        she is marked and no rule lets her in, or she'd join at 15 and
        already counts children. The run never asked them, so it could
        finish. ``chance_unknown`` counts them,
        ``chance_unknown_weight`` is their weight, and the year's
        ``left_births_missing`` is then NaN, not zero. A marked woman with
        neither a birth year nor an age stops the log, as she stops a run.
        """
        if self.entry_year_log is None:
            raise FertilityInputInvalid("log_leavers needs an entry_year_log")
        left: dict[int, set[int]] = {}
        for event in events:
            if event.kind is PopulationEventKind.EMIGRATION:
                left.setdefault(int(event.year), set()).add(event.person_id)
        slices = tuple(slices)
        # Nobody leaves after the last slice.
        before = {
            int(frame["year"].iloc[0]) + 1: frame
            for frame in slices[:-1]
            if len(frame)
        }
        cohorts = {
            int(year): frame
            for year, frame in (scheduled_entries or {}).items()
        }
        for year in sorted({*before, *left}):
            leavers = left.get(year, set())
            women = births = unknown_weight = 0.0
            unknown = 0
            found = set()
            for frame in (before.get(year), cohorts.get(year)):
                if frame is None or not leavers:
                    continue
                rows = frame.loc[frame["person_id"].isin(leavers)]
                found.update(int(person) for person in rows["person_id"])
                # A slice and a cohort are both from before the year's aging.
                risk = self._at_risk(rows, year, left=True)
                counted = np.concatenate([risk.positions, risk.refused])
                if not counted.size:
                    continue
                weight = (
                    rows["weight"].iloc[counted].to_numpy(dtype=np.float64)
                )
                chance = np.concatenate(
                    [
                        self._known_chances(risk),
                        np.full(risk.refused.size, np.nan),
                    ]
                )
                missing = np.isnan(chance)
                unknown += int(missing.sum())
                unknown_weight += float(weight[missing].sum())
                women += float(weight.sum())
                births += float((weight * chance).sum()) / 2.0
            if leavers - found:
                raise FertilityInputInvalid(
                    f"{len(leavers - found)} people who left in {year} are "
                    "in neither the slice before nor scheduled_entries"
                )
            self.entry_year_log.setdefault(year, {}).update(
                left_women=women,
                left_births_missing=births,
                chance_unknown=unknown,
                chance_unknown_weight=unknown_weight,
            )

    def _at_risk(
        self, frame: pd.DataFrame, year: int, *, left: bool = False
    ) -> _AtRisk:
        """The women the table is about: 15 to 49 this year, not marked.

        A girl born in the run loses her marker here when she turns 15.
        ``left`` is for the log: these people left in this year, and the
        frame is from before the year's aging. A girl who already counts
        children then keeps her marker and doesn't stop the log.
        """
        ids = _validate_roster(frame)
        updated = frame.copy()
        _prepare_empty(updated)
        _normalize_storage(updated, ids)
        if "sex" not in frame:
            raise FertilityInputInvalid("fertility needs roster sex")
        candidate = (
            frame["sex"].eq("female").fillna(False).to_numpy(dtype=bool)
        )
        marked = np.zeros(len(frame), dtype=bool)
        if _MARKER in frame:
            marked = np.fromiter(
                (False if pd.isna(v) else v for v in frame[_MARKER]),
                dtype=bool,
            )
        ages = _fertile_ages(frame, candidate & marked, year, left)
        joining = self._admitted(frame, ages, year)
        early = self._early_children(updated, joining)
        if early.any() and not left:
            girls = updated.loc[early, ["person_id", PARITY_COLUMN]]
            raise ParitySeedMissing(
                f"{len(girls)} girls who join at {FERTILITY_AGE_LO} already "
                f"count children, first person_id {girls['person_id'].iat[0]}"
                f" with {girls[PARITY_COLUMN].iat[0]}; the table has no "
                "births before that age"
            )
        joining &= ~early
        if joining.any():
            updated.iloc[
                np.flatnonzero(joining), updated.columns.get_loc(_MARKER)
            ] = False
            marked &= ~joining
        refused = np.flatnonzero(candidate & marked & (ages >= 0))
        refused_birth_years = tuple(int(year - age) for age in ages[refused])
        positions = np.flatnonzero(candidate & ~marked)
        if positions.size:
            if "birth_year" not in frame:
                raise FertilityInputInvalid(
                    "fertility needs female birth years"
                )
            birth_years = frame["birth_year"].iloc[positions].tolist()
            if not all(map(_whole, birth_years)):
                raise FertilityInputInvalid(
                    "female birth years must be known integers"
                )
            ages = np.asarray([year - int(value) for value in birth_years])
            positions = positions[
                (ages >= FERTILITY_AGE_LO) & (ages <= FERTILITY_AGE_HI)
            ]
        positions = positions[np.argsort(ids[positions], kind="stable")]
        empty = np.empty(0, dtype=np.int64)
        ages = parity = decades = empty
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
            ages = year - birth_years
        return _AtRisk(
            ids,
            updated,
            positions,
            ages,
            parity,
            decades,
            refused,
            refused_birth_years,
        )

    def generate_events(
        self, frame: pd.DataFrame, context: PeriodContext
    ) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Return incumbents and raw maternal events for comparison only.

        Projections use the callable step to materialize and reconcile the
        children. Returning only the first frame would discard the births.
        """
        risk = self._at_risk(frame, int(context.year))
        self._refuse_marked(risk, _last_year(context))
        ids, updated, positions = risk.ids, risk.updated, risk.positions
        parity = risk.parity
        mothers = np.empty(0, dtype=np.int64)
        orders = np.empty(0, dtype=np.int64)
        probabilities = np.empty(0, dtype=np.float64)
        if positions.size:
            probabilities = self._probabilities(
                risk.ages, parity, risk.decades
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
        self._log_arrivals(
            ids[positions],
            frame["weight"].iloc[positions] if "weight" in frame else None,
            probabilities,
            context,
        )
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
        frame = settle_marital_state(frame, context, marital)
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
        dtypes = updated.dtypes.to_dict()
        try:
            result = self.materialize(
                updated, births, _callback_context(context), marital, rng
            )
            _check_materialization(result, incumbents, events, dtypes)
        except OpenPopulationError:
            raise
        except _CALLBACK_ERRORS as error:
            reference = next(iter(incumbents["person_id"]), "unknown")
            raise AccountingIdentityError(
                f"materializer failed for person_id {reference}: {error}"
            ) from error
        self._check_later_generation(result, incumbents["person_id"], context)
        return result
