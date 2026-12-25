"""What each case of the coverage rules reads from a component's facts.

The rule registry states each case's conditions in words. This module maps
every case of the families that the classifier reads to a condition over
the facts of ``coverage_facts``. The mapping was reviewed against the words
case by case. ``check_conditions`` compares it with a registry and refuses
a case, a family or a wording that it doesn't know. A new row therefore
needs its conditions, its family's place in ``MAPPED_FAMILIES`` or
``UNMAPPED_FAMILIES``, and its digest here before anything classifies.

A condition is a small tree. Its leaves read one recorded fact, or the
component's income year, months or amount; ``Every``, ``AnyOf`` and
``Not`` combine them. ``evaluate`` returns true, false or unknown. It never
guesses: a fact that isn't recorded makes its leaf unknown.

Invariants (property tests in ``tests/income_resources``):

* Every case of every family in ``MAPPED_FAMILIES`` has one condition, and
  every other family of the registry is in ``UNMAPPED_FAMILIES`` with the
  reason. The digest of each row's case words is pinned, so a changed word
  needs a new review.
* A condition is sound: if it's true or false with some facts unknown, it
  has the same value however those facts are filled in.
* A condition that reads only facts is also complete, unless it's listed in
  ``unexpressed_cases``: if every way of filling the unknown facts gives
  one value, that's the value it returns.
* A case whose words the listed facts can't express is never true. It's
  false if a recorded fact contradicts a condition that the words state,
  and unknown otherwise.

Points for the classifier
-------------------------

* **Entry.** Some rows assume that the work is of the family's kind and
  never test it: the tips row, for example, starts from pay that is tips.
  ``family_entry`` tests that. While it's false, the row says nothing
  about the component; while it's unknown, neither does the residual.
* **Dates.** A component's work and pay fall in its income year, so a
  condition on the date of payment or on the taxable year is read from
  ``income_year``, and a case for work paid in a later year is never true.
  A condition on the date of the work is read over a span of days, and is
  unknown if the span crosses the date. ``row_segments`` cuts the months of
  a job at each such date. One change has a date of its own: a noncash
  transfer for farm work that is economically cash counts from 7 August
  1995 by the day of the transfer, not of the work.
* **Amounts.** Where a case compares one employer's pay for the year with
  an amount, the component's amount settles it only if
  ``all_counted_pay_of_one_employer`` is True, and never for tips, which
  customers pay. Limits that a threshold record states aren't read here.
  ``counted_range`` says which pay counts, here and for those limits alike.
* **Employees.** The registry's "employee" is read as ``EMPLOYEE``: the
  status under 410(j), unless 410(q) treats the worker as not an employee.
  ``NOT_AN_EMPLOYEE_UNDER_3508`` holds that second test.
* **Outcomes.** ``reachable_outcomes`` lists what a row can still give when
  some of its cases are unknown.
"""

from __future__ import annotations

import hashlib
import json
from calendar import isleap
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from enum import Enum
from types import MappingProxyType

from populace_dynamics.income_resources.coverage_facts import (
    UNKNOWN,
    CoverageContractError,
    EarningsComponent,
    FactKind,
    FactValue,
    RemunerationType,
    ServiceSpan,
    Truth,
    all_true,
    any_true,
    fact_spec,
)
from populace_dynamics.income_resources.coverage_rules import (
    CoverageRegistry,
    CoverageRule,
)


class ConditionMappingError(CoverageContractError):
    """The registry's cases and this module's conditions differ."""


@dataclass(frozen=True)
class Condition:
    """A test on a component, true, false or unknown."""

    def children(self) -> tuple[Condition, ...]:
        """The conditions this one combines."""
        return ()

    def walk(self) -> Iterator[Condition]:
        """This condition and every one below it."""
        yield self
        for child in self.children():
            yield from child.walk()

    @property
    def facts(self) -> frozenset[str]:
        """The names of the facts it reads."""
        return frozenset(
            name for node in self.walk() for name in node._own_facts()
        )

    @property
    def boundaries(self) -> frozenset[date]:
        """The dates of work at which its value can change."""
        return frozenset(
            node.day for node in self.walk() if isinstance(node, ServedBefore)
        )

    def _own_facts(self) -> tuple[str, ...]:
        return ()

    def evaluate(
        self, component: EarningsComponent, span: ServiceSpan
    ) -> Truth:
        """Its value for the work done in the span."""
        raise NotImplementedError


@dataclass(frozen=True)
class FactIs(Condition):
    """A category or yes/no fact has one of these values.

    ``open_values`` are values for which the words don't settle the answer;
    the condition is unknown for them even though the fact is recorded.
    """

    name: str
    values: tuple[FactValue, ...]
    open_values: tuple[FactValue, ...] = ()

    def __post_init__(self) -> None:
        spec = fact_spec(self.name)
        if spec.kind is FactKind.WHOLE_NUMBER or not self.values:
            raise ConditionMappingError(f"{self.name}: name its values")
        for value in (*self.values, *self.open_values):
            spec.check(value)

    def _own_facts(self) -> tuple[str, ...]:
        return (self.name,)

    def evaluate(
        self, component: EarningsComponent, span: ServiceSpan
    ) -> Truth:
        value = component.fact(self.name)
        if value is UNKNOWN or value in self.open_values:
            return Truth.UNKNOWN
        return Truth.of(value in self.values)


@dataclass(frozen=True)
class Younger(Condition):
    """The worker is under this age when the work is done.

    The recorded age is the one at the end of the year. A worker who
    reaches the age during the year was under it for part of the year, so
    the condition is then unknown.
    """

    age: int

    def _own_facts(self) -> tuple[str, ...]:
        return ("age",)

    def evaluate(
        self, component: EarningsComponent, span: ServiceSpan
    ) -> Truth:
        age = component.fact("age")
        if age is UNKNOWN or age == self.age:
            return Truth.UNKNOWN
        return Truth.of(age < self.age)


@dataclass(frozen=True)
class ServedBefore(Condition):
    """The work is done before this day."""

    day: date

    def evaluate(
        self, component: EarningsComponent, span: ServiceSpan
    ) -> Truth:
        if span.last_day < self.day:
            return Truth.TRUE
        return Truth.FALSE if span.first_day >= self.day else Truth.UNKNOWN


@dataclass(frozen=True)
class InYears(Condition):
    """The income year, which is also the year of payment, is in a range."""

    first: int
    last: int

    def evaluate(
        self, component: EarningsComponent, span: ServiceSpan
    ) -> Truth:
        return Truth.of(self.first <= component.income_year <= self.last)


def days_in_year(income_year: int) -> int:
    """How many days the calendar year has."""
    return 366 if isleap(income_year) else 365


class CountedPay(str, Enum):
    """Which of an employer's pay a comparison counts."""

    #: All of it, in any medium.
    ALL = "all"
    #: Cash alone.
    CASH = "cash"
    #: Cash, and farm transfers that are economically cash payments.
    CASH_OR_EQUIVALENT = "cash_or_equivalent"
    #: Cash paid on top of a share of the catch. No fact gives its amount.
    EXTRA_CASH = "extra_cash"


def _transfer_counts(component: EarningsComponent) -> Truth:
    """Whether a farm transfer that is economically cash counts as cash.

    POMS RS 01402.020 A: it does from 7 August 1995, and before that such
    transfers "were excluded from wages". Pay falls in the income year, so
    only a transfer in 1995 needs its own date.
    """
    if component.income_year != 1995:
        return Truth.of(component.income_year > 1995)
    made = component.fact("cash_equivalent_transfer_date")
    if made is UNKNOWN or made == "no_such_transfer":
        return Truth.UNKNOWN
    return Truth.of(made == "from_1995_08_07")


def paid_by_the_employer(component: EarningsComponent) -> Truth:
    """Whether the employer paid the amount.

    409(a) speaks of remuneration that an employer pays and of tips that an
    employee receives, and 409(f) counts tips as remuneration without
    calling them the employer's payment. Customers pay them.
    """
    tips = component.fact("tip_income")
    return Truth.UNKNOWN if tips is UNKNOWN else Truth.of(not tips)


def pays_for_other_work_too(
    work: Condition, component: EarningsComponent
) -> bool:
    """Whether some of the amount can pay for another kind of work.

    A recorded fact holds for all the work, so a recorded kind brings all of
    the pay. In a job recorded as mixed, a kind that isn't recorded can be
    one of the two. An unrecorded mix is read as one kind of work.
    """
    return (
        component.fact("mixed_work_in_job") not in (UNKNOWN, "one_kind")
        and evaluate(work, component) is not Truth.TRUE
    )


def counted_range(
    counted: CountedPay,
    component: EarningsComponent,
    work: Condition | None = None,
) -> tuple[int, int]:
    """The least and the most of the amount that a comparison can count.

    A farm transfer that is economically cash counts for the farm rules
    alone. Whether another rule on cash pay would count it isn't settled.

    ``work`` is the kind of work whose pay is compared, or None if the pay
    for any work is. Nothing records how much of a mixed job's pay is for
    each kind, so the least is then zero.
    """
    least, most = _counted_for_any_work(counted, component)
    if work is not None and pays_for_other_work_too(work, component):
        least = 0
    return least, most


def _counted_for_any_work(
    counted: CountedPay, component: EarningsComponent
) -> tuple[int, int]:
    amount = component.amount_cents
    if counted is CountedPay.ALL:
        return amount, amount
    form = component.fact("pay_form")
    if form == "noncash":
        return 0, 0
    if counted is CountedPay.EXTRA_CASH or form is UNKNOWN:
        return 0, amount
    if form == "cash":
        return amount, amount
    if counted is not CountedPay.CASH_OR_EQUIVALENT:
        return 0, amount
    counts = _transfer_counts(component)
    return (
        amount if counts is Truth.TRUE else 0,
        0 if counts is Truth.FALSE else amount,
    )


