"""Test one earnings record a person and year on INVENTED pay only."""

import random
from collections import Counter
from collections.abc import Mapping
from dataclasses import fields, replace
from fractions import Fraction
from itertools import product

import numpy as np
import pytest

from populace_dynamics.covered_payroll import (
    NoWeightError,
    PayrollAmounts,
    PayrollParameters,
    build_annual_payroll,
    compute_person_year,
)
from populace_dynamics.earnings_record import (
    LABELS,
    PayPart,
    PayYear,
    Share,
    earnings_record,
    earnings_records,
    person_year,
    work_earnings,
)
from populace_dynamics.track_b.ret_ledger import (
    WorkEarnings,
    countable_earnings,
)

# 26 U.S.C. 3101(a), 3111(a), 1401(a), 1402(a)(12), (b)(2), (j)(2)(B); the
# maximum is INVENTED.
PARAMETERS = PayrollParameters(
    100_000_00,
    Fraction(62, 1000),
    Fraction(62, 1000),
    Fraction(124, 1000),
    Fraction(153, 1000),
    400_00,
    100_00,
)

# Each row: kind, dollars, coverage, earnings test.
CASE_1 = (
    ("wage", 50_000, "covered_wage", "counts"),
    ("wage", 8_000, "noncovered", "counts"),
    ("self_employment", 12_000, "covered_self_employment", "counts"),
    ("self_employment", -2_000, "covered_self_employment", "counts"),
    ("wage", 3_000, "unresolved", "unresolved"),
)
CASE_2 = (
    ("wage", 20_000, "covered_wage", "counts"),
    ("self_employment", -5_000, "covered_self_employment", "counts"),
)
SMALL_BUSINESS = ("self_employment", 300, "covered_self_employment", "counts")
CHURCH_WAGE = ("church_wage", 200, "covered_self_employment", "counts")
NO_AMOUNT = ("wage", None, "covered_wage", "counts")


def pay_year(*rows, person_id="INVENTED", year=2020, weight=1, **changes):
    """Turn rows in dollars into one person's year of pay."""
    parts = tuple(
        PayPart(
            f"part {number}",
            kind,
            None if dollars is None else dollars * 100,
            coverage,
            earnings_test,
            "INVENTED",
        )
        for number, (kind, dollars, coverage, earnings_test) in enumerate(rows)
    )
    return PayYear(person_id, year, weight, parts, False, **changes)


def record_of(*rows):
    return earnings_record(pay_year(*rows), PARAMETERS)


def before_maximum(payroll):
    """Creditable pay before the yearly maximum, in dollars."""
    return (
        payroll.covered_employee_wages_uncapped
        + payroll.covered_seca_base_uncapped
    ) / 100


def after_maximum(payroll):
    return payroll.oasdi_person_taxable_payroll / 100


def total_of(record):
    return record.earnings_test.total / 100


def test_case_1_a_state_job_counts_and_unresolved_pay_stays_unknown():
    record = record_of(*CASE_1)
    assert record.refusal is None
    assert record.payroll.total_earnings == 71_000_00
    assert record.payroll.unresolved_earnings == 3_000_00
    assert before_maximum(record.payroll) == 59_235
    assert before_maximum(record.least) == after_maximum(record.least)
    assert after_maximum(record.least) == 59_235
    assert after_maximum(record.most) == 62_235
    test = record.earnings_test
    assert (test.wages, test.net_self_employment, test.total) == (None,) * 3
    (entry,) = test.unresolved
    assert entry.part_id == "part 4"
    assert entry.reason == "wage_eligibility_unresolved"
    assert entry.amount == 3_000_00

    last = (*CASE_1[-1][:3], "counts")
    counted = record_of(*CASE_1[:-1], last)
    assert counted.earnings_test.wages == 61_000_00
    assert counted.earnings_test.net_self_employment == 9_235_00
    assert total_of(counted) == 70_235
    assert counted.earnings_test.unresolved == ()


