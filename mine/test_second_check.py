"""Check the earnings record a second time, from its description alone.

Every figure below was worked out by hand: factor 1 - 0.153 / 2 = 0.9235.
"""

import random
from dataclasses import FrozenInstanceError, replace
from fractions import Fraction
from itertools import product

import pytest

from populace_dynamics.covered_payroll import (
    PayrollParameters,
    build_annual_payroll,
    compute_person_year,
)
from populace_dynamics.earnings_record import (
    PayPart,
    PayYear,
    earnings_record,
    earnings_records,
    person_year,
    work_earnings,
)
from populace_dynamics.track_b.ret_ledger import countable_earnings

RULES = PayrollParameters(
    10_000_000,
    Fraction(62, 1000),
    Fraction(62, 1000),
    Fraction(124, 1000),
    Fraction(153, 1000),
    40_000,
    10_000,
)
NO_DEDUCTION = replace(RULES, net_earnings_tax_rate=Fraction(0))
COVERED = {
    "wage": "covered_wage",
    "church_wage": "covered_self_employment",
    "self_employment": "covered_self_employment",
}


def cents(dollars):
    value = Fraction(str(dollars)) * 100
    assert value.denominator == 1
    return int(value)


def part(name, kind, dollars, coverage=None, test="counts"):
    return PayPart(
        name,
        kind,
        None if dollars is None else cents(dollars),
        coverage or COVERED[kind],
        test,
        "invented",
    )


def year(*parts, person="a", when=2030, weight=1, zero=False):
    return PayYear(person, when, weight, parts, False, zero)


def before_cap(row):
    return row.covered_employee_wages_uncapped + row.covered_seca_base_uncapped


def span(record):
    return [
        Fraction(before_cap(row), 100) for row in (record.least, record.most)
    ]


def dollars(value):
    return Fraction(str(value))


# 1. Two of the brief's cases, by hand.


def test_state_job_and_unresolved_wage():
    parts = (
        part("a", "wage", 50_000),
        part("b", "wage", 8_000, "noncovered"),
        part("c", "self_employment", 12_000),
        part("d", "self_employment", -2_000),
        part("e", "wage", 3_000, "unresolved", "unresolved"),
    )
    record = earnings_record(year(*parts), RULES)
    assert record.payroll.total_earnings == cents(71_000)
    # 50,000 + 10,000 x 0.9235 = 59,235; the wage adds 3,000 without factor.
    assert span(record) == [59_235, 62_235]
    assert before_cap(record.payroll) == cents(59_235)
    test = record.earnings_test
    assert (test.wages, test.net_self_employment, test.total) == (None,) * 3
    assert [(u.part_id, u.reason, u.amount) for u in test.unresolved] == [
        ("e", "wage_eligibility_unresolved", cents(3_000))
    ]
    counted = replace(parts[-1], earnings_test="counts")
    test = earnings_record(year(*parts[:-1], counted), RULES).earnings_test
    # 50,000 + 8,000 + 3,000 = 61,000; 61,000 + 9,235 = 70,235.
    assert test.wages == cents(61_000)
    assert test.net_self_employment == cents(9_235)
    assert test.total == cents(70_235)


def test_church_pay_stands_apart_from_the_business():
    church = part("a", "church_wage", 200)
    gain = earnings_record(
        year(church, part("b", "self_employment", 300)), RULES
    )
    # 200 x 0.9235 = 184.70, above 100; 300 x 0.9235 = 277.05, below 400.
    assert span(gain) == [dollars(184.70)] * 2
    assert gain.earnings_test.total == cents(461.75)
    loss = earnings_record(
        year(church, part("b", "self_employment", -1_000)), RULES
    )
    assert span(loss) == [dollars(184.70)] * 2
    # -1,000 + 184.70 = -815.30: the loss in full.
    assert loss.earnings_test.total == cents(-815.30)
    assert loss.earnings_test.wages == 0


# 2. An ordinary year that the brief doesn't name.


def test_minister_with_a_pension_and_two_businesses():
    record = earnings_record(
        year(
            part("job", "wage", 40_000),
            part("ministry", "self_employment", 10_000, "noncovered"),
            part("shop", "self_employment", 8_000),
            part("severance", "wage", 6_000, "noncovered", "excluded"),
        ),
        RULES,
    )
    # 40,000 + 8,000 x 0.9235 = 47,388.
    assert span(record) == [47_388, 47_388]
    assert record.payroll.noncovered_earnings == cents(16_000)
    assert record.payroll.total_earnings == cents(64_000)
    test = record.earnings_test
    # The exempt ministry counts: 18,000 x 0.9235 = 16,623.
    assert test.wages == cents(40_000)
    assert test.net_self_employment == cents(16_623)
    assert test.total == cents(56_623)
    assert test.unresolved == ()


