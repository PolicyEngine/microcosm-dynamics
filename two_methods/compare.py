"""Compare the coverage classifier with the independent second method.

Both sides run on INVENTED facts only. This file changes neither side.

The adapter (`made`) turns one complete setting of the second method's facts into
one classifier component. If a fact is unknown, the classifier gets only the facts
on which every filling agrees; the rest are UNKNOWN. The second method's answer is
the one status that all its fillings give, as its own decide() says.

Run from the clone's root, with its Python:

    .venv/bin/python -B compare.py PART [YEAR ...]

    complete  every complete set of facts that the second method can tell apart
    years     each exclusion's own facts in full, unknowns included, the others at base
    singles   the same own facts with each other fact at each value and unknown
    pairsA, pairsB  the same with two other facts, for the exclusions in PAIR_BLOCKS
    random    random sets of facts with unknowns, over all years
    variants  the other classifier values that one second-method value can mean
    control   the first part again, against broken copies of the classifier's result
    report    merge the saved parts and print each kind of difference

compare_dates.py adds the parts on days, quarters, marks and the classifier's own unknowns.

YEAR can be a year, "regimes" or "all". Each part writes compare-results-3/PART-YEAR.json: counts, and for each kind of difference
the number of settings and one smallest example.
"""

import hashlib
import importlib.util
import itertools
import json
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
#: The clone's folder: the variable CLONE, or else the folder that the program runs in.
CLONE = os.environ.get("CLONE", os.getcwd())
OUT = os.path.join(HERE, "compare-results-3")
sys.path[:0] = [os.path.join(CLONE, "src"), HERE]

import second_method as M  # noqa: E402
from populace_dynamics.income_resources import (  # noqa: E402
    coverage_classifier as K,
)
from populace_dynamics.income_resources.coverage_exclusions import (  # noqa: E402
    EXCLUSION_TABLE,
)
from populace_dynamics.income_resources.coverage_facts import (  # noqa: E402
    FACTS,
    UNKNOWN,
    ClassifierSettings,
    CoverageStatus,
    EarningsComponent,
    PriorTable,
    RareExclusionRule,
)
from populace_dynamics.income_resources.coverage_rules import (  # noqa: E402
    load_registry,
)

def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, file))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


#: The second method as the first comparison read it. It only lists settings here, so that
#: the "first" parts repeat exactly the settings of the first comparison. Every answer comes
#: from M, the corrected second method.
V = _load("second_method_v1", "second_method-v1.py")

WAGES, SELF, NOT, OPEN, BAD = M.WAGES, M.SELF, M.NOT, M.OPEN, M.BAD
U = M.UNKNOWN
NAMES = {"covered_wage": WAGES, "covered_self_employment": SELF,
         "noncovered": NOT, "unresolved": OPEN}
#: Years on each side of every change in either program.
REGIMES = (1970, 1974, 1976, 1977, 1978, 1983, 1984, 1986, 1987, 1988, 1989, 1991, 1992,
           1994, 1995, 1996, 2014, 2018, 2020, 2024)

#: The years of the first comparison's complete part, and of its part with one other fact.
FIRST_YEARS = (1970, 1974, 1976, 1977, 1978, 1980, 1983, 1984, 1985, 1986, 1987, 1988, 1989,
               1991, 1992, 1994, 1995, 1996, 2014, 2018, 2020, 2024)
SINGLES_YEARS = (1970, 1980, 1985, 1987, 1991, 1994, 1996, 2014, 2018, 2020)

# ------------------------------------------------------------------ the adapter

EXEMPT = ("nonprofit_501c3", "other_exempt", "church")

VISAS = ("f_or_j", "m", "q")

#: What the classifier is told when nothing below changes it. The second method has no
#: fact for the lines marked "fixed"; its notes say that it answers as if each were no.
PLAIN = {
    "age": 40, "agricultural_service": "none", "agricultural_share_arrangement": False,
    "american_employer": True, "canada_ministry_certificate": False,  # fixed
    "cash_equivalent_transfer_date": "no_such_transfer",
    "citizenship": "us_citizen", "civil_service_system_required": False,  # fixed
    "college_club_service": "none", "common_law_employee": True,
    "communist_organization_registration": "none",
    "country_of_residence": "united_states", "covered_transportation_service": False,  # fixed
    "craft_service": "none", "days_of_agricultural_work": 0, "direct_seller_contract": False,
    "domestic_principal_occupation": False, "earlier_official_service": False,  # fixed
    "electing_church_service": "none", "election_work": False,
    "election_worker_agreement_term": "none",
    "employee_status": "employee", "employer_exempt_status": "not_exempt",
    "employer_school_nexus": "none", "enrollment": "not_enrolled",
    "family_relationship": "none", "farm_employer_payroll_cents": 0,
    "fishing_rights_income": "none",  # fixed; part_rights compares it with the clause
    "federal_pre1984_link": "none", "federal_retirement_coverage": "none",
    "federal_service_kind": "other_civilian", "fers_or_fsps_election": False,
    "fishing_catch_share_arrangement": "none", "foreign_government_service": "none",
    "government_level": "private", "incorporation": UNKNOWN,
    "international_organization_service": "none", "minister_exemption_1402e": "none",
    "ministerial_service": "none", "mixed_work_in_job": "one_kind",
    "newspaper_distributor_contract": False, "newspaper_service_arrangement": "none",
    "nonprofit_coverage_request": "none",
    "nonprofit_coverage_waiver": "none", "nonprofit_employee_concurrence": "reached",
    "nonresident_alien_status": "not_nonresident_alien", "order_coverage_election": "none",
    "parent_care_exception": False, "pay_form": "cash", "payor_treated_as_fica": False,
    "place_of_work": "united_states", "public_office_1968_exemption_election": False,
    "public_office_fee_basis": False, "public_office_functions": False,
    "public_retirement_system_participation": "not_qualified_member",
    "railroad_covered_employer": False, "railroad_covered_service": False,
    "real_estate_agent_contract": False,
    "religious_order_service": "none", "sect_exemption_1402g": False,
    "section_218_coverage": "not_covered",
    "social_security_agreement_coverage": "none",
    "state_local_service_kind": "other", "statutory_homeworker": False,
    "statutory_student_service": False, "student_criteria_from_2024": False,
    "student_nurse_service": "none", "temporary_farm_admission": "neither",
    "tip_income": False, "trade_or_business": "own_business",
    "transferred_under_section_3582": False, "tribal_council_service": "none",
    "tribal_coverage_agreement": "none", "tribal_federal_recognition": False,
    "tribal_taxes_timely_paid": False, "visa_purpose_service": False,
    "visa_status": "not_nonimmigrant", "work_setting": "employer_business",
}
#: Evidence that decides no case, which the second method doesn't record.
LEFT_UNKNOWN = {"industry", "occupation", "state_of_residence"}
assert PLAIN.keys() | LEFT_UNKNOWN == FACTS.keys()

_EMPLOYER = {
    "private_person": {"incorporation": "not_corporation"},
    # The second method has no fact that says whether an employer is a corporation, so for
    # every employer but a person PLAIN leaves that unknown.
    "business": {},
    "nonprofit_501c3": {"employer_exempt_status": "section_501c3"},
    "other_exempt": {"employer_exempt_status": "other_501a"},
    "church": {"employer_exempt_status": "section_501c3"},
    "federal": {"government_level": "federal"},
    "state_local": {"government_level": "state_or_local"},
    "dc_guam_samoa": {"government_level": "district_of_columbia"},
    "tribe": {"government_level": "tribal"},
    "railroad": {"railroad_covered_employer": True, "railroad_covered_service": True},
    "foreign_government": {"government_level": "foreign_government",
                           "foreign_government_service": "direct"},
    "foreign_instrumentality": {"government_level": "foreign_government"},
    "international_org": {"government_level": "international_organization",
                          "international_organization_service": "designated"},
}
_WORK = {
    "ordinary": {}, "minister": {"ministerial_service": "minister"},
    "religious_order": {"ministerial_service": "order_duties"},
    "student_nurse": {"student_nurse_service": "training_incidental"},
    "club_domestic": {"college_club_service": "local_club_or_chapter"},
    "domestic": {"work_setting": "private_home_domestic"},
    "farm_domestic": {"work_setting": "farm_home_domestic"},
    "casual": {"work_setting": "other_nonbusiness"},
    "farm": {"agricultural_service": "other_agricultural_labor"},
    "homework": {"statutory_homeworker": True, "common_law_employee": False},
    "share_farmer": {"agricultural_share_arrangement": True,
                     "agricultural_service": "other_agricultural_labor"},
    "fishing_crew": {"craft_service": "american_craft"},
    "newspaper_delivery": {"newspaper_service_arrangement": "delivery"},
    "newspaper_vendor": {"newspaper_service_arrangement": "fixed_price_vendor"},
    "election_worker": {"election_work": True},
    "tribal_council": {"tribal_council_service": "member", "tribal_federal_recognition": True},
    "real_estate_or_direct_sales": {},
}
_STATUS = {
    "citizen": {},
    "resident_alien": {"citizenship": "not_us_citizen"},
    "nonresident_alien": {"citizenship": "not_us_citizen",
                          "nonresident_alien_status": "nonresident_alien",
                          "country_of_residence": "other_country"},
}
_VISA = {
    "none": {}, "f_or_j": {"visa_status": "f1"}, "m": {"visa_status": "m1"},
    "q": {"visa_status": "q1"},
    "temporary_farm": {"visa_status": "h2", "temporary_farm_admission": "temporary_admission"},
    "guam_philippine": {"visa_status": "h2", "country_of_residence": "philippines",
                        "place_of_work": "guam"},
}
_PLACE = {
    "us": {}, "american_vessel": {"place_of_work": "outside_united_states",
                                  "craft_service": "american_craft"},
    "foreign_vessel": {"place_of_work": "outside_united_states",
                       "craft_service": "foreign_craft_outside"},
    "abroad": {"place_of_work": "outside_united_states"},
    "northern_marianas": {"place_of_work": "northern_mariana_islands"},
}
_EXEMPT_LAW = {"section_501": "other_501a", "section_521": "section_521_cooperative",
               "section_401a": "section_401a_trust"}
#: Age at the end of the year. "turned_18" is 18 then, and so is a worker whom the second
#: method calls under 18 but who turned 18 after the work: see as_recorded().
_AGE = {"under_18": 16, "turned_18": 18, "18_to_20": 19, "21_or_over": 40}
_STUDENT = {
    "no": {}, "elsewhere": {"enrollment": "regularly_attending"},
    "at_employer": {"enrollment": "regularly_attending", "employer_school_nexus": "own_school",
                    "statutory_student_service": True, "student_criteria_from_2024": True},
}
_STUDENT["at_supported_school"] = dict(_STUDENT["at_employer"],
                                       employer_school_nexus="own_school_auxiliary")
#: The second definition that the same service meets.
_SECOND = {"none": {}, "farm": {"agricultural_service": "other_agricultural_labor"},
           "homework": {"statutory_homeworker": True, "common_law_employee": False},
           "election_worker": {"election_work": True}}
_SPLIT = {"half_or_more": "covered_half_or_more", "under_half": "excluded_more_than_half",
          "varies": "split_not_recorded"}
_CONTRACTS = {"none": (), "general": ("direct_seller_contract",),
              "newspaper": ("newspaper_distributor_contract",),
              "both": ("direct_seller_contract", "newspaper_distributor_contract")}
#: What describes the service. In a mixed job the second method's facts describe the part
#: that isn't employment, and the classifier wants a fact unknown if the parts differ.
_OF_THE_SERVICE = (
    "agricultural_service", "agricultural_share_arrangement", "college_club_service",
    "common_law_employee", "communist_organization_registration", "craft_service",
    "direct_seller_contract", "domestic_principal_occupation", "electing_church_service",
    "election_work", "election_worker_agreement_term", "employee_status",
    "federal_pre1984_link", "federal_retirement_coverage", "federal_service_kind",
    "fers_or_fsps_election", "fishing_catch_share_arrangement", "ministerial_service",
    "newspaper_distributor_contract", "newspaper_service_arrangement",
    "nonprofit_coverage_request", "nonprofit_coverage_waiver",
    "nonprofit_employee_concurrence", "order_coverage_election", "parent_care_exception",
    "pay_form", "payor_treated_as_fica", "public_office_1968_exemption_election",
    "public_office_fee_basis", "public_office_functions", "railroad_covered_service",
    "real_estate_agent_contract", "religious_order_service", "section_218_coverage",
    "state_local_service_kind", "statutory_homeworker", "statutory_student_service",
    "student_criteria_from_2024", "student_nurse_service", "temporary_farm_admission",
    "transferred_under_section_3582", "tribal_council_service", "tribal_coverage_agreement",
    "tribal_taxes_timely_paid", "visa_purpose_service", "work_setting")
