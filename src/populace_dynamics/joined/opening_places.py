"""Who is paid on whose record in December 2024.

The starting file says what each person was paid as somebody's survivor or
dependent, and seldom on whose record. :func:`opening_places` sorts these
people into two groups. Where the payment rules of
:mod:`populace_dynamics.track_b.gross_benefits` give the file's amount back,
the person gets a row in ``places``: a role on that worker's record. Where
they don't, the file's dollars go on by themselves, as a row in
``file_amounts`` with the reason (:data:`FILE_DOLLARS_GO_ON`). Whoever the
rules would pay on a record and the file doesn't is in ``closed_rights``, so
that the first year's total stays the file's
(:data:`NOTHING_BEYOND_THE_FILE`).

The amounts are the benefits for November 2024, paid in December. A month is
12 x year + month - 1, as in :mod:`populace_dynamics.joined.run_calendar`,
and the tables are those of :mod:`populace_dynamics.joined.yearly_table`.

The file doesn't say when a wife or husband began. So each number of months
that they can have started early is tried, and the one is kept that comes
closest to the file. The search assumes that no reduction was ever taken back
for months lost to the earnings test.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable, Mapping, Sequence, Set
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from numbers import Real
from typing import NamedTuple

import pandas as pd

from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    cohort_year,
    december_percents,
    exact_number,
    first_full_month,
    month_index,
    month_reached,
    paid_year,
    person_number,
    person_text,
    plain_int,
    year_month,
)
from populace_dynamics.joined.yearly_table import (
    ROSTER,
    TABLES,
    check_rows,
    check_year,
    empty_rows,
)
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.track_b.gross_benefits import (
    FIRST_SUPPORTED_ELIGIBILITY_YEAR,
    Beneficiary,
    FamilyConfigurationUnsupported,
    FamilyKind,
    HouseholdRecord,
    OwnBenefit,
    OwnBenefitKind,
    RecordState,
    Role,
    SavingsClauseGuard,
    WorkerRecord,
    applicable_cola_percents,
    household_month_outcome,
    record_state,
)

__all__ = [
    "CARER_GOES_ON_IF_OLD_ENOUGH",
    "FILE_DOLLARS_GO_ON",
    "NOTHING_BEYOND_THE_FILE",
    "NO_EARLIER_MONTH_UNDER_THE_MAXIMUM",
    "OWN_BENEFIT_CAME_FIRST",
    "TOLERANCE",
    "Member",
    "OpeningPlaces",
    "amounts_on",
    "last_month_of",
    "opening_places",
    "record_state_in",
    "spouse_months",
]

#: Where no record gives the file's amount back, its dollars go on.
FILE_DOLLARS_GO_ON = "FILE_DOLLARS_GO_ON"
#: Whoever the rules would pay and the file doesn't stays unpaid on that
#: record as long as the worker lives.
NOTHING_BEYOND_THE_FILE = "NOTHING_BEYOND_THE_FILE"
#: A spouse's own benefit began in or before the first month of the one on
#: the worker's record. The file doesn't say, and the order changes the amount.
OWN_BENEFIT_CAME_FIRST = "OWN_BENEFIT_CAME_FIRST"
#: A carer whose child reaches 16 goes on being paid if old enough for a
#: benefit without a child in care.
CARER_GOES_ON_IF_OLD_ENOUGH = "CARER_GOES_ON_IF_OLD_ENOUGH"
#: No month before this one has left a family total that 42 U.S.C. 403(a)(5)
#: protects.
NO_EARLIER_MONTH_UNDER_THE_MAXIMUM = "NO_EARLIER_MONTH_UNDER_THE_MAXIMUM"
#: A place may differ from the file by ``OpeningPlaces.tolerance``. The row of
#: ``counts`` with this name has everybody with a place.
TOLERANCE = "TOLERANCE"

_FILE_MONTH = month_index(2024, 11)
# Ages in months. A child is paid until 18, and one in care counts until 16,
# 42 U.S.C. 402(d)(1) and (s)(1). A widow or widower can be paid from 60 on,
# 402(e)(1), and a spouse from 62 on, 402(b)(1).
_AT_16, _AT_18, _AT_60, _AT_62 = (12 * age for age in (16, 18, 60, 62))
#: How long a divorced spouse has to have been married, 416(d).
_TEN_YEARS = 120
_ROLES = {
    "adult": Role.SPOUSE,
    "carer": Role.SPOUSE_CHILD_IN_CARE,
    "child": Role.CHILD,
}
_WORDS = (*_ROLES, "adult_child")
_KINDS = ("survivors", "dependents")
_RELATIONS = ("spouse", "former_spouse", "child")
_GROUPS = ("core", "marriage", "parents", "disability", "claims")
_READ = (
    "person_id",
    "family_role",
    "care_child_person_id",
    "spouse_person_id",
    "monthly_retirement",
    "monthly_disability",
    "monthly_survivors",
    "monthly_dependents",
)


@dataclass(frozen=True)
class OpeningPlaces:
    """The places, the amounts without one, the closed rights, and counts.

    ``counts`` has a line for each kind of place, file amount and closed
    right, and for each rule by its name. ``people`` is the number of rows, so
    somebody with two amounts or rights counts twice, and ``weight`` is the
    sum of their weights. ``weighted_dollars`` is the sum of weight times the
    file's dollars a month, and missing for closed rights. ``tolerance`` is
    the one asked for, in dollars a month.
    """

    places: pd.DataFrame
    file_amounts: pd.DataFrame
    closed_rights: pd.DataFrame
    counts: pd.DataFrame
    tolerance: Fraction


class Member(NamedTuple):
    """Somebody on a worker's record. ``cohort`` is that of ``cohort_year``."""

    person_id: int
    role: Role
    cohort: int
    reduction_months: int = 0


