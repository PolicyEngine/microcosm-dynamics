"""The coverage classifier, on INVENTED workers and published examples.

Every worker here is invented, apart from the published examples that the
rule registry itself quotes. The tests read the committed registry and open
no survey record.
"""

import inspect
import itertools
import random
from dataclasses import replace
from fractions import Fraction
from unittest import mock

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from populace_dynamics.income_resources import coverage_classifier
from populace_dynamics.income_resources.coverage_classifier import (
    LEFT_OPEN,
    CoverageClassifier,
    UnrecordedMix,
    classify_component,
    unrecorded_mix,
)
from populace_dynamics.income_resources.coverage_conditions import (
    ConditionMappingError,
)
from populace_dynamics.income_resources.coverage_exclusions import (
    EXCLUSION_TABLE,
    ExclusionTableError,
    Standing,
)
from populace_dynamics.income_resources.coverage_facts import (
    EXCLUSIONS,
    FACTS,
    PROBABILITY_DENOMINATOR,
    UNKNOWN,
    UNRESOLVED_REASONS,
    ClassifierSettings,
    ComponentError,
    CoverageStatus,
    EarningsComponent,
    FactKind,
    FactValueError,
    IncomeYearError,
    NoncoveragePrior,
    PriorRoleError,
    PriorScope,
    PriorTable,
    PriorYearError,
    RareExclusionRule,
    Reason,
    ReasonCode,
    SettingsError,
    SourceRole,
    UnknownFactError,
    UnsplitComponentError,
)
from populace_dynamics.income_resources.coverage_rules import load_registry
from tests.income_resources.test_coverage_conditions import ORDINARY

REGISTRY = load_registry()
STRICT = RareExclusionRule.strict()
WAGE = "covered_wage"
SELF = "covered_self_employment"
NOT = "noncovered"
OPEN = "unresolved"


def classifier(*priors, rule=STRICT, registry=REGISTRY, table=EXCLUSION_TABLE):
    return CoverageClassifier(
        registry=registry,
        exclusion_table=table,
        settings=ClassifierSettings(rule, PriorTable(tuple(priors))),
    )


PLAIN = classifier()


def component(
    year=2000,
    cents=20_000_00,
    *,
    single=True,
    months=UNKNOWN,
    kind="wage",
    base=ORDINARY,
    **facts,
):
    """The ordinary INVENTED worker with these changes.

    The ordinary worker is a citizen of 40 whom a private business employs
    in the United States. ``base={}`` records nothing but the changes.
    """
    return EarningsComponent(
        component_id="INVENTED-1",
        income_year=year,
        remuneration_type=kind,
        amount_cents=cents,
        single_employer=single,
        job_months=months,
        facts={**base, **facts},
    )


def own_business(year=2000, cents=20_000_00, *, months=UNKNOWN, **facts):
    facts = {"employee_status": "not_employee", **facts}
    return component(
        year, cents, kind="self_employment", months=months, **facts
    )


def status(result):
    """The one status that has all the probability."""
    (only,) = [s.value for s in CoverageStatus if result.numerators.of(s)]
    return only


def codes(result):
    return {reason.code for reason in result.reasons}


# --- The published examples ---------------------------------------------

_LOCAL = {
    "government_level": "local",
    "section_218_coverage": "not_covered",
}
#: Each published example as components, with the status its source gives.
#: The facts that a source states are its own; the rest are the ordinary
#: worker's, and so are the amounts of the two cattle examples, which the
#: source doesn't print.
PUBLISHED = {
    "irs15_2026_gavrielle_dan_agricultural_wages": [
        (
            component(
                2026,
                1_000_00,
                agricultural_service="other_agricultural_labor",
                farm_employer_payroll_cents=UNKNOWN,
            ),
            WAGE,
        )
    ],
    "irs51_2023_gavrielle_dan_2022_wages": [
        (
            component(
                2022,
                1_000_00,
                agricultural_service="other_agricultural_labor",
                farm_employer_payroll_cents=UNKNOWN,
            ),
            WAGE,
        )
    ],
    "poms_2024_agricultural_cattle_cash_equivalent": [
        (
            component(
                2024,
                9_000_00,
                agricultural_service="other_agricultural_labor",
                pay_form="cash_equivalent_transfer",
            ),
            WAGE,
        )
    ],
    # The $50 a month in cash is another component, on which the source says
    # nothing.
    "poms_2024_agricultural_cattle_dominion_control": [
        (
            component(
                2024,
                9_000_00,
                single=False,
                agricultural_service="other_agricultural_labor",
                pay_form="noncash",
            ),
            NOT,
        )
    ],
    # Part of her net earnings came from other work, which stays covered.
    "irs517_rev_hayden_austin_exemption": [
        (
            own_business(
                2022,
                ministerial_service="minister",
                minister_exemption_1402e="in_effect",
            ),
            NOT,
        ),
        (own_business(2022, minister_exemption_1402e="in_effect"), SELF),
    ],
    "irs926_2026_employer_paid_fica_cash_wages": [
        (
            component(2026, 52 * 100_00, work_setting="private_home_domestic"),
            WAGE,
        )
    ],
    "irs926_2026_jane_oak": [
        (
            component(2026, 3_360_00, work_setting="private_home_domestic"),
            WAGE,
        )
    ],
    "poms_2011_sawyer_parent_for_contractor_son": [
        (
            component(
                2011,
                age=70,
                family_relationship="parent",
                industry="construction",
                occupation="craft",
            ),
            WAGE,
        )
    ],
    "irs517_2025_pat_brown_third_party_employment": [
        (component(2025, religious_order_service="third_party"), WAGE)
    ],
    "irs517_chris_green_order_agent": [
        (
            component(
                2025,
                ministerial_service="order_duties",
                religious_order_service="vowed_active",
                employee_status=employee,
            ),
            NOT,
        )
        for employee in ("employee", "not_employee", UNKNOWN)
    ],
    "handbook_2020_mers_retained_membership_no_vote": [
        (
            component(
                2020,
                **_LOCAL,
                public_retirement_system_participation="qualified_member",
            ),
            NOT,
        )
    ],
    "handbook_2020_mers_withdrawal_new_member": [
        (
            component(2020, **{**_LOCAL, "section_218_coverage": "covered"}),
            WAGE,
        )
    ],
    "poms_city_part_time_cafeteria": [
        (
            component(
                2015,
                **_LOCAL,
                public_retirement_system_participation="not_qualified_member",
            ),
            WAGE,
        )
    ],
}
#: The published examples that the classifier's inputs can't express.
NOT_EXPRESSED = {
    "irs517_2025_adams_parsonage": "The answer is an amount of gross income. "
    "The component's amount is an input.",
    "irs517_2025_mexico_clergy_foreign_exclusion": "The answer is an amount "
    "that ignores an income tax exclusion. The component's amount is an "
    "input.",
    "cfr1975_farm_agent_example_5": "The answer turns on an owner's material "
    "participation in a farm rental, which no fact records.",
    "cfr1975_farm_agent_example_6": "The answer turns on an owner's material "
    "participation in a farm rental, which no fact records.",
}


class TestPublishedExamples:
    def test_every_example_is_expressed_or_listed(self):
        published = {
            example["example_id"]
            for rule in REGISTRY.rules
            for example in rule.worked_examples
        }
        assert published == PUBLISHED.keys() | NOT_EXPRESSED.keys()
        assert not PUBLISHED.keys() & NOT_EXPRESSED.keys()

    @pytest.mark.parametrize("example_id", PUBLISHED)
    def test_the_classifier_gives_the_published_answer(self, example_id):
        years = {
            example["income_year"]
            for rule in REGISTRY.rules
            for example in rule.worked_examples
            if example["example_id"] == example_id
        }
        for made, expected in PUBLISHED[example_id]:
            assert {made.income_year} == years
            assert status(PLAIN.classify(made)) == expected

    def test_a_pay_limit_never_reaches_self_employment(self):
        """Fees for election work outside an agreement, with no agreement."""
        made = own_business(2000, government_level="state", election_work=True)
        assert status(PLAIN.classify(made)) == SELF

    def test_the_service_in_the_two_minister_examples_is_covered(self):
        """Their amounts aren't expressed; what 411(c) says of them is."""
        parish = own_business(2025, ministerial_service="minister")
        mexico = component(
            2025,
            ministerial_service="minister",
            place_of_work="outside_united_states",
        )
        assert status(PLAIN.classify(parish)) == SELF
        assert status(PLAIN.classify(mexico)) == SELF


# --- Examples by step ---------------------------------------------------

_STATE = {"government_level": "state"}
_MEMBER = {"public_retirement_system_participation": "qualified_member"}
_FEDERAL = {"government_level": "federal"}
_FOREIGN = {
    "government_level": "foreign_government",
    "foreign_government_service": "direct",
    "american_employer": False,
}
_TRANSFER = {
    "government_level": "international_organization",
    "international_organization_service": "designated",
    "transferred_under_section_3582": True,
}
#: With pay below $100, the nonprofit pay limit isn't met.
_SMALL = {"employer_exempt_status": "other_501a"}
_POLLS = {**_STATE, "election_work": True}
_LOWER_AMOUNT = {
    "section_218_coverage": "covered",
    "election_worker_agreement_term": "lower_amount",
}
_VENDOR = {"newspaper_service_arrangement": "fixed_price_vendor"}
_HOME = {"work_setting": "private_home_domestic"}
_FEES = {**_STATE, "public_office_fee_basis": True}
_AT_SCHOOL = {
    "enrollment": "regularly_attending",
    "employer_school_nexus": "own_school",
    "statutory_student_service": True,
}
_CADET = {
    **_FEDERAL,
    "federal_service_kind": "uniformed_active_duty",
    **_AT_SCHOOL,
}
_COUNCIL = {
    "government_level": "tribal",
    "tribal_council_service": "member",
    "tribal_federal_recognition": True,
}

