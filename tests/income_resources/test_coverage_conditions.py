"""Every case of the coverage rules against its condition over facts.

Every worker here is INVENTED. The tests read the committed rule registry
and open no survey record.
"""

import itertools
from dataclasses import replace
from datetime import date

import pytest
from hypothesis import given
from hypothesis import strategies as st

from populace_dynamics.income_resources import coverage_conditions
from populace_dynamics.income_resources.coverage_conditions import (
    CONDITIONS,
    EMPLOYEE,
    MAPPED_FAMILIES,
    NOT_AN_EMPLOYEE_UNDER_3508,
    UNMAPPED_FAMILIES,
    AnyOf,
    ConditionMappingError,
    CountedPay,
    Every,
    FactIs,
    Not,
    ServedBefore,
    YearPayFromEmployer,
    Younger,
    case_truths,
    check_conditions,
    condition,
    counted_range,
    evaluate,
    family_entry,
    reachable_outcomes,
    row_segments,
    unexpressed_cases,
    words_digest,
)
from populace_dynamics.income_resources.coverage_facts import (
    EXCLUSIONS,
    FACTS,
    UNKNOWN,
    EarningsComponent,
    FactKind,
    ServiceSpan,
    Truth,
)
from populace_dynamics.income_resources.coverage_limits import (
    LimitAnswer,
    pay_limit,
    pay_limit_finding,
)
from populace_dynamics.income_resources.coverage_rules import load_registry

REGISTRY = load_registry()
RULES = {rule.rule_id: rule for rule in REGISTRY.rules}
MAPPED_RULES = tuple(
    rule for rule in REGISTRY.rules if rule.family in MAPPED_FAMILIES
)
CASES = tuple(
    (rule.rule_id, case["case_id"])
    for rule in MAPPED_RULES
    for case in rule.cases
)

#: An INVENTED worker with every fact recorded: an adult U.S. citizen with
#: a cash wage from an unincorporated private business.
ORDINARY = {
    "age": 40,
    "agricultural_service": "none",
    "agricultural_share_arrangement": False,
    "american_employer": True,
    "canada_ministry_certificate": False,
    "cash_equivalent_transfer_date": "no_such_transfer",
    "citizenship": "us_citizen",
    "civil_service_system_required": False,
    "college_club_service": "none",
    "common_law_employee": True,
    "communist_organization_registration": "none",
    "country_of_residence": "united_states",
    "covered_transportation_service": False,
    "craft_service": "none",
    "days_of_agricultural_work": 0,
    "direct_seller_contract": False,
    "domestic_principal_occupation": False,
    "earlier_official_service": False,
    "electing_church_service": "none",
    "election_work": False,
    "election_worker_agreement_term": "none",
    "employee_status": "employee",
    "employer_exempt_status": "not_exempt",
    "employer_school_nexus": "none",
    "enrollment": "not_enrolled",
    "family_relationship": "none",
    "farm_employer_payroll_cents": 0,
    "federal_pre1984_link": "none",
    "federal_retirement_coverage": "none",
    "federal_service_kind": "other_civilian",
    "fers_or_fsps_election": False,
    "fishing_catch_share_arrangement": "none",
    "fishing_rights_income": "none",
    "foreign_government_service": "none",
    "government_level": "private",
    "incorporation": "not_corporation",
    "industry": "retail_trade",
    "international_organization_service": "none",
    "minister_exemption_1402e": "none",
    "ministerial_service": "none",
    "mixed_work_in_job": "one_kind",
    "newspaper_distributor_contract": False,
    "newspaper_service_arrangement": "none",
    "nonprofit_coverage_request": "none",
    "nonprofit_coverage_waiver": "none",
    "nonprofit_employee_concurrence": "reached",
    "nonresident_alien_status": "not_nonresident_alien",
    "occupation": "other_sales",
    "order_coverage_election": "none",
    "parent_care_exception": False,
    "pay_form": "cash",
    "payor_treated_as_fica": True,
    "place_of_work": "united_states",
    "public_office_1968_exemption_election": False,
    "public_office_fee_basis": False,
    "public_office_functions": False,
    "public_retirement_system_participation": "not_qualified_member",
    "railroad_covered_employer": False,
    "real_estate_agent_contract": False,
    "railroad_covered_service": False,
    "religious_order_service": "none",
    "sect_exemption_1402g": False,
    "section_218_coverage": "not_covered",
    "social_security_agreement_coverage": "none",
    "state_local_service_kind": "other",
    "state_of_residence": "OH",
    "statutory_homeworker": False,
    "statutory_student_service": False,
    "student_criteria_from_2024": False,
    "student_nurse_service": "none",
    "temporary_farm_admission": "neither",
    "tip_income": False,
    "trade_or_business": "own_business",
    "transferred_under_section_3582": False,
    "tribal_council_service": "none",
    "tribal_coverage_agreement": "none",
    "tribal_federal_recognition": False,
    "tribal_taxes_timely_paid": False,
    "visa_purpose_service": False,
    "visa_status": "not_nonimmigrant",
    "work_setting": "employer_business",
}


def worker(year=2000, months=UNKNOWN, cents=5_000_00, single=True, **facts):
    """The ordinary worker with these changes."""
    return EarningsComponent(
        component_id="INVENTED-1",
        income_year=year,
        remuneration_type="wage",
        amount_cents=cents,
        all_counted_pay_of_one_employer=single,
        job_months=months,
        facts={**ORDINARY, **facts},
    )


def bare(year=2000, cents=5_000_00, single=UNKNOWN, **facts):
    """A worker of whom only these facts are recorded."""
    made = worker(year=year, cents=cents, single=single)
    return replace(made, facts=facts)


def tried_values(tree, name):
    """The values that a condition tells apart, and one other of each."""
    spec = FACTS[name]
    if spec.kind is FactKind.WHOLE_NUMBER:
        edges = {
            edge
            for node in tree.walk()
            for edge in (
                (node.age,)
                if isinstance(node, Younger) and name == "age"
                else ()
            )
        }
        return tuple(sorted({v for e in edges for v in (e - 1, e, e + 1)}))
    named = {
        value
        for node in tree.walk()
        if isinstance(node, FactIs) and node.name == name
        for value in (*node.values, *node.open_values)
    }
    others = [value for value in spec.domain() if value not in named]
    if name == "pay_form" or not named:
        # An amount's leaf reads it and names no value.
        return spec.domain()
    return (*(v for v in spec.domain() if v in named), *others[:1])


