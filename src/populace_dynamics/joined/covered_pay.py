"""What of somebody's pay counts, by named rules, and one career a question.

Contributions, insured status, the full benefit and the earnings test each
need to know which pay counts. :func:`covered_rows` answers with the rules
that the caller names, counts whom each one touches, and keeps unknown pay
unknown. The rules are for made-up people only: nobody has decided yet which
part of real people's pay is covered.

:class:`Careers` then gives two careers of the same person. ``career`` is for
insured status: a year that nobody knows stays unknown there.
``history_for_average`` is for the full benefit, and there the person's own
mean can stand in an unknown year. **Never count quarters on it.**

An age is reached on the day before the birthday (20 CFR 404.2(c)(4)), so
whoever was born on 1 January reaches each age in the year before. That needs
a known day. Where ``birth_date_drawn`` says that the day was drawn, ages
count from the birth year, and :func:`covered_rows` counts these people as
``age_from_birth_year``.

:func:`payroll_people` hands a year to payroll, and :func:`fit_careers` scales
made-up careers so that they give the benefit that the starting file pays.

Pay is in dollars of its year. Covered pay is in whole cents, a half up, and
before the yearly maximum. A refusal is a :class:`JoinedRunError` whose detail
gives numbers of rows or people, and no ids.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date
from fractions import Fraction
from functools import lru_cache
from typing import NamedTuple

import numpy as np
import pandas as pd

from populace_dynamics.career_coverage import (
    BORN_HERE,
    ENTRY_UNKNOWN,
    Career,
    CareerCoverageError,
    CoverageRule,
    NoCareerReason,
    Origin,
    RecordedCareer,
    UnknownYears,
    complete_career,
)
from populace_dynamics.career_coverage import CareerYear as RecordedYear
from populace_dynamics.career_coverage import Person as CareerPerson
from populace_dynamics.earnings_record import PayPart, PayYear
from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_BIRTH,
    ENTRY_KIND_IMMIGRANT,
)
from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    cohort_year,
    exact_number,
    exact_weight,
    person_text,
    plain_int,
    year_month,
)
from populace_dynamics.joined.yearly_table import (
    TABLES,
    WORDS,
    _bad_words,
    _check_columns,
    _known,
    _no_birth_date,
    _refuse,
    check_rows,
)
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.ss.statutory_aime import (
    benefit_computation_years,
    indexing_year,
)
from populace_dynamics.track_b.gross_benefits import (
    FamilyConfigurationUnsupported,
    InvalidFamilyInput,
)
from populace_dynamics.track_b.insured_career import CareerYear, YearOrigin
from populace_dynamics.track_b.recompute import (
    RecomputationBasis,
    earnings_aime,
    eligibility_bend_points,
    exact_pia,
)
from populace_dynamics.yearly_program_table import RefusedPersonYear

__all__ = [
    "AGE_FROM_BIRTH_YEAR",
    "ALL_PAY_IS_COVERED_WAGES",
    "FITTED_NOTE",
    "NO_COVERED_PAY_BEFORE_ARRIVAL",
    "NO_PAY_FROM_70",
    "NO_PAY_IN_YEAR_OF_DEATH",
    "PAY_UNKNOWN",
    "UNDER_15",
    "Careers",
    "CoveredPay",
    "FittedCareers",
    "PayRule",
    "PayrollPeople",
    "covered_rows",
    "fit_careers",
    "payroll_people",
]

ALL_PAY_IS_COVERED_WAGES = "all_pay_is_covered_wages"
NO_PAY_FROM_70 = "no_pay_from_70"
NO_PAY_IN_YEAR_OF_DEATH = "no_pay_in_year_of_death"
NO_COVERED_PAY_BEFORE_ARRIVAL = "no_covered_pay_before_arrival"
_RULES = (
    ALL_PAY_IS_COVERED_WAGES,
    NO_PAY_FROM_70,
    NO_PAY_IN_YEAR_OF_DEATH,
    NO_COVERED_PAY_BEFORE_ARRIVAL,
)

#: The note of a 0 before the year in which somebody reaches 15, where the
#: earnings laws start.
UNDER_15 = "under_15"
#: The notes of a 0 that a rule set, and that no earlier year handed on.
_ZERO_BY_RULE = (UNDER_15, *_RULES[1:])
#: Counts whoever was born on 1 January by a day that was drawn.
AGE_FROM_BIRTH_YEAR = "age_from_birth_year"
#: The answer where an average can't be worked out, and a reason of a career
#: that couldn't be fitted.
PAY_UNKNOWN = "pay_unknown"
#: The note of pay that :func:`fit_careers` scaled.
FITTED_NOTE = "fitted_to_the_files_benefit"

_OUTSIDE_LAW = "outside_earnings_law"
_TEST_OPEN = "earnings_test_unresolved"
_COVERAGE_OPEN = "coverage_unresolved"
_NO_ROW = "no_row"
_FIRST_PAY_AGE = 15
_LAST_PAY_AGE = 69
_FIRST_CAREER_YEAR = 1937
_BIRTH = ("birth_year", "birth_month", "birth_day")
_MONTHS = ("arrival_month", "death_month", "departure_month")
_BORN = ("person_id", *_BIRTH, "birth_date_drawn")
_PEOPLE = (*_BORN, "weight", "entry_kind", *_MONTHS)
_ACCOUNTS = ("labor", "covered", "earnings_test")
_NEVER = np.iinfo(np.int64).max


@dataclass(frozen=True)
class PayRule:
    """A rule on whose pay counts, by its name, and who set it.

    * ``all_pay_is_covered_wages``: known pay is one covered wage, and the
      earnings test counts all of it.
    * ``no_pay_from_70``: from the year in which somebody reaches 70 on, pay
      that's unknown because no earnings law draws it is 0.
    * ``no_pay_in_year_of_death``: unknown pay of that year is 0, and so is
      that of a year without a row.
    * ``no_covered_pay_before_arrival``: before the year of an arrival no pay
      is covered, known or unknown. The pay itself stays as it is, and what
      the earnings test counts of it stays unknown.
    """

    name: str
    source: str


@dataclass(frozen=True, eq=False)
class CoveredPay:
    """The table ``pay_years``, and whom each rule touched.

    ``counts`` has a row for each year and word that occurs: ``year``,
    ``word``, ``people``, ``weight`` and ``dollars``, the weighted sum. A word
    is a rule, ``under_15``, or ``unknown: `` and the note, and no row counts
    under two of these. ``age_from_birth_year`` can stand beside them.

    ``dollars`` are covered pay for ``all_pay_is_covered_wages``, the known
    pay that isn't covered for ``no_covered_pay_before_arrival``, and missing
    for unknown pay and ``age_from_birth_year``. For the other two rules
    they're what the rule took away: last year's known pay of those whom it
    meets for the first time, unless it's from before an arrival and so isn't
    covered. They need the rows of the year before; a table that starts with
    the rule's year shows 0.
    """

    pay_years: pd.DataFrame
    counts: pd.DataFrame


@dataclass(frozen=True)
class PayrollPeople:
    """Everybody with a row in a year, by id, answered or refused.

    ``carry_unknown`` has the ids of those answered of whom nobody knows
    whether an odd year carries their pay over from the year before. Payroll
    takes only yes or no there, so ``odd_year_carry_affected`` is true for
    them, and means "maybe". It's false where it surely is.
    """

    answered: tuple[PayYear, ...]
    refused: tuple[RefusedPersonYear, ...]
    carry_unknown: tuple[str, ...]

    @property
    def carry_unknown_weight(self) -> Fraction:
        """The weight of the people in ``carry_unknown``."""
        ids = set(self.carry_unknown)
        return sum(
            (row.weight for row in self.answered if row.person_id in ids),
            Fraction(0),
        )


@dataclass(frozen=True, eq=False)
class FittedCareers:
    """The past with fitted careers, and how each one was fitted.

    ``fits`` has a row for each worker with a record of the file:
    ``person_id``; ``factor``, by which pay was multiplied; ``average``, the
    monthly average behind the benefit; ``below_dimes``, how far the average's
    benefit lies below the file's; and ``reason``. Whoever has a reason has
    none of the three and keeps the old career.
    """

    past_pay: pd.DataFrame
    fits: pd.DataFrame


# --- Whole cents ------------------------------------------------------------


def _cents(dollars: object) -> int:
    """Dollars in whole cents, a half up, by their shortest decimal."""
    return math.floor(exact_number(dollars, "pay") * 100 + Fraction(1, 2))


def _to_the_cent(dollars: np.ndarray) -> np.ndarray:
    """The same for a column, in dollars again; a missing amount stays."""
    hundredfold = dollars * 100
    whole = np.floor(hundredfold)
    part = hundredfold - whole
    out = (whole + (part >= 0.5)) / 100
    # Floating point can miss a half, and has no cents at all in huge pay.
    near = (np.abs(part - 0.5) < 1e-3) | (hundredfold > 1e9)
    out[near] = [_cents(value) / 100 for value in dollars[near].tolist()]
    return out


# --- Checks -----------------------------------------------------------------


def _need_a_table(value: object, what: str) -> None:
    if not isinstance(value, pd.DataFrame):
        raise JoinedRunError(
            "NOT_A_TABLE", f"{what} came as {type(value).__name__}"
        )


def _checked_people(
    people: pd.DataFrame, *, birth_only: bool = False
) -> pd.DataFrame:
    """The people by id, once their columns hold what they have to.

    Other columns can be there: a roster of 2024 will do for a birth date.
    Two are added: ``age_from``, the year from which somebody's ages count,
    and ``day_unknown``, true if that would be a year earlier for a known day.
    """
    _need_a_table(people, "people")
    names = _BORN if birth_only else _PEOPLE
    types = {name: TABLES["people"][name] for name in names}
    _check_columns(people, types, only=False)
    people = people[list(names)].reset_index(drop=True)
    _refuse(
        {
            "REPEATED_PERSON": people["person_id"].duplicated(),
            "NOT_A_PERSON": people["person_id"] < 0,
            "NOT_A_BIRTH_DATE": _no_birth_date(people),
        }
    )
    if not birth_only:
        weight = people["weight"]
        born = 12 * people["birth_year"] + people["birth_month"] - 1
        immigrant = _known(people["entry_kind"].isin([ENTRY_KIND_IMMIGRANT]))
        _refuse(
            {
                "BAD_WEIGHT": ~(np.isfinite(weight) & (weight > 0)),
                **_bad_words(people, types, WORDS["people"]),
                "ARRIVAL_DISAGREES": immigrant
                != people["arrival_month"].notna().to_numpy(),
                "MONTH_BEFORE_BIRTH": np.logical_or.reduce(
                    [_known(people[name] < born) for name in _MONTHS]
                ),
                "MONTHS_OUT_OF_ORDER": np.logical_or.reduce(
                    [
                        _known(people[later] < people[earlier])
                        for earlier, later in (
                            ("arrival_month", "death_month"),
                            ("arrival_month", "departure_month"),
                            ("departure_month", "death_month"),
                        )
                    ]
                ),
            }
        )
    first = (people["birth_month"] == 1) & (people["birth_day"] == 1)
    drawn = people["birth_date_drawn"]
    return people.assign(
        age_from=people["birth_year"] - (first & ~drawn).astype("int64"),
        day_unknown=first & drawn,
    ).set_index("person_id")


def _years_of(months: pd.Series) -> np.ndarray:
    """The years of months; one that never came is after every year."""
    years = months // 12
    return years.fillna(_NEVER).to_numpy(dtype=np.int64)


def _last_years(people: pd.DataFrame) -> np.ndarray:
    """The last year in which somebody can have pay here."""
    if "death_month" not in people:
        return np.full(len(people), _NEVER)
    return np.minimum(
        _years_of(people["death_month"]), _years_of(people["departure_month"])
    )


def _before_arrival(
    year: np.ndarray, people: pd.DataFrame, place: np.ndarray
) -> np.ndarray:
    """The rows of years before the one in which the person arrived."""
    came = (people["arrival_month"] // 12).fillna(-1).to_numpy(dtype=np.int64)
    return year < came[place]


def _checked_rows(
    name: str, table: pd.DataFrame, people: pd.DataFrame
) -> tuple[pd.DataFrame, np.ndarray]:
    """The rows by person and year, and each row's place in ``people``."""
    _need_a_table(table, name)
    check_rows(name, table)
    table = table.sort_values(["person_id", "year"], ignore_index=True)
    place = people.index.get_indexer(table["person_id"])
    _refuse({"PERSON_NOT_LISTED": place < 0})
    year = table["year"].to_numpy()
    unborn = year < people["birth_year"].to_numpy()[place]
    age = year - people["age_from"].to_numpy()[place]
    labor = table["labor"].to_numpy()
    columns = {"labor": ("labor",)}
    child, faults = ~unborn & (age < _FIRST_PAY_AGE), {}
    if name == "pay_years":
        columns |= {
            "covered": ("covered_least", "covered_most"),
            "earnings_test": ("earnings_test",),
        }
        least, most = (table[c].to_numpy() for c in columns["covered"])
        finite = [
            np.where(np.isinf(cells), np.nan, cells) for cells in (least, most)
        ]
        whole = [
            ~np.isnan(cells) & (_to_the_cent(cells) != cells)
            for cells in finite
        ]
        abroad = _before_arrival(year, people, place)
        by_rule = _known(
            table["covered_note"].isin([NO_COVERED_PAY_BEFORE_ARRIVAL])
        )
        faults |= {
            "BAD_PAY (least above most)": least > most,
            "BAD_PAY (not in whole cents)": whole[0] | whole[1],
            "BAD_PAY (covered, and labor unknown)": np.isnan(labor)
            & ~np.isnan(least)
            & ~by_rule,
            "BAD_PAY (counted, and labor unknown)": np.isnan(labor)
            & ~np.isnan(table["earnings_test"].to_numpy()),
            "BAD_PAY (covered before the arrival)": by_rule & (most > 0),
            "ARRIVAL_DISAGREES (of pay that isn't covered)": by_rule
            & ~abroad
            & ~(labor == 0),
        }
    no_note = {}
    for account, cells in columns.items():
        origin = table[f"{account}_origin"]
        unknown = _known(origin.isin(["unknown"]))
        for cell in cells:
            amount = table[cell].to_numpy()
            faults[f"BAD_PAY ({cell})"] = (
                (amount < 0) | np.isinf(amount) | (np.isnan(amount) != unknown)
            )
            faults[f"BAD_PAY ({cell}, under 15)"] = child & (amount > 0)
        needed = unknown | _known(origin.isin(["filled"]))
        note = table[f"{account}_note"]
        blank = np.array(
            [not isinstance(n, str) or not n.strip() for n in note],
            dtype=bool,
        )
        no_note[f"NOTE_MISSING ({account})"] = needed & blank
    _refuse(
        {
            **faults,
            **no_note,
            "PAY_OUTSIDE_LIFE": unborn | (year > _last_years(people)[place]),
        }
    )
    return table, place


