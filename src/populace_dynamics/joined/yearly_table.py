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
  needed. ``widowhood_year``: never widowed, or unknown at the start or on
  arrival. ``late_spouse_person_id``: unknown, or without a row.
* ``parent_person_id``, ``second_parent_person_id``: unknown.
* the ``di_`` years and the age: never, or unknown at the start.
* ``claim_plan``: nobody has asked yet. ``claim_age_months``,
  ``claim_at_fra``, ``claim_year``: the same, or the plan has no month.

``claim_plan`` is "file" for a benefit already claimed at the start, "drawn"
for a planned month, past or ahead, "never" for people of 70 or over who were
unpaid at the start, and "no_month_left". Whoever is born on 1 January is 70
on 31 December already. Nobody has a plan in the year of the birth.
``claim_year`` is the year of the plan's month, also when it lies ahead.
``earnings`` are dollars of ``year``, 0 or more, and never missing: a run that
knows nobody's pay leaves the group "pay" out.

The ``di_`` columns come from
:mod:`populace_dynamics.engine.di_entitlement`. ``di_award_age`` is
``di_award_year`` less the birth year. ``di_converted`` and the event
"conversion" are for the year of the conversion alone, and
``di_conversion_year`` stays in the later years. Only an "opening" row can
have this year there without the flag. Nobody is entitled and converted.
:func:`check_step` compares two years: the year of a conversion stays the same.

The group "pay_memory" isn't in :data:`STAGE_1`. It holds what the earnings
law reads:

* ``earnings_domain``: true if the law draws this person's pay. If it's false
  nobody does, so a 0 in ``earnings`` isn't a known 0, and the five other
  columns are missing.
* ``gen_earn_w2``: the last pay that the law drew, in dollars of its year. In
  the row of an even year that's this year's pay, in that of an odd one last
  year's. ``gen_earn_w4``: pay of two years before that.
* ``u_w``: a rank from 0 to 1 for lifelong pay, both ends included.
* ``realized_earn_2014``, ``realized_earn_2012``: pay of 2024 and of 2022. The
  law reads these old names.

``gen_earn_w4`` and ``realized_earn_2012`` are also missing if pay of 2022 is
unknown. :func:`check_year` refuses an amount below 0 or without end and a
rank outside 0 to 1. What has to be missing is for the piece that writes these
columns to check.

**The other tables** are in :data:`TABLES`, and their keys in :data:`KEYS`. In
``events`` a "partner_death" is that of a partner without a row, and
``person_id`` is the survivor. A partner without a row has no number, so
``other_person_id`` is missing then, in a wedding or a divorce too. A
"conversion" is that of a disabled worker who reaches full retirement age.

:func:`check_rows` refuses a ``dollars`` in ``file_amounts`` that is missing,
below 0 or without end. In ``past_pay.labor`` and ``facts.earnings`` it refuses
only pay without end, because pay of the past can be unknown. A finite pay
below 0 passes there: that of ``facts`` is refused by :func:`check_year` once
it's in the roster, and that of ``past_pay`` is for whoever reads it to refuse.

Of the tables that later pieces hand on:

* ``people``: ``first_status``, ``first_reason`` and ``first_widowhood_year``
  are ``marital_status``, ``no_link_reason`` and ``widowhood_year`` of the
  person's first roster. A missing month: it didn't happen.
* ``disability_periods``: ``start_month`` is the month in which the disability
  began, ``award_month`` that of the first benefit, and ``end_month`` that in
  which the disability ended, not the last paid one.
* ``amounts``: ``due_dimes`` comes after the family maximum and before the
  earnings test. A refused row has a ``reason`` and no amount, and a right
  that pays nothing has 0. ``worker_id``: nobody knows the worker.
* ``record_months``: ``people`` counts those on the record, 0 included.
* ``rules_used``: whom a rule touched, and from which month on.
* ``payments``: ``paid_cents`` are whole dollars, in cents. A missing
  ``withheld_dimes`` beside "not_built": nobody has asked the earnings test.
* ``person_money``: whole dollars of a year. A part with a refused month is
  missing.
* ``pay_years``: dollars of the year, the two covered amounts rounded to the
  cent and before the maximum. Missing: unknown.

In ``file_amounts``, ``amounts`` and ``payments`` the roles "worker",
"retired_worker" and "disabled_worker" are a benefit on the person's own
record, and ``worker_id`` is the person or missing. All other roles are
relatives', and ``worker_id`` is somebody else or missing.

In these later tables :func:`check_rows` also refuses a weight that isn't
above 0, a birth date that isn't a day, an amount or a count below 0 or
without end, and a ``covered_least`` above ``covered_most``. A row of
``amounts`` has ``due_dimes`` or a ``reason``, and never both; in ``payments``
the same holds for ``paid_cents``. Whether the months, origins, rounding,
withheld dimes and refused months of a row fit together is for the piece that
writes it to check.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Set
from datetime import date
from typing import NamedTuple

import numpy as np
import pandas as pd

from populace_dynamics.engine.di_entitlement import DI_EVENTS
from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_BIRTH,
    ENTRY_KIND_IMMIGRANT,
)
from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    month_index,
    month_reached,
    plain_int,
)
from populace_dynamics.track_b.gross_benefits import Role

__all__ = [
    "KEYS",
    "ROSTER",
    "STAGE_1",
    "TABLES",
    "WORDS",
    "check_rows",
    "check_step",
    "check_year",
    "empty_rows",
    "roster_from_2024",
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
    "pay_memory": {
        "earnings_domain": "bool",
        "gen_earn_w2": "float64",
        "gen_earn_w4": "float64",
        "u_w": "float64",
        "realized_earn_2014": "float64",
        "realized_earn_2012": "float64",
    },
}
#: The groups that the first pieces of the run hand on.
STAGE_1 = ("core", "marriage", "parents", "disability", "claims", "pay")

