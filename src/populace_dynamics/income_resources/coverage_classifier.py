"""Whether Social Security covers one component of a worker's earnings.

``classify_component`` is a pure function. It takes one component's recorded
facts, the rule registry, the reviewed table of what a broader fact shows
about each exclusion, the rule for rare exclusions and a prior table. It
returns four probabilities over 2**20 with reason codes, and the amount that
is covered in any case. It reads no file and no survey record, and applies
no minimum or maximum that belongs to a whole person-year.

The steps are those of ``coverage_facts``: 1 to 7 hold the exclusions, and
step 8 asks about self-employment.

"Covered" means that the pay earns benefit credit. It doesn't say that the
pay was taxed. ``credit_and_tax`` marks four kinds of pay on which the acts
part, by the table ``_PARTINGS``: domestic pay under $1,000 in 1994, a
farmers' cooperative's pay under $100, the pay of a member of an exempt
religious sect, and the pay under $100 of a pension trust. Any other pay has
``NOT_ESTABLISHED``, which makes no claim about the tax. ``CreditAndTax``
names one more kind on which they part, a fishing crew's.

How a wage is decided
---------------------

1. **Facts.** Recorded facts that can't all be true settle nothing
   (``coverage_contradictions``). For an election worker, the agreement's
   rule for the group and this worker's pay give the coverage of this work.
   A recorded coverage that differs from it is a contradiction.
2. **Exclusions.** Every exclusion of steps 1 to 7 gets a standing from the
   registry's rows and the table. A pay limit is compared with annual pay as
   ``coverage_limits`` allows.
3. **Clauses that count service as employment** (``coverage_inclusions``).
   One that certainly applies sets aside the exclusions that 410(a) states,
   and the rules on pay that it doesn't leave standing. Whether the worker is
   an employee under 410(j) then doesn't matter. One that may apply keeps
   the result open only if it could still change it.
4. **A job of two kinds of work** (410(b)). If at least half of the work in
   every pay period is employment, all of it is: 410(a)'s exclusions are set
   aside, and the rules on pay stay. If more than half is excluded in every
   pay period, none of the pay is wages. A split that varies or isn't
   recorded, railroad work and longer pay periods leave the job unresolved,
   unless a rule that isn't 410(a)'s takes all of the pay out: a rule on pay,
   or another country's system.
5. **Not wages.** One established exclusion that remains takes the pay out of
   covered wages, whatever the others are. So does work that isn't an
   employee's, if no clause counts it in. That alone doesn't make the pay
   noncovered: step 8 asks whether 42 U.S.C. 411(c) counts the work as a
   trade or business, and needs its own facts.
6. **Wages.** Otherwise the pay is covered only if every exclusion is ruled
   out, or set aside by a clause, by 410(b) or by the caller's rule for rare
   ones, and the work is done inside the United States by an employee or
   under a clause that counts it in.
7. **A prior** may stand in if unrecorded facts are all that's missing.
   Every question that some value of those facts would reach is kept beside
   the first one. If one of them is an open question of law, a missing rule,
   a date in a year whose rules disagree, or the pay of a quarter, month or
   employer that nobody recorded, no prior is used. A prior's share is the
   chance that the pay isn't covered as wages. The share is noncovered only
   if step 8 says that the work isn't covered as self-employment either, and
   no clause may cover it. Otherwise it stays unresolved.

A self-employment component starts at step 8. ``covered_self_employment``
says that the service is covered. Of the families that define net earnings,
only the one for tribal fishing rights is applied, and the minimums and the
maximum aren't.

Whether the work is an employee's
---------------------------------

``EMPLOYEE`` in ``coverage_conditions`` holds the question: the status under
410(j), unless a contract of 26 U.S.C. 3508 makes the worker no employee
(410(q)). Two points of law stay open. 410(q) applies "notwithstanding any
other provision", and a clause of step 3 says the like, so a contract beside
such a clause is unresolved. And 411(c)(2) keeps service "as an employee"
out of a trade or business. Whether that reaches somebody who is no employee
under 410(j) and whose service only a clause counts as employment matters
when a rule on pay takes the pay out of wages.

An unrecorded mix of work
-------------------------

Every recorded fact holds for all the work that the amount pays for. If the
record doesn't say whether the job mixed two kinds of work, the status rests
on reading it as one kind, and so does a sure amount. The result then
carries ``MIX_OF_WORK_NOT_RECORDED``. ``unrecorded_mix`` counts the settled
results that carry it, and apart from them the unresolved ones whose sure
amount does.

Where the law decides and this classifier doesn't
-------------------------------------------------

``LEFT_OPEN`` lists the kinds of work whose status the statute settles and
this module leaves unresolved, with the clause and the reason. An
``unresolved`` there says nothing about the law. The first is the widest:
work outside the United States is employment on the terms of 410(a)'s
opening words, and the registry has no row for them.

Invariants (property tests in ``tests/income_resources``):

* The four numerators are nonnegative and sum to 2**20.
* Without a prior and under the strict rule, a status is given only if every
  way of filling the unknown facts gives it, except fillings that contradict
  a recorded fact (``contradictions`` lists why). An unrecorded mix of work
  isn't filled; the result says that it rests on one kind.
  A few records get a status although every filling contradicts them. Such a
  record can't be true, and nothing short of trying every value of its
  unknown facts shows it.
* Nothing is covered while an exclusion that could apply is open.
* One established exclusion never gives ``noncovered`` by itself.
* The order of the exclusions changes only the order of the reasons.
* An open rule, a missing fact or a missing prior gives ``unresolved`` with
  a reason and never an exception. Malformed input raises.
* A prior is used only if no filling of the unknown facts leaves a question
  that a prior can't answer.
* Raising a prior's noncovered numerator never raises the covered share.
* ``covered_in_any_case_cents`` is positive only if one pay limit is the
  component's only open question.
* A mark on credit and tax rests on recorded facts alone, and reads an
  unrecorded exemption of a sect's member as none. It never changes a status,
  and pay that is wholly noncovered is marked only if the tax was due on it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from enum import Enum
from types import MappingProxyType

from populace_dynamics.income_resources.coverage_conditions import (
    DOMESTIC_WORK,
    EMPLOYEE,
    IN_UNITED_STATES,
    NOT_AN_EMPLOYEE_UNDER_3508,
    PAY_COUNTED_UNDER_409G,
    AnyOf,
    Condition,
    CountedPay,
    Every,
    FactIs,
    InYears,
    Not,
    NotExpressed,
    ReachableOutcome,
    YearPayFromEmployer,
    Younger,
    case_truths,
    check_conditions,
    condition,
    evaluate,
    family_entry,
    family_entry_facts,
    pays_for_other_work_too,
    reachable_outcomes,
    row_segments,
)
from populace_dynamics.income_resources.coverage_contradictions import (
    ContradictionRules,
)
from populace_dynamics.income_resources.coverage_exclusions import (
    ExclusionEntry,
    ExclusionFinding,
    ExclusionTableError,
    Reading,
    Standing,
    exclusion_finding,
    family_readings,
    guards,
    may_set_aside,
    own_case_truths,
    reading,
)
from populace_dynamics.income_resources.coverage_facts import (
    EXCLUSIONS,
    PROBABILITY_DENOMINATOR,
    UNKNOWN,
    ClassifierSettings,
    ComponentClassification,
    ComponentError,
    CoverageStatus,
    CreditAndTax,
    EarningsComponent,
    Reason,
    ReasonCode,
    RemunerationType,
    ServiceSpan,
    SettingsError,
    StatusNumerators,
    Truth,
)
from populace_dynamics.income_resources.coverage_inclusions import (
    INCLUSIONS,
    STUDENT_EXCLUSIONS,
    Effect,
    Inclusion,
    effect,
    effect_facts,
    excludes_service,
    leaves_pay_rule,
    rows_read,
    student_question,
)
from populace_dynamics.income_resources.coverage_limits import (
    LimitAnswer,
    PayLimit,
    compare_annual_pay,
    counts_the_pay,
    met_under_409g,
    pay_limit,
    pay_limit_finding,
    recorded_fact_meets,
)
from populace_dynamics.income_resources.coverage_priors import (
    ExclusionStanding,
    PriorOutcome,
    PriorUse,
    use_prior,
)
from populace_dynamics.income_resources.coverage_rules import (
    CoverageRegistry,
    CoverageRule,
    NoRuleError,
    OpenRuleError,
    ThresholdUnavailableError,
)

_PAY_STEP = 7
_EMPLOYEE_FAMILY = "self_employment_employee_definition"
_BASE_FAMILY = "self_employment_base_definition"
_OFFICE_FAMILY = "self_employment_public_office"
_CLERGY_FAMILY = "clergy_religious_service"
_ELECTION_FAMILY = "election_work"
_MIXED_FAMILY = "included_and_excluded_service"

_ELECTION_PAY = "election_pay"
_PAY_RULES = frozenset(
    name for name, row in EXCLUSIONS.items() if row.step == _PAY_STEP
)
_410_B = "42 U.S.C. 410(b)"
_410_Q = "42 U.S.C. 410(q)"
_OPENING_WORDS = "42 U.S.C. 410(a), opening words"


# --- Facts that can't all be true ---------------------------------------


def _finding_contradictions(
    findings: Iterable[ExclusionFinding],
) -> list[Reason]:
    return [
        Reason(
            code=ReasonCode.FACTS_CONTRADICT,
            exclusion_id=finding.exclusion_id,
            facts=tuple(
                sorted(
                    {
                        *finding.contradicted_facts,
                        *(
                            name
                            for entry in finding.entries
                            for name in entry.when.facts
                        ),
                    }
                )
            ),
            clause=EXCLUSIONS[finding.exclusion_id].clause,
            detail=finding.entries[0].reason,
        )
        for finding in findings
        if finding.entries
        and finding.standing is Standing.UNKNOWN
        and finding.entries[0].standing is Standing.RULED_OUT
    ]


# --- Pay limits as readings ---------------------------------------------


@dataclass(frozen=True)
class _PayReading:
    """What annual pay says about one row outcome with a pay limit.

    ``later`` holds the questions that would remain, for some value of a
    fact in ``facts``, once that fact was recorded.
    """

    reading: Reading
    code: ReasonCode
    facts: tuple[str, ...] = ()
    sure_cents: int = 0
    detail: str | None = None
    later: tuple[tuple[ReasonCode, str | None], ...] = ()


_AGREEMENT_AMOUNT = (
    "The Section 218 agreement states its own amount and period for election "
    "workers, and no fact records them. section_218_coverage would settle it."
)
_AGREEMENT_BY_THE_QUARTER = (
    "The Section 218 agreement states a lower amount for election workers, "
    "which can be one for each quarter. The pay of a quarter isn't recorded."
)
#: 418(c)(8) let an agreement leave out a quarter's pay under $50 until this
#: year, and from the next a year's pay under its amount.
_LAST_QUARTERLY_YEAR = 1977
_PART_OF_THE_PAY = (
    "The limit counts the pay for one kind of work, and nothing records how "
    "much of a mixed job's amount that is."
)
_NONMEMBER_CASE = "agreement_with_lower_threshold_nonmember"
_LOWER_AMOUNT_CASES = (
    "agreement_with_lower_threshold",
    "agreement_with_lower_threshold_member",
    _NONMEMBER_CASE,
)
_TRANSFER_AS_CASH = (
    "It isn't settled whether this limit on cash pay counts a farm transfer "
    "that is economically a cash payment."
)
#: Alternatives to the farm pay limit, each with the fact that records it.
_FARM_FACTS = {
    "agricultural_time_days": "days_of_agricultural_work",
    "agricultural_employer_payroll": "farm_employer_payroll_cents",
}
_LIMIT_READINGS = {
    LimitAnswer.EVERY_PERIOD: Reading.DOES_NOT,
    LimitAnswer.NO_PERIOD: Reading.APPLIES,
    LimitAnswer.NOT_SETTLED: Reading.OPEN,
}


def _transfer_possible(component: EarningsComponent) -> bool:
    """Whether the pay can be a farm transfer that is economically cash."""
    return (
        component.fact("agricultural_service") != "none"
        and component.fact("cash_equivalent_transfer_date")
        != "no_such_transfer"
    )


def _one_limit(
    threshold_id: str,
    component: EarningsComponent,
    registry: CoverageRegistry,
) -> _PayReading:
    """Read one threshold.

    A limit on what an employer pays doesn't reach tips, and 409(g) meets an
    exempt employer's. If the facts for either aren't recorded, pay that
    fails the limit settles nothing.
    """
    try:
        if threshold_id in _FARM_FACTS:
            met = recorded_fact_meets(registry, threshold_id, component)
            if met is Truth.UNKNOWN:
                return _PayReading(
                    Reading.OPEN,
                    ReasonCode.FACT_MISSING,
                    (_FARM_FACTS[threshold_id],),
                )
            if met is Truth.TRUE:
                return _PayReading(Reading.DOES_NOT, ReasonCode.PAY_LIMIT_MET)
            return _PayReading(Reading.APPLIES, ReasonCode.PAY_LIMIT_NOT_MET)
        limit = pay_limit(registry, threshold_id, component.income_year)
    except ThresholdUnavailableError:
        return _PayReading(
            Reading.OPEN,
            ReasonCode.RULE_MISSING,
            detail=f"The registry has no {threshold_id} for the year.",
        )
    counts = counts_the_pay(limit, component)
    if counts is Truth.FALSE:
        return _PayReading(Reading.DOES_NOT, ReasonCode.NO_EXCLUSION_APPLIES)
    met = met_under_409g(limit, component)
    if met is Truth.TRUE:
        return _PayReading(Reading.DOES_NOT, ReasonCode.PAY_LIMIT_MET)
    unsaid = set() if counts is Truth.TRUE else {"tip_income"}
    if met is Truth.UNKNOWN:
        unsaid |= _missing(PAY_COUNTED_UNDER_409G, component)
    read = _by_the_amount(limit, component)
    if unsaid and read.reading is Reading.APPLIES:
        read = _PayReading(Reading.OPEN, ReasonCode.FACT_MISSING)
    if unsaid and read.code is ReasonCode.FACT_MISSING:
        read = replace(read, facts=tuple(sorted({*read.facts, *unsaid})))
    return read


def _by_the_amount(
    limit: PayLimit, component: EarningsComponent
) -> _PayReading:
    """Read a limit from the amount and the form of the pay."""
    finding = pay_limit_finding(limit, component)
    if finding.code is not ReasonCode.FACT_MISSING:
        return _PayReading(
            _LIMIT_READINGS[finding.answer],
            finding.code,
            sure_cents=finding.covered_in_any_case_cents,
            detail=(
                _PART_OF_THE_PAY
                if finding.code is ReasonCode.MIXED_WORK
                else None
            ),
        )
    # Only the form of the pay keeps the limit open: it can count all of the
    # amount or none.
    form = component.fact("pay_form")
    if form is not UNKNOWN and limit.counted is CountedPay.CASH:
        return _PayReading(
            Reading.OPEN, ReasonCode.LAW_OPEN, detail=_TRANSFER_AS_CASH
        )
    later: list[tuple[ReasonCode, str | None]] = []
    whole = compare_annual_pay(limit, component.amount_cents)
    if whole.answer is LimitAnswer.NOT_SETTLED:
        later.append((whole.code, None))
    if limit.counted is CountedPay.CASH and _transfer_possible(component):
        later.append((ReasonCode.LAW_OPEN, _TRANSFER_AS_CASH))
    return _PayReading(
        Reading.OPEN,
        ReasonCode.FACT_MISSING,
        (
            ("pay_form",)
            if form is UNKNOWN
            else ("cash_equivalent_transfer_date",)
        ),
        later=tuple(later),
    )


def _pay_reading(
    rule: CoverageRule,
    outcome: ReachableOutcome,
    component: EarningsComponent,
    registry: CoverageRegistry,
) -> _PayReading:
    """Read an outcome that a published pay limit decides.

    A row that names several thresholds lets any one of them count the pay,
    and one that names a threshold for the outcome's own case means that one.
    An agreement's lower amount for election workers is below the statutory
    one. Pay that reaches the statutory amount for a year can still hold
    quarters that the agreement leaves out. The law covers those too if the
    worker isn't a member of a retirement system, unless the position is paid
    solely by fees.
    """
    if component.remuneration_type is not RemunerationType.WAGE:
        return _PayReading(
            Reading.OPEN,
            ReasonCode.CASE_NOT_EXPRESSED,
            detail="A pay limit compares wages.",
        )
    by_case = rule.parameters.get("threshold_id_by_case", {})
    if outcome.case_id in by_case:
        names = (by_case[outcome.case_id]["threshold_id"],)
    else:
        names = rule.parameters.get("threshold_ids") or (
            rule.parameters["threshold_id"],
        )
    found = [_one_limit(name, component, registry) for name in names]
    if (
        outcome.case_id in _LOWER_AMOUNT_CASES
        and found[0].reading is Reading.APPLIES
    ):
        return _PayReading(
            Reading.OPEN,
            ReasonCode.CASE_NOT_EXPRESSED,
            detail=_AGREEMENT_AMOUNT,
        )
    if (
        outcome.case_id in _LOWER_AMOUNT_CASES
        and found[0].reading is Reading.DOES_NOT
        and not (
            outcome.case_id == _NONMEMBER_CASE
            and evaluate(_FEE_BASIS, component) is Truth.FALSE
        )
    ):
        return _PayReading(
            Reading.OPEN,
            ReasonCode.QUARTERLY_PAY_UNKNOWN,
            tuple(
                _missing(_FEE_BASIS, component)
                if outcome.case_id == _NONMEMBER_CASE
                else ()
            ),
            sure_cents=_sure_by_the_quarter(component, registry),
            detail=_AGREEMENT_BY_THE_QUARTER,
        )
    if any(each.reading is Reading.DOES_NOT for each in found):
        return next(e for e in found if e.reading is Reading.DOES_NOT)
    waiting = [each for each in found if each.reading is Reading.OPEN]
    if waiting:
        first = waiting[0]
        later = {
            *first.later,
            *((e.code, e.detail) for e in waiting[1:]),
            *(question for e in waiting[1:] for question in e.later),
        } - {(first.code, first.detail)}
        return replace(
            first,
            facts=tuple(sorted({f for e in waiting for f in e.facts})),
            later=tuple(sorted(later, key=str)),
        )
    return found[0]


def _sure_by_the_quarter(
    component: EarningsComponent, registry: CoverageRegistry
) -> int:
    """The election pay that no lower amount of an agreement leaves out.

    The pay is all that one employer paid for the work in the year, and it
    reaches the year's statutory amount. An agreement could then leave out
    only quarters under the amount of ``_LAST_QUARTERLY_YEAR``.
    """
    limit = pay_limit(
        registry, "election_remuneration_quarterly", _LAST_QUARTERLY_YEAR
    )
    return compare_annual_pay(
        limit, component.amount_cents
    ).covered_in_any_case_cents


# --- Whether the work is an employee's ----------------------------------

_NEWSPAPERS_BEFORE_1996 = (
    "It isn't settled whether newspapers and magazines were consumer "
    "products, which 26 U.S.C. 3508(b)(2)(A) asks for, before 1996."
)


@dataclass(frozen=True)
class _EmployeeStatus:
    """Whether the work is an employee's, and what leaves that open.

    ``missing`` names the facts that would settle it. ``law_open`` says what
    the law leaves open where no fact would.
    """

    is_employee: Truth
    missing: frozenset[str] = frozenset()
    law_open: str | None = None

    def reason(self, clause: str) -> Reason:
        """Why the status is open."""
        if self.missing:
            return Reason(
                code=ReasonCode.FACT_MISSING,
                facts=tuple(sorted(self.missing)),
                clause=clause,
            )
        return Reason(
            code=ReasonCode.LAW_OPEN, clause=clause, detail=self.law_open
        )


def _status_of(
    test: Condition, component: EarningsComponent
) -> _EmployeeStatus:
    truth = evaluate(test, component)
    missing = frozenset(_missing(test, component))
    law_open = None
    if truth is Truth.UNKNOWN and not missing:
        law_open = _NEWSPAPERS_BEFORE_1996
    return _EmployeeStatus(truth, missing, law_open)


# --- Step 8 -------------------------------------------------------------


class _Answer(Enum):
    COVERED = "covered"
    NONCOVERED = "noncovered"
    OPEN = "open"


@dataclass
class _Answers:
    """What one family can still say, and what keeps it from saying more."""

    clause: str
    found: set[_Answer] = field(default_factory=set)
    missing: set[str] = field(default_factory=set)
    law_open: list[tuple[str, str | None]] = field(default_factory=list)
    decided_by: list[tuple[str, str | None]] = field(default_factory=list)
    no_rule: bool = False
    detail: str | None = None


@dataclass(frozen=True)
class _SelfEmployment:
    """Step 8's status, or None with the reasons that keep it open."""

    status: CoverageStatus | None
    reasons: tuple[Reason, ...]


