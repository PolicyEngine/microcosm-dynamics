"""The model's death rates for disabled workers beside published deaths.

A report, without pass or fail.  It takes Social Security's published rolls
of disabled workers, gives them the death rates that a projection uses, and
sets the deaths that follow beside the deaths of workers in Table 50 of the
Annual Statistical Report on the Social Security Disability Insurance
Program for 2007, 2008 and 2023.

**The rolls** (:func:`read_rolls`) are Table 19's: disabled workers in
current payment in December, by sex and eight age groups.  The oldest group
runs from 60 to full retirement age (42 U.S.C. 416(l)), so its last age
depends on the December.  In 2006 it is 65: people of that age were born in
1941, with a full retirement age of 65 years and 8 months.  In 2022 it is
66: people of that age were born in 1956, with 66 years and 4 months.

**Two rates** (:func:`death_rates`):

* ``study``: Actuarial Study No. 118's rates by age and sex, for 1996 to
  2000, as :mod:`populace_dynamics.engine.di_entitlement_rates` holds them.
* ``moved``: what a projection applies by default, the study's rate times
  everybody's chance of dying in the year over that of 2000.

**One footing.**  A chance of dying within a year at age x can be for people
exactly x years old (``exact_age``), or for people of age x on 31 December,
who are half a year older on average (``last_birthday``).  Both of
everybody's chances in ``moved`` have to be on the same one, or half a
year's aging would pass for a change since 2000.  The caller names the
footing of each table, and a mix is refused as ``footing_differs``.  The
table of 2000 that the rates hold is by exact age; to compare at the last
birthday, the caller passes in a converted one.

**Two counts**, because Table 50 counts a year's deaths: the December
before, whom a projection's step meets, and the mean of the two Decembers.
Both take the year's own rates.

**Three sums**, because Table 19 has no single ages: ``expected`` takes the
mean of the rates at a group's ages, and ``lowest`` and ``highest`` take the
lowest and the highest of them.

**What it can't show.**  Table 19 counts people in current payment, and
Table 50 may include people whose benefits were suspended.  ``moved`` sets
a population's chances over those of a National Center for Health Statistics
table of 2000.  Another source's differ even for that year: the Trustees'
chances of 2000 give 1.8 percent fewer deaths than ``study`` on the rolls of
December 2007.  No rate is fitted here, and rates that were fitted to Table
50 are refused.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from populace_dynamics.engine.di_entitlement_rates import (
    SEXES,
    SINGLE_YEAR_AGE_BANDS,
    DIEntitlementRates,
)
from populace_dynamics.projected_deaths_check import (
    _WHOLE,
    DeathCheckRefused,
    _has_items,
    _name,
    _number,
    _whole_number,
)

__all__ = [
    "AGE_GROUPS",
    "ASR_2008_PATH",
    "ASR_2023_PATH",
    "COUNTS",
    "DeathCheckRefused",
    "DisabledWorkerDeathsCheck",
    "FOOTINGS",
    "LAST_AGE_BEFORE_RETIREMENT",
    "RATES",
    "Rolls",
    "YEARS",
    "compare_disabled_worker_deaths",
    "death_rates",
    "read_rolls",
]

_ROOT = Path(__file__).resolve().parents[2]
ASR_2008_PATH = _ROOT / "data" / "external" / "di_asr_2008" / "tables.json"
ASR_2023_PATH = _ROOT / "data" / "external" / "di_asr_2023" / "tables.json"

YEARS = (2007, 2008, 2023)
RATES = ("study", "moved")
COUNTS = ("december_before", "year_average")
FOOTINGS = ("exact_age", "last_birthday")

#: Table 19's age groups, as it names them.
AGE_GROUPS = (
    "Under 30",
    "30–34",
    "35–39",
    "40–44",
    "45–49",
    "50–54",
    "55–59",
    "60–FRA",
)
#: The last age before full retirement age in each December that the tables
#: here cover.  42 U.S.C. 416(l): 65 years and 8 months for people born in
#: 1941, 65 and 10 for 1942, 66 for 1943 to 1954, 66 and 4 for 1956 and 66
#: and 6 for 1957.
LAST_AGE_BEFORE_RETIREMENT = {2006: 65, 2007: 65, 2008: 65, 2022: 66, 2023: 66}

#: A printed count or share: digits, with commas at the thousands or none.
_PRINTED = re.compile(r"(\d+|\d{1,3}(,\d{3})+)(\.\d+)?")
#: Printed shares have one decimal, so eight of them miss 100 by little.
_SHARES_ADD_UP_TO = (99.5, 100.5)
#: The headings of the 2023 report's tables, as they stand.  In Table 19 the
#: third one spans "Total, all ages" and the eight age groups below it.
_TABLE_19_HEADING = (
    "Year",
    "Number (thousands)",
    "Percentage distribution",
    "Average age",
)
_TABLE_19_CELLS = len(_TABLE_19_HEADING) + len(AGE_GROUPS)
#: In Table 50 the third heading spans the first four names of the line
#: below, and the fifth spans the other three.
_TABLE_50_HEADING = (
    "Reason for termination",
    "All beneficiaries",
    "Workers and nondisabled dependents",
    "Widow(er)s",
    "Adult children of—",
)
_TABLE_50_BELOW = (
    "Workers",
    "Spouses",
    "Children under age 18",
    "Students aged 18–19",
    "Retired workers",
    "Deceased workers",
    "Disabled workers",
)
_TABLE_50_CELLS = len(_TABLE_50_HEADING) - 2 + len(_TABLE_50_BELOW)
_SEX_NAMES = {"male": "men", "female": "women"}
_CELL_KEY = (
    "year",
    "rate",
    "count",
    "sex",
    "group",
    "first_age",
    "last_age",
)
_SUMS = ("people", "expected", "lowest", "highest")
_BESIDE = ("published", "percent", "percent_lowest", "percent_highest")


@dataclass(frozen=True, eq=False)
class Rolls:
    """Disabled workers in current payment, and workers' deaths.

    ``people[december, sex]`` has the eight counts of :data:`AGE_GROUPS`,
    ``deaths[year]`` is the published number of workers whose benefits ended
    by death in the year, both sexes together, and ``sources`` names the
    files with their hashes.
    """

    people: Mapping[tuple[int, str], np.ndarray]
    deaths: Mapping[int, float]
    sources: Mapping[str, Any]


@dataclass(frozen=True, eq=False)
class DisabledWorkerDeathsCheck:
    """The deaths that two rates give for the rolls, and the published ones.

    ``cells`` has ``people``, ``expected``, ``lowest`` and ``highest`` by
    ``year``, ``rate``, ``count``, ``sex`` and age ``group`` (``first_age``,
    ``last_age``).  ``totals`` adds up the sexes and groups, as Table 50
    does.  Beside its ``published`` deaths, ``percent`` is
    ``100 * (expected / published - 1)``, and ``percent_lowest`` and
    ``percent_highest`` likewise; they are missing where ``published`` is 0.
    ``population_name`` says whose chances moved the study's rates, and
    ``footing`` which of :data:`FOOTINGS` they and those of 2000 are on.
    """

    cells: pd.DataFrame
    totals: pd.DataFrame
    population_name: str
    footing: str


# --- the published tables -----------------------------------------------


def _changed(cell: Any, detail: str) -> DeathCheckRefused:
    return DeathCheckRefused("table_changed", cell, detail)


def _printed_number(value: Any, cell: Any) -> float:
    """A printed count or share, such as "3,774" or 28.6."""
    if not _PRINTED.fullmatch(str(value).strip()):
        raise _changed(cell, f"{value!r} isn't a count or a share")
    return float(str(value).replace(",", ""))


def _by_group(
    thousands: Any, shares: Sequence[Any], cell: tuple[int, str]
) -> np.ndarray:
    """People in each age group, from Table 19's total and percentages."""
    if len(shares) != len(AGE_GROUPS):
        raise _changed(cell, f"{len(shares)} shares, not {len(AGE_GROUPS)}")
    percent = np.array([_printed_number(share, cell) for share in shares])
    total = float(percent.sum())
    low, high = _SHARES_ADD_UP_TO
    if not low <= round(total, 6) <= high:
        raise _changed(cell, f"the shares add up to {total:.1f}")
    people = 1000.0 * _printed_number(thousands, cell) * percent / total
    people.setflags(write=False)
    return people


