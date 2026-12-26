"""Where people were born, when they came, and a newcomer's first cells.

The roster's group "origins" says who was born abroad, who is a citizen and
how many children a woman has had, and a row that comes in by a birth or an
arrival lacks most of its cells. Four functions fill both gaps, by rules that
the caller names. The first three count whom each rule touched.

* :func:`origins_2024` reads a survey's codes for the roster of 2024. What a
  code means is the caller's to say, in :class:`CodeLists`.
* :func:`births_so_far` fills the number of births. Below 50 a survey shows
  the children at home and no others, so :class:`BirthsRule` says up to which
  age they stand for all births, and how many the other women have had.
* :func:`newborn_facts` completes the children of a year, right after
  :func:`~populace_dynamics.open_population.newborn.append_newborn_packet`.
  Their months come from the book of events and are never drawn here.
* :func:`arrival_facts` completes the arrivals of a schedule. It adds columns
  and changes none, as an arrival plan's ``link`` has to.

:data:`FIRST_CELLS` holds what every newcomer has in the other groups of the
roster. The groups core, marriage, parents and origins are always filled.

**Draws** come from :func:`~populace_dynamics.joined.lives_book.word`, by the
person's id, so neither the order of the rows nor another person moves one.

**What stays as it is.** A child's own columns of the packet stay, with one
addition: a parent who died in the year of the birth. The packet names him
under ``deceased_parent_person_id`` alone, and the roster has no such column.
Here he becomes the second parent, because the child has a right on his record
(42 U.S.C. 402(d)) and the roster keeps the ids of dead parents anyway.

A refusal is a :class:`~populace_dynamics.joined.run_calendar.JoinedRunError`
that gives numbers of people and no ids.
"""

from __future__ import annotations

import math
import operator
from calendar import monthrange
from collections import Counter
from collections.abc import Iterable, Mapping, MutableMapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction
from itertools import accumulate
from types import MappingProxyType

import numpy as np
import pandas as pd

from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_BIRTH,
    EntrantSchedule,
)
from populace_dynamics.joined.lives_book import _checked_draw, word
from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    exact_number,
    person_text,
    plain_int,
)
from populace_dynamics.joined.yearly_table import (
    _TEXT,
    ROSTER,
    WORDS,
    _bad_words,
    _check_columns,
    _check_table,
    _known,
    _refuse,
)
from populace_dynamics.open_population.conventions import (
    OUT_OF_DOMAIN_COLUMNS,
    ConventionSource,
)
from populace_dynamics.open_population.newborn import (
    DECEASED_PARENT_COLUMN,
    UNLINKED_PARTNER_DIED,
)

__all__ = [
    "EVEN",
    "FIRST_CELLS",
    "BirthsRule",
    "CodeLists",
    "Filled",
    "arrival_facts",
    "births_so_far",
    "newborn_facts",
    "origins_2024",
]

#: Each year of a span has the same chance.
EVEN = "even"
_START = 2024
_UNKNOWN = "unknown"
_BY_BIRTH = "citizen_by_birth"
#: The stratum of the start's people and of arrivals: nobody is in an
#: institution.
_HOUSEHOLD = "household"
_FIRST_BIRTH, _LAST_BIRTH = 15, 49
#: The groups that the functions fill themselves.
_OWN = ("core", "marriage", "parents", "origins")
_PARENTS = ("parent_person_id", "second_parent_person_id")
_BIRTH_DATE = ("birth_month", "birth_day", "birth_date_drawn")
_MARKERS = tuple(OUT_OF_DOMAIN_COLUMNS.values())
#: The types of columns that can't have a missing cell.
_FULL = ("int64", "bool", "text")


def _lines(
    groups: Mapping[str, Mapping[str, str]],
) -> Mapping[str, Mapping[str, object]]:
    """:data:`FIRST_CELLS` for a roster with these groups."""
    cells: dict[str, dict[str, object]] = {
        "disability": {
            "di_entitled": False,
            "di_award_year": None,
            "di_award_age": None,
            "di_recovery_year": None,
            "di_conversion_year": None,
            "di_converted": False,
            "di_event": "none",
        },
        "claims": {
            "claim_plan": None,
            "claim_age_months": None,
            "claim_at_fra": None,
            "claimed": False,
            "claim_year": None,
        },
        "pay": {"earnings": 0.0},
        "pay_memory": {
            # So a 0 in "earnings" isn't a known 0.
            "earnings_domain": False,
            "gen_earn_w2": None,
            "gen_earn_w4": None,
            "u_w": None,
            "realized_earn_2014": None,
            "realized_earn_2012": None,
        },
    }
    # Groups that the roster gets later have a line once they are there.
    if "pay_law" in groups:
        cells["pay_law"] = {
            name: "nobody"
            for name, kind in groups["pay_law"].items()
            if kind == "text"
        }
    if "couple" in groups:
        cells["couple"] = dict.fromkeys(groups["couple"])
    if "admitted" in groups:
        cells["admitted"] = {
            name: False
            for name in groups["admitted"]
            if name.startswith("admitted_")
        }
    return MappingProxyType(
        {group: MappingProxyType(line) for group, line in cells.items()}
    )


