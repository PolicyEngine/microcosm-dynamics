"""Open an earnings record for each immigrant and newborn of a projection.

Implement ``docs/design/open_population.md`` §6.1 under decision 4 (§10).
Years before entry are unknown or, for a labelled sensitivity only, zero
under a named assumption. The insured-status rule
(``track_b/insured_status.py``) answers from the record or refuses by name,
``compare`` counts whom each of the two ways settles, and ``domains`` gives a
month's answers for the people whom ``engine/entrant_domains.py`` excludes.
An answer of ``insured`` admits nobody to the disability model: until the
owner of a run changes who is excluded, entrants get no award.

The zero assumption covers pay before entry and nothing else. The day of
birth, earlier periods of disability, statutory blindness, and when a
noncitizen got a Social Security number stay unknown wherever the caller
doesn't know them. This module fits no law, holds no quarter-of-coverage
amounts and makes no claim about a population.

Quarters are credited for the year as a whole. For a decision within a year,
give only the pay that's known on that day.

A roster is refused if a column is there twice, or if anybody's ID isn't a
whole number: the entrant domains cut IDs to integers, so 1.9 would pass for
person 1, an entrant's or an incumbent's alike. An entrant's ID has to be
nobody else's. Whatever else goes by person needs whole IDs too, because
``True`` finds person 1 in a dict. A birth whose row names another entry year
than the birth year, or another citizenship than by birth, is refused, because
one of the two is wrong and nothing says which. So is an immigrant who enters
before birth. ``domains`` refuses these rows as ``entrants_from_roster`` does,
but takes a row that leaves such a fact open.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from fractions import Fraction
from functools import partial
from numbers import Real
from types import MappingProxyType
from typing import Any

import numpy as np
import pandas as pd

from populace_dynamics.engine.entrant_domains import (
    entrant_mask,
    excluded_claiming_ids,
    excluded_disability_ids,
)
from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_BIRTH,
    ENTRY_KIND_COLUMN,
    ENTRY_KIND_IMMIGRANT,
)
from populace_dynamics.open_population.errors import OpenPopulationError
from populace_dynamics.track_b.gross_benefits import InvalidFamilyInput
from populace_dynamics.track_b.insured_status import (
    CoverageYear,
    DisabilityPeriod,
    EarningsProvenance,
    InsuredOutcome,
    InsuredTest,
    Person,
    evaluate_insured_status,
    insured_status,
)

__all__ = [
    "CITIZENSHIPS",
    "CONVENTIONS",
    "ENTRANT_KINDS",
    "Answer",
    "Comparison",
    "Entrant",
    "EntrantHistoryRefused",
    "ask",
    "compare",
    "dates_in",
    "domains",
    "entrants_from_roster",
    "open_record",
]

ENTRANT_KINDS = (ENTRY_KIND_IMMIGRANT, ENTRY_KIND_BIRTH)

CITIZEN_BY_BIRTH = "citizen_by_birth"
NATURALIZED = "naturalized"
NOT_A_CITIZEN = "not_a_citizen"
CITIZENSHIPS = (CITIZEN_BY_BIRTH, NATURALIZED, NOT_A_CITIZEN)

#: The two readings of the years before entry (decision 4).
UNKNOWN, ZERO = "unknown", "zero"
CONVENTIONS = (UNKNOWN, ZERO)

INSURED, NOT_INSURED, REFUSED = "insured", "not_insured", "refused"
SETTLED, NOT_ASKED = "settled", "not_asked"
EXCLUDED = "excluded"

#: This module's own reasons, beside those of the insured-status rule.
BIRTH_DATE_UNKNOWN = "birth_date_unknown"
BLINDNESS_UNKNOWN = "statutory_blindness_unknown"

#: The rule asks for no year before 1937, when covered work began.
_FIRST_YEAR = 1937
_UNKNOWN_YEAR = CoverageYear(EarningsProvenance.UNKNOWN)

_ROSTER_COLUMNS = (
    "person_id",
    "weight",
    ENTRY_KIND_COLUMN,
    "entry_year",
    "birth_year",
    "citizenship",
)


class EntrantHistoryRefused(OpenPopulationError):
    """Refuse an entrant, a roster row or a question that can't be right."""

    code = "ENTRANT_HISTORY_REFUSED"


