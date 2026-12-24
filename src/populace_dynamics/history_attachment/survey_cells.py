"""Cells of survey people by sex, age band and income year.

The functions take the tables of the survey readers and never call a reader.
They print nothing. Counts go back to the caller, who has to hide small ones,
and no error message shows a person's data.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, fields

import numpy as np
import pandas as pd

from populace_dynamics.history_attachment.keys import whole_number
from populace_dynamics.history_attachment.series import Series

__all__ = [
    "Cell",
    "Cells",
    "Rows",
    "age_band",
    "birth_years",
    "drop_people",
    "usable_rows",
]


def age_band(age: int) -> int:
    """0 for ages 16 to 19, 1 for 20 to 24, and so on, with no top band."""
    age = whole_number(age, "age")
    if age < 16:
        raise ValueError("There is no age band under 16.")
    return (age - 15) // 5


def _column(table: pd.DataFrame, name: str) -> pd.Series:
    if name not in table:
        raise ValueError(f"The table has no column {name}.")
    return table[name]


def _whole_numbers(values: pd.Series, what: str) -> np.ndarray:
    if not pd.api.types.is_integer_dtype(values) or values.hasnans:
        raise ValueError(f"The {what} must be whole numbers.")
    return values.to_numpy(dtype=np.int64)


def _doubles(values: pd.Series, what: str) -> np.ndarray:
    """Return numbers as doubles, with a missing one as NaN."""
    kinds = pd.api.types
    if not kinds.is_numeric_dtype(values) or kinds.is_bool_dtype(values):
        raise ValueError(f"The {what} must be numbers.")
    return values.to_numpy(dtype=np.float64, na_value=np.nan)


def birth_years(demographic: pd.DataFrame) -> tuple[pd.Series, dict[str, int]]:
    """Birth year by person id, and counts of the people without one.

    It is ``period`` less ``age`` in the person's latest row with an age from
    1 to 120. A person with no such row, or with rows of different ages in
    that period, gets none ("Birth years"). The reader gives one row for a
    person and period, so a usable and an unusable age in the period that
    decides are an error.
    """
    age = _doubles(_column(demographic, "age"), "column age")
    usable = (age >= 1) & (age <= 120)
    if (age[usable] % 1 != 0).any():
        raise ValueError("The column age must hold whole years.")
    table = pd.DataFrame(
        {
            name: _whole_numbers(_column(demographic, name), f"column {name}")
            for name in ("person_id", "period")
        }
        | {"age": age, "usable": usable}
    )
    latest = table[table.usable].groupby("person_id").period.max()
    deciding = table[table.period == table.person_id.map(latest)]
    ages = deciding[deciding.usable].groupby("person_id").age
    one_age = ages.min() == ages.max()
    settled = one_age.index[one_age]
    if deciding[~deciding.usable].person_id.isin(settled).any():
        raise ValueError(
            "Someone has both a usable and an unusable age in the period that "
            "decides. The reader gives one row for a person and period."
        )
    births = (latest[settled] - ages.min()[settled]).astype(np.int64)
    counts = {
        "no usable age": int(table.person_id.nunique() - latest.size),
        "different ages": int((~one_age).sum()),
    }
    return births.rename("birth_year"), counts


@dataclass(frozen=True)
class Rows:
    """Survey rows as arrays, sorted by person id and then year.

    ``age`` is the age in ``year``, ``sex`` is 1 for male and 2 for female.
    """

    person: np.ndarray
    year: np.ndarray
    age: np.ndarray
    sex: np.ndarray
    amount: np.ndarray
    weight: np.ndarray

    def take(self, which: np.ndarray) -> Rows:
        """The rows at these places, in this order."""
        return Rows(*(getattr(self, f.name)[which] for f in fields(self)))


def usable_rows(
    earnings: pd.DataFrame, births: pd.Series, deaths: pd.DataFrame
) -> tuple[Rows, dict[str, int]]:
    """The rows that can enter a cell, and counts of those that left.

    A row leaves if its amount is missing or not finite, if its weight isn't
    finite and positive, or if its person has no birth year or no sex of male
    or female. Every row of a person with two rows for one year leaves too,
    judged on the table as given. A negative amount becomes zero ("PSID
    cells"). A row that leaves for two reasons counts under both.

    Rows of people under 16 stay, because the next year's cell can use them.
    """
    person = _whole_numbers(_column(earnings, "person_id"), "column person_id")
    year = _whole_numbers(_column(earnings, "period"), "column period")
    amount = _doubles(_column(earnings, "earnings"), "column earnings")
    weight = _doubles(_column(earnings, "weight"), "column weight")

    _whole_numbers(births, "birth years")
    _whole_numbers(births.index.to_series(), "birth years' person ids")
    if births.index.has_duplicates:
        raise ValueError("A person has more than one birth year.")
    sexes = pd.Series(
        _whole_numbers(_column(deaths, "sex_code"), "column sex_code"),
        index=_whole_numbers(_column(deaths, "person_id"), "column person_id"),
    )
    if sexes.index.has_duplicates:
        raise ValueError("A person has more than one row in the sex table.")
    birth = births.reindex(person).to_numpy(np.float64, na_value=np.nan)
    sex = sexes.reindex(person, fill_value=0).to_numpy()

    pairs = pd.DataFrame({"person": person, "year": year})
    reasons = {
        "no finite amount": ~np.isfinite(amount),
        "no finite positive weight": ~(np.isfinite(weight) & (weight > 0)),
        "no birth year": np.isnan(birth),
        "no sex": ~np.isin(sex, (1, 2)),
        "more than one row for the year": pairs.duplicated(
            keep=False
        ).to_numpy(),
    }
    leaves = np.logical_or.reduce(list(reasons.values()))
    counts = {reason: int(hit.sum()) for reason, hit in reasons.items()}
    counts["rows that left"] = int(leaves.sum())

    order = np.lexsort((year, person))
    order = order[~leaves[order]]
    rows = Rows(
        person=person[order],
        year=year[order],
        age=year[order] - birth[order].astype(np.int64),
        sex=sex[order],
        amount=np.where(amount[order] < 0, 0.0, amount[order]),
        weight=weight[order],
    )
    return rows, counts


def drop_people(rows: Rows, people: Iterable[int]) -> Rows:
    """The rows without those of ``people``, a frozen list of person ids."""
    ids = [whole_number(one, "person id") for one in people]
    return rows.take(~np.isin(rows.person, np.array(ids, dtype=np.int64)))


@dataclass(frozen=True)
class Cell:
    """The people of one cell, by rising id."""

    person: np.ndarray
    amount: np.ndarray
    weight: np.ndarray

    @property
    def zero_share(self) -> tuple[float, float]:
        """The weight without earnings and the whole, each rounded once."""
        if self.person.size == 0:
            raise ValueError("The cell holds nobody, so it has no share.")
        return (
            math.fsum(self.weight[self.amount == 0]),
            math.fsum(self.weight),
        )

    def earners(self) -> tuple[np.ndarray, np.ndarray]:
        """The amounts and the weights of the people with earnings."""
        earns = self.amount > 0
        return self.amount[earns], self.weight[earns]


class Cells:
    """Cells by sex, age band and year, made from usable rows."""

    def __init__(
        self, rows: Rows, wage_index: Series | Mapping[int, float]
    ) -> None:
        rows = rows.take(np.lexsort((rows.person, rows.year)))
        years, starts = np.unique(rows.year, return_index=True)
        ends = np.append(starts, rows.year.size)[1:]
        self._years = {
            int(year): rows.take(np.arange(start, end))
            for year, start, end in zip(years, starts, ends, strict=True)
        }
        self._nobody = rows.take(np.arange(0))
        self._wage_index = wage_index

    def _people(
        self, sex: int, year: int, odd_year: bool
    ) -> tuple[Rows, np.ndarray]:
        """The rows of one sex that serve ``year``, and their bands in it.

        The band is -1 for a person under 16.
        """
        if whole_number(sex, "sex") not in (1, 2):
            raise ValueError("The sex must be 1 for male or 2 for female.")
        year = whole_number(year, "year")
        if odd_year and (year < 1997 or year % 2 == 0):
            raise ValueError("The odd-year rule needs an odd year from 1997.")
        rows = self._years.get(year - odd_year, self._nobody)
        rows = rows.take(rows.sex == sex)
        age = rows.age + odd_year
        return rows, np.where(age < 16, -1, (age - 15) // 5)

    def _cell(self, sex: int, band: int, year: int, odd_year: bool) -> Cell:
        rows, bands = self._people(sex, year, odd_year)
        rows = rows.take(bands == whole_number(band, "band"))
        amount = rows.amount
        if odd_year:
            index = self._wage_index
            amount = amount * (index[year] / index[year - 1])
        return Cell(rows.person, amount, rows.weight)

    def cell(self, sex: int, band: int, year: int) -> Cell:
        """The people of this cell alone, which can be nobody."""
        return self._cell(sex, band, year, False)

    def odd_year_cell(self, sex: int, band: int, year: int) -> Cell:
        """H-D's cell for an odd year from 1997 ("Odd years from 1997").

        It takes the rows of the year before, by the people's age in ``year``,
        keeps their weights, and moves amounts with the wage index.
        """
        return self._cell(sex, band, year, True)

    def nearest(
        self,
        sex: int,
        band: int,
        year: int,
        needs_earner: bool = False,
        odd_year: bool = False,
    ) -> tuple[Cell, int] | None:
        """The nearest band's cell that holds someone, and that band.

        The younger band wins a tie ("Empty cells"). With ``needs_earner``, a
        cell without anybody with earnings counts as empty. ``None`` if no
        band of that sex and year qualifies.
        """
        band = whole_number(band, "band")
        rows, bands = self._people(sex, year, odd_year)
        if needs_earner:
            bands = bands[rows.amount > 0]
        held = np.unique(bands[bands >= 0]).tolist()
        if not held:
            return None
        used = min(held, key=lambda b: (abs(b - band), b))
        return self._cell(sex, used, year, odd_year), used
