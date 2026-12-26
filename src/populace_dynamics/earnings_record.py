"""Keep one earnings record a person and year, with unknown pay left unknown.

The caller lists each job and business with its pay, in whole cents of that
year, and decides its coverage and its earnings-test status. The record then
serves payroll, benefits and the retirement earnings test. Amounts come out
in exact cents. Where coverage is unresolved, the record gives the least and
the most creditable pay; where the earnings test is, it gives no amount.
Nothing here is drawn, and no status is assigned or guessed.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import Literal, NamedTuple

from populace_dynamics.covered_payroll import (
    PROBABILITY_DENOMINATOR,
    STATUSES,
    EarningsComponent,
    JointOutcome,
    PayrollInputError,
    PayrollParameters,
    PersonPayroll,
    PersonYear,
    Status,
    StatusProbabilities,
    _integer,
    _rational,
    _require_type,
    _text,
    compute_person_year,
)
from populace_dynamics.track_b.ret_ledger import WorkEarnings

Kind = Literal["wage", "church_wage", "self_employment", "unknown"]
EarningsTestStatus = Literal["counts", "excluded", "unresolved"]


class _Rule(NamedTuple):
    covered: Status | None
    loss_allowed: bool
    unresolved_reason: str


_RULES = {
    "wage": _Rule("covered_wage", False, "wage_eligibility_unresolved"),
    # 42 U.S.C. 410(a)(8)(B): work for a church that elected out.
    "church_wage": _Rule(
        "covered_self_employment", False, "self_employment_facts_unresolved"
    ),
    "self_employment": _Rule(
        "covered_self_employment", True, "self_employment_facts_unresolved"
    ),
    "unknown": _Rule(None, True, "remuneration_type_unresolved"),
}
KINDS: tuple[Kind, ...] = tuple(_RULES)
EARNINGS_TEST_STATUSES: tuple[EarningsTestStatus, ...] = (
    "counts",
    "excluded",
    "unresolved",
)
# The second to fourth add up to the first; the rest can overlap.
LABELS = (
    "everybody",
    "refused",
    "unresolved",
    "complete",
    "coverage_unresolved",
    "no_pay_record",
    "amount_unknown",
    *dict.fromkeys(rule.unresolved_reason for rule in _RULES.values()),
)


def _set_text(row: object, name: str, allowed: tuple[str, ...] = ()) -> None:
    text = _text(getattr(row, name), name, allowed)
    if not text.strip():
        raise PayrollInputError(f"{name} must be a nonempty string")
    object.__setattr__(row, name, text)


@dataclass(frozen=True)
class PayPart:
    """The caller supplies one job's or business's pay and its two statuses.

    An amount of ``None`` is unknown. That, an unresolved status and an
    exclusion each need a reason, in the caller's words.
    """

    part_id: str
    kind: Kind
    amount_cents: int | None
    coverage: Status
    earnings_test: EarningsTestStatus
    reason: str | None = None

    def __post_init__(self) -> None:
        _set_text(self, "part_id")
        _set_text(self, "kind", KINDS)
        _set_text(self, "coverage", STATUSES)
        _set_text(self, "earnings_test", EARNINGS_TEST_STATUSES)
        rule = _RULES[self.kind]
        if self.amount_cents is not None:
            _integer(self.amount_cents, "amount_cents", signed=True)
            if self.amount_cents < 0 and not rule.loss_allowed:
                raise PayrollInputError(f"kind {self.kind} cannot be a loss")
        if self.coverage not in (rule.covered, "noncovered", "unresolved"):
            raise PayrollInputError(
                f"kind {self.kind} cannot be {self.coverage}"
            )
        if self.kind == "unknown" and self.earnings_test != "unresolved":
            raise PayrollInputError(
                "pay of unknown type is unresolved for the earnings test"
            )
        if (
            self.coverage == "covered_wage"
            and self.earnings_test == "unresolved"
        ):
            raise PayrollInputError(
                "42 U.S.C. 403(f)(6) presumes that a covered wage is earned "
                "in the year it is paid"
            )
        if self.reason is not None:
            _set_text(self, "reason")
        elif (
            self.amount_cents is None
            or self.coverage == "unresolved"
            or self.earnings_test != "counts"
        ):
            raise PayrollInputError(
                "an unknown amount, an unresolved status and an exclusion "
                "each need a reason"
            )


@dataclass(frozen=True)
class PayYear:
    """The caller supplies all pay of one person in one year.

    ``known_zero`` says that there was none. Without it, a year without
    parts has no pay record. Somebody of weight 0 is a row like any other
    and adds nothing to a weighted sum.
    """

    person_id: str
    year: int
    weight: Fraction
    parts: tuple[PayPart, ...]
    odd_year_carry_affected: bool
    known_zero: bool = False

    def __post_init__(self) -> None:
        _set_text(self, "person_id")
        _integer(self.year, "year")
        weight = _rational(self.weight, "weight")
        if weight < 0:
            raise PayrollInputError("weight must be 0 or more")
        object.__setattr__(self, "weight", weight)
        for name in ("odd_year_carry_affected", "known_zero"):
            if type(getattr(self, name)) is not bool:
                raise PayrollInputError(f"{name} must be bool")
        if type(self.parts) is not tuple:
            raise PayrollInputError("parts must be a tuple")
        for part in self.parts:
            _require_type(part, PayPart)
        if len({part.part_id for part in self.parts}) != len(self.parts):
            raise PayrollInputError("a part ID is given twice")
        if self.known_zero and self.parts:
            raise PayrollInputError("a known zero has no parts")


@dataclass(frozen=True)
class UnresolvedPart:
    """Name a part that the earnings test can't place, in exact cents."""

    part_id: str
    reason: str
    amount: Fraction


