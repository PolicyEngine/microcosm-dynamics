"""How often is "all left out" not printed in ordinary populations, and in the same ones with their cases thinned at random?

cost.py PEOPLE SEED SECONDS ordinary|thin
"""
import sys, time
people, seed, seconds, thin = int(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3]), sys.argv[4] == "thin"
sys.argv = ["x", "0"]
from collections import Counter
from types import SimpleNamespace as NS
import before
from ordinary import lives
from readers import *

rng = np.random.default_rng([24, 12, 32, people, seed]); big = max(9000, people); t0 = time.process_time(); t = Counter()
born = rng.integers(1936, 1946, big); many = np.array(lives(big, born, born + 67, rng)[4]); every = np.ones(people, bool)
s = cr.Sample(pd.DataFrame(dict(weight=1.0, person_id=np.arange(people), family_unit_id=np.arange(people))), (every,), (every,))
while time.process_time() - t0 < seconds:
    keep = rng.choice([0, .25, 1, 2], 8, p=[.25, .25, .35, .15]) if thin else np.ones(8)
    p = np.where(many, keep[:, None], 1.0).prod(0); w = np.flatnonzero(rng.random(big) < p / p.max()); c = many[:, rng.choice(w, people, replace=len(w) < people)]
    blocks = []
    for o in (cr.MAIN, cr.OWN_ONLY):
        m = {name: c[i] & (o == cr.MAIN or i + 1 in OUT) for i, name in enumerate(C)}; m[LEFT] = np.logical_or.reduce(list(m.values()))
        blocks.append(NS(group=cr.COUPLE, option=o, lines=m))
    held = cr._withhold(blocks, s); main = {n for g, o, n in held if o == cr.MAIN}; size = {n: int(m.sum()) for n, m in blocks[0].lines.items()}
    t["populations"] += 1; few = sum(0 < size[n] < 100 for n in C); gone = len(main - {LEFT}); more = size[LEFT] - sum(size[n] for n in C if size[n] >= 100)
    t["all left out not printed"] += LEFT in main; t["a case not printed"] += bool(gone); t["some case says few"] += few > 0
    t["same for OWN_ONLY's last line"] += (cr.COUPLE, cr.OWN_ONLY, LEFT) in held
    if LEFT in main: t[f"  {few} few, {gone} cases not printed, {'under 200 left out' if size[LEFT] < 200 else '200 or more left out'}"] += 1
print("COST", before.WORD, people, "thinned" if thin else "ordinary", dict(t), flush=True)
