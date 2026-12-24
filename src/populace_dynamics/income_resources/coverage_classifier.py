"""Whether Social Security covers one component of a worker's earnings.

``classify_component`` is a pure function. It takes one component's recorded
facts, the rule registry, the reviewed table of what a broader fact shows
about each exclusion, the rule for rare exclusions and a prior table. It
returns four probabilities over 2**20 with reason codes, and the amount that
is covered in any case. It reads no file and no survey record, and applies
no minimum or maximum that belongs to a whole person-year.

The steps are those of ``coverage_facts``: 1 to 7 hold the exclusions, and
step 8 asks about self-employment.

How a wage is decided
---------------------

1. Recorded facts that can't all be true settle nothing
   (``coverage_contradictions``). Neither does a job recorded as mixing
   covered and excluded work (410(b)), since no fact gives each pay period.
2. Every exclusion of steps 1 to 7 gets a standing from the registry's rows
   and the table. A pay limit is compared with annual pay as
   ``coverage_limits`` allows.
3. Where a clause of ``coverage_inclusions`` applies, it sets aside the
   exclusions that 410(a) states. Pay limits still apply.
4. One established exclusion that no clause sets aside takes the pay out of
   covered wages, whatever the others are. So does work that isn't an
   employee's. That alone doesn't make the pay noncovered: step 8 asks
   whether 42 U.S.C. 411(c) counts the work as a trade or business, and
   needs its own facts.
5. Otherwise the pay is covered only if every exclusion is ruled out, or set
   aside by a clause or by the caller's rule for rare ones, and the work is
   an employee's work inside the United States.
6. If facts are all that's missing, a prior may stand in for them. Its share
   is the chance that the pay isn't covered as wages. The share is
   noncovered only if step 8 says that the work isn't covered as
   self-employment either. Otherwise it stays unresolved.

A self-employment component starts at step 8. ``covered_self_employment``
says that the service is covered. Of the families that define net earnings,
only the one for tribal fishing rights is applied, and the minimums and the
maximum aren't.

An unrecorded mix of work
-------------------------

Every recorded fact holds for all the work that the amount pays for. If the
record doesn't say whether the job mixed two kinds of work, the status rests
on that reading, and so does a sure amount. The result then carries
``MIX_OF_WORK_NOT_RECORDED``, and ``unrecorded_mix`` counts such results.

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
* Nothing is covered while an exclusion that could apply is open.
* One established exclusion never gives ``noncovered`` by itself.
* The order of the exclusions changes only the order of the reasons.
* An open rule, a missing fact or a missing prior gives ``unresolved`` with
  a reason and never an exception. Malformed input raises.
* Raising a prior's noncovered numerator never raises the covered share.
* ``covered_in_any_case_cents`` is positive only if one pay limit is the
  component's only open question.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType

from populace_dynamics.income_resources.coverage_conditions import (
    Condition,
    Every,
    FactIs,
    InYears,
    NotExpressed,
    QuarterPayBelow,
    ReachableOutcome,
    YearPayFromEmployer,
    Younger,
    case_truths,
    check_conditions,
    condition,
    evaluate,
    family_entry,
    family_entry_facts,
    reachable_outcomes,
    row_segments,
)
from populace_dynamics.income_resources.coverage_contradictions import (
    consistent,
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
    EarningsComponent,
    Reason,
    ReasonCode,
    RemunerationType,
    SettingsError,
    StatusNumerators,
    Truth,
    all_true,
)
from populace_dynamics.income_resources.coverage_inclusions import (
    INCLUSIONS,
    STUDENT_EXCLUSIONS,
    Effect,
    Inclusion,
    effect,
    excludes_service,
)
from populace_dynamics.income_resources.coverage_limits import (
    LimitAnswer,
    pay_limit,
    pay_limit_finding,
    recorded_fact_meets,
)
from populace_dynamics.income_resources.coverage_priors import (
    ExclusionStanding,
    PriorOutcome,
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

_EMPLOYEE = FactIs("employee_status", ("employee",))
# From 1996 the newspaper rows give a distributor under such a contract
# self-employment coverage.
_DISTRIBUTOR = Every(
    (
        FactIs("newspaper_distributor_contract", (True,)),
        InYears(1996, 2026),
    )
)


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
    """What annual pay says about one row outcome with a pay limit."""

    reading: Reading
    code: ReasonCode
    facts: tuple[str, ...] = ()
    sure_cents: int = 0
    detail: str | None = None


_AGREEMENT_AMOUNT = (
    "The Section 218 agreement states its own amount and period for election "
    "workers, and no fact records them."
)
_LOWER_AMOUNT_CASES = (
    "agreement_with_lower_threshold",
    "agreement_with_lower_threshold_member",
)
_LOWER_AMOUNT_NONMEMBER = "agreement_with_lower_threshold_nonmember"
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


def _one_limit(
    threshold_id: str,
    component: EarningsComponent,
    registry: CoverageRegistry,
) -> _PayReading:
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
    finding = pay_limit_finding(limit, component)
    facts = ("pay_form",) if finding.code is ReasonCode.FACT_MISSING else ()
    return _PayReading(
        _LIMIT_READINGS[finding.answer],
        finding.code,
        facts,
        finding.covered_in_any_case_cents,
    )


def _pay_reading(
    rule: CoverageRule,
    outcome: ReachableOutcome,
    component: EarningsComponent,
    registry: CoverageRegistry,
) -> _PayReading:
    """Read an outcome that a published pay limit decides.

    A row that names several thresholds lets any one of them count the pay.
    """
    if component.remuneration_type is not RemunerationType.WAGE:
        return _PayReading(
            Reading.OPEN,
            ReasonCode.CASE_NOT_EXPRESSED,
            detail="A pay limit compares wages.",
        )
    if outcome.case_id in _LOWER_AMOUNT_CASES:
        return _PayReading(
            Reading.OPEN,
            ReasonCode.CASE_NOT_EXPRESSED,
            detail=_AGREEMENT_AMOUNT,
        )
    names = rule.parameters.get("threshold_ids") or (
        rule.parameters["threshold_id"],
    )
    found = [_one_limit(name, component, registry) for name in names]
    if outcome.case_id == _LOWER_AMOUNT_NONMEMBER:
        # Mandatory coverage counts the pay at the statutory amount whatever
        # the agreement says. Below it, the agreement decides.
        if found[0].reading is not Reading.APPLIES:
            return found[0]
        return _PayReading(
            Reading.OPEN,
            ReasonCode.CASE_NOT_EXPRESSED,
            detail=_AGREEMENT_AMOUNT,
        )
    for wanted in (Reading.DOES_NOT, Reading.OPEN):
        for each in found:
            if each.reading is wanted:
                return each
    return found[0]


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
    """The facts that a condition lacks.

    A worker who reaches an age limit during the year has a recorded age,
    and still lacks the date.
    """
    reached = {
        "age"
        for node in test.walk()
        if isinstance(node, Younger) and component.fact("age") == node.age
    }
    return _unrecorded(test.facts, component) | reached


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
    employee: Truth,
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
        truths["not_employee_service"] = employee.negate()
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
                if employee is Truth.UNKNOWN:
                    answers.missing |= _missing(
                        Every((_EMPLOYEE, _DISTRIBUTOR)), component
                    )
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
                answers.missing |= set(cause.reason.facts)
                if cause.reason.code is ReasonCode.LAW_OPEN:
                    answers.law_open.append(
                        (cause.reason.rule_id, cause.reason.case_id)
                    )
    return answers


def _self_employment(
    component: EarningsComponent,
    registry: CoverageRegistry,
    employee: Truth,
    findings: Mapping[str, ExclusionFinding],
    set_aside: frozenset[str],
) -> _SelfEmployment:
    """Step 8: whether the service is covered as self-employment.

    Any one family that keeps the work out of self-employment settles that.
    Coverage needs every family's answer.
    """
    every = [
        _employee_answers(component, registry, employee, findings, set_aside)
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
            )
        )
    return _SelfEmployment(None, tuple(reasons))


# --- Why an exclusion is open -------------------------------------------


@dataclass(frozen=True)
class _Cause:
    """Why an exclusion is open, and the amount sure to pass its limit."""

    reason: Reason
    sure_cents: int = 0


#: What a prior can stand in for: facts that nobody recorded. A question of
#: law isn't one, and the rules for pay limits and for changes within the
#: year say that those components stay unresolved.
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
    segments: dict[str, list[set[Reading]]] = field(default_factory=dict)
    outcomes: set[tuple[str, str | None]] = field(default_factory=set)
    pay_condition: bool = False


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
        truths = own_case_truths(exclusion_id, rule, component, span)
        for outcome in reachable_outcomes(rule, truths):
            read = reading(exclusion_id, rule, outcome.case_id)
            where = (rule.rule_id, outcome.case_id)
            seen.outcomes.add(where)
            if outcome.truth is Truth.UNKNOWN:
                tree = condition(*where)
                seen.missing |= _missing(tree, component)
                seen.pay_condition |= any(
                    isinstance(node, (YearPayFromEmployer, QuarterPayBelow))
                    for node in tree.walk()
                )
                seen.unexpressed.extend(
                    (*where, node.reason)
                    for node in tree.walk()
                    if isinstance(node, NotExpressed)
                )
            if read is not Reading.OPEN:
                found.add(read)
                continue
            found |= settle(exclusion_id, rule, outcome)
            if outcome.open_question:
                seen.law_open.append(where)
            elif _has_pay_limit(exclusion_id, outcome):
                seen.pay[where] = _pay_reading(
                    rule, outcome, component, registry
                )
                seen.missing |= set(seen.pay[where].facts)
            elif outcome.defers_to == (_ELECTION_FAMILY,):
                _gather(
                    "election_pay", _ELECTION_FAMILY, component, registry, seen
                )
                seen.missing |= _missing(
                    Every((_FEE_BASIS, _ELECTED_OUT)), component
                )
            elif outcome.defers_to == (_OFFICE_FAMILY,):
                seen.missing |= _missing(_ELECTED_OUT, component)
        seen.segments.setdefault(family, []).append(found)


def _explain(
    finding: ExclusionFinding,
    component: EarningsComponent,
    registry: CoverageRegistry,
) -> _Cause:
    """Name the first of the causes that keeps an exclusion open.

    In order: a fact that isn't recorded, a missing or open rule, rules of
    one year that disagree, a pay limit, and words that no fact expresses.
    """
    exclusion_id = finding.exclusion_id
    exclusion = EXCLUSIONS[exclusion_id]
    seen = _Open()
    for family in exclusion.families:
        _gather(exclusion_id, family, component, registry, seen)
    if not seen.missing:
        for guard in guards(exclusion_id):
            if evaluate(guard, component) is Truth.UNKNOWN:
                seen.missing |= _missing(guard, component)
    missing, law_open, pay = seen.missing, seen.law_open, seen.pay

    def cause(code: ReasonCode, sure_cents: int = 0, **more) -> _Cause:
        return _Cause(
            Reason(
                code=code,
                exclusion_id=exclusion_id,
                clause=exclusion.clause,
                **more,
            ),
            sure_cents,
        )

    if finding.standing is Standing.UNLIKELY:
        return cause(
            ReasonCode.EXCLUSION_NOT_RULED_OUT,
            facts=tuple(sorted(missing)),
            detail=finding.entries[0].reason,
        )
    if finding.rows_missing:
        return cause(ReasonCode.RULE_MISSING)
    if missing:
        return cause(ReasonCode.FACT_MISSING, facts=tuple(sorted(missing)))
    if law_open:
        rule_id, case_id = law_open[0]
        return cause(ReasonCode.LAW_OPEN, rule_id=rule_id, case_id=case_id)
    if any(
        {Reading.APPLIES} in parts and {Reading.DOES_NOT} in parts
        for parts in seen.segments.values()
    ):
        return cause(ReasonCode.MIDYEAR_RULES_DISAGREE)
    for (rule_id, case_id), each in pay.items():
        if each.reading is Reading.OPEN:
            return cause(
                each.code,
                each.sure_cents if len(seen.outcomes) == 1 else 0,
                rule_id=rule_id,
                case_id=case_id,
                detail=each.detail,
            )
    if seen.unexpressed:
        rule_id, case_id, words = seen.unexpressed[0]
        return cause(
            ReasonCode.CASE_NOT_EXPRESSED,
            rule_id=rule_id,
            case_id=case_id,
            detail=words,
        )
    if seen.pay_condition:
        return cause(
            ReasonCode.QUARTERLY_PAY_UNKNOWN
            if component.single_employer is True
            else ReasonCode.EMPLOYER_COUNT_UNKNOWN
        )
    return cause(
        ReasonCode.LAW_OPEN,
        detail="The registry's rows don't settle whether the paragraph "
        "reaches this work.",
    )


def _has_pay_limit(exclusion_id: str, outcome: ReachableOutcome) -> bool:
    return (
        EXCLUSIONS[exclusion_id].step == _PAY_STEP
        and outcome.consequence == "covered_above_threshold"
    )


_ELECTED_OUT = FactIs("public_office_1968_exemption_election", (True,))
_FEE_BASIS = FactIs("public_office_fee_basis", (True,))


def _fee_readings(component: EarningsComponent) -> set[Reading]:
    """How 410(a)(7)(F)(v) reads for a position paid solely by fees.

    It keeps the position out of employment if 411(c)(2)(E) treats it as a
    trade or business. Only the 1968 election leaves that open.
    """
    if evaluate(_ELECTED_OUT, component) is Truth.FALSE:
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
        "fishing_before_1989": LeftOpen(
            work="A fishing crew member's share of the catch to 1988.",
            clause="Public Law 94-455 section 1207(f)(4)",
            why="The registry leaves every such share open. Its reason "
            "concerns only a child who works for a parent.",
        ),
        "legislative_staff": LeftOpen(
            work="An employee of the legislative branch from 1984.",
            clause="42 U.S.C. 410(a)(5)(G)",
            why="No fact records who was under the retirement system on 31 "
            "December 1983, took a lump sum or left the system.",
        ),
        "sect_exemption_1986_to_1989": LeftOpen(
            work="A member of an exempt religious sect with a business of "
            "his or her own in 1986 to 1989.",
            clause="42 U.S.C. 411(c)(6)",
            why="The registry leaves the whole family open. Its reason "
            "concerns only a church's employee.",
        ),
        "electing_church_and_electing_order": LeftOpen(
            work="A member under a vow of poverty, in an order that elected "
            "coverage, who works for a church that elected out.",
            clause="42 U.S.C. 410(a)(8)(B)",
            why="The registry leaves ministry for an electing church to the "
            "rows for ministers.",
        ),
    }
)


# --- The classifier -----------------------------------------------------

_IN_UNITED_STATES = FactIs(
    "place_of_work", ("united_states", "guam"), ("northern_mariana_islands",)
)
_MIX_NOT_RECORDED = Reason(
    code=ReasonCode.MIX_OF_WORK_NOT_RECORDED,
    facts=("mixed_work_in_job",),
    clause="42 U.S.C. 410(b)",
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

    def findings(
        self, component: EarningsComponent
    ) -> Mapping[str, ExclusionFinding]:
        """Every exclusion's finding, pay limits compared.

        The pay limits of step 7 apply to wages, so a self-employment
        component has findings for steps 1 to 6 alone.
        """
        _check_component(component)
        component, _ = consistent(component)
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

    def contradictions(
        self, component: EarningsComponent
    ) -> tuple[Reason, ...]:
        """Why the recorded facts can't all be true, or nothing."""
        _check_component(component)
        full, problems = consistent(component)
        if problems:
            return problems
        findings = self.findings(full)
        return tuple(
            _finding_contradictions(findings.values())
            or _place_beside_clauses(full, findings).contradictions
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
        ) -> ComponentClassification:
            reasons = tuple(reasons)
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
            )

        unresolved = StatusNumerators.certain(CoverageStatus.UNRESOLVED)
        full, problems = consistent(component)
        if problems:
            return result(unresolved, problems)
        findings = self.findings(full)
        in_order = {name: findings[name] for name in order if name in findings}
        beside = _place_beside_clauses(full, in_order)
        problems = (
            _finding_contradictions(in_order.values()) or beside.contradictions
        )
        if problems:
            return result(unresolved, problems)
        mixed = _mixed_work(full, self.registry)
        if mixed is not None:
            return result(unresolved, (mixed,))
        set_aside = frozenset(
            name
            for name, finding in findings.items()
            if may_set_aside(
                finding, self.registry, self.settings.rare_exclusions
            )
        )
        employee = _employee(full, findings, set_aside)
        eighth = _self_employment(
            full, self.registry, employee, findings, set_aside
        )
        negligible = [
            _exclusion_reason(ReasonCode.EXCLUSION_NEGLIGIBLE, name)
            for name in order
            if name in set_aside
        ]

        def after_step_8(reasons: Iterable[Reason]) -> ComponentClassification:
            """The pay isn't covered as wages, so step 8 decides."""
            return result(
                StatusNumerators.certain(
                    eighth.status or CoverageStatus.UNRESOLVED
                ),
                (*reasons, *eighth.reasons, *negligible),
            )

        if full.remuneration_type is RemunerationType.SELF_EMPLOYMENT:
            # The component's type denies that the work was an employee's.
            # An employee's pay that step 8 leaves out could be wages.
            doubt = _type_doubt(full, employee)
            if eighth.status is CoverageStatus.NONCOVERED and doubt:
                return result(unresolved, (doubt, *negligible))
            return after_step_8(())

        established = [
            name
            for name in order
            if findings[name].standing is Standing.ESTABLISHED
            and name not in beside.set_aside
            and name not in beside.doubted
        ]
        if established:
            return after_step_8(
                _established_reason(findings[name], full, self.registry)
                for name in established
            )
        if employee is Truth.FALSE and beside.includes:
            # Two clauses disagree: 410(q) takes a distributor under 26
            # U.S.C. 3508 out, and this one counts the service in.
            return result(
                unresolved,
                (
                    Reason(
                        code=ReasonCode.FACTS_CONTRADICT,
                        facts=("newspaper_distributor_contract",),
                        clause=beside.includes[0],
                        detail="The clause counts the service as employment, "
                        "and the contract says that the worker isn't an "
                        "employee.",
                    ),
                ),
            )
        if employee is Truth.FALSE:
            return after_step_8(
                (
                    Reason(
                        code=ReasonCode.EXCLUSION_ESTABLISHED,
                        facts=("employee_status",),
                        clause="42 U.S.C. 410(a), opening words",
                        detail="The work isn't an employee's.",
                    ),
                )
            )
        blockers = _employment_blockers(full, employee, beside.doubts)
        causes = {
            name: _explain(findings[name], full, self.registry)
            for name in order
            if findings[name].standing in (Standing.UNLIKELY, Standing.UNKNOWN)
            and name not in set_aside
            and name not in beside.set_aside
        }
        open_reasons = [cause.reason for cause in causes.values()]
        if blockers:
            return result(unresolved, (*blockers, *open_reasons, *negligible))
        if not causes:
            return result(
                StatusNumerators.certain(CoverageStatus.COVERED_WAGE),
                (
                    Reason(code=ReasonCode.NO_EXCLUSION_APPLIES),
                    *_met_limits(findings, order, full, self.registry),
                    *negligible,
                ),
            )
        standings = {
            name: _standing(name, finding, causes, set_aside, beside.set_aside)
            for name, finding in findings.items()
        }
        use = use_prior(self.settings.prior_table, component, standings)
        if use.outcome is PriorOutcome.APPLIED:
            # The share is pay that isn't covered as wages. It's noncovered
            # only if step 8 keeps it out of self-employment too.
            share = use.numerators.noncovered
            doubts = _prior_doubts(full, causes)
            status = CoverageStatus.UNRESOLVED
            if eighth.status is CoverageStatus.NONCOVERED and not doubts:
                status = CoverageStatus.NONCOVERED
            parts = {s.value: 0 for s in CoverageStatus}
            parts[status.value] = share
            parts[CoverageStatus.COVERED_WAGE.value] = (
                PROBABILITY_DENOMINATOR - share
            )
            more = eighth.reasons if share else ()
            if share and doubts:
                more = (*doubts, *more)
            applied = {r.exclusion_id: r for r in use.reasons}
            return result(
                StatusNumerators(**parts),
                (
                    *(applied[name] for name in order if name in applied),
                    *more,
                    *negligible,
                ),
            )
        sure = 0
        if len(causes) == 1:
            sure = next(iter(causes.values())).sure_cents
        return result(
            unresolved,
            (*open_reasons, *_prior_reasons(use, standings), *negligible),
            sure,
        )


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
    ``MIX_OF_WORK_NOT_RECORDED``.
    """

    results: int
    settled: int
    resting: int


def unrecorded_mix(
    results: Iterable[ComponentClassification],
) -> UnrecordedMix:
    """Count the settled results whose record doesn't rule out mixed work."""
    counted = settled = resting = 0
    for result in results:
        counted += 1
        if result.numerators.unresolved < PROBABILITY_DENOMINATOR:
            settled += 1
            resting += any(
                reason.code is ReasonCode.MIX_OF_WORK_NOT_RECORDED
                for reason in result.reasons
            )
    return UnrecordedMix(results=counted, settled=settled, resting=resting)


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