# One record


def record_state_in(
    row: Mapping[str, object],
    month: int,
    *,
    birth_date: date,
    law: SSAParameters,
    increases: Mapping[int, object],
) -> RecordState:
    """What a row of ``records`` stands for in a month.

    The row has no birth date, so ``birth_date`` is the worker's. A record of
    before 1983 raises the payment rules' own refusal.
    """
    kind = FamilyKind(row["kind"])
    if kind is FamilyKind.SURVIVOR:
        raise JoinedRunError(
            "RECORD_OF_THE_DEAD", "only a living worker's record is read"
        )
    now = year_month(month)
    first = plain_int(row["eligibility_year"], "eligibility year")
    # Checked here, because the rules take any number for a percent.
    since = max(first, FIRST_SUPPORTED_ELIGIBILITY_YEAR)
    last = now.year if now.month == 12 else now.year - 1
    percents = (
        december_percents(increases, since, last) if since <= last else {}
    )
    aime, disabled = row["aime"], row["first_disability_month"]
    record = WorkerRecord(
        kind=kind,
        eligibility_year=first,
        eligibility_pia=Fraction(
            plain_int(row["eligibility_dimes"], "dimes"), 10
        ),
        cola_percents=applicable_cola_percents(first, now, percents),
        aime=None if pd.isna(aime) else plain_int(aime, "average pay"),
        first_dib_entitlement=(
            None if pd.isna(disabled) else year_month(disabled)
        ),
        worker_reduction_months=plain_int(
            row["reduction_months"], "reduction months"
        ),
        worker_delayed_credit_months=plain_int(
            row["credit_months"], "credit months"
        ),
        worker_birth_year=cohort_year(birth_date),
    )
    return record_state(record, law)


def _own_benefit(state: RecordState) -> OwnBenefit:
    """What the worker of this record gets on it."""
    if state.worker is not None:
        return state.worker
    return OwnBenefit(
        OwnBenefitKind.DISABILITY,
        state.pia,
        birth_year=state.worker_birth_year,
    )


