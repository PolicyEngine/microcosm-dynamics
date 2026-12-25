"""The facts, records, settings and results of the coverage classifier.

This module is the contract between whoever records facts about a job and
the classifier that says whether Social Security covers its pay. It decides
no component: ``coverage_rules`` cites the law, and ``coverage_conditions``
says what each rule's cases read here. Many facts are recorded in a
statute's own terms, and "Recording conventions" below lists the ones whose
definition follows from a rule about coverage. The module opens no survey
record and names no source for a prior.

What "covered" means
--------------------

Covered pay is pay that earns benefit credit: what 42 U.S.C. 409 to 411 count
as wages or as self-employment income. It isn't always the pay that was
taxed. For domestic work in 1994 the law credits a year's pay under $1,000 on
which no tax was due. ``ComponentClassification.credit_and_tax`` marks the
pay on which the acts are known to part, and ``CreditAndTax`` lists how.
Whoever adds up taxable payroll must read it.

An exempt religious sect's member stands apart. 409 to 411 count the
member's wages, so their status is covered, but 42 U.S.C. 402(v) lets no
benefit rest on them. The mark says so.

The steps
---------

The classifier asks its questions in a fixed order, and ``Exclusion.step``
gives each exclusion's place in it. Steps 1 to 7 ask whether the pay is
kept out of covered wages: by the employer (1), religious work (2), school
(3), family and home (4), farms, boats and other trades (5), place, visa or
another country's system (6), and the kind or the amount of the pay (7).
Step 8 asks whether pay that isn't covered as wages is covered as
self-employment. What applies to a whole person-year, the minimums and the
maximum, comes after step 8 and has no place here.

How to record a component
-------------------------

A component is one job's pay for one income year. Its ``income_year`` is
the calendar year in which the work was done and the pay was received, and
the worker's taxable year is that calendar year. Pay for another year's
work doesn't fit this record, so whoever places a job in a year must
separate it first.

* ``all_counted_pay_of_one_employer`` is about the whole amount. It's True
  only if one employer paid all of it and, in that year, paid this worker
  nothing else that a pay limit would add to it. Each limit adds up its own
  category of one employer's pay to one worker:

  - domestic work: cash for domestic work in the employer's private home;
  - nonbusiness work: cash for work outside the employer's trade or business;
  - farm work: cash for agricultural labor, and transfers that count as cash;
  - a home worker's work: cash for that work;
  - tips: cash tips received while working for the employer, in any job;
  - an organization exempt under section 501 or 521: everything that it pays
    the worker, for any work and in any form, and to 1977 the worker's tips;
  - election work: everything paid for election work.

  The amount must be complete for every category that the pay can belong to.
  A charity's custodian who also keeps its books has two components, and
  it's False for both, because the charity's limit adds them up. So it is
  for the cash and the goods of a home worker, whose limit on cash decides
  about both. Record False if the amount is complete for one category and
  not for another that could apply.
* ``amount_cents`` is the pay that this component stands for. For domestic
  work it's the year's cash pay as 42 U.S.C. 409 counts it, after any
  rounding of payments to whole dollars that the employer elected under
  409(c). No limit is adjusted for rounding here, so whoever records the
  amount answers for that.
* A job paid partly in cash and partly in kind makes two components.
* ``job_months`` holds every calendar month, and only those, in which the
  work was done.
* A fact is recorded only if it holds for all the work that the amount
  pays for. A fact that holds for part of it stays ``UNKNOWN``, and
  ``mixed_work_in_job`` says so. A yes/no fact is recorded as ``False``
  only on evidence that it's false, never because no question asked.
* The amount of a mixed job is the pay for all its work. No fact says how
  much of it pays for each kind, so it never shows that the pay for one kind
  reaches a limit, unless that kind is recorded for all the work.
* A name left out of ``facts`` is ``UNKNOWN``. ``UNKNOWN`` is never an
  error. A name that isn't in ``FACTS`` is, and so is a recorded value
  outside its fact's set.
* Each fact is recorded as the survey or the record states it. A value
  inferred from another fact isn't recorded: the classifier's own table
  says what one fact shows about another.
* Some pairs of values can't both be true, and ``coverage_contradictions``
  lists them. A record that holds one settles nothing.
* Where two values of one fact could both hold, the fact's ``meaning``
  says which one to record.
* Record a kind of work whether or not another kind describes the same work.
  An orchard's home worker can do farm labor, and an election worker can sit
  on a tribal council. Each exclusion reads its own facts.
* A component of ``mixed`` type must be split into a wage part and a
  self-employment part before it comes here. A component of ``unknown``
  type is refused too.

Recording conventions
---------------------

These definitions follow from a rule about coverage and not from what a
record usually says:

* ``employee_status`` is the status under 42 U.S.C. 410(j) alone. Other
  provisions treat a worker as an employee or not despite it: 410(q) (real
  estate agents and direct sellers), 410(l) and (o) (uniformed services and
  the Peace Corps), 418 and 418a (agreements). Record it as if they didn't
  exist. Their own facts say when they apply.
* ``federal_service_kind`` divides a uniformed member's pay as 409(d) does.
  409(d) counts only basic pay, or the pay for inactive duty training that
  it names. The two values for such duty hold that pay alone, and every other
  payment is ``other_uniformed``.
* ``peace_corps_volunteer`` holds only the amounts that 409(e) counts. The
  Peace Corps is an agency of the United States, so the government level of
  a volunteer's service (410(o)) is federal.
* ``amount_cents`` for domestic work follows 409(c), as said above.
* The filing quarter of a nonprofit's certificate is the calendar quarter in
  which it was filed or is deemed filed. For one deemed filed under 26 U.S.C.
  3121(k)(4) that is the quarter in which the period of tax payments began,
  and under (k)(5) it's April to June 1978.
* 409(g) counts the pay of an electing order's member as at least $100 for
  each month. ``amount_cents`` isn't raised to that here, so whoever records
  a smaller amount answers for it. The pay limits allow for it.
* ``federal_service_kind`` and ``federal_pre1984_link`` take the first value
  that holds, because 410(a)(5) puts some positions ahead of others.

``FactSpec.families`` names the rule families whose cases, entry tests or
pay limits read the fact. No case reads a fact that names no family. Such a
fact can still help to rule an exclusion out, or be part of a prior's cell,
as ``industry`` can.

Invariants (property tests in ``tests/income_resources``):

* Every name in ``FACTS`` refines at least one field purpose of
  ``FIELD_PURPOSES`` or ``CE1_FIELD_PURPOSES``. Every such purpose either
  has a fact or appears in ``PURPOSES_WITHOUT_A_FACT`` with its reason.
* An ``EarningsComponent`` holds exactly the names in ``FACTS``, each with
  a value from its set or ``UNKNOWN``. It never changes after it's built.
* ``Truth`` has no truth value of its own, so an unknown can't pass for a
  false one in an ``if``.
* A component's four status numerators are nonnegative integers that sum
  to 2**20 exactly.
* A result says what is known of the credit and the tax, with a reason
  wherever the acts part. The field has no default.
* ``covered_in_any_case_cents`` is zero unless the component is wholly
  unresolved, and then it's less than the amount.
* The rare-exclusion rule and the prior table have no default. A prior
  names its role, its years and the standing of the exclusions it covers;
  an exclusion it doesn't name has the standing ``NOT_STATED``.
* Every error here is a caller error and derives from
  ``CoverageContractError``. A question that the facts or the law leave
  open is never an error; it's a reason on an unresolved result.
"""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from enum import Enum
from fractions import Fraction
from types import MappingProxyType
from typing import TypeAlias

from populace_dynamics.income_resources.coverage_rules import (
    FIRST_INCOME_YEAR,
    LAST_INCOME_YEAR,
)

#: Component probabilities are integer numerators over this denominator.
PROBABILITY_DENOMINATOR = 2**20
#: Amounts are held as 64-bit integers of cents.
MAXIMUM_CENTS = 2**63 - 1


class CoverageContractError(Exception):
    """Base for every caller error in the classifier's inputs."""


class UnknownFactError(CoverageContractError, LookupError):
    """A fact name that isn't in ``FACTS``."""


class FactValueError(CoverageContractError, ValueError):
    """A recorded value outside its fact's closed set or range."""


class ComponentError(CoverageContractError, ValueError):
    """A component whose record fields are malformed or contradictory."""


class UnsplitComponentError(ComponentError):
    """A ``mixed`` component that should have been split."""


class UnknownRemunerationTypeError(ComponentError):
    """A component whose remuneration type isn't wage or self-employment."""


class IncomeYearError(CoverageContractError, ValueError):
    """An income year that isn't an integer from 1968 to 2026."""


class ResultError(CoverageContractError, ValueError):
    """A status, reason or amount that no classification can hold."""


class SettingsError(CoverageContractError, ValueError):
    """A required setting is missing or malformed."""


class PriorError(SettingsError):
    """A malformed or ambiguous prior."""


class PriorRoleError(PriorError):
    """A prior with no role, or from a source marked as a check."""


class PriorYearError(PriorError):
    """A prior with no years, or a year outside the prior's years."""


class UnknownExclusionError(CoverageContractError, LookupError):
    """An exclusion name that isn't in ``EXCLUSIONS``."""


class Truth(Enum):
    """True, false or unknown, combined by Kleene's strong rules."""

    TRUE = "true"
    FALSE = "false"
    UNKNOWN = "unknown"

    def __bool__(self) -> bool:
        raise TypeError("compare a Truth with 'is'; it can be unknown")

    @classmethod
    def of(cls, value: bool) -> Truth:
        """Convert a plain bool."""
        if type(value) is not bool:
            raise TypeError("Truth.of needs a bool")
        return cls.TRUE if value else cls.FALSE

    def negate(self) -> Truth:
        """Swap true and false; unknown stays unknown."""
        if self is Truth.UNKNOWN:
            return self
        return Truth.of(self is Truth.FALSE)


def all_true(truths: Iterable[Truth]) -> Truth:
    """False if any is false, else unknown if any is unknown, else true."""
    seen = set(truths)
    if Truth.FALSE in seen:
        return Truth.FALSE
    return Truth.UNKNOWN if Truth.UNKNOWN in seen else Truth.TRUE


def any_true(truths: Iterable[Truth]) -> Truth:
    """True if any is true, else unknown if any is unknown, else false."""
    return all_true(truth.negate() for truth in truths).negate()


class Unknown(Enum):
    """The type of ``UNKNOWN``, which marks a fact nobody recorded."""

    UNKNOWN = "unknown"

    def __bool__(self) -> bool:
        raise TypeError("compare with 'is UNKNOWN'; it isn't false")

    def __repr__(self) -> str:
        return "UNKNOWN"


UNKNOWN = Unknown.UNKNOWN

FactValue: TypeAlias = "str | bool | int"


class FactKind(str, Enum):
    """What a recorded value is."""

    CATEGORY = "category"
    YES_NO = "yes_no"
    WHOLE_NUMBER = "whole_number"


class TimeReference(str, Enum):
    """When a recorded value must hold."""

    #: During all the work that the amount pays for.
    SERVICE = "service"
    #: For the calendar year as a whole.
    INCOME_YEAR = "income_year"
    #: On 31 December of the income year.
    DECEMBER_31 = "december_31"


@dataclass(frozen=True)
class FactSpec:
    """One fact: what it records, its values, its time and its readers."""

    name: str
    meaning: str
    kind: FactKind
    purposes: tuple[str, ...]
    families: tuple[str, ...]
    time_reference: TimeReference = TimeReference.SERVICE
    values: Mapping[str, str] = field(default_factory=dict, hash=False)
    unit: str | None = None
    minimum: int | None = None
    maximum: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "values", MappingProxyType(dict(self.values)))

    def check(self, value: object) -> FactValue:
        """Return a recorded value, or raise if it's outside the set."""
        if self.kind is FactKind.CATEGORY:
            valid = type(value) is str and value in self.values
        elif self.kind is FactKind.YES_NO:
            valid = type(value) is bool
        else:
            valid = (
                type(value) is int and self.minimum <= value <= self.maximum
            )
        if not valid:
            raise FactValueError(f"{self.name}: {value!r} isn't a value of it")
        return value

    def domain(self) -> tuple[FactValue, ...]:
        """Every value, for a category or a yes/no fact."""
        if self.kind is FactKind.CATEGORY:
            return tuple(self.values)
        if self.kind is FactKind.YES_NO:
            return (True, False)
        raise FactValueError(f"{self.name} is a number, not a short list")


