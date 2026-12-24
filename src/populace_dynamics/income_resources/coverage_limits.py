"""Pay limits read from annual pay.

A component holds a year's pay, but some limits apply to a calendar
quarter, a calendar month or a trip. This module says what the annual record
does settle, and leaves the rest open. It never spreads pay over days,
months or quarters.

Pay limits
----------

``pay_limit`` reads one threshold record: its amount for the income year,
its comparison and its aggregation scope. ``compare_annual_pay`` compares a
year's pay with it. Write A for the year's pay from one employer, L for the
limit, both in whole cents, and n for the number of periods in a year (4
quarters, 12 months). The pay of the periods is nonnegative and adds up to
A, so:

* No period's pay exceeds A. If A is below L, it's below L in every period,
  and no period reaches a limit of the kind "L or more". If A is exactly L
  or less, no period passes a limit of the kind "more than L", and every
  period keeps within a limit of the kind "L or less".
* If every period fell short of "L or more", A would be below n times L. So
  if A is at least n times L, at least one period reaches the limit and at
  most n - 1 fall short, each by at least a cent. More than A - (n - 1)L is
  then in periods that reach it. For "more than L", A has to be more than n
  times L, and at least A - (n - 1)L is in periods that pass it.

Neither statement uses the length of a period, so both hold for months as
they do for quarters. The first also holds for trips. The second doesn't,
because nothing records how many trips a year had. The number of periods is
always the whole year's: the job's months say when work was done, and a
limit can count pay by the period in which it was paid.

**Cash tips.** 409(a)(10)(B) leaves out a month's cash tips "unless the
amount of such cash tips is $20 or more", so n is 12. With annual tips A:

* If A is under $20, no month reaches the limit and no tips are wages.
* If A is under $240, no amount is sure. Up to $239.88 every month can be a
  cent short, and then no tips are wages. Between that and $240 some month
  must reach the limit, and zero is only a cautious answer.
* From $240, at least A - 11 x $20 is in months that reach the limit.

Payments to domestic workers
----------------------------

409(c) lets each cash payment for domestic work be "computed to the nearest
dollar", and the limit then reads the computed amounts. It leaves the terms
to regulations, and POMS RS 01402.215 says that "Some employers elect to
round". The record holds neither the election nor the payments. So the limit
is compared with every total that ``nearest_dollar_range`` allows, computed
or not, and is settled only if they all agree. That range takes at most one
payment a day. A quarter's pay can fall short of the limit after computing
and still hold up to 49 cents a day more, so the sure amount counts each
short quarter at the limit plus that margin.

Invariants (property tests in ``tests/income_resources``):

* An answer of ``EVERY_PERIOD`` or ``NO_PERIOD`` is the answer of every
  split of the year's pay over the periods.
* ``covered_in_any_case_cents`` is never more than the pay that reaches the
  limit under any split. It's zero unless the answer is ``NOT_SETTLED``, and
  always less than the pay.
* Without ``single_employer`` recorded as True, no pay limit is settled.
* A limit on cash pay is settled only if it has the same answer for every
  amount of cash that the recorded form of pay allows.
* An amount, a comparison, a scope or a year is never assumed: each comes
  from the threshold record. A record whose scope isn't one employer's pay
  to one worker is refused, and so is one not reviewed here.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from fractions import Fraction
from types import MappingProxyType
from typing import Any

from populace_dynamics.income_resources.coverage_conditions import (
    days_in_year,
    nearest_dollar_range,
)
from populace_dynamics.income_resources.coverage_facts import (
    UNKNOWN,
    CoverageContractError,
    EarningsComponent,
    ReasonCode,
    RemunerationType,
    Truth,
    check_income_year,
)
from populace_dynamics.income_resources.coverage_rules import (
    CoverageRegistry,
    UnknownIdentifierError,
)


class PayLimitError(CoverageContractError, ValueError):
    """A threshold record or an amount that can't be read as a pay limit."""


class LimitPeriod(str, Enum):
    """The period over which a limit adds up one employer's pay."""

    YEAR = "employer_employee_year"
    QUARTER = "employer_employee_quarter"
    MONTH = "employer_employee_month"
    DAY = "employer_employee_day"
    TRIP = "employer_employee_trip"


