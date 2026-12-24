"""The deaths of one projected year, with official chances by age and sex.

:func:`death_step` fills the loop's first slot, ``PeriodModules.mortality``.
It gives ``apply_di_aware_mortality`` the chances of
:class:`~populace_dynamics.from_2024.yearly_tables.YearlyTables`, in cells of
one year of age and one sex, with people counted by their ``weight``.

**Age and year.** The slot comes before the one that ages people, so in the
step for 2025 a row still has the age reached by 31 December 2024. The
chance is that of dying in 2025 for somebody of that age, from the table of
2025. A child born in 2025 enters after this slot and first meets it in
2026, so deaths between birth and 31 December are never drawn: about 5 of
every 1,000 newborn children in the published tables.

**Disabled workers** keep their own rates, those of Actuarial Study No. 118
for 1996 to 2000, moved to the projected year in proportion to everybody's
chance. The study counts age from the last birthday before the entitlement,
so its rates are for people who are half a year past a birthday on average.
This year's chance is for the same half year, and :func:`death_step` puts the
table of 2000 that it is divided by there too. Dividing by that table's
probabilities at exact age would make disabled workers of 60 die about 5
percent too often. Under ``post_conversion_mortality="di_origin"``, people
who went from disability to retirement benefits count as disabled here.

**Everybody else.** The table counts all deaths, those of disabled workers
included. So the chances of all others in a cell are multiplied by one
factor, which keeps the cell's expected deaths at chance times weight.

**When a cell can't be balanced.** Two things can go wrong. The column
``unmatched_deaths`` of the cell log holds what is over or missing, and a
``RuntimeWarning`` names the cells.

* The disabled workers alone account for more deaths than the table gives.
  ``apply_di_aware_mortality`` then sets the chance of everybody else in the
  cell to zero, and the cell has too many deaths.
* The disabled workers' chance is below the table's, and nobody else with a
  weight is in the cell, or the others would need a chance above one. The
  cell then has too few. ``apply_di_aware_mortality`` says nothing about it.
  The default rates never lead to this: at every adult age the study's rate
  is above the chance in the table of 2000.

Neither is made up for at another age.
"""

from __future__ import annotations

import warnings
from collections.abc import MutableMapping
from dataclasses import replace
from functools import partial

import numpy as np
import pandas as pd

from populace_dynamics.engine.di_entitlement import apply_di_aware_mortality
from populace_dynamics.engine.di_entitlement_rates import (
    SINGLE_YEAR_AGE_BANDS,
    DIEntitlementRates,
)
from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.from_2024.yearly_tables import (
    YearlyTables,
    chance_of_death,
)

__all__ = ["death_step"]

#: Expected deaths this small a share of a cell's weight are rounding.
_ROUNDING = 1e-9


def _years_left(context: PeriodContext) -> range:
    """The year of this step and the later years of the same run."""
    left = 0
    if context.rng_registry is not None:
        left = context.rng_registry.n_periods - context.period_index
    return range(context.year, context.year + left + 1)


def _chances(
    frame: pd.DataFrame, context: PeriodContext, *, tables: YearlyTables
) -> np.ndarray:
    age = context.year - 1 - frame["birth_year"].to_numpy(dtype=np.int64)
    return tables.death_rates(context.year, age, frame["sex"].to_numpy())


def _half_a_year_on(rates: DIEntitlementRates) -> DIEntitlementRates:
    """The same rates, over the base table's chances from 31 December.

    ``f0`` reaches only age 0, where nobody is a disabled worker.
    """
    base = [
        chance_of_death(q, f0=0.5) for q in rates.population_reference_death
    ]
    return replace(rates, population_reference_death=np.array(base))


def _warn_of_missing_deaths(year: int, cells: pd.DataFrame) -> None:
    short = cells[cells["unmatched_deaths"] < -_ROUNDING * cells["weight"]]
    if short.empty:
        return
    named = ", ".join(
        f"{row.sex} {row.band_lower}" for row in short.itertuples()
    )
    warnings.warn(
        f"{year}: expected deaths are {-short['unmatched_deaths'].sum():.6g} "
        f"short of the table in {len(short)} cell(s) of age and sex "
        f"({named}): their disabled workers' chance is below the table's, "
        "and the others can't make up for it",
        RuntimeWarning,
        stacklevel=3,
    )


def death_step(
    frame: pd.DataFrame,
    context: PeriodContext,
    rng: np.random.Generator,
    *,
    tables: YearlyTables,
    rates: DIEntitlementRates,
    death_log: MutableMapping[int, pd.DataFrame] | None = None,
    cell_log: MutableMapping[int, pd.DataFrame] | None = None,
) -> pd.DataFrame:
    """Draw the year's deaths and return the survivors.

    The survivors come in the order of ``person_id``, with the columns and
    weights they had. ``rates`` comes from ``load_di_entitlement_rates``. The
    frame needs the columns of ``prepare_opening_di_state`` and ``weight``.

    ``death_log[year]`` gets a row for each death, and ``cell_log[year]`` one
    for each age and sex, as ``apply_di_aware_mortality`` writes them, plus
    ``unmatched_deaths``: the cell's expected deaths less the table's. The
    cell of age 120 holds everybody from 120 up.

    The run stops in its first year if ``tables`` lack a death probability for
    any of its years.

    **Who draws what.** In the loop each person has a random number of their
    own for the year, picked by the rank of ``person_id`` among everybody who
    starts the run or is scheduled to enter it, followed by the children born
    in it. So the order of rows changes nothing. Somebody added with the
    highest number changes no other draw except those of children born later;
    a lower number moves the rank, and so the draw, of everybody above it.
    The chances aren't as separate as the draws: in a cell with disabled
    workers, each person's weight and status move the factor for the others.
    """
    if rates.spec.non_di_mortality != "net_of_di_origin":
        raise ValueError(
            "the deaths of an age and sex match the table only under "
            "non_di_mortality='net_of_di_origin'"
        )
    tables.require(_years_left(context), only=("death_rate",))
    year, logged = int(context.year), {}
    survivors = apply_di_aware_mortality(
        frame,
        context,
        rng,
        population_model=partial(_chances, tables=tables),
        rates=_half_a_year_on(rates),
        death_log=death_log,
        population_age_bands=SINGLE_YEAR_AGE_BANDS,
        weight_column="weight",
        cell_log=logged,
    )
    cells = logged[year]
    cells["unmatched_deaths"] = (
        cells["expected_deaths_applied"]
        - cells["expected_deaths_population_model"]
    )
    _warn_of_missing_deaths(year, cells)
    if cell_log is not None:
        cell_log[year] = cells
    return survivors
