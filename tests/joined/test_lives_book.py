"""The month of every event, and the book of a run's lives."""

from __future__ import annotations

import copy
import random
import sys
from dataclasses import replace
from functools import partial
from itertools import pairwise
from pathlib import Path

import pandas as pd
import pytest

from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.joined import lives_book
from populace_dynamics.joined.lives_book import (
    Book,
    EventBook,
    drawn_month,
    events_from_2024,
    gives_back,
    word,
)
from populace_dynamics.joined.yearly_table import (
    ROSTER,
    STAGE_1,
    TABLES,
    check_step,
    empty_rows,
    roster_from_2024,
)
from tests.joined.test_yearly_table import (
    COLUMNS,
    changed,
    refused,
    rows,
    typed,
    village,
)

BOOKS = ("people", "disability_periods", "homes", "marriages", "events", "pay")


def at(year, month):
    return 12 * year + month - 1


# Seed 10; the months were read off the hash by hand.
@pytest.mark.parametrize(
    ("kind", "people", "year", "first_draw", "second_draw"),
    [
        ("death", (1,), 2025, 7, 12),
        ("death", (2,), 2025, 12, 7),
        ("death", (14,), 2026, 10, 1),
        ("partner_death", (16,), 2026, 12, 9),
        ("recovery", (5,), 2026, 9, 2),
        ("birth", (5,), 2025, 3, None),
        ("birth", (5,), 2026, 5, None),
        ("birth", (5,), 2028, 7, None),
        ("wedding", (4, 8), 2026, 8, None),
        ("wedding", (8, 4), 2026, 8, None),
        ("divorce", (1, 2), 2025, 11, None),
        ("divorce", (2, 1), 2025, 11, None),
        ("divorce", (1, 2), 2026, 8, None),
        ("divorce", (2, 1), 2026, 8, None),
    ],
)
def test_the_table_of_months(kind, people, year, first_draw, second_draw):
    before = 12 * year - 1
    assert drawn_month(10, kind, year, *people) == before + first_draw
    if second_draw is not None:
        again = drawn_month(10, kind, year, *people, draw=1)
        assert again == before + second_draw


def test_the_word_and_its_text():
    # The first eight bytes of the sha256 of "joined_run|10|death|2025|1" and
    # of "joined_run|10.1|pair|3|11".
    assert word(10, "death", 1, year=2025) == 0x60558B80D8CAF33A
    assert word(10, "pair", 11, 3, draw=1) == 0x2CD3084CCD31AF7A
    refused("NOT_A_WHOLE_NUMBER", word, 10, "death", 5.5, year=2025)
    refused("NOT_A_WHOLE_NUMBER", word, 10, "death", 5, draw=-1)


def test_a_drawn_month_stays_among_the_open_ones():
    for person in range(300):
        found = drawn_month(10, "award", 2028, person, first=at(2028, 3))
        assert at(2028, 3) <= found <= at(2028, 12)
        early = drawn_month(10, "award", 2028, person, last=at(2028, 2))
        assert at(2028, 1) <= early <= at(2028, 2)
    only = at(2028, 6)
    assert drawn_month(10, "award", 2028, 1, first=only, last=only) == only
    for first, last in ((at(2029, 1), None), (only, only - 1), (0, None)):
        asked = {"first": first, "last": last}
        refused("WRONG_ORDER", drawn_month, 10, "award", 2028, 1, **asked)


# A town whose Decembers the test works out itself, one event after another.
class Town:
    """People as dictionaries of the roster's cells, and a year's events."""

    def __init__(self, roster):
        roster = roster.astype("object").where(roster.notna(), None)
        self.people = {p["person_id"]: p for p in roster.to_dict("records")}
        self.year = max(p["year"] for p in self.people.values())
        self.events, self.came, self.newcomers = [], set(), []

    def new(self, person, kind, **cells):
        self.people[person] = {
            **dict.fromkeys(COLUMNS),
            **{"person_id": person, "birth_day": 2, "birth_date_drawn": True},
            **{"sex": "female", "weight": 500.0, "household_id": 3},
            **{"marital_status": "never_married", "di_entitled": False},
            **{"di_converted": False, "di_event": "none", "earnings": 0.0},
            "entry_kind": (
                "maternal_birth" if kind == "birth" else "immigrant_cohort"
            ),
            **cells,
        }
        self.came.add(person)

    def part(self, person, **cells):
        """Whoever loses a spouse, or a row for the spouse."""
        self.people[person] |= {"spouse_person_id": None} | cells

    def happen(self, kind, person, other=None, month=None, source=None, **new):
        people, year = self.people, self.year + 1
        if kind == "birth":
            cells = {"birth_year": year, "birth_month": 1}
            cells |= {"parent_person_id": other}
            self.new(person, kind, **(cells | new))
        elif kind == "arrival":
            cells = {"birth_year": 1980, "birth_month": 6}
            self.new(person, kind, **(cells | new))
        elif kind == "wedding":
            for one, two in ((person, other), (other, person)):
                people[one] |= {"marital_status": "married"}
                people[one] |= {"spouse_person_id": two}
                people[one] |= {"no_link_reason": None}
                if people[one]["widowhood_year"] == year:
                    people[one]["widowhood_year"] = None
        elif kind == "divorce":
            for one in (person, other):
                if one in people:
                    self.part(one, marital_status="divorced")
                    people[one]["no_link_reason"] = None
        elif kind == "partner_death":
            self.widow(person, None)
        elif kind == "award":
            people[person] |= {"di_entitled": True, "di_award_year": year}
            age = year - people[person]["birth_year"]
            people[person] |= {"di_award_age": age, "di_event": "award"}
        elif kind == "recovery":
            people[person] |= {"di_entitled": False, "di_recovery_year": year}
            people[person] |= {"di_event": "recovery"}
        else:
            gone = people.pop(person)
            spouse = gone["spouse_person_id"]
            if spouse is not None and kind == "death":
                self.widow(spouse, person)
            elif spouse is not None:
                self.part(spouse, no_link_reason="abroad")
            if person in self.came:
                self.newcomers.append(gone)
        self.events.append((year, month, kind, person, other, source))

    def widow(self, person, late):
        year = self.year + 1
        self.part(person, marital_status="widowed", no_link_reason=None)
        self.people[person] |= {"widowhood_year": year}
        self.people[person] |= {"late_spouse_person_id": late}

    def frame(self, people):
        """These people's rows, with age and claims as they are now."""
        out = []
        for cells in people:
            p = cells | {"year": self.year}
            p["age"] = self.year - p["birth_year"]
            when = None
            if p["claim_age_months"] is not None:
                when = at(p["birth_year"], p["birth_month"])
                when = (when + p["claim_age_months"]) // 12
            disabled = p["di_entitled"] or p["di_conversion_year"]
            p["claim_year"] = when
            p["claimed"] = not disabled and (
                p["claim_plan"] == "file"
                or (p["claim_plan"] == "drawn" and when <= self.year)
            )
            out.append(p)
        return typed(pd.DataFrame(out, columns=list(COLUMNS), dtype="object"))

    def close(self, book, draw=None):
        return close([self], book, draw)


def close(towns, book, draw=None):
    """Hand the towns' year to one book, in any order if there's a ``draw``.

    It gives back the roster and the months.
    """
    events = [event for town in towns for event in town.events]
    table = rows("events", *(e[:5] + ("drawn",) for e in events))
    sources = [e[5] or "given" for e in events]
    table["source"] = pd.Series(sources, dtype="object")
    if draw is not None:
        draw.shuffle(places := list(range(len(table))))
        table = table.iloc[places]
    got = book.add_rows(table).sort_index()
    born = got[got["kind"] == "birth"]
    born = dict(zip(born["person_id"], born["month"], strict=True))
    here, gone = [], []
    for town in towns:
        town.year += 1
        here += town.people.values()
        gone += town.newcomers
        town.events, town.came, town.newcomers = [], set(), []
    for cells in (*here, *gone):
        if cells["person_id"] in born:
            cells["birth_month"] = born[cells["person_id"]] % 12 + 1
    roster = towns[0].frame(here)
    newcomers = towns[0].frame(gone) if gone else None
    if draw is not None:
        roster = roster.sample(frac=1, random_state=draw.randrange(99))
    book.close_year(roster, newcomers)
    return roster, got["month"].tolist()


WEDDING = at(1975, 6)
MARCH_2019 = at(2019, 3)


def couple_rows(one, two, start, end=None, ended="", known=True):
    return [
        (one, two, start, end, ended, known),
        (two, one, start, end, ended, known),
    ]


def begun(roster=None, *, marriages=None, awards=None, pay=None, **named):
    """An event book that has started, with the village unless told else."""
    book = EventBook()
    if marriages is None:
        marriages = couple_rows(1, 2, WEDDING)
    awards = [(7, MARCH_2019)] if awards is None else awards
    pay = [(5, 2024, 0.0, "reported", None)] if pay is None else pay
    book.start(
        village() if roster is None else roster,
        marriages=rows("marriages", *marriages),
        awards=rows("awards", *awards),
        past_pay=rows("past_pay", *pay),
        **({"groups": STAGE_1, "seed": 10} | named),
    )
    return book


def told(table, *columns):
    """The rows of some columns, with None for a missing cell."""
    out = table[list(columns)].astype("object")
    out = out.where(out.notna(), None)
    return [tuple(row) for row in out.itertuples(index=False)]


def of(table, person):
    return table[table["person_id"] == person]


def ends(book, person):
    return told(of(book.marriages, person), "end_month", "ended")


def periods(book, person):
    table = of(book.disability_periods, person)
    return told(table, "start_month", "award_month", "end_month", "ended")


def three_years():
    """The village to 2027: its rosters, its book, and the event book."""
    town, book = Town(village()), begun()
    rosters = [village()]
    for events in (
        [("death", 2), ("birth", 9, 5)],
        [("wedding", 8, 4)],
        [("death", 8), ("recovery", 7)],
    ):
        for event in events:
            town.happen(*event)
        rosters.append(town.close(book)[0])
    return rosters, book.book(), book


def test_the_village_through_three_years():
    rosters, book, _ = three_years()
    assert [len(roster) for roster in rosters] == [8, 8, 8, 7]
    assert gives_back(book, rosters) == 31
    december = at(2025, 12)
    assert december == 24_311
    for person in (1, 2):
        assert ends(book, person) == [(december, "death")]
    people = book.people.set_index("person_id")
    assert people["death_month"].dropna().to_dict() == {
        2: december,
        8: at(2027, 2),
    }
    assert people.loc[9, ["birth_year", "birth_month"]].tolist() == [2025, 3]
    assert people["first_year"].to_dict() == {
        **dict.fromkeys(range(1, 9), 2024),
        9: 2025,
    }
    for person, spouse in ((4, 8), (8, 4)):
        names = ("spouse_person_id", "start_month", "end_month", "ended")
        assert told(of(book.marriages, person), *names) == [
            (spouse, at(2026, 8), at(2027, 2), "death")
        ]
    began = at(2018, 10)
    assert periods(book, 7) == [(began, MARCH_2019, at(2027, 1), "recovery")]
    seven = rosters[-1].set_index("person_id").loc[7]
    assert seven["claimed"]
    assert not rosters[-2].set_index("person_id").loc[7, "claimed"]
    assert book.known_through == at(2027, 12)
    assert len(book.homes) == 31
    # A separated man whose wife has no row has no marriage in the book.
    assert people.loc[3, ["first_status", "first_reason"]].tolist() == [
        *("married", "separated")
    ]
    assert not len(of(book.marriages, 3))


def test_pay_of_the_past_and_of_the_run():
    _, book, _ = three_years()
    names = ("year", "labor", "labor_origin", "labor_note")
    assert told(of(book.pay, 5), *names)[:2] == [
        (2024, 0.0, "reported", None),
        (2025, 0.0, "projected", None),
    ]
    # Whoever died in 2025 has no pay of 2025.
    assert not len(of(book.pay, 2))
    assert of(book.pay, 8)["year"].tolist() == [2025, 2026]


def test_known_pay_of_the_first_year_is_compared():
    book = begun(pay=[(5, 2024, 7.0, "reported", None)]).book()
    good = changed(village(), 5, earnings=7.0)
    assert gives_back(book, [good]) == 8
    assert "2024: earnings in 1" in refused(
        "BOOK_DISAGREES", gives_back, book, [village()]
    )


def test_a_guessed_marriage_stays_marked():
    guessed = couple_rows(1, 2, WEDDING, known=False)
    for marriages, known in ((guessed, False), (None, True)):
        found = begun(marriages=marriages).book().marriages
        assert found["known"].tolist() == [known, known]


def test_pay_outside_the_earnings_law_is_unknown():
    groups = (*STAGE_1, "pay_memory")

    def with_memory(roster):
        inside = roster["person_id"] != 6
        roster = roster.assign(
            earnings_domain=inside, earnings=inside.map({True: 9.0, False: 0})
        )
        for name in list(ROSTER["pay_memory"])[1:]:
            roster[name] = 0.5
        return roster

    book, town = begun(with_memory(village()), groups=groups), Town(village())
    town.year += 1
    after = with_memory(town.frame(town.people.values()))
    book.close_year(after)
    assert told(
        of(book.book().pay, 6), "labor", "labor_origin", "labor_note"
    ) == [(None, "unknown", "outside_earnings_law")]
    assert of(book.book().pay, 4)["labor"].tolist() == [9.0]
    assert gives_back(book.book(), [after]) == 8


def test_a_run_that_knows_nobodys_pay():
    groups = [group for group in STAGE_1 if group != "pay"]
    book = begun(village().drop(columns="earnings"), pay=[], groups=groups)
    town = Town(village())
    town.year += 1
    after = town.frame(town.people.values()).drop(columns="earnings")
    book.close_year(after)
    assert len(book.book().pay) == 0
    assert gives_back(book.book(), {2025: after}) == 8


def test_both_spouses_die_in_one_year():
    for order in ((1, 2), (2, 1)):
        town, book = Town(village()), begun()
        for person in order:
            town.happen("death", person)
        roster, months = town.close(book)
        assert sorted(months) == [at(2025, 7), at(2025, 12)]
        for person in (1, 2):
            assert ends(book.book(), person) == [(24_306, "death")]
        assert gives_back(book.book(), [village(), roster]) == 14
        # The same one by one.
        book = begun()
        for person in order:
            book.add("death", 2025, person)
        book.close_year(roster)
        assert ends(book.book(), 2) == [(24_306, "death")]