EXAMPLES = [
    (component(), WAGE),
    # Step 1.
    (component(1983, **_FEDERAL), WAGE),
    (
        component(
            1983,
            **_FEDERAL,
            federal_retirement_coverage="established_by_law",
        ),
        NOT,
    ),
    (component(1975, **_STATE), NOT),
    (component(1975, **_STATE, section_218_coverage="covered"), WAGE),
    (component(2000, **_STATE), WAGE),
    (component(2000, **_STATE, **_MEMBER), NOT),
    (component(1975, **_FEES), SELF),
    (component(2000, **_FEES), SELF),
    (
        component(2000, **_FEES, public_office_1968_exemption_election=True),
        OPEN,
    ),
    # Mandatory coverage leaves out three kinds of State and local work.
    *(
        (
            component(
                year,
                **_STATE,
                months=(12,),
                state_local_service_kind=kind,
            ),
            NOT,
        )
        for year in (1991, 2000)
        for kind in (
            "unemployment_relief",
            "patient_or_inmate",
            "temporary_emergency",
        )
    ),
    # 410(a)(5)(C) to (E) cover high offices despite service since 1983.
    *(
        (
            component(
                2000,
                **_FEDERAL,
                federal_service_kind=kind,
                federal_pre1984_link="continuous_since_1983",
            ),
            expected,
        )
        for kind, expected in (
            ("president_or_congress", WAGE),
            ("executive_or_judicial_office", WAGE),
            ("other_civilian", NOT),
        )
    ),
    (component(2000, government_level="district_of_columbia"), OPEN),
    (component(2000, railroad_covered_service=True), NOT),
    (component(2000, **_FOREIGN), SELF),
    (component(2000, **_FOREIGN, citizenship="not_us_citizen"), NOT),
    (component(2000, **{**_FOREIGN, "citizenship": UNKNOWN}), OPEN),
    (
        component(
            1983,
            employer_exempt_status="section_501c3",
            nonprofit_coverage_waiver="none",
        ),
        NOT,
    ),
    (component(2000, **_TRANSFER), WAGE),
    (component(2000, 50_00, **_TRANSFER, **_SMALL), NOT),
    (
        component(
            2000,
            50_00,
            **{**_TRANSFER, "transferred_under_section_3582": False},
            **_SMALL,
        ),
        SELF,
    ),
    # Step 2.
    (component(2000, ministerial_service="minister"), SELF),
    (
        component(
            2000,
            ministerial_service="minister",
            minister_exemption_1402e=UNKNOWN,
        ),
        OPEN,
    ),
    (component(2000, electing_church_service="electing_church"), SELF),
    # Steps 3 to 6.
    (
        component(
            2000,
            enrollment="regularly_attending",
            employer_school_nexus="own_school",
            statutory_student_service=True,
        ),
        NOT,
    ),
    (component(1970, family_relationship="spouse"), NOT),
    (component(1990, family_relationship="spouse"), WAGE),
    (component(2000, agricultural_share_arrangement=True), SELF),
    (component(2000, **_VENDOR), SELF),
    (component(2000, **_VENDOR, age=17), NOT),
    (component(2000, **_VENDOR, age=18), OPEN),
    (component(2000, newspaper_distributor_contract=True), SELF),
    (
        component(1980, fishing_catch_share_arrangement="meets_former_test"),
        OPEN,
    ),
    (
        component(2000, fishing_catch_share_arrangement="meets_former_test"),
        SELF,
    ),
    # Step 7.
    (component(1980, 24_99, **_HOME), NOT),
    (component(1980, 50_00, **_HOME), OPEN),
    (component(2000, 1_016_99, **_HOME), NOT),
    (component(2000, 1_378_35, **_HOME), WAGE),
    (component(2000, 1_378_35, **_HOME, single=False), OPEN),
    (component(2000, 1_378_35, **_HOME, single=UNKNOWN), OPEN),
    # Computing the payments to the nearest dollar could cross the limit.
    (component(1980, 49_99, **_HOME), OPEN),
    (component(2000, 1_199_99, **_HOME), OPEN),
    (component(2000, 1_200_00, **_HOME), OPEN),
    # The captures conflict on $50 to $999.99 in 1994.
    (component(1994, 24_99, **_HOME), NOT),
    (component(1994, 100_00, **_HOME), OPEN),
    (component(1994, 800_00, **_HOME), OPEN),
    (component(1994, 1_500_00, **_HOME), WAGE),
    (component(1994, 24_99, work_setting="farm_home_domestic"), NOT),
    (component(1994, 100_00, work_setting="farm_home_domestic"), OPEN),
    (component(1994, 800_00, work_setting="farm_home_domestic"), OPEN),
    (component(1994, 1_500_00, work_setting="farm_home_domestic"), WAGE),
    (component(1993, 100_00, work_setting="farm_home_domestic"), NOT),
    (component(2000, 5_000_00, **_POLLS), WAGE),
    (component(2000, 50_00, **_POLLS), NOT),
    # An agreement can set a lower amount for election workers. Below the
    # statutory amount it decides, and nobody records what it is.
    (component(2000, 5_000_00, **_POLLS, **_LOWER_AMOUNT), WAGE),
    (component(2000, 50_00, **_POLLS, **_LOWER_AMOUNT), OPEN),
    (component(2000, 5_000_00, fishing_rights_income="exempt"), NOT),
    (
        component(1975, fishing_rights_income="exempt_but_for_de_minimis"),
        NOT,
    ),
    (component(2000, fishing_rights_income=UNKNOWN), OPEN),
    # Work that isn't an employee's.
    (component(2000, employee_status="not_employee"), SELF),
    (
        component(
            2000,
            employee_status="not_employee",
            trade_or_business="neither",
        ),
        NOT,
    ),
    (component(2000, employee_status=UNKNOWN), OPEN),
    # Self-employment.
    (own_business(), SELF),
    (own_business(cents=-5_000_00), SELF),
    (own_business(trade_or_business="neither"), NOT),
    (own_business(trade_or_business=UNKNOWN), OPEN),
    (own_business(1980, sect_exemption_1402g=True), NOT),
    (own_business(1987, sect_exemption_1402g=True), OPEN),
    (own_business(public_office_functions=True), NOT),
    (own_business(fishing_rights_income="exempt"), NOT),
    (own_business(fishing_rights_income=UNKNOWN), OPEN),
    (
        own_business(social_security_agreement_coverage="foreign_laws_only"),
        NOT,
    ),
    (own_business(employee_status="employee"), OPEN),
]


class TestExamples:
    @pytest.mark.parametrize(
        ("made", "expected"),
        EXAMPLES,
        ids=[str(i) for i in range(len(EXAMPLES))],
    )
    def test_the_status(self, made, expected):
        assert status(PLAIN.classify(made)) == expected

    def test_the_ordinary_worker_is_covered_in_every_year(self):
        for year in range(1968, 2027):
            wage = PLAIN.classify(component(year))
            assert status(wage) == WAGE
            assert codes(wage) == {ReasonCode.NO_EXCLUSION_APPLIES}
            assert status(PLAIN.classify(own_business(year))) == SELF

    def test_a_worker_with_no_recorded_fact_is_unresolved(self):
        for year, kind in itertools.product(
            range(1968, 2027), ("wage", "self_employment")
        ):
            made = component(year, base={}, single=UNKNOWN, kind=kind, cents=5)
            assert status(PLAIN.classify(made)) == OPEN

    @pytest.mark.parametrize(
        ("year", "months", "expected", "code"),
        [
            (1991, UNKNOWN, OPEN, ReasonCode.MIDYEAR_RULES_DISAGREE),
            (1991, (1, 6), NOT, ReasonCode.EXCLUSION_ESTABLISHED),
            (1991, (8, 12), WAGE, ReasonCode.NO_EXCLUSION_APPLIES),
            (1991, (7,), OPEN, ReasonCode.MIDYEAR_RULES_DISAGREE),
            (1991, (6, 8), OPEN, ReasonCode.MIDYEAR_RULES_DISAGREE),
            (1983, UNKNOWN, NOT, ReasonCode.EXCLUSION_ESTABLISHED),
        ],
    )
    def test_a_rule_that_changes_midyear(self, year, months, expected, code):
        made = component(year, months=months, **_STATE)
        result = PLAIN.classify(made)
        assert status(result) == expected
        assert result.reasons[0].code is code
        assert result.reasons[0].exclusion_id in (None, "state_local")

    @pytest.mark.parametrize(
        ("facts", "code"),
        [
            ({"government_level": "guam"}, ReasonCode.LAW_OPEN),
            (
                {"place_of_work": "outside_united_states"},
                ReasonCode.RULE_MISSING,
            ),
            (
                {"place_of_work": "northern_mariana_islands"},
                ReasonCode.RULE_MISSING,
            ),
            ({"place_of_work": UNKNOWN}, ReasonCode.FACT_MISSING),
            # 18 at the end of the year: the birthday isn't recorded.
            ({**_VENDOR, "age": 18}, ReasonCode.FACT_MISSING),
            (
                {
                    "railroad_covered_service": UNKNOWN,
                    "industry": "retail_trade",
                },
                ReasonCode.EXCLUSION_NOT_RULED_OUT,
            ),
            ({"citizenship": "not_us_citizen", "visa_status": UNKNOWN}, None),
            (
                {
                    **_POLLS,
                    **_MEMBER,
                    "section_218_coverage": "covered",
                    "election_worker_agreement_term": "lower_amount",
                },
                ReasonCode.CASE_NOT_EXPRESSED,
            ),
            (
                {"ministerial_service": "christian_science_practitioner"},
                ReasonCode.LAW_OPEN,
            ),
            (
                {**_FEDERAL, "federal_service_kind": "legislative_employee"},
                None,
            ),
        ],
    )
    def test_the_reason_for_an_open_question(self, facts, code):
        result = PLAIN.classify(component(2000, **facts))
        if code is None:
            assert status(result) in (OPEN, WAGE)
        else:
            assert status(result) == OPEN
            assert code in codes(result)
        assert result.covered_in_any_case_cents == 0

    def test_a_missing_rule_is_a_reason_and_not_an_error(self):
        """A family with no row for the year leaves the component open."""
        for lost in (
            "tribal_council_service_2018_0920",
            "se_ordinary_employee_1968_2026",
            "se_public_office_1968_2026",
        ):
            made = classifier(
                registry=_shortened(REGISTRY, lost, 2020), table={}
            )
            open_facts = (
                {**_VENDOR}
                if lost.startswith("se_")
                else {"tribal_council_service": UNKNOWN}
            )
            result = made.classify(component(2021, **open_facts))
            assert status(result) == OPEN
            assert ReasonCode.RULE_MISSING in codes(result)


