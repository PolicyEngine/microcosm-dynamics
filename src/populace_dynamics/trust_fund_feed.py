"""Feed yearly program totals into the OASI and DI trust fund accounts.

Flows are exact sums of one calendar year in cents of that year's dollars.
Totals cover answered rows only and are never scaled up. Tax on the benefits
of units that both funds pay has no fund: Pub. L. 98-21, section
121(e)(1)(A), gives each payor fund the tax on its own payments, but no rule
divides one unit's tax. So there are two runs: one gives all of it to OASI,
the other all of it to DI. The rule is ``UNRESOLVED_TAX_RULE``, and both
tables name it. The two runs bracket the answer only if no such unit's tax is
negative, which the yearly sum can't show.

The tax on benefits goes into the accounts by itself, because a fund that
runs short gets tax only on what it pays. The caller's ``paid_benefit_tax``
works that tax out. The pooled account pays from both funds at once, so its
tax can't depend on the run: the feed asks for both runs and compares. The
tax for Hospital Insurance stays outside.

The tables show the share of refused weight. The feed sets no limit on it:
that belongs to the script of the whole run.
"""

from __future__ import annotations

import operator
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from fractions import Fraction
from numbers import Real
from typing import Any, Literal

import pandas as pd

from populace_dynamics import trust_fund_accounts as accounts
from populace_dynamics import trust_fund_summary as summary
from populace_dynamics.covered_payroll import AnnualPayroll

#: ``(unresolved_to, fund, year, cost_paid) -> tax``. The last three and the
#: tax are those of ``trust_fund_accounts.PaidBenefitTax``, in whole cents.
#: ``unresolved_to`` says which fund has the unresolved tax in this run: the
#: two runs start from different taxes, so one answer can't serve both. For
#: the whole cost the function gives the ``benefit_tax`` that ``annual_flows``
#: gives for that run. For the pooled account ("OASDI_combined") its answers
#: for the two runs may differ by a cent of rounding, but not by more.
PaidTaxInRun = Callable[[str, str, int, int], int]
#: Each run gives one fund all the tax of the units that both funds pay.
UNRESOLVED_TAX_RULE = "all_unresolved_tax_to_one_fund"
_FUNDS = ("OASI", "DI")
_POOLED = "OASDI_combined"
_MOST_POOLED_GAP = 1
_TABLE_AMOUNTS = (
    "paid_oasi",
    "paid_di",
    "contributions_oasi",
    "contributions_di",
    "tax_oasi",
    "tax_di",
    "tax_fund_unresolved",
    "tax_hi",
    "earnings",
    "earnings_unresolved",
)
_COVERAGES = ("payment_coverage", "payroll_coverage", "tax_coverage")
_OUTSIDE_AMOUNTS = (
    "administrative_cost",
    "railroad_exchange",
    "other_cost",
    "other_income",
)


class AccountsFeedError(ValueError):
    """The caller supplied yearly totals that the accounts can't take."""


class UnknownAmountError(AccountsFeedError):
    """The table holds an amount that it doesn't know."""


class TableFieldError(AccountsFeedError):
    """A table row lacks a field or holds a value of the wrong kind."""


class YearMismatchError(AccountsFeedError):
    """The table, the payroll and the outside amounts differ in years."""


class FundNameError(AccountsFeedError):
    """The caller named a fund other than OASI or DI."""


class PayrollMismatchError(AccountsFeedError):
    """The payroll doesn't describe the table's contributions or earnings."""


class OutsideAmountError(AccountsFeedError):
    """An outside amount is missing, inexact, negative or has no source."""


class NegativeTotalError(AccountsFeedError):
    """A fund's income or cost for one year is below 0."""


class RateUnitError(AccountsFeedError):
    """An interest rate is above 1, so it may be in percent."""


class PooledTaxMismatchError(AccountsFeedError):
    """The pooled account's tax depends on the run by more than a cent."""


@dataclass(frozen=True)
class OutsideAmounts:
    """The caller supplies one fund's flows from outside the model.

    Amounts are integer cents. The railroad exchange (45 U.S.C. 231f(c)(2))
    is positive if the fund pays. Vocational rehabilitation and lump-sum
    death payments go into ``other_cost``; general fund reimbursements and
    nonresidents' tax go into ``other_income``, and interest never does.
    ``source`` says where the four amounts come from, and why one is 0.
    """

    fund: Literal["OASI", "DI"]
    year: int
    administrative_cost: int
    railroad_exchange: int
    other_cost: int
    other_income: int
    source: str


