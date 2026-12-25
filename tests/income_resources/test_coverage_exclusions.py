"""What recorded facts show about each exclusion.

Every worker here is INVENTED. The tests read the committed rule registry
and its captures, and open no survey record.
"""

import inspect
import itertools
import math
import random
from dataclasses import replace
from fractions import Fraction

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from populace_dynamics.income_resources import coverage_exclusions
from populace_dynamics.income_resources.coverage_conditions import (
    CONDITIONS,
    FactIs,
    evaluate,
    family_entry_facts,
)
from populace_dynamics.income_resources.coverage_exclusions import (
    EXCLUSION_TABLE,
    ExclusionTableError,
    Reading,
    Standing,
    check_exclusion_table,
    cited_bound,
    exclusion_finding,
    exclusion_findings,
    keeps_open,
    may_set_aside,
    reading,
)
from populace_dynamics.income_resources.coverage_facts import (
    EXCLUSIONS,
    FACTS,
    UNKNOWN,
    EarningsComponent,
    FactKind,
    FactValueError,
    RareExclusionRule,
    SettingsError,
    Truth,
    UnknownExclusionError,
)
from populace_dynamics.income_resources.coverage_rules import load_registry

REGISTRY = load_registry()
RULED_OUT = tuple(
    entry
    for entry in EXCLUSION_TABLE.values()
    if entry.standing is Standing.RULED_OUT
)
UNLIKELY = tuple(
    entry
    for entry in EXCLUSION_TABLE.values()
    if entry.standing is Standing.UNLIKELY
)
YEARS = (1970, 1980, 1983, 1984, 1991, 1994, 1996, 2010, 2020, 2026)
STRICT = RareExclusionRule.strict()
NEGLIGIBLE = RareExclusionRule.negligible(Fraction(1, 100))

#: Numbers near every limit that a condition reads.
NUMBERS = {
    "age": (15, 17, 18, 20, 21, 40),
    "days_of_agricultural_work": (0, 30),
    "farm_employer_payroll_cents": (0, 2_500_00),
}


def worker(year, amount_cents=20_000_00, **facts):
    """An INVENTED worker's pay from one employer for one year."""
    return EarningsComponent(
        component_id="invented",
        income_year=year,
        remuneration_type="wage",
        amount_cents=amount_cents,
        all_counted_pay_of_one_employer=True,
        job_months=UNKNOWN,
        facts=facts,
    )


def finding(exclusion_id, year, **facts):
    return exclusion_finding(
        exclusion_id, worker(year, **facts), REGISTRY, EXCLUSION_TABLE
    )


def values(name):
    spec = FACTS[name]
    if spec.kind is FactKind.WHOLE_NUMBER:
        return NUMBERS[name]
    return spec.domain()


def row_facts(exclusion_id):
    """The facts that the exclusion's rows and their entry tests read."""
    names = set()
    for family in EXCLUSIONS[exclusion_id].families:
        names |= family_entry_facts(family)
    for rule in REGISTRY.rules:
        if rule.family in EXCLUSIONS[exclusion_id].families:
            for test in CONDITIONS[rule.rule_id].values():
                names |= test.facts
    return names


def facts_near(exclusion_id):
    """The facts that its rows or its table entries read or deny."""
    names = row_facts(exclusion_id)
    for entry in EXCLUSION_TABLE.values():
        if entry.exclusion_id == exclusion_id:
            names |= entry.when.facts | entry.denies.keys()
    return sorted(names)


def recorded_for(entry):
    """One set of facts under which the entry holds."""
    return {
        leaf.name: leaf.values[0]
        for leaf in entry.when.walk()
        if isinstance(leaf, FactIs)
    }


# --- The table's own form -----------------------------------------------


def test_every_citation_holds():
    check_exclusion_table(EXCLUSION_TABLE.values())


def test_every_cited_capture_is_one_that_the_registry_cites():
    held = set()

    def walk(value):
        if isinstance(value, dict):
            if "capture" in value:
                held.add((value["capture"], value["sha256"]))
            for child in value.values():
                walk(child)
        elif isinstance(value, (list, tuple)):
            for child in value:
                walk(child)

    walk(REGISTRY.to_dict())
    for entry in EXCLUSION_TABLE.values():
        for citation in entry.citations:
            assert (citation.capture, citation.sha256) in held


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"sha256": "0" * 64}, "another digest"),
        ({"quote": "Words that the statute doesn't have."}, "lacks the words"),
        ({"capture": "no_such_capture.html"}, "is missing"),
    ],
)
def test_a_citation_that_does_not_hold_is_refused(change, message):
    entry = RULED_OUT[0]
    broken = replace(entry, citations=(replace(entry.citations[0], **change),))
    with pytest.raises(ExclusionTableError, match=message):
        check_exclusion_table([broken])


