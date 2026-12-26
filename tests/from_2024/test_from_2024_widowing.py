"""A death makes a widow or widower: invented people, amounts by hand.

The amounts start at the level of 2024 and rise as ``RISES`` says. The sum
from the statute stands beside each expected amount.
"""

from __future__ import annotations

from datetime import date
from fractions import Fraction
from functools import partial

import numpy as np
import pandas as pd
import pytest
from pandas.testing import assert_frame_equal

from populace_dynamics.engine.loop import (
    MaritalStepResult,
    PeriodContext,
    PeriodModules,
)
from populace_dynamics.engine.rng import ProjectionRNGRegistry
from populace_dynamics.engine.steps import advance_age
from populace_dynamics.from_2024.runner import copy_marriage
from populace_dynamics.from_2024.widowing import (
    mark_deaths,
    marriage_step,
    new_widow,
)
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.track_b.gross_benefits import (
    Beneficiary,
    FamilyKind,
    HouseholdRecord,
    InsuredAtDeath,
    Role,
    WorkerRecord,
    YearMonth,
    household_benefits,
    record_state,
    widow_reduction_period_months,
)

#: The increases of December 2024, 2025, 2026 and 2027.
RISES = (0.02, 0.03, 0.05, 0.04)
PARAMS = SSAParameters(
    nawi={y: 2800 * 1.04 ** (y - 1951) for y in range(1951, 2061)},
    wage_base={1951: 1e9},
    pia_factors=(0.9, 0.32, 0.15),
    fra_months_by_birth_year=[(1900, 780), (1943, 792), (1960, 804)],
    early_monthly_rates=(5 / 900, 5 / 1200),
    early_first_bracket_months=36,
    delayed_credit_by_birth_year=[(1900, 0.08)],
    pe_us_revision="INVENTED",
)
NUMBERS = ["spouse_person_id", "partner_died_year", "late_spouse_person_id"]
TEXTS = ["marital_status", "no_link_reason", "survivor_outcome"]
MARRIAGE = [
    "marital_status",
    "spouse_person_id",
    "no_link_reason",
    "partner_died_year",
    "late_spouse_person_id",
    "survivor_outcome",
]


# The marriage ------------------------------------------------------------


def person(number, born, sex, status="married", **cells):
    return {
        "person_id": number,
        "birth_year": born,
        "sex": sex,
        "weight": 100.0 + number,
        "marital_status": status,
        **dict.fromkeys(MARRIAGE[1:]),
        **cells,
    }


def couple(man, his_birth, woman, her_birth):
    return [
        person(man, his_birth, "male", spouse_person_id=woman),
        person(woman, her_birth, "female", spouse_person_id=man),
    ]


def alone(number, born, sex, reason="separated"):
    return person(number, born, sex, no_link_reason=reason)


def table(people, year=2024, text=object):
    frame = pd.DataFrame(list(people))
    frame["year"], frame["age"] = year, year - frame["birth_year"]
    types = dict.fromkeys(NUMBERS, "Int64") | dict.fromkeys(TEXTS, text)
    return frame.astype(types)


def nobody(year, age, sex):
    return 0.0


def next_year(frame, dead=(), death_rate=nobody, gap=2):
    """The first four slots of a year. A person's number is the draw's key."""
    year = int(frame["year"].iloc[0]) + 1
    context = PeriodContext(
        period_index=year - 2024,
        year=year,
        draw_index=0,
        metadata={},
        rng_registry=ProjectionRNGRegistry(0, 3),
        person_ordinals={n: n for n in frame["person_id"]},
    )
    rng = np.random.default_rng(0)
    survivors = frame[~frame["person_id"].isin(dead)].reset_index(drop=True)
    aged = advance_age(mark_deaths(frame, survivors, year), context, rng)
    result = marriage_step(
        aged, context, rng, death_rate=death_rate, partner_age_gap=gap
    )
    return copy_marriage(aged, context, result, rng)


