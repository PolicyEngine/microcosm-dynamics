"""Who lives with whom on each 31 December.

:class:`LivingHomes` is the last step of a year. After the deaths, weddings,
divorces and births it gives everybody a home. :func:`census_families` says
who in a home is family, and :func:`changed_since` since when a home isn't
the one that it was.

An *old home* is the number that came in: last December's, the mother's for a
newborn, their own for people who arrived. Somebody *lives with a parent* if
a known parent with a row has the same old home. A year has five parts:

1. Linked couples in two homes. If one of the two lives with a parent and the
   other doesn't, that one moves to the other. If neither does, the higher id
   moves to the lower's home. If both do, they found a new one.
2. Divorces of two who share an old home. The higher id moves out and founds a
   home, unless that one lives with a parent and the other doesn't: then the
   other one goes.
3. Everybody of 18 or older who isn't married, lives with a parent and had no
   part in 1 or 2 gets a draw. Below the chance they found a home.
4. Unmarried people under 18 go where the parent goes with whom they lived. If
   they lived with both and the two part, the first parent counts.
5. The people of all homes without an adult, which is somebody of 18 or older
   or somebody married, are taken in: by a parent, else by the oldest brother
   or sister of 18 or older, else by a foster couple that a draw picks.

Everybody else stays. The number of a new home is the year times
:data:`HOME_NUMBER_STEP` plus the lowest id of those who found it. So no
number comes twice, and nothing has to be remembered between years.

Nobody who divorces and marries again in one year leaves the new spouse for
the divorce. Whoever has gone to the new spouse's home has left the old one.
If the one who has to go is still there, with the new spouse, nobody knows who
of the three goes, and the step refuses.

This leaves out nursing homes, couples who live together unmarried, a parent
who moves in with a grown child, and children who live with the second parent
after a divorce.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, MutableMapping
from dataclasses import dataclass

import numpy as np
import pandas as pd

from populace_dynamics.engine.loop import MaritalStepResult, PeriodContext
from populace_dynamics.joined.lives_book import _cells, word
from populace_dynamics.joined.run_calendar import JoinedRunError, plain_int
from populace_dynamics.joined.yearly_table import (
    ROSTER,
    WORDS,
    _bad_ids,
    _bad_words,
    _check_columns,
    _refuse,
    _wrong_marriages,
    check_rows,
    empty_rows,
)

__all__ = [
    "HOME_NUMBER_STEP",
    "HomeRules",
    "LivingHomes",
    "census_families",
    "changed_since",
]

#: A new home's number is the year times this, plus a founder's id.
HOME_NUMBER_STEP = 10_000_000_000
_GROWN = 18
_OLDEST = 120
#: The columns that the step and the families read.
_READ = {
    name: kind
    for group in ("core", "marriage", "parents")
    for name, kind in ROSTER[group].items()
    if name
    in (
        *("person_id", "year", "birth_year", "age", "sex", "marital_status"),
        *("spouse_person_id", "parent_person_id"),
        *("second_parent_person_id", "household_id"),
    )
}
_LINK_FAULTS = (
    "LINK_OR_REASON_OF_AN_UNMARRIED",
    "LINK_TO_SELF",
    "LINK_TO_NOBODY",
    "ONE_SIDED_LINK",
)


@dataclass(frozen=True)
class HomeRules:
    """What the step has to be told.

    ``leaving(people, year)`` gives the chance that somebody moves out of a
    parent's home this year, one number from 0 to 1 for each row. ``people``
    has ``person_id``, ``sex``, ``age`` and ``marital_status``, sorted by id.
    ``foster_ages`` are the lowest and the highest age of a couple who take in
    a child without relatives. ``source`` says where the rules come from.
    """

    leaving: Callable[[pd.DataFrame, int], np.ndarray]
    foster_ages: tuple[int, int]
    source: object

    def __post_init__(self) -> None:
        if not callable(self.leaving):
            raise JoinedRunError("BAD_RULES", "leaving must be a function")
        ages = self.foster_ages
        try:
            ages = tuple(
                plain_int(age, "a foster age")
                for age in (ages if isinstance(ages, (tuple, list)) else ())
            )
        except JoinedRunError as error:
            raise JoinedRunError("BAD_RULES", error.detail) from None
        if len(ages) != 2 or not _GROWN <= ages[0] <= ages[1]:
            raise JoinedRunError(
                "BAD_RULES",
                "foster_ages must be the lowest and the highest age, in this "
                f"order and from {_GROWN} on",
            )
        object.__setattr__(self, "foster_ages", ages)
        if self.source is None or isinstance(self.source, str):
            raise JoinedRunError(
                "BAD_RULES", "the rules need the record of their source"
            )


@dataclass(frozen=True)
class LivingHomes:
    """The step that gives everybody a home on 31 December.

    It draws with :func:`~.lives_book.word` alone, so ``rng`` stays unused.
    ``log``, if given, gets the year's moves under the year: ``person_id``,
    ``old_household_id``, ``household_id`` and the ``reason``, which is the
    last part of the year that moved them: "wedding", "divorce",
    "left_the_parents", "with_a_parent" or "child_alone". A year that is
    refused leaves the log as it was.
    """

    rules: HomeRules
    seed: int
    log: MutableMapping[int, pd.DataFrame] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.rules, HomeRules):
            raise JoinedRunError("BAD_RULES", "rules must be HomeRules")
        if not isinstance(self.log, (MutableMapping, type(None))):
            raise JoinedRunError(
                "BAD_RULES", "log must be a dictionary to write into, or None"
            )
        object.__setattr__(self, "seed", plain_int(self.seed, "seed"))

    def __call__(
        self,
        frame: pd.DataFrame,
        context: PeriodContext,
        marital: MaritalStepResult,
        rng: np.random.Generator | None,
    ) -> pd.DataFrame:
        """The frame with everybody's new ``household_id``."""
        town = _Town(frame, plain_int(context.year, "year"))
        draw = context.draw_index
        in_a_couple = _join_couples(town)
        in_a_couple |= _part_couples(town, _divorced(marital, town))
        _leave_parents(town, in_a_couple, self.rules, self.seed, draw)
        town.check_new_numbers()
        _go_along(town)
        _take_in(town, self.rules, self.seed, draw)
        out = frame.copy()
        out["household_id"] = np.array(town.now, dtype="int64")
        if self.log is not None:
            self.log[town.year] = town.moves()
        return out


