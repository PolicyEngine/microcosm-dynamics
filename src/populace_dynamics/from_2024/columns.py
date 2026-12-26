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
* ``dependents_for_child`` says that the dependent's amount isn't the
  person's own: the file has it paid to an adult for a child, on a record
  that nobody names. ``family_role`` leaves it out, and only the yearly
  increase changes it.
* ``full_benefit`` is the own full monthly benefit. It is missing if nothing
  is paid on the own record, for two worker amounts and for a retirement
  amount before 62. ``claim_factor`` is the own amount divided by it.
* ``care_child_person_id`` is the child in somebody's care, paid for it or
  not, and ``care_record`` says whether the child is known as the partner's.
  See :mod:`~populace_dynamics.from_2024.care`.
* ``partner_...`` repeats the own record of the linked spouse or, after a
  death in the run, the late spouse's as last seen. For a late spouse with a
  number, ``partner_claim_state`` can't be missing. If nobody knows whether
  the late spouse was paid, it's "unknown".
* ``survivor_outcome`` says what became of a survivor's benefit for people
  widowed in the run, whose partner died in ``partner_died_year``. If it's
  "started", ``survivor_started_year`` is the first year of that benefit,
  whose cut for age goes by it. The year stays if the outcome becomes
  "own_is_larger" later, when the care of a child ends.

:data:`WHY` is the table of the reasons for which an amount can change.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import NamedTuple

import numpy as np
import pandas as pd

from populace_dynamics.engine.di_entitlement import DI_EVENTS
from populace_dynamics.from_2024.care import (
    IN_CARE_UNTIL,
    is_disabled,
    paid_as_a_dependent,
    the_next_child,
)

__all__ = [
    "AMOUNTS",
    "CODES",
    "COLUMNS",
    "MARRIAGE",
    "MAY_BE_MISSING",
    "REASONS",
    "RECORD",
    "WHY",
    "Why",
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
    "dependents_for_child": "bool",
    "care_child_person_id": "Int64",
    "care_record": "object",
    **RECORD,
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
        "partner_unknown",
        "no_full_benefit",
        "no_link",
    ),
    "family_role": ("none", "adult", "carer", "child", "adult_child"),
    "care_record": ("partner", "unknown"),
    "worker_type": _WORKER_TYPES,
    "claim_state": _CLAIM_STATES,
    "partner_worker_type": _WORKER_TYPES,
    # Of a late spouse alone it can be unknown whether there was a benefit.
    "partner_claim_state": (*_CLAIM_STATES, "unknown"),
    "di_event": DI_EVENTS,
}


class Why(NamedTuple):
    """One way for an amount to change, a line of :data:`WHY`.

    An amount of this ``kind`` changes for this ``reason`` if ``who`` fits the
    person whose amount it is, ``event`` has happened this year, and the
    amount ``moves`` like this, compared with last year's, raised.
    """

    kind: str
    reason: str
    who: str
    event: str
    moves: str


