"""The words of the joined run's tables, and the checks of a year.

Every piece of the joined run reads and writes these tables. A month is
12 x year + month - 1, as in :mod:`populace_dynamics.joined.run_calendar`.
The types are pandas' names, "text" for text of any text type and "text?" for
text that can be missing; "Int64" and "boolean" cells can be missing too. A
missing cell never stands for 0 or for false.

**The roster** has a row for each person alive on 31 December of ``year``.
Its columns come in the groups of :data:`ROSTER`. A later piece adds a group
there, and its words to :data:`WORDS`. What a missing cell means:

* ``source_person_id``, ``source_year``, ``support_clone_index``: born in the
  run, or arrived.
* ``spouse_person_id``: no spouse with a row. ``no_link_reason``: no reason
  needed. ``widowhood_year``: never widowed, or unknown at the start.
  ``late_spouse_person_id``: unknown.
* ``parent_person_id``, ``second_parent_person_id``: unknown.
* the ``di_`` years and the age: never, or unknown at the start.
* ``claim_plan``: nobody has asked yet. ``claim_age_months``,
  ``claim_at_fra``, ``claim_year``: the same, or the plan has no month.

``claim_plan`` is "file" for a benefit already claimed at the start, "drawn"
for a planned month, past or ahead, "never" for people of 70 or over who were
unpaid at the start, and "no_month_left". ``claim_year`` is the year of the
plan's month, also when it lies ahead. ``earnings`` are dollars of ``year``.

**The other tables** are in :data:`TABLES`, and their keys in :data:`KEYS`. In
``events`` a "partner_death" is that of a partner without a row, and
``person_id`` is the survivor.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd

from populace_dynamics.engine.di_entitlement import DI_EVENTS
from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_BIRTH,
    ENTRY_KIND_IMMIGRANT,
)
from populace_dynamics.joined.run_calendar import JoinedRunError
from populace_dynamics.track_b.gross_benefits import Role

__all__ = [
    "KEYS",
    "ROSTER",
    "STAGE_1",
    "TABLES",
    "WORDS",
    "check_rows",
    "empty_rows",
]

#: The roster's groups of columns, with their types.
ROSTER: dict[str, dict[str, str]] = {
    "core": {
        "person_id": "int64",
        "year": "int64",
        "birth_year": "int64",
        "birth_month": "int64",
        "birth_day": "int64",
        "birth_date_drawn": "bool",
        "age": "int64",
        "sex": "text",
        "weight": "float64",
        "household_id": "int64",
        "entry_kind": "text",
        "source_person_id": "text?",
        "source_year": "Int64",
        "support_clone_index": "Int64",
    },
    "marriage": {
        "marital_status": "text",
        "spouse_person_id": "Int64",
        "no_link_reason": "text?",
        "widowhood_year": "Int64",
        "late_spouse_person_id": "Int64",
    },
    "parents": {
        "parent_person_id": "Int64",
        "second_parent_person_id": "Int64",
    },
    "disability": {
        "di_entitled": "bool",
        "di_award_year": "Int64",
        "di_award_age": "Int64",
        "di_recovery_year": "Int64",
        "di_conversion_year": "Int64",
        "di_converted": "bool",
        "di_event": "text",
    },
    "claims": {
        "claim_plan": "text?",
        "claim_age_months": "Int64",
        "claim_at_fra": "boolean",
        "claimed": "bool",
        "claim_year": "Int64",
    },
    "pay": {"earnings": "float64"},
}
#: The groups that the first pieces of the run hand on.
STAGE_1 = ("core", "marriage", "parents", "disability", "claims", "pay")

#: The other tables' columns, with their types.
TABLES: dict[str, dict[str, str]] = {
    "events": {
        "year": "int64",
        "month": "Int64",
        "kind": "text",
        "person_id": "int64",
        "other_person_id": "Int64",
        "source": "text",
    },
    "marriages": {
        "person_id": "int64",
        "spouse_person_id": "int64",
        "start_month": "int64",
        "end_month": "Int64",
        "ended": "text",
        "known": "bool",
    },
    "past_pay": {
        "person_id": "int64",
        "year": "int64",
        "labor": "float64",
        "labor_origin": "text",
        "labor_note": "text?",
    },
    "awards": {"person_id": "int64", "award_month": "int64"},
    "facts": {
        "person_id": "int64",
        "birth_month": "int64",
        "birth_day": "int64",
        "birth_date_drawn": "bool",
        "source_person_id": "text?",
        "parent_person_id": "Int64",
        "second_parent_person_id": "Int64",
        "di_award_year": "Int64",
        "di_award_age": "Int64",
        "claim_plan": "text?",
        "claim_age_months": "Int64",
        "claim_at_fra": "boolean",
        "earnings": "float64",
    },
    "records": {
        "worker_id": "int64",
        "basis": "text",
        "kind": "text",
        "eligibility_year": "int64",
        "eligibility_dimes": "int64",
        "aime": "Int64",
        "first_month": "int64",
        "reduction_months": "int64",
        "credit_months": "int64",
        "first_disability_month": "Int64",
        "insured": "text",
    },
    "file_amounts": {
        "person_id": "int64",
        "kind": "text",
        "role": "text",
        "dollars": "float64",
        "worker_id": "Int64",
        "care_child_person_id": "Int64",
        "last_month": "Int64",
        "reason": "text",
    },
    "places": {
        "worker_id": "int64",
        "person_id": "int64",
        "role": "text",
        "reduction_months": "int64",
        "first_month": "Int64",
        "care_child_person_id": "Int64",
        "own_benefit_first": "boolean",
    },
    "closed_rights": {
        "worker_id": "int64",
        "person_id": "int64",
        "relation": "text",
    },
}
#: The columns in which no two rows of a table agree.
KEYS: dict[str, tuple[str, ...]] = {
    "events": (),
    "marriages": ("person_id", "start_month"),
    "past_pay": ("person_id", "year"),
    "awards": ("person_id",),
    "facts": ("person_id",),
    "records": ("worker_id",),
    "file_amounts": ("person_id", "kind"),
    "places": ("worker_id", "person_id"),
    "closed_rights": ("worker_id", "person_id"),
}

_PLANS = ("file", "drawn", "never", "no_month_left")
#: The words of each text column. A text column without words, such as
#: ``reason``, takes any text that isn't empty.
WORDS: dict[str, dict[str, tuple[str, ...]]] = {
    "roster": {
        "sex": ("female", "male"),
        "entry_kind": ("incumbent", ENTRY_KIND_BIRTH, ENTRY_KIND_IMMIGRANT),
        "marital_status": ("never_married", "married", "divorced", "widowed"),
        "no_link_reason": (
            "separated",
            "spouse_absent",
            "link_missing",
            "abroad",
        ),
        "di_event": DI_EVENTS,
        "claim_plan": _PLANS,
    },
    "events": {
        "kind": (
            "birth",
            "arrival",
            "death",
            "partner_death",
            "departure",
            "wedding",
            "divorce",
            "award",
            "recovery",
        ),
        "source": ("drawn", "given", "file"),
    },
    "marriages": {"ended": ("", "divorce", "death")},
    "past_pay": {
        "labor_origin": ("reported", "projected", "filled", "unknown")
    },
    "facts": {"claim_plan": _PLANS},
    "records": {
        "basis": ("file", "career"),
        "kind": ("retirement", "disability", "survivor"),
        "insured": ("fully", "currently_only", "no"),
    },
    "file_amounts": {
        "kind": ("own", "survivors", "dependents"),
        "role": ("worker", "adult", "carer", "child", "adult_child"),
    },
    "places": {"role": tuple(role.value for role in Role)},
    "closed_rights": {"relation": ("spouse", "former_spouse", "child")},
}
_TEXT = ("object", "str", "string")


def _refuse(faults: Mapping[str, object]) -> None:
    """Stop if a rule is broken: name all of them and count their rows.

    The error's code is the first broken rule. A rule's words after a space
    go into the detail alone.
    """
    counts = {rule: int(np.sum(rows)) for rule, rows in faults.items()}
    broken = [f"{rule} in {n} row(s)" for rule, n in counts.items() if n]
    if broken:
        raise JoinedRunError(broken[0].split()[0], "; ".join(broken))


def _check_columns(
    table: pd.DataFrame, columns: Mapping[str, str], *, only: bool = True
) -> None:
    """Refuse other columns or types; with ``only`` false, more can be there."""
    names = pd.Series(list(table.columns), dtype="object")
    kinds = {n: str(k) for n, k in zip(names, table.dtypes, strict=True)}
    wrong = {
        "missing": columns.keys() - kinds.keys(),
        "unknown": kinds.keys() - columns.keys() if only else (),
        "twice": set(names[names.duplicated()]),
        "of another type": {
            name
            for name, kind in columns.items()
            if name in kinds
            and kinds[name]
            not in (_TEXT if kind.startswith("text") else (kind,))
        },
    }
    found = [
        f"{what}: {', '.join(sorted(map(str, names)))}"
        for what, names in wrong.items()
        if names
    ]
    if found:
        raise JoinedRunError("WRONG_COLUMNS", "; ".join(found))


def _bad_words(
    table: pd.DataFrame,
    columns: Mapping[str, str],
    words: Mapping[str, tuple[str, ...]],
) -> dict[str, np.ndarray]:
    """For each text column, the rows whose text isn't one of its words."""
    faults = {}
    for name, kind in columns.items():
        if not kind.startswith("text"):
            continue
        cells = table[name]
        if name in words:
            good = cells.isin(words[name]).to_numpy(dtype=bool)
        else:
            good = np.array(
                [isinstance(cell, str) and cell != "" for cell in cells],
                dtype=bool,
            )
        if kind == "text?":
            good = good | cells.isna().to_numpy(dtype=bool)
        faults[f"BAD_WORD ({name})"] = ~good
    return faults


def _columns_of(name: str) -> dict[str, str]:
    if name not in TABLES:
        raise JoinedRunError("UNKNOWN_TABLE", f"there is no table {name!r}")
    return TABLES[name]


def check_rows(name: str, table: pd.DataFrame) -> None:
    """Refuse a table that hasn't the columns, types, words or key of ``name``.

    ``name`` is one of :data:`TABLES`. The order of the columns is free.
    """
    columns = _columns_of(name)
    _check_columns(table, columns)
    faults = _bad_words(table, columns, WORDS.get(name, {}))
    key = list(KEYS[name])
    if key:
        faults["REPEATED_KEY"] = table.duplicated(key)
    _refuse(faults)


def empty_rows(name: str) -> pd.DataFrame:
    """The table ``name`` of :data:`TABLES` without rows, in its types."""
    return pd.DataFrame(
        {
            column: pd.Series(
                dtype="object" if kind.startswith("text") else kind
            )
            for column, kind in _columns_of(name).items()
        }
    )
