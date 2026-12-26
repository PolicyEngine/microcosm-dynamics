"""Pay from 2025 on for made-up people of 2024, and the rules that stop it."""

from __future__ import annotations

import math
import pickle
import runpy
import sys
from dataclasses import FrozenInstanceError, replace
from decimal import Decimal
from fractions import Fraction
from functools import cache
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.engine import forward_earnings
from populace_dynamics.engine.earnings_domain import EarningsDomainAdapter
from populace_dynamics.engine.forward_earnings import ProjectedWageIndex
from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.engine.rng import (
    ProjectionModule,
    ProjectionRNGRegistry,
)
from populace_dynamics.engine.steps import apply_earnings
from populace_dynamics.joined.pay_start_2024 import (
    NO_PAY_AFTER_THE_AWARD,
    NO_PAY_AFTER_THE_CLAIM,
    PAY_AFTER_RECOVERY,
    WORK_GOES_ON,
    LawState,
    check_memory,
    generator_for,
    law_state,
    pay_after_award,
    pay_after_claim,
    reference_group,
    wages_of,
    with_memory,
)
from populace_dynamics.joined.run_calendar import JoinedRunError
from populace_dynamics.joined.yearly_table import (
    ROSTER,
    STAGE_1,
    TABLES,
    check_year,
)
from populace_dynamics.older_earnings import (
    OlderEarningsError,
    OlderEarningsLaw,
)
from tests.test_m6_engine_correlated_refresh import _correlated
from tests.test_m6_engine_forward_earnings import _generator, _pools
from tests.test_older_earnings import _hand_law

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import fit_pay_law_2024 as program  # noqa: E402
from joined_run_invented.families import todays_law  # noqa: E402

SEED = 20261225
MEMORY = tuple(ROSTER["pay_memory"])
UNKNOWN = float("nan")
INDEX = dict.fromkeys(range(1970, 2025), 1000.0)
LAW_INDEX = ProjectedWageIndex(
    {2022: 1000.0, 2024: 1000.0}, math.log(1000), 0.0, 2024
)
FITTED = replace(_generator(), boundary_year=2024, wage_index=LAW_INDEX)
OLDER = _hand_law(index=LAW_INDEX)
REFERENCE = pd.DataFrame({"value": [0.2, 0.4, 0.6, 0.8], "weight": 1.0})
ADA = 11


def refused(code, function, *arguments, **named):
    with pytest.raises(JoinedRunError) as caught:
        function(*arguments, **named)
    assert caught.value.code == code, str(caught.value)
    return str(caught.value)


def typed(cells, columns):
    kinds = {
        name: "object" if kind.startswith("text") else kind
        for name, kind in columns.items()
    }
    return cells.reindex(columns=list(columns)).astype(kinds)


def people_of_2024(*people):
    """The roster and past pay of ``(id, birth year, pay)``.

    ``pay`` maps years to dollars, and ``earnings`` is 0 if 2024 is unknown.
    """
    ids = [person for person, _, _ in people]
    born = np.array([born for _, born, _ in people], dtype=np.int64)
    known = [pay.get(2024, UNKNOWN) for _, _, pay in people]
    cells = pd.DataFrame(
        {
            "person_id": ids,
            "year": 2024,
            "birth_year": born,
            "birth_month": 7,
            "birth_day": 2,
            "birth_date_drawn": False,
            "age": 2024 - born,
            "sex": "female",
            "weight": np.arange(len(ids)) + 1.5,
            "household_id": ids,
            "entry_kind": "incumbent",
            "marital_status": "never_married",
            "di_entitled": False,
            "di_converted": False,
            "di_event": "none",
            "claimed": False,
            "earnings": np.nan_to_num(np.array(known, dtype=np.float64)),
        }
    )
    columns = {n: k for group in STAGE_1 for n, k in ROSTER[group].items()}
    past = pd.DataFrame(
        [
            (person, year, amount, "filled", None)
            for person, _, pay in people
            for year, amount in pay.items()
        ],
        columns=list(TABLES["past_pay"]),
    )
    return typed(cells, columns), typed(past, TABLES["past_pay"])


def model_for(roster, past, fitted=FITTED, older=OLDER):
    state = law_state(roster, past, REFERENCE, INDEX)
    return generator_for(state, fitted, older, index=INDEX)


def step(roster, model, year, last, seed=0):
    """A year of the run: everybody a year older, and pay by the law."""
    roster = roster.assign(age=roster["age"] + 1, year=year)
    registry = ProjectionRNGRegistry(draw_index=seed, n_periods=last - 2024)
    context = PeriodContext(
        period_index=year - 2024,
        year=year,
        draw_index=seed,
        metadata={},
        rng_registry=registry,
        person_ordinals={
            person: n for n, person in enumerate(sorted(roster["person_id"]))
        },
    )
    rng = registry.generator(year - 2024, ProjectionModule.EARNINGS)
    return apply_earnings(roster, context, rng, model=model)


def disability(year, awards, recoveries):
    """Somebody's cells at the end of ``year``, as the yearly step has them.

    Each is a year or several. In a year with both, the recovery came first.
    """
    awards, recoveries = (
        [when for when in np.atleast_1d(years).tolist() if when <= year]
        for years in (awards, recoveries)
    )
    ended = any(when > awards[-1] for when in recoveries) if awards else True
    return {
        "di_entitled": not ended,
        "di_award_year": awards[-1] if awards else pd.NA,
        "di_recovery_year": recoveries[-1] if recoveries else pd.NA,
    }


def run(
    people,
    *,
    last=2031,
    awards=None,
    recoveries=None,
    claims=None,
    not_insured=(),
    award_rule=NO_PAY_AFTER_THE_AWARD,
    claim_rule=NO_PAY_AFTER_THE_CLAIM,
    fitted=FITTED,
    touched=None,
):
    """Every year's roster, with the events written in as they happen.

    ``touched`` is a dictionary for each year's table of recoveries.
    """
    awards, recoveries = awards or {}, recoveries or {}
    claims = claims or {}
    roster, past = people_of_2024(*people)
    ids = roster["person_id"]
    model = model_for(roster, past, fitted)
    roster = with_memory(roster, model)
    check_year(roster, 2024, groups=(*STAGE_1, "pay_memory"))
    check_memory(roster)
    rosters = {2024: roster}
    for year in range(2025, last + 1):
        roster = step(roster, model, year, last)
        for person in awards | recoveries:
            cells = disability(
                year, awards.get(person, []), recoveries.get(person, [])
            )
            for name, cell in cells.items():
                roster.loc[ids == person, name] = cell
        for person, when in claims.items():
            # In a roster nobody has claimed who gets a disability benefit.
            out = not roster.loc[ids == person, "di_entitled"].item()
            roster.loc[ids == person, "claimed"] = when <= year and out
            roster.loc[ids == person, "claim_year"] = when
        stopped = pay_after_award(roster, award_rule)
        roster = stopped.roster
        if touched is not None:
            touched[year] = stopped.after_recovery
        here = [who for who in not_insured if claims[who] <= year]
        roster = pay_after_claim(roster, claim_rule, not_insured=here).roster
        check_memory(roster)
        rosters[year] = roster
    return rosters


def lines(rosters, person):
    """Pay and memory by year, in thousands."""
    out = {}
    for year, roster in rosters.items():
        row = roster.set_index("person_id").loc[person]
        cells = row[["earnings", "gen_earn_w2", "gen_earn_w4"]]
        out[year] = tuple(cells.astype(float) / 1000)
    return out


# --- The row of 2024 and those by hand ---------------------------------------

KNOWN = {2022: 40_000.0, 2024: 50_000.0}
#: The pay of each year, and in brackets the memory.
ADAS = {
    2024: (50, 50, 40),
    2025: (50, 50, 40),
    2026: (20, 20, 50),
    2027: (20, 20, 50),
    2028: (80, 80, 20),
    2029: (80, 80, 20),
    2030: (80, 80, 80),
    2031: (80, 80, 80),
}
AFTER_2027 = {
    2026: (20, 20, 50),
    2027: (20, 20, 50),
    2028: (0, 0, 20),
    2029: (0, 0, 20),
    2030: (0, 0, 0),
}
SECOND_AWARD = {
    2026: (20, 20, 50),
    2027: (0, 20, 50),
    2028: (80, 80, 20),
    2029: (0, 80, 20),
    2030: (0, 0, 80),
}
CLAIM_IN_2026 = {
    2026: (20, 20, 50),
    2027: (0, 20, 50),
    2028: (0, 0, 20),
    2029: (0, 0, 20),
    2030: (0, 0, 0),
}


def same(found, wanted):
    for year, cells in wanted.items():
        assert found[year] == pytest.approx(cells, rel=1e-9, nan_ok=True), year