#: What every newcomer has in the groups that the functions don't fill
#: themselves: group, column and cell, with None for a missing one. The
#: markers ``out_of_domain_`` aren't here, because a child's differ from an
#: arrival's.
FIRST_CELLS = _lines(ROSTER)


# What the caller names


def _need(value: object, kind: type, what: str) -> None:
    if not isinstance(value, kind):
        raise JoinedRunError(
            "WRONG_ARGUMENT",
            f"{what} must be a {kind.__name__}, not {type(value).__name__}",
        )


def _need_mapping(value: object, what: str, kind: type = Mapping) -> None:
    if not isinstance(value, kind):
        raise JoinedRunError(
            "NOT_A_MAPPING",
            f"{what} must be a mapping, not {type(value).__name__}",
        )


def _need_source(source: object) -> None:
    if not isinstance(source, ConventionSource):
        raise JoinedRunError(
            "SOURCE_MISSING",
            f"a ConventionSource is needed, not {type(source).__name__}",
        )


@dataclass(frozen=True)
class CodeLists:
    """What a survey's codes mean.

    ``foreign_born`` says of a code whether it's born abroad, ``citizenship``
    gives one of the roster's words, ``race`` any word, and ``entry_years``
    the first and the last year of entry, or None for "born here".
    """

    foreign_born: Mapping[int, bool]
    citizenship: Mapping[int, str]
    entry_years: Mapping[int, tuple[int, int] | None]
    race: Mapping[int, str]
    source: ConventionSource

    def __post_init__(self) -> None:
        for name, read in (
            ("foreign_born", _flag),
            ("citizenship", _citizenship),
            ("entry_years", _span),
            ("race", _word),
        ):
            given = getattr(self, name)
            _need_mapping(given, name)
            meanings = {}
            for code, meaning in given.items():
                meanings[plain_int(code, f"a code of {name}")] = read(
                    meaning, name
                )
            object.__setattr__(self, name, MappingProxyType(meanings))
        _need_source(self.source)


def _bad_list(name: str, wanted: str) -> JoinedRunError:
    return JoinedRunError("BAD_CODE_LIST", f"{name} needs {wanted}")


def _flag(meaning: object, name: str) -> bool:
    if not isinstance(meaning, (bool, np.bool_)):
        raise _bad_list(name, "true or false for each code")
    return bool(meaning)


def _word(meaning: object, name: str) -> str:
    if not isinstance(meaning, str) or not meaning.strip():
        raise _bad_list(name, "a word for each code")
    return str(meaning)


def _citizenship(meaning: object, name: str) -> str:
    words = WORDS["roster"]["citizenship"]
    if not isinstance(meaning, str) or meaning not in words:
        raise _bad_list(name, f"one of {', '.join(words)} for each code")
    return str(meaning)


def _span(meaning: object, name: str) -> tuple[int, int] | None:
    if meaning is None:
        return None
    if not isinstance(meaning, (tuple, list)) or len(meaning) != 2:
        raise _bad_list(name, "a first and a last year, or None")
    first, last = (plain_int(year, "a year of entry") for year in meaning)
    if not 1 <= first <= last:
        raise _bad_list(name, "years in their order")
    return first, last


@dataclass(frozen=True)
class BirthsRule:
    """Whose number of births is counted, and what the others get.

    Up to the age ``counts_to`` the children in the table stand for all
    births. ``shares`` gives the share of women with each number of births,
    together 1, for the women whose number nobody can count.
    """

    counts_to: int
    shares: Mapping[int, Fraction]
    source: ConventionSource

    def __post_init__(self) -> None:
        counts_to = plain_int(self.counts_to, "counts_to")
        if not _FIRST_BIRTH <= counts_to <= _LAST_BIRTH:
            raise JoinedRunError(
                "BAD_SHARES",
                f"counts_to is outside {_FIRST_BIRTH} to {_LAST_BIRTH}",
            )
        _need_mapping(self.shares, "shares")
        shares = {
            plain_int(births, "a number of births"): exact_number(
                share, "a share"
            )
            for births, share in self.shares.items()
        }
        if (
            min(shares, default=0) < 0
            or min(shares.values(), default=0) < 0
            or sum(shares.values()) != 1
        ):
            raise JoinedRunError(
                "BAD_SHARES",
                "shares are 0 or more, for numbers from 0 on, and add up to 1",
            )
        _need_source(self.source)
        object.__setattr__(self, "counts_to", counts_to)
        shares = MappingProxyType(dict(sorted(shares.items())))
        object.__setattr__(self, "shares", shares)


