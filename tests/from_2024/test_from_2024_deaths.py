"""The deaths step, on invented people, alone and in the gate's loop."""

from __future__ import annotations

import warnings
from dataclasses import replace
from functools import partial
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.data.life_table import period_life_table
from populace_dynamics.engine.di_entitlement import (
    DI_STATE_COLUMNS,
    prepare_opening_di_state,
)
from populace_dynamics.engine.di_entitlement_rates import (
    DIEntitlementRates,
    DIEntitlementSpec,
    load_di_entitlement_rates,
)
from populace_dynamics.engine.loop import PeriodContext, PeriodModules
from populace_dynamics.engine.rng import ProjectionRNGRegistry
from populace_dynamics.engine.steps import advance_age
from populace_dynamics.from_2024.deaths import death_step
from populace_dynamics.from_2024.yearly_tables import (
    LAST_AGE,
    MissingFigureError,
    YearlyTables,
    chance_of_death,
)
from populace_dynamics.open_population.exits import no_marital_transitions
from populace_dynamics.open_population.gates import GateRunRequest, run_gate

SEXES = ("female", "male")
AGES = np.arange(LAST_AGE + 1)
PARAMETERS = SimpleNamespace(wage_base={}, pe_us_revision="none")


@pytest.fixture(scope="module")
def published() -> YearlyTables:
    return YearlyTables.published(PARAMETERS)


@pytest.fixture(scope="module")
def rates() -> DIEntitlementRates:
    return load_di_entitlement_rates()


def flat_tables(chance: float, years=(2025, 2026, 2027)) -> YearlyTables:
    return YearlyTables.invented(
        death_probability={
            (year, sex): np.full(120, chance)
            for year in years
            for sex in SEXES
        }
    )


def people(
    age, sex, *, weight=1.0, disabled=False, year=2024, numbers=None
) -> pd.DataFrame:
    """One row a person, aged ``age`` on 31 December of ``year``."""
    age = np.asarray(age, dtype=np.int64)
    n = len(age)
    entitled = np.broadcast_to(np.asarray(disabled, dtype=bool), n)
    return pd.DataFrame(
        {
            "person_id": np.arange(1, n + 1) if numbers is None else numbers,
            "year": year,
            "age": age,
            "sex": np.broadcast_to(np.asarray(sex, dtype=object), n),
            "birth_year": year - age,
            "weight": np.broadcast_to(np.asarray(weight, dtype=float), n),
            "di_entitled": entitled,
            "di_award_year": pd.array([pd.NA] * n, dtype="Int64"),
            "di_award_age": pd.array([pd.NA] * n, dtype="Int64"),
            "di_recovery_year": pd.array([pd.NA] * n, dtype="Int64"),
            "di_conversion_year": pd.array([pd.NA] * n, dtype="Int64"),
            "di_converted": np.zeros(n, dtype=bool),
            "di_event": "opening",
        }
    )


def context(
    frame: pd.DataFrame, *, last: int = 2025, draw: int = 0
) -> PeriodContext:
    """The loop's context for the year after the frame's, in a run to last."""
    start = int(frame["year"].iloc[0])
    ordinals = {p: i for i, p in enumerate(sorted(frame["person_id"]))}
    return PeriodContext(
        period_index=1,
        year=start + 1,
        draw_index=draw,
        metadata={},
        rng_registry=ProjectionRNGRegistry(draw, last - start),
        person_ordinals=ordinals,
    )


def step(frame, tables, rates, *, last=2025, draw=0):
    """The survivors, the deaths and the cells of one year."""
    deaths, cells = {}, {}
    survivors = death_step(
        frame,
        context(frame, last=last, draw=draw),
        np.random.default_rng(0),
        tables=tables,
        rates=rates,
        death_log=deaths,
        cell_log=cells,
    )
    year = int(frame["year"].iloc[0]) + 1
    return survivors, deaths[year], cells[year]