def test_no_entry_rules_out_railroad_work():
    railroad = [
        entry
        for entry in EXCLUSION_TABLE.values()
        if entry.exclusion_id == "railroad"
    ]
    assert railroad
    assert {entry.standing for entry in railroad} == {Standing.UNLIKELY}


def test_every_ruled_out_entry_answers_its_counterexample():
    assert RULED_OUT
    for entry in RULED_OUT:
        assert entry.counterexample.strip()
        assert entry.why_excluded.strip()


@pytest.mark.parametrize(
    "change",
    [
        {"why_excluded": None},
        {"why_excluded": " "},
        {"reason": ""},
        {"citations": ()},
        {"standing": Standing.ESTABLISHED},
        {"standing": Standing.UNKNOWN},
        {"standing": Standing.UNLIKELY},
        {"when": "government_level is private"},
    ],
)
def test_a_malformed_entry_is_refused(change):
    with pytest.raises(ExclusionTableError):
        replace(RULED_OUT[0], **change)


def test_an_entry_needs_a_listed_exclusion_and_listed_values():
    with pytest.raises(UnknownExclusionError):
        replace(RULED_OUT[0], exclusion_id="astronauts")
    with pytest.raises(FactValueError):
        replace(RULED_OUT[0], denies={"citizenship": ("martian",)})


def test_an_entry_without_a_quote_is_refused():
    entry = RULED_OUT[0]
    with pytest.raises(ExclusionTableError, match="quote"):
        replace(entry, citations=(replace(entry.citations[0], quote=None),))


# --- How the registry's outcomes read -----------------------------------


def outcomes_of(exclusion):
    """Each closed row's cases and residual, with their consequences."""
    for rule in REGISTRY.rules:
        if rule.family in exclusion.families and rule.open_reason is None:
            for case in rule.cases:
                yield rule, case["case_id"], case["consequence"]
            yield rule, None, rule.residual_default["consequence"]


def test_every_special_reading_matches_a_registry_outcome():
    present = {
        (exclusion.exclusion_id, rule.family, case_id, consequence)
        for exclusion in EXCLUSIONS.values()
        for rule, case_id, consequence in outcomes_of(exclusion)
    }
    assert coverage_exclusions._READINGS.keys() <= present


def test_every_deferral_has_a_reviewed_reading():
    # Election work and fee-basis positions stay open: 410(a)(7)(F) sends
    # them to other rows, and the State and local exclusion can still apply.
    left_open = {
        "mandatory_rule_election_worker",
        "mandatory_rule_fee_basis_position",
        "csrs_required_nonprofit_employee",
    }
    for exclusion in EXCLUSIONS.values():
        for rule, case_id, consequence in outcomes_of(exclusion):
            if consequence == "deferred":
                key = (
                    exclusion.exclusion_id,
                    rule.family,
                    case_id,
                    consequence,
                )
                reviewed = key in coverage_exclusions._READINGS
                assert reviewed or case_id in left_open, key


def test_a_noncovered_case_never_rules_an_exclusion_out():
    for exclusion in EXCLUSIONS.values():
        for rule, case_id, consequence in outcomes_of(exclusion):
            if consequence == "noncovered":
                result = reading(exclusion.exclusion_id, rule, case_id)
                assert result is not Reading.DOES_NOT


def test_a_pay_limit_that_might_be_met_stays_open():
    for exclusion in EXCLUSIONS.values():
        if exclusion.step != 7:
            continue
        for rule, case_id, consequence in outcomes_of(exclusion):
            if consequence == "covered_above_threshold":
                result = reading(exclusion.exclusion_id, rule, case_id)
                assert result is Reading.OPEN


def test_a_reading_needs_the_exclusions_own_row_and_case():
    railroad = next(
        rule for rule in REGISTRY.rules if rule.family == "railroad_service"
    )
    assert (
        reading("railroad", railroad, "railroad_act_service")
        is Reading.APPLIES
    )
    with pytest.raises(ExclusionTableError):
        reading("students", railroad, None)
    with pytest.raises(ExclusionTableError):
        reading("railroad", railroad, "no_such_case")


# --- Examples -----------------------------------------------------------

