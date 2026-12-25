"""Recorded values that can't all be true.

``FACTS`` in ``coverage_facts`` says what each value means. Some meanings
exclude each other: work done as an inmate of a federal prison isn't work
for a private employer. ``PAIRS`` lists such pairs of values. ``IMPOSSIBLE``
lists other records that can't be, because of an amount or a number of days
or because a job mixes two kinds of work. A record that holds one settles
nothing, because nobody knows which value is wrong.

A pair is here only if a clause, or the two facts' own meanings, leave no
worker who fits both, and its reason says which. A pair that is merely odd
isn't here. Nor is one that only looks like two different jobs. An orchard's
home worker can grade apples as farm labor, a county's can pack its ballots
as an election worker, a tribal council's member can run the tribe's
election, and a groom at a private house can tend horses on a farm. Each
exclusion then reads its own facts.

Some that were looked at and left out:

* ``industry`` and ``occupation`` against anything. They're broad codes that
  a survey can assign by the employer's main business.
* ``railroad_covered_service`` against an employer or an employee's status.
  26 U.S.C. 3231(d) counts whoever serves a railroad that may direct the
  work, whoever pays, and (c) a representative of a railway labor
  organization that is no railroad employer.
* ``employee_status`` against a contract of 26 U.S.C. 3508, an agreement, or
  service in a uniformed service or the Peace Corps. The fact is the status
  under 410(j) alone, and 410(q), 418, 418a, 410(l) and 410(o) apply whatever
  it is.
* A corporation against a family relationship. The family rows have a case
  for a corporate employer, and it decides.
* An order's duties, or work on a vessel, against a kind of work. An order
  can require farm work or nursing, and a chaplain can serve at sea.
* ``federal`` against a Section 218 agreement or a State's retirement
  system. 418(b)(5) lets a State deem some inspectors of farm products its
  own employees for an agreement. It also makes a technician of the National
  Guard who elected to stay in a State's system the State's employee "for the
  purposes of this chapter", which holds 410(a) too. So ``government_level``
  records the State for that technician, and only an agreement covers the
  work. Read as a federal worker, whom from 1984 410(a)(5) keeps out only for
  the reasons it lists, the technician could be covered without one.
* A U.S. citizen against a temporary farm admission, and a registered
  Communist organization against a government. The reviewed table of
  exclusions calls them unlikely.
* A public employer, a corporation or an exempt organization against work in
  the employer's private home. Such an employer can own the house that a
  family lives in, and no capture says whose home it then is.
* Election work against an employer that isn't a State or a local government.
  A tribe or a contractor can employ an election worker. Only 410(a)(7) and
  an agreement treat such work apart, and both concern public employers.

Some pairs come from elsewhere. A ``ruled_out`` entry of the table of
exclusions names the values that it denies. The table is the caller's, so
``ContradictionRules.for_table`` takes it and there is no default. An
inclusion names the work that its clause keeps out. Two contradictions
aren't here: ``coverage_inclusions`` says which excluded work an agreement
can't cover, and the classifier compares the component's type with the
employee's status.

Unknown facts
-------------

``consistent`` also draws what the pairs say about a fact that nobody
recorded. If they leave it one value, it has that value. If they leave it
none, the record contradicts itself. It draws nothing else from a pair, and
nothing from an entry of ``IMPOSSIBLE``.

Invariants (property tests in ``tests/income_resources``):

* Both values of every pair are values of listed facts.
* A record that holds both values of a pair is reported, whatever else it
  holds, if the pair's time applies to one recorded month of the work.
* A value that ``consistent`` fills in is the only one that no pair excludes,
  and it never replaces a recorded one.
* Nothing is read from a table of exclusions but the caller's.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from types import MappingProxyType

from populace_dynamics.income_resources.coverage_conditions import (
    AnyOf,
    Condition,
    Every,
    FactIs,
    InYears,
    MoreFarmDaysThanTheYear,
    Not,
    PayAboveFarmPayroll,
    ServedBefore,
    evaluate,
)
from populace_dynamics.income_resources.coverage_exclusions import (
    ExclusionEntry,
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
    holds. ``during`` limits the pair to some dates or to some other facts.
    Recorded values must hold for all the work, so they clash if ``during``
    holds in one recorded month of it. While ``during`` is unknown, the pair
    says nothing.
    """

    first: FactIs
    second: FactIs | None
    reason: str
    clause: str | None = None
    during: Condition | None = None

    @property
    def names(self) -> tuple[str, ...]:
        """The facts of the pair, or of a value and what rules it out."""
        if self.second is None:
            during = () if self.during is None else self.during.facts
            return (self.first.name, *sorted(during))
        return (self.first.name, self.second.name)


