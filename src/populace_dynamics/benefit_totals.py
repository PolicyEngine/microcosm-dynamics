"""Count a December's beneficiaries and payments by benefit type.

:mod:`populace_dynamics.track_b.gross_benefits` prices a family's month.
:func:`december_people` names who is paid which of Social Security's types
of benefit, :func:`december_totals` adds them up, and
:func:`compare_with_published` sets the sums, and the people whom the model
could not price, beside a published table that the caller supplies.

Money is one month's payment in that December's dollars, before Medicare
premiums, and before the whole-dollar rounding of 42 U.S.C. 415(g). The
month is the December for which the benefit is due, with that December's
cost-of-living increase; it is paid in January. Money and people (sums of
weights) are exact fractions.

**Types.** An own benefit is a retired or a disabled worker's, by its kind.
Any other benefit has the type of the role in which it is paid, on the
record of a retired, a disabled or a dead worker. 42 U.S.C. 402(b)(1) and
(e)(1) give divorced spouses the wife's or the widow's benefit, and (e)(1)
lets disabled widows and disabled surviving divorced wives in under one
rule. A role that the types leave out is refused by name
(``role_without_type``).

**Weights.** Everybody counts with their own weight, which the caller gives.

**Two benefits.** 42 U.S.C. 402(k)(3)(A) pays the own benefit whole and
reduces the other one by it. Such a person counts once, under the own
benefit's type, with the other type and both amounts beside it. Whether a
published table does the same is for its own notes to say. SSA's table of
disabled workers says that its average "includes secondary benefit amounts
for some beneficiaries who are dually entitled" (Annual Statistical Report
on the Social Security Disability Insurance Program, 2007, Table 20). A
table without such a sentence gets no value for a row that would need it.

Nobody is dropped and nothing is scaled up: refused people stay in the
lines without amounts, and every compared row gives their share.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from types import MappingProxyType
from typing import NamedTuple

from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.track_b import gross_benefits as g

__all__ = [
    "BENEFIT_TYPES",
    "MEASURES",
    "NOT_KNOWN",
    "STATUSES",
    "TABLE_5A4",
    "BenefitTotalsError",
    "Cell",
    "Comparison",
    "ComparisonRow",
    "DisabilityPastRetirementAgeError",
    "FamilyDecember",
    "InvalidInputError",
    "PersonDecember",
    "PersonTwiceError",
    "PublishedRow",
    "PublishedTable",
    "PublishedTableError",
    "RefusedPerson",
    "TotalLine",
    "WithheldMissingError",
    "compare_with_published",
    "december_people",
    "december_totals",
]

RETIRED_WORKER = "retired_worker"
DISABLED_WORKER = "disabled_worker"
SPOUSE_OF_RETIRED_WORKER = "spouse_of_retired_worker"
SPOUSE_OF_DISABLED_WORKER = "spouse_of_disabled_worker"
CHILD_OF_RETIRED_WORKER = "child_of_retired_worker"
CHILD_OF_DISABLED_WORKER = "child_of_disabled_worker"
CHILD_OF_DECEASED_WORKER = "child_of_deceased_worker"
WIDOW_OR_WIDOWER = "widow_or_widower"
MOTHER_OR_FATHER = "mother_or_father"
PARENT = "parent"

BENEFIT_TYPES = (
    RETIRED_WORKER,
    DISABLED_WORKER,
    SPOUSE_OF_RETIRED_WORKER,
    SPOUSE_OF_DISABLED_WORKER,
    CHILD_OF_RETIRED_WORKER,
    CHILD_OF_DISABLED_WORKER,
    CHILD_OF_DECEASED_WORKER,
    WIDOW_OR_WIDOWER,
    MOTHER_OR_FATHER,
    PARENT,
)
#: A refused person's type when the roles give different ones, or none.
NOT_KNOWN = "not_known"

PAID = "paid"
PARTLY_WITHHELD = "partly_withheld"
NOTHING_PAID = "nothing_paid"
REFUSED = "refused"
STATUSES = (PAID, PARTLY_WITHHELD, NOTHING_PAID, REFUSED)

PEOPLE = "people"
MONTHLY_DOLLARS = "monthly_dollars"
AVERAGE = "average"
MEASURES = (PEOPLE, MONTHLY_DOLLARS, AVERAGE)

ROLE_WITHOUT_TYPE = "role_without_type"
PARTLY_WITHHELD_NOT_STATED = "partly_withheld_not_stated"
TWO_BENEFITS_NOT_STATED = "two_benefits_not_stated"
ONLY_REFUSALS = "only_refusals"
NO_PEOPLE = "no_people"

#: The types in the rows of Table 5.A4 of SSA's Annual Statistical
#: Supplement, by the law's names for the benefits. The table's own notes
#: have not been checked against these sets.
TABLE_5A4: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "Retired workers": frozenset({RETIRED_WORKER}),
        "Disabled workers": frozenset({DISABLED_WORKER}),
        "Wives and husbands": frozenset(
            {SPOUSE_OF_RETIRED_WORKER, SPOUSE_OF_DISABLED_WORKER}
        ),
        "Children": frozenset(
            {
                CHILD_OF_RETIRED_WORKER,
                CHILD_OF_DISABLED_WORKER,
                CHILD_OF_DECEASED_WORKER,
            }
        ),
        "Widowed mothers and fathers": frozenset({MOTHER_OR_FATHER}),
        "Widow(er)s": frozenset({WIDOW_OR_WIDOWER}),
        "Parents of deceased workers": frozenset({PARENT}),
    }
)

_WORKER_TYPES = (RETIRED_WORKER, DISABLED_WORKER)
_SPOUSE_OR_SURVIVOR = frozenset(BENEFIT_TYPES) - {
    RETIRED_WORKER,
    DISABLED_WORKER,
    CHILD_OF_RETIRED_WORKER,
    CHILD_OF_DISABLED_WORKER,
}
_UNITS = (1, 1_000, 1_000_000)

_OWN_TYPES = {
    g.OwnBenefitKind.OLD_AGE: RETIRED_WORKER,
    g.OwnBenefitKind.DISABILITY: DISABLED_WORKER,
}
_SPOUSE_TYPES = {
    g.FamilyKind.RETIREMENT: SPOUSE_OF_RETIRED_WORKER,
    g.FamilyKind.DISABILITY: SPOUSE_OF_DISABLED_WORKER,
}
_CHILD_TYPES = {
    g.FamilyKind.RETIREMENT: CHILD_OF_RETIRED_WORKER,
    g.FamilyKind.DISABILITY: CHILD_OF_DISABLED_WORKER,
    g.FamilyKind.SURVIVOR: CHILD_OF_DECEASED_WORKER,
}
_SURVIVOR_TYPES = {g.FamilyKind.SURVIVOR: WIDOW_OR_WIDOWER}
#: Role, then the record's kind. A role that isn't here has no type yet.
_ROLE_TYPES = {
    g.Role.SPOUSE: _SPOUSE_TYPES,
    g.Role.SPOUSE_CHILD_IN_CARE: _SPOUSE_TYPES,
    g.Role.DIVORCED_SPOUSE: _SPOUSE_TYPES,
    g.Role.CHILD: _CHILD_TYPES,
    g.Role.WIDOW: _SURVIVOR_TYPES,
    g.Role.DISABLED_WIDOW: _SURVIVOR_TYPES,
    g.Role.SURVIVING_DIVORCED_SPOUSE: _SURVIVOR_TYPES,
    g.Role.DISABLED_SURVIVING_DIVORCED_SPOUSE: _SURVIVOR_TYPES,
    g.Role.MOTHER_FATHER: {g.FamilyKind.SURVIVOR: MOTHER_OR_FATHER},
    g.Role.PARENT: {g.FamilyKind.SURVIVOR: PARENT},
}


# ----------------------------------------------------------------------
# Errors
# ----------------------------------------------------------------------
class BenefitTotalsError(ValueError):
    """The people, their payments or the table can't be counted."""


