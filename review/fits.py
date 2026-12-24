"""One file with cases 5, 6 and 7: which worlds would print the same, if the reader also knows the program?"""
import os, sys, time
import numpy as np, pandas as pd
from types import SimpleNamespace as NS
from populace_dynamics.group_breakdowns import compared_run as cr
import before

LEFT = "all left out"; C = cr.CASES; KINDS = [(5,), (6,), (7,), (5, 6), (5, 7), (6, 7), (5, 6, 7)]
HAS = np.array([[i in k for k in KINDS] for i in (5, 6, 7)] + [[True] * 7], int)
GROUPS = {("only " if len(k) < 3 else "") + "+".join(map(str, k)): [j == k for j in KINDS] for k in KINDS}
GROUPS |= {f"case {i}": list(HAS[i - 5]) for i in (5, 6, 7)} | {f"out, not by {i}": [i not in k for k in KINDS] for i in (5, 6, 7)}
GROUPS |= {"two or more": [len(k) > 1 for k in KINDS]}
M = np.array(list(GROUPS.values()), int)
_samples = {}


def sample(n):
    if n not in _samples:
        every = np.ones(n, bool)
        _samples[n] = cr.Sample(pd.DataFrame(dict(weight=1.0, person_id=np.arange(n), family_unit_id=np.arange(n))), (every,), (every,))
    return _samples[n]


def printed(x, n, one):
    """What the program prints for the seven sizes: main option, then OWN_ONLY, which counts case 7 alone."""
    kind = np.repeat(np.arange(8), [*x, n - sum(x)])
    main = {C[i + 4]: np.isin(kind, np.flatnonzero(HAS[i])) for i in range(3)}; main[LEFT] = kind < 7
    own = {C[4]: 0 * main[C[4]] > 0, C[5]: 0 * main[C[4]] > 0, C[6]: main[C[6]], LEFT: main[C[6]]}
    blocks = [NS(group=cr.COUPLE, option=o, lines=m) for o, m in ((cr.MAIN, main), (cr.OWN_ONLY, own))]
    held = cr._withhold(blocks, sample(n)); out = []
    for b in blocks:
        for name, mask in b.lines.items():
            size = mask.sum(); few = 0 < size < 100; gone = (b.group, b.option, name) in held
            out.append("-" if gone or (few and one) else "few" if few else round(100 * size / n))
    return tuple(out)


def fits(lines, n, one, rng, tries, start):
    """Random worlds that agree with the printed numbers, near ``start`` too, and among them those that print the same."""
    def ok(size, line):
        return size > 0 if one and line == "-" else size >= 100 if line == "-" else (size > 0) & (size < 100) if line == "few" else np.round(100 * size / n) == line
    wide = rng.integers(0, 400, (tries, 7)) * (rng.random((tries, 7)) < .5)
    near = np.clip(start + rng.integers(-60, 61, (tries, 7)) * (rng.random((tries, 7)) < .5), 0, None)
    x = np.unique(np.vstack([wide, near, [start]]), axis=0); x = x[x.sum(1) <= n]; s = x @ HAS.T
    good = np.logical_and.reduce([ok(s[:, i], lines[i]) for i in range(4)]) & ok(s[:, 2], lines[6])
    x = x[good]; x = x[rng.permutation(len(x))]
    return np.array([y for y in x[:int(os.environ.get("LOOK", 250))] if printed(tuple(y), n, one) == lines] + [start]), x


if __name__ == "__main__":
    rng = np.random.default_rng(24)
    for n, x in ((999, (139, 129, 90, 1, 0, 0, 0)), (483, (0, 105, 0, 0, 0, 15, 0)), (483, (8, 104, 5, 0, 0, 2, 0))):
        for one in (False, True):
            t = time.process_time(); lines = printed(x, n, one); same, every = fits(lines, n, one, rng, 60000, np.array(x)); g = M @ same.T
            tight = [(k, int(g[i].min()), int(g[i].max()), int(M[i] @ x)) for i, k in enumerate(GROUPS) if g[i].min() > 0 and g[i].min() < 100 and g[i].max() < 100]
            print(n, "one notice " if one else "two notices", lines[:4], lines[6:], len(same), "of", len(every), "fit;", tight, round(time.process_time() - t, 1), "s")
