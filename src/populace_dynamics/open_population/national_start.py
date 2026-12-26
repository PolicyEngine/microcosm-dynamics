"""Start a national roster from the American Community Survey of 2013.

Implement part of docs/design/open_population.md §3.1 (the national start)
and §5.4. One call links household members, moves ages to 31 December 2013
and returns an opening roster for harness.py, with every weight unchanged.
The comparison with the Census Bureau's estimates for 2013 isn't here.

The caller's code map has to turn "separated" into married, because
household_links refuses that word. Labels of citizenship go through as they
are.

The engine reads a roster of 2013 as 31 December 2013, the one after the
interviews, so another date is refused. The engine takes age as year less
birth year, so birth_year here is 2013 less the age on that day.
(immigrant_families.py uses the same rule type for the 31 December before
the survey year.)

With that date nobody can be younger than at the interview, so a real file
needs a younger_share of 0. Another value isn't refused: whoever then comes
out unborn is set aside, origin keeps the record, and check_reproduction
counts it. Nobody born after the interview is added. Unknown links, missing
entry years and group quarters stay in the roster and are counted, never
filled. An entry year before the birth year stays as reported, without a
count of its own. later_refusals counts whom later steps will refuse.

A run names its reserved_real_ids: every person_id of the roster, or () if
nobody was left out. Otherwise somebody new can get the number of a person
whom the caller left out. People set aside never had a number.

This module doesn't check whether the rule is frozen. The roster has no
parity, so live fertility refuses it until something seeds that column.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass, field
from numbers import Integral

import numpy as np
import pandas as pd

from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_COLUMN,
    ENTRY_KIND_INCUMBENT,
)
from populace_dynamics.models.family_transitions.components.fertility import (
    FERTILITY_AGE_HI,
    FERTILITY_AGE_LO,
)
from populace_dynamics.open_population.acs_bridge import (
    STRATA,
    AttainedAgeRule,
    LinkStatus,
    attained_ages,
    household_links,
    restrict_links,
)
from populace_dynamics.open_population.acs_reader import (
    AcsYear,
    weighted_total,
)
from populace_dynamics.open_population.conventions import FOREIGN_BORN_COLUMN
from populace_dynamics.open_population.errors import (
    IdOrStreamCollision,
    OpenPopulationError,
)

START_YEAR = 2013
_TIES = ("spouse", "partner", "parent")
_LINKS = (*_TIES, "second_parent")
_ROWS = [f"{name}_row" for name in _LINKS]
_ID_COLUMNS = ("person_id", *(f"{name}_person_id" for name in _LINKS))
#: The kinds of cells that may stand where the file gives the first kind.
_KINDS = {
    "boolean": {"boolean"},
    "integer": {"integer"},
    "floating": {"floating", "integer", "mixed-integer-float"},
}
_UNBORN = -1
_MISSING = "missing"


class StartYearRefused(OpenPopulationError):
    """Refuse anything but the one-year survey file of 2013."""

    code = "START_YEAR_REFUSED"


class StartDateRefused(OpenPopulationError):
    """Refuse ages of another day than 31 December."""

    code = "START_DATE_REFUSED"


class InvalidStartConcept(OpenPopulationError):
    """Refuse a file without the people, columns or labels a start needs."""

    code = "INVALID_START_CONCEPT"


class UnbornPersonHoldsTie(OpenPopulationError):
    """Refuse to cut a living person's tie to somebody set aside."""

    code = "UNBORN_PERSON_HOLDS_TIE"


class StartNotReproduced(OpenPopulationError):
    """Refuse a start that the file, the rule and the seed don't give."""

    code = "START_NOT_REPRODUCED"


@dataclass(frozen=True, eq=False)
class NationalStart:
    """Hold the opening roster and the record behind each of its people.

    ``roster`` has a row for each person alive on 31 December and
    ``origin`` one for each person in the file, both in the reader's order.
    """

    year: int
    roster: pd.DataFrame = field(repr=False)
    origin: pd.DataFrame = field(repr=False)
    rule: AttainedAgeRule
    seed: int


def _require_start_year(acs: AcsYear) -> None:
    if type(acs) is not AcsYear or acs.year != START_YEAR:
        raise StartYearRefused(f"supply the AcsYear of {START_YEAR}")


