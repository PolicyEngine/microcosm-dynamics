import time

import numpy as np
import pandas as pd

from populace_dynamics import labor_alignment as la
from populace_dynamics.open_population.conventions import (
    ConventionSource,
    ConventionStatus,
)

rng = np.random.default_rng(1)
n = 200_000
table = pd.DataFrame(
    {
        "person_id": rng.permutation(n),
        "stratum": rng.choice(["men", "women"], n),
        "weight": rng.lognormal(7, 1, n),
        "standing": "drawn",
        "chance": rng.random(n),
        "uniform": rng.random(n),
        "pay": rng.lognormal(10.5, 1, n),
    }
)
source = ConventionSource("invented", ConventionStatus.INVENTED)
half = table.weight.groupby(table.stratum).sum() * 0.55
targets = la.LaborTargets(
    tuple(la.PeopleTarget(2026, s, float(half[s]), 1000.0, None) for s in half.index),
    (la.PayTarget(2026, 60_000.0, 0.01, None),),
    source,
)
begin = time.time()
result = la.align_year(table, year=2026, targets=targets)
print("align_year", n, "people:", round(time.time() - begin, 1), "s")
pay = result.people.set_index("person_id").pay_before[table.person_id].to_numpy()
frame = table[["person_id", "weight"]].assign(earnings=pay, gen_earn_w2=pay, gen_earn_w4=0.0)
begin = time.time()
la.write_back(frame, result, factor_in_state=True)
print("write_back:", round(time.time() - begin, 1), "s")
print(result.factor, result.average_final, len(result.moved))
print(result.lines.T)