_AMOUNTS = {
    "law": "text",
    "benefit_month": "int64",
    "worker_id": "Int64",
    "person_id": "int64",
    "record_kind": "text",
    "role": "text",
    "due_dimes": "Int64",
    "source": "text",
    "reason": "text?",
}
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
    "people": {
        "person_id": "int64",
        "birth_year": "int64",
        "birth_month": "int64",
        "birth_day": "int64",
        "birth_date_drawn": "bool",
        "sex": "text",
        "weight": "float64",
        "entry_kind": "text",
        "parent_person_id": "Int64",
        "second_parent_person_id": "Int64",
        "first_year": "int64",
        "first_status": "text",
        "first_reason": "text?",
        "first_widowhood_year": "Int64",
        "arrival_month": "Int64",
        "departure_month": "Int64",
        "death_month": "Int64",
        "claim_plan": "text?",
        "claim_age_months": "Int64",
        "claim_at_fra": "boolean",
    },
    "disability_periods": {
        "person_id": "int64",
        "start_month": "int64",
        "award_month": "int64",
        "end_month": "Int64",
        "ended": "text",
        "source": "text",
    },
    "homes": {
        "person_id": "int64",
        "year": "int64",
        "household_id": "int64",
    },
    "amounts": _AMOUNTS,
    "record_months": {
        "law": "text",
        "worker_id": "int64",
        "benefit_month": "int64",
        "record_kind": "text",
        "people": "int64",
        "reason": "text?",
    },
    "rules_used": {
        "law": "text",
        "rule": "text",
        "person_id": "int64",
        "first_month": "int64",
    },
    "payments": {
        **_AMOUNTS,
        "paid_year": "int64",
        "withheld_dimes": "Int64",
        "earnings_test": "text",
        "paid_cents": "Int64",
        "weight": "float64",
        "lives_here": "bool",
    },
    "person_money": {
        "law": "text",
        "person_id": "int64",
        "year": "int64",
        "retirement": "Int64",
        "disability": "Int64",
        "survivors": "Int64",
        "dependents": "Int64",
        "refused_months": "int64",
    },
    "pay_years": {
        "person_id": "int64",
        "year": "int64",
        "labor": "float64",
        "covered_least": "float64",
        "covered_most": "float64",
        "earnings_test": "float64",
        "labor_origin": "text",
        "covered_origin": "text",
        "earnings_test_origin": "text",
        "labor_note": "text?",
        "covered_note": "text?",
        "earnings_test_note": "text?",
    },
}
_AMOUNT_KEY = (
    "law",
    "benefit_month",
    "worker_id",
    "person_id",
    "record_kind",
    "source",
)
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
    "people": ("person_id",),
    "disability_periods": ("person_id", "award_month"),
    "homes": ("person_id", "year"),
    "amounts": _AMOUNT_KEY,
    "record_months": ("law", "worker_id", "benefit_month"),
    "rules_used": ("law", "rule", "person_id"),
    "payments": _AMOUNT_KEY,
    "person_money": ("law", "person_id", "year"),
    "pay_years": ("person_id", "year"),
}

_SEXES = ("female", "male")
_ENTRIES = ("incumbent", ENTRY_KIND_BIRTH, ENTRY_KIND_IMMIGRANT)
_STATUSES = ("never_married", "married", "divorced", "widowed")
_NO_LINK = ("separated", "spouse_absent", "link_missing", "abroad")
_PLANS = ("file", "drawn", "never", "no_month_left")
_ORIGINS = ("reported", "projected", "filled", "unknown")
_FILE_ROLES = ("worker", "adult", "carer", "child", "adult_child")
_RECORD_KINDS = ("retirement", "disability", "survivor", "unknown")
_AMOUNT_WORDS = {
    "record_kind": _RECORD_KINDS,
    # "child" is a role by the rules and one of a file amount.
    "role": tuple(
        dict.fromkeys(
            (
                "retired_worker",
                "disabled_worker",
                *(role.value for role in Role),
                *_FILE_ROLES,
            )
        )
    ),
    "source": ("rules", "file"),
}
#: The words of each text column. A text column without words, such as ``law``
#: or ``reason``, takes any text that isn't blank.
WORDS: dict[str, dict[str, tuple[str, ...]]] = {
    "roster": {
        "sex": _SEXES,
        "entry_kind": _ENTRIES,
        "marital_status": _STATUSES,
        "no_link_reason": _NO_LINK,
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
            "conversion",
        ),
        "source": ("drawn", "given", "file"),
    },
    "marriages": {"ended": ("", "divorce", "death")},
    "past_pay": {"labor_origin": _ORIGINS},
    "facts": {"claim_plan": _PLANS},
    "records": {
        "basis": ("file", "career"),
        "kind": ("retirement", "disability", "survivor"),
        "insured": ("fully", "currently_only", "no"),
    },
    "file_amounts": {
        "kind": ("own", "survivors", "dependents"),
        "role": _FILE_ROLES,
    },
    "places": {"role": tuple(role.value for role in Role)},
    "closed_rights": {"relation": ("spouse", "former_spouse", "child")},
    "people": {
        "sex": _SEXES,
        "entry_kind": _ENTRIES,
        "first_status": _STATUSES,
        "first_reason": _NO_LINK,
        "claim_plan": _PLANS,
    },
    "disability_periods": {
        "ended": ("", "recovery"),
        "source": ("file", "drawn", "given"),
    },
    "amounts": _AMOUNT_WORDS,
    "record_months": {"record_kind": _RECORD_KINDS},
    "rules_used": {
        "rule": (
            "months_paid_after_recovery",
            "nothing_beyond_the_file",
            "widow_claims_at_once",
            "never_means_no_own_benefit",
            "own_benefit_first_off_the_file_amount",
            "ended_benefit_back_onto_the_file_amount",
            "file_amount_ends_with_the_worker",
            "larger_amount_alone",
        ),
    },
    "payments": {
        **_AMOUNT_WORDS,
        "earnings_test": ("not_built", "asked"),
    },
    "pay_years": {
        "labor_origin": _ORIGINS,
        "covered_origin": _ORIGINS,
        "earnings_test_origin": _ORIGINS,
    },
}
#: The amounts and counts that aren't below 0 or without end.
_AMOUNT_COLUMNS: dict[str, tuple[str, ...]] = {
    "file_amounts": ("dollars",),
    "pay_memory": (
        "gen_earn_w2",
        "gen_earn_w4",
        "realized_earn_2014",
        "realized_earn_2012",
    ),
    "amounts": ("due_dimes",),
    "record_months": ("people",),
    "payments": ("due_dimes", "withheld_dimes", "paid_cents"),
    "person_money": (
        "retirement",
        "disability",
        "survivors",
        "dependents",
        "refused_months",
    ),
    "pay_years": (
        "labor",
        "covered_least",
        "covered_most",
        "earnings_test",
    ),
}
#: Pay that can be unknown, but not without end.
_PAY_COLUMNS = {"past_pay": "labor", "facts": "earnings"}
#: The roles of a benefit on one's own record; all others are relatives'.
_OWN_ROLES = ("retired_worker", "disabled_worker", "worker")
#: The tables in which the role says whose record it is.
_BY_ROLE = ("file_amounts", "amounts", "payments")
#: The tables with a child in the care of the person of the row.
_WITH_CARE = ("file_amounts", "places")
#: Whose number a row is about, and the columns that can't have the same one.
_OTHER_PEOPLE: dict[str, tuple[str, tuple[str, ...]]] = {
    "events": ("person_id", ("other_person_id",)),
    "marriages": ("person_id", ("spouse_person_id",)),
    "facts": ("person_id", tuple(ROSTER["parents"])),
    "people": ("person_id", tuple(ROSTER["parents"])),
    "places": ("worker_id", ("person_id",)),
    "closed_rights": ("worker_id", ("person_id",)),
}
_TEXT = ("object", "str", "string")
#: What stays the same as long as somebody is in the roster.
_FIXED = (
    "birth_year",
    "birth_month",
    "birth_day",
    "birth_date_drawn",
    "sex",
    "weight",
    "entry_kind",
    "source_person_id",
    "parent_person_id",
    "second_parent_person_id",
)
_OLDEST = 120


