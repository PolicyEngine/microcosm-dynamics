"""The retirement earnings test year after year, for one family.

``ret_ledger`` settles one record in one year. This module runs it through
consecutive years and remembers what a later year needs: whether a person
has used up the grace year (42 U.S.C. 403(f)(1)(E)), and which months lost
benefits to the test. Those months leave the reduction for age at full
retirement age (FRA), for widow(er)s also at 62 (402(q)(7)(A); 20 CFR
404.412(b)), and raise the benefit again. They count for the kind of benefit
that lost them only, so a wife's months stay out of her later widow's
benefit.

The caller says each year which benefits are reduced for age and gives a
``price`` function, which turns the months of reduction in force into the
year's record. Months lost before a raise in the same year count for it, so
a year with a raise can need another price. Benefits and withheld amounts
are exact dollars a month, in that year's dollars.

A year that the merged rules or missing facts can't settle is refused: it
has a ``reason`` and no ledger, stays in every count, and leaves its months
and everybody's grace year unknown. A contradiction in the caller's own
facts stops the run with an ``EarningsTestYearsError``.

Two such contradictions are a benefit for somebody who has died, and one for
a worker, a spouse or an ordinary widow(er) before the first month of the
claim. Only a married spouse with a child in care can have a whole benefit
first and choose the reduced one later (402(q)(5), (6)(A)). A divorced spouse
has to be 62 throughout the month and can't use a child in care (402(b)(1)(B);
20 CFR 404.331(d)).

Four of these checks look stricter than they need to be, for a reason:

* A death explains an ending only if the benefit runs to the month before
  it. An earlier end can bring a grace year of its own, and without a word
  the test would take months that the law protects.
* The first month of every claim is checked at once with ``arf``'s own rule,
  not only when lost months come back. A claim from too early a month cuts
  each year's benefit too much, also for somebody who never works. A spouse
  who is entitled by age alone starts with the first month throughout which
  she is 62 (402(b)(1), (c)(1)). ``arf`` doesn't know this, so it's checked
  here, in each year that lists the claim: a child who was expected to be in
  care can be gone when the first month comes.
* The ledger can't tell a record that says nothing about its family maximum
  from one that says there is none. So each year needs the word
  ``family_maximum_stated``, until the ledger itself asks.
* If the grace year's history is unknown, the year is answered only if every
  possible history gives each month the same amounts. The history stays
  unknown for the next year all the same.

``disability_reading`` changes nothing yet: a record holds one benefit type a
month. The monthly limit is a twelfth of the yearly amount
(``monthly_limit_policy``), and self-employment in the year of full
retirement age is rounded down to whole dollars (``nese_proration_policy``).
Both are the ledger's own readings.

This is the law's arithmetic for invented families. It claims nothing about
real amounts, and nobody works or claims differently because of the test.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from fractions import Fraction
from functools import partial
from itertools import combinations
from math import ceil
from types import MappingProxyType

from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.track_b.arf import (
    ARFBenefitKind,
    ARFClaim,
    ARFOutcome,
    ARFUnsupportedReason,
    _check_claim,
    age_attainment_month,
    apply_arf,
    evaluate_arf,
    full_retirement_age_month,
)
from populace_dynamics.track_b.gross_benefits import (
    FamilyConfigurationUnsupported,
    InvalidFamilyInput,
    YearMonth,
    spouse_age_reduced,
    survivor_age_reduced,
    widow_reduction_period_months,
    worker_age_adjusted,
)
from populace_dynamics.track_b.ret_grace import (
    DISABILITY_TYPES,
    BenefitType,
    DisabilityGraceReading,
    GraceMonth,
    GraceYearDecision,
    GraceYearState,
    TerminationEvent,
    TerminationReason,
    grace_year,
)
from populace_dynamics.track_b.ret_ledger import (
    MonthlyLimitPolicy,
    NESEProrationPolicy,
    RecordKind,
    RecordYear,
    RETBeneficiary,
    RETLedger,
    RETOutcome,
    _deemed_months,
    apply_ret_year,
    evaluate_ret,
)
from populace_dynamics.track_b.ret_params import RETParameters

BenefitKey = tuple[str, ARFBenefitKind]
MonthsInForce = dict[BenefitKey, tuple[int, ...]]

#: The benefits reduced for age, by the record's benefit type.
_KINDS = {
    BenefitType.RIB: ARFBenefitKind.RIB,
    BenefitType.SPOUSE: ARFBenefitKind.SPOUSE,
    BenefitType.DIVORCED_SPOUSE: ARFBenefitKind.SPOUSE,
    BenefitType.WIDOW: ARFBenefitKind.WIDOW,
}
#: Benefits without a cut for age, whose end can bring a grace year.
_CHILD_OR_PARENT = frozenset(
    {BenefitType.CHILD, BenefitType.CDB, BenefitType.MOTHER_FATHER}
)
_AGE_62 = 62 * 12
_LOST_MONTHS_UNKNOWN = "lost_months_unknown"
_GRACE_UNKNOWN = "grace_history_unknown"
_ENDING_NOT_STATED = "ending_not_stated"
_MAXIMUM_NOT_STATED = "family_maximum_not_stated"


class EarningsTestYearsError(ValueError):
    """The caller's facts contradict each other; ``reason`` says how."""

    def __init__(self, reason: str, detail: str):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason


# ---------------------------------------------------------------------------
# What a run remembers, takes in and gives back
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class LostMonths:
    """Months of one benefit that lost money to the test, in full or in part.

    ``unknown`` months may have lost some: no one worked them out.
    """

    full: frozenset[YearMonth] = frozenset()
    partial: frozenset[YearMonth] = frozenset()
    unknown: frozenset[YearMonth] = frozenset()

    def __post_init__(self):
        for name in ("full", "partial", "unknown"):
            months = frozenset(getattr(self, name))
            if any(type(month) is not YearMonth for month in months):
                raise InvalidFamilyInput("Lost months must be YearMonth")
            object.__setattr__(self, name, months)

    def plus(self, other: LostMonths) -> LostMonths:
        """Both sets of months together."""
        return LostMonths(
            self.full | other.full,
            self.partial | other.partial,
            self.unknown | other.unknown,
        )