#: The exclusion that describes the service in each case of the row for
#: 411(c)(2). The fee-basis case has none.
_SERVICE_EXCLUSIONS = {
    "adult_fixed_price_vendor": "newspaper_sellers",
    "sharefarmer": "share_farmers",
    "us_citizen_foreign_government": "foreign_government",
    "us_citizen_international_organization": "international_organization",
    "ministry_or_order_duties": "ministers_and_orders",
    "small_boat_fishing": "fishing_crews",
    "electing_church_employee": "electing_churches",
    "fee_basis_state_local_position": None,
}
#: Cases whose words don't show that the paragraph of 410(a) describes the
#: service: a transfer under 410(r), and the fishing rows' own conditions.
_ASK_THE_EXCLUSION = frozenset(
    {"us_citizen_international_organization", "small_boat_fishing"}
)
#: Families that apply to any self-employment, with the clause of each and
#: the exclusion that, if set aside as rare, sets the family aside too.
_GENERAL_FAMILIES = (
    ("self_employment_railroad_service", "42 U.S.C. 411(c)(3)", "railroad"),
    (_CLERGY_FAMILY, "42 U.S.C. 411(c)(4)-(5)", "ministers_and_orders"),
    ("self_employment_church_sect_exemption", "42 U.S.C. 411(c)(6)", None),
    ("self_employment_nonresident_alien", "42 U.S.C. 411(b)", None),
    (_OFFICE_FAMILY, "42 U.S.C. 411(c)(1)", None),
    (
        "self_employment_treaty_fishing",
        "42 U.S.C. 411(a)(14)",
        "fishing_rights_pay",
    ),
)
_NET_EARNINGS_NOTE = (
    "The service is covered. The other rules for net earnings, the minimums "
    "and the maximum aren't applied."
)