@dataclass(frozen=True)
class EarningsTest:
    """Store what 42 U.S.C. 403(f)(5) counts, in exact cents.

    One unresolved part makes all three amounts ``None``. ``unresolved``
    lists each such part, in the order of the part IDs.
    """

    wages: Fraction | None
    net_self_employment: Fraction | None
    total: Fraction | None
    unresolved: tuple[UnresolvedPart, ...]


@dataclass(frozen=True)
class EarningsRecord:
    """Store one person-year's pay with its payroll and earnings test.

    ``payroll`` leaves parts of unresolved coverage out of creditable pay.
    ``least`` and ``most`` bound creditable pay, before the yearly maximum
    and after it, over every way to resolve them; their other amounts are
    no bounds. A refused year keeps ``pay`` and has no amounts.
    """

    pay: PayYear
    payroll: PersonPayroll | None
    least: PersonPayroll | None
    most: PersonPayroll | None
    earnings_test: EarningsTest | None
    refusal: str | None


@dataclass(frozen=True)
class Count:
    """Count one label's person-years in one year, plain and weighted."""

    year: int
    label: str
    rows: int
    weight: Fraction


class Share(NamedTuple):
    """Give a weighted share, or no value and the reason for that."""

    value: Fraction | None
    reason: str | None


@dataclass(frozen=True)
class EarningsRecords:
    """Store the records by year and person, and every label's count."""

    records: tuple[EarningsRecord, ...]
    counts: tuple[Count, ...]

    def share(self, year: int, label: str) -> Share:
        """Return one label's share of everybody's weight in one year.

        Where those weights add up to 0, the share is unknown, not 0.
        """
        label = _text(label, "label", LABELS)
        weights = {
            count.label: count.weight
            for count in self.counts
            if count.year == year
        }
        if label not in weights:
            raise PayrollInputError(f"no count of {label} in {year}")
        if not weights["everybody"]:
            return Share(None, "weights_add_up_to_0")
        return Share(weights[label] / weights["everybody"], None)


def _refusal(pay: PayYear) -> str | None:
    if not pay.parts and not pay.known_zero:
        return "no_pay_record"
    if any(part.amount_cents is None for part in pay.parts):
        return "amount_unknown"
    return None


