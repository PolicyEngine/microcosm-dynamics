"""Girls born in the run join the fertility step at 15, without children.

INVENTED people and chances only, through the real loop (``run_gate``).
Births are certain or impossible, so each expected year can be read off
the case.
"""

from __future__ import annotations

from dataclasses import replace

import pandas as pd
import pytest

from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_BIRTH,
    ENTRY_KIND_IMMIGRANT,
)
from populace_dynamics.models.family_transitions.components.fertility import (
    FERTILITY_AGE_LO,
)
from populace_dynamics.open_population.conventions import (
    OUT_OF_DOMAIN_COLUMNS,
    PARITY_COLUMN,
)
from populace_dynamics.open_population.live_fertility import (
    BirthDecadeRule,
    LaterGenerationUndefined,
)
from tests.open_population.test_marital_merge import (
    BOYS,
    MARKER,
    START,
    _birth_years,
    _crowd,
    _frames,
    _live,
    _people,
    _row,
    _run,
    _source,
    _woman_of_24,
)

SHORT_FIT = tuple(range(1960, 2020, 10))
OTHER_MARKERS = [
    name for name in OUT_OF_DOMAIN_COLUMNS.values() if name != MARKER
]


def _fitted_to_2019(kind, ages, *, continuation=None, **kwargs):
    """The step with a table that ends with the birth decade of 2010."""
    step = _live(ages, **kwargs)
    step.components.fertility = {
        cell: chance
        for cell, chance in step.components.fertility.items()
        if cell[2] in SHORT_FIT
    }
    return replace(
        step, decade_rule=BirthDecadeRule(kind, _source(), continuation)
    )


def _girl_of_14():
    return _people([(1, "female", 14, pd.NA)])


# ---------------------------------------------------------------------------
# The hand cases: one daughter each, at 25 or at 15
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "end,years",
    [(2039, [2025]), (2040, [2025]), (2100, [2025, 2050, 2075, 2100])],
)
def test_each_daughter_has_her_own_at_25(end, years):
    run = _run(_woman_of_24(), end, _live({25: 1.0}))
    assert _birth_years(run) == years


@pytest.mark.parametrize(
    "end,years",
    [
        (2039, [2025]),
        (2040, [2025, 2040]),
        (2060, [2025, 2040, 2055]),
    ],
)
def test_each_daughter_has_her_own_at_15(end, years):
    """The chance is 1 at 15 and 0 at 16, so a year's slip loses her."""
    run = _run(_girl_of_14(), end, _live({15: 1.0}))
    assert _birth_years(run) == years


def test_no_daughter_is_asked_before_15():
    asked = {}

    def draws(ids, context):
        asked[context.year] = ids.tolist()
        return [0.0] * len(ids)

    step = replace(_live({25: 1.0}), draws=draws)
    run = _run(_woman_of_24(), 2041, step)
    daughter = int(_frames(run)[2025]["person_id"].iloc[-1])
    first = 2025 + FERTILITY_AGE_LO
    for year in range(2025, first):
        assert daughter not in asked[year], year
    for year in range(first, 2042):
        assert daughter in asked[year], year


# ---------------------------------------------------------------------------
# What changes for her, and what doesn't
# ---------------------------------------------------------------------------
def test_only_the_fertility_marker_is_cleared_and_only_at_15():
    run = _run(_woman_of_24(), 2042, _live({25: 1.0}))
    daughter = int(_frames(run)[2025]["person_id"].iloc[-1])
    for year in range(2025, 2043):
        frame = _frames(run)[year]
        row = _row(frame, daughter)
        assert row["entry_kind"] == ENTRY_KIND_BIRTH
        assert row[MARKER] == (year < 2040), year
        assert row[PARITY_COLUMN] == 0
        assert all(row[name] for name in OTHER_MARKERS), year
        assert row["synthetic_entry"]
        if year > 2025:
            assert frame[MARKER].dtype == _frames(run)[2026][MARKER].dtype


def test_her_children_count_from_one():
    run = _run(_woman_of_24(), 2052, _live({25: 1.0, 26: 1.0}))
    assert _birth_years(run) == [2025, 2026, 2050, 2051, 2051, 2052]
    daughter = int(_frames(run)[2025]["person_id"].iloc[-1])
    last = _frames(run)[2052]
    assert _row(last, daughter)[PARITY_COLUMN] == 2
    hers = last.loc[last["parent_person_id"].eq(daughter).fillna(False)]
    assert hers["birth_order"].tolist() == [1, 2]


def test_a_boy_keeps_his_marker():
    run = _run(_woman_of_24(), 2041, _live({25: 1.0}, share=BOYS))
    son = _frames(run)[2041].iloc[-1]
    assert son["sex"] == "male" and son[MARKER]


def test_the_rule_moves_nobody_before_the_first_daughter_is_15():
    """The same draws under both horizons, and none for a girl under 15."""
    people = _crowd(1, 200, 24, START)
    chances = {25: 0.4, 26: 0.4}
    short, long = (
        _run(people, end, _live(chances, share=0.5)).projection.panel
        for end in (2039, 2041)
    )
    pd.testing.assert_frame_equal(
        short.reset_index(drop=True),
        long.loc[long["year"] <= 2039].reset_index(drop=True),
        check_dtype=False,
    )