def amounts_on(
    worker_id: int,
    members: Iterable[Member],
    states: Mapping[int, RecordState],
    *,
    month: int,
    law: SSAParameters,
) -> dict[int, Fraction] | str:
    """What each member of a record gets for the month, in dimes.

    ``members`` are all who are paid on it, because the family maximum ties
    them together. ``states`` has the records of the worker and of each
    member with an own one. If the payment rules refuse the family, the
    result is the text of their reason.
    """
    members = list(members)
    own = {
        m.person_id: _own_benefit(states[m.person_id])
        for m in members
        if m.person_id in states
    }
    on_it = tuple(
        Beneficiary(
            beneficiary_id=person_text(m.person_id),
            role=m.role,
            reduction_months=m.reduction_months,
            own_benefit=own.get(m.person_id),
            # The rule OWN_BENEFIT_CAME_FIRST.
            own_benefit_first=True if m.person_id in own else None,
            birth_year=m.cohort,
        )
        for m in members
    )
    worker = person_text(worker_id)
    records = {
        person_text(person): HouseholdRecord(
            person_text(person), states[person]
        )
        for person in own
    }
    records[worker] = HouseholdRecord(worker, states[worker_id], on_it)
    now = year_month(month)
    outcome = household_month_outcome(
        records,
        payment_month=now,
        params=law,
        # The rule NO_EARLIER_MONTH_UNDER_THE_MAXIMUM.
        guards={
            record: SavingsClauseGuard(now, earlier_months_unknown=False)
            for record in records
        },
    )
    if outcome.unsupported is not None:
        return outcome.unsupported.reason.value
    return {
        person_number(paid.beneficiary_id): paid.auxiliary_payable
        for paid in outcome.benefits.records[worker].beneficiaries
    }


def _full_age(birth_date: date, law: SSAParameters) -> int:
    """The month of full retirement age."""
    months = plain_int(law.fra_months(cohort_year(birth_date)), "full age")
    return month_reached(birth_date, months)


def spouse_months(
    birth_date: date,
    worker_first_month: int,
    *,
    law: SSAParameters,
    through: int = _FILE_MONTH,
) -> range:
    """The months of reduction that a spouse paid for ``through`` can have.

    The benefit starts at the earliest when the spouse is 62 throughout a
    month and the worker is paid, and at the latest in ``through``. There are
    none to try if the spouse can't be paid by then.
    """
    full = _full_age(birth_date, law)
    earliest = max(first_full_month(birth_date, _AT_62), worker_first_month)
    if earliest > through:
        return range(0)
    return range(max(0, full - through), max(0, full - earliest) + 1)


def last_month_of(
    role: str, person: date, child: date | None, survivors: bool
) -> int | None:
    """The last month of a file amount that ends by itself, or None.

    ``person`` and ``child`` are the birth dates of whoever is paid and of
    the child in care. A carer goes on without the child if old enough in the
    month in which it reaches 16, the first one without a child in care.
    """
    if role == "child":
        return month_reached(person, _AT_18) - 1
    if role != "carer":
        return None
    ends = month_reached(child, _AT_16)
    old_enough = (
        month_reached(person, _AT_60)
        if survivors
        else first_full_month(person, _AT_62)
    )
    return None if old_enough <= ends else ends - 1


# The people


class _Paid(NamedTuple):
    """Somebody whom the file pays on another's record, for one kind."""

    person_id: int
    kind: str
    role: str
    dollars: Fraction
    care: int | None


@dataclass(frozen=True)
class _File:
    """The four tables, checked, by person."""

    people: Mapping[int, object]
    born: Mapping[int, date]
    paid: Sequence[_Paid]
    records: Mapping[int, Mapping[str, object]]
    marriages: Sequence[object]
    #: Whose own benefit has no record.
    own_unknown: Set[int]


def _refuse(faults: Mapping[str, Collection[object]]) -> None:
    """Stop at a fault, with all faults and their numbers of people."""
    found = [
        f"{code}: {len(who)} people"
        for code, who in faults.items()
        if len(who)
    ]
    if found:
        raise JoinedRunError(found[0].split(":")[0], "; ".join(found))


def _is_amount(cell: object) -> bool:
    """Whether it's a number from 0 on; a missing one isn't."""
    return isinstance(cell, Real) and bool(0 <= cell < math.inf)


