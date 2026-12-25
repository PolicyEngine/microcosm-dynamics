"""Public yearly figures for the projection from 2024 to 2027.

:class:`YearlyTables` holds the national average wage index, the taxable
maximum, the benefit increases and the chance of death. Beside each figure
stand its source, its table or file, and whether it is actual, announced,
estimated or projected. A figure that isn't held is never replaced by another
one: asking for it raises :class:`MissingFigureError`.

**Sources.** The 2026 Trustees Report's intermediate assumptions, through
``populace_dynamics.data.tr2026``, give everything but the taxable maximum.
The maximums to 2026 are the ones Social Security announced, as listed in
policyengine-us and read by ``populace_dynamics.ss.params``. ``published``
refuses a list with other amounts for 2024 to 2027.
``SSAParameters.wage_base_for`` would repeat the last one; this module looks
up the year itself.

**Announced since the report.** The wage index of 2025, the increase of
December 2026 and the taxable maximum of 2027 are those that Social Security
announced in October 2026, from :mod:`populace_dynamics.from_2024.announced`.
The wage indexes of 2026 and 2027 keep the report's growth, on the announced
level.

**Which death table.** The report's death probabilities by calendar year,
single year of age and sex, because they rest on the same assumptions as its
wage index and increases. (The repository also has the Congressional Budget
Office's, in ``populace_dynamics.data.cbo2026``.) All are marked projected,
since the report's projection of them starts in 2024. But its overall death
rates of 2024 are preliminary and those of 2025 provisional, so the tables of
these two years probably rest partly on counted deaths.

**Whom it covers.** To our knowledge, the Social Security area population:
everybody in the United States, people in institutions included, and also
residents of the territories and some citizens and insured people abroad.
The captured files don't say so; the life tables among them are headed only
"United States". If that's right, the chances are probably too high for a
population without institutions.

**Age.** A model age is the age reached by 31 December. See
:func:`chance_of_death` for what that means for the published probabilities.
"""

from __future__ import annotations

import json
import math
import operator
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, fields
from functools import cached_property
from types import MappingProxyType
from typing import Protocol

import numpy as np

from populace_dynamics.data import tr2026
from populace_dynamics.data.life_table import period_life_table
from populace_dynamics.from_2024.announced import (
    ANNOUNCED,
    Amount,
    with_announced,
)

__all__ = [
    "DeathTable",
    "FIRST_YEAR",
    "Figure",
    "LAST_AGE",
    "LAST_YEAR",
    "MissingFigureError",
    "SERIES",
    "SEXES",
    "STANDINGS",
    "YearlyTables",
    "chance_of_death",
]

FIRST_YEAR, LAST_YEAR = 2024, 2027
SEXES = ("female", "male")
#: The Trustees Report gives death probabilities at exact ages 0 to 119.
LAST_AGE = 119
SERIES = ("wage_index", "taxable_maximum", "increase", "death_rate")
STANDINGS = ("actual", "announced", "estimated", "projected", "invented")

#: The maximums that Social Security announced for these years, in dollars. An
#: entry for a later year in policyengine-us can be a forecast.
_ANNOUNCED_MAXIMUMS = {
    2024: 168_600.0,
    2025: 176_100.0,
    2026: 184_500.0,
    2027: ANNOUNCED["taxable_maximum", 2027].value,
}
_TRUSTEES = "2026 Trustees Report, intermediate assumptions"
#: How ``tr2026`` ends the name of each source, and what that means here.
_STANDING = {
    "historical": "actual",
    "actual": "actual",
    "estimated": "estimated",
    "projected": "projected",
    "alt2": "projected",
}


class MissingFigureError(LookupError):
    """A yearly figure that the tables don't hold."""


class _HasWageBase(Protocol):
    wage_base: Mapping[int, float]
    pe_us_revision: str


