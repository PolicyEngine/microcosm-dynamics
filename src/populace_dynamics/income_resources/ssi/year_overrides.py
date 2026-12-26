"""SSI amounts that know the year they are for.

``ssi0_overrides`` returns a plain dictionary, and a dollar amount in it does
not say which January it starts in. :func:`year_overrides` adds the year of
the projected parameters, so that the runner can refuse the amounts of
another year.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from functools import lru_cache
from pathlib import Path

from .parameters import ParameterError, ProjectedParameters, ssi0_overrides

INVENTORY_PATH = Path(__file__).with_name("inventory.json")


class YearOverrides(Mapping[str, int | float]):
    """Read-only parameter values for one calendar year.

    Wrapping these values again keeps their year, and another year refuses.
    Two of them are equal if both the year and the amounts are. A copy of
    another type, such as ``dict(values)``, loses the year: the runner
    refuses it after the last published year, but nothing here can tell
    which year it had.
    """

    __slots__ = ("_values", "_year")

    def __init__(self, year: int, values: Mapping[str, int | float]) -> None:
        if type(year) is not int or not 1000 <= year <= 9999:
            raise ParameterError(
                "INVALID_YEAR", "Supply a four-digit integer year"
            )
        if isinstance(values, YearOverrides) and values.year != year:
            raise ParameterError(
                "AMOUNTS_OF_ANOTHER_YEAR",
                f"Cannot use amounts for {values.year} in {year}",
            )
        self._year = year
        self._values = dict(values)

    @property
    def year(self) -> int:
        return self._year

    def __getitem__(self, name: str) -> int | float:
        return self._values[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, YearOverrides)
            and self.year == other.year
            and self._values == other._values
        )

    def __repr__(self) -> str:
        return f"YearOverrides({self._year}, {dict(self._values)!r})"


def year_overrides(parameters: ProjectedParameters) -> YearOverrides:
    """Return the seven values of ``ssi0_overrides`` with their year."""
    values = ssi0_overrides(parameters)
    return YearOverrides(parameters.year, values)


@lru_cache(maxsize=1)
def last_published_year() -> int:
    """The last year with a published benefit rate in the inventory."""
    rows = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    dates = next(
        row["values"]
        for row in rows["parameters"]
        if row["name"] == "gov.ssa.ssi.amount.individual"
    )
    return int(max(dates)[:4])