@dataclass(frozen=True)
class Joining:
    """One person's history when the run starts to follow them.

    ``grace`` is ``None`` if nobody knows whether the grace year is used up.
    ``lost`` has earlier lost months by kind of benefit. For a kind left out,
    the months from its first reduction to the December before are unknown;
    a benefit that starts later has none.

    ``death`` is the month of death, if the run or the caller knows it. The
    run learns it from a record, a claim or an ending. ``dead_by`` is the
    latest possible month of death while nobody knows the date. A survivors'
    record sets it to its own January: a worker who dies in that month has no
    benefit in the year either. A date takes its place later if it isn't
    after ``dead_by``. Nobody has a benefit from either month on.

    ``last_benefit`` is the last month with a benefit on a record of this
    run. ``paid_whole`` has the kinds of benefit that such a record paid
    before a claim or without one; for a newcomer the caller can name a kind
    that was paid so before the run. ``divorced`` has the months with a
    divorced spouse's benefit on a record of this run.
    """

    birth_date: date
    grace: GraceYearState | None
    lost: Mapping[ARFBenefitKind, LostMonths] = field(default_factory=dict)
    death: YearMonth | None = None
    last_benefit: YearMonth | None = None
    paid_whole: frozenset[ARFBenefitKind] = frozenset()
    dead_by: YearMonth | None = None
    divorced: frozenset[YearMonth] = frozenset()

    def __post_init__(self):
        if type(self.birth_date) is not date:
            raise InvalidFamilyInput("birth_date must be a datetime.date")
        if self.grace is not None and type(self.grace) is not GraceYearState:
            raise InvalidFamilyInput("grace must be a GraceYearState or None")
        lost = dict(self.lost)
        if any(
            type(kind) is not ARFBenefitKind or type(months) is not LostMonths
            for kind, months in lost.items()
        ):
            raise InvalidFamilyInput(
                "lost must map ARFBenefitKind to LostMonths"
            )
        object.__setattr__(self, "lost", MappingProxyType(lost))
        whole = frozenset(self.paid_whole)
        if any(type(kind) is not ARFBenefitKind for kind in whole):
            raise InvalidFamilyInput("paid_whole must have ARFBenefitKind")
        object.__setattr__(self, "paid_whole", whole)
        divorced = frozenset(self.divorced)
        if any(type(month) is not YearMonth for month in divorced):
            raise InvalidFamilyInput("divorced must have YearMonth")
        object.__setattr__(self, "divorced", divorced)
        born = _month_of(self.birth_date)
        for name in ("death", "dead_by", "last_benefit"):
            month = getattr(self, name)
            if month is not None and (
                type(month) is not YearMonth or _index(month) < _index(born)
            ):
                raise InvalidFamilyInput(
                    f"{name} must be a YearMonth from the birth on, or None"
                )
        if self.death is not None and self.dead_by is not None:
            raise InvalidFamilyInput(
                "Give the month of death or the latest possible one, not both"
            )
        if (
            self.latest_death is not None
            and self.last_benefit is not None
            and _index(self.last_benefit) >= _index(self.latest_death)
        ):
            raise InvalidFamilyInput(
                "Nobody has a benefit from the month of death on"
            )

    @property
    def latest_death(self) -> YearMonth | None:
        """The month of death, or the latest possible one, or ``None``."""
        return self.dead_by if self.death is None else self.death


def _people(people: Mapping[str, Joining]) -> Mapping[str, Joining]:
    people = dict(people)
    if any(
        type(person_id) is not str or type(joining) is not Joining
        for person_id, joining in people.items()
    ):
        raise InvalidFamilyInput("Each person_id needs a Joining")
    return MappingProxyType(people)


def _claims(
    claims: Mapping[BenefitKey, ARFClaim | None],
) -> Mapping[BenefitKey, ARFClaim | None]:
    claims = dict(claims)
    for key, claim in claims.items():
        if (
            type(key) is not tuple
            or len(key) != 2
            or type(key[0]) is not str
            or type(key[1]) is not ARFBenefitKind
        ):
            raise InvalidFamilyInput(
                "claims need (person_id, ARFBenefitKind) keys"
            )
        if claim is not None and type(claim) is not ARFClaim:
            raise InvalidFamilyInput("A claim must be an ARFClaim or None")
    return MappingProxyType(claims)


@dataclass(frozen=True)
class FamilyState:
    """What the run knows at the end of ``year``.

    ``people`` holds everybody's history brought up to date, the dead
    included, and ``claims`` the latest claim for each benefit, except one
    listed ahead that the year itself left out. ``dead`` has the workers of survivors' records who never joined the run, each with the
    latest possible month of death. It goes into the history if one of them
    joins.
    ``FamilyState(year, {}, {})``, for the year before the first, opens a run.
    """

    year: int
    people: Mapping[str, Joining]
    claims: Mapping[BenefitKey, ARFClaim | None]
    dead: Mapping[str, YearMonth] = field(default_factory=dict)

    def __post_init__(self):
        if type(self.year) is not int:
            raise InvalidFamilyInput("year must be an int")
        object.__setattr__(self, "people", _people(self.people))
        object.__setattr__(self, "claims", _claims(self.claims))
        dead = dict(self.dead)
        if any(
            type(person_id) is not str
            or person_id in self.people
            or type(month) is not YearMonth
            for person_id, month in dead.items()
        ):
            raise InvalidFamilyInput(
                "dead must map people without a history to YearMonth"
            )
        object.__setattr__(self, "dead", MappingProxyType(dead))


@dataclass(frozen=True)
class FamilyYear:
    """One year's facts from the caller.

    ``claims`` has an entry for each old-age, spouse's (also divorced) and
    widow(er)'s benefit of the year: its ``ARFClaim`` without lost months,
    or ``None`` if it isn't reduced for age or if the FRA for its kind came
    before the person's first year here. Nothing checks the rate of a
    ``None``, except that a divorced spouse can't have one before FRA. A
    married spouse with a child in care can have a whole benefit before the
    claim, and choose the reduced one from the month in which she turns 62.
    Others start with the claim, from the first whole month at 62. So
    ``child_in_care_months`` has to name the first such month itself, unless
    ``paid_whole`` shows an earlier whole benefit as a spouse: a child in care
    before the benefit began proves nothing. The claim names this month in
    later years too. A claim listed ahead can still move until the year of its
    first month. A claim's ``death_date`` has to agree with the record and
    with what earlier years know.

    ``price`` gets a dict that maps the key of each ``ARFClaim`` to twelve
    numbers, the months of reduction in force. It returns the year's record
    with the rates that follow, ``fra_month``, a Boolean
    ``two_record_entitlement`` and no ``grace``. A month's rates may depend
    on that month's numbers only. A month that the guard of the savings
    clause refuses goes into that month's ``RecordState.deferred_refusal``.
    Only the family maximum lowers a child's or a mother's or father's rate,
    so a lower one refuses the year unless ``family_maximum_binding_months``
    names the month, or another record accounts for it: in every month for
    somebody on two records, and in each deemed month.

    ``family_maximum_stated`` says that the record's
    ``family_maximum_binding_months`` is a statement, so that an empty set
    means "it binds in no month". Without it the year is refused.

    ``joining`` has the history of each person new to the run, and
    ``endings`` the ends of entitlement in this year, by person. The end of
    a child's or a mother's or father's benefit, or of a spouse's before 62,
    can bring a grace year. If such a benefit stops within the year and the
    person has no entry, the year is refused, except if the person dies in
    the next month. An empty list says that no ending counts, as in a pause.
    Nothing in its own year shows an ending in December: the caller has to
    declare it. An ending with the reason ``DEATH`` says that this person
    died in the month after it, which can be the next January. A year with disability benefits only has no grace year for
    an ending, so it needs no entry.
    """

    year: int
    price: Callable[[MonthsInForce], RecordYear]
    claims: Mapping[BenefitKey, ARFClaim | None]
    joining: Mapping[str, Joining] = field(default_factory=dict)
    endings: Mapping[str, Sequence[TerminationEvent]] = field(
        default_factory=dict
    )
    family_maximum_stated: bool = False

    def __post_init__(self):
        if type(self.year) is not int:
            raise InvalidFamilyInput("year must be an int")
        if not callable(self.price):
            raise InvalidFamilyInput("price must be callable")
        if type(self.family_maximum_stated) is not bool:
            raise InvalidFamilyInput("family_maximum_stated must be boolean")
        object.__setattr__(self, "claims", _claims(self.claims))
        object.__setattr__(self, "joining", _people(self.joining))
        endings = {who: tuple(ends) for who, ends in self.endings.items()}
        if any(
            type(end) is not TerminationEvent
            for ends in endings.values()
            for end in ends
        ):
            raise InvalidFamilyInput("endings must have TerminationEvent")
        object.__setattr__(self, "endings", MappingProxyType(endings))


