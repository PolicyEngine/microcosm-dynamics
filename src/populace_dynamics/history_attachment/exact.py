"""Sums rounded once, and exact mid-ranks and step functions.

The H1 registration ("Exact arithmetic") sums weights with a correctly rounded
sum. It then treats each sum and weight as the exact fraction that its stored
value stands for.
"""

from __future__ import annotations

import math
from bisect import bisect_left
from dataclasses import dataclass
from fractions import Fraction
from itertools import accumulate

import numpy as np

__all__ = [
    "MidRank",
    "StepFunction",
    "mid_ranks",
    "running_sums",
    "tied_mid_ranks",
]


@dataclass(frozen=True)
class MidRank:
    """A mid-rank as three doubles, each a sum rounded once."""

    ahead: float
    own: float
    total: float

    def __post_init__(self) -> None:
        sums = (self.ahead, self.own, self.total)
        if not all(map(math.isfinite, sums)) or not (
            self.ahead >= 0 and self.own > 0 and self.total > 0
        ):
            raise ValueError(
                "A mid-rank needs finite sums, with its own weight and the "
                "total above zero."
            )

    @property
    def value(self) -> Fraction:
        """The exact fraction ``(ahead + own / 2) / total``."""
        return (Fraction(self.ahead) + Fraction(self.own) / 2) / Fraction(
            self.total
        )


def _finite_doubles(values, what: str) -> np.ndarray:
    """Return one-dimensional finite numbers as doubles, none of them changed.

    A Boolean, or a whole number that a double can't hold, is an error.
    """
    given = np.asarray(values)
    if (
        given.ndim != 1
        or given.dtype.kind not in "iuf"
        or given.dtype.itemsize > 8
    ):
        raise ValueError(f"The {what} must be one list of numbers.")
    if given.size == 0:
        raise ValueError(f"The {what} must not be empty.")
    if not hasattr(values, "dtype"):
        # A list can mix kinds of number, and numpy would change them unseen.
        for one in map(np.asarray, values):
            if one.dtype.kind == "b":
                raise ValueError(f"The {what} must not hold a Boolean.")
            if one.dtype.kind in "iu" and int(one) != int(float(one)):
                raise ValueError(f"A double can't hold one of the {what}.")
    doubles = given.astype(np.float64)
    if not np.isfinite(doubles).all():
        raise ValueError(f"The {what} must be finite.")
    if given.dtype.kind in "iu":
        large = np.abs(doubles) >= 2.0**53
        if given[large].tolist() != [int(x) for x in doubles[large]]:
            raise ValueError(f"A double can't hold one of the {what}.")
    return doubles


def _positive_weights(weights) -> np.ndarray:
    doubles = _finite_doubles(weights, "weights")
    if not (doubles > 0).all():
        raise ValueError("The weights must be positive.")
    return doubles


def running_sums(weights) -> np.ndarray:
    """The correctly rounded sum of the weights up to and including each.

    Every weight is a whole number times one shared power of two, so Python's
    whole numbers add them without rounding. Each division rounds once.
    """
    weights = _positive_weights(weights)
    fractions, exponents = np.frexp(weights)
    wholes = (fractions * 2.0**53).astype(np.int64)
    exponents = exponents.astype(np.int64) - 53
    lowest = min(int(exponents.min()), 0)
    unit = 1 << -lowest
    exact = accumulate(
        whole << shift
        for whole, shift in zip(
            wholes.tolist(), (exponents - lowest).tolist(), strict=True
        )
    )
    try:
        return np.array([total / unit for total in exact])
    except OverflowError:
        raise OverflowError(
            "The sum of the weights is too large for a double."
        ) from None


def mid_ranks(weights) -> tuple[np.ndarray, np.ndarray, float]:
    """``ahead``, ``own`` and ``total`` for people in a fixed order.

    ``ahead`` sums the weights of the people before each person. It and
    ``total`` are each rounded once ("Mid-ranks").
    """
    own = _positive_weights(weights)
    sums = running_sums(own)
    return np.append(0.0, sums[:-1]), own, float(sums[-1])


def _by_amount(amounts, weights) -> tuple[np.ndarray, ...]:
    """Distinct amounts, each input's group, group sizes, sums, order."""
    amounts = _finite_doubles(amounts, "amounts")
    weights = _positive_weights(weights)
    if amounts.size != weights.size:
        raise ValueError("Every amount needs one weight.")
    distinct, group, sizes = np.unique(
        amounts, return_inverse=True, return_counts=True
    )
    ordered = weights[np.argsort(group, kind="stable")]
    ends = np.cumsum(sizes)
    return distinct, group, ends, ordered, running_sums(ordered)[ends - 1]


def tied_mid_ranks(amounts, weights) -> tuple[np.ndarray, np.ndarray, float]:
    """``ahead``, ``own`` and ``total`` when equal amounts share a rank.

    ``ahead`` is the weight below the person's amount and ``own`` the joint
    weight at that amount. Each sum is rounded once.
    """
    _, group, ends, ordered, sums = _by_amount(amounts, weights)
    ahead = np.append(0.0, sums[:-1])
    starts = np.append(0, ends[:-1])
    joint = ordered[starts]
    for i in np.flatnonzero(ends - starts > 1):
        joint[i] = math.fsum(ordered[starts[i] : ends[i]])
    return ahead[group], joint[group], float(sums[-1])


class StepFunction:
    """A weighted distribution function without interpolation.

    ``amounts`` holds the distinct amounts in rising order, and ``sums`` the
    weight up to and including each, rounded once.
    """

    def __init__(self, amounts, weights) -> None:
        self.amounts, _, _, _, self.sums = _by_amount(amounts, weights)

    def smallest_at_least(self, p: Fraction) -> float:
        """``Q(p) = min{x : F(x) >= p}``, compared as exact fractions."""
        if not isinstance(p, Fraction) or not 0 < p <= 1:
            raise ValueError("The point must be a Fraction above 0, up to 1.")
        needed = p * Fraction(float(self.sums[-1]))
        place = bisect_left(self.sums, needed, key=lambda s: Fraction(s))
        return float(self.amounts[place])