class InvalidInputError(BenefitTotalsError):
    """A wrong type, sign, unit or month, or an outcome of other records."""


class PersonTwiceError(BenefitTotalsError):
    """One person would count twice."""


class WithheldMissingError(BenefitTotalsError):
    """Nobody said what the earnings test withholds from an own benefit."""


class DisabilityPastRetirementAgeError(BenefitTotalsError):
    """A disability benefit after full retirement age (423(a)(1))."""


class PublishedTableError(BenefitTotalsError):
    """The table is for another year, or doesn't agree with itself."""


# ----------------------------------------------------------------------
# Checks
# ----------------------------------------------------------------------
def _number(value: object, label: str) -> Fraction:
    """An exact number of 0 or more. A float counts as it prints."""
    if type(value) not in (int, Fraction, Decimal, float):
        raise InvalidInputError(
            f"{label} must be a number, not {type(value).__name__}"
        )
    try:
        number = Fraction(repr(value) if type(value) is float else value)
    except (ValueError, OverflowError) as error:
        raise InvalidInputError(f"{label} must be finite") from error
    if number < 0:
        raise InvalidInputError(f"{label} must not be negative")
    return number


def _text(value: object, label: str) -> None:
    if type(value) is not str or not value:
        raise InvalidInputError(f"{label} must be a text that isn't empty")


