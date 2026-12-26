"""A month for every event, and the book of a run's lives.

The yearly loop says in which year something happens to somebody, and the law
pays by the month. :class:`EventBook` gives each event its month, once, and
makes a :class:`Book` of the lives. Whoever pays learns about people from the
book alone, so two laws can be compared on the same lives. No date that a law
sets gets into it: no 62nd birthday, no full retirement age, and no month in
which a disability benefit turns into a retirement benefit.

A month is 12 x year + month - 1, and the tables are those of
:mod:`populace_dynamics.joined.yearly_table`.

**The month of an event** of which only the year is known comes from a hash of
the seed, the kind, the year and the people (:func:`drawn_month`). The months
of the year are open, but none before these:

* any event: the month in which one of its people, or the mother, was born or
  arrived this year;
* a wedding: the end of either one's last marriage this year, and the month
  after that marriage began;
* a divorce of two who married this year: their wedding; a recovery in the
  year of the award: the award;
* the death of a partner who has left: the departure this year;
* an award: the third month after an earlier disability ended, because
  benefits go on for two months, 42 U.S.C. 423(a)(1);
* a death or a departure: any other event of that person this year.

**Marriages.** A death ends both rows in the month of the first death of the
two, a divorce in its own month. A departure ends nothing. Two marriages of
the same two people stay two.

**Disability.** An award gives a period, whose start goes by one of two rules:
:data:`BEGAN_FIVE_MONTHS_BEFORE_AWARD` and :data:`NO_WAIT_WITHIN_FIVE_YEARS`.
A recovery ends it. A death or full retirement age leaves it open.

**What the book refuses.** Some lives have a part that the book can't tell.
The run goes on, that part stays out of the book, and :attr:`Book.refused`
names whom it touched by a rule of :data:`REFUSALS`:

* ``marriage_without_a_wedding``: two get a link, and no wedding gives their
  marriage a month, even if one of them came and left in that year;
* ``divorce_from_a_spouse_without_a_row``: a divorce's month comes from two
  ids, and there's one;
* ``weddings_in_an_unknown_order``: two marriages of one person began and
  ended this year, and a month is missing or both have the same one. No
  wedding of these people this year gets a month;
* ``wedding_without_a_month_left`` and ``award_without_a_month_left``: after
  a wedding in December, or a recovery in October or later, none is open in
  that year for the next one. Nor has a later wedding of these people a month
  in that year, or any later award or recovery of this person;
* ``recovery_before_the_start``: its month is unknown, and the wait of a later
  award depends on it. No period of this person is in the book;
* ``arrival_before_the_birth``: the month drawn for a baby's arrival is before
  its birth. A death or departure drawn before the birth has no month either,
  and then the baby isn't in ``people``;
* ``return_after_a_departure``: somebody comes back who left in an earlier
  year, and ``people`` has room for one departure, the first;
* ``plan_that_changed``: ``people`` has room for one plan, the last.

An event without a month isn't in ``events``. Whoever reads the book has to
ask ``refused``, because nothing else in it says that a part is missing.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from itertools import combinations, pairwise
from typing import NamedTuple

import numpy as np
import pandas as pd

from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_BIRTH,
    ENTRY_KIND_IMMIGRANT,
)
from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    month_index,
    person_text,
    plain_int,
    year_month,
)
from populace_dynamics.joined.yearly_table import (
    ROSTER,
    TABLES,
    WORDS,
    _bad_words,
    _check_columns,
    _known,
    _refuse,
    check_rows,
    check_step,
    check_year,
    empty_rows,
)
from populace_dynamics.open_population.events import FlowEvent

__all__ = [
    "BEGAN_FIVE_MONTHS_BEFORE_AWARD",
    "NO_WAIT_WITHIN_FIVE_YEARS",
    "REFUSALS",
    "Book",
    "EventBook",
    "drawn_month",
    "events_from_2024",
    "gives_back",
    "word",
]

#: A disability began five months before the first benefit: the waiting period
#: of 42 U.S.C. 423(c)(2).
BEGAN_FIVE_MONTHS_BEFORE_AWARD = "began_five_months_before_award"
#: An award at most 60 months after the third month after a recovery needs no
#: waiting, 423(a)(1), so the disability begins in the month of the award.
NO_WAIT_WITHIN_FIVE_YEARS = "no_wait_within_five_years"
_WAITING = 5
#: The third month after the one of the recovery is the first without benefits.
_TERMINATION = 3
_NO_WAIT = 60

_NO_WEDDING = "marriage_without_a_wedding"
_NO_ROW = "divorce_from_a_spouse_without_a_row"
_NO_ORDER = "weddings_in_an_unknown_order"
_NO_WEDDING_MONTH = "wedding_without_a_month_left"
_NO_AWARD_MONTH = "award_without_a_month_left"
_HEALED = "recovery_before_the_start"
_UNBORN = "arrival_before_the_birth"
_BACK = "return_after_a_departure"
_OTHER_PLAN = "plan_that_changed"
#: The rules by which the book refuses a part of somebody's life, and the part.
REFUSALS: dict[str, str] = {
    _NO_WEDDING: "marriages",
    _NO_ROW: "marriages",
    _NO_ORDER: "marriages",
    _NO_WEDDING_MONTH: "marriages",
    _NO_AWARD_MONTH: "disability",
    _HEALED: "disability",
    _UNBORN: "arrival",
    _BACK: "presence",
    _OTHER_PLAN: "plan",
}
_REFUSED = {"person_id": "int64", "rule": "text", "year": "int64"}

#: The words that stand in the hash for two of the kinds of events.
_HASHED = {"wedding": "marriage", "birth": "newborn"}
_CAME = {"birth": ENTRY_KIND_BIRTH, "arrival": ENTRY_KIND_IMMIGRANT}
_LEFT = ("death", "departure")
_COUPLE = ("wedding", "divorce")
_FLOWS = {
    "birth": PopulationEventKind.BIRTH,
    "arrival": PopulationEventKind.SCHEDULED_ENTRY,
    "death": PopulationEventKind.DEATH,
    "departure": PopulationEventKind.EMIGRATION,
}
_NEEDED = ("core", "marriage", "parents", "disability", "claims")
_PLAN = ("claim_plan", "claim_age_months", "claim_at_fra")
_NO_PLAN = (None, None, None)
#: What ``people`` takes from the first roster: its column, and the roster's.
_FIRST = {
    name: name
    for name in (
        *("person_id", "birth_year", "birth_month", "birth_day"),
        *("birth_date_drawn", "sex", "weight", "entry_kind"),
        *("parent_person_id", "second_parent_person_id"),
    )
} | {
    "first_year": "year",
    "first_status": "marital_status",
    "first_reason": "no_link_reason",
    "first_widowhood_year": "widowhood_year",
}


# The month of an event


def word(
    seed: int, kind: str, *people: int, year: int | None = None, draw: int = 0
) -> int:
    """The first eight bytes of a sha256 as a number.

    The text is ``joined_run|seed|kind|year|people`` with the people in rising
    order, and without the year if there's none. With a ``draw`` above 0 the
    seed reads ``seed.draw``.
    """
    if not isinstance(kind, str) or not kind.strip() or "|" in kind:
        raise JoinedRunError(
            "BAD_WORD", "a kind must be text that isn't blank and has no |"
        )
    seed, draw = plain_int(seed, "seed"), _checked_draw(draw)
    parts = ["joined_run", f"{seed}.{draw}" if draw else seed, kind]
    if year is not None:
        parts.append(plain_int(year, "year"))
    parts += sorted(_person(person) for person in people)
    text = "|".join(map(str, parts))
    return int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big")


def drawn_month(
    seed: int,
    kind: str,
    year: int,
    *people: int,
    draw: int = 0,
    first: int | None = None,
    last: int | None = None,
) -> int:
    """The month of an event of which only the year is known.

    ``first`` and ``last`` are the first and the last month that are open,
    the year's own unless they're given. A wedding and a divorce want both
    people, and a birth the mother alone.
    """
    _check_word(kind, "kind")
    wanted = 2 if kind in _COUPLE else 1
    if len(people) != wanted or len({*map(_person, people)}) != wanted:
        raise JoinedRunError(
            "OTHER_PERSON_WRONG",
            f"the month of a {kind} comes from {wanted} different id(s)",
        )
    january, december = month_index(year, 1), month_index(year, 12)
    first = january if first is None else plain_int(first, "first month")
    last = december if last is None else plain_int(last, "last month")
    if not january <= first <= last <= december:
        raise JoinedRunError(
            "WRONG_ORDER", f"no month of {year} is open for this {kind}"
        )
    number = word(seed, _HASHED.get(kind, kind), *people, year=year, draw=draw)
    return first + number % (last - first + 1)


def _check_word(word: object, column: str) -> None:
    """Refuse a word that isn't one of a column of ``events``."""
    if not isinstance(word, str) or word not in WORDS["events"][column]:
        raise JoinedRunError("BAD_WORD", f"no such {column} of an event")


