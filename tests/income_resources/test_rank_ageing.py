"""Ranks at the start and the amounts they give later; all data invented."""

from decimal import Decimal

import numpy as np
import pandas as pd
import pytest
from scipy import stats

from populace_dynamics.income_resources.rank_ageing import (
    RankAgeingError,
    RankedAmount,
    age_amounts,
    fit_ranks,
)

START, LATER = 2022, 2030
FLAT = {START: 100.0, LATER: 100.0}
STATES = [
    "not_at_start",
    "changed",
    "unknown_at_start",
    "no_group",
    "group_thin",
    "aged",
    "gone",
]


def table(group, weight=None, **columns):
    """A row for each letter of ``group``, with draws of their own."""
    size = len(group)
    return pd.DataFrame(
        {
            "id": range(1, size + 1),
            "group": list(group),
            "weight": [1] * size if weight is None else weight,
            "draw": (np.arange(size) + 0.5) / size,
            **columns,
        }
    )


def fit(start, *names, index=FLAT, min_known=1, totals=None):
    return fit_ranks(
        start,
        key=("id",),
        amounts=tuple(
            RankedAmount(name, draw="draw", dollar_year=START, index=index)
            for name in names or ("wealth",)
        ),
        totals=totals or {},
        min_known=min_known,
    )


def later_of(start, group=None, **columns):
    later = start[["id", "group", "weight"]].assign(changed=False)
    if group is not None:
        later["group"] = list(group)
    return later.assign(**columns)


def refused(code, call, *args, **kwargs):
    with pytest.raises(RankAgeingError) as caught:
        call(*args, **kwargs)
    assert caught.value.code == code
    assert isinstance(caught.value, ValueError)


# By hand.


@pytest.fixture
def case_1():
    return table(
        "AAAAABBBB",
        weight=[1, 1, 1, 1, 1, 1, 2, 1, 4],
        wealth=[-8_000, 0, 0, 50_000, 300_000, -2_000, 0, 40_000, 500_000],
        draw=[0.5, 0.7, 0.2, 0.5, 0.5, 0.5, 0.9, 0.5, 0.5],
    )


def test_debts_zeros_and_a_rank_that_equals_a_share(case_1):
    ranks = fit(case_1, index={START: 100, LATER: 110})
    assert ranks.ranks["rank"].tolist()[:5] == [0.1, 0.5, 0.3, 0.7, 0.9]
    cell = ranks.cross_section[ranks.cross_section["group"] == "B"]
    assert cell["value"].tolist() == [-2_000, 0, 40_000, 500_000]
    assert cell["weight"].tolist() == [1, 2, 1, 4]
    assert cell["share_at_or_below"].tolist() == [0.125, 0.375, 0.5, 1]

    moved = later_of(case_1, "BBBBBBBBB").head(5)
    aged = age_amounts(ranks, moved, LATER).amounts
    assert aged["wealth"].tolist() == pytest.approx(
        [-2_200, 44_000, 0, 550_000, 550_000], rel=1e-12
    )
    assert aged["wealth_state"].eq("aged").all()
    assert aged["year"].eq(LATER).all()


def test_equal_amounts_share_one_rank():
    start = table(
        "CCCDDD",
        weight=[1, 3, 4, 2, 3, 5],
        wealth=[10_000, 10_000, 90_000, 5_000, 20_000, 60_000],
    )
    ranks = fit(start)
    assert ranks.ranks["rank"].tolist()[:3] == [0.25, 0.25, 0.75]
    aged = age_amounts(ranks, later_of(start, "DDDDDD"), START).amounts
    assert aged["wealth"].tolist()[:3] == [20_000, 20_000, 60_000]