_FED_ROLE = {
    "civilian": "other_civilian", "legislative_staff": "legislative_employee",
    "elected": "president_or_congress", "inmate_trainee_emergency": "penal_inmate",
    "active_duty": "uniformed_active_duty",
    "inactive_duty_training": "uniformed_inactive_training",
}
_PAY_FORM = {"cash": {}, "noncash": {"pay_form": "noncash"}, "cash_tips": {"tip_income": True},
             "noncash_tips": {"pay_form": "noncash", "tip_income": True}}
#: Months for before, after and both, in the years in which the second method reads them. A
#: December job can't be shown to start after 19 December 2014.
_MONTHS = {
    1986: {"before": (2,), "after": (9,), "both": (3, 4, 5)},
    1991: {"before": (3,), "after": (9,), "both": (6, 7, 8)},
    1994: {"before": (3,), "after": (11,), "both": (9, 10)},
    2014: {"before": (3,), "after": (12,), "both": (11, 12)},
    2018: {"before": (3,), "after": (11,), "both": (8, 9, 10)},
}


def named_pay(f):
    """Whether the classifier's two uniformed kinds hold this service and pay.

    Its list gives "other_uniformed" for leave without pay from active duty, for service
    creditable to a railroad pension, and for pay that 409(d) doesn't name: tips, and for
    active duty anything in kind. The second method reads unpaid leave for active duty only.
    """
    active = f["fed_role"] == "active_duty"
    out = f["uniformed_exception"] == "railroad_service" or (
        active and f["uniformed_exception"] == "unpaid_leave")
    return not out and f["pay_form"] not in ("cash_tips", "noncash_tips") and not (
        active and f["pay_form"] == "noncash")


def is_kind(f, kind):
    """Whether the work meets the definition as its first or its second kind."""
    return f["work"] == kind or (
        f["second_kind"] == kind and kind in M.PAIRS.get(f["work"], ()))


def whole_amount(year, f):
    """all_counted_pay_of_one_employer: nothing else that a limit on this pay adds up."""
    if f["one_employer"] == "no":
        return False
    counted = set()  # what the limits that this pay can come under add up
    if f["pay_form"] in ("cash_tips", "noncash_tips"):
        counted.add("cash_tips")
    if f["employer"] in EXEMPT:
        counted |= {"other_work", "other_form"}
        if year <= 1977:  # "the remuneration for such service" names no payer
            counted.add("cash_tips")
    if (is_kind(f, "homework") or is_kind(f, "election_worker")
            or (year >= 1995 and (is_kind(f, "farm") or f["work"] == "share_farmer"))):
        counted.add("other_form")
    if f["other_pay"] == "several":  # two or more of the three
        return UNKNOWN if len(counted) == 1 else not counted
    return f["other_pay"] not in counted


def election_terms(year, f):
    """The agreement's rule for election workers, and the coverage of this worker's pay.

    The coverage under the statutory amount is left for the classifier to work out. Its
    fact list has no place for a lower amount, so the coverage under one is recorded.
    """
    limit, pay = f["agreement_election_limit"], f["annual_pay"]
    if limit == "none":
        return "no_exclusion", "covered"
    if limit == "statute" or (limit == "year_100" and 1978 <= year <= 1994) or (
            limit == "quarter_50" and year <= 1977):
        return "statutory_amount", UNKNOWN
    coverage = UNKNOWN
    if f["one_employer"] == "yes":
        if limit == "year_100" and pay >= 100_00:
            coverage = "covered"
        elif pay < (100_00 if limit == "year_100" else 50_00) and (
                f["other_pay"] not in ("other_form", "several")):
            coverage = "not_covered"
    return "lower_amount", coverage


def certificate(year, f):
    """A nonprofit's certificate in the classifier's facts, by the words of their meanings.

    The second method says how much of the pay the certificate covers. The classifier has one
    value for the certificate and one for whom it reaches, and a fact that holds for part of
    the work only stays unknown. "outside" is recorded as a certificate that doesn't reach
    the worker; the parts in compare_dates.py try the other way, a certificate not in effect.
    """
    waiver, reach, request = "none", "reached", "none"
    days, gap, asked = f["certificate_days"], f["deemed_gap"], f["coverage_request"]
    left = days != "inside"  # does the certificate leave any of this pay out?
    if f["coverage_agreement"] == "yes":
        waiver = "actual_certificate"
        if days != "inside":
            reach = "not_reached" if days == "outside" else UNKNOWN
        elif gap != "none" and year <= 1977:
            waiver = "deemed_certificate_inapplicable" if gap == "all" else UNKNOWN
            left = True
    else:
        left = True
    if left and asked == "title_ii_only":
        # The act's request is for somebody whom an actual certificate doesn't reach.
        request = "section_105b"
        reach = UNKNOWN if days == "split" and waiver != "none" else "not_reached"
    elif left and asked == "title_ii_and_tax":
        request = "section_3"
        if waiver in ("deemed_certificate_inapplicable", UNKNOWN):
            request = "section_312c"
        elif days == "split" and waiver != "none":
            waiver = request = UNKNOWN  # the certificate for one part, the request for the other
        else:
            waiver, reach = "deemed_prior_refunded_period", "reached"
    return {"nonprofit_coverage_waiver": waiver, "nonprofit_employee_concurrence": reach,
            "nonprofit_coverage_request": request}


def made(year, f):
    """(kind, whole amount, months, cents, changes from PLAIN) for complete facts."""
    c = {}
    employer, work = f["employer"], f["work"]
    c.update(_EMPLOYER[employer])
    c.update(_STATUS[f["status"]])
    c.update(_PLACE[f["place"]])
    c.update(_VISA[f["visa"]])
    if f["place"] == "northern_marianas":  # the visa's own place is for Guam
        c.update(_PLACE["northern_marianas"])
    c.update(_WORK[work])
    if f["second_kind"] in M.PAIRS.get(work, ()):
        c.update(_SECOND[f["second_kind"]])
        if work == "casual" and f["second_kind"] == "farm" and f["farm_for_profit"] == "yes":
            c["work_setting"] = "farm_nonbusiness"
    if work == "fishing_crew" and f["place"] == "foreign_vessel":
        c["craft_service"] = "foreign_craft_outside"
    c.update(_STUDENT[f["student"]])
    c.update(_PAY_FORM[f["pay_form"]])
    if (f["pay_form"] == "noncash" and f["cash_equivalent"] == "yes" and year >= 1995
            and is_kind(f, "farm")):
        c["pay_form"] = "cash_equivalent_transfer"
        c["cash_equivalent_transfer_date"] = {
            "before": "before_1995_08_07", "after": "from_1995_08_07", "both": UNKNOWN,
        }[f["transfer_months"]] if year == 1995 else "from_1995_08_07"
    if work == "farm_domestic" and year <= 2003:
        # 410(f)(5) named domestic service on a farm until Pub. L. 108-203 (2004).
        c["agricultural_service"] = "other_agricultural_labor"
    yes = {name for name in M.FACTS if f[name] == "yes"}
    own = f["role"] == "own_business"
    c["age"] = _AGE[f["age"]]
    # The fact is about the F, J, M or Q visa. Without one, there's no such purpose.
    c["visa_purpose_service"] = "visa_purpose" in yes and f["visa"] in VISAS
    if "foreign_system_only" in yes:
        c["social_security_agreement_coverage"] = "foreign_laws_only"
    elif "us_system_agreement" in yes and year >= 1978:
        c["social_security_agreement_coverage"] = "united_states_coverage"
    c["american_employer"] = "american_employer" in yes
    if "communist_org" in yes:
        c["communist_organization_registration"] = "in_every_service_quarter"
    c["family_relationship"] = f["relation"].split("_")[0]
    # Both sides define it as a parent's domestic work, so it's no for anything else.
    c["parent_care_exception"] = (
        "parent_care_exception" in yes and work in ("domestic", "farm_domestic")
        and f["relation"] == "parent_of_employer")
    c["domestic_principal_occupation"] = "principal_occupation" in yes
    agreement = "coverage_agreement" in yes
    if employer == "federal":
        role = f["fed_role"]
        c["federal_service_kind"] = _FED_ROLE[role]
        if role in M.UNIFORMED and not named_pay(f):
            c["federal_service_kind"] = "other_uniformed"
        elif role == "civilian" and "peace_corps" in yes:
            c["federal_service_kind"] = "peace_corps_volunteer"
        elif role == "civilian" and f["student_employee"] in ("named", "designated"):
            c["federal_service_kind"] = "hospital_student"
        old = "fed_1983_exclusion" in yes or role == "legislative_staff"
        if year <= 1983:
            if "fed_1983_exclusion" in yes and role == "civilian":
                c["federal_retirement_coverage"] = "established_by_law"
        elif old and "fed_continuing" in yes:
            c["federal_pre1984_link"] = "continuous_since_1983"
        if "fed_exception" in yes and year >= 1987:
            c["fers_or_fsps_election"] = True
        elif ("fed_exception" in yes and year >= 1984 and role == "civilian"
              and "federal_service_kind" in c
              and c["federal_service_kind"] == "other_civilian"):
            c["federal_service_kind"] = "executive_or_judicial_office"
    fees = employer == "state_local" and f["sl_service"] == "fee_basis"
    if employer == "state_local":
        c["section_218_coverage"] = "covered" if agreement else "not_covered"
        if agreement and is_kind(f, "election_worker"):
            c["election_worker_agreement_term"], c["section_218_coverage"] = (
                election_terms(year, f))
        if f["public_office"] != "no":
            c["public_office_functions"] = True
            if f["public_office"] == "not_employee":
                c.update(employee_status="not_employee", common_law_employee=False)
        if "sl_member" in yes:
            c["public_retirement_system_participation"] = "qualified_member"
        if f["sl_service"] == "relief_inmate_emergency":
            c["state_local_service_kind"] = "patient_or_inmate"
        if fees:
            c["public_office_fee_basis"] = True
    if employer == "foreign_instrumentality":
        c["foreign_government_service"] = (
            "qualifying_instrumentality" if "foreign_instr_certified" in yes
            else "other_instrumentality")
    if employer == "international_org":
        c["transferred_under_section_3582"] = "intl_transfer" in yes
    if employer == "other_exempt":
        c["employer_exempt_status"] = _EXEMPT_LAW[f["exempt_law"]]
    if employer in ("nonprofit_501c3", "church") and year <= 1983:
        c.update(certificate(year, f))
    if work == "tribal_council" and agreement:
        late = year > 2018 or (year == 2018 and f["job_months"] == "after")
        c["tribal_coverage_agreement"] = "in_effect" if late else "names_prior_period"
        c["tribal_taxes_timely_paid"] = True
    if work == "religious_order":
        vow = "order_vow" in yes
        c["religious_order_service"] = "vowed_active" if vow else "unvowed"
        if "order_election" in yes:
            c["order_coverage_election"] = "in_effect"
    if employer == "church" and year >= 1984 and "church_election" in yes and not own:
        c["electing_church_service"] = (
            "unrelated_business" if "church_unrelated" in yes
            else "electing_church_ministry" if work in ("minister", "religious_order")
            else "electing_church")
    if work == "fishing_crew":
        c["fishing_catch_share_arrangement"] = {
            "share_only": "meets_former_test", "other": "none",
            # "no other cash pay" is the former test, and goods aren't cash
            "share_and_kind": "meets_former_test",
            "share_and_small_cash": "meets_current_test_only"}[f["fishing_terms"]]
        c["payor_treated_as_fica"] = "fishing_taxed" in yes
    if "contract_3508" in yes:
        if work in ("newspaper_delivery", "newspaper_vendor"):
            c.update(dict.fromkeys(_CONTRACTS[f["seller_words"]], True))
        elif work == "real_estate_or_direct_sales":
            c["real_estate_agent_contract"] = True
    if own:
        c.update(employee_status="not_employee", common_law_employee=False)
    if "se_exemption" in yes:
        if work in ("minister", "religious_order"):
            c["minister_exemption_1402e"] = "in_effect"
        if fees:  # the second method reads its one fact as both
            c["public_office_1968_exemption_election"] = True
        elif work not in ("minister", "religious_order"):
            c["sect_exemption_1402g"] = True
    # One employer's payroll holds its pay, so $2,500 or more meets the second test itself.
    farm = c.get("agricultural_service", "none") != "none" or work == "farm_domestic"
    if "farm_second_test" in yes:
        c["days_of_agricultural_work"] = 20
        c["farm_employer_payroll_cents"] = max(2_500_00, f["annual_pay"])
    elif farm:
        c["farm_employer_payroll_cents"] = (
            f["annual_pay"] if f["one_employer"] == "yes" else min(2_499_99, f["annual_pay"]))
    if "mixed_work" in yes and not own:
        c["mixed_work_in_job"] = ("with_railroad_work" if employer == "railroad"
                                  else _SPLIT[f["pay_period_split"]])
        for name in _OF_THE_SERVICE:
            if name in c and c[name] != PLAIN[name] and name != "pay_form":
                c[name] = UNKNOWN
        if farm and "farm_second_test" not in yes:
            c["farm_employer_payroll_cents"] = min(2_499_99, f["annual_pay"])
        # Nothing says whether an agreement or a transfer covers the other part.
        c.update({name: UNKNOWN for name in {
            "state_local": ("section_218_coverage",),
            "tribe": ("tribal_council_service", "tribal_coverage_agreement"),
            "international_org": ("transferred_under_section_3582",)}.get(employer, ())})
    elif "mixed_work" in yes:
        c["mixed_work_in_job"] = "split_not_recorded"
    months = _MONTHS[year][f["job_months"]] if year in _MONTHS else UNKNOWN
    if year == 1976 and work == "fishing_crew" and "fishing_taxed" in yes:
        # The shares are taken to be handed over in the months of the work.
        months = {"before": (3,), "after": (11,), "both": (9, 10)}[f["transfer_months"]]
    if year == 1977 and c.get("nonprofit_coverage_waiver") == "deemed_certificate_inapplicable":
        months = (1, 2, 3, 4, 5, 6)  # all of this pay came before 1 July 1977
    changes = {k: v for k, v in c.items() if PLAIN[k] != v or type(PLAIN[k]) is not type(v)}
    return ("self_employment" if own else "wage", whole_amount(year, f), months,
            f["annual_pay"], changes)


