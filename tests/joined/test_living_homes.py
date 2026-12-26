"""A home for everybody on each 31 December, in a made-up town."""

from __future__ import annotations

import hashlib
import io
import random
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
from itertools import permutations

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.engine.loop import MaritalStepResult, PeriodContext
from populace_dynamics.joined.lives_book import EventBook
from populace_dynamics.joined.living_homes import (
    HOME_NUMBER_STEP,
    HomeRules,
    LivingHomes,
    census_families,
    changed_since,
)
from populace_dynamics.joined.run_calendar import JoinedRunError
from populace_dynamics.joined.yearly_table import (
    STAGE_1,
    check_rows,
    check_year,
    empty_rows,
)
from tests.joined.test_lives_book import Town, close, couple_rows, told
from tests.joined.test_yearly_table import refused, rows

TYPES = {
    **{"person_id": "int64", "year": "int64", "birth_year": "int64"},
    **{"age": "int64", "sex": "object", "marital_status": "object"},
    **{"spouse_person_id": "Int64", "parent_person_id": "Int64"},
    **{"second_parent_person_id": "Int64", "household_id": "int64"},
}
F, M = "female", "male"


@dataclass(frozen=True)
class MadeUp:
    """Where the rules of these tests come from."""

    text: str = "made up for these tests"


def nobody_leaves(people, year):
    return np.zeros(len(people))


MADE_UP = MadeUp()


def rules(leaving=nobody_leaves, foster_ages=(30, 59), source=MADE_UP):
    return HomeRules(leaving, foster_ages, source)


def new_home(year, person):
    return year * 10_000_000_000 + person


ALONE = (None, None, None)  # No spouse, and no known parent.
# Id, sex, birth year, home, spouse, parent and second parent.
TOWN = [
    (1, F, 1990, 1, None, None, None),
    (2, M, 2019, 1, None, 1, None),
    (5, M, 1988, 2, None, None, None),
    (6, F, 2017, 2, None, 5, None),
    (14, F, 1950, 2, None, None, None),
    (3, F, 1960, 3, 4, None, None),
    (4, M, 1958, 3, 3, None, None),
    (7, M, 2001, 3, None, 3, 4),
    (9, F, 1970, 4, None, None, None),
    (8, F, 2002, 4, None, 9, None),
    (11, F, 1985, 5, 12, None, None),
    (12, M, 1984, 5, 11, None, None),
    (10, F, 2015, 5, None, 11, 12),
    (13, M, 2004, 6, None, 11, 12),
    (16, F, 1994, 7, 17, None, None),
    (17, M, 1992, 7, 16, None, None),
]
NAMES = ("person_id", "sex", "birth_year", "household_id", "spouse_person_id")
NAMES += ("parent_person_id", "second_parent_person_id")


def frame_of(people, year):
    """The rows of some people, given as dictionaries, in ``year``."""
    out = pd.DataFrame(list(people), columns=list(TYPES), dtype="object")
    out["year"] = year
    out["age"] = year - out["birth_year"]
    return out.astype(TYPES)


class Years:
    """A town whose homes the step gives out, and its two tables."""

    def __init__(self, cells=TOWN, year=2025, seed=10, draw=0, **named):
        self.people = {
            one[0]: {
                **dict(zip(NAMES, one, strict=True)),
                "marital_status": (
                    "never_married" if one[4] is None else "married"
                ),
            }
            for one in cells
        }
        self.year, self.draw, self.log = year, draw, {}
        self.step = LivingHomes(rules(**named), seed, self.log)
        self.frames = [self.frame()]
        self.events = [empty_rows("events")]

    def frame(self):
        return frame_of(self.people.values(), self.year)

    def happen(self, kind, person, other=None, *cells):
        people = self.people
        if kind == "birth":
            home = people[other]["household_id"]
            new = (person, F, self.year, home, None, other, *cells)
            new = dict(zip(NAMES, new, strict=False))
            people[person] = new | {"marital_status": "never_married"}
        elif kind == "arrival":
            new = dict(zip(NAMES, (person, *cells), strict=True))
            people[person] = new | {"marital_status": "never_married"}
        elif kind == "wedding":
            for one, two in ((person, other), (other, person)):
                people[one] |= {"marital_status": "married"}
                people[one] |= {"spouse_person_id": two}
        elif kind == "divorce":
            for one, two in ((person, other), (other, person)):
                if people[one]["spouse_person_id"] in (two, None):
                    people[one] |= {"marital_status": "divorced"}
                    people[one] |= {"spouse_person_id": None}
        else:
            spouse = people.pop(person)["spouse_person_id"]
            if spouse is not None:
                people[spouse] |= {"marital_status": "widowed"}
                people[spouse] |= {"spouse_person_id": None}

    def go(self, *events, year=None):
        """The next year with its events; gives each person's home."""
        self.year = year or self.year + 1
        for event in events:
            self.happen(*event)
        got = [(self.year, None, *(*e, None)[:3], "given") for e in events]
        self.events.append(rows("events", *got))
        before = self.frame()
        out = called(self.step, before, self.events[-1], draw=self.draw)
        homes = home_of(out)
        for person, home in homes.items():
            self.people[person]["household_id"] = home
        self.frames.append(out)
        return homes

    def tables(self):
        """The tables "homes" and "events" of the years so far."""
        homes = pd.concat(self.frames)[["person_id", "year", "household_id"]]
        return homes, pd.concat(self.events, ignore_index=True)


def called(step, frame, events=None, *, year=None, draw=0):
    """The step's answer for a frame and the marriage step's events."""
    year = int(frame["year"].iloc[0]) if year is None else year
    events = empty_rows("events") if events is None else events
    context = PeriodContext(1, year, draw, {})
    marital = MaritalStepResult(pd.DataFrame(), pd.DataFrame(), panel=events)
    return step(frame, context, marital, None)


def home_of(frame):
    ids, homes = frame["person_id"].tolist(), frame["household_id"].tolist()
    return dict(zip(ids, homes, strict=True))


def moved(before, after):
    """Whose home changed, and the new one."""
    return {p: h for p, h in after.items() if before.get(p, h) != h}


FIRST_YEAR = (
    *(("wedding", 1, 5), ("wedding", 7, 8)),
    *(("death", 11), ("death", 12)),
)


def in_2026():
    town = Years()
    town.go(*FIRST_YEAR)
    return town


def in_2034():
    """The town after its second divorce."""
    town = in_2026()
    town.go(("birth", 15, 1, 5), ("birth", 18, 16, 17))
    for _ in range(2028, 2030):
        town.go()
    town.go(("divorce", 7, 8))
    for _ in range(2031, 2034):
        town.go()
    town.go(("divorce", 1, 5))
    return town


# The town through its years


def test_the_town_in_2026():
    town = Years()
    before = home_of(town.frame())
    after = town.go(*FIRST_YEAR)
    both = 20_260_000_000_007
    assert moved(before, after) == {5: 1, 6: 1, 7: both, 8: both, 10: 6}
    assert after[14] == 2 and after[2] == 1


