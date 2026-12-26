"""Add up payments, contributions and tax on benefits by trust fund and year.

The model prices a family's month (``track_b/gross_benefits.py``), a person's
payroll year (``covered_payroll.py``) and a tax unit's income tax on benefits
(``tax_on_benefits.py``). This module gives them a row a year for Old-Age and
Survivors Insurance (OASI), Disability Insurance (DI) and the tax for
Hospital Insurance (HI). Totals cover the answered rows and are never scaled
up. Each block shows its refused share, and a block with refusals only has
missing amounts, never 0 (``docs/design/mortality_groups_financing.md``,
section 5.1).

Funds and rates follow the law:

* 42 U.S.C. 401(h) pays disabled workers, and spouses and children on their
  records, "only from" DI, and "all other benefit payments" from OASI.
* 42 U.S.C. 401(b)(1) and (2) give DI a share of taxable wages and of
  self-employment income. OASI gets the rest under 401(a)(3) and (4).
* Pub. L. 98-21, section 121(e)(1)(A), gives "each payor fund" the income tax
  on "payments from such payor fund". It doesn't divide the tax of one unit
  that both funds paid, so that tax has a column of its own.

As a rule, 42 U.S.C. 402(k)(2) pays a person one benefit a month at most on
other people's records. The payment rules answer nobody who has two, but they
see one household at a time. So the table refuses such a person too.

42 U.S.C. 402(k)(3)(A) takes a person's own benefit off one on somebody
else's record. The payment rules do so when they price both records together,
and ``family_month`` checks that they knew of both. If the two benefits stand
in two families in a month, the table can't check that and refuses the person.
A refused month names nobody, so the table can't see such a person there.

A month's benefit is paid in the next month, so year Y holds December Y-1 to
November Y. 42 U.S.C. 909(a) can bring December's payment forward into
December. For the trust fund ratio 909(c) counts it on its regular day, and so
does this table. 415(g) rounds after the Medicare premium is taken off, and
this table before it, which is less than $1 a payment either way.
Contributions and tax stand in the year for which they're owed. Left out are
administrative costs, the railroad exchange, death payments, interest and
nonresidents' tax. The refused share depends on whom the caller lists:
families known to be paid nothing lower it. Read ``earnings_unresolved``
beside it, because earnings of unknown coverage bring no contributions and
aren't refusals. The table claims no national total.

Money is in integer cents a row. Weights and sums are exact fractions.
"""

from __future__ import annotations

import operator
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from populace_dynamics.covered_payroll import (
    AnnualPayroll,
    PayrollParameters,
    PersonYear,
    build_annual_payroll,
)
from populace_dynamics.tax_on_benefits import FundAllocation
from populace_dynamics.track_b import gross_benefits as g

__all__ = [
    "Coverage",
    "DuplicateRowError",
    "FamilyGapError",
    "FamilyMonth",
    "InvalidRowError",
    "OwnRecordMissingError",
    "Payment",
    "ProgramTableError",
    "ProgramYear",
    "RefusedPersonYear",
    "UnitTax",
    "YearsError",
    "build_yearly_program_table",
    "disability_share",
    "family_month",
    "paid_year",
    "paying_fund",
]

#: General revenue paid part of the employee rate in 2011 and 2012.
FIRST_YEAR = 2013
_FUNDS = {"retirement": "OASI", "survivor": "OASI", "disability": "DI"}


class ProgramTableError(ValueError):
    """Refuse rows that can't make up a yearly table."""


class InvalidRowError(ProgramTableError):
    """Refuse a row with a wrong type, sign, kind, key or sum."""


class DuplicateRowError(ProgramTableError):
    """Refuse a month, a year or a record that appears twice."""


class OwnRecordMissingError(ProgramTableError):
    """Refuse a person's own benefit that no given record pays."""


class FamilyGapError(ProgramTableError):
    """Refuse a family with a month missing between its first and last."""


class YearsError(ProgramTableError):
    """Refuse years, or rows for years, that the table can't cover."""