def join(parts):
    """What is still recorded if the truth can be any of these components."""
    parts = list(parts)
    first = parts[0]
    if len(parts) == 1:
        return first
    kinds = {p[0] for p in parts}
    single = first[1] if all(p[1] is first[1] for p in parts) else UNKNOWN
    months = first[2] if all(p[2] == first[2] for p in parts) else UNKNOWN
    changes = {}
    for name in set().union(*(p[4] for p in parts)):
        values = {(type(v), v) for v in (p[4].get(name, PLAIN[name]) for p in parts)}
        value = values.pop()[1] if len(values) == 1 else UNKNOWN
        if name == "mixed_work_in_job" and value is UNKNOWN and not (
                {(str, "one_kind"), (type(UNKNOWN), UNKNOWN)} & {
                    (type(v), v) for v in (p[4].get(name, PLAIN[name]) for p in parts)}):
            value = "split_not_recorded"  # the job is mixed, whichever way
        if value is UNKNOWN or value != PLAIN[name]:
            changes[name] = value
    # The type and the amount belong to the record and are never unknown.
    kind = first[0] if len(kinds) == 1 else None
    cents = first[3] if all(p[3] == first[3] for p in parts) else None
    return kind, single, months, cents, changes


def unstated(part):
    """The same record, with nothing said about a mix of work."""
    return (*part[:4], dict(part[4], mixed_work_in_job=UNKNOWN))


# ------------------------------------------------------------------ both answers

CLASSIFIER = K.CoverageClassifier(
    registry=load_registry(), exclusion_table=EXCLUSION_TABLE,
    settings=ClassifierSettings(RareExclusionRule.strict(), PriorTable.empty()))
_SEEN = {}


def key_of(year, part):
    kind, single, months, cents, changes = part
    return year, kind, single, months, cents, tuple(sorted(changes.items()))


def classify(year, part):
    """(status, sure cents, first reasons) from the classifier, kept by component."""
    key = key_of(year, part)
    if key not in _SEEN:
        kind, single, months, cents, changes = part
        result = CLASSIFIER.classify(EarningsComponent(
            component_id="INVENTED", income_year=year, remuneration_type=kind,
            amount_cents=cents, all_counted_pay_of_one_employer=single,
            job_months=months,
            facts={**PLAIN, **changes}))
        (status,) = [s.value for s in CoverageStatus if result.numerators.of(s)]
        why = tuple(
            "facts_contradict %s | %s" % (",".join(r.facts), r.exclusion_id or r.clause)
            if r.code.value == "facts_contradict"
            else "%s %s" % (r.code.value, r.exclusion_id or r.clause or ",".join(r.facts))
            for r in result.reasons if r.code.value != "no_exclusion_applies")
        _SEEN[key] = (NAMES[status], result.covered_in_any_case_cents, why,
                      result.credit_and_tax.value)
    return _SEEN[key]


def second(year, f, tax=False):
    """(status, sure cents, reason) from the second method, for complete facts."""
    j = M.Job(year, f, tax)
    status = M.one_filling(j)
    problem = M.clash(j)
    if problem:
        return BAD, 0, problem
    return status, j.sure or 0, j.why


def as_recorded(year, f):
    """The second method's answer if it knew no more than the classifier's record can say.

    A year-end age of 18 fits a worker who was 17 or 18 at the time. A job in December
    2014 can fall on either side of 19 December.
    """
    loose = {}
    if f["age"] == "turned_18":
        loose["age"] = ["under_18", "turned_18"]
    if year == 2014 and f["job_months"] == "after":
        loose["job_months"] = "both"
    if not loose:
        return None
    return M.decide(year, dict(f, **loose))["status"]


# ------------------------------------------------------------------ keeping findings

def keep_findings():
    """Let the classifier reuse a finding for the same facts. It changes no answer.

    exclusion_finding() is a function of the facts that its exclusion's conditions,
    entries and signs name, and of the record's own fields. check_kept() compares the
    kept answers with the untouched classifier's.
    """
    import populace_dynamics.income_resources.coverage_conditions as Q
    import populace_dynamics.income_resources.coverage_exclusions as E
    from populace_dynamics.income_resources.coverage_facts import EXCLUSIONS

    family_facts = {}
    for rule in CLASSIFIER.registry.rules:
        for test in Q.CONDITIONS.get(rule.rule_id, {}).values():
            family_facts.setdefault(rule.family, set()).update(test.facts)
    for family, test in Q._ENTRY.items():
        family_facts.setdefault(family, set()).update(test.facts)
    reads = {}
    for name, exclusion in EXCLUSIONS.items():
        facts = set()
        families = set(exclusion.families)
        if name == "state_local":
            families |= {"election_work", "self_employment_public_office"}
        for family in families:
            facts |= family_facts.get(family, set())
        for entry in EXCLUSION_TABLE.values():
            if entry.exclusion_id == name:
                facts |= entry.when.facts | set(entry.denies)
        for sign in E._SIGNS.get(name, ()):
            facts |= sign.facts
        for guards in (E._NOT_SETTLED_BY_ROWS, E._NOT_ESTABLISHED_BY_ROWS):
            if name in guards:
                facts |= guards[name].facts
        facts |= {"pay_form", "tip_income", "mixed_work_in_job"}
        if exclusion.step == 7 or name == "state_local":  # what a pay limit reads
            facts |= {"days_of_agricultural_work", "farm_employer_payroll_cents",
                      "agricultural_service", "cash_equivalent_transfer_date", "work_setting",
                      "statutory_homeworker", "employer_exempt_status", "election_work",
                      "government_level", "public_office_fee_basis"}
            facts |= Q.PAY_COUNTED_UNDER_409G.facts
        reads[name] = tuple(sorted(facts))
    kept, plain = {}, K.exclusion_finding

    def finding(name, component, registry, table, settle):
        facts = component.facts
        key = (name, component.income_year, component.remuneration_type,
               component.all_counted_pay_of_one_employer, component.job_months, component.amount_cents,
               tuple([facts[n] for n in reads[name]]))
        if key not in kept:
            kept[key] = plain(name, component, registry, table, settle)
        return kept[key]

    # The same finding means the same recorded facts, as far as its exclusion reads them.
    plain_explain, plain_answers = K._explain, K._family_answers
    causes, answers = {}, {}

    def explain(found, component, registry):
        key = id(found)  # `kept` holds the finding, so its id isn't used again
        if key not in causes:
            causes[key] = plain_explain(found, component, registry)
        return causes[key]

    family_reads = {family: tuple(sorted(facts | {"pay_form", "tip_income", "mixed_work_in_job"}))
                    for family, facts in family_facts.items()}

    def family_answers(family, clause, component, registry):
        facts = component.facts
        key = (family, clause, component.income_year, component.job_months,
               component.remuneration_type, component.all_counted_pay_of_one_employer, component.amount_cents,
               tuple([facts[n] for n in family_reads[family]]))
        if key not in answers:
            answers[key] = plain_answers(family, clause, component, registry)
        return answers[key]

    fast = (finding, explain, family_answers)
    use(fast)
    return (plain, plain_explain, plain_answers), fast


def use(functions):
    K.exclusion_finding, K._explain, K._family_answers = functions


def check_kept(plain, fast, every=100):
    """Compare every 100th kept answer with the untouched classifier's."""
    checked = 0
    sample = list(_SEEN.items())[::every]
    use(plain)
    try:
        for (year, kind, single, months, cents, changes), answer in sample:
            del _SEEN[year, kind, single, months, cents, changes]
            if classify(year, (kind, single, months, cents, dict(changes))) != answer:
                raise AssertionError((year, changes))
            checked += 1
    finally:
        use(fast)
    return checked


# ------------------------------------------------------------------ why complete facts differ


def _reads(f, **wanted):
    return all(f[n] in v if isinstance(v, tuple) else f[n] == v for n, v in wanted.items())


def _set(**changes):
    return lambda f: dict(f, **changes)


PAY_WORK = ("homework", "casual", "farm", "share_farmer", "domestic", "farm_domestic")


def _full_pay(f):
    """Cash far over every limit, in work without a limit of its own."""
    return dict(f, pay_form="cash", farm_second_test="yes", annual_pay=2000000,
                one_employer="yes", work="ordinary" if f["work"] in PAY_WORK else f["work"])