def _year(value: object) -> None:
    if type(value) is not int or not 1 <= value <= 9999:
        raise InvalidInputError("year must be a calendar year")


def _all_of(values: object, kind: type, label: str) -> tuple:
    if isinstance(values, (str, Mapping)) or not isinstance(values, Iterable):
        raise InvalidInputError(f"{label} must be a list")
    values = tuple(values)
    if any(type(value) is not kind for value in values):
        raise InvalidInputError(f"{label} must hold {kind.__name__} only")
    return values


def _numbers(values: object, label: str, *, none: bool = False) -> Mapping:
    """A read-only mapping from a text to a number, or ``None`` if allowed."""
    if not isinstance(values, Mapping):
        raise InvalidInputError(f"{label} must be a mapping")
    numbers = {}
    for key, value in values.items():
        _text(key, f"a key of {label}")
        if value is not None or not none:
            value = _number(value, f"{label} of {key}")
        numbers[key] = value
    return MappingProxyType(numbers)


def _once(seen: set[str], people: Iterable[str]) -> None:
    """Add these people to ``seen``; stop at the first who is there."""
    for person in people:
        if person in seen:
            raise PersonTwiceError(
                f"{person} is there twice; records that share a person "
                "belong to one family"
            )
        seen.add(person)


def _check_counted(line: PersonDecember | TotalLine) -> None:
    """What a person's row and a total's line have in common."""
    _year(line.year)
    if line.status not in STATUSES:
        raise InvalidInputError(f"unknown status {line.status!r}")
    refused = line.status == REFUSED
    types = {*BENEFIT_TYPES, NOT_KNOWN} if refused else {*BENEFIT_TYPES}
    if line.beneficiary_type not in types:
        raise InvalidInputError(
            f"{line.beneficiary_type!r} is no type for {line.status} people"
        )
    if line.second_type is not None and (
        line.second_type not in types
        or line.beneficiary_type not in _WORKER_TYPES
    ):
        raise InvalidInputError("only a worker's own benefit has a second one")
    if refused:
        _text(line.reason, "the reason of refused people")
    elif line.reason is not None:
        raise InvalidInputError("only refused people have a reason")
    for name in ("own_dollars", "second_dollars"):
        value = getattr(line, name)
        if refused and value is not None:
            raise InvalidInputError(f"refused people have no {name}")
        if not refused:
            object.__setattr__(line, name, _number(value, name))


# ----------------------------------------------------------------------
# What the caller gives and gets
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class FamilyDecember:
    """One family's records, its December, what was withheld and weights.

    ``records`` is the mapping given to ``g.household_benefits`` or
    ``g.household_benefits_after_deductions``; records that share a person
    belong to one family. ``outcome`` comes from ``g.evaluate_family``;
    nothing here reads its weight, which is one number for the family.
    ``own_withheld`` gives, for everybody with an own benefit in an answered
    family, what the earnings test withholds from it, 0 if nothing: the
    outcome doesn't show that. A refused family has no entries.
    ``weights`` gives each person's own weight, in refused families too. It
    names exactly the people who count: every beneficiary, and every worker
    who is neither dead nor not entitled.
    """

    records: Mapping[str, g.HouseholdRecord]
    outcome: g.FamilyOutcome
    own_withheld: Mapping[str, Fraction]
    weights: Mapping[str, Fraction]

    def __post_init__(self):
        if not isinstance(self.records, Mapping):
            raise InvalidInputError("records must be a mapping")
        records = dict(self.records)
        try:
            g.check_household_records(records)
        except g.FamilyConfigurationUnsupported:
            pass  # The outcome carries the refusal.
        except g.InvalidFamilyInput as error:
            raise InvalidInputError(f"records: {error}") from error
        if type(self.outcome) is not g.FamilyOutcome:
            raise InvalidInputError("outcome must come from g.evaluate_family")
        try:
            answered = self.outcome.supported
        except g.InvalidFamilyInput as error:
            raise InvalidInputError(f"outcome: {error}") from error
        if answered and type(self.outcome.benefits) is not g.HouseholdBenefits:
            raise InvalidInputError("outcome must hold the whole household")
        object.__setattr__(self, "records", MappingProxyType(records))
        object.__setattr__(
            self, "own_withheld", _numbers(self.own_withheld, "own_withheld")
        )
        weights = _numbers(self.weights, "weights")
        people = set(_claims(records))
        missing = sorted(people - set(weights))
        if missing:
            raise InvalidInputError(
                f"weights has no entry for {', '.join(missing)}"
            )
        others = sorted(set(weights) - people)
        if others:
            raise InvalidInputError(
                f"weights names {', '.join(others)}, who don't count here"
            )
        object.__setattr__(self, "weights", weights)


