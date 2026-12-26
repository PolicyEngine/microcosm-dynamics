"""Arrivals: their families, their first year, and a run's sources.

INVENTED people and chances only.  Every hand case fixes deaths,
departures and arrivals, so each expected number can be read off the case.
"""

from __future__ import annotations

from dataclasses import replace
from functools import partial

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
from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_IMMIGRANT,
    EntrantSchedule,
)
from populace_dynamics.engine.loop import (
    PeriodContext,
    PeriodModules,
    SyntheticPersonIdAllocator,
)
from populace_dynamics.engine.steps import advance_age
from populace_dynamics.open_population.conventions import (
    ComponentControls,
    ControlDirection,
    ControlUniverse,
    ConventionSource,
    ConventionStatus,
    ExitTimingConvention,
)
from populace_dynamics.open_population.errors import OpenPopulationError
from populace_dynamics.open_population.events import EventLedger
from populace_dynamics.open_population.exit_law import (
    AlignedExitLaw,
    ExitCategoryRule,
    ExitLawShape,
    ExitUnitRule,
)
from populace_dynamics.open_population.exits import no_marital_transitions
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.harness import (
    ProductionRequest,
    _project,
    run_production,
)
from populace_dynamics.open_population.inflow_controls import (
    TimingBridge,
    inflow_schedule_builder,
)
from populace_dynamics.open_population.relational import (
    ExitAwareMaritalStep,
    RecordedDeathMaritalStep,
    settle_arrivals,
)
from populace_dynamics.open_population.schedule import (
    prepare_scheduled_entries,
)

START = 2024


def _people(rows, year=START):
    """INVENTED people of ``year``: (id, spouse), men on odd ids."""
    size = len(rows)
    return pd.DataFrame(
        {
            "person_id": pd.array([i for i, _ in rows], dtype="Int64"),
            "year": year,
            "age": 40,
            "birth_year": pd.array([year - 40] * size, dtype="Int64"),
            "sex": ["male" if i % 2 else "female" for i, _ in rows],
            "weight": 1.0,
            "marital_status": [
                "never_married" if pd.isna(s) else "married" for _, s in rows
            ],
            "spouse_person_id": pd.array([s for _, s in rows], dtype="Int64"),
            "widowhood_year": pd.array([pd.NA] * size, dtype="Int64"),
            "late_spouse_person_id": pd.array([pd.NA] * size, dtype="Int64"),
            "widowed_in_projection": False,
        }
    )


def _unchanged(frame, *args):
    return frame


def _modules(marital, *, deaths=None, fertility=adopt_marital_state):
    deaths = deaths or {}

    def mortality(frame, context, rng):
        dead = [deaths.get(p) == context.year for p in frame["person_id"]]
        return frame.loc[~np.array(dead, dtype=bool)].copy()

    return PeriodModules(
        mortality=mortality,
        aging=advance_age,
        marital_core=marital,
        fertility=fertility,
        disability=_unchanged,
        earnings=_unchanged,
        claiming=_unchanged,
        household_composition=_unchanged,
    )


def _hazard(moves):
    def hazard(frame, context):
        return np.array(
            [float(moves.get(p) == context.year) for p in frame["person_id"]]
        )

    return hazard


def _run(people, end, marital, *, moves=None, deaths=None, **kwargs):
    fertility = kwargs.pop("fertility", adopt_marital_state)
    kwargs.setdefault("reserved_real_ids", ())
    return run_gate(
        people,
        _modules(marital, deaths=deaths, fertility=fertility),
        GateRunRequest(end),
        emigration_hazard=_hazard(moves) if moves else None,
        **kwargs,
    )


def _frames(run):
    slices = run.projection.slices
    return {int(f["year"].iloc[0]): f for f in slices if len(f)}


def _row(frame, person):
    return frame.set_index("person_id").loc[person]


STEPS = {
    "recorded": RecordedDeathMaritalStep(),
    "exit aware": ExitAwareMaritalStep(RecordedDeathMaritalStep()),
}


# ---------------------------------------------------------------------------
# Widowed by a recorded death
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("step", STEPS.values(), ids=STEPS)
def test_an_arriving_wife_is_widowed_once(step):
    run = _run(
        _people([(1, pd.NA)]),
        2028,
        step,
        deaths={11: 2027},
        scheduled_entries={2026: _people([(11, 12), (12, 11)], 2025)},
    )
    frames = _frames(run)
    assert _row(frames[2026], 12)["marital_status"] == "married"
    for year in (2027, 2028):
        row = _row(frames[year], 12)
        assert row["marital_status"] == "widowed"
        assert row["widowhood_year"] == 2027
        assert row["late_spouse_person_id"] == 11
        assert pd.isna(row["spouse_person_id"])
        assert row["widowed_in_projection"]


@pytest.mark.parametrize("step", STEPS.values(), ids=STEPS)
def test_a_wife_who_is_still_to_come_widows_nobody(step):
    run = _run(
        _people([(1, 12)]),
        2028,
        step,
        scheduled_entries={2027: _people([(12, 1)], 2026)},
    )
    for frame in list(_frames(run).values())[1:]:
        assert _row(frame, 1)["marital_status"] == "married"
        assert _row(frame, 1)["spouse_person_id"] == 12


YEARS = st.none() | st.integers(2025, 2029)


@settings(max_examples=40, deadline=None)
@given(
    couples=st.lists(
        st.tuples(st.booleans(), YEARS, YEARS), min_size=1, max_size=5
    ),
    mover=st.booleans(),
)
def test_every_survivor_is_widowed_in_the_year_of_the_death(couples, mover):
    """Couples of residents and arrivals; one more husband may leave."""
    residents, arrivals, deaths = [(1, pd.NA)], [], {}
    pairs = []
    for i, (arrives, his, hers) in enumerate(couples):
        he, she = 11 + 2 * i, 12 + 2 * i
        (arrivals if arrives else residents).extend([(he, she), (she, he)])
        first = 2026 if arrives else 2025
        his, hers = (y if y and y >= first else None for y in (his, hers))
        deaths.update({p: y for p, y in ((he, his), (she, hers)) if y})
        pairs += [(he, his, hers), (she, hers, his)]
    residents += [(101, 102), (102, 101)]
    frames = _frames(
        _run(
            _people(residents),
            2029,
            STEPS["exit aware"],
            deaths=deaths,
            moves={101: 2026} if mover else {999: 2026},
            scheduled_entries=(
                {2026: _people(arrivals, 2025)} if arrivals else None
            ),
        )
    )
    for person, own, spouse in pairs:
        for year, frame in frames.items():
            if person not in set(frame["person_id"]):
                continue
            row = _row(frame, person)
            # A couple that dies in one year leaves nobody to be widowed.
            widowed = spouse is not None and spouse <= year
            assert own is None or own > year
            assert row["marital_status"] == (
                "widowed" if widowed else "married"
            )
            assert row["widowhood_year"] == spouse if widowed else True
    assert _row(frames[2029], 102)["marital_status"] == "married"