#: Each cause of a difference: when it can be at work, and the change that takes it away.
#: explain() names a cause only if the difference goes when the change is made.
CAUSES = (
    ("pay of an exempt employer for another year's work",
     lambda y, f: y <= 1978 and f["employer"] in EXEMPT and f["earned_when"] == "other_year",
     _set(earned_when="this_year")),
    ("a share of the catch with extras in kind",
     lambda y, f: _reads(f, work="fishing_crew", fishing_terms="share_and_kind"),
     _set(fishing_terms="share_only")),
    ("shares of 1976 treated as taxed",
     lambda y, f: y == 1976 and _reads(f, work="fishing_crew", fishing_taxed="yes"),
     _set(fishing_taxed="no")),
    ("the months of pay that a deemed certificate leaves out in 1977",
     lambda y, f: y == 1977 and f["employer"] in EXEMPT and _reads(
         f, coverage_agreement="yes", certificate_days="inside", deemed_gap="all"),
     _set(deemed_gap="none", coverage_request="none")),
    ("a request without its certificate",
     lambda y, f: y <= 1983 and f["employer"] in ("nonprofit_501c3", "church") and _reads(
         f, coverage_agreement="no", coverage_request="title_ii_only"),
     _set(coverage_request="none")),
    ("a request for work after June 1977",
     lambda y, f: 1978 <= y <= 1983 and f["employer"] in ("nonprofit_501c3", "church")
     and f["coverage_request"] == "title_ii_and_tax",
     _set(coverage_request="none")),
    ("a request for part of the work",
     lambda y, f: y <= 1983 and f["employer"] in ("nonprofit_501c3", "church")
     and f["coverage_request"] != "none" and _reads(f, certificate_days="split"),
     _set(coverage_request="none")),
    ("a request for a nonprofit's pay",
     lambda y, f: y <= 1983 and f["employer"] in ("nonprofit_501c3", "church")
     and f["coverage_request"] != "none", _set(coverage_request="none")),
    ("a certificate that covers part of the pay",
     lambda y, f: y <= 1983 and f["employer"] in ("nonprofit_501c3", "church")
     and f["coverage_agreement"] == "yes" and (
         f["certificate_days"] == "split" or f["deemed_gap"] == "part"),
     _set(certificate_days="inside", deemed_gap="none")),
    ("a farmers' cooperative", lambda y, f: _reads(f, employer="other_exempt",
                                                   exempt_law="section_521"),
     _set(exempt_law="section_501")),
    ("a pension trust", lambda y, f: _reads(f, employer="other_exempt",
                                            exempt_law="section_401a"),
     _set(exempt_law="section_501")),
    ("a student in a D.C. hospital",
     lambda y, f: _reads(f, employer="dc_guam_samoa", student_employee=("named", "designated")),
     _set(student_employee="no")),
    ("a student in a federal hospital",
     lambda y, f: _reads(f, employer="federal", student_employee=("named", "designated")),
     _set(student_employee="no")),
    ("the Guam paragraph in the Northern Mariana Islands",
     lambda y, f: _reads(f, place="northern_marianas", visa="guam_philippine"),
     _set(place="us")),
    ("work in the Northern Mariana Islands to 1986",
     lambda y, f: y <= 1986 and f["place"] == "northern_marianas", _set(place="us")),
    ("work in the Northern Mariana Islands from 1987",
     lambda y, f: y >= 1987 and f["place"] == "northern_marianas", _set(place="us")),
    ("a child on a parent's boat in 1986",
     lambda y, f: y == 1986 and _reads(f, work="fishing_crew", relation="child_of_employer"),
     _set(relation="none")),
    ("another country's system, in a job recorded as mixed",
     lambda y, f: _reads(f, foreign_system_only="yes", mixed_work="yes"),
     _set(mixed_work="no")),
    ("cash tips and an exempt employer's limit",
     lambda y, f: f["pay_form"] == "cash_tips" and f["employer"] in EXEMPT,
     _set(employer="business")),
    ("sure amount: pay just under four quarters or twelve months of the limit",
     lambda y, f: 19996 < f["annual_pay"] < 20000 or 23988 < f["annual_pay"] < 24000,
     lambda f: dict(f, annual_pay=20000 if f["annual_pay"] < 20000 else 24000)),
    ("a public office and a kind of work named in 411(c)(2)",
     lambda y, f: f["employer"] == "state_local" and f["public_office"] == "employee",
     _set(public_office="no")),
    ("papers under the general direct-seller words",
     lambda y, f: f["work"] in ("newspaper_delivery", "newspaper_vendor") and _reads(
         f, contract_3508="yes", seller_words=("general", "both")),
     _set(contract_3508="no")),
    ("agreement with a lower amount for election workers",
     lambda y, f: _reads(f, employer="state_local", coverage_agreement="yes",
                         agreement_election_limit=("quarter_50", "year_100")),
     _set(agreement_election_limit="none")),
    ("agreement with the statutory amount for election workers",
     lambda y, f: _reads(f, employer="state_local", coverage_agreement="yes",
                         agreement_election_limit="statute"),
     _set(agreement_election_limit="none")),
    ("section 3508 contract and a clause that counts the service in",
     lambda y, f: f["contract_3508"] == "yes" and (
         (f["employer"] == "state_local" and f["coverage_agreement"] == "yes")
         or (f["employer"] == "federal" and (f["fed_role"] in M.UNIFORMED
                                             or f["peace_corps"] == "yes"))),
     _set(contract_3508="no")),
    ("age recorded at year's end", lambda y, f: f["age"] == "turned_18",
     _set(age="18_to_20")),
    ("month of 19 December 2014",
     lambda y, f: y == 2014 and _reads(f, job_months="after", communist_org="yes"),
     _set(job_months="both")),
    ("domestic pay of 1994",
     lambda y, f: y == 1994 and f["work"] in ("domestic", "farm_domestic")
     and 5000 <= f["annual_pay"] < 100000,
     _set(annual_pay=2000000, farm_second_test="yes")),
    ("domestic work in a farm home in 1994",
     lambda y, f: y == 1994 and f["work"] == "farm_domestic", _set(work="domestic")),
    ("cash tips and the pay limit of a kind of work",
     lambda y, f: f["pay_form"] == "cash_tips" and (
         f["work"] in PAY_WORK or f["second_kind"] in ("farm", "homework")),
     _set(work="ordinary", second_kind="none")),
    ("tips in kind, and another reason",
     lambda y, f: f["pay_form"] == "noncash_tips", _set(pay_form="noncash")),
    ("other pay from the same employer",
     lambda y, f: f["other_pay"] != "none", _set(other_pay="none")),
    ("home work paid in kind by more than one employer",
     lambda y, f: _reads(f, work="homework", pay_form="noncash", one_employer="no"),
     _set(one_employer="yes")),
    ("uniformed pay under a limit, or in kind",
     lambda y, f: f["employer"] == "federal" and (
         f["fed_role"] == "active_duty"
         or (y >= 1988 and f["fed_role"] == "inactive_duty_training")), _full_pay),
    ("a volunteer's pay that isn't cash",
     lambda y, f: _reads(f, employer="federal", fed_role="civilian", peace_corps="yes"),
     _full_pay),
    ("share farmer under a clause that includes the work, and a farm pay limit",
     lambda y, f: f["work"] == "share_farmer",
     _set(pay_form="cash", farm_second_test="yes", annual_pay=2000000)),
    ("transfer under 410(r), another exclusion and a pay limit",
     lambda y, f: y >= 1995 and _reads(f, employer="international_org", intl_transfer="yes")
     and (f["pay_form"] != "cash" or f["annual_pay"] < 2000000), _full_pay),
    ("unpaid leave from active duty",
     lambda y, f: _reads(f, employer="federal", uniformed_exception="unpaid_leave"),
     _set(uniformed_exception="none")),
    ("service creditable to a railroad pension",
     lambda y, f: _reads(f, employer="federal", uniformed_exception="railroad_service"),
     _set(uniformed_exception="none")),
    ("exchange visa and work outside the United States",
     lambda y, f: f["place"] != "us" and _reads(f, visa=VISAS, visa_purpose="yes",
                                                status="nonresident_alien"),
     _set(place="us")),
    ("work outside the United States", lambda y, f: f["place"] != "us", _set(place="us")),
    ("agreement, a student and another exclusion",
     lambda y, f: f["student"] != "no" and _reads(f, employer="state_local",
                                                  coverage_agreement="yes"),
     _set(coverage_agreement="no")),
    ("agreement and another exclusion",
     lambda y, f: f["coverage_agreement"] == "yes"
     and (f["employer"] == "state_local" or f["work"] == "tribal_council"),
     lambda f: dict(f, coverage_agreement="no", work="ordinary"
                    if f["work"] == "tribal_council" else f["work"])),
    ("casual work and a corporation",
     lambda y, f: f["work"] == "casual" and f["employer"] != "private_person",
     _set(work="ordinary")),
    ("election worker under the pay limit, paid by fees after the 1968 election",
     lambda y, f: _reads(f, employer="state_local", work="election_worker",
                         sl_service="fee_basis", se_exemption="yes"),
     _set(sl_service="ordinary")),
    ("member of the retirement system, paid by fees after the 1968 election",
     lambda y, f: y >= 1991 and _reads(f, employer="state_local", sl_service="fee_basis",
                                       sl_member="yes", se_exemption="yes"),
     _set(se_exemption="no")),
    ("fishing pay before 1989", lambda y, f: y <= 1988 and f["work"] == "fishing_crew",
     _set(work="ordinary")),
    ("legislative staff",
     lambda y, f: y >= 1984 and _reads(f, employer="federal", fed_role="legislative_staff"),
     _set(fed_role="civilian", fed_exception="no", fed_1983_exclusion="no",
          peace_corps="no")),
    ("sect exemption and an electing church's pay, 1984 to 1989",
     lambda y, f: 1984 <= y <= 1989 and _reads(f, se_exemption="yes", employer="church",
                                               church_election="yes"),
     _set(se_exemption="no")),
    ("sect exemption in 1986 to 1989",
     lambda y, f: 1986 <= y <= 1989 and f["se_exemption"] == "yes",
     _set(se_exemption="no")),
    ("electing church and an electing order",
     lambda y, f: y >= 1984 and _reads(f, employer="church", church_election="yes",
                                       work="religious_order", order_vow="yes",
                                       order_election="yes"),
     _set(church_election="no")),
    ("nonresident alien's business under an agreement before 1984",
     lambda y, f: 1978 <= y <= 1983 and _reads(f, us_system_agreement="yes",
                                               status="nonresident_alien"),
     _set(us_system_agreement="no")),
    ("pay of an electing order's member under an exempt employer's limit",
     lambda y, f: f["employer"] in EXEMPT and _reads(
         f, work="religious_order", order_vow="yes", order_election="yes"),
     _set(employer="business")),
    ("farm transfers on both sides of 7 August 1995",
     lambda y, f: y == 1995 and _reads(f, cash_equivalent="yes", transfer_months="both"),
     _set(transfer_months="after")),
    ("two kinds of work", lambda y, f: f["second_kind"] != "none", _set(second_kind="none")),
    ("mixed work for D.C. or a territory",
     lambda y, f: _reads(f, employer="dc_guam_samoa", mixed_work="yes"),
     _set(mixed_work="no")),
    ("mixed work, half or more employment",
     lambda y, f: _reads(f, mixed_work="yes", pay_period_split="half_or_more"),
     _set(mixed_work="no")),
    ("mixed work, less than half employment",
     lambda y, f: _reads(f, mixed_work="yes", pay_period_split="under_half"),
     _set(mixed_work="no")),
    ("a split that varies, and a pay limit that takes out all of the pay",
     lambda y, f: _reads(f, mixed_work="yes", pay_period_split="varies")
     and f["annual_pay"] < 10000 and (
         f["pay_form"] == "cash_tips" or f["employer"] in EXEMPT),
     _set(mixed_work="no")),
    ("sure amount: two quarterly limits",
     lambda y, f: y <= 1977 and f["employer"] in EXEMPT
     and f["work"] in ("casual", "homework"),
     _set(work="ordinary")),
)

#: Causes that the corrections should have removed, and other single facts. They're tried
#: only if CAUSES doesn't explain a difference, so a difference under one of these names
#: means that the correction didn't hold.
LAST = (
    ("railroad and a kind of work named in 411(c)(2)",
     lambda y, f: _reads(f, employer="railroad"), _set(employer="business")),
    ("cash tips", lambda y, f: f["pay_form"] == "cash_tips", _set(pay_form="cash")),
    ("inactive duty training before 1988",
     lambda y, f: y <= 1987 and _reads(f, employer="federal",
                                       fed_role="inactive_duty_training"),
     _set(fed_role="civilian")),
    ("uniformed service and another exclusion",
     lambda y, f: _reads(f, employer="federal", fed_role=M.UNIFORMED),
     _set(fed_role="civilian")),
    ("Peace Corps volunteer and another exclusion",
     lambda y, f: _reads(f, employer="federal", fed_role="civilian", peace_corps="yes"),
     _set(peace_corps="no")),
    ("transfer under 410(r) and another exclusion",
     lambda y, f: y >= 1995 and _reads(f, employer="international_org", intl_transfer="yes"),
     _set(intl_transfer="no")),
    ("tribal council before 20 September 2018",
     lambda y, f: y <= 2018 and _reads(f, employer="tribe", work="tribal_council"),
     _set(work="ordinary")),
    ("M visa in 1987 and 1988", lambda y, f: y in (1987, 1988) and f["visa"] == "m",
     _set(visa_purpose="no")),
    ("sect exemption for a church employee in 1984 and 1985",
     lambda y, f: y in (1984, 1985) and _reads(f, se_exemption="yes", employer="church",
                                               church_election="yes"),
     _set(se_exemption="no")),
    ("farm admission and domestic work from 2004",
     lambda y, f: y >= 2004 and _reads(f, visa="temporary_farm", work="farm_domestic"),
     _set(work="farm")),
    ("section 3508 contract", lambda y, f: f["contract_3508"] == "yes",
     _set(contract_3508="no")),
    ("another country's system", lambda y, f: f["foreign_system_only"] == "yes",
     _set(foreign_system_only="no")),
    ("sure amount: exempt employer's pay in kind",
     lambda y, f: y <= 1977 and f["employer"] in EXEMPT and f["pay_form"] == "noncash",
     _set(pay_form="cash")),
    ("home work paid in kind", lambda y, f: _reads(f, work="homework", pay_form="noncash"),
     _set(pay_form="cash")),
)

#: The pairs of facts that the classifier alone calls contradictory, in plain words.
CLASHES = (
    ("own business and an employee's facts",
     ("statutory_homeworker,employee_status", "section_218_coverage,employee_status",
      "federal_service_kind,employee_status", "employee_status",
      "common_law_employee,employee_status",
      "tribal_coverage_agreement,employee_status")),
    ("Q visa and work outside the United States", ("visa_status,place_of_work",)),
    ("high federal office and another kind of work", ("federal_service_kind",)),
    ("a soldier's or a volunteer's pay recorded as tips", ("federal_service_kind,tip_income",)),
    ("mixed work, though the other facts put all of it on one side", ("mixed_work_in_job",)),
    ("a share of the catch paid as tips", ("fishing_catch_share_arrangement,tip_income",)),
    ("an agreement and work that it must leave out", ("section_218_coverage",)),
    ("another country's system and an agreement",
     ("section_218_coverage,social_security_agreement_coverage",
      "tribal_coverage_agreement,social_security_agreement_coverage")),
)


def clash_label(year, facts, why):
    """A name for a pair that the classifier alone calls contradictory."""
    names = why.split(" ", 1)[1].split(" | ")[0]
    if facts["contract_3508"] == "yes" and facts["role"] == "employee" and (
            "newspaper_distributor_contract" in names or "employee_status" in names
            or "section_218_coverage" in names):
        return "contradictory to the classifier: section 3508 and work that a clause includes"
    for label, sets in CLASHES[::-1]:
        if names in sets:
            return "contradictory to the classifier: " + label
    if "federal_service_kind" in names and (
            facts["fed_role"] == "elected" or facts["fed_exception"] == "yes"):
        return "contradictory to the classifier: " + CLASHES[2][0]
    return "contradictory to the classifier: " + names