def _known(cell: object) -> int | None:
    return None if pd.isna(cell) else plain_int(cell, "id")


def _checked_tolerance(tolerance: object) -> Fraction:
    try:
        checked = exact_number(tolerance, "tolerance")
    except JoinedRunError as error:
        raise JoinedRunError("BAD_TOLERANCE", error.detail) from None
    if checked < 0:
        raise JoinedRunError("BAD_TOLERANCE", "the tolerance is below 0")
    return checked


def _read(
    first_table: pd.DataFrame,
    roster: pd.DataFrame,
    marriages: pd.DataFrame,
    records: pd.DataFrame,
    through: int,
) -> _File:
    """The tables by person, in the order of the ids, or a refusal."""
    lacking = [name for name in _READ if name not in first_table.columns]
    if lacking:
        raise JoinedRunError(
            "WRONG_COLUMNS", f"the first table lacks {', '.join(lacking)}"
        )
    wanted = {name for group in _GROUPS for name in ROSTER[group]}
    # check_year names the columns that aren't there.
    roster = roster[[name for name in roster.columns if name in wanted]]
    check_year(roster, paid_year(through), groups=_GROUPS)
    check_rows("marriages", marriages)
    check_rows("records", records)

    first = first_table[list(_READ)].sort_values("person_id")
    rows = list(first.itertuples(index=False))
    people = {
        row.person_id: row
        for row in roster.sort_values("person_id").itertuples(index=False)
    }
    ids = [row.person_id for row in rows]
    _refuse({"REPEATED_PERSON": first.index[first["person_id"].duplicated()]})
    _refuse({"OTHER_PEOPLE": set(ids) ^ people.keys()})
    born = {
        i: date(p.birth_year, p.birth_month, p.birth_day)
        for i, p in people.items()
    }
    couples = {
        (m.person_id, m.spouse_person_id)
        for m in marriages.itertuples(index=False)
        if pd.isna(m.end_month)
    }
    spouses = {i: _known(p.spouse_person_id) for i, p in people.items()}
    _refuse(
        {
            "RECORD_WITHOUT_A_ROW": set(records["worker_id"]) - people.keys(),
            "RECORD_NOT_BEGUN": records.index[
                records["first_month"] > through
            ],
            "LINK_DISAGREES": [
                row
                for row in rows
                if _known(row.spouse_person_id) != spouses[row.person_id]
            ],
            # Without it, a right between the two would stay open unseen.
            "MARRIAGE_MISSING": [
                pair
                for pair in spouses.items()
                if pair[1] is not None and pair not in couples
            ],
        }
    )

    amounts = [
        (row, kind, getattr(row, f"monthly_{kind}"))
        for row in rows
        for kind in _KINDS
    ]
    own = [
        (row.person_id, dollars)
        for row in rows
        for dollars in (row.monthly_retirement, row.monthly_disability)
    ]
    each_amount = [(row.person_id, dollars) for row, _, dollars in amounts]
    _refuse(
        {
            "AMOUNT_MISSING": {
                person
                for person, dollars in each_amount + own
                if not _is_amount(dollars)
            }
        }
    )
    amounts = [each for each in amounts if each[2] > 0]
    _refuse(
        {
            "ROLE_MISSING": {
                row.person_id
                for row, *_ in amounts
                if pd.isna(row.family_role) or row.family_role not in _WORDS
            }
        }
    )
    _refuse(
        {
            "CARE_CHILD_MISSING": {
                row.person_id
                for row, *_ in amounts
                if row.family_role == "carer"
                and _known(row.care_child_person_id) not in people
            }
        }
    )
    _refuse(
        {
            # Its benefit would have ended before the file's month.
            "CARE_CHILD_TOO_OLD": {
                row.person_id
                for row, *_ in amounts
                if row.family_role == "carer"
                and month_reached(born[row.care_child_person_id], _AT_16)
                <= through
            }
        }
    )
    paid = []
    for row, kind, dollars in amounts:
        person, role = row.person_id, row.family_role
        if role == "child" and month_reached(born[person], _AT_18) <= through:
            role = "adult_child"
        care = _known(row.care_child_person_id) if role == "carer" else None
        paid.append(
            _Paid(person, kind, role, exact_number(dollars, "dollars"), care)
        )
    return _File(
        people=people,
        born=born,
        paid=paid,
        records={
            row["worker_id"]: row
            for row in records.sort_values("worker_id").to_dict("records")
        },
        marriages=list(marriages.itertuples(index=False)),
        own_unknown={person for person, dollars in own if dollars > 0}
        - set(records["worker_id"]),
    )