def _mixed_work(
    component: EarningsComponent, registry: CoverageRegistry
) -> Reason | None:
    """The reason that a job of two kinds of work stays open, or None.

    410(b) counts each pay period alike, and no fact gives the pay of each.
    Every other recorded fact holds for all the work, so an unrecorded mix
    says nothing here; ``classify`` marks a status that rests on it.
    """
    if component.fact("mixed_work_in_job") in (UNKNOWN, "one_kind"):
        return None
    rule_id = case_id = None
    try:
        rows = registry.lookup(_MIXED_FAMILY, component.income_year)
    except (NoRuleError, OpenRuleError):
        rows = ()
    for rule in rows:
        outcomes = reachable_outcomes(rule, case_truths(rule, component))
        rule_id = rule.rule_id
        case_id = outcomes[0].case_id if len(outcomes) == 1 else None
    return Reason(
        code=ReasonCode.MIXED_WORK,
        rule_id=rule_id,
        case_id=case_id,
        facts=("mixed_work_in_job",),
        clause="42 U.S.C. 410(b)",
    )


def _employee(
    component: EarningsComponent,
    findings: Mapping[str, ExclusionFinding],
    set_aside: frozenset[str],
) -> Truth:
    """Whether the work is an employee's, with 410(q) applied."""
    distributor = evaluate(_DISTRIBUTOR, component)
    if distributor is Truth.UNKNOWN and (
        "newspaper_sellers" in set_aside
        or findings["newspaper_sellers"].standing is Standing.RULED_OUT
    ):
        distributor = Truth.FALSE
    return all_true((evaluate(_EMPLOYEE, component), distributor.negate()))


