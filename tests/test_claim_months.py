"""Claiming months under present law (``claim_months.py``).

The figures by hand come from men in 2020 in Social Security's table 6.B5.1,
with even weights within a year of age and a first month of 745.
"""

from __future__ import annotations

import hashlib
from dataclasses import FrozenInstanceError, replace
from datetime import date
from fractions import Fraction
from itertools import accumulate
from pathlib import Path

import pytest

from populace_dynamics.claim_months import (
    EVEN_11,
    EVEN_12,
    PILE_AT_67_ASSUMED,
    ClaimMonthError,
    ClaimMonths,
    at_own_fra,
    draw_month,
    draw_word,
    for_claim_chances,
    fra_birth_year,
    quiet_months,
)
from populace_dynamics.claiming import load_claim_age_reference
from populace_dynamics.ss.params import SSAParameters

TABLE = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "external"
    / "ssa_claim_ages_2026supplement.json"
)
EVEN = {age: EVEN_11 if age == 66 else EVEN_12 for age in range(62, 70)}
#: Lopsided weights, no two alike, so that a swapped month shows.
STEEP = {
    age: tuple(
        Fraction(place, sum(range(1, 13 - (age == 66))))
        for place in range(1, 13 - (age == 66))
    )
    for age in range(62, 70)
}
QUIET_ROWS = [
    (sex, year) for sex in ("male", "female") for year in range(2009, 2021)
]


def raw_row(sex: str = "male", year: int = 2020) -> dict:
    return dict(load_claim_age_reference(TABLE).row(sex, year)["raw"])


def men_2020(first_age: int = 745, weights=None) -> ClaimMonths:
    return quiet_months(
        raw_row(), weights or EVEN, first_age=first_age, source="men, 2020"
    )


def refused(code: str, call, *args, **kwargs) -> None:
    with pytest.raises(ClaimMonthError) as caught:
        call(*args, **kwargs)
    assert caught.value.code == code
    assert code in str(caught.value)


# The birth year that counts


@pytest.mark.parametrize(
    ("born", "year", "fra"),
    [
        (date(1960, 1, 1), 1959, 802),
        (date(1960, 1, 2), 1960, 804),
        (date(1959, 12, 31), 1959, 802),
        (date(1955, 1, 1), 1954, 792),
        (date(1960, 2, 1), 1960, 804),
    ],
)
def test_births_on_1_january_count_with_the_year_before(born, year, fra):
    law = SSAParameters(
        nawi={},
        wage_base={},
        pia_factors=(0.9, 0.32, 0.15),
        fra_months_by_birth_year=[(1943, 792)]
        + [(1955 + step, 794 + 2 * step) for step in range(6)],
        early_monthly_rates=(5 / 900, 5 / 1200),
        early_first_bracket_months=36,
        pe_us_revision="by hand",
    )
    assert fra_birth_year(born) == year
    assert law.fra_months(fra_birth_year(born)) == fra


# The shares by month


def test_men_in_2020_by_hand():
    """Catches counting conversions, and an FRA pile that isn't one."""
    months = men_2020()
    held = {
        745: Fraction(235, 5016),
        746: Fraction(235, 10032),
        792: Fraction(195, 836),
        793: Fraction(25, 4598),
        804: Fraction(35, 15048),
        840: Fraction(61, 836),
    }
    assert {month: months.shares[month] for month in held} == held
    assert list(months.shares) == list(range(745, 841))
    assert sum(months.shares.values()) == 1
    assert all(type(one) is Fraction for one in months.shares.values())
    assert (months.fra, months.first_age) == (792, 745)
    assert (months.source, months.labels) == ("men, 2020", ())


def test_moving_the_pile_by_hand():
    """Catches moving all of age 66 instead of the pile alone."""
    before = men_2020()
    for fra, there in [
        (804, Fraction(3545, 15048)),
        (798, Fraction(2195, 9196)),
    ]:
        after = at_own_fra(before, fra)
        assert after.fra == fra
        assert after.shares[792] == 0
        assert after.shares[fra] == there
        others = set(before.shares) - {792, fra}
        assert all(after.shares[m] == before.shares[m] for m in others)
        assert sum(after.shares.values()) == 1
        assert after.source == before.source
        assert after.first_age == before.first_age
    assert before.shares[792] == Fraction(195, 836)


def test_only_a_pile_at_67_is_labelled_an_assumption():
    months = men_2020()
    for fra in range(792, 804, 2):
        assert at_own_fra(months, fra).labels == ()
    assert at_own_fra(months, 804).labels == (PILE_AT_67_ASSUMED,)
    assert at_own_fra(months, 792) == months


