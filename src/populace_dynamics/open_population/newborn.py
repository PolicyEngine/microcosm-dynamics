"""Append the newborn packet from docs/design/open_population.md:162,361,446–447.

Sort mothers by ID and draw sex from each mother's tagged stream. Children
get ordinals at year end (engine/loop.py:358–360). Leave the module RNG
alone. BirthEntryAdapter adds provenance (open_population/births.py:91–110).

Require unique string labels on the roster, births and nonempty state.
Require a birth_year on every birth before selecting this year's births.
Copy the roster unchanged if none apply. In a birth year, apply these rules.

* Read IDs, links, years, ages, counts and households from integer columns
  of any width or object cells holding integers. Refuse even whole floats
  and all-missing float columns. Require signed 64-bit values except for
  unsigned household columns (engine/accounting.py:563–606 for IDs).
* Keep incumbents. Widen integers to same-sign nullable Int64 or UInt64,
  convert flags to nullable boolean and categorical sex to string. Entry,
  adult-domain and foreign_born flags take booleans or missing cells only.
  Refuse interval columns, sparse packet fields, categorical numbers and
  non-native byte order on household_id, weight or start_weight. Pandas
  may put an unrelated column in native byte order. Its values stay.
* Require unique roster IDs, nonmissing state IDs and one birth per mother
  with positive birth order. Require sex "female" on the birth-year roster
  and carry the mother's finite nonnegative weight exactly as received
  (engine/accounting.py:255–279,609–663). Household and start_weight may
  be absent or missing.
* Use the authoritative spouse or partner. Without a link or abroad marker,
  only never_married, divorced or widowed means unpartnered. A missing
  state row always means partner_unknown. Status must be text or missing.
* A mother whose spouse died in the birth year has no second parent on the
  roster. Keep his ID in deceased_parent_person_id, because a child can
  draw on the record of a parent who has died (20 CFR 404.350(a)).

NewbornPacketStep writes the marital result into the roster first
(open_population/marital_merge.py).

Read distinct nonnegative maternal ordinals from the context mapping.
Require a Python integer cursor and fresh consecutive IDs in a 1-D int64
array, list or tuple. Check both cursors (engine/loop.py:43–64,263–266).
Before allocation, reject an ID that a roster link, or any year's marital
row or link, already names. Raise IdOrStreamCollision for unsafe streams or
allocation (docs/design/open_population.md:470), NewbornPacketRefused for
bad inputs and ControlSourceUnavailable for an unfrozen required pin.

Before the run, assembly must use nullable integers of one sign per column
on the opening roster and in all scheduled cohorts. An omitted column adds
missing cells that can turn plain integers into floats at the sealed joins
(engine/loop.py:149–152,281–283). We refuse floats where we read integers but
cannot detect rounding in weights, unrelated fields or joins after the last
birth. Assembly must reserve all outside IDs that links name, including
links in later cohorts. Missing means None, NaN or pd.NA. We refuse pd.NaT
in integer fields. A missing age passes here, then the aging step refuses
it (engine/steps.py:147).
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
from populace_dynamics.open_population.marital_merge import (
    settle_marital_state,
)

UNLINKED_UNPARTNERED = "unpartnered_mother"
UNLINKED_PARTNER_OUTSIDE_ROSTER = "partner_outside_roster"
UNLINKED_PARTNER_UNKNOWN = "partner_unknown"
UNLINKED_PARTNER_DIED = "partner_died_in_birth_year"
UNLINKED_REASONS = frozenset(
    {
        UNLINKED_PARTNER_DIED,
        UNLINKED_UNPARTNERED,
        UNLINKED_PARTNER_OUTSIDE_ROSTER,
        UNLINKED_PARTNER_UNKNOWN,
    }
)

#: The spouse who died in the birth year, by ID; never a roster link.
DECEASED_PARENT_COLUMN = "deceased_parent_person_id"

#: The adapter maps these fields into G (docs/design/open_population.md:393).
NEWBORN_G_FIELDS: Mapping[str, str] = MappingProxyType(
    {"person_id": "beneficiary_id", "birth_year": "birth_year"}
)
NEWBORN_G_WORKER_LINKS = ("parent_person_id", SECOND_PARENT_COLUMN)
_ENTRY_FLAGS = ("synthetic_entry", *OUT_OF_DOMAIN_COLUMNS.values())
_PACKET_FLAGS = (*_ENTRY_FLAGS, FOREIGN_BORN_COLUMN)
# See engine/marital.py:49 and cola_track_a/adapters.py:113.
_UNPARTNERED = ("never_married", "divorced", "widowed")
_STATE_LINKS = (
    "spouse_person_id",
    "partner_person_id",
    SPOUSE_ABROAD_COLUMN,
    "late_spouse_person_id",
)
_ROSTER_LINKS = (
    *_STATE_LINKS,
    "parent_person_id",
    SECOND_PARENT_COLUMN,
    DECEASED_PARENT_COLUMN,
)
_LINK_YEARS = (SPOUSE_ABROAD_YEAR_COLUMN, "widowhood_year")
_ROSTER_NUMBERS = {
    *_ROSTER_LINKS,
    *_LINK_YEARS,
    "age",
    "birth_year",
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


def _integer(value):
    """Check one scalar before any fixed-width conversion."""
    if isinstance(value, (int, np.integer)) and not isinstance(
        value, (bool, np.timedelta64)
    ):
        return int(value)
    raise TypeError("expected an exact integer")


def _integers(values, what, *, unsigned=False, household=False):
    """Build data and missing bits separately to prevent float inference."""
    dtype = getattr(values, "dtype", None)
    if dtype is not None and (
        isinstance(dtype, (pd.SparseDtype, pd.CategoricalDtype))
        or not (types.is_integer_dtype(dtype) or types.is_object_dtype(dtype))
    ):
        raise NewbornPacketRefused(f"{what} must hold integer IDs or counts")
    try:
        if np.ma.isMaskedArray(values):
            raise TypeError("masked integer array")
        low = 0 if unsigned else -(2**63)
        high = 2**64 if unsigned and household else 2**63
        data, mask = [], []
        for value in values:
            missing = _missing(value)
            number = 0 if missing else _integer(value)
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


def _numbers(series):
    """Name the column and its storage even when an object cell fails."""
    return _integers(
        series,
        f"{series.name} ({series.dtype})",
        unsigned=types.is_unsigned_integer_dtype(series.dtype),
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
            "marital_status must be a scalar string or missing"
        )


class _Roster:
    """Share a single position index between the packet and public reader."""

    def __init__(self, frame):
        self.frame = roster = _packet_frame(frame, "roster")
        if "person_id" not in roster:
            raise NewbornPacketRefused("the roster needs person_id")
        ids = _numbers(roster["person_id"])
        self.rows = {
            int(person): i
            for i, person in enumerate(ids)
            if person is not pd.NA
        }
        if len(self.rows) != len(roster):
            raise NewbornPacketRefused("roster needs unique nonmissing IDs")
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
            carry = column in _CARRIES
            categorical = isinstance(dtype, pd.CategoricalDtype)
            sparse = isinstance(dtype, pd.SparseDtype)
            if (
                isinstance(dtype, pd.IntervalDtype)
                or (sparse and column in _PACKET_FIELDS)
                or (carry and categorical)
                or (carry and not getattr(dtype, "isnative", True))
            ):
                raise NewbornPacketRefused(f"{column} cannot use {dtype}")
            if column in _PACKET_FLAGS:
                roster[column] = _flags(roster[column])
            elif column in _ROSTER_NUMBERS:
                roster[column] = _numbers(roster[column])
            elif types.is_integer_dtype(dtype):
                unsigned = types.is_unsigned_integer_dtype(dtype)
                target = "UInt64" if unsigned else "Int64"
                roster[column] = pd.array(roster[column], dtype=target)
            elif types.is_bool_dtype(dtype) and not categorical:
                roster[column] = roster[column].astype("boolean")


def _cell(frame, column, position):
    """Read by column so a neighboring float cannot round an ID."""
    value = frame[column].iat[position] if column in frame else None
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
    parents = _second_parents(roster, mothers, _normalized_state(marital))
    return {mother: found[:2] for mother, found in parents.items()}


def _normalized_state(marital):
    """Keep all years for allocation, including rows outside the lookup."""
    state = _state_frame(marital)
    _check_status(state)
    if len(state) and "person_id" not in state:
        raise NewbornPacketRefused("marital state needs person_id")
    for column in ("person_id", "year", *_LINK_YEARS, *_STATE_LINKS):
        if column in state:
            state[column] = _numbers(state[column])
    return state


def _second_parents(roster, mothers, state):
    """Give each mother a link or a reason, and a spouse who just died."""
    dated = "year" in state and "year" in roster.frame
    rows = {}
    if len(state):
        years = state["year"].array if dated else None
        for i, person in enumerate(state["person_id"]):
            if person is pd.NA:
                raise NewbornPacketRefused("state needs nonmissing IDs")
            if dated and years[i] is pd.NA:
                continue
            key = int(person), int(years[i]) if dated else None
            # Only a duplicate for a mother in her own year is ambiguous.
            rows[key] = -1 if key in rows else i

    result = {}
    for value in _integers(mothers, "mother IDs"):
        if value is pd.NA or int(value) not in roster.rows:
            raise NewbornPacketRefused("a mother is absent from the roster")
        mother = int(value)
        position = roster.rows[mother]
        year = _cell(roster.frame, "year", position) if dated else None
        row = rows.get((mother, year))
        if row is None:
            result[mother] = (pd.NA, UNLINKED_PARTNER_UNKNOWN, pd.NA)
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
            result[mother] = (link, pd.NA, pd.NA)
            continue
        late = _cell(state, "late_spouse_person_id", row)
        widowed = _cell(state, "widowhood_year", row)
        if link is None and late is not None and widowed is not None:
            birth_year = _cell(roster.frame, "year", position)
            if widowed == birth_year:
                if late == mother:
                    raise NewbornPacketRefused(
                        "a mother cannot be her own late spouse"
                    )
                result[mother] = (pd.NA, UNLINKED_PARTNER_DIED, late)
                continue
        abroad = (
            _cell(state, SPOUSE_ABROAD_COLUMN, row)
            if SPOUSE_ABROAD_COLUMN in state
            else _cell(roster.frame, SPOUSE_ABROAD_COLUMN, position)
        )
        status = _cell(state, "marital_status", row)
        if link is not None or abroad is not None:
            reason = UNLINKED_PARTNER_OUTSIDE_ROSTER
        elif status in _UNPARTNERED:
            reason = UNLINKED_UNPARTNERED
        else:
            reason = UNLINKED_PARTNER_UNKNOWN
        result[mother] = (pd.NA, reason, pd.NA)
    return result


def _male_draws(context, mothers, share):
    """Resolve every coordinate before drawing from the first stream."""
    try:
        mapping = context.person_ordinals
        if not isinstance(mapping, Mapping) or not all(
            mother in mapping for mother in mothers
        ):
            raise IdOrStreamCollision("a mother has no projection RNG ordinal")
        ordinals = [_integer(mapping[mother]) for mother in mothers]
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


def _check_links(frame, columns, start, stop):
    """Check whole columns against the predicted allocation before use."""
    for column in columns:
        if column in frame:
            links = frame[column].array.astype("Int64", copy=False)
            inside = links >= start
            # Every validated link fits int64, even when stop does not.
            if stop < 2**63:
                inside &= links < stop
            if inside.any():
                raise IdOrStreamCollision(f"newborn IDs overlap {column}")


def _allocate_child_ids(context, count, roster, state):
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
        _check_links(roster.frame, _ROSTER_LINKS, start, stop)
        _check_links(state, ("person_id", *_STATE_LINKS), start, stop)
        allocated = allocator.allocate(count)
        if type(allocated) not in (list, tuple) and not (
            type(allocated) is np.ndarray
            and allocated.dtype == np.int64
            and allocated.ndim == 1
        ):
            raise IdOrStreamCollision("invalid allocator result type or shape")
        ids = _integers(allocated, "child IDs", unsigned=unsigned)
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
    columns = [c for c in ("sex", "year", *_CARRIES) if c in roster.frame]
    maternal = roster.frame[columns].iloc[[roster.rows[m] for m in mothers]]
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
    years = _numbers(births["birth_year"])
    if years.isna().any():
        raise NewbornPacketRefused("a birth needs a birth_year")
    current = np.asarray(years == context.year, dtype=bool)
    if not current.any():
        return _unchanged(frame, marital)
    # Select by column, so that an unused one cannot stop a birth.
    ids = _numbers(births["parent_person_id"][current])
    orders = _numbers(births[BIRTH_ORDER_COLUMN][current])
    if ids.isna().any():
        raise NewbornPacketRefused("a birth needs a mother")
    if orders.isna().any() or (orders < 1).any():
        raise NewbornPacketRefused("birth_order must be a positive count")
    order = {int(m): int(n) for m, n in zip(ids, orders, strict=True)}
    if len(order) != len(ids):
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
    state = _normalized_state(marital)
    parents = _second_parents(roster, mothers, state)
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
        DECEASED_PARENT_COLUMN: [parents[m][2] for m in mothers],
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
    packet["person_id"] = _allocate_child_ids(context, count, roster, state)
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
            settle_marital_state(frame, context, marital),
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
