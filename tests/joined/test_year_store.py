"""Yearly tables on disk, and a run that stops and goes on.

INVENTED people and chances only. In the village every chance is 0 or 1, so
each number below can be read off its tables.
"""

from __future__ import annotations

import hashlib
import json
import random
import shutil
from dataclasses import replace
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.engine.entrant_schedule import EntrantSchedule
from populace_dynamics.engine.loop import PeriodModules
from populace_dynamics.engine.rng import ProjectionModule
from populace_dynamics.joined import year_store
from populace_dynamics.joined.lives_book import EventBook
from populace_dynamics.joined.run_calendar import JoinedRunError
from populace_dynamics.joined.year_store import (
    LogOf,
    Repeated,
    RunCard,
    YearRunner,
    past_years,
    read_table,
    read_year,
    same_run,
    table_digest,
    write_table,
    years_done,
)
from populace_dynamics.joined.yearly_table import STAGE_1
from populace_dynamics.open_population.exits import no_marital_transitions
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.marital_merge import (
    settle_marital_state,
)
from populace_dynamics.open_population.relational import (
    ExitAwareMaritalStep,
    RecordedDeathMaritalStep,
)
from tests.joined.test_lives_book import (
    MARCH_2019,
    WEDDING,
    Town,
    couple_rows,
    three_years,
)
from tests.joined.test_yearly_table import refused, rows, village
from tests.open_population.recorded import recorded

START, END = 2025, 2035
SLOTS = (
    *("mortality", "aging", "marital_core", "fertility", "disability"),
    *("earnings", "claiming", "household_composition"),
)
DEATHS = {1: 2026, 2: 2031, 13: 2033, 7: 2035}
LEAVE = {6: 2029, 3: 2032, 4: 2032, 5: 2032, 14: 2034}
MOTHERS = {2026: 4, 2029: 4, 2033: 10, 2035: 10}


def people(year, *rows):
    """The table of people as they stand at the end of ``year``."""
    born = [row[1] for row in rows]
    return pd.DataFrame(
        {
            "person_id": np.array([row[0] for row in rows], dtype=np.int64),
            "year": year,
            "age": [year - one for one in born],
            "birth_year": born,
            "sex": [row[2] for row in rows],
            "weight": [float(row[3]) for row in rows],
            "mother": pd.array([pd.NA] * len(rows), dtype="Int64"),
            "pay": 0.0,
            "plan": pd.Series([None] * len(rows), dtype=object),
        }
    ).astype(
        {"year": "int64", "age": "int64", "birth_year": "int64"}
        | {"sex": "str", "weight": "float64", "pay": "float64"}
    )


def start():
    return people(
        START,
        *[(1, 1944, "male", 100), (2, 1948, "female", 100)],
        *[(3, 1993, "male", 250), (4, 1995, "female", 250)],
        *[(5, 2023, "female", 250), (6, 2001, "female", 40)],
        *[(7, 1953, "male", 70), (8, 1980, "male", 30)],
    )


def arrivals():
    first = [(9, 1986, "male"), (10, 1991, "female"), (11, 2024, "female")]
    first += [(12, 2026, "male"), (13, 1955, "female")]
    return {
        2028: people(2027, *[(*one, 60) for one in first]),
        2031: people(2030, (14, 1975, "male", 25)),
    }


def leave(frame, context):
    """Everybody whose year it is, and number 4's children with her."""
    years = frame["person_id"].map(LEAVE)
    years = years.mask(frame["mother"].eq(4).fillna(False), LEAVE[4])
    return years.eq(context.year).to_numpy(dtype=float)


def one_word(year, person):
    """A plan's word from a hash of the year and the number."""
    found = hashlib.sha256(f"{year}|{person}".encode()).digest()[0]
    return f"{('file', 'never', 'drawn')[found % 3]} {found}"


class Tally:
    """What it's been told, in a tuple that every call replaces."""

    def __init__(self):
        self.told = ()

    def add(self, year, count):
        self.told = (*self.told, (year, count))
        return len(self.told)


class Village:
    """The village's steps, with what they and the caller remember."""

    def __init__(self):
        self.deaths, self.words = {}, {}
        self.tally = Repeated(Tally(), ("add",))
        self.seen = {}

    def mortality(self, frame, context, rng):
        places = dict(context.person_ordinals)
        self.seen[context.year] = (context.period_index, places)
        dead = frame["person_id"].map(DEATHS).eq(context.year)
        self.deaths[context.year] = frame.loc[dead, ["person_id", "age"]]
        return frame.loc[~dead].reset_index(drop=True)

    def aging(self, frame, context, rng):
        return frame.assign(age=frame["age"] + 1, year=context.year)

    def births(self, frame, context, marital, rng):
        mothers = frame[frame["person_id"].eq(MOTHERS.get(context.year))]
        children = context.synthetic_id_allocator.allocate(len(mothers))
        if not len(mothers):
            return frame
        sexes = np.where(rng.random(len(mothers)) < 0.5, "male", "female")
        rows = [
            (child, context.year, str(sex), weight)
            for child, sex, weight in zip(
                children.tolist(), sexes, mothers["weight"], strict=True
            )
        ]
        new = people(context.year, *rows)
        new["mother"] = mothers["person_id"].array.astype("Int64")
        return pd.concat([frame, new], ignore_index=True)

    def earnings(self, frame, context, rng):
        pay = [
            (
                context.person_generator("earnings", person).random()
                if age >= 15
                else 0.0
            )
            for person, age in zip(
                frame["person_id"], frame["age"], strict=True
            )
        ]
        return frame.assign(pay=pay)

    def claiming(self, frame, context, rng):
        asked = (frame["age"] >= 62) & frame["plan"].isna()
        words = {
            person: one_word(context.year, person)
            for person in frame.loc[asked, "person_id"].tolist()
        }
        self.words[context.year] = {"asked": len(words), "words": words}
        new = frame["person_id"].map(words).astype(object)
        plan = frame["plan"].where(~asked, new)
        return frame.assign(plan=plan.astype(object))

    def modules(self):
        def same(frame, *args):
            return frame

        return PeriodModules(
            mortality=self.mortality,
            aging=self.aging,
            marital_core=no_marital_transitions,
            fertility=self.births,
            disability=same,
            earnings=self.earnings,
            claiming=self.claiming,
            household_composition=same,
        )

    def keeps(self):
        return {
            **dict.fromkeys(SLOTS, ()),
            "mortality": (LogOf(self.deaths),),
            "claiming": (LogOf(self.words),),
            "tally": (self.tally,),
        }

    def close_year(self, frame, context, marital, flows):
        count = self.tally.add(context.year, len(flows))
        events = [(flow.year, flow.kind.value, count) for flow in flows]
        columns = ["year", "kind", "count"]
        return {"events": pd.DataFrame(events, columns=columns)}


NOTHING_YET = pd.DataFrame({"year": [], "kind": [], "count": []})


def card(**named):
    given = {"end_year": END, "draw_index": 0, "rng_streams": "direct"}
    given |= {"run_id": "village", "start_year": START}
    return RunCard(**given | {"inputs": {"people": "a1"}} | named)


def begin(folder, village=None, **named):
    village = village or Village()
    given = {"keeps": village.keeps(), "close_year": village.close_year}
    given |= {"first_tables": {"events": NOTHING_YET}}
    given |= {"scheduled_entries": arrivals(), "emigration_hazard": leave}
    given |= {"reserved_real_ids": (), "folder": folder}
    given |= {"card": card(), "modules": village.modules(), "start": start()}
    return YearRunner(**given | named)


def again(folder, village=None, **named):
    village = village or Village()
    given = {"keeps": village.keeps(), "close_year": village.close_year}
    given |= {"emigration_hazard": leave, "folder": folder}
    given |= {"card": card(), "modules": village.modules()}
    return YearRunner.resume(**given | named)