def _checked_rules(rules: Iterable[PayRule], invented: bool) -> set[str]:
    """The names of the rules, once each is known, named once and sourced."""
    if isinstance(rules, PayRule) or not isinstance(rules, Iterable):
        raise JoinedRunError(
            "UNKNOWN_RULE",
            f"a list of rules is needed, not {type(rules).__name__}",
        )
    rules = tuple(rules)
    names = [
        (
            rule.name
            if isinstance(rule, PayRule) and isinstance(rule.name, str)
            else None
        )
        for rule in rules
    ]
    unknown = sum(name not in _RULES for name in names)
    if unknown:
        raise JoinedRunError(
            "UNKNOWN_RULE", f"{unknown} rule(s) aren't among {_RULES}"
        )
    if len(set(names)) != len(names):
        raise JoinedRunError("RULE_TWICE", f"the rules are {names}")
    nameless = [
        rule.name
        for rule in rules
        if not isinstance(rule.source, str) or not rule.source.strip()
    ]
    if nameless:
        raise JoinedRunError("NO_SOURCE", f"nobody set {nameless}")
    if rules and invented is not True:
        raise JoinedRunError(
            "RULE_FOR_MADE_UP_PEOPLE",
            "nobody has decided which part of real people's pay counts, so "
            f"{names} can't be used on them",
        )
    return set(names)