def test_case_2_a_net_loss_counts_in_full_and_reaches_the_ledger():
    record = record_of(*CASE_2)
    assert after_maximum(record.payroll) == 20_000
    assert record.earnings_test.net_self_employment == -5_000_00
    assert total_of(record) == 15_000
    monthly = (2_000_00,) * 10 + (0, 0)
    earnings = work_earnings(record, monthly, tuple(range(1, 13)), (3,))
    assert type(earnings) is WorkEarnings
    assert earnings.wages == (2_000,) * 10 + (0, 0)
    assert earnings.nese == -5_000
    assert earnings.self_employment_months == frozenset(range(1, 13))
    assert earnings.substantial_service_months == {3}
    assert countable_earnings(earnings, None) == 15_000
    # 12,000 to June, and six months of -5,000 / 12, each rounded down.
    assert countable_earnings(earnings, 7) == 9_498


@pytest.mark.parametrize(
    "more,least,most,total",
    [
        ((), "0", "0", "277.05"),
        (
            (("self_employment", 200, "unresolved", "counts"),),
            "0",
            "461.75",
            "461.75",
        ),
        ((("unknown", 200, "unresolved", "unresolved"),), "0", "477.05", None),
        # Nothing to resolve: the $400 still applies.
        ((("unknown", 0, "unresolved", "unresolved"),), "0", "0", None),
    ],
)
def test_case_3_the_400_dollars_apply_to_payroll_only(
    more, least, most, total
):
    record = record_of(SMALL_BUSINESS, *more)
    assert before_maximum(record.payroll) == 0
    assert after_maximum(record.least) == Fraction(least)
    assert after_maximum(record.most) == Fraction(most)
    if total is None:
        assert record.earnings_test.total is None
        (entry,) = record.earnings_test.unresolved
        assert entry.reason == "remuneration_type_unresolved"
    else:
        assert total_of(record) == Fraction(total)


def test_pay_of_unknown_type_could_lift_church_pay_over_100_dollars():
    record = record_of(
        ("church_wage", 50, "covered_self_employment", "counts"),
        ("unknown", 60, "unresolved", "unresolved"),
    )
    assert after_maximum(record.least) == 0
    # As church pay, 110 * 0.9235 = 101.585 would be creditable.
    assert after_maximum(record.most) == Fraction("106.175")


def test_one_unresolved_cent_is_a_gain_and_one_cent_less_a_loss():
    for cents, most in ((1, 1), (0, 0), (-1, 0)):
        part = PayPart("a", "unknown", cents, *["unresolved"] * 2, "INVENTED")
        pay = PayYear("INVENTED", 2020, 1, (part,), False)
        record = earnings_record(pay, PARAMETERS)
        assert record.least.oasdi_person_taxable_payroll == 0
        assert record.most.oasdi_person_taxable_payroll == most


def test_case_4_the_yearly_maximum_applies_to_payroll_only():
    record = record_of(
        ("wage", 105_000, "covered_wage", "counts"),
        ("self_employment", 20_000, "covered_self_employment", "counts"),
        ("wage", 3_000, "unresolved", "counts"),
    )
    assert total_of(record) == 126_470
    assert before_maximum(record.least) == 123_470
    assert before_maximum(record.most) == 126_470
    assert after_maximum(record.least) == 100_000
    assert after_maximum(record.most) == 100_000


@pytest.mark.parametrize(
    "business,expected", [(300, "461.75"), (-1_000, "-815.30")]
)
def test_case_5_church_pay_stays_apart_from_a_business(business, expected):
    record = record_of(
        CHURCH_WAGE, (*SMALL_BUSINESS[:1], business, *SMALL_BUSINESS[2:])
    )
    assert after_maximum(record.payroll) == Fraction("184.70")
    assert record.earnings_test.wages == 0
    assert total_of(record) == Fraction(expected)