_FEDERAL = "federal_retirement_service"
_STATE_LOCAL = "section_218_and_mandatory_state_local"
_ELECTION = "election_work"
_NONPROFIT = "nonprofit_service"
_CLERGY = "clergy_religious_service"
_ORDER = "religious_order_vow_of_poverty"
_CHURCH = "electing_church_employee_service"
_STUDENT = "student_service"
_NURSE = "student_nurse_service"
_CLUB = "college_club_domestic_service"
_FAMILY = "family_service"
_DOMESTIC = "domestic_service"
_CASUAL = "casual_service"
_FARM = "agricultural_service"
_FOREIGN_FARM = "foreign_agricultural_service"
_SHARE_FARM = "agricultural_share_service"
_FISHING = "fishing_crew_share_service"
_NEWSPAPER = "newspaper_service"
_COMMUNIST = "communist_organization_service"
_CRAFT = "foreign_vessel_aircraft_service"
_GUAM = "guam_philippines_temporary_service"
_VISA_FJ = "nonresident_alien_service"
_VISA_M = "nonresident_alien_vocational_service"
_VISA_Q = "nonresident_alien_cultural_exchange_service"
_FOREIGN_GOVERNMENT = "foreign_government_service"
_INTERNATIONAL = "international_organization_service"
_RAILROAD = "railroad_service"
_TRIBAL = "tribal_council_service"
_HOMEWORK = "statutory_homeworker_service"
_TIPS = "tips_service"
_TERRITORIES = "state_local_territorial_service"
_SE_EMPLOYEE = "self_employment_employee_definition"
_SE_BASE = "self_employment_base_definition"
_SE_SECT = "self_employment_church_sect_exemption"
_SE_ALIEN = "self_employment_nonresident_alien"
_SE_OFFICE = "self_employment_public_office"
_SE_RAILROAD = "self_employment_railroad_service"
_MIXED = "included_and_excluded_service"
_FISHING_RIGHTS = "self_employment_treaty_fishing"


def _category(
    name: str,
    meaning: str,
    values: Mapping[str, str],
    purposes: tuple[str, ...],
    families: tuple[str, ...],
    when: TimeReference = TimeReference.SERVICE,
) -> FactSpec:
    return FactSpec(
        name=name,
        meaning=meaning,
        kind=FactKind.CATEGORY,
        purposes=purposes,
        families=families,
        time_reference=when,
        values=values,
    )


def _yes_no(
    name: str,
    meaning: str,
    purposes: tuple[str, ...],
    families: tuple[str, ...],
    when: TimeReference = TimeReference.SERVICE,
) -> FactSpec:
    return FactSpec(
        name=name,
        meaning=meaning,
        kind=FactKind.YES_NO,
        purposes=purposes,
        families=families,
        time_reference=when,
    )


def _number(
    name: str,
    meaning: str,
    unit: str,
    maximum: int,
    purposes: tuple[str, ...],
    families: tuple[str, ...],
    when: TimeReference,
) -> FactSpec:
    return FactSpec(
        name=name,
        meaning=meaning,
        kind=FactKind.WHOLE_NUMBER,
        purposes=purposes,
        families=families,
        time_reference=when,
        unit=unit,
        minimum=0,
        maximum=maximum,
    )


_POSTAL_CODES = (
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI "
    "MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT "
    "VA WA WV WI WY PR VI GU AS MP"
).split()

_WORKER_FACTS = (
    _number(
        "age",
        "The worker's age in completed years at the end of the income year.",
        "years",
        130,
        ("age",),
        (_FAMILY, _DOMESTIC, _FISHING, _NEWSPAPER, _SE_EMPLOYEE),
        TimeReference.DECEMBER_31,
    ),
    _category(
        "citizenship",
        "Whether the worker is a citizen of the United States.",
        {
            "us_citizen": "A citizen of the United States.",
            "not_us_citizen": "Not a citizen of the United States.",
        },
        ("citizenship",),
        (
            _ORDER,
            _CRAFT,
            _FOREIGN_GOVERNMENT,
            _INTERNATIONAL,
            _SE_EMPLOYEE,
            _SE_ALIEN,
        ),
    ),
    _category(
        "nonresident_alien_status",
        "Whether the worker is a nonresident alien individual for the year. "
        "Record the general status even for a resident of a U.S. territory: "
        "country_of_residence carries that separately.",
        {
            "nonresident_alien": "Neither a citizen nor a resident alien.",
            "not_nonresident_alien": "A citizen or a resident alien.",
        },
        ("nonresident_alien_status", "residence_period"),
        (_CLERGY, _ORDER, _VISA_FJ, _VISA_M, _VISA_Q, _SE_ALIEN),
        TimeReference.INCOME_YEAR,
    ),
    _category(
        "country_of_residence",
        "Where the worker is a resident, which can differ from where the "
        "worker is temporarily present. 411(b) treats a resident of the "
        "Northern Mariana Islands like one of Guam from 1987.",
        {
            "united_states": "One of the 50 States or D.C.",
            "puerto_rico": "Puerto Rico.",
            "virgin_islands": "The U.S. Virgin Islands.",
            "guam": "Guam.",
            "american_samoa": "American Samoa.",
            "northern_mariana_islands": "The Northern Mariana Islands.",
            "philippines": "The Republic of the Philippines.",
            "other_country": "Any other country.",
        },
        ("country_of_residence", "residence_period"),
        (_CLERGY, _GUAM, _SE_ALIEN),
    ),
    _category(
        "state_of_residence",
        "The State, D.C. or territory where the worker lives. It decides no "
        "case; a prior's cell may use it.",
        {code: f"Postal code {code}." for code in _POSTAL_CODES}
        | {"abroad": "Outside all of these."},
        ("state_of_residence",),
        (),
        TimeReference.INCOME_YEAR,
    ),
    _category(
        "visa_status",
        "The nonimmigrant class in which the worker is temporarily present "
        "when the work is done, by the subparagraph of the law and not by "
        "the visa's label. Leave it unknown for a vocational student "
        "admitted before June 1982 and still present, if the record "
        "doesn't say which class that was.",
        {
            "f1": "The student of 8 U.S.C. 1101(a)(15)(F): (F)(i), and from 2 "
            "November 2002 the border commuter of (F)(iii). To 31 May 1982 "
            "it held vocational students too.",
            "j1": "The exchange visitor of (J).",
            "m1": "The vocational student of (M), which begins on 1 June "
            "1982: (M)(i), and from 2 November 2002 the border commuter of "
            "(M)(iii).",
            "q1": "The participant in a cultural exchange program of (Q), "
            "which begins on 1 October 1991. From 30 October 1998 to 30 "
            "September 2008 it held the trainee of (Q)(ii)(I) too.",
            "h2": "Admitted under 8 U.S.C. 1101(a)(15)(H)(ii).",
            "other_nonimmigrant": "Any other class, the spouse or child of "
            "one of those included.",
            "not_nonimmigrant": "A citizen, an immigrant, or a person "
            "present in no nonimmigrant class.",
        },
        ("visa_status",),
        (_GUAM, _VISA_FJ, _VISA_M, _VISA_Q),
    ),
    _yes_no(
        "visa_purpose_service",
        "The work is authorized and carries out the purpose for which the "
        "visa class admitted the worker. For class Q: work in the United "
        "States in the cultural exchange program, for the employer through "
        "which the worker obtained the status or, for a trainee of "
        "(Q)(ii)(I), in the approved program.",
        ("statutory_student_service", "assignment"),
        (_VISA_FJ, _VISA_M, _VISA_Q),
    ),
    _category(
        "temporary_farm_admission",
        "Whether the worker is a foreign worker admitted temporarily for "
        "farm work, and this work is in connection with that admission.",
        {
            "title_v_contract": "Under a contract made in accordance with "
            "title V of the Agricultural Act of 1949. Record it even if the "
            "next value holds too.",
            "temporary_admission": "Lawfully admitted on a temporary basis "
            "to perform agricultural labor.",
            "neither": "Neither of these.",
        },
        ("nonresident_alien_status",),
        (_FOREIGN_FARM,),
    ),
    _category(
        "social_security_agreement_coverage",
        "What an agreement between the United States and another country "
        "under 42 U.S.C. 433, in effect at the time, does with this work.",
        {
            "foreign_laws_only": "The worker is subject only to the other "
            "country's social security laws.",
            "united_states_coverage": "The agreement designates the work as "
            "employment or as equivalent to it, or makes the net earnings "
            "self-employment income.",
            "none": "No agreement does either.",
        },
        (
            "social_security_agreement_coverage",
            "clergy_or_religious_exemption",
        ),
        (_CLERGY, _ORDER, _SE_ALIEN),
    ),
    _category(
        "enrollment",
        "The worker's enrollment at a school, college or university, a "
        "nurses' training school included.",
        {
            "regularly_attending": "Enrolled and regularly attending classes.",
            "enrolled_not_attending": "Enrolled, but not regularly attending "
            "classes.",
            "not_enrolled": "Not enrolled.",
        },
        ("enrollment",),
        (_CLUB, _STUDENT, _NURSE),
    ),
)

