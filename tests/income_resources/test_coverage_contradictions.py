"""Pairs of recorded values that can't both be true.

Every worker here is INVENTED. The tests open no survey record.
"""

import itertools
from collections import Counter

import pytest

from populace_dynamics.income_resources.coverage_conditions import (
    FactIs,
    evaluate,
)
from populace_dynamics.income_resources.coverage_contradictions import (
    CONTRADICTIONS,
    consistent,
)
from populace_dynamics.income_resources.coverage_exclusions import (
    EXCLUSION_TABLE,
    Standing,
)
from populace_dynamics.income_resources.coverage_facts import (
    FACTS,
    UNKNOWN,
    FactKind,
    ReasonCode,
    Truth,
)
from tests.income_resources.test_coverage_classifier import (
    OPEN,
    PLAIN,
    codes,
    component,
    status,
)

PAIRS = list(enumerate(CONTRADICTIONS))
#: Years on each side of every date that a pair names.
YEARS = (1970, 1977, 1980, 1990, 2010, 2018, 2020)


def during_facts(pair):
    """Facts that make the pair's time or other condition hold."""
    if pair.during is None:
        return {}
    return {
        leaf.name: leaf.values[0]
        for leaf in pair.during.walk()
        if isinstance(leaf, FactIs)
        and leaf.name != "newspaper_service_arrangement"
    }


def recorded(pair, first, second):
    facts = {**during_facts(pair), pair.first.name: first}
    if pair.second is not None:
        facts[pair.second.name] = second
    return facts


def held_years(pair, facts):
    """The years in which the pair applies to the facts."""
    return [
        year
        for year in YEARS
        if pair.during is None
        or evaluate(pair.during, component(year, **facts)) is Truth.TRUE
    ]


_STATE = {"government_level": "state"}
_COUNCIL = {
    "government_level": "tribal",
    "tribal_council_service": "member",
    "tribal_federal_recognition": True,
}
_WAIVED = {"nonprofit_coverage_waiver": "actual_certificate"}
#: Records that nobody can fit, written out apart from the table.
IMPOSSIBLE = [
    {"nonresident_alien_status": "nonresident_alien"},
    {"visa_status": "f1"},
    {"visa_status": "h2"},
    {"visa_purpose_service": True},
    {
        "citizenship": "not_us_citizen",
        "visa_status": "q1",
        "visa_purpose_service": True,
        "place_of_work": "outside_united_states",
    },
    {"employer_school_nexus": "own_school"},
    {"employer_school_nexus": "own_school_auxiliary"},
    {"statutory_student_service": True},
    {"student_criteria_from_2024": True},
    {"student_nurse_service": "training_incidental"},
    {"student_nurse_service": "beyond_training"},
    {"direct_seller_contract": True},
    {"statutory_homeworker": True, "employee_status": "not_employee"},
    {"parent_care_exception": True, "work_setting": "private_home_domestic"},
    {"parent_care_exception": True, "family_relationship": "parent"},
    {
        **_STATE,
        "american_employer": False,
        "citizenship": "not_us_citizen",
    },
    {
        "government_level": "foreign_government",
        "foreign_government_service": "direct",
    },
    {
        "craft_service": "foreign_craft_inside_only",
        "place_of_work": "outside_united_states",
    },
    {"pay_form": "cash_equivalent_transfer"},
    _WAIVED,
    {"nonprofit_coverage_request": "section_312c"},
    {"federal_service_kind": "penal_inmate"},
    {**_STATE, "federal_service_kind": "president_or_congress"},
    {
        "government_level": "federal",
        "federal_service_kind": "uniformed_active_duty",
        "employee_status": "not_employee",
    },
    {"federal_pre1984_link": "continuous_since_1983"},
    {"state_local_service_kind": "patient_or_inmate"},
    {"public_retirement_system_participation": "qualified_member"},
    {"covered_transportation_service": True},
    {"section_218_coverage": "covered"},
    {
        "government_level": "district_of_columbia",
        "section_218_coverage": "covered",
    },
    {
        **_STATE,
        "section_218_coverage": "covered",
        "employee_status": "not_employee",
    },
    {
        **_STATE,
        "section_218_coverage": "covered",
        "social_security_agreement_coverage": "foreign_laws_only",
    },
    {
        **_STATE,
        "section_218_coverage": "covered",
        "covered_transportation_service": True,
    },
    {**_STATE, "public_office_1968_exemption_election": True},
    {"government_level": "foreign_government", "american_employer": False},
    {**_STATE, "foreign_government_service": "other_instrumentality"},
    {"government_level": "international_organization"},
    {**_STATE, "international_organization_service": "not_designated"},
    {"transferred_under_section_3582": True},
    {"government_level": "federal", "transferred_under_section_3582": True},
    {
        "government_level": "tribal",
        "tribal_federal_recognition": True,
        "tribal_coverage_agreement": "in_effect",
    },
    {
        **_COUNCIL,
        "tribal_federal_recognition": False,
        "tribal_coverage_agreement": "in_effect",
    },
    {
        **_COUNCIL,
        "government_level": "foreign_government",
        "foreign_government_service": "other_instrumentality",
        "tribal_coverage_agreement": "in_effect",
    },
    {
        **_COUNCIL,
        "tribal_coverage_agreement": "in_effect",
        "employee_status": "not_employee",
    },
    {
        **_COUNCIL,
        "tribal_coverage_agreement": "names_prior_period",
        "tribal_taxes_timely_paid": True,
        "employee_status": "not_employee",
    },
    {
        **_COUNCIL,
        "tribal_coverage_agreement": "in_effect",
        "social_security_agreement_coverage": "foreign_laws_only",
    },
    {"government_level": "tribal", "tribal_taxes_timely_paid": True},
    {"ministerial_service": "order_duties"},
    {
        "ministerial_service": "order_duties",
        "religious_order_service": "third_party",
    },
    {"religious_order_service": "unvowed"},
    {"religious_order_service": "vowed_active"},
    {
        "religious_order_service": "third_party",
        "employee_status": "not_employee",
    },
    {"ministerial_service": "government_chaplain"},
    {"electing_church_service": "electing_church_ministry"},
    {
        "electing_church_service": "electing_church",
        "ministerial_service": "minister",
    },
    {
        "canada_ministry_certificate": True,
        "place_of_work": "outside_united_states",
    },
    {"canada_ministry_certificate": True, "ministerial_service": "minister"},
    {
        "ministerial_service": "minister",
        "newspaper_service_arrangement": "delivery",
    },
    {
        "ministerial_service": "minister",
        "agricultural_service": "other_agricultural_labor",
    },
    {
        "election_work": True,
        "fishing_catch_share_arrangement": "meets_former_test",
    },
    {
        "agricultural_share_arrangement": True,
        "work_setting": "farm_home_domestic",
    },
    {
        "agricultural_service": "other_agricultural_labor",
        "work_setting": "private_home_domestic",
    },
    {
        "statutory_homeworker": True,
        "newspaper_service_arrangement": "fixed_price_vendor",
    },
    {
        "direct_seller_contract": True,
        "employee_status": "not_employee",
        "ministerial_service": "minister",
    },
    {
        "newspaper_distributor_contract": True,
        "fishing_catch_share_arrangement": "meets_former_test",
    },
    {
        "government_level": "federal",
        "federal_service_kind": "president_or_congress",
        "statutory_homeworker": True,
    },
    {
        "government_level": "federal",
        "federal_service_kind": "retired_judge",
        "agricultural_service": "other_agricultural_labor",
    },
    {
        "employer_exempt_status": "section_501c3",
        "family_relationship": "child",
    },
    {
        "electing_church_service": "electing_church",
        "family_relationship": "spouse",
    },
    {
        "foreign_government_service": "other_instrumentality",
        "family_relationship": "parent",
    },
    {**_STATE, "civil_service_system_required": True},
    {**_STATE, "family_relationship": "child"},
    {**_STATE, "tribal_council_service": "member"},
]


