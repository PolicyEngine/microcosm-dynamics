"""Compute exact OASDI payroll from caller-classified earnings components."""

from __future__ import annotations

import operator
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, fields
from fractions import Fraction
from itertools import product
from math import prod
from typing import Literal

Status = Literal[
    "covered_wage", "covered_self_employment", "noncovered", "unresolved"
]
SelfEmploymentUnit = Literal["ordinary", "church_employee"]
STATUSES: tuple[Status, ...] = (
    "covered_wage",
    "covered_self_employment",
    "noncovered",
    "unresolved",
)
PROBABILITY_DENOMINATOR = 2**20
_UNITS = ("ordinary", "church_employee")


class PayrollInputError(ValueError):
    """The caller supplied an inconsistent or unsupported payroll input."""


class NegativeCoveredWageError(PayrollInputError):
    """The caller assigned covered-wage probability to a loss."""


class NoWeightError(PayrollInputError):
    """All weights of a year are 0, so every share would be undefined."""


class ChurchEmployeeLossError(PayrollInputError):
    """The caller supplied a deduction against gross church employee income."""


def _integer(value: int, name: str, *, signed: bool = False) -> None:
    if type(value) is not int:
        raise PayrollInputError(f"{name} must be an integer")
    lower = -(2**63) if signed else 0
    if not lower <= value < 2**63:
        raise PayrollInputError(f"{name} must fit the permitted int64 range")


def _rational(value: int | Fraction, name: str) -> Fraction:
    if type(value) not in (int, Fraction):
        raise PayrollInputError(f"{name} must be an int or Fraction")
    # Fraction(value) can preserve fixed-width integer arithmetic.
    return Fraction(
        operator.index(value.numerator), operator.index(value.denominator)
    )


def _text(value: object, name: str, allowed: tuple[str, ...] = ()) -> str:
    # A proxy can pass isinstance by overriding __class__.
    if not issubclass(type(value), str):
        raise PayrollInputError(f"{name} must be a string")
    text = str.__str__(value)
    if allowed and text not in allowed:
        raise PayrollInputError(f"unknown {name}")
    return text


def _require_type(value: object, expected: type) -> None:
    if type(value) is not expected:
        raise PayrollInputError(f"expected {expected.__name__}")


@dataclass(frozen=True)
class StatusProbabilities:
    """The caller supplies four integer numerators on the 2**20 grid."""

    covered_wage: int
    covered_self_employment: int
    noncovered: int
    unresolved: int

    def __post_init__(self) -> None:
        for status in STATUSES:
            _integer(getattr(self, status), status)
        if sum(getattr(self, status) for status in STATUSES) != (
            PROBABILITY_DENOMINATOR
        ):
            raise PayrollInputError("status numerators must sum to 2**20")

    def probability(self, status: Status) -> Fraction:
        """Return one exact marginal probability."""
        status = _text(status, "coverage status", STATUSES)
        return Fraction(getattr(self, status), PROBABILITY_DENOMINATOR)


@dataclass(frozen=True)
class EarningsComponent:
    """The caller supplies signed cents and the statutory aggregation unit."""

    amount_cents: int
    probabilities: StatusProbabilities
    se_unit: SelfEmploymentUnit

    def __post_init__(self) -> None:
        _integer(self.amount_cents, "amount_cents", signed=True)
        _require_type(self.probabilities, StatusProbabilities)
        unit = _text(self.se_unit, "statutory self-employment unit", _UNITS)
        object.__setattr__(self, "se_unit", unit)
        if self.amount_cents < 0:
            if self.probabilities.covered_wage:
                raise NegativeCoveredWageError(
                    "a loss cannot be covered wages"
                )
            # 26 U.S.C. 1402(j)(1): church employee income is gross income.
            if self.se_unit == "church_employee" and (
                self.probabilities.covered_self_employment
            ):
                raise ChurchEmployeeLossError("church income admits no loss")


