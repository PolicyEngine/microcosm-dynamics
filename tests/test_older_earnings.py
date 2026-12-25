"""Tests of the earnings law for ages 65 to 69, on invented people."""

from __future__ import annotations

import math
import pickle
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy.optimize import minimize
from scipy.special import expit

from populace_dynamics.engine.earnings_domain import (
    EARNINGS_CHAIN_STATE_COLUMNS,
    wrap_earnings_domain,
)
from populace_dynamics.engine.forward_earnings import (
    REFRESH_STATE_COLUMN,
    ProjectedWageIndex,
)
from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.engine.rng import (
    ProjectionModule,
    ProjectionRNGRegistry,
)
from populace_dynamics.engine.steps import apply_earnings
from populace_dynamics.older_earnings import (
    GROUP_TERMS,
    GroupFit,
    OlderEarningsError,
    OlderEarningsGenerator,
    OlderEarningsLaw,
    fit_older_earnings,
)
from tests.test_m6_engine_correlated_refresh import _correlated
from tests.test_m6_engine_forward_earnings import _generator

SEED = 20261224
LN3 = math.log(3.0)

# 64,000 in 2016, and a tenth more every two years.
SLOPE = math.log(1.1) / 2.0
INDEX = ProjectedWageIndex(
    actual={2010: 50_000.0, 2012: 55_000.0, 2014: 60_000.0},
    intercept=math.log(64_000.0) - SLOPE * 2016,
    slope=SLOPE,
)


def _person(person_id, age, pay, weight=1.0):
    """Rows of one person: ``age`` and ``weight`` are those of 2014."""
    return [
        {
            "person_id": person_id,
            "period": year,
            "earnings": amount,
            "age": float(age - (2014 - year)),
            "weight": weight if year == 2014 else 1.0,
        }
        for year, amount in pay.items()
    ]


def _crowd(names, *, first_id=1000, each=60, index=INDEX):
    """People whose 2010 and 2012 pay puts them into the named groups."""
    rng = np.random.default_rng(SEED)
    rows = []
    for name in names:
        for _ in range(each):
            earlier, last, now = np.exp(rng.normal(-0.7, 0.6, 3))
            pay = {
                2010: earlier * index.actual[2010],
                2012: last * index.actual[2012],
                2014: now * index.actual[2014],
            }
            if name in ("last", "neither"):
                pay[2010] = 0.0
            if name in ("earlier", "neither"):
                pay[2012] = 0.0
            if rng.random() < 0.5:
                pay[2014] = 0.0
            age = int(rng.integers(65, 70))
            rows += _person(first_id, age, pay, float(rng.uniform(1, 3)))
            first_id += 1
    return rows


def _fit(rows, index=INDEX, **changes):
    chosen = {"first_year": 2010, "age_lead": 0, "minimum_people": 2}
    return fit_older_earnings(pd.DataFrame(rows), index, **chosen | changes)


def _refused(reason, call, *args, **kwargs):
    with pytest.raises(OlderEarningsError) as caught:
        call(*args, **kwargs)
    assert caught.value.reason == reason
    return caught.value


# --- 1. The chance of any pay ----------------------------------------------


def _case_1():
    nothing = {2010: 0.0, 2012: 0.0}
    return (
        _person(1, 66, nothing | {2014: 9_000.0}, 1.0)
        + _person(2, 66, nothing | {2014: 0.0}, 3.0)
        + _person(3, 68, nothing | {2014: 6_000.0}, 1.0)
        + _person(4, 68, nothing | {2014: 0.0}, 9.0)
        + _crowd(("both", "last", "earlier"))
    )


def test_chance_of_pay_is_the_weighted_logit():
    law = _fit(_case_1())
    fit = law.groups["neither"]
    assert (fit.people, fit.workers) == (4, 2)
    assert fit.chance == pytest.approx(
        {"constant": -1.5 * LN3, "age": -0.5 * LN3}, abs=1e-9
    )
    chances = [law.chance(age, 2016, 0.0, 0.0) for age in range(65, 70)]
    assert chances == pytest.approx(
        [0.366025, 0.25, 0.161390, 0.1, 0.060283], abs=5e-7
    )


@pytest.mark.parametrize("odds", [6.0, 15.0, 40.0])
def test_the_chance_is_solved_to_the_end(odds):
    # At both ages one works against ``odds`` who don't.  For these odds, a
    # stop at the first step below a thousandth is still wrong by 7e-8.
    nothing = {2010: 0.0, 2012: 0.0}
    rows = _crowd(("both", "last", "earlier"))
    for number, age in ((1, 66), (3, 68)):
        rows += _person(number, age, nothing | {2014: 9_000.0}, 1.0)
        rows += _person(number + 1, age, nothing | {2014: 0.0}, odds)
    assert _fit(rows).groups["neither"].chance == pytest.approx(
        {"constant": -math.log(odds), "age": 0.0}, abs=1e-10
    )


def _ahead(rows):
    return [row | {"age": row["age"] + 1} for row in rows]


def test_ages_measured_a_year_later_give_the_same_coefficients():
    rows = _ahead(_case_1())
    law = _fit(rows, age_lead=1, first_year=2014)
    assert law.groups["neither"].chance == pytest.approx(
        {"constant": -1.5 * LN3, "age": -0.5 * LN3}, abs=1e-9
    )
    # Everybody here is 65 to 69 in 2014, and no row of 2012 is counted.
    assert law.counts == {
        "weight_zero": 0,
        "pay_unknown": 0,
        "no_last_amount": 0,
        "used": 184,
    }
    # The people of 65 to 67 in 2012, with 2010 as their last amount.
    earlier = _fit(rows, age_lead=1, first_year=2012)
    assert earlier.counts["used"] > 184


