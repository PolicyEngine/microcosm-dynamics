"""Roll caller-supplied annual fund flows forward in exact cents.

Callers must choose an interest convention. The combined payable account
models hypothetical pooling; the separate accounts contain no transfers.

Income tax on benefits follows what each path pays. The note to 42 U.S.C.
401 credits a fund with the tax due on "payments from such payor fund", so
benefits that aren't paid bring no tax. After a fund runs short, the caller's
``paid_benefit_tax`` works out the tax on the smaller payment. A caller whose
taxes can be negative always supplies it: a scheduled tax of 0 can be the sum
of parts that cancel out, and a smaller payment can bring tax all the same.
The part of the tax that the 1993 law gives to Hospital Insurance stays
outside.
"""

import math
import operator
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from fractions import Fraction
from functools import partial
from types import MappingProxyType
from typing import Literal

Fund = Literal["OASI", "DI", "OASDI_combined", "OASDI_separate"]
Path = Literal["scheduled", "payable"]
InterestConvention = Literal["opening_balance", "mid_year_flows"]
#: ``(fund, year, cost_paid) -> tax``, both amounts in whole cents: the tax
#: on benefits if only ``cost_paid`` of the year's scheduled cost is paid.
#: ``cost_paid`` is the payment rounded down to whole cents.
#: For the whole scheduled cost it has to return the scheduled tax.
#: ``fund`` is ``"OASI"``, ``"DI"`` or ``"OASDI_combined"``.
PaidBenefitTax = Callable[[str, int, int], int]
_FUNDS = ("OASI", "DI")
_MOST_TAX_ROUNDS = 100
MONEY_FIELDS = (
    "opening_reserves",
    "noninterest_income",
    "interest",
    "scheduled_cost",
    "cost_paid",
    "shortfall",
    "closing_reserves",
    "benefit_tax",
)


class AccountInputError(ValueError):
    """The caller supplied an invalid accounting input."""


class ExactValueError(AccountInputError):
    """The caller supplied a value of the wrong exact type."""


class NegativeFlowError(AccountInputError):
    """The caller supplied negative income or scheduled cost."""


class NegativeOpeningReservesError(AccountInputError):
    """The caller supplied negative opening reserves."""


class NegativeRateError(AccountInputError):
    """The caller supplied a negative interest rate."""


class DuplicateYearError(AccountInputError):
    """The caller repeated a year within a fund or the rate series."""


class YearGapError(AccountInputError):
    """The caller omitted a year inside a fund's range."""


class FundYearMismatchError(AccountInputError):
    """The two funds cover different years."""


class RateYearMismatchError(AccountInputError):
    """The rates do not cover exactly the funds' years."""


class InvalidFundError(AccountInputError):
    """The caller named a fund other than OASI or DI."""


class OpeningFundsError(AccountInputError):
    """The caller did not supply opening reserves for exactly both funds."""


class EmptyYearsError(AccountInputError):
    """The caller supplied no annual flows."""


class InvalidInterestConventionError(AccountInputError):
    """The caller named an unsupported interest convention."""


class PaidTaxMissingError(AccountInputError):
    """A taxed year falls short and the caller gave no paid_benefit_tax."""


class PaidTaxInvalidError(AccountInputError):
    """The caller's paid_benefit_tax returned an unusable tax."""


class PaidTaxUnsettledError(AccountInputError):
    """The tax on what is paid neither settled nor swapped in time."""


@dataclass(frozen=True)
class AnnualFlow:
    """The caller supplies one fund's integer-cent flows for one year.

    ``noninterest_income`` leaves out the income tax on benefits, which is
    ``benefit_tax``: the tax on the fund's scheduled benefits of the year.
    It can be negative, but not by more than ``noninterest_income``.
    """

    fund: Literal["OASI", "DI"]
    year: int
    noninterest_income: int
    scheduled_cost: int
    benefit_tax: int


@dataclass(frozen=True)
class AnnualRate:
    """The caller supplies the common exact rate for one year."""

    year: int
    rate: Fraction


@dataclass(frozen=True)
class AccountRow:
    """The engine records one year on one account's named path.

    ``noninterest_income`` is all income without interest, and so holds
    ``benefit_tax``: the tax on benefits that this path really used.
    """

    fund: Fund
    year: int
    path: Path
    opening_reserves: Fraction
    noninterest_income: Fraction
    interest: Fraction
    scheduled_cost: Fraction
    cost_paid: Fraction
    shortfall: Fraction
    closing_reserves: Fraction
    benefit_tax: Fraction


@dataclass(frozen=True)
class AccountResult:
    """The engine returns immutable rows and payable depletion years."""

    rows: tuple[AccountRow, ...]
    separate_payable: tuple[AccountRow, ...]
    depletion_years: Mapping[str, int | None]


def _integer(value: object, label: str) -> None:
    if type(value) is not int:
        raise ExactValueError(f"{label} must be a built-in int")