def _with_statuses(
    pay: PayYear, statuses: Iterable[Status], weight: Fraction
) -> PersonYear:
    statuses = tuple(statuses)
    components = tuple(
        EarningsComponent(
            part.amount_cents,
            StatusProbabilities(
                *(
                    PROBABILITY_DENOMINATOR if name == status else 0
                    for name in STATUSES
                )
            ),
            "church_employee" if part.kind == "church_wage" else "ordinary",
        )
        for part, status in zip(pay.parts, statuses, strict=True)
    )
    return PersonYear(
        pay.person_id,
        pay.year,
        weight,
        components,
        (JointOutcome(statuses, Fraction(1)),),
        pay.odd_year_carry_affected,
    )


def person_year(pay: PayYear) -> PersonYear:
    """Return the payroll input, with probability one on the given statuses.

    Somebody of weight 0 gets one too. Annual payroll counts that row and
    adds nothing for it, but refuses a year in which all weights are 0.
    """
    _require_type(pay, PayYear)
    refusal = _refusal(pay)
    if refusal:
        raise PayrollInputError(f"a refused year has no payroll: {refusal}")
    return _with_statuses(
        pay, (part.coverage for part in pay.parts), pay.weight
    )


def _payroll(
    pay: PayYear, statuses: Iterable[Status], parameters: PayrollParameters
) -> PersonPayroll:
    """Work out one person's payroll, in which the weight plays no part."""
    payroll = compute_person_year(
        _with_statuses(pay, statuses, Fraction(1)), parameters
    )
    return replace(payroll, weight=pay.weight)


def _resolved(pay: PayYear, *, gains_covered: bool) -> tuple[Status, ...]:
    """Cover the unresolved gains or the unresolved losses, not both."""

    def status(part: PayPart) -> Status:
        if part.coverage != "unresolved":
            return part.coverage
        gain = part.amount_cents > 0
        if gain != gains_covered:
            return "noncovered"
        # Pay of unknown type: a gain could be a wage, a loss could not.
        unknown = "covered_wage" if gain else "covered_self_employment"
        return _RULES[part.kind].covered or unknown

    return tuple(map(status, pay.parts))


def _most(pay: PayYear, parameters: PayrollParameters) -> PersonPayroll:
    if any(
        part.kind == "unknown"
        and part.coverage == "unresolved"
        and part.amount_cents > 0
        for part in pay.parts
    ):
        # Such a gain could be a wage, or lift a business over the $400 of
        # 42 U.S.C. 411(b)(2) or church pay over the $100 of 411(i)(2). A
        # wage, with both thresholds 0, bounds all three; it is too high by
        # less than the thresholds' sum.
        parameters = replace(
            parameters, se_threshold_cents=0, church_threshold_cents=0
        )
    return _payroll(pay, _resolved(pay, gains_covered=True), parameters)


def _earnings_test(
    parts: tuple[PayPart, ...], parameters: PayrollParameters
) -> EarningsTest:
    unresolved = tuple(
        UnresolvedPart(
            part.part_id,
            _RULES[part.kind].unresolved_reason,
            Fraction(part.amount_cents),
        )
        for part in sorted(parts, key=lambda part: part.part_id)
        if part.earnings_test == "unresolved"
    )
    if unresolved:
        return EarningsTest(None, None, None, unresolved)
    sums = dict.fromkeys(KINDS, Fraction())
    for part in parts:
        if part.earnings_test == "counts":
            sums[part.kind] += part.amount_cents
    # 403(f)(5)(C): wages without the yearly maximum, and work that isn't
    # covered employment too.
    wages = sums["wage"]
    # 403(f)(5)(B): net earnings as 411 has them, before its thresholds.
    # The deduction of 411(a)(11) is a share of net earnings, so a net loss
    # gets none; 411(i) keeps church pay apart from a business loss.
    factor = 1 - parameters.net_earnings_tax_rate / 2
    business = sums["self_employment"]
    if business > 0:
        business *= factor
    net = business + sums["church_wage"] * factor
    return EarningsTest(wages, net, wages + net, ())


