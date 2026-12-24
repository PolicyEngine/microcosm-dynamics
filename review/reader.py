"""What somebody with the printed file alone can say about a group. Bounds by linear programming."""
from itertools import combinations
import numpy as np
from scipy.optimize import linprog
from cutlib import cr, percents, block, LEFT

# Kinds of people by the cases they meet. The plan says who can't meet which: 1 and 2 leave no year to look at, 8 counts nobody else.
KINDS = [(), (1,), (2,), (1, 2), (8,)] + [c for r in range(1, 6) for c in combinations((3, 4, 5, 6, 7), r)]


def targets():
    yield "two cases or more", lambda k: len(k) > 1
    for i in range(1, 8):
        yield f"case {i} alone", lambda k, i=i: k == (i,)
        for j in range(1, 8):
            if j > i: yield f"cases {i} and {j}", lambda k, i=i, j=j: i in k and j in k
            if j != i: yield f"case {i} without {j}", lambda k, i=i, j=j: i in k and j not in k


def bounds(shares):
    """[low, high] in percent for each target, from one group's printed lines."""
    A, lo, hi = [np.ones(len(KINDS))], [100], [100]
    for number, value in enumerate(shares.values(), 1):
        row = np.array([(bool(k) if number == 9 else number in k) for k in KINDS], float)
        if value == cr.WITHHELD: continue
        A.append(row)
        if value == cr.FEW: lo.append(0); hi.append(100)
        elif value == 0: lo.append(0); hi.append(0)
        else: lo.append(value - .5); hi.append(value + .5)
    A = np.array(A); ub = np.vstack([A, -A]); b = np.concatenate([hi, -np.array(lo, float)])
    for name, test in targets():
        c = np.array([test(k) for k in KINDS], float)
        a = linprog(c, A_ub=ub, b_ub=b, bounds=(0, None)); z = linprog(-c, A_ub=ub, b_ub=b, bounds=(0, None))
        if a.success and z.success: yield name, test, a.fun, -z.fun


def shares(printed, lines, sample):
    """Groups of 1 to 99 people that the lines show to exist, with their share within 2 points either way."""
    masks = [lines[c] for c in cr.CASES]; out = []; w = sample.frame.weight.to_numpy()
    kind = [tuple(i + 1 for i in np.flatnonzero(row)) for row in np.array(masks).T]
    for name, test, low, high in bounds(printed):
        who = np.array([test(k) for k in kind]); n = [int((who & r).sum()) for r in sample.recipients]
        if any(0 < x < 100 for x in n) and low > 0.01 and high - low <= 4.01:
            true = 100 * np.mean([w[who & r].sum() / w[r].sum() for r in sample.recipients])
            out.append((high - low, f"{name}: {low:.1f} to {high:.1f} percent. Truth: {n} people, {true:.1f} percent"))
    return [t for _, t in sorted(out)]


def fifths(doc, res, group):
    """Total against the five fifths, each with a fifth of the ranked weight."""
    total = percents(doc, cr.T19, "total")[0]; rows = percents(doc, cr.T19, group); share = block(doc, cr.T19, group)["left_out_percent"][LEFT]
    b = next(b for b in res.blocks if b.group == group and b.option == cr.MAIN and b.table == cr.T19); out = b.lines[LEFT]
    f = res.sample.frame; w = f.weight.to_numpy(); poor = f.poor_baseline.to_numpy(); n = int(out.sum()); k = int((out & poor).sum())
    small = any(c.small() for c in res.sample.counts(out)) if n else False
    word = "left out: none" if not n else "left out: a small group, all fifths printed" if small and None not in rows else "left out: not small, or a fifth hidden"
    if None in rows or not n: return f"{group}: {rows}, {n} left out", word
    mean = np.mean(rows); near = "" if isinstance(share, str) else f", so their rate is about {100 * (total - (1 - share / 100) * mean) / share:.0f} percent"
    rate = 100 * w[out & poor].sum() / w[out].sum()
    return f"{group}: total {total}, mean of fifths {mean:.2f}, left out {share!r}{near}. Truth: {n} people, {k} poor, rate {rate:.0f}, share {100 * w[out].sum() / w.sum():.1f}", word