def test_case_6_a_known_zero_is_zero_and_missing_pay_is_refused():
    zero = pay_year(person_id="zero", weight=3, known_zero=True)
    empty = pay_year(person_id="empty", weight=4)
    missing = pay_year(NO_AMOUNT, person_id="missing", weight=5)

    record = earnings_record(zero, PARAMETERS)
    assert record.payroll == record.least == record.most
    assert record.payroll.total_earnings == 0
    assert after_maximum(record.payroll) == 0
    assert total_of(record) == 0
    assert record.earnings_test.unresolved == ()

    for pay, reason in ((empty, "no_pay_record"), (missing, "amount_unknown")):
        record = earnings_record(pay, PARAMETERS)
        assert record.pay == pay
        assert record.refusal == reason
        assert record.payroll is record.least is record.most is None
        assert record.earnings_test is None
        with pytest.raises(ValueError, match=reason):
            person_year(pay)

    people = (
        pay_year(*CASE_1, person_id="case 1", weight=1),
        pay_year(*CASE_2, person_id="case 2", weight=2),
        zero,
        empty,
        missing,
    )
    result = earnings_records(people, {2020: PARAMETERS})
    assert {row.label: row.weight for row in result.counts} == {
        "everybody": 15,
        "refused": 9,
        "unresolved": 1,
        "complete": 5,
        "coverage_unresolved": 1,
        "no_pay_record": 4,
        "amount_unknown": 5,
        "wage_eligibility_unresolved": 1,
        "self_employment_facts_unresolved": 0,
        "remuneration_type_unresolved": 0,
    }


@pytest.mark.parametrize("weight", [0, Fraction(0)])
@pytest.mark.parametrize("rows", [CASE_1, CASE_2, (NO_AMOUNT,), ()])
def test_a_person_of_weight_0_is_counted_and_adds_nothing(rows, weight):
    other = pay_year(*CASE_2, person_id="other", weight=2)
    nobody = pay_year(*rows, person_id="weight 0", weight=weight)
    alone = earnings_records((other,), {2020: PARAMETERS})
    both = earnings_records((other, nobody), {2020: PARAMETERS})
    assert [row.weight for row in both.counts] == [
        row.weight for row in alone.counts
    ]
    assert (alone.counts[0].rows, both.counts[0].rows) == (1, 2)

    # The amounts are those of the same pay at any other weight.
    record = both.records[1]
    weighted = earnings_record(replace(nobody, weight=3), PARAMETERS)
    assert record.pay == nobody
    assert record.refusal == weighted.refusal
    assert record.earnings_test == weighted.earnings_test
    for name in ("payroll", "least", "most"):
        payroll = getattr(record, name)
        if record.refusal:
            assert payroll is None
        else:
            assert payroll.weight == 0
            assert replace(payroll, weight=Fraction(3)) == getattr(
                weighted, name
            )


@pytest.mark.parametrize("weight", [0, Fraction(0)])
def test_a_person_of_weight_0_is_a_row_of_annual_payroll(weight):
    """$10,000 of covered wages at weight 0 add a row and no dollar."""
    wages = ("wage", 10_000, "covered_wage", "counts")
    law = {2020: PARAMETERS}
    one = person_year(pay_year(*CASE_1, person_id="one"))
    none = person_year(pay_year(wages, person_id="none", weight=weight))
    assert none.weight == 0
    (alone,), (both,) = (
        build_annual_payroll(people, law) for people in ((one,), (one, none))
    )
    assert alone.unweighted_person_year_count == 1
    assert both.unweighted_person_year_count == 2
    assert both.unweighted_covered_earner_count == 2
    assert both.weighted_person_year_count == 1
    assert both.weighted_covered_earner_count == 1
    for field in fields(PayrollAmounts):
        assert getattr(both, field.name) == getattr(alone, field.name)
    assert both.oasdi_person_taxable_payroll == 59_235_00
    with pytest.raises(NoWeightError):
        build_annual_payroll((none,), law)


def test_a_share_of_weights_that_add_up_to_0_has_no_value():
    pays = (
        pay_year(*CASE_2, person_id="a", year=2020, weight=0),
        pay_year(NO_AMOUNT, person_id="b", year=2020, weight=0),
        pay_year(*CASE_2, person_id="a", year=2021, weight=3),
        pay_year(NO_AMOUNT, person_id="b", year=2021, weight=1),
        pay_year(*CASE_1, person_id="c", year=2021, weight=0),
    )
    result = earnings_records(
        pays, dict.fromkeys((2020, 2021, 2022), PARAMETERS)
    )
    for label in LABELS:
        assert result.share(2020, label) == Share(None, "weights_add_up_to_0")
    assert result.share(2021, "complete") == Share(Fraction(3, 4), None)
    assert result.share(2021, "refused") == Share(Fraction(1, 4), None)
    # Somebody of weight 0 in a group that has weight: a true 0.
    assert result.share(2021, "unresolved") == Share(Fraction(0), None)
    with pytest.raises(ValueError, match="no count"):
        result.share(2022, "complete")
    for label in ("nonsense", None, ["complete"]):
        with pytest.raises(ValueError, match="label"):
            result.share(2021, label)


