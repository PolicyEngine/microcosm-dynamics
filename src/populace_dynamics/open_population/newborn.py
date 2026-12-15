"""Append the newborn packet from docs/design/open_population.md:162,361,446–447.

Use only the mother's spouse or partner in the authoritative state. Sort
mothers by ID and draw sex from each mother's tagged stream. Children get
ordinals at year end (engine/loop.py:358–360). Leave the module RNG alone.
BirthEntryAdapter supplies entry provenance (open_population/births.py:91–110).

Require unique string columns on the roster, births and nonempty state.
With no current births, return a copy without changing storage. Otherwise:

* Keep every incumbent. Widen every integer column, including unrelated
  columns, to nullable Int64 or UInt64 of the same sign. Match each child's
  integer storage to the roster. Convert booleans to nullable boolean.
* Require unique nonmissing person IDs and one birth per mother. Roster
  IDs and birth mother IDs use integer storage of any width or object cells
  holding integers in the signed 64-bit range (engine/accounting.py:563–606).
* Check years, ages, links, birth orders, parity, household and marital
  state IDs by value. Accept signed-range integers, missing values and
  whole floats of magnitude below 2**53. Unsigned households keep their
  full range. Require a mother on the birth-year roster with sex "female",
  a positive birth order and nonmissing state IDs. Status is text or missing.
* Require a finite nonnegative numeric weight for each mother under
  engine/accounting.py:255–279,609–663. Carry it exactly as received.
  Household and start_weight may be absent or missing.
* Entry, adult-domain and foreign_born flags accept only booleans or
  missing cells in boolean or object columns. Refuse sparse packet fields
  and categorical numbers. Allow categorical sex. Leave other fields alone.

Read distinct nonnegative maternal ordinals from the context mapping.
Require a Python integer cursor and fresh consecutive IDs, returned in a
one-dimensional int64 array, list or tuple of integers. Check both cursors
(engine/loop.py:43–64,263–266). Raise IdOrStreamCollision for unsafe streams
or allocation (docs/design/open_population.md:470), NewbornPacketRefused for
invalid inputs and ControlSourceUnavailable for an unfrozen required pin.

Assembly must align signs across cohorts for IDs, weights and other integer
columns. The sealed joins (engine/loop.py:149–152,281–283) can promote mixed
signs to float. The packet cannot recover lost precision. A narrow or
unsigned opening column closes a birth year in its same-sign nullable
64-bit type.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from numbers import Real
from types import MappingProxyType

import numpy as np
import pandas as pd
from pandas.api import types

from populace_dynamics.engine.accounting import _as_weight
from populace_dynamics.engine.loop import MaritalStepResult, PeriodContext
from populace_dynamics.engine.rng import ProjectionModule
from populace_dynamics.open_population.conventions import (
    BIRTH_ORDER_COLUMN,
    FOREIGN_BORN_COLUMN,
    NEWBORN_SEX_STREAM_TAG,
    OUT_OF_DOMAIN_COLUMNS,
    PARITY_COLUMN,
    SECOND_PARENT_COLUMN,
    SECOND_PARENT_UNLINKED_COLUMN,
    SPOUSE_ABROAD_COLUMN,
    SPOUSE_ABROAD_YEAR_COLUMN,
    ConventionSource,
)
from populace_dynamics.open_population.errors import (
    ControlSourceUnavailable,
    IdOrStreamCollision,
    OpenPopulationError,
)

UNLINKED_UNPARTNERED = "unpartnered_mother"
UNLINKED_PARTNER_OUTSIDE_ROSTER = "partner_outside_roster"
UNLINKED_PARTNER_UNKNOWN = "partner_unknown"
UNLINKED_REASONS = frozenset(
    {
        UNLINKED_UNPARTNERED,
        UNLINKED_PARTNER_OUTSIDE_ROSTER,
        UNLINKED_PARTNER_UNKNOWN,
    }
)

#: The adapter maps these fields into G (docs/design/open_population.md:393).
NEWBORN_G_FIELDS: Mapping[str, str] = MappingProxyType(
    {"person_id": "beneficiary_id", "birth_year": "birth_year"}
)
NEWBORN_G_WORKER_LINKS = ("parent_person_id", SECOND_PARENT_COLUMN)
_ENTRY_FLAGS = ("synthetic_entry", *OUT_OF_DOMAIN_COLUMNS.values())
_PACKET_FLAGS = (*_ENTRY_FLAGS, FOREIGN_BORN_COLUMN)
_LINKS = {
    "spouse_person_id",
    "partner_person_id",
    SPOUSE_ABROAD_COLUMN,
    SPOUSE_ABROAD_YEAR_COLUMN,
    "widowhood_year",
    "late_spouse_person_id",
}
_ROSTER_NUMBERS = _LINKS | {
    "age",
    "birth_year",
    "parent_person_id",
    SECOND_PARENT_COLUMN,
    BIRTH_ORDER_COLUMN,
    PARITY_COLUMN,
    "household_id",
}
_CARRIES = ("household_id", "weight", "start_weight")
_PACKET_FIELDS = (
    *_PACKET_FLAGS,
    *_CARRIES,
    "sex",
    SECOND_PARENT_UNLINKED_COLUMN,
)


class NewbornPacketRefused(OpenPopulationError):
    """Refuse an incoherent maternal birth or second-parent packet (§7)."""

    code = "NEWBORN_PACKET_REFUSED"


class _PinTypeError(NewbornPacketRefused, TypeError):
    """Name pin type errors while keeping the constructor's TypeError API."""