def test_each_row_is_counted_once_under_the_first_that_applies():
    rows = _ahead(_case_1())
    before = _fit(rows, age_lead=1, first_year=2014)
    nothing = {2010: 0.0, 2012: 0.0, 2014: 0.0}
    more = (
        _person(11, 67, nothing | {2014: np.nan}, 0.0)
        + _person(12, 67, nothing | {2014: np.nan})
        + _person(13, 67, {2010: 0.0, 2014: 0.0})
        + _person(14, 67, {2012: 0.0, 2014: 0.0})
    )
    after = _fit(rows + more, age_lead=1, first_year=2014)
    assert {k: after.counts[k] - n for k, n in before.counts.items()} == {
        "weight_zero": 1,
        "pay_unknown": 1,
        "no_last_amount": 1,
        "used": 1,
    }
    people = {
        name: after.groups[name].people - before.groups[name].people
        for name in GROUP_TERMS
    }
    assert people == {name: int(name == "none_unknown") for name in people}


def test_missing_pay_is_unknown_and_not_zero_as_a_past_amount():
    rows = _case_1()
    before = _fit(rows, first_year=2014)
    more = _person(15, 67, {2010: 0.0, 2012: np.nan, 2014: 0.0})
    more += _person(16, 67, {2010: np.nan, 2012: 0.0, 2014: 0.0})
    after = _fit(rows + more, first_year=2014)
    assert after.counts == before.counts | {"no_last_amount": 1, "used": 185}
    assert after.groups["neither"] == before.groups["neither"]
    people = before.groups["none_unknown"].people
    assert after.groups["none_unknown"].people == people + 1


def test_a_row_without_pay_and_last_amount_counts_as_pay_unknown():
    rows = _case_1()
    before = _fit(rows, first_year=2014)
    after = _fit(rows + _person(17, 67, {2014: np.nan}), first_year=2014)
    assert after.counts == before.counts | {"pay_unknown": 1}
    after = _fit(rows + _person(17, 67, {2014: np.nan}, 0.0), first_year=2014)
    assert after.counts == before.counts | {"weight_zero": 1}


@pytest.mark.parametrize(("age", "more"), [(64, 0), (65, 1), (69, 1), (70, 0)])
def test_the_fit_takes_ages_65_to_69_and_no_others(age, more):
    rows = _case_1()
    before = _fit(rows, first_year=2014)
    idle = _person(18, age, {2010: 0.0, 2012: 0.0, 2014: 0.0})
    after = _fit(rows + idle, first_year=2014)
    assert after.counts == before.counts | {"used": 184 + more}
    people = before.groups["neither"].people
    assert after.groups["neither"].people == people + more


def test_a_row_of_weight_zero_still_serves_as_last_and_earlier_amount():
    rows = _case_1()
    unweighted = [
        row | {"weight": 0.0} if row["period"] < 2014 else row for row in rows
    ]
    law = _fit(rows, first_year=2014)
    same = _fit(unweighted, first_year=2014)
    assert same.groups == law.groups
    assert same.counts == law.counts


def test_a_row_of_an_odd_year_is_fitted_from_two_and_four_years_before():
    index = replace(
        INDEX, actual=INDEX.actual | {2009: 48e3, 2011: 52e3, 2013: 58e3}
    )
    rows = _case_1()
    odd = {2009: 24_000.0, 2011: 26_000.0, 2013: 29_000.0}
    before = _fit(rows, index)
    after = _fit(rows + _person(5, 67, odd), index)
    # In 2013 this person is 66 with a known past; in 2011, 64.
    assert after.counts["used"] == before.counts["used"] + 1
    assert after.groups["both"].people == before.groups["both"].people + 1


# --- 2. The amount of those with pay ----------------------------------------


def _case_2():
    rows, number = [], 1
    for age in (66, 68):
        for relative in (0.5, 1.0):
            past = {2010: 0.0, 2012: relative * 55_000.0}
            line = -0.5 - 0.1 * (age - 67) + 0.8 * math.log(relative)
            for extra, weight in ((0.2, 1.0), (-0.2, 3.0)):
                now = {2014: 60_000.0 * math.exp(line + extra)}
                rows += _person(number, age, past | now, weight)
                number += 1
            rows += _person(number, age, past | {2014: 0.0}, 2.0)
            number += 1
    return rows + _crowd(("both", "earlier", "neither"))


def test_amount_of_pay_is_weighted_least_squares_on_the_log():
    law = _fit(_case_2())
    fit = law.groups["last"]
    assert (fit.people, fit.workers) == (12, 8)
    assert fit.pay == pytest.approx(
        {"constant": -0.6, "age": -0.1, "last": 0.8}, abs=1e-10
    )
    assert fit.residuals == pytest.approx([-0.1] * 4 + [0.3] * 4, abs=1e-10)
    assert fit.residual_weights == (3.0,) * 4 + (1.0,) * 4