@dataclass(frozen=True)
class RefusedPerson:
    """Somebody whom no family could be priced for, and why.

    ``beneficiary_type`` is one of :data:`BENEFIT_TYPES` or ``not_known``.
    """

    person_id: str
    weight: Fraction
    beneficiary_type: str
    reason: str

    def __post_init__(self):
        _text(self.person_id, "person_id")
        object.__setattr__(self, "weight", _number(self.weight, "weight"))
        if self.beneficiary_type not in (*BENEFIT_TYPES, NOT_KNOWN):
            raise InvalidInputError(f"unknown type {self.beneficiary_type!r}")
        _text(self.reason, "reason")


@dataclass(frozen=True)
class PersonDecember:
    """One person's December, unweighted.

    ``own_dollars`` is the own benefit and ``second_dollars`` the other one,
    each after what is withheld, and 0 if there is none. They are ``None``
    for refused people. ``second_type`` is set only if both are due.
    """

    year: int
    person_id: str
    weight: Fraction
    status: str
    beneficiary_type: str
    second_type: str | None
    own_dollars: Fraction | None
    second_dollars: Fraction | None
    reason: str | None

    def __post_init__(self):
        _text(self.person_id, "person_id")
        object.__setattr__(self, "weight", _number(self.weight, "weight"))
        _check_counted(self)


@dataclass(frozen=True)
class TotalLine:
    """Everybody with the same status, types and reason.

    ``rows`` counts persons, ``people`` adds their weights, and the dollars
    are weighted sums.
    """

    year: int
    status: str
    beneficiary_type: str
    second_type: str | None
    reason: str | None
    rows: int
    people: Fraction
    own_dollars: Fraction | None
    second_dollars: Fraction | None

    def __post_init__(self):
        if type(self.rows) is not int or self.rows < 1:
            raise InvalidInputError("rows must count at least one person")
        object.__setattr__(self, "people", _number(self.people, "people"))
        _check_counted(self)


# ----------------------------------------------------------------------
# Who is paid what
# ----------------------------------------------------------------------
@dataclass
class _Claims:
    """What a family's records say about one person."""

    own_type: str | None = None
    role_types: set[str] = field(default_factory=set)

    @property
    def role_type(self) -> str | None:
        """The role's type; ``not_known`` if the roles give several."""
        if len(self.role_types) > 1:
            return NOT_KNOWN
        return next(iter(self.role_types), None)


def _worker_counts(state: g.RecordState) -> bool:
    """Whether the record pays its own worker."""
    return (
        state.kind is not g.FamilyKind.SURVIVOR
        and g.RecordCondition.WORKER_NOT_ENTITLED not in state.conditions
    )


def _worker_type(state: g.RecordState) -> str:
    if state.kind is g.FamilyKind.DISABILITY:
        return DISABLED_WORKER
    return RETIRED_WORKER


def _claims(records: Mapping[str, g.HouseholdRecord]) -> dict[str, _Claims]:
    """Everybody whom the records entitle or might, in the records' order."""
    claims: dict[str, _Claims] = {}
    for record in records.values():
        state = record.state
        if _worker_counts(state):
            claim = claims.setdefault(record.worker_id, _Claims())
            claim.own_type = _worker_type(state)
        for member in record.beneficiaries:
            claim = claims.setdefault(member.beneficiary_id, _Claims())
            claim.role_types.add(
                _ROLE_TYPES.get(member.role, {}).get(state.kind, NOT_KNOWN)
            )
            if member.own_benefit is not None:
                claim.own_type = _OWN_TYPES[member.own_benefit.kind]
    return claims


def _named(records: Mapping[str, g.HouseholdRecord]) -> set[str]:
    """Everybody on the records, dead workers included."""
    return {record.worker_id for record in records.values()} | {
        member.beneficiary_id
        for record in records.values()
        for member in record.beneficiaries
    }