_JOB_FACTS = (
    _category(
        "employee_status",
        "Whether the work is done as an employee within 42 U.S.C. 410(j): "
        "an officer of a corporation, a common-law employee or a worker in "
        "one of its four occupational groups. No other provision that "
        "treats somebody as an employee or as not one changes it: the "
        "contracts of 26 U.S.C. 3508, service in the uniformed services or "
        "the Peace Corps and coverage agreements have facts of their own.",
        {
            "employee": "As an employee, common-law or statutory.",
            "not_employee": "Not as an employee. An elected council member "
            "or another officer whom nobody directs is one example.",
        },
        ("employee_self_or_mixed",),
        (_FAMILY, _NEWSPAPER, _SE_EMPLOYEE),
    ),
    _yes_no(
        "common_law_employee",
        "The worker is an employee under the usual common-law rules.",
        ("employee_self_or_mixed",),
        (_HOMEWORK,),
    ),
    _yes_no(
        "statutory_homeworker",
        "A home worker in the occupational group of 410(j)(3)(C), under a "
        "contract that contemplates substantially all the work done "
        "personally, with no substantial investment in facilities other "
        "than transport, in a continuing relationship.",
        ("occupation",),
        (_HOMEWORK,),
    ),
    _category(
        "mixed_work_in_job",
        "Whether the job combined work that the law excludes from employment "
        "with work that it doesn't, for the same employer, and the split in "
        "each pay period of at most 31 days (410(b)). It decides nothing "
        "while unknown: every other recorded fact holds for all the work, "
        "and the result says that it rests on that. If the job is mixed, a "
        "fact that differs between the two kinds of work stays unknown.",
        {
            "one_kind": "All the work is excluded, or none of it is.",
            "covered_half_or_more": "In every pay period, work that isn't "
            "excluded fills at least half.",
            "excluded_more_than_half": "In every pay period, excluded work "
            "fills more than half.",
            "with_railroad_work": "Mixed, and 410(a)(9) excludes some of the "
            "work as railroad service.",
            "split_not_recorded": "Mixed, but the split in each pay period "
            "isn't recorded, or it varies between the first two splits.",
            "no_pay_period_of_31_days": "Mixed, and the employer ordinarily "
            "pays for longer than 31 days at a time or for no regular "
            "period, so 410(b) says nothing.",
        },
        ("assignment", "month_or_exposure"),
        (_CASUAL, _DOMESTIC, _FARM, _HOMEWORK, _MIXED),
    ),
    _category(
        "work_setting",
        "Whether the work is in the course of the employer's trade or "
        "business and, if not, what kind of private work it is. Domestic "
        "work in the employer's home is never employer_business, even if it "
        "also serves the business.",
        {
            "employer_business": "In the course of the employer's trade or "
            "business.",
            "private_home_domestic": "Domestic work in the employer's "
            "private home, not on a farm operated for profit.",
            "farm_home_domestic": "Domestic work in the employer's private "
            "home on a farm operated for profit.",
            "farm_nonbusiness": "Other work outside the employer's trade or "
            "business, on a farm operated for profit.",
            "other_nonbusiness": "Any other work outside the employer's "
            "trade or business.",
        },
        ("casual_service", "domestic_service", "family_service"),
        (_CASUAL, _DOMESTIC, _FARM, _FAMILY),
    ),
    _category(
        "incorporation",
        "Whether the employer is a corporation. It describes the employer, "
        "not a self-employed person's own business.",
        {
            "corporation": "A corporation.",
            "not_corporation": "Not a corporation.",
        },
        ("incorporation",),
        (_CASUAL, _FAMILY, _FISHING),
    ),
    _category(
        "place_of_work",
        "Where the work is done.",
        {
            "united_states": "The 50 States, D.C., Puerto Rico, the Virgin "
            "Islands or American Samoa.",
            "guam": "Guam, which is part of the United States here.",
            "northern_mariana_islands": "The Northern Mariana Islands: part "
            "of the United States here from 1987 and outside it before "
            "(section 606(b) of the Covenant).",
            "outside_united_states": "Anywhere else.",
        },
        ("place_of_work",),
        (_ORDER, _GUAM, _FOREIGN_GOVERNMENT, _INTERNATIONAL, _SE_EMPLOYEE),
    ),
    _category(
        "craft_service",
        "Whether the worker is employed on and in connection with a vessel "
        "or aircraft, and whether it's American.",
        {
            "foreign_craft_outside": "On and in connection with a craft that "
            "isn't American, when it's outside the United States. The same "
            "employment's work inside the United States is included.",
            "foreign_craft_inside_only": "On a craft that isn't American, "
            "never when it's outside the United States.",
            "american_craft": "On an American vessel or aircraft.",
            "none": "Not on a vessel or aircraft.",
        },
        ("assignment", "place_of_work"),
        (_CRAFT, _ORDER),
    ),
    _yes_no(
        "american_employer",
        "The employer is an American employer under 410(e).",
        ("american_employer",),
        (_CRAFT,),
    ),
    _category(
        "pay_form",
        "The medium of the pay. Pay partly in cash and partly in kind is two "
        "components.",
        {
            "cash": "Cash.",
            "cash_equivalent_transfer": "A noncash transfer for farm work "
            "that is economically a cash payment, over which the employee "
            "didn't obtain dominion and control.",
            "noncash": "Any other medium: lodging, food, clothing or goods.",
        },
        (
            "cash_remuneration",
            "noncash_transfer_cash_equivalence",
            "noncash_transfer_dominion_control",
        ),
        (_CASUAL, _DOMESTIC, _FARM, _HOMEWORK, _TIPS),
    ),
    _yes_no(
        "tip_income",
        "The pay is tips, which customers or guests give and the employer "
        "doesn't pay.",
        ("cash_remuneration",),
        (_CASUAL, _DOMESTIC, _FARM, _HOMEWORK, _NONPROFIT, _TIPS),
    ),
    _category(
        "cash_equivalent_transfer_date",
        "When a noncash transfer for farm work that is economically a cash "
        "payment was made. It isn't the date of the work. SSA Ruling 95-3P "
        "took effect on 7 August 1995, and before it such a transfer didn't "
        "count as cash (POMS RS 01402.020 A). Only 1995 needs it.",
        {
            "before_1995_08_07": "Before 7 August 1995.",
            "from_1995_08_07": "On or after 7 August 1995.",
            "no_such_transfer": "The pay isn't such a transfer.",
        },
        ("remuneration_paid_date",),
        (_FARM,),
        TimeReference.INCOME_YEAR,
    ),
    _category(
        "agricultural_service",
        "Whether the work is agricultural labor under 410(f).",
        {
            "seasonal_hand_harvest": "Hand harvest work paid by the piece in "
            "an operation customarily paid that way in the region, by a "
            "worker who commutes daily from a permanent residence and worked "
            "in agriculture under 13 weeks in the year before.",
            "other_agricultural_labor": "Other agricultural labor.",
            "none": "Not agricultural labor.",
        },
        ("agricultural_service",),
        (_FARM, _FOREIGN_FARM),
    ),
    _number(
        "days_of_agricultural_work",
        "Days in the year on which the worker did farm work for this "
        "employer for cash pay computed on a time basis.",
        "days",
        366,
        ("days_of_agricultural_work",),
        (_FARM,),
        TimeReference.INCOME_YEAR,
    ),
    _number(
        "farm_employer_payroll_cents",
        "What this employer spent on agricultural labor in the year, for "
        "all its workers, this one included. It counts cash and other pay.",
        "cents",
        MAXIMUM_CENTS,
        ("employer_annual_payroll",),
        (_FARM,),
        TimeReference.INCOME_YEAR,
    ),
    _yes_no(
        "domestic_principal_occupation",
        "Domestic work is the worker's principal occupation.",
        ("occupation",),
        (_DOMESTIC,),
    ),
    _category(
        "family_relationship",
        "The worker's relationship to the employer. For a partnership, the "
        "relationship to every partner. Step, foster and adoptive "
        "relationships count.",
        {
            "child": "The employer's son or daughter.",
            "spouse": "The employer's spouse.",
            "parent": "The employer's father or mother.",
            "none": "None of these, or not to every partner.",
        },
        ("family_relationship", "family_service"),
        (_FAMILY, _FISHING),
    ),
    _yes_no(
        "parent_care_exception",
        "A parent does domestic work in the home of a son or daughter who "
        "is widowed, or divorced and not remarried, or whose spouse at home "
        "can't care for the child because of a condition, and a child at "
        "home is under 18 or needs an adult's care, for the periods that "
        "410(a)(3)(B) states.",
        ("family_service",),
        (_FAMILY,),
    ),
    _yes_no(
        "agricultural_share_arrangement",
        "The worker produces commodities on the owner's or tenant's land, "
        "they divide the commodities or proceeds, and the worker's share "
        "depends on the amount produced (410(a)(16)).",
        ("agricultural_share_arrangement",),
        (_SHARE_FARM, _SE_EMPLOYEE),
    ),
    _category(
        "fishing_catch_share_arrangement",
        "Whether the pay is a share of a boat's catch under 410(a)(20).",
        {
            "meets_former_test": "A share that depends on the catch, a crew "
            "normally under 10, and no other pay, in cash or in kind. It "
            "meets the current test too.",
            "meets_former_test_only": "Such a share and crew, and no other "
            "cash pay, but other pay in kind, such as goods or lodging. The "
            'former test barred "any cash remuneration" and the current one '
            'bars "any additional compensation". 26 U.S.C. 3121(b)(20)(A) '
            "still bars cash alone, so for the tax the share stays "
            "self-employment income.",
            "meets_current_test_only": "It meets the test as amended in "
            "1996, but not the former one: the worker gets up to $100 a trip "
            "for extra duties on the statute's terms, or the crew counts as "
            "under 10 only by its average over four quarters. It has no "
            "other pay in kind.",
            "none": "It meets neither test.",
        },
        (
            "fishing_catch_share_arrangement",
            "fishing_crew_size",
            "fishing_additional_cash_conditions",
        ),
        (_FISHING, _SE_EMPLOYEE),
    ),
    _category(
        "fishing_rights_income",
        "Whether 26 U.S.C. 7873 exempts the income from tax: a tribe "
        "member's income from an activity related to the tribe's recognized "
        "fishing rights, or pay for work in it for another member or a "
        "qualified Indian entity.",
        {
            "exempt": "All of it is exempt on those terms.",
            "exempt_but_for_de_minimis": "All but a de minimis amount is, "
            "and 7873(c)(2) then exempts the rest too.",
            "none": "Neither.",
        },
        (
            "tribal_fishing_rights_income",
            "tribal_fishing_qualified_entity",
            "tribal_fishing_member_activity",
            "tribal_membership",
        ),
        (_FISHING_RIGHTS,),
    ),
    _yes_no(
        "payor_treated_as_fica",
        "The payor treated the pay as subject to FICA tax when it was paid.",
        ("historical_fica_treatment",),
        (_FISHING,),
    ),
    _category(
        "newspaper_service_arrangement",
        "Work delivering or selling newspapers or magazines.",
        {
            "delivery": "Delivers or distributes newspapers or shopping "
            "news, not to a point for further delivery.",
            "fixed_price_vendor": "Sells newspapers or magazines to the "
            "final buyer at a fixed price and keeps the excess over the "
            "amount charged to the vendor.",
            "none": "Neither.",
        },
        ("newspaper_service_arrangement",),
        (_FAMILY, _NEWSPAPER, _SE_EMPLOYEE),
    ),
    _yes_no(
        "direct_seller_contract",
        "Every term of 26 U.S.C. 3508(b)(2) with (A)(i) or (ii) holds. The "
        "worker is in the business of selling consumer products, or "
        "soliciting their sale, in the home or otherwise than in a permanent "
        "retail establishment, or to a buyer on a buy-sell, "
        "deposit-commission or similar basis for resale there. Substantially "
        "all the pay for it is directly related to sales or other output "
        "and not to hours worked. A written contract says that the worker "
        "won't be treated as an employee for federal tax purposes. Record "
        "it for a seller of newspapers or magazines too. It isn't settled "
        "whether those were consumer products before 1996: record True if "
        "the other terms hold.",
        ("direct_seller_contract",),
        (_FAMILY, _NEWSPAPER, _SE_EMPLOYEE),
    ),
    _yes_no(
        "newspaper_distributor_contract",
        "Every term of 26 U.S.C. 3508(b)(2) with (A)(iii) holds. The worker "
        "is in the business of delivering or distributing newspapers or "
        "shopping news, services directly related to that included. "
        "Substantially all the pay for it is directly related to sales or "
        "other output and not to hours worked. A written contract says that "
        "the worker won't be treated as an employee for federal tax "
        "purposes.",
        ("direct_seller_contract",),
        (_FAMILY, _NEWSPAPER, _SE_EMPLOYEE),
    ),
    _yes_no(
        "real_estate_agent_contract",
        "Every term of 26 U.S.C. 3508(b)(1) holds. The worker is a licensed "
        "real estate agent. Substantially all the pay for the work as one is "
        "directly related to sales or other output and not to hours worked. "
        "A written contract says that the worker won't be treated as an "
        "employee for federal tax purposes.",
        ("occupation", "direct_seller_contract"),
        (_FAMILY, _NEWSPAPER, _SE_EMPLOYEE),
    ),
    _category(
        "communist_organization_registration",
        "Whether the employer is registered, or under a final order to "
        "register, as a Communist organization.",
        {
            "in_every_service_quarter": "During part of every calendar "
            "quarter in which the work is done.",
            "in_service_year_only": "During part of the year, but of no "
            "calendar quarter in which the work is done.",
            "none": "At no time in the year.",
        },
        ("communist_organization_registration",),
        (_COMMUNIST,),
    ),
    _yes_no(
        "railroad_covered_service",
        "The work is as an employee or employee representative as defined "
        "in 26 U.S.C. 3231.",
        ("railroad_covered_service",),
        (_RAILROAD, _SE_RAILROAD),
    ),
    _yes_no(
        "railroad_covered_employer",
        "The employer, the one who pays, is an employer as defined in 26 "
        "U.S.C. 3231(a). It decides no case.",
        ("railroad_covered_employer",),
        (),
    ),
    _category(
        "industry",
        "The employer's broad industry. It decides no case; it's evidence "
        "that an exclusion does or doesn't apply.",
        {
            "agriculture": "Crop and livestock farms and farm services.",
            "forestry": "Forestry and logging.",
            "fishing": "Fishing, hunting and trapping.",
            "mining": "Mining, oil and gas.",
            "construction": "Construction.",
            "manufacturing": "Manufacturing, except newspapers.",
            "newspaper_publishing": "Newspaper publishing and printing.",
            "railroads": "Railroads and railway express service.",
            "water_transportation": "Water transportation.",
            "air_transportation": "Air transportation.",
            "other_transportation": "Trucking, transit, pipelines and "
            "warehousing.",
            "communications_utilities": "Communications and utilities.",
            "wholesale_trade": "Wholesale trade.",
            "retail_trade": "Retail trade, restaurants included.",
            "finance_real_estate": "Finance, insurance and real estate.",
            "business_repair_services": "Business and repair services.",
            "private_households": "Private households.",
            "other_personal_services": "Hotels and other personal services.",
            "entertainment": "Entertainment and recreation.",
            "health": "Hospitals and other health services.",
            "schools": "Elementary and secondary schools.",
            "colleges": "Colleges and universities.",
            "other_education": "Libraries and other education services.",
            "religious_organizations": "Religious organizations.",
            "welfare_membership": "Welfare services and nonprofit "
            "membership organizations.",
            "other_professional_services": "Legal, engineering and other "
            "professional services.",
            "public_administration": "Public administration.",
            "armed_forces": "The armed forces.",
        },
        ("industry",),
        (),
    ),
    _category(
        "occupation",
        "The worker's broad occupation. It decides no case; it's evidence "
        "that an exclusion does or doesn't apply, and a prior's cell may "
        "use it.",
        {
            "clergy": "Clergy.",
            "other_religious_worker": "Other religious workers.",
            "school_teacher": "Elementary and secondary school teachers.",
            "college_teacher": "College and university teachers.",
            "physician_dentist": "Physicians and dentists.",
            "nurse": "Nurses, student nurses included.",
            "other_professional": "Other professional and technical workers.",
            "public_official": "Officials and administrators in public "
            "administration.",
            "other_manager": "Other managers and administrators.",
            "news_vendor": "Newspaper carriers and vendors.",
            "other_sales": "Other sales workers.",
            "clerical": "Clerical workers.",
            "craft": "Craft workers and supervisors.",
            "operative": "Machine and transport operatives.",
            "sailor_deckhand": "Sailors and deckhands.",
            "fisher": "Fishers and oyster workers.",
            "farm_operator": "Farmers and farm managers.",
            "farm_laborer": "Farm laborers and supervisors.",
            "other_laborer": "Other laborers.",
            "private_household_worker": "Private household workers.",
            "police_officer": "Police and sheriffs.",
            "firefighter": "Firefighters.",
            "other_service_worker": "Other service workers.",
            "armed_forces": "Members of the armed forces.",
        },
        ("occupation",),
        (),
    ),
)

