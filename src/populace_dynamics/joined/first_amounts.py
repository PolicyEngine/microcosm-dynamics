"""From a career to a benefit record, and again each January.

A person who claims, is awarded a disability benefit or dies without a benefit
gets a row of the table ``records``: the full benefit in the first year of
eligibility, before any yearly increase, and the average behind it. Whoever
works on after a claim gets a new amount each January, 42 U.S.C. 415(f)(2).
Each answer is a row, or the reason of a refusal as text.

The years that count come from ``ss.statutory_aime`` and the amounts, exactly,
from ``track_b.recompute``. The birth year of every rule is that of the day
before the birthday. A month is 12 x year + month - 1.

A year before the one of 15 is a true 0. From then on an absent year, an
unknown one and one whose coverage is open are ``pay_unknown``, never 0.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from typing import Protocol

import numpy as np
import pandas as pd

from populace_dynamics.claiming import months_early, months_late
from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    cohort_year,
    december_percents,
    exact_number,
    exact_weight,
    first_full_month,
    month_index,
    month_reached,
    plain_int,
    year_month,
)
from populace_dynamics.joined.yearly_table import (
    KEYS,
    TABLES,
    WORDS,
    _bad_words,
    _check_columns,
    _no_birth_date,
    _refuse,
)
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.ss.statutory_aime import (
    benefit_computation_years,
    indexing_year,
)
from populace_dynamics.track_b.insured_career import CareerYear, YearOrigin
from populace_dynamics.track_b.insured_status import InsuredTest
from populace_dynamics.track_b.recompute import (
    RecomputationBasis,
    RecomputationConfigurationUnsupported,
    annual_recomputation,
    earnings_aime,
    eligibility_bend_points,
    exact_pia,
)

__all__ = [
    "CLAIM_WAITED_FOR_INSURED_STATUS",
    "DISABLED_KEEP_FIRST_AMOUNT",
    "FILE_AMOUNT_STAYS",
    "CareerRecords",
]

#: A claim starts in a later month than it could have, because the worker
#: wasn't fully insured before.
CLAIM_WAITED_FOR_INSURED_STATUS = "claim_waited_for_insured_status"
#: Somebody who has or had a disability benefit worked, and the amount stays.
DISABLED_KEEP_FIRST_AMOUNT = "disabled_keep_first_amount"
#: Somebody paid in 2024 worked. The made-up past doesn't give the file's
#: benefit back, so the amount stays.
FILE_AMOUNT_STAYS = "file_amount_stays"

_RULES = (
    CLAIM_WAITED_FOR_INSURED_STATUS,
    DISABLED_KEEP_FIRST_AMOUNT,
    FILE_AMOUNT_STAYS,
)
_KINDS = {"claim": "retirement", "award": "disability", "death": "survivor"}
_AGE_62 = 62 * 12
_FIRST_PAY_AGE = 15
_FIRST_PAY_YEAR = 1951
_FIRST_ELIGIBILITY_YEAR = 1983
#: The only shares of average pay that ``recompute.exact_pia`` knows.
_SHARES = (Fraction(9, 10), Fraction(8, 25), Fraction(3, 20))
_PEOPLE = (
    "person_id",
    "birth_year",
    "birth_month",
    "birth_day",
    "weight",
    "death_month",
    "claim_plan",
)


class Book(Protocol):
    """What this piece reads of the book of a run's lives.

    ``people`` can have more columns than the seven of ``_PEOPLE``, and
    ``disability_periods`` more than its own.
    """

    people: pd.DataFrame
    disability_periods: pd.DataFrame
    known_through: int


class History(Protocol):
    """Covered pay by year, or a text that says why not."""

    def __call__(
        self, person_id: int, through: int, *, claim_year: int
    ) -> tuple[CareerYear, ...] | str: ...


@dataclass(frozen=True)
class _Person:
    birth_date: date
    weight: Fraction
    death_month: int | None
    claim_plan: str | None
    #: The start of each disability by its award month.
    started: Mapping[int, int]
    #: The months in which a disability ended.
    recovered: tuple[int, ...]

    def has_recovered(self, month: int) -> bool:
        return any(end <= month for end in self.recovered)


def _whole_or_none(value: object) -> int | None:
    return None if pd.isna(value) else int(value)


def _people(book: Book) -> dict[int, _Person]:
    """The book's people by id, once its two tables are checked."""
    people, periods = book.people, book.disability_periods
    columns = {name: TABLES["people"][name] for name in _PEOPLE}
    spells = TABLES["disability_periods"]
    _check_columns(people, columns, only=False)
    _check_columns(periods, spells, only=False)
    weight = people["weight"]
    _refuse(
        {
            "REPEATED_KEY (people)": people["person_id"].duplicated(),
            "REPEATED_KEY (disability_periods)": periods.duplicated(
                list(KEYS["disability_periods"])
            ),
            "NOT_A_BIRTH_DATE": _no_birth_date(people),
            "BAD_WEIGHT": ~(np.isfinite(weight) & (weight > 0)),
            "UNKNOWN_PERSON": ~periods["person_id"].isin(people["person_id"]),
            **_bad_words(people, columns, WORDS["people"]),
            **_bad_words(periods, spells, WORDS["disability_periods"]),
        }
    )
    started: dict[int, dict[int, int]] = {}
    recovered: dict[int, list[int]] = {}
    for row in periods.itertuples(index=False):
        person_id = int(row.person_id)
        started.setdefault(person_id, {})[int(row.award_month)] = int(
            row.start_month
        )
        if row.ended == "recovery":
            if pd.isna(row.end_month):
                raise JoinedRunError(
                    "RECOVERY_WITHOUT_A_MONTH",
                    "a disability ended by a recovery has no end_month",
                )
            recovered.setdefault(person_id, []).append(int(row.end_month))
    return {
        int(row.person_id): _Person(
            date(row.birth_year, row.birth_month, row.birth_day),
            exact_weight(row.weight),
            _whole_or_none(row.death_month),
            None if pd.isna(row.claim_plan) else row.claim_plan,
            started.get(int(row.person_id), {}),
            tuple(recovered.get(int(row.person_id), ())),
        )
        for row in people[list(_PEOPLE)].itertuples(index=False)
    }