def _need(held: bool, message: str) -> None:
    if not held:
        raise EntrantHistoryRefused(message)


def _number(value: Any) -> bool:
    """Whether this is a real number, and no true/false value or duration."""
    if isinstance(value, np.generic):
        # NumPy registers durations as integers too, so go by the kind.
        return value.dtype.kind in "iuf"
    return isinstance(value, (Real, Decimal)) and not isinstance(value, bool)


def _whole(value: Any, name: str) -> int:
    """Return a built-in int, because the rule takes no NumPy number."""
    try:
        exact = _number(value) and int(value) == value
    except (ValueError, OverflowError):
        exact = False
    _need(exact, f"{name} must be a whole number, not {value!r}")
    return int(value)


def _weight(value: Any, who: str) -> Fraction:
    """Return an exact weight, reading a float by its shortest decimal."""
    weight = None
    if _number(value):
        try:
            weight = (
                value
                if type(value) is Fraction
                else Fraction(repr(float(value)))
            )
        except (ValueError, OverflowError):
            pass
    _need(
        weight is not None and weight >= 0,
        f"{who}: weight must be finite and not negative, not {value!r}",
    )
    return weight


def _dates(value: Any, who: str, name: str) -> tuple[date, ...]:
    """Return each date once, earliest first."""
    listed = isinstance(value, (tuple, list, set, frozenset))
    _need(
        listed and all(type(day) is date for day in value),
        f"{who}: {name} must be a collection of datetime.date",
    )
    return tuple(sorted(set(value)))


def _check_test(test: Any) -> None:
    _need(
        isinstance(test, InsuredTest),
        f"{test!r} is no InsuredTest",
    )
    _need(
        test is not InsuredTest.ALL,
        "ask each test on its own: in InsuredTest.ALL one refusal hides the "
        "rest",
    )


def _check_facts(
    who: str,
    entry_kind: str,
    born: int | None,
    entry_year: int | None,
    citizenship: Any,
) -> None:
    """Refuse facts that can't all be true. ``None`` is unknown.

    The constructor and both functions that read a roster go through here.
    """
    _need(
        citizenship is None
        or isinstance(citizenship, str)
        and citizenship in CITIZENSHIPS,
        f"{who}: citizenship {citizenship!r} is none of {CITIZENSHIPS}",
    )
    dated = born is not None and entry_year is not None
    _need(not dated or entry_year >= born, f"{who}: entry before birth")
    if entry_kind == ENTRY_KIND_BIRTH:
        _need(
            not dated or entry_year == born,
            f"{who}: a birth enters in its birth year",
        )
        _need(
            citizenship is None or citizenship == CITIZEN_BY_BIRTH,
            f"{who}: a birth has the citizenship {citizenship!r}",
        )


def _check_zero_id(zero_id: Any) -> None:
    _need(
        zero_id is None or type(zero_id) is str and bool(zero_id.strip()),
        f"zero_id must name the zero assumption, not {zero_id!r}",
    )