def test_a_widow_marries_again_in_the_year_of_the_death():
    town, book = Town(village()), begun()
    town.happen("death", 2)
    town.happen("wedding", 1, 8)
    roster, months = town.close(book, random.Random(1))
    assert months == [at(2025, 12), at(2025, 12)]
    assert ends(book.book(), 1) == [(at(2025, 12), "death"), (None, "")]
    assert gives_back(book.book(), [village(), roster]) == 15
    # In a whole year it's September, while number 2 is alive.
    assert drawn_month(10, "wedding", 2025, 1, 8) == at(2025, 9)


def alone(year=2024, **cells):
    """Number 7, disabled unless told else."""
    roster = village(year)
    return changed(roster[roster["person_id"] == 7], 7, **cells)


def one_man(*events, awards=None, until=None, roster=None):
    """The book of number 7 after events with a year, and a month or none."""
    roster = alone() if roster is None else roster
    town, book = Town(roster), begun(
        roster, marriages=[], awards=awards, pay=[]
    )
    rosters = [roster]
    last = until or max((event[1] for event in events), default=2024)
    for year in range(2025, last + 1):
        for kind, when, month in events:
            if when == year:
                given = None if month is None else at(year, month)
                town.happen(kind, 7, month=given)
        rosters.append(town.close(book)[0])
    assert gives_back(book.book(), rosters) == len(rosters)
    return periods(book.book(), 7)


FIRST = (at(2018, 10), MARCH_2019, None, "")
RECOVERED = ("recovery", 2027, 4)
ENDED = (*FIRST[:2], 24_327, "recovery")


def test_the_one_man():
    assert one_man() == [FIRST]
    assert one_man(RECOVERED) == [ENDED]
    for year, month, began in (
        (2030, 3, at(2030, 3)),
        (2032, 7, at(2032, 7)),
        (2032, 8, at(2032, 3)),
    ):
        award = at(year, month)
        assert one_man(RECOVERED, ("award", year, month)) == [
            ENDED,
            (began, award, None, ""),
        ]


def test_an_award_waits_for_the_months_after_a_recovery():
    late = ("recovery", 2027, 12)
    found = one_man(late, ("award", 2028, None))
    assert found[1][1] == 24_346 == at(2028, 11)
    assert drawn_month(10, "award", 2028, 7) == at(2028, 9)
    assert one_man(late, ("award", 2028, 3))[1][1] == at(2028, 3)
    with pytest.raises(lives_book.JoinedRunError, match="WRONG_ORDER"):
        one_man(late, ("award", 2028, 2))


def test_the_one_man_reaches_full_retirement_age():
    town, book = Town(alone()), begun(alone(), marriages=[], pay=[])
    rosters = [alone()]
    for year in range(2025, 2030):
        if year == 2029:
            town.people[7] |= {"di_entitled": False, "di_converted": True}
            town.people[7] |= {"di_conversion_year": 2029}
            town.people[7] |= {"di_event": "conversion"}
        rosters.append(town.close(book)[0])
    assert rosters[-1]["di_converted"].tolist() == [True]
    assert periods(book.book(), 7) == [FIRST]
    assert gives_back(book.book(), rosters) == 6


def test_a_first_award_in_january_began_last_year():
    never = alone(di_entitled=False, di_event="none", claimed=False)
    never = changed(never, 7, di_award_year=pd.NA, di_award_age=pd.NA)
    assert one_man(("award", 2026, 1), awards=[], roster=never) == [
        (at(2025, 8), at(2026, 1), None, "")
    ]


def test_twins_share_a_month():
    town, book = Town(village()), begun()
    town.happen("birth", 9, 5)
    town.happen("birth", 10, 5)
    roster, months = town.close(book)
    assert months == [at(2025, 3)] * 2
    assert gives_back(book.book(), [village(), roster]) == 18


def divorced_village():
    roster = village()
    for person in (1, 2):
        cells = {"marital_status": "divorced", "spouse_person_id": pd.NA}
        roster = changed(roster, person, **cells)
    return roster


def test_two_marriages_of_the_same_two_stay_two():
    first = couple_rows(1, 2, at(1990, 1), at(1996, 1), "divorce")
    second = couple_rows(2, 1, at(1997, 1), at(2003, 1), "divorce")
    book = begun(divorced_village(), marriages=second + first).book()
    names = ("spouse_person_id", "start_month", "end_month", "ended")
    for person, spouse in ((1, 2), (2, 1)):
        assert told(of(book.marriages, person), *names) == [
            (spouse, at(1990, 1), at(1996, 1), "divorce"),
            (spouse, at(1997, 1), at(2003, 1), "divorce"),
        ]
    assert len(book.marriages) == 4
    assert gives_back(book, [divorced_village()]) == 8


def test_a_divorce_and_a_wedding_in_one_year():
    town, book = Town(village()), begun()
    town.close(book)
    town.happen("divorce", 2, 1, at(2026, 9), "given")
    town.happen("wedding", 8, 1)
    roster, months = town.close(book, random.Random(3))
    assert months == [at(2026, 9)] * 2
    assert drawn_month(10, "wedding", 2026, 1, 8) == at(2026, 1)
    assert ends(book.book(), 1) == [(at(2026, 9), "divorce"), (None, "")]
    assert gives_back(book.book(), {2026: roster}) == 8


def test_a_wedding_and_a_divorce_of_the_same_two_in_one_year():
    # In a whole year this divorce comes before the wedding for some seeds.
    early = 0
    for seed in range(40):
        town, book = Town(village()), begun(seed=seed)
        town.happen("wedding", 4, 8)
        town.happen("divorce", 8, 4)
        town.close(book, random.Random(seed))
        start, end = told(
            of(book.book().marriages, 4), "start_month", "end_month"
        )[0]
        assert start <= end
        early += drawn_month(seed, "divorce", 2025, 4, 8) < start
    assert early


def test_a_departure_ends_no_marriage():
    town, book = Town(village()), begun()
    town.happen("departure", 2, month=at(2025, 4))
    first, _ = town.close(book)
    assert ends(book.book(), 1) == ends(book.book(), 2) == [(None, "")]
    assert of(book.book().people, 2)["departure_month"].tolist() == [
        at(2025, 4)
    ]
    # Then he dies where nobody sees it, and she marries again.
    town.happen("partner_death", 1, month=at(2026, 5))
    town.happen("wedding", 1, 8, at(2026, 6))
    second, _ = town.close(book, random.Random(4))
    found = book.book()
    assert ends(found, 1) == [(at(2026, 5), "death"), (None, "")]
    assert ends(found, 2) == [(at(2026, 5), "death")]
    assert of(found.people, 2)["death_month"].isna().all()
    assert gives_back(found, [village(), first, second]) == 8 + 7 + 7


def test_what_follows_from_an_event_of_the_same_year():
    november, may = at(2025, 11), at(2025, 5)
    for seed in range(12):
        # An absent partner's death comes after the departure, a recovery
        # after the award, and a new award after the recovery.
        town, book = Town(village()), begun(seed=seed)
        town.happen("departure", 2, month=november)
        town.happen("partner_death", 1)
        town.happen("recovery", 7, month=may)
        town.happen("award", 7)
        town.happen("award", 5, month=november)
        town.happen("recovery", 5)
        roster, months = town.close(book, random.Random(seed))
        assert months[1] >= november
        assert months[3] >= may + 3
        assert months[5] >= november
        assert periods(book.book(), 7)[1] == (*[months[3]] * 2, None, "")
        assert gives_back(book.book(), [roster]) == 7


def test_a_divorce_from_somebody_who_left():
    town, book = Town(village()), begun()
    town.happen("departure", 2)
    town.close(book)
    town.happen("divorce", 1, 2, at(2026, 5))
    roster, _ = town.close(book)
    assert ends(book.book(), 2) == [(at(2026, 5), "divorce")]
    assert gives_back(book.book(), [roster]) == 7


def test_somebody_comes_and_leaves_in_one_year():
    town, book = Town(village()), begun()
    never = {"claim_plan": "never", "birth_year": 1950}
    town.happen("arrival", 20, month=at(2025, 6), **never)
    town.happen("wedding", 20, 8, at(2025, 7))
    town.happen("death", 20)
    town.happen("birth", 9, 5)
    town.happen("departure", 9)
    roster, months = town.close(book, random.Random(2))
    found = book.book()
    assert months[2] >= at(2025, 7)
    assert months[4] >= months[3] == at(2025, 3)
    twenty = of(found.people, 20)
    assert told(twenty, "arrival_month", "death_month", "claim_plan") == [
        (at(2025, 6), months[2], "never")
    ]
    assert told(twenty, "first_year", "departure_month") == [(2025, None)]
    assert not len(of(found.homes, 20)) + len(of(found.pay, 20))
    assert gives_back(found, [village(), roster]) == 16
    flows = book.flow_events(2025)
    kinds = PopulationEventKind
    assert [(f.kind, f.person_id, f.weight, f.entry_kind) for f in flows] == [
        (kinds.BIRTH, 9, 500.0, "maternal_birth"),
        (kinds.SCHEDULED_ENTRY, 20, 500.0, "immigrant_cohort"),
        (kinds.DEATH, 20, 500.0, None),
        (kinds.EMIGRATION, 9, 500.0, None),
    ]
    assert book.flow_events(2024) == ()
    refused("YEAR_NOT_CLOSED", book.flow_events, 2026)


def test_the_book_of_an_earlier_year_knows_nothing_later():
    rosters, _, book = three_years()
    early = book.book(through=2025)
    assert early.known_through == at(2025, 12)
    assert gives_back(early, rosters[:2]) == 16
    assert periods(early, 7) == [FIRST]
    assert not len(of(early.marriages, 4))
    assert len(book.book(2024).events) == 0
    for year in (2023, 2028):
        refused("YEAR_NOT_CLOSED", book.book, year)
    refused("YEAR_NOT_CLOSED", gives_back, early, rosters)


def test_a_plan_that_comes_later_is_the_last_ones():
    town, book = Town(village()), begun()
    first, _ = town.close(book)
    plan = {"claim_plan": "drawn", "claim_age_months": 800}
    town.people[5] |= plan | {"claim_at_fra": True}
    second, _ = town.close(book)
    names = ("claim_plan", "claim_age_months", "claim_at_fra")
    assert told(of(book.book().people, 5), *names) == [("drawn", 800, True)]
    assert told(of(book.book(2025).people, 5), *names) == [(None,) * 3]
    assert gives_back(book.book(), [first, second]) == 16
    wrong = changed(second, 5, claim_age_months=801)
    assert "plan" in refused(
        "BOOK_DISAGREES", gives_back, book.book(), [wrong]
    )


# The projection from 2024


def before_and_after():
    """The village as tables of the projection, with a widow of 2025."""
    names = {"widowhood_year": "partner_died_year"}
    before = village().rename(columns=names)
    after = village(2025).rename(columns=names)
    after = after[after["person_id"] != 2]
    widow = {"marital_status": "widowed", "spouse_person_id": pd.NA}
    return before, changed(after, 1, **widow, partner_died_year=2025)


def test_the_events_of_the_projection_from_2024():
    before, after = before_and_after()
    alone = {"marital_status": "widowed", "no_link_reason": None}
    after = changed(after, 3, **alone, partner_died_year=2025)
    after = changed(after, 7, di_entitled=False, di_recovery_year=2025)
    found = events_from_2024(before, after)
    assert told(found, *TABLES["events"]) == [
        (2025, None, "death", 2, None, "drawn"),
        (2025, None, "partner_death", 3, None, "drawn"),
        (2025, None, "recovery", 7, None, "drawn"),
    ]
    pd.testing.assert_series_equal(found.dtypes, empty_rows("events").dtypes)
    nobody = events_from_2024(before, after.iloc[:0])
    assert nobody["kind"].tolist() == ["death"] * 8


def test_a_conversion_is_no_event():
    before, after = before_and_after()
    cells = {"di_entitled": False, "di_converted": True}
    after = changed(after, 7, **cells, di_conversion_year=2025)
    assert events_from_2024(before, after)["kind"].tolist() == ["death"]


@pytest.mark.parametrize(
    ("code", "person", "cells"),
    [
        ("UNEXPECTED_CHANGE", 5, {"marital_status": "married"}),
        ("UNEXPECTED_CHANGE", 3, {"spouse_person_id": 5}),
        ("UNEXPECTED_CHANGE", 3, {"marital_status": "divorced"}),
        ("UNEXPECTED_CHANGE", 3, {"marital_status": "widowed"}),
        ("UNEXPECTED_CHANGE", 5, {"di_entitled": True}),
        ("UNEXPECTED_CHANGE", 5, {"di_award_year": 2025}),
        ("UNEXPECTED_CHANGE", 1, {"person_id": 99}),
        ("YEAR_ORDER", 5, {"year": 2026}),
    ],
)
def test_other_changes_of_the_projection(code, person, cells):
    before, after = before_and_after()
    refused(code, events_from_2024, before, changed(after, person, **cells))


def test_a_mark_without_a_death():
    before, after = before_and_after()
    his = before[before["person_id"] == 2].assign(year=2025)
    after = pd.concat([after, his])
    refused("MARK_WITHOUT_A_DEATH", events_from_2024, before, after)
    # The two part, though both are there.
    after = changed(after, 1, partner_died_year=pd.NA)
    refused("UNEXPECTED_CHANGE", events_from_2024, before, after)


def test_what_the_projections_tables_need():
    before, after = before_and_after()
    for wrong in (
        after.drop(columns="partner_died_year"),
        after.astype({"person_id": "Int64"}),
    ):
        refused("WRONG_COLUMNS", events_from_2024, before, wrong)
    twice = pd.concat([after, after])
    refused("REPEATED_PERSON", events_from_2024, before, twice)
    refused("YEAR_ORDER", events_from_2024, after, before)
    refused("YEAR_ORDER", events_from_2024, before.iloc[:0], after)


# Refusals