def same(theirs, ours):
    return theirs[0] == ours[0] and (ours[0] != OPEN or (theirs[1] or 0) == ours[1])


def explain(year, facts):
    """The causes whose removal ends a difference between complete facts' answers."""
    def differs(f):
        theirs = second(year, f)
        return theirs[0] != BAD and not same(theirs, classify(year, made(year, f)))

    ours = classify(year, made(year, facts))
    if ours[2] and ours[2][0].startswith("facts_contradict"):
        return clash_label(year, facts, ours[2][0])
    live = [(name, change) for name, when, change in CAUSES if when(year, facts)]
    for size in (1, 2, 3):
        for causes in itertools.combinations(live, size):
            f = facts
            for _, change in causes:
                f = change(f)
            if second(year, f)[0] != BAD and not differs(f):
                return " + ".join(name for name, _ in causes)
    for name, when, change in LAST:
        if when(year, facts):
            f = change(facts)
            if second(year, f)[0] != BAD and not differs(f):
                return "LAST: " + name
    f = facts
    for _, change in live:
        f = change(f)
    if not differs(f):
        return "four or more causes: " + " + ".join(name for name, _ in live)
    return "UNEXPLAINED"


# ------------------------------------------------------------------ tallies

class Tally:
    """Counts, and each kind of difference with its smallest example."""

    def __init__(self):
        self.counts, self.kinds = {}, {}

    def add(self, name, n=1):
        self.counts[name] = self.counts.get(name, 0) + n

    def differ(self, label, year, facts, theirs, ours):
        """Keep one difference under its label and its two answers."""
        kind = "%s | %s | %s" % (label, theirs[0], ours[0])
        changed = [n for n in M.ALL_NAMES if facts[n] != M.BASE[n]]
        size = [len(changed), sum(facts[n] == U for n in changed), abs(year - 2020)]
        old = self.kinds.get(kind)
        n = 1 + (old["n"] if old else 0)
        if old is None or size < old["size"]:
            old = {"size": size, "year": year, "facts": {n: facts[n] for n in changed},
                   "second": [theirs[0], theirs[1] or 0, theirs[2]],
                   "classifier": [ours[0], ours[1], list(ours[2][:4])]}
        self.kinds[kind] = dict(old, n=n)

    def data(self):
        return {"counts": self.counts, "kinds": self.kinds}


def merge(all_data):
    total = Tally()
    for data in all_data:
        for name, n in data["counts"].items():
            total.add(name, n)
        for kind, new in data["kinds"].items():
            old = total.kinds.get(kind)
            n = new["n"] + (old["n"] if old else 0)
            if old is None or new["size"] < old["size"]:
                old = new
            total.kinds[kind] = dict(old, n=n)
    return total


# ------------------------------------------------------------------ the parts

def part_complete(year, tally, keep=1.0, answer=None, given=None):
    """Every complete set of facts that the listing method's rules can tell apart.

    fillings() follows the facts that its rules read. A fact that no rule read can't
    change that method's answer, so it stays at base for the classifier: whether the
    classifier reads it is left to the other parts. `answer` replaces the classifier's
    result, for the control. `given` limits the values of some facts.
    """
    pick = random.Random(year)
    for status, filled, _, weight in LISTS.fillings(year, given or {}):
        tally.add("groups")
        tally.add("combinations", weight)
        if status == BAD:
            tally.add("contradictory groups")
            tally.add("contradictory combinations", weight)
            continue
        if keep < 1 and pick.random() > keep:
            continue
        facts = dict(M.BASE, **filled)
        theirs = second(year, facts)
        ours = classify(year, made(year, facts))
        tally.add("compared")
        if answer is not None:
            if theirs[0] == BAD:
                continue
            ours = answer(year, facts, ours)
            tally.add("same" if same(theirs, ours) else "differ")
            continue
        compare_one(year, facts, theirs, ours, tally)


def compare_one(year, facts, theirs, ours, tally):
    """Tally one setting of complete facts."""
    if theirs[0] == BAD:
        tally.add("contradictory to the second method")
        if ours[0] != OPEN:
            tally.differ("contradictory to the second method alone: " + theirs[2],
                         year, facts, theirs, ours)
        return
    if same(theirs, ours):
        tally.add("both " + theirs[0])
        return
    tally.add("differ")
    tally.differ(explain(year, facts), year, facts, theirs, ours)


def part_drawn(year, tally, employer, draws=6000):
    """Random complete settings of every fact, for one employer.

    A draw follows the facts that the second method's rules read, and gives each its base
    value half the time. A fact that no rule read stays at base.
    """
    pick = random.Random("%d %s" % (year, employer))
    cells = all_pay(year)
    for _ in range(draws):
        facts = {"employer": employer}
        while True:
            j = M.Job(year, facts)
            try:
                M.one_filling(j)
                problem = M.clash(j)
                break
            except M.Need as need:
                name = need.args[0]
                values = cells if name == "annual_pay" else M.FACTS[name]
                facts[name] = (M.BASE[name] if pick.random() < 0.5 and M.BASE[name] in values
                               else pick.choice(values))
        tally.add("drawn")
        if problem:
            tally.add("contradictory to the second method")
            continue
        facts = dict(M.BASE, **facts)
        tally.add("compared")
        compare_one(year, facts, second(year, facts), classify(year, made(year, facts)),
                    tally)


#: Whose fact lists the parts go through: V for the first comparison's settings, else M.
LISTS = M


#: Each exclusion's own facts: fixed changes, then the values of each fact. "unknown" is
#: added to every one but role and annual_pay, which the classifier's record always has.
OWN = {
    "federal": ({}, {"employer": ("federal", "business"), "fed_role": None,
                     "fed_1983_exclusion": None, "fed_continuing": None,
                     "fed_exception": None}),
    "state and local": ({}, {"employer": ("state_local", "business"),
                             "work": ("ordinary", "election_worker"),
                             "coverage_agreement": None, "sl_member": None,
                             "sl_service": None, "job_months": 1991}),
    "D.C. and territories": ({}, {"employer": ("dc_guam_samoa", "business")}),
    "tribal council": ({}, {"employer": ("tribe", "business"),
                            "work": ("tribal_council", "ordinary"),
                            "coverage_agreement": None, "job_months": 2018}),
    "railroad": ({}, {"employer": ("railroad", "business")}),
    "foreign government": ({}, {
        "employer": ("foreign_government", "foreign_instrumentality", "business"),
        "foreign_instr_certified": None, "status": None, "place": ("us", "abroad"),
        "american_employer": None}),
    "international organization": ({}, {
        "employer": ("international_org", "business"), "intl_transfer": None,
        "status": None, "place": ("us", "abroad"), "american_employer": None}),
    "nonprofit before 1984": ({}, {
        "employer": ("nonprofit_501c3", "church", "business"), "coverage_agreement": None}),
    "ministers and orders": ({}, {
        "work": ("minister", "religious_order", "ordinary"), "order_vow": None,
        "order_election": None, "se_exemption": None}),
    "electing churches": ({}, {
        "employer": ("church", "business"), "church_election": None,
        "church_unrelated": None, "work": ("ordinary", "minister"), "se_exemption": None}),
    "college clubs": ({}, {"work": ("club_domestic", "ordinary"), "student": None}),
    "students": ({}, {"student": None, "coverage_agreement": None,
                      "employer": ("nonprofit_501c3", "state_local", "business")}),
    "student nurses": ({}, {"work": ("student_nurse", "ordinary"), "student": None}),
    "family": ({}, {"employer": ("private_person", "business"), "relation": None, "age": None,
                    "work": ("ordinary", "domestic", "casual"),
                    "parent_care_exception": None}),
    "domestic under 18": ({}, {
        "employer": ("private_person", "business"), "age": None,
        "work": ("domestic", "farm_domestic", "ordinary"), "principal_occupation": None}),
    "foreign farm workers": ({}, {
        "visa": ("temporary_farm", "none"), "status": None,
        "work": ("farm", "farm_domestic", "ordinary")}),
    "share farmers": ({}, {"work": ("share_farmer", "ordinary")}),
    "fishing crews": ({}, {
        "work": ("fishing_crew", "ordinary"), "fishing_terms": None, "fishing_taxed": None,
        "employer": ("private_person", "business"), "relation": ("none", "child_of_employer"),
        "age": ("under_18", "18_to_20", "21_or_over")}),
    "newspapers": ({}, {
        "work": ("newspaper_delivery", "newspaper_vendor", "ordinary"), "age": None,
        "contract_3508": None}),
    "Communist organizations": ({}, {"communist_org": None, "job_months": 2014}),
    "foreign craft and work abroad": ({}, {
        "place": None, "status": None, "american_employer": None}),
    "Philippine workers in Guam": ({}, {"visa": ("guam_philippine", "none"), "status": None}),
    "exchange visas": ({}, {
        "visa": ("f_or_j", "m", "q", "none"), "status": None, "visa_purpose": None,
        "place": ("us", "foreign_vessel", "abroad"), "job_months": 1994}),
    "domestic pay": ({"employer": "private_person"}, {
        "work": ("domestic", "farm_domestic", "ordinary"), "pay_form": None,
        "one_employer": None, "annual_pay": None, "farm_second_test": None}),
    "casual pay": ({"employer": "private_person"}, {
        "work": ("casual", "ordinary"), "pay_form": None, "one_employer": None,
        "annual_pay": None}),
    "farm pay": ({}, {"work": ("farm", "ordinary"), "pay_form": None, "one_employer": None,
                      "annual_pay": None, "farm_second_test": None}),
    "homework pay": ({}, {"work": ("homework", "ordinary"), "pay_form": None,
                          "one_employer": None, "annual_pay": None}),
    "nonprofit pay": ({}, {
        "employer": ("nonprofit_501c3", "other_exempt", "church", "business"),
        "coverage_agreement": None, "one_employer": None, "annual_pay": None}),
    "election pay": ({"employer": "state_local"}, {
        "work": ("election_worker", "ordinary"), "coverage_agreement": None,
        "sl_member": None, "one_employer": None, "annual_pay": None}),
    "own business and contracts": ({}, {
        "role": None, "contract_3508": None, "se_exemption": None, "status": None,
        "work": ("ordinary", "real_estate_or_direct_sales", "religious_order"),
        "order_vow": None}),
    "mixed work": ({}, {"mixed_work": None, "employer": ("railroad", "federal", "business")}),
}
#: The same for what the two methods added since the first comparison. Here an unknown fact
#: with a short list means one of the listed values.
NEW_OWN = {
    "another country's system": ({}, {
        "foreign_system_only": None, "role": None, "coverage_agreement": None,
        "employer": ("business", "state_local", "federal", "church"), "status": None,
        "work": ("ordinary", "minister", "share_farmer"),
        "fed_role": ("civilian", "active_duty")}),
    "uniformed service": ({"employer": "federal"}, {
        "fed_role": ("active_duty", "inactive_duty_training", "civilian"),
        "uniformed_exception": None, "pay_form": None, "one_employer": None,
        "annual_pay": (1, 1999, 24000, 2000000), "student": ("no", "at_employer"),
        "work": ("ordinary", "farm")}),
    "Peace Corps": ({"employer": "federal"}, {
        "peace_corps": None, "fed_role": ("civilian", "legislative_staff", "active_duty"),
        "fed_1983_exclusion": None, "fed_continuing": None, "pay_form": None,
        "annual_pay": (1, 23999, 24000, 2000000), "place": ("us", "abroad"),
        "student": ("no", "at_employer")}),
    "sales contracts": ({}, {
        "work": ("real_estate_or_direct_sales", "newspaper_delivery", "newspaper_vendor",
                 "ordinary"),
        "contract_3508": None, "employer": ("business", "state_local", "federal", "railroad"),
        "coverage_agreement": None, "fed_role": ("civilian", "active_duty"),
        "se_exemption": None, "age": ("under_18", "turned_18", "21_or_over")}),
    "transfers": ({"employer": "international_org", "american_employer": "no"}, {
        "intl_transfer": None, "student": ("no", "at_employer"), "visa": ("none", "f_or_j"),
        "work": ("ordinary", "minister", "share_farmer", "fishing_crew", "farm"),
        "status": None, "visa_purpose": None, "pay_form": None, "annual_pay": (1, 2000000)}),
    "agreements": ({"employer": "state_local"}, {
        "coverage_agreement": None, "sl_service": None, "student": None,
        "work": ("ordinary", "minister", "farm", "share_farmer", "student_nurse",
                 "election_worker", "club_domestic", "fishing_crew"),
        "status": ("citizen", "nonresident_alien"),
        "visa": ("none", "f_or_j", "temporary_farm"), "visa_purpose": None}),
    "tips by month": ({}, {
        "pay_form": None, "one_employer": None,
        "annual_pay": (1, 1999, 2000, 23999, 24000, 24001, 2000000),
        "employer": ("business", "nonprofit_501c3", "private_person"),
        "coverage_agreement": None,
        "work": ("ordinary", "domestic", "casual", "farm", "homework")}),
    "contradictory pairs": ({}, {
        "role": None, "mixed_work": None, "american_employer": None,
        "employer": ("business", "railroad", "state_local", "foreign_government"),
        "work": ("ordinary", "homework", "tribal_council", "election_worker",
                 "student_nurse"),
        "student": ("no", "at_employer"), "visa": ("none", "q"),
        "status": ("citizen", "nonresident_alien"), "place": ("us", "abroad")}),
    "two kinds of work": ({"one_employer": "yes"}, {
        "work": tuple(M.PAIRS), "second_kind": None, "farm_for_profit": None,
        "employer": ("private_person", "business", "state_local", "tribe"),
        "pay_form": ("cash", "noncash"), "annual_pay": (4999, 9999, 14999, 15000, 2000000),
        "farm_second_test": None, "coverage_agreement": None}),
    "schools' supporting organizations": ({}, {
        "student": None, "employer": ("nonprofit_501c3", "other_exempt", "state_local"),
        "coverage_agreement": None, "work": ("ordinary", "club_domestic", "student_nurse"),
        "status": None, "one_employer": None, "annual_pay": (9999, 2000000)}),
    "sellers of papers": ({}, {
        "work": ("newspaper_delivery", "newspaper_vendor", "real_estate_or_direct_sales"),
        "seller_words": None, "contract_3508": None, "age": None, "role": None,
        "employer": ("business", "private_person"),
        "relation": ("none", "child_of_employer"), "se_exemption": None}),
    "public offices": ({"employer": "state_local"}, {
        "public_office": None, "sl_service": None, "sl_member": None,
        "coverage_agreement": None, "se_exemption": None, "role": None,
        "work": ("ordinary", "election_worker", "minister"), "job_months": 1991}),
    "election workers under an agreement": ({"employer": "state_local"}, {
        "work": ("election_worker", "ordinary"), "agreement_election_limit": None,
        "coverage_agreement": None, "sl_member": None, "one_employer": None,
        "other_pay": ("none", "other_work", "other_form"),
        "annual_pay": (4999, 5000, 9999, 10000, 20000, 99999, 100000, 2000000)}),
    "splits of mixed work": ({}, {
        "mixed_work": None, "pay_period_split": None,
        "employer": ("business", "private_person", "nonprofit_501c3", "state_local",
                     "railroad", "federal"),
        "work": ("ordinary", "minister", "student_nurse", "casual", "farm", "share_farmer",
                 "newspaper_vendor"),
        "se_exemption": None, "student": ("no", "at_employer"),
        "pay_form": ("cash", "cash_tips"), "annual_pay": (1999, 9999, 2000000)}),
    "other pay from the employer": ({}, {
        "other_pay": None, "one_employer": None, "pay_form": None,
        "employer": ("business", "nonprofit_501c3", "other_exempt", "private_person"),
        "work": ("ordinary", "farm", "homework", "domestic", "casual"),
        "annual_pay": (1999, 4999, 9999, 14999, 23999, 24000, 2000000)}),
    "farm pay that counts as cash": ({}, {
        "work": ("farm", "casual", "homework", "ordinary"), "second_kind": ("none", "farm"),
        "pay_form": ("cash", "noncash"), "cash_equivalent": None, "transfer_months": None,
        "farm_second_test": None, "one_employer": None,
        "other_pay": ("none", "other_form"), "annual_pay": (9999, 14999, 15000, 2000000)}),
    "agreements with other countries": ({}, {
        "us_system_agreement": None, "foreign_system_only": None, "place": None,
        "status": None, "role": None, "american_employer": None, "mixed_work": None,
        "work": ("ordinary", "minister")}),
    "nonprofit certificates": ({}, {
        "employer": ("nonprofit_501c3", "church"), "coverage_agreement": None,
        "certificate_days": None, "deemed_gap": None, "coverage_request": None,
        "one_employer": None, "annual_pay": (4999, 5000, 9999, 10000, 2000000),
        "student": ("no", "at_employer")}),
    "exempt employers": ({"employer": "other_exempt"}, {
        "exempt_law": None, "earned_when": None, "pay_form": None, "one_employer": None,
        "other_pay": ("none", "other_work", "cash_tips"),
        "annual_pay": (4999, 5000, 9999, 10000, 19999, 20000, 2000000),
        "role": None}),
    "trainees": ({}, {
        "employer": ("federal", "dc_guam_samoa", "state_local", "business"),
        "student_employee": None, "fed_1983_exclusion": None, "fed_continuing": None,
        "fed_exception": None, "fed_role": ("civilian", "active_duty"), "peace_corps": None}),
    "household": ({}, {
        "employer": ("private_person", "business"),
        "work": ("domestic", "farm_domestic", "casual", "ordinary"), "pay_form": None,
        "farm_second_test": None, "one_employer": None, "relation": ("none", "child_of_employer"),
        "age": ("under_18", "18_to_20", "21_or_over"),
        "annual_pay": (4999, 5000, 14999, 15000, 19999, 20000, 60000, 99999, 100000)}),
    "islands": ({}, {
        "place": None, "status": None, "american_employer": None, "role": None,
        "employer": ("business", "foreign_government", "foreign_instrumentality",
                     "international_org"),
        "foreign_instr_certified": None,
        "visa": ("none", "f_or_j", "guam_philippine"), "visa_purpose": None}),
    "crews": ({"employer": "private_person"}, {
        "work": ("fishing_crew", "ordinary"), "fishing_terms": None, "fishing_taxed": None,
        "transfer_months": None, "relation": ("none", "child_of_employer"),
        "age": ("under_18", "18_to_20", "21_or_over"), "job_months": 1986,
        "status": ("citizen", "nonresident_alien")}),
    "sects": ({}, {
        "employer": ("church", "business"), "work": ("ordinary", "minister"),
        "church_election": None, "church_unrelated": None, "se_exemption": None, "role": None,
        "annual_pay": (9999, 2000000)}),
    "unrecorded mix": ({}, {
        "mixed_work": None, "role": None, "student": ("no", "at_employer"),
        "employer": ("business", "railroad", "federal", "state_local"),
        "fed_1983_exclusion": None, "pay_form": ("cash", "cash_tips"),
        "annual_pay": (1999, 23999, 24000, 2000000), "one_employer": None}),
}
ALWAYS_RECORDED = ("role", "annual_pay")