def marriage_of(frame, number):
    """Somebody's six cells, with ``None`` for a missing one."""
    row = frame.set_index("person_id").loc[number, MARRIAGE]
    return [None if pd.isna(cell) else cell for cell in row]


@pytest.mark.parametrize("text", [object, "str"])
def test_a_linked_partner_dies(text):
    frame = table([*couple(1, 1959, 2, 1962), *couple(3, 1950, 4, 1951)])
    after = next_year(frame.astype(dict.fromkeys(TEXTS, text)), dead=[1, 4])
    assert after["person_id"].tolist() == [2, 3]
    assert marriage_of(after, 2) == [
        *("widowed", None, None, 2025, 1, "waiting")
    ]
    assert marriage_of(after, 3) == [
        *("widowed", None, None, 2025, 4, "waiting")
    ]
    assert after[NUMBERS].dtypes.eq("Int64").all()


def test_ada_and_bert_both_die():
    frame = table([*couple(1, 1949, 2, 1951), *couple(3, 1950, 4, 1951)])
    after = next_year(frame, dead=[1, 2])
    assert after["person_id"].tolist() == [3, 4]
    assert after["marital_status"].eq("married").all()
    assert after["partner_died_year"].isna().all()


def test_mark_deaths_writes_one_cell_and_leaves_its_arguments_alone():
    before = table([*couple(1, 1950, 2, 1951), *couple(3, 1950, 4, 1951)])
    survivors = before.iloc[[3, 1, 2]].reset_index(drop=True)
    kept = survivors.copy()
    marked = mark_deaths(before, survivors, 2025)
    assert_frame_equal(survivors, kept)
    kept.loc[1, "partner_died_year"] = 2025
    assert_frame_equal(marked, kept)


def test_the_result_has_a_row_a_person_and_no_births():
    """In the order of the table, which isn't the order of the numbers."""
    frame = table([alone(3, 1950, "male"), *couple(1, 1950, 2, 1951)])
    context = PeriodContext(
        1, 2024, 0, {}, ProjectionRNGRegistry(0, 3), {3: 0}
    )
    kept = frame.copy()
    result = marriage_step(
        frame,
        context,
        np.random.default_rng(0),
        death_rate=nobody,
        partner_age_gap=2,
    )
    assert isinstance(result, MaritalStepResult)
    assert_frame_equal(
        result.sim_years, frame[["person_id", "year", *MARRIAGE]]
    )
    assert result.births.empty
    assert_frame_equal(frame, kept)


def test_nobody_else_changes():
    """Not even where a partner's chance of dying is 1."""
    widow = {"partner_died_year": 2025, "late_spouse_person_id": 99}
    frame = table(
        [
            *couple(1, 1950, 2, 1951),
            person(3, 1980, "female", "never_married"),
            person(4, 1960, "male", "divorced"),
            person(5, 1940, "female", "widowed"),
            person(6, 1950, "female", "widowed", survivor_outcome="started")
            | widow,
        ],
        year=2025,
    )
    after = next_year(frame, death_rate=lambda *_: 1.0)
    assert_frame_equal(after[MARRIAGE], frame[MARRIAGE])


@pytest.mark.parametrize("recorded", [None, 2024])
def test_an_absence_is_not_a_death(recorded):
    """Nor does a death recorded for another year explain it."""
    frame = table(couple(1, 1950, 2, 1951))[1:]
    frame["partner_died_year"] = pd.array([recorded], dtype="Int64")
    with pytest.raises(ValueError, match=r"2025.*\[2\]"):
        next_year(frame)


def test_a_partner_recorded_as_dead_has_no_row():
    frame = table(couple(1, 1950, 2, 1951))
    frame.loc[1, "partner_died_year"] = 2025
    with pytest.raises(ValueError, match=r"2025.*\[2\]"):
        next_year(frame)