# The people of a December


def _checked(roster: pd.DataFrame, year: int | None = None) -> pd.DataFrame:
    """The columns that are read, if they keep the rules of a year's roster.

    Without a ``year`` it's the first one in the roster, which can't hold two.
    """
    _check_columns(roster, _READ, only=False)
    roster = roster[list(_READ)].reset_index(drop=True)
    _refuse({"REPEATED_PERSON": roster["person_id"].duplicated()})
    if year is None and len(roster):
        year = roster["year"].min()
    age = roster["age"]
    _refuse(
        {
            "WRONG_YEAR": roster["year"] != year,
            "WRONG_AGE": (age != roster["year"] - roster["birth_year"])
            | ~age.between(0, _OLDEST),
            **_bad_ids(roster, _READ),
            **_bad_words(roster, _READ, WORDS["roster"]),
        }
    )
    unknown = pd.Series(pd.NA, index=roster.index, dtype="Int64")
    faults = _wrong_marriages(
        roster.assign(no_link_reason=None, widowhood_year=unknown)
    )
    _refuse({name: faults[name] for name in _LINK_FAULTS})
    return roster


class _Town:
    """Everybody's cells by their place in the roster, and their homes."""

    def __init__(self, roster: pd.DataFrame, year: int | None = None) -> None:
        roster = _checked(roster, year)
        self.year = year
        cells = {
            name: [cell for (cell,) in _cells(roster, (name,))]
            for name in _READ
        }
        self.ids: list[int] = cells["person_id"]
        self.born: list[int] = cells["birth_year"]
        self.age: list[int] = cells["age"]
        self.sex: list[str] = cells["sex"]
        self.status: list[str] = cells["marital_status"]
        self.everybody = range(len(self.ids))
        self.place = {person: at for at, person in enumerate(self.ids)}
        self.spouse = [self.place.get(p) for p in cells["spouse_person_id"]]
        #: The ids of the known parents, the first before the second, and the
        #: places of those who have a row.
        self.known = [
            tuple(parent for parent in both if parent is not None)
            for both in zip(
                cells["parent_person_id"],
                cells["second_parent_person_id"],
                strict=True,
            )
        ]
        self.parents = [
            tuple(self.place[p] for p in both if p in self.place)
            for both in self.known
        ]
        self.child = [
            age < _GROWN and status != "married"
            for age, status in zip(self.age, self.status, strict=True)
        ]
        # A child of such a parent could wait for a home that its parent has
        # still to leave.
        _refuse(
            {
                "PARENT_NOT_OLDER": [
                    parent == one
                    or (
                        self.child[one] and self.born[parent] >= self.born[one]
                    )
                    for one in self.everybody
                    for parent in self.parents[one]
                ]
            }
        )
        self.old: list[int] = cells["household_id"]
        self.now = self.old.copy()
        self.why: list[str | None] = [None] * len(self.ids)
        self.founders: set[int] = set()
        self.with_parent = [
            any(self.old[parent] == self.old[one] for parent in both)
            for one, both in enumerate(self.parents)
        ]

    def by_age(self, people: Iterable[int]) -> list[int]:
        """The oldest first, by birth year and then by id."""
        return sorted(people, key=lambda one: (self.born[one], self.ids[one]))

    def move(self, one: int, home: int, why: str) -> None:
        if home != self.now[one]:
            self.now[one], self.why[one] = home, why

    def found(self, people: tuple[int, ...], why: str) -> None:
        """These people move into a home that is new."""
        lowest = min(self.ids[one] for one in people)
        self.founders.add(lowest)
        for one in people:
            self.move(one, self.year * HOME_NUMBER_STEP + lowest, why)

    def check_new_numbers(self) -> None:
        """Refuse a new home whose number isn't its own."""
        lived_in = set(self.old)
        _refuse(
            {
                "HOME_NUMBER_TAKEN": [
                    founder >= HOME_NUMBER_STEP
                    or self.year * HOME_NUMBER_STEP + founder in lived_in
                    for founder in self.founders
                ]
            }
        )

    def moves(self) -> pd.DataFrame:
        """Everybody whose home isn't the old one, sorted by id."""
        moved = sorted(
            (self.ids[one], self.old[one], self.now[one], self.why[one])
            for one in self.everybody
            if self.now[one] != self.old[one]
        )
        names = ("person_id", "old_household_id", "household_id", "reason")
        return pd.DataFrame(moved, columns=list(names)).astype(
            {**dict.fromkeys(names, "int64"), "reason": "object"}
        )