def years_of(rule):
    """Years at both ends of a row and around each date its cases name."""
    first, last = rule.effective_start.year, rule.effective_end.year
    cuts = {
        day.year + step
        for case in rule.cases
        for day in condition(rule.rule_id, case["case_id"]).boundaries
        for step in (-1, 0, 1)
    }
    return sorted({first, last, *(y for y in cuts if first <= y <= last)})


class TestMapping:
    def test_the_registry_and_the_conditions_agree(self):
        check_conditions(REGISTRY)

    def test_every_case_has_one_condition(self):
        assert set(CASES) == {
            (rule_id, case_id)
            for rule_id, cases in CONDITIONS.items()
            for case_id in cases
        }
        assert MAPPED_FAMILIES | UNMAPPED_FAMILIES.keys() == set(
            REGISTRY.families
        )
        assert not MAPPED_FAMILIES & UNMAPPED_FAMILIES.keys()

    @staticmethod
    def with_rule(changed):
        return replace(
            REGISTRY,
            rules=tuple(
                changed if rule.rule_id == changed.rule_id else rule
                for rule in REGISTRY.rules
            ),
        )

    @pytest.mark.parametrize("rule", MAPPED_RULES, ids=lambda r: r.rule_id)
    def test_a_new_case_without_a_condition_is_refused(self, rule):
        case = {
            "case_id": "invented_case",
            "precedence": len(rule.cases) + 1,
            "when": {rule.trigger_facts[0]: "INVENTED words"},
            "consequence": "open",
        }
        changed = replace(rule, cases=(*rule.cases, case))
        with pytest.raises(ConditionMappingError, match="invented_case"):
            check_conditions(self.with_rule(changed))

    @pytest.mark.parametrize(
        "rule", [r for r in MAPPED_RULES if r.cases], ids=lambda r: r.rule_id
    )
    def test_changed_words_and_lost_cases_are_refused(self, rule):
        first = dict(rule.cases[0])
        name = next(iter(first["when"]))
        first["when"] = {**first["when"], name: "INVENTED other words"}
        changed = replace(rule, cases=(first, *rule.cases[1:]))
        assert words_digest(changed) != words_digest(rule)
        with pytest.raises(ConditionMappingError, match="reviewed"):
            check_conditions(self.with_rule(changed))
        lost = replace(rule, cases=rule.cases[1:])
        with pytest.raises(ConditionMappingError, match="no such case"):
            check_conditions(self.with_rule(lost))

    def test_new_and_lost_families_and_rows_are_refused(self):
        rule = RULES["railroad_1968_2026"]
        family = replace(rule, rule_id="INVENTED", family="INVENTED_family")
        for rules, words in (
            ((*REGISTRY.rules, family), "INVENTED_family is neither"),
            (
                (*REGISTRY.rules, replace(rule, rule_id="INVENTED_row")),
                "INVENTED_row: no conditions",
            ),
            (
                tuple(r for r in REGISTRY.rules if r is not rule),
                "railroad_service isn't in the registry",
            ),
        ):
            with pytest.raises(ConditionMappingError, match=words):
                check_conditions(replace(REGISTRY, rules=rules))

    def test_an_unmapped_name_is_refused(self):
        with pytest.raises(ConditionMappingError):
            condition("railroad_1968_2026", "INVENTED")
        with pytest.raises(ConditionMappingError):
            condition("se_units_1990_2026", "INVENTED")
        with pytest.raises(ConditionMappingError):
            family_entry("self_employment_units", worker())

    def test_facts_name_exactly_the_families_that_read_them(self):
        """Some are read by the pay limits of a family's rows alone."""
        readers = {name: set() for name in FACTS}
        for rule_id, cases in CONDITIONS.items():
            for tree in cases.values():
                for name in tree.facts:
                    readers[name].add(RULES[rule_id].family)
        for family, tree in coverage_conditions._ENTRY.items():
            for name in tree.facts:
                readers[name].add(family)
        for name in (
            "days_of_agricultural_work",
            "farm_employer_payroll_cents",
        ):
            readers[name].add("agricultural_service")
        for name in ("pay_form", "tip_income", "mixed_work_in_job"):
            readers[name] |= {
                "agricultural_service",
                "casual_service",
                "domestic_service",
                "statutory_homeworker_service",
            }
        assert readers == {
            name: set(spec.families) for name, spec in FACTS.items()
        }

    def test_every_wage_family_belongs_to_an_exclusion(self):
        """410(b) alone doesn't: it says how to count a mixed job.

        Two exclusions read a self-employment family, whose test a clause
        about wages shares.
        """
        named = {f for row in EXCLUSIONS.values() for f in row.families}
        shared = {
            "self_employment_nonresident_alien",
            "self_employment_treaty_fishing",
        }
        assert shared <= named
        assert (named - shared) | {"included_and_excluded_service"} == {
            family
            for family in MAPPED_FAMILIES
            if not family.startswith("self_employment_")
        }

    def test_the_ordinary_worker_has_every_fact(self):
        assert ORDINARY.keys() == FACTS.keys()