# Places


def _states(
    file: _File, month: int, law: SSAParameters, increases: Mapping
) -> tuple[dict[int, RecordState], dict[int, str]]:
    """Each worker's record in the month, or why the rules refuse it."""
    states, reasons = {}, {}
    for worker, row in file.records.items():
        try:
            states[worker] = record_state_in(
                row,
                month,
                birth_date=file.born[worker],
                law=law,
                increases=increases,
            )
        except FamilyConfigurationUnsupported as error:
            reasons[worker] = error.reason.value
    return states, reasons


def _worker_of(paid: _Paid, file: _File) -> tuple[int | None, str]:
    """The only worker on whose record this can be, or why there is none."""
    if paid.kind == "survivors":  # Nobody knows the late worker.
        return None, "record_unknown"
    if paid.role == "adult_child":
        return None, "role_not_built"
    person = file.people[paid.person_id]
    possible = (
        (person.parent_person_id, person.second_parent_person_id)
        if paid.role == "child"
        else (person.spouse_person_id,)
    )
    workers = {_known(p) for p in possible} & file.records.keys()
    if len(workers) > 1:
        return None, "two_possible_records"
    return (workers.pop(), "") if workers else (None, "record_unknown")


def _closest(
    worker: int,
    family: Sequence[_Paid],
    file: _File,
    states: Mapping[int, RecordState],
    *,
    month: int,
    law: SSAParameters,
) -> tuple[Fraction, int] | str | None:
    """The smallest largest gap to the file, and the spouse's months for it.

    A text is the reason of the rules if they refuse whatever is tried. None
    means that there's nothing to try. Of two equal gaps the one with fewer
    months counts.
    """
    tries = range(1)
    for paid in family:
        if paid.role == "adult":  # A worker has one linked spouse at most.
            tries = spouse_months(
                file.born[paid.person_id],
                plain_int(file.records[worker]["first_month"], "first month"),
                law=law,
                through=month,
            )
    best = refusal = None
    for months in tries:
        members = [
            Member(
                paid.person_id,
                _ROLES[paid.role],
                cohort_year(file.born[paid.person_id]),
                months if paid.role == "adult" else 0,
            )
            for paid in family
        ]
        got = amounts_on(worker, members, states, month=month, law=law)
        if isinstance(got, str):
            refusal = refusal or got
            continue
        gap = max(abs(got[paid.person_id] - paid.dollars) for paid in family)
        if best is None or gap < best[0]:
            best = gap, months
    return best or refusal


def _place(
    paid: _Paid,
    worker: int,
    months: int,
    file: _File,
    law: SSAParameters,
) -> dict[str, object]:
    """A row of ``places``.

    A spouse's first month is never before the worker's, 42 U.S.C. 402(b)(1)
    and (c)(1), also if full retirement age came earlier.
    """
    spouse = paid.role == "adult"
    first = max(
        _full_age(file.born[paid.person_id], law) - months,
        plain_int(file.records[worker]["first_month"], "first month"),
    )
    return {
        "worker_id": worker,
        "person_id": paid.person_id,
        "role": _ROLES[paid.role].value,
        "reduction_months": months if spouse else 0,
        "first_month": first if spouse else pd.NA,
        "care_child_person_id": pd.NA if paid.care is None else paid.care,
        "own_benefit_first": (
            True if paid.person_id in file.records else pd.NA
        ),
    }