def chance_of_death(
    probability: Sequence[float] | np.ndarray, *, f0: float
) -> np.ndarray:
    """The chance that somebody alive on 31 December dies in the next year.

    ``probability[x]`` is a life table's chance of dying within a year for
    somebody whose age is exactly ``x``. The people whose age on 31 December
    is ``x`` had that birthday at some time in the year, so they are half a
    year older on average, and at most ages their chance is higher. In the
    life table of the year in which they may die, ``L[x]`` people are of age
    ``x`` at any moment, and a year later ``L[x + 1]`` of them are left. So
    the chance is ``1 - L[x + 1] / L[x]``, with ``L`` the person-years lived
    at each age.

    By hand, for a man of 60 at the end of 2024 and the table of 2025, in
    which the probabilities at 60 and 61 are 0.010771 and 0.011789. Of
    100,000 at exact age 60, 98,922.9 reach 61. Deaths are spread evenly over
    a year of age, so ``L[60]`` is 100,000 - 1,077.1 / 2 = 99,461.45 and
    ``L[61]`` is 98,922.9 * (1 - 0.011789 / 2) = 98,339.80. The chance is
    1 - 98,339.80 / 99,461.45 = 0.011277, or 4.7 percent more than 0.010771.

    *The last ages.* The probability at the last age holds at every later
    one, as in :mod:`populace_dynamics.data.life_table`. So the chance at the
    last age equals its probability, and the age before it is followed by the
    person-years of a single year of age, not of all later ages together.

    *Age 0.* The same rule, with ``f0``, the average part of the year not
    lived by those who die at age 0. Most of them die soon after birth, and
    the children alive on 31 December are mostly past that. For a boy of age 0
    at the end of 2024 the chance is 0.000977, against 0.005811 at birth.
    Deaths between a birth and 31 December of the same year aren't in it.

    An age that the table lets nobody reach has chance one.
    """
    q = np.asarray(probability, dtype=np.float64)
    # Two more ages: one that repeats the last probability, and a last one
    # that closes the table and isn't used.
    held = np.concatenate((q, q[-1:], [1.0]))
    lived = period_life_table(held, f0=f0).Lx[: q.size + 1]
    now, next_year = lived[:-1], lived[1:]
    left = np.divide(next_year, now, out=np.zeros(q.size), where=now > 0)
    # Rounding can put a chance of zero a hair below it.
    return np.clip(1.0 - left, 0.0, 1.0)


def _check_standing(standing: str) -> None:
    if standing not in STANDINGS:
        raise ValueError(f"standing must be one of {STANDINGS}: {standing!r}")


@dataclass(frozen=True)
class Figure:
    """One yearly figure and where it comes from."""

    value: float
    source: str
    #: The table or file, and the place in it.
    place: str
    standing: str

    def __post_init__(self) -> None:
        _check_standing(self.standing)
        value = float(self.value)
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"a yearly figure must be >= 0: {self.value!r}")
        object.__setattr__(self, "value", value)


@dataclass(frozen=True, eq=False)
class DeathTable:
    """One year's and one sex's death probabilities at exact ages.

    ``probability`` holds ages 0 to :data:`LAST_AGE`; ``NaN`` marks an age
    without a figure, and a shorter sequence lacks the ages after its end.
    ``f0`` is the separation factor of :func:`chance_of_death`.
    """

    probability: tuple[float, ...]
    f0: float
    source: str
    place: str
    standing: str

    def __post_init__(self) -> None:
        _check_standing(self.standing)
        q = np.asarray(self.probability, dtype=np.float64)
        if q.ndim != 1 or q.size > LAST_AGE + 1:
            raise ValueError(f"probabilities are for ages 0 to {LAST_AGE}")
        if ((q < 0) | (q > 1)).any():
            raise ValueError("a death probability must lie in [0, 1]")
        if not 0 <= self.f0 <= 1:
            raise ValueError("f0 must lie in [0, 1]")
        q = np.append(q, np.full(LAST_AGE + 1 - q.size, np.nan))
        object.__setattr__(self, "probability", tuple(q.tolist()))

    @property
    def first_missing_age(self) -> int | None:
        """The lowest age without a probability."""
        missing = np.flatnonzero(np.isnan(self.probability))
        return int(missing[0]) if missing.size else None

    @cached_property
    def chance(self) -> np.ndarray:
        """:func:`chance_of_death` at ages 0 to :data:`LAST_AGE`."""
        chance = chance_of_death(self.probability, f0=self.f0)
        # Unlike an array's own memory, bytes can't be made writable again.
        return np.frombuffer(chance.tobytes(), dtype=np.float64)

    def __reduce__(self) -> tuple[type, tuple[object, ...]]:
        """Pickle and copy the figures alone.

        A copy of ``chance`` could be changed, so each works out its own.
        """
        return type(self), tuple(getattr(self, f.name) for f in fields(self))


def _origin(
    series: str, year: int, sex: str | None = None
) -> tuple[str, str, str]:
    """Source, place and standing of a figure in the Trustees Report."""
    cell = tr2026.value_provenance(series, year, sex=sex)
    return (
        _TRUSTEES,
        f"{cell.source_file}: {cell.locator}",
        _STANDING[cell.source.rsplit("_", 1)[1]],
    )


def _figures(
    name: str, report: Mapping[int, Amount], years: Iterable[int]
) -> dict[int, Figure]:
    """The series for ``years``, with what was announced since the report."""
    amounts = with_announced(name, report, years)
    return {year: Figure(*amount) for year, amount in amounts.items()}