class TestTruths:
    @pytest.mark.parametrize(("rule_id", "case_id"), CASES)
    def test_a_condition_agrees_with_every_way_of_filling_unknowns(
        self, rule_id, case_id
    ):
        """Sound for every case, and complete unless it's unexpressed.

        Each fact takes every value the condition names, one other, and
        unknown. Two cases of the tests' only shortcut: two pay amounts
        stand for all, one on each side of the amounts that cases name.
        """
        tree = condition(rule_id, case_id)
        names = sorted(tree.facts)
        choices = [(*tried_values(tree, name), UNKNOWN) for name in names]
        year = years_of(RULES[rule_id])[0]
        for cents in (60_00, 5_000_00):
            base = bare(year=year, cents=cents, single=True)
            span = ServiceSpan(date(year, 1, 1), date(year, 1, 31))
            truths = {
                picked: evaluate(
                    tree,
                    base.with_facts(dict(zip(names, picked, strict=True))),
                    span,
                )
                for picked in itertools.product(*choices)
            }
            memo = {}

            def filled(picked, choices=choices, memo=memo, truths=truths):
                if picked not in memo:
                    if UNKNOWN not in picked:
                        memo[picked] = frozenset({truths[picked]})
                    else:
                        i = picked.index(UNKNOWN)
                        memo[picked] = frozenset().union(
                            *(
                                filled((*picked[:i], v, *picked[i + 1 :]))
                                for v in choices[i][:-1]
                            )
                        )
                return memo[picked]

            complete = (rule_id, case_id) not in unexpressed_cases()
            for picked, truth in truths.items():
                values = filled(picked)
                if truth is not Truth.UNKNOWN:
                    assert values == {truth}, picked
                elif complete:
                    assert values != {Truth.TRUE}, picked
                    assert values != {Truth.FALSE}, picked

    @pytest.mark.parametrize(("rule_id", "case_id"), CASES)
    def test_every_case_can_decide_its_row(self, rule_id, case_id):
        """Some INVENTED worker makes the case true and no earlier one.

        The worker is the ordinary one with this case's facts, and with at
        most one fact changed that an earlier case reads. An earlier case
        whose words aren't expressed is never false beside this one, so it
        may stay unknown. The exceptions can never be true: their words
        aren't expressed, or the contract's income year is outside them.
        """
        rule = RULES[rule_id]
        tree = condition(rule_id, case_id)
        names = sorted(tree.facts)
        ids = [case["case_id"] for case in rule.cases]
        earlier = ids[: ids.index(case_id)]
        others = [{}]
        for each in earlier:
            before = condition(rule_id, each)
            others += [
                {name: value}
                for name in sorted(before.facts - tree.facts)
                for value in (
                    tried_values(before, name)
                    if FACTS[name].kind is FactKind.WHOLE_NUMBER
                    else FACTS[name].domain()
                )
            ]

        def passed(name, truth):
            return truth is Truth.FALSE or (
                truth is Truth.UNKNOWN
                and (rule_id, name) in unexpressed_cases()
            )

        def decides():
            for year in years_of(rule):
                for months, cents, picked, other in itertools.product(
                    ((1,), (12,)),
                    (20_00, 60_00, 500_00, 5_000_00),
                    itertools.product(
                        *(tried_values(tree, name) for name in names)
                    ),
                    others,
                ):
                    made = worker(
                        year=year,
                        cents=cents,
                        months=months,
                        **dict(zip(names, picked, strict=True)),
                        **other,
                    )
                    if evaluate(tree, made) is not Truth.TRUE:
                        continue
                    truths = case_truths(rule, made)
                    if all(passed(name, truths[name]) for name in earlier):
                        return True
            return False

        assert decides() == (
            (rule_id, case_id) not in unexpressed_cases()
            and (rule_id, case_id) not in NEVER_TRUE
        )

    def test_a_missing_fact_or_unexpressed_case_is_listed(self):
        listed = unexpressed_cases()
        assert set(listed) <= set(CASES)
        assert all(reason.strip() for reason in listed.values())
        assert {case_id for _, case_id in listed} == {
            "after_official_during_2601d3_delay",
            "defra_2601d_requalification",
            "election_status_not_established",
            "exemption_status_unknown",
            "legislative_ceased_coverage_after_1983",
            "legislative_lump_sum_after_1983",
            "legislative_not_retirement_covered_1983",
            "share_treated_as_fica_received_in_1976_before_10_04",
        }

    @given(
        st.sampled_from(CASES),
        st.sets(st.sampled_from(sorted(FACTS)), max_size=30),
        st.integers(0, 10**6),
    )
    def test_forgetting_facts_never_changes_an_answer(
        self, case, forgotten, seed
    ):
        """An answer with less known is the same answer, or unknown."""
        rule_id, case_id = case
        tree = condition(rule_id, case_id)
        names = sorted(tree.facts)
        picked = {}
        for name in names:
            values = tried_values(tree, name)
            picked[name] = values[seed % len(values)]
            seed //= len(values)
        year = RULES[rule_id].effective_start.year
        full = worker(year=year, months=(3,), **picked)
        less = full.with_facts(dict.fromkeys(forgotten, UNKNOWN))
        less = replace(
            less, job_months=UNKNOWN, all_counted_pay_of_one_employer=UNKNOWN
        )
        answer = evaluate(tree, less)
        assert answer in (Truth.UNKNOWN, evaluate(tree, full))


#: Conditions on a year of payment that the contract's record rules out: a
#: component's work and pay fall in the same year.
NEVER_TRUE = {
    ("casual_service_1968", "remuneration_paid_after_1977"),
    ("casual_service_1978", "remuneration_paid_before_1978"),
    (
        "election_work_1968",
        "agreement_with_statutory_threshold_paid_after_1977",
    ),
    ("electing_church_1968_1983", "electing_church_nonministerial_service"),
    ("electing_church_1968_1983", "unrelated_trade_or_business"),
}


def decided(rule_id, made):
    """The case that settles a row, the residual's None, or a list."""
    rule = RULES[rule_id]
    outcomes = reachable_outcomes(rule, case_truths(rule, made))
    if len(outcomes) == 1:
        return outcomes[0].case_id
    return [outcome.case_id for outcome in outcomes]