@dataclass(frozen=True, eq=False)
class Filled:
    """The table with its new cells, and whom each rule touched.

    ``counts`` has a row for each rule: ``word``, ``people`` and ``weight``,
    their weights together. A rule that touched nobody has 0.
    """

    table: pd.DataFrame
    counts: pd.DataFrame


def _counts(
    touched: Mapping[str, Sequence[int]], weight: np.ndarray
) -> pd.DataFrame:
    """The counts of the rows, by their places, that each rule touched."""
    rows = []
    for name, places in touched.items():
        those = weight[np.asarray(places, dtype=np.int64)]
        # The order of the rows doesn't move the last digit of an fsum.
        rows.append((name, len(those), math.fsum(those)))
    return pd.DataFrame(rows, columns=["word", "people", "weight"]).astype(
        {"word": "object", "people": "int64", "weight": "float64"}
    )


# Reading a table


def _people(cells: pd.Series) -> list[int | None]:
    """The ids of a column as plain numbers, with None for a missing one.

    Every cell passes ``person_text``. In a column of whole numbers it's
    enough to ask it of the smallest and of the largest.
    """
    gone = cells.isna().to_numpy(dtype=bool)
    if str(cells.dtype) in ("int64", "Int64"):
        there = cells[~gone]
        for edge in (there.min(), there.max()) if len(there) else ():
            person_text(edge)
    else:
        for cell, missing in zip(cells, gone, strict=True):
            if not missing:
                person_text(cell)
    values = cells.astype("object").tolist()
    return [
        None if missing else operator.index(value)
        for value, missing in zip(values, gone, strict=True)
    ]


def _persons(cells: pd.Series) -> list[int]:
    """The ids of the people whose rows these are, each one once."""
    people = _people(cells)
    if None in people:
        person_text(None)
    _refuse({"REPEATED_PERSON": pd.Series(people, dtype="int64").duplicated()})
    return people


def _read(table: pd.DataFrame, columns: Mapping[str, tuple[str, ...]]) -> None:
    """Refuse a table that lacks a column, or has it in another type."""
    _check_table(table)
    _check_columns(table, {}, only=False)
    wrong = [
        name
        for name, types in columns.items()
        if name not in table or str(table[name].dtype) not in types
    ]
    if wrong:
        raise JoinedRunError(
            "WRONG_COLUMNS",
            f"missing or of another type: {', '.join(sorted(wrong))}",
        )


def _types(kind: str) -> tuple[str, ...]:
    """The types in which a column of this kind comes.

    The newborn packet widens whole numbers and flags to pandas' types with
    missing cells.
    """
    if kind.startswith("text"):
        return _TEXT
    return {
        "int64": ("int64", "Int64"),
        "Int64": ("int64", "Int64"),
        "bool": ("bool", "boolean"),
        "boolean": ("bool", "boolean"),
    }.get(kind, (kind,))


def _whole(cells: pd.Series, name: str) -> list[int]:
    """A column of whole numbers without a missing one."""
    _refuse({f"CELL_MISSING ({name})": cells.isna()})
    return cells.astype("int64").tolist()


def _weights(table: pd.DataFrame) -> np.ndarray:
    weight = table["weight"]
    _refuse({"BAD_WEIGHT": ~(np.isfinite(weight) & (weight > 0))})
    return weight.to_numpy(dtype=np.float64)


def _meanings(
    cells: pd.Series, meanings: Mapping[int, object], name: str
) -> list[object]:
    """What the codes of a column mean; a missing one isn't on the list."""
    gone = cells.isna().to_numpy(dtype=bool)
    codes = [
        None if missing else code
        for code, missing in zip(
            cells.astype("object").tolist(), gone, strict=True
        )
    ]
    _refuse(
        {f"CODE_NOT_LISTED ({name})": [code not in meanings for code in codes]}
    )
    return [meanings[code] for code in codes]


def _check_words(name: str, cells: Iterable[str]) -> None:
    """Refuse a blank text, or one that isn't among the roster's words."""
    table = pd.DataFrame({name: pd.Series(list(cells), dtype="object")})
    _refuse(_bad_words(table, {name: "text"}, WORDS["roster"]))


def _contradicted(
    citizenship: Iterable[str], abroad: Iterable[bool]
) -> list[bool]:
    """Who was naturalized or is no citizen, but was born here."""
    return [
        status in ("naturalized", "not_a_citizen") and not away
        for status, away in zip(citizenship, abroad, strict=True)
    ]