@pytest.mark.parametrize("weights", [EVEN, STEEP], ids=["even", "steep"])
@pytest.mark.parametrize("first_age", [744, 745])
@pytest.mark.parametrize(("sex", "year"), QUIET_ROWS)
def test_every_quiet_row_comes_back(sex, year, first_age, weights):
    raw = raw_row(sex, year)
    months = quiet_months(
        raw, weights, first_age=first_age, source=f"{sex}, {year}"
    )
    exact = {
        name: Fraction(str(share))
        for name, share in raw.items()
        if share is not None and name != "disability_conversion"
    }
    total = sum(exact.values())

    def held(first: int, last: int) -> Fraction:
        return sum(
            months.shares.get(month, Fraction(0)) * total
            for month in range(first, last + 1)
        )

    assert {
        "age62": held(744, 755),
        "age63": held(756, 767),
        "age64": held(768, 779),
        "age65_before_fra": held(780, 791),
        "age66_at_fra": held(792, 792),
        "age66_after_fra": held(793, 803),
        "age67_69": held(804, 839),
        "age70plus": held(840, 840),
    } == exact
    assert held(804, 815) == held(816, 827) == held(828, 839)


def test_weights_keep_their_order():
    """12 or 11 weights, first month first; only month 744 can move."""
    months = men_2020(first_age=744, weights=STEEP)
    share = Fraction("23.5") / Fraction("83.6")
    assert months.shares[744] == share / 78
    assert months.shares[755] == share * 12 / 78
    after_fra = Fraction("5.0") / Fraction("83.6")
    assert months.shares[793] == after_fra / 66
    assert months.shares[803] == after_fra * 11 / 66
    later = men_2020(first_age=745, weights=STEEP)
    assert 744 not in later.shares
    assert later.shares[745] == share * 3 / 78
    assert later.shares[746] == months.shares[746]


# Draws


def test_words_by_hand():
    """Catches one word for both uses."""
    assert draw_word(1, 1, "month") == 17714009037578705057
    assert draw_word(1, 1, "move") == 2523640005802135376
    text = b"populace_dynamics.claim_response.v1|7|42|move"
    first = hashlib.sha256(text).digest()[:8]
    assert draw_word(42, 7, "move") == int.from_bytes(first, "big")


def test_drawn_months_by_hand():
    months = at_own_fra(men_2020(), 804)
    drawn = {
        person: draw_month(months, draw_word(person, 1, "month"))
        for person in (2, 3, 4, 5, 32)
    }
    assert drawn == {2: 747, 3: 780, 4: 804, 5: 804, 32: 813}


def test_a_running_total_must_exceed_the_word():
    half = Fraction(1, 2)
    shares = dict.fromkeys(range(744, 841), Fraction(0))
    months = ClaimMonths(
        shares=shares | {750: half, 760: half},
        fra=792,
        first_age=744,
        source="invented",
    )
    assert draw_month(months, 0) == 750
    assert draw_month(months, 2**63 - 1) == 750
    assert draw_month(months, 2**63) == 760
    assert draw_month(months, 2**64 - 1) == 760