def _birth_years(records: Mapping[str, g.HouseholdRecord]) -> dict[str, int]:
    """Birth years from any record. Records that disagree are refused."""
    years = {}
    for record in records.values():
        years[record.worker_id] = record.state.worker_birth_year
    for record in records.values():
        for member in record.beneficiaries:
            own = member.own_benefit
            for year in (member.birth_year, own and own.birth_year):
                if year is not None:
                    years[member.beneficiary_id] = year
    return {person: year for person, year in years.items() if year is not None}


def _check_disability_ages(
    records: Mapping[str, g.HouseholdRecord],
    claims: Mapping[str, _Claims],
    year: int,
    params: SSAParameters,
) -> None:
    """42 U.S.C. 423(a)(1): the benefit ends at full retirement age."""
    for person, birth_year in _birth_years(records).items():
        if person in claims and claims[person].own_type == DISABLED_WORKER:
            try:
                limit = params.fra_months(birth_year)
            except KeyError as error:
                raise InvalidInputError(
                    f"no full retirement age for {person}, born {birth_year}"
                ) from error
            if 12 * (year - birth_year) >= limit:
                raise DisabilityPastRetirementAgeError(
                    f"{person}, born {birth_year}, has a disability benefit "
                    f"in December {year}, after full retirement age"
                )


def _own_due(own: g.OwnBenefit, params: SSAParameters) -> Fraction | None:
    """The priced own benefit; ``None`` if it can't be priced."""
    try:
        return g.own_monthly_benefit(own, params)[1]
    except (g.InvalidFamilyInput, g.FamilyConfigurationUnsupported):
        return None


def _check_answer(
    family: FamilyDecember, year: int, params: SSAParameters
) -> None:
    """The outcome has to be the answer for these records and this month."""

    def stop(what: str) -> None:
        raise InvalidInputError(
            f"the outcome {family.outcome.key!r} isn't these records': {what}"
        )

    benefits = family.outcome.benefits
    if benefits.payment_month != g.YearMonth(year, 12):
        raise InvalidInputError(
            f"the outcome {family.outcome.key!r} is for "
            f"{benefits.payment_month}, not December {year}"
        )
    if set(benefits.records) != set(family.records):
        stop("it has other records")
    for record_id, record in family.records.items():
        state, answer = record.state, benefits.records[record_id]
        if answer.kind is not state.kind or answer.pia != state.pia:
            stop(f"{record_id} has another kind or PIA")
        due = state.pia if _worker_counts(state) else None
        if due is not None and state.worker is not None:
            due = _own_due(state.worker, params)
        if answer.worker_benefit != due:
            stop(f"{record.worker_id} has another own benefit")
        rows = {row.beneficiary_id: row for row in answer.beneficiaries}
        if set(rows) != {m.beneficiary_id for m in record.beneficiaries}:
            stop(f"{record_id} has other people")
        for member in record.beneficiaries:
            person, own = member.beneficiary_id, member.own_benefit
            if rows[person].role is not member.role:
                stop(f"{person} has another role")
            due = None if own is None else _own_due(own, params)
            if rows[person].own_benefit != due:
                stop(f"{person} has another own benefit")


def _answered_people(
    family: FamilyDecember,
    claims: Mapping[str, _Claims],
    year: int,
    params: SSAParameters,
) -> Iterable[PersonDecember]:
    """The people of a family that has been priced."""
    _check_answer(family, year, params)
    rows, own_benefits = {}, {}
    for answer in family.outcome.benefits.records.values():
        for row in answer.beneficiaries:
            rows[row.beneficiary_id] = row
            if row.own_benefit is not None:
                own_benefits[row.beneficiary_id] = row.own_benefit
    for record_id, answer in family.outcome.benefits.records.items():
        if answer.worker_benefit is not None:
            worker = family.records[record_id].worker_id
            own_benefits[worker] = answer.worker_benefit
    missing = sorted(set(own_benefits) - set(family.own_withheld))
    if missing:
        raise WithheldMissingError(
            f"own_withheld has no entry for {', '.join(missing)}"
        )
    others = sorted(set(family.own_withheld) - set(own_benefits))
    if others:
        raise InvalidInputError(
            f"own_withheld names {', '.join(others)}, without an own benefit"
        )
    for person, claim in claims.items():
        own_due = own_benefits.get(person, Fraction(0))
        withheld = family.own_withheld.get(person, Fraction(0))
        if withheld > own_due:
            raise InvalidInputError(
                f"more is withheld from {person} than is due"
            )
        if claim.role_type == NOT_KNOWN:
            yield _refused_person(
                person, claim, year, family.weights[person], ROLE_WITHOUT_TYPE
            )
            continue
        own_paid, second_paid, cut = own_due - withheld, Fraction(0), withheld
        if person in rows:
            row = rows[person]
            second_paid = row.auxiliary_payable
            cut += row.deduction + row.reserved_work_deduction
        second_due = second_paid + cut - withheld > 0
        first, second = claim.own_type, None
        if own_due and second_due:
            second = claim.role_type
        elif not own_due and claim.role_type is not None:
            first = claim.role_type
        if own_paid + second_paid == 0:
            status = NOTHING_PAID
        else:
            status = PARTLY_WITHHELD if cut else PAID
        yield PersonDecember(
            year=year,
            person_id=person,
            weight=family.weights[person],
            status=status,
            beneficiary_type=first,
            second_type=second,
            own_dollars=own_paid,
            second_dollars=second_paid,
            reason=None,
        )


