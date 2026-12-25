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
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from itertools import pairwise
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
#: The benefits end with the third month after the one of the recovery.
_TERMINATION = 3
_NO_WAIT = 60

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
    if kind not in WORDS["events"]["kind"]:
        raise JoinedRunError("BAD_WORD", "no such kind of event")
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


def _person(value: object) -> int:
    """The id as a plain whole number, 0 or more."""
    return int(person_text(value))


def _checked_draw(draw: object) -> int:
    draw = plain_int(draw, "draw")
    if draw < 0:
        raise JoinedRunError("NOT_A_WHOLE_NUMBER", "a draw must be 0 or more")
    return draw


# Tables


def _table(name: str, rows: Iterable[tuple]) -> pd.DataFrame:
    """The rows as a table of :data:`TABLES`, in its types."""
    columns = list(zip(*rows, strict=True))
    empty = empty_rows(name)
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
    """

    people: pd.DataFrame
    disability_periods: pd.DataFrame
    homes: pd.DataFrame
    marriages: pd.DataFrame
    events: pd.DataFrame
    pay: pd.DataFrame
    known_through: int

    def __post_init__(self) -> None:
        for name, form in _FORMS.items():
            table = getattr(self, name)
            check_rows(form, table)
            object.__setattr__(self, name, table.copy())
        if year_month(self.known_through).month != 12:
            raise JoinedRunError(
                "NOT_A_MONTH", "known_through must be a December"
            )
        object.__setattr__(self, "known_through", int(self.known_through))

    def digest(self) -> str:
        """A hash of every value; the order of rows and columns is free."""
        found = hashlib.sha256(f"{self.known_through}\n".encode())
        for name, form in _FORMS.items():
            rows = _cells(getattr(self, name), TABLES[form])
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
    """One side of a marriage."""

    spouse: int
    start: int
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
    #: This year's events, and the last month of each kind and person.
    events: list[tuple] = field(default_factory=list)
    done: dict[tuple[str, int], int] = field(default_factory=dict)
    #: The last month in which something happened to a person this year.
    latest: dict[int, int] = field(default_factory=dict)

    def copy(self) -> _Lives:
        return _Lives(
            *(self.here.copy(), self.marriages.copy(), self.periods.copy()),
            *(self.absent.copy(),),
            *(self.events.copy(), self.done.copy(), self.latest.copy()),
        )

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
        self._note_plans(roster, year)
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
    ) -> int:
        """Take in an event of the open year and give back its month.

        A wedding and a divorce name the other spouse, and a birth the
        mother. Without ``month`` it's drawn. Add somebody's death or
        departure last.
        """
        self._need_open(year)
        words = WORDS["events"]
        if kind not in words["kind"]:
            raise JoinedRunError("BAD_WORD", "no such kind of event")
        if source is not None and source not in words["source"]:
            raise JoinedRunError("BAD_WORD", "no such source of a month")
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

        It comes back with its months, and with the source of each.
        """
        self._need_open()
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
        months = [0] * len(wanted)
        for group in _apart(wanted, lives):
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
        if year is not None and plain_int(year, "year") != self._last + 1:
            raise JoinedRunError(
                "YEAR_ORDER", "an event of another year than the next one"
            )

    def _take(self, lives: _Lives, event: _Event) -> int:
        """Check an event, find its month and write it into ``lives``."""
        kind, person, other = event.kind, event.person, event.other
        self._check_people(lives, event)
        first = self._first_open(lives, event)
        year, last = self._last + 1, month_index(self._last + 1, 12)
        if event.month is None:
            asked = event.people if kind in _COUPLE else (person,)
            asked = (other,) if kind == "birth" else asked
            month = drawn_month(
                *(self._seed, kind, year, *asked),
                draw=self._draw,
                first=first,
                last=last,
            )
        else:
            month = event.month
            if not first <= month <= last:
                raise JoinedRunError(
                    "WRONG_ORDER",
                    f"the given month of a {kind} isn't open: it needs one "
                    f"from {first} to {last}",
                )
        source = _source(event)
        self._write(lives, event, month, source)
        lives.events.append((year, month, kind, person, other, source))
        lives.done[kind, person] = month
        for one in event.people:
            lives.latest[one] = max(month, lives.latest.get(one, month))
        return month

    def _check_people(self, lives: _Lives, event: _Event) -> None:
        """Refuse an event of people who can't have it."""
        kind, person, other = event.kind, event.person, event.other
        named = kind in (*_COUPLE, "birth")
        if (other is not None) != named or other == person:
            raise JoinedRunError(
                "OTHER_PERSON_WRONG",
                f"a {kind} names "
                + ("one other person" if named else "nobody else"),
            )
        twice = (kind, person) in lives.done and kind not in _COUPLE
        if kind in _CAME:
            twice = person in self._people or lives.came(person)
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
            (kind == "divorce" and spouse != other)
            or (
                kind == "partner_death"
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
                    months += [last.end, last.start + 1]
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
        if kind == "wedding":
            for one, two in ((person, other), (other, person)):
                new = _Marriage(two, month, None, "", True)
                before = lives.marriages.get(one, ())
                lives.marriages[one] = (*before, new)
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
        and left again; a link to a spouse can stand there.
        """
        self._need_open()
        year, lives = self._last + 1, self._lives
        if len(roster) and _year_of(roster, year) != year:
            raise JoinedRunError(
                "YEAR_ORDER", "a roster of another year than the next one"
            )
        check_year(roster, year, groups=self._groups)
        check_step(self._roster, roster, _table("events", lives.events))
        newcomers = self._newcomers(newcomers, roster, year)
        _check_couples(roster, lives)
        for table in (roster, newcomers):
            _check_new_marriages(table, lives, year)
            _check_disability(table, lives, year, self._first)
            _check_births(table, lives)

        for table in (roster, newcomers):
            new = table[~table["person_id"].isin(self._people)]
            self._people |= _first_cells(new)
            self._note_plans(table, year)
        self._homes.append(roster[["person_id", "year", "household_id"]])
        if "pay" in self._groups:
            self._pay.append(_projected_pay(roster))
        self._events += lives.events
        self._roster, self._last = roster.copy(), year
        self._lives = _Lives(
            *(lives.here, lives.marriages, lives.periods),
            _absent(roster, lives.marriages),
        )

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

    def _note_plans(self, table: pd.DataFrame, year: int) -> None:
        for person, plan in _by_person(table, *_PLAN).items():
            plans = self._plans.setdefault(person, [])
            if not plans or plans[-1][1] != plan:
                plans.append((year, plan))

    # What comes out

    def flow_events(self, year: int) -> tuple[FlowEvent, ...]:
        """A closed year's births, arrivals, deaths and departures."""
        year = self._closed(year)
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
        events = sorted(
            (row for row in self._events if row[0] <= year), key=_in_order
        )
        months = {
            (kind, person): month for _, month, kind, person, _, _ in events
        }
        since = list(_FIRST).index("first_year")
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
            if cells[since] <= year
        ]
        marriages = [
            (
                *(person, m.spouse, m.start),
                *_until(end, m.end, m.ended),
                m.known,
            )
            for person, rows in sorted(self._lives.marriages.items())
            for m in rows
            if m.start <= end
        ]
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
    """The roster's year, or ``default`` if the column isn't as it should be."""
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
        if not lives.has_partner(person):
            # The partner is somebody whom this person marries this year.
            return any(
                o.kind == "wedding" and person in o.people for o in others
            )
        return any(
            o.kind == "departure" and o.person == spouse for o in others
        )
    if kind == "award":
        return lives.disabled(person) and "recovery" in mine
    if kind == "recovery":
        return not lives.disabled(person) and "award" in mine
    if kind == "divorce":
        return lives.spouse(person) != event.other and any(
            o.kind == "wedding" and set(o.people) == people for o in others
        )
    if kind == "wedding":
        return any(lives.spouse(one) is not None for one in people) or any(
            (
                other.kind == "partner_death"
                and other.person in people
                and lives.has_partner(other.person)
            )
            or (
                other.kind == "wedding"
                and _marries_first(other, event, others)
            )
            for other in others
        )
    return False