#: INVENTED workers, each the ordinary worker with a few changes, and the
#: case that settles the row. None is the residual. A list holds every
#: outcome still open.
EXAMPLES = (
    ("federal_1968_1972", 1970, {}, None),
    (
        "federal_1973_1983",
        1980,
        {
            "government_level": "federal",
            "federal_retirement_coverage": "established_by_law",
        },
        "federal_retirement_system_service",
    ),
    (
        "federal_1984_1986",
        1985,
        {
            "government_level": "federal",
            "federal_pre1984_link": "continuous_since_1983",
        },
        [
            "defra_2601d_requalification",
            "grandfathered_continuous_service",
        ],
    ),
    (
        "federal_1987_2026",
        2000,
        {
            "government_level": "federal",
            "federal_pre1984_link": "first_hired_after_1983",
        },
        "first_hired_after_1983",
    ),
    (
        "federal_1987_2026",
        1987,
        {
            "government_level": "federal",
            "federal_service_kind": "uniformed_inactive_training",
        },
        None,
    ),
    (
        "federal_1987_2026",
        1988,
        {
            "government_level": "federal",
            "federal_service_kind": "uniformed_inactive_training",
        },
        "uniformed_service_410l",
    ),
    (
        "state_local_1968_1983",
        1975,
        {"government_level": "local"},
        "no_section_218_agreement",
    ),
    (
        "state_local_1991_2026",
        2000,
        {"government_level": "state", "section_218_coverage": "covered"},
        "section_218_agreement_coverage",
    ),
    (
        "state_local_1991_2026",
        2000,
        {"government_level": "state_or_local"},
        "mandatory_nonmember_coverage",
    ),
    (
        "state_local_1991_2026",
        2000,
        {
            "government_level": "state",
            "public_retirement_system_participation": "qualified_member",
        },
        "qualified_system_member_without_agreement",
    ),
    (
        "state_local_1991_2026",
        2000,
        {
            "government_level": "state",
            "public_retirement_system_participation": UNKNOWN,
        },
        [
            "mandatory_nonmember_coverage",
            "qualified_system_member_without_agreement",
            None,
        ],
    ),
    (
        "nonprofit_1978_1983",
        1980,
        {"employer_exempt_status": "section_501c3"},
        "no_effective_waiver",
    ),
    (
        # The value ends with June 1977, so this contradicts itself.
        "nonprofit_1978_1983",
        1980,
        {
            "employer_exempt_status": "section_501c3",
            "nonprofit_coverage_waiver": "deemed_certificate_inapplicable",
        },
        ["no_effective_waiver", None],
    ),
    ("nonprofit_1984_2026", 1990, {}, "employer_not_exempt_organization"),
    (
        "nonprofit_1984_2026",
        1990,
        {"employer_exempt_status": "section_501c3"},
        None,
    ),
    (
        "clergy_1982_2026",
        1990,
        {"ministerial_service": "minister"},
        "ministry_without_exemption_or_vow",
    ),
    (
        "clergy_1982_2026",
        1990,
        {
            "ministerial_service": "minister",
            "minister_exemption_1402e": "in_effect",
        },
        "effective_1402e_exemption",
    ),
    (
        "clergy_1982_2026",
        1990,
        {
            "ministerial_service": "minister",
            "minister_exemption_1402e": UNKNOWN,
        },
        [
            "ministry_without_exemption_or_vow",
            "effective_1402e_exemption",
            "exemption_status_unknown",
            None,
        ],
    ),
    (
        "religious_order_1984_2026",
        1990,
        {"religious_order_service": "vowed_active"},
        "vow_duties_without_election",
    ),
    (
        "electing_church_1986_2026",
        1990,
        {"electing_church_service": "electing_church"},
        "electing_church_nonministerial_service",
    ),
    (
        "student_service_1973",
        2000,
        {
            "enrollment": "regularly_attending",
            "employer_school_nexus": "own_school",
            "statutory_student_service": True,
        },
        "enrolled_student_before_2024_08_15",
    ),
    (
        "student_service_1973",
        2025,
        {
            "enrollment": "regularly_attending",
            "employer_school_nexus": "own_school",
            "statutory_student_service": True,
        },
        None,
    ),
    (
        "family_service_1968",
        1980,
        {"family_relationship": "spouse"},
        "spouse_employee",
    ),
    (
        "family_service_1988",
        2000,
        {"family_relationship": "spouse"},
        "spouse_in_trade_or_business",
    ),
    (
        "family_service_1988",
        2000,
        {"family_relationship": "child", "age": 17},
        "child_under_18",
    ),
    (
        "family_service_1988",
        2000,
        {"family_relationship": "child", "age": 18},
        ["child_under_18", None],
    ),
    (
        "domestic_service_1995",
        2000,
        {"work_setting": "private_home_domestic", "age": 17},
        "minor_not_principal_occupation",
    ),
    (
        "domestic_service_1995",
        2000,
        {"work_setting": "private_home_domestic"},
        None,
    ),
    (
        "newspaper_service_1996",
        2000,
        {"newspaper_service_arrangement": "delivery", "age": 15},
        "under_18_delivery",
    ),
    (
        "newspaper_service_1996",
        2000,
        {"newspaper_service_arrangement": "fixed_price_vendor"},
        "fixed_price_vendor_adult",
    ),
    (
        "foreign_agricultural_service_1968",
        2000,
        {
            "agricultural_service": "other_agricultural_labor",
            "temporary_farm_admission": "temporary_admission",
        },
        "temporary_agricultural_admission_agricultural_labor",
    ),
    (
        # A title V contract is recorded ahead of a temporary admission, so
        # after the title V case ends the admission isn't known.
        "foreign_agricultural_service_1968",
        2000,
        {
            "agricultural_service": "other_agricultural_labor",
            "temporary_farm_admission": "title_v_contract",
        },
        ["temporary_agricultural_admission_agricultural_labor", None],
    ),
    (
        "foreign_government_service_1968",
        2000,
        {"foreign_government_service": "direct"},
        "us_citizen_in_united_states",
    ),
    (
        "foreign_government_service_1968",
        2000,
        {
            "foreign_government_service": "direct",
            "citizenship": "not_us_citizen",
        },
        "direct_foreign_government",
    ),
    (
        "nonresident_alien_service_1968",
        2000,
        {
            "nonresident_alien_status": "nonresident_alien",
            "visa_status": "f1",
            "visa_purpose_service": True,
        },
        "f1_j1_admission_purpose_service",
    ),
    (
        "railroad_1968_2026",
        2000,
        {"railroad_covered_service": True},
        "railroad_act_service",
    ),
    ("railroad_1968_2026", 2000, {}, None),
    (
        "railroad_1968_2026",
        2000,
        {"railroad_covered_service": UNKNOWN},
        ["railroad_act_service", None],
    ),
    (
        "se_ordinary_employee_1968_2026",
        2000,
        {"newspaper_service_arrangement": "fixed_price_vendor"},
        "adult_fixed_price_vendor",
    ),
    (
        "se_ordinary_employee_1968_2026",
        2000,
        {"newspaper_service_arrangement": "fixed_price_vendor", "age": 15},
        None,
    ),
    (
        "se_public_office_1968_2026",
        2000,
        {
            "government_level": "local",
            "public_office_fee_basis": True,
            "public_office_functions": True,
        },
        "state_local_fee_basis_office",
    ),
)


