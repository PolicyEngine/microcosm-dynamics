"""Append the newborn entry packet from design §§2.2, 3.1 (OP2) and 7.

Implement ``docs/design/open_population.md`` §§5.4 and 6.1, approved in
ruling d1925. Keep the allocation and maternal carries of
``engine/steps.py:485–507``. A newborn receives its ordinal only at year end
(``engine/loop.py:358–360``), so its sex stream uses its mother's ordinal.
The surrounding ``BirthEntryAdapter`` owns entry provenance and accounting.

For a current birth the packet accepts the following inputs before allocation
(design §§5.4, 7, docs/design/open_population.md:361,446–447).

* Frames have unique columns and scalar marital statuses.
* Roster, marital and mother IDs are nonmissing integers in the signed 64-bit
  range. Use signed or unsigned NumPy integers, nullable Int64 or UInt64,
  or object columns containing integers. Matching unsigned IDs stay exact.
* Mothers and children take weight and start_weight from the same normalized
  columns. Signed and unsigned integer carries stay exact through entry.
* Synthetic entry, foreign birth and adult-domain flags hold booleans or
  integer 0 and 1. Nullable flags may also have missing values.
* The packet refuses NumPy masked arrays, even with a clear mask.

The packet checks these collaborator requirements.

* The allocator must advance its Python integer cursor by count and return
  its exact consecutive IDs with shape (count,). They must be absent from
  the roster, ordinal keys and reserved IDs (engine/loop.py:43–64,263–266).
* An injected reader gets a private mother list and detached copies of the
  roster and every marital field. They may contain immutable scalars (None,
  bool, int, float, complex, str, bytes, NumPy scalars, pandas NA, NaT,
  Timestamp and Timedelta, Decimal and Fraction), mappings, lists, tuples,
  sets, frozensets, pandas frames, series and indexes, and the MaritalPanel
  that engine/marital.py:433–440 returns. Rebuild cells, axes and attrs
  recursively. Labels must be immutable scalars or tuples of them. Refuse
  cycles, nesting beyond 32 containers and other types.
* The reader must enumerate each mother as a mapping key before any lookup.
  Indexing must preserve authoritative links and give a registered reason
  for each unlinked mother. Invalid packets raise NewbornPacketRefused.
  Unsafe allocations and missing streams raise IdOrStreamCollision.

Two limits apply.

* A reader's own OpenPopulationError, including AccountingIdentityError,
  propagates unchanged.
* The sealed concatenation (engine/loop.py:281–283) can promote mixed signed
  and unsigned IDs to floats. The packet refuses these IDs on a current
  birth. Assembly must normalize them beforehand
  (open_population/schedule.py:75,91–96 and
  open_population/harness.py:299–332).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, fields
from decimal import Decimal
from fractions import Fraction
from numbers import Integral, Real
from types import MappingProxyType

import numpy as np
import pandas as pd

from populace_dynamics.data.transitions import MaritalPanel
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

#: An assembly adapter supplies the remaining G inputs (design §6.1).
NEWBORN_G_FIELDS: Mapping[str, str] = MappingProxyType(
    {"person_id": "beneficiary_id", "birth_year": "birth_year"}
)
NEWBORN_G_WORKER_LINKS = ("parent_person_id", SECOND_PARENT_COLUMN)
_ENTRY_FLAGS = {"synthetic_entry", *OUT_OF_DOMAIN_COLUMNS.values()}
_PACKET_FLAGS = _ENTRY_FLAGS | {FOREIGN_BORN_COLUMN}


class NewbornPacketRefused(OpenPopulationError):
    """Refuse an incoherent maternal birth or second-parent packet (§7)."""

    code = "NEWBORN_PACKET_REFUSED"


@dataclass(frozen=True, slots=True)
class SexRatioPin:
    """Hold a required sex share and its explicit source (design §5.4)."""

    share_male: float
    source: ConventionSource

    def __post_init__(self) -> None:
        if isinstance(self.share_male, (bool, np.bool_)) or not isinstance(
            self.share_male, Real
        ):
            raise ValueError("the male share must be a real number")
        share = float(self.share_male)
        if not math.isfinite(share) or not 0 < share < 1:
            raise ValueError("the male share must lie strictly inside (0, 1)")
        if type(self.source) is not ConventionSource:
            raise TypeError("a sex ratio needs a ConventionSource")
        object.__setattr__(self, "share_male", share)


def _packet_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Check columns and work without pandas copying arbitrary attrs."""
    if not isinstance(frame, pd.DataFrame) or not frame.columns.is_unique:
        raise NewbornPacketRefused("packet frames need unique columns")
    return pd.DataFrame(frame, copy=False)


