"""The yearly table of the projection from 2024, and its checks.

There is one table a year, with a row for each person alive on 31 December
of ``year``; ``age`` is the age reached by then. A monthly amount is the
payment received in that December, which is the benefit for November. So a
row of year Y carries the increases through December Y - 1. In a table from
the file, an amount of 2024 is a twelfth of the source year's sum instead,
which is too little for whoever was first paid during that year. Every amount
and both full benefits are at their row's level, and only the claiming step
raises them, once a year.

:data:`COLUMNS` has every column with its type. In "Int64" columns and in
those of :data:`MAY_BE_MISSING` a cell can be missing: nothing is known then.

* ``monthly_retirement`` and ``monthly_disability`` are the own worker's
  benefit, after any cut or credit for the claim age. ``monthly_survivors``
  and ``monthly_dependents`` are paid on somebody else's record on top of it,
  by the right that ``family_role`` names.
* ``full_benefit`` is the own full monthly benefit. It is missing if nothing
  is paid on the own record, for two worker amounts and for a retirement
  amount before 62. ``claim_factor`` is the own amount divided by it.
* ``cut_by_earnings_test`` marks whose own pay may have cut their benefits in
  the file, on the own record or on another. A spouse's pay doesn't count here;
  the stock's limit ``spouse_amount_may_be_cut`` counts those whose spouse's
  amount it may have cut. A retired worker marked so has
  neither a full benefit nor a factor, unless the benefit was a disability
  benefit before, which the test doesn't cut.
* ``claimed``, ``claim_year``, ``claim_age_months`` and ``claim_at_fra`` say
  what the starting stock knows of the own claim, and ``source_person_id``
  which survey record the person was copied from. No step reads them yet, and
  they stay as they were in 2024.
* ``care_child_person_id`` is the child in somebody's care, paid for it or
  not, and ``care_record`` says whether the child is known as the partner's.
  See :mod:`~populace_dynamics.from_2024.care`.
* ``partner_...`` repeats the own record of the linked spouse or, after a
  death in the run, the late spouse's as last seen.
* ``survivor_outcome`` says what became of a survivor's benefit for people
  widowed in the run, whose partner died in ``partner_died_year``. If it's
  "started", ``survivor_started_year`` is the first year of that benefit,
  whose cut for age goes by it.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd

from populace_dynamics.engine.di_entitlement import DI_EVENTS
from populace_dynamics.from_2024.care import IN_CARE_UNTIL

__all__ = [
    "AMOUNTS",
    "CLAIM",
    "CODES",
    "COLUMNS",
    "MARRIAGE",
    "MAY_BE_MISSING",
    "REASONS",
    "RECORD",
    "as_table",
    "check_changes",
    "check_table",
    "copy_partners",
]

#: The columns that the marriage step decides.
MARRIAGE = {
    "marital_status": "object",
    "spouse_person_id": "Int64",
    "no_link_reason": "object",
    "partner_died_year": "Int64",
    "late_spouse_person_id": "Int64",
    "survivor_outcome": "object",
}
#: The own record that a spouse's row repeats after ``partner_``.
RECORD = {
    "worker_type": "object",
    "full_benefit": "float64",
    "claim_factor": "float64",
    "first_paid_year": "Int64",
    "claim_state": "object",
}
#: The own claim as the starting stock has it.
CLAIM = {
    "claimed": "bool",
    "claim_year": "Int64",
    "claim_age_months": "Int64",
    "claim_at_fra": "bool",
}
#: Every column and its type; "object" stands for text of any text type.
COLUMNS = {
    "person_id": "int64",
    "household_id": "int64",
    "year": "int64",
    "age": "int64",
    "birth_year": "int64",
    "sex": "object",
    "weight": "float64",
    "earnings": "float64",
    **MARRIAGE,
    "survivor_started_year": "Int64",
    "monthly_retirement": "float64",
    "monthly_disability": "float64",
    "monthly_survivors": "float64",
    "monthly_dependents": "float64",
    "family_role": "object",
    "care_child_person_id": "Int64",
    "care_record": "object",
    **RECORD,
    "cut_by_earnings_test": "bool",
    **CLAIM,
    "partner_birth_year": "Int64",
    **{f"partner_{name}": kind for name, kind in RECORD.items()},
    "di_entitled": "bool",
    "di_award_year": "Int64",
    "di_award_age": "Int64",
    "di_recovery_year": "Int64",
    "di_conversion_year": "Int64",
    "di_converted": "bool",
    "di_event": "object",
    "reports_disability": "bool",
    "source_year": "int64",
    "two_benefits_possible": "bool",
    "support_clone_index": "int64",
    "source_person_id": "object",
}
MAY_BE_MISSING = {
    "no_link_reason",
    "survivor_outcome",
    "care_record",
    "full_benefit",
    "claim_factor",
    "partner_worker_type",
    "partner_full_benefit",
    "partner_claim_factor",
    "partner_claim_state",
}
_WORKER_TYPES = (
    "none",
    "retired_worker",
    "disabled_worker",
    "two_worker_amounts",
    "retirement_before_62",
)
_CLAIM_STATES = ("paid", "never", "not_yet")
#: The values of each text column.
CODES = {
    "sex": ("female", "male"),
    "marital_status": ("never_married", "married", "divorced", "widowed"),
    "no_link_reason": ("separated", "spouse_absent", "link_missing"),
    "survivor_outcome": (
        "waiting",
        "started",
        "own_is_larger",
        "earlier_is_larger",
        "partner_not_paid",
        "no_full_benefit",
        "no_link",
    ),
    "family_role": ("none", "adult", "carer", "child", "adult_child"),
    "care_record": ("partner", "unknown"),
    "worker_type": _WORKER_TYPES,
    "claim_state": _CLAIM_STATES,
    "partner_worker_type": _WORKER_TYPES,
    "partner_claim_state": _CLAIM_STATES,
    "di_event": DI_EVENTS,
}
#: The four monthly amounts by kind, and why each can change.
REASONS = {
    "retirement": ("converted",),
    "disability": ("converted", "recovered"),
    "survivors": (
        "widowed",
        "kept",
        "own_ended",
        "reached_18",
        "no_child_under_16",
    ),
    "dependents": (
        "worker_died",
        "worker_not_paid",
        "own_ended",
        "reached_18",
        "no_child_under_16",
    ),
}
AMOUNTS = [f"monthly_{kind}" for kind in REASONS]
#: Dollars this close are the same amount, computed in another order.
_ROUNDING = 1e-6
#: The year of the first table, and the highest age in it.
_START, _OLDEST = 2024, 120
#: Below this every whole number has a floating-point number of its own.
_EXACT = 2**53


def as_table(cells: pd.DataFrame) -> pd.DataFrame:
    """These cells as a table: all columns in their types, others missing.

    A flag can't be missing: as "bool", a missing cell would turn into True.
    """
    table = cells.reindex(columns=list(COLUMNS))
    flags = [name for name, kind in COLUMNS.items() if kind == "bool"]
    _refuse({f"no value in {name}": table[name].isna() for name in flags})
    return table.astype(COLUMNS)


def _refuse(faults: Mapping[str, object]) -> None:
    """Stop if a rule is broken, and say on how many rows."""
    counts = {rule: int(np.sum(rows)) for rule, rows in faults.items()}
    broken = [f"{rule}: {n} row(s)" for rule, n in counts.items() if n]
    if broken:
        raise ValueError("; ".join(broken))


def _differ(one: pd.Series, other: pd.Series, within: float = 0) -> pd.Series:
    """Where two columns differ; two missing cells are the same."""
    if within:
        same = (one - other).abs() <= within
    else:
        same = (one == other).fillna(False).astype(bool)
    return ~(same | (one.isna() & other.isna()))


def _check_columns(table: pd.DataFrame) -> None:
    kinds = {name: str(kind) for name, kind in table.dtypes.items()}
    text = {"object", "str", "string"}
    wrong = {
        "missing columns": COLUMNS.keys() - kinds.keys(),
        "unknown columns": kinds.keys() - COLUMNS.keys(),
        "columns of another type": {
            name
            for name, kind in COLUMNS.items()
            if name in kinds
            and kinds[name] not in (text if kind == "object" else {kind})
        },
    }
    found = [
        f"{what}: {sorted(names)}" for what, names in wrong.items() if names
    ]
    if found:
        raise ValueError("; ".join(found))


def check_table(frame: pd.DataFrame) -> None:
    """Refuse a table that breaks a rule, with a ``ValueError``.

    The error names the broken rules and the number of rows, not the people.
    Wrong columns, and then repeated numbers, are named alone, because the
    other rules can't be checked with them.
    """
    _check_columns(frame)
    _refuse({"a repeated person_id": frame["person_id"].duplicated()})
    faults = {
        "more than one year in the table": frame["year"]
        != frame["year"].min(),
        "an age that isn't year less birth year": frame["age"]
        != frame["year"] - frame["birth_year"],
        "an age below 0": frame["age"] < 0,
        # The chances of death go on above it, so a survivor can grow older.
        f"somebody older than {_OLDEST} at the start": frame["birth_year"]
        < _START - _OLDEST,
    }
    for name, codes in CODES.items():
        known = frame[name].isin(codes)
        if name in MAY_BE_MISSING:
            known |= frame[name].isna()
        faults[f"a code in {name} that isn't one of {codes}"] = ~known
    for name in (n for n, kind in COLUMNS.items() if kind == "float64"):
        good = np.isfinite(frame[name]) & (frame[name] >= 0)
        if name in MAY_BE_MISSING:
            good |= frame[name].isna()
        faults[f"a wrong amount in {name}"] = ~good
    _refuse(faults | _wrong_links(frame) | _wrong_payments(frame))


def _wrong_links(table: pd.DataFrame) -> dict[str, pd.Series]:
    married = table["marital_status"] == "married"
    linked = table["spouse_person_id"].notna()
    reason = table["no_link_reason"].notna()
    own = table[linked].reset_index(drop=True)
    theirs = table.set_index("person_id").reindex(
        own["spouse_person_id"].astype("int64")
    )
    theirs = theirs.reset_index(drop=True)
    faults = {
        "neither a link nor a reason": married & ~linked & ~reason,
        "a reason on somebody linked or not married": reason
        & (linked | ~married),
        "a link to oneself": own["spouse_person_id"] == own["person_id"],
        "a link to nobody in the table": theirs["year"].isna(),
        "a one-sided link": _differ(
            theirs["spouse_person_id"], own["person_id"]
        ),
        "a link to somebody who isn't married": theirs["marital_status"]
        != "married",
        "an outcome without the year of a partner's death, or the reverse": (
            table["survivor_outcome"].isna()
            != table["partner_died_year"].isna()
        ),
    }
    died, late = table["partner_died_year"], table["late_spouse_person_id"]
    faults |= {
        "a partner's death for somebody who wasn't widowed": died.notna()
        & (table["marital_status"] != "widowed"),
        "a partner's death beside a living spouse": died.notna() & linked,
        "a partner's death after this year": died.gt(table["year"]).fillna(
            False
        ),
        "a late spouse without the year of the death": late.notna()
        & died.isna(),
        "a late spouse who is alive": late.isin(table["person_id"]),
    }
    started = table["survivor_started_year"]
    faults["a benefit started without its year, or the reverse"] = (
        table["survivor_outcome"].eq("started").fillna(False).astype(bool)
        != started.notna()
    )
    faults["a benefit started before the death or after this year"] = (
        started.lt(table["partner_died_year"]) | started.gt(table["year"])
    ).fillna(False)
    for name in ("birth_year", *RECORD):
        faults[f"another {name} than the partner's {name}"] = _differ(
            own[f"partner_{name}"], theirs[name]
        )
    return faults


def _wrong_payments(table: pd.DataFrame) -> dict[str, pd.Series]:
    own = table["monthly_retirement"] + table["monthly_disability"]
    others = table["monthly_survivors"] + table["monthly_dependents"]
    record = table["full_benefit"].notna() | table["claim_factor"].notna()
    paid = table["full_benefit"] * table["claim_factor"]
    child = table["care_child_person_id"]
    carer = table["family_role"] == "carer"
    retired = table["worker_type"] == "retired_worker"
    # Conversions keep the full benefit of the disability benefit.
    cut = table["cut_by_earnings_test"] & table["di_conversion_year"].isna()
    known = (table["worker_type"] == "disabled_worker") | (retired & ~cut)
    homes = table.set_index("person_id")["household_id"]
    childs_home = homes.reindex(child.fillna(-1).astype("int64")).to_numpy()
    grown = (table["age"] >= IN_CARE_UNTIL) & ~table["reports_disability"]
    kind = table["worker_type"]
    retired, disabled = (
        table[f"monthly_{name}"] > 0 for name in ("retirement", "disability")
    )
    # Of two worker amounts one can be left after a conversion or a recovery.
    fits = np.select(
        [
            kind == "none",
            kind == "disabled_worker",
            kind == "two_worker_amounts",
        ],
        [~retired & ~disabled, disabled & ~retired, retired | disabled],
        retired & ~disabled,
    )
    return {
        "di_entitled that disagrees with the disability amount": table[
            "di_entitled"
        ]
        != (table["monthly_disability"] > 0),
        "claim_state that disagrees with the own amounts": (
            table["claim_state"] == "paid"
        )
        != (own > 0),
        "family_role that disagrees with the amounts on others' records": (
            table["family_role"] == "none"
        )
        != (others == 0),
        "a full benefit times its factor that isn't the own amount": record
        & ~((paid - own).abs() <= _ROUNDING),
        "a full benefit that disagrees with worker_type": table[
            "full_benefit"
        ].notna()
        != known,
        "another worker_type than the own amounts have": ~fits.astype(bool),
        "a child in care who is the carer": child.eq(
            table["person_id"]
        ).fillna(False),
        f"a child in care who is {IN_CARE_UNTIL} or over and not disabled": (
            child.isin(table.loc[grown, "person_id"])
        ),
        "a carer without a child": carer & child.isna(),
        "a child in care without a care_record, or the reverse": child.isna()
        != table["care_record"].isna(),
        "a child in care who isn't in the household": child.notna()
        & (childs_home != table["household_id"]),
    }


def copy_partners(frame: pd.DataFrame) -> pd.DataFrame:
    """The table with each linked spouse's own record as it stands now.

    The cells of everybody else stay as they are: a widow(er) of the run
    keeps the late spouse's record. A link to nobody gives missing cells,
    which ``check_table`` refuses.
    """
    out = frame.copy()
    linked = out["spouse_person_id"].notna()
    theirs = frame.set_index("person_id").reindex(
        out.loc[linked, "spouse_person_id"].astype("int64")
    )
    for name in ("birth_year", *RECORD):
        column = f"partner_{name}"
        cells = theirs[name].astype(COLUMNS[column])
        out.loc[linked, column] = cells.to_numpy()
    return out


def _not_whole(numbers: pd.Series) -> pd.Series:
    """Which cells aren't exact whole numbers, a missing one included."""
    found = pd.to_numeric(numbers, errors="coerce").astype("Float64")
    whole = found.eq(found.round()) & found.abs().lt(_EXACT)
    return ~whole.fillna(False).astype(bool)