def test_ines_is_asked_about_a_man_of_79():
    """She reaches 78 in 2026 and was 77 the December before; he's 2 older.

    Her husband lives on elsewhere: a wife of 77 is assumed for him.
    """
    asked = []

    def death_rate(year, age, sex):
        asked.append((year, age, sex))
        return float((year, age, sex) == (2026, 79, "male"))

    first = table([alone(1, 1948, "female"), alone(2, 1946, "male")])
    second = next_year(first, death_rate=death_rate)
    third = next_year(second, death_rate=death_rate)
    assert asked == [
        *((2025, 78, "male"), (2025, 76, "female")),
        *((2026, 79, "male"), (2026, 77, "female")),
    ]
    assert marriage_of(second, 1) == [
        *("married", None, "separated", None, None, None)
    ]
    assert marriage_of(third, 1) == [
        *("widowed", None, None, 2026, None, "waiting")
    ]
    assert marriage_of(third, 2) == [
        *("married", None, "separated", None, None, None)
    ]


def test_the_assumed_partner_is_18_to_119():
    asked = []
    people = [(1908, "female"), (2004, "male"), (1909, "male")]
    next_year(
        table([alone(n, *p) for n, p in enumerate(people)]),
        death_rate=lambda *cell: asked.append(cell) or 0.0,
        gap=5,
    )
    assert asked == [
        *((2025, 119, "male"), (2025, 18, "female"), (2025, 110, "female"))
    ]


def crowd(numbers):
    """Men and women without a link, for each of the three reasons."""
    sexes = ("male", "female")
    reasons = ("separated", "spouse_absent", "link_missing")
    return [alone(n, 1950, sexes[n % 2], reasons[n % 3]) for n in numbers]


def widowed(frame):
    return set(frame.loc[frame["marital_status"].eq("widowed"), "person_id"])


def test_one_more_person_or_another_order_changes_no_draw():
    first = widowed(next_year(table(crowd(range(200))), (), lambda *_: 0.5))
    more = table(crowd([200, *reversed(range(200))]))
    assert widowed(next_year(more, (), lambda *_: 0.5)) - {200} == first
    assert 70 < len(first) < 130


def test_the_draw_is_the_first_of_the_marriage_stream():
    """The deaths step uses another: its draw is one they've survived."""
    after = next_year(table(crowd(range(200))), (), lambda *_: 0.5)
    streams = ProjectionRNGRegistry(0, 3)
    first = [
        streams.person_generator(1, "marital_core", n).random()
        for n in range(200)
    ]
    assert widowed(after) == {n for n in range(200) if first[n] < 0.5}


def test_everybody_draws_anew_each_year():
    """With one chance of a half, about half of those left lose a partner."""
    first = next_year(table(crowd(range(400))), (), lambda *_: 0.5)
    second = next_year(first, (), lambda *_: 0.5)
    left = 400 - len(widowed(first))
    assert 0.4 < len(widowed(second) - widowed(first)) / left < 0.6
    assert first.loc[first["marital_status"].eq("widowed"), MARRIAGE].equals(
        second.loc[first["marital_status"].eq("widowed"), MARRIAGE]
    )