@pytest.mark.parametrize(
    "assets_up, debts_up, total",
    [(1.0, 1.0, [-10_000, 80_000]), (1.2, 1.1, [-9_000, 96_000])],
)
def test_a_total_adds_aged_parts_each_with_its_own_index(
    assets_up, debts_up, total
):
    start = table(
        "AABB",
        liquid_assets=[10_000, 50_000, 20_000, 80_000],
        debts=[4_000, 1_000, 0, 30_000],
        itself=[6_000, 49_000, 20_000, 50_000],
    )
    ranks = fit_ranks(
        start,
        key=("id",),
        amounts=(
            RankedAmount(
                "liquid_assets", "draw", START, {START: 1, LATER: assets_up}
            ),
            RankedAmount("debts", "draw", START, {START: 1, LATER: debts_up}),
            RankedAmount("itself", "draw", START, FLAT),
        ),
        totals={"net_worth": {"liquid_assets": 1, "debts": -1}},
        min_known=1,
    )
    aged = age_amounts(ranks, later_of(start, "BBBB"), LATER).amounts
    assert aged["net_worth"].tolist()[:2] == pytest.approx(total, rel=1e-12)
    assert aged["net_worth_state"].eq("aged").all()
    assert aged["itself"].tolist()[:2] == [20_000, 50_000]


@pytest.fixture
def case_4():
    start = table(
        "AAAAB", weight=[1, 1, 1, 2, 1], wealth=[100, None, 300, 500, 900]
    )
    later = pd.DataFrame(
        {
            "id": [1, 2, 3, 5, 6],
            "group": list("AAAAA"),
            "weight": [1, 1, 1, 1, 3],
            "changed": [False, False, True, False, False],
        }
    )
    return start, later


def test_a_unit_without_an_amount_is_named_and_counted(case_4):
    start, later = case_4
    ranks = fit(start, min_known=2)
    assert ranks.ranks["known"].tolist() == [True, False, True, True, True]
    np.testing.assert_array_equal(
        ranks.ranks["rank"].head(4), [0.125, np.nan, 0.375, 0.75]
    )
    aged = age_amounts(ranks, later, LATER)
    assert aged.amounts["wealth_state"].tolist() == [
        "aged",
        "unknown_at_start",
        "changed",
        "group_thin",
        "not_at_start",
    ]
    assert aged.amounts["weight"].tolist() == [1, 1, 1, 1, 3]
    np.testing.assert_array_equal(
        aged.amounts["wealth"], [100, np.nan, np.nan, np.nan, np.nan]
    )
    counts = aged.counts.set_index("state")
    assert counts.index.tolist() == STATES
    assert counts["units"].tolist() == [1, 1, 1, 0, 1, 1, 1]
    assert counts["weight"].tolist() == [3, 1, 1, 0, 1, 1, 2]
    assert counts["year"].eq(LATER).all()
    assert counts["amount"].eq("wealth").all()

    later["group"] = list("BAAAA")
    moved = age_amounts(ranks, later, LATER).amounts
    assert moved["wealth_state"].iloc[0] == "group_thin"


# What the hand-made cases leave out.


def test_the_first_state_that_applies_is_given():
    """Every trouble at once, and then one fewer in each row."""
    start = table(
        [None, "T", None, "T", "A", "A", "A"],
        wealth=[None, None, 1, 2, 3, 4, 5],
    )
    later = pd.DataFrame(
        {
            "id": [8, 1, 2, 3, 4, 5, 6],
            "group": [None, None, None, "A", "A", "T", "A"],
            "weight": 1,
            "changed": [True, True, False, False, False, False, False],
        }
    )
    aged = age_amounts(fit(start, min_known=2), later, LATER).amounts
    assert aged["wealth_state"].tolist() == [
        "not_at_start",
        "changed",
        "unknown_at_start",
        "no_group",
        "group_thin",
        "group_thin",
        "aged",
    ]


def test_a_group_lost_or_never_seen_gives_no_amount():
    start = table("AAA", wealth=[1, 2, 3])
    later = later_of(start, [None, "never seen", "A"])
    aged = age_amounts(fit(start), later, LATER).amounts
    assert aged["wealth_state"].tolist() == ["no_group", "group_thin", "aged"]


def test_a_group_can_be_thin_for_one_amount_alone():
    start = table("AAA", cash=[1, 2, 3], debts=[4, None, None])
    ranks = fit(start, "cash", "debts", min_known=2)
    aged = age_amounts(ranks, later_of(start), LATER).amounts
    assert aged["cash_state"].tolist() == ["aged"] * 3
    assert aged["debts_state"].tolist() == [
        "group_thin",
        "unknown_at_start",
        "unknown_at_start",
    ]


