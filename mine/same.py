"""Hashes of the tables and the lists of a run with made-up people."""

import contextlib
import hashlib
import io
import sys
import warnings
from dataclasses import replace
from functools import partial
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, "tests/from_2024")
warnings.simplefilter("ignore")
from from_2024_figures import todays_law

from populace_dynamics.engine.di_entitlement_rates import (
    load_di_entitlement_rates,
)
from populace_dynamics.from_2024 import (
    deaths,
    in_payment,
    runner,
    start_invented,
    widowing,
    yearly_tables,
)

LAW, RATES = todays_law(), load_di_entitlement_rates()


def chances(share):
    if share is None:
        law = SimpleNamespace(wage_base={}, pe_us_revision="none")
        return yearly_tables.YearlyTables.published(law), RATES
    cells = [(y, s) for y in (2025, 2026, 2027) for s in yearly_tables.SEXES]
    tables = yearly_tables.YearlyTables.invented(
        increase={2024: 2.5, 2025: 2.8, 2026: 3.6},
        death_probability=dict.fromkeys(cells, np.full(120, share)),
    )
    rates = replace(
        RATES,
        spec=replace(RATES.spec, death_mode="explicit"),
        recovery_attained=np.full_like(RATES.recovery_attained, share),
        death_attained=np.full_like(RATES.death_attained, share),
    )
    return tables, rates


def project(first, dropped, seed, share):
    tables, rates = chances(share)
    with contextlib.redirect_stdout(io.StringIO()):
        return runner.run(
            first,
            tables=tables,
            death_step=partial(deaths.death_step, tables=tables, rates=rates),
            mark_deaths=widowing.mark_deaths,
            marriage_step=widowing.marriage_step,
            pay=in_payment.pay,
            new_widow=widowing.new_widow,
            params=LAW,
            di_rates=rates,
            seed=seed,
            links_dropped=dropped,
        )


if __name__ == "__main__":
    for share in (None, 0.2):
        for seed in (1, 2, 3):
            start = start_invented.invented_start(2000, seed, LAW)
            done = project(*start, seed, share)
            text = "".join(
                t.to_csv(float_format="%r")
                for part in (done.tables, done.changes)
                for t in part.values()
            )
            code = hashlib.sha256(text.encode()).hexdigest()[:16]
            rows = sum(map(len, done.changes.values()))
            print(share, seed, len(done.tables[2024]), rows, code)