def run(folder, *stops, **named):
    """The village to 2035, with everything made anew after each stop."""
    runner = begin(folder, **named)
    while runner.year < END:
        if runner.year in stops:
            runner = again(folder)
        runner.step()
    return folder


@pytest.fixture(scope="module")
def whole(tmp_path_factory):
    """The village in one go. No test writes in this folder."""
    return run(tmp_path_factory.mktemp("village") / "whole")


@pytest.fixture
def copy(whole, tmp_path):
    """A folder that a test can change."""

    def made(last=END, name="copy"):
        folder = tmp_path / name
        shutil.copytree(whole, folder)
        for year in range(last + 1, END + 1):
            shutil.rmtree(folder / str(year))
        return folder

    return made


# The run that stops


def test_a_run_that_stops_gives_the_same_bytes(whole, tmp_path):
    stopped = run(tmp_path / "stopped", 2032)
    years = tuple(range(START, END + 1))
    assert years_done(whole) == years_done(stopped) == years
    frames = [read_year(stopped, year) for year in years]
    assert [len(frame) for frame in frames] == [
        *(8, 8, 8, 13, 13, 13, 13, 8, 8, 7, 7)
    ]
    assert [frame["weight"].sum() for frame in frames] == [
        *(1_090, 1_240, 1_240, 1_540, 1_750, 1_750, 1_675),
        *(425, 425, 400, 390),
    ]
    for year in years:
        for name in ("frame", "ids", "flows", "events"):
            pd.testing.assert_frame_equal(
                read_year(whole, year, name), read_year(stopped, year, name)
            )
    same_run(whole, stopped)


@pytest.mark.parametrize(
    "stops",
    [(2025,), (2028,), (2034,), (2025, 2028, 2032, 2034)],
)
def test_other_stops(whole, tmp_path, stops):
    same_run(whole, run(tmp_path / "stopped", *stops))


def pay_of(place, period, periods=END - START, draw=0):
    """The first draw for pay at this place, built without the project."""
    earnings = 5  # The sixth slot.
    key = np.random.SeedSequence(
        [5200 + draw, 0x4D36], spawn_key=(period, earnings, place)
    )
    assert period <= periods
    return np.random.default_rng(key).random()


def test_what_the_resumed_run_knows_in_2033(copy):
    folder, people = copy(2032), Village()
    runner = again(folder, people)
    assert runner.year == 2032
    frame = runner.step().set_index("person_id")
    assert frame.index.tolist() == [7, 8, 9, 10, 11, 12, 14, 17]
    assert frame.loc[17, ["mother", "weight"]].tolist() == [10, 60.0]
    period, places = people.seen[2033]
    assert period == 8
    assert places[8] == 7
    assert 17 not in places
    runner.step()
    assert people.seen[2034][1][17] == 16
    pay = 0.5023658041341624
    assert frame.loc[8, "pay"] == pay == pay_of(place=7, period=8)
    assert pay_of(place=1, period=8) == 0.5765257420401887
    assert pay_of(place=7, period=1) == 0.34864357624445463


def test_a_context_that_somebody_keeps(whole, tmp_path):
    # Number 15 is born in 2026, and nobody can draw for it in that year.
    people, kept = Village(), []

    def close_year(frame, context, marital, flows):
        kept.append(context)
        return people.close_year(frame, context, marital, flows)

    runner = begin(tmp_path / "run", people, close_year=close_year)
    runner.step()
    runner.step()
    later = [context for _, context in past_years(whole, "frame")]
    for in_2026, in_2027 in (kept, later[1:3]):
        assert (in_2026.year, in_2027.year) == (2026, 2027)
        assert list(in_2026.person_ordinals) == list(range(1, 15))
        assert in_2027.person_ordinals[15] == 14


def test_a_runner_keeps_only_the_present_year(tmp_path):
    runner = begin(tmp_path / "run")
    for year in range(2026, 2029):
        runner.step()
        (transition,) = runner._run.transitions
        assert transition.closing_year == year


def test_newcomers_have_their_places_from_the_start(whole):
    # Numbers 9 and 14 come after the child of 2026, and still have the
    # places after the eight who are here at the start.
    for person, place, year in ((9, 8, 2028), (14, 13, 2031), (14, 13, 2033)):
        frame = read_year(whole, year).set_index("person_id")
        assert frame.loc[person, "pay"] == pay_of(place, year - START)


def test_numbers_of_people_who_were_left_out(tmp_path):
    # Number 30 is in the source file, so the first child is number 31.
    given = {"reserved_real_ids": (30,)}
    folder = run(tmp_path / "stopped", 2025, 2032, **given)
    ids = [read_year(folder, year, "ids") for year in MOTHERS]
    assert [one["person_id"].tolist() for one in ids] == [
        *([31], [32], [33], [34])
    ]
    same_run(folder, run(tmp_path / "whole", **given))


def test_a_first_table_is_prepared_once(tmp_path):
    def doubled(frame):
        return frame.assign(weight=frame["weight"] * 2)

    def told():
        people = Village()
        return people, replace(people.modules(), initialize=doubled)

    def hazard(frame, context):
        raise Enough

    first = {"scheduled_entries": None, "schedule_builder": heavier(1)}
    for name, stops in (("whole", ()), ("stopped", (2025, 2032))):
        people, modules = told()
        runner = begin(tmp_path / name, people, modules=modules, **first)
        while runner.year < END:
            if runner.year in stops:
                people, modules = told()
                runner = again(tmp_path / name, people, modules=modules)
                runner.reschedule(heavier(1))
                with pytest.raises(Enough):
                    runner.try_deaths(people.mortality, hazard)
            runner.step()
        # All but the newcomers have twice their weight.
        weights = [
            read_year(tmp_path / name, year)["weight"].sum()
            for year in (2025, 2027, 2028)
        ]
        assert weights == [2_180, 2_480, 2_780]
    same_run(tmp_path / "whole", tmp_path / "stopped")


def test_a_plans_word_is_drawn_once(whole):
    last = read_year(whole, 2034).set_index("person_id")
    assert last.loc[7, "plan"] == one_word(2026, 7) != one_word(2033, 7)


def test_another_draw_is_another_run(whole, tmp_path):
    other = run(tmp_path / "other", card=card(draw_index=1))
    error = refused("RUNS_DIFFER", same_run, whole, other)
    assert "2026: frame" in str(error)


def test_the_same_village_through_the_gate(whole):
    people = Village()
    gate = run_gate(
        start(),
        people.modules(),
        GateRunRequest(horizon=END),
        scheduled_entries=arrivals(),
        emigration_hazard=leave,
        reserved_real_ids=(),
    )
    flows = []
    for year, frame in enumerate(gate.projection.slices, start=START):
        assert table_digest(frame) == table_digest(read_year(whole, year))
        flows.append(read_year(whole, year, "flows"))
    names = ["person_id", "year", "kind", "weight", "entry_kind"]
    events = [
        (e.person_id, e.year, e.kind.value, e.weight, e.entry_kind)
        for e in gate.events
    ]
    found = pd.concat(flows)[names].astype(object)
    found = found.where(found.notna(), None)
    assert [*found.itertuples(index=False, name=None)] == events
    assert len(events) == 21


def test_both_kinds_of_streams_give_the_same_run(whole, tmp_path):
    folder = tmp_path / "registry"
    same_run(whole, run(folder, card=card(rng_streams="registry")))
    streams = {"DirectRNGStreams": whole, "ProjectionRNGRegistry": folder}
    for name, place in streams.items():
        for frame, context in past_years(place, "frame"):
            assert type(context.rng_registry).__name__ == name
            if context.year > START and 8 in frame["person_id"].tolist():
                pay = frame.set_index("person_id").loc[8, "pay"]
                drawn = context.person_generator("earnings", 8).random()
                assert drawn == pay == pay_of(7, context.year - START)


