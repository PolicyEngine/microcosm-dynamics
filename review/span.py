"""Do the printed shares, taken together, give 1 to 99 people? Full rational span, not small factors."""
import sys, time
from collections import Counter
from types import SimpleNamespace
import numpy as np, pandas as pd
from populace_dynamics.group_breakdowns import compared_run as cr
rng = np.random.default_rng([24, int(sys.argv[1])]); mode = sys.argv[2]
LEFT = "all left out"; C = cr.CASES
def sample_of(sizes):
    n = int(sum(sizes)); one = (np.ones(n, bool),)
    return SimpleNamespace(recipients=one)
def subsets(k):
    return ((np.arange(2 ** k)[:, None] >> np.arange(k)) & 1).astype(float)
SUB = {k: subsets(k) for k in range(1, 11)}
def leaks(lines, sizes):
    keep = sizes > 0; B = np.array([np.ones(keep.sum()), *[np.asarray(l)[keep] for l in lines]], float)
    s = sizes[keep]; k = len(s)
    u, d, v = np.linalg.svd(B, full_matrices=False); v = v[d > 1e-9]
    S = SUB[k]; res = S - (S @ v.T) @ v
    ok = (np.abs(res) < 1e-7).all(1); n = S @ s
    bad = ok & (n > 0) & (n < 100)
    return S[bad], n[bad]
t0 = time.time(); tally = Counter(); shown_first = 0; worst = 0
while time.time() - t0 < 1.3:
    k = 9
    sizes = rng.choice([0, 1, 40, 60, 99, 100, 150, 250, 600], k); sizes[0] = rng.choice([50, 500])
    place = np.repeat(np.arange(k), sizes)
    blocks = []
    if mode == "cases":      # one group, main and OWN_ONLY
        m = rng.integers(2, size=(8, k)); m[:, 0] = 0
        m[rng.random(8) < .3] = 0
        main = {c: m[i] for i, c in enumerate(C)}; main[LEFT] = m.any(0).astype(int)
        own = {c: (m[i] if c in cr.OWN_ONLY_EXCLUSIONS else 0 * m[i]) for i, c in enumerate(C)}
        own[LEFT] = np.any([own[c] for c in C], 0).astype(int)
        groups = [(cr.COUPLE, cr.MAIN, main), (cr.COUPLE, cr.OWN_ONLY, own), (cr.OWN, cr.MAIN, {LEFT: m[0]})]
    else:                    # lines of several groups, any overlap
        groups = [(g, cr.MAIN, {LEFT: rng.integers(2, size=k) * (np.arange(k) > 0)}) for g in
                  ("boomers_race", cr.EDUCATION, cr.LABOR, cr.OWN, cr.COUPLE)]
    for g, o, lines in groups:
        blocks.append(SimpleNamespace(group=g, option=o, lines={n: np.asarray(l)[place].astype(bool) for n, l in lines.items()}))
    a = time.time(); gone = cr._withhold(blocks, sample_of(sizes)); worst = max(worst, time.time() - a)
    printed = [l for g, o, lines in groups for n, l in lines.items() if (g, o, n) not in gone and not 0 < np.asarray(l) @ sizes < 100]
    S, n = leaks(printed, sizes)
    tally["cases"] += 1; tally["withheld lines"] += len(gone); tally["lines"] += sum(len(l) for *_, l in groups)
    if len(n):
        tally["leaks"] += 1
        if not shown_first:
            shown_first = 1; print("sizes", sizes.tolist()); print("printed", np.unique(printed, axis=0).tolist()); print("small set", S[0].tolist(), n[0])
print(mode, dict(tally), "slowest _withhold %.3f s" % worst)