@dataclass(frozen=True)
class Entrant:
    """One immigrant or newborn. ``None`` means unknown.

    ``entry_year`` is the projection's, not the survey's. ``birth_dates``
    holds every date that is still possible, all in one year. A birth enters
    in that year and has no citizenship but that by birth. ``blind`` is
    blindness as the law defines it. ``pay`` starts in the entry year, and a
    year missing from it is unknown. A year in which some quarters are sure
    and another is only possible is unknown here too. ``insured_career.py``
    asks such a year twice. Whoever needs that for an entrant gives two of
    them, with the fewest and the most quarters, and takes an answer that both
    share. Projected pay counts as ``OBSERVED``, so the caller records which
    years those are. A projection gives ``qc_count`` by its own quarter
    amounts, because the rule holds amounts only to 2027. ``months`` maps each
    test to the first days of all months that need it. Fix them before asking:
    whoever is refused in one of them isn't settled.
    """

    person_id: int
    weight: Fraction
    entry_kind: str
    entry_year: int
    birth_dates: tuple[date, ...]
    citizenship: str | None
    disability_periods: tuple[DisabilityPeriod, ...] | None
    blind: bool | None
    pay: Mapping[int, CoverageYear]
    months: Mapping[InsuredTest, tuple[date, ...]]

    def __post_init__(self) -> None:
        for name in ("person_id", "entry_year"):
            value = getattr(self, name)
            _need(type(value) is int, f"{name} must be an int, not {value!r}")
        who = f"person {self.person_id}"
        weight = _weight(self.weight, who)
        _need(
            isinstance(self.entry_kind, str)
            and self.entry_kind in ENTRANT_KINDS,
            f"{who}: entry_kind {self.entry_kind!r} is none of "
            f"{ENTRANT_KINDS}",
        )
        _need(
            self.blind is None or type(self.blind) is bool,
            f"{who}: blind must be True, False or None",
        )
        births = self._birth_dates(who)
        _check_facts(
            who,
            self.entry_kind,
            births[0].year,
            self.entry_year,
            self.citizenship,
        )
        pay = self._pay(who)
        months = self._months(who, births[-1])
        first = min(day for days in months.values() for day in days)
        periods = self._periods(who, first)
        for name, value in (
            ("weight", weight),
            ("birth_dates", births),
            ("disability_periods", periods),
            ("pay", MappingProxyType(pay)),
            ("months", MappingProxyType(months)),
        ):
            object.__setattr__(self, name, value)

    def _birth_dates(self, who: str) -> tuple[date, ...]:
        births = _dates(self.birth_dates, who, "a birth date")
        _need(bool(births), f"{who}: at least one birth date is needed")
        born = births[0].year
        _need(
            births[-1].year == born,
            f"{who}: birth dates in two years, {born} and {births[-1].year}",
        )
        return births

    def _pay(self, who: str) -> dict[int, CoverageYear]:
        pay = {} if self.pay is None else self.pay
        _need(
            isinstance(pay, Mapping)
            and all(
                type(year) is int and type(row) is CoverageYear
                for year, row in pay.items()
            ),
            f"{who}: pay must map each year to a CoverageYear",
        )
        _need(
            all(year >= self.entry_year for year in pay),
            f"{who}: pay before entry in {self.entry_year}",
        )
        return dict(pay)

    def _months(
        self, who: str, latest_birth: date
    ) -> dict[InsuredTest, tuple[date, ...]]:
        _need(
            isinstance(self.months, Mapping),
            f"{who}: months must map each test to its months",
        )
        months = {}
        for test, days in self.months.items():
            _check_test(test)
            months[test] = _dates(days, who, "a month")
        needed = [day for days in months.values() for day in days]
        _need(bool(needed), f"{who}: no month in any test")
        for day in needed:
            _need(day.day == 1, f"{who}: {day} is no first day of a month")
            _need(day.year >= self.entry_year, f"{who}: {day} is before entry")
            _need(
                day >= latest_birth.replace(day=1),
                f"{who}: {day} is before the month of a possible birth",
            )
        return months

    def _periods(
        self, who: str, first: date
    ) -> tuple[DisabilityPeriod, ...] | None:
        if self.disability_periods is None:
            return None
        _need(
            isinstance(self.disability_periods, (tuple, list))
            and all(
                type(period) is DisabilityPeriod
                for period in self.disability_periods
            ),
            f"{who}: disability_periods must hold DisabilityPeriod only",
        )
        for period in self.disability_periods:
            _need(
                period.end < first,
                f"{who}: the disability period from {period.start} hasn't "
                f"ended before {first}, the first needed month",
            )
        return tuple(self.disability_periods)