def test_ada_in_2024():
    roster, past = people_of_2024((ADA, 1980, KNOWN))
    row = with_memory(roster, model_for(roster, past)).iloc[0]
    assert row["earnings_domain"]
    assert row["earnings"] == row["gen_earn_w2"] == 50_000
    assert row["realized_earn_2014"] == 50_000
    assert row["gen_earn_w4"] == row["realized_earn_2012"] == 40_000
    # 45 over 1,000 lies above all four, so the rank is the largest.
    assert row["u_w"] == 0.999


@pytest.mark.parametrize(
    ("events", "wanted"),
    [
        ({}, ADAS),
        ({"awards": {ADA: 2027}}, AFTER_2027),
        (
            {"awards": {ADA: 2026}},
            {
                2026: (20, 20, 50),
                2027: (0, 20, 50),
                2028: (0, 0, 20),
                2029: (0, 0, 20),
                2030: (0, 0, 0),
            },
        ),
        (
            {"awards": {ADA: 2026}, "recoveries": {ADA: 2027}},
            {
                2026: (20, 20, 50),
                2027: (0, 20, 50),
                2028: (80, 80, 20),
                2029: (80, 80, 20),
                2030: (80, 80, 80),
            },
        ),
        (
            {"awards": {ADA: 2026}, "recoveries": {ADA: 2028}},
            {
                2026: (20, 20, 50),
                2027: (0, 20, 50),
                2028: (0, 0, 20),
                2029: (0, 0, 20),
                2030: (50, 50, 0),
            },
        ),
        ({"claims": {ADA: 2027}}, AFTER_2027),
        ({"claims": {ADA: 2027}, "not_insured": [ADA]}, ADAS),
        ({"awards": {ADA: 2027}, "award_rule": WORK_GOES_ON}, ADAS),
        ({"claims": {ADA: 2027}, "claim_rule": WORK_GOES_ON}, ADAS),
        (
            {"awards": {ADA: 2020}},
            {
                2024: (50, 50, 40),
                2025: (0, 50, 40),
                2026: (0, 0, 50),
                2028: (0, 0, 0),
            },
        ),
        (
            {"awards": {ADA: 2020}, "recoveries": {ADA: 2025}},
            {
                2025: (0, 50, 40),
                2026: (20, 20, 50),
                2027: (20, 20, 50),
                2028: (80, 80, 20),
            },
        ),
        (
            {"awards": {ADA: (2026, 2028)}, "recoveries": {ADA: 2027}},
            SECOND_AWARD,
        ),
        # A later award hides the claim, but doesn't undo it.
        ({"claims": {ADA: 2026}, "awards": {ADA: 2028}}, CLAIM_IN_2026),
        (
            {
                "claims": {ADA: 2026},
                "awards": {ADA: 2028},
                "award_rule": WORK_GOES_ON,
            },
            CLAIM_IN_2026,
        ),
        (
            {
                "claims": {ADA: 2026},
                "awards": {ADA: 2028},
                "award_rule": WORK_GOES_ON,
                "not_insured": [ADA],
            },
            ADAS,
        ),
        # A recovery of an earlier period doesn't end the new one.
        (
            {"awards": {ADA: 2026}, "recoveries": {ADA: 2019}},
            {2026: (20, 20, 50), 2027: (0, 20, 50), 2030: (0, 0, 0)},
        ),
    ],
    ids=[
        "nothing",
        "award in 2027",
        "award in 2026",
        "recovery in 2027",
        "recovery in 2028",
        "claim in 2027",
        "claim without coverage",
        "award, work goes on",
        "claim, work goes on",
        "award in 2020",
        "recovery in 2025",
        "a second award",
        "award after the claim",
        "award after the claim, work goes on",
        "award after a claim without coverage",
        "recovery before the award",
    ],
)
def test_ada_by_hand(events, wanted):
    found = lines(run([(ADA, 1980, KNOWN)], **events), ADA)
    same(found, wanted)


@pytest.mark.parametrize(
    ("born", "pay", "wanted"),
    [
        (
            1961,
            KNOWN,
            {
                2024: (50, 50, 40),
                2026: (25, 25, 50),
                2027: (25, 25, 50),
                2028: (12.5, 12.5, 25),
                2029: (12.5, 12.5, 25),
                2030: (6.25, 6.25, 12.5),
            },
        ),
        (
            1961,
            {2024: 50_000.0},
            {
                2024: (50, 50, UNKNOWN),
                2026: (12.5, 12.5, 50),
                2027: (12.5, 12.5, 50),
                2028: (6.25, 6.25, 12.5),
                2030: (3.125, 3.125, 6.25),
            },
        ),
        (
            1980,
            {2022: 0.0, 2024: 0.0},
            {
                2024: (0, 0, 0),
                2026: (50, 50, 0),
                2027: (50, 50, 0),
                2028: (20, 20, 50),
                2029: (20, 20, 50),
                2030: (80, 80, 20),
            },
        ),
    ],
    ids=["born 1961", "2022 unknown", "known 0"],
)
def test_others_by_hand(born, pay, wanted):
    rosters = run([(ADA, born, pay)])
    same(lines(rosters, ADA), wanted)
    inside = {
        y: bool(r["earnings_domain"].iloc[0]) for y, r in rosters.items()
    }
    assert inside == {year: year < born + 70 for year in rosters}


@pytest.mark.parametrize(
    ("awards", "recoveries", "wanted"),
    [
        (2026, 2027, {2028: 20_000}),
        (2020, 2025, {2026: 50_000}),
        ((2026, 2028), 2027, {2028: 20_000}),
        # The law drew the 0 itself, so no other pay is there to follow.
        (2026, 2028, {}),
        (2025, 2027, {}),
        (2027, (), {}),
    ],
)
def test_whose_pay_follows_the_last_one_after_a_recovery(
    awards, recoveries, wanted
):
    events = {"awards": {ADA: awards}, "recoveries": {ADA: recoveries}}
    touched = {}
    people = [(ADA, 1980, KNOWN), (5, 1980, KNOWN)]
    run(people, last=2030, touched=touched, **events)
    found = {}
    for year, table in touched.items():
        assert list(table) == ["person_id", "rule", "last_pay", "weight"]
        if len(table):
            person, rule, last_pay, weight = table.iloc[0]
            assert (len(table), person, weight) == (1, ADA, 1.5)
            assert rule == "pay_after_recovery_follows_last_pay"
            found[year] = last_pay
    assert PAY_AFTER_RECOVERY == "pay_after_recovery_follows_last_pay"
    assert found == pytest.approx(wanted, rel=1e-9)


def test_a_claim_stops_the_pay_that_followed_the_last_one():
    events = {"awards": {ADA: 2026}, "recoveries": {ADA: 2027}}
    events["claims"] = {ADA: 2027}
    touched = {}
    rosters = run([(ADA, 1980, KNOWN)], last=2028, touched=touched, **events)
    assert touched[2028]["last_pay"].tolist() == pytest.approx([20_000])
    same(lines(rosters, ADA), {2027: (0, 20, 50), 2028: (0, 0, 20)})


def test_a_recovery_in_the_year_of_the_award_leaves_no_year_without_pay():
    cells = {"di_award_year": 2025, "di_recovery_year": 2025}
    stopped = pay_after_award(inside(2026, **cells), NO_PAY_AFTER_THE_AWARD)
    assert stopped.people.empty and stopped.after_recovery.empty
    cells = {"di_award_year": 2024, "di_recovery_year": 2025}
    stopped = pay_after_award(inside(2026, **cells), NO_PAY_AFTER_THE_AWARD)
    assert stopped.people.empty and len(stopped.after_recovery) == 1
    # Under the other rule no year of a benefit is without pay.
    stopped = pay_after_award(inside(2026, **cells), WORK_GOES_ON)
    assert stopped.after_recovery.empty


def test_the_chance_sees_the_0_and_the_amount_the_last_pay():
    seen = []

    class SeesPay:
        def draw_sign(self, last, age, uniforms):
            seen.append(last.tolist())
            return np.ones(len(last), dtype=np.int64)

    fitted = replace(FITTED, shared_gate=SeesPay(), zero_anchor_gate=SeesPay())
    events = {"awards": {ADA: 2026}, "recoveries": {ADA: 2027}}
    people = [(ADA, 1980, KNOWN)]
    rosters = run(people, last=2028, fitted=fitted, **events)
    # The draws of 2026 and 2028.
    assert seen == [[50_000.0], [0.0]]
    # From 20,000 the hand-made law goes to 80,000, and from 0 to 50,000.
    assert lines(rosters, ADA)[2028] == pytest.approx((80, 80, 20))


