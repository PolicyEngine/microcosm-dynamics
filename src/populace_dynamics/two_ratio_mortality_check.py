"""The two-ratio mortality method against realized death probabilities.

The projections on 2008 information take their deaths from
:mod:`populace_dynamics.cola_track_a.mortality`: Social Security's 2004
period life table times one ratio for the ages under 65 and one from 65
on.  This module sets those probabilities beside the ones that the 2026
Trustees Report gives for the years that followed, and splits each gap
into its causes.

For one year, sex and age, let ``b`` be the method's 2004 probability,
``r`` its ratio and ``p`` its result; ``n`` the 2026 report's probability
for 2004, ``R`` the realized ratio of the age group's death rate and
``q`` the realized probability.  In natural logarithms:

============== ============================ ===============================
``gap``         ``ln(p / q)``                the total
``base_table``  ``ln(b / n)``                2004 was revised
``group_rate``  ``ln(r / R)``                the group's rate moved
                                             otherwise than expected
``age_pattern`` ``ln(n * R / q)``            one ratio doesn't fit every
                                             age and sex
``cap``         ``ln(min(1, b*r) / (b*r))``  the method stops at one
============== ============================ ===============================

The four parts add up to ``gap``.  ``n`` and ``R`` cancel in that sum, so
it can't show an error in either.  The two reports standardize their
death rates to different populations (2000 and 2010): each ratio divides
two rates of one report, and levels are never compared.

The output is a report.  It has no threshold and chooses no method.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise

import numpy as np
import pandas as pd

from populace_dynamics.cola_track_a.mortality import Tr2008YearAwareMortality
from populace_dynamics.data import tr2026
from populace_dynamics.data.life_table import (
    life_expectancy,
    period_life_table,
)

__all__ = [
    "BANDS",
    "RealizedMortality",
    "TwoRatioCheck",
    "TwoRatioCheckRefused",
    "band_table",
    "cohort_table",
    "compare",
    "life_expectancy_table",
    "realized_from_trustees_2026",
]

_SEXES = ("female", "male")
_GROUPS = ("under_65", "65_and_over")
_OLD_AGE_GROUP_START = 65
_AGES = np.arange(120)
_HISTORICAL = "tr2026_death_probs_historical"
#: A source with one of these words in its name says that it's a projection:
#: "tr2026_death_probs_alt2" or "tr2026_v_a1_projected".
_PROJECTION_WORDS = frozenset(
    ("alt", "alt1", "alt2", "alt3", "alternative", "intermediate")
    + ("projected", "projection", "projections", "forecast", "forecasts")
)
_TOLERANCE = 1e-9
_PARTS = ("base_table", "group_rate", "age_pattern", "cap")

#: First and last age of each band of :func:`band_table`.
BANDS = (
    (0, 24),
    (25, 44),
    (45, 64),
    (65, 74),
    (75, 84),
    (85, 99),
    (100, 119),
)


class TwoRatioCheckRefused(ValueError):
    """An input that can't be compared, with its ``reason`` and place.

    The place is the ``year``, ``sex`` and ``age``, as far as they are known.
    """

    def __init__(
        self,
        reason: str,
        detail: str,
        *,
        year: int | None = None,
        sex: str | None = None,
        age: int | None = None,
    ) -> None:
        self.reason = reason
        self.year = year
        self.sex = sex
        self.age = age
        super().__init__(
            f"{reason}: {detail} (year {year}, sex {sex}, age {age})"
        )


@dataclass(frozen=True)
class RealizedMortality:
    """Realized probabilities at ages 0 to 119, and group-rate ratios.

    ``ratio[year]`` holds the pair (under 65, 65 and over), each rate
    divided by the same report's rate for ``base_year``.  ``sources`` names
    where the numbers come from, by "2010 male" or "2010 under_65".
    :func:`compare` refuses a source that says it's a projection; invented
    tables need none.
    """

    base_year: int
    base_q: Mapping[str, np.ndarray]
    q: Mapping[tuple[int, str], np.ndarray]
    ratio: Mapping[int, tuple[float, float]]
    sources: Mapping[str, str]


@dataclass(frozen=True)
class TwoRatioCheck:
    """One row for each year, sex and age, with both sides and the split."""

    cells: pd.DataFrame


def _source_text(origin: tr2026.ValueProvenance) -> str:
    return (
        f"{origin.source}; {origin.source_file}; "
        f"sha256 {origin.source_sha256}"
    )


def _historical_probability(year: int, sex: str) -> tuple[np.ndarray, str]:
    try:
        origin = tr2026.value_provenance("death_probability", year, sex=sex)
    except KeyError as error:
        raise TwoRatioCheckRefused(
            "year_missing",
            "the 2026 report has no death probabilities",
            year=year,
            sex=sex,
        ) from error
    if origin.source != _HISTORICAL:
        raise TwoRatioCheckRefused(
            "year_not_realized",
            f"the source is {origin.source}, not {_HISTORICAL}",
            year=year,
            sex=sex,
        )
    return tr2026.death_probability(year, sex), _source_text(origin)


def _group_rates(year: int) -> tuple[tuple[float, float], dict[str, str]]:
    try:
        rates = tuple(tr2026.asadr(year, group) for group in _GROUPS)
    except KeyError as error:
        raise TwoRatioCheckRefused(
            "year_missing",
            "Table V.A1 has no death rates",
            year=year,
        ) from error
    return rates, {
        f"{year} {group}": _source_text(
            tr2026.value_provenance("asadr", year, group=group)
        )
        for group in _GROUPS
    }


def realized_from_trustees_2026(
    years: Iterable[int] = range(2009, 2024), *, base_year: int = 2004
) -> RealizedMortality:
    """The 2026 Trustees Report's historical probabilities and ratios."""

    base_q: dict[str, np.ndarray] = {}
    q: dict[tuple[int, str], np.ndarray] = {}
    sources: dict[str, str] = {}
    for sex in _SEXES:
        base_q[sex], sources[f"{base_year} {sex}"] = _historical_probability(
            base_year, sex
        )
    base_rates, named = _group_rates(base_year)
    sources.update(named)
    ratio: dict[int, tuple[float, float]] = {}
    for year in years:
        for sex in _SEXES:
            q[year, sex], sources[f"{year} {sex}"] = _historical_probability(
                year, sex
            )
        rates, named = _group_rates(year)
        sources.update(named)
        ratio[year] = (rates[0] / base_rates[0], rates[1] / base_rates[1])
    return RealizedMortality(
        base_year=base_year,
        base_q=base_q,
        q=q,
        ratio=ratio,
        sources=sources,
    )