def _dollars_go_on(
    paid: _Paid, worker: int | None, reason: str, file: _File
) -> dict[str, object]:
    """A row of ``file_amounts``: the rule :data:`FILE_DOLLARS_GO_ON`."""
    last = last_month_of(
        paid.role,
        file.born[paid.person_id],
        None if paid.care is None else file.born[paid.care],
        paid.kind == "survivors",
    )
    return {
        "person_id": paid.person_id,
        "kind": paid.kind,
        "role": paid.role,
        "dollars": float(paid.dollars),
        "worker_id": pd.NA if worker is None else worker,
        "care_child_person_id": pd.NA if paid.care is None else paid.care,
        "last_month": pd.NA if last is None else last,
        "reason": reason,
    }


# Closed rights


def _rights_beyond_the_file(
    file: _File, there: Collection[tuple[int, int]], december: int
) -> list[dict[str, object]]:
    """Whom the family rules would pay in December and the file doesn't.

    ``there`` has the pairs of a worker and somebody with a place or a file
    amount on that record. This is the rule :data:`NOTHING_BEYOND_THE_FILE`.
    A right counts also if the own benefit is larger, so that it pays nothing.
    """

    def younger(person: int, months: int) -> bool:
        return month_reached(file.born[person], months) > december

    people, found = file.people, {}
    both_parents = set()
    for i, person in people.items():
        parents = {
            _known(person.parent_person_id),
            _known(person.second_parent_person_id),
        } - {None}
        if len(parents) == 2 and younger(i, _AT_16):
            both_parents.add(frozenset(parents))
        if person.marital_status == "never_married" and younger(i, _AT_18):
            found |= {(parent, i): "child" for parent in parents}

    married = {m.person_id for m in file.marriages if pd.isna(m.end_month)}
    for link in file.marriages:
        i, worker = link.person_id, link.spouse_person_id
        person = people.get(i)
        if person is None or person.di_entitled:
            continue
        if pd.isna(link.end_month):
            if person.claimed or frozenset((i, worker)) in both_parents:
                found[worker, i] = "spouse"
        elif (
            link.ended == "divorce"
            and link.end_month - link.start_month >= _TEN_YEARS
            and i not in married
            and person.marital_status != "married"
            and person.claimed
        ):
            found[worker, i] = "former_spouse"
    return [
        {"worker_id": worker, "person_id": person, "relation": relation}
        for (worker, person), relation in sorted(found.items())
        if worker in file.records and (worker, person) not in there
    ]


# The result


def _table(name: str, rows: list[dict[str, object]]) -> pd.DataFrame:
    """The rows as the table ``name`` of the joined run, checked."""
    table = empty_rows(name)
    if rows:
        kinds = {
            column: "object" if kind.startswith("text") else kind
            for column, kind in TABLES[name].items()
        }
        table = pd.DataFrame(rows, columns=list(kinds)).astype(kinds)
    check_rows(name, table)
    return table


def _counts(
    file: _File,
    placed: Sequence[tuple[_Paid, dict]],
    alone: Sequence[tuple[_Paid, dict]],
    closed: Sequence[dict],
) -> pd.DataFrame:
    """The people of each group and rule, added up exactly."""
    groups: dict[str, list[tuple[int, Fraction | None]]] = {
        f"place: {role.value}": [] for role in _ROLES.values()
    }
    for paid, row in placed:
        groups[f"place: {row['role']}"].append((paid.person_id, paid.dollars))
    for paid, row in sorted(
        alone,
        key=lambda each: [each[1][n] for n in ("kind", "role", "reason")],
    ):
        what = f"file amount: {paid.kind}, {paid.role}, {row['reason']}"
        groups.setdefault(what, []).append((paid.person_id, paid.dollars))
    for relation in _RELATIONS:
        groups[f"closed right: {relation}"] = [
            (row["person_id"], None)
            for row in closed
            if row["relation"] == relation
        ]
    in_places = [(paid.person_id, paid.dollars) for paid, _ in placed]
    groups |= {
        FILE_DOLLARS_GO_ON: [(p.person_id, p.dollars) for p, _ in alone],
        NOTHING_BEYOND_THE_FILE: [(row["person_id"], None) for row in closed],
        OWN_BENEFIT_CAME_FIRST: [
            (paid.person_id, paid.dollars)
            for paid, row in placed
            if row["own_benefit_first"] is True
        ],
        CARER_GOES_ON_IF_OLD_ENOUGH: [
            (paid.person_id, paid.dollars)
            for paid, row in alone
            if paid.role == "carer" and pd.isna(row["last_month"])
        ],
        NO_EARLIER_MONTH_UNDER_THE_MAXIMUM: in_places,
        TOLERANCE: in_places,
    }
    rows = []
    for what, who in groups.items():
        weights = [exact_number(file.people[i].weight) for i, _ in who]
        without = what == NOTHING_BEYOND_THE_FILE or what.startswith("closed")
        dollars = (
            math.nan
            if without
            else sum(w * d for w, (_, d) in zip(weights, who, strict=True))
        )
        rows.append(
            {
                "what": what,
                "people": len(who),
                "weight": float(sum(weights)),
                "weighted_dollars": float(dollars),
            }
        )
    return pd.DataFrame(rows).astype(
        {
            "what": "object",
            "people": "int64",
            "weight": "float64",
            "weighted_dollars": "float64",
        }
    )