@dataclass(frozen=True)
class FeedYear:
    """One year's exact cents before rounding, with what stays unanswered.

    Both incomes hold their fund's own tax on benefits, which ``tax_oasi``
    and ``tax_di`` show again, and leave out ``tax_fund_unresolved``.
    ``tax_hi`` belongs to Hospital Insurance and enters neither account.
    ``sources`` gives OASI's source, then DI's.
    """

    year: int
    income_oasi: Fraction
    income_di: Fraction
    cost_oasi: Fraction
    cost_di: Fraction
    tax_oasi: Fraction
    tax_di: Fraction
    tax_fund_unresolved: Fraction
    tax_hi: Fraction
    taxable_payroll: Fraction
    earnings_unresolved: Fraction
    losses_unresolved: Fraction
    payment_coverage: Any
    payroll_coverage: Any
    tax_coverage: Any
    odd_year_carry_affected: bool
    sources: tuple[str, str]
    complete: bool
    complete_so_far: bool


@dataclass(frozen=True)
class AssignedRun:
    """The accounts and their summary for one fund's unresolved tax."""

    accounts: accounts.AccountResult
    summary: summary.SummaryResult


@dataclass(frozen=True)
class AccountsRun:
    """The years, then the run for each fund that may get the tax."""

    years: tuple[FeedYear, ...]
    to_oasi: AssignedRun
    to_di: AssignedRun


def _exact(value: object, label: str, error: type[AccountsFeedError]):
    if type(value) not in (int, Fraction):
        raise error(f"{label} must be an int or a Fraction")
    # A NumPy integer inside a Fraction keeps fixed-width arithmetic.
    return Fraction(
        operator.index(value.numerator), operator.index(value.denominator)
    )


def _field(record: object, name: str, label: object) -> Any:
    try:
        return getattr(record, name)
    except AttributeError:
        raise TableFieldError(f"{label}: the table lacks {name}") from None


def _year(value: object, source: str, error: type[AccountsFeedError]) -> int:
    if type(value) is not int:
        raise error(f"{source}: a year must be a built-in int, not {value!r}")
    return value


def _check_coverage(row: object, name: str, year: int) -> bool:
    """Check one coverage and return whether it refuses nothing."""
    coverage = _field(row, name, year)
    refused = _field(coverage, "refused_rows", f"{year} {name}")
    if type(refused) is not int or refused < 0:
        raise TableFieldError(f"{year}: {name} must count its refused rows")
    share = _exact(
        _field(coverage, "refused_share", f"{year} {name}"),
        f"{year}: the refused share of {name}",
        TableFieldError,
    )
    if not 0 <= share <= 1:
        raise TableFieldError(f"{year}: {name} has a share outside 0 to 1")
    return refused == 0 and share == 0


def _read_table(rows: tuple[object, ...]) -> dict[int, tuple]:
    """Return each year's row, exact amounts and lack of refusals."""
    unknown = [
        f"{getattr(row, 'year', 'no year')} {name}"
        for row in rows
        for name in _TABLE_AMOUNTS
        if getattr(row, name, 0) is None
    ]
    if unknown:
        raise UnknownAmountError(
            "the table has no amount for " + ", ".join(unknown)
        )
    table = {}
    for row in rows:
        year = _year(_field(row, "year", "a row"), "table", TableFieldError)
        amounts = {
            name: _exact(
                _field(row, name, year), f"{year}: {name}", TableFieldError
            )
            for name in _TABLE_AMOUNTS
        }
        answered = [_check_coverage(row, name, year) for name in _COVERAGES]
        if type(_field(row, "odd_year_carry_affected", year)) is not bool:
            raise TableFieldError(
                f"{year}: odd_year_carry_affected must be a bool"
            )
        if year in table:
            raise YearMismatchError(f"{year}: the table repeats this year")
        table[year] = row, amounts, all(answered)
    return table


def _match_years(rows: Mapping, wanted: Iterable, source: str) -> None:
    wanted = set(wanted)
    if rows.keys() != wanted:
        raise YearMismatchError(
            f"{source} and the table differ: "
            f"missing {sorted(wanted - rows.keys())}, "
            f"extra {sorted(rows.keys() - wanted)}"
        )