EXAMPLES = [
    # A private employer that is nobody's government.
    ("federal", 1995, {"government_level": "private"}, "ruled_out"),
    ("state_local", 1995, {"government_level": "private"}, "ruled_out"),
    ("dc_territories", 1995, {"government_level": "private"}, "ruled_out"),
    ("dc_territories", 1995, {"government_level": "guam"}, "unknown"),
    ("tribal_council", 1995, {"government_level": "private"}, "ruled_out"),
    ("tribal_council", 2020, {"government_level": "state"}, "ruled_out"),
    ("tribal_council", 2020, {"government_level": "tribal"}, "unknown"),
    (
        "tribal_council",
        2020,
        {"government_level": "tribal", "occupation": "craft"},
        "unlikely",
    ),
    ("foreign_government", 1995, {"government_level": "private"}, "ruled_out"),
    ("foreign_government", 1995, {"government_level": "tribal"}, "unlikely"),
    (
        "foreign_government",
        1995,
        {"government_level": "northern_mariana_islands"},
        "unknown",
    ),
    (
        "international_organization",
        1995,
        {"government_level": "local"},
        "ruled_out",
    ),
    # A boundary commission's U.S. section is both.
    (
        "international_organization",
        1995,
        {"government_level": "federal"},
        "unlikely",
    ),
    ("family_employment", 1995, {"government_level": "private"}, "unknown"),
    ("family_employment", 1995, {"government_level": "local"}, "ruled_out"),
    ("family_employment", 1970, {"government_level": "tribal"}, "ruled_out"),
    # Railroad work: the industry alone never rules it out.
    ("railroad", 1995, {"industry": "retail_trade"}, "unlikely"),
    ("railroad", 1995, {"railroad_covered_employer": False}, "unlikely"),
    ("railroad", 1995, {"industry": "railroads"}, "unknown"),
    ("railroad", 1995, {"industry": "other_transportation"}, "unknown"),
    ("railroad", 1995, {"railroad_covered_service": True}, "established"),
    ("railroad", 1995, {"railroad_covered_service": False}, "ruled_out"),
    # The nonprofit exclusion ended with 1983.
    ("nonprofit_before_1984", 1984, {}, "ruled_out"),
    ("nonprofit_before_1984", 1983, {}, "unknown"),
    (
        "nonprofit_before_1984",
        1983,
        {
            "employer_exempt_status": "section_501c3",
            "nonprofit_coverage_waiver": "none",
        },
        "established",
    ),
    (
        "nonprofit_before_1984",
        1983,
        {"employer_exempt_status": "not_exempt"},
        "ruled_out",
    ),
    # Ministry is out of wages whether or not an exemption is recorded.
    (
        "ministers_and_orders",
        1995,
        {"ministerial_service": "minister", "religious_order_service": "none"},
        "established",
    ),
    (
        "ministers_and_orders",
        1995,
        {"ministerial_service": "minister"},
        "unknown",
    ),
    (
        "ministers_and_orders",
        1995,
        {
            "ministerial_service": "order_duties",
            "religious_order_service": "vowed_active",
            "order_coverage_election": "none",
        },
        "established",
    ),
    (
        "ministers_and_orders",
        1995,
        {
            "ministerial_service": "order_duties",
            "religious_order_service": "vowed_active",
            "order_coverage_election": "in_effect",
            "citizenship": "us_citizen",
            "nonresident_alien_status": "not_nonresident_alien",
        },
        "ruled_out",
    ),
    (
        "ministers_and_orders",
        1995,
        {
            "ministerial_service": "government_chaplain",
            "religious_order_service": "none",
        },
        "ruled_out",
    ),
    ("ministers_and_orders", 1995, {"occupation": "nurse"}, "unknown"),
    # 410(a)(8)(A) doesn't name Christian Science practitioners.
    (
        "ministers_and_orders",
        1995,
        {
            "ministerial_service": "christian_science_practitioner",
            "religious_order_service": "none",
        },
        "unknown",
    ),
    # An election reaches ministry for the church too.
    (
        "electing_churches",
        1995,
        {"electing_church_service": "electing_church_ministry"},
        "unknown",
    ),
    (
        "electing_churches",
        1995,
        {"electing_church_service": "electing_church"},
        "established",
    ),
    ("electing_churches", 1983, {}, "ruled_out"),
    # A club's housekeeper can be on a State university's payroll.
    ("college_clubs", 1995, {"government_level": "state"}, "unlikely"),
    ("college_clubs", 1995, {"enrollment": "not_enrolled"}, "ruled_out"),
    ("students", 1995, {"enrollment": "not_enrolled"}, "ruled_out"),
    ("students", 1995, {"industry": "retail_trade"}, "unlikely"),
    (
        "students",
        1995,
        {"industry": "retail_trade", "employer_school_nexus": "own_school"},
        "unknown",
    ),
    # Another country's system, and tribal fishing rights.
    (
        "foreign_agreement",
        1995,
        {"social_security_agreement_coverage": "foreign_laws_only"},
        "established",
    ),
    (
        "foreign_agreement",
        1995,
        {"social_security_agreement_coverage": "united_states_coverage"},
        "ruled_out",
    ),
    ("foreign_agreement", 1995, {"citizenship": "us_citizen"}, "unknown"),
    ("foreign_agreement", 1970, {}, "ruled_out"),
    (
        "fishing_rights_pay",
        1970,
        {"fishing_rights_income": "exempt"},
        "established",
    ),
    (
        "fishing_rights_pay",
        1995,
        {"fishing_rights_income": "none"},
        "ruled_out",
    ),
    ("fishing_rights_pay", 1995, {"industry": "health"}, "unlikely"),
    ("fishing_rights_pay", 1995, {"industry": "fishing"}, "unknown"),
    # Leave without pay and railroad credit are outside 410(l), and so was
    # inactive duty training before 1988.
    *(
        (
            "federal",
            year,
            {
                "government_level": "federal",
                "federal_service_kind": kind,
                "federal_retirement_coverage": "none",
                "federal_pre1984_link": "none",
                "fers_or_fsps_election": False,
                "earlier_official_service": False,
            },
            want,
        )
        for year, kind, want in (
            (1980, "other_uniformed", "unknown"),
            (2010, "other_uniformed", "unknown"),
            (1980, "uniformed_inactive_training", "unknown"),
            (1987, "uniformed_inactive_training", "unknown"),
            (1988, "uniformed_inactive_training", "ruled_out"),
            (1980, "uniformed_active_duty", "ruled_out"),
        )
    ),
    # The visa paragraph speaks of a stay in the United States.
    *(
        (
            "student_exchange_visas",
            2010,
            {
                "nonresident_alien_status": "nonresident_alien",
                "visa_status": "j1",
                "visa_purpose_service": True,
                **place,
            },
            want,
        )
        for place, want in (
            ({"place_of_work": "united_states"}, "established"),
            ({"place_of_work": "outside_united_states"}, "unknown"),
            ({"place_of_work": "northern_mariana_islands"}, "established"),
            ({}, "unknown"),
        )
    ),
    # Domestic work.
    ("domestic_under_18", 1994, {}, "ruled_out"),
    ("domestic_under_18", 1996, {"age": 40}, "ruled_out"),
    ("domestic_under_18", 1996, {"age": 18}, "unknown"),
    (
        "domestic_under_18",
        1996,
        {
            "age": 16,
            "work_setting": "private_home_domestic",
            "domestic_principal_occupation": False,
        },
        "established",
    ),
    (
        "domestic_pay",
        1996,
        {"work_setting": "private_home_domestic", "pay_form": "cash"},
        "unknown",
    ),
    (
        "domestic_pay",
        1996,
        {"work_setting": "private_home_domestic", "pay_form": "noncash"},
        "established",
    ),
    # To 1994 the farm limit governs a farm home. It counts no pay in kind,
    # and the caller compares cash with it.
    *(
        (
            "farm_pay",
            year,
            {"work_setting": "farm_home_domestic", "pay_form": form},
            want,
        )
        for year, form, want in (
            (1993, "noncash", "established"),
            (1994, "noncash", "established"),
            (1994, "cash", "unknown"),
        )
    ),
    # A governor's residence is a family's home that the State owns.
    ("domestic_pay", 1996, {"government_level": "state"}, "unlikely"),
    ("domestic_pay", 1996, {"incorporation": "corporation"}, "unlikely"),
    ("casual_pay", 1996, {"incorporation": "corporation"}, "ruled_out"),
    # Citizens and temporary admission.
    ("foreign_farm_workers", 1970, {"citizenship": "us_citizen"}, "unlikely"),
    ("foreign_farm_workers", 2010, {"citizenship": "us_citizen"}, "unlikely"),
    (
        "student_exchange_visas",
        2010,
        {"citizenship": "us_citizen"},
        "ruled_out",
    ),
    (
        "philippine_workers_in_guam",
        2010,
        {"citizenship": "us_citizen", "place_of_work": "guam"},
        "ruled_out",
    ),
    (
        "philippine_workers_in_guam",
        2010,
        {
            "country_of_residence": "philippines",
            "place_of_work": "northern_mariana_islands",
            "visa_status": "h2",
        },
        "unknown",
    ),
    # Ships and aircraft.
    (
        "foreign_craft",
        2010,
        {"citizenship": "us_citizen", "government_level": "guam"},
        "ruled_out",
    ),
    (
        "foreign_craft",
        2010,
        {"citizenship": "not_us_citizen", "government_level": "federal"},
        "unknown",
    ),
    ("foreign_craft", 2010, {"place_of_work": "united_states"}, "unlikely"),
    # Out of wages, though covered as self-employment.
    (
        "share_farmers",
        1995,
        {"agricultural_share_arrangement": True},
        "established",
    ),
    (
        "newspaper_sellers",
        1995,
        {
            "age": 40,
            "employee_status": "employee",
            "newspaper_service_arrangement": "fixed_price_vendor",
        },
        "established",
    ),
    (
        "fishing_crews",
        2010,
        {
            "age": 40,
            "fishing_catch_share_arrangement": "meets_former_test",
        },
        "established",
    ),
    (
        "fishing_crews",
        2010,
        {
            "age": 40,
            "fishing_catch_share_arrangement": "meets_former_test_only",
        },
        "ruled_out",
    ),
    *(
        (
            "fishing_crews",
            1980,
            {
                "fishing_catch_share_arrangement": "meets_former_test",
                "payor_treated_as_fica": True,
                **relative,
            },
            want,
        )
        for relative, want in (
            ({"family_relationship": "none"}, "established"),
            ({"family_relationship": "child", "age": 30}, "established"),
            (
                {
                    "family_relationship": "child",
                    "age": 19,
                    "incorporation": "not_corporation",
                },
                "unknown",
            ),
            ({}, "unknown"),
        )
    ),
    (
        "foreign_government",
        1995,
        {
            "citizenship": "us_citizen",
            "foreign_government_service": "direct",
            "place_of_work": "united_states",
        },
        "established",
    ),
    ("tips_pay", 1995, {"tip_income": False}, "ruled_out"),
    ("tips_pay", 1995, {"tip_income": True, "pay_form": "cash"}, "unknown"),
    ("homework_pay", 1995, {"common_law_employee": True}, "ruled_out"),
]