def _identity(values: pd.Series, what: str) -> pd.arrays.IntegerArray:
    """Require integer or object storage for person and mother IDs."""
    dtype = values.dtype
    if not (
        isinstance(dtype, np.dtype)
        and dtype.kind in "iuO"
        or isinstance(dtype, (pd.Int64Dtype, pd.UInt64Dtype))
    ):
        raise NewbornPacketRefused(f"{what} must hold integer IDs")
    return _integers(values, what, strict=True)


def _check_status(frame: pd.DataFrame) -> None:
    """Check statuses even when a link takes precedence over the status."""
    if "marital_status" in frame and not all(
        pd.api.types.is_scalar(value) for value in frame["marital_status"]
    ):
        raise NewbornPacketRefused("marital status must be scalar")


def read_second_parents(
    frame: pd.DataFrame,
    mothers: Iterable[int],
    marital: MaritalStepResult,
) -> dict[int, tuple[object, object]]:
    """Read links or registered reasons from authoritative state (§5.4).

    Return ``mother_id: (link, reason)``, with exactly one nonmissing value.
    A state with a ``year`` column counts only the mother's roster year.
    Treat a state without one as that year's snapshot. Refuse two rows for
    her in that year. ``cola_track_a/adapters.py:83–118`` supplies this shape.
    """
    roster = _packet_frame(frame)
    if "person_id" not in set(roster.columns):
        raise NewbornPacketRefused("the roster needs unique person IDs")
    roster["person_id"] = _identity(roster["person_id"], "roster IDs")
    if (
        roster["person_id"].isna().any()
        or roster["person_id"].duplicated().any()
    ):
        raise NewbornPacketRefused("the roster needs unique person IDs")
    for column in ("year", SPOUSE_ABROAD_COLUMN):
        if column in roster:
            roster[column] = _integers(roster[column], column)
    roster = roster.set_index("person_id", drop=False)
    state = _packet_frame(marital.sim_years)
    _check_status(roster)
    _check_status(state)
    if not state.empty and "person_id" not in set(state.columns):
        raise NewbornPacketRefused("marital state needs person_id")
    if not state.empty:
        state["person_id"] = _identity(state["person_id"], "marital IDs")
        if state["person_id"].isna().any():
            raise NewbornPacketRefused("marital state needs nonmissing IDs")
    for column in (
        "year",
        "spouse_person_id",
        "partner_person_id",
        SPOUSE_ABROAD_COLUMN,
    ):
        if column in state:
            state[column] = _integers(state[column], column)
    result = {}
    for mother in _integers(mothers, "mother IDs", strict=True):
        if mother not in roster.index:
            raise NewbornPacketRefused("a mother is absent from the roster")
        rows = (
            state.loc[state["person_id"].eq(mother)]
            if not state.empty
            else state
        )
        if "year" in state and "year" in roster:
            rows = rows.loc[rows["year"].eq(roster.loc[mother, "year"])]
        if len(rows) > 1:
            raise NewbornPacketRefused("a mother has duplicate marital rows")
        if rows.empty:
            result[mother] = (pd.NA, UNLINKED_PARTNER_UNKNOWN)
            continue
        spouse = (
            rows["spouse_person_id"].iloc[0]
            if "spouse_person_id" in rows
            else pd.NA
        )
        partner = (
            rows["partner_person_id"].iloc[0]
            if "partner_person_id" in rows
            else pd.NA
        )
        if pd.notna(spouse) and pd.notna(partner) and spouse != partner:
            raise NewbornPacketRefused("spouse and partner links conflict")
        link = spouse if pd.notna(spouse) else partner
        if pd.notna(link):
            if link == mother:
                raise NewbornPacketRefused("a mother cannot be her own parent")
            result[mother] = (
                (int(link), pd.NA)
                if link in roster.index
                else (pd.NA, UNLINKED_PARTNER_OUTSIDE_ROSTER)
            )
            continue
        abroad = (
            rows[SPOUSE_ABROAD_COLUMN].iloc[0]
            if SPOUSE_ABROAD_COLUMN in state
            else (
                roster.loc[mother, SPOUSE_ABROAD_COLUMN]
                if SPOUSE_ABROAD_COLUMN in roster
                else pd.NA
            )
        )
        status = (
            rows["marital_status"].iloc[0]
            if "marital_status" in rows
            else pd.NA
        )
        if pd.notna(abroad):
            reason = UNLINKED_PARTNER_OUTSIDE_ROSTER
        elif pd.isna(status) or (
            isinstance(status, str) and status == "married"
        ):
            reason = UNLINKED_PARTNER_UNKNOWN
        else:
            reason = UNLINKED_UNPARTNERED
        result[mother] = (pd.NA, reason)
    return result