def _column(name: str, cells: Iterable[object], index: pd.Index) -> pd.Series:
    """A new column of the roster, in its type.

    It's a Series, because pandas turns a bare array of words into its own
    text type when a table takes it.
    """
    kind = next(line[name] for line in ROSTER.values() if name in line)
    return pd.Series(
        list(cells),
        index=index,
        dtype="object" if kind.startswith("text") else kind,
    )


def _with(table: pd.DataFrame, cells: Mapping[str, Iterable]) -> pd.DataFrame:
    """The table with new columns, whatever the labels of its rows."""
    return table.assign(
        **{
            name: _column(name, column, table.index)
            for name, column in cells.items()
        }
    )


# The start


def origins_2024(
    roster: pd.DataFrame,
    persons: pd.DataFrame,
    code_lists: CodeLists,
    *,
    span_rule: str,
    education_from: int,
    seed: int,
    draw: int = 0,
) -> Filled:
    """The roster of 2024 with the group "origins"; ``parity`` is missing.

    ``persons`` has the codes of each person: ``cps_nativity_code``,
    ``cps_citizenship_code`` and ``cps_year_of_entry_code``, and if they're
    known ``cps_educational_attainment`` and ``race_code``. Without such a
    column, or in a row that lacks the cell, the word is "unknown". Rows of
    people who aren't in the roster are left out.

    The survey gives a span of years of entry. It's cut to the years from the
    birth to 2024, and by :data:`EVEN` each year that's left has the same
    chance. If the span ends before the birth, the year is that of the birth,
    counted as ``entry_before_birth``. A span that begins after 2024
    contradicts the roster and is refused.

    Education is unknown for whoever is younger than ``education_from``,
    because their schooling goes on.
    """
    _need(code_lists, CodeLists, "code_lists")
    if not isinstance(span_rule, str) or span_rule != EVEN:
        raise JoinedRunError("UNKNOWN_RULE", f"the one rule is {EVEN!r}")
    education_from = plain_int(education_from, "education_from")
    seed, draw = plain_int(seed, "seed"), _checked_draw(draw)
    core = ("person_id", "year", "birth_year", "age", "weight")
    _read(roster, {name: (ROSTER["core"][name],) for name in core})
    there = [name for name in ROSTER["origins"] if name in roster]
    if there:
        raise JoinedRunError(
            "WRONG_COLUMNS", f"there already: {', '.join(there)}"
        )
    codes = ("nativity", "citizenship", "year_of_entry")
    columns = {
        "person_id": ("int64",),
        **{f"cps_{name}_code": ("int64",) for name in codes},
        "cps_educational_attainment": _TEXT,
        "race_code": ("Int64",),
    }
    optional = ("cps_educational_attainment", "race_code")
    _check_table(persons)
    _read(
        persons,
        {
            name: types
            for name, types in columns.items()
            if name in persons or name not in optional
        },
    )

    people = _persons(roster["person_id"])
    listed = {
        person: place
        for place, person in enumerate(_persons(persons["person_id"]))
    }
    _refuse({"NOT_THE_START": roster["year"] != _START})
    age = roster["age"]
    _refuse(
        {"WRONG_AGE": (age != _START - roster["birth_year"]) | (age < 0)}
    )
    _refuse({"PERSON_NOT_LISTED": [one not in listed for one in people]})
    weight = _weights(roster)
    persons = persons.iloc[[listed[person] for person in people]]

    abroad, citizenship, spans = (
        _meanings(persons[f"cps_{name}_code"], meanings, name)
        for name, meanings in zip(
            codes,
            (
                code_lists.foreign_born,
                code_lists.citizenship,
                code_lists.entry_years,
            ),
            strict=True,
        )
    )
    _refuse(
        {
            "ORIGIN_CONTRADICTED (citizenship)": _contradicted(
                citizenship, abroad
            ),
            "ORIGIN_CONTRADICTED (born abroad, but no year of entry)": [
                away and span is None
                for away, span in zip(abroad, spans, strict=True)
            ],
            f"ORIGIN_CONTRADICTED (came after {_START})": [
                span is not None and span[0] > _START for span in spans
            ],
        }
    )

    entry: list[int | None] = []
    drawn, early = [], []
    born = roster["birth_year"].tolist()
    for place, (person, birth, span) in enumerate(
        zip(people, born, spans, strict=True)
    ):
        if span is None:
            entry.append(None)
            continue
        first, last = max(span[0], birth), min(span[1], _START)
        years = last - first + 1
        if years < 1:
            entry.append(birth)
            early.append(place)
            continue
        number = word(seed, "entry_year", person, draw=draw)
        entry.append(first + (number * years >> 64))
        if years > 1:
            drawn.append(place)

    education = _optional(persons, "cps_educational_attainment")
    _check_words("education", [cell for cell in education if cell is not None])
    education = [
        _UNKNOWN if cell is None or age < education_from else cell
        for cell, age in zip(education, age.tolist(), strict=True)
    ]
    race = [_UNKNOWN] * len(people)
    if "race_code" in persons:
        known = persons["race_code"].notna().to_numpy()
        meanings = iter(
            _meanings(
                persons["race_code"][known], code_lists.race, "race_code"
            )
        )
        race = [next(meanings) if one else _UNKNOWN for one in known]

    table = _with(
        roster,
        {
            "foreign_born": abroad,
            "entry_year": entry,
            "citizenship": citizenship,
            "education": education,
            "race_hispanic_origin": race,
            "stratum": [_HOUSEHOLD] * len(people),
            "parity": [None] * len(people),
        },
    )
    touched = {
        "entry_drawn": drawn,
        "entry_before_birth": early,
        "education_unknown": _unknown(education),
        "race_unknown": _unknown(race),
    }
    return Filled(table, _counts(touched, weight))