def _maximums(parameters: _HasWageBase) -> dict[int, Figure]:
    """The announced maximums: to 2026 those that ``parameters`` hold.

    That of 2027 comes from the notice, whether they hold it or not.
    """
    held = {}
    for year, announced in _ANNOUNCED_MAXIMUMS.items():
        if year in parameters.wage_base:
            maximum = parameters.wage_base[year]
            if maximum != announced:
                raise ValueError(
                    f"the taxable maximum of {year} is {maximum!r} here, "
                    f"but Social Security announced {announced!r}"
                )
            held[year] = Amount(
                maximum,
                "Social Security's contribution and benefit base, "
                "https://www.ssa.gov/OACT/COLA/cbb.html",
                "policyengine-us, gov/ssa/social_security/wage_base.yaml "
                f"at {parameters.pe_us_revision}: {year}",
                "actual",
            )
    return _figures("taxable_maximum", held, sorted({*held, LAST_YEAR}))


def _separation_factors() -> dict[tuple[int, str], float]:
    """``f0`` by year and sex, which the report doesn't print.

    The captured file derives it from the printed life tables, as
    ``(l(0) - L(0)) / (l(0) * q(0))``.
    """
    tr2026.verify_files()
    path = tr2026.DATA_DIR / "tr2026_death_probabilities.json"
    by_sex = json.loads(path.read_text(encoding="utf-8"))["sexes"]
    return {
        (int(year), sex): row[0]
        for sex in SEXES
        for year, row in by_sex[sex]["check_inputs_f0_e0_e65"].items()
    }