@dataclass(frozen=True)
class Answer:
    """A state, the reason for a refusal, and each outcome of the rule."""

    state: str
    reason: str | None
    outcomes: tuple[InsuredOutcome, ...]


@dataclass(frozen=True)
class Comparison:
    """Answers with the years before entry unknown, and with them zero.

    ``answers`` has a row for each person, test, month and convention,
    ``people`` one for each person and test, and ``counts`` the people and
    their weight by entry kind, test and what both ways gave. Published
    results take ``unknown``; ``zero_id`` names what ``zero`` assumes.
    """

    zero_id: str
    answers: pd.DataFrame
    people: pd.DataFrame
    counts: pd.DataFrame


def dates_in(year: int) -> tuple[date, ...]:
    """Return the first and second day of each month.

    They stand for every birthday in ``year``. An age is attained the day
    before the birthday (20 CFR 404.2(c)(4)), so somebody born on the 1st
    attains it a month earlier than anybody else born in that month, and the
    rule goes by months.
    """
    return tuple(
        date(year, month, day) for month in range(1, 13) for day in (1, 2)
    )


def entrants_from_roster(
    frame: pd.DataFrame,
    *,
    pay: Mapping[int, Mapping[int, CoverageYear]],
    months: Mapping[int, Mapping[InsuredTest, Collection[date]]],
    birth_dates: Mapping[int, Collection[date]],
) -> tuple[Entrant, ...]:
    """Read the immigrants and births of a roster year or a joined schedule.

    The three dicts go by person, with whole IDs like the roster's. Without
    dates, every day of the row's ``birth_year`` is possible; without pay,
    every year from entry on is unknown. A birth enters in its birth year,
    which an empty ``entry_year`` leaves to this module, as a citizen without
    an earlier disability. An immigrant's ``citizenship`` is that column's,
    where the roster has it: the donor's survey code isn't read. What no
    column says stays unknown.
    """
    rows = _entrants_in(frame)
    pay, months, birth_dates = (
        _by_person(name, given, rows)
        for name, given in (
            ("pay", pay),
            ("months", months),
            ("birth_dates", birth_dates),
        )
    )
    entrants = [
        _entrant(
            person,
            row,
            pay=pay.get(person, {}),
            months=months.get(person, {}),
            birth_dates=birth_dates.get(person),
        )
        for person, row in rows.items()
    ]
    return tuple(sorted(entrants, key=lambda entrant: entrant.person_id))


def _by_person(
    name: str, given: Any, known: Collection[int]
) -> dict[int, Any]:
    """Read a dict whose keys pass the check of the roster's own IDs."""
    _need(
        isinstance(given, Mapping),
        f"{name} must map each person's ID to a value",
    )
    held = {
        _whole(person, f"{name}: a person"): value
        for person, value in given.items()
    }
    # Decimal(1) and np.longdouble(1) are two keys and one person.
    _need(len(held) == len(given), f"{name} names a person twice")
    strangers = [person for person in held if person not in known]
    _need(
        not strangers, f"{name} names {strangers[:5]}, no entrant in the frame"
    )
    return held


def _entrants_in(frame: pd.DataFrame) -> dict[int, dict[str, Any]]:
    """Give the entrants' rows by ID, each one person's only.

    The facts of a row are checked, and the ones that it leaves open ``None``.
    """
    twice = frame.columns[frame.columns.duplicated()].tolist()
    _need(not twice, f"the frame holds the columns {twice[:5]} twice")
    mask = _ask_roster(entrant_mask, frame)
    _need("person_id" in frame, "the frame has no column person_id")
    everybody = [_whole(person, "person_id") for person in frame["person_id"]]
    ids = [
        person
        for person, enters in zip(everybody, mask, strict=True)
        if enters
    ]
    count = Counter(everybody)
    twice = [person for person in ids if count[person] > 1]
    _need(not twice, f"the frame holds a person twice: {twice[:5]}")
    columns = [name for name in _ROSTER_COLUMNS if name in frame]
    rows = frame.loc[mask, columns].to_dict("records")
    return {
        person: {**row, **_facts(f"person {person}", row)}
        for person, row in zip(ids, rows, strict=True)
    }