def _number(value: object) -> float:
    """The value as a float, or NaN if it's missing or isn't a number."""
    if value is np.ma.masked:
        return math.nan
    try:
        return float(value)
    except (TypeError, ValueError):
        return math.nan


def _numbers(values: Sequence[float] | np.ndarray) -> np.ndarray:
    """A float for each value, and NaN for each missing one.

    ``np.asarray`` alone would drop a mask and show the number under it.
    """
    if isinstance(values, np.ma.MaskedArray):
        shown = _numbers(np.ma.getdata(values))
        return np.where(np.ma.getmaskarray(values), math.nan, shown)
    array = np.asarray(values)
    if array.dtype.kind in "fiu":
        return array.astype(np.float64)
    found = [_number(value) for value in array.ravel().tolist()]
    return np.array(found, dtype=np.float64).reshape(array.shape)


def _usable(
    values: Sequence[float] | np.ndarray, side: str, year: int, sex: str
) -> np.ndarray:
    array = _numbers(values)
    bad = ~((array > 0) & (array <= 1))
    if bad.any():
        age = int(np.argmax(bad))
        raise TwoRatioCheckRefused(
            "value_unusable",
            f"{side} probability is {array[age]}",
            year=year,
            sex=sex,
            age=age,
        )
    return array


def _realized_table(
    tables: Mapping, key: object, year: int, sex: str
) -> np.ndarray:
    if key not in tables:
        raise TwoRatioCheckRefused(
            "year_missing",
            "the realized side has no table",
            year=year,
            sex=sex,
        )
    if np.shape(tables[key]) != _AGES.shape:
        raise TwoRatioCheckRefused(
            "ages_incomplete",
            f"a realized table needs {len(_AGES)} ages, "
            f"not {np.shape(tables[key])}",
            year=year,
            sex=sex,
        )
    return _usable(tables[key], "the realized", year, sex)


def _usable_ratios(pair: Iterable[object], year: int) -> tuple[float, float]:
    under_65, from_65 = map(_number, pair)
    for value, first_age in (
        (under_65, 0),
        (from_65, _OLD_AGE_GROUP_START),
    ):
        if not (math.isfinite(value) and value > 0):
            raise TwoRatioCheckRefused(
                "value_unusable",
                f"the realized ratio is {value}",
                year=year,
                age=first_age,
            )
    return under_65, from_65


def _check_sources(sources: Mapping[str, str], year: int) -> None:
    """Refuse a year whose numbers call themselves a projection."""
    places = {
        **{sex: {"sex": sex} for sex in _SEXES},
        "under_65": {"age": 0},
        "65_and_over": {"age": _OLD_AGE_GROUP_START},
    }
    for name, place in places.items():
        source = str(sources.get(f"{year} {name}", ""))
        words = set(re.split(r"[^a-z0-9]+", source.lower()))
        if words & _PROJECTION_WORDS:
            raise TwoRatioCheckRefused(
                "year_not_realized",
                f"the source for {name} is a projection: {source}",
                year=year,
                **place,
            )


