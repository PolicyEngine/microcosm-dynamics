"""Workers at the edges of a few acts, and what covered pay means.

Every worker here is INVENTED. The first part follows acts that count some
work or leave it out from a certain day: domestic work in 1994, fishing
crews, exempt religious sects in 1986 to 1989, the Northern Mariana Islands,
visa classes and student-employees of federal clinics. The second
part holds the pay on which benefit credit and tax part.
"""

import pytest

from populace_dynamics.income_resources.coverage_classifier import (
    CoverageClassifier,
)
from populace_dynamics.income_resources.coverage_conditions import (
    case_truths,
)
from populace_dynamics.income_resources.coverage_exclusions import (
    EXCLUSION_TABLE,
    Standing,
    exclusion_finding,
)
from populace_dynamics.income_resources.coverage_facts import (
    UNKNOWN,
    ClassifierSettings,
    CoverageStatus,
    EarningsComponent,
    PriorTable,
    RareExclusionRule,
    ReasonCode,
    Truth,
    fact_spec,
)
from populace_dynamics.income_resources.coverage_rules import load_registry
from tests.income_resources.test_coverage_conditions import ORDINARY

REGISTRY = load_registry()
CLASSIFIER = CoverageClassifier(
    registry=REGISTRY,
    exclusion_table=EXCLUSION_TABLE,
    settings=ClassifierSettings(RareExclusionRule.strict(), PriorTable(())),
)
WAGE = "covered_wage"
SELF = "covered_self_employment"
NOT = "noncovered"
OPEN = "unresolved"

BOTH_READ = "not_established"
CREDITED = "credited_not_taxed"
TAXED = "taxed_not_credited"
NO_CREDIT = "not_credited_tax_not_established"


def worker(year, cents=6_000_00, *, months=UNKNOWN, single=True, **facts):
    """An ordinary INVENTED worker with these changes."""
    return EarningsComponent(
        component_id="INVENTED-4",
        income_year=year,
        remuneration_type="wage",
        amount_cents=cents,
        all_counted_pay_of_one_employer=single,
        job_months=months,
        facts={**ORDINARY, **facts},
    )


def own_business(year, cents=20_000_00, **facts):
    made = {
        **ORDINARY,
        "employee_status": "not_employee",
        "common_law_employee": False,
        **facts,
    }
    return EarningsComponent(
        component_id="INVENTED-5",
        income_year=year,
        remuneration_type="self_employment",
        amount_cents=cents,
        all_counted_pay_of_one_employer=True,
        job_months=UNKNOWN,
        facts=made,
    )


def answer(made):
    result = CLASSIFIER.classify(made)
    (only,) = [s.value for s in CoverageStatus if result.numerators.of(s)]
    return only


def codes(made):
    return {reason.code for reason in CLASSIFIER.classify(made).reasons}


def mark(made):
    return CLASSIFIER.classify(made).credit_and_tax.value


HOME = {"work_setting": "private_home_domestic"}


def on_a_farm(payroll_cents):
    """Domestic work in the home on a farm operated for profit."""
    return {
        "work_setting": "farm_home_domestic",
        "agricultural_service": "other_agricultural_labor",
        "farm_employer_payroll_cents": payroll_cents,
    }