def _refused_person(
    person: str, claim: _Claims, year: int, weight: Fraction, reason: str
) -> PersonDecember:
    """Somebody without amounts, by the types that the records declare."""
    first, second = claim.own_type, claim.role_type
    if first is None:
        first, second = second, None
    return PersonDecember(
        year=year,
        person_id=person,
        weight=weight,
        status=REFUSED,
        beneficiary_type=first,
        second_type=second,
        own_dollars=None,
        second_dollars=None,
        reason=reason,
    )


def december_people(
    families: Iterable[FamilyDecember],
    refused_people: Iterable[RefusedPerson],
    *,
    year: int,
    params: SSAParameters,
) -> tuple[PersonDecember, ...]:
    """Everybody whom the families' records or ``refused_people`` name, once.

    That's every beneficiary, every refused person and every worker, unless
    the worker is dead or not entitled. A family whose outcome is a refusal
    keeps its people, without amounts and with the refusal's reason.
    """
    _year(year)
    if type(params) is not SSAParameters:
        raise InvalidInputError("params must be SSAParameters")
    seen: set[str] = set()
    people: list[PersonDecember] = []
    for family in _all_of(families, FamilyDecember, "families"):
        named = _named(family.records)
        _once(seen, sorted(named))
        claims = _claims(family.records)
        _check_disability_ages(family.records, claims, year, params)
        refusal = family.outcome.unsupported
        if refusal is None:
            people.extend(_answered_people(family, claims, year, params))
            continue
        if family.own_withheld:
            raise InvalidInputError(
                f"{family.outcome.key!r} was refused, so own_withheld must "
                "be empty"
            )
        if refusal.beneficiary_id not in {None, *named}:
            raise InvalidInputError(
                f"the outcome {family.outcome.key!r} isn't these records': "
                f"it names {refusal.beneficiary_id}"
            )
        people.extend(
            _refused_person(
                person,
                claim,
                year,
                family.weights[person],
                refusal.reason.value,
            )
            for person, claim in claims.items()
        )
    for person in _all_of(refused_people, RefusedPerson, "refused_people"):
        _once(seen, [person.person_id])
        claim = _Claims(role_types={person.beneficiary_type})
        people.append(
            _refused_person(
                person.person_id, claim, year, person.weight, person.reason
            )
        )
    return tuple(people)


def december_totals(
    people: Iterable[PersonDecember],
) -> tuple[TotalLine, ...]:
    """Weighted sums by year, status, type, second type and reason."""
    people = _all_of(people, PersonDecember, "people")
    seen: dict[int, set[str]] = {}
    groups: dict[tuple, list[PersonDecember]] = {}
    for person in people:
        _once(seen.setdefault(person.year, set()), [person.person_id])
        key = (
            person.year,
            person.status,
            person.beneficiary_type,
            person.second_type,
            person.reason,
        )
        groups.setdefault(key, []).append(person)

    def dollars(group: list[PersonDecember], name: str) -> Fraction | None:
        if group[0].status == REFUSED:
            return None
        return sum((p.weight * getattr(p, name) for p in group), Fraction(0))

    return tuple(
        TotalLine(
            *key,
            rows=len(group),
            people=sum((person.weight for person in group), Fraction(0)),
            own_dollars=dollars(group, "own_dollars"),
            second_dollars=dollars(group, "second_dollars"),
        )
        for key, group in sorted(
            groups.items(),
            key=lambda item: tuple(part or "" for part in item[0]),
        )
    )