#: More INVENTED workers, so that every family has an example.
MORE_EXAMPLES = (
    ("included_and_excluded_service_1968", 1990, {}, None),
    *(
        (
            "included_and_excluded_service_1968",
            1990,
            {"mixed_work_in_job": value},
            expected,
        )
        for value, expected in (
            ("with_railroad_work", "railroad_service_in_pay_period"),
            ("covered_half_or_more", "one_half_or_more_included"),
            ("excluded_more_than_half", "more_than_one_half_excluded"),
            ("no_pay_period_of_31_days", None),
            (
                "split_not_recorded",
                [
                    "railroad_service_in_pay_period",
                    "one_half_or_more_included",
                    "more_than_one_half_excluded",
                    None,
                ],
            ),
        )
    ),
    (
        "se_railroad_employee_1968_2026",
        2000,
        {"railroad_covered_service": True},
        "railroad_act_service",
    ),
    (
        "agricultural_service_1968",
        1970,
        {"pay_form": "noncash"},
        "noncash_remuneration",
    ),
    (
        "agricultural_service_1988",
        1990,
        {
            "pay_form": "cash_equivalent_transfer",
            "cash_equivalent_transfer_date": "before_1995_08_07",
        },
        "cash_equivalent_transfer_before_1995_08_07",
    ),
    (
        "agricultural_service_1988",
        2000,
        {
            "pay_form": "cash_equivalent_transfer",
            "cash_equivalent_transfer_date": "from_1995_08_07",
        },
        "cash_equivalent_transfer_from_1995_08_07",
    ),
    (
        "agricultural_service_1988",
        2000,
        {"pay_form": "noncash"},
        "genuine_noncash_with_dominion",
    ),
    (
        "agricultural_share_service_1968",
        2000,
        {"agricultural_share_arrangement": True},
        "qualifying_sharefarmer_arrangement",
    ),
    (
        "casual_service_1978",
        2000,
        {"work_setting": "private_home_domestic"},
        "domestic_service_in_private_home",
    ),
    (
        "casual_service_1978",
        2000,
        {"work_setting": "farm_nonbusiness"},
        "farm_operated_for_profit",
    ),
    ("casual_service_1978", 2000, {}, "business_or_corporate_service"),
    ("casual_service_1978", 2000, {"work_setting": "other_nonbusiness"}, None),
    (
        "casual_service_1978",
        2000,
        {"work_setting": "other_nonbusiness", "pay_form": "noncash"},
        "noncash_remuneration",
    ),
    (
        "domestic_service_1968",
        1980,
        {"work_setting": "farm_home_domestic"},
        "domestic_farm_service_before_1995",
    ),
    (
        "tips_service_1968",
        2000,
        {"tip_income": True, "pay_form": "noncash"},
        "noncash_tips",
    ),
    (
        "statutory_homeworker_service_1978",
        2000,
        {"common_law_employee": False, "statutory_homeworker": True},
        "statutory_homeworker",
    ),
    (
        "college_club_domestic_service_1968",
        2000,
        {
            "college_club_service": "local_club_or_chapter",
            "enrollment": "regularly_attending",
        },
        "enrolled_student_in_local_club",
    ),
    (
        "college_club_domestic_service_1968",
        2000,
        {"college_club_service": "local_club_or_chapter"},
        None,
    ),
    (
        "college_club_domestic_service_1968",
        2000,
        {"college_club_service": "commercial_club"},
        "commercial_enterprise",
    ),
    (
        "student_nurse_service_1968",
        2000,
        {
            "student_nurse_service": "training_incidental",
            "enrollment": "regularly_attending",
        },
        "enrolled_student_nurse",
    ),
    (
        "communist_organization_service_1968",
        1970,
        {"communist_organization_registration": "in_service_year_only"},
        None,
    ),
    (
        "communist_organization_service_1968",
        1980,
        {"communist_organization_registration": "in_service_year_only"},
        "registered_organization_employer",
    ),
    (
        "foreign_vessel_aircraft_service_1968",
        2000,
        {"craft_service": "foreign_craft_outside"},
        None,
    ),
    (
        "foreign_vessel_aircraft_service_1968",
        2000,
        {"craft_service": "foreign_craft_outside", "american_employer": False},
        "foreign_craft_non_american_employer",
    ),
    (
        "foreign_vessel_aircraft_service_1968",
        2000,
        {
            "craft_service": "foreign_craft_inside_only",
            "american_employer": False,
        },
        None,
    ),
    (
        "guam_philippines_temporary_service_1968",
        2000,
        {
            "country_of_residence": "philippines",
            "place_of_work": "guam",
            "visa_status": "h2",
        },
        "philippine_resident_h2_in_guam",
    ),
    (
        "nonresident_alien_vocational_service_1988_1110",
        2000,
        {
            "nonresident_alien_status": "nonresident_alien",
            "visa_status": "m1",
            "visa_purpose_service": True,
        },
        "m1_admission_purpose_service",
    ),
    (
        "nonresident_alien_cultural_exchange_service_1994_1001",
        2000,
        {
            "nonresident_alien_status": "nonresident_alien",
            "visa_status": "q1",
            "visa_purpose_service": True,
        },
        "q_cultural_exchange_program_service",
    ),
    (
        "nonresident_alien_service_1968",
        2000,
        {"visa_status": "f1", "visa_purpose_service": True},
        None,
    ),
    (
        "international_organization_service_1968",
        1980,
        {
            "international_organization_service": "designated",
            "place_of_work": "outside_united_states",
        },
        "designated_international_organization",
    ),
    (
        "international_organization_service_1995",
        2000,
        {
            "international_organization_service": "designated",
            "transferred_under_section_3582": True,
        },
        "transferred_federal_employee_410r",
    ),
    (
        "tribal_council_service_1968",
        2000,
        {
            "tribal_council_service": "member",
            "tribal_federal_recognition": True,
        },
        "federally_recognized_council_member",
    ),
    (
        "tribal_council_service_1968",
        2000,
        {"tribal_council_service": "head", "tribal_federal_recognition": True},
        None,
    ),
    (
        "tribal_council_service_2018_0920",
        2020,
        {"tribal_council_service": "head", "tribal_federal_recognition": True},
        "no_section_418a_inclusion",
    ),
    (
        "tribal_council_service_2018_0920",
        2020,
        {
            "tribal_council_service": "member",
            "tribal_federal_recognition": True,
            "tribal_coverage_agreement": "in_effect",
        },
        "section_418a_agreement_inclusion",
    ),
    (
        "election_work_1995",
        2000,
        {
            "election_work": True,
            "government_level": "local",
            "public_retirement_system_participation": "qualified_member",
        },
        "outside_agreement_member",
    ),
    (
        "election_work_1978",
        1980,
        {
            "election_work": True,
            "government_level": "local",
            "section_218_coverage": "covered",
            "election_worker_agreement_term": "statutory_amount",
        },
        "agreement_with_statutory_threshold",
    ),
    (
        "fishing_crew_share_service_1989",
        1990,
        {"fishing_catch_share_arrangement": "meets_current_test_only"},
        None,
    ),
    (
        "fishing_crew_share_service_1989",
        1990,
        {"fishing_catch_share_arrangement": "meets_former_test"},
        "catch_share_payor_treated_as_fica",
    ),
    (
        "fishing_crew_share_service_1989",
        1990,
        {"fishing_catch_share_arrangement": "meets_former_test_only"},
        "catch_share_payor_treated_as_fica",
    ),
    (
        "fishing_crew_share_service_1989",
        1990,
        {
            "fishing_catch_share_arrangement": "meets_former_test_only",
            "payor_treated_as_fica": False,
        },
        None,
    ),
    (
        "fishing_crew_share_service_1995",
        2000,
        {"fishing_catch_share_arrangement": "meets_current_test_only"},
        "qualifying_catch_share_arrangement",
    ),
    (
        "fishing_crew_share_service_1995",
        2000,
        {"fishing_catch_share_arrangement": "meets_former_test_only"},
        None,
    ),
    ("se_ordinary_employee_1968_2026", 2000, {}, None),
    (
        "se_ordinary_employee_1968_2026",
        2000,
        {"employee_status": "not_employee"},
        "not_employee_service",
    ),
    (
        "se_ordinary_employee_1968_2026",
        2000,
        {"foreign_government_service": "direct"},
        "us_citizen_foreign_government",
    ),
    (
        "se_base_definition_1968_2026",
        2000,
        {"trade_or_business": "neither"},
        "outside_own_trade_or_business_and_partnership",
    ),
    (
        "se_religious_sect_1990_2026",
        2000,
        {"sect_exemption_1402g": True},
        "effective_1402g_exemption",
    ),
    (
        "se_nonresident_alien_1983_2026",
        2000,
        {
            "citizenship": "not_us_citizen",
            "nonresident_alien_status": "nonresident_alien",
        },
        "nonresident_alien_individual",
    ),
    (
        "se_nonresident_alien_1983_2026",
        2000,
        {
            "citizenship": "not_us_citizen",
            "nonresident_alien_status": "nonresident_alien",
            "country_of_residence": "puerto_rico",
        },
        "territorial_resident",
    ),
    (
        "se_treaty_fishing_1968_2026",
        1975,
        {"fishing_rights_income": "exempt"},
        "section_7873_exempt_income",
    ),
    (
        "se_treaty_fishing_1968_2026",
        2000,
        {"fishing_rights_income": "exempt_but_for_de_minimis"},
        "section_7873c2_de_minimis_amount",
    ),
    ("se_treaty_fishing_1968_2026", 2000, {}, None),
    (
        "se_public_office_1968_2026",
        2000,
        {"public_office_functions": True},
        "public_office_functions",
    ),
)