@settings(max_examples=30, deadline=None)
@given(st.lists(st.tuples(YEARS, YEARS), min_size=1, max_size=5))
def test_a_closed_roster_gets_track_as_frames(exits):
    rows, deaths = [], {}
    for i, years in enumerate(exits):
        pair = (2 * i + 1, 2 * i + 2)
        rows += [pair, pair[::-1]]
        deaths.update({p: y for p, y in zip(pair, years, strict=True) if y})
    # Someone's spouse was never on the roster.
    people = _people([*rows, (99, 1000)])
    old = partial(
        widowhood_marital_step, roster_ids=frozenset(people["person_id"])
    )
    runs = [
        _run(people, 2029, step, deaths=deaths)
        for step in (old, RecordedDeathMaritalStep())
    ]
    for before, after in zip(
        *(run.projection.slices for run in runs), strict=True
    ):
        assert_frame_equal(before, after)


# ---------------------------------------------------------------------------
# Somebody arrives whose spouse is no longer there
# ---------------------------------------------------------------------------
#: The resident's and the newcomer's number: a wife arrives, or a husband.
SEXES = {"wife arrives": (1, 12), "husband arrives": (2, 11)}


def _arrives_alone(sexes, step="exit aware", *, spouse=None, **kwargs):
    """A resident's spouse arrives in 2027, with a weight of 2.5."""
    resident, newcomer = sexes
    entry = _people([(newcomer, spouse or resident)], 2026)
    # A plain NumPy number, as a schedule may have it, reads the same.
    entry["person_id"] = entry["person_id"].astype("int64")
    run = _run(
        _people([(resident, newcomer), (3, pd.NA)]),
        2029,
        STEPS[step],
        scheduled_entries={2027: entry.assign(weight=2.5)},
        **kwargs,
    )
    return run, {
        year: _row(frame, newcomer)
        for year, frame in _frames(run).items()
        if year >= 2027
    }


def _log(run):
    return [
        (line.person_id, line.year, line.outcome, line.weight)
        for line in run.arrivals_without_spouse
    ]


@pytest.mark.parametrize("sexes", SEXES.values(), ids=SEXES)
@pytest.mark.parametrize("step", STEPS)
@pytest.mark.parametrize("death", [2025, 2026, 2027, 2028])
def test_a_newcomer_is_widowed_in_the_year_of_the_death(sexes, step, death):
    resident, newcomer = sexes
    run, rows = _arrives_alone(sexes, step, deaths={resident: death})
    for year, row in rows.items():
        if year < death:
            assert row["marital_status"] == "married"
            assert row["spouse_person_id"] == resident
            assert pd.isna(row["widowhood_year"])
            continue
        assert row["marital_status"] == "widowed"
        assert row["widowhood_year"] == death
        assert row["late_spouse_person_id"] == resident
        assert pd.isna(row["spouse_person_id"])
        assert row["widowed_in_projection"]
    # Only a death before the arrival needs the log.
    before = [(newcomer, 2027, "widowed", 2.5)] if death < 2027 else []
    assert _log(run) == before


@pytest.mark.parametrize("sexes", SEXES.values(), ids=SEXES)
@pytest.mark.parametrize("departure", [2025, 2026, 2027, 2028])
def test_a_newcomers_spouse_who_left_is_abroad(sexes, departure):
    resident, newcomer = sexes
    run, rows = _arrives_alone(sexes, moves={resident: departure})
    for year, row in rows.items():
        assert row["marital_status"] == "married"
        assert pd.isna(row["widowhood_year"])
        assert pd.isna(row["late_spouse_person_id"])
        assert not row["widowed_in_projection"]
        if year < departure:
            assert row["spouse_person_id"] == resident
            continue
        assert pd.isna(row["spouse_person_id"])
        assert row["spouse_abroad_person_id"] == resident
        assert row["spouse_abroad_year"] == departure
    before = [(newcomer, 2027, "spouse_abroad", 2.5)]
    assert _log(run) == (before if departure < 2027 else [])


@pytest.mark.parametrize("sexes", SEXES.values(), ids=SEXES)
@pytest.mark.parametrize("step", STEPS)
def test_a_newcomers_spouse_who_was_never_there_stops_the_run(sexes, step):
    # Number 99 is taken in the source file, but nobody in the run has it.
    with pytest.raises(
        OpenPopulationError,
        match=rf"ARRIVAL_SPOUSE_UNKNOWN.* \[{sexes[1]}\], who arrive in 2027",
    ):
        _arrives_alone(sexes, step, spouse=99, reserved_real_ids=(99,))


@pytest.mark.parametrize("first", [11, 12])
def test_couples_who_arrive_apart(first):
    """The other one is still to come, has died or has left."""
    second = 23 - first

    def run(**kwargs):
        return _run(
            _people([(1, pd.NA)]),
            2029,
            STEPS["exit aware"],
            scheduled_entries={
                2026: _people([(first, second)], 2025),
                2028: _people([(second, first)], 2027),
            },
            **kwargs,
        )

    together = run()
    assert _log(together) == []
    for year, frame in _frames(together).items():
        for person in {first, second} & set(frame["person_id"]):
            assert _row(frame, person)["marital_status"] == "married", year
            assert _row(frame, person)["spouse_person_id"] == 23 - person
    # Arrived in 2026, and died in that year or left in the next.
    died = run(deaths={first: 2026})
    row = _row(_frames(died)[2028], second)
    assert [row["marital_status"], row["widowhood_year"]] == ["widowed", 2026]
    left = run(moves={first: 2027})
    row = _row(_frames(left)[2028], second)
    assert [row["marital_status"], row["spouse_abroad_year"]] == [
        "married",
        2027,
    ]
    assert _log(died) == [(second, 2028, "widowed", 1)]
    assert _log(left) == [(second, 2028, "spouse_abroad", 1)]


def test_a_newcomer_who_dies_on_arrival_is_in_the_log():
    run = _run(
        _people([(1, 12), (3, pd.NA)]),
        2028,
        STEPS["recorded"],
        deaths={1: 2026, 12: 2027},
        scheduled_entries={2027: _people([(12, 1)], 2026)},
    )
    assert _log(run) == [(12, 2027, "widowed", 1)]
    assert 12 not in set(_frames(run)[2027]["person_id"])


