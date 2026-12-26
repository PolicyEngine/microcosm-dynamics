"""Projected deaths beside the Trustees' and the NCHS life tables.

A report, without pass or fail.  It takes a projection's people and deaths
by year, sex and age and sets the deaths beside those that two published
sets of chances give for the same people:

* ``trustees_2026``: the 2026 Trustees Report's death probabilities, 1900
  to 2100 (:func:`populace_dynamics.data.tr2026.death_probability`), from
  age 1.  Years from 2024 are the Trustees' own projection.
* ``nchs``: the National Center for Health Statistics' United States life
  tables of 2010 and 2023, ages 1 to 98, for those two years only.

**Whom it counts.**  A row holds, by weight, the ``people`` who were alive
on 31 December before ``year``, by the age that they had reached then, and
the ``deaths`` among them during ``year``.  Two of the model's own outputs
give such rows: :func:`from_cell_log` and :func:`from_mortality_slices`.

**People who come in during a year.**  Whoever got the year's chance of
dying counts in that year, whole.  :mod:`populace_dynamics.engine.loop` adds
a year's arrivals before that year's mortality step, so they count in the
year in which they arrive, at the age that they bring, like the people who
were there on 31 December before it.

**Which chance.**  A published ``q(x)`` is the chance of dying within a
year at exact age ``x``.  People who are ``x`` years old on 31 December are
half a year older on average, so their chance is ``1 - L(x+1) / L(x)``, with
the person-years ``L`` as in :mod:`populace_dynamics.data.life_table`::

    1 - (1 - q(x)) * (1 - q(x+1) / 2) / (1 - q(x) / 2)

**What it can't show.**  Agreement with the source of a projection's own
chances shows only that the projection's step works; ``chances_from`` says
where they come from.  Deaths in the year of birth are in no row.  With
``deaths_are="drawn"`` the ``percent`` also holds chance.  Where
:mod:`populace_dynamics.harness.m6_population` sets up the people, their
ages come from interviews in the year after that 31 December: some are a
year too high, which raises ``expected``.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from functools import cache
from pathlib import Path
from typing import Any, NoReturn

import numpy as np
import pandas as pd

from populace_dynamics.data import tr2026

__all__ = [
    "BANDS",
    "CHANCE_SOURCES",
    "DEATHS_ARE",
    "DeathCheckRefused",
    "LABEL",
    "LEFT_OUT_REASONS",
    "NCHS_PATHS",
    "PEOPLE_COLUMNS",
    "ProjectedDeathsCheck",
    "REFERENCES",
    "as_record",
    "compare_projected_deaths",
    "from_cell_log",
    "from_mortality_slices",
    "published_chances",
]

_EXTERNAL = Path(__file__).resolve().parents[2] / "data" / "external"
NCHS_PATHS = {
    year: _EXTERNAL / f"nchs_life_tables_{year}.json" for year in (2010, 2023)
}

LABEL = "Report only: no pass or fail"
SEXES = ("female", "male")
REFERENCES = ("trustees_2026", "nchs")
CHANCE_SOURCES = (*REFERENCES, "other")
DEATHS_ARE = ("drawn", "expected")
FIRST_YEAR, LAST_YEAR = 1900, 2100

#: Ages 0 to 119, as in the Trustees' tables.
AGES = 120
#: The last age whose chance needs no open interval of the NCHS tables: the
#: chance at 98 takes q(98) and q(99), and q(100) is "100 and over".
NCHS_LAST_AGE = 98

#: First and last age of each band; the last one is open.
BANDS: tuple[tuple[int, int | None], ...] = (
    (1, 24),
    (25, 44),
    (45, 64),
    (65, 74),
    (75, 84),
    (85, 98),
    (99, None),
)

#: Why a cell has no published chance; the first one that fits counts.
LEFT_OUT_REASONS = ("no_table_for_year", "age_0", "age_99_or_over")

#: What counts as a number.  NumPy calls a length of time an integer and
#: Python a yes, so the kinds that are allowed have names.
_WHOLE = (int, *(np.dtype(c).type for c in np.typecodes["AllInteger"]))
_REAL = (
    *_WHOLE,
    float,
    Fraction,
    Decimal,
    *(np.dtype(c).type for c in np.typecodes["Float"]),
)

PEOPLE_COLUMNS = ("year", "sex", "age", "people", "deaths")
_LOG_COLUMNS = (
    "sex",
    "band_lower",
    "band_upper",
    "weight",
    "expected_deaths_applied",
)
#: From 2**53 on, a float no longer tells one whole number from the next.
_TOO_LARGE = 2**53
_SLICE_COLUMNS = ("person_id", "cal_year", "sex", "age", "weight", "death")
_BAND_COLUMNS = (
    "reference",
    "year",
    "sex",
    "first_age",
    "last_age",
    "people",
    "deaths",
    "expected",
    "percent",
    "standing",
)
_LEFT_OUT_COLUMNS = (
    "reference",
    "year",
    "sex",
    "reason",
    "people",
    "deaths",
)


class DeathCheckRefused(ValueError):
    """Input that this check doesn't guess about.

    ``reason`` is one word for the kind of fault, and ``cell`` says where it
    is: the row's year, sex and age, or the name of a column or an argument.
    """

    def __init__(self, reason: str, cell: Any, detail: str) -> None:
        super().__init__(f"{reason} at {cell}: {detail}")
        self.reason = reason
        self.cell = cell


@dataclass(frozen=True, eq=False)
class ProjectedDeathsCheck:
    """Deaths beside each reference's, and who has no published chance.

    ``bands`` has one row for each ``reference``, ``year``, ``sex`` and age
    band that holds people (``first_age``, ``last_age``, which is missing in
    the open band).  ``expected`` is the sum of people times chance, and
    ``percent`` is ``100 * (deaths / expected - 1)``, missing where nobody is
    expected to die.  ``standing`` is "projected" where the Trustees'
    chances for that year are themselves a projection, else "realized".
    ``left_out`` has everybody else, by ``reason``.
    """

    bands: pd.DataFrame
    left_out: pd.DataFrame
    deaths_are: str
    chances_from: tuple[str, ...]


def _refuse_unnamed(name: str, allowed: Sequence[str]) -> NoReturn:
    raise DeathCheckRefused("source_not_named", name, f"must be in {allowed}")


def _need_columns(table: Any, columns: Sequence[str]) -> None:
    for column in columns:
        if column not in getattr(table, "columns", ()):
            raise DeathCheckRefused("column_missing", column, "no such column")
    if not table.columns.is_unique:
        raise DeathCheckRefused(
            "column_repeated", "columns", "two columns of one name"
        )


def _refuse_row(
    bad: np.ndarray, reason: str, table: pd.DataFrame, detail: str
) -> None:
    """Refuse with the number of bad rows and one's year, sex and age.

    Of the table's bad rows it names the one with the lowest age, then sex,
    then year, whatever the rows' order.
    """
    if bad.any():
        names = [name for name in ("year", "sex", "age") if name in table]
        cells = [
            {
                name: value.item() if isinstance(value, np.generic) else value
                for name, value in zip(names, row, strict=True)
            }
            for row in zip(*(table[name][bad] for name in names), strict=True)
        ]
        order = [name for name in ("age", "sex", "year") if name in table]
        cell = min(cells, key=lambda cell: [_rank(cell[n]) for n in order])
        raise DeathCheckRefused(reason, cell, f"{detail} ({len(cells)} rows)")


def _number(value: Any) -> float:
    """A number as a float; text, a yes, a time or nothing is missing."""
    if type(value) not in _REAL:
        return np.nan
    try:
        return float(value)
    except (OverflowError, ValueError):
        return np.nan


def _whole_number(value: Any) -> float:
    """A whole number as a float, looked at before the float rounds it.

    A fraction and a number of 2**53 or more are missing, like text.
    """
    if not abs(_number(value)) < _TOO_LARGE:
        return np.nan
    whole = int(value)
    return float(whole) if whole == value else np.nan


def _rank(value: Any) -> tuple[bool, float, str]:
    """An order for the values of a cell: numbers first, then the rest."""
    number = _number(value)
    missing = bool(np.isnan(number))
    return missing, 0.0 if missing else number, str(value)


def _name(value: Any, allowed: Sequence[str]) -> str | None:
    """One of the ``allowed`` names as plain text; for all else ``None``.

    A NumPy string is text and comes out as Python's own.  A missing value
    or an array can't even be looked up in a list of names.
    """
    if isinstance(value, str):
        text = str.__str__(value)
        if text in allowed:
            return text
    return None


def _has_items(value: Any) -> bool:
    """Whether one can go through ``value``.

    NumPy's array of no dimension says so of itself and then can't.
    """
    return isinstance(value, Iterable) and getattr(value, "ndim", 1) != 0


def _numbers(table: pd.DataFrame, column: str) -> np.ndarray:
    """A column as floats; what isn't a number becomes missing."""
    values = table[column]
    if isinstance(values.dtype, np.dtype) and values.dtype.kind in "iuf":
        return values.to_numpy(dtype=np.float64)
    return np.array([_number(value) for value in values], dtype=np.float64)


