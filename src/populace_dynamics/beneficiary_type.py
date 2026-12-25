"""Give everybody in a household one beneficiary type for a month.

``track_b/gross_benefits.py`` says what each person is paid in a month. This
module says what type of beneficiary that makes them, or gives a counted
reason why it can't say, and a code for the benefit-type rows of SSA's MINT8
tables (``docs/design/mortality_groups_financing.md``, section 3.1).

A benefit on somebody else's record decides the type whenever it pays
anything, even beside a larger benefit of one's own. MINT8's guide, quoted at
``BENEFIT_TYPE_DIMENSION`` in ``estimates/group_breakdown.py``, counts people
with "a lower worker benefit" in its widow(er) and spousal rows. Disabled surviving
divorced spouses stand with widow(er)s, because 42 U.S.C. 402(e)(1) pays "the
widow and every surviving divorced wife" under one rule. Mothers and fathers
do too. That is a reading of 402(g)(1), which pays "the surviving spouse and
every surviving divorced parent". Children and parents have no MINT8 row.

Types follow gross benefits. Somebody whose whole benefit the earnings test
withholds is typed as if paid. An excess below $1 sets the type, although 42
U.S.C. 415(g) rounds it away. MINT8 types people for a year, this module for
one month. Its tables start at age 60, and the caller filters.

A birth year gives no birthday. So a disability benefit stands until everybody
born in that year is past full retirement age, which for some is up to 11
months too long.

A result names no worker, holds no kind for a benefit that stands only on a
row, and holds no records if the household was refused. So these can't be
checked against ``records``: worker IDs, such a benefit's kind, birth years,
and a refused household's records and month. A refusal may name one person or
record; that isn't compared either.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, fields
from fractions import Fraction
from numbers import Rational, Real
from types import MappingProxyType

import numpy as np
import pandas as pd

from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.track_b import gross_benefits as g

__all__ = [
    "MINT8_CODES",
    "BeneficiaryTypeError",
    "PersonType",
    "count_types",
    "household_types",
    "payment_type",
    "type_table",
]

#: Each type's code in MINT8's benefit-type rows. A role that isn't here is
#: refused when it's paid.
MINT8_CODES: Mapping[str, str] = MappingProxyType(
    {
        "retired_worker": "retired_worker_only",
        "disabled_worker": "disabled_worker_only",
        "spouse": "spousal",
        "spouse_child_in_care": "spousal",
        "divorced_spouse": "spousal",
        "widow": "widower",
        "surviving_divorced_spouse": "widower",
        "disabled_widow": "widower",
        "disabled_surviving_divorced_spouse": "widower",
        "mother_father": "widower",
        "child": "unclassified:child",
        "parent": "unclassified:parent",
    }
)
_WORKER_TYPES = {
    g.OwnBenefitKind.OLD_AGE: "retired_worker",
    g.OwnBenefitKind.DISABILITY: "disabled_worker",
}
_RECORD_KINDS = {
    g.FamilyKind.RETIREMENT: g.OwnBenefitKind.OLD_AGE,
    g.FamilyKind.DISABILITY: g.OwnBenefitKind.DISABILITY,
}
_NOTHING = Fraction(0)
_DEDUCTIONS = "deductions_applied"
_LATE = "disability_past_full_retirement_age"
_NO_TYPE = "role_without_type"


class BeneficiaryTypeError(ValueError):
    """Stop a call whose inputs don't belong together. Never names an ID."""


@dataclass(frozen=True, slots=True)
class PersonType:
    """Hold one person's type for the month, or the reason for none.

    ``status`` is ``typed``, ``unpaid`` or ``refused``. Amounts are exact
    dollars a month, and missing for a refused person. ``own_record_here``
    says whether the household holds a record on which the person is entitled
    as the worker.
    """

    person_id: str
    status: str
    beneficiary_type: str | None
    mint8_code: str | None
    reason: str | None
    own_amount: Fraction | None
    auxiliary_amount: Fraction | None
    own_record_here: bool


def _amount(value: object) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, Rational):
        raise BeneficiaryTypeError("an amount must be an exact number")
    if value < 0:
        raise BeneficiaryTypeError("an amount can't be negative")
    return Fraction(value)


def payment_type(
    own_kind: g.OwnBenefitKind | None,
    own_amount: Fraction,
    role: g.Role | None,
    auxiliary_amount: Fraction,
) -> str | None:
    """Return the type that two monthly amounts make, or ``None``.

    ``auxiliary_amount`` is what somebody else's record pays, net of the
    person's own benefit.
    """
    if own_kind is not None and type(own_kind) is not g.OwnBenefitKind:
        raise BeneficiaryTypeError("own_kind must be an OwnBenefitKind")
    if role is not None and type(role) is not g.Role:
        raise BeneficiaryTypeError("role must be a Role")
    own, auxiliary = _amount(own_amount), _amount(auxiliary_amount)
    if auxiliary > 0:
        if role is None:
            raise BeneficiaryTypeError("an auxiliary amount needs a role")
        return role.value
    if own > 0:
        if own_kind is None:
            raise BeneficiaryTypeError("an own amount needs a kind")
        return _WORKER_TYPES[own_kind]
    return None