def test_from_65_on_the_chance_follows_the_last_pay_too(monkeypatch):
    seen = []
    draw = OlderEarningsLaw.draw

    def seeing(self, age, year, last, earlier, uniforms):
        seen.append((age, year, last, earlier))
        return draw(self, age, year, last, earlier, uniforms)

    monkeypatch.setattr(OlderEarningsLaw, "draw", seeing)
    events = {"awards": {ADA: 2026}, "recoveries": {ADA: 2027}}
    touched = {}
    rosters = run([(ADA, 1961, KNOWN)], last=2028, touched=touched, **events)
    found = lines(rosters, ADA)
    same(found, {2027: (0, 25, 50), 2028: (12.5, 12.5, 25)})
    # At 67 nothing in the draw is the 0 of 2027.
    assert seen[-1] == pytest.approx((67, 2028, 25_000, 50_000))
    assert touched[2028]["last_pay"].tolist() == pytest.approx([25_000])


def test_somebody_born_in_2004_stays_outside_and_is_counted():
    people = [(ADA, 1980, KNOWN), (5, 2004, {2024: 8_000.0})]
    rosters = run(people)
    row = rosters[2024].set_index("person_id").loc[5]
    assert row["earnings"] == 8_000 and not row["earnings_domain"]
    assert row[list(MEMORY[1:])].isna().all()
    for year in range(2025, 2032):
        row = rosters[year].set_index("person_id").loc[5]
        assert row["earnings"] == 0 and not row["earnings_domain"]
        assert row[list(MEMORY[1:])].isna().all()
    left_out = law_state(*people_of_2024(*people), REFERENCE, INDEX).left_out
    assert left_out.values.tolist() == [[5, 2.5, "under_25"]]


# --- Who's inside ------------------------------------------------------------


def test_everybody_is_inside_or_left_out_with_a_reason():
    people = [
        (1, 1999, {2024: 1.0}),  # 25
        (2, 2000, {2024: 1.0}),  # 24
        (3, 1955, {2024: 0.0}),  # 69, a known 0
        (4, 1954, {2024: 1.0}),  # 70
        (5, 1980, {2022: 7.0}),  # no row of 2024
        (6, 1980, {2024: UNKNOWN}),
        (7, 2010, {}),
        (8, 1950, {}),
    ]
    roster, past = people_of_2024(*people)
    roster.loc[roster["person_id"] == 6, "earnings"] = 30_000.0
    state = law_state(roster, past, REFERENCE, INDEX)
    assert list(state.people) == ["person_id", "u_w", "pay_2024", "pay_2022"]
    assert state.people["person_id"].tolist() == [1, 3]
    assert state.people["pay_2024"].tolist() == [1.0, 0.0]
    assert state.people["pay_2022"].isna().all()
    left = state.left_out
    assert list(left) == ["person_id", "weight", "reason"]
    assert dict(zip(left["person_id"], left["reason"], strict=True)) == {
        2: "under_25",
        4: "over_69",
        5: "pay_unknown",
        6: "pay_unknown",
        7: "under_25",
        8: "over_69",
    }
    weights = roster.set_index("person_id")["weight"]
    assert left["weight"].tolist() == weights[left["person_id"]].tolist()
    # The roster keeps the pay of whoever the law doesn't take.
    model = generator_for(state, FITTED, OLDER, index=INDEX)
    after = with_memory(roster, model)
    assert after["earnings"].tolist() == roster["earnings"].tolist()
    check_memory(after)
    with pytest.raises(FrozenInstanceError):
        state.people = left


def test_a_start_without_anybody_or_without_the_law():
    nobody, no_pay = people_of_2024()
    state = law_state(nobody, no_pay, REFERENCE, INDEX)
    assert state.people.empty and state.left_out.empty
    child, pay = people_of_2024((1, 2015, {}))
    after = with_memory(child, model_for(child, pay))
    check_year(after, 2024, groups=(*STAGE_1, "pay_memory"))
    assert after["earnings_domain"].tolist() == [False]


# --- The rank ----------------------------------------------------------------


def rank_of(pay, born=1980, weights=(1, 1, 1, 1), index=INDEX):
    roster, past = people_of_2024((1, born, {2024: 0.0} | pay))
    reference = REFERENCE.assign(weight=np.array(weights, dtype=float))
    return law_state(roster, past, reference, index).people["u_w"].iloc[0]


@pytest.mark.parametrize(
    ("value", "weights", "rank"),
    [
        (0.5, (1, 1, 1, 1), 0.5),
        (0.4, (1, 1, 1, 1), 0.375),
        (0.0, (1, 1, 1, 1), 0.001),
        (0.9, (1, 1, 1, 1), 0.999),
        (0.5, (1, 1, 1, 3), 1 / 3),
        (0.8, (1, 1, 1, 3), 0.75),
    ],
)
def test_the_rank_by_hand(value, weights, rank):
    found = rank_of({2024: value * 1000}, weights=weights)
    assert found == pytest.approx(rank, abs=1e-12)


def test_the_rank_takes_each_years_index_and_ages_25_to_64_alone():
    index = INDEX | {2023: 100.0, 2024: 110.0}
    assert rank_of({2023: 50.0, 2024: 55.0}, index=index) == 0.5
    # The mean of three years, 0.5, and not the one in the middle.
    assert rank_of({2022: 0.0, 2023: 300.0, 2024: 1200.0}) == 0.5
    # Pay of 24 and an unknown year don't count, that of 25 does.
    pay = {2004: 9e8, 2005: 300.0, 2006: UNKNOWN, 2024: 700.0}
    assert rank_of(pay) == 0.5
    # Born in 1957: 64 in 2021, 65 in 2022.
    assert rank_of({2021: 500.0, 2022: 9e8, 2024: 9e8}, born=1957) == 0.5
    # At 67, with no known year up to 64.
    assert rank_of({2022: 9e8, 2024: 9e8}, born=1957) == 0.5


def test_the_rank_against_a_sum_over_all_people():
    rng = np.random.default_rng(SEED)
    for _ in range(50):
        size = int(rng.integers(1, 30))
        reference = pd.DataFrame(
            {
                "value": rng.integers(0, 6, size) / 8,
                "weight": rng.integers(1, 9, size).astype(float),
            }
        )
        people = [
            (n, 1980, {2024: float(rng.integers(0, 7)) * 125})
            for n in range(5)
        ]
        state = law_state(*people_of_2024(*people), reference, INDEX)
        for (_, _, pay), found in zip(
            people, state.people["u_w"], strict=True
        ):
            value, weight = reference["value"], reference["weight"]
            below = weight[value < pay[2024] / 1000].sum()
            equal = weight[value == pay[2024] / 1000].sum()
            rank = (below + equal / 2) / weight.sum()
            assert found == pytest.approx(min(max(rank, 0.001), 0.999))


def panel(*rows):
    names = ["person_id", "period", "earnings", "age", "weight"]
    return pd.DataFrame(rows, columns=names)


def test_the_reference_group_has_a_mean_and_the_last_weight():
    rows = panel(
        (2, 2024, 0.0, 40, 5.0),
        (1, 2024, 1100.0, 64, 3.0),
        (1, 2022, 500.0, 62, 2.0),
        (2, 2022, 600.0, 38, 4.0),
    )
    index = {2022: 1000.0, 2024: 1100.0}
    found = reference_group(rows, index)
    assert list(found) == ["value", "weight"]
    assert found.values.tolist() == [[0.75, 3.0], [0.3, 5.0]]
    refused("WAGE_INDEX_MISSING", reference_group, rows, {2024: 1100.0})
    for column, cell in (
        ("earnings", UNKNOWN),
        ("earnings", -1.0),
        ("age", 24),
        ("age", 65),
        ("weight", 0.0),
        ("period", 2022),
        ("period", 2022.5),
        ("period", UNKNOWN),
        ("period", np.inf),
        ("person_id", pd.NA),
    ):
        wrong = rows.astype({"person_id": "Int64", "period": float})
        wrong["age"] = wrong["age"].astype(float)
        wrong.loc[1, column] = cell
        refused("BAD_PANEL", reference_group, wrong, index)
    refused("BAD_PANEL", reference_group, rows.iloc[:0], index)
    refused("WRONG_COLUMNS", reference_group, rows.drop(columns="age"), index)


def test_the_reference_group_is_the_same_for_shuffled_rows():
    wages = todays_law().nawi
    rows = program.made_up_panel(wages, seed=3, people=300)
    rows = rows[rows["age"] <= 64]
    # Weights that differ by year, so that the last one matters.
    rows = rows.assign(weight=rows["weight"] + rows["period"])
    wanted = reference_group(rows, wages)
    rng = np.random.default_rng(SEED + 5)
    for _ in range(10):
        found = reference_group(rows.sample(frac=1, random_state=rng), wages)
        pd.testing.assert_frame_equal(found, wanted, check_exact=True)