def crowd(seed: int, each: int = 40) -> pd.DataFrame:
    """``each`` people of every age from 50 to 89 and both sexes, mixed up.

    In each cell up to age 65 one is a disabled worker: few enough, among 40,
    that the rest can make the cell's deaths match the table.
    """
    rng = np.random.default_rng(seed)
    cells = [
        (age, sex, k)
        for age in range(50, 90)
        for sex in SEXES
        for k in range(each)
    ]
    age, sex, k = zip(
        *[cells[i] for i in rng.permutation(len(cells))], strict=True
    )
    age = np.array(age)
    return people(
        age,
        sex,
        weight=rng.uniform(500, 1500, len(age)),
        disabled=(age < 66) & (np.array(k) == 0),
    )


# --- expected deaths ----------------------------------------------------


@pytest.mark.parametrize("year", [2025, 2026, 2027])
def test_expected_deaths_are_chance_times_weight(published, rates, year):
    """In every cell of age and sex, disabled workers or not."""
    frame = crowd(1)
    frame["year"] = year - 1
    frame["birth_year"] = year - 1 - frame["age"]
    survivors, _, cells = step(frame, published, rates, last=year)
    weight = frame.groupby(["sex", "age"])["weight"].sum()
    disabled = frame[frame["di_entitled"]].groupby(["sex", "age"]).size()
    assert len(cells) == len(weight) == 80 and len(disabled) == 32
    for row in cells.itertuples():
        assert row.band_lower == row.band_upper
        chance = published.death_rate(year, row.band_lower, row.sex)
        expected = chance * weight[row.sex, row.band_lower]
        assert row.expected_deaths_population_model == pytest.approx(expected)
        assert row.expected_deaths_applied == pytest.approx(expected)
        assert row.unmatched_deaths == pytest.approx(0, abs=1e-6)
    assert set(survivors["person_id"]) < set(frame["person_id"])


def test_a_stationary_population_loses_the_tables_deaths(published, rates):
    """``L`` people at each age lose ``L[0]`` in the year; see the tables."""
    lived, exact_age = [], 0.0
    for sex in SEXES:
        table = published.death_tables[2025, sex]
        lived.append(period_life_table(table.probability, f0=table.f0).Lx)
        exact_age += (lived[-1] * np.array(table.probability)).sum()
    frame = people(
        np.tile(AGES, 2), np.repeat(SEXES, 120), weight=np.concatenate(lived)
    )
    _, _, cells = step(frame, published, rates)
    total = lived[0][0] + lived[1][0]
    assert cells["expected_deaths_applied"].sum() == pytest.approx(total)
    assert exact_age < 0.97 * total


def test_drawn_deaths_are_near_the_expected(published, rates):
    frame = people(np.repeat([70, 80, 90], 1500), "female")
    _, deaths, cells = step(frame, published, rates)
    drawn = deaths.groupby("start_age").size().to_numpy()
    expected = cells["expected_deaths_applied"].to_numpy()
    chance = expected / 1500
    assert (abs(drawn - expected) < 4 * np.sqrt(expected * (1 - chance))).all()


def test_with_no_chance_nobody_dies_and_with_certainty_everybody(rates):
    frame = crowd(2, 5)
    alive, deaths, _ = step(frame, flat_tables(0.0), rates)
    assert deaths.empty
    pd.testing.assert_frame_equal(alive[frame.columns], frame)
    gone, deaths, _ = step(frame, flat_tables(1.0), rates)
    assert gone.empty and len(deaths) == len(frame)


# --- disabled workers ---------------------------------------------------