def _read(path: Path, name: str, argument: str) -> tuple[Any, dict[str, str]]:
    if not isinstance(path, (str, os.PathLike)):
        raise DeathCheckRefused("value_unusable", argument, "not a path")
    raw = Path(path).read_bytes()
    try:
        file = Path(path).resolve().relative_to(_ROOT).as_posix()
    except ValueError:
        file = Path(path).name
    try:
        tables = json.loads(raw)
    except ValueError as error:
        raise _changed(file, "the file isn't JSON") from error
    source = {
        "file": file,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "tables": name,
    }
    return tables, source


def _rolls_2008(tables: Any) -> tuple[dict, dict]:
    people, deaths = {}, {}
    try:
        table = tables["asr"]["2008"]["stock_distribution"]
        if tuple(table["age_groups"]) != AGE_GROUPS:
            raise _changed("Table 19", "other age groups")
        for december in (2006, 2007, 2008):
            for sex in SEXES:
                row = table[_SEX_NAMES[sex]][str(december)]
                cell = (december, sex)
                shares = row["percent"]
                people[cell] = _by_group(row["number_thousands"], shares, cell)
        for year in (2007, 2008):
            reasons = tables["asr"][str(year)][
                "terminations_workers_by_reason"
            ]
            deaths[year] = _printed_number(reasons["death"], year)
    except (KeyError, TypeError) as error:
        raise _changed("the 2008 report", f"no {error}") from error
    return people, deaths


