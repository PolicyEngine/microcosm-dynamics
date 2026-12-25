"""What a component's facts show about each exclusion of steps 1 to 7.

Two things can settle an exclusion. The rule registry's own cases settle it
when the facts they read are recorded. Beside them, ``EXCLUSION_TABLE``
says what a broader fact shows: an employer that is a State can't be the
worker's father, though no case reads the employer's kind there. Each entry
of the table is a reviewed judgment with its reason, its clause and a
citation to text that the registry's capture directory holds.

An entry gives one of two standings:

* ``ruled_out``: the law's own words and the recorded fact can't both be
  true. The entry names the strongest counterexample tried and says why the
  text excludes it. It also names the values of the exclusion's own facts
  that it denies.
* ``unlikely``: nothing in the captures shows that the two can't both be
  true, and the words describe work that the fact seldom goes with. Most
  entries name a case in which both are true. Two say that no case is known:
  there the captures don't settle whether the two can meet, and the entry
  says what they leave open. The standing rests on what the words describe,
  not on a measured share, and it settles nothing: it only lets a caller's
  rule for rare exclusions look for a cited bound.

A fact that shows neither has no entry, and the exclusion stays ``unknown``.

**Railroad work has no ``ruled_out`` entry.** 42 U.S.C. 410(a)(9) borrows
the definitions of employee and employee representative from 26 U.S.C. 3231.
Under (d) an employee is "in the service of" a railroad employer that may
"supervise and direct" the work, whoever pays for it. Under (c) an employee
representative is an officer or official representative of a labor
organization that is no such employer, or that person's regular assistant.
So not even ``railroad_covered_employer`` recorded as False rules the
exclusion out.

What ``established`` means
--------------------------

An exclusion is established when it takes the pay out of covered wages. It
doesn't mean that the pay isn't covered: a share farmer, a minister or an
adult news vendor can be covered as self-employed. The registry marks some
of those cases ``covered``, so ``_READINGS`` says how each such case reads
for the exclusion alone.

This module compares no pay with a published threshold. Work of a kind that
a pay limit (step 7) doesn't reach rules the limit out, and pay in a medium
that the paragraph excludes establishes it. An amount matters only where a
registry case states one in its own words, as the $150 case for seasonal
hand harvest does. Otherwise the limit is ``unknown`` or ``unlikely``. A
caller that can compare the pay, or follow a deferral to another family,
passes a function as ``settle``; it gets every outcome that this module
leaves open and says how it can read.

Invariants (property tests in ``tests/income_resources``):

* Every exclusion gets exactly one standing, in the order of
  ``EXCLUSIONS``.
* ``established`` and ``ruled_out`` are sound: with some facts unknown, a
  later value never turns one into the other. It leaves the standing as it
  is, or contradicts a recorded fact.
* An entry never outweighs the registry. ``unlikely`` applies only while
  the registry's cases leave the exclusion open and no recorded fact points
  to it.
* Facts that contradict each other settle nothing. If an entry denies a
  value that is also recorded, the standing is ``unknown`` and the finding
  says so.
* Under the strict rule every ``unlikely`` or ``unknown`` exclusion keeps
  the component open. Under the negligible rule only an ``unlikely`` one
  with a cited numeric bound below the threshold may be set aside. The
  registry cites no bound now, so both rules give the same answer.
* Every citation's file has the digest recorded here and holds the quoted
  words.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from fractions import Fraction
from pathlib import Path
from types import MappingProxyType

from populace_dynamics.income_resources.coverage_conditions import (
    OUTSIDE_UNITED_STATES,
    AnyOf,
    Condition,
    Every,
    FactIs,
    InYears,
    Not,
    ReachableOutcome,
    case_truths,
    evaluate,
    family_entry,
    reachable_outcomes,
    row_segments,
)
from populace_dynamics.income_resources.coverage_facts import (
    EXCLUSIONS,
    CoverageContractError,
    EarningsComponent,
    Exclusion,
    FactValue,
    RareExclusionReading,
    RareExclusionRule,
    ServiceSpan,
    SettingsError,
    Truth,
    UnknownExclusionError,
    fact_spec,
)
from populace_dynamics.income_resources.coverage_rules import (
    CAPTURE_DIRECTORY,
    Citation,
    CoverageRegistry,
    CoverageRule,
    NoRuleError,
    OpenRuleError,
    source_text,
)


class ExclusionTableError(CoverageContractError):
    """A malformed table entry, or one whose citation doesn't hold."""


class Standing(str, Enum):
    """What the recorded facts show about one exclusion."""

    ESTABLISHED = "established"
    RULED_OUT = "ruled_out"
    UNLIKELY = "unlikely"
    UNKNOWN = "unknown"


@dataclass(frozen=True, kw_only=True)
class ExclusionEntry:
    """One reviewed judgment: these facts, this standing, for this reason.

    ``when`` is the condition on the facts. ``counterexample`` is, for
    ``ruled_out``, the strongest one tried, and ``why_excluded`` says why
    the text excludes it. For ``unlikely`` it's a case in which the fact and
    the exclusion both hold, or a statement that none is known and why the
    captures don't rule one out. ``denies`` gives the values of the exclusion's
    own facts that a ``ruled_out`` entry says can't hold.
    """

    entry_id: str
    exclusion_id: str
    standing: Standing
    when: Condition
    reason: str
    clause: str
    citations: tuple[Citation, ...]
    counterexample: str
    why_excluded: str | None = None
    denies: Mapping[str, tuple[FactValue, ...]] = field(
        default_factory=dict, hash=False
    )

    def __post_init__(self) -> None:
        if self.exclusion_id not in EXCLUSIONS:
            raise UnknownExclusionError(
                f"not a listed exclusion: {self.exclusion_id!r}"
            )
        texts = (self.entry_id, self.reason, self.clause, self.counterexample)
        if any(type(t) is not str or not t.strip() for t in texts):
            raise ExclusionTableError("an entry needs its words")
        if not isinstance(self.when, Condition):
            raise ExclusionTableError(f"{self.entry_id}: give a condition")
        if not self.citations or any(
            type(c) is not Citation or c.quote is None for c in self.citations
        ):
            raise ExclusionTableError(f"{self.entry_id}: quote a capture")
        if self.standing is Standing.RULED_OUT:
            if not (self.why_excluded or "").strip():
                raise ExclusionTableError(
                    f"{self.entry_id}: say why the text excludes the "
                    "counterexample"
                )
        elif self.standing is Standing.UNLIKELY:
            if self.why_excluded is not None or self.denies:
                raise ExclusionTableError(
                    f"{self.entry_id}: an unlikely entry denies nothing"
                )
        else:
            raise ExclusionTableError(
                f"{self.entry_id}: an entry is ruled_out or unlikely"
            )
        for name, values in self.denies.items():
            for value in values:
                fact_spec(name).check(value)
        object.__setattr__(self, "denies", MappingProxyType(dict(self.denies)))

    def denied_facts(self, component: EarningsComponent) -> tuple[str, ...]:
        """The recorded facts that this entry says can't hold."""
        return tuple(
            name
            for name, values in self.denies.items()
            if component.fact(name) in values
        )


# --- Citations ----------------------------------------------------------

_DIGESTS = {
    "lii_42_409.html": (
        "d37ce452924c0d10f48af5b2c8cbb96d6692c529dc633a927092af90db69107b"
    ),
    "lii_42_410.html": (
        "661681512a6ff124d0af432c54a0f6f1b90b66f956534086c841dc6b8e934e32"
    ),
    "ce1c_poms_rs_01901700.html": (
        "b638339d938cbf5187ae86251debb7ee4fb13fd5b66b6ea893fab2db5d24e9df"
    ),
    "poms_rs_01901120.html": (
        "f1a38bd51fd4856cedf573081ecaefcf681de65ba82b76b053937838f877de23"
    ),
    "poms_rs_01901200.html": (
        "afec731c79bccd9e69440d863c6b76c3079b79eee8da1d58f2a647daa5cc49f5"
    ),
    "poms_rs_01901400.html": (
        "bcd09bd15e01e94ab9d9b46a82c27a3c8e06bd19214350809e0968196ec9252a"
    ),
    "poms_rs_01901520.html": (
        "5d7a5d1a6697cdf8cbf7c9ec60290f034cd4dbfc580fe3611ee0e0f93727a476"
    ),
    "poms_rs_01901540.html": (
        "815e3dd52e2b58cecb666df37cd337c5110d6eca8c4f583188f9edc76f16e12d"
    ),
    "poms_rs_01901600.html": (
        "e8863f3b23419a1ce7b0203a38c0f39e016cb7e71b4e548459b4d03765a4264e"
    ),
    "poms_rs_01901740.html": (
        "fd5012990be30b1d20ba19957d79733c3a3f62119f0c3234d8df951d94bd37d1"
    ),
    "uscode_2024_26_3231_a_d.txt": (
        "19fda8cf823e43c576bdaba0b1f661f6b949679a8b07178811237d96b0fd0d4c"
    ),
}


def _cite(capture: str, authority: str, location: str, quote: str) -> Citation:
    return Citation(capture, _DIGESTS[capture], authority, location, quote)


def _s410(location: str, quote: str) -> Citation:
    return _cite("lii_42_410.html", "42 U.S.C. 410", location, quote)


def _s409(location: str, quote: str) -> Citation:
    return _cite("lii_42_409.html", "42 U.S.C. 409", location, quote)