def test_a_noncovered_loss_reduces_a_covered_business():
    record = earnings_record(
        year(
            part("a", "self_employment", 5_000),
            part("b", "self_employment", -3_000, "noncovered"),
        ),
        RULES,
    )
    # Payroll: 5,000 x 0.9235. Earnings test: 2,000 x 0.9235.
    assert span(record) == [dollars(4617.5)] * 2
    assert record.earnings_test.total == cents(1_847)


# 3. Values exactly on a line.


@pytest.mark.parametrize(
    "kind,on,below",
    [("self_employment", 400, 399.99), ("church_wage", 100, 99.99)],
)
def test_a_threshold_is_met_on_the_line(kind, on, below):
    met = earnings_record(year(part("a", kind, on)), NO_DEDUCTION)
    missed = earnings_record(year(part("a", kind, below)), NO_DEDUCTION)
    assert span(met) == [on, on]
    assert span(missed) == [0, 0]
    assert met.earnings_test.total == cents(on)
    assert missed.earnings_test.total == cents(below)


def test_unresolved_pay_reaches_the_line_or_not():
    def most(extra, kind="self_employment"):
        parts = (
            part("a", "self_employment", 300),
            part("b", kind, extra, "unresolved", "unresolved"),
        )
        return span(earnings_record(year(*parts), NO_DEDUCTION))

    assert most(100) == [0, 400]
    assert most(99.99) == [0, 0]
    # A wage never lifts the business; pay of unknown type could.
    assert most(100, "wage") == [0, 100]
    assert most(100, "unknown") == [0, 400]
    # Both thresholds go: 99.99 + 300, though the true highest is 99.99.
    assert most(99.99, "unknown") == [0, dollars(399.99)]


def test_the_yearly_maximum_is_met_on_the_line():
    for wage, unresolved, low, high in (
        (100_000, 1, 100_000, 100_000),
        (99_999, 1, 99_999, 100_000),
        (99_999, 2, 99_999, 100_000),
    ):
        record = earnings_record(
            year(
                part("a", "wage", wage),
                part("b", "wage", unresolved, "unresolved"),
            ),
            RULES,
        )
        assert record.least.oasdi_person_taxable_payroll == cents(low)
        assert record.most.oasdi_person_taxable_payroll == cents(high)
        assert record.earnings_test.total == cents(wage + unresolved)


def test_an_unresolved_loss_lowers_the_least_only():
    for kind in ("self_employment", "unknown"):
        record = earnings_record(
            year(
                part("a", "self_employment", 10_000),
                part("b", kind, -4_000, "unresolved", "unresolved"),
            ),
            RULES,
        )
        # 6,000 x 0.9235 = 5,541; 10,000 x 0.9235 = 9,235.
        assert span(record) == [5_541, 9_235]
        assert before_cap(record.payroll) == cents(9_235)
        assert record.payroll.unresolved_earnings == cents(-4_000)


# 4. What has to be refused.


def test_unknown_amounts_and_missing_records_are_refused():
    unknown = year(part("a", "wage", 9_000), part("b", "wage", None))
    empty = year()
    for pay, reason in (
        (unknown, "amount_unknown"),
        (empty, "no_pay_record"),
    ):
        record = earnings_record(pay, RULES)
        assert record.refusal == reason
        assert record.pay == pay
        assert (
            record.payroll,
            record.least,
            record.most,
            record.earnings_test,
        ) == (None,) * 4
        with pytest.raises(ValueError):
            person_year(pay)
        with pytest.raises(ValueError):
            work_earnings(record, (0,) * 12, ())


