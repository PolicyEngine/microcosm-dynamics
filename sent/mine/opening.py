"""The first table of the invented file: its amounts by my own arithmetic."""

import sys
from collections import Counter

import pandas as pd
from harness import LAW
from law_homes import credit_rate, worker_cut
from own_rules import full_age_year, worker_full_age

from populace_dynamics.frame_start.invented import draw_invented_frame
from populace_dynamics.from_2024.start_invented import invented_start, person_table

KINDS = ("retirement", "disability", "survivors", "dependents")


def opening(n, seed):
    table, _ = invented_start(n, seed, LAW)
    raw = person_table(draw_invented_frame(n_households=n, seed=seed)).set_index("person_id")
    off, count = Counter(), Counter()
    for r in table.itertuples():
        year = {k: float(raw.at[r.person_id, f"social_security_{k}"]) / 12 for k in KINDS}
        moved = year["disability"] if full_age_year(r.birth_year) <= 2024 else 0.0
        want = (year["retirement"] + moved, year["disability"] - moved, year["survivors"], year["dependents"])
        have = (r.monthly_retirement, r.monthly_disability, r.monthly_survivors, r.monthly_dependents)
        off["amounts"] += any(abs(a - b) > 1e-6 for a, b in zip(want, have))
        count["people"] += 1
        count["converted at the start"] += moved > 0
        if r.worker_type == "retired_worker" and not moved:
            months = min(840, 12 * (r.first_paid_year - r.birth_year)) - worker_full_age(r.birth_year)
            factor = 1 - worker_cut(-months) if months < 0 else 1 + months * credit_rate(r.birth_year)
            off["claim factor"] += abs(float(factor) - r.claim_factor) > 1e-9
            count["claimed early" if months < 0 else "claimed late" if months else "claimed at full age"] += 1
        elif not pd.isna(r.claim_factor):
            off["factor of a disabled worker"] += r.claim_factor != 1
    print({k: v for k, v in off.items()}, "off;", dict(count))


if __name__ == "__main__":
    opening(int(sys.argv[1]), int(sys.argv[2]))