def test_a_draw_takes_the_residual_whose_weight_share_passes_the_uniform():
    law = _fit(_case_2())
    for second, amount in (
        (0.0, 18_253.66),
        (0.5, 18_253.66),
        (0.8, 27_231.25),
    ):
        drawn = law.draw(67, 2016, 30_000.0, 0.0, (0.0, second))
        assert drawn == pytest.approx(amount, abs=0.005)
    assert law.draw(67, 2016, 30_000.0, 0.0, (0.999, 0.5)) == 0.0
    # Pay is strictly below the chance: a uniform equal to it gives none.
    chance = law.chance(67, 2016, 30_000.0, 0.0)
    assert law.draw(67, 2016, 30_000.0, 0.0, (chance, 0.5)) == 0.0
    below = np.nextafter(chance, 0.0)
    assert law.draw(67, 2016, 30_000.0, 0.0, (below, 0.5)) > 0.0


def test_each_past_amount_is_divided_by_its_own_years_index():
    # 32,000 is half of 2016's index, and 15,000 a quarter of 2014's.
    law = _hand_law(chance=0.0)
    half, quarter = math.log(0.5), math.log(0.25)
    pay = {"constant": 0.0, "age": 0.5, "last": 3.0, "earlier": 2.0}
    both = replace(law.groups["both"], chance=pay, pay=pay)
    law = replace(law, groups=dict(law.groups) | {"both": both})
    line = 0.5 * 2 + 3.0 * half + 2.0 * quarter
    asked = (69, 2018, 32_000.0, 15_000.0)
    chance = 1.0 / (1.0 + math.exp(-line))
    assert law.chance(*asked) == pytest.approx(chance, rel=1e-12)
    assert law.draw(*asked, (0.0, 0.5)) == pytest.approx(
        70_400.0 * math.exp(line), rel=1e-9
    )


def test_each_past_is_drawn_from_its_own_group():
    law = _hand_law()
    groups = {}
    for number, (name, terms) in enumerate(GROUP_TERMS.items(), start=1):
        zero = dict.fromkeys(terms, 0.0)
        groups[name] = replace(
            law.groups[name],
            chance=zero | {"constant": math.log(number)},
            pay=zero | {"constant": -float(number)},
        )
    law = replace(law, groups=groups)
    pasts = {
        "both": (9_000.0, 8_000.0),
        "last": (9_000.0, 0.0),
        "earlier": (0.0, 8_000.0),
        "neither": (0.0, 0.0),
        "last_unknown": (9_000.0, np.nan),
        "none_unknown": (0.0, np.nan),
    }
    for number, name in enumerate(GROUP_TERMS, start=1):
        asked = (67, 2016, *pasts[name])
        assert law.chance(*asked) == pytest.approx(number / (number + 1))
        assert law.draw(*asked, (0.0, 0.5)) == pytest.approx(
            64_000.0 * math.exp(-number)
        )


def test_residuals_written_in_any_order_are_drawn_in_rising_order():
    fit = GroupFit(
        chance={"constant": 0.0, "age": 0.0},
        pay={"constant": 0.0, "age": 0.0},
        residuals=(0.3, -0.1, 0.1),
        residual_weights=(1.0, 2.0, 1.0),
        people=3,
        workers=3,
    )
    assert fit.residuals == (-0.1, 0.1, 0.3)
    assert fit.residual_weights == (2.0, 1.0, 1.0)
    # A share equal to the uniform doesn't exceed it.
    picks = [fit.residual(u) for u in (0.0, 0.499, 0.5, 0.749, 0.75, 0.999)]
    assert picks == [-0.1, -0.1, 0.1, 0.1, 0.3, 0.3]


# --- 3. A run ---------------------------------------------------------------


def _hand_law(chance=50.0, index=INDEX):
    shares = {"both": 0.5, "last": 0.1, "last_unknown": 0.25}
    groups = {}
    for name, terms in GROUP_TERMS.items():
        zero = dict.fromkeys(terms, 0.0)
        pay = zero | {"constant": math.log(shares.get(name, 0.2))}
        if "last" in terms:
            pay["last"] = 1.0
        groups[name] = GroupFit(
            chance=zero | {"constant": chance},
            pay=pay,
            residuals=(0.0,),
            residual_weights=(1.0,),
            people=0,
            workers=0,
        )
    return OlderEarningsLaw(wage_index=index, groups=groups, counts={})


def _base(realized_2014, realized_2012, base=None):
    return replace(
        base or _generator(),
        wage_index=INDEX,
        u_w_by_person=dict.fromkeys(realized_2014, 0.5),
        realized_earn_2014_by_person=realized_2014,
        realized_earn_2012_by_person=realized_2012,
    )


def _start(ages):
    return pd.DataFrame(
        {
            "person_id": list(ages),
            "year": 2014,
            "age": list(ages.values()),
            "sex": "female",
        }
    )


def _run(model, ages, end=2022):
    """Every year's frame, by person and year, through ``apply_earnings``."""
    state = model.materialize_initial_frame(_start(ages))
    registry = ProjectionRNGRegistry(draw_index=0, n_periods=end - 2014)
    ordinals = {person: n for n, person in enumerate(sorted(ages))}
    slices = [state]
    for year in range(2015, end + 1):
        state = state.assign(age=state["age"] + 1, year=year)
        context = PeriodContext(
            period_index=year - 2014,
            year=year,
            draw_index=0,
            metadata={},
            rng_registry=registry,
            person_ordinals=ordinals,
        )
        rng = registry.generator(year - 2014, ProjectionModule.EARNINGS)
        state = apply_earnings(state, context, rng, model=model)
        slices.append(state)
    return pd.concat(slices).set_index(["person_id", "year"]).sort_index()