def _did_not_happen(
    changes: pd.DataFrame, old: pd.DataFrame, new: pd.DataFrame, up: float
) -> np.ndarray:
    """Which changes have a reason that the two tables don't bear out."""
    who = changes["person_id"]
    was, now = old.loc[who], new.loc[who]
    year = now["year"]

    def this_year(column: str) -> pd.Series:
        return now[column].eq(year).fillna(False).astype(bool)

    recovered = new["di_recovery_year"].eq(new["year"]).fillna(False)
    home = recovered.groupby(new["household_id"]).any()
    spouse = now["spouse_person_id"].isin(new.index[recovered])
    died, recovers = this_year("partner_died_year"), this_year(
        "di_recovery_year"
    )
    # An own amount that ended in the same year may have been added first.
    after = changes["after"].to_numpy()
    ended = was["monthly_dependents"] * up
    more = ended + was["monthly_disability"] * up
    is_ended = (ended - after).abs().le(_ROUNDING)
    is_ended |= recovers & (more - after).abs().le(_ROUNDING)
    happened = {
        "converted": this_year("di_conversion_year"),
        "recovered": recovers,
        "own_ended": recovers,
        "widowed": this_year("survivor_started_year"),
        "kept": died & is_ended,
        "worker_died": died,
        "worker_not_paid": now["household_id"].map(home).astype(bool) | spouse,
        "reached_18": was["family_role"].eq("child") & now["age"].ge(18),
        "no_child_under_16": was["family_role"].eq("carer")
        & now["care_child_person_id"].isna(),
    }
    wrong = np.zeros(len(changes), dtype=bool)
    for reason, rows in happened.items():
        named = changes["reason"].eq(reason).to_numpy(dtype=bool)
        wrong |= named & ~rows.to_numpy(dtype=bool)
    return wrong