def _facts(who: str, row: Mapping[str, Any]) -> dict[str, Any]:
    """Read a row's birth year, entry year and citizenship."""
    facts = {
        name: None if _absent(row.get(name)) else row[name]
        for name in ("birth_year", "entry_year", "citizenship")
    }
    for name in ("birth_year", "entry_year"):
        if facts[name] is not None:
            facts[name] = _whole(facts[name], f"{who}: {name}")
    _check_facts(
        who,
        row[ENTRY_KIND_COLUMN],
        facts["birth_year"],
        facts["entry_year"],
        facts["citizenship"],
    )
    return facts


def _absent(value: Any) -> bool:
    return pd.api.types.is_scalar(value) and bool(pd.isna(value))


def _ask_roster(question: Callable[..., Any], frame: pd.DataFrame) -> Any:
    """Ask about both kinds of entrant, and name a bad label's refusal."""
    try:
        return question(frame, entry_kinds=ENTRANT_KINDS)
    except ValueError as error:
        raise EntrantHistoryRefused(str(error)) from error


def _entrant(
    person: int,
    row: Mapping[str, Any],
    *,
    pay: Mapping[int, CoverageYear],
    months: Mapping[InsuredTest, Collection[date]],
    birth_dates: Collection[date] | None,
) -> Entrant:
    """Build one entrant from a row whose facts are checked."""
    who = f"person {person}"
    born, entry_year = row["birth_year"], row["entry_year"]
    citizenship, periods = row["citizenship"], None
    _need(born is not None, f"{who}: no birth_year")
    if row[ENTRY_KIND_COLUMN] == ENTRY_KIND_BIRTH:
        entry_year, citizenship, periods = born, CITIZEN_BY_BIRTH, ()
    _need(entry_year is not None, f"{who}: no entry_year")
    entrant = Entrant(
        person_id=person,
        weight=row.get("weight"),
        entry_kind=row[ENTRY_KIND_COLUMN],
        entry_year=entry_year,
        birth_dates=dates_in(born) if birth_dates is None else birth_dates,
        citizenship=citizenship,
        disability_periods=periods,
        blind=None,
        pay=pay,
        months=months,
    )
    _need(
        entrant.birth_dates[0].year == born,
        f"{who}: the birth dates are in another year than birth_year {born}",
    )
    return entrant


def open_record(
    entrant: Entrant, *, zero_id: str | None
) -> dict[int, CoverageYear]:
    """Give every year from birth to the last needed month's a row.

    Years before entry are unknown if ``zero_id`` is ``None``; otherwise they
    are zeros that carry ``zero_id``, the name of that assumption.
    """
    _check_zero_id(zero_id)
    last = max(day for days in entrant.months.values() for day in days)
    record = {}
    for year in range(
        max(_FIRST_YEAR, entrant.birth_dates[0].year), last.year + 1
    ):
        if year >= entrant.entry_year:
            record[year] = entrant.pay.get(year, _UNKNOWN_YEAR)
        elif zero_id is None:
            record[year] = _UNKNOWN_YEAR
        else:
            record[year] = _zero_year(year, zero_id)
    return record


def _zero_year(year: int, zero_id: str) -> CoverageYear:
    """A year without covered pay, in the form that the rule wants for it."""
    if year < 1978:
        nothing = {"quarterly_wages": (Fraction(0),) * 4}
    else:
        nothing = {"qc_count": 0}
    return CoverageYear(
        EarningsProvenance.CONVENTION_FILLED, convention_id=zero_id, **nothing
    )