def compare(
    method: Tr2008YearAwareMortality,
    realized: RealizedMortality,
    years: Iterable[int],
) -> TwoRatioCheck:
    """Both sides and the split for every year, sex and age 0 to 119."""

    if method.base_year != realized.base_year:
        raise TwoRatioCheckRefused(
            "base_year_differs",
            f"the method starts from {method.base_year}, "
            f"the realized side from {realized.base_year}",
            year=realized.base_year,
        )
    years = sorted(set(years))
    if not years:
        raise TwoRatioCheckRefused("year_missing", "no year to compare")
    for year in years:
        for side, ratios in (
            ("method", method.ratio_by_year),
            ("realized side", realized.ratio),
        ):
            if year not in ratios:
                raise TwoRatioCheckRefused(
                    "year_missing", f"the {side} has no ratio", year=year
                )
    # 2024.0 finds the ratios of 2024, but not the source of "2024 male".
    base_year = int(realized.base_year)
    years = [int(year) for year in years]
    for year in (base_year, *years):
        _check_sources(realized.sources, year)
    realized_ratios = {
        year: _usable_ratios(realized.ratio[year], year) for year in years
    }

    old = _AGES >= _OLD_AGE_GROUP_START
    b_by_sex = {
        sex: _usable(
            _numbers(method.qx_by_sex[sex])[_AGES],
            "the method's",
            base_year,
            sex,
        )
        for sex in _SEXES
    }
    n_by_sex = {
        sex: _realized_table(realized.base_q, sex, base_year, sex)
        for sex in _SEXES
    }
    blocks = []
    for year in years:
        under_65, from_65 = method.ratio_by_year[year]
        r = np.where(old, from_65, under_65)
        under_65, from_65 = realized_ratios[year]
        realized_ratio = np.where(old, from_65, under_65)
        for sex in _SEXES:
            b, n = b_by_sex[sex], n_by_sex[sex]
            q = _realized_table(realized.q, (year, sex), year, sex)
            frame = pd.DataFrame({"age": _AGES, "sex": sex})
            p = _usable(
                method.probabilities_for_year(frame, year),
                "the method's",
                year,
                sex,
            )
            block = pd.DataFrame(
                {
                    "year": year,
                    "sex": sex,
                    "age": _AGES,
                    "b": b,
                    "r": r,
                    "p": p,
                    "n": n,
                    "R": realized_ratio,
                    "q": q,
                    "gap": np.log(p / q),
                    "base_table": np.log(b / n),
                    "group_rate": np.log(r / realized_ratio),
                    "age_pattern": np.log(n * realized_ratio / q),
                    "cap": np.log(np.minimum(1.0, b * r) / (b * r)),
                }
            )
            error = np.abs(block["gap"] - block[list(_PARTS)].sum(axis=1))
            if (error > _TOLERANCE).any():
                age = int(np.argmax(error > _TOLERANCE))
                raise TwoRatioCheckRefused(
                    "parts_do_not_add_up",
                    f"the parts miss the gap by {error[age]}; the method "
                    "is no longer a table times two ratios",
                    year=year,
                    sex=sex,
                    age=age,
                )
            blocks.append(block)
    return TwoRatioCheck(cells=pd.concat(blocks, ignore_index=True))


def _in_order_of_age(rows: pd.DataFrame, year: int, sex: str) -> pd.DataFrame:
    """The rows by their own ages: each of 0 to 119 exactly once."""
    ages = rows["age"]
    for reason, found, says in (
        ("ages_incomplete", _AGES[~pd.Index(_AGES).isin(ages)], "no row for"),
        ("age_repeated", ages[ages.duplicated()].tolist(), "two rows for"),
        ("age_unknown", ages[~ages.isin(_AGES)].tolist(), "a row for"),
    ):
        if len(found):
            raise TwoRatioCheckRefused(
                reason,
                f"the table has {says} age {found[0]}",
                year=year,
                sex=sex,
                age=None if reason == "age_unknown" else int(found[0]),
            )
    return rows.sort_values("age")


def _tables(
    check: TwoRatioCheck,
) -> dict[tuple[int, str], tuple[np.ndarray, np.ndarray]]:
    """Method and realized probabilities by age, for each year and sex.

    Somebody can have sorted, cut or joined ``check.cells``.  So the ages
    come from their column, and position ``a`` of an array is age ``a``.
    """
    tables = {}
    for (year, sex), rows in check.cells.groupby(["year", "sex"]):
        rows = _in_order_of_age(rows, int(year), sex)
        tables[int(year), sex] = (
            _usable(rows["p"], "the method's", int(year), sex),
            _usable(rows["q"], "the realized", int(year), sex),
        )
    for year in sorted({year for year, _ in tables}):
        for sex in _SEXES:
            if (year, sex) not in tables:
                raise TwoRatioCheckRefused(
                    "year_missing",
                    "the table has no rows",
                    year=year,
                    sex=sex,
                )
    return tables