def test_births_and_divorces_until_2034():
    town = in_2026()
    before = home_of(town.frame())
    after = town.go(("birth", 15, 1, 5), ("birth", 18, 16, 17))
    assert moved(before, after) == {}
    assert (after[15], after[18]) == (1, 7)
    assert town.go() == town.go() == after

    later = town.go(("divorce", 7, 8))
    assert moved(after, later) == {8: 20_300_000_000_008}
    for _ in range(2031, 2034):
        assert town.go() == later
    after = town.go(("divorce", 1, 5))
    his = 20_340_000_000_005
    assert moved(later, after) == {5: his, 6: his}
    assert after[2] == after[15] == after[1] == 1


def test_a_child_of_two_who_part_goes_with_the_first_parent():
    town = in_2026()
    # Number 5 is the first parent of 15 here, and its mother the second.
    town.go(("birth", 15, 1, 5))
    town.people[15] |= {"parent_person_id": 5, "second_parent_person_id": 1}
    after = town.go(("divorce", 1, 5), year=2034)
    assert after[15] == after[5] == new_home(2034, 5)
    assert after[1] == after[2] == 1


def test_a_mother_dies_and_leaves_two_children():
    town = in_2034()
    before = home_of(town.frame())
    after = town.go(("death", 1))
    # 15 goes to the father. 2 is 16, and nobody shares a parent of 18.
    assert moved(before, after) == {15: 20_340_000_000_005, 2: 7}
    assert told(town.log[2035], "person_id", "reason") == [
        (2, "child_alone"),
        (15, "child_alone"),
    ]


def test_leaving_the_parents_by_chance():
    def from_22_on(people, year):
        return np.where(people["age"] >= 22, 1.0, 0.0)

    town = in_2034()
    town.step = LivingHomes(rules(from_22_on), 10, town.log)
    before = home_of(town.frame())
    for _ in range(2035, 2039):
        assert town.go() == before
    after = town.go()
    # Number 10 is 24, but lives with her brother.
    assert moved(before, after) == {6: 20_390_000_000_006}
    assert told(town.log[2039], "person_id", "reason") == [
        (6, "left_the_parents")
    ]


def test_a_foster_home_by_lot():
    town = Years([one for one in TOWN if one[0] != 13])
    text = "joined_run|10|foster home|2026|10"
    number = hashlib.sha256(text.encode()).digest()[:8]
    assert int.from_bytes(number, "big") % 2 == 1  # Of the homes 1 and 7.
    assert town.go(*FIRST_YEAR)[10] == 7


def test_a_girl_and_her_baby_each_left_alone():
    town = Years(
        [
            (30, F, 2010, 12, None, 40, None),
            (31, F, 2025, 11, None, 30, None),
            (40, F, 1975, 12, None, None, None),
            (41, F, 1975, 11, None, None, None),
            (50, F, 1990, 7, 51, None, None),
            (51, M, 1990, 7, 50, None, None),
        ]
    )
    after = town.go(("death", 40), ("death", 41))
    assert after[30] == after[31] == 7


def with_a_mother(whose):
    """1 and 5, and the mother, 20, of one of them."""
    parent = {1: None, 5: None, whose: 20}
    return [
        (1, F, 1999, 1, None, parent[1], None),
        (5, M, 1998, 2, None, parent[5], None),
        (20, F, 1970, whose if whose == 1 else 2, None, None, None),
    ]


def test_whoever_lives_with_a_parent_moves():
    after = Years(with_a_mother(1)).go(("wedding", 1, 5))
    assert after == {1: 2, 5: 2, 20: 1}
    after = Years(with_a_mother(5)).go(("wedding", 1, 5))
    assert after == {1: 1, 5: 1, 20: 2}


@pytest.mark.parametrize(("whose", "goes"), [(1, 5), (5, 1)])
def test_after_a_divorce_the_parents_child_stays(whose, goes):
    parent = {1: None, 5: None, whose: 20}
    town = Years(
        [
            (1, F, 1999, 1, 5, parent[1], None),
            (5, M, 1998, 1, 1, parent[5], None),
            (20, F, 1970, 1, None, None, None),
        ]
    )
    after = town.go(("divorce", 1, 5))
    assert moved(dict.fromkeys((1, 5, 20), 1), after) == {
        goes: new_home(2026, goes)
    }


def test_after_a_divorce_in_the_home_of_both_mothers():
    cells = [
        (1, F, 1999, 1, 5, 20, None),
        (5, M, 1998, 1, 1, 21, None),
        (20, F, 1970, 1, *ALONE),
        (21, F, 1970, 1, *ALONE),
    ]
    after = Years(cells).go(("divorce", 1, 5))
    assert after == {1: 1, 5: new_home(2026, 5), 20: 1, 21: 1}


def test_two_in_one_home_marry():
    cells = [(1, F, 1990, 8, *ALONE), (2, M, 1990, 8, *ALONE)]
    town = Years(cells)
    assert town.go(("wedding", 1, 2)) == {1: 8, 2: 8}
    assert len(town.log[2026]) == 0


def test_a_new_number_needs_no_memory():
    town = Years()
    town.people[9]["household_id"] = town.people[8]["household_id"] = 9
    town.go(("wedding", 8, 13))
    town.go(("death", 9))
    after = town.go(("divorce", 16, 17))
    assert after[17] == 20_280_000_000_017
    assert HOME_NUMBER_STEP == 10_000_000_000


def test_the_moves_of_a_year():
    log = in_2026().log
    assert log.keys() == {2026}
    both = new_home(2026, 7)
    assert told(log[2026], *log[2026]) == [
        (5, 2, 1, "wedding"),
        (6, 2, 1, "with_a_parent"),
        (7, 3, both, "wedding"),
        (8, 4, both, "wedding"),
        (10, 5, 6, "child_alone"),
    ]
    assert log[2026].dtypes.astype(str).to_dict() == {
        "person_id": "int64",
        "old_household_id": "int64",
        "household_id": "int64",
        "reason": "object",
    }
    town = in_2034()
    assert town.log[2030]["reason"].tolist() == ["divorce"]
    assert town.log[2034]["reason"].tolist() == ["divorce", "with_a_parent"]


# Other cases


def test_a_baby_follows_its_mother_who_follows_hers():
    cells = [
        (1, F, 1985, 1, None, None, None),
        (3, F, 2010, 1, None, 1, None),
        # The baby has a lower number than its mother.
        (2, F, 2025, 1, None, 3, None),
        (9, M, 1960, 1, None, None, None),
        (4, M, 1980, 4, None, 8, None),
        (8, M, 1950, 4, None, None, None),
        (20, F, 1950, 1, None, None, None),
    ]
    town = Years(cells)
    town.people[1]["parent_person_id"] = 20
    after = town.go(("wedding", 1, 4))
    both = new_home(2026, 1)
    assert after == {1: both, 2: both, 3: both, 4: both, 8: 4, 9: 1, 20: 1}


def test_the_mothers_home_is_the_newborns():
    # She has a baby, marries and moves in one year.
    town = Years([(1, M, 1990, 1, *ALONE), (2, F, 1990, 2, *ALONE)])
    after = town.go(("birth", 3, 2), ("wedding", 1, 2))
    assert after == {1: 1, 2: 1, 3: 1}
    assert told(town.log[2026], *town.log[2026]) == [
        (2, 2, 1, "wedding"),
        (3, 2, 1, "with_a_parent"),
    ]


