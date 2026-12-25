"""Build scheduled-entry metadata and its allocator as one owned bundle.

Implement ``docs/design/open_population.md`` §§2.1, 2.3, 3.1 (OP1) and 7,
approved in ruling d1925. ``engine/loop.py:226–250`` validates schedule
coordinates and repeated IDs, and ``:271–286`` activates entrants before
mortality. ``engine/entrant_schedule.py:457–507`` requires validation on the
exact projection metadata because the sealed loop does not check allocator
reachability. Entries are declared by the harness when activated, so an
entrant who exits that year retains both explicit events.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from copy import deepcopy
from numbers import Integral
from typing import Any

import numpy as np
import pandas as pd

from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_COLUMN,
    ENTRY_KIND_IMMIGRANT,
    EntrantSchedule,
    validate_projection_allocator,
)
from populace_dynamics.engine.loop import (
    SCHEDULED_ENTRIES_KEY,
    SyntheticPersonIdAllocator,
)
from populace_dynamics.open_population.errors import (
    IdOrStreamCollision,
    OpenPopulationError,
)

ScheduleBuilder = Callable[
    [SyntheticPersonIdAllocator], EntrantSchedule | Mapping[int, pd.DataFrame]
]
#: Where the returned metadata keeps the schedule's own record.  None says
#: that somebody handed in frames without one.
SCHEDULE_PROVENANCE_KEY = "scheduled_entries_provenance"
_INT64_MAX = np.iinfo(np.int64).max
_INT64_MIN = np.iinfo(np.int64).min


class ScheduleIntegerLoss(OpenPopulationError):
    """Refuse a schedule whose roster join changes an integer."""

    code = "SCHEDULE_INTEGER_LOSS"


class ReservedIdsUnstated(OpenPopulationError):
    """Refuse a run that doesn't say which person IDs are taken."""

    code = "RESERVED_IDS_UNSTATED"


def _reserved(reserved_real_ids: Iterable[int] | None) -> frozenset[int]:
    """Read the caller's list; only a list that is there can be empty."""
    if reserved_real_ids is None:
        raise ReservedIdsUnstated(
            "pass every ID of the source file as reserved_real_ids, or () "
            "if nobody was left out; after a restart that's every number "
            "that the first run ever gave out"
        )
    # An empty text or table is no list of nobody, and bytes read as numbers.
    if isinstance(
        reserved_real_ids,
        (str, bytes, bytearray, Mapping, pd.DataFrame),
    ) or not isinstance(reserved_real_ids, Iterable):
        raise IdOrStreamCollision("reserved_real_ids must be a list of IDs")
    return frozenset(_ids(reserved_real_ids))


def _ids(values: Iterable[object]) -> list[int]:
    """Validate signed IDs for the design §§2.1 and 7 allocator contract."""
    result = []
    for value in values:
        if (
            isinstance(value, (bool, np.bool_, np.timedelta64))
            or not isinstance(value, Integral)
            or not _INT64_MIN <= int(value) <= _INT64_MAX
        ):
            raise IdOrStreamCollision(
                "person IDs must be signed int64 integers"
            )
        result.append(int(value))
    return result


def _frames(
    frames: Mapping[int, pd.DataFrame],
) -> dict[int, pd.DataFrame]:
    """Copy and label scheduled cohorts under design §§2.3 and 7."""
    if not isinstance(frames, Mapping):
        raise TypeError("scheduled entries must be a mapping")
    result = {}
    for raw_year, frame in frames.items():
        if isinstance(
            raw_year, (bool, np.bool_, np.timedelta64)
        ) or not isinstance(raw_year, Integral):
            raise ValueError("scheduled entry years must be integers")
        year = int(raw_year)
        if not isinstance(frame, pd.DataFrame):
            raise TypeError("scheduled entries must be pandas frames")
        if {"person_id", "year", "weight"} - set(frame.columns):
            raise ValueError(
                "scheduled entries need person_id, year and weight"
            )
        _ids(frame["person_id"])
        if frame.empty:
            continue
        if set(frame["year"]) != {year - 1}:
            raise ValueError(
                "scheduled entries must carry activation year - 1"
            )
        if (
            ENTRY_KIND_COLUMN in frame
            and not frame[ENTRY_KIND_COLUMN].eq(ENTRY_KIND_IMMIGRANT).all()
        ):
            raise ValueError("scheduled entries require immigrant_cohort kind")
        if "entry_year" in frame and not frame["entry_year"].eq(year).all():
            raise ValueError(
                "scheduled entry_year differs from activation year"
            )
        copied = frame.copy(deep=True)
        copied[ENTRY_KIND_COLUMN] = ENTRY_KIND_IMMIGRANT
        copied["entry_year"] = pd.Series(year, copied.index, dtype="Int64")
        result[year] = copied.sort_values(
            "person_id", kind="stable"
        ).reset_index(drop=True)
    return dict(sorted(result.items()))