def _refuse(faults: Mapping[str, object]) -> None:
    """Stop if a rule is broken: name all of them and count their rows.

    The error's code is the first broken rule. A rule's words after a space
    go into the detail alone.
    """
    counts = {rule: int(np.sum(rows)) for rule, rows in faults.items()}
    broken = [f"{rule} in {n} row(s)" for rule, n in counts.items() if n]
    if broken:
        raise JoinedRunError(broken[0].split()[0], "; ".join(broken))


def _is_name(label: object) -> bool:
    """A column's name: one of ours, or a word without a digit."""
    if not isinstance(label, str):
        return False
    groups = (*ROSTER.values(), *TABLES.values())
    if any(label in columns for columns in groups):
        return True
    digits = any(letter.isdigit() for letter in label)
    return label.isidentifier() and not digits


def _listed(labels: Iterable[object]) -> str:
    """The labels that are names; the others, such as ids, are counted."""
    labels = list(labels)
    names = sorted(label for label in labels if _is_name(label))
    others = len(labels) - len(names)
    more = [f"{others} more"] if others else []
    return " and ".join([", ".join(names)] * bool(names) + more)


def _check_table(table: object) -> None:
    """Refuse what isn't a table, before anything is asked of it."""
    if not isinstance(table, pd.DataFrame):
        raise JoinedRunError(
            "NOT_A_TABLE", f"a {type(table).__name__} is no table"
        )


def _check_columns(
    table: pd.DataFrame, columns: Mapping[str, str], *, only: bool = True
) -> None:
    """Refuse other columns or types; with ``only`` false, more can be there."""
    _check_table(table)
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
        f"{what}: {_listed(names)}" for what, names in wrong.items() if names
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
        cells, known = table[name], words.get(name)
        # A cell that isn't text can't always be looked up, such as a list.
        good = np.array(
            [
                isinstance(cell, str)
                and (cell in known if known else cell.strip() != "")
                for cell in cells
            ],
            dtype=bool,
        )
        if kind == "text?":
            good = good | cells.isna().to_numpy(dtype=bool)
        faults[f"BAD_WORD ({name})"] = ~good
    return faults


def _bad_ids(
    table: pd.DataFrame, columns: Mapping[str, str]
) -> dict[str, np.ndarray]:
    """For each column of people's ids, the rows with one below 0."""
    return {
        f"NOT_A_PERSON ({name})": _known(table[name] < 0)
        for name, kind in columns.items()
        if name.endswith(("person_id", "worker_id"))
        and not kind.startswith("text")
    }


def _bad_amounts(name: str, table: pd.DataFrame) -> dict[str, np.ndarray]:
    """For each amount, the rows in which it's below 0 or without end.

    One that's missing is refused in ``file_amounts`` alone.
    """
    faults = {}
    for column in _AMOUNT_COLUMNS.get(name, ()):
        cells = table[column]
        good = _known((cells >= 0) & (cells < np.inf))
        if name != "file_amounts":
            good = good | cells.isna().to_numpy()
        faults[f"BAD_AMOUNT ({column})"] = ~good
    return faults


def _own_numbers(
    table: pd.DataFrame, own: str, columns: Iterable[str]
) -> dict[str, np.ndarray]:
    """For each column of other people, the rows that name the person."""
    return {
        f"LINK_TO_SELF ({name})": _known(table[name] == table[own])
        for name in columns
    }


def _bad_cells(name: str, table: pd.DataFrame) -> dict[str, object]:
    """What can't be right in the cells of a table, its words and ids apart."""
    faults: dict[str, object] = {}
    if name in _OTHER_PEOPLE:
        faults |= _own_numbers(table, *_OTHER_PEOPLE[name])
    if name in _WITH_CARE:
        faults |= _own_numbers(table, "person_id", ["care_child_person_id"])
    if name in _BY_ROLE:
        # A cell that isn't text can't always be looked up.
        own = np.array(
            [isinstance(r, str) and r in _OWN_ROLES for r in table["role"]],
            dtype=bool,
        )
        same = _known(table["worker_id"] == table["person_id"])
        known = table["worker_id"].notna().to_numpy()
        faults["LINK_TO_SELF (worker_id)"] = same & ~own
        faults["OWN_BENEFIT_OF_ANOTHER"] = known & ~same & own
    if name in _PAY_COLUMNS:
        pay = table[_PAY_COLUMNS[name]]
        # The codes that check_year has for such pay.
        faults["EARNINGS_MISSING"] = pay == np.inf
        faults["EARNINGS_NEGATIVE"] = pay == -np.inf
    if name in ("people", "payments"):
        weight = table["weight"]
        faults["BAD_WEIGHT"] = ~(np.isfinite(weight) & (weight > 0))
    if name == "people":
        faults["NOT_A_BIRTH_DATE"] = _no_birth_date(table)
    faults |= _bad_amounts(name, table)
    if name == "pay_years":
        least, most = table["covered_least"], table["covered_most"]
        # A bad amount has its name already.
        amounts = (least < np.inf) & (most >= 0)
        faults["LEAST_ABOVE_MOST"] = amounts & (least > most)
    if name in ("amounts", "payments"):
        refused = table["reason"].notna().to_numpy()
        wrong = table["due_dimes"].isna().to_numpy() != refused
        if name == "payments":
            wrong |= table["paid_cents"].isna().to_numpy() != refused
        faults["REASON_DISAGREES"] = wrong
    return faults


def _columns_of(name: str) -> dict[str, str]:
    if not isinstance(name, str):
        # A table in the place of its name would be printed with its ids.
        raise JoinedRunError(
            "UNKNOWN_TABLE", f"a {type(name).__name__} is no table's name"
        )
    if name not in TABLES:
        raise JoinedRunError("UNKNOWN_TABLE", "no table has this name")
    return TABLES[name]