def _whole_or_missing(table: pd.DataFrame, column: str) -> np.ndarray:
    """A column's whole numbers as floats; everything else is missing."""
    values = table[column]
    if isinstance(values.dtype, np.dtype) and values.dtype.kind in "iuf":
        given = values.to_numpy()
        out = given.astype(np.float64)
        # A wide float is looked at before it's rounded to this one.
        fine = (np.abs(out) < _TOO_LARGE) & (given == np.floor(given))
        return np.where(fine, out, np.nan)
    return np.array(
        [_whole_number(value) for value in values], dtype=np.float64
    )


def _whole_numbers(table: pd.DataFrame, column: str) -> np.ndarray:
    values = _whole_or_missing(table, column)
    detail = f"{column} isn't whole"
    _refuse_row(np.isnan(values), "value_unusable", table, detail)
    return values


def _checked_years_and_sexes(table: pd.DataFrame) -> pd.DataFrame:
    year = _whole_numbers(table, "year")
    _refuse_row(
        (year < FIRST_YEAR) | (year > LAST_YEAR),
        "year_not_covered",
        table,
        f"the years are {FIRST_YEAR} to {LAST_YEAR}",
    )
    names = [_name(value, SEXES) for value in table["sex"]]
    sex = np.array(names, dtype=object)
    unknown = np.array([name is None for name in names], dtype=bool)
    _refuse_row(unknown, "value_unusable", table, f"sex must be in {SEXES}")
    return pd.DataFrame({"year": year.astype(np.int64), "sex": sex})


