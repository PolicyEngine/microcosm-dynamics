"""Insured or not by a count of quarters, and by the full rule if it's close.

The full rule, :func:`~populace_dynamics.track_b.insured_career.
career_insured_status`, takes milliseconds a question. Most answers need only
a count, so this module counts first: once with the fewest quarters that each
year's pay allows, and once with the most. If both counts give the same answer,
that's the answer. Everybody else goes to the rule, and so does everybody of
whom more is known than a birth date and a sex, because the rule may refuse
such people and a count must not hide that. Only an earlier period of
disability can keep somebody from the rule: one that still runs, or one of
which the count can't tell how it began.

An earlier period of disability ends before full retirement age, and here that
age is always today's: ``_fra_date`` in ``insured_status`` knows no other, and
:func:`person_for_rule` passes none on. So a run with another full retirement
age can't use this count for people with an earlier period of disability until
both functions take the age. The count of everybody else doesn't use it.

How the law counts (42 U.S.C. 413(a), 414(a) and (b), 423(c)(1)):

* A year's quarters can be placed anywhere in that year, but not in a quarter
  that hasn't begun by the month asked about.
* Fully insured: a quarter for each year after that in which 21 is reached, or
  after 1950 if that's later, and before that of the month, or that in which 62
  is reached if that's earlier. At least 6, at most 40.
* Currently insured: 6 of the 13 quarters that end with that of the month.
* Insured for disability: fully insured, and 20 of the last 40 quarters.
  Before the quarter in which 31 is reached, half of the quarters since the
  one in which 21 was reached are enough, but at least 6, and 6 of the last 12
  if fewer than 12 have passed.

An age is reached on the day before the birthday. A month is the whole number
12 x year + month - 1, and a quarter 4 x year + 0 to 3.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import fields, replace
from datetime import date, timedelta
from typing import Any, Protocol

import pandas as pd

from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    as_date,
    month_index,
    month_reached,
    person_text,
    plain_int,
)
from populace_dynamics.joined.yearly_table import (
    ROSTER,
    TABLES,
    check_rows,
    check_year,
)
from populace_dynamics.track_b._insured_status_qc import _annual_wage_limit
from populace_dynamics.track_b.gross_benefits import (
    FamilyConfigurationUnsupported,
    InvalidFamilyInput,
)
from populace_dynamics.track_b.insured_career import (
    CareerYear,
    YearOrigin,
    career_insured_status,
    coverage_years,
)
from populace_dynamics.track_b.insured_status import (
    DisabilityPeriod,
    EarningsProvenance,
    InsuredTest,
    Person,
    Sex,
    _fra_date,
    fully_insured_requirement,
)

__all__ = [
    "InsuredQuestion",
    "insured_counts",
    "missed_in",
    "person_for_rule",
    "quarter_bounds",
    "quick_answer",
]

_FIRST_YEAR = 1937
#: From here on a year's pay tells its quarters.
_FIRST_AMOUNT_YEAR = 1978
#: Before it, wages can count by 400 dollars a quarter: 42 U.S.C. 413(c).
_FIRST_COUNTED_YEAR = 1951
#: 413(a)(2) and 411(b): self-employment income that filled a whole year.
_FULL_YEAR_SELF_EMPLOYMENT = 400
_TESTS = (InsuredTest.FULLY, InsuredTest.CURRENTLY, InsuredTest.DISABILITY)

#: What a row says of a person, besides the id.
_ROW = ("birth_year", "birth_month", "birth_day", "sex")

_NOT_OVER = "earlier_period_not_over"
_RULE_UNKNOWN = "period_rule_unknown"
_CONTRADICTS = "career_contradicts_period"

#: What a plain ``Person`` may say; every other field has to be its default.
_PLAIN_FACTS = (
    "birth_date",
    "sex",
    "prior_disability_periods_provenance",
    "prior_disability_periods_convention_id",
    "sspa211_applies",
    "sspa211_provenance",
    "sspa211_convention_id",
)
_UNSAID = tuple(
    (field.name, field.default)
    for field in fields(Person)
    if field.name not in _PLAIN_FACTS
)

Bounds = Mapping[int, tuple[int, int]]


def _check_kind(value: object, kind: type, code: str, needed: str) -> None:
    if not isinstance(value, kind):
        raise JoinedRunError(code, f"{needed}, not {type(value).__name__}")


# --- What each year's pay allows -----------------------------------------


def _amount(amounts: Mapping[int, int], year: int) -> int:
    if year not in amounts:
        raise JoinedRunError(
            "AMOUNT_MISSING",
            f"pay in {year}, but no amount for a quarter of coverage",
        )
    amount = amounts[year]
    try:
        whole = plain_int(amount)
    except JoinedRunError:
        whole = 0
    if whole <= 0:
        raise JoinedRunError(
            "BAD_AMOUNT",
            f"a quarter of {year} costs whole dollars above 0, not {amount!r}",
        )
    return whole


def _row_bounds(row: CareerYear, amounts: Mapping[int, int]) -> tuple:
    if row.origin is YearOrigin.UNKNOWN:
        return 0, 4
    pay = row.pay
    if not pay and not row.unresolved_pay:
        return 0, 0
    if row.year >= _FIRST_AMOUNT_YEAR:
        amount = _amount(amounts, row.year)
        return (
            int(min(4, pay // amount)),
            int(min(4, (pay + row.unresolved_pay) // amount)),
        )
    if row.year >= _FIRST_COUNTED_YEAR and (
        row.self_employment_income >= _FULL_YEAR_SELF_EMPLOYMENT
        or pay >= _annual_wage_limit(row.year)
    ):
        return 4, 4
    return 0, 4  # A year's total doesn't show its quarters.


def _new_bounds(
    career: Iterable[CareerYear],
    amounts: Mapping[int, int],
    known: Bounds,
) -> dict[int, tuple[int, int]]:
    """The bounds of the rows whose years aren't in ``known``."""
    _check_kind(amounts, Mapping, "BAD_AMOUNT", "amounts map years to dollars")
    needed = "a career holds rows of CareerYear"
    _check_kind(career, Iterable, "NOT_A_CAREER", needed)
    bounds, seen = {}, set()
    for row in career:
        _check_kind(row, CareerYear, "NOT_A_CAREER", needed)
        if row.year in seen:
            raise JoinedRunError("YEAR_TWICE", f"two rows for {row.year}")
        seen.add(row.year)
        if row.year not in known:
            bounds[row.year] = _row_bounds(row, amounts)
    return bounds