def _text(value: object, name: str) -> None:
    if type(value) is not str or not value.strip():
        raise InvalidRowError(f"{name} must be text that isn't blank")


def _whole(value: object, name: str) -> None:
    if type(value) is not int or value < 0:
        raise InvalidRowError(f"{name} must be an integer of at least 0")


def _named_keys(**mappings: object) -> None:
    """Require every key to be a name. Anything but a mapping passes."""
    for name, mapping in mappings.items():
        if isinstance(mapping, Mapping):
            for key in mapping:
                _text(key, f"a key of {name}")


def _whole_year_keys(mapping: object, name: str) -> None:
    if not isinstance(mapping, Mapping):
        raise InvalidRowError(f"{name} must be a mapping")
    if any(type(key) is not int for key in mapping):
        raise InvalidRowError(f"a key of {name} must be an integer year")


def _fraction(value: object, name: str) -> Fraction:
    if type(value) not in (int, Fraction) or value < 0:
        raise InvalidRowError(f"{name} must be a Fraction of at least 0")
    # A NumPy integer inside a Fraction keeps fixed-width arithmetic.
    return Fraction(
        operator.index(value.numerator), operator.index(value.denominator)
    )


def _is_year(value: object) -> bool:
    return type(value) is int and 1 <= value <= 9999


def _keep_weight(row: object) -> None:
    object.__setattr__(row, "weight", _fraction(row.weight, "weight"))


@dataclass(frozen=True)
class Payment:
    """Hold one person's cents for a month on a worker's record.

    ``weight`` is the person's own, because members of one family can carry
    different weights. It turns the cents into an amount.
    """

    person_id: str
    worker_id: str
    record_kind: str
    cents: int
    weight: Fraction

    def __post_init__(self) -> None:
        _text(self.person_id, "person_id")
        _text(self.worker_id, "worker_id")
        paying_fund(self.record_kind)
        _whole(self.cents, "cents")
        _keep_weight(self)


@dataclass(frozen=True)
class FamilyMonth:
    """Hold a family's payments for a month, or the reason for none.

    No payments and no refusal say that the family is known to be paid
    nothing. ``weight`` is the weight by which a month counts as answered or
    refused: the sum of the weights of the people on the record. It's never
    the worker's alone, who may be dead or have no weight. Amounts take the
    weights of the payments, so a month of weight 0 can't pay anybody who has
    one.
    """

    family_id: str
    benefit_month: g.YearMonth
    weight: Fraction
    payments: tuple[Payment, ...]
    refusal: str | None

    def __post_init__(self) -> None:
        _text(self.family_id, "family_id")
        paid_year(self.benefit_month)
        _keep_weight(self)
        if type(self.payments) not in (tuple, list) or any(
            type(payment) is not Payment for payment in self.payments
        ):
            raise InvalidRowError("payments must be a tuple of Payment")
        object.__setattr__(self, "payments", tuple(self.payments))
        if self.refusal is not None:
            _text(self.refusal, "refusal")
            if self.payments:
                raise InvalidRowError("a refused month can't hold payments")
        if not self.weight and any(p.weight for p in self.payments):
            raise InvalidRowError(
                "a month without weight pays somebody with weight"
            )


@dataclass(frozen=True)
class RefusedPersonYear:
    """Hold a person whose earnings in a year are unknown."""

    person_id: str
    year: int
    weight: Fraction
    reason: str

    def __post_init__(self) -> None:
        _text(self.person_id, "person_id")
        if not _is_year(self.year):
            raise InvalidRowError("year must be an integer year")
        _keep_weight(self)
        _text(self.reason, "reason")


