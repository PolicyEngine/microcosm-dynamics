"""What somebody with the printed file can work out. Every bound is over all worlds that fit the printed numbers."""
from itertools import combinations, product
import numpy as np
from scipy.optimize import linprog
from world import *

# Which cases one person can meet: 1 and 2 leave no year to look at, and 8 counts only whom no other case leaves out.
KINDS = [(), (1,), (2,), (1, 2), (8,)] + [c for r in range(1, 6) for c in combinations((3, 4, 5, 6, 7), r)]
OUT = {1, 2, 4, 7, 8}  # what OWN_ONLY leaves out


def targets():
    for i in range(1, 8):
        yield f"case {i}", lambda k, i=i: i in k
        yield f"case {i} alone", lambda k, i=i: k == (i,)
    for i, j in combinations(range(3, 8), 2): yield f"cases {i} and {j}", lambda k, i=i, j=j: i in k and j in k
    yield "two cases or more", lambda k: len(k) > 1
    yield "three cases or more", lambda k: len(k) > 2


def equations(blocks, n):
    """Printed shares as limits on the kinds, in percent. A share of few has 1 to 99 of about n people."""
    A, lo, hi = [np.ones(len(KINDS))], [100.], [100.]
    for option, lines in blocks.items():
        for i, (name, value) in enumerate(lines.items(), 1):
            if option == cr.OWN_ONLY: row = [(bool(OUT & set(k)) if i == 9 else i in k and i in OUT) for k in KINDS]
            else: row = [(bool(k) if i == 9 else i in k) for k in KINDS]
            A.append(np.array(row, float))
            # A share that isn't printed has at least 100 people. Otherwise the file would say "fewer".
            if value == cr.WITHHELD: lo.append(10000 / n * .99); hi.append(100.); continue
            lo.append(100 / n * .99 if value == cr.FEW else 0 if value == 0 else value - .5)
            hi.append(9900 / n if value == cr.FEW else 0 if value == 0 else value + .5)
    A = np.array(A); return np.vstack([A, -A]), np.concatenate([hi, -np.array(lo)])


def limits(blocks, n):
    ub, b = equations(blocks, n)
    for name, test in targets():
        c = np.array([test(k) for k in KINDS], float)
        a = linprog(c, A_ub=ub, b_ub=b, bounds=(0, None)); z = linprog(-c, A_ub=ub, b_ub=b, bounds=(0, None))
        if a.success and z.success: yield name, test, a.fun * n / 100, -z.fun * n / 100


def pinned(blocks, cases, counted, n, width=50):
    """Small groups whose size the file gives within ``width`` people. ``cases``: 8 masks. ``counted``: who counts, by draw."""
    kind = [tuple(i + 1 for i in np.flatnonzero(r)) for r in np.array(cases).T]; out = []
    for name, test, low, high in limits(blocks, n):
        who = np.array([test(k) for k in kind]); real = [int((who & d).sum()) for d in counted]
        if any(0 < x < 100 for x in real) and low >= 1 and high - low < width and high < 125: out.append((name, round(low), round(high), real))
    return out


def shares_of(doc, table, group):
    return {b["option"]: b["left_out_percent"] for b in doc["tables"][table]["groups"] if b["group"] == group}


def rest(doc, group, table=cr.T19):
    """Poor people without a row, as a percent of everybody: sure limits without any weights, and a guess from the counts."""
    total = rates(doc, table, "total")[0]; r = rates(doc, table, group); n = counts(doc, table, "total")[0]; m = counts(doc, table, group)
    out = get(doc, table, group)["left_out_percent"][LEFT]
    if None in r or total is None: return None
    top = 9900 / n if out == cr.FEW else 100 if out == cr.WITHHELD else out + .5; low = 0 if isinstance(out, str) else max(0, out - .5)
    guess = total - np.dot(r, m) / sum(m) * (1 - (top / 2 if isinstance(out, str) else out) / 100)
    # poor and left out = total less the rows. The rows' mean is between the lowest and the highest of them.
    sure = max(0, total - .05 - (max(r) + .05) * (1 - low / 100)); most = min(top, total + .05 - max(0, min(r) - .05) * (1 - top / 100))
    return sure * n / 100, most * n / 100, guess * n / 100


def jumps(res, marks, group, table=cr.T19):
    """Rows of one option against more or fewer rows of another: how many poor people surely moved, and out of how many."""
    f = res.sample.frame; poor = f.poor_baseline.to_numpy(); w = f.weight.to_numpy(); found = []
    kept = [b for b in res.blocks if (b.table, b.group) == (table, group) and (group, b.option) not in marks.dropped]
    if marks.hidden[group]: return found
    for a, b in combinations(kept, 2):
        for x, y in ((a, b), (b, a)):
            for r, q in product(range(1, 5), range(1, 6)):
                for s in combinations(range(5), r):
                    for t in combinations(range(5), q):
                        A = np.logical_or.reduce([x.cells[i].mask for i in s]); B = np.logical_or.reduce([y.cells[i].mask for i in t]); left = A & ~B
                        sure = w[A & poor].sum() - w[B & poor].sum(); n = int(left.sum())
                        if sure > 0 and 0 < n < 100: found.append((x.option, s, y.option, t, n, round(float(sure), 1)))
    return found
