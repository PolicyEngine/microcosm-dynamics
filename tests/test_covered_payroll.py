"""Test covered-payroll arithmetic on INVENTED people and amounts only."""

from dataclasses import fields, replace
from fractions import Fraction
from itertools import product
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pandas as pd
import pytest
from hypothesis import Phase, example, given, settings
from hypothesis import strategies as st

from populace_dynamics.covered_payroll import (
    PROBABILITY_DENOMINATOR,
    STATUSES,
    ChurchEmployeeLossError,
    EarningsComponent,
    JointOutcome,
    NegativeCoveredWageError,
    NoWeightError,
    PayrollAmounts,
    PayrollInputError,
    PayrollParameters,
    PersonYear,
    StatusProbabilities,
    build_annual_payroll,
    compute_person_year,
    independent_joint_outcomes,
    report_payroll,
)
from populace_dynamics.estimates.ledgers import (
    RevenueAnnualRow,
    build_revenue_ledger,
)

D = PROBABILITY_DENOMINATOR
PHASES = (
    Phase.explicit,
    Phase.reuse,
    Phase.generate,
    Phase.target,
    Phase.shrink,
)
PROPERTY = settings(max_examples=80, deadline=None, phases=PHASES)
MONEY = tuple(field.name for field in fields(PayrollAmounts))
CENTS = st.integers(min_value=0, max_value=10**9)
SIGNED_CENTS = st.integers(min_value=-(10**9), max_value=10**9)


def invented_parameters(**changes):
    """Supply INVENTED rates, cap and thresholds without external inputs."""
    return replace(
        PayrollParameters(
            100_000,
            Fraction(1, 20),
            Fraction(3, 50),
            Fraction(11, 100),
            Fraction(1, 5),
            300,
            100,
        ),
        **changes,
    )


def statutory_parameters():
    """Supply statutory rates and thresholds, with an INVENTED maximum."""
    # 26 U.S.C. 3101(a), 3111(a): 6.2% each; 1401(a): 12.4%.
    # 1401(b)(1): basic HI 2.9%; 1402(a)(12) takes half of 15.3%.
    # 1402(b)(2), (j)(2)(B): $400 and $100; maximum is INVENTED.
    return PayrollParameters(
        200_000,
        Fraction(62, 1000),
        Fraction(62, 1000),
        Fraction(124, 1000),
        Fraction(153, 1000),
        40_000,
        10_000,
    )


def component(amount, status, unit="ordinary"):
    """Create one INVENTED deterministic component."""
    return EarningsComponent(
        amount,
        StatusProbabilities(
            *(D if item == status else 0 for item in STATUSES)
        ),
        unit,
    )


def person(components, *, outcomes=None, person_id="INVENTED", year=2020):
    """Create one INVENTED person-year with an explicit joint law."""
    return PersonYear(
        person_id,
        year,
        Fraction(3, 2),
        tuple(components),
        (
            independent_joint_outcomes(tuple(components))
            if outcomes is None
            else tuple(outcomes)
        ),
        False,
    )


def calculate(components, parameters=None):
    return compute_person_year(
        person(components),
        invented_parameters() if parameters is None else parameters,
    )


@pytest.mark.parametrize(
    "wage,se,unit,expected_wage,expected_base,expected_se",
    [
        # 3121(a)(1): min(100000, 200000) = 100000 cents.
        (100_000, 0, "ordinary", 100_000, 0, 0),
        # 3121(a)(1): min(300000, 200000) = 200000 cents.
        (300_000, 0, "ordinary", 200_000, 0, 0),
        # 1402(a)(12), (b): 100000 * 1847/2000 = 92350 >= 40000.
        (0, 100_000, "ordinary", 0, 92_350, 92_350),
        # 1402(b)(2): 43313 * 1847/2000 = 39999.5555 < 40000.
        (0, 43_313, "ordinary", 0, 0, 0),
        # 1402(b)(2): 43314 * 1847/2000 = 40000.479, first eligible cent.
        # Exact equality cannot arise from integer cents at this factor.
        (
            0,
            43_314,
            "ordinary",
            0,
            Fraction(40_000_479, 1000),
            Fraction(40_000_479, 1000),
        ),
        # 1402(b)(1): wages exhaust cap; min(92350, 0) = 0.
        (300_000, 100_000, "ordinary", 200_000, 92_350, 0),
        # 1402(b)(1): base = 184700; remaining cap = 100000.
        (100_000, 200_000, "ordinary", 100_000, 184_700, 100_000),
        # 1402(j)(2)–(3): 20000 * 1847/2000 = 18470 >= 10000.
        (0, 20_000, "church_employee", 0, 18_470, 18_470),
        # 1402(j)(2)–(3): 10828 * 1847/2000 = 9999.658 < 10000.
        (0, 10_828, "church_employee", 0, 0, 0),
        # 1402(j)(2)–(3): 10829 * 1847/2000 = 10000.5815 >= 10000.
        (
            0,
            10_829,
            "church_employee",
            0,
            Fraction(20_001_163, 2000),
            Fraction(20_001_163, 2000),
        ),
    ],
)
def test_statutory_conformance(
    wage, se, unit, expected_wage, expected_base, expected_se
):
    """Apply cited statutory subsections to INVENTED amounts in cents."""
    result = calculate(
        [
            component(wage, "covered_wage"),
            component(se, "covered_self_employment", unit),
        ],
        statutory_parameters(),
    )
    assert result.oasdi_taxable_wages_person == expected_wage
    assert result.covered_seca_base_uncapped == expected_base
    assert result.oasdi_taxable_se_person == expected_se
    # 3101(a), 3111(a), 1401(a): multiply the bases by 62/1000,
    # 62/1000 and 124/1000, respectively; no cent rounding applies.
    assert result.employee_contributions == expected_wage * Fraction(62, 1000)
    assert result.employer_contributions == expected_wage * Fraction(62, 1000)
    assert result.self_employment_contributions == expected_se * Fraction(
        124, 1000
    )