def _check_concepts(persons: pd.DataFrame) -> None:
    if persons.empty:
        raise InvalidStartConcept("the file holds no people")
    for name in ("relationship", "marital_status"):
        if name not in persons:
            raise InvalidStartConcept(f"the file has no {name} column")
    for name, allowed in (
        ("sex", ("female", "male")),
        ("nativity", ("native", "foreign_born")),
    ):
        if not persons[name].isin(allowed).all():
            raise InvalidStartConcept(f"unknown {name} label")
    if persons["entry_year"].gt(START_YEAR).fillna(False).any():
        raise InvalidStartConcept("an entry after the survey year")


def build_national_start(
    acs: AcsYear, rule: AttainedAgeRule, *, seed: int
) -> NationalStart:
    """Turn the 2013 file into an opening roster with unchanged weights.

    Links hold only what the relationship to the reference person settles.
    Their status is the one at the start: a later step that changes a link
    leaves the status alone.
    """
    _require_start_year(acs)
    persons = acs.persons
    _check_concepts(persons)
    links = household_links(persons)
    ages = attained_ages(persons["age"], rule, year=START_YEAR, seed=seed)
    if (rule.month, rule.day) != (12, 31):
        raise StartDateRefused(
            f"the engine reads a roster of {START_YEAR} as 31 December "
            f"{START_YEAR}"
        )
    alive = ages != _UNBORN

    # The reader sorts by household, so first appearance gives the rank.
    household = pd.Series(pd.factorize(persons["household"])[0] + 1)
    unit = household.astype("Int64").mask(~alive)
    kept = restrict_links(links, unit)
    before = links.loc[alive, _ROWS].notna().sum(axis=1).to_numpy()
    after = kept[_ROWS].notna().sum(axis=1).to_numpy()
    if (before != after).any():
        raise UnbornPersonHoldsTie(
            f"{int((before != after).sum())} living people are tied to "
            "somebody not born by 31 December"
        )

    # Person IDs are the new positions, counted from 1.
    living = persons[alive].reset_index(drop=True)
    count = len(living)
    age = ages[alive]
    roster = pd.DataFrame(
        {
            "person_id": np.arange(1, count + 1, dtype=np.int64),
            "year": np.full(count, START_YEAR, dtype=np.int64),
            "age": age,
            "birth_year": START_YEAR - age,
            "sex": living["sex"],
            "marital_status": living["marital_status"],
            "citizenship": living["citizenship"],
            "stratum": kept["stratum"],
            "weight": living["person_weight"],
            "start_weight": living["person_weight"],
            "household_id": household[alive].astype("Int64").array,
            **{f"{n}_person_id": kept[f"{n}_row"] + 1 for n in _LINKS},
            **{f"{n}_link": kept[f"{n}_link"] for n in _TIES},
            FOREIGN_BORN_COLUMN: living["nativity"]
            .eq("foreign_born")
            .to_numpy(dtype=bool),
            "entry_year": living["entry_year"],
            ENTRY_KIND_COLUMN: pd.Series(
                ENTRY_KIND_INCUMBENT, index=living.index, dtype=object
            ),
        }
    )
    numbers = pd.Series(np.cumsum(alive), dtype="Int64").mask(~alive)
    origin = pd.DataFrame(
        {
            "household": persons["household"],
            "person_number": persons["person_number"],
            "person_id": numbers,
            "weight": persons["person_weight"],
            "interview_age": persons["age"],
            "attained_age": ages,
            "relationship": persons["relationship"],
        }
    )
    return NationalStart(START_YEAR, roster, origin, rule, int(seed))


def _differ(ours: pd.Series, theirs: pd.Series) -> np.ndarray:
    """Mark the rows whose values differ. Two missing values are alike."""
    known = ours.notna().to_numpy(dtype=bool)
    expected = theirs.notna().to_numpy(dtype=bool)
    differ = known != expected
    both = known & expected
    differ[both] = ours.to_numpy()[both] != theirs.to_numpy()[both]
    return differ


def _refuse(records: pd.DataFrame, differ: np.ndarray, what: str) -> None:
    """Refuse the records marked, if any, and name the first of them."""
    if differ.any():
        first = records.iloc[int(differ.argmax())]
        raise StartNotReproduced(
            f"{what} for {int(differ.sum())} people, first for person "
            f"{first['person_number']} of household {first['household']}"
        )


def _kind(column: pd.Series) -> str:
    """Name the kind of a column's known cells, whatever its storage."""
    known = column.dropna()
    return pd.api.types.infer_dtype(known) if len(known) else "empty"