def values_of(year, name, given=None):
    """The values to compare. job_months matters only in the block's own year."""
    if name == "annual_pay":
        return LISTS.pay_cells(year) if given is None else given
    if name == "job_months":
        return LISTS.FACTS[name] if given is None or given == year else ("after",)
    return LISTS.FACTS[name] if given is None else given


def answer_of(found):
    """One status, or unresolved if the fillings disagree. None if none is left."""
    if not found:
        return None
    return next(iter(found)) if len(found) == 1 else OPEN


def grid(year, fixed, axes, listed, tally, seen=None):
    """Every setting of the axes, unknowns included, on both sides.

    An axis holds all the values that an unknown can take. `listed` gives, for some axes,
    the shorter list of recorded values to compare. A difference is put in one class:

    from complete facts  the classifier's answer is the one that its own answers to the
                         fillings give, so only the complete facts differ
    classifier unsound   it settles a status that its own fillings don't all give
    record says less     the classifier's facts can't hold what the second method knows;
                         with that taken away, the second method agrees
    classifier open      all its own fillings give one status, and it still says open
    """
    names = [n for n, _ in axes]
    n_values = [len(v) for _, v in axes]
    base = dict(M.BASE, **fixed)
    theirs, mine, parts = {}, {}, {}
    for spot in itertools.product(*(range(n) for n in n_values)):
        facts = dict(base)
        for i, s in enumerate(spot):
            facts[names[i]] = axes[i][1][s]
        status, sure, why = second(year, facts)
        parts[spot] = made(year, facts)
        if status == BAD:
            theirs[spot] = mine[spot] = (frozenset(), None, why)
            continue
        theirs[spot] = (frozenset((status,)), sure or None, why)
        ours = classify(year, parts[spot])
        left = ours[2] and ours[2][0].startswith("facts_contradict")
        if left:
            tally.add("contradictory to the classifier alone")
        mine[spot] = (frozenset() if left else frozenset((ours[0],)), ours[1] or None, "")
    extra = [range(n + (name not in ALWAYS_RECORDED)) for n, name in zip(n_values, names)]
    order = sorted(itertools.product(*extra),
                   key=lambda s: sum(a == b for a, b in zip(s, n_values)))
    for spot in order:
        if spot in theirs:
            continue
        i = next(i for i, s in enumerate(spot) if s == n_values[i])
        filled = [spot[:i] + (s,) + spot[i + 1:] for s in range(n_values[i])]
        read = filled
        if names[i] == "mixed_work":  # both sides read an unrecorded mix as one kind
            read = [filled[axes[i][1].index("no")]]
        for table in (theirs, mine):
            left = [table[s] for s in read if table[s][0]]
            found = frozenset().union(*(x[0] for x in left))
            sures = [x[1] for x in left]
            sure = min(sures) if found == {OPEN} and None not in sures else None
            whys = {x[2] for x in left}
            table[spot] = (found, sure, whys.pop() if len(whys) == 1 else "fillings")
        parts[spot] = join(parts[s] for s in read)
        if names[i] == "mixed_work":
            parts[spot] = unstated(parts[spot])
    keys = {}

    def key(spot):
        if spot not in keys:
            keys[spot] = key_of(year, parts[spot])
        return keys[spot]

    wanted = [set(listed[n]) if n in listed else None for n in names]
    for spot in order:
        if any(s < n_values[i] and wanted[i] is not None and axes[i][1][s] not in wanted[i]
               for i, s in enumerate(spot)):
            continue
        found, sure, why = theirs[spot]
        if not found:
            tally.add("contradictory")
            continue
        if seen is not None:
            mark = (key(spot), found, sure)
            if mark in seen:
                tally.add("same facts and answer as an earlier setting")
                continue
            seen.add(mark)
        their = (answer_of(found), sure or 0, why)
        ours = classify(year, parts[spot])
        tally.add("compared")
        if has_unknown(spot, n_values):
            tally.add("compared with an unknown")
        if "mixed_work" in names and spot[names.index("mixed_work")] == n_values[
                names.index("mixed_work")]:
            check_mix(ours, tally)
        if same(their, ours):
            tally.add("both " + ours[0])
            continue
        tally.add("differ")
        facts = dict(base)
        for i, s in enumerate(spot):
            facts[names[i]] = U if s == n_values[i] else axes[i][1][s]
        if not has_unknown(spot, n_values):
            tally.differ("complete: " + explain(year, facts), year, facts, their, ours)
            continue
        own = mine[spot]
        if (answer_of(own[0]), own[1] or 0) == (ours[0], ours[1]):
            label = "from complete facts"
        elif ours[0] != OPEN:
            label = "CLASSIFIER UNSOUND"
        else:
            wide = spot
            for _ in names:  # take away what the record doesn't carry
                for i, s in enumerate(wide):
                    up = wide[:i] + (n_values[i],) + wide[i + 1:]
                    if s != n_values[i] and names[i] not in ALWAYS_RECORDED and (
                            key(up) == key(spot)):
                        wide = up
            fair = theirs[wide]
            if wide != spot and answer_of(fair[0]) == ours[0]:
                label = "record says less"
            elif answer_of(own[0]) == ours[0]:
                label = "sure amount only"
            else:
                # Name one unknown that is enough by itself, with the others at base.
                open_at = [i for i, s in enumerate(spot) if s == n_values[i]]
                enough = []
                for i in open_at:
                    alone = tuple(
                        s if at == i or at not in open_at
                        else axes[at][1].index(base[names[at]])
                        if base[names[at]] in axes[at][1] else 0
                        for at, s in enumerate(spot))
                    if classify(year, parts[alone])[0] == OPEN and answer_of(
                            mine[alone][0]) not in (None, OPEN):
                        enough.append(names[i])
                label = "classifier open with unknown " + (
                    enough[0] if enough else "facts, two or more together")
        tally.differ(label, year, facts, their, ours)


def check_mix(ours, tally):
    """An unrecorded mix: a settled result must carry the classifier's reason for it."""
    if ours[0] != OPEN or ours[1]:
        marked = any(w.startswith("mix_of_work_not_recorded") for w in ours[2])
        tally.add("unrecorded mix, settled, " + ("marked" if marked else "NOT MARKED"))