@dataclass(frozen=True, slots=True)
class SexRatioPin:
    """Hold a required sex share and its explicit source (design §5.4)."""

    share_male: float
    source: ConventionSource

    def __post_init__(self) -> None:
        value = self.share_male
        if not isinstance(value, Real) or isinstance(
            value, (bool, np.bool_, np.timedelta64)
        ):
            raise NewbornPacketRefused("the male share must be numeric")
        try:
            share = float(value)
        except (OverflowError, ValueError, TypeError) as error:
            raise NewbornPacketRefused("invalid male share") from error
        if not 0 < share < 1:
            raise NewbornPacketRefused("the male share must lie inside (0, 1)")
        if type(self.source) is not ConventionSource:
            raise _PinTypeError("a sex ratio needs a ConventionSource")
        object.__setattr__(self, "share_male", share)


def _packet_frame(frame, name):
    """Check label types before pandas tries to hash them."""
    if (
        not isinstance(frame, pd.DataFrame)
        or not all(isinstance(c, str) for c in frame)
        or not frame.columns.is_unique
    ):
        raise NewbornPacketRefused(
            f"{name} needs unique columns with string labels"
        )
    return pd.DataFrame(frame, copy=False)


def _state_frame(marital):
    state = getattr(marital, "sim_years", None)
    if isinstance(state, pd.DataFrame) and not len(state):
        return pd.DataFrame()
    return _packet_frame(state, "marital state")


def _missing(value):
    return (
        value is None
        or value is pd.NA
        or (isinstance(value, (float, np.floating)) and np.isnan(value))
    )


def _integer(value, strict):
    """Check one scalar before any fixed-width conversion."""
    if isinstance(value, (int, np.integer)) and not isinstance(
        value, (bool, np.timedelta64)
    ):
        return int(value)
    if (
        not strict
        and isinstance(value, (float, np.floating))
        and value.is_integer()
        and abs(int(value)) < 2**53
    ):
        return int(value)
    raise TypeError("expected an exact integer")