def _marries_first(one: _Event, two: _Event, others: list[_Event]) -> bool:
    """Whether wedding ``one`` of somebody comes before ``two``.

    The first marriage has to end. If both do and a month is missing, nobody
    can tell.
    """
    shared = set(one.people) & set(two.people)
    if len(shared) != 1:
        return bool(shared) and (one.month or 0) < (two.month or 0)

    def ends(wedding: _Event) -> bool:
        spouse = set(wedding.people) - shared
        return any(
            (o.kind == "divorce" and set(o.people) == set(wedding.people))
            or (o.kind == "death" and {o.person} == spouse)
            for o in others
        ) or {"departure", "partner_death"} <= {
            o.kind
            for o in others
            if {o.person} == (spouse if o.kind == "departure" else shared)
        }

    if ends(one) and ends(two):
        if None in (one.month, two.month) or one.month == two.month:
            raise JoinedRunError(
                "WRONG_ORDER",
                "two weddings of one person, and nobody knows which was first",
            )
        return one.month < two.month
    return ends(one)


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
    _refuse(
        {
            "AWARD_MISSING": disabled & ~known,
            # A recovery before the start has no month, and it could shorten
            # the wait for a later award.
            "EVENT_DISAGREES": (known & ~disabled)
            | roster["di_recovery_year"].notna()
            | (
                roster["di_award_year"].notna()
                & ~_known(roster["di_award_year"] == award // 12)
            ),
        }
    )
    periods = {
        person: (_period(month, "file"),)
        for person, month in _cells(awards, TABLES["awards"])
    }
    lives = _Lives(set(people.tolist()), rows, periods, _absent(roster, rows))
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


def _check_couples(roster: pd.DataFrame, lives: _Lives) -> None:
    """The linked couples have to be the open marriages of two people here."""
    links = _by_person(roster, "spouse_person_id")
    wrong = 0
    for person, (link,) in links.items():
        spouse = lives.spouse(person)
        wrong += link != (spouse if spouse in links else None)
    if wrong:
        raise JoinedRunError(
            "MARRIAGES_DISAGREE",
            f"{wrong} row(s) with another link than the book's marriages",
        )


def _check_new_marriages(
    table: pd.DataFrame, lives: _Lives, year: int
) -> None:
    """The first marital status of a newcomer fits this year's marriages.

    :func:`check_step` asks that only of people who were here before. The
    cells of somebody who left are from before or after the spouse's death.
    """
    names = ("marital_status", "spouse_person_id", "widowhood_year")
    wrong = 0
    for person, (status, link, widowed) in _by_person(table, *names).items():
        last = lives.marriages.get(person, ())[-1:]
        if not lives.came(person) or not last:
            continue
        spouse, ended = last[0].spouse, last[0].ended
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


def _check_births(table: pd.DataFrame, lives: _Lives) -> None:
    """Whoever came this year fits the birth or arrival."""
    mothers = {row[3]: row[4] for row in lives.events if row[2] == "birth"}
    wrong = 0
    for person, year, month, entry, *parents in _cells(
        table,
        (
            *("person_id", "birth_year", "birth_month", "entry_kind"),
            *("parent_person_id", "second_parent_person_id"),
        ),
    ):
        born, known = 12 * year + month - 1, {*parents} - {None}
        if not lives.came(person):
            continue
        if person in mothers:
            wrong += (
                born != lives.done["birth", person]
                or entry != _CAME["birth"]
                or (bool(known) and mothers[person] not in known)
            )
        else:
            wrong += (
                born > lives.done["arrival", person]
                or entry != _CAME["arrival"]
            )
    if wrong:
        raise JoinedRunError(
            "EVENT_DISAGREES",
            f"{wrong} newcomer(s) whose birth date, parents or kind of entry "
            "don't fit the event",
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
    )
} | {"partner_died_year": "Int64"}