def _read_payroll(rows: tuple, table: Mapping) -> dict[int, tuple]:
    """Return taxable payroll and unresolved losses, once the sums agree."""
    payroll = {}
    for row in rows:
        if type(row) is not AnnualPayroll:
            raise PayrollMismatchError("payroll must hold AnnualPayroll rows")
        year = _year(row.year, "payroll", YearMismatchError)
        if year in payroll:
            raise YearMismatchError(f"{year}: the payroll repeats this year")
        payroll[year] = row
    _match_years(payroll, table, "the payroll")
    result = {}
    for year, row in payroll.items():
        exact = {
            name: _exact(
                getattr(row, name),
                f"{year}: the payroll's {name}",
                PayrollMismatchError,
            )
            for name in (
                "total_contributions",
                "total_earnings",
                "unresolved_earnings",
                "weighted_taxable_payroll",
                "unresolved_se_loss_magnitude",
            )
        }
        amounts = table[year][1]
        for name, expected in (
            (
                "total_contributions",
                amounts["contributions_oasi"] + amounts["contributions_di"],
            ),
            ("total_earnings", amounts["earnings"]),
            ("unresolved_earnings", amounts["earnings_unresolved"]),
        ):
            if exact[name] != expected:
                raise PayrollMismatchError(
                    f"{year}: the payroll's {name} differs from the table's"
                )
        result[year] = (
            exact["weighted_taxable_payroll"],
            exact["unresolved_se_loss_magnitude"],
        )
    return result


def _read_outside(
    rows: tuple, table: Mapping
) -> dict[tuple[int, str], OutsideAmounts]:
    outside = {}
    for row in rows:
        if type(row) is not OutsideAmounts:
            raise OutsideAmountError("outside must hold OutsideAmounts rows")
        year = _year(row.year, "outside amounts", YearMismatchError)
        if row.fund not in _FUNDS:
            raise FundNameError(
                f"{year}: outside amounts are for OASI or DI, not {row.fund!r}"
            )
        for name in _OUTSIDE_AMOUNTS:
            value = getattr(row, name)
            if type(value) is not int:
                raise OutsideAmountError(
                    f"{year}: {row.fund}'s {name} must be a built-in int"
                )
            if value < 0 and name != "railroad_exchange":
                raise OutsideAmountError(
                    f"{year}: {row.fund}'s {name} is negative"
                )
        if not isinstance(row.source, str) or not row.source.strip():
            raise OutsideAmountError(f"{year}: {row.fund} names no source")
        if (year, row.fund) in outside:
            raise YearMismatchError(
                f"{year}: the outside amounts repeat {row.fund}"
            )
        outside[year, row.fund] = row
    _match_years(
        outside,
        ((year, fund) for year in table for fund in _FUNDS),
        "the outside amounts",
    )
    return outside


def _fund_totals(
    year: int, fund: str, amounts: Mapping, extra: OutsideAmounts
) -> tuple[Fraction, Fraction]:
    """Return one fund's income without the unresolved tax, and its cost."""
    own = fund.lower()
    without_tax = amounts[f"contributions_{own}"] + extra.other_income
    income = without_tax + amounts[f"tax_{own}"]
    cost = (
        amounts[f"paid_{own}"]
        + extra.administrative_cost
        + extra.railroad_exchange
        + extra.other_cost
    )
    # Python's round is monotone and symmetric around 0, so two parts whose
    # exact sum isn't negative can't round to a negative sum.
    for label, total in (
        ("income without tax on benefits", without_tax),
        ("income", income),
        (
            "income with the unresolved tax",
            income + amounts["tax_fund_unresolved"],
        ),
        ("cost", cost),
    ):
        if total < 0:
            raise NegativeTotalError(f"{year}: {fund}'s {label} is below 0")
    return income, cost


def feed_years(
    table: Iterable[Any],
    payroll: Iterable[AnnualPayroll],
    outside: Iterable[OutsideAmounts],
) -> tuple[FeedYear, ...]:
    """Add up each year's exact income and cost by fund, in ascending order.

    ``table`` holds one row for each year, read by field name: the amounts
    of ``_TABLE_AMOUNTS`` as int or Fraction cents, the three coverages with
    ``refused_rows`` and ``refused_share``, and ``odd_year_carry_affected``.
    ``payroll`` covers the same people. A year with refusals runs, but it
    isn't ``complete``; ``complete_so_far`` also needs every earlier year,
    because reserves carry over.
    """
    table, payroll, outside = tuple(table), tuple(payroll), tuple(outside)
    rows = _read_table(table)
    payrolls = _read_payroll(payroll, rows)
    extras = _read_outside(outside, rows)
    years = []
    so_far = True
    for year in sorted(rows):
        row, amounts, answered = rows[year]
        oasi, di = (extras[year, fund] for fund in _FUNDS)
        income_oasi, cost_oasi = _fund_totals(year, "OASI", amounts, oasi)
        income_di, cost_di = _fund_totals(year, "DI", amounts, di)
        taxable_payroll, losses = payrolls[year]
        unresolved = amounts["tax_fund_unresolved"]
        complete = answered and not (
            unresolved or amounts["earnings_unresolved"] or losses
        )
        so_far = so_far and complete
        years.append(
            FeedYear(
                year=year,
                income_oasi=income_oasi,
                income_di=income_di,
                cost_oasi=cost_oasi,
                cost_di=cost_di,
                tax_oasi=amounts["tax_oasi"],
                tax_di=amounts["tax_di"],
                tax_fund_unresolved=unresolved,
                tax_hi=amounts["tax_hi"],
                taxable_payroll=taxable_payroll,
                earnings_unresolved=amounts["earnings_unresolved"],
                losses_unresolved=losses,
                payment_coverage=row.payment_coverage,
                payroll_coverage=row.payroll_coverage,
                tax_coverage=row.tax_coverage,
                odd_year_carry_affected=row.odd_year_carry_affected,
                sources=(oasi.source, di.source),
                complete=complete,
                complete_so_far=so_far,
            )
        )
    return tuple(years)