def test_three_years_in_the_gate_loop():
    """Ada and Bert die in 2025, Ines's husband in 2026, Carl in 2027."""
    first = table(
        [
            *couple(1, 1949, 2, 1951),
            *couple(3, 1959, 4, 1962),
            alone(5, 1948, "female"),
            *couple(6, 1950, 7, 1951),
        ]
    )

    def deaths(frame, context, rng):
        dead = {2025: [1, 2], 2027: [3]}.get(context.year, [])
        living = frame[~frame["person_id"].isin(dead)].reset_index(drop=True)
        return mark_deaths(frame, living, context.year)

    def idle(frame, *_):
        return frame

    modules = PeriodModules(
        mortality=deaths,
        aging=advance_age,
        marital_core=partial(
            marriage_step,
            death_rate=lambda *cell: float(cell == (2026, 79, "male")),
            partner_age_gap=2,
        ),
        fertility=copy_marriage,
        disability=idle,
        earnings=idle,
        claiming=idle,
        household_composition=idle,
    )
    request = GateRunRequest(horizon=2027, draw_index=1, start_year=2024)
    tables = run_gate(first, modules, request).projection.slices
    assert [len(t) for t in tables] == [7, 5, 5, 4]
    assert [widowed(t) for t in tables] == [set(), set(), {5}, {4, 5}]
    assert marriage_of(tables[3], 4) == [
        *("widowed", None, None, 2027, 3, "waiting")
    ]
    assert marriage_of(tables[3], 5) == [
        *("widowed", None, None, 2026, None, "waiting")
    ]


# The benefit -------------------------------------------------------------

AMOUNTS = [
    "partner_full_benefit",
    "monthly_retirement",
    "monthly_disability",
    "monthly_survivors",
]


def widow(year, born, full, factor=1.0, **cells):
    """The row of ``year`` that ``new_widow`` gets, amounts raised."""
    row = {
        "year": year,
        "age": year - born,
        "birth_year": born,
        "sex": "female",
        "partner_died_year": year,
        "late_spouse_person_id": 1,
        "survivor_outcome": "waiting",
        "partner_claim_state": "paid",
        "partner_full_benefit": full,
        "partner_claim_factor": factor,
        "monthly_retirement": 0.0,
        "monthly_disability": 0.0,
        "monthly_survivors": 0.0,
        "monthly_dependents": 0.0,
        **cells,
    }
    for rise in RISES[: year - 2024]:
        for name in AMOUNTS:
            row[name] *= 1 + rise
    return pd.Series(row)


def answer(*args, **cells):
    amount, outcome = new_widow(widow(*args, **cells), params=PARAMS)
    assert type(amount) is float
    return round(amount, 2), outcome


def test_he_claimed_early():
    """The widow's limit, 402(e)(2)(D): what he got, or 82.5 percent."""
    # He gets 1,200 on a full 1,600, and she's 75: 82.5% of 1,632.
    assert answer(2025, 1950, 1600.0, 0.75) == (1346.40, "started")
    # He gets 90 percent of a full 1,000: 90% of 1,020.
    assert answer(2025, 1950, 1000.0, 0.9) == (918.00, "started")
    # At 61, 72 of 84 months early, her own cut is the larger one:
    # 1,632 x (1 - 28.5% x 72/84).
    assert answer(2025, 1964, 1600.0, 0.75) == (1233.33, "started")


def test_he_claimed_late():
    """His credits pass on, 402(e)(2)(C), and her cut comes off the sum."""
    # 1,530 x 1.32
    assert answer(2025, 1950, 1500.0, 1.32) == (2019.60, "started")
    # At 63, 48 of 84 months early: 1,575.90 x 1.32 x (1 - 28.5% x 48/84).
    assert answer(2026, 1963, 1500.0, 1.32) == (1741.41, "started")


def test_full_retirement_age_goes_by_birth():
    """Born in 1959: 66 and 6 months. With 67 it would be 1,467.71."""
    # 6 of 78 months early: 1,530 x (1 - 28.5% x 6/78).
    assert answer(2025, 1959, 1500.0) == (1496.46, "started")


def test_cora():
    # 65, 24 of 84 months early: 1,654.695 x (1 - 28.5% x 24/84).
    assert answer(2027, 1962, 1500.0) == (1519.96, "started")
    # Less her own 300 x 1.10313 = 330.94.
    own = {"monthly_retirement": 300.0}
    assert answer(2027, 1962, 1500.0, **own) == (1189.02, "started")