def events_from_2024(
    before: pd.DataFrame, after: pd.DataFrame
) -> pd.DataFrame:
    """A year's events, read off two tables of the projection from 2024.

    That projection knows deaths, those of partners without a row, and
    recoveries. Anything else that changed is refused. The months are
    missing. A conversion to a retirement benefit isn't an event.
    """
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
    _refuse(
        {
            "UNEXPECTED_CHANGE (a wedding)": turned("married")
            | (link.notna().to_numpy() & ~_known(link == last)),
            "UNEXPECTED_CHANGE (a divorce)": turned("divorced")
            | (link.isna().to_numpy() & lives),
            "UNEXPECTED_CHANGE (widowed without a mark)": turned("widowed")
            & ~marked,
            "UNEXPECTED_CHANGE (an award)": (
                new["di_entitled"].to_numpy() & ~old["di_entitled"].to_numpy()
            )
            | (award.notna().to_numpy() & ~_known(award == last_award)),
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

    The book has only the last plan, so in earlier years a plan can still be
    missing. And a roster can keep or drop the year of a widowhood once a
    wedding or divorce came after it.
    """
    if not isinstance(rosters, Mapping):
        rosters = list(rosters)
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
        compared += len(found)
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
        """Status, linked spouse and year of the last widowhood."""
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
            link = open_to[-1] if self.lives(open_to[-1], end) else None
            return "married", link, widowed
        if ends:
            status = "widowed" if ends[-1][2] == "death" else "divorced"
            return status, None, widowed
        return first["first_status"], None, widowed

    def differences(self, year: int, roster: dict[int, dict]) -> list[str]:
        """The names of the cells that differ, once for each person."""
        end = month_index(year, 12)
        here = {p for p in self.people if self.lives(p, end)}
        wrong = ["who lives here"] * len(here ^ roster.keys())
        homes, pay = {}, {}
        for found, table in ((homes, self.homes), (pay, self.pay)):
            found |= {person: rest for person, *rest in table.get(year, ())}
            wrong += ["home or pay of nobody here"] * len(found.keys() - here)
        for person in here & roster.keys():
            mine, theirs = self.people[person], roster[person]
            wrong += [name for name in _SAME if mine[name] != theirs[name]]
            status, link, widowed = self.marriage(person, end)
            wrong += [
                name
                for name, cell in (
                    ("marital_status", status),
                    ("spouse_person_id", link),
                    ("household_id", homes.get(person, [None])[0]),
                )
                if theirs[name] != cell
            ]
            since = theirs["widowhood_year"]
            if since != widowed and (status == "widowed" or since is not None):
                wrong.append("widowhood_year")
            disabled = any(
                award <= end and (over is None or over > end)
                for award, over in self.periods.get(person, ())
            )
            if disabled != (
                theirs["di_entitled"]
                or theirs["di_conversion_year"] is not None
            ):
                wrong.append("disability")
            plan = [theirs[name] for name in _PLAN]
            is_last = end == self.last or not self.lives(person, end + 12)
            if plan != [mine[name] for name in _PLAN] and (
                is_last or plan != [None] * len(_PLAN)
            ):
                wrong.append("plan")
            labor, known = pay.get(person, (None, False))
            if known and labor != theirs.get("earnings", labor):
                wrong.append("earnings")
        return wrong
