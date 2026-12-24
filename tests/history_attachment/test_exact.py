"""Tests of the exact sums, mid-ranks and step functions."""

from __future__ import annotations

import math
from fractions import Fraction
from time import perf_counter

import numpy as np
import pytest

from populace_dynamics.history_attachment import exact

BIG = float(2**53)


def mixed_weights(seed, n):
    """Invented weights of very different sizes."""
    rng = np.random.default_rng(seed)
    return np.exp(rng.uniform(-40, 40, n))


def prefixes(weights):
    return [math.fsum(weights[: i + 1]) for i in range(len(weights))]


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_running_sums_equal_fsum_on_every_prefix(seed):
    weights = mixed_weights(seed, 1500)
    expected = np.array(prefixes(weights.tolist()))
    # The plain running sum gives other bits, so this test can fail.
    assert (np.cumsum(weights) != expected).any()
    found = exact.running_sums(weights)
    assert found.dtype == np.float64
    assert found.tobytes() == expected.tobytes()


def test_running_sums_of_survey_like_weights():
    rng = np.random.default_rng(4)
    weights = np.round(rng.uniform(0.5, 90.0, 1500), 3)
    expected = np.array(prefixes(weights.tolist()))
    assert (np.cumsum(weights) != expected).any()
    assert exact.running_sums(weights).tobytes() == expected.tobytes()


def test_running_sums_of_whole_numbers_past_two_to_the_53():
    # 2**53 + 1 lies halfway and rounds to even. The next 1 is counted
    # from the exact sum, 2**53 + 2, and not from the rounded one.
    weights = np.array([2**53, 1, 1, 1], dtype=np.int64)
    assert exact.running_sums(weights).tolist() == [
        BIG,
        BIG,
        BIG + 2,
        BIG + 4,
    ]
    assert np.cumsum(weights.astype(float)).tolist() == [BIG] * 4


def test_running_sums_at_the_ends_of_the_double_range():
    tiny = 5e-324
    weights = [tiny, tiny, 2.0**-1022, 1.0, 1e300, tiny]
    found = exact.running_sums(weights)
    assert found.tolist() == prefixes(weights)
    with pytest.raises(OverflowError, match="too large"):
        exact.running_sums([1.7e308, 1.7e308])


def test_running_sums_of_two_million_weights_take_seconds():
    rng = np.random.default_rng(5)
    weights = rng.uniform(1.0, 9e4, 2_000_000)
    start = perf_counter()
    found = exact.running_sums(weights)
    seconds = perf_counter() - start
    print(f"2 million weights: {seconds:.2f} s")
    assert found[-1] == math.fsum(weights)
    assert found[999_999] == math.fsum(weights[:1_000_000])
    assert seconds < 30  # a loose bound, for a busy machine


BAD_WEIGHTS = [
    [],
    [1.0, 0.0],
    [1.0, -1.0],
    [1.0, math.nan],
    [1.0, math.inf],
    [[1.0, 2.0]],
    ["1"],
    [True, True],
    None,
    np.array([2**53 + 1]),
]


@pytest.mark.parametrize("bad", BAD_WEIGHTS)
def test_bad_weights_are_errors(bad):
    amounts = np.zeros(np.size(bad))
    calls = [
        lambda: exact.running_sums(bad),
        lambda: exact.mid_ranks(bad),
        lambda: exact.tied_mid_ranks(amounts, bad),
        lambda: exact.StepFunction(amounts, bad),
    ]
    for call in calls:
        with pytest.raises(ValueError):
            call()


TOO_FINE = 2**53 + 1  # a double holds 2**53 and 2**53 + 2, but not this