@dataclass(frozen=True)
class UnitTax:
    """Hold a tax unit's benefits by paying fund and the tax on them.

    Benefits are cents, not both 0. ``split`` is the ``primary`` allocation
    of ``tax_on_benefits.py`` in signed dollars. A refused unit has neither.
    """

    unit_id: str
    year: int
    weight: Fraction
    oasi_benefits: int | None
    di_benefits: int | None
    split: FundAllocation | None
    refusal: str | None

    def __post_init__(self) -> None:
        _text(self.unit_id, "unit_id")
        if not _is_year(self.year):
            raise InvalidRowError("year must be an integer year")
        _keep_weight(self)
        if self.refusal is not None:
            _text(self.refusal, "refusal")
            held = (self.oasi_benefits, self.di_benefits, self.split)
            if held != (None, None, None):
                raise InvalidRowError("a refused unit can't hold amounts")
            return
        _whole(self.oasi_benefits, "oasi_benefits")
        _whole(self.di_benefits, "di_benefits")
        if not self.oasi_benefits and not self.di_benefits:
            raise InvalidRowError("a unit needs benefits from some fund")
        if type(self.split) is not FundAllocation:
            raise InvalidRowError("split must be a FundAllocation")
        parts = (self.split.oasdi, self.split.hi, self.split.total)
        if any(type(p) is not Decimal or not p.is_finite() for p in parts):
            raise InvalidRowError("a split needs finite Decimal dollars")
        oasdi, hi, total = map(Fraction, parts)
        if oasdi + hi != total:
            raise InvalidRowError("a split must add up to its total")


@dataclass(frozen=True)
class Coverage:
    """Count a block's rows and weight, with those refused and why.

    ``reasons`` holds (reason, rows, weight), sorted. ``refused_share`` is by
    weight.
    """

    rows: int
    weight: Fraction
    refused_rows: int
    refused_weight: Fraction
    reasons: tuple[tuple[str, int, Fraction], ...]
    refused_share: Fraction


@dataclass(frozen=True)
class ProgramYear:
    """Hold one year's weighted cents; ``None`` where only refusals exist.

    ``tax_oasi`` and ``tax_di`` are the tax on the benefits in this table,
    paid in full.
    """

    year: int
    paid_retirement: Fraction | None
    paid_survivor: Fraction | None
    paid_oasi: Fraction | None
    paid_di: Fraction | None
    contributions_employee: Fraction | None
    contributions_employer: Fraction | None
    contributions_self_employment: Fraction | None
    contributions_oasi: Fraction | None
    contributions_di: Fraction | None
    earnings: Fraction | None
    earnings_unresolved: Fraction | None
    odd_year_carry_affected: bool | None
    tax_oasi: Fraction | None
    tax_di: Fraction | None
    tax_fund_unresolved: Fraction | None
    tax_hi: Fraction | None
    payment_coverage: Coverage
    payroll_coverage: Coverage
    tax_coverage: Coverage


def paying_fund(record_kind: str) -> str:
    """Name the fund that pays on a record of this kind (42 U.S.C. 401(h))."""
    if type(record_kind) is not str or record_kind not in _FUNDS:
        raise InvalidRowError(
            "record_kind must be retirement, disability or survivor"
        )
    return _FUNDS[record_kind]


def disability_share(year: int) -> Fraction:
    """Return DI's share of taxable wages and self-employment income.

    42 U.S.C. 401(b)(1) and (2), subparagraphs (R) to (T): 1.80 percent for
    2013 to 2015, 2.37 for 2016 to 2018 and 1.80 from 2019.
    """
    if not _is_year(year) or year < FIRST_YEAR:
        raise YearsError(f"the table starts in {FIRST_YEAR}")
    return Fraction(237 if 2016 <= year <= 2018 else 180, 10_000)


def paid_year(benefit_month: g.YearMonth) -> int:
    """Return the year of the next month, in which the benefit is paid."""
    if type(benefit_month) is not g.YearMonth:
        raise InvalidRowError("benefit_month must be a YearMonth")
    return benefit_month.year + (benefit_month.month == 12)