def has_unknown(spot, n_values):
    return any(s == n for s, n in zip(spot, n_values))


def own_axes(year, name, gates):
    """The block's axes. With gates, employer, work and visa can be unknown too."""
    fixed, own = {**OWN, **NEW_OWN}[name]
    axes, listed = [], {}
    for fact, given in own.items():
        values = values_of(year, fact, given)
        if given is not None and fact in ("employer", "work", "visa", "place", "relation",
                                          "age") and gates:
            listed[fact] = values
            values = LISTS.FACTS[fact]
        axes.append((fact, values))
    return fixed, axes, listed


def part_years(year, tally, blocks=OWN, gates=True):
    """Each exclusion's own facts in full, every unknown included, the others at base."""
    for name in blocks:
        t = Tally()
        fixed, axes, listed = own_axes(year, name, gates)
        grid(year, fixed, axes, listed, t)
        if name in NEW_OWN:
            for count, n in t.counts.items():
                tally.add("%s: %s" % (name, count), n)
        for count, n in t.counts.items():
            tally.add(count, n)
        tally.kinds = merge([tally.data(), {"counts": {}, "kinds": t.kinds}]).kinds


def part_singles(year, tally, blocks=None, others=None):
    """The same facts with each other fact at each of its values and unknown.

    The facts with a short list in OWN are recorded here; part_years has them unknown.
    """
    seen = set()
    for name in blocks or OWN:
        fixed, axes, _ = own_axes(year, name, False)
        own = {n for n, _ in axes}
        for other in others or LISTS.ALL_NAMES:
            if other not in own:
                grid(year, fixed, axes + [(other, values_of(year, other))], {}, tally, seen)
                tally.add("grids")


#: The exclusions with at most 60 own settings, in two halves of about the same length.
PAIR_BLOCKS = (
    ("newspapers", "students", "foreign farm workers", "D.C. and territories", "railroad",
     "share farmers", "Communist organizations", "mixed work"),
    ("foreign craft and work abroad", "tribal council", "nonprofit before 1984",
     "college clubs", "student nurses", "Philippine workers in Guam"),
)


def part_pairs(year, tally, names):
    """The own facts of PAIR_BLOCKS with every two others at every pair of values."""
    seen = set()
    for name in names:
        fixed, axes, _ = own_axes(year, name, False)
        others = [n for n in LISTS.ALL_NAMES if n not in {a for a, _ in axes}]
        for two in itertools.combinations(others, 2):
            grid(year, fixed, axes + [(n, values_of(year, n)) for n in two], {}, tally,
                 seen)
            tally.add("grids")


def part_random(year, tally, draws=4000, most=400, blocks=None, seed=1000):
    """Random facts: one exclusion's own facts and up to four others, unknowns included.

    A draw whose unknowns can be filled in more than `most` ways is left out and counted.
    """
    pick = random.Random(seed + year)
    blocks = list(blocks or OWN)
    for _ in range(draws):
        fixed, axes, _ = own_axes(year, pick.choice(blocks), False)
        others = [n for n in LISTS.ALL_NAMES if n not in {a for a, _ in axes}]
        axes += [(n, values_of(year, n)) for n in pick.sample(others, pick.randint(1, 4))]
        small, ways = [], 1
        for name, values in axes:
            if name not in ALWAYS_RECORDED and len(values) > 1 and pick.random() < 0.3:
                ways *= len(values)
                small.append((name, values, True))
            else:
                small.append((name, (pick.choice(values),), False))
        if ways > most:
            tally.add("too many fillings")
            continue
        one_setting(year, dict(M.BASE, **fixed), small, tally)


def any_setting(year, pick):
    """A random complete setting that the second method doesn't call contradictory."""
    while True:
        name = pick.choice(list(OWN) + 2 * list(NEW_OWN))
        fixed, axes, _ = own_axes(year, name, False)
        own = [n for n, _ in axes]
        others = [n for n in M.ALL_NAMES if n not in own]
        axes += [(n, values_of(year, n)) for n in pick.sample(others, pick.randint(0, 3))]
        facts = dict(M.BASE, **fixed)
        facts.update((n, pick.choice(v)) for n, v in axes)
        if second(year, facts)[0] != BAD:
            return facts, own


def part_unknowns(year, tally, draws=3000, most=1500):
    """One to three unknown facts: does the classifier's status hold for every filling?

    An unknown fact can take every value that the second method's list has. Fillings that
    the second method calls contradictory are left out. The mix of work is read as one kind
    by both. A status fails if the second method gives any filling another status, or none.
    """
    pick = random.Random(7000 + year)
    for _ in range(draws):
        facts, own = any_setting(year, pick)
        unknown = set()
        for _ in range(pick.randint(1, 3)):
            pool = own if pick.random() < 0.6 else M.ALL_NAMES
            unknown.add(pick.choice([n for n in pool if n not in ALWAYS_RECORDED]))
        names, ways = sorted(unknown), 1
        for name in names:
            ways *= len(M.FACTS[name])
        if ways > most:
            tally.add("too many fillings")
            continue
        parts, answers = [], []
        for combo in itertools.product(*(M.FACTS[n] for n in names)):
            filled = dict(facts, **dict(zip(names, combo)))
            if filled["mixed_work"] == "yes" and "mixed_work" in unknown:
                continue
            parts.append(made(year, filled))
            if "mixed_work" in unknown:
                parts[-1] = unstated(parts[-1])
            answers.append((filled, parts[-1], second(year, filled)))
        ours = classify(year, join(parts))
        size = "%d unknown: " % len(names)
        tally.add("records")
        tally.add(size + "records")
        tally.add("fillings", len(answers))
        left = [a for a in answers if a[2][0] != BAD]
        tally.add("fillings that the second method calls contradictory",
                  len(answers) - len(left))
        if "mixed_work" in unknown:
            check_mix(ours, tally)
        agreed = {a[2][0] for a in left}
        if ours[0] == OPEN:
            tally.add(size + "classifier open")
            if len(agreed) == 1 and agreed != {OPEN}:
                tally.add("classifier open, second method's fillings agree")
            continue
        tally.add(size + "classifier settles")
        tally.add("classifier settles")
        tally.add("fillings checked against a status", len(left))
        own_bad = [a for a in left if classify(year, a[1])[0] != ours[0] and not (
            classify(year, a[1])[2] and classify(year, a[1])[2][0].startswith("facts_contra"))]
        if own_bad:
            shown = dict(own_bad[0][0], **dict.fromkeys(names, U))
            tally.differ("UNSOUND: its own answer to a filling differs", year, shown,
                         own_bad[0][2], ours)
        failed = [a for a in left if a[2][0] != ours[0]]
        if not failed:
            tally.add("status holds for every filling")
            continue
        tally.add("status fails for a filling")
        tally.add("fillings with another answer", len(failed))
        filled, part, theirs = failed[0]
        shown = dict(filled, **dict.fromkeys(names, U))
        both = classify(year, part)
        if both[0] == ours[0]:
            label = "as with complete facts: " + explain(year, filled)
        else:
            label = "the classifier's own answer to the filling is " + both[0]
        tally.differ(label, year, shown, theirs, ours)


def part_clashes(year, tally, keep=0.02):
    """A sample of the settings that the second method calls contradictory."""
    pick = random.Random(9000 + year)
    for status, filled, j, _ in M.fillings(year, {}):
        if status != BAD:
            continue
        tally.add("contradictory groups")
        if pick.random() > keep:
            continue
        facts = dict(M.BASE, **filled)
        theirs = second(year, facts)
        ours = classify(year, made(year, facts))
        tally.add("compared")
        if ours[0] == OPEN:
            alike = ours[2] and ours[2][0].startswith("facts_contradict")
            tally.add("contradictory to both" if alike else "classifier open for another reason")
            if not alike:
                tally.differ("open for another reason: " + theirs[2], year, facts, theirs, ours)
        else:
            tally.add("classifier settles")
            tally.differ("classifier settles: " + theirs[2], year, facts, theirs, ours)


def part_rights(year, tally, draws=1500):
    """Fishing-rights pay, which the second method has no fact for.

    The classifier is compared with the clauses themselves. 409(a)(18) takes income that 26
    U.S.C. 7873 exempts out of wages, and 411(a)(14) takes it out of net earnings. So it's
    not covered at all, unless the facts contradict each other or the work is mixed.
    """
    pick = random.Random(11000 + year)
    for _ in range(draws):
        facts, _ = any_setting(year, pick)
        part = made(year, facts)
        for value in ("exempt", "exempt_but_for_de_minimis"):
            theirs = (OPEN if facts["mixed_work"] == "yes" else NOT, 0, "409(a)(18), 411(a)(14)")
            ours = classify(year, (*part[:4], dict(part[4], fishing_rights_income=value)))
            tally.add("compared")
            if ours[2] and ours[2][0].startswith("facts_contradict"):
                tally.add("contradictory to the classifier")
            elif same(theirs, ours):
                tally.add("both " + theirs[0])
            else:
                tally.add("differ")
                tally.differ("fishing rights " + value + ": " + (ours[2] or ("",))[0], year,
                             facts, theirs, ours)
        # An unrecorded exemption can't leave wages settled.
        ours = classify(year, (*part[:4], dict(part[4], fishing_rights_income=UNKNOWN)))
        tally.add("unrecorded: " + ours[0])
        if ours[0] in (WAGES, SELF):
            tally.differ("fishing rights unrecorded, but covered", year, facts,
                         (OPEN, 0, "409(a)(18)"), ours)


def one_setting(year, base, axes, tally):
    """Compare one setting. The axes marked True are unknown."""
    names = [n for n, _, _ in axes]
    found, mine, sures, own_sures, parts = set(), set(), [], [], []
    # Both sides read an unrecorded mix as one kind of work.
    no_mix = any(n == "mixed_work" and unknown for n, _, unknown in axes)
    for combo in itertools.product(*(v for _, v, _ in axes)):
        facts = dict(base, **dict(zip(names, combo)))
        if no_mix and facts["mixed_work"] == "yes":
            continue
        status, sure, why = second(year, facts)
        parts.append(unstated(made(year, facts)) if no_mix else made(year, facts))
        if status == BAD:
            continue
        found.add(status)
        sures.append(sure or None)
        ours = classify(year, parts[-1])
        if not (ours[2] and ours[2][0].startswith("facts_contradict")):
            mine.add(ours[0])
            own_sures.append(ours[1] or None)
    if not found:
        tally.add("contradictory")
        return
    sure = min(sures) if found == {OPEN} and None not in sures else 0
    own = min(own_sures) if mine == {OPEN} and None not in own_sures else 0
    their = (answer_of(found), sure, "fillings")
    ours = classify(year, join(parts))
    tally.add("compared")
    if no_mix:
        check_mix(ours, tally)
    if same(their, ours):
        tally.add("both " + ours[0])
        return
    tally.add("differ")
    facts = dict(base)
    for name, values, unknown in axes:
        facts[name] = U if unknown else values[0]
    if len(parts) == 1:
        label = "complete: " + explain(year, facts)
    elif (answer_of(mine), own) == (ours[0], ours[1]):
        label = "from complete facts"
    elif ours[0] != OPEN:
        label = "CLASSIFIER UNSOUND"
    else:
        label = "classifier open"
    tally.differ(label, year, facts, their, ours)