def test_a_home_abroad_says_nothing_about_work_in_guam():
    """The Philippines are abroad, and a home there is one of its terms."""
    alien = {"citizenship": "not_us_citizen"}
    for home, want in (
        ("OH", "unlikely"),
        ("PR", "unlikely"),
        ("abroad", "unknown"),
        ("GU", "unknown"),
        ("MP", "unknown"),
    ):
        result = finding(
            "philippine_workers_in_guam",
            2024,
            **alien,
            state_of_residence=home,
        )
        assert result.standing.value == want


def test_the_entries_without_a_known_case_say_so():
    """Every other unlikely entry names a worker whom both words fit."""
    unsure = {
        entry.entry_id
        for entry in UNLIKELY
        if entry.counterexample.startswith("None is known.")
    }
    assert unsure == {
        "communist_organizations_government_employer",
        "casual_pay_government_employer",
    }


@pytest.mark.parametrize(("exclusion_id", "year", "facts", "want"), EXAMPLES)
def test_examples(exclusion_id, year, facts, want):
    assert finding(exclusion_id, year, **facts).standing.value == want


def test_a_worker_with_no_recorded_fact_has_almost_everything_open():
    findings = exclusion_findings(worker(2000), REGISTRY, EXCLUSION_TABLE)
    assert tuple(findings) == tuple(EXCLUSIONS)
    settled = {
        exclusion_id: result.standing
        for exclusion_id, result in findings.items()
        if result.standing is not Standing.UNKNOWN
    }
    assert settled == {"nonprofit_before_1984": Standing.RULED_OUT}