# --- Covered pay -------------------------------------------------------------


def _with_death_rows(pay: pd.DataFrame, people: pd.DataFrame) -> pd.DataFrame:
    """The rows, and one of unknown pay where the year of a death has none.

    Only years of the table get one, and only deaths of people still here.
    """
    died = _years_of(people["death_month"])
    here = np.isin(died, pay["year"].unique()) & (died == _last_years(people))
    keys = pd.MultiIndex.from_arrays([people.index[here], died[here]])
    keys = keys.difference(
        pd.MultiIndex.from_frame(pay[["person_id", "year"]])
    )
    if not len(keys):
        return pay
    new = pd.DataFrame(
        {
            "person_id": keys.get_level_values(0).astype("int64"),
            "year": keys.get_level_values(1).astype("int64"),
            "labor": np.nan,
            "labor_origin": "unknown",
            "labor_note": _NO_ROW,
        }
    )
    return pd.concat([pay, new]).sort_values(
        ["person_id", "year"], ignore_index=True
    )


def covered_rows(
    pay: pd.DataFrame,
    people: pd.DataFrame,
    rules: Iterable[PayRule],
    *,
    invented: bool,
) -> CoveredPay:
    """Which pay counts, by these rules, for each row of ``pay``.

    ``pay`` has the columns of the table ``past_pay``, and ``people`` a row
    for each person. ``invented`` says that everybody is made up: without that
    no rule can be used. What holds without a rule: unknown pay under 15 is 0;
    a known 0 is 0 throughout; and other known pay leaves covered pay between
    0 and all of it, and what the earnings test counts unknown. Known pay
    before an arrival is refused if all pay is to be covered and
    ``no_covered_pay_before_arrival`` isn't named.
    """
    names = _checked_rules(rules, invented)
    people = _checked_people(people)
    pay, _ = _checked_rows("past_pay", pay, people)
    if NO_PAY_IN_YEAR_OF_DEATH in names:
        pay = _with_death_rows(pay, people)
    place = people.index.get_indexer(pay["person_id"])
    year = pay["year"].to_numpy()
    age = year - people["age_from"].to_numpy()[place]
    labor = pay["labor"].to_numpy(copy=True)
    origin = pay["labor_origin"].to_numpy(dtype=object, copy=True)
    note = pay["labor_note"].to_numpy(dtype=object, copy=True)
    note[pay["labor_note"].isna().to_numpy()] = None

    touched = {}
    for name, whom in {
        UNDER_15: age < _FIRST_PAY_AGE,
        NO_PAY_FROM_70: (age > _LAST_PAY_AGE) & (note == _OUTSIDE_LAW),
        NO_PAY_IN_YEAR_OF_DEATH: year
        == _years_of(people["death_month"])[place],
    }.items():
        if name == UNDER_15 or name in names:
            rows = np.isnan(labor) & whom
            labor[rows], origin[rows], note[rows] = 0.0, "filled", name
            touched[name] = rows

    unknown, paid = np.isnan(labor), labor > 0
    abroad = _before_arrival(year, people, place) & (unknown | paid)
    if NO_COVERED_PAY_BEFORE_ARRIVAL not in names:
        if ALL_PAY_IS_COVERED_WAGES in names and (abroad & paid).any():
            raise JoinedRunError(
                "RULE_MISSING",
                f"{int((abroad & paid).sum())} row(s) have pay from before an "
                f"arrival: name {NO_COVERED_PAY_BEFORE_ARRIVAL}",
            )
        abroad[:] = False
    most = _to_the_cent(labor)
    before = _pay_of_the_year_before(pay, np.where(abroad, 0.0, labor))
    dollars = {
        UNDER_15: np.zeros(len(pay)),
        ALL_PAY_IS_COVERED_WAGES: most.copy(),
        NO_COVERED_PAY_BEFORE_ARRIVAL: np.nan_to_num(most),
    }
    least, test = most.copy(), most.copy()
    covered_origin, test_origin = origin.copy(), origin.copy()
    covered_note, test_note = note.copy(), note.copy()
    here = paid & ~abroad
    test_open = paid & abroad
    if ALL_PAY_IS_COVERED_WAGES in names:
        for origins in (covered_origin, test_origin):
            origins[here] = "filled"
        for notes in (covered_note, test_note):
            notes[here] = ALL_PAY_IS_COVERED_WAGES
        touched[ALL_PAY_IS_COVERED_WAGES] = here
    else:
        least[here], test_open = 0.0, paid
    test[test_open] = np.nan
    test_origin[test_open], test_note[test_open] = "unknown", _TEST_OPEN
    if NO_COVERED_PAY_BEFORE_ARRIVAL in names:
        least[abroad] = most[abroad] = 0.0
        covered_origin[abroad] = "filled"
        covered_note[abroad] = NO_COVERED_PAY_BEFORE_ARRIVAL
        touched[NO_COVERED_PAY_BEFORE_ARRIVAL] = abroad

    rows = pd.DataFrame(
        {
            "person_id": pay["person_id"],
            "year": year,
            "labor": labor,
            "covered_least": least,
            "covered_most": most,
            "earnings_test": test,
            **{
                f"{account}_{what}": pd.Series(cells, dtype="object")
                for what, columns in (
                    ("origin", (origin, covered_origin, test_origin)),
                    ("note", (note, covered_note, test_note)),
                )
                for account, cells in zip(_ACCOUNTS, columns, strict=True)
            },
        }
    )
    check_rows("pay_years", rows)

    weight = people["weight"].to_numpy()[place]
    for name in (NO_PAY_FROM_70, NO_PAY_IN_YEAR_OF_DEATH):
        if name in touched:
            met = pd.Series(touched[name]).groupby(place).cumsum() == 1
            dollars[name] = np.where(met, before, 0.0)
    unknown &= ~abroad
    for text in dict.fromkeys(note[unknown]):
        touched[f"unknown: {text}"] = unknown & (note == text)
    touched[AGE_FROM_BIRTH_YEAR] = people["day_unknown"].to_numpy()[place]
    parts = [
        _counted(name, year, weight, dollars.get(name), touched[name])
        for name in touched
    ]
    counts = pd.DataFrame(
        [line for part in parts for line in part],
        columns=["year", "word", "people", "weight", "dollars"],
    ).astype(
        {
            "year": "int64",
            "word": "object",
            "people": "int64",
            "weight": "float64",
            "dollars": "float64",
        }
    )
    return CoveredPay(
        rows, counts.sort_values(["year", "word"], ignore_index=True)
    )


