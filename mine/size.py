"""How long a record of 20,000 invented people over 21 years takes."""

import time

import numpy as np
import pandas as pd

from populace_dynamics.earnings_recorder import EarningsHistory, labor_rows

people = 20_000
rng = np.random.default_rng(0)


def frame(year):
    pay = rng.uniform(0, 90_000, people) * (rng.random(people) < 0.7)
    return pd.DataFrame(
        {
            "person_id": np.arange(people, dtype=np.int64),
            "year": np.full(people, year, dtype=np.int64),
            "age": np.full(people, 40, dtype=np.int64),
            "weight": np.arange(people) + 0.5,
            "earnings": pay,
            "earnings_domain": True,
        }
    )


def timed(name, call):
    start = time.perf_counter()
    result = call()
    print(f"{name}: {time.perf_counter() - start:.1f} s")
    return result


def record():
    history = EarningsHistory.start(labor_rows(frame(2010)), run_id="size")
    for year in range(2011, 2031):
        history = history.append(labor_rows(frame(year)), year=year)
    return history


history = timed("21 years written", record)
timed("counts", history.counts)
timed("table", history.table)
text = timed("to_json", history.to_json)
print(f"text: {len(text) / 1e6:.0f} MB")
again = timed("from_json", lambda: EarningsHistory.from_json(text))