@pytest.mark.parametrize(
    ("code", "events"),
    [
        ("YEAR_ORDER", [("death", 2026, 2)]),
        ("YEAR_ORDER", [("death", 2024, 2)]),
        ("BAD_WORD", [("conversion", 2025, 7)]),
        ("NOT_A_WHOLE_NUMBER", [("death", 2025, 5.5)]),
        ("UNKNOWN_PERSON", [("death", 2025, 77)]),
        ("UNKNOWN_PERSON", [("wedding", 2025, 4, 77)]),
        ("UNKNOWN_PERSON", [("birth", 2025, 9, 77)]),
        ("OTHER_PERSON_WRONG", [("wedding", 2025, 4)]),
        ("OTHER_PERSON_WRONG", [("divorce", 2025, 1)]),
        ("OTHER_PERSON_WRONG", [("birth", 2025, 9)]),
        ("OTHER_PERSON_WRONG", [("death", 2025, 2, 1)]),
        ("OTHER_PERSON_WRONG", [("wedding", 2025, 4, 4)]),
        ("EVENT_TWICE", [("death", 2025, 2), ("death", 2025, 2)]),
        ("EVENT_TWICE", [("birth", 2025, 9, 5), ("birth", 2025, 9, 5)]),
        ("EVENT_TWICE", [("birth", 2025, 9, 5), ("arrival", 2025, 9)]),
        ("EVENT_TWICE", [("arrival", 2025, 8)]),
        ("EVENT_TWICE", [("recovery", 2025, 7), ("recovery", 2025, 7)]),
        ("EVENT_TWICE", [("award", 2025, 5), ("award", 2025, 5)]),
        ("EVENT_TWICE", [("departure", 2025, 5), ("departure", 2025, 5)]),
        ("EVENT_TWICE", [("partner_death", 2025, 3)] * 2),
        ("WRONG_ORDER", [("death", 2025, 2), ("departure", 2025, 2)]),
        ("WRONG_ORDER", [("death", 2025, 5), ("birth", 2025, 9, 5)]),
        ("WRONG_ORDER", [("departure", 2025, 8), ("wedding", 2025, 4, 8)]),
        ("AWARD_DURING_A_PERIOD", [("award", 2025, 7)]),
        ("RECOVERY_WITHOUT_A_PERIOD", [("recovery", 2025, 5)]),
        ("MARRIAGES_DISAGREE", [("divorce", 2025, 1, 8)]),
        ("MARRIAGES_DISAGREE", [("wedding", 2025, 8, 1)]),
        ("MARRIAGES_DISAGREE", [("partner_death", 2025, 1)]),
        # Her husband's own death has ended this marriage already.
        (
            "MARRIAGES_DISAGREE",
            [("death", 2025, 2), ("partner_death", 2025, 1)],
        ),
    ],
)
def test_an_event_that_cannot_be(code, events):
    book = begun()
    for event in events[:-1]:
        book.add(*event)
    message = refused(code, book.add, *events[-1])
    assert "77" not in message


def test_given_months_outside_the_open_ones():
    book = begun()
    for month in (at(2024, 12), at(2026, 1), 2025):
        refused("WRONG_ORDER", book.add, "death", 2025, 4, month=month)
    may = at(2025, 5)
    assert book.add("birth", 2025, 9, 5, month=may) == may
    # A birth comes before any other event of the child and its mother's end.
    for person in (9, 5):
        refused("WRONG_ORDER", book.add, "death", 2025, person, month=may - 1)
        assert book.add("death", 2025, person, month=may) == may
    book.add("arrival", 2025, 20, month=may)
    refused("WRONG_ORDER", book.add, "award", 2025, 20, month=may - 1)
    refused("WRONG_ORDER", book.add, "wedding", 2025, 4, 20, month=may - 1)
    book.add("recovery", 2025, 7, month=at(2025, 10))
    refused("WRONG_ORDER", book.add, "award", 2025, 7, month=at(2025, 12))


@pytest.mark.parametrize(
    ("event", "month"),
    [
        (("death", 2025, 1), 7),
        (("birth", 2025, 9, 5), 3),
        (("divorce", 2025, 1, 2), 11),
        (("divorce", 2025, 2, 1), 11),
    ],
)
def test_the_event_book_draws_the_months_of_the_table(event, month):
    kind, year, person, *other = event
    other = other[0] if other else None
    found = begun().add(*event)
    assert found == at(year, month)
    table = rows("events", (year, None, kind, person, other, "drawn"))
    assert begun().add_rows(table)["month"].tolist() == [found]


def test_the_source_of_a_month():
    book = begun()
    book.add("birth", 2025, 9, 5)
    book.add("award", 2025, 4, month=at(2025, 2))
    book.add("award", 2025, 5, month=at(2025, 11), source="file")
    refused("BAD_WORD", book.add, "death", 2025, 2, source="guessed")
    after = Town(village())
    after.happen("birth", 9, 5, birth_month=3)
    after.happen("award", 4)
    after.happen("award", 5)
    after.year += 1
    book.close_year(after.frame(after.people.values()))
    assert told(book.book().events, "person_id", "source") == [
        (4, "given"),
        (9, "drawn"),
        (5, "file"),
    ]
    assert told(book.book().disability_periods, "person_id", "source") == [
        *((4, "given"), (5, "file"), (7, "file"))
    ]


def test_a_table_that_is_refused_changes_nothing():
    book = begun()
    good = rows("events", (2025, None, "death", 2, None, "drawn"))
    bad = rows("events", (2025, None, "recovery", 5, None, "drawn"))
    refused("RECOVERY_WITHOUT_A_PERIOD", book.add_rows, pd.concat([good, bad]))
    refused("YEAR_ORDER", book.add_rows, good.assign(year=2026))
    refused("WRONG_COLUMNS", book.add_rows, good.astype({"person_id": float}))
    wrong = village(2025)
    refused("PERSON_LOST", book.close_year, wrong[wrong["person_id"] != 6])
    book.close_year(wrong)
    assert gives_back(book.book(), [wrong]) == 8


def test_two_weddings_of_one_person_in_one_year():
    def year(*months):
        town, book = Town(village()), begun()
        for spouse, month in zip((7, 8), months, strict=True):
            town.happen("wedding", 4, spouse, month)
            town.happen("death", spouse)
        return partial(town.close, book, random.Random(5)), book

    close, book = year(at(2025, 11), at(2025, 2))
    # Number 8 dies in July, before she marries number 7.
    _, months = close()
    assert months == [at(2025, month) for month in (11, 12, 2, 7)]
    assert ends(book.book(), 4) == [
        (at(2025, 7), "death"),
        (at(2025, 12), "death"),
    ]
    # With another seed he's still alive in November.
    book = begun(seed=11)
    close, _ = year(at(2025, 11), at(2025, 5))
    refused("WRONG_ORDER", partial(close.func, book, random.Random(5)))


START = {"marriages": couple_rows(1, 2, WEDDING), "awards": [(7, MARCH_2019)]}


@pytest.mark.parametrize(
    ("code", "named"),
    [
        ("AWARD_MISSING", {"awards": []}),
        ("EVENT_DISAGREES", {"awards": [(7, at(2018, 3))]}),
        ("EVENT_DISAGREES", {"awards": [*START["awards"], (5, 24_000)]}),
        ("WRONG_ORDER", {"awards": [(7, at(2025, 1))]}),
        ("WRONG_ORDER", {"awards": [(7, at(1961, 1))]}),
        ("REPEATED_KEY", {"awards": START["awards"] * 2}),
        ("UNKNOWN_PERSON", {"awards": [(77, MARCH_2019)]}),
        ("UNKNOWN_PERSON", {"pay": [(77, 2020, 1.0, "filled", None)]}),
        ("YEAR_ORDER", {"pay": [(5, 2025, 1.0, "filled", None)]}),
        ("EARNINGS_NEGATIVE", {"pay": [(5, 2020, -1.0, "filled", None)]}),
        ("EARNINGS_MISSING", {"pay": [(5, 2020, 1e999, "filled", None)]}),
        ("UNKNOWN_PERSON", {"marriages": couple_rows(3, 77, WEDDING)}),
        ("MARRIAGES_DISAGREE", {"marriages": []}),
        ("MARRIAGES_DISAGREE", {"marriages": START["marriages"][:1]}),
        (
            "MARRIAGES_DISAGREE",
            {"marriages": START["marriages"] + couple_rows(4, 8, WEDDING)},
        ),
        (
            "MARRIAGES_DISAGREE",
            {"marriages": [(1, 2, 1, None, "", True), (2, 1, 2, None, "", 1)]},
        ),
        (
            "MARRIAGES_DISAGREE",
            {"marriages": couple_rows(1, 2, WEDDING, WEDDING + 9, "death")},
        ),
        (
            "MARRIAGES_DISAGREE",
            {
                "marriages": START["marriages"]
                + couple_rows(5, 8, at(2010, 1), at(2012, 1), "divorce")
            },
        ),
        (
            "WRONG_ORDER",
            {
                "marriages": START["marriages"]
                + couple_rows(1, 8, at(1974, 1), at(1976, 1), "divorce")
            },
        ),
        ("WRONG_ORDER", {"marriages": couple_rows(1, 2, at(2025, 1))}),
        ("WRONG_ORDER", {"marriages": couple_rows(1, 2, at(1949, 1))}),
        ("GROUP_MISSING", {"groups": STAGE_1[:3]}),
        ("NOT_A_WHOLE_NUMBER", {"seed": 1.5}),
        ("NOT_A_WHOLE_NUMBER", {"draw": -1}),
        ("YEAR_ORDER", {"roster": village().iloc[:0]}),
        ("WRONG_COLUMNS", {"roster": village().astype({"person_id": float})}),
    ],
)
def test_a_start_that_cannot_be(code, named):
    marriages = named.get("marriages")
    if marriages and marriages[0][2] == 1:
        # Two sides that disagree; both begin after the births.
        marriages = [(a, b, WEDDING + s, *r) for a, b, s, *r in marriages]
        named = named | {"marriages": marriages}
    message = refused(code, begun, **named)
    assert "77" not in message


def test_a_marriage_can_begin_in_the_month_of_the_younger_ones_birth():
    born = at(1950, 3)
    book = begun(marriages=couple_rows(1, 2, born)).book()
    assert of(book.marriages, 1)["start_month"].tolist() == [born]
    refused("WRONG_ORDER", begun, marriages=couple_rows(1, 2, born - 1))


def test_ids_that_are_no_whole_numbers():
    wrong = rows("awards", (7, MARCH_2019)).astype({"person_id": "float64"})
    wrong["person_id"] += 0.5
    refused(
        "WRONG_COLUMNS",
        EventBook().start,
        village(),
        groups=STAGE_1,
        marriages=rows("marriages", *START["marriages"]),
        awards=wrong,
        past_pay=empty_rows("past_pay"),
        seed=10,
    )


def test_a_book_starts_once_and_first():
    book = EventBook()
    refused("YEAR_ORDER", book.add, "death", 2025, 2)
    refused("YEAR_ORDER", book.add_rows, empty_rows("events"))
    refused("YEAR_ORDER", book.close_year, village(2025))
    refused("YEAR_ORDER", book.book)
    book = begun()
    refused(
        "YEAR_ORDER",
        book.start,
        village(),
        groups=STAGE_1,
        marriages=empty_rows("marriages"),
        awards=empty_rows("awards"),
        past_pay=empty_rows("past_pay"),
        seed=10,
    )


@pytest.mark.parametrize(
    ("code", "events", "person", "cells"),
    [
        ("YEAR_ORDER", [], None, {"year": 2026}),
        ("WRONG_YEAR", [], 5, {"year": 2026}),
        ("BAD_WEIGHT", [], 5, {"weight": 0.0}),
        ("FIXED_FACT_CHANGED", [], 5, {"weight": 501.0}),
        ("EVENT_DISAGREES", [], 5, {"di_award_year": 2025}),
        ("EVENT_DISAGREES", [], 7, {"di_award_year": 2020}),
        ("EVENT_DISAGREES", [], 7, {"di_entitled": False}),
        ("EVENT_DISAGREES", [], 5, {"di_entitled": True}),
        ("EVENT_DISAGREES", [], 7, {"di_recovery_year": 2025}),
        ("EVENT_DISAGREES", [("award", 5)], 5, {"di_award_year": 2024}),
        ("EVENT_DISAGREES", [("award", 5)], 5, {"di_award_year": pd.NA}),
        (
            "EVENT_DISAGREES",
            [("recovery", 7)],
            *(7, {"di_recovery_year": pd.NA}),
        ),
        ("EVENT_DISAGREES", [("birth", 9, 5)], 9, {"birth_month": 4}),
        ("EVENT_DISAGREES", [("birth", 9, 5)], 9, {"parent_person_id": 1}),
        (
            "EVENT_DISAGREES",
            [("birth", 9, 5)],
            *(9, {"entry_kind": "immigrant_cohort"}),
        ),
        (
            "EVENT_DISAGREES",
            [("arrival", 9, None, at(2025, 3))],
            *(9, {"birth_year": 2025, "age": 0}),
        ),
    ],
)
def test_a_roster_that_does_not_fit(code, events, person, cells):
    town, book = Town(village()), begun()
    for event in events:
        town.happen(*event)
    table = rows("events", *((*event[:5], "given") for event in town.events))
    book.add_rows(table)
    town.year += 1
    if events and events[0][0] == "birth":
        town.people[9]["birth_month"] = 3
    good = town.frame(town.people.values())
    if person is None:
        wrong = good.assign(
            **{
                name: pd.Series([cell] * len(good), dtype=good[name].dtype)
                for name, cell in cells.items()
            }
        )
        wrong["age"] = wrong["year"] - wrong["birth_year"]
    else:
        wrong = changed(good, person, **cells)
        if person == 9:
            wrong["age"] = wrong["year"] - wrong["birth_year"]
        if "di_award_year" in cells:
            age = wrong["di_award_year"] - wrong["birth_year"]
            wrong["di_award_age"] = age
        wrong["claimed"] &= ~wrong["di_entitled"]
        plans = wrong["claim_plan"].notna() & ~wrong["di_entitled"]
        wrong["claimed"] = plans & (wrong["claim_year"] <= 2025).fillna(False)
        wrong["claimed"] = wrong["claimed"].astype(bool)
    refused(code, book.close_year, wrong)
    # The right roster still goes in.
    if "arrival" not in {event[0] for event in events}:
        book.close_year(good)


def test_an_event_that_the_roster_knows_nothing_of():
    for event, code in (
        (("wedding", 2025, 5, 8), "MARRIAGES_DISAGREE"),
        (("divorce", 2025, 1, 2), "MARRIAGES_DISAGREE"),
        (("award", 2025, 5), "EVENT_DISAGREES"),
        (("recovery", 2025, 7), "EVENT_DISAGREES"),
    ):
        book = begun()
        book.add(*event)
        refused(code, book.close_year, village(2025))


def test_a_wedding_gives_a_first_link_its_month():
    # check_step lets two who were married already get a link. With a wedding
    # the book has a month for that marriage.
    alone = {"marital_status": "married", "no_link_reason": "link_missing"}
    before = changed(changed(village(), 4, **alone), 8, **alone)
    town = Town(before)
    for one, two in ((4, 8), (8, 4)):
        town.part(one, no_link_reason=None, spouse_person_id=two)
    town.year += 1
    linked = town.frame(town.people.values())
    book = begun(before)
    month = book.add("wedding", 2025, 8, 4)
    book.close_year(linked)
    assert of(book.book().marriages, 4)["start_month"].tolist() == [month]
    assert counted(book.book()) == {}
    assert gives_back(book.book(), [before, linked]) == 16