def check_rows(name: str, table: pd.DataFrame) -> None:
    """Refuse a table that hasn't the columns, types, words or key of ``name``.

    ``name`` is one of :data:`TABLES`. The order of the columns and the labels
    of the rows are free. No table takes a person's number below 0, a relative
    with the person's own number, or a cell that the top of this file calls
    wrong. In a table with roles, a relative's benefit isn't on the person's
    own record, and an own benefit isn't on somebody else's. The key comes
    last, because pandas can't compare every cell that isn't text.
    """
    columns = _columns_of(name)
    _check_columns(table, columns)
    table = table.reset_index(drop=True)
    _refuse(
        {
            **_bad_words(table, columns, WORDS.get(name, {})),
            **_bad_ids(table, columns),
            **_bad_cells(name, table),
        }
    )
    key = list(KEYS[name])
    if key:
        _refuse({"REPEATED_KEY": table.duplicated(key)})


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


def _of_groups(groups: Iterable[str]) -> dict[str, str]:
    """The columns of these groups of the roster."""
    # A table, a column or an array would be read cell by cell.
    cells = (str, pd.DataFrame, pd.Series, pd.Index, np.ndarray)
    if isinstance(groups, cells) or not isinstance(groups, Iterable):
        raise JoinedRunError(
            "UNKNOWN_GROUP",
            f"a tuple of groups is needed, not {type(groups).__name__}",
        )
    groups = tuple(groups)
    unknown = [
        group
        for group in groups
        if not isinstance(group, str) or group not in ROSTER
    ]
    if unknown:
        types = ", ".join(sorted({type(group).__name__ for group in unknown}))
        raise JoinedRunError(
            "UNKNOWN_GROUP",
            f"{len(unknown)} of {len(groups)} are no groups ({types}); there "
            f"are {', '.join(ROSTER)}",
        )
    if "core" not in groups or (
        "claims" in groups and "disability" not in groups
    ):
        raise JoinedRunError(
            "GROUP_MISSING",
            "every roster needs core, and claims can't be checked without "
            "disability",
        )
    return {
        name: kind for group in groups for name, kind in ROSTER[group].items()
    }


def _known(rows: pd.Series) -> np.ndarray:
    """The answers of a comparison; one with a missing cell is no."""
    return rows.astype("boolean").fillna(False).to_numpy(dtype=bool)


def _differ(one: pd.Series, other: pd.Series) -> np.ndarray:
    """Where two columns differ; two missing cells are the same."""
    if str(one.dtype) in _TEXT:
        one, other = one.astype("string"), other.astype("string")
    both_missing = one.isna().to_numpy() & other.isna().to_numpy()
    return ~(_known(one == other) | both_missing)


def _no_birth_date(table: pd.DataFrame) -> np.ndarray:
    """The rows whose birth year, month and day aren't a day."""
    dates = table[["birth_year", "birth_month", "birth_day"]]
    wrong = {}
    for cells in dates.drop_duplicates().itertuples(index=False, name=None):
        try:
            month_index(cells[0], cells[1])
            date(*map(int, cells))
            wrong[cells] = False
        except (ValueError, OverflowError):
            wrong[cells] = True
    rows = dates.itertuples(index=False, name=None)
    return np.array([wrong[cells] for cells in rows], dtype=bool)


def _plan_month(roster: pd.DataFrame) -> pd.Series:
    """The month in which somebody reaches the plan's age.

    Missing without an age, and with one below 0 or over 120 years.
    """
    names = ["birth_year", "birth_month", "birth_day", "claim_age_months"]
    asked = roster[names]
    asked = asked[
        _known(asked["claim_age_months"].between(0, 12 * _OLDEST))
    ].astype("int64")
    rows = list(asked.itertuples(index=False, name=None))
    # Many people share a birth date and an age, and each pair is asked once.
    months = {
        (year, month, day, age): month_reached(date(year, month, day), age)
        for year, month, day, age in set(rows)
    }
    out = pd.Series(pd.NA, index=roster.index, dtype="Int64")
    out[asked.index] = [months[row] for row in rows]
    return out


def _claims(roster: pd.DataFrame) -> tuple[np.ndarray, pd.Series]:
    """Who has claimed by December, and the year of each plan's month."""
    month = _plan_month(roster)
    come = _known(month <= 12 * roster["year"] + 11)
    plan = roster["claim_plan"]
    claimed = _known(plan.isin(["file"])) | (
        _known(plan.isin(["drawn"])) & come
    )
    disabled = roster["di_entitled"] | roster["di_conversion_year"].notna()
    return claimed & ~disabled.to_numpy(dtype=bool), month // 12


def check_year(
    roster: pd.DataFrame, year: int, *, groups: Iterable[str]
) -> None:
    """Refuse a roster of ``year`` with these groups that breaks a rule.

    The rules are asked in three rounds, because a later one can't be asked
    of cells that break an earlier one. The error names every broken rule of
    its round with the number of rows, but no person.

    A spouse, a late spouse or a parent is somebody else, and a late spouse
    has no row. An award's age is its year less the birth year. The columns
    of a conversion and the claim plan are as the top of this file has them.
    """
    year = plain_int(year, "year")
    if isinstance(groups, Iterator):
        groups = tuple(groups)  # It's read twice.
    columns = _of_groups(groups)
    _check_columns(roster, columns)
    roster = roster.reset_index(drop=True)
    _refuse({"REPEATED_PERSON": roster["person_id"].duplicated()})

    age, weight = roster["age"], roster["weight"]
    faults = {}
    if "pay" in groups:
        pay = roster["earnings"]
        faults = {
            # An amount without end is no more known than a missing one.
            "EARNINGS_MISSING": pay.isna() | (pay == np.inf),
            "EARNINGS_NEGATIVE": pay < 0,
        }
    if "pay_memory" in groups:
        rank = roster["u_w"]
        faults |= _bad_amounts("pay_memory", roster)
        faults["BAD_RANK"] = rank.notna() & ~rank.between(0, 1)
    _refuse(
        {
            "WRONG_YEAR": roster["year"] != year,
            "NOT_A_BIRTH_DATE": _no_birth_date(roster),
            "WRONG_AGE": (age != roster["year"] - roster["birth_year"])
            | ~age.between(0, _OLDEST),
            "BAD_WEIGHT": ~(np.isfinite(weight) & (weight > 0)),
            **faults,
            **_bad_ids(roster, columns),
            **_bad_words(roster, columns, WORDS["roster"]),
        }
    )

    faults = {}
    if "marriage" in groups:
        faults |= _wrong_marriages(roster)
    if "parents" in groups:
        faults |= _own_numbers(roster, "person_id", ROSTER["parents"])
    if "disability" in groups:
        faults |= _wrong_disability(roster)
    if "claims" in groups:
        faults |= _wrong_claims(roster)
    _refuse(faults)