def test_the_finding_names_what_decided_it():
    by_table = finding("family_employment", 2010, government_level="state")
    assert by_table.entry is EXCLUSION_TABLE["family_government_employer"]
    by_row = finding("railroad", 2010, railroad_covered_service=True)
    assert by_row.entry is None
    assert [(o.rule_id, o.case_id) for o in by_row.outcomes] == [
        ("railroad_1968_2026", "railroad_act_service")
    ]


def test_an_unlisted_exclusion_is_an_error():
    with pytest.raises(UnknownExclusionError):
        exclusion_finding(
            "astronauts", worker(2000), REGISTRY, EXCLUSION_TABLE
        )


def test_a_year_without_a_row_leaves_the_exclusion_open():
    cut = replace(
        REGISTRY,
        rules=tuple(
            rule
            for rule in REGISTRY.rules
            if rule.rule_id != "tribal_council_service_2018_0920"
        ),
    )
    result = exclusion_finding(
        "tribal_council", worker(2020), cut, EXCLUSION_TABLE
    )
    assert result.rows_missing
    assert result.standing is Standing.UNKNOWN


def test_a_day_without_a_row_leaves_the_exclusion_open():
    """With one row taken out, no job in a year that the row reached is
    settled, even a job in months that another row governs."""
    holed = replace(
        REGISTRY,
        rules=tuple(
            rule
            for rule in REGISTRY.rules
            if rule.rule_id != "state_local_1983_1991"
        ),
    )
    facts = {
        "government_level": "state",
        "section_218_coverage": "not_covered",
        "covered_transportation_service": False,
        "public_retirement_system_participation": "qualified_member",
        "state_local_service_kind": "other",
        "election_work": False,
        "public_office_fee_basis": False,
    }
    for year, months, missing in (
        (1982, (4,), False),
        (1983, (1, 2, 3), True),
        (1983, (4,), True),
        (1983, UNKNOWN, True),
        (1987, (6,), True),
        (1991, (8,), True),
        (1992, (8,), False),
    ):
        made = replace(worker(year, **facts), job_months=months)
        whole = exclusion_finding(
            "state_local", made, REGISTRY, EXCLUSION_TABLE
        )
        assert whole.standing is Standing.ESTABLISHED
        result = exclusion_finding("state_local", made, holed, EXCLUSION_TABLE)
        assert result.rows_missing is missing
        assert result.standing is (
            Standing.UNKNOWN if missing else Standing.ESTABLISHED
        )


