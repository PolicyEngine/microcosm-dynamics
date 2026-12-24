"""What the notice itself says. Every world of 1,000 people with up to four kinds of cases 5, 6 and 7, grouped by what the file prints."""
import sys, time
from collections import Counter, defaultdict
sys.argv = [sys.argv[0], "0", *sys.argv[1:]]
import hostile as h
from itertools import combinations, product
from readers import *
import fix

part, parts, budget = int(sys.argv[2]), int(sys.argv[3]), float(sys.argv[4]); t0 = time.time(); fix.use(False); n = 1000
sorts = [s for r in range(1, 4) for s in combinations((5, 6, 7), r)]; every = np.ones(n, bool); f = pd.DataFrame(dict(weight=1.0, person_id=np.arange(n), family_unit_id=np.arange(n))); S = cr.Sample(f, (every,), (every,))
groups = {str(s): [s == t for t in sorts] for s in sorts} | {f"case {i}": [i in t for t in sorts] for i in (5, 6, 7)} | {f"cases {i} and {j}": [i in t and j in t for t in sorts] for i, j in ((5, 6), (5, 7), (6, 7))} | {"two or more": [len(t) > 1 for t in sorts]}
M = np.array(list(groups.values()), int); memo = {}


def file(sizes):
    """The lines that the file prints for these sizes, for the main option."""
    if sizes not in memo:
        k = np.repeat(np.arange(8), [*sizes, n - sum(sizes)]); m = {c: np.isin(k, [q for q, s in enumerate(sorts) if i in s]) for i, c in enumerate(C, 1)}; m[LEFT] = k < 7
        held = cr._withhold([h.NS(group=cr.COUPLE, option=cr.MAIN, lines=m)], S)
        memo[sizes] = tuple("-" if (cr.COUPLE, cr.MAIN, c) in held else "few" if 0 < v.sum() < 100 else round(100 * v.mean()) for c, v in m.items())
    return memo[sizes]


grid = (15, 45, 80, 99, 120, 160, 220); seen = defaultdict(list); worlds = 0
every_world = [(i, v) for r in range(1, 5) for i in combinations(range(7), r) for v in product(grid, repeat=r)]
for i, v in every_world[part::parts]:
    if time.time() - t0 > budget * .5: break
    x = [0] * 7
    for a, b in zip(i, v): x[a] = b
    if sum(x) <= 800: seen[file(tuple(x))].append(x); worlds += 1
candidates = []
for lines, xs in seen.items():
    if "-" not in lines: continue
    g = M @ np.array(xs).T; lo, hi = g.min(1), g.max(1); found = [q for q in range(len(M)) if lo[q] > 0 and hi[q] < 100 and hi[q] - lo[q] < 50]
    if found: candidates.append((lines, found, xs[0]))
R_ = M[7:10]; rng = np.random.default_rng([24, 12, 7, part]); rng.shuffle(candidates); left = []; tried = 0


def fits(lines):
    """Sizes that agree with the numbers: random corners of what they allow, and points between those."""
    A, lo, hi = [], [], []
    for row, v in zip([*R_, np.ones(7, int)], lines[4:7] + lines[8:]):
        A.append(row); lo.append(100 if v == "-" else 1 if v == "few" else 0 if v == 0 else 10 * v - 4.9); hi.append(900 if v == "-" else 99 if v == "few" else 0 if v == 0 else 10 * v + 4.9)
    A = np.array(A, float); ub, b = np.vstack([A, -A]), np.concatenate([hi, -np.array(lo, float)])
    aims = [*M, *-M, *rng.normal(size=(24, 7))]; got = [r.x for r in (linprog(c, A_ub=ub, b_ub=b, bounds=(0, 900)) for c in aims) if r.success]
    if not got: return []
    got = np.array(got); mix = rng.dirichlet(np.full(len(got), .12), 260) @ got; return np.unique(np.rint(np.vstack([got, mix])).astype(int), axis=0)


for lines, found, x in candidates:
    if time.time() - t0 > budget: break
    tried += 1; every_fit = fits(lines); same = [y for y in every_fit if file(tuple(int(z) for z in y)) == lines] + [np.array(x)]; g, all_ = M @ np.array(same).T, M @ np.array([*every_fit, np.array(x)]).T
    for q in found:
        lo, hi = int(g[q].min()), int(g[q].max())
        if lo > 0 and hi < 100 and hi - lo < 50: left.append((hi - lo, lines[4:7] + lines[8:], list(groups)[q], lo, hi, f"in {len(same)} worlds that print the same; the numbers alone allow", int(all_[q].min()), int(all_[q].max())))
print("REASON part", part, "worlds", worlds, "different files", len(seen), "with a notice", sum("-" in s for s in seen), "| files tried", tried, "of", len(candidates), "| files that place a small group within 50 people", len({x[1] for x in left}), "of which the numbers alone don't", len({x[1] for x in left if x[7] - x[6] >= 50 or x[7] >= 100}))
for x in sorted(left, key=lambda x: (not (x[7] - x[6] >= 50 or x[7] >= 100), x[0]))[:9]: say(*x[1:])
