"""Recorded values that can't all be true.

Every worker here is INVENTED. The tests open no survey record.
"""

import itertools
from collections import Counter
from dataclasses import replace

import pytest

from populace_dynamics.income_resources.coverage_conditions import (
    AnyOf,
    Every,
    FactIs,
    InYears,
    Not,
    evaluate,
)
from populace_dynamics.income_resources.coverage_contradictions import (
    IMPOSSIBLE as IMPOSSIBLE_AMOUNTS,
)
from populace_dynamics.income_resources.coverage_contradictions import (
    PAIRS,
    ContradictionRules,
)
from populace_dynamics.income_resources.coverage_exclusions import (
    EXCLUSION_TABLE,
    ExclusionEntry,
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
    NOT,
    OPEN,
    PLAIN,
    WAGE,
    classifier,
    codes,
    component,
    status,
)

RULES = ContradictionRules.for_table(EXCLUSION_TABLE)
NUMBERED = list(enumerate(RULES.pairs))
#: Years on each side of every date that a pair names.
YEARS = (1970, 1977, 1980, 1983, 1986, 1990, 1994, 1996, 2010, 2018, 2020)


def consistent(made):
    return RULES.consistent(made)


def during_facts(pair):
    """Facts that make the pair's time or other condition hold."""
    if pair.during is None:
        return {}
    return {
        leaf.name: leaf.values[0]
        for leaf in pair.during.walk()
        if isinstance(leaf, FactIs)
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
_FEDERAL = {"government_level": "federal"}
_IN_CANADA = {
    "ministerial_service": "minister",
    "canada_ministry_certificate": True,
    "place_of_work": "outside_united_states",
}
_OFFICER = {"employee_status": "not_employee", "common_law_employee": False}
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
    {
        "statutory_homeworker": True,
        "common_law_employee": False,
        "employee_status": "not_employee",
    },
    {"common_law_employee": True, "employee_status": "not_employee"},
    {
        "enrollment": "enrolled_not_attending",
        "student_criteria_from_2024": True,
    },
    {"fishing_catch_share_arrangement": "meets_former_test"},
    {
        "craft_service": "american_craft",
        "fishing_catch_share_arrangement": "meets_current_test_only",
        "tip_income": True,
    },
    {
        "craft_service": "american_craft",
        "fishing_catch_share_arrangement": "meets_former_test_only",
        "newspaper_service_arrangement": "fixed_price_vendor",
    },
    {"work_setting": "farm_nonbusiness"},
    {
        "agricultural_service": "other_agricultural_labor",
        "farm_employer_payroll_cents": 20_000_00,
        "pay_form": "cash_equivalent_transfer",
    },
    {"cash_equivalent_transfer_date": "from_1995_08_07"},
    {"mixed_work_in_job": "with_railroad_work"},
    {
        "mixed_work_in_job": "covered_half_or_more",
        "railroad_covered_service": True,
    },
    {
        "employer_exempt_status": "section_501c3",
        "nonprofit_coverage_waiver": "deemed_certificate_inapplicable",
    },
    # Each request belongs to its own kind of certificate.
    *(
        {
            "employer_exempt_status": "section_501c3",
            "nonprofit_coverage_waiver": waiver,
            "nonprofit_employee_concurrence": reaches,
            "nonprofit_coverage_request": request,
        }
        for waiver, reaches, request in (
            ("none", "reached", "section_312c"),
            ("deemed_certificate", "reached", "section_312c"),
            ("actual_certificate", "reached", "section_3"),
            ("deemed_certificate", "not_reached", "section_105b"),
            ("actual_certificate", "reached", "section_105b"),
        )
    ),
    *(
        {
            "government_level": "federal",
            "federal_service_kind": kind,
            "tip_income": True,
        }
        for kind in (
            "uniformed_active_duty",
            "uniformed_inactive_training",
            "peace_corps_volunteer",
            "retired_judge",
        )
    ),
    {
        "government_level": "federal",
        "federal_service_kind": "uniformed_active_duty",
        "fishing_rights_income": "exempt",
    },
    {
        **_STATE,
        "election_work": True,
        "section_218_coverage": "covered",
        "election_worker_agreement_term": "none",
    },
    {
        **_STATE,
        "election_work": True,
        "section_218_coverage": "not_covered",
        "election_worker_agreement_term": "no_exclusion",
    },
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
        "common_law_employee": False,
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
        "canada_ministry_certificate": True,
        "ministerial_service": "minister",
        "place_of_work": "outside_united_states",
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


_ORCHARD = {
    "agricultural_service": "other_agricultural_labor",
    "farm_employer_payroll_cents": 5_000_00,
    "common_law_employee": False,
}
_POLLS = {
    "government_level": "local",
    "election_work": True,
    "statutory_homeworker": True,
    "common_law_employee": False,
}
_GROOM = {
    "work_setting": "private_home_domestic",
    "agricultural_service": "other_agricultural_labor",
    "farm_employer_payroll_cents": 3_000_00,
}


class TestTwoDescriptionsOfOneJob:
    """Work can be of two kinds at once, and each exclusion reads its own."""

    @pytest.mark.parametrize(
        ("made", "expected"),
        [
            # An orchard's home worker grades its apples. The orchard spends
            # enough on farm labor, and 409(a)(8) still asks for $100.
            (
                component(2024, 80_00, **_ORCHARD, statutory_homeworker=True),
                NOT,
            ),
            (
                component(
                    2024, 80_00, **_ORCHARD, statutory_homeworker=UNKNOWN
                ),
                OPEN,
            ),
            (
                component(2024, 80_00, **_ORCHARD, statutory_homeworker=False),
                WAGE,
            ),
            *(
                (
                    component(
                        2024, 1_200_00, **_ORCHARD, statutory_homeworker=known
                    ),
                    WAGE,
                )
                for known in (True, False, UNKNOWN)
            ),
            # A home worker packs a county's election papers in 1999.
            (component(1999, 1_200_00, **_POLLS), WAGE),
            (component(1999, 999_99, **_POLLS), NOT),
            (
                component(1999, 99_99, **{**_POLLS, "election_work": False}),
                NOT,
            ),
            # A council member runs the tribe's election.
            (
                component(
                    2022,
                    1_200_00,
                    **_COUNCIL,
                    election_work=True,
                    tribal_coverage_agreement="in_effect",
                ),
                WAGE,
            ),
            (component(2022, 1_200_00, **_COUNCIL, election_work=True), NOT),
            # A groom tends the horses of a private house that has a farm.
            # The limit for domestic pay is $2,400 in 2022.
            (component(2022, 3_000_00, **_GROOM), WAGE),
            (component(2022, 1_200_00, **_GROOM), NOT),
            (
                component(
                    2022, 1_200_00, **{**_GROOM, "work_setting": UNKNOWN}
                ),
                OPEN,
            ),
        ],
    )
    def test_the_status(self, made, expected):
        result = PLAIN.classify(made)
        assert status(result) == expected
        assert not PLAIN.contradictions(made)

    @pytest.mark.parametrize(
        ("one", "other"),
        [
            (
                {"agricultural_share_arrangement": True},
                {"agricultural_service": "other_agricultural_labor"},
            ),
            (
                {
                    "ministerial_service": "order_duties",
                    "religious_order_service": "vowed_active",
                },
                {"agricultural_service": "other_agricultural_labor"},
            ),
            (
                {"ministerial_service": "minister"},
                {"newspaper_service_arrangement": "delivery"},
            ),
            (
                {"newspaper_distributor_contract": True},
                {"newspaper_service_arrangement": "fixed_price_vendor"},
            ),
            (
                {"student_nurse_service": "training_incidental"},
                {"college_club_service": "local_club_or_chapter"},
            ),
            ({"election_work": True}, {"tip_income": True}),
        ],
    )
    def test_neither_settles_the_other(self, one, other):
        student = {
            "enrollment": "regularly_attending",
            "farm_employer_payroll_cents": 50_000_00,
        }
        made = component(2020, **student, **one, **other)
        assert consistent(made) == (made, ())
        for name in other:
            unsaid = made.with_facts({name: UNKNOWN})
            assert consistent(unsaid) == (unsaid, ())


@pytest.mark.parametrize(
    "facts",
    [
        # A corporation has a case of its own in the family rows.
        {"incorporation": "corporation", "family_relationship": "child"},
        {**_STATE, **_OFFICER},
        {"industry": "public_administration"},
        # The status is 410(j)'s. These clauses apply whatever it is.
        {**_STATE, **_OFFICER, "section_218_coverage": "covered"},
        {**_COUNCIL, **_OFFICER, "tribal_coverage_agreement": "in_effect"},
        {
            "government_level": "federal",
            "federal_service_kind": "peace_corps_volunteer",
            **_OFFICER,
        },
        {"direct_seller_contract": True},
        {"real_estate_agent_contract": True},
        {"newspaper_distributor_contract": True},
        # 418(b)(5): an inspector whom the State deems its own employee.
        {
            "government_level": "federal",
            "public_retirement_system_participation": "qualified_member",
            "section_218_coverage": "covered",
        },
        # An organization or a State can own the house that a family lives in.
        *(
            {"work_setting": "private_home_domestic", **employer}
            for employer in (
                {"employer_exempt_status": "section_501c3"},
                {"incorporation": "corporation"},
                _STATE,
            )
        ),
        # A contractor or a tribe can employ an election worker.
        {"election_work": True},
        {"government_level": "tribal", "election_work": True},
        {
            **_STATE,
            "communist_organization_registration": "in_every_service_quarter",
        },
    ],
    ids=lambda f: "-".join(f),
)
def test_an_odd_record_isnt_a_contradiction(facts):
    assert not PLAIN.contradictions(component(2020, **facts))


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


@pytest.mark.parametrize(
    ("year", "possible", "impossible", "name", "value", "others"),
    [
        (1982, (6, 7), (5, 6), "visa_status", "m1", {}),
        (1982, (6, 7), (3, 9), "visa_status", "m1", {}),
        (1991, (10,), (9, 10), "visa_status", "q1", {}),
        # The section on agreements was enacted on 20 December 1977.
        (
            1977,
            (12,),
            (11, 12),
            "social_security_agreement_coverage",
            "united_states_coverage",
            {},
        ),
        (
            2018,
            (10, 11),
            (9, 10),
            "tribal_coverage_agreement",
            "in_effect",
            _COUNCIL,
        ),
        # The earlier work was done on or after 10 November 1988.
        (
            1988,
            (11, 12),
            (10, 11),
            "earlier_official_service",
            True,
            _FEDERAL,
        ),
        # The pay was received before 1 July 1977.
        (
            1977,
            (5, 6),
            (6, 7),
            "nonprofit_coverage_waiver",
            "deemed_certificate_inapplicable",
            {"employer_exempt_status": "section_501c3"},
        ),
    ],
)
def test_a_value_must_be_possible_in_every_month_of_the_work(
    year, possible, impossible, name, value, others
):
    """A recorded value holds for all the work that the amount pays for."""

    def clashes(months, recorded):
        made = component(
            year,
            months=months,
            **{"citizenship": "not_us_citizen", **others, name: recorded},
        )
        return ReasonCode.FACTS_CONTRADICT in codes(PLAIN.classify(made))

    assert clashes(impossible, value)
    assert not clashes(possible, value)
    # Nobody recorded the months, or the value.
    assert not clashes(UNKNOWN, value)
    assert not clashes(impossible, UNKNOWN)


_HARVEST = {
    "agricultural_service": "seasonal_hand_harvest",
    "farm_employer_payroll_cents": 20_000_00,
}
_TRANSFER = {**_HARVEST, "pay_form": "cash_equivalent_transfer"}


@pytest.mark.parametrize(
    ("year", "months", "facts"),
    [
        (1983, UNKNOWN, {**_FEDERAL, "federal_pre1984_link": "annuitant"}),
        (
            1983,
            UNKNOWN,
            {**_FEDERAL, "federal_pre1984_link": "first_hired_after_1983"},
        ),
        (1988, (10,), {**_FEDERAL, "earlier_official_service": True}),
        (1983, UNKNOWN, {"electing_church_service": "electing_church"}),
        (1994, UNKNOWN, {"work_setting": "farm_home_domestic"}),
        (
            1994,
            UNKNOWN,
            {**_TRANSFER, "cash_equivalent_transfer_date": "from_1995_08_07"},
        ),
        (
            1996,
            UNKNOWN,
            {
                **_TRANSFER,
                "cash_equivalent_transfer_date": "before_1995_08_07",
            },
        ),
        (1978, UNKNOWN, _IN_CANADA),
        (1985, UNKNOWN, _IN_CANADA),
    ],
)
def test_a_value_that_the_time_of_the_work_rules_out(year, months, facts):
    made = component(year, months=months, **facts)
    assert codes(PLAIN.classify(made)) == {ReasonCode.FACTS_CONTRADICT}


@pytest.mark.parametrize(
    ("year", "months", "facts"),
    [
        (1984, UNKNOWN, {**_FEDERAL, "federal_pre1984_link": "annuitant"}),
        (1988, (11,), {**_FEDERAL, "earlier_official_service": True}),
        (1984, UNKNOWN, {"electing_church_service": "electing_church"}),
        (1995, UNKNOWN, {"work_setting": "farm_home_domestic"}),
        (
            1995,
            UNKNOWN,
            {**_TRANSFER, "cash_equivalent_transfer_date": "from_1995_08_07"},
        ),
        (
            1995,
            UNKNOWN,
            {
                **_TRANSFER,
                "cash_equivalent_transfer_date": "before_1995_08_07",
            },
        ),
        (1979, UNKNOWN, _IN_CANADA),
        (1984, UNKNOWN, _IN_CANADA),
    ],
)
def test_the_same_value_at_a_time_that_allows_it(year, months, facts):
    assert not PLAIN.contradictions(component(year, months=months, **facts))


@pytest.mark.parametrize(
    ("year", "days", "possible"),
    [(1987, 365, True), (1987, 366, False), (1984, 366, True)],
)
def test_no_year_has_more_days_of_farm_work_than_days(year, days, possible):
    """1987 had 365 days, and 1984 was a leap year."""
    made = component(
        year,
        1_200_00,
        agricultural_service="other_agricultural_labor",
        farm_employer_payroll_cents=1_200_00,
        days_of_agricultural_work=days,
    )
    assert (not PLAIN.contradictions(made)) is possible
    if not possible:
        (reason,) = PLAIN.classify(made).reasons
        assert reason.facts == ("days_of_agricultural_work",)


def test_a_job_with_some_railroad_work_has_no_value_for_all_of_it():
    """Neither value of the railroad fact holds for all the work."""
    for value in FACTS["mixed_work_in_job"].domain():
        made = component(
            2020, mixed_work_in_job=value, railroad_covered_service=UNKNOWN
        )
        assert consistent(made) == (made, ())


class TestPayAndTheFarmPayroll:
    """An employer's spending on farm labor includes this worker's pay."""

    FACTS = {
        "agricultural_service": "other_agricultural_labor",
        "farm_employer_payroll_cents": 149_99,
    }

    @pytest.mark.parametrize("form", ["cash", "noncash"])
    def test_pay_above_the_whole_payroll_is_impossible(self, form):
        for cents, possible in ((149_99, True), (150_00, False)):
            made = component(2010, cents, **self.FACTS, pay_form=form)
            assert (not PLAIN.contradictions(made)) is possible
        (reason,) = PLAIN.contradictions(made)
        assert "farm_employer_payroll_cents" in reason.facts

    def test_work_on_a_farm_outside_the_business_counts(self):
        facts = {**self.FACTS, "work_setting": "farm_nonbusiness"}
        assert PLAIN.contradictions(component(2010, 150_00, **facts))

    @pytest.mark.parametrize(
        ("single", "changes"),
        [
            # Several employers can have paid the amount.
            (False, {}),
            (UNKNOWN, {}),
            # Customers pay tips.
            (True, {"tip_income": True}),
            (True, {"tip_income": UNKNOWN}),
            # Rounding under 409(c) can raise the recorded pay.
            (True, {"work_setting": "private_home_domestic"}),
            (True, {"agricultural_service": "none"}),
            (True, {"farm_employer_payroll_cents": UNKNOWN}),
        ],
    )
    def test_other_amounts_arent_compared(self, single, changes):
        facts = {**self.FACTS, **changes}
        made = component(2010, 150_00, single=single, **facts)
        assert not PLAIN.contradictions(made)


class TestTheCallersTable:
    """What a table of exclusions denies comes from the table given."""

    MADE = component(
        2024, 1_200_00, international_organization_service=UNKNOWN
    )

    def test_an_empty_table_denies_nothing(self):
        bare = ContradictionRules.for_table({})
        assert bare.pairs == PAIRS
        assert bare.consistent(self.MADE) == (self.MADE, ())
        full, _ = RULES.consistent(self.MADE)
        assert full.fact("international_organization_service") == "none"

    def test_the_classifier_draws_nothing_from_another_table(self):
        assert status(PLAIN.classify(self.MADE)) == WAGE
        assert status(classifier(table={}).classify(self.MADE)) == OPEN
        kin = component(2024, government_level="state")
        kin = kin.with_facts({"family_relationship": "child"})
        assert PLAIN.contradictions(kin)
        assert not classifier(table={}).contradictions(kin)

    def test_an_entry_on_any_kind_of_condition_denies_its_values(self):
        entry = EXCLUSION_TABLE["family_government_employer"]
        assert isinstance(entry, ExclusionEntry)
        for when in (
            Not(FactIs("government_level", ("private",))),
            AnyOf(
                (
                    FactIs("government_level", ("state",)),
                    FactIs("incorporation", ("corporation",)),
                )
            ),
            Every((InYears(2000, 2026), entry.when)),
        ):
            changed = replace(entry, when=when)
            rules = ContradictionRules.for_table({entry.entry_id: changed})
            state = component(2024, government_level="state")
            child = state.with_facts({"family_relationship": "child"})
            unsaid = state.with_facts({"family_relationship": UNKNOWN})
            assert rules.consistent(child)[1]
            assert rules.consistent(unsaid)[0] == state
            private = child.with_facts({"government_level": "private"})
            assert rules.consistent(private) == (private, ())


@pytest.mark.parametrize(
    ("i", "pair"), NUMBERED, ids=[str(i) for i, _ in NUMBERED]
)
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
    for pair in RULES.pairs:
        during = () if pair.during is None else pair.during.facts
        others = len(during) if pair.second is None else 1
        assert len(set(pair.names)) == 1 + others
        for side in (pair.first, pair.second):
            assert side is None or not side.open_values


def test_every_reason_is_given_in_words():
    for rule in (*RULES.pairs, *IMPOSSIBLE_AMOUNTS):
        assert rule.reason.endswith(".")
        assert rule.names


def test_the_ordinary_worker_contradicts_nothing():
    for year in range(1968, 2027):
        made = component(year)
        assert consistent(made) == (made, ())


def test_every_denial_of_the_reviewed_table_is_a_pair():
    listed = {
        (value, side_value)
        for pair in RULES.pairs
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


@pytest.mark.parametrize(
    ("year", "name", "value"),
    [
        (1970, "social_security_agreement_coverage", "none"),
        (1983, "federal_pre1984_link", "none"),
        (1983, "electing_church_service", "none"),
        (1980, "canada_ministry_certificate", UNKNOWN),
        (1990, "canada_ministry_certificate", False),
    ],
)
def test_a_value_that_its_time_rules_out_is_never_filled_in(year, name, value):
    made = component(
        year,
        **{
            "ministerial_service": "minister",
            "place_of_work": "outside_united_states",
            name: UNKNOWN,
        },
    )
    full, reasons = consistent(made)
    assert not reasons
    assert full.fact(name) == value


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
            for pair in RULES.pairs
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