def test_a_group_is_thin_by_its_units_not_their_weight():
    start = table("AAB", weight=[0.5, 0.5, 9], wealth=[1, 2, 3])
    aged = age_amounts(fit(start, min_known=2), later_of(start), LATER)
    assert aged.amounts["wealth_state"].tolist() == [
        "aged",
        "aged",
        "group_thin",
    ]


def test_each_amount_orders_its_zeros_by_its_own_draws():
    start = table("AA", cash=0, debts=0, first=[0.1, 0.2], second=[0.4, 0.3])
    ranks = fit_ranks(
        start,
        key=("id",),
        amounts=(
            RankedAmount("cash", "first", START, FLAT),
            RankedAmount("debts", "second", START, FLAT),
        ),
        totals={},
        min_known=1,
    )
    assert ranks.ranks["rank"].tolist() == [0.25, 0.75, 0.75, 0.25]


def test_a_total_lacks_an_amount_if_one_part_does():
    start = table("AA", weight=[1, 3], cash=[5, 7], debts=[None, 1])
    ranks = fit(
        start, "cash", "debts", totals={"net": {"cash": 1, "debts": -1}}
    )
    aged = age_amounts(ranks, later_of(start), START)
    np.testing.assert_array_equal(aged.amounts["net"], [np.nan, 6])
    assert aged.amounts["net_state"].tolist() == ["part_missing", "aged"]
    net = aged.counts[aged.counts["amount"] == "net"]
    assert net["state"].tolist() == ["aged", "part_missing"]
    assert net["units"].tolist() == [1, 1]
    assert net["weight"].tolist() == [3, 1]


def test_each_amount_starts_from_the_year_of_its_own_dollars():
    start = table("A", wealth=[100], pension=[100])
    index = {2021: 1.0, START: 2.0, LATER: 4.0}
    ranks = fit_ranks(
        start,
        key=["id"],
        amounts=(
            RankedAmount("wealth", "draw", START, index),
            RankedAmount("pension", "draw", 2021, index),
        ),
        totals={},
        min_known=1,
    )
    aged = age_amounts(ranks, later_of(start), LATER).amounts
    assert aged[["wealth", "pension"]].to_numpy().tolist() == [[200, 400]]


def test_an_index_in_single_precision_loses_nothing_more():
    index = {START: np.float32(3), LATER: np.float32(7)}
    start = table("A", wealth=[1_000_000])
    aged = age_amounts(fit(start, index=index), later_of(start), LATER)
    assert aged.amounts["wealth"].tolist() == [1_000_000 * (7 / 3)]


def test_ranks_equal_shares_for_weights_that_floats_cannot_hold():
    """Ten units of 0.1 have ranks at every other share of twenty."""
    start = table("A" * 10 + "B" * 20, weight=0.1, wealth=range(1, 31))
    ranks = fit(start)
    share = ranks.cross_section["share_at_or_below"].tolist()[10:]
    assert ranks.ranks["rank"].tolist()[:10] == share[::2]


def test_a_rank_that_misses_a_share_by_rounding_equals_it():
    """Five units of 0.1 move to thirty others of 0.1."""
    start = table(
        "A" * 5 + "B" * 30, weight=0.1, wealth=[*range(1, 6), *range(1, 31)]
    )
    ranks = fit(start)
    rank = ranks.ranks["rank"].tolist()[:5]
    assert rank == pytest.approx([0.1, 0.3, 0.5, 0.7, 0.9], abs=1e-15)
    assert rank[1] > 0.3
    aged = age_amounts(ranks, later_of(start, "B" * 35), LATER).amounts
    assert aged["wealth"].tolist()[:5] == [3, 9, 15, 21, 27]
    assert aged["wealth"].tolist()[5:] == list(range(1, 31))


def test_a_weight_too_small_to_tell_from_rounding_is_refused():
    start = table("AAA", weight=[1, 1e-11, 1], wealth=[1, 2, 3])
    aged = age_amounts(fit(start), later_of(start), LATER).amounts
    assert aged["wealth"].tolist() == [1, 2, 3]
    refused("WEIGHT_INVALID", fit, start.assign(weight=[1, 1e-12, 1]))