def _person(value: object) -> int:
    """The id as a plain whole number, 0 or more."""
    return int(person_text(value))


def _checked_draw(draw: object) -> int:
    draw = plain_int(draw, "draw")
    if draw < 0:
        raise JoinedRunError("NOT_A_WHOLE_NUMBER", "a draw must be 0 or more")
    return draw


# Tables


def _need(kind: type, **found: object) -> None:
    """Refuse an argument that isn't of this kind."""
    for name, one in found.items():
        if not isinstance(one, kind):
            raise JoinedRunError(
                "WRONG_TYPE",
                f"{name}: a {kind.__name__} is needed, not "
                f"{type(one).__name__}",
            )


def _need_several(name: str, found: object) -> None:
    """Refuse one text or one table where several are needed."""
    if isinstance(found, (str, pd.DataFrame)) or not isinstance(
        found, Iterable
    ):
        raise JoinedRunError(
            "WRONG_TYPE",
            f"{name}: a list is needed, not {type(found).__name__}",
        )


def _table(name: str, rows: Iterable[tuple]) -> pd.DataFrame:
    """The rows as a table of :data:`TABLES`, in its types."""
    return _filled(empty_rows(name), rows)


def _filled(empty: pd.DataFrame, rows: Iterable[tuple]) -> pd.DataFrame:
    """The rows as a table with the columns and types of an empty one."""
    columns = list(zip(*rows, strict=True))
    if not columns:
        return empty
    return pd.DataFrame(
        {
            column: pd.Series(
                [None if _missing(cell) else cell for cell in cells],
                dtype=empty[column].dtype,
            )
            for column, cells in zip(empty, columns, strict=True)
        }
    )


def _refused_table(rows: Iterable[tuple] = ()) -> pd.DataFrame:
    empty = pd.DataFrame(
        {
            name: pd.Series(dtype="object" if kind == "text" else kind)
            for name, kind in _REFUSED.items()
        }
    )
    return _filled(empty, rows)


def _missing(cell: object) -> bool:
    return cell is None or cell is pd.NA or cell != cell


def _cells(table: pd.DataFrame, columns: Iterable[str]) -> list[tuple]:
    """The rows as tuples of Python values, with None for a missing cell."""
    out = []
    for name in columns:
        cells = table[name]
        gone = cells.isna().to_numpy()
        values = cells.astype("object").to_numpy(dtype=object, copy=True)
        values[gone] = None
        out.append(values.tolist())
    return list(zip(*out, strict=True))


def _by_person(table: pd.DataFrame, *columns: str) -> dict[int, tuple]:
    return {row[0]: row[1:] for row in _cells(table, ("person_id", *columns))}


@dataclass(frozen=True, eq=False)
class Book:
    """What happened to each person, whatever the law.

    ``people``, ``disability_periods``, ``homes``, ``marriages`` and
    ``events`` are tables of :data:`~.yearly_table.TABLES`. ``pay`` has the
    form of ``past_pay``. ``known_through`` is December of the last closed
    year. The tables are copies, and an extra column is refused.

    ``refused`` has a row for each person and rule of :data:`REFUSALS`:
    ``person_id``, ``rule`` and the first ``year``. Without the table the book
    refuses nothing.
    """

    people: pd.DataFrame
    disability_periods: pd.DataFrame
    homes: pd.DataFrame
    marriages: pd.DataFrame
    events: pd.DataFrame
    pay: pd.DataFrame
    known_through: int
    refused: pd.DataFrame | None = None

    def __post_init__(self) -> None:
        for name, form in _FORMS.items():
            table = getattr(self, name)
            _need(pd.DataFrame, **{name: table})
            check_rows(form, table)
            object.__setattr__(self, name, table.copy())
        refused = _refused_table() if self.refused is None else self.refused
        _need(pd.DataFrame, refused=refused)
        _check_columns(refused, _REFUSED)
        words = {"rule": tuple(REFUSALS)}
        _refuse(
            _bad_words(refused, _REFUSED, words)
            | {"REPEATED_KEY": refused.duplicated(["person_id", "rule"])}
        )
        object.__setattr__(self, "refused", refused.copy())
        if year_month(self.known_through).month != 12:
            raise JoinedRunError(
                "NOT_A_MONTH", "known_through must be a December"
            )
        object.__setattr__(self, "known_through", int(self.known_through))

    def refusals(self) -> dict[str, int]:
        """How many people each rule of :data:`REFUSALS` touched, 0 too."""
        rules = self.refused["rule"].tolist()
        return {rule: rules.count(rule) for rule in REFUSALS}

    def digest(self) -> str:
        """A hash of every value; the order of rows and columns is free."""
        found = hashlib.sha256(f"{self.known_through}\n".encode())
        columns = {name: TABLES[form] for name, form in _FORMS.items()}
        if len(self.refused):
            columns["refused"] = _REFUSED
        for name, wanted in columns.items():
            rows = _cells(getattr(self, name), wanted)
            found.update(f"{name}\n".encode())
            for line in sorted(json.dumps(row) for row in rows):
                found.update(f"{line}\n".encode())
        return found.hexdigest()


#: The book's tables, with the name of each one's form.
_FORMS = {
    "people": "people",
    "disability_periods": "disability_periods",
    "homes": "homes",
    "marriages": "marriages",
    "events": "events",
    "pay": "past_pay",
}


# Lives


class _Marriage(NamedTuple):
    """One side of a marriage. Without a start it isn't in the book."""

    spouse: int
    start: int | None
    end: int | None
    ended: str
    known: bool


class _Period(NamedTuple):
    start: int
    award: int
    end: int | None
    source: str


class _Event(NamedTuple):
    kind: str
    person: int
    other: int | None
    month: int | None
    source: str | None
    #: A wedding of which nobody knows whether another one came first.
    unclear: bool = False

    @property
    def people(self) -> tuple[int, ...]:
        both = (self.person, self.other)
        return tuple(person for person in both if person is not None)


@dataclass
class _Lives:
    """Everybody's marriages and disabilities, and the events of one year.

    The values of the dictionaries never change in place, so a copy is cheap.
    """

    here: set[int]
    marriages: dict[int, tuple[_Marriage, ...]]
    periods: dict[int, tuple[_Period, ...]]
    #: Whoever is married to somebody without a row, who isn't in the book.
    absent: set[int]
    #: The first year of each rule of REFUSALS and person.
    refused: dict[tuple[str, int], int] = field(default_factory=dict)
    #: This year's events, and the last month of each kind and person.
    events: list[tuple] = field(default_factory=list)
    done: dict[tuple[str, int], int | None] = field(default_factory=dict)
    #: The last month in which something happened to a person this year.
    latest: dict[int, int] = field(default_factory=dict)
    #: The couples of this year's weddings without a month, until they part.
    undated: list[frozenset[int]] = field(default_factory=list)
    #: The rule of each of these weddings, also after they part.
    undated_by: dict[frozenset[int], str] = field(default_factory=dict)

    def copy(self) -> _Lives:
        return _Lives(
            *(self.here.copy(), self.marriages.copy(), self.periods.copy()),
            *(self.absent.copy(), self.refused.copy()),
            *(self.events.copy(), self.done.copy(), self.latest.copy()),
            *(self.undated.copy(), self.undated_by.copy()),
        )

    def first_rule(self, person: int, *rules: str) -> str | None:
        """The first of these rules that has touched this person."""
        return next((r for r in rules if (r, person) in self.refused), None)

    def refuse(self, rule: str, people: Iterable[int], year: int) -> None:
        for person in people:
            self.refused.setdefault((rule, person), year)

    def spouse(self, person: int) -> int | None:
        """The other one of an open marriage."""
        last = self.marriages.get(person, ())[-1:]
        return last[0].spouse if last and last[0].end is None else None

    def disabled(self, person: int) -> bool:
        last = self.periods.get(person, ())[-1:]
        return bool(last) and last[0].end is None

    def came(self, person: int) -> bool:
        return any((kind, person) in self.done for kind in _CAME)

    def left(self, person: int) -> bool:
        return any((kind, person) in self.done for kind in _LEFT)

    def has_partner(self, person: int) -> bool:
        """Whether there's a partner, in the book or without a row.

        Nobody knows that yet of somebody who arrived this year.
        """
        return (
            self.spouse(person) is not None
            or person in self.absent
            or ("arrival", person) in self.done
        )

    def left_by(self, person: int) -> frozenset[int] | None:
        """The couple of an undated wedding whose other one has left."""
        for couple in self.undated:
            if person in couple and any(map(self.left, couple - {person})):
                return couple
        return None

    def marry(
        self, one: int, two: int, start: int | None, known: bool
    ) -> None:
        """Write both rows of a new marriage."""
        for person, spouse in ((one, two), (two, one)):
            new = _Marriage(spouse, start, None, "", known)
            before = self.marriages.get(person, ())
            self.marriages[person] = (*before, new)

    def end_marriage(self, person: int, month: int, ended: str) -> None:
        """End both rows of the last marriage, or move its end."""
        other = self.marriages[person][-1].spouse
        for one in (person, other):
            *others, last = self.marriages[one]
            last = last._replace(end=month, ended=ended)
            self.marriages[one] = (*others, last)