# Old and Ned aren't in the fitted domain.
BEA, FAY, ANN, OLD, NED = 1, 2, 3, 4, 5
AGES = {BEA: 63, FAY: 63, ANN: 62, OLD: 72, NED: 63}


def _case_3(after_69="leave", law=None):
    base = _base(
        {BEA: 45_000.0, FAY: 45_000.0, ANN: 30_000.0},
        {BEA: 44_000.0, ANN: 33_000.0},
    )
    return OlderEarningsGenerator(
        base, _hand_law() if law is None else law, after_69=after_69
    )


def test_a_run_pays_ages_65_to_69_by_the_law_and_nobody_from_70():
    panel = _run(_case_3(), AGES)
    earnings, inside = panel["earnings"], panel["earnings_domain"]
    bea = [45_000.0, 24_000.0, 24_000.0, 13_200.0, 13_200.0, 7_260.0]
    years = [2015, 2016, 2017, 2018, 2019, 2020]
    assert earnings[BEA].loc[years].tolist() == pytest.approx(bea, rel=1e-9)
    assert earnings[FAY].loc[[2016, 2018]].tolist() == pytest.approx(
        [12_000.0, 6_600.0], rel=1e-9
    )
    assert earnings[ANN, 2016] > 0.0
    assert earnings[ANN, 2018] == pytest.approx(
        0.55 * earnings[ANN, 2016], rel=1e-9
    )
    for person, last_year in ((BEA, 2020), (FAY, 2020), (ANN, 2021)):
        assert inside[person].loc[:last_year].all()
        out = panel.loc[person].loc[last_year + 1 :]
        assert len(out) and not out["earnings_domain"].any()
        assert (out["earnings"] == 0.0).all()
        assert out[list(EARNINGS_CHAIN_STATE_COLUMNS)].isna().all(axis=None)
    for person in (OLD, NED):
        assert not inside[person].any()
        assert (earnings[person] == 0.0).all()


def test_stop_refuses_a_person_of_70_who_is_still_in_the_domain():
    model = _case_3("stop")
    _run(model, AGES, end=2020)
    refusal = _refused("over_69", _run, model, AGES, end=2021)
    assert refusal.person_ids == (BEA, FAY)
    never = _run(model, {OLD: 72, ANN: 62}, end=2021)
    assert not never["earnings_domain"][OLD].any()


def test_the_generator_passes_on_the_base_and_is_not_wrapped_again():
    model = _case_3()
    assert wrap_earnings_domain(model) is model
    assert model.domain_person_ids == {BEA, FAY, ANN}
    assert model.earnings_frame_update_columns == ()
    # A base that is wrapped already, or a changed setting, is the same model.
    again = OlderEarningsGenerator(model.base, model.law, after_69="leave")
    assert again.base is model.base
    assert replace(model, after_69="stop").base is model.base


def _row(age, last=20_000.0, earlier=10_000.0, person=BEA, inside=True):
    return pd.DataFrame(
        {
            "person_id": [person],
            "age": [age],
            "sex": ["female"],
            "u_w": [0.5],
            "realized_earn_2014": [45_000.0],
            "realized_earn_2012": [44_000.0],
            "earnings": [last],
            "gen_earn_w2": [last],
            "gen_earn_w4": [earlier],
            "earnings_domain": [inside],
        }
    )


@pytest.mark.parametrize("chance", [-50.0, 50.0])
def test_a_draw_always_takes_two_uniforms(chance):
    model = _case_3(law=_hand_law(chance))
    used, plain = np.random.default_rng(3), np.random.default_rng(3)
    drawn = model.generate(_row(66), 2018, used)
    assert drawn.shape == (1,) and (drawn[0] > 0.0) == (chance > 0.0)
    plain.random(2)
    assert used.random() == plain.random()


def test_somebody_outside_the_domain_goes_to_the_base():
    used, plain = np.random.default_rng(3), np.random.default_rng(3)
    frame = _row(66, person=NED, inside=False)
    assert _case_3().generate(frame, 2018, used).tolist() == [0.0]
    assert used.random() == plain.random()


def test_update_columns_become_missing_when_the_law_draws():
    base = _base({BEA: 45_000.0}, {}, _correlated(rho=0.5))
    model = OlderEarningsGenerator(base, _hand_law(), after_69="leave")
    assert model.earnings_frame_update_columns == (REFRESH_STATE_COLUMN,)
    frame = _row(66).assign(**{REFRESH_STATE_COLUMN: 1.0})
    drawn, updates = model.generate_with_frame_updates(
        frame, 2018, np.random.default_rng(3)
    )
    assert drawn[0] == pytest.approx(0.5 * 1.1 * 20_000.0, rel=1e-9)
    assert list(updates) == [REFRESH_STATE_COLUMN]
    assert np.isnan(updates[REFRESH_STATE_COLUMN]).tolist() == [True]


# --- 4. Refusals ------------------------------------------------------------


def _changed(rows, position, **changes):
    return [
        row | changes if n == position else row for n, row in enumerate(rows)
    ]


@pytest.mark.parametrize(
    "changes",
    [
        {"age": np.nan},
        {"earnings": -1.0},
        {"earnings": np.inf},
        {"weight": -1.0},
        {"weight": np.nan},
        {"weight": np.inf},
        {"period": 2010},
        {"age": 66.5},
    ],
    ids=str,
)
def test_a_bad_row_is_refused_with_its_person(changes):
    # The third row is the first person's 2014.
    refusal = _refused("bad_panel", _fit, _changed(_case_1(), 2, **changes))
    assert refusal.person_ids == (1,)