_TRANSFERRED = {
    "pay_form": "cash_equivalent_transfer",
    "cash_equivalent_transfer_date": "from_1995_08_07",
}


class TestTheOneDefinitionOfFarmCash:
    """The harvest case and the farm limit count the same pay."""

    def test_they_agree_in_every_year_and_form(self):
        tree = condition(
            "agricultural_service_1988", "seasonal_hand_harvest_under_150"
        )
        (pay,) = (n for n in tree.walk() if type(n) is YearPayFromEmployer)
        assert pay.counted is CountedPay.CASH_OR_EQUIVALENT
        for year, form, made, cents in itertools.product(
            (1988, 1994, 1995, 1996, 2020),
            (*FACTS["pay_form"].domain(), UNKNOWN),
            ("before_1995_08_07", "from_1995_08_07", UNKNOWN),
            (149_99, 150_00),
        ):
            component = worker(
                year=year,
                cents=cents,
                pay_form=form,
                cash_equivalent_transfer_date=made,
            )
            limit = pay_limit(REGISTRY, "agricultural_employee_cash", year)
            answer = pay_limit_finding(limit, component).answer
            assert (
                evaluate(pay, component)
                is {
                    LimitAnswer.EVERY_PERIOD: Truth.FALSE,
                    LimitAnswer.NO_PERIOD: Truth.TRUE,
                    LimitAnswer.NOT_SETTLED: Truth.UNKNOWN,
                }[answer]
            )

    @pytest.mark.parametrize(
        ("year", "made", "expected"),
        [
            (1994, UNKNOWN, (0, 0)),
            (1995, "before_1995_08_07", (0, 0)),
            (1995, "from_1995_08_07", (150_00, 150_00)),
            (1995, UNKNOWN, (0, 150_00)),
            (1996, UNKNOWN, (150_00, 150_00)),
        ],
    )
    def test_what_a_transfer_adds_to_farm_cash(self, year, made, expected):
        component = worker(
            year=year,
            cents=150_00,
            pay_form="cash_equivalent_transfer",
            cash_equivalent_transfer_date=made,
        )
        counted = CountedPay.CASH_OR_EQUIVALENT
        assert counted_range(counted, component) == expected
        # Whether another limit on cash would count it isn't settled.
        assert counted_range(CountedPay.CASH, component) == (0, 150_00)

    @pytest.mark.parametrize(
        ("made", "expected"),
        [
            (
                "before_1995_08_07",
                "cash_equivalent_transfer_before_1995_08_07",
            ),
            ("from_1995_08_07", "cash_equivalent_transfer_from_1995_08_07"),
            (
                UNKNOWN,
                [
                    "cash_equivalent_transfer_before_1995_08_07",
                    "cash_equivalent_transfer_from_1995_08_07",
                    "genuine_noncash_with_dominion",
                ],
            ),
        ],
    )
    def test_july_work_can_be_paid_by_a_september_transfer(
        self, made, expected
    ):
        for months in ((7,), (9,)):
            component = worker(
                year=1995,
                months=months,
                agricultural_service="other_agricultural_labor",
                pay_form="cash_equivalent_transfer",
                cash_equivalent_transfer_date=made,
            )
            assert decided("agricultural_service_1988", component) == expected