@dataclass(frozen=True, kw_only=True)
class ImpossibleRecord:
    """A condition on a record that no worker can meet."""

    holds: Condition
    reason: str
    clause: str | None = None

    @property
    def names(self) -> tuple[str, ...]:
        """The facts that the condition reads."""
        return tuple(sorted(self.holds.facts))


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
_NO_STATE_SYSTEM = _is(
    "government_level",
    "private",
    "tribal",
    "foreign_government",
    "international_organization",
)
_NOT_STATE_SIDE = _is("government_level", "federal", *_NO_STATE_SYSTEM.values)
_NOT_EMPLOYEE = _is("employee_status", "not_employee")
_AGREEMENT = _is("section_218_coverage", "covered")
_FOREIGN_LAWS = _is("social_security_agreement_coverage", "foreign_laws_only")
_ORDER_DUTIES = _is(
    "religious_order_service", "vowed_active", "vowed_not_active", "unvowed"
)
_TRIBAL_AGREEMENT = _is(
    "tribal_coverage_agreement", "in_effect", "names_prior_period"
)
_NOT_ENROLLED = _is("enrollment", "not_enrolled")

#: Pay that the value itself names, so that it can't be a customer's tip.
_NAMED_FEDERAL_PAY = _is(
    "federal_service_kind",
    "uniformed_active_duty",
    "uniformed_inactive_training",
    "peace_corps_volunteer",
    "retired_judge",
)
#: Pay that 3121(k)(4)(C) takes, or may take, out of a deemed certificate.
_TAKEN_OUT = _is(
    "nonprofit_coverage_waiver",
    "deemed_certificate_inapplicable",
    "deemed_later_hires_partly_paid",
)
_CATCH_SHARE = _but("fishing_catch_share_arrangement", "none")
#: Employers that are organizations, so that nobody is their relative.
_ORGANIZATIONS = (
    _but("employer_exempt_status", "not_exempt"),
    _but("electing_church_service", "none"),
    _is("foreign_government_service", "other_instrumentality"),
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
        _is("visa_status", "m1"),
        None,
        "Subparagraph (M) begins on 1 June 1982. Vocational students were in "
        "class F before it.",
        clause="Public Law 97-116 sections 2(a)(2) and 21(b)(1)",
        during=ServedBefore(date(1982, 6, 1)),
    ),
    _pair(
        _is("visa_status", "q1"),
        None,
        "Subparagraph (Q) begins on 1 October 1991.",
        clause="Public Law 101-649 sections 208 and 231",
        during=ServedBefore(date(1991, 10, 1)),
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
        _is("enrollment", "enrolled_not_attending"),
        _is("student_criteria_from_2024", True),
        "POMS RS 01901.720 C.3, one of the criteria, covers only periods of "
        "regular attendance.",
    ),
    _pair(
        _NOT_ENROLLED,
        _is("student_nurse_service", "training_incidental", "beyond_training"),
        "A student nurse is a student of a nurses' training school.",
    ),
)