def test_a_panel_of_other_things_than_numbers_is_refused():
    rows = panel((1, 2022, 500.0, 40, 2.0), (1, 2024, 1000.0, 42, 3.0))
    before = rows.copy()
    found = reference_group(rows, INDEX).values.tolist()
    assert found == [[0.75, 3.0]]
    # Nullable columns are fine, but a missing cell isn't skipped.
    nullable = rows.astype({"person_id": "Int64", "earnings": "Float64"})
    assert reference_group(nullable, INDEX).values.tolist() == found
    for name in ("earnings", "weight", "period", "age"):
        gap = rows.astype({name: "Float64"})
        gap.loc[0, name] = pd.NA
        refused("BAD_PANEL", reference_group, gap, INDEX)
    for name in list(rows):
        for cells in (
            [True, True],
            [True, 1],
            ["1", "1"],
            pd.Series([None, 1], dtype="object"),
            pd.to_timedelta([1, 2], unit="D"),
        ):
            wrong = rows.assign(**{name: cells})
            refused("WRONG_COLUMNS", reference_group, wrong, INDEX)
    floats = rows.astype({"person_id": float})
    refused("WRONG_COLUMNS", reference_group, floats, INDEX)
    twice = pd.concat([rows, rows[["weight"]]], axis=1)
    refused("WRONG_COLUMNS", reference_group, twice, INDEX)
    labels = rows.set_axis([7, 7])
    assert reference_group(labels, INDEX).values.tolist() == found
    pd.testing.assert_frame_equal(rows, before)


def test_a_wage_is_a_number_above_0():
    rows = panel((1, 2022, 500.0, 40, 2.0), (1, 2024, 1000.0, 42, 3.0))
    good = (1000, 1000.0, np.int16(1000), Fraction(1000), Decimal(1000))
    for wage in good:
        found = reference_group(rows, {2022: wage, 2024: 1000.0})
        assert found.values.tolist() == [[0.75, 3.0]]
    for wage in (
        True,
        np.True_,
        "1000",
        None,
        pd.NA,
        np.ma.masked,
        np.timedelta64(1000, "D"),
        UNKNOWN,
        np.inf,
        Decimal("NaN"),
        0,
        -1.0,
    ):
        index = {2022: wage, 2024: 1000.0}
        refused("WAGE_INDEX_MISSING", reference_group, rows, index)


def test_a_wage_belongs_to_a_whole_year():
    index = {2022: 1000.0, 2024: 1100.0}
    for kind in ("int64", "int16", "float64", "Int64", "object"):
        years = pd.Series([2024, 2022, 2024], dtype=kind)
        assert wages_of(years, index).tolist() == [1100.0, 1000.0, 1100.0]
    day = pd.Timestamp(2022, 1, 1)
    for year in (2022.5, "2022", UNKNOWN, None, pd.NA, day):
        years = pd.Series([2024, year], dtype="object")
        refused("WAGE_INDEX_MISSING", wages_of, years, index)


# --- The law -----------------------------------------------------------------


def test_the_fitted_law_does_not_change():
    maps = dict(FITTED.realized_earn_2014_by_person)
    roster, past = people_of_2024((ADA, 1980, KNOWN), (12, 1970, {2024: 3.0}))
    model = model_for(roster, past)
    assert FITTED.realized_earn_2014_by_person == maps
    assert model.after_69 == "leave" and model.law is OLDER
    assert model.domain_person_ids == {ADA, 12}
    inner = model.base.generator
    assert inner.realized_earn_2012_by_person == {ADA: 40_000.0}
    assert inner.pools is FITTED.pools


def test_a_law_that_does_not_fit_the_run_is_refused():
    roster, past = people_of_2024((ADA, 1980, KNOWN))
    state = law_state(roster, past, REFERENCE, INDEX)

    def ask(code, fitted=FITTED, index=INDEX):
        refused(code, generator_for, state, fitted, OLDER, index=index)

    ask("LAW_OF_ANOTHER_YEAR", replace(FITTED, boundary_year=2014))
    ask(
        "LAW_OF_ANOTHER_YEAR",
        replace(FITTED, wage_index=replace(LAW_INDEX, boundary_year=2014)),
    )
    for year in (2022, 2024):
        ask("WAGE_INDEX_DIFFERS", index=INDEX | {year: 1000.0 * (1 + 2e-9)})
        ask(
            "WAGE_INDEX_MISSING",
            index={y: v for y, v in INDEX.items() if y != year},
        )
        actual = {y: v for y, v in LAW_INDEX.actual.items() if y != year}
        ask(
            "WAGE_INDEX_DIFFERS",
            replace(FITTED, wage_index=replace(LAW_INDEX, actual=actual)),
        )
    close = INDEX | {2022: 1000.0 * (1 + 5e-10)}
    generator_for(state, FITTED, OLDER, index=close)
    more = replace(
        _correlated(rho=0.5), boundary_year=2024, wage_index=LAW_INDEX
    )
    ask("LAW_WITH_MORE_MEMORY", more)
    other = replace(OLDER, wage_index=replace(LAW_INDEX, slope=0.01))
    with pytest.raises(OlderEarningsError, match="wage_path_differs"):
        generator_for(state, FITTED, other, index=INDEX)


# --- Refused tables ----------------------------------------------------------


def test_a_wrong_start_is_refused():
    roster, past = people_of_2024((ADA, 1980, KNOWN), (12, 1970, KNOWN))
    model = model_for(roster, past)
    next_year = roster.assign(year=2025, age=roster["age"] + 1)
    refused("NOT_THE_START", law_state, next_year, past, REFERENCE, INDEX)
    refused("NOT_THE_START", with_memory, next_year, model)

    def ask(code, roster=roster, past=past, reference=REFERENCE, index=INDEX):
        text = refused(code, law_state, roster, past, reference, index)
        assert str(ADA) not in text

    paid = past["year"] == 2024
    ask("PAY_OF_2024_DISAGREES", roster.assign(earnings=50_000.01))
    ask("REPEATED_PERSON", roster.assign(person_id=12))
    ask("WRONG_AGE", roster.assign(age=40))
    ask("BAD_WEIGHT", roster.assign(weight=0.0))
    ask("WRONG_COLUMNS", roster.drop(columns="weight"))
    ask("WRONG_COLUMNS", past=past.drop(columns="labor_origin"))
    ask("REPEATED_KEY", past=pd.concat([past, past[paid]]))
    ask("WRONG_YEAR", past=past.assign(year=past["year"] + 1))
    ask("BAD_AMOUNT", past=past.assign(labor=past["labor"].where(paid, -1.0)))
    ask("BAD_AMOUNT", past=past.assign(labor=np.inf))
    # Pay that nobody knows isn't a known 0.
    ask("BAD_AMOUNT", past=past.assign(labor_origin="unknown"))
    for gone in (2022, 2024):
        index = {y: v for y, v in INDEX.items() if y != gone}
        ask("WAGE_INDEX_MISSING", index=index)
    ask("WAGE_INDEX_MISSING", index=INDEX | {2022: 0.0})
    ask("BAD_REFERENCE", reference=REFERENCE.iloc[:0])
    ask("BAD_REFERENCE", reference=REFERENCE.assign(value=UNKNOWN))
    ask("BAD_REFERENCE", reference=REFERENCE.assign(weight=0.0))
    ask("WRONG_COLUMNS", reference=REFERENCE[["value"]])
    # A generator of other people, in whose maps pay of 2024 is another.
    refused(
        "PAY_OF_2024_DISAGREES",
        with_memory,
        roster.assign(earnings=1.0),
        model,
    )


def test_pay_of_others_stays_out_and_the_tables_stay_as_they_are():
    roster, past = people_of_2024((ADA, 1980, KNOWN), (12, 1970, KNOWN))
    given = [roster.copy(), past.copy()]
    state = law_state(roster, past, REFERENCE, INDEX)
    # 12's pay under another number: 12 is left out by name, 99 is nobody.
    moved = past.assign(person_id=past["person_id"].replace(12, 99))
    other = law_state(roster, moved, REFERENCE, INDEX)
    assert other.people["person_id"].tolist() == [ADA]
    assert other.left_out.values.tolist() == [[12, 2.5, "pay_unknown"]]
    # Labels of rows say nothing, not even the same one twice.
    labels = law_state(
        roster.set_axis([3, 3]), past.set_axis([5] * 4), REFERENCE, INDEX
    )
    pd.testing.assert_frame_equal(labels.people, state.people)
    model = generator_for(state, FITTED, OLDER, index=INDEX)
    after = with_memory(roster, model)
    twice = with_memory(roster.set_axis([3, 3]), model)
    pd.testing.assert_frame_equal(twice.reset_index(drop=True), after)
    # What the caller does to the state later doesn't reach the law.
    state.people["pay_2024"] = 1.0
    pd.testing.assert_frame_equal(with_memory(roster, model), after)
    for table, before in zip((roster, past), given, strict=True):
        pd.testing.assert_frame_equal(table, before)