def _poms(number: str, location: str, quote: str) -> Citation:
    digits = number.replace(" ", "").replace(".", "")
    capture = f"poms_rs_{digits}.html"
    if number == "01901.700":
        capture = f"ce1c_{capture}"
    return _cite(capture, f"POMS RS {number}", location, quote)


_NONIMMIGRANT = _poms(
    "01901.740",
    "B.1",
    "A nonimmigrant is an alien who is temporarily admitted to the United "
    "States for a specific purpose.",
)
_ALIEN = _poms(
    "01901.740",
    "B.2",
    "An alien is any person in the U.S. who is not a citizen or national of "
    "the United States.",
)
_PRIVATE_HOME = _poms(
    "01901.200",
    "C.2",
    "A private home is a fixed place of residence of a person or family.",
)
_RAILROAD = _s410(
    "410(a)(9)",
    "Service performed by an individual as an employee or employee "
    "representative as defined in section 3231 of the Internal Revenue Code "
    "of 1986",
)
_RAILROAD_EMPLOYER = _cite(
    "uscode_2024_26_3231_a_d.txt",
    "26 U.S.C. 3231",
    "3231(a)",
    "any company which is directly or indirectly owned or controlled by one or "
    "more such carriers",
)
_RAILROAD_EMPLOYEE = _cite(
    "uscode_2024_26_3231_a_d.txt",
    "26 U.S.C. 3231",
    "3231(d)(1)",
    "he is subject to the continuing authority of the employer to supervise "
    "and direct the manner of rendition of his service",
)
_RAILROAD_REPRESENTATIVE = _cite(
    "uscode_2024_26_3231_a_d.txt",
    "26 U.S.C. 3231",
    "3231(c)",
    "any officer or official representative of a railway labor organization "
    'other than a labor organization included in the term "employer"',
)
_FOREIGN_GOVERNMENT = _s410(
    "410(a)(11)", "Service performed in the employ of a foreign government"
)
_FOREIGN_INSTRUMENTALITY = _s410(
    "410(a)(12)",
    "Service performed in the employ of an instrumentality wholly owned by a "
    "foreign government",
)
_INTERNATIONAL = _s410(
    "410(a)(15)",
    "Service performed in the employ of an international organization "
    "entitled to enjoy privileges, exemptions, and immunities as an "
    "international organization under the International Organizations "
    "Immunities Act",
)
_US_PARTICIPATES = _poms(
    "01901.400",
    "A.3",
    "the organization is a public international organization in which the "
    "U.S. participates under treaty or congressional authorization",
)
_MINISTERS = _s410(
    "410(a)(8)(A)",
    "Service performed by a duly ordained, commissioned, or licensed "
    "minister of a church in the exercise of his ministry or by a member of "
    "a religious order in the exercise of duties required by such order",
)
_CHURCH = _s410(
    "410(a)(8)(B)",
    "Service performed in the employ of a church or qualified "
    "church-controlled organization if such church or organization has in "
    "effect an election under section 3121(w)",
)
_COLLEGE_CLUB = _s410(
    "410(a)(2)",
    "Domestic service performed in a local college club, or local chapter of "
    "a college fraternity or sorority, by a student who is enrolled and is "
    "regularly attending classes",
)
_STUDENT = _s410(
    "410(a)(10), closing words",
    "if such service is performed by a student who is enrolled and regularly "
    "attending classes at such school, college, or university",
)
_STUDENT_NURSE = _s410(
    "410(a)(13)",
    "Service performed as a student nurse in the employ of a hospital or a "
    "nurses’ training school",
)
_MINOR_DOMESTIC = _s410(
    "410(a)(21)", "Domestic service in a private home of the employer which—"
)
_FOREIGN_FARM = _s410(
    "410(a)(1)",
    "Service performed by foreign agricultural workers lawfully admitted to "
    "the United States",
)
_SHARE_FARM = _s410(
    "410(a)(16)(A)",
    "such individual undertakes to produce agricultural or horticultural "
    "commodities",
)
_FISHING = _s410(
    "410(a)(20)",
    "performed by an individual on a boat engaged in catching fish or other "
    "forms of aquatic animal life",
)
_NEWSPAPER = _s410(
    "410(a)(14)(B)",
    "Service performed by an individual in, and at the time of, the sale of "
    "newspapers or magazines to ultimate consumers",
)
_COMMUNIST = _s410(
    "2014 amendment note, former 410(a)(17)",
    "as a Communist-action organization, a Communist-front organization, or "
    "a Communist-infiltrated organization",
)
_CRAFT = _s410(
    "410(a)(4)",
    "the individual is employed on and in connection with such vessel or "
    "aircraft when outside the United States and (B)(i) such individual is "
    "not a citizen of the United States or (ii) the employer is not an "
    "American employer",
)
_GUAM = _s410(
    "410(a)(18)",
    "Service performed in Guam by a resident of the Republic of the "
    "Philippines while in Guam on a temporary basis as a nonimmigrant alien "
    "admitted to Guam",
)
_VISAS = _s410(
    "410(a)(19)",
    "Service which is performed by a nonresident alien individual for the "
    "period he is temporarily present in the United States as a nonimmigrant",
)
_DOMESTIC_PAY = _s409(
    "409(a)(6)(B)",
    "Cash remuneration paid by an employer in any calendar year to an "
    "employee for domestic service in a private home of the employer",
)
_CASUAL_PAY = _s409(
    "409(a)(6)(C)",
    "Cash remuneration paid by an employer in any calendar year to an "
    "employee for service not in the course of the employer’s trade or "
    "business",
)
_FARM_PAY = _s409(
    "409(a)(7)(B)",
    "Cash remuneration paid by an employer in any calendar year to an "
    "employee for agricultural labor",
)
_HOMEWORK_PAY = _s409(
    "409(a)(8)",
    "for service described in section 410(j)(3)(C) of this title (relating to "
    "home workers)",
)
_TIPS_PAY = _s409(
    "409(a)(10)(B)",
    "Cash tips received by an employee in any calendar month in the course "
    "of his employment by an employer",
)
_FISHING_RIGHTS_PAY = _s409(
    "409(a)(18)",
    "relating to income derived by Indians from exercise of fishing rights",
)
_NONPROFIT_PAY = _s409(
    "409(a)(14)",
    "Remuneration paid by an organization exempt from income tax under "
    "section 501",
)
_TRIBAL = _s410(
    "410(a)(22)",
    "Service performed by members of Indian tribal councils as tribal "
    "council members in the employ of an Indian tribal government",
)

# --- Values that several entries share ----------------------------------

_US_SIDE = (
    "federal",
    "state",
    "local",
    "state_or_local",
    "district_of_columbia",
    "guam",
    "american_samoa",
)
_STATE_SIDE = _US_SIDE[1:]
#: Every kind of employer that is a government or a body of governments.
_PUBLIC_BODIES = (
    *_US_SIDE,
    "northern_mariana_islands",
    "tribal",
    "foreign_government",
    "international_organization",
)


def _level(*values: str) -> FactIs:
    return FactIs("government_level", values)


def _industry(*values: str) -> FactIs:
    return FactIs("industry", values)


def _occupation(*values: str) -> FactIs:
    return FactIs("occupation", values)


_US_CITIZEN = FactIs("citizenship", ("us_citizen",))
_CORPORATION = FactIs("incorporation", ("corporation",))

# --- The table ----------------------------------------------------------


def _out(
    entry_id: str,
    exclusion_id: str,
    when: Condition,
    *citations: Citation,
    reason: str,
    counterexample: str,
    why_excluded: str,
    denies: Mapping[str, tuple[FactValue, ...]],
) -> ExclusionEntry:
    return ExclusionEntry(
        entry_id=entry_id,
        exclusion_id=exclusion_id,
        standing=Standing.RULED_OUT,
        when=when,
        reason=reason,
        clause=EXCLUSIONS[exclusion_id].clause,
        citations=citations,
        counterexample=counterexample,
        why_excluded=why_excluded,
        denies=denies,
    )


def _rare(
    entry_id: str,
    exclusion_id: str,
    when: Condition,
    *citations: Citation,
    reason: str,
    both_true: str,
) -> ExclusionEntry:
    return ExclusionEntry(
        entry_id=entry_id,
        exclusion_id=exclusion_id,
        standing=Standing.UNLIKELY,
        when=when,
        reason=reason,
        clause=EXCLUSIONS[exclusion_id].clause,
        citations=citations,
        counterexample=both_true,
    )


