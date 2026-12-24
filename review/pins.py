"""Random people who meet cases the way the plan allows. How often do the printed shares of one group pin down 1 to 99 of them?"""
import sys, time
from collections import Counter
from types import SimpleNamespace as NS
import numpy as np
import fixes, reader
from cutlib import cr, LEFT
limit, n = float(sys.argv[2]), int(sys.argv[3]); tally = Counter(); first = {}; start = time.time(); seed = 0
while time.time() - start < limit:
    seed += 1; rng = np.random.default_rng([24, 3, seed]); m = {i: np.zeros(n, bool) for i in range(1, 9)}
    m[1] = rng.random(n) < rng.choice([0, .03, .12]); m[2] = rng.random(n) < rng.choice([0, .05, .12]); live = ~(m[1] | m[2])
    for i in range(3, 8): m[i] = live & (rng.random(n) < rng.choice([0, 0, .02, .12, .2], p=[.3, .1, .2, .2, .2]))
    lines = {cr.CASES[i - 1]: x for i, x in m.items()}; lines[LEFT] = np.logical_or.reduce(list(m.values()))
    import pandas as pd
    s = cr.Sample(pd.DataFrame(dict(weight=np.ones(n))), (np.ones(n, bool),), (np.ones(n, bool),)); b = NS(group=cr.COUPLE, option=cr.MAIN, lines=lines)
    for name, fix in (("as it stands", ()), ("with the repair", ("cases",))):
        fixes.use(*fix); gone = cr._withhold([b], s)
        printed = {k: cr.WITHHELD if (cr.COUPLE, cr.MAIN, k) in gone else s.share(x)[0] for k, x in lines.items()}
        found = reader.shares(printed, lines, s); tally[name, "populations"] += 1; tally[name, "a small group pinned"] += bool(found); tally[name, "shares withheld"] += len(gone)
        if found and name not in first: first[name] = 1; print(name, [v if not isinstance(v, str) else v.split()[0] for v in printed.values()], found[0], flush=True)
for k, v in tally.items(): print("pins", n, *k, v, flush=True)
