"""Random files with cases 5, 6 and 7: how often does a reader who knows the program place a small group within 50 people?

scan.py PEOPLE SEED SECONDS one|two
"""
import sys, time
from collections import Counter
import numpy as np
import before
from fits import GROUPS, HAS, M, printed


def agree(size, line, one):
    if line == "-":
        return size > 0 if one else size >= 100
    if line == "few":
        return (size > 0) & (size < 100)
    return None


def worlds(lines, n, one, rng, tries, start):
    """Sizes of the lines first, then how the people who meet several cases divide. Some start near the truth."""
    sizes = []
    r = np.arange(n + 1)
    for v in lines[:4]:
        ok = agree(r, v, one) if isinstance(v, str) else ((r == 0) if v == 0 else (r >= 100) & (np.round(100 * r / n) == v))
        # Small sizes matter most, so half of the draws of a notice come from them.
        pick = rng.choice(r[ok], tries) if ok.any() else np.full(tries, -1)
        if v == "-":
            pick = np.where(rng.random(tries) < .5, rng.choice(r[ok & (r < 260)], tries), pick)
        sizes.append(pick)
    a, b, c, whole = sizes
    more = a + b + c - whole
    on = rng.random((tries, 3)) < .6
    g = (rng.random(tries) * (np.minimum.reduce([a, b, c, more // 2]).clip(0) + 1)).astype(int) * on[:, 0]
    rest = more - 2 * g
    d = (rng.random(tries) * (rest.clip(0) + 1)).astype(int) * on[:, 1]
    e = np.where(on[:, 2], (rng.random(tries) * ((rest - d).clip(0) + 1)).astype(int), (rest - d) * (rng.random(tries) < .5))
    f = rest - d - e
    x = np.stack([a - d - e - g, b - d - f - g, c - e - f - g, d, e, f, g], 1)
    near = start + rng.integers(-99, 100, (tries // 2, 7)) * (rng.random((tries // 2, 7)) < .4)
    x = np.unique(np.vstack([x[(x >= 0).all(1) & (more >= 0)], near[(near >= 0).all(1)], [start]]), axis=0)
    s = x @ HAS.T
    good = x.sum(1) <= n
    for i, v in [*enumerate(lines[:4]), (2, lines[6])]:
        good &= agree(s[:, i], v, one) if isinstance(v, str) else (s[:, i] == 0 if v == 0 else (s[:, i] >= 100) & (np.round(100 * s[:, i] / n) == v))
    x = x[good]
    return x[rng.permutation(len(x))]


def placed(x, n, one, rng, look, tries=30000):
    lines = printed(tuple(x), n, one)
    fit = worlds(lines, n, one, rng, tries, x)
    same = np.array([y for y in fit[:look] if printed(tuple(y), n, one) == lines] + [x])
    g = M @ same.T
    return lines, len(same), [(k, int(g[i].min()), int(g[i].max()), int(M[i] @ x)) for i, k in enumerate(GROUPS) if g[i].min() > 0 and g[i].max() < 100 and g[i].max() - g[i].min() < 50]


if __name__ == "__main__":
    n, seed, seconds, one = int(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3]), sys.argv[4] == "one"
    rng = np.random.default_rng([24, 12, 30, n, seed]); tally = Counter(); t = time.process_time()
    while time.process_time() - t < seconds:
        x = np.zeros(7, int); k = rng.choice(7, rng.integers(2, 5), replace=False); x[k] = rng.choice([1, 5, 15, 30, 60, 90, 99, 105, 120, 150], len(k))
        if x.sum() > .75 * n:
            continue
        tally["files"] += 1; own = np.random.default_rng([24, 12, 31, n, seed, tally["files"]])
        lines = printed(tuple(x), n, one)
        if "-" not in lines and "few" not in lines:
            continue
        tally["without some number"] += 1; tally["all left out not printed"] += lines[3] == "-"
        lines, many, found = placed(x, n, one, own, 60)
        if found:  # look longer before believing it
            lines, many, found = placed(x, n, one, own, 700, 120000)
        tally["under 12 worlds"] += many < 12
        if found and many >= 12:
            tally["places a small group"] += 1
            if tally["places a small group"] < 9: print(n, list(map(int, x)), lines[:4], many, "worlds", found[:3], flush=True)
    print("SCAN", before.WORD, n, "one notice" if one else "two notices", dict(tally), flush=True)