def test_the_order_of_the_rows_is_free(whole, tmp_path):
    def shuffled(table):
        return table.sample(frac=1, random_state=3)

    first = start()
    given = {year: shuffled(cohort) for year, cohort in arrivals().items()}
    kept = {year: cohort.copy() for year, cohort in given.items()}
    folder = tmp_path / "shuffled"
    runner = begin(folder, start=shuffled(first), scheduled_entries=given)
    while runner.year < END:
        runner.step().loc[:, "weight"] = 0.0
    same_run(whole, folder)
    pd.testing.assert_frame_equal(first, start())
    for year, cohort in given.items():
        pd.testing.assert_frame_equal(cohort, kept[year])


# Tables


def cells(column):
    return [(type(cell).__name__, repr(cell)) for cell in column]


def mixed():
    words = ["x", None, float("nan"), pd.NA, "x", "", "\x00", "\ud800"]
    return pd.DataFrame(
        {
            "words": pd.Series(words, dtype=object),
            "gap": pd.array([1, None, -3, 4, 5, 6, 7, 8], dtype="Int64"),
            "floats": [0.0, -0.0, np.nan, np.inf, 1e-320, 0.1, 2.0, 3.0],
        }
    )


def test_a_text_column_comes_back_as_it_was(tmp_path):
    table = mixed().iloc[:4].set_axis([3, 1, 2, 9])
    digest = write_table(table, tmp_path / "t.npz")
    back = read_table(tmp_path / "t.npz")
    pd.testing.assert_frame_equal(table, back)
    assert cells(back["words"]) == [
        ("str", "'x'"),
        ("NoneType", "None"),
        ("float", "nan"),
        ("NAType", "<NA>"),
    ]
    assert cells(back["gap"]) == cells(table["gap"])
    assert np.signbit(back["floats"]).tolist() == [False, True, False, False]
    assert back.index.tolist() == [3, 1, 2, 9]
    assert digest == table_digest(table) == table_digest(back)


INDEX = pd.Index([5, 5, 2], name="row")


@pytest.mark.parametrize(
    "table",
    [
        mixed(),
        mixed().iloc[:0],
        pd.DataFrame(),
        pd.DataFrame(index=INDEX),
        pd.DataFrame({"a": [1, 2, 3]}, index=INDEX),
        pd.DataFrame({"a": [1, 2, 3]}, index=pd.RangeIndex(9, 0, -3)),
        pd.DataFrame({"a": [1]}, index=["x"]).rename_axis(columns="c"),
        pd.DataFrame([[1, 2.5, "x"]], columns=[7, "a", "a"]),
        pd.DataFrame({"a": [True, False]}).astype("bool"),
        pd.DataFrame({"a": [1, 2]}, dtype="uint8"),
        pd.DataFrame({"a": [0.1, np.nan]}, dtype="float32"),
        pd.DataFrame({"a": pd.array([True, None], dtype="boolean")}),
        pd.DataFrame({"a": pd.array([0.5, None], dtype="Float32")}),
        pd.DataFrame({"a": pd.array([2**64 - 1, None], dtype="UInt64")}),
        pd.DataFrame({"a": pd.array(["x", None], dtype="string")}),
        pd.DataFrame({"a": pd.array(["x", None], dtype="str")}),
        pd.DataFrame(
            {"a": [1, 1.0, True, "1", date(2026, 3, 1), 2**80, -0.0, 0.0]},
            dtype=object,
        ),
    ],
)
def test_tables_that_come_back(table, tmp_path):
    before = table.copy()
    digest = write_table(table, tmp_path / "t.npz")
    back = read_table(tmp_path / "t.npz")
    pd.testing.assert_frame_equal(table, before)
    pd.testing.assert_frame_equal(
        back, before, check_index_type=True, check_column_type=True
    )
    assert back.dtypes.tolist() == before.dtypes.tolist()
    for place in range(len(table.columns)):
        one, two = table.iloc[:, place], back.iloc[:, place]
        assert cells(one) == cells(two)
    assert table_digest(back) == digest


class Word(str):
    pass


@pytest.mark.parametrize(
    "column",
    [
        pd.to_datetime(["2026-03-01"]),
        pd.to_timedelta([1], unit="D"),
        pd.Categorical(["a"]),
        pd.arrays.SparseArray([1]),
        np.array([1j]),
        pd.period_range("2026-03", periods=1),
        pd.interval_range(0, 1),
        *(
            pd.Series([cell], dtype=object)
            for cell in (
                *(np.int64(1), np.float64(1), np.bool_(True), np.str_("a")),
                *(datetime(2026, 3, 1), pd.Timestamp("2026-03-01"), pd.NaT),
                *((1, 2), [1], b"x", 1j, Word("a"), ProjectionModule.AGING),
            )
        ),
    ],
)
def test_columns_that_no_file_keeps(column, tmp_path):
    table = pd.DataFrame({"a": column})
    refused("CANNOT_STORE", write_table, table, tmp_path / "t.npz")
    refused("CANNOT_STORE", table_digest, table)


def test_tables_that_no_file_keeps(tmp_path, monkeypatch):
    noted = pd.DataFrame({"a": [1]})
    noted.attrs["source"] = "x"
    levels = pd.DataFrame(
        {"a": [1]}, index=pd.MultiIndex.from_tuples([(1, 2)])
    )
    for table in (noted, levels, noted["a"], {"a": [1]}, None):
        refused("CANNOT_STORE", write_table, table, tmp_path / "t.npz")

    def changed(path):
        return pd.DataFrame({"a": [1.0]})

    monkeypatch.setattr(year_store, "read_table", changed)
    one = pd.DataFrame({"a": [1]})
    refused("CANNOT_STORE", write_table, one, tmp_path / "t.npz")


def test_the_digest_goes_by_content():
    table = pd.DataFrame({"a": [1, 2], "b": ["x", None]})
    others = [
        table.assign(a=[1, 3]),
        table.assign(b=["x", "y"]),
        table.astype({"a": "Int64"}),
        table.astype({"b": object}),
        table[["b", "a"]],
        table.rename(columns={"a": "c"}),
        table.iloc[::-1],
        table.set_axis([1, 2]),
        table.iloc[:1],
        table.assign(c=1),
    ]
    digests = {table_digest(one) for one in (table, *others)}
    assert len(digests) == 11
    assert table_digest(table.copy()) == table_digest(table)
    # Two different patterns of bits are both no number.
    odd = np.array([0x7FF8000000000001], dtype=np.uint64).view(np.float64)
    one, two = pd.DataFrame({"a": odd}), pd.DataFrame({"a": [np.nan]})
    assert table_digest(one) == table_digest(two)


def test_a_file_that_is_no_table(tmp_path):
    (tmp_path / "words.npz").write_text("words")
    np.savez(tmp_path / "other.npz", a=np.arange(3))
    for name in ("words.npz", "other.npz", "nowhere.npz"):
        refused("NOT_STORED", read_table, tmp_path / name)


# What steps remember


def test_logs_come_back_as_they_were(tmp_path):
    table = pd.DataFrame({"day": pd.Series([date(2026, 3, 1)], dtype=object)})
    odd = {
        "outside": {"people": 2, "weight": 500.0},
        "labels": ["a", "b"],
    }
    typed = {1: np.float64(0.1), "t": (True, None, [table]), 2.0: np.int16(3)}
    entries = {2026: table, 2027: odd, 2029: typed}

    class Logging(Village):
        def __init__(self):
            super().__init__()
            self.log = {}

        def aging(self, frame, context, rng):
            if context.year in entries:
                self.log[context.year] = entries[context.year]
            return super().aging(frame, context, rng)

        def keeps(self):
            return super().keeps() | {"aging": (LogOf(self.log),)}

    runner = begin(tmp_path / "logs", Logging())
    for _ in range(5):
        runner.step()
    back = Logging()
    again(tmp_path / "logs", back)
    assert list(back.log) == [2026, 2027, 2029]
    pd.testing.assert_frame_equal(back.log[2026], table)
    assert cells(back.log[2026]["day"]) == cells(table["day"])
    assert back.log[2027] == odd
    found = back.log[2029]
    pd.testing.assert_frame_equal(found["t"][2][0], table)
    assert cells(found) == cells(typed)
    assert cells([found[1], found[2.0], found["t"][0], found["t"][1]]) == [
        ("float64", "np.float64(0.1)"),
        ("int16", "np.int16(3)"),
        ("bool", "True"),
        ("NoneType", "None"),
    ]