@dataclass(frozen=True)
class YearPayFromEmployer(Condition):
    """One employer's pay for the year is at least ``low``, below ``high``.

    Both are cents, ``counted`` says which pay counts, and ``work`` for
    which kind of work, or None for any. It's false of tips, which the
    employer doesn't pay. ``mixed_work_in_job`` isn't among its facts: while
    it's unknown, the job is read as one kind of work.
    """

    low: int
    high: int
    counted: CountedPay
    work: Condition | None = None

    def _own_facts(self) -> tuple[str, ...]:
        if self.counted is CountedPay.ALL:
            return ("tip_income",)
        if self.counted is CountedPay.CASH_OR_EQUIVALENT:
            return ("tip_income", "pay_form", "cash_equivalent_transfer_date")
        return ("tip_income", "pay_form")

    def evaluate(
        self, component: EarningsComponent, span: ServiceSpan
    ) -> Truth:
        employers = paid_by_the_employer(component)
        if employers is Truth.FALSE:
            return Truth.FALSE
        if (
            component.all_counted_pay_of_one_employer is not True
            or component.remuneration_type is not RemunerationType.WAGE
        ):
            return Truth.UNKNOWN
        least, most = counted_range(self.counted, component, self.work)
        if self.low <= least and most < self.high:
            return employers
        if most < self.low or least >= self.high:
            return Truth.FALSE
        return Truth.UNKNOWN


@dataclass(frozen=True)
class PayAboveFarmPayroll(Condition):
    """The pay is more than the employer spent on farm labor in the year.

    Only an amount that one employer paid is compared, so it's unknown
    unless ``all_counted_pay_of_one_employer`` is True.
    """

    def _own_facts(self) -> tuple[str, ...]:
        return ("farm_employer_payroll_cents",)

    def evaluate(
        self, component: EarningsComponent, span: ServiceSpan
    ) -> Truth:
        payroll = component.fact("farm_employer_payroll_cents")
        if (
            payroll is UNKNOWN
            or component.all_counted_pay_of_one_employer is not True
            or component.remuneration_type is not RemunerationType.WAGE
        ):
            return Truth.UNKNOWN
        return Truth.of(component.amount_cents > payroll)


@dataclass(frozen=True)
class MoreFarmDaysThanTheYear(Condition):
    """The days of farm work are more than the calendar year has."""

    def _own_facts(self) -> tuple[str, ...]:
        return ("days_of_agricultural_work",)

    def evaluate(
        self, component: EarningsComponent, span: ServiceSpan
    ) -> Truth:
        days = component.fact("days_of_agricultural_work")
        if days is UNKNOWN:
            return Truth.UNKNOWN
        return Truth.of(days > days_in_year(component.income_year))


@dataclass(frozen=True)
class Every(Condition):
    """All of the conditions hold."""

    parts: tuple[Condition, ...]

    def children(self) -> tuple[Condition, ...]:
        return self.parts

    def evaluate(
        self, component: EarningsComponent, span: ServiceSpan
    ) -> Truth:
        return all_true(p.evaluate(component, span) for p in self.parts)


@dataclass(frozen=True)
class AnyOf(Condition):
    """At least one of the conditions holds."""

    parts: tuple[Condition, ...]

    def children(self) -> tuple[Condition, ...]:
        return self.parts

    def evaluate(
        self, component: EarningsComponent, span: ServiceSpan
    ) -> Truth:
        return any_true(p.evaluate(component, span) for p in self.parts)


@dataclass(frozen=True)
class Not(Condition):
    """The condition doesn't hold."""

    part: Condition

    def children(self) -> tuple[Condition, ...]:
        return (self.part,)

    def evaluate(
        self, component: EarningsComponent, span: ServiceSpan
    ) -> Truth:
        return self.part.evaluate(component, span).negate()


@dataclass(frozen=True)
class NotExpressed(Condition):
    """Words that the listed facts can't express, with the reason.

    It's always unknown. Joined to the conditions that can be expressed, it
    gives false if one of them fails and unknown otherwise.
    """

    reason: str

    def evaluate(
        self, component: EarningsComponent, span: ServiceSpan
    ) -> Truth:
        return Truth.UNKNOWN


@dataclass(frozen=True)
class Unrecorded(Condition):
    """The case says that this fact isn't established.

    A recorded fact makes it false. An unrecorded one leaves it unknown,
    as it leaves the cases that read the fact, so a later answer never
    contradicts it.
    """

    name: str

    def _own_facts(self) -> tuple[str, ...]:
        return (fact_spec(self.name).name,)

    def evaluate(
        self, component: EarningsComponent, span: ServiceSpan
    ) -> Truth:
        if component.fact(self.name) is UNKNOWN:
            return Truth.UNKNOWN
        return Truth.FALSE


def _is(name: str, *values: FactValue) -> FactIs:
    return FactIs(name, values)


def _yes(name: str) -> FactIs:
    return FactIs(name, (True,))


def _all(*parts: Condition) -> Every:
    return Every(parts)


def _any(*parts: Condition) -> AnyOf:
    return AnyOf(parts)


def _from(day: date) -> Not:
    return Not(ServedBefore(day))


# --- Conditions that several cases share --------------------------------

_FEDERAL = _is("government_level", "federal")
_STATE_OR_LOCAL = FactIs(
    "government_level",
    ("state", "local", "state_or_local"),
    ("northern_mariana_islands",),
)
_AGREEMENT = _is("section_218_coverage", "covered")
_NO_AGREEMENT = _is("section_218_coverage", "not_covered")
_MEMBER = _is("public_retirement_system_participation", "qualified_member")
_NONMEMBER = _is(
    "public_retirement_system_participation", "not_qualified_member"
)
_CITIZEN = _is("citizenship", "us_citizen")
_NOT_CITIZEN = _is("citizenship", "not_us_citizen")
_ALIEN = _is("nonresident_alien_status", "nonresident_alien")
_FOUR_TERRITORIES = _is(
    "country_of_residence",
    "puerto_rico",
    "virgin_islands",
    "guam",
    "american_samoa",
)
# Section 606(b) of the Covenant with the Northern Mariana Islands, as Public
# Law 98-213 section 9 amended it, applies the social security laws there "as
# they apply to Guam" from 1 January of the year after the trusteeship ended.
# It ended on 3 November 1986 (Proclamation 5564).
_WITH_THE_MARIANAS = InYears(1987, 2026)
_MARIANAS = _all(
    _is("country_of_residence", "northern_mariana_islands"),
    _WITH_THE_MARIANAS,
)
_TERRITORY = _any(_FOUR_TERRITORIES, _MARIANAS)
_WORK_IN_THE_MARIANAS = _is("place_of_work", "northern_mariana_islands")
#: 410(i), with the Northern Mariana Islands from 1987.
IN_UNITED_STATES = _any(
    _is("place_of_work", "united_states", "guam"),
    _all(_WORK_IN_THE_MARIANAS, _WITH_THE_MARIANAS),
)
OUTSIDE_UNITED_STATES = _any(
    _is("place_of_work", "outside_united_states"),
    _all(_WORK_IN_THE_MARIANAS, Not(_WITH_THE_MARIANAS)),
)
_FOREIGN_LAWS_ONLY = _all(
    _is("social_security_agreement_coverage", "foreign_laws_only"),
    _from(date(1977, 12, 20)),
)
# An agreement could designate work as covered only for taxable years that
# began on or after 20 April 1983, so from calendar year 1984.
_NO_US_AGREEMENT = _any(
    InYears(1968, 1983),
    Not(_is("social_security_agreement_coverage", "united_states_coverage")),
)
_NONCASH = FactIs("pay_form", ("noncash",), ("cash_equivalent_transfer",))
_FARM_NONCASH = _is("pay_form", "noncash", "cash_equivalent_transfer")
_CASH_EQUIVALENT = _is("pay_form", "cash_equivalent_transfer")
_ATTENDING = _is("enrollment", "regularly_attending")
_CHILD = _is("family_relationship", "child")
_SPOUSE = _is("family_relationship", "spouse")
_PARENT = _is("family_relationship", "parent")
_BUSINESS = _is("work_setting", "employer_business")
_NOT_BUSINESS = Not(_BUSINESS)
_CORPORATION = _is("incorporation", "corporation")
#: 410(q) applies 26 U.S.C. 3508 "notwithstanding any other provision", to
#: services from 1983. Its route for delivering newspapers, (b)(2)(A)(iii),
#: starts with 1996 and stands beside the general one for direct sellers.
#: Whether newspapers and magazines were consumer products under the general
#: one before 1996 isn't settled, so such work stays unknown.
NOT_AN_EMPLOYEE_UNDER_3508 = _any(
    _all(_yes("real_estate_agent_contract"), InYears(1983, 2026)),
    _all(
        _yes("direct_seller_contract"),
        _any(
            InYears(1996, 2026),
            _all(
                InYears(1983, 1995),
                FactIs(
                    "newspaper_service_arrangement",
                    ("none",),
                    ("delivery", "fixed_price_vendor"),
                ),
            ),
        ),
    ),
    _all(_yes("newspaper_distributor_contract"), InYears(1996, 2026)),
)
_EMPLOYEE_410J = _is("employee_status", "employee")
#: The registry's "employee". No agreement and no clause of 410(l) or (o) is
#: read here: those make service employment whatever the status is.
EMPLOYEE = _all(_EMPLOYEE_410J, Not(NOT_AN_EMPLOYEE_UNDER_3508))

# --- Families -----------------------------------------------------------

_Cases = dict[str, Condition]


def _federal_kind(*kinds: str) -> Every:
    return _all(_FEDERAL, _is("federal_service_kind", *kinds))


_FEDERAL_BEFORE_1984: _Cases = {
    "uniformed_service_410l": _is(
        "federal_service_kind", "uniformed_active_duty"
    ),
    "federal_retirement_system_service": _all(
        _FEDERAL, _is("federal_retirement_coverage", "established_by_law")
    ),
    "statutory_1410_instrumentality": _federal_kind(
        "instrumentality_exempt_1410"
    ),
    "president_congress_legislative": _federal_kind(
        "president_or_congress", "legislative_employee"
    ),
    "federal_penal_inmate": _federal_kind("penal_inmate"),
    "federal_hospital_student_employee": _federal_kind("hospital_student"),
    "temporary_emergency_employee": _federal_kind("temporary_emergency"),
    "other_federal_retirement_system": _all(
        _FEDERAL, _is("federal_retirement_coverage", "other_system")
    ),
    "exempt_1950_instrumentality_system": _federal_kind(
        "instrumentality_exempt_1950"
    ),
}