#: Every way for an amount to change. No line is about a dependent's amount
#: that an adult is paid for a child. :func:`check_changes` reads this table,
#: and :func:`_who`, :func:`_events` and :func:`_moves` say what its words
#: mean. "Of the run" is a benefit with a ``survivor_started_year``. The age
#: for it is 60, or 50 with an own disability benefit. Where a line takes an
#: amount to nothing, no other event of the year moves it anywhere else,
#: unless a benefit of the run starts.
WHY = (
    Why(
        "retirement",
        "converted",
        "somebody of 65 or over",
        "the own disability benefit converts",
        "up by the disability benefit",
    ),
    Why(
        "disability",
        "converted",
        "somebody of 65 or over",
        "the own disability benefit converts",
        "to nothing",
    ),
    Why(
        "disability",
        "recovered",
        "anybody",
        "the own disability benefit ends",
        "to nothing",
    ),
    Why(
        "survivors",
        "widowed",
        "a widow(er) of the age for it, who had no benefit of the run",
        "a benefit of the run starts",
        "up",
    ),
    Why(
        "survivors",
        "kept",
        "a dependent spouse, 60 or over",
        "the partner dies",
        "to the dependent's amount",
    ),
    Why(
        "survivors",
        "own_ended",
        "a widow(er) with a benefit of the run, 60 or over",
        "the own disability benefit ends",
        "up, by the disability benefit at most",
    ),
    Why(
        "survivors",
        "own_ended",
        "a widow(er) with a benefit of the run, under 60",
        "the own disability benefit ends",
        "to nothing",
    ),
    Why(
        "survivors",
        "own_ended",
        "a carer, or an adult of 60 or over, paid as a survivor",
        "the own disability benefit ends",
        "up by the disability benefit",
    ),
    Why(
        "survivors",
        "care_ended",
        "a widow(er) with a benefit of the run",
        "the late partner's last child leaves care",
        "down",
    ),
    Why(
        "survivors",
        "reached_18",
        "a child, not disabled",
        "18 is reached",
        "to nothing",
    ),
    Why(
        "survivors",
        "no_child_under_16",
        "a carer without another right",
        "the last child leaves care",
        "to nothing",
    ),
    Why(
        "dependents",
        "worker_died",
        "a dependent spouse",
        "the partner dies",
        "to nothing",
    ),
    Why(
        "dependents",
        "worker_not_paid",
        "a dependent spouse",
        "the linked partner recovers and has no own amount left",
        "to nothing",
    ),
    Why(
        "dependents",
        "worker_not_paid",
        "a child of any age",
        "somebody else at home recovers and nobody there has a record left",
        "to nothing",
    ),
    Why(
        "dependents",
        "own_ended",
        "a carer, or an adult of 60 or over, not paid as a survivor",
        "the own disability benefit ends",
        "up by the disability benefit",
    ),
    Why(
        "dependents",
        "own_ended",
        "a child of any age",
        "only the child recovers and nobody at home has a record left",
        "to nothing",
    ),
    Why(
        "dependents",
        "reached_18",
        "a child, not disabled",
        "18 is reached",
        "to nothing",
    ),
    Why(
        "dependents",
        "no_child_under_16",
        "a carer without another right",
        "the last child leaves care",
        "to nothing",
    ),
)
#: The four monthly amounts by kind, and the reasons for which each changes.
REASONS = {
    kind: tuple(dict.fromkeys(x.reason for x in WHY if x.kind == kind))
    for kind in dict.fromkeys(x.kind for x in WHY)
}
AMOUNTS = [f"monthly_{kind}" for kind in REASONS]
#: Dollars this close are the same amount, computed in another order.
_ROUNDING = 1e-6
#: The year of the first table, and the highest age in it.
_START, _OLDEST = 2024, 120
#: Below this every whole number has a floating-point number of its own.
_EXACT = 2**53
#: The outcomes that are worked out from the late partner's full benefit.
_WORKED_OUT = ("started", "own_is_larger", "earlier_is_larger")
#: The years in a row that can't come after the row's own.
_PAST = (
    "first_paid_year",
    "di_award_year",
    "di_recovery_year",
    "di_conversion_year",
)
#: What nothing in the run changes about a person.
_SAME = (
    "birth_year",
    "sex",
    "household_id",
    "reports_disability",
    "dependents_for_child",
)
#: These ages are those of ``pay``: a child is paid until 18, and from 62, 60
#: and 50 on a spouse, a widow(er) and a disabled one need no child in care.
_CHILD_UNTIL, _SPOUSE_FROM, _WIDOW_FROM, _DISABLED_FROM = 18, 62, 60, 50
#: Nobody's full retirement age is lower, 416(l)(1).
_RETIRED_FROM = 65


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
    other rules can't be checked with them. What it looks at:

    * the columns, their types, the codes and the range of the numbers;
    * ages, and that no year of a payment, an award, a recovery, a conversion
      or a death comes after the row's own;
    * links between spouses, on both rows, and the copy of the partner's
      record;
    * a late spouse, who has no row but a claim status, and an outcome that
      fits that record and the survivor's amount;
    * the own amounts against the full benefit, the claim and the type of
      worker, and other amounts against the role by which they are paid;
    * that an amount for a child is one, and an adult's;
    * that no wife's or husband's amount goes on after a death in the run;
    * a child in care, who is at home and under 16 or disabled.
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
    # A benefit that began while a child was in care can be less than the own
    # one later. Its year stays then.
    started = table["survivor_started_year"]
    outcome = table["survivor_outcome"]
    faults["a benefit started without its year, or the reverse"] = (
        outcome.isin(["started"]) & started.isna()
    ) | (started.notna() & ~outcome.isin(["started", "own_is_larger"]))
    faults["a benefit started before the death or after this year"] = (
        started.lt(table["partner_died_year"]) | started.gt(table["year"])
    ).fillna(False)
    for name in ("birth_year", *RECORD):
        faults[f"another {name} than the partner's {name}"] = _differ(
            own[f"partner_{name}"], theirs[name]
        )
    return faults | _wrong_outcomes(table)