def family_month(
    family_id: str,
    benefit_month: g.YearMonth,
    outcome: g.FamilyOutcome,
    worker_ids: Mapping[str, str],
    own_withheld: Mapping[str, Fraction],
    person_weights: Mapping[str, Fraction],
) -> FamilyMonth:
    """Read the payment rules' outcome for one household and month.

    ``worker_ids`` and ``own_withheld`` share the outcome's record keys. The
    second holds the dollars that the earnings test (42 U.S.C. 403(b))
    withholds from each worker's own benefit, with an explicit 0 for none:
    ``worker_benefit`` still includes them. Each payment is rounded down to a
    whole dollar (42 U.S.C. 415(g)), before the Medicare premium.

    ``person_weights`` maps exactly the people whom the outcome pays to their
    weights, also somebody whose payment comes to $0.

    Every key of the three mappings has to be a name, also for a refused
    outcome. Nothing else of ``person_weights`` is read then.

    The outcome's own weight goes to the month, never to a payment. It's the
    weight by which a month counts as answered or refused: the sum of the
    weights of the people on the record. It's never the worker's alone, who
    may be dead or have no weight.

    A refused outcome holds neither a month nor people, so nothing here can
    check that it's the one for ``benefit_month``.

    A row's ``own_benefit`` is never added, because that person's own record
    pays it. So that record must be among the household's, also for an own
    benefit of $0. The other way round, a record that pays a person's own
    benefit asks for it on the person's row, because the payment rules only
    take off what they know of (42 U.S.C. 402(k)(3)(A)). They refuse a
    worker as a beneficiary on their own record, and so does this function,
    because ``worker_ids`` can still name one.
    """
    _named_keys(
        worker_ids=worker_ids,
        own_withheld=own_withheld,
        person_weights=person_weights,
    )
    if type(outcome) is not g.FamilyOutcome:
        raise InvalidRowError("outcome must be a FamilyOutcome")
    try:
        g.count_family_outcomes((outcome,))
    except (TypeError, ValueError) as error:
        raise InvalidRowError("the outcome was altered") from error
    if (
        not isinstance(worker_ids, Mapping)
        or not isinstance(own_withheld, Mapping)
        or set(worker_ids) != set(own_withheld)
    ):
        raise InvalidRowError("the two mappings must share the record keys")
    for worker in worker_ids.values():
        _text(worker, "worker_id")
    if len(set(worker_ids.values())) != len(worker_ids):
        raise InvalidRowError("a worker has two records")
    withheld = {
        key: _fraction(value, "own_withheld")
        for key, value in own_withheld.items()
    }
    if outcome.unsupported is not None:
        reason = outcome.unsupported.reason.value
        return FamilyMonth(
            family_id, benefit_month, outcome.weight, (), reason
        )

    benefits = outcome.benefits
    if type(benefits) is not g.HouseholdBenefits:
        raise InvalidRowError("the outcome must hold a household's benefits")
    if benefits.payment_month != benefit_month:
        raise InvalidRowError("the outcome is for another month")
    records = dict(benefits.records)
    if set(records) != set(worker_ids):
        raise InvalidRowError("the mappings must have the outcome's records")
    paid_own = {
        worker_ids[key]: record.worker_benefit
        for key, record in records.items()
    }
    paid: list[tuple[str, str, str, int]] = []
    undeclared: list[tuple[str, str]] = []
    for key, record in sorted(records.items()):
        worker, kind = worker_ids[key], record.kind.value
        if withheld[key] > (record.worker_benefit or 0):
            raise InvalidRowError("more is withheld than the worker is due")
        if record.worker_benefit is not None:
            dollars = g.whole_dollars(record.worker_benefit - withheld[key])
            paid.append((worker, worker, kind, 100 * dollars))
        for row in record.beneficiaries:
            person = row.beneficiary_id
            # An own benefit of $0 is declared too, and needs its record.
            own, held = row.own_benefit, paid_own.get(person)
            if own is not None and own != held:
                raise OwnRecordMissingError(
                    "no given record pays a person's own benefit"
                )
            if person == worker:
                raise InvalidRowError(
                    "worker_ids makes somebody a beneficiary on their own "
                    "record"
                )
            if own != held:
                undeclared.append((worker, person))
            cents = 100 * row.whole_dollar_auxiliary
            paid.append((person, worker, kind, cents))
    if undeclared:
        raise InvalidRowError(
            "a person's own benefit isn't declared beside one as a family "
            f"member or survivor in {benefit_month}: "
            + _listed(min(map(sorted, undeclared)))
        )
    if not isinstance(person_weights, Mapping) or set(person_weights) != {
        person for person, *_ in paid
    }:
        raise InvalidRowError(
            "person_weights must name exactly the people whom the outcome pays"
        )
    payments = tuple(Payment(*row, person_weights[row[0]]) for row in paid)
    return FamilyMonth(
        family_id, benefit_month, outcome.weight, payments, None
    )