def _wrong_marriages(roster: pd.DataFrame) -> dict[str, object]:
    status, link = roster["marital_status"], roster["spouse_person_id"]
    married = _known(status.isin(["married"]))
    linked = link.notna().to_numpy()
    reason = roster["no_link_reason"].notna().to_numpy()
    to_nobody = linked & ~_known(link.isin(roster["person_id"]))
    links = roster.set_index("person_id")["spouse_person_id"]
    back = links.reindex(link.fillna(-1).astype("int64")).reset_index(
        drop=True
    )
    widowhood = roster["widowhood_year"]
    late = roster["late_spouse_person_id"]
    partners = ("spouse_person_id", "late_spouse_person_id")
    return {
        "MARRIED_WITHOUT_LINK_OR_REASON": married & ~linked & ~reason,
        "LINK_OR_REASON_OF_AN_UNMARRIED": ~married & (linked | reason),
        "LINK_AND_REASON": married & linked & reason,
        **_own_numbers(roster, "person_id", partners),
        "LATE_SPOUSE_LIVES": _known(late.isin(roster["person_id"])),
        "LINK_TO_NOBODY": to_nobody,
        "ONE_SIDED_LINK": linked
        & ~to_nobody
        & ~_known(back == roster["person_id"]),
        "WIDOWHOOD_DISAGREES": _known(widowhood > roster["year"])
        | (
            _known(widowhood == roster["year"])
            & ~_known(status.isin(["widowed"]))
        ),
    }


def _wrong_disability(roster: pd.DataFrame) -> dict[str, object]:
    award_age = roster["di_award_year"] - roster["birth_year"]
    since, event = roster["di_conversion_year"], roster["di_event"]
    converted = roster["di_converted"].to_numpy(dtype=bool)
    entitled = roster["di_entitled"].to_numpy(dtype=bool)
    this_year = _known(since == roster["year"])
    opening = _known(event.isin(["opening"]))
    return {
        "AWARD_AGE_DISAGREES": _known(award_age != roster["di_award_age"]),
        "CONVERSION_DISAGREES": (converted & ~this_year)
        | (this_year & ~converted & ~opening)
        | (converted != _known(event.isin(["conversion"])))
        | _known(since > roster["year"])
        | (entitled & since.notna().to_numpy()),
    }


def _wrong_plans(roster: pd.DataFrame) -> np.ndarray:
    """Who is too young for the plan.

    An age is reached on the day before the birthday, as in
    :func:`~populace_dynamics.joined.run_calendar.month_reached`.
    """
    year, plan = roster["year"], roster["claim_plan"]
    first_day = (roster["birth_month"] == 1) & (roster["birth_day"] == 1)
    seventy = roster["birth_year"] + 70 - first_day.astype("int64")
    asked = plan.notna() | roster["claim_at_fra"].notna()
    return (_known(plan.isin(["never"])) & (seventy > year).to_numpy()) | (
        asked & (roster["birth_year"] == year)
    ).to_numpy(dtype=bool)


def _wrong_claims(roster: pd.DataFrame) -> dict[str, object]:
    claimed, claim_year = _claims(roster)
    plan, age = roster["claim_plan"], roster["claim_age_months"]
    no_month = _known(plan.isin(["drawn"])) & age.isna().to_numpy()
    # Only these two plans have a month, and it has to be one.
    wrong_age = age.notna().to_numpy() & (
        claim_year.isna().to_numpy() | ~_known(plan.isin(["file", "drawn"]))
    )
    return {
        "DRAWN_PLAN_WITHOUT_MONTH": no_month,
        "PLAN_DISAGREES": _wrong_plans(roster),
        "CLAIMED_DISAGREES": ~no_month
        & (
            wrong_age
            | (roster["claimed"].to_numpy() != claimed)
            | _differ(roster["claim_year"], claim_year)
        ),
    }


def _pairs(events: pd.DataFrame, kind: str) -> pd.DataFrame:
    """Everybody in the events of a kind, with the other person if known."""
    rows = events.loc[
        _known(events["kind"].isin([kind])), ["person_id", "other_person_id"]
    ].astype("Int64")
    rows.columns = ["person_id", "partner"]
    turned = rows.rename(
        columns={"person_id": "partner", "partner": "person_id"}
    )
    both = pd.concat([rows, turned.dropna(subset=["person_id"])])
    return both.drop_duplicates().reset_index(drop=True)