def test_statutory_se_units_and_loss_channels():
    """Apply 26 U.S.C. 1402(a), (b)(2), (j)(1)–(3) to INVENTED units."""
    parameters = statutory_parameters()
    result = calculate(
        [
            component(-100_000, "covered_self_employment"),
            component(100_000, "covered_self_employment", "church_employee"),
        ],
        parameters,
    )
    # Ordinary loss cannot reduce church gross income: 100000 * .9235 = 92350.
    # Overall signed net is zero, but church base is 92350; tax = 11451.4 cents.
    assert result.covered_se_gains_pre_loss == 100_000
    assert result.covered_se_loss_magnitude == 100_000
    assert result.covered_se_net_earnings_pre_seca == 0
    assert result.oasdi_taxable_se_person == 92_350
    assert result.self_employment_contributions == Fraction(57_257, 5)
    separate = calculate(
        [
            component(20_000, "covered_self_employment"),
            component(20_000, "covered_self_employment", "church_employee"),
        ],
        parameters,
    )
    # Each net is 18470. Ordinary fails 40000; church meets 10000.
    assert separate.covered_seca_base_uncapped == 18_470
    netted = calculate(
        [
            component(100_000, "covered_self_employment"),
            component(-40_000, "covered_self_employment"),
        ],
        parameters,
    )
    # 1402(a), (a)(12): (100000 - 40000) * 1847/2000 = 55410.
    assert netted.covered_seca_base_uncapped == 55_410


def test_threshold_equality_with_invented_factor():
    """Exercise 1402(b)(2)'s strict inequality using an INVENTED zero deduction."""
    parameters = replace(
        statutory_parameters(), net_earnings_tax_rate=Fraction(0)
    )
    # INVENTED factor one makes exact 40000 net attainable in integer cents.
    assert (
        calculate(
            [component(39_999, "covered_self_employment")], parameters
        ).covered_seca_base_uncapped
        == 0
    )
    assert (
        calculate(
            [component(40_000, "covered_self_employment")], parameters
        ).covered_seca_base_uncapped
        == 40_000
    )
    assert (
        calculate(
            [component(10_000, "covered_self_employment", "church_employee")],
            parameters,
        ).covered_seca_base_uncapped
        == 10_000
    )


@st.composite
def invented_components(draw):
    """Draw bounded INVENTED amounts, units and exact marginal vectors."""
    count = draw(st.integers(min_value=0, max_value=3))
    result = []
    for _ in range(count):
        amount = draw(SIGNED_CENTS)
        unit = draw(st.sampled_from(("ordinary", "church_employee")))
        cuts = sorted(
            draw(
                st.lists(
                    st.integers(min_value=0, max_value=D),
                    min_size=3,
                    max_size=3,
                )
            )
        )
        numerators = [
            cuts[0],
            cuts[1] - cuts[0],
            cuts[2] - cuts[1],
            D - cuts[2],
        ]
        if amount < 0:
            numerators[2] += numerators[0]
            numerators[0] = 0
            if unit == "church_employee":
                numerators[2] += numerators[1]
                numerators[1] = 0
        result.append(
            EarningsComponent(amount, StatusProbabilities(*numerators), unit)
        )
    return tuple(result)


def assert_conservation(row):
    assert (
        row.covered_employee_wages_uncapped
        + row.covered_se_net_earnings_pre_seca
        + row.noncovered_earnings
        + row.unresolved_earnings
    ) == row.total_earnings


@PROPERTY
@given(invented_components(), CENTS)
def test_bounds_conservation_and_contribution_legs(components, cap):
    parameters = invented_parameters(taxable_maximum_cents=cap)
    source = person(components)
    rows = [compute_person_year(source, parameters)]
    for outcome in source.outcomes:
        deterministic = tuple(
            component(item.amount_cents, status, item.se_unit)
            for item, status in zip(components, outcome.statuses, strict=True)
        )
        rows.append(calculate(deterministic, parameters))
    for row in rows:
        assert 0 <= row.oasdi_person_taxable_payroll <= cap
        assert (
            row.oasdi_person_taxable_payroll
            <= row.covered_employee_wages_uncapped
            + row.covered_se_gains_pre_loss
        )
        assert (
            row.oasdi_person_taxable_payroll
            == row.oasdi_taxable_wages_person + row.oasdi_taxable_se_person
        )
        assert (
            row.employee_contributions + row.employer_contributions
            == row.combined_contributions
        )
        assert (
            row.total_contributions
            == row.combined_contributions + row.self_employment_contributions
        )
        assert_conservation(row)


@PROPERTY
@given(SIGNED_CENTS, SIGNED_CENTS)
def test_noncovered_and_unresolved_never_taxed(noncovered, unresolved):
    row = calculate(
        [
            component(noncovered, "noncovered"),
            component(unresolved, "unresolved"),
        ]
    )
    assert row.oasdi_person_taxable_payroll == row.total_contributions == 0
    assert row.noncovered_earnings == noncovered
    assert row.unresolved_earnings == unresolved
    assert row.noncovered_se_loss_magnitude == max(0, -noncovered)
    assert row.unresolved_se_loss_magnitude == max(0, -unresolved)
    assert_conservation(row)