def test_the_result_keeps_the_arguments_and_no_later_edit(case_1):
    index = dict(FLAT)
    kept = case_1.copy()
    ranks = fit(case_1, index=index, totals={"sum": {"wealth": 1}})
    assert ranks.key == ("id",)
    assert ranks.amounts == (RankedAmount("wealth", "draw", START, FLAT),)
    assert ranks.totals == {"sum": {"wealth": 1}}
    assert ranks.min_known == 1
    pd.testing.assert_frame_equal(case_1, kept)
    index[LATER] = 500.0
    case_1["wealth"] = 1
    aged = age_amounts(ranks, later_of(kept), LATER).amounts
    assert aged["wealth"].tolist() == kept["wealth"].tolist()


def test_a_key_of_two_columns_and_no_later_rows():
    start = table("AA", wealth=[1, 2], id=[1, 1], person=["a", "b"])
    ranks = fit_ranks(
        start,
        key=("id", "person"),
        amounts=(RankedAmount("wealth", "draw", START, FLAT),),
        totals={},
        min_known=1,
    )
    later = start.assign(changed=False)
    aged = age_amounts(ranks, later[::-1], START).amounts
    assert aged["person"].tolist() == ["b", "a"]
    assert aged["wealth"].tolist() == [2, 1]
    none = age_amounts(ranks, later.head(0), START)
    assert len(none.amounts) == 0
    assert none.counts["units"].tolist() == [0, 0, 0, 0, 0, 0, 2]


def test_ids_of_two_kinds_are_refused():
    start = table("AAB", wealth=[1, 2, 3])
    later = later_of(start)
    words = {"id": ["1", "2", "3"]}
    texts, text_later = start.assign(**words), later.assign(**words)
    for units, moved, detail in (
        (texts, later, "id is text at the start and a number later"),
        (start, text_later, "id is a number at the start and text later"),
    ):
        with pytest.raises(RankAgeingError, match=detail) as caught:
            age_amounts(fit(units), moved, LATER)
        assert caught.value.code == "KEY_INVALID"
        none = age_amounts(fit(units), moved.head(0), LATER)
        assert none.counts.set_index("state")["units"]["gone"] == 3
    whole = age_amounts(fit(start), later, LATER).amounts
    for units, moved in (
        (texts, text_later),
        (start, later.assign(id=[1.0, 2.0, 3.0])),
    ):
        aged = age_amounts(fit(units), moved, LATER).amounts
        assert aged["wealth"].tolist() == whole["wealth"].tolist() == [1, 2, 3]


@pytest.mark.parametrize("ids", [["1", 2, 3], [1, 2, "3"], [1.5, "2", 3]])
def test_an_id_column_of_two_kinds_is_refused(ids):
    start = table("AAB", wealth=[1, 2, 3])
    ranks, mixed = fit(start), pd.Series(ids, dtype=object)
    refused("KEY_INVALID", fit, start.assign(id=mixed))
    later = later_of(start).assign(id=mixed)
    refused("KEY_INVALID", age_amounts, ranks, later, LATER)


NO_KEYS = {
    "empty": "",
    "spaces": " \t",
    "bytes": b"2",
    "yes": True,
    "numpy's no": np.False_,
    "infinite": np.inf,
    "minus infinite": -np.inf,
    "complex": 2 + 0j,
    "a date": pd.Timestamp("2022-01-01"),
    "a decimal": Decimal(2),
    "a tuple": ("2",),
}


@pytest.mark.parametrize("alone", [True, False], ids=["alone", "beside"])
@pytest.mark.parametrize("bad", NO_KEYS.values(), ids=NO_KEYS)
def test_a_key_is_text_or_a_finite_number(bad, alone):
    """The bad key stands alone, or beside a good one of its kind."""
    good = "5" if isinstance(bad, str) else 5
    ids = pd.Series([bad] if alone else [good, bad], dtype=object)
    start = table("A" * len(ids), wealth=1)
    ranks, later = fit(start), later_of(start)
    refused("KEY_INVALID", fit, start.assign(id=ids))
    refused("KEY_INVALID", age_amounts, ranks, later.assign(id=ids), LATER)