@dataclass(frozen=True, eq=False)
class YearlyTables:
    """The yearly figures of one projection; nothing in it can change.

    Make one with :meth:`published` or :meth:`invented`. An increase stands
    under the year of the December from which it counts, and is first paid
    in the January after.
    """

    wage_indexes: Mapping[int, Figure] = field(default_factory=dict)
    taxable_maximums: Mapping[int, Figure] = field(default_factory=dict)
    increases: Mapping[int, Figure] = field(default_factory=dict)
    death_tables: Mapping[tuple[int, str], DeathTable] = field(
        default_factory=dict
    )

    def __post_init__(self) -> None:
        for name in (
            "wage_indexes",
            "taxable_maximums",
            "increases",
            "death_tables",
        ):
            copied = MappingProxyType(dict(getattr(self, name)))
            object.__setattr__(self, name, copied)
        unknown = {sex for _, sex in self.death_tables} - set(SEXES)
        if unknown:
            raise ValueError(f"unknown sexes {unknown}; expected {SEXES}")

    def __reduce__(self) -> tuple[type, tuple[dict, ...]]:
        """Pickle and copy plain mappings; the read-only ones refuse it."""
        return type(self), tuple(
            dict(getattr(self, f.name)) for f in fields(self)
        )

    @classmethod
    def published(cls, parameters: _HasWageBase) -> YearlyTables:
        """The public figures for 2024 to 2027.

        ``parameters`` comes from
        ``populace_dynamics.ss.params.load_ssa_parameters`` and gives the
        taxable maximums to 2026: one that it lacks is missing here too, and
        one that isn't the announced amount raises ``ValueError``. So does
        another maximum for 2027, for which it can list a forecast. The
        increases are those of December 2023 to 2026, which the payments of
        2024 to 2027 are the first to have.
        """
        f0 = _separation_factors()
        return cls(
            wage_indexes=_figures(
                "wage_index",
                {
                    entry.year: Amount(
                        entry.amount, *_origin("awi", entry.year)
                    )
                    for entry in tr2026.awi(FIRST_YEAR, LAST_YEAR)
                },
                range(FIRST_YEAR, LAST_YEAR + 1),
            ),
            taxable_maximums=_maximums(parameters),
            increases=_figures(
                "increase",
                {
                    entry.determination_year: Amount(
                        entry.percent,
                        *_origin("cola", entry.determination_year),
                    )
                    for entry in tr2026.cola_path(
                        FIRST_YEAR - 1, LAST_YEAR - 1
                    )
                },
                range(FIRST_YEAR - 1, LAST_YEAR),
            ),
            death_tables={
                (year, sex): DeathTable(
                    tr2026.death_probability(year, sex),
                    f0[year, sex],
                    *_origin("death_probability", year, sex),
                )
                for year in range(FIRST_YEAR, LAST_YEAR + 1)
                for sex in SEXES
            },
        )

    @classmethod
    def invented(
        cls,
        *,
        wage_index: Mapping[int, float] | None = None,
        taxable_maximum: Mapping[int, float] | None = None,
        increase: Mapping[int, float] | None = None,
        death_probability: (
            Mapping[tuple[int, str], Sequence[float] | np.ndarray] | None
        ) = None,
        f0: float = 0.5,
    ) -> YearlyTables:
        """Made-up figures, for tests and trials.

        Each argument may be left out, and then its figures are missing.
        ``death_probability`` holds, by year and sex, the probabilities at
        exact ages from 0 up, and ``f0`` is the same for all of them.
        """

        def figures(values: Mapping[int, float] | None) -> dict[int, Figure]:
            return {
                year: Figure(value, "invented", "none", "invented")
                for year, value in (values or {}).items()
            }

        return cls(
            wage_indexes=figures(wage_index),
            taxable_maximums=figures(taxable_maximum),
            increases=figures(increase),
            death_tables={
                key: DeathTable(q, f0, "invented", "none", "invented")
                for key, q in (death_probability or {}).items()
            },
        )

    def sources(self) -> list[tuple[str, str, str, str]]:
        """Each series' name, years, source and standing, for the reader.

        A series has one row for each source and standing that its figures
        have. One that holds no figure has none.
        """
        held = {
            "wage_index": self.wage_indexes,
            "taxable_maximum": self.taxable_maximums,
            "increase": self.increases,
            "death_rate": {
                f"{year} {sex}": table
                for (year, sex), table in self.death_tables.items()
            },
        }
        rows = []
        for series in SERIES:
            origins: dict[tuple[str, str], list[str]] = {}
            for when, figure in sorted(held[series].items()):
                key = (figure.source, figure.standing)
                origins.setdefault(key, []).append(str(when))
            rows += [
                (series, ", ".join(when), *origin)
                for origin, when in origins.items()
            ]
        return rows

    @staticmethod
    def _value(cells: Mapping[int, Figure], year: int, name: str) -> float:
        try:
            return cells[operator.index(year)].value
        except KeyError:
            raise MissingFigureError(f"no {name} {year}") from None

    def wage_index(self, year: int) -> float:
        """The national average wage index, in dollars a year."""
        return self._value(self.wage_indexes, year, "wage index for")

    def taxable_maximum(self, year: int) -> float:
        """The most earnings taxed and counted for benefits in a year."""
        return self._value(self.taxable_maximums, year, "taxable maximum for")

    def increase(self, year: int) -> float:
        """The benefit increase from December of ``year``, in percent."""
        return self._value(self.increases, year, "increase from December")

    def _death_table(self, year: int, sex: str) -> DeathTable:
        try:
            table = self.death_tables[operator.index(year), sex]
        except KeyError:
            raise MissingFigureError(
                f"no death probability for {year}, {sex}"
            ) from None
        age = table.first_missing_age
        if age is not None:
            raise MissingFigureError(
                f"no death probability for {year}, {sex}, age {age}"
            )
        return table

    def death_rates(
        self, year: int, age: np.ndarray, sex: np.ndarray
    ) -> np.ndarray:
        """The chance of death in ``year`` for each person.

        ``age`` is the age reached by 31 December of the year before. See
        :func:`chance_of_death`. Ages above :data:`LAST_AGE` have its chance.
        """
        ages, sexes = np.asarray(age), np.asarray(sex, dtype=object)
        if ages.dtype.kind not in "iu":
            raise TypeError("ages must be whole numbers")
        chances = np.empty(ages.shape)
        for label in sorted(set(sexes.tolist())):
            table, rows = self._death_table(year, label), sexes == label
            if (ages[rows] < 0).any():
                raise MissingFigureError(
                    f"no death probability for {year}, {label}, "
                    f"age {ages[rows].min()}"
                )
            chances[rows] = table.chance[np.minimum(ages[rows], LAST_AGE)]
        return chances

    def death_rate(self, year: int, age: int, sex: str) -> float:
        """The chance of death in ``year`` for one person's age and sex.

        ``age`` is the age reached by 31 December of the year before.
        """
        return float(self.death_rates(year, np.array([age]), [sex])[0])

    def require(
        self, years: Iterable[int], *, only: Collection[str] = SERIES
    ) -> None:
        """Raise an error that names the first figure missing in ``years``.

        A year needs its wage index, its taxable maximum, the increase of
        the December before, which its payments are the first to have, and a
        death probability for each sex and age. ``only`` asks for some of
        :data:`SERIES` instead of all. A call that asks for nothing raises
        ``ValueError``.
        """
        unknown = set(only) - set(SERIES)
        if unknown:
            raise ValueError(f"unknown series {unknown}; expected {SERIES}")
        asked = list(years)
        if not asked:
            raise ValueError("no year asked for")
        if not only:
            raise ValueError("no series asked for")
        for year in asked:
            if "wage_index" in only:
                self.wage_index(year)
            if "taxable_maximum" in only:
                self.taxable_maximum(year)
            if "increase" in only:
                self.increase(year - 1)
            if "death_rate" in only:
                for sex in SEXES:
                    self._death_table(year, sex)