def test_a_married_person_of_17_is_no_child():
    cells = [
        (1, F, 2009, 1, 2, 13, None),
        (2, M, 2009, 1, 1, None, None),
        (13, F, 1980, 1, *ALONE),
        (4, M, 1975, 4, *ALONE),
    ]
    # The mother marries and moves; the couple stays, and needs no adult.
    after = Years(cells).go(("wedding", 13, 4))
    assert after == {1: 1, 2: 1, 13: 4, 4: 4}


def test_a_married_person_whose_spouse_has_no_row():
    cells = [
        (1, F, 2009, 1, *ALONE),
        (2, F, 2025, 1, None, 1, None),
        (3, M, 2000, 3, None, 4, None),
        (4, F, 1970, 3, *ALONE),
    ]
    town = leaver(1.0, seen := [], cells=cells)
    for person in (1, 3):
        town.people[person]["marital_status"] = "married"
    # Number 1 needs no adult, and number 3 isn't asked whether he leaves.
    assert town.go() == {1: 1, 2: 1, 3: 3, 4: 3}
    assert seen == []


def test_a_divorced_person_of_17_goes_back_to_a_parent():
    cells = [
        (1, F, 2009, 1, 2, 3, None),
        (2, M, 2009, 1, 1, 4, None),
        (3, F, 1980, 1, None, None, None),
        (4, F, 1980, 4, None, None, None),
    ]
    town = Years(cells)
    # He founds a home, but nobody in it is 18.
    assert town.go(("divorce", 1, 2)) == {1: 1, 2: 4, 3: 1, 4: 4}
    assert told(town.log[2026], *town.log[2026]) == [(2, 1, 4, "child_alone")]


def test_the_oldest_sister_or_brother_of_18():
    cells = [
        # Half a sister or brother each, by the first or the second parent.
        (1, F, 2015, 1, None, 90, 91),
        (2, M, 2000, 2, None, 93, 91),
        (4, F, 1999, 4, None, 90, 92),
        (3, F, 1999, 3, None, 90, None),
        (5, M, 1990, 5, None, 92, None),
        (6, F, 2009, 6, None, 90, 91),
        (7, F, 1970, 6, None, None, None),
        (90, F, 1970, 1, None, None, None),
    ]
    town = Years(cells)
    # 3 and 4 are equally old; 6 is 17, and 5 is a stranger.
    assert town.go(("death", 90))[1] == 3
    for gone, home in ((3, 4), (4, 2)):
        town.people.pop(gone)
        town.people[1]["household_id"] = 1
        assert town.go()[1] == home
    # Now number 6 is the only one, and two years older.
    town.people.pop(2)
    town.people[1]["household_id"] = 1
    assert town.go()[1] == 6


@pytest.mark.parametrize(("born", "takes"), [(2008, True), (2009, False)])
def test_a_brother_has_to_be_18(born, takes):
    cells = [
        (1, F, 2015, 1, None, 90, None),
        (6, M, born, 6, None, 90, None),
        (7, F, 1970, 6, *ALONE),
    ]
    town = Years(cells)
    if takes:
        assert town.go()[1] == 6
    else:
        refused("NO_HOME_FOR_A_CHILD", town.go)


def test_a_married_sister_of_17_takes_nobody_in():
    cells = [
        (1, F, 2015, 1, None, 90, None),
        (6, F, 2009, 6, 7, 90, None),
        (7, M, 2000, 6, 6, None, None),
    ]
    refused("NO_HOME_FOR_A_CHILD", Years(cells).go)


@pytest.mark.parametrize("first", [2, 3])
def test_the_first_parent_before_the_second(first):
    # The child lived with somebody else, who dies.
    cells = [
        (1, F, 2015, 1, None, first, 5 - first),
        (2, F, 1985, 2, *ALONE),
        (3, M, 1985, 3, *ALONE),
        (4, F, 1950, 1, *ALONE),
    ]
    town = Years(cells)
    assert town.go()[1] == 1
    assert town.go(("death", 4))[1] == first


def test_unknown_parents_make_no_family():
    cells = [
        (1, F, 2015, 1, None, None, None),
        (2, M, 1995, 2, None, None, None),
        (3, F, 1980, 3, 4, None, None),
        (4, M, 1980, 3, 3, None, None),
    ]
    # Nobody knows a parent of 1 or 2, so they're no brother and sister.
    assert Years(cells).go()[1] == 3


@pytest.mark.parametrize(
    ("born", "takes"),
    [
        ((1996, 1967), True),
        ((1997, 1980), False),
        ((1980, 1997), False),
        ((1980, 1966), False),
        ((1966, 1980), False),
    ],
)
def test_the_ages_of_foster_parents(born, takes):
    cells = [
        (1, F, 2015, 1, None, None, None),
        (3, F, born[0], 3, 4, None, None),
        (4, M, born[1], 3, 3, None, None),
    ]
    town = Years(cells)  # In 2026 the ages 30 and 59 are those of the rule.
    if takes:
        assert town.go()[1] == 3
    else:
        assert "1 " in refused("NO_HOME_FOR_A_CHILD", town.go)
        assert town.log == {}