def _checked_cells(table: pd.DataFrame) -> pd.DataFrame:
    """``year``, ``sex`` and ``age`` of every row, checked."""
    out = _checked_years_and_sexes(table)
    age = _whole_numbers(table, "age")
    _refuse_row(age < 0, "value_unusable", table, "age is negative")
    return out.assign(age=age.astype(np.int64))


def _checked_amounts(table: pd.DataFrame, column: str) -> np.ndarray:
    values = _numbers(table, column)
    bad = ~np.isfinite(values) | (values < 0)
    detail = f"{column} is missing, negative or infinite"
    _refuse_row(bad, "value_unusable", table, detail)
    return values


def _checked_people(table: pd.DataFrame) -> pd.DataFrame:
    """The table of people and deaths, checked and sorted."""
    _need_columns(table, PEOPLE_COLUMNS)
    if not len(table):
        raise DeathCheckRefused("nothing_given", "people", "no row")
    out = _checked_cells(table)
    for column in ("people", "deaths"):
        out[column] = _checked_amounts(table, column)
    _refuse_row(
        (out["deaths"] > out["people"]).to_numpy(),
        "value_unusable",
        table,
        "more deaths than people",
    )
    key = ["year", "sex", "age"]
    repeated = out.duplicated(key).to_numpy()
    _refuse_row(repeated, "row_repeated", out, "a second row for the cell")
    return out.sort_values(key).reset_index(drop=True)