_EMPLOYER_ENTRIES = (
    _out(
        "tribal_council_other_employer",
        "tribal_council",
        _level("private", *_US_SIDE, "international_organization"),
        _TRIBAL,
        _poms(
            "01901.700",
            "C.1",
            "services performed by members of Indian tribal councils in their "
            "capacities as council members do not constitute employment",
        ),
        _poms(
            "01901.700",
            "B.2",
            "the governing body of a tribe or group of Native American "
            "Indians",
        ),
        reason=(
            "The paragraph reaches work as a council member in the employ of "
            "an Indian tribal government, and before 2018 the agency's rule "
            "reached work in that capacity on a tribe's governing body. The "
            "record says that the employer is somebody else."
        ),
        counterexample=(
            "A council member who also works for the tribe's casino, or for "
            "the county."
        ),
        why_excluded=(
            "That job isn't work as a council member: POMS RS 01901.700 C.1 "
            "covers employees of tribal business enterprises. The council "
            "seat is a component of its own, with a tribal employer."
        ),
        denies={"tribal_council_service": ("member", "head")},
    ),
    _rare(
        "tribal_council_trade",
        "tribal_council",
        Every(
            (
                _level("tribal"),
                _occupation(
                    "school_teacher",
                    "nurse",
                    "clerical",
                    "craft",
                    "operative",
                    "farm_laborer",
                    "other_laborer",
                    "police_officer",
                    "firefighter",
                    "other_service_worker",
                ),
            )
        ),
        _TRIBAL,
        reason=(
            "The work of a council member is governing the tribe, which these "
            "occupations don't describe."
        ),
        both_true=(
            "A council member whose council pay is recorded under the trade "
            "that he or she also follows."
        ),
    ),
    _rare(
        "railroad_other_industry",
        "railroad",
        _industry(
            "agriculture",
            "forestry",
            "fishing",
            "newspaper_publishing",
            "wholesale_trade",
            "retail_trade",
            "private_households",
            "entertainment",
            "schools",
            "colleges",
            "other_education",
            "religious_organizations",
            "armed_forces",
        ),
        _RAILROAD,
        _RAILROAD_EMPLOYER,
        reason=(
            "The paragraph concerns railroad employees, and these industries "
            "aren't railroads. 3231(a) also counts a company that a railroad "
            "owns or controls and that does work in connection with "
            "transportation by rail, so they can meet."
        ),
        both_true=(
            "A worker at a grain elevator or a cold store that a railroad "
            "owns and that handles goods carried by rail."
        ),
    ),
    _rare(
        "railroad_uncovered_employer",
        "railroad",
        FactIs("railroad_covered_employer", (False,)),
        _RAILROAD,
        _RAILROAD_EMPLOYEE,
        _RAILROAD_REPRESENTATIVE,
        reason=(
            "An employer outside 26 U.S.C. 3231 rarely has workers whom the "
            "section defines as railroad employees or their representatives."
        ),
        both_true=(
            "A trackman on a contractor's payroll whose work the railroad "
            "directs, or an official of a railway labor organization that "
            "is no employer under 3231(a)."
        ),
    ),
    _out(
        "foreign_government_other_employer",
        "foreign_government",
        _level("private", *_US_SIDE),
        _FOREIGN_GOVERNMENT,
        _FOREIGN_INSTRUMENTALITY,
        reason=(
            "Both paragraphs need an employer that is a foreign government or "
            "that one wholly owns. The record says that the employer is no "
            "government, or a government in the United States; it counts a "
            "wholly owned instrumentality as the government that owns it."
        ),
        counterexample=(
            "The U.S. office of an airline in which a foreign government "
            "holds most of the shares, recorded as private; or a guard at an "
            "embassy whom a security company employs."
        ),
        why_excluded=(
            "410(a)(12) needs an instrumentality that is wholly owned, and "
            "both paragraphs look to whose employ the work is in, not to "
            "where it's done."
        ),
        denies={
            "foreign_government_service": (
                "direct",
                "qualifying_instrumentality",
            )
        },
    ),
    _rare(
        "foreign_government_tribal_or_international",
        "foreign_government",
        _level("tribal", "international_organization"),
        _FOREIGN_GOVERNMENT,
        _FOREIGN_INSTRUMENTALITY,
        reason=(
            "An Indian tribal government or an international organization is "
            "seldom also a foreign government or its instrumentality."
        ),
        both_true=(
            "The government of a tribe in Canada, or an office of a foreign "
            "government that has an international organization's privileges."
        ),
    ),
    _out(
        "international_organization_private",
        "international_organization",
        _level("private"),
        _INTERNATIONAL,
        _US_PARTICIPATES,
        reason=(
            "The paragraph needs an employer that is an international "
            "organization, and this recorded value says that it's none."
        ),
        counterexample=(
            "A research institute that is organized as a nonprofit and is "
            "also designated, as POMS RS 01901.400 B lists some."
        ),
        why_excluded=(
            "A designated institute is an international organization under "
            "the paragraph, so the value private is false of it: that value "
            "is recorded only for an employer that is no international "
            "organization. An answer that says only 'not a government' "
            "doesn't support the value."
        ),
        denies={
            "international_organization_service": (
                "designated",
                "not_designated",
            )
        },
    ),
    _out(
        "international_organization_state_side",
        "international_organization",
        _level(*_STATE_SIDE),
        _INTERNATIONAL,
        _US_PARTICIPATES,
        reason=(
            "The organization must be a public international one in which the "
            "United States participates. A State, D.C., Guam, American Samoa, "
            "their subdivisions and what they wholly own aren't that."
        ),
        counterexample=(
            "A State health officer who serves on a designated border health "
            "commission."
        ),
        why_excluded=(
            "The State still employs the officer, and 410(a)(15) needs work "
            "in the employ of the organization. A body that several "
            "governments own together isn't wholly owned by the State, so "
            "the record wouldn't call it the State."
        ),
        denies={"international_organization_service": ("designated",)},
    ),
    _rare(
        "international_organization_other_government",
        "international_organization",
        _level("federal", "tribal", "foreign_government"),
        _INTERNATIONAL,
        _poms(
            "01901.400",
            "B",
            "International Boundary and Water Commission - U.S. and Mexico",
        ),
        _poms("01901.400", "B", "Hong Kong Economic and Trade Offices"),
        reason=(
            "A government is seldom itself a designated international "
            "organization, but a few bodies are both."
        ),
        both_true=(
            "The U.S. section of a boundary commission, or a foreign "
            "government's trade office. POMS lists both kinds as designated."
        ),
    ),
    _out(
        "nonprofit_before_1984_later_year",
        "nonprofit_before_1984",
        InYears(1984, 2026),
        _poms(
            "01901.540",
            "B.1",
            "provides mandatory coverage under Social Security for services "
            "performed by employees of nonprofit organizations beginning "
            "January 1, 1984",
        ),
        _s410(
            "1983 amendment note, subsec. (a)(8)",
            "struck out subpar. (B) which had related to service performed by "
            "employees of nonprofit organizations",
        ),
        _s410(
            "Effective Date of 1983 Amendment note",
            "effective with respect to service performed after Dec. 31, 1983",
        ),
        reason=(
            "Public Law 98-21 struck the paragraph for service after 31 "
            "December 1983, and a component's work and pay both fall in its "
            "income year."
        ),
        counterexample=(
            "A church worker in 1985 whose church elected out of coverage, "
            "or pay in 1984 for work done in 1983."
        ),
        why_excluded=(
            "The election works through the present 410(a)(8)(B), which is an "
            "exclusion of its own here. Pay for another year's work isn't in "
            "the component by the contract of coverage_facts."
        ),
        denies={},
    ),
    _rare(
        "nonprofit_before_1984_business",
        "nonprofit_before_1984",
        _industry(
            "agriculture",
            "forestry",
            "fishing",
            "mining",
            "construction",
            "manufacturing",
            "railroads",
            "water_transportation",
            "air_transportation",
            "other_transportation",
            "wholesale_trade",
            "retail_trade",
            "business_repair_services",
            "private_households",
        ),
        _poms(
            "01901.540",
            "A",
            "Qualifying organizations include nonprofit old-age homes, "
            "parent-teacher associations, charitable hospitals or other "
            "charitable organizations",
        ),
        reason=(
            "A 501(c)(3) organization is run for religious, charitable, "
            "educational and like purposes, which these industries seldom "
            "serve."
        ),
        both_true="A clerk in a charity's thrift shop.",
    ),
)