def _shortened(registry, rule_id, last_year):
    """The registry with one row ending early, so later years have none."""
    return replace(
        registry,
        rules=tuple(
            (
                replace(
                    rule,
                    effective_end=rule.effective_end.replace(year=last_year),
                )
                if rule.rule_id == rule_id
                else rule
            )
            for rule in registry.rules
        ),
    )


_ALIEN = {
    "citizenship": "not_us_citizen",
    "nonresident_alien_status": "nonresident_alien",
}
_ELECTING_MEMBER = {
    "ministerial_service": "order_duties",
    "religious_order_service": "vowed_active",
    "order_coverage_election": "in_effect",
    "place_of_work": "outside_united_states",
}
_IN_CANADA = {
    "ministerial_service": "minister",
    "canada_ministry_certificate": True,
    "place_of_work": "outside_united_states",
}
_AUXILIARY = {
    "enrollment": "regularly_attending",
    "employer_school_nexus": "own_school_auxiliary",
    "statutory_student_service": True,
}
_FOREIGN_LAWS = {"social_security_agreement_coverage": "foreign_laws_only"}
_NURSE = {
    "enrollment": "regularly_attending",
    "student_nurse_service": "beyond_training",
}


class TestDatesAndTerms:
    """Statuses on each side of a date, or of one word of a rule."""

    @pytest.mark.parametrize(
        ("made", "expected"),
        [
            # 42 U.S.C. 433 was enacted on 20 December 1977.
            (component(1978, months=(3,), **_FOREIGN_LAWS), NOT),
            (component(1977, months=(12,), **_FOREIGN_LAWS), OPEN),
            (component(1977, months=(3,), **_FOREIGN_LAWS), OPEN),
            (own_business(1978, months=(3,), **_FOREIGN_LAWS), NOT),
            # A school's auxiliary organization counts from 1973.
            (component(1972, **_AUXILIARY), WAGE),
            (component(1973, **_AUXILIARY), NOT),
            # A newspaper distributor's contract counts from 1996.
            (component(1995, newspaper_distributor_contract=True), WAGE),
            (component(1996, newspaper_distributor_contract=True), SELF),
            # 26 U.S.C. 3508 applies from 1983. From then on, the contract
            # and an employee's status contradict each other.
            (component(1982, direct_seller_contract=True), WAGE),
            (component(1983, direct_seller_contract=True), OPEN),
            # Public Law 103-296 section 306 reaches 1979 to 1984.
            (own_business(1978, **_IN_CANADA), SELF),
            (own_business(1979, **_IN_CANADA), NOT),
            (own_business(1984, **_IN_CANADA), NOT),
            (own_business(1985, **_IN_CANADA), SELF),
            # An electing order's member abroad needs citizenship to 1983,
            # and citizenship or residence from 1984.
            (
                component(
                    1983, **_ELECTING_MEMBER, citizenship="not_us_citizen"
                ),
                NOT,
            ),
            (
                component(
                    1984, **_ELECTING_MEMBER, citizenship="not_us_citizen"
                ),
                OPEN,
            ),
            (component(1984, **_ELECTING_MEMBER, **_ALIEN), NOT),
            # A student nurse whose work goes beyond the training.
            (component(2000, **_NURSE), OPEN),
            (
                component(
                    2000,
                    **{
                        **_NURSE,
                        "student_nurse_service": "training_incidental",
                    },
                ),
                NOT,
            ),
        ],
    )
    def test_the_status(self, made, expected):
        assert status(PLAIN.classify(made)) == expected

    @pytest.mark.parametrize(
        ("elected", "expected"),
        [(False, NOT), (True, OPEN), (UNKNOWN, OPEN)],
    )
    @pytest.mark.parametrize("polls", [True, False])
    def test_the_1968_election_leaves_a_fee_position_open(
        self, elected, expected, polls
    ):
        """410(a)(7)(F)(v) asks whether 411(c)(2)(E) treats the position as
        a business. For a nonresident alien, step 8 can't answer instead."""
        made = component(
            2000,
            **_FEES,
            **_ALIEN,
            election_work=polls,
            public_office_1968_exemption_election=elected,
        )
        assert status(PLAIN.classify(made)) == expected

    def test_an_unrecorded_fee_basis_settles_nothing_about_election_pay(self):
        """Fees take a nonresident alien's pay out, and other pay is wages."""
        made = component(2000, 5_000_00, **_POLLS, **_ALIEN)
        for fees, expected in ((True, NOT), (False, WAGE), (UNKNOWN, OPEN)):
            changed = made.with_facts({"public_office_fee_basis": fees})
            assert status(PLAIN.classify(changed)) == expected


class TestStepEight:
    """An established exclusion settles only that the pay isn't wages."""

    @pytest.mark.parametrize(
        ("facts", "missing"),
        [
            (_FOREIGN, "citizenship"),
            (_VENDOR, "age"),
            ({**_STATE, "section_218_coverage": "not_covered"}, None),
            ({"family_relationship": "spouse"}, "ministerial_service"),
            (
                {"family_relationship": "spouse"},
                "agricultural_share_arrangement",
            ),
        ],
    )
    def test_an_unknown_step_8_leaves_excluded_pay_open(self, facts, missing):
        made = component(1975, **facts)
        assert status(PLAIN.classify(made)) in (NOT, SELF)
        if missing is None:
            made = made.with_facts({"public_office_fee_basis": UNKNOWN})
        else:
            made = made.with_facts({missing: UNKNOWN})
        result = PLAIN.classify(made)
        assert status(result) == OPEN

    def test_every_established_exclusion_reports_step_8(self):
        """Noncovered always carries a reason from the rows of step 8."""
        seen = set()
        for made, expected in EXAMPLES:
            result = PLAIN.classify(made)
            if expected == NOT and made.remuneration_type.value == "wage":
                assert result.reasons[-1].clause.startswith("42 U.S.C. 411(")
                assert result.reasons[-1].exclusion_id is None
                seen.add(result.reasons[0].exclusion_id)
        assert len(seen) > 5

    def test_any_established_exclusion_settles_wages_beside_unknowns(self):
        """Another exclusion's unknown fact doesn't reopen the wages."""
        made = component(
            1975,
            **_STATE,
            employer_school_nexus=UNKNOWN,
            enrollment=UNKNOWN,
            tip_income=UNKNOWN,
        )
        assert status(PLAIN.classify(made)) == NOT