def _integers(
    values: object, what: str, *, strict: bool = False
) -> pd.arrays.IntegerArray:
    """Validate scalar types before creating nullable integers.

    Strict inputs need integer types. Other fields may arrive as floats from
    ``engine/steps.py:485–507``. Admit only finite whole floats below 2**53
    in magnitude, where conversion is exact. Keep missing values missing.
    Convert dense NumPy and pandas nullable numeric columns at once. Apply
    the scalar rule to wider floats and other extension types.
    """
    try:
        if np.ma.isMaskedArray(values):
            raise TypeError("masked arrays cannot supply integers")
        dtype = getattr(values, "dtype", None)
        if isinstance(dtype, np.dtype) or isinstance(
            getattr(values, "array", values),
            (pd.arrays.IntegerArray, pd.arrays.FloatingArray),
        ):
            if dtype.kind in ("i", "u"):
                return pd.array(values, dtype="Int64")
            if dtype.kind == "f" and dtype.itemsize <= 8:
                return _whole_floats(values, strict)
        return _integers_by_value(values, strict)
    except (AttributeError, TypeError, ValueError, OverflowError) as error:
        raise NewbornPacketRefused(
            f"{what} must hold nullable integers"
        ) from error


def _whole_floats(values: object, strict: bool) -> pd.arrays.IntegerArray:
    """Convert a float column at once, under ``_integers_by_value``'s rule.

    A float of at most eight bytes converts to float64 exactly, so the
    checks below see each value as given.
    """
    floats = pd.array(values, dtype="Float64")
    data = floats.to_numpy(dtype=np.float64, na_value=0.0, copy=True)
    # A pandas floating array can carry a NaN with its mask bit clear.
    missing = floats.isna() | np.isnan(data)
    data[missing] = 0.0
    present = data[~missing]
    if present.size and (
        strict
        or not (np.abs(present) < 2**53).all()
        or not (present == np.trunc(present)).all()
    ):
        raise TypeError("an integer field cannot coerce this value")
    return pd.arrays.IntegerArray(data.astype(np.int64), missing)


def _integers_by_value(values: object, strict: bool) -> pd.arrays.IntegerArray:
    """Check and convert one value at a time under the shared integer rule."""
    if np.ma.isMaskedArray(values):
        raise TypeError("masked arrays cannot supply integers")
    integers = []
    for value in values:
        if not pd.api.types.is_scalar(value) or isinstance(
            value, (bool, np.bool_, np.timedelta64, np.datetime64)
        ):
            raise TypeError("an integer field needs numeric scalars")
        if pd.isna(value):
            integers.append(pd.NA)
        elif isinstance(value, Integral):
            integers.append(int(value))
        elif (
            not strict
            and isinstance(value, (float, np.floating))
            and np.isfinite(value)
            and abs(value) < 2**53
            and value == int(value)
        ):
            integers.append(int(value))
        else:
            raise TypeError("an integer field cannot coerce this value")
    return pd.array(integers, dtype="Int64")


def _flags(values: pd.Series) -> pd.arrays.BooleanArray:
    """Keep missing flags and reject truthiness or floating-point coercions."""
    if isinstance(values.dtype, pd.BooleanDtype) or values.dtype == bool:
        return pd.array(values, dtype="boolean")
    result = []
    for value in values:
        if isinstance(value, (bool, np.bool_)):
            result.append(bool(value))
        elif (
            isinstance(value, Integral)
            and not isinstance(value, np.timedelta64)
            and value in (0, 1)
        ):
            result.append(bool(value))
        elif (
            value is None
            or value is pd.NA
            or (isinstance(value, (float, np.floating)) and np.isnan(value))
        ):
            result.append(pd.NA)
        else:
            raise NewbornPacketRefused(f"{values.name} needs boolean flags")
    return pd.array(result, dtype="boolean")