def _checked_row(row: Mapping[str, object]) -> dict[str, object]:
    """A row of ``records`` as Python values, None for a missing cell."""
    row, columns = dict(row), TABLES["records"]
    if row.keys() != columns.keys():
        differing = sorted(map(str, row.keys() ^ columns.keys()))
        raise JoinedRunError(
            "WRONG_COLUMNS", f"not in both: {', '.join(differing)}"
        )
    out: dict[str, object] = {}
    for name, kind in columns.items():
        value = row[name]
        if kind == "text":
            if value not in WORDS["records"][name]:
                raise JoinedRunError(
                    "BAD_WORD", f"{name} isn't one of its words"
                )
            out[name] = str(value)
        elif kind == "Int64" and pd.isna(value):
            out[name] = None
        else:
            out[name] = plain_int(value, name)
    return out


def _known_pay(row: CareerYear | None) -> Fraction | None:
    """The year's pay, or None if it's absent, unknown or partly open."""
    if (
        row is None
        or row.origin is YearOrigin.UNKNOWN
        or row.unresolved_pay != 0
    ):
        return None
    return row.pay


def _pay_by_year(
    career: Mapping[int, CareerYear], birth_date: date, through: int
) -> dict[int, Fraction] | str:
    """An amount for each year from 1951, or ``pay_unknown``."""
    first = cohort_year(birth_date) + _FIRST_PAY_AGE
    pay = {}
    for year in range(_FIRST_PAY_YEAR, through + 1):
        known = Fraction(0) if year < first else _known_pay(career.get(year))
        if known is None:
            return "pay_unknown"
        pay[year] = known
    return pay


def _check_law(law: SSAParameters) -> None:
    """Refuse a law whose formula nobody would use here."""
    if not isinstance(law, SSAParameters):
        raise JoinedRunError("LAW_NOT_BUILT", "law must be SSAParameters")
    if tuple(exact_number(share) for share in law.pia_factors) != _SHARES:
        raise JoinedRunError(
            "LAW_NOT_BUILT", "a full benefit has only 90, 32 and 15 percent"
        )