def _pay_of_the_year_before(
    pay: pd.DataFrame, labor: np.ndarray
) -> np.ndarray:
    """Each row's ``labor`` a year earlier, and 0 where nobody knows it."""
    person, year = pay["person_id"].to_numpy(), pay["year"].to_numpy()
    out = np.zeros(len(pay))
    follows = (person[1:] == person[:-1]) & (year[1:] == year[:-1] + 1)
    out[1:][follows] = np.nan_to_num(labor[:-1][follows])
    return out


def _counted(
    word: str,
    year: np.ndarray,
    weight: np.ndarray,
    dollars: np.ndarray | None,
    rows: np.ndarray,
) -> list[tuple[int, str, int, float, float]]:
    """People, weight and weighted dollars of these rows by year."""
    rows = np.flatnonzero(rows)
    rows = rows[np.argsort(year[rows], kind="stable")]
    years, starts = np.unique(year[rows], return_index=True)
    out = []
    for one, whom in zip(
        years.tolist(), np.split(rows, starts[1:]), strict=False
    ):
        # fsum is exact, so the order of the rows changes nothing.
        money = (
            np.nan
            if dollars is None
            else math.fsum((weight[whom] * dollars[whom]).tolist())
        )
        out.append(
            (one, word, len(whom), math.fsum(weight[whom].tolist()), money)
        )
    return out


# --- Careers -----------------------------------------------------------------


class _Life(NamedTuple):
    """What a career needs to know of a person.

    ``died`` and ``left`` are years, and they can still come.
    """

    birth_date: date
    age_from: int
    weight: float
    entered: int | str
    died: int
    left: int


class _Row(NamedTuple):
    year: int
    covered_origin: str
    least: float
    most: float
    note: str | None