def _one_line(lines: list[list[str]], first: str, cell: Any) -> list[str]:
    """The one line whose first cell is ``first``."""
    found = [cells for cells in lines if cells[0] == first]
    if len(found) != 1:
        raise _changed(cell, f"{len(found)} lines {first!r}")
    return found[0]


def _need_cells(row: list[str], number: int, cell: Any) -> None:
    """Refuse a row that is shorter or longer than its table's heading.

    With a cell gone, the one behind it would stand in its place.
    """
    if len(row) != number:
        raise _changed(cell, f"{len(row)} cells, not {number}")


def _lines(tables: Any, name: str) -> list[list[str]]:
    try:
        lines = tables[name]["tsv"].split("\n")
    except (AttributeError, KeyError, TypeError) as error:
        raise _changed(name, "no such table") from error
    return [line.split("\t") for line in lines]


def _rolls_2023(tables: Any) -> tuple[dict, dict]:
    people = {}
    lines = _lines(tables, "Table 19")
    if tuple(_one_line(lines, "Year", "Table 19")) != _TABLE_19_HEADING:
        raise _changed("Table 19", "another heading")
    header = _one_line(lines, "Total, all ages", "Table 19")
    # "35–39 a" carries a footnote.
    if tuple(name.removesuffix(" a") for name in header[1:]) != AGE_GROUPS:
        raise _changed("Table 19", "other age groups")
    headings = [i for i, cells in enumerate(lines) if cells[0] == ""]
    for sex in SEXES:
        heading = ["", _SEX_NAMES[sex].capitalize()]
        starts = [i for i in headings if lines[i] == heading]
        if len(starts) != 1:
            raise _changed(
                "Table 19", f"{len(starts)} headings {heading[1]!r}"
            )
        later = [i for i in headings if i > starts[0]]
        section = lines[starts[0] : later[0] if later else None]
        for december in (2022, 2023):
            cell = (december, sex)
            row = _one_line(section, str(december), cell)
            _need_cells(row, _TABLE_19_CELLS, cell)
            people[cell] = _by_group(row[1], row[3:11], cell)

    lines = _lines(tables, "Table 50")
    header = _one_line(lines, "Reason for termination", "Table 50")
    row = _one_line(lines, "Death of beneficiary", "Table 50")
    below = lines[lines.index(header) + 1 :][:1]
    if tuple(header) != _TABLE_50_HEADING or below != [[*_TABLE_50_BELOW]]:
        raise _changed("Table 50", "another heading")
    _need_cells(row, _TABLE_50_CELLS, "Table 50")
    # The third cell stands under "Workers", the first name below.
    return people, {2023: _printed_number(row[2], 2023)}