class EventBook:
    """Collects a run's events, year by year, and makes the book.

    First :meth:`start`, then for each year :meth:`add` or :meth:`add_rows`
    for its events and :meth:`close_year` for its roster. A call that is
    refused changes nothing.
    """

    def __init__(self) -> None:
        self._first: int | None = None

    def start(
        self,
        roster: pd.DataFrame,
        *,
        groups: Iterable[str],
        marriages: pd.DataFrame,
        awards: pd.DataFrame,
        past_pay: pd.DataFrame,
        seed: int,
        draw: int = 0,
    ) -> None:
        """The first roster and the past of its people.

        ``groups`` are the roster's, here and in :meth:`close_year`. The
        group "pay" can be left out, the first five can't.
        """
        if self._first is not None:
            raise JoinedRunError("YEAR_ORDER", "the book has a start already")
        _need(pd.DataFrame, roster=roster, marriages=marriages)
        _need(pd.DataFrame, awards=awards, past_pay=past_pay)
        _need_several("groups", groups)
        groups = tuple(groups)
        lacking = [group for group in _NEEDED if group not in groups]
        if lacking:
            raise JoinedRunError(
                "GROUP_MISSING", f"the book needs {', '.join(lacking)}"
            )
        seed, draw = plain_int(seed, "seed"), _checked_draw(draw)
        if not len(roster):
            raise JoinedRunError(
                "YEAR_ORDER", "a first roster without rows has no year"
            )
        year = _year_of(roster)
        check_year(roster, year, groups=groups)
        lives = _opening(roster, year, marriages, awards, past_pay)

        self._groups, self._seed, self._draw = groups, seed, draw
        self._first = self._last = year
        self._roster = roster.copy()
        self._lives = lives
        self._people = _first_cells(roster)
        self._events: list[tuple] = []
        #: Each person's plans, with the year from which on they hold.
        self._plans: dict[int, list[tuple]] = {}
        self._note_plans(roster, year, lives)
        self._homes = [roster[["person_id", "year", "household_id"]].copy()]
        self._pay = [past_pay.copy()]

    # Events

    def add(
        self,
        kind: str,
        year: int,
        person_id: int,
        other_person_id: int | None = None,
        *,
        month: int | None = None,
        source: str | None = None,
    ) -> int | None:
        """Take in an event of the open year and give back its month.

        A wedding and a divorce name the other spouse, and a birth the
        mother. Without ``month`` it's drawn. Add somebody's death or
        departure last. An event that the book leaves out has no month: one
        of a marriage or a disability that it refuses by :data:`REFUSALS`,
        and so a divorce from a spouse without a row, which names nobody.
        Whoever left in an earlier year needn't be named, because the book
        knows whose spouse that was. Only :meth:`close_year` hears when a
        baby was born, and drops its drawn months from before that.
        """
        self._need_open(plain_int(year, "year"))
        _check_word(kind, "kind")
        if source is not None:
            _check_word(source, "source")
        event = _Event(
            kind,
            _person(person_id),
            None if other_person_id is None else _person(other_person_id),
            None if month is None else plain_int(month, "month index"),
            source,
        )
        return self._take(self._lives, event)

    def add_rows(self, events: pd.DataFrame) -> pd.DataFrame:
        """Take in a year's table ``events``, in any order.

        It comes back with its months, and with the source of each. The
        events without a month are those of :meth:`add`.
        """
        self._need_open()
        _need(pd.DataFrame, events=events)
        check_rows("events", events)
        if (events["year"] != self._last + 1).any():
            raise JoinedRunError(
                "YEAR_ORDER", "an event of another year than the next one"
            )
        names = ("kind", "person_id", "other_person_id", "month", "source")
        wanted = [_Event(*row) for row in _cells(events, names)]
        for event in wanted:
            for person in event.people:
                _person(person)
        lives = self._lives.copy()
        months: list[int | None] = [None] * len(wanted)
        for group in _apart(wanted, lives):
            for place in _unclear(group, wanted):
                wanted[place] = wanted[place]._replace(unclear=True)
            while group:
                chosen = _next(group, wanted, lives)
                months[chosen] = self._take(lives, wanted[chosen])
                group.remove(chosen)
        self._lives = lives
        sources = [_source(event) for event in wanted]
        return events.assign(
            month=pd.Series(months, dtype="Int64", index=events.index),
            source=pd.Series(sources, dtype="object", index=events.index),
        )

    def _need_open(self, year: int | None = None) -> None:
        if self._first is None:
            raise JoinedRunError("YEAR_ORDER", "the book has no start yet")
        if year is not None and year != self._last + 1:
            raise JoinedRunError(
                "YEAR_ORDER", "an event of another year than the next one"
            )

    def _take(self, lives: _Lives, event: _Event) -> int | None:
        """Check an event, find its month and write it into ``lives``."""
        if event.kind == "divorce" and event.other is None:
            event = event._replace(other=self._abroad(lives, event.person))
        kind, person, other = event.kind, event.person, event.other
        returns = self._returns(lives, event)
        rule = _rule(lives, event)
        self._check_people(lives, event, returns, rule)
        year, last = self._last + 1, month_index(self._last + 1, 12)
        first = month_index(year, 1)
        month = event.month
        if rule is None:
            first = self._first_open(lives, event)
            if month is None and first > last:
                rule = _NO_MONTH_LEFT.get(kind)
        if month is None and rule is None:
            asked = event.people if kind in _COUPLE else (person,)
            asked = (other,) if kind == "birth" else asked
            month = drawn_month(
                *(self._seed, kind, year, *asked),
                draw=self._draw,
                first=first,
                last=last,
            )
        elif month is not None and not first <= month <= last:
            raise JoinedRunError(
                "WRONG_ORDER",
                f"the given month of a {kind} isn't open: it needs one from "
                f"{first} to {last}",
            )
        source = _source(event)
        if rule is None:
            self._write(lives, event, month, source)
            for one in event.people:
                lives.latest[one] = max(month, lives.latest.get(one, month))
        else:
            month = None
            _write_refused(lives, event, rule)
            lives.refuse(rule, event.people, year)
        if returns:
            lives.refuse(_BACK, (person,), year)
        lives.events.append((year, month, kind, person, other, source))
        lives.done[kind, person] = month
        return month

    @staticmethod
    def _abroad(lives: _Lives, person: int) -> int | None:
        """The spouse, if one of the two left in an earlier year.

        It doesn't matter whether that one comes back in this year.
        """
        spouse = lives.spouse(person)
        returned = any(
            lives.came(one) and (_BACK, one) in lives.refused
            for one in (person, spouse)
        )
        return spouse if returned or spouse not in lives.here else None

    def _returns(self, lives: _Lives, event: _Event) -> bool:
        """Whether somebody arrives who departed in an earlier year."""
        person = event.person
        if event.kind != "arrival" or person not in self._people:
            return False
        exits = [
            kind
            for _, _, kind, one, _, _ in self._events
            if one == person and kind in _LEFT
        ]
        return (
            exits[-1:] == ["departure"]
            and person not in lives.here
            and not lives.left(person)
            and not self._died_abroad(lives, person)
        )

    def _died_abroad(self, lives: _Lives, person: int) -> bool:
        """Whether a partner's death has told that this one is dead."""
        deaths = {
            (one, month)
            for _, month, kind, one, _, _ in (*self._events, *lives.events)
            if kind == "partner_death"
        }
        last = lives.marriages.get(person, ())[-1:]
        return any(
            m.ended == "death" and (m.spouse, m.end) in deaths for m in last
        )

    def _check_people(
        self, lives: _Lives, event: _Event, returns: bool, rule: str | None
    ) -> None:
        """Refuse an event of people who can't have it."""
        kind, person, other = event.kind, event.person, event.other
        named = kind in (*_COUPLE, "birth") and rule != _NO_ROW
        if (other is not None) != named or other == person:
            raise JoinedRunError(
                "OTHER_PERSON_WRONG",
                f"a {kind} names "
                + ("one other person" if named else "nobody else"),
            )
        twice = (kind, person) in lives.done and (
            kind not in _COUPLE or other is None
        )
        if kind in _CAME:
            twice = lives.came(person) or (
                person in self._people and not returns
            )
        if twice:
            raise JoinedRunError(
                "EVENT_TWICE", f"a second {kind} of the same person"
            )
        asked = [one for one in event.people if one not in lives.here]
        if kind in _CAME:
            asked = [one for one in asked if one != person]
        if kind == "divorce":
            # Whoever left in an earlier year can still be divorced.
            asked = [
                one
                for one in asked
                if one not in self._people
                or lives.left(one)
                or lives.spouse(one) not in lives.here
            ]
        for one in asked:
            if lives.left(one):
                raise JoinedRunError(
                    "WRONG_ORDER",
                    f"a {kind} of somebody whose death or departure is in "
                    "already",
                )
            raise JoinedRunError(
                "UNKNOWN_PERSON", f"nobody here has the id of this {kind}"
            )
        spouse = lives.spouse(person)
        last = lives.marriages.get(person, ())[-1:]
        ended = bool(last) and last[0].end is not None
        this_year = ended and last[0].end // 12 == self._last + 1
        if (
            (kind == "divorce" and rule is None and spouse != other)
            or (
                kind == "partner_death"
                and rule is None
                and (
                    spouse in lives.here
                    or this_year
                    or not lives.has_partner(person)
                )
            )
            or (
                kind == "wedding"
                and (
                    (spouse, lives.spouse(other)) != (None, None)
                    # Two whose link was missing get the month of theirs. But
                    # one alone is still married to somebody else.
                    or (person in lives.absent) != (other in lives.absent)
                )
            )
        ):
            raise JoinedRunError(
                "MARRIAGES_DISAGREE",
                f"a {kind} that doesn't fit the marriages in the book",
            )
        if rule is not None:
            return
        if kind == "award" and lives.disabled(person):
            raise JoinedRunError(
                "AWARD_DURING_A_PERIOD", "somebody is disabled already"
            )
        if kind == "recovery" and not lives.disabled(person):
            raise JoinedRunError(
                "RECOVERY_WITHOUT_A_PERIOD", "somebody isn't disabled"
            )

    def _first_open(self, lives: _Lives, event: _Event) -> int:
        """The first month that is open for an event."""
        kind, person = event.kind, event.person
        months = [month_index(self._last + 1, 1)]
        done = lives.done.get
        months += [done((k, one)) for one in event.people for k in _CAME]
        if kind == "wedding":
            for one in event.people:
                months.append(done(("partner_death", one)))
                for last in lives.marriages.get(one, ())[-1:]:
                    # No two marriages of one person start in one month.
                    later = None if last.start is None else last.start + 1
                    months += [last.end, later]
        elif kind == "divorce":
            months.append(lives.marriages[person][-1].start)
        elif kind == "partner_death":
            months.append(done(("departure", lives.spouse(person))))
        elif kind == "recovery":
            months.append(lives.periods[person][-1].award)
        elif kind == "award":
            before = lives.periods.get(person, ())[-1:]
            months += [period.end + _TERMINATION for period in before]
        elif kind in _LEFT:
            months.append(lives.latest.get(person))
        return max(month for month in months if month is not None)

    @staticmethod
    def _write(lives: _Lives, event: _Event, month: int, source: str) -> None:
        """What an event changes."""
        kind, person, other = event.kind, event.person, event.other
        if kind in _CAME:
            lives.here.add(person)
        elif kind in _LEFT:
            lives.here.discard(person)
        elif kind in ("wedding", "partner_death"):
            lives.absent.difference_update(event.people)
        if kind == "death":
            lives.undated = [c for c in lives.undated if person not in c]
        if kind == "wedding":
            lives.marry(person, other, month, True)
        elif kind == "divorce":
            lives.end_marriage(person, month, "divorce")
        elif kind in ("death", "partner_death"):
            last = lives.marriages.get(person, ())[-1:]
            # If the spouse died later this year, the first death counts.
            if last and (
                last[0].end is None
                or (last[0].ended == "death" and last[0].end > month)
            ):
                lives.end_marriage(person, month, "death")
        elif kind == "award":
            before = lives.periods.get(person, ())
            new = _period(month, source, before[-1:])
            lives.periods[person] = (*before, new)
        elif kind == "recovery":
            *before, last = lives.periods[person]
            lives.periods[person] = (*before, last._replace(end=month))

    # The end of a year

    def close_year(
        self, roster: pd.DataFrame, newcomers: pd.DataFrame | None = None
    ) -> None:
        """The year's roster, after all its events.

        ``newcomers`` holds the roster's cells for whoever came in this year
        and left again; a link to a spouse can stand there. A link without a
        wedding, a baby whose drawn arrival is before its birth and a plan
        that changed are refused by a rule of :data:`REFUSALS`, and the rest
        goes on. Any other roster that contradicts the events is an error.
        """
        self._need_open()
        _need(pd.DataFrame, roster=roster)
        if newcomers is not None:
            _need(pd.DataFrame, newcomers=newcomers)
        year, lives = self._last + 1, self._lives.copy()
        if len(roster) and _year_of(roster, year) != year:
            raise JoinedRunError(
                "YEAR_ORDER", "a roster of another year than the next one"
            )
        check_year(roster, year, groups=self._groups)
        check_step(self._roster, roster, self._for_the_step(lives))
        newcomers = self._newcomers(newcomers, roster, year)
        _check_couples(roster, lives, year)
        for table in (roster, newcomers):
            _check_new_marriages(table, lives, year, self._people)
            _check_disability(table, lives, year, self._first)
            _check_births(table, lives, year)
            _check_returns(table, lives, self._people)

        for table in (roster, newcomers):
            new = table[~table["person_id"].isin(self._people)]
            self._people |= _first_cells(new)
            self._note_plans(table, year, lives)
        self._homes.append(roster[["person_id", "year", "household_id"]])
        if "pay" in self._groups:
            self._pay.append(_projected_pay(roster))
        self._events += lives.events
        self._roster, self._last = roster.copy(), year
        self._lives = _Lives(
            *(lives.here, lives.marriages, lives.periods),
            *(_absent(roster, lives.marriages), lives.refused),
        )

    def _for_the_step(self, lives: _Lives) -> pd.DataFrame:
        """The year's events for :func:`check_step`, which sees two rosters.

        It doesn't know the marriages of whoever left in an earlier year, so
        a divorce from such a spouse names only the one who was here, or who
        came back this year.
        """
        found = _by_person(self._roster, "spouse_person_id")
        links = {person: link for person, (link,) in found.items()}
        weddings = {
            frozenset(row[3:5]) for row in lives.events if row[2] == "wedding"
        }
        rows = []
        for year, month, kind, person, other, source in lives.events:
            if (
                kind == "divorce"
                and other is not None
                and links.get(person) != other
                and frozenset((person, other)) not in weddings
            ):
                # The one of the last roster needs the divorce there.
                person = min(
                    (person, other),
                    key=lambda one: (one not in links, not lives.came(one)),
                )
                other = None
            rows.append((year, month, kind, person, other, source))
        return _table("events", rows)

    def _newcomers(
        self, cells: pd.DataFrame | None, roster: pd.DataFrame, year: int
    ) -> pd.DataFrame:
        """The cells of whoever came and left, checked."""
        lives = self._lives
        gone = {
            person
            for kind, person in lives.done
            if kind in _CAME and lives.left(person)
        }
        if cells is None or not len(cells):
            cells = roster.iloc[:0]
        else:
            # The other one of a link can stand in the roster or nowhere.
            alone = cells.reset_index(drop=True)
            links = {}
            if {"spouse_person_id", "no_link_reason"} <= set(alone):
                linked = (
                    alone["spouse_person_id"].notna()
                    & alone["no_link_reason"].isna()
                )
                links = {
                    "spouse_person_id": alone["spouse_person_id"].mask(linked),
                    "no_link_reason": alone["no_link_reason"].mask(
                        linked, "link_missing"
                    ),
                }
            check_year(alone.assign(**links), year, groups=self._groups)
        given = set(cells["person_id"].tolist())
        if given - gone:
            raise JoinedRunError(
                "UNKNOWN_PERSON",
                f"cells of {len(given - gone)} who didn't come and leave in "
                "this year",
            )
        if gone - given:
            raise JoinedRunError(
                "FACTS_MISSING",
                f"{len(gone - given)} came and left without cells",
            )
        return cells

    def _note_plans(
        self, table: pd.DataFrame, year: int, lives: _Lives
    ) -> None:
        for person, plan in _by_person(table, *_PLAN).items():
            plans = self._plans.setdefault(person, [])
            if plans and plans[-1][1] == plan:
                continue
            if plans and plans[-1][1] != _NO_PLAN:
                lives.refuse(_OTHER_PLAN, (person,), year)
            plans.append((year, plan))

    # What comes out

    def flow_events(self, year: int) -> tuple[FlowEvent, ...]:
        """A closed year's births, arrivals, deaths and departures."""
        year = self._closed(plain_int(year, "year"))
        rows = [row for row in self._events if row[0] == year]
        order = list(_FLOWS)
        found = sorted(
            (order.index(kind), person, kind)
            for _, _, kind, person, _, _ in rows
            if kind in _FLOWS
        )
        weight = list(_FIRST).index("weight")
        return tuple(
            FlowEvent(
                person_id=person,
                year=year,
                kind=_FLOWS[kind],
                weight=self._people[person][weight],
                entry_kind=_CAME.get(kind),
            )
            for _, person, kind in found
        )

    def _closed(self, year: int | None) -> int:
        self._need_open()
        year = self._last if year is None else plain_int(year, "year")
        if not self._first <= year <= self._last:
            raise JoinedRunError(
                "YEAR_NOT_CLOSED",
                f"{year} is outside the closed years {self._first} to "
                f"{self._last}",
            )
        return year

    def book(self, through: int | None = None) -> Book:
        """The book up to a closed year, by default the last.

        What came later isn't in it.
        """
        year = self._closed(through)
        end = month_index(year, 12)
        since = list(_FIRST).index("first_year")
        past = [row for row in self._events if row[0] <= year]
        events = sorted(
            (row for row in past if row[1] is not None), key=_in_order
        )
        months: dict[tuple[str, int], int] = {}
        for when, month, kind, person, _, _ in events:
            # The first departure counts, and a return is no arrival.
            if kind != "arrival" or when == self._people[person][since]:
                months.setdefault((kind, person), month)
        unborn = {
            person
            for _, month, kind, person, _, _ in past
            if month is None and kind in _LEFT
        }
        people = [
            (
                *cells,
                *(
                    months.get((kind, person))
                    for kind in ("arrival", "departure", "death")
                ),
                *[p for y, p in self._plans[person] if y <= year][-1],
            )
            for person, cells in sorted(self._people.items())
            if cells[since] <= year and person not in unborn
        ]
        marriages = [
            (
                *(person, m.spouse, m.start),
                *_until(end, m.end, m.ended),
                m.known,
            )
            for person, rows in sorted(self._lives.marriages.items())
            for m in rows
            if m.start is not None and m.start <= end
        ]
        refused = sorted(
            (person, rule, since)
            for (rule, person), since in self._lives.refused.items()
            if since <= year
        )
        periods = [
            (
                *(person, p.start, p.award),
                *_until(end, p.end, "recovery"),
                p.source,
            )
            for person, rows in sorted(self._lives.periods.items())
            for p in rows
            if p.award <= end
        ]
        through_year = {
            name: pd.concat(
                [
                    part.astype(empty_rows(form).dtypes)
                    for part in parts[: year - self._first + 1]
                ],
                ignore_index=True,
            ).sort_values(["person_id", "year"], ignore_index=True)
            for name, form, parts in (
                ("homes", "homes", self._homes),
                ("pay", "past_pay", self._pay),
            )
        }
        return Book(
            people=_table("people", people),
            disability_periods=_table("disability_periods", periods),
            marriages=_table("marriages", marriages),
            events=_table("events", events),
            refused=_refused_table(refused),
            known_through=end,
            **through_year,
        )