def test_a_wrong_state_of_the_law_is_refused():
    roster, past = people_of_2024((ADA, 1980, KNOWN), (12, 1970, {2024: 0.0}))
    state = law_state(roster, past, REFERENCE, INDEX)

    def ask(code, people, left_out=state.left_out):
        wrong = LawState(people, left_out)
        refused(code, generator_for, wrong, FITTED, OLDER, index=INDEX)

    people = state.people
    ask("REPEATED_PERSON", pd.concat([people, people.assign(pay_2024=1.0)]))
    ask("WRONG_COLUMNS", people.drop(columns="u_w"))
    for name, cell in (
        ("pay_2024", UNKNOWN),
        ("pay_2024", -1.0),
        ("pay_2024", np.inf),
        ("pay_2022", -1.0),
        ("pay_2022", np.inf),
        ("u_w", UNKNOWN),
        ("u_w", 1.01),
    ):
        ask("BAD_STATE", people.assign(**{name: cell}))


def test_a_law_for_other_people_is_refused():
    roster, past = people_of_2024((ADA, 1980, KNOWN), (12, 1970, KNOWN))
    model = model_for(roster, past)
    for others in (roster.iloc[:1], roster.assign(person_id=[7, 8])):
        text = refused("OTHER_PEOPLE", with_memory, others, model)
        assert "12" not in text


@cache
def ada_and_ben():
    return run([(ADA, 1980, KNOWN), (5, 2004, {2024: 8.0})], last=2028)


def inside(year, **cells):
    """Ada inside the law, beside Ben outside it, in a roster of ``year``."""
    roster = ada_and_ben()[year].copy()
    for name, cell in cells.items():
        roster.loc[roster["person_id"] == ADA, name] = cell
    return roster


def test_a_memory_that_cannot_be_right_is_refused():
    for year in (2024, 2025, 2026):
        check_memory(inside(year))
        for name in ("u_w", "gen_earn_w2", "realized_earn_2014"):
            for cell in (UNKNOWN, -1.0, np.inf):
                refused(
                    "MEMORY_DISAGREES",
                    check_memory,
                    inside(year, **{name: cell}),
                )
        refused("MEMORY_DISAGREES", check_memory, inside(year, u_w=1.01))
        for name in MEMORY[1:]:
            roster = inside(year)
            roster.loc[roster["person_id"] == 5, name] = 0.0
            text = refused("MEMORY_DISAGREES", check_memory, roster)
            assert "1" in text and "5" not in text
    for year in (2024, 2025):
        cells = {"gen_earn_w4": UNKNOWN, "realized_earn_2012": UNKNOWN}
        check_memory(inside(year, **cells))
    for year in (2026, 2027, 2028):
        roster = inside(year, gen_earn_w4=UNKNOWN)
        refused("MEMORY_DISAGREES", check_memory, roster)
    # From 2028 on the pay before the last is any amount that the law drew.
    check_memory(inside(2028, gen_earn_w4=7.0))
    # Each of these is a number that could stand there, but not beside the
    # others: pay of 2024 is one number, and an odd year repeats or is 0.
    for year, name in (
        (2024, "realized_earn_2014"),
        (2024, "gen_earn_w4"),
        (2025, "gen_earn_w2"),
        (2025, "gen_earn_w4"),
        (2025, "earnings"),
        (2026, "gen_earn_w4"),
        (2027, "gen_earn_w4"),
        (2027, "earnings"),
    ):
        refused("MEMORY_DISAGREES", check_memory, inside(year, **{name: 7.0}))
    refused(
        "MEMORY_DISAGREES", check_memory, inside(2025, gen_earn_w4=UNKNOWN)
    )
    # The 0 has to stand in both columns of an even year.
    refused("MEMORY_DISAGREES", check_memory, inside(2026, earnings=0.0))
    check_memory(inside(2025, earnings=0.0))
    roster = inside(2026)
    refused("WRONG_COLUMNS", check_memory, roster.drop(columns="u_w"))
    roster.loc[0, "year"] = 2025
    refused("WRONG_YEAR", check_memory, roster)


def test_wrong_words_and_people_are_refused():
    roster = inside(2026)
    others = ("", " ", None, pd.NA, np.array([WORK_GOES_ON] * 2))
    for rule in (*others, NO_PAY_AFTER_THE_CLAIM):
        refused("UNKNOWN_RULE", pay_after_award, roster, rule)
    for rule in (*others, NO_PAY_AFTER_THE_AWARD):
        refused("UNKNOWN_RULE", pay_after_claim, roster, rule, not_insured=[])
    claims = roster.assign(claimed=roster["person_id"] == ADA)
    for people, code in (
        ([True], "NOT_A_WHOLE_NUMBER"),
        ([11.0], "NOT_A_WHOLE_NUMBER"),
        (["11"], "NOT_A_WHOLE_NUMBER"),
        ("11", "NOT_A_WHOLE_NUMBER"),
        ([pd.NA], "NOT_A_WHOLE_NUMBER"),
        (np.ma.array([11], mask=[True]), "NOT_A_WHOLE_NUMBER"),
        (np.array([11], dtype="m8[D]"), "NOT_A_WHOLE_NUMBER"),
        (None, "NOT_INSURED_IS_NO_LIST"),
        (11, "NOT_INSURED_IS_NO_LIST"),
        (np.array(11), "NOT_INSURED_IS_NO_LIST"),
    ):
        text = refused(
            code,
            pay_after_claim,
            claims,
            NO_PAY_AFTER_THE_CLAIM,
            not_insured=people,
        )
        assert "11" not in text
    for people in ([11, 11], np.array([11], np.int8), iter([11])):
        exempt = pay_after_claim(
            claims, NO_PAY_AFTER_THE_CLAIM, not_insured=people
        )
        assert exempt.people.empty
    for rule in (WORK_GOES_ON, NO_PAY_AFTER_THE_CLAIM):
        for who in (ADA, 999):
            text = refused(
                "NOT_A_CLAIMANT",
                pay_after_claim,
                roster,
                rule,
                not_insured=[who],
            )
            assert str(who) not in text
    with pytest.raises(TypeError):
        pay_after_claim(roster, WORK_GOES_ON)
    twice = pd.concat([roster, roster])
    refused("REPEATED_PERSON", pay_after_award, twice, WORK_GOES_ON)


def test_unknown_pay_never_becomes_a_known_0():
    def award(roster):
        return pay_after_award(roster, NO_PAY_AFTER_THE_AWARD)

    def claim(roster):
        return pay_after_claim(roster, NO_PAY_AFTER_THE_CLAIM, not_insured=())

    for year in (2025, 2026):
        cells = {"di_entitled": True, "di_award_year": 2020, "claimed": True}
        for function in (award, claim, check_memory):
            for name, cell, code in (
                ("earnings", UNKNOWN, "EARNINGS_MISSING"),
                ("earnings", np.inf, "EARNINGS_MISSING"),
                ("earnings", -1.0, "EARNINGS_NEGATIVE"),
                ("weight", UNKNOWN, "BAD_WEIGHT"),
                ("weight", 0.0, "BAD_WEIGHT"),
                ("year", 2023, "WRONG_YEAR"),
            ):
                roster = inside(year, **cells)
                if name == "year":
                    roster["year"] = cell
                roster.loc[roster["person_id"] == ADA, name] = cell
                refused(code, function, roster)


def test_an_award_of_an_unknown_year_is_refused():
    for cells in (
        {"di_entitled": True},
        {"di_conversion_year": 2025},
        {"di_recovery_year": 2026},
    ):
        roster = inside(2026, **cells)
        refused(
            "AWARD_YEAR_UNKNOWN",
            pay_after_award,
            roster,
            NO_PAY_AFTER_THE_AWARD,
        )
        assert pay_after_award(roster, WORK_GOES_ON).people.empty
        roster["di_award_year"] = roster["di_award_year"].fillna(2020)
        stopped = pay_after_award(roster, NO_PAY_AFTER_THE_AWARD)
        assert stopped.people["person_id"].tolist() == [ADA]
    # An award year that belongs to an earlier benefit doesn't help.
    for cells in ({"di_entitled": True}, {"di_conversion_year": 2025}):
        cells |= {"di_award_year": 2020, "di_recovery_year": 2022}
        refused(
            "AWARD_YEAR_UNKNOWN",
            pay_after_award,
            inside(2026, **cells),
            NO_PAY_AFTER_THE_AWARD,
        )
    # Outside the law there's no pay to stop, so nobody asks.
    roster = inside(2026)
    roster["di_entitled"] = roster["person_id"] != ADA
    assert pay_after_award(roster, NO_PAY_AFTER_THE_AWARD).people.empty
    # One that ended before this year stops nobody's pay.
    roster = inside(2026, di_recovery_year=2025)
    assert pay_after_award(roster, NO_PAY_AFTER_THE_AWARD).people.empty