def check_step(
    before: pd.DataFrame, after: pd.DataFrame, events: pd.DataFrame
) -> int:
    """Refuse a year's step in which something changed without an event.

    A new spouse needs a wedding, but a first link for somebody who was
    married already, and not divorced this year, doesn't. The answer is the
    number of people who got such a first link without a wedding, so that a
    run can print it.

    Everybody in the events is in one of the rosters or came this year. A
    birth or an arrival has a row of its kind, unless the person left again.
    A divorce that names somebody names last year's spouse or one married this
    year; of two people who both came this year nobody can say that. If it
    names nobody, it holds for last year's spouse as well.

    Each divorce, and each death of a partner without a row, needs a marriage
    of its own: last year's or one of this year's weddings. Two people can
    both tell of their wedding or divorce, and it counts once. A wedding or a
    divorce that names nobody counts each time it's there. Whoever arrives can
    have been married before; that counts if there's a divorce, or a partner's
    death without a wedding of its own. If a spouse with a row has died, one
    more partner's death can be the same one.

    The last marriage of the year decides who is widowed, and a wedding comes
    after last year's marriage. The death of somebody with a row ends last
    year's marriage or one whose wedding named both. Whoever was divorced
    before the spouse's death is no widow(er). Whoever is widowed this year
    has this year as ``widowhood_year``, and as ``late_spouse_person_id`` the
    partner who died, or none if the partner had no row. A widow(er) who
    didn't marry this year keeps both. The same holds for people who came this
    year, as far as the events tell.

    An event "conversion" is for somebody who was entitled last year, and the
    row has this year as ``di_conversion_year``. Such a year stays the same
    in all later rows, and a new one is this year's.

    ``before`` and ``after`` are the rosters of two years in a row, which
    :func:`check_year` has passed, and ``events`` are those of the later
    year. The columns of the groups core, marriage and parents have to be
    there, others can be. If one of the two has a column of the group
    disability, or somebody converts, both need that group.
    """
    columns = _of_groups(("core", "marriage", "parents"))
    for roster in (before, after):
        _check_columns(roster, columns, only=False)
    check_rows("events", events)
    disability = ROSTER["disability"]
    with_disability = events["kind"].isin(["conversion"]).any() or any(
        name in roster for roster in (before, after) for name in disability
    )
    if with_disability:
        for roster in (before, after):
            _check_columns(roster, disability, only=False)
    before, after, events = (
        table.reset_index(drop=True) for table in (before, after, events)
    )
    _refuse(
        {
            "REPEATED_PERSON": [
                *before["person_id"].duplicated(),
                *after["person_id"].duplicated(),
            ]
        }
    )
    if len(after):
        year = int(after["year"].iloc[0])
    elif len(before):
        year = int(before["year"].iloc[0]) + 1
    elif len(events):
        year = int(events["year"].iloc[0])
    else:
        return 0
    _refuse(
        {
            "WRONG_YEAR": [
                *(before["year"] != year - 1),
                *(after["year"] != year),
            ],
            "EVENT_OF_ANOTHER_YEAR": events["year"] != year,
        }
    )

    kind = events["kind"]
    left = events.loc[kind.isin(["death", "departure"]), "person_id"]
    came = events.loc[kind.isin(["birth", "arrival"]), "person_id"]
    ever = pd.concat([before["person_id"], came]).drop_duplicates()
    now = after["person_id"]
    once = left.drop_duplicates()
    old = before.set_index("person_id")
    new = after.set_index("person_id")
    new = new.loc[new.index.isin(old.index)]
    old = old.loc[new.index]
    fixed = [_differ(old[name], new[name]) for name in _FIXED]
    changes, first_links = _wrong_changes(before, after, events)
    anyone = pd.concat([ever, now])
    others = events["other_person_id"]
    unknown = ~events["person_id"].isin(anyone) & ~kind.isin(
        ["death", "departure"]
    )
    if with_disability:
        changes |= _wrong_conversions(before, after, events, year)
    _refuse(
        {
            "PERSON_LOST": ~ever.isin(now) & ~ever.isin(left),
            "PERSON_APPEARED": ~now.isin(ever),
            "LEFT_AND_STILL_THERE": once.isin(now),
            "LEFT_TWICE": left.duplicated(),
            "LEAVER_NOT_THERE": ~once.isin(ever),
            "UNKNOWN_PERSON": unknown.to_numpy(dtype=bool)
            | (others.notna().to_numpy() & ~_known(others.isin(anyone))),
            "CAME_TWICE": came.isin(before["person_id"]) | came.duplicated(),
            "ENTRY_DISAGREES": _wrong_entries(before, after, events),
            "FIXED_FACT_CHANGED": np.logical_or.reduce(fixed),
            **changes,
        }
    )
    return first_links


def _wrong_entries(
    before: pd.DataFrame, after: pd.DataFrame, events: pd.DataFrame
) -> np.ndarray:
    """Whoever is new and whose row doesn't fit the birth or the arrival."""
    who, kind, entry = after["person_id"], events["kind"], after["entry_kind"]
    born = who.isin(events.loc[kind.isin(["birth"]), "person_id"])
    arrived = who.isin(events.loc[kind.isin(["arrival"]), "person_id"])
    is_birth = _known(entry.isin([ENTRY_KIND_BIRTH])) & (
        after["birth_year"] == after["year"]
    )
    is_arrival = _known(entry.isin([ENTRY_KIND_IMMIGRANT]))
    wrong = (born & ~is_birth) | (arrived & ~is_arrival)
    return (wrong & ~who.isin(before["person_id"])).to_numpy(dtype=bool)


def _couples(rows: pd.DataFrame) -> set[tuple[int, int]]:
    """The pairs of two columns of ids; -1 stands for a missing one."""
    numbers = rows.fillna(-1).astype("int64")
    return set(numbers.itertuples(index=False, name=None))


def _wrong_divorces(
    before: pd.DataFrame, events: pd.DataFrame, weddings: pd.DataFrame
) -> np.ndarray:
    """The divorces that name somebody to whom a person wasn't married.

    It's asked of both people, if they were there last year. As for a link, a
    wedding that names nobody can be the one with the person of the divorce.
    """
    married = _couples(weddings) | _couples(
        before[["person_id", "spouse_person_id"]].dropna()
    )
    there = set(before["person_id"].tolist())
    rows = events.loc[
        _known(events["kind"].isin(["divorce"])),
        ["person_id", "other_person_id"],
    ].dropna()
    return np.array(
        [
            any(
                one in there and not {(one, other), (one, -1)} & married
                for one, other in ((first, second), (second, first))
            )
            for first, second in rows.astype("int64").itertuples(
                index=False, name=None
            )
        ],
        dtype=bool,
    )


def _wrong_conversions(
    before: pd.DataFrame, after: pd.DataFrame, events: pd.DataFrame, year: int
) -> dict[str, object]:
    """Conversions without an entitlement, and years of them that change."""
    old, new = before.set_index("person_id"), after.set_index("person_id")
    new = new.loc[new.index.isin(old.index)]
    old = old.loc[new.index]
    was, since = old["di_conversion_year"], new["di_conversion_year"]
    first = was.isna().to_numpy() & _known(since == year)

    entitled = before.loc[before["di_entitled"], "person_id"]
    done = after.loc[_known(after["di_conversion_year"] == year), "person_id"]
    who = events.loc[events["kind"].isin(["conversion"]), "person_id"]
    # Somebody unknown has a code of its own.
    came = events.loc[events["kind"].isin(["birth", "arrival"]), "person_id"]
    everybody = pd.concat([before["person_id"], after["person_id"], came])
    who = who[who.isin(everybody)]
    return {
        "CONVERSION_DISAGREES": [
            *(
                ~who.isin(entitled)
                | (who.isin(after["person_id"]) & ~who.isin(done))
                | who.duplicated()
            ),
            *(
                first
                & ~old["di_entitled"].to_numpy(dtype=bool)
                & ~new.index.isin(who)
            ),
        ],
        "CONVERSION_CHANGED": _differ(was, since) & ~first,
    }


#: A partner without a number, or whom nobody has named.
_UNNAMED = -1


class _Marriages(NamedTuple):
    """How one person's marriages of a year can stand at its end.

    A marriage is told by the partner's number, or by :data:`_UNNAMED`.
    """

    #: The statuses that the last marriage can lead to, each with the partners.
    ends: dict[str, set[int]]
    #: The partners of marriages that nothing has to have ended.
    standing: set[int]
    #: The partners with a number whose death can have ended a marriage.
    late: set[int]


def _fits(
    marriages: Counter[int],
    divorces: Counter[int],
    lost: int,
    rowless: Set[int],
) -> bool:
    """Whether each end of a marriage can have a marriage of its own.

    A divorce takes a marriage with the partner whom it names, or one that
    names nobody. A partner's death takes one that names nobody or somebody in
    ``rowless``. A divorce that names nobody takes any that is left.
    """
    named = Counter({who: n for who, n in divorces.items() if who >= 0})
    left = marriages - named
    unnamed = marriages[_UNNAMED] - (named - marriages).total()
    if unnamed < 0:
        return False
    left[_UNNAMED] = unnamed
    alone = sum(
        n for who, n in left.items() if who == _UNNAMED or who in rowless
    )
    return lost <= alone and divorces[_UNNAMED] + lost <= left.total()


