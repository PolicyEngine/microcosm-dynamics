"""Claims among the months still ahead, on invented people.

The shares come from the committed table 6.B5.1; every person is invented.
"""

from __future__ import annotations

from datetime import date, timedelta
from fractions import Fraction
from functools import partial

import numpy as np
import pandas as pd
import pytest

from populace_dynamics import claim_months as m
from populace_dynamics import claiming_by_month as c
from populace_dynamics.claim_table_tests import load_2026_table
from populace_dynamics.engine.claiming import apply_claiming
from populace_dynamics.engine.entrant_domains import EntrantClaimingAdapter
from populace_dynamics.engine.loop import (
    MaritalStepResult,
    PeriodContext,
    PeriodModules,
    ProjectionEngine,
)
from populace_dynamics.engine.steps import ClaimingSchedule, advance_age
from populace_dynamics.ss.benefits import early_reduction
from populace_dynamics.ss.params import SSAParameters

EVEN = dict.fromkeys((62, 63, 64, 65, 67, 68, 69), m.EVEN_12) | {66: m.EVEN_11}
SEED = 20261224
N = 4_000


def fra_months(birth_year: int) -> int:
    """42 U.S.C. 416(l) for births from 1943 on; nothing before."""
    if birth_year < 1943:
        raise KeyError(f"no full retirement age for {birth_year}")
    return 792 + 2 * min(max(birth_year - 1954, 0), 6)


@pytest.fixture(scope="module")
def months():
    table = load_2026_table()
    return {
        (sex, year): m.quiet_months(
            table.row(sex, year)["raw"],
            EVEN,
            first_age=744,
            late_ages=m.EVEN_LATE_AGES,
            source=f"6.B5.1, {sex}, {year}",
        )
        for sex in ("male", "female")
        for year in range(2009, 2021)
    }


def people(born: date, year: int, n: int = 1, first_id: int = 1, **columns):
    """``n`` unclaimed people born on one day, as they stand in ``year``."""
    data = {
        "person_id": np.arange(first_id, first_id + n, dtype=np.int64),
        "year": year,
        "age": year - born.year,
        "sex": "male",
        "birth_year": born.year,
        "birth_month": born.month,
        "birth_day": born.day,
        "weight": 2.0,
        "claimed": False,
        "claim_year": pd.array([pd.NA] * n, dtype="Int64"),
    }
    return pd.DataFrame(data | columns)


def context(year: int, draw: int = 0) -> PeriodContext:
    return PeriodContext(
        period_index=1, year=year, draw_index=draw, metadata={}
    )


def step(frame, year, months, *, draw=0, last_row=2020, seed=SEED, **kwargs):
    return c.claim_by_month(
        frame,
        context(year, draw),
        np.random.default_rng(0),
        months=months,
        last_row=last_row,
        seed=seed,
        fra_schedule=kwargs.pop("fra_schedule", fra_months),
        **kwargs,
    )


def refusal(code):
    return pytest.raises(c.ClaimingPlanError, match=f"^{code}: ")


def close(hits, n: int, share) -> bool:
    share = float(share)
    return abs(hits / n - share) < 4 * (share * (1 - share) / n) ** 0.5


def old_step(frame, year):
    table = load_2026_table()
    raw = table.row("male", 2020)["categories"]
    pmf = {age: raw[f"age{age}"] for age in range(62, 67)}
    pmf |= dict.fromkeys((67, 68, 69), raw["age67_69"] / 3)
    pmf[70] = raw["age70plus"]
    total = sum(pmf.values())
    schedule = ClaimingSchedule(
        {("male", 2020): {age: x / total for age, x in pmf.items()}}
    )
    return apply_claiming(
        frame, context(year), np.random.default_rng(1), schedule=schedule
    )


# --- The hand cases -------------------------------------------------------


