"""Second round: odd numbers, other age gaps and text types, new homes."""

import sys
from functools import partial

import numpy as np
import pandas as pd

import homes
import main
import trial

RATES = main.quick(trial.RATES, 5)
MANY = main.many_tables()


def exact(people, text="object"):
    """A table without a detour over floats."""
    rows = [homes.cells(r) for r in people.values()]
    return pd.DataFrame({
        name: pd.Series([r[name] for r in rows],
                        dtype=text if kind == "object" else kind)
        for name, kind in trial.COLUMNS.items()})


def renumber(people, new):
    out = {}
    for n, r in people.items():
        r = dict(r)
        for c in ("person_id", "spouse_person_id", "care_child_person_id"):
            r[c] = None if r[c] is None else new(r[c])
        out[new(n)] = r
    return out


def go(what, first, seed, text="object", gap=2, tables=MANY, rates=RATES,
       chance=main.many):
    table = exact(first, text)
    was = table.copy(deep=True)
    done, _ = trial.package(
        table, tables=tables, death_step=trial.step(tables, rates),
        di_rates=rates, seed=seed, partner_age_gap=gap)
    years, log = trial.foretell(first, chance=chance, rise=main.OFFICIAL,
                                seed=seed, rates=rates, gap=gap)
    cells, changes, wrong = trial.compare(done, years, log)
    lines, off = trial.compare_counts(done, years)
    kept = table.equals(was)
    print(f"{what}: people {[len(y) for y in years.values()]}, {cells} cells,"
          f" {changes} changes, {lines} counts; differences {wrong} and "
          f"{off}; the first table is as it was: {kept}", flush=True)
    return wrong + off + (not kept)


bad = 0
for what, new in (("numbers from 2**61", lambda n: 2 ** 61 + n),
                  ("numbers from -9000", lambda n: n - 9000)):
    bad += go(what, renumber(homes.drawn(300, 51), new), 5)
bad += go("a gap of 5 years", homes.drawn(300, 52), 6, gap=5)
bad += go("a gap of -3 years", homes.drawn(300, 53), 7, gap=-3)
for text in ("str", "string"):
    bad += go(f"text of type {text}", homes.drawn(300, 54), 8, text=text)
REPORT = main.published_tables()
for seed in range(100, 106):
    bad += go("new homes, many deaths", homes.drawn(800, seed), seed)
    bad += go("new homes, published", homes.drawn(800, seed + 50), seed,
              tables=REPORT, rates=trial.RATES, chance=main.official)
recovery = np.asarray(trial.RATES.recovery_attained)
print("chance of a recovery at 14 to 19, women, men:",
      recovery[:, 14:20].round(4).tolist())
print("=== second round:", "DIFFERENCES" if bad else "good")
sys.exit(bool(bad))