class LimitComparison(str, Enum):
    """The comparison that a period's pay must satisfy."""

    AT_LEAST = "at_least"
    GREATER_THAN = "greater_than"
    AT_MOST = "at_most"

    def holds(self, amount: int | Fraction, limit: int | Fraction) -> bool:
        """Whether the amount satisfies the comparison with the limit."""
        if self is LimitComparison.AT_LEAST:
            return amount >= limit
        if self is LimitComparison.GREATER_THAN:
            return amount > limit
        return amount <= limit


class CountedPay(str, Enum):
    """Which of an employer's pay a limit counts."""

    #: All of it, in any medium.
    ALL = "all"
    #: Cash alone.
    CASH = "cash"
    #: Cash, and farm transfers that are economically cash payments.
    CASH_OR_EQUIVALENT = "cash_or_equivalent"
    #: Cash paid on top of a share of the catch. No fact gives its amount.
    EXTRA_CASH = "extra_cash"


# The records' ``eligible_concept`` states in words what each one counts.
_COUNTED: Mapping[str, CountedPay] = MappingProxyType(
    {
        "agricultural_employee_cash": CountedPay.CASH_OR_EQUIVALENT,
        "cash_tips_monthly": CountedPay.CASH,
        "casual_cash_annual": CountedPay.CASH,
        "casual_cash_quarterly": CountedPay.CASH,
        "church_employee_minimum_historical": CountedPay.ALL,
        "domestic_cash_annual": CountedPay.CASH,
        "domestic_cash_quarterly": CountedPay.CASH,
        "election_remuneration_annual": CountedPay.ALL,
        "election_remuneration_quarterly": CountedPay.ALL,
        "fishing_additional_cash_per_trip": CountedPay.EXTRA_CASH,
        "homeworker_cash_annual": CountedPay.CASH,
        "homeworker_cash_quarterly": CountedPay.CASH,
        "nonprofit_remuneration_quarter": CountedPay.ALL,
        "nonprofit_remuneration_year": CountedPay.ALL,
    }
)

#: The limits of 409(a)(6)(B), whose payments 409(c) lets an employer compute
#: to the nearest dollar.
_ROUNDED = frozenset({"domestic_cash_annual", "domestic_cash_quarterly"})

#: Thresholds on something other than the worker's pay, each with the fact
#: that records it and the unit and scope that the fact has.
_FACT_THRESHOLDS: Mapping[str, tuple[str, str, str]] = MappingProxyType(
    {
        "agricultural_time_days": (
            "days_of_agricultural_work",
            "days",
            "employer_employee_year",
        ),
        "agricultural_employer_payroll": (
            "farm_employer_payroll_cents",
            "dollars",
            "employer_year",
        ),
    }
)


def _record(
    registry: CoverageRegistry, threshold_id: str
) -> Mapping[str, Any]:
    for record in registry.thresholds:
        if record["threshold_id"] == threshold_id:
            return record
    raise UnknownIdentifierError(f"unknown threshold: {threshold_id!r}")


def _unit(record: Mapping[str, Any]) -> str:
    # The registry's amounts are dollars unless the record says otherwise.
    return record.get("unit", "dollars")


def _cents(threshold_id: str, dollars: Fraction) -> int:
    cents = dollars * 100
    if cents.denominator != 1:
        raise PayLimitError(f"{threshold_id}: not a whole number of cents")
    return cents.numerator


@dataclass(frozen=True, kw_only=True)
class PayLimit:
    """One threshold on one employer's pay to one worker, for one year."""

    threshold_id: str
    income_year: int
    period: LimitPeriod
    comparison: LimitComparison
    limit_cents: int
    counted: CountedPay

    def __post_init__(self) -> None:
        check_income_year(self.income_year)
        for name, kind in (
            ("period", LimitPeriod),
            ("comparison", LimitComparison),
            ("counted", CountedPay),
        ):
            if type(getattr(self, name)) is not kind:
                raise PayLimitError(f"{name} must be a {kind.__name__}")
        if type(self.limit_cents) is not int or self.limit_cents <= 0:
            raise PayLimitError("a limit must be a positive number of cents")

    @property
    def periods(self) -> int | None:
        """How many periods the year has, or None if nothing bounds it."""
        return {
            LimitPeriod.YEAR: 1,
            LimitPeriod.QUARTER: 4,
            LimitPeriod.MONTH: 12,
            LimitPeriod.DAY: days_in_year(self.income_year),
            LimitPeriod.TRIP: None,
        }[self.period]

    @property
    def rounded_days(self) -> int | None:
        """The days of a period on which a rounded payment can fall.

        It's None for a limit that 409(c) doesn't reach.
        """
        if self.threshold_id not in _ROUNDED:
            return None
        return {
            LimitPeriod.YEAR: days_in_year(self.income_year),
            LimitPeriod.QUARTER: 92,
            LimitPeriod.MONTH: 31,
            LimitPeriod.DAY: 1,
        }.get(self.period)