@pytest.mark.parametrize("facts", IMPOSSIBLE, ids=lambda f: "-".join(f))
def test_an_impossible_record_settles_nothing(facts):
    made = component(2020, **facts)
    result = PLAIN.classify(made)
    assert status(result) == OPEN
    assert codes(result) == {ReasonCode.FACTS_CONTRADICT}


@pytest.mark.parametrize(
    "facts",
    [
        # A share farmer's work is farm work.
        {
            "agricultural_share_arrangement": True,
            "agricultural_service": "other_agricultural_labor",
        },
        # Domestic work in a farm home was farm labor.
        {
            "work_setting": "farm_home_domestic",
            "agricultural_service": "other_agricultural_labor",
        },
        # An order's duties can be any work.
        {
            "ministerial_service": "order_duties",
            "religious_order_service": "vowed_active",
            "agricultural_service": "other_agricultural_labor",
        },
        # Newspaper distributors are among section 3508's direct sellers.
        {
            "newspaper_distributor_contract": True,
            "newspaper_service_arrangement": "fixed_price_vendor",
        },
        # A corporation has a case of its own in the family rows.
        {"incorporation": "corporation", "family_relationship": "child"},
        {"common_law_employee": True, "employee_status": "not_employee"},
        {**_STATE, "employee_status": "not_employee"},
        {"industry": "public_administration"},
    ],
    ids=lambda f: "-".join(f),
)
def test_an_odd_record_isnt_a_contradiction(facts):
    for year in (1985, 2020):
        assert not PLAIN.contradictions(component(year, **facts))


@pytest.mark.parametrize(
    ("year", "months", "value"),
    [
        (1970, UNKNOWN, "foreign_laws_only"),
        (1977, (11,), "united_states_coverage"),
    ],
)
def test_no_agreement_before_the_law_allowed_one(year, months, value):
    made = component(
        year, months=months, social_security_agreement_coverage=value
    )
    assert codes(PLAIN.classify(made)) == {ReasonCode.FACTS_CONTRADICT}