_GOVERNMENT_FACTS = (
    _category(
        "government_level",
        "Which government the work is done for, or that the employer isn't "
        "a government. An instrumentality wholly owned by a government "
        "counts as that government. It says nothing about the worker's "
        "status as an employee.",
        {
            "private": "No government and no international organization: a "
            "business, a household, a church or another nonprofit.",
            "federal": "The United States or an instrumentality of it. A "
            "National Guard technician who elected to stay in a State's "
            "retirement system is the State's employee \"for the purposes of "
            'this chapter" (418(b)(5)): record state.',
            "state": "One of the 50 States, Puerto Rico or the Virgin "
            "Islands. D.C. has its own value.",
            "local": "A political subdivision of one of those.",
            "state_or_local": "One of the last two, the record not saying "
            "which.",
            "district_of_columbia": "The District of Columbia.",
            "guam": "Guam or a political subdivision of it.",
            "american_samoa": "American Samoa or a political subdivision.",
            "northern_mariana_islands": "The Northern Mariana Islands or a "
            "political subdivision. The State and local rules' reach to it "
            "is unverified, so those conditions stay unknown.",
            "tribal": "An Indian tribal government.",
            "foreign_government": "A foreign government or an "
            "instrumentality of one.",
            "international_organization": "An international organization.",
        },
        ("government_level",),
        (
            _FEDERAL,
            _STATE_LOCAL,
            _TERRITORIES,
            _ELECTION,
            _STUDENT,
            _SE_EMPLOYEE,
            _SE_OFFICE,
        ),
    ),
    _category(
        "federal_service_kind",
        "The kind of federal work. Record the first of these that describes "
        "it.",
        {
            "uniformed_active_duty": "A member of a uniformed service on "
            "active duty, active duty for training included, other than on "
            "leave without pay and other than service creditable under the "
            "railroad retirement law. The amount is basic pay alone. The "
            "convention follows 409(d), which counts nothing else as wages.",
            "uniformed_inactive_training": "Such a member on inactive duty "
            "training, with the same railroad exception. The amount is the "
            "compensation that 409(d)(2) names.",
            "other_uniformed": "Any other service in a uniformed service: "
            "leave without pay from active duty, and service creditable "
            "under the railroad retirement law, included. So is any pay for "
            "such service that 409(d) doesn't name, an allowance for one.",
            "peace_corps_volunteer": "A volunteer or volunteer leader within "
            "the meaning of the Peace Corps Act (410(o)). The amount is one "
            "that 409(e) names, and the government level is federal.",
            "retired_judge": "A retired justice or judge serving under 28 "
            "U.S.C. 294 and paid under 28 U.S.C. 371(b).",
            "penal_inmate": "An inmate's work in a federal penal "
            "institution.",
            "hospital_student": "A student-employee under 5 U.S.C. 5351(2): "
            "a student nurse, dietitian, physical therapist or occupational "
            "therapist assigned or attached to a hospital, clinic, or "
            "medical or dental laboratory that a federal agency operates, or "
            "another student there primarily for training whom the head of "
            "the agency designated with approval. A medical or dental "
            "intern or resident isn't one.",
            "temporary_emergency": "Temporary work in a fire, storm, "
            "earthquake, flood or similar emergency.",
            "army_corps_student_aide": "A student aide in an Army Corps of "
            "Engineers laboratory under a 10 U.S.C. 2360 contract.",
            "president_or_congress": "President, Vice President, or Member, "
            "Delegate or Resident Commissioner of or to the Congress.",
            "executive_or_judicial_office": "A position that 410(a)(5)(C), "
            "(D) or (E) names: Executive Schedule, noncareer senior service, "
            "certain White House posts, or a justice, judge, magistrate or "
            "bankruptcy judge.",
            "legislative_employee": "The legislative branch, other than a "
            "Member, Delegate or Resident Commissioner.",
            "instrumentality_exempt_1410": "An instrumentality exempt by "
            "specific statutory reference to former section 1410 of the tax "
            "code.",
            "home_loan_bank_taxes_paid": "A Federal home loan bank, after "
            "1966, for a person still employed by one on 1 January 1973, "
            "with the taxes paid under former law by the deadline.",
            "instrumentality_exempt_1950": "Another instrumentality exempt "
            "from former section 1410 on 31 December 1950 and with its own "
            "retirement system that covers the work, and not one that former "
            "410(a)(6)(B) excepts.",
            "other_civilian": "Any other federal work, or work that isn't "
            "federal.",
        },
        ("federal_service", "occupation", "active_us_military_service"),
        (_FEDERAL,),
    ),
    _category(
        "federal_retirement_coverage",
        "The federal retirement system that covers this work. Cases for "
        "work before 1984 read it.",
        {
            "established_by_law": "A system established by a law of the "
            "United States, the Civil Service Retirement System included.",
            "other_system": "Another system, other than the Tennessee Valley "
            "Authority's, because of which the worker isn't under the Civil "
            "Service Retirement System.",
            "tennessee_valley_authority": "The Tennessee Valley Authority's "
            "own system, not one established by a law.",
            "none": "None.",
        },
        ("federal_retirement_system",),
        (_FEDERAL,),
    ),
    _category(
        "federal_pre1984_link",
        "How this work, from 1984, relates to federal work before 1984. "
        "Record the first of these that holds.",
        {
            "annuitant_with_offset_waiver": "A reemployed annuitant whose "
            "agency has an approved waiver of the annuity offset under the "
            "Federal Employees Pay Comparability Act, in work that the "
            "January 1983 law would exclude.",
            "continuous_since_1983": "Work that the January 1983 law would "
            "exclude, performed continuously since 31 December 1983 under "
            "410(a)(5)(B)(i).",
            "annuitant": "Work that the January 1983 law would exclude, by a "
            "person who receives a civil service annuity or benefits under "
            "another federal employee system.",
            "first_hired_after_1983": "First hired by the federal government "
            "after 1983.",
            "none": "None of these.",
        },
        (
            "federal_service",
            "federal_hire_date",
            "continuous_federal_service",
            "federal_retirement_system",
        ),
        (_FEDERAL,),
    ),
    _yes_no(
        "fers_or_fsps_election",
        "The work is on or after the effective date of the worker's election "
        "to join the Federal Employees' Retirement System or the Foreign "
        "Service Pension System, under a provision that 410(a)(5)(H) names.",
        ("federal_retirement_system",),
        (_FEDERAL,),
    ),
    _yes_no(
        "earlier_official_service",
        "On or before the date of this work, the worker did work that "
        "410(a)(5)(C)-(H) describes, on or after 10 November 1988.",
        ("federal_service",),
        (_FEDERAL,),
    ),
    _yes_no(
        "transferred_under_section_3582",
        "The worker moved to the international organization under 5 U.S.C. "
        "3582 from federal work that was employment, with a right to "
        "reemployment.",
        ("federal_service",),
        (_INTERNATIONAL,),
    ),
    _yes_no(
        "civil_service_system_required",
        "A law requires this nonprofit employee to be under the Civil "
        "Service Retirement System for this work.",
        ("federal_retirement_system",),
        (_NONPROFIT,),
    ),
    _category(
        "section_218_coverage",
        "Whether a Section 218 agreement covers this very work for old-age, "
        "survivors and disability insurance, after everything that the "
        "agreement leaves out. An agreement for Medicare alone doesn't "
        "count. For an election worker it takes the year's pay into "
        "account. election_worker_agreement_term records the agreement's "
        "terms, and this fact isn't inferred from them.",
        {
            "covered": "An agreement in effect covers this work.",
            "not_covered": "None does.",
        },
        ("section_218_position", "section_218_group"),
        (_STATE_LOCAL, _ELECTION, _STUDENT, _SE_EMPLOYEE, _SE_OFFICE),
    ),
    _category(
        "election_worker_agreement_term",
        "Which election workers a Section 218 agreement includes in this "
        "worker's group. It's a term of the agreement for the group, and "
        "says nothing about this worker's pay. If the agreement leaves the "
        "work out for a reason other than its rule for election workers, "
        "record none.",
        {
            "no_exclusion": "All of them, whatever they're paid.",
            "statutory_amount": "All except those paid less than the "
            "statutory amount of 418(c)(8).",
            "lower_amount": "All except those paid less than a lower amount "
            "that the agreement states, for a year or for a quarter.",
            "none": "None: no agreement in effect includes the group's "
            "election workers at any pay.",
        },
        ("section_218_position",),
        (_ELECTION,),
    ),
    _category(
        "public_retirement_system_participation",
        "Whether the worker is a member of a qualified retirement system "
        "that this State or local employer maintains, alone or with others. "
        "For a federal worker whom 418(b)(5) can count as a State's, it's "
        "the State's system. A survey's pension question doesn't settle "
        "whether a system is qualified.",
        {
            "qualified_member": "A member when the work is done.",
            "not_qualified_member": "Not a member of any such system.",
        },
        ("public_retirement_system_participation",),
        (_STATE_LOCAL, _ELECTION),
    ),
    _yes_no(
        "covered_transportation_service",
        "Covered transportation service under 410(k).",
        ("industry",),
        (_STATE_LOCAL,),
    ),
    _yes_no(
        "election_work",
        "The worker is an election official or election worker.",
        ("election_work",),
        (_STATE_LOCAL, _ELECTION),
    ),
    _category(
        "state_local_service_kind",
        "Whether State or local work is of a kind that mandatory coverage "
        "leaves out.",
        {
            "unemployment_relief": "Work to relieve the worker from "
            "unemployment.",
            "patient_or_inmate": "Work in a hospital, home or other "
            "institution by a patient or inmate.",
            "temporary_emergency": "Temporary work in a fire, storm, snow, "
            "earthquake, flood or similar emergency.",
            "other": "None of these, or work that isn't for a State or a "
            "local government.",
        },
        ("assignment",),
        (_STATE_LOCAL,),
    ),
    _yes_no(
        "public_office_fee_basis",
        "The position is paid solely on a fee basis.",
        ("public_office_fee_basis",),
        (_STATE_LOCAL, _SE_EMPLOYEE, _SE_OFFICE),
    ),
    _yes_no(
        "public_office_functions",
        "The income is for performing the functions of a public office.",
        ("public_office_functions",),
        (_SE_OFFICE,),
    ),
    _yes_no(
        "public_office_1968_exemption_election",
        "The worker made the irrevocable 1968 election under Public Law "
        "90-248 section 122(c)(2), and it applies to these fees.",
        ("public_office_1968_exemption_election",),
        (_SE_OFFICE,),
    ),
    _category(
        "tribal_council_service",
        "Work on an Indian tribal council, in that capacity, for the tribal "
        "government.",
        {
            "member": "As a member of the council.",
            "head": "As the head of the council, not a member.",
            "none": "Neither.",
        },
        ("tribal_council_service",),
        (_TRIBAL,),
    ),
    _yes_no(
        "tribal_federal_recognition",
        "The tribe is federally recognized.",
        ("tribal_federal_recognition",),
        (_TRIBAL,),
    ),
    _category(
        "tribal_coverage_agreement",
        "What a section 418a agreement does with this council work.",
        {
            "in_effect": "The work is on or after the effective date of an "
            "agreement in effect.",
            "names_prior_period": "The work is before the effective date, "
            "and the agreement names its period at the tribe's request.",
            "none": "No agreement reaches it.",
        },
        ("tribal_coverage_agreement",),
        (_TRIBAL,),
    ),
    _yes_no(
        "tribal_taxes_timely_paid",
        "Amounts equal to the FICA taxes were paid on time and in good "
        "faith on this council work, and not refunded.",
        ("historical_fica_treatment",),
        (_TRIBAL,),
    ),
    _category(
        "foreign_government_service",
        "Work for a foreign government.",
        {
            "direct": "An employee of the foreign government itself, "
            "consular and nondiplomatic staff included.",
            "qualifying_instrumentality": "An employee of an instrumentality "
            "it wholly owns, in work like that of U.S. government employees "
            "abroad, with a certified equivalent foreign exemption.",
            "other_instrumentality": "An employee of an instrumentality that "
            "fails one of those conditions.",
            "none": "None of these.",
        },
        ("foreign_government_service",),
        (_FOREIGN_GOVERNMENT, _SE_EMPLOYEE),
    ),
    _category(
        "international_organization_service",
        "Work for an international organization.",
        {
            "designated": "A public international organization designated "
            "under the International Organizations Immunities Act, the "
            "designation in effect and its conditions met.",
            "not_designated": "Another international organization.",
            "none": "Neither.",
        },
        ("international_organization_service",),
        (_INTERNATIONAL, _SE_EMPLOYEE),
    ),
)

