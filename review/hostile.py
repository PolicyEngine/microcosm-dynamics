"""Random lines that follow the plan's rules on cases, printed by the program's own step, and my reader on what's printed."""
import sys, time
from collections import Counter
from types import SimpleNamespace as NS
from readers import *
import fix


def world(rng):
    n = int(rng.choice([483, 1000, 3000])); some = [KINDS[i] for i in rng.choice(np.arange(1, len(KINDS)), rng.integers(2, 8), replace=False)]
    if rng.random() < .6: some += [(i,) for i in rng.choice(range(1, 9), 2, replace=False) if (i,) not in some]
    size = [int(rng.choice([1, 3, 20, 60, 90, 99, 100, 130, 200, 400], p=[.15, .1, .1, .1, .15, .1, .1, .1, .05, .05])) for _ in some]
    if sum(size) > n * .8: return None
    kind = [()] * (n - sum(size)) + [k for k, m in zip(some, size) for _ in range(m)]
    return n, some, size, np.array([[i in k for k in kind] for i in range(1, 9)])


def printed(n, c):
    every = np.ones(n, bool); f = pd.DataFrame(dict(weight=1.0, person_id=np.arange(n), family_unit_id=np.arange(n))); s = cr.Sample(f, (every,), (every,)); blocks = []
    for o in (cr.MAIN, cr.OWN_ONLY):
        m = {name: c[i] & (o == cr.MAIN or i + 1 in OUT) for i, name in enumerate(C)}; m[LEFT] = np.logical_or.reduce(list(m.values()))
        blocks.append(NS(group=cr.COUPLE, option=o, lines=m, left_out={k: s.share(v)[0] for k, v in m.items()}))
    held = cr._withhold(blocks, s)
    return {b.option: {k: cr.WITHHELD if (b.group, b.option, k) in held else v for k, v in b.left_out.items()} for b in blocks}, every, held


seconds, start = float(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 0; t0 = time.time(); i = start; tally = Counter(); shown = Counter()
while time.time() - t0 < seconds:
    rng = np.random.default_rng([24, 12, 5, i]); i += 1; made = world(rng)
    if made is None: continue
    n, some, size, c = made; tally["worlds"] += 1
    for on in (False, True):
        fix.use(on); blocks, every, held = printed(n, c); found = pinned(blocks, c, [every], n); word = "repaired" if on else "as it stands"
        tally[f"{word}: a small size within 50 people"] += bool(found); tally[f"{word}: shares withheld"] += len(held)
        for name, low, high, real in found:
            sort = "a case that prints few" if name[:4] == "case" and name[-1].isdigit() and name[4] == " " else name
            tally[f"{word}: {sort}"] += 1
            if not on and shown[sort] < 3: shown[sort] += 1; say(f"#{i - 1} {n} people {list(zip(some, size))} main {[x if not isinstance(x, str) else 'few' if x == cr.FEW else '-' for x in blocks[cr.MAIN].values()]} {name}: {low} to {high}, truth {real[0]}")
print("HOSTILE seeds", start, i)
for k, v in sorted(tally.items()): print(f"  {v:5d}  {k}")