def pay_limit(
    registry: CoverageRegistry, threshold_id: str, income_year: int
) -> PayLimit:
    """Read a pay limit for one income year from its threshold record.

    A record in days, or one that adds up the pay of several employers or
    several workers, isn't a limit on one employer's pay and is refused. A
    year for which the registry has no amount raises the registry's own
    ``ThresholdUnavailableError``.
    """
    check_income_year(income_year)
    record = _record(registry, threshold_id)
    scope = record["aggregation_scope"]
    if _unit(record) != "dollars" or scope not in {
        period.value for period in LimitPeriod
    }:
        raise PayLimitError(
            f"{threshold_id}: {_unit(record)} per {scope} isn't one "
            "employer's pay to one worker"
        )
    if threshold_id not in _COUNTED:
        raise PayLimitError(
            f"{threshold_id}: nobody has reviewed which pay it counts"
        )
    return PayLimit(
        threshold_id=threshold_id,
        income_year=income_year,
        period=LimitPeriod(scope),
        comparison=LimitComparison(record["comparison"]),
        limit_cents=_cents(
            threshold_id, registry.threshold(threshold_id, income_year)
        ),
        counted=_COUNTED[threshold_id],
    )


class LimitAnswer(str, Enum):
    """In which periods the pay satisfies the limit's comparison."""

    EVERY_PERIOD = "every_period"
    NO_PERIOD = "no_period"
    NOT_SETTLED = "not_settled"


@dataclass(frozen=True, kw_only=True)
class PayLimitFinding:
    """What annual pay shows about one limit.

    ``code`` is ``PAY_LIMIT_MET`` for ``EVERY_PERIOD``, ``PAY_LIMIT_NOT_MET``
    for ``NO_PERIOD`` and an unresolved reason otherwise;
    ``QUARTERLY_PAY_UNKNOWN`` serves for months and trips too, and
    ``PAY_ROUNDING_UNKNOWN`` says that only the rounding of payments is in
    doubt. Whether a met
    limit means coverage is the rule's to say: for ``at_most`` it doesn't.

    ``covered_in_any_case_cents`` is annual pay less the limit for every
    period but one, plus the margin for rounding where 409(c) applies. That much passes this limit whatever each period's pay
    was. It's covered only if nothing but this limit keeps the pay open.
    """

    limit: PayLimit
    answer: LimitAnswer
    code: ReasonCode
    covered_in_any_case_cents: int


def _finding(
    limit: PayLimit,
    answer: LimitAnswer,
    code: ReasonCode | None = None,
    sure_cents: int = 0,
) -> PayLimitFinding:
    codes = {
        LimitAnswer.EVERY_PERIOD: ReasonCode.PAY_LIMIT_MET,
        LimitAnswer.NO_PERIOD: ReasonCode.PAY_LIMIT_NOT_MET,
        LimitAnswer.NOT_SETTLED: ReasonCode.QUARTERLY_PAY_UNKNOWN,
    }
    return PayLimitFinding(
        limit=limit,
        answer=answer,
        code=codes[answer] if code is None else code,
        covered_in_any_case_cents=sure_cents,
    )


def compare_annual_pay(limit: PayLimit, pay_cents: int) -> PayLimitFinding:
    """Compare a year's counted pay from one employer with a limit.

    The caller vouches that one employer paid it all and that the limit
    counts all of it. ``pay_limit_finding`` checks both for a component.
    """
    if type(pay_cents) is not int or pay_cents < 0:
        raise PayLimitError("pay must be a nonnegative number of cents")
    if limit.rounded_days is not None:
        return _compare_rounded(limit, pay_cents, limit.rounded_days)
    n, cents = limit.periods, limit.limit_cents
    holds = limit.comparison.holds(pay_cents, cents)
    if n == 1:
        return _finding(
            limit,
            LimitAnswer.EVERY_PERIOD if holds else LimitAnswer.NO_PERIOD,
        )
    if limit.comparison is LimitComparison.AT_MOST:
        return _finding(
            limit,
            LimitAnswer.EVERY_PERIOD if holds else LimitAnswer.NOT_SETTLED,
        )
    if not holds:
        return _finding(limit, LimitAnswer.NO_PERIOD)
    sure = 0
    if n is not None and limit.comparison.holds(pay_cents, n * cents):
        sure = pay_cents - (n - 1) * cents
    return _finding(limit, LimitAnswer.NOT_SETTLED, sure_cents=sure)