def _unrecorded(
    names: Iterable[str], component: EarningsComponent
) -> set[str]:
    return {name for name in names if component.fact(name) is UNKNOWN}


def _missing(test: Condition, component: EarningsComponent) -> set[str]:
    """The facts whose absence leaves a condition unknown.

    A part of the condition that is settled lacks nothing. A worker who
    reaches an age limit during the year has a recorded age, and still lacks
    the date.
    """
    if evaluate(test, component) is not Truth.UNKNOWN:
        return set()
    parts = test.children()
    if parts:
        return set().union(*(_missing(part, component) for part in parts))
    if isinstance(test, Younger) and component.fact("age") == test.age:
        return {"age"}
    return _unrecorded(test.facts, component)


def _answer(outcome: ReachableOutcome) -> _Answer:
    if outcome.consequence == "deferred":
        # The one deferral in these families is to the rows for a vow of
        # poverty. 411(c)'s last sentence keeps such work out of a trade or
        # business whatever the order elects.
        return _Answer.NONCOVERED
    return {
        "covered": _Answer.COVERED,
        "noncovered": _Answer.NONCOVERED,
    }.get(outcome.consequence, _Answer.OPEN)


def _family_answers(
    family: str,
    clause: str,
    component: EarningsComponent,
    registry: CoverageRegistry,
) -> _Answers:
    """What a self-employment family's rows can still say."""
    answers = _Answers(clause)
    entry = family_entry(family, component)
    if entry is not Truth.TRUE:
        answers.found.add(_Answer.COVERED)
        if entry is Truth.FALSE:
            return answers
        answers.missing |= _unrecorded(family_entry_facts(family), component)
    try:
        rows = registry.lookup(family, component.income_year)
    except OpenRuleError:
        answers.found.add(_Answer.OPEN)
        answers.law_open += _open_rows(family, component.income_year, registry)
        return answers
    except NoRuleError:
        answers.found.add(_Answer.OPEN)
        answers.no_rule = True
        return answers
    for rule, span in row_segments(rows, component):
        truths = case_truths(rule, component, span)
        for outcome in reachable_outcomes(rule, truths):
            _note(answers, outcome, component)
            answers.found.add(_answer(outcome))
    return answers


def _note(
    answers: _Answers, outcome: ReachableOutcome, component: EarningsComponent
) -> None:
    """Record what an outcome rests on."""
    where = (outcome.rule_id, outcome.case_id)
    if outcome.truth is Truth.UNKNOWN:
        answers.missing |= _missing(condition(*where), component)
    if outcome.open_question and where not in answers.law_open:
        answers.law_open.append(where)
    if where not in answers.decided_by:
        answers.decided_by.append(where)


def _described(
    exclusion_id: str,
    findings: Mapping[str, ExclusionFinding],
    set_aside: frozenset[str],
) -> Truth:
    """Whether a paragraph of 410(a) describes the service."""
    standing = findings[exclusion_id].standing
    if standing is Standing.RULED_OUT or exclusion_id in set_aside:
        return Truth.FALSE
    if standing is Standing.ESTABLISHED:
        return Truth.TRUE
    return Truth.UNKNOWN


def _employee_answers(
    component: EarningsComponent,
    registry: CoverageRegistry,
    status: _EmployeeStatus,
    findings: Mapping[str, ExclusionFinding],
    set_aside: frozenset[str],
) -> _Answers:
    """Whether 411(c)(2) keeps the work out of a trade or business."""
    answers = _Answers("42 U.S.C. 411(c)(2)")
    try:
        rows = registry.lookup(_EMPLOYEE_FAMILY, component.income_year)
    except OpenRuleError:
        answers.found.add(_Answer.OPEN)
        return answers
    except NoRuleError:
        answers.found.add(_Answer.OPEN)
        answers.no_rule = True
        return answers
    for rule, span in row_segments(rows, component):
        truths = dict(case_truths(rule, component, span))
        truths["not_employee_service"] = status.is_employee.negate()
        for case_id in _ASK_THE_EXCLUSION & truths.keys():
            # 411(c)(2) lists its exceptions side by side. One whose
            # paragraph doesn't describe the service leaves the later ones.
            if truths[case_id] is Truth.TRUE:
                truths[case_id] = _described(
                    _SERVICE_EXCLUSIONS[case_id], findings, set_aside
                )
        for outcome in reachable_outcomes(rule, truths):
            case_id = outcome.case_id
            if case_id is None:
                _note(answers, outcome, component)
                answers.found.add(_Answer.NONCOVERED)
                continue
            if case_id == "not_employee_service":
                if status.is_employee is Truth.UNKNOWN:
                    answers.missing |= status.missing
                if status.law_open:
                    answers.law_open.append((rule.rule_id, case_id))
                    answers.detail = status.law_open
                base = _family_answers(
                    _BASE_FAMILY, "42 U.S.C. 411(a)", component, registry
                )
                answers.found |= base.found
                answers.missing |= base.missing
                answers.decided_by += base.decided_by
                answers.no_rule |= base.no_rule
                continue
            exclusion_id = _SERVICE_EXCLUSIONS[case_id]
            standing = (
                None
                if exclusion_id is None
                else findings[exclusion_id].standing
            )
            out = standing is Standing.RULED_OUT or exclusion_id in set_aside
            if outcome.truth is Truth.UNKNOWN and out:
                continue
            _note(answers, outcome, component)
            answers.found.add(_Answer.COVERED)
            if case_id in _ASK_THE_EXCLUSION and (
                standing is not Standing.ESTABLISHED
            ):
                cause = _explain(findings[exclusion_id], component, registry)
                for reason in cause.reasons:
                    answers.missing |= set(reason.facts)
                    if reason.code is ReasonCode.LAW_OPEN:
                        answers.law_open.append(
                            (reason.rule_id, reason.case_id)
                        )
    return answers


def _self_employment(
    component: EarningsComponent,
    registry: CoverageRegistry,
    status: _EmployeeStatus,
    findings: Mapping[str, ExclusionFinding],
    set_aside: frozenset[str],
) -> _SelfEmployment:
    """Step 8: whether the service is covered as self-employment.

    Any one family that keeps the work out of self-employment settles that.
    Coverage needs every family's answer.
    """
    every = [
        _employee_answers(component, registry, status, findings, set_aside)
    ]
    for family, clause, exclusion_id in _GENERAL_FAMILIES:
        if exclusion_id not in set_aside:
            every.append(_family_answers(family, clause, component, registry))
    out = [a for a in every if a.found == {_Answer.NONCOVERED}]
    if out:
        rule_id, case_id = out[0].decided_by[0]
        return _SelfEmployment(
            CoverageStatus.NONCOVERED,
            (
                Reason(
                    code=ReasonCode.EXCLUSION_ESTABLISHED,
                    rule_id=rule_id,
                    case_id=case_id,
                    clause=out[0].clause,
                    detail="The work isn't covered as self-employment.",
                ),
            ),
        )
    if all(a.found == {_Answer.COVERED} for a in every):
        rule_id, case_id = every[0].decided_by[0]
        return _SelfEmployment(
            CoverageStatus.COVERED_SELF_EMPLOYMENT,
            (
                Reason(
                    code=ReasonCode.COVERED_AS_SELF_EMPLOYMENT,
                    rule_id=rule_id,
                    case_id=case_id,
                    clause=every[0].clause,
                    detail=_NET_EARNINGS_NOTE,
                ),
            ),
        )
    reasons = []
    for answers in every:
        if answers.found == {_Answer.COVERED}:
            continue
        if answers.missing:
            code = ReasonCode.SELF_EMPLOYMENT_FACTS_MISSING
        elif answers.no_rule:
            code = ReasonCode.RULE_MISSING
        elif answers.law_open:
            code = ReasonCode.LAW_OPEN
        else:
            code = ReasonCode.SELF_EMPLOYMENT_FACTS_MISSING
        rule_id, case_id = (
            answers.law_open[0]
            if code is ReasonCode.LAW_OPEN
            else (None, None)
        )
        reasons.append(
            Reason(
                code=code,
                rule_id=rule_id,
                case_id=case_id,
                facts=tuple(sorted(answers.missing)),
                clause=answers.clause,
                detail=(
                    answers.detail if code is ReasonCode.LAW_OPEN else None
                ),
            )
        )
    return _SelfEmployment(None, tuple(reasons))


# --- Why an exclusion is open -------------------------------------------


@dataclass(frozen=True)
class _Cause:
    """Why an exclusion is open, and the amount sure to pass its limit.

    ``reasons`` holds every question that some way of filling the unknown
    facts can reach. The first is what the record lacks now. The others can
    remain once it's recorded.
    """

    reasons: tuple[Reason, ...]
    sure_cents: int = 0

    @property
    def a_prior_can_answer(self) -> bool:
        """Whether no reachable question is one that a prior can't answer."""
        return all(r.code in _PRIOR_CAN_ANSWER for r in self.reasons)


#: What a prior can stand in for: facts that nobody recorded. An open
#: question of law or a missing rule isn't one. Nor is the date of work in a
#: year whose rules disagree, or the pay of each quarter or month: those
#: components stay unresolved.
_PRIOR_CAN_ANSWER = frozenset(
    {
        ReasonCode.FACT_MISSING,
        ReasonCode.EXCLUSION_NOT_RULED_OUT,
        ReasonCode.CASE_NOT_EXPRESSED,
    }
)


@dataclass
class _Open:
    """What an exclusion's rows still turn on."""

    missing: set[str] = field(default_factory=set)
    law_open: list[tuple[str, str | None]] = field(default_factory=list)
    unexpressed: list[tuple[str, str, str]] = field(default_factory=list)
    pay: dict[tuple[str, str | None], _PayReading] = field(
        default_factory=dict
    )
    segments: dict[str, list[_Segment]] = field(default_factory=dict)
    outcomes: set[tuple[str, str | None]] = field(default_factory=set)
    pay_questions: dict[tuple[ReasonCode, str | None], None] = field(
        default_factory=dict
    )


@dataclass(frozen=True)
class _Segment:
    """What a row can say for one run of days.

    ``rests_on`` holds each reachable outcome's condition as those days
    leave it, with how the outcome reads. Two segments with the same one
    give the same answer whatever the unknown facts are.
    """

    readings: frozenset[Reading]
    rests_on: tuple[object, ...]


def _as_left(
    test: Condition, component: EarningsComponent, span: ServiceSpan
) -> object:
    """A condition with every settled part replaced by its value."""
    truth = evaluate(test, component, span)
    if truth is not Truth.UNKNOWN:
        return truth
    parts = test.children()
    if not parts:
        return test
    return type(test), tuple(_as_left(p, component, span) for p in parts)


def _dates_disagree(parts: list[_Segment]) -> bool:
    """Whether two parts of the year certainly have opposite answers."""
    readings = [part.readings for part in parts]
    return {Reading.APPLIES} in readings and {Reading.DOES_NOT} in readings