def test_newcomers_without_a_spouse_or_a_link_stay_as_they_are():
    entry = _people([(11, pd.NA), (12, pd.NA), (13, 1)], 2026)
    # Married to nobody in the file, and divorced with an old link.
    entry["marital_status"] = ["married", "never_married", "divorced"]
    run = _run(
        _people([(1, pd.NA)]),
        2028,
        STEPS["exit aware"],
        deaths={1: 2026},
        scheduled_entries={2027: entry},
    )
    last = _frames(run)[2028]
    assert last["marital_status"].tolist() == entry["marital_status"].tolist()
    assert last["widowhood_year"].isna().all()
    assert _log(run) == []


def test_a_run_without_marriages_widows_no_newcomer_either():
    """There a resident whose spouse dies stays married too."""
    run = _run(
        _people([(1, 12), (3, 4), (4, 3)]),
        2028,
        no_marital_transitions,
        fertility=_unchanged,
        deaths={1: 2026, 3: 2026},
        scheduled_entries={2027: _people([(12, 1)], 2026)},
    )
    last = _frames(run)[2028]
    assert last["marital_status"].tolist() == ["married", "married"]
    assert _log(run) == []


@settings(max_examples=40, deadline=None)
@given(
    couples=st.lists(
        st.tuples(
            st.integers(2025, 2029),
            st.sampled_from(["stays", "dies", "leaves"]),
            st.integers(2025, 2029),
            st.booleans(),
        ),
        min_size=1,
        max_size=6,
    )
)
def test_each_newcomer_is_what_the_spouses_record_says(couples):
    """Everybody beside them, in any order of the arrival and the exit."""
    residents, cohorts, deaths, moves = [(1, pd.NA)], {}, {}, {999: 2025}
    want, log = [], []
    for i, (arrival, fate, exit_year, woman) in enumerate(couples):
        newcomer, spouse = 100 + 2 * i + (not woman), 10 + 2 * i + woman
        residents.append((spouse, newcomer))
        cohorts.setdefault(arrival, []).append((newcomer, spouse))
        {"dies": deaths, "leaves": moves, "stays": {}}[fate][
            spouse
        ] = exit_year
        want.append((newcomer, spouse, fate, exit_year))
        if fate != "stays" and exit_year < arrival:
            word = "widowed" if fate == "dies" else "spouse_abroad"
            log.append((arrival, newcomer, word))
    run = _run(
        _people(residents),
        2029,
        STEPS["exit aware"],
        deaths=deaths,
        moves=moves,
        scheduled_entries={
            year: _people(rows, year - 1) for year, rows in cohorts.items()
        },
    )
    for year, frame in _frames(run).items():
        here = set(frame["person_id"])
        for newcomer, spouse, fate, exit_year in want:
            if newcomer not in here:
                continue
            row = _row(frame, newcomer)
            gone = fate != "stays" and exit_year <= year
            dead = gone and fate == "dies"
            assert row["marital_status"] == ("widowed" if dead else "married")
            if dead:
                assert row["widowhood_year"] == exit_year
                assert row["late_spouse_person_id"] == spouse
            else:
                assert pd.isna(row["widowhood_year"])
            if gone:
                assert pd.isna(row["spouse_person_id"])
            else:
                assert row["spouse_person_id"] == spouse
            if gone and not dead:
                assert row["spouse_abroad_person_id"] == spouse
                assert row["spouse_abroad_year"] == exit_year
    lines = [
        (line.year, line.person_id, line.outcome)
        for line in run.arrivals_without_spouse
    ]
    assert lines == sorted(log)


# ---------------------------------------------------------------------------
# The marriage slot
# ---------------------------------------------------------------------------
def _old_step(people):
    return partial(
        widowhood_marital_step, roster_ids=frozenset(people["person_id"])
    )


@pytest.mark.parametrize("wrapped", [False, True])
def test_a_step_for_a_closed_roster_stops_beside_arrivals(wrapped):
    people = _people([(1, 2), (2, 1)])
    step = _old_step(people)
    step = ExitAwareMaritalStep(step) if wrapped else step
    entries = {2026: _people([(11, 12), (12, 11)], 2025)}
    with pytest.raises(
        OpenPopulationError, match="MARITAL_STEP_FOR_CLOSED_ROSTER"
    ):
        _run(people, 2027, step, scheduled_entries=entries)
    # Its caller may vouch for it, and without arrivals it's right.
    _run(
        people,
        2027,
        step,
        scheduled_entries=entries,
        marital_step_handles_arrivals=True,
    )
    _run(people, 2027, step)


def test_a_run_without_marriages_takes_arrivals():
    run = _run(
        _people([(1, pd.NA)]),
        2027,
        no_marital_transitions,
        fertility=_unchanged,
        scheduled_entries={2026: _people([(11, pd.NA)], 2025)},
    )
    assert len(run.projection.slices[-1]) == 2


def test_an_unbound_step_stops():
    with pytest.raises(OpenPopulationError, match="MARITAL_STEP_UNBOUND"):
        RecordedDeathMaritalStep()(_people([(1, 2)]), None, None)


def test_a_births_step_that_forgets_the_marriages_stops():
    people = _people([(1, 2), (2, 1)])
    for step in (_old_step(people), *STEPS.values()):
        with pytest.raises(
            OpenPopulationError,
            match="MARITAL_RESULT_LOST.*2026.*marital_status",
        ):
            _run(people, 2027, step, deaths={1: 2026}, fertility=_unchanged)
        _run(people, 2027, step, fertility=_unchanged)


def test_a_births_step_that_forgets_only_the_link_stops():
    def old_link(frame, context, marital, rng):
        out = adopt_marital_state(frame, context, marital, rng)
        return out.assign(spouse_person_id=frame["spouse_person_id"])

    people = _people([(1, 2), (2, 1)])
    with pytest.raises(
        OpenPopulationError, match="MARITAL_RESULT_LOST.*spouse_person_id"
    ):
        _run(
            people,
            2027,
            STEPS["recorded"],
            deaths={1: 2026},
            fertility=old_link,
        )


def test_a_step_from_an_earlier_run_reads_this_runs_deaths():
    earlier = ExitAwareMaritalStep(RecordedDeathMaritalStep(EventLedger()))
    run = _run(_people([(1, 2), (2, 1)]), 2027, earlier, deaths={1: 2026})
    assert _row(_frames(run)[2027], 2)["widowhood_year"] == 2026