def _optional(table: pd.DataFrame, name: str) -> list[object]:
    """A column that can be absent, with None for a missing cell."""
    if name not in table:
        return [None] * len(table)
    cells = table[name]
    return cells.astype("object").where(cells.notna(), None).tolist()


def _unknown(cells: list[str]) -> list[int]:
    return [place for place, cell in enumerate(cells) if cell == _UNKNOWN]


# Births so far


def births_so_far(
    table: pd.DataFrame,
    rule: BirthsRule,
    *,
    step_pairs: pd.DataFrame,
    seed: int,
    draw: int = 0,
) -> Filled:
    """The table with ``parity`` where it's missing and a woman has one.

    The table is the roster at the start, or a cohort of arrivals. A girl
    under 15 has 0. Women of 50 or over and men have none, and theirs stay
    missing. ``step_pairs`` has ``person_id`` and ``parent_person_id`` of
    children who weren't born to that parent. A pair of which one isn't in
    the table changes nothing.

    Her children are the rows that name her as a parent, less the step pairs.
    Up to ``rule.counts_to`` their number is her births, ``counted``, unless
    somebody under 18 in her home, 15 to 49 years younger than she, has no
    known parent and could be hers. A parent of whom a step pair says that
    the child isn't his is no known parent. Such a woman,
    ``drawn_possible_child``, and every woman above that age, ``drawn_older``,
    gets a number from ``rule.shares``, among those that aren't below her
    children in the table. If no share is left, it's the number of her
    children.

    A girl under 15 whom a child names as a parent has 0 all the same, and is
    counted as ``girl_with_a_child``.
    """
    _need(rule, BirthsRule, "rule")
    seed, draw = plain_int(seed, "seed"), _checked_draw(draw)
    _need_home(table, ("household_id", *_PARENTS))
    whole = _types("int64")
    _read(
        table,
        {
            "person_id": whole,
            "age": whole,
            "sex": _TEXT,
            "weight": ("float64",),
            "household_id": whole,
            **({"parity": whole} if "parity" in table else {}),
        },
    )
    people = _persons(table["person_id"])
    links = [_people(table[name]) for name in _PARENTS]
    step = _step_pairs(step_pairs)
    _check_words("sex", table["sex"])
    weight = _weights(table)
    ages = _whole(table["age"], "age")
    homes = table["household_id"].astype("int64").tolist()

    own = Counter()
    could_be_hers: dict[int, list[tuple[int, int]]] = {}
    for child, age, home, *named in zip(
        people, ages, homes, *links, strict=True
    ):
        parents = {
            parent
            for parent in named
            if parent is not None and (child, parent) not in step
        }
        own.update(parents)
        if age < 18 and not parents:
            could_be_hers.setdefault(home, []).append((child, age))

    parity = _optional(table, "parity")
    touched: dict[str, list[int]] = {
        "counted": [],
        "drawn_possible_child": [],
        "drawn_older": [],
        "girl_with_a_child": [],
    }
    left: dict[int, list[tuple[int, Fraction]]] = {}
    for place, (person, sex, age, home) in enumerate(
        zip(people, table["sex"], ages, homes, strict=True)
    ):
        if parity[place] is not None or sex != "female" or age > _LAST_BIRTH:
            continue
        children = own[person]
        if age < _FIRST_BIRTH:
            parity[place] = 0
            if children:
                touched["girl_with_a_child"].append(place)
            continue
        found = "drawn_older"
        if age <= rule.counts_to:
            possible = any(
                _FIRST_BIRTH <= age - younger <= _LAST_BIRTH
                and (child, person) not in step
                for child, younger in could_be_hers.get(home, ())
            )
            found = "drawn_possible_child" if possible else "counted"
        touched[found].append(place)
        if found == "counted":
            parity[place] = children
            continue
        if children not in left:
            left[children] = _running(rule.shares, children)
        number = word(seed, "births_so_far", person, draw=draw)
        parity[place] = next(
            (n for n, share in left[children] if share > number), children
        )
    return Filled(_with(table, {"parity": parity}), _counts(touched, weight))


