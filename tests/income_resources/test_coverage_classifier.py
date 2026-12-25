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
from hypothesis import example, given, settings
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
    CreditAndTax,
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
        all_counted_pay_of_one_employer=single,
        job_months=months,
        facts={**base, **facts},
    )


def own_business(year=2000, cents=20_000_00, *, months=UNKNOWN, **facts):
    facts = {
        "employee_status": "not_employee",
        "common_law_employee": False,
        **facts,
    }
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
                farm_employer_payroll_cents=UNKNOWN,
                pay_form="cash_equivalent_transfer",
                cash_equivalent_transfer_date="from_1995_08_07",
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
                common_law_employee=UNKNOWN,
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
_COVERED = {"section_218_coverage": "covered"}
_TRANSFER = {
    "government_level": "international_organization",
    "international_organization_service": "designated",
    "transferred_under_section_3582": True,
}
#: With pay below $100, the nonprofit pay limit isn't met.
_SMALL = {"employer_exempt_status": "other_501a"}
_POLLS = {**_STATE, "election_work": True}
_NO_ELECTION_RULE = {"election_worker_agreement_term": "no_exclusion"}
_LOWER_AMOUNT = {
    "section_218_coverage": UNKNOWN,
    "election_worker_agreement_term": "lower_amount",
}
_VENDOR = {"newspaper_service_arrangement": "fixed_price_vendor"}
_HOME = {"work_setting": "private_home_domestic"}
_OWN_ACCOUNT = {
    "employee_status": "not_employee",
    "common_law_employee": False,
}
_STATUS_UNSAID = {
    "employee_status": UNKNOWN,
    "common_law_employee": UNKNOWN,
}
_FARM_HOME = {
    "work_setting": "farm_home_domestic",
    "agricultural_service": "other_agricultural_labor",
}
_BOAT = {
    "fishing_catch_share_arrangement": "meets_former_test",
    "craft_service": "american_craft",
}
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
        component(1980, **_BOAT),
        SELF,
    ),
    (
        component(2000, **_BOAT),
        SELF,
    ),
    # Step 7.
    (component(1980, 24_99, **_HOME), NOT),
    (component(1980, 50_00, **_HOME), OPEN),
    (component(2000, 1_016_99, **_HOME), NOT),
    (component(2000, 1_378_35, **_HOME), WAGE),
    (component(2000, 1_378_35, **_HOME, single=False), OPEN),
    (component(2000, 1_378_35, **_HOME, single=UNKNOWN), OPEN),
    # The recorded pay already holds any rounding under 409(c).
    (component(1980, 49_99, **_HOME), NOT),
    (component(2000, 1_199_99, **_HOME), NOT),
    (component(2000, 1_200_00, **_HOME), WAGE),
    # In 1994 a year's pay under $1,000 counts by the quarter.
    (component(1994, 24_99, **_HOME), NOT),
    (component(1994, 100_00, **_HOME), OPEN),
    (component(1994, 800_00, **_HOME), OPEN),
    (component(1994, 1_500_00, **_HOME), WAGE),
    (component(1994, 24_99, **_FARM_HOME), NOT),
    (component(1994, 100_00, **_FARM_HOME), NOT),
    (component(1994, 800_00, **_FARM_HOME), WAGE),
    (component(1994, 1_500_00, **_FARM_HOME), WAGE),
    (component(1993, 100_00, **_FARM_HOME), NOT),
    # Pay in kind is out under the farm rule and the domestic one alike.
    (component(1994, 1_500_00, **_FARM_HOME, pay_form="noncash"), NOT),
    (component(2000, 5_000_00, **_POLLS), WAGE),
    (component(2000, 50_00, **_POLLS), NOT),
    # An agreement can set a lower amount for election workers. Below the
    # statutory amount only the coverage of this work settles it.
    (component(2000, 5_000_00, **_POLLS, **_LOWER_AMOUNT), WAGE),
    (component(2000, 50_00, **_POLLS, **_LOWER_AMOUNT), OPEN),
    (component(2000, 5_000_00, fishing_rights_income="exempt"), NOT),
    (
        component(1975, fishing_rights_income="exempt_but_for_de_minimis"),
        NOT,
    ),
    (component(2000, fishing_rights_income=UNKNOWN), OPEN),
    # Work that isn't an employee's.
    (component(2000, **_OWN_ACCOUNT), SELF),
    (component(2000, **_OWN_ACCOUNT, trade_or_business="neither"), NOT),
    (component(2000, **_STATUS_UNSAID), OPEN),
    # Self-employment.
    (own_business(), SELF),
    (own_business(cents=-5_000_00), SELF),
    (own_business(trade_or_business="neither"), NOT),
    (own_business(trade_or_business=UNKNOWN), OPEN),
    (own_business(1980, sect_exemption_1402g=True), NOT),
    (own_business(1987, sect_exemption_1402g=True), NOT),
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
            # 26 U.S.C. 3508 applies from 1983, whatever the status under
            # 410(j) is.
            (component(1982, direct_seller_contract=True), WAGE),
            (component(1983, direct_seller_contract=True), SELF),
            (component(1982, real_estate_agent_contract=True), WAGE),
            (component(1983, real_estate_agent_contract=True), SELF),
            # Public Law 103-296 section 306 reaches 1979 to 1984. No
            # certificate can be in effect in another year.
            (own_business(1978, **_IN_CANADA), OPEN),
            (own_business(1979, **_IN_CANADA), NOT),
            (own_business(1984, **_IN_CANADA), NOT),
            (own_business(1985, **_IN_CANADA), OPEN),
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

    @pytest.mark.parametrize("polls", [True, False])
    @pytest.mark.parametrize("fees", [True, UNKNOWN])
    @pytest.mark.parametrize("elected", [True, UNKNOWN])
    def test_fees_dont_matter_for_a_member_of_the_system(
        self, polls, fees, elected
    ):
        """410(a)(7)(F) covers only who isn't a member, with fees or not."""
        made = component(
            2000,
            **_STATE,
            **_ALIEN,
            election_work=polls,
            public_office_fee_basis=fees,
            public_office_1968_exemption_election=elected,
            public_retirement_system_participation="qualified_member",
        )
        assert status(PLAIN.classify(made)) == NOT

    def test_an_unrecorded_fee_basis_settles_nothing_about_election_pay(self):
        """Fees take a nonresident alien's pay out, and other pay is wages."""
        made = component(2000, 5_000_00, **_POLLS, **_ALIEN)
        for fees, expected in ((True, NOT), (False, WAGE), (UNKNOWN, OPEN)):
            changed = made.with_facts({"public_office_fee_basis": fees})
            assert status(PLAIN.classify(changed)) == expected


class TestPayLimits:
    @pytest.mark.parametrize(
        ("cents", "expected"), [(99_99, NOT), (100_00, WAGE), (100_01, WAGE)]
    )
    def test_a_home_workers_cash(self, cents, expected):
        """409(a)(8) counts all the cash, not cash beside something else."""
        made = component(
            2023, cents, statutory_homeworker=True, common_law_employee=False
        )
        assert status(PLAIN.classify(made)) == expected

    @pytest.mark.parametrize(
        ("year", "transfer", "expected"),
        [
            (2010, UNKNOWN, WAGE),
            (1995, "from_1995_08_07", WAGE),
            (1995, "before_1995_08_07", NOT),
            (1995, UNKNOWN, OPEN),
            (1994, UNKNOWN, NOT),
        ],
    )
    def test_a_harvest_workers_transfer_in_kind(
        self, year, transfer, expected
    ):
        """One reading of what counts as cash serves the harvest case and
        the farm limit. The work was done in July."""
        made = component(
            year,
            150_00,
            months=(7,),
            agricultural_service="seasonal_hand_harvest",
            farm_employer_payroll_cents=2_500_00,
            pay_form="cash_equivalent_transfer",
            cash_equivalent_transfer_date=transfer,
        )
        result = PLAIN.classify(made)
        assert status(result) == expected
        if expected == OPEN:
            assert result.reasons[0].facts == (
                "cash_equivalent_transfer_date",
            )

    def test_pay_from_the_same_charity_for_another_job(self):
        """The limit adds up everything that the organization pays."""
        made = component(
            2022, 99_99, single=False, employer_exempt_status="section_501c3"
        )
        result = PLAIN.classify(made)
        assert status(result) == OPEN
        assert codes(result) == {ReasonCode.EMPLOYER_PAY_INCOMPLETE}

    def test_a_transfer_under_another_limit_on_cash_is_a_question_of_law(self):
        made = component(
            2010,
            80_00,
            agricultural_service="other_agricultural_labor",
            farm_employer_payroll_cents=2_500_00,
            pay_form="cash_equivalent_transfer",
            cash_equivalent_transfer_date=UNKNOWN,
            statutory_homeworker=True,
            common_law_employee=False,
        )
        # Below $100 however it counts. At $120 the answers differ.
        assert status(PLAIN.classify(made)) == NOT
        result = PLAIN.classify(replace(made, amount_cents=120_00))
        assert status(result) == OPEN
        assert codes(result) == {ReasonCode.LAW_OPEN}