def _dates_could_disagree(parts: list[_Segment]) -> bool:
    """Whether some filling could give two parts of the year opposite ones."""
    return any(
        Reading.APPLIES in one.readings
        and Reading.DOES_NOT in other.readings
        and one.rests_on != other.rests_on
        for one in parts
        for other in parts
    )


def _pay_questions(
    tree: Condition, component: EarningsComponent, span: ServiceSpan
) -> list[tuple[ReasonCode, str | None]]:
    """What a case's own amounts still turn on besides unrecorded facts."""
    found: list[tuple[ReasonCode, str | None]] = []
    for node in tree.walk():
        if (
            not isinstance(node, YearPayFromEmployer)
            or evaluate(node, component, span) is not Truth.UNKNOWN
        ):
            continue
        if component.all_counted_pay_of_one_employer is not True:
            found.append((ReasonCode.EMPLOYER_PAY_INCOMPLETE, None))
        else:
            if node.work is not None and pays_for_other_work_too(
                node.work, component
            ):
                found.append((ReasonCode.MIXED_WORK, _PART_OF_THE_PAY))
            form = component.fact("pay_form")
            if node.counted is CountedPay.CASH and (
                form == "cash_equivalent_transfer"
                or (form is UNKNOWN and _transfer_possible(component))
            ):
                found.append((ReasonCode.LAW_OPEN, _TRANSFER_AS_CASH))
    return found


def _open_rows(
    family: str, income_year: int, registry: CoverageRegistry
) -> list[tuple[str, None]]:
    """The family's rows of the year whose whole question is open."""
    return [
        (rule.rule_id, None)
        for rule in registry.rules
        if rule.family == family
        and rule.open_reason is not None
        and rule.effective_start.year <= income_year <= rule.effective_end.year
    ]


def _gather_fees(
    where: tuple[str, str | None], component: EarningsComponent, seen: _Open
) -> None:
    """Add what a position paid solely by fees turns on (``_fee_readings``)."""
    if evaluate(_SYSTEM_MEMBER, component) is Truth.TRUE:
        return
    elected = evaluate(_ELECTED_OUT, component)
    if elected is Truth.UNKNOWN:
        seen.missing |= _missing(_ELECTED_OUT, component)
    if elected is not Truth.FALSE:
        seen.law_open.append(where)


def _gather(
    exclusion_id: str,
    family: str,
    component: EarningsComponent,
    registry: CoverageRegistry,
    seen: _Open,
) -> None:
    """Add what one family's rows turn on for an exclusion."""
    settle = _settler(component, registry)
    entry = family_entry(family, component)
    if entry is Truth.FALSE:
        return
    if entry is Truth.UNKNOWN:
        seen.missing |= _unrecorded(family_entry_facts(family), component)
    try:
        rows = registry.lookup(family, component.income_year)
    except OpenRuleError:
        seen.law_open += _open_rows(family, component.income_year, registry)
        return
    except NoRuleError:
        return
    for rule, span in row_segments(rows, component):
        found: set[Reading] = set()
        rests_on: list[object] = []
        truths = own_case_truths(exclusion_id, rule, component, span)
        for outcome in reachable_outcomes(rule, truths, component):
            read = reading(exclusion_id, rule, outcome.case_id)
            where = (rule.rule_id, outcome.case_id)
            seen.outcomes.add(where)
            says = (
                frozenset({read})
                if read is not Reading.OPEN
                else settle(exclusion_id, rule, outcome)
            )
            found |= says
            left: object = outcome.truth
            if outcome.truth is Truth.UNKNOWN:
                tree = condition(*where)
                left = _as_left(tree, component, span)
                seen.missing |= _missing(tree, component)
                seen.pay_questions.update(
                    dict.fromkeys(_pay_questions(tree, component, span))
                )
                seen.unexpressed.extend(
                    (*where, node.reason)
                    for node in tree.walk()
                    if isinstance(node, NotExpressed)
                )
            rests_on.append((left, says))
            if read is not Reading.OPEN:
                continue
            if outcome.open_question:
                seen.law_open.append(where)
            elif _has_pay_limit(exclusion_id, outcome):
                seen.pay[where] = _pay_reading(
                    rule, outcome, component, registry
                )
                seen.missing |= set(seen.pay[where].facts)
            elif outcome.defers_to == (_ELECTION_FAMILY,):
                _gather(
                    _ELECTION_PAY, _ELECTION_FAMILY, component, registry, seen
                )
                seen.missing |= _missing(_FEE_BASIS, component)
                if evaluate(_FEE_BASIS, component) is not Truth.FALSE:
                    _gather_fees(where, component, seen)
            elif outcome.defers_to == (_OFFICE_FAMILY,):
                _gather_fees(where, component, seen)
            else:
                seen.law_open.append(where)
        seen.segments.setdefault(family, []).append(
            _Segment(frozenset(found), tuple(rests_on))
        )


def _explain(
    finding: ExclusionFinding,
    component: EarningsComponent,
    registry: CoverageRegistry,
) -> _Cause:
    """Name everything that keeps an exclusion open.

    First comes what the record lacks as it stands, in this order: a missing
    rule, a fact that isn't recorded, an open rule, rules of one year that
    disagree, a pay limit, and words that no fact expresses. Then come the
    questions that could remain once the facts were recorded.
    """
    exclusion_id = finding.exclusion_id
    exclusion = EXCLUSIONS[exclusion_id]
    seen = _Open()
    for family in exclusion.families:
        _gather(exclusion_id, family, component, registry, seen)
    guarded = False
    for guard in guards(exclusion_id):
        truth = evaluate(guard, component)
        guarded |= truth is not Truth.FALSE
        if truth is Truth.UNKNOWN:
            seen.missing |= _missing(guard, component)
    parts = seen.segments.values()
    waiting = {
        where: each
        for where, each in seen.pay.items()
        if each.reading is Reading.OPEN
    }

    def why(code: ReasonCode, **more) -> Reason:
        return Reason(
            code=code,
            exclusion_id=exclusion_id,
            clause=exclusion.clause,
            **more,
        )

    found: list[Reason] = []
    facts = tuple(sorted(seen.missing))
    if finding.standing is Standing.UNLIKELY:
        found.append(
            why(
                ReasonCode.EXCLUSION_NOT_RULED_OUT,
                facts=facts,
                detail=finding.entries[0].reason,
            )
        )
    if finding.rows_missing:
        found.append(why(ReasonCode.RULE_MISSING))
    if facts and finding.standing is not Standing.UNLIKELY:
        found.append(why(ReasonCode.FACT_MISSING, facts=facts))
    found += [
        why(ReasonCode.LAW_OPEN, rule_id=rule_id, case_id=case_id)
        for rule_id, case_id in seen.law_open
    ]
    if any(map(_dates_disagree, parts)):
        found.append(why(ReasonCode.MIDYEAR_RULES_DISAGREE))
    found += [
        why(each.code, rule_id=rule_id, case_id=case_id, detail=each.detail)
        for (rule_id, case_id), each in waiting.items()
        if each.code is not ReasonCode.FACT_MISSING
    ]
    found += [
        why(
            ReasonCode.CASE_NOT_EXPRESSED,
            rule_id=rule_id,
            case_id=case_id,
            detail=words,
        )
        for rule_id, case_id, words in seen.unexpressed
    ]
    found += [why(code, detail=detail) for code, detail in seen.pay_questions]
    if guarded or not found:
        found.append(
            why(
                ReasonCode.LAW_OPEN,
                detail="The registry's rows don't settle whether the "
                "paragraph reaches this work.",
            )
        )
    if any(map(_dates_could_disagree, parts)):
        found.append(why(ReasonCode.MIDYEAR_RULES_DISAGREE))
    found += [
        why(code, rule_id=rule_id, case_id=case_id, detail=detail)
        for (rule_id, case_id), each in waiting.items()
        for code, detail in each.later
    ]
    reasons = tuple(dict.fromkeys(found))
    sure = 0
    if len(waiting) == len(seen.outcomes) == len(reasons) == 1:
        sure = next(iter(waiting.values())).sure_cents
    return _Cause(reasons, sure)


#: Outcomes on the certificate of a 501(c)(3) organization. Its pay limit is
#: that of every exempt organization, whatever becomes of the certificate:
#: 410(a)(10)(A) to 1977, and then 409(a)(14).
_CERTIFICATE_CASES = frozenset(
    {
        "deemed_waiver_k4c_period",
        "deemed_waiver_later_hires_partly_paid",
        "deemed_waiver_unreached_employee",
        "waiver_nonconcurring_existing_employee",
        "no_effective_waiver",
    }
)


def _has_pay_limit(exclusion_id: str, outcome: ReachableOutcome) -> bool:
    """Whether the row's pay limit decides an outcome for an exclusion."""
    return EXCLUSIONS[exclusion_id].step == _PAY_STEP and (
        outcome.consequence == "covered_above_threshold"
        or (
            exclusion_id == "nonprofit_pay"
            and outcome.case_id in _CERTIFICATE_CASES
        )
    )


_ELECTED_OUT = FactIs("public_office_1968_exemption_election", (True,))
_FEE_BASIS = FactIs("public_office_fee_basis", (True,))
_SYSTEM_MEMBER = FactIs(
    "public_retirement_system_participation", ("qualified_member",)
)


def _fee_readings(component: EarningsComponent) -> set[Reading]:
    """How 410(a)(7)(F)(v) reads for a position paid solely by fees.

    It keeps the position out of employment if 411(c)(2)(E) treats it as a
    trade or business. Only the 1968 election leaves that open. It doesn't
    matter for a member of a retirement system, whose work 410(a)(7)(F)
    doesn't cover with or without the fees.
    """
    if (
        evaluate(_SYSTEM_MEMBER, component) is Truth.TRUE
        or evaluate(_ELECTED_OUT, component) is Truth.FALSE
    ):
        return {Reading.APPLIES}
    return {Reading.OPEN}


def _settler(
    component: EarningsComponent, registry: CoverageRegistry
) -> Callable[[str, CoverageRule, ReachableOutcome], frozenset[Reading]]:
    """Read the outcomes that the exclusion module leaves to its caller."""

    def settle(
        exclusion_id: str, rule: CoverageRule, outcome: ReachableOutcome
    ) -> frozenset[Reading]:
        if _has_pay_limit(exclusion_id, outcome):
            found = _pay_reading(rule, outcome, component, registry)
            return frozenset({found.reading})
        if outcome.defers_to == (_ELECTION_FAMILY,):
            # 410(a)(7)(F)(iv) leaves the pay of an election worker outside
            # an agreement to the election rows, limit included.
            found, _, _ = family_readings(
                EXCLUSIONS["election_pay"],
                _ELECTION_FAMILY,
                component,
                registry,
                settle,
            )
            # (v) stands beside (iv): fees alone keep the worker out,
            # whatever the pay.
            fees = evaluate(_FEE_BASIS, component)
            if fees is Truth.FALSE:
                return frozenset(found)
            by_fees = _fee_readings(component)
            if fees is Truth.UNKNOWN or by_fees == {Reading.OPEN}:
                by_fees |= found
            return frozenset(by_fees)
        if outcome.defers_to == (_OFFICE_FAMILY,):
            return frozenset(_fee_readings(component))
        return frozenset({Reading.OPEN})

    return settle


