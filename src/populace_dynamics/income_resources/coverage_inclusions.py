"""Clauses that count service as employment whatever 410(a) excludes.

42 U.S.C. 410(a) lists the service that isn't employment, and one paragraph
is enough to take service out. A few clauses elsewhere put service back in.
``INCLUSIONS`` holds them, one row each:

============================ ======================= ======================
Clause                       Facts                   Years
============================ ======================= ======================
418(a)(2), State and local   ``section_218_          All
agreements                   coverage``
418a(a)(2), tribal           ``tribal_coverage_      In effect from
agreements                   agreement``, and for    October 2018; for
                             earlier work            earlier work, all
                             ``tribal_taxes_
                             timely_paid``
410(l)(1)(A), active duty    ``federal_service_      All
                             kind``
410(l)(1)(B), inactive duty  ``federal_service_      From 1988
training                     kind``
410(o), Peace Corps          ``federal_service_      All
volunteers                   kind``
410(r)(1), transfers to an   ``transferred_under_    From 1995, as the
international organization   section_3582``          registry dates it
============================ ======================= ======================

All but the last say "notwithstanding" section 410(a). Where one of them
applies, no paragraph of 410(a) excludes the service. 410(r)(1) says that
the service "shall constitute" employment and doesn't say what happens if
another paragraph excludes it, so that stays open.

What can still leave the pay out
-------------------------------

A clause makes the service employment. It doesn't by itself make the pay
wages, and ``pay_rules`` names the exclusions of step 7 that can still take
the pay out:

* **Agreements (418, 418a) and transfers (410(r)):** every rule of 409(a).
  The rule for election workers' pay isn't one of them. 410(a)(7)(F) states
  it, and 418(c)(8) lets a State's agreement set it as a term. A clause that
  overrides 410(a) sets it aside. For a State's agreement that's right only
  because ``section_218_coverage`` is about this very work, after the
  agreement's own rule for election workers. The classifier can derive that
  coverage from the rule and the year's pay. If the pay then shows only that
  some of it reaches the agreement's amount, the classifier keeps the
  exclusion open beside the clause. A transfer overrides nothing, so the
  rule stays there.
* **The Peace Corps (410(o)):** every rule of 409(a). 409(e) counts the
  amounts that it names "subject to the provisions of subsection (a)".
* **The uniformed services (410(l)):** none. 409(d) defines the wages of
  such service as basic pay, or the compensation for inactive duty training,
  "subject to the provisions of subsection (a)(1)". That is the yearly
  maximum. No other rule of 409(a) reaches the pay, so its form and its
  amount leave nothing out.

Another country's system under 433 can still keep pay out under any clause.

Two limits hold for every clause:

* Work outside the United States stays unresolved here, though the clauses
  that say "notwithstanding" reach it too.
* It says nothing about the opposite: service that no clause includes can be
  employment under 410(a) itself.

Whether the worker is an employee
---------------------------------

410(a) asks for work "by an employee". None of the clauses that say
"notwithstanding" does. An agreement can cover an elected officer
(418(b)(3)) or a tribe's council member (418a(b)(1)), whom nobody directs,
so the classifier applies the clauses before it asks for the status.

What an agreement leaves out
----------------------------

418(c)(6) says what a State's agreement "shall exclude". ``keeps_out`` names
the facts that record such work: relief work (A), a patient's or an inmate's
work (B), covered transportation service (C) and emergency work (E). (D)
adds service that any paragraph of 410(a) but (7) excludes, "other than
agricultural labor or service performed by a student". An agreement that
covers such work contradicts the statute, so the two facts settle nothing.
For farm labor and a student's service the agreement decides.

``effect`` applies (D) to one exclusion. Two things aren't settled there:
whether work is farm labor, if nobody recorded it, and whether "service
performed by a student" means any work by a person who is a student. The
second matters only if the work is under none of the student paragraphs.

(F) keeps out service that 410(a)(7)(F) already covers. Such work is
employment with or without the agreement, so it isn't listed as a
contradiction.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from pathlib import Path

from populace_dynamics.income_resources.coverage_conditions import (
    AnyOf,
    Condition,
    Every,
    FactIs,
    InYears,
    evaluate,
)
from populace_dynamics.income_resources.coverage_exclusions import (
    ExclusionTableError,
    citation_problems,
)
from populace_dynamics.income_resources.coverage_facts import (
    EXCLUSIONS,
    UNKNOWN,
    EarningsComponent,
    Truth,
    UnknownExclusionError,
)
from populace_dynamics.income_resources.coverage_rules import (
    CAPTURE_DIRECTORY,
    Citation,
)

_SECTION_409 = (
    "lii_42_409.html",
    "d37ce452924c0d10f48af5b2c8cbb96d6692c529dc633a927092af90db69107b",
    "42 U.S.C. 409",
)
_SECTION_410 = (
    "lii_42_410.html",
    "661681512a6ff124d0af432c54a0f6f1b90b66f956534086c841dc6b8e934e32",
    "42 U.S.C. 410",
)
_SECTION_418 = (
    "lii_42_418.html",
    "9f8e3440e66c41659056c6585d59bc8992e85a26c05f32c64e81484a5ce241b0",
    "42 U.S.C. 418",
)
_TRIBAL_ACT = (
    "ce1c_plaw115_243.html",
    "c2a2f7911a90bae08bf275f788fdaee5a905031aa93ce57fe6161cff156a23a5",
    "Public Law 115-243",
)

#: The first day on which a tribal agreement can be in effect. The Act was
#: approved on 20 September 2018, and 418a(c)(1) allows no effective date
#: before "the first day of the next calendar month after the month in which
#: the agreement is executed".
FIRST_TRIBAL_AGREEMENT = date(2018, 10, 1)

#: The exclusions whose own words require a student.
STUDENT_EXCLUSIONS = frozenset({"college_clubs", "students", "student_nurses"})
_PARAGRAPH_7 = frozenset({"state_local", "dc_territories"})
_FARM_LABOR = FactIs(
    "agricultural_service",
    ("seasonal_hand_harvest", "other_agricultural_labor"),
)
_A_STUDENT = FactIs(
    "enrollment", ("regularly_attending", "enrolled_not_attending")
)
# The students' rows read the agreement themselves, so they don't show that
# the paragraph describes the work.
_WORK_AS_A_STUDENT = Every(
    (
        FactIs("statutory_student_service", (True,)),
        FactIs(
            "employer_school_nexus", ("own_school", "own_school_auxiliary")
        ),
        FactIs("enrollment", ("regularly_attending",)),
    )
)


class Effect(Enum):
    """What a clause that applies does to one exclusion."""

    #: The clause includes the service although the exclusion describes it.
    INCLUDES = "includes"
    #: The clause can't reach service that the exclusion describes, so a
    #: record with both contradicts itself.
    KEPT_OUT = "kept_out"
    #: The statute or the record doesn't say.
    OPEN = "open"


@dataclass(frozen=True, kw_only=True)
class Inclusion:
    """One clause, the facts and years in which it applies, and its reach.

    ``own`` gives the exclusions whose rows in the registry already read the
    clause, each with the condition under which they do. ``overrides`` says
    that the clause applies "notwithstanding" 410(a). ``pay_rules`` names the
    exclusions of step 7 that can still take the pay out of wages.
    ``keeps_out`` names the facts that record work which the clause's own
    section leaves out, and ``only_unexcluded`` says that it leaves out
    excluded service as 418(c)(6)(D) does.
    """

    inclusion_id: str
    clause: str
    service: str
    applies: Condition
    own: Mapping[str, Condition] = field(hash=False)
    overrides: bool
    pay_rules: frozenset[str]
    citations: tuple[Citation, ...]
    keeps_out: tuple[FactIs, ...] = ()
    only_unexcluded: bool = False


_STEP_OF_PAY = 7
#: The exclusions of step 7, and those of them that 409(a) states.
_PAY_RULES = frozenset(
    name for name, row in EXCLUSIONS.items() if row.step == _STEP_OF_PAY
)
_RULES_OF_409A = _PAY_RULES - {"election_pay"}
_AGREEMENT = FactIs("section_218_coverage", ("covered",))
#: True of every component.
_ALWAYS = Every(())
_STATE_SCHOOL = FactIs(
    "government_level", ("state", "local", "state_or_local")
)

INCLUSIONS = (
    Inclusion(
        inclusion_id="state_agreement",
        clause="42 U.S.C. 418(a)(2)",
        service="Service that a Section 218 agreement covers",
        applies=_AGREEMENT,
        # The students' rows read the agreement for a State or local school
        # alone, and 418(b)(5) lets it cover some federal workers.
        own={
            "state_local": _ALWAYS,
            "election_pay": _ALWAYS,
            "students": _STATE_SCHOOL,
        },
        overrides=True,
        pay_rules=_RULES_OF_409A,
        citations=(
            Citation(
                *_SECTION_418,
                "418(a)(2)",
                "Notwithstanding section 410(a) of this title , for the "
                "purposes of this subchapter the term “employment” includes "
                "any service included under an agreement entered into under "
                "this section.",
            ),
            Citation(
                *_SECTION_418,
                "418(c)(6)(D)",
                "service (other than agricultural labor or service performed "
                "by a student) which is excluded from employment by any "
                "provision of section 410(a) of this title other than "
                "paragraph (7) of such section",
            ),
        ),
        keeps_out=(
            FactIs(
                "state_local_service_kind",
                (
                    "unemployment_relief",
                    "patient_or_inmate",
                    "temporary_emergency",
                ),
            ),
            FactIs("covered_transportation_service", (True,)),
        ),
        only_unexcluded=True,
    ),
    Inclusion(
        inclusion_id="tribal_agreement",
        clause="42 U.S.C. 418a(a)(2)",
        service="A tribal council's service under an agreement",
        applies=AnyOf(
            (
                # The value holds for all the work, and work in an earlier
                # month of 2018 contradicts it.
                Every(
                    (
                        FactIs("tribal_coverage_agreement", ("in_effect",)),
                        InYears(FIRST_TRIBAL_AGREEMENT.year, 2026),
                    )
                ),
                Every(
                    (
                        FactIs(
                            "tribal_coverage_agreement",
                            ("names_prior_period",),
                        ),
                        FactIs("tribal_taxes_timely_paid", (True,)),
                    )
                ),
            )
        ),
        own={"tribal_council": _ALWAYS},
        overrides=True,
        pay_rules=_RULES_OF_409A,
        citations=(
            Citation(
                *_TRIBAL_ACT,
                "section 2(a), 218A(a)(2) of the Social Security Act",
                "Notwithstanding section 210(a), for the purposes of this "
                "title, the term `employment' includes any service included "
                "under an agreement entered into under this section.",
            ),
        ),
    ),
    Inclusion(
        inclusion_id="uniformed_service",
        clause="42 U.S.C. 410(l)",
        service="Active duty, and inactive duty training after 1987",
        applies=AnyOf(
            (
                FactIs("federal_service_kind", ("uniformed_active_duty",)),
                Every(
                    (
                        FactIs(
                            "federal_service_kind",
                            ("uniformed_inactive_training",),
                        ),
                        InYears(1988, 2026),
                    )
                ),
            )
        ),
        own={"federal": _ALWAYS},
        overrides=True,
        pay_rules=frozenset(),
        citations=(
            Citation(
                *_SECTION_410,
                "410(l)(1)",
                "Except as provided in paragraph (4), the term “ employment ” "
                "shall, notwithstanding the provisions of subsection (a) of "
                "this section, include— (A) service performed after December "
                "1956 by an individual as a member of a uniformed service on "
                "active duty, but such term shall not include any such "
                "service which is performed while on leave without pay, and "
                "(B) service performed after December 1987 by an individual "
                "as a member of a uniformed service on inactive duty "
                "training.",
            ),
            Citation(
                *_SECTION_409,
                "409(d)",
                "to which the provisions of section 410(l)(1) of this title "
                "are applicable, the term “wages” shall, subject to the "
                "provisions of subsection (a)(1) of this section, include as "
                "such individual’s remuneration for such service only (1) "
                "his basic pay",
            ),
        ),
    ),
    Inclusion(
        inclusion_id="peace_corps",
        clause="42 U.S.C. 410(o)",
        service="A Peace Corps volunteer's service",
        applies=FactIs("federal_service_kind", ("peace_corps_volunteer",)),
        own={},
        overrides=True,
        pay_rules=_RULES_OF_409A,
        citations=(
            Citation(
                *_SECTION_410,
                "410(o)",
                "The term “ employment ” shall, notwithstanding the "
                "provisions of subsection (a), include service performed by "
                "an individual as a volunteer or volunteer leader within the "
                "meaning of the Peace Corps Act",
            ),
            Citation(
                *_SECTION_409,
                "409(e)(1)",
                "the term “wages” shall, subject to the provisions of "
                "subsection (a) of this section, include as such "
                "individual’s remuneration for such service only amounts "
                "certified as payable",
            ),
        ),
    ),
    Inclusion(
        inclusion_id="international_transfer",
        clause="42 U.S.C. 410(r)",
        service="Service after a transfer to an international organization",
        applies=Every(
            (
                FactIs("transferred_under_section_3582", (True,)),
                FactIs(
                    "international_organization_service",
                    ("designated", "not_designated"),
                ),
                InYears(1995, 2026),
            )
        ),
        own={"international_organization": _ALWAYS},
        overrides=False,
        pay_rules=_PAY_RULES,
        citations=(
            Citation(
                *_SECTION_410,
                "410(r)(1)",
                "service performed in the employ of an international "
                "organization by an individual pursuant to a transfer of "
                "such individual to such international organization pursuant "
                "to section 3582 of title 5 shall constitute “employment” if",
            ),
        ),
    ),
)


def excludes_service(exclusion_id: str) -> bool:
    """Whether 410(a) states the exclusion.

    Those of step 7 define wages, or name an amount that an agreement can
    set, and 433 isn't part of 410(a). No clause sets them aside as it sets
    aside the paragraphs of 410(a); ``leaves_pay_rule`` says which of step 7
    a clause leaves standing.
    """
    return (
        exclusion_id not in _PAY_RULES and exclusion_id != "foreign_agreement"
    )


def leaves_pay_rule(inclusion: Inclusion, exclusion_id: str) -> bool:
    """Whether an exclusion of step 7 can still take the pay out of wages.

    It's about service that the clause makes employment. An exclusion of
    another step is an error: ``effect`` answers for those.
    """
    if exclusion_id not in _PAY_RULES:
        raise UnknownExclusionError(f"not a rule on pay: {exclusion_id!r}")
    return exclusion_id in inclusion.pay_rules


def rows_read(
    inclusion: Inclusion, exclusion_id: str, component: EarningsComponent
) -> bool:
    """Whether the exclusion's own rows already read the clause here."""
    reads = inclusion.own.get(exclusion_id)
    return reads is not None and evaluate(reads, component) is Truth.TRUE