def _running(
    shares: Mapping[int, Fraction], least: int
) -> list[tuple[int, Fraction]]:
    """The running shares of the numbers from ``least`` on.

    They are counted in 1 / 2^64, the unit of a ``word``.
    """
    left = [(n, share) for n, share in shares.items() if n >= least and share]
    total = sum(share for _, share in left)
    running = accumulate(share for _, share in left)
    return [
        (n, share / total * 2**64)
        for (n, _), share in zip(left, running, strict=True)
    ]


def _step_pairs(table: pd.DataFrame) -> set[tuple[int, int]]:
    """The children and the parents to whom they weren't born."""
    _check_table(table)
    names = ("person_id", "parent_person_id")
    lacking = [name for name in names if name not in table]
    if lacking:
        raise JoinedRunError(
            "WRONG_COLUMNS", f"step_pairs lacks {', '.join(lacking)}"
        )
    _check_columns(table, {}, only=False)
    columns = [_people(table[name]) for name in names]
    if any(None in column for column in columns):
        person_text(None)
    pairs = pd.DataFrame(dict(zip(names, columns, strict=True)))
    _refuse({"REPEATED_PERSON (step_pairs)": pairs.duplicated()})
    return set(zip(*columns, strict=True))


def _need_home(table: pd.DataFrame, columns: Iterable[str]) -> None:
    """Refuse a table of people whose homes and relatives nobody gave."""
    _check_table(table)
    lacking = [name for name in columns if name not in table]
    if lacking:
        raise JoinedRunError(
            "HOME_MISSING", f"the table lacks {', '.join(lacking)}"
        )
    _check_columns(table, {}, only=False)
    _refuse(
        {
            f"HOME_MISSING ({name})": table[name].isna()
            for name in columns
            if name in ("household_id", "marital_status")
        }
    )


# Newcomers


def _others(groups: Iterable[str]) -> tuple[str, ...]:
    """The groups whose cells come from :data:`FIRST_CELLS`."""
    if isinstance(groups, str) or not isinstance(groups, Iterable):
        raise JoinedRunError(
            "GROUP_WITHOUT_CELLS",
            f"a tuple of groups is needed, not {type(groups).__name__}",
        )
    groups = tuple(groups)
    unknown = sum(
        not isinstance(group, str)
        or group not in ROSTER
        or group not in (*_OWN, *FIRST_CELLS)
        for group in groups
    )
    if unknown:
        raise JoinedRunError(
            "GROUP_WITHOUT_CELLS",
            f"{unknown} group(s) for which nobody says what a newcomer has",
        )
    others = tuple(
        group for group in ROSTER if group in groups and group not in _OWN
    )
    lacking = sorted(
        name
        for group in others
        for name, kind in ROSTER[group].items()
        if not (group == "admitted" and name in _MARKERS)
        and (
            name not in FIRST_CELLS[group]
            # pandas would write a missing flag as false.
            or (FIRST_CELLS[group][name] is None and kind in _FULL)
        )
    )
    if lacking:
        raise JoinedRunError(
            "GROUP_WITHOUT_CELLS",
            f"nobody says what a newcomer has in {', '.join(lacking)}",
        )
    return others