def _read_records(records: object) -> dict[str, g.HouseholdRecord]:
    if not isinstance(records, Mapping) or not records:
        raise BeneficiaryTypeError("records must be a nonempty mapping")
    held = dict(records)
    if any(type(r) is not g.HouseholdRecord for r in held.values()):
        raise BeneficiaryTypeError("each record must be a HouseholdRecord")
    if len({record.worker_id for record in held.values()}) != len(held):
        raise BeneficiaryTypeError("a worker has two records")
    return held


def _check_same(
    records: Mapping[str, g.HouseholdRecord],
    benefits: g.HouseholdBenefits,
    payment_month: g.YearMonth,
) -> None:
    """Require the records that the result was computed from."""
    if benefits.payment_month != payment_month:
        raise BeneficiaryTypeError("the result is for another month")
    if set(records) != set(benefits.records):
        raise BeneficiaryTypeError("the result holds other records")
    for record_id, family in benefits.records.items():
        record = records[record_id]
        for name in ("kind", "pia", "family_maximum"):
            if getattr(record.state, name) != getattr(family, name):
                raise BeneficiaryTypeError(
                    f"a record's {name} differs from the result"
                )
        declared = sorted(
            (member.beneficiary_id, member.role.value)
            for member in record.beneficiaries
        )
        paid = sorted(
            (row.beneficiary_id, row.role.value)
            for row in family.beneficiaries
        )
        if declared != paid:
            raise BeneficiaryTypeError(
                "a record's people or roles differ from the result"
            )


def _birth_years(records: Mapping[str, g.HouseholdRecord]) -> dict[str, int]:
    """Collect each person's SSA cohort year from whichever record has it."""
    years: dict[str, int] = {}

    def remember(person: str, year: int | None) -> None:
        if year is not None and years.setdefault(person, year) != year:
            raise BeneficiaryTypeError("a person has two birth years")

    for record in records.values():
        remember(record.worker_id, record.state.worker_birth_year)
        for member in record.beneficiaries:
            remember(member.beneficiary_id, member.birth_year)
            if member.own_benefit is not None:
                remember(member.beneficiary_id, member.own_benefit.birth_year)
    return years


def _past_full_retirement_age(
    birth_year: int | None, month: g.YearMonth, params: SSAParameters
) -> bool:
    """Say whether everybody of this cohort has reached full retirement age.

    A disability benefit ends with the month before "the month in which he
    attains retirement age" (42 U.S.C. 423(a)(1)). Birth year Y runs from 2
    January Y to 1 January Y+1, and an age is attained on the day before the
    birthday. So the youngest count from December of year Y, which is month
    ``12 * Y + 11``. Without a birth year nothing says that it ended.
    """
    if birth_year is None:
        return False
    try:
        age = params.fra_months(birth_year)
    except KeyError:
        raise BeneficiaryTypeError(
            "the parameters give no full retirement age for a birth year"
        ) from None
    return 12 * month.year + month.month - 1 >= 12 * birth_year + age + 11


def _refused(person: str, reason: str, here: bool) -> PersonType:
    return PersonType(
        person_id=person,
        status="refused",
        beneficiary_type=None,
        mint8_code=f"unclassified:{reason}",
        reason=reason,
        own_amount=None,
        auxiliary_amount=None,
        own_record_here=here,
    )


def _typed(
    person: str,
    kind: g.OwnBenefitKind | None,
    own: Fraction,
    role: g.Role | None,
    auxiliary: Fraction,
    here: bool,
) -> PersonType:
    found = payment_type(kind, own, role, auxiliary)
    if found is not None and found not in MINT8_CODES:
        return _refused(person, _NO_TYPE, here)
    return PersonType(
        person_id=person,
        status="unpaid" if found is None else "typed",
        beneficiary_type=found,
        mint8_code=None if found is None else MINT8_CODES[found],
        reason="nothing_paid" if found is None else None,
        own_amount=own,
        auxiliary_amount=auxiliary,
        own_record_here=here,
    )


