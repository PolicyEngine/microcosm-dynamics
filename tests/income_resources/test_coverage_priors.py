"""Nonprofit workers as the present facts record them, against the acts.

Every worker here is INVENTED. Each test names the act and has a worker on
both sides of its line.
"""

import pytest

from populace_dynamics.income_resources.coverage_classifier import (
    CoverageClassifier,
)
from populace_dynamics.income_resources.coverage_exclusions import (
    EXCLUSION_TABLE,
)
from populace_dynamics.income_resources.coverage_facts import (
    UNKNOWN,
    ClassifierSettings,
    CoverageStatus,
    EarningsComponent,
    PriorTable,
    RareExclusionRule,
    ReasonCode,
)
from populace_dynamics.income_resources.coverage_rules import load_registry
from tests.income_resources.test_coverage_conditions import ORDINARY

CLASSIFIER = CoverageClassifier(
    registry=load_registry(),
    exclusion_table=EXCLUSION_TABLE,
    settings=ClassifierSettings(RareExclusionRule.strict(), PriorTable(())),
)
WAGE, NOT, OPEN = "covered_wage", "noncovered", "unresolved"


def worker(year, cents=6_000_00, months=UNKNOWN, **facts):
    return EarningsComponent(
        component_id="INVENTED",
        income_year=year,
        remuneration_type="wage",
        amount_cents=cents,
        all_counted_pay_of_one_employer=True,
        job_months=months,
        facts={**ORDINARY, **facts},
    )


def charity(year, waiver, reaches, request="none", months=UNKNOWN):
    return worker(
        year,
        months=months,
        employer_exempt_status="section_501c3",
        nonprofit_coverage_waiver=waiver,
        nonprofit_employee_concurrence=reaches,
        nonprofit_coverage_request=request,
    )


def answer(made):
    found = CLASSIFIER.classify(made).numerators
    (only,) = [s.value for s in CoverageStatus if found.of(s)]
    return only


FILED, DEEMED = "actual_certificate", "deemed_certificate"
UNPAID = "deemed_unpaid_period"
OLD, RETRO = "unlisted_existing_employee", "unlisted_hire_before_filing"


@pytest.mark.parametrize(
    ("made", "expected"),
    [
        # 72 Stat. 1035, clause (ii): hired "after the calendar quarter in
        # which the certificate ... was filed". Filed 5 February 1979.
        pytest.param(charity(1980, FILED, "reached"), WAGE, id="1-april"),
        pytest.param(
            charity(1980, FILED, "reached"), NOT, id="1-20-february-unlisted"
        ),
        # The same clause, filed February 1970 and in effect from 1967.
        pytest.param(charity(1971, FILED, "reached"), WAGE, id="2-april-1970"),
        pytest.param(charity(1969, FILED, RETRO), NOT, id="2-march-1968"),
        # 90 Stat. 2656: a deemed certificate has a list.
        pytest.param(charity(1980, DEEMED, "reached"), WAGE, id="3-paid-for"),
        pytest.param(charity(1980, DEEMED, OLD), NOT, id="3-never-paid-for"),
        pytest.param(charity(1980, DEEMED, UNKNOWN), OPEN, id="3-not-known"),
        # 91 Stat. 1533, clauses (i) and (iii): 1 October 1976.
        pytest.param(
            charity(1976, UNPAID, "reached", months=(4, 5)),
            NOT,
            id="4-payments-ended-december-1975",
        ),
        pytest.param(
            charity(1977, UNPAID, "reached", months=(2, 3)),
            WAGE,
            id="4-payments-ended-december-1976",
        ),
        pytest.param(
            charity(1977, DEEMED, "reached", months=(1, 2, 3)),
            NOT,
            id="4-paid-late-in-april-1977",
        ),
        # 91 Stat. 1533, clauses (ii) and (iv), and section 312(c).
        pytest.param(
            charity(1975, "none", "reached"), NOT, id="5-later-hire-1975"
        ),
        pytest.param(
            charity(1975, "none", "reached", "section_312c"),
            WAGE,
            id="5-later-hire-1975-with-a-request",
        ),
        pytest.param(
            charity(1977, "none", "reached", months=(7, 8)),
            WAGE,
            id="5-later-hire-from-july-1977",
        ),
        # 72 Stat. 1045, (k)(1)(C): a list of 20 April or 1 May 1970.
        pytest.param(charity(1968, FILED, OLD), WAGE, id="15-list-20-april"),
        pytest.param(charity(1968, FILED, OLD), NOT, id="15-list-1-may"),
    ],
)
def test_a_charitys_worker(made, expected):
    assert answer(made) == expected


def test_a_request_without_a_certificate_contradicts_itself():
    """Public Law 95-216 section 312(c) needs a certificate deemed filed."""
    found = CLASSIFIER.classify(charity(1975, "none", OLD, "section_312c"))
    assert ReasonCode.FACTS_CONTRADICT in {r.code for r in found.reasons}


@pytest.mark.parametrize("status", ["other_501a", "section_521_cooperative"])
@pytest.mark.parametrize(
    ("cents", "months", "expected", "sure"),
    [
        (45_00, UNKNOWN, NOT, 0),
        (49_99, (1, 2, 3), NOT, 0),
        (50_00, (1, 2, 3), WAGE, 0),
        (600_00, (2, 3), WAGE, 0),
        (600_00, (3, 4), OPEN, 550_01),
        (240_00, UNKNOWN, OPEN, 90_03),
    ],
)
def test_fifty_dollars_for_a_quarters_work(
    status, cents, months, expected, sure
):
    """Former 410(a)(10)(A), 64 Stat. 497, and 26 CFR 31.3121(b)(10)-1(a)."""
    made = worker(1970, cents, months, employer_exempt_status=status)
    found = CLASSIFIER.classify(made)
    assert (answer(made), found.covered_in_any_case_cents) == (expected, sure)
