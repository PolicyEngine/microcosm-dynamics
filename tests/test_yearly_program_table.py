"""Check one yearly table of payments, contributions and tax by trust fund.

Every amount is invented. The worked year is 2030, so the benefit months run
from December 2029 to November 2030.
"""

from __future__ import annotations

import inspect
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction as F
from itertools import combinations, permutations
from types import MappingProxyType

import numpy as np
import pytest

from populace_dynamics import yearly_program_table as module
from populace_dynamics.covered_payroll import (
    PROBABILITY_DENOMINATOR,
    EarningsComponent,
    PayrollInputError,
    PayrollParameters,
    PersonYear,
    StatusProbabilities,
    compute_person_year,
    independent_joint_outcomes,
)
from populace_dynamics.tax_on_benefits import FundAllocation
from populace_dynamics.track_b import gross_benefits as g
from populace_dynamics.yearly_program_table import (
    DuplicateRowError,
    FamilyGapError,
    FamilyMonth,
    InvalidRowError,
    OwnRecordMissingError,
    Payment,
    ProgramTableError,
    ProgramYear,
    RefusedPersonYear,
    UnitTax,
    YearsError,
    build_yearly_program_table,
    disability_share,
    family_month,
    paid_year,
    paying_fund,
)
from tests.track_b_gross_benefit_support import ssa_params

MONTHS = [g.YearMonth(2029, 12)] + [g.YearMonth(2030, m) for m in range(1, 12)]
PARAMETERS = PayrollParameters(
    taxable_maximum_cents=100_000_00,
    employee_rate=F(62, 1000),
    employer_rate=F(62, 1000),
    self_employment_rate=F(124, 1000),
    net_earnings_tax_rate=F(153, 1000),
    se_threshold_cents=400_00,
    church_threshold_cents=100_00,
)
CONTRIBUTIONS = (
    "contributions_employee",
    "contributions_employer",
    "contributions_self_employment",
    "contributions_oasi",
    "contributions_di",
)
PAID = ("paid_retirement", "paid_survivor", "paid_oasi", "paid_di")
TAX = ("tax_oasi", "tax_di", "tax_fund_unresolved", "tax_hi")
EARNINGS = ("earnings", "earnings_unresolved", "odd_year_carry_affected")


def _weightless(row):
    """The same month with nobody of any weight."""
    payments = tuple(replace(p, weight=F(0)) for p in row.payments)
    return replace(row, weight=F(0), payments=payments)


def _dollars(value):
    return None if value is None else value / 100


def _pay(person, worker, kind, dollars, weight=1):
    return Payment(person, worker, kind, dollars * 100, weight)


def _families():
    """Give each family the sum of its people's weights: 2 + 2, 3 + 3, 1."""
    rows = []
    for i, month in enumerate(MONTHS):
        rows += [
            FamilyMonth(
                "retired",
                month,
                F(4),
                (
                    _pay("R", "R", "retirement", 1500, 2),
                    _pay("S", "R", "retirement", 700, 2),
                ),
                None,
            ),
            FamilyMonth(
                "disabled",
                month,
                F(6),
                (
                    _pay("D", "D", "disability", 1200, 3),
                    _pay("K", "D", "disability", 300, 3),
                ),
                None,
            ),
            FamilyMonth("refused", month, F(5), (), "savings_clause_403a5"),
        ]
        if i < 5:
            rows.append(
                FamilyMonth(
                    "widow",
                    month,
                    F(1),
                    (_pay("W", "dead", "survivor", 900),),
                    None,
                )
            )
    return rows


def _component(status, dollars):
    values = dict.fromkeys(
        (
            "covered_wage",
            "covered_self_employment",
            "noncovered",
            "unresolved",
        ),
        0,
    )
    return EarningsComponent(
        dollars * 100,
        StatusProbabilities(**{**values, status: PROBABILITY_DENOMINATOR}),
        "ordinary",
    )


def _person(name, weight, *earned, year=2030, carry=False):
    components = tuple(_component(*each) for each in earned)
    return PersonYear(
        name,
        year,
        F(weight),
        components,
        independent_joint_outcomes(components),
        carry,
    )


def _people():
    return [
        _person("P1", 10, ("covered_wage", 60_000)),
        _person(
            "P2",
            5,
            ("covered_wage", 90_000),
            ("covered_self_employment", 20_000),
        ),
        _person("P3", 4, ("unresolved", 30_000)),
    ]


def _split(oasdi, hi):
    oasdi, hi = Decimal(oasdi), Decimal(hi)
    return FundAllocation(oasdi, hi, oasdi + hi)


def _units():
    return [
        UnitTax("U1", 2030, F(2), 20_000_00, 0, _split("769", "252"), None),
        UnitTax(
            "U2", 2030, F(4), 0, 1_000_00, _split("-17.50", "-12.25"), None
        ),
        UnitTax(
            "U3",
            2030,
            F(1),
            25_000_00,
            15_000_00,
            _split("2154", "1680"),
            None,
        ),
        UnitTax("U4", 2030, F(3), None, None, None, "state_tax_unknown"),
    ]


def _build(**changes):
    inputs = {
        "family_months": _families(),
        "people": _people(),
        "refused_people": [RefusedPersonYear("P4", 2030, F(1), "no_record")],
        "payroll_parameters": {2030: PARAMETERS},
        "unit_taxes": _units(),
        **changes,
    }
    years = inputs.pop("years", (2030,))
    return build_yearly_program_table(years, **inputs)


# ---- cases worked by hand -------------------------------------------------


def test_payments_by_fund_with_their_refused_share():
    (row,) = _build()
    assert row.year == 2030
    assert _dollars(row.paid_oasi) == 57_300
    assert _dollars(row.paid_di) == 54_000
    assert _dollars(row.paid_retirement) == 2 * 2200 * 12
    assert _dollars(row.paid_survivor) == 4_500
    # Twelve months of 4, 6 and a refused 5, and five months of 1.
    covered = row.payment_coverage
    assert covered.refused_share == F(60, 185)
    assert (covered.rows, covered.weight) == (41, 185)
    assert (covered.refused_rows, covered.refused_weight) == (12, 60)
    assert covered.reasons == (("savings_clause_403a5", 12, F(60)),)


def test_each_payment_counts_with_its_own_weight():
    couple = [
        FamilyMonth(
            "couple",
            month,
            F(180),
            (
                (
                    Payment("H", "H", "retirement", 1000_00, 100),
                    Payment("W", "H", "retirement", 500_00, F(80)),
                )
                if month == NOW
                else ()
            ),
            None,
        )
        for month in MONTHS
    ]
    (row,) = _build(family_months=couple)
    assert row.paid_oasi == row.paid_retirement == 140_000_00
    assert row.payment_coverage.weight == 12 * 180
    with pytest.raises(TypeError):
        Payment("H", "H", "retirement", 1000_00)


def test_somebody_of_weight_0_counts_as_a_row_and_changes_no_amount():
    month = FamilyMonth(
        "none", NOW, F(0), (_pay("N", "N", "disability", 900, 0),), None
    )
    refused = RefusedPersonYear("P0", 2030, F(0), "no_record")
    unit = replace(_units()[0], unit_id="U0", weight=F(0))
    (before,) = _build()
    (after,) = _build(
        family_months=[*_families(), month],
        refused_people=[RefusedPersonYear("P4", 2030, F(1), "no_record")]
        + [refused],
        unit_taxes=[*_units(), unit],
    )
    for name in (*PAID, *CONTRIBUTIONS, *EARNINGS, *TAX):
        assert getattr(after, name) == getattr(before, name)
    for block in ("payment_coverage", "payroll_coverage", "tax_coverage"):
        old, new = getattr(before, block), getattr(after, block)
        assert (new.rows, new.weight) == (old.rows + 1, old.weight)
        assert new.refused_share == old.refused_share


def test_a_widow_counts_beside_a_late_worker_of_weight_0():
    def rows(weight):
        for month in MONTHS:
            yield FamilyMonth(
                "late",
                month,
                weight,
                (_pay("W", "late", "survivor", 1494, 80),),
                None,
            )
            yield FamilyMonth("other", month, F(100), (), "unknown")

    # With the worker's own weight her payments would go missing.
    with pytest.raises(InvalidRowError, match="without weight pays somebody"):
        list(rows(F(0)))
    (row,) = _build(family_months=rows(F(80)))
    assert row.payment_coverage.refused_share == F(5, 9)
    assert _dollars(row.paid_survivor) == 12 * 119_520 == 1_434_240
    assert row.paid_oasi == row.paid_survivor