def test_an_object_that_calls_build_up(tmp_path):
    straight, stopped = Village(), Village()
    runner = begin(tmp_path / "straight", straight)
    while runner.year < 2028:
        runner.step()
    runner = begin(tmp_path / "stopped", stopped)
    runner.step()
    later = Village()
    runner = again(tmp_path / "stopped", later)
    assert later.tally.told == stopped.tally.told == ((2026, 2),)
    runner.step()
    runner.step()
    assert later.tally.told == ((2026, 2), (2027, 0), (2028, 5))
    assert later.tally.told == straight.tally.told


def test_calls_that_are_written_down():
    class Shelf:
        def __init__(self):
            self.rows = []

        def put(self, table, *, name="x"):
            if name == "bad":
                raise ValueError("bad")
            self.rows.append(len(table))
            table["seen"] = name
            return table

        def odd(self):
            return object()

    shelf = Repeated(Shelf(), ("put", "odd"))
    refused("STATE_NOT_NAMED", Repeated, Shelf(), "put")
    refused("STATE_NOT_NAMED", Repeated, Shelf(), ())
    refused("STATE_NOT_NAMED", Repeated, Shelf(), ("take",))
    table = pd.DataFrame({"a": [1]})
    with pytest.raises(ValueError, match="bad"):
        shelf.put(table, name="bad")
    refused("CANNOT_STORE", shelf.put, table, name=object())
    assert shelf.rows == [] == shelf._calls
    assert shelf.put(table)["seen"].tolist() == ["x"]
    assert shelf.rows == [1]
    # The arguments are those before the call.
    assert list(shelf._tables[0]) == ["a"]
    refused("CANNOT_STORE", shelf.odd)
    # The object has changed and nobody can repeat it.
    refused("CANNOT_STORE", shelf.put, table)
    with pytest.raises(AttributeError):
        shelf.rows_ = 3


EVENTS = {
    2025: [("death", 2), ("birth", 9, 5)],
    2026: [("wedding", 8, 4)],
    2027: [("death", 8), ("recovery", 7)],
}


def test_the_book_of_lives_is_told_again(tmp_path):
    town = Town(village())

    def told(book):
        def close_year(frame, context, marital, flows):
            for event in EVENTS[context.year]:
                town.happen(*event)
            return {"roster": town.close(book)[0]}

        steps = Village().modules()
        return {
            "card": card(start_year=2024, end_year=2027),
            "folder": tmp_path / "book",
            "modules": replace(steps, mortality=lambda frame, *_: frame),
            "keeps": dict.fromkeys(SLOTS, ()) | {"book": (book,)},
            "close_year": close_year,
        }

    def new_book():
        methods = ("start", "add", "add_rows", "close_year")
        return Repeated(EventBook(), methods)

    book = new_book()
    book.start(
        village(),
        marriages=rows("marriages", *couple_rows(1, 2, WEDDING)),
        awards=rows("awards", (7, MARCH_2019)),
        past_pay=rows("past_pay", (5, 2024, 0.0, "reported", None)),
        groups=STAGE_1,
        seed=10,
    )
    first = {"start": people(2024, (1, 1980, "male", 1)), "first_tables": {}}
    first |= {"reserved_real_ids": ()}
    runner = YearRunner(**told(book), **first)
    runner.step()
    runner.step()

    book = new_book()
    YearRunner.resume(**told(book)).step()
    assert book.book().digest() == three_years()[1].digest()
    events = book.book().events
    death = events[(events["kind"] == "death") & (events["person_id"] == 2)]
    assert death[["month", "source"]].values.tolist() == [[24_311, "drawn"]]
    # The roster stands in the folder once, and the book's call points to it.
    assert not [*(tmp_path / "book" / "2026").glob("keep-book-0-1*")]


# Couples


def couples(year, *rows):
    """People of ``year``: number, sex, and the spouse's number."""
    table = people(year, *[(one, 1970, sex, 1) for one, sex, _ in rows])
    spouses = [spouse for *_, spouse in rows]
    size = len(rows)
    return table.assign(
        marital_status=[
            "never_married" if s is None else "married" for s in spouses
        ],
        spouse_person_id=pd.array(spouses, dtype="Int64"),
        widowhood_year=pd.array([None] * size, dtype="Int64"),
        late_spouse_person_id=pd.array([None] * size, dtype="Int64"),
        widowed_in_projection=False,
        spouse_abroad_person_id=pd.array([None] * size, dtype="Int64"),
        spouse_abroad_year=pd.array([None] * size, dtype="Int64"),
    )


def test_a_newcomer_whose_husband_died_before_the_stop(tmp_path):
    here = couples(2025, (1, "male", 11), (2, "male", 12), (3, "male", None))
    coming = couples(2030, (11, "female", 1), (12, "female", 2))
    steps = Village().modules()

    def deaths(frame, context, rng):
        return frame[~(frame["person_id"].eq(1) & (context.year == 2027))]

    def left(frame, context):
        gone = frame["person_id"].eq(2) & (context.year == 2028)
        return gone.to_numpy(dtype=float)

    def births(frame, context, marital, rng):
        return settle_marital_state(frame, context, marital)

    given = {
        "card": card(end_year=2032),
        "modules": replace(
            steps,
            mortality=deaths,
            marital_core=ExitAwareMaritalStep(RecordedDeathMaritalStep()),
            fertility=births,
        ),
        "keeps": dict.fromkeys(SLOTS, ()),
        "close_year": lambda *_: {},
        "emigration_hazard": left,
    }
    first = {"start": here, "scheduled_entries": {2031: coming}}
    first |= {"first_tables": {}, "reserved_real_ids": ()}
    runner = YearRunner(folder=tmp_path / "whole", **given, **first)
    while runner.year < 2032:
        runner.step()
    runner = YearRunner(folder=tmp_path / "stopped", **given, **first)
    while runner.year < 2029:
        runner.step()
    runner = YearRunner.resume(folder=tmp_path / "stopped", **given)
    found = [runner.step() for _ in range(3)][1].set_index("person_id")
    assert found["marital_status"].to_dict() == {
        3: "never_married",
        11: "widowed",
        12: "married",
    }
    assert found.loc[
        11, ["widowhood_year", "late_spouse_person_id"]
    ].tolist() == [2027, 1]
    assert found.loc[
        12, ["spouse_abroad_person_id", "spouse_abroad_year"]
    ].tolist() == [2, 2028]
    flows = read_year(tmp_path / "stopped", 2031, "flows")
    lines = flows[flows["outcome"].notna()]
    assert lines[["person_id", "outcome"]].values.tolist() == [
        [11, "widowed"],
        [12, "spouse_abroad"],
    ]
    # Each line stands in one year only.
    flows = read_year(tmp_path / "stopped", 2032, "flows")
    assert flows["outcome"].isna().all()
    same_run(tmp_path / "whole", tmp_path / "stopped")


