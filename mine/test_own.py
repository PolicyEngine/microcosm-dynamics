"""Tests worked out from the description alone, with a model in fractions."""

import math
import os
import random
from fractions import Fraction as F

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.income_resources.rank_ageing import (
    RankAgeingError,
    RankedAmount,
    age_amounts,
    fit_ranks,
)

DRAWS = int(os.environ.get("OWN_DRAWS", "60"))


def table(rows, names):
    return pd.DataFrame(rows, columns=names)


def rank_of(fit, amount="w"):
    rows = fit.ranks[fit.ranks["amount"] == amount]
    return dict(zip(rows["id"], rows["rank"], strict=True))


def one(index=None, name="w", draw="d", year=2022):
    return RankedAmount(name, draw, year, index or {2022: 1, 2030: 1})


# 1. The first worked case, by hand: five households of weight 1 in A.
def test_first_case():
    start = table(
        [
            [1, "A", 1, -8000, 0.5],
            [2, "A", 1, 0, 0.7],
            [3, "A", 1, 0, 0.2],
            [4, "A", 1, 50000, 0.5],
            [5, "A", 1, 300000, 0.5],
            [6, "B", 1, -2000, 0.5],
            [7, "B", 2, 0, 0.5],
            [8, "B", 1, 40000, 0.5],
            [9, "B", 4, 500000, 0.5],
        ],
        ["id", "group", "weight", "w", "d"],
    )
    fit = fit_ranks(
        start,
        key="id",
        amounts=(one({2022: 100, 2030: 110}),),
        totals={},
        min_known=1,
    )
    # Below: 0, 2 (one debt, one smaller draw), 1, 3, 4 of 5; half of 1.
    # B, of 8: half of 1; 1 + 1; 3 + 1/2; 4 + 2.
    want = [0.1, 0.5, 0.3, 0.7, 0.9, 1 / 16, 2 / 8, 3.5 / 8, 6 / 8]
    assert list(rank_of(fit).values()) == want
    b = fit.cross_section.query("group == 'B'")
    assert b["share_at_or_below"].tolist() == [0.125, 0.375, 0.5, 1]
    assert b["value"].tolist() == [-2000, 0, 40000, 500000]
    assert b["weight"].tolist() == [1, 2, 1, 4]
    later = start[["id", "weight"]].assign(group="B", changed=False)
    aged = age_amounts(fit, later, 2030).amounts
    assert aged["w"].tolist()[:5] == pytest.approx(
        [-2200, 44000, 0, 550000, 550000]
    )


# 2. The third: a total of aged parts isn't the ranked net worth.
def test_third_case():
    names = ["id", "group", "weight", "liquid", "debts", "d", "net"]
    start = table(
        [
            [1, "A", 1, 10000, 4000, 0.5, 6000],
            [2, "A", 1, 50000, 1000, 0.5, 49000],
            [3, "B", 1, 20000, 0, 0.5, 20000],
            [4, "B", 1, 80000, 30000, 0.5, 50000],
        ],
        names,
    )
    later = start[["id", "weight"]].assign(group="B", changed=False)[:2]
    for up, down, want in ((1, 1, [-10000, 80000]), (1.2, 1.1, [-9000, 96000])):
        fit = fit_ranks(
            start,
            key=["id"],
            amounts=(
                one({2022: 1, 2030: up}, "liquid"),
                one({2022: 1, 2030: down}, "debts"),
                one(None, "net"),
            ),
            totals={"worth": {"liquid": 1, "debts": -1}},
            min_known=1,
        )
        aged = age_amounts(fit, later, 2030).amounts
        assert aged["worth"].tolist() == pytest.approx(want)
        assert aged["net"].tolist() == [20000, 50000]


# 3. An ordinary case: two-column keys, a move to another group, a pension
#    in dollars of the year before, and a share between two ranks.
def test_ordinary_case():
    start = table(
        [
            [7, 1, "f60", 30, 12000.0, 0.1],
            [7, 2, "m60", 10, 9000.0, 0.2],
            [8, 1, "f60", 50, 0.0, 0.3],
            [9, 1, "f60", 20, 30000.0, 0.4],
            [9, 2, "f65", 60, 0.0, 0.5],
            [10, 1, "f65", 40, 18000.0, 0.6],
        ],
        ["house", "person", "group", "weight", "p", "d"],
    )
    fit = fit_ranks(
        start,
        key=("house", "person"),
        amounts=(one({2021: 200, 2022: 210, 2027: 260}, "p", "d", 2021),),
        totals={},
        min_known=1,
    )
    assert fit.ranks["rank"].tolist() == [0.65, 0.5, 0.25, 0.9, 0.3, 0.8]
    later = pd.DataFrame(
        {
            "person": [1, 1, 1],
            "house": [9, 8, 7],
            "group": "f65",
            "weight": [21.0, 51.0, 31.0],
            "changed": False,
        }
    )
    aged = age_amounts(fit, later, 2027).amounts
    # Six in ten of f65 have none: ranks 0.9, 0.25 and 0.65.
    assert aged["p"].tolist() == [18000 * 1.3, 0, 18000 * 1.3]
    assert aged["house"].tolist() == [9, 8, 7]