def _marriages(
    first: Counter[int],
    weddings: Counter[int],
    divorces: Counter[int],
    lost: int,
    dead: Set[int],
    gone: Set[int],
) -> _Marriages | None:
    """What one person's events lead to, or None if they don't fit.

    ``first`` is the marriage at the start of the year, ``lost`` the number of
    partners without a row who died, ``dead`` and ``gone`` are the people who
    died and who left the country.
    """
    every = first + weddings
    # One more partner's death can be that of a spouse with a row.
    if not _fits(every, divorces, lost, dead | gone):
        return None
    while not _fits(every, divorces, lost, gone):
        lost -= 1
    others = {who: every - Counter([who]) for who in every}
    free = {who for who in every if _fits(others[who], divorces, lost, gone)}
    ends = defaultdict(set)
    for last in weddings or first:
        if last in free:
            ends["widowed" if last in dead else "married"].add(last)
        alone = last == _UNNAMED or last in gone
        if lost and alone and _fits(others[last], divorces, lost - 1, gone):
            ends["widowed"].add(_UNNAMED)
        for told in divorces:
            if told != last and _UNNAMED not in (told, last):
                continue
            left = divorces - Counter([told])
            if _fits(others[last], left, lost, gone):
                ends["divorced"].add(last)
    return _Marriages(dict(ends), free - dead, free & dead)


def _sides(
    events: pd.DataFrame, kind: str
) -> tuple[dict[int, Counter[int]], dict[int, Counter[int]]]:
    """The partners in the events of a kind, as told by each of the two."""
    own, others = defaultdict(Counter), defaultdict(Counter)
    rows = events.loc[
        events["kind"].isin([kind]), ["person_id", "other_person_id"]
    ].fillna(_UNNAMED)
    for one, other in rows.astype("int64").itertuples(index=False, name=None):
        own[one][other] += 1
        if other != _UNNAMED:
            others[other][one] += 1
    return own, others


def _all_marriages(
    before: pd.DataFrame, events: pd.DataFrame
) -> dict[int, _Marriages | None]:
    """The marriages of everybody whom an event of the year can have changed.

    These are the people in a wedding, a divorce or a partner's death, and
    last year's spouses of the dead and the divorced.
    """
    kind = events["kind"]
    dead, gone, arrived, born = (
        set(events.loc[kind.isin([word]), "person_id"].tolist())
        for word in ("death", "departure", "arrival", "birth")
    )
    wed, wed_too = _sides(events, "wedding")
    parted, parted_too = _sides(events, "divorce")
    lost = Counter(
        events.loc[kind.isin(["partner_death"]), "person_id"].tolist()
    )
    is_married = _known(before["marital_status"].isin(["married"]))
    links = before["spouse_person_id"].fillna(_UNNAMED).astype("int64")
    spouses = {
        who: link if married else None
        for who, link, married in zip(
            before["person_id"].tolist(),
            links.tolist(),
            is_married.tolist(),
            strict=True,
        )
    }
    people = {*wed, *wed_too, *parted, *parted_too, *lost}
    people |= {
        spouses[who] for who in dead | parted.keys() if who in spouses
    } - {None, _UNNAMED}

    found = {}
    for who in people:
        if who not in spouses and who not in arrived | born:
            continue  # Somebody unknown has a code of its own.
        spouse = spouses.get(who)
        first = Counter() if spouse is None else Counter([spouse])
        weddings = wed.get(who, Counter()) | wed_too.get(who, Counter())
        told = parted.get(who, Counter())
        by_others = parted_too.get(who, Counter()).copy()
        # A divorce that names nobody is that of last year's spouse too.
        if spouse in parted and parted[spouse][_UNNAMED]:
            by_others[spouse] = max(by_others[spouse], 1)
        divorces = told | by_others
        # One that names nobody can be the one that somebody else has told.
        more = (by_others - told).total()
        divorces[_UNNAMED] = max(0, told[_UNNAMED] - more)
        rest = weddings, +divorces, lost[who], dead, gone
        found[who] = _marriages(first, *rest)
        came = who in arrived and who not in spouses
        if came and (divorces.total() or found[who] is None):
            # Whoever arrived can have been married before, and then divorced.
            found[who] = _marriages(Counter([_UNNAMED]), *rest)
    return found