# --- Election workers under an agreement --------------------------------

_ELECTION_WORKER = Every(
    (
        FactIs("election_work", (True,)),
        FactIs("government_level", ("state", "local", "state_or_local")),
    )
)


def _with_election_coverage(
    component: EarningsComponent, registry: CoverageRegistry
) -> tuple[EarningsComponent, tuple[Reason, ...], frozenset[str]]:
    """Read an agreement's rule for election workers into this work's pay.

    ``election_worker_agreement_term`` says which of the group's election
    workers the agreement includes. With this worker's pay it says whether
    the agreement covers this work, which is ``section_218_coverage``. The
    result holds the component with that coverage, the reason if a recorded
    coverage can't be true, and the exclusion that stays open although the
    agreement applies.

    If the statutory amount is the rule, pay that reaches it is covered and
    pay under it isn't. Before 1978 that amount is one for each quarter, so
    annual pay can show that some of the pay is covered and not how much. The
    coverage then applies, and the limit stays open. From 1978 it's one for
    the year, and an agreement's lower amount can still be one for each
    quarter (POMS SL 30001.357 C). So the same holds under a lower amount.
    """
    unchanged = (component, (), frozenset())
    term = component.fact("election_worker_agreement_term")
    if (
        component.remuneration_type is not RemunerationType.WAGE
        or evaluate(_ELECTION_WORKER, component) is not Truth.TRUE
        or term not in ("statutory_amount", "lower_amount")
    ):
        return unchanged
    try:
        rows = registry.lookup(_ELECTION_FAMILY, component.income_year)
    except (NoRuleError, OpenRuleError):
        return unchanged
    names = {rule.parameters["threshold_id"] for rule in rows}
    if len(names) != 1:
        return unchanged
    limit = _one_limit(names.pop(), component, registry)
    computed = None
    sure = limit.sure_cents
    if limit.reading is Reading.DOES_NOT and term == "lower_amount":
        sure = _sure_by_the_quarter(component, registry)
        computed = "covered" if sure else None
    elif limit.reading is Reading.DOES_NOT or sure:
        computed = "covered"
    elif limit.reading is Reading.APPLIES and term == "statutory_amount":
        computed = "not_covered"
    recorded = component.fact("section_218_coverage")
    if computed is None or recorded == computed:
        return unchanged
    if recorded is not UNKNOWN:
        return (
            component,
            (
                Reason(
                    code=ReasonCode.FACTS_CONTRADICT,
                    facts=(
                        "election_worker_agreement_term",
                        "section_218_coverage",
                    ),
                    clause="42 U.S.C. 418(c)(8)",
                    detail="The agreement's rule for election workers and "
                    "this worker's pay give the other coverage.",
                ),
            ),
            frozenset(),
        )
    return (
        component.with_facts({"section_218_coverage": computed}),
        (),
        frozenset({_ELECTION_PAY} if sure else ()),
    )


# --- A job of two kinds of work -----------------------------------------


@dataclass(frozen=True)
class _Split:
    """What 410(b) makes of a job that mixes two kinds of work.

    ``employment`` is true if it counts all the work as employment, false if
    it counts none, and unknown if it settles nothing here.
    """

    employment: Truth
    reason: Reason


def _split(
    component: EarningsComponent, registry: CoverageRegistry
) -> _Split | None:
    """Read the split of a job that mixes two kinds of work, or None.

    The row counts a pay period alike. A split that puts every pay period on
    one side therefore settles all the work. One that varies, or that nobody
    recorded, doesn't, and neither does a job that 410(b) doesn't reach.
    An unrecorded mix says nothing here; ``classify`` marks a status that
    rests on it.
    """
    if component.fact("mixed_work_in_job") in (UNKNOWN, "one_kind"):
        return None
    employment = Truth.UNKNOWN
    rule_id = case_id = None
    try:
        rows = registry.lookup(_MIXED_FAMILY, component.income_year)
    except (NoRuleError, OpenRuleError):
        rows = ()
    for rule in rows:
        outcomes = reachable_outcomes(rule, case_truths(rule, component))
        rule_id = rule.rule_id
        if len(outcomes) == 1:
            case_id = outcomes[0].case_id
            employment = {
                "covered": Truth.TRUE,
                "noncovered": Truth.FALSE,
            }.get(outcomes[0].consequence, Truth.UNKNOWN)
        if case_id is None:
            # The row's remainder leaves each service its own result.
            employment = Truth.UNKNOWN
    code, detail = {
        Truth.TRUE: (
            ReasonCode.COVERAGE_ESTABLISHED,
            "At least half of the work in every pay period is employment, "
            "so all of it is.",
        ),
        Truth.FALSE: (
            ReasonCode.EXCLUSION_ESTABLISHED,
            "More than half of the work in every pay period is excluded, so "
            "none of it is employment.",
        ),
        Truth.UNKNOWN: (ReasonCode.MIXED_WORK, None),
    }[employment]
    return _Split(
        employment,
        Reason(
            code=code,
            rule_id=rule_id,
            case_id=case_id,
            facts=("mixed_work_in_job",),
            clause=_410_B,
            detail=detail,
        ),
    )


# --- What stays open though the law decides -----------------------------


@dataclass(frozen=True, kw_only=True)
class LeftOpen:
    """A kind of work that the statute settles and this module doesn't."""

    work: str
    clause: str
    why: str


#: ``unresolved`` in these cases isn't the law's answer.
LEFT_OPEN: Mapping[str, LeftOpen] = MappingProxyType(
    {
        "work_outside_the_united_states": LeftOpen(
            work="Work abroad, or on a vessel or aircraft outside the United "
            "States, for a citizen or resident with an American employer, "
            "on an American craft, under an agreement of 433, or under a "
            "clause that counts service as employment notwithstanding "
            "410(a).",
            clause="42 U.S.C. 410(a)(A)(ii), (B) and (C)",
            why="The registry has no row for the opening words of 410(a).",
        ),
        "fishing_shares_of_1976_treated_as_fica": LeftOpen(
            work="A fishing crew member's share of the catch in 1976, for "
            "work before 4 October, that the owner or operator treated as "
            "subject to FICA tax.",
            clause="Public Law 94-455 section 1207(f)(4)(B), as amended by "
            "Public Law 95-600 section 701(z)",
            why="The share is wages if it was received before 4 October 1976 "
            "and self-employment income from then on. No fact records the "
            "day.",
        ),
        "legislative_staff": LeftOpen(
            work="An employee of the legislative branch from 1984.",
            clause="42 U.S.C. 410(a)(5)(G)",
            why="No fact records who was under the retirement system on 31 "
            "December 1983, took a lump sum or left the system.",
        ),
        "excluded_work_for_the_district_of_columbia": LeftOpen(
            work="Work for the District of Columbia by a patient or inmate "
            "of a hospital or penal institution, by a student employee under "
            "5 U.S.C. 5351(2) of its hospitals, clinics or laboratories "
            "other than an intern or a resident, by a temporary worker in an "
            "emergency, or by a member of a board, committee or council paid "
            "by the meeting or another fee. 410(a)(7) excludes it.",
            clause="42 U.S.C. 410(a)(7)(D)(i)-(iv)",
            why="The registry has one row for the governments of the "
            "District and the territories, and that row is open in every "
            "year. No fact records which of these kinds the work is.",
        ),
        "electing_church_and_electing_order": LeftOpen(
            work="A member under a vow of poverty, in an order that elected "
            "coverage, who works for a church that elected out.",
            clause="42 U.S.C. 410(a)(8)(B)",
            why="The registry leaves ministry for an electing church to the "
            "rows for ministers.",
        ),
        "uniformed_pay_other_than_basic_pay": LeftOpen(
            work="Unpaid leave from active duty in a uniformed service, and "
            "pay for active duty or for inactive duty training that 409(d) "
            "doesn't name, such as an allowance.",
            clause="42 U.S.C. 409(d) and 410(l)(1)(A)",
            why="The one value for them, other_uniformed, also holds service "
            "creditable for a railroad annuity and training before 1988. No "
            "capture settles those.",
        ),
        "mixed_work_outside_410b": LeftOpen(
            work="A job that mixes excluded work with other work, if some of "
            "it is railroad work or if the employer ordinarily pays for more "
            "than 31 days at a time or for no regular period.",
            clause="42 U.S.C. 410(b)",
            why="Each kind of work then keeps its own result, and nothing "
            "says how much of the amount pays for which. Two components, one "
            "for each kind, would settle it.",
        ),
    }
)


# --- Where the credit and the tax part ----------------------------------


@dataclass(frozen=True, kw_only=True)
class _Parting:
    """Pay that the acts credit and tax differently.

    ``of_wages`` says that the entry speaks only of pay that can be covered
    as wages.
    """

    mark: CreditAndTax
    pay: Condition
    of_wages: bool
    clause: str
    detail: str

    def reason(self) -> Reason:
        """Why the result carries the mark."""
        return Reason(
            code=ReasonCode.CREDIT_AND_TAX_PART,
            facts=tuple(sorted(self.pay.facts)),
            clause=self.clause,
            detail=self.detail,
        )


_SECT_MEMBER = FactIs("sect_exemption_1402g", (True,))
_COOPERATIVES_LOW_PAY = condition(
    "nonprofit_1984_2026", "cooperative_521_small_remuneration"
)
#: The first entry that holds gives the mark, so a sect member's pay, on which
#: no benefit can rest, comes before the pay that others are credited for. An
#: exemption that nobody recorded is read as none.
_PARTINGS = (
    _Parting(
        mark=CreditAndTax.TAXED_NOT_CREDITED,
        pay=Every(
            (
                _SECT_MEMBER,
                AnyOf(
                    (
                        InYears(1968, 1988),
                        FactIs(
                            "electing_church_service", ("electing_church",)
                        ),
                    )
                ),
                Not(_COOPERATIVES_LOW_PAY),
            )
        ),
        of_wages=False,
        clause="42 U.S.C. 402(v)",
        detail="The worker's exemption under 26 U.S.C. 1402(g) didn't reach "
        "this pay if it's covered, so it was taxed, and no benefit can rest "
        "on it.",
    ),
    _Parting(
        mark=CreditAndTax.NOT_CREDITED_TAX_NOT_ESTABLISHED,
        pay=_SECT_MEMBER,
        of_wages=False,
        clause="42 U.S.C. 402(v)",
        detail="No benefit can rest on the pay of a worker whose exemption "
        "under 26 U.S.C. 1402(g) is in effect. From 1989 26 U.S.C. 3127 "
        "exempts the wages from tax if the employer is a member too, which "
        "no fact records.",
    ),
    _Parting(
        mark=CreditAndTax.CREDITED_NOT_TAXED,
        pay=Every(
            (
                DOMESTIC_WORK,
                InYears(1994, 1994),
                YearPayFromEmployer(
                    0, 1_000_00, CountedPay.CASH, DOMESTIC_WORK
                ),
            )
        ),
        of_wages=True,
        clause="Public Law 103-387 section 2(a)(4)",
        detail="For 1994 the act credits a year's cash pay under $1,000 as "
        "the law without its new limit did, and no tax was due on it.",
    ),
    _Parting(
        mark=CreditAndTax.CREDITED_NOT_TAXED,
        pay=Every((InYears(1978, 2026), _COOPERATIVES_LOW_PAY)),
        of_wages=True,
        clause="26 U.S.C. 3121(a)(16)",
        detail="The tax law leaves out a farmers' cooperative's pay under "
        "$100 in the year. 42 U.S.C. 409(a)(14) doesn't name such an "
        "employer.",
    ),
)
#: Pay that earns no credit and was taxed. It's marked only if no other
#: exclusion can reach it, since the others hold for the tax too.
_TRUSTS_LOW_PAY = _Parting(
    mark=CreditAndTax.TAXED_NOT_CREDITED,
    pay=Every(
        (
            InYears(1978, 2026),
            condition(
                "nonprofit_1984_2026", "section_401a_trust_small_remuneration"
            ),
        )
    ),
    of_wages=True,
    clause="26 U.S.C. 3121(a)(16)",
    detail="The tax law's limit of $100 leaves out a trust described in "
    "401(a), so the pay was taxed. The limit of 42 U.S.C. 409(a)(14) takes "
    "in every employer exempt under 501, so it earns no credit.",
)