_LEGISLATIVE = _is("federal_service_kind", "legislative_employee")
_JANUARY_1983_EXCLUDED = _is(
    "federal_pre1984_link",
    "continuous_since_1983",
    "annuitant",
    "annuitant_with_offset_waiver",
)
_SECTION_2601 = (
    "The words turn on when the worker was under a retirement system, took "
    "a lump sum and came back, against the dates of Public Law 98-369 "
    "section 2601(d)."
)
_SUBJECT_IN_1983 = (
    "The words turn on whether the worker's pay was subject to a federal "
    "retirement system's deductions on 31 December 1983, or an annuity was "
    "then received."
)

_FEDERAL_FROM_1984: _Cases = {
    "uniformed_service_410l": _is(
        "federal_service_kind", "uniformed_active_duty"
    ),
    "retired_judge_371b_payment": _federal_kind("retired_judge"),
    "federal_penal_inmate": _federal_kind("penal_inmate"),
    "federal_hospital_student_employee": _federal_kind("hospital_student"),
    "temporary_emergency_employee": _federal_kind("temporary_emergency"),
    "army_corps_2360_student_aide": _federal_kind("army_corps_student_aide"),
    "official_position_service": _is(
        "federal_service_kind",
        "president_or_congress",
        "executive_or_judicial_office",
    ),
    "defra_2601d_requalification": _all(
        _FEDERAL, _JANUARY_1983_EXCLUDED, NotExpressed(_SECTION_2601)
    ),
    "legislative_not_retirement_covered_1983": _all(
        _LEGISLATIVE, NotExpressed(_SUBJECT_IN_1983)
    ),
    "legislative_lump_sum_after_1983": _all(
        _LEGISLATIVE, NotExpressed(_SECTION_2601)
    ),
    "legislative_ceased_coverage_after_1983": _all(
        _LEGISLATIVE, NotExpressed(_SECTION_2601)
    ),
    "grandfathered_continuous_service": _all(
        _FEDERAL, _is("federal_pre1984_link", "continuous_since_1983")
    ),
    "federal_annuitant": _all(
        _FEDERAL,
        _is(
            "federal_pre1984_link", "annuitant", "annuitant_with_offset_waiver"
        ),
    ),
    "first_hired_after_1983": _all(
        _FEDERAL, _is("federal_pre1984_link", "first_hired_after_1983")
    ),
}

_AFTER_OFFICIAL_SERVICE = _all(
    _FEDERAL,
    _yes("earlier_official_service"),
    _from(date(1988, 11, 10)),
)

_FEDERAL_ROWS: dict[str, _Cases] = {
    "federal_1968_1972": {
        **_FEDERAL_BEFORE_1984,
        "fhlb_retroactive_coverage": _is(
            "federal_service_kind", "home_loan_bank_taxes_paid"
        ),
    },
    "federal_1973_1983": {
        **_FEDERAL_BEFORE_1984,
        "army_corps_2360_student_aide": _federal_kind(
            "army_corps_student_aide"
        ),
    },
    "federal_1984_1986": _FEDERAL_FROM_1984,
    "federal_1987_2026": {
        **_FEDERAL_FROM_1984,
        "uniformed_service_410l": _any(
            _is("federal_service_kind", "uniformed_active_duty"),
            _all(
                _is("federal_service_kind", "uniformed_inactive_training"),
                _from(date(1988, 1, 1)),
            ),
        ),
        "fers_or_fsps_election": _all(_FEDERAL, _yes("fers_or_fsps_election")),
        "after_official_during_2601d3_delay": _all(
            _LEGISLATIVE,
            _JANUARY_1983_EXCLUDED,
            _AFTER_OFFICIAL_SERVICE,
            NotExpressed(_SECTION_2601),
        ),
        "after_official_service_from_1988_11_10": _AFTER_OFFICIAL_SERVICE,
        "fepca_waiver_reemployed_annuitant": _all(
            _FEDERAL,
            _is("federal_pre1984_link", "annuitant_with_offset_waiver"),
        ),
    },
}

_STATE_LOCAL_BEFORE_1991: _Cases = {
    "section_218_agreement_coverage": _AGREEMENT,
    "covered_transportation_service": _yes("covered_transportation_service"),
    "no_section_218_agreement": _all(_STATE_OR_LOCAL, _NO_AGREEMENT),
}
_OUTSIDE_AGREEMENT = _all(_STATE_OR_LOCAL, _NO_AGREEMENT)

_STATE_LOCAL_ROWS: dict[str, _Cases] = {
    "state_local_1968_1983": _STATE_LOCAL_BEFORE_1991,
    "state_local_1983_1991": _STATE_LOCAL_BEFORE_1991,
    "state_local_1991_2026": {
        "section_218_agreement_coverage": _AGREEMENT,
        "covered_transportation_service": _yes(
            "covered_transportation_service"
        ),
        "mandatory_rule_exclusions": _all(
            _OUTSIDE_AGREEMENT,
            _is(
                "state_local_service_kind",
                "unemployment_relief",
                "patient_or_inmate",
                "temporary_emergency",
            ),
        ),
        "mandatory_rule_election_worker": _all(
            _OUTSIDE_AGREEMENT, _yes("election_work")
        ),
        "mandatory_rule_fee_basis_position": _all(
            _OUTSIDE_AGREEMENT, _yes("public_office_fee_basis")
        ),
        "mandatory_nonmember_coverage": _all(_OUTSIDE_AGREEMENT, _NONMEMBER),
        "qualified_system_member_without_agreement": _all(
            _OUTSIDE_AGREEMENT, _MEMBER
        ),
    },
}


def _election_agreement(term: str, *more: Condition) -> Every:
    return _all(
        _yes("election_work"),
        _STATE_OR_LOCAL,
        _AGREEMENT,
        _is("election_worker_agreement_term", term),
        *more,
    )


_NO_ELECTION_TERM = _all(
    _AGREEMENT, _is("election_worker_agreement_term", "no_exclusion")
)
_ELECTION_OUTSIDE = _all(_yes("election_work"), _OUTSIDE_AGREEMENT)
_ELECTION_FROM_1991: _Cases = {
    "agreement_with_lower_threshold_nonmember": _election_agreement(
        "lower_amount", _NONMEMBER
    ),
    "agreement_with_lower_threshold_member": _election_agreement(
        "lower_amount", _MEMBER
    ),
    "agreement_with_statutory_threshold": _election_agreement(
        "statutory_amount"
    ),
    "agreement_without_election_exclusion": _NO_ELECTION_TERM,
    "outside_agreement_nonmember": _all(_ELECTION_OUTSIDE, _NONMEMBER),
    "outside_agreement_member": _all(_ELECTION_OUTSIDE, _MEMBER),
}
_ELECTION_BEFORE_1991: _Cases = {
    "agreement_with_lower_threshold": _election_agreement("lower_amount"),
    "agreement_with_statutory_threshold": _election_agreement(
        "statutory_amount"
    ),
    "agreement_without_election_exclusion": _NO_ELECTION_TERM,
    "outside_agreement": _ELECTION_OUTSIDE,
}

_ELECTION_ROWS: dict[str, _Cases] = {
    "election_work_1968": {
        **_ELECTION_BEFORE_1991,
        "agreement_with_statutory_threshold_paid_after_1977": (
            _election_agreement("statutory_amount", InYears(1978, 2026))
        ),
    },
    "election_work_1978": _ELECTION_BEFORE_1991,
    "election_work_1991_0702": _ELECTION_FROM_1991,
    "election_work_1995": _ELECTION_FROM_1991,
}


def _waiver(kind: str, *more: Condition) -> Every:
    return _all(
        _is("employer_exempt_status", "section_501c3"),
        _is("nonprofit_coverage_waiver", kind),
        *more,
    )


def _reached(kind: str, value: str = "reached") -> Every:
    return _waiver(kind, _is("nonprofit_employee_concurrence", value))


def _request(kind: str) -> FactIs:
    return _is("nonprofit_coverage_request", kind)


#: The two values about pay that 3121(k)(4)(C) takes, or may take, out of a
#: deemed certificate.
_TAKEN_OUT = (
    "deemed_certificate_inapplicable",
    "deemed_later_hires_partly_paid",
)

_WAIVERS: _Cases = {
    "effective_waiver_concurring_employee": _reached("actual_certificate"),
    "deemed_waiver_reached_employee": _reached("deemed_certificate"),
    "deemed_waiver_unreached_employee": _reached(
        "deemed_certificate", "not_reached"
    ),
    "section_105b_departed_employee_request": _waiver(
        "actual_certificate", _request("section_105b")
    ),
    "waiver_nonconcurring_existing_employee": _reached(
        "actual_certificate", "not_reached"
    ),
    # Work before a deemed certificate's period falls before its effective
    # date, so no certificate is in effect for it. The two values about
    # 3121(k)(4)(C) end with June 1977: recorded for later work, they
    # contradict themselves and settle nothing.
    "no_effective_waiver": _all(
        _is("employer_exempt_status", "section_501c3"),
        FactIs(
            "nonprofit_coverage_waiver",
            ("none", "deemed_prior_refunded_period"),
            _TAKEN_OUT,
        ),
    ),
}


#: A member of an electing order whose pay 409(g) counts as at least $100 for
#: each month. That meets an exempt employer's limit in every period with work.
#: No such member's work is recorded as no ministry, so the last part only
#: keeps the two facts about orders from mattering for other workers.
PAY_COUNTED_UNDER_409G = _all(
    _is("religious_order_service", "vowed_active"),
    _is("order_coverage_election", "in_effect"),
    Not(_is("ministerial_service", "none")),
)


def _small_yearly_pay(status: str) -> Every:
    return _all(
        _is("employer_exempt_status", status),
        YearPayFromEmployer(0, 100_00, CountedPay.ALL),
        Not(PAY_COUNTED_UNDER_409G),
    )