def test_months_settle_a_change_only_from_one_side():
    """Coverage of a State worker outside any system became mandatory on 2
    July 1991. For every set of months: the job is settled exactly if all of
    them end before that day or start after it."""
    facts = {
        "government_level": "state",
        "section_218_coverage": "not_covered",
        "covered_transportation_service": False,
        "public_retirement_system_participation": "not_qualified_member",
        "state_local_service_kind": "other",
        "election_work": False,
        "public_office_fee_basis": False,
    }
    made = worker(1991, **facts)
    for size in range(1, 13):
        for months in itertools.combinations(range(1, 13), size):
            result = exclusion_finding(
                "state_local",
                replace(made, job_months=months),
                REGISTRY,
                EXCLUSION_TABLE,
            )
            if max(months) < 7:
                assert result.standing is Standing.ESTABLISHED
            elif min(months) > 7:
                assert result.standing is Standing.RULED_OUT
            else:
                assert result.standing is Standing.UNKNOWN


# --- Ruled out is never merely rare -------------------------------------


def combinations(choices, limit=6_000):
    """Every combination, or a fixed sample where there are too many."""
    if math.prod(len(options) for options in choices) <= limit:
        return list(itertools.product(*choices))
    draw = random.Random(410)
    return [
        tuple(draw.choice(options) for options in choices)
        for _ in range(limit)
    ]


@pytest.mark.parametrize("entry", RULED_OUT, ids=lambda e: e.entry_id)
def test_a_ruled_out_entry_denies_every_way_to_establish(entry):
    """No assignment that the entry allows lets the rows establish it.

    With a denied value recorded the facts contradict each other, and the
    finding must say so and settle nothing.
    """
    base = recorded_for(entry)
    names = sorted(row_facts(entry.exclusion_id) - base.keys())
    choices = [(UNKNOWN, *values(name)) for name in names]
    contradictions = 0
    for year in (1970, 1984, 1996, 2020):
        if evaluate(entry.when, worker(year, **base)) is not Truth.TRUE:
            continue
        for combination in combinations(choices):
            facts = {**base, **dict(zip(names, combination, strict=True))}
            component = worker(year, **facts)
            result = exclusion_finding(
                entry.exclusion_id, component, REGISTRY, EXCLUSION_TABLE
            )
            if entry.denied_facts(component):
                contradictions += 1
                assert result.standing is Standing.UNKNOWN
                assert result.contradicted_facts
            else:
                assert result.standing is Standing.RULED_OUT
    assert bool(contradictions) is bool(entry.denies)


@pytest.mark.parametrize(
    "entry",
    [entry for entry in RULED_OUT if entry.denies],
    ids=lambda e: e.entry_id,
)
def test_each_denied_fact_would_otherwise_matter(entry):
    """Some denied value belongs to a way of establishing the exclusion."""
    names = sorted(row_facts(entry.exclusion_id))
    assert entry.denies.keys() & set(names)