def quarter_bounds(
    career: Iterable[CareerYear], amounts: Mapping[int, int]
) -> dict[int, tuple[int, int]]:
    """The fewest and the most quarters of coverage that each row allows.

    ``amounts`` maps a year to what a quarter costs, in whole dollars.
    """
    return _new_bounds(career, amounts, {})


# --- The count -----------------------------------------------------------


def _enough(
    bounds: Bounds, first: int, last: int, needed: int
) -> tuple[bool, bool]:
    """Whether ``first`` to ``last`` hold enough, with the fewest and most.

    A window that holds only a part of a year counts no more of that year's
    quarters than the part is long. Years without bounds are before the first
    row, so nobody has quarters there.
    """
    fewest = most = 0
    for year in range(first // 4, last // 4 + 1):
        low, high = bounds.get(year, (0, 0))
        part = min(last, 4 * year + 3) - max(first, 4 * year) + 1
        fewest += min(low, part)
        most += min(high, part)
    return fewest >= needed, most >= needed


def _fully(bounds: Bounds, born: date, month: int) -> tuple[bool, bool]:
    after = max(_FIRST_COUNTED_YEAR - 1, month_reached(born, 12 * 21) // 12)
    before = min(month // 12, month_reached(born, 12 * 62) // 12)
    needed = min(40, max(6, before - after - 1))
    return _enough(bounds, 4 * min(bounds), month // 3, needed)


def _is_young(born: date, month: int) -> bool:
    """Whether the quarter of 31 is still to come."""
    return month // 3 < month_reached(born, 12 * 31) // 3


def _young_way(bounds: Bounds, born: date, month: int) -> tuple[bool, bool]:
    last = month // 3
    first = month_reached(born, 12 * 21) // 3 + 1
    passed = last - first + 1
    if passed < 12:
        return _enough(bounds, last - 11, last, 6)
    return _enough(bounds, first, last, max(6, passed // 2))


def _recent(bounds: Bounds, month: int) -> tuple[bool, bool]:
    return _enough(bounds, month // 3 - 39, month // 3, 20)


def _count(
    bounds: Bounds, born: date, test: InsuredTest, month: int
) -> tuple[bool, bool]:
    """Insured with the fewest, and with the most quarters?"""
    if test is InsuredTest.CURRENTLY:
        return _enough(bounds, month // 3 - 12, month // 3, 6)
    fully = _fully(bounds, born, month)
    if test is InsuredTest.FULLY:
        return fully
    ways = [_recent(bounds, month)]
    if _is_young(born, month):
        ways.append(_young_way(bounds, born, month))
    return tuple(
        fully[end] and any(way[end] for way in ways) for end in (0, 1)
    )


def _countable(born: date, month: int) -> bool:
    """False where the law or the rule reads early pay in ways of its own."""
    return born.year >= _FIRST_YEAR and month >= 12 * _FIRST_AMOUNT_YEAR


def _without_birth_year(bounds: Bounds, born: date) -> Bounds:
    """No sure quarters in a year of birth before 1978: the rule has none."""
    if born.year >= _FIRST_AMOUNT_YEAR or not bounds[born.year][0]:
        return bounds
    return {**bounds, born.year: (0, bounds[born.year][1])}


def _may_count_by_dollars(bounds: Bounds, born: date) -> bool:
    """Whether there may be wages before 1951, which can count by dollars.

    Then even the most quarters of each year don't show that somebody isn't
    fully insured.
    """
    return born.year < _FIRST_COUNTED_YEAR and any(
        most
        for year, (_, most) in bounds.items()
        if year < _FIRST_COUNTED_YEAR
    )


def _is_plain(person: Person) -> bool:
    """Whether the person is no more than a birth date and a sex."""
    return (
        person.sspa211_applies is False
        and person.prior_disability_periods_provenance
        is not EarningsProvenance.UNKNOWN
        and all(getattr(person, name) == unsaid for name, unsaid in _UNSAID)
    )


def _check_test(test: object) -> None:
    if not any(test is one for one in _TESTS):
        raise JoinedRunError(
            "NOT_A_TEST", "ask FULLY, CURRENTLY or DISABILITY, one at a time"
        )


def _check_month(born: date, month: object) -> int:
    month = plain_int(month, "month index")
    as_date(month)
    if month < month_index(born.year, born.month):
        raise JoinedRunError("NOT_A_MONTH", "the month is before the birth")
    return month


def _whole_bounds(bounds: Bounds) -> dict[int, tuple[int, int]]:
    """The bounds in Python's whole numbers: NumPy's narrow ones overflow."""
    _check_kind(bounds, Mapping, "BAD_BOUNDS", "bounds map years to quarters")
    whole = {}
    for year, pair in bounds.items():
        try:
            fewest, most = map(plain_int, pair)
        except (TypeError, ValueError):
            fewest, most = 1, 0
        if not 0 <= fewest <= most <= 4:
            raise JoinedRunError(
                "BAD_BOUNDS",
                "a year has a fewest and a most of 0 to 4 whole quarters",
            )
        whole[plain_int(year, "year")] = fewest, most
    return whole


def _check_years(bounds: Bounds, born: date, month: int) -> None:
    wanted = range(max(_FIRST_YEAR, born.year), month // 12 + 1)
    missing = [str(year) for year in wanted if year not in bounds]
    if missing:
        raise JoinedRunError(
            "YEAR_MISSING", f"a career has no row for {', '.join(missing)}"
        )
    if min(bounds, default=born.year) < born.year:
        raise JoinedRunError(
            "ROW_BEFORE_BIRTH", "a career has a row before the year of birth"
        )


def quick_answer(
    bounds: Bounds, person: Person, test: InsuredTest, month: int
) -> str:
    """Say "yes" or "no" if the rule can't differ, otherwise "ask".

    ``bounds`` are those of :func:`quarter_bounds` for every year from birth,
    or 1937 if later, up to that of ``month``.
    """
    _check_test(test)
    _check_kind(person, Person, "NOT_A_PERSON", "the rule asks for a Person")
    month = _check_month(person.birth_date, month)
    bounds = _whole_bounds(bounds)
    _check_years(bounds, person.birth_date, month)
    return _quick(bounds, person, test, month)


def _quick(
    bounds: Bounds, person: Person, test: InsuredTest, month: int
) -> str:
    """:func:`quick_answer` for what has been checked."""
    born = person.birth_date
    if not _is_plain(person) or not _countable(born, month):
        return "ask"
    bounds = _without_birth_year(bounds, born)
    fewest, most = _count(bounds, born, test, month)
    if (
        test is not InsuredTest.CURRENTLY
        and not (fewest and test is InsuredTest.FULLY)
        and _may_count_by_dollars(bounds, born)
    ):
        return "ask"
    if fewest:
        return "yes"
    return "ask" if most else "no"


# --- The rule's person ---------------------------------------------------


def _period(start: int, end: int, born: date, sex: Sex) -> DisabilityPeriod:
    """The period of somebody whose disability ceased in ``end``.

    42 U.S.C. 416(i)(2)(D) ends it with the month before the earlier of the
    termination month, the third after the disability ceased (423(a)(1)), and
    the month of full retirement age.
    """
    full_age = _fra_date(Person(born, sex)).replace(day=1)
    after = min(as_date(end + 3), full_age)
    return DisabilityPeriod(as_date(start), after - timedelta(days=1))


def _check_periods(people: set[str], periods: pd.DataFrame) -> None:
    check_rows("disability_periods", periods)
    if len(people | {*map(person_text, periods["person_id"])}) > 1:
        raise JoinedRunError(
            "ANOTHER_PERSON", "the periods aren't all of this person"
        )
    if (periods["ended"] != "recovery").any() or periods[
        "end_month"
    ].isna().any():
        raise JoinedRunError(
            "NOT_A_RECOVERY", "only a period that ended in a recovery is over"
        )
    if (periods["end_month"] < periods["start_month"]).any():
        raise JoinedRunError(
            "NOT_A_PERIOD", "a disability ceased before it began"
        )


def person_for_rule(
    row: Any,
    periods: pd.DataFrame,
    *,
    everybody_may_work: bool,
    nobody_is_blind: bool,
) -> Person:
    """The person that the rule asks for.

    ``row`` has the attributes ``birth_year``, ``birth_month``, ``birth_day``
    and ``sex``. ``periods`` are this person's rows of ``disability_periods``
    that ended in a recovery. If ``row`` has a ``person_id`` as well, it has to
    be theirs.

    With ``everybody_may_work``, 42 U.S.C. 414(c), on workers without a number,
    applies to nobody. Without it that stays unknown, and the rule refuses. The
    rule takes silence for "not blind", so ``nobody_is_blind`` has to be true.
    ``special_insured`` stays false here: it needs the career, so
    :class:`InsuredQuestion` works it out.
    """
    if nobody_is_blind is not True:
        raise JoinedRunError(
            "BLINDNESS_NOT_STATED",
            "the rule takes silence for not blind, so say nobody_is_blind",
        )
    if not isinstance(everybody_may_work, bool):
        raise JoinedRunError(
            "RIGHT_TO_WORK_NOT_STATED", "everybody_may_work is true or false"
        )
    _check_kind(periods, pd.DataFrame, "NOT_A_TABLE", "periods are a table")
    missing = [name for name in _ROW if not hasattr(row, name)]
    if missing:
        raise JoinedRunError(
            "WRONG_COLUMNS", f"a person's row has no {', '.join(missing)}"
        )
    try:
        sex = Sex(row.sex)
    except ValueError:
        raise JoinedRunError("BAD_WORD", "sex is female or male") from None
    born = as_date(month_index(row.birth_year, row.birth_month), row.birth_day)
    people = (
        {person_text(row.person_id)} if hasattr(row, "person_id") else set()
    )
    spans = ()
    # Most people have none, and the full check of a table takes longer.
    if len(periods) or {*periods} != {*TABLES["disability_periods"]}:
        _check_periods(people, periods)
        spans = periods[["start_month", "end_month"]].itertuples(
            index=False, name=None
        )
    filled = EarningsProvenance.CONVENTION_FILLED
    facts = {}
    if everybody_may_work:
        facts = {
            "sspa211_applies": False,
            "sspa211_provenance": filled,
            "sspa211_convention_id": "everybody_may_work",
        }
    try:
        return Person(
            birth_date=born,
            sex=sex,
            prior_disability_periods=tuple(
                _period(int(start), int(end), born, sex)
                for start, end in spans
            ),
            prior_disability_periods_provenance=filled,
            prior_disability_periods_convention_id=(
                "began_five_months_before_award"
                if len(periods)
                else "no_earlier_period_known"
            ),
            **facts,
        )
    except InvalidFamilyInput as error:
        # Before birth, from full retirement age on, or two that overlap.
        raise JoinedRunError("NOT_A_PERIOD", str(error)) from None


# --- One person after the other ------------------------------------------


class _Careers(Protocol):
    def career(
        self, person_id: int, through: int
    ) -> tuple[CareerYear, ...]: ...


def _with_their_ways(
    periods: Iterable[DisabilityPeriod], born: date, bounds: Bounds
) -> tuple[DisabilityPeriod, ...] | None:
    """The periods, marked if only the way before 31 was open at their start.

    None if the count can't tell that for one of them.
    """
    marked = []
    for period in periods:
        start = month_index(period.start.year, period.start.month)
        if period.special_insured or not _is_young(born, start):
            marked.append(period)
            continue
        if not _countable(born, start) or _may_count_by_dollars(bounds, born):
            return None
        bounds = _without_birth_year(bounds, born)
        fully, recent = _fully(bounds, born, start), _recent(bounds, start)
        if fully[0] and recent[0]:
            marked.append(period)
            continue
        # An earlier period is left out of the 40 quarters if that helps, and
        # the count doesn't know that.
        if marked or (fully[1] and recent[1]):
            return None
        young = _young_way(bounds, born, start)
        only = fully[0] and young[0]
        if not only and fully[1] and young[1]:
            return None
        marked.append(replace(period, special_insured=only))
    return tuple(marked)


def _check_facts(person: Person, month: date) -> None:
    """Raise the rule's own error if the person can't be asked at all."""
    try:
        fully_insured_requirement(person, month)
    except FamilyConfigurationUnsupported:
        pass


class InsuredQuestion:
    """Asks for one person after the other whether they're insured.

    ``careers`` has a method ``career(person_id, through)`` that gives a
    ``CareerYear`` for every year from birth, or 1937 if later, to the year
    ``through``. ``persons`` maps an id to its ``Person``, and each answer goes
    by the one that's there at that time. The ids are checked here, at the
    start. ``amounts`` maps a year to what a quarter costs; the published
    amounts can't be others. They're copied.

    ``tally`` counts the answers by where they came from ("count", "rule", or
    "neither" for somebody who couldn't be asked), test and answer.

    Bounds of years before the one that is asked about are kept, so a closed
    year mustn't change: the count wouldn't see it. The rule is asked about the
    whole career once more, and ``CAREER_CHANGED`` is raised if that has other
    years or bounds than the count.
    """

    def __init__(
        self,
        careers: _Careers,
        persons: Mapping[int, Person],
        amounts: Mapping[int, int],
    ):
        if not callable(getattr(careers, "career", None)):
            raise JoinedRunError(
                "NOT_A_CAREER", "careers have a method career(id, through)"
            )
        needed = "persons map ids to a Person"
        _check_kind(persons, Mapping, "NOT_A_PERSON", needed)
        for person_id in persons:
            person_text(person_id)  # True equals 1, so it would pass for it.
        needed = "amounts map years to dollars"
        _check_kind(amounts, Mapping, "BAD_AMOUNT", needed)
        try:
            amounts = {
                plain_int(year, "year"): plain_int(amount, "an amount")
                for year, amount in amounts.items()
            }
            # Asks for no year's quarters, only whether the rule takes these.
            coverage_years(
                Person(date(2000, 1, 1)),
                (),
                date(2000, 1, 1),
                quarter_amounts=amounts,
            )
        except ValueError as error:
            raise JoinedRunError("BAD_AMOUNT", str(error)) from None
        self._careers = careers
        self._persons = persons
        self._amounts = amounts
        self._closed: dict[int, dict[int, tuple[int, int]]] = {}
        self.tally: Counter[tuple[str, str, str]] = Counter()

    def insured(
        self, person_id: int, test: InsuredTest, month: int
    ) -> bool | str:
        """True, false, or a text that says why there's no answer.

        **A text is true in an** ``if``, so compare with ``is True``. It's the
        rule's own reason, or one of these: ``earlier_period_not_over`` if a
        period of disability still runs in ``month``; ``period_rule_unknown``
        if the count can't tell by which way a period before 31 began; and
        ``career_contradicts_period`` if the career can't have supported the
        current period that the person states. A period that begins after
        ``month`` is left out.

        The rule takes an earlier period if the career could have supported it
        for a blind person, who needs only to be fully insured. Otherwise it
        gives a reason of its own.
        """
        _check_test(test)
        person_id, person = self._listed(person_id)
        month = _check_month(person.birth_date, month)
        source, answer = self._answer(person_id, person, test, month)
        word = {True: "yes", False: "no"}.get(answer, answer)
        self.tally[source, test.value, word] += 1
        return answer

    def _listed(self, person_id: object) -> tuple[int, Person]:
        """The id as a plain whole number, and the person it stands for."""
        person_id = int(person_text(person_id))
        if person_id not in self._persons:
            raise JoinedRunError(
                "PERSON_NOT_LISTED", "a question about somebody not listed"
            )
        person = self._persons[person_id]
        _check_kind(person, Person, "NOT_A_PERSON", "persons hold a Person")
        return person_id, person

    def _answer(
        self, person_id: int, person: Person, test: InsuredTest, month: int
    ) -> tuple[str, bool | str]:
        bounds = self._bounds(person_id, person.birth_date, month)
        if person.prior_disability_periods:
            begun = tuple(
                period
                for period in person.prior_disability_periods
                if period.start <= as_date(month)
            )
            if any(period.end >= as_date(month) for period in begun):
                return "neither", _NOT_OVER
            begun = _with_their_ways(begun, person.birth_date, bounds)
            if begun is None:
                return "neither", _RULE_UNKNOWN
            person = replace(person, prior_disability_periods=begun)
        quick = _quick(bounds, person, test, month)
        if quick != "ask":
            return "count", quick == "yes"
        return "rule", self._ask(person_id, person, test, month, bounds)

    def _bounds(self, person_id: int, born: date, month: int) -> Bounds:
        """The bounds up to the month's year, perhaps of later ones too."""
        year = month // 12
        closed = self._closed.get(person_id, {})
        if year in closed:
            _check_years(closed, born, month)
            return closed
        bounds = closed | _new_bounds(
            self._careers.career(person_id, year), self._amounts, closed
        )
        _check_years(bounds, born, month)
        self._closed[person_id] = {
            y: pair for y, pair in bounds.items() if y < year or y in closed
        }
        return bounds

    def _ask(
        self,
        person_id: int,
        person: Person,
        test: InsuredTest,
        month: int,
        counted: Bounds,
    ) -> bool | str:
        at, year = as_date(month), month // 12
        career = self._careers.career(person_id, year)
        _check_kind(career, Iterable, "NOT_A_CAREER", "a career holds rows")
        career = tuple(career)
        asked, counted = (
            {y: pair for y, pair in bounds.items() if y <= year}
            for bounds in (quarter_bounds(career, self._amounts), counted)
        )
        if asked != counted:
            raise JoinedRunError(
                "CAREER_CHANGED",
                "the rule would get another career than the count had",
            )
        try:
            status = career_insured_status(
                person_text(person_id),
                1,
                person,
                career,
                at,
                tests=(test,),
                quarter_amounts=self._amounts,
            )
        except InvalidFamilyInput:
            _check_facts(person, at)
            return _CONTRADICTS
        outcome = status.outcomes[test]
        if not outcome.supported:
            return outcome.unsupported.reason.value
        return getattr(outcome.result, test.value).insured


# --- Many people ---------------------------------------------------------

_NO_QUESTION = ("NOT_A_QUESTION", "ask an InsuredQuestion")


def _is_another(person: Person, row: Any) -> bool:
    """Whether a roster's row has another birth date or sex than the person."""
    born = date(row.birth_year, row.birth_month, row.birth_day)
    return born != person.birth_date or (
        person.sex is not None and person.sex.value != row.sex
    )


def insured_counts(
    question: InsuredQuestion, roster: pd.DataFrame, test: InsuredTest
) -> pd.DataFrame:
    """How many people are insured on 31 December of the roster's year.

    A row for each ``year``, ``sex``, ``age`` and ``answer`` (yes, no,
    refused) that occurs, with ``people`` and ``weight``. Whoever is
    ``di_entitled`` is left out, everybody else is in one row. The roster has
    to give the birth dates and sexes of the persons that ``question`` has.
    """
    _check_test(test)
    _check_kind(question, InsuredQuestion, *_NO_QUESTION)
    _check_kind(roster, pd.DataFrame, "NOT_A_TABLE", "a roster is a table")
    groups = [
        name for name, columns in ROSTER.items() if columns.keys() <= {*roster}
    ]
    if not {"core", "disability"} <= {*groups}:
        raise JoinedRunError(
            "GROUP_MISSING", "the counts need the groups core and disability"
        )
    year = roster["year"].iloc[0] if len(roster) else 1
    check_year(roster, year, groups=groups)
    asked = roster.loc[~roster["di_entitled"], [*ROSTER["core"]]]
    others = sum(
        _is_another(question._listed(row.person_id)[1], row)
        for row in asked.itertuples(index=False)
    )
    if others:
        raise JoinedRunError(
            "ANOTHER_PERSON",
            "the listed person has another birth date or sex in "
            f"{others} row(s)",
        )
    december = month_index(year, 12)
    words = {True: "yes", False: "no"}
    answers = [
        words.get(question.insured(person_id, test, december), "refused")
        for person_id in asked["person_id"]
    ]
    key = ["year", "sex", "age", "answer"]
    counts = (
        asked.assign(answer=pd.Series(answers, asked.index, dtype="object"))
        .groupby(key, as_index=False)
        .agg(people=("person_id", "size"), weight=("weight", "sum"))
    )
    return counts.astype(
        {
            "year": "int64",
            "sex": "object",
            "age": "int64",
            "answer": "object",
            "people": "int64",
            "weight": "float64",
        }
    )


def missed_in(
    question: InsuredQuestion, people: Iterable[int], year: int
) -> pd.DataFrame:
    """Whom the convention ``insured_in_december_before`` misses in ``year``.

    A run asks about an award of ``year`` in the December before, because the
    pay of ``year`` isn't drawn yet. This asks again once it is, and names
    those of ``people``, a list of ids, who weren't insured for disability in
    December but are in January, April, July or October. ``first_month`` is
    the first of these months with a yes. Somebody without an answer in
    December isn't here, nor is anybody born in ``year``: a year holds four
    quarters, and it takes six.
    """
    test = InsuredTest.DISABILITY
    december = month_index(year, 1) - 1
    _check_kind(question, InsuredQuestion, *_NO_QUESTION)
    _check_kind(people, Iterable, "NOT_A_LIST", "people is a list of ids")
    ids = [plain_int(person_id, "person id") for person_id in people]
    if len(set(ids)) < len(ids):
        raise JoinedRunError("REPEATED_PERSON", "somebody is listed twice")
    rows = []
    for person_id in sorted(ids):
        if question._listed(person_id)[1].birth_date.year == year:
            continue
        if question.insured(person_id, test, december) is not False:
            continue
        for month in range(december + 1, december + 13, 3):
            if question.insured(person_id, test, month) is True:
                rows.append((person_id, month))
                break
    return pd.DataFrame(rows, columns=["person_id", "first_month"]).astype(
        "int64"
    )