def read_rolls(
    *, path_2008: Path = ASR_2008_PATH, path_2023: Path = ASR_2023_PATH
) -> Rolls:
    """Read the rolls and the workers' deaths from the committed tables.

    The Decembers of 2006, 2007 and 2008 come from Table 19 in the report
    for 2008, and the deaths of 2007 and 2008 from Table 50 in each year's
    own report.  Both Decembers and the deaths of 2023 come from the report
    for 2023.  There, another heading over a table is refused, and so is a
    row taken from it with more or fewer cells than the heading has columns.
    """
    tables_2008, source_2008 = _read(
        path_2008,
        "Table 19 for 2008; Table 50 for 2007 and 2008",
        "path_2008",
    )
    tables_2023, source_2023 = _read(
        path_2023, "Tables 19 and 50 for 2023", "path_2023"
    )
    people, deaths = _rolls_2008(tables_2008)
    people_2023, deaths_2023 = _rolls_2023(tables_2023)
    return Rolls(
        people=people | people_2023,
        deaths=deaths | deaths_2023,
        sources={"di_asr_2008": source_2008, "di_asr_2023": source_2023},
    )


# --- rates --------------------------------------------------------------


def _refuse_other_rates(rates: DIEntitlementRates) -> None:
    if not isinstance(rates, DIEntitlementRates):
        raise DeathCheckRefused("value_unusable", "rates", "not the rates")
    spec = rates.spec
    if spec.termination_basis != "attained_age":
        raise DeathCheckRefused(
            "needs_award_years",
            "termination_basis",
            "rates by age at award and duration, which the rolls don't have",
        )
    if spec.death_level != "as118_published":
        raise DeathCheckRefused(
            "level_fitted_to_deaths",
            "death_level",
            "rates fitted to Table 50 would be compared with themselves",
        )


def _refuse_what_stands_alone(
    footings: Mapping[str, Any], population_2000: Any, sex: str
) -> None:
    """Without the year's chances, nothing may be said about chances.

    A footing is looked at one by one, because an array compares its items
    and a missing value's comparison is neither true nor false.
    """
    for name, footing in footings.items():
        if footing is not None and not isinstance(footing, str):
            raise DeathCheckRefused(
                "footing_not_named", name, f"must be in {FOOTINGS}"
            )
    if population_2000 is not None or any(
        footing is not None for footing in footings.values()
    ):
        raise DeathCheckRefused(
            "population_missing", (sex,), "a footing or a table of 2000 alone"
        )


def _refuse_mixed_footings(
    population_footing: Any, footing_2000: Any, *, own_table: bool
) -> str:
    """The one footing of both; two that differ or aren't named are refused."""
    population_footing = _name(population_footing, FOOTINGS)
    footing_2000 = _name(footing_2000, FOOTINGS)
    for name, footing in (
        ("population_footing", population_footing),
        ("footing_2000", footing_2000),
    ):
        if footing is None:
            raise DeathCheckRefused(
                "footing_not_named", name, f"must be in {FOOTINGS}"
            )
    if population_footing != footing_2000:
        raise DeathCheckRefused(
            "footing_differs",
            "population_footing",
            f"the year's chances are by {population_footing}, those of 2000 "
            f"by {footing_2000}",
        )
    if not own_table and footing_2000 != "exact_age":
        raise DeathCheckRefused(
            "footing_differs",
            "footing_2000",
            "the table of 2000 inside the rates is by exact_age: pass in a "
            "converted one as population_2000",
        )
    return footing_2000


