"""A monthly chance of claiming retirement benefits, for insured people.

``claim_chances`` turns the shares of one year's new claimants by age into
a chance for each month of age: the month's share divided by its own and
all later shares. ``chances_from_rows`` does so for one person whose years of
age begin in different years of the table. ``claim_month`` looks at each
person in one month, finds out whether they could claim, and draws whether
they do.

A projection draws one claiming month for life (``claiming_by_month.py``).
The chances here check its counts. Nothing else calls them.

Every result carries two labels, for two things that the shares can't show:

``NO_RISK_DENOMINATOR``
    The shares count only people who claimed. No public source that we
    could verify counts insured people who haven't claimed yet
    (``docs/design/track_b_b0_2_landscape.md``, section 7).
``EVERYONE_CLAIMS_BY_70``
    So the chances take everybody to claim by the last month with a share.

A month is a ``date`` on its first day, and it's the month of entitlement,
not of the application. Months of age count from the month in which somebody
attains age 0, the day before the birthday (20 CFR 404.2(c)(4)).
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from enum import Enum
from fractions import Fraction
from itertools import accumulate
from types import MappingProxyType

from populace_dynamics.track_b.arf import age_attainment_month
from populace_dynamics.track_b.insured_status import InsuredOutcome

__all__ = [
    "EVEN_MONTHS",
    "EVERYONE_CLAIMS_BY_70",
    "FIRST_MONTH_ONLY",
    "NO_RISK_DENOMINATOR",
    "ClaimChances",
    "ClaimMonth",
    "ClaimRefusal",
    "ClaimRow",
    "ClaimState",
    "ClaimingInputError",
    "PersonMonth",
    "age_in_months",
    "chances_from_rows",
    "claim_chances",
    "claim_month",
    "draws_claim",
    "first_claim_month",
]

NO_RISK_DENOMINATOR = "NO_RISK_DENOMINATOR"
EVERYONE_CLAIMS_BY_70 = "EVERYONE_CLAIMS_BY_70"
_LABELS = (NO_RISK_DENOMINATOR, EVERYONE_CLAIMS_BY_70)

#: Two ways to spread one age's share over its twelve months. SSA's table
#: gives whole ages, so it can't choose between them, and neither can we.
EVEN_MONTHS = (Fraction(1, 12),) * 12
FIRST_MONTH_ONLY = (Fraction(1),) + (Fraction(0),) * 11

_AGE_62 = 62 * 12
_AGE_70 = 70 * 12
_DRAW_KEY = "populace_dynamics.monthly_claiming.v1"


class ClaimingInputError(ValueError):
    """The input is wrong, so the whole call stops."""


class ClaimState(Enum):
    """Where somebody stands in one month, in the order of the checks."""

    DIED = "died"
    TOO_YOUNG = "too_young"
    ALREADY_CLAIMED = "already_claimed"
    DISABILITY_BENEFICIARY = "disability_beneficiary"
    NOT_INSURED = "not_insured"
    AT_RISK = "at_risk"
    REFUSED = "refused"


class ClaimRefusal(Enum):
    """The unknown that keeps a person's state or chance from being told."""

    CLAIM_HISTORY_UNKNOWN = "claim_history_unknown"
    DISABILITY_UNKNOWN = "disability_unknown"
    INSURED_STATUS_MISSING = "insured_status_missing"
    INSURED_STATUS_REFUSED = "insured_status_refused"
    CHANCES_MISSING = "chances_missing"
    NO_SHARE_LEFT = "no_share_left"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ClaimingInputError(message)


def _check_month(month: date) -> None:
    _require(
        type(month) is date and month.day == 1,
        f"a month must be a date on its first day, not {month!r}",
    )


def _check_birth_date(birth_date: date) -> None:
    _require(type(birth_date) is date, "birth_date must be a date")


def _check_chance(chance: Fraction) -> None:
    _require(
        type(chance) is Fraction and 0 <= chance <= 1,
        f"a chance must be a Fraction from 0 to 1, not {chance!r}",
    )


def _index(month: date) -> int:
    return month.year * 12 + month.month - 1


def _attainment_index(birth_date: date, age_months: int) -> int:
    attained = age_attainment_month(birth_date, age_months)
    return attained.year * 12 + attained.month - 1