def test_case_1_past_months_have_no_share(months):
    born = date(1961, 6, 15)
    plan = c.months_ahead(
        "male",
        born,
        2025,
        months=months,
        last_row=2020,
        fra_schedule=fra_months,
    )
    assert min(plan.shares) == 763
    this_year = sum(plan.shares[month] for month in range(763, 775))
    assert this_year == Fraction(717, 6806)
    out = step(people(born, 2025, N), 2025, months)
    assert close(out["claimed"].sum(), N, Fraction(717, 6806))
    assert out["claim_age_months"].min() >= 763
    # The old step brings in everybody whose drawn age has gone by.
    assert old_step(people(born, 2025, N), 2025)["claimed"].mean() > 0.38


def test_case_2_months_count_from_the_birthday(months):
    born = date(1958, 8, 15)
    plan = c.months_ahead(
        "male",
        born,
        2025,
        months=months,
        last_row=2020,
        fra_schedule=fra_months,
    )
    assert (min(plan.shares), plan.fra) == (797, 800)
    this_year = sum(plan.shares[month] for month in range(797, 809))
    assert this_year == Fraction(46835, 70848)
    left = Fraction("5.0") * 7 / 11 + Fraction("32.6")
    assert plan.shares[800] == (Fraction("19.5") + Fraction(5, 11)) / left
    assert round(float(plan.shares[800]), 4) == 0.5577
    out = step(people(born, 2025, N), 2025, months)
    # Case 3: 0.1781 would come from whole ages, without claims at FRA.
    assert close(out["claimed"].sum(), N, Fraction(46835, 70848))
    assert close(out["claim_at_fra"].sum(), N, plan.shares[800])
    assert (out.loc[out["claim_at_fra"], "claim_age_months"] == 800).all()


def test_case_4_the_pile_stands_at_the_own_full_retirement_age(months):
    frame = people(date(1960, 3, 15), 2025, N)
    at_fra = step(frame, 2025, months).query("claim_at_fra")
    assert len(at_fra) > N / 4
    assert (at_fra["claim_age_months"] == 804).all()
    assert (at_fra["claim_age"] == 67).all()
    assert not at_fra["claimed"].any() and at_fra["claim_year"].isna().all()
    law = SSAParameters(
        nawi={},
        wage_base={},
        pia_factors=(0.9, 0.32, 0.15),
        fra_months_by_birth_year=[(1960, 804)],
        early_monthly_rates=(5 / 900, 5 / 1200),
        early_first_bracket_months=36,
        pe_us_revision="INVENTED",
    )
    # The old step paid them for a claim at 66 and 0 months.
    assert 1 - early_reduction(804 - 792, law) == pytest.approx(0.9333, 1e-4)
    assert (early := 804 - at_fra["claim_age_months"]).eq(0).all()
    assert 1 - early_reduction(int(early.max()), law) == 1
    in_2026 = step(at_fra.assign(year=2026, age=66), 2026, months)
    assert not in_2026["claimed"].any()
    in_2027 = step(in_2026.assign(year=2027, age=67), 2027, months)
    assert in_2027["claimed"].all() and (in_2027["claim_year"] == 2027).all()


def test_case_5_nothing_is_left_past_70():
    frame = pd.concat(
        [
            people(date(1953, 5, 5), 2025),
            people(date(1935, 5, 5), 2025, first_id=2, sex="female"),
            # 840 was reached in December 2024 by the law's day.
            people(date(1955, 1, 1), 2025, first_id=3),
        ],
        ignore_index=True,
    )
    log = {}
    # Neither a row nor a full retirement age is looked up.
    out = step(frame, 2025, {}, fra_schedule=None, claim_log=log)
    assert out["claim_plan"].tolist() == ["no_month_left"] * 3
    assert not out["claimed"].any() and out["claim_age_months"].isna().all()
    assert log[2025]["no_month_left"] == {"people": 3, "weight": 6.0}
    assert log[2025]["outside"] == {"people": 0, "weight": 0.0}