def earnings_record(
    pay: PayYear, parameters: PayrollParameters
) -> EarningsRecord:
    """Return one person-year's record, or its refusal, in exact cents."""
    _require_type(pay, PayYear)
    _require_type(parameters, PayrollParameters)
    refusal = _refusal(pay)
    if refusal:
        return EarningsRecord(pay, None, None, None, None, refusal)
    return EarningsRecord(
        pay,
        _payroll(pay, (part.coverage for part in pay.parts), parameters),
        _payroll(pay, _resolved(pay, gains_covered=False), parameters),
        _most(pay, parameters),
        _earnings_test(pay.parts, parameters),
        None,
    )


def _labels(record: EarningsRecord) -> set[str]:
    if record.refusal:
        return {"everybody", "refused", record.refusal}
    open_questions = {part.reason for part in record.earnings_test.unresolved}
    if any(part.coverage == "unresolved" for part in record.pay.parts):
        open_questions.add("coverage_unresolved")
    state = "unresolved" if open_questions else "complete"
    return {"everybody", state} | open_questions


def earnings_records(
    pays: Iterable[PayYear],
    parameters_by_year: Mapping[int, PayrollParameters],
) -> EarningsRecords:
    """Return the records by year and person, with every label's count.

    A refused year counts as refused and under its refusal only.
    """
    if not isinstance(pays, Iterable):
        raise PayrollInputError("pays must be a sequence of PayYear")
    if not isinstance(parameters_by_year, Mapping):
        raise PayrollInputError("parameters_by_year must be a mapping")
    by_key: dict[tuple[int, str], PayYear] = {}
    for pay in pays:
        _require_type(pay, PayYear)
        key = (pay.year, pay.person_id)
        if key in by_key:
            raise PayrollInputError("a person-year is given twice")
        by_key[key] = pay
    years = sorted({year for year, _ in by_key})
    # Look each year up once, so that all its people have the same law. Even
    # asking whether the year is there would be a second look.
    parameters, missing = {}, []
    for year in years:
        try:
            parameters[year] = parameters_by_year[year]
        except KeyError:
            missing.append(year)
    if missing:
        raise PayrollInputError(f"missing parameters for years {missing}")
    records = tuple(
        earnings_record(by_key[key], parameters[key[0]])
        for key in sorted(by_key)
    )
    weights: dict[tuple[int, str], list[Fraction]] = {
        (year, label): [] for year in years for label in LABELS
    }
    for record in records:
        for label in _labels(record):
            weights[record.pay.year, label].append(record.pay.weight)
    return EarningsRecords(
        records,
        tuple(
            Count(year, label, len(found), sum(found, Fraction()))
            for (year, label), found in weights.items()
        ),
    )


def work_earnings(
    record: EarningsRecord,
    wages_by_month: tuple[int, ...],
    self_employment_months: tuple[int, ...],
    substantial_service_months: tuple[int, ...],
) -> WorkEarnings:
    """Return the retirement ledger's input, in dollars.

    The caller supplies the counted wages of each month, in cents, and the
    months of self-employment and of substantial services. These have no
    default: 42 U.S.C. 403(f)(4)(A) presumes such services in every month
    until it's shown that there were none.
    """
    _require_type(record, EarningsRecord)
    test = record.earnings_test
    if test is None or test.total is None:
        raise PayrollInputError("the record has no earnings-test total")
    for months in (
        wages_by_month,
        self_employment_months,
        substantial_service_months,
    ):
        if type(months) is not tuple:
            raise PayrollInputError("months must be a tuple")
    if len(wages_by_month) != 12:
        raise PayrollInputError("wages_by_month must hold twelve months")
    for wage in wages_by_month:
        _integer(wage, "a monthly wage")
    if sum(wages_by_month) != test.wages:
        raise PayrollInputError(
            "the monthly wages must add up to the counted wages"
        )
    return WorkEarnings(
        tuple(Fraction(wage, 100) for wage in wages_by_month),
        test.net_self_employment / 100,
        self_employment_months,
        substantial_service_months,
    )