def _compare_rounded(
    limit: PayLimit, pay_cents: int, days: int
) -> PayLimitFinding:
    """Compare pay whose payments may be computed to the nearest dollar."""
    n, cents = limit.periods, limit.limit_cents
    least, most = nearest_dollar_range(pay_cents, days)
    if not limit.comparison.holds(most, cents):
        return _finding(limit, LimitAnswer.NO_PERIOD)
    if n == 1 and limit.comparison.holds(least, cents):
        return _finding(limit, LimitAnswer.EVERY_PERIOD)
    if n == 1 or not limit.comparison.holds(pay_cents, cents):
        return _finding(
            limit, LimitAnswer.NOT_SETTLED, ReasonCode.PAY_ROUNDING_UNKNOWN
        )
    # A period that falls short holds less than this.
    short = cents + 49 * days
    sure = 0
    if limit.comparison.holds(pay_cents, n * short):
        sure = pay_cents - (n - 1) * short
    return _finding(limit, LimitAnswer.NOT_SETTLED, sure_cents=sure)


def _counted_range(
    limit: PayLimit, component: EarningsComponent
) -> tuple[int, int]:
    """The least and the most of the amount that the limit can count."""
    amount = component.amount_cents
    if limit.counted is CountedPay.ALL:
        return amount, amount
    form = component.fact("pay_form")
    if form == "noncash":
        return 0, 0
    all_counts = form == "cash" and limit.counted is not CountedPay.EXTRA_CASH
    if (
        form == "cash_equivalent_transfer"
        and limit.counted is CountedPay.CASH_OR_EQUIVALENT
    ):
        all_counts = True
    return (amount if all_counts else 0), amount


def pay_limit_finding(
    limit: PayLimit, component: EarningsComponent
) -> PayLimitFinding:
    """What a wage component's amount shows about a limit.

    A missing fact is never an error: the finding is then ``NOT_SETTLED``
    with the reason. A limit for another year, and a self-employment
    component, are errors.
    """
    if limit.income_year != component.income_year:
        raise PayLimitError(
            f"{limit.threshold_id} was read for {limit.income_year}, not "
            f"{component.income_year}"
        )
    if component.remuneration_type is not RemunerationType.WAGE:
        raise PayLimitError("a pay limit applies to wages")
    if component.single_employer is not True:
        return _finding(
            limit,
            LimitAnswer.NOT_SETTLED,
            ReasonCode.EMPLOYER_COUNT_UNKNOWN,
        )
    least, most = _counted_range(limit, component)
    if least == most:
        return compare_annual_pay(limit, most)
    # The comparison is monotone in the pay, so if both ends have one
    # answer, every amount between them has it too.
    ends = [compare_annual_pay(limit, pay) for pay in (least, most)]
    if ends[0].answer is ends[1].answer:
        return ends[1]
    return _finding(
        limit,
        LimitAnswer.NOT_SETTLED,
        (
            ReasonCode.QUARTERLY_PAY_UNKNOWN
            if limit.counted is CountedPay.EXTRA_CASH
            else ReasonCode.FACT_MISSING
        ),
    )


def recorded_fact_meets(
    registry: CoverageRegistry,
    threshold_id: str,
    component: EarningsComponent,
) -> Truth:
    """Whether a recorded fact meets a threshold that isn't on pay.

    The two are the farm rules' alternatives to the pay limit: the days of
    work for cash on a time basis, and the employer's spending on farm
    labor. It's unknown if the fact isn't recorded.
    """
    record = _record(registry, threshold_id)
    if threshold_id not in _FACT_THRESHOLDS:
        raise PayLimitError(f"{threshold_id}: no recorded fact measures it")
    name, unit, scope = _FACT_THRESHOLDS[threshold_id]
    if (_unit(record), record["aggregation_scope"]) != (unit, scope):
        raise PayLimitError(f"{threshold_id}: its unit or scope has changed")
    limit = registry.threshold(threshold_id, component.income_year)
    value = component.fact(name)
    if value is UNKNOWN:
        return Truth.UNKNOWN
    if unit == "dollars":
        limit = _cents(threshold_id, limit)
    return Truth.of(LimitComparison(record["comparison"]).holds(value, limit))