def _typed(rows: Iterable, kind: type) -> tuple:
    rows = tuple(rows)
    if any(type(row) is not kind for row in rows):
        raise InvalidRowError(f"every row must be a {kind.__name__}")
    return rows


def _unique(keys: Iterable, what: str) -> None:
    keys = list(keys)
    if len(set(keys)) != len(keys):
        raise DuplicateRowError(f"{what} appears twice")


def _check_years(years: Iterable[int]) -> tuple[int, ...]:
    years = tuple(years)
    if not years or not all(map(_is_year, years)):
        raise YearsError("years must be integers, and at least one")
    if years != tuple(range(years[0], years[0] + len(years))):
        raise YearsError("years must be consecutive")
    if years[0] < FIRST_YEAR:
        raise YearsError(f"the table starts in {FIRST_YEAR}")
    return years


def _ordinal(month: g.YearMonth) -> int:
    return 12 * month.year + month.month - 1


def _listed(names: Iterable[str]) -> str:
    """Name two or more records in sorted order."""
    *others, last = sorted(names)
    return f"{', '.join(others)} and {last}"


def _check_families(
    rows: tuple[FamilyMonth, ...], years: tuple[int, ...]
) -> None:
    """Require one record a worker, one weight a person, one payment a month
    as a family member or survivor, an own benefit in that payment's family,
    no skipped month and whole years.

    Each rule sees all rows before the next one speaks, and names its first
    case in sorted order. So the same rows give the same message in any order.
    """
    _unique(
        ((row.family_id, _ordinal(row.benefit_month)) for row in rows),
        "a family's month",
    )
    for row in rows:
        _unique(
            ((p.worker_id, p.person_id) for p in row.payments),
            "a person on a worker's record",
        )
    months: dict[str, list[int]] = defaultdict(list)
    family_of: dict[tuple[g.YearMonth, str], str] = {}
    kind_of: dict[tuple[g.YearMonth, str], str] = {}
    weight_of: dict[str, Fraction] = {}
    # By month and person: the family that pays the own benefit, and the
    # families and records that pay one as a family member or survivor.
    own_family: dict[tuple[g.YearMonth, str], str] = {}
    as_family: dict[tuple[g.YearMonth, str], list[tuple[str, str]]] = (
        defaultdict(list)
    )
    two_families = two_kinds = two_weights = False
    for row in rows:
        family, month = row.family_id, row.benefit_month
        months[family].append(_ordinal(month))
        for payment in row.payments:
            worker, person = payment.worker_id, payment.person_id
            kind, weight = payment.record_kind, payment.weight
            two_families |= (
                family_of.setdefault((month, worker), family) != family
            )
            two_kinds |= kind_of.setdefault((month, worker), kind) != kind
            two_weights |= weight_of.setdefault(person, weight) != weight
            # The worker of a survivor record is dead, so nobody has an own
            # benefit there.
            if person == worker and kind != "survivor":
                own_family[month, person] = family
            else:
                as_family[month, person].append((family, worker))
    if two_families:
        raise DuplicateRowError("a worker's record appears in two families")
    if two_kinds:
        raise InvalidRowError("a worker's record has two kinds")
    if two_weights:
        raise InvalidRowError("a person has two weights")
    several = [key for key, held in as_family.items() if len(held) > 1]
    if several:
        month, person = min(several)
        raise InvalidRowError(
            "a person is paid as a family member or survivor on more than "
            f"one record in {month}: "
            + _listed(worker for _, worker in as_family[month, person])
        )
    apart = [
        key
        for key, ((family, _),) in as_family.items()
        if own_family.get(key, family) != family
    ]
    if apart:
        month, person = min(apart)
        ((_, worker),) = as_family[month, person]
        raise InvalidRowError(
            "a person's own benefit and one as a family member or survivor "
            f"stand in two families in {month}: " + _listed((person, worker))
        )
    for ordinals in months.values():
        if max(ordinals) - min(ordinals) + 1 != len(ordinals):
            raise FamilyGapError("a family skips a month")
    present = {month for ordinals in months.values() for month in ordinals}
    for year in years:
        # December of the year before to November.
        if not present.issuperset(range(12 * year - 1, 12 * year + 11)):
            raise YearsError(f"{year} lacks a benefit month")