def test_disabled_workers_keep_their_studys_rates(rates):
    """When the year's table is the study's own, so are the rates.

    The study's rates are for people of an age at the last birthday, half a
    year older on average. This year's chance is too, so the table that it's
    divided by has to be put at the same half year.
    """
    base = rates.population_reference_death
    tables = YearlyTables.invented(
        death_probability={
            (2025, sex): base[i, :120] for i, sex in enumerate(SEXES)
        }
    )
    ages = np.repeat(np.arange(30, 65), 40)
    disabled = np.arange(len(ages)) % 40 == 0
    for i, sex in enumerate(SEXES):
        frame = people(ages, sex, disabled=disabled)
        _, _, cells = step(frame, tables, rates)
        own = cells["expected_deaths_di_origin"] / cells["di_origin_weight"]
        np.testing.assert_allclose(
            own, rates.death_attained[i, cells["band_lower"]], rtol=1e-9
        )


def test_disabled_rates_move_with_the_population_table(published, rates):
    ages = np.repeat(np.arange(40, 65), 40)
    disabled = np.arange(len(ages)) % 40 == 0
    _, _, cells = step(
        people(ages, "male", disabled=disabled), published, rates
    )
    own = cells["expected_deaths_di_origin"] / cells["di_origin_weight"]
    then = chance_of_death(rates.population_reference_death[1], f0=0.5)
    now = published.death_tables[2025, "male"].chance
    at = cells["band_lower"].to_numpy()
    np.testing.assert_allclose(
        own, rates.death_attained[1, at] * now[at] / then[at], rtol=1e-9
    )


def converted(age, sex, *, each: int = 100) -> pd.DataFrame:
    """``each`` people of every age, one of them once a disabled worker."""
    ages = np.repeat(age, each)
    since = np.where(np.arange(len(ages)) % each == 0, 2000, np.nan)
    frame = people(ages, sex)
    frame["di_conversion_year"] = pd.array(since).astype("Int64")
    return frame


@pytest.mark.parametrize("sex", SEXES)
def test_from_99_up_the_excess_stays_as_it_is_at_98(published, rates, sex):
    """The table of 2000 ends with age 99, and the study's rates rise on.

    A base that stayed at its last figure would count that rise twice: once
    in the study's rate and once in this year's chance.
    """
    i = SEXES.index(sex)
    base = rates.population_reference_death[i]
    times = rates.death_attained[i, 98] / chance_of_death(base, f0=0.5)[98]
    assert base[98] < base[99] == base[100] and 1.1 < times < 1.12
    _, _, cells = step(converted(np.arange(95, 126), sex), published, rates)
    own = cells["expected_deaths_di_origin"] / cells["di_origin_weight"]
    table = cells["expected_deaths_population_model"] / cells["weight"]
    at, old = cells["band_lower"], cells["band_lower"] >= 98
    np.testing.assert_allclose(
        own[old], np.minimum(times * table[old], 1.0), rtol=1e-9
    )
    assert (own[(at >= 98) & (at <= 117)] < 1).all()
    assert own[at == 120].item() == 1.0
    np.testing.assert_allclose(
        own[~old],
        [
            rates.death_attained[i, age]
            / chance_of_death(base, f0=0.5)[age]
            * published.death_rate(2025, age, sex)
            for age in at[~old]
        ],
        rtol=1e-9,
    )


def test_explicit_rates_are_the_studys_in_every_year(published):
    rates = load_di_entitlement_rates(DIEntitlementSpec(death_mode="explicit"))
    for year in (2025, 2027):
        frame = converted([60, 80, 98, 99, 108, 110], "female")
        frame["birth_year"] += year - 2025
        frame["year"] = year - 1
        _, _, cells = step(frame, published, rates, last=year)
        own = cells["expected_deaths_di_origin"] / cells["di_origin_weight"]
        np.testing.assert_allclose(
            own, rates.death_attained[0, cells["band_lower"]], rtol=1e-12
        )


def test_everybody_else_is_scaled_to_the_tables_deaths(published, rates):
    """One factor for each cell, below one where disabled workers live."""
    disabled = np.tile(np.arange(100) < 10, 2)
    frame = people(np.repeat([50, 60], 100), "male", disabled=disabled)
    _, _, cells = step(frame, published, rates)
    for row in cells.itertuples():
        chance = published.death_rate(2025, row.band_lower, "male")
        rest = 100 * chance - row.expected_deaths_di_origin
        assert row.non_di_factor == pytest.approx(rest / (90 * chance))
        assert 0 < row.non_di_factor < 1 and not row.infeasible