def _until(last: int, end: int | None, ended: str) -> tuple:
    """An end and its reason, or neither if it came after ``last``."""
    return (None, "") if end is None or end > last else (end, ended)


def _in_order(row: tuple) -> tuple:
    year, month, kind, person, other, source = row
    return year, month, kind, person, other or 0, source


def _source(event: _Event) -> str:
    if event.month is None:
        return "drawn"
    return "file" if event.source == "file" else "given"


def _year_of(roster: pd.DataFrame, default: int = 0) -> int:
    """The roster's year, or ``default`` if the column isn't right."""
    if str(roster.dtypes.get("year")) != "int64":
        return default
    years = roster["year"].unique()
    return int(years[0]) if len(years) == 1 else default


def _first_cells(roster: pd.DataFrame) -> dict[int, tuple]:
    """Each person's cells for ``people``, up to the months."""
    return {row[0]: row for row in _cells(roster, _FIRST.values())}


def _projected_pay(roster: pd.DataFrame) -> pd.DataFrame:
    """A year's pay; outside the earnings law nobody knows it."""
    known = pd.Series(True, index=roster.index)
    if "earnings_domain" in roster:
        known = roster["earnings_domain"]
    pay = roster[["person_id", "year"]].assign(
        labor=roster["earnings"].where(known),
        labor_origin=np.where(known, "projected", "unknown"),
        labor_note=np.where(known, None, "outside_earnings_law"),
    )
    return pay.astype(empty_rows("past_pay").dtypes)


