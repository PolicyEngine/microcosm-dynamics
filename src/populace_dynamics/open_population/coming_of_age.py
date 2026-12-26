"""When somebody who came in the run joins its other processes.

The chances of a disability award, the claims, the pay and the weddings of
the model describe the people who were here at the start. So its steps leave
out newcomers: people born in the run, and people who arrive in it. This
module is the one door. For each process the caller names a rule with a
source, or :data:`CLOSED`. No rule has a default. No rule was fitted on
newcomers, so each one is an assumption of the run that uses it.

:func:`admit` runs once a year, at the end of the aging slot: ``year`` and
``age`` are those of the new year, and nobody has married, had a child or
been asked about an award yet. It writes the roster's group "admitted"
(:data:`~populace_dynamics.joined.yearly_table.ROSTER`):

* ``admitted_<process>``: true if the rule has let this newcomer in, and
  false for everybody else. Weddings ask only people born in the run, so an
  arrival has false there.
* ``out_of_domain_<process>``: false for whoever is let in. Nobody else's
  marker changes. A missing cell becomes false, as the steps read it already:
  :func:`~populace_dynamics.engine.entrant_domains.outside_process` keeps a
  newcomer out by the entry kind, whatever the marker says.

``out_of_domain_fertility`` is never cleared here: the births step itself
lets girls in at 15. Being let in isn't being insured, and it says nothing
about whether somebody may be paid.

Nothing is kept between the years. Whoever joins the roster after
:func:`admit`, such as a child of the same year, has to bring false in the
four ``admitted_`` columns. Without it :func:`outside_counts` refuses, and
``outside_process`` too for its three processes. Only an arrival's empty
``admitted_marital`` passes: nobody asks for it.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType

import numpy as np
import pandas as pd

from populace_dynamics.engine.entrant_domains import (
    _real_array,
    _true_flags,
    entrant_mask,
)
from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_BIRTH,
    ENTRY_KIND_COLUMN,
    ENTRY_KIND_IMMIGRANT,
)
from populace_dynamics.engine.forward_earnings import AGE_MIN
from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    month_index,
    person_text,
    plain_int,
)
from populace_dynamics.joined.yearly_table import ROSTER, WORDS
from populace_dynamics.open_population.conventions import (
    OUT_OF_DOMAIN_COLUMNS,
    ConventionSource,
)

__all__ = [
    "ADMITTED_COLUMNS",
    "CLOSED",
    "OUTSIDE_COUNTS",
    "PROCESSES",
    "AdmissionRule",
    "admit",
    "outside_counts",
]

#: The processes that have a door here.
PROCESSES = ("marital", "disability", "claiming", "earnings")
#: The roster's column that says whether a newcomer is in.
ADMITTED_COLUMNS: Mapping[str, str] = MappingProxyType(
    {process: f"admitted_{process}" for process in PROCESSES}
)
#: The columns of :func:`outside_counts`, with their types.
OUTSIDE_COUNTS: Mapping[str, str] = MappingProxyType(
    {
        "year": "int64",
        "process": "object",
        "entry_kind": "object",
        "sex": "object",
        "age": "int64",
        "let_in": "bool",
        "people": "int64",
        "weight": "float64",
    }
)


class _Door(Enum):
    CLOSED = "closed"

    def __repr__(self) -> str:
        return "CLOSED"


#: Said in place of a rule: nobody is let into this process.
CLOSED = _Door.CLOSED


@dataclass(frozen=True, slots=True)
class AdmissionRule:
    """Let a newcomer in from the first year in which both numbers hold.

    ``age`` is the age reached by 31 December. ``years_here`` counts from the
    roster's ``entry_year``, which counts as 0. That's the calendar year of
    the arrival or the birth in the run. The year of entry that a survey
    reports, ``donor_peinusyr``, isn't read.
    """

    age: int
    years_here: int
    source: ConventionSource

    def __post_init__(self) -> None:
        for name in ("age", "years_here"):
            try:
                number = plain_int(getattr(self, name), name)
            except JoinedRunError as error:
                raise JoinedRunError("BAD_RULE", error.detail) from None
            if number < 0:
                raise JoinedRunError("BAD_RULE", f"{name} is below 0")
            object.__setattr__(self, name, number)
        if type(self.source) is not ConventionSource:
            raise JoinedRunError(
                "BAD_RULE", "the source must be a ConventionSource"
            )


def _checked_rules(rules: object) -> dict[str, AdmissionRule | _Door]:
    """The four rules in the order of :data:`PROCESSES`."""
    if not isinstance(rules, Mapping):
        raise JoinedRunError(
            "RULE_MISSING",
            f"rules must name a rule or CLOSED for each of {PROCESSES}",
        )
    rules = dict(rules)
    if "fertility" in rules:
        raise JoinedRunError(
            "UNKNOWN_PROCESS",
            "the births step itself lets girls in at 15, so fertility takes "
            "no rule here",
        )
    unknown = len(rules.keys() - set(PROCESSES))
    if unknown:
        raise JoinedRunError(
            "UNKNOWN_PROCESS",
            f"{unknown} of the names given is or are none of {PROCESSES}",
        )
    without = [
        process
        for process in PROCESSES
        if not isinstance(rules.get(process), AdmissionRule | _Door)
    ]
    if without:
        raise JoinedRunError(
            "RULE_MISSING",
            f"{', '.join(without)}: name an AdmissionRule or CLOSED",
        )
    pay = rules["earnings"]
    if pay is not CLOSED and pay.age < AGE_MIN:
        raise JoinedRunError(
            "BAD_RULE",
            f"the earnings law was fitted from {AGE_MIN} on, not from "
            f"{pay.age}",
        )
    return {process: rules[process] for process in PROCESSES}


# The roster


def _years(table: pd.DataFrame, column: str, rows: np.ndarray) -> np.ndarray:
    """The calendar years that ``column`` has in these rows."""
    years, bad = [], 0
    for cell in table[column].array[rows]:
        try:
            years.append(month_index(cell, 1) // 12)
        except JoinedRunError:
            bad += 1
    if bad:
        raise JoinedRunError(
            "NOT_A_YEAR", f"{column} is no calendar year in {bad} row(s)"
        )
    return np.array(years, dtype="int64")


def _flags(table: pd.DataFrame, column: str) -> np.ndarray:
    """Where a column is true; a missing cell or column is not."""
    try:
        return _true_flags(table, column)
    except ValueError:
        raise JoinedRunError(
            "NOT_A_FLAG", f"{column} must hold true, false or nothing"
        ) from None


def _check_people(table: pd.DataFrame) -> None:
    ids, bad = set(), 0
    for cell in table["person_id"].array:
        try:
            ids.add(person_text(cell))
        except JoinedRunError:
            bad += 1
    if bad:
        raise JoinedRunError(
            "NOT_A_PERSON", f"{bad} row(s) have no whole number of 0 or more"
        )
    if len(ids) < len(table):
        raise JoinedRunError(
            "REPEATED_PERSON",
            f"{len(table) - len(ids)} row(s) repeat a person",
        )


def _newcomers(
    table: object, year: int, columns: tuple[str, ...] = ()
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Which rows came in the run, which were born in it, and their ages.

    The rows of everybody else have the age -1. ``columns`` are those that
    the caller needs besides.
    """
    if not isinstance(table, pd.DataFrame):
        raise JoinedRunError(
            "NOT_A_TABLE", f"a {type(table).__name__} is no table"
        )
    needed = ("person_id", "year", "birth_year", "age", ENTRY_KIND_COLUMN)
    missing = [
        name for name in (*needed, *columns) if name not in table.columns
    ]
    twice = int(table.columns.duplicated().sum())
    if missing or twice:
        raise JoinedRunError(
            "WRONG_COLUMNS",
            f"missing: {', '.join(missing) or 'none'}; {twice} stand twice",
        )
    _check_people(table)
    others = _years(table, "year", np.ones(len(table), dtype=bool)) != year
    if others.any():
        raise JoinedRunError(
            "WRONG_YEAR", f"{others.sum()} row(s) are of another year"
        )
    unknown = int(table[ENTRY_KIND_COLUMN].isna().sum())
    if unknown:
        # The steps would take such a row for somebody of the start.
        raise JoinedRunError(
            "BAD_WORD", f"{unknown} row(s) have no entry_kind"
        )
    try:
        came = entrant_mask(
            table, entry_kinds=(ENTRY_KIND_IMMIGRANT, ENTRY_KIND_BIRTH)
        )
    except ValueError:
        raise JoinedRunError(
            "BAD_WORD", "entry_kind or synthetic_entry can't be read"
        ) from None
    birth = came.copy()
    birth[came] = [
        kind == ENTRY_KIND_BIRTH
        for kind in table[ENTRY_KIND_COLUMN].array[came]
    ]
    age = np.full(len(table), -1, dtype="int64")
    age[came] = year - _years(table, "birth_year", came)
    wrong = 0
    for said, number in zip(table["age"].array[came], age[came], strict=True):
        try:
            wrong += plain_int(said) != number or number < 0
        except JoinedRunError:
            wrong += 1
    if wrong:
        raise JoinedRunError(
            "WRONG_AGE",
            f"{wrong} newcomer(s) haven't the age that they reach in {year}",
        )
    return came, birth, age


