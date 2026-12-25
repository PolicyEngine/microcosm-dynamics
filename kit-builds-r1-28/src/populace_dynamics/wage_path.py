"""Put pay from an earnings law on the run's own wage index, once.

An earnings law draws pay in the dollars of its own wage path. A run counts
payroll, the taxable maximum and average indexed earnings on the wage index
of its baseline. Where the two paths differ, somebody whom the law pays the
average wage would no longer earn the average wage of the run.

:func:`on_baseline` moves one amount from the law's path to the baseline's.
The reading behind it is ours: an average worker's pay grows with the
average wage, by the definition of the index, so pay keeps its ratio to the
index. The laws keep their own path on purpose
(``engine/forward_earnings.py``, ``ProjectedWageIndex``), so the change
happens at one place: where pay leaves the law, and before the taxable
maximum, the payroll and the average indexed earnings. :func:`up_to_maximum`
takes only a :class:`Rescaled`, which keeps that order.

Both indexes are arguments, because ``engine/`` and ``ss/`` may not import
``baselines/``.
"""

from __future__ import annotations

import math
import operator
from collections.abc import Mapping
from dataclasses import dataclass
from numbers import Integral, Real

import numpy as np

__all__ = ["WagePathError", "Rescaled", "on_baseline", "up_to_maximum"]


class WagePathError(ValueError):
    """A refusal of this module; ``code`` names the reason."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


# Refusals name the field and the kind of value, not the amount: it's a
# person's pay.
def _year(value: object, name: str) -> int:
    # NumPy registers a length of time as an integer.
    if isinstance(value, bool | np.timedelta64) or not isinstance(
        value, Integral
    ):
        raise WagePathError("YEAR_INVALID", f"{name} is {value!r}")
    return operator.index(value)


def _finite(value: object) -> float | None:
    """``value`` as a finite float, or ``None`` if it isn't one."""
    if isinstance(value, bool | np.timedelta64) or not isinstance(value, Real):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _amount(value: object, name: str) -> float:
    number = _finite(value)
    if number is None or number < 0:
        raise WagePathError(
            "AMOUNT_INVALID",
            f"{name} isn't a finite number of zero or more "
            f"(type {type(value).__name__})",
        )
    return number


def _index(index: Mapping[int, float], year: int, name: str) -> float:
    try:
        there = year in index
    except TypeError:
        there = False
    if not there:
        raise WagePathError("WAGE_INDEX_MISSING", f"{name} has no {year}")
    value = index[year]
    number = _finite(value)
    if number is None or number <= 0:
        raise WagePathError(
            "WAGE_INDEX_NOT_POSITIVE", f"{name} has {value!r} in {year}"
        )
    return number


@dataclass(frozen=True)
class Rescaled:
    """Pay on the baseline's index, and the factor that put it there.

    It isn't a number on purpose: :func:`on_baseline` refuses it, so a
    result can't be rescaled again by mistake. Its bare ``pay`` could be.
    """

    pay: float
    factor: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "pay", _amount(self.pay, "rescaled pay"))
        factor = _finite(self.factor)
        if factor is None or factor <= 0:
            raise WagePathError(
                "FACTOR_INVALID", f"the factor is {self.factor!r}"
            )
        object.__setattr__(self, "factor", factor)


def on_baseline(
    pay: float,
    year: int,
    *,
    drawn_year: int,
    law_index: Mapping[int, float],
    baseline_index: Mapping[int, float],
) -> Rescaled:
    """Pay of ``year`` on the baseline's wage index.

    ``drawn_year`` is the year for which the law drew the amount. An odd
    year that repeats the pay of the year before was drawn for that year
    before. The factor is ``baseline_index[year] / law_index[drawn_year]``.
    """
    if isinstance(pay, Rescaled):
        raise WagePathError(
            "ALREADY_RESCALED", "this pay is on the baseline's index already"
        )
    amount = _amount(pay, "pay")
    year = _year(year, "year")
    drawn_year = _year(drawn_year, "drawn_year")
    if drawn_year > year:
        raise WagePathError(
            "DRAWN_YEAR_LATER",
            f"pay of {year} can't have been drawn for {drawn_year}",
        )
    factor = _index(baseline_index, year, "the baseline's index") / _index(
        law_index, drawn_year, "the law's index"
    )
    return Rescaled(pay=amount * factor, factor=factor)


def up_to_maximum(rescaled: Rescaled, maximum: float) -> float:
    """Pay up to the year's taxable maximum, after the rescaling only."""
    if not isinstance(rescaled, Rescaled):
        raise WagePathError(
            "NOT_RESCALED",
            "the taxable maximum comes after on_baseline, not before",
        )
    return min(rescaled.pay, _amount(maximum, "maximum"))