class TestLawOutsideTheExclusions:
    def test_uniformed_service_is_employment_despite_an_exclusion(self):
        """410(l) includes it notwithstanding 410(a)."""
        soldier = component(
            2000, **_FEDERAL, federal_service_kind="uniformed_active_duty"
        )
        assert status(PLAIN.classify(soldier)) == WAGE
        assert status(PLAIN.classify(component(2000, **_CADET))) == WAGE
        unsaid = component(2000, **{**_CADET, "federal_service_kind": UNKNOWN})
        result = PLAIN.classify(unsaid)
        assert status(result) == OPEN
        assert result.reasons[0].clause == "42 U.S.C. 410(l)"
        assert result.reasons[0].facts == ("federal_service_kind",)

    @pytest.mark.parametrize(
        ("year", "expected"), [(1975, OPEN), (1987, OPEN), (1988, WAGE)]
    )
    def test_inactive_duty_training(self, year, expected):
        """410(l)(1)(B) starts with 1988, and nothing says what was so."""
        made = component(
            year,
            **_FEDERAL,
            federal_service_kind="uniformed_inactive_training",
        )
        assert status(PLAIN.classify(made)) == expected

    @pytest.mark.parametrize("year", [1970, 2020])
    def test_a_volunteer_is_covered_despite_an_exclusion(self, year):
        """410(o). Work outside the United States stays unresolved."""
        volunteer = {**_CADET, "federal_service_kind": "peace_corps_volunteer"}
        assert status(PLAIN.classify(component(year, **volunteer))) == WAGE
        abroad = component(
            year, **volunteer, place_of_work="outside_united_states"
        )
        assert status(PLAIN.classify(abroad)) == OPEN

    def test_a_pay_limit_outlasts_every_clause(self):
        """The clauses define employment, and 409(a) defines wages."""
        tips = {"tip_income": True, "pay_form": "noncash"}
        for facts in (
            _CADET,
            {**_FEDERAL, "federal_service_kind": "uniformed_active_duty"},
            {**_STATE, "section_218_coverage": "covered"},
            {**_COUNCIL, "tribal_coverage_agreement": "in_effect"},
        ):
            assert status(PLAIN.classify(component(2020, **facts))) == WAGE
            made = component(2020, **facts, **tips)
            assert status(PLAIN.classify(made)) == NOT

    @pytest.mark.parametrize(
        ("year", "months", "agreement", "paid", "expected"),
        [
            (2020, UNKNOWN, "in_effect", False, WAGE),
            (2020, UNKNOWN, "none", False, NOT),
            (2010, UNKNOWN, "names_prior_period", True, WAGE),
            (2010, UNKNOWN, "names_prior_period", False, NOT),
            (2018, (11,), "in_effect", False, WAGE),
            # No agreement can be in effect before October 2018.
            (2018, (3,), "in_effect", False, OPEN),
            (2010, UNKNOWN, "in_effect", False, OPEN),
        ],
    )
    def test_a_tribal_agreement(self, year, months, agreement, paid, expected):
        """418a(a)(2) overrides the students' paragraph too."""
        made = component(
            year,
            months=months,
            **{
                **_COUNCIL,
                "tribal_coverage_agreement": agreement,
                "tribal_taxes_timely_paid": paid,
            },
        )
        assert status(PLAIN.classify(made)) == expected
        student = made.with_facts(_AT_SCHOOL)
        assert status(PLAIN.classify(student)) == expected

    def test_an_unrecorded_agreement(self):
        """It matters only for work that an agreement could include."""
        unsaid = {**_STATE, "section_218_coverage": UNKNOWN}
        student = component(1975, **unsaid, **_AT_SCHOOL)
        assert status(PLAIN.classify(student)) == OPEN
        # 418(c)(6)(D) keeps a minister's work out, so no agreement can
        # cover it.
        parish = component(1975, **unsaid, ministerial_service="minister")
        assert status(PLAIN.classify(parish)) == SELF

    def test_an_unrecorded_agreement_for_a_federal_worker(self):
        """418(b)(5) counts some federal workers as a State's, and the
        students' rows read the agreement for a State's own alone."""
        facts = {**_FEDERAL, **_AT_SCHOOL}
        for agreement, expected in (
            ("covered", WAGE),
            ("not_covered", NOT),
            (UNKNOWN, OPEN),
        ):
            made = component(1988, **facts, section_218_coverage=agreement)
            assert status(PLAIN.classify(made)) == expected

    def test_an_agreement_and_a_student_with_other_excluded_work(self):
        """Whether 418(c)(6)(D) means any work by a student isn't settled."""
        covered = {**_STATE, "section_218_coverage": "covered"}
        parish = {**covered, "ministerial_service": "minister"}
        result = PLAIN.classify(
            component(2000, **parish, enrollment="regularly_attending")
        )
        assert status(result) == OPEN
        assert result.reasons[0].code is ReasonCode.LAW_OPEN
        assert result.reasons[0].clause == "42 U.S.C. 418(a)(2)"
        # Work at the student's own school is a student's, whatever the visa.
        abroad = {
            "visa_status": "f1",
            "visa_purpose_service": True,
            "citizenship": "not_us_citizen",
            "nonresident_alien_status": "nonresident_alien",
        }
        made = component(2000, **covered, **_AT_SCHOOL, **abroad)
        assert status(PLAIN.classify(made)) == WAGE
        scholar = component(2000, **covered, **abroad)
        assert codes(PLAIN.classify(scholar)) == {ReasonCode.FACTS_CONTRADICT}

    @pytest.mark.parametrize("visa", ["f1", "j1", "m1", "q1"])
    def test_a_visa_exclusion_needs_work_in_the_united_states(self, visa):
        """410(a)(19): "temporarily present in the United States"."""
        facts = {
            "visa_status": visa,
            "visa_purpose_service": True,
            "citizenship": "not_us_citizen",
            "nonresident_alien_status": "nonresident_alien",
        }
        made = component(2000, **facts)
        assert status(PLAIN.classify(made)) == NOT
        for place in (
            "outside_united_states",
            "northern_mariana_islands",
            UNKNOWN,
        ):
            moved = made.with_facts({"place_of_work": place})
            result = PLAIN.classify(moved)
            assert status(result) == OPEN
        named = [
            reason.facts
            for reason in result.reasons
            if reason.exclusion_id == "student_exchange_visas"
        ]
        assert named == [("place_of_work",)]

    def test_a_distributor_and_a_clause_that_counts_the_service_in(self):
        """410(q) and 410(l) can't both have the last word."""
        soldier = component(
            2000,
            **_FEDERAL,
            federal_service_kind="uniformed_active_duty",
            newspaper_distributor_contract=True,
        )
        result = PLAIN.classify(soldier)
        assert codes(result) == {ReasonCode.FACTS_CONTRADICT}

    def test_a_transferred_employee_overrides_nothing_silently(self):
        """410(r) counts the service as employment too."""
        student = {
            "enrollment": "regularly_attending",
            "employer_school_nexus": "own_school",
            "statutory_student_service": True,
        }
        result = PLAIN.classify(component(2000, **_TRANSFER, **student))
        assert status(result) == OPEN
        assert result.reasons[0].clause == "42 U.S.C. 410(r)"

    @pytest.mark.parametrize(
        "value",
        [
            value
            for value in FACTS["mixed_work_in_job"].domain()
            if value != "one_kind"
        ],
    )
    def test_a_job_of_two_kinds_of_work_is_open(self, value):
        for made in (
            component(2000, mixed_work_in_job=value),
            component(1975, **_STATE, mixed_work_in_job=value),
            own_business(mixed_work_in_job=value),
        ):
            result = PLAIN.classify(made)
            assert status(result) == OPEN
            assert codes(result) == {ReasonCode.MIXED_WORK}
            assert result.reasons[0].clause == "42 U.S.C. 410(b)"

    @pytest.mark.parametrize(
        "facts",
        [
            {"nonresident_alien_status": "nonresident_alien"},
            {"visa_status": "f1"},
            {"federal_service_kind": "uniformed_active_duty"},
            {"direct_seller_contract": True},
            {"foreign_government_service": "direct"},
            {**_STATE, "family_relationship": "spouse"},
            {"religious_order_service": "unvowed"},
            {"federal_service_kind": "penal_inmate"},
            {"state_local_service_kind": "patient_or_inmate"},
            {"section_218_coverage": "covered"},
        ],
    )
    def test_facts_that_contradict_each_other_settle_nothing(self, facts):
        made = component(2000, **facts)
        assert PLAIN.contradictions(made)
        result = PLAIN.classify(made)
        assert status(result) == OPEN
        assert codes(result) == {ReasonCode.FACTS_CONTRADICT}
        assert not PLAIN.contradictions(component(2000))


class TestWorkThatIsCoveredOrNotDespiteTheExclusions:
    """Cases in which an exclusion's own words don't have the last word."""

    @pytest.mark.parametrize(
        "facts",
        [
            {
                "agricultural_service": "other_agricultural_labor",
                "temporary_farm_admission": "temporary_admission",
                "visa_status": "h2",
                "citizenship": "not_us_citizen",
                "nonresident_alien_status": "nonresident_alien",
            },
            {
                "student_nurse_service": "training_incidental",
                "enrollment": "regularly_attending",
            },
            {
                "enrollment": "regularly_attending",
                "employer_school_nexus": "own_school",
                "statutory_student_service": True,
            },
            {
                "college_club_service": "student_club",
                "enrollment": "regularly_attending",
            },
        ],
    )
    @pytest.mark.parametrize("year", [1970, 1990, 2020])
    def test_an_agreement_over_an_exclusion(self, facts, year):
        """418(a)(2) includes farm labor and a student's service."""
        made = component(
            year, **{**_STATE, "section_218_coverage": "covered"}, **facts
        )
        assert status(PLAIN.classify(made)) == WAGE

    @pytest.mark.parametrize(
        "facts",
        [
            {"ministerial_service": "minister"},
            {"newspaper_service_arrangement": "fixed_price_vendor"},
            {"state_local_service_kind": "patient_or_inmate"},
            {"state_local_service_kind": "unemployment_relief"},
            {"state_local_service_kind": "temporary_emergency"},
            {"covered_transportation_service": True},
        ],
    )
    @pytest.mark.parametrize("year", [1970, 1990, 2020])
    def test_an_agreement_and_work_that_it_must_leave_out(self, facts, year):
        """418(c)(6) keeps the work out, so the two facts contradict."""
        made = component(
            year, **{**_STATE, "section_218_coverage": "covered"}, **facts
        )
        result = PLAIN.classify(made)
        assert status(result) == OPEN
        assert codes(result) == {ReasonCode.FACTS_CONTRADICT}

    def test_an_election_worker_paid_only_by_fees(self):
        """410(a)(7)(F)(v) stands beside (iv), so the pay isn't wages."""
        polls = {**_POLLS, "public_office_fee_basis": True}
        for cents in (50_00, 5_000_00):
            assert status(PLAIN.classify(component(2020, cents, **polls))) == (
                SELF
            )
        alien = {
            "citizenship": "not_us_citizen",
            "nonresident_alien_status": "nonresident_alien",
        }
        made = component(2020, 5_000_00, **polls, **alien)
        assert status(PLAIN.classify(made)) == NOT
        unsaid = component(
            2020, 5_000_00, **{**polls, "public_office_fee_basis": UNKNOWN}
        )
        assert status(PLAIN.classify(unsaid)) == OPEN

    @pytest.mark.parametrize("year", [1975, 2020])
    def test_an_electing_orders_member_on_an_american_vessel(self, year):
        """410(a)(A)(ii) covers the vessel whatever the citizenship.

        Its other terms aren't recorded, so the wage stays unresolved.
        """
        member = {
            "ministerial_service": "order_duties",
            "religious_order_service": "vowed_active",
            "order_coverage_election": "in_effect",
            "citizenship": "not_us_citizen",
            "nonresident_alien_status": "nonresident_alien",
            "place_of_work": "outside_united_states",
        }
        aboard = component(year, **member, craft_service="american_craft")
        result = PLAIN.classify(aboard)
        assert status(result) == OPEN
        assert ReasonCode.EXCLUSION_ESTABLISHED not in codes(result)
        assert status(PLAIN.classify(component(year, **member))) == NOT
        unsaid = component(year, **member, craft_service=UNKNOWN)
        assert status(PLAIN.classify(unsaid)) == OPEN

    @pytest.mark.parametrize("year", [1980, 1990, 2020])
    @pytest.mark.parametrize("citizen", ["us_citizen", "not_us_citizen"])
    def test_pay_covered_only_by_another_countrys_system(self, year, citizen):
        """433(c)(1)(B)(i): under one system "but not under both"."""
        made = component(
            year,
            citizenship=citizen,
            social_security_agreement_coverage="foreign_laws_only",
        )
        assert status(PLAIN.classify(made)) == NOT
        unsaid = made.with_facts(
            {"social_security_agreement_coverage": UNKNOWN}
        )
        assert status(PLAIN.classify(unsaid)) == OPEN

    @pytest.mark.parametrize("year", [1970, 1980, 1985, 1990, 2020])
    def test_unpaid_leave_or_railroad_credit_in_a_uniformed_service(
        self, year
    ):
        """410(l)(1)(A) and (4)(A) leave both out of active duty."""
        made = component(
            year, **_FEDERAL, federal_service_kind="other_uniformed"
        )
        assert status(PLAIN.classify(made)) == OPEN