def _coverage(
    rows: Iterable[tuple[Fraction, str | None]], year: int, block: str
) -> Coverage:
    """Count (weight, reason) rows; a reason marks a refusal."""
    rows = list(rows)
    weight = sum((w for w, _ in rows), Fraction())
    if not weight:
        raise YearsError(f"{year} has no {block} rows with weight")
    reasons: dict[str, list[Fraction]] = defaultdict(list)
    for w, reason in rows:
        if reason is not None:
            reasons[reason].append(w)
    refused = sum((sum(held) for held in reasons.values()), Fraction())
    return Coverage(
        rows=len(rows),
        weight=weight,
        refused_rows=sum(map(len, reasons.values())),
        refused_weight=refused,
        reasons=tuple(
            (reason, len(held), sum(held, Fraction()))
            for reason, held in sorted(reasons.items())
        ),
        refused_share=refused / weight,
    )


def _or_missing(
    totals: Mapping[str, Fraction], coverage: Coverage
) -> dict[str, Fraction | None]:
    """Give no amount where everybody with weight was refused."""
    if coverage.refused_weight == coverage.weight:
        return dict.fromkeys(totals)
    return dict(totals)


def _payments(
    rows: list[FamilyMonth], coverage: Coverage
) -> dict[str, Fraction | None]:
    by_kind = dict.fromkeys(_FUNDS, Fraction())
    for row in rows:
        for payment in row.payments:
            by_kind[payment.record_kind] += payment.weight * payment.cents
    by_fund = dict.fromkeys(("OASI", "DI"), Fraction())
    for kind, amount in by_kind.items():
        by_fund[paying_fund(kind)] += amount
    return _or_missing(
        {
            "paid_retirement": by_kind["retirement"],
            "paid_survivor": by_kind["survivor"],
            "paid_oasi": by_fund["OASI"],
            "paid_di": by_fund["DI"],
        },
        coverage,
    )


def _payroll(year: int, row: AnnualPayroll | None) -> dict[str, object]:
    """Split a year's contributions between the funds."""
    contributions = dict.fromkeys(
        (
            "contributions_employee",
            "contributions_employer",
            "contributions_self_employment",
            "contributions_oasi",
            "contributions_di",
        )
    )
    if row is None:
        return {
            **contributions,
            "earnings": None,
            "earnings_unresolved": None,
            "odd_year_carry_affected": None,
        }
    # A total of 0 beside earnings of unknown coverage says nothing.
    unknown = row.unresolved_earnings or row.unresolved_se_loss_magnitude
    if row.total_contributions or not unknown:
        disability = disability_share(year) * (
            row.oasdi_taxable_wages_person + row.oasdi_taxable_se_person
        )
        if disability > row.total_contributions:
            raise ProgramTableError(
                f"the payroll rates for {year} are below DI's share"
            )
        contributions = {
            "contributions_employee": row.employee_contributions,
            "contributions_employer": row.employer_contributions,
            "contributions_self_employment": (
                row.self_employment_contributions
            ),
            "contributions_oasi": row.total_contributions - disability,
            "contributions_di": disability,
        }
    return {
        **contributions,
        "earnings": row.total_earnings,
        "earnings_unresolved": row.unresolved_earnings,
        "odd_year_carry_affected": row.odd_year_carry_affected,
    }