def test_the_last_month_is_still_a_month(months):
    out = step(people(date(1955, 1, 2), 2025), 2025, months)
    assert out["claim_age_months"].tolist() == [840]
    assert out["claimed"].all() and out["claim_plan"].isna().all()


def test_case_6_earlier_claims_stay_and_unknown_ones_stop(months):
    frame = people(date(1949, 5, 5), 2025, claimed=True).assign(
        claim_year=pd.array([2011], dtype="Int64")
    )
    out = step(frame, 2025, months)
    pd.testing.assert_frame_equal(out[list(frame)], frame)
    for column in ("claimed", "claim_year"):
        with refusal("CLAIM_HISTORY_MISSING"):
            step(frame.drop(columns=column), 2025, months)
    unknown = frame.assign(claimed=pd.array([pd.NA], dtype="boolean"))
    with refusal("CLAIM_HISTORY_MISSING"):
        step(unknown, 2025, months)
    unknown = people(date(1962, 5, 5), 2025, claimed=None)
    with refusal("CLAIM_HISTORY_MISSING"):
        step(unknown, 2025, months)


def invented_rows():
    def row(at_62, at_63, at_64):
        raw = dict.fromkeys(
            ("age65_before_fra", "age66_at_fra", "age66_after_fra"), 0.0
        )
        raw |= {"age67_69": 0.0, "age70plus": 0.0}
        raw |= {"age62": at_62, "age63": at_63, "age64": at_64}
        return m.quiet_months(
            raw,
            EVEN,
            first_age=744,
            late_ages=m.EVEN_LATE_AGES,
            source="invented",
        )

    return {
        ("male", 2025): row(0.5, 0.25, 0.25),
        ("male", 2026): row(0.2, 0.6, 0.2),
    }


def test_case_7_each_year_of_age_takes_the_row_in_which_it_begins():
    born = date(1963, 2, 2)
    plan = partial(
        c.months_ahead,
        "male",
        born,
        2025,
        months=invented_rows(),
        fra_schedule=fra_months,
    )

    def by_age(found):
        return [
            sum(found.shares.get(age * 12 + k, 0) for k in range(12))
            for age in (62, 63, 64)
        ]

    half, eighth = Fraction(1, 2), Fraction(1, 8)
    assert by_age(plan(last_row=2026)) == [half, 3 * eighth, eighth]
    assert by_age(plan(last_row=2025)) == [half, half / 2, half / 2]
    out = step(people(born, 2025, N), 2025, invented_rows(), last_row=2026)
    assert close((out["claim_age"] == 63).sum(), N, 0.375)


def test_case_8_births_and_arrivals_do_not_stop_the_run(months):
    unknown = pd.array([pd.NA], dtype="boolean")
    frame = pd.concat(
        [
            people(date(1961, 6, 15), 2026),
            people(date(2026, 6, 15), 2026, first_id=2).assign(
                claimed=unknown,
                birth_month=np.nan,
                birth_day=np.nan,
                entry_kind="maternal_birth",
            ),
            people(date(1963, 3, 3), 2026, first_id=3).assign(
                claimed=unknown, entry_kind="immigrant_cohort"
            ),
        ],
        ignore_index=True,
    )
    log = {}
    out = step(frame, 2026, months, claim_log=log)
    assert out["claim_age_months"].notna().tolist() == [True, False, False]
    assert out["claimed"].dtype == bool
    assert not out["claimed"].iloc[1:].any()
    assert log[2026]["outside"] == {"people": 1, "weight": 2.0}


# --- Law, state and refusals ----------------------------------------------


@pytest.mark.parametrize(
    ("born", "year", "first"),
    [
        (date(1963, 6, 1), 2025, 745),
        (date(1963, 6, 2), 2025, 744),
        (date(1963, 6, 3), 2025, 745),
        (date(1963, 1, 1), 2025, 745),
        (date(1963, 12, 2), 2025, 744),
    ],
)
def test_the_first_claim_month_follows_the_day_of_birth(
    months, born, year, first
):
    plan = c.months_ahead(
        "male",
        born,
        year,
        months=months,
        last_row=2020,
        fra_schedule=fra_months,
    )
    assert min(plan.shares) == first
    one = Fraction("23.5") / 12 / Fraction("83.6")
    assert plan.shares[first] == one * (first - 743)
    assert sum(plan.shares.values()) == 1