@pytest.mark.parametrize(
    "name", ["di_award_year", "di_recovery_year", "di_conversion_year"]
)
def test_a_disability_year_after_the_rosters_is_refused(name):
    def claim(roster, rule):
        return pay_after_claim(roster, rule, not_insured=())

    cells = {"di_entitled": True, "di_award_year": 2020}
    ahead = inside(2026, **(cells | {name: 2027}))
    outside = inside(2026)
    outside.loc[outside["person_id"] != ADA, name] = 2027
    for function, rule in (
        (pay_after_award, NO_PAY_AFTER_THE_AWARD),
        (claim, NO_PAY_AFTER_THE_CLAIM),
    ):
        text = refused("DISABILITY_YEAR_AHEAD", function, ahead, rule)
        assert "in 1 row(s)" in text and "2027" not in text
        # The rule that stops nobody doesn't ask.
        assert function(ahead, WORK_GOES_ON).people.empty
        assert function(outside, rule).people.empty


# --- Whom a rule stops -------------------------------------------------------


@pytest.mark.parametrize(
    ("entitled", "award", "recovery", "conversion", "stops"),
    [
        (True, 2020, pd.NA, pd.NA, True),
        (False, 2020, pd.NA, 2025, True),
        (False, 2020, 2026, pd.NA, True),
        (False, 2020, 2025, pd.NA, False),
        # The benefit ended in the year of its award.
        (False, 2020, 2020, pd.NA, False),
        # The same years, but the award came after the recovery.
        (True, 2020, 2020, pd.NA, True),
        # Without a benefit at the start, and nobody knows since when.
        (False, 2015, pd.NA, pd.NA, False),
        (True, 2026, pd.NA, pd.NA, False),
    ],
)
def test_pay_stops_as_long_as_the_benefit_runs(
    entitled, award, recovery, conversion, stops
):
    roster = inside(
        2026,
        di_entitled=entitled,
        di_award_year=award,
        di_recovery_year=recovery,
        di_conversion_year=conversion,
    )
    stopped = pay_after_award(roster, NO_PAY_AFTER_THE_AWARD)
    assert stopped.people["person_id"].tolist() == [ADA] * stops
    assert (stopped.roster["earnings"].iloc[0] == 0) == stops


def test_the_people_whom_a_rule_stops():
    roster = inside(2026, di_award_year=2024, di_entitled=True)
    before = roster.copy()
    stopped = pay_after_award(roster, NO_PAY_AFTER_THE_AWARD)
    pd.testing.assert_frame_equal(roster, before)
    names = ["person_id", "rule", "earnings_before", "weight"]
    assert list(stopped.people) == names
    row = stopped.people.iloc[0]
    assert (row["person_id"], row["rule"]) == (ADA, NO_PAY_AFTER_THE_AWARD)
    assert row["earnings_before"] == pytest.approx(20_000, rel=1e-9)
    assert row["weight"] == 1.5
    assert stopped.roster["earnings_domain"].tolist() == [True, False]
    # A conversion doesn't end it.
    later = inside(2026, di_award_year=2024, di_conversion_year=2025)
    assert len(pay_after_award(later, NO_PAY_AFTER_THE_AWARD).people) == 1


@pytest.mark.parametrize(
    ("claimed", "claim_year", "stops"),
    [
        (True, 2025, True),
        (True, 2026, False),
        (True, pd.NA, True),
        (False, 2030, False),
        (False, pd.NA, False),
    ],
)
def test_the_year_of_a_claim(claimed, claim_year, stops):
    roster = inside(2026, claimed=claimed, claim_year=claim_year)
    stopped = pay_after_claim(roster, NO_PAY_AFTER_THE_CLAIM, not_insured=())
    assert len(stopped.people) == stops
    assert (stopped.roster["earnings"].iloc[0] == 0) == stops


@pytest.mark.parametrize(
    ("plan", "claim_year", "award", "conversion", "stops"),
    [
        ("drawn", 2025, 2026, pd.NA, True),
        ("drawn", 2022, 2023, 2025, True),
        # Before 2025, and the award came later.
        ("file", pd.NA, 2025, pd.NA, True),
        ("file", pd.NA, 2024, pd.NA, False),
        # In one year, so the roster doesn't say which came first.
        ("drawn", 2025, 2025, pd.NA, False),
        # The plan's month came during the benefit, or never.
        ("drawn", 2025, 2020, pd.NA, False),
        ("drawn", 2030, 2026, pd.NA, False),
        ("never", pd.NA, 2026, pd.NA, False),
        (None, pd.NA, 2026, pd.NA, False),
    ],
)
def test_a_later_award_does_not_undo_a_claim(
    plan, claim_year, award, conversion, stops
):
    roster = inside(
        2026,
        claimed=False,
        claim_plan=plan,
        claim_year=claim_year,
        di_entitled=conversion is pd.NA,
        di_award_year=award,
        di_conversion_year=conversion,
    )
    rule = NO_PAY_AFTER_THE_CLAIM
    stopped = pay_after_claim(roster, rule, not_insured=())
    assert stopped.people["person_id"].tolist() == [ADA] * stops
    assert list(stopped.after_recovery) == [
        "person_id",
        "rule",
        "last_pay",
        "weight",
    ]
    assert stopped.after_recovery.empty
    if stops:
        exempt = pay_after_claim(roster, rule, not_insured=[ADA])
        assert exempt.people.empty
    else:
        refused(
            "NOT_A_CLAIMANT", pay_after_claim, roster, rule, not_insured=[ADA]
        )


@pytest.mark.parametrize(
    ("plan", "claim_year", "refuses"),
    [
        ("file", pd.NA, True),
        ("drawn", 2022, True),
        # The benefit began before 2025, so this claim came later.
        ("drawn", 2025, False),
        ("never", pd.NA, False),
        (None, pd.NA, False),
    ],
)
def test_an_old_claim_beside_an_award_of_an_unknown_year_is_refused(
    plan, claim_year, refuses
):
    def claim(roster, rule=NO_PAY_AFTER_THE_CLAIM):
        return pay_after_claim(roster, rule, not_insured=())

    made = {"claim_plan": plan, "claim_year": claim_year}
    earlier = {"di_award_year": 2018, "di_recovery_year": 2020}
    for benefit in (
        {"di_entitled": True},
        {"di_conversion_year": 2025},
        # The award year is that of a benefit before this one.
        {"di_entitled": True} | earlier,
        {"di_conversion_year": 2025} | earlier,
    ):
        roster = inside(2026, **made, **benefit)
        if refuses:
            refused("AWARD_YEAR_UNKNOWN", claim, roster)
        else:
            assert claim(roster).people.empty
        assert claim(roster, WORK_GOES_ON).people.empty
        # Outside the law there's no pay to stop, so nobody asks.
        roster["earnings_domain"] = False
        assert claim(roster).people.empty
    # The award year of a benefit that ended doesn't matter.
    roster = inside(2026, claimed=True, di_recovery_year=2021, **made)
    assert claim(roster).people["person_id"].tolist() == [ADA]


@pytest.mark.parametrize("award", [2020, pd.NA])
@pytest.mark.parametrize(
    ("recovery", "claim_year", "refuses"),
    [
        # The benefit began again after the claim or before it.
        (2026, 2025, True),
        (2025, 2026, True),
        (2026, pd.NA, False),
        # Pay of the claim's own year stays, whatever came first.
        (2026, 2027, False),
        # Before 2025 the benefit began again too, so before this claim.
        (2024, 2025, False),
    ],
)
def test_a_claim_beside_a_benefit_that_began_again_is_refused(
    award, recovery, claim_year, refuses
):
    cells = {"di_award_year": award, "di_recovery_year": recovery}
    cells |= {"claim_plan": "drawn", "claim_year": claim_year}

    def claim(roster, rule=NO_PAY_AFTER_THE_CLAIM):
        return pay_after_claim(roster, rule, not_insured=())

    for runs in ({"di_entitled": True}, {"di_conversion_year": 2027}):
        roster = inside(2027, **cells, **runs)
        if refuses:
            refused("AWARD_YEAR_UNKNOWN", claim, roster)
        else:
            assert claim(roster).people.empty
        assert claim(roster, WORK_GOES_ON).people.empty
        # With the year of the new award everybody can see what came first.
        known = inside(2027, **(cells | runs | {"di_award_year": 2027}))
        stops = claim_year in (2025, 2026) if claim_year is not pd.NA else 0
        assert len(claim(known).people) == stops


def test_a_roster_without_people_stays_one():
    nobody = inside(2026).iloc[:0]
    for stopped in (
        pay_after_award(nobody, NO_PAY_AFTER_THE_AWARD),
        pay_after_claim(nobody, NO_PAY_AFTER_THE_CLAIM, not_insured=()),
    ):
        pd.testing.assert_frame_equal(stopped.roster, nobody)
        assert stopped.people.empty and stopped.after_recovery.empty
        check_memory(stopped.roster)