def test_newcomers_who_left_need_cells():
    def year():
        town, book = Town(village()), begun()
        town.happen("arrival", 20)
        town.happen("departure", 20)
        book.add("arrival", 2025, 20)
        book.add("departure", 2025, 20)
        town.year += 1
        return town, book, town.frame(town.people.values())

    town, book, roster = year()
    message = refused("FACTS_MISSING", book.close_year, roster)
    assert "1 came and left" in message
    cells = town.frame(town.newcomers)
    both = pd.concat([cells, roster[roster["person_id"] == 5]])
    refused("UNKNOWN_PERSON", book.close_year, roster, both)
    refused("BAD_WEIGHT", book.close_year, roster, cells.assign(weight=0.0))
    extra = cells.assign(monthly_retirement=0.0)
    refused("WRONG_COLUMNS", book.close_year, roster, extra)
    # Their disability and birth date have to fit the events, too.
    for wrong in (
        {"di_entitled": True},
        {"entry_kind": "maternal_birth"},
    ):
        wrong = cells.assign(**wrong)
        refused("EVENT_DISAGREES", book.close_year, roster, wrong)
    book.close_year(roster, cells)
    assert gives_back(book.book(), [roster]) == 8


@pytest.mark.parametrize(
    ("name", "person", "cells"),
    [
        *(
            (name, 5, {name: cell})
            for name, cell in (
                *(("birth_year", 1991), ("birth_month", 7)),
                *(("birth_day", 3), ("birth_date_drawn", True)),
                *(("sex", "male"), ("weight", 500.1)),
                *(("entry_kind", "maternal_birth"), ("household_id", 4)),
                *(("parent_person_id", 1), ("second_parent_person_id", 1)),
                *(("marital_status", "divorced"), ("earnings", 1.0)),
            )
        ),
        ("spouse_person_id", 4, {"spouse_person_id": 7}),
        ("widowhood_year", 1, {"widowhood_year": 2024}),
        ("widowhood_year", 1, {"widowhood_year": pd.NA}),
        ("widowhood_year", 4, {"widowhood_year": 2020}),
        ("disability", 5, {"di_entitled": True}),
        ("disability", 7, {"di_entitled": True}),
        ("plan", 4, {"claim_plan": "never"}),
        ("plan", 1, {"claim_age_months": 793}),
        ("plan", 1, {"claim_at_fra": True}),
        ("who lives here", 5, {"person_id": 55}),
    ],
)
def test_one_cell_that_the_book_does_not_give_back(name, person, cells):
    rosters, book, _ = three_years()
    wrong = changed(rosters[-1], person, **cells)
    message = refused("BOOK_DISAGREES", gives_back, book, [wrong])
    assert f"2027: {name} in 1 row(s)" in message or name == "who lives here"
    assert name in message


def test_rosters_that_gives_back_cannot_read():
    rosters, book, _ = three_years()
    last = rosters[-1]
    refused("YEAR_ORDER", gives_back, book, [last, last])
    refused("YEAR_ORDER", gives_back, book, {2026: last})
    refused("YEAR_ORDER", gives_back, book, [last.iloc[:0]])
    refused("REPEATED_PERSON", gives_back, book, [pd.concat([last, last])])
    refused("WRONG_COLUMNS", gives_back, book, [last.drop(columns="sex")])
    refused("BOOK_DISAGREES", gives_back, book, {2027: last.iloc[:0]})
    refused("BOOK_DISAGREES", gives_back, book, [last.iloc[1:]])


def test_a_book_with_an_event_without_a_month():
    rosters, book, _ = three_years()
    tables = {name: getattr(book, name) for name in BOOKS}
    more = (2025, None, "partner_death", 3, None, "drawn")
    tables["events"] = pd.concat([book.events, rows("events", more)])
    wrong = Book(**tables, known_through=book.known_through)
    message = refused("BOOK_DISAGREES", gives_back, wrong, rosters)
    assert "1 event(s) without a month" in message


def test_the_book_and_its_digest():
    _, book, _ = three_years()
    tables = {name: getattr(book, name) for name in BOOKS}
    made = partial(Book, known_through=book.known_through)
    assert made(**tables).digest() == book.digest()
    for name in BOOKS:
        table = tables[name]
        mixed = table.sample(frac=1, random_state=1)[table.columns[::-1]]
        again = made(**(tables | {name: mixed}))
        assert again.digest() == book.digest()
        one_less = made(**(tables | {name: table.iloc[1:]}))
        assert one_less.digest() != book.digest()
        extra = {name: table.assign(monthly_retirement=0.0)}
        refused("WRONG_COLUMNS", made, **(tables | extra))
    for year in range(2025, 2028):
        other = Book(**tables, known_through=at(year, 12))
        assert (other.digest() == book.digest()) == (year == 2027)
    for wrong, code in ((at(2027, 11), "NOT_A_MONTH"), (1.5, None)):
        code = code or "NOT_A_WHOLE_NUMBER"
        refused(code, Book, **tables, known_through=wrong)
    # A change of the caller's table doesn't reach the book.
    people = tables["people"].copy()
    copied = made(**(tables | {"people": people}))
    people.loc[0, "weight"] = 1.0
    assert copied.digest() == book.digest()


# Drawn histories


def drawn_start(draw, before):
    """Up to eight people, their marriages, awards and pay."""
    ids = [before + i for i in draw.sample(range(90), draw.randint(2, 8))]
    people, marriages, awards, pay = {}, [], [], []
    for person in ids:
        born = draw.randint(1945, 2010)
        people[person] = {
            **dict.fromkeys(COLUMNS),
            **{"person_id": person, "birth_year": born},
            **{"birth_month": draw.randint(1, 12)},
            **{"birth_day": draw.randint(2, 28), "birth_date_drawn": True},
            **{"sex": draw.choice(["female", "male"]), "year": 2024},
            **{"weight": draw.uniform(1, 2000), "household_id": person},
            **{"entry_kind": "incumbent", "marital_status": "never_married"},
            **{"di_entitled": False, "di_converted": False},
            **{"di_event": "none", "earnings": float(draw.randint(0, 9))},
        }
        if draw.random() < 0.2:
            awards.append((person, at(2023, draw.randint(1, 12))))
            people[person] |= {"di_entitled": True}
            if draw.random() < 0.5:
                people[person] |= {"di_award_year": 2023}
        pay.append((person, 2024, people[person]["earnings"], "filled", None))
    free = ids[:]
    while len(free) > 1:
        one, two = free.pop(), free.pop()
        fate, start = draw.random(), at(2011, draw.randint(1, 12))
        if fate < 0.5:
            marriages += couple_rows(one, two, start)
            for a, b in ((one, two), (two, one)):
                people[a] |= {"marital_status": "married"}
                people[a] |= {"spouse_person_id": b}
        elif fate < 0.7:
            marriages += couple_rows(one, two, start, start + 30, "divorce")
            for a in (one, two):
                people[a] |= {"marital_status": "divorced"}
        elif fate < 0.9:
            people[one] |= {"marital_status": "married"}
            people[one] |= {"no_link_reason": "separated"}
            people[two] |= {"marital_status": "widowed"}
            people[two] |= {"widowhood_year": draw.choice([None, 2003])}
    return people, marriages, awards, pay


def drawn_year(draw, town, unused):
    """Some events of a year, one after another as they could happen."""
    people, happen = town.people, town.happen

    def some(chance, wanted=lambda p: True):
        found = [i for i, p in people.items() if wanted(p)]
        return [person for person in found if draw.random() < chance]

    for person in list(people):
        cells = people[person] | {"earnings": float(draw.randint(0, 9))}
        if cells["di_converted"]:
            cells |= {"di_converted": False, "di_event": "none"}
        if cells["di_entitled"] and draw.random() < 0.05:
            cells |= {"di_entitled": False, "di_converted": True}
            cells |= {"di_conversion_year": town.year + 1}
            cells |= {"di_event": "conversion"}
        if cells["claim_plan"] is None and draw.random() < 0.1:
            cells |= {"claim_plan": "drawn", "claim_at_fra": False}
            cells |= {"claim_age_months": draw.randint(744, 840)}
        people[person] = cells
    if len(people) < 11 and draw.random() < 0.3:
        spouse = unused.pop()
        happen("arrival", spouse, birth_year=draw.randint(1950, 2020))
    for mother in some(0.1, lambda p: p["sex"] == "female"):
        for _ in range(draw.choice([1, 1, 2])):
            if len(people) < 12:
                happen("birth", unused.pop(), mother)

    def couples():
        linked = {i: p["spouse_person_id"] for i, p in people.items()}
        return [(a, b) for a, b in linked.items() if b is not None and a < b]

    for one, two in couples():
        if draw.random() < 0.1:
            happen("divorce", *draw.sample([one, two], 2))
    for person in some(0.2, lambda p: p["no_link_reason"] is not None):
        happen("partner_death", person)
    recovered = some(0.2, lambda p: p["di_entitled"])
    for person in recovered:
        happen("recovery", person)
    for person in some(
        0.15, lambda p: not p["di_entitled"] and not p["di_conversion_year"]
    ):
        if person not in recovered:
            happen("award", person)
    for person in some(0.06):
        happen("death", person)
    free = some(0.4, lambda p: p["marital_status"] != "married")
    draw.shuffle(free)
    for one, two in zip(free[::2], free[1::2], strict=False):
        happen("wedding", one, two)
        if draw.random() < 0.2:
            happen("divorce", two, one)
    for person in some(0.06):
        happen(draw.choice(["death", "departure"]), person)


def as_tables(parts, draw=None):
    names, out = ("marriages", "awards", "past_pay"), {}
    for name, part in zip(names, parts, strict=True):
        out[name] = rows(name, *part)
        if draw is not None and len(part):
            seed = draw.randrange(99)
            out[name] = out[name].sample(frac=1, random_state=seed)
    return out


def drawn_histories(seeds, *, mix=None, draw=0, last=2030, given=None):
    """One book of some histories, its rosters, and each year's months.

    The histories share nobody: a person's id has the seed in front.
    """
    chances = [random.Random(seed) for seed in seeds]
    towns, parts = [], [[], [], []]
    for seed, chance in zip(seeds, chances, strict=True):
        town = Town(pd.DataFrame({"person_id": [0], "year": [2024]}))
        town.people, *more = drawn_start(chance, 1000 * seed)
        towns.append(town)
        for part, table in zip(parts, more, strict=True):
            part += table
    first = towns[0].frame([p for t in towns for p in t.people.values()])
    book = EventBook()
    book.start(
        first,
        **{"groups": STAGE_1, "seed": seeds[0], "draw": draw},
        **as_tables(parts, mix),
    )
    unused = [list(range(1000 * s + 999, 1000 * s + 100, -1)) for s in seeds]
    rosters, months = [first], []
    for year in range(2025, last + 1):
        for one in zip(chances, towns, unused, strict=True):
            drawn_year(*one)
        if given is not None:
            left = iter(given[year - 2025])
            for town in towns:
                town.events = [
                    (year, next(left), *event[2:5], "given")
                    for event in town.events
                ]
        roster, found = close(towns, book, mix)
        rosters.append(roster)
        months.append(found)
    return book, rosters, months


# Twenty books of ten histories, each with up to 12 people.
@pytest.mark.parametrize("part", range(4))
def test_drawn_histories(part):
    kinds = set()
    for first in range(1 + 50 * part, 51 + 50 * part, 10):
        seeds = range(first, first + 10)
        book, rosters, months = drawn_histories(seeds)
        found = book.book()
        kinds |= set(found.events["kind"])
        assert gives_back(found, rosters) == sum(map(len, rosters))

        mix = random.Random(first)
        again, _, _ = drawn_histories(seeds, mix=mix)
        assert again.book().digest() == found.digest()

        # Its own months, given in any order, are all open.
        given, _, _ = drawn_histories(seeds, mix=mix, given=months)
        for name in ("people", "marriages"):
            pd.testing.assert_frame_equal(
                getattr(given.book(), name), getattr(found, name)
            )

        stop = 2025 + first // 10 % 5
        early, _, _ = drawn_histories(seeds, last=stop)
        assert early.book().digest() == book.book(stop).digest()

        other = drawn_histories(seeds, draw=1)[0].book()
        assert other.digest() != found.digest()
        for name in BOOKS:
            one, two = getattr(found, name), getattr(other, name)
            fixed = [c for c in one if not c.endswith("month")]
            left, right = (
                sorted(map(repr, told(table, *fixed))) for table in (one, two)
            )
            assert left == right, name

        for name in ("marriages", "disability_periods"):
            for _, table in getattr(found, name).groupby("person_id"):
                order = told(table, "start_month", "end_month")
                order.sort(key=lambda row: (row[0], row[1] or 10**6))
                for (_, end), (begin, _) in pairwise(order):
                    assert end is not None
                    assert begin >= end + (name != "marriages")
    assert len(kinds) == 9


# The two programs beside this one, if they are there


def test_the_months_are_those_of_the_made_up_run():
    scripts = Path(__file__).parents[2] / "scripts"
    if not (scripts / "joined_run_invented" / "opening.py").exists():
        pytest.skip("the made-up run isn't on this branch")
    sys.path.insert(0, str(scripts))
    try:
        from joined_run_invented.opening import event_month
        from joined_run_invented.opening import word as their_word
    finally:
        sys.path.remove(str(scripts))
    draw = random.Random(1)
    theirs = {"wedding": "marriage", "birth": "newborn"}
    kinds = {"wedding": 2, "divorce": 2, "birth": 1, "death": 1, "award": 1}
    for _ in range(1000):
        kind, seed = draw.choice(list(kinds)), draw.randrange(10_000)
        year = draw.randint(1950, 2100)
        people = [draw.randrange(10**6) for _ in range(kinds[kind])]
        name = theirs.get(kind, kind)
        assert drawn_month(seed, kind, year, *people) == event_month(
            seed, name, year, *people
        )
        assert word(seed, name, *people) == their_word(seed, name, *people)


