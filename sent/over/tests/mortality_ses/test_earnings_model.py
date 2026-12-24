"""The earnings table and groups in the real engine, on invented numbers."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.data import tr2026
from populace_dynamics.engine.di_entitlement_rates import DIEntitlementSpec
from populace_dynamics.mortality_ses import UnclassifiedValueError
from populace_dynamics.mortality_ses.earnings_groups import rank_people
from populace_dynamics.mortality_ses.earnings_model import (
    COLUMNS,
    add_mortality_categories,
    average_wages,
    earnings_mortality,
    earnings_specification,
    trustees_mortality,
)
from populace_dynamics.mortality_ses.earnings_ratios import (
    RUNS,
    engine_tables,
    read_printed_copy,
    sorting_sizes,
)

AWKWARD = Path(__file__).with_name("invented_earnings_print.csv")
SEXES = ("female", "male")


@pytest.fixture(scope="module")
def copy():
    return read_printed_copy(AWKWARD, source="invented")


@pytest.fixture(scope="module")
def tables(copy):
    return engine_tables(copy)


def in_force(table, year):
    """The rows that hold in ``year``, one for every single age."""
    listed = max(y for y in table["year"].unique() if y <= year)
    rows = table.loc[table["year"] == listed].copy()
    rows["age"] = [
        range(low, high + 1)
        for low, high in zip(rows["age_lower"], rows["age_upper"], strict=True)
    ]
    return rows.explode("age").astype({"age": int})


def made_up_people(tables, run, year):
    """At each sex and age: groups at their sizes, none, and the disabled.

    Half of the disabled have a converted benefit, and all of them have a
    group from before.
    """
    sizes = in_force(tables.sizes[run], year)
    youngest = sizes.loc[sizes["age"] == 62]
    below = pd.concat([youngest.assign(age=age) for age in range(62)])
    grouped = pd.concat([sizes, below])[["sex", "age", "group", "size"]]
    grouped = grouped.assign(weight=0.80 * grouped["size"], standing="group")
    cells = grouped[["sex", "age"]].drop_duplicates()
    frame = pd.concat(
        [
            grouped,
            cells.assign(group="none", weight=0.15, standing="none"),
            cells.assign(group="1", weight=0.025, standing="entitled"),
            cells.assign(group="1", weight=0.025, standing="converted"),
        ],
        ignore_index=True,
    )
    return frame.assign(
        birth_year=year - 1 - frame["age"],
        di_entitled=frame["standing"].eq("entitled"),
        di_conversion_year=np.where(
            frame["standing"].eq("converted"), year - 1, np.nan
        ),
        earnings_group=frame["group"],
        education_mortality="not_modeled",
        race_mortality="not_modeled",
    )


@pytest.mark.parametrize("run", RUNS)
@pytest.mark.parametrize("year", [2010, 2017, 2041, 2100])
def test_the_engine_gives_every_group_its_ratio(tables, run, year):
    frame = made_up_people(tables, run, year)
    log = {}
    model = earnings_mortality(
        tables.coefficients[run],
        weight_column="weight",
        di_configuration=DIEntitlementSpec(),
        baseline=trustees_mortality(year, year),
        cell_log=log,
    )
    chance = model(frame, SimpleNamespace(year=year))
    trustees = np.empty(len(frame))
    for sex in SEXES:
        rows = frame["sex"].eq(sex).to_numpy()
        age = np.minimum(frame["age"].to_numpy()[rows], 119)
        trustees[rows] = tr2026.death_probability(year, sex)[age]
    numbers = in_force(tables.coefficients[run], year)
    numbers = numbers.loc[numbers["dimension"] == "lifetime_earnings"]
    ratio = np.exp(
        frame.merge(
            numbers.rename(columns={"category": "group"}),
            on=["sex", "age", "group"],
            how="left",
            validate="m:1",
        )["log_relative_risk"].to_numpy()
    )
    disabled = frame["standing"].isin(["entitled", "converted"]).to_numpy()
    np.testing.assert_array_equal(chance[disabled], trustees[disabled])
    # Where a group's chance would pass 1 the engine spreads the rest.
    target = pd.Series(np.where(disabled, 0, trustees * ratio))
    reaches_one = target.groupby([frame["sex"], frame["age"]]).transform("max")
    kept = ~disabled & (reaches_one < 1).to_numpy()
    assert kept.mean() > 0.6
    np.testing.assert_allclose(chance[kept], target[kept], rtol=1e-12)
    cells = log[year]
    np.testing.assert_allclose(
        cells["applied_expected_deaths"],
        cells["baseline_expected_deaths"],
        rtol=1e-9,
    )


def test_the_specification_has_three_dimensions_and_refuses(tables):
    specification = earnings_specification(tables.coefficients["main"])
    assert specification.unclassified_rule == "refuse"
    found = {
        d.name: (d.column, d.categories, d.reference)
        for d in specification.dimensions
    }
    assert found == {
        "lifetime_earnings": (
            "earnings_group",
            ("1", "2", "3", "4", "5", "none"),
            "none",
        ),
        "education": ("education_mortality", ("not_modeled",), "not_modeled"),
        "race_hispanic_origin": (
            "race_mortality",
            ("not_modeled",),
            "not_modeled",
        ),
    }


def test_age_120_takes_the_trustees_chance_at_119():
    model = trustees_mortality(2050, 2051)
    assert model.years == (2050, 2051)
    for sex in SEXES:
        printed = tr2026.death_probability(2050, sex)
        ours = model.qx_by_year[2050][sex]
        np.testing.assert_array_equal(ours[:120], printed)
        assert ours[120] == printed[119]


def test_years_outside_the_table_are_refused():
    for first, last in ((2009, 2010), (2100, 2101), (2020, 2019)):
        with pytest.raises(ValueError, match="2010-2100"):
            trustees_mortality(first, last)


def test_wages_reach_from_the_first_birth_year_to_the_last():
    wages = average_wages()
    assert set(range(1917 + 60, 2100 - 63 + 60 + 1)) <= set(wages)


def test_from_sorting_to_the_chance_of_dying(copy, tables):
    rng = np.random.default_rng(8)
    count = 3000
    people = pd.DataFrame(
        {
            "person_id": np.arange(count),
            "birth_year": rng.integers(1905, 1975, count),
            "sex": rng.choice(SEXES, count),
            "aime": rng.integers(100, 9000, count).astype(float),
            "insured": rng.random(count) < 0.9,
            "disability": rng.random(count) < 0.1,
            "weight": rng.random(count) + 0.5,
            "alive": True,
        }
    )
    groups = None
    for year in (2010, 2011, 2012):
        groups = rank_people(
            people,
            year,
            sizes=sorting_sizes(copy),
            wages=average_wages(),
            before=groups,
        )
    frame = people[["person_id", "birth_year", "sex", "weight"]]
    frame = frame.assign(age=2012 - 1 - frame["birth_year"])
    ready = add_mortality_categories(frame, groups)
    assert "earnings_group" not in frame
    assert set(COLUMNS.values()) <= set(ready.columns)
    baseline = trustees_mortality(2012, 2012)
    model = earnings_mortality(
        tables.coefficients["main"], weight_column="weight", baseline=baseline
    )
    context = SimpleNamespace(year=2012)
    chance, cells = model.evaluate(ready, context)
    average = baseline(ready, context)
    young = ready["age"].to_numpy() < 62
    np.testing.assert_allclose(chance[young], average[young], rtol=1e-12)
    assert not np.allclose(chance[~young], average[~young], rtol=1e-3)
    assert not cells["infeasible"].any()
    # Somebody of 62 or more who was never sorted stops the run.
    person = ready.index[ready["age"] == 70][0]
    ready.loc[person, "person_id"] = count
    unsorted = add_mortality_categories(ready, groups)
    with pytest.raises(UnclassifiedValueError):
        model(unsorted, context)