def _check_shape(start: NationalStart, again: NationalStart) -> None:
    """Check names and kinds of columns before any cell is read.

    True equals 1 and 1.0 equals 1, so a comparison of values alone lets
    people pass whose numbers no later step takes.
    """
    for side in ("roster", "origin"):
        ours, theirs = getattr(start, side), getattr(again, side)
        if not isinstance(ours, pd.DataFrame):
            raise StartNotReproduced(f"the {side} must be a pandas frame")
        odd = set(ours) ^ set(theirs) | set(
            ours.columns[ours.columns.duplicated()]
        )
        if odd:
            raise StartNotReproduced(
                f"the {side} lacks a column, or has one too many: "
                f"{sorted(map(str, odd))}"
            )
        for name in theirs:
            allowed = _KINDS.get(_kind(theirs[name]))
            if name in _ID_COLUMNS:
                allowed = _KINDS["integer"]
            kind = _kind(ours[name])
            if allowed is None or kind == "empty" or kind in allowed:
                continue
            refusal = (
                IdOrStreamCollision
                if name in _ID_COLUMNS
                else StartNotReproduced
            )
            raise refusal(
                f"the {side}'s {name} holds {kind} cells, not {min(allowed)}"
            )


def _check_people(persons: pd.DataFrame, start: NationalStart) -> None:
    """Match origin with the file's records and the roster's people."""
    origin = start.origin
    if len(origin) != len(persons):
        raise StartNotReproduced(
            f"origin holds {len(origin)} people and the file {len(persons)}"
        )
    for ours, theirs in (
        ("household", "household"),
        ("person_number", "person_number"),
        ("weight", "person_weight"),
        ("interview_age", "age"),
        ("relationship", "relationship"),
    ):
        _refuse(
            persons,
            _differ(origin[ours], persons[theirs]),
            f"origin's {ours} differs from the file",
        )
    attained = origin["attained_age"]
    unborn = attained.eq(_UNBORN).to_numpy(dtype=bool, na_value=False)
    _refuse(
        persons,
        origin["person_id"].isna().to_numpy() != unborn,
        "origin must lack a person_id exactly for the unborn, and is wrong",
    )
    _refuse(
        persons, attained.isna().to_numpy(), "origin lacks an attained_age"
    )
    ids, listed = start.roster["person_id"], origin.loc[~unborn, "person_id"]
    if len(ids) != len(listed):
        raise StartNotReproduced(
            f"the roster holds {len(ids)} people and origin {len(listed)} "
            "who are alive"
        )
    _refuse(
        persons[~unborn],
        _differ(ids, listed),
        "the roster holds other people than origin, or in another order,",
    )


def _check_columns(
    persons: pd.DataFrame, start: NationalStart, again: NationalStart
) -> None:
    """Compare every column with the start built again, person by person."""
    # Origin has the same length and comes first. Once its person IDs agree,
    # the rosters hold the same people.
    alive = again.origin["person_id"].notna().to_numpy(dtype=bool)
    for name, records in (("origin", persons), ("roster", persons[alive])):
        ours, theirs = getattr(start, name), getattr(again, name)
        for column in theirs:
            _refuse(
                records,
                _differ(ours[column], theirs[column]),
                f"the {name}'s {column} isn't what the file gives",
            )


def _cells(values: pd.Series) -> pd.Series:
    """Write each value as the text of its cell."""
    text = values.astype(object).where(values.notna(), _MISSING)
    return text.astype(str)


def _margins(
    persons: pd.DataFrame, start: NationalStart
) -> Iterator[tuple[str, pd.Series, pd.Series]]:
    """Give each margin's cells in the file and on the roster."""
    roster, origin = start.roster, start.origin
    alive = origin["person_id"].notna()
    yield "all", *(
        pd.Series("all", index=frame.index, dtype=object)
        for frame in (persons, roster)
    )
    yield (
        "interview_age",
        persons["age"],
        origin.loc[alive, "interview_age"],
    )
    yield "sex", persons["sex"], roster["sex"]
    yield (
        "nativity",
        persons["nativity"],
        roster[FOREIGN_BORN_COLUMN].map(
            {True: "foreign_born", False: "native"}
        ),
    )
    for name in ("citizenship", "marital_status"):
        yield name, persons[name], roster[name]
    yield (
        "relationship",
        persons["relationship"],
        origin.loc[alive, "relationship"],
    )
    yield "entry_year", persons["entry_year"], roster["entry_year"]


def _order(cell: str) -> tuple[bool, int, str]:
    """Sort years and ages as numbers and put a missing value last."""
    return cell == _MISSING, int(cell) if cell.isdecimal() else 0, cell