_RELIGIOUS_AND_NONPROFIT_FACTS = (
    _category(
        "ministerial_service",
        "Whether the work is a ministry.",
        {
            "government_chaplain": "Work as a chaplain employed by the "
            "United States, a State or local government, D.C., a foreign "
            "government or an instrumentality of one.",
            "minister": "A duly ordained, commissioned or licensed minister "
            "exercising the ministry.",
            "order_duties": "Duties that a religious order requires of its "
            "member.",
            "christian_science_practitioner": "The practice of a Christian "
            "Science practitioner.",
            "none": "None of these.",
        },
        ("ministerial_service",),
        (_CLERGY, _NONPROFIT, _SE_EMPLOYEE),
    ),
    _category(
        "religious_order_service",
        "The work of a member of a religious order.",
        {
            "vowed_active": "Duties the order requires, by a member under a "
            "vow of poverty who does the usual tasks of an active member and "
            "isn't considered retired.",
            "vowed_not_active": "Duties the order requires, by another "
            "member under a vow of poverty.",
            "unvowed": "Duties the order requires, by a member under no vow "
            "of poverty.",
            "third_party": "Ordinary employment for a third party, outside "
            "the duties the order requires.",
            "none": "Not work of a member of a religious order.",
        },
        ("religious_order_service", "religious_vow_of_poverty"),
        (_CLERGY, _NONPROFIT, _ORDER),
    ),
    _category(
        "order_coverage_election",
        "Whether an election under 26 U.S.C. 3121(r), by the order or by "
        "its autonomous subdivision, covers the period.",
        {
            "in_effect": "It covers the period and, for a quarter before it "
            "was filed, the member meets the statute's conditions.",
            "retroactive_condition_failed": "It covers the period only for a "
            "quarter before it was filed, and the worker wasn't a member "
            "then or wasn't living on the first day of the filing quarter.",
            "none": "No election is in effect for the period.",
        },
        ("clergy_or_religious_exemption",),
        (_ORDER, _NONPROFIT),
    ),
    _category(
        "minister_exemption_1402e",
        "Whether an exemption under 26 U.S.C. 1402(e) is in effect.",
        {
            "in_effect": "An exemption is in effect for the ministry.",
            "none": "None is.",
        },
        ("clergy_or_religious_exemption",),
        (_CLERGY,),
        TimeReference.INCOME_YEAR,
    ),
    _yes_no(
        "canada_ministry_certificate",
        "The worker filed a certificate under Public Law 103-296 section "
        "306 that is in effect for the year, and the ministry was performed "
        "in Canada when no agreement with Canada was in effect.",
        ("clergy_or_religious_exemption",),
        (_CLERGY,),
        TimeReference.INCOME_YEAR,
    ),
    _yes_no(
        "sect_exemption_1402g",
        "A religious-sect exemption under 26 U.S.C. 1402(g) is in effect. "
        "42 U.S.C. 402(v) then lets no benefit rest on the worker's pay of "
        "the year.",
        ("clergy_or_religious_exemption",),
        (_SE_SECT,),
        TimeReference.INCOME_YEAR,
    ),
    _category(
        "electing_church_service",
        "Work for a church, or an organization that a church controls, "
        "whose election under 26 U.S.C. 3121(w) is in effect for the work.",
        {
            "electing_church": "Work for it that is neither of the next two.",
            "electing_church_ministry": "Work for it as a minister or on the "
            "duties of a religious order.",
            "unrelated_business": "Work for it in an unrelated trade or "
            "business.",
            "none": "No such election is in effect for the work.",
        },
        ("church_employee_service", "church_employer_election"),
        (_CHURCH, _NONPROFIT, _SE_EMPLOYEE, _SE_SECT),
    ),
    _category(
        "employer_exempt_status",
        "The provision that exempts the employer from income tax.",
        {
            "section_501c3": "Described in 501(c)(3) and exempt under "
            "501(a).",
            "section_401a_trust": "A trust described in 401(a) and exempt "
            "under 501(a).",
            "other_501a": "Another organization exempt under 501(a).",
            "section_521_cooperative": "A farmers' cooperative exempt under "
            "521.",
            "not_exempt": "Exempt under neither 501 nor 521.",
        },
        ("nonprofit_organization", "employer_tax_exempt_status"),
        (_NONPROFIT,),
    ),
    _category(
        "nonprofit_coverage_waiver",
        "Before 1984, the certificate that waives a 501(c)(3) "
        "organization's exemption for this work. The certificate's terms "
        "are those of the registry's nonprofit cases. None of them reaches "
        "every employee: nonprofit_employee_concurrence says whom.",
        {
            "actual_certificate": "A filed certificate is in effect for the "
            "work.",
            "deemed_certificate": "A certificate deemed filed because the "
            "organization paid the taxes is in effect for the work, and "
            "neither of the next two values holds. Under 3121(k)(4) it runs "
            "from the quarter in which the period of payments began, which "
            "can be long before 1973 if the period lasted until the end of "
            "September 1973. Whom it reaches is for "
            "nonprofit_employee_concurrence to say.",
            "deemed_certificate_inapplicable": "3121(k)(4)(C) takes this "
            "worker's pay out of a certificate that is deemed filed under "
            "3121(k)(4) and otherwise reaches the worker. The pay was "
            "received before 1 July 1977. Its taxes were unpaid on 20 "
            "December 1977, or paid after 19 October 1976 and before that "
            "day. And one of two things holds: the period for which the "
            "organization paid the taxes ended before 1 October 1976, and "
            "the pay came after it; or the worker was hired after the filing "
            "quarter, and the organization paid the taxes in that period for "
            "nobody hired after it. The value also holds pay before 1 July "
            "1977 whose taxes the organization got back after 8 September "
            "1976.",
            "deemed_later_hires_partly_paid": "The second of those two "
            "things holds only in part: the organization paid the taxes for "
            "some of the workers hired after the filing quarter and not for "
            "this one, or for this one in other quarters only. The rest is "
            "as in the value before, and the period hadn't ended before 1 "
            "October 1976 when the pay came.",
            "deemed_prior_refunded_period": "A certificate is deemed filed "
            "under 3121(k)(5), and the work falls before the period it "
            "covers, with the taxes refunded before 9 September 1976.",
            "none": "None is in effect for the work.",
        },
        ("nonprofit_coverage_waiver",),
        (_NONPROFIT,),
    ),
    _category(
        "nonprofit_employee_concurrence",
        "Whether the certificate, filed or deemed filed, reaches this "
        "employee for this work. The day from which the certificate counts "
        "plays no part in it.",
        {
            "reached": "One of these holds. The employee is on the list "
            "filed with the certificate; for a deemed certificate that list "
            "holds everybody for whom the organization paid the taxes in the "
            "paid period, even for one quarter and even if they were "
            "refunded. Or on a supplement filed by the end of the month "
            "after the filing quarter. Or on a later supplement filed within "
            "24 months after that quarter, for work from the first day of "
            "the quarter in which the supplement was filed. Or hired, or "
            "hired again, after the filing quarter, for work from that day. "
            "Or joined the group that the certificate is for after that "
            "quarter. Or counted as listed because of a request under "
            "section 403(b) of the Social Security Amendments of 1954, or as "
            "hired later under Public Law 86-778 section 105(b)(5).",
            "not_reached": "None of them holds for this work. The employee "
            "was hired, or in the group, by the end of the filing quarter.",
        },
        ("nonprofit_employee_concurrence",),
        (_NONPROFIT,),
    ),
    _category(
        "nonprofit_coverage_request",
        "A timely request, with the taxes paid on the statute's terms, that "
        "brings this nonprofit work into coverage. Each belongs to its own "
        "kind of certificate.",
        {
            "section_312c": "Under Public Law 95-216 section 312(c), for "
            "pay that 3121(k)(4)(C) takes out of a deemed certificate.",
            "section_3": "Under Public Law 94-563 section 3, for work before "
            "a certificate deemed filed under 3121(k)(5).",
            "section_105b": "Under Public Law 86-778 section 105(b), as "
            "amended by Public Law 89-97 section 316(c), for a person whom "
            "an actual certificate doesn't reach and whom the organization "
            "didn't employ on the filing date, for pay before the filing "
            "quarter.",
            "none": "None of these.",
        },
        ("historical_fica_treatment", "nonprofit_employee_concurrence"),
        (_NONPROFIT,),
    ),
)

