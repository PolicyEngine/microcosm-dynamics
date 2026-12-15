"""Named limits the starting stock reports beside each inferred PIA.

Each limit is a function from plain values to a boolean, so a later job
can apply it to a column. Each flags a person whose inferred PIA rests
on an assumption the inference can't check. All arguments are checked
before evaluating a flag. Nonfinite floats raise ValueError. Top codes
must be integers and the remaining inputs must be real numbers.
"""

from __future__ import annotations

import math
import numbers

from populace_dynamics.starting_stock.claim_age import (
    TOP_CODE_BANDS,
    _top_code,
)

__all__ = [
    "has_two_reasons",
    "has_all_four_components",
    "is_top_coded",
    "needs_linked_pia",
]


def _number(label: str, value: object) -> numbers.Real:
    """A finite real number, refusing booleans and strings."""
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise TypeError(f"{label} must be a real number")
    if not isinstance(value, numbers.Rational) and not math.isfinite(value):
        raise ValueError(f"{label} must be finite")
    return value


def has_two_reasons(reason_1: float, reason_2: float) -> bool:
    """Two nonzero CPS reasons suggest dual entitlement but miss a single report."""
    first = _number("reason_1", reason_1)
    second = _number("reason_2", reason_2)
    return bool(first != 0 and second != 0)


def has_all_four_components(
    retirement: float,
    disability: float,
    survivors: float,
    dependents: float,
) -> bool:
    """Four positive amounts flag a split but cannot rule out real receipt."""
    amounts = (
        _number("retirement", retirement),
        _number("disability", disability),
        _number("survivors", survivors),
        _number("dependents", dependents),
    )
    return all(amount > 0 for amount in amounts)


def is_top_coded(age_top_code: int) -> bool:
    """Codes 80 and 85 identify a band without revealing the exact age."""
    return _top_code(age_top_code) in TOP_CODE_BANDS


def needs_linked_pia(survivors: float, dependents: float) -> bool:
    """A positive auxiliary amount flags a link without identifying the worker."""
    survivor = _number("survivors", survivors)
    dependent = _number("dependents", dependents)
    return bool(survivor > 0 or dependent > 0)