@pytest.mark.parametrize(
    "changes",
    [{"period": np.nan}, {"period": 2013.5}, {"person_id": None}],
    ids=str,
)
def test_a_row_without_a_person_or_a_whole_year_is_refused(changes):
    _refused("bad_panel", _fit, _changed(_case_1(), 2, **changes))


@pytest.mark.parametrize(
    "column", ["person_id", "period", "earnings", "age", "weight"]
)
def test_a_missing_column_is_refused(column):
    panel = pd.DataFrame(_case_1()).drop(columns=column)
    _refused("bad_panel", _fit, panel)


def test_pay_that_is_no_number_is_refused_and_not_read_as_unknown():
    rows = _changed(_case_1(), 2, earnings="a lot")
    _refused("bad_panel", _fit, rows)


@pytest.mark.parametrize("year", [2010, 2012, 2014])
def test_a_needed_year_without_a_wage_index_is_refused(year):
    actual = {k: v for k, v in INDEX.actual.items() if k != year}
    index = replace(INDEX, actual=actual)
    _refused("bad_panel", _fit, _case_1(), index)


@pytest.mark.parametrize("value", [np.nan, 0.0])
def test_a_wage_index_that_cannot_divide_pay_is_refused(value):
    index = replace(INDEX, actual=INDEX.actual | {2012: value})
    _refused("bad_panel", _fit, _case_1(), index)


def test_a_year_that_no_fitted_row_uses_needs_no_wage_index():
    # In 2013 this person has no last amount, so nothing is divided.
    law = _fit(_case_1() + _person(5, 67, {2013: 10_000.0}))
    assert law.counts["no_last_amount"] > 0


def test_a_group_with_too_few_people_is_refused():
    rows = _case_1()
    law = _fit(rows, minimum_people=2)
    assert law.groups["neither"].workers == 2
    refusal = _refused("too_few_people", _fit, rows, minimum_people=3)
    assert "neither" in str(refusal)
    paid = _changed(rows, 5, earnings=5_000.0)
    refusal = _refused("too_few_people", _fit, paid)
    assert "neither" in str(refusal) and "without pay" in str(refusal)
    # Two rows of one person are one person: 1 and 3 become one worker.
    joined = [row for row in rows if row["person_id"] != 3]
    joined += _person(1, 66, {2008: 0.0, 2009: 0.0, 2011: 0.0, 2013: 5e3})
    index = replace(
        INDEX,
        actual=INDEX.actual | {2008: 47e3, 2009: 48e3, 2011: 52e3, 2013: 58e3},
    )
    refusal = _refused("too_few_people", _fit, joined, index)
    assert "neither" in str(refusal)
    # No year is left to fit.
    _refused("too_few_people", _fit, rows, first_year=2015)


def test_a_chance_that_never_settles_is_refused():
    past = {2010: 0.0, 2012: 0.0}
    rows = _crowd(("both", "last", "earlier"))
    for number in range(4):
        working = past | {2014: 10_000.0 + number}
        rows += _person(number, 66, working)
        rows += _person(10 + number, 68, past | {2014: 0.0})
    refusal = _refused("no_finite_estimate", _fit, rows)
    assert "'neither'" in str(refusal) and "its chance" in str(refusal)


def test_equal_last_amounts_of_all_workers_are_refused():
    # Persons 3, 6, 9 and 12 have no pay, and two more had less before, so
    # that the chance still has an estimate.
    rows = [
        (
            row | {"earnings": 27_500.0}
            if row["period"] == 2012
            and row["person_id"] in (1, 2, 4, 5, 7, 8, 10, 11)
            else row
        )
        for row in _case_2()
    ]
    for number, age in ((21, 66), (22, 68)):
        rows += _person(number, age, {2010: 0.0, 2012: 13_750.0, 2014: 0.0})
    refusal = _refused("no_finite_estimate", _fit, rows)
    assert "'last'" in str(refusal) and "its pay" in str(refusal)


def test_one_age_for_a_whole_group_is_refused():
    rows = _crowd(("both", "last", "earlier"))
    for number in range(8):
        now = {2014: 10_000.0 * (number % 2)}
        rows += _person(number, 67, {2010: 0.0, 2012: 0.0} | now)
    _refused("no_finite_estimate", _fit, rows)


def test_another_wage_path_is_refused():
    law = _hand_law(index=replace(INDEX, slope=SLOPE * 1.01))
    _refused("wage_path_differs", _case_3, law=law)
    equal = replace(INDEX, actual=dict(INDEX.actual))
    assert _case_3(law=_hand_law(index=equal)).law.wage_index == INDEX


@pytest.mark.parametrize(
    ("year", "last", "earlier"),
    [
        (2016, np.nan, 0.0),
        (2018, np.nan, 0.0),
        (2018, 10_000.0, np.nan),
        (2016, -1.0, 0.0),
        (2016, 0.0, -1.0),
        (2016, np.inf, 0.0),
        (2016, 0.0, np.inf),
    ],
)
def test_an_unknown_amount_is_refused(year, last, earlier):
    law = _hand_law()
    _refused("amount_unknown", law.chance, 66, year, last, earlier)
    uniforms = (0.5, 0.5)
    _refused("amount_unknown", law.draw, 66, year, last, earlier, uniforms)
    refusal = _refused(
        "amount_unknown",
        _case_3().generate,
        _row(66, last, earlier),
        year,
        np.random.default_rng(1),
    )
    assert refusal.person_ids == (BEA,)