def test_pay_of_2024_is_nobodys_to_stop():
    roster = inside(2024, di_entitled=True, di_award_year=2020, claimed=True)
    for stopped in (
        pay_after_award(roster, NO_PAY_AFTER_THE_AWARD),
        pay_after_claim(roster, NO_PAY_AFTER_THE_CLAIM, not_insured=()),
    ):
        assert stopped.people.empty
        pd.testing.assert_frame_equal(stopped.roster, roster)
    # So nobody asks for the year of an award either.
    roster = inside(2024, di_entitled=True, claim_plan="file")
    for stopped in (
        pay_after_award(roster, NO_PAY_AFTER_THE_AWARD),
        pay_after_claim(roster, NO_PAY_AFTER_THE_CLAIM, not_insured=()),
    ):
        assert stopped.people.empty
    # No rule stopped pay in 2023, so no pay follows one from before it.
    roster = inside(2024, di_award_year=2020, di_recovery_year=2023)
    stopped = pay_after_award(roster, NO_PAY_AFTER_THE_AWARD)
    assert stopped.after_recovery.empty


# --- Properties --------------------------------------------------------------


def drawn_people(rng, size=8, ages=(18, 75)):
    """Made-up people of 2024 with some years of pay, some of it unknown."""
    people = []
    for person in rng.permutation(size) + 100:
        born = 2024 - int(rng.integers(*ages))
        pay = {
            year: float(rng.choice([0.0, UNKNOWN, rng.uniform(1, 90_000)]))
            for year in range(max(born + 15, 2010), 2025)
            if rng.random() < 0.9
        }
        people.append((int(person), born, pay))
    return people


def drawn_events(rng, last):
    """Somebody's years to ``last``, one event a year at most, and a claim.

    The answer is the periods of disability as pairs of first and last year,
    the year of a conversion and that of the claim.
    """
    periods, conversion = [], None
    for year in range(2015, last + 1):
        running = bool(periods) and periods[-1][1] is None
        if conversion or rng.random() > (0.35 if running else 0.12):
            continue
        if not running:
            periods.append([year, None])
        elif rng.random() < 0.8:
            periods[-1][1] = year
        else:
            conversion = year
    claim = int(rng.integers(2015, 2035)) if rng.random() < 0.6 else None
    return periods, conversion, claim


def cells_of(events, last, hides):
    """The roster's cells of somebody with these events in ``last``.

    With ``hides`` the year of a claim before 2025 is missing, unless a
    benefit of that time still runs: then nobody could say which came first.
    """
    periods, conversion, claim = events
    entitled = running(events, last) and conversion is None
    ends = [end for _, end in periods if end is not None]
    before = claim is not None and claim <= 2024
    old = running(events, last) and periods[-1][0] <= 2024
    unknown = claim is None or (before and hides and not old)
    return {
        "di_entitled": entitled,
        "di_award_year": periods[-1][0] if periods else pd.NA,
        "di_recovery_year": ends[-1] if ends else pd.NA,
        "di_conversion_year": conversion or pd.NA,
        "claim_plan": "file" if before else "drawn" if claim else "never",
        "claimed": claim is not None
        and claim <= last
        and not running(events, last),
        "claim_year": pd.NA if unknown else claim,
    }


def running(events, year):
    """Whether a benefit runs at the end of the year, converted or not."""
    return any(
        first <= year and (end is None or end > year)
        for first, end in events[0]
    )


def award_stops(events, year):
    """A benefit that began before the year and ran into it."""
    return any(
        first < year and (end is None or end >= year)
        for first, end in events[0]
    )


def claim_stops(events, year):
    """A claim of an earlier year that somebody really made by the year's end.

    While a benefit for disability runs, the month of the plan passes without
    a claim.
    """
    claim = events[2]
    if claim is None or claim >= year:
        return False
    if not running(events, year):
        return True
    return any(not running(events, y) for y in range(claim, year))


def follows_last_pay(events, year):
    """A year of benefit without pay just before an even year, and its end."""
    return year % 2 == 0 and any(
        first < end == year - 1 for first, end in events[0] if end is not None
    )


def drawn_roster(rng, last):
    """A roster of ``last`` after its draws, and everybody's events.

    The benefit of the person in the first row ended the year before.
    """
    roster, past = people_of_2024(*drawn_people(rng))
    model = model_for(roster, past)
    roster = with_memory(roster, model)
    for year in range(2025, last + 1):
        roster = step(roster, model, year, last)
    events = [drawn_events(rng, last) for _ in range(len(roster))]
    events[0] = ([[2020, last - 1]], None, None)
    cells = pd.DataFrame(
        [cells_of(one, last, rng.random() < 0.5) for one in events],
        index=roster.index,
    )
    for name in cells:
        roster[name] = cells[name].astype(roster[name].dtype)
    return roster, events


@pytest.mark.parametrize("part", range(10))
def test_30_drawn_rosters(part):
    rng = np.random.default_rng([SEED, part])
    touched = hidden = recovered = 0
    for n in range(30):
        year = 2025 + n % 4
        roster, events = drawn_roster(rng, year)
        claims = np.array([claim_stops(one, year) for one in events])
        claimants = roster.loc[claims | roster["claimed"], "person_id"]
        not_insured = claimants[rng.random(len(claimants)) < 0.3].tolist()

        def award(table):
            return pay_after_award(table, NO_PAY_AFTER_THE_AWARD)

        def claim(table, not_insured=not_insured):
            return pay_after_claim(
                table, NO_PAY_AFTER_THE_CLAIM, not_insured=not_insured
            )

        after = claim(award(roster).roster).roster
        check_memory(after)
        pd.testing.assert_frame_equal(
            after, award(claim(roster).roster).roster
        )
        again = claim(award(after).roster).roster
        pd.testing.assert_frame_equal(after, again)

        by_award = [award_stops(one, year) for one in events]
        by_claim = claims & ~roster["person_id"].isin(not_insured)
        hidden += (by_claim & ~roster["claimed"]).sum()
        law = roster["earnings_domain"].to_numpy()
        follows = np.array([follows_last_pay(one, year) for one in events])
        follows &= law & (roster["gen_earn_w4"] > 0).to_numpy()
        found = award(roster).after_recovery
        assert found["person_id"].tolist() == (
            roster.loc[follows, "person_id"].tolist()
        )
        assert found["last_pay"].tolist() == (
            roster.loc[follows, "gen_earn_w4"].tolist()
        )
        recovered += len(found)
        for function, holds in ((award, by_award), (claim, by_claim)):
            found = function(roster).people["person_id"].tolist()
            assert found == roster.loc[law & holds, "person_id"].tolist()
        stops = law & (np.array(by_award) | by_claim)
        touched += stops.sum()
        pd.testing.assert_frame_equal(
            after[~stops], roster[~stops], check_exact=True
        )
        assert (after.loc[stops, "earnings"] == 0).all()
        even = year % 2 == 0
        zeroed = ["earnings", "gen_earn_w2"] if even else ["earnings"]
        others = [name for name in roster if name not in zeroed]
        pd.testing.assert_frame_equal(after[others], roster[others])
        if not even:
            kept = after["gen_earn_w2"]
            pd.testing.assert_series_equal(kept, roster["gen_earn_w2"])

        order = rng.permutation(len(roster))
        mixed = claim(award(roster.iloc[order]).roster).roster
        pd.testing.assert_frame_equal(mixed.sort_index(), after)
    assert touched > 20 and hidden > 0 and recovered > 0


def test_shuffled_rows_give_the_same_people():
    rng = np.random.default_rng(SEED + 1)
    reference = pd.DataFrame(
        {"value": rng.random(40).round(1), "weight": rng.random(40)}
    )
    for _ in range(100):
        roster, past = people_of_2024(*drawn_people(rng))
        state = law_state(roster, past, reference, INDEX)
        mixed = law_state(
            roster.sample(frac=1, random_state=rng),
            past.sample(frac=1, random_state=rng),
            reference.sample(frac=1, random_state=rng),
            INDEX,
        )
        for name in ("people", "left_out"):
            one, other = getattr(state, name), getattr(mixed, name)
            pd.testing.assert_frame_equal(one, other, check_exact=True)
        everybody = pd.concat([state.people, state.left_out])["person_id"]
        assert sorted(everybody) == sorted(roster["person_id"])
        inside = roster["person_id"].isin(state.people["person_id"])
        weight = roster.loc[inside, "weight"].sum()
        weight += state.left_out["weight"].sum()
        assert weight == pytest.approx(roster["weight"].sum())