def _period(
    award: int, source: str, before: tuple[_Period, ...] = ()
) -> _Period:
    """The period of an award, after the last one that ended."""
    for last in before:
        if award <= last.end + _TERMINATION + _NO_WAIT:
            # NO_WAIT_WITHIN_FIVE_YEARS
            return _Period(award, award, None, source)
    # BEGAN_FIVE_MONTHS_BEFORE_AWARD
    return _Period(award - _WAITING, award, None, source)


# What the book refuses

_NO_MONTH_LEFT = {"wedding": _NO_WEDDING_MONTH, "award": _NO_AWARD_MONTH}


def _rule(lives: _Lives, event: _Event) -> str | None:
    """The rule of :data:`REFUSALS` by which an event gets no month."""
    kind, person, other = event.kind, event.person, event.other
    if kind in ("award", "recovery"):
        return lives.first_rule(person, _HEALED, _NO_AWARD_MONTH)
    if kind == "divorce" and other is None:
        no_row = lives.spouse(person) is None and (
            lives.has_partner(person) or (kind, person) in lives.done
        )
        return _NO_ROW if no_row else None
    if event.unclear:
        return _NO_ORDER
    if kind == "wedding":
        # It comes after a wedding of which nobody knows the month.
        rules = (
            rule
            for couple, rule in lives.undated_by.items()
            if couple & {*event.people}
        )
        return next(rules, None)
    undated = (kind == "divorce" and frozenset(event.people)) or (
        kind == "partner_death" and lives.left_by(person)
    )
    return lives.undated_by[undated] if undated in lives.undated else None


def _write_refused(lives: _Lives, event: _Event, rule: str) -> None:
    """What an event without a month changes."""
    kind, person, couple = event.kind, event.person, frozenset(event.people)
    if kind == "wedding":
        lives.absent.difference_update(couple)
        lives.undated.append(couple)
        lives.undated_by[couple] = rule
    elif kind == "divorce" and event.other is None:
        lives.absent.discard(person)
    elif kind == "divorce":
        lives.undated.remove(couple)
    elif kind == "partner_death":
        lives.undated.remove(lives.left_by(person))


# The order of a table's events


def _apart(events: list[_Event], lives: _Lives) -> list[list[int]]:
    """The places of the events, in groups that share nobody.

    A death belongs to the spouse, too. The groups come in the order of their
    lowest ids, so the order of the rows doesn't choose among two refusals.
    """
    of_person: dict[int, list[int]] = {}
    asked = []
    for place, event in enumerate(events):
        spouses = {lives.spouse(person) for person in event.people}
        asked.append({*event.people, *spouses} - {None})
        for person in asked[place]:
            of_person.setdefault(person, []).append(place)
    groups, seen = [], set()
    for place in range(len(events)):
        group, new = [], [place]
        while new:
            one = new.pop()
            if one in seen:
                continue
            seen.add(one)
            group.append(one)
            new += [p for person in asked[one] for p in of_person[person]]
        if group:
            groups.append(group)
    return sorted(
        groups,
        key=lambda group: min(min(events[place].people) for place in group),
    )


def _next(group: list[int], events: list[_Event], lives: _Lives) -> int:
    """The place of the event that comes next.

    If each one waits for another, some event can't have happened, and the
    first one meets its refusal.
    """

    def order(place: int) -> tuple:
        event = events[place]
        return (
            event.kind in _LEFT,
            event.kind,
            *sorted(event.people),
            event.person,
            event.month or 0,
            event.source or "",
        )

    group = sorted(group, key=order)
    for place in group:
        others = [events[other] for other in group if other != place]
        if not _waits(events[place], others, lives):
            return place
    return group[0]