def _parting(
    component: EarningsComponent,
    numerators: StatusNumerators,
    *,
    as_wages: bool,
    otherwise_wages: bool,
) -> _Parting | None:
    """The entry on credit and tax that recorded facts establish, or None.

    ``as_wages`` says that the pay can still be covered as wages.
    ``otherwise_wages`` says that one pay limit alone keeps it out of them.
    """
    if numerators.noncovered == PROBABILITY_DENOMINATOR:
        found = (_TRUSTS_LOW_PAY,) if otherwise_wages else ()
    else:
        found = tuple(e for e in _PARTINGS if as_wages or not e.of_wages)
    for entry in found:
        if evaluate(entry.pay, component) is Truth.TRUE:
            return entry
    return None


# --- The classifier -----------------------------------------------------

_MIX_NOT_RECORDED = Reason(
    code=ReasonCode.MIX_OF_WORK_NOT_RECORDED,
    facts=("mixed_work_in_job",),
    clause=_410_B,
    detail="The result reads every recorded fact as true of all the work.",
)
_STANDINGS = {
    Standing.ESTABLISHED: ExclusionStanding.ESTABLISHED,
    Standing.RULED_OUT: ExclusionStanding.RULED_OUT,
    Standing.UNLIKELY: ExclusionStanding.UNLIKELY,
    Standing.UNKNOWN: ExclusionStanding.UNKNOWN,
}