def _by_position(
    values: Any,
    reason: str,
    cell: Any,
    number: Callable[[Any], float] = _number,
) -> np.ndarray:
    """A row of numbers as new floats, missing where there is none.

    What stands behind a mask is missing.  Text, a yes or a length of time
    is no number.  A series whose labels aren't 0, 1, 2 and so on is
    refused, because its places and its labels tell two different stories.
    So is one with a missing label.
    """
    if isinstance(values, (str, bytes, Mapping, set, frozenset)) or not (
        _has_items(values)
    ):
        raise DeathCheckRefused(reason, cell, "a row of numbers is needed")
    if isinstance(values, pd.Series):
        # A missing label becomes NaN here, which equals no place.
        labels = [_whole_number(label) for label in values.index]
        if labels != list(range(len(values))):
            raise DeathCheckRefused(
                reason, cell, "labels other than 0, 1, 2 ..."
            )
    if getattr(values, "ndim", 1) != 1:
        raise DeathCheckRefused(reason, cell, "one row of numbers is needed")
    return np.array([number(value) for value in values], dtype=np.float64)


def _chances(population: Any, cell: tuple[Any, ...]) -> np.ndarray:
    """Everybody's chances by age from 0, each missing or from 0 to 1."""
    chances = _by_position(population, "population_missing", cell)
    outside = np.flatnonzero(
        ~np.isnan(chances) & ~((chances >= 0) & (chances <= 1))
    )
    if len(outside):
        raise DeathCheckRefused(
            "population_missing",
            (*cell, int(outside[0])),
            "a chance outside 0 to 1",
        )
    return chances


def _population_at(
    chances: np.ndarray, ages: np.ndarray, cell: tuple[Any, ...]
) -> np.ndarray:
    """Everybody's chances at ``ages``."""
    for age in ages:
        if age >= len(chances) or np.isnan(chances[age]):
            raise DeathCheckRefused(
                "population_missing", (*cell, int(age)), "no chance"
            )
    return chances[ages]


def _rates_at(
    rates: DIEntitlementRates,
    sex: str,
    ages: np.ndarray,
    population: np.ndarray | None,
    population_2000: np.ndarray | None,
    cell: tuple[Any, ...],
) -> np.ndarray:
    index = np.full(len(ages), SEXES.index(sex))
    study = rates.reference_death_probability(ages, index)
    if population is None:
        return study
    now = _population_at(population, ages, cell)
    if population_2000 is None:
        then = rates.population_reference_probability(
            ages, index, age_bands=SINGLE_YEAR_AGE_BANDS
        )
    else:
        cell_2000 = (2000, sex)
        then = _population_at(population_2000, ages, cell_2000)
        if not then.all():
            raise DeathCheckRefused(
                "population_missing",
                (*cell_2000, int(ages[then == 0][0])),
                "a chance of 0, which nothing can be set over",
            )
    return np.minimum(study * now / then, 1.0)


def death_rates(
    rates: DIEntitlementRates,
    sex: str,
    ages: Sequence[int],
    population: Sequence[float] | np.ndarray | None = None,
    *,
    population_footing: str | None = None,
    footing_2000: str | None = None,
    population_2000: Sequence[float] | np.ndarray | None = None,
) -> np.ndarray:
    """A disabled worker's chance of dying within a year, at each of ``ages``.

    Ages are those reached on 31 December before the year.  Without
    ``population`` this is the study's rate, and a footing or a table of 2000
    without it is refused.  With it, everybody's chances
    of dying in the year by age from 0, it is the ``moved`` rate: the study's
    rate times ``population`` over the 2000 table, at most 1.

    ``population_footing`` and ``footing_2000`` then have to name one of
    :data:`FOOTINGS`, the same one.  ``population_2000`` is this sex's 2000
    table by age from 0; without it, the one inside ``rates`` counts, which
    is by exact age.  With that table and a population model of single ages,
    :func:`populace_dynamics.engine.di_entitlement.apply_di_aware_mortality`
    applies the ``moved`` rate by default.
    """
    _refuse_other_rates(rates)
    sex = _name(sex, SEXES)
    if sex is None:
        raise DeathCheckRefused("value_unusable", "sex", f"must be in {SEXES}")
    if isinstance(ages, pd.Series):
        ages = ages.array
    given = _by_position(ages, "value_unusable", "ages", _whole_number)
    if not given.size:
        raise DeathCheckRefused("nothing_given", "ages", "no age")
    fine = given >= 0
    if not fine.all():
        place = int(np.flatnonzero(~fine)[0])
        raise DeathCheckRefused(
            "value_unusable", ("ages", place), "not an age"
        )
    if population is not None:
        _refuse_mixed_footings(
            population_footing,
            footing_2000,
            own_table=population_2000 is not None,
        )
        population = _chances(population, (sex,))
        if population_2000 is not None:
            population_2000 = _chances(population_2000, (2000, sex))
    else:
        _refuse_what_stands_alone(
            {
                "population_footing": population_footing,
                "footing_2000": footing_2000,
            },
            population_2000,
            sex,
        )
    return _rates_at(
        rates,
        sex,
        given.astype(np.int64),
        population,
        population_2000,
        (sex,),
    )