# ---------------------------------------------------------------------------
# What a schedule does with its donors
# ---------------------------------------------------------------------------
def _source(status=ConventionStatus.INVENTED):
    return ConventionSource("invented arrivals", status)


def _donors(ages, first=1):
    size = len(ages)
    return pd.DataFrame(
        {
            "person_id": np.arange(first, first + size),
            "weight": 1.0,
            "entry_age": list(ages),
            "is_female": [i % 2 == 1 for i in range(size)],
            "source_year": 2013,
            "peinusyr": 1,
            "prcitshp": 4,
            "penatvty": 100,
            "foreign_born": True,
        }
    )


def _named(chance):
    return lambda donor, year: np.full(len(donor), float(chance))


def _schedule(
    donors,
    control,
    *,
    years=(2026,),
    share=0.0,
    exposure=1.0,
    risk=0.0,
    status=ConventionStatus.INVENTED,
    **kwargs,
):
    """``control`` in thousands for each year; nobody dies on the way."""
    source = _source(status)
    options = dict(
        bridge=TimingBridge(
            {"all": exposure}, ExitTimingConvention(share, source), source
        ),
        mortality_probability=_named(0),
        annual_exit_probability=risk if callable(risk) else _named(risk),
        control_provenance={},
        donor_provenance={},
        production=False,
        entry_age_as_of="december_31_before_arrival",
    )
    return inflow_schedule_builder(
        donors,
        ComponentControls(
            {(year, "all"): control for year in years},
            ControlDirection.INFLOW,
            ControlUniverse.RESIDENT_ROSTER,
            source,
        ),
        years,
        **(options | kwargs),
    )


def _built(build):
    return build(SyntheticPersonIdAllocator(1_000))


def _thousands(schedule, year=2026):
    return schedule.frames[year]["weight"].sum() / 1000


FAMILY = {
    "marital_status": ["married", "married", "never_married"],
    "spouse_person_id": pd.array([12, 11, pd.NA], dtype="Int64"),
    "partner_person_id": pd.array([pd.NA] * 3, dtype="Int64"),
    "parent_person_id": pd.array([pd.NA, pd.NA, 12], dtype="Int64"),
    "second_parent_person_id": pd.array([pd.NA, pd.NA, 11], dtype="Int64"),
    "household_id": [1, 1, 1],
    "parity": pd.array([pd.NA, 1, 0], dtype="Int64"),
}


@pytest.mark.parametrize("columns", [list(FAMILY), *([n] for n in FAMILY)])
def test_a_builder_names_the_family_columns_that_it_would_drop(columns):
    donors = _donors([40, 38, 9], first=11)
    _schedule(donors, 3)
    with pytest.raises(
        OpenPopulationError, match="DONOR_FAMILY_DROPPED"
    ) as refused:
        _schedule(donors.assign(**{n: FAMILY[n] for n in columns}), 3)
    assert all(name in str(refused.value) for name in columns)


def test_children_born_in_the_year_of_arrival_leave_the_control():
    # A survey of 2013 saw ages 0 and 5. On 31 December 2012 they were
    # -1 and 4.
    donors = _donors([-1, 4, *range(20, 28)])
    schedule = _built(_schedule(donors, 100))
    assert _thousands(schedule) == pytest.approx(90)
    assert 1 not in set(schedule.frames[2026]["donor_person_id"])
    record = schedule.provenance["timing_bridge"]
    assert record["infants_left_out_thousands"][2026] == pytest.approx(10)
    assert record["resident_control_thousands"] == {2026: {"all": 100}}


def test_infants_take_their_weight_out_of_the_control_not_their_number():
    # 2 of 10 by weight, 1 of 3 by number.
    donors = _donors([-1, 10, 40]).assign(weight=[2.0, 3.0, 5.0])
    schedule = _built(_schedule(donors, 200))
    assert _thousands(schedule) == pytest.approx(160)
    record = schedule.provenance["timing_bridge"]
    assert record["infants_left_out_thousands"][2026] == pytest.approx(40)


@pytest.mark.parametrize("ages", [[-1, -1], [-2, 30]])
def test_a_pool_without_anybody_who_can_enter_is_refused(ages):
    with pytest.raises(OpenPopulationError, match="INVALID_INFLOW_DONOR"):
        _schedule(_donors(ages), 100)


@pytest.mark.parametrize("date", ["at_arrival", None, "survey_date"])
def test_the_date_of_the_ages_has_to_be_stated(date):
    with pytest.raises(OpenPopulationError, match="ENTRY_AGE_DATE_UNSTATED"):
        _schedule(_donors([30]), 1, entry_age_as_of=date)


@settings(max_examples=40, deadline=None)
@given(
    pool=st.lists(
        st.tuples(st.integers(-1, 90), st.integers(1, 50)),
        min_size=1,
        max_size=8,
    ),
    control=st.integers(1, 5000),
)
def test_scheduled_people_and_infants_make_up_the_control(pool, control):
    donors = _donors([30, *(age for age, _ in pool)])
    donors["weight"] = [1.0, *(float(w) for _, w in pool)]
    schedule = _built(_schedule(donors, control))
    left_out = schedule.provenance["timing_bridge"][
        "infants_left_out_thousands"
    ][2026]
    assert _thousands(schedule) + left_out == pytest.approx(control)


# ---------------------------------------------------------------------------
# Leaving in the first year
# ---------------------------------------------------------------------------
def test_leavers_who_are_replaced_and_counted_are_refused():
    case = dict(share=1.0, exposure=0.0, risk=0.02)
    with pytest.raises(
        OpenPopulationError, match="NET_MIGRATION_OPEN.*all in 2026"
    ):
        _schedule(_donors([30]), 1000, **case)
    # The refused excess: 1,000 x 0.02 / 0.98.
    open_to_a_test = _built(
        _schedule(
            _donors([30]),
            1000,
            net_migration_open="accepted_for_a_test",
            **case,
        )
    )
    assert _thousands(open_to_a_test) - 1000 == pytest.approx(20.41, abs=0.005)


@pytest.mark.parametrize("exposure", [0.5, 0.999])
def test_a_control_counted_partly_on_arrival_is_refused_too(exposure):
    with pytest.raises(OpenPopulationError, match="NET_MIGRATION_OPEN"):
        _schedule(_donors([30]), 1000, share=0.5, exposure=exposure, risk=0.02)