BAD_PARTS = {
    "a wage as self-employment": (
        "a", "wage", 1, "covered_self_employment", "counts",
    ),
    "church pay as a wage": ("a", "church_wage", 1, "covered_wage", "counts"),
    "a business as a wage": (
        "a", "self_employment", 1, "covered_wage", "counts",
    ),
    "unknown pay as a wage": (
        "a", "unknown", 1, "covered_wage", "unresolved", "r",
    ),
    "unknown pay as a business": (
        "a", "unknown", 1, "covered_self_employment", "unresolved", "r",
    ),
    "unknown pay that counts": ("a", "unknown", 1, "noncovered", "counts"),
    "unknown pay left out": (
        "a", "unknown", 1, "noncovered", "excluded", "r",
    ),
    "a covered wage left open": (
        "a", "wage", 1, "covered_wage", "unresolved", "r",
    ),
    "a wage loss": ("a", "wage", -1, "noncovered", "counts"),
    "a church loss": ("a", "church_wage", -1, "noncovered", "counts"),
    "no amount, no reason": ("a", "wage", None, "covered_wage", "counts"),
    "open coverage, no reason": ("a", "wage", 1, "unresolved", "counts"),
    "left out, no reason": ("a", "wage", 1, "covered_wage", "excluded"),
    "open test, no reason": ("a", "wage", 1, "noncovered", "unresolved"),
    "an empty reason": ("a", "wage", 1, "unresolved", "counts", ""),
    "no ID": ("", "wage", 1, "covered_wage", "counts"),
    "a number as ID": (1, "wage", 1, "covered_wage", "counts"),
    "a made-up kind": ("a", "tips", 1, "covered_wage", "counts"),
    "a made-up coverage": ("a", "wage", 1, "covered", "counts"),
    "a made-up status": ("a", "wage", 1, "covered_wage", "yes"),
    "a float": ("a", "wage", 1.0, "covered_wage", "counts"),
    "a truth value": ("a", "wage", True, "covered_wage", "counts"),
    "a fraction": ("a", "wage", Fraction(1), "covered_wage", "counts"),
    "NaN": ("a", "wage", float("nan"), "covered_wage", "counts"),
}


@pytest.mark.parametrize("values", BAD_PARTS.values(), ids=BAD_PARTS)
def test_a_bad_part_is_refused(values):
    with pytest.raises(ValueError):
        PayPart(*values)


OPEN = PayPart("a", "wage", None, "covered_wage", "counts", "missing")
BAD_YEARS = {
    "no person": ("", 2030, 1, (OPEN,), False),
    "a number as person": (7, 2030, 1, (OPEN,), False),
    "no weight": ("a", 2030, 0, (OPEN,), False),
    "a negative weight": ("a", 2030, Fraction(-1, 2), (OPEN,), False),
    "a float weight": ("a", 2030, 1.0, (OPEN,), False),
    "a true weight": ("a", 2030, True, (OPEN,), False),
    "a float year": ("a", 2030.0, 1, (OPEN,), False),
    "a list": ("a", 2030, 1, [OPEN], False),
    "one part, bare": ("a", 2030, 1, OPEN, False),
    "a foreign part": ("a", 2030, 1, (OPEN, "b"), False),
    "one ID twice": ("a", 2030, 1, (OPEN, OPEN), False),
    "a number as flag": ("a", 2030, 1, (OPEN,), 0),
    "a zero with pay": ("a", 2030, 1, (OPEN,), False, True),
    "a number as zero": ("a", 2030, 1, (), False, 1),
}


@pytest.mark.parametrize("values", BAD_YEARS.values(), ids=BAD_YEARS)
def test_a_bad_year_is_refused(values):
    with pytest.raises(ValueError):
        PayYear(*values)


def test_a_person_year_twice_and_a_year_without_rules_are_refused():
    first = year(part("a", "wage", 1))
    with pytest.raises(ValueError):
        earnings_records([first, year()], {2030: RULES})
    with pytest.raises(ValueError):
        earnings_records([first], {2029: RULES})
    # Also when nobody in that year has an amount.
    with pytest.raises(ValueError):
        earnings_records([year()], {})
    with pytest.raises(ValueError):
        earnings_records([first], {2030: None})


