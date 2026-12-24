"""Drawn households, 2025 to 2027. `expected` works from INTERFACES and law.py; `actual` runs the piece's three functions
between a few lines that stand in for the other pieces."""
import random, sys
from fractions import Fraction as F
from types import SimpleNamespace
import numpy as np, pandas as pd
from law import RISES, answer

SEED, GAP = 20261224, 3
COUPLE = ["marital_status", "spouse_person_id", "no_link_reason", "partner_died_year", "late_spouse_person_id", "survivor_outcome"]
OPEN = {"waiting", "own_is_larger", "earlier_is_larger"}

def chance(year, age, sex):
    """An invented chance that differs by year, age and sex, 0.2 to 0.6."""
    return 0.2 + ((year * 7 + age * 13 + (sex == "male") * 5) % 41) / 100

def stream(person, year):
    return np.random.default_rng([SEED, year, person])

def worker(r, sex, age, pid, home):
    kind = r.choice(["paid"] * 6 + ["two", "dis", "none", "none"])
    full, factor, ret, dis = None, None, F(0), F(0)
    if kind == "paid":
        full, factor = F(r.randint(20000, 380000), 100), F(r.randint(70, 132), 100); ret = full * factor
    elif kind == "dis":
        full, factor = F(r.randint(20000, 380000), 100), F(1); dis = full
    elif kind == "two":
        ret, dis = F(r.randint(10000, 90000), 100), F(r.randint(10000, 90000), 100)
    state = "paid" if ret + dis else "never" if age >= 70 else "not_yet"
    return dict(person_id=pid, household_id=home, sex=sex, birth_year=2024 - age, full=full, factor=factor, ret=ret, dis=dis, state=state,
                sur=F(0), status="never_married", spouse=None, reason=None, died=None, late=None, outcome=None, partner=None)

def draw(n):
    r = random.Random(SEED); people, deaths = [], {2025: set(), 2026: set(), 2027: set()}; ids = r.sample(range(1, 10**6), 3 * n)
    for home in range(n):
        shape = r.choice(["linked"] * 6 + ["unlinked"] * 3 + ["single"])
        a = worker(r, r.choice(["female", "male"]), r.randint(52, 104), ids.pop(), home)
        if shape == "linked":
            b = worker(r, "male" if a["sex"] == "female" else "female", max(40, min(112, 2024 - a["birth_year"] + r.randint(-9, 9))), ids.pop(), home)
            a.update(status="married", spouse=b["person_id"]); b.update(status="married", spouse=a["person_id"])
            people += [a, b]
            for p in (a, b):
                y = r.choice([2025, 2026, 2027, None, None])
                if y: deaths[y].add(p["person_id"])
        else:
            if shape == "unlinked": a.update(status="married", reason=r.choice(["separated", "spouse_absent", "link_missing"]))
            else: a.update(status=r.choice(["divorced", "widowed", "never_married"]))
            people.append(a)
        if r.random() < .25: a["sur"] = F(r.randint(1000, 120000), 100)
    r.shuffle(people)
    return people, deaths

def copy_record(p, q):
    p["partner"] = {k: q[k] for k in ("birth_year", "full", "factor", "state")}

def expected(people, deaths):
    now = {p["person_id"]: dict(p) for p in people}; out = {}; asked = set()
    for p in now.values():
        if p["spouse"]: copy_record(p, now[p["spouse"]])
    for y in (2025, 2026, 2027):
        up = 1 + RISES[y - 1]; now = {i: p for i, p in now.items() if i not in deaths[y]}
        for i, p in now.items():
            if p["spouse"] and p["spouse"] not in now:
                p.update(late=p["spouse"], spouse=None, died=y, status="widowed", outcome="waiting")
            elif p["status"] == "married" and p["spouse"] is None:
                age = y - 1 - p["birth_year"] + (GAP if p["sex"] == "female" else -GAP); key = (y, min(119, max(18, age)), "male" if p["sex"] == "female" else "female")
                asked.add(key)
                if stream(i, y).random() < chance(*key): p.update(died=y, status="widowed", reason=None, outcome="waiting")
        for i, p in now.items():
            for k in ("ret", "dis", "sur", "full"):
                if p[k] is not None: p[k] *= up
            if p["partner"] and p["partner"]["full"] is not None: p["partner"]["full"] *= up
        for i, p in now.items():
            if p["outcome"] in OPEN:
                q = p["partner"] or {}
                p["sur"], p["outcome"] = answer(late=p["late"], state=q.get("state"), full=q.get("full"), factor=q.get("factor"), born=p["birth_year"],
                                                age=y - p["birth_year"], own=p["ret"] + p["dis"], earlier=p["sur"])
            out[i, y] = (p["status"], p["spouse"], p["reason"], p["died"], p["late"], p["outcome"], float(p["sur"]))
    return out, asked

