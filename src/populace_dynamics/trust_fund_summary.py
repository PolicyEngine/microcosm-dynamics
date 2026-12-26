"""Measure caller-supplied fund accounts in exact ratios and cents."""

import operator
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, fields
from fractions import Fraction
from typing import Literal

from populace_dynamics import trust_fund_accounts as accounts

DenominatorKind = Literal["taxable_payroll", "gdp"]


class SummaryInputError(ValueError):
    """The caller supplied an invalid summary input."""


class SummaryTypeError(SummaryInputError):
    """The caller supplied a value of the wrong type."""


class MissingDenominatorError(SummaryInputError):
    """The caller omitted a denominator year."""


class ExtraDenominatorError(SummaryInputError):
    """The caller supplied a denominator outside the accounts' range."""


class DuplicateDenominatorError(SummaryInputError):
    """The caller repeated a denominator year."""


class NonpositiveDenominatorError(SummaryInputError):
    """The caller supplied a zero or negative denominator."""


class InvalidDenominatorKindError(SummaryInputError):
    """The caller named an unknown denominator kind."""


class PeriodEndError(SummaryInputError):
    """The caller ended the period outside the accounts' range."""


class TargetFundsError(SummaryInputError):
    """The caller must supply targets for exactly OASI and DI."""


class NegativeTargetError(SummaryInputError):
    """The caller supplied a negative ending target."""


@dataclass(frozen=True)
class AnnualDenominator:
    """The caller supplies a common denominator in integer cents."""

    year: int
    amount: int


@dataclass(frozen=True)
class AnnualMeasures:
    """The module reports annual rates, balance and path ratios as shares."""

    fund: accounts.Fund
    year: int
    denominator_kind: DenominatorKind
    interest_convention: accounts.InterestConvention
    income_rate: Fraction
    cost_rate: Fraction
    annual_balance: Fraction
    scheduled_ratio: Fraction | None
    payable_ratio: Fraction | None


@dataclass(frozen=True)
class SeparatePayableRatio:
    """The module keeps the two funds' separate payable run distinct."""

    fund: Literal["OASDI_separate"]
    year: int
    denominator_kind: DenominatorKind
    interest_convention: accounts.InterestConvention
    payable_ratio: Fraction | None


@dataclass(frozen=True)
class PeriodMeasures:
    """The module reports exact cents, summarized rates and differences."""

    fund: accounts.Fund
    first_year: int
    last_year: int
    denominator_kind: DenominatorKind
    interest_convention: accounts.InterestConvention
    pv_income: Fraction
    pv_cost: Fraction
    pv_denominator: Fraction
    opening_reserves: Fraction
    target: Fraction
    pv_target: Fraction
    summarized_income_rate: Fraction
    summarized_cost_rate: Fraction
    adjusted_income_rate: Fraction
    adjusted_cost_rate: Fraction
    unadjusted_difference: Fraction
    adjusted_difference: Fraction


@dataclass(frozen=True)
class SummaryResult:
    """The module retains the accounts' full-range depletion years.

    ``account_result`` is the accounts run that every measure comes from. It
    shows what the payable path paid, its tax on benefits and its reserves.
    """

    annual: tuple[AnnualMeasures, ...]
    separate_payable: tuple[SeparatePayableRatio, ...]
    period: tuple[PeriodMeasures, ...]
    depletion_years: Mapping[str, int | None]
    account_result: accounts.AccountResult


def _integer(value: object, label: str) -> None:
    if type(value) is not int:
        raise SummaryTypeError(f"{label} must be a built-in int")


def _validate(years, denominators, kind, last_year, targets):
    _integer(last_year, "last year")
    if last_year not in years:
        raise PeriodEndError("last year must fall within the accounts")
    if type(kind) is not str:
        raise SummaryTypeError("denominator kind must be a built-in str")
    if kind not in ("taxable_payroll", "gdp"):
        raise InvalidDenominatorKindError("choose taxable_payroll or gdp")
    if any(type(key) is not str for key in targets):
        raise SummaryTypeError("target keys must be built-in strings")
    if set(targets) != {"OASI", "DI"}:
        raise TargetFundsError("supply targets for OASI and DI only")
    for amount in targets.values():
        _integer(amount, "target")
        if amount < 0:
            raise NegativeTargetError("targets must be nonnegative")

    amounts = {}
    for item in denominators:
        if type(item) is not AnnualDenominator:
            raise SummaryTypeError("supply AnnualDenominator records")
        _integer(item.year, "denominator year")
        _integer(item.amount, "denominator")
        if item.amount <= 0:
            raise NonpositiveDenominatorError("denominator must be positive")
        if item.year in amounts:
            raise DuplicateDenominatorError("duplicate denominator year")
        amounts[item.year] = item.amount
    if amounts.keys() - set(years):
        raise ExtraDenominatorError("unexpected denominator year")
    if set(years) - amounts.keys():
        raise MissingDenominatorError("missing denominator year")
    return amounts


def _ratio(row: accounts.AccountRow) -> Fraction | None:
    if row.scheduled_cost == 0:
        return None
    return row.opening_reserves / row.scheduled_cost


def _annual(scheduled, payable, denominator, kind, convention):
    income = scheduled.noninterest_income / denominator
    cost = scheduled.scheduled_cost / denominator
    return AnnualMeasures(
        scheduled.fund,
        scheduled.year,
        kind,
        convention,
        income,
        cost,
        income - cost,
        _ratio(scheduled),
        _ratio(payable),
    )