#: One INVENTED worker for each entry of ``LEFT_OPEN``.
OPEN_WORKERS = {
    "work_outside_the_united_states": (
        component(2020, place_of_work="outside_united_states"),
        component(
            2020,
            place_of_work="outside_united_states",
            craft_service="american_craft",
            citizenship="not_us_citizen",
        ),
        component(
            2020,
            **_FEDERAL,
            federal_service_kind="uniformed_active_duty",
            place_of_work="outside_united_states",
        ),
    ),
    "fishing_before_1989": (
        component(1985, fishing_catch_share_arrangement="meets_former_test"),
    ),
    "legislative_staff": (
        component(
            2020,
            **_FEDERAL,
            federal_service_kind="legislative_employee",
            federal_pre1984_link="continuous_since_1983",
        ),
    ),
    "sect_exemption_1986_to_1989": tuple(
        own_business(year, sect_exemption_1402g=True)
        for year in range(1986, 1990)
    ),
    "electing_church_and_electing_order": (
        component(
            2020,
            ministerial_service="order_duties",
            religious_order_service="vowed_active",
            order_coverage_election="in_effect",
            electing_church_service="electing_church_ministry",
        ),
    ),
}


class TestLeftOpen:
    def test_each_listed_kind_of_work_is_left_open(self):
        """The list names work that the law settles and this doesn't."""
        assert OPEN_WORKERS.keys() == LEFT_OPEN.keys()
        for name, workers in OPEN_WORKERS.items():
            entry = LEFT_OPEN[name]
            assert entry.work and entry.clause and entry.why
            for made in workers:
                result = PLAIN.classify(made)
                assert status(result) == OPEN, name
                assert ReasonCode.FACTS_CONTRADICT not in codes(result), name

    def test_the_years_beside_them_are_settled(self):
        boat = {"fishing_catch_share_arrangement": "meets_former_test"}
        assert status(PLAIN.classify(component(1989, **boat))) == SELF
        for year in (1983, 1990):
            sect = own_business(year, sect_exemption_1402g=True)
            assert status(PLAIN.classify(sect)) == NOT


class TestUnrecordedMix:
    """A record that doesn't say whether the job mixed two kinds of work."""

    def test_the_status_stands_and_says_what_it_rests_on(self):
        for made, expected in EXAMPLES:
            known = PLAIN.classify(made)
            unsaid = PLAIN.classify(
                made.with_facts({"mixed_work_in_job": UNKNOWN})
            )
            assert unsaid.numerators == known.numerators
            assert ReasonCode.MIX_OF_WORK_NOT_RECORDED not in codes(known)
            sure = known.covered_in_any_case_cents
            assert unsaid.covered_in_any_case_cents == sure
            rests = expected != OPEN or sure > 0
            assert unsaid.reasons[: len(known.reasons)] == known.reasons
            assert len(unsaid.reasons) == len(known.reasons) + rests
            if rests:
                last = unsaid.reasons[-1]
                assert last.code is ReasonCode.MIX_OF_WORK_NOT_RECORDED
                assert last.facts == ("mixed_work_in_job",)

    def test_the_count(self):
        unsaid = {"mixed_work_in_job": UNKNOWN}
        results = [
            PLAIN.classify(made)
            for made in (
                component(2000),
                component(2000, **unsaid),
                own_business(2000, **unsaid),
                # Unresolved, so nothing rests on the reading.
                component(2000, **unsaid, railroad_covered_service=UNKNOWN),
                component(2000, mixed_work_in_job="split_not_recorded"),
            )
        ]
        assert unrecorded_mix(results) == UnrecordedMix(
            results=5, settled=3, resting=2
        )
        assert unrecorded_mix(iter(())) == UnrecordedMix(
            results=0, settled=0, resting=0
        )

    def test_a_prior_s_result_carries_it_too(self):
        made = component(2000, **UNSAID, mixed_work_in_job=UNKNOWN)
        result = classifier(prior(included=("state_local",))).classify(made)
        assert ReasonCode.PRIOR_APPLIED in codes(result)
        assert unrecorded_mix([result]).resting == 1


class TestSureAmount:
    @pytest.mark.parametrize(
        ("made", "sure"),
        [
            (
                component(1975, 1_000_00, work_setting="other_nonbusiness"),
                850_00,
            ),
            (component(1975, 200_00, work_setting="other_nonbusiness"), 50_00),
            (component(1975, 199_99, work_setting="other_nonbusiness"), 0),
            # Three short quarters can each hold $95.08 of domestic pay.
            (component(1980, 1_000_00, **_HOME), 714_76),
            (component(1980, 380_32, **_HOME), 95_08),
            (component(1980, 380_31, **_HOME), 0),
            (component(1980, 1_000_00, **_HOME, single=False), 0),
            (component(1980, 1_000_00, **_HOME, age=UNKNOWN), 714_76),
            (component(2000, 1_000_00, tip_income=True), 780_00),
            (component(2000, 240_00, tip_income=True), 20_00),
            (component(2000, 239_99, tip_income=True), 0),
            # Another question is open too.
            (component(1980, 1_000_00, **_HOME, tip_income=UNKNOWN), 0),
            (
                component(
                    1980, 1_000_00, **_HOME, railroad_covered_service=UNKNOWN
                ),
                0,
            ),
            (component(1980, 1_000_00, **_HOME, place_of_work=UNKNOWN), 0),
            (component(1980, 1_000_00, **_HOME, employee_status=UNKNOWN), 0),
            (component(1980, 1_000_00, **_HOME, pay_form=UNKNOWN), 0),
        ],
    )
    def test_the_amount_covered_in_any_case(self, made, sure):
        result = PLAIN.classify(made)
        assert status(result) == OPEN
        assert result.covered_in_any_case_cents == sure

    def test_a_settled_component_has_none(self):
        for made, expected in EXAMPLES:
            if expected != OPEN:
                assert PLAIN.classify(made).covered_in_any_case_cents == 0


# --- Properties ---------------------------------------------------------


def assignments(names, values):
    for picked in itertools.product(*(values[n] for n in names)):
        yield dict(zip(names, picked, strict=True))