def _type_doubt(
    component: EarningsComponent, employee: Truth
) -> Reason | None:
    """Why a self-employment component's pay could still be wages."""
    if employee is Truth.FALSE:
        return None
    if employee is Truth.TRUE:
        return Reason(
            code=ReasonCode.FACTS_CONTRADICT,
            facts=("employee_status",),
            detail="The component is self-employment and the work is "
            "recorded as an employee's.",
        )
    return Reason(
        code=ReasonCode.FACT_MISSING,
        facts=tuple(
            sorted(_missing(Every((_EMPLOYEE, _DISTRIBUTOR)), component))
        ),
        clause="42 U.S.C. 410(a), opening words",
    )


@dataclass(frozen=True)
class _BesideClauses:
    """Where the clauses of ``INCLUSIONS`` leave 410(a)'s exclusions.

    ``set_aside`` holds the exclusions that a clause overrides, or that can't
    be true of work that it reaches. ``doubted`` holds established ones that
    a clause might override, and ``doubts`` says why. ``contradictions``
    names established ones that the clause's own section keeps out of it.
    ``includes`` cites the clauses that apply notwithstanding 410(a).
    """

    set_aside: frozenset[str] = frozenset()
    doubted: frozenset[str] = frozenset()
    doubts: tuple[Reason, ...] = ()
    contradictions: tuple[Reason, ...] = ()
    includes: tuple[str, ...] = ()