def _years_here(
    table: pd.DataFrame,
    year: int,
    came: np.ndarray,
    birth: np.ndarray,
    age: np.ndarray,
) -> np.ndarray:
    """The years since each newcomer's arrival or birth; -1 for others."""
    here = np.full(len(table), -1, dtype="int64")
    if not came.any():
        return here
    unknown = int(came.sum())
    if "entry_year" in table.columns:
        unknown = int(table["entry_year"].isna().to_numpy()[came].sum())
    if unknown:
        raise JoinedRunError(
            "ENTRY_YEAR_MISSING", f"{unknown} newcomer(s) have no entry_year"
        )
    here[came] = year - _years(table, "entry_year", came)
    # Nobody arrives before birth or stands here before the arrival.
    wrong = came & ((here < 0) | (here > age) | (birth & (here != age)))
    if wrong.any():
        raise JoinedRunError(
            "WRONG_ENTRY_YEAR",
            f"{wrong.sum()} newcomer(s) have an entry_year after {year}, "
            "before their birth, or beside the birth in the run",
        )
    return here


# The door


def admit(
    table: pd.DataFrame,
    year: int,
    rules: Mapping[str, AdmissionRule | _Door],
) -> pd.DataFrame:
    """The roster of ``year`` with the answer for each newcomer.

    ``rules`` maps each of :data:`PROCESSES` to an :class:`AdmissionRule` or
    to :data:`CLOSED`. Every column that isn't in the roster's group
    "admitted" stays as it is, and so does ``table``.

    Age and years here only grow, so whoever is in stays in. Somebody who is
    let in already and whom these rules leave outside is refused
    (``LET_IN_AND_OUT_AGAIN``).
    """
    year = month_index(year, 1) // 12
    laws = _checked_rules(rules)
    came, birth, age = _newcomers(table, year)
    here = _years_here(table, year, came, birth, age)
    fertility = OUT_OF_DOMAIN_COLUMNS["fertility"]
    cells = {fertility: _flags(table, fertility)}
    lost = {}
    for process, law in laws.items():
        column = ADMITTED_COLUMNS[process]
        marker = OUT_OF_DOMAIN_COLUMNS[process]
        let_in = np.zeros(len(table), dtype=bool)
        if law is not CLOSED:
            asked = birth if process == "marital" else came
            let_in = asked & (age >= law.age) & (here >= law.years_here)
        lost[process] = _flags(table, column) & ~let_in
        cells[column] = let_in
        cells[marker] = _flags(table, marker) & ~let_in
    out_again = np.logical_or.reduce(list(lost.values()))
    if out_again.any():
        named = [process for process, rows in lost.items() if rows.any()]
        raise JoinedRunError(
            "LET_IN_AND_OUT_AGAIN",
            f"{out_again.sum()} person(s) are let in already, and these "
            f"rules leave them outside {', '.join(named)}",
        )
    out = table.copy()
    for column in ROSTER["admitted"]:
        out[column] = cells[column]
    return out