def test_bad_months_are_refused():
    record = earnings_record(
        year(part("a", "wage", 1_200), part("b", "self_employment", 1_000)),
        RULES,
    )
    good = (10_000,) * 12
    work = work_earnings(record, good, (3, 4), (4,))
    assert work.wages == (100,) * 12
    assert work.nese == dollars(923.5)
    assert work.self_employment_months == {3, 4}
    assert work.substantial_service_months == {4}
    for months in (
        (good[:11], (3,)),
        ((*good, 0), (3,)),
        (list(good), (3,)),
        ((10_001, *good[1:]), (3,)),
        ((-1, 20_001, *good[2:]), (3,)),
        ((10_000.0, *good[1:]), (3,)),
        (good, [3]),
        (good, {3}),
        (good, ()),
        (good, (0,)),
        (good, (13,)),
        (good, (3,), (4,)),
        (good, (3,), [3]),
    ):
        with pytest.raises(ValueError):
            work_earnings(record, *months)
    open_test = year(part("a", "wage", 5, "noncovered", "unresolved"))
    with pytest.raises(ValueError):
        work_earnings(earnings_record(open_test, RULES), (0,) * 12, ())


def test_records_cannot_be_changed():
    record = earnings_record(year(part("a", "wage", 1)), RULES)
    for row, name in (
        (record, "refusal"),
        (record.earnings_test, "total"),
        (record.pay, "weight"),
        (record.pay.parts[0], "amount_cents"),
    ):
        with pytest.raises(FrozenInstanceError):
            setattr(row, name, None)


# 5. Two years with different rules, and the counts.


def test_each_year_has_its_own_rules_and_counts():
    # Before 1990 the caller gives rate 0, so there is no deduction.
    old = replace(NO_DEDUCTION, taxable_maximum_cents=cents(48_000))
    business = part("a", "self_employment", 50_000)
    open_wage = part("b", "wage", 10, "unresolved", "unresolved")
    pays = [
        year(business, person="b", when=2030, weight=2),
        year(business, person="b", when=1989, weight=3),
        year(business, open_wage, person="a", when=2030, weight=5),
        year(person="c", when=2030, weight=7),
        year(person="d", when=2030, weight=Fraction(1, 2), zero=True),
    ]
    got = earnings_records(iter(pays), {1989: old, 2030: RULES, 2031: RULES})
    assert [(r.pay.year, r.pay.person_id) for r in got.records] == [
        (1989, "b"),
        (2030, "a"),
        (2030, "b"),
        (2030, "c"),
        (2030, "d"),
    ]
    assert got.records[0].earnings_test.total == cents(50_000)
    assert got.records[0].payroll.oasdi_person_taxable_payroll == cents(48_000)
    assert got.records[2].earnings_test.total == cents(46_175)
    assert got.records[3].refusal == "no_pay_record"
    assert got.records[4].earnings_test.total == 0
    assert got.records[4].payroll.total_earnings == 0
    table = {(c.year, c.label): (c.rows, c.weight) for c in got.counts}
    assert len(table) == len(got.counts)
    assert {label for _, label in table} == {
        "everybody",
        "refused",
        "unresolved",
        "complete",
        "coverage_unresolved",
        "no_pay_record",
        "amount_unknown",
        "wage_eligibility_unresolved",
        "self_employment_facts_unresolved",
        "remuneration_type_unresolved",
    }
    assert len(table) == 20
    filled = {key: value for key, value in table.items() if value != (0, 0)}
    assert filled == {
        (1989, "everybody"): (1, 3),
        (1989, "complete"): (1, 3),
        (2030, "everybody"): (4, Fraction(29, 2)),
        (2030, "refused"): (1, 7),
        (2030, "no_pay_record"): (1, 7),
        (2030, "unresolved"): (1, 5),
        (2030, "coverage_unresolved"): (1, 5),
        (2030, "wage_eligibility_unresolved"): (1, 5),
        (2030, "complete"): (2, Fraction(5, 2)),
    }


# 6. Drawn years, against a second calculation that uses plain numbers only.


def draw(rng, index):
    parts = []
    for number in range(rng.randint(1, 5)):
        kind = rng.choice(["wage", "church_wage", "self_employment", "unknown"])
        size = rng.choice([1, 99, 150, 401, 900, 30_000, 120_000])
        amount = rng.randint(0, size * 100)
        if kind in ("self_employment", "unknown") and rng.random() < 0.4:
            amount = -amount
        coverage = rng.choice([COVERED.get(kind), "noncovered", "unresolved"])
        coverage = coverage or "unresolved"
        test = rng.choice(["counts", "counts", "counts", "excluded"])
        if rng.random() < 0.1 and coverage != "covered_wage":
            test = "unresolved"
        if kind == "unknown":
            test = "unresolved"
        parts.append(PayPart(f"p{number}", kind, amount, coverage, test, "r"))
    return PayYear(
        f"q{index}", 2030 + index % 3, rng.randint(1, 9), tuple(parts), False
    )