def _normalize_roster(frame: pd.DataFrame) -> pd.DataFrame:
    """Normalize carries once before selecting mothers or making children."""
    existing = _packet_frame(frame)
    if {"person_id", "year", "age", "sex"} - set(existing.columns):
        raise NewbornPacketRefused(
            "the roster needs person_id, year, age and sex"
        )
    existing["person_id"] = _identity(existing["person_id"], "roster IDs")
    if (
        existing["person_id"].isna().any()
        or existing["person_id"].duplicated().any()
    ):
        raise NewbornPacketRefused("the roster needs unique nonmissing IDs")
    integer_columns = {
        "year",
        "age",
        "birth_year",
        "parent_person_id",
        SECOND_PARENT_COLUMN,
        BIRTH_ORDER_COLUMN,
        PARITY_COLUMN,
        "household_id",
        "spouse_person_id",
        "partner_person_id",
        SPOUSE_ABROAD_COLUMN,
        SPOUSE_ABROAD_YEAR_COLUMN,
        "widowhood_year",
        "late_spouse_person_id",
    }
    for column, dtype in existing.dtypes.items():
        if column == "person_id":
            continue
        if column in _PACKET_FLAGS:
            existing[column] = _flags(existing[column])
        elif column in ("weight", "start_weight"):
            if pd.api.types.is_integer_dtype(dtype):
                target = (
                    "UInt64"
                    if pd.api.types.is_unsigned_integer_dtype(dtype)
                    else "Int64"
                )
                existing[column] = pd.array(existing[column], dtype=target)
        elif column in integer_columns or pd.api.types.is_integer_dtype(dtype):
            existing[column] = _integers(existing[column], column)
        elif pd.api.types.is_bool_dtype(dtype):
            existing[column] = existing[column].astype("boolean")
    return existing


_SCALARS = (
    bool,
    int,
    float,
    complex,
    str,
    bytes,
    pd.Timestamp,
    pd.Timedelta,
    Decimal,
    Fraction,
)


