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
* The most that a period can hold and still fall short is b: L less a cent
  for "L or more", and L itself for "more than L". If A is n times b or less,
  every period can fall short, and no amount is sure. If A is more, at least
  one period reaches the limit, and the other n - 1 hold at most (n - 1)b
  that falls short. So at least A - (n - 1)b is in periods that reach it.
  That is the best bound: n - 1 periods can hold exactly b.

Neither statement uses the length of a period, so both hold for months as
they do for quarters. The first also holds for trips. The second doesn't,
because nothing records how many trips a year had. The number of periods is
the whole year's for a limit that counts pay by the period in which it was
paid, because the job's months only say when work was done.

An exempt employer's limit to 1977 goes by the quarter of the work: "Service
performed in any calendar quarter ... if the remuneration for such service is
less than $50" (64 Stat. 497), and 26 CFR 31.3121(b)(10)-1(a) says that it
isn't the quarter of payment. For that limit n is the number of quarters that
``job_months`` touches, or 4 if the months aren't recorded. The work of one
quarter then has all of A, and the amount settles the limit.

**Cash tips.** 409(a)(10)(B) leaves out a month's cash tips "unless the
amount of such cash tips is $20 or more", so n is 12 and b is $19.99. With
annual tips A:

* If A is under $20, no month reaches the limit and no tips are wages.
* If A is $239.88 or less, no amount is sure. Every month can hold $19.99,
  and then no tips are wages.
* From $239.89, some month reaches the limit, and at least A - 11 x $19.99
  is in months that do. At $239.89 that is $20.

Whose pay and which work a limit counts
--------------------------------------

Most of the paragraphs read "remuneration paid by an employer", or paid "by
the organization" for an exempt one from 1978. Customers pay tips, so those
limits say nothing about them, and 409(a)(10) alone does. Two limits name no
payer and count tips: an exempt employer's to 1977 ("the remuneration for
such service") and the one for election work. ``counts_the_pay`` says
whether a limit's words reach a component's pay.

Some limits count the pay for one kind of work. A recorded fact holds for
all the work, so all the pay is for a kind that is recorded. If a job is
recorded as mixed and the kind isn't, the amount can pay for other work too.
The total can then show that the pay for that kind is under the limit, and
never that it reaches it.

409(g) counts the pay of an electing order's member as at least $100 for
each month. That reaches an exempt employer's limit in every quarter or year
with work, whatever amount is recorded.

Pay for domestic work
---------------------

409(c) lets each cash payment for domestic work be "computed to the nearest
dollar", and the limit then reads the computed amounts. The recorded amount
is the pay after any such rounding (``coverage_facts``), so it's compared
like any other, and the sure amount is part of that amount.

Invariants (property tests in ``tests/income_resources``):

* An answer of ``EVERY_PERIOD`` or ``NO_PERIOD`` is the answer of every
  split of the year's pay over the periods.
* ``covered_in_any_case_cents`` is never more than the pay that reaches the
  limit under any split. It's zero unless the answer is ``NOT_SETTLED``, and
  always less than the pay.
* Unless ``all_counted_pay_of_one_employer`` is recorded as True, no pay
  limit is settled.
* A limit on cash pay is settled only if it has the same answer for every
  amount of cash that the recorded form of pay allows, and in a mixed job
  for every part of the amount that its kind of work can bring.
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
    CASUAL_WORK,
    DOMESTIC_WORK,
    FARM_WORK,
    HOME_WORKERS_WORK,
    PAY_COUNTED_UNDER_409G,
    Condition,
    CountedPay,
    FactIs,
    counted_range,
    days_in_year,
    evaluate,
    paid_by_the_employer,
    pays_for_other_work_too,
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


@dataclass(frozen=True, kw_only=True)
class _Words:
    """What a limit's paragraph counts.

    ``by_the_employer`` says that it names the employer as the payer.
    ``work`` is the kind of work that it's about, or None for any work.
    ``under_409g`` says that 409(g) can set the least that it counts.
    ``by_the_work`` says that it counts pay by the quarter of the work, and
    not by the period of payment.
    """

    counted: CountedPay
    by_the_employer: bool = False
    work: Condition | None = None
    under_409g: bool = False
    by_the_work: bool = False


_ELECTION_WORK = FactIs("election_work", (True,))