def creditable(rows, cap):
    """rows: (place, cents) with place wage, business, church or out."""
    pots = {"wage": 0, "business": 0, "church": 0, "out": 0}
    for place, amount in rows:
        pots[place] += amount
    business = Fraction(pots["business"] * 9235, 10_000)
    church = Fraction(pots["church"] * 9235, 10_000)
    base = pots["wage"]
    base += business if business >= 40_000 else 0
    base += church if church >= 10_000 else 0
    return base, min(base, cap)


PLACE = {
    "wage": "wage",
    "church_wage": "church",
    "self_employment": "business",
}


def ways(p):
    if p.coverage == "noncovered":
        return ["out"]
    if p.kind != "unknown":
        covered = [PLACE[p.kind]]
    elif p.amount_cents >= 0:
        covered = ["wage", "business"]
    else:
        covered = ["business"]
    return covered + (["out"] if p.coverage == "unresolved" else [])


def test_drawn_years_against_a_second_calculation():
    rng = random.Random(20261224)
    pays = [draw(rng, index) for index in range(600)]
    rules = {2030 + i: RULES for i in range(3)}
    got = {r.pay.person_id: r for r in earnings_records(pays, rules).records}
    seen = {"open": 0, "spread": 0, "too high": 0}
    for pay in pays:
        record = got[pay.person_id]
        every = [
            creditable(zip(way, [p.amount_cents for p in pay.parts]), 10**7)
            for way in product(*map(ways, pay.parts))
        ]
        lows = tuple(map(min, zip(*every)))
        highs = tuple(map(max, zip(*every)))
        least = before_cap(record.least), (
            record.least.oasdi_person_taxable_payroll
        )
        most = before_cap(record.most), (
            record.most.oasdi_person_taxable_payroll
        )
        assert least == lows
        loose = any(
            p.kind == "unknown"
            and p.coverage == "unresolved"
            and p.amount_cents > 0
            for p in pay.parts
        )
        for high, value in zip(highs, most, strict=True):
            assert 0 <= value - high < (50_000 if loose else 1)
            assert loose or value == high
        seen["spread"] += least != most
        seen["too high"] += most != highs
        middle = before_cap(record.payroll)
        assert least[0] <= middle <= most[0]
        test = record.earnings_test
        if any(p.earnings_test == "unresolved" for p in pay.parts):
            seen["open"] += 1
            assert test.total is None and test.unresolved
            continue
        counted = [p for p in pay.parts if p.earnings_test == "counts"]
        pots = {"wage": 0, "church_wage": 0, "self_employment": 0}
        for p in counted:
            pots[p.kind] += p.amount_cents
        business = pots["self_employment"]
        net = Fraction(max(business, 0) * 9235, 10_000) + min(business, 0)
        net += Fraction(pots["church_wage"] * 9235, 10_000)
        assert (test.wages, test.net_self_employment) == (pots["wage"], net)
        work = work_earnings(
            record, (pots["wage"], *(0,) * 11), tuple(range(1, 13))
        )
        assert countable_earnings(work, None) * 100 == test.total
    assert min(seen.values()) > 20


def test_drawn_years_add_up():
    rng = random.Random(7)
    pays = [draw(rng, index) for index in range(300)]
    rules = {2030 + i: RULES for i in range(3)}
    got = earnings_records(pays, rules)
    annual = build_annual_payroll(map(person_year, pays), rules)
    for row in annual:
        rows = [r for r in got.records if r.pay.year == row.year]
        assert row.oasdi_person_taxable_payroll == sum(
            r.pay.weight * r.payroll.oasdi_person_taxable_payroll
            for r in rows
        )
        assert row.total_earnings == sum(
            r.pay.weight * p.amount_cents for r in rows for p in r.pay.parts
        )
        table = {c.label: c for c in got.counts if c.year == row.year}
        for name in ("rows", "weight"):
            assert getattr(table["everybody"], name) == sum(
                getattr(table[label], name)
                for label in ("refused", "unresolved", "complete")
            )
    for pay in pays[:100]:
        assert (
            compute_person_year(person_year(pay), RULES)
            == earnings_record(pay, RULES).payroll
        )
        turned = replace(pay, parts=pay.parts[::-1])
        one, two = earnings_record(pay, RULES), earnings_record(turned, RULES)
        assert replace(one, pay=pay) == replace(two, pay=pay)
