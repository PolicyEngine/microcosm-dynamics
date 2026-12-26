"""Who loses a spouse in a run in which people also arrive and leave.

Everybody is made up.  Every hand case fixes the deaths, departures and
arrivals, so each expected cell can be read off the case.
"""

from __future__ import annotations

import random
from dataclasses import replace
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest
from pandas.testing import assert_frame_equal

from populace_dynamics.baselines.base import BaselineYearAwareMortality
from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.engine.entrant_schedule import ENTRY_KIND_IMMIGRANT
from populace_dynamics.engine.loop import PeriodContext, PeriodModules
from populace_dynamics.engine.steps import advance_age
from populace_dynamics.joined.lives_book import EventBook, gives_back, word
from populace_dynamics.joined.yearly_table import (
    ROSTER,
    WORDS,
    check_rows,
    check_year,
    empty_rows,
)
from populace_dynamics.open_population import living_marriages
from populace_dynamics.open_population.conventions import (
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.events import EventLedger, FlowEvent
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.living_marriages import (
    NOBODY_MARRIES_OR_DIVORCES,
    LivingMarriages,
    OutsidePartners,
    open_couples,
)
from populace_dynamics.open_population.marital_merge import (
    settle_marital_state,
)
from populace_dynamics.open_population.relational import ExitAwareMaritalStep
from tests.joined.test_yearly_table import refused, rows

GROUPS = ("core", "marriage", "parents", "disability", "claims", "couple")
COLUMNS = {n: kind for group in GROUPS for n, kind in ROSTER[group].items()}
KEPT = (*ROSTER["marriage"], *ROSTER["couple"])
READ = ("person_id", "year", "birth_year", "sex", "weight", *KEPT)
KINDS = {
    "death": PopulationEventKind.DEATH,
    "departure": PopulationEventKind.EMIGRATION,
    "arrival": PopulationEventKind.SCHEDULED_ENTRY,
}
MADE_UP = ConventionSource("made up", ConventionStatus.INVENTED)
GAP = {"female": -2, "male": 2}


# People, ledgers and years


def person(number, sex, born, tie=None, **cells):
    """Somebody made up; ``tie`` is a spouse's number, a reason or nothing."""
    out = {
        **dict.fromkeys(COLUMNS),
        **{"person_id": number, "sex": sex, "birth_year": born},
        **{"birth_month": 6, "birth_day": 2, "birth_date_drawn": False},
        **{"weight": 1000.0 + number, "household_id": number},
        **{"entry_kind": "incumbent", "di_entitled": False},
        **{"di_converted": False, "di_event": "none", "claimed": False},
        "marital_status": "never_married" if tie is None else "married",
        "spouse_person_id": tie if isinstance(tie, int) else None,
        "no_link_reason": tie if isinstance(tie, str) else None,
    }
    return out | cells


def roster(year, *people):
    table = pd.DataFrame(
        [p | {"year": year, "age": year - p["birth_year"]} for p in people],
        columns=list(COLUMNS),
        dtype="object",
    )
    return table.astype(
        {
            name: "object" if kind.startswith("text") else kind
            for name, kind in COLUMNS.items()
        }
    )


def ledger(*events):
    """A run's ledger from (kind, year, numbers)."""
    return EventLedger(
        [
            FlowEvent(
                number,
                year,
                KINDS[kind],
                1000.0 + number,
                ENTRY_KIND_IMMIGRANT if kind == "arrival" else None,
            )
            for kind, year, *numbers in events
            for number in numbers
        ]
    )


def man_of_77(asked, year):
    """Only a man of 77 dies, and he surely does."""
    return np.where((asked["sex"] == "male") & (asked["age"] == 77), 1.0, 0.0)


def always(chance):
    return lambda asked, year: np.full(len(asked), chance)


def step(deaths=man_of_77, seed=10, book=None):
    return LivingMarriages(
        OutsidePartners(deaths, GAP, MADE_UP),
        NOBODY_MARRIES_OR_DIVORCES,
        seed,
        book,
    )


def context(year, draw=0):
    return PeriodContext(
        period_index=year - 2025, year=year, draw_index=draw, metadata={}
    )


def aged(table, *gone, come=None):
    """The next year's frame, without whoever has gone."""
    parts = [table[~table["person_id"].isin(gone)]]
    if come is not None:
        parts.append(come)
    out = pd.concat(parts, ignore_index=True)
    return out.assign(year=out["year"] + 1, age=out["age"] + 1)


def carried(frame, result, draw=0, year=None):
    """The roster after a step; an empty frame can't tell its year."""
    year = int(frame["year"].iloc[0]) if year is None else year
    return settle_marital_state(frame, context(year, draw), result)


def cells(table, *columns):
    """Each person's cells, with None for a missing one."""
    out = table[["person_id", *columns]].astype("object")
    out = out.where(out.notna(), None)
    return {row[0]: row[1:] for row in out.itertuples(index=False, name=None)}


def counted(result):
    return {
        (kind, sex): (people, weight)
        for kind, sex, people, weight in result.exposure.itertuples(
            index=False, name=None
        )
    }


# 31 December 2025; husbands are two years older than their wives.
SINCE = {
    **dict.fromkeys((1, 2), 1970),
    **dict.fromkeys((3, 4), 2005),
    **dict.fromkeys((5, 6), 2020),
    **dict.fromkeys((7, 8), 1975),
}
VILLAGE = tuple(
    person(number, *rest, marriage_year=SINCE.get(number))
    for number, *rest in (
        (1, "male", 1944, 2),
        (2, "female", 1948, 1),
        (3, "female", 1980, 4),
        (4, "male", 1978, 3),
        (5, "male", 1993, 6),
        (6, "female", 1995, 5),
        (7, "male", 1950, 8),
        (8, "female", 1952, 7),
        (9, "female", 1950, "link_missing"),
        (10, "male", 1960, "separated"),
        (11, "male", 2009, "link_missing"),
        (12, "female", 1906, "link_missing"),
    )
)
IN_2026 = (("death", 2026, 1, 7, 8), ("departure", 2026, 4))


def in_2026(deaths=man_of_77, *more, seed=10, draw=0, people=VILLAGE):
    """The village's frame of 2026 and what the step makes of it."""
    book = ledger(*IN_2026, *more)
    left = [e.person_id for e in book.events if e.year == 2026]
    frame = aged(roster(2025, *people), *left)
    found = step(deaths, seed).bind(book)(frame, context(2026, draw), None)
    return book, frame, found


def in_order(first, last, table, book, deaths=man_of_77, seed=10, draw=0):
    """Years without a harness: each one's frame, result and roster."""
    out = {}
    bound = step(deaths, seed).bind(book)
    for year in range(first, last + 1):
        events = book.events_for_year(year)
        gone = [
            e.person_id
            for e in events
            if e.kind is not PopulationEventKind.SCHEDULED_ENTRY
        ]
        came = [
            e.person_id
            for e in events
            if e.kind is PopulationEventKind.SCHEDULED_ENTRY
        ]
        come = NEWCOMERS[NEWCOMERS["person_id"].isin(came)]
        frame = aged(table, *gone, come=come.assign(year=year - 1))
        result = bound(frame, context(year, draw), None)
        table = carried(frame, result, draw)
        out[year] = (frame, result, table)
    return out


#: They arrive in 2028; their husbands were in the village at the start.
NEWCOMERS = roster(
    2027,
    person(21, "female", 1951, 20, marriage_year=1980),
    person(23, "female", 1972, 22, marriage_year=1999),
).assign(entry_kind=ENTRY_KIND_IMMIGRANT)
TWO_MORE = (
    person(20, "male", 1949, "spouse_absent"),
    person(22, "male", 1970, "spouse_absent"),
)
#: A roster takes nobody of 121, so number 12 dies in 2027.
HISTORY = (
    ("death", 2026, 1, 7, 8, 20),
    ("departure", 2026, 4, 22),
    ("departure", 2027, 5, 6),
    ("death", 2027, 12),
    ("arrival", 2028, 21, 23),
)


# The first year, by hand


def test_the_village_in_2026():
    _, frame, found = in_2026()
    after = found.sim_years
    assert list(after) == ["person_id", "year", *KEPT]
    assert after["person_id"].tolist() == [2, 3, 5, 6, 9, 10, 11, 12]
    assert (after["year"] == 2026).all()
    state = cells(after, "marital_status", "spouse_person_id")
    assert state == {
        2: ("widowed", None),
        3: ("married", None),
        5: ("married", 6),
        6: ("married", 5),
        9: ("widowed", None),
        10: ("married", None),
        11: ("married", None),
        12: ("widowed", None),
    }
    # The reason, the widowhood and the late spouse.
    names = ("no_link_reason", "widowhood_year", "late_spouse_person_id")
    assert cells(after, *names) == {
        2: (None, 2026, 1),
        3: ("abroad", None, None),
        5: (None, None, None),
        6: (None, None, None),
        9: (None, 2026, None),
        10: ("separated", None, None),
        11: ("link_missing", None, None),
        12: (None, 2026, None),
    }
    assert cells(after, *ROSTER["couple"]) == {
        2: (None, None, None),
        3: (2005, 4, 2026),
        5: (2020, None, None),
        6: (2020, None, None),
        **dict.fromkeys((9, 10, 11, 12), (None, None, None)),
    }

    dead = (2026, None, "partner_death")
    assert_frame_equal(
        found.panel,
        rows("events", *((*dead, who, None, "drawn") for who in (9, 12))),
    )
    assert counted(found) == {
        ("widowed", "female"): (1, 1002.0),
        ("spouse_left", "female"): (1, 1003.0),
        ("spouse_abroad", "female"): (1, 1003.0),
        ("partner_died", "female"): (2, 2021.0),
        ("partner_alive", "male"): (1, 1010.0),
        ("partner_too_young", "male"): (1, 1011.0),
    }
    assert found.births.empty
    assert list(found.births) == ["parent_person_id", "birth_year"]
    check_year(carried(frame, found), 2026, groups=GROUPS)


def test_a_departure_widows_nobody():
    """Number 3 stays married, whatever becomes of partners without a row."""
    _, _, found = in_2026(always(1.0))
    names = ("marital_status", "no_link_reason", *ROSTER["couple"])
    state = cells(found.sim_years, *names)
    assert state[3] == ("married", "abroad", 2005, 4, 2026)
    assert state[10][0] == "widowed"
    assert state[11][0] == "married"
    assert found.panel["person_id"].tolist() == [9, 10, 12]


def test_a_partner_is_asked_from_15_on():
    """Number 11's partner is 14 on 31 December 2025, and 15 a year on."""
    book = ledger(*IN_2026, ("death", 2027, 12))
    table = roster(2025, *VILLAGE)
    years = in_order(2026, 2027, table, book, always(1.0))
    assert counted(years[2026][1])["partner_too_young", "male"][0] == 1
    assert ("partner_too_young", "male") not in counted(years[2027][1])
    state = cells(years[2027][2], "marital_status", "widowhood_year")
    assert state[11] == ("widowed", 2027)
    assert state[9] == state[10] == ("widowed", 2026)
    assert state[3] == ("married", None)
    assert years[2027][1].panel["person_id"].tolist() == [11]


@pytest.mark.parametrize(
    ("born", "gap", "outcome", "asked"),
    [
        # Partners of 14, 15, 120 and 121 on 31 December 2025.
        (2011, 0, "partner_too_young", None),
        (2010, 0, "partner_alive", 15),
        (1905, 0, "partner_alive", 120),
        (1904, 0, "partner_died", None),
        # Somebody who is born only in 2030, or in the year itself.
        (2008, 22, "partner_too_young", None),
        (2008, 18, "partner_too_young", None),
    ],
)
def test_the_ages_at_which_a_partner_is_asked(born, gap, outcome, asked):
    seen = []

    def deaths(table, year):
        seen.extend(table["age"])
        return np.zeros(len(table))

    outside = OutsidePartners(deaths, {"female": gap, "male": gap}, MADE_UP)
    marriages = replace(step(), outside=outside).bind(ledger())
    frame = aged(roster(2025, person(1, "female", born, "separated")))
    found = marriages(frame, context(2026), None)
    assert counted(found) == {(outcome, "female"): (1, 1001.0)}
    assert seen == ([] if asked is None else [asked])


def test_the_table_of_chances_gets_sex_age_and_year():
    calls = []

    def deaths(table, year):
        calls.append((table.copy(), year))
        table["age"] = 0  # What the law does to its table is its own affair.
        return np.zeros(len(table))

    in_2026(deaths)
    ((table, year),) = calls
    assert year == 2026
    assert_frame_equal(
        table,
        pd.DataFrame({"sex": ["male", "female"], "age": [77, 63]}),
        check_dtype=False,
    )
    assert table["age"].dtype == "int64"


def test_the_chances_of_the_runs_own_deaths():
    """The object that takes people with a row takes their partners, too."""
    none = np.zeros(121)
    at_77 = np.where(np.arange(121) == 77, 1.0, 0.0)
    law = BaselineYearAwareMortality(
        baseline="made up",
        qx_by_year={2026: {"female": none, "male": at_77}},
        age_footing="last_birthday",
    ).probabilities_for_year
    _, _, found = in_2026(law)
    _, _, same = in_2026()
    assert found.panel["person_id"].tolist() == [9, 12]
    assert_frame_equal(found.sim_years, same.sim_years)
    assert_frame_equal(found.exposure, same.exposure)


# The years after it, by hand


def test_two_who_leave_together():
    table = roster(2025, *VILLAGE, *TWO_MORE)
    _, found, after = in_order(2026, 2028, table, ledger(*HISTORY))[2027]
    state = cells(after, "marital_status", "widowhood_year")
    assert state == {
        2: ("widowed", 2026),
        3: ("married", None),
        9: ("widowed", 2026),
        10: ("married", None),
        11: ("married", None),
    }
    assert_frame_equal(found.panel, empty_rows("events"))
    # Number 11's partner is 15 by now, so he's asked.
    assert counted(found) == {
        ("spouse_abroad", "female"): (1, 1003.0),
        ("partner_alive", "male"): (2, 2021.0),
    }


def test_newcomers_whose_husbands_died_or_left_before():
    table = roster(2025, *VILLAGE, *TWO_MORE)
    _, found, after = in_order(2026, 2028, table, ledger(*HISTORY))[2028]
    first = ("marital_status", "spouse_person_id", "no_link_reason")
    state = cells(after, *first)
    assert state[21] == ("widowed", None, None)
    assert state[23] == ("married", None, "abroad")
    state = cells(after, "widowhood_year", "late_spouse_person_id")
    assert state[21] == (2026, 20)
    assert state[23] == (None, None)
    state = cells(after, *ROSTER["couple"])
    assert state[21] == (None, None, None)
    assert state[23] == (1999, 22, 2026)
    assert counted(found) == {
        ("arrived_widowed", "female"): (1, 1021.0),
        ("arrived_spouse_abroad", "female"): (1, 1023.0),
        ("spouse_abroad", "female"): (2, 2026.0),
        ("partner_alive", "male"): (2, 2021.0),
    }
    assert found.panel.empty


def test_newcomers_whose_husbands_die_or_leave_in_the_year_they_come():
    """Three couples arrive together, and one of each goes at once."""
    come = roster(
        2027,
        person(31, "female", 1951, 32),
        person(33, "female", 1972, 34),
        person(36, "male", 1972, 35),
        person(35, "female", 1974, 36),
    )
    book = ledger(
        ("arrival", 2028, 31, 32, 33, 34, 35, 36),
        ("death", 2028, 32),
        ("departure", 2028, 34),
    )
    found = step().bind(book)(aged(come), context(2028), None)
    names = ("marital_status", "widowhood_year", "late_spouse_person_id")
    assert cells(found.sim_years, *names, "spouse_abroad_year") == {
        31: ("widowed", 2028, 32, None),
        33: ("married", None, None, 2028),
        35: ("married", None, None, None),
        36: ("married", None, None, None),
    }
    assert counted(found) == {
        ("arrived_widowed", "female"): (1, 1031.0),
        ("arrived_spouse_abroad", "female"): (1, 1033.0),
        ("spouse_abroad", "female"): (1, 1033.0),
    }


def test_whoever_wrote_the_id_of_a_spouse_abroad():
    """``apply_spouse_abroad`` moves a link and gives no reason."""
    moved = {"marital_status": "married", "spouse_abroad_person_id": 77}
    moved |= {"spouse_abroad_year": 2026}
    late = moved | {"spouse_abroad_person_id": 78, "spouse_abroad_year": 2020}
    frame = roster(
        2026,
        person(1, "female", 1950, **moved),
        person(2, "male", 1950, "separated", **late),
        # Nobody knows this one's spouse, but only that he's abroad.
        person(3, "female", 1950, "abroad"),
    )
    found = step(always(1.0)).bind(ledger())(frame, context(2026), None)
    assert cells(found.sim_years, "marital_status", "no_link_reason") == {
        who: ("married", "abroad") for who in (1, 2, 3)
    }
    assert counted(found) == {
        ("spouse_left", "female"): (1, 1001.0),
        ("spouse_left", "male"): (1, 1002.0),
        ("spouse_abroad", "female"): (2, 2004.0),
        ("spouse_abroad", "male"): (1, 1002.0),
    }
    assert found.panel.empty


def test_a_newcomer_whose_husband_left_and_then_died():
    """The death counts, and its year, not the departure before it."""
    come = roster(2027, person(1, "female", 1960, 2, marriage_year=1990))
    book = ledger(
        ("departure", 2026, 2), ("death", 2027, 2), ("arrival", 2028, 1)
    )
    found = step().bind(book)(aged(come), context(2028), None)
    names = ("marital_status", "widowhood_year", "late_spouse_person_id")
    state = cells(found.sim_years, *names, *ROSTER["couple"])
    assert state[1] == ("widowed", 2027, 2, None, None, None)
    assert counted(found) == {("arrived_widowed", "female"): (1, 1001.0)}


@pytest.mark.parametrize(
    ("reason", "outcome"),
    [
        ("link_missing", "partner_died"),
        ("spouse_absent", "partner_died"),
        ("separated", "partner_died"),
        ("abroad", "spouse_abroad"),
    ],
)
def test_the_reasons_whose_partners_can_die(reason, outcome):
    frame = roster(2026, person(1, "female", 1950, reason))
    found = step(always(1.0)).bind(ledger())(frame, context(2026), None)
    assert counted(found) == {(outcome, "female"): (1, 1001.0)}


def test_a_second_marriage_that_ends():
    """The first husband's cells give way to those of the second one."""
    first = {"widowhood_year": 2010, "late_spouse_person_id": 70}
    first |= {"marriage_year": 2015}
    frame = roster(
        2026,
        person(1, "female", 1950, 55, **first),
        person(2, "female", 1950, "separated", **first),
        person(3, "female", 1950, 56, **first),
    )
    book = ledger(("death", 2026, 55), ("departure", 2026, 56))
    found = step(always(1.0)).bind(book)(frame, context(2026), None)
    names = ("marital_status", "widowhood_year", "late_spouse_person_id")
    assert cells(found.sim_years, *names, "marriage_year") == {
        1: ("widowed", 2026, 55, None),
        2: ("widowed", 2026, None, None),
        3: ("married", 2010, 70, 2015),
    }


def test_a_wedding_of_this_year():
    frame = one(marriage_year=pd.array([2026, 2026, pd.NA], dtype="Int64"))
    found = step(always(0.0)).bind(ledger())(frame, context(2026), None)
    assert_frame_equal(found.sim_years, frame[["person_id", "year", *KEPT]])


# The draw


@pytest.mark.parametrize(
    ("seed", "draw", "widowed"),
    [(10, 0, {9: 2026, 10: 2027}), (10, 1, {9: 2029, 10: 2028})],
)
def test_the_years_in_which_two_partners_die(seed, draw, widowed):
    people = [p for p in VILLAGE if p["person_id"] in (9, 10)]
    table = roster(2025, *people)
    years = in_order(2026, 2030, table, ledger(), always(0.3), seed, draw)
    state = cells(years[2030][2], "widowhood_year")
    assert {who: year for who, (year,) in state.items()} == widowed
    died = pd.concat([found.panel for _, found, _ in years.values()])
    died = dict(zip(died["person_id"], died["year"], strict=True))
    assert died == widowed


def test_the_draws_themselves():
    """Read off the sha256 of "joined_run|10|partner death chance|2026|9"."""
    drawn = {
        9: (0.2429, 0.8757, 0.2925, 0.4005, 0.3543),
        10: (0.9218, 0.1707, 0.1369, 0.2815, 0.7171),
    }
    for who, numbers in drawn.items():
        for year, number in enumerate(numbers, 2026):
            chance = "partner death chance"
            found = word(10, chance, who, year=year) / 2**64
            assert round(found, 4) == number
            people = [p for p in VILLAGE if p["person_id"] == who]
            frame = roster(year, *people)
            for more, dies in ((-1e-4, False), (1e-4, True)):
                bound = step(always(number + more)).bind(ledger())
                result = bound(frame, context(year), None)
                assert len(result.panel) == dies


@pytest.mark.parametrize("number", [0, 1, 2**63, 2**64 - 1])
def test_a_chance_of_0_or_1_is_certain(monkeypatch, number):
    monkeypatch.setattr(living_marriages, "word", lambda *a, **k: number)
    # In floats, the largest word is 1.0 of 2**64 and wouldn't be below 1.
    assert (2**64 - 1) / 2**64 == 1.0
    for chance, dead in ((0.0, 0), (1.0, 1)):
        frame = roster(2026, person(9, "female", 1950, "separated"))
        bound = step(always(chance)).bind(ledger())
        assert len(bound(frame, context(2026), None).panel) == dead


def test_exactly_at_the_chance_the_partner_lives():
    number = word(10, "partner death chance", 9, year=2026)
    below = float(np.nextafter(number / 2**64, 0.0))
    above = float(np.nextafter(number / 2**64, 1.0))
    frame = roster(2026, person(9, "female", 1950, "separated"))
    for chance in (below, number / 2**64, above):
        bound = step(always(chance)).bind(ledger())
        dies = Fraction(number, 2**64) < Fraction(chance)
        assert len(bound(frame, context(2026), None).panel) == dies


# What it refuses


def one(sex="female", **changes):
    """A frame of 2026 with a couple and somebody whose link is missing."""
    frame = roster(
        2026,
        person(987, "female", 1980, 988, marriage_year=2005),
        person(988, "male", 1978, 987, marriage_year=2005),
        person(989, sex, 1950, "link_missing"),
    )
    return frame.assign(**changes)


def refused_step(code, frame, book=None, deaths=man_of_77, year=2026):
    bound = step(deaths).bind(ledger() if book is None else book)
    text = refused(code, bound, frame, context(year), None)
    assert "98" not in text
    return text


def with_cells(who, **changes):
    frame = one()
    for name, cell in changes.items():
        frame.loc[frame["person_id"] == who, name] = cell
    return frame


def test_a_step_without_a_ledger():
    refused("LEDGER_MISSING", step(), one(), context(2026), None)
    refused("LEDGER_MISSING", step().bind, None)
    # A frame that is wrong as well doesn't hide it.
    refused("LEDGER_MISSING", step(), None, context(2026), None)


def test_a_ledger_of_another_kind():
    for other in ([], {}, "ledger", 0):
        refused("WRONG_INPUT", step().bind, other)
        refused("WRONG_INPUT", step, book=other)


def test_other_rates_are_not_built():
    outside = OutsidePartners(man_of_77, GAP, MADE_UP)
    for word_ in ("everybody_marries", "", None):
        refused("NOT_BUILT", LivingMarriages, outside, word_, 10)


@pytest.mark.parametrize("name", READ)
def test_a_missing_column(name):
    refused_step("WRONG_COLUMNS", one().drop(columns=name))


@pytest.mark.parametrize("number", [5.5, 5.0, 987.0])
def test_ids_that_are_no_whole_numbers(number):
    for name in ("person_id", "spouse_person_id", "spouse_abroad_person_id"):
        frame = one()
        frame[name] = frame[name].astype("float64").fillna(number)
        frame.loc[2, name] = number
        refused_step("WRONG_COLUMNS", frame)
        whole = frame.assign(**{name: frame[name].astype("object")})
        refused_step("WRONG_COLUMNS", whole)
    refused_step("WRONG_COLUMNS", one(weight=1))
    listed = pd.Categorical(["married"] * 3)
    refused_step("WRONG_COLUMNS", one(marital_status=listed))
    refused("NOT_A_TABLE", step().bind(ledger()), None, context(2026), None)


def test_a_row_of_another_year():
    refused_step("WRONG_YEAR", one(year=[2026, 2026, 2025]))
    refused_step("WRONG_YEAR", one(), year=2027)


def test_a_person_with_two_rows():
    refused_step("REPEATED_PERSON", one(person_id=[987, 988, 988]))


@pytest.mark.parametrize("kind", ["death", "departure"])
@pytest.mark.parametrize("year", [2025, 2026])
def test_a_death_or_a_departure_of_somebody_with_a_row(kind, year):
    """A mark alone makes no widow of a wife whose husband lives here."""
    book = ledger((kind, year, 988))
    refused_step("LEFT_AND_STILL_THERE", one(), book)


def test_a_spouse_abroad_who_has_a_row():
    abroad = {"no_link_reason": "abroad", "spouse_abroad_year": 2020}
    frame = with_cells(989, spouse_abroad_person_id=988, **abroad)
    refused_step("LEFT_AND_STILL_THERE", frame)


def test_what_comes_after_this_year_is_not_there_yet():
    book = ledger(("death", 2027, 988), ("departure", 2028, 987))
    found = step(always(0.0)).bind(book)(one(), context(2026), None)
    assert_frame_equal(found.sim_years, one()[["person_id", "year", *KEPT]])


@pytest.mark.parametrize(
    ("code", "who", "changes"),
    [
        (
            "MARRIED_WITHOUT_LINK_OR_REASON",
            989,
            {"no_link_reason": None},
        ),
        (
            "LINK_OR_REASON_OF_AN_UNMARRIED",
            989,
            {"marital_status": "divorced"},
        ),
        ("LINK_AND_REASON", 987, {"no_link_reason": "separated"}),
        (
            "LINK_TO_SELF",
            989,
            {"spouse_person_id": 989, "no_link_reason": None},
        ),
        # Number 987 names 988, and 988 names nobody.
        (
            "ONE_SIDED_LINK",
            988,
            {"spouse_person_id": pd.NA, "no_link_reason": "separated"},
        ),
        # Number 989 names 988, who names 987.
        (
            "ONE_SIDED_LINK",
            989,
            {"spouse_person_id": 988, "no_link_reason": None},
        ),
        (
            "LINK_TO_NOBODY",
            989,
            {"spouse_person_id": 55, "no_link_reason": None},
        ),
        ("WIDOWHOOD_DISAGREES", 989, {"widowhood_year": 2027}),
        ("BAD_WORD", 989, {"sex": None}),
        ("BAD_WORD", 989, {"marital_status": "Married"}),
        ("BAD_WORD", 989, {"no_link_reason": " "}),
        ("BAD_WEIGHT", 989, {"weight": np.nan}),
        ("BAD_WEIGHT", 989, {"weight": 0.0}),
        ("NOT_A_PERSON", 989, {"late_spouse_person_id": -5}),
        # The cells of the group "couple" have to fit the marriage.
        ("COUPLE_DISAGREES", 989, {"spouse_abroad_person_id": 55}),
        ("COUPLE_DISAGREES", 989, {"spouse_abroad_year": 2020}),
        ("COUPLE_DISAGREES", 987, {"marriage_year": 2027}),
        (
            "COUPLE_DISAGREES",
            989,
            {
                "marital_status": "widowed",
                "no_link_reason": None,
                "marriage_year": 2005,
            },
        ),
        (
            "COUPLE_DISAGREES",
            987,
            {"spouse_abroad_person_id": 55, "spouse_abroad_year": 2020},
        ),
        (
            "COUPLE_DISAGREES",
            989,
            {"spouse_abroad_person_id": 55, "spouse_abroad_year": 2027},
        ),
    ],
)
def test_a_marriage_that_cannot_be(code, who, changes):
    refused_step(code, with_cells(who, **changes))


def test_a_widow_whose_link_was_never_taken_away():
    """A births step that forgot the year before: 2 still names 1."""
    book, frame, found = in_2026()
    forgotten = aged(frame, 12)
    bound = step().bind(book)
    refused("LINK_TO_NOBODY", bound, forgotten, context(2027), None)
    # And the same for number 3, whose husband has left.
    others = forgotten[forgotten["person_id"] != 2]
    refused("LINK_TO_NOBODY", bound, others, context(2027), None)
    kept = aged(carried(frame, found), 12)
    assert bound(kept, context(2027), None).panel.empty


def test_somebody_who_came_a_year_ago_is_new_no_more():
    """Her husband died before she came, and she still names him."""
    frame = roster(2026, person(1, "female", 1950, 2))
    for kind in ("death", "departure"):
        for came, new in ((2025, False), (2026, True)):
            bound = step().bind(ledger((kind, 2024, 2), ("arrival", came, 1)))
            if new:
                assert len(bound(frame, context(2026), None).exposure)
            else:
                refused("LINK_TO_NOBODY", bound, frame, context(2026), None)


def test_a_newcomer_who_names_somebody_living_here():
    """Number 20 lives here still, and he names nobody."""
    here = roster(2027, person(20, "male", 1949, "spouse_absent"))
    come = NEWCOMERS[NEWCOMERS["person_id"] == 21]
    frame = aged(here, come=come)
    bound = step().bind(ledger(("arrival", 2028, 21)))
    refused("ONE_SIDED_LINK", bound, frame, context(2028), None)


def test_a_couple_of_whom_one_comes_a_year_later():
    """The first one names somebody who isn't here yet."""
    come = roster(2027, person(31, "female", 1951, 32))
    book = ledger(("arrival", 2028, 31), ("arrival", 2029, 32))
    bound = step().bind(book)
    refused("LINK_TO_NOBODY", bound, aged(come), context(2028), None)


@pytest.mark.parametrize(
    ("kind", "first"),
    [
        (
            "death",
            person(
                *(1, "female", 1950),
                marital_status="widowed",
                widowhood_year=2025,
                late_spouse_person_id=55,
            ),
        ),
        (
            "departure",
            person(
                *(1, "female", 1950, "abroad"),
                spouse_abroad_person_id=55,
                spouse_abroad_year=2025,
            ),
        ),
    ],
)
def test_two_who_name_one_spouse(kind, first):
    """Nobody leaves two widows, or two spouses behind."""
    second = person(2, "female", 1960, 55)
    both = roster(2026, person(1, "female", 1950, 55), second)
    refused_step("ONE_SIDED_LINK", both, ledger((kind, 2026, 55)))
    # He went a year ago, and now a newcomer names him, too.
    book = ledger((kind, 2025, 55), ("arrival", 2026, 2))
    refused_step("ONE_SIDED_LINK", roster(2026, first, second), book)
    alone = step().bind(book)(roster(2026, second), context(2026), None)
    assert counted(alone).keys() >= {
        (
            "arrived_widowed" if kind == "death" else "arrived_spouse_abroad",
            "female",
        )
    }


@pytest.mark.parametrize(
    "given",
    [
        [np.nan],
        [-0.1],
        [1.0000001],
        [np.inf],
        [],
        [0.5, 0.5],
        [[0.5]],
        0.5,
        [None],
        ["0.5"],
        [True],
        None,
        np.ma.masked_array([0.5], mask=[True]),
    ],
)
def test_a_chance_that_is_none(given):
    refused_step("BAD_CHANCE", one(), deaths=lambda asked, year: given)


def test_partners_without_a_gap_or_a_source():
    for gap in ({"female": -2}, GAP | {"other": 0}, None, [-2, 2]):
        refused("WRONG_INPUT", OutsidePartners, man_of_77, gap, MADE_UP)
    for years in (2.0, "2", None, True):
        gap = {"female": -2, "male": years}
        given = (man_of_77, gap, MADE_UP)
        refused("NOT_A_WHOLE_NUMBER", OutsidePartners, *given)
    refused("WRONG_INPUT", OutsidePartners, None, GAP, MADE_UP)
    refused("WRONG_INPUT", OutsidePartners, man_of_77, GAP, "made up")
    words = (NOBODY_MARRIES_OR_DIVORCES, 10)
    refused("WRONG_INPUT", LivingMarriages, man_of_77, *words)
    outside = OutsidePartners(man_of_77, GAP, MADE_UP)
    refused("NOT_A_WHOLE_NUMBER", LivingMarriages, outside, words[0], 1.5)


# What the caller keeps


def test_the_callers_things_stay_as_they_are():
    gap = dict(GAP)
    outside = OutsidePartners(man_of_77, gap, MADE_UP)
    gap["female"] = 40
    assert outside.birth_year_gap == GAP
    frame = aged(roster(2025, *VILLAGE), 1, 4, 7, 8)
    before = frame.copy()
    unbound = replace(step(), outside=outside)
    book = ledger(*IN_2026)
    bound = unbound.bind(book)
    found = bound(frame, context(2026), None)
    assert_frame_equal(frame, before)
    assert unbound.ledger is None
    assert bound.ledger is book
    # A second binding forgets the first run.
    assert bound.bind(other := ledger()).ledger is other
    found.sim_years["marital_status"] = "divorced"
    again = bound(frame, context(2026), None)
    assert_frame_equal(again.sim_years, in_2026()[2].sim_years)


def test_labels_order_and_other_columns_do_not_matter():
    _, frame, found = in_2026(always(0.5))
    bound = step(always(0.5)).bind(ledger(*IN_2026))
    turned = frame.iloc[::-1].assign(more="text")
    turned.index = [4, 4, 9, 1, 0, 0, 7, 4]
    other = bound(turned, context(2026), None)
    assert other.sim_years.index.tolist() == turned.index.tolist()
    back = other.sim_years.iloc[::-1].reset_index(drop=True)
    assert_frame_equal(back, found.sim_years)
    assert_frame_equal(other.panel, found.panel)
    assert_frame_equal(other.exposure, found.exposure)


def test_the_weights_add_up_in_any_order():
    """Added one after another, 0.1, 0.2 and 0.3 give two sums."""
    frame = roster(
        2026,
        *(
            person(n, "female", 1950, "separated", weight=n / 10)
            for n in (1, 2, 3)
        ),
    )
    for table in (frame, frame.iloc[::-1]):
        found = step().bind(ledger())(table, context(2026), None)
        assert counted(found) == {("partner_died", "female"): (3, 0.6)}


@pytest.mark.parametrize("text", ["object", "str", "string"])
def test_every_kind_of_text(text):
    _, frame, found = in_2026()
    names = ["sex", "marital_status", "no_link_reason"]
    typed = frame.astype(dict.fromkeys(names, text))
    other = step().bind(ledger(*IN_2026))(typed, context(2026), None)
    assert other.sim_years.dtypes.equals(typed[list(other.sim_years)].dtypes)
    assert cells(other.sim_years, *KEPT) == cells(found.sim_years, *KEPT)


def test_the_types_of_the_result():
    _, _, found = in_2026()
    wanted = {name: COLUMNS[name] for name in found.sim_years}
    kinds = found.sim_years.dtypes.astype(str).to_dict()
    assert kinds == {
        name: "object" if kind.startswith("text") else kind
        for name, kind in wanted.items()
    }
    check_rows("events", found.panel)
    kinds = found.exposure.dtypes.astype(str).to_dict()
    assert kinds.pop("kind") == kinds.pop("sex") == "object"
    assert kinds == {"people": "int64", "weight": "float64"}


def test_a_year_without_anybody():
    empty = roster(2026, *VILLAGE).iloc[:0]
    found = step().bind(ledger())(empty, context(2026), None)
    assert_frame_equal(found.sim_years, empty[["person_id", "year", *KEPT]])
    assert found.panel.empty and found.exposure.empty
    assert list(found.exposure) == ["kind", "sex", "people", "weight"]
    assert found.exposure.dtypes.equals(in_2026()[2].exposure.dtypes)


def test_large_ids_stay_whole():
    large = 2**53 + 1
    frame = roster(2026, person(1, "female", 1950, large))
    for kind, name in (
        ("death", "late_spouse_person_id"),
        ("departure", "spouse_abroad_person_id"),
    ):
        bound = step().bind(ledger((kind, 2026, large)))
        found = bound(frame, context(2026), None).sim_years
        assert int(found[name].iloc[0]) == large


# The first roster


def couples(*sides):
    return rows(
        "marriages",
        *(
            (one, two, start, end, ended, known)
            for a, b, start, end, ended, known in sides
            for one, two in ((a, b), (b, a))
        ),
    )


def test_the_group_of_the_first_roster():
    table = roster(2025, *VILLAGE).drop(columns=list(ROSTER["couple"]))
    table.index = [3] * len(table)
    before = table.copy()
    june = 12 * 1970 + 5
    marriages = couples(
        (1, 2, 12 * 1960, 12 * 1965 + 11, "divorce", True),
        (1, 2, june, None, "", True),
        (3, 4, 12 * 2005, None, "", True),
        # December of the year before, and a month that somebody guessed.
        (5, 6, 12 * 2020 - 1, None, "", True),
        (7, 8, 12 * 1975, None, "", False),
    )
    found = open_couples(table, marriages.iloc[::-1])
    assert_frame_equal(table, before)
    assert_frame_equal(found[list(table)], before)
    assert list(found)[-3:] == list(ROSTER["couple"])
    assert {str(found[n].dtype) for n in ROSTER["couple"]} == {"Int64"}
    assert cells(found, *ROSTER["couple"]) == {
        **dict.fromkeys((1, 2), (1970, None, None)),
        **dict.fromkeys((3, 4), (2005, None, None)),
        **dict.fromkeys((5, 6), (2019, None, None)),
        **dict.fromkeys(range(7, 13), (None, None, None)),
    }
    check_year(found.reset_index(drop=True), 2025, groups=GROUPS)


@pytest.mark.parametrize(
    ("code", "sides"),
    [
        # Of two who aren't married to each other, or not at all.
        ("MARRIAGES_DISAGREE", [(1, 3, 24_000, None, "", True)]),
        ("MARRIAGES_DISAGREE", [(9, 10, 24_000, None, "", True)]),
        # Two weddings of the same two, and neither marriage has ended.
        (
            "MARRIAGES_DISAGREE",
            [(1, 2, 24_000, None, "", True), (1, 2, 24_001, None, "", True)],
        ),
        ("UNKNOWN_PERSON", [(1, 99, 24_000, None, "", True)]),
        ("WRONG_ORDER", [(1, 2, 12 * 2026, None, "", True)]),
    ],
)
def test_marriages_that_do_not_fit_the_first_roster(code, sides):
    table = roster(2025, *VILLAGE).drop(columns=list(ROSTER["couple"]))
    refused(code, open_couples, table, couples(*sides))


def test_a_wedding_in_the_first_rosters_year():
    table = roster(2025, *VILLAGE).drop(columns=list(ROSTER["couple"]))
    december = couples((1, 2, 12 * 2025 + 11, None, "", True))
    found = open_couples(table, december)
    assert cells(found, "marriage_year")[1] == (2025,)


def test_an_ended_marriage_to_somebody_without_a_row():
    table = roster(2025, *VILLAGE).drop(columns=list(ROSTER["couple"]))
    ended = couples((9, 99, 12 * 1990, 12 * 1999, "divorce", True))
    refused("UNKNOWN_PERSON", open_couples, table, ended)


def test_marriages_of_one_side_and_rosters_with_the_group():
    table = roster(2025, *VILLAGE)
    none = empty_rows("marriages")
    refused("WRONG_COLUMNS", open_couples, table, none)
    table = table.drop(columns=list(ROSTER["couple"]))
    side = couples((1, 2, 24_000, None, "", True))
    refused("MARRIAGES_DISAGREE", open_couples, table, side.iloc[:1])
    unlike = side.assign(start_month=[24_000, 24_012])
    refused("MARRIAGES_DISAGREE", open_couples, table, unlike)
    refused("WRONG_COLUMNS", open_couples, table, none.drop(columns="known"))
    refused("WRONG_COLUMNS", open_couples, table.drop(columns="year"), none)
    twice = pd.concat([table, table.iloc[:1]])
    refused("REPEATED_PERSON", open_couples, twice, none)
    found = open_couples(table, none)
    assert found[list(ROSTER["couple"])].isna().all(axis=None)


# Through the real loop


def births(frame, context, marital, rng):
    """Nobody is born, and the year's marriages are carried on."""
    return settle_marital_state(frame, context, marital)


def unchanged(frame, *args):
    return frame


def run(marital, table, history, *, end=2028, come=None, draw=0):
    """The harness, with certain deaths and departures."""
    when = {
        (kind, who): year for kind, year, *people in history for who in people
    }

    def mortality(frame, context, rng):
        dead = [
            when.get(("death", who)) == context.year
            for who in frame["person_id"]
        ]
        return frame.loc[~np.array(dead, dtype=bool)].copy()

    def hazard(frame, context):
        return np.array(
            [
                float(when.get(("departure", who)) == context.year)
                for who in frame["person_id"]
            ]
        )

    leave = any(kind == "departure" for kind, _ in when)
    return run_gate(
        table,
        PeriodModules(
            mortality=mortality,
            aging=advance_age,
            marital_core=marital,
            fertility=births,
            disability=unchanged,
            earnings=unchanged,
            claiming=unchanged,
            household_composition=unchanged,
        ),
        GateRunRequest(end, draw_index=draw),
        emigration_hazard=hazard if leave else None,
        scheduled_entries=None if come is None else {2028: come},
        marital_step_handles_arrivals=come is not None,
        reserved_real_ids=(),
    )


def results(found):
    return {
        trace.year: trace.authoritative_marital_state
        for trace in found.projection.traces
    }


def test_the_step_in_the_harness_and_by_hand():
    table = roster(2025, *VILLAGE, *TWO_MORE)
    found = run(ExitAwareMaritalStep(step()), table, HISTORY, come=NEWCOMERS)
    by_hand = in_order(2026, 2028, table, ledger(*HISTORY))
    for frame in found.projection.slices[1:]:
        year = int(frame["year"].iloc[0])
        _, alone, table = by_hand[year]
        frame = frame[list(COLUMNS)].reset_index(drop=True)
        assert_frame_equal(frame, table)
        result = results(found)[year]
        state = result.sim_years.reset_index(drop=True)
        assert_frame_equal(state, alone.sim_years)
        assert_frame_equal(result.panel, alone.panel)
        assert_frame_equal(result.exposure, alone.exposure)


def test_the_step_alone_and_wrapped_where_nobody_leaves():
    table = roster(2025, *VILLAGE, *TWO_MORE)
    history = [event for event in HISTORY if event[0] == "death"]
    come = NEWCOMERS[NEWCOMERS["person_id"] == 21]
    alone, wrapped = (
        run(marital, table, history, come=come)
        for marital in (step(), ExitAwareMaritalStep(step()))
    )
    for one_, two in zip(
        alone.projection.slices, wrapped.projection.slices, strict=True
    ):
        assert_frame_equal(one_, two)
    for year, result in results(alone).items():
        assert_frame_equal(result.exposure, results(wrapped)[year].exposure)
        assert_frame_equal(result.panel, results(wrapped)[year].panel)
    last = cells(alone.projection.slices[-1], "widowhood_year")
    assert last[21] == last[2] == last[9] == (2026,)
    assert last[3] == (None,)


@pytest.mark.parametrize("chance", [None, 0.3])
def test_the_book_of_lives_gives_the_rosters_back(chance):
    """The book works out every state from the events alone."""
    table = roster(2025, *VILLAGE, *TWO_MORE)
    deaths = man_of_77 if chance is None else always(chance)
    marital = ExitAwareMaritalStep(step(deaths))
    found = run(marital, table, HISTORY, come=NEWCOMERS)
    book = EventBook()
    known = {(one, SINCE[one]) for one in (1, 3, 5, 7)}
    book.start(
        table,
        groups=GROUPS,
        marriages=couples(
            *((one, one + 1, 12 * y, None, "", True) for one, y in known)
        ),
        awards=empty_rows("awards"),
        past_pay=empty_rows("past_pay"),
        seed=10,
    )
    names = {kind: name for name, kind in KINDS.items()}
    rosters = [table]
    for frame in found.projection.slices[1:]:
        year = int(frame["year"].iloc[0])
        flows = [
            (year, None, names[event.kind], event.person_id, None, "drawn")
            for event in found.events
            if event.year == year
        ]
        partners = results(found)[year].panel
        book.add_rows(
            pd.concat([rows("events", *flows), partners], ignore_index=True)
        )
        rosters.append(frame[list(COLUMNS)])
        book.close_year(rosters[-1])
    assert [len(r) for r in rosters] == [14, 8, 5, 7]
    assert gives_back(book.book(), rosters) == 34


# Drawn histories


class Drawn:
    """A year-by-year history of up to twelve people, made up by a draw."""

    def __init__(self, number):
        self.draw = draw = random.Random(number)
        self.next = 1
        self.arrivals = {}
        #: Who left or died, and nobody here is or was married to them.
        self.free = []
        here = []
        while len(here) < draw.randint(4, 10):
            here += self.some(draw.random() < 0.4)
        self.table = roster(2025, *here[:10])
        self.table = self.unlinked(self.table)
        self.seed = draw.randrange(1000)
        self.chance = draw.choice([0.05, 0.3, 0.6])

    def one(self, tie=None, sex=None, **cells):
        draw, number = self.draw, self.next
        self.next += 1
        sex = sex or draw.choice(["female", "male"])
        born = draw.choice([1912, 1930, 1950, 1970, 1990, 2005, 2010, 2012])
        return person(number, sex, born, tie, **cells)

    def some(self, couple):
        draw = self.draw
        if couple:
            since = draw.choice([None, 1995, 2020])
            first, second = self.next, self.next + 1
            return [
                self.one(second, "female", marriage_year=since),
                self.one(first, "male", marriage_year=since),
            ]
        status = draw.choice(WORDS["roster"]["marital_status"])
        if status == "married":
            return [self.one(draw.choice(WORDS["roster"]["no_link_reason"]))]
        year = 2020 if status == "widowed" else None
        return [self.one(marital_status=status, widowhood_year=year)]

    @staticmethod
    def unlinked(table):
        """Whose spouse got no place has a reason instead."""
        link = table["spouse_person_id"]
        lone = link.notna() & ~link.isin(table["person_id"])
        reason = table["no_link_reason"].mask(lone, "spouse_absent")
        return table.assign(
            spouse_person_id=link.mask(lone),
            no_link_reason=reason.astype("object"),
            marriage_year=table["marriage_year"].mask(lone),
        )

    def comers(self, year, room):
        """Newcomers, some of them married to somebody who is gone."""
        draw, out = self.draw, []
        while room - len(out) >= 2 and draw.random() < 0.5:
            if self.free and draw.random() < 0.6:
                out.append(self.one(self.free.pop(), marriage_year=2000))
            else:
                out += self.some(draw.random() < 0.5)
        return roster(year - 1, *out).assign(entry_kind=ENTRY_KIND_IMMIGRANT)

    def years(self):
        """Each year's frame and the ledger so far."""
        draw, events = self.draw, []
        for year in range(2026, 2032):
            come = self.comers(year, 12 - len(self.table))
            everybody = [*self.table["person_id"], *come["person_id"]]
            events.append(("arrival", year, *come["person_id"]))
            dead = {who for who in everybody if draw.random() < 0.12}
            left = {who for who in everybody if draw.random() < 0.1} - dead
            events += [("death", year, *dead), ("departure", year, *left)]
            before = pd.concat([self.table, come], ignore_index=True)
            named = {*before["spouse_person_id"].dropna()}
            named |= {*before["late_spouse_person_id"].dropna()}
            for who in sorted(dead | left):
                if who not in named:
                    self.free.append(who)
            frame = aged(self.table, *dead, *left, come=come)
            frame = frame[~frame["person_id"].isin(dead | left)]
            frame = frame.reset_index(drop=True)
            yield year, frame, ledger(*events), dead, left


def mine(frame, dead, left):
    """What the links alone make of a year, one person after another."""
    out = {}
    names = ("marital_status", "spouse_person_id", "no_link_reason")
    for who, (status, link, reason) in cells(frame, *names).items():
        if link in dead:
            out[who] = ("widowed", None, None)
        elif link in left:
            out[who] = ("married", None, "abroad")
        else:
            out[who] = (status, link, reason)
    return out


@pytest.mark.parametrize("part", range(20))
def test_drawn_histories(part):
    turn = random.Random(part)
    for number in range(10 * part, 10 * part + 10):
        town = Drawn(number)
        law = always(town.chance)
        dead_so_far, left_so_far = set(), set()
        for year, frame, book, dead, left in town.years():
            now = context(year)
            bound = step(law, town.seed).bind(book)
            found = bound(frame, now, None)
            state = cells(found.sim_years, *KEPT)
            count = {}
            for (kind, _), (people, _) in counted(found).items():
                count[kind] = count.get(kind, 0) + people

            table = carried(frame, found, year=year)
            check_year(table, year, groups=GROUPS)
            check_rows("events", found.panel)

            # As many are widowed as this year's dead whom somebody named.
            links = {*frame["spouse_person_id"].dropna()}
            old_dead = links & dead_so_far
            widowed = count.get("widowed", 0) + count.get("arrived_widowed", 0)
            assert widowed == len(links & dead) + len(old_dead)
            dead_so_far |= dead
            left_so_far |= left

            # Whoever is married without a link is in one count.
            alone = {
                who
                for who, (status, link, *_) in state.items()
                if status == "married" and link is None
            }
            names = ("partner_alive", "partner_too_young", "spouse_abroad")
            assert sum(count.get(name, 0) for name in names) == len(alone)

            # Without the partners' deaths the links decide everything.
            safe = step(always(0.0), town.seed).bind(book)(frame, now, None)
            assert safe.panel.empty
            names = list(ROSTER["marriage"])[:3]
            alone = mine(frame, dead_so_far, left_so_far)
            assert cells(safe.sim_years, *names) == alone

            # Another seed changes partners' deaths and nothing else.
            other = step(law, town.seed + 1).bind(book)(frame, now, None)
            quiet = cells(safe.sim_years, *KEPT)
            for result in (found, other):
                alone = {*result.panel["person_id"]}
                after = cells(result.sim_years, *KEPT)
                for who in after:
                    if who in alone:
                        assert after[who][0] == "widowed"
                        assert quiet[who][0] == "married"
                        assert after[who][3] == year
                    else:
                        assert after[who] == quiet[who]

            # In any order of the rows.
            order = turn.sample(range(len(frame)), len(frame))
            shuffled = bound(frame.iloc[order], now, None)
            assert cells(shuffled.sim_years, *KEPT) == state
            assert_frame_equal(shuffled.panel, found.panel)
            assert_frame_equal(shuffled.exposure, found.exposure)
            town.table = table


def test_the_drawn_histories_have_everything_in_them():
    """Otherwise the test above would prove little."""
    seen = set()
    for number in range(40):
        town = Drawn(number)
        for year, frame, book, *_ in town.years():
            bound = step(always(town.chance), town.seed).bind(book)
            found = bound(frame, context(year), None)
            seen |= {kind for kind, _ in counted(found)}
            town.table = carried(frame, found, year=year)
    assert seen == {
        *("widowed", "spouse_left", "arrived_widowed"),
        *("arrived_spouse_abroad", "partner_died", "partner_alive"),
        *("partner_too_young", "spouse_abroad"),
    }
