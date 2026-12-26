"""What a birth step owes its run: marriages carried on, later mothers.

INVENTED people and chances only.  Every hand case goes through the real
loop (``run_gate``).  Deaths, departures and births are fixed by hand, so
each expected number can be read off the case.
"""

from __future__ import annotations

from dataclasses import replace
from functools import partial
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pandas.testing import assert_frame_equal

from populace_dynamics.baselines.fertility import AsfrFertilityStep
from populace_dynamics.cola_track_a.adapters import (
    adopt_marital_state,
    widowhood_marital_step,
)
from populace_dynamics.cola_track_a.opening import MARITAL_COLUMNS
from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.engine.loop import (
    MaritalStepResult,
    PeriodContext,
    PeriodModules,
)
from populace_dynamics.engine.steps import advance_age
from populace_dynamics.open_population.conventions import (
    OUT_OF_DOMAIN_COLUMNS,
    PARITY_COLUMN,
    SECOND_PARENT_COLUMN,
    SECOND_PARENT_UNLINKED_COLUMN,
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.errors import AccountingIdentityError
from populace_dynamics.open_population.exits import no_marital_transitions
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.live_fertility import (
    BirthDecadeRule,
    BirthYearMissing,
    LaterGenerationUndefined,
    LiveRosterFertility,
)
from populace_dynamics.open_population.marital_merge import (
    MARITAL_STATE_COLUMNS,
    MaritalColumnUnknown,
    MaritalStateIncomplete,
    settle_marital_state,
)
from populace_dynamics.open_population.newborn import (
    DECEASED_PARENT_COLUMN,
    UNLINKED_PARTNER_DIED,
    UNLINKED_PARTNER_OUTSIDE_ROSTER,
    NewbornPacketStep,
    SexRatioPin,
    append_newborn_packet,
)
from populace_dynamics.open_population.relational import ExitAwareMaritalStep

START = 2024
HE, SHE = 1, 2
MARKER = OUT_OF_DOMAIN_COLUMNS["fertility"]
DECADES = tuple(range(1960, 2100, 10))
STEPS = ("live", "packet", "asfr")


def _source():
    return ConventionSource("invented birth case", ConventionStatus.INVENTED)


def _pin(share=1e-12):
    """Every child is a girl unless a case says otherwise."""
    return SexRatioPin(share, _source())


BOYS = 1 - 1e-12


def _people(rows):
    """INVENTED people of START: (id, sex, age, spouse)."""
    ids, sexes, ages, spouses = zip(*rows, strict=True)
    size = len(rows)
    return pd.DataFrame(
        {
            "person_id": pd.array(ids, dtype="Int64"),
            "year": START,
            "age": list(ages),
            "birth_year": pd.array([START - a for a in ages], dtype="Int64"),
            "sex": list(sexes),
            "weight": 1.0,
            PARITY_COLUMN: pd.array(
                [0 if s == "female" else pd.NA for s in sexes], dtype="Int64"
            ),
            "marital_status": [
                "never_married" if pd.isna(s) else "married" for s in spouses
            ],
            "spouse_person_id": pd.array(spouses, dtype="Int64"),
            "widowhood_year": pd.array([pd.NA] * size, dtype="Int64"),
            "late_spouse_person_id": pd.array([pd.NA] * size, dtype="Int64"),
            "widowed_in_projection": False,
        }
    )


def _couple():
    return _people([(HE, "male", 40, SHE), (SHE, "female", 30, HE)])


def _table(ages):
    """A fitted table: ``ages`` gives the chance at the age reached."""
    return {
        (age, parity, decade): ages.get(age, 0.0)
        for age in range(15, 50)
        for parity in range(4)
        for decade in DECADES
    }


def _live(ages, *, share=1e-12, log=None):
    return LiveRosterFertility(
        SimpleNamespace(fertility=_table(ages)),
        BirthDecadeRule("refuse", _source()),
        partial(append_newborn_packet, sex_ratio=_pin(share)),
        entry_year_log=log,
    )


def _unchanged(frame, *args):
    return frame


def _run(
    people,
    end,
    fertility,
    *,
    deaths=None,
    moves=None,
    births=None,
    marriages=True,
    **kwargs,
):
    """``deaths`` and ``moves`` give each person's year of exit."""
    deaths, moves = deaths or {}, moves or {}

    def mortality(frame, context, rng):
        dead = [deaths.get(p) == context.year for p in frame["person_id"]]
        return frame.loc[~np.array(dead, dtype=bool)].copy()

    def hazard(frame, context):
        return np.array(
            [
                float(moves.get(person) == context.year)
                for person in frame["person_id"]
            ]
        )

    def marital(frame, context, rng):
        result = widowhood_marital_step(
            frame, context, rng, roster_ids=frozenset(people["person_id"])
        )
        mothers = (births or {}).get(context.year, [])
        packet = pd.DataFrame(
            {
                "parent_person_id": pd.array(mothers, dtype="Int64"),
                "birth_year": pd.array(
                    [context.year] * len(mothers), dtype="Int64"
                ),
                "birth_order": pd.array([1] * len(mothers), dtype="Int64"),
            }
        )
        return replace(result, births=packet)

    return run_gate(
        people,
        PeriodModules(
            mortality=mortality,
            aging=advance_age,
            marital_core=(
                ExitAwareMaritalStep(marital)
                if marriages
                else no_marital_transitions
            ),
            fertility=fertility,
            disability=_unchanged,
            earnings=_unchanged,
            claiming=_unchanged,
            household_composition=_unchanged,
        ),
        GateRunRequest(end),
        emigration_hazard=hazard if moves else None,
        reserved_real_ids=(),
        **kwargs,
    )


def _frames(run):
    slices = run.projection.slices
    return {int(f["year"].iloc[0]): f for f in slices if len(f)}


def _row(frame, person):
    return frame.set_index("person_id").loc[person]


def _birth_years(run):
    return [
        event.year
        for event in run.events
        if event.kind is PopulationEventKind.BIRTH
    ]


def _step(name, *, born=True, share=1e-12):
    """One of the three steps; ``born`` gives her a child at 31."""
    if name == "live":
        return _live({31: 1.0} if born else {}, share=share)
    if name == "packet":
        return NewbornPacketStep(_pin(share))
    return AsfrFertilityStep(
        asfr=lambda year: {31: 1.0 if born else 0.0}, rates_by="age_reached"
    )


# ---------------------------------------------------------------------------
# 1 to 4: a couple, and he dies or leaves in 2025
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("name", STEPS)
def test_a_widow_stays_widowed(name):
    run = _run(_couple(), 2028, _step(name, born=False), deaths={HE: 2025})
    frames = _frames(run)
    for year in range(2025, 2029):
        row = _row(frames[year], SHE)
        assert row["marital_status"] == "widowed", year
        assert row["widowhood_year"] == 2025, year
        assert row["late_spouse_person_id"] == HE
        assert pd.isna(row["spouse_person_id"])
        assert row["widowed_in_projection"]
    assert frames[2028]["widowhood_year"].dtype == pd.Int64Dtype()


@pytest.mark.parametrize("name", STEPS)
def test_a_widow_with_a_child_that_year_stays_widowed(name):
    run = _run(
        _couple(),
        2028,
        _step(name),
        deaths={HE: 2025},
        births={2025: [SHE]},
    )
    for year in range(2025, 2029):
        frame = _frames(run)[year]
        assert _row(frame, SHE)["marital_status"] == "widowed"
        assert _row(frame, SHE)["widowhood_year"] == 2025
        assert len(frame) == 2
    assert _birth_years(run) == [2025]


@pytest.mark.parametrize("name", ["live", "packet"])
def test_the_child_of_a_father_who_died_that_year_can_find_him(name):
    run = _run(
        _couple(),
        2027,
        _step(name),
        deaths={HE: 2025},
        births={2025: [SHE]},
    )
    for year in (2025, 2027):
        child = _frames(run)[year].iloc[-1]
        assert child["birth_year"] == 2025
        assert child[SECOND_PARENT_UNLINKED_COLUMN] == UNLINKED_PARTNER_DIED
        assert child[DECEASED_PARENT_COLUMN] == HE
        assert pd.isna(child[SECOND_PARENT_COLUMN])
    assert _frames(run)[2027][DECEASED_PARENT_COLUMN].dtype == pd.Int64Dtype()


@pytest.mark.parametrize("name", ["live", "packet"])
def test_a_father_who_left_is_outside_the_roster_and_she_is_not_widowed(name):
    run = _run(
        _couple(),
        2027,
        _step(name),
        moves={HE: 2025},
        births={2025: [SHE]},
    )
    frame = _frames(run)[2027]
    assert _row(frame, SHE)["marital_status"] == "married"
    assert pd.isna(_row(frame, SHE)["widowhood_year"])
    child = frame.iloc[-1]
    assert child[SECOND_PARENT_UNLINKED_COLUMN] == (
        UNLINKED_PARTNER_OUTSIDE_ROSTER
    )
    assert pd.isna(child[DECEASED_PARENT_COLUMN])


# ---------------------------------------------------------------------------
# 5 to 7: a girl born in the run
# ---------------------------------------------------------------------------
def _woman_of_24():
    return _people([(1, "female", 24, pd.NA)])


@pytest.mark.parametrize("end", [2040, 2100])
def test_a_run_stops_when_a_girl_born_in_it_would_turn_15(end):
    log = {}
    with pytest.raises(
        LaterGenerationUndefined,
        match=f"LATER_GENERATION_UNDEFINED.*2025.*2040.*{end}",
    ):
        _run(_woman_of_24(), end, _live({25: 1.0}, log=log))
    # It stops in the year of the birth, not when the girl turns 15.
    assert max(log) == 2025


def test_a_run_that_ends_before_she_turns_15_goes_through():
    run = _run(_woman_of_24(), 2039, _live({25: 1.0}))
    assert _birth_years(run) == [2025]


def test_a_boy_stops_nothing():
    run = _run(_woman_of_24(), 2041, _live({25: 1.0}, share=BOYS))
    assert _birth_years(run) == [2025]


@pytest.mark.parametrize(
    "age,stops", [(13, False), (14, True), (48, True), (49, False)]
)
def test_a_marked_woman_of_fertile_age_stops_the_run(age, stops):
    people = _people([(1, "female", age, pd.NA)])
    people[MARKER] = True
    if stops:
        with pytest.raises(LaterGenerationUndefined, match=str(START - age)):
            _run(people, 2025, _live({}))
    else:
        _run(people, 2025, _live({}))


@pytest.mark.parametrize("age", [5, 14, 30, 70])
@pytest.mark.parametrize("born", [pd.NA, np.nan, 2010.5, "2010", True])
def test_a_marked_woman_without_a_whole_birth_year_stops_the_run(age, born):
    """At 14 in 2024 she'd be asked in 2025, with a certain birth at 15."""
    people = _people([(1, "female", age, pd.NA), (2, "female", age, pd.NA)])
    people[MARKER] = True
    people["birth_year"] = pd.Series([born, START - 70], dtype=object)
    with pytest.raises(BirthYearMissing, match="BIRTH_YEAR_MISSING: 1 women"):
        _run(people, 2025, _live({15: 1.0}))


def test_the_refusal_counts_each_marked_woman_without_a_birth_year():
    people = _people(
        [
            (1, "female", 14, pd.NA),
            (2, "female", 14, pd.NA),
            (3, "male", 14, pd.NA),
            (4, "female", 9, pd.NA),
            (5, "female", 60, pd.NA),
        ]
    )
    people["birth_year"] = pd.array(
        [pd.NA, pd.NA, pd.NA, 2015, 1964], dtype="Int64"
    )
    people[MARKER] = [True] * 5
    context = PeriodContext(1, START + 1, 0, {})
    with pytest.raises(BirthYearMissing, match=": 2 women") as caught:
        _live({}).generate_events(people, context)
    assert "14" not in str(caught.value)
    with pytest.raises(BirthYearMissing, match=": 4 women"):
        _live({}).generate_events(people.drop(columns="birth_year"), context)
    # A marked man or boy is never asked, so his birth year is no matter.
    _live({}).generate_events(people[people["person_id"] > 2], context)


@pytest.mark.parametrize("dtype", ["int64", "float64", "Int64", "object"])
def test_a_marked_girl_with_her_birth_year_goes_through(dtype):
    people = _people([(1, "female", 13, pd.NA)])
    people[MARKER] = True
    people["birth_year"] = people["birth_year"].astype(dtype)
    assert _birth_years(_run(people, 2025, _live({15: 1.0}))) == []


# ---------------------------------------------------------------------------
# 8: the years of arrival and of leaving
# ---------------------------------------------------------------------------
def _crowd(first, size, age, year):
    people = _people([(first + i, "female", age, pd.NA) for i in range(size)])
    people["birth_year"] = pd.array([year - age] * size, dtype="Int64")
    return people.assign(year=year)


def test_the_log_counts_the_women_who_arrive():
    log = {}
    entrants = _crowd(10_000, 1_000, 28, 2025)
    run = _run(
        _people([(1, "male", 40, pd.NA)]),
        2026,
        _live({29: 0.1}, share=BOYS, log=log),
        scheduled_entries={2026: entrants},
    )
    assert log[2026]["arrived_women"] == 1_000
    assert log[2026]["arrived_expected_births"] == pytest.approx(100)
    assert log[2025]["arrived_women"] == 0
    assert abs(len(_birth_years(run)) - 100) <= 50


def test_an_arrival_counts_in_her_first_year_only():
    log = {}
    _run(
        _people([(1, "male", 40, pd.NA)]),
        2027,
        _live({29: 0.1, 30: 0.1}, share=BOYS, log=log),
        scheduled_entries={2026: _crowd(10_000, 10, 28, 2025)},
    )
    assert log[2026]["arrived_women"] == 10
    assert log[2027]["arrived_women"] == 0
    assert log[2027]["arrived_births_too_many"] == 0


def test_the_log_shows_both_ends_of_a_stay():
    log = {}
    leavers = _crowd(1, 1_000, 28, START)
    entrants = _crowd(10_000, 1_000, 29, 2025)
    # Both are 30 in 2026, and the chance at 30 is a half.
    people = leavers.assign(birth_year=pd.array([1996] * 1_000, dtype="Int64"))
    entrants["birth_year"] = pd.array([1996] * 1_000, dtype="Int64")
    step = _live({30: 0.5}, share=BOYS, log=log)
    run = _run(
        people,
        2026,
        step,
        moves={person: 2026 for person in people["person_id"]},
        scheduled_entries={2026: entrants},
    )
    step.log_leavers(run.projection.slices, run.events)
    assert log[2026] == pytest.approx(
        {
            "arrived_women": 1_000,
            "arrived_expected_births": 500,
            "arrived_births_too_many": 250,
            "left_women": 1_000,
            "left_births_missing": 250,
        }
    )


def test_a_leaver_whom_nobody_can_find_is_refused():
    entrants = _crowd(10_000, 2, 29, 2025)
    log = {}
    step = _live({}, log=log)
    run = _run(
        _woman_of_24(),
        2026,
        step,
        moves={10_000: 2026},
        scheduled_entries={2026: entrants},
    )
    with pytest.raises(ValueError, match="1 people who left in 2026"):
        step.log_leavers(run.projection.slices, run.events)
    step.log_leavers(
        run.projection.slices,
        run.events,
        scheduled_entries={2026: entrants},
    )
    assert log[2026]["left_women"] == 1


def test_the_log_has_the_runs_years_and_no_other():
    log = {}
    step = _live({}, log=log)
    people = _people([(1, "female", 24, pd.NA), (2, "male", 50, pd.NA)])
    run = _run(people, 2026, step, moves={1: 2026})
    step.log_leavers(run.projection.slices, run.events)
    assert sorted(log) == [2025, 2026]
    assert log[2026]["left_women"] == 1


def test_the_log_shows_no_leavers_after_an_empty_roster():
    """The one woman leaves in 2025, and one of weight 20 arrives in 2026."""
    log = {}
    step = _live({29: 0.1}, share=BOYS, log=log)
    entrant = _crowd(10_000, 1, 28, 2025).assign(weight=20.0)
    run = _run(
        _people([(1, "female", 28, pd.NA)]),
        2027,
        step,
        moves={1: 2025},
        scheduled_entries={2026: entrant},
    )
    assert [len(f) for f in run.projection.slices[:2]] == [1, 0]
    step.log_leavers(run.projection.slices, run.events)
    assert sorted(log) == [2025, 2026, 2027]
    assert (log[2025]["left_women"], log[2025]["left_births_missing"]) == (
        1,
        pytest.approx(0.05),
    )
    assert log[2026] == pytest.approx(
        {
            "arrived_women": 20,
            "arrived_expected_births": 2,
            "arrived_births_too_many": 1,
            "left_women": 0,
            "left_births_missing": 0,
        }
    )
    assert log[2027]["left_women"] == log[2027]["left_births_missing"] == 0


@pytest.mark.parametrize("age,stops", [(13, False), (14, True), (49, False)])
def test_the_log_refuses_a_marked_woman_who_left_at_fertile_age(age, stops):
    """She leaves before the births of 2025, so the run never asks her."""
    people = _people([(1, "female", age, pd.NA), (2, "male", 50, pd.NA)])
    people[MARKER] = [True, False]
    log = {}
    step = _live({15: 1.0}, log=log)
    run = _run(people, 2025, step, moves={1: 2025})
    if stops:
        with pytest.raises(LaterGenerationUndefined, match="1 women.*2025"):
            step.log_leavers(run.projection.slices, run.events)
        return
    step.log_leavers(run.projection.slices, run.events)
    assert log[2025]["left_women"] == 0


def _numbers(rows, births, end, *, moves=None):
    """Return the numbers that the loop has given out by the last year.

    ``births`` gives the chance at the age reached. The children are boys.
    """
    seen = {}

    def materialize(updated, births, context, marital, rng):
        seen.update(context.person_ordinals)
        return append_newborn_packet(
            updated, births, context, marital, rng, sex_ratio=_pin(BOYS)
        )

    step = replace(_live(births, share=BOYS), materialize=materialize)
    run = _run(_people(rows), end, step, moves=moves)
    last = _frames(run)[end]
    mothers = last["parent_person_id"].astype("Int64")
    children = {
        int(mother): seen[int(child)]
        for child, mother in zip(last["person_id"], mothers, strict=True)
        if pd.notna(mother) and int(child) in seen
    }
    return children


def test_a_departure_alone_changes_no_newborns_number():
    """Woman 1 has her child in 2026. The man leaves in 2025 or stays."""
    rows = [(1, "female", 24, pd.NA), (2, "male", 50, pd.NA)]
    stays = _numbers(rows, {26: 1.0}, 2027)
    leaves = _numbers(rows, {26: 1.0}, 2027, moves={2: 2025})
    assert stays == leaves == {1: 2}


def test_a_birth_before_it_changes_a_newborns_number():
    """Woman 3 has a child in 2025, or she's past 49 and has none."""
    young = [(1, "female", 24, pd.NA), (3, "female", 32, pd.NA)]
    old = [(1, "female", 24, pd.NA), (3, "female", 60, pd.NA)]
    assert _numbers(young, {26: 1.0, 33: 1.0}, 2027) == {1: 3, 3: 2}
    assert _numbers(old, {26: 1.0, 33: 1.0}, 2027) == {1: 2}


def test_the_log_changes_no_birth():
    people = _crowd(1, 200, 24, START)
    with_log, without = (
        _run(people, 2027, _live({25: 0.4, 26: 0.4}, share=0.5, log=log))
        for log in ({}, None)
    )
    assert _birth_years(with_log)
    assert_frame_equal(with_log.projection.panel, without.projection.panel)


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------
@settings(max_examples=25, deadline=None, derandomize=True)
@given(
    exits=st.lists(
        st.tuples(
            st.none() | st.integers(2025, 2029),
            st.none() | st.integers(2025, 2029),
        ),
        min_size=1,
        max_size=6,
    )
)
def test_the_survivors_state_follows_from_the_deaths_alone(exits):
    """Work out each state from the ledger, without the marital step."""
    rows, deaths = [], {}
    for index, pair in enumerate(exits):
        first, second = 2 * index + 1, 2 * index + 2
        rows += [(first, "male", 50, second), (second, "female", 50, first)]
        for person, year in zip((first, second), pair, strict=True):
            if year is not None:
                deaths[person] = year
    run = _run(_people(rows), 2030, _live({}), deaths=deaths)
    died = {
        event.person_id: event.year
        for event in run.events
        if event.kind is PopulationEventKind.DEATH
    }
    assert died == deaths
    partner = {person: spouse for person, _, _, spouse in rows}
    for year, frame in _frames(run).items():
        for _, row in frame.iterrows():
            lost = died.get(partner[row["person_id"]], 9999)
            if lost <= year:
                assert row["marital_status"] == "widowed"
                assert row["widowhood_year"] == lost
                assert (
                    row["late_spouse_person_id"] == partner[row["person_id"]]
                )
            else:
                assert row["marital_status"] == "married"
                assert pd.isna(row["widowhood_year"])


def _context(year=2025):
    return PeriodContext(period_index=1, year=year, draw_index=0, metadata={})


def _widowed(frame):
    """The marital result of 2025, in which HE has died."""
    alive = frame.loc[frame["person_id"] != HE].assign(year=2025)
    return alive, widowhood_marital_step(
        alive, _context(), None, roster_ids=frozenset(frame["person_id"])
    )


def test_the_merge_touches_only_marital_columns_and_twice_is_once():
    people = _people(
        [
            (7, "female", 30, pd.NA),
            (HE, "male", 40, SHE),
            (SHE, "female", 30, HE),
            (2**53 + 1, "male", 33, pd.NA),
        ]
    )
    people.index = [4, 4, 9, 1]
    alive, result = _widowed(people)
    shuffled = replace(result, sim_years=result.sim_years.iloc[::-1])
    before = alive.copy()
    once = settle_marital_state(alive, _context(), shuffled)
    assert_frame_equal(alive, before)
    others = [name for name in alive if name not in MARITAL_COLUMNS]
    assert_frame_equal(once[others], alive[others])
    assert once.dtypes.equals(alive.dtypes)
    assert _row(once, SHE)["marital_status"] == "widowed"
    twice = settle_marital_state(once, _context(), shuffled)
    assert_frame_equal(once, twice)


def test_a_large_id_survives_beside_a_missing_one():
    people = _couple()
    people["spouse_person_id"] = pd.array([2**53 + 1, pd.NA], dtype="Int64")
    people = people.assign(year=2025)
    state = people[["person_id", "year", "spouse_person_id"]].iloc[::-1]
    result = MaritalStepResult(sim_years=state, births=pd.DataFrame())
    settled = settle_marital_state(people, _context(), result)
    assert int(settled["spouse_person_id"].iloc[0]) == 2**53 + 1


def test_the_adapter_and_the_live_step_give_the_same_frames():
    people = _people(
        [
            (1, "male", 50, 2),
            (2, "female", 50, 1),
            (3, "male", 45, 4),
            (4, "female", 30, 3),
        ]
    )
    deaths = {1: 2025, 4: 2027}
    adopted, live = (
        _run(people, 2029, step, deaths=deaths).projection.panel
        for step in (adopt_marital_state, _live({}))
    )
    assert_frame_equal(adopted, live)


def test_a_marital_result_without_a_change_moves_no_birth():
    people = _crowd(1, 200, 24, START)
    chances = {25: 0.4, 26: 0.4}
    # Only the reason for a missing second parent needs a marital result.
    with_state, without = (
        _run(
            people, 2027, _live(chances, share=0.5), marriages=marriages
        ).projection.panel.drop(columns=SECOND_PARENT_UNLINKED_COLUMN)
        for marriages in (True, False)
    )
    assert with_state["parent_person_id"].notna().any()
    assert_frame_equal(with_state, without)


# ---------------------------------------------------------------------------
# What the merge refuses
# ---------------------------------------------------------------------------
def _refused(state, frame=None, match=None, error=MaritalStateIncomplete):
    frame = _couple().assign(year=2025) if frame is None else frame
    with pytest.raises(error, match=match):
        settle_marital_state(
            frame,
            _context(),
            MaritalStepResult(sim_years=state, births=pd.DataFrame()),
        )


def _state():
    return _couple().assign(year=2025)[["person_id", "year", *MARITAL_COLUMNS]]


def test_the_merge_refuses_other_people():
    match = "MARITAL_STATE_INCOMPLETE"
    state = _state()
    _refused(state.iloc[:1], match=match)
    _refused(state.assign(person_id=[1, 3]), match=match)
    _refused(pd.concat([state, state.iloc[:1]]), match=match)
    _refused(state.assign(year=2024), match=match)
    _refused(state.drop(columns="year"), match=match)
    _refused(state.drop(columns="person_id"), match=match)
    _refused(None, match=match)


def test_only_the_rows_of_the_year_count():
    state = pd.concat(
        [_state().assign(year=2024, marital_status="divorced"), _state()]
    )
    frame = _couple().assign(year=2025)
    settled = settle_marital_state(
        frame,
        _context(),
        MaritalStepResult(sim_years=state, births=pd.DataFrame()),
    )
    assert_frame_equal(settled, frame)


def test_the_merge_refuses_what_the_frame_would_forget():
    match = "MARITAL_COLUMN_UNKNOWN"
    unknown = partial(_refused, error=MaritalColumnUnknown)
    unknown(_state().assign(marriage_order=1), match=f"{match}.*order")
    unknown(_state().assign(invented=1), match=f"{match}.*invented")
    unknown(_state().assign(weight=2.0), match=f"{match}.*weight")
    narrow = _couple().assign(year=2025)
    narrow["marital_status"] = narrow["marital_status"].astype("category")
    unknown(
        _state().assign(marital_status="widowed"), narrow, "marital_status"
    )


def test_an_empty_result_leaves_the_frame_alone():
    frame = _couple()
    result = no_marital_transitions(frame, _context(), None)
    assert settle_marital_state(frame, _context(), result) is frame


def test_track_as_marital_columns_are_all_known():
    assert set(MARITAL_COLUMNS) <= set(MARITAL_STATE_COLUMNS)


def test_a_materializer_cannot_link_the_dead_as_a_rounded_id():
    def rounded(frame, births, context, marital, rng):
        out = append_newborn_packet(
            frame, births, context, marital, rng, sex_ratio=_pin()
        )
        out[DECEASED_PARENT_COLUMN] = pd.Series(
            [np.nan] * (len(out) - 1) + [1.5], index=out.index
        )
        return out

    step = replace(_live({31: 1.0}), materialize=rounded)
    with pytest.raises(AccountingIdentityError, match=DECEASED_PARENT_COLUMN):
        _run(_couple(), 2025, step)