def _person(entrant: Entrant, born: date, blind: bool) -> Person:
    """Declare what is known of an entrant, and nothing about the rest.

    The added criterion of 42 U.S.C. 414(c) is for somebody who is "not a
    United States citizen or national". Whether it binds a noncitizen depends
    on a number's date, which neither arrival nor zero pay tells.
    """
    facts: dict[str, Any] = {}
    if entrant.citizenship in (CITIZEN_BY_BIRTH, NATURALIZED):
        facts["sspa211_applies"] = False
        facts["sspa211_provenance"] = EarningsProvenance.OBSERVED
    elif entrant.citizenship == NOT_A_CITIZEN:
        facts["alien_worker"] = True
    if entrant.disability_periods is not None:
        facts["prior_disability_periods"] = entrant.disability_periods
        facts["prior_disability_periods_provenance"] = (
            EarningsProvenance.OBSERVED
        )
    return Person(birth_date=born, statutory_blindness=blind, **facts)


def ask(
    entrant: Entrant, test: InsuredTest, month: date, *, zero_id: str | None
) -> Answer:
    """Ask the rule once for each possible birth date and blindness.

    A refusal of any of them refuses, with the first one's reason. If all
    answer alike, that is the answer. Otherwise the reason names the fact
    that decides: the birth date, if dates differ at equal blindness.
    Blindness matters to ``DISABILITY`` alone.
    """
    _check_test(test)
    _need(
        month in entrant.months.get(test, ()),
        f"person {entrant.person_id}: {month} isn't among the months that "
        f"need the test {test.value!r}",
    )
    record = open_record(entrant, zero_id=zero_id)
    years = {year: row for year, row in record.items() if year <= month.year}
    if test is InsuredTest.DISABILITY and entrant.blind is None:
        sights = (False, True)
    else:
        sights = (bool(entrant.blind),)
    outcomes = tuple(
        _outcome(entrant, born, blind, years, month, test)
        for born in entrant.birth_dates
        for blind in sights
    )
    for outcome in outcomes:
        if not outcome.supported:
            reason = outcome.unsupported.reason.value
            return Answer(REFUSED, reason, outcomes)
    insured = [
        getattr(outcome.result, test.value).insured for outcome in outcomes
    ]
    if len(set(insured)) == 1:
        return Answer(INSURED if insured[0] else NOT_INSURED, None, outcomes)
    dates_differ = any(
        len(set(insured[place :: len(sights)])) > 1
        for place in range(len(sights))
    )
    reason = BIRTH_DATE_UNKNOWN if dates_differ else BLINDNESS_UNKNOWN
    return Answer(REFUSED, reason, outcomes)


def _outcome(
    entrant: Entrant,
    born: date,
    blind: bool,
    years: dict[int, CoverageYear],
    month: date,
    test: InsuredTest,
) -> InsuredOutcome:
    try:
        person = _person(entrant, born, blind)
        return evaluate_insured_status(
            str(entrant.person_id),
            entrant.weight,
            partial(insured_status, person, years, month, test=test),
        )
    except InvalidFamilyInput as error:
        raise EntrantHistoryRefused(
            f"person {entrant.person_id}, {month}: {error}"
        ) from error


def _despite_unknowns(answer: Answer) -> bool | None:
    """Whether an answer stands on facts that nobody knows."""
    if answer.state == REFUSED:
        return None
    return len(answer.outcomes) > 1 or any(
        outcome.result.decided_despite_unknowns for outcome in answer.outcomes
    )


def _settlement(answers: list[Answer]) -> tuple[str, str | None]:
    """Whether every needed month has an answer, or the first refusal."""
    if not answers:
        return NOT_ASKED, None
    for answer in answers:
        if answer.state == REFUSED:
            return REFUSED, answer.reason
    return SETTLED, None


def _table(rows: list[tuple], columns: Mapping[str, str]) -> pd.DataFrame:
    """Build a table whose missing labels stay ``None`` and types fixed."""
    table = pd.DataFrame(rows, columns=list(columns), dtype=object)
    return table.astype(dict(columns))