class TestSection3508:
    """410(q): who isn't an employee whatever the status under 410(j)."""

    @pytest.mark.parametrize(
        ("contract", "facts", "first", "unsure"),
        [
            ("real_estate_agent_contract", {}, 1983, ()),
            ("direct_seller_contract", {}, 1983, ()),
            # Nobody says whether newspapers were consumer products before
            # their own route was added for 1996.
            *(
                (
                    "direct_seller_contract",
                    {"newspaper_service_arrangement": arrangement},
                    1996,
                    range(1983, 1996),
                )
                for arrangement in ("delivery", "fixed_price_vendor")
            ),
            ("newspaper_distributor_contract", {}, 1996, ()),
        ],
    )
    def test_the_years_of_each_route(self, contract, facts, first, unsure):
        for year in range(1968, 2027):
            made = worker(year=year, **facts, **{contract: True})
            expected = Truth.of(year >= first)
            if year in unsure:
                expected = Truth.UNKNOWN
            assert evaluate(NOT_AN_EMPLOYEE_UNDER_3508, made) is expected
            assert evaluate(EMPLOYEE, made) is expected.negate()
            unsaid = made.with_facts({contract: UNKNOWN})
            assert evaluate(NOT_AN_EMPLOYEE_UNDER_3508, unsaid) is (
                Truth.UNKNOWN
                if year >= min(first, *unsure, 9999)
                else Truth.FALSE
            )

    def test_the_general_route_stands_beside_the_one_for_newspapers(self):
        """A 17-year-old sells magazines from door to door in 2022."""
        seller = {
            "newspaper_service_arrangement": "fixed_price_vendor",
            "age": 17,
        }
        row = "newspaper_service_1996"
        for contract, expected in (
            (False, "fixed_price_vendor_minor"),
            (True, None),
            (UNKNOWN, ["fixed_price_vendor_minor", None]),
        ):
            made = worker(year=2022, **seller, direct_seller_contract=contract)
            assert decided(row, made) == expected

    def test_an_adult_vendor_needs_no_contract(self):
        """411(c)(2)(A) covers one whether or not 3508 applies."""
        for contract in (True, False, UNKNOWN):
            made = worker(
                year=2022,
                newspaper_service_arrangement="fixed_price_vendor",
                direct_seller_contract=contract,
            )
            assert decided("newspaper_service_1996", made) == (
                "fixed_price_vendor_adult"
            )

    def test_an_open_question_stays_open_for_minors_to_1995(self):
        made = worker(
            year=1990,
            newspaper_service_arrangement="delivery",
            age=15,
            direct_seller_contract=True,
        )
        assert decided("newspaper_service_1968", made) == (
            "minor_carrier_direct_seller_after_1982_open"
        )


class TestExamples:
    @pytest.mark.parametrize(
        ("rule_id", "year", "facts", "expected"),
        EXAMPLES + MORE_EXAMPLES,
        ids=[
            f"{i}-{row[0]}" for i, row in enumerate(EXAMPLES + MORE_EXAMPLES)
        ],
    )
    def test_the_expected_case_settles_the_row(
        self, rule_id, year, facts, expected
    ):
        rule = RULES[rule_id]
        assert rule.effective_start.year <= year <= rule.effective_end.year
        assert decided(rule_id, worker(year=year, **facts)) == expected

    def test_every_family_with_a_case_has_an_example(self):
        shown = {RULES[row[0]].family for row in EXAMPLES + MORE_EXAMPLES}
        assert shown == {rule.family for rule in MAPPED_RULES if rule.cases}

    @pytest.mark.parametrize(
        ("cents", "single", "facts", "expected"),
        [
            (149_99, True, {}, Truth.TRUE),
            (150_00, True, {}, Truth.FALSE),
            (149_99, False, {}, Truth.UNKNOWN),
            (149_99, UNKNOWN, {}, Truth.UNKNOWN),
            (150_00, True, {"pay_form": UNKNOWN}, Truth.UNKNOWN),
            # A transfer that is economically cash counts like cash.
            (149_99, True, _TRANSFERRED, Truth.TRUE),
            (150_00, True, _TRANSFERRED, Truth.FALSE),
        ],
    )
    def test_a_yearly_amount_needs_one_employer(
        self, cents, single, facts, expected
    ):
        made = worker(
            cents=cents,
            single=single,
            agricultural_service="seasonal_hand_harvest",
            **facts,
        )
        tree = condition(
            "agricultural_service_1988", "seasonal_hand_harvest_under_150"
        )
        assert evaluate(tree, made) is expected

    def test_yearly_bounds_are_at_least_low_and_below_high(self):
        test = YearPayFromEmployer(50_00, 150_00, CountedPay.ALL)
        for cents, expected in (
            (49_99, Truth.FALSE),
            (50_00, Truth.TRUE),
            (149_99, Truth.TRUE),
            (150_00, Truth.FALSE),
        ):
            assert evaluate(test, worker(cents=cents)) is expected

    def test_yearly_bounds_count_what_the_employer_pays_for_the_work(self):
        """Customers pay tips, and a mixed job pays for other work too."""
        test = YearPayFromEmployer(
            0, 150_00, CountedPay.CASH, coverage_conditions.DOMESTIC_WORK
        )
        half = {"mixed_work_in_job": "covered_half_or_more"}
        home = {"work_setting": "private_home_domestic"}
        for cents, facts, expected in (
            (149_99, home, Truth.TRUE),
            (149_99, {**home, "tip_income": True}, Truth.FALSE),
            (149_99, {**home, "tip_income": UNKNOWN}, Truth.UNKNOWN),
            (150_00, {**home, "tip_income": UNKNOWN}, Truth.FALSE),
            (150_00, {**home, **half}, Truth.FALSE),
            (150_00, {**half, "work_setting": UNKNOWN}, Truth.UNKNOWN),
            (149_99, {**half, "work_setting": UNKNOWN}, Truth.TRUE),
        ):
            assert evaluate(test, worker(cents=cents, **facts)) is expected

    def test_northern_marianas_work_is_inside_from_1987(self):
        facts = {
            "foreign_government_service": "direct",
            "place_of_work": "northern_mariana_islands",
        }
        inside = coverage_conditions.IN_UNITED_STATES
        outside = coverage_conditions.OUTSIDE_UNITED_STATES
        for year, case_id in (
            (1986, "direct_foreign_government"),
            (1987, "us_citizen_in_united_states"),
        ):
            made = worker(year=year, **facts)
            assert decided("foreign_government_service_1968", made) == case_id
            assert evaluate(inside, made) is Truth.of(year == 1987)
            assert evaluate(outside, made) is Truth.of(year == 1986)