_JOB_PAIRS = (
    _pair(
        _is("common_law_employee", True),
        _NOT_EMPLOYEE,
        "410(j)(2) makes every common-law employee an employee.",
        clause="42 U.S.C. 410(j)(2)",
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
        _CATCH_SHARE,
        _is("craft_service", "none"),
        "410(a)(20) is about work on a boat.",
        clause="42 U.S.C. 410(a)(20)",
    ),
    _pair(
        _CATCH_SHARE,
        _is("tip_income", True),
        "The pay is a share of the catch, and 410(a)(20)(A) allows no other "
        "pay but a fixed extra for duties on board.",
        clause="42 U.S.C. 410(a)(20)(A)-(B)",
    ),
    _pair(
        _CATCH_SHARE,
        _is("newspaper_service_arrangement", "fixed_price_vendor"),
        "One pays a share of the catch and nothing else but a fixed extra, "
        "and the other what the vendor keeps of the price.",
        clause="42 U.S.C. 410(a)(20)(A)-(B), (14)(B)",
    ),
    _pair(
        _is("work_setting", "farm_nonbusiness"),
        _is("agricultural_service", "none"),
        "410(f)(5) counts work on a farm operated for profit, outside the "
        "employer's trade or business, as agricultural labor.",
        clause="42 U.S.C. 410(f)(5)",
    ),
    _pair(
        _is("work_setting", "farm_home_domestic"),
        _is("agricultural_service", "none"),
        "To 1994, 410(f)(5) counted domestic work in the employer's home on "
        "a farm operated for profit as agricultural labor.",
        clause="former 42 U.S.C. 410(f)(5)",
        during=ServedBefore(date(1995, 1, 1)),
    ),
    _pair(
        _is("pay_form", "cash_equivalent_transfer"),
        _is("agricultural_service", "none"),
        "The transfer is pay for farm work.",
    ),
    _pair(
        _is("pay_form", "cash_equivalent_transfer"),
        _is("cash_equivalent_transfer_date", "no_such_transfer"),
        "One value says that the pay is such a transfer.",
    ),
    _pair(
        _is("pay_form", "cash", "noncash"),
        _is(
            "cash_equivalent_transfer_date",
            "before_1995_08_07",
            "from_1995_08_07",
        ),
        "The date is that of a transfer that is economically cash.",
    ),
    _pair(
        _is("cash_equivalent_transfer_date", "before_1995_08_07"),
        None,
        "The pay was received in the income year, which is later.",
        during=InYears(1996, 2026),
    ),
    _pair(
        _is("cash_equivalent_transfer_date", "from_1995_08_07"),
        None,
        "The pay was received in the income year, which is earlier.",
        during=InYears(1968, 1994),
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
    _pair(
        _TAKEN_OUT,
        None,
        "The value is about work before July 1977.",
        during=Not(ServedBefore(date(1977, 7, 1))),
    ),
    _pair(
        _TAKEN_OUT,
        _is("nonprofit_employee_concurrence", "not_reached"),
        "The value is about a worker whom the certificate otherwise reaches.",
        "Public Law 95-216 section 312(c)(2)",
    ),
    _pair(
        _is("nonprofit_coverage_request", "section_312c"),
        _but("nonprofit_coverage_waiver", *_TAKEN_OUT.values),
        "The request is for pay that 3121(k)(4)(C) takes out of a deemed "
        "certificate.",
        "Public Law 95-216 section 312(c)",
    ),
    _pair(
        _is("nonprofit_coverage_request", "section_3"),
        _but("nonprofit_coverage_waiver", "deemed_prior_refunded_period"),
        "The request is for work before a certificate that is deemed filed "
        "under 3121(k)(5).",
        "Public Law 94-563 section 3",
    ),
    _pair(
        _is("nonprofit_coverage_request", "section_105b"),
        _but("nonprofit_coverage_waiver", "actual_certificate"),
        "The request needs a certificate actually filed. Those of 3121(k)(4) "
        "and (5) are deemed filed only for 410(a)(8)(B) and its counterpart "
        "in the Code.",
        "Public Law 86-778 section 105(b)",
    ),
    _pair(
        _is("nonprofit_coverage_request", "section_105b"),
        _is("nonprofit_employee_concurrence", "reached"),
        "The request is for service that was excluded, and a worker whom the "
        "certificate reaches needs none.",
        "Public Law 86-778 section 105(b)",
    ),
)

_GOVERNMENT_PAIRS = (
    _pair(
        _but("federal_service_kind", "other_civilian"),
        _but("government_level", "federal"),
        "The value names a kind of federal work.",
    ),
    _pair(
        _NAMED_FEDERAL_PAY,
        _is("tip_income", True),
        "The value says what the amount is: basic pay, or another payment "
        "that a statute fixes. None of them is a tip.",
        clause="42 U.S.C. 409(d)-(e)",
    ),
    _pair(
        _NAMED_FEDERAL_PAY,
        _but("fishing_rights_income", "none"),
        "26 U.S.C. 7873 exempts a tribe member's own income and pay from "
        "another member or a tribe's entity, not pay from the United States.",
        clause="26 U.S.C. 7873(a)",
    ),
    _pair(
        _but("federal_pre1984_link", "none"),
        None,
        "The values describe work from 1984.",
        during=ServedBefore(date(1984, 1, 1)),
    ),
    _pair(
        _is("earlier_official_service", True),
        None,
        "The earlier work was done on or after 10 November 1988, and not "
        "after this work.",
        during=ServedBefore(date(1988, 11, 10)),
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
        _NO_STATE_SYSTEM,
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
        _is("election_worker_agreement_term", "none"),
        "No agreement includes the group's election workers, and one covers "
        "this election work.",
        during=_is("election_work", True),
    ),
    _pair(
        _is("section_218_coverage", "not_covered"),
        _is("election_worker_agreement_term", "no_exclusion"),
        "The agreement includes the group's election workers whatever "
        "they're paid, and none covers this election work.",
        during=_is("election_work", True),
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
    _pair(
        _is("canada_ministry_certificate", True),
        None,
        "A certificate can be in effect only for taxable years that end "
        "after 1978 and before 1985.",
        clause="Public Law 103-296 section 306",
        during=Not(InYears(1979, 1984)),
    ),
    _pair(
        _but("electing_church_service", "none"),
        None,
        "An election applies to service performed after 31 December 1983.",
        clause="26 U.S.C. 3121(w)(2)",
        during=ServedBefore(date(1984, 1, 1)),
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

#: The pairs that hold whatever table of exclusions the caller gives.
PAIRS: tuple[Contradiction, ...] = (
    *_WORKER_PAIRS,
    *_JOB_PAIRS,
    *_GOVERNMENT_PAIRS,
    *_KEPT_OUT_PAIRS,
    *_TRIBAL_PAIRS,
    *_RELIGIOUS_PAIRS,
)

#: Amounts and days that can't be, and facts about all the work of a job
#: that mixes railroad work with other work. Nobody can record either value of
#: such a fact, so these aren't pairs: a pair would find no value left.
IMPOSSIBLE: tuple[ImpossibleRecord, ...] = (
    ImpossibleRecord(
        holds=Every(
            (
                _but("mixed_work_in_job", "one_kind"),
                _is("railroad_covered_service", True),
            )
        ),
        reason="A recorded fact holds for all the work, and railroad work is "
        "excluded, so nothing would be mixed.",
        clause="42 U.S.C. 410(a)(9)",
    ),
    ImpossibleRecord(
        holds=Every(
            (
                _is("mixed_work_in_job", "with_railroad_work"),
                _is("railroad_covered_service", False),
            )
        ),
        reason="A recorded fact holds for all the work, and some of it is "
        "railroad work.",
        clause="42 U.S.C. 410(b)",
    ),
    ImpossibleRecord(
        holds=MoreFarmDaysThanTheYear(),
        reason="The calendar year has fewer days.",
    ),
    # Customers pay tips, and rounding under 409(c) can raise the recorded
    # pay of a domestic worker, so neither is compared.
    ImpossibleRecord(
        holds=Every(
            (
                AnyOf(
                    (
                        _but("agricultural_service", "none"),
                        _is("work_setting", "farm_nonbusiness"),
                    )
                ),
                _but(
                    "work_setting",
                    "private_home_domestic",
                    "farm_home_domestic",
                ),
                _is("tip_income", False),
                PayAboveFarmPayroll(),
            )
        ),
        reason="The employer's spending on farm labor includes this pay.",
        clause="42 U.S.C. 409(a)(7)(B)(ii)",
    ),
)


def _denied(entry: ExclusionEntry) -> tuple[Contradiction, ...]:
    """What an entry of a table of exclusions denies, as pairs.

    An entry whose condition has several parts, the first of them a fact's
    value, gives a pair that holds during the others. Any other condition
    rules the denied values out while it holds.
    """
    when = entry.when
    parts = when.children() if isinstance(when, Every) else (when,)
    first, rest = parts[0], parts[1:]
    if not isinstance(first, FactIs) or first.open_values:
        return tuple(
            _pair(
                FactIs(name, values),
                None,
                entry.reason,
                clause=entry.clause,
                during=when,
            )
            for name, values in entry.denies.items()
        )
    return tuple(
        _pair(
            first,
            FactIs(name, values),
            entry.reason,
            clause=entry.clause,
            during=Every(rest) if rest else None,
        )
        for name, values in entry.denies.items()
    )


def _applies(pair: Contradiction, component: EarningsComponent) -> bool:
    return (
        pair.during is None or evaluate(pair.during, component) is Truth.TRUE
    )


def _clashes(pair: Contradiction, component: EarningsComponent) -> bool:
    """Whether a pair applies to recorded values, which hold for all the work.

    A pair that begins or ends on a day applies if some recorded month lies
    wholly on its side of that day.
    """
    if _applies(pair, component):
        return True
    return (
        pair.during is not None
        and bool(pair.during.boundaries)
        and any(
            evaluate(pair.during, component, month) is Truth.TRUE
            for month in component.month_spans()
        )
    )


def _reason(rule: Contradiction | ImpossibleRecord) -> Reason:
    return Reason(
        code=ReasonCode.FACTS_CONTRADICT,
        facts=rule.names,
        clause=rule.clause,
        detail=rule.reason,
    )


@dataclass(frozen=True)
class ContradictionRules:
    """The pairs to apply, in the order in which reasons are given.

    ``for_table`` adds what a caller's table of exclusions denies.
    """

    pairs: tuple[Contradiction, ...]
    _by_value: Mapping[tuple[str, FactValue], tuple[int, ...]] = field(
        init=False, repr=False, compare=False
    )
    _alone: tuple[int, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        found: dict[tuple[str, FactValue], list[int]] = {}
        alone = []
        for i, pair in enumerate(self.pairs):
            if pair.second is None:
                alone.append(i)
                continue
            for side in (pair.first, pair.second):
                for value in side.values:
                    found.setdefault((side.name, value), []).append(i)
        by_value = {key: tuple(places) for key, places in found.items()}
        object.__setattr__(self, "_by_value", MappingProxyType(by_value))
        object.__setattr__(self, "_alone", tuple(alone))

    @classmethod
    def for_table(
        cls, table: Mapping[str, ExclusionEntry]
    ) -> ContradictionRules:
        """``PAIRS``, and what this table's entries deny."""
        return cls(
            (*PAIRS, *(p for entry in table.values() for p in _denied(entry)))
        )

    def _places(self, component: EarningsComponent) -> list[int]:
        """The pairs that a recorded value belongs to, and the lone ones."""
        places = set(self._alone)
        for name, value in component.facts.items():
            if (
                value is not UNKNOWN
                and FACTS[name].kind is not FactKind.WHOLE_NUMBER
            ):
                places.update(self._by_value.get((name, value), ()))
        return sorted(places)

    def consistent(
        self, component: EarningsComponent
    ) -> tuple[EarningsComponent, tuple[Reason, ...]]:
        """The component with what the pairs fix, and why it can't be true.

        The reasons are empty if nothing excludes the record. Otherwise the
        component is returned as far as it was filled.
        """
        while True:
            held: list[Contradiction | ImpossibleRecord] = []
            denied: dict[str, dict[FactValue, Contradiction]] = {}
            for place in self._places(component):
                pair = self.pairs[place]
                sides = [s for s in (pair.first, pair.second) if s is not None]
                unmet = [
                    side
                    for side in sides
                    if component.fact(side.name) is UNKNOWN
                    or component.fact(side.name) not in side.values
                ]
                if len(unmet) > 1:
                    continue
                if not unmet:
                    if _clashes(pair, component):
                        held.append(pair)
                    continue
                name = unmet[0].name
                if component.fact(name) is UNKNOWN and _applies(
                    pair, component
                ):
                    for value in unmet[0].values:
                        denied.setdefault(name, {}).setdefault(value, pair)
            held.extend(
                record
                for record in IMPOSSIBLE
                if evaluate(record.holds, component) is Truth.TRUE
            )
            if held:
                return component, tuple(_reason(rule) for rule in held)
            filled = {}
            for name, pairs in denied.items():
                left = [v for v in FACTS[name].domain() if v not in pairs]
                if not left:
                    return component, tuple(
                        dict.fromkeys(_reason(p) for p in pairs.values())
                    )
                if len(left) == 1:
                    filled[name] = left[0]
            if not filled:
                return component, ()
            component = component.with_facts(filled)