def test_a_production_schedule_or_another_word_opens_nothing():
    case = dict(share=1.0, exposure=0.0, risk=0.02)
    for words in (
        dict(
            production=True,
            status=ConventionStatus.FROZEN,
            net_migration_open="accepted_for_a_test",
        ),
        dict(net_migration_open="yes"),
    ):
        with pytest.raises(OpenPopulationError, match="NET_MIGRATION_OPEN"):
            _schedule(_donors([30]), 1000, **case, **words)


@pytest.mark.parametrize(
    "case",
    [
        dict(share=1.0, exposure=1.0, risk=0.02),
        dict(share=0.0, exposure=0.0, risk=0.02),
    ],
)
def test_all_counted_on_arrival_or_nobody_leaving_is_no_refusal(case):
    assert _thousands(_built(_schedule(_donors([30]), 1000, **case))) == 1000
    refused = case | dict(share=1.0, exposure=0.0)
    # Without arrivals there is nobody to replace.
    assert not _built(_schedule(_donors([30]), 0, **refused)).frames


def _exit_law(outflow, share, *, years=(2025, 2026, 2027), status=None):
    """Everybody has the same shape of risk; ``outflow`` is in thousands."""
    source = _source(status or ConventionStatus.INVENTED)
    table = pd.DataFrame(
        {
            "age_lo": 0,
            "age_hi": 120,
            "sex": ["male", "female"] * 2,
            "foreign_born": [False, False, True, True],
            "years_since_entry_lo": [None, None, 0, 0],
            "years_since_entry_hi": [None, None, 99, 99],
            "probability": 0.25,
        }
    )
    return AlignedExitLaw(
        ExitLawShape(table, source),
        ComponentControls(
            {(year, "all"): outflow for year in years},
            ControlDirection.OUTFLOW,
            ControlUniverse.RESIDENT_ROSTER,
            source,
        ),
        ExitUnitRule(None, source),
        ExitCategoryRule.pooled(["all"], source),
        ExitTimingConvention(share, source),
    )


def _residents(size=20, weight=100.0, year=START):
    people = _people([(i, pd.NA) for i in range(1, size + 1)], year)
    return people.assign(weight=weight, foreign_born=False)


def _arrivals_run(build, hazard, end=2026, **kwargs):
    return run_gate(
        _residents(),
        _modules(no_marital_transitions, fertility=_unchanged),
        GateRunRequest(end),
        schedule_builder=build,
        emigration_hazard=hazard,
        reserved_real_ids=(),
        **kwargs,
    )


def _constant(chance):
    return lambda frame, context: np.full(len(frame), chance)


def test_a_run_that_applies_other_exits_than_its_schedule_stops():
    build = _schedule(
        _donors([30, 31]),
        1000,
        share=1.0,
        exposure=0.0,
        risk=0.10,
        net_migration_open="accepted_for_a_test",
    )
    assert _thousands(_built(build)) == pytest.approx(1111.11, abs=0.005)
    with pytest.raises(
        OpenPopulationError,
        match=r"ENTRY_YEAR_EXITS_DIFFER.*2026.* 0\.1,.* 0\.2$",
    ):
        _arrivals_run(build, _constant(0.20))
    _arrivals_run(build, _constant(0.10))
    # A law that never runs is a chance of zero.
    with pytest.raises(OpenPopulationError, match="ENTRY_YEAR_EXITS_DIFFER"):
        _arrivals_run(build, None)


def test_first_year_exits_may_differ_by_a_millionth_and_no_more():
    build = _schedule(_donors([30, 31]), 10, share=1.0, risk=0.10)
    _arrivals_run(build, _constant(0.10 + 0.9e-6))
    with pytest.raises(OpenPopulationError, match="ENTRY_YEAR_EXITS_DIFFER"):
        _arrivals_run(build, _constant(0.10 + 1.1e-6))


@pytest.mark.parametrize("share", [0.5, 1.0])
def test_a_schedule_sized_with_the_laws_annual_risk_goes_through(share):
    """The builder applies the share, so the law must not have done so."""
    law = _exit_law(0.6, share, years=(2025, 2026))
    donors = _donors([30, 31])
    seen = []

    def frame_of_2026(survivors, context):
        seen.append(law.annual_risk(survivors, context))
        return np.zeros(len(survivors))

    plain = _schedule(donors, 1, share=share)
    with pytest.raises(OpenPopulationError, match="ENTRY_YEAR_EXITS_DIFFER"):
        _arrivals_run(plain, law)
    # With everybody counted on arrival the weights don't hang on the risk.
    _arrivals_run(plain, frame_of_2026)
    settled = np.unique(seen[-1])
    assert len(settled) == 1

    def hazard(survivors, context):
        # Only 2026 is the law's: nobody left before the risk was read.
        if context.year == 2025:
            return np.zeros(len(survivors))
        return law(survivors, context)

    run = _arrivals_run(
        _schedule(donors, 1, share=share, risk=settled[0]), hazard
    )
    named = run.sources["schedule"]["timing_bridge"][
        "entry_year_exit_by_donor"
    ][2026]
    assert set(named) == {1, 2}
    assert named[1] == pytest.approx(1 - (1 - settled[0]) ** share)


def test_first_year_exits_without_a_record_are_refused():
    entries = {2026: _residents(1, 1.0, 2025).assign(person_id=900)}
    for chance, refuses in ((0.2, True), (0.0, False)):
        run = partial(
            run_gate,
            _residents(),
            _modules(no_marital_transitions, fertility=_unchanged),
            GateRunRequest(2026),
            scheduled_entries=entries,
            emigration_hazard=_constant(chance),
            reserved_real_ids=(),
        )
        if refuses:
            with pytest.raises(
                OpenPopulationError, match="ENTRY_YEAR_EXITS_UNSTATED.*2026"
            ):
                run()
        else:
            run()


@settings(max_examples=30, deadline=None)
@given(
    share=st.sampled_from([0.0, 0.5, 1.0]),
    arrived=st.lists(st.booleans(), min_size=2, max_size=8),
    outflow=st.integers(1, 90),
)
def test_the_annual_risk_is_the_law_before_the_share(share, arrived, outflow):
    size = len(arrived)
    frame = _residents(size, 1000.0, 2025).assign(
        foreign_born=arrived,
        entry_kind=[ENTRY_KIND_IMMIGRANT if a else None for a in arrived],
        entry_year=pd.array(
            [2026 if a else pd.NA for a in arrived], dtype="Int64"
        ),
    )
    context = PeriodContext(1, 2026, 0, {})
    settled = size - sum(arrived)
    # Enough people stay at risk even if arrivals can't leave.
    law = _exit_law(settled * outflow / 100, share, years=(2026,))
    annual = law.annual_risk(frame, context)
    applied = law(frame, context)
    now = np.array(arrived)
    assert np.ptp(annual) == 0
    np.testing.assert_allclose(applied[~now], annual[~now], atol=1e-12)
    np.testing.assert_allclose(
        applied[now], 1 - (1 - annual[now]) ** share, atol=1e-12
    )