class _ReaderView:
    """Rebuild only the supported tree, never invoking arbitrary copy hooks."""

    def __init__(self) -> None:
        self.active: set[int] = set()

    def rebuild(self, value, *, label=False):
        """Track the current path so repeated references remain legal."""
        if value is None or value is pd.NA or value is pd.NaT:
            return value
        if type(value) in _SCALARS:
            return value
        # A structured NumPy scalar can be a writable view onto its array.
        if (
            isinstance(value, np.generic)
            and type(value) is value.dtype.type
            and value.dtype.fields is None
        ):
            return value
        if label and type(value) is not tuple:
            raise NewbornPacketRefused("a reader index needs immutable labels")
        if id(value) in self.active:
            raise NewbornPacketRefused("the reader input contains a cycle")
        if len(self.active) >= 32:
            raise NewbornPacketRefused("the reader input is too deeply nested")
        self.active.add(id(value))
        try:
            if isinstance(value, Mapping):
                return {
                    self.rebuild(key): self.rebuild(item)
                    for key, item in value.items()
                }
            if type(value) in (list, tuple, set, frozenset):
                return type(value)(
                    self.rebuild(item, label=label) for item in value
                )
            if type(value) is MaritalPanel:
                return self._record(value, MaritalPanel)
            if isinstance(value, pd.Index):
                result = self._index(value)
            elif isinstance(value, pd.Series):
                result = self._column(value)
                result.index = self.rebuild(value.index)
                result.name = self.rebuild(value.name)
            elif isinstance(value, pd.DataFrame):
                frame = _packet_frame(value)
                result = pd.DataFrame(
                    {
                        i: self._column(series)
                        for i, (_, series) in enumerate(frame.items())
                    },
                    index=pd.RangeIndex(len(frame)),
                )
                result.index = self.rebuild(frame.index)
                result.columns = self.rebuild(frame.columns)
            else:
                raise NewbornPacketRefused("unsupported reader input")
            if hasattr(value, "attrs"):
                result.attrs = self.rebuild(value.attrs)
            return result
        finally:
            self.active.remove(id(value))

    def _column(self, series: pd.Series) -> pd.Series:
        """Rebuild object cells and give typed columns fresh storage."""
        if isinstance(series.dtype, pd.CategoricalDtype):
            return pd.Series(self._categorical(series.array))
        if isinstance(
            series.array,
            (
                pd.arrays.IntegerArray,
                pd.arrays.FloatingArray,
                pd.arrays.BooleanArray,
            ),
        ):
            # Keep missing bits separate from the underlying numeric data.
            return pd.Series(series.array.copy())
        return pd.Series(
            [self.rebuild(item) for item in series], dtype=series.dtype
        )

    def _categorical(self, values: pd.Categorical) -> pd.Categorical:
        """Detach even unused category labels."""
        return pd.Categorical.from_codes(
            values.codes.copy(),
            categories=self.rebuild(values.categories),
            ordered=values.ordered,
        )

    def _index(self, index: pd.Index) -> pd.Index:
        """Rebuild axis storage, including level codes and tuple labels."""
        names = [self.rebuild(name, label=True) for name in index.names]
        if isinstance(index, pd.MultiIndex):
            return pd.MultiIndex(
                levels=[self.rebuild(level) for level in index.levels],
                codes=[codes.copy() for codes in index.codes],
                names=names,
            )
        if isinstance(index, pd.RangeIndex):
            return pd.RangeIndex(
                index.start, index.stop, index.step, name=names[0]
            )
        if isinstance(index, pd.CategoricalIndex):
            return pd.CategoricalIndex(
                self._categorical(index.array), name=names[0]
            )
        return pd.Index(
            [self.rebuild(item, label=True) for item in index],
            dtype=index.dtype,
            name=names[0],
            tupleize_cols=False,
        )

    def marital(self, marital: MaritalStepResult) -> MaritalStepResult:
        """Include every field of engine/loop.py:67–76."""
        return self._record(marital, MaritalStepResult)

    def _record(self, value, kind):
        """Rebuild one sealed record, including fields added to it later."""
        return kind(
            **{
                field.name: self.rebuild(getattr(value, field.name))
                for field in fields(kind)
            }
        )


def _allocate_child_ids(
    context: PeriodContext, count: int, roster: pd.Index
) -> pd.arrays.IntegerArray:
    """Verify both ends of the allocation in ``engine/loop.py:43–64``.

    Check every prospective ID before allocation, including IDs of people
    who exited. Require the same range afterwards so a faulty allocator
    cannot substitute a used ID (design §8, open_population.md:470).
    """
    try:
        allocator = context.synthetic_id_allocator
        start = allocator.next_id
        # The loop starts with a Python int (engine/loop.py:251–256).
        # Fixed-width cursors can wrap when the allocator increments them.
        if type(start) is not int:
            raise IdOrStreamCollision(
                "the allocator cursor must be a Python integer"
            )
        stop = start + count
        if (
            start < np.iinfo(np.int64).min
            or stop - 1 > np.iinfo(np.int64).max
            or any(
                person in roster
                or person in context.person_ordinals
                or person in allocator.reserved_real_ids
                for person in range(start, stop)
            )
        ):
            raise IdOrStreamCollision(
                "newborn IDs overlap or exceed the namespace"
            )
        allocated = allocator.allocate(count)
        ids = _integers(allocated, "child IDs", strict=True)
        # Iteration can hide dimensions, for example on a frame.
        if (
            ids.shape != (count,)
            or getattr(allocated, "shape", ids.shape) != ids.shape
        ):
            raise IdOrStreamCollision("the allocator returned the wrong shape")
        end = allocator.next_id
    except IdOrStreamCollision:
        raise
    except Exception as error:
        # Any allocator failure leaves the namespace unverified (§8).
        raise IdOrStreamCollision(
            "newborn IDs need a safe projection allocator"
        ) from error
    if (
        ids.isna().any()
        or not (ids == np.arange(start, stop, dtype=np.int64)).all()
    ):
        raise IdOrStreamCollision("child IDs must match the requested range")
    if type(end) is not int or end != stop:
        raise IdOrStreamCollision("the allocator left an incorrect cursor")
    return ids