@PROPERTY
@given(CENTS, CENTS, CENTS, CENTS)
def test_wage_first_and_no_loss_offset(wages, se, increase, loss):
    original = calculate(
        [
            component(wages, "covered_wage"),
            component(se, "covered_self_employment"),
        ]
    )
    raised = calculate(
        [
            component(wages + increase, "covered_wage"),
            component(se, "covered_self_employment"),
        ]
    )
    with_loss = calculate(
        [
            component(wages, "covered_wage"),
            component(se, "covered_self_employment"),
            component(-loss, "covered_self_employment"),
        ]
    )
    assert raised.oasdi_taxable_se_person <= original.oasdi_taxable_se_person
    assert (
        raised.oasdi_person_taxable_payroll
        <= invented_parameters().taxable_maximum_cents
    )
    assert (
        with_loss.oasdi_taxable_wages_person
        == original.oasdi_taxable_wages_person
    )


@PROPERTY
@given(
    SIGNED_CENTS,
    st.integers(min_value=0, max_value=D),
    st.integers(min_value=0, max_value=100),
    st.sampled_from(
        (
            ("ordinary", "covered_wage"),
            ("ordinary", "covered_self_employment"),
            ("church_employee", "covered_self_employment"),
        )
    ),
    st.sampled_from(("noncovered", "unresolved")),
)
def test_splitting_aggregate_in_one_state_group(
    amount, numerator, split_percent, unit_and_status, outside_status
):
    unit, covered_status = unit_and_status
    if amount < 0:
        unit, covered_status = "ordinary", "covered_self_employment"
    probabilities = StatusProbabilities(
        *(
            (
                numerator
                if status == covered_status
                else D - numerator if status == outside_status else 0
            )
            for status in STATUSES
        )
    )
    first = abs(amount) * split_percent // 100 * (-1 if amount < 0 else 1)
    original = EarningsComponent(amount, probabilities, unit)
    parts = (
        EarningsComponent(first, probabilities, unit),
        EarningsComponent(amount - first, probabilities, unit),
    )
    joint = (
        JointOutcome((covered_status,) * 2, Fraction(numerator, D)),
        JointOutcome((outside_status,) * 2, Fraction(D - numerator, D)),
    )
    before = compute_person_year(person([original]), invented_parameters())
    after = compute_person_year(
        person(parts, outcomes=joint), invented_parameters()
    )
    assert before == after


def test_threshold_uses_aggregate_example():
    # INVENTED: each 200-cent component fails the 300-cent floor on its own;
    # (200 + 200) * 9/10 = 360 meets it when the unit aggregates first.
    row = calculate(
        [
            component(200, "covered_self_employment"),
            component(200, "covered_self_employment"),
        ]
    )
    assert row.covered_seca_base_uncapped == 360


def test_statutory_church_threshold_uses_aggregate():
    # INVENTED amounts, 26 U.S.C. 1402(j)(2)–(3), (a)(12):
    # each 6000 * 1847/2000 = 5541 fails the 10000-cent floor;
    # the aggregate (6000 + 6000) * 1847/2000 = 11082 meets it.
    row = calculate(
        [
            component(6_000, "covered_self_employment", "church_employee"),
            component(6_000, "covered_self_employment", "church_employee"),
        ],
        statutory_parameters(),
    )
    assert row.covered_seca_base_uncapped == 11_082