def _answers(
    table: pd.DataFrame, process: str, asked: np.ndarray
) -> np.ndarray:
    """Whether each of these newcomers is in; no answer is refused."""
    column = ADMITTED_COLUMNS[process]
    let_in = _flags(table, column)
    unsaid = int(asked.sum())
    if column in table.columns:
        unsaid = int(table[column].isna().to_numpy()[asked].sum())
    if unsaid:
        raise JoinedRunError(
            "ADMISSION_MISSING", f"{unsaid} newcomer(s) have no {column}"
        )
    both = asked & let_in & _flags(table, OUT_OF_DOMAIN_COLUMNS[process])
    if both.any():
        raise JoinedRunError(
            "ADMISSION_CONTRADICTED",
            f"{both.sum()} newcomer(s) have {column} true beside a true "
            f"{OUT_OF_DOMAIN_COLUMNS[process]}",
        )
    return let_in[asked]


def outside_counts(table: pd.DataFrame, year: int) -> pd.DataFrame:
    """Count the newcomers of ``year`` who are in, and those still outside.

    A row for each process, entry kind, sex, age and answer that occurs, with
    people and weight. "marital" counts only people born in the run. The
    people of the start aren't counted.
    """
    year = month_index(year, 1) // 12
    came, birth, age = _newcomers(table, year, ("sex", "weight"))
    sex = table["sex"].array[came]
    unknown = sum(
        not isinstance(word, str) or word not in WORDS["roster"]["sex"]
        for word in sex
    )
    if unknown:
        raise JoinedRunError(
            "BAD_WORD", f"the sex of {unknown} newcomer(s) is unknown"
        )
    try:
        weight = _real_array(table["weight"].array[came], "weight")
    except ValueError:
        weight = np.zeros(1)
    if (weight <= 0).any():
        raise JoinedRunError(
            "BAD_WEIGHT", "a newcomer's weight must be a number above 0"
        )
    facts = list(
        zip(
            np.where(birth[came], ENTRY_KIND_BIRTH, ENTRY_KIND_IMMIGRANT),
            sex,
            age[came].tolist(),
            weight.tolist(),
            strict=True,
        )
    )
    found = defaultdict(list)
    for place, process in enumerate(PROCESSES):
        asked = birth if process == "marital" else came
        answers = np.zeros(len(table), dtype=bool)
        answers[asked] = _answers(table, process, asked)
        for (kind, word, years, amount), let_in, counted in zip(
            facts, answers[came].tolist(), asked[came], strict=True
        ):
            if counted:
                cell = (place, str(kind), word, years, let_in)
                found[cell].append(amount)
    rows = [
        # The sum doesn't depend on the order of the rows.
        (year, PROCESSES[place], *cell, len(amounts), math.fsum(amounts))
        for (place, *cell), amounts in sorted(found.items())
    ]
    return pd.DataFrame(rows, columns=list(OUTSIDE_COUNTS)).astype(
        dict(OUTSIDE_COUNTS)
    )