@dataclass(frozen=True)
class Raise:
    """One benefit's raise from ``month`` on, for the months it had lost.

    ``outcome`` has the months left, and the benefit that they give on the
    claim's ``unreduced_benefit``. What is paid is in the ledger.
    """

    person_id: str
    kind: ARFBenefitKind
    month: YearMonth
    outcome: ARFOutcome


@dataclass(frozen=True)
class YearResult:
    """One family's year: a ledger, or the reason why there is none.

    ``raises`` lists this year's raises that lower the months in force. A
    refused year has none. ``state`` opens the next year, and
    ``grace_unknown`` names everybody whose grace year is unknown in it,
    after an answered year too.
    """

    key: str
    weight: Fraction
    year: int
    ledger: RETLedger | None
    reason: str | None
    raises: tuple[Raise, ...]
    state: FamilyState

    def __post_init__(self):
        if (self.ledger is None) == (self.reason is None):
            raise InvalidFamilyInput("A year has a ledger or a reason")
        object.__setattr__(self, "raises", tuple(self.raises))

    @property
    def grace_unknown(self) -> tuple[str, ...]:
        """Everybody of whom nobody knows if the grace year is used up."""
        people = self.state.people.items()
        return tuple(sorted(who for who, p in people if p.grace is None))


# ---------------------------------------------------------------------------
# Months and the reduction for age
# ---------------------------------------------------------------------------
def _index(month: YearMonth) -> int:
    return 12 * month.year + month.month - 1