class TestDomesticWorkIn1994:
    """Public Law 103-387 section 2(a)(4)."""

    @pytest.mark.parametrize(
        ("cents", "expected", "sure"),
        [
            (49_99, NOT, 0),
            (120_00, OPEN, 0),
            (199_96, OPEN, 0),
            (199_97, OPEN, 50_00),
            (500_00, OPEN, 350_03),
            (999_99, OPEN, 850_02),
            (1_000_00, WAGE, 0),
            (1_200_00, WAGE, 0),
        ],
    )
    def test_pay_under_1000_counts_by_the_quarter(self, cents, expected, sure):
        """The credit goes by the law "without regard to such amendments":
        a quarter's cash counts from $50."""
        made = worker(1994, cents, **HOME)
        found = CLASSIFIER.classify(made)
        assert answer(made) == expected
        assert found.covered_in_any_case_cents == sure
        assert (ReasonCode.QUARTERLY_PAY_UNKNOWN in codes(made)) == (
            expected == OPEN
        )
        assert ReasonCode.LAW_OPEN not in codes(made)

    @pytest.mark.parametrize("year", [1993, 1995])
    def test_the_credit_is_for_1994_alone(self, year):
        made = worker(year, 500_00, **HOME)
        assert answer(made) == {1993: OPEN, 1995: NOT}[year]
        assert mark(made) == BOTH_READ

    @pytest.mark.parametrize(
        ("cents", "payroll", "expected"),
        [
            (200_00, 1_000_00, WAGE),
            (150_00, 1_000_00, WAGE),
            (149_99, 1_000_00, NOT),
            (100_00, 1_000_00, NOT),
            (30_00, 1_000_00, NOT),
            (30_00, 5_000_00, WAGE),
            (30_00, 2_500_00, WAGE),
            (30_00, 2_499_99, NOT),
            (100_00, UNKNOWN, OPEN),
            (1_400_00, 2_000_00, WAGE),
        ],
    )
    def test_in_a_farm_home_the_farm_limit_decides(
        self, cents, payroll, expected
    ):
        """Former 409(a)(6)(B) left service described in 410(f)(5) to
        409(a)(7)(B): $150 in the year, or $2,500 of farm payroll."""
        made = worker(1994, cents, **on_a_farm(payroll))
        assert answer(made) == expected
        assert ReasonCode.LAW_OPEN not in codes(made)

    def test_pay_in_kind_is_out_whatever_its_value(self):
        for place in (HOME, on_a_farm(9_000_00)):
            for cents in (500_00, 3_000_00):
                made = worker(1994, cents, **place, pay_form="noncash")
                assert answer(made) == NOT


_BOAT = {
    "industry": "fishing",
    "occupation": "fisher",
    "craft_service": "american_craft",
    "fishing_catch_share_arrangement": "meets_former_test",
}


def crew(year, *, fica=False, months=UNKNOWN, **facts):
    return worker(
        year,
        9_000_00,
        months=months,
        **{**_BOAT, "payor_treated_as_fica": fica, **facts},
    )


def childs(year, age, **more):
    """A child on a parent's boat."""
    return crew(year, age=age, family_relationship="child", **more)


SPRING = (1, 2, 3)
SUMMER = (5, 6, 7)


class TestFishingCrewsTo1988:
    """Public Law 94-455 section 1207(f)(4) and Public Law 99-272 section
    13303(c)(2)."""

    @pytest.mark.parametrize(
        "year", [1968, 1975, 1976, 1977, 1980, 1985, 1988]
    )
    def test_a_share_is_self_employment_income(self, year):
        assert answer(crew(year)) == SELF

    @pytest.mark.parametrize(
        ("year", "months", "expected"),
        [
            (1968, UNKNOWN, WAGE),
            (1975, UNKNOWN, WAGE),
            (1976, SPRING, OPEN),
            (1976, UNKNOWN, OPEN),
            (1976, (10, 11), OPEN),
            (1976, (11, 12), SELF),
            (1977, UNKNOWN, SELF),
            (1985, UNKNOWN, SELF),
            (1988, UNKNOWN, SELF),
        ],
    )
    def test_a_share_treated_as_taxed_before_october_1976_is_wages(
        self, year, months, expected
    ):
        """Section 1207(f)(4)(B): a share received before 4 October 1976."""
        assert answer(crew(year, fica=True, months=months)) == expected

    def test_the_later_test_reaches_pay_from_1985_not_treated_as_taxed(self):
        """Public Law 104-188 section 1116(a)(3)(A)(ii)."""
        extra = {"fishing_catch_share_arrangement": "meets_current_test_only"}
        for year, fica, expected in (
            (1984, False, WAGE),
            (1985, False, SELF),
            (1985, True, WAGE),
            (1988, False, SELF),
            (1988, True, WAGE),
            (1988, UNKNOWN, OPEN),
        ):
            assert answer(crew(year, fica=fica, **extra)) == expected

    @pytest.mark.parametrize(
        ("made", "expected"),
        [
            # A son of 19, and a nephew of 19.
            (childs(1987, 19), NOT),
            (childs(1986, 19, months=SUMMER), NOT),
            (childs(1986, 19, months=SPRING), OPEN),
            (childs(1986, 19), OPEN),
            (childs(1980, 19), OPEN),
            (crew(1987, age=19), SELF),
            (crew(1980, age=19), SELF),
            # Over the age.
            (childs(1987, 24), SELF),
            (childs(1980, 24), SELF),
            # Under 18 in 1988.
            (childs(1988, 17), NOT),
            (childs(1988, 19), SELF),
            # The share was treated as taxed before the act of 1976.
            (childs(1975, 19, fica=True), NOT),
            # A corporation is nobody's parent.
            (childs(1987, 19, incorporation="corporation"), SELF),
        ],
    )
    def test_a_parents_boat(self, made, expected):
        assert answer(made) == expected

    def test_a_childs_share_before_april_1986_is_a_question_of_law(self):
        made = childs(1980, 19)
        assert ReasonCode.LAW_OPEN in codes(made)
        assert ReasonCode.FACT_MISSING not in codes(made)
        assert ReasonCode.LAW_OPEN not in codes(crew(1980))