def _discounts(years, last_year, rates, convention):
    """Match the accounts' interest credits under this module's own timing."""
    by_year = {item.year: item.rate for item in rates}
    growth = Fraction(1)
    factors = {}
    for year in years:
        if year > last_year:
            break
        rate = by_year[year]
        # Match the accounts so fixed-width parts cannot overflow in products.
        rate = Fraction(
            operator.index(rate.numerator), operator.index(rate.denominator)
        )
        growth *= 1 + rate
        if convention == "opening_balance":
            factors[year] = 1 / growth
        else:
            factors[year] = (1 + rate / 2) / growth
    return factors, growth


def _period(rows, factors, growth, pv_denominator, target, kind, convention):
    first = rows[0]
    opening = first.opening_reserves
    pv_income = pv_cost = Fraction(0)
    for row in rows:
        factor = factors[row.year]
        pv_income += row.noninterest_income * factor
        pv_cost += row.scheduled_cost * factor
    pv_target = target / growth
    income = pv_income / pv_denominator
    cost = pv_cost / pv_denominator
    adjusted_income = (opening + pv_income) / pv_denominator
    adjusted_cost = (pv_cost + pv_target) / pv_denominator
    return PeriodMeasures(
        first.fund,
        first.year,
        rows[-1].year,
        kind,
        convention,
        pv_income,
        pv_cost,
        pv_denominator,
        opening,
        target,
        pv_target,
        income,
        cost,
        adjusted_income,
        adjusted_cost,
        income - cost,
        adjusted_income - adjusted_cost,
    )


def summarize_funds(
    flows: Iterable[accounts.AnnualFlow],
    *,
    opening_reserves: Mapping[str, int],
    interest_rates: Iterable[accounts.AnnualRate],
    interest_convention: accounts.InterestConvention,
    denominators: Iterable[AnnualDenominator],
    denominator_kind: DenominatorKind,
    last_year: int,
    targets: Mapping[str, int],
    paid_benefit_tax: accounts.PaidBenefitTax | None = None,
) -> SummaryResult:
    """Summarize one accounts run through the caller's inclusive last year.

    Under this module's own conventions, the period starts with the first
    account year and the caller gives ending targets in integer cents.
    Keep annual measures and depletion years for the entire input range.
    ``paid_benefit_tax`` goes to the accounts, which ask it for the tax on
    what is paid when a fund or the pooled account falls short. Without it a
    scheduled tax other than 0 stops such a year. A caller whose taxes can be
    negative always supplies it, since a sum of 0 can hide them.
    """
    if not isinstance(opening_reserves, Mapping) or not isinstance(
        targets, Mapping
    ):
        raise SummaryTypeError(
            "supply mappings for opening reserves and targets"
        )
    interest_convention = accounts._snapshot_name(interest_convention)
    reserves = {key: opening_reserves[key] for key in opening_reserves}
    ending = {key: targets[key] for key in targets}
    try:
        flow_rows = tuple(flows)
        rates = tuple(interest_rates)
        denominator_rows = tuple(denominators)
    except TypeError as error:
        raise SummaryTypeError("supply iterables of annual records") from error

    result = accounts.account_funds(
        flow_rows,
        opening_reserves=reserves,
        interest_rates=rates,
        interest_convention=interest_convention,
        paid_benefit_tax=paid_benefit_tax,
    )
    years = tuple(row.year for row in result.separate_payable)
    amounts = _validate(
        years, denominator_rows, denominator_kind, last_year, ending
    )
    ending["OASDI_combined"] = ending["OASI"] + ending["DI"]
    factors, growth = _discounts(years, last_year, rates, interest_convention)
    pv_denominator = sum(
        amounts[year] * factor for year, factor in factors.items()
    )

    payable = {
        (row.fund, row.year): row
        for row in result.rows
        if row.path == "payable"
    }
    annual = []
    period_rows = {fund: [] for fund in ("OASI", "DI", "OASDI_combined")}
    for row in result.rows:
        if row.path == "scheduled":
            annual.append(
                _annual(
                    row,
                    payable[row.fund, row.year],
                    amounts[row.year],
                    denominator_kind,
                    interest_convention,
                )
            )
            if row.year in factors:
                period_rows[row.fund].append(row)

    separate = tuple(
        SeparatePayableRatio(
            "OASDI_separate",
            row.year,
            denominator_kind,
            interest_convention,
            _ratio(row),
        )
        for row in result.separate_payable
    )
    period = tuple(
        _period(
            rows,
            factors,
            growth,
            pv_denominator,
            Fraction(ending[fund]),
            denominator_kind,
            interest_convention,
        )
        for fund, rows in period_rows.items()
    )
    return SummaryResult(
        tuple(annual), separate, period, result.depletion_years, result
    )


def rows_to_floats(
    rows: Iterable[AnnualMeasures | SeparatePayableRatio | PeriodMeasures],
) -> tuple[dict[str, str | int | float | None], ...]:
    """Report percentages and cents under this module's own naming convention.

    Keep labels, years and undefined ratios intact. Float conversion can
    lose precision or raise OverflowError. Apply no rounding.
    """
    money = {
        "pv_income",
        "pv_cost",
        "pv_denominator",
        "opening_reserves",
        "target",
        "pv_target",
    }
    reports = []
    for row in rows:
        report = {}
        for field in fields(row):
            name = field.name
            value = getattr(row, name)
            if name in money:
                report[name + "_cents"] = float(value)
            elif isinstance(value, Fraction) or value is None:
                report[name + "_percent"] = (
                    None if value is None else float(value * 100)
                )
            else:
                report[name] = value
        reports.append(report)
    return tuple(reports)