# --- the comparison -----------------------------------------------------


def _group_ages(december: int) -> list[tuple[int, int]]:
    """First and last age of each group of :data:`AGE_GROUPS`."""
    if december not in LAST_AGE_BEFORE_RETIREMENT:
        raise DeathCheckRefused(
            "december_missing",
            december,
            "no age groups for this December: the last one ends at full "
            "retirement age",
        )
    fives = [(first, first + 4) for first in range(30, 60, 5)]
    return [(18, 29), *fives, (60, LAST_AGE_BEFORE_RETIREMENT[december])]


def _people(rolls: Rolls, december: int, sex: str) -> np.ndarray:
    cell = (december, sex)
    if cell not in rolls.people:
        raise DeathCheckRefused("december_missing", cell, "no rolls")
    people = _by_position(rolls.people[cell], "value_unusable", cell)
    if people.shape != (len(AGE_GROUPS),):
        raise DeathCheckRefused(
            "value_unusable", cell, f"not {len(AGE_GROUPS)} age groups"
        )
    if not (np.isfinite(people) & (people >= 0)).all():
        raise DeathCheckRefused(
            "value_unusable", cell, "people missing, negative or infinite"
        )
    return people


def _sums(
    rolls: Rolls,
    rates: DIEntitlementRates,
    december: int,
    sex: str,
    population: np.ndarray | None,
    population_2000: np.ndarray | None,
    year: int,
) -> np.ndarray:
    """A row for each age group and a column for each of ``_SUMS``."""
    out = []
    people = _people(rolls, december, sex)
    for count, (first, last) in zip(
        people, _group_ages(december), strict=True
    ):
        ages = np.arange(first, last + 1)
        chance = _rates_at(
            rates, sex, ages, population, population_2000, (year, sex)
        )
        low, high = chance.min(), chance.max()
        # Rounding can put the mean of equal rates just past them.
        mean = np.clip(chance.mean(), low, high)
        out.append((count, count * mean, count * low, count * high))
    return np.array(out)


def _checked_years(years: Sequence[int]) -> list[int]:
    out: list[int] = []
    if not _has_items(years):
        raise DeathCheckRefused("value_unusable", "years", "not a sequence")
    for place, year in enumerate(years):
        if type(year) not in _WHOLE:
            raise DeathCheckRefused(
                "value_unusable", ("years", place), "not a year"
            )
        if int(year) in out:
            raise DeathCheckRefused("row_repeated", int(year), "given twice")
        out.append(int(year))
    if not out:
        raise DeathCheckRefused("nothing_given", "years", "no year")
    return out


def _published_deaths(rolls: Rolls, year: int) -> float:
    if year not in rolls.deaths:
        raise DeathCheckRefused("nothing_given", year, "no published deaths")
    deaths = _number(rolls.deaths[year])
    if not np.isfinite(deaths) or deaths < 0:
        raise DeathCheckRefused(
            "value_unusable", year, "deaths missing, negative or infinite"
        )
    return deaths