class TestFishingCrewsWithPayInKind:
    """The act of 1976 barred "any cash remuneration" beside the share. For
    pay from 1985 Public Law 104-188 section 1116(a)(2)(B) and (3)(A) bar "any
    additional compensation", unless the payor treated the pay as taxed, and
    from 1995 whatever the payor did."""

    IN_KIND = {"fishing_catch_share_arrangement": "meets_former_test_only"}

    @pytest.mark.parametrize(
        ("year", "fica", "expected"),
        [
            (1970, False, SELF),
            (1984, False, SELF),
            (1984, True, SELF),
            (1984, UNKNOWN, SELF),
            (1985, False, WAGE),
            (1985, True, SELF),
            (1985, UNKNOWN, OPEN),
            (1988, False, WAGE),
            (1988, True, SELF),
            (1989, False, WAGE),
            (1989, True, SELF),
            (1994, False, WAGE),
            (1994, True, SELF),
            (1994, UNKNOWN, OPEN),
            (1995, False, WAGE),
            (1995, True, WAGE),
            (2020, UNKNOWN, WAGE),
        ],
    )
    def test_goods_beside_the_share(self, year, fica, expected):
        assert answer(crew(year, fica=fica, **self.IN_KIND)) == expected

    def test_the_share_alone_stays_self_employment(self):
        for year in (1984, 1985, 1994, 1995, 2020):
            for fica in (True, False, UNKNOWN):
                assert answer(crew(year, fica=fica)) == SELF

    @pytest.mark.parametrize(
        ("made", "expected"),
        [
            # 410(a)(10): a student at the school that owns the boat.
            (
                crew(
                    2020,
                    **IN_KIND,
                    enrollment="regularly_attending",
                    employer_school_nexus="own_school",
                    statutory_student_service=True,
                ),
                NOT,
            ),
            # 410(a)(3)(A): a child on a parent's boat, or a corporation's.
            (childs(2020, 16, **IN_KIND), NOT),
            (childs(2020, 16, **IN_KIND, incorporation="corporation"), WAGE),
            # Before 7 April 1986, 410(a)(20) reached a child's share too, if
            # its own test held.
            (childs(1985, 19, **IN_KIND), NOT),
            (childs(1985, 19, fica=True, **IN_KIND), OPEN),
        ],
    )
    def test_the_other_exclusions_then_decide(self, made, expected):
        assert answer(made) == expected

    def test_the_values_say_what_each_test_bars(self):
        """26 U.S.C. 3121(b)(20)(A) still bars cash alone."""
        values = fact_spec("fishing_catch_share_arrangement").values
        assert "in cash or in kind" in values["meets_former_test"]
        words = values["meets_former_test_only"]
        assert '"any cash remuneration"' in words
        assert '"any additional compensation"' in words
        assert "3121(b)(20)(A)" in words


class TestAChildOnACorporationsBoat:
    """42 U.S.C. 410(a)(3)(A) and (20): a child "in the employ of his father
    or mother" isn't one whom a corporation employs."""

    @pytest.mark.parametrize("year", [1987, 1989, 1994, 1995, 2020])
    @pytest.mark.parametrize("fica", [True, False])
    def test_the_share_is_self_employment_income(self, year, fica):
        made = childs(year, 16, fica=fica)
        for owner, expected in (
            ("not_corporation", NOT),
            ("corporation", SELF),
            (UNKNOWN, OPEN),
        ):
            assert answer(made.with_facts({"incorporation": owner})) == (
                expected
            )

    def test_an_age_above_the_limit_needs_no_owner(self):
        for year in (1990, 2020):
            assert answer(childs(year, 19, incorporation=UNKNOWN)) == SELF