@pytest.mark.parametrize("place", [0, 1, 2])
@pytest.mark.parametrize(
    ("bad", "message"),
    [
        (TOO_FINE, "can't hold"),
        (np.int64(TOO_FINE), "can't hold"),
        (np.uint64(TOO_FINE), "can't hold"),
        (np.array(TOO_FINE), "can't hold"),
        (True, "Boolean"),
        (np.True_, "Boolean"),
        (np.array(True), "Boolean"),
    ],
)
def test_a_mixed_list_changes_no_number(place, bad, message):
    mixed = [0.5, 2.0]
    mixed.insert(place, bad)
    # Alone, numpy would turn the list into doubles without a word.
    assert np.asarray(mixed).dtype == np.float64
    ones = [1.0] * 3
    for given in (mixed, tuple(mixed)):
        for call in (
            lambda given=given: exact.running_sums(given),
            lambda given=given: exact.mid_ranks(given),
            lambda given=given: exact.tied_mid_ranks(ones, given),
            lambda given=given: exact.tied_mid_ranks(given, ones),
            lambda given=given: exact.StepFunction(ones, given),
            lambda given=given: exact.StepFunction(given, ones),
        ):
            with pytest.raises(ValueError, match=message):
                call()


def test_a_mixed_list_can_hold_large_whole_numbers():
    # 2**53 + 2 is a double, so nothing changes.
    amounts = exact.StepFunction([2**53 + 2, 0.5, -3], [1, 0.5, 2]).amounts
    assert amounts.tolist() == [-3.0, 0.5, BIG + 2]


@pytest.mark.parametrize(
    "bad", [[1.0, math.nan], [1.0, math.inf], [1.0], [1.0, 2.0, 3.0], "ab"]
)
def test_bad_amounts_are_errors(bad):
    for function in (exact.tied_mid_ranks, exact.StepFunction):
        with pytest.raises(ValueError):
            function(bad, [1.0, 1.0])


def test_mid_rank_value_is_exact():
    rank = exact.MidRank(0.1, 0.2, 0.7)
    by_hand = (Fraction(0.1) + Fraction(0.2) / 2) / Fraction(0.7)
    assert rank.value == by_hand
    assert isinstance(rank.value, Fraction)
    # In doubles the half weight would vanish beside 2**53.
    assert exact.MidRank(BIG, 1.0, BIG * 2).value == Fraction(2**54 + 1, 2**55)


@pytest.mark.parametrize(
    "fields",
    [(0.0, 1.0, 0.0), (math.nan, 1.0, 2.0), (-1.0, 1.0, 2.0), (0, 0, 1)],
)
def test_mid_rank_refuses_impossible_sums(fields):
    with pytest.raises(ValueError):
        exact.MidRank(*fields)


def test_mid_ranks_of_unit_weights():
    ahead, own, total = exact.mid_ranks(np.ones(5))
    values = [
        exact.MidRank(a, w, total).value
        for a, w in zip(ahead, own, strict=True)
    ]
    # (i - 1/2) / n
    assert values == [Fraction(2 * i - 1, 10) for i in range(1, 6)]


def test_mid_ranks_round_each_sum_once_and_keep_the_order():
    weights = mixed_weights(6, 300)
    ahead, own, total = exact.mid_ranks(weights)
    rows = weights.tolist()
    assert ahead.tolist() == [math.fsum(rows[:i]) for i in range(300)]
    assert own.tolist() == rows
    assert total == math.fsum(rows)


@pytest.mark.parametrize(
    "weights",
    [
        # The exact sum 2**53 + 2 is a double. Step by step, 2**53 + 1 lies
        # halfway and rounds back to 2**53, twice.
        [BIG, 1.0, 1.0],
        # The exact sum is just past halfway and rounds up to 2**53 + 2. In
        # whatever order two are added first, the sum comes to 2**53.
        [BIG, 1.0, 2.0**-60],
    ],
)
def test_the_total_is_rounded_once(weights):
    assert float(np.cumsum(weights)[-1]) == BIG
    assert float(np.sum(weights)) == BIG
    assert exact.mid_ranks(weights)[2] == BIG + 2
    assert exact.tied_mid_ranks([1, 2, 3], weights)[2] == BIG + 2
    assert exact.tied_mid_ranks([1, 2, 2], weights)[2] == BIG + 2


def slow_ties(amounts, weights):
    ahead, own = [], []
    for amount in amounts:
        pairs = list(zip(amounts, weights, strict=True))
        ahead.append(math.fsum(w for a, w in pairs if a < amount))
        own.append(math.fsum(w for a, w in pairs if a == amount))
    return ahead, own, math.fsum(weights)