def first_claim_month(birth_date: date) -> date:
    """The first month throughout which somebody is 62.

    A retirement benefit starts with "the first month throughout which" the
    person is 62 and insured (42 U.S.C. 402(a)). Somebody born on the 2nd
    attains 62 on the first day of a month, which counts in full; everybody
    else has to wait for the next month.
    """
    _check_birth_date(birth_date)
    index = _attainment_index(birth_date, _AGE_62) + (birth_date.day != 2)
    return date(index // 12, index % 12 + 1, 1)


def age_in_months(birth_date: date, month: date) -> int:
    """Calendar months since the month of attaining age 0."""
    _check_birth_date(birth_date)
    _check_month(month)
    return _index(month) - _attainment_index(birth_date, 0)


def _first_age(birth_date: date) -> int:
    return age_in_months(birth_date, first_claim_month(birth_date))


@dataclass(frozen=True)
class ClaimChances:
    """The chance of claiming at each month of age, for people still waiting.

    ``first_age`` is the person's first possible month of age, and
    ``entry_age`` the one in which they enter the run, which is the same
    unless it's given. ``chances`` runs from ``entry_age`` without a gap to
    the last month with a share, where the chance is 1. It's empty for
    somebody who enters after that. The class puts the months in order.

    A schedule built from calendar years names two more things: ``last_row``,
    the last year of the table that can be read, and ``birth_date``, the date
    it was built for. ``claim_month`` refuses it for anybody born on another
    day, because their years of age can begin in other calendar years. A
    schedule from one row has neither, and people with the same
    ``first_age`` can share it.

    A schedule that goes past month 840 is refused, because everybody is
    taken to claim by 70. So is one that goes on after a chance of 1, when
    nobody is waiting any more.
    """

    first_age: int
    chances: Mapping[int, Fraction]
    shares_source: str
    weights_source: str
    labels: tuple[str, ...] = _LABELS
    entry_age: int | None = None
    last_row: int | None = None
    birth_date: date | None = None

    def __post_init__(self) -> None:
        _check_first_age(self.first_age)
        entry_age = _entry_age(self.entry_age, self.first_age)
        object.__setattr__(self, "entry_age", entry_age)
        _require(
            isinstance(self.chances, Mapping)
            and (len(self.chances) > 0 or entry_age > self.first_age),
            "chances must map months of age to Fractions",
        )
        _require(
            all(type(month) is int for month in self.chances),
            "every month of age in chances must be an int",
        )
        chances = dict(sorted(self.chances.items()))
        ages = range(entry_age, entry_age + len(chances))
        _require(
            list(chances) == list(ages),
            "chances must run from entry_age without a gap",
        )
        for chance in chances.values():
            _check_chance(chance)
        _require(
            not ages or chances[ages[-1]] == 1,
            "the last month's chance must be 1",
        )
        _require(
            not ages or ages[-1] <= _AGE_70,
            f"chances can't go past month {_AGE_70}",
        )
        _require(
            all(chances[age] < 1 for age in ages[:-1]),
            "chances can't go on after a chance of 1",
        )
        for source in (self.shares_source, self.weights_source):
            _require(
                isinstance(source, str) and bool(source.strip()),
                "both sources must be named",
            )
        _require(self.labels == _LABELS, "the two labels can't be changed")
        _check_calendar(self.last_row, self.birth_date, self.first_age)
        object.__setattr__(self, "chances", MappingProxyType(chances))


def _check_first_age(first_age: int) -> None:
    _require(
        type(first_age) is int and first_age in (_AGE_62, _AGE_62 + 1),
        f"first_age must be 744 or 745, not {first_age!r}",
    )


def _check_calendar(
    last_row: int | None, birth_date: date | None, first_age: int
) -> None:
    _require(
        last_row is None or type(last_row) is int,
        f"last_row must be a year as an int, not {last_row!r}",
    )
    _require(
        (last_row is None) == (birth_date is None),
        "last_row and birth_date go together",
    )
    if birth_date is not None:
        _require(
            _first_age(birth_date) == first_age,
            f"nobody with this birth_date starts at {first_age}",
        )


def _entry_age(entry_age: int | None, first_age: int) -> int:
    if entry_age is None:
        return first_age
    _require(
        type(entry_age) is int and entry_age >= first_age,
        f"entry_age must be a month of age from {first_age} on, "
        f"not {entry_age!r}",
    )
    return entry_age


def _check_ages(table: Mapping[int, object], last: int, name: str) -> None:
    _require(isinstance(table, Mapping), f"{name} must be a mapping by age")
    _require(
        all(type(age) is int for age in table)
        and set(table) == set(range(62, last + 1)),
        f"{name} must hold the ages from 62 to {last} and no other",
    )


def _exact_shares(
    age_shares: Mapping[int, int | float | Fraction],
) -> dict[int, Fraction]:
    _check_ages(age_shares, 70, "age_shares")
    shares = {}
    for age, share in age_shares.items():
        _require(
            isinstance(share, int | float | Fraction)
            and not isinstance(share, bool)
            and math.isfinite(share)
            and share >= 0,
            f"the share at {age} must be a finite number of zero or more",
        )
        shares[age] = Fraction(share)
    total = sum(shares.values())
    _require(total > 0, "every share is zero")
    return {age: share / total for age, share in shares.items()}


def _check_weights(month_weights: Mapping[int, Sequence[Fraction]]) -> None:
    _check_ages(month_weights, 69, "month_weights")
    for age, weights in month_weights.items():
        _require(
            isinstance(weights, Sequence)
            and len(weights) == 12
            and all(type(one) is Fraction and one >= 0 for one in weights)
            and sum(weights) == 1,
            f"the weights at {age} must be twelve Fractions of zero or more "
            "that add up to 1",
        )


def claim_chances(
    age_shares: Mapping[int, int | float | Fraction],
    month_weights: Mapping[int, Sequence[Fraction]],
    *,
    first_age: int,
    shares_source: str,
    weights_source: str,
    entry_age: int | None = None,
) -> ClaimChances:
    """The monthly chances that give back one year's shares by age.

    ``age_shares`` holds the shares of new claimants at 62 to 70, without
    people whose disability benefit was converted. ``month_weights`` spreads
    each age from 62 to 69 over its twelve months; the share at 70 falls in
    the first month. ``first_age`` is the person's first possible month of
    age: 744 for births on the 2nd of a month and 745 for all others, for
    whom the share of month 744 moves to 745.

    Somebody who is past that month when the run starts enters at
    ``entry_age``, their month of age then. Months that are past get no
    chance, and their shares go to nobody.
    """
    _check_first_age(first_age)
    entry_age = _entry_age(entry_age, first_age)
    shares = _exact_shares(age_shares)
    _check_weights(month_weights)
    months = dict.fromkeys(range(first_age, _AGE_70 + 1), Fraction(0))
    for age, weights in month_weights.items():
        for place, weight in enumerate(weights):
            month = max(age * 12 + place, first_age)
            months[month] += shares[age] * weight
    months[_AGE_70] += shares[70]

    last = max(month for month, share in months.items() if share > 0)
    kept = [months[month] for month in range(first_age, last + 1)]
    left = list(accumulate(reversed(kept)))[::-1]
    return ClaimChances(
        first_age=first_age,
        chances={
            month: share / waiting
            for month, share, waiting in zip(
                range(first_age, last + 1), kept, left, strict=True
            )
            if month >= entry_age
        },
        shares_source=shares_source,
        weights_source=weights_source,
        entry_age=entry_age,
    )


def chances_from_rows(
    rows: Mapping[
        int,
        tuple[
            Mapping[int, int | float | Fraction],
            Mapping[int, Sequence[Fraction]],
        ],
    ],
    *,
    birth_date: date,
    run_start: date,
    last_row: int,
    shares_source: str,
    weights_source: str,
) -> ClaimChances:
    """One person's chances, with a row of the table for each year of age.

    ``rows`` maps calendar years to the ``age_shares`` and ``month_weights``
    of ``claim_chances``, for the person's sex and own full retirement age.
    A month's chance comes from the row of the calendar year in which that
    year of age begins, or of ``last_row`` if that's earlier. Somebody who
    is past the first possible month at ``run_start`` enters at their month
    of age then. The result keeps ``birth_date``, and ``claim_month`` takes
    it for nobody born on another day.

    Whoever enters after the last share gets an empty schedule, as from
    ``claim_chances``. Rows that contradict each other are refused: one has
    no share left, and by another people are still waiting.
    """
    _require(isinstance(rows, Mapping), "rows must be a mapping by year")
    _require(
        all(type(year) is int for year in rows),
        "every year in rows must be an int",
    )
    _require(type(last_row) is int, "last_row must be a year as an int")
    first_age = _first_age(birth_date)
    entry_age = max(first_age, age_in_months(birth_date, run_start))
    tables: dict[int, ClaimChances] = {}
    chances: dict[int, Fraction] = {}
    ended: str | None = None
    for month in range(entry_age, _AGE_70 + 1):
        begins = _attainment_index(birth_date, month // 12 * 12) // 12
        year = min(begins, last_row)
        if year not in tables:
            _require(year in rows, f"there's no row for {year}")
            row = rows[year]
            _require(
                isinstance(row, tuple) and len(row) == 2,
                f"the row for {year} must hold shares and weights",
            )
            tables[year] = claim_chances(
                *row,
                first_age=first_age,
                shares_source=shares_source,
                weights_source=weights_source,
            )
        chance = tables[year].chances.get(month)
        if chance is None and ended is None:
            ended = f"the row for {year} has no share from month {month} on"
        if chance is None and not chances:
            continue
        _require(ended is None, f"{ended}, yet people are still waiting")
        chances[month] = chance
        if chance == 1:
            break
    return ClaimChances(
        first_age=first_age,
        chances=chances,
        shares_source=shares_source,
        weights_source=weights_source,
        entry_age=entry_age,
        last_row=last_row,
        birth_date=birth_date,
    )


def draws_claim(
    chance: Fraction, *, person_id: int, month: date, seed: int
) -> bool:
    """Draw whether one person claims in one month.

    The draw hangs only on the seed, the person and the month, so it's the
    same whoever else is in the run.
    """
    _check_chance(chance)
    _require(type(person_id) is int, "person_id must be an int")
    _require(type(seed) is int, "seed must be an int")
    _check_month(month)
    key = f"{_DRAW_KEY}|{seed}|{person_id}|{month.year:04d}-{month.month:02d}"
    digest = hashlib.sha256(key.encode("ascii")).digest()
    word = int.from_bytes(digest[:8], "big")
    return word * chance.denominator < chance.numerator * 2**64


@dataclass(frozen=True)
class PersonMonth:
    """What the caller knows about one person in the month.

    ``None`` in the last four means unknown. ``already_claimed`` is true
    from the month after a claim, and from the month in which a disability
    benefit converts at full retirement age. ``insured`` is the outcome of
    ``evaluate_insured_status(str(person_id), weight, ...)`` for this month.
    """

    person_id: int
    birth_date: date
    weight: Fraction
    alive_through_month: bool
    already_claimed: bool | None
    disability_beneficiary: bool | None
    insured: InsuredOutcome | None
    chances: ClaimChances | None


@dataclass(frozen=True)
class ClaimRow:
    """One person's answer. ``claims`` is ``None`` where it's refused."""

    person_id: int
    state: ClaimState
    chance: Fraction | None
    claims: bool | None
    reason: ClaimRefusal | None
    detail: str | None


@dataclass(frozen=True)
class ClaimMonth:
    """Everybody's answer, in input order, with counts for every state."""

    rows: tuple[ClaimRow, ...]
    people_by_state: Mapping[ClaimState, int]
    weight_by_state: Mapping[ClaimState, Fraction]
    labels: tuple[str, ...] = _LABELS


def _check_person(person: PersonMonth, month: date) -> None:
    _require(type(person) is PersonMonth, "people must be PersonMonth rows")
    _require(type(person.person_id) is int, "person_id must be an int")
    who = f"person {person.person_id}"
    _check_birth_date(person.birth_date)
    _require(
        type(person.weight) is Fraction and person.weight >= 0,
        f"{who}: weight must be a Fraction of zero or more",
    )
    _require(
        type(person.alive_through_month) is bool,
        f"{who}: alive_through_month must be true or false",
    )
    for name in ("already_claimed", "disability_beneficiary"):
        _require(
            getattr(person, name) is None
            or type(getattr(person, name)) is bool,
            f"{who}: {name} must be true, false or None",
        )

    chances = person.chances
    if chances is not None:
        _require(
            type(chances) is ClaimChances, f"{who}: chances has a wrong type"
        )
        first_age = _first_age(person.birth_date)
        _require(
            chances.first_age == first_age,
            f"{who}: chances start at {chances.first_age}, "
            f"the person at {first_age}",
        )
        _require(
            chances.birth_date in (None, person.birth_date),
            f"{who}: chances were built from calendar years for another "
            "birth date",
        )
        age = age_in_months(person.birth_date, month)
        _require(
            chances.entry_age == first_age or age >= chances.entry_age,
            f"{who} enters at {chances.entry_age} and is only {age}",
        )

    insured = person.insured
    if insured is not None:
        _require(
            type(insured) is InsuredOutcome, f"{who}: insured has a wrong type"
        )
        _require(
            insured.key == str(person.person_id)
            and insured.weight == person.weight,
            f"{who}: insured has another key or weight",
        )
        if insured.supported:
            _require(
                insured.result.month == month,
                f"{who}: insured is for another month",
            )
            _require(
                insured.result.fully is not None,
                f"{who}: insured has no answer on being fully insured",
            )


def _answer(person: PersonMonth, month: date, seed: int) -> ClaimRow:
    def told(state: ClaimState) -> ClaimRow:
        return ClaimRow(person.person_id, state, None, False, None, None)

    def refused(reason: ClaimRefusal, detail: str | None = None) -> ClaimRow:
        return ClaimRow(
            person.person_id, ClaimState.REFUSED, None, None, reason, detail
        )

    if not person.alive_through_month:
        return told(ClaimState.DIED)
    if month < first_claim_month(person.birth_date):
        return told(ClaimState.TOO_YOUNG)
    if person.already_claimed is None:
        return refused(ClaimRefusal.CLAIM_HISTORY_UNKNOWN)
    if person.already_claimed:
        return told(ClaimState.ALREADY_CLAIMED)
    if person.disability_beneficiary is None:
        return refused(ClaimRefusal.DISABILITY_UNKNOWN)
    if person.disability_beneficiary:
        return told(ClaimState.DISABILITY_BENEFICIARY)
    if person.insured is None:
        return refused(ClaimRefusal.INSURED_STATUS_MISSING)
    if not person.insured.supported:
        return refused(
            ClaimRefusal.INSURED_STATUS_REFUSED,
            person.insured.unsupported.reason.value,
        )
    if not person.insured.result.fully.insured:
        return told(ClaimState.NOT_INSURED)
    if person.chances is None:
        return refused(ClaimRefusal.CHANCES_MISSING)
    # Nobody is asked about before they enter, so only the table's end can
    # lie behind them.
    chance = person.chances.chances.get(
        age_in_months(person.birth_date, month)
    )
    if chance is None:
        return refused(ClaimRefusal.NO_SHARE_LEFT)
    claims = draws_claim(
        chance, person_id=person.person_id, month=month, seed=seed
    )
    return ClaimRow(
        person.person_id, ClaimState.AT_RISK, chance, claims, None, None
    )


def claim_month(
    people: Iterable[PersonMonth], *, month: date, seed: int
) -> ClaimMonth:
    """Say where everybody stands in one month, and draw who claims.

    The first state that applies counts. An unknown met on the way there
    refuses that person by name, and the person still counts.
    """
    _check_month(month)
    _require(type(seed) is int, "seed must be an int")
    people = tuple(people)
    seen = set()
    for person in people:
        _check_person(person, month)
        _require(
            person.person_id not in seen,
            f"person {person.person_id} is repeated",
        )
        seen.add(person.person_id)

    counts = dict.fromkeys(ClaimState, 0)
    weights = dict.fromkeys(ClaimState, Fraction(0))
    rows = []
    for person in people:
        row = _answer(person, month, seed)
        counts[row.state] += 1
        weights[row.state] += person.weight
        rows.append(row)
    return ClaimMonth(
        rows=tuple(rows),
        people_by_state=MappingProxyType(counts),
        weight_by_state=MappingProxyType(weights),
    )