# The records' ``eligible_concept`` states in words what each one counts. The
# amendments of 1977 changed "quarter" to "year" and $50 to $100, so a limit's
# other words are the same on both sides of 1978, except an exempt employer's.
_COUNTED: Mapping[str, _Words] = MappingProxyType(
    {
        "agricultural_employee_cash": _Words(
            counted=CountedPay.CASH_OR_EQUIVALENT,
            by_the_employer=True,
            work=FARM_WORK,
        ),
        "cash_tips_monthly": _Words(counted=CountedPay.CASH),
        **{
            f"{name}_cash_{period}": _Words(
                counted=CountedPay.CASH, by_the_employer=True, work=work
            )
            for name, work in (
                ("casual", CASUAL_WORK),
                ("domestic", DOMESTIC_WORK),
                ("homeworker", HOME_WORKERS_WORK),
            )
            for period in ("annual", "quarterly")
        },
        "church_employee_minimum_historical": _Words(counted=CountedPay.ALL),
        **{
            f"election_remuneration_{period}": _Words(
                counted=CountedPay.ALL, work=_ELECTION_WORK
            )
            for period in ("annual", "quarterly")
        },
        "fishing_additional_cash_per_trip": _Words(
            counted=CountedPay.EXTRA_CASH
        ),
        "nonprofit_remuneration_quarter": _Words(
            counted=CountedPay.ALL, under_409g=True, by_the_work=True
        ),
        "nonprofit_remuneration_year": _Words(
            counted=CountedPay.ALL, by_the_employer=True, under_409g=True
        ),
    }
)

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
    """One threshold on one employer's pay to one worker, for one year.

    ``by_the_employer`` says that the limit counts only what the employer
    pays, and ``work`` for which kind of work, or None for any.
    ``under_409g`` says that 409(g) can set the least that it counts.
    ``by_the_work`` says that it counts pay by the quarter of the work, and
    not by the period of payment.
    """

    threshold_id: str
    income_year: int
    period: LimitPeriod
    comparison: LimitComparison
    limit_cents: int
    counted: CountedPay
    by_the_employer: bool = False
    work: Condition | None = None
    under_409g: bool = False
    by_the_work: bool = False

    def __post_init__(self) -> None:
        check_income_year(self.income_year)
        for name, kind in (
            ("period", LimitPeriod),
            ("comparison", LimitComparison),
            ("counted", CountedPay),
        ):
            if type(getattr(self, name)) is not kind:
                raise PayLimitError(f"{name} must be a {kind.__name__}")
        # Any pay at all reaches a limit of a cent, so it limits nothing.
        if type(self.limit_cents) is not int or self.limit_cents <= 1:
            raise PayLimitError("a limit must be more than one cent")
        if self.by_the_work and self.period is not LimitPeriod.QUARTER:
            raise PayLimitError("only a quarter's work is counted by itself")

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
    words = _COUNTED[threshold_id]
    return PayLimit(
        threshold_id=threshold_id,
        income_year=income_year,
        period=LimitPeriod(scope),
        comparison=LimitComparison(record["comparison"]),
        limit_cents=_cents(
            threshold_id, registry.threshold(threshold_id, income_year)
        ),
        counted=words.counted,
        by_the_employer=words.by_the_employer,
        work=words.work,
        under_409g=words.under_409g,
        by_the_work=words.by_the_work,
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
    ``QUARTERLY_PAY_UNKNOWN`` serves for months and trips too. Whether a met
    limit means coverage is the rule's to say: for ``at_most`` it doesn't.

    ``covered_in_any_case_cents`` is the least pay that passes this limit
    however the year's pay was divided over the periods. It's covered only if
    nothing but this limit keeps the pay open.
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


def periods_with_pay(
    limit: PayLimit, component: EarningsComponent
) -> int | None:
    """Over how many periods the component's pay can be divided.

    It's all the periods of the year, except for a limit that goes by the
    quarter of the work: there it's the quarters of the job's months.
    """
    months = component.job_months
    if not limit.by_the_work or months is UNKNOWN:
        return limit.periods
    return len({(month - 1) // 3 for month in months})


def compare_annual_pay(
    limit: PayLimit, pay_cents: int, periods: int | None = None
) -> PayLimitFinding:
    """Compare a year's counted pay from one employer with a limit.

    ``periods`` says over how many periods the pay can be divided, if fewer
    than the year has. The caller vouches for it, and that the pay is all of
    one employer's pay that the limit counts. ``pay_limit_finding`` checks
    both for a component.
    """
    if type(pay_cents) is not int or pay_cents < 0:
        raise PayLimitError("pay must be a nonnegative number of cents")
    n, cents = limit.periods, limit.limit_cents
    if periods is not None:
        if type(periods) is not int or not 1 <= periods <= (n or periods):
            raise PayLimitError("give a number of the year's periods")
        n = periods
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
    # The most that a period can hold and still fall short.
    short = cents
    if limit.comparison is LimitComparison.AT_LEAST:
        short = cents - 1
    sure = 0
    if n is not None and pay_cents > n * short:
        sure = pay_cents - (n - 1) * short
    return _finding(limit, LimitAnswer.NOT_SETTLED, sure_cents=sure)


def counts_the_pay(limit: PayLimit, component: EarningsComponent) -> Truth:
    """Whether the limit's words reach the component's pay.

    They don't reach tips if they name the employer as the payer.
    """
    if not limit.by_the_employer:
        return Truth.TRUE
    return paid_by_the_employer(component)


def met_under_409g(limit: PayLimit, component: EarningsComponent) -> Truth:
    """Whether 409(g) alone makes the pay reach the limit in every period."""
    if not limit.under_409g:
        return Truth.FALSE
    return evaluate(PAY_COUNTED_UNDER_409G, component)


def pay_limit_finding(
    limit: PayLimit, component: EarningsComponent
) -> PayLimitFinding:
    """What a wage component's amount shows about a limit.

    It reads the amount as pay that the limit's words reach and that 409(g)
    doesn't raise; ``counts_the_pay`` and ``met_under_409g`` answer for
    those. In a job recorded as mixed, ``MIXED_WORK`` is the code if the
    answer turns on how much of the amount pays for the limit's kind of work.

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
    if component.all_counted_pay_of_one_employer is not True:
        return _finding(
            limit,
            LimitAnswer.NOT_SETTLED,
            ReasonCode.EMPLOYER_PAY_INCOMPLETE,
        )
    least, most = counted_range(limit.counted, component, limit.work)
    n = periods_with_pay(limit, component)
    if least == most:
        return compare_annual_pay(limit, most, n)
    # The comparison is monotone in the pay, so if both ends have one
    # answer, every amount between them has it too.
    ends = [compare_annual_pay(limit, pay, n) for pay in (least, most)]
    if ends[0].answer is ends[1].answer:
        return ends[1]
    if limit.work is not None and pays_for_other_work_too(
        limit.work, component
    ):
        code = ReasonCode.MIXED_WORK
    elif limit.counted is CountedPay.EXTRA_CASH:
        code = ReasonCode.QUARTERLY_PAY_UNKNOWN
    else:
        code = ReasonCode.FACT_MISSING
    return _finding(limit, LimitAnswer.NOT_SETTLED, code)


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