def test_records_and_counts_come_by_year_and_person():
    unresolved = (
        ("self_employment", 10, "unresolved", "unresolved"),
        ("church_wage", 10, "covered_self_employment", "unresolved"),
        ("unknown", -10, "noncovered", "unresolved"),
    )
    pays = (
        pay_year(*unresolved, person_id="b", year=2021, weight=Fraction(1, 2)),
        # A refused year counts under its refusal, whatever else is open.
        pay_year(NO_AMOUNT, *unresolved, person_id="a", year=2021),
        pay_year(*CASE_2, person_id="c", year=2020),
    )
    by_year = dict.fromkeys((2019, 2020, 2021), PARAMETERS)
    result = earnings_records(iter(pays), by_year)
    assert [record.pay for record in result.records] == [
        pays[2],
        pays[1],
        pays[0],
    ]
    assert [(row.year, row.label) for row in result.counts] == [
        (year, label) for year in (2020, 2021) for label in LABELS
    ]
    rows = {(row.year, row.label): row for row in result.counts}
    assert {label for label in LABELS if rows[2020, label].rows} == {
        "everybody",
        "complete",
    }
    assert {
        label: (rows[2021, label].rows, rows[2021, label].weight)
        for label in LABELS
    } == {
        "everybody": (2, Fraction(3, 2)),
        "refused": (1, 1),
        "unresolved": (1, Fraction(1, 2)),
        "complete": (0, 0),
        "coverage_unresolved": (1, Fraction(1, 2)),
        "no_pay_record": (0, 0),
        "amount_unknown": (1, 1),
        "wage_eligibility_unresolved": (0, 0),
        "self_employment_facts_unresolved": (1, Fraction(1, 2)),
        "remuneration_type_unresolved": (1, Fraction(1, 2)),
    }
    assert earnings_records((), {}).counts == ()


def test_every_unresolved_part_is_listed_with_its_reason_and_amount():
    record = record_of(
        ("wage", 40, "noncovered", "unresolved"),
        ("church_wage", 30, "unresolved", "unresolved"),
        ("self_employment", -20, "covered_self_employment", "unresolved"),
        ("unknown", -10, "noncovered", "unresolved"),
        ("wage", 50, "covered_wage", "counts"),
    )
    assert [
        (entry.part_id, entry.reason, entry.amount)
        for entry in record.earnings_test.unresolved
    ] == [
        ("part 0", "wage_eligibility_unresolved", 40_00),
        ("part 1", "self_employment_facts_unresolved", 30_00),
        ("part 2", "self_employment_facts_unresolved", -20_00),
        ("part 3", "remuneration_type_unresolved", -10_00),
    ]


def test_an_excluded_part_and_an_exempt_ministers_business():
    record = record_of(
        ("wage", 1_000, "covered_wage", "excluded"),
        ("wage", 10, "noncovered", "excluded"),
        ("self_employment", 2_000, "noncovered", "counts"),
        ("self_employment", 500, "covered_self_employment", "excluded"),
    )
    assert record.earnings_test.wages == 0
    assert total_of(record) == 1_847
    assert before_maximum(record.payroll) == Fraction("1461.75")


# ---------------------------------------------------------------------------
# What it rules out
# ---------------------------------------------------------------------------

PART = {
    "part_id": "a",
    "kind": "wage",
    "amount_cents": 100,
    "coverage": "covered_wage",
    "earnings_test": "counts",
}
UNKNOWN = {
    "kind": "unknown",
    "coverage": "unresolved",
    "earnings_test": "unresolved",
    "reason": "INVENTED",
}