def annual_flows(
    years: Iterable[FeedYear], unresolved_to: Literal["OASI", "DI"]
) -> tuple[accounts.AnnualFlow, ...]:
    """Round each year's flows to whole cents and assign the unresolved tax.

    Each fund's income, its cost, its own tax and the unresolved tax are
    rounded once, ties to even, so both assignments have the same combined
    income. The accounts take the tax by itself. ``noninterest_income`` is
    the rounded income less the rounded tax, so that no cent is lost, and a
    total that isn't negative can't become so.
    """
    if unresolved_to not in _FUNDS:
        raise FundNameError(
            f"the unresolved tax goes to OASI or DI, not {unresolved_to!r}"
        )
    flows = []
    for year in years:
        unresolved = round(year.tax_fund_unresolved)
        for fund, income, cost, own_tax in (
            ("OASI", year.income_oasi, year.cost_oasi, year.tax_oasi),
            ("DI", year.income_di, year.cost_di, year.tax_di),
        ):
            tax = round(own_tax)
            assigned = unresolved if fund == unresolved_to else 0
            flows.append(
                accounts.AnnualFlow(
                    fund=fund,
                    year=year.year,
                    noninterest_income=round(income) - tax,
                    scheduled_cost=round(cost),
                    benefit_tax=tax + assigned,
                )
            )
    return tuple(flows)


def _tax_in_run(
    paid_benefit_tax: PaidTaxInRun, unresolved_to: str
) -> accounts.PaidBenefitTax:
    """Return one run's tax function, which checks the pooled account's tax.

    For the pooled account it asks for both runs at the same payment. Each
    run then uses its own answer.
    """

    def tax(fund: str, year: int, cost_paid: int) -> int:
        if fund != _POOLED:
            return paid_benefit_tax(unresolved_to, fund, year, cost_paid)
        answers = {
            home: paid_benefit_tax(home, fund, year, cost_paid)
            for home in _FUNDS
        }
        for answer in answers.values():
            if type(answer) is not int:
                # The accounts refuse it and name the fund and the year.
                return answer
        if abs(answers["OASI"] - answers["DI"]) > _MOST_POOLED_GAP:
            raise PooledTaxMismatchError(
                f"{year}: for the pooled account paid_benefit_tax gives "
                f"{answers['OASI']} cents if the unresolved tax goes to "
                f"OASI, but {answers['DI']} if it goes to DI"
            )
        return answers[unresolved_to]

    return tax


