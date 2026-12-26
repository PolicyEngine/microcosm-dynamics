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

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from operator import index
from types import MappingProxyType
from typing import NamedTuple

from populace_dynamics.priced_household import PricedHousehold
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
    """The people, their payments or the table can't be counted.

    The messages name nobody, and they don't repeat a text, a year or a
    number that the caller handed over.
    """


class InvalidInputError(BenefitTotalsError):
    """A wrong type, sign, unit or month, or a row that contradicts itself."""


class PersonTwiceError(BenefitTotalsError):
    """One person would count twice."""


class WithheldMissingError(BenefitTotalsError):
    """Nobody said what the earnings test withholds from an own benefit."""


class DisabilityPastRetirementAgeError(BenefitTotalsError):
    """A disability benefit after full retirement age (423(a)(1))."""


class PublishedTableError(BenefitTotalsError):
    """The table is for another year, or can't be what it says."""


# ----------------------------------------------------------------------
# Checks
# ----------------------------------------------------------------------
def _number(value: object, label: str) -> Fraction:
    """An exact number of 0 or more. A float counts as it prints."""
    if type(value) not in (int, Fraction, Decimal, float):
        raise InvalidInputError(
            f"{label} must be an int, a float, a Fraction or a Decimal"
        )
    try:
        number = Fraction(repr(value) if type(value) is float else value)
    except (ValueError, OverflowError):
        raise InvalidInputError(f"{label} must be finite") from None
    if number < 0:
        raise InvalidInputError(f"{label} must not be negative")
    # A fraction keeps NumPy's narrow integers, and their products overflow.
    return Fraction(index(number.numerator), index(number.denominator))


def _text(value: object, label: str) -> None:
    if type(value) is not str or not value.strip():
        raise InvalidInputError(f"{label} must be a text that isn't blank")


def _is_one_of(value: object, known: Iterable[str]) -> bool:
    """Whether ``value`` is a text from ``known``. Messages leave it out:
    whoever hands over a person's row by mistake shouldn't see it printed."""
    return type(value) is str and value in known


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
            value = _number(value, f"an entry of {label}")
        numbers[key] = value
    return MappingProxyType(numbers)


def _once(seen: set[str], people: Iterable[str]) -> None:
    """Add these people to ``seen``; stop if one is there already."""
    rows = Counter(people)
    twice = sum(count > 1 or name in seen for name, count in rows.items())
    if twice:
        raise PersonTwiceError(
            f"people who are there twice: {twice}; records that share a "
            "person belong to one family"
        )
    seen.update(rows)


def _check_counted(line: PersonDecember | TotalLine, anybody: bool) -> None:
    """What a person's row and a total's line have in common.

    ``anybody`` is false for a line whose people all have a weight of 0.
    """
    _year(line.year)
    if not _is_one_of(line.status, STATUSES):
        raise InvalidInputError("the status is unknown")
    refused = line.status == REFUSED
    types = {*BENEFIT_TYPES, NOT_KNOWN} if refused else {*BENEFIT_TYPES}
    if not _is_one_of(line.beneficiary_type, types):
        raise InvalidInputError(
            f"the beneficiary type is no type for {line.status} people"
        )
    worker = line.beneficiary_type in _WORKER_TYPES
    if line.second_type is not None and (
        not worker
        or not _is_one_of(line.second_type, types - {*_WORKER_TYPES})
    ):
        raise InvalidInputError(
            "a second type stands in a worker's row and is no worker's type"
        )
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
    if refused:
        return
    if worker and line.second_dollars and line.second_type is None:
        raise InvalidInputError(
            "a worker's money from another record needs its second type"
        )
    if not worker and line.own_dollars:
        raise InvalidInputError("only a worker has money of their own record")
    paid = anybody and line.status != NOTHING_PAID
    if paid != bool(line.own_dollars or line.second_dollars):
        raise InvalidInputError(f"{line.status} people have the wrong dollars")
    if (
        anybody
        and line.status == PAID
        and (
            (worker and not line.own_dollars)
            or (line.second_type is not None and not line.second_dollars)
        )
    ):
        raise InvalidInputError("paid people need money for each type")