#: Work and employers with a limit that counts what the employer pays.
_UNDER_THE_EMPLOYERS_LIMIT = {
    "exempt employer": _SMALL,
    "domestic work": _HOME,
    "casual work": {"work_setting": "other_nonbusiness"},
    "farm work": {
        "agricultural_service": "other_agricultural_labor",
        "farm_employer_payroll_cents": 1_000_00,
    },
    "hand harvest": {
        "agricultural_service": "seasonal_hand_harvest",
        "farm_employer_payroll_cents": 5_000_00,
    },
    "home work": {"statutory_homeworker": True, "common_law_employee": False},
}
_HANDED_OVER = pytest.mark.parametrize(
    "work",
    _UNDER_THE_EMPLOYERS_LIMIT.values(),
    ids=_UNDER_THE_EMPLOYERS_LIMIT,
)


class TestTipsUnderTheOtherLimits:
    """409(a)(6)-(8) and (14) count what the employer pays. Customers pay
    tips, and 409(a)(10) has a limit of its own for them."""

    @_HANDED_OVER
    @pytest.mark.parametrize(
        ("cents", "expected", "sure"),
        [
            (19_99, NOT, 0),
            (20_00, OPEN, 0),
            (80_00, OPEN, 0),
            (239_89, OPEN, 20_00),
            (1_000_00, OPEN, 780_11),
        ],
    )
    def test_only_the_limit_on_tips_counts_them(
        self, work, cents, expected, sure
    ):
        made = component(2022, cents, **work, tip_income=True)
        result = PLAIN.classify(made)
        assert status(result) == expected
        assert result.covered_in_any_case_cents == sure
        assert {r.exclusion_id for r in result.reasons} - {None} == {
            "tips_pay"
        }

    @_HANDED_OVER
    def test_tips_in_kind_are_never_wages(self, work):
        made = component(2022, **work, tip_income=True, pay_form="noncash")
        assert status(PLAIN.classify(made)) == NOT

    @_HANDED_OVER
    def test_pay_that_may_be_tips_isnt_settled_by_the_employers_limit(
        self, work
    ):
        """$80 is under each of these limits, and may be tips."""
        made = component(2022, 80_00, **work)
        assert status(PLAIN.classify(made)) == NOT
        unsaid = made.with_facts({"tip_income": UNKNOWN})
        result = PLAIN.classify(unsaid)
        assert status(result) == OPEN
        assert any("tip_income" in reason.facts for reason in result.reasons)

    @pytest.mark.parametrize(
        ("work", "cents", "expected"),
        [
            # Former 410(a)(10)(A) counted "the remuneration for such
            # service" and named no payer.
            (_SMALL, 49_99, NOT),
            (_SMALL, 50_00, OPEN),
            # The other limits had their present words, for a quarter.
            (_HOME, 49_99, OPEN),
            ({"work_setting": "other_nonbusiness"}, 49_99, OPEN),
        ],
    )
    def test_the_limits_to_1977(self, work, cents, expected):
        made = component(1975, cents, **work, tip_income=True)
        assert status(PLAIN.classify(made)) == expected

    def test_election_pay_names_no_payer(self):
        """410(a)(7)(F)(iv): "the remuneration paid in a calendar year"."""
        made = component(2020, 80_00, **_POLLS, tip_income=True)
        assert status(PLAIN.classify(made)) == NOT