def test_nobody_is_asked_before_the_first_claim_month(months):
    late = people(date(1963, 12, 15), 2025)
    assert step(late, 2025, months)["claim_age_months"].isna().all()
    # January 2026 is month 745, the first that counts.
    out = step(late.assign(year=2026, age=63), 2026, months)
    assert out["claim_age_months"].min() >= 745
    # Whether they have claimed is known by law until then.
    out = step(late.assign(claimed=None), 2025, months)
    assert out["claimed"].tolist() == [False]


def test_the_pile_needs_a_quiet_row_in_every_year(months):
    ask = partial(
        step, people(date(1945, 6, 15), 2010), 2010, fra_schedule=fra_months
    )
    ask(months)
    with refusal("ROW_MISSING"):
        ask({key: x for key, x in months.items() if key[1] > 2010})
    # The year of age that is running in January 2009 began in 2008.
    with refusal("ROW_MISSING"):
        step(people(date(1946, 6, 15), 2009), 2009, months)
    with refusal("ROW_MISSING"):
        step(people(date(1961, 6, 15), 2025), 2025, months, last_row=2021)


def test_a_missing_full_retirement_age_is_named(months):
    def none_for_1961(year):
        raise KeyError(year)

    frame = people(date(1961, 6, 15), 2025)
    for schedule in (none_for_1961, lambda year: 788):
        with refusal("FRA_MISSING"):
            step(frame, 2025, months, fra_schedule=schedule)


def test_rows_for_the_later_first_month_serve_only_them(months):
    table = load_2026_table()
    later = {
        ("male", year): m.quiet_months(
            table.row("male", year)["raw"],
            EVEN,
            first_age=745,
            late_ages=m.EVEN_LATE_AGES,
            source="6.B5.1",
        )
        for year in range(2009, 2021)
    }
    ask = partial(c.months_ahead, "male", last_row=2020)
    law = {"fra_schedule": fra_months}
    born = date(1963, 6, 15)
    assert (
        ask(born, 2025, months=later, **law).shares
        == ask(born, 2025, months=months, **law).shares
    )
    with refusal("FIRST_MONTH_MISSING"):
        ask(date(1963, 6, 2), 2025, months=later, **law)


def test_birth_dates_are_needed_from_62_on(months):
    frame = people(date(1961, 6, 15), 2025)
    for column in ("birth_month", "birth_day"):
        with refusal("BIRTH_DATE_MISSING"):
            step(frame.drop(columns=column), 2025, months)
        with refusal("BIRTH_DATE_MISSING"):
            step(frame.assign(**{column: np.nan}), 2025, months)
    with refusal("BIRTH_DATE_MISSING"):
        step(frame.assign(birth_month=2, birth_day=30), 2025, months)
    young = people(date(1990, 6, 15), 2025).drop(
        columns=["birth_month", "birth_day"]
    )
    assert not step(young, 2025, months)["claimed"].any()


def test_a_whole_age_plan_stops_the_step(months):
    old = old_step(people(date(1973, 6, 15), 2025), 2025)
    assert old["claim_age"].notna().all() and not old["claimed"].any()
    with refusal("PLAN_WITHOUT_MONTH"):
        step(old, 2025, months)


def test_conversions_pass_without_a_draw(months):
    base = people(date(1958, 8, 15), 2025, 4)
    frame = base.assign(
        di_entitled=[True, False, False, False],
        di_converted=[False, True, True, False],
        di_conversion_year=pd.array([pd.NA, 2025, 2025, 2024], "Int64"),
        entry_kind=[pd.NA, pd.NA, "immigrant_cohort", pd.NA],
        claimed=pd.array([pd.NA, False, pd.NA, False], "boolean"),
    )
    out = step(frame, 2025, months)
    assert out["claimed"].tolist() == [False, True, True, True]
    assert out["claim_year"].tolist() == [pd.NA, 2025, 2025, 2024]
    assert out["claim_age_months"].isna().all()
    assert not out["claim_at_fra"].any()