def _integers(values, what, *, strict=False, unsigned=False, household=False):
    """Build data and missing bits separately to prevent float inference."""
    try:
        if np.ma.isMaskedArray(values):
            raise TypeError("masked integer array")
        low = 0 if unsigned else -(2**63)
        high = 2**64 if unsigned and household else 2**63
        data, mask = [], []
        for value in values:
            missing = _missing(value)
            number = 0 if missing else _integer(value, strict)
            if not low <= number < high:
                raise OverflowError("outside the integer domain")
            data.append(number)
            mask.append(missing)
        return pd.arrays.IntegerArray(
            np.asarray(data, dtype=np.uint64 if unsigned else np.int64),
            np.asarray(mask, dtype=bool),
        )
    except (AttributeError, TypeError, ValueError, OverflowError) as error:
        raise NewbornPacketRefused(
            f"{what} must hold nullable integers"
        ) from error


def _numbers(series, what=None, *, identity=False):
    """Distinguish identity columns from fields the sealed joins can float."""
    dtype = series.dtype
    if isinstance(dtype, (pd.SparseDtype, pd.CategoricalDtype)) or not (
        types.is_integer_dtype(dtype)
        or types.is_object_dtype(dtype)
        or (not identity and types.is_float_dtype(dtype))
    ):
        raise NewbornPacketRefused(
            f"{what or series.name} must hold integer IDs or counts"
        )
    return _integers(
        series,
        what or series.name,
        strict=identity,
        unsigned=types.is_unsigned_integer_dtype(dtype),
        household=series.name == "household_id",
    )


def _flags(values):
    dtype = values.dtype
    if not (
        types.is_object_dtype(dtype)
        or dtype == np.dtype(bool)
        or isinstance(dtype, pd.BooleanDtype)
    ) or not all(
        isinstance(value, (bool, np.bool_)) or _missing(value)
        for value in values
    ):
        raise NewbornPacketRefused(f"{values.name} needs boolean flags")
    return pd.array(values, dtype="boolean")


def _check_status(frame):
    if "marital_status" in frame and not all(
        isinstance(value, str) or _missing(value)
        for value in frame["marital_status"]
    ):
        raise NewbornPacketRefused(
            "marital status must be a scalar string or missing"
        )


class _Roster:
    """Share a single position index between the packet and public reader."""

    def __init__(self, frame):
        self.frame = roster = _packet_frame(frame, "roster")
        if "person_id" not in roster:
            raise NewbornPacketRefused("the roster needs person_id")
        ids = _numbers(roster["person_id"], "roster IDs", identity=True)
        self.rows = {
            int(person): i
            for i, person in enumerate(ids)
            if person is not pd.NA
        }
        if len(self.rows) != len(roster):
            raise NewbornPacketRefused(
                "the roster needs unique nonmissing IDs"
            )
        roster["person_id"] = ids
        for column in ("year", SPOUSE_ABROAD_COLUMN):
            if column in roster:
                roster[column] = _numbers(roster[column])
        _check_status(roster)

    def normalize(self):
        """Preserve signs even for columns no child inherits."""
        roster = self.frame
        if {"year", "age", "sex", "weight"} - set(roster):
            raise NewbornPacketRefused(
                "the roster needs year, age, sex and weight"
            )
        for column, dtype in roster.dtypes.items():
            if column in ("person_id", "year", SPOUSE_ABROAD_COLUMN):
                continue
            if column in _PACKET_FIELDS and isinstance(dtype, pd.SparseDtype):
                raise NewbornPacketRefused(
                    f"{column} cannot use sparse storage"
                )
            if isinstance(dtype, pd.CategoricalDtype) and column in _CARRIES:
                raise NewbornPacketRefused(
                    f"{column} cannot use categorical storage"
                )
            if column in _PACKET_FLAGS:
                roster[column] = _flags(roster[column])
            elif column in _ROSTER_NUMBERS:
                roster[column] = _numbers(roster[column])
            elif types.is_integer_dtype(dtype):
                target = (
                    "UInt64"
                    if types.is_unsigned_integer_dtype(dtype)
                    else "Int64"
                )
                roster[column] = pd.array(roster[column], dtype=target)
            elif types.is_bool_dtype(dtype) and not isinstance(
                dtype, pd.CategoricalDtype
            ):
                roster[column] = roster[column].astype("boolean")


