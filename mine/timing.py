"""Time both calls on invented files with 80 replicate columns."""
import time

import numpy as np
import pandas as pd

from populace_dynamics.open_population import immigration_gate_cells as m
from populace_dynamics.open_population.acs_bridge import AttainedAgeRule
from populace_dynamics.open_population.acs_reader import (
    AcsYear,
    ReplicateDesign,
)
from populace_dynamics.open_population.conventions import (
    ConventionSource,
    ConventionStatus,
)

SOURCE = ConventionSource("invented", ConventionStatus.INVENTED)


def file(year, natives, recent):
    rng = np.random.default_rng(year)
    n = natives + recent
    foreign = np.arange(n) >= natives
    weight = rng.uniform(20, 300, n)
    frame = pd.DataFrame(
        {
            "household": np.arange(n),
            "person_number": 1,
            "person_weight": weight,
            "age": rng.integers(0, 95, n),
            "sex": rng.choice(["female", "male"], n),
            "nativity": np.where(foreign, "foreign_born", "native"),
            "citizenship": np.where(
                foreign, "not_a_citizen", "citizen_by_birth"
            ),
            "entry_year": pd.array(
                np.where(foreign, year, None), dtype="Int64"
            ),
        }
    )
    columns = weight[:, None] * rng.uniform(0.5, 1.5, (n, 80))
    return AcsYear(year, frame, columns, ReplicateDesign(80, 0.05, SOURCE))


rule = m.ImmigrationCellRule(
    1,
    (0, 18, 25, 35, 45, 65),
    (("age", "sex"), ("sex", "citizenship")),
    m.Pooling.SUM_OF_WEIGHTS,
    30,
    0.3,
    (),
    SOURCE,
)
ages = AttainedAgeRule(7, 1, 0.5, 0, SOURCE)
files = [file(year, 100_000, 15_000) for year in range(2010, 2013)]
start = time.perf_counter()
plan = m.plan_cells(
    tuple(files[:2]), rule, age_rule=ages, seeds=tuple(range(11))
)
middle = time.perf_counter()
m.add_later_year(plan, files[2], recorded_sha256=plan.sha256)
print(
    "two donor years, 115,000 people each, 11 seeds:",
    round(middle - start, 1),
    "s; the later year:",
    round(time.perf_counter() - middle, 1),
    "s;",
    len(plan.cells),
    "cells,",
    len(plan.values),
    "values",
)