@lru_cache(maxsize=2**16)
def _career_year(
    year: int, origin: str, least: float, most: float, note: str | None
) -> CareerYear:
    """A row for the insured-status rule; most rows are alike in many lives."""
    if origin == "unknown":
        return CareerYear(year, YearOrigin.UNKNOWN, note=note)
    wages = exact_number(least)
    return CareerYear(
        year,
        YearOrigin(origin),
        wages,
        Fraction(0),
        exact_number(most) - wages,
        note if origin == "filled" else None,
    )


_RECORDED = {
    "reported": Origin.KNOWN,
    "projected": Origin.PROJECTED,
    "filled": Origin.FILLED,
}
_OPEN_YEAR = RecordedYear(None, Origin.UNKNOWN)


class Careers:
    """Each person's yearly covered pay, one person at a time.

    ``pay_years`` is a table that :func:`covered_rows` gave, ``people`` has a
    row for each person in it, and ``rules`` and ``invented`` are those that
    the table was made with. With ``no_covered_pay_before_arrival`` each year
    before an arrival is 0 here, also one without a row. Without it such a
    year is unknown. If somebody arrived, ``rules`` have to be given, if only
    as an empty list. :meth:`add` appends a later year.
    """

    def __init__(
        self,
        pay_years: pd.DataFrame,
        people: pd.DataFrame,
        *,
        rules: Iterable[PayRule] | None = None,
        invented: bool = False,
    ):
        self._rules_given = rules is not None
        names = _checked_rules(rules if self._rules_given else (), invented)
        self._nothing_before = NO_COVERED_PAY_BEFORE_ARRIVAL in names
        self._lives: dict[int, _Life] = {}
        self._parts: list[tuple[np.ndarray, list[np.ndarray]]] = []
        self._last_year: int | None = None
        self.add(pay_years, people)

    def add(self, pay_years: pd.DataFrame, people: pd.DataFrame) -> None:
        """Append rows, all of them of years after those that are here.

        ``people`` can hold everybody again, with deaths that have come since,
        and has to hold whoever is new. A refusal changes nothing.
        """
        listed = _checked_people(people)
        rows, place = _checked_rows("pay_years", pay_years, listed)
        self._check_arrivals(rows, listed, place)
        if (
            len(rows)
            and self._last_year is not None
            and rows["year"].min() <= self._last_year
        ):
            raise JoinedRunError(
                "YEAR_OUT_OF_ORDER",
                f"the careers go to {self._last_year} already",
            )
        lives = self._new_lives(listed)
        self._lives |= lives
        if len(rows):
            # A copy: pandas can share the caller's cells with ours.
            columns = [
                rows[name].to_numpy(copy=True)
                for name in (
                    *("year", "covered_origin", "covered_least"),
                    *("covered_most", "covered_note"),
                )
            ]
            ids = rows["person_id"].to_numpy(copy=True)
            self._parts.append((ids, columns))
            self._last_year = int(rows["year"].max())

    def _check_arrivals(
        self, rows: pd.DataFrame, people: pd.DataFrame, place: np.ndarray
    ) -> None:
        """Refuse a table that was made with other rules on arrivals."""
        if not self._rules_given and people["arrival_month"].notna().any():
            raise JoinedRunError(
                "RULE_MISSING",
                "there are arrivals, and nobody said by which rules the "
                "table was made",
            )
        if self._nothing_before:
            abroad = _before_arrival(rows["year"].to_numpy(), people, place)
            wrong = abroad & ~(rows["covered_most"] == 0).to_numpy()
        else:
            by_rule = rows["covered_note"].isin(
                [NO_COVERED_PAY_BEFORE_ARRIVAL]
            )
            wrong = _known(by_rule) & ~(rows["labor"] == 0).to_numpy()
        _refuse({"RULES_DISAGREE": wrong})

    def _new_lives(self, people: pd.DataFrame) -> dict[int, _Life]:
        """The lives in ``people``, once they agree with those known."""
        entered = people["arrival_month"] // 12
        lives, changed, too_long = {}, 0, 0
        for number, *born, age_from, weight, kind, came, died, left in zip(
            people.index.tolist(),
            *(people[name].tolist() for name in _BIRTH),
            people["age_from"].tolist(),
            people["weight"].tolist(),
            people["entry_kind"].tolist(),
            entered.tolist(),
            _years_of(people["death_month"]).tolist(),
            _years_of(people["departure_month"]).tolist(),
            strict=True,
        ):
            if kind == ENTRY_KIND_BIRTH:
                came = BORN_HERE
            elif kind != ENTRY_KIND_IMMIGRANT:
                came = ENTRY_UNKNOWN
            life = _Life(date(*born), age_from, weight, came, died, left)
            lives[number] = life
            old = self._lives.get(number)
            if old is None or old == life:
                continue
            # A death or a departure can come. Neither can vanish or move.
            changed += (
                old[:4] != life[:4]
                or old.died not in (_NEVER, died)
                or old.left not in (_NEVER, left)
            )
            years = [row.year for row in self._recorded(number)]
            too_long += bool(years) and max(years) > min(died, left)
        _refuse({"FIXED_FACT_CHANGED": changed, "PAY_OUTSIDE_LIFE": too_long})
        return lives

    def _recorded(self, person_id: int) -> list[_Row]:
        """The person's rows as they came."""
        out = []
        for ids, columns in self._parts:
            first = np.searchsorted(ids, person_id, side="left")
            last = np.searchsorted(ids, person_id, side="right")
            if first < last:
                cells = (column[first:last].tolist() for column in columns)
                out += map(_Row, *cells)
        return out

    def _rows(self, person_id: object, through: object) -> list[_Row]:
        """One row a year, from birth or 1937 to ``through`` or the death."""
        person_id = plain_int(person_id, "person id")
        through = plain_int(through, "through")
        if person_id not in self._lives:
            raise JoinedRunError(
                "PERSON_NOT_LISTED", "a career of somebody who isn't listed"
            )
        if self._last_year is None or through > self._last_year:
            raise JoinedRunError(
                "YEAR_NOT_THERE",
                f"{through} was asked for, and the table ends with "
                f"{self._last_year}",
            )
        life = self._lives[person_id]
        found = {row.year: row for row in self._recorded(person_id)}
        first = max(life.birth_date.year, _FIRST_CAREER_YEAR)
        return [
            found.get(year) or self._no_row(life, year)
            for year in range(first, min(through, life.died) + 1)
        ]

    def _no_row(self, life: _Life, year: int) -> _Row:
        """A year without a row: a 0 where a rule says so, or unknown."""
        if year - life.age_from < _FIRST_PAY_AGE:
            return _Row(year, "filled", 0.0, 0.0, UNDER_15)
        came = life.entered
        if self._nothing_before and not isinstance(came, str) and year < came:
            return _Row(
                year, "filled", 0.0, 0.0, NO_COVERED_PAY_BEFORE_ARRIVAL
            )
        return _Row(year, "unknown", math.nan, math.nan, _NO_ROW)

    def career(self, person_id: int, through: int) -> tuple[CareerYear, ...]:
        """One year after the other, for insured status.

        It goes from birth, or 1937 if that's later, to ``through`` or the
        year of the death. ``wages`` are the pay that's surely covered, and
        ``unresolved_pay`` is what may be covered besides. A year without a
        row is unknown; it's 0 under 15, and before an arrival by the rule.
        """
        return tuple(map(_as_career_year, self._rows(person_id, through)))

    def history_for_average(
        self,
        person_id: int,
        through: int,
        *,
        rule: CoverageRule,
        wage_index: Mapping[int, float],
        claim_year: int,
    ) -> tuple[CareerYear, ...] | str:
        """An amount for each year, for the average, or ``pay_unknown``.

        ``rule`` says which share of which ages before ``claim_year`` has to
        be known. If it's met, the person's own mean stands in the others,
        "filled", with the note ``own_mean``. A year at another age is never
        filled, and pay whose coverage is open counts as unknown. A text is
        true in an ``if``, so compare types. **Never count quarters on it.**

        With ``no_covered_pay_before_arrival`` the years before an arrival
        are zeros of the average. The share and the mean leave them out: they
        say nothing about the pay since then.
        """
        if not isinstance(rule, CoverageRule):
            raise JoinedRunError(
                "COVERAGE_RULE_MISSING", "name the rule: there is no default"
            )
        if rule.unknown_years is not UnknownYears.OWN_MEAN:
            raise JoinedRunError(
                "NOT_THE_OWN_MEAN",
                "only the person's own mean can stand in an unknown year",
            )
        if not isinstance(wage_index, Mapping):
            raise JoinedRunError(
                "WAGE_INDEX_MISSING", "name the average wage of each year"
            )
        claim_year = plain_int(claim_year, "claim_year")
        rows = self._rows(person_id, through)
        life = self._lives[int(person_id)]
        born = life.age_from
        given = {row.year: _as_career_year(row) for row in rows}
        unknown = {row.year for row in rows if not row.least == row.most}
        first = max(born + int(rule.first_age), _FIRST_CAREER_YEAR)
        last = min(born + int(rule.last_age), claim_year - 1)
        reached = min(int(through), life.died)
        if first <= last and reached < last:
            raise JoinedRunError(
                "PAY_BEFORE_CLAIM_LEFT_OUT",
                f"the rule asks up to {last}, and pay was asked for up to "
                f"{reached}",
            )
        if self._nothing_before and not isinstance(life.entered, str):
            first = max(first, life.entered)
        if any(not first <= year <= last for year in unknown):
            return PAY_UNKNOWN
        if last < first:
            # There's no year that the rule could look at.
            return tuple(given.values())
        window = range(first, last + 1)
        if not any(year in given and year not in unknown for year in window):
            return PAY_UNKNOWN
        recorded = RecordedCareer(
            CareerPerson(int(person_id), born, "not asked", life.weight),
            {
                row.year: (
                    _OPEN_YEAR
                    if row.year in unknown
                    else RecordedYear(row.least, _RECORDED[row.covered_origin])
                )
                for row in rows
            },
            claim_year,
            life.entered,
        )
        try:
            result = complete_career(
                recorded,
                replace(rule, first_age=first - born, last_age=last - born),
                wage_index,
            )
        except CareerCoverageError as error:
            text = str(error).removeprefix(f"{error.code}: ")
            raise JoinedRunError(error.code, text) from error
        if isinstance(result, Career):
            mean = result.years
        elif result.reason is NoCareerReason.KNOWN_NO_PAY:
            mean = dict.fromkeys(unknown, 0.0)
        else:
            return PAY_UNKNOWN
        for year in unknown:
            given[year] = CareerYear(
                *(year, YearOrigin.FILLED),
                *(Fraction(_cents(mean[year]), 100), Fraction(0)),
                note=UnknownYears.OWN_MEAN.value,
            )
        return tuple(given.values())


