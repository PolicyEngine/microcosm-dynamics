"""Random sets of cases, printed by the program, and what the numbers alone say of small groups.

leaks.py SECONDS START one|two   or   leaks.py list one|two SEED ...
"""
import sys, time
from collections import Counter
args = sys.argv[1:]; sys.argv = ["x", "0"]
from types import SimpleNamespace
sys.modules["fix"] = SimpleNamespace(use=lambda on: None)  # an earlier trial of a repair stays out
import hostile as h
import before, readers
from readers import *
old = readers.equations


def equations(blocks, n):
    """The same limits if one notice stands for few and for not printed."""
    A, lo, hi = [np.ones(len(KINDS))], [100.], [100.]
    for option, lines in blocks.items():
        for i, v in enumerate(lines.values(), 1):
            row = [(bool(OUT & set(k)) if i == 9 else i in k and i in OUT) for k in KINDS] if option == cr.OWN_ONLY else [(bool(k) if i == 9 else i in k) for k in KINDS]
            s = isinstance(v, str); A.append(np.array(row, float))
            lo.append(100 / n * .99 if s else max(0, v - .5) if v else 0); hi.append(100. if s else v + .5 if v else 0)
    A = np.array(A); return np.vstack([A, -A]), np.concatenate([hi, -np.array(lo)])


cut = lambda x: x if not isinstance(x, str) else "few" if x == "fewer than 100 people" else "-"


def go(i, tally, show):
    made = h.world(np.random.default_rng([24, 12, 5, i]))
    if made is None: return
    n, some, size, c = made; blocks, every, held = h.printed(n, c); found = pinned(blocks, c, [every], n)
    tally["sets"] += 1; tally["all left out not printed"] += any(name == LEFT and o == cr.MAIN for g, o, name in held); tally["place a small group"] += bool(found)
    if show or found: print(i, n, [cut(x) for x in blocks[cr.MAIN].values()], "|", [cut(x) for x in blocks[cr.OWN_ONLY].values()], [x for x in found][:2], flush=True)


tally = Counter(); t = time.process_time()
if args[0] == "list":
    if args[1] == "one": readers.equations = equations
    for i in args[2:]: go(int(i), tally, True)
else:
    if args[2] == "one": readers.equations = equations
    i = int(args[1])
    while time.process_time() - t < float(args[0]): go(i, tally, False); i += 1
    tally["last seed"] = i
print("LEAKS", before.WORD, args[:3], dict(tally))