def test_whoever_leaves_in_the_year_of_arrival(tmp_path):
    # The schedule names the chance of each; number 14 comes and goes in 2031.
    chances = dict.fromkeys(range(9, 14), 0.0) | {14: 1.0}

    def left(frame, context):
        now = frame["person_id"].eq(14) & (context.year == 2031)
        return np.where(now, 1.0, leave(frame, context))

    given = {"emigration_hazard": left}
    first = {"schedule_builder": recorded(arrivals(), chances)}
    first |= {"scheduled_entries": None} | given
    whole = run(tmp_path / "whole", **first)
    runner = begin(tmp_path / "stopped", **first)
    while runner.year < END:
        if runner.year in (2030, 2031):
            runner = again(tmp_path / "stopped", **given)
        runner.step()
    flows = read_year(whole, 2031, "flows")
    flows = flows.set_index("kind")["person_id"]
    assert flows["scheduled_entry"] == flows["emigration"] == 14
    assert 14 not in read_year(whole, 2031)["person_id"].tolist()
    same_run(whole, tmp_path / "stopped")


# What is refused


def test_a_folder_holds_one_run(tmp_path, copy):
    folder = copy(2026)
    refused("FOLDER_IN_USE", begin, folder)
    for nothing in (tmp_path / "nowhere", tmp_path):
        assert years_done(nothing) == ()
        refused("NOTHING_TO_RESUME", again, nothing)
        refused("NOTHING_TO_RESUME", same_run, nothing, nothing)
        refused("NOTHING_TO_RESUME", past_years, nothing, "frame")
    # Whole years without a card are somebody's run too.
    (folder / "card.json").unlink()
    refused("FOLDER_IN_USE", begin, folder)
    refused("NOTHING_TO_RESUME", again, folder)


def test_another_run_is_refused(copy, monkeypatch):
    folder = copy(2027)
    other = {
        "end_year": card(end_year=2040),
        "run_id": card(run_id="town"),
        "draw_index": card(draw_index=1),
        "rng_streams": card(rng_streams="registry"),
        "inputs people": card(inputs={"people": "a2"}),
        "inputs laws": card(inputs={"people": "a1", "laws": "b"}),
    }
    for name, one in other.items():
        error = refused("OTHER_RUN", again, folder, card=one)
        assert error.endswith(f"before: {name}")
    for name, value in (
        ("emigration_hazard", None),
        ("marital_step_handles_arrivals", True),
        ("metadata", {"nawi_by_year": {2026: 1.0}}),
    ):
        error = refused("OTHER_RUN", again, folder, **{name: value})
        assert error.endswith(f"before: {name}")
    monkeypatch.setattr(year_store.platform, "python_version", lambda: "2")
    assert "Python" in refused("OTHER_RUN", again, folder)
    monkeypatch.undo()
    for name, package in (("pandas", pd), ("NumPy", np)):
        monkeypatch.setattr(package, "__version__", "2")
        assert name in refused("OTHER_RUN", again, folder)
        monkeypatch.undo()
    assert again(folder).year == 2027


def test_every_slot_says_what_it_remembers(tmp_path):
    keeps = Village().keeps()
    lacking = {name: own for name, own in keeps.items() if name != "earnings"}
    error = refused("STATE_NOT_NAMED", begin, tmp_path / "a", keeps=lacking)
    assert "earnings" in error
    for wrong in (None, [], LogOf({}), ({},)):
        given = keeps | {"earnings": wrong}
        refused("STATE_NOT_NAMED", begin, tmp_path / "a", keeps=given)
    for name in ("Book", "a-b", "", 3):
        given = keeps | {name: ()}
        refused("STATE_NOT_NAMED", begin, tmp_path / "a", keeps=given)
    refused("STATE_NOT_NAMED", begin, tmp_path / "a", keeps=None)
    refused("STATE_NOT_NAMED", LogOf, [])
    assert not (tmp_path / "a").exists()
    # The slots can be named by the loop's own words for them.
    named = {ProjectionModule(slot): keeps.pop(slot) for slot in SLOTS}
    begin(tmp_path / "a", keeps=named | keeps)


def test_other_keepers_are_refused(copy):
    class Wider(Tally):
        def more(self):
            return None

    folder, people = copy(2026), Village()
    keeps = people.keeps()
    wider = Repeated(Wider(), ("add", "more"))
    for name, own in (
        ("mortality", ()),
        ("mortality", (people.tally,)),
        ("aging", (LogOf({}),)),
        ("book", ()),
        ("tally", (wider,)),
        ("mortality", (LogOf({2026: 1}),)),
    ):
        given = keeps | {name: own}
        error = refused("OTHER_KEEPERS", again, folder, keeps=given)
        assert name in error
    people.tally.add(2027, 0)
    refused("OTHER_KEEPERS", again, folder, people)


def change(folder, year, name="frame"):
    """Change one cell on the disk."""
    path = folder / str(year) / f"{name}.npz"
    table = read_table(path)
    table.iloc[0, 0] += 1
    write_table(table, path)


def test_a_cell_that_somebody_changed(whole, copy):
    folder = copy()
    change(folder, 2030)
    for function, *given in (
        (again, folder),
        (read_year, folder, 2030),
        (same_run, whole, folder),
        (same_run, folder, whole),
    ):
        error = refused("YEAR_CHANGED", function, *given)
        assert "2030: frame" in error
    with pytest.raises(JoinedRunError, match="YEAR_CHANGED: 2030: frame"):
        list(past_years(folder, "frame"))
    assert len(read_year(folder, 2029)) == 13


@pytest.mark.parametrize(
    ("file", "year"),
    [
        ("2026/keeps.npz", "2026: keeps"),
        ("2026/keep-mortality-0-0.npz", "2026: keep-mortality-0-0"),
        ("2026/year.json", "2026: year.json"),
        ("2027/year.json", "2027: year.json"),
        ("reserved.npz", "reserved"),
        ("schedule/2031.npz", "schedule/2031"),
        ("card.json", "card.json"),
    ],
)
def test_files_that_somebody_changed(copy, file, year):
    folder = copy(2027)
    path = folder / file
    if path.suffix == ".json":
        said = json.loads(path.read_text())
        # The card's own tables, or the next free number.
        if "next_number" in said:
            said["next_number"] += 1
        else:
            said["keeps"]["book"] = []
            del said["keeps"]["tally"]
        path.write_text(json.dumps(said))
    else:
        path.write_bytes(path.read_bytes()[:-30])
    if file == "card.json":
        # Whoever hands in the same keepers as the changed card.
        keeps = Village().keeps()
        del keeps["tally"]
        error = refused(
            "YEAR_CHANGED", again, folder, keeps=keeps | {"book": ()}
        )
    else:
        error = refused("YEAR_CHANGED", again, folder)
    assert year in error
    if path.suffix == ".npz":
        path.unlink()
        assert year in refused("YEAR_CHANGED", again, folder)


def test_a_year_from_another_run_is_refused(whole, copy, tmp_path):
    other = run(tmp_path / "other", card=card(draw_index=1))
    folder = copy(2029)
    shutil.rmtree(folder / "2027")
    shutil.copytree(other / "2027", folder / "2027")
    error = refused("YEAR_CHANGED", again, folder)
    assert "2027 doesn't follow 2026" in error


def test_a_year_that_is_missing(copy):
    folder = copy(2032)
    shutil.rmtree(folder / "2031")
    error = refused("YEAR_SKIPPED", again, folder)
    assert "2032" in error and "2031" in error
    refused("YEAR_SKIPPED", years_done, folder)
    for year in range(2025, 2031):
        shutil.rmtree(folder / str(year))
    refused("YEAR_SKIPPED", again, folder)


def test_a_repeated_call_that_answers_differently(copy):
    class Other(Tally):
        def add(self, year, count):
            return super().add(year, count) + (year == 2027)

    class Broken(Tally):
        def add(self, year, count):
            raise RuntimeError

    for target in (Other(), Broken()):
        people = Village()
        people.tally = Repeated(target, ("add",))
        folder = copy(2028, type(target).__name__)
        error = refused("REPEAT_DISAGREES", again, folder, people)
        assert "tally" in error