class CareerRecords:
    """The records that yearly pay gives under one law.

    ``history`` gives covered pay by year and ``insured`` an answer of the
    insured-status rule; either can be a text, the reason of a refusal. **A
    text is true in an** ``if``, so only ``True`` itself counts as insured.
    ``fitted`` are the ids of people paid in 2024 whose made-up past gives
    the file's benefit back.

    A worker has one record. The object remembers to whom it gave one, so ask
    about a person's events in the order in which they happen.
    """

    def __init__(
        self,
        book: Book,
        history: History,
        insured: Callable[[int, InsuredTest, int], bool | str],
        *,
        law: SSAParameters,
        increases: Mapping[int, object],
        fitted: Iterable[int],
    ) -> None:
        _check_law(law)
        self._people = _people(book)
        self._known_through = plain_int(book.known_through, "known_through")
        self._history = history
        self._insured = insured
        self._law = law
        self._increases = increases
        self._fitted = frozenset(plain_int(who, "fitted") for who in fitted)
        if not self._fitted <= self._people.keys():
            raise JoinedRunError(
                "UNKNOWN_PERSON", "somebody in fitted isn't in the book"
            )
        #: The event and month of each person's newest record.
        self._given: dict[int, tuple[str, int]] = {}
        self._touched: dict[str, set[int]] = {rule: set() for rule in _RULES}
        self._refused: dict[tuple[int, str, int], str] = {}

    # The two questions

    def new(
        self, person_id: int, event: str, month: int
    ) -> dict[str, object] | str:
        """The record that starts with this event, or why there is none.

        ``event`` is "claim", "award" or "death", and ``month`` the planned
        month, the award's or the death's. A claim starts in the first month
        from then on, and before a death, throughout which the person is 62
        and in which they're fully insured. If the book ends before there's
        such a month, the answer is ``not_insured``.
        """
        person_id = plain_int(person_id, "person id")
        month = plain_int(month, "month")
        person = self._person(person_id)
        self._check_event(person_id, person, event, month)
        answer = self._new(person_id, person, event, month)
        if isinstance(answer, str):
            self._refused[person_id, event, month] = answer
        else:
            self._given[person_id] = event, month
        return answer

    def january(
        self, row: Mapping[str, object], year: int
    ) -> dict[str, object] | str:
        """The record from January of ``year`` + 1 on, after a year's pay.

        ``row`` is the record in December of ``year``. The amount changes
        only if the new one is at least $1 higher after all increases. A
        survivor's record, a disabled worker's, also after its conversion, and
        an amount of the file without a fitted past stay as they are. So does
        any record after a year without pay, and one that starts later.
        """
        row, year = _checked_row(row), plain_int(year, "year")
        person_id = row["worker_id"]
        person = self._person(person_id)
        if row["kind"] == "survivor":
            return row
        if (
            person.death_month is not None
            and person.death_month <= month_index(year, 12)
        ):
            raise JoinedRunError(
                "AFTER_DEATH", "January is asked about somebody who has died"
            )
        if row["first_month"] // 12 > year:
            return row
        answer = self._january(row, person, year)
        if isinstance(answer, str):
            month = month_index(year + 1, 1)
            self._refused[person_id, "january", month] = answer
        return answer

    # The two tables

    def counts(self) -> pd.DataFrame:
        """Whom each rule touched, a person once for each rule.

        The two rules about amounts that stay count whoever is known to have
        had pay in a year after which the amount stayed.
        """
        return pd.DataFrame(
            {
                "rule": list(self._touched),
                "people": [len(ids) for ids in self._touched.values()],
                "weight": [
                    float(sum(self._people[who].weight for who in ids))
                    for ids in self._touched.values()
                ],
            }
        )

    def refused(self) -> pd.DataFrame:
        """Each question that got a text; January's have the event "january".

        ``month`` is the month that was asked about.
        """
        rows = [
            (*key, reason, float(self._people[key[0]].weight))
            for key, reason in self._refused.items()
        ]
        names = ["person_id", "event", "month", "reason", "weight"]
        return pd.DataFrame(rows, columns=names).astype(
            {"person_id": "int64", "month": "int64", "weight": "float64"}
        )

    # What stops the run

    def _person(self, person_id: int) -> _Person:
        if person_id not in self._people:
            raise JoinedRunError("UNKNOWN_PERSON", "nobody has this id")
        return self._people[person_id]

    def _check_event(
        self, person_id: int, person: _Person, event: str, month: int
    ) -> None:
        if event not in _KINDS:
            raise JoinedRunError("UNKNOWN_EVENT", f"there is no {event!r}")
        if event == "award" and month not in person.started:
            raise JoinedRunError(
                "AWARD_MISSING", "no disability has this award month"
            )
        if event == "death" and month != person.death_month:
            raise JoinedRunError(
                "DEATH_DISAGREES", "the book has another month of death"
            )
        if (
            event != "death"
            and person.death_month is not None
            and month >= person.death_month
        ):
            raise JoinedRunError(
                "AFTER_DEATH", f"the {event} doesn't come before the death"
            )
        if event == "claim" and month > self._known_through:
            raise JoinedRunError(
                "BEYOND_THE_BOOK", "the book doesn't know the claim's month"
            )
        given = self._given.get(person_id)
        if (
            given not in (None, (event, month))
            and not person.has_recovered(month)
            # That award is refused to the person, and doesn't stop the run.
            and (given[0], event) != ("claim", "award")
        ):
            raise JoinedRunError(
                "RECORD_EXISTS",
                f"a {event} of somebody with a record after a {given[0]}",
            )

    def _ask(
        self, person_id: int, test: InsuredTest, month: int
    ) -> bool | str:
        answer = self._insured(person_id, test, month)
        if (
            answer is True
            or answer is False
            or (isinstance(answer, str) and answer)
        ):
            return answer
        raise JoinedRunError(
            "NOT_AN_ANSWER",
            f"insured status is True, False or a text, not {answer!r}",
        )

    def _career(
        self, person_id: int, through: int, claim_year: int
    ) -> dict[int, CareerYear] | str:
        rows = self._history(person_id, through, claim_year=claim_year)
        if isinstance(rows, str) and rows:
            return rows
        if not isinstance(rows, (tuple, list)) or not all(
            isinstance(row, CareerYear) for row in rows
        ):
            raise JoinedRunError(
                "NOT_A_CAREER", "a career is CareerYear rows or a text"
            )
        career = {row.year: row for row in rows}
        if len(career) != len(rows):
            raise JoinedRunError("YEAR_TWICE", "a career has a year twice")
        return career

    # A new record

    def _new(
        self, person_id: int, person: _Person, event: str, month: int
    ) -> dict[str, object] | str:
        if person.has_recovered(month):
            return "ended_disability_period"
        if event == "award" and (
            person.claim_plan == "file"
            or self._given.get(person_id, ("",))[0] == "claim"
        ):
            return "award_after_early_claim"
        if event == "death" and person.claim_plan == "never":
            return "never_claimed_by_70"

        birth_year = cohort_year(person.birth_date)
        dates = {}
        if event == "award":
            dates["disability_year"] = person.started[month] // 12
        elif event == "death":
            dates["death_year"] = month // 12
        # The law's functions don't take births before 1913.
        if (
            birth_year + 62 < _FIRST_ELIGIBILITY_YEAR
            or indexing_year(birth_year, **dates) + 2 < _FIRST_ELIGIBILITY_YEAR
        ):
            return "eligible_before_1983"

        status = "fully"
        first_month = month
        if event == "claim":
            first_month = self._first_insured_month(person_id, person, month)
            if isinstance(first_month, str):
                return first_month
        else:
            answer = self._ask(person_id, InsuredTest.FULLY, month)
            if answer is False and event == "death":
                status = "currently_only"
                answer = self._ask(person_id, InsuredTest.CURRENTLY, month)
            if answer is not True:
                return answer or "not_insured"

        first_year = first_month // 12
        # 20 CFR 404.211(b)(2); 42 U.S.C. 415(b)(2)(B)(ii)(II) for a death.
        through = first_year if event == "death" else first_year - 1
        career = self._career(person_id, through, first_year)
        if isinstance(career, str):
            return career
        pay = _pay_by_year(career, person.birth_date, through)
        if isinstance(pay, str):
            return pay

        index_year = indexing_year(birth_year, **dates)
        basis = RecomputationBasis(
            eligibility_year=index_year + 2,
            indexing_year=index_year,
            computation_years=benefit_computation_years(birth_year, **dates),
            bend_points=eligibility_bend_points(index_year + 2, self._law),
            entitlement_month=year_month(first_month),
        )
        try:
            average = earnings_aime(pay, basis, through, self._law)
        except RecomputationConfigurationUnsupported as error:
            return error.reason.value

        age = first_month - month_reached(person.birth_date, 0)
        early = months_early(age, birth_year, self._law)
        late = months_late(age, birth_year, self._law)
        if event == "claim" and first_month != self._first_month_of_62(
            person, month
        ):
            self._touched[CLAIM_WAITED_FOR_INSURED_STATUS].add(person_id)
        return {
            "worker_id": person_id,
            "basis": "career",
            "kind": _KINDS[event],
            "eligibility_year": basis.eligibility_year,
            "eligibility_dimes": int(
                10 * exact_pia(average, basis.bend_points)
            ),
            "aime": average,
            "first_month": first_month,
            "reduction_months": early if event == "claim" else 0,
            # 20 CFR 404.313(e): credits up to a death without a claim.
            "credit_months": 0 if event == "award" else late,
            "first_disability_month": month if event == "award" else None,
            "insured": status,
        }

    @staticmethod
    def _first_month_of_62(person: _Person, month: int) -> int:
        return max(month, first_full_month(person.birth_date, _AGE_62))

    def _first_insured_month(
        self, person_id: int, person: _Person, month: int
    ) -> int | str:
        """The first month of a claim, or why there is none.

        A quarter of coverage counts from its first day, 20 CFR 404.145, so
        after the first month only the first one of a quarter can differ.
        """
        end = self._known_through + 1
        if person.death_month is not None:
            end = min(end, person.death_month)
        first = self._first_month_of_62(person, month)
        for asked in (first, *range(first - first % 3 + 3, end, 3)):
            if asked >= end:
                break
            if person.has_recovered(asked):
                return "ended_disability_period"
            answer = self._ask(person_id, InsuredTest.FULLY, asked)
            if answer is not False:
                return asked if answer is True else answer
        return "not_insured"

    # A January

    def _january(
        self, row: dict[str, object], person: _Person, year: int
    ) -> dict[str, object] | str:
        person_id, first_month = row["worker_id"], row["first_month"]
        rule = None
        if row["first_disability_month"] is not None:
            rule = DISABLED_KEEP_FIRST_AMOUNT
        elif row["basis"] == "file" and person_id not in self._fitted:
            rule = FILE_AMOUNT_STAYS

        career = self._career(person_id, year, first_month // 12)
        if rule is not None:
            if not isinstance(career, str):
                last = career.get(year)
                if last is not None and last.pay:
                    self._touched[rule].add(person_id)
            return row
        if isinstance(career, str):
            return career
        if _known_pay(career.get(year)) == 0:
            return row
        eligible = row["eligibility_year"]
        if eligible < _FIRST_ELIGIBILITY_YEAR:
            return "eligible_before_1983"
        pay = _pay_by_year(career, person.birth_date, year)
        if isinstance(pay, str):
            return pay

        basis = RecomputationBasis(
            eligibility_year=eligible,
            indexing_year=eligible - 2,
            computation_years=benefit_computation_years(
                cohort_year(person.birth_date)
            ),
            bend_points=eligibility_bend_points(eligible, self._law),
            entitlement_month=year_month(first_month),
        )
        try:
            result = annual_recomputation(
                basis,
                pay,
                year,
                Fraction(row["eligibility_dimes"], 10),
                self._law,
                december_percents(self._increases, eligible, year),
            )
        except RecomputationConfigurationUnsupported as error:
            return error.reason.value
        if not result.decision.applied:
            return row
        return row | {
            "eligibility_dimes": int(10 * result.eligibility_pia_in_force),
            "aime": result.aime,
        }
