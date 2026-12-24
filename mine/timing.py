"""How long one amount takes for 100,000 units in 60 groups."""

import time

import numpy as np
import pandas as pd

from populace_dynamics.income_resources.rank_ageing import (
    RankedAmount,
    age_amounts,
    fit_ranks,
)

rng = np.random.default_rng(1)
size = 100_000
start = pd.DataFrame(
    {
        "id": np.arange(size),
        "group": [f"g{n}" for n in rng.integers(0, 60, size)],
        "weight": rng.lognormal(7, 1, size),
        "wealth": np.where(
            rng.random(size) < 0.3, 0, rng.lognormal(10, 2, size)
        ),
        "draw": rng.random(size),
    }
)
index = {2022: 1.0, 2030: 1.2}
clock = time.perf_counter()
ranks = fit_ranks(
    start,
    key="id",
    amounts=(RankedAmount("wealth", "draw", 2022, index),),
    totals={},
    min_known=30,
)
fitted = time.perf_counter()
aged = age_amounts(ranks, start.assign(changed=False), 2022)
print(f"fit {fitted - clock:.2f} s, age {time.perf_counter() - fitted:.2f} s")
assert (aged.amounts["wealth"] == start["wealth"]).all()
print("every amount comes back exactly for uneven weights")