def opening_places(
    first_table: pd.DataFrame,
    roster: pd.DataFrame,
    marriages: pd.DataFrame,
    records: pd.DataFrame,
    *,
    law: SSAParameters,
    increases: Mapping[int, object],
    tolerance: object,
    through: int = _FILE_MONTH,
) -> OpeningPlaces:
    """Sort everybody who is paid on somebody else's record.

    ``first_table`` is the first table of the projection from 2024, whose
    columns are read by name. ``roster`` has the same people in the run's own
    table, ``marriages`` both sides of their marriages, and ``records`` the
    workers who are paid. ``through`` is the November whose benefit the file
    pays. All members of a record get a place if no amount is more than
    ``tolerance`` dollars a month from the file's; otherwise none does,
    because one wrong member spoils the shares of all. If a member has an own
    benefit without a record, nobody gets one either, reason
    ``OWN_RECORD_MISSING``: the own full benefit decides what the rules pay.
    """
    tolerance = _checked_tolerance(tolerance)
    through = plain_int(through, "through")
    file = _read(first_table, roster, marriages, records, through)
    states, refused = _states(file, through, law, increases)

    placed, alone = [], []
    families: dict[int, list[_Paid]] = {}
    for paid in file.paid:
        worker, reason = _worker_of(paid, file)
        if worker is None:
            alone.append((paid, _dollars_go_on(paid, None, reason, file)))
        else:
            families.setdefault(worker, []).append(paid)
    for worker, family in families.items():
        ids = (worker, *(paid.person_id for paid in family))
        found = next((refused[i] for i in ids if i in refused), None)
        if found is None and not file.own_unknown.isdisjoint(ids):
            found = "OWN_RECORD_MISSING"
        if found is None:
            found = _closest(
                worker, family, file, states, month=through, law=law
            )
        if isinstance(found, tuple) and found[0] <= tolerance:
            placed += [
                (paid, _place(paid, worker, found[1], file, law))
                for paid in family
            ]
            continue
        reason = found if isinstance(found, str) else "amount_does_not_fit"
        alone += [
            (paid, _dollars_go_on(paid, worker, reason, file))
            for paid in family
        ]

    placed.sort(key=lambda each: (each[1]["worker_id"], each[0].person_id))
    alone.sort(key=lambda each: (each[0].person_id, each[0].kind))
    there = {
        (row["worker_id"], row["person_id"])
        for _, row in (*placed, *alone)
        if not pd.isna(row["worker_id"])
    }
    closed = _rights_beyond_the_file(file, there, through + 1)
    return OpeningPlaces(
        places=_table("places", [row for _, row in placed]),
        file_amounts=_table("file_amounts", [row for _, row in alone]),
        closed_rights=_table("closed_rights", closed),
        counts=_counts(file, placed, alone, closed),
        tolerance=tolerance,
    )
