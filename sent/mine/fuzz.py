import random, sys
from collections import Counter
from small import *
from populace_dynamics.engine.rng import ProjectionRNGRegistry
r = random.Random(5); said = Counter(); bad = 0
def marry(f, y, rate):
    return w.marriage_step(f, SimpleNamespace(year=y, person_generator=lambda m, i: stream(int(i), y)), None, death_rate=rate, partner_age_gap=2).sim_years
# small tables of any links at all, one-sided and dead ends too, against a plain loop
for _ in range(1500):
    n = r.randint(1, 5); ids = r.sample(range(1, 9), n); y = r.choice([2025, 2026]); rows = []
    for i in ids:
        s = r.choice(["married", "married", "widowed", "divorced"]); link = r.choice([None] + [j for j in range(1, 9) if j != i]) if s == "married" else None
        if link and r.random() < .7 and len(ids) > 1: link = r.choice([j for j in ids if j != i])
        rows.append(dict(person_id=i, year=y, age=r.randint(20, 100), sex=r.choice(["female", "male"]), marital_status=s, spouse_person_id=link, no_link_reason="separated" if s == "married" and not link else None,
                         partner_died_year=r.choice([None, None, 2024, 2025, 2026]) if s != "divorced" and (link or s == "widowed") else None, late_spouse_person_id=None, survivor_outcome=None))
    f = pd.DataFrame(rows)
    for c in ("spouse_person_id", "partner_died_year", "late_spouse_person_id"): f[c] = pd.array(f[c], dtype="Int64")
    stop = [q["person_id"] for q in rows if q["spouse_person_id"] and (q["spouse_person_id"] in ids) == (q["partner_died_year"] == y)]
    try: got = marry(f, y, lambda yy, a, s: .5)
    except ValueError as e: said["stopped"] += 1; bad += not stop or str(stop[:10]) not in str(e); continue
    if stop: bad += 1; print("should have stopped", rows); continue
    said["went on"] += 1
    for q, g in zip(rows, got.itertuples()):
        want = dict(q)
        if q["spouse_person_id"] and q["partner_died_year"] == y: want.update(marital_status="widowed", spouse_person_id=None, late_spouse_person_id=q["spouse_person_id"], survivor_outcome="waiting")
        elif q["marital_status"] == "married" and not q["spouse_person_id"] and stream(q["person_id"], y).random() < .5: want.update(marital_status="widowed", no_link_reason=None, partner_died_year=y, survivor_outcome="waiting")
        have = {c: None if pd.isna(getattr(g, c)) else getattr(g, c) for c in ["person_id", "year", *COUPLE]}
        if have != {c: want[c] for c in have}: bad += 1; print("differs", want, have)
print("links:", dict(said), "wrong", bad)
# amounts to the cent, near and at equality
off = Counter(); worst = []
for _ in range(20000):
    born, y = r.randint(1930, 1967), r.choice([2025, 2026, 2027]); own = F(r.randint(0, 250000), 100); earlier = F(r.randint(0, 90000), 100) if r.random() < .4 else F(0); gap = F(r.choice([-100, -2, -1, 0, 0, 1, 2, 100, 5000]), 100)
    factor = F(r.choice([70, 80, 90, 100, 100, 116, 132]), 100); base = dict(late=1, state="paid", factor=factor, born=born, age=y - born, own=own, earlier=earlier, full=F(1))
    if y - born < 60: continue
    each = law_one = __import__("law").widows(F(1), factor, born, y - born); full = (own + earlier + gap) / each
    if full <= 0: continue
    k = dict(base, full=full); want = answer(**k); got = w.new_widow(row(k), params=PARAMS); off["rows"] += 1
    if want[1] != got[1]: off[f"outcome differs at a gap of {float(gap)}"] += 1; bad += gap != F(1, 100)
    elif abs(got[0] - float(want[0])) > 1e-8: off["amount differs"] += 1; bad += 1
print("amounts:", dict(off)); print("wrong in all", bad); sys.exit(bool(bad))
