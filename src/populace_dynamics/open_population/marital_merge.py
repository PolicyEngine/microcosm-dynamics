"""Write the year's marital result into the frame that a birth step carries.

The loop carries only the fertility slot's frame into the next year
(``engine/loop.py:309–322``).  A birth step that leaves the marital result
out keeps a widow ``married``, and next year she's widowed again.  Every
birth step of this package and ``baselines/fertility.py`` therefore calls
:func:`settle_marital_state` first, before it asks anybody about a birth.
After the children are added it would be too late: they aren't in the
marital result.

Settling twice changes nothing, so a run may also keep
``cola_track_a.adapters.adopt_marital_state`` in front.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from populace_dynamics.engine.loop import MaritalStepResult, PeriodContext
from populace_dynamics.open_population.conventions import (
    SPOUSE_ABROAD_COLUMN,
    SPOUSE_ABROAD_YEAR_COLUMN,
)
from populace_dynamics.open_population.errors import OpenPopulationError

__all__ = [
    "MARITAL_STATE_COLUMNS",
    "MaritalColumnUnknown",
    "MaritalStateIncomplete",
    "settle_marital_state",
]

#: What a marital step may say about a person: Track A's columns
#: (``cola_track_a/opening.py``), the partner link that the newborn packet
#: reads, the records of a spouse abroad, the joined run's reason for a
#: missing link and year of the wedding, and the fitted family model's own
#: columns (``engine/assembly.py:301–318``).
MARITAL_STATE_COLUMNS: tuple[str, ...] = (
    "marital_status",
    "spouse_person_id",
    "widowhood_year",
    "late_spouse_person_id",
    "widowed_in_projection",
    "partner_person_id",
    SPOUSE_ABROAD_COLUMN,
    SPOUSE_ABROAD_YEAR_COLUMN,
    "no_link_reason",
    "marriage_year",
    "marital_state",
    "marriage_order",
    "marriage_duration",
    "years_since_dissolution",
)
_KEYS = ("person_id", "year")
#: Facts about a person that a marital result may repeat without the frame
#: having them (``data/transitions.py`` lists the fitted model's).
_REPEATED = (
    "age",
    "sex",
    "birth_year",
    "weight",
    "start_weight",
    "household_id",
)


class MaritalStateIncomplete(OpenPopulationError):
    """Refuse a marital result that doesn't cover the year's people once."""

    code = "MARITAL_STATE_INCOMPLETE"


class MaritalColumnUnknown(OpenPopulationError):
    """Refuse a marital column that the frame can't carry forward."""

    code = "MARITAL_COLUMN_UNKNOWN"


def _positions(state: pd.DataFrame, frame: pd.DataFrame, year: int):
    """The row of ``state`` for each row of ``frame``."""
    if "person_id" not in frame:
        raise MaritalStateIncomplete("the frame has no person_id")
    people = pd.Index(state["person_id"])
    ids = pd.Index(frame["person_id"])
    for label, index in (("marital result", people), ("frame", ids)):
        if index.hasnans or not index.is_unique:
            raise MaritalStateIncomplete(
                f"the {label} of {year} names a person twice or not at all"
            )
    positions = people.get_indexer(ids)
    absent = int((positions < 0).sum())
    unknown = len(people) - (len(ids) - absent)
    if absent or unknown:
        raise MaritalStateIncomplete(
            f"the marital result of {year} lacks {absent} people of the "
            f"frame and names {unknown} others"
        )
    return positions


def _same(left: pd.Series, right: pd.Series) -> bool:
    """Equal values and equal gaps, whatever the storage."""
    gaps = left.isna().to_numpy()
    if not np.array_equal(gaps, right.isna().to_numpy()):
        return False
    first = left.astype(object).to_numpy()[~gaps]
    second = right.astype(object).to_numpy()[~gaps]
    return all(a == b for a, b in zip(first, second, strict=True))


def _stored(values: pd.Series, dtype: object, name: str) -> pd.Series:
    """``values`` in the frame's storage, or a refusal if they don't fit."""
    try:
        stored = values.astype(dtype)
        fits = _same(values, stored)
    except (TypeError, ValueError, OverflowError) as error:
        raise MaritalColumnUnknown(
            f"{name} doesn't fit the frame's {dtype}"
        ) from error
    if not fits:
        # For example a status that a categorical column doesn't list.
        raise MaritalColumnUnknown(f"{name} doesn't fit the frame's {dtype}")
    return stored


def settle_marital_state(
    frame: pd.DataFrame, context: PeriodContext, marital: MaritalStepResult
) -> pd.DataFrame:
    """``frame`` with this year's marital columns from ``marital``.

    An empty result (``no_marital_transitions``) leaves the frame as it is.
    Otherwise the rows of ``context.year`` have to name exactly the
    frame's people.  Every marital column that both have is written, in the
    frame's row order and dtype.  A column that only the result has is
    refused, because the loop would forget it, and so is a result that
    changes something about a person that isn't marital.
    """
    result = getattr(marital, "sim_years", None)
    if not isinstance(result, pd.DataFrame):
        raise MaritalStateIncomplete("the marital result has no sim_years")
    if result.empty:
        return frame
    for label, columns in (("result", result), ("frame", frame)):
        if not columns.columns.is_unique:
            raise MaritalStateIncomplete(
                f"the marital {label} has a column twice"
            )
    missing = [name for name in _KEYS if name not in result]
    if missing:
        raise MaritalStateIncomplete(f"the marital result lacks {missing}")
    year = int(context.year)
    rows = result["year"].eq(year).fillna(False).to_numpy(dtype=bool)
    state = result.loc[rows]
    order = _positions(state, frame, year)

    lost = [
        str(name)
        for name in state
        if name not in frame and name not in (*_KEYS, *_REPEATED)
    ]
    if lost:
        raise MaritalColumnUnknown(
            f"the frame has no column for {lost}, so the next year would "
            "forget it"
        )
    settled = frame.copy()
    for name in state:
        if name in _KEYS or name not in frame:
            continue
        # Take by position: a map through missing values rounds large IDs.
        values = pd.Series(state[name].array.take(order), index=frame.index)
        if name in MARITAL_STATE_COLUMNS:
            settled[name] = _stored(values, frame[name].dtype, str(name))
        elif not _same(values, frame[name]):
            raise MaritalColumnUnknown(
                f"the marital result changed {name}, which isn't marital"
            )
    return settled
