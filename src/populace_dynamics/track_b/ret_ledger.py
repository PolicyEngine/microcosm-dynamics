"""R2: an exact, single-record calendar-year RET ledger.

Verification class: statutory conformance. Admitted scope: retirement
earnings-test mechanics on invented cases and published statutory examples;
no population, behavioral, or forecast claim. Authority: Act 203(b), (f),
(h); 20 CFR 404.415, .428-.441; POMS RS 02501.021-.155. Captured sources
and exact worked examples are pinned in tests/data/track_b/ret_ledger_sources.

Annual limits and exact rates always come from R1. G supplies monthly dime
rates after the maximum, age and dual-entitlement reductions, and ORIGINAL
rates before those reductions for partial-payment shares (RS 02501.110).
Actual deductions and estimated full-month suspensions are separate runs.
Net due is exact BEFORE 215(g); payment is its whole-dollar floor. Rounding
loss is consequently not an additional work deduction or crediting month.

Worker protections apply to that worker's excess, not another worker's
excess charged against their benefit (Act 203(f)(1); RS 02501.140). In
particular a deemed-entitled CDB recipient can be charged the NH's excess.
Auxiliary work readjusts binding family-maximum rates through G when the
caller supplies the monthly statutory and household facts. Other deduction
events remain refused. No unsupported row is dropped
from an outcome denominator or silently computed as a single worker.
Before the NH's death, a spouse's or child's benefit needs the NH's own
entitlement that month (20 CFR 404.330, .350(a)); an independently entitled
divorced spouse's doesn't (404.331). An ordinary mother's or father's
benefit needs a listed child, and a record without one keeps its row as a
refusal. A deemed benefit is on this record for deductions only (Act
203(b)(1); CFR .420), so in a deemed month its recipient is outside this
family's maximum and G context.
G's declared monthly own-benefit facts establish two-record entitlement;
an optional annual declaration must agree with those facts, except that a
deemed month can hold an own benefit that no context shows. Actual or
estimated excess on two records remains refused, because this module doesn't
charge two records together (RS 02501.145-.150).
Supplied G cohorts constrain the RET FRA declaration to the whole possible
attainment-month interval, for the NH and every auxiliary. The old-age FRA
governs all roles, including survivors (Act 203(f)(9); RS 02501.021B.3).
Applied own delayed credits establish FRA by the supplied context month;
age reductions and the deceased worker's credits do not establish a
survivor's current age. Contradictions error before coverage refusals.
Every known cohort for one person agrees across monthly contexts,
including record and own-benefit fields; missing cohorts add no constraint.
Declared NH entitlement agrees with RET before any coverage refusal.
Rate and own-benefit eligibility comparisons precede a held refusal only
when no declared condition can change that fact. G's explicit fact table
and canonical benefit helpers establish those comparisons; protected or
otherwise unresolved facts retain their original coverage refusal.
Every raw month-set element must be an integer month before deduplication;
malformed input raises before a coverage refusal can become an outcome.

Monthly limits are exact annual/12, including the fractional amounts in
Act 203(f)(8)(D)(v)-(vi) for 2000/2001. The chart ceiling is an explicitly
nonstatutory operational sensitivity, never the default. CFR .440 and POMS
.110 require stopping reapportionment when capped overflow is below $1:
retain the last shares, cap beneficiaries at their rates, and disclose the
unpaid residual separately. Final deductions equal excess charged plus
that residual; the residual is neither excess charged nor a crediting
event by itself. Complete redistribution is unavailable.

R2 result values and outcomes share the package-private provenance seal
with G and R3. Only computation builds them; consumption validates their
identities and nested seals. Serialization is an input error: persist
declared inputs and recompute. Public entries validate declared schemas
once, then compute with owned snapshots and built-in fractions. RET
refusals bind exactly RETUnsupportedReason while retaining
FamilyConfigurationUnsupported as the shared catch type. The common
denominator counts every layer's sealed rows;
RET money aggregation accepts only RETOutcome and RETLedger values.
Beneficiary identities and partial-payment keys are nonempty built-in
strings, so caller-defined hashing cannot change sealed ledger lookups.
Ordered monthly arrays and outcome collections admit tuple/list only and
become tuples without dropping elements. Month memberships become
frozensets. Evaluators check provenance, layer and integrity, not freshness
or family attribution. A callback may return an earlier genuine result or
re-raise a genuine refusal; attribution, key and weight remain declarations.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from fractions import Fraction
from math import ceil, floor
from types import MappingProxyType

from populace_dynamics.track_b import gross_benefits as g
from populace_dynamics.track_b._provenance import (
    _check_refusal,
    _check_seal,
    _checked_result,
    _computed,
    _construct_declared,
    _declared_input,
    _detached_result,
    _exact_number,
    _sealed_refusal,
    _sealed_result,
    _SealedOutcome,
    _SealedResult,
    _validated_entry,
)
from populace_dynamics.track_b.gross_benefits import (
    FamilyConfigurationUnsupported,
    FamilyDenominator,
    FamilyTargetBlocked,
    InvalidFamilyInput,
    _check_evaluation_inputs,
    _count_family_outcomes_validated,
    _whole_dollars_validated,
)
from populace_dynamics.track_b.ret_grace import (
    DISABILITY_TYPES,
    BenefitType,
    GraceYearDecision,
)
from populace_dynamics.track_b.ret_params import (
    RETParameters,
    load_ret_parameters,
)


class RETUnsupportedReason(Enum):
    YEAR_BEFORE_2000 = "payment_year_before_2000"
    FISCAL_YEAR = "fiscal_taxable_year"
    SHORT_TAXABLE_YEAR = "short_taxable_year"
    PRORATED_SUSPENSION = "prorated_work_suspension"
    DEFERRED_SUSPENSION = "deferred_work_suspension"
    PROTEST_PARTIAL_SUSPENSION = "protested_partial_work_suspension"
    FAMILY_CONTEXT_REQUIRED = "deduction_readjustment_requires_family_context"
    TWO_RECORD_EARNINGS = "excess_earnings_on_two_records"
    FOREIGN_WORK = "noncovered_foreign_work"
    VOCATIONAL_REHABILITATION = "vocational_rehabilitation_refusal"
    OTHER_DEDUCTION = "other_deduction_event"
    DEEMED_ENTITLEMENT_BASIS = "deemed_entitlement_marriage_basis"
    PARENT_WITHOUT_LISTED_CHILD = (
        "mother_father_benefit_without_a_listed_child"
    )


# Preserve the R2 module's original import name.
UnsupportedReason = RETUnsupportedReason


@_sealed_refusal(RETUnsupportedReason)
class RETConfigurationUnsupported(FamilyConfigurationUnsupported):
    """A retained coverage refusal with an R2-specific reason."""


class RecordKind(Enum):
    """Whether the NH is alive when the record year starts.

    ``RETIREMENT`` and ``DISABILITY`` mean the same thing to RET: a living
    NH. The NH's own benefit type in each month says which benefit is paid
    and which kind of G context fits, so either covers a year in which the
    NH moves from DIB to RIB.
    """

    RETIREMENT = "retirement"
    DISABILITY = "disability"
    DECEASED = "deceased"


class SuspensionMethod(Enum):
    FULL_MONTH = "full_month"
    PRORATED = "prorated"
    DEFERRED = "deferred"
    PROTEST_PARTIAL = "protest_partial"


class MonthlyLimitPolicy(Enum):
    """Statutory twelfth or explicitly nonstatutory chart sensitivity."""

    EXACT_TWELFTH = "exact_twelfth"
    NONSTATUTORY_CHART_CEILING = "nonstatutory_chart_ceiling"


class NESEProrationPolicy(Enum):
    FLOOR = "floor"
    DROP_CENTS = "drop_cents"


def _exact(value: object, label: str) -> Fraction:
    if isinstance(value, float):
        raise InvalidFamilyInput(f"{label} requires an exact number")
    return _exact_number(value, label)


def _identity(value: object, label: str) -> str:
    if type(value) is not str or not value.strip():
        raise InvalidFamilyInput(f"{label} needs a nonempty built-in identity")
    return value


def _sequence(values: Iterable[object], label: str) -> tuple:
    if isinstance(values, (str, bytes, Mapping)):
        raise InvalidFamilyInput(f"{label} must be a sequence")
    try:
        return tuple(values)
    except TypeError as error:
        raise InvalidFamilyInput(f"{label} must be a sequence") from error


def _months(values: Iterable[int], label: str) -> frozenset[int]:
    try:
        raw = tuple(values)
    except TypeError as error:
        raise InvalidFamilyInput(f"{label} must contain months") from error
    if any(type(m) is not int or not 1 <= m <= 12 for m in raw):
        raise InvalidFamilyInput(f"{label} must contain months 1 through 12")
    return frozenset(raw)


def _fra(month: int | None) -> None:
    if month is not None and (type(month) is not int or not 0 <= month <= 12):
        raise InvalidFamilyInput("FRA month must be None or 0 through 12")


def _rates(values: Iterable[object], label: str) -> tuple[Fraction, ...]:
    result = tuple(_exact(v, label) for v in _sequence(values, label))
    if len(result) != 12 or any(
        v < 0 or (v * 10).denominator != 1 for v in result
    ):
        raise InvalidFamilyInput(
            f"{label} needs twelve nonnegative dime rates"
        )
    return result


@_declared_input
@dataclass(frozen=True)
class WorkEarnings:
    """RET-countable wages earned, annual NESE, and service-month facts.

    Wages already exclude items outside RS 02505.005; substantial services
    are an explicit RS 02505.065 input, not an inferred income threshold.
    NESE may be a loss. A nonzero NESE needs its months of self-employment.
    """

    wages: tuple[Fraction, ...] = (Fraction(0),) * 12
    nese: Fraction = Fraction(0)
    self_employment_months: frozenset[int] = field(default_factory=frozenset)
    substantial_service_months: frozenset[int] = field(
        default_factory=frozenset
    )

    def __post_init__(self):
        wages = tuple(
            _exact(v, "Wages") for v in _sequence(self.wages, "Wages")
        )
        nese = _exact(self.nese, "NESE")
        se = _months(self.self_employment_months, "Self-employment months")
        services = _months(
            self.substantial_service_months, "Substantial services"
        )
        if len(wages) != 12 or any(w < 0 for w in wages):
            raise InvalidFamilyInput("Supply twelve nonnegative monthly wages")
        if (nese and not se) or not services <= se:
            raise InvalidFamilyInput(
                "NESE and services require self-employment months"
            )
        object.__setattr__(self, "wages", wages)
        object.__setattr__(self, "nese", nese)
        object.__setattr__(self, "self_employment_months", se)
        object.__setattr__(self, "substantial_service_months", services)


@_declared_input
@dataclass(frozen=True)
class RETBeneficiary:
    """One person's monthly G rates and dated entitlement/work facts.

    ``fra_month=0`` means FRA before this year, ``None`` means after it.
    Survivors use the RIB FRA. ``divorced_months`` lists months with at
    least two years since divorce; prior NH RIB entitlement is the other
    Act 203(b)(2) exception. ``deemed_entitled`` and
    ``deemed_married_to_nh`` assert the married recipient in Act 203(b)(1)
    / CFR .420; both require the marriage, so an unmarried deemed recipient
    (RS 02501.140's broader wording) is an input error: that person is not
    on this NH's ledger. No month is deemed without both flags. With them,
    ``deemed_months`` names the deemed months when the person also has a
    benefit on this record, and ``None`` means every entitled month.
    In a deemed month the person is outside this family's maximum, so that
    month's G context leaves them out.
    An ordinary child's Act 203(b)(1) age facts need
    explicit ``deemed_child_age_18_months``; such a married non-disabled
    child is entitled only if 402(d)(5) kept the benefit through a marriage
    in whose month, or in the third month before which, the child was
    under a disability (402(s)(2)); recovery may come before or after the
    marriage. CFR .420 omits that residual case, so it stays refused. Own
    two-record excess is still refused.
    ``two_record_entitlement=None`` derives entitlement from supplied G
    monthly own-benefit facts, or asserts no known two-record entitlement
    without context. An explicit boolean must agree with those G facts.
    A G context leaves a person out of a deemed month, so nothing is derived
    from one. The caller must declare an own entitlement held then as
    ``True``, which stands even if the contexts for the person's other months
    show none. Left ``None``, with no context that shows an own benefit, RET
    charges own excess as if there were no second record. This module doesn't
    charge two records together (RS 02501.145-.150).
    ``own_work_exempt_months`` must stay empty: Act 203(f)(1)(C) reaches
    only a child under a disability that month or three months before
    (202(s)(3)), and (D) reaches a widow(er) entitled before 60, who starts
    as a disabled widow(er). The ledger exempts CDB and DWB months
    automatically. SSA converts a DWB to an aged widow(er)'s benefit at the
    survivor FRA (RS 00615.310A), but (D) still exempts this person. Declare
    ``DWB`` for them until the old-age FRA: RET charges a ``WIDOW`` month.
    From the survivor FRA, the disabled role's ``reduction_months`` in a G
    context leave out every credited month (402(q)(1)(B)(ii)(II)). If none is
    left, that role can't hold the record, so give these months no G context.
    """

    beneficiary_id: str
    benefit_types: tuple[BenefitType, ...]
    entitled_months: frozenset[int]
    gross_rates: tuple[Fraction, ...]
    original_rates: tuple[Fraction, ...]
    earnings: WorkEarnings = field(default_factory=WorkEarnings)
    estimated_earnings: WorkEarnings | None = None
    fra_month: int | None = None
    grace: GraceYearDecision | None = None
    estimated_grace: GraceYearDecision | None = None
    divorced_months: frozenset[int] = field(default_factory=frozenset)
    nh_entitled_before_divorce: bool = False
    deemed_entitled: bool = False
    deemed_married_to_nh: bool = False
    deemed_child_age_18_months: frozenset[int] = field(
        default_factory=frozenset
    )
    death_month: int | None = None
    own_work_exempt_months: frozenset[int] = field(default_factory=frozenset)
    two_record_entitlement: bool | None = None
    deemed_months: frozenset[int] | None = None

    def __post_init__(self):
        _identity(self.beneficiary_id, "A beneficiary")
        types = _sequence(self.benefit_types, "Benefit types")
        if len(types) != 12 or any(
            not isinstance(t, BenefitType) for t in types
        ):
            raise InvalidFamilyInput("Supply twelve BenefitType values")
        entitled = _months(self.entitled_months, "Entitled months")
        gross = _rates(self.gross_rates, "Gross rates")
        original = _rates(self.original_rates, "Original rates")
        for name in (
            "divorced_months",
            "own_work_exempt_months",
            "deemed_child_age_18_months",
        ):
            object.__setattr__(self, name, _months(getattr(self, name), name))
        for name in (
            "nh_entitled_before_divorce",
            "deemed_entitled",
            "deemed_married_to_nh",
        ):
            if type(getattr(self, name)) is not bool:
                raise InvalidFamilyInput(f"{name} must be boolean")
        if (
            self.two_record_entitlement is not None
            and type(self.two_record_entitlement) is not bool
        ):
            raise InvalidFamilyInput(
                "two_record_entitlement must be boolean or None"
            )
        _fra(self.fra_month)
        if not isinstance(self.earnings, WorkEarnings) or (
            self.estimated_earnings is not None
            and not isinstance(self.estimated_earnings, WorkEarnings)
        ):
            raise InvalidFamilyInput("Supply explicit WorkEarnings")
        for decision in (self.grace, self.estimated_grace):
            if decision is not None:
                _checked_result(decision, GraceYearDecision, "grace decision")
        if self.death_month is not None:
            _months((self.death_month,), "Death month")
            if any(m >= self.death_month for m in entitled):
                raise InvalidFamilyInput(
                    "No own entitlement in or after death month"
                )
            for work in (self.earnings, self.estimated_earnings):
                if work is not None and (
                    any(work.wages[self.death_month :])
                    or any(
                        m > self.death_month
                        for m in work.self_employment_months
                    )
                ):
                    raise InvalidFamilyInput(
                        "No work earned after the death month"
                    )
        if any(gross[m - 1] and m not in entitled for m in range(1, 13)):
            raise InvalidFamilyInput("Nonzero gross requires entitlement")
        if any(gross[m - 1] and not original[m - 1] for m in entitled):
            raise InvalidFamilyInput(
                "A positive gross needs a positive original share"
            )
        if any(
            types[m - 1] is not BenefitType.DIVORCED_SPOUSE
            for m in self.divorced_months
        ):
            raise InvalidFamilyInput(
                "Divorce exception months need divorced-spouse benefits"
            )
        if self.own_work_exempt_months:
            raise InvalidFamilyInput(
                "The ledger exempts only disability-based months; declare "
                "the months that Act 203(f)(1)(C)-(D) exempts as CDB or DWB"
            )
        if self.deemed_months is not None:
            deemed = _months(self.deemed_months, "deemed_months")
            if not self.deemed_entitled:
                raise InvalidFamilyInput(
                    "Deemed months require deemed_entitled=True"
                )
            if not deemed:
                raise InvalidFamilyInput(
                    "Name at least one deemed month, or leave deemed_months out"
                )
            if not deemed <= entitled:
                raise InvalidFamilyInput(
                    "Every deemed month must be an entitled month"
                )
            object.__setattr__(self, "deemed_months", deemed)
        if self.deemed_entitled:
            deemed = entitled if self.deemed_months is None else deemed
            # Act 203(b)(1) and 20 CFR 404.420 deem only a recipient married
            # to the NH; RS 02501.140's broader wording yields to them.
            # Source conflict us:oasdi-ret-deemed-entitlement-basis
            if not self.deemed_married_to_nh:
                raise InvalidFamilyInput(
                    "Deemed entitlement requires marriage to the NH "
                    "(Act 203(b)(1); 20 CFR 404.420)"
                )
            if any(
                types[m - 1]
                not in (
                    BenefitType.CHILD,
                    BenefitType.CDB,
                    BenefitType.MOTHER_FATHER,
                )
                for m in deemed
            ):
                raise InvalidFamilyInput(
                    "Deemed entitlement requires child or mother/father benefits"
                )
            if any(
                types[m - 1] is BenefitType.CHILD
                and m not in self.deemed_child_age_18_months
                for m in deemed
            ):
                raise InvalidFamilyInput(
                    "Deemed child's age 18 facts must be explicit"
                )
        object.__setattr__(self, "benefit_types", types)
        object.__setattr__(self, "entitled_months", entitled)
        object.__setattr__(self, "gross_rates", gross)
        object.__setattr__(self, "original_rates", original)


def _deemed_months(b: RETBeneficiary) -> frozenset[int]:
    if not b.deemed_entitled:
        return frozenset()
    return b.entitled_months if b.deemed_months is None else b.deemed_months


@_declared_input
@dataclass(frozen=True)
class RETFamilyMonth:
    """G's declared monthly inputs, including household memberships.

    ``beneficiaries`` names every auxiliary entitled this month except a
    deemed one, whose benefit another record pays. ``state.kind`` follows
    the NH's own benefit this month: ``DISABILITY`` for DIB, ``SURVIVOR`` on
    a deceased record and ``RETIREMENT`` otherwise. No context fits a
    survivor's benefit in the year of an NH who was living.
    Ordered beneficiaries accept tuple/list; household keys and values are
    nonempty built-in strings. These are the same dated inputs used to
    compute the RET beneficiary's gross/original rates, not inferred from
    those rates. Household membership is the caller's GN 02603.090 fact.
    """

    state: g.RecordState
    beneficiaries: tuple[g.Beneficiary, ...]
    params: g.SSAParameters
    households: Mapping[str, str]
    standalone: bool = True

    def __post_init__(self):
        ids = tuple(b.beneficiary_id for b in self.beneficiaries)
        if len(set(ids)) != len(ids):
            raise InvalidFamilyInput("Duplicate monthly family beneficiary")
        if set(self.households) != set(ids):
            raise InvalidFamilyInput(
                "Households must identify every monthly family beneficiary"
            )
        for key, household in self.households.items():
            _identity(key, "Household beneficiary")
            _identity(household, "Household")
        object.__setattr__(self, "households", dict(self.households))


def _check_fra_facts(
    beneficiary: RETBeneficiary,
    year: int,
    month: int,
    birth_year: int | None,
    own: g.OwnBenefit | None,
    params: g.SSAParameters,
) -> None:
    """Reject only FRA declarations impossible under supplied G facts.

    Act 203(f)(9), CFR .430(b)/.434(c), RS 02501.021B.3: every role uses
    old-age FRA, not the widow's age-reduction schedule. SSA cohort years
    run Jan 2 through the following Jan 1 (RS 00615.003); age attainment
    precedes the birthday, so the possible FRA months span eleven months
    after the earliest one. Missing dates leave the entire interval open.
    Own DRCs establish only that FRA has occurred by this snapshot; do
    not infer an exact FRA date or use another person's inherited DRCs.
    """
    if own is not None and own.birth_year is not None:
        if birth_year is not None and birth_year != own.birth_year:
            raise InvalidFamilyInput(
                "G own and beneficiary birth cohorts differ"
            )
        birth_year = own.birth_year
    earliest = latest = None
    if birth_year is not None:
        earliest = birth_year * 12 + g._fra_months(birth_year, params)
        latest = earliest + 11
    if own is not None and own.delayed_credit_months:
        known_by = year * 12 + month - 1
        latest = known_by if latest is None else min(latest, known_by)
    fra = beneficiary.fra_month
    if fra is None:
        consistent = latest is None or latest >= (year + 1) * 12
    elif fra == 0:
        consistent = earliest is None or earliest < year * 12
    else:
        declared = year * 12 + fra - 1
        consistent = (earliest is None or earliest <= declared) and (
            latest is None or declared <= latest
        )
    if earliest is not None and latest is not None and earliest > latest:
        consistent = False
    if not consistent:
        raise InvalidFamilyInput(
            "RET FRA declaration contradicts G birth cohort or own delayed credits"
        )


@_declared_input
@dataclass(frozen=True)
class RecordYear:
    year: int
    nh_id: str
    kind: RecordKind = RecordKind.RETIREMENT
    beneficiaries: tuple[RETBeneficiary, ...] = ()
    family_maximum_binding_months: frozenset[int] = field(
        default_factory=frozenset
    )
    other_deduction_months: frozenset[int] = field(default_factory=frozenset)
    fiscal_year: bool = False
    short_taxable_year: bool = False
    suspension_method: SuspensionMethod = SuspensionMethod.FULL_MONTH
    foreign_work: bool = False
    vocational_rehabilitation_refusal: bool = False
    family_months: Mapping[int, RETFamilyMonth] = field(default_factory=dict)

    def __post_init__(self):
        if type(self.year) is not int or self.year < 1:
            raise InvalidFamilyInput("Payment year must be positive")
        _identity(self.nh_id, "The number holder")
        if not isinstance(self.kind, RecordKind) or not isinstance(
            self.suspension_method, SuspensionMethod
        ):
            raise InvalidFamilyInput(
                "Use explicit record and suspension kinds"
            )
        beneficiaries = _sequence(self.beneficiaries, "Beneficiaries")
        if not beneficiaries or any(
            not isinstance(b, RETBeneficiary) for b in beneficiaries
        ):
            raise InvalidFamilyInput("A record needs explicit beneficiaries")
        ids = [b.beneficiary_id for b in beneficiaries]
        if len(ids) != len(set(ids)):
            raise InvalidFamilyInput("Duplicate beneficiary identity")
        if (self.nh_id in ids) == (self.kind is RecordKind.DECEASED):
            raise InvalidFamilyInput(
                "Living NH must be present; deceased NH must be absent"
            )
        nh = None
        if self.kind is not RecordKind.DECEASED:
            nh = beneficiaries[ids.index(self.nh_id)]
        for name in (
            "fiscal_year",
            "short_taxable_year",
            "foreign_work",
            "vocational_rehabilitation_refusal",
        ):
            if type(getattr(self, name)) is not bool:
                raise InvalidFamilyInput(f"{name} must be boolean")
        for name in (
            "family_maximum_binding_months",
            "other_deduction_months",
        ):
            object.__setattr__(self, name, _months(getattr(self, name), name))
        for b in beneficiaries:
            if b.deemed_entitled:
                if nh is None or b is nh:
                    raise InvalidFamilyInput(
                        "Deemed entitlement requires a living NH other than "
                        "the deemed person"
                    )
                if any(
                    m not in nh.entitled_months
                    or nh.benefit_types[m - 1] is not BenefitType.RIB
                    for m in _deemed_months(b)
                ):
                    raise InvalidFamilyInput(
                        "Deemed entitlement requires the NH's RIB entitlement"
                    )
            for decision in (b.grace, b.estimated_grace):
                if decision is None:
                    continue
                _checked_result(decision, GraceYearDecision, "grace decision")
                if decision.next_state.last_processed_year != self.year:
                    raise InvalidFamilyInput(
                        "Grace evidence must belong to the payment year"
                    )
                if not decision.met_eligible_months <= b.entitled_months:
                    raise InvalidFamilyInput(
                        "Grace eligibility requires entitlement"
                    )
            if b.beneficiary_id == self.nh_id:
                if any(
                    b.benefit_types[m - 1]
                    not in (BenefitType.RIB, BenefitType.DIB)
                    for m in b.entitled_months
                ):
                    raise InvalidFamilyInput("A living NH receives RIB or DIB")
        object.__setattr__(self, "beneficiaries", beneficiaries)
        _months(self.family_months, "Family context months")
        contextual_people = set()
        contextual_two_records = set()
        cohorts: dict[str, int] = {}

        def remember_cohort(person: str, cohort: int | None) -> None:
            # As in G's household check: one identity has one SSA cohort
            # (402(q)(6); RS 00615.003/.010). Omission is not disagreement.
            if cohort is None:
                return
            if person in cohorts and cohorts[person] != cohort:
                raise InvalidFamilyInput(
                    f"{person}'s birth_year differs across monthly contexts"
                )
            cohorts[person] = cohort

        insured_at_death = None
        for month, context in self.family_months.items():
            if nh is None:
                expected_kind = g.FamilyKind.SURVIVOR
            elif (
                month in nh.entitled_months
                and nh.benefit_types[month - 1] is BenefitType.DIB
            ):
                expected_kind = g.FamilyKind.DISABILITY
            else:
                expected_kind = g.FamilyKind.RETIREMENT
            if context.state.kind is not expected_kind:
                raise InvalidFamilyInput(
                    "G context kind does not fit the NH's benefit in month "
                    f"{month}"
                )
            status = context.state.insured_at_death
            if status is not None:
                if (
                    insured_at_death is not None
                    and status is not insured_at_death
                ):
                    raise InvalidFamilyInput(
                        "insured_at_death differs across monthly contexts"
                    )
                insured_at_death = status
            auxiliary_ids = {
                b.beneficiary_id
                for b in beneficiaries
                if b.beneficiary_id != self.nh_id
                and month in b.entitled_months
                and month not in _deemed_months(b)
            }
            if {
                b.beneficiary_id for b in context.beneficiaries
            } != auxiliary_ids:
                raise InvalidFamilyInput(
                    "G context must name every entitled RET auxiliary "
                    "except a deemed one"
                )
            role_types = {
                g.Role.SPOUSE: (BenefitType.SPOUSE,),
                g.Role.SPOUSE_CHILD_IN_CARE: (BenefitType.SPOUSE,),
                g.Role.DIVORCED_SPOUSE: (BenefitType.DIVORCED_SPOUSE,),
                g.Role.CHILD: (BenefitType.CHILD, BenefitType.CDB),
                g.Role.WIDOW: (BenefitType.WIDOW,),
                g.Role.SURVIVING_DIVORCED_SPOUSE: (BenefitType.WIDOW,),
                g.Role.MOTHER_FATHER: (BenefitType.MOTHER_FATHER,),
                g.Role.DISABLED_WIDOW: (BenefitType.DWB,),
                g.Role.DISABLED_SURVIVING_DIVORCED_SPOUSE: (BenefitType.DWB,),
            }
            ret_people = {b.beneficiary_id: b for b in beneficiaries}
            if self.kind is not RecordKind.DECEASED:
                _check_fra_facts(
                    ret_people[self.nh_id],
                    self.year,
                    month,
                    context.state.worker_birth_year,
                    context.state.worker,
                    context.params,
                )
            remember_cohort(self.nh_id, context.state.worker_birth_year)
            if context.state.worker is not None:
                remember_cohort(self.nh_id, context.state.worker.birth_year)
            for auxiliary in context.beneficiaries:
                _check_fra_facts(
                    ret_people[auxiliary.beneficiary_id],
                    self.year,
                    month,
                    auxiliary.birth_year,
                    auxiliary.own_benefit,
                    context.params,
                )
                remember_cohort(auxiliary.beneficiary_id, auxiliary.birth_year)
                if auxiliary.own_benefit is not None:
                    remember_cohort(
                        auxiliary.beneficiary_id,
                        auxiliary.own_benefit.birth_year,
                    )
                contextual_people.add(auxiliary.beneficiary_id)
                if auxiliary.own_benefit is not None:
                    contextual_two_records.add(auxiliary.beneficiary_id)
                if ret_people[auxiliary.beneficiary_id].benefit_types[
                    month - 1
                ] not in role_types.get(auxiliary.role, ()):
                    raise InvalidFamilyInput("G and RET benefit types differ")
        # A spouse's benefit ends the month before the NH's death (20 CFR
        # 404.332(b)(5)). A survivor's can start in the month of death
        # (404.337(a), .341(a)), and a child can have one on either side
        # (404.352(a)).
        death = 1 if nh is None else nh.death_month or 13
        for month in range(1, 13):
            allowed = {BenefitType.CHILD, BenefitType.CDB}
            if month < death:
                allowed |= {BenefitType.SPOUSE, BenefitType.DIVORCED_SPOUSE}
            else:
                allowed |= {
                    BenefitType.WIDOW,
                    BenefitType.MOTHER_FATHER,
                    BenefitType.DWB,
                }
            for b in beneficiaries:
                if (
                    b.beneficiary_id == self.nh_id
                    or month not in b.entitled_months
                ):
                    continue
                benefit = b.benefit_types[month - 1]
                # A deemed benefit is paid on an earlier record. Marriage to
                # this NH puts it on this ledger (20 CFR 404.341(b)(3), .420).
                if benefit not in allowed and month not in _deemed_months(b):
                    raise InvalidFamilyInput(
                        f"An auxiliary cannot receive {benefit.value} on a "
                        f"{self.kind.value} record in month {month}"
                    )
            # A living worker's spouse or child needs the worker's own
            # entitlement (404.330, .350(a)). An independently entitled
            # divorced spouse doesn't (404.331). A deemed month has passed
            # the RIB check above.
            if month >= death or month in nh.entitled_months:
                continue
            for b in beneficiaries:
                benefit = b.benefit_types[month - 1]
                if (
                    month in b.entitled_months
                    and benefit is not BenefitType.DIVORCED_SPOUSE
                ):
                    raise InvalidFamilyInput(
                        f"An auxiliary cannot receive {benefit.value} in "
                        f"month {month} without the living NH's entitlement"
                    )
        if insured_at_death is g.InsuredAtDeath.CURRENTLY_ONLY:
            # G checks each role against the status in its own months. In
            # an entitled month with no G context, RET checks the declared
            # benefit against the year's status: a widow(er)'s benefit
            # needs a fully insured worker (402(e)(1), (f)(1)).
            needs_fully = {
                BenefitType.WIDOW: "widow",
                BenefitType.DWB: "disabled_widow",
            }
            for beneficiary in beneficiaries:
                for month in sorted(beneficiary.entitled_months):
                    kind = beneficiary.benefit_types[month - 1]
                    if month not in self.family_months and kind in needs_fully:
                        raise InvalidFamilyInput(
                            f"{needs_fully[kind]} requires a fully insured "
                            "worker at death (POMS RS 00301.101)"
                        )
        for beneficiary in beneficiaries:
            key = beneficiary.beneficiary_id
            declared = beneficiary.two_record_entitlement
            if (
                key in contextual_people
                and declared is not None
                and declared != (key in contextual_two_records)
                # No context shows an own benefit held in a deemed month.
                and not (declared and _deemed_months(beneficiary))
            ):
                raise InvalidFamilyInput(
                    "G and RET two-record entitlement facts differ"
                )
        object.__setattr__(self, "family_months", dict(self.family_months))


@_validated_entry
def calculated_excess(earnings: object, exempt: object, rate: object) -> int:
    """Act 203(f)(3); POMS .080: exact multiplication, then dollar floor.

    Scalar primitive also reproduces historical examples outside the
    ledger's supported payment years. Ledger callers never supply a rate.
    """
    income = _exact(earnings, "Earnings")
    amount = _exact(exempt, "Exempt amount")
    fraction = _exact(rate, "Withholding rate")
    if amount < 0 or fraction not in (Fraction(1, 2), Fraction(1, 3)):
        raise InvalidFamilyInput(
            "Use a nonnegative exempt amount and statutory rate"
        )
    return floor(max(Fraction(0), income - amount) * fraction)


@_validated_entry
def countable_earnings(
    earnings: WorkEarnings,
    fra_month: int | None,
    *,
    nese_proration_policy: NESEProrationPolicy = NESEProrationPolicy.FLOOR,
) -> Fraction:
    """RS .080B.2: pre-FRA wages plus monthly dollar-floored NESE.

    Losses use mathematical floor, the literal 'round down' instruction;
    truncation toward zero is an explicit judgment item in the design note.
    NESE is not prorated/rounded outside an FRA-attainment year.
    """
    if type(earnings) is not WorkEarnings:
        raise InvalidFamilyInput("Supply explicit WorkEarnings")
    if not isinstance(nese_proration_policy, NESEProrationPolicy):
        raise InvalidFamilyInput("Use an explicit NESE proration policy")
    _fra(fra_month)
    if fra_month == 0:
        return Fraction(0)
    if fra_month is None:
        return sum(earnings.wages, earnings.nese)
    before = fra_month - 1
    nese = Fraction(0)
    if earnings.self_employment_months:
        quotient = earnings.nese / len(earnings.self_employment_months)
        monthly = (
            floor(quotient)
            # Source conflict us:oasdi-ret-negative-nese-proration
            if nese_proration_policy is NESEProrationPolicy.FLOOR
            else int(quotient)
        )
        nese = Fraction(
            monthly
            * sum(m < fra_month for m in earnings.self_employment_months)
        )
    return sum(earnings.wages[:before], nese)


@_sealed_result
@dataclass(frozen=True, eq=False)
class PartialPaymentAllocation(_SealedResult, Mapping[str, Fraction]):
    """Exact net shares and the unpaid CFR .440 sub-dollar residual.

    Mapping operations refer to shares only. Shares plus the residual
    conserve the partial pool; 215(g)'s check floor is applied afterward.
    Each allocation's residual is in [0, $1), independently of check loss.
    """

    shares: Mapping[str, Fraction]
    undistributed_subdollar_residual: Fraction = Fraction(0)

    def __post_init__(self):
        if not isinstance(self.shares, Mapping):
            raise InvalidFamilyInput("Partial shares require a mapping")
        shares = {
            _identity(k, "Partial shares"): _exact(v, "Partial share")
            for k, v in self.shares.items()
        }
        residual = _exact(self.undistributed_subdollar_residual, "Residual")
        if (
            any(value < 0 for value in shares.values())
            or not 0 <= residual < 1
        ):
            raise InvalidFamilyInput("Invalid partial shares or residual")
        object.__setattr__(
            self, "shares", MappingProxyType(dict(sorted(shares.items())))
        )
        object.__setattr__(self, "undistributed_subdollar_residual", residual)

    def __getitem__(self, key: str) -> Fraction:
        _check_seal(self)
        return self.shares[_identity(key, "Partial-share lookup")]

    def __iter__(self):
        _check_seal(self)
        return iter(self.shares)

    def __len__(self) -> int:
        _check_seal(self)
        return len(self.shares)


@_validated_entry
def partial_payments(
    total: object,
    rates: Mapping[str, object],
    original_rates: Mapping[str, object],
) -> PartialPaymentAllocation:
    """RS .110; CFR .439-.440: capped original-rate apportionment.

    Returns exact net amounts before 215(g), with no intermediate rounding.
    For three or more beneficiaries, stop when capped overflow is below $1
    and retain the last uncapped shares. Record that unpaid overflow apart
    from excess charged. The two-beneficiary rule pays the exact balance.
    """
    if not isinstance(rates, Mapping) or not isinstance(
        original_rates, Mapping
    ):
        raise InvalidFamilyInput("Partial rates require explicit mappings")
    amount = _exact(total, "Partial family benefit")
    caps = {
        _identity(k, "Partial rates"): _exact(v, "Rate")
        for k, v in rates.items()
    }
    weights = {
        _identity(k, "Original rates"): _exact(v, "Original rate")
        for k, v in original_rates.items()
    }
    if (
        set(caps) != set(weights)
        or any(v < 0 for v in caps.values())
        or any(v <= 0 for v in weights.values())
    ):
        raise InvalidFamilyInput(
            "Positive original shares must match nonnegative caps"
        )
    if amount < 0 or amount > sum(caps.values(), Fraction(0)):
        raise InvalidFamilyInput(
            "Partial total must be bounded by available rates"
        )
    remaining = amount
    active = set(caps)
    result: dict[str, Fraction] = {}
    while active:
        weight = sum((weights[k] for k in active), Fraction(0))
        shares = {k: remaining * weights[k] / weight for k in active}
        capped = {k for k in active if shares[k] > caps[k]}
        if not capped:
            result.update(shares)
            break
        overflow = sum((shares[k] - caps[k] for k in capped), Fraction(0))
        if len(caps) >= 3 and overflow < 1:
            result.update({k: min(shares[k], caps[k]) for k in active})
            return _computed(
                PartialPaymentAllocation,
                result,
                undistributed_subdollar_residual=overflow,
            )
        for k in capped:
            result[k] = caps[k]
            remaining -= caps[k]
        active -= capped
    return _computed(PartialPaymentAllocation, result)


@_sealed_result
@dataclass(frozen=True)
class BeneficiaryMonth(_SealedResult):
    beneficiary_id: str
    month: int
    gross: Fraction
    net_due: Fraction
    deduction: Fraction
    payment: int
    provisional_net: Fraction
    provisional_deduction: Fraction
    provisional_payment: int
    nh_deduction: Fraction
    own_deduction: Fraction

    def __post_init__(self):
        _identity(self.beneficiary_id, "A monthly result")
        _months((self.month,), "Result month")
        for name in (
            "gross",
            "net_due",
            "deduction",
            "provisional_net",
            "provisional_deduction",
            "nh_deduction",
            "own_deduction",
        ):
            value = _exact(getattr(self, name), name)
            if value < 0:
                raise InvalidFamilyInput(
                    "Monthly result amounts must be nonnegative"
                )
            object.__setattr__(self, name, value)
        if (
            self.gross != self.net_due + self.deduction
            or self.gross != self.provisional_net + self.provisional_deduction
            or self.deduction != self.nh_deduction + self.own_deduction
            or (self.gross * 10).denominator != 1
        ):
            raise InvalidFamilyInput(
                "Monthly gross, net and deductions do not reconcile"
            )
        for amount, payment in (
            (self.net_due, self.payment),
            (self.provisional_net, self.provisional_payment),
        ):
            if type(payment) is not int or payment != _whole_dollars_validated(
                amount
            ):
                raise InvalidFamilyInput(
                    "Monthly check must floor its exact net amount"
                )


@_sealed_result
@dataclass(frozen=True)
class RedistributedBeneficiaryMonth(_SealedResult):
    """A month with separately determined final and provisional gross.

    GN 02603.050C/D and RS 02501.160 can give different final and
    provisional gross rates. Delay of a household increase is not a work
    deduction. NH partial shares can also make the reconstructed gross an
    exact fraction of a dime. This separate sealed result preserves the
    original BeneficiaryMonth serialization for previously supported rows.
    """

    beneficiary_id: str
    month: int
    gross: Fraction
    net_due: Fraction
    deduction: Fraction
    payment: int
    provisional_net: Fraction
    provisional_deduction: Fraction
    provisional_payment: int
    nh_deduction: Fraction
    own_deduction: Fraction
    provisional_gross: Fraction

    def __post_init__(self):
        _identity(self.beneficiary_id, "A monthly result")
        _months((self.month,), "Result month")
        for name in (
            "gross",
            "net_due",
            "deduction",
            "provisional_gross",
            "provisional_net",
            "provisional_deduction",
            "nh_deduction",
            "own_deduction",
        ):
            value = _exact(getattr(self, name), name)
            if value < 0:
                raise InvalidFamilyInput("Monthly amounts must be nonnegative")
            object.__setattr__(self, name, value)
        if (
            self.gross != self.net_due + self.deduction
            or self.provisional_gross
            != self.provisional_net + self.provisional_deduction
            or self.deduction != self.nh_deduction + self.own_deduction
        ):
            raise InvalidFamilyInput(
                "Readjusted gross, net and deductions do not reconcile"
            )
        for amount, payment in (
            (self.net_due, self.payment),
            (self.provisional_net, self.provisional_payment),
        ):
            if type(payment) is not int or payment != _whole_dollars_validated(
                amount
            ):
                raise InvalidFamilyInput(
                    "Monthly check must floor its exact net amount"
                )


def _checked_month(row):
    if type(row) not in (BeneficiaryMonth, RedistributedBeneficiaryMonth):
        raise InvalidFamilyInput("Expected a sealed RET monthly result")
    _check_seal(row)
    return row


@_sealed_result
@dataclass(frozen=True)
class WorkerLedger(_SealedResult):
    """Excess charged and the separate unpaid allocation residual.

    Final deductions attributable to this worker are ``charged`` plus
    ``undistributed_subdollar_residual``; ``charged + uncharged = excess``.
    Provisional withholding uses full months and has no allocation residual.
    """

    beneficiary_id: str
    annual_exempt: Fraction
    monthly_exempt: Fraction
    withholding_rate: Fraction
    countable_earnings: Fraction
    excess: int
    charged: Fraction
    uncharged: Fraction
    estimated_excess: int
    provisional_withheld: Fraction
    undistributed_subdollar_residual: Fraction

    def __post_init__(self):
        _identity(self.beneficiary_id, "A worker result")
        for name in (
            "annual_exempt",
            "monthly_exempt",
            "withholding_rate",
            "countable_earnings",
            "charged",
            "uncharged",
            "provisional_withheld",
            "undistributed_subdollar_residual",
        ):
            value = _exact(getattr(self, name), name)
            if name != "countable_earnings" and value < 0:
                raise InvalidFamilyInput(
                    "Worker result amounts must be nonnegative"
                )
            object.__setattr__(self, name, value)
        for name in ("excess", "estimated_excess"):
            if type(getattr(self, name)) is not int or getattr(self, name) < 0:
                raise InvalidFamilyInput(
                    "Worker excess must be a nonnegative integer"
                )
        if (
            self.excess
            != _calculated_excess_validated(
                self.countable_earnings,
                self.annual_exempt,
                self.withholding_rate,
            )
            or self.charged + self.uncharged != self.excess
            or self.monthly_exempt
            not in (
                self.annual_exempt / 12,
                Fraction(ceil(self.annual_exempt / 12)),
            )
            or self.undistributed_subdollar_residual >= 1
        ):
            raise InvalidFamilyInput(
                "Worker excess, charges and limits do not reconcile"
            )


@_sealed_result
@dataclass(frozen=True)
class RETLedger(_SealedResult):
    year: int
    months: tuple[BeneficiaryMonth | RedistributedBeneficiaryMonth, ...]
    workers: tuple[WorkerLedger, ...]
    crediting_months: Mapping[str, frozenset[int]]
    reconciliation: Mapping[str, int]

    def __post_init__(self):
        if type(self.year) is not int or self.year < 2000:
            raise InvalidFamilyInput(
                "RET results require a supported calendar year"
            )
        months = tuple(
            _checked_month(row)
            for row in _sequence(self.months, "Monthly results")
        )
        workers = tuple(
            _checked_result(row, WorkerLedger, "worker result")
            for row in _sequence(self.workers, "Worker results")
        )
        ids = tuple(row.beneficiary_id for row in workers)
        if (
            not ids
            or len(set(ids)) != len(ids)
            or {(row.beneficiary_id, row.month) for row in months}
            != {(key, month) for key in ids for month in range(1, 13)}
            or len(months) != 12 * len(ids)
        ):
            raise InvalidFamilyInput(
                "RET results need every beneficiary month exactly once"
            )
        if not isinstance(self.crediting_months, Mapping) or not isinstance(
            self.reconciliation, Mapping
        ):
            raise InvalidFamilyInput(
                "RET credits and reconciliation require mappings"
            )
        credits = {
            key: frozenset(
                row.month
                for row in months
                if row.beneficiary_id == key and row.deduction > 0
            )
            for key in ids
        }
        reconciliation = {
            key: sum(
                row.payment - row.provisional_payment
                for row in months
                if row.beneficiary_id == key
            )
            for key in ids
        }
        if (
            dict(self.crediting_months) != credits
            or any(
                type(month) is not int
                for values in self.crediting_months.values()
                for month in values
            )
            or dict(self.reconciliation) != reconciliation
            or any(
                type(amount) is not int
                for amount in self.reconciliation.values()
            )
            or sum(row.deduction for row in months)
            != sum(
                row.charged + row.undistributed_subdollar_residual
                for row in workers
            )
            or sum(row.provisional_deduction for row in months)
            != sum(row.provisional_withheld for row in workers)
        ):
            raise InvalidFamilyInput(
                "RET credits, reconciliation and deductions do not reconcile"
            )
        object.__setattr__(self, "months", months)
        object.__setattr__(self, "workers", workers)
        object.__setattr__(self, "crediting_months", MappingProxyType(credits))
        object.__setattr__(
            self, "reconciliation", MappingProxyType(reconciliation)
        )

    @_validated_entry
    def for_beneficiary(
        self, beneficiary_id: str
    ) -> tuple[BeneficiaryMonth | RedistributedBeneficiaryMonth, ...]:
        _check_seal(self)
        _identity(beneficiary_id, "Beneficiary lookup")
        return tuple(
            _detached_result(m)
            for m in self.months
            if m.beneficiary_id == beneficiary_id
        )


def _protected(
    b: RETBeneficiary,
    month: int,
    wages: WorkEarnings,
    monthly: Fraction,
    *,
    provisional: bool = False,
) -> bool:
    grace = (
        b.estimated_grace
        if provisional and b.estimated_grace is not None
        else b.grace
    )
    return (
        month not in b.entitled_months
        or (b.fra_month is not None and month >= b.fra_month)
        # Source conflict us:oasdi-ret-own-work-age-exemptions
        or b.benefit_types[month - 1] in DISABILITY_TYPES
        or (
            grace is not None
            and grace.applies
            and month in grace.met_eligible_months
            and wages.wages[month - 1] <= monthly
            and month not in wages.substantial_service_months
        )
    )


def _divorced_excluded(b: RETBeneficiary, month: int) -> bool:
    return b.benefit_types[month - 1] is BenefitType.DIVORCED_SPOUSE and (
        b.nh_entitled_before_divorce or month in b.divorced_months
    )


def _care_minimum_can_move(record, month, deductees):
    """Whether another person's deduction can raise a 402(q)(5)(D) minimum.

    G settles it where a context names the caregiver. Without one, a reduced
    surviving-spouse rate below an entitled child's original rate stays open,
    and the caller's refusal names the missing facts. A survivor child's OB
    and a mother's are both 3/4 of the PIA (402(d)(2), 402(g)(2)), and no
    readjustment pays past an OB, so no minimum reaches a rate at or above
    a child's.
    """
    context = record.family_months.get(month)
    if context is not None:
        return bool(g._current_caregivers(context.beneficiaries))
    entitled = [b for b in record.beneficiaries if month in b.entitled_months]
    children = [
        b.original_rates[month - 1]
        for b in entitled
        if b.benefit_types[month - 1] in (BenefitType.CHILD, BenefitType.CDB)
    ]
    return bool(children) and any(
        b.beneficiary_id not in deductees
        and b.benefit_types[month - 1] in (BenefitType.WIDOW, BenefitType.DWB)
        and b.gross_rates[month - 1]
        < min(b.original_rates[month - 1], max(children))
        for b in entitled
    )


def _check_settled_family_facts(record: RecordYear) -> None:
    """Compare declarations only where G can establish the underlying fact.

    Entitlement to the NH benefit is an identity between declarations.
    Money and own-benefit eligibility use G's canonical rules and its
    condition table. A rule's coverage refusal leaves that fact unsettled;
    an input error always propagates. A hold that can only reduce an NH
    rate leaves equality open and keeps its cap. Whole-family allocations
    stay after G.
    """
    people = {b.beneficiary_id: b for b in record.beneficiaries}
    # These identities hold even under protected monetary rates.
    if record.kind is not RecordKind.DECEASED:
        nh = people[record.nh_id]
        for month, context in record.family_months.items():
            if g._declared_worker_entitled(context.state) != (
                month in nh.entitled_months
            ):
                raise InvalidFamilyInput(
                    "G and RET NH entitlement facts differ"
                )
    for month, context in record.family_months.items():
        state = context.state
        payment_month = _construct_declared(g.YearMonth, record.year, month)

        def settled(
            fact,
            member=None,
            *,
            upper_bound=False,
            pia_cap=False,
            state=state,
            payment_month=payment_month,
            context=context,
        ):
            return g._fact_is_settled(
                fact,
                state,
                member,
                payment_month=payment_month,
                beneficiaries=context.beneficiaries,
                params=context.params,
                upper_bound=upper_bound,
                pia_cap=pia_cap,
            )

        if record.kind is not RecordKind.DECEASED:
            nh = people[record.nh_id]
            if month in nh.entitled_months:
                if settled("F1") and nh.original_rates[month - 1] != state.pia:
                    raise InvalidFamilyInput(
                        "G context does not match RET rates"
                    )
                declared = nh.gross_rates[month - 1]
                if state.kind is g.FamilyKind.DISABILITY:
                    if (settled("F2") and declared != state.pia) or (
                        settled("F2", upper_bound=True)
                        and declared > state.pia
                    ):
                        raise InvalidFamilyInput(
                            "G context does not match RET rates"
                        )
                else:
                    # RS 00615.005C.2 subtracts a money reduction from the
                    # new PIA, so with no delayed credits history leaves a
                    # RIB at or below that PIA, whatever the exact rate.
                    if (
                        declared > state.pia
                        and state.worker.delayed_credit_months == 0
                        and settled("F3", pia_cap=True)
                    ):
                        raise InvalidFamilyInput(
                            "G context does not match RET rates"
                        )
                    if settled("F3", upper_bound=True):
                        try:
                            gross = g._own_monthly_benefit_validated(
                                state.worker, context.params
                            )[1]
                        except FamilyConfigurationUnsupported:
                            pass
                        else:
                            if declared > gross or (
                                settled("F3") and declared != gross
                            ):
                                raise InvalidFamilyInput(
                                    "G context does not match RET rates"
                                )
        parents = None
        for auxiliary in context.beneficiaries:
            auxiliary = g._with_effective_cohort(auxiliary)
            person = people[auxiliary.beneficiary_id]
            original = None
            if settled("F4", auxiliary) or settled("F6", auxiliary):
                try:
                    if auxiliary.role is g.Role.PARENT and parents is None:
                        parents = g._entitled_parent_count(
                            state, context.beneficiaries, context.params
                        )
                    original = g._original_benefit_validated(
                        auxiliary.role,
                        state.kind,
                        state.pia,
                        auxiliary.original_benefit_basis,
                        parent_count=(
                            parents[0]
                            if auxiliary.role is g.Role.PARENT
                            else None
                        ),
                    )
                except FamilyConfigurationUnsupported:
                    pass
            fact = "F5" if auxiliary.role in g._SPOUSE_ROLES else "F6"
            if settled(fact, auxiliary) and not (
                auxiliary.role is g.Role.PARENT and original is None
            ):
                own_mba = None
                if auxiliary.own_benefit is not None and fact == "F6":
                    try:
                        own_mba = g._own_monthly_benefit_validated(
                            auxiliary.own_benefit, context.params
                        )[1]
                    except FamilyConfigurationUnsupported:
                        # No RIB falls below zero, so a test that a zero RIB
                        # fails holds on every filling of the missing amount.
                        own_mba = Fraction(0)
                entitled, _ = g._is_entitled(
                    auxiliary,
                    state.pia,
                    own_mba,
                    parent_threshold=(
                        g._parent_threshold(
                            state.pia, parents, auxiliary.beneficiary_id
                        )
                        if auxiliary.role is g.Role.PARENT
                        else None
                    ),
                )
                if not entitled:
                    raise InvalidFamilyInput(
                        "G and RET auxiliary entitlement facts differ"
                    )
            if (
                settled("F4", auxiliary)
                and original is not None
                and person.original_rates[month - 1] != original
            ):
                raise InvalidFamilyInput("G context does not match RET rates")


@g._check_insured_completion
def _check_family_baseline(
    state: g.RecordState,
    record: RecordYear,
    month: int,
    context: RETFamilyMonth,
) -> None:
    """Compare RET's monthly declarations with G's full allocation.

    A deemed benefit has no row in G's result: another record pays it.
    """
    baseline = g._family_benefits_validated(
        state,
        context.beneficiaries,
        payment_month=_construct_declared(g.YearMonth, record.year, month),
        params=context.params,
        standalone=context.standalone,
    )
    baseline_rows = {b.beneficiary_id: b for b in baseline.beneficiaries}
    if baseline.family_maximum_binding != (
        month in record.family_maximum_binding_months
    ):
        raise InvalidFamilyInput("G and RET binding maximum facts differ")
    for beneficiary in record.beneficiaries:
        key = beneficiary.beneficiary_id
        if (
            month not in beneficiary.entitled_months
            or month in _deemed_months(beneficiary)
        ):
            continue
        if key == record.nh_id:
            gross = baseline.worker_benefit
            original = baseline.pia
        else:
            if not baseline_rows[key].entitled:
                raise InvalidFamilyInput(
                    "G and RET auxiliary entitlement facts differ"
                )
            gross = baseline_rows[key].auxiliary_payable
            original = baseline_rows[key].original_benefit
        if (
            gross != beneficiary.gross_rates[month - 1]
            or original != beneficiary.original_rates[month - 1]
        ):
            raise InvalidFamilyInput("G context does not match RET rates")


@_validated_entry
def apply_ret_year(
    record: RecordYear,
    parameters: RETParameters | None = None,
    *,
    monthly_limit_policy: MonthlyLimitPolicy = MonthlyLimitPolicy.EXACT_TWELFTH,
    nese_proration_policy: NESEProrationPolicy = NESEProrationPolicy.FLOOR,
) -> RETLedger:
    """Apply NH excess first, then each person's own, without year carry.

    The result covers all twelve months, including zero-rate unentitled
    months. Uncharged excess is disclosed and expires; it is never an input
    to the next year's computation. Death preserves the full annual limit.
    """
    if type(record) is not RecordYear:
        raise InvalidFamilyInput("Supply explicit RecordYear")
    for beneficiary in record.beneficiaries:
        for decision in (beneficiary.grace, beneficiary.estimated_grace):
            if decision is not None:
                _checked_result(decision, GraceYearDecision, "grace decision")
    if not isinstance(monthly_limit_policy, MonthlyLimitPolicy):
        raise InvalidFamilyInput("Use an explicit monthly limit policy")
    if not isinstance(nese_proration_policy, NESEProrationPolicy):
        raise InvalidFamilyInput("Use an explicit NESE proration policy")
    if parameters is not None and not isinstance(parameters, RETParameters):
        raise InvalidFamilyInput("Use R1 RETParameters")
    _check_settled_family_facts(record)
    # Retain the G facts needed for money-changing readjustment. A caller's
    # reduced rates cannot identify age reductions or dual entitlement.
    held_family_refusals = []
    for month, context in sorted(record.family_months.items()):
        try:
            _check_family_baseline(context.state, record, month, context)
        except FamilyConfigurationUnsupported as error:
            held_family_refusals.append(error)
    # R1 availability is an input requirement, so a held G coverage
    # refusal cannot turn a missing supported year into a denominator row.
    year = None
    if record.year >= 2000:
        year = (
            parameters if parameters is not None else load_ret_parameters()
        ).for_year(record.year)
    if held_family_refusals:
        raise held_family_refusals[0]
    if record.year < 2000:
        raise _computed(
            RETConfigurationUnsupported,
            UnsupportedReason.YEAR_BEFORE_2000,
            "FRA-year rules in this form start in 2000",
        )
    refusals = (
        (record.fiscal_year, UnsupportedReason.FISCAL_YEAR),
        (record.short_taxable_year, UnsupportedReason.SHORT_TAXABLE_YEAR),
        (
            record.suspension_method is SuspensionMethod.PRORATED,
            UnsupportedReason.PRORATED_SUSPENSION,
        ),
        (
            record.suspension_method is SuspensionMethod.DEFERRED,
            UnsupportedReason.DEFERRED_SUSPENSION,
        ),
        (
            record.suspension_method is SuspensionMethod.PROTEST_PARTIAL,
            UnsupportedReason.PROTEST_PARTIAL_SUSPENSION,
        ),
        (record.foreign_work, UnsupportedReason.FOREIGN_WORK),
        (
            record.vocational_rehabilitation_refusal,
            UnsupportedReason.VOCATIONAL_REHABILITATION,
        ),
        # Source conflict us:oasdi-ret-other-deductee-scope
        (
            bool(record.other_deduction_months),
            UnsupportedReason.OTHER_DEDUCTION,
        ),
    )
    for condition, reason in refusals:
        if condition:
            raise _computed(
                RETConfigurationUnsupported,
                reason,
                "Outside R2's admitted scope",
            )
    # A mother's or father's benefit needs the worker's child in care, who is
    # entitled to a child's benefit (404.339(e), .340(e), .341(b)(2)). A child
    # paid on another record is disregarded in this record's rates (RS
    # 00615.770B.8), so a caller can leave that child out of a lawful record.
    child_months = {
        m
        for b in record.beneficiaries
        for m in b.entitled_months - _deemed_months(b)
        if b.benefit_types[m - 1] in (BenefitType.CHILD, BenefitType.CDB)
    }
    for b in record.beneficiaries:
        alone = [
            m
            for m in sorted(b.entitled_months - _deemed_months(b))
            if b.benefit_types[m - 1] is BenefitType.MOTHER_FATHER
            and m not in child_months
        ]
        if alone:
            raise _computed(
                RETConfigurationUnsupported,
                UnsupportedReason.PARENT_WITHOUT_LISTED_CHILD,
                "A mother's or father's benefit needs the worker's entitled "
                f"child, and month {alone[0]} lists none. List the child. If "
                "another record pays the child, a zero rate counts where no "
                "G context is supplied. A G context must declare that record, "
                "and the child's original rate must match G's",
                beneficiary_id=b.beneficiary_id,
            )
    for b in record.beneficiaries:
        # Source conflict us:oasdi-ret-deemed-entitlement-basis
        if b.deemed_entitled and any(
            b.benefit_types[m - 1] is BenefitType.CHILD
            for m in _deemed_months(b)
        ):
            raise _computed(
                RETConfigurationUnsupported,
                UnsupportedReason.DEEMED_ENTITLEMENT_BASIS,
                "A married non-disabled adult child keeps CIB only through "
                "402(d)(5) and 402(s)(2); CFR .420 omits that residual case",
                beneficiary_id=b.beneficiary_id,
            )
    people = {
        b.beneficiary_id: b
        for b in sorted(record.beneficiaries, key=lambda b: b.beneficiary_id)
    }
    facts = {}
    contextual_two_records = {
        b.beneficiary_id
        for context in record.family_months.values()
        for b in context.beneficiaries
        if b.own_benefit is not None
    }
    for key, b in people.items():
        higher = b.fra_month is not None and b.fra_month > 0
        exempt = (
            year.higher_exempt_amount if higher else year.lower_exempt_amount
        ).value
        rate = (
            year.higher_withholding_rate
            if higher
            else year.lower_withholding_rate
        ).value
        monthly = exempt / 12
        if (
            monthly_limit_policy
            is MonthlyLimitPolicy.NONSTATUTORY_CHART_CEILING
        ):
            monthly = Fraction(ceil(monthly))
        actual = _countable_earnings_validated(
            b.earnings,
            b.fra_month,
            nese_proration_policy=nese_proration_policy,
        )
        estimated = b.estimated_earnings or b.earnings
        excess = _calculated_excess_validated(actual, exempt, rate)
        estimate = _calculated_excess_validated(
            _countable_earnings_validated(
                estimated,
                b.fra_month,
                nese_proration_policy=nese_proration_policy,
            ),
            exempt,
            rate,
        )
        if (b.two_record_entitlement or key in contextual_two_records) and (
            excess or estimate
        ):
            raise _computed(
                RETConfigurationUnsupported,
                UnsupportedReason.TWO_RECORD_EARNINGS,
                "R2 doesn't charge two records together (RS 02501.145-.150)",
                beneficiary_id=key,
            )
        facts[key] = (
            exempt,
            monthly,
            rate,
            actual,
            excess,
            estimate,
            estimated,
        )

    def charge(provisional: bool):
        net = {
            (k, m): b.gross_rates[m - 1]
            for k, b in people.items()
            for m in range(1, 13)
        }
        nh_deductions = {km: Fraction(0) for km in net}
        own_deductions = dict(nh_deductions)
        charged = {k: Fraction(0) for k in people}
        residuals = dict(charged)
        # Statutory priority is independent of caller order or identity sort.
        order = ([record.nh_id] if record.nh_id in people else []) + [
            k for k in people if k != record.nh_id
        ]
        for key in order:
            b = people[key]
            _, monthly, _, _, excess, estimate, estimated = facts[key]
            remaining = Fraction(estimate if provisional else excess)
            earnings = estimated if provisional else b.earnings
            for m in range(1, 13):
                if not remaining or _protected(
                    b, m, earnings, monthly, provisional=provisional
                ):
                    continue
                is_nh = key == record.nh_id
                targets = (
                    [k for k in people if not _divorced_excluded(people[k], m)]
                    if is_nh
                    else [key]
                )
                # Original entitlement shares include an entitled person
                # whose payable rate is zero after G's reductions.
                caps = {
                    k: net[k, m]
                    for k in targets
                    if m in people[k].entitled_months
                    and people[k].original_rates[m - 1] > 0
                }
                total = sum(caps.values(), Fraction(0))
                if not total:
                    continue
                taken = min(remaining, total)
                if provisional or taken == total:
                    payments = {k: Fraction(0) for k in caps}
                else:
                    payments = _partial_payments_validated(
                        total - taken,
                        caps,
                        {k: people[k].original_rates[m - 1] for k in caps},
                    )
                    residuals[key] += payments.undistributed_subdollar_residual
                for k, cap in caps.items():
                    deducted = cap - payments[k]
                    net[k, m] = payments[k]
                    (nh_deductions if is_nh else own_deductions)[
                        k, m
                    ] += deducted
                    if provisional:
                        charged[key] += deducted
                if not provisional:
                    charged[key] += taken
                remaining -= taken
        gross = {
            (k, m): b.gross_rates[m - 1]
            for k, b in people.items()
            for m in range(1, 13)
        }
        # RS 02501.155A.2: charge every worker against their own adjusted
        # rate first. Redistribute only after all that month's workers have
        # been charged, so changing beneficiary order cannot change excess.
        # 402(q)(5)(D) reads this month's deductions with or without a
        # binding actual maximum, because a surviving divorced caregiver
        # sits outside it and the mother or father it compares with inside.
        # A deemed benefit is outside this family's maximum (203(a), (b)(1)):
        # its deductions free no room here, and its recipient takes none.
        for m in range(1, 13):
            family = {
                k: b for k, b in people.items() if m not in _deemed_months(b)
            }
            deductees = {
                k: net[k, m]
                for k in family
                if k != record.nh_id and own_deductions[k, m] > 0
            }
            if not deductees:
                continue
            if not any(
                m in b.entitled_months and b.original_rates[m - 1] > 0
                for k, b in family.items()
                if k not in deductees
            ):
                continue
            if (
                m not in record.family_maximum_binding_months
                and not _care_minimum_can_move(record, m, deductees)
            ):
                continue
            if m not in record.family_months:
                raise _computed(
                    RETConfigurationUnsupported,
                    UnsupportedReason.FAMILY_CONTEXT_REQUIRED,
                    "Deduction readjustment needs G age, dual-entitlement, "
                    "maximum and household facts for this month",
                )
            context = record.family_months[m]
            events = {
                k: _construct_declared(
                    g.BenefitDeduction,
                    g.DeductionReason.OWN_EARNINGS_TEST,
                    payable,
                    not provisional,
                )
                for k, payable in deductees.items()
            }
            worker_deductions = {
                b.beneficiary_id: nh_deductions[b.beneficiary_id, m]
                for b in context.beneficiaries
                if nh_deductions[b.beneficiary_id, m]
            }
            adjusted = g._family_benefits_after_deductions_validated(
                context.state,
                context.beneficiaries,
                payment_month=_construct_declared(g.YearMonth, record.year, m),
                params=context.params,
                deductions=events,
                households=context.households,
                standalone=context.standalone,
                worker_deductions=worker_deductions,
            )
            for row in adjusted.beneficiaries:
                k = row.beneficiary_id
                net[k, m] = row.auxiliary_payable
                gross[k, m] = (
                    net[k, m] + nh_deductions[k, m] + own_deductions[k, m]
                )
        return net, nh_deductions, own_deductions, charged, residuals, gross

    final, nh, own, charged, residuals, gross = charge(False)
    (
        provisional,
        provisional_nh,
        provisional_own,
        suspended,
        _,
        provisional_gross,
    ) = charge(True)

    def monthly_row(k, m):
        values = (
            k,
            m,
            gross[k, m],
            final[k, m],
            nh[k, m] + own[k, m],
            _whole_dollars_validated(final[k, m]),
            provisional[k, m],
            provisional_nh[k, m] + provisional_own[k, m],
            _whole_dollars_validated(provisional[k, m]),
            nh[k, m],
            own[k, m],
        )
        if (
            gross[k, m] != provisional_gross[k, m]
            or (gross[k, m] * 10).denominator != 1
        ):
            return _computed(
                RedistributedBeneficiaryMonth,
                *values,
                provisional_gross[k, m],
            )
        return _computed(BeneficiaryMonth, *values)

    rows = tuple(monthly_row(k, m) for k in people for m in range(1, 13))
    workers = tuple(
        _computed(
            WorkerLedger,
            k,
            *facts[k][:5],
            charged[k],
            Fraction(facts[k][4]) - charged[k],
            facts[k][5],
            suspended[k],
            residuals[k],
        )
        for k in people
    )
    credits = {
        k: frozenset(
            row.month
            for row in rows
            if row.beneficiary_id == k and row.deduction > 0
        )
        for k in people
    }
    reconciliation = {
        k: sum(
            row.payment - row.provisional_payment
            for row in rows
            if row.beneficiary_id == k
        )
        for k in people
    }
    return _computed(
        RETLedger,
        record.year,
        rows,
        workers,
        MappingProxyType(credits),
        MappingProxyType(reconciliation),
    )


@_sealed_result
@dataclass(frozen=True)
class RETOutcome(_SealedOutcome):
    key: str
    weight: Fraction
    ledger: RETLedger | None
    unsupported: FamilyConfigurationUnsupported | None

    def __post_init__(self):
        _check_evaluation_inputs(self.key, self.weight, lambda: None)
        if self.ledger is not None:
            _checked_result(self.ledger, RETLedger, "ledger")
        if self.unsupported is not None:
            _check_refusal(self.unsupported)
        weight = _exact(self.weight, "Outcome weight")
        if weight < 0 or (self.ledger is None) == (self.unsupported is None):
            raise InvalidFamilyInput(
                "One ledger/refusal and nonnegative weight required"
            )
        object.__setattr__(self, "weight", weight)

    @property
    def supported(self) -> bool:
        _check_seal(self)
        return self.ledger is not None


@_validated_entry
def evaluate_ret(
    key: str, weight: object, compute: Callable[[], RETLedger]
) -> RETOutcome:
    """Retain shared coverage refusals; accept only computed R2 ledgers."""
    weight = _exact(weight, "Outcome weight")
    _check_evaluation_inputs(key, weight, compute)
    try:
        ledger = compute()
    except FamilyConfigurationUnsupported as error:
        return _computed(RETOutcome, key, weight, None, error)
    _checked_result(ledger, RETLedger, "ledger")
    return _computed(RETOutcome, key, weight, ledger, None)


RETDenominator = FamilyDenominator


@_validated_entry
def count_ret_outcomes(outcomes: Sequence[_SealedOutcome]) -> RETDenominator:
    """Use Track B's single denominator for every registered layer."""
    return _count_family_outcomes_validated(outcomes)


@_validated_entry
def weighted_ret_total(outcomes: Sequence[RETOutcome]) -> Fraction:
    rows = tuple(
        _checked_result(outcome, RETOutcome, "RET outcome")
        for outcome in outcomes
    )
    denominator = _count_ret_outcomes_validated(rows)
    if denominator.unsupported_rows:
        raise FamilyTargetBlocked(
            f"{denominator.unsupported_rows} of {denominator.rows} RET rows refused; total needs every row"
        )
    return sum(
        (o.weight * sum(m.payment for m in o.ledger.months) for o in rows),
        Fraction(0),
    )


# Internal calls consume the snapshot owned by the public boundary.
_apply_ret_year_validated = apply_ret_year.__wrapped__
_calculated_excess_validated = calculated_excess.__wrapped__
_count_ret_outcomes_validated = count_ret_outcomes.__wrapped__
_countable_earnings_validated = countable_earnings.__wrapped__
_evaluate_ret_validated = evaluate_ret.__wrapped__
_partial_payments_validated = partial_payments.__wrapped__
_weighted_ret_total_validated = weighted_ret_total.__wrapped__