def newborn_facts(
    table: pd.DataFrame,
    months: Mapping[int, int],
    *,
    groups: Iterable[str],
    seed: int,
    draw: int = 0,
) -> Filled:
    """The year's table with the facts of its newborn children.

    It runs right after the newborn packet, which knows their parents, home,
    weight, sex and ``parity``. ``months`` gives for each child of the year
    the month that the book of events gave, 12 x year + month - 1. The day is
    drawn. A child has the race and the stratum of the mother. Before the
    year's first birth the caller adds the year's arrivals to the book,
    because it refuses a birth to a mother whom it doesn't know.

    A child whose other parent died this year gets that parent as the second
    one, counted as ``partner_died_in_birth_year``.

    ``groups`` are the roster's. Core, marriage, parents and origins are
    filled whether they are named or not. Every column of these groups gets
    its own type back, because the packet widens whole numbers and flags.
    Other columns stay as they are.
    """
    others = _others(groups)
    seed, draw = plain_int(seed, "seed"), _checked_draw(draw)
    _need_mapping(months, "months")
    months = {
        int(person_text(child)): plain_int(month, "the month of a birth")
        for child, month in months.items()
    }
    kinds = {
        name: kind
        for group in (*_OWN, *others)
        for name, kind in ROSTER[group].items()
    }
    _read(table, {name: _types(kind) for name, kind in kinds.items()})
    people = _persons(table["person_id"])
    weight = _weights(table)
    years = set(_whole(table["year"], "year"))
    if len(years) > 1:
        raise JoinedRunError("WRONG_YEAR", "rows of more than one year")
    year = years.pop() if years else None

    entered = table["entry_kind"]
    new = _known(table["birth_year"] == year) & (
        entered.isna().to_numpy() | _known(entered == ENTRY_KIND_BIRTH)
    )
    places = np.flatnonzero(new)
    children = [people[place] for place in places]
    alone = len(set(children) - months.keys())
    unborn = len(months.keys() - set(children))
    if alone or unborn:
        raise JoinedRunError(
            "NEWBORN_NOT_LISTED",
            f"{alone} child(ren) of the year without a month, and {unborn} "
            "month(s) without a child of the year",
        )
    months = [months[child] for child in children]
    _refuse({"MONTH_DISAGREES": [month // 12 != year for month in months]})

    days = [
        1
        + (
            word(seed, "birth_day", child, draw=draw)
            * monthrange(year, month % 12 + 1)[1]
            >> 64
        )
        for child, month in zip(children, months, strict=True)
    ]
    born = table.iloc[places]
    row_of = {person: place for place, person in enumerate(people)}
    mothers = [row_of.get(one) for one in _people(born["parent_person_id"])]
    _refuse(
        {"UNKNOWN_PERSON (the mother)": [place is None for place in mothers]}
    )
    second, late = _second_parents(born)
    count = len(children)
    cells: dict[str, list] = {
        "birth_month": [month % 12 + 1 for month in months],
        "birth_day": days,
        "birth_date_drawn": [True] * count,
        "entry_kind": [ENTRY_KIND_BIRTH] * count,
        "marital_status": ["never_married"] * count,
        **{
            name: [None] * count
            for name in ROSTER["marriage"]
            if name != "marital_status"
        },
        "second_parent_person_id": second,
        "foreign_born": [False] * count,
        "entry_year": [year] * count,
        "citizenship": [_BY_BIRTH] * count,
        "education": [_UNKNOWN] * count,
        **{
            name: _optional(table.iloc[mothers], name)
            for name in ("race_hispanic_origin", "stratum")
        },
        **{
            name: [cell] * count
            for group in others
            for name, cell in FIRST_CELLS[group].items()
        },
    }
    out = table.assign(
        **{
            name: _own_type(table[name], kind, places, cells.get(name))
            for name, kind in kinds.items()
        }
    )
    touched = {"born": places, UNLINKED_PARTNER_DIED: places[late]}
    return Filled(out, _counts(touched, weight))


def _second_parents(born: pd.DataFrame) -> tuple[list, np.ndarray]:
    """The children's second parents, and which of them died this year."""
    second = _people(born["second_parent_person_id"])
    late = np.zeros(len(born), dtype=bool)
    if not len(born):
        return second, late
    if DECEASED_PARENT_COLUMN not in born:
        # Without the packet's column nobody knows of a parent's death.
        raise JoinedRunError(
            "WRONG_COLUMNS", f"the table lacks {DECEASED_PARENT_COLUMN}"
        )
    for place, dead in enumerate(_people(born[DECEASED_PARENT_COLUMN])):
        if dead is not None:
            late[place] = True
            if second[place] is None:
                second[place] = dead
    return second, late


def _own_type(
    column: pd.Series, kind: str, places: np.ndarray, cells: list | None
) -> pd.Series:
    """A column in the roster's type, with new cells at these places."""
    text = kind.startswith("text")
    wide = {"int64": "Int64", "bool": "boolean"}.get(kind, kind)
    values = column.astype("object" if text else wide).array.copy()
    if cells is not None and len(places):
        values[places] = pd.Series(cells, dtype=values.dtype).array
    values = pd.Series(values, index=column.index)
    if kind in _FULL:
        _refuse({f"CELL_MISSING ({column.name})": values.isna()})
    return values.astype("object" if text else kind)


def arrival_facts(
    schedule: EntrantSchedule,
    code_lists: CodeLists,
    births_rule: BirthsRule,
    *,
    step_pairs: pd.DataFrame,
    groups: Iterable[str],
    seed: int,
    draw: int = 0,
    log: MutableMapping[int, pd.DataFrame] | None = None,
) -> EntrantSchedule:
    """The schedule with the facts that its arrivals still lack.

    It runs inside an arrival plan's ``link``, after the function that gives
    the arrivals homes, partners and parents. Every column that's there stays
    as it is, ``entry_year`` too: that's the year of the arrival, and not the
    survey's. A column that's there but lacks a cell that an arrival has to
    have is refused, because a link can't fill it.

    The birth date lies in the row's birth year, each day with the same
    chance. A married arrival without a linked spouse has the reason
    "spouse_absent". ``log`` gets the counts of :func:`births_so_far` under
    the year of the arrival.
    """
    _need(schedule, EntrantSchedule, "schedule")
    _need_mapping(schedule.frames, "the frames of a schedule")
    _need(code_lists, CodeLists, "code_lists")
    _need(births_rule, BirthsRule, "births_rule")
    if log is not None:
        _need_mapping(log, "log", MutableMapping)
    others = _others(groups)
    seed, draw = plain_int(seed, "seed"), _checked_draw(draw)
    whole, flag = _types("int64"), _types("bool")
    everybody = []
    for year, cohort in schedule.frames.items():
        year = plain_int(year, "a year of arrival")
        _need_home(
            cohort,
            ("household_id", "marital_status", "spouse_person_id", *_PARENTS),
        )
        _read(
            cohort,
            {
                **dict.fromkeys(("person_id", "year", "birth_year"), whole),
                **dict.fromkeys(("entry_year", "donor_prcitshp"), whole),
                **{"marital_status": _TEXT, "foreign_born": flag},
            },
        )
        _refuse(
            {
                "WRONG_YEAR": ~_known(
                    (cohort["year"] == year - 1)
                    & (cohort["entry_year"] == year)
                )
            }
        )
        everybody.append(cohort["person_id"])
    if everybody:
        _persons(pd.concat(everybody, ignore_index=True))

    frames, counts = {}, {}
    for year, cohort in schedule.frames.items():
        frames[year], counts[year] = _arrivals(
            cohort,
            code_lists,
            births_rule,
            step_pairs=step_pairs,
            others=others,
            seed=seed,
            draw=draw,
        )
    if log is not None:
        log.update(counts)
    return EntrantSchedule(
        frames=frames,
        alignment=deepcopy(schedule.alignment),
        provenance=deepcopy(schedule.provenance),
    )


def _arrivals(
    cohort: pd.DataFrame,
    code_lists: CodeLists,
    births_rule: BirthsRule,
    *,
    step_pairs: pd.DataFrame,
    others: tuple[str, ...],
    seed: int,
    draw: int,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One cohort with its new columns, and the counts of its births."""
    count = len(cohort)
    people = _persons(cohort["person_id"])
    linked = [one is not None for one in _people(cohort["spouse_person_id"])]
    _check_words("marital_status", cohort["marital_status"])
    citizenship = _meanings(
        cohort["donor_prcitshp"], code_lists.citizenship, "donor_prcitshp"
    )
    _refuse({"CELL_MISSING (foreign_born)": cohort["foreign_born"].isna()})
    _refuse(
        {
            "ORIGIN_CONTRADICTED (citizenship)": _contradicted(
                citizenship, cohort["foreign_born"]
            )
        }
    )
    dated = [name for name in _BIRTH_DATE if name in cohort]
    if dated and len(dated) < len(_BIRTH_DATE):
        raise JoinedRunError(
            "WRONG_COLUMNS", f"a birth date with {', '.join(dated)} alone"
        )

    dates = []
    for person, year in zip(
        people, _whole(cohort["birth_year"], "birth_year"), strict=True
    ):
        first = date(year, 1, 1)
        days = (date(year + 1, 1, 1) - first).days
        number = word(seed, "birth_date", person, draw=draw)
        dates.append(first + timedelta(days=number * days >> 64))
    births = births_so_far(
        cohort, births_rule, step_pairs=step_pairs, seed=seed, draw=draw
    )
    cells: dict[str, list] = {
        "birth_month": [day.month for day in dates],
        "birth_day": [day.day for day in dates],
        "birth_date_drawn": [True] * count,
        "no_link_reason": [
            "spouse_absent" if status == "married" and not link else None
            for status, link in zip(
                cohort["marital_status"], linked, strict=True
            )
        ],
        "widowhood_year": [None] * count,
        "late_spouse_person_id": [None] * count,
        "citizenship": citizenship,
        "education": [_UNKNOWN] * count,
        "race_hispanic_origin": [_UNKNOWN] * count,
        "stratum": [_HOUSEHOLD] * count,
        "parity": _optional(births.table, "parity"),
    }
    for group in others:
        line = dict(FIRST_CELLS[group])
        if group == "admitted":
            line |= dict.fromkeys(_MARKERS, False)
        cells |= {name: [cell] * count for name, cell in line.items()}

    there = [name for name in cells if name in cohort]
    _refuse(
        {
            f"CELL_MISSING ({name})": [
                gone and cell is not None
                for gone, cell in zip(
                    cohort[name].isna(), cells[name], strict=True
                )
            ]
            for name in there
        }
    )
    new = {name: column for name, column in cells.items() if name not in there}
    return _with(cohort, new), births.counts