# 4. At the line: a rank equal to a share takes that share's value, and a
#    rank a little above it takes the next one.
def test_rank_on_a_share():
    start = table(
        [
            [1, "A", 1, 1, 0.5],
            [2, "A", 1, 2, 0.5],
            [3, "B", 1, 10, 0.5],
            [4, "B", 3, 20, 0.5],
            [5, "C", 1, 10, 0.5],
            [6, "C", 3.001, 20, 0.5],
        ],
        ["id", "group", "weight", "w", "d"],
    )
    fit = fit_ranks(
        start, key="id", amounts=(one(),), totals={}, min_known=1
    )
    assert rank_of(fit)[1] == 0.25
    for group, want in (("B", 10), ("C", 20)):
        later = pd.DataFrame(
            {"id": [1], "group": group, "weight": 1.0, "changed": False}
        )
        assert age_amounts(fit, later, 2022).amounts["w"].tolist() == [want]


# 5. Refusals, each with one thing wrong in a table that is otherwise good.
GOOD = {
    "id": [1, 2, 3],
    "group": ["A", "A", "A"],
    "weight": [1.0, 2.0, 3.0],
    "w": [0.0, 0.0, 5.0],
    "d": [0.1, 0.2, 0.3],
}


@pytest.mark.parametrize(
    ("column", "values", "code"),
    [
        ("d", [0.1, 0.1, 0.3], "DRAW_INVALID"),
        ("d", [0.1, 1.0, 0.3], "DRAW_INVALID"),
        ("d", [0.1, -0.1, 0.3], "DRAW_INVALID"),
        ("d", [0.1, None, 0.3], "DRAW_INVALID"),
        ("w", [0.0, np.inf, 5.0], "AMOUNT_INVALID"),
        ("w", [0.0, "5", 5.0], "AMOUNT_INVALID"),
        ("weight", [0.0, 2.0, 3.0], "WEIGHT_INVALID"),
        ("weight", [np.nan, 2.0, 3.0], "WEIGHT_INVALID"),
        ("weight", [np.inf, 2.0, 3.0], "WEIGHT_INVALID"),
        ("id", [1, 1, 3], "KEY_INVALID"),
        ("id", [1, None, 3], "KEY_INVALID"),
        ("w", None, "COLUMN_MISSING"),
        ("d", None, "COLUMN_MISSING"),
        ("group", None, "COLUMN_MISSING"),
    ],
)
def test_refusals_at_the_start(column, values, code):
    start = pd.DataFrame(GOOD)
    start = (
        start.drop(columns=column)
        if values is None
        else start.assign(**{column: values})
    )
    with pytest.raises(RankAgeingError) as caught:
        fit_ranks(start, key="id", amounts=(one(),), totals={}, min_known=1)
    assert caught.value.code == code


@pytest.mark.parametrize(
    ("change", "year", "code"),
    [
        ({"changed": [False, None, True]}, 2030, "CHANGED_INVALID"),
        ({"changed": [0, 1, 0]}, 2030, "CHANGED_INVALID"),
        ({"id": [1, 1, 3]}, 2030, "KEY_INVALID"),
        ({"weight": [1.0, 0.0, 1.0]}, 2030, "WEIGHT_INVALID"),
        ({}, 2021, "YEAR_TOO_EARLY"),
        ({}, 2029, "INDEX_INVALID"),
    ],
)
def test_refusals_later(change, year, code):
    start = pd.DataFrame(GOOD)
    fit = fit_ranks(start, key="id", amounts=(one(),), totals={}, min_known=1)
    later = start[["id", "group", "weight"]].assign(changed=False)
    with pytest.raises(RankAgeingError) as caught:
        age_amounts(fit, later.assign(**change), year)
    assert caught.value.code == code


# 6. Drawn tables against a model that follows the text in fractions.
STATES = [
    "not_at_start",
    "changed",
    "unknown_at_start",
    "no_group",
    "group_thin",
    "aged",
]


def model_rank(units, unit, amount):
    """The rank of a unit among those of its group with a known amount."""
    x = unit[amount]
    peers = [
        u
        for u in units
        if u["group"] == unit["group"] and u[amount] is not None
    ]
    total = sum(F(u["weight"]) for u in peers)
    below = sum(F(u["weight"]) for u in peers if u[amount] < x)
    if x == 0:
        draw = "d" + amount
        below += sum(
            F(u["weight"])
            for u in peers
            if u[amount] == 0 and u[draw] < unit[draw]
        )
        half = F(unit["weight"]) / 2
    else:
        half = sum(F(u["weight"]) for u in peers if u[amount] == x) / 2
    return (below + half) / total


def model_amount(units, group, amount, rank):
    peers = [
        u for u in units if u["group"] == group and u[amount] is not None
    ]
    total = sum(F(u["weight"]) for u in peers)
    return min(
        v
        for v in {u[amount] for u in peers}
        if sum(F(u["weight"]) for u in peers if u[amount] <= v) / total >= rank
    )