#: Small sets of facts, each with a year, an amount and the facts recorded
#: beside them. Every value listed is tried, and so is ``UNKNOWN``.
SMALL_SETS = {
    "state": (
        (1975, 1991, 2000),
        20_000_00,
        {},
        {
            "government_level": ("private", "state", "guam"),
            "section_218_coverage": ("covered", "not_covered"),
            "public_retirement_system_participation": (
                "qualified_member",
                "not_qualified_member",
            ),
            "public_office_fee_basis": (True, False),
        },
    ),
    "polls": (
        (1975, 1985, 1991, 2000),
        900_00,
        {"government_level": "local"},
        {
            "election_work": (True, False),
            "section_218_coverage": ("covered", "not_covered"),
            "public_retirement_system_participation": (
                "qualified_member",
                "not_qualified_member",
            ),
            "election_worker_agreement_term": (
                "no_exclusion",
                "statutory_amount",
                "lower_amount",
            ),
        },
    ),
    "federal": (
        (1975, 1984, 1990),
        20_000_00,
        {"government_level": "federal"},
        {
            "federal_service_kind": (
                "uniformed_active_duty",
                "legislative_employee",
                "other_civilian",
            ),
            "federal_retirement_coverage": ("established_by_law", "none"),
            "federal_pre1984_link": (
                "continuous_since_1983",
                "annuitant_with_offset_waiver",
                "first_hired_after_1983",
            ),
            "enrollment": ("regularly_attending", "not_enrolled"),
        },
    ),
    "foreign": (
        (1975, 2000),
        20_000_00,
        {
            "government_level": "foreign_government",
            "american_employer": False,
        },
        {
            "foreign_government_service": (
                "direct",
                "other_instrumentality",
                "none",
            ),
            "citizenship": ("us_citizen", "not_us_citizen"),
            "place_of_work": (
                "united_states",
                "northern_mariana_islands",
                "outside_united_states",
            ),
            "nonresident_alien_status": (
                "nonresident_alien",
                "not_nonresident_alien",
            ),
        },
    ),
    "international": (
        (1980, 2000),
        20_000_00,
        {
            "government_level": "international_organization",
            "enrollment": "regularly_attending",
            "statutory_student_service": True,
        },
        {
            "international_organization_service": (
                "designated",
                "not_designated",
            ),
            "citizenship": ("us_citizen", "not_us_citizen"),
            "transferred_under_section_3582": (True, False),
            "employer_school_nexus": ("own_school", "none"),
        },
    ),
    "clergy": (
        (1970, 1983, 2000),
        20_000_00,
        {},
        {
            "ministerial_service": (
                "government_chaplain",
                "minister",
                "order_duties",
                "christian_science_practitioner",
                "none",
            ),
            "minister_exemption_1402e": ("in_effect", "none"),
            "religious_order_service": ("vowed_active", "unvowed", "none"),
            "order_coverage_election": ("in_effect", "none"),
        },
    ),
    "church": (
        (1980, 1985, 1987, 2000),
        20_000_00,
        {"industry": "religious_organizations"},
        {
            "electing_church_service": (
                "electing_church",
                "electing_church_ministry",
                "unrelated_business",
                "none",
            ),
            "sect_exemption_1402g": (True, False),
            "ministerial_service": ("minister", "none"),
        },
    ),
    "family": (
        (1975, 1990),
        20_000_00,
        {},
        {
            "family_relationship": ("child", "spouse", "parent", "none"),
            "age": (17, 18, 20, 21, 40),
            "work_setting": ("employer_business", "private_home_domestic"),
            "incorporation": ("corporation", "not_corporation"),
        },
    ),
    "newspapers": (
        (1975, 1990, 2000),
        20_000_00,
        {},
        {
            "newspaper_service_arrangement": (
                "delivery",
                "fixed_price_vendor",
                "none",
            ),
            "age": (17, 18, 40),
            "newspaper_distributor_contract": (True, False),
            "employee_status": ("employee", "not_employee"),
        },
    ),
    "direct_sellers": (
        (1980, 1990),
        20_000_00,
        {},
        {
            "direct_seller_contract": (True, False),
            "employee_status": ("employee", "not_employee"),
            "age": (17, 40),
            "newspaper_service_arrangement": ("delivery", "none"),
        },
    ),
    "home": (
        (1980, 1994, 2000),
        1_500_00,
        {},
        {
            "work_setting": (
                "private_home_domestic",
                "farm_home_domestic",
                "employer_business",
            ),
            "pay_form": ("cash", "noncash"),
            "age": (17, 40),
            "domestic_principal_occupation": (True, False),
        },
    ),
    "farm": (
        (1980, 1990, 2000),
        120_00,
        {},
        {
            "agricultural_service": (
                "seasonal_hand_harvest",
                "other_agricultural_labor",
                "none",
            ),
            "pay_form": ("cash", "cash_equivalent_transfer", "noncash"),
            "days_of_agricultural_work": (19, 20),
            "farm_employer_payroll_cents": (2_499_99, 2_500_00),
        },
    ),
    "nonprofit": (
        (1975, 1980, 2000),
        70_00,
        {},
        {
            "employer_exempt_status": (
                "section_501c3",
                "section_401a_trust",
                "section_521_cooperative",
                "not_exempt",
            ),
            "nonprofit_coverage_waiver": (
                "actual_certificate",
                "deemed_certificate",
                "none",
            ),
            "nonprofit_employee_concurrence": (
                "reached",
                "unlisted_hire_before_filing",
            ),
        },
    ),
    "boats": (
        (1980, 1990, 2000),
        20_000_00,
        {},
        {
            "fishing_catch_share_arrangement": (
                "meets_former_test",
                "meets_current_test_only",
                "none",
            ),
            "payor_treated_as_fica": (True, False),
            "family_relationship": ("child", "none"),
            "age": (17, 40),
        },
    ),
    "ships": (
        (1980, 2000),
        20_000_00,
        {},
        {
            "craft_service": ("foreign_craft_outside", "none"),
            "citizenship": ("us_citizen", "not_us_citizen"),
            "american_employer": (True, False),
            "place_of_work": ("united_states", "outside_united_states"),
        },
    ),
    "visas": (
        (1980, 1988, 2000),
        20_000_00,
        {},
        {
            "visa_status": ("f1", "m1", "q1", "h2", "not_nonimmigrant"),
            "nonresident_alien_status": (
                "nonresident_alien",
                "not_nonresident_alien",
            ),
            "visa_purpose_service": (True, False),
            "citizenship": ("us_citizen", "not_us_citizen"),
            "place_of_work": ("united_states", "outside_united_states"),
        },
    ),
    "agreements": (
        (1975, 2000),
        20_000_00,
        {"government_level": "state"},
        {
            "section_218_coverage": ("covered", "not_covered"),
            "agricultural_service": ("other_agricultural_labor", "none"),
            "temporary_farm_admission": ("temporary_admission", "neither"),
            "ministerial_service": ("minister", "none"),
            "enrollment": ("regularly_attending", "not_enrolled"),
            "student_nurse_service": ("training_incidental", "none"),
        },
    ),
    "fees": (
        (1980, 1991, 2000),
        50_00,
        {"government_level": "local"},
        {
            "election_work": (True, False),
            "public_office_fee_basis": (True, False),
            "public_office_1968_exemption_election": (True, False),
            "section_218_coverage": ("covered", "not_covered"),
            "public_retirement_system_participation": (
                "qualified_member",
                "not_qualified_member",
            ),
        },
    ),
    "uniformed": (
        (1975, 1987, 2000),
        20_000_00,
        {"government_level": "federal", "statutory_student_service": True},
        {
            "federal_service_kind": (
                "uniformed_active_duty",
                "uniformed_inactive_training",
                "other_uniformed",
                "peace_corps_volunteer",
                "other_civilian",
            ),
            "federal_retirement_coverage": ("established_by_law", "none"),
            "enrollment": ("regularly_attending", "not_enrolled"),
            "employer_school_nexus": ("own_school", "none"),
        },
    ),
    "council": (
        (2010, 2018, 2020),
        20_000_00,
        {"government_level": "tribal"},
        {
            "tribal_council_service": ("member", "none"),
            "tribal_federal_recognition": (True, False),
            "tribal_coverage_agreement": (
                "in_effect",
                "names_prior_period",
                "none",
            ),
            "tribal_taxes_timely_paid": (True, False),
            "tip_income": (True, False),
        },
    ),
    "another_country": (
        (1976, 1977, 1980, 2000),
        20_000_00,
        {},
        {
            "social_security_agreement_coverage": (
                "foreign_laws_only",
                "united_states_coverage",
                "none",
            ),
            "government_level": ("private", "state"),
            "section_218_coverage": ("covered", "not_covered"),
            "citizenship": ("us_citizen", "not_us_citizen"),
            "nonresident_alien_status": (
                "nonresident_alien",
                "not_nonresident_alien",
            ),
        },
    ),
    "fishing_rights": (
        (1980, 2000),
        20_000_00,
        {},
        {
            "fishing_rights_income": (
                "exempt",
                "exempt_but_for_de_minimis",
                "none",
            ),
            "fishing_catch_share_arrangement": ("meets_former_test", "none"),
            "trade_or_business": ("own_business", "neither"),
        },
    ),
    "orders_at_sea": (
        (1980, 2000),
        20_000_00,
        {
            "ministerial_service": "order_duties",
            "nonresident_alien_status": "nonresident_alien",
        },
        {
            "religious_order_service": ("vowed_active", "unvowed"),
            "order_coverage_election": ("in_effect", "none"),
            "place_of_work": ("united_states", "outside_united_states"),
            "craft_service": (
                "american_craft",
                "foreign_craft_outside",
                "none",
            ),
            "citizenship": ("us_citizen", "not_us_citizen"),
        },
    ),
    "employers": (
        (1980, 2000),
        20_000_00,
        {},
        {
            "government_level": ("private", "state", "federal", "tribal"),
            "federal_service_kind": ("penal_inmate", "other_civilian"),
            "state_local_service_kind": ("patient_or_inmate", "other"),
            "public_retirement_system_participation": (
                "qualified_member",
                "not_qualified_member",
            ),
            "section_218_coverage": ("covered", "not_covered"),
        },
    ),
}


#: The sets that hold a fact which step 8 asks of any self-employment.
STEP_8_SETS = {
    "agreements",
    "another_country",
    "church",
    "clergy",
    "direct_sellers",
    "fees",
    "fishing_rights",
    "foreign",
    "newspapers",
    "visas",
}


def small_component(kind, year, cents, base, single, months, facts):
    given_status = "employee" if kind == "wage" else "not_employee"
    return component(
        year,
        cents,
        kind=kind,
        single=single,
        months=months,
        **{"employee_status": given_status, **base, **facts},
    )


def contradictory(result):
    """Whether the recorded facts can't all be true."""
    first = result.reasons[0]
    return first.code is ReasonCode.FACTS_CONTRADICT and first.facts != (
        "employee_status",
    )


class TestSoundness:
    @pytest.mark.parametrize("kind", ["wage", "self_employment"])
    @pytest.mark.parametrize("name", SMALL_SETS)
    def test_a_status_is_the_status_of_every_filling(self, name, kind):
        """Every way of filling the unknown facts gives the same status.

        Fillings that contradict a recorded fact are left out. Unknown
        months are filled with each side of a change, and the employers
        with one or several.
        """
        years, cents, base, choices = SMALL_SETS[name]
        names = sorted(choices)
        every = {n: (*choices[n], UNKNOWN) for n in names}
        settled = open_cases = 0
        for year in years:
            for single, months in (
                (True, (3,)),
                (True, UNKNOWN),
                (UNKNOWN, (11,)),
            ):
                known = {}
                for whole in ((True, False) if single is UNKNOWN else (True,)):
                    spans = (
                        ((2,), (6,), (11,), (12,), (2, 11))
                        if months is UNKNOWN
                        else (months,)
                    )
                    for span in spans:
                        for facts in assignments(names, choices):
                            made = small_component(
                                kind, year, cents, base, whole, span, facts
                            )
                            result = PLAIN.classify(made)
                            if contradictory(result):
                                continue
                            known.setdefault(
                                tuple(facts[n] for n in names), set()
                            ).add(status(result))
                for facts in assignments(names, every):
                    made = small_component(
                        kind, year, cents, base, single, months, facts
                    )
                    result = PLAIN.classify(made)
                    if contradictory(result):
                        continue
                    answer = status(result)
                    if answer == OPEN:
                        open_cases += 1
                        continue
                    settled += 1
                    filled = [
                        found
                        for picked, found in known.items()
                        if all(
                            facts[n] in (UNKNOWN, value)
                            for n, value in zip(names, picked, strict=True)
                        )
                    ]
                    assert filled, (year, facts)
                    assert set().union(*filled) == {answer}, (year, facts)
        assert settled
        # Work that isn't an employee's turns on step 8's facts alone.
        assert bool(open_cases) is (kind == "wage" or name in STEP_8_SETS)


