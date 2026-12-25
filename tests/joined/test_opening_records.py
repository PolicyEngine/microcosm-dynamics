"""Going back from the file's amounts of 2024 to the workers' records."""

from fractions import Fraction

import pytest

from populace_dynamics.joined.opening_records import (
    average_pay_behind,
    eligibility_amount,
    raised,
)
from populace_dynamics.track_b.recompute import exact_pia


@pytest.mark.parametrize(
    ("full", "percents", "before"),
    [
        (800.00, [20], "666.7"),
        (800.96, [20], "667.4"),
        (1667.00, [2, 2], "1602.4"),
        (1667.00, [2, 2, 2], "1571"),
    ],
)
def test_the_largest_amount_that_fits(full, percents, before):
    first = 2024 - len(percents)
    increases = dict(zip(range(first, 2024), percents, strict=True))
    increases[2024] = 5  # Paid from December 2024 on, so not in the file.
    found = eligibility_amount(full, first, increases)
    assert found == Fraction(before)
    assert raised(found, percents) <= Fraction(repr(full))
    assert raised(found + Fraction(1, 10), percents) > Fraction(repr(full))


@pytest.mark.parametrize(
    ("amount", "pay"),
    [
        ("900", 1000),
        ("996", 1300),
        ("996.1", 1301),
        ("2500", 6000),
        ("2500.1", 6001),
        ("0.1", 1),
    ],
)
def test_average_pay_behind_an_amount(amount, pay):
    amount, bends = Fraction(amount), (1000, 6000)
    assert average_pay_behind(amount, bends) == pay
    assert exact_pia(pay - 1, bends) < amount <= exact_pia(pay, bends)