_NONPROFIT_ROWS: dict[str, _Cases] = {
    "nonprofit_1968_1977": {
        **_WAIVERS,
        # A request is good on both readings of the open case below it: one
        # needs it, and on the other the certificate applies anyway.
        "deemed_waiver_section_312c_request": _all(
            _is("employer_exempt_status", "section_501c3"),
            _is("nonprofit_coverage_waiver", *_TAKEN_OUT),
            _request("section_312c"),
        ),
        "deemed_waiver_k4c_period": _waiver("deemed_certificate_inapplicable"),
        "deemed_waiver_later_hires_partly_paid": _waiver(
            "deemed_later_hires_partly_paid"
        ),
        "deemed_waiver_k5_request": _waiver(
            "deemed_prior_refunded_period", _request("section_3")
        ),
        "exempt_organization_small_remuneration": _is(
            "employer_exempt_status", "other_501a", "section_521_cooperative"
        ),
    },
    "nonprofit_1978_1983": {
        **_WAIVERS,
        "cooperative_521_small_remuneration": _small_yearly_pay(
            "section_521_cooperative"
        ),
        "exempt_organization_small_remuneration": _is(
            "employer_exempt_status", "other_501a", "section_521_cooperative"
        ),
        "section_401a_trust_small_remuneration": _small_yearly_pay(
            "section_401a_trust"
        ),
    },
    "nonprofit_1984_2026": {
        "csrs_required_nonprofit_employee": _all(
            _is("employer_exempt_status", "section_501c3"),
            _yes("civil_service_system_required"),
        ),
        "ministry_or_order_duties_outside_employment": _any(
            _is("ministerial_service", "minister"),
            _all(
                _is("ministerial_service", "order_duties"),
                _is("order_coverage_election", "none"),
            ),
        ),
        "electing_church_service_outside_employment": _is(
            "electing_church_service",
            "electing_church",
            "electing_church_ministry",
        ),
        "employer_not_exempt_organization": _is(
            "employer_exempt_status", "not_exempt"
        ),
        "section_401a_trust_small_remuneration": _small_yearly_pay(
            "section_401a_trust"
        ),
        "cooperative_521_small_remuneration": _small_yearly_pay(
            "section_521_cooperative"
        ),
    },
}

_MINISTRY = _is(
    "ministerial_service",
    "minister",
    "order_duties",
    "christian_science_practitioner",
)
_VOWED = _is("religious_order_service", "vowed_active", "vowed_not_active")
# 410(a)(A)(ii) covers work on an American vessel or aircraft "irrespective
# of the citizenship or residence" of either party, and POMS RS 01901.620 B.4
# asks for citizenship or residence of members "working outside the U.S.".
_ABROAD = _all(
    OUTSIDE_UNITED_STATES, Not(_is("craft_service", "american_craft"))
)
_EXEMPT_MINISTER = _is("minister_exemption_1402e", "in_effect")
_NOT_EXEMPT_MINISTER = _is("minister_exemption_1402e", "none")

_CLERGY_ALWAYS: _Cases = {
    "vow_of_poverty_order_duties": _VOWED,
    "government_chaplain_service": _is(
        "ministerial_service", "government_chaplain"
    ),
    "nonresident_alien_ministry": _all(
        _MINISTRY, _ALIEN, Not(_TERRITORY), _NO_US_AGREEMENT
    ),
    "ministry_without_exemption_or_vow": _all(
        _MINISTRY, _NOT_EXEMPT_MINISTER, Not(_VOWED)
    ),
    "effective_1402e_exemption": _all(_MINISTRY, _EXEMPT_MINISTER),
    "non_ministerial_service": _is(
        "ministerial_service", "none", "government_chaplain"
    ),
    "exemption_status_unknown": Unrecorded("minister_exemption_1402e"),
}
_CLERGY_FROM_1973: _Cases = {
    **_CLERGY_ALWAYS,
    "foreign_agreement_sole_coverage": _all(_MINISTRY, _FOREIGN_LAWS_ONLY),
    # The certificate reaches taxable years that end after 1978 and before
    # 1985.
    "pub_l_103_296_section_306_certificate": _all(
        _is("ministerial_service", "minister", "order_duties"),
        _yes("canada_ministry_certificate"),
        InYears(1979, 1984),
    ),
}

_ORDER_CASES: _Cases = {
    "vow_duties_without_election": _all(
        _VOWED, _is("order_coverage_election", "none")
    ),
    "retroactive_quarter_member_condition_failed": _all(
        _VOWED,
        _is("order_coverage_election", "retroactive_condition_failed"),
    ),
    "vowed_member_outside_3121r2_definition": _is(
        "religious_order_service", "vowed_not_active"
    ),
    "vow_duties_with_3121r_election": _all(
        _is("religious_order_service", "vowed_active"),
        _is("order_coverage_election", "in_effect"),
    ),
    "third_party_employment_outside_order": _is(
        "religious_order_service", "third_party"
    ),
    "order_duties_without_vow": _is("religious_order_service", "unvowed"),
}

_ORDER_ELECTION_UNKNOWN = _all(_VOWED, Unrecorded("order_coverage_election"))

_RELIGIOUS_ROWS: dict[str, _Cases] = {
    "clergy_1968_1972": _CLERGY_ALWAYS,
    "clergy_1973_1981": _CLERGY_FROM_1973,
    "clergy_1982_2026": _CLERGY_FROM_1973,
    "religious_order_1968_1983": {
        **_ORDER_CASES,
        "election_member_abroad_not_covered": _all(
            _VOWED, _NOT_CITIZEN, _ABROAD, _NO_US_AGREEMENT
        ),
        "election_status_not_established": _ORDER_ELECTION_UNKNOWN,
    },
    "religious_order_1984_2026": {
        **_ORDER_CASES,
        "election_member_abroad_not_covered": _all(
            _VOWED, _ALIEN, _ABROAD, _NO_US_AGREEMENT
        ),
        "election_status_not_established": _ORDER_ELECTION_UNKNOWN,
    },
}

_ELECTING_CHURCH = _is("electing_church_service", "electing_church")
_UNRELATED_BUSINESS = _is("electing_church_service", "unrelated_business")
_SERVED_FROM_1984 = _from(date(1984, 1, 1))
_CHURCH_FROM_1984: _Cases = {
    "electing_church_nonministerial_service": _ELECTING_CHURCH,
    "unrelated_trade_or_business": _UNRELATED_BUSINESS,
}

_CHURCH_ROWS: dict[str, _Cases] = {
    "electing_church_1968_1983": {
        name: _all(condition, _SERVED_FROM_1984)
        for name, condition in _CHURCH_FROM_1984.items()
    },
    "electing_church_1984_1985": _CHURCH_FROM_1984,
    "electing_church_1986_2026": _CHURCH_FROM_1984,
}


def _student(*nexus: str) -> Every:
    return _all(
        _is("employer_school_nexus", *nexus),
        _ATTENDING,
        _yes("statutory_student_service"),
    )


# The case needs a State or local school whose agreement covers this work.
_STUDENTS_IN_AGREEMENT = _all(
    _STATE_OR_LOCAL,
    _AGREEMENT,
    _is("employer_school_nexus", "own_school", "own_school_auxiliary"),
)
_CRITERIA_START = date(2024, 8, 15)
_NURSING_STUDENT = _is(
    "student_nurse_service", "training_incidental", "beyond_training"
)

_SCHOOL_ROWS: dict[str, _Cases] = {
    "student_service_1968": {
        "section_218_agreement_covers_students": _STUDENTS_IN_AGREEMENT,
        "enrolled_student_at_employing_school": _student("own_school"),
    },
    "student_service_1973": {
        "section_218_agreement_covers_students": _STUDENTS_IN_AGREEMENT,
        "enrolled_student_before_2024_08_15": _all(
            _student("own_school", "own_school_auxiliary"),
            ServedBefore(_CRITERIA_START),
        ),
        "enrolled_student_from_2024_08_15": _all(
            _student("own_school", "own_school_auxiliary"),
            _yes("student_criteria_from_2024"),
            _from(_CRITERIA_START),
        ),
    },
    "student_nurse_service_1968": {
        "student_nurse_beyond_training_open": _all(
            _ATTENDING, _is("student_nurse_service", "beyond_training")
        ),
        "enrolled_student_nurse": _all(_ATTENDING, _NURSING_STUDENT),
    },
    "college_club_domestic_service_1968": {
        "commercial_enterprise": _is(
            "college_club_service", "commercial_club"
        ),
        "alumni_club_or_chapter": _is("college_club_service", "alumni_club"),
        "enrolled_student_in_local_club": _all(
            _is("college_club_service", "local_club_or_chapter"), _ATTENDING
        ),
    },
}

_CARE_EXCEPTION = _all(_PARENT, _yes("parent_care_exception"))
_PARENT_PRIVATE = _all(_PARENT, _NOT_BUSINESS)

_FAMILY_ROWS: dict[str, _Cases] = {
    "family_service_1968": {
        "corporate_employer": _CORPORATION,
        "parent_domestic_care_exception": _CARE_EXCEPTION,
        "child_under_21": _all(_CHILD, Younger(21)),
        "spouse_employee": _SPOUSE,
        "parent_for_child_nonbusiness_or_domestic": _PARENT_PRIVATE,
    },
    "family_service_1988": {
        "corporate_employer": _CORPORATION,
        "parent_domestic_care_exception": _CARE_EXCEPTION,
        "child_under_18": _all(_CHILD, Younger(18)),
        "child_under_21_nonbusiness_or_domestic": _all(
            _CHILD, Younger(21), _NOT_BUSINESS
        ),
        "spouse_nonbusiness_or_domestic": _all(_SPOUSE, _NOT_BUSINESS),
        "parent_for_child_nonbusiness_or_domestic": _PARENT_PRIVATE,
        "parent_in_child_trade_or_business": _all(
            _PARENT, _BUSINESS, EMPLOYEE
        ),
        "spouse_in_trade_or_business": _all(_SPOUSE, _BUSINESS),
    },
}

_FARM_HOME = _is("work_setting", "farm_home_domestic")
_FARM_LABOR = _is(
    "agricultural_service", "seasonal_hand_harvest", "other_agricultural_labor"
)
#: The work that each limit on one kind of work counts the pay for.
DOMESTIC_WORK = _is(
    "work_setting", "private_home_domestic", "farm_home_domestic"
)
CASUAL_WORK = _is("work_setting", "other_nonbusiness")
FARM_WORK = _any(
    _FARM_LABOR,
    _is("work_setting", "farm_nonbusiness"),
    _all(_FARM_HOME, InYears(1968, 1994)),
)
HOME_WORKERS_WORK = _yes("statutory_homeworker")
_CASUAL_CASES: _Cases = {
    "domestic_service_in_private_home": DOMESTIC_WORK,
    # Domestic work in a farm home is left to the domestic family, whose
    # own cases send it to the farm family before 1995.
    "farm_operated_for_profit": _is("work_setting", "farm_nonbusiness"),
    "business_or_corporate_service": _any(_BUSINESS, _CORPORATION),
    "noncash_remuneration": _NONCASH,
}
# The registry's words date the change by the work. The rows are dated by
# payment, and POMS RS 01402.020 A dates it by the transfer, which can follow
# the work. So the transfer's own date is read.
_COUNTS_AS_CASH = _all(
    _CASH_EQUIVALENT,
    _any(
        InYears(1996, 2026),
        _all(
            InYears(1995, 1995),
            _is("cash_equivalent_transfer_date", "from_1995_08_07"),
        ),
    ),
)
_BEFORE_IT_COUNTED = _all(
    _CASH_EQUIVALENT,
    _any(
        InYears(1968, 1994),
        _all(
            InYears(1995, 1995),
            _is("cash_equivalent_transfer_date", "before_1995_08_07"),
        ),
    ),
)