def append_newborn_packet(
    frame: pd.DataFrame,
    births: pd.DataFrame,
    context: PeriodContext,
    marital: MaritalStepResult,
    rng: np.random.Generator,
    *,
    sex_ratio: SexRatioPin,
    second_parents: Callable = read_second_parents,
) -> pd.DataFrame:
    """Materialize this year's maternal births without consuming ``rng``.

    Sort mothers before allocation to make IDs independent of birth-row
    order as well as roster order (design §7, open_population.md:446–447).
    Leave other roster fields missing on children, as in
    ``engine/steps.py:485–487`` (design §2.2).
    """
    if type(sex_ratio) is not SexRatioPin:
        raise TypeError("the newborn packet needs a SexRatioPin")
    births = _packet_frame(births)
    if births.empty:
        return frame.copy()
    required = {"parent_person_id", "birth_year", BIRTH_ORDER_COLUMN}
    if required - set(births.columns):
        raise NewbornPacketRefused("births need mother, year and birth_order")
    years = _integers(births["birth_year"], "birth years")
    current = births.loc[years == context.year].reset_index(drop=True)
    if current.empty:
        return frame.copy()
    try:
        existing = _normalize_roster(frame)
    except OpenPopulationError:
        raise
    except (AttributeError, TypeError, ValueError, OverflowError) as error:
        raise NewbornPacketRefused("invalid roster storage") from error
    current["parent_person_id"] = _identity(
        current["parent_person_id"], "mother IDs"
    )
    current[BIRTH_ORDER_COLUMN] = _integers(
        current[BIRTH_ORDER_COLUMN], "birth orders", strict=True
    )
    if current["parent_person_id"].isna().any():
        raise NewbornPacketRefused("a birth needs a mother")
    if (
        current[BIRTH_ORDER_COLUMN].isna().any()
        or (current[BIRTH_ORDER_COLUMN] < 1).any()
    ):
        raise NewbornPacketRefused("birth_order must be a positive count")
    if current["parent_person_id"].duplicated().any():
        raise NewbornPacketRefused("a mother has two births in one year")
    current = current.sort_values("parent_person_id").reset_index(drop=True)
    mothers = tuple(current["parent_person_id"].tolist())
    orders = tuple(current[BIRTH_ORDER_COLUMN].tolist())
    roster = existing.set_index("person_id", drop=False)
    if set(mothers) - set(roster.index):
        raise NewbornPacketRefused("a mother is absent from the roster")
    maternal = roster.loc[list(mothers)]
    if not maternal["sex"].eq("female").fillna(False).all():
        raise NewbornPacketRefused("a mother must have sex female")
    if not maternal["year"].eq(context.year).fillna(False).all():
        raise NewbornPacketRefused("a mother must be on the birth-year roster")

    canonical = read_second_parents(existing, mothers, marital)
    parent_rows = canonical
    if second_parents is not read_second_parents:
        # Keep the reader's edits separate from the authoritative inputs
        # and the order that pairs maternal attributes with each child.
        try:
            view = _ReaderView()
            parent_rows = second_parents(
                view.rebuild(frame), list(mothers), view.marital(marital)
            )
        except OpenPopulationError:
            raise
        except (
            AttributeError,
            LookupError,
            TypeError,
            ValueError,
            OverflowError,
        ) as error:
            raise NewbornPacketRefused(
                "the second-parent reader failed"
            ) from error
    if not isinstance(parent_rows, Mapping):
        raise NewbornPacketRefused("the second-parent reader needs a mapping")
    try:
        # Resolve every mother to the actual enumerated key before a
        # default-producing lookup can change the mapping.
        keys = {key: key for key in parent_rows.keys()}
        lookup_keys = tuple(keys[mother] for mother in mothers)
    except OpenPopulationError:
        raise
    except (AttributeError, LookupError, TypeError, ValueError) as error:
        raise NewbornPacketRefused(
            "the second-parent reader lost a mother"
        ) from error
    links, reasons = [], []
    for mother, key in zip(mothers, lookup_keys, strict=True):
        try:
            pair = parent_rows[key]
            if not isinstance(pair, (tuple, list)) or len(pair) != 2:
                raise TypeError("a second-parent result needs a pair")
            link, reason = pair
            if not all(pd.api.types.is_scalar(value) for value in pair):
                raise TypeError("a second-parent pair needs scalar fields")
        except OpenPopulationError:
            raise
        except (AttributeError, LookupError, TypeError, ValueError) as error:
            raise NewbornPacketRefused(
                "the second-parent reader lost a mother"
            ) from error
        link = _integers([link], "second-parent IDs")[0]
        linked, explained = pd.notna(link), pd.notna(reason)
        if linked == explained:
            raise NewbornPacketRefused(
                "a child needs exactly one link or reason"
            )
        if linked:
            if link == mother:
                raise NewbornPacketRefused("a mother cannot be her own parent")
            if link not in roster.index:
                raise NewbornPacketRefused(
                    "a linked second parent is off roster"
                )
        else:
            if not isinstance(reason, str):
                raise NewbornPacketRefused(
                    "the unlinked reason must be a string"
                )
            reason = str.__str__(reason)
            if reason not in UNLINKED_REASONS:
                raise NewbornPacketRefused(
                    "the unlinked reason is not registered"
                )
        canonical_link = canonical[mother][0]
        if pd.notna(canonical_link):
            if not linked or link != canonical_link:
                raise NewbornPacketRefused(
                    "the second-parent reader changed an authoritative link"
                )
        elif linked:
            raise NewbornPacketRefused(
                "the second-parent reader added an unauthoritative link"
            )
        links.append(link)
        reasons.append(reason)

    registry = context.rng_registry
    if registry is None:
        raise IdOrStreamCollision(
            "newborn sex needs the projection RNG registry"
        )
    try:
        uniforms = [
            registry.tagged_child_generator(
                context.period_index,
                ProjectionModule.FERTILITY,
                NEWBORN_SEX_STREAM_TAG,
                context.person_ordinals[mother],
            ).random()
            for mother in mothers
        ]
    except KeyError as error:
        raise IdOrStreamCollision(
            "a mother has no projection RNG ordinal"
        ) from error
    male = np.asarray(uniforms) < sex_ratio.share_male
    count = len(mothers)
    packet = pd.DataFrame(
        {
            "year": _integers([context.year] * count, "years"),
            "birth_year": _integers([context.year] * count, "birth years"),
            "age": _integers([0] * count, "ages"),
            "sex": np.where(male, "male", "female"),
            "parent_person_id": pd.array(mothers, dtype="Int64"),
            SECOND_PARENT_COLUMN: _integers(links, "second-parent IDs"),
            SECOND_PARENT_UNLINKED_COLUMN: pd.Series(reasons, dtype=object),
            BIRTH_ORDER_COLUMN: pd.array(orders, dtype="Int64"),
            "synthetic_entry": pd.array([True] * count, dtype="boolean"),
            **{
                column: pd.array([True] * count, dtype="boolean")
                for column in OUT_OF_DOMAIN_COLUMNS.values()
            },
            PARITY_COLUMN: _integers(
                [pd.NA if is_male else 0 for is_male in male], "parities"
            ),
            FOREIGN_BORN_COLUMN: pd.array([False] * count, dtype="boolean"),
        }
    )
    for carried in ("household_id", "weight", "start_weight"):
        if carried in maternal:
            packet[carried] = maternal[carried].reset_index(drop=True)
    for column in packet:
        if column not in existing:
            existing[column] = pd.Series(
                False if column in _ENTRY_FLAGS else pd.NA,
                index=existing.index,
                dtype=packet[column].dtype,
            )
    packet["person_id"] = _allocate_child_ids(context, count, roster.index)
    return pd.concat([existing, packet], ignore_index=True)


@dataclass(frozen=True)
class NewbornPacketStep:
    """Fill the fertility slot with the required packet convention (§3.1)."""

    sex_ratio: SexRatioPin
    second_parents: Callable = read_second_parents

    def __post_init__(self) -> None:
        if type(self.sex_ratio) is not SexRatioPin:
            raise TypeError("the newborn step needs a SexRatioPin")
        if not callable(self.second_parents):
            raise TypeError("the second-parent reader must be callable")

    def __call__(self, frame, context, marital, rng) -> pd.DataFrame:
        """Read births from the one authoritative marital result (§2.1)."""
        return append_newborn_packet(
            frame,
            marital.births,
            context,
            marital,
            rng,
            sex_ratio=self.sex_ratio,
            second_parents=self.second_parents,
        )

    def require_frozen(self) -> None:
        """Refuse an unfrozen sex share under design §8's source condition."""
        self.sex_ratio.source.require_frozen(
            ControlSourceUnavailable, "sex ratio"
        )
