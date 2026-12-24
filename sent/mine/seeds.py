"""Drawn deaths: the project's own luck, then law.py with the same dead."""
import sys

if "--here" in sys.argv:
    import env
from functools import partial

import bridge
import drawn
import numpy as np

from populace_dynamics.engine.di_entitlement_rates import load_di_entitlement_rates
from populace_dynamics.from_2024.deaths import death_step
from populace_dynamics.from_2024.yearly_tables import YearlyTables

n = int(sys.argv[1])
chances = {(y, s): np.linspace(0.02, 0.3, 120) for y in bridge.YEARS for s in ("female", "male")}
step = partial(death_step, tables=YearlyTables.invented(death_probability=chances), rates=load_di_entitlement_rates())
rows = drawn.crowd(n, 77)


def go(table, **others):
    return drawn.quiet(table, drawn.RATES, None, drawn.WOMEN, drawn.MEN, drawn.chance, death_step=step, **others)


def equal(one, other):
    years = one.tables.keys() & other.tables.keys()
    return all(one.tables[y].equals(other.tables[y]) for y in years) and all(one.changes[y].equals(other.changes[y]) for y in years if y > 2024)


table, _ = bridge.start(rows, drawn.LEVEL)
runs, bad = {}, 0
for seed in (0, 1, 2**40):
    done = runs[seed] = go(table, seed=seed)
    ids = {y: set(t.person_id) for y, t in done.tables.items()}
    dead = {y: ids[y - 1] - ids[y] for y in bridge.YEARS}
    mine, changes, *_ = drawn.project(rows, dead)
    a, k = bridge.differences(done.tables, mine)
    b, m = bridge.change_differences(done.changes, changes)
    bad += len(a) + len(b)
    print("seed", seed, "dead", [len(d) for d in dead.values()], f"{k} cells, {len(a)} differ; {m} changes, {len(b)} differ")
print("one seed twice:", equal(runs[1], go(table, seed=1)), "| two seeds the same:", equal(runs[0], runs[1]))
print("to 2025 and 2026 as in 2027:", [equal(go(table, seed=1, last=y), runs[1]) for y in (2025, 2026)])
print("another order of rows:", equal(runs[1], go(table.sample(frac=1, random_state=9), seed=1)))
healthy = [r for r in rows if r["annual"][1] == 0]
ids = {r["id"] for r in healthy}
healthy = [r | {"spouse": r["spouse"] if r["spouse"] in ids else None} for r in healthy]
table, _ = bridge.start(healthy, drawn.LEVEL)
last = max(ids) + 7
more = [dict(healthy[0], id=last, home=10**7, spouse=None, code=7, age=88)]
wider, _ = bridge.start(healthy + more, drawn.LEVEL)
one, two = go(table, seed=3), go(wider, seed=3)
print("one more with the highest number changes nobody:", all(one.tables[y].equals(t[t.person_id != last].reset_index(drop=True)) for y, t in two.tables.items()))
sys.exit(bool(bad))