def from_cell_log(cell_log: Mapping[int, pd.DataFrame]) -> pd.DataFrame:
    """People and expected deaths from the log of the DI-aware mortality step.

    ``cell_log`` is what
    :func:`populace_dynamics.engine.di_entitlement.apply_di_aware_mortality`
    fills, a frame for each year.  It does so only where the rates'
    ``non_di_mortality`` is "net_of_di_origin", the default.  Its cells must
    be single ages, as with ``SINGLE_YEAR_AGE_BANDS``: a cell of several ages
    has no one chance.  These deaths are "expected" ones.  Each year's log is
    checked by itself before they're put together.
    """
    if not isinstance(cell_log, Mapping):
        raise DeathCheckRefused("value_unusable", "cell_log", "not a mapping")
    parts = []
    for year, cells in cell_log.items():
        _need_columns(cells, _LOG_COLUMNS)
        part = pd.DataFrame(
            {
                "year": [year] * len(cells),
                "sex": cells["sex"],
                "age": cells["band_lower"],
                "people": cells["weight"],
                "deaths": cells["expected_deaths_applied"],
            }
        )
        lower = _whole_or_missing(cells, "band_lower")
        upper = _whole_or_missing(cells, "band_upper")
        wide = ~np.isnan(lower) & (lower != upper)
        _refuse_row(wide, "band_too_wide", part, "a cell of several ages")
        if len(part):
            parts.append(_checked_people(part))
    if not parts:
        raise DeathCheckRefused("nothing_given", "cell_log", "no cell")
    return _checked_people(pd.concat(parts, ignore_index=True))


def _checked_slice(frame: pd.DataFrame) -> pd.DataFrame:
    """One slice's rows, checked before others could change their types."""
    table = frame[list(_SLICE_COLUMNS)].rename(columns={"cal_year": "year"})
    out = _checked_cells(table)
    out["weight"] = _checked_amounts(table, "weight")
    death = table["death"].to_numpy(dtype=object)
    known = np.array([isinstance(v, (bool, np.bool_)) for v in death])
    _refuse_row(~known, "value_unusable", table, "death isn't true or false")
    out["death"] = death.astype(bool)
    person = list(table["person_id"])
    # The engine's own rule for a person's number.
    unnamed = np.array([type(value) not in _WHOLE for value in person])
    detail = "person_id isn't a whole number"
    _refuse_row(unnamed, "value_unusable", table, detail)
    out["person_id"] = pd.Series([int(v) for v in person], dtype=object)
    return out


def from_mortality_slices(slices: Iterable[pd.DataFrame]) -> pd.DataFrame:
    """People and drawn deaths from the slices of one draw, a frame a year.

    The slices are those that :mod:`populace_dynamics.engine.assembly` puts
    into a draw's outputs as ``mortality_slices``.  A person counts once in a
    year and has no row in a later year than that of the death, so don't give
    the slices of two draws.  ``person_id`` holds whole numbers.  These deaths
    are "drawn".  Each slice is checked by itself before they're put together,
    and the first one with a fault is refused.
    """
    if isinstance(slices, pd.DataFrame) or not _has_items(slices):
        raise DeathCheckRefused("value_unusable", "slices", "not a sequence")
    parts = []
    for frame in slices:
        _need_columns(frame, _SLICE_COLUMNS)
        if len(frame):
            parts.append(_checked_slice(frame))
    if not parts:
        raise DeathCheckRefused("nothing_given", "slices", "no person")
    cells = pd.concat(parts, ignore_index=True)
    # All rows of such a person, so that the one named is always the same.
    repeated = cells.duplicated(["year", "person_id"], keep=False).to_numpy()
    detail = "a person has more than one row in the year"
    _refuse_row(repeated, "row_repeated", cells, detail)
    died = cells[cells["death"]].groupby("person_id")["year"].min()
    after = cells["year"] > cells["person_id"].map(died)
    detail = "a person has a row in a later year than that of the death"
    _refuse_row(after.to_numpy(), "row_after_death", cells, detail)

    groups = cells.groupby(["year", "sex", "age"], sort=True)
    out = groups.size().index.to_frame(index=False)
    number = groups.ngroup().to_numpy()
    weight = cells["weight"].to_numpy()
    dead = cells["death"].to_numpy()
    # Floats add up differently in another order, so give them one order.
    order = np.lexsort((dead, weight, number))
    number, weight, dead = number[order], weight[order], dead[order]
    out["people"] = np.bincount(number, weight, len(out))
    out["deaths"] = np.bincount(number, weight * dead, len(out))
    return _checked_people(out)


