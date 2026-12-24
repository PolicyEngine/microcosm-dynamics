"""Stands in for the module before it's written: it only raises amounts."""

import pandas as pd

AMOUNTS = ["monthly_retirement", "monthly_disability"]
AMOUNTS += ["monthly_survivors", "monthly_dependents"]


def pay(frame, context, rng, *, increase, new_widow, changes):
    out = frame.copy()
    out[AMOUNTS] *= 1 + increase(context.year - 1)
    names = ["person_id", "year", "kind", "reason", "before", "after"]
    changes[context.year] = pd.DataFrame(columns=names)
    return out