def _given_chances(tables: Any, key: Any, cell: tuple[int, str]) -> np.ndarray:
    """One of the caller's tables of chances, looked up once."""
    if not isinstance(tables, Mapping):
        raise DeathCheckRefused("population_missing", cell, "not a mapping")
    chances = tables.get(key)
    if chances is None:
        raise DeathCheckRefused("population_missing", cell, "no chances")
    return _chances(chances, cell)


def compare_disabled_worker_deaths(
    rolls: Rolls,
    rates: DIEntitlementRates,
    *,
    population: Mapping[tuple[int, str], Sequence[float] | np.ndarray],
    population_footing: str,
    population_name: str,
    footing_2000: str,
    population_2000: Mapping[str, Sequence[float] | np.ndarray] | None = None,
    years: Sequence[int] = YEARS,
) -> DisabledWorkerDeathsCheck:
    """Set the deaths that ``rates`` give for the rolls beside Table 50's.

    ``population[year, sex]`` holds everybody's chances of dying in ``year``
    by age from 0, and ``population_name`` says whose they are.
    ``population_footing`` is the footing of all of them, one of
    :data:`FOOTINGS`: "exact_age" for those of
    :func:`populace_dynamics.data.tr2026.death_probability`.

    ``footing_2000`` is the footing of the chances of 2000 and has to be the
    same.  Those inside ``rates`` are by exact age.  ``population_2000``
    replaces them with the caller's own, by sex and age from 0.
    """
    _refuse_other_rates(rates)
    if not isinstance(rolls, Rolls):
        raise DeathCheckRefused("value_unusable", "rolls", "not the rolls")
    for name in ("people", "deaths"):
        if not isinstance(getattr(rolls, name), Mapping):
            raise DeathCheckRefused("value_unusable", name, "not a mapping")
    if not isinstance(population_name, str) or not population_name.strip():
        raise DeathCheckRefused(
            "source_not_named", "population_name", "whose chances are they?"
        )
    footing = _refuse_mixed_footings(
        population_footing,
        footing_2000,
        own_table=population_2000 is not None,
    )
    # Read each table once: another look could give another answer.
    tables_2000 = dict.fromkeys(SEXES)
    if population_2000 is not None:
        tables_2000 = {
            sex: _given_chances(population_2000, sex, (2000, sex))
            for sex in SEXES
        }
    rows: list[tuple[Any, ...]] = []
    published: dict[int, float] = {}
    for year in _checked_years(years):
        groups = _group_ages(year - 1)
        _group_ages(year)
        published[year] = _published_deaths(rolls, year)
        tables = {
            sex: _given_chances(population, (year, sex), (year, sex))
            for sex in SEXES
        }
        for rate, sex in product(RATES, SEXES):
            chances = None if rate == "study" else tables[sex]
            before, after = (
                _sums(
                    rolls,
                    rates,
                    december,
                    sex,
                    chances,
                    tables_2000[sex],
                    year,
                )
                for december in (year - 1, year)
            )
            counts = (before, (before + after) / 2)
            for count, table in zip(COUNTS, counts, strict=True):
                for name, ages, sums in zip(
                    AGE_GROUPS, groups, table.tolist(), strict=True
                ):
                    rows.append((year, rate, count, sex, name, *ages, *sums))
    cells = pd.DataFrame(rows, columns=[*_CELL_KEY, *_SUMS])

    totals = []
    key = ["year", "rate", "count"]
    for (year, rate, count), part in cells.groupby(key, sort=False):
        sums = part[list(_SUMS)].to_numpy().sum(axis=0).tolist()
        deaths = published[year] or np.nan
        percents = [100 * (value / deaths - 1) for value in sums[1:]]
        totals.append((year, rate, count, *sums, published[year], *percents))
    return DisabledWorkerDeathsCheck(
        cells=cells,
        totals=pd.DataFrame(totals, columns=[*key, *_SUMS, *_BESIDE]),
        population_name=str.__str__(population_name),
        footing=footing,
    )