def check_changes(
    before: pd.DataFrame,
    after: pd.DataFrame,
    increase: float,
    changes: pd.DataFrame,
) -> None:
    """Refuse a year in which an amount changed and nobody said why.

    ``before`` and ``after`` are the tables of two years in a row, and
    ``increase`` is the one between them, as a fraction. For everybody with a
    row in both, each monthly amount is last year's, raised, or ``changes``
    has exactly one row for it, with the ``kind``, a ``reason`` from
    :data:`REASONS`, last year's amount, raised, as ``before``, and this
    year's as ``after``. What the reason names has to have happened to that
    person this year, as far as the tables show it. A late spouse's full benefit is last year's, raised.
    """
    old, new = before.set_index("person_id"), after.set_index("person_id")
    new = new[new.index.isin(old.index)]
    old = old.loc[new.index]
    _refuse(
        {
            f"a {name} that isn't a whole number": _not_whole(changes[name])
            for name in ("person_id", "year")
        }
    )
    changes = changes.astype(
        {"person_id": "int64", "before": "float64", "after": "float64"}
    )
    pairs = {(kind, reason) for kind in REASONS for reason in REASONS[kind]}
    listed = zip(changes["kind"], changes["reason"], strict=True)
    _refuse(
        {
            "a change with an unknown kind or reason": [
                pair not in pairs for pair in listed
            ],
            "a change of another year": ~changes["year"].isin(new["year"]),
            "a change for somebody who isn't in both tables": ~changes[
                "person_id"
            ].isin(new.index),
            "two changes of one amount": changes.duplicated(
                ["person_id", "kind"]
            ),
        }
    )
    faults = {
        "a reason that the tables don't bear out": _did_not_happen(
            changes, old, new, 1 + increase
        )
    }
    for kind in REASONS:
        raised = old[f"monthly_{kind}"] * (1 + increase)
        now = new[f"monthly_{kind}"]
        changed = _differ(now, raised, _ROUNDING)
        rows = changes[changes["kind"] == kind].set_index("person_id")
        who = rows.index
        faults[f"{kind}: changed and not listed"] = changed & ~now.index.isin(
            who
        )
        faults[f"{kind}: listed and not changed"] = ~changed.loc[who]
        faults[f"{kind}: other amounts in the list than in the tables"] = (
            _differ(rows["before"], raised.loc[who], _ROUNDING)
            | _differ(rows["after"], now.loc[who], _ROUNDING)
        )
    faults[
        "a late spouse's full benefit that isn't last year's, raised"
    ] = new["late_spouse_person_id"].notna() & _differ(
        new["partner_full_benefit"],
        old["partner_full_benefit"] * (1 + increase),
        _ROUNDING,
    )
    _refuse(faults)