# ----------------------------------------------------------------------
# What the caller gives and gets
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class FamilyDecember:
    """One family's priced December, what was withheld, and weights.

    ``priced`` holds the family's records and the payment rules' answer to
    them. Records that share a person belong to one family.
    ``own_withheld`` gives, for everybody with an own benefit in an answered
    family, what the earnings test withholds from it, 0 if nothing. The
    payment rules don't take that number: their ``worker_deductions`` holds
    what a worker's earnings take from the rest of the family. A refused
    family has no entries.
    ``weights`` gives each person's own weight, in refused families too. It
    names exactly the people who count: every beneficiary, and every worker
    who is neither dead nor not entitled.
    """

    priced: PricedHousehold
    own_withheld: Mapping[str, Fraction]
    weights: Mapping[str, Fraction]

    def __post_init__(self):
        if type(self.priced) is not PricedHousehold:
            raise InvalidInputError("priced must be a PricedHousehold")
        for name in ("own_withheld", "weights"):
            object.__setattr__(self, name, _numbers(getattr(self, name), name))
        people, weighted = set(_claims(self.priced.records)), set(self.weights)
        if people != weighted:
            raise InvalidInputError(
                f"people without a weight: {len(people - weighted)}; weights "
                f"of people who don't count here: {len(weighted - people)}"
            )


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
        if not _is_one_of(self.beneficiary_type, (*BENEFIT_TYPES, NOT_KNOWN)):
            raise InvalidInputError("the beneficiary type is unknown")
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
        _check_counted(self, True)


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
        _check_counted(self, self.people > 0)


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
    priced: PricedHousehold, claims: Mapping[str, _Claims], year: int
) -> None:
    """42 U.S.C. 423(a)(1): the benefit ends at full retirement age."""
    late = unknown = 0
    for person, birth_year in _birth_years(priced.records).items():
        if person in claims and claims[person].own_type == DISABLED_WORKER:
            try:
                limit = priced.params.fra_months(birth_year)
            except KeyError:
                unknown += 1
            else:
                late += 12 * (year - birth_year) >= limit
    if unknown:
        raise InvalidInputError(
            "people for whom the parameters give no full retirement age: "
            f"{unknown}"
        )
    if late:
        raise DisabilityPastRetirementAgeError(
            "people with a disability benefit after full retirement age: "
            f"{late}"
        )


def _own_benefits(priced: PricedHousehold) -> dict[str, Fraction]:
    """What everybody with an own benefit is due from it."""
    due = {}
    for record_id, answer in priced.outcome.benefits.records.items():
        if answer.worker_benefit is not None:
            due[priced.records[record_id].worker_id] = answer.worker_benefit
        for row in answer.beneficiaries:
            if row.own_benefit is not None:
                due[row.beneficiary_id] = row.own_benefit
    return due