@pytest.mark.parametrize(
    "changes,message",
    [
        ({"part_id": ""}, "part_id"),
        ({"part_id": 7}, "part_id"),
        ({"part_id": " \t"}, "part_id must be a nonempty"),
        ({"kind": "tips"}, "kind"),
        ({"coverage": "covered"}, "coverage"),
        ({"earnings_test": "maybe"}, "earnings_test"),
        ({"amount_cents": 1.0}, "amount_cents"),
        ({"amount_cents": True}, "amount_cents"),
        ({"amount_cents": np.int64(1)}, "amount_cents"),
        ({"amount_cents": Fraction(1)}, "amount_cents"),
        ({"amount_cents": 2**63}, "amount_cents"),
        # Losses, by kind.
        ({"amount_cents": -1}, "loss"),
        (
            {
                "kind": "church_wage",
                "coverage": "covered_self_employment",
                "amount_cents": -1,
            },
            "loss",
        ),
        # Coverage, by kind.
        ({"coverage": "covered_self_employment"}, "cannot be"),
        ({"kind": "church_wage"}, "cannot be"),
        ({"kind": "self_employment"}, "cannot be"),
        ({**UNKNOWN, "coverage": "covered_wage"}, "cannot be"),
        ({**UNKNOWN, "coverage": "covered_self_employment"}, "cannot be"),
        # The earnings test, by kind.
        ({**UNKNOWN, "earnings_test": "counts"}, "unknown type"),
        ({**UNKNOWN, "earnings_test": "excluded"}, "unknown type"),
        ({"earnings_test": "unresolved", "reason": "INVENTED"}, "403"),
        # A reason.
        ({"amount_cents": None}, "reason"),
        ({"coverage": "unresolved"}, "reason"),
        ({"coverage": "noncovered", "earnings_test": "unresolved"}, "reason"),
        ({"earnings_test": "excluded"}, "reason"),
        ({"earnings_test": "excluded", "reason": ""}, "reason"),
        ({"earnings_test": "excluded", "reason": " "}, "reason must be"),
        ({"amount_cents": None, "reason": "\t"}, "reason must be"),
        ({"reason": 7}, "reason"),
    ],
)
def test_a_part_that_makes_no_sense_raises(changes, message):
    assert PayPart(**PART).reason is None
    with pytest.raises(ValueError, match=message):
        PayPart(**{**PART, **changes})


@pytest.mark.parametrize("amount", [100, None])
@pytest.mark.parametrize(
    "changes,message",
    [
        ({"person_id": ""}, "person_id"),
        ({"person_id": 7}, "person_id"),
        ({"person_id": " "}, "person_id must be a nonempty"),
        ({"year": True}, "year"),
        ({"year": np.int64(2020)}, "year"),
        ({"year": 2020.0}, "year"),
        ({"weight": -1}, "weight must be 0 or more"),
        ({"weight": Fraction(-1, 2)}, "weight must be 0 or more"),
        ({"weight": 1.5}, "weight must be an int or Fraction"),
        ({"weight": 0.0}, "weight must be an int or Fraction"),
        ({"weight": True}, "weight must be an int or Fraction"),
        ({"weight": False}, "weight must be an int or Fraction"),
        ({"weight": None}, "weight must be an int or Fraction"),
        ({"parts": []}, "tuple"),
        ({"parts": ("wage",)}, "PayPart"),
        ({"odd_year_carry_affected": 1}, "odd_year_carry_affected"),
        ({"known_zero": 1}, "known_zero"),
        ({"known_zero": True}, "known zero"),
    ],
)
def test_a_year_that_makes_no_sense_raises(amount, changes, message):
    """A refused year, one with a missing amount, is checked as well."""
    part = PayPart(**{**PART, "amount_cents": amount, "reason": "INVENTED"})
    year = PayYear("a", 2020, 2, (part,), False)
    with pytest.raises(ValueError, match=message):
        replace(year, **changes)
    with pytest.raises(ValueError, match="twice"):
        replace(year, parts=(part, replace(part, kind="wage")))


def test_records_need_one_year_a_person_and_every_years_parameters():
    first, refused = pay_year(*CASE_2), pay_year(year=2021)
    with pytest.raises(ValueError, match="twice"):
        earnings_records((first, first), {2020: PARAMETERS})
    with pytest.raises(ValueError, match="2021"):
        earnings_records((first, refused), {2020: PARAMETERS})
    with pytest.raises(ValueError, match="PayYear"):
        earnings_records((CASE_2,), {2020: PARAMETERS})
    with pytest.raises(ValueError, match="pays must be"):
        earnings_records(None, {2020: PARAMETERS})
    with pytest.raises(ValueError, match="must be a mapping"):
        earnings_records((first,), None)
    for pay in (first, refused):
        with pytest.raises(ValueError, match="PayrollParameters"):
            earnings_record(pay, None)