def _doubt(
    inclusion: Inclusion, applies: Truth, component: EarningsComponent
) -> Reason:
    """Why a clause leaves an established exclusion open."""
    if applies is Truth.UNKNOWN:
        return Reason(
            code=ReasonCode.FACT_MISSING,
            facts=tuple(sorted(_missing(inclusion.applies, component))),
            clause=inclusion.clause,
        )
    return Reason(
        code=ReasonCode.LAW_OPEN,
        clause=inclusion.clause,
        detail=(
            "It isn't settled whether the clause reaches this service."
            if inclusion.overrides
            else "The clause counts the service as employment and doesn't "
            "say so against another exclusion."
        ),
    )


def _place_beside_clauses(
    component: EarningsComponent, findings: Mapping[str, ExclusionFinding]
) -> _BesideClauses:
    """Apply the clauses that count service as employment.

    This is the one place where they meet the exclusions, apart from the
    registry's own rows for the exclusions in ``Inclusion.own``. Those rows
    never establish an exclusion while the clause might apply.
    """
    stated = [name for name in findings if excludes_service(name)]
    established = [
        name
        for name in stated
        if findings[name].standing is Standing.ESTABLISHED
    ]
    by_a_student = not STUDENT_EXCLUSIONS.isdisjoint(established)
    set_aside: set[str] = set()
    doubted: set[str] = set()
    doubts: list[Reason] = []
    contradictions: list[Reason] = []
    includes: list[str] = []
    for inclusion in INCLUSIONS:
        applies = evaluate(inclusion.applies, component)
        if applies is Truth.FALSE:
            continue
        if applies is Truth.TRUE and inclusion.overrides:
            includes.append(inclusion.clause)
        doubts_here = False
        for name in stated:
            does = effect(
                inclusion, name, component, by_a_student=by_a_student
            )
            if applies is Truth.TRUE and inclusion.overrides:
                if name not in established:
                    if does is not Effect.OPEN:
                        set_aside.add(name)
                elif does is Effect.INCLUDES:
                    set_aside.add(name)
                elif does is Effect.KEPT_OUT:
                    contradictions.append(
                        _exclusion_reason(
                            ReasonCode.FACTS_CONTRADICT,
                            name,
                            facts=tuple(sorted(inclusion.applies.facts)),
                            detail="The exclusion describes service that "
                            f"{inclusion.clause} can't include.",
                        )
                    )
                else:
                    doubted.add(name)
                    doubts_here = True
            elif name in established and does is not Effect.KEPT_OUT:
                doubted.add(name)
                doubts_here = True
        if doubts_here:
            doubts.append(_doubt(inclusion, applies, component))
    return _BesideClauses(
        frozenset(set_aside),
        frozenset(doubted),
        tuple(doubts),
        tuple(contradictions),
        tuple(includes),
    )