def _domestic_year_pay(low: int, high: int) -> YearPayFromEmployer:
    return YearPayFromEmployer(low, high, CountedPay.CASH, DOMESTIC_WORK)


_PAY_ROWS: dict[str, _Cases] = {
    "domestic_service_1968": {
        "domestic_farm_service_before_1995": _FARM_HOME,
        "noncash_remuneration": _NONCASH,
    },
    "domestic_service_1994": {
        "domestic_farm_service_before_1995": _FARM_HOME,
        "noncash_remuneration": _NONCASH,
        "benefit_credit_transition_1994": _domestic_year_pay(0, 1_000_00),
    },
    "domestic_service_1995": {
        "noncash_remuneration": _NONCASH,
        # "Under 18 during any portion of the calendar year": a worker who
        # is 18 at the end of the year was, unless born on 1 January.
        "minor_not_principal_occupation": _all(
            Younger(18),
            _is("domestic_principal_occupation", False),
            _from(date(1995, 1, 1)),
        ),
    },
    "casual_service_1968": {
        **_CASUAL_CASES,
        "remuneration_paid_after_1977": InYears(1978, 2026),
    },
    "casual_service_1978": {
        **_CASUAL_CASES,
        "remuneration_paid_before_1978": InYears(1968, 1977),
    },
    "agricultural_service_1968": {"noncash_remuneration": _FARM_NONCASH},
    "agricultural_service_1988": {
        "cash_equivalent_transfer_before_1995_08_07": _BEFORE_IT_COUNTED,
        "seasonal_hand_harvest_under_150": _all(
            _is("agricultural_service", "seasonal_hand_harvest"),
            YearPayFromEmployer(
                0, 150_00, CountedPay.CASH_OR_EQUIVALENT, FARM_WORK
            ),
        ),
        "cash_equivalent_transfer_from_1995_08_07": _COUNTS_AS_CASH,
        "genuine_noncash_with_dominion": _FARM_NONCASH,
    },
    "statutory_homeworker_service_1968": {
        "common_law_employee": _yes("common_law_employee"),
        "statutory_homeworker": _yes("statutory_homeworker"),
    },
    "statutory_homeworker_service_1978": {
        "common_law_employee": _yes("common_law_employee"),
        "statutory_homeworker": _yes("statutory_homeworker"),
    },
    "tips_service_1968": {"noncash_tips": _NONCASH},
}

_ANY_CATCH_SHARE = _is(
    "fishing_catch_share_arrangement",
    "meets_former_test",
    "meets_former_test_only",
    "meets_current_test_only",
)
_CURRENT_SHARE = _is(
    "fishing_catch_share_arrangement",
    "meets_former_test",
    "meets_current_test_only",
)
#: 410(a)(3)(A) from 1988: a child under 18 "in the employ of his father or
#: mother". A corporation is neither.
_CHILD_UNDER_18 = _all(_CHILD, Not(_CORPORATION), Younger(18))
#: 410(a)(3)(A) to 1988: a child of the employer, who isn't a corporation,
#: under 21, and under 18 in 1988.
_CHILD_OF_AN_OWNER = _all(
    _CHILD,
    Not(_CORPORATION),
    _any(
        _all(Younger(21), InYears(1968, 1987)),
        _all(Younger(18), InYears(1988, 1988)),
    ),
)
_CHILDREN_LEFT_OUT = date(1986, 4, 7)
_AMENDED_IN_1976 = date(1976, 10, 4)
_FICA = _yes("payor_treated_as_fica")
#: A share that the former test reaches. The act of 1996 put its own test in
#: the place of the former one for pay from 1985, unless the payor treated the
#: pay as subject to FICA tax. A share that meets both tests is reached either
#: way, so it doesn't need the treatment.
_FORMER_SHARE = _any(
    _is("fishing_catch_share_arrangement", "meets_former_test"),
    _all(
        _is("fishing_catch_share_arrangement", "meets_former_test_only"),
        _any(InYears(1968, 1984), _FICA),
    ),
)
#: A share that 410(a)(20) describes, by the test for its year and payor.
_DESCRIBED_SHARE = _any(
    _FORMER_SHARE,
    _all(_CURRENT_SHARE, Not(_FICA), InYears(1985, 1994)),
)
_VENDOR = _is("newspaper_service_arrangement", "fixed_price_vendor")
_DELIVERY = _is("newspaper_service_arrangement", "delivery")
_MINOR = Younger(18)
_ADULT = Not(Younger(18))
# These two cases hold the open question of the general route before 1996, so
# they read the status under 410(j) alone.
_DIRECT_SELLER_OPEN = _all(
    _MINOR,
    _yes("direct_seller_contract"),
    _EMPLOYEE_410J,
    _from(date(1983, 1, 1)),
)
_NEWSPAPER_CASES: _Cases = {
    "under_18_delivery": _all(_MINOR, EMPLOYEE, _DELIVERY),
    # For an adult 410(q) changes nothing: either way the pay isn't wages and
    # is covered as self-employment.
    "fixed_price_vendor_adult": _all(_ADULT, _EMPLOYEE_410J, _VENDOR),
    "fixed_price_vendor_minor": _all(_MINOR, EMPLOYEE, _VENDOR),
}
# A title V contract is recorded even if the worker was also admitted
# temporarily for farm work, so it doesn't show that the worker wasn't.
_TEMPORARY_FARM = FactIs(
    "temporary_farm_admission", ("temporary_admission",), ("title_v_contract",)
)

_TRADE_ROWS: dict[str, _Cases] = {
    "agricultural_share_service_1968": {
        "qualifying_sharefarmer_arrangement": _yes(
            "agricultural_share_arrangement"
        ),
    },
    "fishing_crew_share_service_1968": {
        "child_of_parent_from_1986_04_07": _all(
            _CHILD_OF_AN_OWNER, _from(_CHILDREN_LEFT_OUT)
        ),
        "share_treated_as_fica_received_before_1976": _all(
            _FICA, InYears(1968, 1975)
        ),
        # The share depends on the catch, so nobody received it before the
        # work was done.
        "share_treated_as_fica_received_in_1976_before_10_04": _all(
            _FICA,
            InYears(1976, 1976),
            ServedBefore(_AMENDED_IN_1976),
            NotExpressed(
                "No fact records the day in 1976 on which the share was "
                "received."
            ),
        ),
        "child_of_parent_before_1986_04_07": _all(
            _CHILD_OF_AN_OWNER,
            ServedBefore(_CHILDREN_LEFT_OUT),
            _DESCRIBED_SHARE,
        ),
        "catch_share_1996_clarification": _all(
            _CURRENT_SHARE, Not(_FICA), InYears(1985, 1988)
        ),
        "catch_share_former_test": _FORMER_SHARE,
    },
    "fishing_crew_share_service_1989": {
        "child_under_18_for_parent": _CHILD_UNDER_18,
        "catch_share_1996_clarification": _all(_CURRENT_SHARE, Not(_FICA)),
        # The case before it holds every share that meets the current test and
        # that the payor didn't treat as FICA pay. A share that meets both
        # tests and gets past that case was so treated. With the treatment
        # unknown, one of the two cases holds either way.
        "catch_share_payor_treated_as_fica": _FORMER_SHARE,
    },
    "fishing_crew_share_service_1995": {
        "child_under_18_for_parent": _CHILD_UNDER_18,
        "qualifying_catch_share_arrangement": _CURRENT_SHARE,
    },
    "newspaper_service_1968": {
        **_NEWSPAPER_CASES,
        "minor_carrier_direct_seller_after_1982_open": _all(
            _DIRECT_SELLER_OPEN, _DELIVERY
        ),
        "minor_vendor_direct_seller_after_1982_open": _all(
            _DIRECT_SELLER_OPEN, _VENDOR
        ),
    },
    "newspaper_service_1996": {
        **_NEWSPAPER_CASES,
        "section_3508_direct_seller": _yes("newspaper_distributor_contract"),
    },
    "communist_organization_service_1968": {
        "registered_organization_quarter_before_1978": _all(
            _is(
                "communist_organization_registration",
                "in_every_service_quarter",
            ),
            ServedBefore(date(1978, 1, 1)),
        ),
        "registered_organization_employer": _all(
            _is(
                "communist_organization_registration",
                "in_every_service_quarter",
                "in_service_year_only",
            ),
            _from(date(1978, 1, 1)),
        ),
    },
    "communist_organization_service_2014_1219": {},
    "foreign_agricultural_service_1968": {
        "title_v_contract_worker_before_1984_07_18": _all(
            _is("temporary_farm_admission", "title_v_contract"),
            ServedBefore(date(1984, 7, 18)),
        ),
        "temporary_agricultural_admission_agricultural_labor": _all(
            _TEMPORARY_FARM, _FARM_LABOR
        ),
        "temporary_agricultural_admission_other_service": _all(
            _TEMPORARY_FARM, _is("agricultural_service", "none")
        ),
    },
}

_FOREIGN_CRAFT = _is("craft_service", "foreign_craft_outside")
_EXCEPTED_FOREIGN = _is(
    "foreign_government_service", "direct", "qualifying_instrumentality"
)
_DESIGNATED = _is("international_organization_service", "designated")
_COUNCIL_MEMBER = _is("tribal_council_service", "member")
_COUNCIL = _is("tribal_council_service", "member", "head")
_RECOGNIZED = _yes("tribal_federal_recognition")
_AGREEMENT_IN_EFFECT = _is("tribal_coverage_agreement", "in_effect")
# Prior work is included only if the taxes on it were paid in time.
_PRIOR_WORK_INCLUDED = _all(
    _is("tribal_coverage_agreement", "names_prior_period"),
    _yes("tribal_taxes_timely_paid"),
)