def _waits(event: _Event, others: list[_Event], lives: _Lives) -> bool:
    """Whether another event has to go in before this one."""
    kind, person, people = event.kind, event.person, set(event.people)
    mine = {other.kind for other in others if other.person == person}
    if any(o.kind in _CAME and o.person in people for o in others):
        return True
    if kind in _LEFT:
        return any(people & set(other.people) for other in others)
    if kind == "partner_death":
        spouse = lives.spouse(person)
        if any(
            o.kind == "departure"
            and (
                o.person == spouse
                or frozenset((person, o.person)) in lives.undated
            )
            for o in others
        ):
            return True
        # Without a partner, or while this spouse is here, it's the partner
        # of a later wedding.
        later = not lives.has_partner(person) or spouse in lives.here
        return later and any(
            o.kind == "wedding" and person in o.people for o in others
        )
    if kind == "award":
        return lives.disabled(person) and "recovery" in mine
    if kind == "recovery":
        return not lives.disabled(person) and "award" in mine
    if kind == "divorce":
        # It can end last year's marriage or the one of this year's wedding.
        # One that names nobody ends last year's.
        return any(
            o.kind == "wedding" and set(o.people) == people for o in others
        ) and (
            lives.spouse(person) != event.other
            or any(
                o.kind == "divorce" and o.other is None and o.person in people
                for o in others
            )
        )
    if kind == "wedding":
        return any(lives.spouse(one) is not None for one in people) or any(
            (
                other.kind == "partner_death"
                and other.person in people
                and lives.has_partner(other.person)
            )
            or (
                other.kind == "divorce"
                and other.other is None
                and other.person in people
            )
            or (
                other.kind == "wedding"
                and not event.unclear
                and _marries_first(other, event, others)
            )
            for other in others
        )
    return False


def _marries_first(one: _Event, two: _Event, others: list[_Event]) -> bool:
    """Whether wedding ``one`` of somebody comes before ``two``.

    The first marriage has to end. If both do, the months tell, because
    :func:`_unclear` has taken out the weddings without them.
    """
    shared = set(one.people) & set(two.people)
    if len(shared) != 1:
        return bool(shared) and (one.month or 0) < (two.month or 0)
    if _ends(one, shared, others) and _ends(two, shared, others):
        return one.month < two.month
    return _ends(one, shared, others)


def _ends(wedding: _Event, shared: set[int], events: list[_Event]) -> bool:
    """Whether a marriage of the one in ``shared`` ends in its first year."""
    spouse = set(wedding.people) - shared
    return any(
        (o.kind == "divorce" and set(o.people) == set(wedding.people))
        or (o.kind == "death" and {o.person} == spouse)
        for o in events
    ) or {"departure", "partner_death"} <= {
        o.kind
        for o in events
        if {o.person} == (spouse if o.kind == "departure" else shared)
    }


def _unclear(group: list[int], events: list[_Event]) -> set[int]:
    """The places of a group's weddings whose order nobody knows.

    That is two weddings of one person, if both marriages end this year and a
    month is missing or the two are the same. Any other wedding of the same
    people is unclear, too, and so on.
    """
    all_of_them = [events[place] for place in group]
    weddings = [place for place in group if events[place].kind == "wedding"]
    found: set[int] = set()
    for pair in combinations(weddings, 2):
        one, two = (events[place] for place in pair)
        shared = set(one.people) & set(two.people)
        if (
            len(shared) == 1
            and (None in (one.month, two.month) or one.month == two.month)
            and _ends(one, shared, all_of_them)
            and _ends(two, shared, all_of_them)
        ):
            found.update(pair)
    size = -1
    while len(found) > size:
        size = len(found)
        people = {one for place in found for one in events[place].people}
        found.update(p for p in weddings if people & set(events[p].people))
    return found


# The checks of the start and of a year's end