@cache
def _nchs_exact_age(year: int, sex: str) -> np.ndarray:
    """The NCHS chances at exact ages 1 to 99."""
    path = NCHS_PATHS[year]
    try:
        table = json.loads(path.read_text(encoding="utf-8"))
        vintage = table["vintage_year"]
        if type(vintage) is not int or vintage != year:
            raise ValueError("a table of another year")
        rows = table["tables"][sex]
        for place, row in enumerate(rows):
            # JSON's 64.9999999999999999 is read as 65.0, and that and its
            # "true" would be found under the ages 65 and 1.
            if type(row["age"]) is not int:
                raise DeathCheckRefused(
                    "table_changed",
                    (path.name, sex, place),
                    "the age in this row, counted from 0, isn't whole",
                )
        by_age = {row["age"]: _number(row["qx"]) for row in rows}
        q = np.array([by_age[age] for age in range(1, NCHS_LAST_AGE + 2)])
        if len(by_age) < len(rows):
            raise ValueError("an age stands twice")
    except DeathCheckRefused:
        raise
    except (KeyError, TypeError, ValueError) as error:
        raise DeathCheckRefused(
            "table_changed",
            (path.name, sex),
            f"no qx of {year} for ages 1 to 99",
        ) from error
    if not ((q >= 0) & (q <= 1)).all():
        raise DeathCheckRefused(
            "table_changed", (path.name, sex), "a qx outside 0 to 1"
        )
    return q


def _over_the_next_year(q: np.ndarray) -> np.ndarray:
    """Chances of people who have reached an age, from those at exact ages.

    ``1 - L(x+1) / L(x)`` for every age but the last of ``q``.
    """
    here, above = q[:-1], q[1:]
    return 1 - (1 - here) * (1 - above / 2) / (1 - here / 2)


def published_chances(reference: str, year: int, sex: str) -> np.ndarray:
    """The chance of dying in ``year``, by the age on 31 December before it.

    Ages 0 to 119, missing where the reference has none: at 0 for both, from
    99 on for ``nchs``, and at every age for ``nchs`` in another year than
    2010 and 2023.  The Trustees' chance at 119 is their ``q(119)`` itself.
    """
    reference = _name(reference, REFERENCES)
    if reference is None:
        _refuse_unnamed("reference", REFERENCES)
    given = pd.DataFrame({"year": [year], "sex": [sex]}, dtype=object)
    checked = _checked_years_and_sexes(given)
    year, sex = int(checked["year"].iloc[0]), checked["sex"].iloc[0]
    out = np.full(AGES, np.nan)
    if reference == "trustees_2026":
        q = tr2026.death_probability(year, sex)
        out[1:-1] = _over_the_next_year(q[1:])
        out[-1] = q[-1]
    elif year in NCHS_PATHS:
        q = _nchs_exact_age(year, sex)
        out[1 : NCHS_LAST_AGE + 1] = _over_the_next_year(q)
    return out