def _wrong_changes(
    before: pd.DataFrame, after: pd.DataFrame, events: pd.DataFrame
) -> tuple[dict[str, object], int]:
    """Marriages that changed without an event, and the reverse for a death.

    Beside them stands the number of first links without a wedding. The rows
    are those of ``after``. Somebody who came this year has no state of last
    year, so only what the events and the late spouse's death tell is asked.
    """
    new = after.set_index("person_id")
    people, year = new.index, new["year"]
    old = before.set_index("person_id")[list(ROSTER["marriage"])]
    old = old.reindex(people)
    stayed = people.isin(before["person_id"])
    dead = events.loc[events["kind"].isin(["death"]), "person_id"]
    weddings, divorces = _pairs(events, "wedding"), _pairs(events, "divorce")
    was, now = old["marital_status"], new["marital_status"]
    link, last_link = new["spouse_person_id"], old["spouse_person_id"]
    is_widowed = _known(now.isin(["widowed"]))
    is_married = _known(now.isin(["married"]))
    since, late = new["widowhood_year"], new["late_spouse_person_id"]

    # What the events of the year lead to, for each row.
    marriages = _all_marriages(before, events)
    rows = [
        (marriages.get(who), status, partner, former)
        for who, status, partner, former in zip(
            people.tolist(),
            now.tolist(),
            link.fillna(_UNNAMED).astype("int64").tolist(),
            late.fillna(_UNNAMED).astype("int64").tolist(),
            strict=True,
        )
    ]

    def each(rule: Callable[[_Marriages, str, int, int], bool]) -> np.ndarray:
        """The rows with events for which the rule holds."""
        return np.array(
            [row[0] is not None and rule(*row) for row in rows], dtype=bool
        )

    has_events = each(lambda *_: True)
    can_be_widowed = each(lambda one, *_: "widowed" in one.ends)
    can_be_that = each(lambda one, status, *_: status in one.ends)
    right_late = each(
        lambda one, _, __, former: former in one.ends.get("widowed", ())
    )
    late_before = each(lambda one, _, __, former: former in one.late)
    still_married = each(
        lambda one, _, partner, __: (
            bool(one.standing)
            if partner == _UNNAMED
            else not one.standing.isdisjoint({partner, _UNNAMED})
        )
    )

    # A divorce that names nobody is the spouse's too.
    unnamed = divorces.loc[divorces["partner"].isna(), "person_id"]
    ended = people.isin(divorces["person_id"]) | _known(
        last_link.isin(unnamed)
    )
    # A wedding counts for a marriage unless it names somebody else.
    wed = weddings.merge(
        pd.DataFrame(
            {"person_id": people.astype("Int64"), "link": link.array}
        ),
        on="person_id",
    )
    fits = (
        wed["partner"].isna()
        | wed["link"].isna()
        | _known(wed["partner"] == wed["link"])
    )
    has_wed = people.isin(wed.loc[fits, "person_id"])
    # Whoever was divorced this year can only be married by a wedding.
    was_married = _known(was.isin(["married"])) & ~ended
    newly_married = is_married & (~was_married | _known(link != last_link))
    first_link = (
        was_married
        & is_married
        & last_link.isna().to_numpy()
        & link.notna().to_numpy()
    )
    # Whoever was widowed before and married this year is widowed again.
    late_died = _known(late.isin(dead))
    just_widowed = is_widowed & np.where(
        stayed,
        ~_known(was.isin(["widowed"])) | people.isin(weddings["person_id"]),
        has_events | late_died,
    )
    newly_divorced = _known(now.isin(["divorced"])) & ~_known(
        was.isin(["divorced"])
    )
    # Whoever was here last year, and not married to somebody unknown, is no
    # late spouse of somebody who arrived without a wedding.
    of_others = before.loc[
        ~_known(before["marital_status"].isin(["married"]))
        | before["spouse_person_id"].notna().to_numpy(),
        "person_id",
    ]
    late_of_another = late_died & _known(late.isin(of_others))

    # Whoever is no widow(er) can lose the two, but gets no new ones, unless
    # the late spouse died this year in a marriage.
    kept_year = ~_differ(old["widowhood_year"], since) | (
        ~is_widowed & since.isna().to_numpy()
    )
    kept_late = ~_differ(old["late_spouse_person_id"], late) | (
        ~is_widowed & (late.isna().to_numpy() | late_before)
    )
    no_widow = can_be_widowed & ~is_widowed & ~can_be_that
    faults = {
        "DIVORCED_FROM_ANOTHER": _wrong_divorces(before, events, weddings),
        "ENDING_WITHOUT_A_MARRIAGE": [
            one is None for one in marriages.values()
        ],
        "MARITAL_BACKWARDS": stayed
        & _known(now.isin(["never_married"]))
        & ~_known(was.isin(["never_married"])),
        "WIDOWED_WITHOUT_A_DEATH": just_widowed
        & (stayed | has_events)
        & ~can_be_widowed,
        "DEATH_WITHOUT_A_WIDOW": no_widow,
        "DIVORCED_WITHOUT_AN_EVENT": stayed & newly_divorced & ~ended,
        "MARRIED_WITHOUT_AN_EVENT": (stayed & newly_married & ~has_wed)
        | (is_married & has_events & ~still_married & ~no_widow),
        "WIDOWHOOD_DISAGREES": np.where(
            just_widowed, ~_known(since == year), stayed & ~kept_year
        ),
        "LATE_SPOUSE_DISAGREES": np.where(
            just_widowed,
            np.where(
                stayed | has_events,
                can_be_widowed & ~right_late,
                late_of_another,
            ),
            stayed & ~kept_late,
        ),
    }
    return faults, int(np.sum(first_link & ~has_wed))


#: What the roster takes from a table of the projection from 2024: its own
#: column, and there the table's.
_FROM_THE_TABLE = {
    name: "partner_died_year" if name == "widowhood_year" else name
    for name in (
        "person_id",
        "year",
        "birth_year",
        "age",
        "sex",
        "weight",
        "household_id",
        "source_year",
        "support_clone_index",
        *ROSTER["marriage"],
        *ROSTER["disability"],
    )
}


def _award(
    table: pd.DataFrame, known: pd.DataFrame
) -> tuple[pd.Series, pd.Series]:
    """The year of each award, and the age that belongs to that year."""
    born = table["birth_year"]
    wrong = [
        _known(source["di_award_year"] - born != source["di_award_age"])
        for source in (table, known)
    ]
    _refuse({"AWARD_AGE_DISAGREES": wrong[0] | wrong[1]})
    year = table["di_award_year"].fillna(known["di_award_year"])
    age = table["di_award_age"].fillna(known["di_award_age"])
    year = year.fillna(born + age)
    return year, year - born


def roster_from_2024(table: pd.DataFrame, facts: pd.DataFrame) -> pd.DataFrame:
    """A yearly table of the projection from 2024 as a roster of STAGE_1.

    ``facts`` is the table of that name, with what the projection doesn't
    know. An award's year comes from there too if the table lacks it, and its
    age is always that year less the birth year. If neither has a year, it's
    the birth year plus the age. A year and an age in one of the two tables
    that don't fit each other are refused.
    Facts of people who aren't in the table are left out. The rows come in
    the order of ``person_id``. No amount of a benefit gets in.
    """
    _check_table(table)
    types = _of_groups(STAGE_1)
    wanted = {theirs: types[ours] for ours, theirs in _FROM_THE_TABLE.items()}
    _check_columns(table, {}, only=False)
    for name in ("source_year", "support_clone_index"):
        # The projection never lacks them, and says so by the type.
        if name in table and str(table[name].dtype) == "int64":
            wanted[name] = "int64"
    _check_columns(table, wanted, only=False)
    check_rows("facts", facts)
    table = table.reset_index(drop=True)
    _refuse({"REPEATED_PERSON": table["person_id"].duplicated()})
    _refuse({"FACTS_MISSING": ~table["person_id"].isin(facts["person_id"])})

    table = table.sort_values("person_id", ignore_index=True)
    known = facts.set_index("person_id").loc[table["person_id"]]
    known = known.reset_index(drop=True)
    cells = {name: known[name] for name in known if name in types}
    cells |= {ours: table[name] for ours, name in _FROM_THE_TABLE.items()}
    cells["di_award_year"], cells["di_award_age"] = _award(table, known)
    roster = pd.DataFrame(cells).assign(entry_kind="incumbent")
    _refuse({"NOT_A_BIRTH_DATE": _no_birth_date(roster)})
    roster["claimed"], roster["claim_year"] = _claims(roster)
    for name, kind in types.items():
        text = kind.startswith("text")
        roster[name] = roster[name].astype("object" if text else kind)
    return roster[list(types)]
