"""Clauses that count service as employment whatever 410(a) excludes.

Every worker here is INVENTED. The tests read the committed registry and its
captures, and open no survey record.
"""

from dataclasses import replace
from unittest import mock

import pytest

from populace_dynamics.income_resources import coverage_inclusions
from populace_dynamics.income_resources.coverage_conditions import evaluate
from populace_dynamics.income_resources.coverage_exclusions import (
    ExclusionTableError,
)
from populace_dynamics.income_resources.coverage_facts import (
    EXCLUSIONS,
    UNKNOWN,
    ReasonCode,
    Truth,
)
from populace_dynamics.income_resources.coverage_inclusions import (
    INCLUSIONS,
    STUDENT_EXCLUSIONS,
    Effect,
    check_inclusions,
    effect,
    excludes_service,
)
from tests.income_resources.test_coverage_classifier import (
    NOT,
    OPEN,
    PLAIN,
    SELF,
    WAGE,
    codes,
    component,
    status,
)

CLAUSES = {inclusion.inclusion_id: inclusion for inclusion in INCLUSIONS}
AGREEMENT = {"government_level": "state", "section_218_coverage": "covered"}
#: For each clause, facts and a year in which it applies, and a change that
#: takes it away.
APPLYING = {
    "state_agreement": (
        1970,
        AGREEMENT,
        {"section_218_coverage": "not_covered"},
    ),
    "tribal_agreement": (
        2020,
        {
            "government_level": "tribal",
            "tribal_council_service": "member",
            "tribal_federal_recognition": True,
            "tribal_coverage_agreement": "in_effect",
        },
        {"tribal_coverage_agreement": "none"},
    ),
    "uniformed_service": (
        1970,
        {
            "government_level": "federal",
            "federal_service_kind": "uniformed_active_duty",
        },
        {"federal_service_kind": "other_civilian"},
    ),
    "peace_corps": (
        1970,
        {
            "government_level": "federal",
            "federal_service_kind": "peace_corps_volunteer",
        },
        {"federal_service_kind": "other_civilian"},
    ),
    "international_transfer": (
        2000,
        {
            "government_level": "international_organization",
            "international_organization_service": "designated",
            "transferred_under_section_3582": True,
        },
        {"transferred_under_section_3582": False},
    ),
}
#: One worker for each exclusion of 410(a) that any employer's worker can
#: meet, as facts and a year.
EXCLUDED = {
    "ministers_and_orders": {"ministerial_service": "minister"},
    "electing_churches": {"electing_church_service": "electing_church"},
    "college_clubs": {
        "college_club_service": "student_club",
        "enrollment": "regularly_attending",
    },
    "student_nurses": {
        "student_nurse_service": "training_incidental",
        "enrollment": "regularly_attending",
    },
    "foreign_farm_workers": {
        "agricultural_service": "other_agricultural_labor",
        "temporary_farm_admission": "temporary_admission",
        "citizenship": "not_us_citizen",
    },
    "share_farmers": {"agricultural_share_arrangement": True},
    "newspaper_sellers": {
        "newspaper_service_arrangement": "fixed_price_vendor"
    },
    "railroad": {"railroad_covered_service": True},
    "student_exchange_visas": {
        "visa_status": "j1",
        "visa_purpose_service": True,
        "citizenship": "not_us_citizen",
        "nonresident_alien_status": "nonresident_alien",
    },
}


#: Work that a council member's work can't be.
OTHER_WORK = {
    "ministers_and_orders",
    "college_clubs",
    "student_nurses",
    "foreign_farm_workers",
    "share_farmers",
    "newspaper_sellers",
}


def test_every_citation_holds():
    check_inclusions()


def test_a_citation_that_does_not_hold_is_refused():
    clause = INCLUSIONS[0]
    wrong = replace(
        clause,
        citations=(replace(clause.citations[0], quote="No such words."),),
    )
    with (
        mock.patch.object(coverage_inclusions, "INCLUSIONS", (wrong,)),
        pytest.raises(ExclusionTableError, match="lacks the words"),
    ):
        check_inclusions()