def test_tied_mid_ranks_by_hand():
    ahead, own, total = exact.tied_mid_ranks(
        [20, 10, 20, 30], [1.0, 2.0, 3.0, 4.0]
    )
    assert ahead.tolist() == [2.0, 0.0, 2.0, 6.0]
    assert own.tolist() == [4.0, 2.0, 4.0, 4.0]
    assert total == 10.0


def test_tied_mid_ranks_against_a_slow_count():
    rng = np.random.default_rng(7)
    amounts = rng.integers(0, 40, 300).astype(float)
    weights = mixed_weights(8, 300)
    ahead, own, total = exact.tied_mid_ranks(amounts, weights)
    expected = slow_ties(amounts.tolist(), weights.tolist())
    assert (ahead.tolist(), own.tolist(), total) == expected


def test_joint_weight_is_rounded_once():
    # The three tied weights sum to 2**53 + 2; two steps give 2**53.
    ahead, own, _ = exact.tied_mid_ranks([5, 5, 5], [BIG, 1.0, 1.0])
    assert own.tolist() == [BIG + 2] * 3
    assert ahead.tolist() == [0.0] * 3


def test_both_zeros_are_one_amount():
    ahead, own, _ = exact.tied_mid_ranks([0.0, -0.0], [1.0, 2.0])
    assert ahead.tolist() == [0.0, 0.0]
    assert own.tolist() == [3.0, 3.0]
    assert exact.StepFunction([0.0, -0.0], [1.0, 2.0]).amounts.size == 1


def slow_quantile(amounts, weights, p):
    total = Fraction(math.fsum(weights))
    for x in sorted(set(amounts)):
        part = math.fsum(
            w for a, w in zip(amounts, weights, strict=True) if a <= x
        )
        if Fraction(part) / total >= p:
            return x
    raise AssertionError(p)


def test_step_function_by_hand():
    step = exact.StepFunction([30, 0, 10, 0], [1.0, 1.0, 1.0, 1.0])
    assert step.amounts.tolist() == [0.0, 10.0, 30.0]
    assert step.sums.tolist() == [2.0, 3.0, 4.0]
    after = Fraction(1, 10**30)
    assert step.smallest_at_least(after) == 0.0
    assert step.smallest_at_least(Fraction(1, 2)) == 0.0
    assert step.smallest_at_least(Fraction(1, 2) + after) == 10.0
    assert step.smallest_at_least(Fraction(3, 4)) == 10.0
    assert step.smallest_at_least(Fraction(3, 4) + after) == 30.0
    assert step.smallest_at_least(Fraction(1)) == 30.0


def test_step_function_compares_exact_fractions():
    # 1/3 as a double lies below 1/3, so a comparison in doubles would
    # call the two equal.
    step = exact.StepFunction([1, 2], [1.0, 2.0])
    third = Fraction(1, 3)
    assert step.smallest_at_least(third) == 1.0
    assert step.smallest_at_least(third + Fraction(1, 10**40)) == 2.0
    assert float(third + Fraction(1, 10**40)) == 1 / 3


def test_step_function_against_a_slow_search():
    rng = np.random.default_rng(9)
    amounts = rng.integers(0, 25, 200).astype(float).tolist()
    weights = mixed_weights(10, 200).tolist()
    step = exact.StepFunction(amounts, weights)
    total = Fraction(step.sums[-1])
    points = [Fraction(int(k), 997) for k in rng.integers(1, 998, 60)]
    points += [Fraction(s) / total for s in step.sums]
    for p in points:
        assert step.smallest_at_least(p) == slow_quantile(amounts, weights, p)


@pytest.mark.parametrize(
    "p", [Fraction(0), Fraction(-1, 2), Fraction(3, 2), 0.5, 1, None]
)
def test_step_function_refuses_other_points(p):
    step = exact.StepFunction([1, 2], [1.0, 1.0])
    with pytest.raises(ValueError):
        step.smallest_at_least(p)