def test_a_column_of_yes_and_no_is_no_key():
    """A Boolean column isn't read as the ids 1 and 0."""
    start = table("AA", wealth=[1, 2], id=[1, 0])
    ranks, later = fit(start), later_of(start)
    refused("KEY_INVALID", fit, start.assign(id=[True, False]))
    later["id"] = [True, False]
    refused("KEY_INVALID", age_amounts, ranks, later, LATER)


def test_every_column_of_a_key_is_checked():
    start = table("AA", wealth=[1, 2], person=["7", " "])
    refused(
        "KEY_INVALID",
        fit_ranks,
        start,
        key=("id", "person"),
        amounts=(RankedAmount("wealth", "draw", START, FLAT),),
        totals={},
        min_known=1,
    )


@pytest.mark.parametrize(
    "ids",
    [
        [1.0, 2.0],
        pd.Series([1, 2.0], dtype=object),
        pd.Series([np.int8(1), np.float32(2)], dtype=object),
        pd.array([1, 2], dtype="Int64"),
    ],
    ids=["floats", "both", "numpy", "nullable"],
)
def test_one_and_one_point_zero_are_the_same_key(ids):
    start = table("AA", wealth=[1, 2])
    ranks, later = fit(start), later_of(start).assign(id=ids)
    aged = age_amounts(ranks, later, LATER).amounts
    assert aged["wealth"].tolist() == [1, 2]
    refused("KEY_INVALID", fit, start.assign(id=[1, 1.0]))


def test_a_huge_whole_number_is_a_key():
    start = table("AA", wealth=[1, 2])
    start["id"] = pd.Series([10**400, 1], dtype=object)
    aged = age_amounts(fit(start), later_of(start), LATER).amounts
    assert aged["wealth"].tolist() == [1, 2]


def test_each_column_of_a_key_has_its_own_kind():
    start = table("AA", wealth=[1, 2], id=[1, 1], person=["7", "8"])
    ranks = fit_ranks(
        start,
        key=("id", "person"),
        amounts=(RankedAmount("wealth", "draw", START, FLAT),),
        totals={},
        min_known=1,
    )
    later = start.assign(changed=False)
    aged = age_amounts(ranks, later, LATER).amounts
    assert aged["wealth"].tolist() == [1, 2]
    with pytest.raises(RankAgeingError, match="person is text at the start"):
        age_amounts(ranks, later.assign(person=[7, 8]), LATER)


# Drawn with a fixed seed.


@pytest.fixture(scope="module")
def drawn():
    """300 pairs of groups, and the same units after half have moved."""
    rng = np.random.default_rng(20261224)
    sizes = rng.integers(1, 25, 600)
    group = np.repeat(
        [f"{n // 2:03d}{'ab'[n % 2]}" for n in range(600)], sizes
    )
    size = len(group)
    amount = rng.integers(1, 30, size) * rng.choice([-7, 11, 500], size)
    start = pd.DataFrame(
        {
            "id": rng.permutation(size),
            "group": group,
            "weight": rng.integers(1, 9, size),
            "wealth": np.where(rng.random(size) < 0.3, 0, amount),
            "draw": rng.random(size),
        }
    )
    start["wealth"] = start["wealth"].where(rng.random(size) >= 0.05)
    other = np.where(start["group"].str[-1] == "a", "b", "a")
    moved = np.where(
        rng.random(size) < 0.5, start["group"].str[:3] + other, group
    )
    return start, later_of(start, moved)


def test_in_its_own_group_every_amount_comes_back(drawn):
    start, _ = drawn
    aged = age_amounts(fit(start), later_of(start), START).amounts
    np.testing.assert_array_equal(aged["wealth"], start["wealth"])
    known = start["wealth"].notna()
    assert (aged["wealth_state"] == "aged").eq(known).all()


@pytest.mark.parametrize("unit", [0.1, 1 / 3, 1e-6, 12_345.678])
def test_the_unit_of_the_weights_changes_no_amount(drawn, unit):
    """Shares of whole weights are ties where they equal a rank."""
    start, later = drawn
    whole = age_amounts(fit(start), later, LATER).amounts
    scaled = start.assign(weight=start["weight"] * unit)
    aged = age_amounts(fit(scaled), later, LATER).amounts
    pd.testing.assert_frame_equal(aged, whole)