def known_in(units, group, amount):
    return sum(
        u["group"] == group and u[amount] is not None for u in units
    )


def draw_world(rng, whole=True):
    def heavy():
        return rng.randint(1, 9) if whole else rng.uniform(0.01, 5000)

    groups = ["g1", "g2", "g3", None]
    small = rng.random() < 0.5

    def amount():
        if rng.random() < 0.15:
            return None
        if rng.random() < 0.3:
            return 0
        return rng.randint(-3, 6) if small else rng.randint(-9999, 99999)

    units = []
    for i in range(rng.randint(1, 25)):
        units.append(
            {
                "id": i,
                "group": rng.choices(groups, [5, 3, 1, 0.5])[0],
                "weight": heavy(),
                "a": amount(),
                "b": amount(),
                "da": rng.random(),
                "db": rng.random(),
            }
        )
    later = [
        {
            "id": i,
            "group": rng.choices([*groups, "new"], [5, 3, 1, 0.5, 0.3])[0],
            "weight": heavy(),
            "changed": rng.random() < 0.15,
        }
        for i in range(30)
        if rng.random() < 0.8
    ]
    rng.shuffle(units)
    rng.shuffle(later)
    return units, later, rng.randint(1, 4)


@pytest.mark.parametrize("whole", [True, False])
@pytest.mark.parametrize("seed", range(DRAWS))
def test_against_the_model(seed, whole):
    rng = random.Random(9000 + seed)
    units, later, fewest = draw_world(rng, whole)
    names = ["id", "group", "weight", "a", "b", "da", "db"]
    start = pd.DataFrame(units, columns=names)
    fit = fit_ranks(
        start,
        key="id",
        amounts=(
            one({2022: 4, 2030: 5}, "a", "da"),
            one({2022: 4, 2030: 7}, "b", "db"),
        ),
        totals={"t": {"a": 1, "b": -1}, "u": {"b": -1}},
        min_known=fewest,
    )
    ranks = {
        (a, i): (r, k)
        for a, i, r, k in zip(
            fit.ranks["amount"],
            fit.ranks["id"],
            fit.ranks["rank"],
            fit.ranks["known"],
            strict=True,
        )
    }
    assert len(fit.ranks) == 2 * len(units)
    for u in units:
        for a in "ab":
            got, known = ranks[a, u["id"]]
            assert known == (u[a] is not None)
            if u[a] is None or u["group"] is None:
                assert np.isnan(got)
            else:
                want = float(model_rank(units, u, a))
                assert got == (want if whole else pytest.approx(want, 1e-14))
    frame = pd.DataFrame(later, columns=["id", "group", "weight", "changed"])
    frame["changed"] = frame["changed"].astype(bool)
    result = age_amounts(fit, frame, 2030)
    aged = result.amounts
    assert aged["id"].tolist() == [row["id"] for row in later]
    by_id = {u["id"]: u for u in units}
    want = []
    for a, factor in (("a", 1.25), ("b", 1.75)):
        states = []
        for n, row in enumerate(later):
            unit = by_id.get(row["id"])
            value = None
            if unit is None:
                state = "not_at_start"
            elif row["changed"]:
                state = "changed"
            elif unit[a] is None:
                state = "unknown_at_start"
            elif unit["group"] is None or row["group"] is None:
                state = "no_group"
            elif (
                min(
                    known_in(units, unit["group"], a),
                    known_in(units, row["group"], a),
                )
                < fewest
            ):
                state = "group_thin"
            else:
                state = "aged"
                rank = model_rank(units, unit, a)
                value = model_amount(units, row["group"], a, rank) * factor
            states.append(state)
            assert aged[f"{a}_state"].iloc[n] == state
            got = aged[a].iloc[n]
            assert np.isnan(got) if value is None else got == value
        for state in STATES:
            held = [
                row["weight"]
                for row, s in zip(later, states, strict=True)
                if s == state
            ]
            want.append((2030, a, state, len(held), math.fsum(held)))
        ids = {row["id"] for row in later}
        lost = [u["weight"] for u in units if u["id"] not in ids]
        want.append((2030, a, "gone", len(lost), math.fsum(lost)))
    for name, parts in (("t", {"a": 1, "b": -1}), ("u", {"b": -1})):
        whole = np.all([aged[f"{p}_state"] == "aged" for p in parts], axis=0)
        total = sum(sign * aged[p] for p, sign in parts.items())
        np.testing.assert_array_equal(
            aged[name].to_numpy(float), np.where(whole, total, np.nan)
        )
        assert (aged[f"{name}_state"] == "aged").tolist() == whole.tolist()
        weights = frame["weight"].to_numpy()
        for state, at in (("aged", whole), ("part_missing", ~whole)):
            held = math.fsum(weights[at])
            want.append((2030, name, state, int(at.sum()), held))
    got = {
        tuple(row)
        for row in result.counts[
            ["year", "amount", "state", "units", "weight"]
        ].itertuples(index=False, name=None)
    }
    assert got == set(want) and len(result.counts) == len(want)
