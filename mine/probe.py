"""Cases worked out by hand or in plain Python, apart from the tests."""
from fractions import Fraction
import copy, dataclasses, itertools
import numpy as np
import pandas as pd
from tests.group_breakdowns import test_respondents as t
from populace_dynamics import career_coverage as cc
from populace_dynamics.group_breakdowns import respondents as rp

# Smallest count, rows, reasons and varying weights against sets.
bad = 0
for seed in range(40):
    g = np.random.default_rng(100 + seed)
    n = int(g.integers(3, 9))
    f = t.with_copies(t.people(["female"] * n, seed), g.random(n) < 0.6, times=3)
    f["sex"] = [None if x < 0.2 else ("not_asked" if x < 0.3 else "female") for x in g.random(len(f))]
    f = f.assign(age=65, income=g.random(len(f)))
    r = t._projection_rows(f)
    r["weight"] = g.integers(1, 3, len(r)).astype(float)
    r = t._without_benefit(r, g.random(len(r)) < 0.3)
    rec_ = r.to_dict("records")
    tab = t._project(r)
    why = {}
    for x in rec_:
        if x["sex"] != "female":
            why.setdefault("missing" if x["sex"] != "not_asked" else "code:not_asked", set()).add(x["source_person_id"])
    bad += tab.dimension("sex").unclassified["reasons"] != {k: len(v) for k, v in why.items()}
    pairs = []
    for d in (0, 1):
        ids = [x["source_person_id"] for x in rec_ if x["draw"] == d and x["sex"] == "female" and x["benefit_base"] > 0]
        pairs.append((len(set(ids)), len(ids)))
    for st in tab.cell("sex", "female").statistics:
        bad += (st.unweighted_n, st.rows) != min(pairs)
    tot = {}
    for x in rec_:
        tot.setdefault(x["source_person_id"], {}).setdefault(x["draw"], []).append(x["weight"])
    varies = sum(len({sum(w) for w in by.values()}) > 1 for by in tot.values())
    bad += t._profile_of(r)["input_summary"]["n_persons_weight_varies_across_draws"] != varies
print("counts that differ from sets, expect 0:", bad)

