"""Yearly series, read from a file whose SHA-256 is known beforehand."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

__all__ = ["Series", "check_wage_base", "load_series"]

_FIELDS = {"name", "unit", "source", "retrieved", "values"}


@dataclass(frozen=True)
class Series:
    """Values by year, and the SHA-256 of the file they came from."""

    values: dict[int, float]
    sha256: str

    def __getitem__(self, year: int) -> float:
        if year not in self.values:
            raise KeyError(f"The series has no value for {year}.")
        return self.values[year]


def _object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("The series file repeats a key.")
    return fields


def _constant(text: str) -> None:
    raise ValueError(f"The series file holds {text}, which is no number.")


def load_series(
    path: str | Path, sha256: str, first_year: int, last_year: int
) -> Series:
    """Read a series that has one positive number for every year.

    The bytes are read once, and other bytes than those of ``sha256`` are
    refused before anything parses them.
    """
    if first_year > last_year:
        raise ValueError("The first year must not come after the last year.")
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError("The series file doesn't have the expected SHA-256.")
    try:
        page = json.loads(
            data,
            object_pairs_hook=_object,
            parse_constant=_constant,
            parse_int=float,
        )
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise ValueError("The series file isn't valid JSON.") from error
    if not isinstance(page, dict) or set(page) != _FIELDS:
        raise ValueError(
            "The series file must be an object with exactly the fields name, "
            "unit, source, retrieved and values."
        )
    values = page["values"]
    years = range(first_year, last_year + 1)
    if not isinstance(values, dict) or set(values) != set(map(str, years)):
        raise ValueError(
            f"The series must have every year from {first_year} to "
            f"{last_year} and no other."
        )
    for year, value in values.items():
        if not isinstance(value, float) or not 0 < value < math.inf:
            raise ValueError(f"The value for {year} isn't a positive number.")
    return Series({year: values[str(year)] for year in years}, sha256)


def check_wage_base(series: Series, other: Callable[[int], float]) -> None:
    """Refuse a wage base that differs from ``other`` in 1951 to 2006."""
    for year in range(1951, 2007):
        if series[year] != other(year):
            raise ValueError(f"The two wage bases differ in {year}.")