_RELIGIOUS_AND_SCHOOL_ENTRIES = (
    _rare(
        "ministers_other_occupation",
        "ministers_and_orders",
        _occupation(
            "news_vendor",
            "other_sales",
            "clerical",
            "craft",
            "operative",
            "sailor_deckhand",
            "fisher",
            "farm_laborer",
            "other_laborer",
            "private_household_worker",
            "police_officer",
            "firefighter",
            "armed_forces",
        ),
        _MINISTERS,
        reason=(
            "The paragraph reaches a minister's ministry and the duties that "
            "a religious order requires, which these occupations seldom are."
        ),
        both_true=(
            "A member of a religious order who does the order's baking or "
            "carpentry as a required duty."
        ),
    ),
    _rare(
        "ministers_government_employer",
        "ministers_and_orders",
        _level(*_PUBLIC_BODIES),
        _MINISTERS,
        _poms(
            "01901.600",
            "A.4",
            "not including service performed in an employment relationship "
            "with a third party not affiliated with the order or its "
            "supervisory church",
        ),
        reason=(
            "A government isn't a church or an order, and POMS doesn't count "
            "a government chaplain's work as ministry."
        ),
        both_true=(
            "A minister whom a church assigns to a post in a public college. "
            "The paragraph names no employer."
        ),
    ),
    _rare(
        "electing_churches_other_industry",
        "electing_churches",
        _industry(
            "agriculture",
            "forestry",
            "fishing",
            "mining",
            "construction",
            "manufacturing",
            "railroads",
            "water_transportation",
            "air_transportation",
            "other_transportation",
            "wholesale_trade",
            "retail_trade",
            "finance_real_estate",
            "business_repair_services",
            "private_households",
            "public_administration",
            "armed_forces",
        ),
        _CHURCH,
        reason=(
            "The employer must be a church, or a church-controlled 501(c)(3) "
            "organization, that made the election."
        ),
        both_true="A church's own print shop or farm.",
    ),
    _rare(
        "electing_churches_government_employer",
        "electing_churches",
        _level(*_PUBLIC_BODIES),
        _CHURCH,
        reason=(
            "A government is seldom a church or an organization that a church "
            "controls."
        ),
        both_true=(
            "An elementary school that a public body owns and a church "
            "operates: 26 U.S.C. 3121(w)(3)(A) counts a school that a church "
            "operates as a church and doesn't say who may own it."
        ),
    ),
    _rare(
        "college_clubs_other_occupation",
        "college_clubs",
        _occupation(
            "clergy",
            "school_teacher",
            "college_teacher",
            "physician_dentist",
            "nurse",
            "public_official",
            "news_vendor",
            "other_sales",
            "clerical",
            "craft",
            "sailor_deckhand",
            "fisher",
            "farm_operator",
            "farm_laborer",
            "police_officer",
            "firefighter",
            "armed_forces",
        ),
        _COLLEGE_CLUB,
        reason="These occupations seldom include domestic service.",
        both_true=(
            "A student whose clerical job for a fraternity includes keeping "
            "its house."
        ),
    ),
    _rare(
        "college_clubs_government_employer",
        "college_clubs",
        _level(*_PUBLIC_BODIES),
        _COLLEGE_CLUB,
        reason="A college club or fraternity chapter is seldom a government.",
        both_true=(
            "A student whom a State university pays to keep a fraternity "
            "house. The paragraph says where the work is done and names no "
            "employer."
        ),
    ),
    _rare(
        "students_other_industry",
        "students",
        _industry(
            "agriculture",
            "forestry",
            "fishing",
            "mining",
            "construction",
            "manufacturing",
            "railroads",
            "water_transportation",
            "air_transportation",
            "other_transportation",
            "wholesale_trade",
            "retail_trade",
            "finance_real_estate",
            "private_households",
            "armed_forces",
        ),
        _STUDENT,
        reason=(
            "The employer must be the student's own school, or an "
            "organization that serves only that school."
        ),
        both_true="A student clerk in the bookstore of the student's college.",
    ),
    _rare(
        "students_private_home",
        "students",
        FactIs("work_setting", ("private_home_domestic",)),
        _STUDENT,
        reason="A school seldom employs people in a private home of its own.",
        both_true=(
            "A student housekeeper in the residence that a college keeps for "
            "its president, if the record calls that a private home."
        ),
    ),
    _rare(
        "student_nurses_other_occupation",
        "student_nurses",
        _occupation(
            "clergy",
            "school_teacher",
            "college_teacher",
            "public_official",
            "news_vendor",
            "other_sales",
            "clerical",
            "craft",
            "operative",
            "sailor_deckhand",
            "fisher",
            "farm_operator",
            "farm_laborer",
            "other_laborer",
            "private_household_worker",
            "police_officer",
            "firefighter",
            "armed_forces",
        ),
        _STUDENT_NURSE,
        reason=(
            "The paragraph reaches work as a student nurse, which the "
            "occupation list puts with nurses."
        ),
        both_true=(
            "A student nurse whose hours at the hospital's desk are recorded "
            "as clerical work."
        ),
    ),
)

_FAMILY_AND_FARM_ENTRIES = (
    _out(
        "family_government_employer",
        "family_employment",
        _level(*_PUBLIC_BODIES),
        _s410(
            "410(a)(3)(A)",
            "Service performed by a child under the age of 18 in the employ "
            "of his father or mother",
        ),
        _s410(
            "410(a)(3)(B)",
            "performed by an individual in the employ of his spouse or son or "
            "daughter",
        ),
        reason=(
            "The paragraph needs an employer who is the worker's father, "
            "mother, spouse, son or daughter. A government or an "
            "international organization is nobody's relative."
        ),
        counterexample=(
            "A county clerk's daughter whom the clerk hires into the county's "
            "office."
        ),
        why_excluded=(
            "She's in the employ of the county, not of her parent. If the "
            "official pays the helper as his or her own employee, the "
            "employer isn't a government, and the record can't say that it "
            "is."
        ),
        denies={"family_relationship": ("child", "spouse", "parent")},
    ),
    *(
        entry
        for exclusion_id, citation in (
            ("domestic_under_18", _MINOR_DOMESTIC),
            ("domestic_pay", _DOMESTIC_PAY),
        )
        for entry in (
            _rare(
                f"{exclusion_id}_government_employer",
                exclusion_id,
                _level(*_PUBLIC_BODIES),
                citation,
                _PRIVATE_HOME,
                reason=(
                    "The work must be done in a private home of the employer, "
                    "and a private home is the residence of a person or "
                    "family, which a government seldom supplies."
                ),
                both_true=(
                    "A housekeeper on a State's payroll in the governor's "
                    "residence. The State owns the house and a family lives "
                    "in it, and the captures don't say whose home it then is."
                ),
            ),
            _rare(
                f"{exclusion_id}_corporation",
                exclusion_id,
                _CORPORATION,
                citation,
                _PRIVATE_HOME,
                reason="A corporation seldom has a private home of its own.",
                both_true=(
                    "A housekeeper on a family corporation's payroll in the "
                    "house that it owns and the family lives in. The captures "
                    "bar a corporation for nonbusiness work and don't say so "
                    "for domestic work."
                ),
            ),
            _rare(
                f"{exclusion_id}_other_industry",
                exclusion_id,
                _industry(
                    "forestry",
                    "fishing",
                    "mining",
                    "construction",
                    "manufacturing",
                    "newspaper_publishing",
                    "railroads",
                    "water_transportation",
                    "air_transportation",
                    "other_transportation",
                    "communications_utilities",
                    "wholesale_trade",
                    "retail_trade",
                    "finance_real_estate",
                    "entertainment",
                    "schools",
                    "colleges",
                    "public_administration",
                    "armed_forces",
                ),
                citation,
                _PRIVATE_HOME,
                reason=(
                    "Work in the employer's home is private household work, "
                    "and these industries describe businesses and public "
                    "bodies."
                ),
                both_true=(
                    "A shopkeeper's housekeeper, recorded under the shop."
                ),
            ),
        )
    ),
    _rare(
        "foreign_farm_workers_citizen",
        "foreign_farm_workers",
        _US_CITIZEN,
        _FOREIGN_FARM,
        _poms(
            "01901.120",
            "A",
            "performed by foreign agricultural workers lawfully admitted to "
            "the U.S. temporarily to perform agricultural labor",
        ),
        reason=(
            "Temporary admission is for foreign workers, and a U.S. citizen "
            "seldom enters that way."
        ),
        both_true=(
            "A citizen of both countries who was born in the United States, "
            "grew up abroad and was admitted under a farm labor contract. "
            "The paragraph says 'foreign' and, unlike (18) and (19), doesn't "
            "say 'alien'."
        ),
    ),
    _rare(
        "foreign_farm_workers_no_visa_class",
        "foreign_farm_workers",
        FactIs("visa_status", ("not_nonimmigrant",)),
        _FOREIGN_FARM,
        _NONIMMIGRANT,
        reason=(
            "A worker admitted temporarily for farm work is normally present "
            "in a nonimmigrant class."
        ),
        both_true=(
            "A worker who was lawfully admitted for the harvest and stayed "
            "after the class ended."
        ),
    ),
    _rare(
        "share_farmers_other_industry",
        "share_farmers",
        _industry(
            "mining",
            "construction",
            "manufacturing",
            "newspaper_publishing",
            "railroads",
            "water_transportation",
            "air_transportation",
            "other_transportation",
            "communications_utilities",
            "wholesale_trade",
            "retail_trade",
            "business_repair_services",
            "private_households",
            "other_personal_services",
            "entertainment",
            "health",
            "schools",
            "colleges",
            "public_administration",
            "armed_forces",
        ),
        _SHARE_FARM,
        reason=(
            "A share farmer produces farm commodities on another person's "
            "land, which is agriculture."
        ),
        both_true=(
            "A share farmer whose pay is recorded under the landowner's main "
            "business."
        ),
    ),
    _rare(
        "fishing_crews_other_industry",
        "fishing_crews",
        _industry(
            "forestry",
            "mining",
            "construction",
            "newspaper_publishing",
            "railroads",
            "air_transportation",
            "other_transportation",
            "communications_utilities",
            "retail_trade",
            "finance_real_estate",
            "business_repair_services",
            "private_households",
            "other_personal_services",
            "health",
            "schools",
            "colleges",
            "public_administration",
            "armed_forces",
        ),
        _FISHING,
        reason="The work must be done on a boat engaged in catching fish.",
        both_true=(
            "A crew member of a boat that a restaurant owns, recorded under "
            "the restaurant."
        ),
    ),
    _rare(
        "newspaper_sellers_other_occupation",
        "newspaper_sellers",
        _occupation(
            "clergy",
            "school_teacher",
            "college_teacher",
            "physician_dentist",
            "nurse",
            "public_official",
            "craft",
            "sailor_deckhand",
            "fisher",
            "farm_operator",
            "farm_laborer",
            "private_household_worker",
            "police_officer",
            "firefighter",
            "armed_forces",
        ),
        _s410(
            "410(a)(14)(A)",
            "in the delivery or distribution of newspapers or shopping news",
        ),
        _NEWSPAPER,
        reason=(
            "Delivering or selling newspapers has an occupation of its own, "
            "and these aren't near it."
        ),
        both_true=(
            "A paper route recorded under the worker's other occupation."
        ),
    ),
    _rare(
        "communist_organizations_other_industry",
        "communist_organizations",
        _industry(
            "agriculture",
            "forestry",
            "fishing",
            "mining",
            "construction",
            "railroads",
            "water_transportation",
            "air_transportation",
            "wholesale_trade",
            "retail_trade",
            "private_households",
            "health",
            "public_administration",
            "armed_forces",
        ),
        _COMMUNIST,
        reason=(
            "The employer must be registered, or under a final order to "
            "register, as a Communist organization."
        ),
        both_true="A bookshop that a registered organization runs.",
    ),
    _rare(
        "communist_organizations_government_employer",
        "communist_organizations",
        _level(*_US_SIDE, "tribal"),
        _COMMUNIST,
        reason=(
            "A government in the United States is seldom an organization that "
            "must register as a Communist one."
        ),
        both_true=(
            "None is known. No capture holds the Internal Security Act's "
            "definition of an organization, so the text can't be shown to "
            "leave a government out."
        ),
    ),
)