def _standing(year: int, sex: str) -> str:
    source = tr2026.value_provenance("death_probability", year, sex=sex).source
    return "projected" if source.endswith("_alt2") else "realized"


def compare_projected_deaths(
    people: pd.DataFrame, *, deaths_are: str, chances_from: tuple[str, ...]
) -> ProjectedDeathsCheck:
    """Set ``people``'s deaths beside those that each reference gives.

    ``people`` has the columns ``year``, ``sex``, ``age``, ``people`` and
    ``deaths``, one row for each cell.  ``deaths_are`` says whether the
    deaths were "drawn" or are "expected" ones.  ``chances_from`` names every
    source of the projection's own chances: ``trustees_2026``, ``nchs`` or
    ``other``.  Neither has a default, because nothing in the table shows it.
    """
    kind = _name(deaths_are, DEATHS_ARE)
    if kind is None:
        _refuse_unnamed("deaths_are", DEATHS_ARE)
    if not isinstance(chances_from, (tuple, list)) or not chances_from:
        _refuse_unnamed("chances_from", CHANCE_SOURCES)
    sources = tuple(_name(source, CHANCE_SOURCES) for source in chances_from)
    if None in sources:
        _refuse_unnamed("chances_from", CHANCE_SOURCES)

    table = _checked_people(people)
    bands: list[tuple[Any, ...]] = []
    left_out: list[tuple[Any, ...]] = []
    for reference in REFERENCES:
        for (year, sex), rows in table.groupby(["year", "sex"], sort=True):
            key = (reference, int(year), sex)
            age = rows["age"].to_numpy()
            count = rows["people"].to_numpy()
            deaths = rows["deaths"].to_numpy()

            nchs = reference == "nchs"
            no_table = nchs and year not in NCHS_PATHS
            why = np.select(
                [
                    np.full(len(rows), no_table),
                    age == 0,
                    nchs & (age > NCHS_LAST_AGE),
                ],
                LEFT_OUT_REASONS,
                default="",
            )
            for reason in LEFT_OUT_REASONS:
                here = why == reason
                if here.any():
                    sums = (count[here].sum(), deaths[here].sum())
                    left_out.append((*key, reason, *map(float, sums)))

            chance = published_chances(*key)
            expected = count * chance[np.minimum(age, AGES - 1)]
            standing = _standing(int(year), sex)
            for first, last in BANDS:
                here = (why == "") & (age >= first)
                if last is not None:
                    here &= age <= last
                if not here.any():
                    continue
                died = float(deaths[here].sum())
                due = float(expected[here].sum())
                percent = 100 * (died / due - 1) if due > 0 else np.nan
                alive = float(count[here].sum())
                bands.append(
                    (*key, first, last, alive, died, due, percent, standing)
                )
    frame = pd.DataFrame(bands, columns=list(_BAND_COLUMNS))
    return ProjectedDeathsCheck(
        bands=frame.astype({"last_age": "Int64"}),
        left_out=pd.DataFrame(left_out, columns=list(_LEFT_OUT_COLUMNS)),
        deaths_are=kind,
        chances_from=sources,
    )


def _records(table: pd.DataFrame) -> list[dict[str, Any]]:
    """A table's rows with plain Python values; missing becomes ``None``."""
    return [
        {
            name: None if pd.isna(value) else value
            for name, value in row.items()
        }
        for row in table.astype(object).to_dict("records")
    ]


def as_record(check: ProjectedDeathsCheck) -> dict[str, Any]:
    """The check as plain JSON values.

    For
    :func:`populace_dynamics.harness.m6_reporting.build_mortality_anchor_disclosure`,
    whose own text always says that the deaths rest on NCHS.
    ``chances_from`` here says what's true.
    """
    if not isinstance(check, ProjectedDeathsCheck):
        raise DeathCheckRefused("value_unusable", "check", "not a check")
    return {
        "label": LABEL,
        "deaths_are": check.deaths_are,
        "chances_from": list(check.chances_from),
        "bands": _records(check.bands),
        "left_out": _records(check.left_out),
    }