def test_the_projection_from_2024_to_2027(monkeypatch):
    """The worked example of the projection, with births on 2 July."""
    families = pytest.importorskip("populace_dynamics.from_2024.families")
    from populace_dynamics.from_2024 import in_payment, runner, widowing

    folder = Path(__file__).parents[1] / "from_2024"
    monkeypatch.syspath_prepend(str(folder))
    figures = pytest.importorskip("from_2024_figures")
    first, number = families.worked_example(), families.NUMBERS

    def husband(year, age, sex):
        return float((year, age, sex) == (2026, 79, "male"))

    done = runner.run(
        first,
        tables=figures.InventedTables({2024: 2, 2025: 3, 2026: 5}, husband),
        death_step=partial(figures.listed_deaths, deaths=families.DEATHS),
        mark_deaths=widowing.mark_deaths,
        marriage_step=widowing.marriage_step,
        pay=in_payment.pay,
        new_widow=widowing.new_widow,
        params=figures.todays_law(),
        di_rates=figures.recovery_rates(women=[62], men=[50]),
        seed=0,
    )
    facts = first[["person_id"]].assign(
        birth_month=7, birth_day=2, birth_date_drawn=True, earnings=0.0
    )
    facts = typed(
        facts.reindex(columns=list(TABLES["facts"])), TABLES["facts"]
    )
    rosters = {
        year: roster_from_2024(table, facts)
        for year, table in done.tables.items()
    }
    linked = told(rosters[2024], "person_id", "spouse_person_id")
    book = begun(
        rosters[2024],
        marriages=[
            (one, two, at(2000, 1), None, "", True)
            for one, two in linked
            if two is not None
        ],
        awards=[
            (number[name], at(2020, 9)) for name in ("Carl", "Dora", "Frank")
        ],
        pay=[],
    )
    for year in (2025, 2026, 2027):
        events = events_from_2024(done.tables[year - 1], done.tables[year])
        book.add_rows(events)
        book.close_year(rosters[year])
    found = book.book()
    assert len(found.events) == 11
    assert gives_back(found, rosters) == 75
    assert len(found.marriages) == 14
    assert int(found.marriages["end_month"].notna().sum()) == 12
    assert len(found.disability_periods) == 3
    assert int(found.disability_periods["end_month"].notna().sum()) == 2
    for name in ("Ada", "Bert"):
        assert ends(found, number[name]) == [(at(2025, 7), "death")]
    # Carl reaches full retirement age in 2026 and dies in 2027.
    carl = number["Carl"]
    assert rosters[2026].set_index("person_id").loc[carl, "di_converted"]
    assert periods(found, carl) == [(at(2020, 4), at(2020, 9), None, "")]


# What earlier reviews of other modules found


def test_ids_below_zero_are_nobodys():
    for call in (
        partial(drawn_month, 10, "death", 2025, -1),
        partial(word, 10, "pair", 3, -1),
        partial(begun().add, "birth", 2025, -9, 5),
        partial(begun().add, "arrival", 2025, -9),
        partial(begun, changed(village(), 5, person_id=-5), pay=[]),
        partial(
            begun().add_rows,
            rows("events", (2025, None, "arrival", -9, None, "drawn")),
        ),
    ):
        assert "9" not in refused("NOT_A_PERSON", call)


def test_a_month_is_drawn_for_a_known_kind_and_its_people():
    for kind in ("deth", "Death", " ", "", None):
        refused("BAD_WORD", drawn_month, 10, kind, 2025, 1)
    for kind, *people in (
        *(("wedding", 1), ("divorce", 1, 2, 3), ("wedding", 1, 1)),
        *(("death",), ("birth", 5, 9), ("award", 1, 2)),
    ):
        refused("OTHER_PERSON_WRONG", drawn_month, 10, kind, 2025, *people)


def test_a_refusal_goes_by_the_people_not_by_the_order_of_rows():
    # Two faults that have nothing to do with each other.
    events = rows(
        "events",
        *((2025, None, "death", 77, None, "drawn"),),
        *((2025, None, "recovery", 5, None, "drawn"),),
        *((2025, None, "award", 7, None, "drawn"),),
    )
    for seed in range(6):
        mixed = events.sample(frac=1, random_state=seed)
        refused("RECOVERY_WITHOUT_A_PERIOD", begun().add_rows, mixed)


def test_a_partners_death_needs_a_partner():
    # Never married, widowed and divorced.
    for person in (5, 4, 8):
        refused(
            "MARRIAGES_DISAGREE", begun().add, "partner_death", 2025, person
        )
    book = begun()
    book.add("divorce", 2025, 1, 2)
    refused("MARRIAGES_DISAGREE", book.add, "partner_death", 2025, 1)
    # Number 3's wife has no row and dies once.
    town, book = Town(village()), begun()
    town.happen("partner_death", 3)
    town.close(book)
    refused("MARRIAGES_DISAGREE", book.add, "partner_death", 2026, 3)
    # Of somebody who arrives, the book doesn't know the past.
    town.happen("arrival", 20)
    town.happen("partner_death", 20)
    town.close(book, random.Random(1))


def test_nobody_marries_again_while_a_partner_without_a_row_lives():
    for people in ((3, 4), (4, 3)):
        refused("MARRIAGES_DISAGREE", begun().add, "wedding", 2025, *people)
    book = begun()
    book.add("arrival", 2025, 20)
    refused("MARRIAGES_DISAGREE", book.add, "wedding", 2025, 20, 3)
    town, book = Town(village()), begun()
    town.happen("partner_death", 3)
    town.happen("wedding", 3, 4)
    roster, months = town.close(book, random.Random(2))
    assert months[1] >= months[0]
    assert gives_back(book.book(), [village(), roster]) == 16


@pytest.mark.parametrize("ids", [(20, 21), (21, 20)])
def test_a_partner_marries_leaves_and_dies_in_one_year(ids):
    first, second = ids
    for seed in range(8):
        town, book = Town(village()), begun(seed=seed)
        town.happen("arrival", first, month=at(2025, 1))
        town.happen("wedding", first, 4, at(2025, 1))
        town.happen("departure", first)
        town.happen("partner_death", 4)
        if seed % 2:
            town.happen("arrival", second)
            town.happen("wedding", 4, second)
        roster, months = town.close(book, random.Random(seed))
        assert months[:4] == sorted(months[:4])
        found = ends(book.book(), 4)
        assert found == [(months[3], "death"), (None, "")][: 1 + seed % 2]
        assert gives_back(book.book(), [roster]) == len(roster)


def test_no_two_marriages_of_one_person_start_in_one_month():
    november, december = at(2025, 11), at(2025, 12)
    town, book = Town(village()), begun()
    town.happen("wedding", 4, 8, november)
    town.happen("divorce", 8, 4, november)
    for event in town.events:
        book.add(event[2], 2025, *event[3:5], month=event[1])
    refused("WRONG_ORDER", book.add, "wedding", 2025, 4, 8, month=november)
    assert book.add("wedding", 2025, 4, 8) == december
    town.happen("wedding", 4, 8)
    town.year += 1
    book.close_year(town.frame(town.people.values()))
    found = book.book().marriages
    assert of(found, 4)["start_month"].tolist() == [november, december]
    # After a wedding and its end in December no month is left.
    book = begun()
    book.add("wedding", 2025, 4, 8, month=december)
    book.add("divorce", 2025, 4, 8)
    refused("WRONG_ORDER", book.add, "wedding", 2025, 4, 8, month=december)


def test_a_newcomers_marital_status_fits_the_marriages():
    def year(*events):
        town, book = Town(village()), begun()
        for event in (("arrival", 20), ("wedding", 20, 8), *events):
            town.happen(*event)
        events = [(*event[:5], "drawn") for event in town.events]
        book.add_rows(rows("events", *events))
        town.year += 1
        gone = town.frame(town.newcomers) if town.newcomers else None
        return book, town.frame(town.people.values()), gone

    unlinked = {"spouse_person_id": pd.NA, "no_link_reason": None}
    never = {"marital_status": "never_married", "widowhood_year": pd.NA}
    # She died, or left, and so did he.
    for last, wrong in (
        (("death", 20), never),
        (("death", 20), {"marital_status": "divorced"}),
        (("departure", 20), never),
        (("departure", 20), {"marital_status": "widowed"}),
    ):
        book, roster, gone = year(last)
        cells = changed(gone, 20, **(unlinked | wrong))
        refused("MARRIAGES_DISAGREE", book.close_year, roster, cells)
        other = changed(gone, 20, spouse_person_id=4)
        refused("MARRIAGES_DISAGREE", book.close_year, roster, other)
        book.close_year(roster, gone)
    # He died, or the two were divorced, and she's here in December.
    for last, wrong in (
        (("death", 8), never),
        (("death", 8), never | {"marital_status": "divorced"}),
        (("death", 8), {"widowhood_year": 1990}),
        (("death", 8), {"widowhood_year": pd.NA}),
        (("divorce", 8, 20), never),
        (("divorce", 8, 20), {"marital_status": "widowed"}),
    ):
        book, roster, _ = year(last)
        cells = changed(roster, 20, **wrong)
        refused("MARRIAGES_DISAGREE", book.close_year, cells)
        book.close_year(roster)


def test_the_year_of_an_award_of_the_run_stays_known():
    town, book = Town(village()), begun()
    town.happen("award", 5)
    town.close(book)
    town.year += 1
    good = town.frame(town.people.values())
    lost = changed(good, 5, di_award_year=pd.NA)
    refused("EVENT_DISAGREES", book.close_year, lost)
    # The file can lack the year of an award from before the start.
    book.close_year(changed(good, 7, di_award_year=pd.NA))


def test_the_labels_of_the_rows_dont_matter():
    def alike(table):
        return table.set_axis([7] * len(table))

    town, book = Town(village()), EventBook()
    book.start(
        alike(village()),
        groups=STAGE_1,
        marriages=alike(rows("marriages", *couple_rows(1, 2, WEDDING))),
        awards=alike(rows("awards", (7, MARCH_2019))),
        past_pay=alike(rows("past_pay", (5, 2024, 0.0, "reported", None))),
        seed=10,
    )
    town.happen("death", 2)
    town.happen("birth", 9, 5, birth_month=3)
    events = alike(
        rows("events", *((*event[:5], "drawn") for event in town.events))
    )
    before = events.copy()
    assert book.add_rows(events).index.tolist() == [7, 7]
    pd.testing.assert_frame_equal(events, before)
    town.year += 1
    roster = town.frame(town.people.values())
    book.close_year(alike(roster))
    other = begun()
    other.add_rows(before.reset_index(drop=True))
    other.close_year(roster)
    assert book.book().digest() == other.book().digest()
    assert gives_back(book.book(), [alike(roster)]) == 8


def test_the_caller_can_change_its_tables_afterwards():
    tables = {
        "marriages": rows("marriages", *couple_rows(1, 2, WEDDING)),
        "awards": rows("awards", (7, MARCH_2019)),
        "past_pay": rows("past_pay", (5, 2024, 0.0, "reported", None)),
    }
    town, book = Town(village()), EventBook()
    first = village()
    book.start(first, groups=iter(STAGE_1), seed=10, **tables)
    town.year += 1
    second = town.frame(town.people.values())
    book.close_year(second)
    digest = book.book().digest()
    for table in (first, second, *tables.values()):
        for name in table.columns[table.dtypes != "object"]:
            table[name] = table[name].iloc[::-1].to_numpy()
    assert book.book().digest() == digest
    town.close(book)


# What the book refuses of one person, while everybody else goes on

UNLINKED = {"marital_status": "married", "no_link_reason": "link_missing"}
NO_WEDDING = "marriage_without_a_wedding"
NO_ROW = "divorce_from_a_spouse_without_a_row"
NO_ORDER = "weddings_in_an_unknown_order"
NO_MONTH = "award_without_a_month_left"
LATE = "wedding_without_a_month_left"
HEALED = "recovery_before_the_start"
UNBORN = "arrival_before_the_birth"
BACK = "return_after_a_departure"
OTHER_PLAN = "plan_that_changed"


def whom(book):
    return told(book.refused, "person_id", "rule", "year")


def counted(book):
    """The rules that touched somebody, with how many."""
    return {rule: n for rule, n in book.refusals().items() if n}


def test_a_couple_linked_without_a_wedding_stops_nobody_else():
    before = changed(changed(village(), 4, **UNLINKED), 8, **UNLINKED)
    town, book = Town(before), begun(before)
    # Numbers 4 and 8 find each other. Number 20 arrives with number 3, who
    # had a wife without a row.
    for one, two in ((4, 8), (8, 4), (3, 20)):
        town.part(one, no_link_reason=None, spouse_person_id=two)
    cells = {"marital_status": "married", "spouse_person_id": 3}
    town.happen("arrival", 20, **cells)
    town.happen("death", 2)
    first, _ = town.close(book)
    found = book.book()
    couples = (3, 4, 8, 20)
    assert whom(found) == [(person, NO_WEDDING, 2025) for person in couples]
    assert counted(found) == {NO_WEDDING: 4}
    assert set(found.marriages["person_id"]) == {1, 2}
    assert ends(found, 1) == [(24_311, "death")]
    assert gives_back(found, [before, first]) == 8 + 8
    assert counted(book.book(2024)) == {}
    # Numbers 4 and 8 part in May 2026, and number 3 dies in June.
    may, june = 24_316, 24_317
    town.happen("divorce", 8, 4, may)
    town.happen("wedding", 8, 5, may)
    town.happen("death", 3, None, june)
    town.happen("wedding", 20, 4, june)
    second, months = town.close(book, random.Random(2))
    assert months == [may, may, june, june]
    found = book.book()
    names = ("person_id", "spouse_person_id", "start_month", "end_month")
    table = found.marriages[found.marriages["person_id"].isin((3, 4, 8, 20))]
    assert told(table, *names) == [
        *((4, 20, june, None), (8, 5, may, None), (20, 4, june, None))
    ]
    assert counted(found) == {NO_WEDDING: 4}
    assert gives_back(found, [before, first, second]) == 8 + 8 + 7


def test_nobody_marries_before_a_marriage_without_a_month_ends():
    before = changed(changed(village(), 4, **UNLINKED), 8, **UNLINKED)
    town = Town(before)
    for one, two in ((4, 8), (8, 4)):
        town.part(one, no_link_reason=None, spouse_person_id=two)
    town.year += 1
    linked = town.frame(town.people.values())
    for kind, *people in (("divorce", 8, 4), ("death", 8)):
        book = begun(before)
        book.close_year(linked)
        refused("MARRIAGES_DISAGREE", book.add, "wedding", 2026, 4, 5)
        assert book.add(kind, 2026, *people, month=24_316) == 24_316
        early = partial(book.add, "wedding", 2026, 4, 5, month=24_315)
        refused("WRONG_ORDER", early)
        assert 24_316 <= book.add("wedding", 2026, 4, 5) <= 24_323


def test_a_link_that_nothing_explains_still_stops_the_run():
    town, book = Town(village()), begun()
    # A baby has no spouse.
    town.happen("birth", 9, 5, birth_month=3)
    cells = {"marital_status": "married"}
    town.people[9] |= cells | {"spouse_person_id": 3}
    town.part(3, no_link_reason=None, spouse_person_id=9)
    book.add("birth", 2025, 9, 5)
    town.year += 1
    wrong = town.frame(town.people.values())
    assert "2 row(s)" in refused("MARRIAGES_DISAGREE", book.close_year, wrong)