@pytest.mark.parametrize(("i", "pair"), PAIRS, ids=[str(i) for i, _ in PAIRS])
def test_no_pair_gives_a_status(i, pair):
    """Each pair of values, in each year, with everything else ordinary."""
    seconds = (None,) if pair.second is None else pair.second.values
    tried = 0
    for first, second in itertools.product(pair.first.values, seconds):
        facts = recorded(pair, first, second)
        for year in held_years(pair, facts):
            tried += 1
            made = component(year, **facts)
            _, reasons = consistent(made)
            assert reasons
            assert {r.code for r in reasons} == {ReasonCode.FACTS_CONTRADICT}
            result = PLAIN.classify(made)
            assert status(result) == OPEN
            assert codes(result) == {ReasonCode.FACTS_CONTRADICT}
            assert PLAIN.contradictions(made) == result.reasons
    assert tried
    assert pair.reason.strip()


def test_a_pair_names_two_facts_or_one():
    for pair in CONTRADICTIONS:
        assert len(set(pair.names)) == (1 if pair.second is None else 2)
        for side in (pair.first, pair.second):
            assert side is None or not side.open_values


def test_the_ordinary_worker_contradicts_nothing():
    for year in range(1968, 2027):
        made = component(year)
        assert consistent(made) == (made, ())


def test_every_denial_of_the_reviewed_table_is_a_pair():
    listed = {
        (value, side_value)
        for pair in CONTRADICTIONS
        if pair.second is not None
        for value in ((pair.first.name, v) for v in pair.first.values)
        for side_value in ((pair.second.name, v) for v in pair.second.values)
    }
    for entry in EXCLUSION_TABLE.values():
        if entry.standing is not Standing.RULED_OUT or not entry.denies:
            continue
        when = next(n for n in entry.when.walk() if isinstance(n, FactIs))
        for name, values in entry.denies.items():
            for one, other in itertools.product(when.values, values):
                assert ((when.name, one), (name, other)) in listed


@pytest.mark.parametrize(
    ("facts", "name", "value"),
    [
        (
            {
                "federal_service_kind": "uniformed_active_duty",
                "government_level": UNKNOWN,
            },
            "government_level",
            "federal",
        ),
        (
            {"visa_status": UNKNOWN},
            "visa_status",
            "not_nonimmigrant",
        ),
        (
            {"government_level": "private", "section_218_coverage": UNKNOWN},
            "section_218_coverage",
            "not_covered",
        ),
        (
            {
                "government_level": "state",
                "section_218_coverage": "covered",
                "state_local_service_kind": UNKNOWN,
            },
            "state_local_service_kind",
            "other",
        ),
    ],
)
def test_the_one_value_left_is_filled_in(facts, name, value):
    made = component(2000, **facts)
    full, reasons = consistent(made)
    assert not reasons
    assert full.fact(name) == value
    for other in FACTS:
        if made.fact(other) is not UNKNOWN:
            assert full.fact(other) == made.fact(other)


def test_a_fact_with_two_values_left_stays_unknown():
    made = component(
        2000, religious_order_service=UNKNOWN, ministerial_service="none"
    )
    full, reasons = consistent(made)
    assert not reasons
    assert full.fact("religious_order_service") is UNKNOWN


def test_a_fact_with_no_value_left_is_a_contradiction():
    """A council member can't work for a State, nor taxes on council work
    have been paid for somebody who never did any."""
    made = component(
        2000,
        government_level="state",
        tribal_council_service=UNKNOWN,
        tribal_taxes_timely_paid=True,
    )
    _, reasons = consistent(made)
    assert {name for r in reasons for name in r.facts} == {
        "government_level",
        "tribal_council_service",
        "tribal_taxes_timely_paid",
    }


def test_what_is_filled_in_agrees_with_every_filling():
    """For each fact alone unknown beside one other changed value: every
    value but the filled one contradicts the record."""
    seen = Counter()
    for name, spec in FACTS.items():
        if spec.kind is FactKind.WHOLE_NUMBER:
            continue
        partners = {
            side
            for pair in CONTRADICTIONS
            if pair.second is not None and name in pair.names
            for side in (pair.first, pair.second)
            if side.name != name
        }
        for side in partners:
            for value in side.values:
                made = component(2000, **{name: UNKNOWN, side.name: value})
                full, reasons = consistent(made)
                possible = [
                    each
                    for each in spec.domain()
                    if not consistent(made.with_facts({name: each}))[1]
                ]
                if reasons:
                    seen["none left"] += 1
                    assert not possible
                elif full.fact(name) is UNKNOWN:
                    seen["open"] += 1
                    assert len(possible) != 1
                else:
                    seen["filled"] += 1
                    assert possible == [full.fact(name)]
    assert seen["filled"] and seen["open"]