@pytest.mark.parametrize(
    "rows,wages,months,message",
    [
        (CASE_2, (20_000_00,) + (0,) * 11, (1,), None),
        (CASE_2, (19_999_99,) + (0,) * 11, (1,), "add up"),
        (CASE_2, (20_000_00,), (1,), "twelve"),
        (CASE_2, [20_000_00] + [0] * 11, (1,), "tuple"),
        (CASE_2, (20_000_00,) + (0,) * 11, [1], "tuple"),
        (CASE_2, (20_000_00.0,) + (0,) * 11, (1,), "integer"),
        (CASE_2, (20_000_01, -1) + (0,) * 10, (1,), "int64"),
        (CASE_2, (20_000_00,) + (0,) * 11, (13,), "month"),
        (CASE_2, (20_000_00,) + (0,) * 11, (), "month"),
        (CASE_1, (58_000_00,) + (0,) * 11, (1,), "no earnings-test total"),
        ((NO_AMOUNT,), (0,) * 12, (), "no earnings-test total"),
    ],
)
def test_the_ledger_needs_a_total_and_wages_that_add_up(
    rows, wages, months, message
):
    record = record_of(*rows)
    if message is None:
        earnings = work_earnings(record, wages, months, ())
        assert sum(earnings.wages) == 20_000
        return
    with pytest.raises(ValueError, match=message):
        work_earnings(record, wages, months, ())


def test_the_months_of_substantial_services_are_a_tuple_too():
    record, wages = record_of(*CASE_2), (20_000_00,) + (0,) * 11
    assert work_earnings(record, wages, (1,), (1,)).nese == -5_000
    with pytest.raises(ValueError, match="tuple"):
        work_earnings(record, wages, (1,), [1])
    # The law presumes such services, so nobody gets "none" by silence.
    with pytest.raises(TypeError, match="substantial_service_months"):
        work_earnings(record, wages, (1,))


@pytest.mark.parametrize("business", [(0,), (1_000, -1_000)])
def test_a_business_that_broke_even_keeps_its_months_of_service(business):
    """Substantial services in May count, whatever the year's net income."""
    record = record_of(
        *(
            ("self_employment", dollars, "covered_self_employment", "counts")
            for dollars in business
        )
    )
    earnings = work_earnings(record, (0,) * 12, (4, 5), (5,))
    assert earnings.nese == 0
    assert earnings.self_employment_months == {4, 5}
    assert earnings.substantial_service_months == {5}


def test_everybody_in_a_year_gets_the_same_parameters():
    """A mapping that answers differently each time is asked once a year."""

    class Changing(dict):
        asked = 0

        def __getitem__(self, year):
            self.asked += 1
            return replace(
                super().__getitem__(year),
                taxable_maximum_cents=self.asked * 1_000_00,
            )

    law = Changing({2020: PARAMETERS})
    pays = [pay_year(*CASE_2, person_id=name) for name in "abc"]
    result = earnings_records(pays, law)
    assert law.asked == 1
    assert {after_maximum(r.payroll) for r in result.records} == {1_000}


def test_each_years_parameters_are_looked_up_once():
    """The first answer is a maximum of $1,000, and the second of $2,000."""

    class Lazy(Mapping):
        """Work each year's parameters out when asked, and only then."""

        def __init__(self):
            self.asked = []

        def __getitem__(self, year):
            self.asked.append(year)
            if year == 2022:
                raise KeyError(year)
            return replace(
                PARAMETERS,
                taxable_maximum_cents=self.asked.count(year) * 1_000_00,
            )

        def __iter__(self):
            return iter((2020, 2021))

        def __len__(self):
            return 2

    wages = ("wage", 5_000, "covered_wage", "counts")
    pays = [
        pay_year(wages, person_id=name, year=year)
        for name in "ab"
        for year in (2020, 2021)
    ]
    law = Lazy()
    result = earnings_records(pays, law)
    assert law.asked == [2020, 2021]
    assert {after_maximum(r.payroll) for r in result.records} == {1_000}

    law = Lazy()
    with pytest.raises(ValueError, match=r"parameters for years \[2022\]"):
        earnings_records([*pays, pay_year(wages, year=2022)], law)
    assert law.asked == [2020, 2021, 2022]