# ----------------------------------------------------------------------
# Beside a published table
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class PublishedRow:
    """A row as printed, in the table's units; ``average`` is in dollars.

    Leave a number that isn't printed ``None``: two of them give the third.
    """

    label: str
    types: frozenset[str]
    number: Fraction | None = None
    monthly: Fraction | None = None
    average: Fraction | None = None

    def __post_init__(self):
        _text(self.label, "label")
        if type(self.types) not in (set, frozenset) or not self.types:
            raise InvalidInputError(f"{self.label} needs a set of types")
        unknown = [t for t in self.types if t not in BENEFIT_TYPES]
        if unknown:
            raise PublishedTableError(
                f"{self.label} has an unknown type: {unknown}"
            )
        object.__setattr__(self, "types", frozenset(self.types))
        for name in ("number", "monthly", "average"):
            value = getattr(self, name)
            if value is not None:
                value = _number(value, f"{name} of {self.label}")
                object.__setattr__(self, name, value)


@dataclass(frozen=True)
class PublishedTable:
    """A published December, its units and what its notes say.

    ``two_benefits`` gives, for retired and for disabled workers, the source
    that says that a worker with a second benefit counts once, with both
    amounts, or ``None`` if there is no such source. ``partly_withheld`` is
    ``(True, source)`` if the table counts people whose benefit is partly
    withheld, with what they're paid, ``(False, source)`` if it leaves them
    out, and ``None`` if it doesn't say.
    """

    title: str
    source: str
    year: int
    number_unit: int
    money_unit: int
    rows: tuple[PublishedRow, ...]
    two_benefits: Mapping[str, str | None]
    partly_withheld: tuple[bool, str] | None

    def __post_init__(self):
        _text(self.title, "title")
        _text(self.source, "source")
        _year(self.year)
        for name in ("number_unit", "money_unit"):
            unit = getattr(self, name)
            if type(unit) is not int or unit not in _UNITS:
                raise InvalidInputError(f"{name} must be one of {_UNITS}")
        rows = _all_of(self.rows, PublishedRow, "rows")
        labels = [row.label for row in rows]
        for label in labels:
            if labels.count(label) > 1:
                raise InvalidInputError(f"two rows have the label {label}")
        object.__setattr__(self, "rows", rows)
        if not isinstance(self.two_benefits, Mapping) or set(
            self.two_benefits
        ) != set(_WORKER_TYPES):
            raise InvalidInputError(f"two_benefits needs {_WORKER_TYPES}")
        for worker_type, source in self.two_benefits.items():
            if source is not None:
                _text(source, f"two_benefits of {worker_type}")
        object.__setattr__(
            self, "two_benefits", MappingProxyType(dict(self.two_benefits))
        )
        if self.partly_withheld is not None:
            if (
                type(self.partly_withheld) is not tuple
                or len(self.partly_withheld) != 2
                or type(self.partly_withheld[0]) is not bool
            ):
                raise InvalidInputError(
                    "partly_withheld must be None or a bool and a source"
                )
            _text(self.partly_withheld[1], "the source of partly_withheld")
        for row in rows:
            _references(row, self)


class Cell(NamedTuple):
    """A row's label and one of :data:`MEASURES`."""

    label: str
    measure: str


@dataclass(frozen=True)
class ComparisonRow:
    """One cell of the table beside the model's value.

    ``value`` is ``None`` if it can't be given, and ``reason`` says why.
    ``two_benefit_people`` aren't refused and have a type of this row as
    either of their two. ``refused_share`` is the refused, divided by the
    paid, the partly withheld and the refused; ``None`` over nobody.
    ``spouse_or_survivor`` says that the row has a spouse's or a survivor's
    type, or that such a benefit is in its money.
    """

    cell: Cell
    reference: Fraction | None
    value: Fraction | None
    ratio: Fraction | None
    reason: str | None
    two_benefit_people: Fraction
    partly_withheld_people: Fraction
    refused_people: Fraction
    refused_share: Fraction | None
    spouse_or_survivor: bool


@dataclass(frozen=True)
class Comparison:
    """The compared cells, and whom only the table counts.

    ``not_in_run`` gives a group's number of people, ``None`` if unknown.
    """

    not_in_run: Mapping[str, Fraction | None]
    rows: tuple[ComparisonRow, ...]


