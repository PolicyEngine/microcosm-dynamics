"""Both versions of the lifetime measures, on random couples, by default."""

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from populace_dynamics.estimates import lifetime_measures as new
from tests.estimates import test_lifetime_measures as t

path = Path("review/before/lifetime_measures.py").resolve()
# The module finds its data files from its own place in the project.
place = Path(new.__file__).with_name("old_lifetime_measures.py")
place.write_text(path.read_text())
spec = importlib.util.spec_from_file_location("old_lifetime", place)
old = importlib.util.module_from_spec(spec)
sys.modules["old_lifetime"] = old
spec.loader.exec_module(old)

rng = np.random.default_rng(1224)
runs = 0
moved = 0
for _ in range(150):
    people = range(1, 7)
    births = {p: int(rng.integers(1930, 1960)) for p in people}
    careers = {
        p: {
            int(y): float(rng.integers(0, 50_000))
            for y in rng.choice(np.arange(1955, 2015), 12, replace=False)
        }
        for p in people
        if rng.random() < 0.7
    }
    episodes = [
        (
            p,
            order,
            None if rng.random() < 0.1 else int(rng.integers(1955, 1990)),
            None,
            "intact",
            None if rng.random() < 0.1 else int(rng.choice(people)),
        )
        for p in people
        for order in (1, 2)
        if rng.random() < 0.6
    ]
    roster = [p for p in people if rng.random() < 0.8]
    for ids in (roster, None):
        for policy in ("own_only", "not_computed"):
            results = []
            for module in (old, new):
                shared = dict(
                    shared=True,
                    marriage_episodes=t._episodes(episodes),
                    marriage_history_person_ids=ids,
                )
                frames = t._careers(careers), t._persons(births), t._params()
                if not careers:
                    continue
                pay = module.report_average_indexed_earnings_22_62(
                    *frames,
                    conventions=module.ReportEarningsConventions(
                        divisor=module.AverageDivisor.COVERED_AGES,
                        missing_spouse=module.MissingSpousePolicy(policy),
                    ),
                    **shared,
                )
                tax = module.lifetime_payroll_tax_pv_at_62(
                    *frames,
                    rates=t._rates(),
                    interest=t._interest(),
                    missing_spouse=module.MissingSpousePolicy(policy),
                    **shared,
                )
                results.append((pay, tax))
            if not results:
                continue
            for a, b in zip(*results, strict=True):
                runs += 1
                same = a.provenance == b.provenance
                try:
                    pd.testing.assert_frame_equal(a.frame, b.frame)
                except AssertionError:
                    same = False
                moved += not same
print(runs, "results compared with their records,", moved, "differ")
place.unlink()