_SCHOOL_AND_BUSINESS_FACTS = (
    _category(
        "employer_school_nexus",
        "Whether the employer is the school where the worker is a student.",
        {
            "own_school": "The school, college or university where the "
            "worker is enrolled.",
            "own_school_auxiliary": "An organization described in 26 U.S.C. "
            "509(a)(3) that meets both tests of 410(a)(10)(B). It's "
            "organized, and has at all times since been operated, "
            "exclusively for the benefit of that school, to perform its "
            "functions or to carry out its purposes. And it's operated, "
            "supervised or controlled by the school or in connection with "
            "it.",
            "none": "Neither: an organization that fails one of those tests "
            "included.",
        },
        ("employer_school_nexus",),
        (_STUDENT,),
    ),
    _yes_no(
        "statutory_student_service",
        "The work is done as a student.",
        ("statutory_student_service",),
        (_STUDENT,),
    ),
    _yes_no(
        "student_criteria_from_2024",
        "The worker and the period of work meet every criterion of POMS RS "
        "01901.720 C.2 and C.3, which applies from 15 August 2024: at least "
        "a half-time load, no career employee, no retirement plan, no "
        "medical resident or postdoctoral fellow, and work in the periods "
        "of attendance.",
        ("statutory_student_service", "enrollment"),
        (_STUDENT,),
    ),
    _category(
        "student_nurse_service",
        "Work as a student nurse for a hospital or a nurses' training "
        "school, while a student of a State-approved training school.",
        {
            "training_incidental": "Part-time, incidental to the training "
            "and for nominal pay.",
            "beyond_training": "Not all of these.",
            "none": "Not such work.",
        },
        ("occupation", "employer_school_nexus"),
        (_NURSE,),
    ),
    _category(
        "college_club_service",
        "Domestic work for a local college club, or a local chapter of a "
        "college fraternity or sorority.",
        {
            "local_club_or_chapter": "A club whose members are mostly "
            "students of the college or persons directly connected with it, "
            "such as its faculty, or a chapter whose members are mostly "
            "students of the college. It's neither of the next two.",
            "commercial_club": "A club or chapter engaged in a commercial "
            "enterprise.",
            "alumni_club": "An alumni club or chapter.",
            "none": "None of these.",
        },
        ("domestic_service", "employer_school_nexus"),
        (_CLUB,),
    ),
    _category(
        "trade_or_business",
        "What the amount is derived from, for net earnings under 411(a).",
        {
            "own_business": "A trade or business that the worker carries on, "
            "or income that 411(a)(5) treats as the worker's.",
            "partnership": "The worker's distributive share, or a guaranteed "
            "payment, from a partnership's trade or business.",
            "neither": "Neither.",
        },
        (
            "trade_or_business",
            "partnership_status",
            "community_property_income",
        ),
        (_SE_BASE,),
    ),
)

#: The closed list of facts, by name.
FACTS: Mapping[str, FactSpec] = MappingProxyType(
    {
        spec.name: spec
        for spec in (
            *_WORKER_FACTS,
            *_JOB_FACTS,
            *_GOVERNMENT_FACTS,
            *_RELIGIOUS_AND_NONPROFIT_FACTS,
            *_SCHOOL_AND_BUSINESS_FACTS,
        )
    }
)

_FROM_RECORD = "The component record carries it."
_NET_EARNINGS = (
    "It shapes the amount of net earnings, which is an input here, or a "
    "self-employment family outside steps 1 to 8."
)

#: Field purposes that no fact refines, each with the reason.
PURPOSES_WITHOUT_A_FACT: Mapping[str, str] = MappingProxyType(
    {
        "amount": f"{_FROM_RECORD} See amount_cents.",
        "job_identifier": f"{_FROM_RECORD} See component_id.",
        "reporting_unit": f"{_FROM_RECORD} See "
        "all_counted_pay_of_one_employer.",
        "services_performed_date": f"{_FROM_RECORD} See job_months.",
        "taxable_year": f"{_FROM_RECORD} See income_year.",
        "taxable_year_start": f"{_FROM_RECORD} See income_year.",
        "remuneration_in_self_employment": f"{_FROM_RECORD} See "
        "remuneration_type.",
        "interview_and_role_attachment": "It links a record to a person "
        "before a component exists.",
        "retirement_payment": "A pension or other payment on account of "
        "retirement isn't a component of labor earnings.",
        "clergy_retirement_benefit": "A payment on account of retirement "
        "isn't a component of labor earnings.",
        "benefit_entitlement_date": "Only the earnings test reads it.",
        "benefit_type": "Only the earnings test reads it.",
        "early_retirement_age_year": "Only the earnings test reads it.",
        "royalties": "Only the earnings test reads it.",
        "copyright_or_patent_date": "Only the earnings test reads it.",
        "copyright_or_patent_personal_effort": "Only the earnings test "
        "reads it.",
        "historical_earnings_posting": "It concerns SSA's record of past "
        "earnings, not whether the law covers them.",
        **{
            name: _NET_EARNINGS
            for name in (
                "clergy_remuneration",
                "self_employment_optional_method_election",
                "material_participation",
                "conservation_reserve_payment",
                "insurance_sales_termination_payment",
                "congregation_predominantly_us_citizens",
                "business_operator_spouse",
                "joint_business_distributive_shares",
                "substantially_all_business_management_and_control",
                "agent_or_employee_participation",
                "rental_arrangement_requires_material_participation",
                "rental_income",
                "real_estate_dealer_status",
                "services_to_occupants",
                "dividend_or_interest_income",
                "securities_dealer_status",
                "property_disposition_type",
                "net_operating_loss_deduction",
                "foreign_earned_income_exclusion",
                "possession_income_exclusion",
                "health_insurance_deduction",
                "partner_death_date",
                "partnership_taxable_year",
                "qualified_joint_venture_election",
                "joint_return",
                "partner_no_services",
                "partner_no_other_obligation",
                "partner_capital_paid",
            )
        },
    }
)


def fact_spec(name: str) -> FactSpec:
    """Return a fact's specification; an unlisted name is an error."""
    if type(name) is not str or name not in FACTS:
        raise UnknownFactError(f"not a listed fact: {name!r}")
    return FACTS[name]


class RemunerationType(str, Enum):
    """The two types a component can have when it reaches the classifier."""

    WAGE = "wage"
    SELF_EMPLOYMENT = "self_employment"


def _remuneration_type(value: object) -> RemunerationType:
    if value == "mixed":
        raise UnsplitComponentError(
            "split a mixed component into its wage and self-employment parts"
        )
    if isinstance(value, str) and value in {t.value for t in RemunerationType}:
        return RemunerationType(value)
    raise UnknownRemunerationTypeError(
        f"remuneration type must be wage or self_employment: {value!r}"
    )


def check_income_year(value: object) -> int:
    """Return an income year from 1968 to 2026, or raise."""
    if (
        type(value) is not int
        or not FIRST_INCOME_YEAR <= value <= LAST_INCOME_YEAR
    ):
        raise IncomeYearError(
            f"income year must be an integer from {FIRST_INCOME_YEAR} to "
            f"{LAST_INCOME_YEAR}: {value!r}"
        )
    return value


@dataclass(frozen=True, order=True)
class ServiceSpan:
    """An unbroken run of days, both ends included."""

    first_day: date
    last_day: date

    def __post_init__(self) -> None:
        if self.first_day > self.last_day:
            raise ComponentError("a service span ends before it starts")


@dataclass(frozen=True, kw_only=True)
class EarningsComponent:
    """One job's pay for one income year, with what is known about it.

    See the module docstring for how each field must be recorded. Wages
    can't be negative; a self-employment loss can. For domestic work,
    ``amount_cents`` is the pay after any rounding under 409(c), and
    ``all_counted_pay_of_one_employer`` says that the amount is all the pay
    that a pay limit adds up.
    """

    component_id: str
    income_year: int
    remuneration_type: RemunerationType
    amount_cents: int
    all_counted_pay_of_one_employer: bool | Unknown
    job_months: tuple[int, ...] | Unknown
    facts: Mapping[str, FactValue | Unknown] = field(hash=False)

    def __post_init__(self) -> None:
        if type(self.component_id) is not str or not self.component_id.strip():
            raise ComponentError("component_id must be nonempty text")
        check_income_year(self.income_year)
        kind = _remuneration_type(self.remuneration_type)
        object.__setattr__(self, "remuneration_type", kind)
        if (
            type(self.amount_cents) is not int
            or abs(self.amount_cents) > MAXIMUM_CENTS
        ):
            raise ComponentError("amount_cents must be a 64-bit integer")
        if self.amount_cents < 0 and kind is RemunerationType.WAGE:
            raise ComponentError("a wage can't be negative")
        whole = self.all_counted_pay_of_one_employer
        if whole is not UNKNOWN and type(whole) is not bool:
            raise ComponentError(
                "all_counted_pay_of_one_employer must be a bool or UNKNOWN"
            )
        if self.job_months is not UNKNOWN:
            object.__setattr__(self, "job_months", _months(self.job_months))
        if not isinstance(self.facts, Mapping):
            raise ComponentError("facts must be a mapping")
        for name in self.facts:
            fact_spec(name)
        object.__setattr__(
            self,
            "facts",
            MappingProxyType(
                {
                    name: self._checked(spec)
                    for name, spec in sorted(FACTS.items())
                }
            ),
        )

    def _checked(self, spec: FactSpec) -> FactValue | Unknown:
        value = self.facts.get(spec.name, UNKNOWN)
        return value if value is UNKNOWN else spec.check(value)

    def fact(self, name: str) -> FactValue | Unknown:
        """The recorded value of a listed fact, or ``UNKNOWN``."""
        return self.facts[fact_spec(name).name]

    def with_facts(
        self, changes: Mapping[str, FactValue | Unknown]
    ) -> EarningsComponent:
        """A copy with these facts replaced; the rest stay as they are."""
        return replace(self, facts={**self.facts, **changes})

    def month_spans(self) -> tuple[ServiceSpan, ...]:
        """Each recorded month of the work, or none if nobody recorded them."""
        if self.job_months is UNKNOWN:
            return ()
        year = self.income_year
        return tuple(
            ServiceSpan(
                date(year, month, 1),
                date(year, month, monthrange(year, month)[1]),
            )
            for month in self.job_months
        )

    def service_spans(self) -> tuple[ServiceSpan, ...]:
        """The days on which the work can have been done, in order.

        Known months give one span for each unbroken run of them. Unknown
        months give the whole year.
        """
        months = (
            range(1, 13) if self.job_months is UNKNOWN else self.job_months
        )
        runs: list[list[int]] = []
        for month in months:
            if runs and runs[-1][1] == month - 1:
                runs[-1][1] = month
            else:
                runs.append([month, month])
        year = self.income_year
        return tuple(
            ServiceSpan(
                date(year, first, 1),
                date(year, last, monthrange(year, last)[1]),
            )
            for first, last in runs
        )


def _months(value: object) -> tuple[int, ...]:
    if isinstance(value, (str, bytes)) or not isinstance(value, Iterable):
        raise ComponentError("job_months must be a set of months or UNKNOWN")
    months = tuple(value)
    if (
        not months
        or any(type(m) is not int or not 1 <= m <= 12 for m in months)
        or len(set(months)) != len(months)
    ):
        raise ComponentError("job_months must be distinct months from 1 to 12")
    return tuple(sorted(months))


@dataclass(frozen=True)
class Exclusion:
    """One exclusion of steps 1 to 7 and the families that state it."""

    exclusion_id: str
    step: int
    families: tuple[str, ...]
    clause: str
    summary: str


