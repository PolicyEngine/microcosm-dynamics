"""Pairs of recorded values that can't both be true.

``FACTS`` in ``coverage_facts`` says what each value means. Some meanings
exclude each other: work done as an inmate of a federal prison isn't work
for a private employer, and duties that a religious order requires aren't
work with no ministry in it. Every fact holds for all the work, so work
that is all of one kind isn't all of another: a minister's ministry isn't a
newspaper route. ``CONTRADICTIONS`` lists those pairs. A record
that holds one settles nothing, because nobody knows which value is wrong.

A pair is here only if the two meanings, or a definition that a meaning
names, leave no worker who fits both. A pair that is merely odd isn't here.
Some that were looked at and left out:

* ``industry`` and ``occupation`` against anything. They're broad codes that
  a survey can assign by the employer's main business.
* ``railroad_covered_service`` against an employer or an employee's status.
  26 U.S.C. 3231 has its own definitions, and no capture holds them.
* ``common_law_employee`` against ``not_employee``. From 1983, 26 U.S.C.
  3508 treats some common-law employees as not employees. Only the rows for
  home workers read the first fact.
* A corporation against a family relationship. The family rows have a case
  for a corporate employer, and it decides.
* A government employer against ``not_employee``. An official whom a State
  pays by fees can be recorded as both.
* An order's duties, or work on a vessel, against a kind of work. An order
  can require farm work or nursing, and a chaplain can serve at sea.
* ``federal`` against a Section 218 agreement. 418(b)(5) counts some federal
  workers, former National Guard technicians among them, as a State's.
* A U.S. citizen against a temporary farm admission, and a public employer
  against work in a private home. ``EXCLUSION_TABLE`` calls them unlikely.

Some pairs come from elsewhere. A ``ruled_out`` entry of ``EXCLUSION_TABLE``
names the values that it denies, and an inclusion the work that its clause
keeps out; both are read from there. Two contradictions aren't pairs.
``coverage_inclusions`` says which excluded work an agreement can't cover,
and the classifier compares the component's type with the employee's status.

Unknown facts
-------------

``consistent`` also draws what the pairs say about a fact that nobody
recorded. If they leave it one value, it has that value. If they leave it
none, the record contradicts itself. It draws nothing else from a pair.

Invariants (property tests in ``tests/income_resources``):

* Both values of every pair are values of listed facts.
* A record that holds both values of a pair whose time applies is reported,
  whatever else it holds.
* A value that ``consistent`` fills in is the only one that no pair excludes,
  and it never replaces a recorded one.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from functools import cache
from itertools import combinations

from populace_dynamics.income_resources.coverage_conditions import (
    Condition,
    Every,
    FactIs,
    InYears,
    Not,
    ServedBefore,
    Younger,
    evaluate,
)
from populace_dynamics.income_resources.coverage_exclusions import (
    EXCLUSION_TABLE,
)
from populace_dynamics.income_resources.coverage_facts import (
    FACTS,
    UNKNOWN,
    EarningsComponent,
    FactKind,
    FactValue,
    Reason,
    ReasonCode,
    Truth,
)
from populace_dynamics.income_resources.coverage_inclusions import (
    FIRST_TRIBAL_AGREEMENT,
    INCLUSIONS,
)


@dataclass(frozen=True, kw_only=True)
class Contradiction:
    """Two values, or sets of values, that no worker can have together.

    ``second`` is None if ``first`` can't be true at all while ``during``
    holds. ``during`` limits the pair to some years or to some other facts;
    while it's unknown, the pair says nothing.
    """

    first: FactIs
    second: FactIs | None
    reason: str
    clause: str | None = None
    during: Condition | None = None

    @property
    def names(self) -> tuple[str, ...]:
        """The facts of the pair."""
        if self.second is None:
            return (self.first.name,)
        return (self.first.name, self.second.name)


def _is(name: str, *values: FactValue) -> FactIs:
    return FactIs(name, values)


def _but(name: str, *values: FactValue) -> FactIs:
    """Every value of a fact except these."""
    return FactIs(
        name, tuple(v for v in FACTS[name].domain() if v not in values)
    )


def _pair(
    first: FactIs,
    second: FactIs | None,
    reason: str,
    clause: str | None = None,
    during: Condition | None = None,
) -> Contradiction:
    return Contradiction(
        first=first,
        second=second,
        reason=reason,
        clause=clause,
        during=during,
    )


_US_LEVELS = (
    "federal",
    "state",
    "local",
    "state_or_local",
    "district_of_columbia",
    "guam",
    "american_samoa",
)
_NOT_STATE_SIDE = _is(
    "government_level",
    "private",
    "federal",
    "tribal",
    "foreign_government",
    "international_organization",
)
_NOT_EMPLOYEE = _is("employee_status", "not_employee")
_AGREEMENT = _is("section_218_coverage", "covered")
_FOREIGN_LAWS = _is("social_security_agreement_coverage", "foreign_laws_only")
_VOLUNTEER_OR_MEMBER = _is(
    "federal_service_kind",
    "uniformed_active_duty",
    "uniformed_inactive_training",
    "other_uniformed",
    "peace_corps_volunteer",
)
_ORDER_DUTIES = _is(
    "religious_order_service", "vowed_active", "vowed_not_active", "unvowed"
)
_TRIBAL_AGREEMENT = _is(
    "tribal_coverage_agreement", "in_effect", "names_prior_period"
)
_NOT_ENROLLED = _is("enrollment", "not_enrolled")
_NEWSPAPER_WORK = _is(
    "newspaper_service_arrangement", "delivery", "fixed_price_vendor"
)

#: Values that each say what all the work is. The name is only a label.
_KINDS_OF_WORK = {
    "ministry": _is(
        "ministerial_service",
        "minister",
        "government_chaplain",
        "christian_science_practitioner",
    ),
    "council": _is("tribal_council_service", "member", "head"),
    "election": _is("election_work", True),
    "newspapers": _NEWSPAPER_WORK,
    "fishing": _but("fishing_catch_share_arrangement", "none"),
    "farm labor": _but("agricultural_service", "none"),
    "share farming": _is("agricultural_share_arrangement", True),
    "farm home": _is("work_setting", "farm_home_domestic"),
    "private home": _is("work_setting", "private_home_domestic"),
    "work at home": _is("statutory_homeworker", True),
    "student nursing": _but("student_nurse_service", "none"),
    "club": _but("college_club_service", "none"),
    "sales contract": _is("direct_seller_contract", True),
    "distributor's contract": _is("newspaper_distributor_contract", True),
    "high office": _is(
        "federal_service_kind",
        "president_or_congress",
        "executive_or_judicial_office",
        "retired_judge",
    ),
}
#: Kinds that one worker's work can be at once. A share farmer does farm
#: work, 410(f)(5) counted domestic work in a farm home as farm labor, a
#: club's house can be somebody's home, and 26 U.S.C. 3508(b)(2) counts
#: newspaper distributors among direct sellers.
_CAN_COINCIDE = {
    frozenset({"farm labor", "share farming"}),
    frozenset({"farm labor", "farm home"}),
    frozenset({"private home", "club"}),
    frozenset({"newspapers", "sales contract"}),
    frozenset({"newspapers", "distributor's contract"}),
    frozenset({"sales contract", "distributor's contract"}),
}
#: Employers that are organizations, so that nobody is their relative.
_ORGANIZATIONS = (
    _but("employer_exempt_status", "not_exempt"),
    _but("electing_church_service", "none"),
    _is("foreign_government_service", "other_instrumentality"),
)

_KIND_PAIRS = tuple(
    _pair(
        _KINDS_OF_WORK[one],
        _KINDS_OF_WORK[other],
        "Each value says what all the work is, and the two kinds differ.",
    )
    for one, other in combinations(_KINDS_OF_WORK, 2)
    if _KINDS_OF_WORK[one].name != _KINDS_OF_WORK[other].name
    and frozenset({one, other}) not in _CAN_COINCIDE
)

_WORKER_PAIRS = (
    _pair(
        _is("citizenship", "us_citizen"),
        _is("nonresident_alien_status", "nonresident_alien"),
        "A nonresident alien is neither a citizen nor a resident alien.",
    ),
    _pair(
        _is("citizenship", "us_citizen"),
        _but("visa_status", "not_nonimmigrant"),
        "A citizen is present in no nonimmigrant class.",
    ),
    _pair(
        _is("visa_purpose_service", True),
        _is("visa_status", "not_nonimmigrant"),
        "Work that carries out the purpose of a visa class needs a class.",
    ),
    _pair(
        _is("visa_status", "q1"),
        _is("place_of_work", "outside_united_states"),
        "For class Q the purpose is work in the United States.",
        during=_is("visa_purpose_service", True),
    ),
    _pair(
        _is(
            "social_security_agreement_coverage",
            "foreign_laws_only",
            "united_states_coverage",
        ),
        None,
        "No agreement under 42 U.S.C. 433 can be in effect before 20 "
        "December 1977, when the section was enacted.",
        clause="42 U.S.C. 433",
        during=ServedBefore(date(1977, 12, 20)),
    ),
    _pair(
        _NOT_ENROLLED,
        _is("employer_school_nexus", "own_school", "own_school_auxiliary"),
        "The worker's own school is the one where the worker is enrolled.",
    ),
    _pair(
        _NOT_ENROLLED,
        _is("statutory_student_service", True),
        "Work done as a student needs an enrolled worker.",
    ),
    _pair(
        _NOT_ENROLLED,
        _is("student_criteria_from_2024", True),
        "The criteria ask for at least a half-time load.",
    ),
    _pair(
        _NOT_ENROLLED,
        _is("student_nurse_service", "training_incidental", "beyond_training"),
        "A student nurse is a student of a nurses' training school.",
    ),
)

_JOB_PAIRS = (
    _pair(
        _is("employee_status", "employee"),
        _is("direct_seller_contract", True),
        "A direct seller under 26 U.S.C. 3508 isn't treated as an employee.",
        clause="42 U.S.C. 410(q)",
        # The newspaper rows leave sellers under 18 open.
        during=Every(
            (
                InYears(1983, 2026),
                Not(Every((Younger(18), _NEWSPAPER_WORK))),
            )
        ),
    ),
    _pair(
        _is("statutory_homeworker", True),
        _NOT_EMPLOYEE,
        "410(j)(3)(C) makes such a home worker an employee.",
        clause="42 U.S.C. 410(j)(3)",
    ),
    _pair(
        _is("parent_care_exception", True),
        _but("family_relationship", "parent"),
        "The exception is for a parent who works for a son or daughter.",
    ),
    _pair(
        _is("parent_care_exception", True),
        _but("work_setting", "private_home_domestic", "farm_home_domestic"),
        "The exception is for domestic work in the child's home.",
    ),
    _pair(
        _is("american_employer", False),
        _is("government_level", *_US_LEVELS),
        "410(e)(1) names the United States, the States and their "
        "subdivisions, and 410(h) counts D.C., Guam and American Samoa as "
        "States.",
        clause="42 U.S.C. 410(e)(1)",
    ),
    _pair(
        _is("american_employer", True),
        _is("foreign_government_service", "direct"),
        "410(e)(1) doesn't name a foreign government.",
        clause="42 U.S.C. 410(e)(1)",
    ),
    _pair(
        _is("craft_service", "foreign_craft_inside_only"),
        _is("place_of_work", "outside_united_states"),
        "The craft is never outside the United States during the work.",
    ),
    _pair(
        _is("pay_form", "cash_equivalent_transfer"),
        _is("agricultural_service", "none"),
        "The transfer is pay for farm work.",
        during=_is(
            "work_setting",
            "employer_business",
            "private_home_domestic",
            "other_nonbusiness",
        ),
    ),
    *(
        _pair(
            organization,
            _but("family_relationship", "none"),
            "The employer is an organization, and nobody's relative.",
        )
        for organization in _ORGANIZATIONS
    ),
    _pair(
        _is("civil_service_system_required", True),
        _but("government_level", "private"),
        "The value is about an employee of a nonprofit organization.",
    ),
    _pair(
        _but("nonprofit_coverage_waiver", "none"),
        _but("employer_exempt_status", "section_501c3"),
        "The certificate waives the exemption of a 501(c)(3) organization.",
    ),
    _pair(
        _but("nonprofit_coverage_request", "none"),
        _but("employer_exempt_status", "section_501c3"),
        "The request concerns work for an organization with a certificate.",
    ),
)

_GOVERNMENT_PAIRS = (
    _pair(
        _but("federal_service_kind", "other_civilian"),
        _but("government_level", "federal"),
        "The value names a kind of federal work.",
    ),
    _pair(
        _VOLUNTEER_OR_MEMBER,
        _NOT_EMPLOYEE,
        "410(l) and (o) count such service as employment, and the record "
        "calls it an employee's.",
        clause="42 U.S.C. 410(l), (o)",
    ),
    _pair(
        _is(
            "federal_pre1984_link",
            "annuitant_with_offset_waiver",
            "continuous_since_1983",
            "annuitant",
        ),
        _but("government_level", "federal"),
        "The value describes federal work that the January 1983 law would "
        "exclude.",
    ),
    _pair(
        _but("state_local_service_kind", "other"),
        _NOT_STATE_SIDE,
        "The value names a kind of State or local work.",
    ),
    _pair(
        _is("public_retirement_system_participation", "qualified_member"),
        _NOT_STATE_SIDE,
        "The system is one that a State or local employer maintains.",
    ),
    _pair(
        _is("covered_transportation_service", True),
        _NOT_STATE_SIDE,
        "410(k) defines it as work for a State or a political subdivision.",
        clause="42 U.S.C. 410(k)(1)",
    ),
    _pair(
        _AGREEMENT,
        _is(
            "government_level",
            "private",
            "district_of_columbia",
            "guam",
            "american_samoa",
            "tribal",
            "foreign_government",
            "international_organization",
        ),
        "An agreement covers the workers of a State or its subdivisions, and "
        "418(b)(1) leaves out D.C., Guam and American Samoa.",
        clause="42 U.S.C. 418(b)",
    ),
    _pair(
        _AGREEMENT,
        _NOT_EMPLOYEE,
        "An agreement covers employees, and 26 U.S.C. 3121(d)(4) counts "
        "whoever does the included work as one.",
        clause="26 U.S.C. 3121(d)(4)",
    ),
    _pair(
        _AGREEMENT,
        _FOREIGN_LAWS,
        "Work under the other country's laws alone isn't covered here.",
        clause="42 U.S.C. 433(c)(1)(B)(i)",
    ),
    _pair(
        _is("public_office_1968_exemption_election", True),
        _is("public_office_fee_basis", False),
        "The election applies to the fees of such a position.",
    ),
    _pair(
        _is("foreign_government_service", "none"),
        _is("government_level", "foreign_government"),
        "The other values hold every employee of a foreign government or "
        "its instrumentality.",
    ),
    _pair(
        _is("foreign_government_service", "other_instrumentality"),
        _is("government_level", *_US_LEVELS),
        "An instrumentality of a foreign government isn't a government in "
        "the United States.",
    ),
    _pair(
        _is("international_organization_service", "none"),
        _is("government_level", "international_organization"),
        "The other values hold every employee of an international "
        "organization.",
    ),
    _pair(
        _is("international_organization_service", "not_designated"),
        _is("government_level", *_US_LEVELS[1:]),
        "A State or a territory isn't an international organization.",
    ),
    _pair(
        _is("transferred_under_section_3582", True),
        _is("international_organization_service", "none"),
        "The transfer is to the international organization.",
    ),
)

_TRIBAL_PAIRS = (
    _pair(
        _TRIBAL_AGREEMENT,
        _is("tribal_council_service", "none"),
        "The agreement covers work on the tribal council.",
        clause="42 U.S.C. 418a(a)(1)",
    ),
    _pair(
        _TRIBAL_AGREEMENT,
        _is("tribal_federal_recognition", False),
        "418a(b)(2) defines the council as that of a federally recognized "
        "tribe.",
        clause="42 U.S.C. 418a(b)(2)",
    ),
    _pair(
        _TRIBAL_AGREEMENT,
        _but("government_level", "tribal"),
        "The agreement covers work for a tribal government.",
        clause="42 U.S.C. 418a(a)(1)",
    ),
    _pair(
        _is("tribal_coverage_agreement", "in_effect"),
        None,
        "The Act of 20 September 2018 allows no effective date before 1 "
        "October 2018.",
        clause="42 U.S.C. 418a(c)(1)",
        during=ServedBefore(FIRST_TRIBAL_AGREEMENT),
    ),
    _pair(
        _is("tribal_coverage_agreement", "names_prior_period"),
        _NOT_EMPLOYEE,
        "26 U.S.C. 3121(d)(4) counts whoever does the included work as an "
        "employee.",
        clause="26 U.S.C. 3121(d)(4)",
        during=_is("tribal_taxes_timely_paid", True),
    ),
    _pair(
        _is("tribal_coverage_agreement", "in_effect"),
        _NOT_EMPLOYEE,
        "26 U.S.C. 3121(d)(4) counts whoever does the included work as an "
        "employee.",
        clause="26 U.S.C. 3121(d)(4)",
    ),
    _pair(
        _is("tribal_coverage_agreement", "in_effect"),
        _FOREIGN_LAWS,
        "Work under the other country's laws alone isn't covered here.",
        clause="42 U.S.C. 433(c)(1)(B)(i)",
    ),
    _pair(
        _is("tribal_taxes_timely_paid", True),
        _is("tribal_council_service", "none"),
        "The taxes were paid on council work.",
    ),
)

_RELIGIOUS_PAIRS = (
    _pair(
        _is("ministerial_service", "order_duties"),
        _is("religious_order_service", "third_party", "none"),
        "Duties that an order requires of a member are work of a member and "
        "not work for a third party.",
    ),
    _pair(
        _ORDER_DUTIES,
        _is("ministerial_service", "none"),
        "Duties that an order requires of a member are a ministry here.",
    ),
    _pair(
        _is("religious_order_service", "third_party"),
        _NOT_EMPLOYEE,
        "The value names ordinary employment.",
    ),
    _pair(
        _is("ministerial_service", "government_chaplain"),
        _is(
            "government_level",
            "private",
            "tribal",
            "international_organization",
        ),
        "The chaplain is one that a government employs.",
    ),
    _pair(
        _is("electing_church_service", "electing_church_ministry"),
        _is(
            "ministerial_service",
            "none",
            "government_chaplain",
            "christian_science_practitioner",
        ),
        "The value names work as a minister or on an order's duties.",
    ),
    _pair(
        _is("electing_church_service", "electing_church"),
        _is("ministerial_service", "minister", "order_duties"),
        "The value names work that isn't a ministry.",
    ),
    _pair(
        _is("canada_ministry_certificate", True),
        _is("ministerial_service", "none"),
        "The certificate concerns a ministry.",
    ),
    _pair(
        _is("canada_ministry_certificate", True),
        _but("place_of_work", "outside_united_states"),
        "The ministry was performed in Canada.",
    ),
)

#: 418(c)(6) keeps this work out of every agreement.
_KEPT_OUT_PAIRS = tuple(
    _pair(
        inclusion.applies,
        kept,
        "The agreement must leave this work out.",
        clause="42 U.S.C. 418(c)(6)",
    )
    for inclusion in INCLUSIONS
    for kept in inclusion.keeps_out
)

# What the reviewed table's entries deny. An entry whose condition has two
# parts gives a pair that holds during the second.
_DENIED_PAIRS = tuple(
    _pair(
        parts[0],
        FactIs(name, values),
        entry.reason,
        clause=entry.clause,
        during=Every(parts[1:]) if parts[1:] else None,
    )
    for entry in EXCLUSION_TABLE.values()
    for parts in [entry.when.children() or (entry.when,)]
    for name, values in entry.denies.items()
)

#: Every pair, in the order in which reasons are given.
CONTRADICTIONS: tuple[Contradiction, ...] = (
    *_WORKER_PAIRS,
    *_JOB_PAIRS,
    *_KIND_PAIRS,
    *_GOVERNMENT_PAIRS,
    *_KEPT_OUT_PAIRS,
    *_TRIBAL_PAIRS,
    *_RELIGIOUS_PAIRS,
    *_DENIED_PAIRS,
)


@cache
def _by_value() -> Mapping[tuple[str, FactValue], tuple[Contradiction, ...]]:
    """The pairs that each recorded value belongs to."""
    found: dict[tuple[str, FactValue], list[Contradiction]] = {}
    for pair in CONTRADICTIONS:
        for side in (pair.first, pair.second):
            if side is not None:
                for value in side.values:
                    found.setdefault((side.name, value), []).append(pair)
    return {key: tuple(pairs) for key, pairs in found.items()}


def _applies(pair: Contradiction, component: EarningsComponent) -> bool:
    return (
        pair.during is None or evaluate(pair.during, component) is Truth.TRUE
    )


def _reason(pair: Contradiction) -> Reason:
    return Reason(
        code=ReasonCode.FACTS_CONTRADICT,
        facts=pair.names,
        clause=pair.clause,
        detail=pair.reason,
    )


def consistent(
    component: EarningsComponent,
) -> tuple[EarningsComponent, tuple[Reason, ...]]:
    """The component with what the pairs fix, and why it can't be true.

    The reasons are empty if no pair excludes the record. Otherwise the
    component is returned as far as it was filled.
    """
    while True:
        held: list[Contradiction] = []
        denied: dict[str, dict[FactValue, Contradiction]] = {}
        for name, value in component.facts.items():
            if value is UNKNOWN or FACTS[name].kind is FactKind.WHOLE_NUMBER:
                continue
            for pair in _by_value().get((name, value), ()):
                if pair in held or not _applies(pair, component):
                    continue
                if pair.second is None:
                    held.append(pair)
                    continue
                other = pair.second if pair.first.name == name else pair.first
                found = component.fact(other.name)
                if found is UNKNOWN:
                    for each in other.values:
                        denied.setdefault(other.name, {}).setdefault(
                            each, pair
                        )
                elif found in other.values:
                    held.append(pair)
        if held:
            held.sort(key=CONTRADICTIONS.index)
            return component, tuple(_reason(pair) for pair in held)
        filled = {}
        for name, pairs in denied.items():
            left = [v for v in FACTS[name].domain() if v not in pairs]
            if not left:
                return component, tuple(
                    dict.fromkeys(_reason(pair) for pair in pairs.values())
                )
            if len(left) == 1:
                filled[name] = left[0]
        if not filled:
            return component, ()
        component = component.with_facts(filled)
