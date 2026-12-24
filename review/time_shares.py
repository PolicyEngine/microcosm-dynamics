"""How long the step on shares takes on hostile lines, and on a frame as large as twenty draws of 11,405 people."""
import sys, time; from pathlib import Path; sys.path.insert(0, str(Path(__file__).resolve().parent))
from types import SimpleNamespace as NS
import numpy as np, pandas as pd
from cutlib import cr
worst = 0; begin = time.time(); count = 0
def lines(rng, n, most):
    m = {c: rng.random(n) < rng.choice([0, .02, .12, .2, .3]) for c in cr.CASES[:most]}
    m["all left out"] = np.logical_or.reduce(list(m.values())); return m
while time.time() - begin < 60:
    rng = np.random.default_rng([24, 5, count]); count += 1; n = int(rng.choice([1000, 3000])); every = np.ones(n, bool)
    s = cr.Sample(pd.DataFrame(dict(weight=np.ones(n))), (every,), (every,)); main = lines(rng, n, 7); own = {k: v for k, v in main.items() if k in cr.OWN_ONLY_EXCLUSIONS}; own["all left out"] = np.logical_or.reduce(list(own.values()))
    blocks = [NS(group=cr.COUPLE, option=o, lines=x) for o, x in ((cr.MAIN, main), (cr.ALL, main), (cr.OWN_ONLY, own))] + [NS(group=g, option=cr.MAIN, lines={"all left out": rng.random(n) < .1}) for g in ("a", "b", "c")]
    t = time.process_time(); cr._withhold(blocks, s); worst = max(worst, time.process_time() - t)
print("hostile populations", count, "slowest", round(worst, 2), "s", flush=True)
rng = np.random.default_rng(6); n = 228_100; draw = np.repeat(np.arange(20), n // 20); on = rng.random(n) < .5; draws = tuple((draw == d) & on for d in range(20))
frame = pd.DataFrame(dict(weight=np.ones(n), family_unit_id=np.arange(n) % 7142)); s = cr.Sample(frame, tuple(d for d in draws for _ in range(3)), draws)
main = lines(rng, n, 7); blocks = [NS(group=cr.SHARED, option=o, lines=main) for o in (cr.MAIN, cr.POOLED, cr.ALL, cr.OWN_ONLY)]
t = time.process_time(); cr._withhold(blocks, s); print("large frame, shares", round(time.process_time() - t, 2), "s", flush=True)
place = rng.integers(5, size=n); codes = {cr.MAIN: place}
for i, o in enumerate((cr.POOLED, cr.ALL, cr.OWN_ONLY), 1): codes[o] = np.where(rng.random(n) < .6, (place + i) % 5, place)
blocks = [cr.Block(cr.FIG3, cr.SHARED, o, [cr.Cell(str(i), s.counts(c == i), (), c == i) for i in range(5)], {}) for o, c in codes.items()]
t = time.process_time(); gone = cr.hide(blocks, s)[1]; print("large frame, options", round(time.process_time() - t, 2), "s, dropped", list(gone), flush=True)