@pytest.mark.parametrize(
    ("age", "year"),
    [(64, 2016), (70, 2016), (66.5, 2016), (np.nan, 2016)]
    + [(66, 2017), (66, 2014), (66, 2012)],
)
def test_the_law_refuses_other_ages_and_years(age, year):
    law = _hand_law()
    _refused("outside_law", law.chance, age, year, 0.0, 0.0)
    _refused("outside_law", law.draw, age, year, 0.0, 0.0, (0.5, 0.5))


@pytest.mark.parametrize("after_69", ["leave", "stop"])
@pytest.mark.parametrize("year", [2018, 2019])
def test_the_generator_refuses_a_call_for_70_or_over(after_69, year):
    model = _case_3(after_69)
    rng = np.random.default_rng(1)
    refusal = _refused("over_69", model.generate, _row(70), year, rng)
    assert refusal.person_ids == (BEA,)


def test_somebody_drawn_here_shares_no_frame():
    model = _case_3()
    two = pd.concat([_row(66), _row(40, person=FAY)], ignore_index=True)
    rng = np.random.default_rng(1)
    refusal = _refused("one_person_a_call", model.generate, two, 2018, rng)
    assert refusal.person_ids == (BEA,)


def test_a_marker_that_disagrees_with_the_fitted_state_is_still_refused():
    model = _case_3()
    with pytest.raises(ValueError, match="disagrees"):
        model.validate_domain(_row(66, inside=False))
    with pytest.raises(ValueError, match="bool"):
        model.validate_domain(_row(72).astype({"earnings_domain": "int64"}))


def test_a_law_without_all_its_groups_or_terms_is_a_value_error():
    law = _hand_law()
    fewer = {k: v for k, v in law.groups.items() if k != "neither"}
    with pytest.raises(ValueError, match="neither"):
        replace(law, groups=fewer)
    short = replace(law.groups["last"], pay={"constant": 0.0, "age": 0.0})
    with pytest.raises(ValueError, match="last"):
        replace(law, groups=dict(law.groups) | {"last": short})
    with pytest.raises(ValueError, match="residual"):
        replace(law.groups["last"], residual_weights=(1.0, 1.0))
    with pytest.raises(ValueError, match="residual"):
        replace(law.groups["last"], residual_weights=(0.0,))


@pytest.mark.parametrize("equation", ["chance", "pay"])
@pytest.mark.parametrize("wrong", [np.nan, np.inf])
def test_a_coefficient_that_is_no_finite_number_is_a_value_error(
    equation, wrong
):
    fit = _hand_law().groups["neither"]
    changed = {equation: {"constant": wrong, "age": 0.0}}
    with pytest.raises(ValueError, match="finite coefficients"):
        replace(fit, **changed)


def test_settings_have_no_default_and_only_the_named_values():
    with pytest.raises(TypeError):
        fit_older_earnings(pd.DataFrame(_case_1()), INDEX)
    with pytest.raises(TypeError):
        OlderEarningsGenerator(_case_3().base, _hand_law())
    for wrong in ({"age_lead": 2}, {"minimum_people": 0}):
        with pytest.raises(ValueError, match=next(iter(wrong))):
            _fit(_case_1(), **wrong)
    with pytest.raises(ValueError, match="after_69"):
        _case_3("carry on")
    with pytest.raises(ValueError, match="uniforms"):
        _hand_law().draw(66, 2016, 0.0, 0.0, (0.5, 1.0))
    with pytest.raises(TypeError, match="base"):
        OlderEarningsGenerator(object(), _hand_law(), after_69="leave")


def test_a_law_and_its_refusals_are_frozen_and_can_be_pickled():
    law = _fit(_case_1())
    assert pickle.loads(pickle.dumps(law)) == law
    with pytest.raises(FrozenInstanceError):
        law.groups = {}
    with pytest.raises(TypeError):
        law.groups["both"].pay["age"] = 0.0
    refusal = OlderEarningsError("over_69", "no law from 70 on", (7,))
    copy = pickle.loads(pickle.dumps(refusal))
    assert (copy.reason, copy.person_ids) == ("over_69", (7,))
    assert str(copy) == str(refusal) == "over_69: no law from 70 on"


# --- Properties -------------------------------------------------------------


class _SometimesIdleGate:
    """A gate that answers 0 for the lowest three tenths of uniforms."""

    def draw_sign(self, current_level, target_age, uniforms):
        return np.where(uniforms < 0.3, 0, 1)