#: Facts that rules, clauses or contradictions join, to be drawn together.
JOINED = (
    (
        "government_level",
        "section_218_coverage",
        "state_local_service_kind",
        "public_retirement_system_participation",
        "election_work",
        "public_office_fee_basis",
        "federal_service_kind",
        "agricultural_service",
    ),
    (
        "ministerial_service",
        "religious_order_service",
        "order_coverage_election",
        "craft_service",
        "place_of_work",
        "nonresident_alien_status",
        "citizenship",
        "electing_church_service",
    ),
    (
        "enrollment",
        "employer_school_nexus",
        "statutory_student_service",
        "student_nurse_service",
        "visa_status",
        "visa_purpose_service",
        "place_of_work",
        "section_218_coverage",
        "government_level",
    ),
    (
        "tribal_council_service",
        "tribal_coverage_agreement",
        "tribal_taxes_timely_paid",
        "tribal_federal_recognition",
        "government_level",
        "social_security_agreement_coverage",
    ),
    (
        "international_organization_service",
        "transferred_under_section_3582",
        "government_level",
        "ministerial_service",
        "fishing_rights_income",
        "work_setting",
        "pay_form",
    ),
)


@st.composite
def partly_recorded(draw):
    """A worker with some joined facts drawn, and one or two not recorded."""
    names = draw(st.sampled_from(JOINED))
    facts = {
        name: draw(st.sampled_from(FACTS[name].domain()))
        for name in names
        if draw(st.booleans())
    }
    unknown = draw(
        st.lists(st.sampled_from(names), min_size=1, max_size=2, unique=True)
    )
    made = component(
        draw(st.sampled_from([1976, 1980, 1985, 1991, 1994, 2000, 2020])),
        draw(st.sampled_from([24_00, 130_00, 900_00, 20_000_00])),
        months=draw(st.sampled_from([(3,), (11,)])),
        **{**facts, **dict.fromkeys(unknown, UNKNOWN)},
    )
    return made, unknown


def random_facts(draw):
    """Any recorded values, a few of them unknown."""
    facts = dict(ORDINARY)
    changed = draw(
        st.lists(st.sampled_from(sorted(FACTS)), max_size=5, unique=True)
    )
    for name in changed:
        spec = FACTS[name]
        if spec.kind is FactKind.WHOLE_NUMBER:
            numbers = {"age": (15, 18, 40)}.get(name, (0, 20, 2_500_00))
            values = [n for n in numbers if n <= spec.maximum]
        else:
            values = spec.domain()
        facts[name] = draw(st.sampled_from([*values, UNKNOWN]))
    return facts


@st.composite
def components(draw):
    kind = draw(st.sampled_from(["wage", "self_employment"]))
    facts = random_facts(draw)
    return EarningsComponent(
        component_id="INVENTED-2",
        income_year=draw(st.integers(1968, 2026)),
        remuneration_type=kind,
        amount_cents=draw(
            st.sampled_from([0, 40_00, 99_99, 150_00, 700_00, 20_000_00])
        ),
        single_employer=draw(st.sampled_from([True, False, UNKNOWN])),
        job_months=draw(st.sampled_from([UNKNOWN, (1, 2), (4,), (7,), (12,)])),
        facts=facts,
    )