#: The hand-made law with many donors, so that the draws differ.
VARIED = replace(
    FITTED,
    pools=_pools(
        pair=tuple(np.linspace(0.1, 0.9, 25)),
        triple=tuple(np.linspace(0.15, 0.95, 25)),
        reentry=tuple(np.linspace(0.05, 0.6, 25)),
    ),
)


def many(rng, size=200):
    return people_of_2024(
        *(
            (
                person,
                2024 - int(rng.integers(30, 51)),
                {
                    2022: float(rng.uniform(0, 90_000)),
                    2024: float(rng.choice([0.0, rng.uniform(1, 90_000)])),
                },
            )
            for person in range(size)
        )
    )


def paid_to_2034(roster, model):
    out = []
    for year in range(2025, 2035):
        roster = step(roster, model, year, 2034, seed=3)
        out.append(roster)
    return out


def test_the_rank_enters_no_draw():
    roster, past = many(np.random.default_rng(SEED + 2), 60)
    state = law_state(roster, past, REFERENCE, INDEX)
    pay = []
    for rank in (0.5, 0.93):
        ranked = LawState(state.people.assign(u_w=rank), state.left_out)
        model = generator_for(ranked, VARIED, OLDER, index=INDEX)
        years = paid_to_2034(with_memory(roster, model), model)
        assert (years[-1]["u_w"] == rank).all()
        pay.append([year["earnings"].tolist() for year in years])
    assert pay[0] == pay[1]


def test_a_bare_law_with_its_own_maps_gives_the_same_pay():
    roster, past = many(np.random.default_rng(SEED + 3))
    model = model_for(roster, past, fitted=VARIED)
    years = paid_to_2034(with_memory(roster, model), model)

    known = past.pivot(index="person_id", columns="year", values="labor")
    bare = EarningsDomainAdapter(
        replace(
            VARIED,
            u_w_by_person=dict.fromkeys(known.index, 0.5),
            realized_earn_2014_by_person=known[2024].to_dict(),
            realized_earn_2012_by_person=known[2022].to_dict(),
        )
    )
    others = paid_to_2034(bare.materialize_initial_frame(roster), bare)
    different = set()
    for one, other in zip(years, others, strict=True):
        assert one["earnings"].tolist() == other["earnings"].tolist()
        no_award = pay_after_award(one, NO_PAY_AFTER_THE_AWARD)
        both = pay_after_claim(
            no_award.roster, NO_PAY_AFTER_THE_CLAIM, not_insured=()
        )
        pd.testing.assert_frame_equal(both.roster, one, check_exact=True)
        different |= set(one["earnings"])
    assert len(different) > 50


# --- The fit on made-up people of its own ------------------------------------


class Gate:
    """In place of populace-fit: pay stays rather than starts."""

    def draw_sign(self, last, age, uniforms):
        return np.where(uniforms < np.where(last > 0, 0.1, 0.7), 0, 1)


def gates(*, seed):
    del seed

    class Model:
        def fit(self, frame, **named):
            assert len(frame) and named["targets"] == ["earnings_tp2"]
            return Gate()

    return Model()


def test_the_seed_of_the_fit_is_not_that_of_the_run():
    wages = todays_law().nawi
    for seed in (1, program.FIT_SEED):
        refused(
            "SEED_OF_THE_RUN",
            program.fit_pay_law,
            wages,
            run_seed=seed,
            seed=seed,
        )
    # Nothing else goes by default.
    refused(
        "SEED_OF_THE_RUN",
        program.fit_pay_law,
        wages,
        run_seed=program.FIT_SEED,
    )
    with pytest.raises(TypeError):
        program.fit_pay_law(wages)
    # The joined run's page starts with seed 1.
    assert program.FIT_SEED != 1
    own = program.made_up_panel(wages, seed=program.FIT_SEED)
    same = program.made_up_panel(wages, seed=program.FIT_SEED)
    pd.testing.assert_frame_equal(own, same, check_exact=True)
    other = program.made_up_panel(wages, seed=1)
    pay = set(own["earnings"]) & set(other["earnings"])
    assert pay == {0.0}
    assert (own["age"].min(), own["age"].max()) == (25, 69)
    assert sorted(set(own["period"])) == list(range(2004, 2025, 2))
    born = own["period"] - own["age"]
    assert (born.groupby(own["person_id"]).nunique() == 1).all()


def test_a_panel_needs_a_wage_for_each_year_and_a_number_of_people():
    wages = todays_law().nawi
    for wage in (None, UNKNOWN, True, "1000", 0):
        refused(
            "WAGE_INDEX_MISSING",
            program.made_up_panel,
            wages | {2010: wage},
            seed=3,
            people=20,
        )
    # Each year's pay grows with that year's wage, and with no other.
    named = {"seed": 3, "people": 20}
    plain = program.made_up_panel(wages, **named)
    double = program.made_up_panel(wages | {2010: 2 * wages[2010]}, **named)
    times = np.where(plain["period"] == 2010, 2, 1)
    assert (plain["earnings"] > 0).sum() > 50
    np.testing.assert_allclose(double["earnings"], times * plain["earnings"])
    short = {year: wages[year] for year in wages if year != 2010}
    refused("WAGE_INDEX_MISSING", program.made_up_panel, short, seed=3)
    for people in (True, 2.5, "20", None):
        refused(
            "NOT_A_WHOLE_NUMBER",
            program.made_up_panel,
            wages,
            seed=3,
            people=people,
        )
    for people in (0, -1):
        refused(
            "NO_PEOPLE", program.made_up_panel, wages, seed=3, people=people
        )
    refused("NEGATIVE_SEED", program.made_up_panel, wages, seed=-1, people=20)


def pays_the_start(law, wages):
    """The fitted law pays people of the start to 2030, by the rules."""
    index = {year: wages[year] for year in range(1960, 2025)}
    rng = np.random.default_rng(SEED + 4)
    roster, past = people_of_2024(*drawn_people(rng, 150))
    state = law_state(roster, past, law.reference, index)
    assert state.people["u_w"].between(0.001, 0.999).all()
    assert state.people["u_w"].nunique() > 20
    fitted = law.fitted.generator
    model = generator_for(state, fitted, law.older, index=index)
    roster = with_memory(roster, model)
    paid = []
    for year in range(2025, 2031):
        roster = step(roster, model, year, 2030)
        roster = pay_after_award(roster, NO_PAY_AFTER_THE_AWARD).roster
        roster = pay_after_claim(
            roster, NO_PAY_AFTER_THE_CLAIM, not_insured=()
        ).roster
        check_memory(roster)
        pay = roster.loc[roster["earnings_domain"], "earnings"]
        paid.append(pay)
        assert 0 < (pay > 0).mean() < 1
    assert paid[-1].nunique() > 20


def test_the_law_of_a_made_up_panel_pays_the_people_of_the_start():
    wages = todays_law().nawi
    law = program.fit_pay_law(wages, run_seed=1, qrf_factory=gates)
    assert law.fitted.generator.boundary_year == 2024
    assert law.fitted.estimation_panel["period"].max() == 2024
    assert (
        len(law.reference)
        == law.fitted.estimation_panel["person_id"].nunique()
    )
    pays_the_start(law, wages)


def test_the_fit_never_sees_the_seed_of_the_run():
    wages = todays_law().nawi
    seeds = []

    def seen(*, seed):
        seeds.append(seed)
        return gates(seed=seed)

    law = program.fit_pay_law(wages, run_seed=1, qrf_factory=seen)
    assert set(seeds) == {program.FIT_SEED}
    own = program.made_up_panel(wages, seed=program.FIT_SEED)
    order = ["person_id", "period"]
    young = own[own["age"] <= 64].sort_values(order, ignore_index=True)
    found = law.fitted.estimation_panel
    pd.testing.assert_frame_equal(found[list(young)], young)
    # The older law takes ages as they are, not a year ahead.
    old = own[own["age"].between(65, 69) & (own["period"] >= 2008)]
    assert sum(law.older.counts.values()) == len(old)


def test_another_program_can_load_what_the_script_writes(
    tmp_path, monkeypatch
):
    out = tmp_path / "law"
    monkeypatch.setattr(forward_earnings, "_default_qrf_factory", gates)
    monkeypatch.setattr(
        sys, "argv", ["fit", "--run-seed", "1", "--out", str(out)]
    )
    runpy.run_path(str(SCRIPTS / "fit_pay_law_2024.py"), run_name="__main__")
    law = pickle.loads(out.read_bytes())
    assert isinstance(law, program.PayLaw)


def test_the_script_with_the_real_fit(tmp_path, capsys):
    pytest.importorskip("populace.fit")
    program.main(["--run-seed", "1", "--out", str(tmp_path / "law")])
    assert capsys.readouterr().out.startswith("INVENTED DATA, NOT A RESULT")
    law = pickle.loads((tmp_path / "law").read_bytes())
    pays_the_start(law, todays_law().nawi)