_PLACE_AND_VISA_ENTRIES = (
    _out(
        "foreign_craft_citizen_us_government",
        "foreign_craft",
        Every((_US_CITIZEN, _level(*_US_SIDE))),
        _CRAFT,
        _s410("410(e)(1)(A)", "the United States or any instrumentality"),
        _s410(
            "410(e)(1)(B)",
            "a State or any political subdivision thereof, or any "
            "instrumentality of any one or more of the foregoing",
        ),
        _s410(
            "410(h)",
            "includes the District of Columbia, the Commonwealth of Puerto "
            "Rico , the Virgin Islands, Guam, and American Samoa",
        ),
        reason=(
            "The paragraph needs a worker who isn't a U.S. citizen or an "
            "employer that isn't an American employer. This worker is a "
            "citizen, and 410(e) names the United States, the States, their "
            "subdivisions and their instrumentalities as American employers; "
            "410(h) counts D.C., Guam and American Samoa as States."
        ),
        counterexample=(
            "A citizen who sails on a foreign ship for a U.S. research "
            "agency."
        ),
        why_excluded=(
            "Both branches of (B) fail, wherever the ship is registered. If "
            "the ship's foreign owner employs the citizen, the employer isn't "
            "a U.S. government and the record can't say that it is."
        ),
        denies={"american_employer": (False,)},
    ),
    _rare(
        "foreign_craft_other_industry",
        "foreign_craft",
        _industry(
            "agriculture",
            "forestry",
            "construction",
            "manufacturing",
            "newspaper_publishing",
            "railroads",
            "communications_utilities",
            "wholesale_trade",
            "retail_trade",
            "finance_real_estate",
            "private_households",
            "health",
            "schools",
            "colleges",
            "religious_organizations",
            "public_administration",
        ),
        _CRAFT,
        reason=(
            "The work must be on and in connection with a ship or aircraft, "
            "which these industries seldom run."
        ),
        both_true=(
            "A crew member of a freighter that a manufacturer owns, or the "
            "crew of a private yacht."
        ),
    ),
    _rare(
        "foreign_craft_work_in_united_states",
        "foreign_craft",
        FactIs("place_of_work", ("united_states",)),
        _CRAFT,
        reason=(
            "The worker must also be employed on the craft when it's outside "
            "the United States, and this year's work is all inside."
        ),
        both_true=(
            "A sailor on a foreign ship that stayed in U.S. ports all year, "
            "in a job that also covers its voyages abroad."
        ),
    ),
    _out(
        "philippine_workers_citizen",
        "philippine_workers_in_guam",
        _US_CITIZEN,
        _GUAM,
        _NONIMMIGRANT,
        _ALIEN,
        reason=(
            "The paragraph needs a nonimmigrant alien, and a citizen of the "
            "United States isn't an alien."
        ),
        counterexample=(
            "A citizen of both countries who lives in the Philippines and "
            "comes to Guam for a temporary job."
        ),
        why_excluded=(
            "Living in the Philippines isn't enough. The worker must be there "
            "'as a nonimmigrant alien', and a dual citizen is a citizen."
        ),
        denies={"visa_status": ("h2",)},
    ),
    _rare(
        "philippine_workers_living_elsewhere",
        "philippine_workers_in_guam",
        FactIs(
            "state_of_residence",
            tuple(
                code
                for code in fact_spec("state_of_residence").values
                if code not in ("GU", "MP", "abroad")
            ),
        ),
        _GUAM,
        reason=(
            "A temporary worker in Guam who lives in the Philippines seldom "
            "has a home in a State or another territory. A home abroad says "
            "nothing, since it can be in the Philippines."
        ),
        both_true=(
            "A worker who left Guam and settled in a State later in the year."
        ),
    ),
    _out(
        "student_exchange_visas_citizen",
        "student_exchange_visas",
        _US_CITIZEN,
        _VISAS,
        _NONIMMIGRANT,
        _ALIEN,
        reason=(
            "The paragraph needs a nonresident alien present as a "
            "nonimmigrant, and a citizen of the United States isn't an alien."
        ),
        counterexample=(
            "A citizen of two countries who studies in the United States on "
            "a student visa in the other country's passport."
        ),
        why_excluded=(
            "The visa doesn't change citizenship. The words are 'a "
            "nonresident alien individual', and POMS defines an alien as a "
            "person who isn't a citizen or national."
        ),
        denies={
            "nonresident_alien_status": ("nonresident_alien",),
        },
    ),
)

_PAY_ENTRIES = (
    _rare(
        "casual_pay_government_employer",
        "casual_pay",
        _level(*_PUBLIC_BODIES),
        _CASUAL_PAY,
        _poms(
            "01901.520",
            "A",
            "does not promote or advance the trade or business of the "
            "employer",
        ),
        reason=(
            "POMS describes nonbusiness work as work for a person's home, "
            "hobbies or private affairs, which a government doesn't have."
        ),
        both_true=(
            "None is known. The captures say that nonbusiness work is never "
            "for a corporation and don't say it of a government."
        ),
    ),
    _rare(
        "casual_pay_other_industry",
        "casual_pay",
        _industry(
            "forestry",
            "fishing",
            "mining",
            "manufacturing",
            "newspaper_publishing",
            "railroads",
            "water_transportation",
            "air_transportation",
            "other_transportation",
            "communications_utilities",
            "wholesale_trade",
            "retail_trade",
            "finance_real_estate",
            "health",
            "schools",
            "colleges",
            "public_administration",
            "armed_forces",
        ),
        _CASUAL_PAY,
        reason=(
            "A job recorded under a business's industry is normally in the "
            "course of that business."
        ),
        both_true=(
            "A shopkeeper's employee who is paid to repair the shopkeeper's "
            "own boat."
        ),
    ),
    _rare(
        "farm_pay_other_industry",
        "farm_pay",
        _industry(
            "mining",
            "construction",
            "newspaper_publishing",
            "railroads",
            "water_transportation",
            "air_transportation",
            "communications_utilities",
            "retail_trade",
            "finance_real_estate",
            "other_personal_services",
            "entertainment",
            "health",
            "schools",
            "public_administration",
            "armed_forces",
        ),
        _FARM_PAY,
        reason="These industries seldom include agricultural labor.",
        both_true=(
            "A worker on a farm that a retailer owns, recorded under the "
            "stores."
        ),
    ),
    _rare(
        "homework_pay_other_industry",
        "homework_pay",
        _industry(
            "agriculture",
            "forestry",
            "fishing",
            "mining",
            "construction",
            "railroads",
            "water_transportation",
            "air_transportation",
            "other_transportation",
            "private_households",
            "health",
            "schools",
            "colleges",
            "public_administration",
            "armed_forces",
        ),
        _HOMEWORK_PAY,
        reason=(
            "A home worker works on materials that the payer furnishes, which "
            "these industries seldom send out."
        ),
        both_true="A home typist whom a hospital pays by the page.",
    ),
    _rare(
        "tips_pay_other_occupation",
        "tips_pay",
        _occupation(
            "clergy",
            "school_teacher",
            "college_teacher",
            "physician_dentist",
            "nurse",
            "public_official",
            "farm_operator",
            "farm_laborer",
            "police_officer",
            "firefighter",
            "armed_forces",
        ),
        _TIPS_PAY,
        reason="Workers in these occupations are seldom tipped.",
        both_true="A nurse who gets a cash gift from a patient as a tip.",
    ),
    _rare(
        "fishing_rights_pay_other_industry",
        "fishing_rights_pay",
        _industry(
            "mining",
            "construction",
            "newspaper_publishing",
            "railroads",
            "air_transportation",
            "communications_utilities",
            "finance_real_estate",
            "private_households",
            "other_personal_services",
            "entertainment",
            "health",
            "schools",
            "colleges",
            "religious_organizations",
            "armed_forces",
        ),
        _FISHING_RIGHTS_PAY,
        reason=(
            "26 U.S.C. 7873 reaches harvesting, processing, transporting and "
            "selling a tribe's fish, which these industries seldom do."
        ),
        both_true=(
            "A tribe member who sells the catch for a member's business that "
            "is recorded under its main line of work."
        ),
    ),
    _rare(
        "nonprofit_pay_business",
        "nonprofit_pay",
        _industry(
            "forestry",
            "fishing",
            "mining",
            "construction",
            "manufacturing",
            "railroads",
            "water_transportation",
            "air_transportation",
            "other_transportation",
            "private_households",
        ),
        _NONPROFIT_PAY,
        reason="Employers in these industries are seldom exempt from tax.",
        both_true="A sheltered workshop that makes goods for sale.",
    ),
)