def _snapshot_name(value: object) -> str | None:
    """Keep the text without retaining a subclass's comparison methods."""
    return str.__str__(value) if isinstance(value, str) else None


def _capacity(opening, income, rate, convention):
    """The most that a year's cost can be paid, down to reserves of 0."""
    if convention == "opening_balance":
        return opening * (1 + rate) + income
    # Solve P = B + I + r(B + (I - P)/2) when funds run short.
    return (opening * (1 + rate) + income * (1 + rate / 2)) / (1 + rate / 2)


def _paid_and_tax(fund, year, amounts, taxed, tax_on, capacity):
    """What a payable path pays in a year, and the tax that belongs to it.

    ``capacity`` maps the year's income to the most that can be paid. The
    tax lowers with the payment, and the payment with the tax, so both are
    worked out in turn until the tax repeats.
    """
    other, cost, tax = amounts
    paid = capacity(Fraction(other + tax))
    if paid >= cost:
        return Fraction(cost), tax
    if tax_on is None:
        if taxed:
            raise PaidTaxMissingError(
                f"{fund} falls short in {year}: supply paid_benefit_tax"
            )
        return paid, tax
    before = None
    for _ in range(_MOST_TAX_ROUNDS):
        after = tax_on(fund, year, math.floor(paid))
        if type(after) is not int:
            raise PaidTaxInvalidError(
                f"paid_benefit_tax must return a built-in int for {fund} "
                f"in {year}"
            )
        # Look before two swapping values are settled: the smaller payment
        # would hide what the function said about the full one.
        if paid == cost and after != amounts[2]:
            raise PaidTaxInvalidError(
                f"paid_benefit_tax for {fund} in {year} disagrees with the "
                "tax on scheduled benefits"
            )
        if other + after < 0:
            raise NegativeFlowError(
                f"tax on paid benefits exceeds income of {fund} in {year}"
            )
        next_paid = min(Fraction(cost), capacity(Fraction(other + after)))
        if after == tax or after == before:
            # The tax repeats, or swaps between two values: a cent's
            # rounding can do that when it falls as the payment rises. Then
            # the smaller payment holds, with the tax that belongs to it,
            # and the difference stays in the fund.
            if next_paid < paid:
                paid, after = next_paid, tax
            return paid, after
        before, tax, paid = tax, after, next_paid
    raise PaidTaxUnsettledError(
        f"the tax on paid benefits of {fund} in {year} did not settle in "
        f"{_MOST_TAX_ROUNDS} rounds"
    )


def _run_path(
    fund, years, flows, reserve, rates, convention, path, taxed, tax_on
):
    rows = []
    opening = Fraction(reserve)
    for year in years:
        rate = rates[year]
        other, scheduled_cost, tax = flows[year]
        cost = Fraction(scheduled_cost)
        if path == "scheduled":
            paid = cost
        else:
            paid, tax = _paid_and_tax(
                fund,
                year,
                flows[year],
                year in taxed,
                tax_on,
                partial(_capacity, opening, rate=rate, convention=convention),
            )
        income = Fraction(other + tax)
        base = opening
        if convention == "mid_year_flows":
            base += (income - paid) / 2
        interest = rate * base
        closing = opening + income + interest - paid
        rows.append(
            AccountRow(
                fund,
                year,
                path,
                opening,
                income,
                interest,
                cost,
                paid,
                cost - paid,
                closing,
                Fraction(tax),
            )
        )
        opening = closing
    return tuple(rows)


def _sum_rows(left: AccountRow, right: AccountRow, fund: Fund) -> AccountRow:
    return AccountRow(
        fund,
        left.year,
        left.path,
        **{
            field: getattr(left, field) + getattr(right, field)
            for field in MONEY_FIELDS
        },
    )