def _as_career_year(row: _Row) -> CareerYear:
    # A missing amount isn't equal to itself, so the cache gets none.
    known = row.covered_origin != "unknown"
    return _career_year(
        row.year,
        row.covered_origin,
        row.least if known else None,
        row.most if known else None,
        row.note if isinstance(row.note, str) else None,
    )


# --- Payroll -----------------------------------------------------------------


def payroll_people(
    pay_years: pd.DataFrame, people: pd.DataFrame, year: int
) -> PayrollPeople:
    """Everybody with a row in ``year``, answered or refused.

    Whoever is answered has one covered wage in whole cents, before the yearly
    maximum, or a known zero, which is also that of somebody who hasn't
    arrived yet. ``person_year`` (``earnings_record.py``) turns that into
    payroll's input. This part serves payroll alone: what the earnings test
    counts stands in the table.

    The table doesn't say whose pay an odd year carries over from the year
    before. So nobody knows that of an answer in an odd year, unless a rule
    set the 0: see ``carry_unknown`` of :class:`PayrollPeople`.
    """
    year = plain_int(year, "year")
    people = _checked_people(people)
    rows, _ = _checked_rows("pay_years", pay_years, people)
    rows = rows[rows["year"] == year]
    if not len(rows):
        raise JoinedRunError("YEAR_NOT_THERE", f"nobody has a row in {year}")
    weights = people["weight"].reindex(rows["person_id"])
    answered, refused, carry_unknown = [], [], []
    for number, labor, least, most, note, weight in zip(
        *(
            rows[name].tolist()
            for name in (
                *("person_id", "labor", "covered_least", "covered_most"),
                "covered_note",
            )
        ),
        weights.tolist(),
        strict=True,
    ):
        who = person_text(number), year, exact_weight(weight)
        # A missing note can be pd.NA, which no comparison takes.
        note = note if isinstance(note, str) else None
        if math.isnan(least):
            refused.append(RefusedPersonYear(*who, note))
        elif least != most:
            refused.append(RefusedPersonYear(*who, _COVERAGE_OPEN))
        else:
            wage = PayPart(
                "pay", "wage", _cents(least), "covered_wage", "counts"
            )
            by_rule = note == NO_COVERED_PAY_BEFORE_ARRIVAL
            paid = least > 0 or (labor > 0 and not by_rule)
            maybe = year % 2 == 1 and note not in _ZERO_BY_RULE
            if maybe:
                carry_unknown.append(who[0])
            answered.append(
                PayYear(
                    *who,
                    parts=(wage,) if paid else (),
                    odd_year_carry_affected=maybe,
                    known_zero=not paid,
                )
            )
    return PayrollPeople(tuple(answered), tuple(refused), tuple(carry_unknown))


