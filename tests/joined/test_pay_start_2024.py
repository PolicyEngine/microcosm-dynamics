"""Pay from 2025 on for made-up people of 2024, and the rules that stop it."""

from __future__ import annotations

import math
import pickle
import runpy
import sys
from dataclasses import FrozenInstanceError, replace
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
    WORK_GOES_ON,
    LawState,
    check_memory,
    generator_for,
    law_state,
    pay_after_award,
    pay_after_claim,
    reference_group,
    with_memory,
)
from populace_dynamics.joined.run_calendar import JoinedRunError
from populace_dynamics.joined.yearly_table import (
    ROSTER,
    STAGE_1,
    TABLES,
    check_year,
)
from populace_dynamics.older_earnings import OlderEarningsError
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
):
    """Every year's roster, with the events written in as they happen."""
    awards, recoveries = awards or {}, recoveries or {}
    claims = claims or {}
    roster, past = people_of_2024(*people)
    ids = roster["person_id"]
    model = model_for(roster, past)
    roster = with_memory(roster, model)
    check_year(roster, 2024, groups=tuple(ROSTER))
    check_memory(roster)
    rosters = {2024: roster}
    for year in range(2025, last + 1):
        roster = step(roster, model, year, last)
        for column, events in (
            ("di_award_year", awards),
            ("di_recovery_year", recoveries),
        ):
            for person, when in events.items():
                if when <= year:
                    roster.loc[ids == person, column] = when
        for person, when in claims.items():
            roster.loc[ids == person, "claimed"] = when <= year
            roster.loc[ids == person, "claim_year"] = when
        roster = pay_after_award(roster, award_rule).roster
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
    check_year(after, 2024, groups=tuple(ROSTER))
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
    # Pay of 24 and an unknown year don't count, that of 25 does.
    pay = {2004: 9e9, 2005: 300.0, 2006: UNKNOWN, 2024: 700.0}
    assert rank_of(pay) == 0.5
    # Born in 1957: 64 in 2021, 65 in 2022.
    assert rank_of({2021: 500.0, 2022: 9e9, 2024: 9e9}, born=1957) == 0.5
    # At 67, with no known year up to 64.
    assert rank_of({2022: 9e9, 2024: 9e9}, born=1957) == 0.5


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
        ("person_id", UNKNOWN),
    ):
        wrong = rows.astype({"person_id": float, "period": float})
        wrong["age"] = wrong["age"].astype(float)
        wrong.loc[1, column] = cell
        refused("BAD_PANEL", reference_group, wrong, index)
    refused("BAD_PANEL", reference_group, rows.iloc[:0], index)
    refused("WRONG_COLUMNS", reference_group, rows.drop(columns="age"), index)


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


def inside(year, **cells):
    """Ada inside the law, beside Ben outside it, in a roster of ``year``."""
    rosters = run([(ADA, 1980, KNOWN), (5, 2004, {2024: 8.0})], last=2026)
    roster = rosters[year]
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
    refused(
        "MEMORY_DISAGREES", check_memory, inside(2026, gen_earn_w4=UNKNOWN)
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
    for rule in ("", NO_PAY_AFTER_THE_CLAIM, None):
        refused("UNKNOWN_RULE", pay_after_award, roster, rule)
    for rule in ("", NO_PAY_AFTER_THE_AWARD, None):
        refused("UNKNOWN_RULE", pay_after_claim, roster, rule, not_insured=[])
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
        cells = {"di_award_year": 2020, "claimed": True}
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
    # Outside the law there's no pay to stop, so nobody asks.
    roster = inside(2026)
    roster["di_entitled"] = roster["person_id"] != ADA
    assert pay_after_award(roster, NO_PAY_AFTER_THE_AWARD).people.empty
    # One that ended before this year stops nobody's pay.
    roster = inside(2026, di_recovery_year=2025)
    assert pay_after_award(roster, NO_PAY_AFTER_THE_AWARD).people.empty


# --- Whom a rule stops -------------------------------------------------------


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


def test_pay_of_2024_is_nobodys_to_stop():
    roster = inside(2024, di_award_year=2020, claimed=True)
    for stopped in (
        pay_after_award(roster, NO_PAY_AFTER_THE_AWARD),
        pay_after_claim(roster, NO_PAY_AFTER_THE_CLAIM, not_insured=()),
    ):
        assert stopped.people.empty
        pd.testing.assert_frame_equal(stopped.roster, roster)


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


def drawn_roster(rng):
    """A roster of 2025 to 2028 after its draws, with awards and claims."""
    roster, past = people_of_2024(*drawn_people(rng))
    model = model_for(roster, past)
    roster = with_memory(roster, model)
    last = int(rng.integers(2025, 2029))
    for year in range(2025, last + 1):
        roster = step(roster, model, year, last)
    size = len(roster)
    years = pd.array(rng.integers(2015, last + 1, size), dtype="Int64")
    award = rng.random(size) < 0.4
    roster["di_award_year"] = years.copy()
    roster.loc[~award, "di_award_year"] = pd.NA
    roster["di_recovery_year"] = years + rng.integers(-2, 4, size)
    out = rng.random(size) < 0.5
    late = (roster["di_recovery_year"] > last).to_numpy()
    roster.loc[~award | out | late, "di_recovery_year"] = pd.NA
    roster["claimed"] = rng.random(size) < 0.4
    roster["claim_year"] = pd.array(
        rng.integers(2015, 2035, size), dtype="Int64"
    )
    roster.loc[rng.random(size) < 0.3, "claim_year"] = pd.NA
    return roster


def award_stops(row):
    if pd.isna(row.di_award_year) or row.year <= row.di_award_year:
        return False
    recovered = row.di_recovery_year
    if pd.isna(recovered) or recovered <= row.di_award_year:
        return True
    return row.year <= recovered


def claim_stops(row, not_insured):
    if not row.claimed or row.person_id in not_insured:
        return False
    return pd.isna(row.claim_year) or row.claim_year < row.year


def test_300_drawn_rosters():
    rng = np.random.default_rng(SEED)
    touched = 0
    for _ in range(300):
        roster = drawn_roster(rng)
        claimants = roster.loc[roster["claimed"], "person_id"]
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

        by_award = [award_stops(r) for r in roster.itertuples()]
        by_claim = [claim_stops(r, not_insured) for r in roster.itertuples()]
        law = roster["earnings_domain"].to_numpy()
        for function, holds in ((award, by_award), (claim, by_claim)):
            found = function(roster).people["person_id"].tolist()
            assert found == roster.loc[law & holds, "person_id"].tolist()
        stops = law & (np.array(by_award) | by_claim)
        touched += stops.sum()
        pd.testing.assert_frame_equal(
            after[~stops], roster[~stops], check_exact=True
        )
        assert (after.loc[stops, "earnings"] == 0).all()
        even = int(roster["year"].iloc[0]) % 2 == 0
        zeroed = ["earnings", "gen_earn_w2"] if even else ["earnings"]
        others = [name for name in roster if name not in zeroed]
        pd.testing.assert_frame_equal(after[others], roster[others])
        if not even:
            kept = after["gen_earn_w2"]
            pd.testing.assert_series_equal(kept, roster["gen_earn_w2"])

        order = rng.permutation(len(roster))
        mixed = claim(award(roster.iloc[order]).roster).roster
        pd.testing.assert_frame_equal(mixed.sort_index(), after)
    assert touched > 400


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
