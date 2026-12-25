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
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from numbers import Integral, Real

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


@dataclass(frozen=True)
class Pay:
    """A state and its amount; ``outside_model`` has none."""

    state: PayState
    amount: float | None


@dataclass(frozen=True)
class PayCount:
    """People and weight of one year, age and state."""

    year: int
    age: int
    state: PayState
    people: int
    weight: float


def _missing(value: object) -> bool:
    # pd.NA has no truth value, so compare by type name and not by ==.
    return (
        value is None
        or type(value).__name__ in ("NAType", "NaTType")
        or (isinstance(value, Real) and math.isnan(value))
    )


def _whole(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, Integral) or value < 0:
        raise PayStateError("ROW_INVALID", f"{name} is {value!r}")
    return int(value)


def _amount(value: object, name: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, Real)
        or not math.isfinite(value)
        or value < 0
    ):
        raise PayStateError("AMOUNT_INVALID", f"{name} is {value!r}")
    return float(value)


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
            raise PayStateError("PAY_UNDER_15", f"pay of {value} at age {age}")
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
                f"pay of {value} for somebody whom no model describes",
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
    the result of :func:`pay_state`.
    """
    weights: dict[tuple[int, int, str], list[float]] = defaultdict(list)
    for year, age, weight, pay in rows:
        if not isinstance(pay, Pay):
            raise PayStateError("ROW_INVALID", f"{pay!r} isn't a Pay")
        key = (_whole(year, "year"), _whole(age, "age"), pay.state.value)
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