# The parts of a year


def _join_couples(town: _Town) -> set[int]:
    """Linked couples in two homes; the answer is who they are."""
    joined = set()
    for one, two in enumerate(town.spouse):
        if (
            two is None
            or town.ids[one] > town.ids[two]
            or town.old[one] == town.old[two]
        ):
            continue
        joined |= {one, two}
        if town.with_parent[one] and town.with_parent[two]:
            town.found((one, two), "wedding")
        elif town.with_parent[one]:
            town.move(one, town.old[two], "wedding")
        else:
            town.move(two, town.old[one], "wedding")
    return joined


def _divorced(marital: object, town: _Town) -> set[tuple[int, int]]:
    """The places of this year's divorced, the lower id before the higher."""
    panel = getattr(marital, "panel", None)
    try:
        check_rows("events", panel)
    except JoinedRunError as error:
        raise JoinedRunError(
            "EVENTS_MISSING", f"the marriage step has no events: {error}"
        ) from None
    _refuse({"EVENTS_MISSING (another year)": panel["year"] != town.year})
    divorces = _cells(
        panel[panel["kind"] == "divorce"], ("person_id", "other_person_id")
    )
    _refuse(
        {
            "EVENTS_MISSING (a divorce without two people here)": [
                one == two or not {one, two} <= town.place.keys()
                for one, two in divorces
            ]
        }
    )
    return {
        (town.place[min(pair)], town.place[max(pair)]) for pair in divorces
    }


def _part_couples(town: _Town, divorced: set[tuple[int, int]]) -> set[int]:
    """One of two who are divorced goes; the answer is who they are."""
    parted, unclear = set(), []
    for one, two in divorced:
        if town.old[one] != town.old[two] or town.spouse[one] == two:
            continue
        parted |= {one, two}
        first = town.with_parent[two] and not town.with_parent[one]
        goes = one if first else two
        if town.spouse[goes] is None:
            town.found((goes,), "divorce")
        else:
            unclear.append(town.now[goes] == town.old[goes])
    _refuse(
        {
            "DIVORCED_AND_MARRIED_AGAIN (the new spouse is in the home that "
            "would have to be left)": unclear
        }
    )
    return parted