@pytest.mark.parametrize(
    ("answer", "want"),
    [
        (Reading.APPLIES, Standing.ESTABLISHED),
        (Reading.DOES_NOT, Standing.RULED_OUT),
        (Reading.OPEN, Standing.UNKNOWN),
    ],
)
def test_a_caller_can_settle_only_what_is_left_open(answer, want):
    """``settle`` hears of the open outcomes and of no other."""
    asked = []

    def settle(exclusion_id, rule, outcome):
        asked.append((exclusion_id, rule.rule_id, outcome.case_id))
        return frozenset({answer})

    tips = worker(1995, tip_income=True, pay_form="cash")
    result = exclusion_finding(
        "tips_pay", tips, REGISTRY, EXCLUSION_TABLE, settle=settle
    )
    assert result.standing is want
    assert asked == [("tips_pay", "tips_service_1968", None)]
    asked.clear()
    noncash = worker(1995, tip_income=True, pay_form="noncash")
    result = exclusion_finding(
        "tips_pay", noncash, REGISTRY, EXCLUSION_TABLE, settle=settle
    )
    assert result.standing is Standing.ESTABLISHED
    assert not asked


def test_no_table_is_assumed():
    for function in (exclusion_finding, exclusion_findings):
        table = inspect.signature(function).parameters["table"]
        assert table.default is inspect.Parameter.empty


def test_the_table_is_an_argument():
    component = worker(1995, government_level="state")
    for table, want in (
        (EXCLUSION_TABLE, Standing.RULED_OUT),
        ({}, Standing.UNKNOWN),
    ):
        result = exclusion_finding(
            "family_employment", component, REGISTRY, table
        )
        assert result.standing is want


def test_contradictory_facts_settle_nothing():
    result = finding(
        "family_employment",
        1970,
        government_level="state",
        family_relationship="spouse",
    )
    assert result.standing is Standing.UNKNOWN
    assert result.contradicted_facts == ("family_relationship",)


# --- Properties ---------------------------------------------------------


@st.composite
def partly_known(draw):
    """An exclusion, a year, full facts near it, and the ones recorded."""
    exclusion_id = draw(st.sampled_from(sorted(EXCLUSIONS)))
    year = draw(st.sampled_from(YEARS))
    full = {
        name: draw(st.sampled_from(values(name)))
        for name in facts_near(exclusion_id)
    }
    kept = draw(st.sets(st.sampled_from(sorted(full))))
    return exclusion_id, year, full, {n: full[n] for n in kept}


@settings(max_examples=400, deadline=None)
@given(partly_known())
def test_a_settled_standing_survives_every_later_fact(case):
    exclusion_id, year, full, known = case
    before = finding(exclusion_id, year, **known)
    after = finding(exclusion_id, year, **full)
    if before.standing in (Standing.ESTABLISHED, Standing.RULED_OUT):
        if after.contradicted_facts:
            assert after.standing is Standing.UNKNOWN
        else:
            assert after.standing is before.standing


@settings(max_examples=400, deadline=None)
@given(partly_known())
def test_unlikely_needs_an_open_question_an_entry_and_no_sign(case):
    exclusion_id, year, _, known = case
    component = worker(year, **known)
    result = exclusion_finding(
        exclusion_id, component, REGISTRY, EXCLUSION_TABLE
    )
    if result.standing is Standing.UNLIKELY:
        assert result.entries
        for entry in result.entries:
            assert entry.standing is Standing.UNLIKELY
            assert evaluate(entry.when, component) is Truth.TRUE
        for sign in coverage_exclusions._SIGNS.get(exclusion_id, ()):
            assert evaluate(sign, component) is not Truth.TRUE
        rows, _, _ = coverage_exclusions._rows_standing(
            EXCLUSIONS[exclusion_id], component, REGISTRY
        )
        assert rows is Standing.UNKNOWN
    if result.standing is Standing.RULED_OUT and result.entries:
        assert {e.standing for e in result.entries} == {Standing.RULED_OUT}


@pytest.mark.parametrize("entry", UNLIKELY, ids=lambda e: e.entry_id)
def test_an_unlikely_entry_never_settles_its_exclusion(entry):
    """Alone it gives unlikely, and a recorded sign takes even that away."""
    base = recorded_for(entry)
    reached = set()
    for year in YEARS:
        component = worker(year, **base)
        result = exclusion_finding(
            entry.exclusion_id, component, REGISTRY, EXCLUSION_TABLE
        )
        rows, _, _ = coverage_exclusions._rows_standing(
            EXCLUSIONS[entry.exclusion_id], component, REGISTRY
        )
        reached.add(result.standing)
        if rows is Standing.UNKNOWN:
            assert result.standing is Standing.UNLIKELY
            assert keeps_open(result, REGISTRY, STRICT)
    assert Standing.UNLIKELY in reached
    for sign in coverage_exclusions._SIGNS.get(entry.exclusion_id, ()):
        if sign.name in base:
            continue
        for value in sign.values:
            facts = {**base, sign.name: value}
            result = finding(entry.exclusion_id, 2010, **facts)
            assert result.standing is not Standing.UNLIKELY


