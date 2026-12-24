"""Deaths of invented people from 2024 to 2027, in the gate's loop.

INVENTED PEOPLE. The deaths step is the package's own, with the published
tables. In every other slot but ageing, nothing happens. Usage:

    zsh -f py.zsh example.py
"""

import warnings
from functools import partial
from types import SimpleNamespace

import numpy as np
import pandas as pd

from populace_dynamics.engine.di_entitlement import prepare_opening_di_state
from populace_dynamics.engine.di_entitlement_rates import (
    load_di_entitlement_rates,
)
from populace_dynamics.engine.loop import PeriodModules
from populace_dynamics.engine.steps import advance_age
from populace_dynamics.from_2024.deaths import death_step
from populace_dynamics.from_2024.yearly_tables import (
    MissingFigureError,
    YearlyTables,
)
from populace_dynamics.open_population.exits import no_marital_transitions
from populace_dynamics.open_population.gates import GateRunRequest, run_gate

START, END, PEOPLE = 2024, 2027, 3000


def invented_people(seed: int = 1) -> pd.DataFrame:
    """Ages 0 to 100; of those from 25 to 64, one in twenty is disabled."""
    rng = np.random.default_rng(seed)
    share = np.minimum(1.0, 1.0 - (np.arange(101) - 60) / 45)
    age = rng.choice(101, PEOPLE, p=share / share.sum())
    working = (age >= 25) & (age < 65)
    return pd.DataFrame(
        {
            "person_id": np.arange(1, PEOPLE + 1),
            "year": START,
            "age": age,
            "sex": rng.choice(["female", "male"], PEOPLE),
            "birth_year": START - age,
            "weight": rng.uniform(50_000, 150_000, PEOPLE).round(),
            "di_entitled": working & (rng.random(PEOPLE) < 0.05),
        }
    )


def nothing(frame, context, *rest):
    """A slot in which nothing happens."""
    return frame


def main() -> None:
    tables = YearlyTables.published(
        SimpleNamespace(
            wage_base={2024: 168_600.0, 2025: 176_100.0, 2026: 184_500.0},
            pe_us_revision="typed in this example",
        )
    )
    try:
        tables.require(range(START, END + 1))
    except MissingFigureError as error:
        print("The tables refuse a run that needs every figure:", error)
    rates = load_di_entitlement_rates()
    deaths, cells = {}, {}
    modules = PeriodModules(
        initialize=partial(
            prepare_opening_di_state,
            rates=rates,
            fra_schedule=lambda birth_year: 804,
        ),
        mortality=partial(
            death_step,
            tables=tables,
            rates=rates,
            death_log=deaths,
            cell_log=cells,
        ),
        aging=advance_age,
        marital_core=no_marital_transitions,
        fertility=nothing,
        disability=nothing,
        earnings=nothing,
        claiming=nothing,
        household_composition=nothing,
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        result = run_gate(
            invented_people(),
            modules,
            GateRunRequest(horizon=END, start_year=START),
        )
    print("\nWeighted deaths of", PEOPLE, "invented people, in thousands")
    print("year  table  expected   drawn  people  cells over  over by")
    slices = result.projection.slices
    for before, year in zip(slices, cells, strict=False):
        weight = before.set_index("person_id")["weight"]
        cell, gone = cells[year], deaths[year]["person_id"]
        over = cell[cell["infeasible"]]
        print(
            f"{year}"
            f"{cell['expected_deaths_population_model'].sum() / 1e3:7.0f}"
            f"{cell['expected_deaths_applied'].sum() / 1e3:10.0f}"
            f"{weight[gone].sum() / 1e3:8.0f}"
            f"{len(gone):8d}"
            f"{len(over):7d} of {len(cell)}"
            f"{over['unmatched_deaths'].sum() / 1e3:8.1f}"
        )
    print("\nWarnings:")
    for item in caught:
        print("-", str(item.message)[:150])


if __name__ == "__main__":
    main()