def test_a_member_of_weight_0_takes_nothing_from_the_family():
    families = [
        (
            replace(
                row,
                weight=F(2),
                payments=(
                    _pay("R", "R", "retirement", 1500, 2),
                    _pay("S", "R", "retirement", 700, 0),
                ),
            )
            if row.family_id == "retired"
            else row
        )
        for row in _families()
    ]
    (table,) = _build(family_months=families)
    assert _dollars(table.paid_oasi) == 57_300 - 12 * 2 * 700


def test_tax_stands_in_full_beside_refused_benefits():
    """Refused family-months take nothing off the units' tax."""
    refused = [row for row in _families() if row.refusal]
    (row,) = _build(family_months=refused)
    assert row.paid_oasi is None
    assert (_dollars(row.tax_oasi), _dollars(row.tax_di)) == (1_538, -70)
    assert "paid in full" in ProgramYear.__doc__


def test_contributions_by_fund():
    (row,) = _build()
    assert [_dollars(getattr(row, name)) for name in CONTRIBUTIONS] == [
        65_100,
        65_100,
        6_200,
        116_600,
        19_800,
    ]
    assert _dollars(row.earnings_unresolved) == 120_000
    assert _dollars(row.earnings) == 600_000 + 550_000 + 120_000
    assert row.odd_year_carry_affected is False
    assert row.payroll_coverage.refused_share == F(1, 20)
    (row,) = _build(people=_people()[2:])
    assert [getattr(row, name) for name in CONTRIBUTIONS] == [None] * 5
    assert _dollars(row.earnings_unresolved) == 120_000