def test_households_that_leave_together_keep_their_own_annual_risks():
    source = _source()
    law = _exit_law(0.5, 0.5, years=(2026,))
    law = replace(law, units=ExitUnitRule("household_id", source))
    frame = _residents(2, 1000.0, 2025).assign(
        household_id=1,
        foreign_born=[False, True],
        entry_kind=[None, ENTRY_KIND_IMMIGRANT],
        entry_year=pd.array([pd.NA, 2026], dtype="Int64"),
    )
    context = PeriodContext(1, 2026, 0, {})
    annual, applied = law.annual_risk(frame, context), law(frame, context)
    assert annual[0] == annual[1]
    assert applied[0] == applied[1] == pytest.approx(0.25)
    # Their mean lies between the resident's year and the arrival's half.
    assert 1 - (1 - annual[0]) ** 0.5 < applied[0] < annual[0]


def test_without_first_year_exits_the_new_words_move_nothing():
    """At share 0 the named risk is without effect on ids and weights."""
    frames = []
    for risk in (0.0, 0.3):
        build = _schedule(_donors([30, 31]), 1, exposure=0.0, risk=risk)
        run = _arrivals_run(build, _exit_law(0.1, 0.0), end=2027)
        frames.append(run.projection.slices)
    for first, second in zip(*frames, strict=True):
        assert_frame_equal(first, second)


# ---------------------------------------------------------------------------
# Numbers that belong to somebody else
# ---------------------------------------------------------------------------
def _births(ages):
    return AsfrFertilityStep(
        rates_by="age_reached",
        asfr=lambda year: {age: 1.0 for age in ages.get(year, ())},
    )


def _mothers(ids, year=START, age=30):
    people = _people([(i, pd.NA) for i in ids], year)
    return people.assign(
        sex="female", age=age, birth_year=pd.array([year - age] * len(ids))
    )


@pytest.mark.parametrize(
    "reserved, first", [((), 4), (range(6), 6), (iter(range(6)), 6)]
)
def test_the_first_newborn_gets_nobody_elses_number(reserved, first):
    run = run_gate(
        _mothers([0, 1, 2, 3]),
        _modules(no_marital_transitions, fertility=_births({2025: [31]})),
        GateRunRequest(2025),
        reserved_real_ids=reserved,
    )
    assert _newborns(run) == [first, first + 1, first + 2, first + 3]


def _newborns(run):
    return [
        event.person_id
        for event in run.events
        if event.kind is PopulationEventKind.BIRTH
    ]


def test_leaving_the_numbers_out_is_refused_everywhere():
    people = _mothers([0, 1])
    modules = _modules(no_marital_transitions, fertility=_unchanged)
    for call in (
        lambda: run_gate(people, modules, GateRunRequest(2025)),
        lambda: run_production(
            people,
            modules,
            ProductionRequest("tr2026_intermediate"),
            invented_sources=True,
        ),
        lambda: prepare_scheduled_entries(people),
        lambda: _project(
            people,
            modules,
            end_year=2025,
            draw_index=0,
            kind="gate",
            scenario=None,
        ),
    ):
        with pytest.raises(
            OpenPopulationError, match="RESERVED_IDS_UNSTATED.*restart"
        ):
            call()


def test_a_restart_reserves_every_number_given_out_before():
    first = run_gate(
        _mothers([1, 2]).assign(
            age=[30, 28], birth_year=pd.array([1994, 1996], dtype="Int64")
        ),
        _modules(
            no_marital_transitions,
            deaths={1: 2027, 3: 2027},
            fertility=_births({2026: [32]}),
        ),
        GateRunRequest(2027),
        reserved_real_ids=(),
    )
    assert _newborns(first) == [3]
    saved = first.projection.slices[-1]
    assert saved["person_id"].tolist() == [2]
    given_out = [1, 2, *_newborns(first)]
    for reserved, number in (((), 3), (given_out, 4)):
        second = run_gate(
            saved,
            _modules(no_marital_transitions, fertility=_births({2028: [32]})),
            GateRunRequest(2028),
            reserved_real_ids=reserved,
        )
        assert _newborns(second) == [number]


# ---------------------------------------------------------------------------
# What a production run knows of its sources
# ---------------------------------------------------------------------------
FROZEN = ConventionStatus.FROZEN


def _production(
    *, law=None, build=None, marital=no_marital_transitions, **kwargs
):
    fertility = (
        _unchanged
        if marital is no_marital_transitions
        else adopt_marital_state
    )
    return run_production(
        _residents(year=2099),
        _modules(marital, fertility=fertility),
        ProductionRequest("tr2026_intermediate"),
        schedule_builder=build,
        emigration_hazard=law,
        reserved_real_ids=(),
        **kwargs,
    )


def _cohort(status=ConventionStatus.INVENTED):
    return _schedule(
        _donors([30, 31]),
        1,
        years=(2100,),
        status=status,
        production=status is FROZEN,
    )


def _law_of_2100(status=ConventionStatus.INVENTED):
    return _exit_law(0.1, 0.0, years=(2100,), status=status)


def test_a_production_run_refuses_invented_sources():
    invented = dict(law=_law_of_2100(), build=_cohort(), families="none")
    with pytest.raises(OpenPopulationError, match="SOURCES_NOT_FROZEN"):
        _production(**invented)
    run = _production(**invented, invented_sources=True)
    assert run.kind == "rehearsal"
    sources = run.sources
    assert sources["schedule"]["timing_bridge"]["production"] is False
    assert {source["status"] for source in sources["exit_law"].values()} == {
        "invented"
    }


@pytest.mark.parametrize(
    "case",
    [
        dict(law=_constant(0.0)),
        dict(law=_law_of_2100()),
        dict(build=_cohort(), families="none"),
        dict(
            build=lambda allocator: _cohort(FROZEN)(allocator).frames,
            families="none",
        ),
    ],
)
def test_each_source_alone_has_to_be_frozen(case):
    with pytest.raises(OpenPopulationError, match="SOURCES_NOT_FROZEN"):
        _production(**case)