def _check_integers(original: pd.DataFrame, joined: pd.DataFrame) -> None:
    """Compare columns separately so a mixed row cannot promote integers."""
    for name, column in original.items():
        if name not in joined or column.dtype.kind not in "iuO":
            continue
        for i, (before, after) in enumerate(
            zip(column, joined[name], strict=True)
        ):
            if not pd.api.types.is_integer(before):
                continue
            # Python compares a float to an int exactly. NumPy can round
            # the integer to the nearest float before comparing them.
            if isinstance(after, np.generic):
                after = after.item()
            if pd.isna(after) or int(before) != after:
                person = original["person_id"].iloc[i]
                raise ScheduleIntegerLoss(
                    f"joining {name} changes person {person}"
                )


def _check_joins(
    opening: pd.DataFrame, cohorts: Mapping[int, pd.DataFrame]
) -> None:
    """Check the joins at engine/loop.py:149–152,281–283 before projection."""
    parts = [opening, *cohorts.values()]
    names = {
        name
        for part in parts
        for name, dtype in part.dtypes.items()
        if dtype.kind in "iuO"
    }
    columns = [part.loc[:, part.columns.isin(names)] for part in parts]
    joined = pd.concat(columns, ignore_index=True, sort=False)
    # A later object column can mask an earlier promotion to float in
    # the all-at-once join. Replay activation order for differing cohorts.
    if any(not part.dtypes.equals(columns[1].dtypes) for part in columns[2:]):
        current = columns[0]
        for cohort in columns[1:]:
            current = pd.concat(
                [current, cohort], ignore_index=True, sort=False
            )
        _compare_parts(parts, current)
    _compare_parts(parts, joined)


def _compare_parts(parts: list[pd.DataFrame], joined: pd.DataFrame) -> None:
    start = 0
    for part in parts:
        _check_integers(part, joined.iloc[start : start + len(part)])
        start += len(part)


def prepare_scheduled_entries(
    initial_slice: pd.DataFrame,
    *,
    frames: Mapping[int, pd.DataFrame] | None = None,
    schedule_builder: ScheduleBuilder | None = None,
    metadata: Mapping[str, Any] | None = None,
    reserved_real_ids: Iterable[int] | None = None,
) -> dict[str, Any]:
    """Return fresh metadata owning one allocator and copied entrant frames.

    A builder receives the exact allocator placed in the returned metadata.
    It can call ``build_entrant_schedule`` unchanged. Already-built frames
    retain their IDs, and the fresh allocation cursor starts above them.
    Both paths refuse any integer loss when joining the opening roster and
    cohorts, including integers in object columns. Float joins that preserve
    the values pass. This check does not change the caller's storage.

    ``reserved_real_ids`` has no default: leaving it out is refused. A
    number that belongs to somebody outside ``initial_slice`` would
    otherwise go to a newborn. The metadata keeps a built schedule's
    ``provenance`` under ``SCHEDULE_PROVENANCE_KEY``.
    """
    reserved = _reserved(reserved_real_ids)
    if frames is not None and schedule_builder is not None:
        raise ValueError("provide frames or schedule_builder, not both")
    prepared = dict(metadata or {})
    owned = {
        SCHEDULED_ENTRIES_KEY,
        SCHEDULE_PROVENANCE_KEY,
        "synthetic_id_allocator",
    }
    if owned & prepared.keys():
        raise IdOrStreamCollision(
            "metadata cannot supply a separate schedule or allocator"
        )
    initial_ids = _ids(initial_slice["person_id"])
    provenance = None
    normalized = _frames(frames) if frames is not None else {}
    known = list(initial_ids)
    known.extend(
        person_id
        for cohort in normalized.values()
        for person_id in _ids(cohort["person_id"])
    )
    if len(known) != len(set(known)):
        raise IdOrStreamCollision("initial and scheduled person IDs overlap")
    if (set(known) - set(initial_ids)) & reserved:
        raise IdOrStreamCollision("scheduled IDs overlap reserved real IDs")
    # Match the sealed loop's signed-ID convention (loop.py:251–253).
    cursor = max([*known, *reserved], default=0) + 1
    if cursor > _INT64_MAX:
        raise IdOrStreamCollision(
            "no signed-int64 ID remains above the roster"
        )
    allocator = SyntheticPersonIdAllocator(cursor, reserved_real_ids=reserved)
    if schedule_builder is not None:
        built = schedule_builder(allocator)
        if isinstance(built, EntrantSchedule):
            provenance = deepcopy(built.provenance)
            built = built.frames
        normalized = _frames(built)
        known = list(initial_ids)
        known.extend(
            person_id
            for cohort in normalized.values()
            for person_id in _ids(cohort["person_id"])
        )
        if len(known) != len(set(known)):
            raise IdOrStreamCollision(
                "initial and scheduled person IDs overlap"
            )
        scheduled_ids = set(known) - set(initial_ids)
        if allocator.next_id - cursor != len(
            scheduled_ids
        ) or scheduled_ids != set(range(cursor, allocator.next_id)):
            raise IdOrStreamCollision(
                "schedule builder did not use the projection allocator"
            )
    if normalized:
        _check_joins(initial_slice, normalized)
    prepared[SCHEDULED_ENTRIES_KEY] = normalized
    prepared[SCHEDULE_PROVENANCE_KEY] = provenance
    prepared["synthetic_id_allocator"] = allocator
    try:
        validate_projection_allocator(initial_ids, prepared)
    except (TypeError, ValueError) as error:
        raise IdOrStreamCollision(str(error)) from error
    return prepared