def test_a_higher_rank_never_gives_less(drawn):
    start, later = drawn
    ranks = fit(start)
    aged = age_amounts(ranks, later, LATER).amounts
    aged["rank"] = ranks.ranks["rank"]
    aged = aged[aged["wealth_state"] == "aged"].sort_values(["group", "rank"])
    step = aged.groupby("group")[["rank", "wealth"]].diff().dropna()
    assert len(step) > 1_000
    assert (step["wealth"] >= 0).all()
    assert (step.loc[step["rank"] == 0, "wealth"] == 0).all()
    assert (step["rank"] == 0).sum() > 100


def test_row_order_and_later_weights_change_no_amount(drawn):
    start, later = drawn
    first = age_amounts(fit(start), later, LATER).amounts.set_index("id")
    again = age_amounts(
        fit(start.sample(frac=1, random_state=1)),
        later.sample(frac=1, random_state=2).assign(weight=2.5),
        LATER,
    ).amounts.set_index("id")
    columns = ["wealth", "wealth_state"]
    pd.testing.assert_frame_equal(
        first[columns], again.loc[first.index, columns]
    )


def test_the_states_add_up_to_the_later_rows(drawn):
    start, later = drawn
    later = later.assign(changed=later["id"] % 7 == 0).iloc[100:]
    later.loc[later["id"] % 5 == 0, "id"] += len(start)
    later["group"] = later["group"].where(later["id"] % 11 != 0)
    counts = age_amounts(fit(start, min_known=4), later, LATER).counts
    counts = counts.set_index("state")
    assert (counts["units"] > 0).all()
    here = counts.drop("gone")
    assert here["units"].sum() == len(later)
    assert here["weight"].sum() == later["weight"].sum()
    gone = ~start["id"].isin(later["id"])
    assert counts.loc["gone", "units"] == gone.sum()
    assert counts.loc["gone", "weight"] == start.loc[gone, "weight"].sum()


def test_amounts_agree_with_numpy_quantiles(drawn):
    start, later = drawn
    ranks = fit(start)
    aged = age_amounts(ranks, later, LATER).amounts
    known = start[start["wealth"].notna()]
    cells = dict(list(known.groupby("group")))
    checked = 0
    for name, rows in aged.groupby("group"):
        rows = rows[rows["wealth_state"] == "aged"]
        if rows.empty:
            continue
        cell = cells[name]
        expected = np.quantile(
            cell["wealth"].to_numpy(),
            ranks.ranks["rank"].to_numpy()[rows.index],
            weights=cell["weight"].to_numpy(),
            method="inverted_cdf",
        )
        np.testing.assert_array_equal(rows["wealth"], expected)
        checked += len(rows)
    assert checked > 5_000


def test_ranks_agree_with_scipy_on_repeated_units(drawn):
    start, _ = drawn
    rank = fit(start).ranks["rank"].to_numpy()
    known = start[start["wealth"].notna()]
    assert np.isnan(rank).sum() == len(start) - len(known) > 0
    for _, cell in known.groupby("group"):
        value = cell["wealth"] + cell["draw"].where(cell["wealth"] == 0, 0)
        repeated = np.repeat(value.to_numpy(), cell["weight"])
        expected = (stats.rankdata(repeated) - 0.5) / len(repeated)
        np.testing.assert_array_equal(
            np.repeat(rank[cell.index], cell["weight"]), expected
        )


# Refusals.


@pytest.mark.parametrize("name", ["id", "group", "weight", "wealth", "draw"])
def test_a_start_without_a_column_is_refused(case_1, name):
    refused("COLUMN_MISSING", fit, case_1.drop(columns=name))


