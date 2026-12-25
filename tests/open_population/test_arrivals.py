"""Arrivals: their families, their first year, and a run's sources.

INVENTED people and chances only.  Every hand case fixes deaths,
departures and arrivals, so each expected number can be read off the case.
"""

from __future__ import annotations

from functools import partial

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pandas.testing import assert_frame_equal

from populace_dynamics.cola_track_a.adapters import (
    adopt_marital_state,
    widowhood_marital_step,
)
from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.engine.loop import PeriodModules
from populace_dynamics.engine.steps import advance_age
from populace_dynamics.open_population.errors import OpenPopulationError
from populace_dynamics.open_population.exits import no_marital_transitions
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.relational import (
    ExitAwareMaritalStep,
    RecordedDeathMaritalStep,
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
