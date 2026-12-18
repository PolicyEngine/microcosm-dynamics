"""Named limits the starting stock reports beside each inferred PIA.

Each limit is a function from plain values to a boolean, so a later job
can apply it to a column. Each flags a person whose inferred PIA rests
on an assumption the inference can't check. All arguments are checked
before evaluating a flag. Nonfinite floats raise ValueError. Top codes
must be integers. Nonfinite decimals raise TypeError. Other inputs
follow the package's numeric contract.
"""

from __future__ import annotations

from populace_dynamics.starting_stock._numbers import Number, real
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


def has_two_reasons(reason_1: Number, reason_2: Number) -> bool:
    """Two nonzero CPS reasons suggest dual entitlement but miss a single report."""
    first = real("reason_1", reason_1)
    second = real("reason_2", reason_2)
    return bool(first != 0 and second != 0)


def has_all_four_components(
    retirement: Number,
    disability: Number,
    survivors: Number,
    dependents: Number,
) -> bool:
    """Four positive amounts flag a split but cannot rule out real receipt."""
    amounts = (
        real("retirement", retirement),
        real("disability", disability),
        real("survivors", survivors),
        real("dependents", dependents),
    )
    return all(amount > 0 for amount in amounts)


def is_top_coded(age_top_code: int) -> bool:
    """Codes 80 and 85 identify a band without revealing the exact age."""
    return _top_code(age_top_code) in TOP_CODE_BANDS


def needs_linked_pia(survivors: Number, dependents: Number) -> bool:
    """A positive auxiliary amount flags a link without identifying the worker."""
    survivor = real("survivors", survivors)
    dependent = real("dependents", dependents)
    return bool(survivor > 0 or dependent > 0)