def _each_once(values: Iterable, reason: str, place: str) -> list:
    """The values in order.  One that's asked for twice is refused."""
    if place == "year":
        values = map(tuple, values)
    values = sorted(values)
    for value, following in pairwise(values):
        if value == following:
            first = value[0] if place == "year" else value
            raise TwoRatioCheckRefused(
                reason, f"{value} is asked for twice", **{place: first}
            )
    return values


def _period_years(
    tables: Mapping[tuple[int, str], object], first: int, last: int
) -> range:
    years = range(first, last + 1)
    if not years:
        raise TwoRatioCheckRefused(
            "year_missing",
            f"the period {first} to {last} has no year",
            year=first,
        )
    for year in years:
        if (year, _SEXES[0]) not in tables:
            raise TwoRatioCheckRefused(
                "year_missing",
                f"the period {first} to {last} isn't covered",
                year=year,
            )
    return years


def band_table(
    check: TwoRatioCheck,
    periods: Iterable[tuple[int, int]] = ((2009, 2019), (2020, 2023)),
) -> pd.DataFrame:
    """Deaths by age band in each period, of 100,000 births a year.

    Both sides multiply their probabilities by the survivors of that
    year's realized life table, so the bands differ in deaths and not in
    the people exposed.
    """

    tables = _tables(check)
    rows = []
    for first, last in _each_once(periods, "period_repeated", "year"):
        years = _period_years(tables, first, last)
        for sex in _SEXES:
            by_method = np.zeros(len(_AGES))
            in_fact = np.zeros(len(_AGES))
            for year in years:
                p, q = tables[year, sex]
                survivors = period_life_table(q, f0=0.0).lx
                by_method += survivors * p
                in_fact += survivors * q
            for first_age, last_age in BANDS:
                band = slice(first_age, last_age + 1)
                deaths = float(by_method[band].sum())
                realized = float(in_fact[band].sum())
                if realized == 0:
                    raise TwoRatioCheckRefused(
                        "value_unusable",
                        "nobody reaches this band in the realized tables",
                        year=first,
                        sex=sex,
                        age=first_age,
                    )
                rows.append(
                    {
                        "first_year": first,
                        "last_year": last,
                        "sex": sex,
                        "first_age": first_age,
                        "last_age": last_age,
                        "method": deaths,
                        "realized": realized,
                        "percent": 100 * (deaths / realized - 1),
                    }
                )
    return pd.DataFrame(rows)


def life_expectancy_table(check: TwoRatioCheck) -> pd.DataFrame:
    """Period life expectancy at 65 by year and sex, in years."""

    rows = []
    for (year, sex), (p, q) in sorted(_tables(check).items()):
        method = life_expectancy(p, _OLD_AGE_GROUP_START)
        realized = life_expectancy(q, _OLD_AGE_GROUP_START)
        rows.append(
            {
                "year": year,
                "sex": sex,
                "method": method,
                "realized": realized,
                "difference": method - realized,
            }
        )
    return pd.DataFrame(rows)


def cohort_table(
    check: TwoRatioCheck,
    start_ages: Iterable[int] = (50, 55, 60, 65, 70, 75, 80, 85),
    periods: Iterable[tuple[int, int]] = ((2009, 2019), (2009, 2023)),
) -> pd.DataFrame:
    """Share of people aged ``start_age`` who outlive each period.

    They have that age at the start of the first year, and are a year
    older in each later one.
    """

    tables = _tables(check)
    start_ages = _each_once(start_ages, "age_repeated", "age")
    rows = []
    for first, last in _each_once(periods, "period_repeated", "year"):
        years = _period_years(tables, first, last)
        for sex in _SEXES:
            for start_age in start_ages:
                shares = [1.0, 1.0]
                for k, year in enumerate(years):
                    age = start_age + k
                    if not 0 <= age < len(_AGES):
                        raise TwoRatioCheckRefused(
                            "cohort_not_covered",
                            f"people aged {start_age} in {first} leave "
                            f"the ages 0 to {_AGES[-1]}",
                            year=year,
                            age=start_age,
                        )
                    for side, table in enumerate(tables[year, sex]):
                        shares[side] *= 1.0 - float(table[age])
                rows.append(
                    {
                        "first_year": first,
                        "last_year": last,
                        "sex": sex,
                        "start_age": start_age,
                        "method": shares[0],
                        "realized": shares[1],
                        "difference": shares[0] - shares[1],
                    }
                )
    return pd.DataFrame(rows)