# --- Careers that fit the file -----------------------------------------------

#: The last year of pay behind a benefit that the file pays in 2024.
_LAST_YEAR = 2023
#: Pay before it can't count toward the average (42 U.S.C. 415(b)(2)(B)(ii)).
_FIRST_YEAR = 1951
#: 423(c)(2): a disability benefit starts after five full months.
_WAITING_MONTHS = 5
_STEPS = 100_000
_LARGEST_FACTOR = 1_000
_MOST_DIMES_APART = 8


class _Index(NamedTuple):
    """Whole numbers that index and cap pay, each ``scale`` times too large.

    ``by_year`` holds for each year what a cent of pay is worth, and what pay
    at the year's maximum is worth.
    """

    by_year: dict[int, tuple[int, int]]
    scale: int


def _index_to(law: SSAParameters, to: int, through: int) -> _Index:
    """What pay of each year counts in wages of the year ``to``."""
    worth = {}
    try:
        for year in range(_FIRST_YEAR, through + 1):
            share = Fraction(1)
            if year < to:
                share = exact_number(law.nawi[to]) / exact_number(
                    law.nawi[year]
                )
            top = 100 * exact_number(law.wage_base_for(year)) * share
            if share <= 0 or top <= 0:
                raise ValueError("an index or maximum is 0 or less")
            worth[year] = share, top
    except (KeyError, ValueError, ZeroDivisionError) as error:
        raise JoinedRunError(
            "LAW_INCOMPLETE", f"no wage index or maximum for {year}"
        ) from error
    scale = math.lcm(*(x.denominator for pair in worth.values() for x in pair))
    return _Index(
        {
            year: (int(share * scale), int(top * scale))
            for year, (share, top) in worth.items()
        },
        scale,
    )


class _Past:
    """The pay behind one benefit, and the average that a factor gives."""

    def __init__(self, pay: Mapping[int, float], count: int, index: _Index):
        self._pay = {year: exact_number(pay[year]) for year in pay}
        self._count, self._index = count, index

    def cents(self, year: int, steps: int) -> int:
        """The year's pay times ``steps`` / 100,000 in cents, a half up."""
        pay = self._pay[year]
        below = pay.denominator * _STEPS
        return (200 * pay.numerator * steps + below) // (2 * below)

    def average(self, steps: int | None) -> int:
        """The monthly average; None puts each year at its maximum."""
        worth = []
        for year in self._pay:
            cent, top = self._index.by_year[year]
            if steps is not None:
                top = min(top, cent * self.cents(year, steps))
            worth.append(top)
        best = sorted(worth, reverse=True)[: self._count]
        return sum(best) // (1200 * self._count * self._index.scale)


def _smallest(low: int, high: int, enough) -> int:
    """The smallest whole number for which ``enough`` holds; ``high`` does."""
    while low < high:
        middle = (low + high) // 2
        if enough(middle):
            high = middle
        else:
            low = middle + 1
    return low


def _formula_dimes(average: int, bend_points: tuple[int, int]) -> int:
    return int(10 * exact_pia(average, bend_points))


class _Behind(NamedTuple):
    """What a record says about the pay behind it."""

    basis: RecomputationBasis
    through: int
    average: int
    below_dimes: int


def _behind(row, birth_date: date, law: SSAParameters) -> _Behind:
    """The formula's years, the last one that counts, and the average."""

    def bad(what: str) -> JoinedRunError:
        return JoinedRunError("BAD_RECORD", f"a record of the file {what}")

    born, onset, through = cohort_year(birth_date), None, _LAST_YEAR
    first = 0
    if row.kind not in ("retirement", "disability"):
        raise bad(f"is of the kind {row.kind}")
    if not pd.isna(row.first_disability_month):
        first = plain_int(row.first_disability_month)
        onset = (first - _WAITING_MONTHS) // 12
        through = onset - 1
    elif row.kind == "disability":
        raise bad("pays a disability without its first month")
    if max(row.first_month, first) // 12 > _LAST_YEAR + 1:
        raise bad("starts after 2024")
    if row.eligibility_dimes < 0 or (not pd.isna(row.aime) and row.aime < 0):
        raise bad("has an amount below 0")
    try:
        eligible = indexing_year(born, disability_year=onset) + 2
        count = benefit_computation_years(born, disability_year=onset)
    except (ValueError, TypeError) as error:
        raise bad("has dates that the formula doesn't know") from error
    if row.eligibility_year != eligible or eligible < 1983:
        raise bad(
            "has another year of eligibility than its dates give, or one "
            "before 1983"
        )
    if row.first_month // 12 < eligible:
        raise bad("starts before the year of eligibility")
    try:
        points = eligibility_bend_points(eligible, law)
    except InvalidFamilyInput as error:
        raise JoinedRunError(
            "LAW_INCOMPLETE", f"no formula for {eligible}: {error}"
        ) from error
    try:
        basis = RecomputationBasis(
            eligibility_year=eligible,
            indexing_year=eligible - 2,
            computation_years=count,
            bend_points=points,
            entitlement_month=year_month(row.first_month),
        )
    except InvalidFamilyInput as error:
        raise bad(f"doesn't fit the formula: {error}") from error

    dimes = int(row.eligibility_dimes)
    if pd.isna(row.aime):
        # Each dollar of average is worth 15 cents or more.
        average = _smallest(
            *(0, dimes + 2),
            lambda mean: _formula_dimes(mean + 1, points) > dimes,
        )
        lowest, highest = 0, _MOST_DIMES_APART
    else:
        average = int(row.aime)
        lowest, highest = -_MOST_DIMES_APART, 0
    below = dimes - _formula_dimes(average, points)
    if not lowest <= below <= highest:
        raise JoinedRunError(
            "AVERAGE_DISAGREES",
            "a record's average gives another benefit than the record has",
        )
    return _Behind(basis, through, average, below)