#: Other classifier values that one of the second method's values can mean: the facts it
#: replaces, then the replacement. Each is tried wherever the first facts are recorded.
VARIANTS = (
    ({"nonprofit_coverage_waiver": "actual_certificate",
      "nonprofit_coverage_request": "none"},
     {"nonprofit_coverage_waiver": "deemed_certificate"}),
    ({"nonprofit_employee_concurrence": "not_reached", "nonprofit_coverage_request": "none"},
     {"nonprofit_coverage_waiver": "none", "nonprofit_employee_concurrence": "reached"}),
    ({"nonresident_alien_status": "not_nonresident_alien", "citizenship": "not_us_citizen",
      "place_of_work": "northern_mariana_islands"},
     {"nonresident_alien_status": "nonresident_alien",
      "country_of_residence": "northern_mariana_islands"}),
    ({"visa_status": "f1"}, {"visa_status": "j1"}),
    ({"temporary_farm_admission": "temporary_admission"},
     {"temporary_farm_admission": "title_v_contract"}),
    ({"government_level": "state_or_local"}, {"government_level": "state"}),
    ({"government_level": "state_or_local"}, {"government_level": "local"}),
    ({"government_level": "district_of_columbia"}, {"government_level": "guam"}),
    ({"government_level": "district_of_columbia"}, {"government_level": "american_samoa"}),
    ({"federal_service_kind": "penal_inmate"}, {"federal_service_kind": "hospital_student"}),
    ({"federal_service_kind": "penal_inmate"},
     {"federal_service_kind": "temporary_emergency"}),
    ({"state_local_service_kind": "patient_or_inmate"},
     {"state_local_service_kind": "unemployment_relief"}),
    ({"state_local_service_kind": "patient_or_inmate"},
     {"state_local_service_kind": "temporary_emergency"}),
    ({"employer_exempt_status": "other_501a"},
     {"employer_exempt_status": "section_521_cooperative"}),
    ({"employer_exempt_status": "other_501a"},
     {"employer_exempt_status": "section_401a_trust"}),
    ({"social_security_agreement_coverage": "none"},
     {"social_security_agreement_coverage": "united_states_coverage"}),
    ({"federal_service_kind": "other_uniformed"},
     {"federal_service_kind": "uniformed_active_duty"}),
    ({"federal_service_kind": "peace_corps_volunteer"},
     {"federal_service_kind": "other_civilian"}),
    ({"incorporation": UNKNOWN}, {"incorporation": "corporation"}),
    ({"incorporation": UNKNOWN}, {"incorporation": "not_corporation"}),
    ({"craft_service": "foreign_craft_outside"}, {"place_of_work": "united_states"}),
    ({"age": 16}, {"age": 17}),
    ({"age": 16}, {"age": 18}),
    ({"age": 19}, {"age": 20}),
    ({"age": 40}, {"age": 21}),
    ({"communist_organization_registration": "in_every_service_quarter"},
     {"communist_organization_registration": "in_service_year_only"}),
    ({"religious_order_service": "vowed_active"},
     {"religious_order_service": "vowed_not_active"}),
    ({"federal_pre1984_link": "continuous_since_1983"},
     {"federal_pre1984_link": "annuitant"}),
    ({"federal_service_kind": "other_civilian", "federal_pre1984_link": "none"},
     {"federal_pre1984_link": "first_hired_after_1983"}),
    ({"federal_retirement_coverage": "established_by_law"},
     {"federal_retirement_coverage": "other_system"}),
    ({"agricultural_service": "other_agricultural_labor"},
     {"agricultural_service": "seasonal_hand_harvest"}),
    ({"student_nurse_service": "training_incidental"},
     {"student_nurse_service": "beyond_training"}),
    ({"public_office_fee_basis": True}, {"public_office_functions": True}),
    ({"employee_status": "employee"}, {"trade_or_business": "neither"}),
    ({"real_estate_agent_contract": True},
     {"real_estate_agent_contract": False, "direct_seller_contract": True}),
    ({"mixed_work_in_job": "split_not_recorded"},
     {"mixed_work_in_job": "no_pay_period_of_31_days"}),
)


def part_variants(year, tally):
    """Complete own facts, with each other meaning of a value in place of the first."""
    for name in (*OWN, *NEW_OWN):
        fixed, axes, _ = own_axes(year, name, False)
        names = [n for n, _ in axes]
        for combo in itertools.product(*(v for _, v in axes)):
            facts = dict(M.BASE, **fixed)
            facts.update(zip(names, combo))
            theirs = second(year, facts)
            if theirs[0] == BAD:
                continue
            part = made(year, facts)
            first = classify(year, part)
            for i, (old, new) in enumerate(VARIANTS):
                has = {k: part[4].get(k, PLAIN[k]) for k in old}
                if any(has[k] is not v and has[k] != v for k, v in old.items()):
                    continue
                changes = dict(part[4], **new)
                changes = {k: v for k, v in changes.items() if v is not PLAIN[k]}
                ours = classify(year, (*part[:4], changes))
                tally.add("variants tried")
                if ours[:2] == first[:2]:
                    continue
                tally.add("variant changes the answer")
                label = "variant %s -> %s | first %s" % (
                    ",".join(str(v) for v in old.values()),
                    ",".join(str(v) for v in new.values()), first[0])
                tally.differ(label, year, facts, theirs, ours)


# ------------------------------------------------------------------ the control

def broken_cell(year, facts, ours):
    """One wrong cell: a child of 18 to 20 doing domestic work, from 1988, is covered."""
    if year >= 1988 and _reads(facts, relation="child_of_employer", age="18_to_20",
                               work="domestic", employer="private_person",
                               pay_form="cash", annual_pay=2000000) and ours[0] == NOT:
        return (WAGES, 0, ("broken",))
    return ours


def broken_rule(year, facts, ours):
    """A lost rule: students at their own school are covered."""
    if ours[2] and ours[2][0] == "exclusion_established students" and ours[0] == NOT:
        return (WAGES, 0, ("broken",))
    return ours


def broken_system(year, facts, ours):
    """A lost rule: pay that only another country's system covers counts as wages."""
    if facts["foreign_system_only"] == "yes" and ours[0] == NOT:
        return (WAGES, 0, ("broken",))
    return ours


def broken_leave(year, facts, ours):
    """One wrong cell: unpaid leave from active duty is active duty."""
    if _reads(facts, employer="federal", fed_role="active_duty", role="employee",
              uniformed_exception="unpaid_leave", mixed_work="no", place="us",
              foreign_system_only="no", pay_form="cash", student="no") and ours[0] == OPEN:
        return (WAGES, 0, ("broken",))
    return ours


def part_control_new(year, tally):
    """The control for the new facts, on every complete setting of a federal job."""
    part_control(year, tally, copies=(
        ("true copy", lambda y, f, o: o), ("another country's system", broken_system),
        ("unpaid leave", broken_leave)),
        given={"annual_pay": [1, 2000000], "employer": "federal"})


def part_control(year, tally, keep=1.0, given=None, copies=(
        ("true copy", lambda y, f, o: o), ("one wrong cell", broken_cell),
        ("one lost rule", broken_rule))):
    """The complete part with a broken copy of each result, and with the true result."""
    for name, broken in copies:
        t = Tally()
        changed = [0, 0]

        def answer(y, f, ours, broken=broken, changed=changed):
            new = broken(y, f, ours)
            if new is not ours:
                changed[0] += 1
                changed[1] += same(second(y, f), ours)
            return new

        part_complete(year, t, keep, answer, given)
        tally.add(name + ": differences", t.counts.get("differ", 0))
        tally.add(name + ": results broken", changed[0])
        tally.add(name + ": broken results that agreed before", changed[1])


# ------------------------------------------------------------------ running

def listed_by_first(part):
    """The part over the first comparison's fact lists: the settings that it compared."""
    def run(year, tally):
        global LISTS
        LISTS = V
        try:
            part(year, tally)
        finally:
            LISTS = M
    return run


def all_pay(year):
    """The second method's amounts, one below twelve monthly limits, and high pay."""
    return sorted(set(M.pay_cells(year)) | {23999, 2000000})


def by_block(blocks, run, size=1):
    """Slices of a part that goes through blocks of facts, `size` blocks to a slice."""
    names = list(blocks)
    return {"%02d" % (i // size): (lambda y, t, some=names[i:i + size]: run(y, t, some))
            for i in range(0, len(names), size)}


def by_employer(run):
    return {e: (lambda y, t, e=e: run(y, t, e)) for e in M.FACTS["employer"]}


def first(slices):
    """The slices over the first comparison's fact lists: the settings that it compared."""
    return {name: listed_by_first(run) for name, run in slices.items()}


def pairs_of(year, tally, names):
    part_pairs(year, tally, names)


NEW_NAMES = tuple(n for n in M.FACTS if n not in V.FACTS)
ALL_BLOCKS = list(OWN) + 2 * list(NEW_OWN)

#: Each part's slices. A slice of one year is one saved file, so a stopped run goes on.
PARTS = {
    # The settings of the first comparison
    "complete": first(by_employer(lambda y, t, e: part_complete(y, t, given={"employer": e}))),
    "years": first(by_block(OWN, part_years, 8)),
    "singles": first(by_block(OWN, part_singles)),
    "pairs": first(by_block(PAIR_BLOCKS[0] + PAIR_BLOCKS[1], pairs_of)),
    "random": first({"all": part_random}),
    # Settings that reach what is new
    "drawn": by_employer(part_drawn),
    "newyears": by_block(NEW_OWN, lambda y, t, b: part_years(
        y, t, {n: NEW_OWN[n] for n in b}, False)),
    "newsingles": by_block(OWN, lambda y, t, b: part_singles(y, t, b, NEW_NAMES), 8),
    "newrandom": {"all": lambda y, t: part_random(y, t, blocks=ALL_BLOCKS, seed=5000)},
    "unknowns": {"all": part_unknowns}, "clashes": {"all": part_clashes},
    "rights": {"all": part_rights}, "variants": {"all": part_variants},
    "control": {"all": listed_by_first(lambda y, t: part_control(
        y, t, given={"employer": "nonprofit_501c3"}))},
    "controlnew": {"all": lambda y, t: part_control_new(y, t)}}

SOURCES = {}


def sources():
    """The SHA-256 of every file that a result depends on."""
    folder = os.path.join(CLONE, "src", "populace_dynamics", "income_resources")
    names = [os.path.join(HERE, n) for n in (
        "compare.py", "compare_dates.py", "second_method.py", "second_method-v1.py")]
    names += [os.path.join(folder, "coverage_%s.py" % n) for n in (
        "classifier", "conditions", "contradictions", "exclusions", "facts", "inclusions",
        "limits", "priors", "rules")]
    names.append(os.path.join(CLONE, "data", "external", "income_resources_ce1",
                              "coverage_rules.json"))
    return {os.path.basename(n): hashlib.sha256(open(n, "rb").read()).hexdigest()
            for n in names}


def file_of(part, year, piece):
    return os.path.join(OUT, "%s-%d-%s.json" % (part, year, piece))


def is_saved(task):
    path = file_of(*task)
    return os.path.exists(path) and json.load(open(path)).get("sources") == SOURCES


def run_one(task):
    """Run one slice of a part for one year and save it."""
    part, year, piece = task
    if time.time() > DEADLINE[0]:
        return None
    path = file_of(*task)
    start = time.time()
    if K.exclusion_finding.__module__ != __name__:
        run_one.saved = keep_findings()
    else:
        run_one.saved = keep_findings_again(run_one.saved)
    _SEEN.clear()
    tally = Tally()
    PARTS[part][piece](year, tally)
    checked = check_kept(*run_one.saved)
    data = dict(tally.data(), part=part, year=year, slice=piece, sources=SOURCES,
                ran=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), components=len(_SEEN),
                rechecked=checked, seconds=round(time.time() - start, 1))
    with open(path + ".new", "w") as f:
        json.dump(data, f)
    os.replace(path + ".new", path)
    return "%s done in %.0f s, %d components" % (task, data["seconds"], len(_SEEN))


def keep_findings_again(saved):
    """Forget the kept findings, so that memory stays small, and start to keep anew."""
    use(saved[0])
    return keep_findings()


def saved_of(part):
    files = sorted(n for n in os.listdir(OUT) if n.startswith(part + "-")
                   and n.endswith(".json"))
    data = [json.load(open(os.path.join(OUT, n))) for n in files]
    if any(d["sources"] != sources() for d in data):
        raise SystemExit("%s: a saved result has other sources; run it again" % part)
    return data


def report():
    """Print the merged counts and kinds of each part."""
    for part in PARTS:
        data = saved_of(part)
        if not data:
            continue
        total = merge(data)
        print("=====", part, len(data), "slices, years:",
              ", ".join(map(str, sorted({d["year"] for d in data}))))
        print("components", sum(d["components"] for d in data), "rechecked",
              sum(d["rechecked"] for d in data))
        for name, n in sorted(total.counts.items()):
            print("   ", name, n)
        for kind, d in sorted(total.kinds.items()):
            print("%9d  %s" % (d["n"], kind))
            print("          ", d["year"], d["facts"], d["second"][1:], d["classifier"][1:])


DEADLINE = [float("inf")]


def main():
    import multiprocessing

    if sys.argv[1:] == ["report"]:
        return report()
    os.makedirs(OUT, exist_ok=True)
    SOURCES.update(sources())
    tasks, part = [], None
    for word in sys.argv[1:]:
        if word.startswith("--seconds="):
            DEADLINE[0] = time.time() + float(word.split("=")[1])
        elif word in PARTS:
            part = word
        else:
            years = {"all": range(M.FIRST_YEAR, M.LAST_YEAR + 1), "regimes": REGIMES,
                     "first": FIRST_YEARS, "ten": SINGLES_YEARS}.get(word)
            for year in years or (int(word),):
                tasks += [(part, year, piece) for piece in PARTS[part]]
    tasks = [task for task in tasks if not is_saved(task)]
    left = len(tasks)
    # Spawned workers would build the classifier anew; a fork keeps this one.
    with multiprocessing.get_context("fork").Pool(2) as pool:
        for line in pool.imap_unordered(run_one, tasks):
            if line:
                left -= 1
                print(line, flush=True)
    print(left, "slices left", flush=True)
    sys.exit(3 if left else 0)


if __name__ == "__main__":
    main()
