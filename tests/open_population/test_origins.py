"""Where people were born, and what the row of a newcomer gets."""

from __future__ import annotations

import calendar
import datetime
import random
from collections import Counter
from dataclasses import FrozenInstanceError, replace
from fractions import Fraction
from functools import partial

import numpy as np
import pandas as pd
import pytest
from pandas.testing import assert_frame_equal

from populace_dynamics.engine.entrant_schedule import build_entrant_schedule
from populace_dynamics.engine.loop import (
    MaritalStepResult,
    PeriodContext,
    SyntheticPersonIdAllocator,
)
from populace_dynamics.engine.rng import ProjectionRNGRegistry
from populace_dynamics.joined.lives_book import EventBook, word
from populace_dynamics.joined.yearly_table import (
    ROSTER,
    WORDS,
    check_year,
    empty_rows,
)
from populace_dynamics.open_population import origins
from populace_dynamics.open_population.conventions import (
    OUT_OF_DOMAIN_COLUMNS,
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.joint_run import (
    EntrantColumnRefused,
    _linked,
)
from populace_dynamics.open_population.newborn import (
    SexRatioPin,
    append_newborn_packet,
)
from populace_dynamics.open_population.origins import (
    EVEN,
    BirthsRule,
    CodeLists,
    arrival_facts,
    births_so_far,
    newborn_facts,
    origins_2024,
)
from tests.joined.test_yearly_table import refused
from tests.open_population import test_joint_run as joint

SOURCE = ConventionSource("a list made up here", ConventionStatus.INVENTED)
#: Codes 57, 72 and 73 are made up as places, and so is every other code.
LISTS = CodeLists(
    foreign_born={57: False, 72: False, 73: True, 303: True},
    citizenship={
        1: "citizen_by_birth",
        4: "naturalized",
        5: "not_a_citizen",
        9: "unknown",
    },
    entry_years={
        0: None,
        2: (1900, 1949),
        5: (2015, 2019),
        6: (2022, 2026),
        7: (2010, 2013),
        8: (2024, 2025),
        9: (2025, 2025),
    },
    race={1: "group_a", 2: "group_b"},
    source=SOURCE,
)
FIFTH = Fraction(1, 5)
RULE = BirthsRule(40, {0: FIFTH, 1: FIFTH, 2: 2 * FIFTH, 3: FIFTH}, SOURCE)
MARKERS = tuple(OUT_OF_DOMAIN_COLUMNS.values())
NEEDED = ("core", "marriage", "parents", "origins", "disability", "claims")


def at(year, month):
    return 12 * year + month - 1


@pytest.fixture
def admitted(monkeypatch):
    """The roster with the group "admitted", whether it's there or not."""
    if "admitted" not in ROSTER:
        steps = ("fertility", "disability", "earnings", "claiming")
        names = (*(f"admitted_{step}" for step in steps), *MARKERS)
        monkeypatch.setitem(ROSTER, "admitted", dict.fromkeys(names, "bool"))
        monkeypatch.setattr(origins, "FIRST_CELLS", origins._lines(ROSTER))
    return tuple(ROSTER)


# People


def kinds(groups=None):
    groups = tuple(ROSTER) if groups is None else groups
    return {name: k for group in groups for name, k in ROSTER[group].items()}


def cells_of(person, year, **cells):
    """A never married woman of 1990, unless told else."""
    known = {
        **{"person_id": person, "year": year, "birth_year": 1990},
        **{"birth_month": 6, "birth_day": 2, "birth_date_drawn": False},
        **{"sex": "female", "weight": 500.0, "household_id": person},
        **{"entry_kind": "incumbent", "marital_status": "never_married"},
        **{"di_entitled": False, "di_converted": False, "di_event": "none"},
        **{"claimed": False, "earnings": 0.0, "earnings_domain": False},
        **{"foreign_born": False, "citizenship": "citizen_by_birth"},
        **{"education": "unknown", "race_hispanic_origin": "group_a"},
        **{"stratum": "household"},
        **{name: False for name in kinds() if name.startswith("admitted_")},
        **dict.fromkeys(MARKERS, False),
        **{"pay_law": "nobody"},
    } | cells
    return known | {"age": year - known["birth_year"]}


def roster(year, *people, groups=None):
    """People as ``(id, cells)``, in the types of the roster."""
    columns = kinds(groups)
    rows = [cells_of(person, year, **cells) for person, cells in people]
    table = pd.DataFrame(rows, dtype="object").reindex(columns=list(columns))
    return table.astype(
        {
            name: "object" if kind.startswith("text") else kind
            for name, kind in columns.items()
        }
    )


def told(table, person):
    """A person's cells, with None for a missing one."""
    row = table[table["person_id"] == person]
    assert len(row) == 1
    return {
        name: None if pd.isna(cell) else cell
        for name, cell in row.astype("object").iloc[0].items()
    }


def counted(counts):
    assert list(counts) == ["word", "people", "weight"]
    assert counts["word"].is_unique
    return {
        row.word: (row.people, row.weight)
        for row in counts.itertuples(index=False)
        if row.people or row.weight
    }


def by_person(table):
    return table.sort_values("person_id", ignore_index=True)


# A birth


def packet(frame, *mothers, first=100, girl=True):
    """The frame of a year with a child of each mother."""
    year = int(frame["year"].iloc[0])
    births = pd.DataFrame(
        {
            "parent_person_id": pd.array(mothers, dtype="Int64"),
            "birth_year": pd.array([year] * len(mothers), dtype="Int64"),
            "birth_order": pd.array([1] * len(mothers), dtype="Int64"),
        }
    )
    state = frame[["person_id", "year", *ROSTER["marriage"]]]
    context = PeriodContext(
        period_index=1,
        year=year,
        draw_index=0,
        metadata={"synthetic_id_allocator": SyntheticPersonIdAllocator(first)},
        rng_registry=ProjectionRNGRegistry(0, 3),
        person_ordinals={m: place for place, m in enumerate(mothers)},
    )
    return append_newborn_packet(
        frame,
        births,
        context,
        MaritalStepResult(sim_years=state, births=births),
        np.random.default_rng(1),
        sex_ratio=SexRatioPin(1e-12 if girl else 1 - 1e-12, SOURCE),
    )


def next_year(frame, **cells):
    year = int(frame["year"].iloc[0]) + 1
    return frame.assign(year=year, age=year - frame["birth_year"], **cells)


def wed(one, two):
    return {
        "marital_status": "married",
        "spouse_person_id": two,
        "household_id": 3,
    }


MOTHER = {"birth_year": 1995, "parity": 0, "race_hispanic_origin": "group_b"}
MOTHER |= {"stratum": "noninstitutional"} | wed(4, 6)
FATHER = {"birth_year": 1994, "sex": "male"} | wed(6, 4)
HOME = ((4, MOTHER), (6, FATHER), (8, {"birth_year": 1950}))


def begun(first):
    """An event book that starts with this roster, and one marriage."""
    book = EventBook()
    marriages = empty_rows("marriages")
    rest = (at(2020, 6), None, "", True)
    sides = [(4, 6, *rest), (6, 4, *rest)]
    marriages = pd.DataFrame(sides, columns=list(marriages)).astype(
        marriages.dtypes.to_dict()
    )
    book.start(
        first,
        groups=tuple(ROSTER),
        marriages=marriages,
        awards=empty_rows("awards"),
        past_pay=empty_rows("past_pay"),
        seed=10,
    )
    return book


def closed(book, table):
    """Check a year's table with all groups, and close it in the book."""
    table = table[list(kinds())]
    check_year(table, int(table["year"].iloc[0]), groups=tuple(ROSTER))
    book.close_year(table)
    return table


CHILD = {
    **{"person_id": 100, "year": 2026, "birth_year": 2026, "birth_month": 5},
    **{"birth_day": 5, "birth_date_drawn": True, "age": 0, "sex": "female"},
    **{"weight": 500.0, "household_id": 3, "entry_kind": "maternal_birth"},
    **{"marital_status": "never_married", "parent_person_id": 4},
    **{"second_parent_person_id": 6, "di_entitled": False},
    **{"di_converted": False, "di_event": "none", "claimed": False},
    **{"earnings": 0.0, "earnings_domain": False, "foreign_born": False},
    **{"entry_year": 2026, "citizenship": "citizen_by_birth"},
    **{"education": "unknown", "race_hispanic_origin": "group_b"},
    **{"stratum": "noninstitutional", "parity": 0},
}


def the_birth():
    first = roster(2025, *HOME)
    book = begun(first)
    month = book.add("birth", 2026, 100, 4)
    assert month == 24_316
    filled = newborn_facts(
        packet(next_year(first), 4),
        {100: month},
        groups=tuple(ROSTER),
        seed=10,
    )
    return book, filled


def test_the_child_of_2026():
    book, filled = the_birth()
    child = told(filled.table[list(kinds())], 100)
    known = {name: cell for name, cell in child.items() if cell is not None}
    # Groups that other pieces add have a test of their own.
    later = [n for n in known if n not in CHILD and n not in kinds(NEEDED)]
    assert {n: c for n, c in known.items() if n not in later} == CHILD
    assert counted(filled.counts) == {"born": (1, 500.0)}
    table = closed(book, filled.table)
    assert table.dtypes.equals(roster(2026, *HOME).dtypes)
    # Whoever was there before stays as he was.
    others = table[table["person_id"] != 100]
    assert_frame_equal(others, next_year(roster(2025, *HOME)))


def test_a_child_of_february():
    first = roster(2025, *HOME)
    book = begun(first)
    book.add("birth", 2026, 100, 4)
    frame = packet(next_year(first), 4)
    filled = newborn_facts(frame, {100: 24_313}, groups=tuple(ROSTER), seed=10)
    child = told(filled.table, 100)
    assert (child["birth_month"], child["birth_day"]) == (2, 4)
    # The book drew May, and takes no other month.
    refused("EVENT_DISAGREES", closed, book, filled.table)


def test_twins():
    """Two births of one mother in a year: one month, and a day for each.

    The packet takes one birth of a mother a year, so the second row is a
    copy.
    """
    first = roster(2025, *HOME)
    book = begun(first)
    months = {n: book.add("birth", 2026, n, 4) for n in (100, 101)}
    assert months == {100: 24_316, 101: 24_316}
    frame = packet(next_year(first), 4)
    other = frame[frame["person_id"] == 100].assign(person_id=101)
    frame = pd.concat([frame, other], ignore_index=True)
    filled = newborn_facts(frame, months, groups=tuple(ROSTER), seed=10)
    table = closed(book, filled.table)
    days = [told(table, n)["birth_day"] for n in (100, 101)]
    assert days == [5, 18]
    assert counted(filled.counts) == {"born": (2, 1000.0)}


def test_a_child_of_a_leap_day():
    frame = packet(roster(2028, *HOME), 4, first=123)
    months = {123: at(2028, 2)}
    filled = newborn_facts(frame, months, groups=tuple(ROSTER), seed=10)
    assert told(filled.table, 123)["birth_day"] == 29


def test_the_childs_markers_stay_and_nobody_has_admitted_it(admitted):
    book, filled = the_birth()
    child = told(filled.table, 100)
    assert [child[name] for name in MARKERS] == [True] * 5
    let_in = [name for name in ROSTER["admitted"] if name not in MARKERS]
    assert len(let_in) == 4
    assert [child[name] for name in let_in] == [False] * 4
    mother = told(filled.table, 4)
    assert [mother[name] for name in ROSTER["admitted"]] == [False] * 9
    closed(book, filled.table)


@pytest.mark.parametrize("boy", [False, True])
def test_the_packets_own_columns_stay(boy):
    frame = packet(next_year(roster(2025, *HOME)), 4, girl=not boy)
    filled = newborn_facts(frame, {100: 24_316}, groups=tuple(ROSTER), seed=10)
    others = [name for name in frame if name not in kinds()]
    assert "birth_order" in others
    assert_frame_equal(filled.table[others], frame[others])
    child = told(filled.table, 100)
    assert child["parity"] == (None if boy else 0)
    assert child["household_id"] == 3


def test_a_father_who_dies_in_the_year_of_the_birth():
    first = roster(2025, *HOME)
    book = begun(first)
    august = book.add("birth", 2026, 100, 4, month=at(2026, 8))
    book.add("death", 2026, 6, month=at(2026, 3))
    lost = {"marital_status": "widowed", "spouse_person_id": None}
    lost |= {"widowhood_year": 2026, "late_spouse_person_id": 6}
    after = roster(2026, (4, MOTHER | lost), HOME[2])
    frame = packet(after, 4)
    assert told(frame, 100)["second_parent_person_id"] is None
    filled = newborn_facts(frame, {100: august}, groups=tuple(ROSTER), seed=10)
    child = told(filled.table, 100)
    assert child["second_parent_person_id"] == 6
    assert child["birth_month"] == 8
    assert counted(filled.counts) == {
        "born": (1, 500.0),
        "partner_died_in_birth_year": (1, 500.0),
    }
    # A second time he is there already, and counts again.
    again = newborn_facts(
        filled.table, {100: august}, groups=tuple(ROSTER), seed=10
    )
    assert_frame_equal(again.table, filled.table)
    assert_frame_equal(again.counts, filled.counts)
    table = closed(book, filled.table)
    # Next year the link still stands, and he still has no row.
    table = closed(book, next_year(table))
    assert told(table, 100)["second_parent_person_id"] == 6
    people = book.book().people
    assert told(people, 100)["second_parent_person_id"] == 6


def test_a_second_parent_who_is_named_stays():
    frame = packet(next_year(roster(2025, *HOME)), 4)
    child = frame["person_id"] == 100
    dead = frame["deceased_parent_person_id"].mask(child, 8)
    frame = frame.assign(deceased_parent_person_id=dead)
    filled = newborn_facts(frame, {100: 24_316}, groups=tuple(ROSTER), seed=10)
    assert told(filled.table, 100)["second_parent_person_id"] == 6


def test_a_baby_who_came_in_another_way_is_no_birth_of_the_year():
    baby = {"birth_year": 2026, "parent_person_id": 4, "stratum": "other"}
    table = roster(2026, *HOME, (9, baby))
    filled = newborn_facts(table, {}, groups=tuple(ROSTER), seed=10)
    assert_frame_equal(filled.table, table)
    refused(
        "NEWBORN_NOT_LISTED",
        *(newborn_facts, table, {9: 24_316}),
        **{"groups": tuple(ROSTER), "seed": 10},
    )


def test_facts_a_second_time_are_the_same():
    _, filled = the_birth()
    again = newborn_facts(
        filled.table, {100: 24_316}, groups=tuple(ROSTER), seed=10
    )
    assert_frame_equal(again.table, filled.table)
    assert_frame_equal(again.counts, filled.counts)


def test_a_year_without_a_child():
    first = roster(2025, *HOME)
    wide = first.astype({"person_id": "Int64", "claimed": "boolean"})
    filled = newborn_facts(wide, {}, groups=tuple(ROSTER), seed=10)
    assert_frame_equal(filled.table, first)
    assert filled.counts["people"].tolist() == [0, 0]
    nobody = newborn_facts(first[:0], {}, groups=tuple(ROSTER), seed=10)
    assert_frame_equal(nobody.table, first[:0])
    refused(
        "NEWBORN_NOT_LISTED",
        *(newborn_facts, first[:0], {100: 24_316}),
        **{"groups": tuple(ROSTER), "seed": 10},
    )


def test_births_that_do_not_fit_the_months():
    frame = packet(next_year(roster(2025, *HOME)), 4)
    ask = partial(newborn_facts, frame, groups=tuple(ROSTER), seed=10)
    for months in ({}, {101: 24_316}, {100: 24_316, 4: 24_316}):
        message = refused("NEWBORN_NOT_LISTED", ask, months)
        assert "100" not in message
    for month in (at(2025, 12), at(2027, 1), 5):
        refused("MONTH_DISAGREES", ask, {100: month})
    assert told(ask({100: at(2026, 1)}).table, 100)["birth_month"] == 1
    assert told(ask({100: at(2026, 12)}).table, 100)["birth_month"] == 12
    for month in (None, 24_316.0, "24316", True):
        refused("NOT_A_WHOLE_NUMBER", ask, {100: month})
    for child in (100.0, "100", None):
        refused("NOT_A_WHOLE_NUMBER", ask, {child: 24_316})
    refused("NOT_A_MAPPING", ask, [(100, 24_316)])


def test_a_child_needs_its_mother_and_her_facts():
    frame = packet(next_year(roster(2025, *HOME)), 4)
    ask = partial(newborn_facts, groups=tuple(ROSTER), seed=10)
    months = {100: 24_316}
    refused("UNKNOWN_PERSON", ask, frame[frame["person_id"] != 4], months)
    for name in ("race_hispanic_origin", "stratum"):
        bare = frame.assign(
            **{name: frame[name].where(frame["person_id"] != 4)}
        )
        message = refused("CELL_MISSING", ask, bare, months)
        assert name in message
    refused("WRONG_COLUMNS", ask, frame.drop(columns="claimed"), months)
    refused(
        "WRONG_COLUMNS",
        *(ask, frame.drop(columns="deceased_parent_person_id"), months),
    )
    refused("WRONG_COLUMNS", ask, frame.assign(claimed="no"), months)
    refused("NOT_A_TABLE", ask, None, months)
    for weight in (0.0, np.inf, np.nan):
        refused("BAD_WEIGHT", ask, frame.assign(weight=weight), months)
    two = frame.assign(year=[2026] * (len(frame) - 1) + [2025])
    refused("WRONG_YEAR", ask, two, months)


@pytest.mark.parametrize("groups", [("core", "homes"), ("homes",), "core"])
def test_a_group_without_cells(groups):
    frame = packet(next_year(roster(2025, *HOME)), 4)
    ask = partial(newborn_facts, frame, {100: 24_316}, seed=10)
    refused("GROUP_WITHOUT_CELLS", ask, groups=groups)
    ask = partial(arrival_facts, cohort(), LISTS, RULE, seed=10)
    refused("GROUP_WITHOUT_CELLS", ask, groups=groups, step_pairs=pairs())


def test_a_column_that_a_group_gets_later_needs_a_cell(monkeypatch):
    wider = ROSTER["claims"] | {"claim_office": "text"}
    monkeypatch.setitem(ROSTER, "claims", wider)
    ask = partial(arrival_facts, cohort(), LISTS, RULE, seed=10)
    message = refused(
        "GROUP_WITHOUT_CELLS", ask, groups=("claims",), step_pairs=pairs()
    )
    assert "claim_office" in message


def test_a_flag_without_a_cell_does_not_become_false(monkeypatch):
    later = {"couple_id": "Int64", "couple_abroad": "bool"}
    monkeypatch.setitem(ROSTER, "couple", later)
    monkeypatch.setattr(origins, "FIRST_CELLS", origins._lines(ROSTER))
    named = {"groups": ("couple",), "step_pairs": pairs(), "seed": 10}
    ask = partial(arrival_facts, cohort(), LISTS, RULE, **named)
    message = refused("GROUP_WITHOUT_CELLS", ask)
    assert "couple_abroad" in message
    assert "couple_id" not in message
    later["couple_abroad"] = "boolean"
    row = told(ask().frames[2027], 200)
    assert (row["couple_id"], row["couple_abroad"]) == (None, None)


def test_only_the_named_groups_are_filled():
    """And core, marriage, parents and origins, named or not."""
    done = arrival_facts(
        *(cohort(), LISTS, RULE),
        **{"step_pairs": pairs(), "groups": ("pay",), "seed": 10},
    )
    row = told(done.frames[2027], 200)
    assert (row["earnings"], row["birth_day"]) == (0.0, 3)
    others = {*ROSTER["claims"], *ROSTER["disability"], *ROSTER["pay_memory"]}
    assert not others & row.keys()

    frame = packet(next_year(roster(2025, *HOME)), 4)
    filled = newborn_facts(frame, {100: 24_316}, groups=("pay",), seed=10)
    child = told(filled.table, 100)
    assert (child["earnings"], child["birth_day"]) == (0.0, 5)
    assert child["claimed"] is None
    assert_frame_equal(
        filled.table[list(ROSTER["claims"])], frame[list(ROSTER["claims"])]
    )


# Somebody who comes and has a child in the same year


def test_mia_arrives_and_has_a_child_that_year():
    mia, child = 200, 201
    first = roster(2027, *HOME)
    book = begun(first)
    refused("UNKNOWN_PERSON", book.add, "birth", 2028, child, mia)
    book.add("arrival", 2028, mia)
    month = book.add("birth", 2028, child, mia)
    assert month // 12 == 2028

    schedule = cohort({"entry_age": 30}, year=2028)
    schedule = facts(schedule, groups=tuple(ROSTER))
    frame = pd.concat([first, schedule.frames[2028]], ignore_index=True)
    frame = packet(next_year(frame), mia, first=child)
    filled = newborn_facts(
        frame, {child: month}, groups=tuple(ROSTER), seed=10
    )
    table = closed(book, filled.table)
    born, her = told(table, child), told(table, mia)
    assert (born["entry_year"], born["foreign_born"]) == (2028, False)
    assert (her["entry_year"], her["foreign_born"]) == (2028, True)
    assert born["race_hispanic_origin"] == "unknown"


# The origins of 2024


def persons(people, **codes):
    """A row for each person, born here unless told else."""
    known = {"cps_nativity_code": 57, "cps_citizenship_code": 1}
    known |= {"cps_year_of_entry_code": 0} | codes
    table = pd.DataFrame({"person_id": np.array(people, dtype="int64")})
    return table.assign(**known)


ABROAD = {"cps_nativity_code": 303, "cps_citizenship_code": 5}
ABROAD |= {"cps_year_of_entry_code": 7}


def started(table, people, **named):
    asked = {"span_rule": EVEN, "education_from": 25, "seed": 10} | named
    return origins_2024(table, people, LISTS, **asked)


def core(*people):
    """``(id, birth year)`` as a roster of 2024 with the core alone."""
    return roster(
        2024,
        *((person, {"birth_year": year}) for person, year in people),
        groups=("core",),
    )


@pytest.mark.parametrize(
    ("person", "born", "right"),
    [
        *((1, 1980, 2013), (2, 1980, 2013), (3, 1980, 2010)),
        *((4, 1980, 2012), (5, 1980, 2011), (6, 1980, 2012)),
        *((7, 2012, 2013), (9, 2016, 2016)),
    ],
)
def test_the_year_of_entry(person, born, right):
    filled = started(core((person, born)), persons([person], **ABROAD))
    assert filled.table["entry_year"].tolist() == [right]
    early = counted(filled.counts).get("entry_before_birth", (0, 0.0))
    assert early == ((1, 500.0) if person == 9 else (0, 0.0))


@pytest.mark.parametrize(
    ("person", "born", "code", "right", "drawn"),
    [
        *((21, 1990, 5, 2019, 1), (31, 1985, 7, 2010, 1)),
        # One year is left, that of the birth, and it's within the span.
        (22, 2013, 7, 2013, 0),
        # From 2022 to the start, and from the birth in 2011 on.
        *((23, 1970, 6, 2022, 1), (32, 2011, 7, 2013, 1)),
    ],
)
def test_more_years_of_entry(person, born, code, right, drawn):
    codes = ABROAD | {"cps_year_of_entry_code": code}
    filled = started(core((person, born)), persons([person], **codes))
    assert filled.table["entry_year"].tolist() == [right]
    counts = counted(filled.counts)
    assert "entry_before_birth" not in counts
    assert counts.get("entry_drawn", (0, 0.0))[0] == drawn


def test_new_columns_have_the_types_of_the_roster():
    """Words too, whatever type pandas would give them, and any labels."""

    def as_it_should(table):
        kinds_now = {name: str(kind) for name, kind in table.dtypes.items()}
        for name, kind in kinds().items():
            if name in kinds_now:
                kind = "object" if kind.startswith("text") else kind
                assert kinds_now[name] == kind, name

    table = core((1, 1980), (2, 1970))
    table.index = [5, 5]
    first = started(table, persons([1, 2]))
    assert first.table.index.tolist() == [5, 5]
    as_it_should(first.table)
    as_it_should(started(table[:0], persons([])).table)
    frame = packet(next_year(roster(2025, *HOME)), 4)
    frame.index = [5] * len(frame)
    ask = partial(newborn_facts, groups=tuple(ROSTER), seed=10)
    as_it_should(ask(frame, {100: 24_316}).table)
    old = cohort()
    new = facts(old).frames[2027]
    as_it_should(new.drop(columns=list(old.frames[2027])))


def test_each_year_of_a_span_has_the_same_chance():
    people = range(1, 4001)
    table = core(*((person, 1980) for person in people))
    filled = started(table, persons(people, **ABROAD))
    years = Counter(filled.table["entry_year"].tolist())
    assert years == {2010: 962, 2011: 987, 2012: 997, 2013: 1054}
    assert all(abs(n - 1000) < 110 for n in years.values())


def test_a_span_ends_with_the_start():
    table = core((1, 1980), (2, 2024))
    late = persons([1, 2], **ABROAD | {"cps_year_of_entry_code": 8})
    assert started(table, late).table["entry_year"].tolist() == [2024, 2024]
    after = persons([1, 2], **ABROAD | {"cps_year_of_entry_code": 9})
    message = refused("ORIGIN_CONTRADICTED", started, table, after)
    assert "2 row(s)" in message


def test_the_facts_of_the_start():
    table = core((1, 1980), (2, 1980), (3, 1999), (4, 2000), (5, 1970))
    people = persons(
        [5, 4, 3, 2, 1],
        cps_nativity_code=[72, 57, 73, 303, 57],
        cps_citizenship_code=[1, 1, 1, 4, 9],
        cps_year_of_entry_code=[7, 0, 7, 7, 0],
    )
    people["cps_educational_attainment"] = [None, *["bachelors_degree"] * 4]
    people["race_code"] = pd.array([1, 2, None, 2, 1], dtype="Int64")
    filled = started(table, people)
    new = filled.table[list(ROSTER["origins"])]
    assert new["foreign_born"].tolist() == [False, True, True, False, False]
    assert new["citizenship"].tolist() == [
        *("unknown", "naturalized", "citizen_by_birth"),
        *("citizen_by_birth", "citizen_by_birth"),
    ]
    came = new["entry_year"].notna().tolist()
    assert came == [False, True, True, False, True]
    # Number 3 is 25 and number 4 is 24, and nobody knows of number 5.
    assert new["education"].tolist() == [
        *["bachelors_degree"] * 3,
        *["unknown"] * 2,
    ]
    assert new["race_hispanic_origin"].tolist() == [
        *("group_a", "group_b", "unknown", "group_b", "group_a"),
    ]
    assert set(new["stratum"]) == {"household"}
    assert new["parity"].isna().all()
    assert counted(filled.counts) == {
        "entry_drawn": (3, 1500.0),
        "education_unknown": (2, 1000.0),
        "race_unknown": (1, 500.0),
    }
    check_year(filled.table, 2024, groups=("core", "origins"))
    assert_frame_equal(filled.table[list(table)], table)

    bare = people.drop(columns=["cps_educational_attainment", "race_code"])
    new = started(table, bare).table
    assert set(new["education"]) == {"unknown"}
    assert set(new["race_hispanic_origin"]) == {"unknown"}


def test_no_contradiction():
    """Born abroad to Americans, and born in a territory."""
    table = core((1, 1980), (2, 1980))
    people = persons(
        [1, 2],
        cps_nativity_code=[303, 72],
        cps_citizenship_code=[1, 1],
        cps_year_of_entry_code=[7, 7],
    )
    new = started(table, people).table
    assert new["entry_year"].tolist() == [2013, 2013]


@pytest.mark.parametrize(
    "codes",
    [
        {"cps_nativity_code": 57, "cps_citizenship_code": 4},
        {"cps_nativity_code": 57, "cps_citizenship_code": 5},
        {"cps_nativity_code": 303, "cps_citizenship_code": 1},
    ],
)
def test_origins_that_contradict_each_other(codes):
    people = persons([1], **codes)
    refused("ORIGIN_CONTRADICTED", started, core((1, 1980)), people)


def test_what_the_start_refuses():
    table, people = core((1, 1980)), persons([1])
    refused("NOT_THE_START", started, table.assign(year=2025), people)
    refused("PERSON_NOT_LISTED", started, table, persons([2]))
    refused("WRONG_AGE", started, table.assign(age=43), people)
    refused("WRONG_AGE", started, core((1, 2025)), people)
    # Rows of others are left out, whatever their codes.
    started(table, persons([1, 2], cps_nativity_code=[57, 999]))
    for name in ("nativity", "citizenship", "year_of_entry"):
        wrong = people.assign(**{f"cps_{name}_code": 999})
        message = refused("CODE_NOT_LISTED", started, table, wrong)
        assert name in message
        assert "999" not in message
    wrong = people.assign(race_code=pd.array([999], dtype="Int64"))
    refused("CODE_NOT_LISTED", started, table, wrong)
    refused("UNKNOWN_RULE", started, table, people, span_rule="middle")
    refused("UNKNOWN_RULE", started, table, people, span_rule=None)
    wrong = people.assign(cps_educational_attainment=" ")
    refused("BAD_WORD", started, table, wrong)
    refused("NOT_A_WHOLE_NUMBER", started, table, people, education_from=None)
    refused("NOT_A_WHOLE_NUMBER", started, table, people, seed="10")
    refused("NOT_A_WHOLE_NUMBER", started, table, people, draw=-1)
    refused("NOT_A_TABLE", started, table, None)
    refused("NOT_A_TABLE", started, None, people)
    for column in people:
        wrong = people.drop(columns=column)
        refused("WRONG_COLUMNS", started, table, wrong)
        wrong = people.astype({column: "float64"})
        refused("WRONG_COLUMNS", started, table, wrong)
    refused("WRONG_COLUMNS", started, started(table, people).table, people)
    refused("REPEATED_PERSON", started, table, persons([1, 1]))
    twice = pd.concat([table, table])
    refused("REPEATED_PERSON", started, twice, people)
    refused("NOT_A_PERSON", started, table, persons([1, -2]))
    refused("BAD_WEIGHT", started, table.assign(weight=np.nan), people)


def test_an_empty_start():
    filled = started(core((1, 1980))[:0], persons([]))
    assert len(filled.table) == 0
    kept = {name: str(kind) for name, kind in filled.table.dtypes.items()}
    assert kept["entry_year"] == kept["parity"] == "Int64"
    assert kept["foreign_born"] == "bool"


# How many children she has had


def family(*people):
    """``(id, age, home, parent, second parent)``; a man's id ends in 9."""
    rows = [
        (
            person,
            {
                **{"birth_year": 2024 - age, "household_id": home},
                **{"parent_person_id": one, "second_parent_person_id": two},
                "sex": "male" if person % 10 == 9 else "female",
            },
        )
        for person, age, home, one, two in people
    ]
    groups = ("core", "marriage", "parents", "origins")
    return roster(2024, *rows, groups=groups)


def pairs(*rows):
    table = pd.DataFrame(rows, columns=["person_id", "parent_person_id"])
    return table.astype("int64")


def born(person, count, *, ages=(5,), other=None):
    """Children of 5, or of these ages, who live with their mother."""
    return [
        (100 * person + n, ages[n % len(ages)], person, person, other)
        for n in range(count)
    ]


WOMEN = (
    *((10, 34, 10, None, None), *born(10, 2)),
    *((11, 34, 11, None, None), (1101, 5, 11, None, None)),
    (12, 48, 12, None, None),
    *((13, 48, 13, None, None), *born(13, 2)),
    *((14, 34, 14, None, None), *born(14, 1), (149, 40, 14, None, None)),
    (1411, 7, 14, 149, 14),
    *((15, 48, 15, None, None), *born(15, 4)),
    *((16, 40, 16, None, None), *born(16, 1)),
    (17, 14, 17, None, None),
    *((18, 52, 18, None, None), *born(18, 1)),
)
STEP = pairs((1411, 14))
RIGHT = {10: 2, 11: 0, 12: 2, 13: 3, 14: 1, 15: 4, 16: 1, 17: 0, 18: None}


def had(table, rule=RULE, step_pairs=STEP, **named):
    return births_so_far(
        table, rule, step_pairs=step_pairs, **({"seed": 10} | named)
    )


def parities(table):
    cells = table["parity"].astype("object")
    known = cells.where(cells.notna(), None).tolist()
    return dict(zip(table["person_id"].tolist(), known, strict=True))


@pytest.mark.parametrize("woman", RIGHT)
def test_births_so_far(woman):
    filled = had(family(*WOMEN))
    assert parities(filled.table)[woman] == RIGHT[woman]


@pytest.mark.parametrize(
    ("woman", "age", "children", "right"),
    [(24, 41, 1, 3), (25, 49, 0, 2), (31, 41, 0, 1), (32, 48, 2, 3)],
)
def test_more_women_whose_births_are_drawn(woman, age, children, right):
    table = family((woman, age, woman, None, None), *born(woman, children))
    filled = had(table)
    assert parities(filled.table)[woman] == right
    assert counted(filled.counts) == {"drawn_older": (1, 500.0)}


def test_who_was_counted_and_who_was_drawn():
    table = family(*WOMEN)
    filled = had(table)
    assert counted(filled.counts) == {
        "counted": (3, 1500.0),
        "drawn_possible_child": (1, 500.0),
        "drawn_older": (3, 1500.0),
    }
    assert parities(filled.table)[149] is None
    girls = table.loc[(table["age"] < 15) & table["sex"].eq("female")]
    assert len(girls) == 14
    assert {parities(filled.table)[girl] for girl in girls["person_id"]} == {0}
    assert_frame_equal(
        filled.table.drop(columns="parity"), table.drop(columns="parity")
    )
    assert str(filled.table["parity"].dtype) == "Int64"


def test_what_is_known_already_stays():
    table = family(*WOMEN)
    table["parity"] = table["parity"].mask(table["person_id"] == 12, 7)
    filled = had(table)
    assert parities(filled.table) == parities(had(family(*WOMEN)).table) | {
        12: 7
    }
    assert counted(filled.counts)["drawn_older"] == (2, 1000.0)
    again = had(filled.table)
    assert_frame_equal(again.table, filled.table)
    assert not counted(again.counts)


def test_whose_the_child_in_her_home_can_be():
    """From 15 to 49 years younger, under 18, and without a parent."""

    def drawn(age, child_age, *, step=(), **child):
        child = {"home": 1, "one": None, "two": None} | child
        table = family(
            (1, age, 1, None, None),
            (2, child_age, child["home"], child["one"], child["two"]),
        )
        rule = BirthsRule(49, RULE.shares, SOURCE)
        filled = had(table, rule, pairs(*step))
        return counted(filled.counts).get("drawn_possible_child") is not None

    assert drawn(30, 15)
    assert not drawn(30, 16)
    assert drawn(35, 17)
    assert not drawn(35, 18)
    assert drawn(49, 0)
    assert not drawn(30, 5, home=2)
    assert not drawn(30, 5, one=7)
    assert not drawn(30, 5, two=7)
    # A stepparent is no parent whom she could rule out.
    assert drawn(30, 5, one=7, step=[(2, 7)])
    # But of this one it's known that it isn't hers.
    assert not drawn(30, 5, one=1, step=[(2, 1)])
    assert not drawn(30, 5, step=[(2, 1)])


def test_the_edges_of_the_ages():
    table = family(
        *((n, n, n, None, None) for n in (14, 15, 40, 41)),
        *((48, 49, 48, None, None), (50, 50, 50, None, None)),
    )
    filled = had(table)
    assert counted(filled.counts) == {
        "counted": (2, 1000.0),
        "drawn_older": (2, 1000.0),
    }
    assert parities(filled.table)[14] == 0
    assert parities(filled.table)[50] is None


def test_a_child_with_the_same_parent_twice_is_one_child():
    table = family((1, 30, 1, None, None), (2, 5, 1, 1, 1))
    assert parities(had(table).table)[1] == 1


def test_a_girl_of_14_whom_a_child_names():
    table = family((1, 14, 1, None, None), (2, 0, 1, 1, None))
    filled = had(table)
    assert parities(filled.table)[1] == 0
    assert counted(filled.counts) == {"girl_with_a_child": (1, 500.0)}


def test_a_share_of_zero_is_never_drawn():
    none = Fraction(0)
    rule = BirthsRule(15, {0: none, 1: none, 2: Fraction(1), 5: none}, SOURCE)
    table = family(*((n, 48, n, None, None) for n in range(20, 29)))
    assert set(parities(had(table, rule).table).values()) == {2}
    table = family((1, 48, 1, None, None), *born(1, 3))
    assert parities(had(table, rule).table)[1] == 3


def test_the_shares_come_out():
    people = [n for n in range(1, 6001) if n % 10 != 9][:4000]
    table = family(*((n, 48, n, None, None) for n in people))
    found = Counter(parities(had(table).table).values())
    # Four standard errors of 4,000 draws.
    for births, share in RULE.shares.items():
        error = float(4000 * share * (1 - share)) ** 0.5
        assert abs(found[births] - 4000 * share) < 4 * error


@pytest.mark.parametrize(
    ("counts_to", "shares"),
    [
        (40, {0: FIFTH}),
        (40, {}),
        (40, {0: Fraction(3, 2), 1: Fraction(-1, 2)}),
        (40, {-1: Fraction(1)}),
        (14, {0: Fraction(1)}),
        (50, {0: Fraction(1)}),
    ],
)
def test_bad_shares(counts_to, shares):
    refused("BAD_SHARES", BirthsRule, counts_to, shares, SOURCE)


def test_what_a_births_rule_takes():
    shares = {np.int64(1): Fraction(1), 0: 0}
    rule = BirthsRule(np.int16(15), shares, SOURCE)
    shares[0] = 1
    assert (rule.counts_to, dict(rule.shares)) == (15, {0: 0, 1: 1})
    with pytest.raises(TypeError):
        rule.shares[0] = 1
    with pytest.raises(FrozenInstanceError):
        rule.counts_to = 20
    assert BirthsRule(49, {0: 1}, SOURCE).counts_to == 49
    # NumPy's narrow numbers would run over.
    narrow = {n: Fraction(1) * np.int8(1) / 200 for n in range(200)}
    assert sum(BirthsRule(49, narrow, SOURCE).shares.values()) == 1
    for count in (True, 1.0, "1", None):
        refused("NOT_A_WHOLE_NUMBER", BirthsRule, 40, {count: 1}, SOURCE)
        refused("NOT_A_WHOLE_NUMBER", BirthsRule, count, {0: 1}, SOURCE)
    for share in (True, "1", None, np.nan, np.timedelta64(1)):
        refused("NOT_A_NUMBER", BirthsRule, 40, {0: share}, SOURCE)
    refused("NOT_A_MAPPING", BirthsRule, 40, [1], SOURCE)
    refused("SOURCE_MISSING", BirthsRule, 40, {0: 1}, "a book")


def test_what_births_so_far_refuses():
    table = family(*WOMEN)
    for name in ("household_id", "parent_person_id"):
        message = refused("HOME_MISSING", had, table.drop(columns=name))
        assert name in message
    homeless = table.astype({"household_id": "Int64"})
    homeless.loc[3, "household_id"] = pd.NA
    refused("HOME_MISSING", had, homeless)
    refused("WRONG_COLUMNS", had, table.drop(columns="age"))
    refused("WRONG_COLUMNS", had, table.astype({"age": "float64"}))
    refused("BAD_WORD", had, table.assign(sex="woman"))
    refused("BAD_WEIGHT", had, table.assign(weight=0.0))
    refused("REPEATED_PERSON", had, pd.concat([table, table[:1]]))
    refused("NOT_A_TABLE", had, table, step_pairs=None)
    refused("WRONG_COLUMNS", had, table, step_pairs=pd.DataFrame())
    twice = pairs((1411, 14), (1411, 14))
    refused("REPEATED_PERSON", had, table, step_pairs=twice)
    # A child can have two.
    had(table, step_pairs=pairs((1411, 14), (1411, 149)))
    empty = pd.DataFrame({"person_id": [], "parent_person_id": []})
    assert parities(had(table, step_pairs=empty).table)[14] == 2
    for wrong in (None, 14.0, "14", True):
        frame = STEP.astype("object").assign(parent_person_id=wrong)
        refused("NOT_A_WHOLE_NUMBER", had, table, step_pairs=frame)
    refused("WRONG_ARGUMENT", had, table, RULE.shares)


# Arrivals


def cohort(*donors, year=2027, homes=True, **columns):
    """A schedule from the builder, with homes and parents by hand.

    The first one is number 200, a married woman of 40 whose spouse isn't
    here.
    """
    donors = donors or ({},)
    known = {"entry_age": 40, "is_female": True, "weight": 1.0}
    known |= {"source_year": 2024, "peinusyr": 7, "prcitshp": 5}
    known |= {"penatvty": 303, "foreign_born": True}
    table = pd.DataFrame([known | donor for donor in donors])
    table.insert(0, "person_id", range(501, 501 + len(table)))
    schedule = build_entrant_schedule(
        table,
        {year: 0.5 * len(table)},
        allocator=SyntheticPersonIdAllocator(200),
    )
    if homes:
        at_home(schedule.frames[year], **columns)
    return schedule


def at_home(frame, **columns):
    size = len(frame)
    nobody = pd.array([None] * size, dtype="Int64")
    known = {
        "household_id": np.arange(9000, 9000 + size),
        "marital_status": ["married"] + ["never_married"] * (size - 1),
        "spouse_person_id": nobody,
        "parent_person_id": nobody,
        "second_parent_person_id": nobody,
    }
    for name, cells in (known | columns).items():
        frame[name] = cells


def facts(schedule, **named):
    asked = {"step_pairs": pairs(), "groups": tuple(ROSTER), "seed": 10}
    link = partial(arrival_facts, code_lists=LISTS, births_rule=RULE)
    # The plan's own check that a link only adds columns.
    return _linked(partial(link, **(asked | named)), schedule)


def test_the_arrival_of_2027(admitted):
    before = cohort()
    after = facts(before)
    row = told(after.frames[2027], 200)
    right = {
        **{"year": 2026, "age": 40, "birth_year": 1986, "birth_month": 1},
        **{"birth_day": 3, "birth_date_drawn": True, "entry_year": 2027},
        **{"citizenship": "not_a_citizen", "stratum": "household"},
        **{"no_link_reason": "spouse_absent", "widowhood_year": None},
        **{"late_spouse_person_id": None, "claimed": False, "parity": 0},
        **{"education": "unknown", "race_hispanic_origin": "unknown"},
        **{"di_entitled": False, "di_event": "none", "claim_plan": None},
        **{"earnings": 0.0, "earnings_domain": False, "u_w": None},
        **dict.fromkeys(ROSTER["admitted"], False),
        **{"donor_peinusyr": 7, "foreign_born": True},
    }
    assert {name: row[name] for name in right} == right
    old = before.frames[2027]
    assert_frame_equal(after.frames[2027][list(old)], old)
    assert "citizenship" not in old
    assert after.alignment == before.alignment
    assert after.provenance == before.provenance


def test_an_arrival_passes_the_checks_of_its_first_year():
    first = roster(2026, *HOME)
    book = begun(first)
    book.add("arrival", 2027, 200)
    frame = pd.concat([first, facts(cohort()).frames[2027]])
    filled = newborn_facts(next_year(frame), {}, groups=tuple(ROSTER), seed=10)
    table = closed(book, filled.table)
    assert told(table, 200)["no_link_reason"] == "spouse_absent"


def test_the_family_that_arrives():
    """She has a child here, one is his, and he is linked to her."""
    log = {}
    people = ({}, {"entry_age": 41, "is_female": False}, {"entry_age": 8})
    known = {
        "household_id": [9000] * 4,
        "marital_status": [*["married"] * 2, *["never_married"] * 2],
        "spouse_person_id": pd.array([201, 200, None, None], dtype="Int64"),
        "parent_person_id": pd.array([None, None, 200, 201], dtype="Int64"),
        "second_parent_person_id": pd.array(
            [None, None, 201, 200], dtype="Int64"
        ),
    }
    schedule = cohort(*people, {"entry_age": 9}, **known)
    done = facts(schedule, step_pairs=pairs((203, 200)), log=log)
    frame = done.frames[2027]
    assert parities(frame) == {200: 1, 201: None, 202: 0, 203: 0}
    assert frame["no_link_reason"].isna().all()
    assert list(log) == [2027]
    assert counted(log[2027]) == {"counted": (1, 500.0)}


def test_nobody_knows_the_births_of_an_arrival_of_50():
    ages = (14, 49, 50, 70)
    schedule = cohort(*({"entry_age": age} for age in ages))
    births = parities(facts(schedule).frames[2027])
    assert births == {200: 0, 201: births[201], 202: None, 203: None}
    assert births[201] is not None


def test_columns_that_the_plan_brought_stay():
    brought = {
        **{"education": "bachelors_degree", "race_hispanic_origin": "own"},
        **{"no_link_reason": "abroad", "widowhood_year": 1999},
        **{"parity": pd.array([3], dtype="Int64")},
    }
    row = told(facts(cohort(**brought)).frames[2027], 200)
    kept = {n: row[n] for n in brought if n != "parity"}
    assert kept == {n: c for n, c in brought.items() if n != "parity"}
    assert row["parity"] == 3


@pytest.mark.parametrize(
    ("name", "cell"),
    [
        *(("education", None), ("claimed", None), ("no_link_reason", None)),
        *(("parity", pd.array([None], dtype="Int64")), ("stratum", pd.NA)),
    ],
)
def test_a_column_that_lacks_what_an_arrival_needs(name, cell):
    """A link can't fill it, and it mustn't stay empty unseen."""
    schedule = cohort(**{name: cell})
    message = refused("CELL_MISSING", facts, schedule)
    assert name in message


def test_what_arrival_facts_refuses():
    for name in (
        *("household_id", "marital_status", "spouse_person_id"),
        *("parent_person_id", "second_parent_person_id"),
    ):
        schedule = cohort()
        del schedule.frames[2027][name]
        assert name in refused("HOME_MISSING", facts, schedule)
    refused("HOME_MISSING", facts, cohort(homes=False))
    nothing = cohort()
    nothing.frames[2027] = None
    refused("NOT_A_TABLE", facts, nothing)
    refused("HOME_MISSING", facts, cohort(marital_status=None))
    refused("BAD_WORD", facts, cohort(marital_status="single"))
    refused("CODE_NOT_LISTED", facts, cohort({"prcitshp": 3}))
    refused("ORIGIN_CONTRADICTED", facts, cohort({"foreign_born": False}))
    refused("WRONG_COLUMNS", facts, cohort(birth_month=5))
    refused("NOT_A_MAPPING", facts, cohort(), log=[])
    refused("WRONG_ARGUMENT", facts, cohort(), births_rule=None)
    refused("WRONG_ARGUMENT", facts, cohort(), code_lists={})
    ask = partial(arrival_facts, step_pairs=pairs(), groups=(), seed=10)
    refused("WRONG_ARGUMENT", ask, {}, LISTS, RULE)
    late = cohort()
    late.frames[2028] = late.frames.pop(2027)
    refused("WRONG_YEAR", facts, late)
    for name in ("year", "entry_year"):
        late = cohort()
        late.frames[2027][name] += 1
        refused("WRONG_YEAR", facts, late)
    unknown = pd.array([None], dtype="boolean")
    refused("CELL_MISSING", facts, cohort(foreign_born=unknown))
    # One id in two cohorts.
    both = cohort()
    both.frames[2028] = cohort(year=2028).frames[2028]
    refused("REPEATED_PERSON", facts, both)
    log = {}
    refused("REPEATED_PERSON", facts, both, log=log)
    assert log == {}


def test_inside_a_plan_of_a_whole_run():
    log = {}

    def link(schedule):
        for frame in schedule.frames.values():
            at_home(frame)
        return arrival_facts(
            *(schedule, LISTS, RULE),
            **{"step_pairs": pairs(), "groups": tuple(ROSTER)},
            **{"seed": 10, "log": log},
        )

    here = [(n, {"birth_year": 1964, "weight": 175.0}) for n in range(1, 6)]
    donors = joint._donors([1.0] * 8, range(30, 38))
    plan = joint._plan([100], donors=donors, link=link)
    plan = replace(plan, carried_columns=())
    run = joint._run(roster(2025, *here), plan, joint._law([200]))
    assert run.passes == 2
    assert list(log) == [2026]
    # Every second donor is a woman, and none has a child.
    assert log[2026]["people"].tolist() == [4, 0, 0, 0]
    came = run.schedule.frames[2026]
    assert came["claimed"].tolist() == [False] * 8
    assert came["entry_year"].tolist() == [2026] * 8
    closing = run.population.projection.slices[-1]
    assert closing["person_id"].isin(came["person_id"]).any()
    filled = newborn_facts(closing, {}, groups=tuple(ROSTER), seed=10)
    check_year(filled.table[list(kinds())], 2026, groups=tuple(ROSTER))


def test_a_link_that_wrote_over_the_schedule_would_be_refused():
    def overwritten(schedule):
        done = arrival_facts(
            *(schedule, LISTS, RULE),
            **{"step_pairs": pairs(), "groups": (), "seed": 10},
        )
        for frame in done.frames.values():
            frame["entry_year"] = 2010
        return done

    with pytest.raises(EntrantColumnRefused):
        _linked(overwritten, cohort())


def test_birth_dates_of_arrivals_cover_the_year():
    size = 3000
    donors = ({"entry_age": 26 + n % 2} for n in range(size))
    frame = facts(cohort(*donors)).frames[2027]
    # Born in 1999 or in 2000, a leap year.
    dates = frame[["birth_year", "birth_month", "birth_day"]]
    assert set(dates["birth_year"]) == {1999, 2000}
    days = Counter(dates["birth_month"])
    assert days.keys() == set(range(1, 13))
    for month, found in days.items():
        share = calendar.monthrange(2000, month)[1] / 366
        error = (size * share * (1 - share)) ** 0.5
        assert abs(found - size * share) < 4.5 * error
    place = frame["person_id"].tolist().index(200)
    assert dates.iloc[place].tolist() == [2000, 1, 3]


# Code lists


def test_what_a_code_list_takes():
    given = {
        "foreign_born": {57: np.False_},
        "citizenship": {-1: "unknown"},
        "entry_years": {0: None, np.int64(1): [1990, np.int16(1995)]},
        "race": {1: "group_a"},
        "source": SOURCE,
    }
    lists = CodeLists(**given)
    given["race"][1] = "group_b"
    given["entry_years"][1][0] = 1900
    assert lists.race[1] == "group_a"
    assert lists.entry_years[1] == (1990, 1995)
    assert lists.foreign_born[57] is False
    with pytest.raises(TypeError):
        lists.race[2] = "group_b"
    for name, wrong in (
        *(("foreign_born", {57: 1}), ("foreign_born", {57: None})),
        *(("citizenship", {1: "citizen"}), ("citizenship", {1: None})),
        *(("entry_years", {1: 1990}), ("entry_years", {1: (1995, 1990)})),
        *(("entry_years", {1: (1990,)}), ("entry_years", {1: "90"})),
        *(("race", {1: " "}), ("race", {1: 5})),
    ):
        message = refused("BAD_CODE_LIST", CodeLists, **given | {name: wrong})
        assert name in message
    for wrong in ({True: "group_a"}, {"1": "group_a"}, {None: "group_a"}):
        refused("NOT_A_WHOLE_NUMBER", CodeLists, **given | {"race": wrong})
    refused("NOT_A_MAPPING", CodeLists, **given | {"race": ["group_a"]})
    refused("SOURCE_MISSING", CodeLists, **given | {"source": "a list"})


# What every newcomer has


def test_the_first_cells():
    lines = origins.FIRST_CELLS
    assert {"disability", "claims", "pay", "pay_memory"} <= lines.keys()
    here = {"core", "marriage", "parents", "origins"}
    assert not here & lines.keys()
    known = {
        (group, name): cell
        for group in ("disability", "claims", "pay", "pay_memory")
        for name, cell in lines[group].items()
        if cell is not None
    }
    assert known == {
        ("disability", "di_entitled"): False,
        ("disability", "di_converted"): False,
        ("disability", "di_event"): "none",
        ("claims", "claimed"): False,
        ("pay", "earnings"): 0.0,
        ("pay_memory", "earnings_domain"): False,
    }
    for group in ("disability", "claims", "pay", "pay_memory"):
        assert lines[group].keys() == ROSTER[group].keys()
    with pytest.raises(TypeError):
        lines["pay"]["earnings"] = 1.0


def test_the_first_cells_of_groups_that_come_later():
    later = {
        "pay_law": {"pay_law": "text"},
        "couple": {"couple_id": "Int64", "couple_word": "text?"},
        "admitted": dict.fromkeys(("admitted_pay", *MARKERS), "bool"),
    }
    lines = origins._lines(later)
    assert lines["pay_law"] == {"pay_law": "nobody"}
    assert lines["couple"] == {"couple_id": None, "couple_word": None}
    assert lines["admitted"] == {"admitted_pay": False}
    assert not later.keys() & origins._lines({}).keys()


def test_the_group_and_its_words():
    assert list(ROSTER["origins"].items()) == [
        *(("foreign_born", "bool"), ("entry_year", "Int64")),
        *(("citizenship", "text"), ("education", "text")),
        *(("race_hispanic_origin", "text"), ("stratum", "text")),
        ("parity", "Int64"),
    ]
    assert set(WORDS["roster"]["citizenship"]) == {
        *("citizen_by_birth", "naturalized", "not_a_citizen", "unknown"),
    }
    assert "race_hispanic_origin" not in WORDS["roster"]
    table = started(core((1, 1980)), persons([1])).table
    refused(
        "BAD_WORD",
        *(check_year, table.assign(citizenship="citizen"), 2024),
        groups=("core", "origins"),
    )


# Drawn rosters


def drawn_town(draw, first=1):
    """People of all ages in homes, some of them with parents."""
    people, codes, step = [], [], []
    for home in range(1, draw.randrange(4, 9)):
        adults = [draw.randrange(14, 60) for _ in range(draw.randrange(1, 4))]
        ids = []
        for age in adults:
            person = first + len(people)
            ids.append(person)
            people.append((person, age, home, None, None))
        for _ in range(draw.randrange(4)):
            person = first + len(people)
            links = [draw.choice([None, *ids]) for _ in range(2)]
            people.append((person, draw.randrange(21), home, *links))
            for parent in {*links} - {None}:
                if draw.random() < 0.3:
                    step.append((person, parent))
    for _ in people:
        abroad = draw.random() < 0.5
        code = draw.choice([0, 7, 2, 8]) if not abroad else None
        codes.append(
            {
                "cps_nativity_code": 303 if abroad else 72,
                "cps_citizenship_code": (
                    draw.choice([1, 4, 5, 9]) if abroad else 1
                ),
                "cps_year_of_entry_code": (
                    draw.choice([7, 2, 8]) if abroad else code
                ),
            }
        )
    table = family(*people).drop(columns=list(ROSTER["origins"]))
    weights = [draw.randrange(1, 10**6) / 7 for _ in people]
    ids = [person for person, *_ in people]
    codes = pd.DataFrame(codes).assign(person_id=ids)
    return table.assign(weight=weights), codes, pairs(*step)


def both(table, codes, step):
    """The origins of the start, with the births; and both counts."""
    first = started(table, codes)
    second = had(first.table, step_pairs=step)
    counts = pd.concat([first.counts, second.counts], ignore_index=True)
    return second.table, counts


@pytest.mark.parametrize("part", range(10))
def test_drawn_rosters(part):
    for number in range(30 * part, 30 * part + 30):
        draw = random.Random(number)
        table, codes, step = drawn_town(draw)
        found, counts = both(table, codes, step)

        # The order of rows, and their labels, tell nothing.
        mixed = table.sample(frac=1, random_state=number)
        mixed.index = [0] * len(mixed)
        again, same = both(
            mixed,
            codes.sample(frac=1, random_state=number + 1),
            step.sample(frac=1, random_state=number + 2),
        )
        assert again["person_id"].tolist() == mixed["person_id"].tolist()
        assert_frame_equal(by_person(again), by_person(found))
        # To the last digit, whatever the order of the weights.
        assert_frame_equal(same, counts, check_exact=True)

        # One more person, in a home of his own, changes nobody else.
        size = len(table)
        new = family((size + 900, 30, 900, None, None))
        more = pd.concat([new[list(table)], table], ignore_index=True)
        listed = pd.concat([codes, persons([size + 900], **ABROAD)])
        wider, _ = both(more, listed, step)
        assert_frame_equal(wider.iloc[1:].reset_index(drop=True), found)

        # Nobody came before the birth or after the start.
        came = found["entry_year"].dropna()
        assert (came >= found["birth_year"][came.index]).all()
        assert (came <= 2024).all()

        # Counted from the children's side.
        not_hers = set(step.itertuples(index=False, name=None))
        links, open_homes = Counter(), {}
        for row in found.itertuples(index=False):
            named = {row.parent_person_id, row.second_parent_person_id}
            named = {n for n in named if not pd.isna(n)}
            own = {n for n in named if (row.person_id, n) not in not_hers}
            links.update(own)
            if row.age < 18 and not own:
                near = open_homes.setdefault(row.household_id, [])
                near.append((row.age, row.person_id))
        right = of_them = women = 0
        for row in found.itertuples(index=False):
            if row.sex != "female" or not 15 <= row.age <= 40:
                continue
            if not any(
                15 <= row.age - age <= 49
                and (child, row.person_id) not in not_hers
                for age, child in open_homes.get(row.household_id, ())
            ):
                women += 1
                right += links[row.person_id]
                of_them += row.parity
        assert of_them == right
        assert counted(counts).get("counted", (0,))[0] == women
        # Nobody has fewer than her children in the table.
        known = found[found["parity"].notna() & (found["age"] >= 15)]
        for row in known.itertuples(index=False):
            assert row.parity >= links[row.person_id]


def test_births_in_any_order_of_rows():
    others = [
        (n, {"birth_year": 1990 + n, "race_hispanic_origin": f"word {n}"})
        for n in range(10, 16)
    ]
    frame = packet(roster(2026, *others), *range(10, 16))
    months = {100 + n: at(2026, 1 + 2 * n) for n in range(6)}
    ask = partial(newborn_facts, groups=tuple(ROSTER), seed=10)
    found = ask(frame, months)
    mixed = frame.sample(frac=1, random_state=3)
    mixed.index = [7] * len(mixed)
    turned = dict(reversed(months.items()))
    again = ask(mixed, turned)
    assert again.table.index.tolist() == [7] * len(mixed)
    assert_frame_equal(by_person(again.table), by_person(found.table))
    assert_frame_equal(again.counts, found.counts)
    for n in range(6):
        child = told(found.table, 100 + n)
        assert child["race_hispanic_origin"] == f"word {n + 10}"
        assert child["birth_month"] == 1 + 2 * n


def test_arrivals_in_any_order_of_rows():
    def mixed(schedule):
        frame = schedule.frames[2027].sample(frac=1, random_state=3)
        frame.index = [7] * len(frame)
        schedule.frames[2027] = frame
        return schedule

    codes = [1, 4, 5, 9, 9, 5, 4, 1, 5]
    donors = [
        {"entry_age": 30 + n, "prcitshp": code} for n, code in enumerate(codes)
    ]
    status = ["married" if n % 2 else "divorced" for n in range(9)]
    known = {"marital_status": status}
    found = facts(cohort(*donors, **known)).frames[2027]
    again = facts(mixed(cohort(*donors, **known))).frames[2027]
    assert again["person_id"].tolist() != found["person_id"].tolist()
    assert again.index.tolist() == [7] * 9
    assert_frame_equal(by_person(again), by_person(found))
    words = by_person(found)["citizenship"]
    assert words.tolist() == [LISTS.citizenship[code] for code in codes]


def test_no_function_changes_what_it_got():
    table, codes, step = drawn_town(random.Random(5))
    frame = packet(next_year(roster(2025, *HOME)), 4)
    schedule, months = cohort(), {100: 24_316}
    first = started(table, codes).table
    held = [table, codes, step, frame, schedule.frames[2027], first]
    copies = [one.copy(deep=True) for one in held]
    both(table, codes, step)
    had(first, step_pairs=step)
    newborn_facts(frame, months, groups=tuple(ROSTER), seed=10)
    arrival_facts(
        *(schedule, LISTS, RULE),
        **{"step_pairs": step, "groups": tuple(ROSTER), "seed": 10},
    )
    for one, copy in zip(held, copies, strict=True):
        assert_frame_equal(one, copy)
    assert months == {100: 24_316}


def test_the_new_schedule_shares_nothing_with_the_old():
    old, new = cohort(), cohort()
    done = arrival_facts(
        *(new, LISTS, RULE),
        **{"step_pairs": pairs(), "groups": (), "seed": 10},
    )
    done.frames[2027].loc[:, "birth_year"] = 1950
    done.alignment[2027].clear()
    done.provenance.clear()
    assert_frame_equal(new.frames[2027], old.frames[2027])
    assert new.alignment == old.alignment
    assert new.provenance == old.provenance


def test_another_draw_gives_other_facts():
    people = range(1, 400)
    table = core(*((person, 1980) for person in people))
    codes = persons(people, **ABROAD)
    one, two = (started(table, codes, draw=d).table for d in (0, 1))
    moved = (one["entry_year"] != two["entry_year"]).mean()
    assert 0.6 < moved < 0.9
    assert two["entry_year"][0] == 2010 + (
        word(10, "entry_year", 1, draw=1) * 4 >> 64
    )


@pytest.mark.parametrize(("seed", "draw"), [(10, 1), (11, 0)])
def test_each_draw_and_each_seed_reaches_every_word(seed, draw):
    named = {"seed": seed, "draw": draw}

    def number(kind, person):
        return word(seed, kind, person, draw=draw)

    women = range(20, 29)
    table = family(*((n, 48, n, None, None) for n in women))
    rule = BirthsRule(40, dict.fromkeys(range(100), Fraction(1, 100)), SOURCE)
    births = parities(had(table, rule, **named).table)
    assert births == {n: number("births_so_far", n) * 100 >> 64 for n in women}

    people = [(n, {"birth_year": 1990}) for n in range(10, 16)]
    frame = packet(roster(2026, *people), *range(10, 16))
    children = range(100, 106)
    months = dict.fromkeys(children, at(2026, 5))
    filled = newborn_facts(frame, months, groups=tuple(ROSTER), **named)
    for child in children:
        day = 1 + (number("birth_day", child) * 31 >> 64)
        assert told(filled.table, child)["birth_day"] == day

    donors = [{"entry_age": 48}] * 6
    schedule = cohort(*donors)
    found = facts(schedule, births_rule=rule, **named).frames[2027]
    assert parities(found) == {
        n: number("births_so_far", n) * 100 >> 64 for n in found["person_id"]
    }
    for person in found["person_id"].tolist():
        days = number("birth_date", person) * 365 >> 64
        day = datetime.date(1978, 1, 1) + datetime.timedelta(days=days)
        row = told(found, person)
        assert (row["birth_month"], row["birth_day"]) == (day.month, day.day)