@pytest.mark.parametrize(
    ("years", "disability"),
    [((2015, 2016), (270_00, 355_50)), ((2018, 2019), (355_50, 270_00))],
)
def test_each_year_takes_its_own_disability_rate(years, disability):
    """Taxable wages of 15,000 a year, over a change of the DI rate."""
    known = [
        FamilyMonth(
            "known",
            g.YearMonth(years[0] - 1 + (11 + i) // 12, (11 + i) % 12 + 1),
            F(1),
            (),
            None,
        )
        for i in range(24)
    ]
    earner = ("covered_wage", 10_000)
    table = _build(
        years=years,
        family_months=known,
        people=[_person("P", F(3, 2), earner, year=y) for y in years],
        refused_people=[],
        payroll_parameters=dict.fromkeys(years, PARAMETERS),
        unit_taxes=[replace(_units()[0], year=year) for year in years],
    )
    assert tuple(row.contributions_di for row in table) == disability
    # 12.4 percent of 15,000 is 1,860.
    assert [row.contributions_oasi for row in table] == [
        1_860_00 - cents for cents in disability
    ]


def test_the_carry_flag_comes_back_as_it_went_in():
    def flag(*carried):
        people = [
            _person(f"P{i}", 1, ("covered_wage", 1_000), carry=carry)
            for i, carry in enumerate(carried)
        ]
        (row,) = _build(people=people)
        return row.odd_year_carry_affected

    assert flag(True) is True
    assert flag(False) is False
    # One person's flag marks the year.
    assert flag(False, True) is flag(True, False) is True


def test_an_unresolved_loss_also_hides_contributions():
    gain_and_loss = _person(
        "P5", 1, ("unresolved", 5_000), ("unresolved", -5_000)
    )
    (row,) = _build(people=[gain_and_loss])
    assert row.earnings_unresolved == 0
    assert row.contributions_di is None
    (row,) = _build(people=[_person("P6", 1, ("noncovered", 5_000))])
    assert row.contributions_di == row.contributions_oasi == 0


def test_tax_goes_to_the_paying_fund():
    (row,) = _build()
    assert [_dollars(getattr(row, name)) for name in TAX] == [
        1_538,
        -70,
        2_154,
        2_135,
    ]
    assert row.tax_coverage.refused_share == F(3, 10)


NOW = MONTHS[0]
PARAMS = ssa_params()
OLD_AGE = g.OwnBenefitKind.OLD_AGE


def _hal_and_wen(*, disabled=False, order=("hal", "wen")):
    own = g.OwnBenefit(OLD_AGE, F("600.50"), birth_year=1960)
    wen = g.Beneficiary(
        "Wen",
        g.Role.SPOUSE,
        own_benefit=own,
        own_benefit_first=True,
        birth_year=1960,
    )
    if disabled:
        state = g.RecordState(
            g.FamilyKind.DISABILITY,
            F(2000),
            F(3000),
            worker_birth_year=1970,
        )
    else:
        state = g.RecordState(
            g.FamilyKind.RETIREMENT,
            F(2000),
            F(3500),
            worker=g.OwnBenefit(OLD_AGE, F(2000), birth_year=1960),
        )
    records = {
        "hal": g.HouseholdRecord("Hal", state, (wen,)),
        "wen": g.HouseholdRecord(
            "Wen",
            g.RecordState(
                g.FamilyKind.RETIREMENT, F("600.50"), F(900), worker=own
            ),
        ),
    }
    return {key: records[key] for key in order}


def _outcome(records, weight=4):
    return g.evaluate_family(
        "invented",
        weight,
        lambda: g.household_benefits(
            records, payment_month=NOW, params=PARAMS
        ),
    )


def _month(records, withheld=0, **changes):
    inputs = {
        "worker_ids": {k: r.worker_id for k, r in records.items()},
        "own_withheld": {k: F(withheld if k == "hal" else 0) for k in records},
        "benefit_month": NOW,
        "outcome": _outcome(records),
        "person_weights": {"Hal": F(2), "Wen": F(2)},
        **changes,
    }
    return family_month("HW", **inputs)


def _by_fund(row):
    totals = {"OASI": 0, "DI": 0}
    for payment in row.payments:
        totals[paying_fund(payment.record_kind)] += payment.cents // 100
    return totals


def test_a_second_record_is_paid_once():
    row = _month(_hal_and_wen())
    assert row.weight == 4
    assert sorted(p.cents // 100 for p in row.payments) == [399, 600, 2000]
    assert _by_fund(row) == {"OASI": 2999, "DI": 0}
    row = _month(_hal_and_wen(), F("250.20"))
    assert _by_fund(row) == {"OASI": 2748, "DI": 0}
    row = _month(_hal_and_wen(disabled=True))
    assert _by_fund(row) == {"OASI": 600, "DI": 2399}


def _late_parents_child(parent):
    """What the payment rules give a child on one late parent's record."""
    state = g.RecordState(
        g.FamilyKind.SURVIVOR,
        F(1000),
        F(1500),
        widow_drc_savings_clause=False,
    )
    kit = g.Beneficiary("Kit", g.Role.CHILD)
    return {f"{parent}'s": g.HouseholdRecord(parent, state, (kit,))}


def _spread(payments, families):
    """Twelve months, of which the first one holds the payments: all of them
    in one family, or each in a family of its own."""
    held = {f"F{i}": [] for i in range(families)}
    for i, payment in enumerate(payments):
        held[f"F{i % families}"].append(payment)
    return [
        FamilyMonth(
            name, month, F(9), tuple(paid) if month == NOW else (), None
        )
        for name, paid in held.items()
        for month in MONTHS
    ]


@pytest.mark.parametrize("families", (1, 2))
def test_a_child_isnt_paid_on_the_records_of_two_late_parents(families):
    both = {**_late_parents_child("Ann"), **_late_parents_child("Bob")}
    assert _outcome(both).unsupported.reason.value == "combined_family_maximum"
    # Asked about one record at a time, the payment rules give $750 twice.
    paid = [
        payment
        for parent in ("Ann", "Bob")
        for payment in _month(
            _late_parents_child(parent), person_weights={"Kit": F(1)}
        ).payments
    ]
    assert [p.cents for p in paid] == [750_00, 750_00]
    with pytest.raises(InvalidRowError, match="Ann and Bob"):
        _build(family_months=_spread(paid, families))
    (row,) = _build(family_months=_spread(paid[:1], families))
    assert row.paid_survivor == 750_00


TWO_RECORDS = {
    "two survivor records": [
        _pay("K", "A", "survivor", 750),
        _pay("K", "B", "survivor", 750),
    ],
    "a spouse and a widow": [
        _pay("K", "A", "retirement", 600),
        _pay("K", "B", "survivor", 900),
    ],
    "both funds": [
        _pay("K", "A", "disability", 300),
        _pay("K", "B", "retirement", 400),
    ],
    "one payment of nothing": [
        _pay("K", "A", "survivor", 0),
        _pay("K", "B", "survivor", 750),
    ],
    "two payments of nothing": [
        _pay("K", "A", "disability", 0),
        _pay("K", "B", "retirement", 0),
    ],
    "nobody of weight": [
        _pay("K", "A", "survivor", 750, 0),
        _pay("K", "B", "survivor", 750, 0),
    ],
    # The worker of a survivor record is dead, whatever name it was given.
    "a survivor under the worker's name": [
        _pay("B", "A", "survivor", 750),
        _pay("B", "B", "survivor", 750),
    ],
}


@pytest.mark.parametrize("families", (1, 2))
@pytest.mark.parametrize("payments", TWO_RECORDS.values(), ids=TWO_RECORDS)
def test_nobody_is_family_on_two_records_in_one_month(payments, families):
    other = [
        replace(row, family_id="other")
        for row in _spread([_pay("C", "C", "retirement", 1000)], 1)
    ]
    for pair in (payments, payments[::-1]):
        rows = _spread(pair, families)
        for ordered in (rows, rows[::-1]):
            with pytest.raises(InvalidRowError) as caught:
                _build(family_months=[*ordered, *other])
            # It names the month and both records, and no amount.
            assert str(caught.value) == (
                "a person is paid as a family member or survivor on more "
                "than one record in 2029-12: A and B"
            )


@pytest.mark.parametrize("families", (1, 2, 3))
def test_the_message_names_all_three_records_in_any_order(families):
    paid = [_pay("K", name, "survivor", 0) for name in "ABC"]
    for order in permutations(paid):
        rows = _spread(order, families)
        for ordered in (rows, rows[::-1]):
            with pytest.raises(InvalidRowError) as caught:
                _build(family_months=ordered)
            assert str(caught.value) == (
                "a person is paid as a family member or survivor on more "
                "than one record in 2029-12: A, B and C"
            )


@pytest.mark.parametrize("kind", ("retirement", "disability", "survivor"))
def test_an_own_benefit_stays_valid_beside_one_as_family(kind):
    own, family = _pay("K", "K", "disability", 400), _pay("K", "A", kind, 300)
    for pair in ((own, family), (family, own)):
        (row,) = _build(family_months=_spread(pair, 1))
        assert row.paid_oasi + row.paid_di == 700_00


APART = (
    "a person's own benefit and one as a family member or survivor stand in "
    "two families in 2029-12: "
)


def test_a_former_wifes_two_records_have_to_be_priced_together():
    """Hal gets $2,000, and his former wife $600 on her own record.

    42 U.S.C. 402(k)(3)(A) leaves her $400 of the $1,000 on his.
    """
    own = g.OwnBenefit(OLD_AGE, F(600), birth_year=1960)
    wen = g.Beneficiary(
        "Wen",
        g.Role.DIVORCED_SPOUSE,
        own_benefit=own,
        own_benefit_first=True,
        birth_year=1960,
    )
    hal = _hal_and_wen()["hal"]
    state = g.RecordState(g.FamilyKind.RETIREMENT, F(600), F(900), worker=own)
    hers = {"wen": g.HouseholdRecord("Wen", state, ())}
    rest = [FamilyMonth("HW", month, F(4), (), None) for month in MONTHS[1:]]
    together = _month({"hal": replace_members(hal, (wen,)), **hers})
    (row,) = _build(family_months=[together, *rest])
    assert _dollars(row.paid_oasi) == 2 * (2000 + 600 + 400)

    # Asked about his record alone, the payment rules don't hear of her $600.
    unaware = replace(wen, own_benefit=None, own_benefit_first=None)
    his = _month({"hal": replace_members(hal, (unaware,))})
    alone = _month(hers, person_weights={"Wen": F(2)})
    assert sorted(p.cents // 100 for p in his.payments) == [1000, 2000]
    assert [p.cents // 100 for p in alone.payments] == [600]
    alone = replace(alone, family_id="W")
    rows = [his, alone, *rest, *(replace(r, family_id="W") for r in rest)]
    for ordered in (rows, rows[::-1]):
        with pytest.raises(InvalidRowError) as caught:
            _build(family_months=ordered)
        assert str(caught.value) == APART + "Hal and Wen"


@pytest.mark.parametrize("kind", ("retirement", "disability", "survivor"))
@pytest.mark.parametrize(
    ("own", "family", "weight"), [(400, 300, 1), (0, 300, 1), (400, 0, 0)]
)
@pytest.mark.parametrize("record", ("A", "Z"))
def test_own_and_family_benefits_cant_stand_in_two_families(
    kind, own, family, weight, record
):
    pair = [
        _pay("K", "K", "disability", own, weight),
        _pay("K", record, kind, family, weight),
    ]
    other = [
        replace(row, family_id="other")
        for row in _spread([_pay("C", "C", "retirement", 1000)], 1)
    ]
    for payments in (pair, pair[::-1]):
        rows = _spread(payments, 2)
        for ordered in (rows, rows[::-1]):
            with pytest.raises(InvalidRowError) as caught:
                _build(family_months=[*ordered, *other])
            assert str(caught.value) == (
                APART + ("A and K" if record == "A" else "K and Z")
            )


def test_an_own_and_a_family_benefit_can_follow_each_other():
    """She's a wife until March, and draws her own benefit from April."""
    april = MONTHS.index(g.YearMonth(2030, 4))
    rows = []
    for i, month in enumerate(MONTHS):
        wife = (_pay("K", "A", "retirement", 600),) if i < april else ()
        own = (_pay("K", "K", "retirement", 900),) if i >= april else ()
        rows += [
            FamilyMonth("wife", month, F(1), wife, None),
            FamilyMonth("own", month, F(1), own, None),
        ]
    for ordered in (rows, rows[::-1]):
        (row,) = _build(family_months=ordered)
        assert _dollars(row.paid_oasi) == 4 * 600 + 8 * 900


@pytest.mark.parametrize("first", ("A", "K"))
def test_the_same_month_of_two_years_is_two_months(first):
    """$600 in January 2030 and $900 on B's record in January 2031."""
    months = [
        g.YearMonth(2029 + (11 + i) // 12, (11 + i) % 12 + 1)
        for i in range(24)
    ]
    paid = {
        ("one", g.YearMonth(2030, 1)): _pay("K", first, "retirement", 600),
        ("two", g.YearMonth(2031, 1)): _pay("K", "B", "survivor", 900),
    }
    rows = []
    for family in ("one", "two"):
        for month in months:
            held = paid.get((family, month))
            payments = () if held is None else (held,)
            rows.append(FamilyMonth(family, month, F(1), payments, None))
    years = (2030, 2031)
    for ordered in (rows, rows[::-1]):
        table = _build(
            years=years,
            family_months=ordered,
            people=[_person("P", 1, year=year) for year in years],
            refused_people=[],
            payroll_parameters=dict.fromkeys(years, PARAMETERS),
            unit_taxes=[replace(_units()[0], year=year) for year in years],
        )
        assert [_dollars(row.paid_oasi) for row in table] == [600, 900]


def _hold(name, month, *payments):
    return FamilyMonth(name, month, F(9), payments, None)


FEBRUARY = g.YearMonth(2030, 2)
SEVERAL_FAULTS = {
    "two people on two records": (
        [
            _hold("F0", NOW, _pay("N", "D", "survivor", 1)),
            _hold("F1", NOW, _pay("N", "C", "survivor", 1)),
            _hold("F2", NOW, _pay("M", "F", "survivor", 1)),
            _hold("F3", NOW, _pay("M", "E", "survivor", 1)),
        ],
        "on more than one record in 2029-12: E and F",
    ),
    "one person in two months": (
        [
            _hold("F0", FEBRUARY, _pay("K", "A", "survivor", 1)),
            _hold("F1", FEBRUARY, _pay("K", "B", "survivor", 1)),
            _hold("F2", NOW, _pay("K", "C", "survivor", 1)),
            _hold("F3", NOW, _pay("K", "D", "survivor", 1)),
        ],
        "on more than one record in 2029-12: C and D",
    ),
    "the earlier name in the later month": (
        [
            _hold("F0", FEBRUARY, _pay("A", "C", "survivor", 1)),
            _hold("F1", FEBRUARY, _pay("A", "D", "survivor", 1)),
            _hold("F2", NOW, _pay("Z", "E", "survivor", 1)),
            _hold("F3", NOW, _pay("Z", "F", "survivor", 1)),
        ],
        "on more than one record in 2029-12: E and F",
    ),
    "the earlier name apart in the later month": (
        [
            _hold("F0", FEBRUARY, _pay("A", "A", "retirement", 1)),
            _hold("F1", FEBRUARY, _pay("A", "C", "survivor", 1)),
            _hold("F2", NOW, _pay("Z", "Z", "retirement", 1)),
            _hold("F3", NOW, _pay("Z", "D", "survivor", 1)),
        ],
        "stand in two families in 2029-12: D and Z",
    ),
    "two people in two families": (
        [
            _hold("F0", NOW, _pay("N", "N", "retirement", 1)),
            _hold("F1", NOW, _pay("N", "A", "survivor", 1)),
            _hold("F2", NOW, _pay("M", "M", "retirement", 1)),
            _hold("F3", NOW, _pay("M", "B", "survivor", 1)),
        ],
        "stand in two families in 2029-12: B and M",
    ),
    "two records beside an own benefit": (
        [
            _hold("F0", NOW, _pay("K", "K", "retirement", 1)),
            _hold("F1", NOW, _pay("K", "B", "survivor", 1)),
            _hold("F2", NOW, _pay("K", "A", "survivor", 1)),
        ],
        "on more than one record in 2029-12: A and B",
    ),
    "two families and two kinds": (
        [
            _hold(
                "F0",
                NOW,
                _pay("A", "A", "retirement", 1),
                _pay("K", "A", "disability", 1),
            ),
            _hold("F1", NOW, _pay("A", "A", "retirement", 1)),
        ],
        "a worker's record appears in two families",
    ),
    "two kinds and two weights": (
        [
            _hold(
                "F0",
                NOW,
                _pay("A", "A", "retirement", 1),
                _pay("K", "A", "disability", 1),
            ),
            _hold("F1", NOW, _pay("N", "B", "retirement", 1)),
            _hold("F2", FEBRUARY, _pay("N", "B", "retirement", 1, 2)),
        ],
        "a worker's record has two kinds",
    ),
    "two weights and two families": (
        [
            _hold("F0", NOW, _pay("K", "K", "retirement", 1)),
            _hold("F1", NOW, _pay("K", "A", "survivor", 1, 2)),
        ],
        "a person has two weights",
    ),
    "twice on a record and two families": (
        [
            _hold("F0", NOW, *[_pay("A", "A", "retirement", 1)] * 2),
            _hold("F1", NOW, _pay("A", "A", "retirement", 1)),
            _hold("F2", NOW, _pay("A", "A", "retirement", 1)),
        ],
        "a person on a worker's record appears twice",
    ),
    "a row before the table and one after": (
        [
            _hold("F0", g.YearMonth(2031, 5)),
            _hold("F1", g.YearMonth(2028, 5)),
            _hold("F2", g.YearMonth(2032, 5)),
        ],
        "a row belongs to 2028, outside the table",
    ),
}


@pytest.mark.parametrize(
    ("rows", "message"), SEVERAL_FAULTS.values(), ids=SEVERAL_FAULTS
)
def test_the_same_rows_give_one_message_in_any_order(rows, message):
    held = {(row.family_id, row.benefit_month) for row in rows}
    names = {row.family_id for row in rows if row.benefit_month in MONTHS}
    rest = [
        _hold(name, month)
        for name in sorted(names)
        for month in MONTHS
        if (name, month) not in held
    ]
    for order in permutations(rows):
        with pytest.raises(ProgramTableError) as caught:
            _build(family_months=[*order, *rest])
        assert str(caught.value).endswith(message)


def test_drawn_payments_are_refused_by_the_plain_rule():
    """Compare every two payments of a person in a month, in any order."""
    rng = np.random.default_rng(705)
    names, seen = "ABC", {"paid": 0, "several": 0, "apart": 0}
    for _ in range(150):
        held = {(f, month): [] for f in "XYZ" for month in MONTHS}
        rows = []
        for month in MONTHS[:2]:
            for worker in names:
                kind = str(rng.choice(["retirement", "survivor"]))
                family = str(rng.choice(list("XYZ")))
                for person in names:
                    if rng.random() < 0.2:
                        payment = _pay(person, worker, kind, 100)
                        held[family, month].append(payment)
                        rows.append((month, person, worker, kind, family))
        several, apart = [], []
        for one, two in combinations(rows, 2):
            if one[:2] != two[:2]:
                continue
            own = [r[1] == r[2] and r[3] != "survivor" for r in (one, two)]
            if not any(own):
                several.append((*one[:2], {one[2], two[2]}))
            elif one[4] != two[4]:
                apart.append((*one[:2], {one[2], two[2]}))
        months = [
            FamilyMonth(name, month, F(9), tuple(payments), None)
            for (name, month), payments in held.items()
        ]
        shuffled = [months[i] for i in rng.permutation(len(months))]
        found = several or apart
        if not found:
            (row,) = _build(family_months=months)
            assert (row,) == _build(family_months=shuffled)
            assert _dollars(row.paid_oasi) == 100 * len(rows)
            seen["paid"] += 1
            continue
        first = min(each[:2] for each in found)
        records = sorted(set().union(*(r[2] for r in found if r[:2] == first)))
        expected = (
            f"in {first[0]}: {', '.join(records[:-1])} and {records[-1]}"
        )
        for ordered in (months, shuffled):
            with pytest.raises(InvalidRowError) as caught:
                _build(family_months=ordered)
            assert str(caught.value).endswith(expected)
            assert ("two families" in str(caught.value)) is (not several)
        seen["several" if several else "apart"] += 1
    assert min(seen.values()) >= 15


def test_a_person_can_change_records_from_month_to_month():
    """A wife until March is a widow on another record from April."""
    wife = MONTHS[: MONTHS.index(g.YearMonth(2030, 4))]
    rows = [
        replace(
            row,
            payments=(
                (_pay("K", "A", "retirement", 600),)
                if row.benefit_month in wife
                else (_pay("K", "B", "survivor", 900),)
            ),
        )
        for row in _spread((), 1)
    ]
    (row,) = _build(family_months=rows)
    assert _dollars(row.paid_oasi) == 4 * 600 + 8 * 900


def test_withholding_reaches_a_worker_without_family():
    """600.50 less 100 leaves 500.50, and 500 is paid."""
    alone = {"wen": _hal_and_wen()["wen"]}
    row = _month(
        alone, own_withheld={"wen": F(100)}, person_weights={"Wen": F(2)}
    )
    assert [(p.person_id, p.cents) for p in row.payments] == [("Wen", 500_00)]


def test_nothing_is_withheld_from_a_worker_without_a_benefit():
    records = _late_parents_child("Ann")
    weights = {"Kit": F(1)}
    (kit,) = _month(records, person_weights=weights).payments
    assert (kit.person_id, kit.worker_id, kit.cents) == ("Kit", "Ann", 750_00)
    with pytest.raises(InvalidRowError, match="more is withheld"):
        _month(records, own_withheld={"Ann's": F(1)}, person_weights=weights)


@pytest.mark.parametrize("blank", (" ", "\t", "\u2003"))
def test_a_record_with_a_blank_name_is_refused(blank):
    records = {blank: _hal_and_wen()["wen"]}
    outcome = _outcome(records)
    # The payment rules answer, so only this module can refuse the name.
    assert outcome.unsupported is None
    with pytest.raises(InvalidRowError, match="a key of worker_ids"):
        _month(
            records,
            outcome=outcome,
            own_withheld={blank: F(100)},
            person_weights={"Wen": F(2)},
        )


@pytest.mark.parametrize("answer", ("paid", "refused", "not an outcome"))
@pytest.mark.parametrize("key", ("", " ", "\t", "\u2003", None, 7))
@pytest.mark.parametrize(
    "name", ("worker_ids", "own_withheld", "person_weights")
)
def test_every_key_of_every_mapping_is_a_name(name, key, answer):
    records = _hal_and_wen()
    outcome = _outcome(records)
    if answer == "refused":
        kit = (g.Beneficiary("Kit", g.Role.CHILD),)
        outcome = _outcome(
            {k: replace_members(r, kit) for k, r in records.items()}
        )
        assert outcome.unsupported is not None
    held = {
        "worker_ids": {"hal": "Hal", "wen": "Wen"},
        "own_withheld": {"hal": F(0), "wen": F(0)},
        "person_weights": {"Hal": F(2), "Wen": F(2)},
    }
    # The value is wrong too, so the message shows that keys come first.
    held[name][key] = None
    if answer == "not an outcome":
        outcome = answer
    with pytest.raises(InvalidRowError, match=f"a key of {name} must be text"):
        _month(records, outcome=outcome, **held)


def test_an_own_benefit_needs_its_record():
    with pytest.raises(OwnRecordMissingError):
        _month(_hal_and_wen(order=("hal",)))


def test_a_declared_own_benefit_of_zero_needs_its_record():
    """A benefit of $0 is an answer. Only ``None`` says there is none."""
    zero = g.OwnBenefit(OLD_AGE, F(0), birth_year=1960)
    records = _hal_and_wen()
    (wen,) = records["hal"].beneficiaries
    hal = replace_members(records["hal"], (replace(wen, own_benefit=zero),))
    alone = {"hal": hal}
    (row,) = dict(_outcome(alone).benefits.records)["hal"].beneficiaries
    assert row.own_benefit == 0 and row.own_benefit is not None
    with pytest.raises(OwnRecordMissingError):
        _month(alone)
    # A record that pays her $0 is the record that was asked for.
    state = g.RecordState(g.FamilyKind.RETIREMENT, F(0), F(0), worker=zero)
    both = {"hal": hal, "wen": g.HouseholdRecord("Wen", state, ())}
    paid = _month(both).payments
    assert sorted((p.person_id, p.worker_id, p.cents) for p in paid) == [
        ("Hal", "Hal", 2000_00),
        ("Wen", "Hal", 1000_00),
        ("Wen", "Wen", 0),
    ]
    # Without a benefit of her own she needs no record.
    none = replace(
        wen, own_benefit=None, own_benefit_first=None, birth_year=1960
    )
    single = {"hal": replace_members(records["hal"], (none,))}
    assert len(_month(single).payments) == 2


def test_an_own_benefit_must_match_its_record():
    """With the workers' IDs swapped, Wen's record pays another amount."""
    with pytest.raises(OwnRecordMissingError):
        _month(_hal_and_wen(), worker_ids={"hal": "Wen", "wen": "Hal"})


@pytest.mark.parametrize("disabled", (False, True))
@pytest.mark.parametrize("dollars", (0, 600))
def test_a_paid_own_benefit_has_to_be_declared(dollars, disabled):
    """The payment rules were told that somebody else owns record x."""
    own = g.OwnBenefit(OLD_AGE, F(dollars), birth_year=1960)
    hal = _hal_and_wen(disabled=disabled)["hal"]
    (wen,) = hal.beneficiaries
    unaware = replace(wen, own_benefit=None, own_benefit_first=None)
    state = g.RecordState(
        g.FamilyKind.RETIREMENT, F(dollars), F(dollars), worker=own
    )
    records = {
        "hal": replace_members(hal, (unaware,)),
        "x": g.HouseholdRecord("somebody else", state, ()),
    }
    paid = _month(
        records,
        person_weights=dict.fromkeys(("Hal", "Wen", "Xia"), 1),
        worker_ids={"hal": "Hal", "x": "Xia"},
    ).payments
    assert sorted(p.cents // 100 for p in paid) == sorted(
        [dollars, 1000, 2000]
    )
    for keys in (("hal", "x"), ("x", "hal")):
        workers = {"hal": "Hal", "x": "Wen"}
        with pytest.raises(InvalidRowError) as caught:
            _month(records, worker_ids={key: workers[key] for key in keys})
        assert str(caught.value) == (
            "a person's own benefit isn't declared beside one as a family "
            "member or survivor in 2029-12: Hal and Wen"
        )


def test_an_undeclared_own_benefit_counts_beside_a_family_benefit_of_0():
    """The family maximum leaves Wen nothing on Hal's record."""
    own = g.OwnBenefit(OLD_AGE, F(600), birth_year=1960)
    full = _hal_and_wen()["hal"]
    wen = g.Beneficiary("Wen", g.Role.SPOUSE, birth_year=1960)
    hal = replace(full, state=replace(full.state, family_maximum=F(2000)))
    state = g.RecordState(g.FamilyKind.RETIREMENT, F(600), F(900), worker=own)
    records = {
        "hal": replace_members(hal, (wen,)),
        "x": g.HouseholdRecord("somebody else", state, ()),
    }
    paid = _month(
        records,
        person_weights=dict.fromkeys(("Hal", "Wen", "Xia"), 1),
        worker_ids={"hal": "Hal", "x": "Xia"},
    ).payments
    assert ("Wen", "Hal", 0) in [
        (p.person_id, p.worker_id, p.cents) for p in paid
    ]
    with pytest.raises(InvalidRowError, match="isn't declared .* Hal and Wen"):
        _month(records, worker_ids={"hal": "Hal", "x": "Wen"})


def test_the_first_of_two_undeclared_own_benefits_is_named():
    own = g.OwnBenefit(OLD_AGE, F(600), birth_year=1960)
    state = g.RecordState(g.FamilyKind.RETIREMENT, F(600), F(900), worker=own)
    members = (
        g.Beneficiary("Wen", g.Role.SPOUSE, birth_year=1960),
        g.Beneficiary("Kit", g.Role.CHILD),
    )
    for ordered in (members, members[::-1]):
        records = {
            "hal": replace_members(_hal_and_wen()["hal"], ordered),
            "x": g.HouseholdRecord("somebody", state, ()),
            "y": g.HouseholdRecord("somebody else", state, ()),
        }
        for x, y in (("Wen", "Kit"), ("Kit", "Wen")):
            with pytest.raises(InvalidRowError, match=": Hal and Kit$"):
                _month(records, worker_ids={"hal": "Hal", "x": x, "y": y})


@pytest.mark.parametrize("case", ("undeclared", "declared", "not entitled"))
def test_nobody_is_a_beneficiary_on_their_own_record(case):
    """The payment rules refuse it, but don't see the names given here."""
    hal = _hal_and_wen()["hal"]
    wen = g.Beneficiary("Wen", g.Role.DIVORCED_SPOUSE, birth_year=1960)
    if case == "declared":
        wen = replace(
            wen, own_benefit=hal.state.worker, own_benefit_first=True
        )
    if case == "not entitled":
        state = g.RecordState(
            g.FamilyKind.RETIREMENT,
            F(2000),
            F(3500),
            conditions=frozenset({g.RecordCondition.WORKER_NOT_ENTITLED}),
        )
        hal = replace(hal, state=state)
    records = {"hal": replace_members(hal, (wen,))}
    with pytest.raises(g.InvalidFamilyInput, match="on their own record"):
        replace(records["hal"], worker_id="Wen")
    with pytest.raises(InvalidRowError, match="on their own record"):
        _month(records, worker_ids={"hal": "Wen"}, person_weights={"Wen": 2})


def test_a_late_worker_is_nobodys_survivor_on_the_own_record():
    records = _late_parents_child("Ann")
    weights = {"Kit": F(2)}
    assert len(_month(records, person_weights=weights).payments) == 1
    with pytest.raises(InvalidRowError, match="on their own record"):
        _month(records, worker_ids={"Ann's": "Kit"}, person_weights=weights)


def test_a_mapping_doesnt_have_to_be_a_dict():
    records = _hal_and_wen()
    held = {
        "worker_ids": {"hal": "Hal", "wen": "Wen"},
        "own_withheld": {"hal": F(0), "wen": F(0)},
        "person_weights": {"Hal": F(2), "Wen": F(2)},
    }
    views = {name: MappingProxyType(each) for name, each in held.items()}
    assert _month(records, **views) == _month(records, **held)
    parameters = MappingProxyType({2030: PARAMETERS})
    assert _build(payroll_parameters=parameters) == _build()


def test_family_month_needs_everybodys_weight():
    with pytest.raises(InvalidRowError, match="exactly the people"):
        _month(_hal_and_wen(), person_weights={"Hal": F(2)})
    records = _hal_and_wen()
    first = _month(
        records,
        outcome=_outcome(records, 5),
        person_weights={"Hal": F(2), "Wen": F(3)},
    )
    others = [FamilyMonth("HW", month, F(5), (), None) for month in MONTHS[1:]]
    (row,) = _build(family_months=[first, *others])
    assert _dollars(row.paid_oasi) == 2 * 2_000 + 3 * 999 == 6_997
    assert row.payment_coverage.weight == 12 * 5


def test_a_payment_of_nothing_needs_a_weight_too():
    """The earnings test can withhold all of a worker's benefit."""
    row = _month(_hal_and_wen(), 2000)
    (hal,) = (p for p in row.payments if p.person_id == "Hal")
    assert (hal.cents, hal.weight) == (0, 2)
    with pytest.raises(InvalidRowError, match="exactly the people"):
        _month(_hal_and_wen(), 2000, person_weights={"Wen": F(2)})


def test_each_member_keeps_a_weight_through_the_payment_rules():
    records = _hal_and_wen()
    row = _month(
        records,
        outcome=_outcome(records, 180),
        person_weights={"Hal": 100, "Wen": F(80)},
    )
    assert row.weight == 180
    held = {(p.person_id, p.worker_id): p.weight for p in row.payments}
    assert held == {
        ("Hal", "Hal"): 100,
        ("Wen", "Hal"): 80,
        ("Wen", "Wen"): 80,
    }


def test_a_refused_outcome_keeps_its_reason_and_weight():
    records = _hal_and_wen()
    kit = g.Beneficiary("Kit", g.Role.CHILD)
    records = {
        key: replace_members(record, (kit,)) for key, record in records.items()
    }
    # Three people of weight 2. Nobody is paid, so nobody's weight is read.
    for weights in ({"Hal": F(2), "Wen": F(2)}, {}, None):
        row = _month(
            records, outcome=_outcome(records, 6), person_weights=weights
        )
        assert (row.refusal, row.payments, row.weight) == (
            "combined_family_maximum",
            (),
            F(6),
        )


def replace_members(record, members):
    return g.HouseholdRecord(record.worker_id, record.state, members)


# ---- named faults and small rules -----------------------------------------


def test_a_disabled_workers_child_is_paid_by_di():
    assert paying_fund("disability") == "DI"
    assert paying_fund("retirement") == paying_fund("survivor") == "OASI"
    families = [row for row in _families() if row.family_id == "disabled"]
    (row,) = _build(family_months=families)
    assert _dollars(row.paid_di) == 3 * 1500 * 12
    assert row.paid_oasi == 0
    with pytest.raises(InvalidRowError):
        paying_fund("DI")


def test_decembers_benefit_belongs_to_the_next_year():
    assert paid_year(g.YearMonth(2029, 12)) == 2030
    assert paid_year(g.YearMonth(2030, 1)) == 2030
    assert paid_year(g.YearMonth(2030, 11)) == 2030
    december = [
        replace(row, payments=()) if row.benefit_month != NOW else row
        for row in _families()
    ]
    (row,) = _build(family_months=december)
    assert _dollars(row.paid_oasi) == 2 * 2200 + 900


def test_a_unit_paid_by_both_funds_stays_unresolved():
    (row,) = _build(unit_taxes=_units()[2:3])
    assert (row.tax_oasi, row.tax_di) == (0, 0)
    assert _dollars(row.tax_fund_unresolved) == 2_154


def test_refused_months_stay_in_the_weight():
    families = _families()
    kept = [row for row in families if row.refusal is None]
    (all_rows,) = _build()
    (answered,) = _build(family_months=kept)
    assert answered.payment_coverage.weight == 125
    assert all_rows.payment_coverage.weight == 185
    assert all_rows.paid_oasi == answered.paid_oasi


def test_only_refusals_leave_no_amount():
    refused = [row for row in _families() if row.refusal]
    (row,) = _build(family_months=refused, people=[], unit_taxes=_units()[3:])
    for name in (*PAID, *CONTRIBUTIONS, *EARNINGS, *TAX):
        assert getattr(row, name) is None
    assert row.payment_coverage.refused_share == 1
    known_zero = [replace(row, refusal=None) for row in refused]
    (row,) = _build(family_months=known_zero)
    assert row.paid_oasi == row.paid_di == 0


def test_answers_without_weight_beside_refusals_give_no_amount():
    refused = [row for row in _families() if row.refusal]
    weightless = [
        _weightless(row) for row in _families() if row.family_id == "retired"
    ]
    units = [replace(_units()[0], weight=F(0)), _units()[3]]
    (row,) = _build(family_months=refused + weightless, unit_taxes=units)
    for name in (*PAID, *TAX):
        assert getattr(row, name) is None
    assert row.payment_coverage.rows == 24
    assert row.payment_coverage.refused_rows == 12
    assert row.payment_coverage.refused_share == 1


def test_a_refusal_of_weight_0_is_counted_with_its_reason():
    """It takes no share, and it stays in the rows and the reasons."""
    month = FamilyMonth("none", NOW, F(0), (), "no_record")
    unit = UnitTax("U0", 2030, F(0), None, None, None, "no_record")
    (row,) = _build(
        family_months=[*_spread((), 1), month],
        people=_people()[:1],
        refused_people=[RefusedPersonYear("P0", 2030, F(0), "no_record")],
        unit_taxes=[_units()[0], unit],
    )
    for covered, rows in (
        (row.payment_coverage, 13),
        (row.payroll_coverage, 2),
        (row.tax_coverage, 2),
    ):
        assert (covered.rows, covered.refused_rows) == (rows, 1)
        assert covered.reasons == (("no_record", 1, F(0)),)
        assert covered.refused_weight == covered.refused_share == 0
    assert None not in _amounts(row).values()


def test_fractions_of_weights_and_cents_stay_exact():
    units = [
        UnitTax("U", 2030, F(1, 3), 1, 0, _split("0.001", "0.0002"), None)
    ]
    (row,) = _build(unit_taxes=units)
    assert row.tax_oasi == F(1, 30)
    assert row.tax_hi == F(1, 150)


@pytest.mark.parametrize("kind", (np.int16, np.int32, np.int64))
def test_weights_and_amounts_leave_fixed_width_integers_behind(kind):
    """``Fraction(np.int32(2000))`` counts in 32 bits until it's rebuilt."""

    def families(*weights):
        return [
            FamilyMonth(
                "F",
                month,
                sum(F(int(w.numerator), w.denominator) for w in weights),
                tuple(
                    Payment(f"P{i}", "P0", "retirement", 1000_00, weight)
                    for i, weight in enumerate(weights)
                    if month == NOW or len(weights) == 1
                ),
                None,
            )
            for month in MONTHS
        ]

    fixed = F(kind(2000))
    (row,) = _build(family_months=families(fixed))
    assert row.paid_oasi == 12 * 2000 * 1000_00 == 2_400_000_000
    # 2,000 + 1/11 + 10/11 people of $1,000, in both orders.
    rest = (F(1, 11), F(10, 11))
    for weights in ((fixed, *rest), (*rest, fixed)):
        (row,) = _build(family_months=families(*weights))
        assert row.paid_oasi == 2001 * 1000_00
    # The month, the refused person and the unit take the same route.
    small = F(kind(3), kind(2))
    for held in (
        Payment("P", "P", "retirement", 1, small),
        FamilyMonth("F", NOW, small, (), None),
        RefusedPersonYear("P", 2030, small, "why"),
        replace(_units()[0], weight=small),
    ):
        assert held.weight == F(3, 2)
        parts = (held.weight.numerator, held.weight.denominator)
        assert [type(part) for part in parts] == [int, int]


@pytest.mark.parametrize("kind", (np.int16, np.int32, np.int64))
def test_withheld_dollars_leave_fixed_width_integers_behind(kind):
    # 250.20 off 2,000 leaves 1,749.80, and 1,749 is paid.
    withheld = {"hal": F(kind(1251), kind(5)), "wen": F(kind(0))}
    row = _month(_hal_and_wen(), own_withheld=withheld)
    assert _by_fund(row) == {"OASI": 2748, "DI": 0}


# ---- refusals -------------------------------------------------------------


@pytest.mark.parametrize(
    "build",
    [
        lambda: Payment("", "W", "retirement", 1, 1),
        lambda: Payment("P", "  ", "retirement", 1, 1),
        lambda: Payment("P", "W", "retired", 1, 1),
        lambda: Payment("P", "W", "retirement", -1, 1),
        lambda: Payment("P", "W", "retirement", 1.0, 1),
        lambda: Payment("P", "W", "retirement", True, 1),
        lambda: Payment("P", "W", "retirement", 1, -1),
        lambda: Payment("P", "W", "retirement", 1, 1.0),
        lambda: Payment("P", "W", "retirement", 1, None),
        lambda: Payment("P", "W", "retirement", 1, True),
        lambda: FamilyMonth("F", "2030-01", F(1), (), None),
        lambda: FamilyMonth("F", NOW, F(-1), (), None),
        lambda: FamilyMonth("F", NOW, 1.5, (), None),
        lambda: FamilyMonth("F", NOW, F(1), ("P",), None),
        lambda: FamilyMonth("F", NOW, F(1), (), " "),
        lambda: FamilyMonth(
            "F", NOW, F(1), (_pay("P", "P", "retirement", 1),), "refused"
        ),
        lambda: RefusedPersonYear("P", 2030, F(1), ""),
        lambda: RefusedPersonYear("P", "2030", F(1), "why"),
        lambda: UnitTax("U", 2030, F(1), 0, 0, _split("1", "1"), None),
        lambda: UnitTax("U", 2030, F(1), 1, 0, None, None),
        lambda: UnitTax("U", 2030, F(1), 1, -1, _split("1", "1"), None),
        lambda: UnitTax("U", 2030, F(1), 1, 0, _split("1", "1"), "why"),
        lambda: UnitTax("U", 2030, F(1), None, None, None, None),
        lambda: UnitTax(
            "U",
            2030,
            F(1),
            1,
            0,
            FundAllocation(Decimal(1), Decimal(1), Decimal(3)),
            None,
        ),
        lambda: UnitTax("U", 2030, F(1), 1, 0, _split("NaN", "1"), None),
        lambda: _build(family_months=["row"]),
        lambda: _build(people=["row"]),
        lambda: _build(refused_people=["row"]),
        lambda: _build(unit_taxes=["row"]),
        lambda: _month(_hal_and_wen(), 2001),
        lambda: _month(_hal_and_wen(), -1),
        lambda: _month(_hal_and_wen(), benefit_month=MONTHS[1]),
        lambda: _month(_hal_and_wen(), worker_ids={"hal": "Hal"}),
        lambda: _month(_hal_and_wen(), own_withheld={}),
        lambda: _month(_hal_and_wen(), outcome="paid"),
        lambda: _month(_hal_and_wen(), person_weights={"Hal": 1}),
        lambda: _month(
            _hal_and_wen(), person_weights={"Hal": 1, "Wen": 1, "X": 5}
        ),
        lambda: _month(_hal_and_wen(), person_weights={"Hal": 1, "Wen": -1}),
        lambda: _month(_hal_and_wen(), person_weights=1),
        lambda: _month(_hal_and_wen(), person_weights=None),
        lambda: _month(
            _hal_and_wen(), worker_ids={"hal": "Wen", "wen": "Wen"}
        ),
        lambda: paid_year("2030-01"),
    ],
)
def test_invalid_rows(build):
    with pytest.raises(InvalidRowError) as caught:
        build()
    assert isinstance(caught.value, ProgramTableError)
    assert isinstance(caught.value, ValueError)


def test_a_record_has_one_kind_a_month():
    both = replace(
        _families()[0],
        payments=(
            _pay("R", "R", "retirement", 1),
            _pay("S", "R", "disability", 1),
        ),
    )
    with pytest.raises(InvalidRowError):
        _build(family_months=[both, *_families()[1:]])


@pytest.mark.parametrize("month", [0, 1, 11])
def test_a_person_has_one_weight(month):
    """On two records in one month, and from month to month."""
    families = [row for row in _families() if row.family_id == "retired"]
    own = Payment("S", "S", "retirement", 1, F(3))
    families[month] = replace(
        families[month], payments=(families[month].payments[0], own)
    )
    with pytest.raises(InvalidRowError, match="a person has two weights"):
        _build(family_months=families)
    families = _families()
    both = (*families[0].payments, own)
    families[0] = replace(families[0], payments=both)
    with pytest.raises(InvalidRowError, match="a person has two weights"):
        _build(family_months=families)
    same = (*families[0].payments[:2], replace(own, weight=2))
    _build(family_months=[replace(families[0], payments=same), *families[1:]])


@pytest.mark.parametrize("blank", (" ", "\t", "\u2003"))
def test_a_blank_person_is_refused_in_answered_payroll_rows(blank):
    person = _person(blank, F(3, 2), ("covered_wage", 10_000))
    for people in ([person], [person, person], [*_people(), person]):
        with pytest.raises(InvalidRowError, match="person_id"):
            _build(people=people)
    with pytest.raises(InvalidRowError, match="person_id"):
        RefusedPersonYear(blank, 2030, F(1), "why")


def test_duplicate_rows():
    families = _families()
    other = replace(families[0], family_id="copy")
    twice = replace(families[0], payments=(families[0].payments[0],) * 2)
    refused = RefusedPersonYear("P1", 2030, F(1), "why")
    for changes in (
        {"family_months": [*families, families[0]]},
        {"family_months": [*families, other]},
        {"family_months": [twice, *families[1:]]},
        {"people": [*_people(), _people()[0]]},
        {"refused_people": [refused]},
        {"refused_people": [replace(refused, person_id="Z")] * 2},
        {"unit_taxes": [*_units(), _units()[3]]},
    ):
        with pytest.raises(DuplicateRowError):
            _build(**changes)


def test_a_family_cannot_skip_a_month():
    families = _families()
    skipped = [
        row
        for row in families
        if (row.family_id, row.benefit_month) != ("widow", MONTHS[2])
    ]
    with pytest.raises(FamilyGapError):
        _build(family_months=skipped)


def test_years_must_be_whole_and_covered():
    families = _families()
    late = RefusedPersonYear("Z", 2031, F(1), "why")
    weightless = [_weightless(row) for row in families]
    for changes in (
        {"years": ()},
        {"years": (2030, 2032)},
        {"years": (2031, 2030)},
        {"years": (2030, 2030)},
        {"years": (2012,)},
        {"years": (2030, 2031)},
        {"refused_people": [late]},
        {"family_months": [r for r in families if r.benefit_month != NOW]},
        {
            "family_months": [
                r for r in families if r.benefit_month != MONTHS[-1]
            ]
        },
        {"family_months": []},
        {"family_months": weightless},
        {"people": [], "refused_people": []},
        {"people": [], "refused_people": [replace(late, year=2030, weight=0)]},
        {"unit_taxes": []},
        {"unit_taxes": [replace(_units()[0], year=2029)]},
        {"people": [_person("P", 1, ("noncovered", 1), year=2029)]},
    ):
        with pytest.raises(YearsError):
            _build(**changes)


def test_payroll_errors_pass_through():
    with pytest.raises(PayrollInputError, match="missing parameters"):
        _build(payroll_parameters={})


class _Unread:
    """Rows that nobody may look at yet."""

    def __iter__(self):
        raise AssertionError("a row was read")


@pytest.mark.parametrize(
    "parameters",
    [
        {2030: PARAMETERS, " ": PARAMETERS},
        {" ": PARAMETERS, 2030: PARAMETERS},
        {2030.0: PARAMETERS},
        {2030: PARAMETERS, 2031.0: PARAMETERS},
        {2030: PARAMETERS, "2031": PARAMETERS},
        {2030: PARAMETERS, True: PARAMETERS},
        {2030: PARAMETERS, None: PARAMETERS},
        {F(2030): PARAMETERS},
        {Decimal(2030): PARAMETERS},
        {np.int64(2030): PARAMETERS},
        None,
        [(2030, PARAMETERS)],
        {2030: PARAMETERS}.items(),
    ],
)
def test_payroll_parameters_need_whole_years(parameters):
    with pytest.raises(InvalidRowError, match="payroll_parameters"):
        _build(payroll_parameters=parameters)
    unread = dict.fromkeys(
        ("family_months", "people", "refused_people", "unit_taxes"), _Unread()
    )
    with pytest.raises(InvalidRowError, match="payroll_parameters"):
        _build(payroll_parameters=parameters, **unread)


def test_payroll_parameters_of_an_unused_year_are_allowed():
    every = dict.fromkeys((2029, 2030, 2031), PARAMETERS)
    assert _build(payroll_parameters=every) == _build()


def test_no_mapping_among_the_arguments_goes_unchecked():
    """The tests above and ``test_every_key_of_every_mapping_is_a_name`` try
    these four. Another one needs a check and a test of its own."""
    found = {
        (name, argument.name)
        for name in module.__all__
        if not name.endswith("Error")
        for argument in inspect.signature(
            getattr(module, name)
        ).parameters.values()
        if "Mapping" in str(argument.annotation)
        or "dict" in str(argument.annotation)
    }
    assert found == {
        ("family_month", "worker_ids"),
        ("family_month", "own_withheld"),
        ("family_month", "person_weights"),
        ("build_yearly_program_table", "payroll_parameters"),
    }


def test_payroll_rates_below_the_disability_share_are_refused():
    low = replace(
        PARAMETERS, employee_rate=F(8, 1000), employer_rate=F(8, 1000)
    )
    people = [_person("P", 1, ("covered_wage", 1_000))]
    with pytest.raises(ProgramTableError, match="below DI's share"):
        _build(people=people, payroll_parameters={2030: low})
    even = replace(low, employer_rate=F(10, 1000))
    (row,) = _build(people=people, payroll_parameters={2030: even})
    assert (row.contributions_oasi, row.contributions_di) == (0, 1_800)


# ---- properties on drawn tables -------------------------------------------

YEARS = (2029, 2030)


def _draw(rng):
    """Draw two years of families, earners and tax units."""

    def weight():
        return F(int(rng.integers(1, 50)), int(rng.integers(1, 8)))

    def refused():
        return rng.random() < 0.2

    families = []
    # December 2028 to November 2030 are paid in 2029 and 2030.
    months = [
        g.YearMonth(2028 + (11 + i) // 12, (11 + i) % 12 + 1)
        for i in range(24)
    ]
    for f in range(int(rng.integers(2, 6))):
        kind = str(rng.choice(["retirement", "disability", "survivor"]))
        size = int(rng.integers(0, 4))
        own = [weight() for _ in range(size)]
        mass = sum(own, F(0)) or weight()
        start = 0 if f == 0 else int(rng.integers(0, 20))
        for month in months[start:]:
            why = str(rng.choice(["one", "two"])) if refused() else None
            families.append(
                FamilyMonth(
                    f"F{f}",
                    month,
                    mass,
                    (
                        ()
                        if why
                        else tuple(
                            Payment(
                                f"F{f}P{i}",
                                f"F{f}P0",
                                kind,
                                100 * int(rng.integers(0, 3000)),
                                own[i],
                            )
                            for i in range(size)
                        )
                    ),
                    why,
                )
            )
    people, missing, units = [], [], []
    for year in YEARS:
        for p in range(int(rng.integers(2, 6))):
            if p and refused():
                missing.append(
                    RefusedPersonYear(f"P{p}", year, weight(), "why")
                )
                continue
            earned = [
                (
                    str(
                        rng.choice(
                            [
                                "covered_wage",
                                "covered_self_employment",
                                "noncovered",
                                "unresolved",
                            ]
                        )
                    ),
                    int(rng.integers(0, 150_000)),
                )
                for _ in range(int(rng.integers(0, 3)))
            ]
            people.append(_person(f"P{p}", weight(), *earned, year=year))
        for u in range(int(rng.integers(2, 7))):
            if u and refused():
                units.append(
                    UnitTax(f"U{u}", year, weight(), None, None, None, "why")
                )
                continue
            oasi, di = [(0, 900), (900, 0), (900, 900)][int(rng.integers(3))]
            split = _split(
                str(int(rng.integers(-500, 5000)) / 100),
                str(int(rng.integers(-500, 5000)) / 100),
            )
            units.append(
                UnitTax(f"U{u}", year, weight(), oasi, di, split, None)
            )
    return {
        "years": YEARS,
        "family_months": families,
        "people": people,
        "refused_people": missing,
        "unit_taxes": units,
        "payroll_parameters": dict.fromkeys(YEARS, PARAMETERS),
    }


def _shuffled(rng, inputs):
    return {
        name: (
            [rows[i] for i in rng.permutation(len(rows))]
            if isinstance(rows, list)
            else rows
        )
        for name, rows in inputs.items()
    }


def _plain(inputs, year):
    """Add everything up person by person."""
    totals = dict.fromkeys((*PAID, *CONTRIBUTIONS, *TAX), F(0))
    for row in inputs["family_months"]:
        month = row.benefit_month
        if (month.year + (month.month == 12)) != year:
            continue
        for payment in row.payments:
            amount = payment.weight * payment.cents
            if payment.record_kind == "disability":
                totals["paid_di"] += amount
            else:
                totals[f"paid_{payment.record_kind}"] += amount
                totals["paid_oasi"] += amount
    for person in inputs["people"]:
        if person.year != year:
            continue
        pay = compute_person_year(person, PARAMETERS)
        taxable = pay.oasdi_taxable_wages_person + pay.oasdi_taxable_se_person
        for name, amount in zip(
            CONTRIBUTIONS,
            (
                pay.employee_contributions,
                pay.employer_contributions,
                pay.self_employment_contributions,
                pay.total_contributions - F(18, 1000) * taxable,
                F(18, 1000) * taxable,
            ),
            strict=True,
        ):
            totals[name] += person.weight * amount
    for unit in inputs["unit_taxes"]:
        if unit.year != year or unit.refusal:
            continue
        name = (
            "tax_fund_unresolved"
            if unit.oasi_benefits and unit.di_benefits
            else "tax_oasi" if unit.oasi_benefits else "tax_di"
        )
        totals[name] += unit.weight * F(unit.split.oasdi) * 100
        totals["tax_hi"] += unit.weight * F(unit.split.hi) * 100
    return totals


def _has_to_be_missing(inputs, year):
    """Name the amounts that no answered row knows, from the rows alone."""
    missing = set()
    months = [
        row
        for row in inputs["family_months"]
        if row.benefit_month.year + (row.benefit_month.month == 12) == year
    ]
    if all(row.refusal for row in months):
        missing.update(PAID)
    if all(row.refusal for row in inputs["unit_taxes"] if row.year == year):
        missing.update(TAX)
    people = [person for person in inputs["people"] if person.year == year]
    if not people:
        missing.update(EARNINGS)
    # No contribution from anybody, and either nobody answered or somebody
    # has earnings of unknown coverage.
    contributed = any(
        compute_person_year(person, PARAMETERS).total_contributions
        for person in people
    )
    unknown = any(
        part.amount_cents and part.probabilities.unresolved
        for person in people
        for part in person.components
    )
    if not contributed and (unknown or not people):
        missing.update(CONTRIBUTIONS)
    return missing


def _refuse_year(inputs, block, year):
    """Turn every answered row of a block's year into a refusal."""

    def answered(row):
        month = getattr(row, "benefit_month", None)
        held = paid_year(month) if month else row.year
        return held == year and getattr(row, "refusal", None) is None

    while found := [i for i, r in enumerate(inputs[block]) if answered(r)]:
        _, inputs = _refuse(inputs, block, found[0])
    return inputs


def _amounts(row):
    return {name: getattr(row, name) for name in (*PAID, *CONTRIBUTIONS, *TAX)}


def test_totals_equal_a_plain_loop_in_any_order():
    rng = np.random.default_rng(20301231)
    hidden, compared = set(), 0
    for number in range(25):
        inputs = _draw(rng)
        # In every fifth table one block has refusals only in one year.
        if number % 5 == 0:
            block = list(BLOCKS)[number // 5 % 3]
            inputs = _refuse_year(inputs, block, YEARS[number % 2])
        table = _build(**inputs)
        assert table == _build(**_shuffled(rng, inputs))
        assert [row.year for row in table] == list(YEARS)
        for row in table:
            missing = _has_to_be_missing(inputs, row.year)
            assert missing == {
                name
                for name in (*PAID, *CONTRIBUTIONS, *EARNINGS, *TAX)
                if getattr(row, name) is None
            }
            hidden.add(frozenset(missing))
            plain = _plain(inputs, row.year)
            for name, amount in _amounts(row).items():
                if name not in missing:
                    assert amount == plain[name]
                    compared += 1
            if row.paid_oasi is not None:
                assert row.paid_oasi == row.paid_retirement + row.paid_survivor
            if row.contributions_di is not None:
                assert row.contributions_oasi + row.contributions_di == sum(
                    getattr(row, name) for name in CONTRIBUTIONS[:3]
                )
    assert compared > 500
    # Each block was missing once, and contributions beside known earnings.
    assert set().union(*hidden) == {*PAID, *CONTRIBUTIONS, *EARNINGS, *TAX}
    assert frozenset(CONTRIBUTIONS) in hidden


BLOCKS = {
    "family_months": (PAID, "payment_coverage"),
    "people": ((*CONTRIBUTIONS, *EARNINGS), "payroll_coverage"),
    "unit_taxes": (TAX, "tax_coverage"),
}


def _refuse(inputs, block, i):
    """Turn one answered row into a refusal and return what it held."""
    rows = list(inputs[block])
    row = rows.pop(i)
    changed = {**inputs, block: rows}
    if block == "family_months":
        rows.append(replace(row, payments=(), refusal="new"))
    elif block == "unit_taxes":
        rows.append(
            UnitTax(row.unit_id, row.year, row.weight, None, None, None, "new")
        )
    else:
        changed["refused_people"] = [
            *inputs["refused_people"],
            RefusedPersonYear(row.person_id, row.year, row.weight, "new"),
        ]
    return row, changed


@pytest.mark.parametrize("block", BLOCKS)
def test_refusing_a_row_takes_out_exactly_its_amount(block):
    rng = np.random.default_rng([20301231, len(block)])
    compared = 0
    for _ in range(25):
        inputs = _draw(rng)
        answered = [
            i
            for i, row in enumerate(inputs[block])
            if getattr(row, "refusal", None) is None
        ]
        row, changed = _refuse(inputs, block, int(rng.choice(answered)))
        year = (
            paid_year(row.benefit_month)
            if block == "family_months"
            else row.year
        )
        alone = _plain(
            {
                "family_months": [],
                "people": [],
                "unit_taxes": [],
                block: [row],
            },
            year,
        )
        names, coverage = BLOCKS[block]
        for before, after in zip(
            _build(**inputs), _build(**changed), strict=True
        ):
            for name in (*PAID, *CONTRIBUTIONS, *EARNINGS, *TAX):
                old, new = getattr(before, name), getattr(after, name)
                if before.year != year or name not in names:
                    assert old == new
                elif name not in EARNINGS and None not in (old, new):
                    assert old - new == alone[name]
                    compared += 1
            if before.year == year:
                old, new = (getattr(r, coverage) for r in (before, after))
                assert (old.rows, old.weight) == (new.rows, new.weight)
                assert new.refused_weight - old.refused_weight == row.weight
    assert compared > 40


def test_shares_by_year():
    assert disability_share(2015) == disability_share(2019) == F(18, 1000)
    assert disability_share(2016) == disability_share(2018) == F(237, 10000)