def test_a_daughter_who_leaves_in_the_year_she_turns_15_is_logged():
    log = {}
    step = _live({15: 0.5, 25: 1.0}, log=log)
    probe = _run(_woman_of_24(), 2025, step)
    daughter = int(probe.projection.slices[-1]["person_id"].iloc[-1])
    run = _run(_woman_of_24(), 2041, step, moves={daughter: 2040})
    step.log_leavers(run.projection.slices, run.events)
    assert log[2040]["left_women"] == 1
    assert log[2040]["left_births_missing"] == pytest.approx(0.25)


# ---------------------------------------------------------------------------
# Birth decades outside the fit
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("kind", ["zero_outside_fit", "refuse"])
@pytest.mark.parametrize("end", [2040, 2100])
def test_a_table_that_cannot_take_her_stops_the_run_at_her_birth(kind, end):
    log = {}
    step = _fitted_to_2019(kind, {25: 1.0}, log=log)
    with pytest.raises(
        LaterGenerationUndefined,
        match=f"LATER_GENERATION_UNDEFINED.*2025.*2040.*{end}.*2020.*{kind}",
    ):
        _run(_woman_of_24(), end, step)
    assert max(log) == 2025


@pytest.mark.parametrize("kind", ["zero_outside_fit", "refuse"])
def test_such_a_table_serves_a_run_that_ends_before_she_is_15(kind):
    run = _run(_woman_of_24(), 2039, _fitted_to_2019(kind, {25: 1.0}))
    assert _birth_years(run) == [2025]


def test_such_a_table_serves_a_run_with_boys_only():
    step = _fitted_to_2019("zero_outside_fit", {25: 1.0}, share=BOYS)
    assert _birth_years(_run(_woman_of_24(), 2060, step)) == [2025]


def test_a_named_continuation_takes_her():
    step = _fitted_to_2019("continue_from", {25: 1.0}, continuation=2000)
    run = _run(_woman_of_24(), 2100, step)
    assert _birth_years(run) == [2025, 2050, 2075, 2100]


def test_a_continuation_does_not_fill_a_gap_inside_the_fit():
    step = _live({25: 1.0})
    table = step.components.fertility
    step.components.fertility = {
        cell: chance for cell, chance in table.items() if cell[2] != 2020
    }
    step = replace(
        step, decade_rule=BirthDecadeRule("continue_from", _source(), 2090)
    )
    with pytest.raises(LaterGenerationUndefined, match="2025.*2040.*2020"):
        _run(_woman_of_24(), 2040, step)


# ---------------------------------------------------------------------------
# Marked women whom the rule isn't about
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("kind", [None, pd.NA, ENTRY_KIND_IMMIGRANT])
def test_a_marked_girl_who_was_not_born_in_the_run_is_not_admitted(kind):
    people = _girl_of_14()
    people[MARKER] = True
    if kind is not None:
        people["entry_kind"] = pd.Series([kind], dtype=object)
    with pytest.raises(LaterGenerationUndefined, match="wasn't born in"):
        _run(people, 2025, _live({}))


def test_a_marked_woman_past_15_is_not_admitted_even_if_born_in_a_run():
    people = _people([(1, "female", 15, pd.NA)])
    people[MARKER] = True
    people["entry_kind"] = ENTRY_KIND_BIRTH
    with pytest.raises(LaterGenerationUndefined, match="2009"):
        _run(people, 2025, _live({}))


def test_a_girl_of_an_earlier_run_joins_at_15_too():
    people = _girl_of_14()
    people[MARKER] = pd.array([True], dtype="boolean")
    people["entry_kind"] = ENTRY_KIND_BIRTH
    run = _run(people, 2025, _live({15: 1.0}))
    assert _birth_years(run) == [2025]


@pytest.mark.parametrize("kind", ["zero_outside_fit", "refuse"])
def test_a_table_that_cannot_take_a_girl_of_an_earlier_run_stops(kind):
    """Under ``zero_outside_fit`` she'd stay childless without a word."""
    people = _girl_of_14()
    people[MARKER] = True
    people["entry_kind"] = ENTRY_KIND_BIRTH
    step = _fitted_to_2019(kind, {15: 1.0})
    step.components.fertility = {
        cell: chance
        for cell, chance in step.components.fertility.items()
        if cell[2] < 2010
    }
    with pytest.raises(LaterGenerationUndefined, match=f"2010.*2025.*{kind}"):
        _run(people, 2030, replace(step))


def test_a_step_that_does_not_know_the_last_year_stops_at_her_birth():
    """Without a stream registry nobody can say that the run ends in time."""
    given = _fitted_to_2019("zero_outside_fit", {25: 1.0})

    def without_registry(frame, context, marital, rng):
        def materialize(frame, births, _, marital, rng):
            return given.materialize(frame, births, context, marital, rng)

        step = replace(
            given,
            draws=lambda ids, context: [0.0] * len(ids),
            materialize=materialize,
        )
        blind = replace(context, rng_registry=None)
        return step(frame, blind, marital, rng)

    with pytest.raises(LaterGenerationUndefined, match="last year is unknown"):
        _run(_woman_of_24(), 2030, without_registry)