#: Every reviewed entry, by its ID.
EXCLUSION_TABLE: Mapping[str, ExclusionEntry] = MappingProxyType(
    {
        entry.entry_id: entry
        for entry in (
            *_EMPLOYER_ENTRIES,
            *_RELIGIOUS_AND_SCHOOL_ENTRIES,
            *_FAMILY_AND_FARM_ENTRIES,
            *_PLACE_AND_VISA_ENTRIES,
            *_PAY_ENTRIES,
        )
    }
)

#: Recorded facts that point to an exclusion without settling it. While one
#: holds, no ``unlikely`` entry applies: a student employed by the student's
#: own school isn't unlikely to be one because the school sells books.
_SIGNS: Mapping[str, tuple[Condition, ...]] = MappingProxyType(
    {
        "tribal_council": (
            FactIs("tribal_council_service", ("member", "head")),
        ),
        "railroad": (
            FactIs("railroad_covered_service", (True,)),
            FactIs("railroad_covered_employer", (True,)),
            _industry("railroads"),
        ),
        "foreign_government": (
            FactIs(
                "foreign_government_service",
                (
                    "direct",
                    "qualifying_instrumentality",
                    "other_instrumentality",
                ),
            ),
        ),
        "international_organization": (
            FactIs(
                "international_organization_service",
                ("designated", "not_designated"),
            ),
        ),
        "nonprofit_before_1984": (
            FactIs("employer_exempt_status", ("section_501c3",)),
        ),
        "ministers_and_orders": (
            FactIs(
                "ministerial_service",
                (
                    "minister",
                    "order_duties",
                    "christian_science_practitioner",
                ),
            ),
            FactIs(
                "religious_order_service",
                ("vowed_active", "vowed_not_active", "unvowed"),
            ),
            _occupation("clergy", "other_religious_worker"),
        ),
        "electing_churches": (
            FactIs(
                "electing_church_service",
                (
                    "electing_church",
                    "electing_church_ministry",
                    "unrelated_business",
                ),
            ),
            _industry("religious_organizations"),
        ),
        "college_clubs": (
            FactIs("college_club_service", ("local_club_or_chapter",)),
        ),
        "students": (
            FactIs(
                "employer_school_nexus", ("own_school", "own_school_auxiliary")
            ),
            FactIs("statutory_student_service", (True,)),
            FactIs("student_criteria_from_2024", (True,)),
        ),
        "student_nurses": (
            FactIs(
                "student_nurse_service",
                ("training_incidental", "beyond_training"),
            ),
        ),
        **{
            exclusion_id: (
                FactIs(
                    "work_setting",
                    ("private_home_domestic", "farm_home_domestic"),
                ),
                _industry("private_households"),
                _occupation("private_household_worker"),
            )
            for exclusion_id in ("domestic_under_18", "domestic_pay")
        },
        "foreign_farm_workers": (
            FactIs(
                "temporary_farm_admission",
                ("title_v_contract", "temporary_admission"),
            ),
            FactIs("visa_status", ("h2",)),
        ),
        "share_farmers": (FactIs("agricultural_share_arrangement", (True,)),),
        "fishing_crews": (
            FactIs(
                "fishing_catch_share_arrangement",
                (
                    "meets_former_test",
                    "meets_former_test_only",
                    "meets_current_test_only",
                ),
            ),
            _occupation("fisher"),
        ),
        "newspaper_sellers": (
            FactIs(
                "newspaper_service_arrangement",
                ("delivery", "fixed_price_vendor"),
            ),
            FactIs("newspaper_distributor_contract", (True,)),
            FactIs("direct_seller_contract", (True,)),
            _industry("newspaper_publishing"),
        ),
        "communist_organizations": (
            FactIs(
                "communist_organization_registration",
                ("in_every_service_quarter", "in_service_year_only"),
            ),
        ),
        "foreign_craft": (
            FactIs(
                "craft_service",
                ("foreign_craft_outside", "foreign_craft_inside_only"),
            ),
            _occupation("sailor_deckhand"),
        ),
        "philippine_workers_in_guam": (
            FactIs("place_of_work", ("guam", "northern_mariana_islands")),
            FactIs("country_of_residence", ("philippines",)),
            FactIs("visa_status", ("h2",)),
        ),
        "student_exchange_visas": (
            FactIs("visa_status", ("f1", "j1", "m1", "q1")),
        ),
        "casual_pay": (
            FactIs("work_setting", ("farm_nonbusiness", "other_nonbusiness")),
        ),
        "farm_pay": (
            FactIs(
                "agricultural_service",
                ("seasonal_hand_harvest", "other_agricultural_labor"),
            ),
            FactIs("work_setting", ("farm_nonbusiness", "farm_home_domestic")),
            _occupation("farm_laborer"),
        ),
        "homework_pay": (FactIs("statutory_homeworker", (True,)),),
        "fishing_rights_pay": (
            FactIs(
                "fishing_rights_income",
                ("exempt", "exempt_but_for_de_minimis"),
            ),
            _industry("fishing"),
            _occupation("fisher"),
        ),
        "tips_pay": (FactIs("tip_income", (True,)),),
        "nonprofit_pay": (
            FactIs(
                "employer_exempt_status",
                (
                    "section_501c3",
                    "section_401a_trust",
                    "other_501a",
                    "section_521_cooperative",
                ),
            ),
        ),
    }
)

# --- How the registry's outcomes read for one exclusion -----------------


class Reading(Enum):
    """What one outcome of a row says about one exclusion."""

    #: The exclusion takes the pay out of covered wages.
    APPLIES = "applies"
    #: The exclusion doesn't reach the pay.
    DOES_NOT = "does_not"
    #: The outcome leaves the exclusion open, or a pay limit decides it.
    OPEN = "open"
    #: The case belongs to another exclusion of the same family.
    SKIPPED = "skipped"


_PAY_STEP = 7
_CLERGY = "clergy_religious_service"
_NONPROFIT = "nonprofit_service"
_DOMESTIC = "domestic_service"

