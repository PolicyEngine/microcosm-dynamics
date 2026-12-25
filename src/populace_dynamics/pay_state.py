"""Say whether somebody's pay is known, a true zero, or missing.

An earnings model doesn't describe everybody. Without a mark, somebody whom
no model describes looks like somebody who earned nothing: the payroll is
too low and nobody can see by how many people.

:func:`pay_state` gives each person one of four states. The earnings laws
start at 15, so a child under 15 has a true zero. From 15 on, somebody
outside the model has no amount, whatever placeholder the run holds.
:func:`count_by_age` counts people and weight by year, age and state.
"""

from __future__ import annotations

import math
import operator
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from numbers import Integral, Real

import numpy as np

__all__ = [
    "FIRST_MODEL_AGE",
    "Pay",
    "PayCount",
    "PayState",
    "PayStateError",
    "count_by_age",
    "pay_state",
]

#: The age at which the earnings laws start.
FIRST_MODEL_AGE = 15


class PayStateError(ValueError):
    """A refusal of this module; ``code`` names the reason."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


class PayState(str, Enum):
    """What is known about one person's pay in one year."""

    KNOWN_AMOUNT = "known_amount"
    KNOWN_ZERO = "known_zero"
    UNDER_15 = "under_15"
    OUTSIDE_MODEL = "outside_model"


def _missing(value: object) -> bool:
    # pd.NA has no truth value, so compare by type name and not by ==.
    return (
        value is None
        or type(value).__name__ in ("NAType", "NaTType")
        or (isinstance(value, float | np.floating) and math.isnan(value))
    )


# Refusals name the field and the kind of value, not the value itself: it
# can be a person's pay or weight.
def _whole(value: object, name: str) -> int:
    # NumPy registers a length of time as an integer.
    if (
        isinstance(value, bool | np.timedelta64)
        or not isinstance(value, Integral)
        or value < 0
    ):
        raise PayStateError(
            "ROW_INVALID",
            f"{name} isn't a whole number of zero or more "
            f"(type {type(value).__name__})",
        )
    return operator.index(value)


def _amount(value: object, name: str) -> float:
    number = None
    if isinstance(value, Real) and not isinstance(
        value, bool | np.timedelta64
    ):
        try:
            number = float(value)
        except OverflowError:
            pass
    if number is None or not math.isfinite(number) or number < 0:
        raise PayStateError(
            "AMOUNT_INVALID",
            f"{name} isn't a finite number of zero or more "
            f"(type {type(value).__name__})",
        )
    return number


@dataclass(frozen=True)
class Pay:
    """A state and its amount; ``outside_model`` has none."""

    state: PayState
    amount: float | None

    def __post_init__(self) -> None:
        if not isinstance(self.state, PayState):
            raise PayStateError("PAY_INVALID", "a Pay has no PayState")
        if self.state is PayState.OUTSIDE_MODEL:
            agrees = self.amount is None
        else:
            amount = _amount(self.amount, "pay")
            object.__setattr__(self, "amount", amount)
            agrees = (amount > 0) is (self.state is PayState.KNOWN_AMOUNT)
        if not agrees:
            raise PayStateError(
                "PAY_INVALID", f"{self.state.value} doesn't fit the amount"
            )


@dataclass(frozen=True)
class PayCount:
    """People and weight of one year, age and state."""

    year: int
    age: int
    state: PayState
    people: int
    weight: float


def pay_state(
    age: int, amount: float | None, in_earnings_model: bool | None
) -> Pay:
    """The state of one person's pay in one year.

    ``in_earnings_model`` says whether an earnings model describes this
    person in this year. From 15 on it has to be stated. A zero beside
    ``False`` is a placeholder and becomes missing. A positive amount beside
    ``False`` has two readings, so it is refused.
    """
    age = _whole(age, "age")
    value = None if _missing(amount) else _amount(amount, "pay")
    if age < FIRST_MODEL_AGE:
        if value:
            raise PayStateError("PAY_UNDER_15", f"pay at age {age}")
        return Pay(PayState.UNDER_15, 0.0)
    if _missing(in_earnings_model):
        raise PayStateError(
            "EARNINGS_MODEL_UNSTATED",
            f"nobody says whether a model describes this person of {age}",
        )
    # numpy's bool isn't a bool, but it equals one.
    if type(in_earnings_model).__name__ not in ("bool", "bool_"):
        raise PayStateError(
            "EARNINGS_MODEL_UNSTATED",
            f"in_earnings_model is {in_earnings_model!r}, not True or False",
        )
    if not in_earnings_model:
        if value:
            raise PayStateError(
                "PAY_OUTSIDE_MODEL",
                "pay for somebody whom no model describes",
            )
        return Pay(PayState.OUTSIDE_MODEL, None)
    if value is None:
        raise PayStateError(
            "AMOUNT_MISSING", "the model describes this person without pay"
        )
    if value == 0:
        return Pay(PayState.KNOWN_ZERO, 0.0)
    return Pay(PayState.KNOWN_AMOUNT, value)


def count_by_age(
    rows: Iterable[tuple[int, int, float, Pay]],
) -> tuple[PayCount, ...]:
    """People and weight by year, age and state, in that order.

    Each row is one person in one year: the year, the age, the weight and
    the result of :func:`pay_state` for that age. The rows name nobody, so
    a person who stands twice in a year counts twice.
    """
    weights: dict[tuple[int, int, str], list[float]] = defaultdict(list)
    for row in rows:
        try:
            year, age, weight, pay = row
        except (TypeError, ValueError):
            raise PayStateError(
                "ROW_INVALID", "a row needs a year, an age, a weight and a Pay"
            ) from None
        if not isinstance(pay, Pay):
            raise PayStateError(
                "ROW_INVALID", f"{type(pay).__name__} isn't a Pay"
            )
        year, age = _whole(year, "year"), _whole(age, "age")
        if (age < FIRST_MODEL_AGE) is not (pay.state is PayState.UNDER_15):
            raise PayStateError(
                "AGE_AND_STATE_DIFFER", f"{pay.state.value} at age {age}"
            )
        key = (year, age, pay.state.value)
        weights[key].append(_amount(weight, "weight"))
    return tuple(
        PayCount(
            year=year,
            age=age,
            state=PayState(state),
            people=len(found),
            weight=math.fsum(found),
        )
        for (year, age, state), found in sorted(weights.items())
    )