def prior(noncovered=PROBABILITY_DENOMINATOR // 4, *, included, **changes):
    """An INVENTED prior for State workers. It includes these exclusions."""
    fields = {
        "prior_id": "INVENTED-prior",
        "source_id": "INVENTED source",
        "role": SourceRole.PRIOR,
        "first_year": 1968,
        "last_year": 2026,
        "cell": {"government_level": "state"},
        "noncovered_numerator": noncovered,
        "scope": {
            name: (
                PriorScope.INCLUDED
                if name in included
                else PriorScope.NOT_INCLUDED
            )
            for name in EXCLUSIONS
        },
    }
    return NoncoveragePrior(**{**fields, **changes})


UNSAID = {
    **_STATE,
    "section_218_coverage": UNKNOWN,
    "public_retirement_system_participation": UNKNOWN,
}


class TestProperties:
    @settings(max_examples=300, deadline=None)
    @given(partly_recorded())
    def test_no_filling_of_joined_facts_changes_a_status(self, case):
        """Some filling is possible, and all that are give the status."""
        made, unknown = case
        result = PLAIN.classify(made)
        if contradictory(result) or status(result) == OPEN:
            return
        found = set()
        for values in itertools.product(*(FACTS[n].domain() for n in unknown)):
            filled = PLAIN.classify(
                made.with_facts(dict(zip(unknown, values, strict=True)))
            )
            if not contradictory(filled):
                found.add(status(filled))
        assert found == {status(result)}

    @settings(max_examples=150, deadline=None)
    @given(components(), st.randoms(use_true_random=False))
    def test_the_order_of_the_steps_changes_only_the_reasons_order(
        self, made, shuffler
    ):
        order = list(EXCLUSIONS)
        shuffler.shuffle(order)
        usual = PLAIN.classify(made)
        other = PLAIN.classify(made, order)
        assert other.numerators == usual.numerators
        assert other.covered_in_any_case_cents == (
            usual.covered_in_any_case_cents
        )
        assert set(other.reasons) == set(usual.reasons)

    @settings(max_examples=200, deadline=None)
    @given(components())
    def test_every_result_has_a_reason_that_fits_it(self, made):
        """Nothing raises, and a wage is covered only with nothing open."""
        result = PLAIN.classify(made)
        answer = status(result)
        assert (answer == OPEN) is bool(codes(result) & UNRESOLVED_REASONS)
        if answer == WAGE:
            standings = {f.standing for f in PLAIN.findings(made).values()}
            assert standings == {Standing.RULED_OUT}
            assert made.fact("employee_status") == "employee"
            assert made.fact("place_of_work") in ("united_states", "guam")
        if result.covered_in_any_case_cents:
            assert ReasonCode.QUARTERLY_PAY_UNKNOWN in codes(result)
            assert len(result.reasons) == 1

    @settings(max_examples=100, deadline=None)
    @given(components())
    def test_the_two_readings_of_rare_exclusions_agree_today(self, made):
        """The registry cites no bound, so nothing can be set aside."""
        rule = RareExclusionRule.negligible(Fraction(1, 2))
        assert classifier(rule=rule).classify(made) == PLAIN.classify(made)

    @settings(max_examples=60, deadline=None)
    @given(
        st.integers(0, PROBABILITY_DENOMINATOR),
        st.integers(0, PROBABILITY_DENOMINATOR),
        st.sampled_from(
            [
                {},
                {"public_office_fee_basis": UNKNOWN},
                {"public_office_fee_basis": True},
                {"railroad_covered_service": UNKNOWN},
                {"section_218_coverage": "not_covered"},
            ]
        ),
        st.sampled_from([1975, 1991, 2000]),
    )
    def test_more_noncoverage_never_raises_coverage(
        self, one, two, facts, year
    ):
        made = component(year, **{**UNSAID, **facts})
        low, high = (
            classifier(prior(n, included=("state_local",))).classify(made)
            for n in sorted((one, two))
        )

        def covered(result):
            n = result.numerators
            return n.covered_wage + n.covered_self_employment

        assert covered(high) <= covered(low)
        assert high.numerators.covered_wage <= low.numerators.covered_wage

    def test_the_result_never_depends_on_an_earlier_call(self):
        rng = random.Random(7)
        made = [case for case, _ in EXAMPLES]
        first = [PLAIN.classify(case) for case in made]
        shuffled = list(range(len(made)))
        rng.shuffle(shuffled)
        for i in shuffled:
            assert classifier().classify(made[i]) == first[i]


class TestPriors:
    P = PROBABILITY_DENOMINATOR // 4

    def classify(self, made, **changes):
        changes = {"included": ("state_local",), **changes}
        return classifier(prior(self.P, **changes)).classify(made)

    def test_a_prior_stands_in_for_the_missing_facts(self):
        result = self.classify(component(2000, **UNSAID))
        numbers = result.numerators
        assert numbers.noncovered == self.P
        assert numbers.covered_wage == PROBABILITY_DENOMINATOR - self.P
        assert ReasonCode.PRIOR_APPLIED in codes(result)

    def test_its_noncovered_share_goes_where_step_8_sends_it(self):
        made = component(1975, **UNSAID)
        fees = made.with_facts({"public_office_fee_basis": True})
        # Without an agreement the fees are covered; with one they aren't.
        assert self.classify(fees).numerators.noncovered == 0
        unsaid = made.with_facts({"public_office_fee_basis": UNKNOWN})
        result = self.classify(unsaid)
        assert result.numerators.noncovered == 0
        assert result.numerators.unresolved == self.P
        assert ReasonCode.SELF_EMPLOYMENT_FACTS_MISSING in codes(result)

    @pytest.mark.parametrize(
        "eighth",
        [
            None,
            CoverageStatus.NONCOVERED,
            CoverageStatus.COVERED_SELF_EMPLOYMENT,
        ],
    )
    def test_its_share_is_noncovered_only_if_step_8_says_so(self, eighth):
        """Excluded pay that step 8 would cover, or can't settle, isn't
        noncovered. The facts of one worker rarely show it, since a case of
        411(c)(2) that holds mostly settles the exclusion, so step 8's
        answer is given here."""
        code = ReasonCode.SELF_EMPLOYMENT_FACTS_MISSING
        answer = coverage_classifier._SelfEmployment(
            eighth, (Reason(code=code),)
        )
        with mock.patch.object(
            coverage_classifier, "_self_employment", return_value=answer
        ):
            numbers = self.classify(component(2000, **UNSAID)).numerators
        out = eighth is CoverageStatus.NONCOVERED
        assert numbers.noncovered == (self.P if out else 0)
        assert numbers.unresolved == (0 if out else self.P)
        assert numbers.covered_self_employment == 0

    def test_a_prior_that_includes_a_ruled_out_exclusion_isnt_used(self):
        """Its share counts workers whom the exclusion takes out."""
        both = ("state_local", "railroad")
        made = component(2000, **UNSAID)
        result = self.classify(made, included=both)
        assert status(result) == OPEN
        code = ReasonCode.PRIOR_INCLUDES_RULED_OUT
        assert [
            reason.exclusion_id
            for reason in result.reasons
            if reason.code is code
        ] == ["railroad"]
        unsaid = made.with_facts({"railroad_covered_service": UNKNOWN})
        assert code not in codes(self.classify(unsaid, included=both))
        # So is an exclusion that a clause sets aside.
        soldier = {
            **_CADET,
            "enrollment": UNKNOWN,
            "tip_income": UNKNOWN,
            "occupation": "armed_forces",
        }
        cell = {"government_level": "federal"}
        for included, applied in (
            (("tips_pay",), True),
            (("tips_pay", "students"), False),
        ):
            result = self.classify(
                component(2000, **soldier), included=included, cell=cell
            )
            assert (ReasonCode.PRIOR_APPLIED in codes(result)) is applied
            assert (code in codes(result)) is not applied

    def test_a_clause_that_may_apply_keeps_its_share_open(self):
        """An agreement would cover a student whom the prior counts as
        excluded, so the share isn't known to be noncovered."""
        student = {**_AT_SCHOOL, "statutory_student_service": UNKNOWN}
        for agreement, clauses in (
            ("not_covered", False),
            (UNKNOWN, True),
        ):
            made = component(
                1975,
                **{**_FEDERAL, "federal_retirement_coverage": "none"},
                **student,
                section_218_coverage=agreement,
            )
            result = self.classify(
                made,
                included=("students",),
                cell={"government_level": "federal"},
            )
            assert ReasonCode.PRIOR_APPLIED in codes(result)
            assert (result.numerators.noncovered == 0) is clauses

    def test_an_established_exclusion_or_a_settled_wage_uses_no_prior(self):
        out = component(1975, **_STATE)
        assert status(self.classify(out)) == NOT
        covered = component(1975, **_STATE, section_218_coverage="covered")
        assert status(self.classify(covered)) == WAGE
        for made in (out, covered):
            assert ReasonCode.PRIOR_APPLIED not in codes(self.classify(made))

    def test_another_open_exclusion_blocks_the_prior(self):
        made = component(2000, **UNSAID, railroad_covered_service=UNKNOWN)
        for scope in (PriorScope.NOT_INCLUDED, PriorScope.NOT_STATED):
            scopes = {**prior(included=("state_local",)).scope}
            scopes["railroad"] = scope
            result = self.classify(made, scope=scopes)
            assert status(result) == OPEN
            stated = scope is PriorScope.NOT_INCLUDED
            assert stated is (
                ReasonCode.PRIOR_SCOPE_NOT_STATED not in codes(result)
            )
        both = self.classify(made, included=("state_local", "railroad"))
        assert both.numerators.noncovered == self.P

    def test_a_question_of_law_is_no_priors_to_answer(self):
        made = component(2000, government_level="guam")
        changes = {
            "included": ("dc_territories",),
            "cell": {"government_level": "guam"},
        }
        result = self.classify(made, **changes)
        assert status(result) == OPEN
        assert codes(result) == {ReasonCode.LAW_OPEN}

    @pytest.mark.parametrize(
        ("made", "included"),
        [
            (component(1991, **_STATE), "state_local"),
            (component(1980, 1_000_00, **_STATE, **_HOME), "domestic_pay"),
        ],
    )
    def test_a_midyear_change_or_a_quarterly_limit_stays_open(
        self, made, included
    ):
        result = self.classify(
            (
                made.with_facts({"section_218_coverage": "not_covered"})
                if included == "state_local"
                else made.with_facts({"section_218_coverage": "covered"})
            ),
            included=(included,),
        )
        assert status(result) == OPEN

    def test_a_blocked_component_consults_no_prior(self):
        made = component(2000, **UNSAID, place_of_work=UNKNOWN)
        outside = {"first_year": 1970, "last_year": 1980}
        assert status(self.classify(made, **outside)) == OPEN

    def test_a_prior_needed_outside_its_years_is_an_error(self):
        outside = {"first_year": 1970, "last_year": 1980}
        with pytest.raises(PriorYearError):
            self.classify(component(2000, **UNSAID), **outside)
        settled = component(2000, **_STATE)
        assert status(self.classify(settled, **outside)) == WAGE

    def test_a_prior_from_a_check_is_an_error(self):
        with pytest.raises(PriorRoleError):
            prior(included=("state_local",), role=SourceRole.CHECK)


class TestRareExclusions:
    def bounded(self, exclusion_id):
        """The registry with an INVENTED bound of 1 in 1,000."""
        citation = next(iter(EXCLUSION_TABLE.values())).citations[0]
        rare = {
            "negligible_candidate": {
                "population": "all invented wage workers",
                "bound": "0.001",
                "citation": citation.to_dict(),
            },
            "searches": (),
            "strict": "unresolved",
        }
        return replace(
            REGISTRY,
            rules=tuple(
                (
                    replace(rule, rare_exclusion=rare)
                    if rule.family in EXCLUSIONS[exclusion_id].families
                    else rule
                )
                for rule in REGISTRY.rules
            ),
        )

    def test_a_bound_below_the_threshold_covers_the_wage_and_says_so(self):
        registry = self.bounded("railroad")
        rule = RareExclusionRule.negligible(Fraction(1, 100))
        made = component(2000, railroad_covered_service=UNKNOWN)
        strict = classifier(registry=registry).classify(made)
        assert status(strict) == OPEN
        result = classifier(registry=registry, rule=rule).classify(made)
        assert status(result) == WAGE
        marked = [
            reason.exclusion_id
            for reason in result.reasons
            if reason.code is ReasonCode.EXCLUSION_NEGLIGIBLE
        ]
        assert marked == ["railroad"]

    def test_a_prior_may_include_an_exclusion_that_the_rule_sets_aside(self):
        """The facts don't rule it out, so the prior still fits."""
        made = component(2000, **UNSAID, railroad_covered_service=UNKNOWN)
        result = classifier(
            prior(included=("state_local", "railroad")),
            registry=self.bounded("railroad"),
            rule=RareExclusionRule.negligible(Fraction(1, 100)),
        ).classify(made)
        assert ReasonCode.PRIOR_APPLIED in codes(result)
        assert ReasonCode.PRIOR_INCLUDES_RULED_OUT not in codes(result)

    def test_an_exclusion_set_aside_doesnt_return_in_step_8(self):
        registry = self.bounded("share_farmers")
        rule = RareExclusionRule.negligible(Fraction(1, 100))
        made = component(
            1975, **_STATE, agricultural_share_arrangement=UNKNOWN
        )
        assert status(classifier(registry=registry).classify(made)) == OPEN
        result = classifier(registry=registry, rule=rule).classify(made)
        assert status(result) == NOT
        assert ReasonCode.EXCLUSION_NEGLIGIBLE in codes(result)


class TestInputs:
    def test_nothing_has_a_default(self):
        parameters = inspect.signature(classify_component).parameters
        assert all(p.default is p.empty for p in parameters.values())
        fields = inspect.signature(CoverageClassifier).parameters
        assert all(p.default is p.empty for p in fields.values())

    def test_the_function_and_the_class_agree(self):
        for made, _ in EXAMPLES[:5]:
            assert PLAIN.classify(made) == classify_component(
                made,
                registry=REGISTRY,
                exclusion_table=EXCLUSION_TABLE,
                settings=PLAIN.settings,
            )

    def test_the_table_is_an_input(self):
        made = component(2000, foreign_government_service=UNKNOWN)
        assert status(PLAIN.classify(made)) == WAGE
        assert status(classifier(table={}).classify(made)) == OPEN

    @pytest.mark.parametrize(
        ("changes", "error"),
        [
            ({"kind": "mixed"}, UnsplitComponentError),
            ({"year": 1967}, IncomeYearError),
            ({"year": 2027}, IncomeYearError),
            ({"INVENTED_fact": True}, UnknownFactError),
            ({"age": -1}, FactValueError),
        ],
    )
    def test_malformed_components_are_errors(self, changes, error):
        with pytest.raises(error):
            component(**changes)

    def test_malformed_settings_are_errors(self):
        good = {
            "registry": REGISTRY,
            "exclusion_table": EXCLUSION_TABLE,
            "settings": PLAIN.settings,
        }
        entry = next(iter(EXCLUSION_TABLE.values()))
        for name, value, error in (
            ("registry", None, SettingsError),
            ("settings", None, SettingsError),
            ("exclusion_table", None, ExclusionTableError),
            ("exclusion_table", {"INVENTED": entry}, ExclusionTableError),
            (
                "registry",
                replace(REGISTRY, rules=REGISTRY.rules[1:]),
                ConditionMappingError,
            ),
        ):
            with pytest.raises(error):
                CoverageClassifier(**{**good, name: value})

    def test_a_malformed_order_or_component_is_an_error(self):
        for order in ((), tuple(EXCLUSIONS)[1:], (*EXCLUSIONS, "federal")):
            with pytest.raises(SettingsError):
                PLAIN.classify(component(), order)
        with pytest.raises(ComponentError):
            PLAIN.classify({"income_year": 2000})
