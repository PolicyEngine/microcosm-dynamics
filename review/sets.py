"""Which options go, by a count with plain sets over every set of rows, against hide()."""
import sys, time; from pathlib import Path; sys.path.insert(0, str(Path(__file__).resolve().parent))
from collections import Counter
from itertools import combinations
import numpy as np, pandas as pd
from cutlib import cr
rng = np.random.default_rng([24, 8, 77]); t = time.time(); tally = Counter()
keys = ["a", "b", "c", "d", "e"]; order = [cr.POOLED, cr.ALL, cr.OWN_ONLY]
def bad(ids, family, poor, draws):
    for d in draws:
        x = ids & d
        if not x: continue
        if len(x) < 100 or len({family[i] for i in x}) < 50: return True
        for p in poor:
            k = len(x & p)
            if 0 < k < 10 or 0 < len(x) - k < 10: return True
    return False
sets = [s for r in range(1, 6) for s in combinations(range(5), r)]
while time.time() - t < float(sys.argv[1]):
    n = 3000; ids = np.arange(n); fam = ids // rng.integers(1, 3); poor = rng.random((2, n)) < .3
    frame = pd.DataFrame(dict(person_id=ids, family_unit_id=fam, weight=1.0, poor_baseline=poor[0], poor_reform=poor[1]))
    draws = (np.ones(n, bool), ids != rng.integers(n)); s = cr.Sample(frame, draws, draws)
    main = np.where(ids < 2500, ids % 5, -1); codes = {cr.MAIN: main}
    for o in order:
        c = main.copy(); place = ids // 5
        for a, b in combinations(range(5), 2):   # swaps between two rows
            m = int(rng.choice([0, 55, 101, 130], p=[.55, .25, .1, .1])); start = 0 if rng.random() < .5 else 240
            x = (main == a) & (place >= start) & (place < start + m); y = (main == b) & (place >= start) & (place < start + m)
            c[x & (c == a)] = b; c[y & (c == b)] = a
        codes[o] = c
    blocks = [cr.Block(cr.T19, cr.COUPLE, o, [cr.Cell(key, s.counts(c == i), (), c == i) for i, key in enumerate(keys)], {}) for o, c in codes.items()]
    got = set(cr.hide(blocks, s)[1])
    f = dict(enumerate(fam)); P = [set(np.flatnonzero(p)) for p in poor]; D = [set(np.flatnonzero(d)) for d in draws]
    S = {o: [set(np.flatnonzero(c == i)) for i in range(5)] for o, c in codes.items()}; kept, want, alone = [cr.MAIN], set(), set()
    for o in order:
        def fails(sets): return any(bad(x, f, P, D) for q in kept for r in sets for a, b in [(set().union(*(S[q][i] for i in r)), set().union(*(S[o][i] for i in r)))] for x in (a - b, b - a))
        if fails(sets): want.add(o); alone |= {o} if fails([r for r in sets if len(r) == 1]) else set()
        else: kept.append(o)
    tally["same" if got == want else "DIFFERENT"] += 1; tally["dropped by a single row"] += len(alone); tally["dropped by more rows alone"] += len(want - alone); tally["kept"] += len(kept) - 1
print(dict(tally))