# Outcomes whose consequence alone would misread the exclusion, by
# exclusion, family, case (None for the residual) and consequence. A changed
# consequence no longer matches and falls back to ``_by_consequence``.
_READINGS: Mapping[tuple[str, str, str | None, str], Reading] = (
    MappingProxyType(
        {
            **{
                # Out of wages, and covered as self-employment.
                (exclusion_id, family, case_id, consequence): Reading.APPLIES
                for exclusion_id, family, case_id, consequence in (
                    (
                        "foreign_government",
                        "foreign_government_service",
                        "us_citizen_in_united_states",
                        "covered",
                    ),
                    (
                        "international_organization",
                        "international_organization_service",
                        "us_citizen_in_united_states",
                        "covered",
                    ),
                    (
                        "ministers_and_orders",
                        _CLERGY,
                        "ministry_without_exemption_or_vow",
                        "covered",
                    ),
                    # Every way of answering these is ministry, so the pay is
                    # out of wages. Only self-employment is open. The
                    # residual is reached only when the work is ministry.
                    (
                        "ministers_and_orders",
                        _CLERGY,
                        "exemption_status_unknown",
                        "open",
                    ),
                    ("ministers_and_orders", _CLERGY, None, "open"),
                    (
                        "electing_churches",
                        "electing_church_employee_service",
                        "electing_church_nonministerial_service",
                        "covered_above_threshold",
                    ),
                    (
                        "share_farmers",
                        "agricultural_share_service",
                        "qualifying_sharefarmer_arrangement",
                        "covered",
                    ),
                    (
                        "fishing_crews",
                        "fishing_crew_share_service",
                        "catch_share_1996_clarification",
                        "covered",
                    ),
                    (
                        "fishing_crews",
                        "fishing_crew_share_service",
                        "catch_share_payor_treated_as_fica",
                        "covered",
                    ),
                    (
                        "fishing_crews",
                        "fishing_crew_share_service",
                        "catch_share_former_test",
                        "covered",
                    ),
                    (
                        "fishing_crews",
                        "fishing_crew_share_service",
                        "qualifying_catch_share_arrangement",
                        "covered",
                    ),
                    (
                        "newspaper_sellers",
                        "newspaper_service",
                        "fixed_price_vendor_adult",
                        "covered",
                    ),
                    (
                        "newspaper_sellers",
                        "newspaper_service",
                        "section_3508_direct_seller",
                        "covered",
                    ),
                )
            },
            **{
                # Another family or exclusion decides, or the row is later
                # than the exclusion.
                (exclusion_id, family, case_id, consequence): Reading.DOES_NOT
                for exclusion_id, family, case_id, consequence in (
                    (
                        "ministers_and_orders",
                        _CLERGY,
                        "vow_of_poverty_order_duties",
                        "deferred",
                    ),
                    (
                        "electing_churches",
                        "electing_church_employee_service",
                        None,
                        "deferred",
                    ),
                    (
                        "share_farmers",
                        "agricultural_share_service",
                        None,
                        "deferred",
                    ),
                    (
                        "fishing_crews",
                        "fishing_crew_share_service",
                        "child_under_18_for_parent",
                        "deferred",
                    ),
                    (
                        "fishing_crews",
                        "fishing_crew_share_service",
                        "child_of_parent_from_1986_04_07",
                        "deferred",
                    ),
                    (
                        "nonprofit_before_1984",
                        _NONPROFIT,
                        "cooperative_521_small_remuneration",
                        "open",
                    ),
                    (
                        "nonprofit_before_1984",
                        _NONPROFIT,
                        "csrs_required_nonprofit_employee",
                        "deferred",
                    ),
                    (
                        "nonprofit_before_1984",
                        _NONPROFIT,
                        "ministry_or_order_duties_outside_employment",
                        "deferred",
                    ),
                    (
                        "domestic_pay",
                        _DOMESTIC,
                        "domestic_farm_service_before_1995",
                        "deferred",
                    ),
                    (
                        "casual_pay",
                        "casual_service",
                        "domestic_service_in_private_home",
                        "deferred",
                    ),
                    (
                        "casual_pay",
                        "casual_service",
                        "farm_operated_for_profit",
                        "deferred",
                    ),
                    (
                        "homework_pay",
                        "statutory_homeworker_service",
                        None,
                        "deferred",
                    ),
                )
            },
            **{
                # The work is outside employment for another reason, which
                # says nothing about the limit on a nonprofit's pay. The
                # caller compares the pay with it.
                ("nonprofit_pay", _NONPROFIT, case_id, consequence): (
                    Reading.OPEN
                )
                for case_id, consequence in (
                    ("deemed_waiver_k4c_period", "noncovered"),
                    ("deemed_waiver_unreached_employee", "noncovered"),
                    ("waiver_nonconcurring_existing_employee", "noncovered"),
                    ("no_effective_waiver", "noncovered"),
                )
            },
            **{
                # So is this work, unless another clause counts it as
                # employment. 409(a)(14) then reads the employer's exemption
                # and the pay, as the row's later cases do.
                ("nonprofit_pay", _NONPROFIT, case_id, consequence): (
                    Reading.SKIPPED
                )
                for case_id, consequence in (
                    (
                        "ministry_or_order_duties_outside_employment",
                        "deferred",
                    ),
                    ("electing_church_service_outside_employment", "covered"),
                )
            },
            # This case states the limit on a nonprofit's pay.
            (
                "nonprofit_before_1984",
                _NONPROFIT,
                "section_401a_trust_small_remuneration",
                "noncovered",
            ): Reading.SKIPPED,
            **{
                # The family states a pay limit and an age rule. Each
                # exclusion reads its own cases.
                (exclusion_id, _DOMESTIC, case_id, consequence): (
                    Reading.SKIPPED
                )
                for exclusion_id, case_id, consequence in (
                    (
                        "domestic_under_18",
                        "domestic_farm_service_before_1995",
                        "deferred",
                    ),
                    (
                        "domestic_under_18",
                        "noncash_remuneration",
                        "noncovered",
                    ),
                    (
                        "domestic_under_18",
                        "benefit_credit_transition_1994",
                        "covered_above_threshold",
                    ),
                    (
                        "domestic_pay",
                        "minor_not_principal_occupation",
                        "noncovered",
                    ),
                )
            },
            **{
                # The rows for a nonresident alien's self-employment state
                # the test that 433(c)(1)(B)(i) applies to employment too.
                # Their other cases say nothing about wages.
                (
                    "foreign_agreement",
                    "self_employment_nonresident_alien",
                    case_id,
                    consequence,
                ): Reading.SKIPPED
                for case_id, consequence in (
                    ("territorial_resident", "covered"),
                    ("cnmi_noncitizen_resident", "covered"),
                    ("nonresident_alien_individual", "noncovered"),
                    ("section_433_agreement", "covered"),
                )
            },
        }
    )
)

# Facts for which the registry's outcomes don't settle an exclusion. While
# one of these isn't false, an outcome that the exclusion doesn't apply is
# left open.
_NOT_SETTLED_BY_ROWS: Mapping[str, Condition] = MappingProxyType(
    {
        # 410(a)(8)(B) reaches all work for an electing church outside an
        # unrelated business. The family leaves ministry to the clergy rows.
        "electing_churches": Every(
            (
                FactIs(
                    "electing_church_service", ("electing_church_ministry",)
                ),
                InYears(1984, 2026),
            )
        ),
        # POMS RS 01901.320 item 3 applies the Guam exclusion in the
        # Northern Mariana Islands too. The registry's row reads Guam alone.
        "philippine_workers_in_guam": Every(
            (
                FactIs("place_of_work", ("northern_mariana_islands",)),
                FactIs("country_of_residence", ("philippines",)),
                FactIs("visa_status", ("h2",)),
            )
        ),
        # The rows' remainder doesn't show that this work is covered. For
        # active duty "while on leave without pay" 410(l)(1)(A) says that it
        # isn't employment, and 409(d) leaves other pay for active duty out
        # of wages. The same value holds service creditable for a railroad
        # annuity, to which (4)(A) says that (1) doesn't apply. Nor did (1)
        # name inactive duty training before 1988. No capture says what
        # 410(a) makes of those two.
        "federal": Every(
            (
                FactIs("government_level", ("federal",)),
                AnyOf(
                    (
                        FactIs("federal_service_kind", ("other_uniformed",)),
                        Every(
                            (
                                FactIs(
                                    "federal_service_kind",
                                    ("uniformed_inactive_training",),
                                ),
                                InYears(1968, 1987),
                            )
                        ),
                    )
                ),
            )
        ),
    }
)


# Facts for which the rows' answer that the exclusion applies isn't enough.
_NOT_ESTABLISHED_BY_ROWS: Mapping[str, Condition] = MappingProxyType(
    {
        # The clergy rows say what 411(c)(4)-(5) do, for Christian Science
        # practitioners too. 410(a)(8)(A) names ministers and members of
        # orders and doesn't name practitioners, so the rows don't show that
        # an employed practitioner's pay is out of wages.
        "ministers_and_orders": Every(
            (
                FactIs(
                    "ministerial_service", ("christian_science_practitioner",)
                ),
                Not(
                    FactIs(
                        "religious_order_service",
                        ("vowed_active", "vowed_not_active"),
                    )
                ),
            )
        ),
        # 410(a)(19) reaches service "for the period he is temporarily
        # present in the United States". Whether it reaches work done
        # outside the United States isn't settled.
        "student_exchange_visas": OUTSIDE_UNITED_STATES,
    }
)


def guards(exclusion_id: str) -> tuple[Condition, ...]:
    """The conditions under which the rows alone don't settle an exclusion."""
    return tuple(
        held[exclusion_id]
        for held in (_NOT_SETTLED_BY_ROWS, _NOT_ESTABLISHED_BY_ROWS)
        if exclusion_id in held
    )


def _by_consequence(consequence: str, step: int) -> Reading:
    if consequence == "noncovered":
        return Reading.APPLIES
    if consequence == "covered" or (
        consequence == "covered_above_threshold" and step != _PAY_STEP
    ):
        return Reading.DOES_NOT
    return Reading.OPEN


def reading(
    exclusion_id: str, rule: CoverageRule, case_id: str | None
) -> Reading:
    """What one outcome of a row says about an exclusion.

    ``case_id`` is None for the row's residual. A row whose whole question
    is open reads as open.
    """
    exclusion = _exclusion(exclusion_id)
    if rule.family not in exclusion.families:
        raise ExclusionTableError(
            f"{rule.rule_id} doesn't state the exclusion {exclusion_id}"
        )
    if rule.open_reason is not None:
        return Reading.OPEN
    if case_id is None:
        consequence = rule.residual_default["consequence"]
    else:
        consequences = {c["case_id"]: c["consequence"] for c in rule.cases}
        if case_id not in consequences:
            raise ExclusionTableError(f"no case {rule.rule_id}/{case_id}")
        consequence = consequences[case_id]
    return _READINGS.get(
        (exclusion_id, rule.family, case_id, consequence),
        _by_consequence(consequence, exclusion.step),
    )


# --- Findings -----------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class ExclusionFinding:
    """One exclusion's standing for one component, and what decided it.

    ``outcomes`` are the registry outcomes that the facts leave reachable;
    they decide if ``entries`` is empty or if they settle the exclusion
    themselves. ``entries`` are the table's entries that hold and that
    agree with the standing. ``contradicted_facts`` names recorded facts
    that a ``ruled_out`` entry denies; the standing is then ``unknown``, and
    ``entries`` holds the entries that deny them. ``rows_missing`` says that
    the registry has no row for a family on some day of the work.
    """

    exclusion_id: str
    income_year: int
    standing: Standing
    outcomes: tuple[ReachableOutcome, ...]
    entries: tuple[ExclusionEntry, ...]
    contradicted_facts: tuple[str, ...] = ()
    rows_missing: bool = False

    @property
    def entry(self) -> ExclusionEntry | None:
        """The first table entry behind the standing, or None."""
        return self.entries[0] if self.entries else None


def _exclusion(exclusion_id: object) -> Exclusion:
    if type(exclusion_id) is not str or exclusion_id not in EXCLUSIONS:
        raise UnknownExclusionError(
            f"not a listed exclusion: {exclusion_id!r}"
        )
    return EXCLUSIONS[exclusion_id]


def own_case_truths(
    exclusion_id: str,
    rule: CoverageRule,
    component: EarningsComponent,
    span: ServiceSpan,
) -> Mapping[str, Truth]:
    """A row's cases with their values, those of another exclusion false."""
    return {
        case_id: (
            Truth.FALSE
            if reading(exclusion_id, rule, case_id) is Reading.SKIPPED
            else truth
        )
        for case_id, truth in case_truths(rule, component, span).items()
    }


