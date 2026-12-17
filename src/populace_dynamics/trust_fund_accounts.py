"""Roll caller-supplied annual fund flows forward in exact cents.

Callers must choose an interest convention. The combined payable account
models hypothetical pooling; the separate accounts contain no transfers.
"""

import operator
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType
from typing import Literal

Fund = Literal["OASI", "DI", "OASDI_combined", "OASDI_separate"]
Path = Literal["scheduled", "payable"]
InterestConvention = Literal["opening_balance", "mid_year_flows"]
_FUNDS = ("OASI", "DI")
MONEY_FIELDS = (
    "opening_reserves",
    "noninterest_income",
    "interest",
    "scheduled_cost",
    "cost_paid",
    "shortfall",
    "closing_reserves",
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


@dataclass(frozen=True)
class AnnualFlow:
    """The caller supplies one fund's integer-cent flows for one year."""

    fund: Literal["OASI", "DI"]
    year: int
    noninterest_income: int
    scheduled_cost: int


@dataclass(frozen=True)
class AnnualRate:
    """The caller supplies the common exact rate for one year."""

    year: int
    rate: Fraction


@dataclass(frozen=True)
class AccountRow:
    """The engine records one year on one account's named path."""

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


def _run_path(fund, years, flows, reserve, rates, convention, path):
    rows = []
    opening = Fraction(reserve)
    for year in years:
        income, cost = (Fraction(value) for value in flows[year])
        rate = rates[year]
        if path == "scheduled":
            paid = cost
        elif convention == "opening_balance":
            paid = min(cost, opening * (1 + rate) + income)
        else:
            # Solve P = B + I + r(B + (I - P)/2) when funds run short.
            capacity = (opening * (1 + rate) + income * (1 + rate / 2)) / (
                1 + rate / 2
            )
            paid = min(cost, capacity)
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
) -> AccountResult:
    """Compute both paths without projecting flows, rounding, or reading files.

    Reject non-integer flows, reserves and years, and non-Fraction rates.
    Return rows by year, scheduled then payable, OASI then DI then combined.
    Report the sum of separate payable accounts in ``separate_payable``.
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
        if fund not in _FUNDS:
            raise InvalidFundError("flow fund must be OASI or DI")
        _integer(year, "flow year")
        for value in amounts:
            _integer(value, "flow amount")
            if value < 0:
                raise NegativeFlowError("flow amount is negative")
        if year in by_fund[fund]:
            raise DuplicateYearError("duplicate fund year")
        by_fund[fund][year] = amounts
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
            for column in range(2)
        )
        for year in years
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