class TestReligiousSectsIn1986To1989:
    """26 U.S.C. 1402(g)(5), Public Law 99-514 section 1882(a)."""

    @pytest.mark.parametrize("year", range(1985, 1992))
    def test_the_members_own_business_is_exempt(self, year):
        assert answer(own_business(year, sect_exemption_1402g=True)) == NOT
        assert answer(own_business(year)) == SELF

    @pytest.mark.parametrize(
        ("year", "months", "expected"),
        [
            (1985, UNKNOWN, OPEN),
            (1986, SUMMER, OPEN),
            (1986, UNKNOWN, OPEN),
            (1986, (11, 12), SELF),
            (1987, UNKNOWN, SELF),
            (1989, UNKNOWN, SELF),
            (1990, UNKNOWN, NOT),
        ],
    )
    def test_the_limit_on_church_income_binds_from_its_enactment(
        self, year, months, expected
    ):
        made = worker(
            year,
            months=months,
            employer_exempt_status="section_501c3",
            electing_church_service="electing_church",
            sect_exemption_1402g=True,
        )
        assert answer(made) == expected


_SAIPAN = {
    "place_of_work": "northern_mariana_islands",
    "country_of_residence": "northern_mariana_islands",
}
_FOREIGNER = {
    "citizenship": "not_us_citizen",
    "nonresident_alien_status": "nonresident_alien",
}


class TestNorthernMarianaIslands:
    """Section 606(b) of the Covenant, as Public Law 98-213 section 9
    amended it: from 1987 the law applies there as it does to Guam."""

    @pytest.mark.parametrize(
        ("year", "expected"),
        [(1980, NOT), (1986, NOT), (1987, SELF), (1995, SELF), (2025, SELF)],
    )
    def test_a_resident_aliens_own_shop(self, year, expected):
        assert answer(own_business(year, **_SAIPAN, **_FOREIGNER)) == expected
        guam = {
            "place_of_work": "guam",
            "country_of_residence": "guam",
            **_FOREIGNER,
        }
        assert answer(own_business(year, **guam)) == SELF

    def test_a_clerk_in_a_private_shop(self):
        for year, expected in ((1986, OPEN), (1987, WAGE), (1995, WAGE)):
            assert answer(worker(year, **_SAIPAN)) == expected
        for made in (worker(1995, **_SAIPAN, **_FOREIGNER),):
            assert answer(made) == WAGE

    def test_a_resident_alien_minister(self):
        for year, expected in ((1986, NOT), (1987, SELF), (2020, SELF)):
            made = own_business(
                year, **_SAIPAN, **_FOREIGNER, ministerial_service="minister"
            )
            assert answer(made) == expected

    def test_a_citizen_working_for_a_foreign_government(self):
        """410(a)(11) and 411(c)(2)(C): inside the United States a citizen's
        work is covered as self-employment."""
        consulate = {
            "government_level": "foreign_government",
            "foreign_government_service": "direct",
            "american_employer": False,
        }
        for year, expected in ((1986, NOT), (1987, SELF)):
            assert answer(worker(year, **_SAIPAN, **consulate)) == expected


_STUDENT = {
    **_FOREIGNER,
    "country_of_residence": "other_country",
    "visa_purpose_service": True,
}


class TestVisaClassesByTheirDates:
    """42 U.S.C. 410(a)(19) and 8 U.S.C. 1101(a)(15)(F), (M) and (Q)."""

    def test_a_vocational_student_before_june_1982_is_in_class_f(self):
        early = worker(1980, **_STUDENT, visa_status="f1")
        assert answer(early) == NOT
        for made in (
            worker(1980, **_STUDENT, visa_status="m1"),
            worker(1982, months=(3, 4, 5), **_STUDENT, visa_status="m1"),
            # A recorded class holds for all the work.
            worker(1982, months=(5, 6), **_STUDENT, visa_status="m1"),
            worker(1982, months=(3, 9), **_STUDENT, visa_status="m1"),
        ):
            assert ReasonCode.FACTS_CONTRADICT in codes(made)
        for made in (
            worker(1982, months=(6, 7), **_STUDENT, visa_status="m1"),
            worker(1982, **_STUDENT, visa_status="m1"),
            worker(1983, **_STUDENT, visa_status="m1"),
        ):
            assert ReasonCode.FACTS_CONTRADICT not in codes(made)
        assert answer(worker(1983, **_STUDENT, visa_status="m1")) == WAGE

    def test_class_q_begins_in_october_1991(self):
        for year, months, contradicts in (
            (1990, UNKNOWN, True),
            (1991, (8, 9), True),
            (1991, (9, 10), True),
            (1991, (10, 11), False),
            (1991, UNKNOWN, False),
            (1992, UNKNOWN, False),
        ):
            made = worker(year, months=months, **_STUDENT, visa_status="q1")
            assert (ReasonCode.FACTS_CONTRADICT in codes(made)) == contradicts
        assert answer(worker(1993, **_STUDENT, visa_status="q1")) == WAGE
        assert answer(worker(1996, **_STUDENT, visa_status="q1")) == NOT

    @pytest.mark.parametrize(
        ("value", "subparagraph", "since"),
        [
            # Public Law 107-274 section 2: a commuter from Canada or Mexico.
            ("f1", "(F)(iii)", "2 November 2002"),
            ("m1", "(M)(iii)", "2 November 2002"),
            # Public Law 105-319 section 2(b)(1): a trainee.
            ("q1", "(Q)(ii)(I)", "30 October 1998"),
        ],
    )
    def test_a_later_part_of_a_class_belongs_to_it(
        self, value, subparagraph, since
    ):
        """410(a)(19) names the subparagraphs whole. A student's spouse is in
        none of them, and work without permission has no such purpose."""
        words = fact_spec("visa_status").values[value]
        assert subparagraph in words and since in words
        admitted = worker(2005, **_STUDENT, visa_status=value)
        assert answer(admitted) == NOT
        without = admitted.with_facts({"visa_purpose_service": False})
        assert answer(without) == WAGE
        spouse = admitted.with_facts(
            {
                "visa_status": "other_nonimmigrant",
                "visa_purpose_service": False,
            }
        )
        assert answer(spouse) == WAGE


