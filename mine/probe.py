"""Cases worked out by hand or in plain Python, apart from the tests."""
from fractions import Fraction
import copy, dataclasses, itertools
import numpy as np
import pandas as pd
from tests.group_breakdowns import test_respondents as t
from populace_dynamics import career_coverage as cc
from populace_dynamics.group_breakdowns import respondents as rp

K, F, P = cc.Origin.KNOWN, cc.Origin.FILLED, cc.Origin.PROJECTED
flat = dict.fromkeys(range(1960, 2061), 100.0)
def rule(unknown, share=Fraction(4, 5)):
    return cc.CoverageRule(22, 61, share, unknown, "invented")
def rec(birth, years, entered, claim=None):
    return cc.RecordedCareer(cc.Person(1, birth, "female", 1.0), {y: cc.CareerYear(*v) for y, v in years.items()}, claim, entered)
base = {y: (40000.0, K if y % 2 == 0 else F) for y in range(1997, 2011)} | {y: (40000.0, P) for y in range(2011, 2037)}
for entered in (1996, 1997, 1998, 1999, 2000, cc.BORN_HERE, cc.ENTRY_UNKNOWN):
    for u in cc.UnknownYears:
        r = cc.complete_career(rec(1975, base, entered), rule(u), flat)
        print(entered, u.value, getattr(r, "reason", None), getattr(r, "labels", None), r.share_known, r.share_filled, [y for y, v in getattr(r, "years", {}).items() if v == 0])
given = {1997: cc.CareerYear(5.0, F)}
c = cc.RecordedCareer(cc.Person(1, 1975, "female", 1.0), given, None, 1998)
print("caller's years untouched", given[1997].origin.value, "| entry changed later", dataclasses.replace(c, entered=cc.BORN_HERE).years[1997].origin.value)

# Three draws: total weight 2, 4, 2. One respondent of three varies.
cfg = t.a7.ColaAgeProfileConfig(draw_indices=(0, 1, 2))
old = t.CONFIG
t.CONFIG = cfg
rows = t._projection_rows(t.with_copies(t.people(["female"] * 3)))
rows["weight"] = [1.0] * 6 + [1, 1, 2, 1, 1, 2] + [1.0] * 6
s = t._profile_of(rows, cfg)["input_summary"]
print("three draws, expect 1 True:", s["n_persons_weight_varies_across_draws"], s["person_sets_identical_across_draws"])
t.CONFIG = old

# Any order of the rows gives the same projection and profile, uneven too.
bad = 0
for seed in range(12):
    g = np.random.default_rng(seed)
    f = t.with_copies(t.with_groups(t.people(["female"] * 20 + ["male"] * 19, seed), seed), g.random(39) < 0.6)
    f["weight"] /= 7
    r = t._projection_rows(f)
    r["weight"] *= np.where(g.random(len(r)) < 0.3, 3, 1)
    r = t._without_benefit(r, g.random(len(r)) < 0.2)
    r = t._without_benefit(r, g.random(len(r)) < 0.2, ("base",))
    m = r.sample(frac=1, random_state=seed).reset_index(drop=True)
    for call in (lambda x: t._project(x, t.SCENARIOS_DIFFER).as_dict(), lambda x: t._profile_of(x, t.SCENARIOS_DIFFER)):
        a, b = call(r), call(m)
        bad += t._unordered(a) != t._unordered(b)
print("projection or profile that moves with the order, expect 0:", bad)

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
            why.setdefault("missing" if x["sex"] is None else "code:not_asked", set()).add(x["source_person_id"])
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

def says(ids, dtype=None):
    s = pd.Series(ids, dtype=dtype or object)
    try:
        return rp.respondent_codes(pd.DataFrame({"source_person_id": s})).tolist()
    except Exception as e:
        return getattr(e, "code", type(e).__name__)
for ids, d in ((["\u2028"], None), (["a", "a\u2029"], None), (["a", "a "], "string"), (["a", "a "], "category"), ([17, "17"], None), ([17, 17.0], None), ([1.0, None], "Float64"), ([1, 2, 1], "Int64"), ([0, 0], None), (["a b", "ab"], None), (["\u00ad"], None), ([b"17", "17"], None), ([b"17", b"17\xa0"], None), ([], None), ([float("nan"), 3], None), (["0"], None), (["nan"], None)):
    print(ascii(ids), d, says(ids, d))

# The same row id with another source in the second draw.
r = t._projection_rows(t.with_copies(t.people(["female"] * 4)))
r.loc[(r["draw"] == 1) & (r["person_id"] == 0), "source_person_id"] = "INV00009"
try:
    q = t._profile_of(r)["input_summary"]
    print("source changes between draws:", q["n_persons"], q["person_sets_identical_across_draws"], q["n_persons_weight_varies_across_draws"])
except Exception as e:
    print("source changes between draws:", type(e).__name__, getattr(e, "code", ""))