def _leave_parents(
    town: _Town, in_a_couple: set[int], rules: HomeRules, seed: int, draw: int
) -> None:
    """Grown children leave by chance."""
    asked = sorted(
        (
            one
            for one in town.everybody
            if town.age[one] >= _GROWN
            and town.status[one] != "married"
            and town.with_parent[one]
            and one not in in_a_couple
        ),
        key=town.ids.__getitem__,
    )
    if not asked:
        return
    people = pd.DataFrame(
        {
            "person_id": [town.ids[one] for one in asked],
            "sex": pd.Series([town.sex[one] for one in asked], dtype="object"),
            "age": [town.age[one] for one in asked],
            "marital_status": pd.Series(
                [town.status[one] for one in asked], dtype="object"
            ),
        }
    )
    chances = _chances(rules.leaving(people, town.year), len(asked))
    for one, chance in zip(asked, chances, strict=True):
        number = word(
            *(seed, "leaving home chance", town.ids[one]),
            year=town.year,
            draw=draw,
        )
        # The product is exact, and a chance of 1 is above every number.
        if number < chance * 2.0**64:
            town.found((one,), "left_the_parents")


def _chances(found: object, people: int) -> list[float]:
    """One chance for each person, or a refusal."""
    if (
        not isinstance(found, np.ndarray)
        or isinstance(found, np.ma.MaskedArray)
        or found.dtype.kind not in "fiu"
        or found.shape != (people,)
    ):
        raise JoinedRunError(
            "BAD_CHANCE",
            "leaving must give an array with one number for each person",
        )
    _refuse({"BAD_CHANCE": ~((found >= 0) & (found <= 1))})
    return found.astype("float64").tolist()


def _go_along(town: _Town) -> None:
    """Children go where the parent goes with whom they lived."""
    children = (one for one in town.everybody if town.child[one])
    # A baby follows its mother of 16, who has followed hers.
    for one in town.by_age(children):
        for parent in town.parents[one]:
            if town.old[parent] == town.old[one]:
                town.move(one, town.now[parent], "with_a_parent")
                break


def _take_in(town: _Town, rules: HomeRules, seed: int, draw: int) -> None:
    """Everybody in a home without an adult goes to one with an adult."""
    adults = {town.now[o] for o in town.everybody if not town.child[o]}
    alone = [o for o in town.everybody if town.now[o] not in adults]
    if not alone:
        return
    # The lowest id of each home draws for all, so children stay together.
    draws: dict[int, int] = {}
    for one in alone:
        home, person = town.now[one], town.ids[one]
        draws[home] = min(person, draws.get(home, person))
    # The oldest grown child of each parent, dead ones included.
    eldest: dict[int, int] = {}
    for one in town.by_age(town.everybody):
        if town.age[one] >= _GROWN:
            for parent in town.known[one]:
                eldest.setdefault(parent, one)
    low, high = rules.foster_ages
    foster = sorted(
        {
            town.now[one]
            for one, two in enumerate(town.spouse)
            if two is not None
            and low <= town.age[one] <= high
            and low <= town.age[two] <= high
        }
    )
    without = []
    for one in town.by_age(alone):
        grown = [eldest[p] for p in town.known[one] if p in eldest]
        if town.parents[one]:
            # A parent who was left alone too is older and has a home by now.
            home = town.now[town.parents[one][0]]
        elif grown:
            home = town.now[town.by_age(grown)[0]]
        elif foster:
            number = word(
                *(seed, "foster home", draws[town.now[one]]),
                year=town.year,
                draw=draw,
            )
            home = foster[number % len(foster)]
        else:
            without.append(True)
            continue
        town.move(one, home, "child_alone")
    _refuse({"NO_HOME_FOR_A_CHILD": without})


# Families


def census_families(roster: pd.DataFrame) -> pd.DataFrame:
    """The table ``home_people``: each person's family, and the householders.

    A family is everybody in one home whom marriage, a parent or a shared
    known parent ties together, over several steps too. Its number is the
    lowest id among them. A family in which nobody is 18 joins that of the
    householder, who is the oldest person of the home by birth year and then
    by id. The rows come in the order of ``person_id``.
    """
    town = _Town(roster)
    # A tie is a chain of people and of parents who live elsewhere or died,
    # each of them within a home.
    above: dict[tuple[int, int], tuple[int, int]] = {}

    def top(one: tuple[int, int]) -> tuple[int, int]:
        while above.setdefault(one, one) != one:
            above[one] = one = above[above[one]]
        return one

    def person(one: int) -> tuple[int, int]:
        return town.old[one], town.ids[one]

    for one in town.everybody:
        home, spouse = town.old[one], town.spouse[one]
        for parent in town.known[one]:
            above[top(person(one))] = top((home, parent))
        if spouse is not None and town.old[spouse] == home:
            above[top(person(one))] = top(person(spouse))

    head: dict[int, int] = {}
    for one in town.by_age(town.everybody):
        head.setdefault(town.old[one], one)
    with_adult = {
        top(person(one))
        for one in town.everybody
        if town.age[one] >= _GROWN
    }
    for one in town.everybody:
        family = top(person(one))
        if family not in with_adult:
            above[family] = top(person(head[town.old[one]]))

    lowest: dict[tuple[int, int], int] = {}
    order = sorted(town.everybody, key=town.ids.__getitem__)
    for one in order:
        lowest.setdefault(top(person(one)), town.ids[one])
    heads = set(head.values())
    year = roster["year"].iloc[0] if len(roster) else 0
    out = pd.DataFrame(
        {
            "person_id": [town.ids[one] for one in order],
            "year": year,
            "household_id": [town.old[one] for one in order],
            "census_family_id": [lowest[top(person(one))] for one in order],
            "is_householder": [one in heads for one in order],
        }
    )
    return out.astype(empty_rows("home_people").dtypes.to_dict())


