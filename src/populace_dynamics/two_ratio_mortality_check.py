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
from collections.abc import Iterable, Mapping, Sequence, Set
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
#: The year of the method's own probabilities, whatever its ratios start from.
_METHOD_TABLE_YEAR = 2004
#: The exact names of the sources that are realized, for each kind of number,
#: as ``tr2026.value_provenance`` gives them. A new source needs a line here.
_REALIZED_SOURCES = {
    "probability": ("tr2026_death_probs_historical",),
    "rate": ("tr2026_v_a1_historical", "tr2026_v_a1_preliminary"),
}
#: The names that the same function gives to projections.
_PROJECTED_SOURCES = {
    "probability": ("tr2026_death_probs_alt2",),
    "rate": ("tr2026_v_a1_projected",),
}
#: What ``float`` would convert, though it isn't a number.
_NO_NUMBER = (str, bytes, bool, np.bool_)
_NO_NUMBER += (np.datetime64, np.timedelta64, np.complexfloating)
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
    :func:`compare` refuses a source that isn't on this module's list of
    realized ones. Invented tables name no source at all; as soon as one
    number has a source, all need one.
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


def _check_source(source: object, kind: str, year: int, name: str) -> None:
    """Refuse a source that isn't listed as realized.

    Its name is the text before the first semicolon. Only the exact name
    counts, never a word in it. ``name`` is a sex or an age group.
    """
    place = {
        "under_65": {"age": 0},
        "65_and_over": {"age": _OLD_AGE_GROUP_START},
    }.get(name, {"sex": name})
    listed = source.partition(";")[0] if isinstance(source, str) else None
    if listed in _PROJECTED_SOURCES[kind]:
        raise TwoRatioCheckRefused(
            "year_not_realized",
            f"the source for {name} is a projection: {listed}",
            year=year,
            **place,
        )
    if listed not in _REALIZED_SOURCES[kind]:
        raise TwoRatioCheckRefused(
            "source_not_listed",
            f"the source for {name} isn't listed as realized: {source!r}",
            year=year,
            **place,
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
    _check_source(origin.source, "probability", year, sex)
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
    sources = {}
    for group in _GROUPS:
        origin = tr2026.value_provenance("asadr", year, group=group)
        _check_source(origin.source, "rate", year, group)
        sources[f"{year} {group}"] = _source_text(origin)
    return rates, sources


def realized_from_trustees_2026(
    years: Iterable[int] = range(2009, 2024), *, base_year: int = 2004
) -> RealizedMortality:
    """The 2026 Trustees Report's historical probabilities and ratios."""

    base_year, *years = _whole_years((base_year, *years))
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
    """The value as a float, or NaN if it's missing or isn't a number.

    A text, a true/false value, or a time or complex number of numpy isn't
    one, though Python would convert it.
    """
    if value is np.ma.masked or isinstance(value, _NO_NUMBER):
        return math.nan
    try:
        return float(value)
    except (TypeError, ValueError):
        return math.nan


def _whole(value: object) -> int | None:
    """The value as a whole number, or None if it isn't one."""
    number = _number(value)
    return int(number) if number.is_integer() else None


def _whole_years(years: Iterable[object]) -> list[int]:
    found = []
    for year in years:
        whole = _whole(year)
        if whole is None:
            raise TwoRatioCheckRefused(
                "year_unknown", f"{year!r} isn't a whole year"
            )
        found.append(whole)
    return found


def _pair(values: object) -> tuple | None:
    """Both values of a pair, or None if it isn't one.

    A text isn't a pair of characters, and a set has no first value.
    """
    if isinstance(values, (str, bytes, Mapping, Set)):
        return None
    try:
        found = tuple(values)
    except TypeError:
        return None
    return found if len(found) == 2 else None


def _numbers(values: Sequence[float] | np.ndarray) -> np.ndarray:
    """A float for each value, and NaN for each missing one.

    ``np.asarray`` alone would drop a mask and show the number under it, and
    turn a whole list with one text in it into texts.
    """
    if isinstance(values, np.ma.MaskedArray):
        shown = _numbers(np.ma.getdata(values))
        return np.where(np.ma.getmaskarray(values), math.nan, shown)
    is_array = isinstance(values, np.ndarray)
    array = np.asarray(values, dtype=None if is_array else object)
    if array.dtype.kind in "fiu":
        return array.astype(np.float64)
    if array.dtype.kind in "mM":
        # As a list, times in nanoseconds would be plain numbers.
        return np.full(array.shape, math.nan)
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


def _usable_ratios(ratios: object, year: int) -> tuple[float, float]:
    pair = _pair(ratios)
    if pair is None:
        raise TwoRatioCheckRefused(
            "value_unusable",
            "the realized ratios need one number under 65 and one from 65 "
            f"on, not {ratios!r}",
            year=year,
        )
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
    """Refuse a year with a number that isn't from a realized source."""
    if not sources:
        return
    for kind, names in (("probability", _SEXES), ("rate", _GROUPS)):
        for name in names:
            _check_source(sources.get(f"{year} {name}"), kind, year, name)


def compare(
    method: Tr2008YearAwareMortality,
    realized: RealizedMortality,
    years: Iterable[int],
) -> TwoRatioCheck:
    """Both sides and the split for every year, sex and age 0 to 119.

    The method's probabilities are those of 2004. So ratios to a later year
    are refused: ``base_table`` would call the change since 2004 a revision.
    """

    if _whole(method.base_year) != _METHOD_TABLE_YEAR:
        raise TwoRatioCheckRefused(
            "base_year_differs",
            "the method's probabilities are those of "
            f"{_METHOD_TABLE_YEAR}, its ratios start from {method.base_year}",
            year=method.base_year,
        )
    if _whole(realized.base_year) != _METHOD_TABLE_YEAR:
        raise TwoRatioCheckRefused(
            "base_year_differs",
            f"the method starts from {_METHOD_TABLE_YEAR}, "
            f"the realized side from {realized.base_year}",
            year=realized.base_year,
        )
    base_year = _METHOD_TABLE_YEAR
    # 2024.0 finds the ratios of 2024, but not the source of "2024 male".
    years = sorted(set(_whole_years(years)))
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


def _with_whole_keys(cells: pd.DataFrame) -> pd.DataFrame:
    """The rows with plain numbers and texts as year, sex and age.

    pandas sorts a category by its own order, and leaves a row without a
    key out of every group. So each key is read before any grouping. An age
    that isn't a whole number becomes NaN, and :func:`_in_order_of_age`
    refuses it with its place.
    """
    years = [_whole(year) for year in cells["year"].tolist()]
    sexes = [
        sex if isinstance(sex, str) and sex in _SEXES else None
        for sex in cells["sex"].tolist()
    ]
    for keys, column in ((years, "year"), (sexes, "sex")):
        if None in keys:
            row = keys.index(None)
            raise TwoRatioCheckRefused(
                f"{column}_unknown",
                f"row {row} of the table has the {column} "
                f"{cells[column].iloc[row]!r}",
                year=years[row],
                sex=sexes[row],
            )
    ages = [_whole(age) for age in cells["age"].tolist()]
    return cells.assign(
        year=np.array(years, dtype=np.int64),
        sex=sexes,
        age=[math.nan if age is None else age for age in ages],
    )


def _in_order_of_age(rows: pd.DataFrame, year: int, sex: str) -> pd.DataFrame:
    """The rows by their own ages: each of 0 to 119 exactly once."""
    ages = rows["age"]
    for reason, found, says in (
        ("ages_incomplete", _AGES[~pd.Index(_AGES).isin(ages)], "no row for"),
        ("age_unknown", ages[~ages.isin(_AGES)].tolist(), "a row for"),
        ("age_repeated", ages[ages.duplicated()].tolist(), "two rows for"),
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
    cells = _with_whole_keys(check.cells)
    if cells.empty:
        raise TwoRatioCheckRefused("year_missing", "the table has no rows")
    for (year, sex), rows in cells.groupby(["year", "sex"]):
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


def _periods(periods: Iterable[object]) -> list[tuple[int, int]]:
    """The periods in order, each as its first and its last year."""
    found = []
    for period in periods:
        pair = _pair(period)
        if pair is None or None in map(_whole, pair):
            raise TwoRatioCheckRefused(
                "year_unknown",
                f"a period needs a first and a last year, not {period!r}",
            )
        found.append(tuple(map(_whole, pair)))
    found.sort()
    for period, following in pairwise(found):
        if period == following:
            raise TwoRatioCheckRefused(
                "period_repeated",
                f"{period} is asked for twice",
                year=period[0],
            )
    return found


def _start_ages(ages: Iterable[object]) -> list[int]:
    """The first ages in order."""
    found = []
    for age in ages:
        whole = _whole(age)
        if whole is None:
            raise TwoRatioCheckRefused(
                "age_unknown", f"{age!r} isn't a whole age"
            )
        found.append(whole)
    found.sort()
    for age, following in pairwise(found):
        if age == following:
            raise TwoRatioCheckRefused(
                "age_repeated", f"{age} is asked for twice", age=age
            )
    return found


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
    for first, last in _periods(periods):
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
    start_ages = _start_ages(start_ages)
    rows = []
    for first, last in _periods(periods):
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