def _prior_doubts(
    component: EarningsComponent, causes: Iterable[str]
) -> list[Reason]:
    """Why a clause may cover pay that a prior counts as excluded.

    ``causes`` are the exclusions that the prior stands in for. A clause that
    may apply raises a doubt about each that it may include, except where the
    registry's rows for the exclusion read the clause themselves.
    """
    names = [name for name in causes if excludes_service(name)]
    found = []
    for inclusion in INCLUSIONS:
        applies = evaluate(inclusion.applies, component)
        if applies is not Truth.FALSE and any(
            name not in inclusion.own
            and effect(inclusion, name, component, by_a_student=False)
            is not Effect.KEPT_OUT
            for name in names
        ):
            found.append(_doubt(inclusion, applies, component))
    return found


def _standing(
    name: str,
    finding: ExclusionFinding,
    causes: Mapping[str, _Cause],
    negligible: frozenset[str],
    by_a_clause: frozenset[str],
) -> ExclusionStanding:
    """Where an exclusion stands for a prior."""
    if name in negligible:
        return ExclusionStanding.SET_ASIDE
    if name in by_a_clause:
        return ExclusionStanding.RULED_OUT
    if name in causes and (causes[name].reason.code not in _PRIOR_CAN_ANSWER):
        return ExclusionStanding.LAW_OPEN
    return _STANDINGS[finding.standing]