def test_a_divorce_from_a_spouse_without_a_row():
    town, book = Town(village()), begun()
    town.happen("divorce", 3)
    town.happen("death", 2)
    first, months = town.close(book, random.Random(1))
    assert pd.isna(months[0])
    assert months[1] == 24_311
    found = book.book()
    assert found.events["kind"].tolist() == ["death"]
    assert whom(found) == [(3, NO_ROW, 2025)]
    assert counted(found) == {NO_ROW: 1}
    assert gives_back(found, [village(), first]) == 8 + 7
    # He can marry again, and that marriage is in the book.
    town.happen("wedding", 3, 4, 24_313)
    second, _ = town.close(book)
    assert ends(book.book(), 3) == [(None, "")]
    assert gives_back(book.book(), [village(), first, second]) == 22
    # The same one by one, once a year, and only for a partner without a row.
    book = begun()
    assert book.add("divorce", 2025, 3) is None
    refused("EVENT_TWICE", book.add, "divorce", 2025, 3)
    refused("OTHER_PERSON_WRONG", book.add, "divorce", 2025, 5)
    other = begun()
    refused("WRONG_ORDER", other.add, "divorce", 2025, 3, month=24_312)
    assert other.add("divorce", 2025, 3, month=24_305) is None


def test_a_divorce_needs_no_name_of_a_spouse_who_left():
    # Number 2 leaves in 2025, and the roster has no link to him any more.
    digests = set()
    for named in (2, None):
        town, book = Town(village()), begun()
        town.happen("departure", 2)
        first, _ = town.close(book)
        town.happen("divorce", 1, named)
        town.happen("wedding", 1, 4)
        second, months = town.close(book, random.Random(1))
        divorce = drawn_month(10, "divorce", 2026, 1, 2)
        assert months[0] == divorce <= months[1]
        found = book.book()
        assert ends(found, 1) == [(divorce, "divorce"), (None, "")]
        assert ends(found, 2) == [(divorce, "divorce")]
        assert counted(found) == {}
        assert gives_back(found, [village(), first, second]) == 8 + 7 + 7
        digests.add(found.digest())
    assert len(digests) == 1
    # He comes back in the year of the divorce, and either one can tell it.
    lives = set()
    for person, named in ((1, 2), (1, None), (2, 1), (2, None)):
        for seed in range(3):
            town, book = Town(village()), begun()
            town.happen("departure", 2)
            first, _ = town.close(book)
            gone_and_back(town, 2, 1, None)
            town.happen("divorce", 1, 2)
            town.events[-1] = (2026, None, "divorce", person, named, None)
            second, months = town.close(book, random.Random(seed))
            found = book.book()
            assert ends(found, 1) == ends(found, 2)
            assert ends(found, 1) == [(months[1], "divorce")]
            assert counted(found) == {BACK: 1}
            assert gives_back(found, [first, second]) == 7 + 7
            lives.add(tuple(months))
    assert len(lives) == 1
    # Somebody who married this year has to say from whom.
    book = begun()
    book.add("arrival", 2025, 20)
    book.add("wedding", 2025, 20, 4)
    refused("OTHER_PERSON_WRONG", book.add, "divorce", 2025, 20)
    # In the year of the departure the last roster still has the link.
    book = begun()
    refused("OTHER_PERSON_WRONG", book.add, "divorce", 2025, 1)
    book.add("departure", 2025, 2)
    refused("WRONG_ORDER", book.add, "divorce", 2025, 1)


def test_two_divorces_of_the_same_two_in_the_year_of_a_return():
    # Number 2 comes back divorced, marries number 1 again, and the two part
    # once more. The divorce that names nobody is the first one.
    lives = set()
    for person in (1, 2):
        for couple in ((1, 2), (2, 1)):
            for seed in range(6):
                town, book = Town(village()), begun()
                town.happen("departure", 2)
                town.close(book)
                gone_and_back(town, 2, 1, None)
                town.happen("divorce", 1, 2)
                town.events[-1] = (2026, None, "divorce", person, None, None)
                town.happen("wedding", 1, 2)
                town.happen("divorce", *couple)
                roster, months = town.close(book, random.Random(seed))
                assert months == sorted(months)
                assert ends(book.book(), 1) == ends(book.book(), 2)
                assert ends(book.book(), 1) == [
                    *((months[1], "divorce"), (months[3], "divorce"))
                ]
                assert gives_back(book.book(), [roster]) == 7
                lives.add(tuple(months))
    assert len(lives) == 1


def test_two_partners_die_in_one_year():
    # Number 2 dies. His widow marries number 8, who departs and dies too.
    lives = set()
    for seed in range(12):
        town, book = Town(village()), begun()
        town.happen("death", 2, month=24_302)
        town.happen("wedding", 1, 8)
        town.happen("departure", 8)
        town.happen("partner_death", 1)
        roster, months = town.close(book, random.Random(seed))
        assert months == sorted(months)
        assert ends(book.book(), 1) == [
            *((24_302, "death"), (months[3], "death"))
        ]
        assert ends(book.book(), 8) == [(months[3], "death")]
        assert gives_back(book.book(), [village(), roster]) == 8 + 6
        lives.add(tuple(months))
    assert len(lives) == 1


def test_the_step_hears_of_nobody_whom_the_rosters_dont_know(monkeypatch):
    asked = []

    def step(before, after, events):
        asked.append(told(events, "kind", "person_id", "other_person_id"))
        return check_step(before, after, events)

    monkeypatch.setattr(lives_book, "check_step", step)
    # Number 2 left in 2025. The two rosters around the divorce of 2026 don't
    # say whose husband he was. The book does.
    for couple in ((1, 2), (2, 1)):
        town, book = Town(village()), begun()
        town.happen("departure", 2)
        town.close(book)
        town.happen("divorce", *couple)
        town.close(book)
        assert asked[-1] == [("divorce", 1, None)]
        names = ("kind", "person_id", "other_person_id")
        assert told(book.book().events, *names)[-1] == ("divorce", *couple)
    # He comes back in the year of the divorce: they had no link before it.
    town, book = Town(village()), begun()
    town.happen("departure", 2)
    town.close(book)
    gone_and_back(town, 2, 1, None)
    town.happen("divorce", 2, 1)
    town.close(book)
    assert asked[-1][1:] == [("divorce", 1, None)]
    # The two leave, one after the other. She comes back alone.
    for couple in ((1, 2), (2, 1)):
        town, book = Town(village()), begun()
        for person in (2, 1):
            town.happen("departure", person)
            town.close(book)
        divorced = {"marital_status": "divorced", "spouse_person_id": None}
        town.people[1] = Town(village()).people[1] | divorced | IMMIGRANT
        town.came.add(1)
        town.events.append((2027, None, "arrival", 1, None, None))
        town.events.append((2027, None, "divorce", *couple, None))
        town.close(book)
        assert asked[-1][1:] == [("divorce", 1, None)]
        assert ends(book.book(), 2)[0][1] == "divorce"
    # A couple of the last roster and one of this year keep their names.
    town, book = Town(village()), begun()
    for event in (("wedding", 4, 8), ("divorce", 8, 4), ("divorce", 2, 1)):
        town.happen(*event)
    town.close(book)
    assert set(asked[-1]) == {
        *(("wedding", 4, 8), ("divorce", 8, 4), ("divorce", 2, 1))
    }


def test_a_recovery_before_the_start():
    healed = {"di_recovery_year": 2015, "di_award_year": 2009}
    before = changed(village(), 8, **healed, di_award_age=59)
    town, book = Town(before), begun(before)
    town.happen("award", 8)
    town.happen("recovery", 7, month=24_300)
    first, months = town.close(book, random.Random(1))
    assert pd.isna(months[0])
    found = book.book()
    assert whom(found) == [(8, HEALED, 2024)]
    assert whom(book.book(2024)) == [(8, HEALED, 2024)]
    assert periods(found, 8) == []
    assert periods(found, 7) == [(*FIRST[:2], 24_300, "recovery")]
    assert found.events["kind"].tolist() == ["recovery"]
    assert gives_back(found, [before, first]) == 16
    # Somebody disabled for the second time at the start: the wait of the
    # award depends on the month of the recovery.
    again = begun(changed(village(), 7, di_recovery_year=2015))
    assert whom(again.book()) == [(7, HEALED, 2024)]
    assert periods(again.book(), 7) == []
    # The year of the start is before it, and the next one isn't.
    now = begun(changed(village(), 8, di_recovery_year=2024)).book()
    assert whom(now) == [(8, HEALED, 2024)]
    # What contradicts itself still stops the run.
    later = {"di_award_year": 2018, "di_award_age": 56}
    for wrong, named in (
        (changed(village(), 8, di_recovery_year=2025), {}),
        (before, {"awards": [(7, MARCH_2019), (8, at(2009, 3))]}),
        (changed(village(), 7, **healed | later), {}),
    ):
        refused("EVENT_DISAGREES", begun, wrong, **named)
    missing = changed(village(), 7, di_recovery_year=2015)
    refused("AWARD_MISSING", begun, missing, awards=[])


def test_a_baby_that_arrives_before_its_birth():
    # Somebody whose drawn months all come before December.
    def early(seed):
        asked = (("arrival", 20), ("arrival", 21), ("departure", 21))
        months = [drawn_month(seed, kind, 2025, who) for kind, who in asked]
        return max(months) < 24_311 and months[1] <= months[2]

    seed = next(seed for seed in range(99) if early(seed))
    town, book = Town(village()), begun(seed=seed)
    born = {"birth_year": 2025, "birth_month": 12}
    town.happen("arrival", 20, **born)
    town.happen("arrival", 21, **born)
    town.happen("departure", 21)
    town.happen("recovery", 7)
    first, _ = town.close(book, random.Random(3))
    found = book.book()
    assert whom(found) == [(20, UNBORN, 2025), (21, UNBORN, 2025)]
    assert found.events["kind"].tolist() == ["recovery"]
    # Number 21 left no December, and none of her months can be right.
    assert 21 not in found.people["person_id"].tolist()
    names = ("first_year", "arrival_month", "birth_month")
    assert told(of(found.people, 20), *names) == [(2025, None, 12)]
    assert gives_back(found, [village(), first]) == 8 + 9
    # Nobody is lost for the count of the population.
    kinds = [(flow.kind, flow.person_id) for flow in book.flow_events(2025)]
    arrived, left = (
        PopulationEventKind.SCHEDULED_ENTRY,
        PopulationEventKind.EMIGRATION,
    )
    assert kinds == [(arrived, 20), (arrived, 21), (left, 21)]


def test_a_baby_that_dies_after_its_birth_keeps_that_month():
    seed = next(
        seed
        for seed in range(99)
        if drawn_month(seed, "arrival", 2025, 20) < 24_305
    )
    town, book = Town(village()), begun(seed=seed)
    town.happen("arrival", 20, birth_year=2025, birth_month=6)
    town.happen("death", 20, None, 24_305)
    first, _ = town.close(book)
    names = ("arrival_month", "death_month")
    assert told(of(book.book().people, 20), *names) == [(None, 24_305)]
    assert gives_back(book.book(), [village(), first]) == 16
    # An arrival in the month of the birth is as it should be.
    month = drawn_month(seed, "arrival", 2025, 20)
    town, book = Town(village()), begun(seed=seed)
    town.happen("arrival", 20, birth_year=2025, birth_month=month % 12 + 1)
    town.close(book)
    assert counted(book.book()) == {}
    assert told(of(book.book().people, 20), *names) == [(month, None)]
    # A given month before the birth is somebody's mistake.
    book = begun(seed=seed)
    book.add("arrival", 2025, 20)
    book.add("death", 2025, 20, month=24_304)
    town = Town(village())
    town.happen("arrival", 20, birth_year=2025, birth_month=6)
    town.happen("death", 20)
    town.year += 1
    roster, gone = map(town.frame, (town.people.values(), town.newcomers))
    refused("EVENT_DISAGREES", book.close_year, roster, gone)


def test_weddings_whose_order_nobody_knows():
    def year(*fates, seed=1):
        town, book = Town(village()), begun()
        for spouse, fate in zip((7, 8), fates, strict=True):
            town.happen("wedding", 4, spouse)
            if fate == "divorce":
                town.happen("divorce", spouse, 4)
            elif fate == "death":
                town.happen("death", spouse)
            else:
                town.happen("departure", spouse)
                town.happen("partner_death", 4)
        return town, book, random.Random(seed)

    # The deaths have the months of a year without weddings.
    alone = [drawn_month(10, "death", 2025, spouse) for spouse in (7, 8)]
    town, book, draw = year("death", "death")
    first, months = town.close(book, draw)
    assert [pd.isna(month) for month in months] == [True, False] * 2
    assert months[1::2] == alone
    found = book.book()
    assert whom(found) == [(person, NO_ORDER, 2025) for person in (4, 7, 8)]
    assert set(found.marriages["person_id"]) == {1, 2}
    assert found.events["kind"].tolist() == ["death"] * 2
    assert gives_back(found, [village(), first]) == 8 + 6
    for fates in (
        *(("divorce", "divorce"), ("divorce", "death")),
        *(("departure", "divorce"), ("death", "departure")),
    ):
        for seed in range(3):
            town, book, draw = year(*fates, seed=seed)
            first, _ = town.close(book, draw)
            assert counted(book.book()) == {NO_ORDER: 3}
            assert gives_back(book.book(), [village(), first]) == 8 + len(
                first
            )


def test_one_known_month_of_two_weddings_is_not_enough():
    june, july = 24_305, 24_306
    for known in ((june, None), (None, june), (june, june), (june, july)):
        town, book = Town(village()), begun()
        for spouse, month in zip((7, 8), known, strict=True):
            town.happen("wedding", 4, spouse, month)
            town.happen("divorce", spouse, 4, month)
        first, months = town.close(book, random.Random(4))
        if known == (june, july):
            assert months == [june, june, july, july]
            assert counted(book.book()) == {}
        else:
            assert all(map(pd.isna, months))
            assert counted(book.book()) == {NO_ORDER: 3}
        assert gives_back(book.book(), [village(), first]) == 16
    # Number 5 had another marriage this year, with number 4. Its months are
    # known, but it's a wedding of the same people.
    for seed in range(3):
        town, book = Town(village()), begun()
        for couple, month in (
            *(((4, 5), 24_301), ((5, 8), 24_303)),
            ((8, 7), None),
        ):
            town.happen("wedding", *couple, month)
            town.happen("divorce", *couple, month)
        first, months = town.close(book, random.Random(seed))
        assert all(map(pd.isna, months))
        assert counted(book.book()) == {NO_ORDER: 4}
        assert gives_back(book.book(), [village(), first]) == 16