def test_too_many_deaths_among_the_disabled_are_reported(published, rates):
    """The disabled alone take more deaths than the table gives the cell.

    Nobody else in the cell dies, and the surplus stays in the log.
    """
    frame = people(np.repeat(45, 300), "female", disabled=np.arange(300) < 150)
    with pytest.warns(RuntimeWarning, match="female 45-45"):
        _, deaths, cells = step(frame, published, rates)
    (row,) = cells.itertuples()
    chance = published.death_rate(2025, 45, "female")
    assert row.infeasible and row.non_di_factor == 0
    surplus = row.expected_deaths_di_origin - 300 * chance
    assert surplus > 1
    assert row.unmatched_deaths == pytest.approx(surplus)
    assert deaths["di_entitled"].all()


def test_people_without_a_weight_keep_their_chance_beside_too_many_deaths(
    published, rates
):
    """Where nobody else has a weight, there is nothing to take away."""
    first = np.arange(400) == 0
    frame = people([90] * 400, "male", weight=1000.0 * first, disabled=first)
    with pytest.warns(RuntimeWarning, match="male 90-90"):
        _, deaths, cells = step(frame, published, rates)
    assert cells["infeasible"].all()
    others = deaths[~deaths["di_entitled"]]
    chance = published.death_rate(2025, 90, "male")
    assert len(others) > 20 and (others["q_applied"] == chance).all()


def study(rate: float) -> DIEntitlementRates:
    """Disabled workers die at ``rate`` times everybody's chance."""
    shape = (2, 121)
    return DIEntitlementRates(
        spec=DIEntitlementSpec(),
        incidence=np.zeros(shape),
        recovery_attained=np.zeros(shape),
        death_attained=np.full(shape, 0.5 * rate),
        population_reference_death=np.full(shape, 0.5),
        recovery_select=None,
        death_select=None,
        recovery_level_factor=1.0,
        death_level_factor=1.0,
    )


def test_too_few_deaths_are_reported_too():
    """A disabled worker alone in a cell, with a chance below the table's.

    Nobody is there to take the rest of the table's deaths. The same holds
    where everybody else would need a chance above one.
    """
    alone = people([50], "male", weight=10.0, disabled=True)
    with pytest.warns(RuntimeWarning, match="short of the table.*male 50"):
        _, _, cells = step(alone, flat_tables(0.4), study(0.5))
    (row,) = cells.itertuples()
    assert row.unmatched_deaths == pytest.approx(10 * (0.2 - 0.4))
    crowded = people([50] * 4, "male", disabled=[True, True, True, False])
    with pytest.warns(RuntimeWarning, match="short of the table.*male 50"):
        _, _, cells = step(crowded, flat_tables(0.8), study(0.5))
    (row,) = cells.itertuples()
    assert row.unmatched_deaths == pytest.approx(3 * 0.4 + 1 - 4 * 0.8)


def test_a_study_without_deaths_is_accepted():
    """Then nobody disabled dies, and the others make up for them."""
    frame = people(np.repeat([60, 98, 105], 10), "female")
    frame["di_entitled"] = np.arange(30) % 10 == 0
    _, deaths, cells = step(frame, flat_tables(0.4), study(0.0))
    assert not deaths["di_entitled"].any() and len(deaths)
    np.testing.assert_allclose(cells["non_di_factor"], 10 / 9)


def test_the_studys_rates_are_above_everybodys(rates):
    """So the default rates leave no cell short of the table's deaths."""
    for q, own in zip(
        rates.population_reference_death, rates.death_attained, strict=True
    ):
        assert (own[18:] > chance_of_death(q, f0=0.5)[18:]).all()


def test_a_balanced_year_gives_no_warning(published, rates):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        step(crowd(1), published, rates)