def _cell(frame, column, position):
    """Read by column so a neighboring float cannot round an ID."""
    if column not in frame:
        return None
    value = frame[column].iat[position]
    if _missing(value):
        return None
    return value if isinstance(value, str) else int(value)


def read_second_parents(
    frame: pd.DataFrame | _Roster,
    mothers: Iterable[int],
    marital: MaritalStepResult,
) -> dict[int, tuple[object, object]]:
    """Read the authoritative state (cola_track_a/adapters.py:83–118).

    Match dated records to the mother's roster year. Treat undated
    records as one snapshot. Return one link or reason for each mother.
    """
    roster = frame if isinstance(frame, _Roster) else _Roster(frame)
    state = _state_frame(marital)
    _check_status(state)
    dated = "year" in state and "year" in roster.frame
    rows = {}
    if len(state):
        if "person_id" not in state:
            raise NewbornPacketRefused("marital state needs person_id")
        for column in state:
            if column in _LINKS or column in ("person_id", "year"):
                state[column] = _numbers(state[column])
        years = state["year"].array if dated else None
        for i, person in enumerate(state["person_id"]):
            if person is pd.NA:
                raise NewbornPacketRefused(
                    "marital state needs nonmissing IDs"
                )
            if dated and years[i] is pd.NA:
                continue
            key = int(person), int(years[i]) if dated else None
            # Only a duplicate for a mother in her own year is ambiguous.
            rows[key] = -1 if key in rows else i

    result = {}
    for value in _integers(mothers, "mother IDs", strict=True):
        if value is pd.NA or int(value) not in roster.rows:
            raise NewbornPacketRefused("a mother is absent from the roster")
        mother = int(value)
        position = roster.rows[mother]
        year = _cell(roster.frame, "year", position) if dated else None
        row = rows.get((mother, year))
        if row is None:
            result[mother] = (pd.NA, UNLINKED_PARTNER_UNKNOWN)
            continue
        if row == -1:
            raise NewbornPacketRefused("a mother has duplicate marital rows")
        spouse = _cell(state, "spouse_person_id", row)
        partner = _cell(state, "partner_person_id", row)
        if spouse is not None and partner is not None and spouse != partner:
            raise NewbornPacketRefused("spouse and partner links conflict")
        link = spouse if spouse is not None else partner
        if link == mother:
            raise NewbornPacketRefused("a mother cannot be her own parent")
        if link in roster.rows:
            result[mother] = (link, pd.NA)
            continue
        abroad = (
            _cell(state, SPOUSE_ABROAD_COLUMN, row)
            if SPOUSE_ABROAD_COLUMN in state
            else _cell(roster.frame, SPOUSE_ABROAD_COLUMN, position)
        )
        status = _cell(state, "marital_status", row)
        if link is not None or abroad is not None:
            reason = UNLINKED_PARTNER_OUTSIDE_ROSTER
        elif status is None or status == "married":
            reason = UNLINKED_PARTNER_UNKNOWN
        else:
            reason = UNLINKED_UNPARTNERED
        result[mother] = (pd.NA, reason)
    return result


def _male_draws(context, mothers, share):
    """Resolve every coordinate before drawing from the first stream."""
    try:
        mapping = context.person_ordinals
        if not isinstance(mapping, Mapping) or not all(
            mother in mapping for mother in mothers
        ):
            raise IdOrStreamCollision("a mother has no projection RNG ordinal")
        ordinals = [_integer(mapping[mother], True) for mother in mothers]
        if min(ordinals) < 0 or len(set(ordinals)) != len(mothers):
            raise IdOrStreamCollision(
                "maternal ordinals must be distinct and nonnegative"
            )
        streams = [
            context.rng_registry.tagged_child_generator(
                context.period_index,
                ProjectionModule.FERTILITY,
                NEWBORN_SEX_STREAM_TAG,
                ordinal,
            )
            for ordinal in ordinals
        ]
        return [stream.random() < share for stream in streams]
    except IdOrStreamCollision:
        raise
    except Exception as error:
        raise IdOrStreamCollision("invalid newborn sex stream") from error