class TestEntry:
    @pytest.mark.parametrize(
        ("family", "facts"),
        [
            ("tips_service", {"tip_income": True}),
            ("statutory_homeworker_service", {"statutory_homeworker": True}),
            ("domestic_service", {"work_setting": "private_home_domestic"}),
            ("agricultural_service", {"work_setting": "farm_nonbusiness"}),
            (
                "agricultural_share_service",
                {"agricultural_share_arrangement": True},
            ),
            (
                "fishing_crew_share_service",
                {"fishing_catch_share_arrangement": "meets_former_test"},
            ),
            (
                "self_employment_church_sect_exemption",
                {"sect_exemption_1402g": True},
            ),
            ("state_local_territorial_service", {"government_level": "guam"}),
        ],
    )
    def test_a_family_that_assumes_its_kind_of_work_tests_it(
        self, family, facts
    ):
        assert family in coverage_conditions._ENTRY
        assert family_entry(family, worker()) is Truth.FALSE
        assert family_entry(family, worker(**facts)) is Truth.TRUE
        unknown = worker(**dict.fromkeys(facts, UNKNOWN))
        assert family_entry(family, unknown) is Truth.UNKNOWN

    def test_other_families_always_say_something(self):
        for family in MAPPED_FAMILIES - coverage_conditions._ENTRY.keys():
            assert family_entry(family, bare()) is Truth.TRUE

    def test_farm_home_domestic_work_leaves_the_farm_rule_in_1995(self):
        for year, expected in ((1994, Truth.TRUE), (1995, Truth.FALSE)):
            made = worker(year=year, work_setting="farm_home_domestic")
            assert family_entry("agricultural_service", made) is expected


class TestOutcomes:
    def test_a_true_case_stops_the_row(self):
        rule = RULES["foreign_government_service_1968"]
        ids = [case["case_id"] for case in rule.cases]
        for values in itertools.product(Truth, repeat=len(ids)):
            truths = dict(zip(ids, values, strict=True))
            outcomes = reachable_outcomes(rule, truths)
            expected = []
            for case_id, value in truths.items():
                if value is not Truth.FALSE:
                    expected.append(case_id)
                if value is Truth.TRUE:
                    break
            else:
                expected.append(None)
            assert [o.case_id for o in outcomes] == expected
            assert [o.truth for o in outcomes] == [
                *[Truth.UNKNOWN] * (len(expected) - 1),
                Truth.TRUE,
            ]

    def test_outcomes_carry_the_registrys_consequences(self):
        rule = RULES["student_nurse_service_1968"]
        nurse = worker(
            enrollment="regularly_attending",
            student_nurse_service="beyond_training",
        )
        (outcome,) = reachable_outcomes(rule, case_truths(rule, nurse))
        assert outcome.open_question
        assert outcome.consequence == rule.cases[0]["consequence"]
        (residual,) = reachable_outcomes(rule, case_truths(rule, worker()))
        assert residual.case_id is None
        assert not residual.open_question
        assert residual.consequence == rule.residual_default["consequence"]

    def test_a_row_open_as_a_whole_gives_one_open_outcome(self):
        rows = [rule for rule in MAPPED_RULES if rule.open_reason is not None]
        assert rows
        for rule in rows:
            truths = dict.fromkeys(
                (case["case_id"] for case in rule.cases), Truth.FALSE
            )
            (outcome,) = reachable_outcomes(rule, truths)
            assert outcome.open_question
            assert outcome.consequence == "open"

    def test_every_case_needs_a_value(self):
        with pytest.raises(ConditionMappingError, match="every case"):
            reachable_outcomes(RULES["railroad_1968_2026"], {})


def rows(family, year):
    """A family's rows for a year, in date order."""
    return sorted(
        (
            rule
            for rule in MAPPED_RULES
            if rule.family == family
            and rule.effective_start.year <= year <= rule.effective_end.year
        ),
        key=lambda rule: rule.effective_start,
    )


class TestSegments:
    def test_a_midyear_change_cuts_the_year(self):
        family = "section_218_and_mandatory_state_local"
        segments = row_segments(rows(family, 1991), worker(year=1991))
        assert [(r.rule_id, s.first_day, s.last_day) for r, s in segments] == [
            ("state_local_1983_1991", date(1991, 1, 1), date(1991, 7, 1)),
            ("state_local_1991_2026", date(1991, 7, 2), date(1991, 12, 31)),
        ]
        spring = worker(year=1991, months=(3, 4, 5))
        ((rule, span),) = row_segments(rows(family, 1991), spring)
        assert rule.rule_id == "state_local_1983_1991"
        assert span == ServiceSpan(date(1991, 3, 1), date(1991, 5, 31))

    def test_a_date_inside_a_row_cuts_it_too(self):
        segments = row_segments(
            rows("student_service", 2024), worker(year=2024, months=(8,))
        )
        assert [span for _, span in segments] == [
            ServiceSpan(date(2024, 8, 1), date(2024, 8, 14)),
            ServiceSpan(date(2024, 8, 15), date(2024, 8, 31)),
        ]

    @given(
        st.sampled_from(sorted(MAPPED_FAMILIES)),
        st.integers(1968, 2026),
        st.sets(st.integers(1, 12), min_size=1),
    )
    def test_segments_hold_each_day_once_and_settle_every_date(
        self, family, year, months
    ):
        """For rows dated by service; the others govern the whole year."""
        found = rows(family, year)
        made = worker(year=year, months=tuple(months))
        segments = row_segments(found, made)
        for rule, span in segments:
            assert rule in found
            for case in rule.cases:
                tree = condition(rule.rule_id, case["case_id"])
                for node in tree.walk():
                    if isinstance(node, ServedBefore):
                        assert evaluate(node, made, span) is not Truth.UNKNOWN
        if {rule.date_axis for rule in found} == {"service_date"}:
            held = [
                day
                for _, span in segments
                for day in range(
                    span.first_day.toordinal(), span.last_day.toordinal() + 1
                )
            ]
            worked = [
                day
                for span in made.service_spans()
                for day in range(
                    span.first_day.toordinal(), span.last_day.toordinal() + 1
                )
            ]
            assert sorted(held) == worked


class TestKleene:
    def test_not_every_and_any_combine_unknowns(self):
        citizen = FactIs("citizenship", ("us_citizen",))
        rail = FactIs("railroad_covered_service", (True,))
        made = bare(citizenship="us_citizen")
        assert evaluate(Not(citizen), made) is Truth.FALSE
        assert evaluate(Not(rail), made) is Truth.UNKNOWN
        assert evaluate(Every((citizen, rail)), made) is Truth.UNKNOWN
        assert evaluate(Every((Not(citizen), rail)), made) is Truth.FALSE
        assert evaluate(AnyOf((citizen, rail)), made) is Truth.TRUE
        assert evaluate(AnyOf((Not(citizen), rail)), made) is Truth.UNKNOWN

    def test_a_leaf_checks_its_fact_and_values(self):
        for name, values in (
            ("age", (18,)),
            ("citizenship", ()),
        ):
            with pytest.raises(ConditionMappingError):
                FactIs(name, values)
