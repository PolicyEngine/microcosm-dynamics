"""Test the groups of recent immigrants on invented people only."""

from __future__ import annotations

import builtins
import io
import math
from collections import Counter
from dataclasses import FrozenInstanceError, replace
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from pandas.testing import assert_frame_equal

from populace_dynamics.engine.entrant_schedule import build_entrant_schedule
from populace_dynamics.engine.loop import SyntheticPersonIdAllocator
from populace_dynamics.open_population.acs_bridge import (
    AttainedAgeRule,
    InvalidAttainedAgeRule,
    attained_ages,
)
from populace_dynamics.open_population.acs_reader import (
    AcsYear,
    HoldoutReadRefused,
    ReplicateDesign,
    ScoringLock,
    replicate_variance,
)
from populace_dynamics.open_population.conventions import (
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.errors import OpenPopulationError
from populace_dynamics.open_population.immigration_gate_cells import (
    CellPlan,
    ImmigrationCellRule,
    ImmigrationCells,
    InvalidArrivalRecords,
    InvalidDonorYears,
    InvalidImmigrationCellRule,
    PlanNotRecorded,
    Pooling,
    add_later_year,
    plan_cells,
)

_INVENTED = ConventionSource("invented", ConventionStatus.INVENTED)
_PROPOSED = ConventionSource("invented", ConventionStatus.PROPOSED)
_FROZEN = ConventionSource("invented", ConventionStatus.FROZEN)
_LOCK = ScoringLock("gate_imm", "a" * 64, _FROZEN)
_RULE = ImmigrationCellRule(
    years_back=1,
    age_starts=(0, 30),
    pairs=(("age", "sex"),),
    pooling=Pooling.SUM_OF_WEIGHTS,
    minimum_people=1,
    maximum_relative_error=0.5,
    difference_cells=(),
    set_aside=(),
    source=_INVENTED,
)
_AGES = AttainedAgeRule(12, 31, 0, 0, _INVENTED)
_HALF_YOUNGER = replace(_AGES, younger_share=0.5)


def _person(weight, age, sex, entry, *replicates, **changes):
    return {
        "person_weight": weight,
        "age": age,
        "sex": {"F": "female", "M": "male"}[sex],
        "entry_year": entry,
        "nativity": "foreign_born",
        "citizenship": "not_a_citizen",
        "replicates": replicates,
        **changes,
    }


_NATIVE = {"nativity": "native", "citizenship": "citizen_by_birth"}
_ARRIVALS = {
    2010: [
        _person(40, 34, "F", 2010, 50, 30),
        _person(60, 12, "M", 2009, 50, 70),
    ],
    2011: [
        _person(150, 30, "F", 2010, 120, 180),
        _person(50, 29, "M", 2011, 80, 20),
    ],
    2012: [
        _person(90, 20, "F", 2012, 150, 60),
        _person(110, 45, "M", 2011, 150, 90),
    ],
}
_OTHERS = [
    _person(7, 40, "F", 2010, 3, 9, **_NATIVE),
    _person(100, 50, "M", None, 80, 130, **_NATIVE),
    _person(5, 25, "F", None, 6, 2),
    _person(20, 60, "M", 2001, 35, 15, citizenship="naturalized"),
]


def _acs(year, people, *, factor=0.5, source=_INVENTED):
    """Give each invented person a household alone, numbered in this order."""
    people = [{"household": n, **row} for n, row in enumerate(people, 1)]
    frame = pd.DataFrame(people, dtype=object).drop(columns="replicates")
    frame["person_number"] = 1
    frame["person_weight"] = frame["person_weight"].astype(np.float64)
    weights = np.array([row["replicates"] for row in people], np.float64)
    design = ReplicateDesign(weights.shape[1], factor, source)
    return AcsYear(year, frame, weights, design)


def _donors():
    return (
        _acs(2010, _ARRIVALS[2010] + _OTHERS),
        _acs(2011, _ARRIVALS[2011]),
    )


def _plan(donors=None, rule=_RULE, *, ages=_AGES, seeds=(1, 2)):
    donors = _donors() if donors is None else donors
    return plan_cells(donors, rule, age_rule=ages, seeds=seeds)


def _add(plan, later=None, **changes):
    later = _acs(2012, _ARRIVALS[2012]) if later is None else later
    return add_later_year(
        plan, later, **({"recorded_sha256": plan.sha256} | changes)
    )


def _values(tables, cell, source):
    rows = tables.values.loc[
        tables.values["cell"].eq(cell) & tables.values["source"].eq(source)
    ]
    assert rows["repeat"].tolist() == list(range(len(rows)))
    return rows["value"].tolist()


def _row(tables, cell):
    rows = tables.cells.loc[tables.cells["cell"].eq(cell)]
    assert len(rows) == 1
    return rows.iloc[0]


def _reason(tables, cell):
    row = _row(tables, cell)
    assert row["eligible"] == pd.isna(row["reason"])
    return None if row["eligible"] else row["reason"]


def _variance(tables, cell):
    return replicate_variance(
        _values(tables, cell, "run")[0],
        _values(tables, cell, "design"),
        tables.donor_design,
    )


def _support(tables, cell, year):
    support = tables.support
    rows = support.loc[support["cell"].eq(cell) & support["year"].eq(year)]
    assert len(rows) == 1
    return rows.iloc[0]


# Worked cases, by hand.


def test_summed_weights_give_the_share_and_its_repeats():
    plan = _plan()
    assert _values(plan, "sex=female", "run") == pytest.approx([190 / 300])
    assert _values(plan, "sex=female", "design") == pytest.approx(
        [200 / 300, 180 / 300, 160 / 300, 220 / 300]
    )
    assert _values(plan, "sex=female", "seed") == pytest.approx([190 / 300])
    assert plan.donor_design == ReplicateDesign(4, 0.5, _INVENTED)
    assert _variance(plan, "sex=female") == pytest.approx(0.011111, abs=1e-6)

    left_out = plan.left_out
    assert left_out.columns.tolist() == ["year", "reason", "people", "weight"]
    assert left_out["year"].tolist() == [2010] * 5 + [2011] * 5
    assert left_out["reason"].tolist() == 2 * [
        "native_recent_entry",
        "native",
        "entry_year_unknown",
        "arrived_earlier",
        "not_born_at_reference_date",
    ]
    assert left_out["people"].tolist() == [1, 1, 1, 1, 0] + [0] * 5
    assert left_out["weight"].tolist() == [7, 100, 5, 20, 0] + [0] * 5


def test_the_later_year_fills_the_references():
    plan = _plan()
    done = _add(plan)
    row = _row(done, "sex=female")
    assert row["reference"] == pytest.approx(0.45)
    assert row["reference_variance"] == pytest.approx(0.0025)
    assert done.cells["reference"].notna().all()
    assert done.cells["reference_variance"].notna().all()


def test_equal_years_average_the_yearly_shares():
    plan = _plan(rule=replace(_RULE, pooling=Pooling.EQUAL_YEARS))
    assert _values(plan, "sex=female", "run") == pytest.approx([0.575])
    assert _values(plan, "sex=female", "design") == pytest.approx(
        [0.625, 0.525, 0.5, 0.65]
    )
    assert _variance(plan, "sex=female") == pytest.approx(0.008125)


def test_thin_cells_are_set_aside_for_the_first_reason_that_fits():
    plan = _plan()
    assert {cell: _reason(plan, cell) for cell in plan.cells["cell"]} == {
        "age=0-29": "too_imprecise",
        "age=30+": None,
        "sex=female": None,
        "sex=male": "too_imprecise",
        "citizenship=naturalized": "too_few_people",
        "citizenship=not_a_citizen": "no_spread",
        "years_since_entry=0": "too_imprecise",
        "years_since_entry=1": None,
        "age=0-29|sex=female": "too_few_people",
        "age=0-29|sex=male": "too_imprecise",
        "age=30+|sex=female": None,
        "age=30+|sex=male": "too_few_people",
    }
    errors = [
        math.sqrt(row["variance"]) / row["share"]
        for row in (_support(plan, "sex=male", y) for y in (2010, 2011))
    ]
    assert errors == pytest.approx([0.1 / 0.6, 0.6])


_OTHER_HALF = ("sex=male", "the other half of sex=female")


def _eligible(plan):
    return plan.cells.loc[plan.cells["eligible"], "cell"].tolist()


def test_a_cell_can_be_set_aside_with_a_reason_in_words():
    before = _plan()
    joint = "age=30+|sex=female"
    three = ["age=30+", "sex=female", "years_since_entry=1"]
    assert _eligible(before) == [*three, joint]
    plan = _plan(rule=replace(_RULE, set_aside=(_OTHER_HALF,)))
    assert _eligible(plan) == [*three, joint]
    assert _reason(before, "sex=male") == "too_imprecise"
    assert _reason(plan, "sex=male") == "the other half of sex=female"
    others = before.cells["cell"].ne("sex=male")
    assert_frame_equal(plan.cells[others], before.cells[others])

    aside = (_OTHER_HALF, (joint, "its two traits stand alone"))
    plan = _plan(rule=replace(_RULE, set_aside=aside))
    assert _eligible(plan) == _eligible(_add(plan)) == three
    assert _reason(plan, joint) == "its two traits stand alone"
    assert_frame_equal(plan.values, before.values)


def test_everybody_a_year_younger_moves_the_age_cells():
    plan = _plan(ages=replace(_AGES, younger_share=1))
    assert _values(plan, "age=30+", "run") == pytest.approx([40 / 300])
    assert _support(plan, "age=30+", 2011)["people"] == 0
    assert _reason(plan, "age=30+") == "too_few_people"
    assert _support(plan, "age=0-29", 2011)["share"] == 1
    assert _reason(plan, "age=0-29") == "no_spread"


# Each of these catches one likely mistake.


def test_a_share_moves_with_its_total():
    """A total held at the person weights' would give 0.05625."""
    done = _add(_plan())
    variance = _row(done, "sex=female")["reference_variance"]
    assert variance == pytest.approx(0.5 * (0.05**2 + 0.05**2))


def test_each_donor_year_brings_its_own_repeats():
    """Swapping every year's weights at once would give 0.004444."""
    plan = _plan()
    assert plan.donor_design.count == 4
    assert len(_values(plan, "sex=female", "design")) == 4
    assert _variance(plan, "sex=female") == pytest.approx(1 / 90)


def test_natives_with_a_recent_entry_stay_out():
    plan = _plan()
    in_2010 = plan.support.loc[plan.support["year"].eq(2010)]
    people = in_2010.set_index("cell")["people"]
    assert people["sex=female"] == people["sex=male"] == 1
    assert _values(plan, "sex=female", "run") == pytest.approx([190 / 300])


def test_the_later_year_changes_no_eligibility():
    """In 2012 one eligible cell is empty and a thin one is precise."""
    plan = _plan()
    done = _add(plan)
    fixed = ["cell", "family", "source_class", "measure", "eligible", "reason"]
    assert_frame_equal(done.cells[fixed], plan.cells[fixed])
    assert _support(done, "age=30+|sex=female", 2012)["people"] == 0
    assert _reason(done, "age=30+|sex=female") is None
    male = _support(done, "sex=male", 2012)
    assert 0 < math.sqrt(male["variance"]) <= 0.5 * male["share"]
    assert _reason(done, "sex=male") == "too_imprecise"


def test_a_zero_reference_keeps_its_cell():
    done = _add(_plan())
    row = _row(done, "age=30+|sex=female")
    assert row["reference"] == 0 and row["reference_variance"] == 0
    assert row["eligible"] and row["measure"] == "log_ratio"


def test_each_seed_draws_the_ages_again():
    ages = [30, 29]
    assert attained_ages(ages, _HALF_YOUNGER, year=2011, seed=1).tolist() == [
        30,
        29,
    ]
    assert attained_ages(ages, _HALF_YOUNGER, year=2011, seed=2).tolist() == [
        29,
        28,
    ]
    plan = _plan(ages=_HALF_YOUNGER)
    assert _values(plan, "age=30+", "run") == pytest.approx([190 / 300])
    assert _values(plan, "age=30+", "design") == pytest.approx(
        [200 / 300, 180 / 300, 160 / 300, 220 / 300]
    )
    assert _values(plan, "age=30+", "seed") == pytest.approx([40 / 300])
    assert _values(plan, "sex=female", "run") == pytest.approx([190 / 300])
    assert _values(plan, "sex=female", "seed") == pytest.approx([190 / 300])


def test_every_further_seed_draws_every_donor_year_again():
    """Powers of 2 as weights show who is 30, in each year and draw."""
    first = {2010: 0, 2011: 8}
    donors = tuple(
        _acs(
            year,
            [_person(2 ** (n + k), 30, "F", year, 1, 1) for n in range(8)],
        )
        for year, k in first.items()
    )
    older = {
        (seed, year): sum(
            2 ** (n + k)
            for n, age in enumerate(
                attained_ages([30] * 8, _HALF_YOUNGER, year=year, seed=seed)
            )
            if age == 30
        )
        for seed in (1, 2, 3)
        for year, k in first.items()
    }
    assert len(set(older.values())) == 6
    shares = [
        (older[seed, 2010] + older[seed, 2011]) / (2**16 - 1)
        for seed in (1, 2, 3)
    ]
    plan = _plan(donors, ages=_HALF_YOUNGER, seeds=(1, 2, 3))
    assert _values(plan, "age=30+", "run") == shares[:1]
    assert _values(plan, "age=30+", "seed") == shares[1:]


def test_the_later_year_shows_its_other_draws():
    """The woman is 30 on the day under seed 1, and 29 under 2 and 3."""
    people = [
        {**row, "entry_year": row["entry_year"] + 2} for row in _ARRIVALS[2011]
    ]
    drawn = [
        attained_ages([30, 29], _HALF_YOUNGER, year=2013, seed=seed).tolist()
        for seed in (1, 2, 3)
    ]
    assert drawn == [[30, 29], [29, 29], [29, 28]]
    plan = _plan(ages=_HALF_YOUNGER, seeds=(1, 2, 3))
    done = _add(plan, _acs(2013, people))
    draws = done.later_draws
    assert draws.columns.tolist() == ["cell", "seed", "share"]
    assert draws["cell"].tolist() == [
        cell for cell in done.cells["cell"] for _ in range(2)
    ]
    assert draws["seed"].tolist() == [2, 3] * len(done.cells)
    shares = draws.groupby("cell")["share"].agg(list)
    assert _row(done, "age=30+")["reference"] == 0.75
    assert shares["age=30+"] == [0, 0]
    assert shares["age=0-29"] == [1, 1]
    assert _row(done, "sex=female")["reference"] == 0.75
    assert shares["sex=female"] == [0.75, 0.75]


def test_each_extra_draw_of_the_later_year_is_its_own():
    """Both women are 30 at the interview, and weigh 3 and 1."""
    drawn = [
        attained_ages([30, 30], _HALF_YOUNGER, year=2013, seed=seed).tolist()
        for seed in (1, 2, 3)
    ]
    assert drawn == [[30, 30], [29, 30], [29, 29]]
    women = [_person(weight, 30, "F", 2013, 1, 1) for weight in (3, 1)]
    done = _add(_plan(ages=_HALF_YOUNGER, seeds=(1, 2, 3)), _acs(2013, women))
    assert _row(done, "age=30+")["reference"] == 1
    draws = done.later_draws.loc[done.later_draws["cell"].eq("age=30+")]
    assert draws["seed"].tolist() == [2, 3]
    assert draws["share"].tolist() == [0.25, 0]


def test_the_later_year_draws_its_ages_under_the_first_seed():
    """Powers of 2 as weights show who is 30 in each draw."""
    people = [_person(2**n, 30, "F", 2012, 2**n, 2**n) for n in range(8)]
    shares = {}
    for seed in (1, 2):
        ages = attained_ages([30] * 8, _HALF_YOUNGER, year=2012, seed=seed)
        older = sum(2**n for n, age in enumerate(ages) if age == 30)
        shares[seed] = older / 255
    assert shares[1] != shares[2]
    later = _acs(2012, people)
    for seeds in ((1, 2), (2, 1)):
        done = _add(_plan(ages=_HALF_YOUNGER, seeds=seeds), later)
        assert _row(done, "age=30+")["reference"] == shares[seeds[0]]
        draws = done.later_draws
        (row,) = draws.loc[draws["cell"].eq("age=30+")].itertuples(index=False)
        assert (row.seed, row.share) == (seeds[1], shares[seeds[1]])


@pytest.mark.parametrize(
    "infants, seeds, shares",
    [
        ((3,), (1, 3, 4), (0.6, 0, 0)),
        ((3, 1), (1, 2, 5), (4 / 6, 1 / 3, 0.6)),
    ],
)
def test_a_share_without_age_moves_with_whoever_is_born(
    infants, seeds, shares
):
    """The only women are infants, beside a man who weighs 2."""
    people = [_person(w, 0, "F", 2013, w, w) for w in infants]
    people.append(_person(2, 40, "M", 2013, 2, 2))
    for seed, share in zip(seeds, shares, strict=True):
        ages = [0] * len(infants) + [40]
        drawn = attained_ages(ages, _HALF_YOUNGER, year=2013, seed=seed)
        born = drawn[:-1] == 0
        women = int(np.array(infants)[born].sum())
        assert women / (women + 2) == share
    acs = _acs(2013, people)
    plan = _plan((acs,), ages=_HALF_YOUNGER, seeds=seeds)
    assert _values(plan, "sex=female", "run") == [shares[0]]
    assert _values(plan, "sex=female", "seed") == list(shares[1:])
    done = _add(_plan(ages=_HALF_YOUNGER, seeds=seeds), acs)
    assert _row(done, "sex=female")["reference"] == shares[0]
    draws = done.later_draws.loc[done.later_draws["cell"].eq("sex=female")]
    assert draws["share"].tolist() == list(shares[1:])


# What the tables hold.


def test_the_two_tables_have_the_agreed_columns():
    plan = _plan()
    cells = plan.cells
    assert cells.columns.tolist() == [
        "cell",
        "family",
        "source_class",
        "measure",
        "reference",
        "reference_variance",
        "eligible",
        "reason",
    ]
    assert cells["cell"].is_unique
    assert cells["family"].tolist() == (
        ["age"] * 2
        + ["sex"] * 2
        + ["citizenship"] * 2
        + ["years_since_entry"] * 2
        + ["age|sex"] * 4
    )
    assert cells["source_class"].eq("survey").all()
    assert cells["measure"].eq("log_ratio").all()
    assert cells[["reference", "reference_variance"]].isna().all(axis=None)
    assert cells["eligible"].dtype == np.bool_

    values = plan.values
    assert values.columns.tolist() == ["cell", "source", "repeat", "value"]
    assert not values.duplicated(["cell", "source", "repeat"]).any()
    counts = values.groupby("cell")["source"].agg(lambda x: Counter(x))
    assert all(count == {"run": 1, "design": 4, "seed": 1} for count in counts)
    assert set(counts.index) == set(cells["cell"])


def test_the_result_adds_the_later_year_to_the_plan():
    plan = _plan()
    before = [frame.copy() for frame in (plan.cells, plan.support)]
    later = _acs(2012, _ARRIVALS[2012] + _OTHERS[1:])
    done = _add(plan, later)
    assert type(done) is ImmigrationCells
    assert (done.later_year, done.plan_sha256) == (2012, plan.sha256)
    assert done.donor_design == plan.donor_design
    assert_frame_equal(done.values, plan.values)
    for name in ("support", "left_out"):
        old, new = getattr(plan, name), getattr(done, name)
        assert_frame_equal(new.iloc[: len(old)], old)
        assert new["year"].iloc[len(old) :].eq(2012).all()
    assert len(done.support) == 3 * len(plan.cells)
    in_2012 = done.left_out.loc[done.left_out["year"].eq(2012)]
    assert in_2012["weight"].tolist() == [0, 100, 5, 20, 0]
    row = _support(done, "sex=female", 2012)
    assert (row["people"], row["share"]) == (1, 0.45)
    assert_frame_equal(plan.cells, before[0])
    assert_frame_equal(plan.support, before[1])


def test_results_are_frozen():
    plan = _plan()
    for result, name in ((plan, "sha256"), (_add(plan), "cells")):
        with pytest.raises(FrozenInstanceError):
            setattr(result, name, None)
    with pytest.raises(FrozenInstanceError):
        _RULE.years_back = 2


def test_a_name_keeps_the_order_of_its_pair():
    rule = replace(
        _RULE,
        age_starts=(0, 5, 6, 65),
        pairs=(("sex", "age"), ("citizenship", "years_since_entry")),
    )
    cells = _plan(rule=rule).cells
    names = cells["cell"].tolist()
    assert names[:4] == ["age=0-4", "age=5-5", "age=6-64", "age=65+"]
    assert "sex=female|age=65+" in names
    assert "citizenship=naturalized|years_since_entry=1" in names
    assert set(cells["family"].iloc[10:]) == {
        "sex|age",
        "citizenship|years_since_entry",
    }
    assert len(names) == 4 + 2 + 2 + 2 + 8 + 4


def test_a_rule_without_pairs_keeps_the_traits():
    plan = _plan(rule=replace(_RULE, pairs=(), age_starts=(0,)))
    assert plan.cells["cell"].iloc[0] == "age=0+"
    assert len(plan.cells) == 7


# Where a cell passes from set aside to eligible.


def _one_year(women, men, year=2011):
    """Give one donor year with a woman and a man, weight then replicates."""
    return (
        _acs(
            year,
            [
                _person(women[0], 40, "F", year, *women[1:]),
                _person(men[0], 20, "M", year, *men[1:]),
            ],
        ),
    )


def test_a_relative_error_at_the_limit_is_precise_enough():
    donors = _one_year((50, 75, 25), (50, 25, 75))
    assert _support(_plan(donors), "sex=female", 2011)["variance"] == 0.0625
    assert _reason(_plan(donors), "sex=female") is None
    stricter = replace(
        _RULE, maximum_relative_error=float(np.nextafter(0.5, 0))
    )
    assert _reason(_plan(donors, stricter), "sex=female") == "too_imprecise"


def _precise(weight, total, changes, *, factor, limit):
    """Say whether the women are precise enough, given each column's change."""
    women = _person(weight, 40, "F", 2011, *(weight + d for d in changes))
    rest = total - weight
    # Rounded, so that both print as decimals that add up to the total.
    others = (round(rest - change, 13) for change in changes)
    men = _person(rest, 20, "M", 2011, *others)
    rule = replace(_RULE, maximum_relative_error=limit)
    plan = _plan((_acs(2011, [women, men], factor=factor),), rule)
    return _reason(plan, "sex=female") is None


@pytest.mark.parametrize(
    "weight, change, columns, factor, limit",
    [
        (10, 1, 1, 1, 0.1),
        (50, 5, 80, 0.05, 0.2),
        (30, 9, 2, 0.5, 0.3),
        (70, 21, 2, 0.5, 0.3),
        (10, 7, 1, 1, 0.7),
        (30, 30, 1, 1, 1),
    ],
)
def test_the_limit_holds_exactly(weight, change, columns, factor, limit):
    """By hand: factor x columns x change^2 = (limit x weight)^2."""
    settings = {"factor": factor, "limit": limit}
    assert factor * columns * change**2 == pytest.approx((limit * weight) ** 2)
    assert _precise(weight, 100, [change] * columns, **settings)
    # One more in one column, in units a million times smaller.
    larger = [change * 10**6] * columns
    larger[0] += 1
    weight *= 10**6
    assert not _precise(weight, 10**8, larger, **settings)


@pytest.mark.parametrize(
    "women, men, factor, share",
    [
        ((2, 1, 3), (4, 5, 3), 0.5, 1 / 3),
        ((4, *(3, 5) * 40), (2, *(3, 1) * 40), 0.05, 2 / 3),
    ],
)
def test_an_error_of_half_the_share_meets_a_limit_of_half(
    women, men, factor, share
):
    """An error of 1/6 in two columns, and of 1/3 in eighty."""
    people = [
        _person(women[0], 40, "F", 2011, *women[1:]),
        _person(men[0], 20, "M", 2011, *men[1:]),
    ]
    donors = (_acs(2011, people, factor=factor),)
    cell = "sex=female"
    plan = _plan(donors)
    assert _support(plan, cell, 2011)["share"] == share
    assert _support(plan, cell, 2011)["variance"] == pytest.approx(
        share**2 / 4
    )
    assert _reason(plan, cell) is None
    tighter = float(np.nextafter(0.5, 0))
    stricter = replace(_RULE, maximum_relative_error=tighter)
    assert _reason(_plan(donors, stricter), cell) == "too_imprecise"


def test_an_error_just_above_the_limit_is_refused():
    """Half of the women's weight is 224, and the step is 1e-13."""
    settings = {"factor": 1, "limit": 0.5}
    below, above = 223.9999999999999, 224.0000000000001
    assert 448 + above == 672.0000000000001
    assert round(352 - above, 13) == 127.9999999999999
    assert 448 + below == 671.9999999999999
    assert round(352 - below, 13) == 128.0000000000001
    assert _precise(448, 800, [224], **settings)
    assert _precise(448, 800, [below], **settings)
    assert not _precise(448, 800, [above], **settings)


def test_a_limit_is_the_decimal_that_it_prints_as():
    """The women's relative error is 1/3, and no float prints as that."""
    donors = _one_year((3, 4, 2), (3, 2, 4))
    for limit, reason in (
        (0.3333333333333333, "too_imprecise"),
        (0.33333333333333337, None),
    ):
        rule = replace(_RULE, maximum_relative_error=limit)
        assert _reason(_plan(donors, rule), "sex=female") == reason


_LARGE = 100_000_000


@pytest.mark.parametrize("measured", [(), ("sex=female", "sex=male")])
@pytest.mark.parametrize("pooling", Pooling)
def test_a_spread_that_no_table_shows_stops_the_cell(pooling, measured):
    """The shares differ by 1/4e16, too little for two floats."""
    rule = replace(_RULE, pooling=pooling, difference_cells=measured)
    women = (_LARGE, _LARGE + 1, _LARGE + 1)
    men = (_LARGE + 1, _LARGE + 2, _LARGE + 2)
    plan = _plan(_one_year(women, men), rule)
    for cell in ("sex=female", "sex=male"):
        assert _support(plan, cell, 2011)["variance"] == pytest.approx(
            6.25e-34
        )
        (run,) = _values(plan, cell, "run")
        assert _values(plan, cell, "design") == [run] * 2
        assert _variance(plan, cell) == 0
        assert _reason(plan, cell) == "spread_lost_in_rounding"
    # One repeat that the table does show is enough.
    women, men = (*women[:2], 50_000_000), (*men[:2], 150_000_000)
    plan = _plan(_one_year(women, men), rule)
    assert _variance(plan, "sex=female") > 0
    assert _reason(plan, "sex=female") is None


def test_a_spread_that_the_pool_cancels_is_none():
    """Each replicate adds 2 women and 1 man to a pool of 4 and 2."""
    donors = (
        *_one_year((1, 3), (1, 2), 2010),
        *_one_year((3, 5), (1, 2), 2011),
    )
    for pooling, reason in (
        (Pooling.SUM_OF_WEIGHTS, "no_spread"),
        (Pooling.EQUAL_YEARS, None),
    ):
        plan = _plan(donors, replace(_RULE, pooling=pooling))
        for year in (2010, 2011):
            assert _support(plan, "sex=female", year)["variance"] > 0
        assert (_variance(plan, "sex=female") == 0) == (reason is not None)
        assert _reason(plan, "sex=female") == reason


@pytest.mark.parametrize("pooling", Pooling)
@pytest.mark.parametrize(
    "women, men", [(0.3, 0.1), (0.1, 0.2), (0.7, 0.1), (1.1, 2.3)]
)
def test_multiples_of_the_same_proportions_have_no_spread(women, men, pooling):
    """Each column is a decimal multiple of the first, written out."""
    times = (10, 20, 0.1, 1.7)
    replicates = [
        [float(Fraction(str(weight)) * Fraction(str(n))) for n in times]
        for weight in (women, men)
    ]
    people = [
        _person(women, 40, "F", 2011, *replicates[0]),
        _person(men, 20, "M", 2011, *replicates[1]),
    ]
    rule = replace(_RULE, pooling=pooling)
    plan = _plan((_acs(2011, people),), rule)
    done = _add(plan, _acs(2012, people))
    share = Fraction(str(women)) / (Fraction(str(women)) + Fraction(str(men)))
    for cell, exact in (("sex=female", share), ("sex=male", 1 - share)):
        assert _reason(plan, cell) == "no_spread"
        assert _support(plan, cell, 2011)["variance"] == 0
        assert _values(plan, cell, "run") == [float(exact)]
        assert _values(plan, cell, "design") == [float(exact)] * 4
        assert _variance(plan, cell) == 0
        assert _row(done, cell)["reference"] == float(exact)
        assert _row(done, cell)["reference_variance"] == 0


def test_a_small_spread_in_decimals_is_a_spread():
    people = [
        _person(0.1, 40, "F", 2011, 0.3000001, 0.3),
        _person(0.2, 20, "M", 2011, 0.6, 0.6),
    ]
    plan = _plan((_acs(2011, people),))
    assert _support(plan, "sex=female", 2011)["variance"] > 0
    assert _reason(plan, "sex=female") is None


def test_people_left_out_add_as_decimals():
    """Read as binary fractions, they add to 0.30000000000000004."""
    others = [
        _person(weight, 50, "M", None, 1, 1, **_NATIVE)
        for weight in (0.1, 0.1, 0.1)
    ]
    plan = _plan((_acs(2011, _ARRIVALS[2011] + others),))
    assert plan.left_out["weight"].tolist() == [0, 0.3, 0, 0, 0]


@pytest.mark.parametrize(
    "columns",
    [
        # The women's variance would show as 0, though they do have a spread.
        [(1e-300, 1e-300, 2e-300), (1, 1, 1), (1, 1, 1)],
        # Their second replicate share would show as infinity.
        [(1, 1, 1), (1, 1, -1), (1, 1, 1e-310)],
    ],
)
def test_a_number_that_no_table_can_show_is_refused(columns):
    people = [
        _person(weight, 40, sex, 2011, *replicates)
        for sex, (weight, *replicates) in zip("FMM", columns, strict=True)
    ]
    with pytest.raises(InvalidArrivalRecords, match="out of range"):
        _plan((_acs(2011, people),))


def test_every_donor_year_needs_the_minimum_of_people():
    second = _person(1, 50, "F", 2010, 1, 1)
    both = (
        _acs(2010, _ARRIVALS[2010] + [second]),
        _acs(2011, _ARRIVALS[2011] + [second]),
    )
    rule = replace(_RULE, minimum_people=2)
    assert _reason(_plan(both, rule), "sex=female") is None
    one = (_acs(2010, _ARRIVALS[2010]), both[1])
    assert _reason(_plan(one, rule), "sex=female") == "too_few_people"


def test_a_repeat_without_a_logarithm_stops_only_log_ratios():
    donors = _one_year((40, -10, 90), (60, 110, 10))
    rule = replace(_RULE, maximum_relative_error=2)
    plan = _plan(donors, rule)
    assert min(_values(plan, "sex=female", "design")) == pytest.approx(-0.1)
    assert _reason(plan, "sex=female") == "nonpositive_repeat"
    plan = _plan(donors, replace(rule, difference_cells=("sex=female",)))
    assert _reason(plan, "sex=female") is None
    measures = plan.cells.set_index("cell")["measure"]
    assert measures.pop("sex=female") == "difference"
    assert measures.eq("log_ratio").all()


def test_a_seed_that_empties_a_group_stops_its_log_ratio():
    donors = (_acs(2011, _ARRIVALS[2011]),)
    plan = _plan(donors, ages=_HALF_YOUNGER)
    assert _values(plan, "age=30+", "run") == [0.75]
    assert _values(plan, "age=30+", "seed") == [0]
    assert _reason(plan, "age=30+") == "nonpositive_repeat"


def test_a_child_not_yet_born_stays_out():
    baby = _person(30, 0, "F", 2010, 30, 30)
    donors = (_acs(2010, _ARRIVALS[2010] + [baby]),)
    plan = _plan(donors, ages=replace(_AGES, younger_share=1))
    last = plan.left_out.iloc[-1]
    assert last["reason"] == "not_born_at_reference_date"
    assert (last["people"], last["weight"]) == (1, 30)
    assert _values(plan, "sex=female", "run") == [0.4]


@pytest.mark.parametrize("seeds", [(0, 1), (1, 0)])
@pytest.mark.parametrize("share", [0.5, 1])
def test_a_child_who_had_arrived_had_been_born(seeds, share):
    """The child of weight 9 entered in the year before the interview."""
    child = _person(9, 0, "F", 2011, 9, 9)
    adult = _person(27, 20, "M", 2011, 27, 27)
    acs = _acs(2012, [child, adult])
    ages = replace(_AGES, younger_share=share)
    plan = _plan((acs,), ages=ages, seeds=seeds)
    assert plan.left_out["people"].tolist() == [0] * 5
    assert _values(plan, "sex=female", "run") == [0.25]
    assert _values(plan, "sex=female", "seed") == [0.25]
    draws = _add(_plan(ages=ages, seeds=seeds), acs).later_draws
    assert draws.loc[draws["cell"].eq("sex=female"), "share"].tolist() == [
        0.25
    ]


@pytest.mark.parametrize("seeds", [(0, 1), (1, 0)])
def test_a_boy_beside_a_woman_stays_under_every_seed(seeds):
    """Unlimited, seed 0 gives a share of women of 1, and seed 1 20/29."""
    people = [
        _person(20, 30, "F", 2012, 20, 20),
        _person(9, 0, "M", 2012, 9, 9),
    ]
    acs = _acs(2013, people)
    plan = _plan((acs,), ages=_HALF_YOUNGER, seeds=seeds)
    assert _values(plan, "sex=female", "run") == [20 / 29]
    assert _values(plan, "sex=female", "seed") == [20 / 29]
    done = _add(_plan(ages=_HALF_YOUNGER, seeds=seeds), acs)
    assert _row(done, "sex=female")["reference"] == 20 / 29


# Properties on invented files drawn with a fixed seed.


def _drawn_people(rng, year):
    """Draw a file whose first person is always a recent arrival."""
    count = int(rng.integers(5, 15))
    columns = int(rng.integers(1, 4))
    people = []
    for n in range(count):
        kind = "arrival" if n == 0 else rng.choice(["arrival", "any"])
        entry = int(rng.integers(year - 4, year + 1))
        changes = {
            "household": 10 * n + 3,
            "citizenship": str(rng.choice(["naturalized", "not_a_citizen"])),
        }
        weight = float(rng.integers(1, 200)) / 4
        if kind == "any":
            entry = None if rng.random() < 0.3 else entry
            if rng.random() < 0.5:
                changes |= _NATIVE
                weight = 0.0 if rng.random() < 0.2 else weight
        replicates = weight * rng.uniform(-0.05, 2, columns)
        if n == 0:
            entry, weight = year, 900.0
            replicates = rng.uniform(700, 1100, columns)
        age = int(rng.choice([0, 1, 17, 18, 29, 30, 31, 64, 65, 90]))
        age = 40 if n == 0 else age
        sex = str(rng.choice(["F", "M"]))
        people.append(_person(weight, age, sex, entry, *replicates, **changes))
    return people


#: Each part is short, so that a slow computer can run them one by one.
_IN_PARTS = pytest.mark.parametrize("part", range(4))


def _drawn_sets(part, count=50):
    rng = np.random.default_rng([20261224, part])
    traits = ["age", "sex", "citizenship", "years_since_entry"]
    for _ in range(count):
        years = rng.choice(range(2010, 2014), rng.integers(1, 4), False)
        files = {int(year): _drawn_people(rng, int(year)) for year in years}
        pair = tuple(str(name) for name in rng.choice(traits, 2, False))
        rule = replace(
            _RULE,
            years_back=int(rng.integers(0, 4)),
            age_starts=((0, 18, 30, 65), (0, 1), (0,))[rng.integers(3)],
            pairs=(pair,),
            pooling=list(Pooling)[rng.integers(2)],
        )
        younger = float(rng.choice([0, 0.3, 0.6]))
        ages = replace(_AGES, younger_share=younger)
        yield rng, files, rule, ages


def _age_label(age, starts):
    start = max(s for s in starts if s <= age)
    after = [s for s in starts if s > start]
    return f"{start}-{after[0] - 1}" if after else f"{start}+"


def _expected(year, people, rule, ages, seed):
    """Sort a file's people one by one, apart from the module."""
    attained = attained_ages(
        [row["age"] for row in people], ages, year=year, seed=seed
    ).tolist()
    left_out, arrivals = {}, []
    for row, age in zip(people, attained, strict=True):
        entry = row["entry_year"]
        if entry is not None and entry < year - row["age"]:
            # A year younger, they'd have been born after they entered.
            age = row["age"]
        recent = entry is not None and entry in range(
            year - rule.years_back, year + 1
        )
        if row["nativity"] == "native":
            reason = "native_recent_entry" if recent else "native"
        elif entry is None:
            reason = "entry_year_unknown"
        elif not recent:
            reason = "arrived_earlier"
        elif age < 0:
            reason = "not_born_at_reference_date"
        else:
            traits = {
                "age": _age_label(age, rule.age_starts),
                "sex": row["sex"],
                "citizenship": row["citizenship"],
                "years_since_entry": str(year - entry),
            }
            arrivals.append((traits, row))
            continue
        people_, weight = left_out.get(reason, (0, Fraction(0)))
        left_out[reason] = (
            people_ + 1,
            weight + Fraction(row["person_weight"]),
        )
    return left_out, arrivals


def _in_cell(traits, cell):
    return all(
        traits[name] == value
        for name, value in (part.split("=") for part in cell.split("|"))
    )


@_IN_PARTS
def test_arrivals_and_everybody_else_add_to_the_file(part):
    for _, files, rule, ages in _drawn_sets(part):
        donors = tuple(_acs(year, people) for year, people in files.items())
        plan = _plan(donors, rule, ages=ages)
        support = plan.support.set_index(["year", "cell"])
        for year, people in files.items():
            left_out, arrivals = _expected(year, people, rule, ages, 1)
            table = plan.left_out.loc[plan.left_out["year"].eq(year)]
            assert len(table) == 5
            for row in table.itertuples():
                counted, weight = left_out.get(row.reason, (0, 0))
                assert row.people == counted
                assert row.weight == float(weight)
            women_and_men = support.loc[
                [(year, "sex=female"), (year, "sex=male")], "people"
            ]
            assert women_and_men.sum() + table["people"].sum() == len(people)
            total = sum(Fraction(row["person_weight"]) for _, row in arrivals)
            for cell in plan.cells["cell"]:
                rows = [r for traits, r in arrivals if _in_cell(traits, cell)]
                weight = sum(Fraction(row["person_weight"]) for row in rows)
                found = support.loc[(year, cell)]
                assert found["people"] == len(rows)
                assert found["share"] == pytest.approx(float(weight / total))


@_IN_PARTS
def test_shares_add_up_in_every_repeat(part):
    for _, files, rule, ages in _drawn_sets(part):
        donors = tuple(_acs(year, people) for year, people in files.items())
        plan = _plan(donors, rule, ages=ages)
        table = plan.values.pivot(
            index="cell", columns=["source", "repeat"], values="value"
        )
        family = plan.cells.set_index("cell")["family"]
        sums = table.groupby(family).sum()
        assert np.allclose(sums, 1, rtol=0, atol=1e-9)
        pair = "|".join(rule.pairs[0])
        joint = table.loc[family.index[family.eq(pair)]]
        for place in (0, 1):
            single = joint.groupby(lambda c, p=place: c.split("|")[p]).sum()
            expected = table.loc[single.index]
            assert np.allclose(single, expected, rtol=0, atol=1e-9)


@_IN_PARTS
def test_the_order_of_rows_and_donor_years_changes_nothing(part):
    for rng, files, rule, ages in _drawn_sets(part):
        # Numbered households keep each person's draw when rows move.
        first = tuple(_acs(year, people) for year, people in files.items())
        second = tuple(
            _acs(year, [people[i] for i in rng.permutation(len(people))])
            for year, people in reversed(files.items())
        )
        one = _plan(first, rule, ages=ages)
        two = _plan(second, rule, ages=ages)
        assert one.sha256 == two.sha256
        assert one.donor_years == two.donor_years == tuple(sorted(files))
        for name in ("cells", "values", "support", "left_out"):
            assert_frame_equal(getattr(one, name), getattr(two, name))


# Independent comparisons.


def test_the_variance_of_dropping_one_person_is_the_textbook_one():
    """Equal weights give p(1 - p) / (n - 1), here 0.3 * 0.7 / 9."""
    n = 10
    people = [
        _person(
            5,
            40,
            "F" if i < 3 else "M",
            2011,
            *(0 if i == dropped else 5 for dropped in range(n)),
        )
        for i in range(n)
    ]
    plan = _plan((_acs(2011, people, factor=(n - 1) / n),))
    row = _support(plan, "sex=female", 2011)
    assert row["share"] == pytest.approx(0.3)
    assert row["variance"] == pytest.approx(0.3 * 0.7 / 9)
    assert _variance(plan, "sex=female") == pytest.approx(0.3 * 0.7 / 9)


def test_the_schedule_brings_in_the_run_share_of_women():
    rows = [(year, row) for year in (2010, 2011) for row in _ARRIVALS[year]]
    donor = pd.DataFrame(
        {
            "person_id": range(1, 5),
            "weight": [float(row["person_weight"]) for _, row in rows],
            "entry_age": [row["age"] for _, row in rows],
            "is_female": [row["sex"] == "female" for _, row in rows],
            "source_year": [year for year, _ in rows],
            "peinusyr": [row["entry_year"] for _, row in rows],
            "prcitshp": 5,
            "penatvty": 200,
            "foreign_born": True,
        }
    )
    schedule = build_entrant_schedule(
        donor, {2020: 3.0}, allocator=SyntheticPersonIdAllocator(1_000)
    )
    cohort = schedule.frames[2020]
    women = cohort.loc[cohort["sex"].eq("female"), "weight"].sum()
    assert women / cohort["weight"].sum() == pytest.approx(
        _values(_plan(), "sex=female", "run")[0]
    )


def _run_shares(files, rule, ages):
    """Share out the donors whom a run brings in, by the cells' names.

    The module that supplies them is a pull request of its own, so this
    skips until both have merged.
    """
    run = pytest.importorskip(
        "populace_dynamics.open_population.immigrant_families"
    )
    alone = {
        "relationship": "reference_person",
        "marital_status": "never_married",
    }
    window = run.ArrivalRule(rule.years_back, run.FamilyRule.LINKED, _INVENTED)
    families = tuple(
        run.immigrant_families(
            _acs(year, [{**row, **alone} for row in people]),
            window,
            age_rule=ages,
            seed=1,
        )
        for year, people in files.items()
    )
    donors = run.donor_rows(families, pooling=run.Pooling[rule.pooling.name])
    donors = donors.loc[donors["entry_age"] >= 0]
    traits = [
        {
            "age": _age_label(row.entry_age, rule.age_starts),
            "sex": "female" if row.is_female else "male",
            "citizenship": row.prcitshp.removeprefix("acs:"),
            "years_since_entry": str(
                row.source_year - int(row.peinusyr.removeprefix("acs:"))
            ),
        }
        for row in donors.itertuples()
    ]
    total = math.fsum(donors["weight"])

    def share(cell):
        inside = [_in_cell(person, cell) for person in traits]
        return math.fsum(donors.loc[inside, "weight"]) / total

    return share


@pytest.mark.parametrize("infant", [False, True])
@pytest.mark.parametrize(
    "pooling, women",
    [(Pooling.SUM_OF_WEIGHTS, 190 / 300), (Pooling.EQUAL_YEARS, 0.575)],
)
def test_a_run_pools_the_worked_people_in_the_same_way(pooling, women, infant):
    """An infant of the second year isn't born yet, so it doesn't count."""
    files = {year: _ARRIVALS[year] for year in (2010, 2011)}
    if infant:
        files[2011] = [*files[2011], _person(200, 0, "F", 2011, 200, 200)]
    rule = replace(_RULE, pooling=pooling)
    ages = replace(_AGES, younger_share=1)
    donors = tuple(_acs(year, people) for year, people in files.items())
    plan = _plan(donors, rule, ages=ages)
    share = _run_shares(files, rule, ages)
    for cell in plan.cells["cell"]:
        (here,) = _values(plan, cell, "run")
        assert share(cell) == pytest.approx(here, rel=1e-12)
    assert share("sex=female") == pytest.approx(women, rel=1e-12)


@_IN_PARTS
def test_a_run_pools_drawn_people_in_the_same_way(part):
    for _, files, rule, ages in _drawn_sets(part, 25):
        donors = tuple(_acs(year, people) for year, people in files.items())
        plan = _plan(donors, rule, ages=ages)
        share = _run_shares(files, rule, ages)
        for cell in plan.cells["cell"]:
            (here,) = _values(plan, cell, "run")
            assert share(cell) == pytest.approx(here, rel=1e-12)


# The recorded hash.


def test_a_recorded_hash_still_fits_the_same_plan():
    """Another number here makes every plan recorded before unusable."""
    assert _plan().sha256 == (
        "b68ab737818297905112d4d888704b80f5844313941fe3761556b647fac63936"
    )


@pytest.mark.parametrize(
    "changed",
    [
        {"rule": replace(_RULE, minimum_people=2)},
        {"rule": replace(_RULE, source=_PROPOSED)},
        {"rule": replace(_RULE, difference_cells=("sex=male",))},
        {"rule": replace(_RULE, set_aside=(_OTHER_HALF,))},
        {"rule": replace(_RULE, set_aside=(("sex=male", "thin"),))},
        {"ages": replace(_AGES, younger_share=1e-9)},
        {"seeds": (1, 3)},
        {"seeds": (2, 1)},
        {"donors": (_acs(2010, _ARRIVALS[2010] + _OTHERS[1:]), _donors()[1])},
    ],
)
def test_the_hash_covers_every_choice_and_the_people_left_out(changed):
    assert _plan(**changed).sha256 != _plan().sha256


def _nudged(plan, name, column):
    """Change one number of one table by the smallest step."""
    frame = getattr(plan, name).copy()
    old = frame[column].iat[0]
    new = old + 1 if isinstance(old, np.integer) else np.nextafter(old, 2)
    frame.loc[0, column] = new
    return replace(plan, **{name: frame})


@pytest.mark.parametrize(
    "name, column",
    [
        ("values", "value"),
        ("support", "people"),
        ("support", "variance"),
        ("left_out", "weight"),
    ],
)
def test_a_plan_with_one_changed_value_is_not_the_recorded_one(name, column):
    plan = _plan()
    changed = _nudged(plan, name, column)
    with pytest.raises(PlanNotRecorded):
        _add(changed)


def test_only_the_recorded_plan_takes_the_later_year():
    plan = _plan()
    cells = plan.cells.copy()
    cells.loc[cells["cell"].eq("sex=male"), "eligible"] = True
    odd = plan.cells.assign(reason=[object()] * len(plan.cells))
    for other, recorded in (
        (plan, "0" * 64),
        (plan, None),
        (plan, pd.NA),
        (plan, math.nan),
        (plan, True),
        (plan, plan.sha256.encode()),
        (plan, _plan(seeds=(1, 3)).sha256),
        (replace(plan, cells=cells), plan.sha256),
        (replace(plan, cells=odd), plan.sha256),
        (replace(plan, cells=None), plan.sha256),
        (replace(plan, seeds=(2, 1)), plan.sha256),
        (replace(plan, sha256="0" * 64), plan.sha256),
        (replace(plan, sha256=pd.NA), plan.sha256),
        (replace(plan, sha256=pd.NA), pd.NA),
        (replace(plan, sha256=None), None),
        (None, plan.sha256),
    ):
        with pytest.raises(PlanNotRecorded, match="PLAN_NOT_RECORDED"):
            add_later_year(
                other,
                _acs(2012, _ARRIVALS[2012]),
                recorded_sha256=recorded,
            )


# Refusals.


@pytest.mark.parametrize(
    "changes",
    [
        {"years_back": -1},
        {"years_back": 1.0},
        {"years_back": True},
        {"age_starts": ()},
        {"age_starts": (1, 30)},
        {"age_starts": (0, 30, 30)},
        {"age_starts": (0, 40, 30)},
        {"age_starts": (0, 30.5)},
        {"age_starts": "0"},
        {"age_starts": 0},
        {"pairs": (("age", "sex"), ("age", "sex"))},
        {"pairs": (("age", "sex"), ("sex", "age"))},
        {"pairs": (("age", "age"),)},
        {"pairs": (("age", "marital_status"),)},
        {"pairs": (("age", "sex", "citizenship"),)},
        {"pairs": ("age", "sex")},
        {"pairs": (("age", ["sex"]),)},
        {"pairs": None},
        {"pooling": "sum_of_weights"},
        {"pooling": None},
        {"minimum_people": 0},
        {"minimum_people": 1.5},
        {"minimum_people": True},
        {"maximum_relative_error": 0},
        {"maximum_relative_error": -0.1},
        {"maximum_relative_error": math.nan},
        {"maximum_relative_error": math.inf},
        {"maximum_relative_error": "0.5"},
        {"maximum_relative_error": True},
        {"maximum_relative_error": np.nan},
        {"maximum_relative_error": None},
        {"difference_cells": ("sex=other",)},
        {"difference_cells": ("sex=female|age=30+",)},
        {"difference_cells": ("sex=male", "sex=male")},
        {"difference_cells": "sex=male"},
        {"difference_cells": ([],)},
        {"set_aside": (("sex=other", "a reason"),)},
        {"set_aside": (("sex=male", "one"), ("sex=male", "two"))},
        {"set_aside": (("sex=male", ""),)},
        {"set_aside": (("sex=male", " "),)},
        {"set_aside": (("sex=male", None),)},
        {"set_aside": ((["sex=male"], "a reason"),)},
        {"set_aside": (("sex=male",),)},
        {"set_aside": ("sex=male", "a reason")},
        {"set_aside": None},
        {"source": None},
        {"source": "invented"},
    ],
)
def test_a_malformed_rule_is_refused(changes):
    with pytest.raises(
        InvalidImmigrationCellRule, match="INVALID_IMMIGRATION_CELL_RULE"
    ):
        replace(_RULE, **changes)


@pytest.mark.parametrize(
    "limit",
    [
        Fraction(1, 3),
        Fraction(1, 2),
        np.float32(0.7),
        np.float64(0.5),
        np.int64(1),
        Decimal("0.5"),
        "0.5",
        True,
        np.True_,
    ],
)
def test_a_limit_of_another_type_is_refused_by_name(limit):
    """Read as a float, some of these would be another number."""
    name = type(limit).__name__
    with pytest.raises(InvalidImmigrationCellRule, match=f"not {name}$"):
        replace(_RULE, maximum_relative_error=limit)


def test_every_field_of_the_rule_is_required():
    for name in _RULE.__slots__:
        fields = {n: getattr(_RULE, n) for n in _RULE.__slots__ if n != name}
        with pytest.raises(TypeError, match=name):
            ImmigrationCellRule(**fields)


@pytest.mark.parametrize(
    "seeds", [(), (1,), (1, 1), (1, -2), (1, 2.0), (1, True), 12, None, "12"]
)
def test_malformed_seeds_are_refused(seeds):
    with pytest.raises(InvalidImmigrationCellRule):
        _plan(seeds=seeds)


def test_other_objects_are_not_rules():
    with pytest.raises(InvalidImmigrationCellRule):
        _plan(rule=None)
    with pytest.raises(InvalidAttainedAgeRule):
        _plan(ages=None)


@pytest.mark.parametrize(
    "month, day, older",
    [(7, 1, 0.2), (12, 31, 0.2), (7, 1, 0), (12, 30, 0), (1, 31, 0)],
)
def test_ages_that_no_run_can_bring_in_are_refused(month, day, older):
    ages = AttainedAgeRule(month, day, 0, older, _INVENTED)
    with pytest.raises(
        InvalidImmigrationCellRule, match="31 December before the survey year"
    ):
        _plan(ages=ages)


def test_unusable_donor_years_are_refused():
    first, second = _donors()
    people = _ARRIVALS[2011]
    for donors in (
        (),
        None,
        first,
        (first, None),
        (first, first),
        (first, second, _acs(2011, people)),
        (first, _acs(2011, people, factor=0.25)),
        (first, _acs(2011, people, source=_PROPOSED)),
    ):
        with pytest.raises(InvalidDonorYears, match="INVALID_DONOR_YEARS"):
            plan_cells(donors, _RULE, age_rule=_AGES, seeds=(1, 2))


def test_donor_years_may_have_different_numbers_of_columns():
    people = [
        {**row, "replicates": (*row["replicates"], row["person_weight"])}
        for row in _ARRIVALS[2011]
    ]
    plan = _plan((_donors()[0], _acs(2011, people)))
    assert plan.donor_design == ReplicateDesign(5, 0.5, _INVENTED)
    assert len(_values(plan, "sex=female", "design")) == 5
    assert _variance(plan, "sex=female") == pytest.approx(1 / 90)


def test_the_later_year_comes_after_every_donor_year():
    plan = _plan()
    for later in (
        _acs(2011, _ARRIVALS[2011]),
        _acs(2010, _ARRIVALS[2010]),
        _acs(2009, [_person(9, 40, "F", 2009, 8, 9)]),
        "2012",
    ):
        with pytest.raises(InvalidDonorYears):
            _add(plan, later)


def test_the_later_year_keeps_its_own_design():
    """Its three columns count by its own factor, not by the donors'."""
    people = [
        {**row, "replicates": (*row["replicates"], row["person_weight"])}
        for row in _ARRIVALS[2012]
    ]
    done = _add(_plan(), _acs(2012, people, factor=0.25))
    variance = _row(done, "sex=female")["reference_variance"]
    assert variance == pytest.approx(0.25 * (0.05**2 + 0.05**2))
    assert _support(done, "sex=female", 2012)["variance"] == variance
    assert done.donor_design == ReplicateDesign(4, 0.5, _INVENTED)


def _shifted(year):
    """Move the later year's invented people to another year."""
    people = [
        {**row, "entry_year": row["entry_year"] + year - 2012}
        for row in _ARRIVALS[2012]
    ]
    return _acs(year, people)


@pytest.mark.parametrize("year", [2014, 2018, 2019, 2022])
def test_a_holdout_year_is_no_donor(year):
    with pytest.raises(HoldoutReadRefused):
        _plan((*_donors(), _shifted(year)))


def test_a_holdout_year_between_open_ones_is_no_donor():
    with pytest.raises(HoldoutReadRefused):
        _plan((*_donors(), _shifted(2014), _shifted(2015)))


def _frozen_plan(rule=_FROZEN, ages=_FROZEN):
    return _plan(
        rule=replace(_RULE, source=rule), ages=replace(_AGES, source=ages)
    )


def test_the_holdout_opens_for_its_own_gate_and_frozen_rules():
    done = _add(_frozen_plan(), _shifted(2014), lock=_LOCK)
    assert done.later_year == 2014
    assert _row(done, "sex=female")["reference"] == pytest.approx(0.45)


@pytest.mark.parametrize(
    "year, lock, sources",
    [
        (2014, None, {}),
        (2014, replace(_LOCK, gate="gate_pop"), {}),
        (2014, "gate_imm", {}),
        (2014, _LOCK, {"rule": _PROPOSED}),
        (2014, _LOCK, {"ages": _PROPOSED}),
        (2014, _LOCK, {"rule": _INVENTED}),
        (2018, _LOCK, {}),
        (2019, _LOCK, {}),
        (2019, replace(_LOCK, gate="gate_pop"), {}),
        (2022, _LOCK, {}),
    ],
)
def test_the_holdout_stays_shut_otherwise(year, lock, sources):
    with pytest.raises(HoldoutReadRefused):
        _add(_frozen_plan(**sources), _shifted(year), lock=lock)


@pytest.mark.parametrize(
    "changes",
    [
        {"sex": "woman"},
        {"nativity": "foreign"},
        {"citizenship": "citizen"},
        {"nativity": "native"},
        {"citizenship": "citizen_by_birth"},
        {**_NATIVE, "sex": "woman"},
        {**_NATIVE, "citizenship": "naturalized"},
        {"entry_year": 2013},
        {**_NATIVE, "entry_year": 2013},
        {"person_weight": 0},
        {"replicates": (-1000, 30)},
        {"replicates": (50, -1000)},
        {"replicates": (50, -60)},
    ],
)
def test_unusable_records_are_refused_in_either_year(changes):
    """The last case adds to exactly 0 with the other arrival's 60."""
    plan = _plan()
    row = _person(40, 34, "F", 2010, 50, 30)
    other = _person(60, 12, "M", 2010, 50, 60)
    broken = [{**row, **changes}, other]
    with pytest.raises(InvalidArrivalRecords, match="INVALID_ARRIVAL_RECORDS"):
        _plan((_acs(2010, broken),))
    broken = [{**row, "entry_year": 2012, **changes}]
    with pytest.raises(InvalidArrivalRecords):
        _add(plan, _acs(2012, [*broken, {**other, "entry_year": 2012}]))


def test_unusable_records_in_a_second_donor_year_are_refused():
    woman, man = _ARRIVALS[2011]
    broken = _acs(2011, [{**woman, "sex": "woman"}, man])
    with pytest.raises(InvalidArrivalRecords):
        _plan((_donors()[0], broken))


def test_a_year_without_recent_arrivals_is_refused():
    with pytest.raises(InvalidArrivalRecords):
        _plan((_donors()[0], _acs(2011, _OTHERS)))


def test_a_seed_that_leaves_no_arrivals_is_refused():
    babies = [_person(40, 0, "F", 2011, 40, 40)]
    draws = [
        attained_ages([0], _HALF_YOUNGER, year=2011, seed=seed)[0]
        for seed in (1, 2)
    ]
    assert draws == [0, -1]
    with pytest.raises(InvalidArrivalRecords):
        _plan((_acs(2011, babies),), ages=_HALF_YOUNGER)


@pytest.mark.parametrize("seeds", [(1, 2), (2, 1)])
def test_a_replicate_needs_a_total_under_every_seed(seeds):
    """Under seed 2 the adult is alone, whose first replicate is 0."""

    def people(year):
        for seed, age in ((1, 0), (2, -1)):
            drawn = attained_ages([0, 40], _HALF_YOUNGER, year=year, seed=seed)
            assert drawn[0] == age
        infant = _person(2, 0, "F", year, 1, 1)
        return [infant, _person(1, 40, "M", year, 0, 1)]

    with pytest.raises(InvalidArrivalRecords, match="2011.*under seed 2"):
        _plan((_acs(2011, people(2011)),), ages=_HALF_YOUNGER, seeds=seeds)
    plan = _plan(ages=_HALF_YOUNGER, seeds=seeds)
    with pytest.raises(InvalidArrivalRecords, match="2013.*under seed 2"):
        _add(plan, _acs(2013, people(2013)))
    # Where everybody keeps the age, the same people are no fault.
    _plan((_acs(2011, people(2011)),), seeds=seeds)
    _add(_plan(seeds=seeds), _acs(2013, people(2013)))


def test_ordinary_people_who_stay_out_are_no_fault():
    """A native may weigh nothing, and others' replicates may be negative."""
    others = [
        _person(0, 40, "F", None, 0, 0, **_NATIVE),
        _person(20, 60, "M", 1960, -900, -900),
    ]
    plan = _plan((_acs(2011, _ARRIVALS[2011] + others),))
    assert _values(plan, "sex=female", "run") == [0.75]


def test_each_refusal_has_its_own_code():
    refusals = (
        InvalidImmigrationCellRule,
        InvalidDonorYears,
        InvalidArrivalRecords,
        PlanNotRecorded,
    )
    assert all(issubclass(kind, OpenPopulationError) for kind in refusals)
    codes = {kind.code for kind in refusals} | {OpenPopulationError.code}
    assert len(codes) == 5


def test_no_file_is_opened(monkeypatch):
    donors, later = _donors(), _acs(2012, _ARRIVALS[2012])

    def refuse(*args, **kwargs):
        raise AssertionError("the module opened a file")

    with monkeypatch.context() as patch:
        for place, name in ((builtins, "open"), (io, "open"), (Path, "open")):
            patch.setattr(place, name, refuse)
        plan = _plan(donors)
        done = _add(plan, later)
    assert type(plan) is CellPlan and type(done) is ImmigrationCells
