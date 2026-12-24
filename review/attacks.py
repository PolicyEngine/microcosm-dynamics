"""Four invented populations. Each prints what the public file gives and what a reader makes of it."""
import numpy as np
from cutlib import *

def even(n, k, poor):
    """k groups of n people, the first poor[i] of each poor."""
    return np.concatenate([np.arange(n) < p for p in poor])

def steady(frame, rng):
    """Plenty of people in every row that the attack doesn't use."""
    n = len(frame)
    frame["sex"] = np.where(np.arange(n) % 2, "female", "male")
    frame["marital_status"] = frame["marital_status_4"] = np.array(["married", "widowed", "divorced", "never_married"])[rng.permutation(n) % 4]
    frame["race_ethnicity_report4"] = np.array(["White, non-hispanic", "Black, non-hispanic", "Hispanic", "Other"])[rng.permutation(n) % 4]
    frame["education_years"] = np.array([10, 12, 16])[rng.permutation(n) % 3]; frame["education_years"] = frame.education_years.astype("Int64")
    return frame

def span(value, half=0.05):
    return value - half, value + half

def total_and_fifths(doc, group, table, option="main"):
    t = percents(doc, table, "total")[0]; r = percents(doc, table, group, option)
    return t, r, block(doc, table, group, option)["left_out_percent"][LEFT], block(doc, table, "total")["rows"][0]["people"]

def left_out(size, poor_out, n, fifth_poor, seed, more=0):
    """`size` people have no own record. The reader sets the fifths, 20 percent of the ranked weight each, against the total."""
    rng = np.random.default_rng([24, 12, seed]); f = steady(plain(n, rng), rng)
    out = np.arange(n) < size; m = (n - size) // 5
    base = np.zeros(n, bool); base[:poor_out] = True
    fifth = np.full(n, -1); fifth[size:] = np.repeat(np.arange(5), m)
    for i in range(5):
        base[size + i * m: size + i * m + fifth_poor[i]] = True
    f["poor_baseline"] = base; f["poor_reform"] = base.copy()
    own = fifth * 1000.0 + rng.random(n); own[out] = np.nan
    supply({cr.MAIN: pool_of(f, own, own, {1: out})})
    doc, res, marks, stop = publish(population(f, careers_of(f, rng)))
    t, r, share, people = total_and_fifths(doc, cr.OWN, cr.T19)
    print(f"  file: total {t}, own fifths {r}, all left out {share!r}, people {people}, {stop or 'check_public passes'}")
    if None in r: print("  reader: a fifth is hidden, so total and fifths no longer leave these people alone"); return doc
    mean = np.mean(r)
    if isinstance(share, str):
        gap = t - mean; most = 99 / (people - 25); low, high = (gap - .1) * people / 100, (gap + .1 + most * mean) * people / 100
        print(f"  reader: total minus the mean of the fifths is {gap:.1f} points, give or take 0.1. At most 99 of {people} people do that, so {low:.0f} to {high:.0f} of them are poor (equal weights),")
        print(f"          and their rate is at least {mean + (gap - .1) / most:.0f} percent. Truth: {size} people, {poor_out} poor, {100 * poor_out / size:.0f} percent")
    else:
        lo = min((t - .05 - (1 - s / 100) * (mean + .05)) for s in (share - .5, share + .5)); hi = max((t + .05 - (1 - s / 100) * (mean - .05)) for s in (share - .5, share + .5))
        print(f"  reader: poor among the left out = {lo:.2f} to {hi:.2f} percent of everybody, or {lo * (people - 25) / 100:.1f} to {hi * (people + 25) / 100:.1f} people. Truth: {poor_out} poor of {size}")
    return doc

def between_fifths():
    """Few people cross from the second fifth to the third, many between the others."""
    n, m = 3000, 600; rng = np.random.default_rng([24, 12, 3]); f = steady(plain(n, rng), rng)
    main = np.repeat(np.arange(5), m); place = np.tile(np.arange(m), 5); other = main.copy(); base = np.zeros(n, bool)
    #          from, to, people, poor among them; Q3 has nobody poor
    for a, b, k, p, start in ((0, 1, 110, 20, 0), (1, 0, 110, 20, 0), (1, 2, 55, 40, 110), (2, 1, 55, 0, 0), (2, 3, 55, 0, 55), (3, 2, 55, 15, 0), (3, 4, 110, 20, 55), (4, 3, 110, 20, 0)):
        who = np.flatnonzero((main == a) & (place >= start) & (place < start + k)); other[who] = b; base[who[:p]] = True
    for q, p in ((0, 100), (1, 60), (3, 40), (4, 30)):
        base[np.flatnonzero((main == q) & (other == q))[:p]] = True
    f["poor_baseline"] = base; f["poor_reform"] = base.copy()
    a, b = main * 1000 + rng.random(n), other * 1000 + rng.random(n)
    supply({cr.MAIN: pool_of(f, a, a), cr.ALL: pool_of(f, b, b)})
    doc, res, marks, stop = publish(population(f, careers_of(f, rng)))
    x, y = percents(doc, cr.T19, cr.OWN), percents(doc, cr.T19, cr.OWN, cr.ALL)
    print(f"  file: own fifths, main {x}, ALL_AGES {y}, {stop or 'check_public passes'}")
    if y:
        d = (x[0] + x[1] - y[0] - y[1]) / 5
        print(f"  reader: fifths 1 and 2 together lose {d:.2f} percent of everybody as poor, give or take 0.04. Fifth 3 has nobody poor in the main option, so nobody poor came down from it.")
        print(f"          So {d * 29.75:.0f} to {d * 30.25:.0f} poor people went from the lowest two fifths up to the third. Truth: 55 people went, 40 of them poor")