@dataclass(frozen=True, kw_only=True)
class CoverageClassifier:
    """The inputs that don't change from one component to the next.

    None has a default. Building one checks that every case of the registry
    has its reviewed condition; ``check_exclusion_table`` checks the table's
    citations, which takes the captures.
    """

    registry: CoverageRegistry
    exclusion_table: Mapping[str, ExclusionEntry]
    settings: ClassifierSettings
    _contradictions: ContradictionRules = field(
        init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        if type(self.registry) is not CoverageRegistry:
            raise SettingsError("give a CoverageRegistry")
        if type(self.settings) is not ClassifierSettings:
            raise SettingsError("give ClassifierSettings")
        if not isinstance(self.exclusion_table, Mapping) or any(
            type(entry) is not ExclusionEntry or entry.entry_id != name
            for name, entry in self.exclusion_table.items()
        ):
            raise ExclusionTableError("give entries under their own IDs")
        check_conditions(self.registry)
        object.__setattr__(
            self,
            "_contradictions",
            ContradictionRules.for_table(self.exclusion_table),
        )

    def _prepared(
        self, component: EarningsComponent
    ) -> tuple[EarningsComponent, tuple[Reason, ...], frozenset[str]]:
        """The component with the facts that its other facts settle.

        It also gives why the record can't be true, and the exclusion of
        election pay if it stays open under an agreement that applies.
        """
        full, problems = self._contradictions.consistent(component)
        if problems:
            return full, problems, frozenset()
        read, problems, kept = _with_election_coverage(full, self.registry)
        if not problems and read is not full:
            read, problems = self._contradictions.consistent(read)
        return read, problems, kept

    def _findings(
        self, component: EarningsComponent
    ) -> dict[str, ExclusionFinding]:
        wage = component.remuneration_type is RemunerationType.WAGE
        settle = _settler(component, self.registry)
        return {
            exclusion_id: exclusion_finding(
                exclusion_id,
                component,
                self.registry,
                self.exclusion_table,
                settle,
            )
            for exclusion_id, exclusion in EXCLUSIONS.items()
            if wage or exclusion.step != _PAY_STEP
        }

    def findings(
        self, component: EarningsComponent
    ) -> Mapping[str, ExclusionFinding]:
        """Every exclusion's finding, pay limits compared.

        The pay limits of step 7 apply to wages, so a self-employment
        component has findings for steps 1 to 6 alone. A clause that
        overrides an exclusion doesn't change its finding.
        """
        _check_component(component)
        full, _, _ = self._prepared(component)
        return self._findings(full)

    def contradictions(
        self, component: EarningsComponent
    ) -> tuple[Reason, ...]:
        """Why the recorded facts can't all be true, or nothing."""
        _check_component(component)
        full, problems, kept = self._prepared(component)
        if problems:
            return problems
        return self._placed(full, self._findings(full), kept).contradictions

    def _placed(
        self,
        full: EarningsComponent,
        findings: Mapping[str, ExclusionFinding],
        kept: frozenset[str],
    ) -> _Placed:
        """The clauses and 410(b) beside the findings."""
        split = _split(full, self.registry)
        status = _status_of(EMPLOYEE, full)
        beside = _place_beside_clauses(full, findings, kept, split)
        return _Placed(
            split=split,
            status=status,
            beside=beside,
            contradictions=tuple(
                _finding_contradictions(findings.values())
                or beside.contradictions
                or _contradictions_beside(
                    full, findings, split, status, beside
                )
            ),
        )

    def classify(
        self,
        component: EarningsComponent,
        order: Iterable[str] = tuple(EXCLUSIONS),
    ) -> ComponentClassification:
        """The component's four numerators, its reasons and its sure part.

        ``order`` names every exclusion once. It sets which reason comes
        first and nothing else.
        """
        _check_component(component)
        order = tuple(order)
        if sorted(map(str, order)) != sorted(EXCLUSIONS):
            raise SettingsError("the order must name every exclusion once")

        def result(
            numerators: StatusNumerators,
            reasons: Iterable[Reason],
            sure_cents: int = 0,
            *,
            parting: _Parting | None = None,
        ) -> ComponentClassification:
            reasons = tuple(dict.fromkeys(reasons))
            if parting is not None:
                reasons = (*reasons, parting.reason())
            if component.fact("mixed_work_in_job") is UNKNOWN and (
                sure_cents or numerators.unresolved < PROBABILITY_DENOMINATOR
            ):
                reasons = (*reasons, _MIX_NOT_RECORDED)
            return ComponentClassification(
                component_id=component.component_id,
                income_year=component.income_year,
                remuneration_type=component.remuneration_type,
                amount_cents=component.amount_cents,
                numerators=numerators,
                reasons=reasons,
                covered_in_any_case_cents=sure_cents,
                credit_and_tax=(
                    CreditAndTax.NOT_ESTABLISHED
                    if parting is None
                    else parting.mark
                ),
            )

        def marked(
            numerators: StatusNumerators,
            reasons: Iterable[Reason],
            sure_cents: int = 0,
            *,
            as_wages: bool = True,
            otherwise_wages: bool = False,
        ) -> ComponentClassification:
            """A result for a record that can be true."""
            return result(
                numerators,
                reasons,
                sure_cents,
                parting=_parting(
                    full,
                    numerators,
                    as_wages=as_wages,
                    otherwise_wages=otherwise_wages,
                ),
            )

        unresolved = StatusNumerators.certain(CoverageStatus.UNRESOLVED)
        full, problems, kept = self._prepared(component)
        if problems:
            return result(unresolved, problems)
        found = self._findings(full)
        findings = {name: found[name] for name in order if name in found}
        placed = self._placed(full, findings, kept)
        split, status, beside = placed.split, placed.status, placed.beside
        if placed.contradictions:
            return result(unresolved, placed.contradictions)
        undecided = split is not None and split.employment is Truth.UNKNOWN
        established = [
            name
            for name in findings
            if findings[name].standing is Standing.ESTABLISHED
            and name not in beside.set_aside
            and name not in beside.doubted
            and not (undecided and _states_service(name))
        ]
        if undecided and (
            not established
            or full.remuneration_type is RemunerationType.SELF_EMPLOYMENT
        ):
            return marked(unresolved, (split.reason,))
        set_aside = frozenset(
            name
            for name, finding in findings.items()
            if may_set_aside(
                finding, self.registry, self.settings.rare_exclusions
            )
        )
        negligible = [
            _exclusion_reason(ReasonCode.EXCLUSION_NEGLIGIBLE, name)
            for name in order
            if name in set_aside
        ]

        def step_8(status: _EmployeeStatus) -> _SelfEmployment:
            return _self_employment(
                full, self.registry, status, findings, set_aside
            )

        def after_step_8(
            eighth: _SelfEmployment,
            reasons: Iterable[Reason],
            otherwise_wages: bool = False,
        ) -> ComponentClassification:
            """The pay isn't covered as wages, so step 8 decides."""
            return marked(
                StatusNumerators.certain(
                    eighth.status or CoverageStatus.UNRESOLVED
                ),
                (*reasons, *eighth.reasons, *negligible),
                as_wages=False,
                otherwise_wages=otherwise_wages,
            )

        by_the_split = () if split is None else (split.reason,)
        if full.remuneration_type is RemunerationType.SELF_EMPLOYMENT:
            # The component's type denies that the work was an employee's.
            # An employee's pay that step 8 leaves out could be wages.
            eighth = step_8(status)
            doubt = _type_doubt(status)
            if eighth.status is CoverageStatus.NONCOVERED and doubt:
                says = (doubt, *negligible)
                if doubt.code is ReasonCode.FACTS_CONTRADICT:
                    return result(unresolved, says)
                return marked(unresolved, says)
            return after_step_8(eighth, by_the_split)
        if split is not None and split.employment is Truth.FALSE:
            return after_step_8(step_8(status), by_the_split)

        eighth = step_8(_status_beside_clauses(status, beside, full))
        blockers = _employment_blockers(full, status, beside)
        if established:
            only_the_pay_limit = (
                established == ["nonprofit_pay"]
                and not undecided
                and not blockers
                and (status.is_employee is Truth.TRUE or beside.includes)
                and all(
                    finding.standing is Standing.RULED_OUT
                    or name in set_aside
                    or name in beside.set_aside
                    for name, finding in findings.items()
                    if name != "nonprofit_pay"
                )
            )
            return after_step_8(
                eighth,
                (
                    _established_reason(findings[name], full, self.registry)
                    for name in established
                ),
                otherwise_wages=bool(only_the_pay_limit),
            )
        if (
            status.is_employee is Truth.FALSE
            and not beside.includes
            and not beside.possible
        ):
            return after_step_8(
                eighth,
                (
                    Reason(
                        code=ReasonCode.EXCLUSION_ESTABLISHED,
                        facts=tuple(sorted(_status_facts(full))),
                        clause=_OPENING_WORDS,
                        detail="The work isn't an employee's.",
                    ),
                ),
            )
        causes = {
            name: _explain(finding, full, self.registry)
            for name, finding in findings.items()
            if finding.standing in (Standing.UNLIKELY, Standing.UNKNOWN)
            and name not in set_aside
            and name not in beside.set_aside
        }
        by_law = _open_beside_clauses(full, causes, beside)
        open_reasons = (
            *(cause.reasons[0] for cause in causes.values()),
            *(r for cause in causes.values() for r in cause.reasons[1:]),
            *by_law.values(),
            *by_the_split,
        )
        if blockers:
            return marked(unresolved, (*blockers, *open_reasons, *negligible))
        if not causes:
            return marked(
                StatusNumerators.certain(CoverageStatus.COVERED_WAGE),
                (
                    *(_included(clause) for clause in beside.includes),
                    *by_the_split,
                    *(
                        ()
                        if beside.includes or by_the_split
                        else (Reason(code=ReasonCode.NO_EXCLUSION_APPLIES),)
                    ),
                    *_met_limits(
                        findings, beside.set_aside, full, self.registry
                    ),
                    *negligible,
                ),
            )
        standings = {
            name: _standing(finding, causes, by_law, set_aside, beside)
            for name, finding in found.items()
        }
        use = use_prior(self.settings.prior_table, component, standings)
        if use.outcome is PriorOutcome.APPLIED:
            numerators, reasons = _divided_by_the_prior(
                use, eighth, _prior_doubts(full, causes), order
            )
            return marked(numerators, (*reasons, *by_the_split, *negligible))
        sure = 0
        if len(causes) == 1:
            sure = next(iter(causes.values())).sure_cents
        return marked(
            unresolved,
            (*open_reasons, *_prior_reasons(use, standings), *negligible),
            sure,
        )


@dataclass(frozen=True, kw_only=True)
class _Placed:
    """What the clauses, 410(b) and the worker's status say together."""

    split: _Split | None
    status: _EmployeeStatus
    beside: _BesideClauses
    contradictions: tuple[Reason, ...]


def _divided_by_the_prior(
    use: PriorUse,
    eighth: _SelfEmployment,
    doubts: list[Reason],
    order: tuple[str, ...],
) -> tuple[StatusNumerators, tuple[Reason, ...]]:
    """Divide the probability as an applied prior says.

    The share is pay that isn't covered as wages. It's noncovered only if
    step 8 keeps it out of self-employment too, and no clause may cover it.
    """
    share = use.numerators.noncovered
    status = CoverageStatus.UNRESOLVED
    if eighth.status is CoverageStatus.NONCOVERED and not doubts:
        status = CoverageStatus.NONCOVERED
    parts = {s.value: 0 for s in CoverageStatus}
    parts[status.value] = share
    parts[CoverageStatus.COVERED_WAGE.value] = PROBABILITY_DENOMINATOR - share
    more: tuple[Reason, ...] = ()
    if share:
        more = (*doubts, *eighth.reasons)
    if share and eighth.status is CoverageStatus.COVERED_SELF_EMPLOYMENT:
        more = (
            *more,
            Reason(
                code=ReasonCode.PRIOR_SHARE_OPEN,
                clause=eighth.reasons[0].clause,
                detail="Step 8 would cover such pay as self-employment, and "
                "a prior about wages doesn't say so.",
            ),
        )
    applied = sorted(use.reasons, key=lambda r: order.index(r.exclusion_id))
    return StatusNumerators(**parts), (*applied, *more)


def classify_component(
    component: EarningsComponent,
    *,
    registry: CoverageRegistry,
    exclusion_table: Mapping[str, ExclusionEntry],
    settings: ClassifierSettings,
) -> ComponentClassification:
    """Classify one component. For many, build one ``CoverageClassifier``."""
    return CoverageClassifier(
        registry=registry,
        exclusion_table=exclusion_table,
        settings=settings,
    ).classify(component)


@dataclass(frozen=True, kw_only=True)
class UnrecordedMix:
    """How many results rest on reading a job as one kind of work.

    ``results`` counts all of them. ``settled`` counts those of which some
    probability has a status, and ``resting`` how many of those carry
    ``MIX_OF_WORK_NOT_RECORDED``. ``sure_amounts_resting`` counts the wholly
    unresolved results that carry it, because their sure amount rests on it.
    """

    results: int
    settled: int
    resting: int
    sure_amounts_resting: int


def unrecorded_mix(
    results: Iterable[ComponentClassification],
) -> UnrecordedMix:
    """Count the results whose record doesn't rule out mixed work."""
    counted = settled = resting = sure_only = 0
    for result in results:
        counted += 1
        marked = any(
            reason.code is ReasonCode.MIX_OF_WORK_NOT_RECORDED
            for reason in result.reasons
        )
        if result.numerators.unresolved < PROBABILITY_DENOMINATOR:
            settled += 1
            resting += marked
        else:
            sure_only += marked
    return UnrecordedMix(
        results=counted,
        settled=settled,
        resting=resting,
        sure_amounts_resting=sure_only,
    )


def _check_component(component: object) -> None:
    if type(component) is not EarningsComponent:
        raise ComponentError("give an EarningsComponent")


def _exclusion_reason(code: ReasonCode, exclusion_id: str, **more) -> Reason:
    return Reason(
        code=code,
        exclusion_id=exclusion_id,
        clause=EXCLUSIONS[exclusion_id].clause,
        **more,
    )


def _type_doubt(status: _EmployeeStatus) -> Reason | None:
    """Why a self-employment component's pay could still be wages."""
    if status.is_employee is Truth.FALSE:
        return None
    if status.is_employee is Truth.TRUE:
        return Reason(
            code=ReasonCode.FACTS_CONTRADICT,
            facts=("employee_status",),
            detail="The component is self-employment and the work is "
            "recorded as an employee's.",
        )
    return status.reason(_OPENING_WORDS)


def _status_facts(component: EarningsComponent) -> set[str]:
    """The recorded facts that show that the work isn't an employee's."""
    if component.fact("employee_status") == "not_employee":
        return {"employee_status"}
    return {
        name
        for name in NOT_AN_EMPLOYEE_UNDER_3508.facts
        if component.fact(name) is True
    }


@dataclass(frozen=True)
class _BesideClauses:
    """Where the clauses of ``INCLUSIONS`` leave the exclusions.

    ``includes`` holds the clauses that apply notwithstanding 410(a), and
    ``possible`` those that may apply or that override nothing. A clause
    that some established exclusion shuts out is in neither.
    ``set_aside`` holds the exclusions that a clause in ``includes`` or
    410(b) overrides, or that can't be true of work that it reaches.
    ``doubted`` holds the established ones that remain and that some clause
    might override, and ``doubts`` says why. ``contradictions`` names
    established ones that the clause's own section keeps out of it.
    """

    includes: tuple[Inclusion, ...]
    possible: tuple[tuple[Inclusion, Truth], ...]
    set_aside: frozenset[str]
    doubted: frozenset[str]
    doubts: tuple[Reason, ...]
    contradictions: tuple[Reason, ...]


def _included(inclusion: Inclusion) -> Reason:
    return Reason(
        code=ReasonCode.COVERAGE_ESTABLISHED,
        facts=tuple(sorted(inclusion.applies.facts)),
        clause=inclusion.clause,
        detail=f"{inclusion.service} is employment.",
    )


_REACH = "It isn't settled whether the clause reaches this service."
_SILENT = (
    "The clause counts the service as employment and doesn't say what "
    "follows beside {}."
)


def _doubt(
    inclusion: Inclusion,
    applies: Truth,
    component: EarningsComponent,
    silent_on: str = "another exclusion",
) -> Reason:
    """Why a clause leaves an exclusion or the worker's status open."""
    missing: Iterable[str] = ()
    if applies is Truth.UNKNOWN:
        missing = _missing(inclusion.applies, component)
    elif inclusion.overrides:
        missing = effect_facts(component)
    if missing:
        return Reason(
            code=ReasonCode.FACT_MISSING,
            facts=tuple(sorted(missing)),
            clause=inclusion.clause,
        )
    return Reason(
        code=ReasonCode.LAW_OPEN,
        clause=inclusion.clause,
        detail=(_REACH if inclusion.overrides else _SILENT.format(silent_on)),
    )


def _effect_on(
    inclusion: Inclusion,
    name: str,
    component: EarningsComponent,
    by_a_student: bool,
) -> Effect | None:
    """What a clause that applies does to an exclusion, or None if nothing.

    433 isn't part of 410(a) or 409(a), and no clause touches it.
    """
    if excludes_service(name):
        return effect(inclusion, name, component, by_a_student=by_a_student)
    if name not in _PAY_RULES or leaves_pay_rule(inclusion, name):
        return None
    return Effect.INCLUDES


def _place_beside_clauses(
    component: EarningsComponent,
    findings: Mapping[str, ExclusionFinding],
    kept: frozenset[str],
    split: _Split | None,
) -> _BesideClauses:
    """Apply the clauses that count service as employment, and 410(b).

    This is the one place where they meet the exclusions, apart from the
    registry's own rows for the exclusions in ``Inclusion.own``. Those rows
    never establish an exclusion while the clause might apply. The clauses
    that certainly apply come first, so a clause that may apply raises a
    doubt only about what they leave. No clause sets ``kept`` aside, and
    410(b) alone does.
    """
    all_employment = split is not None and split.employment is Truth.TRUE
    if all_employment:
        kept = frozenset()
    established = [
        name
        for name, finding in findings.items()
        if finding.standing is Standing.ESTABLISHED
    ]
    by_a_student = not STUDENT_EXCLUSIONS.isdisjoint(established)
    names = [name for name in findings if name not in kept]
    does = {
        inclusion.inclusion_id: {
            name: _effect_on(inclusion, name, component, by_a_student)
            for name in names
        }
        for inclusion in INCLUSIONS
    }
    includes: list[Inclusion] = []
    unsure: list[tuple[Inclusion, Truth]] = []
    for inclusion in INCLUSIONS:
        applies = evaluate(inclusion.applies, component)
        if applies is Truth.TRUE and inclusion.overrides:
            includes.append(inclusion)
        elif applies is not Truth.FALSE:
            unsure.append((inclusion, applies))

    set_aside: set[str] = set()
    contradictions: list[Reason] = []
    if all_employment:
        set_aside |= {name for name in names if _states_service(name)} - set(
            established
        )
    for inclusion in includes:
        for name, does_here in does[inclusion.inclusion_id].items():
            if does_here is Effect.INCLUDES:
                set_aside.add(name)
            elif does_here is Effect.KEPT_OUT and name not in established:
                set_aside.add(name)
            elif does_here is Effect.KEPT_OUT:
                contradictions.append(
                    _exclusion_reason(
                        ReasonCode.FACTS_CONTRADICT,
                        name,
                        facts=tuple(sorted(inclusion.applies.facts)),
                        detail="The exclusion describes service that "
                        f"{inclusion.clause} can't include.",
                    )
                )

    left = [n for n in established if n not in set_aside and n not in kept]
    doubted: set[str] = set()
    doubts: list[Reason] = []
    possible: list[tuple[Inclusion, Truth]] = []

    def raise_doubt(inclusion: Inclusion, applies: Truth) -> None:
        touched = {
            name
            for name in left
            if does[inclusion.inclusion_id][name] is not None
        }
        if touched:
            doubted.update(touched)
            doubts.append(_doubt(inclusion, applies, component))

    for inclusion in includes:
        raise_doubt(inclusion, Truth.TRUE)
    for inclusion, applies in unsure:
        effects = does[inclusion.inclusion_id]
        if any(effects.get(n) is Effect.KEPT_OUT for n in established):
            continue
        possible.append((inclusion, applies))
        raise_doubt(inclusion, applies)
    return _BesideClauses(
        includes=tuple(includes),
        possible=tuple(possible),
        set_aside=frozenset(set_aside),
        doubted=frozenset(doubted),
        doubts=tuple(doubts),
        contradictions=tuple(contradictions),
    )


def _states_service(name: str) -> bool:
    """Whether 410(a) states the exclusion, that of election pay included."""
    return excludes_service(name) or name == _ELECTION_PAY


def _contradictions_beside(
    component: EarningsComponent,
    findings: Mapping[str, ExclusionFinding],
    split: _Split | None,
    status: _EmployeeStatus,
    beside: _BesideClauses,
) -> list[Reason]:
    """Why the component's type or its split can't be true beside the rest.

    Every other fact holds for all the work. The record contradicts itself
    if they put all of it on the side that the split denies. If they put it
    on the same side, the status is the same whichever is wrong, and it
    stands.
    """

    def clash(*facts: str, detail: str) -> list[Reason]:
        return [
            Reason(
                code=ReasonCode.FACTS_CONTRADICT,
                facts=("mixed_work_in_job", *facts),
                clause=_410_B,
                detail=detail,
            )
        ]

    self_employed = (
        component.remuneration_type is RemunerationType.SELF_EMPLOYMENT
    )
    if self_employed and beside.includes:
        clause = beside.includes[0]
        return [
            Reason(
                code=ReasonCode.FACTS_CONTRADICT,
                facts=tuple(sorted(clause.applies.facts)),
                clause=clause.clause,
                detail="The component is self-employment, and the clause "
                "counts the service as employment.",
            )
        ]
    if split is None or split.employment is Truth.UNKNOWN:
        return []
    if split.employment is Truth.FALSE:
        if beside.includes:
            return clash(
                *sorted(beside.includes[0].applies.facts),
                detail="A clause counts all the work as employment, "
                "notwithstanding 410(a).",
            )
        if (
            status.is_employee is Truth.TRUE
            and evaluate(IN_UNITED_STATES, component) is Truth.TRUE
            and all(
                finding.standing is Standing.RULED_OUT
                for name, finding in findings.items()
                if _states_service(name)
            )
        ):
            return clash(
                detail="The other facts rule out every exclusion for all the "
                "work, so none of it is excluded.",
            )
        return []
    if self_employed:
        return clash(
            detail="The component is self-employment, and the split makes "
            "all the work employment."
        )
    excluded = [
        name
        for name, finding in findings.items()
        if finding.standing is Standing.ESTABLISHED
        and _states_service(name)
        and name not in beside.set_aside
        and name not in beside.doubted
    ]
    if excluded:
        return clash(
            detail=f"{EXCLUSIONS[excluded[0]].clause} excludes all the work.",
        )
    if (
        status.is_employee is Truth.FALSE
        and not beside.includes
        and not beside.possible
    ):
        return clash(
            *sorted(_status_facts(component)),
            detail="None of the work is an employee's.",
        )
    return []


def _status_beside_clauses(
    status: _EmployeeStatus,
    beside: _BesideClauses,
    component: EarningsComponent,
) -> _EmployeeStatus:
    """The status that 411(c)(2) reads where a clause counts the service in.

    The clauses count service as employment and don't call the worker an
    employee. Whether 411(c)(2) treats somebody who isn't one as performing
    service "as an employee" isn't settled.
    """
    if status.is_employee is Truth.TRUE or not (
        beside.includes or beside.possible
    ):
        return status
    missing = set(status.missing)
    if not beside.includes:
        for inclusion, _ in beside.possible:
            missing |= _missing(inclusion.applies, component)
    return _EmployeeStatus(
        Truth.UNKNOWN,
        frozenset(missing),
        "It isn't settled whether 411(c)(2) treats a worker whose service a "
        "clause counts as employment as an employee.",
    )


def _open_beside_clauses(
    component: EarningsComponent,
    causes: Iterable[str],
    beside: _BesideClauses,
) -> dict[str, Reason]:
    """Exclusions that a question of law would leave open if they applied.

    Each is open now. If a fact established it, a clause beside it would
    raise a question that no fact answers.
    """
    clauses = (*beside.includes, *(clause for clause, _ in beside.possible))
    found: dict[str, Reason] = {}
    for name in filter(excludes_service, causes):
        for inclusion in clauses:
            if rows_read(inclusion, name, component):
                continue
            does = effect(inclusion, name, component, by_a_student=False)
            if not inclusion.overrides:
                detail = _SILENT.format("another exclusion")
            elif does is Effect.OPEN and student_question(component):
                detail = _REACH
            else:
                continue
            found.setdefault(
                name,
                Reason(
                    code=ReasonCode.LAW_OPEN,
                    clause=inclusion.clause,
                    detail=detail,
                ),
            )
    return found


def _prior_doubts(
    component: EarningsComponent, causes: Iterable[str]
) -> list[Reason]:
    """Why a clause may cover pay that a prior counts as excluded.

    ``causes`` are the exclusions that the prior stands in for. A clause that
    may apply raises a doubt about each that it may set aside, except where
    the registry's rows for the exclusion read the clause themselves.
    """
    names = tuple(causes)
    found = []
    for inclusion in INCLUSIONS:
        applies = evaluate(inclusion.applies, component)
        if applies is not Truth.FALSE and any(
            not rows_read(inclusion, name, component)
            and _effect_on(inclusion, name, component, by_a_student=False)
            not in (None, Effect.KEPT_OUT)
            for name in names
        ):
            found.append(_doubt(inclusion, applies, component))
    return found


def _standing(
    finding: ExclusionFinding,
    causes: Mapping[str, _Cause],
    by_law: Mapping[str, Reason],
    negligible: frozenset[str],
    beside: _BesideClauses,
) -> ExclusionStanding:
    """Where an exclusion stands for a prior."""
    name = finding.exclusion_id
    if name in negligible:
        return ExclusionStanding.SET_ASIDE
    if name in beside.set_aside:
        return ExclusionStanding.RULED_OUT
    if name in causes and (
        name in by_law or not causes[name].a_prior_can_answer
    ):
        return ExclusionStanding.LAW_OPEN
    return _STANDINGS[finding.standing]


def _employment_blockers(
    component: EarningsComponent,
    status: _EmployeeStatus,
    beside: _BesideClauses,
) -> list[Reason]:
    """What keeps a wage from being covered besides the exclusions.

    A clause that certainly applies makes the worker's status under 410(j)
    irrelevant. 410(q) also applies "notwithstanding any other provision",
    so a contract of 26 U.S.C. 3508 beside such a clause stays open.
    """
    found = list(beside.doubts)
    if beside.includes:
        contract = _status_of(NOT_AN_EMPLOYEE_UNDER_3508, component)
        if contract.is_employee is Truth.TRUE:
            found.append(
                Reason(
                    code=ReasonCode.LAW_OPEN,
                    facts=tuple(
                        sorted(
                            name
                            for name in NOT_AN_EMPLOYEE_UNDER_3508.facts
                            if component.fact(name) is True
                        )
                    ),
                    clause=_410_Q,
                    detail="410(q) says that the worker isn't an employee, "
                    f"and {beside.includes[0].clause} counts the service as "
                    "employment.",
                )
            )
        elif contract.is_employee is Truth.UNKNOWN:
            found.append(contract.reason(_410_Q))
    elif status.is_employee is Truth.UNKNOWN:
        found.append(status.reason(_OPENING_WORDS))
    elif status.is_employee is Truth.FALSE:
        found += [
            _doubt(
                inclusion,
                applies,
                component,
                silent_on="a worker who isn't an employee",
            )
            for inclusion, applies in beside.possible
        ]
    if component.fact("place_of_work") is UNKNOWN:
        found.append(
            Reason(
                code=ReasonCode.FACT_MISSING,
                facts=("place_of_work",),
                clause=_OPENING_WORDS,
            )
        )
    elif evaluate(IN_UNITED_STATES, component) is not Truth.TRUE:
        found.append(
            Reason(
                code=ReasonCode.RULE_MISSING,
                facts=("place_of_work",),
                clause=_OPENING_WORDS,
                detail="The registry has no row for the terms on which work "
                "outside the United States is employment.",
            )
        )
    return found


def _established_reason(
    finding: ExclusionFinding,
    component: EarningsComponent,
    registry: CoverageRegistry,
) -> Reason:
    """The row outcome, or the pay limit, that establishes an exclusion."""
    name = finding.exclusion_id
    rules = {rule.rule_id: rule for rule in registry.rules}
    settle = _settler(component, registry)
    for outcome in finding.outcomes:
        rule = rules[outcome.rule_id]
        read = frozenset({reading(name, rule, outcome.case_id)})
        code = ReasonCode.EXCLUSION_ESTABLISHED
        if read == {Reading.OPEN}:
            read = settle(name, rule, outcome)
            if _has_pay_limit(name, outcome):
                code = ReasonCode.PAY_LIMIT_NOT_MET
        if read == {Reading.APPLIES}:
            return _exclusion_reason(
                code, name, rule_id=outcome.rule_id, case_id=outcome.case_id
            )
    return _exclusion_reason(ReasonCode.EXCLUSION_ESTABLISHED, name)


def _met_limits(
    findings: Mapping[str, ExclusionFinding],
    set_aside: frozenset[str],
    component: EarningsComponent,
    registry: CoverageRegistry,
) -> list[Reason]:
    """A reason for each pay limit that the pay was found to meet."""
    rules = {rule.rule_id: rule for rule in registry.rules}
    found = []
    for name in findings:
        for outcome in findings[name].outcomes:
            if (
                name not in set_aside
                and _has_pay_limit(name, outcome)
                and findings[name].standing is Standing.RULED_OUT
                and not findings[name].entries
                and _pay_reading(
                    rules[outcome.rule_id], outcome, component, registry
                ).code
                is ReasonCode.PAY_LIMIT_MET
            ):
                found.append(
                    _exclusion_reason(
                        ReasonCode.PAY_LIMIT_MET,
                        name,
                        rule_id=outcome.rule_id,
                        case_id=outcome.case_id,
                    )
                )
                break
    return found


def _prior_reasons(use, standings) -> list[Reason]:
    """What a prior lacked, if a prior could have decided the component."""
    if ExclusionStanding.LAW_OPEN in standings.values():
        return []
    if use.prior is None:
        return [Reason(code=ReasonCode.NO_PRIOR_FITS)]
    return [
        reason
        for reason in use.reasons
        if reason.code
        in (
            ReasonCode.PRIOR_SCOPE_NOT_STATED,
            ReasonCode.PRIOR_INCLUDES_RULED_OUT,
        )
    ]