@pytest.mark.parametrize(
    "marital", [no_marital_transitions, *STEPS.values()], ids=["none", *STEPS]
)
def test_a_production_run_on_frozen_sources_keeps_their_record(marital):
    def with_marriages(allocator):
        schedule = _cohort(FROZEN)(allocator)
        for frame in schedule.frames.values():
            for name in MARITAL_COLUMNS:
                frame[name] = _residents(len(frame))[name].to_numpy()
            frame["spouse_person_id"] = pd.array([pd.NA] * 2, dtype="Int64")
        return schedule

    # An exit law needs a step that clears an emigrant's links.
    emigration = marital is not STEPS["recorded"]
    run = _production(
        law=_law_of_2100(FROZEN) if emigration else None,
        build=with_marriages,
        marital=marital,
        families="none",
    )
    assert run.kind == "production"
    assert run.sources["schedule"]["timing_bridge"]["production"] is True
    if emigration:
        assert run.sources["exit_law"]["controls"] == {
            "record": "invented arrivals",
            "status": "frozen",
        }


@pytest.mark.parametrize("invented", [False, True])
def test_a_run_has_to_say_what_became_of_the_families(invented):
    cohort = _cohort(ConventionStatus.INVENTED if invented else FROZEN)

    def linked(allocator):
        schedule = cohort(allocator)
        schedule.provenance["families"] = {"linked": 0}
        return schedule

    words = dict(invented_sources=invented)
    with pytest.raises(OpenPopulationError, match="FAMILIES_UNSTATED"):
        _production(build=cohort, **words)
    with pytest.raises(OpenPopulationError, match="FAMILIES_UNSTATED"):
        _production(build=cohort, families="some", **words)
    _production(build=linked, **words)
    # Without arrivals there is nothing to say.
    assert _production(**words).sources == {"schedule": None, "exit_law": None}


# ---------------------------------------------------------------------------
# An independent check of five years
# ---------------------------------------------------------------------------
def test_five_years_add_up_to_control_births_deaths_and_outflow():
    """Each flow is known beforehand, and the ledger isn't asked for it."""
    years = range(2025, 2030)
    residents = _residents(30, 1000.0).assign(age=30)
    deaths = {person: 2024 + person for person in range(1, 6)}
    moves = {person: 2014 + person for person in range(11, 16)}
    build = _schedule(_donors([50, 51, -1, 52]), 4, years=years)
    run = run_gate(
        residents.assign(sex="male"),
        _modules(no_marital_transitions, deaths=deaths, fertility=_unchanged),
        GateRunRequest(2029),
        schedule_builder=build,
        emigration_hazard=_hazard(moves),
        reserved_real_ids=(),
    )
    record = run.sources["schedule"]["timing_bridge"]
    expected = 30.0
    for year, frame in zip(years, run.projection.slices[1:], strict=True):
        infants = record["infants_left_out_thousands"][year]
        assert infants == 1
        expected += 4 - infants - 1 - 1
        assert frame["weight"].sum() / 1000 == pytest.approx(expected)
        booked = {
            kind: sum(
                event.weight
                for event in run.events
                if event.kind is kind and event.year == year
            )
            / 1000
            for kind in PopulationEventKind
        }
        assert booked[PopulationEventKind.SCHEDULED_ENTRY] == 3
        assert booked[PopulationEventKind.DEATH] == 1
        assert booked[PopulationEventKind.EMIGRATION] == 1


# ---------------------------------------------------------------------------
# Values that look like an answer and aren't one
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "link", [True, 1.0, "1", np.timedelta64(1, "ns")], ids=repr
)
@pytest.mark.parametrize("marital", [no_marital_transitions, *STEPS.values()])
def test_a_link_that_only_equals_a_number_is_refused(link, marital):
    """A yes equals 1, and somebody in the run has that number."""
    entry = _people([(12, 1)], 2026)
    entry["spouse_person_id"] = pd.Series([link], dtype=object)
    with pytest.raises(OpenPopulationError, match="INVALID_RELATIONAL_INPUT"):
        _run(
            _people([(1, pd.NA)]),
            2028,
            marital,
            fertility=_unchanged,
            scheduled_entries={2027: entry},
        )


def test_a_newcomer_married_to_themselves_stops_the_run():
    with pytest.raises(OpenPopulationError, match="ARRIVAL_SPOUSE_UNKNOWN"):
        _run(
            _people([(1, pd.NA)]),
            2028,
            STEPS["recorded"],
            scheduled_entries={2027: _people([(12, 12)], 2026)},
        )


@pytest.mark.parametrize("missing", ["column", "value"])
def test_a_newcomers_spouse_needs_a_marital_status(missing):
    """Without one her husband's death would widow nobody, unseen."""
    entry = _people([(12, 1), (14, pd.NA)], 2026)
    if missing == "column":
        del entry["marital_status"]
    else:
        entry["marital_status"] = [None, "never_married"]
    with pytest.raises(
        OpenPopulationError, match="1 who arrive in 2027 .* no marital_status"
    ) as refused:
        _run(
            _people([(1, 12)]),
            2028,
            STEPS["recorded"],
            deaths={1: 2026},
            scheduled_entries={2027: entry},
        )
    assert "12" not in str(refused.value)


@pytest.mark.parametrize(
    "kind", [PopulationEventKind.DEATH, PopulationEventKind.EMIGRATION]
)
def test_newcomers_are_settled_whatever_the_rows_are_called(kind):
    """Two rows with one label, and the caller's frame stays as it was."""
    frame = _people([(4, 3), (2, 1), (3, 4)], 2027).set_axis([5, 5, 0])
    before = frame.copy(deep=True)
    ledger = EventLedger()
    ledger.record(
        pd.DataFrame({"person_id": [1], "weight": [1.0]}), year=2026, kind=kind
    )
    settled, log = settle_arrivals(
        frame,
        arrivals=[2],
        ledger=ledger,
        year=2027,
        widowing=True,
        departures=True,
    )
    assert_frame_equal(frame, before)
    assert settled.index.tolist() == [5, 5, 0]
    assert settled["person_id"].tolist() == [4, 2, 3]
    died = kind is PopulationEventKind.DEATH
    assert settled["marital_status"].tolist() == [
        "married",
        "widowed" if died else "married",
        "married",
    ]
    assert settled["spouse_person_id"].isna().tolist() == [False, True, False]
    assert [line.person_id for line in log] == [2]


@pytest.mark.parametrize(
    "numbers",
    ["", " ", "12", b"ab", {}, {7: 1}, pd.DataFrame(), 5, True]
    + [[np.timedelta64(5, "ns")], [True], [1.0], ["1"], [pd.NA]],
    ids=repr,
)
def test_reserved_numbers_are_a_list_of_whole_numbers(numbers):
    with pytest.raises(OpenPopulationError, match="ID_OR_STREAM_COLLISION"):
        prepare_scheduled_entries(
            _people([(1, pd.NA)]), reserved_real_ids=numbers
        )