def table(people):
    f = pd.DataFrame([dict(person_id=p["person_id"], household_id=p["household_id"], year=2024, age=2024 - p["birth_year"], birth_year=p["birth_year"], sex=p["sex"],
        weight=1.0, marital_status=p["status"], spouse_person_id=p["spouse"], no_link_reason=p["reason"], partner_died_year=None, late_spouse_person_id=None,
        survivor_outcome=None, monthly_retirement=float(p["ret"]), monthly_disability=float(p["dis"]), monthly_survivors=float(p["sur"]), monthly_dependents=0.0,
        full_benefit=np.nan if p["full"] is None else float(p["full"]), claim_factor=np.nan if p["factor"] is None else float(p["factor"]), claim_state=p["state"]) for p in people])
    for c in ("spouse_person_id", "partner_died_year", "late_spouse_person_id"): f[c] = pd.array(f[c], dtype="Int64")
    return f

RECORD = ["birth_year", "full_benefit", "claim_factor", "claim_state"]
def partners(f):
    by = f.set_index("person_id"); linked = f["spouse_person_id"].notna()
    for c in RECORD:
        if f"partner_{c}" not in f: f[f"partner_{c}"] = pd.Series([None] * len(f), index=f.index, dtype=object if c == "claim_state" else "Int64" if c == "birth_year" else float)
        got = by[c].reindex(f.loc[linked, "spouse_person_id"].astype("int64")).to_numpy()
        f.loc[linked, f"partner_{c}"] = got
    return f

def actual(people, deaths, w, params, context=None, order=None):
    f = partners(table(people if order is None else [people[i] for i in order])); out = {}; asked = []
    f.index = [3 * i + 11 for i in range(len(f))]
    for y in (2025, 2026, 2027):
        before = f; left = f[~f["person_id"].isin(deaths[y])].copy(); kept = before.copy(deep=True), left.copy(deep=True)
        f = w.mark_deaths(before, left, y)
        pd.testing.assert_frame_equal(before, kept[0]); pd.testing.assert_frame_equal(left, kept[1])
        f = f.copy(); f["age"] += 1; f["year"] = y; kept = f.copy(deep=True); modules = []
        def person_generator(module, person, y=y): modules.append(str(module)); return stream(int(person), y)
        ctx = SimpleNamespace(year=y, person_generator=person_generator) if context is None else context(y)
        def rate(year, age, sex): asked.append((year, age, sex)); return chance(year, age, sex)
        res = w.marriage_step(f, ctx, None, death_rate=rate, partner_age_gap=GAP)
        pd.testing.assert_frame_equal(f, kept); assert set(modules) <= {"marital_core"}; assert len(res.births) == 0
        s = res.sim_years; assert list(s.columns) == ["person_id", "year", *COUPLE], list(s.columns); assert s["person_id"].is_unique and set(s["person_id"]) == set(f["person_id"]) and (s["year"] == y).all()
        for c in COUPLE: f[c] = s.set_index("person_id")[c].reindex(f["person_id"]).array
        up = 1 + float(RISES[y - 1]); f[["monthly_retirement", "monthly_disability", "monthly_survivors", "monthly_dependents", "full_benefit", "partner_full_benefit"]] *= up
        for i in f.index[f["survivor_outcome"].isin(OPEN)]:
            amount, outcome = w.new_widow(f.loc[i], params=params); f.at[i, "monthly_survivors"] = amount; f.at[i, "survivor_outcome"] = outcome
        f = partners(f)
        no = lambda x: None if pd.isna(x) else x
        for r in f.itertuples():
            out[r.person_id, y] = (r.marital_status, no(r.spouse_person_id), no(r.no_link_reason), no(r.partner_died_year), no(r.late_spouse_person_id), no(r.survivor_outcome), r.monthly_survivors)
    return out, asked

def compare(want, got):
    bad = [(k, want.get(k), got.get(k)) for k in sorted(set(want) | set(got)) if k not in want or k not in got or want[k][:6] != got[k][:6] or abs(want[k][6] - got[k][6]) > 1e-6]
    return bad

if __name__ == "__main__":
    from collections import Counter
    people, deaths = draw(1500); want, asked = expected(people, deaths)
    print(len({p["household_id"] for p in people}), "households,", len(people), "people,", len(want), "rows"); print(Counter(v[5] for v in want.values())); print(sorted({a for _, a, _ in asked})[:3], sorted({a for _, a, _ in asked})[-3:])