@pytest.mark.parametrize("rho", [None, 0.5])
def test_nobody_under_65_changes_by_a_bit(rho):
    rng = np.random.default_rng(SEED)
    ids = np.arange(1, 201)
    ages = dict(
        zip(ids.tolist(), rng.integers(30, 76, 200).tolist(), strict=True)
    )
    drawn = np.exp(rng.normal(10.3, 0.8, (2, 200)))
    drawn[0][rng.permutation(200) < 40] = 0.0
    known = rng.permutation(200) >= 40
    realized_2014 = dict(zip(ids.tolist(), drawn[0].tolist(), strict=True))
    realized_2012 = dict(
        zip(ids[known].tolist(), drawn[1][known].tolist(), strict=True)
    )
    gate = _SometimesIdleGate()
    old = _base(
        realized_2014,
        realized_2012,
        (
            _generator(gate=gate)
            if rho is None
            else _correlated(rho=rho, gate=gate)
        ),
    )
    new = OlderEarningsGenerator(old, _hand_law(0.0), after_69="leave")
    before = _run(wrap_earnings_domain(old), ages)
    after = _run(new, ages)
    young = (before["age"] < 65).to_numpy()
    columns = ["earnings", "gen_earn_w2", "gen_earn_w4"]
    if rho is not None:
        columns.append(REFRESH_STATE_COLUMN)
        assert (before.loc[young, REFRESH_STATE_COLUMN] == 1.0).any()
    for column in columns:
        same = [
            [value.hex() for value in run.loc[young, column].tolist()]
            for run in (before, after)
        ]
        assert same[0] == same[1]
    # The comparison isn't empty: some are idle, and the older ones differ.
    amounts = before.loc[young, "earnings"]
    assert len(amounts) > 1000 and (amounts == 0.0).any()
    law_ages = before["age"].between(65, 69) & (
        before.index.get_level_values("year") >= 2016
    )
    changed = before["earnings"] != after["earnings"]
    assert changed[law_ages].mean() > 0.5
    over = after[
        (after["age"] >= 70) & (after.index.get_level_values(1) > 2014)
    ]
    assert len(over) and not over["earnings_domain"].any()


def _drawn_panel(people=800):
    """Yearly pay for 2006 to 2014, and a wage index for these years."""
    rng = np.random.default_rng(SEED)
    years = range(2006, 2015)
    actual = {
        year: 40_000.0 * 1.031 ** (year - 2006) + rng.uniform(-300, 300)
        for year in years
    }
    rows = []
    for person in range(people):
        age = int(rng.integers(64, 76))
        for year in years:
            pay = actual[year] * math.exp(rng.normal(-0.8, 0.7))
            chance = rng.random()
            if chance < 0.45:
                pay = 0.0
            elif chance < 0.5:
                pay = np.nan
            if rng.random() < 0.95:
                weight = float(rng.uniform(0.5, 4.0)) * (rng.random() < 0.95)
                rows += _person(person, age, {year: pay})
                rows[-1]["weight"] = weight
    return pd.DataFrame(rows), replace(INDEX, actual=actual)


def _bits(law):
    return {
        name: [value.hex() for value in fit.chance.values()]
        + [value.hex() for value in fit.pay.values()]
        + [value.hex() for value in fit.residuals]
        + [value.hex() for value in fit.residual_weights]
        for name, fit in law.groups.items()
    }


def _property_fit(panel, index):
    return fit_older_earnings(
        panel, index, first_year=2008, age_lead=0, minimum_people=20
    )


def test_the_order_of_the_rows_changes_no_bit():
    panel, index = _drawn_panel()
    law = _property_fit(panel, index)
    assert min(law.counts.values()) > 0
    for seed in range(5):
        shuffled = panel.sample(frac=1.0, random_state=seed)
        other = _property_fit(shuffled, index)
        assert _bits(other) == _bits(law)
        assert other.counts == law.counts


def test_rows_after_the_boundary_change_no_bit():
    panel, index = _drawn_panel()
    law = _property_fit(panel, index)
    later = panel[panel["period"] >= 2012].copy()
    later["period"] += 3
    later["earnings"] = -1.0
    more = pd.concat([later, panel, later], ignore_index=True)
    other = _property_fit(more, index)
    assert _bits(other) == _bits(law)
    assert other.counts == law.counts


def test_each_years_unit_of_money_changes_no_bit():
    panel, index = _drawn_panel()
    rng = np.random.default_rng(SEED)
    unit = {
        year: 2.0 ** int(power)
        for year, power in zip(
            index.actual, rng.permutation(np.arange(-4, 5)), strict=True
        )
    }
    scaled = panel.assign(
        earnings=panel["earnings"] * panel["period"].map(unit)
    )
    other = replace(
        index, actual={y: v * unit[y] for y, v in index.actual.items()}
    )
    assert _bits(_property_fit(scaled, other)) == _bits(
        _property_fit(panel, index)
    )


# --- Readers that would take a cleared mark for no pay ----------------------

ROOT = Path(__file__).resolve().parents[1]
#: These two read finished runs.  They count the 0 beside a cleared mark
#: ``earnings_domain`` as pay, so they can't read a run with this law.
OLD_READERS = (
    b"replay_earnings_on_realized_support",
    b"project_earnings_on_realized_support",
)