def fit_careers(
    past_pay: pd.DataFrame,
    records: pd.DataFrame,
    people: pd.DataFrame,
    law: SSAParameters,
) -> FittedCareers:
    """Scale made-up careers until they give the benefit that the file pays.

    For each worker with a record of the file: the average behind the benefit,
    never one that gives more than the file; the years that count for it; and
    the smallest factor, in steps of 1/100,000, with which the pay of these
    years gives that average. All pay counts as covered here. Of ``people``
    only the birth date is read, and whether its day was drawn. So nothing
    here asks for an arrival: the people of the file are here already.
    Whether a day was drawn matters for the year of 15 alone. The year of 62
    has to be that of the record, which is the law's for every birth date.

    One step moves the average by more than a dollar if the pay that counts
    is above about 1.2 million dollars a year. A step can then pass over the
    average, and the fit is refused as ``AVERAGE_DISAGREES``.

    Pay of 0 stays as it is, and so do years that don't count. A worker keeps
    the old career if a year that counts is unknown (``pay_unknown``), if none
    has pay (``no_pay_to_scale``), if the benefit is too small for any average,
    so that the factor would be 0 (``average_is_zero``), if even the yearly
    maximum in each year with pay gives too little (``career_too_short``), or
    if the factor would be above 1,000 (``factor_above_1000``).
    """
    people = _checked_people(people, birth_only=True)
    pay, _ = _checked_rows("past_pay", past_pay, people)
    _need_a_table(records, "records")
    check_rows("records", records)
    if type(law) is not SSAParameters:
        raise JoinedRunError("LAW_INCOMPLETE", "law must be SSAParameters")
    records = records[_known(records["basis"].isin(["file"]))]
    records = records.sort_values("worker_id", ignore_index=True)
    place = people.index.get_indexer(records["worker_id"])
    _refuse({"PERSON_NOT_LISTED": place < 0})
    births = people.iloc[place][list(_BIRTH)].itertuples(index=False)
    ages_from = people["age_from"].to_numpy()[place].tolist()

    ids, years = pay["person_id"].to_numpy(), pay["year"].to_numpy()
    labor = pay["labor"].to_numpy(copy=True)
    origin = pay["labor_origin"].to_numpy(dtype=object, copy=True)
    note = pay["labor_note"].to_numpy(dtype=object, copy=True)
    indexes: dict[int, _Index] = {}
    fits = []
    for row, born, age_from in zip(
        records.itertuples(index=False), births, ages_from, strict=True
    ):
        behind = _behind(row, date(*map(int, born)), law)
        first = np.searchsorted(ids, row.worker_id, side="left")
        last = np.searchsorted(ids, row.worker_id, side="right")
        # These years count, and no other.
        at = {
            int(year): first + n
            for n, year in enumerate(years[first:last])
            if _FIRST_YEAR <= year <= behind.through
        }
        to = behind.basis.indexing_year
        if to not in indexes:
            indexes[to] = _index_to(law, to, _LAST_YEAR)
        found = _factor(
            {year: float(labor[n]) for year, n in at.items()},
            *(age_from, behind, indexes[to], law),
        )
        if isinstance(found, str):
            fits.append((row.worker_id, np.nan, None, None, found))
            continue
        steps, new = found
        for year, cents in new.items():
            n = at[year]
            labor[n], origin[n], note[n] = cents / 100, "filled", FITTED_NOTE
        fits.append(
            (
                *(row.worker_id, steps / _STEPS),
                *(behind.average, behind.below_dimes, None),
            )
        )
    kinds = {
        "person_id": "int64",
        "factor": "float64",
        "average": "Int64",
        "below_dimes": "Int64",
        "reason": "object",
    }
    return FittedCareers(
        pay.assign(
            labor=labor,
            labor_origin=pd.Series(origin, dtype="object"),
            labor_note=pd.Series(note, dtype="object"),
        ),
        pd.DataFrame(fits, columns=list(kinds)).astype(kinds),
    )


def _factor(
    pay: Mapping[int, float],
    age_from: int,
    behind: _Behind,
    index: _Index,
    law: SSAParameters,
) -> tuple[int, dict[int, int]] | str:
    """The factor in steps and the new pay in cents, or the reason for none."""
    first = max(_FIRST_YEAR, age_from + _FIRST_PAY_AGE)
    wanted = range(first, behind.through + 1)
    if any(math.isnan(pay.get(year, math.nan)) for year in wanted):
        return PAY_UNKNOWN
    pay = {year: dollars for year, dollars in pay.items() if dollars > 0}
    if not pay:
        return "no_pay_to_scale"
    if not behind.average:
        return "average_is_zero"
    past = _Past(pay, behind.basis.computation_years, index)
    if past.average(None) < behind.average:
        return "career_too_short"
    most = _LARGEST_FACTOR * _STEPS
    if past.average(most) < behind.average:
        return "factor_above_1000"
    steps = _smallest(
        0, most, lambda tried: past.average(tried) >= behind.average
    )
    new = {year: past.cents(year, steps) for year in pay}
    history = {
        year: Fraction(new.get(year, 0), 100)
        for year in range(_FIRST_YEAR, behind.through + 1)
    }
    try:
        average = earnings_aime(history, behind.basis, behind.through, law)
    except (InvalidFamilyInput, FamilyConfigurationUnsupported) as error:
        raise JoinedRunError(
            "LAW_INCOMPLETE", f"the law can't give an average: {error}"
        ) from error
    if average != behind.average:
        raise JoinedRunError(
            "AVERAGE_DISAGREES",
            "a fitted career gives another average than the benefit needs",
        )
    return steps, new
