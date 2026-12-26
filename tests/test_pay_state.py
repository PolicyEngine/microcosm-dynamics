"""Known pay, true zeros and missing pay. Invented people."""

from __future__ import annotations

import random
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.pay_state import (
    Pay,
    PayState,
    PayStateError,
    count_by_age,
    pay_state,
)


def test_people_without_an_earnings_model_are_counted_as_missing():
    people = [
        (45, 60_000.0, True, 3.0),
        (5, 0.0, None, 1.0),
        (40, 0.0, False, 2.0),
    ]
    counts = count_by_age(
        (2030, age, weight, pay_state(age, amount, modeled))
        for age, amount, modeled, weight in people
    )
    assert [(c.age, c.state, c.people, c.weight) for c in counts] == [
        (5, PayState.UNDER_15, 1, 1.0),
        (40, PayState.OUTSIDE_MODEL, 1, 2.0),
        (45, PayState.KNOWN_AMOUNT, 1, 3.0),
    ]


def test_a_known_zero_is_not_counted_as_pay():
    # Somebody whom the model describes, and who doesn't work.
    (count,) = count_by_age([(2030, 40, 3.0, pay_state(40, 0.0, True))])
    assert (count.state, count.people, count.weight) == (
        PayState.KNOWN_ZERO,
        1,
        3.0,
    )


def test_each_state_has_its_amount():
    assert pay_state(45, 100.0, True) == Pay(PayState.KNOWN_AMOUNT, 100.0)
    assert pay_state(45, 0.0, np.True_) == Pay(PayState.KNOWN_ZERO, 0.0)
    assert pay_state(14, None, None) == Pay(PayState.UNDER_15, 0.0)
    for nothing in (0.0, None, float("nan"), pd.NA):
        assert pay_state(15, nothing, False) == Pay(
            PayState.OUTSIDE_MODEL, None
        )


@pytest.mark.parametrize(
    ("arguments", "code"),
    [
        ((15, 0.0, None), "EARNINGS_MODEL_UNSTATED"),
        ((40, 5.0, pd.NA), "EARNINGS_MODEL_UNSTATED"),
        ((40, 5.0, "yes"), "EARNINGS_MODEL_UNSTATED"),
        ((40, 5.0, False), "PAY_OUTSIDE_MODEL"),
        ((40, None, True), "AMOUNT_MISSING"),
        ((40, -1.0, True), "AMOUNT_INVALID"),
        ((40, float("inf"), True), "AMOUNT_INVALID"),
        ((14, 5.0, None), "PAY_UNDER_15"),
        ((-1, 0.0, True), "ROW_INVALID"),
        ((40.5, 0.0, True), "ROW_INVALID"),
    ],
)
def test_refusals_name_their_reason(arguments, code):
    with pytest.raises(PayStateError) as caught:
        pay_state(*arguments)
    assert caught.value.code == code


def test_states_add_up_to_all_people_and_all_weight():
    draw = random.Random(20)
    rows = []
    for _ in range(2_000):
        age, modeled = draw.randrange(0, 100), draw.random() < 0.7
        pay = draw.choice([0.0, 40_000.0]) if modeled and age >= 15 else 0.0
        rows.append(
            (
                draw.choice([2030, 2031]),
                age,
                float(draw.randrange(1, 9)),
                pay_state(age, pay, modeled),
            )
        )
    counts = count_by_age(rows)
    assert sum(c.people for c in counts) == len(rows)
    assert sum(c.weight for c in counts) == sum(row[2] for row in rows)
    draw.shuffle(rows)
    assert count_by_age(rows) == counts


# --------------------------------------------------------------------------
# What earlier reviews found elsewhere
# --------------------------------------------------------------------------
def _refusal(call):
    with pytest.raises(PayStateError) as caught:
        call()
    return caught.value


KNOWN = Pay(PayState.KNOWN_AMOUNT, 987654.0)


@pytest.mark.parametrize(
    "bad",
    [
        *(True, "5", float("inf"), -1.0, Decimal(5), 10**400),
        *(np.ma.masked, np.timedelta64(5, "D")),
    ],
    ids=lambda value: repr(value)[:20],
)
def test_only_finite_numbers_are_pay_or_weight(bad):
    for age, modeled in ((14, None), (40, True), (40, False)):
        refused = _refusal(lambda a=age, m=modeled: pay_state(a, bad, m))
        assert refused.code == "AMOUNT_INVALID"
    refused = _refusal(lambda: count_by_age([(2030, 40, bad, KNOWN)]))
    assert refused.code == "AMOUNT_INVALID"


@pytest.mark.parametrize("bad", [None, float("nan"), pd.NA])
def test_a_missing_weight_is_refused(bad):
    refused = _refusal(lambda: count_by_age([(2030, 40, bad, KNOWN)]))
    assert refused.code == "AMOUNT_INVALID"


@pytest.mark.parametrize(
    "bad",
    [True, 40.0, "40", None, float("nan"), pd.NA, np.timedelta64(40, "D")],
    ids=repr,
)
def test_only_whole_numbers_are_ages_and_years(bad):
    for call in (
        lambda: pay_state(bad, 5.0, True),
        lambda: count_by_age([(2030, bad, 1.0, KNOWN)]),
        lambda: count_by_age([(bad, 40, 1.0, KNOWN)]),
    ):
        assert _refusal(call).code == "ROW_INVALID"


def test_a_state_and_its_amount_have_to_agree():
    for state, amount in (
        ("known_zero", 0.0),
        (None, None),
        (PayState.KNOWN_ZERO, 5.0),
        (PayState.UNDER_15, 5.0),
        (PayState.KNOWN_AMOUNT, 0.0),
        (PayState.OUTSIDE_MODEL, 0.0),
    ):
        refused = _refusal(lambda s=state, a=amount: Pay(s, a))
        assert refused.code == "PAY_INVALID"
    refused = _refusal(lambda: Pay(PayState.KNOWN_AMOUNT, None))
    assert refused.code == "AMOUNT_INVALID"


def test_a_row_counts_only_at_an_age_that_fits_its_state():
    child = Pay(PayState.UNDER_15, 0.0)
    for age, pay in ((14, KNOWN), (15, child)):
        refused = _refusal(
            lambda a=age, p=pay: count_by_age([(2030, a, 1.0, p)])
        )
        assert refused.code == "AGE_AND_STATE_DIFFER"
    found = count_by_age([(2030, 15, 1.0, KNOWN), (2030, 14, 0.0, child)])
    assert [(c.age, c.people, c.weight) for c in found] == [
        (14, 1, 0.0),
        (15, 1, 1.0),
    ]


def test_rows_of_another_shape_are_refused_and_no_rows_give_no_counts():
    for row in ((2030, 40), None, (2030, 40, 1.0, 987654.0)):
        refused = _refusal(lambda r=row: count_by_age([r]))
        assert refused.code == "ROW_INVALID"
        assert "987654" not in str(refused)
    assert count_by_age([]) == ()


def test_narrow_numpy_numbers_add_up():
    rows = [(np.int16(2030), np.int8(40), np.float16(60_000), KNOWN)] * 3
    (count,) = count_by_age(rows)
    assert (count.year, count.age, count.people) == (2030, 40, 3)
    assert count.weight == 3 * 60_000.0
    assert type(count.year) is type(count.age) is int


def test_refusals_print_no_pay():
    for age, amount, modeled in (
        (14, 987654.0, None),
        (40, 987654.0, False),
        (40, -987654.0, True),
    ):
        refused = _refusal(
            lambda a=age, p=amount, m=modeled: pay_state(a, p, m)
        )
        assert "987654" not in str(refused)