def _allocate_child_ids(context: PeriodContext, count: int, roster: _Roster):
    """Check both ends of the allocation (engine/loop.py:43–64)."""
    unsigned = roster.frame["person_id"].dtype == "UInt64"
    try:
        allocator = context.synthetic_id_allocator
        start = allocator.next_id
        # Fixed-width cursors can wrap. See engine/loop.py:251–256.
        if type(start) is not int:
            raise IdOrStreamCollision(
                "the allocator cursor must be a Python integer"
            )
        stop = start + count
        expected = range(start, stop)
        if (
            start < -(2**63)
            or stop > 2**63
            or (unsigned and start < 0)
            or any(
                person in roster.rows
                or person in context.person_ordinals
                or person in allocator.reserved_real_ids
                for person in expected
            )
        ):
            raise IdOrStreamCollision(
                "newborn IDs overlap or exceed the namespace"
            )
        allocated = allocator.allocate(count)
        if type(allocated) not in (list, tuple) and not (
            type(allocated) is np.ndarray
            and allocated.dtype == np.int64
            and allocated.ndim == 1
        ):
            raise IdOrStreamCollision("invalid allocator result type or shape")
        ids = _integers(allocated, "child IDs", strict=True, unsigned=unsigned)
        if ids.isna().any() or [int(x) for x in ids] != list(expected):
            raise IdOrStreamCollision(
                "child IDs must match the requested range"
            )
        end = allocator.next_id
        if type(end) is not int or end != stop:
            raise IdOrStreamCollision("the allocator left an incorrect cursor")
        return ids
    except IdOrStreamCollision:
        raise
    except Exception as error:
        # Any allocator failure leaves the namespace unverified (§8).
        raise IdOrStreamCollision(
            "newborn IDs need a safe projection allocator"
        ) from error


def _maternal_rows(roster, mothers, year):
    """Check the accountant's weight rule without using its float result."""
    maternal = roster.frame.iloc[[roster.rows[m] for m in mothers]]
    if not all(
        isinstance(value, str) and value == "female"
        for value in maternal["sex"]
    ):
        raise NewbornPacketRefused("a mother must have sex female")
    if not maternal["year"].eq(year).fillna(False).all():
        raise NewbornPacketRefused("a mother must be on the birth-year roster")
    try:
        for weight in maternal["weight"]:
            if isinstance(weight, np.timedelta64):
                raise TypeError("a duration cannot supply weight")
            _as_weight(weight, "weight")
    except (TypeError, ValueError, OverflowError) as error:
        raise NewbornPacketRefused("invalid maternal weight") from error
    return maternal.reset_index(drop=True)


def _unchanged(frame, marital):
    """Check labels without imposing storage requirements in a quiet year."""
    _packet_frame(frame, "roster")
    if getattr(marital, "sim_years", None) is not None:
        _state_frame(marital)
    return frame.copy()