def _visa(*classes: str) -> Every:
    return _all(
        _ALIEN, _is("visa_status", *classes), _yes("visa_purpose_service")
    )


_INTERNATIONAL_CASES: _Cases = {
    "us_citizen_in_united_states": _all(
        _CITIZEN, _DESIGNATED, IN_UNITED_STATES
    ),
    "designated_international_organization": _DESIGNATED,
}
_RAILROAD_WORK: _Cases = {
    "railroad_act_service": _yes("railroad_covered_service")
}

_FOREIGN_AND_OTHER_ROWS: dict[str, _Cases] = {
    "foreign_government_service_1968": {
        "us_citizen_in_united_states": _all(
            _CITIZEN, _EXCEPTED_FOREIGN, IN_UNITED_STATES
        ),
        "direct_foreign_government": _is(
            "foreign_government_service", "direct"
        ),
        "qualifying_wholly_owned_instrumentality": _is(
            "foreign_government_service", "qualifying_instrumentality"
        ),
    },
    "foreign_vessel_aircraft_service_1968": {
        "foreign_craft_noncitizen": _all(_FOREIGN_CRAFT, _NOT_CITIZEN),
        "foreign_craft_non_american_employer": _all(
            _FOREIGN_CRAFT, _is("american_employer", False)
        ),
    },
    "guam_philippines_temporary_service_1968": {
        "philippine_resident_h2_in_guam": _all(
            _is("country_of_residence", "philippines"),
            _is("place_of_work", "guam"),
            _is("visa_status", "h2"),
        ),
    },
    "international_organization_service_1968": _INTERNATIONAL_CASES,
    "international_organization_service_1995": {
        **_INTERNATIONAL_CASES,
        "transferred_federal_employee_410r": _yes(
            "transferred_under_section_3582"
        ),
    },
    "nonresident_alien_service_1968": {
        "f1_j1_admission_purpose_service": _visa("f1", "j1"),
    },
    "nonresident_alien_vocational_service_1968": {},
    "nonresident_alien_vocational_service_1987": {
        "m1_admission_purpose_service_start_open": _visa("m1"),
    },
    "nonresident_alien_vocational_service_1988_1110": {
        "m1_admission_purpose_service": _visa("m1"),
    },
    "nonresident_alien_cultural_exchange_service_1968": {},
    "nonresident_alien_cultural_exchange_service_1994_1001": {
        "q_cultural_exchange_program_service": _visa("q1"),
    },
    "railroad_1968_2026": _RAILROAD_WORK,
    "state_local_territories_history_open": {},
    "tribal_council_service_1968": {
        "later_418a_retroactive_coverage": _PRIOR_WORK_INCLUDED,
        "federally_recognized_council_member": _all(
            _COUNCIL_MEMBER, _RECOGNIZED
        ),
    },
    "tribal_council_service_2018_0920": {
        "section_418a_agreement_inclusion": _AGREEMENT_IN_EFFECT,
        "section_418a_retroactive_inclusion": _PRIOR_WORK_INCLUDED,
        "no_section_418a_inclusion": _all(
            _COUNCIL,
            _RECOGNIZED,
            Not(_any(_AGREEMENT_IN_EFFECT, _PRIOR_WORK_INCLUDED)),
        ),
    },
}


def _mixed(value: str) -> FactIs:
    # A split that isn't recorded can be any of the kinds that a case names.
    return FactIs("mixed_work_in_job", (value,), ("split_not_recorded",))


_MIXED_WORK_ROWS: dict[str, _Cases] = {
    "included_and_excluded_service_1968": {
        "railroad_service_in_pay_period": _mixed("with_railroad_work"),
        "one_half_or_more_included": _mixed("covered_half_or_more"),
        "more_than_one_half_excluded": _mixed("excluded_more_than_half"),
    },
}

_FEE_BASIS = _yes("public_office_fee_basis")
_OFFICE = _yes("public_office_functions")
_ELECTED_OUT = _yes("public_office_1968_exemption_election")
_SECT = _yes("sect_exemption_1402g")
#: 1402(g)(5) has no date of its own, so it binds from its enactment.
_SECT_LIMIT_ENACTED = date(1986, 10, 22)
_SE_ALIEN_CASES: _Cases = {
    "foreign_agreement_sole_coverage": _FOREIGN_LAWS_ONLY,
    "territorial_resident": _all(_NOT_CITIZEN, _FOUR_TERRITORIES),
    "nonresident_alien_individual": _ALIEN,
}

_SELF_EMPLOYMENT_ROWS: dict[str, _Cases] = {
    "se_ordinary_employee_1968_2026": {
        "not_employee_service": Not(EMPLOYEE),
        "adult_fixed_price_vendor": _all(_ADULT, _VENDOR),
        "sharefarmer": _yes("agricultural_share_arrangement"),
        "us_citizen_foreign_government": _all(
            _CITIZEN, _EXCEPTED_FOREIGN, IN_UNITED_STATES
        ),
        "us_citizen_international_organization": _all(
            _CITIZEN, _DESIGNATED, IN_UNITED_STATES
        ),
        "ministry_or_order_duties": _is(
            "ministerial_service", "minister", "order_duties"
        ),
        "fee_basis_state_local_position": _all(_OUTSIDE_AGREEMENT, _FEE_BASIS),
        "small_boat_fishing": _ANY_CATCH_SHARE,
        "electing_church_employee": _all(_ELECTING_CHURCH, _SERVED_FROM_1984),
    },
    "se_base_definition_1968_2026": {
        "outside_own_trade_or_business_and_partnership": _is(
            "trade_or_business", "neither"
        ),
    },
    "se_religious_sect_1968_1985": {
        "sect_member_church_employee_income_open": _all(
            _ELECTING_CHURCH, _SERVED_FROM_1984, _SECT
        ),
        "effective_1402g_exemption": _SECT,
    },
    "se_religious_sect_1986_1989": {
        "sect_member_church_employee_income_before_1986_10_22": _all(
            _ELECTING_CHURCH, _SECT, ServedBefore(_SECT_LIMIT_ENACTED)
        ),
        "sect_member_church_employee_income_from_1986_10_22": _all(
            _ELECTING_CHURCH, _SECT, _from(_SECT_LIMIT_ENACTED)
        ),
        "effective_1402g_exemption": _SECT,
    },
    "se_religious_sect_1990_2026": {"effective_1402g_exemption": _SECT},
    "se_nonresident_alien_1968_1983": _SE_ALIEN_CASES,
    "se_nonresident_alien_1983_2026": {
        **_SE_ALIEN_CASES,
        "cnmi_noncitizen_resident": _all(_NOT_CITIZEN, _MARIANAS),
        "section_433_agreement": _all(
            _ALIEN,
            _is(
                "social_security_agreement_coverage", "united_states_coverage"
            ),
        ),
    },
    "se_public_office_1968_2026": {
        "public_law_90_248_election": _all(
            _STATE_OR_LOCAL, _ELECTED_OUT, _FEE_BASIS
        ),
        "state_local_fee_basis_office": _all(
            _OUTSIDE_AGREEMENT, Not(_ELECTED_OUT), _FEE_BASIS, _OFFICE
        ),
        "public_office_functions": _OFFICE,
    },
    "se_railroad_employee_1968_2026": _RAILROAD_WORK,
    "se_treaty_fishing_1968_2026": {
        "section_7873_exempt_income": _is("fishing_rights_income", "exempt"),
        "section_7873c2_de_minimis_amount": _is(
            "fishing_rights_income", "exempt_but_for_de_minimis"
        ),
    },
}

#: The condition of every mapped case, by ``rule_id`` and ``case_id``.
CONDITIONS: Mapping[str, Mapping[str, Condition]] = MappingProxyType(
    {
        rule_id: MappingProxyType(dict(cases))
        for group in (
            _FEDERAL_ROWS,
            _STATE_LOCAL_ROWS,
            _ELECTION_ROWS,
            _NONPROFIT_ROWS,
            _RELIGIOUS_ROWS,
            _CHURCH_ROWS,
            _SCHOOL_ROWS,
            _FAMILY_ROWS,
            _PAY_ROWS,
            _TRADE_ROWS,
            _FOREIGN_AND_OTHER_ROWS,
            _MIXED_WORK_ROWS,
            _SELF_EMPLOYMENT_ROWS,
        )
        for rule_id, cases in group.items()
    }
)

#: Families whose rows assume that the work is of their kind, or whose open
#: rows name nobody. Each says when the family says anything at all.
_ENTRY: Mapping[str, Condition] = MappingProxyType(
    {
        "agricultural_service": FARM_WORK,
        "agricultural_share_service": _yes("agricultural_share_arrangement"),
        "domestic_service": DOMESTIC_WORK,
        "fishing_crew_share_service": _ANY_CATCH_SHARE,
        "self_employment_church_sect_exemption": _SECT,
        "state_local_territorial_service": _is(
            "government_level",
            "district_of_columbia",
            "guam",
            "american_samoa",
            "northern_mariana_islands",
        ),
        "statutory_homeworker_service": HOME_WORKERS_WORK,
        "tips_service": _yes("tip_income"),
    }
)

_CHARITY = _is("employer_exempt_status", "section_501c3")

#: Rows whose residual reaches none of these workers, whatever isn't recorded.
#: A 501(c)(3) organization's certificate is of one of the kinds that the
#: cases name, or there is none, and it reaches the worker or doesn't.
_NO_RESIDUAL: Mapping[str, Condition] = MappingProxyType(
    {"nonprofit_1968_1977": _CHARITY, "nonprofit_1978_1983": _CHARITY}
)

#: The families whose every case has a condition here.
MAPPED_FAMILIES = frozenset(
    {
        "agricultural_service",
        "agricultural_share_service",
        "casual_service",
        "clergy_religious_service",
        "college_club_domestic_service",
        "communist_organization_service",
        "domestic_service",
        "electing_church_employee_service",
        "election_work",
        "family_service",
        "federal_retirement_service",
        "fishing_crew_share_service",
        "foreign_agricultural_service",
        "foreign_government_service",
        "foreign_vessel_aircraft_service",
        "guam_philippines_temporary_service",
        "included_and_excluded_service",
        "international_organization_service",
        "newspaper_service",
        "nonprofit_service",
        "nonresident_alien_cultural_exchange_service",
        "nonresident_alien_service",
        "nonresident_alien_vocational_service",
        "railroad_service",
        "religious_order_vow_of_poverty",
        "section_218_and_mandatory_state_local",
        "self_employment_base_definition",
        "self_employment_church_sect_exemption",
        "self_employment_employee_definition",
        "self_employment_nonresident_alien",
        "self_employment_public_office",
        "self_employment_railroad_service",
        "self_employment_treaty_fishing",
        "state_local_territorial_service",
        "statutory_homeworker_service",
        "student_nurse_service",
        "student_service",
        "tips_service",
        "tribal_council_service",
    }
)