# ---------------------------------------------------------------------------
# Drawn years
# ---------------------------------------------------------------------------

# Each year's maximum in dollars, and the share of net earnings that is left
# after the deduction of 42 U.S.C. 411(a)(11).
YEARS = {
    2001: (100_000, Fraction("0.9235")),
    2002: (90_000, Fraction("0.9235")),
    2003: (120_000, Fraction(1)),
}
PARAMETERS_BY_YEAR = {
    year: replace(
        PARAMETERS,
        taxable_maximum_cents=maximum * 100,
        net_earnings_tax_rate=2 * (1 - share),
    )
    for year, (maximum, share) in YEARS.items()
}
COVERED = {
    "wage": "covered_wage",
    "church_wage": "covered_self_employment",
    "self_employment": "covered_self_employment",
}


def drawn_part(draw, number):
    kind = draw.choice((*COVERED, "unknown"))
    statuses = ["noncovered", "unresolved"]
    if kind in COVERED:
        statuses += [COVERED[kind]] * 2
    coverage = draw.choice(statuses)
    test = draw.choice(["counts"] * 8 + ["excluded", "unresolved"])
    if coverage == "covered_wage" and test == "unresolved":
        test = "counts"
    if kind == "unknown":
        test = "unresolved"
    # Around the thresholds, around the maximum, or nothing.
    amount = draw.choice(
        (0, *[draw.randint(1, 500_00), draw.randint(1, 90_000_00)] * 4)
    )
    if kind in ("self_employment", "unknown") and draw.random() < 0.3:
        amount = -amount
    if draw.random() < 0.03:
        amount = None
    return PayPart(f"part {number}", kind, amount, coverage, test, "INVENTED")


@pytest.fixture(scope="module")
def drawn():
    """Five hundred INVENTED years with their records."""
    draw = random.Random(20261224)
    pays = []
    for number in range(500):
        parts = tuple(drawn_part(draw, n) for n in range(draw.randint(0, 5)))
        pays.append(
            PayYear(
                f"person {number}",
                draw.choice(tuple(YEARS)),
                Fraction(draw.randint(1, 9), draw.randint(1, 4)),
                parts,
                draw.random() < 0.1,
                known_zero=not parts and draw.random() < 0.5,
            )
        )
    result = earnings_records(pays, PARAMETERS_BY_YEAR)
    assert all(row.rows for row in result.counts)
    return result


def test_the_statuses_add_up_to_all_pay(drawn):
    for record in drawn.records:
        if record.refusal:
            continue
        for payroll in (record.payroll, record.least, record.most):
            assert payroll.total_earnings == (
                payroll.covered_employee_wages_uncapped
                + payroll.covered_se_net_earnings_pre_seca
                + payroll.noncovered_earnings
                + payroll.unresolved_earnings
            )
            assert payroll.total_earnings == sum(
                part.amount_cents for part in record.pay.parts
            )
        assert record.least.unresolved_earnings == 0
        assert record.most.unresolved_earnings == 0


def test_the_order_of_the_parts_changes_nothing(drawn):
    draw = random.Random(1)
    for record in drawn.records:
        parts = draw.sample(record.pay.parts, len(record.pay.parts))
        pay = replace(record.pay, parts=tuple(parts))
        again = earnings_record(pay, PARAMETERS_BY_YEAR[pay.year])
        assert replace(again, pay=record.pay) == record


def test_the_records_add_up_to_annual_payroll(drawn):
    kept = [record for record in drawn.records if not record.refusal]
    annual = build_annual_payroll(
        [person_year(record.pay) for record in kept], PARAMETERS_BY_YEAR
    )
    assert [row.year for row in annual] == list(YEARS)
    for row in annual:
        payrolls = [r.payroll for r in kept if r.pay.year == row.year]
        assert row.unweighted_person_year_count == len(payrolls)
        for field in fields(PayrollAmounts):
            assert getattr(row, field.name) == sum(
                getattr(payroll, field.name) * payroll.weight
                for payroll in payrolls
            )