def household_types(
    records: Mapping[str, g.HouseholdRecord],
    outcome: g.FamilyOutcome,
    *,
    payment_month: g.YearMonth,
    params: SSAParameters,
) -> tuple[PersonType, ...]:
    """Type every beneficiary and every living worker who is entitled.

    A worker who hasn't claimed is no beneficiary, so he's listed only if
    another record names him.

    ``records`` must be the mapping that went into
    :func:`~populace_dynamics.track_b.gross_benefits.household_benefits` or
    ``household_month_outcome``, and ``outcome`` what came out, wrapped by
    ``evaluate_family`` for the first. The result is sorted by ID. In order,
    these refuse people instead of typing them:

    * a refusal of the payment rules, for the whole household;
    * any deduction, for the whole household, because the result doesn't show
      a living worker's own deduction;
    * a disability benefit past full retirement age. The payment rules then
      want a retirement record, with another family maximum, so everybody on
      the record is refused. If the benefit stands only on a row, that person
      alone is, and only if it would decide their type;
    * a paid role without a type.
    """
    if type(outcome) is not g.FamilyOutcome:
        raise BeneficiaryTypeError("outcome must be a FamilyOutcome")
    g.count_family_outcomes((outcome,))
    if type(payment_month) is not g.YearMonth:
        raise BeneficiaryTypeError("payment_month must be a YearMonth")
    if not isinstance(params, SSAParameters):
        raise BeneficiaryTypeError("params must be SSAParameters")
    records = _read_records(records)
    own_record = {
        record.worker_id: record_id
        for record_id, record in records.items()
        if record.state.kind is not g.FamilyKind.SURVIVOR
        and g.RecordCondition.WORKER_NOT_ENTITLED
        not in record.state.conditions
    }
    people = sorted(
        set(own_record).union(
            member.beneficiary_id
            for record in records.values()
            for member in record.beneficiaries
        )
    )

    def everyone(reason: str) -> tuple[PersonType, ...]:
        return tuple(_refused(p, reason, p in own_record) for p in people)

    if outcome.unsupported is not None:
        return everyone(outcome.unsupported.reason.value)
    benefits = outcome.benefits
    if type(benefits) is not g.HouseholdBenefits:
        raise BeneficiaryTypeError("the outcome must hold a household")
    _check_same(records, benefits, payment_month)
    families = dict(benefits.records)
    if any(
        row.deduction
        or row.reserved_work_deduction
        or row.deduction_reason is not None
        for family in families.values()
        for row in family.beneficiaries
    ):
        return everyone(_DEDUCTIONS)

    born = _birth_years(records)

    def late(person: str) -> bool:
        return _past_full_retirement_age(
            born.get(person), payment_month, params
        )

    refused: set[str] = set()
    rows, members = {}, {}
    for record_id, record in records.items():
        named = {m.beneficiary_id: m for m in record.beneficiaries}
        members.update(named)
        rows.update(
            (row.beneficiary_id, row)
            for row in families[record_id].beneficiaries
        )
        if record.state.kind is g.FamilyKind.DISABILITY and late(
            record.worker_id
        ):
            refused.update((record.worker_id, *named))

    typed = []
    for person in people:
        here = person in own_record
        row = rows.get(person)
        role = None if row is None else row.role
        auxiliary = _NOTHING if row is None else row.auxiliary_payable
        if here:
            family = families[own_record[person]]
            own, kind = family.worker_benefit, _RECORD_KINDS[family.kind]
        else:
            own, declared = row.own_benefit, members[person].own_benefit
            if own is not None and declared is None:
                raise BeneficiaryTypeError(
                    "the result pays an own benefit that no record declares"
                )
            kind = None if declared is None else declared.kind
            if (
                own
                and not auxiliary
                and kind is g.OwnBenefitKind.DISABILITY
                and late(person)
            ):
                refused.add(person)
        if person in refused:
            typed.append(_refused(person, _LATE, here))
        else:
            own = _NOTHING if own is None else own
            typed.append(_typed(person, kind, own, role, auxiliary, here))
    return tuple(typed)


def _weight(value: object) -> float:
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, Real):
        raise BeneficiaryTypeError("a weight must be a number")
    weight = float(value)
    if not math.isfinite(weight) or weight < 0:
        raise BeneficiaryTypeError("a weight must be finite and not negative")
    return weight


def type_table(
    people: Iterable[PersonType], weights: Mapping[str, Real]
) -> pd.DataFrame:
    """Return a row a person, in the order given, with their weight.

    ``weights`` must name exactly these people. Amounts become ``float64``,
    missing for a refused person.
    """
    people = tuple(people)
    if any(type(person) is not PersonType for person in people):
        raise BeneficiaryTypeError("people must be PersonType rows")
    ids = [person.person_id for person in people]
    if len(set(ids)) != len(ids):
        raise BeneficiaryTypeError("a person appears twice")
    if not isinstance(weights, Mapping) or set(weights) != set(ids):
        raise BeneficiaryTypeError("weights must name exactly the people")
    dtypes = {
        "own_amount": np.float64,
        "auxiliary_amount": np.float64,
        "own_record_here": bool,
    }
    columns = {}
    for item in fields(PersonType):
        values = [getattr(person, item.name) for person in people]
        dtype = dtypes.get(item.name, object)
        if dtype is np.float64:
            values = [math.nan if v is None else float(v) for v in values]
        columns[item.name] = pd.Series(values, dtype=dtype)
    columns["weight"] = pd.Series(
        [_weight(weights[person]) for person in ids], dtype=np.float64
    )
    return pd.DataFrame(columns)


def count_types(table: pd.DataFrame) -> pd.DataFrame:
    """Count people and weight by status, type and reason.

    People without a type keep a row, with the missing value as its key.
    """
    keys = ["status", "beneficiary_type", "reason"]
    # Without dropna=False pandas would leave out everybody without a type.
    return (
        table.groupby(keys, dropna=False)
        .agg(people=("person_id", "size"), weight=("weight", "sum"))
        .reset_index()
    )