def _answered_people(
    family: FamilyDecember, claims: Mapping[str, _Claims], year: int
) -> Iterable[PersonDecember]:
    """The people of a family that has been priced."""
    own_benefits = _own_benefits(family.priced)
    withheld_from = family.own_withheld
    missing = set(own_benefits) - set(withheld_from)
    if missing:
        raise WithheldMissingError(
            f"people without an entry in own_withheld: {len(missing)}"
        )
    others = set(withheld_from) - set(own_benefits)
    if others:
        raise InvalidInputError(
            f"people in own_withheld without an own benefit: {len(others)}"
        )
    over = sum(withheld_from[who] > due for who, due in own_benefits.items())
    if over:
        raise InvalidInputError(
            f"people from whom more is withheld than is due: {over}"
        )
    rows = {
        row.beneficiary_id: row
        for answer in family.priced.outcome.benefits.records.values()
        for row in answer.beneficiaries
    }
    for person, claim in claims.items():
        own_due = own_benefits.get(person, Fraction(0))
        withheld = withheld_from.get(person, Fraction(0))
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
) -> tuple[PersonDecember, ...]:
    """Everybody whom the families' records or ``refused_people`` name, once.

    That's every beneficiary, every refused person and every worker, unless
    the worker is dead or not entitled. A family whose outcome is a refusal
    keeps its people, without amounts and with the refusal's reason. Every
    family must be priced for December of ``year``.
    """
    _year(year)
    families = _all_of(families, FamilyDecember, "families")
    december = g.YearMonth(year, 12)
    others = sum(f.priced.payment_month != december for f in families)
    if others:
        raise InvalidInputError(
            f"families that aren't priced for December of the year: {others}"
        )
    seen: set[str] = set()
    people: list[PersonDecember] = []
    for family in families:
        priced = family.priced
        _once(seen, _named(priced.records))
        claims = _claims(priced.records)
        _check_disability_ages(priced, claims, year)
        refusal = priced.outcome.unsupported
        if refusal is None:
            people.extend(_answered_people(family, claims, year))
            continue
        if family.own_withheld:
            raise InvalidInputError(
                "own_withheld must be empty for a refused family"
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
    refused = _all_of(refused_people, RefusedPerson, "refused_people")
    _once(seen, [person.person_id for person in refused])
    for person in refused:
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
    names: dict[int, list[str]] = {}
    groups: dict[tuple, list[PersonDecember]] = {}
    for person in people:
        names.setdefault(person.year, []).append(person.person_id)
        key = (
            person.year,
            person.status,
            person.beneficiary_type,
            person.second_type,
            person.reason,
        )
        groups.setdefault(key, []).append(person)
    for of_one_year in names.values():
        _once(set(), of_one_year)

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
    Do the same with one that is printed as 0 only because it's rounded.
    """

    label: str
    types: frozenset[str]
    number: Fraction | None = None
    monthly: Fraction | None = None
    average: Fraction | None = None

    def __post_init__(self):
        _text(self.label, "label")
        if type(self.types) not in (set, frozenset) or not self.types:
            raise InvalidInputError("a published row needs a set of types")
        unknown = sum(not _is_one_of(t, BENEFIT_TYPES) for t in self.types)
        if unknown:
            raise PublishedTableError(
                f"unknown types in a published row: {unknown}"
            )
        object.__setattr__(self, "types", frozenset(self.types))
        for name in ("number", "monthly", "average"):
            value = getattr(self, name)
            if value is not None:
                value = _number(value, f"{name} of a published row")
                object.__setattr__(self, name, value)
        printed = {self.number, self.monthly, self.average} - {None}
        if 0 in printed and printed != {0}:
            raise PublishedTableError(
                "in a published row, either every printed number is 0 or none "
                "is"
            )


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
        labels = Counter(row.label for row in rows)
        shared = sum(count > 1 for count in labels.values())
        if shared:
            raise InvalidInputError(
                f"labels that stand on more than one row: {shared}"
            )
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
            place = table.rows.index(row) + 1
            raise PublishedTableError(
                f"the average in row {place} of the table is more than 1 "
                "percent from the total over the number; check the units"
            )
    elif people is None:
        if dollars is not None and average:
            people = dollars / average
    elif dollars is None:
        if average is not None:
            dollars = people * average
    elif people:
        average = dollars / people
    # Nobody has no average, even where the table prints 0.
    return {PEOPLE: people, MONTHLY_DOLLARS: dollars, AVERAGE: average or None}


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
    others = sum(line.year != table.year for line in lines)
    if others:
        raise PublishedTableError(
            f"lines for another year than the table's: {others}"
        )
    return Comparison(
        not_in_run=_numbers(not_in_run, "not_in_run", none=True),
        rows=tuple(
            cell for row in table.rows for cell in _compared(row, lines, table)
        ),
    )