def student_question(component: EarningsComponent) -> bool:
    """Whether 418(c)(6)(D)'s words about a student can matter.

    They can unless the worker is recorded as not enrolled.
    """
    return evaluate(_A_STUDENT, component) is not Truth.FALSE


def effect_facts(component: EarningsComponent) -> frozenset[str]:
    """The unrecorded facts that would settle an effect that's open.

    There are none if only the statute's words leave it open.
    """
    read = _FARM_LABOR.facts | _A_STUDENT.facts
    if evaluate(_WORK_AS_A_STUDENT, component) is Truth.UNKNOWN:
        read |= _WORK_AS_A_STUDENT.facts
    return frozenset(n for n in read if component.fact(n) is UNKNOWN)


def effect(
    inclusion: Inclusion,
    exclusion_id: str,
    component: EarningsComponent,
    *,
    by_a_student: bool,
) -> Effect:
    """What the clause, if it applies, does to an exclusion of 410(a).

    ``by_a_student`` says that a paragraph about students is established, so
    that the work is certainly service performed by a student.
    """
    if (
        not inclusion.only_unexcluded
        or exclusion_id in _PARAGRAPH_7 | STUDENT_EXCLUSIONS
        or by_a_student
        or evaluate(_WORK_AS_A_STUDENT, component) is Truth.TRUE
    ):
        return Effect.INCLUDES
    farm = evaluate(_FARM_LABOR, component)
    if farm is Truth.TRUE:
        return Effect.INCLUDES
    if farm is Truth.FALSE and evaluate(_A_STUDENT, component) is Truth.FALSE:
        return Effect.KEPT_OUT
    return Effect.OPEN


def check_inclusions(*, capture_root: Path = CAPTURE_DIRECTORY) -> None:
    """Raise unless every citation's file has its digest and its words."""
    problems = citation_problems(
        (
            (inclusion.inclusion_id, citation)
            for inclusion in INCLUSIONS
            for citation in inclusion.citations
        ),
        capture_root,
    )
    if problems:
        raise ExclusionTableError("; ".join(problems))