def _wrong_outcomes(table: pd.DataFrame) -> dict[str, pd.Series]:
    """Outcomes that a late partner's record or the amounts contradict.

    "Waiting" is also said before anybody has looked at the record.
    """
    outcome, state = table["survivor_outcome"], table["partner_claim_state"]
    late = table["late_spouse_person_id"].notna()
    paid = late & state.isin(["paid"])
    figures = ["partner_full_benefit", "partner_claim_factor"]
    known = table[figures].notna().all(axis=1)
    gives = {
        "no_link": ~late,
        "partner_unknown": late & state.isin(["unknown"]),
        "partner_not_paid": late & state.isin(["never", "not_yet"]),
        "no_full_benefit": paid & ~known,
        **dict.fromkeys(_WORKED_OUT, paid & known),
    }
    wrong = pd.Series(False, index=table.index)
    for name, rows in gives.items():
        wrong |= outcome.isin([name]) & ~rows
    paying = outcome.isin(["started", "earlier_is_larger"])
    return {
        "a late spouse without a partner_claim_state": late & state.isna(),
        "a full benefit of a late spouse who was never paid": (
            late
            & state.isin(["never", "not_yet"])
            & table["partner_full_benefit"].notna()
        ),
        "an outcome that the late partner's record doesn't give": wrong,
        "a survivor's benefit that is larger or started without a payment": (
            paying & ~(table["monthly_survivors"] > 0)
        ),
    }


