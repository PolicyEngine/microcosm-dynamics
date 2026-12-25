"""Convert numeric inputs before comparisons, hashing or arithmetic."""

from __future__ import annotations

import math
import operator
from decimal import Decimal
from fractions import Fraction
from numbers import Integral, Rational
from typing import Literal, cast

Number = int | float | Decimal | Fraction


def ingest(
    label: str,
    value: object,
    kind: Literal["number", "integer", "flag", "real", "months"] = "number",
) -> Number:
    """Return a built-in scalar, a plain Fraction, or a finite Decimal.

    Integer fields never truncate. Integers are non-boolean ints or
    other numbers.Integral values accepted by operator.index. NumPy
    durations register as Integral but fail that check. A flag accepts
    only a Python bool.
    A float must already be a Python float or subclass. In particular,
    widening a float32 here would change its shortest decimal.
    """
    if kind == "flag":
        if type(value) is bool:
            return value
        expected = "a bool"
    elif type(value) is int or (
        not isinstance(value, bool) and isinstance(value, Integral)
    ):
        return operator.index(value)
    elif kind in {"integer", "months"}:
        # The claiming oracle called int() on age in months. Preserve
        # its NaN and infinity exceptions without truncating finite ages.
        if kind == "months":
            if isinstance(value, float) and not math.isfinite(float(value)):
                return int(float(value))
            if isinstance(value, Decimal) and not value.is_finite():
                return int(Decimal(value))
        expected = "an integer"
    elif isinstance(value, float):
        result = float(value)
        if not math.isfinite(result):
            raise ValueError(f"{label} must be finite")
        return result
    elif not isinstance(value, bool) and isinstance(value, Rational):
        # Fraction(x) alone can retain fixed-width fields even when
        # x is already a Fraction. Convert both before any operation.
        return Fraction(
            operator.index(value.numerator), operator.index(value.denominator)
        )
    elif isinstance(value, Decimal):
        decimal = Decimal(value)
        if not decimal.is_finite():
            # Shares and limits previously rejected every Decimal as a
            # type error. Only finite ones are newly accepted there.
            error = TypeError if kind == "real" else ValueError
            raise error(f"{label} must be finite")
        return decimal
    else:
        expected = "a real number"
    raise TypeError(f"{label} must be {expected}, got {type(value).__name__}")


def integer(label: str, value: object) -> int:
    return cast(int, ingest(label, value, "integer"))


def real(label: str, value: object) -> Number:
    """A weight or limit input, preserving its Decimal error class."""
    return ingest(label, value, "real")