def test_a_cohorts_year_is_a_whole_number():
    with pytest.raises(ValueError, match="years must be integers"):
        prepare_scheduled_entries(
            _people([(1, pd.NA)]),
            frames={np.timedelta64(2027, "ns"): _people([(2, pd.NA)], 2026)},
            reserved_real_ids=(),
        )


def _changed(build, **parts):
    """``build``'s schedule with other words in its record."""

    def changed(allocator):
        schedule = build(allocator)
        schedule.provenance.update(parts)
        return schedule

    return changed


@pytest.mark.parametrize(
    "words", ["", " \t", {}, [], False, True, 0, float("nan")], ids=repr
)
def test_a_blank_word_about_the_families_says_nothing(words):
    with pytest.raises(OpenPopulationError, match="FAMILIES_UNSTATED"):
        _production(build=_changed(_cohort(FROZEN), families=words))


def test_a_list_of_records_about_the_families_counts():
    _production(build=_changed(_cohort(FROZEN), families=[{"linked": 0}]))


@pytest.mark.parametrize("bridge", ["frozen", [1], True], ids=repr)
def test_a_record_of_another_kind_is_refused_by_name(bridge):
    build = _changed(_cohort(FROZEN), timing_bridge=bridge)
    with pytest.raises(OpenPopulationError, match="SOURCES_NOT_FROZEN"):
        _production(build=build, families="none")


@pytest.mark.parametrize(
    "named",
    [
        {"2026": {1: 0.1, 2: 0.1}},
        {2026: {"1": 0.1, "2": 0.1}},
        {2026: {True: 0.1, 2: 0.1}},
        {2026: {1: "0.1", 2: 0.1}},
        {2026: {1: False, 2: 0.0}},
        [2026],
    ],
    ids=repr,
)
def test_a_records_exits_that_match_nobody_are_refused(named):
    """The run lets nobody leave, which hides what sized the cohort."""
    build = _changed(
        _schedule(_donors([30, 31]), 1),
        timing_bridge={"entry_year_exit_by_donor": named},
    )
    with pytest.raises(OpenPopulationError, match="ENTRY_YEAR_EXITS_UNSTATED"):
        _arrivals_run(build, None)


def _own_schedule(entry, chance):
    """A builder of the caller's own, for one person who came as donor 1."""

    def build(allocator):
        allocator.allocate(1)
        return EntrantSchedule(
            {2026: entry},
            {},
            {
                "timing_bridge": {
                    "entry_year_exit_by_donor": {2026: {1: chance}}
                }
            },
        )

    return build


def test_a_donors_number_is_read_before_the_join_makes_it_a_float():
    entry = _residents(1, 1.0, 2025).assign(
        person_id=pd.array([21], dtype="Int64"),
        donor_person_id=np.array([1], dtype=np.int64),
    )
    _arrivals_run(_own_schedule(entry, 0.2), _constant(0.2))
    for applied in (0.0, 0.3):
        with pytest.raises(
            OpenPopulationError, match="ENTRY_YEAR_EXITS_DIFFER"
        ):
            _arrivals_run(_own_schedule(entry, 0.2), _constant(applied))
    for lookalike in (True, 1.0):
        entry["donor_person_id"] = pd.Series([lookalike], dtype=object)
        with pytest.raises(
            OpenPopulationError, match="ENTRY_YEAR_EXITS_UNSTATED"
        ):
            _arrivals_run(_own_schedule(entry, 0.2), _constant(0.2))


def test_first_year_exits_are_checked_if_mortality_drops_the_entry_year():
    build = _schedule(_donors([30, 31]), 1, share=1.0, risk=0.1)
    modules = _modules(no_marital_transitions, fertility=_unchanged)
    modules = replace(
        modules,
        mortality=lambda frame, context, rng: frame.drop(
            columns="entry_year", errors="ignore"
        ),
    )
    with pytest.raises(OpenPopulationError, match="ENTRY_YEAR_EXITS_DIFFER"):
        run_gate(
            _residents(),
            modules,
            GateRunRequest(2026),
            schedule_builder=build,
            emigration_hazard=_constant(0.2),
            reserved_real_ids=(),
        )


@pytest.mark.parametrize(
    "chances",
    [
        lambda frame: pd.Series([1.0, 0, 0], index=frame.index).iloc[::-1],
        lambda frame: np.ma.array([1.0, 0, 0], mask=[1, 0, 0]),
        lambda frame: ["1", "0", "0"],
        lambda frame: np.array([1, 0, 0], dtype="m8[ns]"),
        lambda frame: [np.nan, 0, 0],
        lambda frame: [1.0 + 1e-12, 0, 0],
        lambda frame: [1.0, 0],
        lambda frame: None,
    ],
    ids="reordered masked text time nan above_one short nothing".split(),
)
def test_a_hazards_chances_belong_to_the_survivors_one_by_one(chances):
    with pytest.raises(OpenPopulationError, match="EMIGRATION_HAZARD_INVALID"):
        run_gate(
            _people([(1, pd.NA), (2, pd.NA), (3, pd.NA)]),
            _modules(no_marital_transitions, fertility=_unchanged),
            GateRunRequest(2025),
            emigration_hazard=lambda frame, context: chances(frame),
            reserved_real_ids=(),
        )


@pytest.mark.parametrize(
    "chances",
    [
        lambda frame: pd.Series([1.0, 0, 0], index=frame.index),
        lambda frame: pd.Series([1.0, 0, 0], index=[7, 8, 9]),
        lambda frame: [True, False, False],
    ],
    ids="labels own_labels yes_and_no".split(),
)
def test_a_hazards_chances_count_by_position(chances):
    run = run_gate(
        _people([(1, pd.NA), (2, pd.NA), (3, pd.NA)]),
        _modules(no_marital_transitions, fertility=_unchanged),
        GateRunRequest(2025),
        emigration_hazard=lambda frame, context: chances(frame),
        reserved_real_ids=(),
    )
    assert [event.person_id for event in run.events] == [1]


@pytest.mark.parametrize(
    "word", ["entry_age_as_of", "net_migration_open"], ids=str
)
def test_a_list_of_words_is_no_word(word):
    with pytest.raises(OpenPopulationError, match="UNSTATED|MIGRATION_OPEN"):
        _schedule(_donors([30]), 1, **{word: np.array(["a", "b"])})