#: What a caller can add to an outcome that this module leaves open: every
#: way in which the outcome can read, given the exclusion's ID, the row and
#: the outcome.
Settle = Callable[[str, CoverageRule, ReachableOutcome], frozenset[Reading]]


def family_readings(
    exclusion: Exclusion,
    family: str,
    component: EarningsComponent,
    registry: CoverageRegistry,
    settle: Settle | None = None,
) -> tuple[set[Reading], list[ReachableOutcome], bool]:
    """Every reading that one family's rows still allow.

    It also gives the outcomes that the facts leave reachable, and whether
    the registry lacks a row for the year. ``lookup`` refuses a year in
    which any day has no row, so a gap outside the job's months counts too.
    """
    entry = family_entry(family, component)
    if entry is Truth.FALSE:
        return {Reading.DOES_NOT}, [], False
    readings = {Reading.DOES_NOT} if entry is Truth.UNKNOWN else set()
    try:
        rows = registry.lookup(family, component.income_year)
    except OpenRuleError:
        return readings | {Reading.OPEN}, [], False
    except NoRuleError:
        return readings | {Reading.OPEN}, [], True
    outcomes: list[ReachableOutcome] = []
    for rule, span in row_segments(rows, component):
        truths = own_case_truths(exclusion.exclusion_id, rule, component, span)
        for outcome in reachable_outcomes(rule, truths, component):
            read = reading(exclusion.exclusion_id, rule, outcome.case_id)
            if read is Reading.OPEN and settle is not None:
                readings |= settle(exclusion.exclusion_id, rule, outcome)
            else:
                readings.add(read)
            if outcome not in outcomes:
                outcomes.append(outcome)
    return readings, outcomes, False


def _rows_standing(
    exclusion: Exclusion,
    component: EarningsComponent,
    registry: CoverageRegistry,
    settle: Settle | None = None,
) -> tuple[Standing, tuple[ReachableOutcome, ...], bool]:
    """What the registry's rows alone say about an exclusion."""
    by_family = []
    outcomes: list[ReachableOutcome] = []
    missing = False
    for family in exclusion.families:
        readings, found, lacks = family_readings(
            exclusion, family, component, registry, settle
        )
        by_family.append(readings)
        outcomes.extend(found)
        missing = missing or lacks
    if {Reading.APPLIES} in by_family:
        standing = Standing.ESTABLISHED
        guard = _NOT_ESTABLISHED_BY_ROWS.get(exclusion.exclusion_id)
        if guard is not None and evaluate(guard, component) is not Truth.FALSE:
            standing = Standing.UNKNOWN
    elif all(readings == {Reading.DOES_NOT} for readings in by_family):
        standing = Standing.RULED_OUT
        guard = _NOT_SETTLED_BY_ROWS.get(exclusion.exclusion_id)
        if guard is not None and evaluate(guard, component) is not Truth.FALSE:
            standing = Standing.UNKNOWN
    else:
        standing = Standing.UNKNOWN
    return standing, tuple(outcomes), missing


def exclusion_finding(
    exclusion_id: str,
    component: EarningsComponent,
    registry: CoverageRegistry,
    table: Mapping[str, ExclusionEntry],
    settle: Settle | None = None,
) -> ExclusionFinding:
    """One exclusion's standing for a component, with what decided it.

    ``table`` is the only table applied; the reviewed one is
    ``EXCLUSION_TABLE``. Without ``settle``, a pay
    limit in a published threshold stays open.
    """
    exclusion = _exclusion(exclusion_id)
    standing, outcomes, missing = _rows_standing(
        exclusion, component, registry, settle
    )
    holding = tuple(
        entry
        for entry in table.values()
        if entry.exclusion_id == exclusion_id
        and evaluate(entry.when, component) is Truth.TRUE
    )
    denying = tuple(e for e in holding if e.denied_facts(component))
    ruling = tuple(e for e in holding if e.standing is Standing.RULED_OUT)
    contradicted: tuple[str, ...] = ()
    entries: tuple[ExclusionEntry, ...] = ()
    if denying or (ruling and standing is Standing.ESTABLISHED):
        standing = Standing.UNKNOWN
        entries = denying or ruling
        contradicted = tuple(
            sorted({n for e in entries for n in e.denied_facts(component)})
        )
    elif ruling:
        standing = Standing.RULED_OUT
        entries = ruling
    elif standing is Standing.UNKNOWN and not _has_sign(
        exclusion_id, component
    ):
        entries = holding
        if entries:
            standing = Standing.UNLIKELY
    return ExclusionFinding(
        exclusion_id=exclusion_id,
        income_year=component.income_year,
        standing=standing,
        outcomes=outcomes,
        entries=entries,
        contradicted_facts=contradicted,
        rows_missing=missing,
    )


def _has_sign(exclusion_id: str, component: EarningsComponent) -> bool:
    """Whether a recorded fact points to the exclusion."""
    return any(
        evaluate(sign, component) is Truth.TRUE
        for sign in _SIGNS.get(exclusion_id, ())
    )


def exclusion_findings(
    component: EarningsComponent,
    registry: CoverageRegistry,
    table: Mapping[str, ExclusionEntry],
) -> Mapping[str, ExclusionFinding]:
    """Every exclusion's finding, in the order of ``EXCLUSIONS``."""
    return MappingProxyType(
        {
            exclusion_id: exclusion_finding(
                exclusion_id, component, registry, table
            )
            for exclusion_id in EXCLUSIONS
        }
    )


# --- The rule for rare exclusions ---------------------------------------


def _bounded_rows(
    exclusion: Exclusion, income_year: int, registry: CoverageRegistry
) -> Iterable[CoverageRule]:
    """The year's rows under which the exclusion could reach somebody."""
    first, last = date(income_year, 1, 1), date(income_year, 12, 31)
    for rule in registry.rules:
        if (
            rule.family in exclusion.families
            and rule.effective_start <= last
            and rule.effective_end >= first
        ):
            cases = (None, *(case["case_id"] for case in rule.cases))
            readings = {
                reading(exclusion.exclusion_id, rule, case_id)
                for case_id in cases
            }
            if readings & {Reading.APPLIES, Reading.OPEN}:
                yield rule


def cited_bound(
    exclusion_id: str, income_year: int, registry: CoverageRegistry
) -> Fraction | None:
    """The registry's cited bound on an exclusion's prevalence, or None.

    Every row under which the exclusion could apply that year must cite one,
    for the same population, as a plain number between 0 and 1. The result
    is their sum, which bounds the exclusion's share whichever row applies.
    A bound in any other form can't be compared with a threshold, so it
    counts as none.
    """
    total = Fraction(0)
    populations = set()
    for rule in _bounded_rows(_exclusion(exclusion_id), income_year, registry):
        rare = rule.rare_exclusion
        candidate = None if rare is None else rare["negligible_candidate"]
        if candidate is None:
            return None
        try:
            bound = Fraction(candidate["bound"])
        except (ValueError, ZeroDivisionError):
            return None
        if not 0 <= bound <= 1:
            return None
        populations.add(candidate["population"])
        total += bound
    return total if len(populations) == 1 else None


def may_set_aside(
    finding: ExclusionFinding,
    registry: CoverageRegistry,
    rule: RareExclusionRule,
) -> bool:
    """Whether the caller's rule treats the exclusion as not applying.

    Only the negligible rule can, only for an ``unlikely`` exclusion, and
    only with a cited bound below the rule's threshold.
    """
    if type(rule) is not RareExclusionRule:
        raise SettingsError("give the rule for rare exclusions")
    if (
        rule.reading is not RareExclusionReading.NEGLIGIBLE
        or finding.standing is not Standing.UNLIKELY
    ):
        return False
    bound = cited_bound(finding.exclusion_id, finding.income_year, registry)
    return bound is not None and bound < rule.threshold


def keeps_open(
    finding: ExclusionFinding,
    registry: CoverageRegistry,
    rule: RareExclusionRule,
) -> bool:
    """Whether the exclusion could still apply under the caller's rule."""
    set_aside = may_set_aside(finding, registry, rule)
    return (
        finding.standing in (Standing.UNLIKELY, Standing.UNKNOWN)
        and not set_aside
    )


# --- Checking the table -------------------------------------------------


def check_exclusion_table(
    entries: Iterable[ExclusionEntry],
    *,
    capture_root: Path = CAPTURE_DIRECTORY,
) -> None:
    """Raise unless every citation's file has its digest and its words."""
    problems = citation_problems(
        (
            (entry.entry_id, citation)
            for entry in entries
            for citation in entry.citations
        ),
        capture_root,
    )
    if problems:
        raise ExclusionTableError("; ".join(problems))


def citation_problems(
    cited: Iterable[tuple[str, Citation]], capture_root: Path
) -> list[str]:
    """What is wrong with each named citation's file, digest or quote."""
    texts: dict[str, str] = {}
    problems = []
    for name, citation in cited:
        path = capture_root / citation.capture
        where = f"{name}: {citation.capture}"
        if citation.capture not in texts:
            try:
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                problems.append(f"{where} is missing")
                continue
            if digest != citation.sha256:
                problems.append(f"{where} has another digest")
                continue
            texts[citation.capture] = source_text(path)
        if " ".join(citation.quote.split()) not in texts[citation.capture]:
            problems.append(f"{where} lacks the words of the quote")
    return problems