def append_newborn_packet(
    frame: pd.DataFrame,
    births: pd.DataFrame,
    context: PeriodContext,
    marital: MaritalStepResult,
    rng: np.random.Generator,
    *,
    sex_ratio: SexRatioPin,
) -> pd.DataFrame:
    """Materialize this year's maternal births without consuming ``rng``.

    Sort mothers before allocation to make IDs independent of birth-row
    order as well as roster order (design §7, open_population.md:446–447).
    Leave other roster fields missing on children, as in
    ``engine/steps.py:485–487``.
    """
    if type(sex_ratio) is not SexRatioPin:
        raise _PinTypeError("the newborn packet needs a SexRatioPin")
    births = _packet_frame(births, "births")
    if len(births) == 0:
        return _unchanged(frame, marital)
    required = {"parent_person_id", "birth_year", BIRTH_ORDER_COLUMN}
    if required - set(births):
        raise NewbornPacketRefused("births need mother, year and birth_order")
    years = _numbers(births["birth_year"], "birth years")
    current = births.loc[years == context.year]
    if len(current) == 0:
        return _unchanged(frame, marital)
    ids = _numbers(current["parent_person_id"], "mother IDs", identity=True)
    orders = _numbers(current[BIRTH_ORDER_COLUMN], "birth orders")
    if ids.isna().any():
        raise NewbornPacketRefused("a birth needs a mother")
    if orders.isna().any() or (orders < 1).any():
        raise NewbornPacketRefused("birth_order must be a positive count")
    order = {int(m): int(n) for m, n in zip(ids, orders, strict=True)}
    if len(order) != len(current):
        raise NewbornPacketRefused("a mother has two births in one year")
    mothers = sorted(order)
    roster = _Roster(frame)
    try:
        roster.normalize()
    except OpenPopulationError:
        raise
    except (AttributeError, TypeError, ValueError, OverflowError) as error:
        raise NewbornPacketRefused("invalid roster storage") from error
    existing = roster.frame
    parents = read_second_parents(roster, mothers, marital)
    maternal = _maternal_rows(roster, mothers, context.year)
    count = len(mothers)
    male = _male_draws(context, mothers, sex_ratio.share_male)

    packet = pd.DataFrame(
        {
            "sex": np.where(male, "male", "female"),
            SECOND_PARENT_UNLINKED_COLUMN: pd.Series(
                [parents[m][1] for m in mothers], dtype=object
            ),
            **{
                column: pd.array([True] * count, dtype="boolean")
                for column in _ENTRY_FLAGS
            },
            FOREIGN_BORN_COLUMN: pd.array([False] * count, dtype="boolean"),
        }
    )
    for column, values in {
        "year": [context.year] * count,
        "birth_year": [context.year] * count,
        "age": [0] * count,
        "parent_person_id": mothers,
        SECOND_PARENT_COLUMN: [parents[m][0] for m in mothers],
        BIRTH_ORDER_COLUMN: [order[m] for m in mothers],
        PARITY_COLUMN: [pd.NA if boy else 0 for boy in male],
    }.items():
        unsigned = column in existing and existing[column].dtype == "UInt64"
        packet[column] = _integers(values, column, unsigned=unsigned)
    for carried in _CARRIES:
        if carried in maternal:
            packet[carried] = maternal[carried]
    for column in packet:
        if column not in existing:
            existing[column] = pd.Series(
                False if column in _ENTRY_FLAGS else pd.NA,
                index=existing.index,
                dtype=packet[column].dtype,
            )
    packet["person_id"] = _allocate_child_ids(context, count, roster)
    return pd.concat([existing, packet], ignore_index=True)


@dataclass(frozen=True)
class NewbornPacketStep:
    """Fill the fertility slot with the required packet convention (§3.1)."""

    sex_ratio: SexRatioPin

    def __post_init__(self) -> None:
        if type(self.sex_ratio) is not SexRatioPin:
            raise _PinTypeError("the newborn step needs a SexRatioPin")

    def __call__(self, frame, context, marital, rng) -> pd.DataFrame:
        """Read births from the marital result (engine/loop.py:67–76)."""
        return append_newborn_packet(
            frame,
            getattr(marital, "births", None),
            context,
            marital,
            rng,
            sex_ratio=self.sex_ratio,
        )

    def require_frozen(self) -> None:
        """Refuse an unfrozen sex share under design §8's source condition."""
        self.sex_ratio.source.require_frozen(
            ControlSourceUnavailable, "sex ratio"
        )
