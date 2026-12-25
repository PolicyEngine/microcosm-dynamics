"""Pay from an earnings law on the run's wage index. Invented people."""

from __future__ import annotations

import pytest

from populace_dynamics.baselines import TR2026Intermediate
from populace_dynamics.wage_path import (
    Rescaled,
    WagePathError,
    on_baseline,
    up_to_maximum,
)

LAW = {2034: 72_477.0, 2035: 74_127.0}
BASELINE = {2034: 105_000.0, 2035: 109_065.0}


def _pay(pay, year=2035, drawn_year=2035, law=LAW, baseline=BASELINE):
    return on_baseline(
        pay,
        year,
        drawn_year=drawn_year,
        law_index=law,
        baseline_index=baseline,
    )


def _code(call):
    with pytest.raises(WagePathError) as caught:
        call()
    assert isinstance(caught.value, ValueError)
    return caught.value


def test_average_pay_of_the_law_is_average_pay_of_the_run():
    result = _pay(74_127.0)
    assert result.pay == pytest.approx(109_065.0, abs=1e-6)
    assert result.factor == pytest.approx(109_065 / 74_127)


def test_a_repeated_year_is_scaled_from_the_year_it_was_drawn_for():
    result = _pay(72_477.0, drawn_year=2034)
    assert result.pay == pytest.approx(109_065.0, abs=1e-6)


def test_rescaled_pay_cannot_be_rescaled():
    assert _code(lambda: _pay(_pay(74_127.0))).code == "ALREADY_RESCALED"


def test_the_maximum_comes_after_the_factor():
    result = _pay(3 * 74_127.0)
    assert result.pay == pytest.approx(327_195.0, abs=1e-6)
    assert up_to_maximum(result, 267_000.0) == 267_000.0
    refused = _code(lambda: up_to_maximum(222_381.0, 267_000.0))
    assert refused.code == "NOT_RESCALED"


def test_always_average_gives_the_baseline_index_in_even_and_odd_years():
    law = {
        year: 50_000.0 * 1.02 ** (year - 2024) for year in range(2024, 2061)
    }
    base = {
        year: 69_000.0 * 1.037 ** (year - 2024) for year in range(2024, 2061)
    }
    for year in range(2024, 2061):
        drawn = year - year % 2
        result = _pay(law[drawn], year, drawn, law, base)
        assert result.pay == pytest.approx(base[year], rel=1e-14)


@pytest.mark.parametrize("pay", [0.0, 0.1, 31_234.57, 1e7 / 3])
def test_equal_indexes_move_nothing_to_the_bit(pay):
    assert _pay(pay, law=LAW, baseline=LAW) == Rescaled(pay, 1.0)


def test_a_repeated_year_on_equal_indexes_still_grows_with_the_index():
    result = _pay(100.0, drawn_year=2034, law=LAW, baseline=LAW)
    assert result.factor == 74_127 / 72_477


def test_refusals_name_their_reason():
    missing = _code(lambda: _pay(1.0, year=2036))
    assert missing.code == "WAGE_INDEX_MISSING" and "2036" in str(missing)
    missing = _code(lambda: _pay(1.0, drawn_year=2033))
    assert missing.code == "WAGE_INDEX_MISSING" and "2033" in str(missing)
    for bad in (0.0, -1.0, float("nan"), float("inf"), None):
        refused = _code(lambda bad=bad: _pay(1.0, law={2035: bad}))
        assert refused.code == "WAGE_INDEX_NOT_POSITIVE"
    assert _code(lambda: _pay(1.0, 2034, 2035)).code == "DRAWN_YEAR_LATER"
    for bad in (-1.0, float("nan"), None, "5", True):
        assert _code(lambda bad=bad: _pay(bad)).code == "AMOUNT_INVALID"
    assert _code(lambda: _pay(1.0, year=2035.0)).code == "YEAR_INVALID"


def test_the_trustees_index_of_2035_is_the_baseline_of_the_hand_case():
    trustees = TR2026Intermediate().awi(2034, 2035)
    assert round(trustees[2035]) == BASELINE[2035]
    result = _pay(74_127.0, baseline=trustees)
    assert result.pay == pytest.approx(trustees[2035])