def test_children_of_one_home_stay_together():
    couples = [
        (person, F if person % 2 else M, 1985, person // 2, person ^ 1)
        + (None, None)
        for person in range(100, 160)
    ]
    # Three without known parents, and one whose home is another.
    children = [(p, F, 2010 + p % 7, 1, None, None, None) for p in (5, 6, 7)]
    children += [(8, F, 2015, 2, None, None, None)]
    found = []
    for seed in range(8):
        after = Years(couples + children, seed=seed).go()
        assert after[5] == after[6] == after[7]
        found.append((after[5], after[8]))
    assert len(set(found)) > 5
    assert sum(one != other for one, other in found) > 5
    again = Years(couples + children, seed=0, draw=1).go()
    assert (again[5], again[8]) != found[0]


def test_two_couples_in_one_home_count_once():
    cells = [
        *((10, F, 1985, 1, 11), (11, M, 1985, 1, 10)),
        *((12, F, 1985, 1, 13), (13, M, 1985, 1, 12)),
        *((14, F, 1985, 2, 15), (15, M, 1985, 2, 14)),
    ]
    cells = [(*one, None, None) for one in cells]
    for seed in range(12):
        # The older one has the higher number, and the lowest one draws.
        child = [(p, F, 2022 - p, 9, None, None, None) for p in (7, 8)]
        text = f"joined_run|{seed}|foster home|2026|7".encode()
        number = int.from_bytes(hashlib.sha256(text).digest()[:8], "big")
        after = Years([*cells, *child], seed=seed).go()
        assert after[7] == after[8] == (1, 2)[number % 2]


def test_a_child_of_18_is_grown():
    cells = [
        (1, F, 1980, 1, None, None, None),
        (2, M, 2008, 1, None, 1, None),
        (3, M, 2009, 1, None, 1, None),
        (0, M, 1980, 4, None, None, None),
        (5, F, 2008, 5, None, None, None),
    ]
    # The mother moves: who is 18 stays, and who is 17 goes along.
    after = Years(cells).go(("wedding", 1, 0))
    assert after == {0: 4, 1: 4, 2: 1, 3: 4, 5: 5}


def leaver(chance, seen=None, **named):
    def leaving(people, year):
        if seen is not None:
            seen.append((people, year))
        return np.full(len(people), chance)

    return Years(leaving=leaving, **named)


def test_who_is_asked_whether_they_leave():
    seen = []
    town = leaver(0.0, seen)
    town.people[2]["birth_year"] = 2008
    town.go()
    ((people, year),) = seen
    assert year == 2026
    assert list(people) == ["person_id", "sex", "age", "marital_status"]
    assert told(people, *people) == [
        (2, M, 18, "never_married"),
        (7, M, 25, "never_married"),
        (8, F, 24, "never_married"),
    ]
    town.go(("wedding", 7, 8))
    assert seen[1][0]["person_id"].tolist() == [2]


def test_a_couple_in_a_parents_home_is_not_asked():
    cells = [
        (1, F, 1999, 1, 5, 20, None),
        (5, M, 1998, 1, 1, None, None),
        (20, F, 1970, 1, None, None, None),
    ]
    town = leaver(1.0, seen := [], cells=cells)
    assert town.go() == {1: 1, 5: 1, 20: 1}
    assert seen == []


def test_whoever_lives_with_the_second_parent_is_asked():
    cells = [
        (1, F, 1970, 1, *ALONE),
        (2, M, 1970, 2, *ALONE),
        (3, F, 2000, 2, None, 1, 2),
    ]
    after = leaver(1.0, cells=cells).go()
    assert after == {1: 1, 2: 2, 3: new_home(2026, 3)}


def test_nobody_is_asked_about_nobody():
    town = leaver(0.0, seen := [])
    for person in (7, 8):
        town.people.pop(person)
    town.go()
    assert seen == []


def test_whoever_was_in_a_divorce_is_not_asked():
    cells = [
        (1, F, 1999, 1, 5, 20, None),
        (5, M, 1998, 1, 1, None, None),
        (20, F, 1970, 1, None, None, None),
    ]
    town = leaver(1.0, seen := [], cells=cells)
    assert town.go(("divorce", 1, 5)) == {1: 1, 5: new_home(2026, 5), 20: 1}
    assert seen == []
    assert town.go()[1] == new_home(2027, 1)
    # Two who lived apart weren't in it, and get a draw.
    cells[1] = (5, M, 1998, 3, 1, None, None)
    town = leaver(1.0, seen := [], cells=cells)
    town.go(("divorce", 1, 5))
    assert seen[0][0]["person_id"].tolist() == [1]


def test_a_draw_at_the_chance_and_below_it():
    text = b"joined_run|10|leaving home chance|2026|7"
    number = int.from_bytes(hashlib.sha256(text).digest()[:8], "big")
    exact = Fraction(number, 2**64)
    above = float(exact)
    while Fraction(above) <= exact:
        above = float(np.nextafter(above, 1))
    at_most = float(np.nextafter(above, 0))
    assert Fraction(at_most) <= exact < Fraction(above)
    assert leaver(above).go()[7] == new_home(2026, 7)
    assert leaver(at_most).go()[7] == 3
    # Another year, seed or draw is another draw.
    for named in ({"year": 2026}, {"seed": 11}, {"draw": 1}):
        many = [(p, M, 1990, 1, None, 1, None) for p in range(2, 102)]
        many += [(1, F, 1960, 1, None, None, None)]
        one = leaver(0.5, cells=many).go()
        two = leaver(0.5, cells=many, **named).go()
        left = [{p for p, h in x.items() if h != 1} for x in (one, two)]
        assert left[0] != left[1]
        assert all(30 < len(x) < 70 for x in left)


def test_a_mother_who_leaves_takes_her_baby():
    cells = [
        (1, F, 1980, 1, None, None, None),
        (2, F, 2006, 1, None, 1, None),
        (3, F, 2024, 1, None, 2, None),
    ]
    town = leaver(1.0, cells=cells)
    hers = new_home(2026, 2)
    assert town.go() == {1: 1, 2: hers, 3: hers}


def test_a_spouse_who_arrives():
    town = Years([(5, M, 1980, 2, None, None, None)])
    arrives = (F, 1985, 70, None, None, None)
    child = (M, 2015, 70, None, 6, None)
    events = [("arrival", 6, None, *arrives), ("arrival", 7, None, *child)]
    after = town.go(*events, ("wedding", 5, 6))
    assert after == {5: 2, 6: 2, 7: 2}


# A divorce and another wedding in one year


def test_a_divorce_and_a_new_spouse():
    cells = [
        (3, F, 1990, 1, 5, None, None),
        (5, M, 1990, 1, 3, None, None),
        (9, F, 1990, 2, None, None, None),
        (2, M, 1990, 3, None, None, None),
    ]
    # He has gone to his new spouse, and founds no other home.
    town = Years(cells)
    after = town.go(("divorce", 3, 5), ("wedding", 5, 2))
    assert after == {3: 1, 5: 3, 2: 3, 9: 2}
    assert told(town.log[2026], *town.log[2026]) == [(5, 1, 3, "wedding")]
    # She has gone to hers, and he leaves the home that they shared too.
    town = Years(cells)
    after = town.go(("divorce", 3, 5), ("wedding", 3, 2))
    assert after == {3: 3, 2: 3, 9: 2, 5: new_home(2026, 5)}
    # Her new spouse moves in, and number 5 goes.
    town = Years(cells)
    after = town.go(("divorce", 3, 5), ("wedding", 3, 9))
    assert after == {3: 1, 9: 1, 2: 3, 5: new_home(2026, 5)}
    # His new spouse would move in with the two: nobody knows who goes.
    town = Years(cells)
    events = (("divorce", 5, 3), ("wedding", 5, 9))
    assert "1 " in refused("DIVORCED_AND_MARRIED_AGAIN", town.go, *events)
    # The two marry again.
    town = Years(cells)
    events = (("divorce", 3, 5), ("wedding", 3, 5))
    assert town.go(*events) == {3: 1, 5: 1, 9: 2, 2: 3}


def test_every_divorce_with_every_new_spouse():
    counts = Counter()
    for a, b, c in permutations((1, 2, 3)):
        for home in (1, 2):
            for theirs in range(8):
                parents = {
                    p: 10 + p if theirs >> bit & 1 else None
                    for bit, p in enumerate((a, b, c))
                }
                cells = [
                    (a, F, 1990, 1, b, parents[a], None),
                    (b, M, 1990, 1, a, parents[b], None),
                    (c, F, 1990, home, None, parents[c], None),
                ]
                cells += [
                    (parents[p], F, 1960, h, None, None, None)
                    for p, h in ((a, 1), (b, 1), (c, home))
                    if parents[p]
                ]
                town = Years(cells)
                try:
                    after = town.go(("divorce", a, b), ("wedding", b, c))
                except JoinedRunError as error:
                    assert error.code == "DIVORCED_AND_MARRIED_AGAIN"
                    counts["refused"] += 1
                    continue
                assert after[b] == after[c] != after[a]
                counts["done"] += 1
    assert sum(counts.values()) == 96
    assert counts["refused"] and counts["done"] > 40


# Families


def families_of(frame):
    found = census_families(frame)
    check_rows("home_people", found)
    assert found["person_id"].tolist() == sorted(frame["person_id"])
    family = dict(
        zip(found["person_id"], found["census_family_id"], strict=True)
    )
    heads = found[found["is_householder"]]
    return family, dict(
        zip(heads["household_id"], heads["person_id"], strict=True)
    )


def test_the_families_of_the_town():
    town = Years()
    family, head = families_of(town.frame())
    assert (family[5], family[6], family[14], head[2]) == (5, 5, 14, 14)
    town.go(*FIRST_YEAR)
    family, head = families_of(town.frame())
    assert {family[p] for p in (1, 2, 5, 6)} == {1}
    assert (head[1], head[2]) == (5, 14)
    assert (family[10], family[13], head[6]) == (10, 10, 13)
    assert (family[7], family[8], head[new_home(2026, 7)]) == (7, 7, 7)


def test_the_family_of_a_foster_home():
    town = Years([one for one in TOWN if one[0] != 13])
    town.go(*FIRST_YEAR)
    family, head = families_of(town.frame())
    assert {family[p] for p in (10, 16, 17)} == {10}
    assert head[7] == 17


def test_a_child_whose_parents_nobody_knows():
    cells = [
        (3, F, 2015, 1, None, None, None),
        (9, F, 1980, 1, None, None, None),
        (12, M, 1970, 2, None, None, None),
    ]
    family, head = families_of(Years(cells).frame())
    assert family == {3: 3, 9: 3, 12: 12}
    assert head == {1: 9, 2: 12}


def test_families_over_several_steps():
    cells = [
        # 4 and 5 share only a parent who's in no home here, 5 and 6 only
        # the other one, and 7 is the child of 6.
        (4, M, 1990, 1, None, 90, None),
        (5, F, 1992, 1, None, 91, 90),
        (6, F, 1994, 1, None, None, 91),
        (7, F, 2020, 1, None, 6, None),
        # 8 is a stranger, and 9 the child of 90 in another home.
        (8, F, 1960, 1, None, None, None),
        (9, M, 1988, 2, None, 90, None),
        # A couple in two homes, and a child of his in hers.
        (10, F, 1980, 3, 11, None, None),
        (11, M, 1980, 4, 10, None, None),
        (12, M, 2000, 3, None, 11, None),
    ]
    family, head = families_of(Years(cells).frame())
    assert family == {
        **{4: 4, 5: 4, 6: 4, 7: 4, 8: 8, 9: 9},
        **{10: 10, 11: 11, 12: 12},
    }
    assert head == {1: 8, 2: 9, 3: 10, 4: 11}


def test_a_home_without_anybody_of_18():
    cells = [
        (3, F, 2012, 1, None, None, None),
        (4, F, 2010, 1, None, None, None),
        (2, F, 2010, 1, None, None, None),
        # A couple of 17 in the home of somebody of 40.
        (5, F, 2008, 2, 6, None, None),
        (6, M, 2008, 2, 5, None, None),
        (7, M, 1985, 2, None, None, None),
        # One of 18 and one of 17.
        (8, M, 2007, 3, None, None, None),
        (9, M, 2008, 3, None, None, None),
    ]
    family, head = families_of(Years(cells).frame())
    assert head == {1: 2, 2: 7, 3: 8}
    assert family == {2: 2, 3: 2, 4: 2, 5: 5, 6: 5, 7: 5, 8: 8, 9: 8}


def test_a_roster_without_rows():
    empty = Years([]).frame()
    assert len(census_families(empty)) == 0
    check_rows("home_people", census_families(empty))
    log = {}
    out = called(LivingHomes(rules(), 10, log), empty, year=2026)
    assert len(out) == 0 and list(out) == list(empty)
    assert len(log[2026]) == 0


# Since when a home has changed


def since(town):
    found = changed_since(*town.tables())
    check_rows("home_changes", found)
    return dict(told(found, "household_id", "changed_since"))


def test_since_when_a_home_of_the_town_has_changed():
    town = in_2026()
    town.go(("birth", 15, 1, 5), ("birth", 18, 16, 17))
    assert since(town) == {
        **dict.fromkeys((1, 2, 3, 4, 6, new_home(2026, 7)), 2026),
        **{5: None, 7: None},
    }


def test_arrivals_and_a_wedding_at_home():
    town = Years([(1, F, 1990, 8, *ALONE), (2, M, 1990, 8, *ALONE)])
    town.go()
    assert since(town) == {8: None}
    woman, man = (F, 1990, 30, *ALONE), (M, 1990, 30, *ALONE)
    child = (F, 2020, 30, None, 41, 42)
    family = [("arrival", 41, None, *woman), ("arrival", 42, None, *man)]
    family += [("arrival", 43, None, *child), ("birth", 44, 41, 42)]
    town.go(("wedding", 1, 2), *family)
    assert since(town) == {8: 2027, 30: None}
    # Another one arrives at home 30, and a year later somebody leaves home 8.
    town.go(("arrival", 45, None, *man))
    town.go(("departure", 2))
    assert since(town) == {8: 2027, 30: 2028}


def test_each_change_of_a_home():
    cells = [(p, M, 1980, p // 10, *ALONE) for p in (10, 11, 20, 21)]
    cells += [(30, F, 1980, 3, 31, None, None), (31, M, 1980, 3, 30)]
    cells[-1] += (None, None)
    cells += [(40, F, 1980, 4, *ALONE), (41, F, 1960, 5, *ALONE)]
    town = Years(cells)
    town.go(("death", 11))
    town.go(("departure", 20))
    town.go(("divorce", 30, 31))
    town.go(("wedding", 40, 10))
    town.go(("birth", 42, 40), ("death", 21))
    assert since(town) == {
        **{1: 2026, 2: 2027, 3: 2028, new_home(2028, 31): 2028},
        **{4: None, 5: None},
    }


def test_a_divorce_of_two_who_lived_apart_changes_no_home():
    cells = [
        (1, F, 1980, 1, 2, None, None),
        (2, M, 1980, 2, 1, None, None),
    ]
    town = Years(cells)
    assert town.go(("divorce", 1, 2)) == {1: 1, 2: 2}
    assert since(town) == {1: None, 2: None}


def test_a_home_that_others_take_over_and_one_who_comes_back():
    cells = [(p, F, 1980, p // 10, *ALONE) for p in (10, 20, 21)]
    town = Years(cells)
    man = (M, 1990, 1, *ALONE)
    # Everybody in home 1 is new, but the home isn't.
    town.go(("death", 10), ("arrival", 11, None, *man), ("departure", 21))
    town.go(("arrival", 21, None, F, 1980, 2, *ALONE))
    assert since(town) == {1: 2026, 2: 2026}


def test_what_changed_since_needs():
    homes, events = in_2026().tables()
    refused("WRONG_COLUMNS", changed_since, homes.assign(more=1), events)
    refused("WRONG_COLUMNS", changed_since, homes, homes)
    twice = pd.concat([homes, homes])
    refused("REPEATED_KEY", changed_since, twice, events)
    # Whoever appears was born or has arrived, and one of them is a change.
    late = homes[(homes["person_id"] != 14) | (homes["year"] == 2026)]
    assert "1 " in refused("EVENTS_MISSING", changed_since, late, events)
    nobody = events.assign(other_person_id=pd.array([pd.NA] * 4, "Int64"))
    assert "2 " in refused("EVENTS_MISSING", changed_since, homes, nobody)
    empty = changed_since(homes.iloc[:0], events.iloc[:0])
    check_rows("home_changes", empty)
    assert len(empty) == 0


# What is refused


def cell(person, **cells):
    """The town's frame of 2026 with other cells for one person."""
    frame = Years(year=2026).frame()
    for name, value in cells.items():
        frame.loc[frame["person_id"] == person, name] = value
    return frame


def divorces(*pairs, year=2026):
    return rows(
        "events", *((year, None, "divorce", *pair, "drawn") for pair in pairs)
    )


@pytest.mark.parametrize(
    ("code", "frame", "events"),
    [
        ("EVENTS_MISSING", cell(1), "nothing"),
        ("EVENTS_MISSING", cell(1), divorces((1, 5), year=2025)),
        ("EVENTS_MISSING", cell(1), divorces((1, 99))),
        ("EVENTS_MISSING", cell(1), divorces((99, 1))),
        ("EVENTS_MISSING", cell(1), divorces((1, None))),
        ("EVENTS_MISSING", cell(1), divorces((1, 1))),
        ("WRONG_COLUMNS", cell(1).drop(columns="age"), None),
        ("WRONG_COLUMNS", cell(1).astype({"household_id": "Int64"}), None),
        ("WRONG_YEAR", cell(1, year=2025), None),
        ("WRONG_AGE", cell(1, age=17), None),
        ("WRONG_AGE", cell(1, age=121, birth_year=1905), None),
        ("REPEATED_PERSON", pd.concat([cell(1), cell(1).iloc[:1]]), None),
        ("BAD_WORD", cell(1, marital_status="single"), None),
        ("NOT_A_PERSON", cell(2, parent_person_id=-1), None),
        ("LINK_TO_NOBODY", cell(16, spouse_person_id=99), None),
        ("LINK_TO_SELF", cell(16, spouse_person_id=16), None),
        ("ONE_SIDED_LINK", cell(16, spouse_person_id=3), None),
        (
            "LINK_OR_REASON_OF_AN_UNMARRIED",
            cell(16, marital_status="divorced"),
            None,
        ),
        ("PARENT_NOT_OLDER", cell(6, parent_person_id=2), None),
        (
            "PARENT_NOT_OLDER",
            cell(2, birth_year=2017, age=9, parent_person_id=6),
            None,
        ),
        ("PARENT_NOT_OLDER", cell(5, parent_person_id=5), None),
    ],
)
def test_what_the_step_refuses(code, frame, events):
    step = LivingHomes(rules(), 10, log := {})
    order = frame.sample(frac=1, random_state=3)
    said = set()
    for one in (frame, order):
        kept = one.copy()
        context = PeriodContext(1, 2026, 0, {})
        panel = empty_rows("events") if events is None else events
        marital = MaritalStepResult(pd.DataFrame(), pd.DataFrame(), panel)
        said.add(refused(code, step, one, context, marital, None))
        pd.testing.assert_frame_equal(one, kept)
    assert len(said) == 1  # Whatever the order.
    assert log == {}
    if code != "EVENTS_MISSING":
        refused(code, census_families, frame)


def test_ages_that_are_just_good_enough():
    # One of 120, and a grown person whose parent is as old.
    for frame in (
        cell(14, age=120, birth_year=1906),
        cell(16, parent_person_id=9, birth_year=1970, age=56),
    ):
        after = home_of(called(LivingHomes(rules(), 10), frame))
        assert after == home_of(frame)


def test_a_step_without_the_marriage_steps_events():
    step = LivingHomes(rules(), 10)
    context = PeriodContext(1, 2026, 0, {})
    for marital in (None, MaritalStepResult(pd.DataFrame(), pd.DataFrame())):
        refused("EVENTS_MISSING", step, cell(1), context, marital, None)


def test_a_new_number_that_somebody_lives_under():
    town = Years()
    town.people[14]["household_id"] = new_home(2026, 17)
    assert "1 " in refused("HOME_NUMBER_TAKEN", town.go, ("divorce", 16, 17))
    assert town.log == {}


def test_a_founders_number_has_ten_digits_at_most():
    big = HOME_NUMBER_STEP
    for person, good in ((big - 1, True), (big, False)):
        cells = [
            (1, F, 1990, 1, person, None, None),
            (person, M, 1990, 1, 1, None, None),
        ]
        town = Years(cells)
        if good:
            assert town.go(("divorce", 1, person))[person] == (
                20_269_999_999_999
            )
        else:
            message = refused(
                "HOME_NUMBER_TAKEN", town.go, ("divorce", 1, person)
            )
            assert str(big) not in message


@pytest.mark.parametrize(
    "named",
    [
        *({"foster_ages": ages} for ages in ((59, 30), (17, 59), (30,))),
        *({"foster_ages": ages} for ages in ((30, 40, 50), None, "39")),
        *({"foster_ages": ages} for ages in ((30.0, 59), (True, 59))),
        {"foster_ages": {30: 1, 59: 2}},
        *({"source": source} for source in (None, "", "a page")),
        {"leaving": 0.1},
    ],
)
def test_rules_that_are_none(named):
    refused("BAD_RULES", rules, **named)


def test_what_the_step_is_made_of():
    refused("BAD_RULES", LivingHomes, None, 10)
    refused("BAD_RULES", LivingHomes, rules(), 10, [])
    refused("NOT_A_WHOLE_NUMBER", LivingHomes, rules(), 1.5)
    refused("NOT_A_WHOLE_NUMBER", LivingHomes, rules(), True)
    assert type(LivingHomes(rules(), np.int64(10)).seed) is int
    ages = [np.int64(30), 59]
    made = rules(foster_ages=ages)
    ages[0] = 18
    assert made.foster_ages == (30, 59)
    assert type(made.foster_ages[0]) is int
    assert rules(foster_ages=(18, 18)).foster_ages == (18, 18)


@pytest.mark.parametrize(
    "chances",
    [
        *([0.1, np.nan], [0.1, 1.1], [-0.1, 0.1], [0.1], [0.1] * 3),
        *([0.1, np.inf], [], [[0.1], [0.1]], [True, False], ["0.1", "0.1"]),
        np.ma.masked_array([0.1, 0.1], [True, False]),
    ],
)
def test_chances_that_are_none(chances):
    if not isinstance(chances, np.ndarray):
        chances = np.array(chances)
    town = Years(leaving=lambda people, year: chances)
    assert "7" not in refused("BAD_CHANCE", town.go)
    assert town.log == {}


@pytest.mark.parametrize(
    "chances", [0.1, None, [0.0, 0.0], pd.Series([0.0, 0.0])]
)
def test_chances_that_are_no_array(chances):
    town = Years(leaving=lambda people, year: chances)
    refused("BAD_CHANCE", town.go)


def test_what_the_rule_does_to_its_table_stays_there():
    def leaving(people, year):
        people["person_id"] = 0
        people["marital_status"] = "married"
        return np.ones(len(people), dtype="int8")

    after = Years(leaving=leaving).go()
    assert (after[7], after[8]) == (new_home(2026, 7), new_home(2026, 8))


def test_the_frame_keeps_its_rows_columns_and_labels():
    town = Years()
    for event in FIRST_YEAR:
        town.happen(*event)
    town.year = 2026
    frame = town.frame().sample(frac=1, random_state=5)
    frame.insert(3, "earnings", np.arange(len(frame), dtype=float))
    frame.index = [7] * len(frame)
    kept, panel = frame.copy(), divorces((16, 17)).iloc[:0]
    out = called(town.step, frame, panel)
    pd.testing.assert_frame_equal(frame, kept)
    pd.testing.assert_frame_equal(
        out.drop(columns="household_id"), kept.drop(columns="household_id")
    )
    assert list(out) == list(kept)
    assert str(out["household_id"].dtype) == "int64"
    assert home_of(out)[10] == 6
    # What the caller does to its frame or the log doesn't reach the other.
    out["household_id"] = 0
    assert town.log[2026]["household_id"].min() == 1


# Drawn towns


def drawn_town(draw, first):
    """Some homes in 2025, and the marriages of their couples.

    The first two people stay together and can take in a child. The second
    home is one of children alone.
    """
    town = Town(pd.DataFrame({"person_id": [0], "year": [2025]}))
    town.people, marriages = {}, []
    fresh = iter(range(first, first + 900))

    def new(born, home, **cells):
        person = next(fresh)
        cells = {"birth_year": born, "birth_month": 1} | cells
        sex = draw.choice([F, M])
        cells = {"sex": sex, "entry_kind": "incumbent"} | cells
        town.new(person, "incumbent", household_id=home, **cells)
        return person

    def couple(home, born, **cells):
        one = new(born, home, sex=F, **cells)
        two = new(born + draw.randint(-3, 3), home, sex=M)
        for a, b in ((one, two), (two, one)):
            town.people[a] |= {"marital_status": "married"}
            town.people[a] |= {"spouse_person_id": b}
        marriages.extend(couple_rows(one, two, 12 * 2015))
        return one, two

    couple(first, 1985)
    for home in range(first + 1, first + draw.randint(4, 8)):
        born, kind = draw.randint(1955, 1990), draw.random()
        # Children alone, of a parent who died.
        if kind < 0.15 or home == first + 1:
            dead = {"parent_person_id": next(fresh)}
            for _ in range(draw.randint(1, 2)):
                new(draw.randint(2008, 2024), home, **dead)
            if draw.random() < 0.5:
                new(draw.randint(1990, 2007), home + 500, **dead)
            continue
        older = {}
        if draw.random() < 0.3:
            older = {"parent_person_id": new(born - 25, home)}
        if kind < 0.6:
            names = ("parent_person_id", "second_parent_person_id")
            two = couple(home, born, **older)
            parents = dict(zip(names, two, strict=True))
        else:
            parents = {"parent_person_id": new(born, home, **older)}
        for _ in range(draw.randint(0, 3)):
            new(born + draw.randint(20, 34), home, **parents)
        if draw.random() < 0.2:
            new(draw.randint(1940, 2005), home)
    town.came = set()
    return town, marriages, fresh


def related(one, two):
    names = ("person_id", "parent_person_id", "second_parent_person_id")
    ids = [{p[name] for name in names} - {None} for p in (one, two)]
    return bool(ids[0] & ids[1])


def drawn_year(draw, town, fresh, first):
    """Some events of the next year, one after another."""
    people, happen, year = town.people, town.happen, town.year + 1
    stay = {first, first + 1}

    def some(chance, wanted=lambda p: True):
        found = [i for i, p in people.items() if wanted(p) and i not in stay]
        return [person for person in found if draw.random() < chance]

    def age(p):
        return year - p["birth_year"]

    for person in some(0.05):
        happen(draw.choice(["death", "death", "departure"]), person)
    if len(people) < 36 and draw.random() < 0.3:
        home, parent = first + 600 + year % 100, {}
        for _ in range(draw.randint(1, 3)):
            person = next(fresh)
            born = draw.randint(*((2005, 2024) if parent else (1960, 2012)))
            cells = {"birth_year": born, "household_id": home} | parent
            happen("arrival", person, sex=draw.choice([F, M]), **cells)
            if born < 1985:
                parent = {"parent_person_id": person}
    mothers = some(0.15, lambda p: p["sex"] == F and 16 <= age(p) <= 45)
    for mother in mothers:
        if len(people) < 40:
            cells = {"household_id": people[mother]["household_id"]}
            father = people[mother]["spouse_person_id"]
            cells |= {"second_parent_person_id": father}
            cells |= {"sex": draw.choice([F, M])}
            happen("birth", next(fresh), mother, **cells)
            if draw.random() < 0.1 and mother not in town.came:
                happen("death", mother)
    linked = {i: p["spouse_person_id"] for i, p in people.items()}
    divorced = set()
    for one, two in linked.items():
        if two is not None and one < two and one not in stay:
            if draw.random() < 0.12:
                happen("divorce", *draw.sample([one, two], 2))
                divorced |= {one, two}
    for person in some(0.2, lambda p: p["no_link_reason"] is not None):
        happen("partner_death", person)
    for person in some(0.3, lambda p: p["di_entitled"]):
        happen("recovery", person)
    for person in some(0.02, lambda p: p["di_award_year"] is None):
        happen("award", person)
    free = some(0.4, lambda p: p["marital_status"] != "married")
    free = [p for p in free if p not in divorced and age(people[p]) >= 16]
    draw.shuffle(free)
    for one, two in zip(free[::2], free[1::2], strict=False):
        if not related(people[one], people[two]):
            happen("wedding", one, two)
            if draw.random() < 0.1:
                happen("divorce", two, one)


def drawn_leaving(people, year):
    chances = np.where(people["sex"] == F, 0.3, 0.2)
    return np.where(people["age"] < 40, chances, 0.0)


def grown(p):
    return p["age"] >= 18 or p["marital_status"] == "married"


def by_person(frame):
    cells = frame.astype("object").where(frame.notna(), None)
    return {p["person_id"]: p for p in cells.to_dict("records")}


def by_home(people):
    homes = {}
    for person, p in people.items():
        homes.setdefault(p["household_id"], []).append(person)
    return homes


def parents_of(p):
    both = (p["parent_person_id"], p["second_parent_person_id"])
    return [parent for parent in both if parent is not None]


def check_homes(before, after, log, pairs, seen, year):
    """The rules that hold for every town and year."""
    old, now = by_person(before), by_person(after)
    homes = by_home(now)
    for p in now.values():
        spouse = p["spouse_person_id"]
        if spouse is not None:
            assert now[spouse]["household_id"] == p["household_id"]
        assert any(grown(now[q]) for q in homes[p["household_id"]])
    went = {
        person: (old[person]["household_id"], p["household_id"])
        for person, p in now.items()
        if old[person]["household_id"] != p["household_id"]
    }
    cells = told(log, *log)
    assert {p: (a, b) for p, a, b, _ in cells} == went
    assert len(cells) == len(went)
    for home in homes.keys() - {p["household_id"] for p in old.values()}:
        assert home not in seen
        assert home // HOME_NUMBER_STEP == year
        founders = [
            person
            for person, _, new, why in cells
            if new == home and why not in ("with_a_parent", "child_alone")
        ]
        assert home % HOME_NUMBER_STEP == min(founders)
    for one, two in pairs:
        if old[one]["household_id"] == old[two]["household_id"]:
            if min(now[one]["age"], now[two]["age"]) >= 18:
                assert now[one]["household_id"] != now[two]["household_id"]
    # Children who moved live with a parent, if one has a row.
    for person, _, _, why in cells:
        p = now[person]
        if why in ("with_a_parent", "child_alone"):
            assert p["age"] < 18 and p["marital_status"] != "married"
            living = [now[q] for q in parents_of(p) if q in now]
            if living:
                assert p["household_id"] in {q["household_id"] for q in living}
        else:
            assert why == "divorce" or p["age"] >= 16
    return homes


def check_families(after):
    now, homes = by_person(after), by_home(by_person(after))
    found = census_families(after)
    check_rows("home_people", found)
    cells = {row[0]: row[1:] for row in told(found, *found)}
    assert cells.keys() == now.keys()
    for home, people in homes.items():
        assert {cells[p][1] for p in people} == {home}
        heads = [p for p in people if cells[p][3]]
        assert len(heads) == 1
        oldest = min(now[p]["birth_year"] for p in people)
        assert now[heads[0]]["birth_year"] == oldest
        families = {}
        for p in people:
            families.setdefault(cells[p][2], []).append(p)
        for name, members in families.items():
            assert name == min(members)
            assert heads[0] in members or any(
                now[p]["age"] >= 18 for p in members
            )


def needs_a_foster_home(after, log):
    """Whether a child left alone had neither parent nor grown sibling."""
    now = by_person(after)
    alone = [p for p, _, _, why in told(log, *log) if why == "child_alone"]
    for child in alone:
        parents = set(parents_of(now[child]))
        if not parents & now.keys() and not any(
            q["age"] >= 18 and parents & set(parents_of(q))
            for q in now.values()
        ):
            return True
    return False


def first_changes(rosters, logs, events):
    """The first year in which something touches a home, off the moves."""
    homes = {y: home_of(r) for y, r in rosters.items()}
    found, known = {}, set(homes[2025].values())
    for year in range(2026, 2032):
        now, last = homes[year], homes[year - 1]
        touched, came, born = set(), set(), set()
        for kind, one, two in events[year]:
            if kind in ("birth", "arrival"):
                came.add(one)
                if kind == "birth":
                    born.add(one)
                else:
                    touched.add(now.get(one))
            elif kind in ("death", "departure"):
                touched.add(last.get(one))
            elif kind in ("wedding", "divorce"):
                if now.get(one) == now.get(two):
                    touched.add(now.get(one))
        for log in logs[year]:
            for person, old, new, _ in told(log, *log):
                # A baby's first home is no move into it.
                touched |= set() if person in born else {old, new}
        for home in set(now.values()):
            people = {p for p, h in now.items() if h == home}
            if home in touched and not (home not in known and people <= came):
                found.setdefault(home, year)
        known |= set(now.values())
    return {home: found.get(home) for home in known}


@pytest.mark.parametrize("part", range(20))
def test_drawn_towns(part):
    seeds = range(10 * part, 10 * part + 10)
    draws = [random.Random(seed) for seed in seeds]
    firsts = [1000 * seed + 1000 for seed in seeds]
    towns, marriages, fresh = zip(*map(drawn_town, draws, firsts), strict=True)
    book = EventBook()
    roster = towns[0].frame([p for t in towns for p in t.people.values()])
    book.start(
        roster,
        **{"groups": STAGE_1, "seed": 10, "awards": rows("awards")},
        marriages=rows("marriages", *(row for m in marriages for row in m)),
        past_pay=rows("past_pay"),
    )
    logs = [{} for _ in towns]
    made = rules(drawn_leaving)
    steps = [
        LivingHomes(made, seed, log)
        for seed, log in zip(seeds, logs, strict=True)
    ]
    seen = [{p["household_id"] for p in t.people.values()} for t in towns]
    rosters, events, kinds = {2025: roster}, {}, Counter()
    for year in range(2026, 2032):
        events[year] = []
        for place, town in enumerate(towns):
            draw, step, log = draws[place], steps[place], logs[place]
            drawn_year(draw, town, fresh[place], firsts[place])
            town.year = year
            before = town.frame(town.people.values())
            town.year = year - 1
            assert len(before) <= 42
            panel = rows("events", *(e[:5] + ("drawn",) for e in town.events))
            after = called(step, before, panel)
            pairs = [e[3:5] for e in town.events if e[2] == "divorce"]
            pairs = [p for p in pairs if {*p} <= {*before["person_id"]}]
            if len(pairs):
                kinds["divorced"] += 1
            homes = check_homes(
                before, after, log[year], pairs, seen[place], year
            )
            seen[place] |= homes.keys()
            check_families(after)

            # Other rows first; and three years later from saved files.
            mixed = before.sample(frac=1, random_state=year)
            again = LivingHomes(made, seeds[place], twice := {})
            if year > 2028:
                file = io.BytesIO()
                mixed.to_pickle(file)
                mixed = pd.read_pickle(io.BytesIO(file.getvalue()))
            shuffled = panel.sample(frac=1, random_state=year)
            assert home_of(called(again, mixed, shuffled)) == home_of(after)
            pd.testing.assert_frame_equal(twice[year], log[year])

            # Where no couple takes in a child.
            nobody = rules(drawn_leaving, (110, 119))
            lonely = LivingHomes(nobody, seeds[place])
            if needs_a_foster_home(after, log[year]):
                refused("NO_HOME_FOR_A_CHILD", called, lonely, before, panel)
                kinds["refused"] += 1
            else:
                assert home_of(called(lonely, before, panel)) == home_of(after)
            kinds.update(log[year]["reason"])

            for person, home in home_of(after).items():
                town.people[person]["household_id"] = home
            events[year] += [e[2:5] for e in town.events]
        kinds.update(event[0] for event in events[year])
        rosters[year], _ = close(towns, book)
        check_year(rosters[year], year, groups=STAGE_1)
    found = book.book()
    changes = changed_since(found.homes, found.events)
    check_rows("home_changes", changes)
    by_year = {year: [log[year] for log in logs] for year in events}
    assert dict(told(changes, *changes)) == first_changes(
        rosters, by_year, events
    )
    both = (found.homes, found.events)
    mixed = [table.sample(frac=1, random_state=1) for table in both]
    pd.testing.assert_frame_equal(changed_since(*mixed), changes)
    wanted = {"wedding", "divorce", "left_the_parents", "with_a_parent"}
    wanted |= {"child_alone", "refused", "birth", "arrival", "death"}
    wanted |= {"departure"}
    assert wanted <= kinds.keys()