def test_reducing_loss_coverage_releases_taxable_gain():
    # INVENTED: the covered loss puts the ordinary unit below its floor.
    parameters = invented_parameters(
        net_earnings_tax_rate=0, se_threshold_cents=40_000
    )
    gain = component(40_000, "covered_self_employment")
    taxable = []
    for covered in (D, D // 2, 0):
        loss = EarningsComponent(
            -1, StatusProbabilities(0, covered, D - covered, 0), "ordinary"
        )
        taxable.append(
            calculate([gain, loss], parameters).oasdi_person_taxable_payroll
        )
    assert taxable == [0, 20_000, 40_000]


@PROPERTY
@given(
    CENTS,
    CENTS,
    st.integers(min_value=0, max_value=D),
    st.integers(min_value=0, max_value=D),
    st.sampled_from(("covered_wage", "covered_self_employment")),
)
@example(17, 200_000, 0, D, "covered_wage")
def test_noncoverage_probability_monotonicity(
    amount, other, first, second, covered_status
):
    lower, higher = sorted((first, second))
    results = []
    for noncoverage in (lower, higher):
        probs = StatusProbabilities(
            D - noncoverage if covered_status == "covered_wage" else 0,
            (
                D - noncoverage
                if covered_status == "covered_self_employment"
                else 0
            ),
            noncoverage,
            0,
        )
        results.append(
            calculate(
                [
                    EarningsComponent(amount, probs, "ordinary"),
                    component(other, "covered_self_employment"),
                ]
            )
        )
    assert (
        results[1].oasdi_person_taxable_payroll
        <= results[0].oasdi_person_taxable_payroll
    )
    if covered_status == "covered_wage":
        assert (
            results[1].oasdi_taxable_wages_person
            <= results[0].oasdi_taxable_wages_person
        )


@PROPERTY
@given(
    CENTS,
    st.integers(min_value=0, max_value=D),
    st.integers(min_value=0, max_value=D),
)
def test_isolated_se_noncoverage_monotonicity(amount, first, second):
    # With no other earnings the SE channel belongs to this component alone.
    taxable = []
    for noncoverage in sorted((first, second)):
        probs = StatusProbabilities(0, D - noncoverage, noncoverage, 0)
        row = calculate([EarningsComponent(amount, probs, "ordinary")])
        taxable.append(row.oasdi_taxable_se_person)
    assert taxable[1] <= taxable[0]


@PROPERTY
@given(invented_components(), CENTS, CENTS)
def test_cap_monotonicity(components, first, second):
    lower, higher = sorted((first, second))
    before = calculate(
        components, invented_parameters(taxable_maximum_cents=lower)
    )
    after = calculate(
        components, invented_parameters(taxable_maximum_cents=higher)
    )
    assert (
        before.oasdi_person_taxable_payroll
        <= after.oasdi_person_taxable_payroll
    )


def brute_force(components, outcomes, parameters):
    """Independently tabulate each INVENTED joint state's exact amounts and earner indicator."""
    expected = dict.fromkeys(MONEY, Fraction())
    expected["covered_earner_probability"] = Fraction()
    for statuses, probability in outcomes:
        amounts = {name: Fraction() for name in MONEY}
        wage = sum(
            c.amount_cents
            for c, s in zip(components, statuses, strict=True)
            if s == "covered_wage"
        )
        se = [
            c
            for c, s in zip(components, statuses, strict=True)
            if s == "covered_self_employment"
        ]
        gains = sum(max(0, c.amount_cents) for c in se)
        losses = sum(max(0, -c.amount_cents) for c in se)
        base = Fraction()
        for unit, threshold in (
            ("ordinary", parameters.se_threshold_cents),
            ("church_employee", parameters.church_threshold_cents),
        ):
            net = sum(c.amount_cents for c in se if c.se_unit == unit)
            adjusted = (
                Fraction(net) * (2 - parameters.net_earnings_tax_rate) / 2
            )
            if adjusted >= threshold:
                base += max(0, adjusted)
        tw = min(wage, parameters.taxable_maximum_cents)
        ts = min(base, max(0, parameters.taxable_maximum_cents - tw))
        amounts.update(
            total_earnings=sum(c.amount_cents for c in components),
            covered_employee_wages_uncapped=wage,
            covered_se_gains_pre_loss=gains,
            covered_se_loss_magnitude=losses,
            covered_se_net_earnings_pre_seca=gains - losses,
            covered_seca_base_uncapped=base,
            oasdi_taxable_wages_person=tw,
            oasdi_taxable_se_person=ts,
            oasdi_person_taxable_payroll=tw + ts,
            employee_contributions=tw * parameters.employee_rate,
            employer_contributions=tw * parameters.employer_rate,
            combined_contributions=tw
            * (parameters.employee_rate + parameters.employer_rate),
            self_employment_contributions=ts * parameters.self_employment_rate,
            total_contributions=tw
            * (parameters.employee_rate + parameters.employer_rate)
            + ts * parameters.self_employment_rate,
        )
        for status in ("noncovered", "unresolved"):
            selected = [
                c.amount_cents
                for c, s in zip(components, statuses, strict=True)
                if s == status
            ]
            amounts[f"{status}_earnings"] = sum(selected)
            amounts[f"{status}_se_loss_magnitude"] = sum(
                max(0, -amount) for amount in selected
            )
        for name in MONEY:
            expected[name] += probability * amounts[name]
        if wage > 0 or base > 0:
            expected["covered_earner_probability"] += probability
    return expected


def assert_joint_expectations(source, outcomes, parameters):
    expected = brute_force(source.components, outcomes, parameters)
    row = compute_person_year(source, parameters)
    assert {name: getattr(row, name) for name in expected} == expected

    annual = build_annual_payroll([source], {source.year: parameters})[0]
    for name in MONEY:
        assert getattr(annual, name) == source.weight * expected[name]
    assert annual.weighted_taxable_payroll == (
        source.weight * expected["oasdi_person_taxable_payroll"]
    )
    earner = expected["covered_earner_probability"]
    assert annual.unweighted_covered_earner_count == earner
    assert annual.weighted_covered_earner_count == source.weight * earner
    assert annual.unweighted_person_year_count == 1
    assert annual.weighted_person_year_count == source.weight
    assert annual.odd_year_carry_affected == source.odd_year_carry_affected


@PROPERTY
@given(invented_components())
def test_independent_joint_enumeration(components):
    choices = [
        [(status, c.probabilities.probability(status)) for status in STATUSES]
        for c in components
    ]
    outcomes = []
    for choice in product(*choices):
        probability = Fraction(1)
        for _, marginal in choice:
            probability *= marginal
        if probability:
            outcomes.append(
                (tuple(status for status, _ in choice), probability)
            )
    parameters = invented_parameters()
    assert (
        sum(out.probability for out in independent_joint_outcomes(components))
        == 1
    )
    assert_joint_expectations(person(components), outcomes, parameters)


@PROPERTY
@given(CENTS, CENTS, st.integers(min_value=0, max_value=D))
def test_correlated_joint_enumeration(wage, se, numerator):
    probabilities = StatusProbabilities(numerator, 0, D - numerator, 0)
    se_probabilities = StatusProbabilities(0, numerator, D - numerator, 0)
    components = (
        EarningsComponent(wage, probabilities, "ordinary"),
        EarningsComponent(se, se_probabilities, "ordinary"),
    )
    outcomes = (
        JointOutcome(
            ("covered_wage", "covered_self_employment"), Fraction(numerator, D)
        ),
        JointOutcome(("noncovered", "noncovered"), Fraction(D - numerator, D)),
    )
    parameters = invented_parameters()
    source = person(components, outcomes=outcomes)
    assert_joint_expectations(
        source,
        [(out.statuses, out.probability) for out in outcomes],
        parameters,
    )


def test_joint_nonlinearity_and_dependence():
    # INVENTED: either both 80000-cent wages are covered or neither is.
    # E[min(W,100000)] = 50000, whereas min(E[W],100000) = 80000.
    probabilities = StatusProbabilities(D // 2, 0, D // 2, 0)
    components = (EarningsComponent(80_000, probabilities, "ordinary"),) * 2
    correlated = (
        JointOutcome(("covered_wage",) * 2, Fraction(1, 2)),
        JointOutcome(("noncovered",) * 2, Fraction(1, 2)),
    )
    row = compute_person_year(
        person(components, outcomes=correlated), invented_parameters()
    )
    assert row.oasdi_person_taxable_payroll == 50_000
    assert min(row.covered_employee_wages_uncapped, 100_000) == 80_000
    assert calculate(components).oasdi_person_taxable_payroll == 65_000
    assert row.covered_earner_probability == Fraction(1, 2)


@PROPERTY
@given(invented_components())
def test_determinism_component_outcome_and_row_order(components):
    source = person(components)
    reordered = replace(
        source,
        components=source.components[::-1],
        outcomes=tuple(
            JointOutcome(out.statuses[::-1], out.probability)
            for out in source.outcomes[::-1]
        ),
    )
    parameters = invented_parameters()
    assert compute_person_year(source, parameters) == compute_person_year(
        source, parameters
    )
    assert compute_person_year(source, parameters) == compute_person_year(
        reordered, parameters
    )
    people = [
        source,
        replace(reordered, person_id="INVENTED second"),
        replace(source, year=2021),
    ]
    by_year = {2020: parameters, 2021: parameters}
    assert build_annual_payroll(people, by_year) == build_annual_payroll(
        people[::-1], by_year
    )
    for annual in build_annual_payroll(people, by_year):
        assert_conservation(annual)


def test_annual_cap_by_year():
    # INVENTED: the same two-cent wage faces different maxima.
    first = replace(person([component(2, "covered_wage")]), weight=Fraction(1))
    annual = build_annual_payroll(
        [first, replace(first, year=2021)],
        {
            2020: invented_parameters(taxable_maximum_cents=1),
            2021: invented_parameters(taxable_maximum_cents=2),
        },
    )
    assert [row.weighted_taxable_payroll for row in annual] == [1, 2]


def test_annual_missing_parameters_empty_mapping():
    source = person([component(2, "covered_wage")], year=2030)
    with pytest.raises(PayrollInputError, match=r"\b2030\b"):
        build_annual_payroll([source], {})


def test_annual_missing_parameters_before_computation(monkeypatch):
    first = person([component(2, "covered_wage")], year=2030)
    people = [first, replace(first, year=2031)]
    compute = Mock(wraps=compute_person_year)
    monkeypatch.setattr(
        "populace_dynamics.covered_payroll.compute_person_year", compute
    )
    with pytest.raises(PayrollInputError) as exc:
        build_annual_payroll(people, {2030: invented_parameters()})
    assert str(exc.value) == "missing parameters for years [2031]"
    compute.assert_not_called()


def test_annual_missing_parameters_lists_each_year_once_in_order():
    wages = [component(2, "covered_wage")]
    people = [
        person(wages, person_id="INVENTED first", year=2032),
        person(wages, person_id="INVENTED second", year=2031),
        person(wages, person_id="INVENTED third", year=2032),
    ]
    with pytest.raises(PayrollInputError) as exc:
        build_annual_payroll(people, {})
    assert str(exc.value) == "missing parameters for years [2031, 2032]"


def test_annual_duplicate_person_year_before_missing_parameters():
    # Put the INVENTED year with no parameters first.
    duplicate = person([component(2, "covered_wage")], year=2030)
    people = [replace(duplicate, year=2031), duplicate, duplicate]
    with pytest.raises(PayrollInputError) as exc:
        build_annual_payroll(people, {2030: invented_parameters()})
    assert str(exc.value) == "duplicate person-year"


def test_annual_self_employment_only():
    # INVENTED: 1/2 * 40000 * 1/10 * 3/2 = 3000 contribution cents.
    source = person(
        [
            EarningsComponent(
                40_000, StatusProbabilities(0, D // 2, D // 2, 0), "ordinary"
            )
        ]
    )
    parameters = invented_parameters(
        taxable_maximum_cents=50_001,
        self_employment_rate=Fraction(1, 10),
        net_earnings_tax_rate=0,
        se_threshold_cents=40_000,
    )
    row = compute_person_year(source, parameters)
    annual = build_annual_payroll([source], {source.year: parameters})[0]
    assert row.covered_earner_probability == Fraction(1, 2)
    assert annual.unweighted_covered_earner_count == Fraction(1, 2)
    assert annual.weighted_covered_earner_count == Fraction(3, 4)
    assert annual.self_employment_contributions == 3_000
    assert annual.total_contributions == 3_000


def test_annual_weights_expected_counts_and_reporting():
    # INVENTED: probability 1/2 of 10000-cent wages at weight 3/2.
    uncertain = EarningsComponent(
        10_000, StatusProbabilities(D // 2, 0, D // 2, 0), "ordinary"
    )
    source = person([uncertain])
    row = compute_person_year(source, invented_parameters())
    annual = build_annual_payroll([source], {2020: invented_parameters()})[0]
    assert annual.weighted_taxable_payroll == 7_500
    assert annual.unweighted_person_year_count == 1
    assert annual.weighted_person_year_count == Fraction(3, 2)
    assert annual.unweighted_covered_earner_count == Fraction(1, 2)
    assert annual.weighted_covered_earner_count == Fraction(3, 4)
    assert report_payroll(annual)["weighted_taxable_payroll"] == 75.0
    assert report_payroll(row)["oasdi_person_taxable_payroll"] == 50.0
    assert all(type(getattr(row, name)) is Fraction for name in MONEY)
    assert build_annual_payroll([], {}) == ()


def test_zero_components_and_zero_cap():
    assert all(getattr(calculate([]), name) == 0 for name in MONEY)
    row = calculate(
        [component(10_000, "covered_wage")],
        invented_parameters(taxable_maximum_cents=0),
    )
    assert row.oasdi_person_taxable_payroll == row.total_contributions == 0
    assert row.covered_earner_probability == 1


def test_reporting_rounds_binary64_ties_to_even():
    # INVENTED exact dollar values halfway between neighboring binary64s.
    row = calculate([])
    even_lower = replace(row, total_earnings=100 * (1 + Fraction(1, 2**53)))
    even_upper = replace(row, total_earnings=100 * (1 + Fraction(3, 2**53)))
    assert report_payroll(even_lower)["total_earnings"] == 1.0
    assert report_payroll(even_upper)["total_earnings"] == 1.0000000000000004


@pytest.mark.parametrize(
    "dtype,numerator,denominator,wage",
    [("int8", 2, 3, 64), ("int64", 2**20, 2**20 + 1, 2**43)],
)
def test_fixed_width_employee_rate(dtype, numerator, denominator, wage):
    # INVENTED: both products are one past the signed maximum.
    scalar = pd.Series([numerator], dtype=dtype).iloc[0]
    parameters = PayrollParameters(
        wage, Fraction(scalar, denominator), 0, 0, 0, 0, 0
    )
    row = calculate([component(wage, "covered_wage")], parameters)
    assert row.employee_contributions == Fraction(
        wage * numerator, denominator
    )


@pytest.mark.parametrize(
    "rate,status,channel",
    [
        ("employer_rate", "covered_wage", "employer_contributions"),
        (
            "self_employment_rate",
            "covered_self_employment",
            "self_employment_contributions",
        ),
        (
            "net_earnings_tax_rate",
            "covered_self_employment",
            "covered_seca_base_uncapped",
        ),
    ],
)
def test_fixed_width_other_rates(rate, status, channel):
    # INVENTED: both the direct rate and 1 - (2/3)/2 give 2/3.
    scalar = pd.Series([2], dtype="int8").iloc[0]
    parameters = replace(
        PayrollParameters(64, 0, 0, 0, 0, 0, 0), **{rate: Fraction(scalar, 3)}
    )
    row = calculate([component(64, status)], parameters)
    assert getattr(row, channel) == Fraction(128, 3)


def test_fixed_width_denominator():
    # INVENTED: adding the legs requires a denominator of 7 * 29.
    seven = pd.Series([7], dtype="int8").iloc[0]
    parameters = invented_parameters(
        employee_rate=Fraction(1, seven), employer_rate=Fraction(1, 29)
    )
    row = calculate([component(1, "covered_wage")], parameters)
    assert row.combined_contributions == Fraction(36, 203)


def test_fixed_width_weight():
    two = pd.Series([2], dtype="int8").iloc[0]
    source = replace(
        person([component(64, "covered_wage")]), weight=Fraction(two, 3)
    )
    annual = build_annual_payroll([source], {2020: invented_parameters()})[0]
    assert annual.weighted_taxable_payroll == Fraction(128, 3)


def test_fixed_width_joint_probability():
    three = pd.Series([3], dtype="int8").iloc[0]
    wage = EarningsComponent(
        65, StatusProbabilities(3 * D // 4, 0, D // 4, 0), "ordinary"
    )
    outcomes = (
        JointOutcome(("covered_wage",), Fraction(three, 4)),
        JointOutcome(("noncovered",), Fraction(1, 4)),
    )
    source = person([wage], outcomes=outcomes)
    row = compute_person_year(source, invented_parameters())
    assert row.oasdi_taxable_wages_person == Fraction(195, 4)


def test_refuse_array_joint_status():
    # A caller could change this status to covered_wage after validating a loss.
    status = np.array("noncovered", dtype="U12")
    with pytest.raises(PayrollInputError):
        JointOutcome((status,), 1)


def test_refuse_array_se_unit():
    with pytest.raises(PayrollInputError):
        component(1, "covered_self_employment", np.array("ordinary"))


def test_refuse_array_probability_status():
    probabilities = StatusProbabilities(0, 0, D, 0)
    with pytest.raises(PayrollInputError):
        probabilities.probability(np.array("noncovered"))


def test_refuse_substitute_person_id():
    # A mock claims to be a string through its __class__ attribute.
    with pytest.raises(PayrollInputError):
        person([], person_id=Mock(spec=str))


def test_numpy_strings_become_plain_strings():
    status = np.str_("covered_self_employment")
    item = component(731, "covered_self_employment", np.str_("ordinary"))
    source = person(
        [item],
        outcomes=[JointOutcome((status,), 1)],
        person_id=np.str_("INVENTED"),
    )
    assert type(source.outcomes[0].statuses[0]) is str
    assert type(item.se_unit) is str
    assert type(source.person_id) is str
    assert item.probabilities.probability(status) == 1
    assert compute_person_year(source, invented_parameters()) == calculate(
        [component(731, "covered_self_employment")]
    )


def test_refuse_substitute_probabilities():
    vector = StatusProbabilities(D, 0, 0, 0)
    substitute = SimpleNamespace(
        **vars(vector), probability=vector.probability
    )
    with pytest.raises(PayrollInputError):
        EarningsComponent(64, substitute, "ordinary")


@pytest.mark.parametrize("probabilities", [(1.0,), (2, -1)])
def test_refuse_substitute_outcomes(probabilities):
    outcomes = tuple(
        SimpleNamespace(statuses=("covered_wage",), probability=p)
        for p in probabilities
    )
    with pytest.raises(PayrollInputError):
        person([component(64, "covered_wage")], outcomes=outcomes)


def test_refuse_substitute_component():
    loss = SimpleNamespace(
        amount_cents=-1,
        se_unit="ordinary",
        probabilities=StatusProbabilities(D, 0, 0, 0),
    )
    with pytest.raises(PayrollInputError):
        person([loss], outcomes=[JointOutcome(("covered_wage",), 1)])


def test_refuse_substitute_independent_component():
    substitute = SimpleNamespace(**vars(component(64, "covered_wage")))
    with pytest.raises(PayrollInputError):
        independent_joint_outcomes((substitute,))


def test_refuse_substitute_person():
    source = SimpleNamespace(**vars(person([component(64, "covered_wage")])))
    loss = SimpleNamespace(**vars(source.components[0]))
    loss.amount_cents = -1
    source.components = (loss,)
    with pytest.raises(PayrollInputError):
        compute_person_year(source, invented_parameters())


def test_refuse_substitute_annual_person():
    with pytest.raises(PayrollInputError):
        build_annual_payroll(
            [SimpleNamespace()], {2020: invented_parameters()}
        )


def test_refuse_substitute_parameters():
    parameters = SimpleNamespace(**vars(invented_parameters()))
    parameters.employee_rate = 0.5
    with pytest.raises(PayrollInputError):
        compute_person_year(
            person([component(64, "covered_wage")]), parameters
        )


@pytest.mark.parametrize("bad", [-1, 2**63, 1.0, True])
def test_refuse_invalid_cap(bad):
    with pytest.raises(PayrollInputError):
        invented_parameters(taxable_maximum_cents=bad)


def test_refuse_invalid_probabilities_and_units():
    with pytest.raises(PayrollInputError):
        StatusProbabilities(D - 1, 0, 0, 0)
    with pytest.raises(PayrollInputError):
        StatusProbabilities(-1, 0, D + 1, 0)
    with pytest.raises(PayrollInputError):
        StatusProbabilities(1.0, 0, D - 1, 0)
    with pytest.raises(NegativeCoveredWageError):
        component(-1, "covered_wage")
    with pytest.raises(ChurchEmployeeLossError):
        component(-1, "covered_self_employment", "church_employee")
    with pytest.raises(PayrollInputError):
        component(1, "covered_wage", "individual_business")
    with pytest.raises(PayrollInputError):
        component(1.0, "covered_wage")
    with pytest.raises(PayrollInputError):
        invented_parameters(employee_rate=0.05)
    with pytest.raises(PayrollInputError):
        invented_parameters(net_earnings_tax_rate=Fraction(3, 2))
    with pytest.raises(PayrollInputError):
        JointOutcome(("unknown",), Fraction(1))
    with pytest.raises(PayrollInputError):
        JointOutcome(("covered_wage",), 1.0)
    with pytest.raises(PayrollInputError):
        JointOutcome(("covered_wage",), Fraction(-1))


def test_refuse_inconsistent_joint_law_and_duplicate_people():
    components = (component(1, "covered_wage"),)
    with pytest.raises(PayrollInputError, match="sum to one exactly"):
        person(
            components,
            outcomes=[JointOutcome(("covered_wage",), Fraction(1, 2))],
        )
    with pytest.raises(PayrollInputError, match="assign every component"):
        person(components, outcomes=[JointOutcome((), Fraction(1))])
    with pytest.raises(PayrollInputError, match="disagrees with marginals"):
        person(
            components, outcomes=[JointOutcome(("noncovered",), Fraction(1))]
        )
    source = person(components)
    with pytest.raises(PayrollInputError, match="duplicate"):
        build_annual_payroll([source, source], {2020: invented_parameters()})
    with pytest.raises(PayrollInputError, match="weight"):
        replace(source, weight=Fraction(-1, 10**9))


@settings(max_examples=12, deadline=None, phases=PHASES)
@given(
    st.lists(
        st.tuples(
            st.integers(min_value=0, max_value=10**8),
            st.integers(min_value=1, max_value=10),
        ),
        min_size=1,
        max_size=6,
    )
)
def test_differential_all_covered_wages(invented_rows):
    # INVENTED frames, fixed weights, cap and rates; no parameter-file reader.
    parameters = invented_parameters(taxable_maximum_cents=10**7)
    proxy = SimpleNamespace(
        ssa=SimpleNamespace(wage_base_for=lambda year: 100_000),
        rates=SimpleNamespace(
            employee_for=lambda year: 0.05,
            employer_for=lambda year: 0.06,
            combined_for=lambda year: 0.11,
        ),
    )
    assert_wage_differential(
        {year: invented_rows for year in range(2014, 2023)},
        {year: parameters for year in range(2015, 2023)},
        proxy,
    )


def test_differential_varying_years():
    # INVENTED: one wage below and one above each cap, with fixed weights.
    rows_by_year = {}
    parameters_by_year = {}
    for step, year in enumerate(range(2014, 2023)):
        rows_by_year[year] = [(101 + 7 * step, 2), (801 + 13 * step, 3)]
        parameters_by_year[year] = invented_parameters(
            taxable_maximum_cents=300 + 11 * step,
            employee_rate=Fraction(2 + step, 100),
            employer_rate=Fraction(3 + 2 * step, 100),
        )
    proxy = SimpleNamespace(
        ssa=SimpleNamespace(
            wage_base_for=lambda year: (300 + 11 * (year - 2014)) / 100
        ),
        rates=SimpleNamespace(
            employee_for=lambda year: (2 + year - 2014) / 100,
            employer_for=lambda year: (3 + 2 * (year - 2014)) / 100,
            combined_for=lambda year: (5 + 3 * (year - 2014)) / 100,
        ),
    )
    assert_wage_differential(rows_by_year, parameters_by_year, proxy)


def wage_boundary_rows(*, empty_year=None, carry_odd_years=True):
    # INVENTED: one 37-cent wage at weight one in each populated slice.
    frames = []
    people = []
    for year in range(2014, 2023):
        records = [] if year == empty_year else [("INVENTED", year, 0.37, 1)]
        frames.append(
            pd.DataFrame(
                records, columns=["person_id", "year", "earnings", "weight"]
            )
        )
        if year >= 2015 and records:
            people.append(
                replace(
                    person([component(37, "covered_wage")], year=year),
                    weight=1,
                    odd_year_carry_affected=carry_odd_years and year % 2 == 1,
                )
            )
    parameters = invented_parameters(taxable_maximum_cents=73)
    proxy = SimpleNamespace(
        ssa=SimpleNamespace(wage_base_for=lambda year: 0.73),
        rates=SimpleNamespace(
            employee_for=lambda year: 0.05,
            employer_for=lambda year: 0.06,
            combined_for=lambda year: 0.11,
        ),
    )
    ledger = build_revenue_ledger(
        SimpleNamespace(slices=frames, draw_index=0), proxy
    )
    annual = build_annual_payroll(
        people, {year: parameters for year in range(2015, 2023)}
    )
    return annual, ledger.annual_rows


def test_differential_empty_year():
    annual, ledger = wage_boundary_rows(empty_year=2017)
    assert [row.year for row in annual] == [
        year for year in range(2015, 2023) if year != 2017
    ]
    assert [row.year for row in ledger] == list(range(2015, 2023))
    assert ledger[2] == RevenueAnnualRow(2017, 0, 0, 0, 0, 0, 0, 0, 0, True)


def test_differential_carry_flags():
    annual, ledger = wage_boundary_rows(carry_odd_years=False)
    assert [row.year for row in annual] == list(range(2015, 2023))
    assert [row.year for row in ledger] == list(range(2015, 2023))
    for actual, expected in zip(annual, ledger, strict=True):
        assert actual.odd_year_carry_affected is False
        assert expected.odd_year_carry_affected == (expected.year % 2 == 1)


def assert_wage_differential(rows_by_year, parameters_by_year, proxy):
    frames = []
    people = []
    for year, invented_rows in rows_by_year.items():
        records = []
        for index, (earnings, weight) in enumerate(invented_rows):
            identifier = f"INVENTED {index}"
            records.append(
                dict(
                    person_id=identifier,
                    year=year,
                    earnings=earnings / 100,
                    weight=weight,
                )
            )
            if year >= 2015:
                people.append(
                    replace(
                        person(
                            [component(earnings, "covered_wage")],
                            person_id=identifier,
                            year=year,
                        ),
                        weight=Fraction(weight),
                        odd_year_carry_affected=year % 2 == 1,
                    )
                )
        frames.append(pd.DataFrame(records))
    existing = build_revenue_ledger(
        SimpleNamespace(slices=frames, draw_index=0), proxy
    )
    annual = build_annual_payroll(people, parameters_by_year)
    for actual, expected in zip(annual, existing.annual_rows, strict=True):
        reported = report_payroll(actual)
        for field in fields(RevenueAnnualRow):
            value = getattr(expected, field.name)
            if isinstance(value, (bool, int)):
                assert reported[field.name] == value
            else:
                # One exact conversion versus several binary64 products and
                # fsum calls: allow their final few ulps, in dollars or counts.
                assert reported[field.name] == pytest.approx(
                    value, rel=2e-15, abs=1e-10
                )


def test_a_person_of_weight_zero_keeps_a_row_and_adds_nothing():
    # INVENTED: three people with 50000 dollars of wages, weights 2, 0, 1.
    wages = 5_000_000
    people = [
        replace(
            person([component(wages, "covered_wage")]),
            person_id=name,
            weight=Fraction(weight),
        )
        for name, weight in (("a", 2), ("b", 0), ("c", 1))
    ]
    parameters = {people[0].year: invented_parameters()}
    (annual,) = build_annual_payroll(people, parameters)
    assert annual.covered_employee_wages_uncapped == 3 * wages
    assert annual.unweighted_person_year_count == 3
    assert annual.unweighted_covered_earner_count == 3
    assert annual.weighted_person_year_count == 3
    assert annual.weighted_covered_earner_count == 3
    row = compute_person_year(people[1], invented_parameters())
    assert row.weight == 0
    assert row.covered_employee_wages_uncapped == wages


def test_a_year_without_any_weight_is_refused_by_name():
    # INVENTED: one paid person of weight 0 is all that the year holds.
    source = replace(
        person([component(100, "covered_wage")]), weight=Fraction(0)
    )
    with pytest.raises(NoWeightError, match=str(source.year)):
        build_annual_payroll([source], {source.year: invented_parameters()})


@pytest.mark.parametrize("empty", (2030, 2031))
def test_each_year_needs_weight_of_its_own(empty):
    # INVENTED: the same person has weight 1 in one year and 0 in the other.
    # The weight of one year must not cover for the other.
    parameters = {year: invented_parameters() for year in (2030, 2031)}
    people = [
        replace(
            person([component(100, "covered_wage")], year=year),
            weight=Fraction(year != empty),
        )
        for year in parameters
    ]
    with pytest.raises(NoWeightError, match=str(empty)):
        build_annual_payroll(people, parameters)


@settings(max_examples=20, deadline=None, phases=PHASES)
@given(
    st.lists(
        st.tuples(st.integers(0, 10**8), st.integers(0, 10)),
        min_size=1,
        max_size=5,
    )
)
def test_weights_scale_the_weighted_sums_only(invented_rows):
    # INVENTED wages in cents and weights; one person always has weight 1.
    def payroll(factor, extra):
        people = [
            replace(
                person([component(wages, "covered_wage")]),
                person_id=f"p{index}",
                weight=Fraction(weight * factor),
            )
            for index, (wages, weight) in enumerate(
                [(1, 1), *invented_rows, *extra]
            )
        ]
        return build_annual_payroll(
            people, {people[0].year: invented_parameters()}
        )[0]

    base = payroll(1, [])
    doubled = payroll(2, [])
    padded = payroll(1, [(wages, 0) for wages, _ in invented_rows])
    counts = {
        "unweighted_person_year_count",
        "unweighted_covered_earner_count",
    }
    for field in fields(base):
        name = field.name
        value = getattr(base, name)
        if name in counts:
            assert getattr(doubled, name) == value
        elif name not in ("year", "odd_year_carry_affected"):
            assert getattr(doubled, name) == 2 * value
            assert getattr(padded, name) == value