def compare(
    entrants: Iterable[Entrant], tests: Iterable[InsuredTest], *, zero_id: str
) -> Comparison:
    """Ask every entrant both ways, each test in that test's months only."""
    entrants = sorted(entrants, key=lambda entrant: entrant.person_id)
    tests = tuple(tests)
    _need(
        len({entrant.person_id for entrant in entrants}) == len(entrants),
        "the entrants hold a person twice",
    )
    for test in tests:
        _check_test(test)
    _need(0 < len(set(tests)) == len(tests), "name each test once")
    _need(zero_id is not None, "zero_id must name the zero assumption")
    _check_zero_id(zero_id)
    answers, people = [], []
    counts: dict[tuple, list] = {}
    for entrant in entrants:
        for test in tests:
            given: dict[str, list[Answer]] = {UNKNOWN: [], ZERO: []}
            for month in entrant.months.get(test, ()):
                for way, assumed in ((UNKNOWN, None), (ZERO, zero_id)):
                    answer = ask(entrant, test, month, zero_id=assumed)
                    given[way].append(answer)
                    answers.append(
                        (
                            entrant.person_id,
                            test.value,
                            month,
                            way,
                            answer.state,
                            answer.reason,
                            _despite_unknowns(answer),
                        )
                    )
            found = (*_settlement(given[UNKNOWN]), *_settlement(given[ZERO]))
            people.append((entrant.person_id, test.value, *found))
            cell = counts.setdefault(
                (entrant.entry_kind, test.value, *found), [0, Fraction(0)]
            )
            cell[0] += 1
            cell[1] += entrant.weight
    ways = dict.fromkeys(
        ("unknown", "unknown_reason", "zero", "zero_reason"), "object"
    )
    return Comparison(
        zero_id=zero_id,
        answers=_table(
            answers,
            {
                "person_id": "int64",
                "test": "object",
                "month": "object",
                "convention": "object",
                "state": "object",
                "reason": "object",
                "decided_despite_unknowns": "boolean",
            },
        ),
        people=_table(
            people, {"person_id": "int64", "test": "object", **ways}
        ),
        counts=_table(
            [
                (*key, number, float(weight))
                for key, (number, weight) in sorted(
                    counts.items(),
                    key=lambda cell: [label or "" for label in cell[0]],
                )
            ],
            {
                "entry_kind": "object",
                "test": "object",
                **ways,
                "people": "int64",
                "weight": "float64",
            },
        ),
    )


def domains(
    frame: pd.DataFrame,
    comparison: Comparison,
    month: date,
    *,
    convention: str,
) -> pd.DataFrame:
    """Give one month's answers for everybody the entrant domains exclude.

    ``claiming`` holds the answer to ``FULLY`` and ``disability`` that to
    ``DISABILITY``. Whoever is refused or not asked in ``month`` stays
    ``excluded``, whatever another month gave.
    """
    _need(
        isinstance(convention, str) and convention in CONVENTIONS,
        f"convention {convention!r} is none of {CONVENTIONS}",
    )
    _need(
        type(month) is date and month.day == 1,
        f"{month} is no first day of a month",
    )
    # The domains cut IDs to integers, so check the rows first.
    _entrants_in(frame)
    excluded = _ask_roster(excluded_claiming_ids, frame) | _ask_roster(
        excluded_disability_ids, frame
    )
    answers = comparison.answers
    people = [
        _whole(person, "a person_id of the answers")
        for person in answers["person_id"]
    ]
    own = {}
    for person, test, day, way, state in zip(
        people,
        answers["test"],
        answers["month"],
        answers["convention"],
        answers["state"],
        strict=True,
    ):
        if day == month and way == convention:
            _need(
                (person, test) not in own,
                f"person {person}: two answers to {test!r} in {month}",
            )
            own[person, test] = EXCLUDED if state == REFUSED else state
    rows = [
        (
            person,
            own.get((person, InsuredTest.FULLY.value), EXCLUDED),
            own.get((person, InsuredTest.DISABILITY.value), EXCLUDED),
            convention,
        )
        for person in sorted(excluded)
    ]
    return _table(
        rows,
        {
            "person_id": "int64",
            "claiming": "object",
            "disability": "object",
            "convention": "object",
        },
    )