def account_funds(
    flows: Iterable[AnnualFlow],
    *,
    opening_reserves: Mapping[str, int],
    interest_rates: Iterable[AnnualRate],
    interest_convention: InterestConvention,
    paid_benefit_tax: PaidBenefitTax | None = None,
) -> AccountResult:
    """Compute both paths without projecting flows or reading files.

    Account amounts retain exact fractions. The tax function receives the
    payment rounded down to whole cents.

    Reject non-integer flows, reserves and years, and non-Fraction rates.
    Return rows by year, scheduled then payable, OASI then DI then combined.
    Report the sum of separate payable accounts in ``separate_payable``.

    The scheduled path takes the tax on scheduled benefits. The payable path
    takes the same while it pays in full. In a year that falls short it asks
    ``paid_benefit_tax`` for the tax on what is paid, once per round and per
    account, also when the scheduled tax is 0. Without the function it
    refuses to go on, unless the scheduled tax is 0 in every fund of the
    account. It then counts no tax on what is paid.
    """
    interest_convention = _snapshot_name(interest_convention)
    if interest_convention not in ("opening_balance", "mid_year_flows"):
        raise InvalidInterestConventionError("choose a supported convention")
    openings = tuple(
        (_snapshot_name(fund), value)
        for fund, value in opening_reserves.items()
    )
    opening_reserves = dict(openings)
    if len(openings) != len(_FUNDS) or set(opening_reserves) != set(_FUNDS):
        raise OpeningFundsError("supply opening reserves for OASI and DI")
    for value in opening_reserves.values():
        _integer(value, "opening reserves")
        if value < 0:
            raise NegativeOpeningReservesError("opening reserves are negative")
    by_fund = {fund: {} for fund in _FUNDS}
    for flow in flows:
        if type(flow) is not AnnualFlow:
            raise ExactValueError("flows must contain AnnualFlow records")
        fund, year = _snapshot_name(flow.fund), flow.year
        amounts = (flow.noninterest_income, flow.scheduled_cost)
        tax = flow.benefit_tax
        if fund not in _FUNDS:
            raise InvalidFundError("flow fund must be OASI or DI")
        _integer(year, "flow year")
        for value in amounts:
            _integer(value, "flow amount")
            if value < 0:
                raise NegativeFlowError("flow amount is negative")
        _integer(tax, "benefit tax")
        if amounts[0] + tax < 0:
            raise NegativeFlowError("income with benefit tax is negative")
        if year in by_fund[fund]:
            raise DuplicateYearError("duplicate fund year")
        by_fund[fund][year] = (*amounts, tax)
    if not any(by_fund.values()):
        raise EmptyYearsError("supply a nonempty annual range")
    years = tuple(sorted(by_fund["OASI"]))
    if years != tuple(sorted(by_fund["DI"])):
        raise FundYearMismatchError("funds cover different years")
    if any(
        right != left + 1
        for left, right in zip(years, years[1:], strict=False)
    ):
        raise YearGapError("fund years must be contiguous")
    rates = {}
    for item in interest_rates:
        if type(item) is not AnnualRate:
            raise ExactValueError("rates must contain AnnualRate records")
        year, rate = item.year, item.rate
        _integer(year, "rate year")
        if type(rate) is not Fraction:
            raise ExactValueError("rate must be a Fraction")
        # A NumPy integer inside a Fraction keeps fixed-width arithmetic.
        rate = Fraction(
            operator.index(rate.numerator), operator.index(rate.denominator)
        )
        if rate < 0:
            raise NegativeRateError("rate is negative")
        if year in rates:
            raise DuplicateYearError("duplicate rate year")
        rates[year] = rate
    if set(rates) != set(years):
        raise RateYearMismatchError("rates must cover exactly the fund years")
    combined = {
        year: tuple(
            sum(by_fund[fund][year][column] for fund in _FUNDS)
            for column in range(3)
        )
        for year in years
    }
    taxed = {
        fund: {year for year in years if by_fund[fund][year][2]}
        for fund in _FUNDS
    }
    paths = {}
    for path in ("scheduled", "payable"):
        for fund in _FUNDS:
            paths[fund, path] = _run_path(
                fund,
                years,
                by_fund[fund],
                opening_reserves[fund],
                rates,
                interest_convention,
                path,
                taxed[fund],
                paid_benefit_tax,
            )
        if path == "scheduled":
            paths["OASDI_combined", path] = tuple(
                _sum_rows(left, right, "OASDI_combined")
                for left, right in zip(
                    paths["OASI", path], paths["DI", path], strict=True
                )
            )
        else:
            paths["OASDI_combined", path] = _run_path(
                "OASDI_combined",
                years,
                combined,
                sum(opening_reserves.values()),
                rates,
                interest_convention,
                path,
                taxed["OASI"] | taxed["DI"],
                paid_benefit_tax,
            )
    separate = tuple(
        _sum_rows(left, right, "OASDI_separate")
        for left, right in zip(
            paths["OASI", "payable"], paths["DI", "payable"], strict=True
        )
    )
    depletion = {
        fund: next(
            (
                row.year
                for row in paths[fund, "payable"]
                if row.cost_paid < row.scheduled_cost
            ),
            None,
        )
        for fund in (*_FUNDS, "OASDI_combined")
    }
    return AccountResult(
        tuple(
            paths[fund, path][index]
            for index in range(len(years))
            for path in ("scheduled", "payable")
            for fund in (*_FUNDS, "OASDI_combined")
        ),
        separate,
        MappingProxyType(depletion),
    )


def rows_to_floats(
    rows: Iterable[AccountRow],
) -> tuple[dict[str, str | int | float], ...]:
    """Convert exact cents to float cents only at this reporting boundary.

    Preserve fund, year and path. Python's float conversion can lose precision
    or raise OverflowError for an amount outside its range; apply no rounding.
    """
    return tuple(
        {
            "fund": row.fund,
            "year": row.year,
            "path": row.path,
            **{field: float(getattr(row, field)) for field in MONEY_FIELDS},
        }
        for row in rows
    )