#: Every exclusion of steps 1 to 7, in the order that sets which reason
#: comes first. The order never changes a status. A family can state two:
#: ``domestic_service`` holds a cash limit and a rule for workers under 18.
#: ``foreign_agreement`` reads one case of the self-employment rows for
#: nonresident aliens, and ``fishing_rights_pay`` the self-employment row for
#: tribal fishing. The registry states neither for wages, and 433(c)(1)(B)(i)
#: and 409(a)(18) apply the same tests to them.
EXCLUSIONS: Mapping[str, Exclusion] = MappingProxyType(
    {
        row[0]: Exclusion(*row)
        for row in (
            (
                "federal",
                1,
                (_FEDERAL,),
                "42 U.S.C. 410(a)(5)-(6)",
                "Federal employees outside coverage",
            ),
            (
                "state_local",
                1,
                (_STATE_LOCAL,),
                "42 U.S.C. 410(a)(7)",
                "State and local employees outside coverage",
            ),
            (
                "dc_territories",
                1,
                (_TERRITORIES,),
                "42 U.S.C. 410(a)(7)(C)-(E)",
                "D.C. and territorial government employees",
            ),
            (
                "tribal_council",
                1,
                (_TRIBAL,),
                "42 U.S.C. 410(a)(22)",
                "Tribal council members",
            ),
            (
                "railroad",
                1,
                (_RAILROAD,),
                "42 U.S.C. 410(a)(9)",
                "Railroad employees",
            ),
            (
                "foreign_government",
                1,
                (_FOREIGN_GOVERNMENT,),
                "42 U.S.C. 410(a)(11)-(12)",
                "Employees of foreign governments",
            ),
            (
                "international_organization",
                1,
                (_INTERNATIONAL,),
                "42 U.S.C. 410(a)(15)",
                "Employees of international organizations",
            ),
            (
                "nonprofit_before_1984",
                1,
                (_NONPROFIT,),
                "former 42 U.S.C. 410(a)(8)(B)",
                "Nonprofit employees before 1984",
            ),
            (
                "ministers_and_orders",
                2,
                (_CLERGY, _ORDER),
                "42 U.S.C. 410(a)(8)(A)",
                "Ministers and members of religious orders",
            ),
            (
                "electing_churches",
                2,
                (_CHURCH,),
                "42 U.S.C. 410(a)(8)(B)",
                "Employees of electing churches",
            ),
            (
                "college_clubs",
                3,
                (_CLUB,),
                "42 U.S.C. 410(a)(2)",
                "Students' domestic work for college clubs",
            ),
            (
                "students",
                3,
                (_STUDENT,),
                "42 U.S.C. 410(a)(10)",
                "Students working for their school",
            ),
            (
                "student_nurses",
                3,
                (_NURSE,),
                "42 U.S.C. 410(a)(13)",
                "Student nurses",
            ),
            (
                "family_employment",
                4,
                (_FAMILY,),
                "42 U.S.C. 410(a)(3)",
                "Work for a parent, spouse or child",
            ),
            (
                "domestic_under_18",
                4,
                (_DOMESTIC,),
                "42 U.S.C. 410(a)(21)",
                "Domestic workers under 18",
            ),
            (
                "foreign_farm_workers",
                5,
                (_FOREIGN_FARM,),
                "42 U.S.C. 410(a)(1)",
                "Foreign farm workers admitted temporarily",
            ),
            (
                "share_farmers",
                5,
                (_SHARE_FARM,),
                "42 U.S.C. 410(a)(16)",
                "Share farmers",
            ),
            (
                "fishing_crews",
                5,
                (_FISHING,),
                "42 U.S.C. 410(a)(20)",
                "Fishing crews paid a share of the catch",
            ),
            (
                "newspaper_sellers",
                5,
                (_NEWSPAPER,),
                "42 U.S.C. 410(a)(14)",
                "Newspaper carriers under 18 and vendors",
            ),
            (
                "communist_organizations",
                5,
                (_COMMUNIST,),
                "former 42 U.S.C. 410(a)(17)",
                "Employees of registered Communist organizations",
            ),
            (
                "foreign_craft",
                6,
                (_CRAFT,),
                "42 U.S.C. 410(a)(4)",
                "Work on foreign ships and aircraft",
            ),
            (
                "philippine_workers_in_guam",
                6,
                (_GUAM,),
                "42 U.S.C. 410(a)(18)",
                "Philippine residents temporarily in Guam",
            ),
            (
                "student_exchange_visas",
                6,
                (_VISA_FJ, _VISA_M, _VISA_Q),
                "42 U.S.C. 410(a)(19)",
                "Workers in F, J, M or Q status",
            ),
            (
                "foreign_agreement",
                6,
                (_SE_ALIEN,),
                "42 U.S.C. 433(c)(1)(B)(i)",
                "Pay under another country's system alone",
            ),
            (
                "domestic_pay",
                7,
                (_DOMESTIC,),
                "42 U.S.C. 409(a)(6)(B)",
                "Domestic pay below the limit",
            ),
            (
                "casual_pay",
                7,
                (_CASUAL,),
                "42 U.S.C. 409(a)(6)(C)",
                "Nonbusiness pay below the limit",
            ),
            (
                "farm_pay",
                7,
                (_FARM,),
                "42 U.S.C. 409(a)(7)(B)",
                "Farm pay below the limit",
            ),
            (
                "homework_pay",
                7,
                (_HOMEWORK,),
                "42 U.S.C. 409(a)(8)",
                "Home workers' pay below the limit",
            ),
            (
                "tips_pay",
                7,
                (_TIPS,),
                "42 U.S.C. 409(a)(10)",
                "Tips below the limit",
            ),
            (
                "fishing_rights_pay",
                7,
                (_FISHING_RIGHTS,),
                "42 U.S.C. 409(a)(18)",
                "Exempt pay from tribal fishing rights",
            ),
            (
                "nonprofit_pay",
                7,
                (_NONPROFIT,),
                "42 U.S.C. 409(a)(14)",
                "Nonprofit pay below the limit",
            ),
            (
                "election_pay",
                7,
                (_ELECTION,),
                "42 U.S.C. 410(a)(7)(F), 418(c)(8)",
                "Election workers' pay below the limit",
            ),
        )
    }
)


def _exclusion_id(value: object) -> str:
    if type(value) is not str or value not in EXCLUSIONS:
        raise UnknownExclusionError(f"not a listed exclusion: {value!r}")
    return value


class CoverageStatus(str, Enum):
    """The four statuses a component's probability is divided among."""

    COVERED_WAGE = "covered_wage"
    COVERED_SELF_EMPLOYMENT = "covered_self_employment"
    NONCOVERED = "noncovered"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True, kw_only=True)
class StatusNumerators:
    """Four nonnegative integers over 2**20 that sum to it exactly."""

    covered_wage: int
    covered_self_employment: int
    noncovered: int
    unresolved: int

    def __post_init__(self) -> None:
        parts = tuple(getattr(self, s.value) for s in CoverageStatus)
        if any(type(n) is not int or n < 0 for n in parts):
            raise ResultError("a numerator must be a nonnegative integer")
        if sum(parts) != PROBABILITY_DENOMINATOR:
            raise ResultError("the four numerators must sum to 2**20")

    @classmethod
    def certain(cls, status: CoverageStatus) -> StatusNumerators:
        """All of the probability on one status."""
        return cls(
            **{
                s.value: PROBABILITY_DENOMINATOR
                * (s is CoverageStatus(status))
                for s in CoverageStatus
            }
        )

    @classmethod
    def from_prior(cls, noncovered_numerator: int) -> StatusNumerators:
        """A wage that is noncovered with this probability, else covered."""
        if type(noncovered_numerator) is not int:
            raise ResultError("a numerator must be a nonnegative integer")
        return cls(
            covered_wage=PROBABILITY_DENOMINATOR - noncovered_numerator,
            covered_self_employment=0,
            noncovered=noncovered_numerator,
            unresolved=0,
        )

    def of(self, status: CoverageStatus) -> int:
        """The numerator of one status."""
        return getattr(self, CoverageStatus(status).value)


class ReasonCode(str, Enum):
    """Why a component has its status, or why it has none.

    The codes in ``UNRESOLVED_REASONS`` say what keeps a component open.
    """

    #: No exclusion applies, so the wage is covered.
    NO_EXCLUSION_APPLIES = "no_exclusion_applies"
    #: A case of the law puts the work in coverage.
    COVERAGE_ESTABLISHED = "coverage_established"
    #: An exclusion applies.
    EXCLUSION_ESTABLISHED = "exclusion_established"
    #: The pay isn't wages, but the law covers it as self-employment.
    COVERED_AS_SELF_EMPLOYMENT = "covered_as_self_employment"
    #: The year's pay meets, or is below, a pay limit.
    PAY_LIMIT_MET = "pay_limit_met"
    PAY_LIMIT_NOT_MET = "pay_limit_not_met"
    #: The negligible rule treats a rare exclusion as not applying.
    EXCLUSION_NEGLIGIBLE = "exclusion_negligible"
    #: A sourced prior divided the probability.
    PRIOR_APPLIED = "prior_applied"
    #: Step 8 would cover the pay that a prior counts as excluded. A prior
    #: says that such pay isn't wages and no more, so its share stays open.
    PRIOR_SHARE_OPEN = "prior_share_open"
    #: A fact that decides the status isn't recorded.
    FACT_MISSING = "fact_missing"
    #: Two recorded facts can't both be true, so neither settles anything.
    FACTS_CONTRADICT = "facts_contradict"
    #: The facts make an exclusion unlikely but don't rule it out.
    EXCLUSION_NOT_RULED_OUT = "exclusion_not_ruled_out"
    #: The rule registry leaves the question of law open.
    LAW_OPEN = "law_open"
    #: The registry has no rule for the family and date.
    RULE_MISSING = "rule_missing"
    #: A case's words can't be expressed with the listed facts.
    CASE_NOT_EXPRESSED = "case_not_expressed"
    #: The status turns on a prior, and no prior fits the component.
    NO_PRIOR_FITS = "no_prior_fits"
    #: The prior's source doesn't say whether it includes an exclusion.
    PRIOR_SCOPE_NOT_STATED = "prior_scope_not_stated"
    #: The facts rule out an exclusion that the prior's share includes, so
    #: the share is too large for this component.
    PRIOR_INCLUDES_RULED_OUT = "prior_includes_ruled_out"
    #: Two rules of the year disagree, and the months don't choose one.
    MIDYEAR_RULES_DISAGREE = "midyear_rules_disagree"
    #: It isn't known that the amount is all of one employer's counted pay.
    EMPLOYER_PAY_INCOMPLETE = "employer_pay_incomplete"
    #: Annual pay doesn't show whether each quarter meets its limit.
    QUARTERLY_PAY_UNKNOWN = "quarterly_pay_unknown"
    #: The job mixes covered and excluded work, and 410(b) doesn't settle it:
    #: the split varies or isn't recorded, or 410(b) doesn't apply.
    MIXED_WORK = "mixed_work"
    #: The record doesn't say whether the job mixed two kinds of work. The
    #: status, or the sure amount, reads every fact as true of all the work.
    MIX_OF_WORK_NOT_RECORDED = "mix_of_work_not_recorded"
    #: The acts part on whether the pay earns credit and whether it's taxed.
    #: ``credit_and_tax`` says how.
    CREDIT_AND_TAX_PART = "credit_and_tax_part"
    #: The pay isn't wages, and it isn't known whether it's covered as
    #: self-employment.
    SELF_EMPLOYMENT_FACTS_MISSING = "self_employment_facts_missing"


UNRESOLVED_REASONS = frozenset(
    {
        ReasonCode.FACT_MISSING,
        ReasonCode.FACTS_CONTRADICT,
        ReasonCode.EXCLUSION_NOT_RULED_OUT,
        ReasonCode.LAW_OPEN,
        ReasonCode.RULE_MISSING,
        ReasonCode.CASE_NOT_EXPRESSED,
        ReasonCode.NO_PRIOR_FITS,
        ReasonCode.PRIOR_SCOPE_NOT_STATED,
        ReasonCode.PRIOR_INCLUDES_RULED_OUT,
        ReasonCode.PRIOR_SHARE_OPEN,
        ReasonCode.MIDYEAR_RULES_DISAGREE,
        ReasonCode.EMPLOYER_PAY_INCOMPLETE,
        ReasonCode.QUARTERLY_PAY_UNKNOWN,
        ReasonCode.MIXED_WORK,
        ReasonCode.SELF_EMPLOYMENT_FACTS_MISSING,
    }
)