def test_the_last_wedding_after_two_in_an_unknown_order():
    for seed in range(4):
        town, book = Town(village()), begun()
        for spouse in (7, 8):
            town.happen("wedding", 4, spouse)
            town.happen("divorce", spouse, 4)
        # Nobody knows a first month for this one either.
        town.happen("wedding", 4, 5)
        town.happen("recovery", 7, None, 24_300)
        first, months = town.close(book, random.Random(seed))
        assert [pd.isna(month) for month in months] == [True] * 5 + [False]
        found = book.book()
        assert counted(found) == {NO_ORDER: 4}
        assert set(found.marriages["person_id"]) == {1, 2}
        assert gives_back(found, [village(), first]) == 16
        # A divorce ends it in 2026, and after that all is known again.
        town.happen("divorce", 4, 5, 24_316)
        town.happen("wedding", 5, 8, 24_317)
        second, _ = town.close(book, random.Random(seed))
        assert of(book.book().marriages, 5)["start_month"].tolist() == [24_317]
        assert gives_back(book.book(), [village(), first, second]) == 24
    # The roster has to know the marriage.
    book = begun()
    events = [
        *((2025, None, "wedding", 4, s, "drawn") for s in (7, 8, 5)),
        *((2025, None, "divorce", 4, s, "drawn") for s in (7, 8)),
    ]
    book.add_rows(rows("events", *events))
    wrong = changed(village(2025), 4, marital_status="divorced")
    refused("MARRIAGES_DISAGREE", book.close_year, wrong)


def test_an_award_without_a_month_left():
    # Benefits go on for two months, so after a recovery in September an
    # award can come in December, and after one in October not this year.
    for recovery, periods_of_7 in (
        (at(2025, 9), [(24_311, 24_311, None, "")]),
        (at(2025, 10), []),
    ):
        town, book = Town(village()), begun()
        town.happen("recovery", 7, None, recovery)
        town.happen("award", 7)
        town.happen("death", 2)
        first, _ = town.close(book, random.Random(1))
        found = book.book()
        ended = (*FIRST[:2], recovery, "recovery")
        assert periods(found, 7) == [ended, *periods_of_7]
        left = {} if periods_of_7 else {NO_MONTH: 1}
        assert counted(found) == left
        assert gives_back(found, [village(), first]) == 15
        # What follows from an award without a month has none either.
        town.happen("recovery", 7)
        second, months = town.close(book)
        assert pd.isna(months[0]) == (not periods_of_7)
        assert gives_back(book.book(), [village(), first, second]) == 22


def test_a_wedding_without_a_month_left():
    town, book = Town(village()), begun()
    # Two marriages of one person can't start in the same month.
    town.happen("wedding", 4, 8, 24_311)
    town.happen("divorce", 4, 8)
    town.happen("wedding", 4, 5)
    town.happen("death", 2)
    first, _ = town.close(book, random.Random(1))
    found = book.book()
    assert whom(found) == [(4, LATE, 2025), (5, LATE, 2025)]
    assert ends(found, 4) == [(24_311, "divorce")]
    assert ends(found, 5) == []
    assert gives_back(found, [village(), first]) == 15
    town.happen("divorce", 5, 4, 24_316)
    town.happen("wedding", 5, 8, 24_316)
    second, _ = town.close(book, random.Random(2))
    assert ends(book.book(), 5) == [(None, "")]
    assert gives_back(book.book(), [village(), first, second]) == 22
    # That marriage ends in the year, too. One after another the order of the
    # weddings is clear, and in a table it isn't.
    for fate in ("divorce", "death", "departure"):
        town, book = Town(village()), begun()
        town.happen("wedding", 4, 8, 24_311)
        town.happen("divorce", 4, 8)
        town.happen("wedding", 4, 5)
        if fate == "divorce":
            town.happen("divorce", 5, 4)
        else:
            town.happen(fate, 5)
        if fate == "departure":
            town.happen("partner_death", 4)
        for _, month, kind, person, other, _ in town.events:
            book.add(kind, 2025, person, other, month=month)
        other = begun()
        first, _ = town.close(other, random.Random(3))
        book.close_year(first)
        assert counted(book.book()) == {LATE: 2}
        assert counted(other.book()) == {NO_ORDER: 3}
        for one in (book, other):
            assert gives_back(one.book(), [first]) == len(first)


def test_a_newcomer_whose_marriage_without_a_month_has_ended():
    # Number 20 arrives and marries number 4 in December. After the divorce
    # the wedding with number 5 has no month. The marital status goes by that
    # marriage, which the book doesn't tell.
    for fate, person, other in (
        *(("death", 5, None), ("death", 20, None)),
        *(("divorce", 5, 20), ("departure", 20, None)),
    ):
        town, book = Town(village()), begun()
        town.happen("arrival", 20, None, 24_311)
        town.happen("wedding", 20, 4, 24_311)
        town.happen("divorce", 20, 4)
        town.happen("wedding", 20, 5)
        town.happen(fate, person, other)
        for _, month, kind, *people, _ in town.events:
            book.add(kind, 2025, *people, month=month)
        town.year += 1
        roster = town.frame(town.people.values())
        gone = town.frame(town.newcomers) if town.newcomers else None
        book.close_year(roster, gone)
        found = book.book()
        assert whom(found) == [(5, LATE, 2025), (20, LATE, 2025)]
        assert ends(found, 20) == [(24_311, "divorce")]
        assert gives_back(found, [roster]) == len(roster)
    # As long as it lasts, she's married to number 5.
    town, book = Town(village()), begun()
    town.happen("arrival", 20, None, 24_311)
    town.happen("wedding", 20, 4, 24_311)
    town.happen("divorce", 20, 4)
    town.happen("wedding", 20, 5)
    town.happen("departure", 20)
    for _, month, kind, *people, _ in town.events:
        book.add(kind, 2025, *people, month=month)
    town.year += 1
    roster, gone = map(town.frame, (town.people.values(), town.newcomers))
    unlinked = {"spouse_person_id": pd.NA, "no_link_reason": None}
    wrong = changed(gone, 20, marital_status="divorced", **unlinked)
    refused("MARRIAGES_DISAGREE", book.close_year, roster, wrong)
    book.close_year(roster, gone)


def test_a_newcomer_whose_spouse_leaves_and_dies():
    # Number 20 arrives and has a wedding with number 5, of which nobody knows
    # the month. Number 5 departs and dies, and number 20 can marry again.
    for again in (False, True):
        for by_table in (False, True):
            town, book = Town(village()), begun()
            town.happen("arrival", 20, None, 24_311)
            town.happen("wedding", 20, 4, 24_311)
            town.happen("divorce", 20, 4)
            town.happen("wedding", 20, 5)
            one_by_one = len(town.events)
            town.happen("departure", 5)
            town.happen("partner_death", 20)
            if by_table:
                kept = town.events[one_by_one:]
                last = rows("events", *((*e[:5], "drawn") for e in kept))
            if again:
                town.happen("wedding", 20, 8)
            for _, month, kind, *people, _ in town.events[:one_by_one]:
                book.add(kind, 2025, *people, month=month)
            if by_table:
                for order in ([1, 0], [0, 1]):
                    other = copy.deepcopy(book)
                    got = other.add_rows(last.iloc[order]).sort_index()
                    assert got["month"].isna().tolist() == [False, True]
                book = other
            else:
                assert book.add("departure", 2025, 5) is not None
                assert book.add("partner_death", 2025, 20) is None
            if again:
                assert book.add("wedding", 2025, 20, 8) is None
            town.year += 1
            roster = town.frame(town.people.values())
            book.close_year(roster)
            found = book.book()
            assert whom(found) == [
                (5, LATE, 2025),
                *([(8, LATE, 2025)] if again else []),
                (20, LATE, 2025),
            ]
            assert ends(found, 20)[0] == (24_311, "divorce")
            assert ends(found, 5) == []
            assert gives_back(found, [roster]) == len(roster) == 8


def test_a_spouse_who_leaves_after_a_wedding_without_a_month():
    def married():
        """Number 4 marries number 5 too late in 2025, and 5 departs."""
        town, book = Town(village()), begun()
        town.happen("wedding", 4, 8, 24_311)
        town.happen("divorce", 4, 8)
        town.happen("wedding", 4, 5)
        town.happen("departure", 5)
        return town, book

    late = [(4, LATE, 2025), (5, LATE, 2025)]
    for fate in ("divorce", "partner_death", "return"):
        town, book = married()
        first, _ = town.close(book)
        assert whom(book.book()) == late
        # In 2026 the book still knows whose spouse number 5 is.
        if fate == "divorce":
            town.happen("divorce", 4, 5)
        elif fate == "partner_death":
            town.happen("partner_death", 4)
        else:
            gone_and_back(town, 5, 4, None)
            town.people[5] |= {"marital_status": "married"}
            town.people[5] |= {"spouse_person_id": 4}
        second, months = town.close(book)
        assert at(2026, 1) <= months[0] <= at(2026, 12)
        found = book.book()
        back = [(5, BACK, 2026)] if fate == "return" else []
        assert whom(found) == sorted(late + back)
        assert ends(found, 4) == [(24_311, "divorce")]
        assert gives_back(found, [village(), first, second]) == 8 + 7 + 7
    # Nobody has two spouses at once.
    town, book = Town(village()), begun()
    for spouse in (7, 8):
        town.happen("wedding", 4, spouse)
        town.happen("divorce", spouse, 4)
    town.happen("wedding", 4, 5)
    town.happen("departure", 5)
    town.happen("arrival", 20, birth_year=1980)
    events = [(*event[:5], "drawn") for event in town.events]
    book.add_rows(rows("events", *events))
    town.happen("wedding", 4, 20)
    assert book.add("wedding", 2025, 4, 20) is None
    town.year += 1
    wrong = town.frame(town.people.values())
    refused("MARRIAGES_DISAGREE", book.close_year, wrong)
    town, book = married()
    for _, month, kind, *people, _ in town.events[:3]:
        book.add(kind, 2025, *people, month=month)
    # And nobody's partner dies while he's here.
    refused("MARRIAGES_DISAGREE", book.add, "partner_death", 2025, 4)
    book.add("wedding", 2025, 4, 7)
    book.add("departure", 2025, 5)
    town.happen("wedding", 4, 7)
    town.year += 1
    wrong = town.frame(town.people.values())
    refused("MARRIAGES_DISAGREE", book.close_year, wrong)


LATE_AND_WRONG = (("divorce", 4, 8), ("wedding", 4, 5), ("death", 99, None))


def test_a_wedding_after_one_without_a_month():
    # Number 4 marries number 5 after a wedding in December, and dies. Then
    # number 5 marries number 7, and that can't have been before December.
    town, book = Town(village()), begun()
    town.happen("wedding", 4, 8, 24_311)
    town.happen("divorce", 4, 8)
    town.happen("wedding", 4, 5)
    town.happen("death", 4)
    town.happen("wedding", 5, 7)
    first, months = town.close(book, random.Random(1))
    assert [None if pd.isna(month) else month for month in months] == [
        *(24_311, 24_311, None, 24_311, None)
    ]
    found = book.book()
    assert whom(found) == [(person, LATE, 2025) for person in (4, 5, 7)]
    assert ends(found, 5) == ends(found, 7) == []
    assert gives_back(found, [village(), first]) == 8 + 7
    # In 2026 all is known again.
    town.happen("divorce", 5, 7, 24_316)
    town.happen("wedding", 7, 8, 24_317)
    second, _ = town.close(book, random.Random(2))
    assert of(book.book().marriages, 7)["start_month"].tolist() == [24_317]
    assert gives_back(book.book(), [village(), first, second]) == 8 + 7 + 7
    # The same after a divorce, one by one, and with a month that's given.
    book = begun()
    book.add("wedding", 2025, 4, 8, month=24_311)
    book.add("divorce", 2025, 4, 8)
    for kind, *people in (
        *(("wedding", 4, 5), ("divorce", 4, 5), ("wedding", 5, 7)),
        *(("divorce", 7, 5), ("wedding", 7, 8)),
    ):
        assert book.add(kind, 2025, *people) is None
    assert book.add("wedding", 2025, 5, 4, month=24_311) is None
    # A wedding of two others has its month.
    for person in (20, 21):
        book.add("arrival", 2025, person, month=24_302)
    assert book.add("wedding", 2025, 20, 21) is not None
    # A table that's refused leaves nothing of this behind.
    book = begun()
    events = [
        (2025, 24_311, "wedding", 4, 8, "given"),
        *((2025, None, *event, "drawn") for event in LATE_AND_WRONG),
    ]
    refused("UNKNOWN_PERSON", book.add_rows, rows("events", *events))
    assert book.add("wedding", 2025, 5, 7) is not None


def test_a_rule_touches_only_whom_it_touched():
    # Nobody knows the order of number 4's weddings in 2025. In 2026 there's
    # no month left for the one with number 5, and that's another rule.
    for couple in ((4, 5), (5, 4)):
        town, book = Town(village()), begun()
        for spouse in (7, 8):
            town.happen("wedding", 4, spouse)
            town.happen("divorce", spouse, 4)
        town.close(book)
        town.happen("wedding", 4, 8, 24_323)
        town.happen("divorce", 4, 8)
        town.happen("wedding", *couple)
        town.happen("divorce", *couple)
        for _, month, kind, *people, _ in town.events:
            book.add(kind, 2026, *people, month=month)
        town.events = []
        town.close(book)
        assert whom(book.book()) == [
            *((4, LATE, 2026), (4, NO_ORDER, 2025), (5, LATE, 2026)),
            *((7, NO_ORDER, 2025), (8, NO_ORDER, 2025)),
        ]


#: The row of somebody who comes back says so.
IMMIGRANT = {"entry_kind": "immigrant_cohort"}


def gone_and_back(town, person, spouse, month):
    """Somebody who left comes back to the spouse, as he was."""
    cells = Town(village()).people[person]
    town.people[person] = cells | IMMIGRANT
    town.came.add(person)
    town.people[spouse] |= {"spouse_person_id": person}
    town.people[spouse] |= {"no_link_reason": None}
    town.events.append((town.year + 1, month, "arrival", person, None, None))


def test_a_return_after_a_departure():
    town, book = Town(village()), begun()
    town.happen("departure", 2, month=24_303)
    first, _ = town.close(book)
    gone_and_back(town, 2, 1, 24_320)
    town.happen("death", 8)
    second, _ = town.close(book, random.Random(1))
    found = book.book()
    assert whom(found) == [(2, BACK, 2026)]
    assert counted(book.book(2025)) == {}
    names = ("arrival_month", "departure_month", "death_month")
    # The row of people has room for one departure and no return.
    assert told(of(found.people, 2), *names) == [(None, 24_303, None)]
    assert ends(found, 1) == [(None, "")]
    assert gives_back(found, [village(), first, second]) == 8 + 7 + 6
    # The departure of 2025 isn't among the flows of 2026.
    flow, death = book.flow_events(2026)
    assert (flow.person_id, flow.weight) == (2, 1234.56)
    assert death.person_id == 8
    assert flow.kind == PopulationEventKind.SCHEDULED_ENTRY
    # He dies in May 2027, and his widow's marriage ends.
    town.happen("death", 2, None, 24_328)
    third, _ = town.close(book)
    found = book.book()
    assert ends(found, 1) == ends(found, 2) == [(24_328, "death")]
    assert told(of(found.people, 2), *names) == [(None, 24_303, 24_328)]
    assert gives_back(found, [village(), first, second, third]) == 21 + 6
    # Nobody comes back from the dead.
    refused("EVENT_TWICE", book.add, "arrival", 2028, 2)