_NET_EARNINGS = (
    "It says what counts in net earnings from self-employment (411(a)), or "
    "in whose hands. No exclusion of steps 1 to 7 and no row of step 8 "
    "reads it. A classifier must not call a self-employment component "
    "covered as if this family had been checked."
)

#: The registry's other families, each with the reason it's left out.
UNMAPPED_FAMILIES: Mapping[str, str] = MappingProxyType(
    {
        "self_employment_units": "Its minimums and units apply to a whole "
        "person-year.",
        "self_employment_optional_methods": "Its amounts apply to a whole "
        "person-year.",
        **{
            f"self_employment_{name}": _NET_EARNINGS
            for name in (
                "capital_gains_and_nol",
                "clergy_gross_concept",
                "community_income",
                "conservation_reserve",
                "director_income_timing",
                "farm_rental_participation",
                "foreign_911_income",
                "health_insurance_deduction",
                "insurance_termination",
                "limited_partner",
                "options_dealers",
                "partner_death",
                "passive_income",
                "possessions_931_income",
                "puerto_rico_income",
                "qualified_joint_venture",
                "rental_income",
                "retired_partner",
            )
        },
    }
)

#: SHA-256 of each mapped row's case words, as reviewed. ``words_digest``
#: computes them. Change one only after reviewing the new words.
_REVIEWED_WORDS: Mapping[str, str] = MappingProxyType(
    {
        "agricultural_service_1968": (
            "e220d3388145637ae9be923c14c5b4b10e3fa24da5f1de39952fe6c7f0505ac1"
        ),
        "agricultural_service_1988": (
            "a11d2b0d530de2bd46e41a2d3157e42b646475d80162018bcc7821f73a025668"
        ),
        "agricultural_share_service_1968": (
            "fc2055e9f98eebc5da302d09f0021a2e84309fd1ee3e4b686e7840c797505d45"
        ),
        "casual_service_1968": (
            "ce4afe7191a91e7e8c1ca2be49ae482ff1b478ce8bbbfc88bef8decb62be9efa"
        ),
        "casual_service_1978": (
            "b781de80a5b019616faf0022e21f37b5db52a33585566fc32afcd0ca59f71a27"
        ),
        "clergy_1968_1972": (
            "6a2d0813ff55ed8f690b5ef6bf617a7237f4cc481d50a24ad7ea8b21a05cf004"
        ),
        "clergy_1973_1981": (
            "0105514fe83602056ee390c9797851b6bc2dcce130d5c1be7fd7d01d8c408b29"
        ),
        "clergy_1982_2026": (
            "4868a6eaabbe788a06fafcf51d43971f4d0e2b0081eeca6307c1a440fc50be84"
        ),
        "college_club_domestic_service_1968": (
            "539ddceb7c81d15a0c12355e8c0e0b50dc65c88c4bd45594e4c34efad5ec77d6"
        ),
        "communist_organization_service_1968": (
            "c9067b1e147a621ef01dcd81aab5241c2ebe5f2c2028f018b99994c4296542b1"
        ),
        "communist_organization_service_2014_1219": (
            "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a"
        ),
        "domestic_service_1968": (
            "1cdc630429283b6515a2b69821d98787b584590848a204124e6120fae23f5053"
        ),
        "domestic_service_1994": (
            "c4ccd7436b4b7f22be14442efff1d735312b027d2efb71564c9ee2229a9b8b17"
        ),
        "domestic_service_1995": (
            "109450b3f72650d15c47915ff4b62038794b6c4a6fe845675388d1dd052be7bf"
        ),
        "electing_church_1968_1983": (
            "bad1f7cc467ecd6048b1a45609327c7afe55b7d5d4e5cba1fde3639e7615edfe"
        ),
        "electing_church_1984_1985": (
            "84e55e551f2b7b1bd3af853214eef6af803286876e44db3c09d8169fa0dadb17"
        ),
        "electing_church_1986_2026": (
            "84e55e551f2b7b1bd3af853214eef6af803286876e44db3c09d8169fa0dadb17"
        ),
        "election_work_1968": (
            "956d4cb8d40b2609bb66a829e3c6923e0b1147b4a7ec7b78cc6d7d8d9025a8ed"
        ),
        "election_work_1978": (
            "cb56863e5f8544a500d29dfae9bf7fe300a90ce346d6ce77e44f9ad8331ab1da"
        ),
        "election_work_1991_0702": (
            "9bde940640813e2339dc67aa2ea2f6acedd50638607b08bbe87ec41a7639745f"
        ),
        "election_work_1995": (
            "9bde940640813e2339dc67aa2ea2f6acedd50638607b08bbe87ec41a7639745f"
        ),
        "family_service_1968": (
            "d9ed17b3aafbba82fcbc768c6b102359b7df3cbda62dd7ae5cd28b084f7071cc"
        ),
        "family_service_1988": (
            "424fa370dc49502af25483879990042bb6ea3f7b1044ac4cf4cdd0862a12d78e"
        ),
        "federal_1968_1972": (
            "0acf681865b5fd4a1ddd360b2b84afedc382e7c4d2eef121f567916ea5af0f49"
        ),
        "federal_1973_1983": (
            "3393f8635c00f8c24322db33cc84308e03e1018be18af3fd37ffc54dc4d69ba3"
        ),
        "federal_1984_1986": (
            "cb2c6aa7dcb53fc9f765157dba42ffa69721192330ef3b4bd3ee426b03fa11d1"
        ),
        "federal_1987_2026": (
            "1b0d2dd9c7fb22ac5541039cea37a830548879e4c52606d1ced5c41675ab58f3"
        ),
        "fishing_crew_share_service_1968": (
            "2ad11c48b08a465a4993b2e492b6a3732ac180b0f4d121edb102a9cff05024d0"
        ),
        "fishing_crew_share_service_1989": (
            "78796a54fda9cc6df213dd8ffa4df6e21c1943ab85fd246b62729128979ccc2a"
        ),
        "fishing_crew_share_service_1995": (
            "c45bcac943310cb36aba94f0773dc3748ab148aa607ecb0a388d8a60fc13aa5f"
        ),
        "foreign_agricultural_service_1968": (
            "e033a5171d387330da9e93d0561297cacdc609519afc52a2cb27366c667388b5"
        ),
        "foreign_government_service_1968": (
            "9bac63cb943d8fba338bb349738846339974b02d7b8558ab42c20c081fb81a41"
        ),
        "foreign_vessel_aircraft_service_1968": (
            "c91c87458d1f65707b2a3e73c42664aeca436f8d6fd989578fe6212963598aa7"
        ),
        "guam_philippines_temporary_service_1968": (
            "dd0acfa1843d7bf309c11ddb980242f27c264269e8e993d432bc5637d9ee1b92"
        ),
        "included_and_excluded_service_1968": (
            "d845f7f7af99d5eb5799834004c7f9c0d5cccefa9e0e6cb5cf952de3d0544434"
        ),
        "international_organization_service_1968": (
            "27a527388100074fe0f4eb45a71e624d94f6800162e080007e78a785500a8445"
        ),
        "international_organization_service_1995": (
            "86f748e687de3886febf1d64eeb1b99c5a6d6c744c53dc63b8934fe4502d8996"
        ),
        "newspaper_service_1968": (
            "2bc33d087b8452569192bc7f61ad62f2efbd4d135788b360cbc533c6b1dd830d"
        ),
        "newspaper_service_1996": (
            "fd7e158e2125a47cf0de775d908fe68cf87d6b3c3b7722d8a67aa2624863d143"
        ),
        "nonprofit_1968_1977": (
            "e99632c61e5c78c3d3d1aed8172d4e10ce0a5c8ff1b47421afa9e7105bc775ba"
        ),
        "nonprofit_1978_1983": (
            "8fb4a47fdef37017c72769dce03c7a52e1f55ab0ba72970113a312b18a40cced"
        ),
        "nonprofit_1984_2026": (
            "c3a8299b8afcddb23225df5df687adfc3505e64c7b21a5508005d24a4f6c3688"
        ),
        "nonresident_alien_cultural_exchange_service_1968": (
            "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a"
        ),
        "nonresident_alien_cultural_exchange_service_1994_1001": (
            "2508b7d9494fd2aea5ae9146beb96567eddeed468000b226dc23bcad0abee31f"
        ),
        "nonresident_alien_service_1968": (
            "fd40f23f858b7eff2a574e0e3b755e08136ed3d3bf9cff419a698a5bd9c11604"
        ),
        "nonresident_alien_vocational_service_1968": (
            "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a"
        ),
        "nonresident_alien_vocational_service_1987": (
            "8e16dfad88c6a5bc08380d28827348a43e1d507b7f15941990c862ff1a9804b9"
        ),
        "nonresident_alien_vocational_service_1988_1110": (
            "2bffdc00a3d3816e8481fef22beac7782ad5f37bb0cf5be19fc22b866982caff"
        ),
        "railroad_1968_2026": (
            "37f0680399230eb3e2b0e8e2c9931753b3ad8ac5ff537d42854d872ac6b9cb4e"
        ),
        "religious_order_1968_1983": (
            "adccb7328bf3fe24117c2660473bd3823003aaff4cb88c9c4bc898fd979ef15f"
        ),
        "religious_order_1984_2026": (
            "8168caff27ebc6c5739e24b85f4ce98e9707adc736675a03693158535608fa40"
        ),
        "se_base_definition_1968_2026": (
            "57dcee8d77142bfb8893edab12bb952c7fc1412d214093b807dccb3fc330392d"
        ),
        "se_nonresident_alien_1968_1983": (
            "b23a2b0ac3d4b0735899d1df5453f6c704f027d26d4036e0ebda1078c3fa06cf"
        ),
        "se_nonresident_alien_1983_2026": (
            "0846de12dcaa46218db22978d8ebaf2e58fb3a66c57806beab8204bfde900b27"
        ),
        "se_ordinary_employee_1968_2026": (
            "3dcf324760da906f178d346310fb2d0a4eff689a2767a6c2f1969376be17b9b5"
        ),
        "se_public_office_1968_2026": (
            "882385f4552d91a69a371747cf3c7196410f21b750e671135851bf45d6b389b2"
        ),
        "se_railroad_employee_1968_2026": (
            "37f0680399230eb3e2b0e8e2c9931753b3ad8ac5ff537d42854d872ac6b9cb4e"
        ),
        "se_treaty_fishing_1968_2026": (
            "8f30ff08a25760e0db29d16d603304470a170849ba55d9d3bf1891eab8ca66f0"
        ),
        "se_religious_sect_1968_1985": (
            "0a0a66239e7060b2380e2a04e165fa7f1028a29ea4ef164861b5560e55c79331"
        ),
        "se_religious_sect_1986_1989": (
            "40c99db3c6356598c6d26742e162769fd7d310ad907037c86be251def800d8b7"
        ),
        "se_religious_sect_1990_2026": (
            "7f26cacd600a3548a89a3848975c00e0dae43a434a369eff6484d4153a9121df"
        ),
        "state_local_1968_1983": (
            "d3b3eea3cec280667e4da49240fbe9cee5e67e1cc593712b804b8a03053ceb1a"
        ),
        "state_local_1983_1991": (
            "3f24aea00f658718c64c4247fb6bd71f8588ed491d26db9a38e187479d58de70"
        ),
        "state_local_1991_2026": (
            "8138e22171b190900b690093a9c7140dd4a2b6e0009b8564fbeba54c348fc249"
        ),
        "state_local_territories_history_open": (
            "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a"
        ),
        "statutory_homeworker_service_1968": (
            "36c506b95d208d745dfc4e53634a420410ae43245f149c3954dfd58ae590968f"
        ),
        "statutory_homeworker_service_1978": (
            "36c506b95d208d745dfc4e53634a420410ae43245f149c3954dfd58ae590968f"
        ),
        "student_nurse_service_1968": (
            "0ef011e440f154a8a56c678a82318eff86642ff9c575c6e381e0598e6d6a3479"
        ),
        "student_service_1968": (
            "f9f173cc605a0c13b213169ffdaac1706b92c8193fb55fe6031ff3eec2d7eeb3"
        ),
        "student_service_1973": (
            "9a71e58996aed5a59921ecaced865163edb9d89849fa62824e530dc23f36986a"
        ),
        "tips_service_1968": (
            "5cb3e7d4328edcddefc6d7c84025f24821a3847581c1d728c4afd737c3ad3ddc"
        ),
        "tribal_council_service_1968": (
            "b2ca941f8126157a5926e43dcb03fb027cea11de78efdab7489cacd8d3b7cbd2"
        ),
        "tribal_council_service_2018_0920": (
            "5d3a4003c26e42b78039862d37130c83fc5743b7b01fbf77d5e68ccb6ff77157"
        ),
    }
)


