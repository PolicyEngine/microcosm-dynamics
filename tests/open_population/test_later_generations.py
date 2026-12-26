"""Girls born in the run join the fertility step at 15, without children.

INVENTED people and chances only, through the real loop (``run_gate``).
Births are certain or impossible, so each expected year can be read off
the case.
"""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_BIRTH,
    ENTRY_KIND_IMMIGRANT,
)
from populace_dynamics.models.family_transitions.components.fertility import (
    FERTILITY_AGE_LO,
    triangular_kernel_weights,
)
from populace_dynamics.open_population.conventions import (
    OUT_OF_DOMAIN_COLUMNS,
    PARITY_COLUMN,
)
from populace_dynamics.open_population.errors import (
    ExtrapolationUndeclared,
)
from populace_dynamics.open_population.live_fertility import (
    BirthDecadeRule,
    LaterGenerationUndefined,
    ParitySeedMissing,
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
    assert log[2040]["chance_unknown"] == 0


def _leavers(step, women, year=2026):
    """The log if all of these women leave in ``year`` and a man stays."""
    log = {}
    step = replace(step, entry_year_log=log)
    man = _people([(99, "male", 50, pd.NA)])
    run = _run(
        pd.concat([women, man], ignore_index=True),
        year,
        step,
        moves=dict.fromkeys(women["person_id"], year),
    )
    step.log_leavers(run.projection.slices, run.events)
    return log[year]


def _without(step, cells):
    """The step with a table that lacks ``cells``."""
    table = {
        cell: chance
        for cell, chance in step.components.fertility.items()
        if cell not in set(cells)
    }
    return replace(step, components=SimpleNamespace(fertility=table))


def test_leavers_whose_cell_has_no_chance_are_named():
    """Two women leave at 30; the second table has no chance for one."""
    women = _people([(1, "female", 28, pd.NA), (2, "female", 28, pd.NA)])
    women[PARITY_COLUMN] = pd.array([0, 2], dtype="Int64")
    women["weight"] = [1.0, 2.5]
    step = _live({30: 0.5})
    entry = _leavers(step, women)
    assert entry["left_women"] == 3.5
    assert entry["left_births_missing"] == pytest.approx(0.875)
    assert entry["chance_unknown"] == entry["chance_unknown_weight"] == 0
    entry = _leavers(_without(step, [(30, 2, 1990)]), women)
    assert entry["left_women"] == 3.5
    assert entry["chance_unknown"] == 1
    assert entry["chance_unknown_weight"] == 2.5
    assert np.isnan(entry["left_births_missing"])


def test_a_leaver_outside_the_fitted_decades_has_no_known_chance():
    """She is 14 when the run starts and leaves in the year she is 15."""
    girl = _girl_of_14()
    girl["weight"] = 2.5
    step = _fitted_to_2019("refuse", {15: 1.0})
    of_2010 = [c for c in step.components.fertility if c[2] == 2010]
    entry = _leavers(_without(step, of_2010), girl, 2025)
    assert entry["chance_unknown"] == 1
    assert entry["chance_unknown_weight"] == 2.5
    assert np.isnan(entry["left_births_missing"])
    # Under this rule a chance outside the fit is known, and it is zero.
    step = _fitted_to_2019("zero_outside_fit", {15: 1.0})
    entry = _leavers(_without(step, of_2010), girl, 2025)
    assert entry["chance_unknown"] == entry["left_births_missing"] == 0


def test_an_unknown_chance_leaves_the_other_years_alone():
    """One leaves at 29, the other a year later at 42, without a chance."""
    people = _people(
        [
            (1, "female", 28, pd.NA),
            (2, "female", 40, pd.NA),
            (3, "male", 50, pd.NA),
        ]
    )
    log = {}
    step = _without(_live({29: 0.5}, log=log), [(42, 0, 1980)])
    run = _run(people, 2027, step, moves={1: 2025, 2: 2026})
    step.log_leavers(run.projection.slices, run.events)
    assert log[2025]["left_births_missing"] == pytest.approx(0.25)
    assert np.isnan(log[2026]["left_births_missing"])
    assert log[2027]["left_births_missing"] == 0
    assert [log[y]["chance_unknown"] for y in (2025, 2026, 2027)] == [0, 1, 0]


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


@pytest.mark.parametrize(
    "named,fertile,years",
    [
        (2000, 2000, [2025, 2050, 2075, 2100]),
        (2010, 2010, [2025, 2050, 2075, 2100]),
        (2000, 2010, [2025]),
        (2010, 2000, [2025]),
    ],
)
def test_the_named_decade_gives_her_chances(named, fertile, years):
    """Of 2000 and 2010, one decade has a chance of 1 at 25, the other 0.

    The first mother was born in 1999 and has her daughter at 26.
    """
    step = _fitted_to_2019("continue_from", {}, continuation=named)
    for parity in range(4):
        step.components.fertility[26, parity, 1990] = 1.0
        step.components.fertility[25, parity, fertile] = 1.0
    people = _people([(1, "female", 25, pd.NA)])
    assert _birth_years(_run(people, 2100, replace(step))) == years


def test_the_fit_reaches_two_years_beyond_the_ages_it_saw():
    assert sorted(triangular_kernel_weights()) == [-2, -1, 0, 1, 2]


def test_a_daughter_stops_the_run_at_the_first_cell_without_a_chance():
    """The table lacks 17 at no children, so 2042 is the first such year."""
    step = _live({25: 1.0})
    gap = [(17, 0, decade) for decade in range(2010, 2100, 10)]
    assert _birth_years(_run(_woman_of_24(), 2041, _without(step, gap)))
    with pytest.raises(ExtrapolationUndeclared, match=r"\(17, 0, 2020\)"):
        _run(_woman_of_24(), 2042, _without(step, gap))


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


def _girls_of_an_earlier_run(age, children):
    people = _people(
        [(i, "female", age, pd.NA) for i in range(1, len(children) + 1)]
    )
    people[MARKER] = pd.array([True] * len(children), dtype="boolean")
    people["entry_kind"] = ENTRY_KIND_BIRTH
    people[PARITY_COLUMN] = pd.array(children, dtype="Int64")
    return people


def test_a_girl_who_joins_at_15_with_children_stops_the_run():
    """With a chance of 1 at parity one she'd have a second child at 15."""
    step = _live({})
    for decade in SHORT_FIT:
        step.components.fertility[15, 1, decade] = 1.0
    with pytest.raises(ParitySeedMissing, match="1 girls.* 1 with 1;"):
        _run(_girls_of_an_earlier_run(14, [1]), 2025, step)
    with pytest.raises(ParitySeedMissing, match="2 girls.* 2 with 3;"):
        _run(_girls_of_an_earlier_run(14, [0, 3, 1]), 2025, step)
    childless = _run(_girls_of_an_earlier_run(14, [0]), 2025, step)
    assert _birth_years(childless) == []


def test_a_younger_girl_with_children_stops_the_run_when_she_joins():
    people = _girls_of_an_earlier_run(13, [1])
    assert _birth_years(_run(people, 2025, _live({}))) == []
    with pytest.raises(ParitySeedMissing, match="already count children"):
        _run(people, 2026, _live({}))


def test_a_girl_with_children_who_leaves_before_she_joins_is_logged():
    """The run never asks her, so it finishes, and her chance is unknown."""
    girls = _girls_of_an_earlier_run(14, [1, 0])
    girls["weight"] = [2.5, 1.0]
    entry = _leavers(_live({15: 0.5}), girls, 2025)
    assert entry["left_women"] == 3.5
    assert entry["chance_unknown"] == 1
    assert entry["chance_unknown_weight"] == 2.5
    assert np.isnan(entry["left_births_missing"])


def test_a_girl_who_joins_leaves_the_other_markers_alone():
    """One turns 15; the others are 14 and 50 in that year."""
    people = _people(
        [(i, "female", age, pd.NA) for i, age in enumerate((13, 14, 49), 1)]
    )
    people[MARKER] = pd.array([True] * 3, dtype="boolean")
    people["entry_kind"] = ENTRY_KIND_BIRTH
    last = _frames(_run(people, 2025, _live({})))[2025]
    assert last[MARKER].tolist() == [True, False, True]


def test_a_woman_of_15_without_a_marker_may_have_children():
    people = _people([(1, "female", 14, pd.NA)])
    people[PARITY_COLUMN] = pd.array([1], dtype="Int64")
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