def _employment_blockers(
    component: EarningsComponent,
    employee: Truth,
    doubts: Iterable[Reason],
) -> list[Reason]:
    """What keeps a wage from being covered besides the exclusions."""
    found = list(doubts)
    if employee is not Truth.TRUE:
        found.append(_type_doubt(component, employee))
    place = evaluate(_IN_UNITED_STATES, component)
    if component.fact("place_of_work") is UNKNOWN:
        found.append(
            Reason(
                code=ReasonCode.FACT_MISSING,
                facts=("place_of_work",),
                clause="42 U.S.C. 410(a), opening words",
            )
        )
    elif place is not Truth.TRUE:
        found.append(
            Reason(
                code=ReasonCode.RULE_MISSING,
                facts=("place_of_work",),
                clause="42 U.S.C. 410(a), opening words",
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
    order: Iterable[str],
    component: EarningsComponent,
    registry: CoverageRegistry,
) -> list[Reason]:
    """A reason for each pay limit that the pay was found to meet."""
    rules = {rule.rule_id: rule for rule in registry.rules}
    found = []
    for name in order:
        for outcome in findings[name].outcomes:
            if (
                _has_pay_limit(name, outcome)
                and findings[name].standing is Standing.RULED_OUT
                and not findings[name].entries
                and _pay_reading(
                    rules[outcome.rule_id], outcome, component, registry
                ).reading
                is Reading.DOES_NOT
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
