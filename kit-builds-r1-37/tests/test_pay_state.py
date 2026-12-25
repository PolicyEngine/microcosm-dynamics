"""Known pay, true zeros and missing pay. Invented people."""

from __future__ import annotations

import random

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