def test_drawn_months_follow_the_shares():
    """Every month's own stretch of words gives that month, to the word."""
    months = at_own_fra(men_2020(), 804)
    start = 0
    for month, total in zip(
        months.shares, accumulate(months.shares.values()), strict=True
    ):
        end = -(-total.numerator * 2**64 // total.denominator)
        if months.shares[month]:
            assert draw_month(months, start) == month
            assert draw_month(months, end - 1) == month
        else:
            assert end == start
        start = end
    assert start == 2**64


# The form that another module reads


def test_shares_and_weights_by_hand():
    ages, weights = for_claim_chances(at_own_fra(men_2020(), 804))
    assert ages[67] == Fraction(655, 2508)
    assert weights[67] == (Fraction(709, 786),) + (Fraction(7, 786),) * 11
    assert (
        weights[62] == (Fraction(0), Fraction(1, 6)) + (Fraction(1, 12),) * 10
    )


@pytest.mark.parametrize("first_age", [744, 745])
@pytest.mark.parametrize("fra", [792, 798, 804])
def test_shares_and_weights_give_the_months_back(first_age, fra):
    months = at_own_fra(men_2020(first_age, STEEP), fra)
    ages, weights = for_claim_chances(months)
    assert list(ages) == list(range(62, 71))
    assert list(weights) == list(range(62, 70))
    assert sum(ages.values()) == 1
    assert all(len(w) == 12 and sum(w) == 1 for w in weights.values())
    back = {
        age * 12 + place: ages[age] * weight
        for age, twelve in weights.items()
        for place, weight in enumerate(twelve)
    } | {840: ages[70]}
    assert {m: s for m, s in back.items() if m >= first_age} == dict(
        months.shares
    )


def test_an_age_without_a_share_has_no_weights():
    months = quiet_months(
        raw_row() | {"age63": 0.0}, EVEN, first_age=745, source="invented"
    )
    refused("BAD_SHARE", for_claim_chances, months)


# Refusals


@pytest.mark.parametrize("year", [2002, 2003, 2008, 2021, 2025])
@pytest.mark.parametrize("sex", ["male", "female"])
def test_rows_of_other_years_are_refused(sex, year):
    refused(
        "ROW_NOT_QUIET",
        quiet_months,
        raw_row(sex, year),
        EVEN,
        first_age=745,
        source="t",
    )


@pytest.mark.parametrize(
    "change",
    [
        {"age66_at_fra": None},
        {"age65_at_fra": 0.0},
        {"age65_after_fra": 0.1},
        {"age66_before_fra": 1.1},
    ],
)
def test_one_wrong_column_makes_a_row_not_quiet(change):
    raw = raw_row() | change
    refused("ROW_NOT_QUIET", quiet_months, raw, EVEN, first_age=745, source="")


@pytest.mark.parametrize(
    "bad", [None, -0.1, float("nan"), float("inf"), "23.5", True]
)
def test_a_bad_share_is_refused(bad):
    raw = raw_row() | {"age62": bad}
    refused("BAD_SHARE", quiet_months, raw, EVEN, first_age=745, source="t")


def test_a_row_with_other_columns_is_refused():
    unknown = raw_row() | {"age71": 1.0}
    missing = raw_row()
    del missing["disability_conversion"]
    empty = {
        name: None if share is None else 0.0
        for name, share in raw_row().items()
    }
    for raw in (unknown, missing, empty):
        refused(
            "BAD_SHARE", quiet_months, raw, EVEN, first_age=745, source="t"
        )
    refused("BAD_SHARE", quiet_months, None, EVEN, first_age=745, source="t")


@pytest.mark.parametrize(
    "weights",
    [
        None,
        {age: EVEN[age] for age in range(62, 69)},
        EVEN | {70: EVEN_12},
        EVEN | {66: EVEN_12},
        EVEN | {67: EVEN_11},
        EVEN | {62: (1 / 12,) * 12},
        EVEN | {62: (Fraction(1, 13),) * 12},
        EVEN | {62: (Fraction(-1), Fraction(2)) + (Fraction(0),) * 10},
        EVEN | {62: 12},
    ],
)
def test_bad_weights_are_refused(weights):
    refused(
        "BAD_WEIGHTS",
        quiet_months,
        raw_row(),
        weights,
        first_age=745,
        source="t",
    )


@pytest.mark.parametrize("first_age", [743, 746, 62, 745.0, None])
def test_a_first_age_other_than_744_or_745_is_refused(first_age):
    refused("BAD_FIRST_AGE", men_2020, first_age)


@pytest.mark.parametrize("fra", [780, 791, 793, 803, 805, 816, 840, 804.0])
def test_the_pile_only_moves_to_an_fra_of_present_law(fra):
    refused("NOT_PRESENT_LAW", at_own_fra, men_2020(), fra)


def test_the_pile_moves_only_once():
    moved = at_own_fra(men_2020(), 798)
    for fra in (792, 798, 804):
        refused("NOT_PRESENT_LAW", at_own_fra, moved, fra)


@pytest.mark.parametrize("word", [-1, 2**64, 0.5, True, None])
def test_a_word_out_of_range_is_refused(word):
    refused("BAD_WORD", draw_month, men_2020(), word)


@pytest.mark.parametrize(
    "asked", [(1, 1, "Month"), (1.0, 1, "move"), (1, True, "move")]
)
def test_a_word_for_something_else_is_refused(asked):
    refused("BAD_WORD", draw_word, *asked)


def test_results_are_frozen_and_checked():
    months = men_2020()
    with pytest.raises(FrozenInstanceError):
        months.fra = 804
    with pytest.raises(TypeError):
        months.shares[792] = Fraction(0)
    shares = dict(months.shares)
    refused("BAD_SHARE", replace, months, shares=shares | {840: Fraction(1)})
    refused("BAD_SHARE", replace, months, shares=shares | {840: 61 / 836})
    del shares[792]
    refused("BAD_MONTH", replace, months, shares=shares)
    refused("BAD_FIRST_AGE", replace, months, first_age=746)
    refused("NOT_PRESENT_LAW", replace, months, fra=816)