def test_each_clause_has_its_facts_and_years():
    assert APPLYING.keys() == CLAUSES.keys()
    for name, (year, facts, change) in APPLYING.items():
        made = component(year, **facts)
        assert evaluate(CLAUSES[name].applies, made) is Truth.TRUE
        assert not PLAIN.contradictions(made)
        without = made.with_facts(change)
        assert evaluate(CLAUSES[name].applies, without) is Truth.FALSE


@pytest.mark.parametrize(
    ("name", "facts", "last_without", "first_with"),
    [
        (
            "uniformed_service",
            {
                "government_level": "federal",
                "federal_service_kind": "uniformed_inactive_training",
            },
            1987,
            1988,
        ),
        (
            "international_transfer",
            APPLYING["international_transfer"][1],
            1994,
            1995,
        ),
        ("tribal_agreement", APPLYING["tribal_agreement"][1], 2017, 2019),
    ],
)
def test_the_year_in_which_a_clause_starts(
    name, facts, last_without, first_with
):
    test = CLAUSES[name].applies
    assert evaluate(test, component(last_without, **facts)) is Truth.FALSE
    assert evaluate(test, component(first_with, **facts)) is Truth.TRUE


def test_no_clause_reaches_a_pay_limit_or_another_countrys_system():
    outside = {n for n in EXCLUSIONS if not excludes_service(n)}
    assert outside == {
        name for name, row in EXCLUSIONS.items() if row.step == 7
    } | {"foreign_agreement"}


@pytest.mark.parametrize("excluded", EXCLUDED)
@pytest.mark.parametrize("name", APPLYING)
def test_a_clause_beside_an_exclusion(name, excluded):
    """What each clause does to the pay of each kind of excluded worker."""
    facts = EXCLUDED[excluded]
    alone = component(2000, **facts)
    standing = PLAIN.findings(alone)[excluded].standing.value
    assert standing == "established"
    assert status(PLAIN.classify(alone)) in (NOT, SELF)
    _, given, _ = APPLYING[name]
    year = 2020 if name == "tribal_agreement" else 2000
    result = PLAIN.classify(component(year, **{**given, **facts}))
    if name == "tribal_agreement" and excluded in OTHER_WORK:
        assert codes(result) == {ReasonCode.FACTS_CONTRADICT}
    elif name == "international_transfer":
        # The clause doesn't say "notwithstanding".
        assert status(result) == OPEN
        assert result.reasons[0].clause == "42 U.S.C. 410(r)"
    elif name != "state_agreement":
        assert status(result) == WAGE
    elif excluded in STUDENT_EXCLUSIONS | {"foreign_farm_workers"}:
        assert status(result) == WAGE
    else:
        assert codes(result) == {ReasonCode.FACTS_CONTRADICT}


def test_what_an_agreement_leaves_out():
    """418(c)(6)(D), for one exclusion that has nothing to do with farms or
    students."""
    clause = CLAUSES["state_agreement"]

    def does(**facts):
        return effect(
            clause,
            "ministers_and_orders",
            component(2000, **{**AGREEMENT, **facts}),
            by_a_student=False,
        )

    farm = "other_agricultural_labor"
    assert does() is Effect.KEPT_OUT
    assert does(agricultural_service=farm) is Effect.INCLUDES
    assert does(agricultural_service=UNKNOWN) is Effect.OPEN
    for enrollment in (
        "regularly_attending",
        "enrolled_not_attending",
        UNKNOWN,
    ):
        assert does(enrollment=enrollment) is Effect.OPEN
    at_school = {
        "enrollment": "regularly_attending",
        "employer_school_nexus": "own_school",
        "statutory_student_service": True,
    }
    assert does(**at_school) is Effect.INCLUDES
