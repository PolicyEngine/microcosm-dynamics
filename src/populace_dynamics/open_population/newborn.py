"""Append the newborn entry packet from design §§2.2, 3.1 (OP2) and 7.

Implement ``docs/design/open_population.md`` §§5.4 and 6.1, approved in
ruling d1925. Keep the allocation and maternal carries of
``engine/steps.py:485–507``. A newborn receives its ordinal only at year end
(``engine/loop.py:358–360``), so its sex stream uses its mother's ordinal.
The surrounding ``BirthEntryAdapter`` owns entry provenance and accounting.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from numbers import Integral, Real
from types import MappingProxyType

import numpy as np
import pandas as pd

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
    if "person_id" not in frame:
        raise NewbornPacketRefused("the roster needs unique person IDs")
    roster = frame.copy()
    roster["person_id"] = _integers(
        roster["person_id"], "roster IDs", strict=True
    )
    if (
        roster["person_id"].isna().any()
        or roster["person_id"].duplicated().any()
    ):
        raise NewbornPacketRefused("the roster needs unique person IDs")
    for column in ("year", SPOUSE_ABROAD_COLUMN):
        if column in roster:
            roster[column] = _integers(roster[column], column)
    roster = roster.set_index("person_id", drop=False)
    state = marital.sim_years.copy()
    if not state.empty and "person_id" not in state:
        raise NewbornPacketRefused("marital state needs person_id")
    for column in (
        "person_id",
        "year",
        "spouse_person_id",
        "partner_person_id",
        SPOUSE_ABROAD_COLUMN,
    ):
        if column in state:
            state[column] = _integers(state[column], column)
    result = {}
    for mother in mothers:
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
        elif pd.isna(status) or status == "married":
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


def _reader_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Give the reader private cells, including nested Python objects."""
    copied = frame.copy()
    # DataFrame.copy copies object references even with deep=True.
    for column, dtype in frame.dtypes.items():
        if pd.api.types.is_object_dtype(dtype):
            copied[column] = pd.Series(
                deepcopy(frame[column].tolist()),
                index=copied.index,
                dtype=object,
            )
    return copied


def _reader_state(marital: MaritalStepResult) -> MaritalStepResult:
    """Isolate the reader's entire marital result (engine/loop.py:67–76)."""
    return MaritalStepResult(
        sim_years=_reader_frame(marital.sim_years),
        births=_reader_frame(marital.births),
        panel=(
            _reader_frame(marital.panel)
            if isinstance(marital.panel, pd.DataFrame)
            else deepcopy(marital.panel)
        ),
        weighted_events=_reader_frame(marital.weighted_events),
        exposure=_reader_frame(marital.exposure),
        modifier_check=deepcopy(dict(marital.modifier_check)),
    )


def _allocate_child_ids(
    context: PeriodContext, count: int, roster: pd.Index
) -> pd.arrays.IntegerArray:
    """Verify both ends of the allocation in ``engine/loop.py:43–64``.

    Check the range against incumbents before consuming IDs. Requiring the
    exact same range afterwards also rules out any reused roster ID
    (design §8, open_population.md:470).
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
            or any(start <= person < stop for person in roster)
        ):
            raise IdOrStreamCollision(
                "newborn IDs overlap or exceed the namespace"
            )
        ids = _integers(allocator.allocate(count), "child IDs", strict=True)
        end = allocator.next_id
    except IdOrStreamCollision:
        raise
    except (
        AttributeError,
        RuntimeError,
        TypeError,
        ValueError,
        OverflowError,
    ) as error:
        raise IdOrStreamCollision(
            "newborn IDs need a safe projection allocator"
        ) from error
    if len(ids) != count:
        raise IdOrStreamCollision(
            "the allocator returned the wrong number of IDs"
        )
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
    if births.empty:
        return frame.copy()
    required = {"parent_person_id", "birth_year", BIRTH_ORDER_COLUMN}
    if required - set(births.columns):
        raise NewbornPacketRefused("births need mother, year and birth_order")
    years = _integers(births["birth_year"], "birth years")
    current = births.loc[years == context.year].copy()
    if current.empty:
        return frame.copy()
    if {"person_id", "year", "age", "sex"} - set(frame.columns):
        raise NewbornPacketRefused(
            "the roster needs person_id, year, age and sex"
        )
    existing = frame.copy()
    existing["person_id"] = _integers(
        frame["person_id"], "roster IDs", strict=True
    )
    if (
        existing["person_id"].isna().any()
        or existing["person_id"].duplicated().any()
    ):
        raise NewbornPacketRefused("the roster needs unique nonmissing IDs")
    current["parent_person_id"] = _integers(
        current["parent_person_id"], "mother IDs", strict=True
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
            parent_rows = second_parents(
                _reader_frame(frame), list(mothers), _reader_state(marital)
            )
        except OpenPopulationError:
            raise
        except (AttributeError, TypeError, ValueError) as error:
            raise NewbornPacketRefused(
                "the second-parent reader failed"
            ) from error
    if not isinstance(parent_rows, Mapping):
        raise NewbornPacketRefused("the second-parent reader needs a mapping")
    links, reasons = [], []
    for mother in mothers:
        try:
            if mother not in parent_rows:
                raise KeyError(mother)
            pair = parent_rows[mother]
            if not isinstance(pair, (tuple, list)) or len(pair) != 2:
                raise TypeError("a second-parent result needs a pair")
            link, reason = pair
            if not all(pd.api.types.is_scalar(value) for value in pair):
                raise TypeError("a second-parent pair needs scalar fields")
        except (AttributeError, KeyError, TypeError, ValueError) as error:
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
        if carried in frame:
            values = maternal[carried].reset_index(drop=True)
            packet[carried] = (
                _integers(values, "household IDs")
                if carried == "household_id"
                else values
            )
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
    flags = {"synthetic_entry", *OUT_OF_DOMAIN_COLUMNS.values()}
    for column in existing:
        if column == "person_id":
            continue
        if column in integer_columns or pd.api.types.is_integer_dtype(
            existing[column]
        ):
            existing[column] = _integers(existing[column], column)
        elif column in flags | {
            FOREIGN_BORN_COLUMN
        } or pd.api.types.is_bool_dtype(existing[column]):
            existing[column] = existing[column].astype("boolean")
    for column in packet:
        if column not in existing:
            existing[column] = pd.Series(
                False if column in flags else pd.NA,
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