def test_a_plan_that_disability_overtook_is_drawn_again(months):
    frame = people(date(1961, 6, 15), 2025, 50).assign(
        claim_age_months=pd.array([750] * 50, "Int64"),
        claim_age=pd.array([62] * 50, "Int64"),
        claim_at_fra=False,
    )
    with refusal("PLAN_PASSED"):
        step(frame, 2025, months)
    log = {}
    out = step(
        frame.assign(di_award_year=pd.array([2023] * 50, "Int64")),
        2025,
        months,
        claim_log=log,
    )
    assert out["claim_age_months"].min() >= 763
    assert log[2025]["drawn_again"] == {"people": 50, "weight": 100.0}
    # While the award lasts, the plan rests.
    out = step(frame.assign(di_entitled=True), 2025, months)
    assert (out["claim_age_months"] == 750).all()
    assert not out["claimed"].any()


def planned(born, year, month, n=1, **columns):
    """People with one open plan, drawn in an earlier year."""
    return people(born, year, n).assign(
        claim_age_months=pd.array([month] * n, "Int64"),
        claim_age=pd.array([month // 12] * n, "Int64"),
        claim_at_fra=month == 804,
        **columns,
    )


def test_a_plan_drawn_again_has_the_shares_of_the_months_ahead(months):
    award = pd.array([2023] * N, "Int64")
    frame = planned(date(1961, 6, 15), 2025, 750, N, di_award_year=award)
    out = step(frame, 2025, months)
    # As in case 1: the months that passed during the award have no share.
    assert close(out["claimed"].sum(), N, Fraction(717, 6806))
    assert out["claim_age_months"].nunique() > 50


def test_a_plan_still_ahead_outlasts_an_award(months):
    award = pd.array([2023] * 50, "Int64")
    frame = planned(date(1961, 6, 15), 2025, 790, 50, di_award_year=award)
    log = {}
    out = step(frame, 2025, months, claim_log=log)
    assert (out["claim_age_months"] == 790).all()
    assert log[2025]["drawn_again"]["people"] == 0


@pytest.mark.parametrize("month", [750, 804, 830])
def test_somebody_who_converts_needs_no_plan_any_more(month):
    """Born 15 June 1960, so the FRA of 804 months falls in June 2027."""
    frame = planned(date(1960, 6, 15), 2027, month).assign(
        di_award_year=pd.array([2022], "Int64"),
        di_entitled=False,
        di_converted=True,
        di_conversion_year=pd.array([2027], "Int64"),
    )
    log = {}
    # No row and no full retirement age is looked up: nothing is drawn.
    out = step(frame, 2027, {}, fra_schedule=None, claim_log=log)
    later = out.assign(year=2028, age=68, di_converted=False)
    for seen in (out, step(later, 2028, {}, fra_schedule=None)):
        assert seen["claimed"].tolist() == [True]
        assert seen["claim_year"].tolist() == [2027]
        assert seen["claim_age_months"].isna().all()
        assert seen["claim_age"].isna().all()
        assert seen["claim_plan"].isna().all()
        assert not seen["claim_at_fra"].any()
    assert log[2027]["drawn_again"]["people"] == 0


def test_the_log_carries_the_assumptions_behind_the_plans(months):
    everyone, pile = m.EVERYONE_CLAIMS_BY_70, m.PILE_AT_67_ASSUMED
    for born, labels in (
        (date(1958, 8, 15), [everyone]),
        (date(1961, 6, 15), [everyone, pile]),
    ):
        log = {}
        out = step(people(born, 2025), 2025, months, claim_log=log)
        assert log[2025]["labels"] == labels
        # Nobody draws a second plan, so the next year has nothing to say.
        step(out.assign(year=2026), 2026, months, claim_log=log)
        assert log[2026]["labels"] == []


def test_the_step_works_behind_the_entrant_adapter(months):
    frame = people(date(1961, 6, 15), 2025, 3).assign(
        entry_kind=[pd.NA, "immigrant_cohort", pd.NA]
    )
    adapter = EntrantClaimingAdapter(
        partial(
            c.claim_by_month,
            months=months,
            last_row=2020,
            seed=SEED,
            fra_schedule=fra_months,
        )
    )
    wrapped = adapter(frame, context(2025), np.random.default_rng(0))
    alone = step(frame, 2025, months)
    for column in ("claimed", "claim_age_months", "claim_year"):
        assert wrapped[column].tolist() == alone[column].tolist()


# --- Properties -----------------------------------------------------------


def test_order_and_company_change_nobodys_month(months):
    frame = people(date(1961, 6, 15), 2025, 400)
    alone = step(frame, 2025, months).set_index("person_id")
    more = pd.concat(
        [people(date(1959, 2, 2), 2025, 300, first_id=1_000), frame],
        ignore_index=True,
    ).sample(frac=1, random_state=3)
    mixed = step(more, 2025, months)
    assert list(mixed.index) == list(more.index)
    assert list(mixed["person_id"]) == list(more["person_id"])
    mixed = mixed.set_index("person_id").loc[alone.index]
    assert mixed["claim_age_months"].equals(alone["claim_age_months"])


def test_draws_differ_and_repeat(months):
    frame = people(date(1961, 6, 15), 2025, 400)
    first = step(frame, 2025, months, draw=0)["claim_age_months"]
    assert step(frame, 2025, months, draw=0)["claim_age_months"].equals(first)
    for other in ({"draw": 1}, {"seed": SEED + 1}):
        again = step(frame, 2025, months, **other)["claim_age_months"]
        assert (again != first).mean() > 0.8


def test_shares_come_back_over_many_draws(months):
    born = date(1963, 6, 15)
    out = step(people(born, 2025, N), 2025, months)
    plan = c.months_ahead(
        "male",
        born,
        2025,
        months=months,
        last_row=2020,
        fra_schedule=fra_months,
    )
    ages = out["claim_age"].value_counts()
    for age in range(62, 71):
        share = sum(plan.shares.get(age * 12 + k, 0) for k in range(12))
        assert close(ages.get(age, 0), N, share), age


def engine(months, **kwargs):
    def keep(frame, context, rng, *marital):
        return frame

    def marital(frame, context, rng):
        return MaritalStepResult(
            sim_years=frame[["person_id", "year"]],
            births=pd.DataFrame(columns=["parent_person_id", "birth_year"]),
        )

    claiming = partial(
        c.claim_by_month,
        months=months,
        last_row=2020,
        seed=SEED,
        fra_schedule=fra_months,
        **kwargs,
    )

    def household(frame, context, marital, rng):
        return frame

    return ProjectionEngine(
        PeriodModules(
            mortality=keep,
            aging=advance_age,
            marital_core=marital,
            fertility=household,
            disability=keep,
            earnings=keep,
            claiming=claiming,
            household_composition=household,
        )
    )


def test_a_restart_brings_no_wave_of_claims(months):
    n = 2_000
    ids = np.arange(1, n + 1, dtype=np.int64)
    born = 1947 + ids % 18
    dates = c.draw_birth_dates(ids, born, seed=5)
    # Births on 1 January 1947 turned 62 in 2008, which has no quiet row.
    dates["birth_day"] = dates["birth_day"].clip(lower=2)
    opening = pd.DataFrame(
        {
            "person_id": ids,
            "year": 2008,
            "age": 2008 - born,
            "birth_year": born,
            "sex": np.where(ids % 4 < 2, "female", "male"),
            "weight": 1.0,
            "claimed": False,
            "claim_year": pd.array([pd.NA] * n, "Int64"),
        }
    ).join(dates)
    run = engine(months).project(opening, end_year=2030, draw_index=0)
    slices = {int(x["year"].iloc[0]): x for x in run.slices}
    stopped = slices[2024].drop(
        columns=["claim_age_months", "claim_at_fra", "claim_age", "claim_plan"]
    )
    again = engine(months).project(stopped, end_year=2030, draw_index=0)
    whole = (slices[2025]["claim_year"] == 2025).sum()
    parted = (again.slices[1]["claim_year"] == 2025).sum()
    open_plans = (~slices[2024]["claimed"] & (born <= 1963)).sum()
    share = (whole + parted) / 2 / open_plans
    error = (2 * open_plans * share * (1 - share)) ** 0.5
    assert whole > 50
    assert abs(whole - parted) < 4 * error

    last = slices[2030]
    claimed = last[last["claimed"]]
    assert (claimed["claim_age_months"] >= 744).all()
    assert claimed["claim_year"].min() >= 2009
    assert last.loc[born <= 1959, "claimed"].all()
    # Claim years are those of the claim months, for every single person.
    for row in claimed.itertuples():
        base = date(row.birth_year, row.birth_month, row.birth_day)
        base -= timedelta(days=1)
        month = base.year * 12 + base.month - 1 + row.claim_age_months
        assert month // 12 == row.claim_year


def _by_the_day(born: date, months_of_age: int) -> date:
    """The first of the calendar month in which an age in months begins."""
    day = born - timedelta(days=1)
    seen, month = 0, (day.year, day.month)
    while seen < months_of_age:
        day += timedelta(days=1)
        if (day.year, day.month) != month:
            month, seen = (day.year, day.month), seen + 1
    return date(*month, 1)


@pytest.mark.parametrize("year", range(1955, 1963))
def test_months_agree_with_a_count_day_by_day(months, year):
    for month, day in ((1, 1), (1, 2), (3, 1), (8, 15), (12, 2), (12, 31)):
        born = date(year, month, day)
        counted_from = year - (month == day == 1)
        fra = 792 + 2 * min(counted_from - 1954, 6)
        at_fra = _by_the_day(born, fra)
        frame = people(born, at_fra.year, 40)
        out = step(frame, at_fra.year, months)
        piles = out[out["claim_at_fra"]]
        assert len(piles) and (piles["claim_age_months"] == fra).all()
        assert (piles["claim_year"] == at_fra.year).all()
        before = step(
            people(born, at_fra.year - 1, 40), at_fra.year - 1, months
        )
        piles = before[before["claim_at_fra"]]
        assert len(piles) and not piles["claimed"].any()


# --- Birth dates for frames that have only a year --------------------------


def test_drawn_birth_dates_are_even_and_keyed_by_person():
    ids = np.arange(1, 7_301)
    drawn = c.draw_birth_dates(ids, np.full(7_300, 1961), seed=1)
    assert list(drawn) == ["birth_month", "birth_day"]
    days = [
        date(1961, *x).timetuple().tm_yday
        for x in drawn.itertuples(index=False)
    ]
    assert (min(days), max(days)) == (1, 365)
    halves = np.histogram(days, bins=5, range=(0.5, 365.5))[0]
    assert (abs(halves - 1_460) < 4 * (7_300 * 0.16) ** 0.5).all()
    some = c.draw_birth_dates(ids[::-7], np.full(1_043, 1961), seed=1)
    assert some.to_numpy().tolist() == drawn.to_numpy()[::-7].tolist()
    other = c.draw_birth_dates(ids, np.full(7_300, 1961), seed=2)
    assert (other != drawn).any(axis=1).mean() > 0.9
    leap = c.draw_birth_dates(ids, np.full(7_300, 1960), seed=1)
    assert ((leap["birth_month"] == 2) & (leap["birth_day"] == 29)).any()
    assert c.BIRTH_DATE_DRAWN == "BIRTH_DATE_DRAWN"