def test_every_year_is_refused_unresolved_or_complete_once(drawn):
    rows = {(row.year, row.label): row for row in drawn.counts}
    for year in YEARS:
        three = [
            rows[year, label]
            for label in ("refused", "unresolved", "complete")
        ]
        everybody = rows[year, "everybody"]
        assert everybody.rows == sum(row.rows for row in three)
        assert everybody.weight == sum(row.weight for row in three)
        assert everybody.weight == sum(
            record.pay.weight
            for record in drawn.records
            if record.pay.year == year
        )


def worked_out(rows, maximum, share):
    """Work a year out again in dollars, from the law and nothing else.

    Returns the earnings test's wages and net self-employment, or None, and
    creditable pay before and after the maximum for every way to resolve the
    unresolved rows. The first way leaves all of them out.
    """
    ways = []
    for kind, dollars, coverage, _ in rows:
        if coverage == "noncovered":
            uses = ["none"]
        elif coverage == "unresolved" and kind == "unknown":
            uses = ["none", "self_employment"]
            if dollars >= 0:
                uses.append("wage")
        elif coverage == "unresolved":
            uses = ["none", kind]
        else:
            uses = [kind]
        ways.append([(use, dollars) for use in uses])
    creditable = []
    for way in product(*ways):
        sums = Counter()
        for use, dollars in way:
            sums[use] += dollars
        pay = sums["wage"]
        for use, least in (("self_employment", 400), ("church_wage", 100)):
            net = sums[use] * share
            if net >= least:
                pay += net
        creditable.append((pay, min(pay, maximum)))

    if any(test == "unresolved" for *_, test in rows):
        return None, creditable
    wages = profit = church = Fraction()
    for kind, dollars, _, test in rows:
        if test == "excluded":
            continue
        if kind == "wage":
            wages += dollars
        elif kind == "church_wage":
            church += dollars
        else:
            profit += dollars
    if profit > 0:
        profit -= profit * (1 - share)
    return (wages, profit + church - church * (1 - share)), creditable


def test_a_second_calculation_gives_the_same_amounts(drawn):
    seen = Counter()
    for record in drawn.records:
        if record.refusal:
            continue
        rows = [
            (
                part.kind,
                Fraction(part.amount_cents, 100),
                part.coverage,
                part.earnings_test,
            )
            for part in record.pay.parts
        ]
        test, creditable = worked_out(rows, *YEARS[record.pay.year])
        found = record.earnings_test
        if test is None:
            assert found.wages is found.net_self_employment is None
            assert found.total is None
            assert len(found.unresolved) == sum(
                row[3] == "unresolved" for row in rows
            )
        else:
            assert found.unresolved == ()
            assert (found.wages, found.net_self_employment) == tuple(
                amount * 100 for amount in test
            )
            assert total_of(record) == sum(test)
        loose = any(
            kind == "unknown" and coverage == "unresolved" and dollars > 0
            for kind, dollars, coverage, _ in rows
        )
        seen["test" if test else "no test"] += 1
        seen["loose" if loose else "exact"] += len(creditable) > 1
        for amount, column in ((before_maximum, 0), (after_maximum, 1)):
            column = [pair[column] for pair in creditable]
            assert amount(record.payroll) == column[0]
            assert amount(record.least) == min(column)
            excess = amount(record.most) - max(column)
            assert 0 <= excess < 500 if loose else excess == 0
            seen["above"] += excess > 0
    # The draws reach every branch above.
    assert len(seen) == 5 and min(seen.values()) >= 20


def test_a_person_year_gives_the_records_payroll(drawn):
    for record in drawn.records:
        pay = record.pay
        if record.refusal:
            continue
        person = person_year(pay)
        assert (person.person_id, person.year, person.weight) == (
            pay.person_id,
            pay.year,
            pay.weight,
        )
        assert person.odd_year_carry_affected is pay.odd_year_carry_affected
        assert record.payroll == compute_person_year(
            person, PARAMETERS_BY_YEAR[pay.year]
        )
    church = person_year(pay_year(CHURCH_WAGE, SMALL_BUSINESS))
    assert [component.se_unit for component in church.components] == [
        "church_employee",
        "ordinary",
    ]