def check_reproduction(acs: AcsYear, start: NationalStart) -> pd.DataFrame:
    """Count every margin's cells, and refuse whatever the file doesn't give.

    The roster's side reads the roster, and origin only for the interview
    age and relationship that the roster lacks. The values of people set
    aside come from the file. The roster and those set aside must add up
    to the file's weighted total in each cell, without a tolerance. This
    count doesn't use the code that built the start.

    The start is also built again, from the file, its rule and its seed.
    Names and kinds of columns are compared first: a person's number must be
    a whole number, never a float, text, true or false, and a tie may be
    missing. After the count every column of roster and origin has to come
    out the same, and a refusal names the first column and person that
    differ. A column that a later step adds is refused too, so check a start
    before you fill it. link_coverage and later_refusals don't check a start.
    """
    _require_start_year(acs)
    if type(start) is not NationalStart:
        raise StartNotReproduced("supply a NationalStart")
    if not isinstance(start.year, Integral) or start.year != acs.year:
        raise StartNotReproduced(
            f"the start says {start.year!r} and the file {acs.year}"
        )
    persons = acs.persons
    _check_concepts(persons)
    again = build_national_start(acs, start.rule, seed=start.seed)
    _check_shape(start, again)
    _check_people(persons, start)
    aside = start.origin["person_id"].isna().to_numpy(dtype=bool)
    file_weight = persons["person_weight"].to_numpy()
    roster_weight = start.roster["weight"].to_numpy(
        dtype=np.float64, na_value=np.nan
    )
    rows = []
    for margin, in_file, on_roster in _margins(persons, start):
        filed, held = (
            _cells(values).to_numpy(dtype=object)
            for values in (in_file, on_roster)
        )
        for cell in sorted({*filed, *held}, key=_order):
            in_cell = filed == cell
            ours = roster_weight[held == cell]
            theirs = file_weight[in_cell & aside]
            people = int(in_cell.sum())
            weight = weighted_total(acs, in_cell)
            if (
                people != len(ours) + len(theirs)
                or math.fsum((*ours, *theirs)) != weight
            ):
                raise StartNotReproduced(
                    f"margin {margin}, cell {cell}: the file holds {people} "
                    f"people and {weight}, the start "
                    f"{len(ours) + len(theirs)} people and "
                    f"{math.fsum((*ours, *theirs))}"
                )
            rows.append(
                (
                    margin,
                    cell,
                    people,
                    weight,
                    len(ours),
                    math.fsum(ours),
                    len(theirs),
                    math.fsum(theirs),
                )
            )
    _check_columns(persons, start, again)
    return pd.DataFrame(
        rows,
        columns=[
            "margin",
            "cell",
            "file_people",
            "file_weight",
            "roster_people",
            "roster_weight",
            "set_aside_people",
            "set_aside_weight",
        ],
    )


def link_coverage(start: NationalStart) -> pd.DataFrame:
    """Count the roster by tie, stratum and link status, zeros included."""
    roster = start.roster
    weight = roster["weight"].to_numpy()
    rows = []
    for tie in _TIES:
        for stratum in STRATA:
            for status in LinkStatus:
                chosen = (
                    roster["stratum"].eq(stratum)
                    & roster[f"{tie}_link"].eq(status.value)
                ).to_numpy(dtype=bool)
                rows.append(
                    (
                        tie,
                        stratum,
                        status.value,
                        int(chosen.sum()),
                        math.fsum(weight[chosen]),
                    )
                )
    return pd.DataFrame(
        rows, columns=["tie", "stratum", "status", "people", "weight"]
    )


def later_refusals(start: NationalStart) -> pd.DataFrame:
    """Count whom later steps will refuse, zeros included.

    ``parity_missing`` counts the women whom live fertility asks about in
    the first year, because the roster has no parity.
    ``foreign_born_without_entry_year`` stops the exit law, and
    ``spouse_and_partner``, a woman linked to both, stops her newborns.
    """
    roster = start.roster
    women = roster["sex"].eq("female")
    linked = [roster[f"{n}_person_id"].notna() for n in ("spouse", "partner")]
    first_year = roster["age"] + 1
    reasons = {
        "parity_missing": women
        & first_year.between(FERTILITY_AGE_LO, FERTILITY_AGE_HI),
        "foreign_born_without_entry_year": roster[FOREIGN_BORN_COLUMN]
        & roster["entry_year"].isna(),
        "spouse_and_partner": women & linked[0] & linked[1],
    }
    weight = roster["weight"].to_numpy()
    rows = []
    for reason, those in reasons.items():
        chosen = those.to_numpy(dtype=bool)
        rows.append((reason, int(chosen.sum()), math.fsum(weight[chosen])))
    return pd.DataFrame(rows, columns=["reason", "people", "weight"])