def _opening(
    roster: pd.DataFrame,
    year: int,
    marriages: pd.DataFrame,
    awards: pd.DataFrame,
    past_pay: pd.DataFrame,
) -> _Lives:
    """The marriages and periods with which the run starts."""
    for name, table in (
        ("marriages", marriages),
        ("awards", awards),
        ("past_pay", past_pay),
    ):
        check_rows(name, table)
    people = roster["person_id"]
    _refuse({"NOT_A_PERSON": people < 0})
    _refuse(
        {
            f"UNKNOWN_PERSON ({name})": ~cells.isin(people)
            for name, cells in (
                ("marriages", marriages["person_id"]),
                ("spouses", marriages["spouse_person_id"]),
                ("awards", awards["person_id"]),
                ("past_pay", past_pay["person_id"]),
            )
        }
    )
    _refuse({"YEAR_ORDER (past_pay)": past_pay["year"] > year})
    # A missing amount is unknown. The others have the roster's rules.
    _refuse(
        {
            "EARNINGS_MISSING (past_pay)": past_pay["labor"] == np.inf,
            "EARNINGS_NEGATIVE (past_pay)": past_pay["labor"] < 0,
        }
    )
    end = month_index(year, 12)
    born = (12 * roster["birth_year"] + roster["birth_month"] - 1).set_axis(
        people
    )

    m = marriages
    both = ["person_id", "spouse_person_id"]
    _refuse(
        {
            "WRONG_ORDER (marriages)": (m["start_month"] > end)
            | _known(m["end_month"] > end)
            | _known(m["end_month"] < m["start_month"])
            | (m["start_month"] < m["person_id"].map(born)),
            "WRONG_ORDER (awards)": (awards["award_month"] > end)
            | (awards["award_month"] < awards["person_id"].map(born)),
        }
    )
    sides = _cells(m, TABLES["marriages"])
    turned = {(two, one, *rest) for one, two, *rest in sides}
    never = people[roster["marital_status"].isin(["never_married"])]
    _refuse(
        {
            "MARRIAGES_DISAGREE": m[both[0]].eq(m[both[1]])
            | np.array([side not in turned for side in sides], dtype=bool)
            # The two are alive, so no marriage of theirs ended by a death.
            | (m["end_month"].isna() != m["ended"].isin([""]))
            | m["ended"].isin(["death"])
            | m["person_id"].isin(never)
        }
    )
    rows: dict[int, tuple[_Marriage, ...]] = {}
    in_time = sorted(sides, key=lambda s: (s[0], s[2], s[3] or end + 1))
    for person, *side in in_time:
        rows[person] = (*rows.get(person, ()), _Marriage(*side))
    _refuse(
        {
            "WRONG_ORDER (two marriages at once)": [
                one.end is None or one.end > two.start
                for person in rows.values()
                for one, two in pairwise(person)
            ]
        }
    )

    known = roster["person_id"].isin(awards["person_id"])
    disabled = roster["di_entitled"] | roster["di_conversion_year"].notna()
    award = people.map(awards.set_index("person_id")["award_month"])
    # A recovery before the start has no month, and it could shorten the wait
    # for a later award.
    healed = roster["di_recovery_year"].notna()
    _refuse(
        {
            "AWARD_MISSING": disabled & ~known,
            "EVENT_DISAGREES": (known & ~disabled)
            | _known(roster["di_recovery_year"] > year)
            | (
                roster["di_award_year"].notna()
                & (disabled | ~healed)
                & ~_known(roster["di_award_year"] == award // 12)
            ),
        }
    )
    refused = {(_HEALED, person): year for person in people[healed].tolist()}
    periods = {
        person: (_period(month, "file"),)
        for person, month in _cells(awards, TABLES["awards"])
        if (_HEALED, person) not in refused
    }
    lives = _Lives(
        *(set(people.tolist()), rows, periods, _absent(roster, rows)),
        refused=refused,
    )
    _check_couples(roster, lives)
    return lives


def _absent(
    roster: pd.DataFrame, marriages: Mapping[int, tuple[_Marriage, ...]]
) -> set[int]:
    """Whoever is married in December, but not in the book."""
    married = roster[roster["marital_status"].isin(["married"])]
    return {
        person
        for person in married["person_id"].tolist()
        if all(m.end is not None for m in marriages.get(person, ())[-1:])
    }


def _check_couples(
    roster: pd.DataFrame, lives: _Lives, year: int | None = None
) -> None:
    """The linked couples have to be the open marriages of two people here.

    In a ``year`` of the run two can be linked without a wedding, if both had
    a partner whom the book doesn't know or have just arrived. They get a
    marriage without a month, and so do the two of a wedding without one,
    even if one of them has left.
    """
    found = _by_person(roster, "spouse_person_id")
    links = {person: link for person, (link,) in found.items()}
    wrong, unwed = 0, set()
    for person, link in links.items():
        spouse = lives.spouse(person)
        if link is not None and year is not None:
            couple = frozenset((person, link))
            unknown = {spouse, lives.spouse(link)} == {None}
            if unknown and couple in lives.undated:
                continue
            if unknown and all(map(lives.has_partner, couple)):
                unwed.add(couple)
                continue
        wrong += link != (spouse if spouse in links else None)
    couples = [*lives.undated, *unwed]
    in_couples = [person for couple in couples for person in couple]
    for one, two in map(tuple, couples):
        wrong += (one in links and two in links and links[one] != two) or any(
            in_couples.count(person) > 1 for person in (one, two)
        )
    if wrong:
        raise JoinedRunError(
            "MARRIAGES_DISAGREE",
            f"{wrong} row(s) with another link than the book's marriages",
        )
    for couple in couples:
        lives.marry(*sorted(couple), None, False)
    for couple in unwed:
        lives.refuse(_NO_WEDDING, couple, year)


def _check_new_marriages(
    table: pd.DataFrame, lives: _Lives, year: int, people: Iterable[int]
) -> None:
    """The first marital status of a newcomer fits this year's marriages.

    :func:`check_step` asks that only of people who were here before. The
    cells of somebody who left are from before or after the spouse's death. A
    link in them without a wedding is a marriage without a month. What a
    roster says of somebody who returned isn't compared.
    """
    names = ("marital_status", "spouse_person_id", "widowhood_year")
    wrong, unwed = 0, []
    for person, (status, link, widowed) in _by_person(table, *names).items():
        if not lives.came(person) or (_BACK, person) in lives.refused:
            continue
        last = lives.marriages.get(person, ())[-1:]
        dated = not last or last[0].start is not None
        if dated and any(person in couple for couple in lives.undated_by):
            # The last marriage had no month and has ended already.
            continue
        if not last and link is not None:
            known = link in lives.here or lives.left(link) or link in people
            wrong += not known
            unwed.append((person, link))
            continue
        # Without a marriage in the book it's the end of an unknown one.
        ends = [m.ended for m in last] or [
            {"partner_death": "death"}.get(kind, kind)
            for _, _, kind, one, _, _ in lives.events
            if one == person and kind in ("partner_death", "divorce")
        ]
        if len(ends) != 1:
            continue
        ended, spouse = ends[0], last[0].spouse if last else None
        fits = {
            "": status == "married",
            "divorce": status == "divorced",
            "death": status == "widowed" and widowed == year,
        }[ended]
        if ended == "death" and lives.left(person):
            fits = status in ("married", "widowed")
        wrong += not fits or (link is not None and link != spouse)
    if wrong:
        raise JoinedRunError(
            "MARRIAGES_DISAGREE",
            f"{wrong} newcomer(s) whose marital status or spouse doesn't fit "
            "this year's marriages",
        )
    for couple in unwed:
        lives.refuse(_NO_WEDDING, couple, year)


def _check_disability(
    roster: pd.DataFrame, lives: _Lives, year: int, first_year: int
) -> None:
    """The roster's years of disability have to be the book's."""
    columns = (
        *("di_entitled", "di_conversion_year"),
        *("di_award_year", "di_recovery_year"),
    )
    wrong = 0
    for person, cells in _by_person(roster, *columns).items():
        if lives.first_rule(person, _HEALED, _NO_AWARD_MONTH):
            continue
        entitled, converted, award, recovery = cells
        periods = lives.periods.get(person, ())
        last = periods[-1].award // 12 if periods else None
        ended = [p.end // 12 for p in periods if p.end is not None]
        # The roster can lack the year of an award from before the start, and
        # that of a recovery once a newer award has come.
        old_award = last is not None and last <= first_year
        new_award = lives.disabled(person) and ended[-1:] != [year]
        wrong += (
            (entitled or converted is not None) != lives.disabled(person)
            or (award != last and not (award is None and old_award))
            or (
                recovery != (ended[-1] if ended else None)
                and not (recovery is None and new_award)
            )
        )
    if wrong:
        raise JoinedRunError(
            "EVENT_DISAGREES",
            f"{wrong} row(s) with another disability than the events",
        )


def _check_births(table: pd.DataFrame, lives: _Lives, year: int) -> None:
    """Whoever came this year fits the birth or arrival.

    A baby whose drawn arrival is before its birth loses the drawn months
    that can't be, and goes on.
    """
    mothers = {row[3]: row[4] for row in lives.events if row[2] == "birth"}
    given: dict[int, int] = {}
    for _, month, _, person, _, source in lives.events:
        if source != "drawn" and month is not None:
            given[person] = min(month, given.get(person, month))
    wrong, unborn = 0, {}
    for person, born_in, month, entry, *parents in _cells(
        table,
        (
            *("person_id", "birth_year", "birth_month", "entry_kind"),
            *("parent_person_id", "second_parent_person_id"),
        ),
    ):
        born, known = 12 * born_in + month - 1, {*parents} - {None}
        if not lives.came(person) or (_BACK, person) in lives.refused:
            continue
        if person in mothers:
            wrong += (
                born != lives.done["birth", person]
                or entry != _CAME["birth"]
                or (bool(known) and mothers[person] not in known)
            )
            continue
        wrong += entry != _CAME["arrival"] or given.get(person, born) < born
        if lives.done["arrival", person] < born:
            unborn[person] = born
    if wrong:
        raise JoinedRunError(
            "EVENT_DISAGREES",
            f"{wrong} newcomer(s) whose birth date, parents or kind of entry "
            "don't fit the event",
        )
    lives.events = [
        (
            (when, None, *rest)
            if month is not None and month < unborn.get(rest[1], 0)
            else (when, month, *rest)
        )
        for when, month, *rest in lives.events
    ]
    lives.refuse(_UNBORN, unborn, year)


def _check_returns(
    table: pd.DataFrame, lives: _Lives, people: Mapping[int, tuple]
) -> None:
    """Whoever comes back is the one who left."""
    names = [name for name in _SAME if name != "entry_kind"]
    places = [list(_FIRST).index(name) for name in names]
    wrong = 0
    for person, cells in _by_person(table, *names).items():
        if lives.came(person) and (_BACK, person) in lives.refused:
            wrong += cells != tuple(people[person][place] for place in places)
    if wrong:
        raise JoinedRunError(
            "FIXED_FACT_CHANGED",
            f"{wrong} row(s) of somebody who returned as another person",
        )


# The projection from 2024

_READ = {
    name: kind
    for group in ("core", "marriage", "disability")
    for name, kind in ROSTER[group].items()
    if name
    in (
        *("person_id", "year", "marital_status", "spouse_person_id"),
        *("di_entitled", "di_award_year", "di_recovery_year"),
        "di_conversion_year",
    )
} | {"partner_died_year": "Int64"}


def events_from_2024(
    before: pd.DataFrame, after: pd.DataFrame
) -> pd.DataFrame:
    """A year's events, read off two tables of the projection from 2024.

    That projection knows deaths, those of partners without a row, and
    recoveries. A new person, a wedding, a divorce, an award and any other
    change of a marital status or end of a disability are refused. The months
    are missing. A conversion to a retirement benefit isn't an event.
    """
    _need(pd.DataFrame, before=before, after=after)
    for table in (before, after):
        _check_columns(table, _READ, only=False)
        _refuse({"REPEATED_PERSON": table["person_id"].duplicated()})
    if not len(before):
        raise JoinedRunError("YEAR_ORDER", "a table without rows has no year")
    year = _year_of(before) + 1
    if (before["year"] != year - 1).any() or (after["year"] != year).any():
        raise JoinedRunError(
            "YEAR_ORDER", "the two tables' years don't follow"
        )

    old = before.set_index("person_id")
    new = after.set_index("person_id")
    dead = old.index[~old.index.isin(new.index)]
    appeared = ~new.index.isin(old.index)
    _refuse({"UNEXPECTED_CHANGE (a new person)": appeared})
    old = old.loc[new.index]

    marked = _known(new["partner_died_year"] == year)
    link, last = new["spouse_person_id"], old["spouse_person_id"]
    lives = _known(last.isin(new.index))
    _refuse({"MARK_WITHOUT_A_DEATH": marked & lives})
    now, was = new["marital_status"], old["marital_status"]

    def turned(status: str) -> np.ndarray:
        return _known(now.isin([status])) & ~_known(was.isin([status]))

    recovered = _known(new["di_recovery_year"] == year)
    award, last_award = new["di_award_year"], old["di_award_year"]
    paid, was_paid = (t["di_entitled"].to_numpy() for t in (new, old))
    converted = _known(new["di_conversion_year"] == year)
    _refuse(
        {
            "UNEXPECTED_CHANGE (a wedding)": turned("married")
            | (link.notna().to_numpy() & ~_known(link == last)),
            "UNEXPECTED_CHANGE (a divorce)": turned("divorced")
            | (link.isna().to_numpy() & lives),
            "UNEXPECTED_CHANGE (widowed without a mark)": turned("widowed")
            & ~marked,
            "UNEXPECTED_CHANGE (never married again)": turned("never_married"),
            "UNEXPECTED_CHANGE (an award)": (paid & ~was_paid)
            | (award.notna().to_numpy() & ~_known(award == last_award)),
            "UNEXPECTED_CHANGE (the end of a disability)": was_paid
            & ~paid
            & ~(recovered | converted),
        }
    )
    alone = new.index[marked & last.isna().to_numpy()]
    return _table(
        "events",
        [
            (year, None, kind, int(person), None, "drawn")
            for kind, people in (
                ("death", dead),
                ("partner_death", alone),
                ("recovery", new.index[recovered]),
            )
            for person in sorted(people)
        ],
    )


# The book against the rosters


def gives_back(
    book: Book, rosters: Mapping[int, pd.DataFrame] | Iterable[pd.DataFrame]
) -> int:
    """Refuse a book that doesn't give back who lives here each December.

    ``rosters`` are some years' rosters, or a dictionary of them by year. The
    answer is how many people and years were compared: birth date, sex,
    weight, parents, marital status, linked spouse, year of widowhood, an
    open period of disability, plan and home, and pay where the book knows it.

    What the book refuses isn't compared, and somebody whose return it
    refuses doesn't count from that year on. The book has only the last plan,
    so in earlier years a plan can still be missing. And a roster can keep or
    drop the year of a widowhood once a wedding or divorce came after it.
    """
    _need(Book, book=book)
    _need_several("rosters", rosters)
    if not isinstance(rosters, Mapping):
        rosters = list(rosters)
        for roster in rosters:
            _need(pd.DataFrame, roster=roster)
        if not all(map(len, rosters)):
            raise JoinedRunError(
                "YEAR_ORDER", "a roster without rows has no year"
            )
        years = [_year_of(roster) for roster in rosters]
        if len(set(years)) < len(years):
            raise JoinedRunError("YEAR_ORDER", "two rosters of one year")
        rosters = dict(zip(years, rosters, strict=True))
    no_month = int(book.events["month"].isna().sum())
    if no_month:
        raise JoinedRunError(
            "BOOK_DISAGREES", f"{no_month} event(s) without a month"
        )
    reader = _Reader(book)
    compared, wrong = 0, {}
    for year, roster in rosters.items():
        _need(pd.DataFrame, roster=roster)
        _check_columns(roster, _COMPARED, only=False)
        _refuse({"REPEATED_PERSON": roster["person_id"].duplicated()})
        if (roster["year"] != year).any():
            raise JoinedRunError("YEAR_ORDER", "a roster of another year")
        if month_index(year, 12) > book.known_through:
            raise JoinedRunError(
                "YEAR_NOT_CLOSED", "a roster of a year after the book's last"
            )
        cells = [n for n in (*_COMPARED, "earnings") if n in roster]
        found = _by_person(roster, *cells)
        found = {p: dict(zip(cells, c, strict=True)) for p, c in found.items()}
        for name in reader.differences(year, found):
            wrong[year, name] = wrong.get((year, name), 0) + 1
        compared += sum(
            not reader.silent("presence", person, year) for person in found
        )
    if wrong:
        raise JoinedRunError(
            "BOOK_DISAGREES",
            "; ".join(
                f"{year}: {name} in {count} row(s)"
                for (year, name), count in sorted(wrong.items())
            ),
        )
    return compared


_COMPARED = {
    name: kind
    for group in _NEEDED
    for name, kind in ROSTER[group].items()
    if name
    in (
        *("person_id", "year", "birth_year", "birth_month", "birth_day"),
        *("birth_date_drawn", "sex", "weight", "household_id", "entry_kind"),
        *("marital_status", "spouse_person_id", "widowhood_year"),
        *("parent_person_id", "second_parent_person_id", "di_entitled"),
        *("di_conversion_year", *_PLAN),
    )
}
_SAME = (
    *("birth_year", "birth_month", "birth_day", "birth_date_drawn", "sex"),
    *("weight", "entry_kind", "parent_person_id", "second_parent_person_id"),
)


class _Reader:
    """Reads each December off a book, and nothing else."""

    def __init__(self, book: Book) -> None:
        def grouped(table: pd.DataFrame, *columns: str) -> dict:
            out: dict = {}
            for one, *rest in _cells(table, columns):
                out.setdefault(one, []).append(rest)
            return out

        names = list(TABLES["people"])
        self.last = book.known_through
        self.people = {
            row[0]: dict(zip(names, row, strict=True))
            for row in _cells(book.people, names)
        }
        self.marriages = grouped(
            *(book.marriages, "person_id", "start_month"),
            *("end_month", "ended", "spouse_person_id"),
        )
        self.periods = grouped(
            book.disability_periods, "person_id", "award_month", "end_month"
        )
        alone = book.events[book.events["kind"].isin(["partner_death"])]
        self.alone = grouped(alone, "person_id", "month")
        self.homes = grouped(book.homes, "year", "person_id", "household_id")
        known = book.pay.assign(known=book.pay["labor"].notna())
        self.pay = grouped(known, "year", "person_id", "labor", "known")
        self.refused = {
            (REFUSALS[rule], person): year
            for person, rule, year in sorted(
                _cells(book.refused, _REFUSED), key=lambda row: -row[2]
            )
        }

    def silent(self, part: str, person: int, year: int) -> bool:
        """Whether the book refuses this part of a life in this year."""
        return self.refused.get((part, person), year + 1) <= year

    def lives(self, person: int | None, end: int) -> bool:
        """Whether somebody lives here at the end of that month."""
        row = self.people.get(person)
        return (
            row is not None
            and 12 * row["first_year"] + 11 <= end
            and all(
                row[name] is None or row[name] > end
                for name in ("death_month", "departure_month")
            )
        )

    def marriage(self, person: int, end: int) -> tuple:
        """Status, spouse and year of the last widowhood."""
        first = self.people[person]
        since = 12 * first["first_year"] + 11
        # What ended after the first roster, in order. The death of a partner
        # without a row comes before a wedding of the same month.
        ends = [(m, -1, "death") for (m,) in self.alone.get(person, ())]
        open_to = []
        rows = sorted(
            (row for row in self.marriages.get(person, ()) if row[0] <= end),
            key=lambda row: (row[0], end if row[1] is None else row[1]),
        )
        for place, (_, over, ended, spouse) in enumerate(rows):
            if over is None or over > end:
                open_to.append(spouse)
            else:
                ends.append((over, place, ended))
        ends = [one for one in sorted(ends) if since < one[0] <= end]
        deaths = [month // 12 for month, _, ended in ends if ended == "death"]
        widowed = deaths[-1] if deaths else first["first_widowhood_year"]
        if open_to:
            return "married", open_to[-1], widowed
        if ends:
            status = "widowed" if ends[-1][2] == "death" else "divorced"
            return status, None, widowed
        return first["first_status"], None, widowed

    def differences(self, year: int, roster: dict[int, dict]) -> list[str]:
        """The names of the cells that differ, once for each person."""
        end = month_index(year, 12)
        # Whoever came back lives here if the roster says so.
        back = {p for p in roster if self.silent("presence", p, year)}
        here = {p for p in self.people if self.lives(p, end)} | back
        wrong = ["who lives here"] * len(here ^ roster.keys())
        homes, pay = {}, {}
        for found, table in ((homes, self.homes), (pay, self.pay)):
            found |= {person: rest for person, *rest in table.get(year, ())}
            wrong += ["home or pay of nobody here"] * len(found.keys() - here)
        for person in (here & roster.keys()) - back:
            mine, theirs = self.people[person], roster[person]
            wrong += [name for name in _SAME if mine[name] != theirs[name]]
            if theirs["household_id"] != homes.get(person, [None])[0]:
                wrong.append("household_id")
            if not self.silent("marriages", person, year):
                status, spouse, widowed = self.marriage(person, end)
                if theirs["marital_status"] != status:
                    wrong.append("marital_status")
                link = theirs["spouse_person_id"]
                if link != (spouse if spouse in here else None):
                    wrong.append("spouse_person_id")
                since = theirs["widowhood_year"]
                if since != widowed and (
                    status == "widowed" or since is not None
                ):
                    wrong.append("widowhood_year")
            disabled = any(
                award <= end and (over is None or over > end)
                for award, over in self.periods.get(person, ())
            )
            if not self.silent("disability", person, year) and disabled != (
                theirs["di_entitled"]
                or theirs["di_conversion_year"] is not None
            ):
                wrong.append("disability")
            plan = [theirs[name] for name in _PLAN]
            # Whoever came back can have had another plan before.
            is_last = end == self.last or not (
                self.lives(person, end + 12)
                or self.silent("presence", person, self.last // 12)
            )
            changes = self.silent("plan", person, self.last // 12)
            if plan != [mine[name] for name in _PLAN] and (
                is_last or not (changes or plan == [*_NO_PLAN])
            ):
                wrong.append("plan")
            labor, known = pay.get(person, (None, False))
            if known and labor != theirs.get("earnings", labor):
                wrong.append("earnings")
        return wrong