def test_dora_and_hilda():
    # Dora, 62, 60 of 84 months early, with a disability benefit of 918:
    # (1,326 - 918) x (1 - 28.5% x 60/84).
    own = {"monthly_disability": 900.0}
    assert answer(2025, 1963, 1300.0, **own) == (324.94, "started")
    # Hilda is over full retirement age: 2,000 x 1.02 x 1.03.
    assert answer(2026, 1958, 2000.0) == (2101.20, "started")


@pytest.mark.parametrize(
    ("full", "factor", "own", "expected"),
    [
        # (1,530 - 816) x 0.755714
        (1500.0, 1.0, {"dis": 800.0}, (539.58, "started")),
        # (1,530 x 1.32 - 816) x 0.755714
        (1500.0, 1.32, {"dis": 800.0}, (909.58, "started")),
        # 1,632 - (1,632 - 816) x 0.244286 = 1,432.66 is over 82.5 percent of
        # his 1,632, so she gets 1,346.40 in all.
        (1600.0, 0.75, {"dis": 800.0}, (530.40, "started")),
        # Beside a retirement benefit of 102, too, the cut is on all of it,
        # 402(q)(3)(E): 1,530 x 0.755714 - 918.
        (1500.0, 1.0, {"dis": 800.0, "ret": 100.0}, (238.24, "started")),
        # Beside a retirement benefit the cut is on all of it, 402(q)(3)(E):
        # 1,530 x 0.755714 - 816.
        (1500.0, 1.0, {"ret": 800.0}, (340.24, "started")),
        # Her 1,632 are more than his 1,530.
        (1500.0, 1.0, {"dis": 1600.0}, (0.0, "own_is_larger")),
    ],
)
def test_the_cut_for_age_beside_an_own_benefit(full, factor, own, expected):
    """At 61, 72 of 84 months early: 1 - 28.5% x 72/84 = 0.755714.

    Beside a disability benefit the cut is only on what the widow's benefit
    has above it, 402(q)(3)(C).
    """
    names = {"dis": "monthly_disability", "ret": "monthly_retirement"}
    cells = {names[kind]: amount for kind, amount in own.items()}
    assert answer(2025, 1964, full, factor, **cells) == expected


@pytest.mark.parametrize(
    ("born", "factor", "own", "child", "expected"),
    [
        # At 60 her cut leaves 1,530 x 71.5% = 1,093.95. 75% are 1,147.50.
        (1965, 1.0, 0.0, 3, 1147.50),
        (1965, 1.0, 0.0, None, 1093.95),
        # At 61 it leaves more: 1,530 x (1 - 28.5% x 72/84).
        (1964, 1.0, 0.0, 3, 1156.24),
        # His credits don't count in the 75%: 1,530 x 1.04 x 71.5% = 1,137.71.
        (1965, 1.04, 0.0, 3, 1147.50),
        # Beside a disability benefit of 102: 1,530 - 28.5% x 1,428 = 1,123.02
        # is less than 1,147.50, and 102 come off that.
        (1965, 1.0, 100.0, 3, 1045.50),
        # Beside one of 408 it's more: 1,530 - 28.5% x 1,122 - 408.
        (1965, 1.0, 400.0, 3, 802.23),
    ],
)
def test_a_child_in_care_keeps_three_quarters(
    born, factor, own, child, expected
):
    """No cut for age below a mother's or father's part, 402(q)(5)(D)."""
    cells = {"monthly_disability": own, "care_child_person_id": child}
    cells["care_record"] = "partner" if child else None
    assert answer(2025, born, 1500.0, factor, **cells) == (
        expected,
        "started",
    )


@pytest.mark.parametrize(
    ("born", "own", "expected"),
    [
        # (1,530 - 816) x 71.5% at 59, 55 and 50, 402(q)(6)(A)(iii).
        (1966, 800.0, (510.51, "started")),
        (1970, 800.0, (510.51, "started")),
        (1975, 800.0, (510.51, "started")),
        (1976, 800.0, (0.0, "waiting")),
        # Her 1,632 are more than his 1,530.
        (1970, 1600.0, (0.0, "own_is_larger")),
        (1970, 0.0, (0.0, "waiting")),
    ],
)
def test_a_disabled_widow_starts_at_50(born, own, expected):
    """Her own disability benefit shows it, and the cut is that of 60."""
    assert answer(2025, born, 1500.0, monthly_disability=own) == expected