def run_accounts(
    table: Iterable[Any],
    *,
    payroll: Iterable[AnnualPayroll],
    outside: Iterable[OutsideAmounts],
    opening_reserves: Mapping[str, int],
    interest_rates: Iterable[accounts.AnnualRate],
    interest_convention: accounts.InterestConvention,
    last_year: int,
    targets: Mapping[str, int],
    paid_benefit_tax: PaidTaxInRun | None,
) -> AccountsRun:
    """Run the accounts and their summary for both homes of the tax.

    The first three arguments are those of ``feed_years``. The others pass
    through to ``summarize_funds`` and its accounts, whose errors pass back.
    Reserves and targets are integer cents; the targets are for the end of
    ``last_year``. A rate is a yearly share: 5 percent is ``Fraction(1, 20)``.

    ``paid_benefit_tax`` gives the tax on benefits if only part of a year's
    cost is paid. It learns for which run. When the pooled account runs short,
    the feed asks for both runs and refuses answers more than a cent apart. If
    it doesn't, nothing is compared. With ``None`` the accounts refuse a short
    year whose scheduled tax, in whole cents, isn't 0. A tax of 0 can be the
    sum of parts that cancel out, also of a fund's own tax and the unresolved
    tax, so a caller whose taxes can be negative supplies it.
    """
    rates = tuple(interest_rates)
    years = feed_years(table, payroll, outside)
    for item in rates:
        # The accounts refuse other records and inexact or negative rates.
        if (
            isinstance(item, accounts.AnnualRate)
            and isinstance(item.rate, Real)
            and item.rate > 1
        ):
            raise RateUnitError(
                f"{item.year}: the interest rate is above 1; give a share"
            )
    denominators = tuple(
        summary.AnnualDenominator(year.year, round(year.taxable_payroll))
        for year in years
    )

    def assign(fund: Literal["OASI", "DI"]) -> AssignedRun:
        measures = summary.summarize_funds(
            annual_flows(years, fund),
            opening_reserves=opening_reserves,
            interest_rates=rates,
            interest_convention=interest_convention,
            denominators=denominators,
            denominator_kind="taxable_payroll",
            last_year=last_year,
            targets=targets,
            paid_benefit_tax=(
                None
                if paid_benefit_tax is None
                else _tax_in_run(paid_benefit_tax, fund)
            ),
        )
        return AssignedRun(measures.account_result, measures)

    return AccountsRun(years, assign("OASI"), assign("DI"))


def _dollars(cents: Fraction) -> float:
    return float(cents / 100)


def _share(value: Fraction | None) -> float:
    return float("nan") if value is None else float(value)


def run_table(run: AccountsRun) -> pd.DataFrame:
    """Report both runs in float dollars, a row for each account row.

    Rates, ratios and shares are floats, 1 for 100 percent. Scheduled rows
    have the income and cost rates; payable rows have the fund's depletion
    year, which is missing if its reserves last through the final year.
    """
    years = {year.year: year for year in run.years}
    rows = []
    for unresolved_to, assigned in (("OASI", run.to_oasi), ("DI", run.to_di)):
        measures = {
            (item.fund, item.year): item for item in assigned.summary.annual
        }
        for row in assigned.accounts.rows:
            year = years[row.year]
            measure = measures[row.fund, row.year]
            if row.path == "scheduled":
                ratio, depletion = measure.scheduled_ratio, None
                rates = measure.income_rate, measure.cost_rate
            else:
                ratio, rates = measure.payable_ratio, (None, None)
                depletion = assigned.accounts.depletion_years[row.fund]
            rows.append(
                {
                    "tax_rule": UNRESOLVED_TAX_RULE,
                    "unresolved_to": unresolved_to,
                    "fund": row.fund,
                    "year": row.year,
                    "path": row.path,
                    **{
                        name: _dollars(getattr(row, name))
                        for name in accounts.MONEY_FIELDS
                    },
                    "reserve_ratio": _share(ratio),
                    "income_rate": _share(rates[0]),
                    "cost_rate": _share(rates[1]),
                    "depletion_year": depletion,
                    **{
                        name.replace("coverage", "refused_share"): _share(
                            getattr(year, name).refused_share
                        )
                        for name in _COVERAGES
                    },
                    "tax_fund_unresolved": _dollars(year.tax_fund_unresolved),
                    "earnings_unresolved": _dollars(year.earnings_unresolved),
                    "losses_unresolved": _dollars(year.losses_unresolved),
                    "tax_hi": _dollars(year.tax_hi),
                    "odd_year_carry_affected": year.odd_year_carry_affected,
                    "complete": year.complete,
                    "complete_so_far": year.complete_so_far,
                }
            )
    return pd.DataFrame(rows).astype({"depletion_year": "Int64"})


def compare_runs(run: AccountsRun) -> pd.DataFrame:
    """Put both runs of ``run_table`` beside each other.

    There's a row for each fund, year and path. Each result of the accounts
    has two columns, ``NAME_to_oasi`` and ``NAME_to_di``, for the run that
    gives that fund the unresolved tax. What describes the year stands once.
    """
    table = run_table(run)
    keys = ["fund", "year", "path"]
    results = [
        *accounts.MONEY_FIELDS,
        "reserve_ratio",
        "income_rate",
        "cost_rate",
        "depletion_year",
    ]
    sides = {
        fund: table[table["unresolved_to"] == fund].set_index(keys)
        for fund in _FUNDS
    }
    beside = pd.DataFrame(
        {
            f"{name}_to_{fund.lower()}": side[name]
            for name in results
            for fund, side in sides.items()
        }
    )
    shared = sides["OASI"].drop(columns=["unresolved_to", *results])
    return beside.join(shared, validate="1:1").reset_index()