class TestAnElectingOrdersMember:
    """409(g) counts at least $100 for each month of such service."""

    @pytest.mark.parametrize("single", [True, False])
    @pytest.mark.parametrize("cents", [1, 49_99, 99_99, 100_00, 1_000_00])
    @pytest.mark.parametrize("year", [1975, 1980, 2020])
    def test_the_exempt_employers_limit_is_always_met(
        self, year, cents, single
    ):
        member = {**_ELECTING_MEMBER, "place_of_work": "united_states"}
        made = component(year, cents, single=single, **_SMALL, **member)
        assert status(PLAIN.classify(made)) == WAGE
        for name in ("order_coverage_election", "religious_order_service"):
            unsaid = made.with_facts({name: UNKNOWN})
            assert status(PLAIN.classify(unsaid)) == OPEN

    def test_work_that_isnt_a_ministry_asks_nothing_about_an_order(self):
        made = component(
            2020,
            80_00,
            **_SMALL,
            religious_order_service=UNKNOWN,
            order_coverage_election=UNKNOWN,
        )
        assert made.fact("ministerial_service") == "none"
        assert status(PLAIN.classify(made)) == NOT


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

    @pytest.mark.parametrize(
        ("exemption", "expected"), [("none", SELF), ("in_effect", NOT)]
    )
    def test_one_exception_of_411c2_never_hides_another(
        self, exemption, expected
    ):
        """A minister transferred to an international organization, whose pay
        409(a)(14) leaves out. After the transfer 410(a)(15) doesn't describe
        the service, so 411(c)(2)(C) doesn't either. (D) still does."""
        row = "se_ordinary_employee_1968_2026"
        (rule,) = [r for r in REGISTRY.rules if r.rule_id == row]
        orders = [
            rule.cases[turn:] + rule.cases[:turn]
            for turn in range(len(rule.cases))
        ]
        for cases in (*orders, tuple(reversed(rule.cases))):
            made_with = classifier(
                registry=replace(
                    REGISTRY,
                    rules=tuple(
                        (
                            replace(rule, cases=cases)
                            if each.rule_id == row
                            else each
                        )
                        for each in REGISTRY.rules
                    ),
                )
            )
            for transferred in (True, False, UNKNOWN):
                result = made_with.classify(
                    component(
                        2020,
                        50_00,
                        **{
                            **_TRANSFER,
                            "transferred_under_section_3582": transferred,
                        },
                        **_SMALL,
                        ministerial_service="minister",
                        minister_exemption_1402e=exemption,
                    )
                )
                assert status(result) == expected
                if transferred is True and expected == SELF:
                    last = result.reasons[-1]
                    assert last.rule_id == row
                    assert last.case_id == "ministry_or_order_duties"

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
        """The clauses define employment, and 409(a) defines wages. 409(d)
        alone defines a uniformed member's, so it isn't among these."""
        tips = {"tip_income": True, "pay_form": "noncash"}
        for facts in (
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
            (2018, (9, 10), "in_effect", False, OPEN),
            (2018, UNKNOWN, "in_effect", False, WAGE),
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
        """418(b)(5) lets a State deem some federal workers its own, and the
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
        # The Northern Mariana Islands are inside from 1987.
        there = made.with_facts({"place_of_work": "northern_mariana_islands"})
        assert status(PLAIN.classify(there)) == NOT
        for place in ("outside_united_states", UNKNOWN):
            moved = made.with_facts({"place_of_work": place})
            result = PLAIN.classify(moved)
            assert status(result) == OPEN
        named = [
            (reason.code, reason.facts)
            for reason in result.reasons
            if reason.exclusion_id == "student_exchange_visas"
        ]
        # Work done abroad would leave a question of law.
        assert named == [
            (ReasonCode.FACT_MISSING, ("place_of_work",)),
            (ReasonCode.LAW_OPEN, ()),
        ]

    @pytest.mark.parametrize(
        "contract",
        [
            "direct_seller_contract",
            "newspaper_distributor_contract",
            "real_estate_agent_contract",
        ],
    )
    def test_a_3508_contract_beside_a_clause_that_counts_the_service_in(
        self, contract
    ):
        """410(q) and the clause each apply notwithstanding other law, and
        nothing says which has the last word."""
        soldier = {
            **_FEDERAL,
            "federal_service_kind": "uniformed_active_duty",
        }
        council = {**_COUNCIL, "tribal_coverage_agreement": "in_effect"}
        for facts in (soldier, council):
            made = component(2020, **facts)
            assert status(PLAIN.classify(made)) == WAGE
            result = PLAIN.classify(made.with_facts({contract: True}))
            assert status(result) == OPEN
            assert codes(result) == {ReasonCode.LAW_OPEN}
            assert result.reasons[0].clause == "42 U.S.C. 410(q)"
            assert result.reasons[0].facts == (contract,)
            unsaid = PLAIN.classify(made.with_facts({contract: UNKNOWN}))
            assert status(unsaid) == OPEN
            assert unsaid.reasons[0].code is ReasonCode.FACT_MISSING
            assert unsaid.reasons[0].facts == (contract,)

    @pytest.mark.parametrize(
        "rule",
        [
            {"employer_exempt_status": "other_501a"},
            {**_HOME},
            {"work_setting": "other_nonbusiness", "pay_form": "noncash"},
        ],
    )
    def test_no_rule_on_pay_reaches_a_uniformed_member(self, rule):
        """409(d) counts basic pay, subject to 409(a)(1) alone."""
        soldier = {
            **_FEDERAL,
            "federal_service_kind": "uniformed_active_duty",
        }
        assert status(PLAIN.classify(component(2020, 50_00, **soldier))) == (
            WAGE
        )
        made = component(2020, 50_00, **soldier, **rule)
        assert status(PLAIN.classify(made)) == WAGE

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
        "facts",
        [
            {"nonresident_alien_status": "nonresident_alien"},
            {"visa_status": "f1"},
            {"federal_service_kind": "uniformed_active_duty"},
            {"common_law_employee": True, "employee_status": "not_employee"},
            {"foreign_government_service": "direct"},
            {**_STATE, "family_relationship": "spouse"},
            {"religious_order_service": "unvowed"},
            {"federal_service_kind": "penal_inmate"},
            {"state_local_service_kind": "patient_or_inmate"},
            {"section_218_coverage": "covered"},
            {
                "fishing_catch_share_arrangement": "meets_former_test",
                "craft_service": "none",
            },
            {"work_setting": "farm_nonbusiness"},
            {
                "agricultural_service": "other_agricultural_labor",
                "farm_employer_payroll_cents": 19_999_99,
            },
            {
                **_FEDERAL,
                "federal_service_kind": "uniformed_active_duty",
                "tip_income": True,
                "pay_form": "noncash",
            },
        ],
    )
    def test_facts_that_contradict_each_other_settle_nothing(self, facts):
        made = component(2000, **facts)
        assert PLAIN.contradictions(made)
        result = PLAIN.classify(made)
        assert status(result) == OPEN
        assert codes(result) == {ReasonCode.FACTS_CONTRADICT}
        assert not PLAIN.contradictions(component(2000))


#: A person whom nobody directs, paid for a public office.
_OFFICER = {
    **_OWN_ACCOUNT,
    "public_office_functions": True,
    "trade_or_business": "neither",
}


class TestClausesBeforeTheStatus:
    """A clause can count service that isn't an employee's as employment."""

    @pytest.mark.parametrize(
        ("year", "facts", "unrecorded", "excluded"),
        [
            # 418a(b)(1): a council's members and its head.
            (
                2022,
                {**_COUNCIL, "tribal_coverage_agreement": "in_effect"},
                "tribal_coverage_agreement",
                "none",
            ),
            (
                2016,
                {
                    **_COUNCIL,
                    "tribal_coverage_agreement": "names_prior_period",
                    "tribal_taxes_timely_paid": True,
                },
                "tribal_taxes_timely_paid",
                False,
            ),
            # 418(b)(3): the term "employee" includes an officer.
            (
                2016,
                {"government_level": "local", **_COVERED},
                "section_218_coverage",
                "not_covered",
            ),
            # 418(b)(5): an inspector whom the State deems its employee.
            (
                1990,
                {**_FEDERAL, **_MEMBER, **_COVERED},
                "section_218_coverage",
                "not_covered",
            ),
        ],
    )
    def test_an_agreement_covers_an_officer(
        self, year, facts, unrecorded, excluded
    ):
        made = component(year, 1_200_00, **facts, **_OFFICER)
        result = PLAIN.classify(made)
        assert status(result) == WAGE
        assert codes(result) == {ReasonCode.COVERAGE_ESTABLISHED}
        without = made.with_facts({unrecorded: excluded})
        assert status(PLAIN.classify(without)) == NOT
        unsaid = PLAIN.classify(made.with_facts({unrecorded: UNKNOWN}))
        assert status(unsaid) == OPEN
        assert unsaid.reasons[0].code is ReasonCode.FACT_MISSING
        assert unrecorded in unsaid.reasons[0].facts

    @pytest.mark.parametrize(
        "kind", ["uniformed_active_duty", "peace_corps_volunteer"]
    )
    def test_the_status_doesnt_matter_beside_410l_or_410o(self, kind):
        for facts in (_OWN_ACCOUNT, _STATUS_UNSAID):
            made = component(
                1976, **_FEDERAL, federal_service_kind=kind, **facts
            )
            assert status(PLAIN.classify(made)) == WAGE

    def test_step_8_for_a_nonemployee_whom_a_clause_counts_in(self):
        """411(c)(2) speaks of service "as an employee". Whether that holds
        somebody whom only an agreement counts in isn't settled."""
        tips = component(
            2022,
            **{**_COUNCIL, "tribal_coverage_agreement": "in_effect"},
            **_OWN_ACCOUNT,
            tip_income=True,
            pay_form="noncash",
        )
        result = PLAIN.classify(tips)
        assert status(result) == OPEN
        assert result.reasons[-1].code is ReasonCode.LAW_OPEN
        assert result.reasons[-1].case_id == "not_employee_service"
        # Both answers leave out pay that isn't from a business.
        neither = tips.with_facts({"trade_or_business": "neither"})
        assert status(PLAIN.classify(neither)) == NOT

    def test_a_business_of_ones_own_beside_an_agreement(self):
        """The agreement makes this very work employment."""
        made = own_business(2020, **{**_STATE, **_COVERED})
        result = PLAIN.classify(made)
        assert codes(result) == {ReasonCode.FACTS_CONTRADICT}
        assert PLAIN.contradictions(made)
        for other in ("not_covered", UNKNOWN):
            changed = made.with_facts({"section_218_coverage": other})
            assert status(PLAIN.classify(changed)) == SELF

    @pytest.mark.parametrize("agreement", ["covered", "not_covered", UNKNOWN])
    @pytest.mark.parametrize(
        "kind", ["uniformed_active_duty", "peace_corps_volunteer"]
    )
    def test_a_clause_that_may_apply_adds_nothing_to_one_that_does(
        self, kind, agreement
    ):
        """An academy's student on active duty, whatever the agreement is."""
        made = component(
            2020,
            1_200_00,
            **{
                **_CADET,
                "federal_service_kind": kind,
                "section_218_coverage": agreement,
            },
        )
        assert status(PLAIN.classify(made)) == WAGE

    def test_a_clause_that_may_drop_a_rule_on_pay(self):
        """409(d) leaves no limit on a member's basic pay, so low pay from
        an exempt employer turns on the kind of service."""
        made = component(2020, 50_00, **_FEDERAL, **_SMALL)
        assert status(PLAIN.classify(made)) == NOT
        for kind, expected in (
            ("uniformed_active_duty", WAGE),
            ("peace_corps_volunteer", NOT),
            (UNKNOWN, OPEN),
        ):
            changed = made.with_facts({"federal_service_kind": kind})
            assert status(PLAIN.classify(changed)) == expected

    def test_work_that_an_agreement_may_reach_only_if_its_farm_labor(self):
        """418(c)(6)(D) lets an agreement cover excluded farm labor alone."""
        parish = {**_STATE, **_COVERED, "ministerial_service": "minister"}
        made = component(2000, **parish, agricultural_service=UNKNOWN)
        result = PLAIN.classify(made)
        assert status(result) == OPEN
        assert result.reasons[0].code is ReasonCode.FACT_MISSING
        assert result.reasons[0].facts == ("agricultural_service",)


_TERM = "election_worker_agreement_term"


class TestElectionWorkersUnderAnAgreement:
    """The agreement's rule for the group, read with this worker's pay."""

    @pytest.mark.parametrize(
        ("year", "cents", "term", "recorded", "expected"),
        [
            # The statutory amount was $1,000 for 1999.
            (1999, 999_99, "statutory_amount", UNKNOWN, NOT),
            (1999, 1_000_00, "statutory_amount", UNKNOWN, WAGE),
            (1999, 999_99, "statutory_amount", "not_covered", NOT),
            (1999, 1_000_00, "statutory_amount", "covered", WAGE),
            (1999, 50_00, "statutory_amount", "covered", OPEN),
            (1999, 1_000_00, "statutory_amount", "not_covered", OPEN),
            # An agreement can count its lower amount by the quarter, so a
            # quarter's pay can fall out though the year's reaches $1,000.
            (1999, 1_000_00, "lower_amount", UNKNOWN, OPEN),
            (1999, 1_000_00, "lower_amount", "covered", WAGE),
            (1999, 1_000_00, "lower_amount", "not_covered", OPEN),
            # Four quarters of $49.99 are over the $100 a year of 1990.
            (1990, 199_96, "lower_amount", "not_covered", NOT),
            (1990, 199_96, "lower_amount", UNKNOWN, OPEN),
            (1990, 199_97, "lower_amount", "not_covered", OPEN),
            (1999, 50_00, "lower_amount", "covered", WAGE),
            (1999, 50_00, "lower_amount", "not_covered", NOT),
            (1999, 50_00, "lower_amount", UNKNOWN, OPEN),
            (1999, 50_00, "no_exclusion", UNKNOWN, WAGE),
            (1999, 50_00, "none", UNKNOWN, NOT),
            (1999, 50_00, UNKNOWN, "covered", WAGE),
            (1999, 50_00, UNKNOWN, "not_covered", NOT),
            (1999, 50_00, UNKNOWN, UNKNOWN, OPEN),
            # Before 1978 it was $50 for each quarter.
            (1975, 49_99, "statutory_amount", UNKNOWN, NOT),
            (1975, 50_00, "statutory_amount", UNKNOWN, OPEN),
            (1975, 50_00, "statutory_amount", "covered", WAGE),
            (1975, 199_96, "statutory_amount", "not_covered", NOT),
            (1975, 199_97, "statutory_amount", "not_covered", OPEN),
        ],
    )
    def test_the_status(self, year, cents, term, recorded, expected):
        """The worker is in a qualified system, so without an agreement the
        pay isn't covered."""
        made = component(
            year,
            cents,
            **{
                "government_level": "local",
                "election_work": True,
                **_MEMBER,
                _TERM: term,
                "section_218_coverage": recorded,
            },
        )
        assert status(PLAIN.classify(made)) == expected

    def test_two_recorded_facts_that_disagree_are_named(self):
        made = component(
            1999,
            50_00,
            **{
                **_POLLS,
                **_COVERED,
                _TERM: "statutory_amount",
            },
        )
        result = PLAIN.classify(made)
        assert codes(result) == {ReasonCode.FACTS_CONTRADICT}
        assert result.reasons[0].facts == (_TERM, "section_218_coverage")
        assert PLAIN.contradictions(made) == result.reasons

    def test_the_computed_coverage_meets_the_other_facts(self):
        """418(c)(6)(B) keeps a patient's work out of every agreement, and
        the term with this pay says that one covers it."""
        made = component(
            1999,
            1_000_00,
            **{
                **_POLLS,
                "state_local_service_kind": "patient_or_inmate",
                _TERM: "statutory_amount",
                "section_218_coverage": UNKNOWN,
            },
        )
        assert codes(PLAIN.classify(made)) == {ReasonCode.FACTS_CONTRADICT}
        below = replace(made, amount_cents=999_99)
        assert status(PLAIN.classify(below)) == NOT

    @pytest.mark.parametrize("term", ["statutory_amount", "lower_amount"])
    @pytest.mark.parametrize(
        ("cents", "sure"), [(1_000_00, 850_03), (199_97, 50_00), (199_96, 0)]
    )
    def test_pay_that_is_sure_to_reach_the_quarterly_amount(
        self, term, cents, sure
    ):
        made = component(
            1975,
            cents,
            **{**_POLLS, _TERM: term, "section_218_coverage": UNKNOWN},
        )
        result = PLAIN.classify(made)
        assert status(result) == OPEN
        assert result.covered_in_any_case_cents == sure

    @pytest.mark.parametrize(
        ("year", "months", "facts", "expected", "sure"),
        [
            (1999, UNKNOWN, _MEMBER, OPEN, 850_03),
            (1990, UNKNOWN, _MEMBER, OPEN, 850_03),
            # The law covers a nonmember from 2 July 1991, at the statutory
            # amount and without any agreement.
            (1990, UNKNOWN, {}, OPEN, 850_03),
            (1991, (3,), {}, OPEN, 850_03),
            (1991, (9,), {}, WAGE, 0),
            (1999, UNKNOWN, {}, WAGE, 0),
            # Not one who is paid only by fees.
            (1999, UNKNOWN, {"public_office_fee_basis": True}, OPEN, 850_03),
            (1999, UNKNOWN, {"public_office_fee_basis": UNKNOWN}, OPEN, 0),
            (
                1999,
                UNKNOWN,
                {"public_retirement_system_participation": UNKNOWN},
                OPEN,
                0,
            ),
        ],
    )
    def test_a_quarter_under_a_lower_amount(
        self, year, months, facts, expected, sure
    ):
        """POMS SL 30001.357 C has an agreement with "$50 a calendar
        quarter". Three quarters of $49.99 can then fall out."""
        made = component(
            year,
            1_000_00,
            months=months,
            **{**_POLLS, **_LOWER_AMOUNT, **facts},
        )
        result = PLAIN.classify(made)
        assert status(result) == expected
        assert result.covered_in_any_case_cents == sure

    def test_an_unknown_total_settles_nothing(self):
        made = component(
            1999,
            50_00,
            single=UNKNOWN,
            **{
                **_POLLS,
                **_MEMBER,
                _TERM: "statutory_amount",
                "section_218_coverage": UNKNOWN,
            },
        )
        assert status(PLAIN.classify(made)) == OPEN

    def test_the_term_says_nothing_about_other_work(self):
        made = component(
            1999, 50_00, **{**_STATE, **_COVERED, _TERM: "statutory_amount"}
        )
        assert status(PLAIN.classify(made)) == WAGE

    def test_a_lower_amount_that_nobody_recorded_is_named(self):
        made = component(1999, 50_00, **_POLLS, **_LOWER_AMOUNT)
        result = PLAIN.classify(made)
        assert ReasonCode.CASE_NOT_EXPRESSED in codes(result)
        assert result.reasons[0].facts == ("section_218_coverage",)


_ROW_410B = "included_and_excluded_service_1968"
#: Half of a hospital worker's time is a student nurse's training, so no
#: value of that fact holds for all the work.
_NURSE_FOR_PART = {
    "enrollment": "regularly_attending",
    "student_nurse_service": UNKNOWN,
}


class TestTwoKindsOfWork:
    """410(b): one pay period of one job is employment or it isn't."""

    @pytest.mark.parametrize(
        ("split", "expected", "code", "case_id"),
        [
            (
                "covered_half_or_more",
                WAGE,
                ReasonCode.COVERAGE_ESTABLISHED,
                "one_half_or_more_included",
            ),
            (
                "excluded_more_than_half",
                NOT,
                ReasonCode.EXCLUSION_ESTABLISHED,
                "more_than_one_half_excluded",
            ),
            (
                "with_railroad_work",
                OPEN,
                ReasonCode.MIXED_WORK,
                "railroad_service_in_pay_period",
            ),
            ("split_not_recorded", OPEN, ReasonCode.MIXED_WORK, None),
            ("no_pay_period_of_31_days", OPEN, ReasonCode.MIXED_WORK, None),
        ],
    )
    @pytest.mark.parametrize("year", [1968, 1990, 2020])
    def test_each_split(self, year, split, expected, code, case_id):
        made = component(
            year,
            1_200_00,
            **_NURSE_FOR_PART,
            mixed_work_in_job=split,
            railroad_covered_service=(
                UNKNOWN if split == "with_railroad_work" else False
            ),
        )
        if split != "with_railroad_work":
            made = made.with_facts({"railroad_covered_service": UNKNOWN})
        result = PLAIN.classify(made)
        assert status(result) == expected
        (named,) = [
            r for r in result.reasons if r.clause == "42 U.S.C. 410(b)"
        ]
        assert (named.code, named.rule_id, named.case_id) == (
            code,
            _ROW_410B,
            case_id,
        )
        assert named.facts == ("mixed_work_in_job",)
        # The same worker is unresolved if all the work is of one kind.
        alone = made.with_facts({"mixed_work_in_job": "one_kind"})
        assert status(PLAIN.classify(alone)) == OPEN

    def test_the_rules_on_pay_still_apply(self):
        """410(b) speaks of employment alone."""
        half = {**_NURSE_FOR_PART, "mixed_work_in_job": "covered_half_or_more"}
        for cents, expected in ((99_99, NOT), (100_00, WAGE)):
            made = component(2020, cents, **half, **_SMALL)
            assert status(PLAIN.classify(made)) == expected
        # The rule on election pay is 410(a)(7)(F)'s, so it goes.
        polls = component(
            2020,
            50_00,
            **{**half, **_STATE, "election_work": UNKNOWN},
        )
        assert status(PLAIN.classify(polls)) == WAGE
        tips = component(2020, 1_000_00, **half, tip_income=True)
        result = PLAIN.classify(tips)
        assert status(result) == OPEN
        assert result.covered_in_any_case_cents == 780_11

    @pytest.mark.parametrize(
        ("year", "facts"),
        [
            # A dentist's daughter does office work, and housework at home.
            (
                2022,
                {
                    "work_setting": UNKNOWN,
                    "family_relationship": "child",
                    "age": 19,
                },
            ),
            (2022, {"work_setting": UNKNOWN}),
            (1975, {"work_setting": UNKNOWN}),
            (
                2022,
                {
                    "agricultural_service": UNKNOWN,
                    "farm_employer_payroll_cents": 1_000_00,
                },
            ),
            # Harvest pay under $150 isn't wages on a large farm either.
            (
                2022,
                {
                    "agricultural_service": UNKNOWN,
                    "farm_employer_payroll_cents": 9_000_00,
                },
            ),
            (
                2022,
                {
                    "statutory_homeworker": UNKNOWN,
                    "common_law_employee": False,
                },
            ),
        ],
    )
    def test_the_whole_pay_never_meets_a_limit_on_one_kind_of_work(
        self, year, facts
    ):
        """Nobody recorded how much of the $5,000 pays for each kind."""
        half = {"mixed_work_in_job": "covered_half_or_more"}
        made = component(year, 5_000_00, **facts, **half)
        result = PLAIN.classify(made)
        assert status(result) == OPEN
        assert result.covered_in_any_case_cents == 0
        assert ReasonCode.MIXED_WORK in codes(result)

    @pytest.mark.parametrize(
        ("cents", "facts", "expected"),
        [
            (5_000_00, _HOME, WAGE),
            (2_000_00, _HOME, NOT),
            (
                100_00,
                {"statutory_homeworker": True, "common_law_employee": False},
                WAGE,
            ),
            (
                99_99,
                {"statutory_homeworker": True, "common_law_employee": False},
                NOT,
            ),
        ],
    )
    def test_a_kind_recorded_for_all_the_work_brings_all_the_pay(
        self, cents, facts, expected
    ):
        made = component(
            2022, cents, **facts, mixed_work_in_job="covered_half_or_more"
        )
        assert status(PLAIN.classify(made)) == expected

    @pytest.mark.parametrize(
        "split",
        ["with_railroad_work", "split_not_recorded"]
        + ["no_pay_period_of_31_days"],
    )
    @pytest.mark.parametrize(
        ("cents", "facts"),
        [
            (5_000_00, _FOREIGN_LAWS),
            (5_000_00, {"fishing_rights_income": "exempt"}),
            (5_000_00, {"tip_income": True, "pay_form": "noncash"}),
            (15_00, {"tip_income": True}),
            (99_99, _SMALL),
        ],
    )
    def test_pay_that_is_out_whatever_the_split(self, split, cents, facts):
        """None of these rules asks which work is employment."""
        made = component(2020, cents, **facts, mixed_work_in_job=split)
        if split == "with_railroad_work":
            made = made.with_facts({"railroad_covered_service": UNKNOWN})
        assert status(PLAIN.classify(made)) == NOT
        plain = component(2020, cents, mixed_work_in_job=split)
        if split == "with_railroad_work":
            plain = plain.with_facts({"railroad_covered_service": UNKNOWN})
        assert status(PLAIN.classify(plain)) == OPEN

    def test_a_clause_that_counts_the_service_in_denies_the_split(self):
        """410(o) counts all of a volunteer's service, a minister's too."""
        made = component(
            2010,
            **_FEDERAL,
            federal_service_kind="peace_corps_volunteer",
            ministerial_service="minister",
            mixed_work_in_job="excluded_more_than_half",
        )
        result = PLAIN.classify(made)
        assert status(result) == OPEN
        assert codes(result) == {ReasonCode.FACTS_CONTRADICT}

    def test_the_split_sets_aside_an_election_limit_that_was_open(self):
        """The limit is 410(a)(7)'s, and 410(b) counts all the service."""
        polls = component(1975, 3_000_00, **_POLLS, **_LOWER_AMOUNT)
        assert status(PLAIN.classify(polls)) == OPEN
        half = polls.with_facts({"mixed_work_in_job": "covered_half_or_more"})
        assert status(PLAIN.classify(half)) == WAGE

    def test_mostly_excluded_work_is_noncovered_only_if_step_8_says_so(self):
        most = {"mixed_work_in_job": "excluded_more_than_half"}
        share = {"agricultural_share_arrangement": UNKNOWN}
        made = component(2000, **most, **share)
        result = PLAIN.classify(made)
        assert status(result) == OPEN
        assert ReasonCode.SELF_EMPLOYMENT_FACTS_MISSING in codes(result)
        excluded = made.with_facts(
            {"agricultural_share_arrangement": False, **_NURSE_FOR_PART}
        )
        assert status(PLAIN.classify(excluded)) == NOT
        fees = component(
            2000, **most, **_STATE, **_MEMBER, public_office_fee_basis=True
        )
        assert status(PLAIN.classify(fees)) == SELF
        assert status(PLAIN.classify(own_business(2000, **most))) == SELF

    @pytest.mark.parametrize(
        ("split", "facts"),
        [
            # All the work is excluded, and half of it isn't.
            ("covered_half_or_more", {"family_relationship": "spouse"}),
            ("covered_half_or_more", {**_STATE, **_MEMBER}),
            ("covered_half_or_more", _OWN_ACCOUNT),
            # None of it is, and more than half is.
            ("excluded_more_than_half", {}),
            (
                "excluded_more_than_half",
                {
                    **_FEDERAL,
                    "federal_service_kind": "uniformed_active_duty",
                },
            ),
            ("excluded_more_than_half", {**_STATE, **_COVERED}),
        ],
    )
    def test_a_split_that_the_other_facts_deny(self, split, facts):
        made = component(1980, **facts, mixed_work_in_job=split)
        result = PLAIN.classify(made)
        assert codes(result) == {ReasonCode.FACTS_CONTRADICT}
        assert result.reasons[0].facts[0] == "mixed_work_in_job"
        assert PLAIN.contradictions(made) == result.reasons

    def test_a_split_with_which_the_other_facts_agree(self):
        """Whichever is wrong, the status is the same."""
        half = component(2000, mixed_work_in_job="covered_half_or_more")
        assert status(PLAIN.classify(half)) == WAGE
        most = component(
            2000,
            **_STATE,
            **_MEMBER,
            mixed_work_in_job="excluded_more_than_half",
        )
        assert status(PLAIN.classify(most)) == NOT

    def test_a_business_of_ones_own_isnt_mixed_employment(self):
        made = own_business(mixed_work_in_job="covered_half_or_more")
        assert codes(PLAIN.classify(made)) == {ReasonCode.FACTS_CONTRADICT}

    def test_the_split_needs_an_employee_inside_the_united_states(self):
        half = component(2000, mixed_work_in_job="covered_half_or_more")
        for facts in (
            _STATUS_UNSAID,
            {"place_of_work": UNKNOWN},
            {"place_of_work": "outside_united_states"},
        ):
            result = PLAIN.classify(half.with_facts(facts))
            assert status(result) == OPEN

    def test_an_officer_whom_an_agreement_may_cover(self):
        made = component(
            2000,
            **{**_STATE, "section_218_coverage": UNKNOWN},
            **_OFFICER,
            mixed_work_in_job="covered_half_or_more",
        )
        result = PLAIN.classify(made)
        assert status(result) == OPEN
        assert ReasonCode.FACTS_CONTRADICT not in codes(result)

    def test_a_prior_beside_a_split(self):
        """410(b) rules out what a prior for students counts, and leaves
        the limit on an exempt employer's pay."""
        made = component(
            2020,
            1_200_00,
            **_NURSE_FOR_PART,
            mixed_work_in_job="covered_half_or_more",
            statutory_homeworker=UNKNOWN,
            common_law_employee=False,
        )
        cheap = replace(made, amount_cents=80_00)
        cell = {"government_level": "private"}
        for included, applied in (
            (("homework_pay",), True),
            (("homework_pay", "student_nurses"), False),
        ):
            result = classifier(prior(included=included, cell=cell)).classify(
                cheap
            )
            assert (ReasonCode.PRIOR_APPLIED in codes(result)) is applied
            assert ReasonCode.COVERAGE_ESTABLISHED in codes(result)
        # The whole $1,200 reaches the home worker's limit, and no prior says
        # how much of it is for home work.
        homework = prior(included=("homework_pay",), cell=cell)
        assert codes(classifier(homework).classify(made)) >= {
            ReasonCode.FACT_MISSING,
            ReasonCode.MIXED_WORK,
        }
        assert status(classifier(homework).classify(made)) == OPEN


class TestContractsUnder3508:
    """410(q) applies 26 U.S.C. 3508 whatever the status under 410(j) is."""

    @pytest.mark.parametrize("age", [17, 19])
    @pytest.mark.parametrize("work", ["fixed_price_vendor", "none"])
    def test_a_direct_seller(self, age, work):
        """The route for newspapers from 1996 stands beside the general
        one, which a seller of magazines can still meet."""
        made = component(
            2022,
            1_200_00,
            newspaper_service_arrangement=work,
            age=age,
            direct_seller_contract=True,
        )
        assert status(PLAIN.classify(made)) == SELF
        unsaid = made.with_facts({"direct_seller_contract": UNKNOWN})
        adult_vendor = (age, work) == (19, "fixed_price_vendor")
        # An adult vendor is self-employed with or without a contract.
        assert status(PLAIN.classify(unsaid)) == (
            SELF if adult_vendor else OPEN
        )

    @pytest.mark.parametrize("work", ["delivery", "fixed_price_vendor"])
    def test_newspapers_under_the_general_route_before_1996(self, work):
        """Whether they were consumer products then isn't settled."""
        made = component(
            1990,
            newspaper_service_arrangement=work,
            age=17,
            direct_seller_contract=True,
        )
        result = PLAIN.classify(made)
        assert status(result) == OPEN
        assert ReasonCode.LAW_OPEN in codes(result)
        assert ReasonCode.FACT_MISSING not in codes(result)

    def test_a_contract_that_cannot_matter_isnt_asked_for(self):
        made = component(
            1990,
            direct_seller_contract=UNKNOWN,
            newspaper_distributor_contract=UNKNOWN,
        )
        result = PLAIN.classify(made)
        assert status(result) == OPEN
        assert result.reasons[0].facts == ("direct_seller_contract",)


class TestWorkThatIsCoveredOrNotDespiteTheExclusions:
    """Cases in which an exclusion's own words don't have the last word."""

    @pytest.mark.parametrize(
        "facts",
        [
            {
                "agricultural_service": "other_agricultural_labor",
                "farm_employer_payroll_cents": 20_000_00,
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
                "college_club_service": "local_club_or_chapter",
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
    "fishing_shares_of_1976_treated_as_fica": (
        component(1976, **_BOAT, payor_treated_as_fica=True),
        component(1976, months=(3,), **_BOAT, payor_treated_as_fica=True),
    ),
    "legislative_staff": (
        component(
            2020,
            **_FEDERAL,
            federal_service_kind="legislative_employee",
            federal_pre1984_link="continuous_since_1983",
        ),
    ),
    "excluded_work_for_the_district_of_columbia": (
        # A student nurse at the District's hospital: 410(a)(7)(D)(ii).
        component(
            1990,
            government_level="district_of_columbia",
            occupation="nurse",
        ),
        component(1970, government_level="district_of_columbia"),
        component(2020, government_level="district_of_columbia"),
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
    "uniformed_pay_other_than_basic_pay": (
        component(2020, **_FEDERAL, federal_service_kind="other_uniformed"),
    ),
    "mixed_work_outside_410b": (
        component(
            2020,
            mixed_work_in_job="with_railroad_work",
            railroad_covered_service=UNKNOWN,
        ),
        component(2020, mixed_work_in_job="no_pay_period_of_31_days"),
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

    def test_a_catch_share_of_1989_to_1994_whatever_the_payor_did(self):
        """A share under the former test isn't wages, whether or not the
        payor withheld FICA tax. Under the current test alone, it matters."""
        former = component(1994, **_BOAT, payor_treated_as_fica=UNKNOWN)
        assert status(PLAIN.classify(former)) == SELF
        current = former.with_facts(
            {"fishing_catch_share_arrangement": "meets_current_test_only"}
        )
        for treated, expected in (
            (True, WAGE),
            (False, SELF),
            (UNKNOWN, OPEN),
        ):
            made = current.with_facts({"payor_treated_as_fica": treated})
            assert status(PLAIN.classify(made)) == expected

    def test_the_years_beside_them_are_settled(self):
        for year, expected in ((1975, WAGE), (1977, SELF)):
            made = component(year, **_BOAT, payor_treated_as_fica=True)
            assert status(PLAIN.classify(made)) == expected
        made = component(1976, **_BOAT, payor_treated_as_fica=False)
        assert status(PLAIN.classify(made)) == SELF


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
            results=5, settled=3, resting=2, sure_amounts_resting=0
        )
        assert unrecorded_mix(iter(())) == UnrecordedMix(
            results=0, settled=0, resting=0, sure_amounts_resting=0
        )

    def test_a_sure_amount_that_rests_on_the_reading_is_counted_apart(self):
        """$300 in tips: at least $80.11 is in months of $20 or more."""
        tips = component(2024, 300_00, tip_income=True)
        unsaid = tips.with_facts({"mixed_work_in_job": UNKNOWN})
        results = [PLAIN.classify(made) for made in (tips, unsaid)]
        assert [r.covered_in_any_case_cents for r in results] == [80_11] * 2
        assert unrecorded_mix(results) == UnrecordedMix(
            results=2, settled=0, resting=0, sure_amounts_resting=1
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
                850_03,
            ),
            # Four quarters of $49.99 make $199.96.
            (component(1975, 199_97, work_setting="other_nonbusiness"), 50_00),
            (component(1975, 199_96, work_setting="other_nonbusiness"), 0),
            (component(1980, 1_000_00, **_HOME), 850_03),
            (component(1980, 199_97, **_HOME), 50_00),
            (component(1980, 199_96, **_HOME), 0),
            (component(1980, 1_000_00, **_HOME, single=False), 0),
            (component(1980, 1_000_00, **_HOME, age=UNKNOWN), 850_03),
            # Eleven months of $19.99 make $219.89.
            (component(2000, 1_000_00, tip_income=True), 780_11),
            (component(2000, 239_89, tip_income=True), 20_00),
            (component(2000, 239_88, tip_income=True), 0),
            # Another question is open too.
            (component(1980, 1_000_00, **_HOME, tip_income=UNKNOWN), 0),
            (
                component(
                    1980, 1_000_00, **_HOME, railroad_covered_service=UNKNOWN
                ),
                0,
            ),
            (component(1980, 1_000_00, **_HOME, place_of_work=UNKNOWN), 0),
            (component(1980, 1_000_00, **_HOME, **_STATUS_UNSAID), 0),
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
                "none",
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
                "none",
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
        (1980, 1990, 2000),
        20_000_00,
        {},
        {
            "direct_seller_contract": (True, False),
            "employee_status": ("employee", "not_employee"),
            "age": (17, 40),
            "newspaper_service_arrangement": ("delivery", "none"),
        },
    ),
    "officers": (
        (1980, 2000),
        20_000_00,
        {},
        {
            "government_level": ("private", "state", "federal"),
            "section_218_coverage": ("covered", "not_covered"),
            "employee_status": ("employee", "not_employee"),
            "trade_or_business": ("own_business", "neither"),
        },
    ),
    "council_members": (
        (2010, 2020),
        20_000_00,
        {
            "government_level": "tribal",
            "tribal_council_service": "member",
            "tribal_federal_recognition": True,
            "pay_form": "noncash",
        },
        {
            "tribal_coverage_agreement": ("in_effect", "none"),
            "employee_status": ("employee", "not_employee"),
            "trade_or_business": ("own_business", "neither"),
            "tip_income": (True, False),
        },
    ),
    "contracts_beside_clauses": (
        (1980, 2000),
        20_000_00,
        {},
        {
            "federal_service_kind": (
                "uniformed_active_duty",
                "other_civilian",
            ),
            "government_level": ("private", "federal"),
            "real_estate_agent_contract": (True, False),
            "employee_status": ("employee", "not_employee"),
        },
    ),
    "low_federal_pay": (
        (1990, 2000),
        50_00,
        {"government_level": "federal"},
        {
            "federal_service_kind": (
                "uniformed_active_duty",
                "peace_corps_volunteer",
                "other_civilian",
            ),
            "employer_exempt_status": ("other_501a", "not_exempt"),
            "tip_income": (True, False),
            "pay_form": ("cash", "noncash"),
        },
    ),
    "two_kinds": (
        (1990, 2000, 2024),
        80_00,
        {"farm_employer_payroll_cents": 5_000_00},
        {
            "agricultural_service": ("other_agricultural_labor", "none"),
            "statutory_homeworker": (True, False),
            "common_law_employee": (True, False),
            "work_setting": (
                "employer_business",
                "private_home_domestic",
                "farm_nonbusiness",
            ),
            "election_work": (True, False),
        },
    ),
    "tips": (
        (1975, 1994, 2022),
        80_00,
        {"farm_employer_payroll_cents": 5_000_00},
        {
            "tip_income": (True, False),
            "pay_form": ("cash", "noncash"),
            "work_setting": (
                "employer_business",
                "private_home_domestic",
                "other_nonbusiness",
            ),
            "agricultural_service": ("seasonal_hand_harvest", "none"),
            "employer_exempt_status": ("other_501a", "not_exempt"),
        },
    ),
    "home": (
        (1980, 1994, 2000),
        1_500_00,
        {"farm_employer_payroll_cents": 2_500_00},
        {
            "agricultural_service": ("other_agricultural_labor", "none"),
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
        (1980, 1990, 1995, 2000),
        120_00,
        {"cash_equivalent_transfer_date": UNKNOWN},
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
            "nonprofit_employee_concurrence": ("reached", "not_reached"),
        },
    ),
    "boats": (
        (1980, 1990, 2000),
        20_000_00,
        {"craft_service": "american_craft"},
        {
            "fishing_catch_share_arrangement": (
                "meets_former_test",
                "meets_former_test_only",
                "meets_current_test_only",
                "none",
            ),
            "payor_treated_as_fica": (True, False),
            "incorporation": ("corporation", "not_corporation"),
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
        {"craft_service": "american_craft"},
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
    "contracts_beside_clauses",
    "council_members",
    "direct_sellers",
    "fees",
    "fishing_rights",
    "foreign",
    "newspapers",
    "officers",
    "visas",
}


def small_component(kind, year, cents, base, single, months, facts):
    given_status = "employee" if kind == "wage" else "not_employee"
    facts = {"common_law_employee": UNKNOWN, **facts}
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
    (
        "employee_status",
        "common_law_employee",
        "section_218_coverage",
        "government_level",
        "tribal_council_service",
        "tribal_coverage_agreement",
        "tribal_federal_recognition",
        "public_office_functions",
        "trade_or_business",
    ),
    (
        "election_work",
        "election_worker_agreement_term",
        "section_218_coverage",
        "public_retirement_system_participation",
        "government_level",
        "public_office_fee_basis",
    ),
    (
        "direct_seller_contract",
        "newspaper_distributor_contract",
        "real_estate_agent_contract",
        "newspaper_service_arrangement",
        "employee_status",
        "common_law_employee",
        "federal_service_kind",
        "government_level",
    ),
    (
        "pay_form",
        "cash_equivalent_transfer_date",
        "agricultural_service",
        "work_setting",
        "statutory_homeworker",
        "common_law_employee",
        "agricultural_share_arrangement",
        "tip_income",
    ),
    (
        "mixed_work_in_job",
        "student_nurse_service",
        "enrollment",
        "government_level",
        "section_218_coverage",
        "agricultural_share_arrangement",
        "railroad_covered_service",
        "employer_exempt_status",
    ),
    (
        "federal_service_kind",
        "government_level",
        "employer_exempt_status",
        "section_218_coverage",
        "enrollment",
        "employer_school_nexus",
        "statutory_student_service",
        "tip_income",
    ),
    (
        "fishing_catch_share_arrangement",
        "payor_treated_as_fica",
        "family_relationship",
        "incorporation",
        "craft_service",
        "place_of_work",
    ),
    (
        "country_of_residence",
        "place_of_work",
        "nonresident_alien_status",
        "citizenship",
        "visa_status",
        "visa_purpose_service",
        "ministerial_service",
        "foreign_government_service",
    ),
    (
        "sect_exemption_1402g",
        "electing_church_service",
        "employer_exempt_status",
        "work_setting",
        "agricultural_service",
        "pay_form",
        "tip_income",
    ),
)


def fillings(made, unknown):
    """The component with every value of the unknown facts.

    An unrecorded mix of work is read as one kind and nothing else, as the
    result says.
    """
    choices = [
        ("one_kind",) if n == "mixed_work_in_job" else FACTS[n].domain()
        for n in unknown
    ]
    for values in itertools.product(*choices):
        yield made.with_facts(dict(zip(unknown, values, strict=True)))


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
        draw(
            st.sampled_from(
                [
                    *(1976, 1980, 1985, 1986, 1987, 1991, 1994, 1995),
                    *(1999, 2000, 2020, 2024),
                ]
            )
        ),
        draw(st.sampled_from([24_00, 99_99, 130_00, 900_00, 20_000_00])),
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
        all_counted_pay_of_one_employer=draw(
            st.sampled_from([True, False, UNKNOWN])
        ),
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
        """Every filling that is possible gives the status.

        None may be. The next test has such a record.
        """
        made, unknown = case
        result = PLAIN.classify(made)
        if contradictory(result) or status(result) == OPEN:
            return
        found = set()
        for each in fillings(made, unknown):
            filled = PLAIN.classify(each)
            if not contradictory(filled):
                found.add(status(filled))
        assert found <= {status(result)}

    @settings(max_examples=300, deadline=None)
    @given(partly_recorded())
    def test_a_mark_on_credit_and_tax_holds_in_every_filling(self, case):
        """It does for as long as the pay can be covered as wages.

        An exemption of a sect's member that nobody recorded isn't read. Nor
        does the mark that leaves the tax open deny a filling that settles
        it.
        """
        made, unknown = case
        result = PLAIN.classify(made)
        mark = result.credit_and_tax
        if contradictory(result):
            assert mark is CreditAndTax.NOT_ESTABLISHED
        if mark is CreditAndTax.NOT_ESTABLISHED:
            return
        kept = {mark}
        if mark is CreditAndTax.NOT_CREDITED_TAX_NOT_ESTABLISHED:
            kept.add(CreditAndTax.TAXED_NOT_CREDITED)
        sect = made.fact("sect_exemption_1402g")
        for each in fillings(made, unknown):
            filled = PLAIN.classify(each)
            answer = None if contradictory(filled) else status(filled)
            if answer in (WAGE, OPEN) and sect in (
                each.fact("sect_exemption_1402g"),
                True,
            ):
                assert filled.credit_and_tax in kept

    def test_an_impossible_record_that_only_its_fillings_show(self):
        """An agreement can't cover a minister. The rows for ministers wait
        for the worker's place in an order, and every place excludes one."""
        made = component(
            1985,
            900_00,
            government_level="northern_mariana_islands",
            section_218_coverage="covered",
            ministerial_service="minister",
            order_coverage_election="retroactive_condition_failed",
            religious_order_service=UNKNOWN,
        )
        assert status(PLAIN.classify(made)) == WAGE
        for each in fillings(made, ["religious_order_service"]):
            assert contradictory(PLAIN.classify(each))

    @settings(max_examples=300, deadline=None)
    @given(partly_recorded(), st.sampled_from([0, 147]))
    def test_a_prior_stands_in_only_for_facts(self, case, share):
        """No filling leaves a question that a prior can't answer, and a
        share is noncovered only if no filling is self-employment."""
        made, unknown = case
        result = PLAIN.classify(made)
        waiting = {reason.exclusion_id for reason in result.reasons} - {None}
        if contradictory(result) or status(result) != OPEN or not waiting:
            return
        applied = classifier(
            prior(share, included=waiting, cell={"age": made.fact("age")})
        ).classify(made)
        if ReasonCode.PRIOR_APPLIED not in codes(applied):
            assert status(applied) == OPEN
            return
        filled = [PLAIN.classify(each) for each in fillings(made, unknown)]
        kept = [each for each in filled if not contradictory(each)]
        never = UNRESOLVED_REASONS - {
            ReasonCode.FACT_MISSING,
            ReasonCode.EXCLUSION_NOT_RULED_OUT,
            ReasonCode.CASE_NOT_EXPRESSED,
            ReasonCode.NO_PRIOR_FITS,
            ReasonCode.SELF_EMPLOYMENT_FACTS_MISSING,
        }
        assert not [each for each in kept if codes(each) & never]
        if applied.numerators.noncovered:
            assert SELF not in {status(each) for each in kept}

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

    # The Northern Mariana Islands are inside the United States from 1987.
    @example(component(1987, place_of_work="northern_mariana_islands"))
    @settings(max_examples=200, deadline=None)
    @given(components())
    def test_every_result_has_a_reason_that_fits_it(self, made):
        """Nothing raises, and a wage is covered only with nothing open."""
        result = PLAIN.classify(made)
        answer = status(result)
        assert (answer == OPEN) is bool(codes(result) & UNRESOLVED_REASONS)
        if answer == WAGE:
            inside = {"united_states", "guam"}
            if made.income_year >= 1987:
                inside.add("northern_mariana_islands")
            assert made.fact("place_of_work") in inside
        if ReasonCode.NO_EXCLUSION_APPLIES in codes(result):
            standings = {f.standing for f in PLAIN.findings(made).values()}
            assert standings == {Standing.RULED_OUT}
            # The status is recorded, or the other facts leave no other.
            if made.fact("employee_status") != "employee":
                other = made.with_facts({"employee_status": "not_employee"})
                assert contradictory(PLAIN.classify(other))
        elif answer == WAGE:
            # A clause, or the split of a mixed job, counts the work in.
            assert ReasonCode.COVERAGE_ESTABLISHED in codes(result)
        if result.covered_in_any_case_cents:
            (left,) = codes(result) & UNRESOLVED_REASONS
            assert left is ReasonCode.QUARTERLY_PAY_UNKNOWN

    @pytest.mark.parametrize(
        "facts",
        [
            {"common_law_employee": True},
            {"common_law_employee": False, "statutory_homeworker": True},
            {
                "common_law_employee": UNKNOWN,
                "religious_order_service": "third_party",
            },
        ],
    )
    @pytest.mark.parametrize("cents", [0, 20_000_00])
    def test_an_employee_whose_status_nobody_recorded(self, facts, cents):
        """410(j)(2) and (3)(C) make the first two employees. The third is
        a member of an order in ordinary employment outside it."""
        made = component(1968, cents, employee_status=UNKNOWN, **facts)
        low = cents == 0 and "statutory_homeworker" in facts
        home = cents and "statutory_homeworker" in facts
        # To 1977 a home worker's limit was one for each quarter.
        expected = NOT if low else OPEN if home else WAGE
        assert status(PLAIN.classify(made)) == expected
        later = replace(made, income_year=2000)
        assert status(PLAIN.classify(later)) == (NOT if low else WAGE)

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
        councillor = {
            **_COUNCIL,
            **_AT_SCHOOL,
            "tribal_coverage_agreement": "in_effect",
            "enrollment": UNKNOWN,
            "statutory_homeworker": UNKNOWN,
            "common_law_employee": False,
        }
        cell = {"government_level": "tribal"}
        for included, applied in (
            (("homework_pay",), True),
            (("homework_pay", "students"), False),
        ):
            result = self.classify(
                component(2020, 80_00, **councillor),
                included=included,
                cell=cell,
            )
            assert (ReasonCode.PRIOR_APPLIED in codes(result)) is applied
            assert (code in codes(result)) is not applied

    @pytest.mark.parametrize(
        ("made", "included", "code"),
        [
            # 409(a)(14) on a cooperative exempt under 521 is an open
            # question. The exemption isn't recorded.
            (
                component(2022, 99_99, employer_exempt_status=UNKNOWN),
                "nonprofit_pay",
                ReasonCode.LAW_OPEN,
            ),
            # Tips of $240 can be spread over months of $20.
            (
                component(2023, 240_00, tip_income=UNKNOWN),
                "tips_pay",
                ReasonCode.QUARTERLY_PAY_UNKNOWN,
            ),
            # The form of the pay is missing, and so is the quarter's pay.
            (
                component(1980, 60_00, **_HOME, pay_form=UNKNOWN),
                "domestic_pay",
                ReasonCode.QUARTERLY_PAY_UNKNOWN,
            ),
            (
                component(2022, 50_00, single=UNKNOWN, **_SMALL),
                "nonprofit_pay",
                ReasonCode.EMPLOYER_PAY_INCOMPLETE,
            ),
            # Domestic pay of 1994 counts by the quarter too.
            (
                component(1994, 150_00, work_setting=UNKNOWN),
                "domestic_pay",
                ReasonCode.QUARTERLY_PAY_UNKNOWN,
            ),
            # A State worker who's no member is excluded to 1 July 1991.
            (
                component(
                    1991,
                    **_STATE,
                    public_retirement_system_participation=UNKNOWN,
                    section_218_coverage=UNKNOWN,
                ),
                "state_local",
                ReasonCode.MIDYEAR_RULES_DISAGREE,
            ),
            # A practitioner whom somebody employs.
            (
                component(2022, ministerial_service=UNKNOWN),
                "ministers_and_orders",
                ReasonCode.LAW_OPEN,
            ),
            # Fees that the 1968 election may have taken out of 411(c)(2)(E).
            (
                component(
                    2000,
                    **_FEES,
                    public_office_1968_exemption_election=UNKNOWN,
                ),
                "state_local",
                ReasonCode.LAW_OPEN,
            ),
            # Whether an agreement reaches a student who is a minister.
            (
                component(
                    2000,
                    **{**_STATE, **_COVERED},
                    enrollment="regularly_attending",
                    agricultural_share_arrangement=UNKNOWN,
                ),
                "share_farmers",
                ReasonCode.LAW_OPEN,
            ),
            # What 410(r) means beside another exclusion.
            (
                component(
                    2000, **_TRANSFER, agricultural_share_arrangement=UNKNOWN
                ),
                "share_farmers",
                ReasonCode.LAW_OPEN,
            ),
        ],
    )
    def test_no_prior_covers_a_question_that_the_facts_would_reach(
        self, made, included, code
    ):
        result = self.classify(
            made, included=(included,), cell={"age": made.fact("age")}
        )
        assert status(result) == OPEN
        assert code in codes(result)
        assert ReasonCode.PRIOR_APPLIED not in codes(result)

    def test_a_date_that_changes_nothing_blocks_no_prior(self):
        """The two rows of 1983 say the same of a State's workers."""
        made = component(1983, **{**_STATE, "section_218_coverage": UNKNOWN})
        assert self.classify(made).numerators.noncovered == self.P

    @pytest.mark.parametrize("share", [0, 147, PROBABILITY_DENOMINATOR])
    def test_a_share_that_step_8_would_cover_stays_open(self, share):
        """A share farmer under a State agreement. 418(c)(6)(D) lets the
        agreement cover farm labor, 409(a)(7)(B) asks for the farm's
        spending, and 411(c)(2)(B) counts a share farmer as in business."""
        made = component(
            2020,
            149_99,
            **{**_STATE, **_COVERED, **_MEMBER},
            agricultural_service="other_agricultural_labor",
            agricultural_share_arrangement=True,
            farm_employer_payroll_cents=UNKNOWN,
        )
        for payroll, expected in ((150_00, SELF), (2_500_00, WAGE)):
            told = made.with_facts({"farm_employer_payroll_cents": payroll})
            assert status(PLAIN.classify(told)) == expected
        result = classifier(prior(share, included=("farm_pay",))).classify(
            made
        )
        numbers = result.numerators
        assert numbers.covered_wage == PROBABILITY_DENOMINATOR - share
        assert numbers.unresolved == share
        assert (ReasonCode.PRIOR_SHARE_OPEN in codes(result)) is (share > 0)

    @pytest.mark.parametrize(
        ("facts", "included"),
        [({}, ("students",)), (_MEMBER, ("students", "state_local"))],
    )
    def test_a_state_schools_student_has_no_second_doubt(
        self, facts, included
    ):
        """The students' rows ask about the agreement for such a school, so
        an excluded student is one whom no agreement covers."""
        made = component(
            2000,
            1_200_00,
            **{**_STATE, **_AT_SCHOOL, "section_218_coverage": UNKNOWN},
            **facts,
        )
        for agreement, expected in (("covered", WAGE), ("not_covered", NOT)):
            told = made.with_facts({"section_218_coverage": agreement})
            assert status(PLAIN.classify(told)) == expected
        result = self.classify(made, included=included)
        assert result.numerators.noncovered == self.P
        assert result.numerators.unresolved == 0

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
        assert ReasonCode.EXCLUSION_NEGLIGIBLE in codes(result)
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