def test_a_number_that_somebody_has(tmp_path):
    class Rewinding(Village):
        def mortality(self, frame, context, rng):
            if context.year == 2026:
                # Number 9 arrives in 2028.
                context.synthetic_id_allocator.next_id = 9
            return super().mortality(frame, context, rng)

    runner = begin(tmp_path / "run", Rewinding())
    error = refused("NUMBER_USED_TWICE", runner.step)
    assert "2026" in error and "9" not in error
    refused("RUN_BROKEN_OFF", runner.step)
    refused("RUN_BROKEN_OFF", runner.try_deaths, None, None)
    refused("RUN_BROKEN_OFF", runner.reschedule, None)
    assert years_done(tmp_path / "run") == (2025,)


def test_after_the_last_year(whole):
    runner = again(whole)
    assert runner.year == END
    refused("RUN_FINISHED", runner.step)
    refused("RUN_FINISHED", runner.reschedule, None)
    refused("RUN_FINISHED", runner.try_deaths, None, None)


@pytest.mark.parametrize("breaks_at", ["frame.npz", "keeps.npz", "year.json"])
def test_a_write_that_breaks_off(whole, copy, monkeypatch, breaks_at):
    folder = copy(2032)
    runner = again(folder)

    def breaking(function):
        def write(*given):
            if any(str(one).endswith(breaks_at) for one in given):
                raise OSError("no space left")
            return function(*given)

        return write

    for name in ("write_table", "_write_json"):
        broken = breaking(getattr(year_store, name))
        monkeypatch.setattr(year_store, name, broken)
    with pytest.raises(OSError, match="no space"):
        runner.step()
    monkeypatch.undo()
    assert (folder / "2033.part").is_dir()
    assert years_done(folder) == tuple(range(START, 2033))
    refused("NOT_STORED", read_year, folder, 2033)
    refused("RUN_BROKEN_OFF", runner.step)
    runner = again(folder)
    while runner.year < END:
        runner.step()
    assert not [*folder.glob("*.part")]
    same_run(whole, folder)


def test_a_start_that_breaks_off_leaves_the_folder_free(
    whole, tmp_path, monkeypatch
):
    def full(path, said):
        raise OSError("no space left")

    monkeypatch.setattr(year_store, "_write_json", full)
    with pytest.raises(OSError, match="no space"):
        begin(
            tmp_path / "run",
            scheduled_entries={2027: arrivals()[2028].assign(year=2026)},
        )
    monkeypatch.undo()
    same_run(whole, run(tmp_path / "run"))
    assert sorted(
        one.name for one in (tmp_path / "run" / "schedule").iterdir()
    ) == [*("2028.npz", "2031.npz")]


def test_a_folder_that_lost_its_year_card_is_written_anew(whole, copy):
    folder = copy(2033)
    (folder / "2033" / "year.json").unlink()
    runner = again(folder)
    assert runner.year == 2032
    while runner.year < END:
        runner.step()
    same_run(whole, folder)


def test_two_runners_in_one_folder(copy):
    folder = copy(2032)
    one, two = again(folder), again(folder)
    one.step()
    refused("FOLDER_IN_USE", two.step)


def test_tables_of_the_caller_that_cannot_be_kept(tmp_path):
    table = pd.DataFrame({"a": [1]})
    for number, wrong in enumerate(
        (
            *({"frame": table}, {"cohort": table}, {"Roster": table}),
            *({"a/b": table}, {3: table}, {"roster": [1]}, None),
            {"roster": pd.DataFrame({"a": [pd.Timestamp("2026-01-01")]})},
        )
    ):
        folder = tmp_path / str(number)
        refused("CANNOT_STORE", begin, folder, first_tables=wrong)
        given = {"close_year": lambda *_, wrong=wrong: wrong}
        runner = begin(tmp_path / f"{number} later", **given)
        assert "2026" in refused("CANNOT_STORE", runner.step)


def test_logs_that_cannot_be_kept(tmp_path):
    class Early(Village):
        def aging(self, frame, context, rng):
            self.deaths[context.year + 1] = 0
            return super().aging(frame, context, rng)

    class Late(Village):
        def aging(self, frame, context, rng):
            if context.year == 2028:
                self.words[2026] = 0
            return super().aging(frame, context, rng)

    class Forgets(Village):
        def aging(self, frame, context, rng):
            self.words.pop(context.year - 1, None)
            return super().aging(frame, context, rng)

    runner = begin(tmp_path / "early", Early())
    refused("CANNOT_STORE", runner.step)
    runner = begin(tmp_path / "late", Late())
    runner.step()
    runner.step()
    assert "2026" in refused("CANNOT_STORE", runner.step)
    runner = begin(tmp_path / "forgets", Forgets())
    runner.step()
    assert "2026" in refused("CANNOT_STORE", runner.step)
    before = Village()
    before.deaths[2024] = 0
    refused("CANNOT_STORE", begin, tmp_path / "before", before)


@pytest.mark.parametrize(
    "wrong",
    [
        *({"end_year": START}, {"start_year": 0}, {"end_year": 9_999}),
        *({"draw_index": -1}, {"rng_streams": "other"}, {"run_id": " "}),
        *({"inputs": None}, {"inputs": {"laws": ""}}, {"inputs": {"\t": "a"}}),
        *({"inputs": {"laws": 3}}, {"run_id": None}),
    ],
)
def test_cards_that_are_none(wrong):
    refused("BAD_CARD", card, **wrong)


def test_a_card_is_plain_and_fixed(tmp_path):
    for wrong in (True, 2025.0, "2025", None, np.timedelta64(2025, "Y")):
        refused("NOT_A_WHOLE_NUMBER", card, start_year=wrong)
    inputs = {"laws": "a"}
    one = card(start_year=np.int16(2025), inputs=inputs)
    assert type(one.start_year) is int
    inputs["laws"] = "b"
    assert one.inputs["laws"] == "a"
    refused("BAD_CARD", begin, tmp_path / "a", card=None)


def test_the_metadata_of_a_run(tmp_path):
    seen, wages = [], {2026: 1.5, 2027: 2, 2028: np.float64(3)}

    class Reading(Village):
        def aging(self, frame, context, rng):
            seen.append(context.metadata["nawi_by_year"][context.year])
            with pytest.raises(TypeError):
                context.metadata["note"] = 1
            return super().aging(frame, context, rng)

    folder, given = tmp_path / "run", {"metadata": {"nawi_by_year": wages}}
    runner = begin(folder, Reading(), **given)
    runner.step()
    wages[2027] = 99
    runner.step()
    refused("OTHER_RUN", again, folder, Reading(), **given)
    wages[2027] = 2.0
    series = {"metadata": {"nawi_by_year": pd.Series(wages)}}
    again(folder, Reading(), **series).step()
    assert seen == [1.5, 2, 3]
    for wrong in ({"other": {2026: 1}}, {"nawi_by_year": 1.5}):
        refused("METADATA_REFUSED", begin, tmp_path / "b", metadata=wrong)


# Reading


def test_past_years_are_asked_in_order(whole):
    pays, periods = {}, []
    for frame, context in past_years(whole, "frame"):
        periods.append((context.year, context.period_index))
        assert not context.metadata
        old = frame.loc[frame["age"] >= 15, "person_id"].tolist()
        if context.year > START:
            pays[context.year] = {
                person: context.person_generator("earnings", person).random()
                for person in old
            }
        born = MOTHERS.get(context.year)
        if born:
            child = frame["person_id"].max()
            with pytest.raises(KeyError):
                context.person_generator("earnings", child)
    assert periods == [(year, year - START) for year in range(START, END + 1)]
    for year, found in pays.items():
        frame = read_year(whole, year).set_index("person_id")
        assert frame.loc[list(found), "pay"].to_dict() == found
    years = [context.year for _, context in past_years(whole, "cohort")]
    assert years == [2028, 2031]