def _month(index: int) -> YearMonth:
    return YearMonth(index // 12, index % 12 + 1)


def _month_of(day: date) -> YearMonth:
    return YearMonth(day.year, day.month)


def _first_whole_month_at_62(birth_date: date) -> int:
    """Only a birth on the 2nd makes somebody 62 on the first of a month."""
    at_62 = _index(age_attainment_month(birth_date, _AGE_62))
    return at_62 + (birth_date.day != 2)


def _starts_with_first_benefit(claim: ARFClaim) -> bool:
    """Whether the reduction starts with the first month of the benefit.

    It does for a worker and an ordinary widow(er) (402(q)(6)(A)(i), (iii)). A
    spouse chooses the month, and a disabled widow(er)'s starts at 60.
    """
    return claim.kind is not ARFBenefitKind.SPOUSE and not _disabled_widow(
        claim
    )


def _disabled_widow(claim: ARFClaim) -> bool:
    """The condition means something on a widow(er)'s claim only."""
    return (
        claim.kind is ARFBenefitKind.WIDOW
        and ARFUnsupportedReason.DISABLED_WIDOW in claim.conditions
    )


def _child_in_care_in(claim: ARFClaim, month: int) -> bool:
    """Whether the claim names a child in care in this very month.

    Without one in the first month of the benefit, a spouse counts as having
    chosen the reduced benefit in that month (402(q)(5)(C)). A child in care
    earlier, when there was no benefit yet, doesn't help.
    """
    return _month(month) in claim.child_in_care_months


@dataclass(frozen=True)
class _Reduction:
    """One benefit's original months of reduction and its raises' months."""

    key: BenefitKey
    claim: ARFClaim
    first: int
    months: int
    raises: tuple[int, ...]


def _reduction(
    key: BenefitKey, claim: ARFClaim, ssa_parameters: SSAParameters
) -> _Reduction:
    first = _index(claim.first_reduction_month)
    full = _index(
        full_retirement_age_month(claim.birth_date, claim.kind, ssa_parameters)
    )
    if first > full:
        raise InvalidFamilyInput(
            "A reduction for age cannot start after full retirement age"
        )
    try:
        _check_claim(claim, ssa_parameters)
    except InvalidFamilyInput as error:
        raise EarningsTestYearsError(
            "claim_not_possible", f"{key[0]}'s {key[1].value}: {error}"
        ) from error
    raises = [full]
    if claim.kind is ARFBenefitKind.WIDOW:
        at_62 = _index(age_attainment_month(claim.birth_date, _AGE_62))
        raises.insert(0, at_62)
    return _Reduction(
        key, claim, first, full - first, tuple(r for r in raises if r > first)
    )


@dataclass(frozen=True)
class _InForce:
    """Months of reduction by benefit, this year's raises, and a refusal."""

    months: MonthsInForce
    raises: tuple[Raise, ...]
    reason: str | None


def _in_force(
    reductions: Iterable[_Reduction],
    lost: Mapping[BenefitKey, LostMonths],
    entitled: Mapping[BenefitKey, Collection[int]],
    january: int,
    label: str,
    weight: Fraction,
    ssa_parameters: SSAParameters,
) -> _InForce:
    """Credit the lost months so far at each raise due by December.

    ``entitled`` has the months with each benefit. A raise counts only if
    one of them is the raise's own month or a later one, so an empty mapping
    leaves out this year's raises. An earlier year's raise is in force in
    any case; without such a month it can't refuse the year.
    """
    table, raises, unknown, refusal = {}, [], False, None
    for reduction in reductions:
        claim, first = reduction.claim, reduction.first
        so_far = lost.get(reduction.key, LostMonths())
        filled = replace(
            claim,
            full_work_deduction_months=so_far.full,
            partial_work_deduction_months=so_far.partial,
        )
        credits = [
            _index(month)
            for months in (
                so_far.full,
                so_far.partial,
                claim.child_in_care_months,
                claim.nonentitlement_months,
                claim.simultaneous_dib_months,
                claim.mother_father_rate_months,
            )
            for month in months
        ]
        months = [reduction.months] * 12
        for due in reduction.raises:
            counts = any(
                january + month - 1 >= due
                for month in entitled.get(reduction.key, ())
            )
            if due >= january + 12 or (due >= january and not counts):
                continue
            if counts and any(
                first <= _index(month) < due for month in so_far.unknown
            ):
                unknown = True
            if not any(first <= month < due for month in credits):
                continue
            person_id, kind = reduction.key
            outcome = evaluate_arf(
                f"{label} {person_id} {kind.value}",
                weight,
                partial(
                    apply_arf,
                    filled,
                    payment_month=_month(due),
                    params=ssa_parameters,
                ),
            )
            if outcome.unsupported is not None:
                if counts and refusal is None:
                    refusal = outcome.unsupported.reason.value
                continue
            left = outcome.benefits.adjusted_reduction_months
            start = max(due - january, 0)
            if due >= january and left < months[start]:
                raises.append(Raise(person_id, kind, _month(due), outcome))
            months[start:] = [left] * (12 - start)
        table[reduction.key] = tuple(months)
    return _InForce(
        table, tuple(raises), _LOST_MONTHS_UNKNOWN if unknown else refusal
    )


# ---------------------------------------------------------------------------
# The caller's facts
# ---------------------------------------------------------------------------
def _open_year(
    state: FamilyState, family_year: FamilyYear
) -> tuple[dict[str, Joining], dict[str, YearMonth]]:
    """Everybody at the year's start, after checking the year's own facts.

    The second mapping has the dead without a history, as in the state.
    """
    year, january = family_year.year, 12 * family_year.year
    if year != state.year + 1:
        raise EarningsTestYearsError(
            "year_skipped", f"{year} cannot follow {state.year}"
        )
    people, dead = dict(state.people), dict(state.dead)
    for person_id, joining in family_year.joining.items():
        if person_id in people:
            raise EarningsTestYearsError(
                "joined_twice", f"{person_id} is in the run already"
            )
        if any(
            _index(month) >= january
            for lost in joining.lost.values()
            for month in lost.full | lost.partial | lost.unknown
        ):
            raise EarningsTestYearsError(
                "already_filled",
                f"{person_id} joins in {year} with lost months from then on",
            )
        if person_id in dead:
            joining = _with_dead_by(person_id, joining, dead.pop(person_id))
        people[person_id] = joining
    for person_id in (
        *(person_id for person_id, _ in family_year.claims),
        *family_year.endings,
    ):
        if person_id not in people:
            raise EarningsTestYearsError(
                "person_unknown", f"{person_id} never joined the run"
            )
    for person_id, endings in family_year.endings.items():
        for ending in endings:
            if ending.reason is TerminationReason.DEATH:
                people[person_id] = _with_death(
                    person_id,
                    people[person_id],
                    _month(january + ending.last_entitled_month),
                )
    for (person_id, kind), claim in family_year.claims.items():
        person, new = people[person_id], person_id in family_year.joining
        latest = state.claims.get((person_id, kind))
        if (
            latest is not None
            and _index(latest.first_reduction_month) >= january
        ):
            latest = None  # Listed ahead, and still open to change.
        if claim is None:
            if latest is not None:
                raise EarningsTestYearsError(
                    "claim_differs", f"{person_id}'s {kind.value} went away"
                )
            continue
        first = claim.first_reduction_month
        if claim.kind is not kind or claim.birth_date != person.birth_date:
            raise EarningsTestYearsError(
                "claim_differs", f"{person_id}'s {kind.value} is another's"
            )
        if (
            claim.full_work_deduction_months
            or claim.partial_work_deduction_months
        ):
            raise EarningsTestYearsError(
                "already_filled", f"{person_id}'s claim has lost months"
            )
        if latest is not None and first != latest.first_reduction_month:
            raise EarningsTestYearsError(
                "claim_differs", f"{person_id}'s {kind.value} moved to {first}"
            )
        if latest is None and _index(first) < january and not new:
            raise EarningsTestYearsError(
                "claim_differs",
                f"{person_id}'s {kind.value} from {first} is new",
            )
        if kind in person.paid_whole and _starts_with_first_benefit(claim):
            raise EarningsTestYearsError(
                "claim_differs",
                f"{person_id}'s {kind.value} from {first} was not reduced "
                "for age in an earlier year",
            )
        by_age = _first_whole_month_at_62(claim.birth_date)
        if (
            kind is ARFBenefitKind.SPOUSE
            and _index(first) < by_age
            and kind not in person.paid_whole
            and not _child_in_care_in(claim, _index(first))
        ):
            raise EarningsTestYearsError(
                "claim_not_possible",
                f"{person_id}'s {kind.value} from {first}: without a child in "
                f"care in that month the first one is {_month(by_age)}",
            )
        _check_no_care_when_divorced(person_id, claim, person.divorced)
        if claim.death_date is not None:
            person = _with_death(
                person_id, person, _month_of(claim.death_date)
            )
            people[person_id] = person
        if kind not in person.lost:
            # Say so even if there are none: a kind left out is unknown.
            earlier = frozenset(map(_month, range(_index(first), january)))
            lost = {**person.lost, kind: LostMonths(unknown=earlier)}
            people[person_id] = replace(person, lost=lost)
    _check_claims_of_the_dead(people, family_year.claims)
    return people, dead


def _check_no_care_when_divorced(
    person_id: str, claim: ARFClaim, divorced: Collection[YearMonth]
) -> None:
    """A child in care changes nothing for a divorced spouse.

    ``arf`` would give such a month back at full retirement age.
    """
    both = claim.child_in_care_months & frozenset(divorced)
    if both:
        raise EarningsTestYearsError(
            "claim_not_possible",
            f"{person_id}'s claim names a child in care in "
            f"{_month(min(map(_index, both)))}, a month with a divorced "
            "spouse's benefit",
        )


def _check_claims_of_the_dead(
    people: Mapping[str, Joining],
    claims: Mapping[BenefitKey, ARFClaim | None],
) -> None:
    """No claim starts after a death; ``arf`` has the same rule for its own."""
    for (person_id, kind), claim in claims.items():
        person = people[person_id]
        if (
            claim is not None
            and person.latest_death is not None
            and _index(claim.first_reduction_month)
            > _index(person.latest_death)
        ):
            raise EarningsTestYearsError(
                "claim_not_possible",
                f"{person_id} {_died(person)}, before the {kind.value} from "
                f"{claim.first_reduction_month}",
            )


def _died(person: Joining) -> str:
    if person.death is None:
        return f"died by {person.dead_by}"
    return f"died in {person.death}"


def _with_dead_by(person_id: str, person: Joining, by: YearMonth) -> Joining:
    """The person with a latest possible month of death, if it fits."""
    if person.death is not None:
        if _index(person.death) > _index(by):
            raise EarningsTestYearsError(
                "death_differs",
                f"{person_id} died in {person.death}, and a survivors' record "
                f"has a dead worker from {by} on",
            )
        return person
    last = person.last_benefit
    if last is not None and _index(last) >= _index(by):
        raise EarningsTestYearsError(
            "paid_after_death",
            f"{person_id} died by {by} and had a benefit in {last}",
        )
    if person.dead_by is not None:
        by = min(by, person.dead_by, key=_index)
    return replace(person, dead_by=by)


def _with_death(person_id: str, person: Joining, death: YearMonth) -> Joining:
    """The person with a month of death, if it fits what the run knows."""
    if (person.death is not None and person.death != death) or (
        person.dead_by is not None and _index(death) > _index(person.dead_by)
    ):
        raise EarningsTestYearsError(
            "death_differs",
            f"{person_id} {_died(person)}, and not in {death}",
        )
    last = person.last_benefit
    if last is not None and _index(last) >= _index(death):
        raise EarningsTestYearsError(
            "paid_after_death",
            f"{person_id} died in {death} and had a benefit in {last}",
        )
    return replace(person, death=death, dead_by=None)


def _after_record(
    record: RecordYear,
    people: Mapping[str, Joining],
    dead: Mapping[str, YearMonth],
    claims: Mapping[BenefitKey, ARFClaim | None],
) -> tuple[dict[str, Joining], dict[str, YearMonth]]:
    """Everybody with the deaths and the benefits paid on the record.

    A benefit ends before the month of death (402(a); 20 CFR 404.311). The
    ledger goes by the record alone, so the record of the year of death has to
    name the month, and a later one can't have the worker as living.
    """
    january, after, dead = 12 * record.year, dict(people), dict(dead)
    for (person_id, kind), months in _entitled(record).items():
        claim, paid = claims[person_id, kind], january + months[0] - 1
        if claim is None or paid < _index(claim.first_reduction_month):
            person = after[person_id]
            after[person_id] = replace(
                person, paid_whole=person.paid_whole | {kind}
            )
    for row in record.beneficiaries:
        person_id, person = row.beneficiary_id, after[row.beneficiary_id]
        months = [january + m - 1 for m in sorted(row.entitled_months)]
        latest, named = person.latest_death, row.death_month
        if latest is not None:
            late = [month for month in months if month >= _index(latest)]
            if late:
                raise EarningsTestYearsError(
                    "paid_after_death",
                    f"{person_id} {_died(person)} and has a benefit in "
                    f"{_month(late[0])}",
                )
        if named is not None:
            person = _with_death(
                person_id, person, _month(january + named - 1)
            )
        elif latest is not None and latest.year == record.year:
            # The worker's record can't leave even an unknown month out.
            if person.death is not None or person_id == record.nh_id:
                raise EarningsTestYearsError(
                    "death_differs",
                    f"{person_id} {_died(person)}, and the record of "
                    f"{record.year} says nothing",
                )
        if (
            latest is not None
            and latest.year < record.year
            and person_id == record.nh_id
        ):
            raise EarningsTestYearsError(
                "death_differs",
                f"{person_id} {_died(person)}, so the record of "
                f"{record.year} isn't a living worker's",
            )
        after[person_id] = replace(
            person,
            last_benefit=_month(months[-1]) if months else person.last_benefit,
            divorced=person.divorced
            | frozenset(map(_month, _divorced_months(record, row))),
        )
    if record.kind is RecordKind.DECEASED:
        # A worker who dies in January has no benefit in the year either.
        nh_id, by = record.nh_id, _month(january)
        if nh_id in after:
            after[nh_id] = _with_dead_by(nh_id, after[nh_id], by)
        else:
            dead[nh_id] = min(by, dead.get(nh_id, by), key=_index)
    _check_claims_of_the_dead(after, claims)
    return after, dead


def _divorced_months(record: RecordYear, person: RETBeneficiary) -> list[int]:
    """The months with a divorced spouse's benefit, in order."""
    return [
        12 * record.year + month - 1
        for month in sorted(person.entitled_months)
        if person.benefit_types[month - 1] is BenefitType.DIVORCED_SPOUSE
    ]


def _entitled(record: RecordYear) -> dict[BenefitKey, list[int]]:
    """The months with each old-age, spouse's or widow(er)'s benefit."""
    months: dict[BenefitKey, list[int]] = {}
    for person in record.beneficiaries:
        for month in sorted(person.entitled_months):
            kind = _KINDS.get(person.benefit_types[month - 1])
            if kind is not None:
                key = person.beneficiary_id, kind
                months.setdefault(key, []).append(month)
    return months


def _check_record(
    record: RecordYear,
    year: int,
    fra_months: Mapping[str, int | None],
    claims: Mapping[BenefitKey, ARFClaim | None],
    people: Mapping[str, Joining],
    ssa_parameters: SSAParameters,
) -> None:
    """Compare the priced record with what the run knows."""
    if type(record) is not RecordYear:
        raise InvalidFamilyInput("price must return a RecordYear")
    if record.year != year:
        raise EarningsTestYearsError(
            "year_skipped", f"The record of {year} is for {record.year}"
        )
    for person in record.beneficiaries:
        person_id = person.beneficiary_id
        if person_id not in fra_months:
            raise EarningsTestYearsError(
                "person_unknown", f"{person_id} never joined the run"
            )
        if (
            person.grace is not None
            or person.estimated_grace is not None
            or person.estimated_earnings is not None
        ):
            raise EarningsTestYearsError(
                "already_filled",
                f"{person_id} has a grace decision or estimated earnings",
            )
        if person.two_record_entitlement is None:
            raise EarningsTestYearsError(
                "two_records_undeclared",
                f"Say whether {person_id} is entitled on two records",
            )
        if person.fra_month != fra_months[person_id]:
            raise EarningsTestYearsError(
                "fra_differs",
                f"{person_id} has fra_month {person.fra_month}, not "
                f"{fra_months[person_id]}",
            )
    early: dict[BenefitKey, str] = {}
    for (person_id, kind), months in _entitled(record).items():
        if (person_id, kind) not in claims:
            raise EarningsTestYearsError(
                "claim_missing", f"{person_id} has no {kind.value} claim"
            )
        claim, paid = claims[person_id, kind], YearMonth(year, min(months))
        if claim is None or _index(paid) >= _index(
            claim.first_reduction_month
        ):
            continue
        alone = (
            kind is ARFBenefitKind.SPOUSE
            and kind not in people[person_id].paid_whole
            and not _child_in_care_in(claim, _index(paid))
        )
        if alone or _starts_with_first_benefit(claim):
            early[person_id, kind] = (
                f"{person_id}'s {kind.value} is paid from {paid} and claimed "
                f"from {claim.first_reduction_month}"
                f"{', without a child in care' if alone else ''}"
            )
    for person in record.beneficiaries:
        key = person.beneficiary_id, ARFBenefitKind.SPOUSE
        divorced = _divorced_months(record, person)
        if divorced and key not in early:
            born, claim = people[key[0]].birth_date, claims[key]
            if claim is not None:
                starts = _index(claim.first_reduction_month)
            elif divorced[0] < _first_whole_month_at_62(born):
                continue  # Too young for any claim, as the last check says.
            else:
                # The benefit without a cut for age is due from FRA on.
                starts = _index(
                    full_retirement_age_month(born, key[1], ssa_parameters)
                )
            if divorced[0] < starts:
                early[key] = (
                    f"{key[0]}'s {key[1].value} is paid from "
                    f"{_month(divorced[0])} and not claimed before "
                    f"{_month(starts)}, and a divorced spouse can't use a "
                    "child in care"
                )
    if early:
        count = len({person_id for person_id, _ in early})
        raise EarningsTestYearsError(
            "paid_before_claim",
            f"{count} {'person' if count == 1 else 'people'} paid before "
            f"the claim: {'; '.join(early.values())}",
        )
    for person in record.beneficiaries:
        _check_spouse_s_start(record, person, claims, people)


def _check_spouse_s_start(
    record: RecordYear,
    person: RETBeneficiary,
    claims: Mapping[BenefitKey, ARFClaim | None],
    people: Mapping[str, Joining],
) -> None:
    """Only a married spouse has a benefit before the first whole month at 62.

    A claim from the month of turning 62 rests on a child in care then. So
    that month has to have a married spouse's benefit.
    """
    person_id = person.beneficiary_id
    months = _entitled(record).get((person_id, ARFBenefitKind.SPOUSE))
    if not months:
        return
    by_age = _first_whole_month_at_62(people[person_id].birth_date)
    divorced = _divorced_months(record, person)
    claim = claims[person_id, ARFBenefitKind.SPOUSE]
    if divorced and divorced[0] < by_age:
        raise EarningsTestYearsError(
            "claim_not_possible",
            f"{person_id} is divorced and has a spouse's benefit in "
            f"{_month(divorced[0])}: with or without a child in care the "
            f"first month is {_month(by_age)}",
        )
    if claim is None:
        return
    _check_no_care_when_divorced(person_id, claim, map(_month, divorced))
    first = claim.first_reduction_month
    if (
        first.year == record.year
        and _index(first) < by_age
        and first.month not in months
        and first.month < months[-1]
    ):
        raise EarningsTestYearsError(
            "claim_not_possible",
            f"{person_id}'s spouse from {first} rests on a child in care, and "
            "the record has no benefit in that month",
        )


def _ending_not_stated(
    record: RecordYear,
    people: Mapping[str, Joining],
    endings: Mapping[str, Sequence[TerminationEvent]],
) -> bool:
    """Whether a benefit whose end can count stops without a word.

    A spouse's end counts while the benefit rests on a child in care alone,
    so until the first month that the spouse is 62 throughout. No end counts
    if it is the person's death, or if another benefit follows in the next
    month (20 CFR 404.435(b)(4)). A benefit that stopped before the month
    ahead of the death had an end of its own. A year on disability benefits
    alone has no grace year, so no end in it matters.
    """
    january = 12 * record.year
    for person in record.beneficiaries:
        if person.beneficiary_id in endings or DISABILITY_TYPES.issuperset(
            person.benefit_types[month - 1] for month in person.entitled_months
        ):
            continue
        by_age = _first_whole_month_at_62(
            people[person.beneficiary_id].birth_date
        )
        for month in range(1, 12):
            if (
                month not in person.entitled_months
                or month + 1 in person.entitled_months
                or month + 1 == person.death_month
            ):
                continue
            benefit = person.benefit_types[month - 1]
            if benefit in _CHILD_OR_PARENT or (
                _KINDS.get(benefit) is ARFBenefitKind.SPOUSE
                and january + month - 1 < by_age
            ):
                return True
    return False


def _maximum_not_stated(record: RecordYear) -> bool:
    """Whether a rate is lower that only the family maximum can lower.

    A spouse's or widow(er)'s lower rate can also be a cut for age, which
    ``_check_rates`` compares.
    """
    return any(
        person.gross_rates[month - 1] < person.original_rates[month - 1]
        for person in record.beneficiaries
        if not person.two_record_entitlement
        for month in (
            person.entitled_months
            - record.family_maximum_binding_months
            - _deemed_months(person)
        )
        if person.benefit_types[month - 1] in _CHILD_OR_PARENT
    )


def _check_rates(
    record: RecordYear,
    reductions: Iterable[_Reduction],
    table: MonthsInForce,
    entitled: Mapping[BenefitKey, Collection[int]],
    ssa_parameters: SSAParameters,
) -> None:
    """Each gross rate must be the original one less the months in force."""
    people = {b.beneficiary_id: b for b in record.beneficiaries}
    january = 12 * record.year
    for reduction in reductions:
        (person_id, kind), claim = reduction.key, reduction.claim
        old_age = kind is ARFBenefitKind.RIB
        period = widow_reduction_period_months(claim.birth_date)
        rates: dict[tuple[Fraction, int], Fraction] = {}
        for month in entitled.get(reduction.key, ()):
            index = january + month - 1
            if index < reduction.first:
                continue
            person = people[person_id]
            pair = (
                person.original_rates[month - 1],
                table[reduction.key][month - 1],
            )
            if pair not in rates:
                if old_age:
                    rates[pair], _ = worker_age_adjusted(
                        *pair, 0, None, ssa_parameters
                    )
                elif kind is ARFBenefitKind.SPOUSE:
                    rates[pair] = spouse_age_reduced(*pair, ssa_parameters)
                else:
                    # A disabled widow(er)'s months before 60 cut nothing.
                    rates[pair] = survivor_age_reduced(
                        pair[0], min(pair[1], period), period, ssa_parameters
                    )
            gross = person.gross_rates[month - 1]
            # The family maximum lowers everybody's benefit but the worker's.
            maximum = month in record.family_maximum_binding_months
            lower = (
                person.two_record_entitlement
                or claim.conditions - {ARFUnsupportedReason.DISABLED_WIDOW}
                or _disabled_widow(claim)
                or (maximum and not old_age)
            )
            higher = (
                index >= reduction.first + reduction.months
                if old_age
                else _month(index)
                in claim.child_in_care_months | claim.mother_father_rate_months
            )
            if (gross < rates[pair] and not lower) or (
                gross > rates[pair] and not higher
            ):
                raise EarningsTestYearsError(
                    "rates_differ",
                    f"{person_id}'s {kind.value} in {_month(index)} is "
                    f"{gross}, but {pair[1]} months give {rates[pair]}",
                )


# ---------------------------------------------------------------------------
# One year
# ---------------------------------------------------------------------------
def _monthly_limit(
    parameters: RETParameters,
    year: int,
    fra_month: int | None,
    policy: MonthlyLimitPolicy,
) -> Fraction:
    """The ledger's limit on the wages of a month without much work."""
    if year < 2000:
        return Fraction(0)  # The ledger refuses these years.
    amounts = parameters.for_year(year)
    exempt = (
        amounts.higher_exempt_amount
        if fra_month
        else amounts.lower_exempt_amount
    )
    limit = exempt.value / 12
    if policy is MonthlyLimitPolicy.NONSTATUTORY_CHART_CEILING:
        return Fraction(ceil(limit))
    return limit


def _grace_months(
    person: RETBeneficiary | None, limit: Fraction
) -> tuple[GraceMonth, ...]:
    months = [GraceMonth()] * 12
    if person is not None:
        work = person.earnings
        for month in person.entitled_months:
            types = frozenset({person.benefit_types[month - 1]})
            months[month - 1] = GraceMonth(
                types,
                types,
                work.wages[month - 1] <= limit
                and month not in work.substantial_service_months,
            )
    return tuple(months)


def _used_up(person: RETBeneficiary | None, year: int) -> GraceYearState:
    """The history that protects least: the grace year was used last year.

    The person had the year's first kind of benefit until December, so the
    year itself starts no new grace year with it (403(f)(1)(E)). A disability
    benefit of a worker (section 223) isn't a kind that counts here.
    """
    kinds = [BenefitType.RIB]
    if person is not None:
        kinds = [
            person.benefit_types[month - 1]
            for month in sorted(person.entitled_months)
            if person.benefit_types[month - 1] is not BenefitType.DIB
        ] or kinds
    return GraceYearState(
        last_met_year=year - 1,
        previous_entitled_types=frozenset(kinds[:1]),
        had_entitlement=True,
        last_processed_year=year - 1,
    )


def _grace_decisions(
    histories: Mapping[str, GraceYearState],
    on_record: Mapping[str, RETBeneficiary],
    fra_months: Mapping[str, int | None],
    family_year: FamilyYear,
    parameters: RETParameters,
    policy: MonthlyLimitPolicy,
    reading: DisabilityGraceReading,
) -> dict[str, GraceYearDecision]:
    """Everybody's grace year after the given histories.

    A record holds one benefit type a month, so ``reading``, which is about
    a month with two, makes no difference yet.
    """
    decisions = {}
    for person_id, history in histories.items():
        fra_month = fra_months[person_id]
        limit = _monthly_limit(parameters, family_year.year, fra_month, policy)
        decisions[person_id] = grace_year(
            family_year.year,
            history,
            _grace_months(on_record.get(person_id), limit),
            fra_month=1 if fra_month == 0 else fra_month,
            termination_events=family_year.endings.get(person_id, ()),
            disability_reading=reading,
        )
    return decisions


def _lost_months(
    record: RecordYear, ledger: RETLedger
) -> dict[BenefitKey, LostMonths]:
    """The year's lost months, by the kind of benefit that lost them."""
    types = {b.beneficiary_id: b.benefit_types for b in record.beneficiaries}
    months: dict[BenefitKey, tuple[list, list]] = {}
    for row in ledger.months:
        kind = _KINDS.get(types[row.beneficiary_id][row.month - 1])
        if kind is not None and row.deduction > 0:
            full, part = months.setdefault(
                (row.beneficiary_id, kind), ([], [])
            )
            (part if row.net_due else full).append(
                YearMonth(record.year, row.month)
            )
    return {
        key: LostMonths(frozenset(full), frozenset(part))
        for key, (full, part) in months.items()
    }


def _with_lost(
    person_id: str, person: Joining, found: Mapping[BenefitKey, LostMonths]
) -> dict[ARFBenefitKind, LostMonths]:
    lost = dict(person.lost)
    for (who, kind), months in found.items():
        if who == person_id:
            lost[kind] = lost.get(kind, LostMonths()).plus(months)
    return lost


def run_year(
    state: FamilyState,
    family_year: FamilyYear,
    *,
    key: str,
    weight: int | Fraction,
    ret_parameters: RETParameters,
    ssa_parameters: SSAParameters,
    monthly_limit_policy: MonthlyLimitPolicy = (
        MonthlyLimitPolicy.EXACT_TWELFTH
    ),
    nese_proration_policy: NESEProrationPolicy = NESEProrationPolicy.FLOOR,
    disability_reading: DisabilityGraceReading = (
        DisabilityGraceReading.POMS_RIB_ELECTION
    ),
) -> YearResult:
    """Settle one family's year and bring its state up to date.

    If several reasons to refuse the year hold, the first of these counts: a
    refusal inside ``price``, ``ending_not_stated``,
    ``family_maximum_not_stated``, ``lost_months_unknown``, the merged rules'
    own reasons, ``grace_history_unknown``. ``ret_parameters`` must hold
    every year of the run.
    """
    if type(key) is not str or not key:
        raise InvalidFamilyInput("key must be a nonempty str")
    if type(weight) not in (int, Fraction) or weight < 0:
        raise InvalidFamilyInput(
            "weight must be a nonnegative int or Fraction"
        )
    weight, year = Fraction(weight), family_year.year
    january = 12 * year
    opened, opened_dead = _open_year(state, family_year)
    people, dead = opened, opened_dead
    claims = family_year.claims

    def finish(ledger, reason, raises, grace, found) -> YearResult:
        after = {
            person_id: replace(
                person,
                grace=grace.get(person_id),
                lost=_with_lost(person_id, person, found),
            )
            for person_id, person in people.items()
        }
        # A claim listed ahead that its own first year leaves out never began.
        begun = {
            claim_key: claim
            for claim_key, claim in state.claims.items()
            if claim is None or _index(claim.first_reduction_month) < january
        }
        after = FamilyState(year, after, {**begun, **claims}, dead)
        return YearResult(key, weight, year, ledger, reason, raises, after)

    def refuse(reason: str) -> YearResult:
        months = frozenset(YearMonth(year, month) for month in range(1, 13))
        unknown = dict.fromkeys(claims, LostMonths(unknown=months))
        return finish(None, reason, (), {}, unknown)

    # The test ends at the old-age FRA for every kind of benefit
    # (403(f)(9)): None for later than this year, 0 for before it.
    fra_months: dict[str, int | None] = {}
    for person_id, person in people.items():
        after = (
            _index(
                full_retirement_age_month(
                    person.birth_date, ARFBenefitKind.RIB, ssa_parameters
                )
            )
            - january
        )
        fra_months[person_id] = None if after > 11 else max(after + 1, 0)
    try:
        reductions = [
            _reduction(claim_key, claims[claim_key], ssa_parameters)
            for claim_key in sorted(claims, key=lambda k: (k[0], k[1].value))
            if claims[claim_key] is not None
        ]
    except FamilyConfigurationUnsupported as error:
        return refuse(error.reason.value)

    def in_force(found, entitled) -> _InForce:
        lost = {
            (person_id, kind): months
            for person_id, person in people.items()
            for kind, months in _with_lost(person_id, person, found).items()
        }
        return _in_force(
            reductions,
            lost,
            entitled,
            january,
            f"{key} {year}",
            weight,
            ssa_parameters,
        )

    def settle(record, decisions) -> RETOutcome:
        """The ledger's outcome, given everybody's grace year."""
        beneficiaries = tuple(
            replace(b, grace=decisions[b.beneficiary_id])
            for b in record.beneficiaries
        )
        return evaluate_ret(
            key,
            weight,
            partial(
                apply_ret_year,
                replace(record, beneficiaries=beneficiaries),
                ret_parameters,
                monthly_limit_policy=monthly_limit_policy,
                nese_proration_policy=nese_proration_policy,
            ),
        )

    known = {p for p, person in people.items() if person.grace is not None}
    table = in_force({}, {}).months
    # Months before the first raise don't depend on it, so each further
    # price settles at least one more raise.
    due = sum(
        january <= r < january + 12 for x in reductions for r in x.raises
    )
    for _ in range(1 + due):
        try:
            record = family_year.price(dict(table))
        except FamilyConfigurationUnsupported as error:
            return refuse(error.reason.value)
        _check_record(record, year, fra_months, claims, opened, ssa_parameters)
        people, dead = _after_record(record, opened, opened_dead, claims)
        if _ending_not_stated(record, people, family_year.endings):
            return refuse(_ENDING_NOT_STATED)
        if not family_year.family_maximum_stated or _maximum_not_stated(
            record
        ):
            return refuse(_MAXIMUM_NOT_STATED)
        entitled = _entitled(record)
        _check_rates(record, reductions, table, entitled, ssa_parameters)
        # What this year itself takes counts once the months have settled.
        reason = in_force({}, entitled).reason
        if reason is not None:
            return refuse(reason)
        on_record = {b.beneficiary_id: b for b in record.beneficiaries}
        # If the history is unknown, a blank one protects the most, because a
        # quiet month starts a grace year, and a used one the least.
        most, least = (
            _grace_decisions(
                {
                    person_id: (
                        unknown(on_record.get(person_id))
                        if person.grace is None
                        else person.grace
                    )
                    for person_id, person in people.items()
                },
                on_record,
                fra_months,
                family_year,
                ret_parameters,
                monthly_limit_policy,
                disability_reading,
            )
            for unknown in (
                lambda _: GraceYearState(),
                partial(_used_up, year=year),
            )
        )
        outcome = settle(record, least)
        if outcome.unsupported is not None:
            return refuse(outcome.unsupported.reason.value)
        found = _lost_months(record, outcome.ledger)
        plan = in_force(found, entitled)
        if plan.months == table:
            break
        table = plan.months
    else:
        raise EarningsTestYearsError(
            "price_unsettled",
            f"The rates of {year} depend on more than their own month",
        )
    if plan.reason is not None:
        return refuse(plan.reason)
    # Only somebody with excess pay loses anything by an unknown history. Each
    # of them may have used the grace year up or not, whatever the others did.
    in_doubt = [
        worker.beneficiary_id
        for worker in outcome.ledger.workers
        if worker.excess
        and worker.beneficiary_id not in known
        and most[worker.beneficiary_id].protected_months
    ]
    for size in range(1, len(in_doubt) + 1):
        for unused in combinations(in_doubt, size):
            fresh = {person_id: most[person_id] for person_id in unused}
            other = settle(record, {**least, **fresh}).ledger
            if other is None or other.months != outcome.ledger.months:
                return refuse(_GRACE_UNKNOWN)
    # A protected month without excess pay uses the year up in any case.
    grace = {
        person_id: decision.next_state
        for person_id, decision in most.items()
        if (person_id in known or decision.protected_months)
        and person_id not in in_doubt
        and not (
            person_id in on_record
            and on_record[person_id].two_record_entitlement
        )
    }
    return finish(outcome.ledger, None, plan.raises, grace, found)


def run_years(
    state: FamilyState, family_years: Iterable[FamilyYear], **settings
) -> tuple[YearResult, ...]:
    """Run consecutive years; ``settings`` are the keywords of ``run_year``."""
    results = []
    for family_year in family_years:
        results.append(run_year(state, family_year, **settings))
        state = results[-1].state
    return tuple(results)


# ---------------------------------------------------------------------------
# Reading the results
# ---------------------------------------------------------------------------
def own_withheld(
    result: YearResult, person_id: str
) -> dict[YearMonth, Fraction]:
    """What the test took from one person's benefit, in all twelve months."""
    if result.ledger is None:
        raise EarningsTestYearsError(
            "year_refused", f"{result.year} was refused: {result.reason}"
        )
    withheld = {
        YearMonth(result.year, row.month): row.deduction
        for row in result.ledger.months
        if row.beneficiary_id == person_id
    }
    if not withheld:
        raise EarningsTestYearsError(
            "person_unknown", f"{person_id} is not on {result.year}'s record"
        )
    return withheld


def count_years(
    results: Iterable[YearResult],
) -> dict[int, dict[str, tuple[int, Fraction]]]:
    """Families and their weight by year, refused ones included.

    Each year has ``everybody``, ``answered``, ``refused``, and an entry for
    each reason. ``everybody`` is the other two together, and the reasons
    add up to ``refused``.
    """
    counts: dict[int, dict[str, tuple[int, Fraction]]] = {}
    seen = set()
    for result in results:
        if (result.key, result.year) in seen:
            raise InvalidFamilyInput(
                f"{result.key} counts twice in {result.year}"
            )
        seen.add((result.key, result.year))
        year = counts.setdefault(
            result.year,
            dict.fromkeys(
                ("everybody", "answered", "refused"), (0, Fraction(0))
            ),
        )
        names = (
            ("everybody", "answered")
            if result.reason is None
            else ("everybody", "refused", result.reason)
        )
        for name in names:
            families, weight = year.get(name, (0, Fraction(0)))
            year[name] = families + 1, weight + result.weight
    return dict(sorted(counts.items()))