def _files(*folders):
    """Every file under the folders, with what it holds."""
    return {
        path: path.read_bytes()
        for folder in folders
        for path in sorted(folder.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }


def _taking_this_law(files):
    """The files that name this module and one of the old readers."""
    return [
        path
        for path, text in files.items()
        if b"older_earnings" in text
        and any(reader in text for reader in OLD_READERS)
    ]


def test_no_reader_of_finished_runs_takes_this_law(tmp_path):
    files = _files(ROOT / "src", ROOT / "scripts")
    law = ROOT / "src" / "populace_dynamics" / "older_earnings.py"
    assert b"older_earnings" in files[law]
    for reader in OLD_READERS:  # under a new name, it would go unseen
        assert any(b"def " + reader in text for text in files.values())
    assert _taking_this_law(files) == []

    first, second = OLD_READERS
    for name, text in (
        ("first.py", b"older_earnings " + first),
        ("law_only.py", b"older_earnings"),
        ("reader_only.py", first + second),
        ("second.py", second + b" older_earnings"),
    ):
        (tmp_path / name).write_bytes(text)
    assert _taking_this_law(_files(tmp_path)) == [
        tmp_path / "first.py",
        tmp_path / "second.py",
    ]


# --- An independent comparison ----------------------------------------------

TRUE_CHANCE = {
    "both": {"constant": 1.1, "age": -0.15, "last": 0.6, "earlier": 0.25},
    "last": {"constant": 0.4, "age": -0.1, "last": 0.45},
    "earlier": {"constant": -1.2, "age": -0.2, "earlier": 0.3},
    "neither": {"constant": -1.8, "age": -0.25},
}
TRUE_PAY = {
    "both": {"constant": -0.2, "age": -0.05, "last": 0.65, "earlier": 0.2},
    "last": {"constant": -0.5, "age": -0.08, "last": 0.5},
    "earlier": {"constant": -1.0, "age": 0.04, "earlier": 0.35},
    "neither": {"constant": -1.5, "age": -0.06},
}


def _known_truth():
    """20,000 people of 2014, their terms, weight, outcome and log pay."""
    rng = np.random.default_rng(SEED)
    count = 20_000
    age = rng.integers(65, 70, count)
    past = rng.normal(-0.7, 0.8, (2, count))
    noise = rng.normal(0.0, 0.5, count)
    uniform = rng.random(count)
    group = np.asarray(list(TRUE_CHANCE))[rng.integers(0, 4, count)]
    values = {
        "constant": np.ones(count),
        "age": age - 67.0,
        "last": past[0],
        "earlier": past[1],
    }

    def line(truth):
        total = np.zeros(count)
        for name, coefficients in truth.items():
            for term, value in coefficients.items():
                total += (group == name) * value * values[term]
        return total

    worked = uniform < 1.0 / (1.0 + np.exp(-line(TRUE_CHANCE)))
    log_pay = line(TRUE_PAY) + noise
    has_last = np.isin(group, ["both", "last"])
    has_earlier = np.isin(group, ["both", "earlier"])
    amounts = {
        2010: 50_000.0 * np.exp(past[1]) * has_earlier,
        2012: 55_000.0 * np.exp(past[0]) * has_last,
        2014: 60_000.0 * np.exp(log_pay) * worked,
    }
    weight = rng.uniform(0.5, 4.0, count)
    panel = pd.concat(
        pd.DataFrame(
            {
                "person_id": np.arange(count),
                "period": year,
                "earnings": amount,
                "age": age - (2014 - year),
                "weight": weight,
            }
        )
        for year, amount in amounts.items()
    )
    return panel, group, values, weight, worked, log_pay


def _minimized_logit(design, worked, weight):
    """The coefficients at which the weighted log-likelihood is highest."""

    def loss(coefficients):
        line = design @ coefficients
        each = np.logaddexp(0.0, line) - worked * line
        return weight @ each, design.T @ (weight * (expit(line) - worked))

    # It may stop before ``gtol``, where rounding hides any further gain.
    start = np.zeros(design.shape[1])
    return minimize(
        loss, start, jac=True, method="BFGS", options={"gtol": 1e-9}
    ).x


def test_a_minimizer_scikit_learn_and_the_truth_agree_with_the_fit():
    from sklearn.linear_model import LinearRegression

    panel, group, values, weight, worked, log_pay = _known_truth()
    law = fit_older_earnings(
        panel, INDEX, first_year=2014, age_lead=0, minimum_people=100
    )
    members = {name: group == name for name in TRUE_CHANCE}
    members["last_unknown"] = members["both"] | members["last"]
    members["none_unknown"] = ~members["last_unknown"]
    for name, chosen in members.items():
        fit = law.groups[name]
        assert fit.people == chosen.sum()
        assert fit.workers == (chosen & worked).sum()
        terms = GROUP_TERMS[name]
        design = np.column_stack([values[term] for term in terms])
        logit = _minimized_logit(
            design[chosen], worked[chosen], weight[chosen]
        )
        paid = chosen & worked
        linear = LinearRegression(fit_intercept=False).fit(
            design[paid], log_pay[paid], sample_weight=weight[paid]
        )
        ours = np.asarray(
            [[f[t] for t in terms] for f in (fit.chance, fit.pay)]
        )
        np.testing.assert_allclose(ours[0], logit, rtol=0, atol=1e-5)
        np.testing.assert_allclose(ours[1], linear.coef_, rtol=0, atol=1e-5)
        if name not in TRUE_CHANCE:
            continue
        chance = 1.0 / (1.0 + np.exp(-(design @ ours[0])))
        for coefficients, truth, rows, bread, error in (
            (
                ours[0],
                TRUE_CHANCE[name],
                chosen,
                weight * chance * (1.0 - chance),
                worked - chance,
            ),
            (
                ours[1],
                TRUE_PAY[name],
                paid,
                weight,
                log_pay - design @ ours[1],
            ),
        ):
            x = design[rows]
            inverse = np.linalg.inv(x.T @ (x * bread[rows][:, None]))
            score = x * (weight * error)[rows][:, None]
            spread = np.sqrt(np.diag(inverse @ (score.T @ score) @ inverse))
            wanted = np.asarray([truth[term] for term in terms])
            assert (np.abs(coefficients - wanted) < 4.0 * spread).all()
            assert (spread < 0.2).all()