@dataclass(frozen=True)
class JointOutcome:
    """The caller assigns one status per component and an exact probability."""

    statuses: tuple[Status, ...]
    probability: Fraction

    def __post_init__(self) -> None:
        if type(self.statuses) is not tuple:
            raise PayrollInputError(
                "statuses must be a tuple of known statuses"
            )
        statuses = tuple(
            _text(status, "coverage status", STATUSES)
            for status in self.statuses
        )
        object.__setattr__(self, "statuses", statuses)
        probability = _rational(self.probability, "outcome probability")
        if not 0 <= probability <= 1:
            raise PayrollInputError("outcome probability must lie in [0, 1]")
        object.__setattr__(self, "probability", probability)


def independent_joint_outcomes(
    components: tuple[EarningsComponent, ...],
) -> tuple[JointOutcome, ...]:
    """Enumerate independent components for invented data and tests only."""
    choices = []
    for component in components:
        _require_type(component, EarningsComponent)
        choices.append(
            tuple(
                (status, component.probabilities.probability(status))
                for status in STATUSES
                if component.probabilities.probability(status)
            )
        )
    return tuple(
        JointOutcome(
            tuple(status for status, _ in choice),
            prod(
                (probability for _, probability in choice), start=Fraction(1)
            ),
        )
        for choice in product(*choices)
    )


@dataclass(frozen=True)
class PayrollParameters:
    """The caller supplies each year's cap, rates and thresholds explicitly."""

    taxable_maximum_cents: int
    employee_rate: Fraction
    employer_rate: Fraction
    self_employment_rate: Fraction
    net_earnings_tax_rate: Fraction
    se_threshold_cents: int
    church_threshold_cents: int

    def __post_init__(self) -> None:
        for name in (
            "taxable_maximum_cents",
            "se_threshold_cents",
            "church_threshold_cents",
        ):
            _integer(getattr(self, name), name)
        for name in (
            "employee_rate",
            "employer_rate",
            "self_employment_rate",
            "net_earnings_tax_rate",
        ):
            rate = _rational(getattr(self, name), name)
            if not 0 <= rate <= 1:
                raise PayrollInputError(f"{name} must lie in [0, 1]")
            object.__setattr__(self, name, rate)


@dataclass(frozen=True)
class PersonYear:
    """The caller supplies a complete joint law that agrees with marginals.

    A person of weight 0 keeps a row and adds nothing to a weighted sum.
    """

    person_id: str
    year: int
    weight: Fraction
    components: tuple[EarningsComponent, ...]
    outcomes: tuple[JointOutcome, ...]
    odd_year_carry_affected: bool

    def __post_init__(self) -> None:
        person_id = _text(self.person_id, "person_id")
        if not person_id:
            raise PayrollInputError("person_id must be a nonempty string")
        object.__setattr__(self, "person_id", person_id)
        _integer(self.year, "year")
        weight = _rational(self.weight, "weight")
        if weight < 0:
            raise PayrollInputError("weight must not be negative")
        object.__setattr__(self, "weight", weight)
        if type(self.odd_year_carry_affected) is not bool:
            raise PayrollInputError("odd_year_carry_affected must be bool")
        if (
            type(self.components) is not tuple
            or type(self.outcomes) is not tuple
        ):
            raise PayrollInputError("components and outcomes must be tuples")
        for component in self.components:
            _require_type(component, EarningsComponent)
        for outcome in self.outcomes:
            _require_type(outcome, JointOutcome)
        if sum((out.probability for out in self.outcomes), Fraction()) != 1:
            raise PayrollInputError(
                "joint probabilities must sum to one exactly"
            )
        if any(
            len(out.statuses) != len(self.components) for out in self.outcomes
        ):
            raise PayrollInputError("each outcome must assign every component")
        for index, component in enumerate(self.components):
            for status in STATUSES:
                marginal = sum(
                    (
                        out.probability
                        for out in self.outcomes
                        if out.statuses[index] == status
                    ),
                    Fraction(),
                )
                if marginal != component.probabilities.probability(status):
                    raise PayrollInputError(
                        "joint law disagrees with marginals"
                    )