def test_wilma_waits_until_60():
    assert answer(2025, 1966, 1500.0) == (0.0, "waiting")
    # 1,575.90 x 71.5%, also when he died the year before.
    row = widow(2026, 1966, 1500.0, partner_died_year=2025)
    amount, outcome = new_widow(row, params=PARAMS)
    assert (round(amount, 2), outcome) == (1126.77, "started")


def test_edna_starts_a_year_later():
    """Her cut shrinks with age until the widow's benefit is the larger."""
    own = {"monthly_retirement": 1100.0, "partner_died_year": 2025}
    # 63: 1,326 x (1 - 28.5% x 48/84) = 1,110.05, and her own is 1,122.
    assert answer(2025, 1962, 1300.0, **own) == (0.0, "own_is_larger")
    # 64: 1,365.78 x (1 - 28.5% x 36/84) - 1,155.66.
    own["survivor_outcome"] = "own_is_larger"
    assert answer(2026, 1962, 1300.0, **own) == (43.30, "started")


def test_neither_sex_nor_history_counts():
    for died in (2025, 2026, 2027):
        for outcome in ("waiting", "own_is_larger", "earlier_is_larger"):
            cells = {"partner_died_year": died, "survivor_outcome": outcome}
            result = answer(2027, 1962, 1500.0, sex="male", **cells)
            assert result == (1519.96, "started")  # as for Cora


def test_both_own_amounts_come_off():
    # 1,530 - 510 - 408
    own = {"monthly_retirement": 500.0, "monthly_disability": 400.0}
    assert answer(2025, 1950, 1500.0, **own) == (612.00, "started")


@pytest.mark.parametrize(
    ("earlier", "expected"),
    [
        (400.0, (612.00, "started")),  # in its place, not on top of it
        (600.0, (612.00, "earlier_is_larger")),
        (700.0, (714.00, "earlier_is_larger")),
    ],
)
def test_an_earlier_survivors_amount(earlier, expected):
    # 1,530 - 918 = 612, beside what was paid on an earlier record.
    own = {"monthly_retirement": 900.0, "monthly_survivors": earlier}
    assert answer(2025, 1950, 1500.0, **own) == expected


GONE = {
    "partner_claim_state": None,
    "partner_full_benefit": np.nan,
    "partner_claim_factor": np.nan,
}


@pytest.mark.parametrize("born", [1950, 1980])
@pytest.mark.parametrize(
    ("cells", "outcome"),
    [
        (GONE | {"late_spouse_person_id": pd.NA}, "no_link"),
        (GONE | {"partner_claim_state": "not_yet"}, "partner_not_paid"),
        (GONE | {"partner_claim_state": "never"}, "partner_not_paid"),
        (GONE | {"partner_claim_state": "paid"}, "no_full_benefit"),
        ({"partner_claim_factor": np.nan}, "no_full_benefit"),
    ],
)
def test_what_cannot_be_worked_out_changes_no_amount(born, cells, outcome):
    """These outcomes are final, so they come before "waiting"."""
    cells = cells | {"monthly_survivors": 100.0}
    assert answer(2025, born, 1500.0, **cells) == (102.00, outcome)


@pytest.mark.parametrize("year", [2025, 2026, 2027])
def test_equal_benefits_never_start_one(year):
    """In floating point, equal amounts can differ in the last digit."""
    for paid in range(1000, 3001, 10):
        his = (year, 1948, paid / 1.32, 1.32)
        own = {"monthly_retirement": float(paid)}
        assert answer(*his, **own) == (0.0, "own_is_larger")
        # The same sum, half of it paid as a survivors' amount already.
        two = {"monthly_retirement": paid / 2, "monthly_survivors": paid / 2}
        assert answer(*his, **two)[1] == "earlier_is_larger"