def test_past_years_have_the_draw_of_the_run(tmp_path):
    folder = run(tmp_path / "run", card=card(draw_index=2))
    for frame, context in past_years(folder, "frame"):
        if context.year > START and 8 in frame["person_id"].tolist():
            pay = frame.set_index("person_id").loc[8, "pay"]
            drawn = context.person_generator("earnings", 8).random()
            assert context.draw_index == 2
            assert drawn == pay == pay_of(7, context.year - START, draw=2)


def test_tables_that_the_folder_lacks(whole, copy):
    refused("NOT_STORED", past_years, whole, "roster")
    refused("NOT_STORED", read_year, whole, 2036)
    refused("NOT_STORED", read_year, whole, 2027, "cohort")
    refused("NOT_A_WHOLE_NUMBER", read_year, whole, "2027")


def test_everybody_who_got_a_place(whole):
    ids = [
        read_year(whole, year, "ids")["person_id"].tolist()
        for year in range(START, END + 1)
    ]
    assert ids[0] == list(range(1, 15))
    assert ids[1:] == [[15], [], [], [16], [], [], [], [17], [], [18]]


def test_runs_that_differ(whole, copy, tmp_path):
    assert "2034 is in one" in refused(
        "RUNS_DIFFER", same_run, whole, copy(2033)
    )
    given = {
        2028: arrivals()[2028],
        2031: arrivals()[2031].assign(weight=26.0),
    }
    heavier = run(tmp_path / "heavier", scheduled_entries=given)
    for pair in ((whole, heavier), (heavier, whole)):
        assert "2031: cohort" in refused("RUNS_DIFFER", same_run, *pair)


def test_runs_that_differ_in_the_next_number(whole, tmp_path):
    class Wasteful(Village):
        def births(self, frame, context, marital, rng):
            if context.year == END:
                frame = super().births(frame, context, marital, rng)
                context.synthetic_id_allocator.allocate(1)
                return frame
            return super().births(frame, context, marital, rng)

    runner = begin(tmp_path / "run", Wasteful())
    while runner.year < END:
        runner.step()
    error = refused("RUNS_DIFFER", same_run, whole, tmp_path / "run")
    assert "2035: the next free number" in error


# Arrivals that depend on the run


def heavier(factor):
    """The same arrivals; number 14's weight times ``factor``."""

    def build(allocator):
        frames = arrivals()
        allocator.allocate(6)
        frames[2031]["weight"] *= factor
        return EntrantSchedule(
            frames, {2031: {"scale": factor}}, {"factor": factor}
        )

    return build


def test_a_schedule_that_changes_on_the_way(tmp_path):
    first = {"scheduled_entries": None, "schedule_builder": heavier(1)}
    runner = begin(tmp_path / "changed", **first)
    while runner.year < 2029:
        runner.step()
    new = runner.reschedule(heavier(1.4))
    assert new.frames[2031]["weight"].tolist() == [35.0]
    assert new.provenance == {"factor": 1.4}
    assert new.alignment == {2031: {"scale": 1.4}}
    new.frames[2031]["weight"] = 0.0
    while runner.year < END:
        runner.step()
    folder = tmp_path / "changed"
    assert read_year(folder, 2031, "cohort")["weight"].tolist() == [35.0]
    schedule = read_table(folder / "schedule" / "2031.npz")
    assert schedule["weight"].tolist() == [25.0]
    last = read_year(folder, 2033).set_index("person_id")
    assert last.loc[14, "weight"] == 35.0
    assert 17 in last.index

    # Whoever knew it from the start gets the same years.
    known = {"scheduled_entries": None, "schedule_builder": heavier(1.4)}
    other = run(tmp_path / "known", **known)
    error = refused("RUNS_DIFFER", same_run, folder, other)
    assert "the schedule" in error


def test_a_stop_after_the_schedule_changed(tmp_path):
    first = {"scheduled_entries": None, "schedule_builder": heavier(1)}
    later, at_once = tmp_path / "later", tmp_path / "at once"
    for folder in (later, at_once):
        runner = begin(folder, **first)
        while runner.year < 2028:
            runner.step()
        runner.reschedule(heavier(1.4))
        runner.step()
    runner = again(later)
    runner.step()
    # Nobody arrives in 2030, but number 14 comes in 2031.
    assert "2031" in refused("NOT_RESCHEDULED", runner.step)
    # A trial would count number 14 with the first weight.
    refused("NOT_RESCHEDULED", runner.try_deaths, None, None)
    refused("NOT_RESCHEDULED", again(later).step)
    runner.reschedule(heavier(1.4))
    while runner.year < END:
        runner.step()
    runner = again(at_once, schedule_builder=heavier(1.4))
    while runner.year < END:
        runner.step()
    same_run(later, at_once)
    runner = begin(tmp_path / "straight", **first)
    while runner.year < END:
        if runner.year == 2028:
            runner.reschedule(heavier(1.4))
        runner.step()
    same_run(later, tmp_path / "straight")


def test_a_stop_after_the_schedules_record_changed(tmp_path):
    # The record names who leaves in the year of arrival.
    def noted(allocator):
        return replace(heavier(1)(allocator), provenance={"factor": "one"})

    folder = tmp_path / "run"
    first = {"scheduled_entries": None, "schedule_builder": heavier(1)}
    runner = begin(folder, **first)
    while runner.year < 2029:
        runner.step()
    runner.reschedule(noted)
    runner.step()
    refused("NOT_RESCHEDULED", again(folder).step)
    assert again(folder, schedule_builder=noted).step()["weight"].size == 13


def test_a_stop_before_the_year_of_the_new_schedule(tmp_path):
    folder = tmp_path / "run"
    first = {"scheduled_entries": None, "schedule_builder": heavier(1)}
    runner = begin(folder, **first)
    while runner.year < 2030:
        runner.step()
    runner.reschedule(heavier(1.4))
    # The year 2031 isn't written, so the folder knows only the first one.
    runner = again(folder)
    frame = runner.step().set_index("person_id")
    assert frame.loc[14, "weight"] == 25.0
    # Whoever makes the call again has the new weight.
    shutil.rmtree(folder / "2031")
    runner = again(folder)
    runner.reschedule(heavier(1.4))
    frame = runner.step().set_index("person_id")
    assert frame.loc[14, "weight"] == 35.0


def test_a_schedule_of_other_people(tmp_path):
    runner = begin(tmp_path / "run")

    def one_less(allocator):
        frames = {2028: arrivals()[2028].iloc[:4]}
        allocator.allocate(4)
        return frames

    def other_year(allocator):
        frames = arrivals()
        allocator.allocate(6)
        return {2028: frames[2028], 2030: frames[2031].assign(year=2029)}

    for builder in (one_less, other_year):
        refused("OTHER_PEOPLE", runner.reschedule, builder)
        refused(
            "OTHER_PEOPLE", again, tmp_path / "run", schedule_builder=builder
        )
    while runner.year < END:
        runner.step()
    assert len(read_year(tmp_path / "run", END)) == 7


class Enough(Exception):
    pass