@dataclass(frozen=True, kw_only=True)
class Reason:
    """One reason code and what it points to.

    ``exclusion_id``, ``rule_id`` and ``case_id`` name the law; ``facts``
    names the facts that decided or are missing; ``clause`` cites the
    statute; ``detail`` is prose for a reader.
    """

    code: ReasonCode
    exclusion_id: str | None = None
    rule_id: str | None = None
    case_id: str | None = None
    facts: tuple[str, ...] = ()
    clause: str | None = None
    detail: str | None = None

    def __post_init__(self) -> None:
        if type(self.code) is not ReasonCode:
            raise ResultError(f"not a reason code: {self.code!r}")
        if self.exclusion_id is not None:
            _exclusion_id(self.exclusion_id)
        if self.case_id is not None and self.rule_id is None:
            raise ResultError("a case needs its rule_id")
        if type(self.facts) is not tuple:
            raise ResultError("facts must be a tuple of names")
        for name in self.facts:
            fact_spec(name)


class CreditAndTax(str, Enum):
    """Where the acts part on the benefit credit and the tax for some pay.

    A status says whether pay earns credit. This says what is known of the
    tax where the two differ. Taxable pay holds what is
    ``TAXED_NOT_CREDITED`` whatever its status is, and nothing covered as
    wages that is ``CREDITED_NOT_TAXED``. Open pay with that second mark can
    turn out to be self-employment, and then it's taxed.

    One known difference has no mark of its own. For pay from 1985, a crew
    member's share of the catch with goods or lodging besides can be wages
    for the credit, while the tax law calls it self-employment income. The
    value ``meets_former_test_only`` of ``fishing_catch_share_arrangement``
    records such pay, and its mark is ``NOT_ESTABLISHED``.

    The tax is the one for old-age, survivors and disability insurance. The
    hospital insurance tax isn't meant: 26 U.S.C. 3121(u) puts that one on
    government pay that is left out of employment here.
    """

    #: Whatever part of the pay is covered as wages earns credit, and no tax
    #: was due on it.
    CREDITED_NOT_TAXED = "credited_not_taxed"
    #: The pay was taxed, and no benefit can rest on it. That holds of all
    #: the pay if none of it is covered, and of its covered part otherwise.
    TAXED_NOT_CREDITED = "taxed_not_credited"
    #: No benefit can rest on the pay. Whether it was taxed isn't said.
    NOT_CREDITED_TAX_NOT_ESTABLISHED = "not_credited_tax_not_established"
    #: None of the marks above applies. Nobody has read the acts for every
    #: kind of work, so it doesn't say that covered pay was taxed.
    NOT_ESTABLISHED = "not_established"


@dataclass(frozen=True, kw_only=True)
class ComponentClassification:
    """A component's four numerators, its reasons and its sure minimum.

    A status is about benefit credit: covered pay is what 42 U.S.C. 409 to
    411 count as wages or as self-employment income. ``credit_and_tax`` has
    no default, so that nobody takes covered pay for taxed pay unseen. A
    reason of the code ``CREDIT_AND_TAX_PART`` cites the acts wherever it
    says more than ``NOT_ESTABLISHED``.

    ``covered_in_any_case_cents`` is the part of an unresolved amount that
    is covered whatever the missing facts are. It's in no numerator.
    """

    component_id: str
    income_year: int
    remuneration_type: RemunerationType
    amount_cents: int
    numerators: StatusNumerators
    reasons: tuple[Reason, ...]
    covered_in_any_case_cents: int
    credit_and_tax: CreditAndTax

    def __post_init__(self) -> None:
        if type(self.component_id) is not str or not self.component_id.strip():
            raise ResultError("component_id must be nonempty text")
        check_income_year(self.income_year)
        if type(self.remuneration_type) is not RemunerationType:
            raise ResultError("remuneration_type must be a RemunerationType")
        if type(self.amount_cents) is not int:
            raise ResultError("amount_cents must be an integer")
        if type(self.numerators) is not StatusNumerators:
            raise ResultError("numerators must be StatusNumerators")
        if (
            type(self.reasons) is not tuple
            or not self.reasons
            or any(type(reason) is not Reason for reason in self.reasons)
        ):
            raise ResultError("a result needs a tuple of reasons")
        if type(self.credit_and_tax) is not CreditAndTax:
            raise ResultError("say what is known of the credit and the tax")
        parts = self.credit_and_tax is not CreditAndTax.NOT_ESTABLISHED
        if parts != any(
            reason.code is ReasonCode.CREDIT_AND_TAX_PART
            for reason in self.reasons
        ):
            raise ResultError("a mark on credit and tax needs its reason")
        if (
            self.credit_and_tax is CreditAndTax.CREDITED_NOT_TAXED
            and self.numerators.noncovered == PROBABILITY_DENOMINATOR
        ):
            raise ResultError("pay that isn't covered earns no credit")
        unresolved = self.numerators.unresolved
        if unresolved and not any(
            reason.code in UNRESOLVED_REASONS for reason in self.reasons
        ):
            raise ResultError("an unresolved result must say what is missing")
        sure = self.covered_in_any_case_cents
        if type(sure) is not int or sure < 0:
            raise ResultError("the sure amount must be a nonnegative integer")
        if sure and (
            unresolved != PROBABILITY_DENOMINATOR or sure >= self.amount_cents
        ):
            raise ResultError(
                "only a wholly unresolved amount has a sure part, and it's "
                "less than the amount"
            )


class RareExclusionReading(str, Enum):
    """How to treat a rare exclusion that no fact rules out."""

    STRICT = "strict"
    NEGLIGIBLE = "negligible"


@dataclass(frozen=True)
class RareExclusionRule:
    """The rule for rare exclusions. It's always the caller's choice.

    ``strict`` leaves the component unresolved. ``negligible`` treats the
    exclusion as not applying if the registry cites a bound on its
    prevalence below ``threshold``, a share between 0 and 1.
    """

    reading: RareExclusionReading
    threshold: Fraction | None

    def __post_init__(self) -> None:
        if type(self.reading) is not RareExclusionReading:
            raise SettingsError("name the reading of rare exclusions")
        if self.reading is RareExclusionReading.STRICT:
            if self.threshold is not None:
                raise SettingsError("the strict reading has no threshold")
        elif type(self.threshold) is not Fraction or not (
            0 < self.threshold < 1
        ):
            raise SettingsError(
                "the negligible reading needs a Fraction between 0 and 1"
            )

    @classmethod
    def strict(cls) -> RareExclusionRule:
        """Leave a component unresolved if an exclusion isn't ruled out."""
        return cls(RareExclusionReading.STRICT, None)

    @classmethod
    def negligible(cls, threshold: Fraction) -> RareExclusionRule:
        """Set aside an exclusion with a cited bound below the threshold."""
        return cls(RareExclusionReading.NEGLIGIBLE, threshold)


class SourceRole(str, Enum):
    """What a source may be used for. A check never supplies a prior."""

    PRIOR = "prior"
    CHECK = "check"


class PriorScope(str, Enum):
    """Whether a prior's noncovered share includes an exclusion."""

    INCLUDED = "included"
    NOT_INCLUDED = "not_included"
    NOT_STATED = "not_stated"


@dataclass(frozen=True, kw_only=True)
class NoncoveragePrior:
    """A sourced probability that a wage in one cell isn't covered.

    ``cell`` gives the recorded facts that a component must have. ``scope``
    gives each named exclusion's standing; any other is ``NOT_STATED``. The
    prior stands in only for the exclusions it includes: every other one
    must be ruled out by the component's own facts.
    """

    prior_id: str
    source_id: str
    role: SourceRole
    first_year: int
    last_year: int
    cell: Mapping[str, FactValue] = field(hash=False)
    noncovered_numerator: int
    scope: Mapping[str, PriorScope] = field(hash=False)

    def __post_init__(self) -> None:
        for name in ("prior_id", "source_id"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise PriorError(f"{name} must be nonempty text")
        if type(self.role) is not SourceRole:
            raise PriorRoleError(f"{self.prior_id}: a prior needs a role")
        if self.role is not SourceRole.PRIOR:
            raise PriorRoleError(
                f"{self.prior_id}: a source marked as a check gives no prior"
            )
        try:
            years = [
                check_income_year(y) for y in (self.first_year, self.last_year)
            ]
        except IncomeYearError as exc:
            raise PriorYearError(f"{self.prior_id}: {exc}") from exc
        if years[0] > years[1]:
            raise PriorYearError(f"{self.prior_id}: its years are reversed")
        if not isinstance(self.cell, Mapping) or not self.cell:
            raise PriorError(f"{self.prior_id}: a prior needs a cell")
        object.__setattr__(
            self,
            "cell",
            MappingProxyType(
                {
                    name: fact_spec(name).check(value)
                    for name, value in self.cell.items()
                }
            ),
        )
        n = self.noncovered_numerator
        if type(n) is not int or not 0 <= n <= PROBABILITY_DENOMINATOR:
            raise PriorError(f"{self.prior_id}: numerator outside 0 to 2**20")
        if not isinstance(self.scope, Mapping) or any(
            type(s) is not PriorScope for s in self.scope.values()
        ):
            raise PriorError(f"{self.prior_id}: scope must map to PriorScope")
        for name in self.scope:
            _exclusion_id(name)
        if PriorScope.INCLUDED not in self.scope.values():
            raise PriorError(f"{self.prior_id}: it includes no exclusion")
        object.__setattr__(self, "scope", MappingProxyType(dict(self.scope)))

    def scope_of(self, exclusion_id: str) -> PriorScope:
        """An exclusion's standing; ``NOT_STATED`` unless named."""
        return self.scope.get(
            _exclusion_id(exclusion_id), PriorScope.NOT_STATED
        )

    def fits(self, component: EarningsComponent) -> bool:
        """Whether the component records every fact of the cell."""
        return all(
            component.fact(name) is not UNKNOWN
            and component.fact(name) == value
            for name, value in self.cell.items()
        )

    def numerator_for(self, income_year: int) -> int:
        """The noncovered numerator; a year outside the prior's is refused."""
        if (
            not self.first_year
            <= check_income_year(income_year)
            <= self.last_year
        ):
            raise PriorYearError(
                f"{self.prior_id} covers {self.first_year} to "
                f"{self.last_year}, not {income_year}"
            )
        return self.noncovered_numerator


@dataclass(frozen=True)
class PriorTable:
    """The priors a run may use. An empty table must be given as such."""

    priors: tuple[NoncoveragePrior, ...]

    def __post_init__(self) -> None:
        if type(self.priors) is not tuple or any(
            type(p) is not NoncoveragePrior for p in self.priors
        ):
            raise PriorError("priors must be a tuple of NoncoveragePrior")
        if len({p.prior_id for p in self.priors}) != len(self.priors):
            raise PriorError("two priors have the same prior_id")
        for i, left in enumerate(self.priors):
            for right in self.priors[i + 1 :]:
                overlap = (
                    left.first_year <= right.last_year
                    and right.first_year <= left.last_year
                )
                shared = left.cell.keys() & right.cell.keys()
                if overlap and all(
                    left.cell[n] == right.cell[n] for n in shared
                ):
                    raise PriorError(
                        f"{left.prior_id} and {right.prior_id} can fit the "
                        "same component"
                    )

    @classmethod
    def empty(cls) -> PriorTable:
        """A table with no prior."""
        return cls(())

    def find(self, component: EarningsComponent) -> NoncoveragePrior | None:
        """The prior that fits the component, or None if no cell does.

        If a cell fits but none of its priors covers the income year, the
        table is being used outside its years, and that's an error.
        """
        fitting = [p for p in self.priors if p.fits(component)]
        year = component.income_year
        for prior in fitting:
            if prior.first_year <= year <= prior.last_year:
                return prior
        if fitting:
            raise PriorYearError(
                f"{', '.join(p.prior_id for p in fitting)}: no years for "
                f"{year}"
            )
        return None


@dataclass(frozen=True)
class ClassifierSettings:
    """The two choices a run must make. Neither has a default."""

    rare_exclusions: RareExclusionRule
    prior_table: PriorTable

    def __post_init__(self) -> None:
        if type(self.rare_exclusions) is not RareExclusionRule:
            raise SettingsError("rare_exclusions must be a RareExclusionRule")
        if type(self.prior_table) is not PriorTable:
            raise SettingsError("prior_table must be a PriorTable")