def _references(
    row: PublishedRow, table: PublishedTable
) -> dict[str, Fraction | None]:
    """A printed row in people and dollars; two numbers give the third."""
    people, dollars, average = row.number, row.monthly, row.average
    if people is not None:
        people *= table.number_unit
    if dollars is not None:
        dollars *= table.money_unit
    if None not in (people, dollars, average):
        if abs(average * people - dollars) > dollars / 100:
            raise PublishedTableError(
                f"{row.label}: the average {float(average):,.2f} is more than "
                "1 percent from the total over the number; check the units"
            )
    elif people is None:
        if dollars is not None and average:
            people = dollars / average
    elif dollars is None:
        if average is not None:
            dollars = people * average
    elif people:
        average = dollars / people
    return {PEOPLE: people, MONTHLY_DOLLARS: dollars, AVERAGE: average}


def _compared(
    row: PublishedRow, lines: tuple[TotalLine, ...], table: PublishedTable
) -> Iterable[ComparisonRow]:
    """The three cells of one row."""

    def add(chosen: Iterable[TotalLine]) -> Fraction:
        return sum((line.people for line in chosen), Fraction(0))

    inside = [
        line
        for line in lines
        if line.beneficiary_type in row.types
        or line.beneficiary_type == NOT_KNOWN
    ]
    paid, partly, refused = (
        add(line for line in inside if line.status == status)
        for status in (PAID, PARTLY_WITHHELD, REFUSED)
    )
    left_out = table.partly_withheld is not None and (
        not table.partly_withheld[0]
    )
    in_table = (PAID,) if left_out else (PAID, PARTLY_WITHHELD)
    counted = [line for line in inside if line.status in in_table]
    two = [
        line
        for line in lines
        if line.status != REFUSED
        and line.second_type is not None
        and row.types & {line.beneficiary_type, line.second_type}
    ]
    unstated = add(
        line
        for line in two
        if line.status in in_table
        and not row.types >= {line.beneficiary_type, line.second_type}
        and table.two_benefits[line.beneficiary_type] is None
    )
    people = add(counted)
    dollars = sum(
        (line.own_dollars + line.second_dollars for line in counted),
        Fraction(0),
    )
    reason = None
    if table.partly_withheld is None and partly:
        reason = PARTLY_WITHHELD_NOT_STATED
    elif unstated:
        reason = TWO_BENEFITS_NOT_STATED
    elif not people and refused:
        reason = ONLY_REFUSALS
    values = {
        PEOPLE: people,
        MONTHLY_DOLLARS: dollars,
        AVERAGE: dollars / people if people else None,
    }
    references = _references(row, table)
    everybody = paid + partly + refused
    for measure in MEASURES:
        reference = references[measure]
        value = values[measure] if reason is None else None
        yield ComparisonRow(
            cell=Cell(row.label, measure),
            reference=reference,
            value=value,
            ratio=(
                value / reference if value is not None and reference else None
            ),
            reason=NO_PEOPLE if reason is None and value is None else reason,
            two_benefit_people=add(two),
            partly_withheld_people=partly,
            refused_people=refused,
            refused_share=refused / everybody if everybody else None,
            spouse_or_survivor=bool(row.types & _SPOUSE_OR_SURVIVOR)
            or any(
                line.second_type in _SPOUSE_OR_SURVIVOR and line.second_dollars
                for line in counted
            ),
        )


def compare_with_published(
    lines: Iterable[TotalLine],
    table: PublishedTable,
    *,
    not_in_run: Mapping[str, Fraction | None],
) -> Comparison:
    """Set the totals beside the table, three cells for each of its rows.

    ``beneficiary_type`` decides who is in a row, and refused people of an
    unknown type are in every row. A value holds the people who are paid,
    and those whose benefit is partly withheld if the table counts them,
    with both of their amounts. ``not_in_run`` names whom only the table
    counts, such as insured emigrants. Nothing is scaled up for them or for
    the refused.
    """
    lines = _all_of(lines, TotalLine, "lines")
    if type(table) is not PublishedTable:
        raise InvalidInputError("table must be a PublishedTable")
    others = sorted({line.year for line in lines} - {table.year})
    if others:
        raise PublishedTableError(
            f"the table is for {table.year}, the lines are for {others}"
        )
    return Comparison(
        not_in_run=_numbers(not_in_run, "not_in_run", none=True),
        rows=tuple(
            cell for row in table.rows for cell in _compared(row, lines, table)
        ),
    )