def test_trying_the_next_years_deaths(whole, tmp_path):
    folder, people = tmp_path / "tried", Village()
    runner = begin(folder, people)
    seen = {}

    def deaths(frame, context, rng):
        people.deaths[context.year] = "a trace"
        people.words.pop(context.year - 1, None)
        context.synthetic_id_allocator.allocate(3)
        return people.mortality(
            frame.assign(weight=frame["weight"]), context, rng
        )

    def hazard(frame, context):
        draw = context.person_generator("mortality", 8).random()
        seen[context.year] = (len(frame), context.period_index, draw)
        raise Enough

    before = None
    while runner.year < END:
        logs = dict(people.deaths), dict(people.words)
        files = {path: path.stat().st_mtime_ns for path in folder.rglob("*")}
        for _ in range(2):
            with pytest.raises(Enough):
                runner.try_deaths(deaths, hazard)
            assert before in (None, seen[runner.year + 1])
            before = seen[runner.year + 1]
        assert (dict(people.deaths), dict(people.words)) == logs
        assert files == {
            path: path.stat().st_mtime_ns for path in folder.rglob("*")
        }
        before = None
        runner.step()
    same_run(whole, folder)
    # Survivors of the deaths, with the year's arrivals and before departures.
    assert [seen[year][0] for year in range(2026, END + 1)] == [
        *(7, 8, 13, 13, 13, 13, 13, 7, 8, 6)
    ]
    assert [seen[year][1] for year in range(2026, END + 1)] == [*range(1, 11)]


def test_a_trial_that_changes_a_past_entry(tmp_path):
    people = Village()
    runner = begin(tmp_path / "run", people)
    runner.step()

    def deaths(frame, context, rng):
        people.words[2026]["asked"] = 99
        return frame

    def hazard(frame, context):
        raise Enough

    with pytest.raises(Enough):
        runner.try_deaths(deaths, hazard)
    assert "2026" in refused("CANNOT_STORE", runner.step)


def test_a_trial_that_leaves_something(tmp_path):
    people = Village()
    runner = begin(tmp_path / "run", people)

    def nobody(frame, context):
        return np.zeros(len(frame))

    def unchanged(frame, context, rng):
        return frame

    def telling(frame, context, rng):
        people.tally.add(0, 0)
        return frame

    def everybody(frame, context, rng):
        return frame.iloc[:0]

    refused("TRIAL_NOT_ENDED", runner.try_deaths, unchanged, nobody)
    refused("TRIAL_NOT_ENDED", runner.try_deaths, everybody, nobody)
    refused("TRIAL_LEAVES_TRACES", runner.try_deaths, telling, nobody)
    assert people.tally.told == ()
    runner.step()
    assert people.tally.told == ((2026, 2),)


# Drawn villages


def drawn_village(seed):
    """A small run whose people, chances, arrivals and stops are drawn."""
    draw = random.Random(seed)
    size = draw.randint(0, 8)
    newcomers = draw.randint(0, 12 - size)
    chances = {
        name: draw.choice([0.0, 0.1, 0.4, 1.0])
        for name in ("death", "exit", "birth")
    }

    def some(year, first, count):
        ids = range(first, first + count)
        table = couples(
            year, *[(i, draw.choice(("male", "female")), None) for i in ids]
        )
        born = [year - draw.randint(0, 80) for _ in ids]
        weights = [draw.randint(1, 999) / 10 for _ in ids]
        return table.assign(
            birth_year=pd.array(born, dtype="int64"),
            age=[year - one for one in born],
            weight=pd.array(weights, dtype="float64"),
        )

    first, cohorts, number = some(START, 1, size), {}, size + 1
    arriving = [draw.randint(2026, 2031) for _ in range(newcomers)]
    for year in sorted(set(arriving)):
        count = arriving.count(year)
        cohorts[year] = some(year - 1, number, count)
        number += count
    tables = [first, *(cohorts[year] for year in sorted(cohorts))]
    # Marry some of them, also across the year of arrival.
    everybody = [(table, row) for table in tables for row in range(len(table))]
    draw.shuffle(everybody)
    for one, two in zip(everybody[::2], everybody[1::2], strict=False):
        if draw.random() < 0.6:
            for (table, row), (other, place) in ((one, two), (two, one)):
                table.loc[row, "marital_status"] = "married"
                spouse = other.loc[place, "person_id"]
                table.loc[row, "spouse_person_id"] = spouse
    years = range(START, 2031)
    stops = draw.sample(years, draw.randint(1, 6))
    return first, cohorts, chances, stops, draw.randrange(4)


class Drawn(Village):
    """Steps by chance, each with its own way to draw."""

    def __init__(self, chances):
        super().__init__()
        self.chances = chances

    def mortality(self, frame, context, rng):
        draws = [
            context.person_generator("mortality", person).random()
            for person in frame["person_id"]
        ]
        dead = np.array(draws, dtype=float) < self.chances["death"]
        self.deaths[context.year] = frame.loc[dead, ["person_id", "age"]]
        return frame.loc[~dead]

    def births(self, frame, context, marital, rng):
        frame = settle_marital_state(frame, context, marital)
        able = frame["sex"].eq("female") & frame["age"].between(15, 49)
        mothers = frame[
            able & (rng.random(len(frame)) < self.chances["birth"])
        ]
        if mothers.empty:
            return frame
        ids = context.synthetic_id_allocator.allocate(len(mothers)).tolist()
        new = couples(
            context.year,
            *[(i, rng.choice(["male", "female"]).item(), None) for i in ids],
        )
        new = new.assign(
            birth_year=context.year,
            age=0,
            weight=mothers["weight"].to_numpy(),
            mother=mothers["person_id"].array.astype("Int64"),
        )
        return pd.concat([frame, new], ignore_index=True)

    def departures(self, frame, context):
        return np.full(len(frame), self.chances["exit"])


def drawn_run(folder, seed, *, stops=None, more=0, gate=False):
    first, cohorts, chances, drawn, draw = drawn_village(seed)
    stops = drawn if stops is None else stops

    def told():
        steps = Drawn(chances)
        marital = ExitAwareMaritalStep(RecordedDeathMaritalStep())
        modules = replace(steps.modules(), marital_core=marital)
        return steps, modules

    # The schedule names the chance to leave in the year of arrival.
    given = {"schedule_builder": recorded(cohorts, chances["exit"])}
    given |= {"reserved_real_ids": ()}
    steps, modules = told()
    if gate:
        return run_gate(
            first,
            modules,
            GateRunRequest(2031, draw_index=draw, start_year=START),
            emigration_hazard=steps.departures,
            **given,
        )
    same = {"card": card(end_year=2031, draw_index=draw + more)}
    runner = begin(
        folder,
        steps,
        start=first,
        scheduled_entries=None,
        modules=modules,
        emigration_hazard=steps.departures,
        **same,
        **given,
    )
    while runner.year < 2031:
        if runner.year in stops:
            steps, modules = told()
            runner = again(
                folder,
                steps,
                modules=modules,
                emigration_hazard=steps.departures,
                **same,
            )
        runner.step()
    return folder


@pytest.mark.parametrize("tens", range(20))
def test_drawn_villages(tmp_path, tens):
    for seed in range(5 * tens, 5 * tens + 5):
        whole = drawn_run(tmp_path / f"{seed}", seed, stops=())
        same_run(whole, drawn_run(tmp_path / f"{seed} stopped", seed))


@pytest.mark.parametrize("seed", range(0, 100, 4))
def test_drawn_villages_through_the_gate(tmp_path, seed):
    folder = drawn_run(tmp_path / "stopped", seed)
    gate = drawn_run(None, seed, gate=True)
    for year, frame in enumerate(gate.projection.slices, start=START):
        assert table_digest(frame) == table_digest(read_year(folder, year))
    lines = pd.concat(
        [read_year(folder, year, "flows") for year in range(START, 2032)]
    )
    assert len(lines) == len(gate.events) + len(gate.arrivals_without_spouse)


def test_the_drawn_villages_have_every_kind_of_flow(tmp_path):
    kinds, seeds = set(), iter(range(100))
    while len(kinds) < 6:
        folder = drawn_run(tmp_path / "run", next(seeds), stops=())
        for year in range(2026, 2032):
            flows = read_year(folder, year, "flows")
            kinds |= {*flows["kind"].dropna(), *flows["outcome"].dropna()}
        shutil.rmtree(folder)
    assert kinds == {
        *("birth", "scheduled_entry", "death", "emigration"),
        *("widowed", "spouse_abroad"),
    }