def test_rates_that_do_not_balance_are_refused(published, rates):
    unbalanced = replace(
        rates,
        spec=replace(rates.spec, non_di_mortality="population_total"),
    )
    with pytest.raises(ValueError, match="net_of_di_origin"):
        step(crowd(1, 2), published, unbalanced)


# --- edges --------------------------------------------------------------


def test_people_older_than_the_table_share_its_last_chance(published, rates):
    frame = people([119, 120, 121, 134], "female", weight=100.0)
    _, _, cells = step(frame, published, rates)
    last = published.death_tables[2025, "female"].probability[LAST_AGE]
    assert cells["band_lower"].tolist() == [119, 120]
    np.testing.assert_allclose(
        cells["expected_deaths_applied"], [100 * last, 300 * last]
    )


def test_an_empty_population_stays_empty(published, rates):
    frame = people([70], "male")
    deaths, cells = {}, {}
    survivors = death_step(
        frame.iloc[:0],
        context(frame),
        np.random.default_rng(0),
        tables=published,
        rates=rates,
        death_log=deaths,
        cell_log=cells,
    )
    assert survivors.empty and deaths[2025].empty and cells[2025].empty
    assert list(survivors.columns) == list(frame.columns)


def test_a_weight_of_zero_counts_for_no_deaths(published, rates):
    frame = people([80] * 200, "male", weight=0.0)
    survivors, deaths, cells = step(frame, published, rates)
    assert cells["expected_deaths_applied"].tolist() == [0.0]
    # They stay people, though: each draws, and some die.
    assert 0 < len(deaths) < 60 and len(survivors) == 200 - len(deaths)


def test_a_table_that_ends_too_early_stops_the_run_at_its_start(rates):
    short = flat_tables(1.0, years=(2025, 2026))
    frame = people([70] * 5, "male")
    step(frame, short, rates, last=2026)
    with pytest.raises(MissingFigureError, match="2027"):
        step(frame, short, rates, last=2027)


def test_a_step_that_knows_no_run_needs_its_own_year_alone(rates):
    """Without a registry of random numbers, nothing says when a run ends."""
    frame = people([70] * 5, "male")
    alone = replace(context(frame, last=2027), rng_registry=None)
    for years, chance, left in (((2025,), 1.0, 0), ((2025, 2026), 0.0, 5)):
        survivors = death_step(
            frame,
            alone,
            np.random.default_rng(0),
            tables=flat_tables(chance, years=years),
            rates=rates,
        )
        assert len(survivors) == left
    with pytest.raises(MissingFigureError, match="2025"):
        death_step(
            frame,
            alone,
            np.random.default_rng(0),
            tables=flat_tables(1.0, years=(2026, 2027)),
            rates=rates,
        )


def test_a_missing_year_age_or_sex_stops_the_step(published, rates):
    late = people([70], "male", year=2027)
    with pytest.raises(MissingFigureError, match="2028"):
        step(late, published, rates, last=2028)
    q = np.full(120, 0.1)
    women_only = YearlyTables.invented(death_probability={(2025, "female"): q})
    with pytest.raises(MissingFigureError, match="male"):
        step(people([70], "male"), women_only, rates)
    to_90 = YearlyTables.invented(
        death_probability={(2025, "female"): q, (2025, "male"): q[:91]}
    )
    with pytest.raises(MissingFigureError, match="male, age 91"):
        step(people([95], "male"), to_90, rates)
    with pytest.raises(ValueError, match="other"):
        step(people([70], "other"), published, rates)
    with pytest.raises(MissingFigureError, match="age -1"):
        step(people([-1], "male"), published, rates)
    with pytest.raises(ValueError, match="weight"):
        step(people([70], "male").drop(columns="weight"), published, rates)


# --- who draws what -----------------------------------------------------