# Changes


def changed_since(homes: pd.DataFrame, events: pd.DataFrame) -> pd.DataFrame:
    """The table ``home_changes``: the first year in which each home changed.

    It takes the tables ``homes`` and ``events`` of the book of lives. Each
    home that ever was has a row. A change is a year in which somebody lives
    in the home and

    * somebody who was there a year before isn't; or
    * somebody is there who wasn't, and wasn't born in that year; or
    * two who live there marry or divorce.

    The table's first year isn't one, and neither is the first year of a home
    in which everybody arrived or was born that year. ``changed_since`` is
    missing for a home that hasn't changed. Whoever appears in ``homes`` after
    the first year without a birth or an arrival is refused.
    """
    check_rows("homes", homes)
    check_rows("events", events)
    couples = events[events["kind"].isin(["wedding", "divorce"])]
    _refuse(
        {
            "EVENTS_MISSING (a wedding or divorce without two people)": (
                couples["other_person_id"].isna()
            )
        }
    )
    if not len(homes):
        return empty_rows("home_changes")
    rows = homes.sort_values(["person_id", "year"], ignore_index=True)
    person, year, home = (
        rows[name].to_numpy()
        for name in ("person_id", "year", "household_id")
    )
    follows = (person[1:] == person[:-1]) & (year[1:] == year[:-1] + 1)
    stays = follows & (home[1:] == home[:-1])
    was_here, stayed = np.append(False, follows), np.append(False, stays)
    will_stay = np.append(stays, False)
    born, arrived = (_with_event(rows, events, k) for k in ("birth", "arrival"))
    later = year > year.min()
    _refuse(
        {
            "EVENTS_MISSING (neither born nor arrived)": later
            & ~was_here
            & ~born
            & ~arrived
        }
    )

    place = ["household_id", "year"]
    left = rows.loc[~will_stay, place]
    came = rows.loc[later & ~stayed & ~born, place]
    changes = pd.concat(
        [left.assign(year=left["year"] + 1), came, _of_couples(rows, couples)]
    )
    changes = changes[changes["year"] > year.min()].drop_duplicates()
    # A new home of people who are new themselves hasn't changed. In any other
    # new home there's somebody who came from another one.
    lived_in = (
        rows[place]
        .assign(new=born | arrived)
        .groupby(place, as_index=False)["new"]
        .all()
    )
    first = lived_in.groupby("household_id")["year"].transform("min")
    settled = lived_in["new"] & (lived_in["year"] == first)
    changes = changes.merge(lived_in.loc[~settled, place], on=place)
    found = changes.groupby("household_id")["year"].min().astype("Int64")
    everywhere = np.unique(home)
    return pd.DataFrame(
        {
            "household_id": everywhere,
            "changed_since": found.reindex(everywhere).array,
        }
    )


def _with_event(
    rows: pd.DataFrame, events: pd.DataFrame, kind: str
) -> np.ndarray:
    """Whether the person of a row has an event of this kind that year."""
    names = ["person_id", "year"]
    wanted = events.loc[events["kind"] == kind, names]
    wanted = pd.MultiIndex.from_frame(wanted)
    return pd.MultiIndex.from_frame(rows[names]).isin(wanted)


def _of_couples(rows: pd.DataFrame, couples: pd.DataFrame) -> pd.DataFrame:
    """The homes and years in which two who live there marry or divorce."""
    names = ["person_id", "year", "household_id"]
    both = couples[["person_id", "other_person_id", "year"]].astype("int64")
    both = both.merge(rows[names], on=["person_id", "year"])
    both = both.merge(
        rows[names].rename(columns={"person_id": "other_person_id"}),
        on=["other_person_id", "year", "household_id"],
    )
    return both[["household_id", "year"]]