def words_digest(rule: CoverageRule) -> str:
    """The SHA-256 of a row's case IDs and the words of their conditions."""
    words = {case["case_id"]: dict(case["when"]) for case in rule.cases}
    text = json.dumps(words, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def check_conditions(registry: CoverageRegistry) -> None:
    """Raise if the registry has a family, case or wording unknown here.

    It also refuses a condition whose row or case the registry lacks.
    """
    problems: list[str] = []
    for family in registry.families:
        if family not in MAPPED_FAMILIES | UNMAPPED_FAMILIES.keys():
            problems.append(f"family {family} is neither mapped nor excused")
    for family in MAPPED_FAMILIES | UNMAPPED_FAMILIES.keys():
        if family not in registry.families:
            problems.append(f"family {family} isn't in the registry")
    rules = {
        rule.rule_id: rule
        for rule in registry.rules
        if rule.family in MAPPED_FAMILIES
    }
    for rule_id in sorted(rules.keys() ^ CONDITIONS.keys()):
        where = "no conditions" if rule_id in rules else "no such row"
        problems.append(f"{rule_id}: {where}")
    for rule_id in sorted(rules.keys() & CONDITIONS.keys()):
        rule = rules[rule_id]
        case_ids = {case["case_id"] for case in rule.cases}
        for case_id in sorted(case_ids ^ CONDITIONS[rule_id].keys()):
            where = "no condition" if case_id in case_ids else "no such case"
            problems.append(f"{rule_id}/{case_id}: {where}")
        if words_digest(rule) != _REVIEWED_WORDS.get(rule_id):
            problems.append(f"{rule_id}: its words aren't the reviewed ones")
    if problems:
        raise ConditionMappingError("; ".join(problems))


def condition(rule_id: str, case_id: str) -> Condition:
    """The condition of one mapped case."""
    try:
        return CONDITIONS[rule_id][case_id]
    except KeyError as exc:
        raise ConditionMappingError(
            f"no condition for {rule_id}/{case_id}"
        ) from exc


def unexpressed_cases() -> Mapping[tuple[str, str], str]:
    """Cases that are never true here, by row and case, with the reason."""
    reasons: dict[tuple[str, str], str] = {}
    for rule_id, cases in CONDITIONS.items():
        for case_id, tree in cases.items():
            for node in tree.walk():
                if isinstance(node, NotExpressed):
                    reasons[rule_id, case_id] = node.reason
                elif isinstance(node, Unrecorded):
                    reasons[rule_id, case_id] = (
                        "The case records that a fact isn't established: "
                        f"{node.name}."
                    )
    return MappingProxyType(reasons)


def evaluate(
    test: Condition,
    component: EarningsComponent,
    span: ServiceSpan | None = None,
) -> Truth:
    """A condition's value for the work in a span, or for all the work.

    Without a span, the value is the one that every run of the job's months
    gives, and unknown if they differ.
    """
    spans = component.service_spans() if span is None else (span,)
    values = {test.evaluate(component, part) for part in spans}
    return values.pop() if len(values) == 1 else Truth.UNKNOWN


def family_entry(
    family: str, component: EarningsComponent, span: ServiceSpan | None = None
) -> Truth:
    """Whether a mapped family says anything about the component.

    It's true for a family whose own cases test everything they need.
    """
    if family not in MAPPED_FAMILIES:
        raise ConditionMappingError(f"not a mapped family: {family!r}")
    if family not in _ENTRY:
        return Truth.TRUE
    return evaluate(_ENTRY[family], component, span)


def family_entry_facts(family: str) -> frozenset[str]:
    """The facts that ``family_entry`` reads, none if it's always true."""
    if family not in MAPPED_FAMILIES:
        raise ConditionMappingError(f"not a mapped family: {family!r}")
    return _ENTRY[family].facts if family in _ENTRY else frozenset()


def case_truths(
    rule: CoverageRule,
    component: EarningsComponent,
    span: ServiceSpan | None = None,
) -> Mapping[str, Truth]:
    """Every case of a mapped row, in precedence order, with its value."""
    return MappingProxyType(
        {
            case["case_id"]: evaluate(
                condition(rule.rule_id, case["case_id"]), component, span
            )
            for case in rule.cases
        }
    )


@dataclass(frozen=True)
class ReachableOutcome:
    """An outcome that a row can still give.

    ``case_id`` is None for the row's residual, and for a row whose whole
    question is open. ``open_question`` marks a question of law that the
    registry leaves open. ``truth`` is ``TRUE`` for the last outcome, the
    one that decides if no earlier one does, and ``UNKNOWN`` for others.
    """

    rule_id: str
    case_id: str | None
    consequence: str
    defers_to: tuple[str, ...]
    open_question: bool
    truth: Truth


def reachable_outcomes(
    rule: CoverageRule,
    truths: Mapping[str, Truth],
    component: EarningsComponent | None = None,
) -> tuple[ReachableOutcome, ...]:
    """What a row can give: the first match wins, so stop at a true case.

    One outcome means that the row is settled. The residual is reachable
    only if no case is true. Two outcomes can share a consequence, and then
    it doesn't matter which one decides.

    Unknown cases can still cover every worker between them. Given the
    component, the residual is left out if ``_NO_RESIDUAL`` says that they do.
    """
    if truths.keys() != {case["case_id"] for case in rule.cases}:
        raise ConditionMappingError(f"{rule.rule_id}: give every case's value")
    if rule.open_reason is not None:
        return (
            ReachableOutcome(rule.rule_id, None, "open", (), True, Truth.TRUE),
        )
    found = []
    for case in rule.cases:
        truth = truths[case["case_id"]]
        if truth is Truth.FALSE:
            continue
        found.append(
            ReachableOutcome(
                rule.rule_id,
                case["case_id"],
                case["consequence"],
                tuple(case.get("defers_to", ())),
                "open_reason" in case,
                truth,
            )
        )
        if truth is Truth.TRUE:
            return tuple(found)
    if (
        found
        and component is not None
        and rule.rule_id in _NO_RESIDUAL
        and evaluate(_NO_RESIDUAL[rule.rule_id], component) is Truth.TRUE
    ):
        return tuple(found)
    residual = rule.residual_default
    found.append(
        ReachableOutcome(
            rule.rule_id,
            None,
            residual["consequence"],
            tuple(residual.get("defers_to", ())),
            False,
            Truth.TRUE,
        )
    )
    return tuple(found)


def row_segments(
    rules: Iterable[CoverageRule], component: EarningsComponent
) -> tuple[tuple[CoverageRule, ServiceSpan], ...]:
    """Each row with each span of the job's months that it can govern.

    ``rules`` is one family's rows for the income year, as
    ``CoverageRegistry.lookup`` returns them. A row dated by service governs
    its own days. A row dated by payment or by taxable year governs the
    whole year. Each span is cut again at every date that one of the row's
    cases names, so no such condition is unknown within a segment.
    """
    segments = []
    for rule in rules:
        cuts = sorted(
            day
            for case in rule.cases
            for day in condition(rule.rule_id, case["case_id"]).boundaries
        )
        for span in component.service_spans():
            first, last = span.first_day, span.last_day
            if rule.date_axis == "service_date":
                first = max(first, rule.effective_start)
                last = min(last, rule.effective_end)
            if first > last:
                continue
            for cut in cuts:
                if first < cut <= last:
                    segments.append(
                        (rule, ServiceSpan(first, cut - timedelta(days=1)))
                    )
                    first = cut
            segments.append((rule, ServiceSpan(first, last)))
    return tuple(segments)