# --- The rule for rare exclusions ---------------------------------------


def bounded(exclusion_id, bound, population="all invented wage workers"):
    """The registry with an INVENTED bound on every row of an exclusion."""
    citation = next(iter(EXCLUSION_TABLE.values())).citations[0]
    candidate = {
        "population": population,
        "bound": bound,
        "citation": citation.to_dict(),
    }
    return replace(
        REGISTRY,
        rules=tuple(
            (
                replace(
                    rule,
                    rare_exclusion={
                        "negligible_candidate": candidate,
                        "searches": (),
                        "strict": "unresolved",
                    },
                )
                if rule.family in EXCLUSIONS[exclusion_id].families
                else rule
            )
            for rule in REGISTRY.rules
        ),
    )


def test_the_registry_cites_no_bound_now():
    for exclusion_id in EXCLUSIONS:
        for year in range(1968, 2027):
            assert cited_bound(exclusion_id, year, REGISTRY) is None


@pytest.mark.parametrize(
    "threshold", [Fraction(1, 10**6), Fraction(1, 100), Fraction(999, 1000)]
)
def test_both_rules_give_the_same_answer_today(threshold):
    negligible = RareExclusionRule.negligible(threshold)
    workers = [{}, *(recorded_for(e) for e in EXCLUSION_TABLE.values())]
    seen = set()
    for facts in workers:
        for year in (1975, 2010):
            findings = exclusion_findings(
                worker(year, **facts), REGISTRY, EXCLUSION_TABLE
            )
            for result in findings.values():
                strict = keeps_open(result, REGISTRY, STRICT)
                assert keeps_open(result, REGISTRY, negligible) is strict
                assert not may_set_aside(result, REGISTRY, negligible)
                assert strict is (
                    result.standing in (Standing.UNLIKELY, Standing.UNKNOWN)
                )
                seen.add(result.standing)
    assert {Standing.UNLIKELY, Standing.UNKNOWN, Standing.RULED_OUT} <= seen


def test_a_cited_bound_below_the_threshold_can_set_an_unlikely_one_aside():
    registry = bounded("communist_organizations", "0.001")
    component = worker(1975, industry="retail_trade")
    result = exclusion_finding(
        "communist_organizations", component, registry, EXCLUSION_TABLE
    )
    assert result.standing is Standing.UNLIKELY
    assert may_set_aside(result, registry, NEGLIGIBLE)
    assert not keeps_open(result, registry, NEGLIGIBLE)
    assert keeps_open(result, registry, STRICT)
    # The bound must be below the threshold, not at it.
    at = RareExclusionRule.negligible(Fraction(1, 1000))
    assert keeps_open(result, registry, at)


def test_an_unknown_exclusion_is_never_set_aside():
    registry = bounded("communist_organizations", "0.001")
    result = exclusion_finding(
        "communist_organizations", worker(1975), registry, EXCLUSION_TABLE
    )
    assert result.standing is Standing.UNKNOWN
    assert keeps_open(result, registry, NEGLIGIBLE)


@pytest.mark.parametrize("bound", ["under 1 percent", "0.1%", "2", "-0.1"])
def test_a_bound_that_is_not_a_plain_share_counts_as_none(bound):
    registry = bounded("communist_organizations", bound)
    assert cited_bound("communist_organizations", 1975, registry) is None


def test_every_row_that_could_apply_needs_a_bound():
    registry = bounded("student_exchange_visas", "0.001")
    # F and J in every year; M from 1987; Q from October 1994.
    assert cited_bound("student_exchange_visas", 1980, registry) == Fraction(
        1, 1000
    )
    assert cited_bound("student_exchange_visas", 2010, registry) == Fraction(
        3, 1000
    )
    partly = replace(
        registry,
        rules=tuple(
            (
                next(r for r in REGISTRY.rules if r.rule_id == rule.rule_id)
                if rule.family == "nonresident_alien_service"
                else rule
            )
            for rule in registry.rules
        ),
    )
    assert cited_bound("student_exchange_visas", 2010, partly) is None


def test_the_rare_rule_is_required():
    result = finding("railroad", 2010, industry="retail_trade")
    with pytest.raises(SettingsError):
        keeps_open(result, REGISTRY, None)