@pytest.mark.parametrize(
    "code, column, value",
    [
        ("KEY_INVALID", "id", None),
        ("KEY_INVALID", "id", 2),
        ("WEIGHT_INVALID", "weight", None),
        ("WEIGHT_INVALID", "weight", 0),
        ("WEIGHT_INVALID", "weight", -1),
        ("WEIGHT_INVALID", "weight", np.inf),
        ("WEIGHT_INVALID", "weight", "1"),
        ("WEIGHT_INVALID", "weight", 1e-30),
        ("AMOUNT_INVALID", "wealth", np.inf),
        ("AMOUNT_INVALID", "wealth", -np.inf),
        ("AMOUNT_INVALID", "wealth", "50000"),
        ("AMOUNT_INVALID", "wealth", True),
    ],
)
def test_a_bad_value_at_the_start_is_refused(case_1, code, column, value):
    case_1[column] = case_1[column].astype(object)
    case_1.loc[3, column] = value
    refused(code, fit, case_1)


@pytest.mark.parametrize("draw", [None, -0.1, 1.0, np.inf, "0.3", 0.2])
def test_a_bad_draw_of_a_zero_is_refused(case_1, draw):
    """The last one is the draw of the other zero in its group."""
    case_1["draw"] = case_1["draw"].astype(object)
    case_1.loc[1, "draw"] = draw
    refused("DRAW_INVALID", fit, case_1)


def test_draws_of_other_amounts_and_groups_are_not_compared(case_1):
    case_1["draw"] = [None, 0.7, 0.2, -1, 5, None, 0.7, 0.2, 0.2]
    assert fit(case_1).ranks["rank"].notna().all()


@pytest.mark.parametrize("min_known", [0, -1, 1.5, True, None])
def test_a_bad_fewest_number_is_refused(case_1, min_known):
    refused("MIN_KNOWN_INVALID", fit, case_1, min_known=min_known)


@pytest.mark.parametrize(
    "index",
    [
        {LATER: 1.0},
        {START: 0.0, LATER: 1.0},
        {START: 1.0, LATER: -1.0},
        {START: 1.0, LATER: np.nan},
        {START: 1.0, LATER: np.inf},
        {START: 1.0, LATER: "1"},
        [1.0, 1.0],
    ],
)
def test_a_bad_index_is_refused(case_1, index):
    refused("INDEX_INVALID", fit, case_1, index=index)


def test_a_year_outside_the_index_is_refused(case_1):
    ranks, later = fit(case_1), later_of(case_1)
    refused("INDEX_INVALID", age_amounts, ranks, later, LATER + 1)
    refused("YEAR_TOO_EARLY", age_amounts, ranks, later, START - 1)


@pytest.mark.parametrize(
    "names, totals",
    [
        ((), {}),
        (("wealth", "wealth"), {}),
        (("wealth", "debts"), {"wealth": {"debts": 1}}),
        (("wealth",), {"net": {"wealth": 1, "debts": -1}}),
        (("wealth",), {"net": {"wealth": 2}}),
        (("wealth",), {"net": {"wealth": 0.5}}),
        (("wealth",), {"net": {}}),
        (("wealth",), {"group": {"wealth": 1}}),
        (("wealth", "wealth_state"), {}),
    ],
)
def test_bad_names_are_refused(case_1, names, totals):
    case_1 = case_1.assign(debts=1, wealth_state=1)
    amounts = tuple(RankedAmount(n, "draw", START, FLAT) for n in names)
    refused(
        "NAMES_INVALID",
        fit_ranks,
        case_1,
        key=("id",),
        amounts=amounts,
        totals=totals,
        min_known=1,
    )


@pytest.mark.parametrize("name", ["id", "group", "weight", "changed"])
def test_later_rows_without_a_column_are_refused(case_1, name):
    later = later_of(case_1).drop(columns=name)
    refused("COLUMN_MISSING", age_amounts, fit(case_1), later, LATER)


@pytest.mark.parametrize(
    "code, column, value",
    [
        ("KEY_INVALID", "id", None),
        ("KEY_INVALID", "id", 2),
        ("WEIGHT_INVALID", "weight", 0),
        ("WEIGHT_INVALID", "weight", np.nan),
        ("CHANGED_INVALID", "changed", None),
        ("CHANGED_INVALID", "changed", 1),
        ("CHANGED_INVALID", "changed", "False"),
    ],
)
def test_a_bad_later_value_is_refused(case_1, code, column, value):
    later = later_of(case_1)
    later[column] = later[column].astype(object)
    later.loc[3, column] = value
    refused(code, age_amounts, fit(case_1), later, LATER)