@dataclass(frozen=True)
class PayrollAmounts:
    """Store exact cents; signed status totals include their reported losses."""

    total_earnings: Fraction
    covered_employee_wages_uncapped: Fraction
    covered_se_gains_pre_loss: Fraction
    covered_se_loss_magnitude: Fraction
    covered_se_net_earnings_pre_seca: Fraction
    covered_seca_base_uncapped: Fraction
    noncovered_earnings: Fraction
    noncovered_se_loss_magnitude: Fraction
    unresolved_earnings: Fraction
    unresolved_se_loss_magnitude: Fraction
    oasdi_taxable_wages_person: Fraction
    oasdi_taxable_se_person: Fraction
    oasdi_person_taxable_payroll: Fraction
    employee_contributions: Fraction
    employer_contributions: Fraction
    combined_contributions: Fraction
    self_employment_contributions: Fraction
    total_contributions: Fraction


@dataclass(frozen=True)
class PersonPayroll(PayrollAmounts):
    """Store exact person-year expectations, including an earner probability."""

    person_id: str
    year: int
    weight: Fraction
    covered_earner_probability: Fraction
    odd_year_carry_affected: bool


@dataclass(frozen=True)
class AnnualPayroll(PayrollAmounts):
    """Store weighted exact cents and expected covered-earner counts by year."""

    year: int
    unweighted_person_year_count: int
    weighted_person_year_count: Fraction
    unweighted_covered_earner_count: Fraction
    weighted_covered_earner_count: Fraction
    odd_year_carry_affected: bool

    @property
    def weighted_taxable_payroll(self) -> Fraction:
        """Return weighted taxable payroll in cents before reporting."""
        return self.oasdi_person_taxable_payroll


_MONEY_FIELDS = tuple(field.name for field in fields(PayrollAmounts))


def _outcome_amounts(
    components: tuple[EarningsComponent, ...],
    outcome: JointOutcome,
    parameters: PayrollParameters,
) -> tuple[PayrollAmounts, bool]:
    values = dict.fromkeys(_MONEY_FIELDS, Fraction())
    unit_totals = dict.fromkeys(_UNITS, 0)
    for component, status in zip(components, outcome.statuses, strict=True):
        amount = component.amount_cents
        values["total_earnings"] += amount
        if status == "covered_wage":
            values["covered_employee_wages_uncapped"] += amount
        elif status == "covered_self_employment":
            channel = (
                "covered_se_gains_pre_loss"
                if amount >= 0
                else "covered_se_loss_magnitude"
            )
            values[channel] += abs(amount)
            unit_totals[component.se_unit] += amount
        else:
            values[f"{status}_earnings"] += amount
            if amount < 0:
                values[f"{status}_se_loss_magnitude"] -= amount
    values["covered_se_net_earnings_pre_seca"] = (
        values["covered_se_gains_pre_loss"]
        - values["covered_se_loss_magnitude"]
    )
    # 26 U.S.C. 1402(a)(12): deduct half the supplied basic OASDI + HI rate.
    factor = 1 - parameters.net_earnings_tax_rate / 2
    for unit, net in unit_totals.items():
        # 1402(j)(1)–(3): aggregate church gross income separately; the
        # (a)(12) deduction still applies before its separate (b)(2) floor.
        base = max(Fraction(), net * factor)
        threshold = (
            parameters.church_threshold_cents
            if unit == "church_employee"
            else parameters.se_threshold_cents
        )
        # 1402(b)(2): exclude amounts strictly below the threshold.
        if base >= threshold:
            values["covered_seca_base_uncapped"] += base
    wages = values["covered_employee_wages_uncapped"]
    # 3121(a)(1), consolidated-person convention; 1402(b)(1), wage first.
    taxable_wages = min(wages, parameters.taxable_maximum_cents)
    taxable_se = min(
        values["covered_seca_base_uncapped"],
        max(0, parameters.taxable_maximum_cents - taxable_wages),
    )
    values["oasdi_taxable_wages_person"] = taxable_wages
    values["oasdi_taxable_se_person"] = taxable_se
    values["oasdi_person_taxable_payroll"] = taxable_wages + taxable_se
    # 3101(a), 3111(a), 1401(a): keep each contribution leg separate.
    employee = taxable_wages * parameters.employee_rate
    employer = taxable_wages * parameters.employer_rate
    self_employment = taxable_se * parameters.self_employment_rate
    values["employee_contributions"] = employee
    values["employer_contributions"] = employer
    values["combined_contributions"] = employee + employer
    values["self_employment_contributions"] = self_employment
    values["total_contributions"] = employee + employer + self_employment
    return PayrollAmounts(**values), bool(
        wages > 0 or values["covered_seca_base_uncapped"] > 0
    )