def test_a_cent_decides():
    # 1,000 x 1.02, less an own 1,019.98 and an own 1,019.995
    more, less = (
        {"monthly_retirement": x / 1.02} for x in (1019.98, 1019.995)
    )
    assert answer(2025, 1950, 1000.0, **more) == (0.02, "started")
    assert answer(2025, 1950, 1000.0, **less) == (0.0, "own_is_larger")


def test_a_row_of_a_table_or_a_dict_will_do():
    rows = [
        widow(2027, 1962, 1500.0, late_spouse_person_id=n) for n in (1, None)
    ]
    types = dict.fromkeys(
        ["late_spouse_person_id", "partner_died_year"], "Int64"
    )
    frame = pd.DataFrame(rows).astype(types)
    for rows in ([frame.iloc[0], frame.iloc[1]], frame.to_dict("records")):
        outcomes = [new_widow(row, params=PARAMS)[1] for row in rows]
        assert outcomes == ["started", "no_link"]


# The same widows by the package's month-by-month rules -------------------


def by_the_month(month, born, died, his_birth, full, factor):
    """What ``household_benefits`` pays her for a month of 2027.

    The full benefit of 2024 counts as set in 2024, so that the increases
    from December 2024 on are the ones that raise it.
    """

    def dimes(amount):
        return Fraction(int(float(amount) * 10), 10)

    rises = [Fraction(str(rise)) * 100 for rise in RISES]
    record = {
        "kind": FamilyKind.SURVIVOR,
        "eligibility_year": 2024,
        "eligibility_pia": Fraction(full),
        "cola_percents": tuple(rises[: 4 if month == 12 else 3]),
        "worker_birth_year": his_birth,
        "insured_at_death": InsuredAtDeath.FULLY,
    }
    state = record_state(WorkerRecord(**record), PARAMS)
    paid = dimes(state.pia * Fraction(str(factor)))
    if factor < 1:
        record["rib_lim_benefit"] = paid
        state = record_state(WorkerRecord(**record), PARAMS)
    span = widow_reduction_period_months(date(born, 7, 1))
    member = Beneficiary(
        beneficiary_id="widow",
        role=Role.WIDOW,
        reduction_months=max(0, span - 12 * (died - born - 60)),
        reduction_period_months=span,
        birth_year=born,
        original_benefit_basis=paid if factor > 1 else None,
    )
    paid = household_benefits(
        {"his": HouseholdRecord("husband", state, (member,))},
        payment_month=YearMonth(2027, month),
        params=PARAMS,
    )
    return float(paid.record_total)


@pytest.mark.parametrize(
    ("born", "died", "his_birth", "full", "factor"),
    [
        (1950, 2026, 1949, 1000, 1.0),
        (1964, 2025, 1950, 1600, 0.75),
        (1949, 2025, 1950, 1600, 0.75),
        (1963, 2026, 1948, 1500, 1.32),
        (1959, 2026, 1950, 1500, 1.0),
        (1959, 2025, 1950, 1500, 1.0),
        (1958, 2025, 1950, 1500, 1.0),
    ],
)
def test_seven_couples_by_the_month(born, died, his_birth, full, factor):
    """The row of 2027 holds the benefit for November, not for December."""
    row = widow(died, born, float(full), factor)
    ours, outcome = new_widow(row, params=PARAMS)
    assert outcome == "started"
    for rise in RISES[died - 2024 : 3]:
        ours *= 1 + rise
    couple = (born, died, his_birth, full, factor)
    assert abs(by_the_month(11, *couple) - ours) < 0.5
    assert by_the_month(12, *couple) - ours > 0.03 * ours