def test_the_order_of_rows_changes_nobodys_fate(published, rates):
    frame = crowd(3)
    shuffled = frame.sample(frac=1, random_state=4)
    one, _, cells = step(frame, published, rates)
    other, _, again = step(shuffled, published, rates)
    pd.testing.assert_frame_equal(one, other)
    pd.testing.assert_frame_equal(cells, again)
    assert 0 < len(frame) - len(one)


def test_another_person_changes_nobody_elses_draw(published, rates):
    """With the highest number, in a cell without disabled workers."""
    frame = crowd(5)
    extra = people([95], "male", numbers=[9999])
    alone, _, _ = step(frame, published, rates)
    joined, _, _ = step(pd.concat([frame, extra]), published, rates)
    kept = joined[joined["person_id"] != 9999].reset_index(drop=True)
    pd.testing.assert_frame_equal(alone, kept)


def test_what_another_person_does_change(published, rates):
    """The draw goes by rank among the numbers, the chance by the cell."""
    frame = crowd(5)
    first = people([95], "male", numbers=[0])
    alone, _, _ = step(frame, published, rates)
    joined, _, _ = step(pd.concat([frame, first]), published, rates)
    assert set(alone["person_id"]) != set(joined["person_id"]) - {0}
    cell = people([60] * 100, "male", disabled=np.arange(100) < 5)
    more = people([60], "male", disabled=True, numbers=[101])
    _, _, before = step(cell, published, rates)
    _, _, after = step(pd.concat([cell, more]), published, rates)
    assert after["non_di_factor"][0] < before["non_di_factor"][0]


def test_survivors_keep_their_rows(published, rates):
    frame = crowd(6, 10).assign(note="kept")
    survivors, deaths, _ = step(frame, published, rates)
    assert list(survivors.columns) == list(frame.columns)
    kept = frame[~frame["person_id"].isin(deaths["person_id"])]
    pd.testing.assert_frame_equal(survivors, kept.reset_index(drop=True))


# --- in the loop --------------------------------------------------------


def same(frame, context, *rest):
    """A slot in which nothing happens."""
    return frame


def test_the_step_runs_in_the_gate_from_2024_to_2027(published, rates):
    deaths, cells = {}, {}
    fra = lambda birth_year: 804  # noqa: E731
    result = run_gate(
        crowd(7, 10).drop(columns=[c for c in DI_STATE_COLUMNS[1:]]),
        PeriodModules(
            initialize=partial(
                prepare_opening_di_state, rates=rates, fra_schedule=fra
            ),
            mortality=partial(
                death_step,
                tables=published,
                rates=rates,
                death_log=deaths,
                cell_log=cells,
            ),
            aging=advance_age,
            marital_core=no_marital_transitions,
            fertility=same,
            disability=same,
            earnings=same,
            claiming=same,
            household_composition=same,
        ),
        GateRunRequest(horizon=2027, draw_index=1, start_year=2024),
    )
    slices = result.projection.slices
    assert list(deaths) == list(cells) == [2025, 2026, 2027]
    for year, before, after in zip(
        deaths, slices[:-1], slices[1:], strict=True
    ):
        gone = set(before["person_id"]) - set(after["person_id"])
        assert gone == set(deaths[year]["person_id"]) and gone
        chance = published.death_rates(
            year, before["age"].to_numpy(), before["sex"].to_numpy()
        )
        assert cells[year][
            "expected_deaths_population_model"
        ].sum() == pytest.approx((chance * before["weight"]).sum())


def test_the_gate_stops_when_the_table_ends_before_the_run(rates):
    modules = PeriodModules(
        mortality=partial(
            death_step,
            tables=flat_tables(0.0, years=(2025, 2026)),
            rates=rates,
        ),
        aging=advance_age,
        marital_core=no_marital_transitions,
        fertility=same,
        disability=same,
        earnings=same,
        claiming=same,
        household_composition=same,
    )
    with pytest.raises(MissingFigureError, match="2027"):
        run_gate(
            crowd(8, 1),
            modules,
            GateRunRequest(horizon=2027, start_year=2024),
        )