def compute_person_year(
    person: PersonYear, parameters: PayrollParameters
) -> PersonPayroll:
    """Apply statutory arithmetic inside each outcome, then take expectations."""
    _require_type(person, PersonYear)
    _require_type(parameters, PayrollParameters)
    expected = dict.fromkeys(_MONEY_FIELDS, Fraction())
    earner_probability = Fraction()
    for outcome in person.outcomes:
        if not outcome.probability:
            continue
        amounts, earner = _outcome_amounts(
            person.components, outcome, parameters
        )
        for name in _MONEY_FIELDS:
            expected[name] += getattr(amounts, name) * outcome.probability
        earner_probability += earner * outcome.probability
    return PersonPayroll(
        **expected,
        person_id=person.person_id,
        year=person.year,
        weight=person.weight,
        covered_earner_probability=earner_probability,
        odd_year_carry_affected=person.odd_year_carry_affected,
    )


def build_annual_payroll(
    people: Iterable[PersonYear],
    parameters_by_year: Mapping[int, PayrollParameters],
) -> tuple[AnnualPayroll, ...]:
    """Weight person-year expectations and return rows in ascending year order."""
    by_year: dict[int, list[PersonYear]] = {}
    seen = set()
    for person in people:
        _require_type(person, PersonYear)
        key = (person.person_id, person.year)
        if key in seen:
            raise PayrollInputError("duplicate person-year")
        seen.add(key)
        by_year.setdefault(person.year, []).append(person)
    missing_years = sorted(by_year.keys() - parameters_by_year.keys())
    if missing_years:
        raise PayrollInputError(
            f"missing parameters for years {missing_years}"
        )
    annual = []
    for year, group in sorted(by_year.items()):
        parameters = parameters_by_year[year]
        if not any(person.weight for person in group):
            raise NoWeightError(f"all weights in {year} are 0")
        rows = [compute_person_year(person, parameters) for person in group]
        amounts = {
            name: sum(
                (getattr(row, name) * row.weight for row in rows), Fraction()
            )
            for name in _MONEY_FIELDS
        }
        annual.append(
            AnnualPayroll(
                **amounts,
                year=year,
                unweighted_person_year_count=len(rows),
                weighted_person_year_count=sum(
                    (row.weight for row in rows), Fraction()
                ),
                unweighted_covered_earner_count=sum(
                    (row.covered_earner_probability for row in rows),
                    Fraction(),
                ),
                weighted_covered_earner_count=sum(
                    (
                        row.weight * row.covered_earner_probability
                        for row in rows
                    ),
                    Fraction(),
                ),
                odd_year_carry_affected=any(
                    row.odd_year_carry_affected for row in rows
                ),
            )
        )
    return tuple(annual)


def report_payroll(row: PersonPayroll | AnnualPayroll) -> dict[str, object]:
    """Convert exact cents to dollar binary64 once, rounding nearest, ties even.

    The reporter also converts rational weights, counts and probabilities to
    binary64. It preserves identifiers, integer counts, years and booleans.
    """
    result: dict[str, object] = {}
    for field in fields(row):
        value = getattr(row, field.name)
        if field.name in _MONEY_FIELDS:
            value = float(value / 100)
        elif isinstance(value, Fraction):
            value = float(value)
        result[field.name] = value
    if isinstance(row, AnnualPayroll):
        result["weighted_taxable_payroll"] = float(
            row.weighted_taxable_payroll / 100
        )
    return result