def test_a_widower_returns():
    town, book = Town(village()), begun()
    town.happen("departure", 2, month=24_303)
    rosters = [village(), town.close(book)[0]]
    town.happen("death", 1)
    rosters.append(town.close(book)[0])
    widowed = {"marital_status": "widowed", "widowhood_year": 2026}
    town.people[2] = Town(village()).people[2] | widowed | IMMIGRANT
    town.part(2)
    town.came.add(2)
    town.events.append((2027, None, "arrival", 2, None, None))
    rosters.append(town.close(book)[0])
    found = book.book()
    assert counted(found) == {BACK: 1}
    assert ends(found, 1) == ends(found, 2)
    assert ends(found, 2)[0][1] == "death"
    assert gives_back(found, rosters) == 8 + 7 + 6 + 6


@pytest.mark.parametrize("person", [2, 5])
def test_another_plan_after_a_return(person):
    # Number 2 had a plan before he left, and number 5 had none.
    town, book = Town(village()), begun()
    town.happen("departure", person)
    rosters = [village(), town.close(book)[0]]
    cells = Town(village()).people[person]
    if person == 2:
        gone_and_back(town, 2, 1, None)
        town.people[2] |= {"claim_age_months": 745}
    else:
        plan = {"claim_plan": "drawn", "claim_age_months": 800}
        town.people[5] = cells | plan | IMMIGRANT | {"claim_at_fra": False}
        town.came.add(5)
        town.events.append((2026, None, "arrival", 5, None, None))
    rosters.append(town.close(book)[0])
    found = book.book()
    changed_plans = {OTHER_PLAN: 1} if person == 2 else {}
    assert counted(found) == {BACK: 1} | changed_plans
    assert gives_back(found, rosters) == 8 + 7 + 7


def test_the_first_departure_of_two_counts():
    town, book = Town(village()), begun()
    town.happen("departure", 2, month=24_303)
    rosters = [village(), town.close(book)[0]]
    gone_and_back(town, 2, 1, 24_320)
    rosters.append(town.close(book)[0])
    town.happen("departure", 2, month=24_330)
    rosters.append(town.close(book)[0])
    found = book.book()
    names = ("arrival_month", "departure_month")
    assert told(of(found.people, 2), *names) == [(None, 24_303)]
    assert counted(found) == {BACK: 1}
    assert gives_back(found, rosters) == 8 + 7 + 7 + 7
    # In his own events all three months stand.
    assert of(found.events, 2)["month"].tolist() == [24_303, 24_320, 24_330]


def test_a_return_that_cannot_be():
    def gone():
        town, book = Town(village()), begun()
        town.happen("departure", 2, month=24_303)
        town.close(book)
        return town, book

    town, book = gone()
    refused("EVENT_TWICE", book.add, "birth", 2026, 2, 5)
    book.add("arrival", 2026, 2)
    refused("EVENT_TWICE", book.add, "arrival", 2026, 2)
    book.add("departure", 2026, 2)
    refused("EVENT_TWICE", book.add, "arrival", 2026, 2)
    # The one who comes back is the one who left.
    town, book = gone()
    book.add("arrival", 2026, 2)
    gone_and_back(town, 2, 1, None)
    town.year += 1
    good = town.frame(town.people.values())
    for cells in ({"weight": 1.0}, {"sex": "female"}, {"birth_day": 3}):
        wrong = changed(good, 2, **cells)
        message = refused("FIXED_FACT_CHANGED", book.close_year, wrong)
        assert "1 row(s)" in message
    book.close_year(good)


def test_a_plan_that_changes_is_named_and_the_last_one_counts():
    town, book = Town(village()), begun()
    rosters = [village(), town.close(book)[0]]
    town.people[1] |= {"claim_age_months": 793}
    town.people[5] |= {"claim_plan": "drawn", "claim_age_months": 800}
    town.people[5] |= {"claim_at_fra": True}
    rosters.append(town.close(book)[0])
    found = book.book()
    # Number 5 had no plan before, so hers didn't change.
    assert whom(found) == [(1, OTHER_PLAN, 2026)]
    assert of(found.people, 1)["claim_age_months"].tolist() == [793]
    assert gives_back(found, rosters) == 24
    early = book.book(2025)
    assert counted(early) == {}
    assert of(early.people, 1)["claim_age_months"].tolist() == [792]
    wrong = changed(rosters[-1], 1, claim_age_months=792)
    assert "plan" in refused("BOOK_DISAGREES", gives_back, found, [wrong])


def test_only_the_refused_part_goes_uncompared():
    town, book = Town(village()), begun()
    town.happen("divorce", 3)
    roster, _ = town.close(book)
    found = book.book()
    for name, cell in (
        *(("weight", 1.0), ("household_id", 9), ("di_entitled", True)),
        *(("earnings", 1.0), ("claim_age_months", 793)),
    ):
        wrong = changed(roster, 3, **{name: cell})
        refused("BOOK_DISAGREES", gives_back, found, [wrong])
    married = {"marital_status": "married", "no_link_reason": "separated"}
    assert gives_back(found, [changed(roster, 3, **married)]) == 8
    # With two rules for one part the earlier year counts.
    later = found.refused.assign(rule=NO_WEDDING, year=2026)
    both = pd.concat([found.refused, later])
    for table in (both, both[::-1]):
        assert gives_back(replace(found, refused=table), [roster]) == 8
    # Before the divorce the book knew him.
    before = {"marital_status": "divorced", "no_link_reason": None}
    wrong = changed(village(), 3, **before)
    refused("BOOK_DISAGREES", gives_back, found, [wrong])


def test_the_table_of_the_refused():
    town, book = Town(village()), begun()
    town.happen("divorce", 3)
    town.close(book)
    found = book.book()
    tables = {name: getattr(found, name) for name in BOOKS}
    made = partial(Book, **tables, known_through=found.known_through)
    good = found.refused
    assert made(refused=good).digest() == found.digest()
    assert made().refusals() == dict.fromkeys(lives_book.REFUSALS, 0)
    assert made().digest() != found.digest()
    assert made(refused=good.assign(year=2024)).digest() != found.digest()
    for code, wrong in (
        ("BAD_WORD", good.assign(rule="no_such_rule")),
        ("WRONG_COLUMNS", good.drop(columns="year")),
        ("WRONG_COLUMNS", good.astype({"person_id": float})),
        ("REPEATED_KEY", pd.concat([good, good])),
    ):
        refused(code, made, refused=wrong)
    kept = made(refused=good)
    good.loc[0, "person_id"] = 5
    assert whom(kept) == [(3, NO_ROW, 2025)]


# What a sweep for the faults of other modules found


def test_a_word_is_text_and_stands_alone():
    # "death|2025" without a year would be the text of "death" with one.
    for kind in (" ", "", "\t", "death|2025", None, pd.NA, 7):
        refused("BAD_WORD", word, 10, kind, 1)
    for kind in (pd.NA, float("nan"), 7):
        refused("BAD_WORD", drawn_month, 10, kind, 2025, 1)
        refused("BAD_WORD", begun().add, kind, 2025, 2)
    refused("BAD_WORD", begun().add, "death", 2025, 2, source=pd.NA)


@pytest.mark.parametrize("wrong", [None, "people", [1]])
def test_what_is_no_table_is_refused_by_name(wrong):
    book = begun()
    lives = book.book()
    tables = {name: getattr(lives, name) for name in BOOKS}
    start = {
        **{"groups": STAGE_1, "marriages": empty_rows("marriages")},
        **{"awards": empty_rows("awards"), "seed": 10},
        "past_pay": empty_rows("past_pay"),
    }
    for call in (
        partial(book.add_rows, wrong),
        partial(book.close_year, wrong),
        partial(EventBook().start, wrong, **start),
        partial(EventBook().start, village(), **(start | {"awards": wrong})),
        partial(gives_back, lives, [wrong]),
        partial(gives_back, wrong, [village()]),
        partial(events_from_2024, wrong, village(2025)),
        partial(events_from_2024, village(), wrong),
        partial(Book, **(tables | {"pay": wrong}), known_through=24_299),
    ):
        refused("WRONG_TYPE", call)
    if wrong is not None:
        refused("WRONG_TYPE", book.close_year, village(2025), wrong)
        table = partial(Book, **tables, known_through=24_299)
        refused("WRONG_TYPE", table, refused=wrong)


def test_one_roster_is_no_list_of_rosters():
    for wrong in (village(), None, 7, "rosters"):
        refused("WRONG_TYPE", gives_back, begun().book(), wrong)
    for wrong in (None, "core", 7):
        refused("WRONG_TYPE", begun, groups=wrong)


def test_a_disability_of_the_projection_ends_for_a_reason():
    before, after = before_and_after()
    over = changed(after, 7, di_entitled=False)
    message = refused("UNEXPECTED_CHANGE", events_from_2024, before, over)
    assert "the end of a disability" in message
    never = changed(after, 4, marital_status="never_married")
    message = refused("UNEXPECTED_CHANGE", events_from_2024, before, never)
    assert "never married again" in message


def test_everybody_can_leave():
    one = village()[village()["person_id"] == 5]
    town, book = Town(one), begun(one, marriages=[], awards=[], pay=[])
    town.happen("death", 5)
    first, _ = town.close(book)
    second, _ = town.close(book)
    assert len(first) == len(second) == 0
    rosters = {2024: one, 2025: first, 2026: second}
    assert gives_back(book.book(), rosters) == 1
    assert book.book().known_through == at(2026, 12)


def test_an_event_says_its_year():
    # None isn't the open year, and it isn't the last closed one either.
    for year in (None, pd.NA, float("nan"), 2025.0, "2025", True):
        refused("NOT_A_WHOLE_NUMBER", begun().add, "death", year, 2)
        refused("NOT_A_WHOLE_NUMBER", begun().flow_events, year)


@pytest.mark.parametrize("fate", ["death", "departure"])
def test_a_couple_that_arrives_and_one_of_them_leaves(fate):
    # Numbers 20 and 21 arrive married, and one or both leave in that year.
    # Nobody knows when they married, so the book says that it doesn't.
    for gone in ((20,), (21, 20)):
        town, book = Town(village()), begun()
        for one, two in ((20, 21), (21, 20)):
            cells = {"marital_status": "married", "spouse_person_id": two}
            town.happen("arrival", one, **cells)
        for person in gone:
            town.happen(fate, person)
            # The cells of whoever left are from before that.
            left = town.newcomers[-1]
            left |= {"marital_status": "married", "no_link_reason": None}
            left |= {"widowhood_year": None, "late_spouse_person_id": None}
            left |= {"spouse_person_id": 41 - person}
        first, _ = town.close(book, random.Random(1))
        found = book.book()
        assert whom(found) == [(p, NO_WEDDING, 2025) for p in (20, 21)]
        assert set(found.marriages["person_id"]) == {1, 2}
        assert gives_back(found, [village(), first]) == 8 + len(first)
        if len(gone) == 1:
            if fate == "departure":
                town.happen("partner_death", 21)
            town.happen("wedding", 21, 4)
            second, months = town.close(book, random.Random(1))
            assert ends(book.book(), 21) == [(None, "")]
            assert gives_back(book.book(), [second]) == 9
    # Nobody is married to somebody whom nobody knows.
    town, book = Town(village()), begun()
    town.happen("arrival", 20, marital_status="married", spouse_person_id=77)
    left = town.people.pop(20)
    book.add("arrival", 2025, 20)
    book.add(fate, 2025, 20)
    town.year += 1
    roster, cells = town.frame(town.people.values()), town.frame([left])
    refused("MARRIAGES_DISAGREE", book.close_year, roster, cells)


def test_a_newcomers_marital_status_after_an_unknown_marriage():
    # Number 20's partner has no row, dies or is divorced this year.
    widowed = {"marital_status": "widowed", "widowhood_year": 2025}
    divorced = {"marital_status": "divorced", "widowhood_year": pd.NA}
    for kind, right in (("partner_death", widowed), ("divorce", divorced)):
        town, book = Town(village()), begun()
        town.happen("arrival", 20)
        town.happen(kind, 20)
        events = [(*event[:5], "drawn") for event in town.events]
        book.add_rows(rows("events", *events))
        town.year += 1
        good = town.frame(town.people.values())
        never = {"marital_status": "never_married", "widowhood_year": pd.NA}
        for wrong in (never, widowed, divorced):
            if wrong != right:
                wrong = changed(good, 20, **wrong)
                refused("MARRIAGES_DISAGREE", book.close_year, wrong)
        book.close_year(good)
        assert gives_back(book.book(), [good]) == 9


def test_nobody_returns_who_died_abroad():
    # Number 2 leaves in 2025, and his widow's roster says that he's dead.
    town, book = Town(village()), begun()
    town.happen("departure", 2)
    town.close(book)
    once = copy.deepcopy(book)
    once.add("partner_death", 2026, 1)
    refused("EVENT_TWICE", once.add, "arrival", 2026, 2)
    town.happen("partner_death", 1)
    town.close(book)
    refused("EVENT_TWICE", book.add, "arrival", 2027, 2)
    # Whoever was divorced before can come back after a later partner's death.
    town, book = Town(village()), begun()
    town.happen("departure", 2)
    town.close(book)
    town.happen("divorce", 1, 2, 24_316)
    town.happen("wedding", 1, 8, 24_316)
    town.happen("departure", 8, None, 24_316)
    town.happen("partner_death", 1, None, 24_316)
    town.close(book, random.Random(1))
    refused("EVENT_TWICE", copy.deepcopy(book).add, "arrival", 2027, 8)
    assert book.add("arrival", 2027, 2) is not None


def test_no_later_award_after_one_without_a_month():
    town, book = Town(village()), begun()
    for events in (
        (("recovery", 7, None, at(2025, 10)), ("award", 7)),
        (("recovery", 7),),
        (("award", 7),),
    ):
        for event in events:
            town.happen(*event)
        _, months = town.close(book, random.Random(1))
        assert pd.isna(months[-1])
    ended = (*FIRST[:2], at(2025, 10), "recovery")
    assert periods(book.book(), 7) == [ended]
    assert whom(book.book()) == [(7, NO_MONTH, 2025)]