class TestStudentEmployeesOfFederalClinics:
    """5 U.S.C. 5351(2) and 42 U.S.C. 410(a)(6)(B): a hospital, a clinic or
    a medical or dental laboratory that an agency operates."""

    @pytest.mark.parametrize("year", [1970, 1975, 1984, 1990, 2020])
    def test_the_rows_name_clinics_and_laboratories(self, year):
        made = worker(
            year,
            government_level="federal",
            federal_service_kind="hospital_student",
        )
        assert answer(made) == NOT
        (rule,) = REGISTRY.lookup("federal_retirement_service", year)
        (case,) = [
            c
            for c in rule.cases
            if c["case_id"] == "federal_hospital_student_employee"
        ]
        words = " ".join(case["when"].values())
        assert "hospital, clinic, or medical or dental laboratory" in words
        assert (
            case_truths(rule, made)["federal_hospital_student_employee"]
            is Truth.TRUE
        )

    @pytest.mark.parametrize("year", [1975, 1990])
    def test_a_resident_or_an_office_student_is_other_work(self, year):
        made = worker(year, government_level="federal")
        (rule,) = REGISTRY.lookup("federal_retirement_service", year)
        assert (
            case_truths(rule, made)["federal_hospital_student_employee"]
            is Truth.FALSE
        )


def test_a_nonrailroad_employer_leaves_railroad_work_unlikely():
    """26 U.S.C. 3231(c) and (d)(1): a contractor's trackman whom the
    railroad directs, or an official of a railway labor organization."""
    for facts in (
        {"railroad_covered_employer": False},
        {"railroad_covered_employer": UNKNOWN, "industry": "agriculture"},
    ):
        made = worker(1990, railroad_covered_service=UNKNOWN, **facts)
        found = exclusion_finding("railroad", made, REGISTRY, EXCLUSION_TABLE)
        assert found.standing is Standing.UNLIKELY
        cited = {
            citation.capture
            for entry in found.entries
            for citation in entry.citations
        }
        assert "uscode_2024_26_3231_a_d.txt" in cited
    trackman = worker(
        1990, railroad_covered_employer=False, railroad_covered_service=True
    )
    assert answer(trackman) == NOT


COOPERATIVE = {"employer_exempt_status": "section_521_cooperative"}
TRUST = {"employer_exempt_status": "section_401a_trust"}
LODGE = {"employer_exempt_status": "other_501a"}
SECT = {"sect_exemption_1402g": True}
CHURCH = {
    "employer_exempt_status": "section_501c3",
    "electing_church_service": "electing_church",
}