def newly_poor():
    n = 1000; rng = np.random.default_rng([24, 12, 4]); f = steady(plain(n, rng), rng)
    fifth = np.repeat(np.arange(5), 200); place = np.tile(np.arange(200), 5)
    base = place < np.array([40, 30, 20, 16, 12])[fifth]; f["poor_baseline"] = base
    f["poor_reform"] = base | (place >= 200 - np.array([9, 3, 2, 1, 1])[fifth])
    v = fifth * 1000 + rng.random(n); supply({cr.MAIN: pool_of(f, v, v)})
    doc, res, marks, stop = publish(population(f, careers_of(f, rng)))
    x, y = percents(doc, cr.T19, cr.OWN), percents(doc, cr.T21, cr.OWN)
    rows = [r["people"] for r in block(doc, cr.T19, cr.OWN)["rows"]]
    print(f"  file: own fifths, Table 19 {x}, Table 21 {y}, people {rows}, {stop or 'check_public passes'}")
    print(f"  reader: newly poor in each fifth {[round((b - a) * p / 100, 1) for a, b, p in zip(x, y, rows)]}. Truth: [9, 3, 2, 1, 1]")

def own_against_shared():
    """Nearly everybody is single, so own and shared pay give the same fifth but for 20 couples."""
    n = 1000; rng = np.random.default_rng([24, 12, 5]); f = steady(plain(n, rng), rng)
    main = np.repeat(np.arange(5), 200); place = np.tile(np.arange(200), 5); other = main.copy()
    other[np.flatnonzero(main == 0)[:20]] = 4; other[np.flatnonzero(main == 4)[:20]] = 0
    base = np.zeros(n, bool); base[np.flatnonzero(main == 0)[20:40]] = True
    for q in (1, 2, 3): base[np.flatnonzero(main == q)[:20]] = True
    base[np.flatnonzero(main == 4)[:18]] = True; base[np.flatnonzero(main == 4)[100:110]] = True
    f["poor_baseline"] = base; f["poor_reform"] = base.copy()
    a, b = main * 1000 + rng.random(n), other * 1000 + rng.random(n)
    supply({cr.MAIN: pool_of(f, a, b)})
    doc, res, marks, stop = publish(population(f, careers_of(f, rng)))
    x, y = percents(doc, cr.T19, cr.OWN), percents(doc, cr.T19, cr.COUPLE)
    print(f"  file: own fifths {x}, shared fifths {y}, {stop or 'check_public passes'}")
    print(f"  reader: poor in the lowest fifth differ by {(y[0] - x[0]) * 2:.1f} people. Truth: 20 people moved each way, 18 and 0 of them poor")

def several_cases(pairs=20):
    """Cases 3, 5 and 6 overlap two by two. Added up they pass the last line by those people."""
    n = 1000; rng = np.random.default_rng([24, 12, 6]); f = steady(plain(n, rng), rng)
    kind = np.repeat(np.arange(7), [n - 370 - 3 * pairs, 100, 150, 120, pairs, pairs, pairs])
    has = {3: np.isin(kind, (1, 4, 6)), 5: np.isin(kind, (2, 4, 5)), 6: np.isin(kind, (3, 5, 6))}
    out = kind > 0; v = rng.random(n) + 1; s = v.copy(); s[out] = np.nan
    supply({cr.MAIN: pool_of(f, v, s, has), cr.OWN_ONLY: pool_of(f, v, np.where(out, rng.random(n) + 1, s), has)})
    doc, res, marks, stop = publish(population(f, careers_of(f, rng)))
    line = block(doc, cr.T19, cr.COUPLE)["left_out_percent"]; shown = [x for x in list(line.values())[:-1] if not isinstance(x, str)]
    print(f"  file: cases {[v if not isinstance(v, str) else v.split()[0] for v in line.values()][:-1]}, all left out {line[LEFT]}, {stop or 'check_public passes'}")
    if cr.WITHHELD in line.values(): print("  reader: a share is withheld, so the sum says nothing about them"); return
    print(f"  reader: the cases add up to {sum(shown)}, the last line is {line[LEFT]}: people who meet two cases or more are about {sum(shown) - line[LEFT]} percent. Truth: {3 * pairs} people, {300 * pairs / n:.1f} percent")

JOBS = {"few": lambda: left_out(60, 45, 1000, [40, 20, 16, 12, 0], 1), "zero": lambda: left_out(40, 40, 1000, [0] * 5, 7),
        "enough": lambda: left_out(120, 4, 1000, [40, 20, 16, 12, 14], 2),
        "between": between_fifths, "newly": newly_poor, "own": own_against_shared, "cases": several_cases}

if __name__ == "__main__":
    import sys, fixes
    fixes.use(*sys.argv[2:])
    for name, job in JOBS.items():
        if sys.argv[2:] and name in ("newly", "own"): continue
        print(name); job(); sys.stdout.flush()