def _wrong_payments(table: pd.DataFrame) -> dict[str, pd.Series]:
    own = table["monthly_retirement"] + table["monthly_disability"]
    dependents = paid_as_a_dependent(table)
    others = table["monthly_survivors"] + dependents
    # What an adult is paid for a child.
    childs = table["monthly_dependents"].where(table["age"] >= _CHILD_UNTIL, 0)
    record = table["full_benefit"].notna() | table["claim_factor"].notna()
    paid = table["full_benefit"] * table["claim_factor"]
    child = table["care_child_person_id"]
    carer = table["family_role"] == "carer"
    homes = table.set_index("person_id")["household_id"]
    childs_home = homes.reindex(child.fillna(-1).astype("int64")).to_numpy()
    grown = (table["age"] >= IN_CARE_UNTIL) & ~is_disabled(table)
    kind = table["worker_type"]
    retired, disabled = (
        table[f"monthly_{name}"] > 0 for name in ("retirement", "disability")
    )
    first, died = table["partner_first_paid_year"], table["partner_died_year"]
    late = {
        f"a {name} after this year": table[name]
        .gt(table["year"])
        .fillna(False)
        .astype(bool)
        for name in _PAST
    }
    late["a partner_first_paid_year after the partner's death"] = (
        first.gt(died).fillna(False).astype(bool)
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
    return late | {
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
        "a dependent's amount after the partner's death": died.notna()
        & table["family_role"].isin(["adult", "carer"])
        & (dependents > 0),
        "an amount for a child that is 0 or a child's own": (
            table["dependents_for_child"] & childs.eq(0)
        ),
        "a full benefit times its factor that isn't the own amount": record
        & ~((paid - own).abs() <= _ROUNDING),
        "a full benefit that disagrees with worker_type": table[
            "full_benefit"
        ].notna()
        != table["worker_type"].isin(["retired_worker", "disabled_worker"]),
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


def _is_true(cells: pd.Series) -> np.ndarray:
    """A mask from a comparison in which a missing cell counts as no."""
    return cells.fillna(False).to_numpy(dtype=bool)


def _gone(was: pd.DataFrame, now: pd.DataFrame, name: str) -> np.ndarray:
    """Who has lost an own disability benefit in this year, by column ``name``.

    ``name`` has the year of a recovery or a conversion. That year alone isn't
    enough: the benefit must have been paid last year, and not any more. The
    rows of ``was`` and ``now`` are of the same people in the same order.
    """
    column = "monthly_disability"
    gone = was[column].to_numpy() > 0
    gone &= now[column].to_numpy() == 0
    return gone & _is_true(now[name].eq(now["year"]))


def _who(was: pd.DataFrame, now: pd.DataFrame) -> dict[str, np.ndarray]:
    """The people that the words of :data:`WHY` mean, one cell a change.

    ``was`` and ``now`` have last year's row and this year's for the person of
    each change. The role is last year's, by which the amount was paid.
    """
    role, age = was["family_role"], now["age"].to_numpy()
    spouse = role.isin(["adult", "carer"]).to_numpy()
    carer, child = (role.eq(name).to_numpy() for name in ("carer", "child"))
    begun = was["survivor_started_year"].notna().to_numpy()
    survivor = was["monthly_survivors"].to_numpy() > 0
    dependent = spouse & (paid_as_a_dependent(was).to_numpy() > 0)
    disabled = is_disabled(now).to_numpy(dtype=bool)
    benefit = now["monthly_disability"].to_numpy() > 0
    unable = disabled | benefit
    from_60 = age >= _WIDOW_FROM
    widow = from_60 | (unable & (age >= _DISABLED_FROM))
    starts = from_60 | (benefit & (age >= _DISABLED_FROM))
    adds = ~begun & (carer | (spouse & from_60))
    widowed = _is_true(now["partner_died_year"].eq(now["year"]))
    return {
        "anybody": np.ones(len(was), dtype=bool),
        "somebody of 65 or over": age >= _RETIRED_FROM,
        "a widow(er) of the age for it, who had no benefit of the run": (
            now["partner_died_year"].notna().to_numpy() & ~begun & starts
        ),
        "a widow(er) with a benefit of the run": begun,
        "a widow(er) with a benefit of the run, 60 or over": begun & from_60,
        "a widow(er) with a benefit of the run, under 60": begun & ~from_60,
        "a dependent spouse": dependent,
        "a dependent spouse, 60 or over": dependent & from_60,
        "a carer, or an adult of 60 or over, paid as a survivor": (
            adds & survivor
        ),
        "a carer, or an adult of 60 or over, not paid as a survivor": (
            adds & ~survivor
        ),
        "a carer without another right": (
            carer
            & ~(age >= _SPOUSE_FROM)
            & ~(survivor & widow)
            & ~(widowed & from_60)
        ),
        "a child, not disabled": child & ~disabled,
        "a child of any age": role.isin(["child", "adult_child"]).to_numpy(),
    }


def _events(
    was: pd.DataFrame, now: pd.DataFrame, old: pd.DataFrame, new: pd.DataFrame
) -> dict[str, np.ndarray]:
    """What has happened this year, in the words of :data:`WHY`.

    ``old`` and ``new`` are the tables of everybody, by ``person_id``. A child
    has left care only if it has died or grown, or isn't disabled any more,
    whatever the carer's row says. It was the late partner's last one if
    :func:`~populace_dynamics.from_2024.care.the_next_child` finds no other
    child of the partner's by last year's ``care_record`` and this year's
    amounts.
    """
    year, homes = now["year"], new["household_id"]
    own = new["monthly_retirement"] + new["monthly_disability"] > 0
    last = old[["monthly_disability"]].reindex(new.index)
    recovered = _gone(last, new, "di_recovery_year")
    recovered = pd.Series(recovered, index=new.index)
    # Somebody whose partner died in the run stands for a dead parent.
    record = (own | new["partner_died_year"].notna()).groupby(homes).any()
    none_left = ~now["household_id"].map(record).to_numpy(dtype=bool)
    recovers = recovered.loc[now.index].to_numpy()
    others = recovered.groupby(homes).sum()
    others = now["household_id"].map(others).to_numpy() - recovers
    unpaid = new.index[recovered & ~own]
    knew, knows = (
        _is_true(table["care_record"].eq("partner")) for table in (was, now)
    )
    knew_all = old["care_record"].reindex(new.index).to_numpy()
    follows = the_next_child(new.reset_index().assign(care_record=knew_all))
    follows = follows["care_record"].eq("partner").set_axis(new.index)
    another = follows.loc[now.index].to_numpy()
    young = new["age"].lt(IN_CARE_UNTIL)
    child = was["care_child_person_id"]
    left = child.notna() & ~child.isin(new.index[young | is_disabled(new)])
    left = left.to_numpy(dtype=bool)
    none_young = ~now["household_id"].map(young.groupby(homes).any())
    none_young &= now["care_child_person_id"].isna()
    return {
        "the own disability benefit converts": _gone(
            was, now, "di_conversion_year"
        ),
        "the own disability benefit ends": recovers,
        "a benefit of the run starts": _is_true(
            now["survivor_started_year"].eq(year)
        ),
        "the partner dies": _is_true(now["partner_died_year"].eq(year)),
        "the linked partner recovers and has no own amount left": (
            now["spouse_person_id"].isin(unpaid).to_numpy(dtype=bool)
        ),
        "somebody else at home recovers and nobody there has a record left": (
            (others > 0) & none_left
        ),
        "only the child recovers and nobody at home has a record left": (
            recovers & (others == 0) & none_left
        ),
        "18 is reached": now["age"].to_numpy() >= _CHILD_UNTIL,
        "the last child leaves care": left & none_young.to_numpy(dtype=bool),
        "the late partner's last child leaves care": (
            left & knew & ~knows & ~another
        ),
    }


def _moves(
    changes: pd.DataFrame, was: pd.DataFrame, now: pd.DataFrame, up: float
) -> dict[str, np.ndarray]:
    """How the amounts have moved, in the words of :data:`WHY`."""
    # That module reads CODES from this one, so it can't be imported above.
    from populace_dynamics.from_2024.widowing import _CENT

    before, after = (changes[name].to_numpy() for name in ("before", "after"))
    disability = was["monthly_disability"].to_numpy() * up
    dependents = was["monthly_dependents"].to_numpy() * up
    # An own benefit that ended in the same year was added to it before, if it
    # wasn't added to an earlier survivors' amount.
    recovers = _gone(was, now, "di_recovery_year")
    recovers &= was["monthly_survivors"].to_numpy() == 0
    added = np.where(recovers, disability, 0.0)
    # ``new_widow`` pays nothing beside an own benefit if less than a cent is
    # due. After the own benefit has ended, that part is paid with the rest. In
    # a run to 2027 it has been raised once at most by then. An amount that was
    # paid before, even one of a cent, leaves nothing over.
    unpaid_part = np.where(before <= _ROUNDING, _CENT * up, 0.0)

    def is_now(amounts: np.ndarray) -> np.ndarray:
        return np.abs(after - amounts) <= _ROUNDING

    rises = after > before + _ROUNDING
    return {
        "to nothing": is_now(np.zeros(len(changes))),
        "up": rises,
        "down": after < before - _ROUNDING,
        "up by the disability benefit": rises & is_now(before + disability),
        "up, by the disability benefit at most": (
            rises & (after <= before + disability + unpaid_part + _ROUNDING)
        ),
        "to the dependent's amount": rises & is_now(dependents + added),
    }


def _not_borne_out(
    changes: pd.DataFrame, old: pd.DataFrame, new: pd.DataFrame, up: float
) -> np.ndarray:
    """Which changes fit no line of :data:`WHY` for their kind and reason."""
    was, now = old.loc[changes["person_id"]], new.loc[changes["person_id"]]
    who, events = _who(was, now), _events(was, now, old, new)
    moves = _moves(changes, was, now, up)
    found = np.zeros(len(changes), dtype=bool)
    ended = {kind: found.copy() for kind in REASONS}
    for line in WHY:
        if line.moves == "to nothing":
            ended[line.kind] |= who[line.who] & events[line.event]
    for line in WHY:
        named = changes["kind"].eq(line.kind) & changes["reason"].eq(
            line.reason
        )
        fits = who[line.who] & events[line.event] & moves[line.moves]
        # What an event has ended stays at nothing, whatever else happens.
        # Only a widow(er)'s benefit can start in the same year.
        if line.moves != "to nothing" and line.reason != "widowed":
            fits &= ~ended[line.kind]
        found |= named.to_numpy(dtype=bool) & fits
    # Nothing that happens at home changes what is paid for a child.
    for_child = was["dependents_for_child"].to_numpy()
    return ~found | (changes["kind"].eq("dependents").to_numpy() & for_child)


def _other_people(
    old: pd.DataFrame, new: pd.DataFrame, up: float
) -> dict[str, pd.Series]:
    """Where a person, a spouse or a late spouse is somebody else than before.

    Nobody marries, divorces or moves in the run. So a link stays until one of
    the two dies, and a late spouse and their record stay for good.
    """
    year, spouse = new["year"], old["spouse_person_id"]
    faults = {
        f"another {name} than last year": _differ(new[name], old[name])
        for name in _SAME
    }
    linked = new["spouse_person_id"].notna()
    faults["another spouse than last year's"] = linked & _differ(
        new["spouse_person_id"], spouse
    )
    # The married alone can be widowed, and nothing else happens to a marriage.
    dies = new["partner_died_year"].eq(year).fillna(False).astype(bool)
    dies &= old["partner_died_year"].isna()
    widowed = dies & old["marital_status"].eq("married")
    widowed &= new["marital_status"].eq("widowed")
    other = _differ(new["marital_status"], old["marital_status"])
    faults["a marital status that doesn't follow from last year's"] = (
        other | dies
    ) & ~widowed
    # A spouse whose link has ended is the late one, and nobody else is.
    late, before = (t["late_spouse_person_id"] for t in (new, old))
    expected = before.fillna(spouse.mask(linked))
    faults["a late spouse who isn't last year's, or last year's spouse"] = (
        _differ(late, expected)
    )
    # Under 60 a recovery ends the right to a benefit, and its start goes.
    ended = _gone(old, new, "di_recovery_year")
    ended &= new["age"].lt(_WIDOW_FROM).to_numpy()
    for name, what, may_go in (
        ("partner_died_year", "a partner's death", False),
        ("survivor_started_year", "the start of a benefit", ended),
    ):
        # A year that was there stays, and a new one is this year.
        there = old[name].notna() | new[name].notna()
        since = old[name].fillna(year).where(there)
        wrong = _differ(new[name], since) & ~(new[name].isna() & may_go)
        faults[f"{what} in another year than last year's table has"] = wrong
    for name in ("birth_year", *RECORD):
        column = f"partner_{name}"
        if name != "full_benefit":
            faults[f"another {column} of a late spouse than last year"] = (
                late.notna() & _differ(new[column], old[column])
            )
    faults[
        "a late spouse's full benefit that isn't last year's, raised"
    ] = late.notna() & _differ(
        new["partner_full_benefit"],
        old["partner_full_benefit"] * up,
        _ROUNDING,
    )
    return faults


def check_changes(
    before: pd.DataFrame,
    after: pd.DataFrame,
    increase: float,
    changes: pd.DataFrame,
) -> None:
    """Refuse a year in which an amount changed without a reason that fits.

    ``before`` and ``after`` are the tables of two years in a row, and
    ``increase`` is the one between them, as a fraction. ``changes`` has a row
    for each amount that isn't last year's, raised: the ``person_id``, the
    ``year``, the ``kind``, a ``reason``, last year's amount, raised, as
    ``before``, and this year's as ``after``.

    For everybody with a row in both tables it promises that

    * each monthly amount is last year's, raised, or has exactly one row;
    * each row has the amounts of the tables, and names an amount that moved;
    * each row fits a line of :data:`WHY`: the kind, the reason, the person,
      what happened this year, and which way the amount moved. If an event
      of the year ends the amount, that's to nothing, unless a benefit of the
      run starts;
    * the person has the same birth year, sex, household and reported
      disability as last year, and the dependent's amount is for a child if
      it was;
    * a marital status is last year's, or a married person is widowed by a
      partner's death of this year;
    * a linked spouse is last year's;
    * a late spouse is last year's or was last year's spouse, has the same
      record, and a full benefit that is last year's, raised;
    * a partner's death and the start of a benefit keep their year, and a new
      one is of this year. Only a recovery under 60 takes a start away.

    That guards against mistakes of the program and of the tables handed to
    it. It isn't meant to catch every table that somebody could invent. It
    doesn't work out what a new widow(er) should be paid, or say whether an
    amount that stayed should have changed. :func:`check_table` checks each
    table alone.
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
        "a reason that the tables don't bear out": _not_borne_out(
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
    _refuse(faults | _other_people(old, new, 1 + increase))