def _tax(
    rows: list[UnitTax], coverage: Coverage
) -> dict[str, Fraction | None]:
    totals = dict.fromkeys(
        ("tax_oasi", "tax_di", "tax_fund_unresolved", "tax_hi"), Fraction()
    )
    for row in rows:
        if row.refusal is not None:
            continue
        if row.oasi_benefits and row.di_benefits:
            name = "tax_fund_unresolved"
        else:
            name = "tax_oasi" if row.oasi_benefits else "tax_di"
        totals[name] += row.weight * 100 * Fraction(row.split.oasdi)
        totals["tax_hi"] += row.weight * 100 * Fraction(row.split.hi)
    return _or_missing(totals, coverage)


def build_yearly_program_table(
    years: Iterable[int],
    *,
    family_months: Iterable[FamilyMonth],
    people: Iterable[PersonYear],
    refused_people: Iterable[RefusedPersonYear],
    payroll_parameters: Mapping[int, PayrollParameters],
    unit_taxes: Iterable[UnitTax],
) -> tuple[ProgramYear, ...]:
    """Return a row a year, in order, for consecutive years from 2013.

    Every year needs all twelve benefit months, and every block rows with
    weight. ``PayrollInputError`` passes through from the payroll rules.

    A person who's paid on an own record and, in the same month, on somebody
    else's needs both in one ``FamilyMonth``. Every key of
    ``payroll_parameters`` has to be an integer, also of an unused year.
    """
    years = _check_years(years)
    _whole_year_keys(payroll_parameters, "payroll_parameters")
    family_months = _typed(family_months, FamilyMonth)
    people = _typed(people, PersonYear)
    refused_people = _typed(refused_people, RefusedPersonYear)
    for person in people:
        # The payroll rules take an ID of spaces; no other row here does.
        _text(person.person_id, "person_id")
    unit_taxes = _typed(unit_taxes, UnitTax)
    families, answered, refused, units = (defaultdict(list) for _ in range(4))
    for held, rows in (
        (families, family_months),
        (answered, people),
        (refused, refused_people),
        (units, unit_taxes),
    ):
        for row in rows:
            year = (
                paid_year(row.benefit_month)
                if type(row) is FamilyMonth
                else row.year
            )
            held[year].append(row)
        if outside := held.keys() - set(years):
            raise YearsError(
                f"a row belongs to {min(outside)}, outside the table"
            )
    _unique(
        ((row.person_id, row.year) for row in (*people, *refused_people)),
        "a person's year",
    )
    _unique(((row.unit_id, row.year) for row in unit_taxes), "a unit's year")
    _check_families(family_months, years)

    payroll = {
        row.year: row
        for row in build_annual_payroll(people, payroll_parameters)
    }
    table = []
    for year in years:
        paid = _coverage(
            ((row.weight, row.refusal) for row in families[year]),
            year,
            "payment",
        )
        earned = _coverage(
            [
                *((row.weight, None) for row in answered[year]),
                *((row.weight, row.reason) for row in refused[year]),
            ],
            year,
            "payroll",
        )
        taxed = _coverage(
            ((row.weight, row.refusal) for row in units[year]), year, "tax"
        )
        table.append(
            ProgramYear(
                year=year,
                **_payments(families[year], paid),
                **_payroll(year, payroll.get(year)),
                **_tax(units[year], taxed),
                payment_coverage=paid,
                payroll_coverage=earned,
                tax_coverage=taxed,
            )
        )
    return tuple(table)