#: The act behind each mark: pay, status and mark on both sides of a line.
MARKS = {
    "domestic work in 1994 (Public Law 103-387 section 2(a)(4))": [
        (worker(1994, 999_99, **HOME), OPEN, CREDITED),
        (worker(1994, 1_000_00, **HOME), WAGE, BOTH_READ),
        (worker(1994, 200_00, **on_a_farm(1_000_00)), WAGE, CREDITED),
        (worker(1994, 30_00, **on_a_farm(5_000_00)), WAGE, CREDITED),
        (worker(1994, 999_99, **on_a_farm(0)), WAGE, CREDITED),
        (worker(1994, 1_000_00, **on_a_farm(0)), WAGE, BOTH_READ),
        (worker(1993, 200_00, **on_a_farm(1_000_00)), WAGE, BOTH_READ),
        # Pay that isn't covered earns no credit.
        (worker(1994, 40_00, **HOME), NOT, BOTH_READ),
        (worker(1994, 500_00, **HOME, pay_form="noncash"), NOT, BOTH_READ),
        # The rest of the pay isn't on record.
        (worker(1994, 500_00, single=False, **HOME), OPEN, BOTH_READ),
        # Work on the farm itself is no domestic work.
        (
            worker(
                1994,
                200_00,
                agricultural_service="other_agricultural_labor",
                farm_employer_payroll_cents=1_000_00,
            ),
            WAGE,
            BOTH_READ,
        ),
    ],
    "a farmers' cooperative (26 U.S.C. 3121(a)(16))": [
        (worker(1978, 99_99, **COOPERATIVE), OPEN, CREDITED),
        (worker(2020, 99_99, **COOPERATIVE), OPEN, CREDITED),
        (worker(1978, 100_00, **COOPERATIVE), WAGE, BOTH_READ),
        (worker(1977, 240_00, **COOPERATIVE), OPEN, BOTH_READ),
    ],
    "a pension trust (26 U.S.C. 3121(a)(16), 42 U.S.C. 409(a)(14))": [
        (worker(1978, 99_99, **TRUST), NOT, TAXED),
        (worker(1984, 99_99, **TRUST), NOT, TAXED),
        (worker(2020, 99_99, **TRUST), NOT, TAXED),
        (worker(2020, 100_00, **TRUST), WAGE, BOTH_READ),
        # Another exempt organization's limit is the same in both laws.
        (worker(2020, 99_99, **LODGE), NOT, BOTH_READ),
        # Another exclusion holds for the tax too, or may.
        (
            worker(
                2020,
                99_99,
                **TRUST,
                citizenship="not_us_citizen",
                nonresident_alien_status="nonresident_alien",
                visa_status="j1",
                visa_purpose_service=True,
            ),
            NOT,
            BOTH_READ,
        ),
        (worker(2020, 99_99, **TRUST, tip_income=UNKNOWN), OPEN, BOTH_READ),
    ],
    "an exempt religious sect (42 U.S.C. 402(v), 26 U.S.C. 3127)": [
        (worker(1980, **SECT), WAGE, TAXED),
        (worker(1988, **SECT), WAGE, TAXED),
        (worker(1989, **SECT), WAGE, NO_CREDIT),
        (worker(2020, **SECT), WAGE, NO_CREDIT),
        (worker(2020), WAGE, BOTH_READ),
        (worker(2020, sect_exemption_1402g=UNKNOWN), WAGE, BOTH_READ),
        (own_business(2020, **SECT), NOT, BOTH_READ),
        (worker(1987, **CHURCH, **SECT), SELF, TAXED),
        (worker(1989, **CHURCH, **SECT), SELF, TAXED),
        (worker(1989, **CHURCH), SELF, BOTH_READ),
        (worker(1990, **CHURCH, **SECT), NOT, BOTH_READ),
        # Neither law counts this pay.
        (worker(1994, 500_00, **HOME, **SECT), OPEN, NO_CREDIT),
        (worker(1980, 99_99, **COOPERATIVE, **SECT), OPEN, NO_CREDIT),
    ],
}


class TestCreditAndTax:
    @pytest.mark.parametrize("act", MARKS)
    def test_the_mark_on_both_sides_of_each_line(self, act):
        for made, expected, says in MARKS[act]:
            assert (answer(made), mark(made)) == (expected, says)

    @pytest.mark.parametrize("act", MARKS)
    def test_a_mark_comes_with_its_clause(self, act):
        for made, _, says in MARKS[act]:
            cited = [
                reason
                for reason in CLASSIFIER.classify(made).reasons
                if reason.code.value == "credit_and_tax_part"
            ]
            assert len(cited) == (says != BOTH_READ)
            assert all(reason.clause and reason.detail for reason in cited)

    def test_a_record_that_cant_be_true_has_no_mark(self):
        made = worker(
            1994, 500_00, **HOME, **{**_FOREIGNER, "citizenship": "us_citizen"}
        )
        assert ReasonCode.FACTS_CONTRADICT in codes(made)
        assert mark(made) == BOTH_READ
